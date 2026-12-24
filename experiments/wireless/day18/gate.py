"""무선 FW QA #18 — 비정상·비독립 스트림 게이트 (5규칙 × 8기준).

``nonstationary_gate.run()`` 의 몬테카를로 결과(9개 릴리스 회귀 시나리오 × 20,000회, 고정 시드)로
#17의 보정 규칙 다섯(SINGLE · NAIVE · BONF_OBF · HOLM_OBF · BH_POCOCK)을 여덟 기준으로 채점한다.

기준은 두 묶음이다.
  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1): #17 계약이 그대로 재현되는가
  · 비정상 기준 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) · 오귀인(B3) · savings

    python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json \\
        --json reports/wireless-day18/gate.json --txt reports/wireless-day18/gate-run.txt
    python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json \\
        --method BH_POCOCK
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
    from experiments.wireless.day18 import nonstationary_gate as NG  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import nonstationary_gate as NG  # type: ignore

# 이번 편의 여덟 기준 — (key, 짧은 이름, 방향, 한계값, 단위, 묶음, 설명)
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
RECOMMENDED = ("BONF_OBF", "HOLM_OBF", "BH_POCOCK")

# 시나리오 짧은 이름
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
    for m in NG.ALL_METHODS:
        met = metrics_for(rep, m)
        checks = []
        for key, short, direction, limit, unit, group, desc in CRITERIA:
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
                    group=group,
                    desc=desc,
                    value=disp,
                    raw=round(raw, 3),
                    ok=bool(ok),
                )
            )
        rows[m] = dict(
            method=m,
            label=NG.METHOD_LABELS[m],
            error=NG.METHOD_ERROR[m],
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
    green = [m for m in NG.ALL_METHODS if rows[m]["passed"] == rows[m]["total"]]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=l, unit=u, group=gr, desc=desc)
            for k, sh, d, l, u, gr, desc in CRITERIA
        ],
        rows=rows,
        green=green,
        total_cells=len(NG.ALL_METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in NG.ALL_METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in NG.ALL_METHODS),
        total_iid=len(NG.ALL_METHODS) * len(IID_KEYS),
        green_nonstationary=sum(
            rows[m]["nonstationary_passed"] for m in NG.ALL_METHODS
        ),
        total_nonstationary=len(NG.ALL_METHODS) * len(NONSTATIONARY_KEYS),
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    env = rep["env"]
    L = []
    L.append("무선 FW QA #18 — 비정상·비독립 HIL 스트림 게이트 (5규칙 × 8기준)")
    L.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    L.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} (최대 {NG.N_MAX}런 = {NG.N_MAX * NG.RUN_S / 60:.1f}분)"
    )
    L.append(
        f"기준 θ={NG.THETA_OK} % · 한쪽 α={NG.ALPHA_SIDE * 100:.1f} % · "
        f"드리프트 σ∈{rep['drift_sweep_sigmas']} φ={rep['drift_phi']} · "
        f"버스트 λ∈{NG.BURST_RATES} L={NG.BURST_LEN} p_burst={NG.BURST_P}"
    )
    L.append("")
    L.append("기준 (i.i.d. 3 + 비정상 5):")
    for i, (key, short, direction, limit, unit, group, desc) in enumerate(CRITERIA, 1):
        L.append(f"  {i}. [{key:<11}] ({group:<13}) {desc}")
    L.append("")
    head = (
        "방법        "
        + " ".join(f"{i:>11}" for i in range(1, len(CRITERIA) + 1))
        + "   점수  (iid / 비정상)"
    )
    L.append(head)
    L.append("            " + " ".join(f"{c[1]:>11}" for c in CRITERIA))
    L.append("-" * (len(head) + 16))
    for m in NG.ALL_METHODS:
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        L.append(
            f"{m:<12}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  ({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    L.append("")
    L.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"5규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · 비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']})"
    )
    L.append("")
    L.append("빨간 칸과 이유:")
    for m in NG.ALL_METHODS:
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
        + "  ".join(f"{m:>11}" for m in NG.ALL_METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in NG.ALL_METHODS:
            g = _g(rep, s, m)
            if good:
                cells.append(f"{g['p_block']:>6.1f}% {g['mean_runs']:>4.0f}")
            else:
                cells.append(f"{g['power_any']:>6.1f}% {g['mean_runs']:>4.0f}")
        L.append(
            f"  {s} {SCN_SHORT[s]:<20} {'정상' if good else '불량'}  "
            + "  ".join(cells)
        )
    L.append("")
    L.append(
        "대표 지표 — B3(회귀+버스트) 오귀인률 · FDR · 정상 4·불량 5 통합 판정 신뢰도:"
    )
    L.append(
        "  방법          B3 오귀인  B3 FDR   통합 오탐  검출력   정확도   PPV    절감"
    )
    for m in NG.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rel = rep["reliability"][m]
        L.append(
            f"  {m:<12}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rel['false_alarm']:>7.2f}%  {rel['detection']:>6.1f}%  {rel['accuracy']:>6.1f}%  "
            f"{rel['ppv']:>5.1f}%  {rel['savings']:>5.1f}%"
        )
    L.append("")
    L.append("드리프트 스윕 (경계 2.0 %, i.i.d.→σ, FWER %):")
    for row in rep["drift_sweep"]:
        L.append(
            f"  σ={row['sigma']:.2f}  과대산포×{row['overdispersion']['var_ratio']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in NG.ALL_METHODS)
        )
    L.append("")
    L.append(
        "버스트 스윕 (기준 1.5 %, FWER % — 괄호는 같은 평균 실패율의 i.i.d. 참조):"
    )
    for row in rep["burst_sweep"]:
        L.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}% 과대산포×{row['overdispersion']['var_ratio']:.2f}  "
            + "  ".join(
                f"{m}:{row['methods'][m]['fwer']:5.1f}({row['iid_ref'][m]['fwer']:4.1f})"
                for m in NG.ALL_METHODS
            )
        )
    L.append("")
    L.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 % / 평균 런):")
    for row in rep["ramp_sweep"]:
        L.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.1f}/{row['methods'][m]['mean_runs']:4.0f}"
                for m in NG.ALL_METHODS
            )
        )
    L.append("")
    verdict = (
        "#17 보정 게이트는 비정상 스트림 기준을 통과하지 못했다 — "
        "#19에서 과대산포 보정/안정성 사전 점검 필요"
        if not ev["green"]
        else f"GREEN: {', '.join(ev['green'])}"
    )
    L.append(f"판정: {verdict}")
    return "\n".join(L) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"][m]
    print(f"{m} · {NG.METHOD_LABELS[m]}  [{NG.METHOD_ERROR[m]}]")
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
        "--from-json", default=None, help="nonstationary_gate.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day18" / "run.json"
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
