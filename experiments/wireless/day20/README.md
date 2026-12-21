# Shrunk ρ̂ (hierarchical empirical-Bayes) and burst-selective two-stage confirmation (wireless day 20)

Season 2, episode 5. Day 19 put overdispersion on the boundary (Beta-Binomial) and re-scored
day 18's eight criteria for seven rules; its best rule BB_PLUGIN_2S passed 4/8 (i.i.d. 2/3,
non-stationary 2/5). Three cells stayed red: **miss 급성 (B1) 36.0 %**, **miss 점진 (B4) 98.4 %**
and **α drift (G2) 3.1 %**. This module adds two layers that target exactly those cells, and
re-scores the same eight criteria for eight rules. Everything is a fixed-seed synthetic model
(no bench measurements).

## Layer A — hierarchical empirical-Bayes shrinkage of ρ̂

Two evidence sources for one stream's overdispersion are stacked hierarchically:

1. **Time direction** `φ_time` — pooled Pearson dispersion over M = 12 metrics × i intervals
   (day 19's estimator, df = 12·i).
2. **Metric direction** `φ_cross` — how far the 12 metrics scatter around their median count
   at the same look: mean of z²_m = (K_m − n·p_med)² / (n·p_med(1−p_med)) after trimming the
   top and bottom `k` metrics (EB: k = 1; robust variant EB_ROB: k = 3 so that up to three
   simultaneously regressing metrics, scenario B5, do not inflate it).

Both log dispersion ratios are standardised with their null mean/sd measured on a calibration
ensemble, then combined as `u = max(y_time − m_time, y_cross − m_cross)`. The prior for `u` is a
two-group empirical-Bayes mixture fitted by EM on the calibration ensemble (8,000 streams from
seed 20261239: 70 % stable at θ, 15 % AR(1) drift σ=0.6, 15 % bursts λ=0.30):

- null (point mass): u ~ N(mu0, vu0) — the empirical stable distribution
- overdispersion (slab): u ~ N(mu1, τ² + vu0)

The reported estimate is the posterior mean excess: ρ̃ = E[φ − 1 | u] / (n − 1), capped at 0.016.
When u sits inside null noise the posterior mass collapses onto the point mass and ρ̃ → 0, which
returns the boundary to day 17/18's fixed binomial boundary (recovering acute power). When the
overdispersion exceeds sampling noise the slab posterior survives. The boundary table is built on
a **45-point ρ grid** (0 plus 44 geometric points, 1e-5 → 0.016) instead of day 19's 7 points, so
the conservative round-up snap costs almost nothing. (The exact DP boundary is not strictly
monotone in ρ: it may wiggle by 1–2 counts between adjacent grid points, always ≥ the fixed
binomial boundary.)

## Layer B — burst-selective two-stage confirmation (conditional LOO)

Day 19's two-stage confirmation (remove the hottest interval, retest the rest at one-sided
α₂ = 0.01/c) killed the gradual ramp: removing the last, hottest interval of a ramp leaves data
that no longer clears the threshold, so 98 % of ramp alarms were withdrawn.

Day 20 applies the same LOO confirmation **only when the alarm looks like a burst**:

- the hottest interval (max z²) carries at least half of the look's positive excess (H ≥ 0.5), and
- the remaining intervals are still quiet: their mean failure rate ≤ 1.0·θ.

If the rest is already above θ (gradual regression, persistent drift) the first-stage alarm is
kept without a second stage (mode `cond`). Mode `loo` is the unconditional day-19 confirmation
kept for ablation.

## Rules (8)

| rule | boundary / ρ̂ | stage 2 |
|---|---|---|
| FIXED | binomial (day 18 baseline) | – |
| BB_PLUGIN | day 19 Beta-Binomial, plug-in ρ̂, 7-point grid | – |
| BB_PLUGIN_2S | day 19 Beta-Binomial + unconditional LOO | LOO |
| BB_PLUGIN_COND | day 19 Beta-Binomial + conditional | conditional |
| EB | hierarchical EB shrinkage ρ̂, 45-point grid | – |
| EB_2S | EB + unconditional LOO | LOO |
| EB_COND | EB + conditional | conditional |
| EB_ROB_COND | EB with k = 3 cross trim + conditional | conditional |

