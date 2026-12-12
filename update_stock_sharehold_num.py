#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""获取 A 股股东人数并写入 stock_sharehold_num_t。

数据来源（Tushare）:
  - 股东人数: https://tushare.pro/document/2?doc_id=166  stk_holdernumber

用法:
  python update_stock_sharehold_num.py                          # 默认最近 15 个自然日
  python update_stock_sharehold_num.py --days 30                 # 回补最近 30 个自然日
  python update_stock_sharehold_num.py --start 20260101 --end 20261231
  python update_stock_sharehold_num.py --ts-code 300124.SZ       # 仅指定股票
"""

import argparse
import os
import sys
import time
from datetime import date, timedelta

import tushare as ts

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from module_mysql_connection import get_mysql_connection, close_connection

TS_TOKEN = '228556619d635e28811329f4ecf6c70ae9ab57cc7a4e4d9b3b540ff3'
PAGE_SIZE = 2000
MAX_RETRY = 3

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS stock_sharehold_num_t (
    ts_code VARCHAR(20) NOT NULL COMMENT '股票代码',
    ann_date VARCHAR(8) DEFAULT NULL COMMENT '公告日期',
    end_date VARCHAR(8) NOT NULL COMMENT '报告期/统计截止日',
    holder_num BIGINT DEFAULT NULL COMMENT '股东人数',
    update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP COMMENT '数据更新时间',
    PRIMARY KEY (ts_code, end_date),
    KEY idx_end_date (end_date),
    KEY idx_ts_code (ts_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='股东人数';
"""

INSERT_SQL = """
INSERT INTO stock_sharehold_num_t (ts_code, ann_date, end_date, holder_num)
VALUES (%s, %s, %s, %s)
ON DUPLICATE KEY UPDATE ann_date=VALUES(ann_date), holder_num=VALUES(holder_num)
"""


def ensure_table(conn):
    """建表（已存在则跳过）。"""
    with conn.cursor() as cur:
        cur.execute(CREATE_SQL)
    conn.commit()
    print('✅ 表 stock_sharehold_num_t 已就绪')


def _text(v):
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() == 'nan':
        return None
    return s


def _int(v):
    try:
        if v is None:
            return None
        f = float(v)
        return None if f != f else int(f)      # NaN -> None
    except (TypeError, ValueError):
        return None


def fetch_page(pro, start, end, offset, limit, ts_code=None):
    last_err = None
    for attempt in range(1, MAX_RETRY + 1):
        try:
            kw = {'start_date': start, 'end_date': end, 'offset': offset, 'limit': limit}
            if ts_code:
                kw['ts_code'] = ts_code
            return pro.stk_holdernumber(**kw)
        except Exception as e:
            last_err = e
            print(f'  重试 {attempt}/{MAX_RETRY} (offset={offset}): {e}')
            time.sleep(2 * attempt)
    raise last_err


def sync_range(conn, pro, start, end, page_size, max_pages=0, ts_code=None):
    """分页拉取区间内股东人数并写入，返回 (写入行数, 页数)。"""
    offset, total, pages = 0, 0, 0
    while True:
        df = fetch_page(pro, start, end, offset, page_size, ts_code)
        if df is None or df.empty:
            break
        rows = []
        for _, r in df.iterrows():
            code = _text(r.get('ts_code'))
            ed = _text(r.get('end_date'))
            if not code or not ed:
                continue
            rows.append((code, _text(r.get('ann_date')), ed, _int(r.get('holder_num'))))
        if rows:
            with conn.cursor() as cur:
                cur.executemany(INSERT_SQL, rows)
            conn.commit()
            total += len(rows)
        pages += 1
        got = len(df)
        offset += got
        print(f'  第 {pages} 页: {got} 条，累计 {total} 条')
        if got < page_size:
            break
        if max_pages and pages >= max_pages:
            print(f'  已达到最大页数限制 {max_pages}，提前结束')
            break
    return total, pages


def main():
    parser = argparse.ArgumentParser(description='获取股东人数并写入 stock_sharehold_num_t')
    parser.add_argument('--start', help='开始日期 YYYYMMDD（默认按 --days 回溯）')
    parser.add_argument('--end', help='结束日期 YYYYMMDD（默认今天）')
    parser.add_argument('--days', type=int, default=15, help='回补最近 N 个自然日（默认 15）')
    parser.add_argument('--ts-code', help='仅同步指定股票代码')
    parser.add_argument('--limit', type=int, default=PAGE_SIZE, help='每页条数（默认 2000）')
    parser.add_argument('--max-pages', type=int, default=0, help='最多拉取页数（0=不限，调试用）')
    args = parser.parse_args()

    end = args.end or date.today().strftime('%Y%m%d')
    start = args.start or (date.today() - timedelta(days=max(1, args.days) - 1)).strftime('%Y%m%d')
    if start > end:
        raise SystemExit(f'❌ 开始日期 {start} 晚于结束日期 {end}')
    print(f'📅 同步区间: {start} ~ {end}')
    if args.ts_code:
        print(f'📌 指定股票: {args.ts_code}')

    conn = get_mysql_connection()
    if not conn:
        raise SystemExit('❌ 数据库连接失败')

    pro = ts.pro_api(TS_TOKEN)
    try:
        ensure_table(conn)
        total, pages = sync_range(conn, pro, start, end, max(1, args.limit),
                                  args.max_pages, args.ts_code)
        print(f'🎉 完成：{pages} 页 / 共写入 {total} 条股东人数记录')
    finally:
        close_connection(conn)


if __name__ == '__main__':
    main()
