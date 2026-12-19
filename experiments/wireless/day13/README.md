# HIL automation bench: power cycle, relay/USB reset, firmware flash, reproducibility gate (wireless day 13)

A HIL bench looks like a loop anyone can write: flash, then repeat N times *reset → wait for
the boot banner → run the test*, and let a reproducibility gate turn the N results into a
verdict. Three physical facts decide whether that loop tells the truth about the firmware.

* **A reset is something the rail does, not something the script asks for.**  After the
  relay opens, the bulk capacitance holds the rail above brown-out for a while
  (600 ± 45 ms).  A relay off-time shorter than the discharge leaves the DUT running: no
  boot banner, a 5 s timeout, and a bench that is fine 81 % of the time looks like a flaky
  firmware bug.  The 0.2 % gate is met from about 730 ms on.
* **What the reset clears is layered.**  A DTR toggle (soft reset) clears RAM; a USB hub
  port power cycle only re-enumerates the bridge; a hardware latch set by the previous
  run's negative test survives both.  Only a cold power cycle (rail below brown-out) clears
  it.  Reuse the latch and run 2–5 fail every time: the gate reports FLAKY on healthy
  firmware (80 % of runs start with the stale latch).
* **A flash is verified only when you read it back.**  A 512 KiB image is 64 × 8 KiB blocks
  over a 921 600 8N1 bootloader: 5.69 s a pass.  Each block fails to write with 5 × 10⁻⁴ —
  3.15 % of images are corrupted.  Without verify that image reaches the boot and the run
  fails as if the firmware were broken (the gate prints RED, "deterministic regression").
  Readback verify doubles the flash to 11.38 s and catches every one; one retry costs 0.37 s
  on average and takes an exhausted flash from 3.15 % to 0.099 %.
* **The reproducibility gate only sees PASS/FAIL.**  5 repeats: all pass GREEN, all fail RED
  (deterministic regression), mixed FLAKY.  Every bench fault above walks into one of those
  buckets as if it were firmware unless the failure cause is recorded next to the verdict.

```text
python3 experiments/wireless/day13/hil_auto.py --json reports/wireless-day13/hil.json
python3 experiments/wireless/day13/gate.py               # matrix, S0 must be 6/6
python3 experiments/wireless/day13/gen_charts.py
python3 -m pytest tests/unit/test_hil_auto.py -q         # unit tests for the model
```

## The run (Linux x86_64, 4 vCPU, CPython 3.12.16, 600 jobs × 3 seeds)

Each job = one flash + 5 repeats of reset → boot → precheck → test.  600 jobs per scenario
per seed 13, 26, 39; numbers below are the mean over the three seeds.  A healthy firmware is
assumed in every scenario: anything that is not GREEN is the bench's own doing.

| scenario | set-up | cold boot % | latch % | flash escape % | timeout % | not GREEN % (G/F/R) | cycle s | gate |
|---|---|---|---|---|---|---|---|---|
| S0 | nominal: relay 1500 ms, verify, handshake | 0.00 | 0.0 | 0.00 | 0.00 | 0.0 (100/0/0) | 43.95 | 6/6 |
| S1 | relay off 640 ms | **18.66** | 0.0 | 0.00 | 0.00 | **64.6** (35.4/64.6/0) | 39.75 | 4/6 |
| S2 | USB hub port power reset only | 0.00 | **80.0** | 0.00 | 0.00 | **100.0** (0/100/0) | 25.04 | 4/6 |
| S3 | flash without verify | 0.00 | 0.0 | **3.17** | 0.00 | **3.2** (96.8/0/3.2) | 37.90 | 4/6 |
| S4 | fixed sleep 2.0 s instead of handshake | 0.00 | 0.0 | 0.00 | **0.32** | **1.6** (98.4/1.6/0) | 49.40 | 3/6 |
| S5 | reference: relay off 800 ms | 0.00 | 0.0 | 0.00 | 0.00 | 0.0 (100/0/0) | 40.45 | 6/6 |

