"""무선 FW QA #32 게이트 — 수준 돌출 인정에 후보 열 자기 시간 산포 조용 조건.

``self_dispersion.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#31 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이 주장한 수치 계약을 함께
확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29) ·
            EB_X_ACDGC(#30) · EB_X_ACDGLR(#31) ·
            EB_X_ACDGLRS(#32 추천 — 자기 시간 산포 조용 조건)
참고 행(합산 제외): EB_X_ACG · EB_X_ACGR · EB_X_ACDGL ·
                    EB_X_ACDGLRS_Q75/Q90/Q99 · EB_X_ACDGLRS_NOOWN ·
                    EB_X_ACDGLRS_BQ90/BQ99 · EB_X_ACDGLRS_NQ/NG ·
                    EB_X_ACDGLRS_B75/B125 · EB_X_ACDGLRS_L90 · EB_X_ACDGLRS_GUARD

    python3 experiments/wireless/day32/gate32.py \\\\
        --from-json reports/wireless-day32/run.json \\\\
        --json reports/wireless-day32/gate.json \\\\
        --txt reports/wireless-day32/gate-run.txt
    python3 experiments/wireless/day32/gate32.py \\\\
        --from-json reports/wireless-day32/run.json --method EB_X_ACDGLRS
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
    from experiments.wireless.day32 import self_dispersion as D32  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import self_dispersion as D32  # type: ignore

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
RECOMMENDED = ("EB_X_ACDGLRS",)  # #32 추천
STANDING = ("EB_X_ACDGLR",)  # #31 추천 — 5/8 유지
NEW_RULES = ("EB_X_ACDGLRS",)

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
        label=D32.METHOD_LABELS[m],
        error=D32.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in D32.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D32.EXTRA_METHODS}
    green = [m for m in D32.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D32.EXTRA_METHODS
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
        total_cells=len(D32.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D32.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D32.METHODS),
        total_iid=len(D32.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D32.METHODS),
        total_nonstationary=len(D32.METHODS) * len(NONSTATIONARY_KEYS),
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
    for row in rep[f"sweeps_{group}"]:
        if row["label"] == label:
            return row
    raise KeyError((group, label))


def _near(x: float, target: float, tol: float) -> bool:
    return abs(float(x) - target) <= tol


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#32 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "운영점: 지도 q95 · 적응 k 2.0 · 수준 q99 · 자기 산포 q95 · "
        "배경 시간 산포 q95 · 배경 수준 1.0 % · 평탄화 0.5",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["level_q"] == "q99"
        and rep["own_q"] == "q95"
        and rep["quiet_q"] == "q95"
        and abs(rep["bg_level"] - 0.010) < 1e-12
        and abs(rep["lv_smooth"] - 0.5) < 1e-12,
        [rep["own_q"], rep["quiet_q"], rep["bg_level"], rep["lv_smooth"]],
    )
    ot = rep["own_thr"]
    add(
        "자기 시간 산포 문턱(지표 셀 분포): 열람 2..7 q75<q95<q99 · "
        "q50 −0.84→−0.22 · q95 0.13→0.84 열람 따라 단조 증가",
        all(
            ot[str(i)]["q75"] < ot[str(i)]["q90"] <= ot[str(i)]["q95"]
            < ot[str(i)]["q99"]
            for i in range(2, len(D32.LOOKS))
        )
        and all(
            ot[str(i)]["q50"] < ot[str(i + 1)]["q50"]
            and ot[str(i)]["q95"] < ot[str(i + 1)]["q95"]
            for i in range(2, len(D32.LOOKS) - 1)
        )
        and _near(ot["2"]["q50"], -0.84, 0.01)
        and _near(ot["7"]["q50"], -0.22, 0.01)
        and _near(ot["2"]["q95"], 0.13, 0.01)
        and _near(ot["7"]["q95"], 0.84, 0.01),
        [
            round(ot["2"]["q95"], 2),
            round(ot["4"]["q95"], 2),
            round(ot["7"]["q95"], 2),
        ],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    fives = [m for m in D32.METHODS if ev["rows"][m]["passed"] == 5]
    add(
        "게이트: 8규칙 35/64칸 · 0/8 GREEN · 5/8 규칙 다섯 "
        "(DS·AC·ACDGC·ACDGLR·ACDGLRS)",
        ev["green_cells"] == 35
        and ev["green"] == []
        and fives
        == ["EB_X_DS", "EB_X_AC", "EB_X_ACDGC", "EB_X_ACDGLR", "EB_X_ACDGLRS"],
        [ev["green_cells"], ev["total_cells"], ev["green"], fives],
    )
    add(
        "i.i.d. 18/24 · 비정상 17/40 · 스탠딩 EB_X_ACDGLR(#31)·EB_X_ACDGC(#30)·"
        "EB_X_AC(#29) 5/8 유지",
        ev["green_iid"] == 18
        and ev["green_nonstationary"] == 17
        and ev["rows"]["EB_X_ACDGLR"]["passed"] == 5
        and ev["rows"]["EB_X_ACDGC"]["passed"] == 5
        and ev["rows"]["EB_X_AC"]["passed"] == 5,
        [ev["green_iid"], ev["green_nonstationary"]],
    )
    r = ev["rows"]["EB_X_ACDGLRS"]
    add(
        "EB_X_ACDGLRS: 5/8 · 빨간 칸 miss 급성·miss 점진·savings",
        r["passed"] == 5
        and r["red"] == ["miss_acute", "miss_ramp", "savings"],
        [r["passed"], r["red"]],
    )
    add(
        "EB_X_ACDGLRS: B1 90.32 % (ACDGLR 88.55 → +1.8 %p · ACDGC 81.79)",
        _near(_pct(rep, "B1", "EB_X_ACDGLRS"), 90.32, 0.05)
        and _pct(rep, "B1", "EB_X_ACDGLRS") > _pct(rep, "B1", "EB_X_ACDGLR") + 1.5
        and _pct(rep, "B1", "EB_X_ACDGLRS") > _pct(rep, "B1", "EB_X_ACDGC"),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGC"), 2),
        ],
    )
    add(
        "EB_X_ACDGLRS: B4 73.42 % (ACDGLR 71.15 → +2.3 %p · ACDGC 61.16)",
        _near(_pct(rep, "B4", "EB_X_ACDGLRS"), 73.42, 0.05)
        and _pct(rep, "B4", "EB_X_ACDGLRS") > _pct(rep, "B4", "EB_X_ACDGLR") + 2.0
        and _pct(rep, "B4", "EB_X_ACDGLRS") > _pct(rep, "B4", "EB_X_ACDGC"),
        [
            round(_pct(rep, "B4", "EB_X_ACDGLRS"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGC"), 2),
        ],
    )
    add(
        "EB_X_ACDGLRS: G1 0.22 · G0 0.00 · G2 1.92 · G3 0.74 · B3w 0.19 · B5 0.16",
        _near(_pct(rep, "G1", "EB_X_ACDGLRS"), 0.22, 0.02)
        and _pct(rep, "G0", "EB_X_ACDGLRS") == 0.0
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS"), 1.92, 0.05)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS"), 0.74, 0.05)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS")["wrong_reason"], 0.19, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS"), 0.16, 0.02),
        [
            round(_pct(rep, "G1", "EB_X_ACDGLRS"), 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS"), 2),
            round(_g(rep, "B3", "EB_X_ACDGLRS")["wrong_reason"], 2),
        ],
    )
    add(
        "EB_X_ACDGLRS 신뢰도: 오탐 0.72 · 검출 42.72 · 정확 71.00 · PPV 98.34 · "
        "절감 3.03 (ACDGLR 1.03/41.57/70.27/97.58/3.08)",
        _near(rel["EB_X_ACDGLRS"]["false_alarm"], 0.72, 0.02)
        and _near(rel["EB_X_ACDGLRS"]["detection"], 42.72, 0.05)
        and _near(rel["EB_X_ACDGLRS"]["accuracy"], 71.00, 0.05)
        and _near(rel["EB_X_ACDGLRS"]["ppv"], 98.34, 0.05)
        and _near(rel["EB_X_ACDGLRS"]["savings"], 3.03, 0.02)
        and _near(rel["EB_X_ACDGLR"]["savings"], 3.08, 0.02),
        [
            round(rel["EB_X_ACDGLRS"]["false_alarm"], 2),
            round(rel["EB_X_ACDGLRS"]["detection"], 2),
            round(rel["EB_X_ACDGLRS"]["savings"], 2),
        ],
    )
    add(
        "G3 누수: ACDGLRS 0.74 vs ACDGLR 2.12 (−1.38 %p) · 자기 조건 없이 배경만 "
        "q0.95 로 올린 NOOWN 2.64 — 자기 조건이 회복",
        _near(_pct(rep, "G3", "EB_X_ACDGLRS"), 0.74, 0.05)
        and _near(_pct(rep, "G3", "EB_X_ACDGLR"), 2.12, 0.05)
        and _pct(rep, "G3", "EB_X_ACDGLR") - _pct(rep, "G3", "EB_X_ACDGLRS") > 1.2
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_NOOWN"), 2.64, 0.05)
        and _pct(rep, "G3", "EB_X_ACDGLRS_NOOWN") > 2.5,
        [
            round(_pct(rep, "G3", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_NOOWN"), 2),
        ],
    )
    # 드리프트 · 버스트 · 램프 스윕
    d30 = _drift(rep, 0.30)
    add(
        "드리프트 σ=0.30: 2.06 (ACDGLR·ACDGC 동일) · σ=0.45 2.94 (세 규칙 동일 — "
        "#30 골격 몫) · σ=0.60 3.14",
        _near(d30["EB_X_ACDGLRS"]["fwer"], 2.06, 0.05)
        and _near(d30["EB_X_ACDGLR"]["fwer"], 2.06, 0.05)
        and _near(d30["EB_X_ACDGC"]["fwer"], 2.06, 0.05)
        and _near(_drift(rep, 0.45)["EB_X_ACDGLRS"]["fwer"], 2.94, 0.05)
        and _near(_drift(rep, 0.45)["EB_X_ACDGLR"]["fwer"], 2.94, 0.05)
        and _near(_drift(rep, 0.45)["EB_X_ACDGC"]["fwer"], 2.94, 0.05)
        and _near(_drift(rep, 0.60)["EB_X_ACDGLRS"]["fwer"], 3.14, 0.05),
        [
            round(d30["EB_X_ACDGLRS"]["fwer"], 2),
            round(_drift(rep, 0.45)["EB_X_ACDGLRS"]["fwer"], 2),
            round(_drift(rep, 0.60)["EB_X_ACDGLRS"]["fwer"], 2),
        ],
    )
    add(
        "버스트 λ=0.30: ACDGLRS 2.69 vs ACDGLR 2.77 · λ=0.45 1.98",
        _near(_burst(rep, 0.30)["EB_X_ACDGLRS"]["fwer"], 2.69, 0.05)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLR"]["fwer"], 2.77, 0.05)
        and _near(_burst(rep, 0.45)["EB_X_ACDGLRS"]["fwer"], 1.98, 0.05),
        [
            round(_burst(rep, 0.30)["EB_X_ACDGLR"]["fwer"], 2),
            round(_burst(rep, 0.30)["EB_X_ACDGLRS"]["fwer"], 2),
        ],
    )
    add(
        "램프 8 %: ACDGLRS 73.54 > ACDGLR 71.43 (+2.11) · 6 % 25.54 vs 24.09",
        _near(_ramp(rep, 8.0)["EB_X_ACDGLRS"]["power_any"], 73.54, 0.05)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLR"]["power_any"], 71.43, 0.05)
        and _ramp(rep, 8.0)["EB_X_ACDGLRS"]["power_any"]
        > _ramp(rep, 8.0)["EB_X_ACDGLR"]["power_any"] + 1.5
        and _near(_ramp(rep, 6.0)["EB_X_ACDGLRS"]["power_any"], 25.54, 0.05),
        [
            round(_ramp(rep, 6.0)["EB_X_ACDGLRS"]["power_any"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLRS"]["power_any"], 2),
        ],
    )
    # 운용점 스윕
    orows = rep["sweeps_own_q"]
    o_b1 = [row["B1"] for row in orows]
    o_g3 = [row["G3"] for row in orows]
    o_lv = [row["G3_lv"] for row in orows]
    add(
        "자기 산포 문턱 스윕(q50→no_own): B1 85.59→90.64 · G3 인정 스트림 "
        "1.71→70.44 · G3 차단률 0.65→2.64 단조 증가 · q95 0.74 통과 · no_own 실패",
        all(a < b for a, b in zip(o_b1, o_b1[1:], strict=False))
        and all(a < b for a, b in zip(o_lv, o_lv[1:], strict=False))
        and all(a <= b for a, b in zip(o_g3, o_g3[1:], strict=False))
        and _near(o_b1[0], 85.59, 0.05)
        and _near(o_b1[3], 90.32, 0.05)
        and _near(o_b1[-1], 90.64, 0.05)
        and _near(o_lv[0], 1.71, 0.05)
        and _near(o_lv[-1], 70.44, 0.05)
        and o_g3[3] <= 2.5
        and o_g3[-1] > 2.5,
        [
            round(o_b1[0], 2),
            round(o_b1[3], 2),
            round(o_b1[-1], 2),
            round(o_lv[0], 2),
            round(o_lv[-1], 2),
            round(o_g3[-1], 2),
        ],
    )
    brows = rep["sweeps_bg_q"]
    b_b1 = [row["B1"] for row in brows]
    b_g2 = [row["G2"] for row in brows]
    add(
        "배경 시간 산포 문턱 스윕(q50→no_bg_time): B1 84.66→96.37 · "
        "G2 1.63→4.41 단조 증가 · q95 G2 1.92 통과 · no_bg_time 4.41 실패",
        all(a < b for a, b in zip(b_b1, b_b1[1:], strict=False))
        and all(a < b for a, b in zip(b_g2, b_g2[1:], strict=False))
        and _near(b_b1[0], 84.66, 0.05)
        and _near(b_b1[3], 90.32, 0.05)
        and _near(b_b1[-1], 96.37, 0.05)
        and _near(b_g2[0], 1.63, 0.05)
        and _near(b_g2[3], 1.92, 0.05)
        and _near(b_g2[-1], 4.41, 0.05)
        and b_g2[3] <= 2.5
        and b_g2[-1] > 2.5,
        [round(v, 2) for v in b_g2],
    )
    grows = rep["sweeps_bg_level"]
    g_g2 = [row["G2"] for row in grows]
    add(
        "배경 수준 문턱 스윕(0.75→no_bg): G2 1.59→1.92→3.33→5.08→6.19 · "
        "1.25 % 가 첫 실패 · no_bg S30 8.93",
        all(a < b for a, b in zip(g_g2, g_g2[1:], strict=False))
        and _near(g_g2[0], 1.59, 0.05)
        and _near(g_g2[2], 3.33, 0.05)
        and g_g2[2] > 2.5
        and _near(grows[-1]["S30"], 8.93, 0.05),
        [round(v, 2) for v in g_g2],
    )
    lrows = rep["sweeps_level_q"]
    add(
        "수준 돌출 문턱 스윕 q90→q999: 8기준 값(B1 90.32 · B4 73.42 · G2 1.92 · "
        "G3 0.74) 다섯 점 모두 동일 — 인정 스트림 G3 만 34.75→9.95",
        all(_near(row["B1"], 90.32, 0.01) for row in lrows)
        and all(_near(row["B4"], 73.42, 0.01) for row in lrows)
        and all(_near(row["G2"], 1.92, 0.01) for row in lrows)
        and all(_near(row["G3"], 0.74, 0.01) for row in lrows)
        and len(lrows) == 5
        and _near(lrows[0]["G3_lv"], 34.75, 0.05)
        and _near(lrows[-1]["G3_lv"], 9.95, 0.05),
        [round(lrows[0]["G3_lv"], 2), round(lrows[-1]["G3_lv"], 2)],
    )
    m_g = _sweep(rep, "mode", "guard")
    m_r = _sweep(rep, "mode", "reset")
    m_n = _sweep(rep, "mode", "reset_no_gate")
    add(
        "모드: 가드 면제만 85.15/62.87 < 경계 되돌리기 90.32/73.42 (B1/B4) · "
        "배경 조건 없이 되돌리면 G2 28.90 · G3 21.17 · S30 16.14",
        _near(m_g["B1"], 85.15, 0.05)
        and _near(m_g["B4"], 62.87, 0.05)
        and _near(m_r["B1"], 90.32, 0.05)
        and _near(m_r["B4"], 73.42, 0.05)
        and _near(m_n["G2"], 28.90, 0.05)
        and _near(m_n["G3"], 21.17, 0.05)
        and _near(m_n["S30"], 16.14, 0.05),
        [
            round(m_g["B1"], 2),
            round(m_r["B1"], 2),
            round(m_n["G2"], 2),
            round(m_n["S30"], 2),
        ],
    )
    # 진단: 원시 → 배경만 → 자기 산포까지
    prof = rep["own_profile"]
    add(
        "자기 산포 진단: G3 원시 98.9 % → 배경만 70.4 % → 자기까지 18.4 % · "
        "G2 70.8→12.8→11.7 · B1 100.0→99.2→97.7 · B4 100.0→92.9→87.2 · "
        "G1 3.3→1.0→0.8",
        _near(prof["G3"]["raw_stream_pct"], 98.9, 0.05)
        and _near(prof["G3"]["bg_stream_pct"], 70.4, 0.05)
        and _near(prof["G3"]["acc_stream_pct"], 18.4, 0.05)
        and _near(prof["G2"]["raw_stream_pct"], 70.8, 0.05)
        and _near(prof["G2"]["bg_stream_pct"], 12.8, 0.05)
        and _near(prof["G2"]["acc_stream_pct"], 11.7, 0.05)
        and _near(prof["B1"]["acc_stream_pct"], 97.7, 0.05)
        and _near(prof["B4"]["acc_stream_pct"], 87.2, 0.05)
        and _near(prof["G1"]["acc_stream_pct"], 0.8, 0.05),
        [
            round(prof["G3"]["bg_stream_pct"], 1),
            round(prof["G3"]["acc_stream_pct"], 1),
            round(prof["B1"]["acc_stream_pct"], 1),
            round(prof["B4"]["acc_stream_pct"], 1),
        ],
    )
    add(
        "열람별 통과: G3 자기까지 0.3→8.9(열람 4)→0.2 % vs 배경만 26.0·41.5·0.4 % · "
        "B1 83.8(열람 6) · B4 79.5(열람 7)",
        _near(prof["G3"]["acc_by_look"]["2"], 0.3, 0.05)
        and _near(prof["G3"]["acc_by_look"]["4"], 8.9, 0.05)
        and _near(prof["G3"]["acc_by_look"]["7"], 0.2, 0.05)
        and _near(prof["G3"]["bg_by_look"]["2"], 26.0, 0.05)
        and _near(prof["G3"]["bg_by_look"]["4"], 41.5, 0.05)
        and _near(prof["B1"]["acc_by_look"]["6"], 83.8, 0.05)
        and _near(prof["B4"]["acc_by_look"]["7"], 79.5, 0.05),
        [
            round(prof["G3"]["acc_by_look"]["2"], 1),
            round(prof["G3"]["acc_by_look"]["4"], 1),
            round(prof["B1"]["acc_by_look"]["6"], 1),
            round(prof["B4"]["acc_by_look"]["7"], 1),
        ],
    )
    # 기준선 · 참고 규칙
    add(
        "EB_X_ACDGLR(#31): 5/8 · B1 88.55 · B4 71.15 · G2 1.79 · G3 2.12 · "
        "B3w 0.82 · 절감 3.08",
        ev["rows"]["EB_X_ACDGLR"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLR"), 88.55, 0.05)
        and _near(_pct(rep, "B4", "EB_X_ACDGLR"), 71.15, 0.05)
        and _near(_pct(rep, "G2", "EB_X_ACDGLR"), 1.79, 0.05)
        and _near(_pct(rep, "G3", "EB_X_ACDGLR"), 2.12, 0.05)
        and _near(_g(rep, "B3", "EB_X_ACDGLR")["wrong_reason"], 0.82, 0.02)
        and _near(rel["EB_X_ACDGLR"]["savings"], 3.08, 0.02),
        [
            ev["rows"]["EB_X_ACDGLR"]["passed"],
            round(_pct(rep, "B1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLR"), 2),
        ],
    )
    add(
        "EB_X_ACDGC(#30): 5/8 · B1 81.79 · B4 61.16 · G2 1.58 · G3 0.65 · "
        "절감 2.25",
        ev["rows"]["EB_X_ACDGC"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGC"), 81.79, 0.05)
        and _near(_pct(rep, "B4", "EB_X_ACDGC"), 61.16, 0.05)
        and _near(_pct(rep, "G2", "EB_X_ACDGC"), 1.58, 0.05)
        and _near(_pct(rep, "G3", "EB_X_ACDGC"), 0.65, 0.05)
        and _near(rel["EB_X_ACDGC"]["savings"], 2.25, 0.02),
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
        "참고 변형: NOOWN·NQ·NG·B125 4/8 · Q75·Q90·Q99·BQ90·BQ99·B75·L90·GUARD "
        "5/8 · Q99 G3 0.98 · BQ99 B1 93.74 · GUARD B1 85.15",
        ev["extra_rows"]["EB_X_ACDGLRS_NOOWN"]["passed"] == 4
        and ev["extra_rows"]["EB_X_ACDGLRS_NQ"]["passed"] == 4
        and ev["extra_rows"]["EB_X_ACDGLRS_NG"]["passed"] == 4
        and ev["extra_rows"]["EB_X_ACDGLRS_B125"]["passed"] == 4
        and ev["extra_rows"]["EB_X_ACDGLRS_Q99"]["passed"] == 5
        and ev["extra_rows"]["EB_X_ACDGLRS_BQ99"]["passed"] == 5
        and ev["extra_rows"]["EB_X_ACDGLRS_GUARD"]["passed"] == 5
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_Q99"), 0.98, 0.05)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_BQ99"), 93.74, 0.05)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_GUARD"), 85.15, 0.05),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS_BQ99"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_Q99"), 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_BQ99"), 2),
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
        "무선 FW QA #32 — 자기 시간 산포 조용 조건 · 수준 돌출 인정 (8×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D32.N_MAX}런 = {D32.N_MAX * D32.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"#32 자기 시간 산포: log φ_time^(m) 문턱 {rep['own_q']}(셀 분포) · "
        f"배경 시간 산포 {rep['quiet_q']}(yt·yc) · "
        f"배경 수준 {100.0 * rep['bg_level']:.1f} % · 수준 돌출 {rep['level_q']} · "
        f"평탄화 {rep['lv_smooth']} · 경계 되돌리기 → 고정 OBF(_HI_FIXED)"
    )
    lo.append("")
    lo.append("기준 (#18~#31 과 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in D32.METHODS:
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
    for m in D32.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<22}"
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
    for m in D32.ALL_METHODS:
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
        + " ".join(f"{m.replace('EB_X_', ''):>12}" for m in D32.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D32.METHODS:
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
    for m in D32.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<20}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "자기 산포 진단 — 원시(수준 문턱만) vs 배경만 vs 자기 산포까지 통과 "
        "스트림 % · 셀 % · 열람별 통과 스트림 %(열람 2..7)"
    )
    for s in rep["scenario_order"]:
        p = rep["own_profile"][s]
        by = " ".join(
            f"{p['acc_by_look'][str(i)]:4.1f}" for i in range(2, len(D32.LOOKS))
        )
        lo.append(
            f"  {s:<4} 원시 {p['raw_stream_pct']:5.1f}% → 배경 "
            f"{p['bg_stream_pct']:5.1f}% → 자기 {p['acc_stream_pct']:5.1f}% "
            f"(셀 {p['acc_cell_pct']:4.2f}%) | {by}"
        )
    lo.append("")
    lo.append("자기 시간 산포 문턱 (지표 셀 분포):")
    ot = rep["own_thr"]
    for i in range(D32.MIN_LOOK, len(D32.LOOKS)):
        t = ot[str(i)]
        lo.append(
            f"  L{i} n={int(t['n']):>3}  q50 {t['q50']:5.2f} · q75 {t['q75']:5.2f} · "
            f"q90 {t['q90']:5.2f} · q95 {t['q95']:5.2f} · q99 {t['q99']:5.2f}"
        )
    lo.append("수준 돌출 문턱 (스트림 최댓값 분위수):")
    lt = rep["level_thr"]
    for i in range(D32.MIN_LOOK, len(D32.LOOKS)):
        t = lt[str(i)]
        lo.append(
            f"  L{i} n={int(t['n']):>3}  q50 {t['q50']:5.2f} · q90 {t['q90']:5.2f} · "
            f"q95 {t['q95']:5.2f} · q99 {t['q99']:5.2f} · q995 {t['q995']:5.2f} · "
            f"q999 {t['q999']:5.2f}"
        )
    lo.append("배경 조용 문턱 (지표 셀 분포):")
    bg = rep["bg_thr"]
    for i in range(D32.MIN_LOOK, len(D32.LOOKS)):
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
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D32.METHODS)
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D32.METHODS)
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in D32.METHODS
            )
        )
    lo.append("")

    def sweep_block(group: str, title: str) -> None:
        lo.append(title)
        for row in rep[f"sweeps_{group}"]:
            lo.append(
                f"  {row['label']:<14} G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · "
                f"G3 {row['G3']:5.2f} · B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
                f"S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f} | "
                f"인정 G3 {row['G3_lv']:5.1f} B1 {row['B1_lv']:5.1f} "
                f"B4 {row['B4_lv']:5.1f}"
            )

    sweep_block("own_q", "운용점 스윕 — 자기 시간 산포 문턱 own_q (배경 q0.95):")
    sweep_block("bg_q", "배경 시간 산포 문턱 bg_q (자기 q0.95):")
    sweep_block("bg_level", "배경 수준 문턱 bg_level (자기 q0.95 · 배경 q0.95):")
    sweep_block("level_q", "수준 돌출 문턱 level_q (자기 q0.95 · 배경 q0.95):")
    sweep_block("mode", "모드 (자기 q0.95 · 배경 q0.95):")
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
        "참고 — #32 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
    )
    lo.append("")
    lo.append("수치 계약 (#32 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D32.METHOD_LABELS[m]}  [{D32.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="self_dispersion.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day32" / "run.json"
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
