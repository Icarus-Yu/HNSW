# -*- coding: utf-8 -*-
"""
Publication-grade 300 DPI figure generator for the thesis (Nature / VLDB / SIGMOD aesthetic).
Design principles:
1. Unified low-chroma, colorblind-safe academic palette (Deep Navy #1B365D, Steel Blue #4E79A7,
   Warm Ochre/Terracotta #C05621, Amber Sand #D9822B, Muted Mauve #8E6C8A, Cool Slate #94A3B8).
   Strictly ZERO red-green pairing and ZERO candy-rainbow backgrounds.
2. Enlarged A4-print-ready typography hierarchy, subtle gridlines (#E2E8F0), soft axis spines (#475569),
   white-edged markers, and guaranteed zero text/edge/legend overlap.
"""
import csv
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

# Unified Academic Styling (Enlarged for crisp A4 print legibility at 150 mm width)
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 300
plt.rcParams["savefig.dpi"] = 300
plt.rcParams["axes.edgecolor"] = "#475569"
plt.rcParams["axes.linewidth"] = 1.0
plt.rcParams["xtick.color"] = "#1E293B"
plt.rcParams["ytick.color"] = "#1E293B"
plt.rcParams["xtick.labelsize"] = 10.2
plt.rcParams["ytick.labelsize"] = 10.2

# Core Palette (Navy / Steel / Amber-Terracotta / Slate — zero red-green clash)
NAVY = "#1B365D"        # Primary / Ours (authoritative deep navy)
STEEL = "#4E79A7"       # Secondary / Constructive blue
SKY_MUTED = "#76A2C8"   # Tertiary soft steel
AMBER = "#D9822B"       # Warm amber / ochre
TERRACOTTA = "#C05621"  # Warm burnt terracotta (replaces harsh red)
MAUVE = "#8E6C8A"       # Muted academic plum/mauve
SLATE = "#94A3B8"       # Neutral baseline grey-slate
SLATE_DARK = "#475569"  # Dark neutral ink
INK = "#0F172A"         # Title ink
GRID_COL = "#E2E8F0"    # Subtle background grid

ROOT = Path(__file__).resolve().parents[2]
FIG_DIR = ROOT / "thesis" / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)


def style_ax(ax, grid_axis="y"):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#475569")
    ax.spines["bottom"].set_color("#475569")
    if grid_axis == "both":
        ax.grid(True, linestyle="--", linewidth=0.7, color=GRID_COL, zorder=0)
    elif grid_axis in ("x", "y"):
        ax.grid(axis=grid_axis, linestyle="--", linewidth=0.7, color=GRID_COL, zorder=0)


