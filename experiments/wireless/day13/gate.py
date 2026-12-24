"""Release gate for the HIL automation bench run (wireless day 13).

Six criteria read off the run: cold-boot failures (the rail never discharged), runs that
started with a stale latch, corrupted images that escaped an unverified flash, false
timeouts against a slow boot, the share of healthy jobs whose reproducibility verdict was
not GREEN, and the job cycle time.  The red cell names the knob to turn.

    python3 experiments/wireless/day13/gate.py                # all scenarios
    python3 experiments/wireless/day13/gate.py --scn S4       # one scenario, exit 1 when red
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day13.hil_auto import SCENARIO_ORDER, SEEDS, run
except ImportError:  # run as a script
    from hil_auto import SCENARIO_ORDER, SEEDS, run  # type: ignore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scn", default=None)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--json")
    args = ap.parse_args()

    if args.jobs:
        rep = run(SEEDS[: args.seeds], jobs=args.jobs)
    else:
        rep = run(SEEDS[: args.seeds])
    per = rep["scenarios"]

    if args.scn:
        g = per[args.scn]["gate"]
        for c in g["checks"]:
            print(
                f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<16} {c['value']:<8} "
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
