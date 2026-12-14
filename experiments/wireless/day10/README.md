# 72-hour burn-in and watchdog reset triage (wireless day 10)

A soak is only as good as what it keeps. This run samples a Wi-Fi station for 72 h at 10 s,
five firmware builds, and asks three questions:

* **trend** — does heap free / largest free block / TX queue move, and does the answer survive
  the sampling interval and the window length we chose to judge it with?
* **reset** — every watchdog reset has a cause; which classifier still gets it right when the
  log ring is truncated at the reset?
* **gate** — six release criteria, plus the honest one-sided lower bound on MTBF when a run
  ends with zero resets.

```
python3 experiments/wireless/day10/soak.py --json reports/wireless-day10/soak.json
python3 experiments/wireless/day10/gate.py --all
python3 experiments/wireless/day10/gen_charts.py
python3 -m pytest tests/unit/test_soak.py -q
```

## The run (Linux x86_64, CPython 3.12.16, 3 seeds × 72 h = 216 device-hours)

| build | change | heap KB/h | largest/free at 72 h | TX p99 | resets | MTBF lower (h) | gate |
|---|---|---|---|---|---|---|---|
| A | baseline | −0.2500 | 0.033 | 21.61 | 36 | 4.8 | 2/6 |
| B | `free()` on the retry error path | −0.0100 | 0.020 | 21.64 | 36 | 4.8 | 3/6 |
| C | + slab of fixed 1,610 B buffers | −0.0100 | 0.744 | 18.63 | 30 | 5.6 | 5/6 |
| D | + split the lock (no stall) | −0.0100 | 0.745 | 18.64 | 15 | 10.1 | 5/6 |
| E | + RF hang recovery, BOR, assert | −0.0100 | 0.745 | 18.63 | 0 | 94.8 | 5/6 |

The leak and the fragmentation are separate axes and one does not stand in for the other:
B fixes the slope (−0.250 → −0.010 KB/h) and still dies, because at 72 h the largest free
block is 0.9 KB while 28 KB of free heap is left — the 1,610 B AES buffer has nowhere to go.
C's slab is what moves `largest/free` from 0.020 to 0.744.

Queue p99 barely separates the builds (21.6 → 18.6) because the 60 s rekey/TX collision spike
is 13 % of the samples. The criterion that separates them is the **slope**: 0.060/h in A and B,
0.006/h from C on.

## Reset cause triage over the same 117 resets

| classifier | correct | misattributed | UNKNOWN |
|---|---|---|---|
| last line of the log ring | 45 (38.5 %) | 31 | 41 |
| reset cause register (4 bit) | 69 (59.0 %) | 36 | 12 |
| RETAIN signature (8 counters) + fault replay | 117 (100 %) | 0 | 0 |

A task stall leaves no line of its own: the last thing in the ring is `wlan: tx retry 3/8`,
so 31 of 45 stalls get written down as RF problems. The register knows a watchdog bit, not
which watchdog, and the brown-out flag is already cleared when the boot code reads it.

## What the sampling and the window cost

| interval | rows | device ring (4,096 rows) holds | slope | slope SE | rekey spikes seen |
|---|---|---|---|---|---|
| 10 s | 25,920 | 11.4 h | −0.2500 | 0.00009 | 79.9 % |
| 30 s | 8,640 | 34.1 h | −0.2500 | 0.00016 | 27.6 % |
| 60 s | 4,320 | 68.3 h | −0.2500 | 0.00022 | 12.9 % |
| 300 s | 864 | 341 h | −0.2500 | 0.00051 | 2.6 % |

The slope survives every interval — 72 h is long enough that noise averages out. What does
not survive is *counts of short events*: a 300 s log sees 2.6 % of the 4,320 rekey spikes.
So trend can be judged from a coarse file, but spike counts cannot, and the on-device ring at
10 s only holds 11.4 h of a 72 h run: the soak has to stream.

Window length trades latency against false alarms on the clean build (B, no leak):

| window | first alarm on A | false-alarm windows on B |
|---|---|---|
| 1 h | 1.5 h | 198 / 426 |
| 3 h | 3.0 h | 62 / 138 |
| 6 h | 6.0 h | 0 / 66 |
| 12 h | 12.0 h | 0 / 30 |

The 4.1 h load ripple has a slope of its own; any window shorter than about 1.5 ripples calls
it a leak. 6 h is the shortest window here that is quiet on a clean build.

## The gate, and what "0 resets" is worth

Six criteria: heap slope budget, `largest/free`, TX queue p99 and slope, RSSI step separated
from the environment, reset attribution (0 UNKNOWN, 0 misattributed), and MTBF 90 % lower
bound ≥ 120 h.

E is clean on the first five at 216 h and still red on the last: **0 resets in 216 h is a
94.8 h lower bound, not 216 h.** At 5 seeds (360 h) the same build reads 157.9 h and the gate
is 6/6. A 120 h lower bound needs 274 h of zero-reset evidence — 3.8 seeds of this soak.

| build | gate | what it loses on |
|---|---|---|
| A | 2/6 | heap slope, `largest/free`, queue slope, MTBF |
| B | 3/6 | `largest/free`, queue slope, MTBF |
| C, D | 5/6 | MTBF lower bound |
| E @ 216 h | 5/6 | MTBF lower bound |
| E @ 360 h | 6/6 | — |

## Files

* `soak.py` — the station model (heap leak, fragmentation with a 0.9 KB floor, 60 s rekey/TX
  collision spikes, an AP attenuation step at 30 h), five builds, OLS trend estimation,
  moving-window alarm, three reset classifiers, Type-I censored MTBF bounds, the six-criteria
  gate, and the sampling/window sweeps.
* `gate.py` — CLI over the same report: `--all` prints the A~E matrix, exit 1 when the chosen
  build is not 6/6.
* `gen_charts.py` — six figures from the measured report and the real trace only.
