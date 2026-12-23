# Drift-covariance compensation for the EB-X boundary and conditional rank/run screens (wireless day 25)

Season 2, episode 10. Day 24 standardised the slope contrast conditional on the baseline count K
and re-tested where the screen belongs, ending at **29/64 cells · 0/8 GREEN** (day 24's recommended
`EB_X_DS` from day 23 stayed at 5/8, α drift 2.5 % right on the limit; the new `EB_X_DS_CK` was
4/8 with α drift 4.2 %). Two questions were left open for day 25:

1. **The EB-X boundary loses 1/12 under drift.** Day 22's EB-X removes candidate `j` from the
   overdispersion evidence; under drift the 12 per-candidate `ρ̃_j` scatter and the boundary is
   breached at its **weakest link** — the crossing metric's `ρ̃` is far below the stream's maximum.
   Can a drift-covariance estimate compensate that loss?
2. **Is the slope contrast the right screen?** Day 24 asked whether a **conditional rank or run
   statistic** discriminates G2 (drift) from G1 (i.i.d. θ = 2 %) better than the linear contrast.

Everything is fixed-seed synthetic Monte Carlo (9 release-regression scenarios × 30,000 reps,
seeds 20261223+, the same streams as days 18–24) plus (look, K) conditional multinomial tables
(4,000 draws per cell, seed 20261225; no bench measurements).

## 1. Drift-covariance diagnostics

- **lag-1 autocovariance integration (`lag_cov_diag`)** — for each metric, the interval Pearson
  residual has excess dispersion `ê_m = mean_j r² − 1` and lag-1 covariance
  `ĉ_m = mean_j r_j r_{j+1}`; averaged over the 12 metrics, an AR(1) ratio `r̂ = clip(ĉ/ê, 0, .95)`
  is integrated into a cumulative variance inflation `K_acf = 2/n Σ_{a<b} √(d_a d_b) r̂^{b−a}`.
  **Measured: K_acf = 0 in every scenario and look** — even on G2 (look 7 `e_mean +0.054`,
  `c_mean −0.053`). The level covariance of Pearson residuals is absorbed by the stream's own `p̂`
  (the residuals are constrained to sum to K), so the residual lag-1 covariance stays negative.
  This route gives no compensation.
- **weak-link diagnostic (`weak_link_diag`)** — G2 look 7 blocks 6.72 % of streams with EB-X; the
  crossing metric carries `ρ̃ = 0.0004` (median) while the stream's maximum `ρ̃` is `0.0044`
  (hi 31 vs 54+). G1 look 7: 1.03 % crossing, `ρ̃` 0.0000 vs 0.0000. B1/B4 look 7: 90.2 / 69.3 %
  crossing with `ρ̃` 0.0000 vs 0.0003 — the single bad metric keeps a tight boundary there.
- **stream pooled floor (`EB_X_PF`)** — the one compensation that moves the boundary:
  `ρ̃_j ← max(ρ̃_j, ρ20)` where `ρ20` is the stream-level EB (#20) posterior. It restores the
  11/12 that leave-one-out removed. G2 look 7 block 6.72 → ~2.5 %; G1 1.03 → 0.83 %; G3 3.44 →
  1.2 %. Cost: `EB_X_PF` collapses to EB_OBF's numbers on single-metric detection (B1 90.5 →
  82.5 %), because the pooled floor re-imports the #22 dilution.

## 2. Conditional rank and run screens

Per look `i` (n = LOOKS[i], intervals `d_j`, `q_j = d_j/n`) and metric `m`:

- multinomial standardised residuals `r_j = (k_j − K q_j) / sqrt(K q_j (1 − q_j))`;
- **rank** — Spearman correlation of interval order `j` with `r_j` (mid-rank ties), upper-tail
  mid-p from the (look, K) multinomial table; `S_rank = median_{m: K≥6} z_rank,m²`;
