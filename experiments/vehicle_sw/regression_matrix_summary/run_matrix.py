"""차량 SW QA #12 — 통합 회귀 매트릭스 실행기.

차량 SW QA #1~#11 의 README·시뮬레이션 정의·테스트·커밋 이력을 읽어
`reports/vehicle-sw-summary12/run.json` 을 만든다.

    python3 experiments/vehicle_sw/regression_matrix_summary/run_matrix.py \\
        --json reports/vehicle-sw-summary12/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.regression_matrix_summary import matrix as M

ROOT = M.ROOT
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-summary12" / "run.json"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #12 통합 회귀 매트릭스"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=DEFAULT_JSON,
        help="run.json 출력 경로 (기본 reports/vehicle-sw-summary12/run.json)",
    )
    args = parser.parse_args(argv)

    run = M.run_experiment()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(M.render_summary(run), end="")
    print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
