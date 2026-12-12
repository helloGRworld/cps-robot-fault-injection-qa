# Persistence & paired history for a wireless device (wireless day 9)

Long-lived state, asked three ways: did every event run exactly once (**control**), did the
fields that must survive a suspend survive while the ones that must not were reset
(**persistence**), and do two histories that end at the same declared state produce the same
future (**events**)? A 10 minute TWT session at 586 suspends answers all three, and a release
gate folds the answers into six criteria.

* `persistence.py` — discrete-event model of a station (TWT power save 8 ms / 1,024 ms, AP
  group rekey every 60 s with jitter, one roam at 300 s, an app control channel every 3 s, a
  driver retry queue replayed on resume). Five resume policies A~E, the field classification,
  the paired-history harness with state injection, a negative control and a snapshot
  corruption sweep.
* `gate.py` — six release criteria (PN reuse, duplicate execution, stale transient flag,
  MIC failures outside the transition, paired-history divergence, wake p95) and exit 1 when
  any of them fails.
* `gen_charts.py` — six figures from the measured report and the real trace only.

```
python3 experiments/wireless/day9/persistence.py --json reports/wireless-day9/persistence.json
python3 experiments/wireless/day9/gate.py --all --json reports/wireless-day9/gate.json
python3 experiments/wireless/day9/gen_charts.py
python3 -m pytest tests/unit/test_persistence.py -q
```

## What the run says (Linux x86_64, CPython 3.12.16, 3 seeds × 10 min, 586 resumes per run)

| policy | resume strategy | PN reuse | dup exec | stale flag | MIC | paired | gate |
|---|---|---|---|---|---|---|---|
| A | nothing kept, re-derived from the beacon | 3,507 | 597 | 0 | 32 | 0/10 | 4/6 |
| B | one flat struct snapshot, transient included | 0 | 597 | 1,459 | 2,998 | 6/10 | 2/6 |
| C | PERSIST set only, duplicate window in RAM | 0 | 597 | 0 | 32 | 10/10 | 4/6 |
| D | PERSIST set + persisted duplicate high-water | 0 | 0 | 0 | 32 | 0/10 | 6/6 |
| E | D + CRC'd snapshot + PN floor page | 0 | 0 | 0 | 32 | 0/10 | 6/6 |

Each axis catches a failure the others miss: A reuses 3,507 PNs while the paired history
reports 0/10 (its leak is erased at every resume), and C never reuses a PN while all 10 pairs
diverge. B is the one that looks fine on PN and dies on the stale flag — 121 MIC failures in
the 60 s after a single lost rekey completion, against 2 for D.

Snapshot corruption (one flipped bit, 0.5 % of suspends): D reuses 99 PNs, E 0. At 2 % D is at
309 and E still 0 — the CRC and the PN floor page are what make D a release candidate rather
than just a green test run.
