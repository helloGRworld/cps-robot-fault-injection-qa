"""무선 FW QA #29 게이트 — 적응 배수(w_min · P_D) · 버스트 스위치 지표별 전환.

``adaptive_floor.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회,
고정 시드)로 #18~#28 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이
주장한 수치 계약을 함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 스탠딩) ·
            EB_X_AM(#29 P_D 적응 배수) · EB_X_AC(#29 w_min 적응 배수) ·
            EB_X_ACM(#29 w_min 적응 배수 + 버스트 지표별 교체)
참고 행(합산 제외): EB_X_AM1 · EB_X_AM3 · EB_X_AMR · EB_X_AC1 · EB_X_AC3 ·
                    EB_X_ACR · EB_X_LG2 · EB_X_LG2R · EB_X_LG2M · EB_X_ACG ·
                    EB_X_LG2G · EB_X_AMG · EB_X_LG · EB_X_LU · EB_X_CF ·
                    EB_X_CM · EB_X_CM_M · EB_X_DS_CK · EB_X_PF · EB_X_2K ·
                    EB_X_PD · EB_2S

    python3 experiments/wireless/day29/gate29.py \\
        --from-json reports/wireless-day29/run.json \\
        --json reports/wireless-day29/gate.json \\
        --txt reports/wireless-day29/gate-run.txt
    python3 experiments/wireless/day29/gate29.py \\
        --from-json reports/wireless-day29/run.json --method EB_X_AC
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
    from experiments.wireless.day29 import adaptive_floor as SP29  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import adaptive_floor as SP29  # type: ignore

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
RECOMMENDED = ("EB_X_AC",)  # #29 추천 — 5/8, EB_X_LG2 대비 G2·G3·B1·오탐·검출
STANDING = ("EB_X_DS",)  # #23 이래 스탠딩 — 5/8 유지
NEW_RULES = ("EB_X_AM", "EB_X_AC", "EB_X_ACM")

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
        label=SP29.METHOD_LABELS[m],
        error=SP29.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in SP29.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in SP29.EXTRA_METHODS}
    green = [m for m in SP29.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in SP29.EXTRA_METHODS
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
        total_cells=len(SP29.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SP29.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SP29.METHODS),
        total_iid=len(SP29.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SP29.METHODS),
        total_nonstationary=len(SP29.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return float(g["p_block"] if rep["grid"][scn]["good"] else g["power_any"])


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#29 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "지도 q95 · 적응 k 2.0 · wmin·pd · 열람 2부터 · LOO 정보 지표 ≥ 5",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["adapt_stats"] == ["wmin", "pd"]
        and rep["screen_min_look"] == 2
        and rep["min_loo_info"] == 5,
        [rep["map_top"], rep["adapt_k"], rep["adapt_stats"], rep["min_loo_info"]],
    )
    loo_thr = rep["loo_thr"]
    add(
        "후보 제외 지도 문턱 열람별 q50 < q90 < q95 < q99",
        all(
            loo_thr[str(i)]["q50"]
            < loo_thr[str(i)]["q90"]
            < loo_thr[str(i)]["q95"]
            < loo_thr[str(i)]["q99"]
            for i in range(2, len(SP29.LOOKS))
        ),
        [round(loo_thr["5"]["q50"], 4), round(loo_thr["5"]["q95"], 4)],
    )
    ev = evaluate(rep)
    rel = rep["reliability"]
    # A. EB_X_AC — w_min 적응 배수 (추천)
    add(
        "EB_X_AC: 5/8 (빨간 칸 miss 급성·miss 점진·savings)",
        ev["rows"]["EB_X_AC"]["passed"] == 5
        and ev["rows"]["EB_X_AC"]["red"] == ["miss_acute", "miss_ramp", "savings"],
        [ev["rows"]["EB_X_AC"]["passed"], ev["rows"]["EB_X_AC"]["red"]],
    )
    add(
        "EB_X_AC: G2 ≤ 2.5 · G3 ≤ 2.5 · G1 ≤ 2.5",
        _pct(rep, "G2", "EB_X_AC") <= 2.5
        and _pct(rep, "G3", "EB_X_AC") <= 2.5
        and _pct(rep, "G1", "EB_X_AC") <= 2.5,
        [
            round(_pct(rep, "G2", "EB_X_AC"), 2),
            round(_pct(rep, "G3", "EB_X_AC"), 2),
            round(_pct(rep, "G1", "EB_X_AC"), 2),
        ],
    )
    add(
        "EB_X_AC: G2 < EB_X_LG2 · G3 < EB_X_LG2 (고정 배수 2 를 이긴다)",
        _pct(rep, "G2", "EB_X_AC") < _pct(rep, "G2", "EB_X_LG2")
        and _pct(rep, "G3", "EB_X_AC") < _pct(rep, "G3", "EB_X_LG2"),
        [
            round(_pct(rep, "G2", "EB_X_AC"), 2),
            round(_pct(rep, "G2", "EB_X_LG2"), 2),
            round(_pct(rep, "G3", "EB_X_AC"), 2),
            round(_pct(rep, "G3", "EB_X_LG2"), 2),
        ],
    )
    add(
        "EB_X_AC: B1 ≥ EB_X_LG2 · B4 ≥ EB_X_LG2 − 0.1 %p (검출 유지)",
        _pct(rep, "B1", "EB_X_AC") >= _pct(rep, "B1", "EB_X_LG2")
        and _pct(rep, "B4", "EB_X_AC") >= _pct(rep, "B4", "EB_X_LG2") - 0.1,
        [
            round(_pct(rep, "B1", "EB_X_AC"), 2),
            round(_pct(rep, "B1", "EB_X_LG2"), 2),
            round(_pct(rep, "B4", "EB_X_AC"), 2),
            round(_pct(rep, "B4", "EB_X_LG2"), 2),
        ],
    )
    add(
        "EB_X_AC: 통합 오탐 < EB_X_LG2 · 통합 검출 > EB_X_LG2",
        rel["EB_X_AC"]["false_alarm"] < rel["EB_X_LG2"]["false_alarm"]
        and rel["EB_X_AC"]["detection"] > rel["EB_X_LG2"]["detection"],
        [
            round(rel["EB_X_AC"]["false_alarm"], 2),
            round(rel["EB_X_LG2"]["false_alarm"], 2),
            round(rel["EB_X_AC"]["detection"], 2),
            round(rel["EB_X_LG2"]["detection"], 2),
        ],
    )
    # B. EB_X_AM — P_D 적응 배수
    add(
        "EB_X_AM: G2 < EB_X_LG2 (P_D 적응 배수가 α drift 를 더 깎는다)",
        _pct(rep, "G2", "EB_X_AM") < _pct(rep, "G2", "EB_X_LG2"),
        [round(_pct(rep, "G2", "EB_X_AM"), 2), round(_pct(rep, "G2", "EB_X_LG2"), 2)],
    )
    add(
        "EB_X_AM: B1 < LG2 · 통합 검출 < LG2 (드리프트 중심 배수의 검출 비용)",
        _pct(rep, "B1", "EB_X_AM") < _pct(rep, "B1", "EB_X_LG2")
        and rel["EB_X_AM"]["detection"] < rel["EB_X_LG2"]["detection"],
        [
            round(_pct(rep, "B1", "EB_X_AM"), 2),
            round(_pct(rep, "B1", "EB_X_LG2"), 2),
            round(rel["EB_X_AM"]["detection"], 2),
            round(rel["EB_X_LG2"]["detection"], 2),
        ],
    )
    add(
        "EB_X_AM: 5/8 · 빨간 칸 miss 급성·miss 점진·savings",
        ev["rows"]["EB_X_AM"]["passed"] == 5
        and ev["rows"]["EB_X_AM"]["red"] == ["miss_acute", "miss_ramp", "savings"],
        [ev["rows"]["EB_X_AM"]["passed"], ev["rows"]["EB_X_AM"]["red"]],
    )
    # C. EB_X_ACM — 버스트 스위치 지표별 교체
    add(
        "EB_X_ACM: B3 > EB_X_AC (지표별 교체가 회귀+버스트 검출을 되살린다)",
        _pct(rep, "B3", "EB_X_ACM") > _pct(rep, "B3", "EB_X_AC"),
        [round(_pct(rep, "B3", "EB_X_ACM"), 2), round(_pct(rep, "B3", "EB_X_AC"), 2)],
    )
    add(
        "EB_X_ACM: G3 > EB_X_AC · G3 ≤ 2.5 (버스트 차단의 대가)",
        _pct(rep, "G3", "EB_X_ACM") > _pct(rep, "G3", "EB_X_AC")
        and _pct(rep, "G3", "EB_X_ACM") <= 2.5,
        [round(_pct(rep, "G3", "EB_X_ACM"), 2), round(_pct(rep, "G3", "EB_X_AC"), 2)],
    )
    add(
        "EB_X_ACM: 통합 검출 > EB_X_AC · 통합 오탐 > EB_X_AC · 5/8",
        rel["EB_X_ACM"]["detection"] > rel["EB_X_AC"]["detection"]
        and rel["EB_X_ACM"]["false_alarm"] > rel["EB_X_AC"]["false_alarm"]
        and ev["rows"]["EB_X_ACM"]["passed"] == 5,
        [
            round(rel["EB_X_ACM"]["detection"], 2),
            round(rel["EB_X_AC"]["detection"], 2),
            round(rel["EB_X_ACM"]["false_alarm"], 2),
            round(rel["EB_X_AC"]["false_alarm"], 2),
            ev["rows"]["EB_X_ACM"]["passed"],
        ],
    )
    add(
        "EB_X_ACM: B3 오귀인 < 5 % (ACM · ACR)",
        _g(rep, "B3", "EB_X_ACM")["wrong_reason"] < 5.0
        and _g(rep, "B3", "EB_X_ACR")["wrong_reason"] < 5.0,
        [
            round(_g(rep, "B3", "EB_X_ACM")["wrong_reason"], 2),
            round(_g(rep, "B3", "EB_X_ACR")["wrong_reason"], 2),
        ],
    )
    add(
        "EB_X_ACR: B3 ≥ 10 % · G3 ≤ 2.5 · 통합 검출 ≥ 40 % (스트림 교체)",
        _pct(rep, "B3", "EB_X_ACR") >= 10.0
        and _pct(rep, "G3", "EB_X_ACR") <= 2.5
        and rel["EB_X_ACR"]["detection"] >= 40.0,
        [
            round(_pct(rep, "B3", "EB_X_ACR"), 2),
            round(_pct(rep, "G3", "EB_X_ACR"), 2),
            round(rel["EB_X_ACR"]["detection"], 2),
        ],
    )
    # k 스윕 — 적응 배수 k 단조성
    ks = rep["k_sweep"]
    kw = {round(float(r["k"]), 2): r["scenarios"] for r in ks if r["stat"] == "wmin"}
    kp = {round(float(r["k"]), 2): r["scenarios"] for r in ks if r["stat"] == "pd"}
    kk = sorted(kw)
    add(
        "k 스윕 wmin: G2 · B1 · B4 모두 k 에 단조 감소",
        all(kw[a]["G2"] > kw[b]["G2"] for a, b in zip(kk, kk[1:], strict=False))
        and all(kw[a]["B1"] > kw[b]["B1"] for a, b in zip(kk, kk[1:], strict=False))
        and all(kw[a]["B4"] > kw[b]["B4"] for a, b in zip(kk, kk[1:], strict=False)),
        [round(kw[kk[0]]["G2"], 2), round(kw[kk[-1]]["G2"], 2)],
    )
    add(
        "k 스윕 wmin: k=1.0 은 G2 > 2.5 · k=1.5 가 첫 통과",
        kw[1.0]["G2"] > 2.5 and kw[1.5]["G2"] <= 2.5,
        [round(kw[1.0]["G2"], 2), round(kw[1.5]["G2"], 2)],
    )
    add(
        "k 스윕 pd: G2 · B1 · B4 모두 k 에 단조 감소",
        all(kp[a]["G2"] > kp[b]["G2"] for a, b in zip(kk, kk[1:], strict=False))
        and all(kp[a]["B1"] > kp[b]["B1"] for a, b in zip(kk, kk[1:], strict=False))
        and all(kp[a]["B4"] > kp[b]["B4"] for a, b in zip(kk, kk[1:], strict=False)),
        [round(kp[kk[0]]["G2"], 2), round(kp[kk[-1]]["G2"], 2)],
    )
    add(
        "k 스윕 pd: 같은 k 에서 B1 이 wmin 보다 낮다 (k=2.0)",
        kp[2.0]["B1"] < kw[2.0]["B1"] and kp[2.0]["G2"] < kw[2.0]["G2"] + 0.2,
        [round(kp[2.0]["B1"], 2), round(kw[2.0]["B1"], 2)],
    )
    # 중간 드리프트 약점 + 구 가드 결합
    ds = {round(float(r["sigma"]), 2): r["methods"] for r in rep["drift_sweep"]}
    add(
        "드리프트 σ=0.30: EB_X_AC > EB_X_DS (적응 배수는 중간 드리프트를 못 고친다)",
        ds[0.3]["EB_X_AC"]["fwer"] > ds[0.3]["EB_X_DS"]["fwer"],
        [round(ds[0.3]["EB_X_AC"]["fwer"], 2), round(ds[0.3]["EB_X_DS"]["fwer"], 2)],
    )
    add(
        "드리프트 σ=0.60: EB_X_AC < EB_X_DS",
        ds[0.6]["EB_X_AC"]["fwer"] < ds[0.6]["EB_X_DS"]["fwer"],
        [round(ds[0.6]["EB_X_AC"]["fwer"], 2), round(ds[0.6]["EB_X_DS"]["fwer"], 2)],
    )
    add(
        "구 가드 결합(EB_X_ACG): G2 < AC · B4 < AC − 10 %p (가드가 램프를 판다)",
        _pct(rep, "G2", "EB_X_ACG") < _pct(rep, "G2", "EB_X_AC")
        and _pct(rep, "B4", "EB_X_ACG") < _pct(rep, "B4", "EB_X_AC") - 10.0,
        [
            round(_pct(rep, "G2", "EB_X_ACG"), 2),
            round(_pct(rep, "B4", "EB_X_ACG"), 2),
            round(_pct(rep, "B4", "EB_X_AC"), 2),
        ],
    )
    add(
        "드리프트 σ=0.30: EB_X_ACG < EB_X_DS (가드만이 중간 드리프트를 이긴다)",
        ds[0.3]["EB_X_ACG"]["fwer"] < ds[0.3]["EB_X_DS"]["fwer"],
        [round(ds[0.3]["EB_X_ACG"]["fwer"], 2), round(ds[0.3]["EB_X_DS"]["fwer"], 2)],
    )
    # 버스트 · 램프 스윕
    bs = {round(float(r["rate"]), 2): r["methods"] for r in rep["burst_sweep"]}
    add(
        "버스트 스윕 λ=0.30 · 0.45: EB_X_AC < EB_X_DS",
        bs[0.3]["EB_X_AC"]["fwer"] < bs[0.3]["EB_X_DS"]["fwer"]
        and bs[0.45]["EB_X_AC"]["fwer"] < bs[0.45]["EB_X_DS"]["fwer"],
        [
            round(bs[0.3]["EB_X_AC"]["fwer"], 2),
            round(bs[0.3]["EB_X_DS"]["fwer"], 2),
            round(bs[0.45]["EB_X_AC"]["fwer"], 2),
            round(bs[0.45]["EB_X_DS"]["fwer"], 2),
        ],
    )
    add(
        "버스트 스윕 λ=0.30: EB_X_ACM > EB_X_AC (지표별 교체는 버스트 차단이 무른다)",
        bs[0.3]["EB_X_ACM"]["fwer"] > bs[0.3]["EB_X_AC"]["fwer"],
        [round(bs[0.3]["EB_X_ACM"]["fwer"], 2), round(bs[0.3]["EB_X_AC"]["fwer"], 2)],
    )
    rs = {round(float(r["p_end_pct"]), 1): r["methods"] for r in rep["ramp_sweep"]}
    add(
        "램프 스윕 p_end 8 %: EB_X_AC > EB_X_DS",
        rs[8.0]["EB_X_AC"]["power_any"] > rs[8.0]["EB_X_DS"]["power_any"],
        [
            round(rs[8.0]["EB_X_AC"]["power_any"], 2),
            round(rs[8.0]["EB_X_DS"]["power_any"], 2),
        ],
    )
    # 적응 통계 진단
    prof = rep["adapt_profile"]
    add(
        "적응 통계: 평균 배수 EB_X_AC — G0 ≤ 1.3 · B1 ≤ 1.4 · G3 ≥ 2.95",
        prof["G0"]["mean_mul_ac"] <= 1.3
        and prof["B1"]["mean_mul_ac"] <= 1.4
        and prof["G3"]["mean_mul_ac"] >= 2.95,
        [
            round(prof["G0"]["mean_mul_ac"], 2),
            round(prof["B1"]["mean_mul_ac"], 2),
            round(prof["G3"]["mean_mul_ac"], 2),
        ],
    )
    add(
        "w_min 비대칭: B1 · B2 · B4 의 회귀 지표 w < 나머지 지표 w (열람 5)",
        prof["B1"]["bad_w_l5"] < prof["B1"]["other_w_l5"]
        and prof["B2"]["bad_w_l5"] < prof["B2"]["other_w_l5"]
        and prof["B4"]["bad_w_l5"] < prof["B4"]["other_w_l5"],
        [
            round(prof["B1"]["bad_w_l5"], 3),
            round(prof["B4"]["bad_w_l5"], 3),
            round(prof["B4"]["other_w_l5"], 3),
        ],
    )
    add(
        "P_D(열람 7): G2 ≥ 0.8 · G0 ≤ 0.1 (늦은 열람에서 드리프트를 가른다)",
        prof["G2"]["pd_last_mean"] >= 0.8 and prof["G0"]["pd_last_mean"] <= 0.1,
        [round(prof["G2"]["pd_last_mean"], 2), round(prof["G0"]["pd_last_mean"], 2)],
    )
    add(
        "구 가드 sticky 비율: B4 ≥ 30 % · G2 ≥ 70 % (가드가 램프에서도 켜진다)",
        prof["B4"]["old_guard_pct"] >= 30.0 and prof["G2"]["old_guard_pct"] >= 70.0,
        [round(prof["B4"]["old_guard_pct"], 1), round(prof["G2"]["old_guard_pct"], 1)],
    )
    # 게이트 총계
    fives = [m for m in SP29.METHODS if ev["rows"][m]["passed"] == 5]
    add(
        "게이트: 8규칙 34/64칸 · 0/8 GREEN · 5/8 규칙 4개 (DS · AM · AC · ACM)",
        ev["green_cells"] == 34
        and ev["green"] == []
        and fives == ["EB_X_DS", "EB_X_AM", "EB_X_AC", "EB_X_ACM"],
        [ev["green_cells"], ev["total_cells"], ev["green"], fives],
    )
    add(
        "k=1.0 원값 G2 2.52 > 2.5 (반올림 2.5) · 스탠딩 EB_X_DS 5/8 유지",
        kw[1.0]["G2"] > 2.5 and ev["rows"]["EB_X_DS"]["passed"] >= 5,
        [round(kw[1.0]["G2"], 2), ev["rows"]["EB_X_DS"]["passed"]],
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    extra = ev["extra_rows"]
    env = rep["env"]
    lo = []
    lo.append(
        "무선 FW QA #29 — 적응 배수(w_min·P_D) + 버스트 지표별 전환 (8×8)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {SP29.N_MAX}런 = {SP29.N_MAX * SP29.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"적응 배수(#29): mul_s = 1 + k·stat · 운영점 k={rep['adapt_k']} · "
        f"stat={rep['adapt_stats']} "
        "(w_min=열별 최소 가중치 sticky · P_D=열람별 교차 전용 사후) · "
        f"지도 {rep['map_top']} · 버스트 스위치 {rep['burst_modes']}"
    )
    lo.append(
        "기준선 규칙: EB_X_LG2(#28) · EB_X_LG · EB_X_LU · EB_X_CF · EB_X_CM · "
        "EB_X_CM_M · EB_X_DS_CK · EB_X_PF · EB_X_2K · EB_X_PD · EB_2S"
    )
    lo.append("")
    lo.append("기준 (#18~#28 과 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in SP29.METHODS:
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
    for m in SP29.EXTRA_METHODS:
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
    for m in SP29.ALL_METHODS:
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
        + " ".join(f"{m[:9]:>11}" for m in SP29.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SP29.METHODS:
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
    for m in SP29.ALL_METHODS:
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
        "적응 통계 (열람 2..7) — w_min sticky 평균 · w_min≥0.5 · w_min=1 · "
        "P_D 평균 · P_D(열람 7) · 평균 배수 AC/AM · 구 가드 sticky:"
    )
    for s in rep["scenario_order"]:
        p = rep["adapt_profile"][s]
        extra_txt = ""
        if "bad_w_l5" in p:
            extra_txt = f" · 회귀 w {p['bad_w_l5']:.3f} vs 나머지 {p['other_w_l5']:.3f}"
        lo.append(
            f"  {s:<8} wmin {p['mean_wmin']:4.2f} · ≥0.5 {p['wmin_half_pct']:5.1f}% · "
            f"=1 {p['wmin_full_pct']:5.1f}% · P_D {p['mean_pd']:4.2f} · "
            f"P_D7 {p['pd_last_mean']:4.2f} · mul AC {p['mean_mul_ac']:4.2f} · "
            f"AM {p['mean_mul_am']:4.2f} · 구가드 {p['old_guard_pct']:5.1f}%"
            + extra_txt
        )
    lo.append("")
    lo.append("적응 배수 k 스윕 — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  stat  k     "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["k_sweep"]:
        lo.append(
            f"  {row['stat']:<5} {row['k']:<5.2f} "
            + " ".join(
                f"{row['scenarios'][s]:6.2f}"
                for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4")
            )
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
        "참고 — #29 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in (
                "EB_X_AC1",
                "EB_X_AC3",
                "EB_X_ACR",
                "EB_X_AMR",
                "EB_X_LG2",
                "EB_X_LG2R",
                "EB_X_LG2M",
                "EB_X_ACG",
                "EB_X_LG2G",
                "EB_X_AMG",
            )
        )
    )
    lo.append("")
    lo.append("수치 계약 (#29 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {SP29.METHOD_LABELS[m]}  [{SP29.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="adaptive_floor.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day29" / "run.json"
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
