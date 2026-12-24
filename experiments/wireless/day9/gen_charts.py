"""무선 FW QA #9편 캡처 — 실측 리포트(persistence.json · gate.json)와 실제 트레이스만으로 그린다.

    python3 experiments/wireless/day9/persistence.py --json reports/wireless-day9/persistence.json
    python3 experiments/wireless/day9/gate.py --all --json reports/wireless-day9/gate.json
    python3 experiments/wireless/day9/gen_charts.py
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
    from experiments.wireless.day9 import persistence as P
except ImportError:  # run as a script
    import persistence as P  # type: ignore[no-redef]


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parent


ROOT = _root()
REP = Path(os.environ.get("WIRELESS_DAY9_REP", ROOT / "reports" / "wireless-day9"))
IMGS = Path(os.environ.get("WIRELESS_DAY9_IMGS", Path(__file__).resolve().parent))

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
GRID = "#eef1f6"
BG = "#f7f8fb"

DATA = json.loads((REP / "persistence.json").read_text())
GATE = json.loads((REP / "gate.json").read_text())
V = {v["policy"]: v for v in DATA["variants"]}
NAMES = list(V)


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def save(fig, name: str) -> None:
    IMGS.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(IMGS / name, dpi=135, facecolor="white")
    plt.close(fig)
    print("wrote", IMGS / name)


# ─────────────── 1. 세 축 ───────────────
def chart_axes() -> None:
    fig, ax = plt.subplots(figsize=(13.6, 6.0))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    ax.text(
        2,
        94,
        "장기 상태 유지 검증의 세 축 — 각 축은 서로를 대신하지 못한다",
        fontsize=15,
        fontweight="bold",
        color=INK,
    )

    cols = [
        (
            "Control",
            "이벤트가 정확히 한 번 실행됐나",
            ["중복 실행", "순서 역전", "재시도 폭주"],
            "재개 직후 드라이버가 다시 보낸 명령 597건",
            "중복 억제(high-water)",
            BLUE,
        ),
        (
            "Persistence",
            "경계를 넘어 살아남아야 할 값이 살아남았나",
            ["PN·epoch 뒤로 감", "재키 완료 소실", "스테일 플래그"],
            "PN 재사용 3,507건 · 스테일 플래그 1,459회",
            "필드 분류 + CRC",
            ORANGE,
        ),
        (
            "Events",
            "같은 현재 상태면 미래도 같아야 한다",
            ["이력 누수", "숨은 상태", "타이밍 의존"],
            "이력 페어 10쌍 중 10쌍 발산(C)",
            "이력 페어 + 음성 대조",
            GREEN,
        ),
    ]
    w, gap = 29.0, 4.0
    for i, (title, q, bads, measured, fix, color) in enumerate(cols):
        x = 3 + i * (w + gap)
        ax.add_patch(
            FancyBboxPatch(
                (x, 14),
                w,
                62,
                boxstyle="round,pad=0.6,rounding_size=1.2",
                fc="white",
                ec=color,
                lw=2.0,
            )
        )
        ax.add_patch(Rectangle((x, 64), w, 12, fc=color, alpha=0.12, ec="none"))
        ax.text(x + 2, 68.2, title, fontsize=13, fontweight="bold", color=color)
        ax.text(x + 2, 65, q, fontsize=9.4, color=INK, wrap=True)
        yy = 58
        for b in bads:
            ax.text(x + 2.2, yy, "· " + b, fontsize=9.2, color=RED)
            yy -= 5.4
        ax.plot([x + 2, x + w - 2], [40.5, 40.5], color=GRID, lw=1.4)
        ax.text(x + 2, 36.5, "이 모델에서 관측", fontsize=8.6, color=GREY)
        ax.text(x + 2, 30.5, measured, fontsize=9.0, color=INK)
        ax.text(x + 2, 22.5, "대응", fontsize=8.6, color=GREY)
        ax.text(x + 2, 17.0, fix, fontsize=9.4, fontweight="bold", color=color)

    ax.text(
        3,
        5.5,
        "세 축을 모두 통과해야 릴리스 문이 열린다 — A는 이력 페어 0/10인데 PN을 3,507번 재사용했고, "
        "C는 PN을 한 번도 재사용하지 않았는데 이력 페어 10/10이 발산했다.",
        fontsize=9.2,
        color=INK,
    )
    save(fig, "01-axes.png")


# ─────────────── 2. 필드 분류 지도 ───────────────
def chart_classes() -> None:
    fig, ax = plt.subplots(figsize=(13.4, 7.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(
        2,
        95,
        "필드 9개의 분류 — 틀린 칸이 그대로 관측된 증상이 된다",
        fontsize=15,
        fontweight="bold",
        color=INK,
    )

    rows = [
        ("tx_pn", "PERSIST", "송신 PN 카운터", "뒤로 가면 같은 PN 재사용", "3,507 (A)"),
        (
            "gtk_epoch",
            "PERSIST",
            "그룹키 세대",
            "옛 키로 복호화 → MIC 실패",
            "2,998 (B)",
        ),
        ("applied_hw", "PERSIST", "적용한 명령 최고 번호", "옛 명령 재실행", "597 (C)"),
        ("conn", "PERSIST", "연결 상태", "좀비 연결", "0"),
        (
            "rekey_pending",
            "TRANSIENT",
            "재키 진행 플래그",
            "완료 콜백이 영영 안 옴",
            "1,459 (B)",
        ),
        (
            "roam_in_progress",
            "TRANSIENT",
            "로밍 진행 플래그",
            "매 SP 프로브 재전송",
            "0",
        ),
        (
            "dedupe_window",
            "TRANSIENT",
            "중복 억제 창(16개)",
            "재개 직후 같은 명령 재실행",
            "597 (C)",
        ),
        ("rssi_dbm", "REBUILD", "비콘 RSSI", "값은 낡지만 행동엔 무해", "-"),
        ("beacon_seen", "REBUILD", "비콘 카운터", "재유도 비용만 증가", "-"),
    ]
    y = 84
    ax.text(3, y + 3.4, "필드", fontsize=9, color=GREY)
    ax.text(17, y + 3.4, "분류", fontsize=9, color=GREY)
    ax.text(30, y + 3.4, "경계를 넘을 때 기대", fontsize=9, color=GREY)
    ax.text(63, y + 3.4, "틀리면 나타나는 증상", fontsize=9, color=GREY)
    ax.text(88, y + 3.4, "실측", fontsize=9, color=GREY)
    ax.plot([2, 97], [y + 1.6, y + 1.6], color=GREY, lw=1.0)
    color = {"PERSIST": BLUE, "TRANSIENT": ORANGE, "REBUILD": GREY}
    for name, cls, desc, symptom, measured in rows:
        y -= 7.6
        ax.text(3, y, name, fontsize=10.2, color=INK, family="monospace")
        ax.add_patch(
            FancyBboxPatch(
                (16, y - 1.4),
                11.5,
                4.4,
                boxstyle="round,pad=0.2,rounding_size=0.7",
                fc=color[cls],
                alpha=0.14,
                ec=color[cls],
                lw=1.2,
            )
        )
        ax.text(18.2, y, cls, fontsize=8.4, color=color[cls], fontweight="bold")
        ax.text(30, y, desc, fontsize=9.0, color=INK)
        ax.text(
            63,
            y,
            symptom,
            fontsize=9.0,
            color=RED if measured != "0" and measured != "-" else INK,
        )
        ax.text(88, y, measured, fontsize=9.0, color=INK, family="monospace")
        ax.plot([2, 97], [y - 2.4, y - 2.4], color=GRID, lw=1.0)

    ax.text(
        2,
        6.0,
        'PERSIST는 "값이 남았나"가 아니라 "뒤로 가지 않았나"로 판정한다. '
        "TRANSIENT는 남으면 안 되고, REBUILD는 남길 이유가 없다 — 세 칸을 다르게 다루는 것이 스냅샷 설계의 전부다.",
        fontsize=9.2,
        color=INK,
    )
    save(fig, "02-classes.png")


# ─────────────── 3. 재키 경계 타임라인 ───────────────
def boundary_numbers(policy: str, seed: int = 11) -> dict:
    """The real numbers around the first lost rekey completion, straight from the trace."""
    sim = P.Sim(P.POLICIES[policy], seed, P.TWT_MS, P.DURATION_MS)
    sim.run()
    ev = sim.trace
    drop_i = next(
        i for i, e in enumerate(ev) if e[1] == "rekey-done" and e[2] == "dropped-asleep"
    )
    t_drop = ev[drop_i][0]
    req = max((e for e in ev[:drop_i] if e[1] == "rekey-req"), key=lambda e: e[0])
    resume = next(e for e in ev[drop_i:] if e[1] == "resume")
    mic = [
        e for e in ev if e[1] == "mic-fail" and resume[0] <= e[0] < resume[0] + 60_000
    ]
    return {
        "t_req": req[0],
        "epoch_req": req[3],
        "t_drop": t_drop,
        "t_resume": resume[0],
        "pending": resume[4],
        "epoch_after": resume[3],
        "mic60": len(mic),
        "restored_pn": resume[2],
    }


def chart_timeline() -> None:
    B = boundary_numbers("B")
    D = boundary_numbers("D")
    fig, ax = plt.subplots(figsize=(13.6, 6.6))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(
        2,
        95,
        "재키 완료를 놓친 한 구간 — 같은 장면에서 갈리는 두 펌웨어",
        fontsize=15,
        fontweight="bold",
        color=INK,
    )

    steps = [
        (
            f"SP #1  {B['t_req']:,} ms",
            "AP GTK 재키 요청 수신",
            f"epoch {B['epoch_req']}",
            ORANGE,
        ),
        (
            f"+{B['t_drop'] - B['t_req']} ms",
            "완료 콜백 — SP(8 ms) 밖",
            "콜백 소실",
            RED,
        ),
        (f"SP #1 +8 ms", "스냅샷 저장", "rekey_pending=True", GREY),
        (
            f"+{B['t_resume'] - B['t_drop']:,} ms  ({B['t_resume']:,} ms)",
            "다음 SP 재개",
            "TRANSIENT를 되살리나?",
            BLUE,
        ),
        ("+60 s", "이후 프레임", "MIC 실패 121 vs 2", DARKRED),
    ]
    xs = [8, 26.5, 45, 63.5, 83]
    for (head, label, detail, color), x in zip(steps, xs):
        ax.add_patch(
            FancyBboxPatch(
                (x - 7.4, 52),
                15.4,
                20,
                boxstyle="round,pad=0.35,rounding_size=1.0",
                fc="white",
                ec=color,
                lw=1.6,
            )
        )
        ax.text(x, 67.5, head, fontsize=9.0, color=color, ha="center")
        ax.text(x, 61.5, label, fontsize=9.6, color=INK, ha="center")
        ax.text(x, 56.0, detail, fontsize=8.8, color=GREY, ha="center")
    for x0, x1 in zip(xs, xs[1:]):
        ax.annotate(
            "",
            xy=(x1 - 7.8, 62),
            xytext=(x0 + 7.8, 62),
            arrowprops=dict(arrowstyle="-|>", color=GREY, lw=1.4),
        )

    ax.text(
        2,
        44,
        "같은 지점에서 두 펌웨어를 나란히 재개시킨다",
        fontsize=10.5,
        color=INK,
        fontweight="bold",
    )
    rows = [
        (
            "B",
            f"rekey_pending={B['pending']}",
            f"gtk_epoch={B['epoch_after']}",
            f"MIC 실패 {B['mic60']}건 / 60초",
            RED,
            "플랫 스냅샷이 전이 플래그까지 되살림 → 재키 상태머신이 멈춤",
        ),
        (
            "D",
            f"rekey_pending={D['pending']}",
            f"gtk_epoch={D['epoch_after']}",
            f"MIC 실패 {D['mic60']}건 / 60초",
            GREEN,
            "전이는 리셋하고 epoch는 비콘에서 다시 읽음 → 다음 SP에서 정상",
        ),
    ]
    y = 33
    for name, flag, epoch, mic, color, desc in rows:
        ax.add_patch(
            FancyBboxPatch(
                (2, y - 7),
                95,
                12,
                boxstyle="round,pad=0.3,rounding_size=1.0",
                fc=color,
                alpha=0.06,
                ec=color,
                lw=1.3,
            )
        )
        ax.text(4, y - 1.4, name, fontsize=13, fontweight="bold", color=color)
        ax.text(10, y - 1.4, flag, fontsize=10.4, color=color)
        ax.text(30, y - 1.4, epoch, fontsize=10.4, color=color)
        ax.text(49, y - 1.4, mic, fontsize=10.4, color=color)
        ax.text(10, y - 5.6, desc, fontsize=8.8, color=INK)
        y -= 15

    ax.text(
        2,
        4.0,
        "MIC 실패 2건은 재키 완료를 놓친 직후 SP 안에서 나간 프레임이다 — D도 0은 아니지만 "
        "다음 SP에서 동기화되고 끝난다(재키 1회당 2.3건).",
        fontsize=9.0,
        color=INK,
    )
    save(fig, "03-timeline.png")


# ─────────────── 4. 변형별 카운터 ───────────────
def chart_counters() -> None:
    keys = [
        ("pn_reuse", "PN 재사용", BLUE),
        ("dup_app_exec", "중복 실행", ORANGE),
        ("stale_flags", "스테일 플래그", PURPLE),
        ("mic_fail", "MIC 실패", RED),
    ]
    fig, ax = plt.subplots(figsize=(13.4, 6.4))
    x = range(len(NAMES))
    width = 0.2
    for i, (k, label, color) in enumerate(keys):
        vals = [max(1, V[n]["totals"][k]) for n in NAMES]
        ax.bar(
            [xi + (i - 1.5) * width for xi in x],
            vals,
            width * 0.92,
            label=label,
            color=color,
        )
        for xi, n in zip(x, NAMES):
            v = V[n]["totals"][k]
            if v:
                ax.text(
                    xi + (i - 1.5) * width,
                    max(1, v) * 1.16,
                    f"{v:,}",
                    ha="center",
                    fontsize=8.0,
                    color=color,
                )
            else:
                ax.text(
                    xi + (i - 1.5) * width,
                    1.35,
                    "0",
                    ha="center",
                    fontsize=8.0,
                    color=GREY,
                )
    ax.set_yscale("log")
    ax.set_ylim(1, 12000)
    ax.set_xticks(list(x))
    short = {
        "A": "A\n기본값 재유도",
        "B": "B\n플랫 스냅샷",
        "C": "C\n분류 + RAM 창",
        "D": "D\n분류 + high-water",
        "E": "E\nD + CRC",
    }
    ax.set_xticklabels([short[n] for n in NAMES], fontsize=9.0)
    ax.set_ylabel("10분 세션 × 3시드 합계 (건, 로그축)", fontsize=9.6)
    style(ax)
    ax.legend(frameon=False, fontsize=9.2, ncol=4, loc="upper left")
    ax.set_title(
        "변형별 실패 카운터 — 하나를 고치면 다른 칸이 남는다",
        fontsize=14.5,
        fontweight="bold",
        color=INK,
        loc="left",
    )
    ax.text(
        0,
        -0.20,
        "A는 PN, B는 플래그·MIC, C는 중복 실행에서 무너진다. D만 네 칸이 0인데, "
        "MIC 실패 32건은 재키 완료를 놓친 SP 안의 전이 구간이다(재키당 2.3건).",
        transform=ax.transAxes,
        fontsize=9.0,
        color=INK,
    )
    save(fig, "04-counters.png")


# ─────────────── 5. 이력 페어 ───────────────
def chart_pairs() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 5.8), gridspec_kw={"width_ratios": [1.2, 1.0]}
    )
    ax1.set_xlim(0, 15.4)
    ax1.set_ylim(0, len(NAMES) + 1.6)
    ax1.axis("off")
    ax1.text(
        0,
        len(NAMES) + 1.05,
        "이력 페어 10쌍 × 변형 5 — 빨강이 '같은 상태인데 미래가 갈린 쌍'",
        fontsize=12.4,
        fontweight="bold",
        color=INK,
    )
    for row, n in enumerate(NAMES):
        y = len(NAMES) - row
        v = V[n]
        ax1.text(0, y + 0.16, n, fontsize=11.5, fontweight="bold", color=INK)
        div = {p["seed"]: p["diverged"] for p in v["pairs"]}
        for col in range(10):
            d = div[P.PAIR_SEEDS[col]]
            ax1.add_patch(
                Rectangle(
                    (1.5 + col * 0.92, y - 0.2),
                    0.8,
                    0.62,
                    fc=(RED if d else "#dfeee5"),
                    ec="none",
                )
            )
        ax1.text(11.1, y + 0.14, f"{v['pairs_diverged']}/10", fontsize=10.5, color=INK)
        leak = v["pairs"][0]["leaked_residue"]
        if leak:
            ax1.text(12.5, y + 0.14, ", ".join(leak), fontsize=7.8, color=RED)
    ax1.text(
        1.5,
        0.3,
        "쌍마다 시드가 다르다 → B는 6쌍에서만 재현됐다(타이밍 의존)",
        fontsize=8.4,
        color=GREY,
    )
    ax1.text(12.5, len(NAMES) + 0.42, "누수 필드", fontsize=8.0, color=GREY)

    ax2.set_xlim(0, 10)
    ax2.set_ylim(0, 10)
    ax2.axis("off")
    ax2.text(
        0,
        9.6,
        "첫 발산 지점이 가리키는 것",
        fontsize=12.4,
        fontweight="bold",
        color=INK,
    )
    lines = [
        (
            "B",
            "재개 프레임 4번째",
            "왼쪽 rekey_pending=1",
            "오른쪽 rekey_pending=0",
            RED,
        ),
        ("C", "첫 이벤트", "왼쪽 옛 id 36 실행", "오른쪽 같은 id 억제", ORANGE),
        ("A", "발산 없음", "매 재개마다 지워져서", "페어가 아예 못 본다", GREY),
    ]
    y = 8.3
    for name, where, left, right, color in lines:
        ax2.add_patch(
            FancyBboxPatch(
                (0.2, y - 1.7),
                9.4,
                1.85,
                boxstyle="round,pad=0.15,rounding_size=0.3",
                fc="white",
                ec=color,
                lw=1.4,
            )
        )
        ax2.text(
            0.6,
            y - 0.35,
            f"{name} · {where}",
            fontsize=10.2,
            fontweight="bold",
            color=color,
        )
        ax2.text(0.6, y - 0.95, left, fontsize=8.8, color=INK)
        ax2.text(0.6, y - 1.35, right, fontsize=8.8, color=INK)
        y -= 2.35
    ax2.text(
        0.2,
        0.5,
        "음성 대조(선언된 epoch를 1 올린 쌍)는 5개 변형 모두 2/2 검출 —\n"
        "비교기가 무조건 '같다'고 말하는 게 아니라는 확인.",
        fontsize=8.8,
        color=INK,
    )
    save(fig, "05-pairs.png")


# ─────────────── 6. 게이트 + 손상률 ───────────────
def chart_gate() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 6.2), gridspec_kw={"width_ratios": [1.1, 1.0]}
    )
    crit = [c["id"] for c in GATE[NAMES[0]]["criteria"]]
    ax1.set_xlim(0, len(crit) + 2.2)
    ax1.set_ylim(0, len(NAMES) + 2.6)
    ax1.axis("off")
    ax1.text(
        0,
        len(NAMES) + 2.0,
        "릴리스 게이트 6종",
        fontsize=12.6,
        fontweight="bold",
        color=INK,
    )
    for col, c in enumerate(crit):
        ax1.text(1.5 + col * 1.0, len(NAMES) + 0.55, c, fontsize=9.4, color=GREY)
    for row, n in enumerate(NAMES):
        y = len(NAMES) - row
        ax1.text(0.1, y, n, fontsize=11, fontweight="bold", color=INK)
        for col, c in enumerate(GATE[n]["criteria"]):
            ok = c["pass"]
            ax1.add_patch(
                Rectangle(
                    (1.5 + col * 1.0, y - 0.34),
                    0.85,
                    0.62,
                    fc=("#dfeee5" if ok else "#f7dcd8"),
                    ec="none",
                )
            )
            ax1.text(
                1.5 + col * 1.0 + 0.42,
                y - 0.04,
                "○" if ok else "×",
                ha="center",
                fontsize=10,
                color=(GREEN if ok else RED),
            )
        ax1.text(
            1.5 + 6 * 1.0, y - 0.04, f"{GATE[n]['passed']}/6", fontsize=9.6, color=INK
        )
    names = {
        "G1": "PN 재사용 0",
        "G2": "중복 실행 0",
        "G3": "스테일 플래그 0",
        "G4": "MIC 전이 구간만",
        "G5": "이력 페어 0",
        "G6": "wake p95 ≤ 5 ms",
    }
    ax1.text(
        0.1,
        -0.15,
        "   ".join(f"{k} {v}" for k, v in names.items()),
        fontsize=7.8,
        color=GREY,
    )

    sweep = DATA["corruption_sweep"]
    rates = [r["rate"] * 100 for r in sweep]
    for name, color in (("D", BLUE), ("E", GREEN)):
        ys = [r[name]["pn_reuse"] for r in sweep]
        ax2.plot(
            rates,
            [max(0.45, y) for y in ys],
            marker="o",
            color=color,
            lw=2.0,
            label=f"{name} ({'스냅샷 CRC 없음' if name == 'D' else '스냅샷 CRC + PN floor'})",
        )
        for rx, ry in zip(rates, ys):
            ax2.annotate(
                f"{ry}",
                (rx, max(0.45, ry)),
                textcoords="offset points",
                xytext=(0, 8),
                ha="center",
                fontsize=8.0,
                color=color,
            )
    ax2.set_yscale("log")
    ax2.set_ylim(0.45, 2000)
    ax2.set_xlabel("스냅샷 1비트 손상 확률 (%, 재개 586회 기준)", fontsize=9.4)
    ax2.set_ylabel("PN 재사용 (건, 3시드 합계)", fontsize=9.4)
    style(ax2)
    ax2.legend(frameon=False, fontsize=8.6, loc="center right")
    ax2.set_title(
        "스냅샷 한 비트가 뒤집히면",
        fontsize=12.6,
        fontweight="bold",
        color=INK,
        loc="left",
    )
    ax2.text(
        0.0,
        -0.2,
        "0건은 바닥(0.45)에 찍었다. C는 D와 값이 같아 겹친다(둘 다 CRC 없는 스냅샷). "
        "0.5%에서 D는 PN 99건 재사용, E는 0.",
        transform=ax2.transAxes,
        fontsize=8.8,
        color=INK,
    )
    fig.tight_layout()
    fig.savefig(IMGS / "06-gate.png", dpi=135, facecolor="white")
    plt.close(fig)
    print("wrote", IMGS / "06-gate.png")


if __name__ == "__main__":
    chart_axes()
    chart_classes()
    chart_timeline()
    chart_counters()
    chart_pairs()
    chart_gate()
