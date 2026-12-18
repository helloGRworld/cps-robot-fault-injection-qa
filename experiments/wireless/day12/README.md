# Host bus contention and log timestamp sync (wireless day 12)

A wireless firmware bench reads its log over the same host that runs the radio. UART carries
the console log, SPI moves the radar/coexistence traffic, SDIO moves the WLAN data. Two
different failures hide behind "the log is wrong":

* **Bus occupancy is not latency.** A bus can sit under a 60 % budget and still stall the
  logger for 25 ms at a time if the occupancy arrives in one long burst; the same 40 % cut
  into 0.5 ms slices barely delays a line. What the logger feels is the length of the block
  in front of it, not the average share of the second.
* **A timestamp is taken with the device clock, at enqueue time.** The host sees the line
  after the queue wait, after the UART serialisation and after the USB bridge polled the
  bytes. The device clock also drifts from the host clock:

      offset(t) = 431.7 ms + drift_ppm * t + queue_wait + 6.944 ms + usb_poll (0–1 ms)

  A one-shot calibration at boot removes only the first term. A 1 Hz hardware sync pulse
  measures the first two; the line can carry the queue wait the device measured; the
  serialisation is a known constant. What remains is the USB poll jitter.

```text
python3 experiments/wireless/day12/bus_sync.py --json reports/wireless-day12/bus.json
python3 experiments/wireless/day12/gate.py               # matrix, S0 must be 6/6
python3 experiments/wireless/day12/gen_charts.py
python3 -m pytest tests/unit/test_bus_sync.py -q         # 46 passed
```

## The run (Linux x86_64, 4 vCPU, CPython 3.12.16, 600 s × 3 seeds)

Log lines are a Poisson stream at 20 Hz, 80 bytes each, on a 115200 8N1 console: one line
takes 6.944 ms on the wire. The ring holds 4,096 B (51 lines). The DUT timestamps at enqueue
with a 1 ms tick, reports the measured queue wait, and toggles a sync pulse once per second
that the host captures with 1 ms resolution. A bus block stops a line from *starting*; once
the UART has it on the wire it finishes.

| scenario | bus | occupancy | loss | queue p99 | resid p99 (M3) | gate |
|---|---|---|---|---|---|---|
| S0 | normal | UART 13.9 · SPI 4.0 · SDIO 4.0 % | 0.00 % | 9.2 ms | 8.7 ms | 6/6 |
| S1 | log storm, 250 Hz for 8 s every 30 s | UART 37.2 % | 37.88 % | 358.1 ms | 357.6 ms | 3/6 |
| S2 | SPI burst 36 ms / 50 ms | SPI 72.0 % | 0.00 % | 52.6 ms | 52.0 ms | 3/6 |
| S3 | SDIO burst 25 ms / 45 ms | SDIO 55.6 % | 0.00 % | 37.2 ms | 36.7 ms | 4/6 |
| S4 | drift 150 ppm, sync once at boot | UART 13.9 % | 0.00 % | 9.2 ms | 89.3 ms | 3/6 |
| S5 | reference, drift 40 ppm | UART 13.9 % | 0.00 % | 9.2 ms | 8.7 ms | 6/6 |

S3 sits inside the 60 % occupancy budget at 55.6 % and still goes red: its 25 ms blocks
push the p99 wait to 37.2 ms. S2 is over budget (72.0 %) and pays 52.6 ms. Same zero loss,
two different red cells.

## Five ways to put a host time on a line (p99 residual, ms)

| scenario | M0 none | M1 boot once | M2 line regression | M3 1 Hz pulse | M4 M3 + queue wait |
|---|---|---|---|---|---|
| S0 | 439.09 | 7.29 | 8.37 | 8.68 | 1.34 |
| S1 | 438.67 | 357.10 | 250.66 | 357.62 | 1.35 |
| S2 | 438.47 | 33.38 | 35.65 | 52.00 | 1.35 |
| S3 | 438.79 | 24.95 | 27.58 | 36.71 | 1.35 |
| S4 | 520.57 | 88.40 | 8.37 | 89.30 | 89.53 |
| S5 | 455.44 | 23.28 | 8.36 | 8.67 | 1.34 |
| S4 + 1 Hz pulse | 520.53 | 88.27 | 8.23 | 8.52 | 1.35 |

M4 leaves 1.34–1.35 ms on every bus-loaded scenario — the USB poll jitter and the 1 ms
timestamp tick, nothing else. S4 is the exception that proves the rule: with only a boot
calibration the 150 ppm drift is 89.5 ms no matter how well the queue wait is known; turn the
1 Hz pulse on and the same hardware drops to 8.52 ms (M3) / 1.35 ms (M4), drift estimate
error 0.02 ppm.

## What moves the number

| sweep | finding |
|---|---|
| console baud (same S1 storm) | 57.6k 59.41 % · 115.2k 37.75 % · **230.4k 0.30 %** · 460.8k 0.00 % · 921.6k 0.00 % loss — 230.4k carries 21,600 B/s against a 23,040 B/s line, 94 % busy during the storm, and still drops 0.30 % |
| ring buffer (S1) | 1 KB 39.26 % → 64 KB 7.98 % loss, but max wait 0.08 s → **5.84 s**. A bigger buffer converts loss into latency, it does not add throughput |
| burst length at 40 % duty | 0.5 ms 8.0 → 10 ms 15.0 → 20 ms 23.2 → 30 ms 32.9 ms queue p99. Occupancy is 40.0 % in every row; only the block length changed |
| clock drift | one-shot calibration: 25 ppm 15.6 → 50 ppm 30.3 → 200 ppm 119.2 ms p99; with the 1 Hz pulse: 8.4–8.8 ms across the whole 0–200 ppm range, drift error ≤ 0.08 ppm |
| sync interval (150 ppm) | 0.25 s 8.51 ms … 60 s 8.64 ms (10 anchors, drift error 0.40 ppm). One pulse a minute is enough; the pulse does not need to be 1 Hz |

## The gate, and why the red cells differ

Six criteria: max bus occupancy ≤ 60 %, log loss ≤ 0.1 %, queue wait p99 ≤ 20 ms, residual
p99 after the 1 Hz pulse (M3) ≤ 15 ms, drift estimate error ≤ 10 ppm, sync gap ≤ 2 s.

| scenario | gate | red cells |
|---|---|---|
| S0, S5 | 6/6 | — |
| S1 | 3/6 | `log_loss`, `queue_p99`, `resid_p99` |
| S2 | 3/6 | `bus_occ`, `queue_p99`, `resid_p99` |
| S3 | 4/6 | `queue_p99`, `resid_p99` |
| S4 | 3/6 | `resid_p99`, `drift_err`, `sync_gap` |

The score says how bad it is; the red cell names what to change. S1 is a throughput problem
(raise the baud), S2 a duty problem (shorten the blocks or raise the budget), S3 a burst
length problem that the occupancy budget cannot see, S4 a sync cadence problem where the bus
is completely innocent.

## Files

* `bus_sync.py` — constants and the six scenarios, block merging and next-free-start, the
  Poisson log stream, the enqueue/drain/drop ring simulation, DUT clock + 1 ms tick + USB
  poll, five sync methods, the six-criteria gate, and five sweeps.
* `gate.py` — CLI over the same report: `--scn S2`, exit 1 when the chosen scenario is not 6/6.
* `gen_charts.py` — six figures from the measured report only.
