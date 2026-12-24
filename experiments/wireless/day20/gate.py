"""무선 FW QA #20 — 수축 ρ̂ + 조건부 2단 게이트 (8규칙 × 8기준, #18/#19 와 같은 기준).

``shrunk_rho_gate.run()`` 의 몬테카를로 결과(9개 릴리스 회귀 시나리오 × 30,000회, 고정 시드)로
#18/#19 의 여덟 기준을 여덟 규칙으로 채점한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 기준 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) · 오귀인(B3) · savings

    python3 experiments/wireless/day20/gate.py --from-json reports/wireless-day20/run.json \\
        --json reports/wireless-day20/gate.json --txt reports/wireless-day20/gate-run.txt
    python3 experiments/wireless/day20/gate.py --from-json reports/wireless-day20/run.json \\
        --method EB_COND
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.wireless.day20 import shrunk_rho_gate as SG20  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import shrunk_rho_gate as SG20  # type: ignore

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
RECOMMENDED = ("EB_2S",)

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


def evaluate(rep: dict) -> dict:
    rows = {}
    for m in SG20.METHODS:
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
        rows[m] = dict(
            method=m,
            label=SG20.METHOD_LABELS[m],
            error=SG20.METHOD_ERROR[m],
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
    green = [m for m in SG20.METHODS if rows[m]["passed"] == rows[m]["total"]]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=l, unit=u, group=gr, desc=desc)
            for k, sh, d, l, u, gr, desc in CRITERIA
        ],
        rows=rows,
        green=green,
        total_cells=len(SG20.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SG20.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in SG20.METHODS),
        total_iid=len(SG20.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in SG20.METHODS),
        total_nonstationary=len(SG20.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    env = rep["env"]
    L = []
    L.append("무선 FW QA #20 — 수축 ρ̂(계층 EB) + 조건부 2단 게이트 (8규칙 × 8기준)")
    L.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    L.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} (최대 {SG20.N_MAX}런 = {SG20.N_MAX * SG20.RUN_S / 60:.1f}분)"
    )
    L.append(
        f"기준 θ={SG20.THETA_OK} % · 한쪽 α={SG20.ALPHA_SIDE * 100:.1f} % · α₂={SG20.ALPHA2} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{SG20.RHO_CAP})"
    )
    L.append(
        f"EB 사전분포: 캘리브레이션 {rep['cal']['reps']:,}스트림(seed {rep['cal']['seed']}, "
        f"안정 {rep['cal']['mix'][0]:.0%}/드리프트 {rep['cal']['mix'][1]:.0%}/버스트 {rep['cal']['mix'][2]:.0%}) · "
        f"교차 절사 {rep['cross_trim_default']} (강건 변형 {rep['cross_trim_robust']})"
    )
    L.append(
        f"조건부 2단: 버스트 의심 = 최고 구간 z² 몫 ≥ {rep['cond_h_thresh']} & "
        f"나머지 구간 실패율 ≤ {rep['cond_rest_thresh']}·θ"
    )
    L.append("")
    L.append("기준 (#18/#19 와 동일 — i.i.d. 3 + 비정상 5):")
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
    for m in SG20.METHODS:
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
    L.append("")
    L.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"8규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · 비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    L.append("")
    L.append("빨간 칸과 이유:")
    for m in SG20.METHODS:
        row = rows[m]
        if not row["red"]:
            L.append(f"  {m}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {_fmt(c['value'], c['unit'])} (기준 {cond}{_fmt(c['limit'], c['unit'])})"
                    )
            L.append(f"  {m}: {row['passed']}/{row['total']} — " + " · ".join(desc))
    L.append("")
    L.append(
        "9개 릴리스 회귀 시나리오 — 정상=차단률(오탐) · 불량=회귀 지표 검출력 · 평균 런:"
    )
    L.append(
        "  시나리오                 구분  "
        + " ".join(f"{m[:12]:>13}" for m in SG20.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in SG20.METHODS:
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
    for m in SG20.METHODS:
        b3 = _g(rep, "B3", m)
        rel = rep["reliability"][m]
        L.append(
            f"  {m:<16}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rel['false_alarm']:>7.2f}%  {rel['detection']:>6.1f}%  {rel['accuracy']:>6.1f}%  "
            f"{rel['ppv']:>5.1f}%  {rel['savings']:>5.1f}%"
        )
    L.append("")
    L.append("EB 수축 ρ̂ 분포 (열람 7=765런, 중앙값) — 플러그인 vs EB, 경계 hi 중앙값:")
    L.append("  시나리오    ρ_plug  ρ_EB  EB 0%  hi_plug  hi_EB  (FIXED)")
    for s in rep["scenario_order"]:
        p = rep["profile"][s]["7"]
        L.append(
            f"  {s:<6}     {p['rho_plug_med']:>6.4f}  {p['rho_eb_med']:>6.4f}  {p['eb_zero_pct']:>4.1f}%  "
            f"{p['hi_plug_med']:>6.0f}  {p['hi_eb_med']:>5.0f}  ({p['hi_fixed']})"
        )
    L.append("")
    L.append("EB 사전분포 적합값 (열람 4·6·7): π1 · μ1 · τ² · 귀무 (mu0, vu0):")
    for i in (4, 6, 7):
        p = rep["eb_pars"][str(i)]
        L.append(
            f"  i={i} n={SG20.LOOKS[i]:>3}: π1={p['pi1']:.3f} μ1={p['mu1']:.3f} τ²={p['tau2']:.3f} "
            f"mu0={p['mu0']:.3f} vu0={p['vu0']:.4f} (mt={p['mt']:.3f} st={p['st']:.3f} mc={p['mc']:.3f} sc={p['sc']:.3f})"
        )
    L.append("")
    L.append("드리프트 스윕 (경계 2.0 %, i.i.d.→σ, FWER %):")
    for row in rep["drift_sweep"]:
        L.append(
            f"  σ={row['sigma']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in SG20.METHODS)
        )
    L.append("")
    L.append("버스트 스윕 (기준 1.5 %, FWER %):")
    for row in rep["burst_sweep"]:
        L.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in SG20.METHODS)
        )
    L.append("")
    L.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        L.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.1f}" for m in SG20.METHODS
            )
        )
    L.append("")
    L.append(
        "조건부 2단 — 1차 알람 중 버스트 의심으로 표시된 수 (9개 시나리오 합, EB_COND):"
    )
    L.append(
        "  "
        + "  ".join(
            f"{s}:{rep['grid'][s]['methods']['EB_COND']['n_suspect']}/{rep['grid'][s]['methods']['EB_COND']['n_alarms']}"
            for s in rep["scenario_order"]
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
    return "\n".join(L) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"][m]
    print(f"{m} · {SG20.METHOD_LABELS[m]}  [{SG20.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="shrunk_rho_gate.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day20" / "run.json"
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
        )
        q.write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", q)

    ok = all(ev["rows"][m]["passed"] == ev["rows"][m]["total"] for m in RECOMMENDED)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
