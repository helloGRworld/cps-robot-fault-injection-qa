# Self time-dispersion quiet condition for level standouts (candidate column's own φ_time) (wireless day 32)

Season 2, episode 17. Day 31 closed at **35/64 cells · 0/8 GREEN** with `EB_X_ACDGLR`
(level standout column + quiet background → boundary reset to the fixed OBF boundary,
5/8) and left one leak: under bursts (G3 2.12 %) the **background** is quiet while
the candidate column's own failures cluster in time — the acceptance never looked at
the candidate column itself. Day 32 adds a **self time-dispersion quiet condition**.
Same fixed-seed Monte Carlo as #18~#31 (9 release-regression scenarios × 30,000 reps,
seeds 20261223+; synthetic streams, no bench measurements).

## 1. Self time dispersion φ_time^(m)

For look `i` (n ≥ 40) and metric `m`, the candidate column's own Pearson dispersion over
the intervals up to look `i`:

- `φ_time^(m) = X²_m / i` — `per_metric_x2` (#22) divided by the interval count; under
  an i.i.d. column `φ_time^(m) ≈ 1`.
- `log φ_time^(m)` is the statistic. Thresholds are empirical quantiles of the
  (stream, cell) distribution on the stable (θ = 2 %) calibration ensemble, per look.
  `q95` is the operating point.

| look | n | q50 | q75 | q90 | q95 | q99 |
|---|---|---|---|---|---|---|
| 2 | 40 | −0.84 | −0.09 | 0.13 | 0.13 | 0.98 |
| 3 | 80 | −0.64 | −0.14 | 0.51 | 0.53 | 1.15 |
| 4 | 120 | −0.43 | 0.11 | 0.38 | 0.65 | 1.14 |
| 5 | 189 | −0.36 | 0.13 | 0.48 | 0.73 | 1.19 |
| 6 | 380 | −0.27 | 0.14 | 0.56 | 0.83 | 1.31 |
| 7 | 765 | −0.22 | 0.18 | 0.57 | 0.84 | 1.27 |

An acute regression (B1) spreads its failures evenly → `log φ_time^(m)` stays near/below
0 (median of accepted cells −0.3 ~ 0.0). A burst clusters failures in burst intervals →
`log φ_time^(m)` median 1.3–1.4 among the cells the day-31 background gate accepted.

## 2. The rule

Level standout is accepted at look `i` when

- raw: `L_m > level_q` (q99 of the stream-max level z, unchanged from #31);
- background quiet: `log φ_time^(−m)` and `log φ_cross^(−m)` ≤ **q95** of the stable cell
  (day 31: q90), leave-one-out median rate ≤ 1.0 % (unchanged);
- **self quiet (new): `log φ_time^(m) ≤ q95` of the stable cell** — the candidate column's
  own dispersion must be quiet too. `own_q = None` reproduces day 31's background only.

- **`EB_X_ACDGLRS` (recommended)** — reset the boundary of the accepted column to the fixed
  OBF boundary `_HI_FIXED[i]`: the self condition filters bursts, and the background
  time-dispersion quantile moves back up q90 → q95 to recover acute/ramp detection.
- `EB_X_ACDGLRS_NOOWN` (background q95 without the self condition) turns G3 red (2.64 %),
  so the self condition is what buys the relaxation.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.37 ✓ | 0.00 ✓ | 3.12 ✓ | 31.06 ✗ | 65.26 ✗ | 18.29 ✗ | 19.25 ✗ | 13.57 ✗ | 3/8 |
| KD15 | 1.53 ✓ | 0.00 ✓ | 4.62 ✓ | 29.29 ✗ | 81.63 ✗ | 23.78 ✗ | 51.09 ✗ | 28.39 ✓ | 4/8 |
| EB_X | 1.03 ✓ | 0.00 ✓ | 9.53 ✗ | 7.24 ✗ | 5.34 ✗ | 30.66 ✗ | 1.57 ✓ | 3.05 ✗ | 3/8 |
| *EB_X_DS (#23, standing)* | 0.38 ✓ | 0.00 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | **5/8** |
| *EB_X_AC (#29)* | 0.77 ✓ | 0.00 ✓ | 13.94 ✗ | 2.07 ✓ | 0.68 ✓ | 36.92 ✗ | 0.18 ✓ | 2.34 ✗ | **5/8** |
| *EB_X_ACDGC (#30)* | 0.22 ✓ | 0.00 ✓ | 18.21 ✗ | 1.58 ✓ | 0.65 ✓ | 38.84 ✗ | 0.18 ✓ | 2.25 ✗ | **5/8** |
| *EB_X_ACDGLR (#31)* | 0.22 ✓ | 0.00 ✓ | 11.45 ✗ | 1.79 ✓ | 2.12 ✓ | 28.85 ✗ | 0.82 ✓ | 3.08 ✗ | **5/8** |
| **EB_X_ACDGLRS (#32, recommended)** | 0.22 ✓ | 0.00 ✓ | 9.68 ✗ | 1.92 ✓ | 0.74 ✓ | 26.58 ✗ | 0.19 ✓ | 3.03 ✗ | **5/8** |

- **Gate: 35/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 17/40), five 5/8 rules
  (`EB_X_DS`, `EB_X_AC`, `EB_X_ACDGC`, `EB_X_ACDGLR`, `EB_X_ACDGLRS`); 25 numeric contracts
  all green.
- vs #31 `EB_X_ACDGLR`: B1 88.55 → **90.32 %** (+1.77 %p), B4 71.15 → **73.42 %**
  (+2.27 %p), G3 2.12 → **0.74 %** (−1.38 %p), B3 misattribution 0.82 → 0.19 %,
  G2 1.79 → 1.92 %, savings 3.08 → 3.03 %.
- Reliability (pooled good 4 · bad 5): false alarm 0.72 % · detection 42.72 % ·
  accuracy 71.00 % · PPV 98.34 % · savings 3.03 % (ACDGLR 1.03 / 41.57 / 70.27 / 97.58 / 3.08).
- Drift sweep: σ0.30 2.06 (identical to ACDGLR and ACDGC) · σ0.45 2.94 (identical to both —
  inherited from the #30 backbone) · σ0.60 3.14. Burst λ=0.30: 2.69 (ACDGLR 2.77) ·
  λ=0.45 1.98 (2.06). Ramp p_end 8 %: 73.54 (71.43), 6 %: 25.54 (24.09), 12 %: 96.47 (96.30).

## 4. Acceptance diagnostics (raw → background only → self included, stream %)

| scenario | raw | bg only | self included | by look 2..7 (self) | by look 2..7 (bg only) |
|---|---|---|---|---|---|
| G0 | 8.1 | 7.5 | 7.2 | 0.0 0.1 2.2 3.7 1.2 1.3 | 0.0 0.1 2.4 3.9 1.3 1.4 |
| G1 | 3.3 | 1.0 | 0.8 | 0.3 0.2 0.2 0.0 0.0 0.0 | 0.5 0.3 0.2 0.0 0.0 0.0 |
| G2 | 70.8 | 12.8 | 11.7 | 0.9 3.1 4.5 1.7 2.5 1.7 | 1.5 3.4 4.9 1.8 2.7 1.8 |
| G3 | 98.9 | 70.4 | **18.4** | 0.3 7.4 8.9 3.8 1.6 0.2 | 26.0 37.5 41.5 16.8 4.1 0.4 |
| B1 | 100.0 | 99.2 | **97.7** | 3.3 30.0 58.3 78.7 83.8 83.5 | 4.9 33.1 63.3 83.3 87.4 86.5 |
| B3 | 100.0 | 70.4 | 35.9 | 3.2 21.0 21.3 8.0 1.6 0.1 | 29.3 42.5 39.2 11.6 2.3 0.2 |
| B4 | 100.0 | 92.9 | 87.2 | 0.0 0.1 4.4 9.5 51.5 79.5 | 0.0 0.1 4.6 9.8 51.7 86.4 |

The self condition removes 70.4 → 18.4 % of G3 bursts (early looks 26.0·41.5 → 0.3·8.9 %)
while B1 loses 1.5 %p (99.2 → 97.7 %) and B4 5.7 %p (92.9 → 87.2 %).

## 5. Operating-point sweeps (G1 · G2 · G3 · B1 · B4 · S30 · S45; accepted G3 %) 

| own_q (bg q95) | G2 | G3 | B1 | B4 | lv G3 |
|---|---|---|---|---|---|
| q50 | 1.69 | 0.65 | 85.59 | 63.55 | 1.7 |
| q75 | 1.77 | 0.66 | 88.02 | 67.55 | 5.3 |
| q90 | 1.86 | 0.70 | 89.80 | 71.69 | 11.3 |
| **q95** | **1.92** | **0.74** | **90.32** | **73.42** | **18.4** |
| q99 | 1.94 | 0.98 | 90.57 | 74.01 | 33.0 |
| no_own (#31 bg only) | 1.94 | **2.64** | 90.64 | 74.03 | 70.4 |

- Background time-dispersion quantile (self q95): q50 → no: B1 84.66 → 85.80 → 88.30 →
  **90.32** → 93.74 → 96.37; G2 1.63 → 1.67 → 1.77 → **1.92** → 2.26 → 4.41 (no bg_time
  fails). q95 is the last passing point with margin.
- Background level: G2 1.59 (0.75 %) → 1.92 (1.00 %) → 3.33 (1.25 %, first failure) →
  5.08 (1.50 %) → 6.19 (no bg, S30 8.93 %). B1/B4 unchanged at 90.32/73.42 for ≥ 1.00 %.
- Level-quantile sweep q90 → q999: the eight criteria are identical at all five points
  (B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74); only accepted G3 streams move 34.75 → 9.95 %.
- Mode: guard 85.15 / 62.87 (B1 / B4) < reset **90.32 / 73.42**; reset without the quiet
  background gates G2 28.90 · G3 21.17 · S30 16.14.

## Files

- `self_dispersion.py` — self time dispersion (`own_phi_arrays`, `own_log_arrays`,
  `calibrate_own`), acceptance (`level_accept_arrays`), the `_evaluate_self` evaluator
  (EB_X_ACDGLR backbone + self quiet), sweeps (`run_own_sweeps`, `run_drift_sweep`,
  `run_burst_sweep`, `run_ramp_sweep`), `own_profile`, `run(reps, only)`.
  Rules from #18~#29 → day29, #30 rules → day30, #31 rules → day31 modules.
- `gate32.py` — days 18~31's eight criteria × eight rules, text/JSON reports, plus 25
  numeric contracts (exit 0 only if all contracts hold).
- `tests/unit/test_self_dispersion.py` — unit tests.

```
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only scn --json reports/wireless-day32/part_scn.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only prof,drift --json reports/wireless-day32/part_prof_drift.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only burst,ramp --json reports/wireless-day32/part_burst_ramp.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only sw_a --json reports/wireless-day32/part_sw_a.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only sw_b --json reports/wireless-day32/part_sw_b.json
# 다섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day32/gate32.py --from-json reports/wireless-day32/run.json \
    --json reports/wireless-day32/gate.json --txt reports/wireless-day32/gate-run.txt   # 35/64 · 0/8 · 계약 25/25
python3 experiments/wireless/day32/gate32.py --from-json reports/wireless-day32/run.json --method EB_X_ACDGLRS
python3 -m pytest tests/unit/test_self_dispersion.py -q                                            # 20 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#33) question: the three red cells (miss acute 9.68 %, miss ramp 26.58 %,
savings 3.03 %) stay at 5/8. The binding constraint on B1/B4 is now the leave-one-out
background **cross-dispersion** condition, calibrated on the θ = 2 % ensemble while the
acute-regression background sits at 0.5 %; an adaptive (background-rate-relative)
threshold or a look-aware early-look threshold is the next thing to try.
