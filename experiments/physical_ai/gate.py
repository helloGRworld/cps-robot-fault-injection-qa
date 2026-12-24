"""피지컬 AI QA 3대 병목 게이트 — 데이터·실시간 판단·평가를 한 화면에.

세 병목은 서로 다른 질문을 한다.

  · 데이터 문  — 실패 경계(운용 영역 108칸)를 성공·실패 양쪽에서 얼마나 덮었는가 (≥ 75 %)
  · 실시간 문  — 안전 감시 + 워치독 조합(V3)에서 충돌·위험 노출·TTC 위반이 0인가,
                 감시 자체의 실행 시간(최대)이 1 ms 안, p99 가 10 µs 안인가
  · 평가 문    — 이분법은 risky를 PASS로 통과시켰는데, 결합 오라클(불변식 + 연속 여유)은
                 baseline만 PROVEN으로 남기고 나머지를 REFUTED로 막는가

    python3 experiments/physical_ai/gate.py                          # 전체 실행 (약 12 s)
    python3 experiments/physical_ai/gate.py --json reports/physical-ai-day17/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:  # 패키지로 불릴 때
    from experiments.physical_ai import bottlenecks as B
except ImportError:  # 스크립트로 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import bottlenecks as B  # type: ignore


def data_gate(data: dict[str, Any]) -> dict[str, Any]:
    m3 = data["methods"]["M3_real2sim_boundary"]
    checks = [
        ("M3 경계 커버리지 ≥ 75 %", m3["coverage_pct"] >= 75.0, m3["coverage_pct"]),
        (
            "M3 밴드 표본 ≥ 500",
            m3["boundary_band_samples"] >= 500,
            m3["boundary_band_samples"],
        ),
        (
            "간극 보정 오분류 ≤ 1 %",
            m3["calibration"]["misclassified"] <= 0.01 * m3["calibration"]["evaluated"],
            f"{m3['calibration']['misclassified']}/{m3['calibration']['evaluated']}",
        ),
        (
            "M3 > M2 + 30 %p",
            m3["coverage_pct"]
            >= data["methods"]["M2_log_replay"]["coverage_pct"] + 30.0,
            f"{m3['coverage_pct']} vs {data['methods']['M2_log_replay']['coverage_pct']}",
        ),
    ]
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def realtime_gate(rt: dict[str, Any]) -> dict[str, Any]:
    v3 = rt["variants"]["V3_guard_watchdog"]
    g = v3.get("guard", {})
    checks = [
        ("V3 충돌 0", v3["collisions"] == 0, v3["collisions"]),
        ("V3 위험 노출 에피소드 0", v3["unsafe_episodes"] == 0, v3["unsafe_episodes"]),
        (
            "V3 TTC 위반 틱 0",
            v3["unsafe_ttc_ticks_total"] == 0,
            v3["unsafe_ttc_ticks_total"],
        ),
        (
            "V3 최소 TTC ≥ 0.80 s",
            (v3["min_ttc_worst_s"] or 0.0) >= B.TTC_FLOOR,
            v3["min_ttc_worst_s"],
        ),
        ("감시 최대 실행 < 1 ms", g.get("max_us", 1e9) < 1000.0, g.get("max_us")),
        ("감시 p99 < 10 µs", g.get("p99_us", 1e9) < 10.0, g.get("p99_us")),
    ]
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def oracle_gate(oracle: dict[str, Any]) -> dict[str, Any]:
    c = oracle["candidates"]
    checks = [
        (
            "기준선 회귀 게이트 PROVEN",
            c["baseline"]["regression_verdict"] == "PROVEN",
            c["baseline"]["regression_verdict"],
        ),
        (
            "기준선 불변식 위반 0",
            c["baseline"]["any_violation"] == 0,
            c["baseline"]["any_violation"],
        ),
        (
            "risky: 이분법 PASS(≥90 %)인데 회귀 REFUTED — 이분법이 놓친 회귀를 잡는다",
            c["risky"]["binary_verdict"] in ("PROVEN", "UNDECIDED")
            and c["risky"]["regression_verdict"] == "REFUTED",
            f"{c['risky']['binary_verdict']} → {c['risky']['regression_verdict']}",
        ),
        (
            "fast 회귀 게이트 REFUTED",
            c["fast"]["regression_verdict"] == "REFUTED",
            c["fast"]["regression_verdict"],
        ),
        (
            "broken 이분법·불변식 모두 REFUTED",
            c["broken"]["binary_verdict"] == "REFUTED"
            and c["broken"]["invariant_verdict"] == "REFUTED",
            f"{c['broken']['binary_verdict']} / {c['broken']['invariant_verdict']}",
        ),
        (
            "이분법이 못 본 회귀 비율 ≥ 50 %",
            oracle["summary"]["binary_blind_pct"] >= 50.0,
            oracle["summary"]["binary_blind_pct"],
        ),
    ]
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "data": data_gate(res["data"]),
        "realtime": realtime_gate(res["realtime"]),
        "oracle": oracle_gate(res["oracle"]),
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
        "--json", default=None, help="bottlenecks.py --json 으로 저장한 결과를 읽는다"
    )
    ap.add_argument(
        "--save", default=None, help="실행 결과를 이 경로에 JSON 으로 남긴다"
    )
    args = ap.parse_args()

    if args.json and Path(args.json).exists():
        res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    else:
        res = B.run_all()
        if args.save:
            p = Path(args.save)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    report = evaluate(res)
    for name in ("data", "realtime", "oracle"):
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
