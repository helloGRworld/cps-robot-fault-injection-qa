"""Wilson CI release gate for wireless firmware regression runs (wireless day 14).

Wireless FW QA day 13 ended on a reproducibility gate that only counts repeats:

    5 repeats → 0/5 GREEN (ship) · 5/5 RED (deterministic regression) · mixed FLAKY

A count is not an estimate.  The same five draws are consistent with a build that fails
one run in ten and with a build that fails most runs: 0/5 turns a 10 % bug into "no
failures seen" 59 % of the time, and 5/5 turns a 70 % intermittent bug into a
"deterministic regression" 17 % of the time.  This module replaces the count rule with
an interval rule:

  · **Wilson score interval** on the per-run failure rate p, from k failures in n runs.
    It stays honest at k = 0: 0/5 is an upper bound of 43.4 %, not 0 %.
  · **Three-value release verdict** against the acceptance threshold (2.0 % per run):
    PROVEN (upper bound ≤ 2 %), REFUTED (lower bound > 2 %) or UNDECIDED.
  · **Failure kind** by a second Wilson check: RED (deterministic regression) only when
    the lower bound on the failure rate is ≥ 95 % — 0 passes in 73 runs is the cheapest
    proof — FLAKY when the upper bound is below 95 %, otherwise still undecided.
  · **PR door** 5 repeats with the same interval: a REFUTED blocks, UNDECIDED passes
    only as PROVISIONAL (0/5 is an upper bound of 43.4 %, not a pass).
  · **Escalation ladder** 20 → 73 → 189 → 765 → 1917 runs (the release proof gate).
    Each rung is where the zero-failure upper bound falls through 16.1 / 5.0 / 2.0 /
    0.5 / 0.2 %.  A 20-run start and not 5: 1 failure in 5 already "refutes" a 0.1 %
    build, and the 20-run lower bound does not.
    One run is the day-13 bench loop: 1.5 s relay + 0.8947 s mean boot + 0.05 s precheck
    + 4.0 s test = 6.4447 s.

    python3 experiments/wireless/day14/wilson_gate.py --json reports/wireless-day14/gate.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
from pathlib import Path

import numpy as np

# ── the bench run, carried over from day 13 ──────────────────────────────────
RUN_S = 6.4447  # 1.5 relay + 0.8947 boot mean + 0.05 precheck + 4.0 test

# ── the gate ────────────────────────────────────────────────────────────────
Z95 = 1.96
Z90 = 1.6449
Z99 = 2.5758
THETA_OK = 2.0  # release acceptance: per-run failure rate ≤ 2.0 %
THETA_DET = 95.0  # "deterministic": failure rate ≥ 95 % (0 passes in 73)
LADDER = (20, 73, 189, 765, 1917)
PR_RUNS = 5  # fast PR door: 5 repeats, block only on REFUTED

PROVEN = "PROVEN"
UNDECIDED = "UNDECIDED"
REFUTED = "REFUTED"
RED = "RED"
FLAKY = "FLAKY"
KIND_PENDING = "PENDING"

LEGACY_GREEN = "GREEN"
LEGACY_FLAKY = "FLAKY"
LEGACY_RED = "RED"

TRIALS = 2000
SEEDS = (14, 28, 42)


# ── the six candidate builds ────────────────────────────────────────────────
SCENARIOS = {
    "S0": dict(label="정상 빌드 p 0.1 %", p=0.001, expected="healthy"),
    "S1": dict(label="잔여 거짓 실패 p 0.5 %", p=0.005, expected="healthy"),
    "S2": dict(label="경계 p 1.0 %", p=0.010, expected="healthy"),
    "S3": dict(label="간헐 버그 p 10 %", p=0.10, expected="flaky"),
    "S4": dict(label="잦은 간헐 p 70 %", p=0.70, expected="flaky"),
    "S5": dict(label="결정적 회귀 p 100 %", p=1.0, expected="red"),
}
SCENARIO_ORDER = list(SCENARIOS)


def truth_of(scn: str) -> dict:
    """What the gate should conclude for this build, from its known p."""
    s = SCENARIOS[scn]
    p_pct = 100.0 * s["p"]
    healthy = p_pct <= THETA_OK
    if healthy:
        return dict(healthy=True, want=PROVEN, kind=None, expected=s["expected"])
    kind = RED if p_pct >= THETA_DET else FLAKY
    return dict(healthy=False, want=REFUTED, kind=kind, expected=s["expected"])


# ── Wilson interval ─────────────────────────────────────────────────────────
def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a binomial rate, in percent (0–100)."""
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (100.0 * max(0.0, centre - half), 100.0 * min(1.0, centre + half))


