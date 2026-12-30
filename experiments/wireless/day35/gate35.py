"""무선 FW QA #35 게이트 — 중앙값 로버스트 배경 산포 + 이른 열람 앵커.

``robust_early.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#33 의 여덟 기준을 열 규칙으로 채점하고, 이번 편이 주장한 수치 계약을 함께
확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 12개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29) ·
            EB_X_ACDGC(#30) · EB_X_ACDGLR(#31) · EB_X_ACDGLRS(#32) ·
            EB_X_ACDGLRS_AR(#33) · EB_X_ACDGLRS_AR_RA(#34 7/8) ·
            EB_X_ACDGLRS_AR_RA_RM(#35 추천 — 중앙값 로버스트 배경 산포 +
            배경 수준 0.75 %) ·
            EB_X_ACDGLRS_AR_RA_RM_EA(#35 이른 앵커 후보)
참고 행(합산 제외): RM_YC · RM_TRIM2 · RM_BG100 · RM_Q95 · RM_Q995 ·
                    RM_EA_NOPERSIST · RM_EA_U4 · RM_EA_KD15 · RM_EA_KD2

    python3 experiments/wireless/day34/gate34.py \\
        --from-json reports/wireless-day35/run.json \\
        --json reports/wireless-day35/gate.json \\
        --txt reports/wireless-day35/gate-run.txt
    python3 experiments/wireless/day34/gate34.py \\
        --from-json reports/wireless-day35/run.json --method EB_X_ACDGLRS_AR_RA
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
    from experiments.wireless.day35 import robust_early as D35  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import robust_early as D35  # type: ignore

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
RECOMMENDED = ("EB_X_ACDGLRS_AR_RA_RM",)  # #35 추천
STANDING = ("EB_X_ACDGLRS_AR_RA",)  # #34 7/8 — 유지
NEW_RULES = ("EB_X_ACDGLRS_AR_RA_RM", "EB_X_ACDGLRS_AR_RA_RM_EA")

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
        label=D35.METHOD_LABELS[m],
        error=D35.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in D35.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D35.EXTRA_METHODS}
    green = [m for m in D35.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D35.EXTRA_METHODS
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
        total_cells=len(D35.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D35.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D35.METHODS),
        total_iid=len(D35.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D35.METHODS),
        total_nonstationary=len(D35.METHODS) * len(NONSTATIONARY_KEYS),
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


def _anc(rep: dict, rate: str, rho_idx: int) -> list[int]:
    return [int(x) for x in rep["anchor_tables"][rate][rho_idx]]


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#34 가 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
    out: list[tuple[str, bool, object]] = []

    def add(label: str, ok: bool, value: object) -> None:
        out.append((label, bool(ok), value))

    try:
        _contracts_body(rep, add)
    except (KeyError, TypeError, StopIteration) as exc:
        out.append(("run.json 필수 키", False, type(exc).__name__))
    return out


def _cal(rep: dict, rate: str, look: str, stat: str, label: str) -> float:
    return float(rep["rate_cal"][rate][look][stat][label])


def _gv(rep: dict, scn: str, m: str, key: str) -> float:
    return float(_g(rep, scn, m)[key])


def _rc(rep: dict, rate: str, look: str, stat: str, label: str) -> float:
    return float(rep["rob_cal"][rate][look][stat][label])


def _contracts_body(rep: dict, add) -> None:  # type: ignore[no-untyped-def]
    add(
        "reps 30,000 · seed 20261223 · 배경 비율 격자 4개 × 8,000 스트림"
        "(시드 20261290) · 중앙값 범위 both · 문턱 q99 · 배경 수준 문턱 0.75 % · "
        "이른 곡선 poc@0.5 % 열람 ≤6 · 지속 조건 켬",
        rep["reps"] >= 30000
        and rep["seed_base"] == 20261223
        and rep["rate_reps"] == 8000
        and rep["rate_seed"] == 20261290
        and [round(float(x), 4) for x in rep["rate_grid"]]
        == [0.005, 0.010, 0.015, 0.020]
        and rep["rm_scope"] == "both"
        and rep["rm_quiet_q"] == "q99"
        and abs(float(rep["rm_bg_level"]) - 0.0075) < 1e-12
        and abs(float(rep["early_rate"]) - 0.005) < 1e-12
        and rep["early_curve"] == "poc"
        and rep["early_until"] == 6
        and rep["early_need_prev"] is True,
        [rep["rm_scope"], rep["rm_bg_level"], rep["early_curve"], rep["early_until"]],
    )
    add(
        "운영점 상속: 지도 q95 · 적응 k 2.0 · 수준 q99 · 자기 산포 q95 · "
        "배경 시간 산포 q99 · 앵커 게이트 0.6 % · 앵커 격자 로그 최근접 · "
        "앵커 시작 열람 2 · 앵커 ρ_x · "
        "앵커 경계표 #34 OBF 그대로",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["ra_lv_q"] == "q99"
        and rep["ar_own_q"] == "q95"
        and rep["ar_quiet_q"] == "q99"
        and rep["rate_scheme"] == "nearest_log"
        and abs(rep["bg_level"] - 0.010) < 1e-12
        and abs(rep["ra_bg_max"] - 0.006) < 1e-12
        and rep["ra_scheme"] == "nearest_log"
        and rep["ra_look_from"] == 2
        and rep["ra_rho"] == "x"
        and rep["anchor_curve"] == "obf"
        and abs(rep["anchor_level"] - rep["level"]) < 1e-12
        and abs(rep["lv_smooth"] - 0.5) < 1e-12
        and [round(float(x), 4) for x in rep["anchor_rates"]]
        == [0.005, 0.010, 0.015, 0.020],
        [rep["ra_bg_max"], rep["ra_lv_q"], rep["rm_bg_level"]],
    )
    add(
        "이른 앵커 경계표(0.5 % 격자, Pocock): ρ=0 [3, 4, 4, 5, 5, 6, 9, 12] · "
        "ρ 최상단 44 행 [4, 6, 7, 11, 14, 18, 30, 53] · Kim–DeMets 1.5 ρ=0 "
        "[4, 4, 5, 5, 6, 7, 9, 12] · Kim–DeMets 2.0 ρ=0 [4, 5, 5, 6, 6, 7, 9, 11]",
        rep["early_tables"]["poc"][0] == [3, 4, 4, 5, 5, 6, 9, 12]
        and rep["early_tables"]["poc"][44] == [4, 6, 7, 11, 14, 18, 30, 53]
        and rep["early_tables"]["kd1.5"][0] == [4, 4, 5, 5, 6, 7, 9, 12]
        and rep["early_tables"]["kd2"][0] == [4, 5, 5, 6, 6, 7, 9, 11]
        and all(
            rep["early_tables"]["poc"][0][i] < rep["anchor_tables"]["0.005"][0][i]
            for i in (3, 4, 5)
        )
        and rep["anchor_tables"]["0.005"][0] == [8, 9, 11, 13, 13, 12, 11, 11],
        [rep["early_tables"]["poc"][0], rep["anchor_tables"]["0.005"][0]],
    )
    add(
        "중앙값 보정표: 0.5 % 열람 6 교차 yc_med q99 0.698 · 시간 yt_med q99 −0.022 · "
        "절사2 yc_t2 q99 0.765 · 1.5 % 열람 6 yc_med q99 0.845 · "
        "#34 rate_cal 그대로(0.5 % 열람 6 yc q99 0.096)",
        _near(_rc(rep, "0.0050", "6", "yc_med", "q99"), 0.698, 0.01)
        and _near(_rc(rep, "0.0050", "6", "yt_med", "q99"), -0.022, 0.01)
        and _near(_rc(rep, "0.0050", "6", "yc_t2", "q99"), 0.765, 0.01)
        and _near(_rc(rep, "0.0150", "6", "yc_med", "q99"), 0.845, 0.01)
        and _near(_cal(rep, "0.005", "6", "yc", "q99"), 0.096, 0.01),
        [
            round(_rc(rep, "0.0050", "6", "yc_med", "q99"), 3),
            round(_cal(rep, "0.005", "6", "yc", "q99"), 3),
        ],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    rows = ev["rows"]
    ex = ev["extra_rows"]
    add(
        "#34 스탠딩 EB_X_ACDGLRS_AR_RA 수치 그대로 (G1 0.22 · G0 0.23 · "
        "G2 2.44 · G3 1.12 · B1 98.51 · B4 94.93 · B3w 0.29 · B5 4.17 · 절감 10.20)",
        _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR_RA"), 0.22, 0.01)
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA"), 0.23, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA"), 2.44, 0.01)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA"), 1.12, 0.01)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA"), 98.51, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA"), 94.93, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR_RA")["wrong_reason"], 0.29, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA"), 4.17, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA"]["savings"], 10.20, 0.02),
        [
            round(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA"), 2),
            round(rel["EB_X_ACDGLRS_AR_RA"]["savings"], 2),
        ],
    )
    sevens = [m for m in D35.METHODS if rows[m]["passed"] == 7]
    sixes = [m for m in D35.METHODS if rows[m]["passed"] == 6]
    fives = [m for m in D35.METHODS if rows[m]["passed"] == 5]
    add(
        "게이트: 12규칙 62/96칸 · 0/12 GREEN · 7/8 셋(RA · RM · RM_EA) · "
        "6/8 하나(AR) · 5/8 다섯(DS·AC·ACDGC·ACDGLR·ACDGLRS) · i.i.d. 30/36 · "
        "비정상 32/60",
        ev["green_cells"] == 62
        and ev["green"] == []
        and sevens
        == ["EB_X_ACDGLRS_AR_RA", "EB_X_ACDGLRS_AR_RA_RM", "EB_X_ACDGLRS_AR_RA_RM_EA"]
        and sixes == ["EB_X_ACDGLRS_AR"]
        and fives
        == ["EB_X_DS", "EB_X_AC", "EB_X_ACDGC", "EB_X_ACDGLR", "EB_X_ACDGLRS"]
        and ev["green_iid"] == 30
        and ev["green_nonstationary"] == 32,
        [ev["green_cells"], ev["total_cells"], sevens],
    )
    r = rows["EB_X_ACDGLRS_AR_RA_RM"]
    add(
        "RM: 7/8 — 빨간 칸은 savings 하나 · G1 0.22 · G0 0.23 · G2 1.75 · G3 1.17 · "
        "B1 98.63(miss 1.37) · B4 95.28(miss 4.72) · B3w 0.33 · savings 12.34",
        r["passed"] == 7
        and r["red"] == ["savings"]
        and _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM"), 0.22, 0.01)
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM"), 0.23, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 1.75, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM"), 1.17, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM"), 98.63, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM"), 95.28, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM")["wrong_reason"], 0.33, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM"]["savings"], 12.34, 0.02),
        [r["passed"], r["red"], round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 2)],
    )
    add(
        "B5 검출 4.17 → 89.50 % (+85.33 %p) · 평균 런 741.3 → 593.8 · "
        "수준 돌출 인정 76.6 → "
        "97.0 % · 앵커 69.8 → 93.1 %",
        _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA"), 4.17, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM"), 89.50, 0.02)
        and _near(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM")["mean_runs"], 593.8, 0.5)
        and _near(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 741.3, 0.5)
        and _near(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA")["level_stream_pct"], 76.6, 0.05)
        and _near(
            _gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM", "level_stream_pct"), 97.0, 0.05
        )
        and _near(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA")["anchor_stream_pct"], 69.8, 0.05)
        and _near(
            _gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM", "anchor_stream_pct"), 93.1, 0.05
        ),
        [
            round(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM"), 2),
            round(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM")["mean_runs"], 1),
        ],
    )
    add(
        "G2 여유 0.06 → 0.75 %p (2.44 → 1.75) · G2 앵커 작동 11.6 → 11.3 % · "
        "G2 수준 돌출 인정 18.6 → 11.6 %",
        _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA"), 2.44, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 1.75, 0.02)
        and _near(
            _gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM", "anchor_stream_pct"), 11.3, 0.05
        )
        and _near(
            _gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM", "level_stream_pct"), 11.6, 0.05
        )
        and _near(_g(rep, "G2", "EB_X_ACDGLRS_AR_RA")["level_stream_pct"], 18.6, 0.05),
        [
            round(2.5 - _pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 2),
        ],
    )
    add(
        "배경 수준 문턱 1.0 %(#34)면 중앙값 로버스트는 G2 3.65 로 빨간불(BG100 6/8 · "
        "B5 96.15 · 절감 13.54) — 0.75 % 가 G2 를 지킨다",
        ex["EB_X_ACDGLRS_AR_RA_RM_BG100"]["passed"] == 6
        and ex["EB_X_ACDGLRS_AR_RA_RM_BG100"]["red"] == ["alpha_drift", "savings"]
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_BG100"), 3.65, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_BG100"), 96.15, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_BG100"]["savings"], 13.54, 0.02),
        [round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_BG100"), 2)],
    )
    re = rows["EB_X_ACDGLRS_AR_RA_RM_EA"]
    add(
        "RM_EA 이른 앵커: 7/8 빨간 칸은 savings 하나(18.23) · "
        "G2 실값 2.53(표시 2.5 한계선) · "
        "G3 2.22 · B1 98.77 · B4 95.21 · B3w 0.75 · 절감 +5.89 %p · "
        "이른 앵커 스트림 B1 64.2 % · B5 65.1 %",
        re["passed"] == 7
        and re["red"] == ["savings"]
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA"), 2.53, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_EA"), 2.22, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_EA"), 98.77, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_EA"), 95.21, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM_EA")["wrong_reason"], 0.75, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_EA"]["savings"], 18.23, 0.02)
        and _near(
            _gv(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_EA", "early_stream_pct"), 64.2, 0.05
        )
        and _near(
            _gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_EA", "early_stream_pct"), 65.1, 0.05
        )
        and _near(_g(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_EA")["mean_runs"], 322.7, 0.5)
        and _near(_g(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_EA")["mean_runs"], 461.7, 0.5),
        [
            round(rel["EB_X_ACDGLRS_AR_RA_RM_EA"]["savings"], 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA"), 2),
        ],
    )
    add(
        "지속 조건 없음(NOPERSIST): 절감 25.14 지만 G2 4.89 · G3 7.25 빨간불(6/8) · "
        "이른 앵커 스트림 B1 94.5 % · "
        "G2 이른 앵커 11.3 % → 지속 조건이 G2 이른 앵커를 1.3 % 로",
        ex["EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"]["passed"] == 6
        and ex["EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"]["red"]
        == ["alpha_drift", "alpha_burst"]
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"), 4.89, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"), 7.25, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"]["savings"], 25.14, 0.02)
        and _near(
            _g(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST")["early_stream_pct"],
            94.5,
            0.05,
        )
        and _near(
            _gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA", "early_stream_pct"), 1.3, 0.05
        )
        and _near(
            _g(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST")["early_stream_pct"],
            11.3,
            0.05,
        ),
        [round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"), 2)],
    )
    add(
        "참고 행: RM_YC 7/8(B5 89.41 · G3 0.98) · RM_TRIM2 7/8(B5 85.68 · G2 1.71) · "
        "RM_Q95 7/8(B5 76.46 · B4 91.33) · RM_Q995 7/8(B5 92.79 · B4 96.10) · "
        "EA_U4 7/8(절감 17.26) · KD15 7/8(절감 17.60) · KD2 7/8(절감 17.28)",
        ex["EB_X_ACDGLRS_AR_RA_RM_YC"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_TRIM2"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_Q95"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_Q995"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_EA_U4"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_EA_KD15"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_EA_KD2"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_Q995"]["savings"], 12.43, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_EA_KD15"]["savings"], 17.60, 0.02),
        [
            ex["EB_X_ACDGLRS_AR_RA_RM_Q995"]["passed"],
            ex["EB_X_ACDGLRS_AR_RA_RM_TRIM2"]["passed"],
        ],
    )
    add(
        "스윕: 범위 off B5 3.99 → both 89.50 · 게이트 0.5 % B1 91.03 · B4 78.58 · "
        "B5 23.38 · "
        "이른 열람 ≤3 G2 2.12 · G3 1.27 · 이른 곡선 KD2 G2 2.23 · G3 1.68 · "
        "로버스트 q995 B5 92.79",
        _near(_sweep(rep, "robust_scope", "scope_off")["B5"], 3.99, 0.05)
        and _near(_sweep(rep, "robust_scope", "scope_both")["B5"], 89.50, 0.05)
        and _near(_sweep(rep, "gate", "bg_050")["B1"], 91.03, 0.05)
        and _near(_sweep(rep, "gate", "bg_050")["B4"], 78.58, 0.05)
        and _near(_sweep(rep, "gate", "bg_050")["B5"], 23.38, 0.05)
        and _near(_sweep(rep, "early_until", "until_3")["G2"], 2.12, 0.03)
        and _near(_sweep(rep, "early_until", "until_3")["G3"], 1.27, 0.03)
        and _near(_sweep(rep, "early_curve", "curve_kd2")["G2"], 2.23, 0.03)
        and _near(_sweep(rep, "early_curve", "curve_kd2")["G3"], 1.68, 0.03)
        and _near(_sweep(rep, "robust_q", "rq_q995")["B5"], 92.79, 0.05),
        [
            _sweep(rep, "robust_scope", "scope_off")["B5"],
            _sweep(rep, "gate", "bg_075")["B5"],
        ],
    )
    add(
        "드리프트 σ0.30 2.06 = #34 · 버스트 λ0.30 2.69 = #34 · 램프 검출 8 % 95.38"
        "(#34 95.00) · 12 % 99.06(98.70)",
        _near(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM"]["fwer"], 2.06, 0.02)
        and _near(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2.06, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM"]["fwer"], 2.69, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2.69, 0.02)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA_RM"]["power_any"], 95.38, 0.03)
        and _near(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR_RA_RM"]["power_any"], 99.06, 0.03),
        [
            round(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM"]["fwer"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA_RM"]["power_any"], 2),
        ],
    )
    add(
        "진단(RM_EA): B5 판정 열람 분포(3/4/5/6/7) "
        "13.5/19.3/1.9/36.3/80.4 %(생존 기준) · "
        ""
        ""
        ""
        ""
        ""
        ""
        ""
        ""
        ""
        ""
        "B1 이른 앵커 열람 3/4/6 7.8/24.9/43.1 % · G2 이른 앵커 1.3 % · "
        "B5 배경 비율 중앙값(열람 7) 0.52 %",
        _near(rep["robust_profile"]["B5"]["stop_by_look"]["3"], 13.5, 0.1)
        and _near(rep["robust_profile"]["B5"]["stop_by_look"]["6"], 36.3, 0.1)
        and _near(rep["robust_profile"]["B5"]["early_by_look"]["3"], 15.3, 0.1)
        and _near(rep["robust_profile"]["B5"]["early_by_look"]["4"], 24.9, 0.1)
        and _near(rep["robust_profile"]["B1"]["early_by_look"]["3"], 7.8, 0.1)
        and _near(rep["robust_profile"]["B1"]["early_by_look"]["4"], 24.9, 0.1)
        and _near(rep["robust_profile"]["G2"]["early_stream_pct"], 1.3, 0.05)
        and _near(rep["robust_profile"]["B5"]["bg_median_pct"]["7"], 0.52, 0.01),
        [
            round(rep["robust_profile"]["B5"]["early_by_look"]["3"], 1),
            round(rep["robust_profile"]["G2"]["early_stream_pct"], 1),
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
        "무선 FW QA #35 — 중앙값 로버스트 배경 산포 + 이른 열람 앵커 (12×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D35.N_MAX}런 = {D35.N_MAX * D35.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"#33 배경 비율 격자 {rep['rate_grid']} × {rep['rate_reps']:,} 스트림"
        f"(시드 {rep['rate_seed']}) · #34 앵커 경계표 비율 {rep['anchor_rates']} · "
        f"앵커 게이트 {100.0 * rep['ra_bg_max']:.1f} % · "
        f"격자 수준 z {rep['ra_lv_q']} · "
        f"앵커 격자 {rep['ra_scheme']} · 시작 열람 {rep['ra_look_from']} · "
        f"앵커 ρ {rep['ra_rho']}"
    )
    lo.append("")
    lo.append("기준 (#18~#33 과 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in D35.METHODS:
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
    for m in D35.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<26}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("")
    lo.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"12규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D35.ALL_METHODS:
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
        + " ".join(f"{m.replace('EB_X_', ''):>14}" for m in D35.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D35.METHODS:
            g = _g(rep, s, m)
            if good:
                cells.append(f"{g['p_block']:>6.1f}% {g['mean_runs']:>4.0f}")
            else:
                cells.append(f"{g['power_any']:>6.1f}% {g['mean_runs']:>4.0f}")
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
    for m in D35.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<22}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append("이른 앵커 경계표 (0.5 % 격자, 곡선별 ρ=0 · ρ 최상단 44 행 · 열람 2..7):")
    for cv in D35.EARLY_CURVES:
        for k in (0, 44):
            lo.append(f"  {cv:<6} ρ[{k:>2}]  {rep['early_tables'][cv][k]}")
    lo.append("")
    lo.append(
        "로버스트 진단 — 시나리오별 수준 돌출 인정·앵커·이른 앵커 스트림 % · "
        "판정 열람 분포(2..7) · 열람별 이른 앵커 %(2..7)"
    )
    for s in D35.PROFILE_SCENARIOS:
        p = rep["robust_profile"][s]
        st = " ".join(f"{p['stop_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8))
        ea = " ".join(
            f"{p['early_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8)
        )
        lo.append(
            f"  {s:<3} 앵커 {p['anchor_stream_pct']:5.1f}% · "
            f"이른 {p['early_stream_pct']:5.1f}% · "
            f"원시 {p['raw_stream_pct']:5.1f}% · 수준 {p['lv_stream_pct']:5.1f}% "
            f"· 판정 {p['stop_pct']:6.2f}% · 평균 런 {p['mean_runs']:5.1f} "
            f"| 판정 열람 {st} | 이른 열람 {ea} "
            f"| 배경 중앙 열람7 {p['bg_median_pct']['7']:.2f}%"
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + " ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D35.METHODS)
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + " ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D35.METHODS)
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + " ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in D35.METHODS
            )
        )
    lo.append("")

    def sweep_block2(group: str, title: str) -> None:
        lo.append(title)
        for row in rep[f"sweeps_{group}"]:
            lo.append(
                f"  {row['label']:<16} G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · "
                f"G3 {row['G3']:5.2f} · B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
                f"B5 {row['B5']:5.2f} · S30 {row['S30']:5.2f} · "
                f"S45 {row['S45']:5.2f} | "
                f"앵커 G2 {row['G2_anc']:5.1f} 이른 G2 {row['G2_ear']:5.1f} "
                f"B1 {row['B1_ear']:5.1f}"
            )

    sweep_block2("early_curve", "운용점 스윕 — 이른 앵커 곡선(0.5 % 격자):")
    sweep_block2("early_until", "이른 앵커 적용 마지막 열람:")
    sweep_block2("robust_q", "로버스트 산포 문턱 분위수:")
    sweep_block2(
        "robust_scope", "로버스트 범위(끔 · 절사2 · 교차 중앙값 · 시간+교차 중앙값):"
    )
    sweep_block2("gate", "배경 수준 문턱(수준 돌출 인정의 bg_level):")
    sweep_block2("early_gate", "이른 앵커 지속 조건:")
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
        "참고 — #35 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
    )
    lo.append("")
    lo.append("수치 계약 (#35 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D35.METHOD_LABELS[m]}  [{D35.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="rate_anchored.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day34" / "run.json"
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
