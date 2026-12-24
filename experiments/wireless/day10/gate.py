"""Release gate for the 72 h burn-in (wireless day 10).

Six criteria read straight off the soak report, so a run that regresses one number turns the
gate red. Two of them are about the *harness* rather than the build: a soak that never
measured a trend, or that leaves resets unattributed, is red even when the device looks calm.

    python3 experiments/wireless/day10/gate.py                  # candidate: E, 3 seeds
    python3 experiments/wireless/day10/gate.py --all            # matrix A~E
    python3 experiments/wireless/day10/gate.py --build E --seeds 5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day10.soak import (
        BUILD_ORDER,
        SEEDS,
        SEEDS_LONG,
        gate,
        gate_matrix,
        run,
    )
except ImportError:  # run as a script
    from soak import BUILD_ORDER, SEEDS, SEEDS_LONG, gate, gate_matrix, run  # type: ignore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default="E")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json")
    args = ap.parse_args()

    seeds = SEEDS if args.seeds == 3 else SEEDS_LONG[: args.seeds]
    rep = run(seeds=seeds, hours=72.0)
    rssi_ok = rep["classifiers"]  # keep the report shape the gate expects
    del rssi_ok

    if args.all:
        matrix = gate_matrix(rep)
        for name in BUILD_ORDER:
            g = matrix[name]
            print(
                f"{name} {rep['builds'][name]['label']:<24} {g['passed']}/6  red={g['red']}"
            )
        out = matrix
        code = 0 if matrix[args.build]["passed"] == 6 else 1
    else:
        g = gate(rep, args.build)
        for c in g["checks"]:
            print(
                f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<22} {c['value']}  ({c['note']})"
            )
        print(f"{args.build}: {g['passed']}/{g['total']}")
        out = g
        code = 0 if g["passed"] == g["total"] else 1

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