def wilson_vec(k, n, z: float = Z95):
    """Vectorised Wilson interval; k and n are arrays of the same length."""
    k = np.asarray(k, dtype=float)
    n = np.asarray(n, dtype=float)
    p = np.where(n > 0, k / np.maximum(n, 1.0), 0.0)
    denom = 1.0 + z * z / np.maximum(n, 1.0)
    centre = (p + z * z / (2.0 * np.maximum(n, 1.0))) / denom
    half = (
        z
        * np.sqrt(
            p * (1.0 - p) / np.maximum(n, 1.0) + z * z / (4.0 * np.maximum(n, 1.0) ** 2)
        )
    ) / denom
    lo = 100.0 * np.maximum(0.0, centre - half)
    hi = 100.0 * np.minimum(1.0, centre + half)
    both_zero = n <= 0
    return np.where(both_zero, 0.0, lo), np.where(both_zero, 100.0, hi)


def min_n_zero(theta_pct: float, z: float = Z95) -> int:
    """Smallest n whose 0-failure Wilson upper bound is ≤ theta_pct.

    upper(0, n) = z² / (n + z²) ≤ θ  ⇔  n ≥ z² (1 − θ) / θ.
    """
    theta = theta_pct / 100.0
    n = math.ceil(z * z * (1.0 - theta) / theta - 1e-12)
    # guard against the ceil/rounding edge: step until the interval really meets the bound
    while wilson(0, n, z)[1] > theta_pct + 1e-9:
        n += 1
    return n


def min_n_deterministic(theta_det_pct: float = THETA_DET, z: float = Z95) -> int:
    """Smallest n of all-fail runs whose Wilson lower bound is ≥ theta_det_pct.

    lower(n, n) = n / (n + z²) ≥ θ  ⇔  n ≥ z² θ / (1 − θ).
    """
    theta = theta_det_pct / 100.0
    n = math.ceil(z * z * theta / (1.0 - theta) - 1e-12)
    while wilson(n, n, z)[0] < theta_det_pct - 1e-9:
        n += 1
    return n


def station_label(n: int) -> str:
    """Zero-failure upper bound at a ladder rung, e.g. 73 → '5.0 %'."""
    return f"{wilson(0, n)[1]:.1f} %"


# ── the two rules ───────────────────────────────────────────────────────────
def release_verdict(k: int, n: int, theta: float = THETA_OK, z: float = Z95) -> str:
    """PROVEN: whole interval ≤ θ · REFUTED: whole interval > θ · else UNDECIDED."""
    if n <= 0:
        return UNDECIDED
    lo, hi = wilson(k, n, z)
    if hi <= theta:
        return PROVEN
    if lo > theta:
        return REFUTED
    return UNDECIDED


def failure_kind(k: int, n: int, theta_det: float = THETA_DET, z: float = Z95) -> str:
    """RED: failure-rate lower bound ≥ 95 % · FLAKY: upper bound < 95 % · else PENDING."""
    if n <= 0:
        return KIND_PENDING
    lo, hi = wilson(k, n, z)
    if lo >= theta_det:
        return RED
    if hi < theta_det:
        return FLAKY
    return KIND_PENDING


def legacy_verdict(k: int, n: int) -> str:
    """Day-13 reproducibility gate: count only — 0/n GREEN, n/n RED, mixed FLAKY."""
    if n <= 0:
        return LEGACY_RED
    if k == 0:
        return LEGACY_GREEN
    if k == n:
        return LEGACY_RED
    return LEGACY_FLAKY


def release_path(
    k_by_n: dict, ladder=LADDER, theta: float = THETA_OK, theta_det: float = THETA_DET
) -> dict:
    """Walk the ladder and stop at the first rung that decides the build."""
    k = 0
    v = UNDECIDED
    kind = KIND_PENDING
    for n in ladder:
        k = k_by_n[n]
        lo, hi = wilson(k, n)
        if hi <= theta:
            return dict(
                station=n, k=k, verdict=PROVEN, kind="PASS", decided=True, lo=lo, hi=hi
            )
        if lo > theta:
            v = REFUTED
            kind = failure_kind(k, n, theta_det)
            if kind != KIND_PENDING:
                return dict(
                    station=n,
                    k=k,
                    verdict=REFUTED,
                    kind=kind,
                    decided=True,
                    lo=lo,
                    hi=hi,
                )
        else:
            v = UNDECIDED
            kind = KIND_PENDING
    lo, hi = wilson(k, ladder[-1])
    return dict(
        station=ladder[-1], k=k, verdict=v, kind=kind, decided=False, lo=lo, hi=hi
    )