# ---------------------------------------------------------------------------
# Fig 2-1: SIFT-100K L3 Boundary U-Curve (Navy vs Terracotta; Amber bars vs Navy line)
# ---------------------------------------------------------------------------
def plot_fig2_1():
    deltas = ["0.0\n(无副本)", "0.1\n(27 MiB)", "0.2\n(56 MiB)", "0.5\n(131 MiB)", "1.0\n(248 MiB)"]
    x = np.arange(len(deltas))
    diff_qps = [7958.4, 7681.9, 7568.9, 7548.3, 8128.8]
    dram_dmnd = [353.8, 427.4, 441.7, 451.1, 355.3]
    main_hit = [96.47, 91.33, 83.54, 69.91, 10.46]
    ev_by_rep_m = [0.0, 0.743, 1.859, 3.049, 0.016]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.3))
    fig.patch.set_facecolor("white")

    # Left panel: diff_qps_a (Navy) & dram_dmnd/q (Terracotta)
    style_ax(ax1, "both")
    l1 = ax1.plot(x, diff_qps, color=NAVY, marker="o", lw=2.4, markersize=7.5,
                  markeredgecolor="white", markeredgewidth=1.2, label="无插桩纯查询吞吐 QPS（左轴）")
    ax1.set_xticks(x)
    ax1.set_xticklabels(deltas, fontsize=10.0)
    ax1.set_ylabel("无插桩纯查询 QPS（越高越好）", fontsize=11.0, fontweight="bold", color=NAVY)
    ax1.set_ylim(7150, 8550)
    ax1.tick_params(axis="y", labelcolor=NAVY, labelsize=10.0)

    for xi, q in zip(x, diff_qps):
        pct = (q / diff_qps[0] - 1.0) * 100.0
        lbl = f"{q:.0f}" if xi == 0 else f"{q:.0f}\n({pct:+.1f}%)"
        dy = -29 if xi in (1, 2, 3) else 11
        ax1.annotate(lbl, xy=(xi, q), xytext=(0, dy), textcoords="offset points",
                     ha="center", fontsize=9.2, fontweight="bold", color=NAVY)

    ax1_r = ax1.twinx()
    ax1_r.spines["top"].set_visible(False)
    ax1_r.spines["right"].set_color(TERRACOTTA)
    l2 = ax1_r.plot(x, dram_dmnd, color=TERRACOTTA, marker="s", ls="--", lw=2.2, markersize=7.0,
                    markeredgecolor="white", markeredgewidth=1.1, label="同步按需 DRAM 填充/q（右轴）")
    ax1_r.set_ylabel("同步按需 dram_dmnd/q（越低越好）", fontsize=11.0, fontweight="bold", color=TERRACOTTA)
    ax1_r.set_ylim(290, 530)
    ax1_r.tick_params(axis="y", labelcolor=TERRACOTTA, labelsize=10.0)
    for xi, d in zip(x, dram_dmnd):
        if xi in (1, 3):
            pct = (d / dram_dmnd[0] - 1.0) * 100.0
            ax1_r.annotate(f"+{pct:.1f}%", xy=(xi, d), xytext=(0, 10), textcoords="offset points",
                           ha="center", fontsize=9.2, fontweight="bold", color=TERRACOTTA)

    lines = l1 + l2
    ax1.legend(lines, [l.get_label() for l in lines], loc="upper center", bbox_to_anchor=(0.5, 1.18),
               ncol=1, fontsize=9.6, frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax1.set_title("(a) 真机差分 PMU：U 型吞吐与同步 DRAM 镜像", fontsize=11.8, fontweight="bold", color=INK, pad=50)

    # Right panel: LRU main_evicted_by_replica (Warm Amber-Sand bars) + main_hit_rate (Steel-Navy line)
    style_ax(ax2, "y")
    bars = ax2.bar(x, ev_by_rep_m, width=0.44, color="#E6A15C", edgecolor=TERRACOTTA, linewidth=0.9,
                   zorder=3, label="主编码被副本有效逐出（百万次，左轴）")
    ax2.set_xticks(x)
    ax2.set_xticklabels(deltas, fontsize=10.0)
    ax2.set_ylabel("有效逐出 ev_by_rep（百万次）", fontsize=11.0, fontweight="bold", color=TERRACOTTA)
    ax2.set_ylim(0, 4.0)
    ax2.tick_params(axis="y", labelcolor=TERRACOTTA, labelsize=10.0)

    for b, v in zip(bars, ev_by_rep_m):
        if v > 0.05:
            ax2.text(b.get_x() + b.get_width() / 2, v + 0.09, f"{v:.2f}M",
                     ha="center", va="bottom", fontsize=9.2, fontweight="bold", color=TERRACOTTA)

    ax2_r = ax2.twinx()
    ax2_r.spines["top"].set_visible(False)
    ax2_r.spines["right"].set_color(NAVY)
    ax2_r.plot(x, main_hit, color=NAVY, marker="D", lw=2.4, markersize=6.8,
               markeredgecolor="white", markeredgewidth=1.1, zorder=4, label="主编码 16 MiB LRU 命中率（%，右轴）")
    ax2_r.set_ylabel("主编码 L3 命中率 (%)", fontsize=11.0, fontweight="bold", color=NAVY)
    ax2_r.set_ylim(-6, 116)
    ax2_r.tick_params(axis="y", labelcolor=NAVY, labelsize=10.0)
    for xi, h in zip(x, main_hit):
        dy = -17 if xi == 4 else 10
        ax2_r.annotate(f"{h:.1f}%", xy=(xi, h), xytext=(0, dy), textcoords="offset points",
                       ha="center", fontsize=9.2, fontweight="bold", color=NAVY)

    h2, lab2 = ax2.get_legend_handles_labels()
    h2r, lab2r = ax2_r.get_legend_handles_labels()
    ax2.legend(h2 + h2r, lab2 + lab2r, loc="upper center", bbox_to_anchor=(0.5, 1.18),
               ncol=1, fontsize=9.6, frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax2.set_title("(b) 16 MiB LRU 回放：主编码逐出与命中率下降", fontsize=11.8, fontweight="bold", color=INK, pad=50)

    plt.tight_layout()
    out = FIG_DIR / "fig2_1_sift100k_prs_u_curve.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 3-1: KBest original mst vs MST-DFS (Zero edge-text overlap!)
# ---------------------------------------------------------------------------
def plot_fig3_1():
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 5.5))
    fig.patch.set_facecolor("white")

    # Spread nodes cleanly so every internal node has an edge-free outer side for its label
    nodes = {
        "R": (0.50, 0.90),
        "A1": (0.28, 0.70), "B1": (0.72, 0.70),
        "A2": (0.18, 0.49), "A3": (0.38, 0.49),
        "B2": (0.64, 0.49), "B3": (0.84, 0.49),
        "A4": (0.18, 0.29), "B4": (0.64, 0.29),
    }
    edges = [
        ("R", "A1"), ("R", "B1"),
        ("A1", "A2"), ("A1", "A3"), ("A2", "A4"),
        ("B1", "B2"), ("B1", "B3"), ("B2", "B4"),
    ]
    sub_size = {
        "R": 9, "A1": 4, "B1": 4,
        "A2": 2, "A3": 1, "A4": 1,
        "B2": 2, "B3": 1, "B4": 1,
    }
    # Explicit edge-free label positions (x, y, ha, va)
    label_pos = {
        "R":  (0.575, 0.905, "left",   "center"),
        "A1": (0.205, 0.715, "right",  "center"),
        "B1": (0.795, 0.715, "left",   "center"),
        "A2": (0.112, 0.500, "right",  "center"),
        "B2": (0.572, 0.500, "right",  "center"),
        "A3": (0.380, 0.415, "center", "top"),
        "B3": (0.840, 0.415, "center", "top"),
        "A4": (0.180, 0.215, "center", "top"),
        "B4": (0.640, 0.215, "center", "top"),
    }

    order_mst = {"R": 0, "A1": 1, "B1": 2, "A2": 3, "B2": 4, "A3": 5, "A4": 6, "B3": 7, "B4": 8}
    order_dfs = {"R": 0, "A1": 1, "A2": 2, "A4": 3, "A3": 4, "B1": 5, "B2": 6, "B4": 7, "B3": 8}

    branch_color = {
        "R": "#475569",
        "A1": "#2B5B84", "A2": "#2B5B84", "A3": "#2B5B84", "A4": "#2B5B84",
        "B1": "#D9822B", "B2": "#D9822B", "B3": "#D9822B", "B4": "#D9822B",
    }

    configs = [
        (axes[0], "(a) KBest-MST 原版（全局最大堆跨分支交错）", order_mst,
         [("R", 0), ("A1", 1), ("B1", 2), ("A2", 3), ("B2", 4), ("A3", 5), ("A4", 6), ("B3", 7), ("B4", 8)],
         "分支 A 与分支 B 编号交替穿插 → 同簇节点离散分布", TERRACOTTA),
        (axes[1], "(b) 本文 MST-DFS（最大子树优先 DFS）", order_dfs,
         [("R", 0), ("A1", 1), ("A2", 2), ("A4", 3), ("A3", 4), ("B1", 5), ("B2", 6), ("B4", 7), ("B3", 8)],
         "分支 A=[1..4]、分支 B=[5..8] → 严格连续编号区间", NAVY),
    ]

    for ax, title, order_map, linear_seq, footer, fcol in configs:
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.08, 1.03)
        ax.axis("off")
        card = FancyBboxPatch((-0.01, -0.07), 1.02, 1.07, boxstyle="round,pad=0.01,rounding_size=0.025",
                              facecolor="#FAFCFF", edgecolor="#E2E8F0", lw=1.0, zorder=0)
        ax.add_patch(card)
        ax.set_title(title, fontsize=11.8, fontweight="bold", pad=8, color=INK)

        for u, v in edges:
            x1, y1 = nodes[u]
            x2, y2 = nodes[v]
            ax.plot([x1, x2], [y1, y2], color="#94A3B8", lw=1.9, zorder=1)

        for name, (x, y) in nodes.items():
            col = branch_color[name]
            circle = plt.Circle((x, y), 0.056, facecolor=col, edgecolor="white", lw=2.0, zorder=3)
            ax.add_patch(circle)
            ax.text(x, y + 0.003, f"ID={order_map[name]}", color="white",
                    ha="center", va="center", fontsize=8.8, fontweight="bold", zorder=4)
            lx, ly, ha, va = label_pos[name]
            ax.text(lx, ly, f"{name}(met={sub_size[name]})", color="#1E293B",
                    ha=ha, va=va, fontsize=8.8, fontweight="medium", zorder=5,
                    bbox=dict(boxstyle="round,pad=0.14", fc="#FAFCFF", ec="none", alpha=0.95))

        ax.text(0.01, 0.068, "物理内存\n新编号:", fontsize=9.0, fontweight="bold", color="#334155", va="center", ha="left")
        start_x = 0.175
        w = 0.086
        for idx, (name, new_id) in enumerate(linear_seq):
            rx = start_x + idx * (w + 0.004)
            rect = FancyBboxPatch((rx, 0.022), w, 0.090, boxstyle="round,pad=0.004,rounding_size=0.012",
                                  facecolor=branch_color[name], edgecolor="white", lw=1.0)
            ax.add_patch(rect)
            ax.text(rx + w / 2, 0.082, f"{new_id}", color="white", ha="center", va="center",
                    fontsize=9.0, fontweight="bold")
            ax.text(rx + w / 2, 0.044, name, color="#F8FAFC", ha="center", va="center", fontsize=8.0)

        ax.text(0.50, -0.036, footer, ha="center", va="center", fontsize=9.8,
                fontweight="bold", color=fcol)

    handles = [
        mpatches.Patch(color="#475569", label="入口根节点 R"),
        mpatches.Patch(color="#2B5B84", label="左大子树分支 A"),
        mpatches.Patch(color="#D9822B", label="右大子树分支 B"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, fontsize=10.2, bbox_to_anchor=(0.5, 0.0))
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    out = FIG_DIR / "fig3_1_mst_vs_mst_dfs.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 3-2: SIFT1M multi-ef_search Recall@10 vs QPS
# ---------------------------------------------------------------------------
def plot_fig3_2():
    csv_path = ROOT / "experiments" / "vsag" / "results" / "local_7735h" / "step3_reorder_eval_sift1m" / "qps_summary.csv"
    data = {}
    with open(csv_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            m = row["mode"]
            data.setdefault(m, []).append((int(row["ef_search"]), float(row["recall_at_10"]), float(row["median_qps"])))

    fig, ax = plt.subplots(figsize=(8.2, 5.2))
    fig.patch.set_facecolor("white")
    style_ax(ax, "both")

    styles = {
        "orig_none": ("未重排原图 (orig_none)", SLATE, "--", "o", 2.0),
        "mst": ("KBest-MST 原版 (mst)", TERRACOTTA, "-.", "s", 2.0),
        "rcm": ("降带宽基线 RCM (rcm)", STEEL, ":", "^", 2.2),
        "mst_dfs": ("本文改进 MST-DFS (mst_dfs)", NAVY, "-", "D", 2.8),
    }

    for mode, (label, color, ls, mk, lw) in styles.items():
        pts = sorted(data[mode], key=lambda x: x[0])
        ax.plot([p[1] for p in pts], [p[2] for p in pts], label=label, color=color,
                linestyle=ls, marker=mk, linewidth=lw, markersize=7.2,
                markeredgecolor="white", markeredgewidth=1.1,
                zorder=5 if mode == "mst_dfs" else 3)

    pts_dfs = sorted(data["mst_dfs"], key=lambda x: x[0])
    pts_orig = sorted(data["orig_none"], key=lambda x: x[0])
    offsets = {
        32: (30, 12),
        64: (34, 22),
        100: (32, 24),
        128: (32, 18),
        256: (-72, -2),
    }
    for (ef, rec, q_dfs), (_, _, q_orig) in zip(pts_dfs, pts_orig):
        pct = (q_dfs / q_orig - 1.0) * 100.0
        dx, dy = offsets[ef]
        ax.annotate(f"ef={ef} (+{pct:.1f}%)", xy=(rec, q_dfs), xytext=(dx, dy),
                    textcoords="offset points", fontsize=9.2, color=NAVY, fontweight="bold",
                    ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.24", fc="#F8FAFC", ec="#93C5FD", lw=0.8, alpha=0.95),
                    arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.9))

    ax.set_xlabel("Recall@10", fontsize=11.4, fontweight="bold", color=INK)
    ax.set_ylabel("无插桩实测吞吐 QPS（越高越好）", fontsize=11.4, fontweight="bold", color=INK)
    ax.set_title("SIFT1M 多 ef_search 档位下静态图重排算法 Recall@10–QPS 对比",
                 fontsize=12.2, fontweight="bold", color=INK, pad=12)
    ax.set_xlim(0.903, 0.996)
    ax.set_ylim(1400, 14000)
    ax.tick_params(labelsize=10.2)
    ax.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1", fontsize=10.0)

    out = FIG_DIR / "fig3_2_sift1m_reorder_ef_curve.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 4-1: Clean Two-Tone Academic Blueprint System Architecture Diagram
# ---------------------------------------------------------------------------
def plot_fig4_1():
    fig, ax = plt.subplots(figsize=(12.4, 5.0))
    fig.patch.set_facecolor("white")
    ax.set_xlim(0, 12.8)
    ax.set_ylim(0, 5.4)
    ax.axis("off")

    bg_off = FancyBboxPatch((0.18, 0.30), 7.75, 4.72, boxstyle="round,pad=0.08,rounding_size=0.16",
                            facecolor="#F8FAFC", edgecolor="#94A3B8", lw=1.3, linestyle="--")
    bg_on = FancyBboxPatch((8.22, 0.30), 4.40, 4.72, boxstyle="round,pad=0.08,rounding_size=0.16",
                           facecolor="#F3F7FB", edgecolor=STEEL, lw=1.4, linestyle="--")
    ax.add_patch(bg_off)
    ax.add_patch(bg_on)
    ax.text(4.05, 4.76, "离线预处理阶段（静态索引零损重排 + 轨迹回放风险—收益选点）",
            ha="center", va="center", fontsize=11.2, fontweight="bold", color=INK)
    ax.text(10.42, 4.76, "在线只读检索阶段（严格保持检索结果一致）",
            ha="center", va="center", fontsize=11.2, fontweight="bold", color=NAVY)

    def box(x, y, w, h, title, sub, fc, ec, tc=INK, lw=1.4):
        sh = FancyBboxPatch((x + 0.03, y - 0.04), w, h, boxstyle="round,pad=0.05,rounding_size=0.11",
                            facecolor="#E2E8F0", edgecolor="none", alpha=0.65)
        ax.add_patch(sh)
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.05,rounding_size=0.11",
                           facecolor=fc, edgecolor=ec, lw=lw)
        ax.add_patch(p)
        ax.text(x + w / 2, y + h * 0.68, title, ha="center", va="center",
                fontsize=9.9, fontweight="bold", color=tc)
        ax.text(x + w / 2, y + h * 0.27, sub, ha="center", va="center",
                fontsize=8.6, color="#334155")

    def arrow(x1, y1, x2, y2, rad=0.0, col="#475569"):
        arr = FancyArrowPatch((x1, y1), (x2, y2),
                              connectionstyle=f"arc3,rad={rad}",
                              arrowstyle="-|>,head_length=6.0,head_width=3.5",
                              color=col, lw=1.55)
        ax.add_patch(arr)

    box(0.42, 3.05, 2.05, 1.25, "1. 静态 HGraph 建图", "VSAG v0.15.0 / SQ8\nM=32, efc=200",
        "#FFFFFF", "#94A3B8")
    box(2.96, 3.05, 2.32, 1.25, "2. 主存储图重排\n(MST-DFS)", "零额外空间 · 6 处全重映射\n子树连续区间收紧",
        "#EBF3FA", NAVY, NAVY, lw=1.7)
    box(5.76, 3.05, 1.94, 1.25, "3. 隔离采样轨迹", "sample_1000 导出\n*.layout / *.trace",
        "#FFF9F2", AMBER, "#7C2D12")

    box(0.42, 0.64, 3.85, 1.66, "4. M3-NG 离线缓存风险—收益选择器",
        "四区两遍稳态 16-way LRU + O(1) 只读驻留判定\n净填充增量 Δ_fill + 10 批剪枝 + 全局负收益回退",
        "#EBF3FA", NAVY, NAVY, lw=1.8)
    box(4.74, 0.80, 2.96, 1.34, "5. 64 B 对齐副本表构建",
        "输出 0/1 掩码 (*.mask)\nNeighborReplicaTable + node_offsets\n(负收益回退 cb=1 时跳过分配)",
        "#FFFFFF", STEEL, INK)

    box(8.46, 3.16, 2.95, 1.10, "在线查询展开节点 A", "查 node_offsets[A]\n判断副本命中 / 回退",
        "#FFFFFF", STEEL, NAVY, lw=1.5)
    box(8.46, 1.84, 2.95, 0.94, "命中路径: QueryByReplica", "连续 64 B 对齐缓冲区\nBatch4 SIMD + 硬件流预取",
        "#E3EEF8", NAVY, NAVY, lw=1.6)
    box(8.46, 0.52, 2.95, 0.94, "回退路径: Flatten::Query", "访问已重排 MST-DFS 主编码\n零额外开销、结果一致",
        "#F8FAFC", "#64748B", "#1E293B")

    arrow(2.50, 3.68, 2.92, 3.68)
    arrow(5.32, 3.68, 5.72, 3.68)
    arrow(6.72, 3.01, 2.35, 2.34, rad=0.08)
    arrow(4.31, 1.47, 4.70, 1.47)
    arrow(7.74, 1.47, 8.42, 3.68, rad=-0.12, col=NAVY)
    arrow(9.94, 3.12, 9.94, 2.82, col=NAVY)
    arrow(11.45, 3.68, 11.45, 0.99, rad=-0.38, col="#64748B")

    ax.text(9.48, 2.96, "命中", fontsize=9.0, color=NAVY, fontweight="bold")
    ax.text(12.12, 2.32, "未命中\n或 cb=1", fontsize=8.6, color="#334155", fontweight="bold",
            ha="center", va="center",
            bbox=dict(boxstyle="round,pad=0.24", fc="white", ec="#94A3B8", lw=0.8))

    out = FIG_DIR / "fig4_1_system_architecture.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 5-1: Aligned 5-Workload Bar Chart (Muted Academic Palette + Enlarged Text)
