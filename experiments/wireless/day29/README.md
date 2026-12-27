# Adaptive multiplier (column-minimum weight · drift posterior) and per-metric burst switch (wireless day 29)

Season 2, episode 14. Day 28 closed with **31/64 cells · 0/8 GREEN**: the leave-one-out
drift map floor `EB_X_LG2` (fixed multiplier 2, `ρ̃_j ← max(ρ̃_j, 2·ρ20·w_j)`) crossed the
2.5 % α-drift line at 2.18 % while keeping B1 85.00 % / B4 63.07 % (5/8, same cell count
as the standing `EB_X_DS`). Day 28's README left two directions: make the multiplier itself
**stream-adaptive** (from the drift posterior `P_D` or the per-look spread of `S^(−j)`), and
**formalise the per-metric burst switch** (`EB_X_LG2R` kept B3 11.46 % at G3 2.12 %). Day 29
does both, on the same fixed-seed Monte Carlo (9 release-regression scenarios × 30,000 reps,
seeds 20261223+; synthetic streams, no bench measurements).

## 1. Column-minimum adaptive multiplier (`EB_X_AC`)

At each look `i`, the 12 sticky map weights `w_j` (looks 2..7 max, day-28 leave-one-out map)
are reduced to their **weakest column** `w_min = min_j w_j`, accumulated over looks as a max,
and the multiplier becomes `mul_s = 1 + k·w_min` (k = 2 → 1×..3×):

```
w_min  = min_j w_acc_j                 (sticky: max over looks 2..7)
mul_s  = 1 + k · w_min                 (k = 2.0 → 1..3)
ρ̃_j   ← max(ρ̃_j, mul_s · ρ20 · w_j)    (same boundary table hi(ρ) as #18~#28)
```

