# Drift-aware guard: time-direction slope screen and a floor on the EB-X boundary (wireless day 23)

Season 2, episode 8. Day 22 left EB_X_BA as the candidate (3/8) with three red cells on the
statistical side: **α drift 10.6 %** (EB_OBF 2.9 %), **α burst 4.4 %**, and the ever-red miss/savings.
The drift leak has two sources: (a) under system-wide drift the leave-one-candidate-out cross
evidence is 1/12 weaker, so the EB-X boundary drops far below the stream EB boundary (look 6
median 25 vs 33 for the hottest metric) and (b) adaptive spending switches to the aggressive
KD 1.5 boundary at look 5 where drift evidence has not accumulated yet.

Day 23 adds a **drift screen** and a **floor on the EB-X boundary**. Everything is fixed-seed
synthetic Monte Carlo (9 release-regression scenarios × 30,000 reps, seeds 20261223+) plus the
day-22 multinomial burst table (no bench measurements).

## 1. Drift screen — time-direction slope and autocorrelation

At look `i` from the interval counts `k_{m,j}` (metric `m`, interval `j`, length `d_j`, midpoint
`t_j`, pooled rate `p̂_m = (K_m + 0.5)/(n + 1)`):

- **slope** — per-metric Cochran–Armitage linear contrast
  `z_m = Σ_j (t_j − t̄) k_{m,j} / sqrt(p̂_m(1−p̂_m) Σ_j d_j (t_j − t̄)²)`, `t̄` the `d`-weighted
  mean; stream statistic `S_slope = median_m z_m²`. The median across the 12 metrics is the
  robustness trick: a single acutely regressing (B1) or ramping (B4) metric cannot move it, while
  system drift (G2/G3, where every metric wanders on its own AR(1) path) can.
- **autocorrelation** — per-metric lag-1 autocorrelation `acf1_m` of the signed interval residuals
  `r_{m,j}`; `S_acf = median_m acf1_m` over metrics with `K_m ≥ 3` (below that the residuals are
  all negative and `acf1` jumps to +1 — a sparse-count artefact).
- **threshold** — empirical quantile `q = 0.80` of the stable part (θ = 2 %, 5,600 streams) of the
  same calibration ensemble used for the EB priors, per look, from look 2 (n = 40).
- **sticky** — once a stream is suspected at any look it stays guarded until it stops.

## 2. Floor on the EB-X boundary

For a drift-suspect stream at look `i`:

- `hi ← max(hi, hi(ρ_eb + ρ_d))` with drift margin `ρ_d = 0.001` (`hi` = the EB-X boundary, `ρ_eb`
  = the stream-level EB posterior, both on the 45-cell ρ grid). The floor caps how far the lenient
  EB-X boundary may drop below the stream EB boundary;
- adaptive spending (KD 1.5 switch) is **blocked** for that stream;
- the day-22 burst-first screen stays in place.

## 3. Rules

| rule | what it is |
|---|---|
| `OBF`, `KD15` | fixed boundaries (series baselines) |
| `EB_OBF` | day-20 stream EB boundary |
| `EB_X` | day-22 EB-X boundary, no guard |
| `EB_X_BA` | day-22 candidate: EB-X + burst-first adaptive spending |
| `EB_X_BA_DS` | `EB_X_BA` + drift guard (floor `ρ_d = 0.001`, no switch when suspected) |
| `EB_X_BA_DS0` | same with `ρ_d = 0` (floor = EB boundary exactly) |
| **`EB_X_DS`** | **EB-X + drift guard, no adaptive spending (candidate)** |
| *`EB_X_BA_DSA`* | extra: screen uses slope **OR** autocorrelation |
| *`EB_2S`* | extra: day-20 best (reference) |

