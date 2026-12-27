# Conditional drift guard (ramp-signature gate · column-wise exemption) and a mild-drift screen (wireless day 30)

Season 2, episode 15. Day 29 closed at **34/64 cells · 0/8 GREEN** with `EB_X_AC` (column-minimum
adaptive multiplier, 5/8) and left one open wall: **σ = 0.30 mild drift**. The only lever that
turned under it was the old #23 slope guard (`EB_X_ACG`, σ = 0.30 → 1.97 %), and the guard fired on
38.9 % of B4 ramp streams, cutting B4 detection from 63.08 % to 50.46 %. Day 30 makes that guard
**conditional**: a ramp signature switches it off, and the guard's screen moves from the 12-metric
median slope to a leave-max-out mean, so the boundary hardening stays on mild drift only. Same
fixed-seed Monte Carlo as #18~#29 (9 release-regression scenarios × 30,000 reps, seeds 20261223+;
synthetic streams, no bench measurements).

## 1. Ramp signature and the two gate modes

At look `i` (n ≥ 40) two "single column stands out" statistics are computed:

- `Z_max = max_{m: K_m≥1} z_m²` — the largest K-conditioned normal score (time clustering, #24) over
  the 12 metrics.
- `S_max = max_m s_m²` — the largest Cochran–Armitage slope score (#23).

Thresholds are empirical quantiles of the stable (θ = 2 %) ensemble per look: `zmax` q95 is 3.52
at look 2, 7.15 at look 5 (n = 189) and 7.97 at look 7 (n = 765); `q99` at look 7 is 11.36. Look 2
is a discrete tie (`q90 = q95 = q99 = 3.52`). Three gate modes on top of the old slope screen
(old q0.80 sticky):

| mode | rule | what it does | B4 % | S30 % |
|---|---|---|---|---|
| none (`EB_X_ACG`) | #29 | unconditional old guard | 50.46 | 1.97 |
| off (`EB_X_ACGR`) | **#30** | once `zmax > q95` at any look, the stream's guard is off for good | **57.19** | 2.59 |
| block (`EB_X_ACGH`) | #30 extra | the guard cannot latch on a look where the signature shows | 54.07 | 2.07 |
| col (`EB_X_ACGC_Q95`) | #30 extra | only the standout **column** is exempt; the other 11 columns keep the floor | **61.08** | 2.39 |

- The stream-level gate recovers B4 by +6.7 %p (50.46 → 57.19) but gives back the σ = 0.30
  protection (1.97 → 2.59): the signature also shows on G2 (41.4 % of streams) and G1 (15.0 %), so
  the guard is switched off on real drift streams too. It alone does not clear the 2.5 % line.
- The column-wise exemption is surgical: in B4 only the ramped metric is hot (3.06 % of column
  looks vs G0 1.60 %), so its boundary stays at the EB_X_AC level while the other 11 columns keep
  the guard. `col_q` sweep (screen excl q0.75): B4 61.16 → 60.18 → 58.93 → 57.69 %, S30 2.06 →
  1.95 → 1.82 → 1.74 % (col_q 0.95 → 0.99); without any column gate B4 falls to **48.59 %**
  (S30 1.59 %). Stream-gate sweep: `zmax` q0.90 / q0.95 / q0.99 → S30 3.22 / 2.59 / 2.12 %,
  B4 58.85 / 57.19 / 53.19 %; `slope_max` q0.95 → 2.70 / 57.20 %.

## 2. Mild-drift screen: leave-max-out mean slope (`excl`)

The old guard thresholds the **median** of the 12 slope scores `s_m²` at its stable q0.80. The
median is robust to one ramped metric but leaves power on the table for mild diffuse drift. Day 30
replaces it with the **mean of the 11 slope scores other than the maximum**,
`S_excl = mean_{m≠argmax} s_m²` (calibrated on the stable ensemble per look), combined with the
column gate above:

| screen (q0.75, col gate 0.95) | B4 % | B1 % | G2 % | S30 % | S45 % |
|---|---|---|---|---|---|
| old (median slope) | 60.77 | 79.20 | 1.50 | 1.91 | 2.87 |
| **excl (leave-max-out mean)** | **61.16** | **81.79** | 1.58 | 2.06 | 2.94 |
| mean (all 12) | 61.56 | 82.63 | 1.58 | 2.15 | 2.99 |

Screen-quantile sweep (excl, col gate 0.95): screen_q 0.70 → 0.90 gives S30 1.83 / 2.06 / 2.43 /
2.85 / 3.39 % and B4 60.62 / 61.16 / 61.63 / 62.06 / 62.53 % — the 2.5 % line is crossed between
q0.80 and q0.85, so q0.75 is the operating point (a 0.44 %p margin).

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.37 ✓ | 0.00 ✓ | 3.12 ✓ | 31.06 ✗ | 65.26 ✗ | 18.29 ✗ | 19.25 ✗ | 13.57 ✗ | 3/8 |
| KD15 | 1.53 ✓ | 0.00 ✓ | 4.62 ✓ | 29.29 ✗ | 81.63 ✗ | 23.78 ✗ | 51.09 ✗ | 28.39 ✓ | 4/8 |
| EB_X | 1.03 ✓ | 0.00 ✓ | 9.53 ✗ | 7.24 ✗ | 5.34 ✗ | 30.66 ✗ | 1.57 ✓ | 3.05 ✗ | 3/8 |
| *EB_X_DS (#23, standing)* | 0.38 ✓ | 0.00 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | **5/8** |
| *EB_X_AC (#29)* | 0.77 ✓ | 0.00 ✓ | 13.94 ✗ | 2.07 ✓ | 0.68 ✓ | 36.92 ✗ | 0.18 ✓ | 2.34 ✗ | **5/8** |
| EB_X_ACG (#29 old guard) | 0.31 ✓ | 0.00 ✓ | 19.82 ✗ | 1.43 ✓ | 0.61 ✓ | 49.54 ✗ | 0.18 ✓ | 2.13 ✗ | **5/8** |
| EB_X_ACGR (#30 stream gate) | 0.37 ✓ | 0.00 ✓ | 19.35 ✗ | 1.61 ✓ | 0.68 ✓ | 42.81 ✗ | 0.18 ✓ | 2.16 ✗ | **5/8** |
| **EB_X_ACDGC (#30, recommended)** | 0.22 ✓ | 0.00 ✓ | 18.21 ✗ | 1.58 ✓ | 0.65 ✓ | **38.84 ✗** | 0.18 ✓ | 2.25 ✗ | **5/8** |

- **Gate: 35/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 17/40), five 5/8 rules
  (`EB_X_DS`, `EB_X_AC`, `EB_X_ACG`, `EB_X_ACGR`, `EB_X_ACDGC`).
- **Drift sweep (2.0 % edge build, σ → FWER %)**:

| σ | EB_X_DS | EB_X_AC | EB_X_ACG | EB_X_ACGR | **EB_X_ACDGC** |
|---|---|---|---|---|---|
| 0.30 | 2.79 | 4.92 | 1.97 | 2.59 | **2.06** |
| 0.45 | 4.38 | 4.88 | 2.75 | 3.34 | 2.94 |
| 0.60 | 6.02 | 4.28 | 2.93 | 3.42 | 3.12 |

- **Burst sweep λ = 0.30**: EB_X_ACDGC 2.69 % (AC 3.11, ACG 2.40, DS 7.89). **Ramp sweep p_end 8 %**:
  EB_X_ACDGC 61.43 % (AC 63.32, ACG 51.41). **B1**: 81.79 % (ACG 80.18, AC 86.06). **G1/G2/G3**:
  0.22 / 1.58 / 0.65 %.
- **Reliability (pooled good 4 · bad 5, false alarm / detection / PPV / accuracy / savings)**:
  EB_X_AC 0.88 / 38.22 / 97.74 / 68.67 / 2.34; EB_X_ACG 0.59 / 33.98 / 98.30 / 66.70 / 2.13;
  EB_X_ACGR 0.67 / 35.52 / 98.16 / 67.43 / 2.16; **EB_X_ACDGC 0.61 / 36.66 / 98.36 / 68.02 /
  2.25**.
- **Guard diagnostics (looks 2..7, sticky rates)**: excl q0.75 screen fires on G0 21.7 %, G1 81.1 %,
  G2 88.5 %, G3 99.9 %, B1 24.1 %, B2 42.8 %, B4 45.9 %, B3 99.8 % of streams; ramp signature
  `zmax q95` seen on G0 5.0 %, G1 15.0 %, G2 41.4 %, G3 99.2 %, B4 53.1 %; column-hot (z² q95)
  cell rate G0 1.60 %, G1 3.95 %, G2 5.87 %, B4 3.06 %, G3 16.40 %.
- **Reading**: the old guard's cost on the ramp is a property of *where* it hardens, not of *whether*
  it fires — hardening all 12 columns when a diffuse screen is warm costs a single ramped metric its
  detection. Exempting the standout column (and only that column), plus a slightly more powerful
  leave-max-out screen, keeps the σ = 0.30 protection (2.06 % vs ACG 1.97 %) and gives B4 back
  (61.16 % vs 50.46 %, AC 63.08 %).

## Files

- `conditional_guard.py` — ramp-signature and screen statistics (`zmax_arrays`,
  `slope_max_arrays`, `slope_excl_arrays`, `slope_mean_arrays`, `col_stat_arrays`), calibration
  (`calibrate_gate`, `calibrate_screens`, `calibrate_col_gate`), flags (`gate_flag_arrays`,
  `screen_flag_arrays`, `col_gate_arrays`), `_evaluate_guard` (AC backbone `w_min` k = 2 +
  stream_max burst + conditional guard), sweeps (`run_guard_sweeps`, `run_drift_sweep`,
  `run_burst_sweep`, `run_ramp_sweep`), `guard_profile` and `run(reps, only)`.
  Rules from #18~#29 are delegated to `day29.adaptive_floor.evaluate_method`.
- `gate30.py` — days 18~29's eight criteria × eight rules, text/JSON reports, plus 26 numeric
  contracts (exit 0 only if all contracts hold).
- `tests/unit/test_conditional_guard.py` — 21 unit tests.

```
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only scn --json reports/wireless-day30/part_scn.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only prof,drift --json reports/wireless-day30/part_prof_drift.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only burst,ramp --json reports/wireless-day30/part_burst_ramp.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only sweep --json reports/wireless-day30/part_sweep.json
# 네 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day30/gate30.py --from-json reports/wireless-day30/run.json \
    --json reports/wireless-day30/gate.json --txt reports/wireless-day30/gate-run.txt   # 35/64 · 0/8 · 계약 26/26
python3 experiments/wireless/day30/gate30.py --from-json reports/wireless-day30/run.json --method EB_X_ACDGC
python3 -m pytest tests/unit/test_conditional_guard.py -q                                            # 21 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#31) question: the three red cells of the EB-X family (miss 급성, miss 점진,
savings) are untouched; the column gate is a per-look rule and the standout threshold is a stable
q95 of the pooled column distribution — a per-look adaptive threshold, or a level-based standout
statistic (acute regressions do not raise the time-clustering z²), is the next question.
