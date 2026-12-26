"""차량 SW QA #22 통합 회귀 매트릭스 실행기.

    python3 experiments/vehicle_sw/season23_summary/run_summary.py \\
        --json reports/vehicle-sw-summary22/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.season23_summary import season_matrix as M

DEFAULT_JSON = M.ROOT / "reports" / "vehicle-sw-summary22" / "run.json"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #22 시즌 2~3 통합 회귀 매트릭스 실행기"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    args = parser.parse_args(argv)

    run = M.run_experiment()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(M.render_summary(run), end="")
    print(f"run.json: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