S1 sits at 18.66 % because the discharge time is normal(600, 45) ms and 640 ms is only
0.89 σ above the mean.  S2 passes run 1 and fails runs 2–5 (the latch) — a saw-tooth that the
gate can only call FLAKY.  S3's corrupt images reach the boot in all five repeats, so the
whole job is RED.  S4 loses the slow 0.37 % boot tail and pays 49.40 s for its fixed sleep.

## Sweeps: what moves the number

| sweep | finding |
|---|---|
| relay off-time | 450 ms 100 % · 500 98.2 % · 550 85.6 % · 600 49.8 % · 640 17.4 % · 700 1.0 % · 750 0.20 % · 800 0.0 % · 1000 0.0 % · 1500 0.0 %.  The 0.2 % gate is a z = 2.878 tail → **730 ms** |
| reset kind (from a dirty latch) | none 0.0 % · DTR toggle 0.0 % (0.33 s) · USB port power 0.0 % (1.80 s) · relay 640 ms 81.0 % (1.53 s) · relay 800 ms 100.0 % (1.69 s) · relay 1500 ms 100.0 % (2.39 s) |
| flash | write only: 3.00 % escape, 5.69 s · + verify: 0 % escape, 2.85 % caught, 11.38 s · + 1 retry: 0.07 % exhausted, 11.75 s · + 2 retries: 0.00 % (theory 0.003 %), 11.71 s |
| boot wait | fixed 0.8/1.0/1.2/1.5/2.0/3.0/5.0 s → false fail 60.8/34.6/16.6/4.6/0.40/0/0 %, job 31.4/37.7/42.3/46.3/49.6/54.7/64.7 s.  Handshake at the same ceiling has the same false fail and a flat job time 31.1→44.3 s (mean wait 0.89 s) |
| repeat count N | an intermittent bug at p = 5 / 10 / 20 % is seen at least once in N = 5: 22.6 / 41.0 / 67.2 %; at N = 20: 64.2 / 87.8 / 98.8 % |

The boot-wait row is the one people get wrong.  A fixed sleep and a handshake timeout at the
same ceiling have the *same* false-fail rate — the difference is that the sleep always waits
the full ceiling (2.0 s → 49.6 s per job) while the handshake proceeds the moment the banner
arrives (mean 0.89 s, 44.2 s per job at a 2 s timeout, 44.3 s at 5 s).  A sleep of 2.14 s is
the smallest fixed wait that would meet the 0.2 % gate.

## The gate, and why the red cells differ

Six criteria: cold-boot failures ≤ 0.2 %, runs started with a stale latch ≤ 0.2 %, corrupted
images escaping an unverified flash ≤ 0.2 % of jobs, slow-boot timeouts ≤ 0.2 %, healthy
jobs whose reproducibility verdict is not GREEN ≤ 1 %, mean job cycle ≤ 45 s.

| scenario | gate | red cells |
|---|---|---|
| S0, S5 | 6/6 | — |
| S1 | 4/6 | `cold_boot`, `false_verdict` |
| S2 | 4/6 | `state_leak`, `false_verdict` |
| S3 | 4/6 | `flash_escape`, `false_verdict` |
| S4 | 3/6 | `boot_timeout`, `false_verdict`, `cycle_s` |

The shared `false_verdict` cell says the bench produced a verdict on healthy firmware at
all; the other cell names the knob: off-time (S1), reset kind (S2), verify (S3), wait policy
(S4).  Failures also carry a cause (`no_boot`, `state_leak`, `flash_escape`, `boot_timeout`)
— all four are bench causes, so a verdict can be triaged without guessing.

## Files

* `hil_auto.py` — constants and the six scenarios; normal discharge, lognormal boot time,
  block-wise flash corruption with verify/retry, per-run reset/boot/precheck/test state
  machine with a hardware latch, job verdict, the six-criteria gate, and five sweeps.
* `gate.py` — CLI over the same report: `--scn S4`, exit 1 when the chosen scenario is not 6/6.
* `gen_charts.py` — six figures from the measured report only.
