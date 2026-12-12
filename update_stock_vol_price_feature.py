#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""计算并保存个股量价趋势特征（stock_vol_price_feature_t）。

特征：
  - is_volume_surge 是否放量：当日成交额 > 前10个交易日平均成交额 × 1.5，是则1否则0
    （前10个交易日均值不含当日；不足10个交易日按实际可得天数平均，无前序数据则为0）
  - is_up          是否上涨：当日收盘价 > 当日开盘价，是则1否则0
数据来源：stock_daily_t（个股日行情）。

用法：
  python3 update_stock_vol_price_feature.py                            # 默认最近 1 个交易日
  python3 update_stock_vol_price_feature.py --end 20261211              # 仅该日
  python3 update_stock_vol_price_feature.py --start 20261201 --end 20261211
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from module_mysql_connection import get_mysql_connection, close_connection

VOL_SURGE_RATIO = 1.5       # 放量阈值：当日成交额超过前 N 日均值的倍数
PREV_DAYS = 10              # 前 N 个交易日均量（不含当日）
LOOKBACK_NATURAL_DAYS = 30  # 子查询向前回看的自然日，确保覆盖前 N 个交易日窗口


def ensure_table(conn):
    """创建个股量价趋势特征日表。"""
    sql = """
    CREATE TABLE IF NOT EXISTS stock_vol_price_feature_t (
        ts_code VARCHAR(20) NOT NULL COMMENT '股票代码',
        trade_date VARCHAR(8) NOT NULL COMMENT '交易日 YYYYMMDD',
        is_volume_surge TINYINT NOT NULL DEFAULT 0
            COMMENT '是否放量：当日成交额>前10个交易日平均成交额*1.5 为1否则0',
        is_up TINYINT NOT NULL DEFAULT 0
            COMMENT '是否上涨：当日收盘价>开盘价 为1否则0',
        update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP COMMENT '数据更新时间',
        PRIMARY KEY (ts_code, trade_date),
        KEY idx_trade_date (trade_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def latest_trade_date(conn):
    """库内最新交易日（YYYYMMDD）。"""
    with conn.cursor() as cur:
        cur.execute("SELECT MAX(trade_date) d FROM stock_daily_t")
        row = cur.fetchone()
    return str(row['d']) if row and row['d'] else None


def calc_features(conn, start, end):
    """计算 [start, end] 内所有股票的放量/上涨特征。

    子查询向前回看 LOOKBACK_NATURAL_DAYS 自然日，仅用于让窗口函数拿到完整的前
    PREV_DAYS 个交易日均值；外层再过滤出目标区间，避免每日全表窗口计算。
    """
    lower = (datetime.strptime(start, '%Y%m%d').date()
             - timedelta(days=LOOKBACK_NATURAL_DAYS)).strftime('%Y%m%d')
    sql = f"""
        SELECT ts_code, trade_date,
               CASE WHEN avg_prev_amount IS NOT NULL AND avg_prev_amount > 0
                         AND amount > avg_prev_amount * {VOL_SURGE_RATIO}
                    THEN 1 ELSE 0 END AS is_volume_surge,
               CASE WHEN close > open THEN 1 ELSE 0 END AS is_up
        FROM (
            SELECT ts_code, trade_date, open, close, amount,
                   AVG(amount) OVER (
                       PARTITION BY ts_code ORDER BY trade_date
                       ROWS BETWEEN {PREV_DAYS} PRECEDING AND 1 PRECEDING
                   ) AS avg_prev_amount
            FROM stock_daily_t
            WHERE trade_date >= %s AND trade_date <= %s
        ) t
        WHERE trade_date >= %s AND trade_date <= %s
    """
    with conn.cursor() as cur:
        cur.execute(sql, (lower, end, start, end))
        return cur.fetchall()


def save_rows(conn, rows):
    """批量写入/更新特征表。"""
    data = [(r['ts_code'], str(r['trade_date']),
             int(r['is_volume_surge']), int(r['is_up'])) for r in rows]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO stock_vol_price_feature_t "
            "(ts_code, trade_date, is_volume_surge, is_up) VALUES (%s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE is_volume_surge=VALUES(is_volume_surge), "
            "is_up=VALUES(is_up)", data)
    conn.commit()


def main():
    ap = argparse.ArgumentParser(description='计算个股量价趋势特征（放量/上涨）')
    ap.add_argument('--start', help='开始交易日 YYYYMMDD（缺省=end，即最近1个交易日）')
    ap.add_argument('--end', help='结束交易日 YYYYMMDD（缺省=库内最新交易日）')
    args = ap.parse_args()

    conn = get_mysql_connection()
    if not conn:
        raise SystemExit('❌ 数据库连接失败')
    try:
        ensure_table(conn)
        end = args.end or latest_trade_date(conn)
        if not end:
            raise SystemExit('⚠️ stock_daily_t 暂无行情数据')
        start = args.start or end
        if start > end:
            raise SystemExit(f'❌ 起始日期 {start} 晚于结束日期 {end}')
        print(f'📅 计算区间：{start} ~ {end}')
        rows = calc_features(conn, start, end)
        if not rows:
            print('⚠️ 区间内无行情数据')
            return
        save_rows(conn, rows)
        surge = sum(1 for r in rows if int(r['is_volume_surge']) == 1)
        up = sum(1 for r in rows if int(r['is_up']) == 1)
        print(f'🎉 完成，写入/更新 {len(rows)} 条；其中放量 {surge} 条、上涨 {up} 条')
    finally:
        close_connection(conn)


if __name__ == '__main__':
    main()
