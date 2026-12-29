# Background-rate-adaptive thresholds: a rate-conditioned quantile grid for the level-standout quietly-background conditions (wireless day 33)

Season 2, episode 18. Day 32 closed at **35/64 cells · 0/8 GREEN** with `EB_X_ACDGLRS`
(level standout + self time dispersion + background cross/time dispersion quiet,
5/8) and left one question: every quiet threshold was calibrated on the **stable
θ = 2 % ensemble**, while the acute- and ramp-regression backgrounds (B1, B2, B4)
sit at **0.5 %** — the null distribution of the Pearson dispersion ratios depends on
that background rate (small-count discreteness). Day 33 adds a **background-rate
quantile grid**: four stable i.i.d. ensembles at 0.5 / 1.0 / 1.5 / 2.0 % (= 0.25θ…θ),
8,000 streams each (seed 20261290), and a per-stream threshold lookup by the
observed leave-one-out background rate `bg_rate` (nearest on the log rate).
Same fixed-seed Monte Carlo as #18~#32 (9 release-regression scenarios × 30,000
reps, seeds 20261223+; synthetic streams, no bench measurements).

## 1. The rate grid — null quantiles move with the background rate

Per look and rate, the grid stores the empirical quantiles of
`max_m z_m` (level standout), `log yt_excl`, `log yc_excl` (background time /
cross dispersion) and `log φ_time^(m)` (self dispersion).

| look | name | 0.5 % | 1.0 % | 1.5 % | 2.0 % |
|---|---|---|---|---|---|
| 2 | lv q99 | 3.62 | 3.62 | 5.06 | 5.06 |
| 4 | lv q99 | 4.99 | 4.99 | 4.55 | 4.55 |
| 7 | lv q99 | 4.12 | 3.75 | 3.76 | 3.72 |
| 6 | yt q95 | 0.14 | 0.26 | 0.27 | 0.28 |
| 6 | yc q95 | **−0.40** | −0.81 | −0.97 | **−0.99** |
| 7 | yc q95 | −0.86 | −1.01 | −1.04 | −1.07 |
| 7 | own q95 | **1.03** | 0.89 | 0.82 | **0.82** |
| 6 | yc q99 | 0.10 | −0.22 | −0.36 | −0.41 |

At the 0.5 % background the cross-dispersion quantile is **0.59 higher** in log
units at look 6 than at 2 % (−0.40 vs −0.99): the θ = 2 % threshold was too strict
for acute/ramp backgrounds and blocked B1/B4 at looks 6~7. The `yt` threshold moves
the other way (0.14 vs 0.28, tighter at 0.5 %), and the self threshold is looser at
0.5 % at look 7 (1.03 vs 0.82). The level z threshold is roughly inert (adding it to
the adaptive scope changes no result).

## 2. The rule — `EB_X_ACDGLRS_AR` (recommended)

- #32 backbone: raw `z > level_q` (stream-max q99), background time dispersion
  (`log yt`, `log yc`) ≤ quiet_q, background level ≤ 1.0 %, self dispersion
  `log φ_time^(m)` ≤ own_q; accepted column's boundary resets to `_HI_FIXED[i]`.
- **adaptive lookup**: `bucket = nearest_log(bg_rate)` on {0.5, 1.0, 1.5, 2.0} %;
  the background time-dispersion thresholds are taken at quiet_q = **q0.99** and the
  self threshold at own_q = q0.95 **from the bucket's row** of the grid.
