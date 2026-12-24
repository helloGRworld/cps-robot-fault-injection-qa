"""무선 FW QA #11편 캡처 — 실측 리포트(rf.json)와 실제 트레이스만으로 그린다.

    python3 experiments/wireless/day11/rf_congestion.py --json reports/wireless-day11/rf.json
    python3 experiments/wireless/day11/gen_charts.py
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
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle

try:
    from experiments.wireless.day11 import rf_congestion as S
except ImportError:  # run as a script
    import rf_congestion as S  # type: ignore


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parent


ROOT = _root()
REP = Path(os.environ.get("WIRELESS_DAY11_REP", ROOT / "reports" / "wireless-day11"))
IMGS = Path(os.environ.get("WIRELESS_DAY11_IMGS", Path(__file__).resolve().parent))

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

R = json.loads((REP / "rf.json").read_text())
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


# ── 01 무엇을 남기고, 무엇이 안 보이는가 ─────────────────────────────────────
def chart_harness() -> None:
    fig = plt.figure(figsize=(11.8, 5.9))
    ax = fig.add_axes([0.015, 0.04, 0.97, 0.90])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 64)
    ax.axis("off")
    ax.text(
        1,
        61.5,
        "한 채널을 나눠 쓰는 네 가지 이웃, 그리고 계측이 답하는 질문",
        fontsize=13.2,
        color=INK,
        fontweight="bold",
    )

    rows = [
        (
            "동일 채널 AP",
            "ch 6 · -58 dBm · 42 %",
            "캐리어센스가 걸린다",
            "대기 시간 ↑",
            ORANGE,
        ),
        (
            "인접 채널 AP",
            "ch 4 · -52 dBm · 46 %",
            "센스가 안 걸려 부딪힌다",
            "재전송 ↑",
            RED,
        ),
        (
            "비WiFi 누설",
            "2.45 GHz · 90 ms/400 ms",
            "MPDU가 없다",
            "비귀속 점유 ↑",
            PURPLE,
        ),
        ("숨은 노드", "피어 -88 dBm", "단말이 못 듣는다", "하향 PER ↑", TEAL),
    ]
    for i, (name, spec, why, cost, col) in enumerate(rows):
        y = 51.6 - i * 8.2
        ax.add_patch(
            FancyBboxPatch(
                (1, y - 3.1),
                41,
                5.9,
                boxstyle="round,pad=0.35,rounding_size=1.0",
                linewidth=1.5,
                edgecolor=col,
                facecolor="white",
            )
        )
        ax.text(2.6, y + 1.0, name, fontsize=10.2, color=INK, fontweight="bold")
        ax.text(2.6, y - 1.5, spec, fontsize=8.8, color=GREY)
        ax.text(17.4, y + 1.0, why, fontsize=8.8, color=INK)
        ax.text(17.4, y - 1.5, cost, fontsize=8.8, color=col, fontweight="bold")

    ax.text(44.6, 53.6, "단말이 남길 수 있는 것", fontsize=9.4, color=GREY)
    meters = [
        ("귀속 점유율", "CS가 잡은 MPDU 점유 시간"),
        ("비귀속 점유율", "잡히는데 MPDU가 없는 시간"),
        ("상향 재전송", "우리 프레임이 잃은 비율"),
        ("하향 PER", "AP 프레임이 우리에게 잃은 비율"),
        ("지터 p99", "프레임 30,000개의 99 %"),
    ]
    for i, (k, v) in enumerate(meters):
        y = 48.6 - i * 6.2
        ax.plot([44.0, 44.7], [y + 0.4, y + 0.4], color=BLUE, lw=2.4)
        ax.text(45.4, y + 0.5, k, fontsize=9.6, color=BLUE, fontweight="bold")
        ax.text(45.4, y - 1.3, v, fontsize=8.4, color=INK)

    ax.add_patch(
        FancyBboxPatch(
            (70, 27.4),
            29,
            22.4,
            boxstyle="round,pad=0.4,rounding_size=1.2",
            linewidth=1.5,
            edgecolor=INK,
            facecolor="#fbfcfd",
        )
    )
    ax.text(
        71.6, 48.0, "판정 — 원인을 이름으로", fontsize=9.8, color=INK, fontweight="bold"
    )
    for i, t in enumerate(
        ["동일 채널", "인접 채널", "비WiFi 누설", "숨은 노드(AP 시점)", "판단 불가"]
    ):
        ax.text(71.6, 44.6 - i * 3.1, f"· {t}", fontsize=8.8, color=INK)
    ax.text(
        71.6, 28.6, "측정 못 한 원인은 초록이 아니라 빨강", fontsize=8.2, color=DARKRED
    )

    ax.plot([1, 99], [21.6, 21.6], color=GRID, lw=1.2)
    sw = R["sweeps"]["telemetry"]
    ax.text(
        1,
        18.8,
        "같은 300초 · 같은 간섭(S3 비WiFi) · 남기는 단위만 바꿨을 때",
        fontsize=9.8,
        color=INK,
        fontweight="bold",
    )
    heads = [(1.0, "남기는 단위"), (30.0, "p99"), (44.0, "판정"), (52.0, "왜")]
    for x, t in heads:
        ax.text(x, 15.6, t, fontsize=8.3, color=GREY)
    notes = [
        "프레임 30,000개 그대로",
        "초당 최대값만 남긴 로그",
        "초당 평균값만 남긴 로그",
        "10초 평균값만 남긴 로그",
    ]
    for i, (e, note) in enumerate(zip(sw, notes)):
        y = 12.4 - i * 3.0
        ok = e["p99"] <= L["jitter_p99_ms"]
        ax.text(1.0, y, e["label"], fontsize=9.0, color=INK)
        ax.text(
            30.0,
            y,
            f"{e['p99']:.1f} ms",
            fontsize=9.0,
            color=GREEN if ok else RED,
            fontweight="bold",
        )
        ax.text(
            44.0, y, "초록" if ok else "빨강", fontsize=9.0, color=GREEN if ok else RED
        )
        ax.text(52.0, y, note, fontsize=8.4, color=GREY)
    ax.text(
        1,
        0.6,
        "10초 평균으로 남기면 13.6 ms — 초록. 같은 간섭인데 로그 해상도가 판정을 바꾼다.",
        fontsize=8.8,
        color=DARKRED,
    )
    save(fig, "01-harness.png", tight=False)


# ── 02 스펙트럼 중첩과 스캔 ──────────────────────────────────────────────────
def chart_overlap() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.2), gridspec_kw=dict(width_ratios=[1.12, 1.0])
    )
    fig.subplots_adjust(left=0.075, right=0.98, top=0.88, bottom=0.21, wspace=0.26)
    ax = axes[0]
    d = np.linspace(0, 20, 201)
    w = [S.overlap_weight(x) for x in d]
    ax.plot(d, w, color=BLUE, lw=2.0)
    ax.fill_between(d, w, color=BLUE, alpha=0.10)
    marks = [
        (0, "ch 6\n(동일)", 1.000, RED),
        (5, "ch 5\n(5 MHz)", 0.729, ORANGE),
        (10, "ch 4\n(10 MHz)", 0.250, PURPLE),
        (15, "ch 3\n(15 MHz)", 0.021, GREY),
        (20, "ch 2\n(20 MHz)", 0.0, GREY),
    ]
    for x, lab, v, col in marks:
        ax.plot(
            [x], [v], marker="o", ms=7, color=col, zorder=4, markeredgecolor="white"
        )
        ax.annotate(
            f"{v:.3f}", xy=(x, v), xytext=(x + 0.45, v + 0.075), fontsize=8.8, color=col
        )
    ax.set_xticks([0, 5, 10, 15, 20])
    ax.set_xticklabels(
        [
            "0 MHz\nch 6 (동일)",
            "5 MHz\nch 5",
            "10 MHz\nch 4",
            "15 MHz\nch 3",
            "20 MHz\nch 2",
        ],
        fontsize=7.8,
        linespacing=1.3,
    )
    ax.set_xlim(-0.4, 20.5)
    ax.set_ylim(0, 1.12)
    ax.set_xlabel("채널 중심 간격", fontsize=9.5, color=GREY, labelpad=6)
    ax.set_ylabel("20 MHz 채널 스펙트럼 중첩 비율", fontsize=9.5, color=GREY)
    style(ax)
    ax.set_title(
        "레일리코사인 스펙트럼 마스크 · 10 MHz 떨어지면 25 %가 겹친다",
        fontsize=10,
        color=INK,
    )

    ax = axes[1]
    ax.axvspan(5.5, 6.5, color=BLUE, alpha=0.10, lw=0)
    ax.axvline(6, color=BLUE, lw=1.2, ls="--")
    ax.text(6.05, -47.6, "우리 채널 ch 6", fontsize=8.4, color=BLUE)
    ax.plot(
        [6],
        [S.OWN_RSSI],
        marker="D",
        ms=9,
        color=BLUE,
        markeredgecolor="white",
        zorder=6,
    )
    ax.text(5.85, S.OWN_RSSI + 1.4, "우리 AP -58", ha="right", fontsize=8.4, color=BLUE)
    marks = [
        ("S1", "AP-B", 6, -58.0, 0.42, ORANGE),
        ("S2", "AP-C", 4, -52.0, 0.46, RED),
        ("S5", "AP-D", 6, -74.0, 0.22, GREY),
    ]
    for s, name, ch, rssi, duty, col in marks:
        ax.plot(
            [ch], [rssi], marker="o", ms=8, color=col, markeredgecolor="white", zorder=6
        )
        dy = 1.6 if s != "S1" else -3.0
        ax.annotate(
            f"{s} {name}\n{rssi:.0f} dBm · {duty * 100:.0f} %",
            xy=(ch, rssi),
            xytext=(ch + 0.35, rssi + dy),
            fontsize=7.8,
            color=col,
            linespacing=1.3,
        )
    ax.plot([6], [-88.0], marker="x", ms=8, color=TEAL, zorder=6)
    ax.annotate(
        "S4 피어 -88 (스캔 공란)",
        xy=(6, -88),
        xytext=(6.35, -89.4),
        fontsize=7.8,
        color=TEAL,
    )
    ax.annotate(
        "",
        xy=(4, -60),
        xytext=(6, -60),
        arrowprops=dict(arrowstyle="<->", color=INK, lw=1.0),
    )
    ax.text(5.0, -59.0, "10 MHz", ha="center", fontsize=8.2, color=INK)
    ax.text(
        4.0,
        -63.5,
        "w 0.250\n× 3.98 = 1.00",
        ha="center",
        fontsize=7.8,
        color=RED,
        linespacing=1.3,
    )
    ax.set_xlim(1.5, 10.5)
    ax.set_ylim(-92, -44)
    ax.set_xticks(range(2, 11))
    ax.set_xlabel("2.4 GHz 채널 (스캔 결과)", fontsize=9.2, color=GREY)
    ax.set_ylabel("RSSI (dBm)", fontsize=9.5, color=GREY)
    style(ax)
    ax.set_title("스캔을 스펙트럼 위에 그리면 중첩이 보인다", fontsize=10, color=INK)
    save(fig, "02-overlap.png", tight=False)


# ── 03 네 이웃의 흔적 ───────────────────────────────────────────────────────
def chart_scenarios() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.4), gridspec_kw=dict(width_ratios=[1.15, 1.0])
    )
    fig.subplots_adjust(left=0.07, right=0.98, top=0.90, bottom=0.20, wspace=0.24)
    ax = axes[0]
    picks = [
        ("S1", ORANGE, "S1 동일 채널"),
        ("S3", PURPLE, "S3 비WiFi 누설"),
        ("S0", GREY, "S0 간섭 없음"),
    ]
    for s, col, lab in picks:
        t = S.timeline(s, 11)
        lat = np.sort(t["latency"])
        cdf = np.arange(1, len(lat) + 1) / len(lat) * 100.0
        ax.plot(lat, cdf, color=col, lw=1.8, label=lab)
        p99 = np.percentile(lat, 99)
        ax.plot(
            [p99], [99], marker="o", ms=6, color=col, markeredgecolor="white", zorder=5
        )
        ax.annotate(
            f"p99 {p99:.1f}",
            xy=(p99, 99),
            xytext=(p99 + 2.5, 90 - 8 * (s == "S3")),
            fontsize=8.4,
            color=col,
        )
    ax.axhline(99, color=INK, lw=0.9, ls=":")
    ax.axvline(L["jitter_p99_ms"], color=RED, lw=1.0, ls="--")
    ax.text(
        L["jitter_p99_ms"] + 1.5,
        12,
        "게이트 25 ms",
        fontsize=8.2,
        color=RED,
        rotation=90,
        va="bottom",
    )
    ax.set_xlabel(
        "프레임 지연 (ms, 로그) · 300초 30,000프레임", fontsize=9.5, color=GREY
    )
    ax.set_ylabel("누적 비율 (%)", fontsize=9.5, color=GREY)
    ax.set_xscale("log")
    ax.set_xticks([1, 2, 5, 10, 20, 50, 100])
    ax.set_xticklabels(["1", "2", "5", "10", "20", "50", "100"])
    ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.tick_params(axis="x", which="minor", length=0)
    ax.set_xlim(0.5, 150)
    ax.set_ylim(0, 104)
    ax.legend(frameon=False, fontsize=8.6, loc="lower right")
    style(ax)
    ax.set_title(
        "같은 '느려짐' — S1은 밀려서, S3는 통째로 막혀서", fontsize=10, color=INK
    )

    ax = axes[1]
    xs = np.arange(len(ORDER))
    attr = [B[s]["attr_occ_pct"] for s in ORDER]
    un = [B[s]["unattr_occ_pct"] for s in ORDER]
    ax.bar(xs, attr, color=BLUE, width=0.55, label="귀속 점유(MPDU)")
    ax.bar(xs, un, bottom=attr, color=PURPLE, width=0.55, label="비귀속 점유(에너지)")
    for x, a, u in zip(xs, attr, un):
        ax.text(x, a + u + 1.4, f"{a + u:.1f}", ha="center", fontsize=9, color=INK)
    ax.axhline(L["attr_occ_pct"], color=INK, lw=1.0, ls="--")
    ax.text(
        len(ORDER) - 0.4,
        L["attr_occ_pct"] + 1.6,
        "귀속 40 %",
        ha="right",
        fontsize=8.4,
        color=INK,
    )
    ax.axhline(L["unattr_occ_pct"], color=PURPLE, lw=1.0, ls=":")
    ax.text(
        len(ORDER) - 0.45,
        L["unattr_occ_pct"] + 1.6,
        "비귀속 5 %",
        ha="right",
        fontsize=8.4,
        color=PURPLE,
    )
    ax.set_xticks(xs)
    ax.set_xticklabels(ORDER, fontsize=9.5)
    ax.set_ylim(0, 62)
    ax.set_ylabel("채널 점유율 (%)", fontsize=9.5, color=GREY)
    ax.legend(frameon=False, fontsize=8.4, loc="upper right")
    style(ax)
    ax.set_title("점유율을 둘로 쪼개면 비WiFi가 드러난다 (S3)", fontsize=10, color=INK)
    save(fig, "03-scenarios.png", tight=False)


# ── 04 세 가지 판정 방식 ────────────────────────────────────────────────────
def chart_classify() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.1), gridspec_kw=dict(width_ratios=[1.0, 1.25])
    )
    ax = axes[0]
    js = R["judges"]
    labels = ["재전송률만", "점유율만", "복합(단말)", "복합+AP 시점"]
    xs = np.arange(len(js))
    det = [j["detected"] for j in js]
    caus = [j["causes"] for j in js]
    ax.bar(xs - 0.19, det, width=0.36, color=ORANGE, label="간섭 검출 (4건 중)")
    ax.bar(xs + 0.19, caus, width=0.36, color=GREEN, label="원인 적중 (4건 중)")
    for x, a, b in zip(xs, det, caus):
        ax.text(x - 0.19, a + 0.12, str(a), ha="center", fontsize=9.5, color=INK)
        ax.text(x + 0.19, b + 0.12, str(b), ha="center", fontsize=9.5, color=INK)
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.set_ylim(0, 5.2)
    ax.set_yticks([0, 1, 2, 3, 4])
    ax.set_ylabel("맞힌 수", fontsize=9.5, color=GREY)
    ax.legend(frameon=False, fontsize=8.4, loc="upper left")
    style(ax)
    ax.set_title("같은 5개 시나리오, 같은 데이터", fontsize=10, color=INK)

    ax = axes[1]
    feats = [
        ("attr_occ_pct", "귀속\n점유 %", L["attr_occ_pct"]),
        ("unattr_occ_pct", "비귀속\n점유 %", L["unattr_occ_pct"]),
        ("ul_retry_pct", "상향\n재전송 %", L["ul_retry_pct"]),
        ("dl_per_pct", "하향\nPER %", L["dl_per_pct"]),
        ("jitter_p99_ms", "지터\np99 ms", L["jitter_p99_ms"]),
    ]
    grid = np.zeros((len(ORDER), len(feats)))
    for i, s in enumerate(ORDER):
        for j, (k, _, lim) in enumerate(feats):
            grid[i, j] = min(B[s][k] / lim, 2.2)
    im = ax.imshow(grid, cmap="RdYlGn_r", vmin=0, vmax=2.2, aspect="auto")
    for i in range(len(ORDER)):
        for j, (k, _, lim) in enumerate(feats):
            v = B[s][k] if False else B[ORDER[i]][k]
            ax.text(
                j,
                i,
                f"{v:.1f}" if v < 100 else f"{v:.0f}",
                ha="center",
                va="center",
                fontsize=8.2,
                color="white" if grid[i, j] > 1.2 else INK,
            )
    ax.set_xticks(range(len(feats)))
    ax.set_xticklabels([f[1] for f in feats], fontsize=8.4, linespacing=1.3)
    ax.set_yticks(range(len(ORDER)))
    ax.set_yticklabels([f"{s} {B[s]['label']}" for s in ORDER], fontsize=8.2)
    ax.set_xticks(np.arange(-0.5, len(feats), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(ORDER), 1), minor=True)
    ax.grid(which="minor", color="white", lw=1.4)
    ax.tick_params(which="minor", length=0)
    ax.set_title(
        "한계 대비 배율 — 1.0 넘는 칸만 빨강 (숫자는 실측값)", fontsize=10, color=INK
    )
    for sp in ax.spines.values():
        sp.set_visible(False)
    save(fig, "04-classify.png")


# ── 05 계측 해상도와 스캔 체류 ──────────────────────────────────────────────
def chart_sweep() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.2))
    fig.subplots_adjust(left=0.07, right=0.975, top=0.90, bottom=0.18, wspace=0.26)
    ax = axes[0]
    sw = R["sweeps"]["telemetry"]
    labels = [e["label"] for e in sw]
    p99 = [e["p99"] for e in sw]
    p50 = [e["p50"] for e in sw]
    xs = np.arange(len(sw))
    ax.bar(xs - 0.19, p99, width=0.36, color=BLUE, label="p99")
    ax.bar(xs + 0.19, p50, width=0.36, color=GREY, label="p50")
    for x, a in zip(xs, p99):
        ax.text(x - 0.19, a + 2.5, f"{a:.1f}", ha="center", fontsize=9, color=BLUE)
    for x, a in zip(xs, p50):
        ax.text(x + 0.19, a + 2.5, f"{a:.1f}", ha="center", fontsize=9, color=GREY)
    ax.axhline(L["jitter_p99_ms"], color=RED, lw=1.2, ls="--")
    ax.text(
        3.4, L["jitter_p99_ms"] + 3, "게이트 25 ms", ha="right", fontsize=8.4, color=RED
    )
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=8.6)
    ax.set_ylim(0, 120)
    ax.set_ylabel("S3 지연 통계 (ms)", fontsize=9.5, color=GREY)
    ax.legend(frameon=False, fontsize=8.4, loc="upper right")
    style(ax)
    ax.set_title("평균으로 남기면 초록, 프레임으로 남기면 빨강", fontsize=10, color=INK)

    ax = axes[1]
    dw = R["sweeps"]["dwell"]
    xs = [e["dwell_ms"] for e in dw]
    ax.plot(
        xs,
        [e["single_pct"] for e in dw],
        marker="o",
        color=BLUE,
        lw=1.8,
        label="스캔 1회",
    )
    ax.plot(
        xs,
        [e["three_pct"] for e in dw],
        marker="s",
        color=ORANGE,
        lw=1.8,
        label="3회 반복",
    )
    for e in dw:
        ax.annotate(
            f"{e['single_pct']:.0f}",
            xy=(e["dwell_ms"], e["single_pct"]),
            xytext=(-9, 5),
            textcoords="offset points",
            fontsize=8.2,
            color=BLUE,
        )
    ax.set_xscale("log")
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{v}" for v in xs])
    ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.tick_params(axis="x", which="minor", length=0)
    ax.set_xlim(20, 1000)
    ax.set_ylim(0, 108)
    ax.set_xlabel(
        "채널당 체류 시간 (ms) · 90 ms 버스트 / 400 ms 주기", fontsize=9.2, color=GREY
    )
    ax.set_ylabel("간섭을 볼 확률 (%)", fontsize=9.5, color=GREY)
    ax.legend(frameon=False, fontsize=8.6, loc="lower right")
    style(ax)
    ax.set_title("체류 100 ms로는 절반도 못 본다", fontsize=10, color=INK)
    save(fig, "05-sweep.png", tight=False)


# ── 06 게이트 ───────────────────────────────────────────────────────────────
def chart_gate() -> None:
    fig = plt.figure(figsize=(11.8, 5.7))
    ax = fig.add_axes([0.23, 0.30, 0.50, 0.56])
    keys = [c["label"] for c in R["gate"]["S0"]["checks"]]
    rows = ORDER + ["S4*"]
    for i, s in enumerate(rows):
        g = R["gate_ap"] if s == "S4*" else R["gate"][s]
        for j, c in enumerate(g["checks"]):
            ok = c["ok"]
            ax.add_patch(
                Rectangle(
                    (j, len(rows) - 1 - i),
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
                len(rows) - 1 - i + 0.5,
                "OK" if ok else "RED",
                ha="center",
                va="center",
                fontsize=8.0,
                color="white",
                fontweight="bold",
            )
        ax.text(
            -0.12,
            len(rows) - 1 - i + 0.5,
            f"{s}  {g['passed']}/6",
            ha="right",
            va="center",
            fontsize=9.6,
            color=INK,
            fontweight="bold",
        )
    ax.set_xlim(0, len(keys))
    ax.set_ylim(0, len(rows))
    ax.set_xticks([j + 0.5 for j in range(len(keys))])
    ax.set_xticklabels([k.replace("·", "\n") for k in keys], fontsize=7.8)
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title(
        "릴리스 기준 6개 · 네 간섭 시나리오가 모두 4/6", fontsize=11, color=INK, pad=10
    )

    ax3 = fig.add_axes([0.755, 0.28, 0.235, 0.58])
    ax3.axis("off")
    ax3.text(0, 0.97, "같은 4/6, 다른 빨강", fontsize=10, color=INK, fontweight="bold")
    pairs = [
        ("S1", "attr_occ + jitter", "밀려서 느려진다"),
        ("S2", "aci + retry", "부딪혀서 잃는다"),
        ("S3", "unattr_occ + jitter", "막혀서 끊긴다"),
        ("S4", "retry + cause", "단말이 못 본다"),
    ]
    for i, (s, red, why) in enumerate(pairs):
        y = 0.85 - i * 0.155
        ax3.text(0, y, s, fontsize=9.6, color=RED, fontweight="bold")
        ax3.text(0.11, y, red, fontsize=8.4, color=INK)
        ax3.text(0.11, y - 0.062, why, fontsize=8.2, color=GREY)
    ax3.text(
        0, 0.16, "S4* = AP 스캔·재전송 카운터를 더한 판정", fontsize=8.2, color=INK
    )
    ax3.text(
        0,
        0.10,
        "합격 수가 아니라 빨간 칸의 이름이 원인이다.",
        fontsize=8.4,
        color=DARKRED,
    )

    ax2 = fig.add_axes([0.23, 0.05, 0.50, 0.16])
    ax2.axis("off")
    ax2.text(
        0,
        0.72,
        "판단 불가를 초록으로 두지 않는다",
        fontsize=9.8,
        color=INK,
        fontweight="bold",
    )
    ax2.text(
        0,
        0.16,
        "S4는 단말 혼자서는 원인을 확정할 수 없다 — 하향 PER 5.8 %, 상향 재전송 0.4 %, "
        "스캔에 피어 없음.\nAP 시점(피어 -66 dBm, AP 하향 재전송 1.2 %)을 더하면 원인 칸이 "
        "초록이 되고, 남는 빨강은 하향 PER 하나다.",
        fontsize=8.4,
        color=INK,
        linespacing=1.6,
    )
    save(fig, "06-gate.png")


def main() -> None:
    chart_harness()
    chart_overlap()
    chart_scenarios()
    chart_classify()
    chart_sweep()
    chart_gate()


if __name__ == "__main__":
    main()
