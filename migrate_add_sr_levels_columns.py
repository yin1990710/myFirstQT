#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性迁移：为 stock_daily_t 增加压力位/支撑位两列（幂等，可重复执行）。"""

from module_mysql_connection import get_mysql_connection, close_connection

# 列名 -> ALTER 子句
COLUMNS = [
    ('resistance_levels',
     "ADD COLUMN `resistance_levels` TEXT NULL COMMENT '压力位列表(JSON数组)' AFTER `short_strength_score`"),
    ('support_levels',
     "ADD COLUMN `support_levels` TEXT NULL COMMENT '支撑位列表(JSON数组)' AFTER `resistance_levels`"),
]


def main():
    conn = get_mysql_connection()
    if not conn:
        raise SystemExit('数据库连接失败，未执行迁移')

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COLUMN_NAME
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'stock_daily_t'
                """
            )
            existing = {row['COLUMN_NAME'] for row in cur.fetchall()}

            for name, clause in COLUMNS:
                if name in existing:
                    print(f'跳过：{name} 已存在')
                    continue
                cur.execute(f'ALTER TABLE `stock_daily_t` {clause}')
                conn.commit()
                print(f'已新增：{name}')
    finally:
        close_connection(conn)


if __name__ == '__main__':
    main()
