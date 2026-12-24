"""무선 FW QA #17 — 다중 메트릭 × 순차 검정 보정 게이트 (5규칙 × 8기준).

``multi_sequential_gate.run()`` 의 몬테카를로 결과(M=1·4·6·8·12 × ρ=0/0.5 × 6 시나리오, 60,000회)로
다섯 규칙을 여덟 기준으로 채점한다. 기준은 #16 게이트의 오류 통제·검출력·예산 틀 위에 이번 편의
두 축(다중 지표의 FWER/FDR, 상관 ρ=0.5 포함)을 얹었다.

    python3 experiments/wireless/day17/gate.py
    python3 experiments/wireless/day17/gate.py --json reports/wireless-day17/gate.json \
        --txt reports/wireless-day17/gate-run.txt
    python3 experiments/wireless/day17/gate.py --from-json reports/wireless-day17/run.json \
        --method BH_POCOCK   # 규칙별 상세
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day17 import multi_sequential_gate as SG  # type: ignore
except ImportError:  # run as a script
    import multi_sequential_gate as SG  # type: ignore

SCN_ALL = ("S0", "S1", "S2", "S3", "S4", "S5")
SCN_BAD = ("S2", "S3", "S4", "S5")
M_SWEEP = list(SG.M_SWEEP)
RHOS = [f"{r:g}" for r in SG.RHOS]
M_BIG = [m for m in M_SWEEP if m >= 4]

# 이번 편의 여덟 기준 — (key, 짧은 이름, 판정 방향, 한계값, 단위, 설명)
CRITERIA = (
    (
        "alpha_edge",
        "α edge",
        "le",
        2.5,
        "%",
        "경계 θ=2.0 % 전 지표 Global Null — M·ρ 전체 최악 FWER ≤ 2.5 % (한쪽 α)",
    ),
    (
        "alpha_norm",
        "α norm",
        "le",
        1.0,
        "%",
        "정상 0.5 % 전 지표 Global Null — 최악 FWER ≤ 1 % (정상 빌드 차단률)",
    ),
    (
        "alpha_partial",
        "α partial",
        "le",
        2.5,
        "%",
        "부분 불량 S2~S5 — 정상 지표를 하나라도 기각할 최악 FWER ≤ 2.5 %",
    ),
    (
        "fdr_partial",
        "FDR",
        "le",
        2.5,
        "%",
        "부분 불량 S2~S5 — 최악 FDR(가짜 발견 비율 평균) ≤ 2.5 %",
    ),
    (
        "power_5",
        "power 5 %",
        "ge",
        95.0,
        "%",
        "1개 지표 5 % 불량(S2) — M≥4·ρ 전체 최소 검출력 ≥ 95 %",
    ),
    (
        "power_complex",
        "power 3×",
        "ge",
        95.0,
        "%",
        "3개 지표 5 % 복합 불량(S4) — 최소 검출력 ≥ 95 %",
    ),
    (
        "budget",
        "budget",
        "le",
        75.0,
        "min",
        "불량 빌드(S2~S5) 최대 평균 실행 시간 ≤ 75분 (고정 765 단일 = 82.2분)",
    ),
    (
        "savings",
        "savings",
        "ge",
        25.0,
        "%",
        "M=12 6개 시나리오 평균 런 절감 ≥ 25 % (최악 ρ, 고정 765 단일 열람 대비)",
    ),
)
CRIT_KEYS = [c[0] for c in CRITERIA]
RECOMMENDED = ("BONF_OBF", "HOLM_OBF", "BH_POCOCK")


def _g(rep: dict, M: int, rho: str, scn: str, m: str) -> dict:
    return rep["grid"][f"M{M}_rho{rho}"][scn]["methods"][m]


def metrics_for(rep: dict, m: str) -> dict:
    """한 규칙의 여덟 기준 측정값."""
    edge = max(_g(rep, M, r, "S1", m)["fwer"] for M in M_SWEEP for r in RHOS)
    norm = max(_g(rep, M, r, "S0", m)["fwer"] for M in M_SWEEP for r in RHOS)
    partial = max(
        _g(rep, M, r, s, m)["fwer"] for M in M_BIG for r in RHOS for s in SCN_BAD
    )
    fdr = max(_g(rep, M, r, s, m)["fdr"] for M in M_BIG for r in RHOS for s in SCN_BAD)
    power_5 = min(_g(rep, M, r, "S2", m)["power_any"] for M in M_BIG for r in RHOS)
    power_cx = min(_g(rep, M, r, "S4", m)["power_any"] for M in M_BIG for r in RHOS)
    budget = max(
        _g(rep, M, r, s, m)["mean_min"] for M in M_BIG for r in RHOS for s in SCN_BAD
    )
    savings = min(
        100.0
        * (
            1.0
            - sum(_g(rep, 12, r, s, m)["mean_runs"] for s in SCN_ALL)
            / len(SCN_ALL)
            / SG.N_MAX
        )
        for r in RHOS
    )
    return dict(
        alpha_edge=edge,
        alpha_norm=norm,
        alpha_partial=partial,
        fdr_partial=fdr,
        power_5=power_5,
        power_complex=power_cx,
        budget=budget,
        savings=savings,
    )


def evaluate(rep: dict) -> dict:
    rows = {}
    for m in SG.ALL_METHODS:
        met = metrics_for(rep, m)
        checks = []
        for key, short, direction, limit, unit, desc in CRITERIA:
            raw = met[key]
            disp = round(raw, 1)  # 표시값(소수 첫째 자리)으로 판정
            ok = (disp <= limit + 1e-9) if direction == "le" else (disp >= limit - 1e-9)
            checks.append(
                dict(
                    key=key,
                    label=short,
                    direction=direction,
                    limit=limit,
                    unit=unit,
                    desc=desc,
                    value=disp,
                    raw=round(raw, 3),
                    ok=bool(ok),
                )
            )
        rows[m] = dict(
            method=m,
            label=SG.METHOD_LABELS[m],
            error=SG.METHOD_ERROR[m],
            reference=m not in SG.METHODS,
            metrics=met,
            checks=checks,
            passed=sum(1 for c in checks if c["ok"]),
            total=len(checks),
            red=[c["key"] for c in checks if not c["ok"]],
        )
    green = [m for m in SG.METHODS if rows[m]["passed"] == rows[m]["total"]]
    ref_green = [m for m in SG.EXTRA_METHODS if rows[m]["passed"] == rows[m]["total"]]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=l, unit=u, desc=desc)
            for k, sh, d, l, u, desc in CRITERIA
        ],
        rows=rows,
        green=green,
        ref_green=ref_green,
        total_cells=len(SG.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SG.METHODS),
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}" if unit == "min" else f"{v:.1f}%"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    env = rep["env"]
    L = []
    L.append("무선 FW QA #17 — 다중 메트릭 × 순차 검정 보정 게이트 (5규칙 × 8기준)")
    L.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    L.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"공통 충격 상관 ρ∈{rep['rhos']} · 정확 이항 정수 경계"
    )
    L.append(
        f"배치 열람 {list(SG.LOOKS)} (최대 {SG.N_MAX}런 = {SG.N_MAX * SG.RUN_S / 60:.1f}분) · "
        f"기준 θ={SG.THETA_OK}% · 한쪽 α={SG.ALPHA_SIDE * 100:.1f}% · "
        f"M 스윕 {M_SWEEP} · 시나리오 {list(SCN_ALL)}"
    )
    L.append("")
    L.append("기준:")
    for i, (key, short, direction, limit, unit, desc) in enumerate(CRITERIA, 1):
        L.append(f"  {i}. [{key:<13}] {desc}")
    L.append("")
    head = (
        "방법        "
        + " ".join(f"{i:>11}" for i in range(1, len(CRITERIA) + 1))
        + "   점수"
    )
    L.append(head)
    L.append("            " + " ".join(f"{c[1]:>11}" for c in CRITERIA))
    L.append("-" * (len(head) + 6))
    for m in list(SG.METHODS) + list(SG.EXTRA_METHODS):
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        tag = " (참고)" if row["reference"] else ""
        L.append(
            f"{m:<12}" + " ".join(cells) + f"   {row['passed']}/{row['total']}{tag}"
        )
    L.append("")
    L.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"5규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(참고 3규칙 GREEN: {', '.join(ev['ref_green']) if ev['ref_green'] else '없음'})"
    )
    L.append("")
    L.append("빨간 칸과 이유:")
    for m in SG.METHODS:
        row = rows[m]
        if not row["red"]:
            L.append(f"  {m}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {_fmt(c['value'], c['unit'])} "
                        f"(기준 {cond}{_fmt(c['limit'], c['unit'])})"
                    )
            L.append(f"  {m}: {row['passed']}/{row['total']} — " + " · ".join(desc))
    L.append("")
    L.append("M 스윕 경계 FWER (S1, p=2.0 % 전 지표) — ρ=0 / ρ=0.5:")
    L.append("   M      " + "".join(f"{m:>21}" for m in SG.METHODS))
    for M in M_SWEEP:
        cells = []
        for m in SG.METHODS:
            a = _g(rep, M, "0", "S1", m)["fwer"]
            b = _g(rep, M, "0.5", "S1", m)["fwer"]
            cells.append(f"{a:>9.1f} / {b:>9.1f}")
        L.append(f"  M={M:<3}  " + "  ".join(cells))
    L.append("")
    L.append("규칙별 상세 (M=12, ρ=0 / ρ=0.5):")
    for m in SG.ALL_METHODS:
        row = rows[m]
        L.append(
            f"  ── {m} · {SG.METHOD_LABELS[m]}  [{row['error']}]  {row['passed']}/{row['total']}"
        )
        for r in ("0", "0.5"):
            L.append(f"     ρ={r}")
            L.append("       시나리오  p%     FWER   FDR    검출력  평균런   평균분")
            for s in SCN_ALL:
                g = _g(rep, 12, r, s, m)
                p = (
                    (100 * SG.SCENARIOS[s]["p_good"])
                    if SG.SCENARIOS[s]["n_bad"] == 0
                    else 100 * SG.SCENARIOS[s]["p_bad"]
                )
                pw = "—" if g["power_any"] is None else f"{g['power_any']:.1f}"
                L.append(
                    f"       {s}      {p:>5.1f}  {g['fwer']:>6.1f} {g['fdr']:>5.1f} "
                    f"{pw:>7}  {g['mean_runs']:>7.1f}  {g['mean_min']:>6.1f}"
                )
        L.append("")
    L.append("검산 (ρ=0, 정확 이항 DP — 몬테카를로 아님):")
    an = rep["analytic"]
    L.append(
        f"  SINGLE   지표당 기각률 q={an['SINGLE']['q_pct']:.3f}%  "
        f"FWER(M=12)=1−(1−q)^12={an['SINGLE']['fwer_by_M']['12']:.2f}%"
    )
    L.append(
        f"  NAIVE    지표당 8배치 기각률 q={an['NAIVE']['q_pct']:.3f}%  "
        f"FWER(M=12)=1−(1−q)^12={an['NAIVE']['fwer_by_M']['12']:.2f}%"
    )
    L.append(
        f"  BONF_OBF 지표당 경계 기각률 q(M=12)={an['BONF_OBF']['q_pct_by_M']['12']:.3f}%  "
        f"FWER 상한(M=12)=1−(1−q)^12={an['BONF_OBF']['fwer_by_M']['12']:.2f}%"
    )
    return "\n".join(L) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"][m]
    print(f"{m} · {SG.METHOD_LABELS[m]}  [{row['error']}]")
    for c in row["checks"]:
        cond = "≤" if c["direction"] == "le" else "≥"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<12} "
            f"{_fmt(c['value'], c['unit']):>8}  ({cond}{_fmt(c['limit'], c['unit'])})  {c['desc']}"
        )
    print(f"  {row['passed']}/{row['total']}  red={row['red']}")
    print("  M 스윕 경계 FWER(S1):")
    for M in M_SWEEP:
        a = _g(rep, M, "0", "S1", m)["fwer"]
        b = _g(rep, M, "0.5", "S1", m)["fwer"]
        print(f"    M={M:<3} ρ=0: {a:5.1f}%   ρ=0.5: {b:5.1f}%")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    ap.add_argument("--reps", type=int, default=SG.REPS_DEFAULT)
    ap.add_argument(
        "--from-json", help="multi_sequential_gate.py --json 으로 만든 run.json 재사용"
    )
    args = ap.parse_args()

    if args.from_json:
        rep = json.loads(Path(args.from_json).read_text())
    else:
        rep = SG.run(args.reps)
    ev = evaluate(rep)
    text = render_text(ev, rep)
    print(text, end="")

    if args.method:
        print()
        _method_detail(ev, rep, args.method)
    if args.txt:
        p = Path(args.txt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        print("wrote", p)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        slim = dict(
            criteria=ev["criteria"],
            green=ev["green"],
            ref_green=ev["ref_green"],
            total_cells=ev["total_cells"],
            green_cells=ev["green_cells"],
            reps=rep["reps"],
            seed_base=rep["seed_base"],
            env=rep["env"],
            rows={
                m: {k: v for k, v in row.items() if k != "metrics"}
                for m, row in ev["rows"].items()
            },
        )
        p.write_text(json.dumps(slim, ensure_ascii=False, indent=1))
        print("wrote", p)

    ok = all(ev["rows"][m]["passed"] == ev["rows"][m]["total"] for m in RECOMMENDED)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
