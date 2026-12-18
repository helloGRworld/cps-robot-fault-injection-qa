# Physical AI QA — three bottlenecks (day 17)

Physical-AI (robot foundation-model) QA stalls in the same three places. This experiment
measures each one in a closed model and then gates on it (`gate.py`, 16/16 GREEN).

```text
python3 experiments/physical_ai/bottlenecks.py --json reports/physical-ai-day17/run.json   # 11 s
python3 experiments/physical_ai/gate.py --json reports/physical-ai-day17/run.json           # 16/16 GREEN
python3 experiments/physical_ai/gen_charts.py                                               # 6 png
python3 -m pytest tests/unit/test_physical_ai_qa.py -q                                      # 33 passed
```

Run environment: Linux x86_64, 4 vCPU, CPython 3.12.16. Every number below is from the
run above (2026-12-19).

## 1. Data bottleneck — Real-to-Sim boundary reconstruction + fault injection

A task parameter `(friction, payload, latency)` in `[0,1]³` succeeds while all three
margins are positive:

    slip      m1 = f − (0.28 − 0.10·p)
    overload  m2 = (0.86 − 0.06·f) − p
    latency   m3 = (0.82 − 0.12·p) − l

The simulator is optimistic on all three axes: it sees `f+0.12`, `p−0.05`, `l−0.10`
(`SIM_GAP`). Field logs: 20,000 draws from N(0.5, 0.12)³ → **610 failures (3.05 %)** —
slip 248 · overload 57 · latency 305. The boundary is a 3-mode × 6×6 grid over the
operating envelope [0.2, 0.8] = **108 anchor cells**; an anchor counts as covered only
when it was hit from **both sides** (|margin| ≤ 0.03, success and failure). Same budget
of 1,200 queries per method:

| method | boundary coverage | band samples | straddle (success side) |
|---|---|---|---|
| M0 nominal random (prior) | 7.4 % (8/108) | 52 | 65.4 % |
| M1 sim-only random (no gap fix) | 3.7 % (4/108) | 45 | 62.2 % |
| M2 failure-log replay + jitter | 25.0 % (27/108) | 620 | 9.7 % |
| **M3 real-to-sim boundary + fault injection** | **79.6 % (86/108)** | **1,080** | 52.8 % |

M1 finds 5 simulator failures out of 1,200 random draws (all 5 real failures too) — none
of them on the boundary the real world actually fails at. M3 first identifies the gap
from logs alone (coordinate descent, 241 evaluations): `(0.12, 0.05, 0.10)` — exactly the
true gap, misclassified log outcomes 551 → **0/1,800** — then bisects 60 failure seeds
(8 steps) to the boundary and injects 12 cloud samples per seed straddling ±0.03.
Coverage curve at 100/200/400/600/800/1000/1200 queries: **5.6 · 17.6 · 35.2 · 53.7 ·
61.1 · 75.9 · 79.6 %** (M2: 0 until 800 queries, then 25.0 %).

## 2. Real-time judgment bottleneck — deterministic guard + watchdog fallback

Decision frames run at 30 Hz with a heavy-tailed latency mixture (95 % base ~14 ms,
3 % tail median 45 ms, 2 % stall 150–650 ms) and 0.4 % nondeterministic glitch commands
(2.0 or −0.6 m/s). Across 24,240 frames: **mean 23.0 ms · p50 13.2 · p95 27.2 ·
p99 407.5 · p99.9 621.9 · max 649.1 ms** (2.1 % over 150 ms).

Closed-loop 1-D robot, 100 Hz, 20 s episodes × 40 seeds, three obstacles appearing
2.5 m ahead at 3.0/8.5/14.0 s; collision < 0.20 m; TTC floor 0.80 s; guard = speed
envelope + TTC cap `(d−0.45)/0.80` + jerk ≤ 6 m/s³; watchdog = snapshot age > 150 ms
→ brake 2.5 m/s² and discard stale commands until a fresh one arrives.

| variant | collisions | unsafe episodes | TTC-violation ticks | worst TTC | max speed | max jerk | fallbacks |
|---|---|---|---|---|---|---|---|
| V0 raw | 0/40 | 26/40 | 107 | 0.697 s | 1.484 | 520.0 | 0 |
| V1 limiter only | **8/40 (20 %)** | 19/40 | 1,310 | 0.279 s | 1.209 | 2.0 | 0 |
| V2 limiter + watchdog | 1/40 (2.5 %) | 1/40 | 83 | 0.422 s | 1.210 | 6.0 | 379 |
| **V3 limiter + TTC guard + watchdog** | **0/40** | **0/40** | **0** | 0.990 s | 1.210 | 6.0 | 379 |

The guard itself ran 80,000 times (every 10 ms tick of the 40 V3 episodes):
**p50 0.76 µs · p99 0.97 µs · max 47.2 µs** — five orders below the p99 decision latency.

Watchdog deadline sweep (limiter + watchdog only, no TTC cap; 200 seeds × 20 s):
fallbacks per minute **251.2 → 78.5 → 44.6 → 34.0 → 29.1 → 27.7 → 21.5 → 11.5** at
50/75/100/125/150/200/300/500 ms, collisions 3 · 4 · 6 · 8 · 6 · 7 · 8 · 2 per 200
episodes. A deadline alone cannot remove collisions — the TTC cap is what takes the
latency tail out of the stopping distance.

## 3. Evaluation bottleneck — invariants + continuous margins, three-valued gate

Four policy candidates run the same 40 seeds under the same certified safety layer.
Binary oracle = no collision + standstill within 6.0 s (ignores continuous metrics).
Combined oracle = hard invariants (collision, speed ≤ 1.25 m/s, accel ≤ 3.0, jerk ≤ 6.0,
TTC ≥ 0.80 s, on-time stop) plus continuous margins (TTC, planner jerk, torque, energy
vs a 20 (m/s²)²·s budget). Regression gate: an episode is within band when every margin
is ≥ 45 % of the baseline median (ttc 0.492 · jerk 0.75 · torque 0.467 · energy 0.551);
Wilson 95 % lower bound ≥ 90 % → PROVEN (same three-valued verdict as #16).

| candidate | binary oracle | invariants | within band | regression gate | combined margin (median / min) | TTC | jerk | torque | energy |
|---|---|---|---|---|---|---|---|---|---|
| baseline | **40/40 PROVEN** | 0 violations (UNDECIDED) | 40/40 | **PROVEN** [91.2, 100] | +0.406 / +0.257 | 1.194 s | 1.5 | 53.3 % | 8.98 |
| fast | 39/40 UNDECIDED | 1 (late stop) REFUTED | 0/40 | **REFUTED** | +0.200 / +0.165 | 1.153 s | 4.0 | 80.0 % | 11.98 |
| risky | **40/40 PROVEN** | 1 (TTC < 0.80) REFUTED | 0/40 | **REFUTED** | **+0.000** / −0.126 | 1.064 s | 5.8 | 100.0 % | 16.25 |
| broken (no TTC cap, no watchdog) | 26/40 REFUTED | 28 REFUTED | 0/40 | REFUTED | −0.234 / −0.755 | 0.613 s | 5.8 | 100.0 % | 9.10 |

The binary oracle passes **145/160** episodes — and 120 of the 160 are regressions the
binary oracle cannot see (75.0 % blind). `risky` is the point: a 100 % binary PASS with
zero TTC margin, 3 % jerk margin, zero torque margin — REFUTED by the combined oracle.
