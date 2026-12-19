# Wireless FW QA #1–#5 — layer, order, nonce, power save and roam

The first five episodes of the wireless FW QA series asked one question before asking
for more tests: **where do you put the judgment point?** Each episode is a small
deterministic simulator; together they are the layer foundation that the later days
(6–13, in the sibling folders) build on.

**Provenance.** These are the original episode scripts copied into the repository as
an archive. Only the module filenames, the output-path handling and the run examples
were changed. Nothing here is vendor code, an internal number, or a link to the
articles. Day 2's six gate criteria were already inside its script; the day 1 and
day 3–5 criteria were published with the episodes and are collected in `gate.py`.

All runs use simulated time and fixed seeds — the same checkout and seed give the
same numbers. Measured on Linux x86_64 · CPython 3.12.16 with numpy.

| # | episode | module | the question | the result that stuck |
|---|---|---|---|---|
| 1 | 4 layers: PHY · MAC · Driver · SDK | `day1_layer_faults.py` | when ping, throughput and delivery all pass, which layer actually moved? | PHY CRC 2 → 341 frames and MAC access p95 4.1 → 20.8 ms while all three naive checks stay green; only driver (queue drop 456) and SDK (96 deadline misses) turn the delivery check red |
| 2 | Disassociation order (Kr00k-style) | `day2_disassoc_order.py` | zero the key before or after the TX flush? | zero-before-flush leaks **9,347** zero-key frames (67.5 % of events) vs **0** for gate → DMA → flush → zero; early ACK leaks 174, work-queue defer 9,381 |
| 3 | Rekey PN reset & replay counter | `day3_rekey_pn.py` | same-key reinstall resets PN on one side | A: 31,200 nonce reuse, 300/300 replay accepted, app 100 %. B: replay 300/300. C: 74.0 % delivery, 15 s blackout. D (duplicate msg3 ignored): clean |
| 4 | Power-save return & GTK sync | `day4_power_save_gtk.py` | connection alive, group key stale | A zombie 3,540 s (98.3 %), ARP 1.7 %, ping 100 %; B 68 s; C 2 s; D 0 |
| 5 | Handover & beacon loss | `day5_handover_beacon.py` | which roaming parameter moves the blackout | A 489 ms (24-frame burst), B 1,325 ms (712 ms cancelled scans), C 3,815 ms, D 49 ms with pre-scan + FT |

## 1. Four layers, one fault at a time (`day1_layer_faults.py`)

256 B telemetry at 100 Hz for 60 s (6,000 frames), five seeds. One fault is enabled
per scenario: PHY bit error rate ×140, MAC contention/collision, driver SDIO stall
(700 ms every 5 s, queue 32), SDK event-loop stall (80 ms every 2.5 s).

The three app-facing checks (`ping`, `throughput`, `telemetry`) pass on the PHY and
MAC rows — a 100× CRC increase and a 4× p95 increase hide behind retries and a 25 ms
ping budget. The layer counters do not: `crc_frames`, `retried`/`access_p95`,
`driver_drop`/`burst`, `timeouts`. `gate.py` applies the episode's layer criteria
(CRC ≤ 10× normal, retry ≤ 10 %, access p95 ≤ 10 ms, queue drop 0, burst ≤ 2 frames,
deadline misses ≤ 0.5 %) and names the layer that moved (5/6 PHY, 5/6 MAC, 3/6 driver,
4/6 SDK, baseline 6/6).

## 2. Disassociation order (`day2_disassoc_order.py`)

One disassociation event expanded into a firmware timeline: event → key-zero write →
host flush command → MAC teardown → in-flight A-MPDU drain. A frame that starts after
the key is zeroed is encrypted with the zero key. Variant A zeroes first and leaks;
B gates TX, waits for DMA, flushes, then zeroes and leaks nothing; C mistakes the
flush ACK for DMA completion; D defers the flush to a work queue; E is the reference
with an empty residual queue.

The extra wait needed after the flush ACK to close C's window is **0.14 ms** (the
DMA tail is 0.09 ms). E shows the trap: zero leaks because the queue is empty, yet
the ordering criteria (G2, G3, G5) are still red — the bug is the order, not the
queue depth.

## 3. Rekey PN reset & replay counter (`day3_rekey_pn.py`)

