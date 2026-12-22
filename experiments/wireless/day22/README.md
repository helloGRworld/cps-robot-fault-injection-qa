# EB-X (leave-one-candidate-out overdispersion evidence) and burst-first adaptive spending (wireless day 22)

Season 2, episode 7. Day 21 tried spending-curve redesign and adaptive spending: best rule EB_2S 5/8,
candidate EB_ADAPT 4/8. Three cells stayed red — **miss 급성 13.4–16.9 %**, **miss 점진 35.9–39.4 %**
and **savings 4.0 %** — because the day-20 EB shrinkage reads a single regressing metric as
overdispersion (its z² pushes up the cross-metric dispersion that is supposed to measure
*other* metrics) and because adaptive switching only starts at look 6 (n = 380).

Day 22 adds two things. Everything is fixed-seed synthetic Monte Carlo (9 release-regression
scenarios × 30,000 reps, seeds 20261223+) plus a deterministic multinomial null table
(no bench measurements).

## 1. EB-X — leave the candidate metric out of the overdispersion evidence

For candidate metric `j` at look `i`:

- time-direction evidence `log φ_time` stays the **pooled 12-metric Pearson dispersion** (day 19);
- cross-metric evidence `log φ_cross^(−j)` is computed from the **other M−1 = 11 metrics**:
  median of the 11 remaining counts, z² around that rate, drop the top/bottom 1 (trim = 1) and
  average the remaining 9;
- the two-component EB prior (null point-mass + overdispersion slab) is refit by EM on the
  **leave-one-out calibration ensemble** (same 8,000 streams: 70 % stable θ, 15 % drift σ=0.6,
  15 % burst λ=0.30, seed 20261239). Each metric gets its own ρ̃_j and boundary `hi_j` on the
  45-cell ρ grid.

Fitted prior (look 6 / look 7): `mu0 0.223 / 0.220`, `vu0 0.094 / 0.089`, `pi1 0.299 / 0.320`,
`mu1 1.11 / 1.34`, `tau2 0.179 / 0.200` — close to day 20's stream-level prior, but now evaluated
per candidate.

## 2. Burst-first screen

Per metric at look `i`, with interval residuals `r²_{m,j} = (k_{m,j} − d_j p̂_m)² / (d_j p̂_m(1−p̂_m))`:

- `T1 = max_j r²_{m,j}` — a burst concentrates its excess in one interval, so T1 rises;
- under the constant-rate null, conditional on K the interval split is exactly
  `Multinomial(K; d_j / n)`. A `(look, K)`-conditional Monte Carlo table (4,000 draws per cell,
  seed 31415) gives the exact discrete p-value `P(T1_null ≥ T1_obs)`; **p ≤ 0.01 → burst-suspect**.
  A χ² quantile approximation fails at sparse baselines (p = 0.005), where the null is discrete.

A burst-suspect metric is **not** given the lenient EB-X boundary: it falls back to the full
12-metric EB boundary (`EB_X_BG`). In `EB_X_BA` a stream with any suspect metric at that look
uses the full EB boundary for all its metrics.

## 3. Burst-first adaptive spending (`EB_X_BA`)

From look **5 (n = 189)** — one look before day 21 (look 6, n = 380) — a metric that (i) has no
burst suspicion, (ii) is EB-X stable (`P1_x < 0.5`) and (iii) is promising (`CP ≥ 0.5`) is tested
at the KD 1.5 fixed boundary. Bursts are screened **before** the switch. `EB_X_BA6` is the same
rule starting at look 6; `EB_X_BA_NF` (extra row) turns the burst filter off.

