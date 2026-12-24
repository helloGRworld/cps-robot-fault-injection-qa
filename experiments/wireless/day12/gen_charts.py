"""무선 FW QA #12편 캡처 — 실측 리포트(bus.json)만으로 그린다.

    python3 experiments/wireless/day12/bus_sync.py --json reports/wireless-day12/bus.json
    python3 experiments/wireless/day12/gen_charts.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle

try:
    from experiments.wireless.day12 import bus_sync as S
except ImportError:  # run as a script
    import bus_sync as S  # type: ignore


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parent


ROOT = _root()
REP = Path(os.environ.get("WIRELESS_DAY12_REP", ROOT / "reports" / "wireless-day12"))
IMGS = Path(os.environ.get("WIRELESS_DAY12_IMGS", Path(__file__).resolve().parent))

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
DARKRED = "#7b1f1f"
GREEN = "#2e8b57"
GREY = "#7f8794"
PURPLE = "#8b5f9e"
TEAL = "#1f7a7a"
GRID = "#eef1f6"
LIGHT = "#f4f6f9"

R = json.loads((REP / "bus.json").read_text())
B = R["scenarios"]
ORDER = list(B)
L = R["limits"]


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def save(fig, name: str, tight: bool = True) -> None:
    IMGS.mkdir(parents=True, exist_ok=True)
    if tight:
        try:
            fig.tight_layout()
        except Exception:  # noqa: BLE001 - figures built with add_axes
            pass
    fig.savefig(IMGS / name, dpi=135, facecolor="white")
    plt.close(fig)
    print("wrote", IMGS / name)


# ── 01 아키텍처: 로그 한 줄이 지나는 길 ─────────────────────────────────────
def chart_harness() -> None:
    fig = plt.figure(figsize=(11.8, 5.9))
    ax = fig.add_axes([0.015, 0.03, 0.97, 0.92])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 64)
    ax.axis("off")
    ax.text(
        1,
        61.8,
        "한 줄 로그가 호스트에 닿기까지 — 세 버스, 그리고 다섯 조각 오프셋",
        fontsize=13.2,
        color=INK,
        fontweight="bold",
    )

    def box(x, y, w, h, edge, fc="white", lw=1.5):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.3,rounding_size=0.9",
                linewidth=lw,
                edgecolor=edge,
                facecolor=fc,
            )
        )

    def arrow(x0, y0, x1, y1, col=INK, lw=1.4, style_="-|>", ls="-"):
        ax.add_patch(
            FancyArrowPatch(
                (x0, y0),
                (x1, y1),
                arrowstyle=style_,
                mutation_scale=11,
                linewidth=lw,
                color=col,
                linestyle=ls,
                connectionstyle="arc3,rad=0",
            )
        )

    # DUT
    box(1.2, 20.0, 27.5, 34.5, BLUE)
    ax.text(2.8, 52.0, "DUT · 무선 FW", fontsize=10.6, color=BLUE, fontweight="bold")
    dut = [
        "이벤트 로그 20 Hz · 80 B/줄",
        "링 버퍼 4,096 B = 51줄",
        "타임스탬프 1 ms 틱  t_enqueue",
        "큐 대기 기록  t_dequeue − t_enqueue",
        "클록 드리프트 12 / 40 / 150 ppm",
    ]
    for i, t in enumerate(dut):
        ax.text(2.8, 47.4 - i * 5.1, "· " + t, fontsize=8.7, color=INK)

    # host
    box(71.0, 20.0, 27.5, 34.5, GREEN)
    ax.text(
        72.6,
        52.0,
        "호스트 · 테스트 벤치",
        fontsize=10.6,
        color=GREEN,
        fontweight="bold",
    )
    host = [
        "USB-UART 브리지 1 ms 폴링  δ_usb",
        "도착 시각  t_arrival",
        "동기 펄스 캡처 1 ms 해상도",
        "재구성  t=(ts−a)/(1+b) − q − 6.944 − 0.5",
    ]
    for i, t in enumerate(host):
        ax.text(72.6, 47.4 - i * 5.1, "· " + t, fontsize=8.7, color=INK)

    # buses in the middle
    box(32.5, 43.0, 35.0, 10.5, BLUE, "#eef4fb")
    ax.text(
        34.0,
        50.4,
        "UART 115200 8N1 — 로그 경로",
        fontsize=9.4,
        color=BLUE,
        fontweight="bold",
    )
    ax.text(34.0, 45.4, "80 B × 10 bit / 115200 = 6.944 ms/줄", fontsize=8.7, color=INK)

    box(32.5, 30.0, 16.5, 10.0, ORANGE, "#fdf3e8")
    ax.text(33.8, 37.4, "SPI 버스트", fontsize=9.2, color=ORANGE, fontweight="bold")
    ax.text(33.8, 32.6, "36 ms / 50 ms\n= 72 % 점유", fontsize=8.3, color=INK)

    box(51.0, 30.0, 16.5, 10.0, TEAL, "#e9f4f4")
    ax.text(52.3, 37.4, "SDIO 버스트", fontsize=9.2, color=TEAL, fontweight="bold")
    ax.text(52.3, 32.6, "25 ms / 45 ms\n= 55.6 % 점유", fontsize=8.3, color=INK)

    ax.text(
        50.0,
        28.2,
        "DMA 1채널 공유 — 버스트 동안 로그는 못 나간다 (큐 대기)",
        ha="center",
        va="center",
        fontsize=8.1,
        color=DARKRED,
    )

    box(32.5, 20.0, 35.0, 5.6, PURPLE, "#f4eff7")
    ax.text(
        34.0,
        22.8,
        "GPIO 동기 펄스 1 Hz → 호스트 캡처 (1 ms)",
        fontsize=8.9,
        color=PURPLE,
        fontweight="bold",
    )

    arrow(29.0, 48.0, 32.3, 48.0, BLUE, 1.6)
    arrow(67.8, 48.0, 70.8, 48.0, BLUE, 1.6)
    arrow(29.0, 35.0, 32.3, 35.0, ORANGE, 1.4, ls="--")
    arrow(29.0, 27.8, 32.3, 27.8, PURPLE, 1.4, ls="--")
    arrow(67.8, 23.0, 70.8, 23.0, PURPLE, 1.4, ls="--")

    # bottom: the offset decomposition
    box(1.2, 1.2, 97.3, 15.8, GREY, LIGHT, lw=1.1)
    ax.text(
        2.8,
        14.0,
        "offset(t)  =  431.7 ms (부팅 오프셋)  +  drift · t  +  q_wait  +  6.944 ms (직렬화)  +  δ_usb (0~1 ms)",
        fontsize=10.2,
        color=INK,
        fontweight="bold",
    )
    cols = [
        ("보정 없음", f"{B['S0']['resid_p99_ms']['M0']:.1f} ms", GREY),
        ("부팅 1회", f"{B['S0']['resid_p99_ms']['M1']:.1f} ms", ORANGE),
        ("1 Hz 동기 펄스", f"{B['S0']['resid_p99_ms']['M3']:.1f} ms", BLUE),
        ("+ 큐 지연 보상", f"{B['S0']['resid_p99_ms']['M4']:.2f} ms", GREEN),
    ]
    for i, (label, val, col) in enumerate(cols):
        x = 3.0 + i * 24.3
        ax.text(x, 8.2, label, fontsize=8.6, color=GREY)
        ax.text(x, 4.4, val, fontsize=13.0, color=col, fontweight="bold")
        if i < 3:
            arrow(x + 14.2, 5.6, x + 22.4, 5.6, GREY, 1.3)
    save(fig, "01-harness.png", tight=False)


# ── 02 버스 점유율 ──────────────────────────────────────────────────────────
def chart_bus() -> None:
    fig, ax = plt.subplots(figsize=(11.8, 5.9))
    ys = np.arange(len(ORDER))[::-1]
    h = 0.25
    series = [
        ("UART", "uart_occ_pct", BLUE),
        ("SPI", "spi_occ_pct", ORANGE),
        ("SDIO", "sdio_occ_pct", TEAL),
    ]
    for k, (name, key, col) in enumerate(series):
        vals = [B[s][key] for s in ORDER]
        offs = (1 - k) * h
        ax.barh(ys + offs, vals, height=h * 0.92, color=col, label=name)
        for y, v in zip(ys + offs, vals):
            ax.text(v + 0.9, y, f"{v:.1f}", va="center", fontsize=8.0, color=col)
    ax.axvline(L["bus_occ"], color=RED, lw=1.4, ls="--")
    ax.text(
        L["bus_occ"] + 0.8,
        len(ORDER) - 0.55,
        f"게이트 {L['bus_occ']:.0f} %",
        color=RED,
        fontsize=8.8,
    )
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{s}  {B[s]['label']}" for s in ORDER], fontsize=9.4)
    ax.set_xlim(0, 82)
    ax.set_xlabel(
        "런 동안 버스가 바쁜 시간 (%) — 600초 × 3시드 평균", fontsize=9.2, color=GREY
    )
    ax.legend(frameon=False, fontsize=8.8, loc="lower right", ncol=3)
    style(ax, axis="x")
    ax.set_title(
        "점유율 예산 60 % — S3은 예산 안(55.6 %)인데도 아래 지연 칸이 빨강이다",
        fontsize=11.4,
        color=INK,
    )
    save(fig, "02-bus.png")


# ── 03 로그 손실과 대기 지연 ────────────────────────────────────────────────
def chart_log() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.8))
    ys = np.arange(len(ORDER))[::-1]

    ax = axes[0]
    loss = [B[s]["loss_pct"] for s in ORDER]
    cols = [RED if v > L["log_loss"] else GREEN for v in loss]
    ax.barh(ys, loss, color=cols, height=0.56)
    for y, v, s in zip(ys, loss, ORDER):
        ax.text(
            v + 0.8,
            y,
            f"{v:.2f} %" if v > 0 else "0.00 %",
            va="center",
            fontsize=8.6,
            color=RED if v > 0 else GREEN,
            fontweight="bold" if v > 0 else "normal",
        )
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{s}  {B[s]['label']}" for s in ORDER], fontsize=9.0)
    ax.set_xlim(0, 46)
    ax.set_xlabel("버퍼가 가득 차 버린 줄 (%) · 예산 0.1 %", fontsize=9.0, color=GREY)
    style(ax, axis="x")
    ax.set_title(
        "로그 손실 — 폭주 8초에 80 B/줄이 115200을 넘는다", fontsize=10.4, color=INK
    )

    ax = axes[1]
    q = [B[s]["queue_p99_ms"] for s in ORDER]
    r = [B[s]["resid_p99_ms"]["M3"] for s in ORDER]
    ax.barh(ys + 0.17, q, height=0.32, color=BLUE, label="큐 대기 p99")
    ax.barh(
        ys - 0.17, r, height=0.32, color=RED, alpha=0.85, label="동기화 잔차 p99 (M3)"
    )
    for y, a, b_ in zip(ys, q, r):
        ax.text(
            462,
            y,
            f"{a:.1f} / {b_:.1f} ms",
            va="center",
            ha="right",
            fontsize=8.2,
            color=INK,
        )
    ax.axvline(L["queue_p99"], color=BLUE, lw=1.3, ls="--")
    ax.axvline(L["resid_p99"], color=RED, lw=1.3, ls=":")
    ax.text(120, 2.92, "점선 = 잔차 게이트 15 ms", color=RED, fontsize=8.2)
    ax.text(120, 2.52, "대시 = 대기 게이트 20 ms", color=BLUE, fontsize=8.2)
    ax.text(
        120,
        2.12,
        "파랑 막대 = 큐 대기 p99 · 빨강 막대 = 잔차 p99 (M3)",
        color=GREY,
        fontsize=8.0,
    )
    ax.set_yticks(ys)
    ax.set_yticklabels([])
    ax.set_xlim(0, 470)
    ax.set_ylim(-0.6, len(ORDER) - 0.4)
    ax.set_xlabel(
        "ms · 오른쪽 숫자는 큐 대기 / 잔차 · 600초 × 3시드 평균",
        fontsize=8.8,
        color=GREY,
    )
    style(ax, axis="x")
    ax.set_title(
        "손실 0 %인 S2·S3도 지연은 빨강 — 잔차는 큐 대기를 그대로 물려받는다",
        fontsize=10.4,
        color=INK,
    )
    save(fig, "03-log.png")


# ── 04 오프셋과 보정 방법 ───────────────────────────────────────────────────
def chart_offset() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.8), gridspec_kw=dict(width_ratios=[1.05, 1.0])
    )

    ax = axes[0]
    curves = [
        ("S0", "12 ppm", BLUE, B["S0"]["offset_curve"]),
        ("S5", "40 ppm", ORANGE, B["S5"]["offset_curve"]),
        ("S4", "150 ppm", RED, B["S4"]["offset_curve"]),
    ]
    for s, ppm, col, c in curves:
        ax.plot(
            c["t_s"], c["m1_ms"], color=col, lw=2.0, label=f"{s}  {ppm} · 부팅 1회 보정"
        )
    c4f = R["s4_synced"]["offset_curve"]
    ax.plot(
        c4f["t_s"],
        c4f["m3_ms"],
        color=TEAL,
        lw=1.8,
        ls="--",
        label="S4 150 ppm · 1 Hz 동기 펄스 켤 때",
    )
    for s, ppm, col, c in curves:
        ax.annotate(
            f"{c['m1_ms'][-1]:.1f} ms",
            xy=(c["t_s"][-1], c["m1_ms"][-1]),
            xytext=(4, -3),
            textcoords="offset points",
            fontsize=8.4,
            color=col,
            fontweight="bold",
        )
    ax.annotate(
        "1 Hz 펄스: 평균 −0.2 ms",
        xy=(c4f["t_s"][-1], c4f["m3_ms"][-1]),
        xytext=(-6, 26),
        textcoords="offset points",
        ha="right",
        fontsize=8.2,
        color=TEAL,
    )
    ax.axhline(0, color=GREY, lw=0.8)
    ax.set_xlim(0, 655)
    ax.set_ylim(-6, 100)
    ax.set_xlabel("런 시간 (s) · 600초 평균 30초 구간", fontsize=9.0, color=GREY)
    ax.set_ylabel("오프셋 (ms)", fontsize=9.2, color=GREY)
    ax.legend(frameon=False, fontsize=8.0, loc="upper left")
    style(ax)
    ax.set_title(
        "동기 1회 보정 후 오프셋 — 150 ppm이면 600초에 89 ms", fontsize=10.4, color=INK
    )

    ax = axes[1]
    methods = list(S.SYNC_METHODS)
    mcols = [GREY, ORANGE, PURPLE, BLUE, GREEN]
    x = np.arange(len(ORDER))
    w = 0.16
    for k, (m, col) in enumerate(zip(methods, mcols)):
        vals = [B[s]["resid_p99_ms"][m] for s in ORDER]
        ax.bar(
            x + (k - 2) * w,
            vals,
            width=w * 0.92,
            color=col,
            label=f"{m} {S.SYNC_METHOD_LABELS[m]}",
        )
        if m in ("M3", "M4"):
            for xi, v in zip(x + (k - 2) * w, vals):
                ax.text(
                    xi,
                    v * 1.12,
                    f"{v:.1f}" if v >= 10 else f"{v:.2f}",
                    ha="center",
                    fontsize=7.0,
                    color=col,
                    rotation=90,
                    va="bottom",
                )
    ax.axhline(L["resid_p99"], color=RED, lw=1.2, ls="--")
    ax.text(
        -0.42, L["resid_p99"] * 1.18, "게이트 15 ms", ha="left", fontsize=8.2, color=RED
    )
    ax.set_yscale("log")
    ax.set_ylim(1, 1600)
    ax.set_xticks(x)
    ax.set_xticklabels(ORDER, fontsize=9.4)
    ax.set_ylabel("잔차 p99 (ms, 로그 눈금)", fontsize=9.0, color=GREY)
    ax.legend(frameon=False, fontsize=7.4, loc="upper right", ncol=2)
    style(ax)
    ax.set_title(
        "보정 방법에 따라 439 ms → 1.35 ms — M4는 큐 지연까지 뺀다",
        fontsize=10.4,
        color=INK,
    )
    save(fig, "04-offset.png")


# ── 05 스윕 4종 ─────────────────────────────────────────────────────────────
def chart_sweep() -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11.8, 7.6))
    sw = R["sweeps"]

    ax = axes[0][0]
    e = sw["baud"]
    xs = np.arange(len(e))
    vals = [x["loss_pct"] for x in e]
    cols = [RED if v > L["log_loss"] else GREEN for v in vals]
    ax.bar(xs, vals, color=cols, width=0.58)
    for xi, v in zip(xs, vals):
        ax.text(
            xi,
            v + 1.4,
            f"{v:.2f} %" if v < 10 else f"{v:.1f} %",
            ha="center",
            fontsize=8.4,
            color=RED if v > L["log_loss"] else GREEN,
            fontweight="bold",
        )
    ax.axhline(L["log_loss"], color=GREY, lw=1.0, ls="--")
    ax.set_xticks(xs)
    ax.set_xticklabels(
        [f"{x['baud'] // 1000}.{(x['baud'] % 1000) // 100}k" for x in e], fontsize=8.6
    )
    ax.set_ylim(0, 72)
    ax.set_xlabel(
        "콘솔 UART 속도 (bps) · 점선 = 손실 예산 0.1 % · 같은 로그 폭주(S1)",
        fontsize=8.8,
        color=GREY,
    )
    ax.set_ylabel("로그 손실 (%)", fontsize=9.0, color=GREY)
    style(ax)
    ax.set_title(
        "속도를 올려야 끝난다 — 230.4k는 0.30 %로 아직 빨강", fontsize=9.8, color=INK
    )

    ax = axes[0][1]
    e = sw["burst"]
    xs = [x["burst_ms"] for x in e]
    ys = [x["queue_p99_ms"] for x in e]
    ax.plot(xs, ys, marker="o", color=BLUE, lw=2.0)
    for x, y in zip(xs, ys):
        ax.annotate(
            f"{y:.1f}",
            xy=(x, y),
            xytext=(0, 7),
            textcoords="offset points",
            ha="center",
            fontsize=8.0,
            color=BLUE,
        )
    ax.axhline(L["queue_p99"], color=RED, lw=1.3, ls="--")
    ax.text(0.6, L["queue_p99"] + 1.2, "게이트 20 ms", fontsize=8.4, color=RED)
    ax.text(
        26,
        12.5,
        "점유율 40 % 고정\n버스트 길이만 바꿈",
        ha="right",
        fontsize=8.2,
        color=GREY,
    )
    ax.set_xscale("log")
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{v:g}" for v in xs], fontsize=8.4)
    ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.tick_params(axis="x", which="minor", length=0)
    ax.set_ylim(0, 42)
    ax.set_xlabel("한 번에 DMA를 잡는 시간 (ms)", fontsize=8.8, color=GREY)
    ax.set_ylabel("큐 대기 p99 (ms)", fontsize=9.0, color=GREY)
    style(ax)
    ax.set_title(
        "같은 40 %인데 8 ms → 33 ms — 점유율이 아니라 버스트 길이다",
        fontsize=9.8,
        color=INK,
    )

    ax = axes[1][0]
    e = sw["ring"]
    xs = [x["ring_kb"] for x in e]
    loss = [x["loss_pct"] for x in e]
    ax.bar(np.arange(len(xs)), loss, color=BLUE, width=0.58, label="손실 %")
    for xi, v in zip(np.arange(len(xs)), loss):
        ax.text(xi, v + 0.8, f"{v:.1f}", ha="center", fontsize=8.0, color=BLUE)
    ax.set_xticks(np.arange(len(xs)))
    ax.set_xticklabels([str(x) for x in xs], fontsize=8.4)
    ax.set_ylim(0, 52)
    ax.set_xlabel("링 버퍼 크기 (KB) · 80 B/줄", fontsize=8.8, color=GREY)
    ax.set_ylabel("로그 손실 (%)", fontsize=9.0, color=BLUE)
    style(ax)
    ax2 = ax.twinx()
    ax2.plot(
        np.arange(len(xs)),
        [x["queue_max_ms"] / 1000.0 for x in e],
        marker="s",
        color=RED,
        lw=1.8,
        label="최대 대기 (s)",
    )
    ax2.set_ylabel("최대 대기 (s)", fontsize=9.0, color=RED)
    ax2.set_ylim(0, 7.0)
    ax2.spines["top"].set_visible(False)
    ax2.text(
        len(xs) - 0.6,
        6.4,
        "5.84 s",
        ha="right",
        fontsize=8.2,
        color=RED,
        fontweight="bold",
    )
    ax.text(
        0.2,
        44.5,
        "버퍼를 키우면 손실은 39 → 8 %로 줄지만\n지연은 0.08 → 5.84 s로 커진다",
        fontsize=8.2,
        color=INK,
    )
    ax.set_title(
        "링 버퍼 — 손실을 줄이는 게 아니라 지연으로 바꾼다", fontsize=9.8, color=INK
    )

    ax = axes[1][1]
    e = sw["drift"]
    xs = [x["drift_ppm"] for x in e]
    once = [x["once_resid_p99_ms"] for x in e]
    per = [x["periodic_resid_p99_ms"] for x in e]
    ax.plot(xs, once, marker="o", color=RED, lw=2.0, label="부팅 1회 보정")
    ax.plot(xs, per, marker="s", color=BLUE, lw=2.0, label="1 Hz 동기 펄스")
    for x, a, b_ in zip(xs, once, per):
        if x in (50.0, 150.0, 200.0):
            ax.annotate(
                f"{a:.0f}",
                xy=(x, a),
                xytext=(0, 7),
                ha="center",
                textcoords="offset points",
                fontsize=8.0,
                color=RED,
            )
    ax.annotate(
        f"{per[-1]:.1f}",
        xy=(xs[-1], per[-1]),
        xytext=(-6, 10),
        ha="right",
        textcoords="offset points",
        fontsize=8.2,
        color=BLUE,
    )
    ax.axhline(L["resid_p99"], color=GREY, lw=1.1, ls="--")
    ax.text(66, L["resid_p99"] + 3.0, "게이트 15 ms", fontsize=8.2, color=GREY)
    ax.set_xlim(-5, 215)
    ax.set_ylim(0, 130)
    ax.set_xlabel("DUT 클록 드리프트 (ppm)", fontsize=8.8, color=GREY)
    ax.set_ylabel("동기화 잔차 p99 (ms)", fontsize=9.0, color=GREY)
    ax.legend(frameon=False, fontsize=8.2, loc="upper left")
    style(ax)
    ax.set_title(
        "드리프트는 1회 보정으로 안 된다 — 1 Hz 펄스는 200 ppm에서도 8.5 ms",
        fontsize=9.8,
        color=INK,
    )
    fig.suptitle(
        "무엇을 바꾸면 숫자가 움직이는가 — 속도 · 버스트 길이 · 버퍼 · 동기",
        fontsize=12.4,
        color=INK,
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.975))
    save(fig, "05-sweep.png", tight=False)


# ── 06 게이트 ───────────────────────────────────────────────────────────────
def _cell(v: float, key: str) -> str:
    if key == "bus_occ":
        return f"{v:.1f}%"
    if key == "log_loss":
        return "0" if v == 0 else f"{v:.1f}%"
    if key in ("queue_p99", "resid_p99"):
        return f"{v:.0f}" if v >= 10 else f"{v:.1f}"
    if key == "drift_err":
        return f"{v:.0f}"
    return f"{v:.0f}"


def chart_gate() -> None:
    fig = plt.figure(figsize=(11.8, 5.9))
    ax = fig.add_axes([0.16, 0.30, 0.56, 0.56])
    checks0 = B["S0"]["gate"]["checks"]
    keys = [c["key"] for c in checks0]
    headers = [
        "점유율\n≤60 %",
        "손실\n≤0.1 %",
        "대기 p99\n≤20 ms",
        "잔차 p99\n≤15 ms",
        "드리프트오차\n≤10 ppm",
        "동기 간격\n≤2 s",
    ]
    nr, nc = len(ORDER), len(keys)
    for i, s in enumerate(ORDER):
        g = B[s]["gate"]
        for j, c in enumerate(g["checks"]):
            ok = c["ok"]
            y = nr - 1 - i
            ax.add_patch(
                Rectangle(
                    (j, y),
                    1,
                    1,
                    facecolor=GREEN if ok else RED,
                    edgecolor="white",
                    lw=1.6,
                    alpha=0.88,
                )
            )
            ax.text(
                j + 0.5,
                y + 0.5,
                _cell(c["value"], c["key"]),
                ha="center",
                va="center",
                fontsize=8.8,
                color="white",
                fontweight="bold",
            )
        ax.text(
            -0.12,
            nr - 1 - i + 0.5,
            f"{s}  {B[s]['label']}",
            ha="right",
            va="center",
            fontsize=8.9,
            color=INK,
        )
    ax.set_xlim(0, nc)
    ax.set_ylim(0, nr)
    ax.set_xticks([j + 0.5 for j in range(nc)])
    ax.set_xticklabels(headers, fontsize=7.8)
    ax.xaxis.tick_top()
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(
        "릴리스 기준 6개 — 합격 수가 아니라 빨간 칸의 이름이 원인이다",
        fontsize=11.0,
        color=INK,
        pad=26,
    )

    ax3 = fig.add_axes([0.745, 0.26, 0.245, 0.60])
    ax3.axis("off")
    ax3.text(
        0, 0.98, "빨간 칸이 이름하는 것", fontsize=9.8, color=INK, fontweight="bold"
    )
    rows = [
        ("S1", "3/6", "손실 · 지연 · 잔차", "폭주가 버퍼를 넘는다 (37.9 %)"),
        ("S2", "3/6", "점유 · 지연 · 잔차", "72 % 점유, 36 ms 버스트"),
        ("S3", "4/6", "지연 · 잔차", "55.6 %로 예산 안, 그래도 빨강"),
        ("S4", "3/6", "잔차 · 드리프트 · 간격", "버스는 정상, 동기 1회 → 89 ms"),
    ]
    for i, (s, score, red, why) in enumerate(rows):
        y = 0.86 - i * 0.17
        ax3.text(0, y, s, fontsize=9.8, color=RED, fontweight="bold")
        ax3.text(0.13, y, score, fontsize=8.6, color=GREY)
        ax3.text(0.30, y, red, fontsize=8.3, color=INK, fontweight="bold")
        ax3.text(0.30, y - 0.065, why, fontsize=8.0, color=GREY)
    ax3.text(0, 0.09, "S0·S5(참조) 6/6", fontsize=8.6, color=GREEN, fontweight="bold")

    ax2 = fig.add_axes([0.16, 0.04, 0.82, 0.17])
    ax2.axis("off")
    ax2.text(
        0,
        0.80,
        "M4(동기 펄스 + 큐 지연 보상)를 더하면",
        fontsize=9.6,
        color=INK,
        fontweight="bold",
    )
    ax2.text(
        0,
        0.26,
        "S0~S3·S5 잔차 1.34~1.35 ms — 남는 것은 USB 폴링 지터(0~1 ms)뿐. S4만 89.5 ms로 남는데, "
        "그건 버스가 아니라\n1 Hz 펄스가 없어서다. 같은 0 % 손실에도 S3은 37 ms, S2는 52 ms, S1은 358 ms를 기다린다.",
        fontsize=8.4,
        color=INK,
        linespacing=1.55,
    )
    save(fig, "06-gate.png")


def main() -> None:
    chart_harness()
    chart_bus()
    chart_log()
    chart_offset()
    chart_sweep()
    chart_gate()


if __name__ == "__main__":
    main()
