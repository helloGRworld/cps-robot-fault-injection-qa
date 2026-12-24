"""Release gate for the persistence work (wireless day 9).

Six criteria, each one able to fail on its own. The gate is deliberately dull: it reads the
same report the article quotes, so a run that regresses one counter turns the gate red.

    python3 experiments/wireless/day9/gate.py                 # candidate: E, exit 1 if red
    python3 experiments/wireless/day9/gate.py --all           # matrix for A~E
    python3 experiments/wireless/day9/gate.py --policy D --corrupt-rate 0.005
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:  # imported as a package from the test suite
    from experiments.wireless.day9.persistence import (
        DURATION_MS,
        POLICIES,
        SEEDS,
        TWT_MS,
        paired_history,
        run_history,
    )
except ImportError:  # run as a script
    from persistence import (  # type: ignore[no-redef]
        DURATION_MS,
        POLICIES,
        SEEDS,
        TWT_MS,
        paired_history,
        run_history,
    )

MIC_PER_REKEY_MAX = 3  # only the frames inside the SP where the completion was lost
WAKE_P95_MAX_MS = 5.0
PAIR_SEEDS = (101, 202, 303, 404, 505, 606, 707, 808, 909, 1010)


def measure(name: str, corrupt_rate: float) -> dict:
    policy = POLICIES[name]
    tot = dict(
        pn_reuse=0,
        dup_app_exec=0,
        stale_flags=0,
        mic_fail=0,
        rekey_completion_dropped=0,
        corrupt_caught=0,
        corrupt_absorbed=0,
        corruptions=0,
        resumes=0,
        frames_tx=0,
    )
    lat = 0.0
    for seed in SEEDS:
        sim = run_history(policy, seed, TWT_MS, DURATION_MS, corrupt_rate)
        m = sim.m
        tot["pn_reuse"] += m.pn_reuse
        tot["dup_app_exec"] += m.dup_app_exec
        tot["stale_flags"] += m.stale_flags
        tot["mic_fail"] += m.mic_fail
        tot["rekey_completion_dropped"] += m.rekey_completion_dropped
        tot["corrupt_caught"] += m.corrupt_caught
        tot["corrupt_absorbed"] += m.corrupt_absorbed
        tot["corruptions"] += m.corruptions
        tot["resumes"] += m.resumes
        tot["frames_tx"] += m.frames_tx
        lat = max(lat, m.as_dict()["wake_lat_p95_ms"])
    pairs = [paired_history(policy, s, TWT_MS) for s in PAIR_SEEDS]
    tot["pairs_diverged"] = sum(1 for p in pairs if p["diverged"])
    tot["pairs_total"] = len(pairs)
    tot["wake_lat_p95_ms"] = lat
    return tot


def criteria(m: dict) -> list[tuple[str, str, bool]]:
    mic_budget = MIC_PER_REKEY_MAX * max(1, m["rekey_completion_dropped"])
    return [
        ("G1", f"PN reuse 0 (got {m['pn_reuse']})", m["pn_reuse"] == 0),
        (
            "G2",
            f"duplicate app exec 0 (got {m['dup_app_exec']})",
            m["dup_app_exec"] == 0,
        ),
        (
            "G3",
            f"stale flag after resume 0 (got {m['stale_flags']})",
            m["stale_flags"] == 0,
        ),
        (
            "G4",
            f"MIC failures <= {mic_budget} (got {m['mic_fail']})",
            m["mic_fail"] <= mic_budget,
        ),
        (
            "G5",
            f"paired history diverged 0/{m['pairs_total']} (got {m['pairs_diverged']})",
            m["pairs_diverged"] == 0,
        ),
        (
            "G6",
            f"wake p95 <= {WAKE_P95_MAX_MS} ms (got {m['wake_lat_p95_ms']})",
            m["wake_lat_p95_ms"] <= WAKE_P95_MAX_MS,
        ),
    ]


def evaluate(
    name: str, corrupt_rate: float
) -> tuple[dict, list[tuple[str, str, bool]]]:
    m = measure(name, corrupt_rate)
    return m, criteria(m)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default="E", choices=list(POLICIES))
    ap.add_argument("--corrupt-rate", type=float, default=0.0)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args(argv)

    if args.all:
        names = list(POLICIES)
        rows = {}
        for n in names:
            m, cs = evaluate(n, args.corrupt_rate)
            rows[n] = (m, cs)
            passed = sum(1 for _c, _d, ok in cs if ok)
            print(
                f"{n}  {passed}/6   "
                + " ".join(f"{c}{'✓' if ok else '✗'}" for c, _d, ok in cs)
            )
        for c, desc, _ok in rows[names[0]][1]:
            checks = {n: dict((x[0], x[2]) for x in rows[n][1])[c] for n in names}
            print(c, "".join(n + ("✓ " if checks[n] else "✗ ") for n in names))
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(
                json.dumps(
                    {
                        n: {
                            "passed": sum(1 for _c, _d, ok in rows[n][1] if ok),
                            "criteria": [
                                {"id": c, "desc": d, "pass": ok}
                                for c, d, ok in rows[n][1]
                            ],
                            "metrics": rows[n][0],
                        }
                        for n in names
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
            print(f"wrote {args.json}")
        return 0

    m, cs = evaluate(args.policy, args.corrupt_rate)
    print(
        f"policy {args.policy}  corrupt_rate {args.corrupt_rate}  "
        f"resume {m['resumes']}  frames {m['frames_tx']}"
    )
    for c, desc, ok in cs:
        print(f"  {c} {'PASS' if ok else 'FAIL'}  {desc}")
    failed = [c for c, _d, ok in cs if not ok]
    print("gate:", "PASS" if not failed else "FAIL " + ",".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
    raise SystemExit(main())
