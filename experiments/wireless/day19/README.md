# Overdispersion-corrected gate: Beta-Binomial boundaries, a stability pre-check and two-stage confirmation (wireless day 19)

Season 2, episode 4. Day 18 fed day 17's corrected multi-metric sequential gates
(BONF×OBF etc., M = 12 metrics × 8 looks 10→765 runs, θ = 2.0 %, one-sided α = 2.5 %)
into non-i.i.d. streams and showed they collapse there: boundary build FWER 31.1 % under
drift σ=0.6 (i.i.d. 2.4 %), 65.3 % under bursts λ=0.30, B3 (5 % regression + bursts)
misattribution 19.2 %. The cause is overdispersion — Var(K_n) exceeds the binomial n·p(1−p).
This module adds three layers on the same BONF×OBF skeleton and re-scores day 18's eight
criteria for seven rules. Everything is a fixed-seed synthetic model (no bench measurements).

## The three layers

1. **Beta-Binomial boundary** — put a latent failure rate p ~ Beta(a, b) with mean θ and
   variance θ(1−θ)ρ, so Var(K_n) = n·p(1−p)·(1+(n−1)ρ). The OBF spending targets are kept
   unchanged and the exact integer boundaries `hi_i(ρ)` are computed by a DP that mixes the
   binomial sequential DP over 240 log-spaced quadrature nodes of the Beta. ρ comes either
   from a fixed prior (BB_STATIC, ρ0 = 0.002) or online from the dispersion estimate
   (BB_PLUGIN): φ̂ = max(φ̂_time, φ̂_cross), where φ̂_time is the pooled Pearson dispersion
   across intervals and metrics, and φ̂_cross is a robust cross-metric dispersion
   (median of z_m² around the median rate / exact binomial null median). ρ̂ = max(0,(φ̂−1)/(n−1)),
   snapped up to the grid {0, .0005, .001, .002, .004, .008, .016}.
2. **Stability pre-check (STAB)** — at every look from the pilot (n = 120, look 4) on, three
   diagnostics separate the sample as "non-stationary": variance ratio VR = φ̂_cross > 1.5,
   interval-residual lag-1 autocorrelation ACF1 > 0.20, and a Wald–Wolfowitz runs test on the
   pilot binary outcome sequence (pooled over M = 12 metrics, z < −2.0 when ≥ 8 failures).
   Stable samples keep the plain binomial boundary.
3. **Two-stage confirmation (LOO, *_2S rules)** — a first-stage boundary crossing is not
   accepted immediately. The interval with the largest excess (k_j − d_j·θ) is removed and the
   remaining data is tested again at one-sided α₂ = 0.01/c (c = candidates in that look,
   Bonferroni) against θ. Confirmed → stop and attribute; otherwise the alarm is withdrawn
   and the gate continues to the next look. STAB_2S applies the BB boundary and the
   confirmation only on looks/samples separated as non-stationary.

## Rules (7)

| rule | boundary | pre-check | stage 2 |
|---|---|---|---|
| FIXED | binomial (day 18 baseline) | – | – |
| BB_STATIC | Beta-Binomial, fixed ρ0 = 0.002 | – | – |
| BB_PLUGIN | Beta-Binomial, plug-in ρ̂ each look | – | – |
| STAB | pre-check → BB plug-in if flagged | yes | – |
| FIXED_2S | binomial | – | LOO, always |
| BB_PLUGIN_2S | BB plug-in | – | LOO, always |
| STAB_2S | pre-check → BB plug-in if flagged | yes | LOO on flagged samples |

## What comes out (30,000 reps/setting, seed 20261223, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4, 28 s)

Boundaries at 765 runs (α/12 OBF): FIXED 28 → ρ=.0005 31 → .001 34 → .002 39 → .004 47 → .008 61 → .016 84.