A single-metric regression leaves the culprit's own column low (its `S^(−j)` excludes itself),
so `w_min ≈ 0` and the multiplier stays near 1 — the tight boundary is kept. When many metrics
rise together (drift, burst) every column is high, `w_min ≈ 1`, and the multiplier reaches 3.
The table below shows the 30,000-rep grid (good scenarios: block rate; bad: detection %).

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| EB_X_DS (#23, standing) | 0.38 ✓ | 0.0 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | 5/8 |
| EB_X_LG2 (#28, fixed ×2) | 0.77 ✓ | 0.0 ✓ | 15.00 ✗ | 2.18 ✓ | 0.84 ✓ | 36.93 ✗ | 0.19 ✓ | 2.29 ✗ | 5/8 |
| **EB_X_AC (#29, w_min ×k2)** | 0.77 ✓ | 0.0 ✓ | **13.94 ✗** | **2.07 ✓** | **0.68 ✓** | **36.92 ✗** | 0.18 ✓ | 2.34 ✗ | **5/8** |
| **EB_X_AM (#29, P_D ×k2)** | 0.86 ✓ | 0.0 ✓ | 15.48 ✗ | 2.14 ✓ | 0.81 ✓ | 36.32 ✗ | 0.19 ✓ | 2.29 ✗ | 5/8 |
| **EB_X_ACM (#29, w_min + metric switch)** | 0.77 ✓ | 0.0 ✓ | 13.86 ✗ | 2.14 ✓ | 1.54 ✓ | 36.85 ✗ | 0.25 ✓ | 2.37 ✗ | **5/8** |

- **`EB_X_AC` beats `EB_X_LG2` on every measured axis**: α drift 2.18 → **2.07 %**, α burst
  0.84 → **0.68 %**, B1 85.00 → **86.06 %**, B4 63.07 → 63.08 % (equal), pooled false alarm
  0.95 → **0.88 %**, pooled detection 38.11 → **38.22 %**, PPV 97.57 → **97.74 %**, accuracy
  68.58 → **68.67 %**, savings 2.29 → **2.34 %**.
- **Multiplier sweep (w_min, k = 0.5 → 3.0)**: G2 2.92 → 2.52 → 2.28 → **2.07** → 1.97 → 1.86 %,
  G3 1.17 → 0.62 %, B1 87.46 → 85.44 %, B4 65.27 → 62.07 % — all three monotone. k = 1.0 sits
  at 2.52 % (just outside the line), k = 1.5 is the first crossing (2.28 %) and k = 2.0 is the
  operating point.
- **Mean multiplier by scenario**: G0 1.26 · G1 1.71 · G2 2.25 · G3 2.99 · B1 1.31 · B2 1.65 ·
  B3 2.99 · B4 1.59. The map weight is asymmetric in the same way as day 28: regressed-metric w
  at look 5 is 0.195 / 0.224 / 0.194 vs the other metrics 0.259 / 0.343 / 0.230 (B1/B2/B4).

## 2. Drift-posterior adaptive multiplier (`EB_X_AM`)

`P_D` is the cross-dispersion-only drift posterior from #27 (`fit_cross_pd`, prior 0.15),
used **per look, not accumulated**: `mul_s = 1 + k·P_D(i)` (k = 2). Early-look `P_D` is high
even under the null (look 2: G0 0.93) where `w_j ≈ 0` so the floor is still ≈ 0; by look 7 it
separates — mean `P_D` **0.069 (G0) · 0.048 (G1) · 0.834 (G2) · 0.211 (B1) · 0.209 (B4)**.

- `EB_X_AM` reaches α drift 2.14 % (LG2 2.18), α burst 0.81 %, B4 63.68 % — but its mean
  multiplier is 2.67 on G2 and 1.42 on B1 vs 1.31 for AC, so B1 falls to 84.52 % and pooled
  detection to 37.63 % (LG2 38.11, AC 38.22). The posterior leans on **drift**, not on the
  single-metric case, which is where AC's column minimum is sharper.
- k sweep (pd): G2 2.79 → 2.44 → 2.25 → 2.14 → 2.07 → 2.03 %, B1 86.85 → 83.61 %,
  B4 65.28 → 63.11 % — monotone, and at the same k = 2.0 AM has both lower G2 and lower B1
  than AC (2.14 vs 2.07, 84.52 vs 86.06).

## 3. Per-metric burst switch (`EB_X_ACM`, `EB_X_ACR`, `EB_X_LG2M`)

Day 28's burst switch replaced the stream-level boundary (any burst flag → `max` with the stream
ρ20 boundary), which pressed G3 to 0.87 % but sold B3 (regression + burst) detection to 2.15 %.
Day 29 switches **per column**: when the burst pre-filter fires for metric j, only that column's
threshold is swapped to the stream-level ρ20 boundary (`hi_j ← hi_full`).

| rule | switch | G2 | G3 | B3 | B3 wrong-reason | pooled FA / det | score |
|---|---|---|---|---|---|---|---|
| EB_X_AC | stream max (none) | 2.07 % | 0.68 % | 1.13 % | 0.18 % | 0.88 / 38.22 % | 5/8 |
| **EB_X_ACM** | **metric replace** | 2.14 % | 1.54 % | **3.14 %** | 0.25 % | 1.11 / **38.70 %** | 5/8 |
| EB_X_ACR | stream replace | 2.32 % | 2.11 % | **11.39 %** | 0.27 % | 1.31 / **40.60 %** | 5/8 |
| EB_X_LG2M | metric replace (fixed ×2) | 2.22 % | 1.61 % | 3.89 % | 0.25 % | 1.15 / 38.51 % | 5/8 |
| EB_X_LG2R (#28 extra) | stream replace (fixed ×2) | 2.38 % | 2.12 % | 11.46 % | 0.27 % | 1.32 / 40.24 % | 5/8 |

- The per-metric replace recovers B3 from 1.13 % to 3.14 % for +0.86 %p of G3 and +0.23 %p of
  pooled false alarm. Stream replace recovers B3 to 11.39 % and pooled detection to 40.60 %
  (the highest of any 5/8 rule) but G3 rises to 2.11 % — still inside 2.5 % with a thin margin,
  and the burst sweep λ = 0.30 shows it (EB_X_ACR-like behaviour at λ = 0.30: ACM 7.84 % vs
  AC 3.11 %).

## 4. The mild-drift wall (σ = 0.30) and the old slope guard

Neither adaptive multiplier fixes day 28's σ = 0.30 weakness: at σ = 0.30 the map weights are
themselves low, so the multiplier never turns on.

| sweep | EB_X_DS | EB_X_AC | EB_X_ACM | EB_X_AM | EB_X_ACG (guard) |
|---|---|---|---|---|---|
| drift σ=0.30 | **2.79 %** | 4.92 % | 4.95 % | 5.41 % | **1.97 %** |
| drift σ=0.60 | 6.02 % | 4.28 % | 4.43 % | 4.12 % | 2.93 % |
| burst λ=0.30 | 7.89 % | **3.11 %** | 7.84 % | 5.02 % | — |
| burst λ=0.45 | 13.84 % | **2.11 %** | 11.44 % | 3.75 % | — |
| ramp p_end 8 % | 53.95 % | **63.32 %** | 63.40 % | 63.79 % | — |

- Combining the adaptive floor with #23's old slope guard (`EB_X_ACG`: sticky q = 0.80 guard
  raises the boundary to ρ20 + 0.001) does beat the standing rule at σ = 0.30 (1.97 % vs 2.79 %)
  and pulls G2 to 1.43 %, but the guard also fires on **38.9 %** of B4 ramp streams, and B4
  collapses 63.08 → **50.46 %** (pooled detection 33.98 %). `EB_X_LG2G` (1.50 % / B4 50.38)
  and `EB_X_AMG` (1.31 % / B4 50.51) show the same trade: the guard buys mild drift with ramp
  detection.

## 5. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.37 ✓ | 0.0 ✓ | 3.12 ✓ | 31.06 ✗ | 65.26 ✗ | 18.29 ✗ | 19.25 ✗ | 13.57 ✗ | 3/8 |
| KD15 | 1.53 ✓ | 0.0 ✓ | 4.62 ✓ | 29.29 ✗ | 81.63 ✗ | 23.78 ✗ | 51.09 ✗ | 28.39 ✓ | 4/8 |
| EB_OBF | 0.77 ✓ | 0.0 ✓ | 16.94 ✗ | 2.92 ✗ | 2.09 ✓ | 39.43 ✗ | 0.13 ✓ | 1.99 ✗ | 4/8 |
| EB_X | 1.03 ✓ | 0.0 ✓ | 9.53 ✗ | 7.24 ✗ | 5.34 ✗ | 30.66 ✗ | 1.57 ✓ | 3.05 ✗ | 3/8 |
| *EB_X_DS (#23, standing)* | 0.38 ✓ | 0.0 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | **5/8** |
| **EB_X_AM (#29)** | 0.86 ✓ | 0.0 ✓ | 15.48 ✗ | 2.14 ✓ | 0.81 ✓ | 36.32 ✗ | 0.19 ✓ | 2.29 ✗ | **5/8** |
| **EB_X_AC (#29, recommended)** | 0.77 ✓ | 0.0 ✓ | 13.94 ✗ | 2.07 ✓ | 0.68 ✓ | 36.92 ✗ | 0.18 ✓ | 2.34 ✗ | **5/8** |
| **EB_X_ACM (#29)** | 0.77 ✓ | 0.0 ✓ | 13.86 ✗ | 2.14 ✓ | 1.54 ✓ | 36.85 ✗ | 0.25 ✓ | 2.37 ✗ | **5/8** |

- **Gate: 34/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 16/40) — up from 31/64 in
  day 28, now with **four** 5/8 rules (`EB_X_DS`, `EB_X_AM`, `EB_X_AC`, `EB_X_ACM`).
- Extra rows: `EB_X_AM1` 5/8 (G2 2.44) · `EB_X_AM3` 5/8 (G2 2.03, B1 83.61) · `EB_X_AMR` 5/8
  (B3 11.37, G3 2.12) · `EB_X_AC1` 5/8 by rounding (G2 2.52) · `EB_X_AC3` 5/8 (G2 1.86, B1
  85.44) · `EB_X_ACR` 5/8 (B3 11.39, det 40.60) · `EB_X_LG2` 5/8 (G2 2.18, B1 85.00) ·
  `EB_X_LG2R` 5/8 (B3 11.46, det 40.24) · `EB_X_LG2M` 5/8 (B3 3.89) · `EB_X_ACG` 5/8 (B4 50.46) ·
  `EB_X_LG2G` 5/8 (B4 50.38) · `EB_X_AMG` 5/8 (B4 50.51) · `EB_X_LG` 4/8 (G2 3.66) ·
  `EB_X_LU` 3/8 (G2 9.83) · `EB_X_CF` 4/8 · `EB_X_CM` 4/8 · `EB_X_CM_M` 5/8 (B4 41.48) ·
  `EB_X_DS_CK` 4/8 · `EB_X_PF` 4/8 · `EB_X_2K` 4/8 · `EB_X_PD` 4/8 · `EB_2S` 5/8 (B4 1.79).
- **Reliability** (pooled good 4 · bad 5): EB_X 3.40 % / 46.82 % / 93.23 %; EB_X_DS 1.14 / 37.56 /
  97.05; EB_X_LG2 0.95 / 38.11 / 97.57; EB_X_AC 0.88 / 38.22 / 97.74; EB_X_AM 0.95 / 37.63 /
  97.52; EB_X_ACM 1.11 / 38.70 / 97.20; EB_X_ACR 1.31 / 40.60 / 96.88 (false alarm / detection /
  PPV).
- **Reading**: the column minimum `w_min` is a sharper adaptive signal than the drift posterior
  because it looks at whether **all** columns are elevated at the same look — it stays ≈ 0 for a
  single regressed metric (1.31 mean multiplier on B1) and reaches 3 for diffuse drift/burst.
  The per-metric burst switch is the one lever that recovers B3 without giving up the grid
  cells, and the old slope guard is the only thing that fixes σ = 0.30 — at the price of a
  third of the ramp detection.

## Files

- `adaptive_floor.py` — adaptive multiplier (`wmin_from_sticky`, `adaptive_stat`,
  `_evaluate_adapt`), rules (`EB_X_AC`, `EB_X_AM`, `EB_X_ACM`, `EB_X_ACR`, `EB_X_AMR`,
  `EB_X_ACG`, `EB_X_LG2M`, `EB_X_LG2R`, …), sweeps (`k_sweep`, `run_drift_sweep`,
  `run_burst_sweep`, `run_ramp_sweep`), diagnostics (`adapt_profile`) and `run(reps, only)`.
  Rules from #18~#28 are delegated to `day28.loo_drift_map.evaluate_method`.
- `gate29.py` — days 18~28's eight criteria × eight rules, text/JSON reports, plus 33 numeric
  contracts (exit 0 only if all contracts hold).
- `tests/unit/test_adaptive_floor.py` — 20 unit tests.

```
python3 experiments/wireless/day29/adaptive_floor.py --json reports/wireless-day29/run.json   # ~221 s
python3 experiments/wireless/day29/gate29.py --from-json reports/wireless-day29/run.json \
    --json reports/wireless-day29/gate.json --txt reports/wireless-day29/gate-run.txt   # 34/64 · 0/8 · 계약 33/33
python3 experiments/wireless/day29/gate29.py --from-json reports/wireless-day29/run.json --method EB_X_AC
python3 -m pytest tests/unit/test_adaptive_floor.py -q                                            # 20 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#30) question: the adaptive floor and the per-metric burst switch are now settled
directions (AC 5/8, ACM 5/8 with B3 recovered). The open wall is σ = 0.30: the map weight never
turns on for mild drift and only the old slope guard closes it, at B4 50 %. A guard that gates
on the **ramp signature** (e.g. only when the culpable metric does not stand out as a single
column — B4's bad-metric w is still below the others) or a mild-drift screen separate from the
sharp regression screen is the next question. The other left-over is `EB_X_CM_M`'s 5/8 with
B4 41.5 % — margin floors and this guard trade the same ramp detection.
