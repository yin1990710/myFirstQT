"""中枢识别的数据访问层：从 MySQL 读取股票日线，转成 RawBar。"""

from __future__ import annotations

from typing import List, Optional

from .core import RawBar

DEFAULT_MIN_BARS = 300

# 代码前缀 -> 交易所，用于纠正写错的代码后缀（如 000400.SH 应为 000400.SZ）
_EXCHANGE_BY_PREFIX = (
    ('6', 'SH'),
    ('0', 'SZ'),
    ('3', 'SZ'),
    ('4', 'BJ'),
    ('8', 'BJ'),
)


def get_conn():
    """获取 MySQL 连接，失败抛异常（避免静默返回空数据）。"""
    from module_mysql_connection import get_mysql_connection

    conn = get_mysql_connection()
    if not conn:
        raise RuntimeError('数据库连接失败，请检查 module_mysql_connection 的配置')
    return conn


def list_codes(conn, min_bars: int = DEFAULT_MIN_BARS) -> List[str]:
    """返回历史K线数量不少于 min_bars 的股票代码。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ts_code FROM stock_daily_t "
            "GROUP BY ts_code HAVING COUNT(*) >= %s ORDER BY ts_code",
            (min_bars,),
        )
        return [r['ts_code'] for r in cur.fetchall()]


def guess_code(code: str) -> str:
    """按代码前缀推断交易所后缀，如 000400 -> 000400.SZ。"""
    bare = code.split('.')[0]
    for prefix, exchange in _EXCHANGE_BY_PREFIX:
        if bare.startswith(prefix):
            return f'{bare}.{exchange}'
    return code


def _fetch(conn, code: str, start, end) -> List[dict]:
    sql = "SELECT trade_date, open, high, low, close, vol FROM stock_daily_t WHERE ts_code = %s"
    params = [code]
    if start:
        sql += " AND trade_date >= %s"
        params.append(str(start))
    if end:
        sql += " AND trade_date <= %s"
        params.append(str(end))
    sql += " ORDER BY trade_date"
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        return cur.fetchall()


def load_bars(
    code: str,
    start: Optional[str] = None,
    end: Optional[str] = None,
    conn=None,
) -> List[RawBar]:
    """读取指定股票日线，返回按日期升序的 RawBar 列表。

    code 支持带后缀（000400.SZ）或不带后缀（000400）。
    若带后缀查询不到数据，会按代码前缀纠正后缀重试一次，
    避免 000400.SH 这类写成深市代码却挂沪市后缀的情况静默返回空。
    """
    own_conn = conn is None
    if own_conn:
        conn = get_conn()
    try:
        rows = _fetch(conn, code, start, end)
        if not rows and '.' in code:
            fixed = guess_code(code)
            if fixed != code:
                rows = _fetch(conn, fixed, start, end)
                if rows:
                    print(f"[提示] {code} 无行情，已按代码前缀改用 {fixed}")
    finally:
        if own_conn:
            conn.close()

    bars: List[RawBar] = []
    for r in rows:
        if None in (r['open'], r['high'], r['low'], r['close']):
            continue
        bars.append(RawBar(
            date=str(r['trade_date']),
            open=float(r['open']),
            high=float(r['high']),
            low=float(r['low']),
            close=float(r['close']),
            vol=float(r['vol'] or 0.0),
            src_index=len(bars),
        ))
    return bars
