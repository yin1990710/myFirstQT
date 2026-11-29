"""中枢结构 SVG 渲染：叠加K线、笔、中枢区间与买卖点。"""

from __future__ import annotations

from typing import List

from .core import ChanResult, RawBar

WIDTH, HEIGHT = 1280, 700
PAD_LEFT, PAD_RIGHT, PAD_TOP, PAD_BOTTOM = 64, 24, 72, 56

UP_COLOR = '#d93025'      # 阳线（A股红涨）
DOWN_COLOR = '#0f9d58'    # 阴线
STROKE_COLOR = '#2b6cb0'  # 笔
PIVOT_COLOR = '#d69e2e'   # 中枢

GRID_LEVELS = 5


def _esc(text: str) -> str:
    return (str(text).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;'))


def render_svg(bars: List[RawBar], res: ChanResult, code: str, path: str) -> str:
    """把识别结果画成 SVG 并写入 path，返回 path。"""
    if not bars:
        raise ValueError('没有K线数据，无法绘图')

    plot_w = WIDTH - PAD_LEFT - PAD_RIGHT
    plot_h = HEIGHT - PAD_TOP - PAD_BOTTOM

    lows = [b.low for b in bars]
    highs = [b.high for b in bars]
    p_min, p_max = min(lows), max(highs)
    if p_max <= p_min:
        p_max = p_min + 1e-6
    span = p_max - p_min

    n = len(bars)
    step = plot_w / max(n - 1, 1)
    half_body = max(step * 0.32, 0.6)

    date_x = {b.date: PAD_LEFT + i * step for i, b in enumerate(bars)}

    def y_of(price: float) -> float:
        return PAD_TOP + (p_max - price) / span * plot_h

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" font-family="PingFang SC, Microsoft YaHei, sans-serif">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#ffffff"/>',
        f'<text x="{PAD_LEFT}" y="30" font-size="18" font-weight="600" fill="#1f2430">'
        f'{_esc(code)}  缠论中枢结构</text>',
        f'<text x="{PAD_LEFT}" y="52" font-size="12" fill="#666">'
        f'{_esc(bars[0].date)} ~ {_esc(bars[-1].date)}　原始K线 {len(bars)} 根　'
        f'笔 {len(res.strokes)} 段　中枢 {len(res.pivots)} 个　分型 {len(res.fenxing)} 个</text>',
        f'<text x="{WIDTH - PAD_RIGHT}" y="30" text-anchor="end" font-size="12" fill="#1a73e8">'
        f'{_esc(res.trend)}</text>',
    ]

    # 网格与价格刻度
    for i in range(GRID_LEVELS + 1):
        price = p_max - span * i / GRID_LEVELS
        y = y_of(price)
        parts.append(f'<line x1="{PAD_LEFT}" y1="{y:.1f}" x2="{WIDTH - PAD_RIGHT}" '
                     f'y2="{y:.1f}" stroke="#eef0f4" stroke-width="1"/>')
        parts.append(f'<text x="{PAD_LEFT - 8}" y="{y + 4:.1f}" text-anchor="end" '
                     f'font-size="11" fill="#999">{price:.2f}</text>')

    # K线
    for i, b in enumerate(bars):
        x = PAD_LEFT + i * step
        color = UP_COLOR if b.close >= b.open else DOWN_COLOR
        parts.append(f'<line x1="{x:.1f}" y1="{y_of(b.high):.1f}" '
                     f'x2="{x:.1f}" y2="{y_of(b.low):.1f}" stroke="{color}" stroke-width="1"/>')
        top, bottom = y_of(max(b.open, b.close)), y_of(min(b.open, b.close))
        body_h = max(bottom - top, 1.0)
        parts.append(f'<rect x="{x - half_body:.1f}" y="{top:.1f}" '
                     f'width="{half_body * 2:.1f}" height="{body_h:.1f}" fill="{color}"/>')

    # 笔
    if res.strokes:
        points = [(res.strokes[0].start.date, res.strokes[0].start.price)]
        points += [(s.end.date, s.end.price) for s in res.strokes]
        coords = ' '.join(
            f'{date_x.get(d, PAD_LEFT):.1f},{y_of(p):.1f}' for d, p in points
            if d in date_x
        )
        parts.append(f'<polyline points="{coords}" fill="none" stroke="{STROKE_COLOR}" '
                     f'stroke-width="1.6" stroke-linejoin="round" opacity="0.85"/>')

    # 中枢区间
    for p in res.pivots:
        x1 = date_x.get(p.start_date, PAD_LEFT)
        x2 = date_x.get(p.end_date, PAD_LEFT)
        y_top, y_bottom = y_of(p.zg), y_of(p.zd)
        parts.append(f'<rect x="{x1:.1f}" y="{y_top:.1f}" width="{max(x2 - x1, 1):.1f}" '
                     f'height="{max(y_bottom - y_top, 1):.1f}" fill="{PIVOT_COLOR}" '
                     f'fill-opacity="0.16" stroke="{PIVOT_COLOR}" stroke-dasharray="4 3"/>')
        label_x, anchor = x2 + 3, 'start'
        if label_x + 44 > WIDTH - PAD_RIGHT:      # 靠近右边界时改为向左标注，避免被裁切
            label_x, anchor = x2 - 3, 'end'
        parts.append(f'<text x="{label_x:.1f}" y="{y_top + 11:.1f}" text-anchor="{anchor}" '
                     f'font-size="10" fill="{PIVOT_COLOR}">中枢{p.seq}</text>')

    # 买卖点
    for s in res.signals:
        x = date_x.get(s.date)
        if x is None:
            continue
        y = y_of(s.price)
        is_buy = s.kind.startswith('B')
        color = UP_COLOR if is_buy else DOWN_COLOR
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{color}"/>')
        dy = -7 if is_buy else 13
        parts.append(f'<text x="{x:.1f}" y="{y + dy:.1f}" text-anchor="middle" '
                     f'font-size="10" font-weight="600" fill="{color}">{s.kind}</text>')

    # 日期刻度（首尾贴边，避免文字超出画布）
    for idx in (0, n // 2, n - 1):
        x = PAD_LEFT + idx * step
        anchor, tx = 'middle', x
        if idx == 0:
            anchor, tx = 'start', PAD_LEFT
        elif idx == n - 1:
            anchor, tx = 'end', WIDTH - PAD_RIGHT
        parts.append(f'<line x1="{x:.1f}" y1="{PAD_TOP}" x2="{x:.1f}" '
                     f'y2="{PAD_TOP + plot_h}" stroke="#f5f6f8" stroke-width="1"/>')
        parts.append(f'<text x="{tx:.1f}" y="{HEIGHT - 30}" text-anchor="{anchor}" '
                     f'font-size="11" fill="#999">{_esc(bars[idx].date)}</text>')
    parts.append(f'<text x="{PAD_LEFT}" y="{HEIGHT - 10}" font-size="11" fill="#999">'
                 f'红=上涨K线　绿=下跌K线　蓝线=笔　黄框=中枢　B/S=买卖点</text>')

    parts.append('</svg>')

    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    return path
