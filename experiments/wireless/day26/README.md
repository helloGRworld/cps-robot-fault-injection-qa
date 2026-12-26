# Drift-aware EB-X prior, conditional floor and mean(z²) pooled slope screen (wireless day 26)

Season 2, episode 11. Day 25 closed with **30/64 cells · 0/8 GREEN** (standing best `EB_X_DS`
5/8): the unconditional stream pooled floor (`EB_X_PF`) brought α drift 7.2 → 2.9 % but gave
back single-metric detection (B1 90.5 → 82.5 %), and the conditional rank/run screens had a
worse G2/G1 lift (1.15/1.32) than the slope contrast (1.60). Day 25's README left three
directions for day 26; this episode measures all three on the same fixed-seed Monte Carlo
(9 release-regression scenarios × 30,000 reps, seeds 20261223+; synthetic streams, no bench
measurements).

## 1. Drift-aware EB-X prior (`EB_X_DR`)

Keep the stable null `(mu0, vu0)` and centring `(mt, mc)` of the day-22 EB-X prior, and fit the
overdispersion slab **on the drift block only** — the 1,200 drift streams inside the 8,000-stream
calibration history — as `N(mu_d, tau_d² + vu0)` (EM, 144,000 samples per look). For a stream,
the drift posterior `P_D` is the joint likelihood ratio of the 12 `u_j` under the drift slab vs the
stable EB-X mixture with prior odds 15 %, and the per-metric rate becomes
`rho_tilde_j = (1 − P_D) rho_S,j + P_D rho_D,j`.

| look | mu_d | tau_d² | pi_d | P_D≥0.5 G1 | P_D≥0.5 G2 | P_D≥0.5 B1 |
|---|---|---|---|---|---|---|
| 5 | 0.785 | 0.137 | 0.692 | 10.9 % | 42.5 % | 21.3 % |
| 6 | 1.004 | 0.179 | 1.000 | 8.2 % | 63.9 % | 29.4 % |
| 7 | 1.478 | 0.223 | 1.000 | 3.3 % | 80.7 % | 16.1 % |

- **Soft mixture lands between EB_X and EB_X_PF**: G2 block 7.24 → 4.3 %, G3 5.34 → 2.3 %,
  G1 1.04 → 0.9 %, but B1 detection 90.5 → 86.3 % and B4 69.3 → 64.5 % also fall
  (`EB_X_PF`: 2.9 / 2.1 / 0.8 and B1 82.5 %, B4 59.9 %).
- **Why it is not selective enough**: EB-X's time-dispersion evidence `yt` is pooled over all 12
  metrics, so a single bad metric lifts `u_j` for all 12 and the joint likelihood still charges
  `P_D≥0.5` in 16.1 % of B1 streams at look 7 (G2 80.7 %). The slab fitted on drift streams is
  also close to the stable slab (mu_d 1.48 vs mu1 ~1.35 at look 7).

## 2. Conditional floor on anomalous metric scatter (`EB_X_CF`)

Use the K-conditional normal scores `z_m` of the day-24 slope screen as *metric scatter* inputs:
`S_scatter = mean of the info-metric z_m² after dropping the single largest metric`
(K-conditional, so baseline-flat; 1 metric a look is excluded when `K_m ≥ 1`, at least 6 info
metrics). A stream is flagged (sticky) when `S_scatter` exceeds its per-look empirical (1 − q)
quantile of the stable calibration ensemble (q = 0.05); only flagged streams get the pooled floor
`rho_tilde_j ← max(rho_tilde_j, rho20)`.

| scenario | flag look 7 | sticky q=0.05 | sticky q=0.01 | EB_X_CF block / power |
|---|---|---|---|---|
| G0 | 2.6 % | 7.7 % | 1.4 % | 0.0 % |
| G1 | 4.3 % | 22.8 % | 4.5 % | 0.97 % |
| G2 | 33.2 % | 54.5 % | 23.7 % | **4.65 %** |
| G3 | 91.7 % | 99.0 % | 95.6 % | 2.32 % |
| B1 | 2.8 % | 9.2 % | 1.8 % | **89.52 %** |
| B2 | 13.4 % | 23.9 % | 7.2 % | 47.51 % |
| B4 | 12.1 % | 18.6 % | 4.3 % | **67.43 %** |

- **The conditional floor keeps single-metric power**: G2 7.24 → 4.65 % and G3 5.34 → 2.32 %
  while B1 stays 89.5 % (EB_X_PF 82.5 %) and B4 stays 67.4 % (EB_X_PF 59.9 %). B2 47.5 %
  (EB_X_PF 39.1 %), G1 1.04 → 0.97 %.