# ── Monte Carlo over one build ──────────────────────────────────────────────
def simulate(
    p: float, seed: int = SEEDS[0], trials: int = TRIALS, ladder=LADDER
) -> dict:
    """Draw ``trials`` build runs (binomial per nested block) and score both gates."""
    rng = np.random.default_rng(seed)
    # the first PR_RUNS draws are the fast PR door; the ladder blocks extend that stream
    n5 = PR_RUNS
    k5 = rng.binomial(n5, p, size=trials)
    k_cum = k5.copy()
    k_at = {}
    prev = n5
    for n in ladder:
        if n > prev:
            k_cum = k_cum + rng.binomial(n - prev, p, size=trials)
        k_at[n] = k_cum.copy()
        prev = n

    # legacy 5-repeat gate (day 13)
    legacy = np.where(
        k5 == 0, LEGACY_GREEN, np.where(k5 == n5, LEGACY_RED, LEGACY_FLAKY)
    )
    # PR door (n = 5, block only on REFUTED)
    lo5, hi5 = wilson_vec(k5, np.full(trials, n5))
    pr_blocked = lo5 > THETA_OK
    # Wilson release gate walking the ladder
    station = np.full(trials, ladder[-1], dtype=int)
    verdict = np.array([UNDECIDED] * trials, dtype=object)
    kind = np.array([KIND_PENDING] * trials, dtype=object)
    done = np.zeros(trials, dtype=bool)
    for n in ladder:
        kn = k_at[n]
        lo, hi = wilson_vec(kn, np.full(trials, n))
        proven = hi <= THETA_OK
        refuted = lo > THETA_OK
        kk = np.where(
            lo >= THETA_DET, RED, np.where(hi < THETA_DET, FLAKY, KIND_PENDING)
        )
        hit = (~done) & proven
        station[hit] = n
        verdict[hit] = PROVEN
        kind[hit] = "PASS"
        done[hit] = True
        hit = (~done) & refuted & (kk != KIND_PENDING)
        station[hit] = n
        verdict[hit] = REFUTED
        kind[hit] = kk[hit]
        done[hit] = True
        # a refuted rung whose kind is still pending, or an undecided rung: keep walking
        rest = (~done) & refuted
        verdict[rest] = REFUTED
        kind[rest] = KIND_PENDING
        rest = (~done) & (~refuted) & (~proven)
        verdict[rest] = UNDECIDED
    return dict(
        legacy_green=int((legacy == LEGACY_GREEN).sum()),
        legacy_flaky=int((legacy == LEGACY_FLAKY).sum()),
        legacy_red=int((legacy == LEGACY_RED).sum()),
        pr_blocked=int(pr_blocked.sum()),
        pr_provisional=int((~pr_blocked).sum()),
        proven=int((done & (verdict == PROVEN)).sum()),
        refuted_flaky=int((done & (verdict == REFUTED) & (kind == FLAKY)).sum()),
        refuted_red=int((done & (verdict == REFUTED) & (kind == RED)).sum()),
        unproven=int((~done & (verdict == UNDECIDED)).sum()),
        refuted_pending=int((~done & (verdict == REFUTED)).sum()),
        station_counts={int(n): int((station == n).sum()) for n in ladder},
        runs_sum=int(station.sum()),
    )


def _pct(x: float, trials: int) -> float:
    return 100.0 * x / trials if trials else 0.0


