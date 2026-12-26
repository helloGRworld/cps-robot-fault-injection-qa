"""무선 FW QA #26 게이트 — 사전분포 · 조건부 하한 · 평균(z²) 스크린.

``drift_prior_gate.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회,
고정 시드)로 #18~#25 의 여덟 기준을 여덟 규칙으로 채점하고, 이번 편이
주장한 수치 계약을 함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천 스탠딩) ·
            EB_X_DR(#26 사전분포) · EB_X_CF(#26 조건부 하한) ·
            EB_X_DS_CM(#26 평균(z²) 가드)
참고 행(합산 제외): EB_X_DS_CK · EB_X_PF · EB_X_DR_CF ·
                    EB_X_CF_CM · EB_2S

    python3 experiments/wireless/day26/gate26.py \\
        --from-json reports/wireless-day26/run.json \\
        --json reports/wireless-day26/gate.json \\
        --txt reports/wireless-day26/gate-run.txt
    python3 experiments/wireless/day26/gate26.py \\
        --from-json reports/wireless-day26/run.json --method EB_X_CF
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
    from experiments.wireless.day26 import drift_prior_gate as SP26  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import drift_prior_gate as SP26  # type: ignore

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
        label=SP26.METHOD_LABELS[m],
        error=SP26.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in SP26.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in SP26.EXTRA_METHODS}
    green = [m for m in SP26.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in SP26.EXTRA_METHODS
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
        total_cells=len(SP26.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SP26.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SP26.METHODS),
        total_iid=len(SP26.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SP26.METHODS),
        total_nonstationary=len(SP26.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return g["p_block"] if rep["grid"][scn]["good"] else g["power_any"]


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#26 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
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
        "드리프트 슬랩 블록 1,200 스트림 · 사전확률 15 %",
        rep["n_cal_drift"] == 1200 and abs(rep["prior_drift"] - 0.15) < 1e-12,
        [rep["n_cal_drift"], rep["prior_drift"]],
    )
    prof = rep["screen_profile"]
    med_g2 = prof["G2"]["sticky_2_6"]["med"]
    mean_g2 = prof["G2"]["sticky_2_6"]["mean"]
    med_g1 = prof["G1"]["sticky_2_6"]["med"]
    mean_g1 = prof["G1"]["sticky_2_6"]["mean"]
    add(
        "평균 스크린 G2 sticky > 중앙값 스크린 G2",
        mean_g2 > med_g2,
        [round(mean_g2, 1), round(med_g2, 1)],
    )
    add(
        "평균 스크린 G1 sticky < 중앙값 스크린 G1",
        mean_g1 < med_g1,
        [round(mean_g1, 1), round(med_g1, 1)],
    )
    q05 = next(x for x in rep["q_sweep"] if abs(x["q"] - 0.05) < 1e-9)
    add(
        "q=0.05 G2/G1 승수 평균 > 중앙값",
        q05["lift_mean"] > q05["lift_med"],
        [round(q05["lift_mean"], 2), round(q05["lift_med"], 2)],
    )
    add(
        "평균 스크린 G3 sticky > 90 % (버스트 민감도)",
        prof["G3"]["sticky_2_6"]["mean"] > 90.0,
        round(prof["G3"]["sticky_2_6"]["mean"], 1),
    )
    diag = rep["drift_diag"]
    add(
        "P_D≥0.5 (look 7) G2 > 70 %",
        diag["G2"]["7"]["p_d_ge50_pct"] > 70.0,
        round(diag["G2"]["7"]["p_d_ge50_pct"], 1),
    )
    add(
        "P_D≥0.5 (look 7) G1 < 10 %",
        diag["G1"]["7"]["p_d_ge50_pct"] < 10.0,
        round(diag["G1"]["7"]["p_d_ge50_pct"], 1),
    )
    add(
        "EB_X_DR: G2 차단 < EB_X",
        _pct(rep, "G2", "EB_X_DR") < _pct(rep, "G2", "EB_X"),
        [round(_pct(rep, "G2", "EB_X_DR"), 2), round(_pct(rep, "G2", "EB_X"), 2)],
    )
    add(
        "EB_X_DR: B1 검출 > EB_X_PF",
        _pct(rep, "B1", "EB_X_DR") > _pct(rep, "B1", "EB_X_PF"),
        [round(_pct(rep, "B1", "EB_X_DR"), 1), round(_pct(rep, "B1", "EB_X_PF"), 1)],
    )
    add(
        "EB_X_CF: G2 차단 < EB_X",
        _pct(rep, "G2", "EB_X_CF") < _pct(rep, "G2", "EB_X"),
        [round(_pct(rep, "G2", "EB_X_CF"), 2), round(_pct(rep, "G2", "EB_X"), 2)],
    )
    add(
        "EB_X_CF: B1 검출 ≥ EB_X_PF + 5 %p",
        _pct(rep, "B1", "EB_X_CF") >= _pct(rep, "B1", "EB_X_PF") + 5.0,
        [round(_pct(rep, "B1", "EB_X_CF"), 1), round(_pct(rep, "B1", "EB_X_PF"), 1)],
    )
    add(
        "EB_X_CF: G3 차단 < EB_X",
        _pct(rep, "G3", "EB_X_CF") < _pct(rep, "G3", "EB_X"),
        [round(_pct(rep, "G3", "EB_X_CF"), 2), round(_pct(rep, "G3", "EB_X"), 2)],
    )
    add(
        "EB_X_DS_CM: B1 검출 > EB_X_DS_CK",
        _pct(rep, "B1", "EB_X_DS_CM") > _pct(rep, "B1", "EB_X_DS_CK"),
        [
            round(_pct(rep, "B1", "EB_X_DS_CM"), 1),
            round(_pct(rep, "B1", "EB_X_DS_CK"), 1),
        ],
    )
    add(
        "EB_X_DS_CM: G2 차단 < EB_X_DS_CK",
        _pct(rep, "G2", "EB_X_DS_CM") < _pct(rep, "G2", "EB_X_DS_CK"),
        [
            round(_pct(rep, "G2", "EB_X_DS_CM"), 2),
            round(_pct(rep, "G2", "EB_X_DS_CK"), 2),
        ],
    )
    add(
        "EB_X_DS_CM: B4 검출 < EB_X_DS_CK (평균 스크린은 램프에도 켜진다)",
        _pct(rep, "B4", "EB_X_DS_CM") < _pct(rep, "B4", "EB_X_DS_CK"),
        [
            round(_pct(rep, "B4", "EB_X_DS_CM"), 1),
            round(_pct(rep, "B4", "EB_X_DS_CK"), 1),
        ],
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
        "무선 FW QA #26 — 드리프트 인식 EB-X 사전분포 · 조건부 하한 · "
        "평균(z²) 스크린 (8규칙 × 8기준)"
    )
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {SP26.N_MAX}런 = {SP26.N_MAX * SP26.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"스크린(#24·#26): S_cond=median 또는 "
        f"mean(K≥{rep['min_info']} 지표의 K 조건부 z²) · "
        f"q={rep['screen_q2']} · sticky · 열람 {rep['screen_min_look']}부터"
    )
    lo.append(
        f"지표 산포 트리거(#26): S_scatter=최댓값 지표 1개를 뺀 "
        f"평균 z² · q={rep['scatter_q']} · "
        f"sticky · q 후보 {rep['scatter_qs']}"
    )
    lo.append(
        f"드리프트 인식 EB-X 사전분포(#26): 캘리브레이션 "
        f"{rep['cal_reps']:,} 중 드리프트 블록 "
        f"{rep['n_cal_drift']:,} 스트림만으로 슬랩 적합 · 사전확률 {rep['prior_drift']}"
    )
    lo.append("")
    lo.append("기준 (#18~#25 와 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in SP26.METHODS:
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
    for m in SP26.EXTRA_METHODS:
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
    for m in SP26.ALL_METHODS:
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
        + " ".join(f"{m[:12]:>13}" for m in SP26.ALL_METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SP26.ALL_METHODS:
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
    for m in SP26.ALL_METHODS:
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
        "스크린 비교 — 중앙값(z²) → 평균(z²) 풀링, sticky(2..6):"
    )
    lo.append(
        "  시나리오   중앙값 sticky / 평균 sticky   (열람 7 의심률: 중앙값 / 평균)"
    )
    for s in rep["scenario_order"]:
        p7 = rep["screen_profile"][s]["7"]
        st = rep["screen_profile"][s]["sticky_2_6"]
        lo.append(
            f"  {s:<8}  {st['med']:5.1f} / {st['mean']:5.1f}   "
            f"({p7['med_flag_pct']:4.1f} / {p7['mean_flag_pct']:4.1f})"
        )
    lo.append("")
    lo.append("운영점 q 별 중앙값·평균 스크린 sticky(2..6) — G2/G1 승수:")
    lo.append("  q     G1 med/mean   G2 med/mean   G3 med/mean    승수 med/mean")
    for row in rep["q_sweep"]:
        sc = row["scenarios"]
        lo.append(
            f"  {row['q']:.2f}   {sc['G1']['med']:4.1f}/{sc['G1']['mean']:4.1f}   "
            f"{sc['G2']['med']:4.1f}/{sc['G2']['mean']:4.1f}   "
            f"{sc['G3']['med']:4.1f}/{sc['G3']['mean']:4.1f}   "
            f"{row['lift_med']:4.2f}/{row['lift_mean']:4.2f}"
        )
    lo.append("")
    lo.append("기저율 무관성 — i.i.d. θ 별 스크린 sticky 의심률 (열람 2..7):")
    lo.append("  θ        중앙값(z²) 스크린                        평균(z²) 스크린")
    for row in rep["baseline_sweep"]:
        lo.append(
            f"  {row['theta_pct']:4.1f}%   "
            + " ".join(f"{x:5.1f}" for x in row["med_st"])
            + "   "
            + " ".join(f"{x:5.1f}" for x in row["mean_st"])
        )
    lo.append("")
    lo.append(
        "지표 산포 트리거 (S_scatter) — flag / sticky(q=0.05) / sticky(q=0.01):"
    )
    for s in rep["scenario_order"]:
        p7 = rep["screen_profile"][s]["7"]
        lo.append(
            f"  {s:<8}  flag {p7['scatter_flag_pct']:5.1f}%  "
            f"sticky {p7['scatter_sticky_pct']:5.1f}%  "
            f"(q=0.01 {p7['scatter_sticky99_pct']:5.1f}%)"
        )
    lo.append("")
    lo.append("지표 산포 트리거 운영점 q 별 EB_X_CF — 정상 차단률 · 불량 검출력 %:")
    lo.append(
        "  q      "
        + " ".join(f"{s:>6}" for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"))
    )
    for row in rep["scatter_q_sweep"]:
        lo.append(
            f"  {row['q']:.2f}   "
            + " ".join(
                f"{row['scenarios'][s]:6.1f}"
                for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B4")
            )
        )
    lo.append("")
    lo.append("드리프트 인식 EB-X 사전분포 — 스트림 사후 P_D (열람 5·6·7):")
    lo.append(
        "  시나리오  look  P_D 평균  P_D 중앙  P_D≥0.5%  P_D≥0.9%  "
        "ρ̃_안정중앙  ρ̃_사전분포중앙"
    )
    for s in ("G0", "G1", "G2", "G3", "B1", "B2", "B3", "B4", "B5"):
        for lk in ("5", "6", "7"):
            d = rep["drift_diag"][s][lk]
            lo.append(
                f"  {s:<6}  {lk:>4}  {d['p_d_mean']:8.3f}  {d['p_d_med']:8.3f}  "
                f"{d['p_d_ge50_pct']:7.1f}%  {d['p_d_ge90_pct']:7.1f}%  "
                f"{d['rho_s_med']:.4f}      {d['rho_dr_med']:.4f}"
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
        "참고 — #26 새 규칙: "
        + " · ".join(
            f"{m} {rows[m]['passed']}/{rows[m]['total']}"
            for m in ("EB_X_DR", "EB_X_CF", "EB_X_DS_CM")
        )
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in ("EB_X_DS_CK", "EB_X_PF", "EB_X_DR_CF", "EB_X_CF_CM")
        )
    )
    lo.append("")
    lo.append("수치 계약 (#26 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {SP26.METHOD_LABELS[m]}  [{SP26.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="drift_prior_gate.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day26" / "run.json"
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