- **Operating point q**: q = 0.01/0.02/0.05/0.10 gives G2 5.7 / 5.3 / 4.7 / 4.0 % and B1
  90.1 / 89.9 / 89.5 / 88.9 % — q = 0.05 keeps B1 above 89 %.
- **It does not clear α drift on its own**: 4.65 % > 2.5 %, so `EB_X_CF` is 4/8 (α edge, α norm,
  α burst, misattribution), same cell count as `EB_X_DS_CK` (4.2 %) but with B1 89.5 vs 85.7 %.

## 3. Mean(z²) pooled conditional slope screen (`S_cond_mean`)

Replace the metric pooling of the day-24 screen (median over info metrics) by the **mean**:
`S_mean = mean_{K_m≥1} z_m²` (≥ 6 info metrics), re-calibrated per look on the stable ensemble
(q = 0.05). Sticky (looks 2..6, same window as day 24/25):

| screen (q=0.05) | G0 | G1 | G2 | G3 | B1 | B4 | G2/G1 lift |
|---|---|---|---|---|---|---|---|
| median (day 24) | 8.7 % | 20.0 % | 31.9 % | 73.1 % | 10.5 % | 12.1 % | 1.59 |
| **mean (day 26)** | **5.5 %** | **17.7 %** | **35.9 %** | **97.0 %** | **7.8 %** | **10.1 %** | **2.02** |

- **Better drift discrimination, lower baseline**: G2/G1 lift 1.59 → 2.02; G0 8.7 → 5.5 %, B1
  10.5 → 7.8 %, B4 12.1 → 10.1 %. Across q = 0.05/0.10/0.20 the mean lift is 2.02/1.60/1.27 vs
  median 1.59/1.38/1.22. Baseline sweep (i.i.d. θ = 0.5 → 4 %, sticky over looks 2..7): mean
  7.5 → 30.6 % vs median 14.3 → 26.3 % (slightly heavier at θ = 4 %).
- **The price is burst sensitivity**: G3 suspicion 73.1 → 97.0 % (B3 71.9 → 96.7 %); the burst
  switch (`burst_flags`) is what contains it in the gate rules.
- **Guard rule `EB_X_DS_CM`** = EB_X + burst switch + mean-stat guard (sticky, last look 0.05
  threshold of mean screen; `mean_flag_arrays` compares the mean stat `S_mean = [1]` with
  `thr_0.05`, median stat is `[0]`): B1 87.4 % (vs EB_X_DS_CK 85.7 %), G1 0.8 % (0.8 %), G3
  1.3 % (1.8 %), G2 3.63 % (4.17 %) — the guard fires on more G2 streams (drift_guard 57.6 %
  vs EB_X_DS_CK 48.0 %) and trims α drift, but it still misses the 2.5 % line, and the mean
  screen also fires on the ramp (drift_guard B4 37.3 % vs 22.2 %), so B4 detection falls to
  53.8 % (60.0 %). 4/8.

