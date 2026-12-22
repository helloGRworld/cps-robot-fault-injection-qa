# Alpha-spending redesign (OBF · Pocock · Kim–DeMets · Hwang–Shih–DeCani) and adaptive spending (wireless day 21)

Season 2, episode 6. Day 20 left its best rule EB_2S at 5/8 with three red cells: **miss 급성 30.3 %**,
**miss 점진 98.2 %** and **savings 1.7 %**. Days 16–20 kept the spending curve fixed at OBF and only
moved the height of the boundary (multiplicity, overdispersion shrinkage, two-stage confirmation).
This episode redesigns the last axis — **where in the schedule the α budget is spent** — and tests
whether an adaptive spending rule can hit the three cells together. Everything is fixed-seed synthetic
Monte Carlo (9 release-regression scenarios × 30,000 reps, seeds 20261223+) plus exact binomial DP
(no bench measurements).

## 1. The spending curve family (per-metric level L = α/M = 0.0020833)

`F(t)` is the fraction of L spent by information time `t = n/765`; the cumulative spend target is `L·F(t)`.
Boundaries `hi_i` are built with the exact binomial DP (day 17) — and, for the overdispersion-guarded
rules, over day 19's Beta-Binomial quadrature DP with the same target.

| curve | F(t) | F(120) | F(189) | F(380) | hi at 10·20·40·80·120·189·380·765 |
|---|---|---|---|---|---|
| OBF (Lan–DeMets O'Brien–Fleming-like) | [1 − Φ(z_{1−L}/√t)]/L | 0.0000 | 0.0000 | 0.0115 | 10 12 16 20 21 20 22 **28** |
| Kim–DeMets ρ=4 | t⁴ | 0.0006 | 0.0037 | 0.0609 | 8 9 10 12 13 16 20 28 |
| Kim–DeMets ρ=3 | t³ | 0.0039 | 0.0151 | 0.1226 | 7 8 9 11 12 15 20 28 |
| Kim–DeMets ρ=2.5 | t^2.5 | 0.0097 | 0.0303 | 0.1739 | 6 7 8 10 12 14 19 **29** |
| Kim–DeMets ρ=1.5 | t^1.5 | 0.0621 | 0.1228 | 0.3501 | 5 6 7 9 11 13 19 29 |
| Kim–DeMets ρ=0.5 | t^0.5 | 0.3961 | 0.4971 | 0.7048 | 4 5 6 8 10 12 19 29 |
| Pocock (Lan–DeMets) | log(1+(e−1)t) | 0.2387 | 0.3538 | 0.6171 | 4 5 7 8 10 13 18 29 |
| HSD γ=−4 | (1−e^{−γt})/(1−e^{−γ}) | 0.0163 | 0.0315 | 0.1174 | 5 6 8 10 12 14 20 29 |
| HSD γ=+2 | | 0.3114 | 0.4509 | 0.7283 | 4 5 6 8 10 12 18 30 |

**Front-loading index** = F(0.2471) (share of the budget spent by the 5th look, n = 189).
Every curve reaches exactly L at t = 1, so all of them spend the same total α; they differ in *when*.

## 2. Exact single-metric DP — the three-cell trade-off in exact arithmetic

| curve | F(189) | FWER₁₂ (exact) | B1 acute det % | B1 E[runs] | B4 ramp det % | B4 E[runs] |
|---|---|---|---|---|---|---|
| OBF | 0.0000 | 2.407 | 96.76 | 660.6 | 81.55 | 764.9 |
| KD 2.5 | 0.0303 | 1.487 | 95.30 | 539.1 | 76.11 | 764.2 |
| KD 1.5 | 0.1228 | 1.622 | 95.32 | 522.3 | 76.11 | 764.2 |
| KD 1 | 0.2471 | 1.765 | 95.33 | 516.3 | 76.11 | 764.2 |
| Pocock | 0.3538 | 2.400 | 95.46 | 478.8 | 76.11 | 764.2 |
| KD 0.5 | 0.4971 | 2.337 | 95.37 | 493.2 | 76.11 | 764.2 |
| HSD +2 | 0.4509 | 2.239 | 93.68 | 461.8 | 69.96 | 763.2 |

- The curve does not change **whether** a 5 % regression is rejected (95.3–96.8 %) — it changes **when**:
  E[runs] on B1 falls from 660.6 (OBF) to 478.8 (Pocock), −27.5 %, which is the savings lever.
- Every early-spending curve leaves less budget for t = 1 and raises the final boundary 28 → 29 (HSD +2: 30),
  which costs ramp detection: 81.55 % → 76.11 % (−5.4 pp; HSD +2: 69.96 %).
- Boundary sensitivity (exact DP, OBF schedule): ramp detection at 8 % needs hi₇₆₅ = 27 (86.20 %),
  **26 (90.01 %)**, 25 (93.02 %) — i.e. 2 counts below the α/M boundary at 765 (28). A single-look
  boundary of 26 corresponds to a per-metric tail of 0.7257 % (3.48× L). Lowering the 380-run boundary
  from 22 to 19 (KD1.5's) cuts B1 E[runs] 660.6 → 559.6 (−15 %) with detection unchanged (96.76 → 96.80 %).

## 3. 12-metric Monte Carlo across the 9 scenarios (30,000 reps)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| HSD γ=−4 | 1.3 ✓ | 0.0 ✓ | 4.7 ✓ | 28.1 ✗ | 77.8 ✗ | 23.8 ✗ | 46.9 ✗ | 24.7 ✓ | 4/8 |
| Kim–DeMets 2.5 | 1.4 ✓ | 0.0 ✓ | 4.6 ✓ | 28.8 ✗ | 78.2 ✗ | 23.8 ✗ | 44.7 ✗ | 25.9 ✓ | 4/8 |
| Kim–DeMets 1.5 | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| Kim–DeMets 0.5 | 2.3 ✓ | 0.0 ✓ | 4.6 ✓ | 30.6 ✗ | 85.5 ✗ | 23.8 ✗ | 57.1 ✗ | 31.8 ✓ | 4/8 |
| Pocock | 2.3 ✓ | 0.0 ✓ | 4.5 ✓ | 31.0 ✗ | 85.1 ✗ | 23.8 ✗ | 55.3 ✗ | 31.5 ✓ | 4/8 |
| EB_OBF (day 20 EB) | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| **EB_ADAPT** (candidate) | 1.2 ✓ | 0.0 ✓ | 13.4 ✗ | 4.6 ✗ | 2.5 ✓ | 35.9 ✗ | 0.1 ✓ | 4.0 ✗ | 4/8 |
| *EB_ADAPT_F (extra)* | 1.2 ✓ | 0.0 ✓ | 13.4 ✗ | 4.6 ✗ | 2.4 ✓ | 50.9 ✗ | 0.1 ✓ | 12.0 ✗ | 4/8 |
| *EB_2S (day 20 best, extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **Curves alone** buy savings (13.6 → 24.7–31.8 %) and keep acute green (4.5–4.7 %), but every fixed
  curve blows up under non-stationarity: α drift 28–31 %, α burst 78–86 %, misattribution 45–57 %.
  Spending earlier makes it worse (α burst monotone in F(189): 65 → 86 %).
- **EB shrinkage** (day 20) is the only thing that controls drift/burst/misattribution — but it widens
  the boundary on B1/B4/B5 (a single regressing metric reads as cross-metric dispersion), costing
  acute (16.9 %), ramp (39.4 %) and savings (2.0 %).
- **Adaptive spending** (`EB_ADAPT`): from look 6 (n = 380), streams whose EB posterior overdispersion
  probability P1 < 0.5 switch promising metrics (conditional power ≥ 0.5) to the KD1.5 fixed boundary.
  Switches happen on 69 % of B1 streams at look 6 (and only 1 % of G3), which moves acute 16.9 → 13.4,
  ramp 39.4 → 35.9 and savings 2.0 → 4.0 — but α drift 2.9 → 4.6 (G2 streams that still look stable at
  look 6 pick the early boundary: 10 % switch at look 6) and α burst 2.1 → 2.5.
- **Futility stop** (`EB_ADAPT_F`, extra): from look 6, if every metric is below θ (z < 0) and CP < 0.05,
  accept early (PROVEN). Savings 4.0 → 12.0 (G0 mean runs 384), but ramp 35.9 → 50.9: late ramps look
  quiet at n = 380 and get accepted.
- **Gate: 31/64 cells · 0/8 GREEN** (i.i.d. 22/24 · non-stationary 9/40); every primary rule tops out at 4/8.
  No curve or adaptive rule closes the three red cells at once — the front-loading lever and the
  overdispersion guard pull in opposite directions, and the OBF α/M final boundary (28) is 2 counts
  short of the 90 % ramp target.

## Files

- `spending_gate.py` — curve family, exact binomial DP + Beta-Binomial boundary tables, exact
  single-metric frontier, conditional power, adaptive/futility rules, scenario grid, sweeps, `run(reps)`.
- `gate.py` — the same eight criteria as days 18–20 × eight rules (plus two extra reference rows),
  text/JSON reports, exit 0 only if the recommended rule (EB_ADAPT) passes all eight.
- `tests/unit/test_spending_gate.py` — 17 unit tests.

```
python3 experiments/wireless/day21/spending_gate.py --json reports/wireless-day21/run.json   # ~20 s
python3 experiments/wireless/day21/gate.py --from-json reports/wireless-day21/run.json \
    --json reports/wireless-day21/gate.json --txt reports/wireless-day21/gate-run.txt
python3 experiments/wireless/day21/gate.py --from-json reports/wireless-day21/run.json --method EB_ADAPT
python3 -m pytest tests/unit/test_spending_gate.py -q
```