def score_scenario(scn: str, seeds=SEEDS, trials: int = TRIALS) -> dict:
    """Average the simulated outcomes over the seeds and attach the gate checks."""
    p = SCENARIOS[scn]["p"]
    runs = [simulate(p, seed=s, trials=trials) for s in seeds]
    n = len(runs)
    t = trials * n

    def mean(key: str) -> float:
        return sum(r[key] for r in runs) / n

    stations = {
        str(k): _pct(sum(r["station_counts"][k] for r in runs), t) for k in LADDER
    }
    out = dict(
        scn=scn,
        label=SCENARIOS[scn]["label"],
        p=p,
        p_pct=100.0 * p,
        expected=SCENARIOS[scn]["expected"],
        truth=truth_of(scn),
        trials=t,
        legacy=dict(
            green=_pct(mean("legacy_green"), trials),
            flaky=_pct(mean("legacy_flaky"), trials),
            red=_pct(mean("legacy_red"), trials),
        ),
        pr=dict(
            blocked=_pct(mean("pr_blocked"), trials),
            provisional=_pct(mean("pr_provisional"), trials),
        ),
        wilson=dict(
            proven=_pct(mean("proven"), trials),
            refuted_flaky=_pct(mean("refuted_flaky"), trials),
            refuted_red=_pct(mean("refuted_red"), trials),
            refuted_pending=_pct(mean("refuted_pending"), trials),
            unproven=_pct(mean("unproven"), trials),
            mean_runs=mean("runs_sum") / trials,
            mean_min=mean("runs_sum") / trials * RUN_S / 60.0,
            stations=stations,
        ),
    )
    out["gate_legacy"] = evaluate(out, policy="legacy")
    out["gate_wilson"] = evaluate(out, policy="wilson")
    return out


# ── the six release-gate criteria ───────────────────────────────────────────
GATE_LABELS = {
    "decision": "올바른 판정",
    "false_block": "오탐(건강 빌드 차단)",
    "false_pass": "미탐(불량 빌드 통과)",
    "kind": "RED/FLAKY 분류",
    "no_false_red": "사실 아닌 RED 선언",
    "budget": "평균 실행 시간",
}
GATE_LIMITS = {
    "decision": 95.0,  # %
    "false_block": 1.0,  # %
    "false_pass": 1.0,  # %
    "kind": 95.0,  # %
    "no_false_red": 1.0,  # %
    "budget": 120.0,  # minutes
}


def _policy_outcome(m: dict, policy: str) -> dict:
    """Final bucket probabilities (%), failure kind and cost for one policy."""
    if policy == "legacy":
        blocked = 100.0 - m["legacy"]["green"]
        flaky_share = (m["legacy"]["flaky"] / blocked * 100.0) if blocked > 0 else 0.0
        red_share = (m["legacy"]["red"] / blocked * 100.0) if blocked > 0 else 0.0
        return dict(
            pass_pct=m["legacy"]["green"],
            block_pct=blocked,
            flaky_share=flaky_share,
            red_share=red_share,
            red_pct=m["legacy"]["red"],
            mean_min=PR_RUNS * RUN_S / 60.0,
            mean_runs=float(PR_RUNS),
        )
    w = m["wilson"]
    blocked = w["refuted_flaky"] + w["refuted_red"] + w["refuted_pending"]
    red_pct = w["refuted_red"] + (w["refuted_pending"] * 0.0)
    flaky_share = (w["refuted_flaky"] / blocked * 100.0) if blocked > 0 else 0.0
    red_share = (w["refuted_red"] / blocked * 100.0) if blocked > 0 else 0.0
    return dict(
        pass_pct=w["proven"],
        block_pct=blocked,
        flaky_share=flaky_share,
        red_share=red_share,
        red_pct=red_pct,
        mean_min=w["mean_min"],
        mean_runs=w["mean_runs"],
    )