## 4. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| KD15 | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| EB_OBF | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_X | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 7.2 ✗ | 5.3 ✗ | 30.7 ✗ | 1.6 ✓ | 3.1 ✗ | 3/8 |
| **EB_X_DS** (#23, standing best) | 0.4 ✓ | 0.0 ✓ | 17.4 ✗ | 2.5 ✓ | 1.7 ✓ | 46.8 ✗ | 0.3 ✓ | 2.5 ✗ | **5/8** |
| EB_X_DR | 0.9 ✓ | 0.0 ✓ | 13.7 ✗ | 4.3 ✗ | 2.3 ✓ | 35.5 ✗ | 0.3 ✓ | 2.3 ✗ | 4/8 |
| EB_X_CF | 1.0 ✓ | 0.0 ✓ | 10.5 ✗ | 4.7 ✗ | 2.3 ✓ | 32.6 ✗ | 0.4 ✓ | 2.7 ✗ | 4/8 |
| EB_X_DS_CM | 0.8 ✓ | 0.0 ✓ | 12.6 ✗ | 3.6 ✗ | 1.3 ✓ | 46.2 ✗ | 0.2 ✓ | 2.5 ✗ | 4/8 |
| *EB_X_DS_CK (#24)* | 0.8 ✓ | 0.0 ✓ | 14.3 ✗ | 4.2 ✗ | 1.8 ✓ | 40.0 ✗ | 0.3 ✓ | 2.5 ✗ | 4/8 |
| *EB_X_PF (#25)* | 0.8 ✓ | 0.0 ✓ | 17.5 ✗ | 2.9 ✗ | 2.1 ✓ | 40.1 ✗ | 0.1 ✓ | 1.9 ✗ | 4/8 |
| *EB_X_DR_CF (extra)* | 0.9 ✓ | 0.0 ✓ | 14.0 ✗ | 3.5 ✗ | 2.2 ✓ | 36.2 ✗ | 0.3 ✓ | 2.2 ✗ | 4/8 |
| *EB_X_CF_CM (extra)* | 0.8 ✓ | 0.0 ✓ | 12.9 ✗ | 3.4 ✗ | 1.3 ✓ | 46.3 ✗ | 0.2 ✓ | 2.4 ✗ | 4/8 |
| *EB_2S (extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **Gate: 31/64 cells · 0/8 GREEN** (day 25 30/64 · i.i.d. 18/24 · non-stationary 13/40,
  day 25 12/40). Standing best stays `EB_X_DS` (5/8); the three new rules are 4/8 each.
- **Reliability** (pooled good 4 · bad 5): EB_X false alarm 3.40 % / detection 46.8 % / PPV
  93.2 %; EB_X_CF 1.99 % / 43.4 % / 95.6 %; EB_X_DR 1.90 % / 41.6 % / 95.6 %; EB_X_DS_CM
  1.44 % / 38.8 % / 96.4 %; EB_X_PF 1.44 % / 38.7 % / 96.4 %; EB_X_DS 1.14 % / 37.6 % / 97.1 %.
- **Sweeps**: drift σ = 0.60 → EB_X 17.2, EB_X_DR 11.3, EB_X_CF 10.6, EB_X_DS_CM 8.1,
  EB_X_DS 6.0 %; burst λ = 0.30 → 27.1 / 14.7 / 14.3 / 7.6 / 7.9 %; ramp p_end = 8 % power →
  69.5 / 64.6 / 67.5 / 54.6 / 53.9 %.
- **Reading**: the conditional floor is the first EB-X repair that improves α drift (7.24 → 4.65 %)
  without paying down single-metric power (B1 89.5 %, B4 67.4 %, both higher than the standing
  best EB_X_DS 82.6 / 53.2 %); it stops short of the 2.5 % α drift line that EB_X_DS reaches by
  flagging 79.2 % of G2 streams with the q = 0.80 screen. Stacking the mean guard on top
  (EB_X_CF_CM) takes G3 to 1.3 % and G2 to 3.4 % but drops B4 to 53.7 %.

## Files

- `drift_prior_gate.py` — mean-pooled conditional slope stat (`cond_stat_mean`, `calibrate_mean`,
  `mean_flag_arrays`), metric-scatter trigger (`metric_scatter_stat`, `calibrate_scatter`,
  `scatter_flag_arrays`), drift-aware EB-X prior (`fit_drift_prior`, `drift_posterior`), rules
  (`EB_X_DR`, `EB_X_CF`, `EB_X_DS_CM`, extras `EB_X_DR_CF`, `EB_X_CF_CM`), sweeps and `run(reps)`.
- `gate26.py` — days 18–25's eight criteria × eight rules, text/JSON reports, plus 17 numeric
  contracts (exit 0 only if all contracts hold).
- `tests/unit/test_drift_prior_gate.py` — 18 unit tests.

```
python3 experiments/wireless/day26/drift_prior_gate.py --json reports/wireless-day26/run.json   # ~174 s
python3 experiments/wireless/day26/gate26.py --from-json reports/wireless-day26/run.json \
    --json reports/wireless-day26/gate.json --txt reports/wireless-day26/gate-run.txt          # 31/64 · 0/8 GREEN · 계약 17/17
python3 experiments/wireless/day26/gate26.py --from-json reports/wireless-day26/run.json --method EB_X_CF
python3 -m pytest tests/unit/test_drift_prior_gate.py -q                                        # 18 passed
```

Next episode (#27) question: `EB_X_CF` stops at 4.65 % α drift because the scatter trigger
(q = 0.05, sticky) only covers 54.5 % of G2; a two-sided/two-stage floor (q = 0.10 trigger with
the pooled conditional slope mean as a second key) or a per-metric boundary that follows the
conditional mean z² instead of rho20 is the remaining direction; alternatively make the drift
slab selective by leaving the pooled `yt` out of the stream-level likelihood.
