"""무선 FW QA #28 게이트 — 후보 제외 드리프트 지도(지표별 하한) · 후보 제외 상한.

``loo_drift_map.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회,
고정 시드)로 #18~#27 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이
주장한 수치 계약을 함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 스탠딩) ·
            EB_X_LG(#28 후보 제외 지도 ×1) · EB_X_LG2(#28 추천 ×2) ·
            EB_X_LU(#28 후보 제외 상한 절반)
참고 행(합산 제외): EB_X_LG15 · EB_X_LG2R · EB_X_LU1 · EB_X_LU_LG2 ·
                    EB_X_CF · EB_X_CM · EB_X_CM_M · EB_X_DS_CK ·
                    EB_X_PF · EB_X_2K · EB_X_PD · EB_2S

    python3 experiments/wireless/day28/gate28.py \\
        --from-json reports/wireless-day28/run.json \\
        --json reports/wireless-day28/gate.json \\
        --txt reports/wireless-day28/gate-run.txt
    python3 experiments/wireless/day28/gate28.py \\
        --from-json reports/wireless-day28/run.json --method EB_X_LG2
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
    from experiments.wireless.day28 import loo_drift_map as SP28  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import loo_drift_map as SP28  # type: ignore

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
RECOMMENDED = ("EB_X_LG2",)  # #28 추천 — 5/8, EB_X_DS 대비 검출 ↑ · 오탐 ↓
STANDING = ("EB_X_DS",)  # #23 이래 스탠딩 — 5/8 유지
NEW_RULES = ("EB_X_LG", "EB_X_LG2", "EB_X_LU")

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
        label=SP28.METHOD_LABELS[m],
        error=SP28.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in SP28.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in SP28.EXTRA_METHODS}
    green = [m for m in SP28.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in SP28.EXTRA_METHODS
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
        total_cells=len(SP28.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SP28.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SP28.METHODS),
        total_iid=len(SP28.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SP28.METHODS),
        total_nonstationary=len(SP28.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return float(g["p_block"] if rep["grid"][scn]["good"] else g["power_any"])


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#28 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "지도 상단 q95 · 배수 2.0 · 열람 2부터 · LOO 정보 지표 ≥ 5",
        rep["map_top"] == "q95"
        and abs(rep["map_mul"] - 2.0) < 1e-12
        and rep["screen_min_look"] == 2
        and rep["min_loo_info"] == 5,
        [rep["map_top"], rep["map_mul"], rep["screen_min_look"], rep["min_loo_info"]],
    )
    add(
        "상한 절반 0.5 · 상한 그대로 1.0 (EB_X_LU · EB_X_LU1)",
        abs(rep["cap_frac"] - 0.5) < 1e-12 and abs(rep["cap_full"] - 1.0) < 1e-12,
        [rep["cap_frac"], rep["cap_full"]],
    )
    loo_thr = rep["loo_thr"]
    add(
        "후보 제외 지도 문턱 열람별 q50 < q90 < q95 < q99",
        all(
            loo_thr[str(i)]["q50"]
            < loo_thr[str(i)]["q90"]
            < loo_thr[str(i)]["q95"]
            < loo_thr[str(i)]["q99"]
            for i in range(2, len(SP28.LOOKS))
        ),
        [round(loo_thr["5"]["q50"], 4), round(loo_thr["5"]["q95"], 4)],
    )
    # A. EB_X_LG (배수 1)
    add(
        "EB_X_LG: G2 차단 < EB_X (지도 하한이 드리프트를 깎는다)",
        _pct(rep, "G2", "EB_X_LG") < _pct(rep, "G2", "EB_X"),
        [round(_pct(rep, "G2", "EB_X_LG"), 2), round(_pct(rep, "G2", "EB_X"), 2)],
    )
    add(
        "EB_X_LG: G2 차단 > 2.5 (배수 1 만으로는 문턱 미달)",
        _pct(rep, "G2", "EB_X_LG") > 2.5,
        round(_pct(rep, "G2", "EB_X_LG"), 2),
    )
    add(
        "EB_X_LG: B1 ≥ 88 % · B4 ≥ 65 %",
        _pct(rep, "B1", "EB_X_LG") >= 88.0 and _pct(rep, "B4", "EB_X_LG") >= 65.0,
        [round(_pct(rep, "B1", "EB_X_LG"), 1), round(_pct(rep, "B4", "EB_X_LG"), 1)],
    )
    add(
        "EB_X_LG: B4 − EB_X_CM ≥ 3 %p (지표별 지도가 램프를 지킨다)",
        _pct(rep, "B4", "EB_X_LG") - _pct(rep, "B4", "EB_X_CM") >= 3.0,
        [
            round(_pct(rep, "B4", "EB_X_LG"), 1),
            round(_pct(rep, "B4", "EB_X_CM"), 1),
        ],
    )
    # B. EB_X_LG2 (배수 2)
    ev = evaluate(rep)
    add(
        "EB_X_LG2: 5/8 (α edge·α norm·α drift·α burst·오귀인)",
        ev["rows"]["EB_X_LG2"]["passed"] == 5
        and ev["rows"]["EB_X_LG2"]["red"] == ["miss_acute", "miss_ramp", "savings"],
        [ev["rows"]["EB_X_LG2"]["passed"], ev["rows"]["EB_X_LG2"]["red"]],
    )
    add(
        "EB_X_LG2: G2 ≤ 2.5 · G3 ≤ 2.5 · G1 ≤ 2.5",
        _pct(rep, "G2", "EB_X_LG2") <= 2.5
        and _pct(rep, "G3", "EB_X_LG2") <= 2.5
        and _pct(rep, "G1", "EB_X_LG2") <= 2.5,
        [
            round(_pct(rep, "G2", "EB_X_LG2"), 2),
            round(_pct(rep, "G3", "EB_X_LG2"), 2),
            round(_pct(rep, "G1", "EB_X_LG2"), 2),
        ],
    )
    add(
        "EB_X_LG2: B1 ≥ EB_X_DS + 2 %p · B4 ≥ EB_X_DS + 9 %p",
        _pct(rep, "B1", "EB_X_LG2") - _pct(rep, "B1", "EB_X_DS") >= 2.0
        and _pct(rep, "B4", "EB_X_LG2") - _pct(rep, "B4", "EB_X_DS") >= 9.0,
        [
            round(_pct(rep, "B1", "EB_X_LG2") - _pct(rep, "B1", "EB_X_DS"), 2),
            round(_pct(rep, "B4", "EB_X_LG2") - _pct(rep, "B4", "EB_X_DS"), 2),
        ],
    )
    rel = rep["reliability"]
    add(
        "EB_X_LG2: 통합 검출 > EB_X_DS · 통합 오탐 ≤ EB_X_DS",
        rel["EB_X_LG2"]["detection"] > rel["EB_X_DS"]["detection"]
        and rel["EB_X_LG2"]["false_alarm"] <= rel["EB_X_DS"]["false_alarm"],
        [
            round(rel["EB_X_LG2"]["detection"], 2),
            round(rel["EB_X_DS"]["detection"], 2),
            round(rel["EB_X_LG2"]["false_alarm"], 2),
            round(rel["EB_X_DS"]["false_alarm"], 2),
        ],
    )
    add(
        "EB_X_LG2: G3 α burst < EB_X_DS (배수 하한이 버스트를 더 막는다)",
        _pct(rep, "G3", "EB_X_LG2") < _pct(rep, "G3", "EB_X_DS"),
        [round(_pct(rep, "G3", "EB_X_LG2"), 2), round(_pct(rep, "G3", "EB_X_DS"), 2)],
    )
    # 배수 스윕
    ms = {round(float(r["mul"]), 2): r["scenarios"] for r in rep["mul_sweep"]}
    mul_g2 = [ms[k]["G2"] for k in sorted(ms)]
    mul_b1 = [ms[k]["B1"] for k in sorted(ms)]
    add(
        "배수 스윕: G2 단조 감소 (1.0 → 3.0)",
        all(a > b for a, b in zip(mul_g2, mul_g2[1:], strict=False)),
        [round(x, 2) for x in mul_g2],
    )
    add(
        "배수 스윕: B1 · B4 단조 감소 (하한의 대가)",
        all(a > b for a, b in zip(mul_b1, mul_b1[1:], strict=False))
        and all(
            ms[k]["B4"] > ms[n]["B4"]
            for k, n in zip(sorted(ms), sorted(ms)[1:], strict=False)
        ),
        [round(ms[1.0]["B4"], 1), round(ms[3.0]["B4"], 1)],
    )
    add(
        "배수 스윕: 1.5 는 G2 > 2.5 · 2.0 이 첫 통과 (2.18)",
        ms[1.5]["G2"] > 2.5 and ms[2.0]["G2"] <= 2.5,
        [round(ms[1.5]["G2"], 2), round(ms[2.0]["G2"], 2)],
    )
    ts = {str(r["top"]): r["scenarios"] for r in rep["top_sweep"]}
    add(
        "상단 문턱 스윕: q99 은 G2 > 2.5 · q95 는 통과",
        ts["q99"]["G2"] > 2.5 and ts["q95"]["G2"] <= 2.5,
        [round(ts["q99"]["G2"], 2), round(ts["q95"]["G2"], 2)],
    )
    # C. EB_X_LU (절반 상한) · EB_X_LU1 (상한 그대로)
    add(
        "EB_X_LU: G2 차단 > EB_X (상한만 걸면 α drift 가 더 샌다)",
        _pct(rep, "G2", "EB_X_LU") > _pct(rep, "G2", "EB_X"),
        [round(_pct(rep, "G2", "EB_X_LU"), 2), round(_pct(rep, "G2", "EB_X"), 2)],
    )
    add(
        "EB_X_LU: B1 > EB_X · B4 > EB_X (상한의 검출 이득)",
        _pct(rep, "B1", "EB_X_LU") > _pct(rep, "B1", "EB_X")
        and _pct(rep, "B4", "EB_X_LU") > _pct(rep, "B4", "EB_X"),
        [
            round(_pct(rep, "B1", "EB_X_LU"), 2),
            round(_pct(rep, "B4", "EB_X_LU"), 2),
        ],
    )
    add(
        "EB_X_LU1: G2 < EB_X · |B1 − EB_X| < 1 %p (상한 그대로는 EB_X 와 거의 같다)",
        _pct(rep, "G2", "EB_X_LU1") < _pct(rep, "G2", "EB_X")
        and abs(_pct(rep, "B1", "EB_X_LU1") - _pct(rep, "B1", "EB_X")) < 1.0,
        [
            round(_pct(rep, "G2", "EB_X_LU1"), 2),
            round(_pct(rep, "B1", "EB_X_LU1"), 2),
        ],
    )
    add(
        "EB_X_LU 3/8 · EB_X_LG 4/8 · EB_X_LG2 5/8",
        ev["rows"]["EB_X_LU"]["passed"] == 3
        and ev["rows"]["EB_X_LG"]["passed"] == 4
        and ev["rows"]["EB_X_LG2"]["passed"] == 5,
        [
            ev["rows"]["EB_X_LU"]["passed"],
            ev["rows"]["EB_X_LG"]["passed"],
            ev["rows"]["EB_X_LG2"]["passed"],
        ],
    )
    # 진단 — 지표별 비대칭
    prof = rep["loo_profile"]
    add(
        "지도 비대칭: B1 · B4 의 회귀 지표 w < 나머지 지표 w (열람 5)",
        prof["B1"]["bad_metric_w_l5"] < prof["B1"]["other_metric_w_l5"]
        and prof["B4"]["bad_metric_w_l5"] < prof["B4"]["other_metric_w_l5"],
        [
            round(prof["B1"]["bad_metric_w_l5"], 3),
            round(prof["B4"]["bad_metric_w_l5"], 3),
        ],
    )
    add(
        "지도 비대칭: G2 평균 w ≥ 0.8 · w=1 ≥ 60 %",
        prof["G2"]["mean_w"] >= 0.8 and prof["G2"]["w_full_pct"] >= 60.0,
        [round(prof["G2"]["mean_w"], 3), round(prof["G2"]["w_full_pct"], 1)],
    )
    cd = rep["cap_diag"]
    add(
        "상한 bite: G2 열람 5 거의 전부(≥ 99 %) · ρ̃ 평균 절반 이하",
        cd["G2"]["5"]["bite_any_pct"] >= 99.0
        and cd["G2"]["5"]["rho_capped_mean"]
        <= 0.5 * cd["G2"]["5"]["rho_x_mean"] + 1e-9,
        [
            round(cd["G2"]["5"]["bite_any_pct"], 2),
            round(cd["G2"]["5"]["rho_x_mean"], 5),
        ],
    )
    # 스윕 — 정직한 약점 포함
    bs = {round(float(r["rate"]), 2): r["methods"] for r in rep["burst_sweep"]}
    add(
        "버스트 스윕 λ=0.30: EB_X_LG2 < EB_X_DS",
        bs[0.3]["EB_X_LG2"]["fwer"] < bs[0.3]["EB_X_DS"]["fwer"],
        [
            round(bs[0.3]["EB_X_LG2"]["fwer"], 2),
            round(bs[0.3]["EB_X_DS"]["fwer"], 2),
        ],
    )
    rs = {round(float(r["p_end_pct"]), 1): r["methods"] for r in rep["ramp_sweep"]}
    add(
        "램프 스윕 p_end 8 %: EB_X_LG2 > EB_X_DS",
        rs[8.0]["EB_X_LG2"]["power_any"] > rs[8.0]["EB_X_DS"]["power_any"],
        [
            round(rs[8.0]["EB_X_LG2"]["power_any"], 2),
            round(rs[8.0]["EB_X_DS"]["power_any"], 2),
        ],
    )
    ds = {round(float(r["sigma"]), 2): r["methods"] for r in rep["drift_sweep"]}
    add(
        "드리프트 σ=0.30: EB_X_LG2 > EB_X_DS (중간 드리프트 약점)",
        ds[0.3]["EB_X_LG2"]["fwer"] > ds[0.3]["EB_X_DS"]["fwer"],
        [round(ds[0.3]["EB_X_LG2"]["fwer"], 2), round(ds[0.3]["EB_X_DS"]["fwer"], 2)],
    )
    add(
        "게이트: 8규칙 31/64칸 · 0/8 GREEN · 5/8 규칙 2개 (EB_X_DS · EB_X_LG2)",
        ev["green_cells"] == 31
        and ev["green"] == []
        and [m for m in SP28.METHODS if ev["rows"][m]["passed"] == 5]
        == ["EB_X_DS", "EB_X_LG2"],
        [ev["green_cells"], ev["total_cells"], ev["green"]],
    )
    add(
        "스탠딩 EB_X_DS 5/8 유지",
        ev["rows"]["EB_X_DS"]["passed"] >= 5,
        ev["rows"]["EB_X_DS"]["passed"],
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    extra = ev["extra_rows"]
    env = rep["env"]
    lo = []
    lo.append(
        "무선 FW QA #28 — 후보 제외 드리프트 지도(지표별 ρ̃ 하한)·후보 제외 상한 "
        "(8규칙 × 8기준)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {SP28.N_MAX}런 = {SP28.N_MAX * SP28.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"후보 제외 드리프트 지도(#28): S^(−j) = mean_{{m≠j, K_m≥1}} z_m² · "
        f"w_j = clip((S^(−j)−q50)/(thr_{rep['map_top']}−q50),0,1) · sticky max · "
        f"열람 {rep['screen_min_look']}부터 · 하한 mul·ρ20·w_j · "
        f"운영점 mul={rep['map_mul']} · 상단 후보 {rep['map_tops']}"
    )
    lo.append(
        f"후보 제외 상한(#28): ρ̃_j ← min(ρ̃_j, cap·ρ^{{yc}}_j) · "
        f"운영점 cap={rep['cap_frac']} (상한 그대로 {rep['cap_full']})"
    )
    lo.append(
        "기준선 규칙: EB_X_CF(#26) · EB_X_CM(#27) · EB_X_CM_M · EB_X_DS_CK · "
        "EB_X_PF · EB_X_2K · EB_X_PD · EB_2S"
    )
    lo.append("")
    lo.append("기준 (#18~#27 과 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in SP28.METHODS:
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
    for m in SP28.EXTRA_METHODS:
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
    for m in SP28.ALL_METHODS:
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
        + " ".join(f"{m[:9]:>11}" for m in SP28.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SP28.METHODS:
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
    for m in SP28.ALL_METHODS:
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
        "후보 제외 드리프트 지도 sticky 가중치(열람 2..7 max) · "
        "1위 지표 예외율(열람 5, w<0.25) · 회귀 지표 w(열람 5):"
    )
    for s in rep["scenario_order"]:
        p = rep["loo_profile"][s]
        extra_txt = ""
        if "bad_metric_w_l5" in p:
            extra_txt = (
                f" · 회귀 w {p['bad_metric_w_l5']:.3f} vs 나머지 "
                f"{p['other_metric_w_l5']:.3f}"
            )
        lo.append(
            f"  {s:<8} 평균 w {p['mean_w']:4.2f} · w>0 {p['w_gt0_pct']:5.1f}% · "
            f"w≥0.5 {p['w_half_pct']:5.1f}% · w=1 {p['w_full_pct']:5.1f}% · "
            f"1위 예외 {p['leader_exempt_l5_pct']:5.1f}%" + extra_txt
        )
    lo.append("")
    lo.append("후보 제외 상한(0.5·ρ^{yc}) — bite 비율과 ρ̃ 평균 (열람 5 · 열람 7):")
    for s in rep["scenario_order"]:
        d5 = rep["cap_diag"][s]["5"]
        d7 = rep["cap_diag"][s]["7"]
        lo.append(
            f"  {s:<8} l5 bite {d5['bite_any_pct']:5.1f}% {d5['rho_x_mean']:.4f}→"
            f"{d5['rho_capped_mean']:.4f} · l7 bite {d7['bite_any_pct']:5.1f}% "
            f"{d7['rho_x_mean']:.4f}→{d7['rho_capped_mean']:.4f}"
        )
    lo.append("")
    lo.append("하한 배수 별 EB_X_LG — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  mul    "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["mul_sweep"]:
        lo.append(
            f"  {row['mul']:<6.2f} "
            + " ".join(
                f"{row['scenarios'][s]:6.2f}"
                for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4")
            )
        )
    lo.append("")
    lo.append("지도 상단 문턱 별 EB_X_LG2(배수 2) — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  top    "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["top_sweep"]:
        lo.append(
            f"  {row['top']:<6} "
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
        "참고 — #28 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in ("EB_X_LG15", "EB_X_LG2R", "EB_X_LU1", "EB_X_LU_LG2")
        )
    )
    lo.append("")
    lo.append("수치 계약 (#28 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {SP28.METHOD_LABELS[m]}  [{SP28.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="loo_drift_map.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day28" / "run.json"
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
