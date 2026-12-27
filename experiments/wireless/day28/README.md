# Leave-one-out drift map (per-metric floor) and leave-one-out upper bound (wireless day 28)

Season 2, episode 13. Day 27 closed with **31/64 cells · 0/8 GREEN**: the stream-level mean-z²
boundary map `EB_X_CM` lowered α drift to 3.37 % while keeping B1 88.0 % / B4 62.5 %, and its
margin version `EB_X_CM_M` crossed the 2.5 % α-drift line (2.13 %) only by collapsing
progressive-regression detection (B4 41.5 %). Day 27's README left two directions: a **per-metric
ρ̃ upper/lower asymmetry** and a **role split between the burst switch and the drift screen**
(plus a margin-free boundary). Day 28 makes both the floor and the ceiling of each metric's
ρ̃ follow **the evidence of the other 11 metrics only** (leave-one-out, LOO), on the same fixed-seed
Monte Carlo (9 release-regression scenarios × 30,000 reps, seeds 20261223+; synthetic streams, no
bench measurements).

## 1. Leave-one-out drift map floor (`EB_X_LG`, `EB_X_LG2`)

For metric `j` at look `i`, the map weight is built from the **other 11 metrics**:

```
S^(−j)  = mean_{m≠j, K_m≥1} z_m²          (K-conditional normal score squared, ≥ 5 info metrics)
w_j     = clip((S^(−j) − q50_i) / (q95_i − q50_i), 0, 1)   (sticky: max over looks 2..7)
ρ̃_j    ← max(ρ̃_j, mul · ρ20 · w_j)        (mul = 1 for EB_X_LG, 2 for EB_X_LG2)
```

The leader (regressed) metric is floored only by what the *other* metrics show: in a
single-metric regression the other 11 are at the null level so `w_j ≈ 0` and the culprit keeps
its tight EB-X boundary; when many metrics rise together (environment drift) every column gets
`w_j ≈ 1`. The gates and the burst switch (stream-level `ρ20` floor, applied as `max`) are unchanged.

| scenario | mean w | w>0 | w≥0.5 | w=1 | leader exempt (look 5) | regressed metric w vs rest (look 5) |
|---|---|---|---|---|---|---|
| G0 | 0.35 | 85.4 % | 43.0 % | 14.3 % | 95.8 % | — |
| G1 | 0.60 | 98.8 % | 73.9 % | 31.7 % | 90.1 % | — |
| G2 | **0.83** | 99.8 % | 92.7 % | **68.2 %** | 83.1 % | — |
| G3 | 1.00 | 100.0 % | 100.0 % | 99.9 % | 40.4 % | — |
| B1 | 0.40 | 88.6 % | 49.7 % | 18.6 % | 94.8 % | **0.133 vs 0.153** |
| B2 | 0.64 | 96.3 % | 75.4 % | 45.3 % | 91.3 % | 0.164 vs 0.235 |
| B4 | 0.71 | 98.7 % | 83.1 % | 49.6 % | 94.6 % | **0.132 vs 0.157** |

- **`EB_X_LG` (mul 1)**: G2 7.24 → **3.66 %**, G3 5.34 → **2.19 %**, while B1 stays **88.07 %**
  (EB_X 90.47 %), B4 **66.19 %** (EB_X 69.34 %) — 4/8 (α drift still above 2.5 %). Compared
  with the stream-level map `EB_X_CM` (3.37 / 87.98 / 62.51), the per-metric map gives up
  0.29 %p of α drift and keeps **+3.7 %p of B4**.
- **`EB_X_LG2` (mul 2)**: a margin-free crossing — the floor scales with the stream's own ρ20
  instead of a fixed `+0.001`: G2 **2.18 %**, G3 **0.84 %**, G1 0.77 %, B1 **85.00 %**,
  B4 **63.07 %**, pooled false alarm **0.95 %**, pooled detection **38.11 %** — **5/8**.
- **Multiplier sweep** (EB_X_LG, mul 1.0 → 3.0): G2 3.66 → 3.04 → 2.61 → **2.18** → 1.89 → 1.69 %,
  G3 2.19 → 0.65 %, B1 88.07 → 82.78 %, B4 66.19 → 60.98 % — mul = 2.0 is the first sweep point
  on or under the 2.5 % α-drift line (1.5 gives 2.61 %).
- **Top-threshold sweep** (EB_X_LG2): q90 → G2 1.95 % / B1 83.83 %, q95 → 2.18 % / 85.00 %,
  q99 → 2.71 % / 86.88 % — q99 misses the line.