def evaluate(m: dict, policy: str = "wilson") -> dict:
    """Six criteria for one build scenario against its known truth."""
    truth = m["truth"]
    o = _policy_outcome(m, policy)
    checks = []

    def add(key: str, ok: bool, value, unit: str, note: str) -> None:
        checks.append(
            dict(
                key=key,
                label=GATE_LABELS[key],
                ok=bool(ok),
                value=value,
                limit=GATE_LIMITS[key],
                unit=unit,
                note=note,
            )
        )

    if truth["healthy"]:
        # the right verdict is PROVEN (pass); the dangerous error is blocking it
        dec = o["pass_pct"]
        add(
            "decision",
            dec >= GATE_LIMITS["decision"],
            round(dec, 1),
            "%",
            f"통과(증명) {dec:.1f} % ≥ 95 %",
        )
        wrong = o["block_pct"]
        add(
            "false_block",
            wrong <= GATE_LIMITS["false_block"],
            round(wrong, 1),
            "%",
            f"오탐 {wrong:.1f} % ≤ 1 %",
        )
        add("false_pass", True, None, "", "해당 없음(건강 빌드)")
        add("kind", True, None, "", "해당 없음(건강 빌드)")
    else:
        dec = o["block_pct"]
        add(
            "decision",
            dec >= GATE_LIMITS["decision"],
            round(dec, 1),
            "%",
            f"차단 {dec:.1f} % ≥ 95 %",
        )
        add("false_block", True, None, "", "해당 없음(불량 빌드)")
        wrong = o["pass_pct"]
        add(
            "false_pass",
            wrong <= GATE_LIMITS["false_pass"],
            round(wrong, 1),
            "%",
            f"미탐 {wrong:.1f} % ≤ 1 %",
        )
        want_kind = truth["kind"]
        share = o["flaky_share"] if want_kind == FLAKY else o["red_share"]
        add(
            "kind",
            share >= GATE_LIMITS["kind"],
            round(share, 1),
            "%",
            f"{want_kind} 분류 {share:.1f} % ≥ 95 %",
        )

    if truth["kind"] == RED:
        ok = o["red_share"] >= 95.0
        add(
            "no_false_red",
            ok,
            round(o["red_share"], 1),
            "%",
            f"RED 선언 {o['red_share']:.1f} % (사실) ≥ 95 %",
        )
    else:
        ok = o["red_pct"] <= GATE_LIMITS["no_false_red"]
        add(
            "no_false_red",
            ok,
            round(o["red_pct"], 1),
            "%",
            f"RED 선언 {o['red_pct']:.1f} % ≤ 1 %",
        )

    add(
        "budget",
        o["mean_min"] <= GATE_LIMITS["budget"],
        round(o["mean_min"], 1),
        "min",
        f"평균 {o['mean_runs']:.0f}런 · {o['mean_min']:.1f}분 ≤ 120분",
    )

    red = [c["key"] for c in checks if not c["ok"]]
    return dict(
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=red,
    )


# ── sweeps ──────────────────────────────────────────────────────────────────
def p_sweep(seeds=SEEDS, trials: int = TRIALS) -> list:
    """True failure rate across the whole range: what each policy says about it.

    Same seeds and trials as the scenario run, so p = 0.1/0.5/1/10/70/100 % rows equal
    the S0/S1/S2/S3/S4/S5 numbers.
    """
    ps = [
        0.05,
        0.1,
        0.2,
        0.5,
        1.0,
        2.0,
        3.0,
        5.0,
        10.0,
        20.0,
        35.0,
        50.0,
        70.0,
        85.0,
        95.0,
        100.0,
    ]
    out = []
    for pp in ps:
        rs = [simulate(pp / 100.0, seed=s, trials=trials) for s in seeds]
        t = trials * len(seeds)

        def m(key: str) -> float:
            return sum(r[key] for r in rs)

        out.append(
            dict(
                p_pct=pp,
                legacy_green=_pct(m("legacy_green"), t),
                legacy_flaky=_pct(m("legacy_flaky"), t),
                legacy_red=_pct(m("legacy_red"), t),
                proven=_pct(m("proven"), t),
                flaky=_pct(m("refuted_flaky"), t),
                red=_pct(m("refuted_red"), t),
                unproven=_pct(m("unproven"), t),
                pending=_pct(m("refuted_pending"), t),
                mean_runs=m("runs_sum") / t,
                mean_min=m("runs_sum") / t * RUN_S / 60.0,
            )
        )
    return out


def _binom_pmf(n: int, p: float) -> np.ndarray:
    """Binomial pmf via lgamma — stable up to n = 1917."""
    k = np.arange(n + 1, dtype=float)
    if p <= 0.0:
        out = np.zeros(n + 1)
        out[0] = 1.0
        return out
    if p >= 1.0:
        out = np.zeros(n + 1)
        out[n] = 1.0
        return out
    lg = np.vectorize(math.lgamma)
    logpmf = (
        math.lgamma(n + 1)
        - lg(k + 1.0)
        - lg(n - k + 1.0)
        + k * math.log(p)
        + (n - k) * math.log1p(-p)
    )
    pmf = np.exp(logpmf)
    return pmf / pmf.sum()


