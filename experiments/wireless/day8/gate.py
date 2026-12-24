"""무선 FW QA #8 — 위협모델 기반 릴리스 게이트.

`threat_model.py`가 만든 리포트를 읽어, 게이트 하나가 릴리스 문을 열 수 있는지 본다.
기존 8종 게이트와 TARA 뒤에 붙인 15종 게이트를 같은 기준으로 채점하고,
하나라도 빨강이면 exit 1.

    python3 experiments/wireless/day8/threat_model.py --json reports/wireless-day8/threat_model.json
    python3 experiments/wireless/day8/gate.py            # exit 1 when a criterion fails
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day8, 작업 폴더에서 돌면 ./reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day8"
    return here.parent / "reports"


OUT = Path(os.environ.get("WIRELESS_DAY8_OUT", _default_out()))

RUNTIME_BUDGET_S = 2700  # 45분 — 야간 회귀 안에서 한 바퀴 도는 예산
RISK_COVERAGE_MIN = 60.0  # 위험 가중 커버리지 하한
CRITICAL_DETECT_MIN = 30.0  # 치명 위협 탐지율 Wilson 하한
RISK_PER_MIN_MIN = 5.0  # 분당 위험 감소(비용 효율)


@dataclass
class Check:
    cid: str
    what: str
    value: float
    op: str
    threshold: float
    ok: bool
    why: str


def _ok(value: float, op: str, threshold: float) -> bool:
    return {
        ">=": value >= threshold,
        "==": value == threshold,
        "<=": value <= threshold,
    }[op]


def evaluate(gate: dict, detection: list[dict], label: str) -> list[Check]:
    checks: list[Check] = []

    crit = [b for b in gate["by_band"]["critical"]["ids"]]
    crit_total = gate["by_band"]["critical"]["total"]
    crit_cov = crit_total - len(
        [i for i in crit if i in gate["partial"] or i not in gate["quality"]]
    )
    checks.append(
        Check(
            "C1",
            "치명 위협이 TC에 매핑됨",
            float(f"{100 * crit_cov / crit_total:.1f}"),
            ">=",
            100.0,
            _ok(100 * crit_cov / crit_total, ">=", 100.0),
            f"치명 {crit_total}건 중 매핑 {crit_cov}건, 누락 {','.join(crit) or '없음'}",
        )
    )

    checks.append(
        Check(
            "C2",
            "위험 가중 커버리지",
            gate["risk_covered_pct"],
            ">=",
            RISK_COVERAGE_MIN,
            _ok(gate["risk_covered_pct"], ">=", RISK_COVERAGE_MIN),
            f"남는 위험 {gate['risk_residual']}점 / {gate['risk_total']}점",
        )
    )

    unmapped = gate["stride_unmapped"]
    checks.append(
        Check(
            "C3",
            "STRIDE 여섯 범주 모두 매핑",
            float(len(unmapped)),
            "==",
            0.0,
            _ok(float(len(unmapped)), "==", 0.0),
            f"매핑 없는 범주 {','.join(unmapped) or '없음'}",
        )
    )

    det = {r["tid"]: r for r in detection}
    crit_ids = sorted(i for i, r in det.items() if r["band"] == "critical")
    floor = min(det[i]["low"] for i in crit_ids) if crit_ids else 0.0
    zeros = [i for i in crit_ids if det[i]["hits"] == 0]
    checks.append(
        Check(
            "C4",
            "치명 경로 탐지율 하한",
            round(floor, 1),
            ">=",
            CRITICAL_DETECT_MIN,
            _ok(floor, ">=", CRITICAL_DETECT_MIN) and not zeros,
            f"치명 경로 {len(crit_ids)}건, 0/300 {','.join(zeros) or '없음'}",
        )
    )

    checks.append(
        Check(
            "C5",
            "게이트 실행 시간",
            float(gate["seconds"]),
            "<=",
            RUNTIME_BUDGET_S,
            _ok(float(gate["seconds"]), "<=", RUNTIME_BUDGET_S),
            f"{gate['tests']}종 {gate['seconds']}초({gate['seconds'] / 60:.1f}분)",
        )
    )

    eff = gate["risk_covered"] / (gate["seconds"] / 60)
    checks.append(
        Check(
            "C6",
            "분당 위험 감소",
            round(eff, 2),
            ">=",
            RISK_PER_MIN_MIN,
            _ok(eff, ">=", RISK_PER_MIN_MIN),
            f"{gate['risk_covered']}점 ÷ {gate['seconds'] / 60:.1f}분",
        )
    )

    print(
        f"[{label}] {gate['tests']}종 · {gate['seconds']}초 · 위험 커버리지 {gate['risk_covered_pct']}%"
    )
    for c in checks:
        mark = "PASS" if c.ok else "FAIL"
        print(
            f"  {c.cid} {mark}  {c.what:<22} {c.value:>7} {c.op} {c.threshold:<6}  {c.why}"
        )
    print()
    return checks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=str(OUT / "threat_model.json"))
    ap.add_argument("--json", default=str(OUT / "gate.json"))
    args = ap.parse_args()

    rep = json.loads(Path(args.report).read_text())
    f = rep["findings"]
    legacy = evaluate(f["legacy"], f["detection"]["legacy"], "기존 게이트")
    tara = evaluate(f["tara"], f["detection"]["tara"], "TARA 게이트")

    out = {
        "legacy": [c.__dict__ for c in legacy],
        "tara": [c.__dict__ for c in tara],
        "legacy_failed": [c.cid for c in legacy if not c.ok],
        "tara_failed": [c.cid for c in tara if not c.ok],
        "budget": {
            "runtime_s": RUNTIME_BUDGET_S,
            "risk_coverage_min": RISK_COVERAGE_MIN,
            "critical_detect_min": CRITICAL_DETECT_MIN,
            "risk_per_min_min": RISK_PER_MIN_MIN,
        },
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(
        f"기존 {len(legacy) - len(out['legacy_failed'])}/{len(legacy)} 통과"
        f" · TARA {len(tara) - len(out['tara_failed'])}/{len(tara)} 통과"
    )
    print("wrote", args.json)
    sys.exit(0 if not out["tara_failed"] else 1)


if __name__ == "__main__":
    main()