## 2. Leave-one-out upper bound (`EB_X_LU`, `EB_X_LU1`)

`ρ^{yc}_j` is the EB-X posterior built from the candidate-excluded cross dispersion `yc_j` only
(same stable prior `(mu0, vu0, pi1, mu1, tau2)`, evidence `u = log yc_j − mc`). The capped rule is
`ρ̃_j ← min(ρ̃_j, cap · ρ^{yc}_j)`.

| rule | cap | α drift (G2) | α burst (G3) | B1 | B4 | pooled FA / det | score |
|---|---|---|---|---|---|---|---|
| EB_X | — | 7.24 % | 5.34 % | 90.47 % | 69.34 % | 3.40 / 46.82 % | 3/8 |
| **EB_X_LU** | 0.5 | **9.83 %** | 3.37 % | **92.87 %** | **72.34 %** | 3.58 / 47.04 % | **3/8** |
| EB_X_LU1 | 1.0 | 6.65 % | 2.87 % | 90.30 % | 69.52 % | 2.66 / 44.59 % | 3/8 |
| EB_X_LU_LG2 | 0.5 + mul 2 | 2.35 % | 0.91 % | 86.54 % | 64.69 % | 1.01 / 39.12 % | 5/8 |

- **A tight ceiling buys detection but leaks α drift**: the half cap bites in 99.99 % of G2
  streams at look 5 (ρ̃ 0.00313 → 0.00157) and lifts B1/B4 by +2.4 / +3.0 %p, yet G2 rises to
  9.83 % and G3 to 3.37 % → 3/8.
- **The full ceiling is nearly the EB-X itself**: G2 6.65 %, B1 90.30 % (|Δ| < 1 %p) — the
  cross-only evidence dominates EB-X's `max(yt, yc)` likelihood anyway, so capping by `ρ^{yc}`
  changes little.
- Stacking the half cap on the multiplier floor (`EB_X_LU_LG2`) is 5/8 with pooled detection
  39.12 % (vs 38.11 % for EB_X_LG2) but G2 2.35 % — thinner margin on the α-drift line.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.37 ✓ | 0.0 ✓ | 3.12 ✓ | 31.06 ✗ | 65.26 ✗ | 18.29 ✗ | 19.25 ✗ | 13.57 ✗ | 3/8 |
