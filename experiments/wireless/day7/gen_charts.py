"""무선 FW QA #7편 캡처 — sim.json · secureboot.json · gate.json 실측값만으로 그린다.

    python3 experiments/wireless/day7/gen_charts.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle
from matplotlib.lines import Line2D


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p
    return here.parents[2]


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day7, 작업 폴더에서 돌면 이 스크립트 옆 reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day7"
    return here.parent / "reports"


ROOT = _repo_root()
OUT = Path(os.environ.get("WIRELESS_DAY7_OUT", _default_out()))
REP = OUT


def _apply_cjk_font() -> None:
    """한글 폰트를 쓸 수 있는 호스트면 적용하고, 없으면 matplotlib 기본 폰트로 둔다."""
    candidates = (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    )
    for c in candidates:
        if Path(c).exists():
            font_manager.fontManager.addfont(c)
            plt.rcParams["font.family"] = font_manager.FontProperties(
                fname=c
            ).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False


_apply_cjk_font()

INK = "#1f2430"
BLUE = "#2f6db5"
ORANGE = "#d9822b"
RED = "#c0392b"
DARKRED = "#7b1f1f"
GREEN = "#2e8b57"
GREY = "#7f8794"
PURPLE = "#8b5f9e"
GRID = "#eef1f6"

SIM = json.loads((REP / "sim.json").read_text())
SEC = json.loads((REP / "secureboot.json").read_text())
GATE = json.loads((REP / "gate.json").read_text())
V = {v["key"]: v for v in SIM["variants"]}
P = SIM["params"]
BROW = {(b["key"], b["image"]): b for b in SIM["brownout"]}

CODE_COLOR = {
    "ok_new": "#cfe3d3",
    "ok_old": "#2e8b57",
    "unverified": ORANGE,
    "torn_meta": PURPLE,
    "bootloop": RED,
    "brick": DARKRED,
}
CODE_LABEL = {
    "ok_new": "새 FW 정상 부팅",
    "ok_old": "이전 FW 안전 복귀",
    "unverified": "검증 없이 부팅",
    "torn_meta": "메타 깨짐",
    "bootloop": "부트루프",
    "brick": "브릭",
}


def style(ax, axis="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


# ───────────── 1. 구조와 컷 지점 ─────────────
def chart_flow() -> None:
    fig, ax = plt.subplots(figsize=(13.0, 7.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    def box(x, y, w, h, text, fc, ec, fs=9.4, bold=False, tc=INK):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.35,rounding_size=1.0",
                facecolor=fc,
                edgecolor=ec,
                linewidth=1.2,
            )
        )
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=fs,
            color=tc,
            fontweight="bold" if bold else "normal",
            linespacing=1.45,
        )

    ax.text(
        1,
        96,
        "A/B 파티션 · trial 부팅 · 시큐어부트 — 전원이 끊기는 지점이 결과를 가른다",
        fontsize=13.2,
        color=INK,
        fontweight="bold",
    )

    box(2, 76, 26, 16, "슬롯 A\nFW v1.8 · SVN 2\n(현재 활성)", "#eaf1fa", BLUE, 9.6)
    box(
        32,
        76,
        26,
        16,
        "슬롯 B\nFW v2.0 · SVN 3\n(새 이미지 기록 대상)",
        "#fdf1e6",
        ORANGE,
        9.6,
    )
    box(
        2,
        58,
        34,
        13,
        "부트로더\n슬롯 선택 · 서명 검증 · 해시 검증",
        "#f4f6f9",
        GREY,
        9.2,
    )
    box(
        40,
        58,
        32,
        13,
        "메타 레코드 (2뱅크 + CRC + seq)\n활성 슬롯 · 시도 카운터 · SVN",
        "#e6f2ea",
        GREEN,
        8.8,
    )
    box(76, 58, 22, 13, "일회성 퓨즈\nSVN 2 (내려가지 않음)", "#f7e6e4", RED, 8.8)
    for x in (15, 45, 87):
        ax.annotate(
            "",
            xy=(x, 75.4),
            xytext=(x, 71.6),
            arrowprops=dict(
                arrowstyle="<->", color=GREY, lw=1.1, linestyle=":" if x == 87 else "-"
            ),
        )

    ops = V["D"]["ops"]
    total = sum(d for _, d in ops)
    x0, x1 = 4, 96
    y, h = 40, 7
    ax.text(
        1,
        55.2,
        "업데이트 한 번의 시간축 (D 구성, 총 %.0f ms)" % total,
        fontsize=10.4,
        color=INK,
    )
    palette = {
        "write": "#dfe3ea",
        "verify": "#c6d7ee",
        "switch": "#f0c4bc",
        "reboot": "#e8e2f0",
        "trial": "#fdf1e6",
        "confirm": "#f0c4bc",
    }
    names = {
        "write": "write 512 KiB",
        "verify": "검증",
        "switch": "스위치 메타",
        "reboot": "재부팅",
        "trial": "trial 부팅 ×3",
        "confirm": "확정 메타",
    }
    cur = 0.0
    bounds = {}
    for name, dur in ops:
        w = (x1 - x0) * dur / total
        ax.add_patch(
            Rectangle(
                (x0 + (x1 - x0) * cur / total, y),
                w,
                h,
                facecolor=palette[name],
                edgecolor="white",
                lw=1.2,
            )
        )
        if w > 3:
            ax.text(
                x0 + (x1 - x0) * (cur + dur / 2) / total,
                y + h + 1.4,
                names[name],
                ha="center",
                va="center",
                fontsize=7.8,
                color=INK,
            )
        bounds[name] = (cur, cur + dur)
        cur += dur

    md, sw, tr = bounds["write"], bounds["switch"], bounds["trial"]
    cuts = [
        (
            "① write 도중",
            (md[0] + md[1]) / 2,
            "A: 브릭  ·  B~D: 이전 FW 로 안전 복귀",
            DARKRED,
        ),
        (
            "② 스위치 메타 도중",
            (sw[0] + sw[1]) / 2,
            "비원자 1섹터: 메타 깨짐  ·  원자 2뱅크: 안전",
            RED,
        ),
        (
            "③ trial 부팅 도중",
            tr[0] + 300.0,
            "카운터가 남아 있으면 재시도, 아니면 롤백",
            ORANGE,
        ),
    ]
    for label, tms, note, color in cuts:
        cx = x0 + (x1 - x0) * tms / total
        ax.plot([cx, cx], [y - 1.0, y], color=color, lw=1.4)
        ax.text(cx, y - 2.6, label, ha="center", fontsize=8.4, color=color)
        ax.text(cx, y - 6.4, note, ha="center", fontsize=8.0, color=GREY)

    ax.text(
        1,
        26.5,
        "전원 차단 창(위험) 비율 — 업데이트 창 400등분 실측",
        fontsize=10.4,
        color=INK,
    )
    for i, k in enumerate(["A", "B", "C", "D"]):
        d = V[k]["sweep"]["danger_pct"]
        yy = 20.0 - i * 3.6
        ax.add_patch(
            Rectangle((x0, yy), (x1 - x0), 2.0, facecolor="#f4f6f9", edgecolor="none")
        )
        if d > 0:
            ax.add_patch(
                Rectangle(
                    (x0, yy),
                    (x1 - x0) * min(d, 100) / 100,
                    2.0,
                    facecolor=DARKRED if d > 10 else PURPLE,
                    edgecolor="none",
                )
            )
        ax.text(x0 - 1.2, yy + 1.0, k, ha="right", va="center", fontsize=9.6, color=INK)
        ax.text(
            x1 + 0.8,
            yy + 1.0,
            f"{d:.1f} %",
            ha="left",
            va="center",
            fontsize=8.8,
            color=DARKRED if d > 10 else GREY,
        )
    fig.tight_layout()
    fig.savefig(OUT / "01-flow.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 2. 컷 스윕 리본 ─────────────
def chart_cutpoints() -> None:
    keys = ["A", "B", "C", "D"]
    fig, axes = plt.subplots(
        len(keys), 1, figsize=(13.0, 7.8), sharex=True, gridspec_kw={"hspace": 0.62}
    )
    order = ["ok_new", "ok_old", "unverified", "torn_meta", "bootloop", "brick"]
    cmap = matplotlib.colors.ListedColormap([CODE_COLOR[c] for c in order])
    idx = {c: i for i, c in enumerate(order)}
    for ax, k in zip(axes, keys):
        sw = V[k]["sweep"]
        codes = sw["codes"]
        n = len(codes)
        arr = np.array([[idx[c] for c in codes]])
        ax.imshow(
            arr,
            aspect="auto",
            cmap=cmap,
            vmin=-0.5,
            vmax=len(order) - 0.5,
            extent=(0, sw["total_ms"], 0, 1),
            interpolation="nearest",
        )
        ax.set_ylim(0, 2.1)
        for st in sw["stages"][:-1]:
            ax.plot(
                [st["end_ms"], st["end_ms"]], [0, 1], color="white", lw=0.9, alpha=0.9
            )
        for st in sw["stages"]:
            width = st["end_ms"] - st["start_ms"]
            name = {
                "write": "write 512 KiB",
                "verify": "검증",
                "switch": "스위치 메타",
                "reboot": "재부팅",
                "trial": "trial ×3",
                "confirm": "확정",
                "boot": "부팅",
            }[st["name"]]
            if width > 95:
                ax.text(
                    (st["start_ms"] + st["end_ms"]) / 2,
                    0.5,
                    name,
                    ha="center",
                    va="center",
                    fontsize=7.6,
                    color="#3d4452",
                )
        c = sw["counts"]
        parts = [
            f"{CODE_LABEL[x]} {c[x] / n * 100:.1f} %"
            for x in (
                "brick",
                "bootloop",
                "torn_meta",
                "unverified",
                "ok_new",
                "ok_old",
            )
            if c[x]
        ]
        ax.text(
            0,
            1.95,
            "  ·  ".join(parts) + f"   |   위험 창 {sw['danger_pct']:.1f} %",
            fontsize=9.0,
            color=INK,
            ha="left",
            va="center",
        )
        ax.set_yticks([])
        ax.set_ylabel(f"{k}", rotation=0, labelpad=14, fontsize=13, color=INK)
        ax.set_title("", pad=2)
        for s_ in ("top", "right", "left", "bottom"):
            ax.spines[s_].set_visible(False)
    axes[-1].set_xlabel(
        "업데이트 시작 후 전원이 끊긴 지점 (ms) — 4 ms 간격 400지점", fontsize=9.4
    )
    axes[0].legend(
        handles=[
            Patch(facecolor=CODE_COLOR[c], label=CODE_LABEL[c])
            for c in ("ok_new", "ok_old", "unverified", "torn_meta", "brick")
        ],
        fontsize=8.2,
        frameon=False,
        loc="lower center",
        ncol=5,
        bbox_to_anchor=(0.5, 1.30),
    )
    fig.suptitle(
        "같은 업데이트, 끊긴 지점만 바꿨다 — 제자리 덮어쓰기는 창의 42.5 %가 브릭 구간",
        fontsize=12.0,
        color=INK,
        x=0.01,
        ha="left",
        y=0.985,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.955))
    fig.savefig(OUT / "02-cutpoints.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 3. 브라운아웃 타임라인 + 재시도 한도 ─────────────
def chart_timeline() -> None:
    fig, (ax, ax2) = plt.subplots(
        1,
        2,
        figsize=(13.4, 5.6),
        gridspec_kw={"width_ratios": [1.35, 1.0], "wspace": 0.3},
    )
    rows = [
        ("start", "D · 부팅 시작에 기록", BLUE, 2.0),
        ("start_por", "F · 리셋 원인 구분", GREEN, 1.0),
        ("end", "E · 성공 후에만 기록", ORANGE, 0.0),
    ]
    for key, label, color, base in rows:
        ev = SIM["timeline"][key]
        boots = [(e["t"] / 1000, e["counter"]) for e in ev if e["kind"] == "boot"]

        def ypos(c: int) -> float:
            return base + 0.055 * min(c, 4)

        ax.step(
            [b[0] for b in boots],
            [ypos(b[1]) for b in boots],
            where="post",
            color=color,
            lw=1.5,
            alpha=0.9,
        )
        ax.scatter(
            [b[0] for b in boots],
            [ypos(b[1]) for b in boots],
            s=26,
            color=color,
            zorder=3,
        )
        for e in ev:
            t = e["t"] / 1000
            if e["kind"] == "brownout":
                ax.scatter(
                    [t],
                    [ypos(e["counter"])],
                    marker="x",
                    s=24,
                    color=ORANGE,
                    zorder=4,
                    linewidths=1.1,
                )
            elif e["kind"] == "health_fail":
                ax.plot([t, t], [base + 0.02, base + 0.16], color=RED, lw=1.3, zorder=4)
            elif e["kind"] == "rollback":
                ax.scatter([t], [base + 0.02], marker="v", s=60, color=GREEN, zorder=5)
                ax.annotate(
                    f"롤백 {t:.1f}s",
                    xy=(t, base + 0.02),
                    xytext=(t + 0.6, base + 0.45),
                    fontsize=8.0,
                    color=GREEN,
                    arrowprops=dict(arrowstyle="-", color=GREEN, lw=0.7),
                )
            elif e["kind"] == "stuck":
                ax.text(
                    min(t, 27.0),
                    base + 0.42,
                    "30 s 동안 롤백 없음",
                    fontsize=8.2,
                    color=RED,
                )
        ax.axhline(base, color=GRID, lw=0.9, zorder=0)
    ax.set_xlim(-0.6, 30)
    ax.set_ylim(-0.25, 2.75)
    ax.set_yticks([r[3] + 0.16 for r in rows])
    ax.set_yticklabels([r[1] for r in rows], fontsize=8.8)
    ax.set_xlabel(
        "나쁜 이미지를 올린 기기의 시간 (s) — 부팅 도중 20초간 브라운아웃", fontsize=9.0
    )
    ax.set_title(
        "카운터를 언제 기록하나 — 시도 4회째에 롤백 (D·F) vs 영원히 재시도 (E)",
        fontsize=10.2,
        loc="left",
        color=INK,
    )
    ax.legend(
        handles=[
            Line2D([], [], color=BLUE, marker="o", ls="", ms=5, label="부팅 시작"),
            Line2D([], [], color=ORANGE, marker="x", ls="", ms=6, label="브라운아웃"),
            Line2D([], [], color=RED, marker="|", ls="", ms=9, label="건강검진 실패"),
            Line2D([], [], color=GREEN, marker="v", ls="", ms=7, label="롤백"),
        ],
        fontsize=7.8,
        frameon=True,
        framealpha=0.92,
        edgecolor="#dfe3ea",
        loc="center right",
        bbox_to_anchor=(1.0, 0.56),
    )
    style(ax, "x")

    rows_s = SIM["try_limit"]
    lim = [r["limit"] for r in rows_s]
    false_rb = [max(r["false_rollback_pct"], 1e-4) for r in rows_s]
    lat = [r["rollback_latency_ms"] / 1000 for r in rows_s]
    ax2.plot(
        lim, false_rb, marker="o", color=RED, lw=1.8, label="좋은 이미지 거짓 롤백 (%)"
    )
    ax2.set_yscale("log")
    ax2.set_ylabel("거짓 롤백 (%) — log", color=RED, fontsize=9.0)
    ax2.tick_params(axis="y", labelcolor=RED)
    ax2.set_xlabel("trial 시도 한도 (회)", fontsize=9.2)
    ax2.axvspan(2.6, 3.4, color="#eef3fa", zorder=0)
    ax2.text(
        3.0,
        4.2,
        "한도 3\n0.335 %",
        ha="center",
        fontsize=8.0,
        color=BLUE,
        bbox=dict(facecolor="white", edgecolor="#c6d7ee", lw=0.8, pad=2.2),
    )
    ax2b = ax2.twinx()
    ax2b.plot(lim, lat, marker="s", color=BLUE, lw=1.6, ls="--", label="롤백까지 (s)")
    ax2b.set_ylabel("롤백까지 걸리는 시간 (s)", color=BLUE, fontsize=9.0)
    ax2b.tick_params(axis="y", labelcolor=BLUE)
    ax2b.spines["top"].set_visible(False)
    ax2.set_title(
        "한도를 늘리면 거짓 롤백은 줄고, 롤백은 느려진다",
        fontsize=10.2,
        loc="left",
        color=INK,
    )
    style(ax2)
    fig.tight_layout()
    fig.savefig(OUT / "03-timeline.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 4. 실행 터미널 ─────────────
def chart_terminal() -> None:
    def run(cmd: str) -> list[str]:
        return (
            subprocess.run(
                ["/bin/bash", "-lc", cmd], capture_output=True, text=True, cwd=str(ROOT)
            )
            .stdout.rstrip("\n")
            .splitlines()
        )

    out = run(f"{sys.executable} experiments/wireless/day7/sim.py")
    out2 = run(f"{sys.executable} experiments/wireless/day7/gate.py")
    env = run("uname -srm && python3 -V && nproc")
    keep = []
    skip = False
    for ln in out:
        if ln.startswith("[2]") or ln.startswith("[3]") or ln.startswith("saved"):
            skip = True
        if ln.startswith("[4]"):
            skip = False
        if not skip:
            keep.append(ln)
    lines = (
        ["$ uname -srm && python3 -V && nproc"] + env + [""] + keep + [""] + out2[:14]
    )

    wrapped: list[str] = []
    for ln in lines:
        if len(ln) <= 150:
            wrapped.append(ln)
            continue
        cur = ln
        while len(cur) > 150:
            cut = cur.rfind(" · ", 0, 150)
            if cut < 70:
                cut = 150
            wrapped.append(cur[:cut].rstrip())
            cur = "      " + cur[cut:].lstrip(" ·")
        wrapped.append(cur)

    line_h = 0.205
    fig_h = len(wrapped) * line_h + 0.8
    fig = plt.figure(figsize=(12.4, fig_h))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, fig_h)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 100, fig_h, color="#12161d"))
    ax.add_patch(Rectangle((0, fig_h - 0.34), 100, 0.34, color="#1d232c"))
    ax.text(1.2, fig_h - 0.17, "● ● ●", fontsize=7.5, color="#5c6673", va="center")
    ax.text(
        50,
        fig_h - 0.17,
        "wireless-day7 — sim.py · gate.py",
        fontsize=7.5,
        color="#8b95a3",
        ha="center",
        va="center",
    )
    for i, ln in enumerate(wrapped):
        y = fig_h - 0.56 - i * line_h
        color = "#8ff0a4" if ln.startswith("$") else "#d7dee8"
        if ln.startswith("[") or ln.startswith("     G") or ln.startswith("     P"):
            color = "#c9d7f0"
        elif ln.startswith("  ") and ("실패" in ln or "FAIL" in ln):
            color = "#f2a7a0"
        elif "통과" in ln and "FAIL" in ln:
            color = "#e8c8a0"
        if (
            ln.startswith("  ")
            and "FAIL" not in ln
            and "A." in ln
            or ln.startswith("     G. ")
            and "PASS" in ln
        ):
            color = "#a9e0b8"
        ax.text(
            1.2,
            y,
            ln,
            fontsize=6.6,
            color=color,
            family="Noto Sans Mono CJK KR",
            va="center",
        )
    fig.savefig(OUT / "04-terminal.png", dpi=160, facecolor="#12161d")
    plt.close(fig)
    (REP / "terminal.txt").write_text("\n".join(wrapped) + "\n")


# ───────────── 5. 시큐어부트 검증 ─────────────
def chart_secureboot() -> None:
    fig, (ax, ax2) = plt.subplots(
        1,
        2,
        figsize=(13.2, 5.9),
        gridspec_kw={"width_ratios": [1.5, 1.0], "wspace": 0.3},
    )
    fig.subplots_adjust(bottom=0.2, top=0.86, left=0.12, right=0.97)
    attacks = [
        "payload_flip",
        "header_version",
        "truncate",
        "sig_bitflip",
        "cross_device",
        "downgrade",
        "rehash",
    ]
    labels = SEC["params"]["labels"]
    policies = ["P1", "P2", "P3", "P4"]
    pol_names = ["P1 해시만", "P2 +서명", "P3 +기기", "P4 +안티롤백"]
    for i, a in enumerate(attacks):
        for j, p in enumerate(policies):
            acc = SEC["matrix"][p][a]["accepted"]
            ax.add_patch(
                Rectangle(
                    (j + 0.04, i + 0.04),
                    0.92,
                    0.92,
                    facecolor="#f7e6e4" if acc else "#e6f2ea",
                    edgecolor="white",
                    lw=2,
                )
            )
            ax.text(
                j + 0.5,
                i + 0.58,
                "통과" if acc else "차단",
                ha="center",
                va="center",
                fontsize=9.6,
                color=RED if acc else GREEN,
            )
    ax.set_xlim(0, 4)
    ax.set_ylim(len(attacks), -1.05)
    ax.set_xticks([j + 0.5 for j in range(4)])
    ax.set_xticklabels(pol_names, fontsize=8.6)
    ax.set_yticks([i + 0.5 for i in range(len(attacks))])
    ax.set_yticklabels([labels[a] for a in attacks], fontsize=8.8)
    ax.tick_params(length=0)
    for s_ in ax.spines.values():
        s_.set_visible(False)
    ax.set_title(
        "변조·공격 7종을 실제 서명으로 만들어 검증기에 넣었다",
        fontsize=10.4,
        loc="left",
        color=INK,
        pad=10,
    )
    for j, p in enumerate(policies):
        n = SEC["accepted"][p]
        ax.text(
            j + 0.5,
            -0.45,
            f"{n}/7 통과시킴",
            ha="center",
            va="center",
            fontsize=8.8,
            color=RED if n else GREEN,
        )

    t = SEC["timing"]
    ops = [
        ("sha256", "SHA-256\n512 KiB", GREY),
        ("ecdsa_verify", "ECDSA P-256\n검증", BLUE),
        ("rsa2048_verify", "RSA-2048\n검증", ORANGE),
        ("full_chain_p4", "P4 전체 체인\n(해시+서명+기기+SVN)", GREEN),
    ]
    y = np.arange(len(ops))[::-1]
    vals = [t[k]["mean_ms"] for k, _, _ in ops]
    ax2.barh(y, vals, color=[c for _, _, c in ops], height=0.55, edgecolor="white")
    for yi, v, p95 in zip(y, vals, [t[k]["p95_ms"] for k, _, _ in ops]):
        ax2.text(
            v + 0.012,
            yi,
            f"{v:.3f} ms (p95 {p95:.3f})",
            va="center",
            fontsize=8.2,
            color=INK,
        )
    ax2.set_yticks(y)
    ax2.set_yticklabels([lab for _, lab, _ in ops], fontsize=8.4)
    ax2.set_xlim(0, 1.15)
    ax2.set_xlabel(
        "512 KiB 이미지 1회 검증 (ms) — 이 머신에서 300회 평균", fontsize=8.8
    )
    ax2.set_title(
        "검증은 부팅 예산의 0.07 %", fontsize=10.4, loc="left", color=INK, pad=10
    )
    style(ax2, "x")
    fig.text(
        0.51,
        0.055,
        f"부팅·건강검진 예산 900 ms 중 P4 체인 {t['full_chain_p4']['mean_ms']:.2f} ms"
        f" = {t['full_chain_p4']['mean_ms'] / 900 * 100:.2f} %  ·  trial 로 세 번 부팅해도 0.25 % 미만",
        fontsize=8.4,
        color=GREY,
    )
    fig.savefig(OUT / "05-secureboot.png", dpi=160, facecolor="white")
    plt.close(fig)


# ───────────── 6. 게이트 ─────────────
def chart_gate() -> None:
    fig, (ax, ax2) = plt.subplots(
        1,
        2,
        figsize=(13.4, 5.2),
        gridspec_kw={"width_ratios": [1.5, 1.0], "wspace": 0.34},
    )
    av = GATE["availability"]
    keys = ["A", "B", "C", "D", "E", "F", "G"]
    crit = ["G1", "G2", "G3", "G4", "G5"]
    crit_lab = [
        "브릭\n0/2000",
        "나쁜 이미지\n멈춤 0",
        "메타 깨짐\n0/2000",
        "거짓 롤백\n≤ 1 %",
        "간헐 고장\n통과 ≤ 1 %",
    ]
    for i, k in enumerate(keys):
        for j, c in enumerate(crit):
            ok = av[k][c]
            ax.add_patch(
                Rectangle(
                    (j + 0.05, i + 0.05),
                    0.9,
                    0.9,
                    facecolor="#e6f2ea" if ok else "#f7e6e4",
                    edgecolor="white",
                    lw=2,
                )
            )
            ax.text(
                j + 0.5,
                i + 0.55,
                "O" if ok else "X",
                ha="center",
                va="center",
                fontsize=13,
                color=GREEN if ok else RED,
                fontweight="bold",
            )
            ax.text(
                j + 0.5,
                i + 0.22,
                GATE["values"][k][c],
                ha="center",
                va="center",
                fontsize=6.2,
                color="#5d6675",
            )
    ax.set_xlim(0, len(crit))
    ax.set_ylim(len(keys), -1.05)
    ax.set_xticks([j + 0.5 for j in range(len(crit))])
    ax.set_xticklabels(crit_lab, fontsize=7.8)
    ax.set_yticks([i + 0.5 for i in range(len(keys))])
    ax.set_yticklabels(keys, fontsize=11)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.text(
        len(crit) / 2,
        -0.55,
        "가용성 게이트 — A 에서 한 칸씩 고쳐 가며 G 까지",
        ha="center",
        fontsize=9.6,
        color=INK,
    )

    sec = GATE["security"]
    crit2 = ["G6", "G7", "G8"]
    crit2_lab = ["공격 7종\n전부 거부", "다운그레이드\n거부", "검증\n≤ 150 ms"]
    for i, p in enumerate(["P1", "P2", "P3", "P4"]):
        for j, c in enumerate(crit2):
            ok = sec[p][c]
            ax2.add_patch(
                Rectangle(
                    (j + 0.05, i + 0.05),
                    0.9,
                    0.9,
                    facecolor="#e6f2ea" if ok else "#f7e6e4",
                    edgecolor="white",
                    lw=2,
                )
            )
            ax2.text(
                j + 0.5,
                i + 0.5,
                "O" if ok else "X",
                ha="center",
                va="center",
                fontsize=14,
                color=GREEN if ok else RED,
                fontweight="bold",
            )
    ax2.set_xlim(0, len(crit2))
    ax2.set_ylim(4, -1.05)
    ax2.set_xticks([j + 0.5 for j in range(len(crit2))])
    ax2.set_xticklabels(crit2_lab, fontsize=7.6)
    ax2.set_yticks([i + 0.5 for i in range(4)])
    ax2.set_yticklabels(
        ["P1 해시만", "P2 +서명", "P3 +기기", "P4 +안티롤백"], fontsize=8.4
    )
    ax2.tick_params(length=0)
    for s in ax2.spines.values():
        s.set_visible(False)
    ax2.text(len(crit2) / 2, -0.55, "보안 게이트", ha="center", fontsize=9.6, color=INK)

    fig.suptitle(
        "게이트 통과 조합은 하나 — G(trial 3 + 원자 메타 + 리셋 원인 구분) + P4(안티롤백)",
        fontsize=11.6,
        color=INK,
        x=0.01,
        ha="left",
        y=0.98,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(OUT / "06-gate.png", dpi=160, facecolor="white")
    plt.close(fig)


def main() -> None:
    chart_flow()
    chart_cutpoints()
    chart_timeline()
    chart_terminal()
    chart_secureboot()
    chart_gate()
    for p in sorted(OUT.glob("0*.png")):
        print(p.name, p.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
