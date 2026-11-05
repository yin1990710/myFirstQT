#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

"""
选股策略: AI综合评分选股（复用 stock_analyzer 五维分析能力）

扫描 stock_daily_basic_info_t 最新交易日总市值在 100亿~1000亿 区间的全部股票，
逐只调用 stock_analyzer/analyze.py 做五维分析，选出综合评分 >= MIN_SCORE 的股票。

选股结果写入 strategy_selected_stock_daily_t 表（便于回测）。

依赖：
    stock_analyzer/analyze.py 需要 Python >= 3.12（含 f-string 反斜杠语法），
    脚本会自动查找系统 python3；若系统 python3 版本不足可通过
    ANALYZE_PY=/usr/local/bin/python3 环境变量指定解释器。

用法：
    python select_AI_score.py                     # 全量扫描
    python select_AI_score.py --limit 20          # 只扫描前20只（调试）
    python select_AI_score.py --code 600577       # 单只调试
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from module_mysql_connection import get_mysql_connection, close_connection
from module_insert_strategy_selected_record import record_selected_stocks


# ---------- 策略参数 ----------
# stock_daily_basic_info_t.total_mv 单位为万元
MIN_TOTAL_MV_WAN = 1_000_000     # 总市值下限（万元）= 100 亿
MAX_TOTAL_MV_WAN = 5_000_000    # 总市值上限（万元）= 1000 亿
MIN_SCORE = 65.0                 # 智能分析综合评分下限（0~100）
PROGRESS_EVERY = 20              # 每分析多少只打印一次进度
ANALYZE_PKG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stock_analyzer')
ANALYZE_PY_SCRIPT = os.path.join(ANALYZE_PKG_DIR, 'analyze.py')


def _resolve_python() -> str:
    """挑选能跑 stock_analyzer 的 python 解释器。

    stock_analyzer 含 f-string 反斜杠语法（PEP 701），需要 Python >= 3.12。
    优先级：环境变量 ANALYZE_PY > /usr/local/bin/python3 > /usr/bin/python3
    > 当前 sys.executable（不满足会在调用时抛错）。
    """
    env_py = os.environ.get('ANALYZE_PY')
    candidates = [
        env_py,
        '/usr/local/bin/python3',
        '/opt/homebrew/bin/python3',
        '/usr/bin/python3',
        sys.executable,
    ]
    for cand in candidates:
        if not cand or not os.path.isfile(cand):
            continue
        try:
            r = subprocess.run(
                [cand, '-c', 'import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)'],
                capture_output=True, timeout=5)
            if r.returncode == 0:
                return cand
        except Exception:
            continue
    # 兜底：直接返回环境变量（用户显式指定了就相信）
    return env_py or sys.executable


def build_context(ts_code: str, stock_name: str, python_bin: str) -> dict:
    """调用 stock_analyzer/analyze.py 完整分析单只股票。

    通过子进程调用，输出 JSON 到临时文件，返回评分上下文。
    """
    code6 = ts_code.split('.')[0]   # 取纯 6 位代码，analyze.py 只接受 6 位
    ctx = {
        'ts_code': ts_code,
        'stock_name': stock_name,
        'score': None,
        'rating': None,
        'stance': None,
        'as_of': None,
        'industry': None,
        'elapsed_s': None,
        'error': None,
    }

    with tempfile.TemporaryDirectory(prefix='ai_score_') as tmpdir:
        try:
            t0 = time.time()
            r = subprocess.run(
                [python_bin, ANALYZE_PY_SCRIPT, code6,
                 '--no-html', '--no-md', '--json', '--quiet',
                 '--out', tmpdir],
                capture_output=True, text=True, timeout=180,
                cwd=os.path.dirname(os.path.abspath(__file__)),
            )
            ctx['elapsed_s'] = round(time.time() - t0, 1)

            if r.returncode != 0:
                ctx['error'] = f"子进程退出码 {r.returncode}: {(r.stderr or '')[-200:]}"
                return ctx

            # 找 JSON 输出文件
            jsons = [f for f in os.listdir(tmpdir) if f.endswith('.json')]
            if not jsons:
                ctx['error'] = f"未生成 JSON 输出: {(r.stderr or '')[-200:]}"
                return ctx

            jpath = os.path.join(tmpdir, jsons[0])
            with open(jpath, 'r', encoding='utf-8') as f:
                data = json.load(f)

            ctx['score'] = float(data.get('score', 0))
            ctx['rating'] = data.get('rating')
            ctx['stance'] = (data.get('verdict') or {}).get('stance')
            ctx['industry'] = (data.get('meta') or {}).get('industry')
            ctx['as_of'] = (data.get('meta') or {}).get('time', '')[:10].replace('-', '')
        except subprocess.TimeoutExpired:
            ctx['error'] = '分析超时（180s）'
        except Exception as e:
            ctx['error'] = f"{type(e).__name__}: {e}"

    return ctx


# ---------- 过滤注册表 ----------
STOCK_FILTERS = [
    ('智能分析失败或无评分', lambda ctx: ctx['score'] is not None),
    (f'综合评分<{MIN_SCORE:g}', lambda ctx: ctx['score'] is not None and ctx['score'] >= MIN_SCORE),
]


def apply_filters(ctx: dict) -> tuple[bool, list[str]]:
    reasons = [name for name, fn in STOCK_FILTERS if not fn(ctx)]
    return (len(reasons) == 0), reasons


# ---------- 候选读取 ----------

def read_candidates() -> tuple[str | None, list[dict]]:
    """读取最新交易日 100亿 < total_mv < 1000亿 的股票清单。"""
    conn = get_mysql_connection()
    if not conn:
        print("❌ 数据库连接失败")
        return None, []

    query_sql = """
        SELECT b.ts_code, b.total_mv, i.stock_name
        FROM stock_daily_basic_info_t b
        LEFT JOIN stock_info_t i
               ON b.ts_code = i.ts_code COLLATE utf8mb4_unicode_ci
        WHERE b.trade_date = (SELECT MAX(trade_date) FROM stock_daily_basic_info_t)
          AND b.total_mv > %s
          AND b.total_mv < %s
        ORDER BY b.total_mv DESC
    """
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT MAX(trade_date) AS d FROM stock_daily_basic_info_t")
            target_date = cursor.fetchone()['d']

            cursor.execute(query_sql, (MIN_TOTAL_MV_WAN, MAX_TOTAL_MV_WAN))
            rows = cursor.fetchall()

            cursor.execute(
                "SELECT COUNT(*) AS n FROM stock_daily_basic_info_t "
                "WHERE trade_date = %s AND total_mv > %s AND total_mv < %s",
                (target_date, MIN_TOTAL_MV_WAN, MAX_TOTAL_MV_WAN))
            total_all = cursor.fetchone()['n']

        print(f"✅ 最新交易日 {target_date}，总市值 {MIN_TOTAL_MV_WAN/10000:.0f}亿~"
              f"{MAX_TOTAL_MV_WAN/10000:.0f}亿 共 {total_all} 只；"
              f"前置过滤后候选 {len(rows)} 只")
        return target_date, rows
    except Exception as e:
        print(f"❌ 查询候选股票失败: {e}")
        return None, []
    finally:
        close_connection(conn)


# ---------- 逐只分析 ----------

def analyze_stocks(candidates: list[dict], python_bin: str) -> list[dict]:
    """逐只调用 AI 分析并按过滤注册表筛选。"""
    result = []
    cnt_filtered: dict[str, int] = {}
    total = len(candidates)
    t0 = time.time()

    for idx, row in enumerate(candidates, 1):
        ts_code = row['ts_code']
        ctx = build_context(ts_code, row.get('stock_name') or '', python_bin)
        ok, reasons = apply_filters(ctx)
        if not ok:
            for name in reasons:
                cnt_filtered[name] = cnt_filtered.get(name, 0) + 1
        else:
            result.append(ctx)

        if idx % PROGRESS_EVERY == 0 or idx == total:
            elapsed = time.time() - t0
            rate = idx / elapsed if elapsed > 0 else 0
            score_summary = ""
            if result:
                score_summary = f"最高 {max(r['score'] for r in result):.1f}"
            else:
                score_summary = "暂无入选"
            print(f"  进度 {idx}/{total}（{idx/total*100:.1f}%）"
                  f"选出 {len(result)} | 失败 {cnt_filtered.get('智能分析失败或无评分', 0)}"
                  f" | {rate:.1f} 只/分钟 | 已耗时 {elapsed/60:.1f} 分钟 | {score_summary}")

    # 按综合评分从大到小排序
    result.sort(key=lambda x: x['score'] or 0, reverse=True)

    # ---------- 漏斗统计 ----------
    print("\n" + "=" * 60)
    print("AI综合评分选股 · 过滤漏斗")
    print("-" * 40)
    print(f"  股票总数量:                      {total}")
    for name, cnt in cnt_filtered.items():
        print(f"  - 过滤[{name}] 淘汰: {cnt}")
    print("-" * 40)
    print(f"  最终选出: {len(result)}")
    print("=" * 60)

    return result


# ---------- 主入口 ----------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=f'AI综合评分选股（市值 {MIN_TOTAL_MV_WAN/10000:.0f}~'
                    f'{MAX_TOTAL_MV_WAN/10000:.0f}亿，评分>={MIN_SCORE:g}）')
    parser.add_argument('--limit', type=int, default=0,
                        help='只扫描总市值最大的前N只（调试用，0=全量）')
    parser.add_argument('--code', help='只分析指定股票代码（调试用，接受 600577 / 600577.SH / sh600577）')
    args = parser.parse_args()

    python_bin = _resolve_python()
    print("=" * 80)
    print(f"🤖 AI综合评分选股策略")
    print(f"   市值范围: {MIN_TOTAL_MV_WAN/10000:.0f}亿 < total_mv < {MAX_TOTAL_MV_WAN/10000:.0f}亿")
    print(f"   评分下限: {MIN_SCORE:g}（stock_analyzer 五维综合评分 0~100）")
    print(f"   分析器:   {ANALYZE_PY_SCRIPT}")
    print(f"   Python:   {python_bin}")
    print("=" * 80)

    target_date, candidates = read_candidates()
    if target_date is None or not candidates:
        print("❌ 没有获取到候选股票，退出程序")
        return

    if args.code:
        # 标准化用户输入的代码：去除前缀 sh/sz 和后缀 .SH/.SZ，只留 6 位
        user6 = args.code.strip().split('.')[0][-6:]
        candidates = [c for c in candidates if c['ts_code'].startswith(user6)]
        print(f"🎯 指定单只调试模式，匹配到 {len(candidates)} 只（code={user6}）")
    if args.limit > 0:
        candidates = candidates[:args.limit]
        print(f"🎯 调试模式：只扫描前 {len(candidates)} 只")

    selected = analyze_stocks(candidates, python_bin)
    print(f"\n✅ 共选出 {len(selected)} 只满足条件的股票")

    if not selected:
        print("\n" + "=" * 80)
        print("⚠️ 没有满足条件的股票")
        print("=" * 80)
        return

    print("\n" + "=" * 80)
    print("🎉 选股完成！")
    print("=" * 80)

    print("\n🏆 精选股票（按综合评分降序，前20只）：")
    for i, s in enumerate(selected[:20], 1):
        print(
            f"{i:>2}. {s['ts_code']:<11} "
            f"{s['stock_name'] or '':<8} "
            f"评分{s['score']:>5.1f}({s['rating']}) | "
            f"{s['industry'] or '':<10} | {s['stance'] or ''}"
        )

    # 选股结果入库
    record_selected_stocks(
        'AI综合评分选股',
        [{'ts_code': s['ts_code'],
          'stock_name': s['stock_name'],
          'selected': 1} for s in selected],
        target_date)


if __name__ == "__main__":
    main()