| KD15 | 1.53 ✓ | 0.0 ✓ | 4.62 ✓ | 29.29 ✗ | 81.63 ✗ | 23.78 ✗ | 51.09 ✗ | 28.39 ✓ | 4/8 |
| EB_OBF | 0.77 ✓ | 0.0 ✓ | 16.94 ✗ | 2.92 ✗ | 2.09 ✓ | 39.43 ✗ | 0.13 ✓ | 1.99 ✗ | 4/8 |
| EB_X | 1.03 ✓ | 0.0 ✓ | 9.53 ✗ | 7.24 ✗ | 5.34 ✗ | 30.66 ✗ | 1.57 ✓ | 3.05 ✗ | 3/8 |
| *EB_X_DS (#23, standing)* | 0.38 ✓ | 0.0 ✓ | 17.35 ✗ | 2.49 ✓ | 1.70 ✓ | 46.82 ✗ | 0.35 ✓ | 2.45 ✗ | **5/8** |
| **EB_X_LG (#28, mul 1)** | 0.87 ✓ | 0.0 ✓ | 11.93 ✗ | 3.66 ✗ | 2.19 ✓ | 33.81 ✗ | 0.28 ✓ | 2.47 ✗ | 4/8 |
| **EB_X_LG2 (#28, mul 2)** | 0.77 ✓ | 0.0 ✓ | 15.00 ✗ | **2.18 ✓** | **0.84 ✓** | 36.93 ✗ | 0.19 ✓ | 2.29 ✗ | **5/8** |
| **EB_X_LU (#28, cap 0.5)** | 1.14 ✓ | 0.0 ✓ | 7.13 ✗ | 9.83 ✗ | 3.37 ✗ | 27.66 ✗ | 0.68 ✓ | 3.17 ✗ | 3/8 |

Extra rows (excluded from the score): `EB_X_LG15` 4/8 (G2 2.61 %, B1 86.46 %, B4 64.59 %);
`EB_X_LG2R` 5/8 (stream-replace burst switch instead of max: G2 2.38 %, G3 2.12 %, B1 85.36 %,
B4 63.42 %, pooled det 40.24 %); `EB_X_LU1` 3/8; `EB_X_LU_LG2` 5/8; `EB_X_CF` 4/8;
`EB_X_CM` 4/8; `EB_X_CM_M` 5/8 (G2 2.13 %, B4 41.48 %); `EB_X_DS_CK` 4/8; `EB_X_PF` 4/8;
`EB_X_2K` 4/8; `EB_X_PD` 4/8; `EB_2S` 5/8 (B4 1.79 %).

- **Gate: 31/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 13/40; the same 31/64 as
  days 26–27, now with **two** 5/8 rules — `EB_X_DS` and `EB_X_LG2`).
- **EB_X_LG2 vs EB_X_DS**: α drift 2.49 → 2.18 %, α burst 1.70 → 0.84 %, B1 82.65 → 85.00 %
  (+2.35 %p), B4 53.18 → 63.07 % (+9.89 %p), pooled FA 1.14 → 0.95 %, pooled detection
  37.56 → 38.11 %, PPV 97.05 → 97.57 %. It gives back B3 (8.44 → 2.17 %) and B2
  (43.43 → 40.25 %) — the multiplier floor stops almost every burst+regression stream from
  stopping at all (B3 wrong-reason 0.19 %).
- **Reliability** (pooled good 4 · bad 5): EB_X 3.40 % / 46.82 % / 93.23 %; EB_X_LG
  1.68 / 42.29 / 96.18; EB_X_LG2 0.95 / 38.11 / 97.57; EB_X_LU 3.58 / 47.04 / 92.92;
  EB_X_DS 1.14 / 37.56 / 97.05 (false alarm / detection / PPV).
- **Drift σ sweep**: at σ = 0.30 EB_X_LG2 (4.83 %) is worse than EB_X_DS (2.79 %); at σ = 0.60
  it turns over (4.67 % vs 6.02 %). **Burst λ sweep**: λ = 0.30 → 4.57 % vs 7.89 % (DS);
  λ = 0.45 → 4.58 % vs 13.84 %. **Ramp p_end 8 %**: 63.31 % vs 53.95 % (EB_X 69.47 %,
  OBF 81.73 %).
- **Reading**: making the drift floor leave-one-out is what lets the floor reach the 2.5 %
  α-drift line **without a fixed margin**: the regressed metric is not floored by its own
  evidence (w 0.132–0.133 vs 0.153–0.157 for the rest in B4/B1), so the multiplier 2 does not
  saw off B4 the way `EB_X_CM_M`'s `ρ20+0.001` did (41.48 %). The ceiling direction is a
  negative finding: a tight cap only trades α drift for detection (3/8) and a loose cap is the
  EB-X itself. One wall is unchanged for the whole EB-X family: miss 급성 · miss 점진 · savings.

## Files

- `loo_drift_map.py` — LOO mean-z² map (`loo_mean_z2`, `calibrate_loo_map`,
  `loo_weight_arrays`), cross-only upper bound (`cross_only_rho`, `cap_rho_arrays`), rules
  (`EB_X_LG`, `EB_X_LG2`, `EB_X_LU` + extras), sweeps (`mul_sweep`, `top_sweep`,
  `run_drift_sweep`, `run_burst_sweep`, `run_ramp_sweep`), diagnostics (`loo_profile`,
  `cap_diag`) and `run(reps)`.
- `gate28.py` — days 18–27's eight criteria × eight rules, text/JSON reports, plus 29 numeric
  contracts (exit 0 only if all contracts hold).
- `tests/unit/test_loo_drift_map.py` — 22 unit tests.

```
python3 experiments/wireless/day28/loo_drift_map.py --json reports/wireless-day28/run.json   # ~182 s
python3 experiments/wireless/day28/gate28.py --from-json reports/wireless-day28/run.json \
    --json reports/wireless-day28/gate.json --txt reports/wireless-day28/gate-run.txt   # 31/64 · 0/8 · 계약 29/29
python3 experiments/wireless/day28/gate28.py --from-json reports/wireless-day28/run.json --method EB_X_LG2
python3 -m pytest tests/unit/test_loo_drift_map.py -q                                            # 22 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#29) question: the multiplier floor buys α burst and α drift with B3 (burst +
regression) detection — a per-metric burst switch (`EB_X_LG2R` keeps B3 11.46 % at G3 2.12 %)
is the one variant that already trades back some of it (pooled detection 40.24 %); the other
open direction is to make the multiplier itself stream-adaptive (e.g. from the drift posterior
`P_D` or the per-look spread of `S^(−j)`) so that σ = 0.30 does not end up worse than EB_X_DS.
