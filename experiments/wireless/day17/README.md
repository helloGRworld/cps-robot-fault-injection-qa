# Multiple metrics × sequential tests: Bonferroni, Holm, Benjamini-Hochberg (FDR) with alpha spending (wireless day 17)

Season 2, episode 2. Day 16 spent α across 8 looks of **one** metric (per-run failure rate).
A wireless FW release gate judges M = 6–12 metrics at once (CRC error rate, jitter, drop,
retransmit, boot failure, log loss, HIL leak, heap leak, OTA rollback, key exchange, state
transition, timeout) and blocks the build if **any** one crosses θ = 2.0 %. This module counts
how far the family-wise error (FWER) explodes under M metrics × 8 looks, and puts three
multiple-testing corrections (Bonferroni, Holm step-down, Benjamini-Hochberg FDR) on top of
day 16's alpha spending (O'Brien-Fleming, Pocock) with exact binomial integer boundaries.

The 8 looks are day 16's (`10·20·40·80·120·189·380·765` runs = 1.1–82.2 min at 6.4447 s/run),
θ = 2.0 %, one-sided α = 2.5 %. The run is a fixed-seed Monte Carlo (60,000 reps per setting,
seed 20261221) for the M×ρ grid, paired with exact binomial DP for the boundaries and for the
M=1 check. ρ = 0.5 is a common-shock model (run-level shock Q = ρp/(1−p+ρp), otherwise an
independent own failure e = (p−Q)/(1−Q)), giving an exact pairwise correlation ρ.

| rule | correction | error |
|---|---|---|
| `SINGLE` | one-sided α = 2.5 % on every metric, single look at 765 runs | FWER (uncorrected) |
| `NAIVE` | no correction, 8 looks (`k ≥ KCRIT[n]` per metric) | FWER (uncorrected) |
| `BONF_OBF` | Bonferroni level α/M × O'Brien-Fleming alpha spending | FWER |
| `HOLM_OBF` | Holm step-down (rank j: α/(M−j+1)) × O'Brien-Fleming | FWER |
| `BH_POCOCK` | Benjamini-Hochberg (rank j: jα/M) × Pocock alpha spending | FDR |
| extras | `BONF_POCOCK`, `HOLM_POCOCK`, `BH_OBF` — the 3 corrections × 2 spending functions grid | reference |

Scenarios (M = 12 full set; bad metrics = retransmit for S2/S3, retransmit·jitter·drop for S4/S5):
S0 all healthy 0.5 % · S1 boundary 2.0 % · S2 one bad 5 % · S3 one bad 10 % · S4 three bad 5 % ·
S5 three bad 10 %. M sweep = 1·4·6·8·12 (columns of the M=12 sample, bad metrics first). The
decision stops at the first look with any rejection (REFUTED) and otherwise ends at 765 runs
(PROVEN).

```bash
python3 experiments/wireless/day17/multi_sequential_gate.py --json reports/wireless-day17/run.json   # ~24 s
python3 experiments/wireless/day17/gate.py --from-json reports/wireless-day17/run.json \
    --json reports/wireless-day17/gate.json --txt reports/wireless-day17/gate-run.txt               # 5 rules × 8 criteria
python3 experiments/wireless/day17/gate.py --from-json reports/wireless-day17/run.json --method BH_POCOCK
python3 -m pytest tests/unit/test_multi_sequential_gate.py -q                                       # 10 passed (< 1 s)
```

Environment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4. Boundary and check values are
an exact binomial DP; verdict probabilities are a fixed-seed model calculation, not bench
measurements.

## The run

- **Uncorrected α explodes with M and with looks.** On the boundary build (all metrics p=2.0 %,
  ρ=0) SINGLE goes 2.3 → 8.7 → 12.7 → 16.7 → **23.8 %** for M = 1·4·6·8·12 and uncorrected
  8-look NAIVE goes 7.6 → 27.1 → 37.9 → 47.1 → **61.5 %**. The exact M=1 rejection rate
  q (SINGLE 2.259 %, NAIVE 7.654 %) put through 1−(1−q)^M gives 23.98 % and 61.54 %.
  At ρ = 0.5 the common shock pulls them down to 14.7 % and 40.0 %; still 4 in 10 boundary
  builds are blocked by NAIVE.
