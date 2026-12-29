"""무선 FW QA #33 게이트 — 배경 비율에 맞춘 적응 문턱.

``bg_rate_adaptive.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#32 의 여덟 기준을 아홉 규칙으로 채점하고, 이번 편이 주장한 수치 계약을 함께
확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 9개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29) ·
            EB_X_ACDGC(#30) · EB_X_ACDGLR(#31) · EB_X_ACDGLRS(#32) ·
            EB_X_ACDGLRS_AR(#33 추천 — 배경 비율 격자 적응 문턱)
참고 행(합산 제외): EB_X_ACDGLRS_AR_Q95/CEIL/FLOOR/LV/BG/OWN/ALL/F5/F6/
                    OWNQ90/OWNQ99 · EB_X_ACDGLRS_E95/E90 · AR_E95 · AR_GUARD

    python3 experiments/wireless/day33/gate33.py \\
        --from-json reports/wireless-day33/run.json \\
        --json reports/wireless-day33/gate.json \\
        --txt reports/wireless-day33/gate-run.txt
    python3 experiments/wireless/day33/gate33.py \\
        --from-json reports/wireless-day33/run.json --method EB_X_ACDGLRS_AR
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
    from experiments.wireless.day33 import bg_rate_adaptive as D33  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import bg_rate_adaptive as D33  # type: ignore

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
RECOMMENDED = ("EB_X_ACDGLRS_AR",)  # #33 추천
STANDING = ("EB_X_ACDGLRS",)  # #32 추천 — 5/8 유지
NEW_RULES = ("EB_X_ACDGLRS_AR",)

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
        label=D33.METHOD_LABELS[m],
        error=D33.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in D33.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D33.EXTRA_METHODS}
    green = [m for m in D33.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D33.EXTRA_METHODS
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
        total_cells=len(D33.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D33.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D33.METHODS),
        total_iid=len(D33.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D33.METHODS),
        total_nonstationary=len(D33.METHODS) * len(NONSTATIONARY_KEYS),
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
    """#33 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "시드 20261290",
        rep["reps"] >= 30000
        and rep["seed_base"] == 20261223
        and rep["rate_reps"] == 8000
        and rep["rate_seed"] == 20261290
        and [round(float(x), 4) for x in rep["rate_grid"]]
        == [0.005, 0.010, 0.015, 0.020],
        [rep["reps"], rep["rate_reps"], rep["rate_grid"]],
    )
    add(
        "운영점: 지도 q95 · 적응 k 2.0 · 수준 q99 · 자기 산포 q95 · 배경 시간 산포 "
        "q99(적응) · 배경 수준 1.0 % · 평탄화 0.5 · 격자 로그 최근접",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["level_q"] == "q99"
        and rep["ar_own_q"] == "q95"
        and rep["ar_quiet_q"] == "q99"
        and rep["own_q"] == "q95"
        and rep["quiet_q"] == "q95"
        and rep["rate_scheme"] == "nearest_log"
        and abs(rep["bg_level"] - 0.010) < 1e-12
        and abs(rep["lv_smooth"] - 0.5) < 1e-12,
        [rep["ar_quiet_q"], rep["ar_own_q"], rep["rate_scheme"], rep["bg_level"]],
    )
    add(
        "배경 시간 산포 문턱 이동: yc q0.95 열람 6 0.5 % −0.40 vs 2.0 % −0.99 "
        "(0.59 차) · 열람 7 −0.86 vs −1.07",
        _near(_cal(rep, "0.005", "6", "yc", "q95"), -0.40, 0.02)
        and _near(_cal(rep, "0.02", "6", "yc", "q95"), -0.99, 0.02)
        and _cal(rep, "0.005", "6", "yc", "q95")
        > _cal(rep, "0.02", "6", "yc", "q95") + 0.5
        and _near(_cal(rep, "0.005", "7", "yc", "q95"), -0.86, 0.02)
        and _near(_cal(rep, "0.02", "7", "yc", "q95"), -1.07, 0.02),
        [
            round(_cal(rep, "0.005", "6", "yc", "q95"), 2),
            round(_cal(rep, "0.02", "6", "yc", "q95"), 2),
        ],
    )
    add(
        "배경 시간 산포 yt q0.95 와 자기 산포 own q0.95 도 비율 따라 이동 — "
        "yt 열람 6 0.14 < 0.28 · own 열람 7 1.03 > 0.82",
        _near(_cal(rep, "0.005", "6", "yt", "q95"), 0.14, 0.02)
        and _near(_cal(rep, "0.02", "6", "yt", "q95"), 0.28, 0.02)
        and _cal(rep, "0.005", "6", "yt", "q95")
        < _cal(rep, "0.02", "6", "yt", "q95")
        and _near(_cal(rep, "0.005", "7", "own", "q95"), 1.03, 0.02)
        and _near(_cal(rep, "0.02", "7", "own", "q95"), 0.82, 0.02)
        and _cal(rep, "0.005", "7", "own", "q95")
        > _cal(rep, "0.02", "7", "own", "q95"),
        [
            round(_cal(rep, "0.005", "6", "yt", "q95"), 2),
            round(_cal(rep, "0.02", "6", "yt", "q95"), 2),
            round(_cal(rep, "0.005", "7", "own", "q95"), 2),
            round(_cal(rep, "0.02", "7", "own", "q95"), 2),
        ],
    )
    add(
        "수준 돌출 z 문턱은 열람 2 에서 0.5 % 3.62 vs 2.0 % 5.06 · yc q0.95 열람 6 "
        "0.5→1.0→1.5→2.0 % 단조 감소(−0.40→−0.81→−0.97→−0.99)",
        _near(_cal(rep, "0.005", "2", "lv", "q99"), 3.62, 0.02)
        and _near(_cal(rep, "0.02", "2", "lv", "q99"), 5.06, 0.02)
        and all(
            _cal(rep, r1, "6", "yc", "q95") > _cal(rep, r2, "6", "yc", "q95")
            for r1, r2 in (("0.005", "0.01"), ("0.01", "0.015"), ("0.015", "0.02"))
        ),
        [
            round(_cal(rep, "0.005", "2", "lv", "q99"), 2),
            round(_cal(rep, "0.02", "2", "lv", "q99"), 2),
        ],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    fives = [m for m in D33.METHODS if ev["rows"][m]["passed"] == 5]
    sixes = [m for m in D33.METHODS if ev["rows"][m]["passed"] == 6]
    add(
        "게이트: 9규칙 41/72칸 · 0/9 GREEN · 6/8 규칙 하나(EB_X_ACDGLRS_AR) · "
        "5/8 규칙 다섯(DS·AC·ACDGC·ACDGLR·ACDGLRS)",
        ev["green_cells"] == 41
        and ev["green"] == []
        and sixes == ["EB_X_ACDGLRS_AR"]
        and fives
        == ["EB_X_DS", "EB_X_AC", "EB_X_ACDGC", "EB_X_ACDGLR", "EB_X_ACDGLRS"],
        [ev["green_cells"], ev["total_cells"], sixes, fives],
    )
    add(
        "i.i.d. 21/27 · 비정상 20/45 · #32 스탠딩 EB_X_ACDGLRS 수치 그대로 "
        "(G1 0.22 · G2 1.92 · G3 0.74 · B1 90.32 · B4 73.42 · B3w 0.19 · 절감 3.03)",
        ev["green_iid"] == 21
        and ev["green_nonstationary"] == 20
        and _near(_pct(rep, "G1", "EB_X_ACDGLRS"), 0.22, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS"), 1.92, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS"), 0.74, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS"), 90.32, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS"), 73.42, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS")["wrong_reason"], 0.19, 0.02)
        and _near(rel["EB_X_ACDGLRS"]["savings"], 3.03, 0.02),
        [
            ev["green_iid"],
            ev["green_nonstationary"],
            round(_pct(rep, "B1", "EB_X_ACDGLRS"), 2),
        ],
    )
    r = ev["rows"]["EB_X_ACDGLRS_AR"]
    add(
        "EB_X_ACDGLRS_AR: 6/8 — 시리즈 첫 6/8 · 빨간 칸 miss 점진·savings",
        r["passed"] == 6 and r["red"] == ["miss_ramp", "savings"],
        [r["passed"], r["red"]],
    )
    add(
        "AR miss 급성 4.8 % (B1 95.15) — #32 9.68 % (90.32) 에서 −4.83 %p · "
        "5 % 문턱 아래로 처음",
        _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 95.15, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS"), 90.32, 0.02)
        and _pct(rep, "B1", "EB_X_ACDGLRS_AR") > 95.0
        and _pct(rep, "B1", "EB_X_ACDGLRS_AR")
        - _pct(rep, "B1", "EB_X_ACDGLRS")
        > 4.5,
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS"), 2),
        ],
    )
    add(
        "AR B4 79.78 (miss 20.22) — #32 73.42 에서 +6.36 %p",
        _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR"), 79.78, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS"), 73.42, 0.02)
        and _pct(rep, "B4", "EB_X_ACDGLRS_AR") - _pct(rep, "B4", "EB_X_ACDGLRS") > 6.0,
        [
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGLRS"), 2),
        ],
    )
    add(
        "AR: G1 0.22 · G0 0.00 · G2 2.39 · G3 0.94 · B3w 0.23 · B5 0.50",
        _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR"), 0.22, 0.02)
        and _pct(rep, "G0", "EB_X_ACDGLRS_AR") == 0.0
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR"), 2.39, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR"), 0.94, 0.02)
        and _near(_g(rep, "B3", "EB_X_ACDGLRS_AR")["wrong_reason"], 0.23, 0.02)
        and _near(_pct(rep, "B5", "EB_X_ACDGLRS_AR"), 0.50, 0.02),
        [
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_AR"), 2),
            round(_g(rep, "B3", "EB_X_ACDGLRS_AR")["wrong_reason"], 2),
        ],
    )
    add(
        "AR 신뢰도: 오탐 0.89 · 검출 47.17 · 정확 73.14 · PPV 98.15 · 절감 3.54 "
        "(ACDGLRS 0.72/42.72/71.00/98.34/3.03)",
        _near(rel["EB_X_ACDGLRS_AR"]["false_alarm"], 0.89, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR"]["detection"], 47.17, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR"]["accuracy"], 73.14, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR"]["ppv"], 98.15, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR"]["savings"], 3.54, 0.02)
        and _near(rel["EB_X_ACDGLRS"]["savings"], 3.03, 0.02),
        [
            round(rel["EB_X_ACDGLRS_AR"]["false_alarm"], 2),
            round(rel["EB_X_ACDGLRS_AR"]["detection"], 2),
            round(rel["EB_X_ACDGLRS_AR"]["savings"], 2),
        ],
    )
    add(
        "AR G2 여유 0.11 %p (2.39 ≤ 2.50) · #32 1.92 에서 +0.47 %p — 가장 얇은 칸 · "
        "G1 0.22 · G0 0.00 유지",
        _pct(rep, "G2", "EB_X_ACDGLRS_AR") <= 2.5
        and 2.5 - _pct(rep, "G2", "EB_X_ACDGLRS_AR") < 0.15
        and _pct(rep, "G2", "EB_X_ACDGLRS_AR") - _pct(rep, "G2", "EB_X_ACDGLRS") > 0.4
        and _pct(rep, "G1", "EB_X_ACDGLRS_AR") <= 2.5
        and _pct(rep, "G0", "EB_X_ACDGLRS_AR") <= 1.0,
        [round(_pct(rep, "G2", "EB_X_ACDGLRS_AR"), 2)],
    )
    d30 = _drift(rep, 0.30)
    add(
        "드리프트 σ=0.30 2.06 (ACDGLRS·ACDGC 와 동일) · σ=0.45 2.95 · σ=0.60 3.17",
        _near(d30["EB_X_ACDGLRS_AR"]["fwer"], 2.06, 0.02)
        and _near(d30["EB_X_ACDGLRS"]["fwer"], 2.06, 0.02)
        and _near(d30["EB_X_ACDGC"]["fwer"], 2.06, 0.02)
        and _near(_drift(rep, 0.45)["EB_X_ACDGLRS_AR"]["fwer"], 2.95, 0.02)
        and _near(_drift(rep, 0.60)["EB_X_ACDGLRS_AR"]["fwer"], 3.17, 0.02),
        [
            round(d30["EB_X_ACDGLRS_AR"]["fwer"], 2),
            round(_drift(rep, 0.45)["EB_X_ACDGLRS_AR"]["fwer"], 2),
            round(_drift(rep, 0.60)["EB_X_ACDGLRS_AR"]["fwer"], 2),
        ],
    )
    add(
        "버스트 λ=0.30 2.69 (= ACDGLRS 2.69) · λ=0.45 1.98",
        _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR"]["fwer"], 2.69, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS"]["fwer"], 2.69, 0.02)
        and _near(_burst(rep, 0.45)["EB_X_ACDGLRS_AR"]["fwer"], 1.98, 0.02),
        [
            round(_burst(rep, 0.30)["EB_X_ACDGLRS_AR"]["fwer"], 2),
            round(_burst(rep, 0.45)["EB_X_ACDGLRS_AR"]["fwer"], 2),
        ],
    )
    add(
        "램프 8 % 79.77 (ACDGLRS 73.54 → +6.23) · 6 % 28.47 (25.54) · "
        "12 % 98.47 (96.47) · 4 % 0.90",
        _near(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR"]["power_any"], 79.77, 0.02)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLRS"]["power_any"], 73.54, 0.02)
        and _ramp(rep, 8.0)["EB_X_ACDGLRS_AR"]["power_any"]
        > _ramp(rep, 8.0)["EB_X_ACDGLRS"]["power_any"] + 6.0
        and _near(_ramp(rep, 6.0)["EB_X_ACDGLRS_AR"]["power_any"], 28.47, 0.02)
        and _near(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR"]["power_any"], 98.47, 0.02)
        and _near(_ramp(rep, 4.0)["EB_X_ACDGLRS_AR"]["power_any"], 0.90, 0.02),
        [
            round(_ramp(rep, 6.0)["EB_X_ACDGLRS_AR"]["power_any"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR"]["power_any"], 2),
            round(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR"]["power_any"], 2),
        ],
    )
    prof = rep["rate_profile"]
    add(
        "진단: B1 97.69 → 98.78 (열람 6 83.8 → 94.5 · 열람 7 83.5 → 96.0) · "
        "B4 87.17 → 96.71 (열람 7 79.5 → 95.3) · B2 88.26 → 93.44",
        _near(prof["B1"]["base_stream_pct"], 97.69, 0.02)
        and _near(prof["B1"]["ad_stream_pct"], 98.78, 0.02)
        and _near(prof["B1"]["base_by_look"]["6"], 83.8, 0.05)
        and _near(prof["B1"]["ad_by_look"]["6"], 94.5, 0.05)
        and _near(prof["B1"]["base_by_look"]["7"], 83.5, 0.05)
        and _near(prof["B1"]["ad_by_look"]["7"], 96.0, 0.05)
        and _near(prof["B4"]["base_stream_pct"], 87.17, 0.02)
        and _near(prof["B4"]["ad_stream_pct"], 96.71, 0.02)
        and _near(prof["B4"]["base_by_look"]["7"], 79.5, 0.05)
        and _near(prof["B4"]["ad_by_look"]["7"], 95.3, 0.05),
        [
            round(prof["B1"]["ad_by_look"]["6"], 1),
            round(prof["B1"]["ad_by_look"]["7"], 1),
            round(prof["B4"]["ad_by_look"]["7"], 1),
        ],
    )
    add(
        "진단: G3 인정 18.37 → 14.58 (버스트 인정 감소) · G2 11.67 → 14.94 · "
        "G0 7.19 → 7.63 · G1 0.77 → 0.75",
        _near(prof["G3"]["base_stream_pct"], 18.37, 0.02)
        and _near(prof["G3"]["ad_stream_pct"], 14.58, 0.02)
        and prof["G3"]["ad_stream_pct"] < prof["G3"]["base_stream_pct"]
        and _near(prof["G2"]["base_stream_pct"], 11.67, 0.02)
        and _near(prof["G2"]["ad_stream_pct"], 14.94, 0.02)
        and _near(prof["G0"]["base_stream_pct"], 7.19, 0.02)
        and _near(prof["G0"]["ad_stream_pct"], 7.63, 0.02)
        and _near(prof["G1"]["base_stream_pct"], 0.77, 0.02)
        and _near(prof["G1"]["ad_stream_pct"], 0.75, 0.02),
        [
            round(prof["G3"]["base_stream_pct"], 2),
            round(prof["G3"]["ad_stream_pct"], 2),
            round(prof["G2"]["ad_stream_pct"], 2),
        ],
    )
    b1b = prof["B1"]["bucket_share_by_look"]["7"]
    g2b = prof["G2"]["bucket_share_by_look"]["7"]
    g1b = prof["G1"]["bucket_share_by_look"]["7"]
    b1m = prof["B1"]["bucket_median_by_look"]["7"]["bg_rate_med_pct"]
    g2m = prof["G2"]["bucket_median_by_look"]["7"]["bg_rate_med_pct"]
    add(
        "격자 버킷(열람 7): B1 0.5 % 97.6 % · G2 0.6/38.4/53.0/8.0 % "
        "(중앙 배경 1.31 %) · G1 2.0 % 87.9 % · B1 중앙 배경 0.52 %",
        _near(b1b["0.005"], 97.6, 0.1)
        and _near(g2b["0.010"], 38.4, 0.1)
        and _near(g2b["0.015"], 53.0, 0.1)
        and _near(g2b["0.020"], 8.0, 0.1)
        and _near(g1b["0.020"], 87.9, 0.1)
        and _near(b1m, 0.52, 0.01)
        and _near(g2m, 1.31, 0.01),
        [
            round(b1b["0.005"], 1),
            round(g2b["0.015"], 1),
            round(g1b["0.020"], 1),
        ],
    )
    sc = {row["label"]: row for row in rep["sweeps_scope"]}
    add(
        "적응 범위 스윕: none 90.32/73.42 → bg 91.54/75.08 → own 90.42/73.90 → "
        "bg+own 91.68/75.63 → all 91.68/75.63 (수준 z 적응은 inert)",
        _near(sc["scope_none"]["B1"], 90.32, 0.02)
        and _near(sc["scope_none"]["B4"], 73.42, 0.02)
        and _near(sc["scope_bg"]["B1"], 91.54, 0.02)
        and _near(sc["scope_bg"]["B4"], 75.08, 0.02)
        and _near(sc["scope_own"]["B1"], 90.42, 0.02)
        and _near(sc["scope_own"]["B4"], 73.90, 0.02)
        and _near(sc["scope_bg+own"]["B1"], 91.68, 0.02)
        and _near(sc["scope_bg+own"]["B4"], 75.63, 0.02)
        and _near(sc["scope_all"]["B1"], sc["scope_bg+own"]["B1"], 0.001)
        and _near(sc["scope_all"]["B4"], sc["scope_bg+own"]["B4"], 0.001),
        [
            round(sc["scope_bg"]["B1"], 2),
            round(sc["scope_bg+own"]["B1"], 2),
            round(sc["scope_bg+own"]["B4"], 2),
        ],
    )
    sch = {row["label"]: row for row in rep["sweeps_scheme"]}
    add(
        "격자 선택 스윕: nearest_log 91.68/75.63 · ceil 91.40/75.14 · "
        "floor 91.68/75.63 (S30 2.06 셋 다)",
        _near(sch["scheme_nearest_log"]["B1"], 91.68, 0.02)
        and _near(sch["scheme_ceil"]["B1"], 91.40, 0.02)
        and _near(sch["scheme_ceil"]["B4"], 75.14, 0.02)
        and _near(sch["scheme_floor"]["B1"], 91.68, 0.02)
        and all(_near(sch[k]["S30"], 2.06, 0.02) for k in sch),
        [
            round(sch["scheme_nearest_log"]["B1"], 2),
            round(sch["scheme_ceil"]["B1"], 2),
            round(sch["scheme_floor"]["B1"], 2),
        ],
    )
    oq = {row["label"]: row for row in rep["sweeps_own_q"]}
    add(
        "자기 산포 문턱 스윕(적응): q50 83.76 → q90 94.73 → q95 95.15 → q99 95.38 → "
        "none 95.41(G3 3.55 실패) · G3 인정 0.20 → 64.50",
        _near(oq["own_q50"]["B1"], 83.76, 0.02)
        and _near(oq["own_q90"]["B1"], 94.73, 0.02)
        and _near(oq["own_q95"]["B1"], 95.15, 0.02)
        and _near(oq["own_q99"]["B1"], 95.38, 0.02)
        and _near(oq["own_none"]["B1"], 95.41, 0.02)
        and _near(oq["own_q50"]["G3_lv"], 0.20, 0.02)
        and _near(oq["own_none"]["G3_lv"], 64.50, 0.05)
        and oq["own_q95"]["G3"] <= 2.5
        and oq["own_none"]["G3"] > 2.5,
        [
            round(oq["own_q50"]["B1"], 2),
            round(oq["own_q95"]["B1"], 2),
            round(oq["own_none"]["G3"], 2),
        ],
    )
    bq = {row["label"]: row for row in rep["sweeps_bg_q"]}
    add(
        "배경 시간 산포 문턱 스윕(적응): q50 83.57 → q90 88.97 → q95 91.68 → "
        "q99 95.15 → none(G2 4.44 실패) · q99 마지막 통과 · G2 인정 2.53 → 24.04",
        _near(bq["bg_q50"]["B1"], 83.57, 0.02)
        and _near(bq["bg_q90"]["B1"], 88.97, 0.02)
        and _near(bq["bg_q95"]["B1"], 91.68, 0.02)
        and _near(bq["bg_q99"]["B1"], 95.15, 0.02)
        and _near(bq["bg_none"]["G2"], 4.44, 0.02)
        and _near(bq["bg_q50"]["G2_lv"], 2.53, 0.02)
        and _near(bq["bg_none"]["G2_lv"], 24.04, 0.05)
        and bq["bg_q99"]["G2"] <= 2.5
        and bq["bg_none"]["G2"] > 2.5,
        [
            round(bq["bg_q95"]["B1"], 2),
            round(bq["bg_q99"]["B1"], 2),
            round(bq["bg_q99"]["G2"], 2),
        ],
    )
    ea = {row["label"]: row for row in rep["sweeps_early"]}
    add(
        "이른 열람 완화 스윕: none/q95/q90 모두 B1 90.32 · B4 73.42 · G2 1.92 · "
        "G3 0.74 동일(탐지 inert) · G2 인정 11.66→17.61→23.33 · "
        "G3 인정 18.36→21.85→28.79",
        all(_near(ea[k]["B1"], 90.32, 0.02) for k in ea)
        and all(_near(ea[k]["B4"], 73.42, 0.02) for k in ea)
        and all(_near(ea[k]["G2"], 1.92, 0.02) for k in ea)
        and all(_near(ea[k]["G3"], 0.74, 0.02) for k in ea)
        and _near(ea["early_none"]["G2_lv"], 11.66, 0.02)
        and _near(ea["early_q95"]["G2_lv"], 17.61, 0.02)
        and _near(ea["early_q90"]["G2_lv"], 23.33, 0.02)
        and _near(ea["early_none"]["G3_lv"], 18.36, 0.02)
        and _near(ea["early_q95"]["G3_lv"], 21.85, 0.02)
        and _near(ea["early_q90"]["G3_lv"], 28.79, 0.02),
        [
            round(ea["early_none"]["G2_lv"], 1),
            round(ea["early_q95"]["G2_lv"], 1),
            round(ea["early_q90"]["G2_lv"], 1),
        ],
    )
    af = {row["label"]: row for row in rep["sweeps_adapt_from"]}
    add(
        "적응 시작 열람 스윕: from_2..from_6 모두 B1 95.15 · B4 79.78 · G2 2.39 "
        "(문턱이 실제로 갈리는 것은 열람 6~7) · G3 인정 14.58 → 22.67",
        all(_near(af[f"from_{f}"]["B1"], 95.15, 0.02) for f in (2, 3, 4, 5, 6))
        and all(_near(af[f"from_{f}"]["B4"], 79.78, 0.02) for f in (2, 3, 4, 5, 6))
        and all(_near(af[f"from_{f}"]["G2"], 2.39, 0.02) for f in (2, 3, 4, 5, 6))
        and _near(af["from_2"]["G3_lv"], 14.58, 0.02)
        and _near(af["from_6"]["G3_lv"], 22.67, 0.05),
        [
            round(af["from_2"]["G3_lv"], 2),
            round(af["from_6"]["G3_lv"], 2),
        ],
    )
    ex = ev["extra_rows"]
    add(
        "참고 변형: Q95 5/8 (B1 91.68 · G2 1.96) · CEIL 6/8 (B1 94.98) · "
        "FLOOR 5/8 (G2 2.59) · BG 6/8 (B1 94.96) · OWN 5/8 · OWNQ90 5/8 · "
        "OWNQ99 6/8 (G3 1.59) · GUARD 5/8 (B1 85.87)",
        ex["EB_X_ACDGLRS_AR_Q95"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_Q95"), 91.68, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_Q95"), 1.96, 0.02)
        and ex["EB_X_ACDGLRS_AR_CEIL"]["passed"] == 6
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_CEIL"), 94.98, 0.02)
        and ex["EB_X_ACDGLRS_AR_FLOOR"]["passed"] == 5
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_FLOOR"), 2.59, 0.02)
        and ex["EB_X_ACDGLRS_AR_BG"]["passed"] == 6
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_BG"), 94.96, 0.02)
        and ex["EB_X_ACDGLRS_AR_OWN"]["passed"] == 5
        and ex["EB_X_ACDGLRS_AR_OWNQ90"]["passed"] == 5
        and ex["EB_X_ACDGLRS_AR_OWNQ99"]["passed"] == 6
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_OWNQ99"), 1.59, 0.02)
        and ex["EB_X_ACDGLRS_AR_GUARD"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_GUARD"), 85.87, 0.02),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR_Q95"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR_CEIL"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR_BG"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGLRS_AR_OWNQ99"), 2),
        ],
    )
    add(
        "이른 열람 참고 변형 E95·E90 은 #32 와 완전히 동일(5/8) · AR_E95 도 AR 과 동일 "
        "(6/8) · LV(수준 적응만) 5/8 (B1 93.74 · B4 77.54) · ALL·F5·F6 6/8",
        ex["EB_X_ACDGLRS_E95"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_E95"), 90.32, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_E95"), 73.42, 0.02)
        and ex["EB_X_ACDGLRS_E90"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_E90"), 90.32, 0.02)
        and ex["EB_X_ACDGLRS_AR_E95"]["passed"] == 6
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_E95"), 95.15, 0.02)
        and ex["EB_X_ACDGLRS_AR_LV"]["passed"] == 5
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_LV"), 93.74, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_LV"), 77.54, 0.02)
        and ex["EB_X_ACDGLRS_AR_ALL"]["passed"] == 6
        and ex["EB_X_ACDGLRS_AR_F5"]["passed"] == 6
        and ex["EB_X_ACDGLRS_AR_F6"]["passed"] == 6,
        [
            round(_pct(rep, "B1", "EB_X_ACDGLRS_E95"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGLRS_AR_LV"), 2),
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR_LV"), 2),
        ],
    )
    add(
        "#31 EB_X_ACDGLR 5/8 (B1 88.55 · B4 71.15 · G2 1.79 · G3 2.12 · B3w 0.82 · "
        "절감 3.08) · #30 EB_X_ACDGC 5/8 (B1 81.79 · B4 61.16 · G2 1.58 · G3 0.65 · "
        "절감 2.25)",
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
        and _near(rel["EB_X_ACDGC"]["savings"], 2.25, 0.02),
        [
            round(_pct(rep, "B1", "EB_X_ACDGLR"), 2),
            round(_pct(rep, "B1", "EB_X_ACDGC"), 2),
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
        "무선 FW QA #33 — 배경 비율에 맞춘 적응 문턱 (9×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D33.N_MAX}런 = {D33.N_MAX * D33.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"#33 배경 비율 격자 {rep['rate_grid']} × {rep['rate_reps']:,} 스트림"
        f"(시드 {rep['rate_seed']}) · 관측 배경 비율 {rep['rate_scheme']} · "
        f"적응 배경 시간 산포 {rep['ar_quiet_q']} · 자기 시간 산포 {rep['ar_own_q']} · "
        f"배경 수준 {100.0 * rep['bg_level']:.1f} % · 수준 돌출 {rep['level_q']} · "
        f"평탄화 {rep['lv_smooth']}"
    )
    lo.append("")
    lo.append("기준 (#18~#32 와 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in D33.METHODS:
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
    for m in D33.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<24}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("")
    lo.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"9규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D33.ALL_METHODS:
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
        + " ".join(f"{m.replace('EB_X_', ''):>14}" for m in D33.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D33.METHODS:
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
    for m in D33.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<22}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "배경 비율 진단 — 기준 #32 인정 vs 적응(#33) 인정 스트림 % · 열람별(2..7) · "
        "열람 7 격자 버킷 분포(0.5/1.0/1.5/2.0 %)"
    )
    for s in D33.PROFILE_SCENARIOS:
        p = rep["rate_profile"][s]
        by_b = " ".join(f"{p['base_by_look'][str(i)]:4.1f}" for i in range(2, 8))
        by_a = " ".join(f"{p['ad_by_look'][str(i)]:4.1f}" for i in range(2, 8))
        bk = p["bucket_share_by_look"]["7"]
        lo.append(
            f"  {s:<3} 기준 {p['base_stream_pct']:5.1f}% → "
            f"적응 {p['ad_stream_pct']:5.1f}% "
            f"| 기준 열람 {by_b} | 적응 열람 {by_a} "
            f"| 버킷7 {bk['0.005']:4.1f}/{bk['0.010']:4.1f}/{bk['0.015']:4.1f}/"
            f"{bk['0.020']:4.1f}%"
        )
    lo.append("")
    lo.append("배경 비율 격자 문턱 (비율별 · 열람 2..7):")
    for stat, lab in (("lv", "q99"), ("yt", "q95"), ("yc", "q95"), ("own", "q95")):
        lo.append(f"  {stat} {lab}:")
        for i in range(D33.MIN_LOOK, len(D33.LOOKS)):
            vals = " ".join(
                f"{100.0 * float(rate):4.1f}%={_cal(rep, rate, str(i), stat, lab):6.2f}"
                for rate in ("0.005", "0.01", "0.015", "0.02")
            )
            lo.append(f"    L{i} n={int(D33.LOOKS[i]):>3}  {vals}")
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D33.METHODS)
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in D33.METHODS)
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in D33.METHODS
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
                f"인정 G2 {row['G2_lv']:5.1f} G3 {row['G3_lv']:5.1f} "
                f"B1 {row['B1_lv']:5.1f}"
            )

    sweep_block(
        "scheme", "운용점 스윕 — 격자 선택 규칙 (적응 배경 q0.99 · 자기 q0.95):"
    )
    sweep_block("scope", "적응 범위 (없음·배경·자기·둘 다·셋 다):")
    sweep_block("own_q", "자기 시간 산포 문턱 own_q (적응 배경 q0.99):")
    sweep_block("bg_q", "배경 시간 산포 문턱 bg_q (적응 · 자기 q0.95):")
    sweep_block("adapt_from", "적응 시작 열람 (적응 배경 q0.99 · 자기 q0.95):")
    sweep_block("early", "이른 열람 완화 (적응 없음 · #32 골격):")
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
        "참고 — #33 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
    )
    lo.append("")
    lo.append("수치 계약 (#33 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D33.METHOD_LABELS[m]}  [{D33.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="bg_rate_adaptive.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day33" / "run.json"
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
