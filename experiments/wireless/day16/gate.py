"""무선 FW QA #16 — 순차 검정·다중 열람 보정 게이트 (6방법 × 8기준).

``sequential_gate.run()`` 의 정확 이항 DP 결과(765런 8배치)로 여섯 방법을 여덟 기준으로
채점한다. 기준은 #14 게이트의 '올바른 판정 ≥95 % · 오탐 ≤1 % · 미탐 ≤1 % · 120분 예산'
에 이번 편의 두 축(경계 p=2 %의 양방향 α 통제, 고정 765 대비 평균 런 절감)을 더했다.

    python3 experiments/wireless/day16/gate.py
    python3 experiments/wireless/day16/gate.py --json reports/wireless-day16/gate.json \
        --txt reports/wireless-day16/gate-run.txt
    python3 experiments/wireless/day16/gate.py --method OBF      # OBF 빌드별 상세
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day16 import sequential_gate as SG  # type: ignore
except ImportError:  # run as a script
    import sequential_gate as SG  # type: ignore

N_MAX = SG.N_MAX
SCN = SG.SCENARIO_ORDER
HEALTHY = ("S0", "S1")
BAD = ("S3", "S4", "S5", "S6")
BOUNDARY = "S2"

# 이번 편의 여덟 기준 — (key, 짧은 이름, 판정 방향, 한계값, 단위)
#   dir="le": 값 ≤ 한계, "ge": 값 ≥ 한계
CRITERIA = (
    (
        "alpha_block",
        "α block",
        "le",
        2.5,
        "%",
        "경계 p=2 % 오탐(REFUTED) ≤ 2.5 % — 한쪽 꼬리 명목 α",
    ),
    ("alpha_prove", "α prove", "le", 2.5, "%", "경계 p=2 % 거짓 증명(PROVEN) ≤ 2.5 %"),
    (
        "false_block",
        "false block",
        "le",
        1.0,
        "%",
        "정상 빌드(S0·S1) 차단(REFUTED) 최대 ≤ 1 %",
    ),
    (
        "false_pass",
        "false pass",
        "le",
        1.0,
        "%",
        "불량 빌드(S3~S6) 통과(PROVEN) 최대 ≤ 1 %",
    ),
    (
        "decision",
        "decision",
        "ge",
        95.0,
        "%",
        "올바른 판정 최소 ≥ 95 % (정상 PROVEN · 불량 REFUTED)",
    ),
    ("undecided", "undecided", "le", 5.0, "%", "미결률 최대 ≤ 5 % (정상·불량)"),
    ("budget", "budget", "le", 120.0, "min", "시나리오별 평균 실행 시간 최대 ≤ 120분"),
    (
        "savings",
        "savings",
        "ge",
        25.0,
        "%",
        "7빌드 평균 런 수 절감 ≥ 25 % (고정 765 단일 열람 대비)",
    ),
)
CRIT_KEYS = [c[0] for c in CRITERIA]


def _metrics(methods: dict) -> dict:
    """한 방법의 시나리오별 결과 dict → 여덟 기준의 측정값."""

    def pct(scn, key):
        return float(methods[scn][key])

    mean_runs = sum(float(methods[s]["mean_runs"]) for s in SCN) / len(SCN)
    return dict(
        alpha_block=pct(BOUNDARY, "refuted"),
        alpha_prove=pct(BOUNDARY, "proven"),
        false_block=max(pct(s, "refuted") for s in HEALTHY),
        false_pass=max(pct(s, "proven") for s in BAD),
        decision=min(
            min(pct(s, "proven") for s in HEALTHY), min(pct(s, "refuted") for s in BAD)
        ),
        undecided=max(pct(s, "undecided") for s in HEALTHY + BAD),
        budget=max(float(methods[s]["mean_min"]) for s in SCN),
        savings=100.0 * (1.0 - mean_runs / N_MAX),
        mean_runs=mean_runs,
        mean_min=mean_runs * SG.RUN_S / 60.0,
    )


def evaluate(rep: dict) -> dict:
    """여섯 방법(+참고 FIXED765) × 여덟 기준."""
    rows = {}
    for m in SG.METHODS:
        per = {s: rep["scenarios"][s]["methods"][m] for s in SCN}
        rows[m] = dict(
            method=m, label=SG.METHOD_LABELS[m], metrics=_metrics(per), scenarios=per
        )
    px = {s: rep["fixed765"][s] for s in SCN}
    rows["FIXED765"] = dict(
        method="FIXED765",
        label="참고: 고정 765 단일 열람",
        metrics=_metrics(px),
        scenarios=px,
        reference=True,
    )

    for name, row in rows.items():
        checks = []
        for key, short, direction, limit, unit, desc in CRITERIA:
            val = row["metrics"][key]
            ok = (val <= limit + 1e-9) if direction == "le" else (val >= limit - 1e-9)
            checks.append(
                dict(
                    key=key,
                    label=short,
                    direction=direction,
                    limit=limit,
                    unit=unit,
                    desc=desc,
                    value=round(val, 2),
                    ok=bool(ok),
                )
            )
        row["checks"] = checks
        row["passed"] = sum(1 for c in checks if c["ok"])
        row["total"] = len(checks)
        row["red"] = [c["key"] for c in checks if not c["ok"]]
    green = [m for m in SG.METHODS if rows[m]["passed"] == rows[m]["total"]]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=l, unit=u, desc=desc)
            for k, sh, d, l, u, desc in CRITERIA
        ],
        rows=rows,
        green=green,
        total_cells=len(SG.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in SG.METHODS),
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}" if unit == "min" else f"{v:.1f}%"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    env = rep["env"]
    lines = []
    lines.append("무선 FW QA #16 — 순차 검정·다중 열람 보정 게이트 (6방법 × 8기준)")
    lines.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lines.append(
        f"배치 열람 {list(SG.LOOKS)} (최대 {SG.N_MAX}런 = "
        f"{SG.N_MAX * SG.RUN_S / 60:.1f}분) · 기준 θ={SG.THETA_OK}% · "
        f"한쪽 α={SG.ALPHA_SIDE * 100:.1f}% · 정확 이항 DP"
    )
    lines.append("")
    lines.append("기준:")
    for i, (key, short, direction, limit, unit, desc) in enumerate(CRITERIA, 1):
        lines.append(f"  {i}. [{key:<11}] {desc}")
    lines.append("")
    head = (
        "방법      "
        + " ".join(f"{i:>10}" for i in range(1, len(CRITERIA) + 1))
        + "   점수"
    )
    lines.append(head)
    lines.append("          " + " ".join(f"{c[1]:>10}" for c in CRITERIA))
    lines.append("-" * (len(head) + 4))
    for m in list(SG.METHODS) + ["FIXED765"]:
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>6} {mark}")
        tag = " (참고)" if row.get("reference") else ""
        lines.append(
            f"{m:<10}" + " ".join(cells) + f"   {row['passed']}/{row['total']}{tag}"
        )
    lines.append("")
    lines.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"6방법 {ev['green_cells']}/{ev['total_cells']}칸 통과"
        " (참고 FIXED765 제외)"
    )
    lines.append("")
    lines.append("빨간 칸과 이유:")
    for m in SG.METHODS:
        row = rows[m]
        if not row["red"]:
            lines.append(f"  {m}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {c['value']}{c['unit']} "
                        f"(기준 {cond}{c['limit']}{c['unit']})"
                    )
            lines.append(f"  {m}: {row['passed']}/{row['total']} — " + " · ".join(desc))
    lines.append("")
    lines.append("빌드별 상세 (적중한 방법):")
    for m in ev["green"]:
        lines.append(
            f"  ── {m} · {SG.METHOD_LABELS[m]}  (평균 {rows[m]['metrics']['mean_runs']:.1f}런 · "
            f"{rows[m]['metrics']['mean_min']:.1f}분 · 절감 {rows[m]['metrics']['savings']:.1f}%)"
        )
        lines.append(
            "     시나리오  p %    PROVEN   REFUTED  미결    평균런   평균분   소비 α(누적 %)"
        )
        meta = rep["policies"][m]
        for s in SCN:
            r = rows[m]["scenarios"][s]
            lines.append(
                f"     {s}      {r['p_pct'] if 'p_pct' in r else 100 * SG.SCENARIOS[s]['p']:>5.2f}  "
                f"{r['proven']:>7.1f}  {r['refuted']:>7.1f}  {r['undecided']:>5.1f}  "
                f"{r['mean_runs']:>7.1f}  {r['mean_min']:>6.1f}"
            )
        if meta.get("lo"):
            lines.append(f"     경계 lo={meta['lo']}")
            lines.append(f"     경계 hi={meta['hi']}")
            lines.append(f"     소비 [PROVEN, REFUTED, 목표] %: {meta['spent']}")
        lines.append("")
    return "\n".join(lines) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"][m]
    print(f"{m} · {SG.METHOD_LABELS[m]}")
    for c in row["checks"]:
        cond = "≤" if c["direction"] == "le" else "≥"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<12} "
            f"{_fmt(c['value'], c['unit']):>8}  ({cond}{c['limit']}{c['unit']})  {c['desc']}"
        )
    print(f"  {row['passed']}/{row['total']}  red={row['red']}")
    print("  시나리오별:")
    for s in SCN:
        r = row["scenarios"][s]
        print(
            f"    {s} p={100 * SG.SCENARIOS[s]['p']:5.2f}%  PROVEN {r['proven']:5.1f}  "
            f"REFUTED {r['refuted']:5.1f}  미결 {r['undecided']:5.1f}  "
            f"{r['mean_runs']:6.1f}런 {r['mean_min']:5.1f}분"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument(
        "--method",
        default=None,
        help="한 방법의 기준별 상세 (FIXED/NAIVE/OBF/POCOCK/SPRT/ALWAYS/FIXED765)",
    )
    args = ap.parse_args()

    rep = SG.run()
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
        # 시나리오별 결과는 너무 길지 않게 요약값(stops 제외)만
        slim = json.loads(json.dumps(ev, ensure_ascii=False, default=str))
        for row in slim["rows"].values():
            for s, r in list(row["scenarios"].items()):
                r.pop("stops", None)
        p.write_text(json.dumps(slim, ensure_ascii=False, indent=1))
        print("wrote", p)

    # 종료 코드: 추천 방법(OBF)이 8/8 이면 0, 아니면 1
    return 0 if ev["rows"]["OBF"]["passed"] == ev["rows"]["OBF"]["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