- `EB_X_ACDGLRS_AR_Q95` (quiet q0.95) is the conservative operating point (5/8).
- The early-look relaxation (`EB_X_ACDGLRS_E95` / `_E90`: level q95/q90 at looks
  2–3) is **inert for detection** — the fixed OBF boundary at looks 2–4
  (16·20·21) cannot be reached by a 5 % column (n=40, expected 2 failures) — and
  only inflates G2/G3 acceptance. Not adopted.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| *EB_X_ACDGLRS (#32, standing)* | 0.22 ✓ | 0.00 ✓ | 9.68 ✗ | 1.92 ✓ | 0.74 ✓ | 26.58 ✗ | 0.19 ✓ | 3.03 ✗ | **5/8** |
| **EB_X_ACDGLRS_AR (#33, recommended)** | 0.22 ✓ | 0.00 ✓ | **4.85 ✓** | **2.39 ✓** | 0.94 ✓ | **20.22 ✗** | 0.23 ✓ | **3.54 ✗** | **6/8** |

- **Gate: 41/72 cells · 0/9 GREEN · one 6/8 rule (`EB_X_ACDGLRS_AR`), five 5/8
  rules** (`EB_X_DS`, `EB_X_AC`, `EB_X_ACDGC`, `EB_X_ACDGLR`, `EB_X_ACDGLRS`);
  i.i.d. 21/27 · non-stationary 20/45; 28 numeric contracts all green.
- vs #32 `EB_X_ACDGLRS`: **B1 90.32 → 95.15 %** (+4.83 %p; miss 9.68 → 4.85 %,
  first time under the 5 % line) · **B4 73.42 → 79.78 %** (+6.35 %p) ·
  G2 1.92 → 2.39 % (+0.47 %p; margin to the 2.5 % limit is **0.11 %p**) ·
  G3 0.74 → 0.94 % · B3 misattribution 0.19 → 0.23 % · savings 3.03 → 3.54 %.
- Reliability (pooled good 4 · bad 5): false alarm 0.89 % · detection 47.17 % ·
  accuracy 73.14 % · PPV 98.15 % · savings 3.54 % (ACDGLRS 0.72 / 42.72 / 71.00 /
  98.34 / 3.03).
- Drift sweep: σ0.30 **2.06** (identical to ACDGLRS/ACDGC) · σ0.45 2.95 · σ0.60 3.17.
  Burst λ=0.30: **2.69** (= ACDGLRS) · λ=0.45 1.98. Ramp p_end 8 %: **79.77**
  (73.54 → +6.23) · 6 % 28.47 (25.54) · 12 % 98.47 (96.47) · 4 % 0.90.

## 4. Acceptance diagnostics (base → adaptive, stream %, by look 2..7)

| scenario | base | adaptive | base look 6/7 | adaptive look 6/7 | look-7 bucket 0.5/1.0/1.5/2.0 % |
|---|---|---|---|---|---|
| B1 | 97.69 | **98.78** | 83.8 / 83.5 | **94.5 / 96.0** | 97.6 / 2.4 / 0.0 / 0.0 |
| B4 | 87.17 | **96.71** | 51.5 / 79.5 | 59.2 / **95.3** | 97.6 / 2.4 / 0.0 / 0.0 |
| B2 | 88.26 | 93.44 | 57.1 / 39.9 | 75.1 / 69.1 | 95.2 / 4.8 / 0.0 / 0.0 |
| G2 | 11.67 | 14.94 | 2.5 / 1.7 | 4.9 / 4.0 | 0.6 / 38.4 / 53.0 / 8.0 |
| G3 | 18.37 | **14.58** | 1.6 / 0.2 | 4.2 / 0.6 | 1.1 / 28.6 / 46.6 / 23.7 |
| G0 | 7.19 | 7.63 | 1.2 / 1.3 | 1.6 / 1.7 | 99.0 / 1.0 / 0.0 / 0.0 |

Median `bg_rate` at look 7: B1/B4/B2 0.52 % · G2 1.31 % · G3 1.44 % · G1 1.96 %.
The adaptive grid lifts B1/B4 acceptance at looks 6~7 while *lowering* burst
acceptance (G3 18.37 → 14.58 %).

## 5. Operating-point sweeps (G1 · G2 · G3 · B1 · B4 · S30 · S45)

- scope: none 90.32/73.42 → bg 91.54/75.08 → own 90.42/73.90 → bg+own 91.68/75.63
  → all (with level) 91.68/75.63 (level adaptation is inert); S30 2.06 throughout.
- scheme: nearest_log 91.68/75.63 · ceil 91.40/75.14 · floor 91.68/75.63.
- own_q (adaptive q0.99): q50 83.76 → q75 90.12 → q90 94.73 → q95 **95.15** →
  q99 95.38 → none 95.41 (G3 3.55 % fails); accepted G3 0.20 → 64.50 %.
- bg_q (adaptive): q50 83.57 → q75 85.38 → q90 88.97 → q95 91.68 → q99 **95.15** →
  none (G2 4.44 % fails, B1 96.61); q0.99 is the last passing point; accepted G2
  2.53 → 24.04 %.
- adapt_from 2..6: identical 95.15/79.78/2.39 — thresholds only actually separate
  at looks 6~7; accepted G3 14.58 → 22.67 %.
- early-look relaxation (no adapt): none/q95/q90 all B1 90.32 · B4 73.42 · G2 1.92
  · G3 0.74 — identical detection while G2 acceptance 11.66 → 17.61 → 23.33 %
  and G3 18.36 → 21.85 → 28.79 %.

## Files

- `bg_rate_adaptive.py` — rate-grid calibration (`build_rate_calibration`),
  bucket lookup (`bucket_index`, `rate_threshold_arrays`), adaptive acceptance
  (`level_accept_arrays`), the `_evaluate_rate` evaluator, diagnostics
  (`rate_profile`), sweeps (`run_rate_sweeps`), `run(reps, only)`.
  Rules from #18~#32 → day29~day32 modules.
- `gate33.py` — days 18~32's eight criteria × nine rules, text/JSON reports, plus
  28 numeric contracts (exit 0 only if all contracts hold).
- `tests/unit/test_bg_rate_adaptive.py` — 22 unit tests.

```
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only scn --json reports/wireless-day33/part_scn.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only prof --json reports/wireless-day33/part_prof.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only drift --json reports/wireless-day33/part_drift.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only burst,ramp --json reports/wireless-day33/part_burst_ramp.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_a --json reports/wireless-day33/part_sw_a.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_b --json reports/wireless-day33/part_sw_b.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_c --json reports/wireless-day33/part_sw_c.json
# 일곱 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day33/gate33.py --from-json reports/wireless-day33/run.json \
    --json reports/wireless-day33/gate.json --txt reports/wireless-day33/gate-run.txt   # 41/72칸 · 0/9 GREEN · 계약 28/28
python3 experiments/wireless/day33/gate33.py --from-json reports/wireless-day33/run.json --method EB_X_ACDGLRS_AR
python3 -m pytest tests/unit/test_bg_rate_adaptive.py -q                                            # 22 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#34) question: the two red cells left are miss ramp 20.22 % and
savings 3.54 %. B4 is capped by the fixed OBF boundary (81.71 % under OBF alone)
and B1 just crossed under the 5 % line with a thin G2 margin (2.39 vs 2.5 %).
A level-relative boundary for accepted standouts, or a ramp-specific acceptance
before look 6, is the next thing to try.