300 s at 200 fps (60,000 frames), a key event every 30 s; 60 % of them are a
retransmitted msg3 (same key reinstalled). A resets PN and the receive counter
(nonce reuse + replay), B resets only the receive counter (replay accepted), C resets
only TX PN (frames are silently dropped until the 15 s watchdog reconnects), D
ignores a duplicate msg3. The app-delivery criterion passes for A — the regression is
invisible without the PN and replay counters.

## 4. Power-save return & GTK sync (`day4_power_save_gtk.py`)

One hour, TWT/PSM awake window 8 ms every 512 ms, group rekey every 60 s with three
msg1 attempts. A device that only counts MIC failures goes zombie: group traffic
fails (ARP 1.7 %) while unicast ping stays at 100 %, so the link looks connected. B
reconnects on ARP timeout (1.2 s per miss), C re-requests the GTK on the first MIC
failure (40 ms), D never sleeps. The sleep-period sweep makes the same point:
128 ms → 79.7 % missed rotations, 512 ms → 96.6 %, 4,096 ms → 100 %.

## 5. Handover & beacon loss (`day5_handover_beacon.py`)

A 70 s walk down a 48 m corridor with a 10 s pause at 20 m between two APs (40 m
apart, different channels), three interference bursts, AR(1) fast noise and slow
shadowing. A (sticky), B (default), C (ping-pong) change the thresholds; D keeps B's
thresholds and changes the procedure (background pre-scan + FT). A, B and C score
1/6, 0/6 and 0/6; only D scores 6/6 (single blackout 19 ms, total 49 ms, beacon loss
1.5 %, burst 0.9, no spurious scans, worst second 76 %). Beacon loss also counts
scans on other channels — it is closer to a roaming-activity metric than a link
quality metric.

## The gate

`gate.py` runs one episode (or all five), prints the six criteria per variant and
exits 1 only when that episode's own reference variant is not full green.

```
python3 experiments/wireless/wireless-layer-qa/gate.py
python3 experiments/wireless/wireless-layer-qa/gate.py --day 3
python3 experiments/wireless/wireless-layer-qa/gate.py --json reports/wireless-layer-qa/gate.json
```

| day | variants (passed / 6) | reference |
|---|---|---|
| 1 | baseline **6** · phy 5 · mac 5 · driver 3 · sdk 4 | baseline |
| 2 | A 2 · B **6** · C 2 · D 0 · E 3 | B |
| 3 | A 2 · B 4 · C 1 · D **6** | D |
| 4 | A 0 · B 4 · C 5 · D **6** | D |
| 5 | A 1 · B 0 · C 0 · D **6** | D |

## Running

```bash
python3 experiments/wireless/wireless-layer-qa/day1_layer_faults.py
python3 experiments/wireless/wireless-layer-qa/day2_disassoc_order.py --json reports/wireless-layer-qa/day2.json
python3 experiments/wireless/wireless-layer-qa/day3_rekey_pn.py
python3 experiments/wireless/wireless-layer-qa/day4_power_save_gtk.py
python3 experiments/wireless/wireless-layer-qa/day5_handover_beacon.py
python3 -m pytest tests/unit/test_wireless_layer_qa.py -q    # 48 passed
```

`--json` paths are resolved from the repository root; outputs go to
`reports/wireless-layer-qa/` (gitignored).

## Files

* `day1_layer_faults.py` — 4-layer fault injection (PHY/MAC/Driver/SDK), naive checks,
  latency/burst metrics.
* `day2_disassoc_order.py` — disassociation timeline, five order variants, flush-ACK
  wait sweep, depth curve, six criteria.
* `day3_rekey_pn.py` — rekey event stream, four PN/counter variants, replay attack,
  PN trace and event slice.
* `day4_power_save_gtk.py` — TWT awake-window and GTK rotation model, four variants,
  sleep-period sweep, per-minute series.
* `day5_handover_beacon.py` — corridor walk, two-AP RSSI with noise/shadowing,
  roaming state machine, hysteresis and miss-count sweeps, six criteria.
* `gate.py` — the six-criteria gate for days 1–5 and its CLI.
* Figure builders from the publication runs were not imported; only the simulation
  and gate code is kept here.
