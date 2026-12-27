# Level-based standout statistic (leave-one-out level z) and a quiet-background boundary reset (wireless day 31)

Season 2, episode 16. Day 30 closed at **35/64 cells · 0/8 GREEN** with `EB_X_ACDGC`
(excl screen q0.75 + column-wise conditional guard on the time-clustering z² q0.95, 5/8)
and left one question: the column gate is built on time clustering, and an **acute**
regression (B1: one metric jumps to 5 % from the start) does not raise the conditional
linear-contrast z². Day 31 adds a **level-based standout statistic** as the second axis.
Same fixed-seed Monte Carlo as #18~#30 (9 release-regression scenarios × 30,000 reps,
seeds 20261223+; synthetic streams, no bench measurements).

## 1. Level standout statistic

At look `i` (n ≥ 40) for metric `m`:

- `m̃_m = median_{m'≠m} K_{m'}` — leave-one-out median of the other 11 columns' counts.
- `p̃_m = (m̃_m + 0.5) / (n + 1)` — smoothed reference rate (LV_SMOOTH = 0.5).
- `L_m = (K_m − n·p̃_m) / sqrt(n·p̃_m·(1 − p̃_m))` — signed level z (only high excursions count).

Thresholds are empirical quantiles of the **stream maximum** `max_m L_m` on the stable
(θ = 2 %) calibration ensemble, per look. `q99` is the operating point (a 1 % chance per
look that any column is level-hot under a stable null).

| look | n | q50 | q90 | q95 | q99 | q995 | q999 |
|---|---|---|---|---|---|---|---|
| 2 | 40 | 1.29 | 3.62 | 3.62 | 5.06 | 6.50 | 6.50 |
| 3 | 80 | 1.26 | 2.92 | 3.58 | 5.01 | 5.01 | 6.43 |
| 4 | 120 | 1.62 | 2.90 | 3.54 | 4.55 | 4.55 | 5.37 |
| 5 | 189 | 1.69 | 2.88 | 2.98 | 4.16 | 4.56 | 5.26 |
| 6 | 380 | 1.67 | 2.78 | 3.15 | 3.77 | 4.09 | 4.56 |
| 7 | 765 | 1.67 | 2.62 | 3.00 | 3.71 | 3.98 | 4.47 |

A level-hot column is accepted as a standout only when the **background is quiet**:

- background level: `m̃_m / n ≤ 1.0 %` — half of the acceptance threshold θ = 2.0 %;
- background time dispersion: `ℓ_yt = log φ_time^(−m) ≤` stable cell `q0.90`, where
  `φ_time^(−m) = (Σ_k X²_k − X²_m) / ((M − 1)·i)` is the pooled time dispersion of the
  other 11 columns;
- background cross dispersion: `ℓ_yc = log(max(log φ_cross^(−m), 1e−12)) ≤` stable cell
  `q0.90` (floor −27.63 = leave-one-out median 0).

| look | yt q50 | yt q90 | yt q95 | yc q90 | yc q95 |
|---|---|---|---|---|---|
| 2 | −0.60 | −0.27 | −0.18 | −27.63 | −3.68 |
| 3 | −0.40 | −0.04 | 0.06 | −0.93 | −0.53 |
| 4 | −0.27 | 0.04 | 0.13 | −1.16 | −0.58 |
| 5 | −0.17 | 0.12 | 0.21 | −1.36 | −0.84 |
| 6 | −0.09 | 0.20 | 0.29 | −1.58 | −0.98 |
| 7 | −0.06 | 0.22 | 0.31 | −1.71 | −1.11 |

## 2. Two ways to use the accepted standout

- **guard (`EB_X_ACDGL`)** — add the accepted level-hot column to the column gate
  (`z² > q95` OR level-hot), so the guard floor `ρ_eb + 0.001` is not applied to it.
  B1 81.79 → 84.85 %, B4 61.16 → 62.70 %, G2 1.58 → 1.61 %, G3 0.65 → 0.67 %.