## Headline numbers (30,000 reps/setting, seed base 20261223)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| FIXED | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| BB_PLUGIN | 1.0 ✓ | 0.0 ✓ | 22.3 ✗ | 5.5 ✗ | 4.0 ✗ | 44.7 ✗ | 1.7 ✓ | 4.9 ✗ | 3/8 |
| BB_PLUGIN_2S | 0.3 ✓ | 0.0 ✓ | 34.8 ✗ | 3.2 ✗ | 2.3 ✓ | 98.3 ✗ | 1.1 ✓ | 4.1 ✗ | 4/8 |
| BB_PLUGIN_COND | 1.0 ✓ | 0.0 ✓ | 22.4 ✗ | 5.3 ✗ | 3.3 ✗ | 57.2 ✗ | 1.4 ✓ | 4.8 ✗ | 3/8 |
| EB | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| **EB_2S** | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | **1.8 ✓** | **1.2 ✓** | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | **5/8** |
| EB_COND | 0.8 ✓ | 0.0 ✓ | 17.0 ✗ | 2.9 ✗ | 1.8 ✓ | 53.2 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_ROB_COND | 0.8 ✓ | 0.0 ✓ | 14.4 ✗ | 5.1 ✗ | 3.5 ✗ | 51.0 ✗ | 1.3 ✓ | 3.2 ✗ | 3/8 |

- Cells passed: 29/64 (i.i.d. 17/24 · non-stationary 12/40) against day 19's 20/56 (15/21 · 5/35).
- **Layer A alone (EB vs BB_PLUGIN)** cuts the three target reds: miss 급성 22.3 → 16.9, miss 점진
  44.7 → 39.4, α drift 5.5 → 2.9, α burst 4.0 → 2.1, and misattribution 1.7 → 0.1 %.
- **EB_2S is the best rule (5/8)**: unconditional LOO turns α drift and α burst green (1.8, 1.2)
  at the price of acute/ramp power (miss 급성 30.3, miss 점진 98.2).
- **Conditional LOO (EB_COND vs EB_2S)** does what it was designed to do for the ramp
  (miss 점진 98.2 → 53.2, detection 1.8 → 46.8 %) and keeps burst green (1.8 %), but β-releases
  drift protection (α drift 1.8 → 2.9, red) because persistent drift alarms do not look
  "burst-like" and are not confirmed. Net: 4/8, one cell fewer than EB_2S.
- **B5 (three metrics regressing at once) is failed by EB** (detection 0.0 %): with a trimmed-1
  cross statistic the three regressed metrics read as cross-metric overdispersion and push ρ̃ to
  the cap. The robust variant EB_ROB_COND (trim-3) recovers B5 to 65.4 % but gives back drift/burst
  protection (5.1 / 3.5 %).
- **Structural ceiling**: even FIXED only reaches 81.7 % ramp detection at p_end = 8 %, and no
  rule here gets near 90 %; the OBF α/12 spending curve at 765 runs is the binding constraint,
  not just the estimator. Savings stays red for every non-i.i.d.-blind rule (EB 2.0 % vs ≥ 20 %).

## Files

- `shrunk_rho_gate.py` — calibration ensemble, EM prior fit, EB posterior, conditional two-stage,
  rule evaluation, sweeps, `run(reps)`.
- `gate.py` — eight criteria × eight rules, text/JSON reports, exit 0 only if the recommended
  rule (EB_2S) passes all eight.
- `tests/unit/test_shrunk_rho_gate.py` — 20 unit tests.

```
python3 experiments/wireless/day20/shrunk_rho_gate.py --json reports/wireless-day20/run.json
python3 experiments/wireless/day20/gate.py --from-json reports/wireless-day20/run.json \
    --json reports/wireless-day20/gate.json --txt reports/wireless-day20/gate-run.txt
```