## 4. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| KD15 | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| EB_OBF | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_X | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 7.2 ✗ | 5.3 ✗ | 30.7 ✗ | 1.6 ✓ | 3.1 ✗ | 3/8 |
| EB_X_BA (day 22) | 1.4 ✓ | 0.0 ✓ | 7.8 ✗ | 10.6 ✗ | 4.4 ✗ | 29.0 ✗ | 1.0 ✓ | 7.4 ✗ | 3/8 |
| EB_X_BA_DS | 0.5 ✓ | 0.0 ✓ | 14.6 ✗ | 4.2 ✗ | 2.7 ✗ | 45.6 ✗ | 0.7 ✓ | 6.3 ✗ | 3/8 |
| EB_X_BA_DS0 | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 5.3 ✗ | 3.4 ✗ | 32.9 ✗ | 0.8 ✓ | 6.5 ✗ | 3/8 |
| **EB_X_DS** (candidate) | 0.4 ✓ | 0.0 ✓ | 17.4 ✗ | **2.5 ✓** | **1.7 ✓** | 46.8 ✗ | 0.3 ✓ | 2.5 ✗ | **5/8** |
| *EB_X_BA_DSA (extra)* | 0.4 ✓ | 0.0 ✓ | 22.5 ✗ | 3.0 ✗ | 2.5 ✓ | 59.2 ✗ | 0.6 ✓ | 5.7 ✗ | 4/8 |
| *EB_2S (extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **Gate: 28/64 cells · 0/8 GREEN.** `EB_X_DS` reaches **5/8** (α drift 2.487 % ≤ 2.5 just), the
  same score as EB_2S but with far better miss 급성 (17.4 vs 30.3 %) and savings (2.5 vs 1.7 %).
- **The guard works on drift**: `EB_X_BA` 10.6 → `EB_X_BA_DS` 4.2 % (α burst 4.4 → 2.7),
  `EB_X_BA_DS0` 5.3 %; `EB_X` 7.2 → `EB_X_DS` 2.5 %. Drift sweeps: at σ = 0.30
  EB_X_BA 13.8 → EB_X_BA_DS 4.2 → EB_X_DS 2.8 %; at σ = 0.60: 25.6 → 9.8 → 6.0 %.
- **But the adaptive switch is what costs the criteria under the guard**: `EB_X_BA_DS` gives back
  what EB_X_DS gained in α drift (4.2 vs 2.5) and α burst (2.7 vs 1.7) while buying back
  miss 급성 (14.6 vs 17.4) and savings (6.3 vs 2.5) — net 3/8 vs 5/8. With the guard on, the
  KD 1.5 switch at look 5/6 fires on streams whose drift evidence is only emerging.
- **The floor margin matters**: `EB_X_BA_DS` (ρ_d = 0.001) cuts drift α 5.3 → 4.2 relative to
  `EB_X_BA_DS0` (ρ_d = 0), costing miss 급성 9.5 → 14.6 and miss 점진 32.9 → 45.6.
- **Autocorrelation channel adds nothing usable**: `EB_X_BA_DSA` (slope OR acf) lowers α drift
  4.2 → 3.0 but destroys miss 급성 14.6 → 22.5 and miss 점진 45.6 → 59.2; its screen flag rate on
  the i.i.d. G1 stream reaches 19 % per look once the sparse metrics are excluded, driven by
  rate-dependent discreteness rather than drift. It stays as an extra row.
- **Screen diagnostics** (look 6, n = 380): slope flag rate G0 7.0 %, G1 20.2 %, G2 34.7 %,
  G3 67.7 %, B1 7.4 %, B4 10.5 % (sticky, one earlier flag carries forward: G2 61.2 %, B4 17.7 %,
  B1 14.9 %). The floor is active on 39 % of B4/B1 streams at the worst — the price of a sticky
  screen with 20 % per-look false flags.

## Files

- `drift_guard.py` — `metric_slope_z`, `metric_acf1`, `slope_screen_stat`, `acf_screen_stat`,
  `calibrate_drift_screen`, `drift_screen_flags`, rule evaluation with the drift guard and floor,
  `screen_profile`, `guard_profile`, `run(reps)`.
- `gate.py` — the same eight criteria as days 18–22 × eight rules (plus two extra reference rows),
  text/JSON reports, exit 0 only if the recommended rule (`EB_X_DS`) passes all eight.
- `tests/unit/test_drift_guard.py` — 17 unit tests.

```
python3 experiments/wireless/day23/drift_guard.py --json reports/wireless-day23/run.json   # ~110 s
python3 experiments/wireless/day23/gate.py --from-json reports/wireless-day23/run.json \
    --json reports/wireless-day23/gate.json --txt reports/wireless-day23/gate-run.txt        # 28/64 · 0/8 GREEN
python3 experiments/wireless/day23/gate.py --from-json reports/wireless-day23/run.json --method EB_X_DS
python3 -m pytest tests/unit/test_drift_guard.py -q                                          # 17 passed
```
