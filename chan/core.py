"""
缠论中枢识别核心算法

设计原则
--------
1. 纯函数，不依赖数据库/绘图库，便于单元测试与接入既有模型（W23 / SSS）。
2. 全流程四步：K线包含处理 -> 顶底分型 -> 笔 -> 中枢（含演化）。
3. 所有关键阈值（min_gap 等）外置为参数，不写死在逻辑里。

坐标系说明
----------
本模块用「合并后K线序号 k_index」作为唯一时间轴刻度，而不是交易日序号。
这是缠论实现中最重要的约定：分型、笔、中枢的时间关系必须建立在去包含后的
K 线序列上，否则含包含关系的 K 线会导致分型误判。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------

@dataclass
class RawBar:
    """原始日线bar，按日期升序"""
    date: str
    open: float
    high: float
    low: float
    close: float
    vol: float = 0.0
    src_index: int = 0


@dataclass
class MergedBar:
    """去包含后的合并K线。high/low 为合并后的极值，date 取合并区间最后一根。"""
    date: str
    high: float
    low: float
    open: float
    close: float
    start_src: int
    end_src: int
    k_index: int = 0
    n_merged: int = 1

    @property
    def is_up(self) -> bool:
        return self.close >= self.open


@dataclass
class Fenxing:
    """分型。top 用 high 作 price，bottom 用 low 作 price。"""
    k_index: int
    kind: str          # 'top' | 'bottom'
    price: float
    date: str

    def __repr__(self) -> str:
        tag = "顶" if self.kind == "top" else "底"
        return f"<{tag} {self.date} {self.price:.2f}>"


@dataclass
class Stroke:
    """笔。方向 1=向上（底->顶），-1=向下（顶->底）。"""
    start: Fenxing
    end: Fenxing
    direction: int
    seq: int = 0

    @property
    def high(self) -> float:
        return max(self.start.price, self.end.price)

    @property
    def low(self) -> float:
        return min(self.start.price, self.end.price)

    @property
    def amplitude(self) -> float:
        return self.high - self.low

    @property
    def start_date(self) -> str:
        return self.start.date

    @property
    def end_date(self) -> str:
        return self.end.date

    def __repr__(self) -> str:
        arrow = "↑" if self.direction > 0 else "↓"
        return (f"<笔{self.seq}{arrow} {self.start.date}({self.start.price:.2f})"
                f"->{self.end.date}({self.end.price:.2f})>")


@dataclass
class Pivot:
    """
    中枢。
    zg/zd 为有效边界（至少三段重叠区），gg/dd 为中枢内极值，仅用于观察。
    区间关系一律用 zg/zd 判定，不用 gg/dd。
    """
    zg: float
    zd: float
    gg: float
    dd: float
    start_date: str
    end_date: str
    stroke_start: int      # 构成中枢的第一笔在 strokes 中的下标
    stroke_end: int        # 中枢内最后一笔的下标
    n_strokes: int = 3
    seq: int = 0
    state: str = "延伸"    # 延伸 | 扩展 | 新生
    trend: str = ""        # 相对前中枢的方向：上涨/下跌/盘整

    @property
    def height(self) -> float:
        return self.zg - self.zd

    @property
    def mid(self) -> float:
        return (self.zg + self.zd) / 2

    def overlaps(self, other: "Pivot") -> bool:
        return max(self.zd, other.zd) < min(self.zg, other.zg)

    def __repr__(self) -> str:
        return (f"<中枢{self.seq} [{self.zd:.2f}, {self.zg:.2f}] "
                f"{self.start_date}->{self.end_date} {self.n_strokes}笔 {self.state}>")


@dataclass
class Signal:
    """买卖点标记"""
    date: str
    kind: str          # B1/B2/B3/S1/S2/S3
    price: float
    pivot_seq: int
    note: str = ""


# --------------------------------------------------------------------------
# 第一步：K线包含处理
# --------------------------------------------------------------------------

def merge_bars(raw: List[RawBar]) -> List[MergedBar]:
    """
    消除包含关系。

    规则（缠论标准）：
      向上处理（前两根合并K线高点抬高）：取 max(high)、max(low)
      向下处理（高点降低）：取 min(high)、min(low)
    方向由「已合并序列的最后两根」决定，而非当前 bar 与最后一根比较，
    这一点决定了合并结果是否正确。
    """
    if not raw:
        return []

    merged: List[MergedBar] = [
        MergedBar(raw[0].date, raw[0].high, raw[0].low, raw[0].open,
                  raw[0].close, raw[0].src_index, raw[0].src_index)
    ]

    for bar in raw[1:]:
        last = merged[-1]
        has_inclusion = (
            (bar.high <= last.high and bar.low >= last.low)
            or (bar.high >= last.high and bar.low <= last.low)
        )

        if not has_inclusion:
            merged.append(MergedBar(bar.date, bar.high, bar.low, bar.open,
                                    bar.close, bar.src_index, bar.src_index))
            continue

        # 判定方向：需要至少两根已合并K线
        if len(merged) >= 2:
            direction = 1 if last.high > merged[-2].high else -1
        else:
            direction = 1 if bar.high > last.high else -1

        if direction > 0:
            new_high = max(last.high, bar.high)
            new_low = max(last.low, bar.low)
        else:
            new_high = min(last.high, bar.high)
            new_low = min(last.low, bar.low)

        last.high = round(new_high, 4)
        last.low = round(new_low, 4)
        last.close = bar.close
        last.date = bar.date
        last.end_src = bar.src_index
        last.n_merged += 1

    for i, m in enumerate(merged):
        m.k_index = i
    return merged


# --------------------------------------------------------------------------
# 第二步：顶底分型
# --------------------------------------------------------------------------

def find_fenxing(merged: List[MergedBar]) -> List[Fenxing]:
    """
    在去包含的K线上找严格顶/底分型。

    顶分型：中间K线的高点与低点同时是相邻三根中最高的。
    底分型：中间K线的高点与低点同时是相邻三根中最低的。
    去包含后 high 与 low 同向，两个条件等价，用 high/low 任一判断即可，
    这里同时校验以保证稳健。
    """
    out: List[Fenxing] = []
    for i in range(1, len(merged) - 1):
        a, b, c = merged[i - 1], merged[i], merged[i + 1]
        if b.high > a.high and b.high > c.high and b.low > a.low and b.low > c.low:
            out.append(Fenxing(i, "top", b.high, b.date))
        elif b.low < a.low and b.low < c.low and b.high < a.high and b.high < c.high:
            out.append(Fenxing(i, "bottom", b.low, b.date))
    return out


# --------------------------------------------------------------------------
# 第三步：构建笔
# --------------------------------------------------------------------------

def build_strokes(fx_list: List[Fenxing], min_gap: int = 4) -> List[Stroke]:
    """
    min_gap: 相邻顶底分型的 k_index 最小间隔。
             =4 表示两分型之间至少夹 1 根独立K线，即严格笔（一笔至少 5 根K线）。
             =3 为宽松笔，噪声更多但转折捕捉更灵敏。

    处理逻辑：
      同向分型 -> 取更极端者（顶取更高、底取更低），覆盖前一个
      异向分型 -> 间隔达标才成笔，否则跳过（视为假转折）
    """
    if len(fx_list) < 2:
        return []

    seq: List[Fenxing] = [fx_list[0]]
    for fx in fx_list[1:]:
        last = seq[-1]
        if fx.kind == last.kind:
            more_extreme = (
                (fx.kind == "top" and fx.price > last.price)
                or (fx.kind == "bottom" and fx.price < last.price)
            )
            if more_extreme:
                seq[-1] = fx
            continue

        if fx.k_index - last.k_index >= min_gap:
            seq.append(fx)

    strokes: List[Stroke] = []
    for i in range(len(seq) - 1):
        a, b = seq[i], seq[i + 1]
        strokes.append(Stroke(a, b, 1 if b.kind == "top" else -1, seq=i + 1))
    return strokes


# --------------------------------------------------------------------------
# 第四步：中枢识别
# --------------------------------------------------------------------------

def _overlap(a: Stroke, b: Stroke) -> Tuple[float, float]:
    """两笔的区间交集，返回 (下沿, 上沿)。下沿>=上沿 表示无交集。"""
    return max(a.low, b.low), min(a.high, b.high)


def find_pivots(
    strokes: List[Stroke],
    max_extend: int = 9,
) -> List[Pivot]:
    """
    识别中枢。

    构成条件：
      1) 连续三段次级别走势（本实现为笔）存在交集：ZG=min(g1,g2) > ZD=max(d1,d2)
      2) 第三段与 [ZD, ZG] 有重叠（用于确认，不能只用两段）
      3) 中枢成立后，后续笔若仍与区间有交集则纳入延伸（n_strokes 累加）

    中枢结束条件（二者取先）：
      a) 出现一笔完全脱离区间（low > ZG 或 high < ZD）
      b) 延伸段数达到 max_extend（默认 9），此时按缠论「9 段升级」处理：
         中枢标记为 state='升级'，并在截断点重新开始寻找更高级别中枢

    为什么必须有 b)：仅用 a) 判断时，若中枢区间较窄而单笔振幅较大（宽幅震荡），
    每一笔都会与区间相交，中枢会无限延伸。实测 688213.SH 在 [94,102.5] 的窄中枢
    上曾延伸 25 笔、跨度 1 年，导致后续买卖点全部失效。这是缠论实现最常见的坑。

    max_extend 可调：严格按原文取 9；若数据窗口短、想更灵敏可降到 6~7。
    """
    pivots: List[Pivot] = []
    n = len(strokes)
    i = 0

    while i + 2 < n:
        s1, s2, s3 = strokes[i], strokes[i + 1], strokes[i + 2]
        zd = max(s1.low, s2.low)
        zg = min(s1.high, s2.high)

        if zd >= zg:
            i += 1
            continue

        # 第三段确认：必须与区间有交集
        if max(s3.low, zd) >= min(s3.high, zg):
            i += 1
            continue

        gg = max(s1.high, s2.high, s3.high)
        dd = min(s1.low, s2.low, s3.low)
        j = i + 3
        while j < n and (j - i) < max_extend:
            s = strokes[j]
            if s.low > zg or s.high < zd:      # 完全脱离
                break
            gg = max(gg, s.high)
            dd = min(dd, s.low)
            j += 1

        hit_cap = (j - i) >= max_extend and j < n
        pivots.append(Pivot(
            zg=round(zg, 4), zd=round(zd, 4),
            gg=round(gg, 4), dd=round(dd, 4),
            start_date=strokes[i].start_date,
            end_date=strokes[j - 1].end_date,
            stroke_start=i, stroke_end=j - 1,
            n_strokes=j - i, seq=len(pivots) + 1,
            state="升级" if hit_cap else "延伸",
        ))
        # 从截断点继续寻找下一个中枢，而不是跳过整个延伸区
        i = max(j, i + 3)

    _classify_pivots(pivots)
    return pivots


def merge_pivots(
    pivots: List[Pivot],
    ratio: float = 0.85,
    max_total: int = 18,
) -> List[Pivot]:
    """
    合并高度重叠的相邻中枢（缠论「中枢扩展」的工程近似）。

    动机：9 段截断后，若价格结构未变，会在同一位置重新识别出一个区间几乎相同的
    中枢，造成中枢数量虚增。以 688213.SH 为例，[94,102.5] 与 [94.85,102.15] 重叠
    度 100%，实为同一震荡区，若不合并会把「盘整」误判为多中枢结构。

    ratio:     重叠高度 / 较小中枢高度，达到该比例才合并。默认 0.85。
               <0.8 会把相邻但不同的震荡区错误合并（实测 600177.SH 合并出
               214 根 K 线、覆盖近 10 个月的巨型中枢）。
    max_total: 合并后最大笔数，默认 18（= 2 × 9 段升级线）。
               两者需匹配：ratio 决定「该不该合」，max_total 决定「最多合到多大」。
               若 max_total 过小（如 12）会与 ratio 冲突，导致本该合并的高重叠
               中枢被拆开，反而更乱。

    合并结果取区间并集（zd 下移、zg 上移），对应级别提升后的实际波动范围。
    合并后 n_strokes 超过 9 是正常现象，表示该中枢已升级到更高级别。
    """
    if len(pivots) <= 1:
        return pivots

    out: List[Pivot] = [pivots[0]]
    for p in pivots[1:]:
        prev = out[-1]
        if p.overlaps(prev) and (prev.n_strokes + p.n_strokes) <= max_total:
            overlap = min(p.zg, prev.zg) - max(p.zd, prev.zd)
            base = min(p.height, prev.height)
            if base > 0 and overlap / base >= ratio:
                prev.zd = min(prev.zd, p.zd)
                prev.zg = max(prev.zg, p.zg)
                prev.dd = min(prev.dd, p.dd)
                prev.gg = max(prev.gg, p.gg)
                prev.end_date = p.end_date
                prev.stroke_end = p.stroke_end
                prev.n_strokes += p.n_strokes
                prev.state = "扩展合并"
                continue
        out.append(p)

    for i, p in enumerate(out):
        p.seq = i + 1
    _classify_pivots(out)
    return out


def _classify_pivots(pivots: List[Pivot]) -> None:
    """
    标注中枢之间相对位置关系（就地修改 trend 字段）。

    state 表示中枢自身状态（延伸/升级），由 find_pivots 决定，此处不改写。
    trend 表示与前一中枢的关系，这是判定走势类型的依据：
      盘整(扩展) -> 两中枢区间交叠，级别提升
      上涨(新生) -> 后中枢整体位于前中枢上方且不重叠，趋势成立
      下跌(新生) -> 反之
    """
    for k, p in enumerate(pivots):
        if k == 0:
            p.trend = "首中枢"
            continue
        prev = pivots[k - 1]
        if p.overlaps(prev):
            p.trend = "盘整(扩展)"
        elif p.zd > prev.zg:
            p.trend = "上涨(新生)"
        elif p.zg < prev.zd:
            p.trend = "下跌(新生)"
        else:
            p.trend = "盘整"


def classify_trend(pivots: List[Pivot]) -> str:
    """
    走势类型：由中枢数量与相对位置决定。

    严格趋势要求「所有相邻中枢同向且不重叠」（缠论原义）。
    但实盘中上涨段夹一个扩展中枢很常见，若一律判为「方向不一致」会导致
    全市场 65% 的标的落入同一类别、无法用于筛选（实测 4898 只中有 6635 条
    记录归为此类）。因此补充净方向判定作为次一级分类。
    """
    if not pivots:
        return "无中枢（走势未完成）"
    if len(pivots) == 1:
        return "盘整（单一中枢）"

    ups = sum(1 for p in pivots[1:] if p.trend.startswith("上涨"))
    downs = sum(1 for p in pivots[1:] if p.trend.startswith("下跌"))
    n = len(pivots)

    if downs == 0 and ups > 0:
        return f"上涨趋势（{n} 个中枢依次抬高）"
    if ups == 0 and downs > 0:
        return f"下跌趋势（{n} 个中枢依次降低）"

    net = ups - downs
    if net >= 2:
        return f"偏上涨（{n} 中枢，{ups}升/{downs}降）"
    if net <= -2:
        return f"偏下跌（{n} 中枢，{ups}升/{downs}降）"
    return f"盘整（{n} 中枢，{ups}升/{downs}降）"


# --------------------------------------------------------------------------
# 第五步：三类买卖点
# --------------------------------------------------------------------------

def find_signals(strokes: List[Stroke], pivots: List[Pivot]) -> List[Signal]:
    """
    只实现三买/三卖（依赖中枢边界，判定客观）与一类买卖点（依赖背驰，用简化力度比较）。

    三买：向上离开中枢后，回抽笔的 low 仍 > ZG
    三卖：向下离开中枢后，反抽笔的 high 仍 < ZD

    「离开」的判定用离开笔的**终点**突破 ZG/ZD，而不是整笔在区间外。
    原因：离开段起点通常在区间内，若要求 leave.low > ZG 会让绝大多数真实三买
    被漏掉（实测 688213/600177 全区间零信号即由此导致）。

    未实现二买二卖：其定义依赖「次级别回调不破前低」，在单一时间级别上
    无法严格表达，强行实现会得到大量伪信号。需要二买需引入次级别数据。
    """
    sigs: List[Signal] = []
    n = len(strokes)

    for p in pivots:
        leave_i = p.stroke_end + 1     # 离开笔
        pull_i = leave_i + 1           # 回抽笔
        if pull_i >= n:
            continue
        leave, pull = strokes[leave_i], strokes[pull_i]

        # 回抽方向必须与离开方向相反，否则不是回抽
        if leave.direction != -pull.direction:
            continue

        if leave.direction > 0 and leave.high > p.zg and pull.low > p.zg:
            sigs.append(Signal(pull.end_date, "B3", pull.end.price, p.seq,
                               f"向上离开后回抽不破 ZG={p.zg:.2f}"))
        elif leave.direction < 0 and leave.low < p.zd and pull.high < p.zd:
            sigs.append(Signal(pull.end_date, "S3", pull.end.price, p.seq,
                               f"向下离开后反抽不破 ZD={p.zd:.2f}"))

    # 一类买卖点：中枢前后同向笔的力度对比（简化版背驰）
    for p in pivots:
        a, b = p.stroke_start - 1, p.stroke_end + 1
        if a < 0 or b >= n:
            continue
        before, after = strokes[a], strokes[b]
        if before.direction != after.direction:
            continue
        if before.amplitude <= 0 or after.amplitude <= 0:
            continue
        ratio = after.amplitude / before.amplitude
        if after.direction < 0 and after.low < p.dd and ratio < 0.8:
            sigs.append(Signal(after.end_date, "B1", after.end.price, p.seq,
                               f"下跌力度衰减 幅度比 {ratio:.2f}"))
        elif after.direction > 0 and after.high > p.gg and ratio < 0.8:
            sigs.append(Signal(after.end_date, "S1", after.end.price, p.seq,
                               f"上涨力度衰减 幅度比 {ratio:.2f}"))

    sigs.sort(key=lambda s: s.date)
    return sigs


# --------------------------------------------------------------------------
# 统一入口
# --------------------------------------------------------------------------

@dataclass
class ChanResult:
    merged: List[MergedBar]
    fenxing: List[Fenxing]
    strokes: List[Stroke]
    pivots: List[Pivot]
    signals: List[Signal]
    trend: str
    n_raw: int = 0

    def summary(self) -> str:
        lines = [
            f"K线: 原始 {self.n_raw} 根 -> 合并后 {len(self.merged)} 根",
            f"分型={len(self.fenxing)} 笔={len(self.strokes)} 中枢={len(self.pivots)}",
            f"走势类型: {self.trend}",
        ]
        for p in self.pivots:
            lines.append(
                f"  中枢{p.seq}: [{p.zd:.2f}, {p.zg:.2f}] 高度{p.height:.2f} "
                f"{p.start_date}->{p.end_date} {p.n_strokes}笔 {p.state}/{p.trend}"
            )
        for s in self.signals:
            lines.append(f"  {s.kind} @ {s.date} {s.price:.2f}  {s.note}")
        return "\n".join(lines)


def analyze(
    raw: List[RawBar],
    min_gap: int = 4,
    max_extend: int = 9,
    merge_ratio: float = 0.7,
) -> ChanResult:
    """一次性跑完全流程。三个参数分别控制笔的严格度、中枢延伸上限、扩展合并阈值。"""
    merged = merge_bars(raw)
    fx = find_fenxing(merged)
    strokes = build_strokes(fx, min_gap=min_gap)
    pivots = find_pivots(strokes, max_extend=max_extend)
    pivots = merge_pivots(pivots, ratio=merge_ratio)
    signals = find_signals(strokes, pivots)
    return ChanResult(merged, fx, strokes, pivots, signals,
                      classify_trend(pivots), n_raw=len(raw))
