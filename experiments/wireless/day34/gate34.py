"""무선 FW QA #34 게이트 — 배경 비율에 맞춘 경계표(비율 앵커 경계).

``rate_anchored.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#33 의 여덟 기준을 열 규칙으로 채점하고, 이번 편이 주장한 수치 계약을 함께
확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 10개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29) ·
            EB_X_ACDGC(#30) · EB_X_ACDGLR(#31) · EB_X_ACDGLRS(#32) ·
            EB_X_ACDGLRS_AR(#33) · EB_X_ACDGLRS_AR_RA(#34 추천 — 비율 앵커 경계)
참고 행(합산 제외): EB_X_ACDGLRS_AR_RA_BG50/BG75/BG100/NOBG/CEIL/FLOOR/LVQ95/
                    LVQ995/FROM4/FROM5/NORHO/MARGIN/OWNQ90/NOOWN

    python3 experiments/wireless/day34/gate34.py \\
        --from-json reports/wireless-day34/run.json \\
        --json reports/wireless-day34/gate.json \\
        --txt reports/wireless-day34/gate-run.txt
    python3 experiments/wireless/day34/gate34.py \\
        --from-json reports/wireless-day34/run.json --method EB_X_ACDGLRS_AR_RA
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
    from experiments.wireless.day34 import rate_anchored as D34  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import rate_anchored as D34  # type: ignore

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
RECOMMENDED = ("EB_X_ACDGLRS_AR_RA",)  # #34 추천
STANDING = ("EB_X_ACDGLRS_AR",)  # #33 추천 — 6/8 유지
NEW_RULES = ("EB_X_ACDGLRS_AR_RA",)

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
        label=D34.METHOD_LABELS[m],
        error=D34.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in D34.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D34.EXTRA_METHODS}
    green = [m for m in D34.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D34.EXTRA_METHODS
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
        total_cells=len(D34.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D34.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D34.METHODS),
        total_iid=len(D34.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D34.METHODS),
        total_nonstationary=len(D34.METHODS) * len(NONSTATIONARY_KEYS),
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


def _contracts_body(rep: dict, add) -> None:  # type: ignore[no-untyped-def]
    add(
        "reps 30,000 · seed 20261223 · 배경 비율 격자 4개 × 8,000 스트림 · "
        "시드 20261290 · 앵커 경계표 비율 4벌",
        rep["reps"] >= 30000
        and rep["seed_base"] == 20261223
        and rep["rate_reps"] == 8000
        and rep["rate_seed"] == 20261290
        and [round(float(x), 4) for x in rep["rate_grid"]]
        == [0.005, 0.010, 0.015, 0.020]
        and [round(float(x), 4) for x in rep["anchor_rates"]]
        == [0.005, 0.010, 0.015, 0.020],
        [rep["reps"], rep["rate_reps"], rep["anchor_rates"]],
    )
    add(
        "운영점: 지도 q95 · 적응 k 2.0 · 수준 q99(격자 적응) · 자기 산포 q95 · "
        "배경 시간 산포 q99(적응) · 배경 수준 1.0 % · 앵커 게이트 0.6 % · "
        "앵커 격자 로그 최근접 · 앵커 시작 열람 2 · 앵커 ρ_x",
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
        and abs(rep["lv_smooth"] - 0.5) < 1e-12,
        [rep["ra_bg_max"], rep["ra_lv_q"], rep["ra_rho"], rep["ra_look_from"]],
    )
    add(
        "경계표 정체성: 2.0 % 벌이 #18~#33 의 _HI_OBF 와 정확히 같다 · ρ=0 행 = "
        "_HI_FIXED [10,12,16,20,21,20,22,28]",
        _anc(rep, "0.020", 0) == [int(x) for x in D34._HI_FIXED]
        and all(
            _anc(rep, "0.020", k) == [int(x) for x in D34._HI_OBF[k]]
            for k in (0, 5, 10, 20, 30, 44)
        ),
        [_anc(rep, "0.020", 0), _anc(rep, "0.020", 44)],
    )
    add(
        "비율 앵커 경계표 ρ=0: 0.5 % [8,9,11,13,13,12,11,11] · "
        "1.0 % [9,11,13,16,16,15,15,18] · "
        "1.5 % [9,12,14,19,19,18,19,23] · 2.0 % [10,12,16,20,21,20,22,28]",
        _anc(rep, "0.005", 0) == [8, 9, 11, 13, 13, 12, 11, 11]
        and _anc(rep, "0.010", 0) == [9, 11, 13, 16, 16, 15, 15, 18]
        and _anc(rep, "0.015", 0) == [9, 12, 14, 19, 19, 18, 19, 23]
        and _anc(rep, "0.020", 0) == [10, 12, 16, 20, 21, 20, 22, 28],
        [_anc(rep, "0.005", 0), _anc(rep, "0.015", 0)],
    )
    add(
        "열람 7 경계가 비율 따라 2.5배: 0.5 % 11 · 1.0 % 18 · 1.5 % 23 · 2.0 % 28 "
        "(ρ=0) · 열람 6 11 vs 22 · 열람 5 12 vs 20 · 열람 4 13 vs 21 — 단조 증가",
        _anc(rep, "0.005", 0)[7] == 11
        and _anc(rep, "0.010", 0)[7] == 18
        and _anc(rep, "0.015", 0)[7] == 23
        and _anc(rep, "0.020", 0)[7] == 28
        and _anc(rep, "0.005", 0)[6] == 11
        and _anc(rep, "0.020", 0)[6] == 22
        and _anc(rep, "0.005", 0)[5] == 12
        and _anc(rep, "0.020", 0)[5] == 20
        and _anc(rep, "0.005", 0)[4] == 13
        and _anc(rep, "0.020", 0)[4] == 21
        and all(
            _anc(rep, r1, 0)[7] < _anc(rep, r2, 0)[7]
            for r1, r2 in (("0.005", "0.010"), ("0.010", "0.015"), ("0.015", "0.020"))
        ),
        [_anc(rep, "0.005", 0)[7], _anc(rep, "0.020", 0)[7]],
    )
    add(
        "ρ 가 커지면 앵커 경계도 넓어진다 — ρ 최상단(0.016) 행 열람 7: 0.5 % 52 · "
        "2.0 % 84 · 0.5 % ρ=10 행 열람 3 14 = ρ=0 13+1 · 열람 7 12 = 11+1",
        _anc(rep, "0.005", 44)[7] == 52
        and _anc(rep, "0.020", 44)[7] == 84
        and _anc(rep, "0.005", 10)[3] == 14
        and _anc(rep, "0.005", 10)[7] == 12
        and _anc(rep, "0.005", 0)[3] == 13
        and _anc(rep, "0.005", 0)[7] == 11,
        [_anc(rep, "0.005", 44)[7], _anc(rep, "0.020", 44)[7]],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    eights = [m for m in D34.METHODS if ev["rows"][m]["passed"] == 8]
    sevens = [m for m in D34.METHODS if ev["rows"][m]["passed"] == 7]
    fives = [m for m in D34.METHODS if ev["rows"][m]["passed"] == 5]
    add(
        "게이트: 10규칙 48/80칸 · 0/10 GREEN · 7/8 규칙 하나(EB_X_ACDGLRS_AR_RA) · "
        "6/8 규칙 하나(EB_X_ACDGLRS_AR) · 5/8 규칙 다섯(DS·AC·ACDGC·ACDGLR·ACDGLRS)",
        ev["green_cells"] == 48
        and ev["green"] == []
        and eights == []
        and sevens == ["EB_X_ACDGLRS_AR_RA"]
        and ev["rows"]["EB_X_ACDGLRS_AR"]["passed"] == 6
        and fives
        == ["EB_X_DS", "EB_X_AC", "EB_X_ACDGC", "EB_X_ACDGLR", "EB_X_ACDGLRS"],
        [ev["green_cells"], ev["total_cells"], sevens, fives],
    )
    add(
        "i.i.d. 24/30 · 비정상 24/50 · #33 스탠딩 EB_X_ACDGLRS_AR 수치 그대로 "
        "(G1 0.22 · G0 0.00 · G2 2.39 · G3 0.94 · B1 95.15 · B4 79.78 · B3w 0.23 · "
        "절감 3.54)",
        ev["green_iid"] == 24
        and ev["green_nonstationary"] == 24
        and _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR"), 0.22, 0.01)
        and _pct(rep, "G0", "EB_X_ACDGLRS_AR") == 0.0
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR"), 2.39, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR"), 0.94, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 95.15, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR"), 79.78, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR")["wrong_reason"], 0.23, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR"]["savings"], 3.54, 0.02),
        [
            ev["green_iid"],
            ev["green_nonstationary"],
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 2),
        ],
    )
    r = ev["rows"]["EB_X_ACDGLRS_AR_RA"]
    add(
        "EB_X_ACDGLRS_AR_RA: 7/8 — 시리즈 첫 7/8 · 빨간 칸은 savings 하나",
        r["passed"] == 7 and r["red"] == ["savings"],
        [r["passed"], r["red"]],
    )
    add(
        "RA miss 급성 1.49 % (B1 98.51) — #33 4.85 % (95.15) 에서 −3.36 %p",
        _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA"), 98.51, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 95.15, 0.02)
        and _pct(rep, "B1", "EB_X_ACDGLRS_AR_RA")
        - _pct(rep, "B1", "EB_X_ACDGLRS_AR")
        > 3.0,
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 2),
        ],
    )
    add(
        "RA B4 94.93 (miss 5.07) — #33 79.78 (miss 20.22) 에서 +15.15 %p · "
        "miss 점진이 처음 10 % 아래",
        _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA"), 94.93, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR"), 79.78, 0.02)
        and _pct(rep, "B4", "EB_X_ACDGLRS_AR_RA") - _pct(rep, "B4", "EB_X_ACDGLRS_AR")
        > 15.0
        and _pct(rep, "B4", "EB_X_ACDGLRS_AR_RA") > 90.0,
        [
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR"), 2),
        ],
    )
    add(
        "RA: G1 0.22 · G0 0.23 · G2 2.44 · G3 1.12 · B3w 0.29 · B2 75.64 · B5 4.17",
        _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR_RA"), 0.22, 0.02)
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA"), 0.23, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA"), 2.44, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA"), 1.12, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR_RA")["wrong_reason"], 0.29, 0.02)
        and _near(_pct(rep, "B2", "EB_X_ACDGLRS_AR_RA"), 75.64, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA"), 4.17, 0.02),
        [
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA"), 2),
            round(_pct(rep, "B5", "EB_X_ACDGLRS_AR_RA"), 2),
        ],
    )
    add(
        "RA 신뢰도: 오탐 1.00 · 검출 55.45 · 정확 77.22 · PPV 98.22 · 절감 10.20 "
        "(AR 0.89/47.17/73.14/98.15/3.54) · 절감 +6.65 %p",
        _near(rel["EB_X_ACDGLRS_AR_RA"]["false_alarm"], 1.00, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA"]["detection"], 55.45, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA"]["accuracy"], 77.22, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA"]["ppv"], 98.22, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA"]["savings"], 10.20, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR"]["savings"], 3.54, 0.02)
        and rel["EB_X_ACDGLRS_AR_RA"]["savings"]
        - rel["EB_X_ACDGLRS_AR"]["savings"]
        > 6.5,
        [
            round(rel["EB_X_ACDGLRS_AR_RA"]["false_alarm"], 2),
            round(rel["EB_X_ACDGLRS_AR_RA"]["detection"], 2),
            round(rel["EB_X_ACDGLRS_AR_RA"]["savings"], 2),
        ],
    )
    add(
        "RA G2 여유 0.06 %p (2.44 ≤ 2.50) — G0 0.23 ≤ 1.0 · G1 0.22 ≤ 2.5 · "
        "#33 보다 G2 +0.05 %p 만 내고 B4 +15 %p",
        _pct(rep, "G2", "EB_X_ACDGLRS_AR_RA") <= 2.5
        and 2.5 - _pct(rep, "G2", "EB_X_ACDGLRS_AR_RA") >= 0.05
        and _pct(rep, "G1", "EB_X_ACDGLRS_AR_RA") <= 2.5
        and _pct(rep, "G0", "EB_X_ACDGLRS_AR_RA") <= 1.0
        and _pct(rep, "G2", "EB_X_ACDGLRS_AR_RA")
        - _pct(rep, "G2", "EB_X_ACDGLRS_AR")
        < 0.1,
        [round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA"), 2)],
    )
    add(
        "RA 평균 런: B1 424.9 (#33 663.5) · B2 518.9 (641.6) · B4 696.8 (765.0) · "
        "B5 741.3 (762.9) · B3 748.1 (754.0)",
        _near(_g(rep, "B1", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 424.9, 0.2)
        and _near(_g(rep, "B2", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 518.9, 0.2)
        and _near(_g(rep, "B4", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 696.8, 0.2)
        and _near(_g(rep, "B4", "EB_X_ACDGLRS_AR")["mean_runs"], 765.0, 0.1),
        [
            round(_g(rep, "B1", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 1),
            round(_g(rep, "B4", "EB_X_ACDGLRS_AR_RA")["mean_runs"], 1),
        ],
    )
    prof = rep["anchor_profile"]
    b1p = prof["B1"]
    b4p = prof["B4"]
    add(
        "앵커 진단: B1 앵커 96.9 % 스트림 · 판정 열람 5 17.4 → 6 75.1 → 7 92.7 % · "
        "B4 앵커 88.2 % · 열람 6 앵커 45.0 % · 열람 7 81.8 % · "
        "판정 열람 6 17.7 → 7 93.8 %",
        _near(b1p["anchor_stream_pct"], 96.86, 0.05)
        and _near(b1p["stop_by_look"]["5"], 17.4, 0.05)
        and _near(b1p["stop_by_look"]["6"], 75.1, 0.05)
        and _near(b1p["stop_by_look"]["7"], 92.7, 0.05)
        and _near(b4p["anchor_stream_pct"], 88.17, 0.05)
        and _near(b4p["anchor_by_look"]["6"], 45.0, 0.05)
        and _near(b4p["anchor_by_look"]["7"], 81.8, 0.05)
        and _near(b4p["stop_by_look"]["6"], 17.7, 0.05)
        and _near(b4p["stop_by_look"]["7"], 93.8, 0.05),
        [
            round(b1p["stop_by_look"]["6"], 1),
            round(b4p["anchor_by_look"]["6"], 1),
            round(b4p["stop_by_look"]["7"], 1),
        ],
    )
    add(
        "앵커 진단(정상·드리프트·버스트): G0 앵커 2.4 % · G1 2.9 %(열람 2 2.3 %) · "
        "G2 11.6 %(열람 2 4.1 · 3 6.6) · G3 12.1 %(열람 3 7.3) · B2 앵커 89.0 % · "
        "B3 29.3 % · B5 69.8 %",
        _near(prof["G0"]["anchor_stream_pct"], 2.4, 0.05)
        and _near(prof["G1"]["anchor_stream_pct"], 2.89, 0.05)
        and _near(prof["G1"]["anchor_by_look"]["2"], 2.3, 0.05)
        and _near(prof["G2"]["anchor_stream_pct"], 11.57, 0.05)
        and _near(prof["G2"]["anchor_by_look"]["2"], 4.1, 0.05)
        and _near(prof["G2"]["anchor_by_look"]["3"], 6.6, 0.05)
        and _near(prof["G3"]["anchor_stream_pct"], 12.09, 0.05)
        and _near(prof["G3"]["anchor_by_look"]["3"], 7.3, 0.05)
        and _near(prof["B2"]["anchor_stream_pct"], 89.0, 0.05)
        and _near(prof["B3"]["anchor_stream_pct"], 29.3, 0.05)
        and _near(prof["B5"]["anchor_stream_pct"], 69.8, 0.05),
        [
            round(prof["G2"]["anchor_stream_pct"], 2),
            round(prof["G3"]["anchor_stream_pct"], 2),
            round(prof["B2"]["anchor_stream_pct"], 2),
        ],
    )
    d30 = _drift(rep, 0.30)
    add(
        "드리프트 스윕 RA = AR: σ=0.30 2.06 · σ=0.45 2.95 · σ=0.60 3.17 (#33 3.167) — "
        "앵커는 경계 빌드 스트림의 드리프트 FWER 을 바꾸지 않는다",
        _near(d30["EB_X_ACDGLRS_AR_RA"]["fwer"], 2.06, 0.02)
        and _near(d30["EB_X_ACDGLRS_AR"]["fwer"], 2.06, 0.02)
        and _near(_drift(rep, 0.45)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2.95, 0.02)
        and _near(_drift(rep, 0.60)["EB_X_ACDGLRS_AR_RA"]["fwer"], 3.17, 0.02)
        and _near(_drift(rep, 0.60)["EB_X_ACDGLRS_AR"]["fwer"], 3.17, 0.02),
        [
            round(d30["EB_X_ACDGLRS_AR_RA"]["fwer"], 2),
            round(_drift(rep, 0.45)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2),
            round(_drift(rep, 0.60)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2),
        ],
    )
    add(
        "버스트 스윕 RA = AR: λ=0.30 2.69 · λ=0.45 1.98 · λ=0.10 4.96 · λ=0.05 4.03",
        _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2.69, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR"]["fwer"], 2.69, 0.02)
        and _near(_burst(rep, 0.45)["EB_X_ACDGLRS_AR_RA"]["fwer"], 1.98, 0.02)
        and _near(_burst(rep, 0.10)["EB_X_ACDGLRS_AR_RA"]["fwer"], 4.96, 0.02)
        and _near(_burst(rep, 0.05)["EB_X_ACDGLRS_AR_RA"]["fwer"], 4.03, 0.02),
        [
            round(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2),
            round(_burst(rep, 0.45)["EB_X_ACDGLRS_AR_RA"]["fwer"], 2),
        ],
    )
    add(
        "점진 회귀 스윕(검출력 %): 2 % 11.81 · 3 % 40.61 · 4 % 66.65 · 6 % 85.56 · "
        "8 % 95.00 · 12 % 98.70 (AR 0.00/0.01/0.90/28.47/79.77/98.47)",
        _near(_ramp(rep, 2.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 11.81, 0.02)
        and _near(_ramp(rep, 3.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 40.61, 0.02)
        and _near(_ramp(rep, 4.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 66.65, 0.02)
        and _near(_ramp(rep, 6.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 85.56, 0.02)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 95.00, 0.02)
        and _near(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 98.70, 0.02)
        and _near(_ramp(rep, 6.0)["EB_X_ACDGLRS_AR"]["power_any"], 28.47, 0.02)
        and _near(_ramp(rep, 4.0)["EB_X_ACDGLRS_AR"]["power_any"], 0.90, 0.02)
        and _near(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR"]["power_any"], 98.47, 0.02),
        [
            round(_ramp(rep, 4.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 2),
            round(_ramp(rep, 6.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA"]["power_any"], 2),
        ],
    )
    bgm = {row["label"]: row for row in rep["sweeps_bg_max"]}
    add(
        "앵커 게이트 스윕: 0.5 % → G2 2.39 · B4 86.75 · 5/8(BG50) · 0.6 % → 2.44 · "
        "94.93(운영점) · 0.75 % → 2.50 · 97.00 · 1.0 %(=없음) → 3.09 실패 · "
        "앵커 G2 인정 10.5 → 11.6 → 11.7 → 18.6 %",
        _near(bgm["bg_050"]["G2"], 2.39, 0.02)
        and _near(bgm["bg_050"]["B4"], 86.75, 0.02)
        and _near(bgm["bg_060"]["G2"], 2.44, 0.02)
        and _near(bgm["bg_060"]["B4"], 94.93, 0.02)
        and _near(bgm["bg_075"]["G2"], 2.50, 0.02)
        and _near(bgm["bg_075"]["B4"], 97.00, 0.02)
        and _near(bgm["bg_100"]["G2"], 3.09, 0.02)
        and _near(bgm["bg_none"]["G2"], 3.09, 0.02)
        and _near(bgm["bg_050"]["G2_anc"], 10.5, 0.05)
        and _near(bgm["bg_060"]["G2_anc"], 11.6, 0.05)
        and _near(bgm["bg_075"]["G2_anc"], 11.7, 0.05)
        and _near(bgm["bg_100"]["G2_anc"], 18.6, 0.05),
        [
            round(bgm["bg_050"]["B4"], 2),
            round(bgm["bg_060"]["B4"], 2),
            round(bgm["bg_075"]["G2"], 2),
            round(bgm["bg_100"]["G2"], 2),
        ],
    )
    lvq = {row["label"]: row for row in rep["sweeps_lv_q"]}
    add(
        "격자 수준 z 문턱 스윕: q90/q95/q99/q995 결과 동일(탐지 inert — B1 98.51 · "
        "B4 94.93 · G2 2.44) · 앵커 G2 인정만 26.2 → 21.0 → 11.6 → 7.8 %",
        all(_near(lvq[k]["B1"], 98.51, 0.02) for k in lvq)
        and all(_near(lvq[k]["B4"], 94.93, 0.02) for k in lvq)
        and all(_near(lvq[k]["G2"], 2.44, 0.02) for k in lvq)
        and _near(lvq["lv_q90"]["G2_anc"], 26.2, 0.05)
        and _near(lvq["lv_q95"]["G2_anc"], 21.0, 0.05)
        and _near(lvq["lv_q99"]["G2_anc"], 11.6, 0.05)
        and _near(lvq["lv_q995"]["G2_anc"], 7.8, 0.05),
        [
            round(lvq["lv_q90"]["G2_anc"], 1),
            round(lvq["lv_q99"]["G2_anc"], 1),
            round(lvq["lv_q995"]["G2_anc"], 1),
        ],
    )
    sch = {row["label"]: row for row in rep["sweeps_scheme"]}
    add(
        "앵커 격자 선택 스윕: nearest_log = floor 98.51/94.93/G2 2.44 · "
        "ceil 98.11/94.38/G2 2.40 · S30 2.06 셋 다",
        _near(sch["scheme_nearest_log"]["B1"], 98.51, 0.02)
        and _near(sch["scheme_nearest_log"]["B4"], 94.93, 0.02)
        and _near(sch["scheme_floor"]["B1"], 98.51, 0.02)
        and _near(sch["scheme_floor"]["B4"], 94.93, 0.02)
        and _near(sch["scheme_ceil"]["B1"], 98.11, 0.02)
        and _near(sch["scheme_ceil"]["B4"], 94.38, 0.02)
        and _near(sch["scheme_ceil"]["G2"], 2.40, 0.02)
        and all(_near(sch[k]["S30"], 2.06, 0.02) for k in sch),
        [
            round(sch["scheme_nearest_log"]["B4"], 2),
            round(sch["scheme_ceil"]["B4"], 2),
            round(sch["scheme_ceil"]["G2"], 2),
        ],
    )
    lk = {row["label"]: row for row in rep["sweeps_look_from"]}
    add(
        "앵커 시작 열람 스윕: from 2~6 모두 B4 94.93 · B1 98.51→98.42 · "
        "G2 2.44→2.41 · 앵커 G2 인정 11.6 → 8.2 → 2.5 → 1.6 → 0.6 %",
        all(_near(lk[f"from_{f}"]["B4"], 94.93, 0.02) for f in (2, 3, 4, 5, 6))
        and _near(lk["from_2"]["B1"], 98.51, 0.02)
        and _near(lk["from_6"]["B1"], 98.42, 0.02)
        and _near(lk["from_6"]["G2"], 2.41, 0.02)
        and _near(lk["from_2"]["G2_anc"], 11.6, 0.05)
        and _near(lk["from_4"]["G2_anc"], 2.5, 0.05)
        and _near(lk["from_6"]["G2_anc"], 0.6, 0.05),
        [
            round(lk["from_2"]["G2_anc"], 1),
            round(lk["from_4"]["G2_anc"], 1),
            round(lk["from_6"]["G2_anc"], 1),
        ],
    )
    rh = {row["label"]: row for row in rep["sweeps_rho"]}
    add(
        "앵커 ρ 스윕: ρ_x(운영점) G2 2.44 · G3 1.12 · ρ 0 고정 G2 2.87 · G3 2.27 · "
        "B1 99.00 · B4 95.64 · ρ_x + 여유 G2 2.39 · G3 0.99 · B1 98.09 · B4 94.44",
        _near(rh["rho_x"]["G2"], 2.44, 0.02)
        and _near(rh["rho_x"]["G3"], 1.12, 0.02)
        and _near(rh["rho_none"]["G2"], 2.87, 0.02)
        and _near(rh["rho_none"]["G3"], 2.27, 0.02)
        and _near(rh["rho_none"]["B1"], 99.00, 0.02)
        and _near(rh["rho_none"]["B4"], 95.64, 0.02)
        and _near(rh["rho_margin"]["G2"], 2.39, 0.02)
        and _near(rh["rho_margin"]["G3"], 0.99, 0.02)
        and _near(rh["rho_margin"]["B1"], 98.09, 0.02)
        and _near(rh["rho_margin"]["B4"], 94.44, 0.02),
        [
            round(rh["rho_none"]["G2"], 2),
            round(rh["rho_none"]["G3"], 2),
            round(rh["rho_margin"]["G2"], 2),
        ],
    )
    ow = {row["label"]: row for row in rep["sweeps_own_q"]}
    add(
        "자기 산포 문턱 스윕: q90 G2 2.36 · B4 92.61 · q95(운영점) 2.44 · 94.93 · "
        "q99 G2 2.50 · G3 1.84 · B1 98.75 · 없음 G3 6.92 실패",
        _near(ow["own_q90"]["G2"], 2.36, 0.02)
        and _near(ow["own_q90"]["B4"], 92.61, 0.02)
        and _near(ow["own_q95"]["G2"], 2.44, 0.02)
        and _near(ow["own_q95"]["B4"], 94.93, 0.02)
        and _near(ow["own_q99"]["G2"], 2.50, 0.02)
        and _near(ow["own_q99"]["G3"], 1.84, 0.02)
        and _near(ow["own_q99"]["B1"], 98.75, 0.02)
        and _near(ow["own_none"]["G3"], 6.92, 0.02),
        [
            round(ow["own_q90"]["B4"], 2),
            round(ow["own_q99"]["G3"], 2),
            round(ow["own_none"]["G3"], 2),
        ],
    )
    ex = ev["extra_rows"]
    add(
        "참고 변형: BG50 6/8(B4 86.75) · BG75 7/8(G2 2.50) · BG100·NOBG 6/8(G2 3.09) · "
        "CEIL 7/8(98.11/94.38) · FLOOR 7/8(=RA) · LVQ95 7/8(G0 0.66) · "
        "LVQ995 7/8(G0 0.07)",
        ex["EB_X_ACDGLRS_AR_RA_BG50"]["passed"] == 6
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_BG50"), 86.75, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_BG75"]["passed"] == 7
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_BG75"), 2.50, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_BG100"]["passed"] == 6
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_BG100"), 3.09, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_NOBG"]["passed"] == 6
        and ex["EB_X_ACDGLRS_AR_RA_CEIL"]["passed"] == 7
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_CEIL"), 98.11, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_CEIL"), 94.38, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_FLOOR"]["passed"] == 7
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_FLOOR"), 98.51, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_LVQ95"]["passed"] == 7
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_LVQ95"), 0.66, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_LVQ995"]["passed"] == 7
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_LVQ995"), 0.07, 0.02),
        [
            ex["EB_X_ACDGLRS_AR_RA_BG50"]["passed"],
            ex["EB_X_ACDGLRS_AR_RA_CEIL"]["passed"],
            round(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_LVQ95"), 2),
        ],
    )
    add(
        "참고 변형 2: FROM4·FROM5 7/8 · NORHO 6/8(G2 2.87 · G3 2.27) · "
        "MARGIN 7/8(B1 98.09 · B4 94.44 · 절감 7.08) · OWNQ90 7/8(B4 92.61) · "
        "NOOWN 6/8(G3 6.92 · 오귀인 3.06)",
        ex["EB_X_ACDGLRS_AR_RA_FROM4"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_FROM5"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_NORHO"]["passed"] == 6
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_NORHO"), 2.87, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_NORHO"), 2.27, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_MARGIN"]["passed"] == 7
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_MARGIN"), 98.09, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_MARGIN"), 94.44, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_MARGIN"]["savings"], 7.08, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_OWNQ90"]["passed"] == 7
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_OWNQ90"), 92.61, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_NOOWN"]["passed"] == 6
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_NOOWN"), 6.92, 0.02)
        and _near(
            _g(rep, "B3", "EB_X_ACDGLRS_AR_RA_NOOWN")["wrong_reason"], 3.06, 0.02
        ),
        [
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_MARGIN"), 2),
            round(rel["EB_X_ACDGLRS_AR_RA_MARGIN"]["savings"], 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_NOOWN"), 2),
        ],
    )
    add(
        "#31~#33 규칙 그대로: EB_X_ACDGLR 5/8 (B1 88.55 · B4 71.15 · G2 1.79 · "
        "G3 2.12 · "
        "B3w 0.82 · 절감 3.08) · EB_X_ACDGC 5/8 (81.79 · 61.16 · 1.58 · 0.65 · 2.25) · "
        "EB_X_ACDGLRS 5/8 (90.32 · 73.42 · 1.92 · 0.74 · 3.03)",
        ev["rows"]["EB_X_ACDGLR"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLR"), 88.55, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLR"), 71.15, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLR"), 1.79, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLR"), 2.12, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLR")["wrong_reason"], 0.82, 0.02)
        and _near(rel["EB_X_ACDGLR"]["savings"], 3.08, 0.02)
        and ev["rows"]["EB_X_ACDGC"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGC"), 81.79, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGC"), 61.16, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGC"), 1.58, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGC"), 0.65, 0.02)
        and _near(rel["EB_X_ACDGC"]["savings"], 2.25, 0.02)
        and ev["rows"]["EB_X_ACDGLRS"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS"), 90.32, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS"), 73.42, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS"), 1.92, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS"), 0.74, 0.02)
        and _near(rel["EB_X_ACDGLRS"]["savings"], 3.03, 0.02),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS"), 2),
        ],
    )
    add(
        "기준선 그대로: OBF 3/8 (G1 2.37 · B1 96.88 · G2 31.06 · G3 65.26 · B4 81.71 · "
        "B3w 19.25 · 절감 13.57) · KD15 4/8 (G2 29.29 · G3 81.63 · B4 76.22 · "
        "B3w 51.09 · 절감 28.39) · EB_X 3/8 · EB_X_DS 5/8 · EB_X_AC 5/8",
        ev["rows"]["OBF"]["passed"] == 3
        and _near(_pct(rep, "G1", "OBF"), 2.37, 0.02)
        and _near(_pct(rep, "B1", "OBF"), 96.88, 0.02)
        and _near(_pct(rep, "G2", "OBF"), 31.06, 0.02)
        and _near(_pct(rep, "G3", "OBF"), 65.26, 0.02)
        and _near(_pct(rep, "B4", "OBF"), 81.71, 0.02)
        and _near(_g(rep, "B3", "OBF")["wrong_reason"], 19.25, 0.02)
        and _near(rel["OBF"]["savings"], 13.57, 0.02)
        and ev["rows"]["KD15"]["passed"] == 4
        and _near(_pct(rep, "G2", "KD15"), 29.29, 0.02)
        and _near(_g(rep, "B3", "KD15")["wrong_reason"], 51.09, 0.02)
        and _near(rel["KD15"]["savings"], 28.39, 0.02)
        and ev["rows"]["EB_X"]["passed"] == 3
        and ev["rows"]["EB_X_DS"]["passed"] == 5
        and ev["rows"]["EB_X_AC"]["passed"] == 5,
        [
            ev["rows"]["OBF"]["passed"],
            ev["rows"]["KD15"]["passed"],
            round(rel["KD15"]["savings"], 2),
        ],
    )
    add(
        "배경 비율 격자 문턱(#33 산출물) 그대로 — yc q0.95 열람 6 0.5 % −0.40 vs "
        "2.0 % −0.99 · lv q99 열람 2 3.62 vs 5.06",
        _near(_cal(rep, "0.005", "6", "yc", "q95"), -0.40, 0.02)
        and _near(_cal(rep, "0.02", "6", "yc", "q95"), -0.99, 0.02)
        and _near(_cal(rep, "0.005", "2", "lv", "q99"), 3.62, 0.02)
        and _near(_cal(rep, "0.02", "2", "lv", "q99"), 5.06, 0.02),
        [
            round(_cal(rep, "0.005", "6", "yc", "q95"), 2),
            round(_cal(rep, "0.02", "6", "yc", "q95"), 2),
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
        "무선 FW QA #34 — 배경 비율에 맞춘 경계표, 수준 돌출 열 경계 되돌리기 (10×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D34.N_MAX}런 = {D34.N_MAX * D34.RUN_S / 60:.1f}분)"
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
    for m in D34.METHODS:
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
    for m in D34.EXTRA_METHODS:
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
        f"10규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D34.ALL_METHODS:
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
        + " ".join(f"{m.replace('EB_X_', ''):>14}" for m in D34.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D34.METHODS:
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
    for m in D34.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<22}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append("비율 앵커 경계표 (ρ 격자 행 — 대표 ρ 인덱스 · 열람 2..7):")
    for rate in ("0.005", "0.010", "0.015", "0.020"):
        for k in (0, 10, 20, 44):
            lo.append(
                f"  {100.0 * float(rate):4.1f}%  ρ[{k:>2}]  {_anc(rep, rate, k)}"
            )
    lo.append("")
    lo.append(
        "앵커 진단 — 시나리오별 앵커 작동 스트림 % · 판정 열람 분포(2..7) · "
        "열람별 앵커 %(2..7) · 배경 비율 중앙값(열람 7)"
    )
    for s in D34.PROFILE_SCENARIOS:
        p = rep["anchor_profile"][s]
        st = " ".join(f"{p['stop_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8))
        an = " ".join(
            f"{p['anchor_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8)
        )
        lo.append(
            f"  {s:<3} 앵커 {p['anchor_stream_pct']:5.1f}% · "
            f"수준 {p['lv_stream_pct']:5.1f}% "
            f"· 판정 {p['stop_pct']:6.2f}% · 평균 런 {p['mean_runs']:5.1f} "
            f"| 판정 열람 {st} | 앵커 열람 {an} "
            f"| 배경 중앙 열람7 {p['bg_median_pct']['7']:.2f}%"
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + " ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D34.METHODS)
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + " ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D34.METHODS)
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + " ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in D34.METHODS
            )
        )
    lo.append("")

    def sweep_block(group: str, title: str) -> None:
        lo.append(title)
        for row in rep[f"sweeps_{group}"]:
            lo.append(
                f"  {row['label']:<16} G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · "
                f"G3 {row['G3']:5.2f} · B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
                f"S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f} | "
                f"앵커 G2 {row['G2_anc']:5.1f} B1 {row['B1_anc']:5.1f}"
            )

    sweep_block("bg_max", "운용점 스윕 — 앵커 게이트 (관측 배경 비율 상한):")
    sweep_block("lv_q", "격자 수준 z 문턱:")
    sweep_block("scheme", "앵커 격자 선택 규칙:")
    sweep_block("look_from", "앵커 시작 열람:")
    sweep_block("rho", "앵커 ρ:")
    sweep_block("own_q", "자기 시간 산포 문턱 own_q:")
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
        "참고 — #34 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
    )
    lo.append("")
    lo.append("수치 계약 (#34 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D34.METHOD_LABELS[m]}  [{D34.METHOD_ERROR[m]}]")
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