# ---------------------------------------------------------------------------
def plot_fig5_1():
    workloads = [
        "SIFT-100K\n(8 MiB)",
        "SIFT1M 均匀\n(64 MiB)",
        "SIFT1M-Zipf\n(32 MiB)",
        "HD960-Uniform\n(64 MiB)",
        "HD960-Zipf\n(64 MiB)",
    ]
    methods = {
        "未重排原图 (orig_none)": [-8.69, -13.29, -18.47, -12.23, -13.45],
        "纯热度 (score_freq)": [-8.34, -2.34, +13.21, +0.40, -10.56],
        "跨页轨迹 (M2)": [-5.51, -3.99, +13.59, -1.12, -17.55],
        "静态容量规则 (R1)": [0.00, -2.34, +13.21, +0.40, -10.56],
        "低频过滤热度 (R2)": [-4.73, +4.52, +10.88, -1.50, -13.03],
        "本文 M3-NG (m3_net_guarded)": [-1.97, +5.86, +11.21, -1.73, -0.96],
    }
    colors = ["#CBD5E1", "#E09F5A", "#C86D44", "#9E86A8", "#6C96B8", NAVY]
    edges = ["#94A3B8", "#C47D38", "#A8522E", "#7E6688", "#4D789C", "#0F2342"]

    x = np.arange(len(workloads))
    width = 0.132
    fig, ax = plt.subplots(figsize=(12.0, 5.7))
    fig.patch.set_facecolor("white")
    style_ax(ax, "y")

    for i, ((name, vals), col, ec) in enumerate(zip(methods.items(), colors, edges)):
        offset = (i - 2.5) * width
        bars = ax.bar(x + offset, vals, width * 0.88, label=name, color=col,
                      edgecolor=ec, linewidth=0.75, zorder=3)
        if "本文" in name:
            for idx_b, (b, v) in enumerate(zip(bars, vals)):
                if idx_b == 0:
                    ax.text(b.get_x() + b.get_width() / 2 + 0.03, 0.75, f"{v:+.1f}%",
                            ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=NAVY)
                else:
                    va = "bottom" if v >= 0 else "top"
                    dy = 0.75 if v >= 0 else -0.85
                    ax.text(b.get_x() + b.get_width() / 2, v + dy, f"{v:+.1f}%",
                            ha="center", va=va, fontsize=9.0, fontweight="bold", color=NAVY)

    ax.axhline(0, color="#334155", lw=1.15, zorder=4)
    ax.set_xticks(x)
    ax.set_xticklabels(workloads, fontsize=10.6, fontweight="bold")
    ax.set_ylabel("相对 MST-DFS 无副本基线的纯查询吞吐变化 (%)", fontsize=11.0, fontweight="bold", color=INK)
    ax.set_ylim(-22.5, 19.0)
    ax.tick_params(axis="y", labelsize=10.2)

    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.16), ncol=3, frameon=True,
              facecolor="#F8FAFC", edgecolor="#CBD5E1", fontsize=9.8)
    fig.suptitle("全五套负载同批次无插桩差分性能吞吐对比（0% 基线为 MST-DFS 无副本基线）",
                 fontsize=12.4, fontweight="bold", color=INK, y=0.99)

    ax.annotate("负收益回退 cb=1\n(0.00 MiB，等价无副本)", xy=(0 + 2.5 * width, -2.4), xytext=(0.12, -16.8),
                arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.1),
                fontsize=8.8, color=NAVY, fontweight="bold", ha="center",
                bbox=dict(boxstyle="round,pad=0.28", fc="#F8FAFC", ec="#93C5FD", lw=0.8))
    ax.annotate("有效规避性能回退\n(R1/R2/M2 下降 10.6%~17.6%)", xy=(4 + 2.5 * width, -0.4), xytext=(3.82, 10.6),
                arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.15),
                fontsize=9.2, color=NAVY, fontweight="bold", ha="center",
                bbox=dict(boxstyle="round,pad=0.32", fc="#EBF3FA", ec=STEEL, lw=0.9))

    plt.tight_layout(rect=[0, 0, 1, 0.92])
    out = FIG_DIR / "fig5_1_step4_5_aligned_bars.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 5-2: Twin Contrast Breakdown (ZERO Red-Green! Enlarged A4 Typography)