- **run** — number of runs in the sign sequence `r_j ≥ 0` (Wald–Wolfowitz), lower-tail mid-p;
  `S_run = median z_run,m²`;
- **max** — `S_rr = max(S_rank, S_run)`; thresholds are per-look empirical (1 − q) quantiles of the
  stable (θ = 2 %) calibration ensemble; **operating point q = 0.05**; sticky.

| screen (q = 0.05, sticky 2..6) | G1 | G2 | G3 | B1 | B4 | G2/G1 lift | burst flag G3 |
|---|---|---|---|---|---|---|---|
| conditional slope (#24) | 20.0 | 31.9 | 73.1 | 10.5 | 12.1 | **1.60** | 73.1 |
| conditional rank | 16.7 | 19.3 | 16.3 | 8.9 | 7.6 | 1.15 | 16.3 |
| conditional run | 15.9 | 21.1 | 24.9 | 10.6 | 11.1 | 1.32 | 24.9 |
| max(rank, run) | 17.6 | 18.9 | 16.9 | 7.9 | 6.9 | 1.07 | 16.9 |

- **G2/G1 discrimination is worse for the rank/run screens**: at q = 0.05 the lift is 1.60 for the
  slope contrast vs 1.15 (rank) / 1.32 (run) / 1.07 (max); across q = 0.05/0.10/0.20 the rank lift
  is 1.15/1.03/1.07, the run lift 1.32/1.16/1.02 and the max lift 1.07/1.03/1.11. The linear contrast is locally most powerful for the smooth
  AR(1) drift, and with 6–8 intervals the sign/run pattern throws away magnitude and order.
- **What they do buy is burst specificity**: the slope contrast flags 73.1 % of G3 (burst) streams
  as drift, the rank/run screens only 16.3 / 24.9 % (≈ their i.i.d. level). Rank and run are
  baseline-flat (baseline sweep, θ = 0.5 → 4 %, look 7 sticky: slope 14.3 → 26.3, rank 12.4 → 20.7,
  run 9.9 → 22.1, max 10.9 → 22.3).
- **Gating the pooled floor on the rank/run screen (`EB_X_DC_RR`)** only covers 19 % of G2, so
  α drift stays at 5.7 % (α burst 2.7 %); gating on the slope screen (`EB_X_DC_SL`, extra) gives
  4.9 %. Neither beats the unconditional floor.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| KD15 | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| EB_OBF | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_X | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 7.2 ✗ | 5.3 ✗ | 30.7 ✗ | 1.6 ✓ | 3.1 ✗ | 3/8 |
| **EB_X_DS** (#23, standing best) | 0.4 ✓ | 0.0 ✓ | 17.4 ✗ | **2.5 ✓** | 1.7 ✓ | 46.8 ✗ | 0.3 ✓ | 2.5 ✗ | **5/8** |
| EB_X_DS_CK (#24) | 0.8 ✓ | 0.0 ✓ | 14.3 ✗ | 4.2 ✗ | 1.8 ✓ | 40.0 ✗ | 0.3 ✓ | 2.5 ✗ | 4/8 |
| EB_X_PF (pooled floor) | 0.8 ✓ | 0.0 ✓ | 17.5 ✗ | 2.9 ✗ | 2.1 ✓ | 40.1 ✗ | 0.1 ✓ | 1.9 ✗ | 4/8 |
| EB_X_DC_RR (rank/run-gated floor) | 1.0 ✓ | 0.0 ✓ | 10.7 ✗ | 5.7 ✗ | 2.7 ✗ | 32.0 ✗ | 0.5 ✓ | 2.8 ✗ | 3/8 |
| *EB_X_PF_CK (extra)* | 0.6 ✓ | 0.0 ✓ | 20.9 ✗ | **2.2 ✓** | 1.4 ✓ | 47.0 ✗ | 0.1 ✓ | 1.8 ✗ | **5/8** |
| *EB_X_DC_SL (extra)* | 1.0 ✓ | 0.0 ✓ | 11.0 ✗ | 4.9 ✗ | 2.4 ✓ | 33.0 ✗ | 0.4 ✓ | 2.7 ✗ | 4/8 |
| *EB_X_DS_CK_Q18 (extra)* | 0.4 ✓ | 0.0 ✓ | 27.3 ✗ | 2.2 ✓ | 1.4 ✓ | 59.0 ✗ | 0.2 ✓ | 1.7 ✗ | 5/8 |
| *EB_2S (extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **Gate: 30/64 cells · 0/8 GREEN** (8 rules × 8 criteria, same as days 18–24; day 24 29/64 →
  day 25 30/64, i.i.d. 18/24 · non-stationary 12/40).
- **Pooled floor fixes non-stationary α and loses the EB-X edge**: `EB_X_PF` moves α drift
  7.2 → 2.9 % and α burst 5.3 → 2.1 % (identical to EB_OBF) but B1 90.5 → 82.5 % and B4 69.3 →
  59.9 % — the floor is EB_OBF in disguise. Adding the #24 slope guard on top (`EB_X_PF_CK`)
  clears α drift (2.2 %) at a further power cost (B1 79.1 %, B4 53.0 %): 5/8, same score as
  `EB_X_DS` but worse detection.
- **The rank/run screen does not replace the slope contrast**: `EB_X_DC_RR` keeps B1 89.3 % and
  B4 68.0 % but its gate covers too little of G2/G3 (α drift 5.7 %, α burst 2.7 %): 3/8.
- **Sweeps**: drift σ = 0.60 → EB_X 17.2, EB_X_PF 7.7, EB_X_DS 6.0, EB_X_DS_CK 9.6, EB_X_DC_RR
  13.6 %; burst λ = 0.30 → 27.1 / 13.7 / 7.9 / 9.8 / 16.1 %; ramp p_end = 8 % power → 69.5 /
  59.8 / 53.9 / 60.5 / 68.1 %.

## Files

- `drift_cov_rank.py` — conditional rank/run screens (`residuals_mult`, `_ranks_rows`,
  `_spearman_rows`, `_runs_rows`, `rr_null_table`, `rr_screen_stats`, `calibrate_rr`, `rr_flags`),
  drift-covariance diagnostics (`lag_cov_diag`, `weak_link_diag`), rules (`EB_X_PF`, `EB_X_DC_RR`,
  extras `EB_X_PF_CK`, `EB_X_DC_SL`), sweeps and `run(reps)`.
- `gate25.py` — days 18–24's eight criteria × eight rules (plus four extra reference rows),
  text/JSON reports, exit 0 only if the standing-best rule (`EB_X_DS`) passes all eight.
- `tests/unit/test_drift_cov_rank.py` — 21 unit tests.

```
python3 experiments/wireless/day25/drift_cov_rank.py --json reports/wireless-day25/run.json   # ~150 s
python3 experiments/wireless/day25/gate25.py --from-json reports/wireless-day25/run.json \\
    --json reports/wireless-day25/gate.json --txt reports/wireless-day25/gate-run.txt          # 30/64 · 0/8 GREEN
python3 experiments/wireless/day25/gate25.py --from-json reports/wireless-day25/run.json --method EB_X_PF
python3 -m pytest tests/unit/test_drift_cov_rank.py -q                                         # 21 passed
```

Next episode (#26) question: the pooled floor and the slope guard each pay for α drift with
single-metric power. A drift-aware *prior* (fit the EB-X slab on drift streams separately, or let
the stream-level ρ20 shrink ρ̃_j only when the per-metric scatter itself is anomalous) is the
remaining direction; alternatively, make the guard follow the *pooled* conditional slope statistic
(mean over metrics instead of median), which lifted G2/G1 from 31.9/20.0 to 35.8/18.1 in a pilot.
