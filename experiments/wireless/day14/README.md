# Wilson CI release gate: probabilistic failure verdicts and pass criteria (wireless day 14)

Day 13 left a reproducibility gate that only counts five repeats: 0/5 GREEN (ship), 5/5 RED
(deterministic regression), mixed FLAKY. A count is not an estimate. This module replaces it
with a Wilson score interval on the per-run failure rate and a three-value release verdict.

* **Wilson keeps zero honest.** 0/5 is an upper bound of 43.4 %, not 0 %. 0/20 → 16.1 %,
  0/73 → 5.0 %, 0/189 → 2.0 %, 0/765 → 0.5 %, 0/1917 → 0.2 %. The sample size for a
  zero-failure proof of rate ≤ θ is n = z²(1−θ)/θ: 2 % → **189 runs (20.3 min)**, 0.5 % →
  765 (82.2 min), 0.2 % → 1917 (3.43 h) at the day-13 bench run of 6.4447 s.
* **Three-value verdict against θ = 2.0 %.** PROVEN (interval entirely ≤ θ), REFUTED
  (entirely > θ), UNDECIDED (straddles θ). The release gate walks an escalation ladder
  20 → 73 → 189 → 765 → 1917 and stops at the first rung that decides; only PROVEN passes.
  The 5-run PR door blocks on REFUTED and calls 0/5 PROVISIONAL, not green.
* **FLAKY and RED by a second interval.** RED (deterministic) only when the failure-rate
  lower bound is ≥ 95 % — 0 passes in **73 runs** is the cheapest such proof (35 for 90 %,
  381 for 99 %). FLAKY when the upper bound is < 95 %. 5/5 failures only gives a lower
  bound of 56.6 %, so the old gate's RED label was unsupported.
* **What the 5-repeat gate misreads.** With a 10 % intermittent bug it says GREEN 58 % of
  the time; with a 70 % bug it says RED 17 % of the time. Wilson: 100 % REFUTED/FLAKY in
  both cases, RED 0 %.
* **The cost of the boundary.** A build at p = 1.0 % (half the threshold) takes 1178 runs
  and 126.5 min on average and still hits 2.0 % false block; a build right at θ = 2 % is
  refuted 16 % of the time across five looks (6.0 % at the 20-run rung alone) — sequential
  looks inflate the nominal 2.5 % one-sided error.

```text
python3 experiments/wireless/day14/wilson_gate.py --json reports/wireless-day14/gate.json
python3 experiments/wireless/day14/gate.py                      # both policies, all builds
python3 experiments/wireless/day14/gate.py --scn S2 --policy wilson
python3 -m pytest tests/unit/test_wilson_gate.py -q             # 67 passed
```

## The run (Linux x86_64, 4 vCPU, CPython 3.12.16, 2000 builds × 3 seeds)

Each build is simulated as a nested binomial stream: 5 runs for the PR door, then the ladder
blocks to 1917. Numbers are the mean over seeds 14, 28, 42. A healthy build has p ≤ 2.0 %.

| build | p % | legacy G/F/R % | Wilson PROVEN / FLAKY / RED / UNDECIDED % | mean runs | mean min | legacy gate | Wilson gate |
|---|---|---|---|---|---|---|---|
| S0 | 0.1 | 99.5 / 0.5 / 0.0 | 100.0 / 0.0 / 0.0 / 0.0 | 283 | 30.4 | 6/6 | 6/6 |
| S1 | 0.5 | 97.5 / 2.5 / 0.0 | 99.5 / 0.6 / 0.0 / 0.0 | 572 | 61.4 | 5/6 | 6/6 |
| S2 | 1.0 | 95.0 / 5.0 / 0.0 | 93.7 / 2.0 / 0.0 / 4.3 | 1178 | 126.5 | 5/6 | 3/6 |
| S3 | 10 | 58.0 / 42.0 / 0.0 | 0.0 / 100.0 / 0.0 / 0.0 | 47 | 5.0 | 4/6 | 6/6 |
| S4 | 70 | 0.3 / 82.8 / 17.0 | 0.0 / 100.0 / 0.0 / 0.0 | 22 | 2.4 | 4/6 | 6/6 |
| S5 | 100 | 0.0 / 0.0 / 100.0 | 0.0 / 0.0 / 100.0 / 0.0 | 73 | 7.8 | 6/6 | 6/6 |

The six criteria are the right verdict, false block (healthy build REFUTED ≤ 1 %), false
pass (bad build PROVEN ≤ 1 %), the RED/FLAKY label (≥ 95 %), a RED claim not supported by
the data (≤ 1 %), and the mean run time (≤ 120 min). Totals: legacy 30/36, Wilson 33/36.
The legacy red cells: false block S1 (2.5 %) and S2 (5.0 %), decision 42 % and false pass
58 % on S3, RED mislabel 17.0 % and wrong kind 83.0 % on S4. The Wilson red cells are S2
only: proven 93.7 % (< 95), false block 2.0 % (the 20-run first rung's liberal lower bound;
6.0 % at p = 2 %), and 126.5 min over the 120 min budget.

## Sweeps: what moves the number

| sweep | finding |
|---|---|
| true p (0.05 → 100 %) | legacy GREEN = (1−p)^5: 10 % bug passes 58 %, 70 % bug called RED 17 %. Wilson: PROVEN 100 % at 0.1 %, 94 % at 1 %, 0 % from 5 %; FLAKY 100 % at 5–70 %; RED only at 95 %+ (6.8 % at 95 %, 100 % at 100 %). At p = 2 % (exactly θ): refuted 16.1 % (multi-look), unproven 79.5 % |
| fixed n (20/73/189/765/1917) | p = 0.5 %: PROVEN at 189 38.8 %, 765 95.9 %, 1917 100 %. p = 1 %: 15.0 / 50.2 / 94.8 %. p = 5 %: REFUTED 26.4 % at 20 → 73.3 % at 189 → 100 % at 765. p = 2 %: refuted 6.0 % at 20, 2.8 % at 1917 (fixed n; the ladder adds them up to 16 %) |
| threshold θ (z=95 %) | 0.2 % → 1917 runs (3.43 h) · 0.5 % → 765 (82 min) · 1 % → 381 (41 min) · 2 % → 189 (20.3 min) · 5 % → 73 (7.8 min) · 10 % → 35. z=90/99 % on 2 %: 133 / 326 runs |
| deterministic proof | all-fail runs needed for a lower bound ≥ θ_det: 50 % → 4 · 80 % → 16 · 90 % → 35 · 95 % → 73 · 99 % → 381. P(RED) at p = 70 %: legacy n=5 16.8 %, Wilson n=73 4.9×10⁻¹⁰ |
| escalation cost | S0 stops at 189 (83.7 %) or 765 (16.3 %) → 30.4 min. S1: 189 40.0 % / 765 55.9 % / 1917 3.6 % → 61.4 min. S2: 1917 44.9 % → 126.5 min. S3: 20 60.6 % / 73 34.6 % → 5.0 min. S4: 20 96.3 % → 2.4 min. S5: 73 100 % → 7.8 min |

## Files

* `wilson_gate.py` — Wilson interval, `min_n_zero`, `min_n_deterministic`, the three-value
  verdict, RED/FLAKY kind, the legacy count rule, the ladder walk, the six builds, the Monte
  Carlo run, the six gate criteria and five sweeps.
* `gate.py` — CLI over the same report: both policies or one, `--scn S2`, exit 1 when the
  chosen build is not full score, exit 0 when the reference S0 is 6/6.
* `gen_charts.py` — six figures from the measured report only (copy lives in
  `work/tistory-wireless-day14/` for the article build).