def n_sweep(ns=LADDER, ps=(0.2, 0.5, 1.0, 2.0, 5.0, 10.0)) -> list:
    """Exact binomial probabilities at a fixed n: how the interval moves with n."""
    out = []
    for pp in ps:
        p = pp / 100.0
        rows = []
        for n in ns:
            pmf = _binom_pmf(n, p)
            proven = refuted = undecided = red = 0.0
            for k in range(n + 1):
                w = pmf[k]
                if w < 1e-14:
                    continue
                lo, hi = wilson(k, n)
                if hi <= THETA_OK:
                    proven += w
                elif lo > THETA_OK:
                    refuted += w
                    if lo >= THETA_DET:
                        red += w
                else:
                    undecided += w
            rows.append(
                dict(
                    n=int(n),
                    proven=100.0 * proven,
                    flaky=100.0 * (refuted - red),
                    red=100.0 * red,
                    undecided=100.0 * undecided,
                )
            )
        out.append(dict(p_pct=pp, rows=rows))
    return out


def threshold_sweep(thetas=(0.2, 0.5, 1.0, 2.0, 5.0, 10.0)) -> list:
    """What a threshold costs: runs and minutes to prove it at zero failures."""
    out = []
    for th in thetas:
        n95 = min_n_zero(th, Z95)
        n90 = min_n_zero(th, Z90)
        n99 = min_n_zero(th, Z99)
        out.append(
            dict(
                theta_pct=th,
                n90=n90,
                n95=n95,
                n99=n99,
                min90=n90 * RUN_S / 60.0,
                min95=n95 * RUN_S / 60.0,
                min99=n99 * RUN_S / 60.0,
            )
        )
    return out


def kind_sweep() -> dict:
    """Where a 'deterministic' claim comes from: legacy p^n against the Wilson bound."""
    ps = (30.0, 50.0, 70.0, 85.0, 90.0, 95.0, 98.0, 100.0)
    dets = (50.0, 80.0, 90.0, 95.0, 99.0)
    rows = []
    for pp in ps:
        p = pp / 100.0
        legacy5 = 100.0 * p**5
        # Wilson RED at each rung: P(all n fail)
        by_n = {
            int(n): 100.0 * (p**n) if wilson(n, n)[0] >= THETA_DET else 0.0
            for n in LADDER
        }
        rows.append(dict(p_pct=pp, legacy_red5=legacy5, red_by_n=by_n))
    det_table = [dict(theta_det_pct=d, n=min_n_deterministic(d)) for d in dets]
    return dict(rows=rows, deterministic=det_table)


# ── the whole report ────────────────────────────────────────────────────────
def run(seeds=SEEDS, trials: int = TRIALS) -> dict:
    per = {s: score_scenario(s, seeds=seeds, trials=trials) for s in SCENARIO_ORDER}
    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
        trials=trials,
        seeds=list(seeds),
        run_s=RUN_S,
        z95=Z95,
        theta_ok=THETA_OK,
        theta_det=THETA_DET,
        ladder=list(LADDER),
        ladder_bounds={str(n): round(wilson(0, n)[1], 1) for n in LADDER},
        min_n_zero={str(t): min_n_zero(t) for t in (0.2, 0.5, 1.0, 2.0, 5.0)},
        min_n_det_95=min_n_deterministic(95.0),
        min_n_det_90=min_n_deterministic(90.0),
        scenarios=per,
        sweeps=dict(
            p=p_sweep(), n=n_sweep(), threshold=threshold_sweep(), kind=kind_sweep()
        ),
        env=env,
    )


def _summary(rep: dict) -> None:
    print(
        "scenario  p %     legacy G/F/R            wilson P/F/R/U        mean runs  min  gate(W)"
    )
    for s in SCENARIO_ORDER:
        m = rep["scenarios"][s]
        lg, wi = m["legacy"], m["wilson"]
        g = m["gate_wilson"]
        print(
            f"{s} {m['p_pct']:>7.2f}   "
            f"{lg['green']:5.1f}/{lg['flaky']:5.1f}/{lg['red']:5.1f}   "
            f"{wi['proven']:5.1f}/{wi['refuted_flaky']:5.1f}/{wi['refuted_red']:5.1f}/"
            f"{wi['unproven']:5.1f}   {wi['mean_runs']:8.1f}  {wi['mean_min']:5.1f}  "
            f"{g['passed']}/{g['total']}  (legacy {m['gate_legacy']['passed']}/{m['gate_legacy']['total']})"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--trials", type=int, default=TRIALS)
    args = ap.parse_args()
    rep = run(seeds=SEEDS[: args.seeds], trials=args.trials)
    _summary(rep)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
