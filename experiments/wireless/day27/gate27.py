"""무선 FW QA #27 게이트 — 2단 열쇠 · 조건부 평균 z² 경계 지도 · 교차 전용 사후.

``two_stage_key.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회,
고정 시드)로 #18~#26 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이
주장한 수치 계약을 함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천 스탠딩) ·
            EB_X_2K(#27 2단 열쇠) · EB_X_CM(#27 경계 지도) ·
            EB_X_PD(#27 교차 전용 드리프트 사후)
참고 행(합산 제외): EB_X_CF · EB_X_DR(#26) · EB_X_2K_M · EB_X_CM_M ·
                    EB_X_PF(#25) · EB_X_DS_CK(#24) · EB_2S(#20)

    python3 experiments/wireless/day27/gate27.py \\
        --from-json reports/wireless-day27/run.json \\
        --json reports/wireless-day27/gate.json \\
        --txt reports/wireless-day27/gate-run.txt
    python3 experiments/wireless/day27/gate27.py \\
        --from-json reports/wireless-day27/run.json --method EB_X_CM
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
    from experiments.wireless.day27 import two_stage_key as SP27  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import two_stage_key as SP27  # type: ignore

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
RECOMMENDED = ("EB_X_DS",)  # #23 이래 스탠딩 최선 — 30k 실측 뒤에도 5/8 이면 유지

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
        label=SP27.METHOD_LABELS[m],
        error=SP27.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in SP27.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in SP27.EXTRA_METHODS}
    green = [m for m in SP27.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in SP27.EXTRA_METHODS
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
        total_cells=len(SP27.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SP27.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SP27.METHODS),
        total_iid=len(SP27.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SP27.METHODS),
        total_nonstationary=len(SP27.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return g["p_block"] if rep["grid"][scn]["good"] else g["power_any"]


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#27 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
    out: list[tuple[str, bool, object]] = []

    def add(label: str, ok: bool, value: object) -> None:
        out.append((label, bool(ok), value))

    try:
        _contracts_body(rep, add)
    except (KeyError, TypeError, StopIteration) as exc:
        out.append(("run.json 필수 키", False, type(exc).__name__))
    return out


def _contracts_body(rep: dict, add) -> None:
    add(
        "reps 30,000 · seed 20261223",
        rep["reps"] >= 30000 and rep["seed_base"] == 20261223,
        [rep["reps"], rep["seed_base"]],
    )
    add(
        "2단 열쇠 문턱 trig q=0.10 · screen q=0.05",
        abs(rep["trig_q"] - 0.10) < 1e-12 and abs(rep["screen_q"] - 0.05) < 1e-12,
        [rep["trig_q"], rep["screen_q"]],
    )
    add(
        "경계 지도 상단 문턱 q95 (map_top_q '0.05')",
        rep["map_top_q"] == "0.05",
        rep["map_top_q"],
    )
    add(
        "드리프트 블록 1,200 스트림 · 사전확률 15 %",
        rep["n_cal_drift"] == 1200 and abs(rep["prior_drift"] - 0.15) < 1e-12,
        [rep["n_cal_drift"], rep["prior_drift"]],
    )
    prof = rep["twostage_profile"]
    add(
        "2단 열쇠 sticky ⊆ 1단 산포 트리거 (G2)",
        prof["G2"]["k2_1005"] <= prof["G2"]["sc10"] + 1e-9,
        [round(prof["G2"]["k2_1005"], 1), round(prof["G2"]["sc10"], 1)],
    )
    add(
        "2단 열쇠 sticky G2 > 50 % · G1 < 25 %",
        prof["G2"]["k2_1005"] > 50.0 and prof["G1"]["k2_1005"] < 25.0,
        [round(prof["G2"]["k2_1005"], 1), round(prof["G1"]["k2_1005"], 1)],
    )
    add(
        "평균(z²) 스크린 sticky G2 > 산포 q=0.05 sticky G2",
        prof["G2"]["m05"] > prof["G2"]["sc05"],
        [round(prof["G2"]["m05"], 1), round(prof["G2"]["sc05"], 1)],
    )
    add(
        "EB_X_2K: G2 차단 < EB_X",
        _pct(rep, "G2", "EB_X_2K") < _pct(rep, "G2", "EB_X"),
        [round(_pct(rep, "G2", "EB_X_2K"), 2), round(_pct(rep, "G2", "EB_X"), 2)],
    )
    add(
        "EB_X_2K: B1 검출 ≥ 88 %",
        _pct(rep, "B1", "EB_X_2K") >= 88.0,
        round(_pct(rep, "B1", "EB_X_2K"), 1),
    )
    add(
        "EB_X_2K: G2 는 EB_X_CF 와 0.5 %p 이내",
        abs(_pct(rep, "G2", "EB_X_2K") - _pct(rep, "G2", "EB_X_CF")) <= 0.5,
        [
            round(_pct(rep, "G2", "EB_X_2K"), 2),
            round(_pct(rep, "G2", "EB_X_CF"), 2),
        ],
    )
    add(
        "EB_X_CM: G2 차단 < EB_X_CF",
        _pct(rep, "G2", "EB_X_CM") < _pct(rep, "G2", "EB_X_CF"),
        [round(_pct(rep, "G2", "EB_X_CM"), 2), round(_pct(rep, "G2", "EB_X_CF"), 2)],
    )
    add(
        "EB_X_CM: B1 검출 > 85 % · B4 검출 > 60 %",
        _pct(rep, "B1", "EB_X_CM") > 85.0 and _pct(rep, "B4", "EB_X_CM") > 60.0,
        [round(_pct(rep, "B1", "EB_X_CM"), 1), round(_pct(rep, "B4", "EB_X_CM"), 1)],
    )
    diag = rep["pd_diag"]
    add(
        "교차 전용 P_D≥0.5 (look 7) G2 > 80 %",
        diag["G2"]["7"]["p_d_ge50_pct"] > 80.0,
        round(diag["G2"]["7"]["p_d_ge50_pct"], 1),
    )
    add(
        "교차 전용 P_D≥0.5 (look 7) G1 < 10 %",
        diag["G1"]["7"]["p_d_ge50_pct"] < 10.0,
        round(diag["G1"]["7"]["p_d_ge50_pct"], 1),
    )
    add(
        "EB_X_PD: G2 차단 < EB_X_DR",
        _pct(rep, "G2", "EB_X_PD") < _pct(rep, "G2", "EB_X_DR"),
        [round(_pct(rep, "G2", "EB_X_PD"), 2), round(_pct(rep, "G2", "EB_X_DR"), 2)],
    )
    add(
        "EB_X_PD: B1 검출 < EB_X_DR (yt 제거 대가)",
        _pct(rep, "B1", "EB_X_PD") < _pct(rep, "B1", "EB_X_DR"),
        [round(_pct(rep, "B1", "EB_X_PD"), 1), round(_pct(rep, "B1", "EB_X_DR"), 1)],
    )
    add(
        "EB_X_CM_M: G2 차단 ≤ 2.5 %",
        _pct(rep, "G2", "EB_X_CM_M") <= 2.5,
        round(_pct(rep, "G2", "EB_X_CM_M"), 2),
    )
    add(
        "EB_X_CM_M: B4 검출 < 45 % (하한 상향 대가)",
        _pct(rep, "B4", "EB_X_CM_M") < 45.0,
        round(_pct(rep, "B4", "EB_X_CM_M"), 1),
    )
    ev = evaluate(rep)
    add(
        "EB_X_DS 점수 ≥ 5/8 (스탠딩)",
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
        "무선 FW QA #27 — 2단 열쇠 · 조건부 평균 z² 경계 지도 · "
        "풀링 yt 를 뺀 드리프트 사후 (8규칙 × 8기준)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {SP27.N_MAX}런 = {SP27.N_MAX * SP27.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"2단 열쇠(#27): 1단 산포 트리거 q={rep['trig_q']} ∧ "
        f"2단 평균(z²) 스크린 q={rep['screen_q']} · sticky · "
        f"열람 {rep['screen_min_look']}부터 · 하한 ρ20"
    )
    lo.append(
        f"경계 지도(#27): w=clip((S_mean−q50)/(thr_{rep['map_top_q']}−q50),0,1) · "
        f"sticky max · 하한 ρ20·w · 상단 후보 {rep['map_top_qs']}"
    )
    lo.append(
        f"교차 전용 드리프트 사후(#27): u_j=log φ_cross^(−j)−mc (풀링 yt 없음) · "
        f"안정 N(mu0,vu0) 대 드리프트 슬랩 "
        f"({rep['n_cal_drift']:,} 스트림) · 사전확률 {rep['prior_drift']}"
    )
    lo.append(
        f"기준선 규칙: EB_X_CF(산포 q={rep['scatter_q']}) · EB_X_DR · "
        f"EB_X_PF · EB_X_DS_CK · EB_2S"
    )
    lo.append("")
    lo.append("기준 (#18~#26 과 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in SP27.METHODS:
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
    for m in SP27.EXTRA_METHODS:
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
    for m in SP27.ALL_METHODS:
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
        + " ".join(f"{m[:12]:>13}" for m in SP27.ALL_METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SP27.ALL_METHODS:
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
        "  방법            B3 오귀인  B3 FDR  통합 오탐  검출력  "
        "정확도   PPV   절감"
    )
    for m in SP27.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rel = rep["reliability"][m]
        lo.append(
            f"  {m:<16}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rel['false_alarm']:>7.2f}%  {rel['detection']:>6.1f}%  "
            f"{rel['accuracy']:>6.1f}%  "
            f"{rel['ppv']:>5.1f}%  {rel['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "2단 열쇠 · 스크린 sticky 커버리지 (열람 2..7 누적 %): "
        "산포 q=0.05 / 0.10 · 평균 q=0.05 / 0.20 · 두 열쇠(q=0.10 ∧ 0.05)"
    )
    for s in rep["scenario_order"]:
        p = rep["twostage_profile"][s]
        lo.append(
            f"  {s:<8} sc {p['sc05']:5.1f} / {p['sc10']:5.1f} · "
            f"mean {p['m05']:5.1f} / {p['m20']:5.1f} · "
            f"두 열쇠 {p['k2_1005']:5.1f}"
        )
    lo.append("")
    lo.append(
        "조건부 평균 z² 경계 지도 — 최종 가중치 w (열람 2..7 max) 분포와 "
        "열람 7 S_mean 분위(q10·q50·q95):"
    )
    for s in rep["scenario_order"]:
        d = rep["map_diag"][s]
        q = d["s_mean_l7_q"]
        lo.append(
            f"  {s:<8} 평균 w {d['mean_w']:4.2f} · w>0 {d['w_gt0_pct']:5.1f}% · "
            f"w=1 {d['w_full_pct']:5.1f}% · S_mean l7 "
            f"{q[0]:.2f} / {q[2]:.2f} / {q[5]:.2f}"
        )
    lo.append("")
    lo.append(
        "교차 전용 드리프트 사후 — 스트림 P_D≥0.5 % (열람 5·6·7) · "
        "EB_X_DR 참고값:"
    )
    lo.append("  시나리오   look 5   look 6   look 7   (EB_X_DR l7)   rho_s→rho_pd l7")
    for s in rep["scenario_order"]:
        d5 = rep["pd_diag"][s]["5"]
        d6 = rep["pd_diag"][s]["6"]
        d7 = rep["pd_diag"][s]["7"]
        lo.append(
            f"  {s:<8} {d5['p_d_ge50_pct']:6.1f}  {d6['p_d_ge50_pct']:6.1f}  "
            f"{d7['p_d_ge50_pct']:6.1f}   ({d7['dr_p_d_ge50_pct']:5.1f}%)      "
            f"{d7['rho_s_med']:.4f}→{d7['rho_pd_med']:.4f}"
        )
    lo.append("")
    lo.append("2단 열쇠 2단 스크린 문턱 q 별 EB_X_2K — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  q      "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["twostage_q_sweep"]:
        lo.append(
            f"  {row['q']:.2f}   "
            + " ".join(
                f"{row['scenarios'][s]:6.1f}"
                for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4")
            )
        )
    lo.append("")
    lo.append("경계 지도 상단 문턱 q_top 별 EB_X_CM — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  q_top  "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["map_q_sweep"]:
        lo.append(
            f"  {row['top_q']:<6} "
            + " ".join(
                f"{row['scenarios'][s]:6.1f}"
                for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4")
            )
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in row["methods"])
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in row["methods"])
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.1f}" for m in row["methods"]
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
    lo.append(f"판정: {verdict}")
    lo.append(
        "참고 — #27 새 규칙: "
        + " · ".join(
            f"{m} {rows[m]['passed']}/{rows[m]['total']}"
            for m in ("EB_X_2K", "EB_X_CM", "EB_X_PD")
        )
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in ("EB_X_CF", "EB_X_DR", "EB_X_2K_M", "EB_X_CM_M")
        )
    )
    lo.append("")
    lo.append("수치 계약 (#27 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {SP27.METHOD_LABELS[m]}  [{SP27.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="two_stage_key.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day27" / "run.json"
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