# ---------------------------------------------------------------------------
def plot_fig5_2():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.5))
    fig.patch.set_facecolor("white")

    style_ax(ax1, "y")
    metrics = ["纯查询吞吐\nQPS", "L2 DTLB 缺失\nl2_dtlb/q", "总 DRAM 填充\ndram_any/q"]
    sift_m3 = [+19.79, -48.2, -18.5]
    hd_freq = [-9.00, +104.4, +111.6]
    hd_m3 = [-0.37, +10.0, +16.2]

    x = np.arange(len(metrics))
    w = 0.255
    b1 = ax1.bar(x - w, sift_m3, w * 0.92, label="128D SIFT1M-Zipf (M3-Net 32 MiB)",
                 color=STEEL, edgecolor="#2B5B84", lw=0.75, zorder=3)
    b2 = ax1.bar(x, hd_freq, w * 0.92, label="960D HD960-Zipf (纯热度 64 MiB)",
                 color="#D97742", edgecolor=TERRACOTTA, lw=0.75, zorder=3)
    b3 = ax1.bar(x + w, hd_m3, w * 0.92, label="960D HD960-Zipf (基础版 M3 防退化)",
                 color=NAVY, edgecolor="#0F2342", lw=0.75, zorder=3)

    for bars, col in [(b1, "#234E70"), (b2, TERRACOTTA), (b3, NAVY)]:
        for b in bars:
            v = b.get_height()
            va = "bottom" if v >= 0 else "top"
            dy = 3.2 if v >= 0 else -4.0
            ax1.text(b.get_x() + b.get_width() / 2, v + dy, f"{v:+.1f}%",
                     ha="center", va=va, fontsize=9.0, fontweight="bold", color=col)

    ax1.axhline(0, color="#334155", lw=1.05, zorder=4)
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics, fontsize=10.4, fontweight="bold")
    ax1.set_ylabel("相对各自无副本基线的变化 (%)", fontsize=11.0, fontweight="bold", color=INK)
    ax1.set_ylim(-68, 134)
    ax1.tick_params(axis="y", labelsize=10.0)
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, 1.27), ncol=1, fontsize=9.6,
               frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax1.set_title("(a) 硬件 PMU 指标双向分化对比", fontsize=11.8, fontweight="bold", color=INK, pad=66)

    style_ax(ax2, "y")
    cats_sym = [
        "无副本基线\n主编码 L3 命中率",
        "开启热点副本后\n副本自身 L3 命中率\n(32 MiB vs 64 MiB)",
        "开启热点副本后\n向量综合有效命中率\n(主编码+副本合计)",
    ]
    x2 = np.arange(len(cats_sym))
    w2 = 0.29
    r1 = ax2.bar(x2 - w2 / 2, [82.64, 74.76, 65.48], w2 * 0.92,
                 label="128D SIFT1M-Zipf（3.5 KiB/副本）", color=STEEL, edgecolor="#2B5B84", lw=0.75, zorder=3)
    r2 = ax2.bar(x2 + w2 / 2, [82.52, 36.11, 33.32], w2 * 0.92,
                 label="960D HD960-Zipf（30 KiB/副本）", color="#D97742", edgecolor=TERRACOTTA, lw=0.75, zorder=3)

    for bars, col in [(r1, "#234E70"), (r2, TERRACOTTA)]:
        for b in bars:
            v = b.get_height()
            ax2.text(b.get_x() + b.get_width() / 2, v + 2.2, f"{v:.1f}%",
                     ha="center", va="bottom", fontsize=9.6, fontweight="bold", color=col)

    ax2.set_xticks(x2)
    ax2.set_xticklabels(cats_sym, fontsize=9.6, fontweight="bold")
    ax2.set_ylabel("16 MiB LRU 缓存命中率 (%)", fontsize=11.0, fontweight="bold", color=INK)
    ax2.set_ylim(0, 106)
    ax2.tick_params(axis="y", labelsize=10.0)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, 1.22), ncol=1, fontsize=9.6,
               frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax2.set_title("(b) 工作集膨胀引发的 L3 缓存溢出（严格对称口径）", fontsize=11.8, fontweight="bold", color=INK, pad=66)

    plt.tight_layout()
    out = FIG_DIR / "fig5_2_twin_contrast_microarch.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


