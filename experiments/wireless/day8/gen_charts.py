"""무선 FW QA #8편 캡처 — reports/threat_model.json · gate.json 실측값만으로 그린다.

    python3 experiments/wireless/day8/gen_charts.py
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
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle


def _default_out() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day8"
    return here.parent


OUT = Path(os.environ.get("WIRELESS_DAY8_OUT", _default_out()))
REP = OUT if (OUT / "threat_model.json").exists() else OUT / "reports"
IMGS = Path(os.environ.get("WIRELESS_DAY8_IMGS", Path(__file__).resolve().parent))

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

BAND_COLOR = {"critical": DARKRED, "high": RED, "medium": ORANGE, "low": GREEN}
BAND_LABEL = {"critical": "치명", "high": "높음", "medium": "보통", "low": "낮음"}
STRIDE_ORDER = list("STRIDE")
STRIDE_LABEL = {
    "S": "S 위장",
    "T": "T 변조",
    "R": "R 부인",
    "I": "I 정보노출",
    "D": "D 가용성",
    "E": "E 권한상승",
}

DATA = json.loads((REP / "threat_model.json").read_text())
GATE = json.loads((REP / "gate.json").read_text())
F = DATA["findings"]
TH = {t["tid"]: t for t in DATA["threats"]}
TESTS = {t["tid"]: t for t in DATA["tests"]}
LEGACY_IDS = DATA["legacy_ids"]
DET_LEG = {r["tid"]: r for r in F["detection"]["legacy"]}
DET_TARA = {r["tid"]: r for r in F["detection"]["tara"]}


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


# ───────────── 1. DFD와 신뢰 경계 ─────────────
def chart_dfd() -> None:
    fig, ax = plt.subplots(figsize=(13.4, 7.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    def box(x, y, w, h, text, fc, ec, fs=8.2):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.2,rounding_size=0.7",
                facecolor=fc,
                edgecolor=ec,
                linewidth=1.1,
            )
        )
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=fs,
            color=INK,
            linespacing=1.35,
        )

    def arrow(p1, p2, label="", color=GREY, rad=0.0, off=(0, 0), fs=7.0):
        ax.add_patch(
            FancyArrowPatch(
                p1,
                p2,
                arrowstyle="-|>",
                mutation_scale=9,
                linewidth=1.0,
                color=color,
                connectionstyle=f"arc3,rad={rad}",
            )
        )
        if label:
            mx = (p1[0] + p2[0]) / 2 + off[0]
            my = (p1[1] + p2[1]) / 2 + off[1]
            ax.text(
                mx,
                my,
                label,
                fontsize=fs,
                color=color,
                ha="center",
                va="center",
                bbox=dict(
                    boxstyle="round,pad=0.12",
                    facecolor="white",
                    edgecolor="none",
                    alpha=0.9,
                ),
            )

    ax.text(
        0,
        97,
        "DFD — 요소 12 · 흐름 14 · 신뢰 경계 4",
        fontsize=12.6,
        color=INK,
        fontweight="bold",
    )

    W, H = 16.0, 7.6
    C1, C2, C3 = 0.5, 20.5, 40.5
    R = {1: 85.0, 2: 69.5, 3: 52.5, 4: 34.5, 5: 16.5}

    # 신뢰 경계
    ax.plot(
        [19.3, 19.3], [64.0, 96.0], color=BLUE, linewidth=1.3, linestyle=(0, (5, 3))
    )
    ax.text(19.6, 94.4, "TB2 클라우드", fontsize=7.8, color=BLUE, fontweight="bold")
    ax.plot(
        [19.3, 19.3], [64.0, 79.0], color=ORANGE, linewidth=1.6, linestyle=(0, (2, 2))
    )
    ax.text(19.6, 65.4, "TB1 RF", fontsize=7.8, color=ORANGE, fontweight="bold")
    ax.add_patch(
        Rectangle(
            (0.0, 50.4),
            18.6,
            12.6,
            facecolor="#fdf1e6",
            edgecolor=ORANGE,
            linewidth=1.0,
            linestyle=(0, (3, 2)),
        )
    )
    ax.text(
        0.9,
        64.6,
        "TB3 제조",
        fontsize=7.6,
        color=ORANGE,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor="none"),
    )
    ax.add_patch(
        Rectangle(
            (0.0, 14.4),
            18.6,
            12.6,
            facecolor="#f4f6f9",
            edgecolor=GREY,
            linewidth=1.0,
            linestyle=(0, (3, 2)),
        )
    )
    ax.text(
        0.9,
        28.8,
        "TB4 서비스",
        fontsize=7.6,
        color=GREY,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor="none"),
    )

    box(C1, R[1], W, H, "EE1 모바일 앱\n· 클라우드", "#eef2f8", BLUE)
    box(C2, R[1], W, H, "P3 클라우드 에이전트", "#e6f2ea", GREEN)
    box(C1, R[2], W, H, "EE2 AP\n· 무선 인프라", "#eef2f8", BLUE)
    box(C2, R[2], W, H, "P1 MAC 수신 경로", "#eaf1fa", BLUE)
    box(C3, R[2], W, H, "P4 OTA 에이전트", "#e6f2ea", GREEN)
    box(C1, R[3], W, H, "P7 진단·로그\nUART/SWD", "#fdf1e6", ORANGE)
    box(C2, R[3], W, H, "P2 네트워크 스택", "#eaf1fa", BLUE)
    box(C3, R[3], W, H, "P5 시큐어부트\nROM · 부트로더", "#f7e6f0", PURPLE)
    box(C2, R[4], W, H, "P6 키 저장소", "#f7e6f0", PURPLE)
    box(C3, R[4], W, H, "DS2 A/B 플래시", "#f4f6f9", GREY)
    box(C1, R[5], W, H, "DS1 NVM 설정", "#f4f6f9", GREY)
    box(C3, R[5], W, H, "DS3 로그\n(PII)", "#f4f6f9", GREY)

    arrow((C1 + W, R[2] + H / 2), (C2, R[2] + H / 2), "F1", ORANGE, off=(0, 1.6))
    arrow((C2 + W / 2, R[2]), (C2 + W / 2, R[3] + H), "F2", GREY, off=(2.0, 0))
    arrow((C1 + W, R[1] + H / 2), (C2, R[1] + H / 2), "F3 · F5", BLUE, off=(0, 1.6))
    arrow(
        (C2, R[1] + H / 2 - 2.0),
        (C1 + W, R[1] + H / 2 - 2.0),
        "F4 · F11",
        GREEN,
        off=(0, -1.4),
    )
    arrow((C2 + W, R[2] + H / 2), (C3, R[2] + H / 2), "F14", PURPLE, off=(0, 1.6))
    arrow((C3 + W / 2, R[3]), (C3 + W / 2, R[4] + H), "F8", PURPLE, off=(2.2, 0))
    arrow((C3, R[3] + 1.2), (C2 + W, R[4] + H - 1.2), "F7", PURPLE, -0.12, off=(0, 1.4))
    arrow((C1 + W, R[3] + 2.0), (C2, R[4] + H - 1.0), "F12", ORANGE, 0.10, off=(0, 1.2))
    arrow((C1 + W / 2, R[3]), (C1 + W / 2, R[5] + H), "F13", GREY, off=(2.2, 0))

    ax.text(
        0,
        11.0,
        "보라 = 루트 오브 트러스트(P5 서명 검증 · P6 키). F6·F9·F10은 경계를 넘지 않는 내부 흐름이라 그림에서 뺐다.",
        fontsize=7.6,
        color=GREY,
    )

    # ── 오른쪽: 신뢰 경계별로 무엇이 새는가 ──
    ax.text(
        62.0,
        97,
        "신뢰 경계를 넘는 흐름과 위협",
        fontsize=12.6,
        color=INK,
        fontweight="bold",
    )
    rows = [
        (
            "TB1 RF",
            "전파가 닿으면 인증 전에\n프레임이 들어온다",
            "F1 · F14",
            "T01 T02 T03 T05 T06",
            "위협 5건 · 치명 1",
        ),
        (
            "TB2 클라우드",
            "서버와 앱이 기기 펌웨어를\n그대로 신뢰한다",
            "F3 · F4 · F5 · F11",
            "T14 T16 T21 T22 T28",
            "위협 5건 · 치명 0",
        ),
        (
            "TB3 제조",
            "키가 평문으로 지나가는\n한 번뿐인 구간",
            "F12",
            "T07 T23 T24",
            "위협 3건 · 치명 1",
        ),
        (
            "TB4 서비스",
            "현장 진단 = 물리 접근 전제",
            "F13",
            "T15 T17 T25 T27",
            "위협 4건 · 치명 1",
        ),
    ]
    y = 86.0
    for name, why, flows, threats, note in rows:
        ax.add_patch(
            FancyBboxPatch(
                (62.0, y - 15.0),
                36.6,
                16.6,
                boxstyle="round,pad=0.25,rounding_size=0.8",
                facecolor="#fbfcfd",
                edgecolor="#dde3ea",
                linewidth=1.0,
            )
        )
        ax.text(63.0, y, name, fontsize=9.2, color=INK, fontweight="bold")
        ax.text(
            63.0, y - 5.0, why, fontsize=7.4, color=GREY, va="top", linespacing=1.35
        )
        ax.text(63.0, y - 11.2, flows, fontsize=7.4, color=BLUE, va="top")
        ax.text(74.5, y - 11.2, threats, fontsize=7.2, color=DARKRED, va="top")
        ax.text(63.0, y - 14.2, note, fontsize=7.0, color=GREY, va="top")
        y -= 19.5

    ax.text(
        62.0,
        9.5,
        "경계 네 개를 넘는 흐름 9개에 위협 17건이 몰려 있다.\n나머지 11건은 경계 안쪽(설정·플래시·로그)에서 생긴다.",
        fontsize=7.8,
        color=INK,
        va="top",
        linespacing=1.5,
    )
    fig.tight_layout()
    fig.savefig(IMGS / "01-dfd.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


# ───────────── 2. STRIDE 분포와 4축 ─────────────
def chart_stride() -> None:
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(12.6, 5.2), gridspec_kw={"width_ratios": [1.0, 1.45]}
    )

    counts = [F["stride"][k] for k in STRIDE_ORDER]
    risks = [
        sum(TH[t["tid"]]["risk"] for t in DATA["threats"] if t["stride"] == k)
        for k in STRIDE_ORDER
    ]
    xs = np.arange(len(STRIDE_ORDER))
    bars = ax1.bar(xs, counts, width=0.62, color=[BLUE] * 6, alpha=0.9)
    for b, n, r in zip(bars, counts, risks):
        ax1.text(
            b.get_x() + b.get_width() / 2,
            n + 0.18,
            f"{n}건\n위험 {r}점",
            ha="center",
            va="bottom",
            fontsize=8.2,
            color=INK,
            linespacing=1.25,
        )
    ax1.set_xticks(xs, [STRIDE_LABEL[k] for k in STRIDE_ORDER], fontsize=9)
    ax1.set_ylim(0, max(counts) + 2.6)
    ax1.set_ylabel("위협 수", fontsize=9.5, color=INK)
    ax1.set_title(
        "STRIDE 여섯 범주 — 위협 28건", fontsize=11.5, color=INK, fontweight="bold"
    )
    style(ax1)

    axes = ["무선 암호화", "시큐어부트", "권한 제어", "취약점 점검"]
    bands = ["critical", "high", "medium", "low"]
    left = np.zeros(len(axes))
    for band in bands:
        vals = []
        for a in axes:
            vals.append(
                sum(1 for t in DATA["threats"] if t["axis"] == a and t["band"] == band)
            )
        vals = np.array(vals)
        ax2.barh(
            np.arange(len(axes)),
            vals,
            left=left,
            height=0.55,
            color=BAND_COLOR[band],
            label=BAND_LABEL[band],
        )
        for y, (v, l) in enumerate(zip(vals, left)):
            if v:
                ax2.text(
                    l + v / 2,
                    y,
                    str(v),
                    ha="center",
                    va="center",
                    fontsize=8.6,
                    color="white",
                    fontweight="bold",
                )
        left += vals
    for y, a in enumerate(axes):
        cov = F["axis"][a]["legacy_covered"]
        ax2.text(
            left[y] + 0.25,
            y,
            f"기존 게이트 {cov}건",
            va="center",
            fontsize=8.4,
            color=GREY,
        )
    ax2.set_yticks(np.arange(len(axes)), axes, fontsize=9.5)
    ax2.invert_yaxis()
    ax2.set_xlim(0, max(left) + 3.4)
    ax2.set_xlabel("위협 수", fontsize=9.5, color=INK)
    ax2.set_title(
        "4축으로 나눈 위협 — 기존 게이트는 권한 제어 축을 통째로 비워 뒀다",
        fontsize=11.5,
        color=INK,
        fontweight="bold",
    )
    ax2.legend(
        ncol=4,
        fontsize=8.4,
        frameon=False,
        loc="lower right",
        bbox_to_anchor=(1.0, -0.22),
    )
    style(ax2, "x")
    fig.tight_layout()
    fig.savefig(IMGS / "02-stride.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


# ───────────── 3. TARA 위험 매트릭스 ─────────────
def chart_matrix() -> None:
    fig, ax = plt.subplots(figsize=(9.4, 7.2))
    grid = np.zeros((5, 5))
    for t in DATA["threats"]:
        grid[t["impact"] - 1, t["feasibility"] - 1] += 1
    for i in range(5):
        for j in range(5):
            impact, feas = i + 1, j + 1
            score = impact * feas
            band = (
                "critical"
                if score >= 16
                else "high"
                if score >= 10
                else "medium"
                if score >= 5
                else "low"
            )
            ax.add_patch(
                Rectangle(
                    (j - 0.5, i - 0.5),
                    1,
                    1,
                    facecolor=BAND_COLOR[band],
                    alpha=0.10 + 0.035 * grid[i, j],
                    edgecolor="white",
                    linewidth=1.2,
                )
            )
            if grid[i, j]:
                ax.text(
                    j,
                    i + 0.38,
                    f"{int(grid[i, j])}건",
                    ha="center",
                    va="center",
                    fontsize=8.4,
                    color=BAND_COLOR[band],
                    fontweight="bold",
                )
    by_cell: dict[tuple[int, int], list[str]] = {}
    for t in DATA["threats"]:
        by_cell.setdefault((t["feasibility"], t["impact"]), []).append(t["tid"])
    for (feas, imp), ids in by_cell.items():
        ids = sorted(ids)
        ncol = min(3, len(ids))
        for k, tid in enumerate(ids):
            col, row = k % ncol, k // ncol
            x = (feas - 1) + (col - (ncol - 1) / 2) * 0.30
            y = (imp - 1) + 0.14 - row * 0.26
            covered = (tid in F["legacy"]["quality"]) and F["legacy"]["quality"][
                tid
            ] >= 0.8
            partial = tid in F["legacy"]["partial"]
            ax.text(
                x,
                y,
                tid,
                ha="center",
                va="center",
                fontsize=6.8,
                color=INK if covered else (GREY if partial else "#a6acb6"),
                fontweight="bold" if covered else "normal",
            )
    ax.set_xlim(-0.5, 4.5)
    ax.set_ylim(-0.5, 4.5)
    ax.set_xticks(
        range(5), ["매우 낮음", "낮음", "보통", "높음", "매우 높음"], fontsize=9
    )
    ax.set_yticks(
        range(5), ["1 무시", "2 경미", "3 보통", "4 중대", "5 치명"], fontsize=9
    )
    ax.set_xlabel("공격 가능성(AP 0~10 → 5단계)", fontsize=10, color=INK)
    ax.set_ylabel("영향도(기밀 3 · 무결 2 · 가용 2 가중)", fontsize=10, color=INK)
    ax.set_title(
        "TARA 위험 매트릭스 — 진한 글씨는 기존 게이트가 실제로 밟는 경로, 회색은 문서에만 있는 위협",
        fontsize=10.6,
        color=INK,
        fontweight="bold",
        pad=12,
    )
    handles = [
        Patch(facecolor=BAND_COLOR[b], alpha=0.45, label=f"{BAND_LABEL[b]}")
        for b in ("critical", "high", "medium", "low")
    ]
    ax.legend(
        handles=handles,
        fontsize=8.6,
        ncol=4,
        frameon=False,
        loc="lower left",
        bbox_to_anchor=(0.0, -0.19),
    )
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(IMGS / "03-matrix.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


# ───────────── 4. 커버리지 vs 시간 ─────────────
def chart_coverage() -> None:
    fig, ax = plt.subplots(figsize=(11.6, 5.6))
    series = [
        ("legacy", "기존 게이트 8종(추가한 순서)", RED, "o"),
        ("legacy_then_new", "기존 8종 + 새 7종(붙인 순서)", BLUE, "s"),
        ("greedy", "위험÷시간 순으로 다시 정렬", GREEN, "D"),
    ]
    for key, label, color, marker in series:
        curve = F["curves"][key]
        xs = [0] + [c["seconds"] / 60 for c in curve]
        ys = [0.0] + [c["pct"] for c in curve]
        ax.plot(
            xs,
            ys,
            marker=marker,
            markersize=4.6,
            linewidth=1.9,
            color=color,
            label=label,
        )
        lx, ly = xs[-1], ys[-1]
        ax.annotate(
            f"{ly:.1f}%",
            (lx, ly),
            textcoords="offset points",
            xytext=(7, -2),
            fontsize=8.8,
            color=color,
            fontweight="bold",
        )
    g4 = F["curves"]["greedy"][3]
    ax.axvline(g4["seconds"] / 60, color=GREEN, linewidth=0.9, linestyle=":")
    ax.annotate(
        f"새 TC 4개 · {g4['seconds'] / 60:.1f}분 → {g4['pct']}%\n(기존 8종 29.1분보다 위)",
        (g4["seconds"] / 60, g4["pct"]),
        textcoords="offset points",
        xytext=(14, -34),
        fontsize=8.6,
        color=GREEN,
        arrowprops=dict(arrowstyle="-", color=GREEN, linewidth=0.8),
    )
    ax.set_xlabel("누적 실행 시간(분)", fontsize=10, color=INK)
    ax.set_ylabel("위험 가중 커버리지(%)", fontsize=10, color=INK)
    ax.set_ylim(0, 72)
    ax.set_xlim(0, 43)
    ax.set_title(
        "같은 TC를 어떻게 줄 세우느냐 — 시간 대비 덮는 위험",
        fontsize=12.2,
        color=INK,
        fontweight="bold",
    )
    ax.legend(fontsize=9, frameon=False, loc="lower right")
    style(ax)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    fig.tight_layout()
    fig.savefig(IMGS / "04-coverage.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


# ───────────── 5. 영향도만 vs TARA 순서 ─────────────
SHORT = {
    "T01": "AP 위장(evil twin)",
    "T02": "암호 협상 다운그레이드",
    "T03": "해제 직전 TX 평문",
    "T04": "재부팅 후 PN 재시작",
    "T05": "슬립 중 GTK 누락",
    "T06": "위조 deauth 수용",
    "T07": "키 프로비저닝 평문",
    "T08": "검증 후 재기록 우회",
    "T09": "개발 모드 부트 분기",
    "T10": "SVN 다운그레이드",
    "T11": "메타 torn · 무검증 부팅",
    "T12": "부트 로그에 키 해시",
    "T13": "OTA 파서 루트 실행",
    "T14": "토픽 ACL 오설정",
    "T15": "SWD 잠금 미적용",
    "T16": "감사로그 없는 명령",
    "T17": "설정 파티션 무서명",
    "T18": "deauth 플러드",
    "T19": "지터·버스트 데드라인",
    "T20": "로밍 미도착 구간",
    "T21": "텔레메트리 PII 평문",
    "T22": "시간 되돌림 인증서",
    "T23": "인증서 개인키 유출",
    "T24": "플래시 덤프",
    "T25": "부트 카운터 소진",
    "T26": "OTA 이력 조작",
    "T27": "진단 API 무인증",
    "T28": "설정 페이지 CSRF",
}


def chart_ranking() -> None:
    fig, ax = plt.subplots(figsize=(11.4, 6.4))
    left = F["ranking"]["impact_only"]
    right = F["ranking"]["tara"]
    for i, tid in enumerate(left):
        y = 10 - i
        inright = tid in right
        label = f"{i + 1}. {tid} {SHORT[tid]}"
        if not inright:
            label += "  ← TARA 밖"
        ax.text(
            -0.02,
            y,
            label,
            ha="right",
            va="center",
            fontsize=9.0,
            color=INK if inright else DARKRED,
            fontweight="normal" if inright else "bold",
        )
    for i, tid in enumerate(right):
        y = 10 - i
        inleft = tid in left
        ax.text(
            1.02,
            y,
            f"{SHORT[tid]} {tid} · {i + 1}위",
            ha="left",
            va="center",
            fontsize=9.0,
            color=INK if inleft else GREEN,
            fontweight="normal" if inleft else "bold",
        )
    for i, tid in enumerate(left):
        if tid in right:
            j = right.index(tid)
            ax.plot(
                [0.01, 0.99], [10 - i, 10 - j], color="#c9d2de", linewidth=1.2, zorder=0
            )
    ax.set_xlim(-1.15, 2.15)
    ax.set_ylim(-0.6, 11.4)
    ax.axis("off")
    ax.text(
        -0.02,
        11.15,
        "영향도만 (가능성 무시)",
        ha="right",
        fontsize=10.6,
        color=RED,
        fontweight="bold",
    )
    ax.text(
        1.02,
        11.15,
        "TARA (가능성 × 영향도)",
        ha="left",
        fontsize=10.6,
        color=BLUE,
        fontweight="bold",
    )
    ax.text(
        0.5,
        -0.45,
        f"상위 10건 중 겹치는 건 {F['ranking']['overlap']}건 — 빨강은 영향도만 보면 상위인데 TARA에선 빠진 위협, "
        "초록은 반대로 새로 들어온 위협",
        ha="center",
        fontsize=8.8,
        color=INK,
    )
    ax.set_title(
        "영향도만으로 줄 세우면 시험 순서가 틀린다 — 상위 10건 비교",
        fontsize=12.4,
        color=INK,
        fontweight="bold",
        pad=16,
    )
    fig.tight_layout()
    fig.savefig(IMGS / "05-ranking.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


# ───────────── 6. 공격 경로별 탐지율 ─────────────
def chart_detection() -> None:
    ids = [
        t["tid"]
        for t in sorted(DATA["threats"], key=lambda t: t["tid"])
        if t["band"] in ("critical", "high")
    ]
    ids.sort(key=lambda tid: -(DET_TARA[tid]["rate"] - DET_LEG[tid]["rate"]))
    fig, ax = plt.subplots(figsize=(12.4, 6.2))
    ys = np.arange(len(ids))
    for y, tid in enumerate(ids):
        a, b = DET_LEG[tid], DET_TARA[tid]
        ax.plot(
            [a["rate"], b["rate"]], [y, y], color="#c9d2de", linewidth=2.0, zorder=1
        )
        ax.plot(
            [a["low"], a["high"]],
            [y + 0.17, y + 0.17],
            color=RED,
            linewidth=1.4,
            alpha=0.55,
            zorder=2,
        )
        ax.plot(
            [b["low"], b["high"]],
            [y - 0.17, y - 0.17],
            color=BLUE,
            linewidth=1.4,
            alpha=0.55,
            zorder=2,
        )
        ax.scatter([a["rate"]], [y + 0.17], s=34, color=RED, zorder=3)
        ax.scatter([b["rate"]], [y - 0.17], s=34, color=BLUE, zorder=3)
    ax.axvline(30, color=GREY, linewidth=0.9, linestyle=(0, (4, 3)))
    ax.text(30.8, -0.72, "게이트 기준 하한 30 %", fontsize=8.2, color=GREY, va="bottom")
    z = DET_LEG["T23"]
    ax.annotate(
        f"0/300 — Wilson 95 % 상한 {z['high']}%\n'없음'이 아니라 '1 % 넘게는 모른다'",
        xy=(1.2, ids.index("T23")),
        xytext=(13, 10.3),
        fontsize=8.6,
        color=DARKRED,
        arrowprops=dict(
            arrowstyle="-|>",
            color=DARKRED,
            linewidth=0.9,
            connectionstyle="arc3,rad=-0.15",
        ),
    )
    ax.set_title(
        "공격 경로별 탐지율 — 새 TC가 실제로 잡아낸 경로부터 (기존 빨강 vs TARA 파랑)",
        fontsize=12.0,
        color=INK,
        fontweight="bold",
    )
    ax.set_yticks(ys, [f"{tid} (위험 {TH[tid]['risk']})" for tid in ids], fontsize=8.4)
    ax.invert_yaxis()
    ax.set_xlim(-1, 100)
    ax.set_xlabel("탐지율(%) — 5시드 × 60회, Wilson 95 % 구간", fontsize=9.8, color=INK)
    handles = [
        Line2D([], [], marker="o", color=RED, linestyle="-", label="기존 게이트"),
        Line2D([], [], marker="o", color=BLUE, linestyle="-", label="TARA 게이트"),
    ]
    ax.legend(handles=handles, fontsize=9, frameon=False, loc="lower right")
    style(ax, "x")
    fig.tight_layout()
    fig.savefig(IMGS / "06-detection.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    chart_dfd()
    chart_stride()
    chart_matrix()
    chart_coverage()
    chart_ranking()
    chart_detection()
    for p in sorted(IMGS.glob("0*.png")):
        print(p.name, p.stat().st_size)


if __name__ == "__main__":
    main()