- **Beta-Binomial boundary cuts the non-stationary false alarms.** G2 (1.5 % + drift σ=0.6)
  FWER 31.1 % (FIXED) → **5.5 %** (BB_PLUGIN) → 3.1 % (BB_PLUGIN_2S); G3 (0.5 % + bursts
  λ=0.30) 65.3 % → **4.0 %** → 2.2 %. B3 misattribution 19.2 % → **1.7 %** (FDR 32.5 → 2.0 %).
- **…but it buys that with detection power.** B1 (i.i.d. 5 % regression) detection 96.9 % →
  77.7 % (BB_PLUGIN); the ramp B4 81.7 % → 55.3 %; and in B3 (5 % regression + bursts) the
  widened boundary (hi 47–61) hides the regression almost entirely: detection 80.5 % → 17.5 %.
  The cross-metric dispersion estimator is noisy at i.i.d. (median 1.0, 90th pct ≈ 1.9), so
  ~30 % of i.i.d. samples get a wider boundary for nothing.
- **A fixed ρ0 does not work at any point.** Sweep ρ0 0→.016: ρ0=.002 → G2 6.7 %, G3 22.1 %,
  B1 47.1 %; ρ0=.004 → G2 2.3 %, G3 7.5 %, B1 8.7 %; ρ0=.001 → G2 13.6 %, G3 39.4 %, B1 78.0 %.
- **Pre-check: the runs test separates bursts at the pilot, the variance ratio catches drift
  late.** Pilot (120 runs): runs flag 75.8 % (G3), 68.4 % (B3), 2.8–5.9 % elsewhere. VR at look 7:
  G2 78.7 %, G3 92.0 %, but also G1 13.9 %, B1 29.6 %. ACF1 fired ≤1.3 % in every scenario —
  with ≤8 intervals it carries no signal (honest negative).
- **Two-stage confirmation (LOO) fixes attribution without widening the boundary.** FIXED_2S:
  B3 detection 81.9 % with misattribution **7.2 %** (FIXED 80.5 % / 19.2 %), G3 65.3 % → 16.2 %.
  But it removes exactly the interval a late-onset ramp lives in: B4 detection 81.7 % → **1.9 %**
  (ramp sweep p_end 12 %: 100 % → 20.9 %).
- **Full stack STAB_2S**: G2 6.9 %, G3 4.9 %, B3 misattribution 2.3 %, but B3 detection 18.4 %,
  B1 78.5 %, B4 55.9 %, savings 5.5 %.
- **Gate** (same 8 criteria as day 18): **20/56 cells, 0/7 GREEN** (i.i.d. 15/21 · non-stationary
  5/35). FIXED 3/8 · BB_STATIC 2/8 · BB_PLUGIN 3/8 · STAB 3/8 · FIXED_2S 2/8 · BB_PLUGIN_2S 4/8 ·
  STAB_2S 3/8. i.i.d. criteria still hold for the baseline (3/3), but every correction that fixes
  drift/burst loses an i.i.d. criterion (miss acute or savings) or the ramp.

```bash
python3 experiments/wireless/day19/overdispersed_gate.py --json reports/wireless-day19/run.json   # 28 s (30,000 reps)
python3 experiments/wireless/day19/gate.py --from-json reports/wireless-day19/run.json \
    --json reports/wireless-day19/gate.json --txt reports/wireless-day19/gate-run.txt             # 20/56 · 0/7 GREEN
python3 experiments/wireless/day19/gate.py --from-json reports/wireless-day19/run.json --method STAB_2S
python3 -m pytest tests/unit/test_overdispersed_gate.py -q                                        # 16 passed
```

Reuses day 17's spending function and binomial pmf (`SG.binom_pmf`, `SG.spending_cum`,
`SG.boundary_table`); `evaluate_method` stops at the first confirmed rejection and records
FWER/FDR, power, `wrong_reason` (stopped but the bad metric was never confirmed) and mean runs.
The next episode (#20) is about reducing the estimator noise (hierarchical/shrunk ρ̂ across looks)
and a burst-aware stage 2 that keeps late-onset ramps alive (drop only disproportionate intervals).
