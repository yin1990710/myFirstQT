#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""更新核心宽基指数成分股到 index_member_t。

数据来源：Tushare index_weight（月度成分与权重），取最近可用月份。
用于大盘指标概览页「核心宽基指数成分股涨跌统计」：
  成分股当日涨跌幅中位数、上涨/下跌家数与涨跌比。

用法：
  python3 update_index_member.py             # 更新四大宽基指数
  python3 update_index_member.py 000300.SH   # 仅更新指定指数
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from module_mysql_connection import get_mysql_connection, close_connection

import pandas as pd
import tushare as ts

TUSHARE_TOKEN = '228556619d635e28811329f4ecf6c70ae9ab57cc7a4e4d9b3b540ff3'

# 核心宽基指数（与页面口径一致）
INDICES = [
    ('000300.SH', '沪深300'),
    ('000905.SH', '中证500'),
    ('000852.SH', '中证1000'),
    ('932000.CSI', '中证2000'),
]


def ensure_table(conn):
    """创建指数成分股表（与 stock_daily_t 使用相同的排序规则，便于 JOIN）。"""
    sql = """
    CREATE TABLE IF NOT EXISTS index_member_t (
        index_code VARCHAR(20) NOT NULL COMMENT '指数代码',
        index_name VARCHAR(40) DEFAULT NULL COMMENT '指数名称',
        ts_code VARCHAR(20) NOT NULL COMMENT '成分股代码',
        weight DECIMAL(10, 4) DEFAULT NULL COMMENT '权重(%)',
        trade_date VARCHAR(8) DEFAULT NULL COMMENT '权重月份日期(YYYYMMDD)',
        update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP COMMENT '数据更新时间',
        PRIMARY KEY (index_code, ts_code),
        KEY idx_index_member_ts_code (ts_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def fetch_latest_weight(pro, index_code, lookback_days=200):
    """取该指数最近一个可用月份的成分与权重，返回 (trade_date, DataFrame)。"""
    end = datetime.now().date()
    start = end - timedelta(days=lookback_days)
    df = pro.index_weight(index_code=index_code,
                          start_date=start.strftime('%Y%m%d'),
                          end_date=end.strftime('%Y%m%d'))
    if df is None or df.empty:
        return None, None
    latest = str(df['trade_date'].max())
    sub = df[df['trade_date'] == latest].drop_duplicates(subset=['con_code'])
    return latest, sub


def main():
    wanted = [c.strip().upper() for c in sys.argv[1:] if c.strip()]
    targets = [p for p in INDICES if not wanted or p[0] in wanted]
    if not targets:
        raise SystemExit('❌ 未匹配到要更新的指数，可选：' + ', '.join(c for c, _ in INDICES))

    conn = get_mysql_connection()
    if not conn:
        raise SystemExit('❌ 数据库连接失败')
    pro = ts.pro_api(TUSHARE_TOKEN)
    try:
        ensure_table(conn)
        with conn.cursor() as cur:
            for code, name in targets:
                try:
                    latest, df = fetch_latest_weight(pro, code)
                except Exception as e:
                    print(f'❌ {code} {name} 获取失败: {e}')
                    continue
                if df is None or df.empty:
                    print(f'⚠️ {code} {name} 无成分数据，跳过')
                    continue
                rows = []
                for r in df.to_dict('records'):
                    w = r.get('weight')
                    rows.append((code, name, str(r.get('con_code')),
                                 float(w) if pd.notna(w) else None, latest))
                cur.execute("DELETE FROM index_member_t WHERE index_code = %s", (code,))
                cur.executemany(
                    "INSERT INTO index_member_t "
                    "(index_code, index_name, ts_code, weight, trade_date) "
                    "VALUES (%s, %s, %s, %s, %s)", rows)
                conn.commit()
                print(f'✅ {code} {name}: {len(rows)} 只成分股（权重日期 {latest}）')
    finally:
        close_connection(conn)


if __name__ == '__main__':
    main()
