"""무선 FW QA #13편 캡처 — 실측 리포트(hil.json)만으로 그린다.

    python3 experiments/wireless/day13/hil_auto.py --json reports/wireless-day13/hil.json
    python3 experiments/wireless/day13/gen_charts.py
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
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

try:
    from experiments.wireless.day13 import hil_auto as H
except ImportError:  # run as a script
    import hil_auto as H  # type: ignore


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parent


ROOT = _root()
REP = Path(os.environ.get("WIRELESS_DAY13_REP", ROOT / "reports" / "wireless-day13"))
IMGS = Path(os.environ.get("WIRELESS_DAY13_IMGS", Path(__file__).resolve().parent))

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

R = json.loads((REP / "hil.json").read_text())
B = R["scenarios"]
ORDER = list(B)
L = R["limits"]
SW = R["sweeps"]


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


# ── 01 아키텍처: 플래시 1번, 리셋·부팅·검사 5번, 판정 ──────────────────────────
def chart_architecture() -> None:
    fig = plt.figure(figsize=(11.8, 5.9))
    ax = fig.add_axes([0.015, 0.03, 0.97, 0.92])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 64)
    ax.axis("off")
    ax.text(
        1,
        61.8,
        "HIL 자동화 벤치 — 플래시 1번, 리셋·부팅·검사 5번, 그리고 판정",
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

    # host runner
    box(1.2, 26.0, 26.4, 32.0, GREEN)
    ax.text(
        2.7, 55.6, "호스트 · 테스트 러너", fontsize=10.2, color=GREEN, fontweight="bold"
    )
    host = [
        "플래시 → 검증 → 반복 5회 → 판정",
        "핸드셰이크: 부팅 배너를 기다림 (≤ 5 s)",
        "검증: 이미지를 되읽어 비교, 재시도 2",
        "사전 확인: 래치가 지워졌나",
        "재현 게이트: GREEN / FLAKY / RED",
        "사이클 예산 45 s / 잡 (job)",
    ]
    for i, t in enumerate(host):
        ax.text(2.7, 51.4 - i * 5.0, "· " + t, fontsize=8.1, color=INK)

    # bench hardware
    box(34.0, 46.0, 30.0, 12.0, ORANGE, "#fdf3e8")
    ax.text(
        35.4, 55.6, "릴레이 전원 차단", fontsize=9.6, color=ORANGE, fontweight="bold"
    )
    ax.text(
        35.4, 52.0, "오프 1.5 s (S0) — 레일 방전 600 ± 45 ms", fontsize=8.0, color=INK
    )
    ax.text(
        35.4, 48.6, "브라운아웃 아래로 내려가야 '차가운' 부팅", fontsize=8.0, color=GREY
    )

    box(34.0, 27.5, 30.0, 15.0, BLUE, "#eef4fb")
    ax.text(35.4, 40.2, "DUT · 무선 FW", fontsize=9.6, color=BLUE, fontweight="bold")
    dut = [
        "부팅 850 ms (lognormal, σ 0.32)",
        "하드웨어 래치: 마이너스 테스트가 세움",
        "전원 차단만 래치를 지운다",
        "검사 4.0 s → 통과 → 래치 세움",
    ]
    for i, t in enumerate(dut):
        ax.text(35.4, 37.0 - i * 2.9, "· " + t, fontsize=7.9, color=INK)

    box(34.0, 13.0, 30.0, 11.5, TEAL, "#e9f4f4")
    ax.text(
        35.4,
        22.2,
        "USB 허브 포트 전원 리셋",
        fontsize=9.4,
        color=TEAL,
        fontweight="bold",
    )
    ax.text(
        35.4, 18.9, "브리지 재열거 1.4 s — DUT 전원은 그대로", fontsize=7.9, color=INK
    )
    ax.text(
        35.4, 15.4, "DTR 토글 150 ms → 소프트 리셋 (RAM만)", fontsize=7.9, color=INK
    )

    arrow(27.9, 52.0, 33.6, 52.0, ORANGE, 1.6)
    arrow(27.9, 19.2, 33.6, 19.2, TEAL, 1.6)
    arrow(49.0, 45.6, 49.0, 43.0, ORANGE, 1.6)
    arrow(49.0, 24.9, 49.0, 27.1, TEAL, 1.6)
    arrow(33.6, 32.0, 27.9, 32.0, BLUE, 1.4, ls="--")
    ax.text(30.8, 29.4, "배너", ha="center", fontsize=7.4, color=BLUE)

    # job flow (right column)
    flow = [
        (
            53.5,
            8.0,
            "① 플래시: 512 KiB = 64 × 8 KiB @ 921600",
            "5.69 s — 64블록 중 하나라도 실패하면 3.15 %",
            BLUE,
        ),
        (
            44.0,
            8.0,
            "② 검증: 되읽어 비교 (+5.69 s)",
            "불일치 → 재기록, 최대 재시도 2 → 잔여 0.003 %",
            PURPLE,
        ),
        (
            29.0,
            13.5,
            "③ 5회 반복: 리셋 → 배너 대기 → 사전 확인",
            "→ 검사 4.0 s → 래치 세움 (런당 6.4 s)",
            GREEN,
        ),
        (
            18.5,
            9.0,
            "④ 재현 게이트: 5회 결과로 판정",
            "5/5 GREEN · 0/5 RED · 섞이면 FLAKY",
            INK,
        ),
    ]
    for y, h, title, sub, col in flow:
        box(68.0, y, 30.4, h, col)
        ax.text(69.4, y + h - 2.4, title, fontsize=8.4, color=col, fontweight="bold")
        ax.text(69.4, y + h - 5.4, sub, fontsize=7.6, color=INK)
    ax.text(
        69.4, 33.2, "런당 1.5 + 0.89 + 0.05 + 4.0 = 6.44 s", fontsize=7.6, color=GREY
    )
    arrow(83.2, 53.3, 83.2, 52.3, GREY, 1.2)
    arrow(83.2, 43.8, 83.2, 42.8, GREY, 1.2)
    arrow(83.2, 28.8, 83.2, 27.8, GREY, 1.2)
    ax.text(
        69.4,
        16.2,
        f"정상 잡: 플래시 11.75 s(검증·재시도 포함) + 5 × 6.44 s = {B['S0']['cycle_s']:.2f} s < {L['cycle_s']:.0f} s",
        fontsize=7.4,
        color=GREY,
    )

    # bottom: four ways the bench lies about the firmware
    fault = [
        (
            "① 오프 < 방전 600 ms",
            "콜드부트 실패 → 배너 없음",
            "no_boot (S1 18.7 %)",
            ORANGE,
        ),
        (
            "② USB·DTR, 래치를 못 지움",
            "첫 런만 통과, 다음 4런 실패",
            "state_leak (S2 80 %)",
            TEAL,
        ),
        (
            "③ 검증 없는 플래시",
            "손상 이미지 3.15 %가 부팅 실패로",
            "flash_escape (S3 3.2 %)",
            RED,
        ),
        (
            "④ 고정 2.0 s 대기",
            "느린 부팅을 거짓 실패로",
            "boot_timeout (S4 0.32 %)",
            PURPLE,
        ),
    ]
    for i, (head, sub, tag, col) in enumerate(fault):
        x = 1.2 + i * 16.3
        box(x, 1.2, 15.5, 10.6, col, "white", lw=1.2)
        ax.text(x + 0.9, 9.5, head, fontsize=7.9, color=col, fontweight="bold")
        ax.text(x + 0.9, 6.0, sub, fontsize=7.3, color=INK)
        ax.text(x + 0.9, 3.0, tag, fontsize=7.3, color=GREY)
    save(fig, "01-architecture.png", tight=False)


# ── 02 리셋의 종류가 지우는 것 ──────────────────────────────────────────────
def chart_reset() -> None:
    rows = SW["reset"]
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.9), gridspec_kw=dict(width_ratios=[1.35, 1.0])
    )
    ax = axes[0]
    ys = np.arange(len(rows))[::-1]
    labels = [
        "리셋 없음 (—)",
        "DTR 소프트 리셋 (RAM ○ · 래치 ×)",
        "USB 포트 전원 (브리지만 · ×)",
        "릴레이 640 ms (방전 600±45)",
        "릴레이 800 ms",
        "릴레이 1500 ms (S0)",
    ]
    for i, e in enumerate(rows):
        v = e["first_run_pass_pct"]
        col = GREEN if v >= 99 else (ORANGE if v >= 50 else RED)
        ax.barh(ys[i], v, height=0.62, color=col, alpha=0.88)
        if v >= 95:
            ax.text(
                v - 1.5,
                ys[i],
                f"{v:.1f} %",
                ha="right",
                va="center",
                fontsize=8.6,
                color="white",
                fontweight="bold",
            )
        else:
            ax.text(
                v + 1.5,
                ys[i],
                f"{v:.1f} %",
                va="center",
                fontsize=8.6,
                color=INK if v > 0 else GREY,
                fontweight="bold" if v > 0 else "normal",
            )
        ax.text(
            101.0,
            ys[i],
            f"지연 {e['latency_s']:.2f} s",
            va="center",
            fontsize=7.9,
            color=GREY,
        )
    ax.axvline(99.8, color=RED, ls="--", lw=1.2)
    ax.set_ylim(-0.6, 5.85)
    ax.text(
        99.0, 5.42, "게이트 99.8 %", ha="right", va="bottom", fontsize=8.0, color=RED
    )
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=8.4)
    ax.set_xlim(0, 122)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel(
        "래치가 세워진 상태에서 리셋 → 첫 런 통과 (%)", fontsize=8.8, color=GREY
    )
    ax.set_title("무엇이 '차갑게' 다시 켜는가 — 첫 런 통과율", fontsize=10.6, color=INK)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)

    ax2 = axes[1]
    lat = [e["latency_s"] for e in rows]
    cols = [GREY, GREY, TEAL, ORANGE, GREEN, GREEN]
    ax2.barh(ys, lat, height=0.62, color=cols, alpha=0.85)
    for i, v in enumerate(lat):
        ax2.text(v + 0.05, ys[i], f"{v:.2f} s", va="center", fontsize=8.2, color=INK)
    ax2.set_yticks(ys)
    ax2.set_yticklabels([])
    ax2.set_xlim(0, 2.9)
    ax2.set_xlabel("리셋 → 검사 시작까지 (평균 s)", fontsize=8.8, color=GREY)
    ax2.set_title(
        "빠른 리셋은 싼 대신 아무것도 지우지 않는다", fontsize=10.6, color=INK
    )
    ax2.grid(axis="x", color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    ax2.text(
        0.99,
        0.99,
        "DTR: RAM만 지우고 래치는 남긴다\nUSB 포트: 브리지만 재열거 — DUT는 계속 돌아간다",
        transform=ax2.transAxes,
        fontsize=7.4,
        color=DARKRED,
        va="top",
        ha="right",
        linespacing=1.45,
    )
    save(fig, "02-reset.png")


# ── 03 전원 오프타임과 방전 ─────────────────────────────────────────────────
def chart_power() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.9), gridspec_kw=dict(width_ratios=[1.05, 1.1])
    )
    ax = axes[0]
    xs = np.linspace(420, 820, 400)
    mean, sd = R["discharge_mean_ms"], R["discharge_sd_ms"]
    z = (xs - mean) / sd
    pdf = np.exp(-0.5 * z * z) / (sd * np.sqrt(2 * np.pi))
    ax.plot(xs, pdf, color=BLUE, lw=1.6)
    ax.fill_between(xs, 0, pdf, where=(xs >= 640), color=RED, alpha=0.18)
    ax.axvline(mean, color=GREY, ls=":", lw=1.2)
    ax.text(430, pdf.max() * 0.97, "방전 평균 600 ± 45 ms", fontsize=8.0, color=GREY)
    ax.axvline(640, color=RED, ls="-", lw=1.3)
    ax.text(
        640 + 3,
        pdf.max() * 0.70,
        "S1 640 ms\n→ 18.7 %는\n못 꺼진다",
        fontsize=8.0,
        color=RED,
        fontweight="bold",
        va="top",
    )
    knee = 600 + 2.878 * sd
    ax.axvline(knee, color=PURPLE, ls="--", lw=1.3)
    ax.text(
        knee + 3,
        pdf.max() * 0.52,
        f"게이트 0.2 % 경계\n{knee:.0f} ms",
        fontsize=8.0,
        color=PURPLE,
    )
    ax.axvline(800, color=GREEN, ls="-", lw=1.3)
    ax.text(
        800 + 3,
        pdf.max() * 0.82,
        "S5 800 ms\n→ 0 %",
        fontsize=8.0,
        color=GREEN,
        fontweight="bold",
    )
    ax.annotate(
        "S0 1500 ms →\n화면 밖",
        xy=(820, pdf.max() * 0.3),
        xytext=(770, pdf.max() * 0.36),
        fontsize=7.8,
        color=GREY,
        arrowprops=dict(arrowstyle="-|>", color=GREY, lw=1.1),
    )
    ax.set_xlim(420, 825)
    ax.set_ylim(0, pdf.max() * 1.12)
    ax.set_yticks([])
    ax.set_xlabel(
        "레이가 브라운아웃 아래로 떨어지는 시간 (ms)", fontsize=8.8, color=GREY
    )
    ax.set_title(
        "레일 방전 600 ± 45 ms — 그보다 짧게 끄면 DUT는 안 꺼진다",
        fontsize=10.2,
        color=INK,
    )
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)

    ax2 = axes[1]
    offs = np.linspace(450, 850, 300)
    fail_curve = [H.cold_boot_fail_pct(float(x)) for x in offs]
    ax2.plot(
        offs,
        np.maximum(fail_curve, 1e-4),
        color=BLUE,
        lw=1.6,
        label="모델 (방전 정규분포)",
    )
    pts = [e for e in SW["off"] if e["off_ms"] <= 850]
    ax2.plot(
        [e["off_ms"] for e in pts],
        np.maximum([e["cold_boot_pct"] for e in pts], 1e-4),
        "o",
        color=INK,
        ms=4.5,
        label="실측 (600 잡 × 5런)",
    )
    ax2.axhline(L["cold_boot"], color=RED, ls="--", lw=1.2)
    ax2.text(452, L["cold_boot"] * 1.25, "게이트 0.2 %", fontsize=8.0, color=RED)
    for e in SW["off"]:
        if e["off_ms"] in (600, 640, 700, 750):
            ax2.annotate(
                f"{e['cold_boot_pct']:.1f} %",
                xy=(e["off_ms"], max(e["cold_boot_pct"], 1e-4)),
                xytext=(4, 6),
                textcoords="offset points",
                fontsize=7.8,
                color=INK,
            )
    ax2.set_yscale("log")
    ax2.set_ylim(0.01, 140)
    ax2.set_xlim(440, 860)
    ax2.set_xlabel("릴레이 오프타임 (ms)", fontsize=8.8, color=GREY)
    ax2.set_ylabel("콜드부트 실패 (%) — 로그 눈금", fontsize=8.8, color=GREY)
    ax2.set_title(
        "오프타임을 늘리면 실패가 무너진다 — 0.2 % 아래는 730 ms부터",
        fontsize=10.2,
        color=INK,
    )
    ax2.legend(frameon=False, fontsize=7.8, loc="lower left")
    ax2.grid(axis="y", color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    ax2.text(560, 0.015, "1000 · 1500 ms는 0 % (실측)", fontsize=7.6, color=GREY)
    save(fig, "03-power.png")


# ── 04 재현 판정의 분포 ────────────────────────────────────────────────────
def chart_verdict() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.9), gridspec_kw=dict(width_ratios=[1.45, 1.0])
    )
    ax = axes[0]
    ys = np.arange(len(ORDER))[::-1]
    for i, s in enumerate(ORDER):
        vd = B[s]["verdict_dist"]
        left = 0.0
        for v, col in (("GREEN", GREEN), ("FLAKY", ORANGE), ("RED", RED)):
            w = vd[v]
            if w > 0:
                ax.barh(ys[i], w, left=left, height=0.6, color=col, alpha=0.88)
                if w >= 8:
                    ax.text(
                        left + w / 2,
                        ys[i],
                        f"{w:.1f} %",
                        ha="center",
                        va="center",
                        fontsize=8.4,
                        color="white",
                        fontweight="bold",
                    )
                left += w
        ax.text(
            101.5,
            ys[i],
            f"비-GREEN {B[s]['false_verdict_pct']:.1f} %",
            va="center",
            fontsize=8.0,
            color=RED if B[s]["false_verdict_pct"] > L["false_verdict"] else GREY,
        )
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{s}  {B[s]['label']}" for s in ORDER], fontsize=8.8)
    ax.set_xlim(0, 128)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("정상 빌드 600 잡의 재현 게이트 판정 (%)", fontsize=8.8, color=GREY)
    ax.set_title("건강한 펌웨어인데 벤치가 이렇게 판정한다", fontsize=10.6, color=INK)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    from matplotlib.patches import Patch

    ax.legend(
        handles=[
            Patch(color=GREEN, label="GREEN 5/5 통과"),
            Patch(color=ORANGE, label="FLAKY 섞임"),
            Patch(color=RED, label="RED 0/5 (결정적 회귀)"),
        ],
        frameon=False,
        fontsize=7.8,
        loc="lower center",
        ncol=3,
        bbox_to_anchor=(0.45, -0.235),
    )

    ax2 = axes[1]
    ax2.axis("off")
    ax2.text(
        0.0,
        1.0,
        "재현 게이트 (N = 5회 반복)",
        fontsize=10.4,
        color=INK,
        fontweight="bold",
    )
    rows = [
        ("GREEN", "5번 모두 통과", GREEN, "정상"),
        ("FLAKY", "통과와 실패가 섞임", ORANGE, "격리·원인 분류"),
        ("RED", "5번 모두 실패", RED, "결정적 회귀 주장"),
    ]
    y = 0.89
    for name, cond, col, mean in rows:
        ax2.add_patch(
            Rectangle(
                (0.0, y - 0.035),
                0.105,
                0.062,
                facecolor=col,
                edgecolor="none",
                alpha=0.9,
            )
        )
        ax2.text(
            0.052,
            y - 0.004,
            name,
            ha="center",
            va="center",
            fontsize=8.0,
            color="white",
            fontweight="bold",
        )
        ax2.text(0.125, y - 0.004, f"{cond}", fontsize=8.2, color=INK, va="center")
        ax2.text(0.62, y - 0.004, mean, fontsize=7.9, color=GREY, va="center")
        y -= 0.115
    ax2.text(
        0.0,
        0.52,
        "정상 빌드인데 게이트가 읽는 것",
        fontsize=9.4,
        color=INK,
        fontweight="bold",
    )
    notes = [
        ("S1", "64.6 % 잡이 FLAKY — 전원이 덜 꺼져 배너가 없다", RED),
        ("S2", "100 % 잡이 FLAKY — 첫 런 후 래치가 남는다", RED),
        ("S3", "3.2 % 잡이 RED — 손상 이미지를 '결정적 회귀'로", RED),
        ("S4", "1.6 % 잡이 FLAKY — 고정 2초가 느린 부팅을 자른다", RED),
    ]
    y = 0.46
    for s, t, col in notes:
        ax2.text(0.0, y, s, fontsize=8.8, color=col, fontweight="bold")
        ax2.text(0.10, y, t, fontsize=7.9, color=INK)
        y -= 0.088
    ax2.text(
        0.0,
        0.0,
        "판정은 PASS/FAIL만 보면 안 된다 — 실패 cause가\n"
        "no_boot · state_leak · flash_escape · boot_timeout 이면\n그것은 전부 벤치 원인이다.",
        fontsize=7.3,
        color=DARKRED,
        va="bottom",
        linespacing=1.5,
    )

    save(fig, "04-verdict.png")


# ── 05 스윕 4종 ────────────────────────────────────────────────────────────
def chart_sweep() -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11.8, 7.8))

    # (a) flash sweep
    ax = axes[0][0]
    fl = SW["flash"]
    xs = np.arange(len(fl))
    esc = [e["escape_pct"] for e in fl]
    caught = [e["caught_pct"] for e in fl]
    ax.bar(
        xs - 0.19,
        esc,
        width=0.36,
        color=RED,
        alpha=0.85,
        label="유출 (부팅 실패로 흘러듦)",
    )
    ax.bar(
        xs + 0.19,
        caught,
        width=0.36,
        color=ORANGE,
        alpha=0.85,
        label="검증이 잡음 (재기록 실패)",
    )
    for i, e in enumerate(fl):
        ax.text(
            xs[i] - 0.19,
            esc[i] + 0.08,
            f"{esc[i]:.2f} %",
            ha="center",
            fontsize=7.6,
            color=RED,
        )
        if caught[i] > 0:
            ax.text(
                xs[i] + 0.19,
                caught[i] + 0.08,
                f"{caught[i]:.2f} %",
                ha="center",
                fontsize=7.6,
                color=ORANGE,
            )
        ax.text(
            xs[i], -0.62, f"{e['time_s']:.2f} s", ha="center", fontsize=7.8, color=GREY
        )
    ax.set_xticks(xs)
    ax.set_xticklabels([e["label"] for e in fl], fontsize=8.2)
    ax.set_ylim(-0.8, 4.1)
    ax.set_ylabel("잡 (%) · 아래 숫자는 플래시 시간", fontsize=8.4, color=GREY)
    ax.set_title("플래시: 5.7초 더 내고 3.15 % 유출을 0으로", fontsize=9.8, color=INK)
    ax.legend(frameon=False, fontsize=7.4, loc="upper right")
    style(ax, "y")

    # (b) boot wait sweep
    ax = axes[0][1]
    bt = SW["boot"]
    w = [e["wait_s"] for e in bt]
    fixed_fail = [max(e["fixed_fail_pct"], 1e-3) for e in bt]
    ax.plot(
        w,
        fixed_fail,
        "o-",
        color=RED,
        lw=1.6,
        ms=4.5,
        label="거짓 실패 % (상한까지 못 기다림)",
    )
    ax.set_yscale("log")
    ax.set_ylim(0.05, 200)
    ax.set_xlim(0.6, 5.3)
    ax.set_xlabel(
        "대기 상한 (s) — 고정 대기 = sleep, 핸드셰이크 = timeout",
        fontsize=8.2,
        color=GREY,
    )
    ax.set_ylabel("거짓 실패 (%) 로그 눈금", fontsize=8.4, color=GREY)
    ax.set_title("고정 2초는 49.6초를 쓰고도 0.4 % 틀린다", fontsize=9.8, color=INK)
    for e in bt:
        if e["wait_s"] in (1.2, 2.0):
            ax.annotate(
                f"{e['fixed_fail_pct']:.2f} %",
                xy=(e["wait_s"], max(e["fixed_fail_pct"], 1e-3)),
                xytext=(4, 6),
                textcoords="offset points",
                fontsize=7.6,
                color=RED,
            )
    ax2 = ax.twinx()
    ax2.plot(
        w,
        [e["fixed_cycle_s"] for e in bt],
        "s--",
        color=ORANGE,
        lw=1.4,
        ms=4.0,
        label="고정 대기 잡 시간 (s)",
    )
    ax2.plot(
        w,
        [e["handshake_cycle_s"] for e in bt],
        "o-",
        color=GREEN,
        lw=1.5,
        ms=4.0,
        label="핸드셰이크 잡 시간 (s)",
    )
    ax2.set_ylim(25, 72)
    ax2.set_ylabel("잡당 사이클 시간 (s)", fontsize=8.4, color=GREY, labelpad=2)
    ax2.tick_params(labelsize=7.6)
    for s in ("top",):
        ax2.spines[s].set_visible(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, frameon=False, fontsize=6.9, loc="upper left")
    ax.tick_params(labelsize=7.6)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)

    # (c) repeat sweep
    ax = axes[1][0]
    rp = SW["repeat"]
    ns = rp["ns"]
    cols = {0.05: GREY, 0.10: BLUE, 0.20: ORANGE}
    for ser in rp["series"]:
        p = ser["p"]
        ys = [r["detect_pct"] for r in ser["rows"]]
        ax.plot(
            ns,
            ys,
            "o-",
            color=cols.get(p, BLUE),
            lw=1.6,
            ms=4.2,
            label=f"간헐 버그 p = {p * 100:.0f} %",
        )
        ax.text(
            ns[-1] + 0.6,
            ys[-1],
            f"{ys[-1]:.0f} %",
            fontsize=7.6,
            color=cols.get(p, BLUE),
            va="center",
        )
    ax.axvline(5, color=RED, ls="--", lw=1.1)
    ax.text(5.25, 8, "N = 5 (이번 게이트)", fontsize=7.6, color=RED)
    for ser in rp["series"]:
        if abs(ser["p"] - 0.10) < 1e-9:
            n5 = [r for r in ser["rows"] if r["n"] == 5][0]
            ax.annotate(
                f"{n5['detect_pct']:.1f} %",
                xy=(5, n5["detect_pct"]),
                xytext=(-8, 10),
                textcoords="offset points",
                fontsize=7.8,
                color=BLUE,
                fontweight="bold",
            )
    ax.set_xscale("log")
    ax.set_xticks(ns)
    ax.set_xticklabels([str(n) for n in ns], fontsize=7.8)
    ax.set_ylim(0, 105)
    ax.set_xlim(0.9, 26)
    ax.set_xlabel("반복 횟수 N (로그 눈금)", fontsize=8.4, color=GREY)
    ax.set_ylabel("한 번이라도 실패를 볼 확률 (%)", fontsize=8.4, color=GREY)
    ax.set_title(
        "5회 반복이 잡는 것 — 10 % 버그는 41 %, 20 %도 67 %", fontsize=9.8, color=INK
    )
    ax.legend(frameon=False, fontsize=7.2, loc="lower right")
    style(ax, "y")

    # (d) cycle time by scenario
    ax = axes[1][1]
    ys = np.arange(len(ORDER))[::-1]
    cyc = [B[s]["cycle_s"] for s in ORDER]
    cols = [GREEN if v <= L["cycle_s"] else RED for v in cyc]
    ax.barh(ys, cyc, height=0.6, color=cols, alpha=0.86)
    for i, v in enumerate(cyc):
        ax.text(v + 0.5, ys[i], f"{v:.1f} s", va="center", fontsize=8.0, color=INK)
    ax.axvline(L["cycle_s"], color=RED, ls="--", lw=1.2)
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{s}  {B[s]['label']}" for s in ORDER], fontsize=7.8)
    ax.set_xlim(0, 58)
    ax.set_xlabel(
        "잡당 평균 사이클 시간 (s) · 점선 = 예산 45 s", fontsize=8.4, color=GREY
    )
    ax.set_title(
        "사이클 시간 — S0 44.0 s로 예산에 간신히, S4 49.4 s", fontsize=9.8, color=INK
    )
    style(ax, "x")

    fig.subplots_adjust(
        hspace=0.42, wspace=0.30, left=0.07, right=0.94, top=0.955, bottom=0.075
    )
    save(fig, "05-sweep.png", tight=False)


# ── 06 게이트 ──────────────────────────────────────────────────────────────
def _cell(v: float, key: str) -> str:
    if key == "cycle_s":
        return f"{v:.1f}"
    if v == 0:
        return "0"
    if key == "state_leak":
        return f"{v:.0f}"
    if key in ("cold_boot",):
        return f"{v:.1f}"
    if key == "boot_timeout":
        return f"{v:.2f}" if v < 1 else f"{v:.1f}"
    if v >= 10:
        return f"{v:.1f}"
    return f"{v:.1f}" if v < 10 else f"{v:.0f}"


def chart_gate() -> None:
    fig = plt.figure(figsize=(11.8, 5.9))
    ax = fig.add_axes([0.155, 0.30, 0.56, 0.56])
    checks0 = B["S0"]["gate"]["checks"]
    keys = [c["key"] for c in checks0]
    headers = [
        "콜드부트\n≤0.2 %",
        "래치\n≤0.2 %",
        "플래시유출\n≤0.2 %",
        "타임아웃\n≤0.2 %",
        "비-GREEN\n≤1 %",
        "사이클\n≤45 s",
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
            fontsize=8.7,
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
        ("S1", "4/6", "콜드부트 · 비-GREEN", "오프 640 < 방전 600±45 → 18.7 %"),
        ("S2", "4/6", "래치 · 비-GREEN", "USB 리셋은 래치를 못 지움 → 80 %"),
        ("S3", "4/6", "유출 · 비-GREEN", "검증 생략 → 3.15 %가 RED로"),
        ("S4", "3/6", "타임아웃 · 비-GREEN · 사이클", "고정 2초: 0.32 % + 49.4 s"),
    ]
    for i, (s, score, red, why) in enumerate(rows):
        y = 0.86 - i * 0.17
        ax3.text(0, y, s, fontsize=9.8, color=RED, fontweight="bold")
        ax3.text(0.13, y, score, fontsize=8.6, color=GREY)
        ax3.text(0.30, y, red, fontsize=8.2, color=INK, fontweight="bold")
        ax3.text(0.30, y - 0.065, why, fontsize=7.8, color=GREY)
    ax3.text(
        0, 0.085, "S0 · S5(참조) 6/6", fontsize=8.6, color=GREEN, fontweight="bold"
    )

    ax2 = fig.add_axes([0.155, 0.04, 0.83, 0.17])
    ax2.axis("off")
    ax2.text(
        0,
        0.80,
        "각 빨간 칸은 서로 다른 노브를 가리킨다",
        fontsize=9.6,
        color=INK,
        fontweight="bold",
    )
    ax2.text(
        0,
        0.26,
        "S1은 오프타임(→ 730 ms부터 통과), S2는 리셋 종류(→ 릴레이), S3은 검증(→ 되읽어 비교 + 재시도), "
        "S4는 대기 방식(→ 배너 핸드셰이크).\n"
        "네 시나리오 모두 '비-GREEN'이 빨간 이유는 벤치가 건강한 빌드를 GREEN으로 두지 못하기 때문이고, "
        "그 공통 원인을 가리키는 칸은 위의 네 개다.",
        fontsize=8.2,
        color=INK,
        linespacing=1.55,
    )
    save(fig, "06-gate.png")


def main() -> None:
    chart_architecture()
    chart_reset()
    chart_power()
    chart_verdict()
    chart_sweep()
    chart_gate()


if __name__ == "__main__":
    main()
