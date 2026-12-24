"""무선 FW QA #6편 캡처 — sim.json + arrays.npz 의 실측값만으로 그린다.

    python3 experiments/wireless/day6/gen_charts.py
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter

OUT = Path(
    os.environ.get(
        "WIRELESS_DAY6_OUT",
        Path(__file__).resolve().parents[2] / "reports" / "wireless-day6",
    )
)
REP = OUT / "reports"

CJK_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
)
for _cjk in CJK_CANDIDATES:
    if Path(_cjk).exists():
        font_manager.fontManager.addfont(_cjk)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=_cjk).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False

INK = "#1f2430"
BLUE = "#2f6db5"
ORANGE = "#d9822b"
RED = "#c0392b"
GREEN = "#2e8b57"
GREY = "#7f8794"
PALE_BLUE = "#eaf1fa"
PALE_ORANGE = "#fdf1e6"
PALE_RED = "#f7e6e4"
PALE_GREEN = "#e6f2ea"
GRID = "#eef1f6"

SIM = json.loads((REP / "sim.json").read_text())
V = {v["key"]: v for v in SIM["variants"]}
ORDER = ["A", "B", "C", "D", "E", "F"]
P = SIM["params"]
COLORS = {"A": GREY, "B": BLUE, "C": ORANGE, "D": RED, "E": GREEN, "F": "#7b5ea7"}
ARR = np.load(REP / "arrays.npz")


def m(k: str, key: str) -> float:
    return V[k]["metrics"][key]["mean"]


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


# ───────────── 1. 링크 타임라인 — 같은 창, 다른 링크 ─────────────
def chart_model() -> None:
    cbf = ARR["D__cb_full"]
    bad = ARR["D__bad"]
    spike = ARR["D__spike"]
    dropped = ARR["D__dropped"]
    miss = np.nan_to_num(cbf, nan=-1) > P["deadline_ms"]

    # 초과와 드롭이 가장 많은 25초 창을 고른다
    win = 2500  # 25초
    best, best_i = -1, 0
    for start in range(0, len(cbf) - win, 250):
        score = miss[start : start + win].sum() + 2 * dropped[start : start + win].sum()
        if score > best:
            best, best_i = score, start
    t = np.arange(win) * P["gen_ms"] / 1000.0

    fig, axes = plt.subplots(
        2, 1, figsize=(12.8, 7.4), sharex=True, gridspec_kw={"hspace": 0.22}
    )

    for ax, key, title in (
        (axes[0], "A", "실험실 기준 — 손실은 독립, 지터 없음"),
        (axes[1], "D", "현장 기본값 — 버스트 유실 + 간섭 스파이크"),
    ):
        cb = ARR[f"{key}__cb_full"][best_i : best_i + win]
        badk = ARR[f"{key}__bad"][best_i : best_i + win]
        spk = ARR[f"{key}__spike"][best_i : best_i + win]
        dropk = ARR[f"{key}__dropped"][best_i : best_i + win]

        if badk.any():
            runs, s = [], None
            for i, f in enumerate(badk):
                if f and s is None:
                    s = i
                elif not f and s is not None:
                    runs.append((s, i))
                    s = None
            if s is not None:
                runs.append((s, len(badk)))
            for a, b in runs:
                ax.axvspan(t[a], t[min(b, win - 1)], color="#efe2e0", zorder=0)
            ax.text(
                t[runs[0][0]] + 0.1, 84, "버스트 유실 구간", fontsize=8.2, color=RED
            )

        if spk.any():
            ax.fill_between(
                t, 0, 90, where=spk > 0, color=PALE_ORANGE, alpha=0.9, lw=0, zorder=0
            )
            if not badk.any():
                ax.text(
                    t[np.argmax(spk > 0)],
                    84,
                    "간섭 스파이크",
                    fontsize=8.2,
                    color=ORANGE,
                )

        good = ~np.isnan(cb) & (np.nan_to_num(cb, nan=0) <= P["deadline_ms"])
        late = ~np.isnan(cb) & (np.nan_to_num(cb, nan=0) > P["deadline_ms"])
        ax.scatter(
            t[good],
            np.nan_to_num(cb, nan=0)[good],
            s=5,
            color=BLUE,
            alpha=0.55,
            linewidths=0,
            zorder=3,
        )
        ax.scatter(
            t[late],
            np.nan_to_num(cb, nan=0)[late],
            s=20,
            color=RED,
            marker="D",
            zorder=4,
            linewidths=0.6,
            edgecolors="white",
        )
        ax.scatter(
            t[dropk],
            np.zeros(dropk.sum()),
            s=22,
            color=RED,
            marker="x",
            linewidths=1.4,
            zorder=5,
        )
        ax.axhline(P["deadline_ms"], color=INK, ls=(0, (5, 3)), lw=1.2, zorder=2)
        ax.text(
            0.15, P["deadline_ms"] + 2.2, "앱 데드라인 30 ms", fontsize=8.4, color=INK
        )

        n_late = int(late.sum())
        n_drop = int(dropk.sum())
        ax.set_title(
            f"{key}. {title}   ·   창 안에서 초과 {n_late}개 · 드롭 {n_drop}개",
            fontsize=10.6,
            color=INK,
            loc="left",
        )
        ax.set_ylim(-6, 90)
        ax.set_xlim(0, t[-1])
        ax.set_ylabel("생성→콜백 (ms)", fontsize=9.2)
        style(ax)

    axes[1].set_xlabel("세션 안의 25초 구간 (s)", fontsize=9.4)
    axes[0].legend(
        handles=[
            plt.Line2D(
                [], [], color=BLUE, marker="o", ls="", ms=5, label="데드라인 이내 콜백"
            ),
            plt.Line2D(
                [], [], color=RED, marker="D", ls="", ms=6, label="데드라인 초과"
            ),
            plt.Line2D(
                [], [], color=RED, marker="x", ls="", ms=7, label="드롭(도착 없음)"
            ),
            Patch(facecolor="#efe2e0", label="손실 버스트"),
            Patch(facecolor=PALE_ORANGE, label="간섭 스파이크"),
        ],
        fontsize=8.0,
        frameon=False,
        loc="upper left",
        ncol=3,
    )
    fig.suptitle(
        "두 링크의 첫 시도 손실률은 1.7 % 로 같다 — 다른 것은 손실이 몰리는 방식이다",
        fontsize=11.6,
        color=INK,
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(OUT / "01-model.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 2. 도착 간격 분포와 1초 상관 ─────────────
def chart_gaps() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1,
        2,
        figsize=(13.2, 5.1),
        gridspec_kw={"wspace": 0.26, "width_ratios": [1.15, 1]},
    )
    bins = [(0, 5), (5, 15), (15, 30), (30, 60), (60, 120), (120, 300), (300, 10**6)]
    labels = ["<5", "5~15", "15~30", "30~60", "60~120", "120~300", ">300"]
    width = 0.26
    keys = ["A", "C", "D"]
    for j, k in enumerate(keys):
        g = ARR[f"{k}__gaps"]
        counts = [int(((g >= lo) & (g < hi)).sum()) for lo, hi in bins]
        xs = np.arange(len(bins)) + (j - 1) * width
        bars = ax1.bar(
            xs,
            counts,
            width=width,
            color=COLORS[k],
            alpha=0.88,
            label=f"{k}. {V[k]['label'].split('. ', 1)[1]}",
        )
        for x, c in zip(xs, counts):
            if c:
                ax1.text(
                    x,
                    c * (1.08, 1.45, 1.95)[j],
                    str(c),
                    ha="center",
                    va="bottom",
                    fontsize=6.8,
                    color=COLORS[k],
                )
    ax1.set_yscale("log")
    ax1.set_ylim(0.7, 40000)
    ax1.set_xticks(np.arange(len(bins)))
    ax1.set_xticklabels(labels, fontsize=8.6)
    ax1.set_xlabel("연속 도착 사이 간격 (ms)", fontsize=9.2)
    ax1.set_ylabel("120초 세션에서 발생 횟수 (로그)", fontsize=9.2)
    ax1.set_title(
        "버스트 링크는 10 ms 격자가 60~300 ms 구멍으로 끊긴다",
        fontsize=10.4,
        color=INK,
        loc="left",
    )
    ax1.legend(fontsize=8.0, frameon=False, loc="upper right")
    style(ax1)
    ax1.grid(axis="y", color=GRID, which="both")

    for k in ("D", "E"):
        xs = ARR[f"{k}__sec_biggap"]
        ys = ARR[f"{k}__sec_miss"]
        keep = ys > 0
        r = m(k, "corr_gap_miss")
        ax2.scatter(
            xs[keep],
            ys[keep],
            s=24,
            color=COLORS[k],
            alpha=0.7,
            edgecolors="white",
            linewidths=0.5,
            label=f"{k}. 초과 있는 초 (r = {r:.2f})",
        )
        if keep.sum() > 2:
            a, b = np.polyfit(xs[keep], ys[keep], 1)
            xr = np.linspace(xs[keep].min(), xs[keep].max(), 20)
            ax2.plot(xr, a * xr + b, color=COLORS[k], lw=1.3, ls="--", alpha=0.9)
    ax2.set_xlabel("1초 구간에서 30 ms 를 넘은 도착 간격 수", fontsize=9.2)
    ax2.set_ylabel("그 1초의 데드라인 초과율 (%)", fontsize=9.2)
    ax2.set_title(
        "간격이 벌어진 초에 초과가 몰린다 (상관 r 0.40~0.87)",
        fontsize=10.4,
        color=INK,
        loc="left",
    )
    ax2.legend(fontsize=8.0, frameon=False, loc="upper left")
    style(ax2)
    fig.tight_layout()
    fig.savefig(OUT / "02-gaps.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 3. 콜백 지연 분포 ─────────────
def chart_callback() -> None:
    fig, ax = plt.subplots(figsize=(12.6, 5.2))
    labels = []
    for i, k in enumerate(ORDER):
        y = len(ORDER) - 1 - i
        p50, p95, p99 = m(k, "cb_p50"), m(k, "cb_p95"), m(k, "cb_p99")
        mx = m(k, "cb_max")
        ax.plot(
            [p50, p95], [y, y], color=COLORS[k], lw=7, solid_capstyle="butt", alpha=0.30
        )
        ax.plot(
            [p95, p99],
            [y, y],
            color=COLORS[k],
            lw=3.4,
            solid_capstyle="butt",
            alpha=0.85,
        )
        ax.plot([p99, mx], [y, y], color=COLORS[k], lw=1.0, alpha=0.6)
        ax.plot([p50], [y], marker="o", ms=5.5, color=COLORS[k], zorder=4)
        ax.plot([p95], [y], marker="o", ms=5.0, color=COLORS[k], zorder=4, mfc="white")
        ax.plot(
            [p99],
            [y],
            marker="D",
            ms=6.0,
            color=COLORS[k],
            zorder=4,
            mec="white",
            mew=0.8,
        )
        ax.text(
            mx + 4,
            y,
            f"p50 {p50:.1f} · p95 {p95:.1f} · p99 {p99:.1f}",
            va="center",
            fontsize=8.2,
            color=INK,
        )
        labels.append(f"{k}. {V[k]['label'].split('. ', 1)[1]}")
    ax.axvline(P["deadline_ms"], color=INK, ls=(0, (5, 3)), lw=1.4)
    ax.text(
        P["deadline_ms"] + 1.5,
        len(ORDER) - 0.35,
        "앱 데드라인 30 ms",
        fontsize=9.0,
        color=INK,
    )
    ax.set_yticks(range(len(ORDER)))
    ax.set_yticklabels(labels[::-1], fontsize=9.0)
    ax.set_xlim(0, 145)
    ax.set_ylim(-0.6, len(ORDER) - 0.25)
    ax.set_xlabel(
        "생성→콜백 지연 (ms)  ·  굵은 선 = p50~p95, 얇은 선 = p95~p99, 가는 선 = 최대",
        fontsize=9.0,
    )
    ax.set_title(
        "중앙값은 2~6 ms 로 비슷한데, p99 는 12 ms 에서 67 ms 까지 벌어진다",
        fontsize=11.2,
        color=INK,
        loc="left",
    )
    style(ax, axis="x")
    fig.tight_layout()
    fig.savefig(OUT / "03-callback.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 4. 실행 터미널 ─────────────
def chart_terminal() -> None:
    out = (
        subprocess.run(
            ["python3", str(Path(__file__).resolve().parent / "sim.py")],
            capture_output=True,
            text=True,
            check=True,
        )
        .stdout.strip()
        .splitlines()
    )
    out = [ln for ln in out if not ln.startswith("saved")]
    wrapped: list[str] = []
    for ln in out:
        if len(ln) <= 148:
            wrapped.append(ln)
            continue
        cur = ln
        while len(cur) > 148:
            cut = cur.rfind("·", 0, 148)
            if cut < 60:
                cut = 148
            wrapped.append(cur[: cut + 1].rstrip())
            cur = "      " + cur[cut + 1 :].lstrip()
        wrapped.append(cur)
    out = wrapped
    env = (
        subprocess.run(
            ["/bin/bash", "-lc", "uname -srm && python3 -V && nproc"],
            capture_output=True,
            text=True,
        )
        .stdout.strip()
        .splitlines()
    )
    lines = (
        ["$ uname -srm && python3 -V && nproc"]
        + env
        + [""]
        + ["$ python3 experiments/wireless/day6/sim.py"]
        + out
    )
    line_h = 0.215
    fig_h = len(lines) * line_h + 0.80
    fig = plt.figure(figsize=(12.0, fig_h))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, fig_h)
    ax.axis("off")
    ax.add_patch(plt.Rectangle((0, 0), 100, fig_h, color="#12161d"))
    ax.add_patch(plt.Rectangle((0, fig_h - 0.34), 100, 0.34, color="#1d232c"))
    ax.text(1.2, fig_h - 0.17, "● ● ●", fontsize=7.5, color="#5c6673", va="center")
    ax.text(
        50,
        fig_h - 0.17,
        "wireless-day6 — sim.py (120초 × 6변형 × 5시드)",
        fontsize=7.5,
        color="#8b95a3",
        ha="center",
        va="center",
    )
    for i, ln in enumerate(lines):
        y = fig_h - 0.56 - i * line_h
        color = "#8ff0a4" if ln.startswith("$") else "#d7dee8"
        if ln.startswith("["):
            color = "#c9d7f0"
        elif (
            ln.startswith("    RTO")
            or ln.startswith("    배치")
            or ln.startswith("    스파이크")
        ):
            color = "#8b95a3"
        ax.text(
            1.2,
            y,
            ln,
            fontsize=7.1,
            color=color,
            family="Noto Sans Mono CJK KR",
            va="center",
        )
    fig.savefig(OUT / "04-terminal.png", dpi=160, facecolor="#12161d")
    plt.close(fig)
    (REP / "terminal.txt").write_text("\n".join(lines) + "\n")


# ───────────── 5. RTO·배치 스윕 ─────────────
def chart_sweep() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.0, 4.9), gridspec_kw={"wspace": 0.28}
    )

    rows = SIM["sweep_rto"]
    x = np.arange(len(rows))
    drop = [r["drop"] for r in rows]
    miss = [r["miss"] for r in rows]
    ax1.axvspan(1.5, 4.5, color="#eef3fa", zorder=0)
    ax1.text(
        3.0,
        2.62,
        "최선 대역\n10~25 ms",
        ha="center",
        va="center",
        fontsize=8.2,
        color=BLUE,
        bbox=dict(facecolor="white", edgecolor="#c6d7ee", linewidth=0.8, pad=2.5),
    )
    ax1.bar(x, drop, color="#f0c4bc", edgecolor=RED, lw=0.9, label="앱 드롭")
    ax1.bar(
        x,
        miss,
        bottom=drop,
        color="#c6d7ee",
        edgecolor=BLUE,
        lw=0.9,
        label="데드라인 초과",
    )
    for xi, d, ms in zip(x, drop, miss):
        ax1.text(
            xi, d + ms + 0.08, f"{d + ms:.1f}", ha="center", fontsize=7.2, color=INK
        )
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{r['rto']:.0f}" for r in rows], fontsize=7.6)
    ax1.set_xlabel("재전송 타임아웃 RTO (ms)", fontsize=9.2)
    ax1.set_ylabel("실패율 (%) — 드롭 + 초과", fontsize=9.2)
    ax1.set_ylim(0, 4.3)
    ax1.set_title(
        "RTO 를 늘리면 드롭은 줄고 초과가 는다 (총합 1.8 → 3.1 %)",
        fontsize=10.2,
        color=INK,
        loc="left",
    )
    ax1.legend(
        fontsize=8.2,
        frameon=True,
        facecolor="white",
        edgecolor="#dfe3ea",
        loc="upper left",
    )
    style(ax1)

    rows2 = SIM["sweep_batch"]
    x2 = np.arange(len(rows2))
    p99 = [r["p99"] for r in rows2]
    ms = [r["miss"] for r in rows2]
    ax2.bar(x2, p99, color=PALE_ORANGE, edgecolor=ORANGE, lw=1.0)
    for xi, v, mv in zip(x2, p99, ms):
        ax2.text(xi, v + 0.6, f"{v:.0f}", ha="center", fontsize=7.0, color="#9a5514")
        ax2.text(
            xi, 1.2, f"{mv:.1f}%", ha="center", fontsize=6.8, color=BLUE, rotation=90
        )
    ax2.set_xticks(x2)
    ax2.set_xticklabels([f"{r['batch']:g}" for r in rows2], fontsize=7.8)
    ax2.set_xlabel("SDK 배치(링거) 주기 (ms)", fontsize=9.2)
    ax2.set_ylabel("콜백 p99 (ms)", fontsize=9.2)
    ax2.set_ylim(0, 48)
    ax2.set_title(
        "링거를 24 ms 로 두면 p99 40 ms (RTO 10 고정, 막대 안 숫자는 초과율)",
        fontsize=10.2,
        color=INK,
        loc="left",
    )
    ax2.grid(axis="y", color=GRID)
    ax2.set_axisbelow(True)
    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)

    fig.suptitle(
        "재전송 타임아웃은 드롭과 초과를 맞바꾸고, 배치는 p99 를 통째로 민다 (시드 4개 평균)",
        fontsize=11.2,
        color=INK,
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(OUT / "05-sweep.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 6. 게이트 매트릭스 ─────────────
def gates(k: str) -> dict:
    return {
        "G1 앱 드롭 ≤ 0.05 %": m(k, "app_loss_pct") <= 0.05,
        "G2 콜백 p99 ≤ 20 ms": m(k, "cb_p99") <= 20.0,
        "G3 초과율 ≤ 0.3 %": m(k, "miss_pct") <= 0.3,
        "G4 최악 1초 ≤ 3 %": m(k, "worst_1s_miss") <= 3.0,
        "G5 중복 ≤ 1 %": m(k, "dup_pct") <= 1.0,
        "G6 재전송 ≤ 1.05/프레임": m(k, "attempts_per_frame") <= 1.05,
    }


def chart_gates() -> None:
    G = {k: gates(k) for k in ORDER}
    names = list(G["A"].keys())
    mat = np.array([[1.0 if G[k][n] else 0.0 for k in ORDER] for n in names])
    cmap = LinearSegmentedColormap.from_list("g", [RED, "#e8b5ae", PALE_GREEN, GREEN])
    fig, ax = plt.subplots(figsize=(12.8, 4.9))
    ax.imshow(mat, cmap=cmap, aspect="auto", vmin=0, vmax=1)
    counts = [sum(G[k].values()) for k in ORDER]
    ax.set_xticks(range(len(ORDER)))
    ax.set_xticklabels(
        [
            f"{k}. {V[k]['label'].split('. ', 1)[1]}\n{counts[i]}/6 통과"
            for i, k in enumerate(ORDER)
        ],
        fontsize=8.4,
    )
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(names, fontsize=9.0)
    for r, n in enumerate(names):
        for c, k in enumerate(ORDER):
            ax.text(
                c,
                r,
                "PASS" if G[k][n] else "FAIL",
                ha="center",
                va="center",
                fontsize=8.8,
                fontweight="bold",
                color="#134d2c" if G[k][n] else "white",
            )
    ax.set_title(
        "무선 SDK 게이트 6종 — 실험실 6/6, 현장 기본값 0/6",
        fontsize=11.4,
        color=INK,
        pad=12,
    )
    ax.set_xticks(np.arange(-0.5, len(ORDER), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(names), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=2.4)
    ax.tick_params(which="minor", length=0)
    fig.tight_layout()
    fig.savefig(OUT / "06-gates.png", dpi=160, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    chart_model()
    chart_gaps()
    chart_callback()
    chart_terminal()
    chart_sweep()
    chart_gates()
    for p in sorted(OUT.glob("0*.png")):
        print(p.name, p.stat().st_size // 1024, "KB")
