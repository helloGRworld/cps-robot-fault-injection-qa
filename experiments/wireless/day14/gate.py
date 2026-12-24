"""Release-gate matrix for the Wilson CI gate run (wireless day 14).

Six criteria per candidate build: the right verdict, a healthy build wrongly blocked (false
block), a bad build let through (false pass), the RED/FLAKY label, a RED claim that the data
does not support, and the average run time.  The same criteria score the day-13 5-repeat
gate (`--policy legacy`) and the Wilson ladder (`--policy wilson`); a red cell names what
to fix.

    python3 experiments/wireless/day14/gate.py                    # both policies, all builds
    python3 experiments/wireless/day14/gate.py --scn S2           # one build, exit 1 when red
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day14.wilson_gate import (
        SCENARIO_ORDER,
        SEEDS,
        TRIALS,
        run,
    )
except ImportError:  # run as a script
    from wilson_gate import SCENARIO_ORDER, SEEDS, TRIALS, run  # type: ignore


def _print_gate(scn: str, m: dict, policy: str) -> None:
    g = m[f"gate_{policy}"]
    for c in g["checks"]:
        val = "—" if c["value"] is None else f"{c['value']}"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<16} {val:<8} {c['unit']:<4} ({c['note']})"
        )
    print(f"{scn} {policy}: {g['passed']}/{g['total']}  red={g['red']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scn", default=None)
    ap.add_argument("--policy", choices=("legacy", "wilson", "both"), default="both")
    ap.add_argument("--seeds", type=int, default=len(SEEDS))
    ap.add_argument("--trials", type=int, default=TRIALS)
    ap.add_argument("--json")
    args = ap.parse_args()

    rep = run(seeds=SEEDS[: args.seeds], trials=args.trials)
    per = rep["scenarios"]
    policies = ("legacy", "wilson") if args.policy == "both" else (args.policy,)
    out = {}

    if args.scn:
        for pol in policies:
            _print_gate(args.scn, per[args.scn], pol)
        code = (
            0
            if all(
                per[args.scn][f"gate_{p}"]["passed"]
                == per[args.scn][f"gate_{p}"]["total"]
                for p in policies
            )
            else 1
        )
        out[args.scn] = {p: per[args.scn][f"gate_{p}"] for p in policies}
    else:
        for pol in policies:
            print(f"── {pol} " + "─" * 56)
            print(
                "build  "
                + " ".join(
                    f"{k:>13}"
                    for k in (
                        "decision",
                        "false_block",
                        "false_pass",
                        "kind",
                        "no_false_red",
                        "budget",
                    )
                )
                + "   score"
            )
            for s in SCENARIO_ORDER:
                g = per[s][f"gate_{pol}"]
                cells = []
                for c in g["checks"]:
                    if c["value"] is None:
                        cells.append(f"{'·':>13}")
                    else:
                        mark = "" if c["ok"] else "*"
                        cells.append(f"{str(c['value']) + mark:>13}")
                print(f"{s:<6} " + " ".join(cells) + f"   {g['passed']}/{g['total']}")
                out.setdefault(s, {})[pol] = g
        print("  * = red cell")
        code = (
            0
            if per["S0"]["gate_wilson"]["passed"] == per["S0"]["gate_wilson"]["total"]
            else 1
        )

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
