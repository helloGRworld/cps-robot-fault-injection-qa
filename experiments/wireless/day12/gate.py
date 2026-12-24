"""Release gate for the host bus / log sync run (wireless day 12).

Six criteria read off the run: the bus occupancy budget, log loss, queue wait p99, the
residual after the 1 Hz sync pulse, the drift estimate error, and how often the sync
itself is refreshed.  A run where each red cell is a different name is a useful run.

    python3 experiments/wireless/day12/gate.py                # all scenarios
    python3 experiments/wireless/day12/gate.py --scn S2       # one scenario, exit 1 when red
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day12.bus_sync import SCENARIO_ORDER, SEEDS, run
except ImportError:  # run as a script
    from bus_sync import SCENARIO_ORDER, SEEDS, run  # type: ignore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scn", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--json")
    args = ap.parse_args()

    rep = run(SEEDS[: args.seeds])
    per = rep["scenarios"]

    if args.scn:
        g = per[args.scn]["gate"]
        for c in g["checks"]:
            print(
                f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<14} {c['value']:<8} "
                f"{c['unit']:<4} ({c['note']})"
            )
        print(f"{args.scn}: {g['passed']}/{g['total']}")
        out, code = g, (0 if g["passed"] == g["total"] else 1)
    else:
        out = {}
        for s in SCENARIO_ORDER:
            g = per[s]["gate"]
            out[s] = g
            print(f"{s} {per[s]['label']:<18} {g['passed']}/6  red={g['red']}")
        code = 0 if per["S0"]["gate"]["passed"] == 6 else 1

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
