#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scan_db_wave23.py — 从本地 MySQL 扫描全部股票，筛出 2浪末/3浪初 信号并画波浪图
==============================================================================
数据源：stock_daily_db.stock_daily_t（tushare 风格日线，含 qfq_adj_factor 前复权因子）
筛选：analyze() 状态 ∈ {WAVE2_OBSERVE, WAVE2_END_SIGNAL, WAVE3_EARLY}
输出：outputs/wave23_charts/{code}_{phase}.png + outputs/wave23_selected_summary.csv
"""

import os
import sys

import numpy as np
import pandas as pd
import pymysql

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from select_wave23_scanner import analyze, PHASE_DESC

# ---------------- 连接配置 ----------------
DB = dict(host="localhost", port=3306, user="root",
          password="12345678", database="stock_daily_db", charset="utf8mb4")

OUT_DIR = "outputs/wave23_charts"
SUMMARY_CSV = "outputs/wave23_selected_summary.csv"
VALID_PHASES = ("WAVE2_OBSERVE", "WAVE2_END_SIGNAL", "WAVE3_EARLY")

# 中文显示
plt.rcParams["font.sans-serif"] = ["PingFang SC", "Hiragino Sans GB",
                                   "Arial Unicode MS", "STHeiti",
                                   "Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False
UP, DOWN = "#c0392b", "#1e8e5a"   # A股约定：涨红跌绿


def load_all() -> pd.DataFrame:
    conn = pymysql.connect(**DB)
    sql = """
        SELECT d.ts_code, d.trade_date, d.open, d.high, d.low, d.close,
               d.pre_close, d.vol
        FROM stock_daily_t d
        WHERE d.close IS NOT NULL AND d.vol IS NOT NULL AND d.vol > 0
        ORDER BY d.ts_code, d.trade_date
    """
    df = pd.read_sql(sql, conn)
    names = pd.read_sql("SELECT ts_code, stock_name FROM stock_info_t", conn)
    conn.close()
    df = df.merge(names, on="ts_code", how="left")
    df["date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d")
    df = df.rename(columns={"vol": "volume"})

    # ---- 链式复权（弃用稀疏的 qfq_adj_factor 列）----
    # pre_close 为交易所口径（已含除权除息），逐日环比连乘得到连续价格序列；
    # 种子取该股首日收盘价，保证近期价格 ≈ 真实现价。
    def chain_link(g: pd.DataFrame) -> pd.DataFrame:
        g = g.sort_values("date").reset_index(drop=True)
        ratio = (g["close"] / g["pre_close"]).replace([np.inf, -np.inf], np.nan)
        ratio = ratio.clip(0.4, 2.5).fillna(1.0)   # 防脏数据
        adj_close = g["close"].iloc[0] * ratio.cumprod()
        scale = adj_close / g["close"]
        out = g.copy()
        for c in ("open", "high", "low"):
            out[c] = g[c] * scale
        out["close"] = adj_close
        return out

    parts = []
    for _, g in df.groupby("ts_code", sort=False):
        parts.append(chain_link(g))
    out = pd.concat(parts, ignore_index=True)
    return out[["ts_code", "stock_name", "date", "open", "high", "low",
                "close", "volume"]]


def scan(df_all: pd.DataFrame):
    results = []
    codes = df_all["ts_code"].unique()
    print(f"共 {len(codes)} 只股票，开始扫描……")
    for i, (code, g) in enumerate(df_all.groupby("ts_code"), 1):
        g = g.reset_index(drop=True)
        name = g["stock_name"].iloc[0] if "stock_name" in g else ""
        try:
            r = analyze(g[["date", "open", "high", "low", "close", "volume"]],
                        name=f"{code} {name}")
        except Exception as e:
            r = {"name": f"{code} {name}", "phase": "ERROR",
                 "score": None, "checklist": {}, "detail": {"note": str(e)},
                 "events": [], "bars": len(g)}
        r["_df"] = g
        results.append(r)
        if i % 500 == 0:
            print(f"  …已扫描 {i}/{len(codes)}")
    return results


# ---------------- 波浪图绘制 ----------------
def plot_wave_chart(r: dict, path: str, last_n: int = 260):
    g = r["_df"]
    d = r["detail"]
    g = g.tail(last_n).reset_index(drop=True)
    x = np.arange(len(g))
    up = g["close"] >= g["open"]

    fig, (ax, axv) = plt.subplots(
        2, 1, figsize=(14, 7.5), dpi=150, sharex=True,
        gridspec_kw={"height_ratios": [3.2, 1]})
    fig.patch.set_facecolor("white")

    # K线（涨红跌绿）
    ax.vlines(x, g["low"], g["high"],
              color=np.where(up, UP, DOWN), linewidth=0.6, alpha=0.85)
    for xi, (o, c, is_up) in enumerate(zip(g["open"], g["close"], up)):
        col = UP if is_up else DOWN
        body_low, body_h = min(o, c), max(abs(c - o), 1e-9)
        ax.add_patch(Rectangle((xi - 0.35, body_low), 0.7, body_h,
                               facecolor="white" if is_up else col,
                               edgecolor=col, linewidth=0.5))
    # 均线
    ax.plot(x, g["close"].rolling(5).mean(), color="#d97706", lw=1.0, label="MA5")
    ax.plot(x, g["close"].rolling(30).mean(), color="#2563eb", lw=1.0, label="MA30")

    def idx_of(date_str):
        m = g.index[g["date"] == pd.Timestamp(date_str)]
        return int(m[0]) if len(m) else None

    # 波浪标注
    if "p0_date" in d:
        for key, label, col, dy in (
                ("p0", "0点 P0", "#444441", -14),
                ("t1", "1浪顶 T1", "#0C447C", 10),
                ("t2", "2浪低 T2", "#633806", -14)):
            xi = idx_of(d.get(f"{key}_date", ""))
            price = d.get(key)
            if xi is not None:
                ax.scatter([xi], [price], s=42, zorder=5, color=col,
                           edgecolor="white", linewidth=0.8)
                ax.annotate(f"{label} {price}", (xi, price),
                            xytext=(xi, price * (1 + dy / 300)),
                            fontsize=9, color=col, ha="center",
                            fontweight="bold")
    if "t1" in d:
        ax.axhline(d["t1"], color="#A32D2D", ls="--", lw=0.9, alpha=0.7)
        ax.text(len(g) - 2, d["t1"], f" 突破确认位 {d['t1']:.2f}",
                fontsize=8.5, color="#A32D2D", va="bottom", ha="right")

    title = (f"{r['name']}   状态：{r['phase']}"
             f"{'  评分 ' + str(r['score']) + '/100' if r.get('score') is not None else ''}")
    sub = (f"回撤 {d.get('retrace', 0):.1%}  时长比 {d.get('time_ratio', '-')}  "
           f"P0 {d.get('p0', '-')}  T1 {d.get('t1', '-')}  T2 {d.get('t2', '-')}")
    ax.set_title(f"{title}\n{sub}", fontsize=11, loc="left")
    ax.legend(loc="upper left", fontsize=9, frameon=False)
    ax.grid(alpha=0.25, lw=0.5)
    ax.set_ylabel("价格（前复权）")

    # 成交量
    axv.bar(x, g["volume"] / 1e4, width=0.7,
            color=np.where(up, UP, DOWN), alpha=0.75)
    axv.plot(x, g["volume"].rolling(5).mean() / 1e4,
             color="#d97706", lw=0.9, label="量MA5")
    axv.set_ylabel("成交量（万手）")
    axv.legend(loc="upper left", fontsize=8, frameon=False)
    axv.grid(alpha=0.25, lw=0.5)

    ticks = np.linspace(0, len(g) - 1, 8).astype(int)
    axv.set_xticks(ticks)
    axv.set_xticklabels([g["date"].iloc[t].strftime("%y-%m-%d") for t in ticks],
                        fontsize=8)
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    df_all = load_all()
    results = scan(df_all)

    from collections import Counter
    dist = Counter(r["phase"] for r in results)
    print("\n状态分布：", dict(dist))

    selected = [r for r in results if r["phase"] in VALID_PHASES]
    selected.sort(key=lambda r: (VALID_PHASES.index(r["phase"]),
                                 -(r.get("score") or 0)))
    print(f"满足条件（{'/'.join(VALID_PHASES)}）：{len(selected)} 只\n")

    rows = []
    for r in selected:
        d = r["detail"]
        safe = r["name"].split()[0].replace(".", "_")
        path = os.path.join(OUT_DIR, f"{safe}_{r['phase']}.png")
        try:
            plot_wave_chart(r, path)
        except Exception as e:
            print(f"  画图失败 {r['name']}: {e}")
            continue
        rows.append({
            "代码/名称": r["name"], "状态": r["phase"],
            "评分": r.get("score"), "回撤": d.get("retrace"),
            "时长比": d.get("time_ratio"), "P0": d.get("p0"),
            "T1": d.get("t1"), "T2": d.get("t2"),
            "触发位": round(d["t1"] * 1.002, 2) if "t1" in d else None,
            "图": path,
        })
        print(f"  ✓ {r['name']:<16} {r['phase']:<18}"
              f"评分{str(r.get('score')):>4}  → {path}")

    if rows:
        pd.DataFrame(rows).to_csv(SUMMARY_CSV, index=False, encoding="utf-8-sig")
        print(f"\n汇总已保存：{SUMMARY_CSV}；图表目录：{OUT_DIR}")


if __name__ == "__main__":
    main()