## 4. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| Kim–DeMets 1.5 (fixed) | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| EB_OBF (day 20) | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_ADAPT (day 21) | 1.2 ✓ | 0.0 ✓ | 13.4 ✗ | 4.6 ✗ | 2.5 ✓ | 35.9 ✗ | 0.1 ✓ | 4.0 ✗ | 4/8 |
| **EB_X** | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 7.2 ✗ | 5.3 ✗ | 30.7 ✗ | 1.6 ✓ | 3.1 ✗ | 3/8 |
| EB_X_BG | 1.0 ✓ | 0.0 ✓ | 9.6 ✗ | 7.2 ✗ | 3.9 ✗ | 30.7 ✗ | 0.9 ✓ | 2.9 ✗ | 3/8 |
| **EB_X_BA** (candidate) | 1.4 ✓ | 0.0 ✓ | 7.8 ✗ | 10.6 ✗ | 4.4 ✗ | 29.0 ✗ | 1.0 ✓ | 7.4 ✗ | 3/8 |
| EB_X_BA6 | 1.3 ✓ | 0.0 ✓ | 8.0 ✗ | 9.6 ✗ | 3.2 ✗ | 29.0 ✗ | 0.5 ✓ | 5.1 ✗ | 3/8 |
| *EB_X_BA_NF (extra)* | 1.4 ✓ | 0.0 ✓ | 7.4 ✗ | 11.7 ✗ | **15.2** ✗ | 28.4 ✗ | 4.2 ✓ | 9.0 ✗ | 3/8 |
| *EB_2S (extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **EB-X buys single-metric detection**: B1 acute 83.1 → 90.5 % (miss 16.9 → 9.5 %), B4 ramp
  60.6 → 69.3 %, B2 39.5 → 50.4 %, B3 12.2 → 23.7 %. The hot candidate's boundary at look 5
  moves from EB 21 to EB-X 20 (fixed 20), and its log cross dispersion drops from −0.10 to −0.58
  on B1 while G3 stays at 0.52 (full 1.17).
- **but it costs nonstationary α**: α drift 2.9 → 7.2 %, α burst 2.1 → 5.3 %. Judging the hot
  candidate by "the other 11" removes 1/12 of the evidence precisely when the system is
  overdispersed — and the boundary map is steep at that edge.
- **burst-first screen claws burst back**: per-metric suspicion rate 0.3–0.6 % under i.i.d.
  (G0/G1/B1/B4/B5), 1.1–1.6 % under drift, **12.4 → 21.4 % under burst (79 → 95 % of streams
  flagged)**. α burst 5.3 → 3.9 % (EB_X_BG) and 15.2 → 4.4 % with the filter in EB_X_BA.
- **adaptive spending from look 5 buys savings**: 3.1 → 7.4 % (B1 mean runs 688 → 552, B2
  667 → 576), miss 급성 9.5 → 7.8 %, miss 점진 30.7 → 29.0 % — but G2 switches 50 % of streams
  and α drift rises 7.2 → 10.6 %. Switching at look 6 (`EB_X_BA6`) halves the drift leak
  (9.6 %) and α burst (3.2 %) at a savings cost (5.1 %).
- **Gate: 27/64 cells · 0/8 GREEN** (i.i.d. 18/24 · non-stationary 9/40). Every primary rule
  tops out at 4/8 (EB_OBF, EB_ADAPT, KD15); EB_2S stays the overall best at 5/8.
- Sweeps: α drift rises monotone in σ (EB_X_BA 1.4 → 6.5 → 13.8 → 25.6 % at σ 0 → 0.2 → 0.3 → 0.6,
  EB_OBF 0.7 → 3.0 → 5.1 → 7.8 %); burst FWER λ = 0.30: EB_OBF 13.7, EB_X 27.1, EB_X_BG 23.4,
  EB_X_BA 22.2 %; ramp p_end = 8 %: OBF 81.7, EB_OBF 60.4, EB_X 69.5, EB_X_BA 71.1 %.

## Files

- `ebx_spending.py` — EB-X evidence (`per_metric_x2`, `phi_time_excl`, `cross_dispersion_excl`,
  `fit_eb_prior_x`, `eb_posterior_x`), burst-first screen (`t1_stat`, `burst_null_table`,
  `burst_pvalue`, `burst_flags`), rules and sweeps, `run(reps)`.
- `gate.py` — the same eight criteria as days 18–21 × eight rules (plus two extra reference
  rows), text/JSON reports, exit 0 only if the recommended rule (EB_X_BA) passes all eight.
- `tests/unit/test_ebx_spending.py` — 19 unit tests.

```
python3 experiments/wireless/day22/ebx_spending.py --json reports/wireless-day22/run.json   # ~79 s
python3 experiments/wireless/day22/gate.py --from-json reports/wireless-day22/run.json \
    --json reports/wireless-day22/gate.json --txt reports/wireless-day22/gate-run.txt        # 27/64 · 0/8 GREEN
python3 experiments/wireless/day22/gate.py --from-json reports/wireless-day22/run.json --method EB_X_BA
python3 -m pytest tests/unit/test_ebx_spending.py -q                                          # 19 passed
```