- **The three corrections hold the error budget.** Across M = 1…12 and ρ = 0/0.5, edge FWER is
  1.3–2.4 % for BONF·HOLM and 1.8–2.4 % for BH×Pocock; on the healthy build (S0, 0.5 %) all
  three block 0.0 % (NAIVE 1.5 % at ρ=0, 1.1 % at ρ=0.5); partial-bad FWER and FDR are 0.0 %.
- **Power and cost.** 1-of-12 bad at 5 % (S2): minimum power 96.6 % (BONF·HOLM×OBF), 95.4 %
  (BH×Pocock); 3-of-12 bad at 5 % (S4): 99.6–99.8 %. Mean runs over the 6 scenarios at M=12
  save 27.8 % (BONF·HOLM×OBF, worst ρ) and 44.8 % (BH×Pocock) against the single fixed 765-run
  look (ρ=0: 29.5 % and 46.2 %).
- **Correction × spending grid (M=12, ρ=0).** Edge FWER 2.4 for all six; 1-bad 5 % power 96.9
  (OBF) vs 95.6 (Pocock); 3-bad 5 % rejected fraction 64.0 (BONF·HOLM×OBF) · 55.2
  (BH×Pocock) · 69.4 (BH×OBF) · 50.8 (BONF·HOLM×Pocock); savings 29.5–29.7 (OBF) vs 46.1–46.2
  (Pocock).
- **Boundaries (M=12, 765 runs, exact integer k).** Uncorrected k≥24 · OBF α/12 k≥28 · OBF α
  k≥24 · Pocock α/12 k≥29 · Pocock α k≥25. First-look profile OBF α/12 `[10,12,16,20,21,20,22,28]`,
  Pocock α/12 `[4,5,7,8,10,13,18,29]`. Holm×OBF equals Bonferroni×OBF in every cell because of
  the discrete boundary (α/12, α/11, α/10 all k≥28; k=27 only at α/7). Comparing p-values directly
  with the Pocock budget α·f(t) overshoots (single-metric rejection 3.31 %), hence the exact
  binomial integer boundary instead (Pocock α 2.15 %).
- **Correlation sweep (M=12, ρ = 0 → 0.9).** Boundary FWER: SINGLE 23.8 → 19.4 → 15.2 → 10.0 →
  6.5; NAIVE 61.5 → 50.7 → 40.7 → 28.8 → 20.0; BONF·HOLM 2.5 → 2.1 → 1.8 → 1.3 → 0.7; BH×Pocock
  2.5 → 2.2 → 1.9 → 1.6 → 1.5. 3-bad 5 % rejected fraction rises 64.0 → 87.4 (BONF·HOLM) and
  55.2 → 86.5 (BH×Pocock).
- **Power sweep (M=12, 1 bad, ρ=0, p_bad 3/4/5/10 %).** SINGLE 44.1/91.0/99.5/100;
  NAIVE 51.8/91.6/98.4/99.1; BONF·HOLM 16.6/71.0/96.8/100; BH×Pocock 13.6/65.6/95.5/100.
- **Gate: 35/40 cells pass across 5 rules × 8 criteria. BONF_OBF, HOLM_OBF and BH_POCOCK are
  8/8 GREEN** (the three reference rules are 8/8 too). SINGLE 5/8 (edge 23.8 %, budget 82.2 min,
  savings 0 %), NAIVE 6/8 (edge 61.5 %, healthy-blocking 1.5 %).

## Files

| file | contents |
|---|---|
| `multi_sequential_gate.py` | M sweep × ρ × 6 scenarios × 8 rules; exact binomial boundaries + 60,000-rep common-shock Monte Carlo. `--json` writes the report |
| `gate.py` | 5 rules × 8 criteria gate (3 reference rules). `--from-json` · `--json` · `--txt` · `--method BH_POCOCK` |
| `../../../../tests/unit/test_multi_sequential_gate.py` | 10 tests: constants, k boundaries, spending, exact boundaries, shock correlation, MC counts, reject masks, exact DP / analytic FWER, evaluate_method, gate |

Reports go to `reports/wireless-day17/` (git-ignored, same as the other days).