- **reset (`EB_X_ACDGLR`, recommended)** — for the accepted standout column and at that
  look only, replace the boundary with the **fixed OBF boundary** `_HI_FIXED[i]` (ρ = 0):
  the EB-X overdispersion inflation, the adaptive multiplier and the guard floor are all
  undone for that one column. B1 → **88.55 %**, B4 → **71.15 %**.

Without the background gates the reset rule is `EB_X_ACDGLR_NG`: B1 96.88 % (equals OBF)
and B4 81.71 %, but G2 explodes to 30.59 % and σ = 0.30 to 16.47 % — a single column
standing out on level is the *normal* case under drift (raw level-hot: G2 70.8 %,
G3 98.9 %, S30 …), so the quiet-background conditions are what make the axis usable
(accepted streams: B1 98.3 %, B4 87.6 %, G2 10.9 %, G3 66.2 %, G1 1.0 %).

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.37 ✓ | 0.00 ✓ | 3.12 ✓ | 31.06 ✗ | 65.26 ✗ | 18.29 ✗ | 19.25 ✗ | 13.57 ✗ | 3/8 |
| KD15 | 1.53 ✓ | 0.00 ✓ | 4.62 ✓ | 29.29 ✗ | 81.63 ✗ | 23.78 ✗ | 51.09 ✗ | 28.39 ✓ | 4/8 |
| EB_X | 1.03 ✓ | 0.00 ✓ | 9.53 ✗ | 7.24 ✗ | 5.34 ✗ | 30.66 ✗ | 1.57 ✓ | 3.05 ✗ | 3/8 |
| *EB_X_DS (#23, standing)* | 0.38 ✓ | 0.00 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | **5/8** |
| *EB_X_AC (#29)* | 0.77 ✓ | 0.00 ✓ | 13.94 ✗ | 2.07 ✓ | 0.68 ✓ | 36.92 ✗ | 0.18 ✓ | 2.34 ✗ | **5/8** |
| EB_X_ACG (#29 old guard) | 0.31 ✓ | 0.00 ✓ | 19.82 ✗ | 1.43 ✓ | 0.61 ✓ | 49.54 ✗ | 0.18 ✓ | 2.13 ✗ | **5/8** |
| *EB_X_ACDGC (#30)* | 0.22 ✓ | 0.00 ✓ | 18.21 ✗ | 1.58 ✓ | 0.65 ✓ | 38.84 ✗ | 0.18 ✓ | 2.25 ✗ | **5/8** |
| **EB_X_ACDGLR (#31, recommended)** | 0.22 ✓ | 0.00 ✓ | 11.45 ✗ | 1.79 ✓ | 2.12 ✓ | 28.85 ✗ | 0.82 ✓ | 3.08 ✗ | **5/8** |

- **Gate: 35/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 17/40), five 5/8 rules
  (`EB_X_DS`, `EB_X_AC`, `EB_X_ACG`, `EB_X_ACDGC`, `EB_X_ACDGLR`); 23 numeric contracts all green.
- `EB_X_ACDGLR` lifts the two red detection cells that a level axis can reach — B1
  +6.76 %p (81.79 → 88.55), B4 +9.99 %p (61.16 → 71.15) — at a cost of G2 +0.21 %p and
  G3 +1.47 %p (both still ≤ 2.5 %). Neither reaches its threshold yet (miss acute ≤ 5 %,
  miss ramp ≤ 10 %), so the score stays 5/8.
- Reliability (pooled good 4 · bad 5): EB_X_ACDGLR false alarm 1.03 % · detection 41.57 % ·
  accuracy 70.27 % · PPV 97.58 % · savings 3.08 % (ACDGC 0.61 / 36.66 / 68.02 / 98.36 / 2.25).
- Drift sweep (2.0 % edge build, σ → FWER %): σ0.30 2.06 (same as ACDGC), σ0.45 2.94,
  σ0.60 3.13. Burst sweep λ = 0.30: 2.77 (ACDGC 2.69). Ramp sweep p_end 8 %: 71.43
  (ACDGC 61.43), 6 %: 24.09 (16.29).

## 4. Operating-point sweeps (G1 · G2 · B1 · B4 · S30 · S45)

| quiet quantile | G2 | B1 | B4 | S30 |
|---|---|---|---|---|
| q0.50 | 1.64 | 84.77 | 66.11 | 2.06 |
| q0.75 | 1.68 | 85.95 | 67.47 | 2.06 |
| **q0.90** | **1.79** | **88.55** | **71.15** | **2.06** |
| q0.95 | 1.94 | 90.64 | 74.03 | 2.06 |
| q0.99 | 2.33 | 94.18 | 78.47 | 2.06 |
| no quiet | 4.67 | 96.88 | 81.71 | 2.06 |

- Background-level sweep: G2 1.58 (0.75 %) → 1.79 (1.00 %) → 2.61 (1.25 %, first failure)
  → 3.70 (1.50 %) → 4.39 (no bg, S30 6.89 %). 0.75 % buys a little margin at no detection
  cost (B1 88.42 / B4 71.08); 1.00 % = θ/2 is the operating point.
- Level-quantile sweep q0.90 → q0.999: identical at every point (B1 88.55 · B4 71.15 ·
  G2 1.79) — once accepted, the quiet-background condition, not the level threshold,
  decides which columns fire.
- Mode: guard 84.85 / 62.70 < reset 88.55 / 71.15 (B1 / B4); reset without gates
  G2 30.59 · S30 16.47.

| accepted level-hot streams (any look, %) | raw | accepted | by look 2..7 |
|---|---|---|---|
| G0 | 8.1 | 7.2 | 0.0 0.1 2.4 3.9 1.1 1.2 |
| G1 | 3.3 | 1.0 | 0.5 0.3 0.2 0.0 0.0 0.0 |
| G2 | 70.8 | 10.9 | 1.5 3.4 4.4 1.3 1.9 1.1 |
| G3 | 98.9 | 66.2 | 24.6 36.0 37.9 14.2 2.7 0.2 |
| B1 | 100.0 | 98.3 | 4.9 33.1 63.2 81.7 79.8 78.0 |
| B3 | 100.0 | 66.5 | 27.9 41.1 35.0 9.7 1.5 0.1 |
| B4 | 100.0 | 87.6 | 0.0 0.1 4.6 9.7 46.8 78.2 |

## Files

- `level_standout.py` — level standout statistic (`other_median`, `level_stat_arrays`,
  `calibrate_level`, `calibrate_bg`, `level_accept_arrays`), the `_evaluate_level`
  evaluator (EB_X_ACDGC backbone + guard / reset mode), sweeps (`run_level_sweeps`,
  `run_drift_sweep`, `run_burst_sweep`, `run_ramp_sweep`), `level_profile`, `run(reps, only)`.
  Rules from #18~#29 are delegated to `day29.adaptive_floor.evaluate_method`; #30 rules go
  to `day30.conditional_guard._evaluate_guard`.
- `gate31.py` — days 18~30's eight criteria × eight rules, text/JSON reports, plus 23
  numeric contracts (exit 0 only if all contracts hold).
- `tests/unit/test_level_standout.py` — 22 unit tests.

```
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only scn --json reports/wireless-day31/part_scn.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only prof,drift --json reports/wireless-day31/part_prof_drift.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only burst,ramp --json reports/wireless-day31/part_burst_ramp.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only sweep --json reports/wireless-day31/part_sweep.json
# 네 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day31/gate31.py --from-json reports/wireless-day31/run.json \
    --json reports/wireless-day31/gate.json --txt reports/wireless-day31/gate-run.txt   # 35/64 · 0/8 · 계약 23/23
python3 experiments/wireless/day31/gate31.py --from-json reports/wireless-day31/run.json --method EB_X_ACDGLR
python3 -m pytest tests/unit/test_level_standout.py -q                                            # 22 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#32) question: the level axis recovers B1/B4 but the three red cells
(miss acute ≤ 5 %, miss ramp ≤ 10 %, savings ≥ 20 %) still hold at 5/8. The level
threshold is almost inert on the operating point (q0.90~q0.999 give the same numbers) —
the quiet-background conditions are the real gate; tightening G3 (early looks 24.6–37.9 %
accepted under bursts) means making the time-dispersion guard look-aware at early looks,
or an adaptive per-look column threshold.
