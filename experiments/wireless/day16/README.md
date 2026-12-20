# Sequential tests and alpha-spending correction for the Wilson gate (wireless day 16)

Season 2, episode 1. Day 14 proved "≤ 2.0 % per-run failure with 0 failures needs 189 runs
(20.3 min)" with a 95 % Wilson interval, but a CI wants to look at the batches as they
finish and stop early when the verdict is already clear. Every extra look spends α.

This module evaluates six decision rules on the same 8 looks
(`10·20·40·80·120·189·380·765` runs = 1.1–82.2 min, one bench run = 6.4447 s) with an
**exact binomial DP** (no Monte Carlo, no sampling error in the probabilities):

| method | rule |
|---|---|
| `FIXED` | fixed n=189 Wilson 95 % interval, a single look — day 14's proof line (20.3 min) |
| `NAIVE` | no correction: the same 95 % Wilson CI re-read at every batch |
| `OBF` | Lan-DeMets O'Brien-Fleming alpha spending, exact binomial integer boundaries |
| `POCOCK` | Lan-DeMets Pocock alpha spending, exact binomial integer boundaries |
| `SPRT` | Wald SPRT, H0 p=0.5 % vs H1 p=2.0 %, α=β=1 % |
| `ALWAYS` | Beta-mixture e-value (mSPRT): Beta(1/2,1/2) split at θ on both sides; Ville bound keeps α under any number of looks |

```bash
python3 experiments/wireless/day16/sequential_gate.py --json reports/wireless-day16/run.json   # ~0.2 s
python3 experiments/wireless/day16/gate.py --json reports/wireless-day16/gate.json \
    --txt reports/wireless-day16/gate-run.txt                                                 # 6 methods × 8 criteria
python3 experiments/wireless/day16/gate.py --method OBF
python3 -m pytest tests/unit/test_sequential_gate.py -q                                       # 11 passed
```

Environment: Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4. All numbers are an
exact binomial model, not bench measurements. θ = 2.0 %, one-sided α = 2.5 % (95 % interval).

## The run

- **Uncorrected peeking blows up α.** A build right at the threshold p=2.0 % is called
  REFUTED 3.7 % of the time with one look, 11.8 % with 6 batches, 27.0 % if looked at every run.
  Even a healthy p=0.5 % build is blocked 4.4 % of the time at every-run looks. False PROVEN
  on p=2.0 % goes from 2.2 % in the 189-run window to 4.3 % with 8 batches.
- **OBF alpha spending**: boundary false block 2.3 %, false proof 1.5 %; healthy 0.1/0.5 %
  PROVEN 100.0/95.9 %, bad 5/10/70/100 % REFUTED 99.5/100/100/100 %; mean 380.3 runs ·
  40.8 min (50.3 % saved vs fixed 765).
- **Pocock alpha spending**: boundary false block 2.1 %, false proof 1.7 %; healthy
  100.0/96.0 %, bad 99.3/100/100/100 %; mean 312.7 runs · 33.6 min (59.1 % saved).
- **Wald SPRT** (H0 0.5 % vs H1 2.0 %, α=β=1 %): bad 5/10/70/100 % REFUTED 100/100/100/100 %
  (133.8/57.9/10.1/10.0 runs), healthy 0.1/0.5 % PROVEN 100/81.4 % — but because p=2.0 % is
  the alternative, **84.8 % of boundary builds are REFUTED** (fails the gate's α criterion).
- **Always-valid Beta-mixture e-value** (E ≥ 1/α = 40, Ville): boundary false block 0.2 %,
  false proof 0.4 %; even with 189 looks (every run in the 189 window) boundary REFUTED is
  2.50 %, right at the Ville bound; healthy 0.5 % PROVEN 70.7 %, bad 5 % REFUTED 84.2 % —
  slow to prove and to detect.
- **Gate: 38/48 cells pass across 6 methods × 8 criteria. OBF and Pocock are 8/8 GREEN**
  (reference: fixed 765 single look 6/8 — boundary false block 3.8 %, 0 % savings).
- In the 189-run window (6 batches) only: OBF/Pocock boundary false block 1.5/2.2 %
  (uncorrected 11.8 %, fixed 3.7 %), healthy 0.5 % PROVEN stays 38.8 % like fixed
  (61.2 % undecided), 5 % detection 61.1/63.5 % (fixed 73.3 %).

## Files

| file | contents |
|---|---|
| `sequential_gate.py` | 6 methods × 7 builds × 8 looks, exact binomial DP. `--json` writes the report |
| `gate.py` | 6 methods × 8 criteria gate. `--json` · `--txt` · `--method OBF` |
| `../../../../tests/unit/test_sequential_gate.py` | 11 tests: pmf, Wilson, spending, boundaries, SPRT, Ville bound, DP, gate |

Reports go to `reports/wireless-day16/` (git-ignored, same as the other days).
