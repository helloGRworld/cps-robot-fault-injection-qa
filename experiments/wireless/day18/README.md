# Corrected multi-metric sequential gates under drift, bursts and release regressions (wireless day 18)

Season 2, episode 3. Day 17 put three multiple-testing corrections (Bonferroni, Holm,
Benjamini-Hochberg FDR) on top of day 16's alpha spending (O'Brien-Fleming, Pocock) for
M = 12 metrics × 8 looks, assuming **i.i.d. Bernoulli runs with a constant failure rate**.
Real HIL regression streams break that assumption. This module feeds day 17's five rules
(`SINGLE`, `NAIVE`, `BONF_OBF`, `HOLM_OBF`, `BH_POCOCK`) into three non-i.i.d. stream families
and compares false alarms, missed detections, mean test time saved and regression-verdict
reliability. Everything is a fixed-seed synthetic model (no bench measurements).

## Stream families

| family | generator | key parameter |
|---|---|---|
| i.i.d. (reference) | `K_i += Bin(d_i, p)` per look interval `d = (10,10,20,40,40,69,191,385)` | — |
| drift | latent rate per look interval: AR(1) `z_i` (φ=0.7) with `p_i = clip(p·exp(σ z_i − σ²/2),0,1)`, so `E[p_i]=p` | σ |
| burst | episodes Poisson(`λ·d/100`) per interval, geometric length mean `L=12`, rate `p_burst=0.35` while bursting | λ |
| ramp regression | bad metric `p(t)=p_start+(p_end−p_start)·t`, t = n/765 (interval mean) | p_end |

## Scenarios (M = 12; bad metric = retransmit, or jitter·drop·retransmit for 3)

| id | truth | stream | setup |
|---|---|---|---|
| G0 | good | i.i.d. | all 0.5 % |
| G1 | good | i.i.d. | all 2.0 % (boundary θ) |
| G2 | good | drift σ=0.6 | all 1.5 % (below θ, non-stationary) |
| G3 | good | burst λ=0.30 | all 0.5 % + bursts → 1.7 % average |
| B1 | bad | i.i.d. | one metric 5 % |
| B2 | bad | drift σ=0.6 | one metric 5 % + drifting environment |
| B3 | bad | burst λ=0.30 | one metric 5 % + bursts on all metrics |
| B4 | bad | ramp | one metric 0.5 → 8 % |
| B5 | bad | i.i.d. | three metrics 5 % |

50,000 Monte Carlo reps per setting (seed 20261222), plus sweeps: drift σ ∈
{0, .10, .15, .20, .30, .45, .60} at the 2.0 % boundary, bursts λ ∈ {0, .05, .10, .15, .20, .30, .45}
at a 1.5 % base with a same-mean i.i.d. reference curve, and ramp p_end ∈ {2,3,4,6,8,12} %.

## What comes out (50,000 reps, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4)

- **Drift inflates FWER even when the mean is below θ.** Boundary 2.0 %: σ=0.10 → ×1.10
  variance ratio → BONF/HOLM 3.8 %; σ=0.20 → ×1.43 → 11.1 %; σ=0.30 → ×1.98 → 25.9 %;
  σ=0.60 → ×5.34 → 67.4 %. G2 (1.5 % mean, σ=0.6): BONF/HOLM 31.7 %, BH×Pocock 31.6 %
  (SINGLE 51.8 %, NAIVE 72.6 %).
- **Bursts more than double the false alarm of the same-mean i.i.d. stream.** λ=0.05
  (mean 1.70 %, variance ratio ×1.84): BONF/HOLM 16.9 % vs i.i.d. 0.2 %; BH×Pocock 30.3 % vs
  0.4 %. λ=0.10 (mean 1.90 %): 37.8 % vs 1.2 % (BH×Pocock 55.2 % vs 1.4 %). G3 (0.5 % + λ=0.30,
  mean 1.7 %): BONF/HOLM 65.4 %, BH×Pocock 85.4 % (variance ratio ×6.29).
- **Pocock's early spending is more burst-exposed than OBF.** BH×Pocock is 13–20 points worse in
  every burst sweep row (λ=0.05: 30.3 vs 16.9; λ=0.10: 55.2 vs 37.8; G3: 85.4 vs 65.4).
- **Verdict reliability drops even where detection is high.** Pooled over 4 good + 5 bad scenarios:
  BONF/HOLM accuracy 81.9 %, PPV 78.1 %, false alarm 24.9 %, detection 88.7 %, savings 13.5 %;
  BH×Pocock accuracy 78.8 %, PPV 74.6 %, false alarm 29.8 %, detection 87.5 %, savings 31.6 %;
  SINGLE 77.6 % accuracy, 0 % savings.
- **Gradual regressions are missed by the corrected gates more often than by SINGLE.** B4 ramp
  (0.5→8 %): BONF/HOLM 81.3 %, BH×Pocock 75.9 %, SINGLE 95.4 %; at p_end=6 % only 28.8 / 22.5 %
  vs SINGLE 59.6 %.
- **Right verdict, wrong reason.** B3 (5 % regression + bursts): block rate 99.6–99.8 % but the
  regression metric is flagged in only 80.3 % (BONF/HOLM) / 46.3 % (BH×Pocock) of runs —
  misattribution 19.4 % / 53.5 % (SINGLE 0.08 %).
- **Gate**: 5 rules × 8 criteria (3 i.i.d. + 5 non-stationary) = **17/40 cells, 0/5 GREEN**
  (i.i.d. 12/15 · non-stationary 5/25). BONF/HOLM 3/8, BH×Pocock 4/8, SINGLE 4/8, NAIVE 3/8.
  Day 17's corrections hold on i.i.d. streams but do not survive non-stationary ones;
  overdispersion correction / a stability pre-check is the next episode.

```bash
python3 experiments/wireless/day18/nonstationary_gate.py --json reports/wireless-day18/run.json   # 12 s (50,000 reps)
python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json \
    --json reports/wireless-day18/gate.json --txt reports/wireless-day18/gate-run.txt              # 17/40, exit 1
python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json --method BH_POCOCK
python3 -m pytest tests/unit/test_nonstationary_gate.py -q                                        # 10 passed
```

Reuses day 17's exact binomial DP boundary tables and rejection masks (`SG.reject_mask`,
`SG.boundary_table`) unchanged; `evaluate_method` stops at the first look with any rejection and
records FWER/FDR, power, `wrong_reason` (blocked but the bad metric never flagged) and mean runs.
