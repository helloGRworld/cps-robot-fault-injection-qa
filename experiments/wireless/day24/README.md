# Baseline-conditional drift screen and an adaptive-spending switch gate (wireless day 24)

Season 2, episode 9. Day 23's drift screen (`S_slope = median_m z_m²` from the normal
approximation, threshold `q = 0.80` = 20 % per look) passed `EB_X_DS` at 5/8 (α drift 2.5 % just
under the limit), but its own false-alarm rate **swung wildly with the baseline rate**: sticky
flags 13 % on a stable θ = 0.5 % stream, 62 % on θ = 2 % (G1), 87 % on θ = 4 %. The slope z assumes
a normal `p̂(1−p̂)` variance, which is wrong when the total failure count K is small (discrete,
skewed conditional null). Day 24 standardises the slope statistic **conditional on the baseline
count K** and re-tests where the screen belongs: still guarding the boundary, or only gating the
adaptive (KD 1.5) switch.

Everything is fixed-seed synthetic Monte Carlo (9 release-regression scenarios × 30,000 reps,
seeds 20261223+, the same streams as days 18–23) plus a (look, K) conditional multinomial table
(no bench measurements).

## 1. Conditional mid-p standardisation of the slope statistic

For look `i` (intervals `d_j`, `n = LOOKS[i]`, weighted-centre linear contrast `c_j = t_j − t̄`),
metric `m` has interval counts `k_{m,j}`, total `K_m`, and `T_m = Σ_j c_j k_{m,j}`.

- **conditional null** — fixing `K_m` under a constant baseline rate, `k_m ~ Multinomial(K_m; d_j/n)`.
  A table of sorted `T` draws is built for every `(look i, K = 1..60)` cell (4,000 draws each,
  seed 20261224); `K > 60` uses the normal tail with the exact conditional variance `K_m Σ q_j c_j²`.
- **mid-p** — `p_m = P(T > T_obs | K_m) + ½ P(T = T_obs | K_m)` (plus a 0.5/(L+1) smoothing).
- **standardised score** — `z_m = Φ⁻¹(1 − p_m)`, `S_cond = median_{m: K_m ≥ 1} z_m²`. Metrics with
  `K_m = 0` carry no information and are dropped from the median; fewer than 6 informative metrics
  is "clear".
- **threshold** — per-look empirical quantile `(1 − q)` on the stable (θ = 2 %, 5,600 streams)
  calibration ensemble. **Operating point `q = 0.05`** (5 % per look; day 23 used 0.80). Sticky.

## 2. Using the screen: floor guard vs switch gate

- **floor guard** (`EB_X_DS_CK`) — a suspect stream gets `hi ← max(hi, hi(ρ_eb + ρ_d))`, `ρ_d = 0.001`,
  exactly as day 23 but with the conditional screen; no adaptive spending.
- **switch gate** (`EB_X_BA_GATE`) — the screen is the **permission condition for adaptive
  spending**: a suspect stream gets the floor and **no KD 1.5 switch**; a clear stream keeps the
  day-22 burst-first adaptive spending (KD 1.5 boundary when `P1_x < 0.5` and conditional power
  ≥ 0.5 at look 5+).
- `EB_X_BA_GATE0` (extra) — gate only: block the switch when suspect, **no floor**.
- references: `EB_X_DS` (day 23 recommended, old screen `q = 0.80`, no spending), `EB_X_BA_DS`
  (day 23 old screen guard + switch block), `EB_X_DS_CK_Q18` (conditional guard at `q = 0.18`),
  `EB_2S`.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge | α norm | miss 급성 | α drift | α burst | miss 점진 | 오귀인 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| OBF | 2.4 ✓ | 0.0 ✓ | 3.1 ✓ | 31.1 ✗ | 65.3 ✗ | 18.3 ✗ | 19.2 ✗ | 13.6 ✗ | 3/8 |
| KD15 | 1.5 ✓ | 0.0 ✓ | 4.6 ✓ | 29.3 ✗ | 81.6 ✗ | 23.8 ✗ | 51.1 ✗ | 28.4 ✓ | 4/8 |
| EB_OBF | 0.8 ✓ | 0.0 ✓ | 16.9 ✗ | 2.9 ✗ | 2.1 ✓ | 39.4 ✗ | 0.1 ✓ | 2.0 ✗ | 4/8 |
| EB_X | 1.0 ✓ | 0.0 ✓ | 9.5 ✗ | 7.2 ✗ | 5.3 ✗ | 30.7 ✗ | 1.6 ✓ | 3.1 ✗ | 3/8 |
| EB_X_BA | 1.4 ✓ | 0.0 ✓ | 7.8 ✗ | 10.6 ✗ | 4.4 ✗ | 29.0 ✗ | 1.0 ✓ | 7.4 ✗ | 3/8 |
| **EB_X_DS** (day 23, reference) | 0.4 ✓ | 0.0 ✓ | 17.4 ✗ | **2.5 ✓** | **1.7 ✓** | 46.8 ✗ | 0.3 ✓ | 2.5 ✗ | **5/8** |
| EB_X_DS_CK (cond. guard q=0.05) | 0.8 ✓ | 0.0 ✓ | 14.3 ✗ | 4.2 ✗ | 1.8 ✓ | 40.0 ✗ | 0.3 ✓ | 2.5 ✗ | 4/8 |
| EB_X_BA_GATE (cond. switch gate) | 1.1 ✓ | 0.0 ✓ | 12.0 ✗ | 7.0 ✗ | 2.9 ✗ | 38.5 ✗ | 0.7 ✓ | 6.6 ✗ | 3/8 |
| *EB_X_BA_DS (extra)* | 0.5 ✓ | 0.0 ✓ | 14.6 ✗ | 4.2 ✗ | 2.7 ✗ | 45.6 ✗ | 0.7 ✓ | 6.3 ✗ | 3/8 |
| *EB_X_BA_GATE0 (extra)* | 1.3 ✓ | 0.0 ✓ | 8.0 ✗ | 9.3 ✗ | 3.8 ✗ | 29.5 ✗ | 0.8 ✓ | 6.8 ✗ | 3/8 |
| *EB_X_DS_CK_Q18 (extra)* | 0.4 ✓ | 0.0 ✓ | 27.3 ✗ | 2.2 ✓ | 1.4 ✓ | 59.0 ✗ | 0.2 ✓ | 1.7 ✗ | 5/8 |
| *EB_2S (extra)* | 0.3 ✓ | 0.0 ✓ | 30.3 ✗ | 1.8 ✓ | 1.2 ✓ | 98.2 ✗ | 0.1 ✓ | 1.7 ✗ | 5/8 |

