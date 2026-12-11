# STRIDE / TARA threat model for a wireless device (wireless day 8)

Turns one firmware release question — *which threats does this gate actually cover?* —
into numbers: a 12-element DFD with 4 trust boundaries, 28 STRIDE threats, a TARA
score per threat, two gate sets, and a detection run per attack path.

* `threat_model.py` — DFD model, 28 threats across four axes (radio encryption,
  secure boot, privilege control, vulnerability checks), attack-potential →
  feasibility, weighted impact → risk band, coverage per gate, greedy
  risk-per-second ordering, and the 5-seed × 60-attempt detection run.
* `gate.py` — six release criteria (critical mapping, risk-weighted coverage,
  STRIDE completeness, worst-case detection floor, runtime budget, risk per minute)
  and exit 1 when any of them fails.
* `gen_charts.py` — six figures from the measured report only.

```
python3 experiments/wireless/day8/threat_model.py --json reports/wireless-day8/threat_model.json
python3 experiments/wireless/day8/gate.py            # exit 1 when a criterion fails
python3 experiments/wireless/day8/gen_charts.py
```

## What the run says (Python 3.12.16, Linux x86_64)

| | legacy gate (8 tests) | TARA gate (15 tests) |
|---|---|---|
| threats mapped | 9 / 28 (32.1 %) | 20 / 28 (71.4 %) |
| risk-weighted coverage | 27.5 % | 65.1 % |
| critical covered | 2 / 4 | 4 / 4 |
| high covered | 3 / 17 | 9 / 17 |
| unmapped STRIDE categories | E, R, S | none |
| runtime | 1,745 s | 2,405 s |
| risk points per minute | 3.35 | 5.75 |
| release gate | 1 / 6 criteria | 6 / 6 criteria |

Four TARA-ordered test cases (400 s) already cover 31.2 % of the total risk —
more than the eight legacy tests (29.1 min, 27.5 %). Impact-only ranking keeps
only 4 of the TARA top-10, so severity alone gets the test order wrong.

Detection: of the 21 critical/high paths, the legacy gate fires on 6, the TARA
gate on 14. A path with no mapped test reports 0/300, and its Wilson 95 % upper
bound is 1.3 % — "not seen" is not "cannot happen". Raising attempts on a race
path (T04) moves the floor only from 9.3 % to ~16 %, because what is missing is
the trigger, not the sample size.
