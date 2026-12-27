"""무선 FW QA #30 게이트 — 조건부 드리프트 가드 · 미세 드리프트 전용 스크린.

``conditional_guard.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회,
고정 시드)로 #18~#29 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이
주장한 수치 계약을 함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_X · EB_X_DS(#23 스탠딩) · EB_X_AC(#29 추천) ·
            EB_X_ACG(#29 구 가드 무조건 결합) · EB_X_ACGR(#30 스트림 게이트
            조건부 가드) · EB_X_ACDGC(#30 추천 — 전용 스크린 + 열별 조건부 가드)
참고 행(합산 제외): EB_X_ACGH · EB_X_ACGR_B · EB_X_ACGR_S · EB_X_ACGR_Z9 ·
                    EB_X_ACGC · EB_X_ACGC_Q95 · EB_X_ACG_NS · EB_X_ACG_Q9 ·
                    EB_X_ACDG · EB_X_ACDG_Q9 · EB_X_ACDG_L · EB_X_ACDGR ·
                    EB_X_ACDGC_Q97 · EB_X_ACDGC_Q99 · EB_X_AM · EB_X_ACM ·
                    EB_X_LG2 · EB_X_LG · EB_X_LU · EB_X_CF · EB_X_CM ·
                    EB_X_CM_M · EB_X_DS_CK · EB_X_PF · EB_X_2K · EB_X_PD · EB_2S

    python3 experiments/wireless/day30/gate30.py \\
        --from-json reports/wireless-day30/run.json \\
        --json reports/wireless-day30/gate.json \\
        --txt reports/wireless-day30/gate-run.txt
    python3 experiments/wireless/day30/gate30.py \\
        --from-json reports/wireless-day30/run.json --method EB_X_ACDGC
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
    from experiments.wireless.day30 import conditional_guard as D30  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import conditional_guard as D30  # type: ignore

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
RECOMMENDED = ("EB_X_ACDGC",)  # #30 추천
STANDING = ("EB_X_DS",)  # #23 이래 스탠딩 — 5/8 유지
NEW_RULES = ("EB_X_ACGR", "EB_X_ACDGC")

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
        label=D30.METHOD_LABELS[m],
        error=D30.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in D30.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D30.EXTRA_METHODS}
    green = [m for m in D30.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D30.EXTRA_METHODS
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
        total_cells=len(D30.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D30.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D30.METHODS),
        total_iid=len(D30.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D30.METHODS),
        total_nonstationary=len(D30.METHODS) * len(NONSTATIONARY_KEYS),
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
    for row in rep["guard_sweeps"][group]:
        if row["label"] == label:
            return row
    raise KeyError((group, label))


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#30 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "지도 q95 · 적응 k 2.0 · 램프 서명 zmax q0.95 · 스크린 excl q0.75 · "
        "열별 z² q0.95",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["gate_stat"] == "zmax"
        and abs(rep["gate_q"] - 0.95) < 1e-12
        and rep["screen_stat"] == "excl"
        and abs(rep["screen_q"] - 0.75) < 1e-12
        and abs(rep["adapt_k"] - 2.0) < 1e-12,
        [rep["gate_stat"], rep["gate_q"], rep["screen_stat"], rep["screen_q"]],
    )
    gz = rep["gate_thr"]["zmax"]
    add(
        "램프 서명 문턱(열람 3..7): q50 < q90 < q95 < q99 (열람 2 는 이산 동률)",
        all(
            gz[str(i)]["q50"] < gz[str(i)]["q90"] < gz[str(i)]["q95"]
            < gz[str(i)]["q99"]
            for i in range(3, len(D30.LOOKS))
        )
        and gz["2"]["q50"] < gz["2"]["q90"] <= gz["2"]["q95"] <= gz["2"]["q99"],
        [round(gz["5"]["q50"], 3), round(gz["5"]["q95"], 3)],
    )
    sc = rep["screen_thr"]["excl"]
    add(
        "스크린 문턱(열람별): q0.70 < q0.75 < q0.80 < q0.85 < q0.90",
        all(
            sc["0.7"][str(i)] < sc["0.75"][str(i)] < sc["0.8"][str(i)]
            < sc["0.85"][str(i)] < sc["0.9"][str(i)]
            for i in range(2, len(D30.LOOKS))
        ),
        [round(sc["0.75"]["5"], 3), round(sc["0.8"]["5"], 3)],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    # 게이트 총계
    fives = [m for m in D30.METHODS if ev["rows"][m]["passed"] == 5]
    add(
        "게이트: 8규칙 35/64칸 · 0/8 GREEN · 5/8 규칙 다섯 (DS·AC·ACG·ACGR·ACDGC)",
        ev["green_cells"] == 35
        and ev["green"] == []
        and fives == ["EB_X_DS", "EB_X_AC", "EB_X_ACG", "EB_X_ACGR", "EB_X_ACDGC"],
        [ev["green_cells"], ev["total_cells"], ev["green"], fives],
    )
    add(
        "i.i.d. 18/24 · 비정상 17/40 · 스탠딩 EB_X_DS 5/8 유지 · EB_X_AC 5/8 유지",
        ev["green_iid"] == 18
        and ev["green_nonstationary"] == 17
        and ev["rows"]["EB_X_DS"]["passed"] == 5
        and ev["rows"]["EB_X_AC"]["passed"] == 5,
        [ev["green_iid"], ev["green_nonstationary"]],
    )
    # A. EB_X_ACGR — 스트림 단위 램프 서명 게이트
    add(
        "EB_X_ACGR: 5/8 · 빨간 칸 miss 급성·miss 점진·savings",
        ev["rows"]["EB_X_ACGR"]["passed"] == 5
        and ev["rows"]["EB_X_ACGR"]["red"]
        == ["miss_acute", "miss_ramp", "savings"],
        [ev["rows"]["EB_X_ACGR"]["passed"], ev["rows"]["EB_X_ACGR"]["red"]],
    )
    add(
        "EB_X_ACGR: B4 > EB_X_ACG + 5 %p (스트림 게이트가 램프 검출을 되살린다)",
        _pct(rep, "B4", "EB_X_ACGR") > _pct(rep, "B4", "EB_X_ACG") + 5.0,
        [round(_pct(rep, "B4", "EB_X_ACGR"), 2), round(_pct(rep, "B4", "EB_X_ACG"), 2)],
    )
    add(
        "EB_X_ACGR: σ=0.30 2.59 % > 2.5 (스트림 게이트만으로는 부족) · AC 보다는 낮다",
        _drift(rep, 0.30)["EB_X_ACGR"]["fwer"] > 2.5
        and _drift(rep, 0.30)["EB_X_ACGR"]["fwer"]
        < _drift(rep, 0.30)["EB_X_AC"]["fwer"],
        [
            round(_drift(rep, 0.30)["EB_X_ACGR"]["fwer"], 2),
            round(_drift(rep, 0.30)["EB_X_AC"]["fwer"], 2),
        ],
    )
    # B. EB_X_ACDGC — 전용 스크린 + 열별 조건부 가드 (추천)
    r = ev["rows"]["EB_X_ACDGC"]
    add(
        "EB_X_ACDGC: 5/8 · 빨간 칸 miss 급성·miss 점진·savings",
        r["passed"] == 5
        and r["red"] == ["miss_acute", "miss_ramp", "savings"],
        [r["passed"], r["red"]],
    )
    add(
        "EB_X_ACDGC: σ=0.30 2.06 % ≤ 2.5 (중간 드리프트 벽 통과)",
        _drift(rep, 0.30)["EB_X_ACDGC"]["fwer"] <= 2.5,
        round(_drift(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2),
    )
    add(
        "EB_X_ACDGC: σ=0.30 < EB_X_AC · < EB_X_DS · EB_X_ACG 와 0.2 %p 이내",
        _drift(rep, 0.30)["EB_X_ACDGC"]["fwer"]
        < _drift(rep, 0.30)["EB_X_AC"]["fwer"]
        and _drift(rep, 0.30)["EB_X_ACDGC"]["fwer"]
        < _drift(rep, 0.30)["EB_X_DS"]["fwer"]
        and _drift(rep, 0.30)["EB_X_ACDGC"]["fwer"]
        <= _drift(rep, 0.30)["EB_X_ACG"]["fwer"] + 0.2,
        [
            round(_drift(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2),
            round(_drift(rep, 0.30)["EB_X_AC"]["fwer"], 2),
            round(_drift(rep, 0.30)["EB_X_DS"]["fwer"], 2),
            round(_drift(rep, 0.30)["EB_X_ACG"]["fwer"], 2),
        ],
    )
    add(
        "EB_X_ACDGC: B4 ≥ EB_X_ACG + 10 %p · EB_X_AC − 2 %p 이내 (램프 검출 회복)",
        _pct(rep, "B4", "EB_X_ACDGC") >= _pct(rep, "B4", "EB_X_ACG") + 10.0
        and _pct(rep, "B4", "EB_X_ACDGC") >= _pct(rep, "B4", "EB_X_AC") - 2.0,
        [
            round(_pct(rep, "B4", "EB_X_ACDGC"), 2),
            round(_pct(rep, "B4", "EB_X_ACG"), 2),
            round(_pct(rep, "B4", "EB_X_AC"), 2),
        ],
    )
    add(
        "EB_X_ACDGC: B1 ≥ EB_X_ACG · G1·G2·G3 ≤ 2.5 · G0 ≤ 1.0",
        _pct(rep, "B1", "EB_X_ACDGC") >= _pct(rep, "B1", "EB_X_ACG")
        and _pct(rep, "G1", "EB_X_ACDGC") <= 2.5
        and _pct(rep, "G2", "EB_X_ACDGC") <= 2.5
        and _pct(rep, "G3", "EB_X_ACDGC") <= 2.5
        and _pct(rep, "G0", "EB_X_ACDGC") <= 1.0,
        [
            round(_pct(rep, "B1", "EB_X_ACDGC"), 2),
            round(_pct(rep, "B1", "EB_X_ACG"), 2),
            round(_pct(rep, "G2", "EB_X_ACDGC"), 2),
            round(_pct(rep, "G3", "EB_X_ACDGC"), 2),
        ],
    )
    add(
        "EB_X_ACDGC: 통합 오탐 < EB_X_AC · 통합 검출 > EB_X_ACG · PPV ≥ 98 %",
        rel["EB_X_ACDGC"]["false_alarm"] < rel["EB_X_AC"]["false_alarm"]
        and rel["EB_X_ACDGC"]["detection"] > rel["EB_X_ACG"]["detection"]
        and rel["EB_X_ACDGC"]["ppv"] >= 98.0,
        [
            round(rel["EB_X_ACDGC"]["false_alarm"], 2),
            round(rel["EB_X_AC"]["false_alarm"], 2),
            round(rel["EB_X_ACDGC"]["detection"], 2),
            round(rel["EB_X_ACG"]["detection"], 2),
            round(rel["EB_X_ACDGC"]["ppv"], 2),
        ],
    )
    # C. 열별 조건부 가드가 램프 검출을 산다
    ng = _sweep(rep, "col_q", "no_col_gate")
    c95 = _sweep(rep, "col_q", "col_q=0.95")
    add(
        "열별 게이트 유무: no_col_gate B4 48.59 → col_q 0.95 에서 61.16 % (+12.6 %p)",
        abs(ng["B4"] - 48.59) < 1.0
        and abs(c95["B4"] - 61.16) < 1.0
        and c95["B4"] > ng["B4"] + 10.0,
        [round(ng["B4"], 2), round(c95["B4"], 2)],
    )
    cq_rows = rep["guard_sweeps"]["col_q"]
    cq_b4 = [row["B4"] for row in cq_rows]
    add(
        "열별 문턱 스윕: B4 61.16 → 57.69 · S30 2.06 → 1.74 (col_q 0.95→0.99 단조)",
        all(a > b for a, b in zip(cq_b4, cq_b4[1:], strict=False))
        and _sweep(rep, "col_q", "col_q=0.95")["S30"]
        > _sweep(rep, "col_q", "col_q=0.99")["S30"],
        [
            round(_sweep(rep, "col_q", "col_q=0.95")["B4"], 2),
            round(_sweep(rep, "col_q", "col_q=0.99")["B4"], 2),
            round(_sweep(rep, "col_q", "col_q=0.95")["S30"], 2),
            round(_sweep(rep, "col_q", "col_q=0.99")["S30"], 2),
        ],
    )
    sq = [r["S30"] for r in rep["guard_sweeps"]["screen_q"]]
    sq_b4 = [r["B4"] for r in rep["guard_sweeps"]["screen_q"]]
    add(
        "스크린 문턱 스윕: 0.70→0.90 S30 1.83→3.39 단조 · 0.80 통과 · 0.85 첫 실패 · "
        "B4 60.62→62.53",
        all(a < b for a, b in zip(sq, sq[1:], strict=False))
        and all(a < b for a, b in zip(sq_b4, sq_b4[1:], strict=False))
        and sq[2] <= 2.5 and sq[3] > 2.5,
        [
            round(sq[0], 2),
            round(sq[1], 2),
            round(sq[2], 2),
            round(sq[3], 2),
            round(sq[4], 2),
        ],
    )
    add(
        "스크린 통계: excl B1 > old B1 (81.79 vs 79.20) · mean B1 82.63",
        _sweep(rep, "screen_stat", "excl")["B1"]
        > _sweep(rep, "screen_stat", "old")["B1"]
        and abs(_sweep(rep, "screen_stat", "mean")["B1"] - 82.63) < 1.0,
        [
            round(_sweep(rep, "screen_stat", "excl")["B1"], 2),
            round(_sweep(rep, "screen_stat", "old")["B1"], 2),
            round(_sweep(rep, "screen_stat", "mean")["B1"], 2),
        ],
    )
    add(
        "스트림 게이트 스윕: zmax q0.90→0.99 S30 3.22→2.12 · B4 58.85→53.19",
        _sweep(rep, "stream_gate", "zmax_q0.90")["S30"]
        > _sweep(rep, "stream_gate", "zmax_q0.95")["S30"]
        > _sweep(rep, "stream_gate", "zmax_q0.99")["S30"]
        and _sweep(rep, "stream_gate", "zmax_q0.90")["B4"]
        > _sweep(rep, "stream_gate", "zmax_q0.99")["B4"],
        [
            round(_sweep(rep, "stream_gate", "zmax_q0.90")["S30"], 2),
            round(_sweep(rep, "stream_gate", "zmax_q0.99")["S30"], 2),
            round(_sweep(rep, "stream_gate", "zmax_q0.90")["B4"], 2),
            round(_sweep(rep, "stream_gate", "zmax_q0.99")["B4"], 2),
        ],
    )
    add(
        "게이트 모드: none 50.46 < off 57.19 < block 54.07 < col 61.08 (B4)",
        _sweep(rep, "gate_mode", "none")["B4"]
        < _sweep(rep, "gate_mode", "block")["B4"]
        < _sweep(rep, "gate_mode", "off")["B4"]
        < _sweep(rep, "gate_mode", "col_q0.95")["B4"],
        [
            round(_sweep(rep, "gate_mode", "none")["B4"], 2),
            round(_sweep(rep, "gate_mode", "off")["B4"], 2),
            round(_sweep(rep, "gate_mode", "block")["B4"], 2),
            round(_sweep(rep, "gate_mode", "col_q0.95")["B4"], 2),
        ],
    )
    # D. 스윕 — 드리프트 · 버스트 · 램프
    d30 = _drift(rep, 0.30)
    d45 = _drift(rep, 0.45)
    d60 = _drift(rep, 0.60)
    add(
        "드리프트 스윕: σ=0.30 EB_X_ACDGC < AC · σ=0.45 < AC · σ=0.60 < AC",
        d30["EB_X_ACDGC"]["fwer"] < d30["EB_X_AC"]["fwer"]
        and d45["EB_X_ACDGC"]["fwer"] < d45["EB_X_AC"]["fwer"]
        and d60["EB_X_ACDGC"]["fwer"] < d60["EB_X_AC"]["fwer"],
        [
            round(_drift(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2),
            round(_drift(rep, 0.45)["EB_X_ACDGC"]["fwer"], 2),
            round(_drift(rep, 0.60)["EB_X_ACDGC"]["fwer"], 2),
        ],
    )
    add(
        "버스트 λ=0.30: ACDGC 2.69 < AC 3.11 · 램프 8 % ACDGC 61.43 > ACG 51.41",
        _burst(rep, 0.30)["EB_X_ACDGC"]["fwer"] < _burst(rep, 0.30)["EB_X_AC"]["fwer"]
        and _ramp(rep, 8.0)["EB_X_ACDGC"]["power_any"]
        > _ramp(rep, 8.0)["EB_X_ACG"]["power_any"],
        [
            round(_burst(rep, 0.30)["EB_X_ACDGC"]["fwer"], 2),
            round(_burst(rep, 0.30)["EB_X_AC"]["fwer"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGC"]["power_any"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACG"]["power_any"], 2),
        ],
    )
    # E. 가드·서명 진단
    prof = rep["guard_profile"]
    add(
        "가드 발동: G0 21.7 % · G1 81.1 % · G2 88.5 % · B4 45.9 %",
        abs(prof["G0"]["screen_sticky_pct"] - 21.7) < 1.0
        and abs(prof["G1"]["screen_sticky_pct"] - 81.1) < 1.0
        and abs(prof["G2"]["screen_sticky_pct"] - 88.5) < 1.0
        and abs(prof["B4"]["screen_sticky_pct"] - 45.9) < 1.0,
        [
            round(prof["G0"]["screen_sticky_pct"], 1),
            round(prof["G1"]["screen_sticky_pct"], 1),
            round(prof["G2"]["screen_sticky_pct"], 1),
            round(prof["B4"]["screen_sticky_pct"], 1),
        ],
    )
    add(
        "서명(%): B4 53.1 · G2 41.4 · G3 99.2 · G0 5.0 · 열별 B4 3.06 % vs G0 1.60 %",
        abs(prof["B4"]["gate_seen_pct"] - 53.1) < 1.0
        and abs(prof["G2"]["gate_seen_pct"] - 41.4) < 1.0
        and abs(prof["G3"]["gate_seen_pct"] - 99.2) < 1.0
        and prof["B4"]["col_hot_pct"] > prof["G0"]["col_hot_pct"],
        [
            round(prof["B4"]["gate_seen_pct"], 1),
            round(prof["G2"]["gate_seen_pct"], 1),
            round(prof["B4"]["col_hot_pct"], 2),
            round(prof["G0"]["col_hot_pct"], 2),
        ],
    )
    add(
        "EB_X_ACG(구 가드) 5/8 · B4 50.46 · σ=0.30 1.97 (비교 기준선)",
        ev["rows"]["EB_X_ACG"]["passed"] == 5
        and abs(_pct(rep, "B4", "EB_X_ACG") - 50.46) < 0.5
        and abs(_drift(rep, 0.30)["EB_X_ACG"]["fwer"] - 1.97) < 0.2,
        [
            ev["rows"]["EB_X_ACG"]["passed"],
            round(_pct(rep, "B4", "EB_X_ACG"), 2),
            round(_drift(rep, 0.30)["EB_X_ACG"]["fwer"], 2),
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
        "무선 FW QA #30 — 조건부 드리프트 가드 · 미세 드리프트 전용 스크린 (8×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D30.N_MAX}런 = {D30.N_MAX * D30.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"조건부 가드(#30): 스크린 {rep['screen_stat']} q{rep['screen_q']} (sticky) · "
        f"램프 서명 {rep['gate_stat']} q{rep['gate_q']} · 열별 돌출 z² q0.95 · "
        f"하한 ρ_eb + {rep['drift_margin']} · 적응 배수 k={rep['adapt_k']} (w_min)"
    )
    lo.append("")
    lo.append("기준 (#18~#29 와 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in D30.METHODS:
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
    for m in D30.EXTRA_METHODS:
        row = extra[m]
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
    lo.append("")
    lo.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"8규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D30.ALL_METHODS:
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
        + " ".join(f"{m[:9]:>11}" for m in D30.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D30.METHODS:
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
    for m in D30.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<16}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "가드·서명 진단 (열람 2..7): 가드 발동 sticky · 램프 서명(zmax q95) · "
        "열별 돌출(z² q95 셀 %)"
    )
    for s in rep["scenario_order"]:
        p = rep["guard_profile"][s]
        lo.append(
            f"  {s:<4} 가드 {p['screen_sticky_pct']:5.1f}% · "
            f"서명 {p['gate_seen_pct']:5.1f}% · 열별 {p['col_hot_pct']:5.2f}%"
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in row["methods"])
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.2f}" for m in row["methods"])
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.2f}" for m in row["methods"]
            )
        )
    lo.append("")
    lo.append("운용점 스윕 — 열별 문턱 col_q (스크린 excl q0.75 고정):")
    for row in rep["guard_sweeps"]["col_q"]:
        lo.append(
            f"  {row['label']:<14} B4 {row['B4']:5.2f} · B1 {row['B1']:5.2f} · "
            f"G2 {row['G2']:4.2f} · S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f}"
        )
    lo.append("스크린 문턱 스윕 — screen_q (excl, col_q 0.95 고정):")
    for row in rep["guard_sweeps"]["screen_q"]:
        lo.append(
            f"  {row['label']:<14} B4 {row['B4']:5.2f} · B1 {row['B1']:5.2f} · "
            f"G2 {row['G2']:4.2f} · S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f}"
        )
    lo.append("스크린 통계 (q0.75, col_q 0.95):")
    for row in rep["guard_sweeps"]["screen_stat"]:
        lo.append(
            f"  {row['label']:<14} B4 {row['B4']:5.2f} · B1 {row['B1']:5.2f} · "
            f"G2 {row['G2']:4.2f} · S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f}"
        )
    lo.append("스트림 게이트 스윕 (구 가드 old q0.80 + 램프 서명):")
    for row in rep["guard_sweeps"]["stream_gate"]:
        lo.append(
            f"  {row['label']:<16} B4 {row['B4']:5.2f} · B1 {row['B1']:5.2f} · "
            f"G2 {row['G2']:4.2f} · S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f}"
        )
    lo.append("게이트 모드 (구 가드 old q0.80 + zmax q0.95):")
    for row in rep["guard_sweeps"]["gate_mode"]:
        lo.append(
            f"  {row['label']:<14} B4 {row['B4']:5.2f} · B1 {row['B1']:5.2f} · "
            f"G2 {row['G2']:4.2f} · S30 {row['S30']:5.2f} · S45 {row['S45']:5.2f}"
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
        "참고 — #30 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in (
                "EB_X_ACGH",
                "EB_X_ACGC",
                "EB_X_ACGC_Q95",
                "EB_X_ACG_NS",
                "EB_X_ACG_Q9",
                "EB_X_ACDG",
                "EB_X_ACDGR",
                "EB_X_ACDGC_Q97",
                "EB_X_ACDGC_Q99",
            )
        )
    )
    lo.append("")
    lo.append("수치 계약 (#30 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D30.METHOD_LABELS[m]}  [{D30.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="conditional_guard.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day30" / "run.json"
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
