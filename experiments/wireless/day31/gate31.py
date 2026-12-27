"""무선 FW QA #31 게이트 — 수준 돌출 통계 결합 · 수준 돌출 열 경계 되돌리기.

``level_standout.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#30 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이 주장한 수치 계약을 함께
확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29) ·
            EB_X_ACG(#29 구 가드 결합) · EB_X_ACDGC(#30 추천) ·
            EB_X_ACDGLR(#31 추천 — 수준 돌출 열 경계 되돌리기)
참고 행(합산 제외): EB_X_ACGR · EB_X_ACDGL · EB_X_ACDGLR_Q50/Q75/Q95 ·
                    EB_X_ACDGLR_B75/B125/B15 · EB_X_ACDGLR_NQ/NB/NG ·
                    EB_X_ACDGLR_L90/L995/L999

    python3 experiments/wireless/day31/gate31.py \\
        --from-json reports/wireless-day31/run.json \\
        --json reports/wireless-day31/gate.json \\
        --txt reports/wireless-day31/gate-run.txt
    python3 experiments/wireless/day31/gate31.py \\
        --from-json reports/wireless-day31/run.json --method EB_X_ACDGLR
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:  # 패키지로 불릴 때
    from experiments.wireless.day31 import level_standout as D31  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import level_standout as D31  # type: ignore

CRITERIA = (
    (
        "alpha_edge",
        "α edge",
        "le",
        2.5,
        "%",
        "iid",
        "G1 경계 빌드 θ=2.0 % (i.i.d.) — 차단률 ≤ 2.5 %",
    ),
    (
        "alpha_norm",
        "α norm",
        "le",
        1.0,
        "%",
        "iid",
        "G0 정상 빌드 0.5 % (i.i.d.) — 차단률 ≤ 1.0 %",
    ),
    (
        "miss_acute",
        "miss 급성",
        "le",
        5.0,
        "%",
        "iid",
        "B1 급성 1개 지표 5 % 회귀 — 미탐률 ≤ 5 %",
    ),
    (
        "alpha_drift",
        "α drift",
        "le",
        2.5,
        "%",
        "nonstationary",
        "G2 경계 아래 1.5 % + 드리프트 σ=0.6 — 차단률 ≤ 2.5 %",
    ),
    (
        "alpha_burst",
        "α burst",
        "le",
        2.5,
        "%",
        "nonstationary",
        "G3 정상 0.5 % + 버스트 λ=0.30 — 차단률 ≤ 2.5 %",
    ),
    (
        "miss_ramp",
        "miss 점진",
        "le",
        10.0,
        "%",
        "nonstationary",
        "B4 점진 회귀 0.5→8 % 램프 — 미탐률 ≤ 10 %",
    ),
    (
        "misattrib",
        "오귀인",
        "le",
        5.0,
        "%",
        "nonstationary",
        "B3 회귀 5 % + 버스트 — 오귀인 비율 ≤ 5 %",
    ),
    (
        "savings",
        "savings",
        "ge",
        20.0,
        "%",
        "nonstationary",
        "9개 시나리오 평균 런 절감 ≥ 20 %",
    ),
)
CRIT_KEYS = [c[0] for c in CRITERIA]
IID_KEYS = [c[0] for c in CRITERIA if c[5] == "iid"]
NONSTATIONARY_KEYS = [c[0] for c in CRITERIA if c[5] == "nonstationary"]
RECOMMENDED = ("EB_X_ACDGLR",)  # #31 추천
STANDING = ("EB_X_ACDGC",)  # #30 추천 — 5/8 유지
NEW_RULES = ("EB_X_ACDGLR",)

SCN_SHORT = {
    "G0": "정상 0.5 %",
    "G1": "경계 2.0 %",
    "G2": "1.5 % + 드리프트",
    "G3": "0.5 % + 버스트",
    "B1": "급성 1개 5 %",
    "B2": "회귀 + 드리프트",
    "B3": "회귀 + 버스트",
    "B4": "점진 회귀 0.5→8 %",
    "B5": "급성 3개 5 %",
}


def _g(rep: dict, scn: str, m: str) -> dict:
    return rep["grid"][scn]["methods"][m]


def metrics_for(rep: dict, m: str) -> dict:
    """한 규칙의 여덟 기준 측정값."""
    return dict(
        alpha_edge=_g(rep, "G1", m)["p_block"],
        alpha_norm=_g(rep, "G0", m)["p_block"],
        miss_acute=_g(rep, "B1", m)["miss_pct"],
        alpha_drift=_g(rep, "G2", m)["p_block"],
        alpha_burst=_g(rep, "G3", m)["p_block"],
        miss_ramp=_g(rep, "B4", m)["miss_pct"],
        misattrib=_g(rep, "B3", m)["wrong_reason"],
        savings=rep["reliability"][m]["savings"],
    )


def _score_row(rep: dict, m: str) -> dict:
    met = metrics_for(rep, m)
    checks = []
    for key, short, direction, limit, unit, group, desc in CRITERIA:
        raw = met[key]
        disp = round(raw, 1)
        ok = (disp <= limit + 1e-9) if direction == "le" else (disp >= limit - 1e-9)
        checks.append(
            dict(
                key=key,
                label=short,
                direction=direction,
                limit=limit,
                unit=unit,
                group=group,
                desc=desc,
                value=disp,
                raw=round(raw, 3),
                ok=bool(ok),
            )
        )
    return dict(
        method=m,
        label=D31.METHOD_LABELS[m],
        error=D31.METHOD_ERROR[m],
        metrics=met,
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=[c["key"] for c in checks if not c["ok"]],
        iid_passed=sum(1 for c in checks if c["ok"] and c["group"] == "iid"),
        nonstationary_passed=sum(
            1 for c in checks if c["ok"] and c["group"] == "nonstationary"
        ),
    )


def evaluate(rep: dict) -> dict:
    rows = {m: _score_row(rep, m) for m in D31.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D31.EXTRA_METHODS}
    green = [m for m in D31.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D31.EXTRA_METHODS
        if extra_rows[m]["passed"] == extra_rows[m]["total"]
    ]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=lim, unit=u, group=gr, desc=desc)
            for k, sh, d, lim, u, gr, desc in CRITERIA
        ],
        rows=rows,
        extra_rows=extra_rows,
        green=green,
        extra_green=extra_green,
        total_cells=len(D31.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D31.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D31.METHODS),
        total_iid=len(D31.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D31.METHODS),
        total_nonstationary=len(D31.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return float(g["p_block"] if rep["grid"][scn]["good"] else g["power_any"])


def _drift(rep: dict, sigma: float) -> dict:
    for row in rep["drift_sweep"]:
        if abs(float(row["sigma"]) - sigma) < 1e-9:
            return row["methods"]
    raise KeyError(sigma)


def _burst(rep: dict, rate: float) -> dict:
    for row in rep["burst_sweep"]:
        if abs(float(row["rate"]) - rate) < 1e-9:
            return row["methods"]
    raise KeyError(rate)


def _ramp(rep: dict, p_end: float) -> dict:
    for row in rep["ramp_sweep"]:
        if abs(float(row["p_end_pct"]) - p_end) < 1e-9:
            return row["methods"]
    raise KeyError(p_end)


def _sweep(rep: dict, group: str, label: str) -> dict:
    for row in rep["level_sweeps"][group]:
        if row["label"] == label:
            return row
    raise KeyError((group, label))


def _near(x: float, target: float, tol: float) -> bool:
    return abs(float(x) - target) <= tol


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#31 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
    out: list[tuple[str, bool, object]] = []

    def add(label: str, ok: bool, value: object) -> None:
        out.append((label, bool(ok), value))

    try:
        _contracts_body(rep, add)
    except (KeyError, TypeError, StopIteration) as exc:
        out.append(("run.json 필수 키", False, type(exc).__name__))
    return out


def _contracts_body(rep: dict, add) -> None:  # type: ignore[no-untyped-def]
    add(
        "reps 30,000 · seed 20261223",
        rep["reps"] >= 30000 and rep["seed_base"] == 20261223,
        [rep["reps"], rep["seed_base"]],
    )
    add(
        "운영점: 지도 q95 · 적응 k 2.0 · 스크린 excl q0.75 · 열별 z² q0.95 · "
        "수준 q99 · 배경 시간 산포 q0.90 · 배경 수준 1.0 % · 평탄화 0.5",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["level_q"] == "q99"
        and rep["quiet_q"] == "q90"
        and abs(rep["bg_level"] - 0.010) < 1e-12
        and abs(rep["lv_smooth"] - 0.5) < 1e-12,
        [rep["level_q"], rep["quiet_q"], rep["bg_level"], rep["lv_smooth"]],
    )
    lt = rep["level_thr"]
    add(
        "수준 돌출 문턱(스트림 최댓값 분위수): 열람 2..7 q50<q99<q999 · "
        "q99 5.06→3.71 열람 따라 단조 감소",
        all(
            lt[str(i)]["q50"] < lt[str(i)]["q90"] <= lt[str(i)]["q95"]
            <= lt[str(i)]["q99"] <= lt[str(i)]["q995"] <= lt[str(i)]["q999"]
            for i in range(2, len(D31.LOOKS))
        )
        and all(
            lt[str(i)]["q99"] > lt[str(i + 1)]["q99"]
            for i in range(2, len(D31.LOOKS) - 1)
        )
        and _near(lt["2"]["q99"], 5.06, 0.01)
        and _near(lt["7"]["q99"], 3.71, 0.01),
        [round(lt["2"]["q99"], 2), round(lt["4"]["q99"], 2), round(lt["7"]["q99"], 2)],
    )
    bg = rep["bg_thr"]
    add(
        "배경 시간 산포 문턱 yt_q0.90: −0.27→0.22 열람 따라 단조 증가 · "
        "yc_q0.90: −27.63(열람 2 바닥) → −0.93 → −1.71 단조 감소",
        all(
            bg[str(i)]["yt_q90"] < bg[str(i + 1)]["yt_q90"]
            for i in range(2, len(D31.LOOKS) - 1)
        )
        and all(
            bg[str(i)]["yc_q90"] > bg[str(i + 1)]["yc_q90"]
            for i in range(3, len(D31.LOOKS) - 1)
        )
        and _near(bg["2"]["yc_q90"], -27.63, 0.01)
        and _near(bg["2"]["yt_q90"], -0.27, 0.01)
        and _near(bg["7"]["yt_q90"], 0.22, 0.01),
        [round(bg["2"]["yt_q90"], 2), round(bg["7"]["yt_q90"], 2)],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    fives = [m for m in D31.METHODS if ev["rows"][m]["passed"] == 5]
    add(
        "게이트: 8규칙 35/64칸 · 0/8 GREEN · 5/8 규칙 다섯 "
        "(DS·AC·ACG·ACDGC·ACDGLR)",
        ev["green_cells"] == 35
        and ev["green"] == []
        and fives
        == ["EB_X_DS", "EB_X_AC", "EB_X_ACG", "EB_X_ACDGC", "EB_X_ACDGLR"],
        [ev["green_cells"], ev["total_cells"], ev["green"], fives],
    )
    add(
        "i.i.d. 18/24 · 비정상 17/40 · 스탠딩 EB_X_ACDGC 5/8 유지 · "
        "EB_X_AC 5/8 유지",
        ev["green_iid"] == 18
        and ev["green_nonstationary"] == 17
        and ev["rows"]["EB_X_ACDGC"]["passed"] == 5
        and ev["rows"]["EB_X_AC"]["passed"] == 5,
        [ev["green_iid"], ev["green_nonstationary"]],
    )
    r = ev["rows"]["EB_X_ACDGLR"]
    add(
        "EB_X_ACDGLR: 5/8 · 빨간 칸 miss 급성·miss 점진·savings",
        r["passed"] == 5
        and r["red"] == ["miss_acute", "miss_ramp", "savings"],
        [r["passed"], r["red"]],
    )
    add(
        "EB_X_ACDGLR: B1 88.55 % (EB_X_ACDGC 81.79 → +6.8 %p · EB_X_AC 86.06 초과)",
        _near(_pct(rep, "B1", "EB_X_ACDGLR"), 88.55, 0.1)
        and _pct(rep, "B1", "EB_X_ACDGLR") > _pct(rep, "B1", "EB_X_ACDGC") + 5.0
        and _pct(rep, "B1", "EB_X_ACDGLR") > _pct(rep, "B1", "EB_X_AC"),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGC"), 2),
            round(_pct(rep, "B1", "EB_X_AC"), 2),
        ],
    )
    add(
        "EB_X_ACDGLR: B4 71.15 % (EB_X_ACDGC 61.16 → +10.0 %p · EB_X_AC 63.08 초과)",
        _near(_pct(rep, "B4", "EB_X_ACDGLR"), 71.15, 0.1)
        and _pct(rep, "B4", "EB_X_ACDGLR") > _pct(rep, "B4", "EB_X_ACDGC") + 9.0
        and _pct(rep, "B4", "EB_X_ACDGLR") > _pct(rep, "B4", "EB_X_AC"),
        [
            round(_pct(rep, "B4", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGC"), 2),
            round(_pct(rep, "B4", "EB_X_AC"), 2),
        ],
    )
    add(
        "EB_X_ACDGLR: G1 0.22 · G0 0.00 · G2 1.79 · G3 2.12 (전부 ≤ 한계) · "
        "B3w 0.82 · B5 0.13",
        _near(_pct(rep, "G1", "EB_X_ACDGLR"), 0.22, 0.02)
        and _pct(rep, "G0", "EB_X_ACDGLR") == 0.0
        and _near(_pct(rep, "G2", "EB_X_ACDGLR"), 1.79, 0.1)
        and _near(_pct(rep, "G3", "EB_X_ACDGLR"), 2.12, 0.1)
        and _near(_g(rep, "B3", "EB_X_ACDGLR")["wrong_reason"], 0.82, 0.05)
        and _near(_pct(rep, "B5", "EB_X_ACDGLR"), 0.13, 0.05),
        [
            round(_pct(rep, "G1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "G2", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLR"), 2),
            round(_g(rep, "B3", "EB_X_ACDGLR")["wrong_reason"], 2),
        ],
    )
    add(
        "EB_X_ACDGLR 신뢰도: 오탐 1.03 · 검출 41.57 · 정확 70.27 · PPV 97.58 · "
        "절감 3.08 (ACDGC 0.61/36.66/68.02/98.36/2.25)",
        _near(rel["EB_X_ACDGLR"]["false_alarm"], 1.03, 0.05)
        and _near(rel["EB_X_ACDGLR"]["detection"], 41.57, 0.1)
        and _near(rel["EB_X_ACDGLR"]["accuracy"], 70.27, 0.1)
        and _near(rel["EB_X_ACDGLR"]["ppv"], 97.58, 0.1)
        and _near(rel["EB_X_ACDGLR"]["savings"], 3.08, 0.05)
        and _near(rel["EB_X_ACDGC"]["savings"], 2.25, 0.05),
        [
            round(rel["EB_X_ACDGLR"]["false_alarm"], 2),
            round(rel["EB_X_ACDGLR"]["detection"], 2),
            round(rel["EB_X_ACDGLR"]["savings"], 2),
        ],
    )
    # 드리프트 · 버스트 · 램프 스윕
    d30 = _drift(rep, 0.30)
    add(
        "드리프트 σ=0.30: ACDGLR 2.06 = ACDGC 2.06 ≤ 2.5 (σ=0.45 2.94 · σ=0.60 3.13)",
        _near(d30["EB_X_ACDGLR"]["fwer"], 2.06, 0.05)
        and _near(d30["EB_X_ACDGC"]["fwer"], 2.06, 0.05)
        and _near(_drift(rep, 0.45)["EB_X_ACDGLR"]["fwer"], 2.94, 0.05)
        and _near(_drift(rep, 0.60)["EB_X_ACDGLR"]["fwer"], 3.13, 0.05),
        [
            round(d30["EB_X_ACDGC"]["fwer"], 2),
            round(d30["EB_X_ACDGLR"]["fwer"], 2),
            round(_drift(rep, 0.60)["EB_X_ACDGLR"]["fwer"], 2),
        ],
    )
    add(
        "버스트 λ=0.30: ACDGLR 2.77 vs ACDGC 2.69 (+0.08) · λ=0.45 2.06",
        _near(_burst(rep, 0.30)["EB_X_ACDGLR"]["fwer"], 2.77, 0.05)
        and _near(_burst(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2.69, 0.05)
        and _near(_burst(rep, 0.45)["EB_X_ACDGLR"]["fwer"], 2.06, 0.05),
        [
            round(_burst(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2),
            round(_burst(rep, 0.30)["EB_X_ACDGLR"]["fwer"], 2),
        ],
    )
    add(
        "램프 8 %: ACDGLR 71.43 > ACDGC 61.43 (+10.0) · 6 % 24.09 vs 16.29",
        _near(_ramp(rep, 8.0)["EB_X_ACDGLR"]["power_any"], 71.43, 0.1)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGC"]["power_any"], 61.43, 0.1)
        and _ramp(rep, 8.0)["EB_X_ACDGLR"]["power_any"]
        > _ramp(rep, 8.0)["EB_X_ACDGC"]["power_any"] + 9.0
        and _near(_ramp(rep, 6.0)["EB_X_ACDGLR"]["power_any"], 24.09, 0.1),
        [
            round(_ramp(rep, 6.0)["EB_X_ACDGC"]["power_any"], 2),
            round(_ramp(rep, 6.0)["EB_X_ACDGLR"]["power_any"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLR"]["power_any"], 2),
        ],
    )
    # 운용점 스윕
    qrows = rep["level_sweeps"]["quiet_q"]
    q_b1 = [row["B1"] for row in qrows]
    q_g2 = [row["G2"] for row in qrows]
    add(
        "배경 시간 산포 문턱 스윕(q50→no_quiet): B1 84.77→96.88 단조 증가 · "
        "G2 1.64→4.67 단조 증가 · q90 1.79 통과 · no_quiet 4.67 실패",
        all(a < b for a, b in zip(q_b1, q_b1[1:], strict=False))
        and all(a < b for a, b in zip(q_g2, q_g2[1:], strict=False))
        and q_g2[2] <= 2.5
        and q_g2[-1] > 2.5,
        [
            round(q_b1[0], 2),
            round(q_b1[2], 2),
            round(q_b1[-1], 2),
            round(q_g2[2], 2),
            round(q_g2[-1], 2),
        ],
    )
    brows = rep["level_sweeps"]["bg_level"]
    b_g2 = [row["G2"] for row in brows]
    add(
        "배경 수준 문턱 스윕(0.75→no_bg): G2 1.58→1.79→2.61→3.70→4.39 · "
        "1.25 % 가 첫 실패 · no_bg S30 6.89",
        all(a < b for a, b in zip(b_g2, b_g2[1:], strict=False))
        and _near(b_g2[0], 1.58, 0.05)
        and _near(b_g2[2], 2.61, 0.05)
        and b_g2[2] > 2.5
        and _near(brows[-1]["S30"], 6.89, 0.05),
        [round(v, 2) for v in b_g2],
    )
    lrows = rep["level_sweeps"]["level_q"]
    add(
        "수준 돌출 문턱 스윕 q90→q999: B1 88.55 · B4 71.15 · G2 1.79 다섯 점 모두 동일"
        " (배경 조용 조건이 발동을 결정)",
        all(_near(row["B1"], 88.55, 0.01) for row in lrows)
        and all(_near(row["G2"], 1.79, 0.01) for row in lrows)
        and len(lrows) == 5,
        [round(lrows[0]["B1"], 2), round(lrows[-1]["B1"], 2)],
    )
    m_g = _sweep(rep, "mode", "guard")
    m_r = _sweep(rep, "mode", "reset")
    m_n = _sweep(rep, "mode", "reset_no_gate")
    add(
        "모드: 가드 면제만 84.85/62.70 < 경계 되돌리기 88.55/71.15 (B1/B4) · "
        "배경 조건 없이 되돌리면 G2 30.59 · S30 16.47",
        _near(m_g["B1"], 84.85, 0.05)
        and _near(m_g["B4"], 62.70, 0.05)
        and _near(m_r["B1"], 88.55, 0.05)
        and _near(m_r["B4"], 71.15, 0.05)
        and _near(m_n["G2"], 30.59, 0.05)
        and _near(m_n["S30"], 16.47, 0.05),
        [
            round(m_g["B1"], 2),
            round(m_r["B1"], 2),
            round(m_n["G2"], 2),
            round(m_n["S30"], 2),
        ],
    )
    # 진단: 수준 돌출 · 배경 조용 통과율
    prof = rep["level_profile"]
    add(
        "수준 돌출 진단: 원시 B1 100.0 % · G2 70.8 % · G3 98.9 % → "
        "배경 조용 통과 B1 98.3 % · G2 10.9 % · G3 66.2 % · B4 87.6 % · G1 1.0 %",
        _near(prof["B1"]["raw_stream_pct"], 100.0, 0.1)
        and _near(prof["G2"]["raw_stream_pct"], 70.8, 0.1)
        and _near(prof["G3"]["raw_stream_pct"], 98.9, 0.1)
        and _near(prof["B1"]["acc_stream_pct"], 98.3, 0.1)
        and _near(prof["G2"]["acc_stream_pct"], 10.9, 0.1)
        and _near(prof["G3"]["acc_stream_pct"], 66.2, 0.1)
        and _near(prof["B4"]["acc_stream_pct"], 87.6, 0.1)
        and _near(prof["G1"]["acc_stream_pct"], 1.0, 0.1),
        [
            round(prof["B1"]["acc_stream_pct"], 1),
            round(prof["G2"]["acc_stream_pct"], 1),
            round(prof["G3"]["acc_stream_pct"], 1),
        ],
    )
    add(
        "열람별 통과율: B1 4.9→33.1→63.2→81.7(열람 5)→79.8→78.0 % · "
        "B4 0.0/0.1/4.6/9.7/46.8/78.2 % · G3 24.6→0.2 %",
        _near(prof["B1"]["acc_by_look"]["5"], 81.7, 0.1)
        and _near(prof["B1"]["acc_by_look"]["2"], 4.9, 0.1)
        and _near(prof["B4"]["acc_by_look"]["6"], 46.8, 0.1)
        and _near(prof["G3"]["acc_by_look"]["2"], 24.6, 0.1)
        and _near(prof["G3"]["acc_by_look"]["7"], 0.2, 0.1),
        [
            round(prof["B1"]["acc_by_look"]["5"], 1),
            round(prof["B4"]["acc_by_look"]["6"], 1),
            round(prof["G3"]["acc_by_look"]["2"], 1),
        ],
    )
    # 기준선 · 참고 규칙
    add(
        "EB_X_ACDGC(#30): 5/8 · B1 81.79 · B4 61.16 · σ=0.30 2.06 · B3w 0.18 · "
        "절감 2.25",
        ev["rows"]["EB_X_ACDGC"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGC"), 81.79, 0.05)
        and _near(_pct(rep, "B4", "EB_X_ACDGC"), 61.16, 0.05)
        and _near(_drift(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2.06, 0.05)
        and _near(_g(rep, "B3", "EB_X_ACDGC")["wrong_reason"], 0.18, 0.02)
        and _near(rel["EB_X_ACDGC"]["savings"], 2.25, 0.05),
        [
            ev["rows"]["EB_X_ACDGC"]["passed"],
            round(_pct(rep, "B1", "EB_X_ACDGC"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGC"), 2),
        ],
    )
    add(
        "EB_X_ACDGL(가드 면제만): 5/8 · B1 84.85 · B4 62.70 · G2 1.61 · G3 0.67",
        ev["extra_rows"]["EB_X_ACDGL"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGL"), 84.85, 0.05)
        and _near(_pct(rep, "B4", "EB_X_ACDGL"), 62.70, 0.05)
        and _near(_pct(rep, "G2", "EB_X_ACDGL"), 1.61, 0.05)
        and _near(_pct(rep, "G3", "EB_X_ACDGL"), 0.67, 0.05),
        [
            ev["extra_rows"]["EB_X_ACDGL"]["passed"],
            round(_pct(rep, "B1", "EB_X_ACDGL"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGL"), 2),
        ],
    )
    add(
        "참고 문턱 변형: Q75·Q95(4/8) · B75 5/8 · B125·B15 3/8 · NG 3/8 · "
        "L90/L995/L999 5/8",
        ev["extra_rows"]["EB_X_ACDGLR_Q75"]["passed"] == 5
        and ev["extra_rows"]["EB_X_ACDGLR_Q95"]["passed"] == 4
        and ev["extra_rows"]["EB_X_ACDGLR_B75"]["passed"] == 5
        and ev["extra_rows"]["EB_X_ACDGLR_B125"]["passed"] == 3
        and ev["extra_rows"]["EB_X_ACDGLR_NG"]["passed"] == 3
        and ev["extra_rows"]["EB_X_ACDGLR_L90"]["passed"] == 5,
        [
            ev["extra_rows"]["EB_X_ACDGLR_Q95"]["passed"],
            ev["extra_rows"]["EB_X_ACDGLR_B125"]["passed"],
            ev["extra_rows"]["EB_X_ACDGLR_NG"]["passed"],
        ],
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    extra = ev["extra_rows"]
    env = rep["env"]
    lo = []
    lo.append(
        "무선 FW QA #31 — 수준 돌출 통계 결합 · 수준 돌출 열 경계 되돌리기 (8×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D31.N_MAX}런 = {D31.N_MAX * D31.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"#31 수준 돌출: L_m 문턱 {rep['level_q']}(스트림 최댓값) · "
        f"배경 시간 산포 {rep['quiet_q']}(yt·yc) · "
        f"배경 수준 {100.0 * rep['bg_level']:.1f} % · "
        f"평탄화 {rep['lv_smooth']} · 경계 되돌리기 → 고정 OBF(_HI_FIXED)"
    )
    lo.append("")
    lo.append("기준 (#18~#30 과 동일 — i.i.d. 3 + 비정상 5):")
    for i, crit in enumerate(CRITERIA, 1):
        lo.append(f"  {i}. [{crit[0]:<11}] ({crit[5]:<13}) {crit[6]}")
    lo.append("")
    head = (
        "방법             "
        + " ".join(f"{i:>11}" for i in range(1, len(CRITERIA) + 1))
        + "   점수  (iid / 비정상)"
    )
    lo.append(head)
    lo.append("                 " + " ".join(f"{c[1]:>11}" for c in CRITERIA))
    lo.append("-" * (len(head) + 18))
    for m in D31.METHODS:
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<16}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("  " + "-" * (len(head) + 10) + "  (참고 행 — 합산 제외)")
    for m in D31.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<20}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("")
    lo.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"8규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D31.ALL_METHODS:
        row = rows.get(m) or extra.get(m)
        tag = "" if m in rows else " (참고)"
        if not row["red"]:
            lo.append(f"  {m}{tag}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {_fmt(c['value'], c['unit'])} "
                        f"(기준 {cond}{_fmt(c['limit'], c['unit'])})"
                    )
            lo.append(
                f"  {m}{tag}: {row['passed']}/{row['total']} — " + " · ".join(desc)
            )
    lo.append("")
    lo.append(
        "9개 릴리스 회귀 시나리오 — 정상=차단률(오탐) · "
        "불량=회귀 지표 검출력 · 평균 런:"
    )
    lo.append(
        "  시나리오                 구분  "
        + " ".join(f"{m[:11]:>12}" for m in D31.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D31.METHODS:
            g = _g(rep, s, m)
            if good:
                cells.append(f"{g['p_block']:>5.1f}% {g['mean_runs']:>4.0f}")
            else:
                cells.append(f"{g['power_any']:>5.1f}% {g['mean_runs']:>4.0f}")
        lo.append(
            f"  {s} {SCN_SHORT[s]:<20} {'정상' if good else '불량'}  " + " ".join(cells)
        )
    lo.append("")
    lo.append(
        "대표 지표 — B3(회귀+버스트) 오귀인률 · FDR · 정상 4·불량 5 통합 판정 신뢰도:"
    )
    lo.append(
        "  방법            B3 오귀인  B3 FDR  통합 오탐  검출력  정확도   PPV   절감"
    )
    for m in D31.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<18}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "수준 돌출 진단 — 원시(수준 문턱만) vs 배경 조용 통과 스트림 % · "
        "셀 % · 열람별 통과 스트림 %(열람 2..7)"
    )
    for s in rep["scenario_order"]:
        p = rep["level_profile"][s]
        by = " ".join(
            f"{p['acc_by_look'][str(i)]:4.1f}" for i in range(2, len(D31.LOOKS))
        )
        lo.append(
            f"  {s:<4} 원시 {p['raw_stream_pct']:5.1f}% → "
            f"통과 {p['acc_stream_pct']:5.1f}% "
            f"(셀 {p['acc_cell_pct']:4.2f}%) | {by}"
        )
    lo.append("")
    lo.append("열람별 수준 돌출 문턱 (스트림 최댓값 분위수):")
    lt = rep["level_thr"]
    for i in range(D31.MIN_LOOK, len(D31.LOOKS)):
        t = lt[str(i)]
        lo.append(
            f"  L{i} n={int(t['n']):>3}  q50 {t['q50']:5.2f} · q90 {t['q90']:5.2f} · "
            f"q95 {t['q95']:5.2f} · q99 {t['q99']:5.2f} · q995 {t['q995']:5.2f} · "
            f"q999 {t['q999']:5.2f}"
        )
    lo.append("배경 조용 문턱 (지표 셀 분포):")
    bg = rep["bg_thr"]
    for i in range(D31.MIN_LOOK, len(D31.LOOKS)):
        t = bg[str(i)]
        lo.append(
            f"  L{i} n={int(t['n']):>3}  yt q50 {t['yt_q50']:5.2f} · "
            f"q90 {t['yt_q90']:5.2f} · q95 {t['yt_q95']:5.2f} | "
            f"yc q90 {t['yc_q90']:6.2f} · q95 {t['yc_q95']:6.2f}"
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D31.METHODS)
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D31.METHODS)
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in D31.METHODS
            )
        )
    lo.append("")
    lo.append("운용점 스윕 — 배경 시간 산포 문턱 quiet_q (수준 q99 · 배경 1.0 %):")
    for row in rep["level_sweeps"]["quiet_q"]:
        lo.append(
            f"  {row['label']:<14} B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
            f"G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · S30 {row['S30']:5.2f} · "
            f"S45 {row['S45']:5.2f}"
        )
    lo.append("배경 수준 문턱 bg_level (quiet q0.90 · 수준 q99):")
    for row in rep["level_sweeps"]["bg_level"]:
        lo.append(
            f"  {row['label']:<14} B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
            f"G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · S30 {row['S30']:5.2f} · "
            f"S45 {row['S45']:5.2f}"
        )
    lo.append("수준 돌출 문턱 level_q (quiet q0.90 · 배경 1.0 %):")
    for row in rep["level_sweeps"]["level_q"]:
        lo.append(
            f"  {row['label']:<14} B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
            f"G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · S30 {row['S30']:5.2f} · "
            f"S45 {row['S45']:5.2f}"
        )
    lo.append("모드 (quiet q0.90 · 배경 1.0 % · 수준 q99):")
    for row in rep["level_sweeps"]["mode"]:
        lo.append(
            f"  {row['label']:<14} B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
            f"G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · S30 {row['S30']:5.2f} · "
            f"S45 {row['S45']:5.2f}"
        )
    lo.append("")
    rec = RECOMMENDED[0]
    r = rows[rec]
    verdict = (
        f"{rec} 가 8/8 GREEN"
        if r["passed"] == r["total"]
        else f"{rec} {r['passed']}/{r['total']} — 빨간 칸: " + " · ".join(r["red"])
    )
    lo.append(f"추천 판정: {verdict}")
    st = STANDING[0]
    rs = rows[st]
    lo.append(
        f"스탠딩 {st}: {rs['passed']}/{rs['total']} — 빨간 칸: " + " · ".join(rs["red"])
    )
    lo.append(
        "참고 — #31 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in (
                "EB_X_ACGR",
                "EB_X_ACDGL",
                "EB_X_ACDGLR_Q50",
                "EB_X_ACDGLR_Q75",
                "EB_X_ACDGLR_Q95",
                "EB_X_ACDGLR_B75",
                "EB_X_ACDGLR_B125",
                "EB_X_ACDGLR_NQ",
                "EB_X_ACDGLR_NG",
                "EB_X_ACDGLR_L90",
            )
        )
    )
    lo.append("")
    lo.append("수치 계약 (#31 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D31.METHOD_LABELS[m]}  [{D31.METHOD_ERROR[m]}]")
    for c in row["checks"]:
        cond = "≤" if c["direction"] == "le" else "≥"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<10} ({c['group']:<13}) "
            f"{_fmt(c['value'], c['unit']):>8}  "
            f"({cond}{_fmt(c['limit'], c['unit'])})  {c['desc']}"
        )
    print(f"  {row['passed']}/{row['total']}  red={row['red']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--from-json", default=None, help="level_standout.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day31" / "run.json"
    )
    rep = json.loads(p.read_text(encoding="utf-8"))
    ev = evaluate(rep)
    text = render_text(ev, rep)
    print(text, end="")
    if args.method:
        print()
        _method_detail(ev, rep, args.method)
    if args.txt:
        q = Path(args.txt)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(text, encoding="utf-8")
        print("wrote", q)
    ck = contracts(rep)
    if args.json:
        q = Path(args.json)
        q.parent.mkdir(parents=True, exist_ok=True)
        slim = dict(
            criteria=ev["criteria"],
            green=ev["green"],
            extra_green=ev["extra_green"],
            total_cells=ev["total_cells"],
            green_cells=ev["green_cells"],
            green_iid=ev["green_iid"],
            total_iid=ev["total_iid"],
            green_nonstationary=ev["green_nonstationary"],
            total_nonstationary=ev["total_nonstationary"],
            reps=rep["reps"],
            seed_base=rep["seed_base"],
            env=rep["env"],
            rows={
                m: {k: v for k, v in row.items() if k != "metrics"}
                for m, row in ev["rows"].items()
            },
            extra_rows={
                m: {k: v for k, v in row.items() if k != "metrics"}
                for m, row in ev["extra_rows"].items()
            },
            contracts=[dict(label=lbl, ok=bool(ok), value=val) for lbl, ok, val in ck],
            contracts_passed=sum(1 for _, ok, _ in ck if ok),
            contracts_total=len(ck),
        )
        q.write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", q)

    ok = all(ok for _, ok, _ in ck)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
