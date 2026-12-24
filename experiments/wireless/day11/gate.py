"""Release gate for the RF congestion run (wireless day 11).

Six criteria read off the run, and one of them is about the *judgement* rather than the
link: a cause that could not be attributed is red, because a release note that says
"interference" without saying which kind cannot tell the next person what to change.

    python3 experiments/wireless/day11/gate.py                # all scenarios
    python3 experiments/wireless/day11/gate.py --scn S2       # one scenario, exit 1 when red
    python3 experiments/wireless/day11/gate.py --ap-view      # add the AP's scan + counters
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day11.rf_congestion import (
        SCENARIO_ORDER,
        SEEDS,
        gate,
        run,
    )
except ImportError:  # run as a script
    from rf_congestion import SCENARIO_ORDER, SEEDS, gate, run  # type: ignore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scn", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--ap-view", action="store_true")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--json")
    args = ap.parse_args()

    rep = run(SEEDS[: args.seeds])
    per = rep["scenarios"]

    if args.scn:
        g = gate(per[args.scn], ap_view=args.ap_view)
        for c in g["checks"]:
            print(
                f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<16} {c['value']}  ({c['note']})"
            )
        print(f"{args.scn}: {g['passed']}/{g['total']}")
        out, code = g, (0 if g["passed"] == g["total"] else 1)
    else:
        out = {}
        for s in SCENARIO_ORDER:
            g = rep["gate"][s]
            out[s] = g
            print(f"{s} {per[s]['label']:<22} {g['passed']}/6  red={g['red']}")
        g4 = rep["gate_ap"]
        print(f"S4 + AP view{'':<11}{g4['passed']}/6  red={g4['red']}")
        out["S4_ap"] = g4
        code = 0 if rep["gate"]["S0"]["passed"] == 6 else 1

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
