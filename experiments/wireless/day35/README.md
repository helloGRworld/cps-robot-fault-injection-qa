# Median-robust background dispersion + early-look anchor (wireless day 35)

Season 2, episode 20. Day 34 closed at **7/8** (the first 7/8 of the series) with
`EB_X_ACDGLRS_AR_RA`: G1 0.22 · G0 0.23 · G2 2.44 (margin 0.06 %p) · G3 1.12 ·
B1 98.51 · B4 94.93 · B3 misattribution 0.29 · savings **10.20 ✗**, and **B5
(three acute 5 % regressed columns) at 4.17 %**. Day 35 takes three tasks from
that README: (1) a **median-based robust background dispersion** to see B5;
(2) an **early-look anchor** to raise savings; (3) defend the thin **G2 margin**
and report whether 8/8 is reachable.

Same fixed-seed Monte Carlo as #18~#34 (9 release-regression scenarios × 30,000
reps, seeds 20261223+; synthetic streams, no bench measurements).

## 1. What poisons B5 — and why the median

Level-standout acceptance (#31, #33, #34) needs four conditions: raw z above the
grid level threshold, **background time dispersion** `yt` ≤ quiet threshold,
**background cross dispersion** `yc` ≤ quiet threshold, background level ≤ 1.0 %
(#33/#34), own time dispersion ≤ own threshold.

- `yt` and `yc` are #22 statistics. `yt` pools the other 11 columns' Pearson X²
  (`phi_time_excl`), `yc` is the **trim=1 trimmed mean** over the other 11 columns
  (`cross_dispersion_excl`). With three regressed columns, a regressed candidate
  leaves **two** regressed columns in "the other 11": trim=1 drops only one.
- Measured in B5 at look 6 (n=380, 30k stream pool, #34 thresholds): `yt` passes
  99.3 %, `own` 96.1 %, `bg` 97.9 %, **`yc` 0.2 %**. `yc` is the poison.

Day 35 replaces the two background dispersion statistics with **medians over the
other 11 columns** (`median_excluding`, M=12 → the 6th of the remaining 11):

- `yt_med` = median of per-column φ_j = X²_j / i (log);
- `yc_med` = median of cross z²_j around the other-median rate (log).

Thresholds are re-calibrated on the same 4 rate grids (0.5/1.0/1.5/2.0 %, 8,000
i.i.d. streams each, seed 20261290) at q99 (`build_robust_calibration`). The
median ignores the two other regressed columns: in B5 at look 6 the `yc_med`
pass rate is **92.7 %** (bad columns) instead of 0.2 %.

## 2. The rule — `EB_X_ACDGLRS_AR_RA_RM` (recommended)

- #34 RA backbone unchanged (EB-X ρ_x, rate-anchored OBF boundary tables, anchor
  gate 0.6 %, anchor ρ_x, look 2 start).
- level acceptance uses `yt_med` · `yc_med` (grid q99) instead of `yt` · `yc`.
- **background level threshold 1.0 % → 0.75 %** (`rm_bg_level`). The median alone
  raises G2 to 3.65 % (BG100, red): under drift the median throws away too much
  of the upper half. Cutting the level-accept background gate to 0.75 % keeps
  drift streams out of level acceptance: G2 1.75 %, B5 89.50 %.

## 3. Early-look anchor — `EB_X_ACDGLRS_AR_RA_RM_EA` (candidate)

- The #34 anchor table at 0.5 % is OBF: `[8, 9, 11, 13, 13, 12, 11, 11]`
  (looks 0..7). Its early spending is ~0 — look 2 boundary 11/40 is unreachable.
- Day 35 builds the same β-binomial boundary table at 0.5 % with **other spending
  curves**: Lan–DeMets **Pocock** `[3, 4, 4, 5, 5, 6, 9, 12]`, Kim–DeMets 1.5
  `[4, 4, 5, 5, 6, 7, 9, 12]`, Kim–DeMets 2.0 `[4, 5, 5, 6, 6, 7, 9, 11]`.
- EA takes `min(anchor, pocock)` for looks 2..6 when an accepted column has
  background ≤ 0.6 % **and was also accepted as a level standout at the previous
  look** (`early_need_prev`). Without persistence G2 4.89 / G3 7.25 (6/8).

## 4. Results (30,000 reps, seeds 20261223+)

| rule | G1 α edge | G0 α norm | G2 α drift | G3 α burst | B1 miss 급성 | B4 miss 점진 | B3 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| *EB_X_ACDGLRS_AR_RA (#34, standing)* | 0.22 ✓ | 0.23 ✓ | 2.44 ✓ | 1.12 ✓ | 1.49 ✓ | 5.07 ✓ | 0.29 ✓ | 10.20 ✗ | **7/8** |
| **EB_X_ACDGLRS_AR_RA_RM (#35, recommended)** | 0.22 ✓ | 0.23 ✓ | **1.75 ✓** | 1.17 ✓ | 1.37 ✓ | 4.72 ✓ | 0.33 ✓ | 12.34 ✗ | **7/8** |
| EB_X_ACDGLRS_AR_RA_RM_EA (#35, early anchor) | 0.25 ✓ | 0.35 ✓ | 2.53 (표시 2.5) | 2.22 ✓ | 1.23 ✓ | 4.79 ✓ | 0.75 ✓ | **18.23 ✗** | **7/8** |

- **Gate: 12 rules · 62/96 cells · 0/12 GREEN** · 7/8 three (RA, RM, RM_EA) ·
  6/8 one (AR) · 5/8 five (DS, AC, ACDGC, ACDGLR, ACDGLRS); i.i.d. 30/36 ·
  non-stationary 32/60; **16 numeric contracts all green**.
- vs #34 RA: **B5 4.17 → 89.50 % (+85.33 %p)**, mean run 741.3 → 593.8 ·
  B1 98.51 → 98.63 (miss 1.49 → 1.37) · B4 94.93 → 95.28 (miss 5.07 → 4.72) ·
  G2 2.44 → **1.75 (margin 0.06 → 0.75 %p)** · G3 1.12 → 1.17 ·
  B3 misattribution 0.29 → 0.33 · savings 10.20 → 12.34 · B2 75.64 → 77.77.
- Reliability (pooled good 4 · bad 5): false alarm 1.00 → 0.84 %, detection
  55.45 → 73.14 %, accuracy 77.22 → 86.15 %, PPV 98.22 → 98.86 %, savings
  10.20 → 12.34.
- EA: savings 12.34 → **18.23 % (+5.89 %p)**, B1 mean run 426.8 → 322.7 ·
  B5 593.8 → 461.7, B2 519.5 → 423.9, B3 745.2 → 688.9; G2 2.53 (raw, rounds to
  the 2.5 line under the gate's 1-decimal display), G3 2.22, B3 12.27.
- Drift sweep unchanged: σ0.30 **2.06** (#34 2.06) · σ0.60 3.14 (3.17).
  Burst sweep unchanged: λ=0.30 **2.69** (2.69). Ramp detection: 2 % 11.78 ·
  4 % 66.38 · 8 % **95.38** (#34 95.00) · 12 % 99.06 (98.70).

## 5. Variants (reference rows, not counted)

| variant | what changes | G2 | G3 | B5 | savings | score |
|---|---|---|---|---|---|---|
| RM_BG100 | background level 1.0 % (#34) | **3.65 ✗** | 2.43 | 96.15 | 13.54 | 6/8 |
| RM_YC | median cross only (time pooled) | 1.76 | 0.98 | 89.41 | 12.26 | 7/8 |
| RM_TRIM2 | cross dispersion trimmed mean trim=2 | 1.71 | 0.95 | 85.68 | 12.13 | 7/8 |
| RM_Q95 | robust quantile q95 | 1.70 | 1.06 | 76.46 | 11.98 | 7/8 |
| RM_Q995 | robust quantile q995 | 1.77 | 1.22 | 92.79 | 12.43 | 7/8 |
| RM_EA_NOPERSIST | early anchor without persistence | **4.89 ✗** | **7.25 ✗** | 93.06 | **25.14** | 6/8 |
| RM_EA_U4 | early anchor looks 2..4 | 2.48 | 2.18 | 91.38 | 17.26 | 7/8 |
| RM_EA_KD15 | early curve Kim–DeMets 1.5 | 2.35 | 1.78 | 91.29 | 17.60 | 7/8 |
| RM_EA_KD2 | early curve Kim–DeMets 2.0 | 2.23 | 1.68 | 91.17 | 17.28 | 7/8 |

## 6. Operating-point sweeps (G1 · G2 · G3 · B1 · B4 · B5 · S30 · S45)

- robust scope: off → B5 3.99 · trim2 85.68 · yc 89.41 · **both 89.50**
  (G2 1.68 / 1.71 / 1.76 / 1.75).
- background level: 0.50 % → B1 91.03 · B4 78.58 · B5 23.38 (too tight) ·
  **0.75 % → 98.63 / 95.28 / 89.50 · G2 1.75** · 1.00 % → G2 3.65 (red).
- robust quantile: q90 → B5 69.21 · q95 76.46 · **q99 89.50** · q995 92.79
  (G2 1.68 / 1.70 / 1.75 / 1.77).
- early curve: poc G2 2.53 · G3 2.22 · KD1.5 2.35 / 1.78 · KD2 2.23 / 1.68
  (B1 early 64.2 % · B5 early 91.4 % in all).
- early until: 3 → G2 2.12 · G3 1.27 · early B1 7.8 % · 4 → 2.48 / 2.18 /
  30.7 % · 5 → 2.52 / 2.22 / 41.9 % · **6 → 2.53 / 2.22 / 64.2 %**.
- early gate: persist on → G2 2.53 · G3 2.22 · G2 early 1.3 % · **persist off →
  G2 4.89 · G3 7.25 · G2 early 11.3 % · B1 early 94.5 %**.

## 7. Diagnostics (recommended EA rule, stream %, by look 2..7)

| scenario | raw standout | accepted | anchor | early anchor | stopped 3/4/5/6/7 |
|---|---|---|---|---|---|
| G0 | 2.6 | 2.4 | 2.4 | 0.2 | 0.0 / 0.1 / 0.0 / 0.0 / 0.2 |
| G2 | 70.9 | 11.6 | 11.3 | 1.3 | 0.4 / 0.4 / 0.1 / 0.4 / 1.3 |
| G3 | 98.7 | 23.0 | 22.8 | 2.6 | 0.2 / 1.1 / 0.3 / 0.4 / 0.2 |
| B1 | 100.0 | 98.0 | 96.8 | 64.2 | 7.6 / 23.9 / 23.4 / 73.8 / 91.6 |
| B4 | 100.0 | 95.8 | 88.3 | 3.2 | 0.0 / 0.2 / 0.1 / 18.3 / 94.2 |
| B5 | 100.0 | 97.0 | 93.1 | 65.1 | 13.5 / 19.3 / 1.9 / 36.3 / 80.4 |

B5 early-anchor by look: 3 = 15.3 %, 4 = 24.9 %, 6 = 45.5 %. background
median at look 7: B5 0.52 %, G2 1.31 %, G3 1.44 %.

## Files

- `robust_early.py` — `median_excluding`, `robust_dispersion_arrays` (`yt_med`,
  `yc_med`, `yc_t2`), `build_robust_calibration`, `early_table` /
  `build_early_tables` (Pocock / KD1.5 / KD2 at 0.5 %), `level_accept_arrays`,
  `evaluate_method` / `_evaluate_robust`, `robust_profile`, sweeps, `run(reps, only)`.
- `gate35.py` — the eight criteria × twelve rules (days 18~34 delegated),
  text/JSON reports, 16 numeric contracts (exit 0 only if all hold).
- `tests/unit/test_robust_early.py` — 24 unit tests.

```
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only scn --json reports/wireless-day35/part_scn.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only prof,drift --json reports/wireless-day35/part_prof_drift.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only burst,ramp --json reports/wireless-day35/part_burst_ramp.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_a --json reports/wireless-day35/part_sw_a.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_b --json reports/wireless-day35/part_sw_b.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_c --json reports/wireless-day35/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day35/gate35.py --from-json reports/wireless-day35/run.json \
    --json reports/wireless-day35/gate.json --txt reports/wireless-day35/gate-run.txt   # 62/96칸 · 0/12 GREEN · 계약 16/16
python3 experiments/wireless/day35/gate35.py --from-json reports/wireless-day35/run.json --method EB_X_ACDGLRS_AR_RA_RM
python3 -m pytest tests/unit/test_robust_early.py -q                                    # 24 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#36) question: 8/8 is still short by the savings line (18.23 % with
the early anchor, 12.34 % without). The early anchor is what moves mean runs
(B1 426.8 → 322.7), but the Pocock look-3/4 boundaries spend against G2 (2.53)
and G3 (2.22). KD2 early (G2 2.23 · G3 1.68 · savings 17.28) or look ≤3 early
(G2 2.12 · G3 1.27) is the safe end of the same frontier — the next thing to try
is a savings lever that does not spend early alpha, e.g. a stopping rule on the
late looks or an anchor for the B4 ramp that starts at look 5.
