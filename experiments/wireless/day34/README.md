# Rate-anchored boundary: β-binomial OBF boundary tables per background rate (wireless day 34)

Season 2, episode 19. Day 33 closed at **41/72 cells · 0/9 GREEN** with
`EB_X_ACDGLRS_AR` (**6/8**, the first 6/8 of the series), leaving miss ramp
**20.22 %** and savings **3.54 %** red, and only **0.11 %p** of G2 margin
(2.39 vs the 2.5 % limit). Its README pointed at the boundary's anchor: every
boundary table of #18~#33 (`_HI_OBF[ρ, look]`) was built on the **θ = 2.0 %**
binomial with the OBF spending curve, while the background columns of B1, B2 and
B4 sit at **0.5 %**. When a column is accepted as a level standout (#31) its
boundary is reset to the fixed OBF boundary `_HI_FIXED` (looks 2..7 =
16·20·21·20·22·28) — too high for a 5 % acute or a 0.5→8 % ramp on a 0.5 %
background. B4 was capped at 81.71 % under the fixed boundary alone.

Day 34 builds **boundary tables per rate**: the same exact β-binomial quadrature
DP and OBF spending (L = α/M), run at p = 0.5 / 1.0 / 1.5 / 2.0 % for all 45 ρ
grid points and 8 looks (`_HI_OBF_RATE[r]`). The 2.0 % table is identical to
`_HI_OBF` (a numeric contract). Same fixed-seed Monte Carlo as #18~#33
(9 release-regression scenarios × 30,000 reps, seeds 20261223+; synthetic
streams, no bench measurements).

## 1. The rate-anchored boundary tables — ρ = 0 row

| rate | L2 (40) | L3 (80) | L4 (120) | L5 (189) | L6 (380) | L7 (765) — full row |
|---|---|---|---|---|---|---|
| 0.5 % | 11 | 13 | 13 | 12 | 11 | 11 — `[8, 9, 11, 13, 13, 12, 11, 11]` |
| 1.0 % | 13 | 16 | 16 | 15 | 15 | 18 — `[9, 11, 13, 16, 16, 15, 15, 18]` |
| 1.5 % | 14 | 19 | 19 | 18 | 19 | 23 — `[9, 12, 14, 19, 19, 18, 19, 23]` |
| 2.0 % | 16 | 20 | 21 | 20 | 22 | 28 — `[10, 12, 16, 20, 21, 20, 22, 28]` = `_HI_FIXED` |

At look 7 the boundary shrinks from **28 to 11** (2.55×) between 2.0 % and 0.5 %;
at look 6 from 22 to 11. With overdispersion the tables widen: at the top of the
ρ grid (0.016) look 7 is 52 at 0.5 % and 84 at 2.0 %. The rule looks the table up
with the rule's own EB-X adjusted `snap_ρ(ρ_x)`, so a stream with overdispersion
evidence gets the wider boundary.

## 2. The rule — `EB_X_ACDGLRS_AR_RA` (recommended)

- #33 AR backbone: level standout accepted when raw z > threshold, background time
  dispersion (`log yt`, `log yc`) ≤ quiet threshold, background level ≤ 1.0 %,
  own time dispersion ≤ own threshold — **the level z threshold is now also taken
  from the rate grid** (#33 left it fixed; inert for detection but it cuts the
  anchor activation on drift streams from 26.2 % to 11.6 % at the operating point).
- **anchor**: for an accepted column, boundary = min(`_HI_FIXED[i]`,
  `_HI_OBF_RATE[bucket][snap_ρ(ρ_x), i]`) **only when the observed background rate
  ≤ 0.6 %** (bg_rate = median of the other 11 columns K/n; bucket = nearest log
  grid rate). Otherwise the boundary is `_HI_FIXED[i]` as in #33.
- The gate matters: at 1.0 % (or no gate) G2 jumps to 3.09 % (fails) while B4 is
  97.11 %; at 0.5 % B4 drops to 86.75 %.

## 3. Results (30,000 reps, seeds 20261223+)

| rule | α edge G1 | α norm G0 | miss 급성 B1 | α drift G2 | α burst G3 | miss 점진 B4 | 오귀인 B3 | savings | score |
|---|---|---|---|---|---|---|---|---|---|
| *EB_X_ACDGLRS_AR (#33, standing)* | 0.22 ✓ | 0.00 ✓ | 4.85 ✓ | 2.39 ✓ | 0.94 ✓ | 20.22 ✗ | 0.23 ✓ | 3.54 ✗ | **6/8** |
| **EB_X_ACDGLRS_AR_RA (#34, recommended)** | 0.22 ✓ | 0.23 ✓ | **1.49 ✓** | **2.44 ✓** | 1.12 ✓ | **5.07 ✓** | 0.29 ✓ | **10.20 ✗** | **7/8** |

- **Gate: 48/80 cells · 0/10 GREEN · one 7/8 rule (`EB_X_ACDGLRS_AR_RA`)** ·
  6/8 `EB_X_ACDGLRS_AR` · five 5/8 (DS, AC, ACDGC, ACDGLR, ACDGLRS);
  i.i.d. 24/30 · non-stationary 24/50; **31 numeric contracts all green**.
- vs #33 `EB_X_ACDGLRS_AR`: **B1 95.15 → 98.51 %** (+3.36 %p; miss 4.85 → 1.49) ·
  **B4 79.78 → 94.93 %** (+15.15 %p; miss 20.22 → 5.07, first time under the
  10 % line) · G2 2.39 → 2.44 % (margin 0.06 %p) · G3 0.94 → 1.12 % ·
  G0 0.00 → 0.23 % · B3 misattribution 0.23 → 0.29 % · savings 3.54 → **10.20 %**.
- B2 57.28 → 75.64 % · B5 0.50 → 4.17 %.
- Reliability (pooled good 4 · bad 5): false alarm 1.00 % · detection 55.45 % ·
  accuracy 77.22 % · PPV 98.22 % · savings 10.20 % (AR 0.89 / 47.17 / 73.14 /
  98.15 / 3.54).
- Mean runs: B1 424.9 (#33 663.5) · B2 518.9 (641.6) · B4 696.8 (765.0) ·
  B5 741.3 (762.9) · B3 748.1 (754.0).
- Drift sweep unchanged: σ0.30 **2.06** · σ0.45 2.95 · σ0.60 3.17.
  Burst sweep unchanged: λ=0.30 **2.69** · λ=0.45 1.98 · λ=0.10 4.96.
- Ramp sweep (detection %): 2 % **11.81** (AR 0.00) · 3 % **40.61** (0.01) ·
  4 % **66.65** (0.90) · 6 % **85.56** (28.47) · 8 % **95.00** (79.77) ·
  12 % 98.70 (98.47).

## 4. Anchor diagnostics (stream %, by look 2..7)

| scenario | anchor applied | look 3 | look 5 | look 6 | look 7 | stopped by look 5/6/7 |
|---|---|---|---|---|---|---|
| G0 | 2.4 | — | — | — | — | 0 / 0 / 0.2 |
| G1 | 2.9 | 0.6 | 0.0 | 0.0 | 0.0 | 0 / 0 / 0.2 |
| G2 | 11.6 | 6.6 | 1.1 | 0.5 | 0.0 | 0.1 / 0.5 / 1.9 |
| G3 | 12.1 | 7.3 | 2.0 | 1.5 | 0.0 | 0.2 / 0.5 / 0.2 |
| B1 | 96.9 | 42.6 | 69.8 | 86.6 | 71.0 | **17.4 / 75.1 / 92.7** |
| B2 | 89.0 | 35.8 | 51.6 | 65.8 | 52.9 | 16.5 / 42.0 / 48.0 |
| B4 | 88.2 | 1.0 | 3.8 | **45.0** | **81.8** | 0.0 / **17.7 / 93.8** |
| B5 | 69.8 | 55.7 | 12.6 | 0.5 | 0.0 | 3.2 / 0.4 / 0.0 |

B1 is now stopped mostly at look 6 (75 % by then); B4 first moves at look 6
(17.7 %) and completes at look 7 (93.8 %). Drift and burst streams barely reach
the anchor gate at late looks (G2 look 7 0.0 %, G3 look 7 0.0 %).

## 5. Operating-point sweeps (G1 · G2 · G3 · B1 · B4 · S30 · S45)

- anchor gate (bg_rate max): 0.005 → B4 86.75 · G2 2.39 · 6/8 (BG50) ·
  0.006 → **94.93 · 2.44** (op) · 0.0075 → 97.00 · 2.50 (G2 on the line) ·
  0.010 (= none) → 97.11 · 3.09 fails. Anchor activation on G2: 10.5 → 11.6 →
  11.7 → 18.6 %.
- grid level z quantile q90/q95/q99/q995: identical outcomes (B1 98.51 · B4 94.93
  · G2 2.44) — the level threshold is inert for detection but cuts anchor
  activation on G2: 26.2 → 21.0 → 11.6 → 7.8 %.
- anchor grid scheme: nearest_log = floor (98.51 / 94.93) · ceil 98.11 / 94.38
  (G2 2.40).
- anchor start look 2..6: B4 94.93 throughout · B1 98.51 → 98.42 · G2 2.44 → 2.41
  · anchor activation on G2 11.6 → 8.2 → 2.5 → 1.6 → 0.6 %.
- anchor ρ: ρ_x (op) G2 2.44 · G3 1.12 · ρ = 0 fixed G2 2.87 · G3 2.27 · B1 99.00
  · B4 95.64 (savings 12.90) · ρ_x + DRIFT_MARGIN G2 2.39 · G3 0.99 · B1 98.09 ·
  B4 94.44 (savings 7.08).
- own quantile: q90 G2 2.36 · B4 92.61 · q95 (op) 2.44 · 94.93 · q99 G2 2.50 ·
  G3 1.84 · B1 98.75 · none G3 6.92 fails.

Reference variants (extra rows): BG50 6/8 · BG75 7/8 (G2 2.50) · BG100 6/8 ·
NOBG 6/8 · CEIL 7/8 · FLOOR 7/8 · LVQ95 7/8 (G0 0.66) · LVQ995 7/8 (G0 0.07) ·
FROM4 7/8 · FROM5 7/8 · NORHO 6/8 (G2 2.87 · G3 2.27) · MARGIN 7/8 (B1 98.09 ·
B4 94.44 · savings 7.08) · OWNQ90 7/8 (B4 92.61) · NOOWN 6/8 (G3 6.92 ·
misattribution 3.06).

## Files

- `rate_anchored.py` — rate-anchored boundary tables (`fixed_hi_at`, `bb_hi_at`,
  `anchor_table`, `build_anchor_tables`), the `EB_X_ACDGLRS_AR_RA` evaluator
  (`_evaluate_anchor`), `anchor_profile`, sweeps (`run_anchor_sweeps`),
  `run(reps, only)`.
- `gate34.py` — days 18~33's eight criteria × ten rules, text/JSON reports, plus
  31 numeric contracts (exit 0 only if all contracts hold).
- `tests/unit/test_rate_anchored.py` — 22 unit tests.

```
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only scn --json reports/wireless-day34/part_scn.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only prof,drift --json reports/wireless-day34/part_prof_drift.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only burst,ramp --json reports/wireless-day34/part_burst_ramp.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_a --json reports/wireless-day34/part_sw_a.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_b --json reports/wireless-day34/part_sw_b.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_c --json reports/wireless-day34/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day34/gate34.py --from-json reports/wireless-day34/run.json \
    --json reports/wireless-day34/gate.json --txt reports/wireless-day34/gate-run.txt   # 48/80칸 · 0/10 GREEN · 계약 31/31
python3 experiments/wireless/day34/gate34.py --from-json reports/wireless-day34/run.json --method EB_X_ACDGLRS_AR_RA
python3 -m pytest tests/unit/test_rate_anchored.py -q                                    # 22 passed
```

Equipment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · synthetic streams only.

Next episode (#35) question: the only red cell left is savings (10.20 % vs ≥ 20 %)
and the thinnest margin is G2 (2.44 vs 2.5). B5 (three regressed columns at 5 %)
is still almost blind (4.17 %) because the two other bad columns poison the
"quiet background" condition — a robust (median-based) background dispersion
statistic, or a multi-standout path, is the next thing to try.
