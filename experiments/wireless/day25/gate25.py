"""무선 FW QA #25 — EB-X 드리프트 공분산 보완 · 조건부 순위·런 스크린 게이트 (8규칙 × 8기준).

``drift_cov_rank.run()`` 의 몬테카를로 결과(9개 릴리스 회귀 시나리오 × 30,000회, 고정 시드)로
#18~#24 의 여덟 기준을 여덟 규칙으로 채점한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 기준 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) · 오귀인(B3) · savings

주 규칙 8개: OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천) · EB_X_DS_CK(#24 추천)
            · EB_X_PF(#25 풀링 하한) · EB_X_DC_RR(#25 순위·런 게이트 풀링 하한)
참고 행(합산 제외): EB_X_PF_CK · EB_X_DC_SL · EB_X_DS_CK_Q18 · EB_2S

    python3 experiments/wireless/day25/gate25.py --from-json reports/wireless-day25/run.json \\
        --json reports/wireless-day25/gate.json --txt reports/wireless-day25/gate-run.txt
    python3 experiments/wireless/day25/gate25.py --from-json reports/wireless-day25/run.json \\
        --method EB_X_PF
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
    from experiments.wireless.day25 import drift_cov_rank as SP25  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import drift_cov_rank as SP25  # type: ignore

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
        "B1 급성 1개 지표 5 % 회귀 — 미탐률 ≤ 5 % (검출력 ≥ 95 %)",
    ),
    (
        "alpha_drift",
        "α drift",
        "le",
        2.5,
        "%",
        "nonstationary",
        "G2 경계 아래 1.5 % 빌드 + 드리프트 σ=0.6 — 차단률 ≤ 2.5 %",
    ),
    (
        "alpha_burst",
        "α burst",
        "le",
        2.5,
        "%",
        "nonstationary",
        "G3 정상 0.5 % 빌드 + 간헐 버스트 λ=0.30 — 차단률 ≤ 2.5 %",
    ),
    (
        "miss_ramp",
        "miss 점진",
        "le",
        10.0,
        "%",
        "nonstationary",
        "B4 점진 회귀 0.5→8 % 램프 — 미탐률 ≤ 10 % (검출력 ≥ 90 %)",
    ),
    (
        "misattrib",
        "오귀인",
        "le",
        5.0,
        "%",
        "nonstationary",
        "B3 회귀 5 % + 버스트 — 차단했지만 회귀 지표를 못 짚은 비율 ≤ 5 %",
    ),
    (
        "savings",
        "savings",
        "ge",
        20.0,
        "%",
        "nonstationary",
        "9개 시나리오 평균 런 절감 ≥ 20 % (고정 765런 단일 열람 대비)",
    ),
)
CRIT_KEYS = [c[0] for c in CRITERIA]
IID_KEYS = [c[0] for c in CRITERIA if c[5] == "iid"]
NONSTATIONARY_KEYS = [c[0] for c in CRITERIA if c[5] == "nonstationary"]
RECOMMENDED = ("EB_X_DS",)  # #23 이래 스탠딩 최선 5/8 — 이번에도 유지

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
        label=SP25.METHOD_LABELS[m],
        error=SP25.METHOD_ERROR[m],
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
    rows = {m: _score_row(rep, m) for m in SP25.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in SP25.EXTRA_METHODS}
    green = [m for m in SP25.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in SP25.EXTRA_METHODS
        if extra_rows[m]["passed"] == extra_rows[m]["total"]
    ]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=l, unit=u, group=gr, desc=desc)
            for k, sh, d, l, u, gr, desc in CRITERIA
        ],
        rows=rows,
        extra_rows=extra_rows,
        green=green,
        extra_green=extra_green,
        total_cells=len(SP25.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SP25.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SP25.METHODS),
        total_iid=len(SP25.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SP25.METHODS),
        total_nonstationary=len(SP25.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    extra = ev["extra_rows"]
    env = rep["env"]
    L = []
    L.append(
        "무선 FW QA #25 — EB-X 드리프트 공분산 보완 · 조건부 순위·런 스크린 (8규칙 × 8기준)"
    )
    L.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    L.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} (최대 {SP25.N_MAX}런 = {SP25.N_MAX * SP25.RUN_S / 60:.1f}분)"
    )
    L.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    L.append(
        f"조건부 기울기 스크린(#24): S_cond=median(K≥{rep['min_info']} 지표의 z²) · q={rep['screen_q2']} · "
        f"sticky={rep['sticky']} (열람 {rep['screen_min_look']}부터) · 구 스크린 q={rep['old_screen_q']}"
    )
    L.append(
        f"조건부 순위·런 스크린(#25): (열람, K) 다항 표 {rep['rr_rounds']}회/K·K≤{rep['rr_k_max']} "
        f"(표 seed {rep['rr_seed']}) · 순위=Spearman 상측 mid-p · 런=부호열 런 수 하측 mid-p · "
        f"S_rank·S_run·S_rr=max · q={rep['q_rr']} · sticky"
    )
    L.append(
        f"드리프트 공분산 보완: ① lag-1 자기공분산 적분 K_acf · "
        f"② 스트림 풀링 하한 ρ̃_j ← max(ρ̃_j, ρ20) (EB_X_PF) · 하한 가드 ρ_d={rep['drift_margin']}"
    )
    L.append("")
    L.append("기준 (#18~#24 와 동일 — i.i.d. 3 + 비정상 5):")
    for i, (key, short, direction, limit, unit, group, desc) in enumerate(CRITERIA, 1):
        L.append(f"  {i}. [{key:<11}] ({group:<13}) {desc}")
    L.append("")
    head = (
        "방법             "
        + " ".join(f"{i:>11}" for i in range(1, len(CRITERIA) + 1))
        + "   점수  (iid / 비정상)"
    )
    L.append(head)
    L.append("                 " + " ".join(f"{c[1]:>11}" for c in CRITERIA))
    L.append("-" * (len(head) + 18))
    for m in SP25.METHODS:
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        L.append(
            f"{m:<16}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  ({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    L.append("  " + "-" * (len(head) + 10) + "  (참고 행 — 합산 제외)")
    for m in SP25.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        L.append(
            f"{m:<16}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  ({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    L.append("")
    L.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"8규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · 비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    L.append("")
    L.append("빨간 칸과 이유:")
    for m in SP25.ALL_METHODS:
        row = rows.get(m) or extra.get(m)
        tag = "" if m in rows else " (참고)"
        if not row["red"]:
            L.append(f"  {m}{tag}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {_fmt(c['value'], c['unit'])} (기준 {cond}{_fmt(c['limit'], c['unit'])})"
                    )
            L.append(
                f"  {m}{tag}: {row['passed']}/{row['total']} — " + " · ".join(desc)
            )
    L.append("")
    L.append(
        "9개 릴리스 회귀 시나리오 — 정상=차단률(오탐) · 불량=회귀 지표 검출력 · 평균 런:"
    )
    L.append(
        "  시나리오                 구분  "
        + " ".join(f"{m[:12]:>13}" for m in SP25.ALL_METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SP25.ALL_METHODS:
            g = _g(rep, s, m)
            if good:
                cells.append(f"{g['p_block']:>6.1f}% {g['mean_runs']:>4.0f}")
            else:
                cells.append(f"{g['power_any']:>6.1f}% {g['mean_runs']:>4.0f}")
        L.append(
            f"  {s} {SCN_SHORT[s]:<20} {'정상' if good else '불량'}  " + " ".join(cells)
        )
    L.append("")
    L.append(
        "대표 지표 — B3(회귀+버스트) 오귀인률 · FDR · 정상 4·불량 5 통합 판정 신뢰도:"
    )
    L.append(
        "  방법              B3 오귀인  B3 FDR   통합 오탐  검출력   정확도   PPV    절감"
    )
    for m in SP25.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rel = rep["reliability"][m]
        L.append(
            f"  {m:<16}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rel['false_alarm']:>7.2f}%  {rel['detection']:>6.1f}%  {rel['accuracy']:>6.1f}%  "
            f"{rel['ppv']:>5.1f}%  {rel['savings']:>5.1f}%"
        )
    L.append("")
    L.append("스크린 진단 — G2/G1 판별력 재검증 (sticky, 열람 2..6 · 열람 6 단일):")
    L.append(
        "  시나리오   기울기 sticky / 순위 / 런 / max   (열람 6 의심률: 기울기 / 순위 / 런 / max)"
    )
    for s in rep["scenario_order"]:
        p6 = rep["screen_profile"][s]["6"]
        L.append(
            f"  {s:<8}  {p6['slope_sticky_pct']:5.1f} / {p6['rank_sticky_pct']:5.1f} / "
            f"{p6['run_sticky_pct']:5.1f} / {p6['max_sticky_pct']:5.1f}   "
            f"({p6['slope_flag_pct']:4.1f} / {p6['rank_flag_pct']:4.1f} / "
            f"{p6['run_flag_pct']:4.1f} / {p6['max_flag_pct']:4.1f})"
        )
    L.append("")
    L.append("운영점 q 별 순위·런·max sticky(2..6) — G2/G1 승수:")
    L.append(
        "  q      G1 rank/run/max    G2 rank/run/max    G3 rank/run/max    승수 rank/run/max"
    )
    for row in rep["q_sweep"]:
        sc = row["scenarios"]
        L.append(
            f"  {row['q']:.2f}   "
            f"{sc['G1']['rank']:4.1f}/{sc['G1']['run']:4.1f}/{sc['G1']['max']:4.1f}   "
            f"{sc['G2']['rank']:4.1f}/{sc['G2']['run']:4.1f}/{sc['G2']['max']:4.1f}   "
            f"{sc['G3']['rank']:4.1f}/{sc['G3']['run']:4.1f}/{sc['G3']['max']:4.1f}   "
            f"{row['lift_rank']:4.2f}/{row['lift_run']:4.2f}/{row['lift_max']:4.2f}"
        )
    L.append("")
    L.append("기저율 무관성 — i.i.d. θ 별 스크린 sticky 의심률 (열람 2..7):")
    L.append(
        "  θ        기울기 conditioned                       순위                              런                                max"
    )
    for row in rep["baseline_sweep"]:
        L.append(
            f"  {row['theta_pct']:4.1f}%   "
            + " ".join(f"{x:5.1f}" for x in row["slope_st"])
            + "   "
            + " ".join(f"{x:5.1f}" for x in row["rank_st"])
            + "   "
            + " ".join(f"{x:5.1f}" for x in row["run_st"])
            + "   "
            + " ".join(f"{x:5.1f}" for x in row["max_st"])
        )
    L.append("")
    L.append(
        "드리프트 공분산 진단 — lag-1 자기공분산 적분(ê, ĉ, K_acf) · EB-X 약한 고리(차단 스트림의 뚫은 지표 ρ̃ vs 스트림 최대 ρ̃):"
    )
    L.append(
        "  시나리오 look  ê_mean   ĉ_mean   K_acf중앙  차단%   ρ_뚫은지표  ρ_스트림최대"
    )
    for s in ("G0", "G1", "G2", "G3", "B1", "B4"):
        for i in ("5", "6", "7"):
            d = rep["diag"][s][i]
            lg, wl = d["lag"], d["weak_link"]
            rc = wl.get("rho_cross_med")
            rm = wl.get("rho_max_med")
            L.append(
                f"  {s:<4} {i:>4}  {lg['e_mean']:+7.3f}  {lg['c_mean']:+7.3f}  {lg['k_acf_med']:>8.3f}  "
                f"{wl['block_pct']:6.2f}  "
                f"{(f'{rc:.4f}' if rc is not None else '   —  '):>8}   "
                f"{(f'{rm:.4f}' if rm is not None else '   —  '):>8}"
            )
    L.append("")
    L.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        L.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in row["methods"])
        )
    L.append("")
    L.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        L.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in row["methods"])
        )
    L.append("")
    L.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        L.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.1f}" for m in row["methods"]
            )
        )
    L.append("")
    rec = RECOMMENDED[0]
    r = rows[rec]
    verdict = (
        f"{rec} 가 8/8 GREEN"
        if r["passed"] == r["total"]
        else f"{rec} {r['passed']}/{r['total']} — 빨간 칸: " + " · ".join(r["red"])
    )
    L.append(f"판정: {verdict}")
    L.append(
        "참고 — #25 새 규칙: "
        + " · ".join(
            f"{m} {rows[m]['passed']}/{rows[m]['total']}"
            for m in ("EB_X_PF", "EB_X_DC_RR")
        )
        + " · (참고) "
        + " · ".join(
            f"{m} {extra[m]['passed']}/{extra[m]['total']}"
            for m in ("EB_X_PF_CK", "EB_X_DC_SL")
        )
    )
    return "\n".join(L) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {SP25.METHOD_LABELS[m]}  [{SP25.METHOD_ERROR[m]}]")
    for c in row["checks"]:
        cond = "≤" if c["direction"] == "le" else "≥"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<10} ({c['group']:<13}) "
            f"{_fmt(c['value'], c['unit']):>8}  ({cond}{_fmt(c['limit'], c['unit'])})  {c['desc']}"
        )
    print(f"  {row['passed']}/{row['total']}  red={row['red']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--from-json", default=None, help="drift_cov_rank.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day25" / "run.json"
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
        )
        q.write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", q)

    ok = all(ev["rows"][m]["passed"] == ev["rows"][m]["total"] for m in RECOMMENDED)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
