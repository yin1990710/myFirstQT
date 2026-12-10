#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
一键回补最近 N 天数据：按依赖顺序调用各 update_xx.py 同步拉取历史数据。

用法:
    python run_update_history.py                    # 默认回补最近 300 个自然日
    python run_update_history.py --days 300         # 指定自然日天数
    python run_update_history.py --trade-days --days 300   # 按交易日回溯（依赖库内已有交易日历）
    python run_update_history.py --start 20250101 --end 20251210
    python run_update_history.py --only update_stock_daily.py,update_etf_daily.py
    python run_update_history.py --skip update_stock_holders.py
    python run_update_history.py --fail-fast        # 任一步失败立即停止（默认失败继续）
    python run_update_history.py --dry-run          # 只打印执行计划
"""

import argparse
import math
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOG_ROOT = BASE_DIR / "backfill_logs"


class Step:
    """一个待执行的 update_xx.py 步骤。"""

    def __init__(self, script, desc, args_fn, note=""):
        self.script = script
        self.desc = desc
        self.args_fn = args_fn
        self.note = note

    def args(self, ctx):
        return [str(a) for a in self.args_fn(ctx)]


def build_steps():
    """按依赖顺序定义步骤；无区间参数的脚本为全量/快照型，note 中注明。"""
    return [
        Step("update_stock_index_daily.py", "指数日线（清表后全量重建）",
             lambda c: [], "该脚本清空表后拉全量历史，区间参数不适用"),
        Step("update_stock_index_future_daily.py", "股指期货日线（清表后全量重建）",
             lambda c: [], "该脚本清空表后拉全量历史，区间参数不适用"),
        Step("update_stock_info_daily.py", "股票基础信息（最新快照）",
             lambda c: [], "读取本地 CSV 快照，无历史概念"),
        Step("update_stock_daily.py", "个股日线",
             lambda c: [c.start, c.end]),
        Step("update_stock_daily_basic_info_daily.py", "个股日度基础指标",
             lambda c: [c.start, c.end]),
        Step("update_stock_daily_ma5_ma30.py", "个股 MA5/MA30 打标",
             lambda c: [c.start, c.end]),
        Step("update_stock_daily_boll.py", "个股布林轨 BOLL",
             lambda c: [c.start, c.end], "脚本内部自动向前回看 20 根K线"),
        Step("update_stock_daily_turning_point.py", "个股 turning_point 打标",
             lambda c: [c.start, c.end]),
        Step("update_stock_daily_factor.py", "股票技术面因子",
             lambda c: [c.start, c.end]),
        Step("update_stock_daily_short_strength.py", "全市场短线强弱得分",
             lambda c: ["--start", c.start, "--end", c.end]),
        Step("update_rzrq_ye_daily.py", "融资融券余额（最近约300个交易日）",
             lambda c: [], "脚本固定取最近 600 行（沪深两市各一条/日）"),
        Step("update_exchange_market_overview.py", "沪深交易所市场总貌（最新交易日）",
             lambda c: [], "仅采集当日/最新交易日数据"),
        Step("update_market_index_daily.py", "核心指数日 K 线",
             lambda c: [c.start, c.end]),
        Step("update_etf_daily.py", "ETF 日线行情",
             lambda c: [c.start, c.end]),
        Step("update_cffex_position.py", "中金所股指期货持仓",
             lambda c: ["--start", c.start, "--end", c.end]),
        Step("update_strategy_selected_stock_daily.py", "选股结果 T+10 回测回填",
             lambda c: [c.start, c.end]),
        Step("update_index_member.py", "指数成分与权重（最新月份快照）",
             lambda c: [], "仅取最近可用月份成分，无历史"),
        Step("update_index_breadth.py", "核心宽基成分股涨跌统计",
             lambda c: [c.breadth_days], "参数为最近 N 个交易日"),
        Step("update_stock_dfcf_industry.py", "东方财富行业分类（最新快照）",
             lambda c: [], "仅更新当前行业归属"),
        Step("update_stock_holders.py", "十大股东 / 十大流通股东",
             lambda c: ["--periods", c.holder_periods], "参数为最近 N 个报告期"),
    ]


def parse_date(text):
    return datetime.strptime(text, "%Y%m%d").date()


def trade_day_start(end_date, days):
    """从库内 stock_daily_t 取最近 N 个交易日的最早日期；不足则返回 None。"""
    try:
        from module_mysql_connection import get_mysql_connection, close_connection
        conn = get_mysql_connection()
        if not conn:
            return None
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT trade_date FROM stock_daily_t "
                    "WHERE trade_date <= %s ORDER BY trade_date DESC LIMIT %s",
                    (end_date.strftime("%Y%m%d"), days))
                rows = cur.fetchall()
        finally:
            close_connection(conn)
        if len(rows) >= days:
            first = rows[-1]
            return str(first["trade_date"] if isinstance(first, dict) else first[0])
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ 读取交易日历失败，回退为自然日计算: {e}")
    return None


def build_context(args):
    """计算回补区间及派生参数。"""
    end = parse_date(args.end) if args.end else datetime.now().date()
    if args.start:
        start = parse_date(args.start)
        if start > end:
            raise SystemExit(f"❌ 开始日期 {args.start} 晚于结束日期 {end:%Y%m%d}")
    elif args.trade_days:
        start_str = trade_day_start(end, args.days)
        if start_str:
            start = parse_date(start_str)
        else:
            print(f"⚠️ 库内交易日不足 {args.days} 个，按自然日回退")
            start = end - timedelta(days=int(args.days * 1.5))
    else:
        start = end - timedelta(days=args.days)

    calendar_days = max(1, (end - start).days)
    # 指数涨跌统计按交易日取数，用自然日折算近似值
    breadth_days = (args.days if args.trade_days and not args.start
                    else max(1, int(calendar_days * 250 / 365)))
    holder_periods = min(12, max(2, calendar_days // 90 + 2))

    class Ctx:
        pass

    ctx = Ctx()
    ctx.start = start.strftime("%Y%m%d")
    ctx.end = end.strftime("%Y%m%d")
    ctx.days = args.days
    ctx.breadth_days = min(1200, breadth_days)
    ctx.holder_periods = str(holder_periods)
    return ctx


def tail_file(path, lines=15):
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])
    except Exception:  # noqa: BLE001
        return ""


def main():
    parser = argparse.ArgumentParser(
        description="一键回补最近 N 天数据：按顺序调用各 update_xx.py")
    parser.add_argument("--days", type=int, default=300,
                        help="回补天数（默认 300）")
    parser.add_argument("--trade-days", action="store_true",
                        help="将 --days 视为交易日（从库内 stock_daily_t 取）")
    parser.add_argument("--start", help="开始日期 YYYYMMDD（优先于 --days）")
    parser.add_argument("--end", help="结束日期 YYYYMMDD（默认今天）")
    parser.add_argument("--only", help="只执行指定脚本，逗号分隔（支持文件名/去后缀名）")
    parser.add_argument("--skip", help="跳过指定脚本，逗号分隔")
    parser.add_argument("--fail-fast", action="store_true",
                        help="任一步失败立即停止（默认失败继续）")
    parser.add_argument("--timeout", type=int, default=0,
                        help="单步超时秒数（0=不限制）")
    parser.add_argument("--python", default=sys.executable,
                        help="执行脚本所用 Python 解释器（默认当前解释器）")
    parser.add_argument("--dry-run", action="store_true", help="只打印执行计划")
    args = parser.parse_args()

    ctx = build_context(args)
    steps = build_steps()

    only = {s.strip() for s in (args.only or "").split(",") if s.strip()}
    skip = {s.strip() for s in (args.skip or "").split(",") if s.strip()}

    def matched(step, names):
        return step.script in names or step.script[:-3] in names

    if only:
        steps = [s for s in steps if matched(s, only)]
    if skip:
        steps = [s for s in steps if not matched(s, skip)]

    total = len(steps)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_dir = LOG_ROOT / f"backfill_{ts}"

    print("=" * 88)
    print("📥 历史数据回补任务")
    print(f"   日期区间: {ctx.start} ~ {ctx.end}")
    print(f"   步骤数量: {total}")
    print(f"   日志目录: {log_dir}")
    print(f"   解释器  : {args.python}")
    print("=" * 88)

    for i, step in enumerate(steps, 1):
        print(f"  {i:>2}. {step.desc} ({step.script})"
              + (f"  [参数: {' '.join(step.args(ctx))}]" if step.args(ctx) else "")
              + (f"  {step.note}" if step.note else ""))

    if args.dry_run:
        print("\n--dry-run：仅展示计划，未执行。")
        return 0

    log_dir.mkdir(parents=True, exist_ok=True)
    results = []
    begin = time.time()

    for i, step in enumerate(steps, 1):
        script_path = BASE_DIR / step.script
        cmd = [args.python, str(script_path)] + step.args(ctx)
        log_path = log_dir / f"{i:02d}_{step.script.replace('.py', '')}.log"
        print(f"\n[{i}/{total}] ▶ {step.desc} ({step.script})")

        if not script_path.exists():
            print(f"    ⏭ 跳过：文件不存在 {script_path}")
            results.append((i, step, "SKIP", 0.0, log_path))
            continue

        t0 = time.time()
        code = 0
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(f"# 命令: {' '.join(cmd)}\n\n")
                f.flush()
                proc = subprocess.run(
                    cmd, cwd=str(BASE_DIR), stdout=f, stderr=subprocess.STDOUT,
                    timeout=args.timeout or None)
                code = proc.returncode
        except subprocess.TimeoutExpired:
            code = -9
            print(f"    ⏱ 超时（>{args.timeout}s），日志: {log_path}")
        except Exception as e:  # noqa: BLE001
            code = -1
            print(f"    ❌ 启动失败: {e}")

        elapsed = time.time() - t0
        if code == 0:
            status = "OK"
            print(f"    ✅ 完成，耗时 {elapsed:.1f}s")
        else:
            status = "FAIL"
            print(f"    ❌ 失败（exit={code}），耗时 {elapsed:.1f}s，日志: {log_path}")
            tail = tail_file(log_path)
            if tail:
                print("    ---- 日志尾部 ----")
                for line in tail.splitlines():
                    print(f"    {line}")
            if args.fail_fast:
                results.append((i, step, status, elapsed, log_path))
                print("\n--fail-fast：已停止后续步骤。")
                break
        results.append((i, step, status, elapsed, log_path))

    wait = time.time() - begin
    print("\n" + "=" * 88)
    print("📊 执行结果汇总")
    print("=" * 88)
    ok = sum(1 for r in results if r[2] == "OK")
    fail = sum(1 for r in results if r[2] == "FAIL")
    skip_n = sum(1 for r in results if r[2] == "SKIP")
    for i, step, status, elapsed, log_path in results:
        flag = {"OK": "✅", "FAIL": "❌", "SKIP": "⏭"}[status]
        print(f"  {flag} {i:>2}. {step.desc:<28} {step.script:<44} {elapsed:>8.1f}s")
    print(f"\n   成功 {ok} / 失败 {fail} / 跳过 {skip_n}，总耗时 {wait:.1f}s")
    print(f"   日志目录: {log_dir}")

    if fail:
        print("   ⚠️ 存在失败步骤，可单独重跑对应脚本排查。")
        return 1
    print("   🎉 全部完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
