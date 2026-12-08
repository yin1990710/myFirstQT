#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""计算并保存核心宽基指数成分股涨跌统计（index_breadth_daily_t）。

指标：
  - 成分股数、上涨家数、下跌家数、平盘家数
  - 涨跌幅中位数（成分股当日 pct_chg 的中位数）
  - 涨跌比（上涨家数 / 下跌家数，无下跌时为 NULL）
数据来源：index_member_t（成分股）× stock_daily_t（日行情）。

用法：
  python3 update_index_breadth.py                # 默认更新最近 1 个交易日
  python3 update_index_breadth.py 320            # 回补最近 320 个交易日
  python3 update_index_breadth.py 320 000300.SH  # 指定指数
"""

import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from module_mysql_connection import get_mysql_connection, close_connection

INDICES = [
    ('000300.SH', '沪深300'),
    ('000905.SH', '中证500'),
    ('000852.SH', '中证1000'),
    ('932000.CSI', '中证2000'),
]


def ensure_table(conn):
    """创建指数成分股涨跌统计日表。"""
    sql = """
    CREATE TABLE IF NOT EXISTS index_breadth_daily_t (
        trade_date VARCHAR(8) NOT NULL COMMENT '交易日 YYYYMMDD',
        index_code VARCHAR(20) NOT NULL COMMENT '指数代码',
        index_name VARCHAR(40) DEFAULT NULL COMMENT '指数名称',
        stock_count INT DEFAULT 0 COMMENT '参与统计的成分股数',
        up_count INT DEFAULT 0 COMMENT '上涨家数',
        down_count INT DEFAULT 0 COMMENT '下跌家数',
        flat_count INT DEFAULT 0 COMMENT '平盘家数',
        median_pct DECIMAL(10, 4) DEFAULT NULL COMMENT '涨跌幅中位数(%)',
        ratio DECIMAL(10, 4) DEFAULT NULL COMMENT '涨跌比=上涨/下跌',
        update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP COMMENT '数据更新时间',
        PRIMARY KEY (trade_date, index_code),
        KEY idx_breadth_index_date (index_code, trade_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def recent_trade_dates(conn, days):
    """最近 N 个有行情的交易日（升序）。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT trade_date FROM stock_daily_t "
            "ORDER BY trade_date DESC LIMIT %s", (days,))
        dates = [str(r['trade_date']) for r in cur.fetchall()]
    return sorted(dates)


def calc_stats(vals):
    """由涨跌幅列表计算统计指标。"""
    vals = sorted(vals)
    n = len(vals)
    if not n:
        return None
    mid = n // 2
    median = vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2
    up = sum(1 for v in vals if v > 0)
    down = sum(1 for v in vals if v < 0)
    return {
        'stock_count': n, 'up': up, 'down': down, 'flat': n - up - down,
        'median_pct': round(median, 4),
        'ratio': round(up / down, 4) if down else None,
    }


def load_pct_by_date(conn, index_code, start_date):
    """读取某指数成分股在指定日期之后的全部涨跌幅，按交易日分组。"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT d.trade_date, d.pct_chg
            FROM stock_daily_t d
            JOIN index_member_t m ON m.ts_code = d.ts_code
            WHERE m.index_code = %s AND d.trade_date >= %s AND d.pct_chg IS NOT NULL
            ORDER BY d.trade_date
        """, (index_code, start_date))
        grouped = {}
        for r in cur.fetchall():
            grouped.setdefault(str(r['trade_date']), []).append(float(r['pct_chg']))
    return grouped


def main():
    days = 1
    wanted = []
    for arg in sys.argv[1:]:
        arg = arg.strip()
        if not arg:
            continue
        if arg.isdigit():
            days = max(1, min(int(arg), 1200))
        else:
            wanted.append(arg.upper())
    targets = [p for p in INDICES if not wanted or p[0] in wanted]
    if not targets:
        raise SystemExit('❌ 未匹配到指数，可选：' + ', '.join(c for c, _ in INDICES))

    conn = get_mysql_connection()
    if not conn:
        raise SystemExit('❌ 数据库连接失败')
    try:
        ensure_table(conn)
        dates = recent_trade_dates(conn, days)
        if not dates:
            raise SystemExit('⚠️ stock_daily_t 暂无行情数据')
        start = dates[0]
        print(f'📅 统计区间：{start} ~ {dates[-1]}（{len(dates)} 个交易日）')
        total = 0
        for code, name in targets:
            grouped = load_pct_by_date(conn, code, start)
            rows = []
            for d in dates:
                stats = calc_stats(grouped.get(d, []))
                if not stats:
                    continue
                rows.append((d, code, name, stats['stock_count'], stats['up'],
                             stats['down'], stats['flat'], stats['median_pct'],
                             stats['ratio']))
            if not rows:
                print(f'⚠️ {code} {name} 无成分股行情，跳过')
                continue
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO index_breadth_daily_t "
                    "(trade_date, index_code, index_name, stock_count, up_count, "
                    " down_count, flat_count, median_pct, ratio) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE index_name=VALUES(index_name), "
                    "stock_count=VALUES(stock_count), up_count=VALUES(up_count), "
                    "down_count=VALUES(down_count), flat_count=VALUES(flat_count), "
                    "median_pct=VALUES(median_pct), ratio=VALUES(ratio)",
                    rows)
            conn.commit()
            total += len(rows)
            print(f'✅ {code} {name}: {len(rows)} 个交易日')
        print(f'🎉 完成，共写入/更新 {total} 条指数涨跌统计')
    finally:
        close_connection(conn)


if __name__ == '__main__':
    main()