# ---------------------------------------------------------------------------
# Fig 5-3: Partial Replica & Prefetch Depth Ablations (Enlarged A4 Typography)
# ---------------------------------------------------------------------------
def plot_fig5_3():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.1))
    fig.patch.set_facecolor("white")

    style_ax(ax1, "y")
    labels = ["SIFT1M-Zipf\n(16 MiB)", "HD960-Zipf\n(64 MiB)"]
    whole_qps = [+13.37, -0.86]
    part_qps = [+5.14, -8.56]
    x = np.arange(len(labels))
    w = 0.27

    b1 = ax1.bar(x - w / 2, whole_qps, w * 0.92, label="整组连续复制 (M3-Net)",
                 color=NAVY, edgecolor="#0F2342", lw=0.75, zorder=3)
    b2 = ax1.bar(x + w / 2, part_qps, w * 0.92, label="边级部分复制 (partial_m3)",
                 color="#E09F5A", edgecolor="#B46528", lw=0.75, zorder=3)
    for bars, col in [(b1, NAVY), (b2, TERRACOTTA)]:
        for b in bars:
            v = b.get_height()
            va = "bottom" if v >= 0 else "top"
            dy = 0.75 if v >= 0 else -0.85
            ax1.text(b.get_x() + b.get_width() / 2, v + dy, f"{v:+.2f}%",
                     ha="center", va=va, fontsize=9.6, fontweight="bold", color=col)

    ax1.axhline(0, color="#334155", lw=1.05, zorder=4)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=10.6, fontweight="bold")
    ax1.set_ylabel("无插桩纯查询吞吐相对变化 (%)", fontsize=11.0, fontweight="bold", color=INK)
    ax1.set_title("(a) 复制粒度消融：部分复制破坏 Batch4 SIMD", fontsize=11.6, fontweight="bold", color=INK, pad=12)
    ax1.set_ylim(-13.0, 19.0)
    ax1.tick_params(axis="y", labelsize=10.0)
    ax1.legend(loc="upper right", fontsize=9.6, frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax1.text(0.16, 9.6, "注：partial_m3 (16 MiB)\ndram_any 最低 (-25.9%)\n但 QPS 弱于整组复制",
             fontsize=8.9, color="#7C2D12",
             bbox=dict(boxstyle="round,pad=0.32", fc="#FFF9F2", ec="#E09F5A", lw=0.85))

    style_ax(ax2, "y")
    pd_labels = ["无副本\n(pd=1)", "无副本\n(pd=15)", "部分副本\n(pd=1)", "部分副本\n(pd=15)"]
    cyc_k = [989.0, 989.7, 1089.5, 1087.5]
    dram_any = [4576.5, 5217.2, 8278.8, 8455.8]
    x_pd = np.arange(len(pd_labels))
    bar_cols = [STEEL, NAVY, "#E09F5A", TERRACOTTA]
    bars_pd = ax2.bar(x_pd, cyc_k, width=0.46, color=bar_cols, edgecolor="#334155", lw=0.75, zorder=3,
                      label="归一化周期 cyc/q（左轴，越低越好）")
    ax2.set_xticks(x_pd)
    ax2.set_xticklabels(pd_labels, fontsize=9.8, fontweight="bold")
    ax2.set_ylabel("归一化周期 cyc/q (×10³ cycles)", fontsize=10.8, fontweight="bold", color=NAVY)
    ax2.set_ylim(840, 1265)
    ax2.tick_params(axis="y", labelcolor=NAVY, labelsize=10.0)
    for b, v in zip(bars_pd, cyc_k):
        ax2.text(b.get_x() + b.get_width() / 2, v - 28, f"{v:.1f}k",
                 ha="center", va="top", fontsize=9.0, fontweight="bold", color="white")

    ax2_r = ax2.twinx()
    ax2_r.spines["top"].set_visible(False)
    ax2_r.spines["right"].set_color(TERRACOTTA)
    ax2_r.plot(x_pd, dram_any, color=TERRACOTTA, marker="s", ls="--", lw=2.3, markersize=7.0,
               markeredgecolor="white", markeredgewidth=1.1, zorder=5,
               label="总 DRAM 填充 dram_any/q（右轴）")
    ax2_r.set_ylabel("总 DRAM 填充 dram_any/q", fontsize=10.8, fontweight="bold", color=TERRACOTTA)
    ax2_r.set_ylim(0, 11000)
    ax2_r.tick_params(axis="y", labelcolor=TERRACOTTA, labelsize=10.0)
    for xi, d in zip(x_pd, dram_any):
        lbl = f"{d:.0f}\n(+14.0%)" if xi == 1 else f"{d:.0f}"
        dx_d = -16 if xi == 1 else 0
        dy_d = 12 if xi == 1 else 10
        ax2_r.annotate(lbl, xy=(xi, d), xytext=(dx_d, dy_d), textcoords="offset points",
                       ha="center", fontsize=9.0, fontweight="bold", color=TERRACOTTA)

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=9.0,
               frameon=True, facecolor="#F8FAFC", edgecolor="#CBD5E1")
    ax2.set_title("(b) HD960-Zipf 预取深度消融（无插桩差分性能）", fontsize=11.6, fontweight="bold", color=INK, pad=12)

    plt.tight_layout()
    out = FIG_DIR / "fig5_3_ablation_partial_prefetch.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {out}")


if __name__ == "__main__":
    plot_fig2_1()
    plot_fig3_1()
    plot_fig3_2()
    plot_fig4_1()
    plot_fig5_1()
    plot_fig5_2()
    plot_fig5_3()
    print("All 7 redesigned academic figures generated successfully.")
