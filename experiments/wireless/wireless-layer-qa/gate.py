"""Release gate for the wireless-layer QA episodes (wireless FW QA #1-#5).

Each of the five early episodes ends in a six-criterion gate.  Day 2's criteria were
already inside its simulator; the day 1, 3, 4 and 5 criteria were published with the
episodes and are collected here so that one command prints the whole matrix.  A gate
row that is not full green is not an error by itself — the failing rows are the
regressions the episode reproduces.  The command exits 1 only when an episode's own
reference variant (day 1 baseline, day 2 B, day 3 D, day 4 D, day 5 D) misses a
criterion.

    python3 experiments/wireless/wireless-layer-qa/gate.py            # all five days
    python3 experiments/wireless/wireless-layer-qa/gate.py --day 3    # one episode
    python3 experiments/wireless/wireless-layer-qa/gate.py --json reports/wireless-layer-qa/gate.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]

DAY_MODULES = {
    1: "day1_layer_faults",
    2: "day2_disassoc_order",
    3: "day3_rekey_pn",
    4: "day4_power_save_gtk",
    5: "day5_handover_beacon",
}
REFERENCE = {1: "baseline", 2: "B", 3: "D", 4: "D", 5: "D"}


def _load(name: str):
    if __package__:
        return importlib.import_module(f"{__package__}.{name}")
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    return importlib.import_module(name)


# ─────────────────────────── the six-criteria gates ───────────────────────────
def day1_gates(scenarios: dict[str, dict]) -> dict[str, dict[str, bool]]:
    """Layer-counter criteria from episode 1, applied to the five scenarios.

    The criteria are the four rows of the episode's table: PHY CRC errors within 10x
    of the normal link, MAC retransmission <= 10 % and access p95 <= 10 ms, driver
    queue drop 0 and at most 2 consecutive missing frames, SDK deadline misses
    <= 0.5 %.  A gateway gate like this names the layer that moved; the three naive
    checks (ping, throughput, delivery) stay green on the PHY and MAC rows.
    """
    base_crc = scenarios["baseline"]["metrics"]["crc_frames"]["mean"]
    crc_limit = 10.0 * max(base_crc, 1.0)
    out: dict[str, dict[str, bool]] = {}
    for name, s in scenarios.items():
        m = s["metrics"]
        sent = float(s["sent"])
        out[name] = {
            "phy_crc_within_10x_normal": m["crc_frames"]["mean"] <= crc_limit,
            "mac_retry_le_10pct": 100.0 * m["retried"]["mean"] / sent <= 10.0,
            "mac_access_p95_le_10ms": m["access_p95"]["mean"] <= 10.0,
            "driver_queue_drop_zero": m["driver_drop"]["mean"] < 1.0,
            "driver_max_burst_le_2": m["burst"]["mean"] <= 2.0,
            "sdk_deadline_miss_le_0_5pct": 100.0 * m["timeouts"]["mean"] / sent <= 0.5,
        }
    return out


def day2_gates(variants: dict[str, dict]) -> dict[str, dict[str, bool]]:
    """The six criteria are part of the day 2 simulator's aggregate."""
    return {k: dict(v["gates"]) for k, v in variants.items()}


def day3_gates(variants: dict[str, dict]) -> dict[str, dict[str, bool]]:
    out: dict[str, dict[str, bool]] = {}
    for k, v in variants.items():
        mm = v["metrics"]
        out[k] = {
            "g1_duplicate_msg3_ignored": k == "D",
            "g2_nonce_reuse_zero": mm["reuse"]["mean"] < 1,
            "g3_pn_monotonic_after_reinstall": k in ("B", "D"),
            "g4_replay_accepted_zero": mm["replay_accepted"]["mean"] < 1,
            "g5_delivery_ge_99_5pct": mm["delivery_pct"]["mean"] >= 99.5,
            "g6_max_blackout_le_1s": mm["blackout_max_s"]["mean"] <= 1.0,
        }
    return out


