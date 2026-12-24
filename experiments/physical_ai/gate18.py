"""18편 게이트 — 시스템 식별·도메인 랜덤화·능동 탐색을 한 화면에.

  · SysID 문  — A-최적 설계 RMS 오차 ≤ 0.2 % · 스텝보다 낮음 · 조건수가 스텝의 1/100 이하 ·
                모든 측정 설계 CI95 커버리지 ≥ 85 % · 무자극 노미널 ≥ 20 % · EKF 120틱 ≤ 5 % & 300틱 ≤ 2 %
  · DR 문     — SysID 보정 DR 성공률 ≥ 90 % · DR 없음 ≤ 30 % · 차이 ≥ 60 %p ·
                ±15 % DR 보다 p90 빠름 · ±50 % DR ≤ 50 % · 보정 DR 타임아웃 ≤ 10
  · 탐색 문   — 보정 시뮬레이터 가이드 ≥ 85 % · 무작위/LHS ≤ 5 % · 이분법 능동의 4배 이상 ·
                보정 안 된 시뮬레이터 가이드 ≤ 5 % · 잔차 0.02 ≤ 20 % · 잔차 0.01 ≥ 85 %

    python3 experiments/physical_ai/gate18.py
    python3 experiments/physical_ai/gate18.py --json reports/physical-ai-day18/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:  # 패키지로 불릴 때
    from experiments.physical_ai import sysid_active as S
except ImportError:  # 스크립트로 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import sysid_active as S  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def sysid_gate(sysid: dict[str, Any]) -> dict[str, Any]:
    d = sysid["designs"]
    ekf = sysid.get("ekf", {})
    at = ekf.get("rms_rel_err_pct_at", {})
    measured = ("const", "slow", "step", "prbs", "aopt")
    cov_min = min(d[k]["ci95_coverage_pct"] for k in measured)
    checks = [
        (
            "A-최적 설계 RMS 오차 ≤ 0.2 %",
            d["aopt"]["rms_rel_err_pct"] <= 0.2,
            d["aopt"]["rms_rel_err_pct"],
        ),
        (
            "A-최적 < 스텝 오차",
            d["aopt"]["rms_rel_err_pct"] < d["step"]["rms_rel_err_pct"],
            f"{d['aopt']['rms_rel_err_pct']} vs {d['step']['rms_rel_err_pct']}",
        ),
        (
            "A-최적 조건수 ≤ 스텝의 1/100",
            d["aopt"]["cond_median"] <= d["step"]["cond_median"] / 100.0,
            f"{d['aopt']['cond_median']} vs {d['step']['cond_median']}",
        ),
        ("모든 측정 설계 CI95 커버리지 ≥ 85 %", cov_min >= 85.0, cov_min),
        (
            "무자극(노미널) 오차 ≥ 20 %",
            d["none"]["rms_rel_err_pct"] >= 20.0,
            d["none"]["rms_rel_err_pct"],
        ),
        (
            "EKF 120틱 ≤ 5 % · 300틱 ≤ 2 %",
            at.get("120", 1e9) <= 5.0 and at.get("300", 1e9) <= 2.0,
            f"{at.get('120')} / {at.get('300')} %",
        ),
    ]
    return _pack(checks)


def dr_gate(dr: dict[str, Any]) -> dict[str, Any]:
    c = dr["conditions"]
    cal = c["dr_sysid_aopt"]
    prbs = c["dr_sysid_prbs"]
    checks = [
        (
            "SysID 보정 DR 성공률 ≥ 90 % (A-최적)",
            cal["success_pct"] >= 90.0,
            cal["success_pct"],
        ),
        (
            "SysID 보정 DR 성공률 ≥ 90 % (PRBS)",
            prbs["success_pct"] >= 90.0,
            prbs["success_pct"],
        ),
        (
            "DR 없음 성공률 ≤ 30 %",
            c["no_dr"]["success_pct"] <= 30.0,
            c["no_dr"]["success_pct"],
        ),
        (
            "보정 DR − DR 없음 ≥ 60 %p",
            cal["success_pct"] - c["no_dr"]["success_pct"] >= 60.0,
            round(cal["success_pct"] - c["no_dr"]["success_pct"], 1),
        ),
        (
            "보정 DR p90 ≤ ±15 % DR p90",
            cal["p90_time_s"] <= c["dr_sim_15"]["p90_time_s"],
            f"{cal['p90_time_s']} vs {c['dr_sim_15']['p90_time_s']}",
        ),
        (
            "±50 % DR 성공률 ≤ 50 %",
            c["dr_sim_50"]["success_pct"] <= 50.0,
            c["dr_sim_50"]["success_pct"],
        ),
        (
            "보정 DR 타임아웃 ≤ 10",
            max(cal["outcomes"]["timeout"], prbs["outcomes"]["timeout"]) <= 10,
            f"{cal['outcomes']['timeout']} / {prbs['outcomes']['timeout']}",
        ),
    ]
    return _pack(checks)


def exploration_gate(exp: dict[str, Any]) -> dict[str, Any]:
    m = exp["methods"]
    sweep = {round(x["residual"], 3): x["coverage_pct"] for x in exp["residual_sweep"]}
    worst02 = max(abs(sweep.get(0.02, 100.0)), abs(sweep.get(-0.02, 100.0)))
    best01 = min(sweep.get(0.01, 0.0), sweep.get(-0.01, 0.0))
    cal = m["sim_calibrated"]["coverage_pct"]
    checks = [
        ("보정 시뮬레이터 가이드 300회 ≥ 85 %", cal >= 85.0, cal),
        (
            "무작위 ≤ 5 %",
            m["uniform"]["coverage_pct"] <= 5.0,
            m["uniform"]["coverage_pct"],
        ),
        ("LHS ≤ 5 %", m["lhs"]["coverage_pct"] <= 5.0, m["lhs"]["coverage_pct"]),
        (
            "보정 가이드 ≥ 이분법 능동의 4배",
            cal >= 4.0 * m["bisect_active"]["coverage_pct"],
            f"{cal} vs {m['bisect_active']['coverage_pct']}",
        ),
        (
            "보정 안 된 시뮬레이터 가이드 ≤ 5 %",
            m["sim_raw"]["coverage_pct"] <= 5.0,
            m["sim_raw"]["coverage_pct"],
        ),
        ("잔차 |0.02| 커버리지 ≤ 20 %", worst02 <= 20.0, f"{worst02:.1f} %"),
        ("잔차 |0.01| 커버리지 ≥ 85 %", best01 >= 85.0, best01),
        (
            "보정 가이드 60회에 25 % 이상",
            m["sim_calibrated"]["curve"][1] >= 25.0,
            m["sim_calibrated"]["curve"][1],
        ),
    ]
    return _pack(checks)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "sysid": sysid_gate(res["sysid"]),
        "dr": dr_gate(res["dr"]),
        "exploration": exploration_gate(res["exploration"]),
    }
    return {
        "gates": gates,
        "green": all(g["green"] for g in gates.values()),
        "passed": sum(g["passed"] for g in gates.values()),
        "total": sum(g["total"] for g in gates.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--json", default=None, help="sysid_active.py --json 으로 저장한 결과를 읽는다"
    )
    ap.add_argument(
        "--save", default=None, help="실행 결과를 이 경로에 JSON 으로 남긴다"
    )
    args = ap.parse_args()

    if args.json and Path(args.json).exists():
        res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    else:
        res = S.run_all()
        if args.save:
            p = Path(args.save)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    report = evaluate(res)
    for name in ("sysid", "dr", "exploration"):
        g = report["gates"][name]
        print(f"[{name}] {g['passed']}/{g['total']} {'GREEN' if g['green'] else 'RED'}")
        for c in g["checks"]:
            print(f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']}  ({c['value']})")
    print(
        f"→ 게이트 {report['passed']}/{report['total']} · {'GREEN' if report['green'] else 'RED'}"
    )
    return 0 if report["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