- **Gate: 29/64 cells · 0/8 GREEN** (8 rules × 8 criteria, same criteria as days 18–23; two of
  day 23's primary rules `EB_X_BA_DS` / `EB_X_BA_DS0` were swapped out for the two new rules,
  day 23's recommended `EB_X_DS` kept as the reference: day 23 28/64 → day 24 29/64).
- **The conditional screen fixes the calibration**: per-look null flag rate is 4–6 % at every
  baseline (θ = 0.5 / 1 / 1.5 / 2 / 4 %); sticky union over looks 2..7 is 14 → 26 % across those
  baselines, versus 26 → 87 % for the old screen. At look 6 (n = 189) sticky flags: G1 20.0 %
  (old 61.8), G2 31.9 (61.2), G3 73.1 (79.4), B4 12.1 (17.7), B1 10.5 (14.9), G0 8.7 (13.1).
- **But the same q that halves the false alarms loses drift coverage**: G2 guard coverage falls
  79.2 → 48.0 %, so `EB_X_DS_CK`'s α drift is **4.17 %** (old 2.49) even though its miss 급성
  (14.3 vs 17.4) and miss 점진 (40.0 vs 46.8) improve. The q grid shows the trade flat:
  q 0.05 → 0.25 moves α drift 4.17 → 1.91 and miss 급성 14.3 → 30.0 (G2 guard 48 → 91 %).
- **Switch gate alone cannot carry the drift protection**: `EB_X_BA_GATE0` (block switch only)
  cuts G2 switch 50.5 → 39.2 % and α drift 10.6 → 9.3 % — the boundary leak (EB_X alone 7.2 %)
  dominates the switch leak (3.4 pt). Gate + floor (`EB_X_BA_GATE`) gets miss 급성 12.0 %,
  savings 6.6 %, but α drift 7.0 % because the q = 0.05 screen flags only 47 % of G2 streams.
- **At q = 0.18** the conditional guard passes α drift (2.24 %) and α burst (1.4 %) → 5/8, but
  miss 급성 27.3 % and miss 점진 59.0 % are worse than the old screen's 17.4 / 46.8 %: the old
  screen's baseline dependence happened to be *conservative* on the 0.5 %-baseline scenarios
  (B1/B4) and lenient on θ = 2 % (G1/G2). A flat false-alarm target pays the same price on B4
  as on G2.
- **Sweeps**: drift σ = 0.60 → EB_X_DS 6.0, EB_X_DS_CK 9.6, EB_X_BA_GATE 16.9 %; burst λ = 0.30
  → 7.9 / 9.8 / 13.6 %; ramp p_end = 8 % power → 53.9 / 60.5 / 62.1 %.

## Files

- `drift_screen_v2.py` — `look_geometry`, `cond_null_table`, `cond_midp`, `cond_z`,
  `cond_screen_stat`, `calibrate_cond_screen`, `calibrate_q_grid`, `cond_screen_flags`,
  `baseline_sweep`, `screen_profile`, `run_q_sweep`, rule evaluation (`EB_X_DS_CK`,
  `EB_X_BA_GATE`, `EB_X_BA_GATE0`), `run(reps)`.
- `gate24.py` — days 18–23's eight criteria × eight rules (plus four extra reference rows),
  text/JSON reports, exit 0 only if the recommended rule (`EB_X_DS`) passes all eight.
- `tests/unit/test_drift_screen_v2.py` — 19 unit tests.

```
python3 experiments/wireless/day24/drift_screen_v2.py --json reports/wireless-day24/run.json   # ~170 s
python3 experiments/wireless/day24/gate24.py --from-json reports/wireless-day24/run.json \
    --json reports/wireless-day24/gate.json --txt reports/wireless-day24/gate-run.txt          # 29/64 · 0/8 GREEN
python3 experiments/wireless/day24/gate24.py --from-json reports/wireless-day24/run.json --method EB_X_DS_CK
python3 -m pytest tests/unit/test_drift_screen_v2.py -q                                         # 19 passed
```
