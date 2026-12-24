"""무선 FW QA #10편 캡처 — 실측 리포트(soak.json)와 실제 트레이스만으로 그린다.

    python3 experiments/wireless/day10/soak.py --json reports/wireless-day10/soak.json
    python3 experiments/wireless/day10/gen_charts.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle

try:
    from experiments.wireless.day10 import soak as S
except ImportError:  # run as a script
    import soak as S  # type: ignore


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parent


ROOT = _root()
REP = Path(os.environ.get("WIRELESS_DAY10_REP", ROOT / "reports" / "wireless-day10"))
IMGS = Path(os.environ.get("WIRELESS_DAY10_IMGS", Path(__file__).resolve().parent))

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

R = json.loads((REP / "soak.json").read_text())
B = R["builds"]
ORDER = list(B)


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def save(fig, name: str) -> None:
    IMGS.mkdir(parents=True, exist_ok=True)
    try:
        fig.tight_layout()
    except Exception:  # noqa: BLE001 - figures built with add_axes
        pass
    fig.savefig(IMGS / name, dpi=135, facecolor="white")
    plt.close(fig)
    print("wrote", IMGS / name)


# ── 01 무엇을 얼마나 자주 남기는가 ──────────────────────────────────────────
def chart_harness() -> None:
    fig = plt.figure(figsize=(11.6, 5.6))
    ax = fig.add_axes([0.02, 0.06, 0.96, 0.88])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 62)
    ax.axis("off")

    boxes = [
        (1, 42, 17, 15, "계측 4종\n힙·최대블록\n큐 깊이·RSSI", BLUE),
        (20, 42, 16, 15, "10초 샘플\n25,920행", BLUE),
        (38, 42, 17, 15, "기기 링버퍼\n4,096행\n=11.4시간", ORANGE),
        (57, 42, 15, 15, "호스트 스트리밍\n72시간 전량", TEAL),
        (74, 42, 12, 15, "추세 판정\n누수·단편화", PURPLE),
        (88, 42, 11, 15, "리셋 분류\nRETAIN 8개", RED),
    ]
    for x, y, w, h, txt, col in boxes:
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.5,rounding_size=1.4",
                linewidth=1.6,
                edgecolor=col,
                facecolor="white",
            )
        )
        ax.text(
            x + w / 2,
            y + h / 2,
            txt,
            ha="center",
            va="center",
            fontsize=9.2,
            color=INK,
            linespacing=1.45,
        )
    for x0, x1 in ((18, 20), (36, 38), (55, 57), (72, 74), (86, 88)):
        ax.annotate(
            "",
            xy=(x1 - 0.4, 49.5),
            xytext=(x0 + 0.4, 49.5),
            arrowprops=dict(arrowstyle="-|>", color=GREY, lw=1.4),
        )

    ax.text(
        1,
        60.5,
        "72시간 번인에서 남기는 것",
        fontsize=13.5,
        color=INK,
        fontweight="bold",
    )

    ax.text(
        1,
        35.0,
        "판정 3축 — 값이 아니라 방향과 원인을 본다",
        fontsize=10.6,
        color=INK,
        fontweight="bold",
    )
    rows = [
        (
            "추세",
            "힙 여유와 최대 연속 블록의 기울기, 그 표준오차",
            "±0.05 KB/h · 최대블록/여유 ≥ 0.55",
        ),
        ("큐", "송신 큐 p99와 재전송 폭주 구간의 증가분", "p99 ≤ 22 · 기울기 ≤ 0.02/h"),
        (
            "원인",
            "리셋 1건마다 RETAIN 시그니처로 원인을 붙인다",
            "UNKNOWN 0 · 오분류 0",
        ),
    ]
    for i, (k, what, crit) in enumerate(rows):
        y = 29.0 - i * 7.6
        ax.text(
            1, y + 0.7, "·", fontsize=12, color=BLUE, va="center", fontweight="bold"
        )
        ax.text(
            2.0, y + 0.7, k, fontsize=10, color=BLUE, fontweight="bold", va="center"
        )
        ax.text(7.2, y + 0.7, what, fontsize=9.4, color=INK, va="center")
        ax.text(57, y + 0.7, crit, fontsize=9.2, color=PURPLE, va="center")
    ax.text(57, 35.0, "게이트 기준", fontsize=9.4, color=GREY)

    sw = R["sweeps"]["sample"]
    ax.plot([1, 99], [10.2, 10.2], color=GRID, lw=1.2)
    ax.text(
        1,
        8.2,
        "같은 72시간을 10초로 남기면 25,920행 — 기기 링버퍼(4,096행)에는 11.4시간만 남는다. "
        "번인은 호스트로 흘려보내야 72시간을 다 본다.",
        fontsize=9.2,
        color=DARKRED,
    )
    ax.text(
        1,
        3.0,
        "샘플 주기별 포착률(재키 스파이크 4,320건 기준): "
        + " · ".join(f"{e['interval_s']}s {e['capture_pct']:.1f} %" for e in sw),
        fontsize=9.2,
        color=INK,
    )
    save(fig, "01-harness.png")


# ── 02 72시간 힙·최대 블록 ──────────────────────────────────────────────────
def chart_heap() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.2))
    panels = (
        (
            axes[0],
            "heap",
            "힙 여유 (KB)",
            [("A", RED, "A 기준 빌드"), ("B", ORANGE, "B 누수 수정")],
            "72시간 OLS 기울기로 본 누수",
        ),
        (
            axes[1],
            "largest",
            "최대 연속 블록 (KB)",
            [("A", RED, "A 기준 빌드"), ("C", GREEN, "C 슬랩 고정 버퍼")],
            "여유는 남아 있는데 버퍼가 안 들어간다",
        ),
    )
    for ax, key, title, picks, subtitle in panels:
        for name, col, lab in picks:
            s = S.series(name, 11, 60, S.HOURS)
            xs = [t / 24.0 for t in s["t"]]
            ax.plot(xs, s[key], color=col, lw=1.2, label=lab)
            r = S.slope_over(s, 0, S.HOURS, key)
            ax.plot(
                [0, 3],
                [s[key][0], s[key][0] + r["slope"] * S.HOURS],
                color=col,
                lw=1.0,
                ls=(0, (4, 3)),
            )
            ax.text(
                3.06,
                s[key][0] + r["slope"] * S.HOURS * 0.98,
                f"{r['slope']:+.3f}",
                color=col,
                fontsize=9.0,
                va="center",
            )
            ax.text(
                3.06,
                s[key][0] + r["slope"] * S.HOURS * 0.98 - 1.15,
                "KB/h",
                color=col,
                fontsize=7.6,
                va="center",
            )
        if key == "largest":
            ax.axhline(S.AES_BUF_B / 1024.0, color=INK, lw=1.0, ls=":")
            ax.text(
                1.5,
                S.AES_BUF_B / 1024.0 + 0.7,
                "1,610 B AES 버퍼 하한 (1.57 KB)",
                fontsize=8.4,
                color=INK,
                ha="center",
            )
            ax.legend(
                frameon=False,
                fontsize=8.6,
                loc="lower left",
                bbox_to_anchor=(0.0, 0.10),
            )
        else:
            ax.legend(frameon=False, fontsize=8.6, loc="lower left")
        ax.set_xlabel("경과 (일)", fontsize=9.5, color=GREY)
        ax.set_ylabel(title, fontsize=9.5, color=GREY)
        ax.set_xlim(0, 3.55)
        ax.set_xticks([0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0])
        style(ax)
        ax.set_title(subtitle, fontsize=10, color=INK)
    save(fig, "02-heap.png")


# ── 03 리셋 타임라인 ────────────────────────────────────────────────────────
def chart_resets() -> None:
    fig, ax = plt.subplots(figsize=(11.8, 5.4))
    colors = {
        "stall": RED,
        "rf_hang": ORANGE,
        "alloc": PURPLE,
        "brownout": GREY,
        "assertion": BLUE,
    }
    for i, name in enumerate(ORDER):
        logs = []
        for seed in S.SEEDS:
            logs += S.reset_log(name, seed, S.HOURS)
        y = len(ORDER) - 1 - i
        ax.axhline(y, color=GRID, lw=1.4, zorder=0)
        for r in logs:
            ax.plot(
                r["t"] / 24.0,
                y,
                marker="o",
                ms=6.2,
                color=colors[r["cause"]],
                alpha=0.9,
                zorder=3,
                markeredgecolor="white",
                markeredgewidth=0.7,
            )
        ax.text(
            -0.06,
            y,
            name,
            ha="right",
            va="center",
            fontsize=11,
            color=INK,
            fontweight="bold",
        )
        ax.text(3.06, y, f"{len(logs)}건", va="center", fontsize=9.4, color=INK)
    ax.set_yticks([])
    ax.set_ylim(-0.9, len(ORDER) - 0.3)
    ax.set_xlim(0, 3)
    ax.set_xlabel(
        "경과 (일)  ·  3시드 × 72시간 = 기기 216시간", fontsize=9.5, color=GREY
    )
    ax.legend(
        handles=[Patch(color=colors[c], label=S.CAUSE_KO[c]) for c in S.CAUSES],
        frameon=False,
        fontsize=8.8,
        ncol=5,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.12),
    )
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.text(
        0.0,
        -0.78,
        "WDT 리셋은 재전송 폭주 구간(=RSSI 골)에 몰려 있다 — RSSI로 색칠하면 전부 RF로 보인다",
        fontsize=8.8,
        color=DARKRED,
    )
    save(fig, "03-resets.png")


# ── 04 원인 분류 3방식 ──────────────────────────────────────────────────────
def chart_classify() -> None:
    fig, axes = plt.subplots(
        1, 2, figsize=(11.8, 5.0), gridspec_kw=dict(width_ratios=[1.0, 1.4])
    )
    ax = axes[0]
    cls = R["classifiers"]
    labels = [c["label"].replace("+", "+\n") for c in cls]
    okc = [c["correct"] for c in cls]
    mis = [c["misattributed"] for c in cls]
    unk = [c["unknown"] for c in cls]
    x = list(range(len(cls)))
    ax.bar(x, okc, color=GREEN, width=0.5, label="정답")
    ax.bar(x, mis, bottom=okc, color=RED, width=0.5, label="다른 원인으로 단정")
    ax.bar(
        x,
        unk,
        bottom=[a + b for a, b in zip(okc, mis)],
        color=GREY,
        width=0.5,
        label="UNKNOWN",
    )
    for i, c in enumerate(cls):
        ax.text(
            i,
            c["total"] + 3.0,
            f"{c['accuracy'] * 100:.1f} %",
            ha="center",
            fontsize=10.5,
            color=INK,
            fontweight="bold",
        )
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.set_ylim(0, max(c["total"] for c in cls) * 1.30)
    ax.set_ylabel("리셋 117건", fontsize=9.5, color=GREY)
    ax.legend(
        frameon=False,
        fontsize=8.4,
        ncol=3,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
    )
    style(ax)
    ax.set_title("같은 117건, 다른 답", fontsize=10, color=INK)

    ax = axes[1]
    causes = [c for c in S.CAUSES]
    w, d = 0.22, 0.25
    xs = list(range(len(causes)))
    for gi in range(1, len(causes)):
        ax.axvline(gi - 0.5, color=GRID, lw=1.0, zorder=0)
    for k, (c, col) in enumerate(zip(cls, (ORANGE, BLUE, GREEN))):
        vals = []
        for cause in causes:
            pc = c["per_cause"].get(cause)
            vals.append(
                100.0 * pc["correct"] / pc["total"] if pc and pc["total"] else 0.0
            )
        ax.bar(
            [i + (k - 1) * d for i in xs],
            vals,
            width=w,
            color=col,
            edgecolor="white",
            linewidth=0.8,
            label=c["label"],
        )
    ax.set_xticks(xs)
    ax.set_xticklabels([S.CAUSE_KO[c] for c in causes], fontsize=8.0, rotation=14)
    ax.set_ylabel("원인별 정답률 (%)", fontsize=9.5, color=GREY)
    ax.set_ylim(0, 118)
    ax.set_xlim(-0.55, len(causes) - 0.45)
    ax.legend(
        frameon=False,
        fontsize=8.4,
        ncol=3,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
    )
    style(ax)
    ax.set_title(
        "어디서 무너지는가 — 태스크 정지는 끝까지 로그에 안 남는다",
        fontsize=10,
        color=INK,
    )
    save(fig, "04-classify.png")


# ── 05 샘플 주기·창 길이 ────────────────────────────────────────────────────
def chart_sweep() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.0))
    sw = R["sweeps"]["sample"]
    ax = axes[0]
    xs = [e["interval_s"] for e in sw]
    cap = [e["capture_pct"] for e in sw]
    ax.plot(xs, cap, color=RED, marker="o", lw=1.8)
    offs = [(1.15, 3.0), (1.15, 3.0), (1.15, 3.0), (0.55, 6.0)]
    for e, (fx, fy) in zip(sw, offs):
        ax.text(
            e["interval_s"] * fx,
            e["capture_pct"] + fy,
            f"{e['capture_pct']:.1f} %",
            fontsize=8.8,
            color=RED,
        )
    ax.set_xscale("log")
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{v}s" for v in xs])
    ax.set_xlim(8, 420)
    ax.set_ylim(-6, 104)
    ax.set_ylabel("재키 스파이크 이벤트 포착률 (%)", fontsize=9, color=RED)
    ax2 = ax.twinx()
    ax2.plot(xs, [e["se"] * 1000 for e in sw], color=BLUE, marker="s", lw=1.6)
    for e, dy in zip(sw, (-0.055, -0.055, -0.055, -0.055)):
        ax2.text(
            e["interval_s"] * 1.12,
            e["se"] * 1000 + dy,
            f"{e['se'] * 1000:.3f}",
            fontsize=8.4,
            color=BLUE,
            va="top",
        )
    ax2.set_ylabel("기울기 표준오차 (×0.001 KB/h)", fontsize=9, color=BLUE)
    ax2.set_ylim(0, 0.62)
    ax2.tick_params(axis="y", colors=BLUE)
    ax.tick_params(axis="y", colors=RED)
    for a in (ax, ax2):
        a.spines["top"].set_visible(False)
    ax.set_xlabel(
        "샘플 주기 (기울기는 모두 -0.250 KB/h로 같다)", fontsize=9.5, color=GREY
    )
    ax.set_title("같은 기울기, 다른 해상도", fontsize=10, color=INK)

    ax = axes[1]
    wsw = R["sweeps"]["window"]
    wx = [e["window_h"] for e in wsw]
    ax.bar(
        [str(w) for w in wx], [e["false_alarms"] for e in wsw], color=ORANGE, width=0.55
    )
    for i, e in enumerate(wsw):
        ax.text(
            i,
            e["false_alarms"] + 4,
            f"{e['false_alarms']}",
            ha="center",
            fontsize=9,
            color=INK,
        )
    ax.set_ylim(0, max(e["false_alarms"] for e in wsw) * 1.45)
    ax.set_ylabel("정상 빌드(B)에서 뜬 오탐 창 수 (3시드 합)", fontsize=9, color=ORANGE)
    ax.tick_params(axis="y", colors=ORANGE)
    ax3 = ax.twinx()
    ax3.plot(
        range(len(wx)), [e["latency_h"] for e in wsw], color=INK, marker="o", lw=1.5
    )
    for i, e in enumerate(wsw):
        ax3.text(
            i,
            e["latency_h"] + 1.6,
            f"{e['latency_h']:.1f}h",
            fontsize=8.4,
            color=INK,
            ha="center",
        )
    ax3.set_ylabel("첫 경보까지 걸린 시간 (h)", fontsize=9, color=INK)
    ax3.set_ylim(0, max(wx) * 1.32)
    for a in (ax, ax3):
        a.spines["top"].set_visible(False)
    ax.set_xlabel("이동 창 길이", fontsize=9.5, color=GREY)
    ax.set_title("창이 잡음 주기보다 짧으면 정상 빌드도 빨간불", fontsize=10, color=INK)
    save(fig, "05-sweep.png")


# ── 06 게이트 ───────────────────────────────────────────────────────────────
def chart_gate() -> None:
    fig = plt.figure(figsize=(11.8, 5.6))
    ax = fig.add_axes([0.19, 0.30, 0.52, 0.56])
    checks = R["gate"]["E"]["checks"]
    keys = [c["label"] for c in checks]
    for i, name in enumerate(ORDER):
        g = R["gate"][name]
        for j, c in enumerate(g["checks"]):
            ax.add_patch(
                Rectangle(
                    (j, len(ORDER) - 1 - i),
                    1,
                    1,
                    facecolor=GREEN if c["ok"] else RED,
                    edgecolor="white",
                    lw=1.6,
                    alpha=0.88,
                )
            )
            ax.text(
                j + 0.5,
                len(ORDER) - 1 - i + 0.5,
                "OK" if c["ok"] else "RED",
                ha="center",
                va="center",
                fontsize=8.2,
                color="white",
                fontweight="bold",
            )
        ax.text(
            -0.12,
            len(ORDER) - 1 - i + 0.5,
            f"{name}  {g['passed']}/6",
            ha="right",
            va="center",
            fontsize=10,
            color=INK,
            fontweight="bold",
        )
    ax.set_xlim(0, len(keys))
    ax.set_ylim(0, len(ORDER))
    ax.set_xticks([j + 0.5 for j in range(len(keys))])
    ax.set_xticklabels([k.replace("(", "\n(") for k in keys], fontsize=8.0)
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title(
        "릴리스 기준 6개 · E도 3시드(216시간)로는 5/6", fontsize=11, color=INK, pad=10
    )

    ax2 = fig.add_axes([0.79, 0.30, 0.18, 0.56])
    lows = [B[n]["mtbf"]["lower"] for n in ORDER]
    ax2.bar(ORDER, lows, color=[GREEN if v >= 120 else RED for v in lows], width=0.6)
    ax2.axhline(120, color=INK, lw=1.2, ls="--")
    ax2.text(2.05, 126, "목표 120 h", fontsize=8.6, color=INK, ha="center")
    for i, v in enumerate(lows):
        ax2.text(i, v + 4, f"{v:.0f}", ha="center", fontsize=9, color=INK)
    ax2.set_ylim(0, 185)
    ax2.set_ylabel("MTBF 90 % 하한 (h)", fontsize=9, color=GREY)
    ax2.tick_params(labelsize=9.5)
    style(ax2)

    ax3 = fig.add_axes([0.19, 0.05, 0.78, 0.17])
    ax3.axis("off")
    ax3.text(
        0,
        0.76,
        "0건을 초록으로 만들려면 시간이 필요하다",
        fontsize=10,
        color=INK,
        fontweight="bold",
    )
    ax3.text(
        0,
        0.20,
        f"E · 3시드 216시간 · 리셋 0건 → 하한 {B['E']['mtbf']['lower']:.1f} h (빨강)\n"
        f"E · 5시드 360시간 · 리셋 0건 → 하한 {R['gate_long']['checks'][-1]['value']:.1f} h "
        f"(6/6)   ·   120 h 하한에 필요한 총 시간 {R['hours_needed_120h']:.0f} h",
        fontsize=9.2,
        color=INK,
        linespacing=1.7,
    )
    save(fig, "06-gate.png")


def main() -> None:
    chart_harness()
    chart_heap()
    chart_resets()
    chart_classify()
    chart_sweep()
    chart_gate()


if __name__ == "__main__":
    main()