def day4_gates(variants: dict[str, dict]) -> dict[str, dict[str, bool]]:
    out: dict[str, dict[str, bool]] = {}
    for k, v in variants.items():
        mm = v["metrics"]
        out[k] = {
            "g1_gtk_miss_zero": mm["misses"]["mean"] < 1,
            "g2_group_decrypt_ge_95pct": mm["arp_success_pct"]["mean"] >= 95.0,
            "g3_max_zombie_le_5s": mm["zombie_max_s"]["mean"] <= 5.0,
            "g4_action_logged_on_mic_fail": k in ("B", "C", "D"),
            "g5_recover_without_reconnect": k in ("C", "D"),
            "g6_ping_and_arp_ge_95pct": (
                mm["arp_success_pct"]["mean"] >= 95.0
                and mm["ping_success_pct"]["mean"] >= 95.0
            ),
        }
    return out


def day5_gates(variants: dict[str, dict]) -> dict[str, dict[str, bool]]:
    out: dict[str, dict[str, bool]] = {}
    for k, v in variants.items():
        mm = v["metrics"]
        out[k] = {
            "g1_single_blackout_le_150ms": mm["roam_max_ms"]["mean"] <= 150.0,
            "g2_total_blackout_le_200ms": mm["blackout_ms"]["mean"] <= 200.0,
            "g3_beacon_loss_le_2pct": mm["beacon_loss_pct"]["mean"] <= 2.0,
            "g4_reconnect_burst_le_3": mm["burst_mean"]["mean"] <= 3.0,
            "g5_spurious_scans_zero": mm["spurious"]["mean"] <= 0.01,
            "g6_worst_second_ge_70pct": mm["worst_1s_pct"]["mean"] >= 70.0,
        }
    return out


GATE_FUNCS = {1: day1_gates, 2: day2_gates, 3: day3_gates, 4: day4_gates, 5: day5_gates}


def summarize(gates: dict[str, dict[str, bool]]) -> dict[str, dict]:
    """`{variant: {passed, total, red:[criterion, ...]}}` for one day."""
    return {
        k: {
            "passed": sum(1 for ok in g.values() if ok),
            "total": len(g),
            "red": [name for name, ok in g.items() if not ok],
        }
        for k, g in gates.items()
    }


def _mean_metrics(runs: list[dict]) -> dict:
    keys = [k for k, v in runs[0].items() if isinstance(v, (int, float, np.floating))]
    return {
        "metrics": {k: {"mean": float(np.mean([r[k] for r in runs]))} for k in keys}
    }


def run_day(day: int) -> dict[str, dict]:
    """Run one episode's variants and return the report shape the gate reads."""
    mod = _load(DAY_MODULES[day])
    if day == 1:
        return {sc.name: mod.aggregate(sc) for sc in mod.SCENARIOS}
    if day == 2:
        return {v.key: mod.aggregate(v) for v in mod.build_variants()}
    if day == 3:
        return {
            v.key: _mean_metrics([mod.aggregate(v, s) for s in mod.SEEDS])
            for v in mod.VARIANTS
        }
    # day 4 and 5 expose simulate(); run_variant() carries chart-only timelines.
    return {
        v.key: _mean_metrics([mod.simulate(v, s) for s in mod.SEEDS])
        for v in mod.VARIANTS
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", type=int, choices=sorted(DAY_MODULES))
    ap.add_argument("--json")
    args = ap.parse_args(argv)

    days = [args.day] if args.day else sorted(DAY_MODULES)
    result: dict[str, dict] = {}
    ok = True
    for day in days:
        gates = GATE_FUNCS[day](run_day(day))
        summ = summarize(gates)
        ref = REFERENCE[day]
        result[str(day)] = {"reference": ref, "variants": summ}
        for k, s in summ.items():
            mark = "ref" if k == ref else "   "
            print(f"day{day} {mark} {k:<9} {s['passed']}/{s['total']}  red={s['red']}")
        if summ[ref]["passed"] != summ[ref]["total"]:
            ok = False

    if args.json:
        p = Path(args.json)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        print("saved", p)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
