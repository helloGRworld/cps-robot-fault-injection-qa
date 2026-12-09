# OTA rollback & secure boot checks (wireless day 7)

Simulates one firmware update on an A/B layout and classifies the outcome for
every point in the update timeline where power can be cut, then runs a real
signature verifier against seven tampered images.

* `sim.py` — update state machine (in-place, A/B, trial boot, atomic vs. torn
  metadata, boot-counter placement), cut-point sweep, 3 % cut probability runs,
retry-limit sweep, 20 s brownout runs.
* `secureboot.py` — 512 KiB image, ECDSA P-256 / RSA-2048 signatures, four
  verifier policies, seven attacks (payload flip, header edit, truncation,
  signature bit flip, other-device image, downgrade, hash recompute).
* `gate.py` — turns the two reports into pass/fail criteria (brick, boot loop,
  torn metadata, false rollback, intermittent-image escape, attack rejection,
  downgrade rejection, verification budget).
* `gen_charts.py` — figures from the measured reports.

```
python3 sim.py --json reports/sim.json
python3 secureboot.py --json reports/secureboot.json
python3 gate.py            # exit 1 when a criterion fails
```
