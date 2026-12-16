# RF congestion and interference triage (wireless day 11)

"Interference" is not one fault. A 2.4 GHz station shares its channel with four different
kinds of neighbour, and three of them look the same if the only number you keep is the retry
counter:

* **same channel** — carrier sense works, so almost nothing collides; the cost is air time,
  and air time arrives as latency.
* **adjacent channel** — 10 MHz away. Carrier sense does not trip at that offset, so the
  station transmits into it and loses the end of its frames. This one is retries.
* **non-WiFi** — a 2.45 GHz leak. Real energy, no PLCP header: busy air time that cannot be
  attributed to any MPDU. This one is jitter with a clean retry counter.
* **hidden node** — a peer the station cannot hear. The up-link is fine; the AP's reception of
  down-link frames is not, and one station cannot attribute that alone.

```text
python3 experiments/wireless/day11/rf_congestion.py --json reports/wireless-day11/rf.json
python3 experiments/wireless/day11/gate.py               # matrix, S0 must be 6/6
python3 experiments/wireless/day11/gen_charts.py
python3 -m pytest tests/unit/test_rf_congestion.py -q    # 44 passed
```

## The run (Linux x86_64, CPython 3.12.16, 5 min × 3 seeds, 1 ms slots)

100 Hz up-link (30,000 frames per run) and 20 Hz down-link, five scenarios plus a reference
station standing 4 m away on the same AP.

| scenario | neighbour | attributed | unattributed | UL retry | DL PER | jitter p99 | gate |
|---|---|---|---|---|---|---|---|
| S0 | — | 12.0 % | 0.0 % | 0.38 % | 0.18 % | 2.7 ms | 6/6 |
| S1 | ch 6, −58 dBm, 42 % | 54.1 % | 0.0 % | 1.68 % | 0.17 % | 45.4 ms | 4/6 |
| S2 | ch 4, −52 dBm, 46 % | 23.5 % | 0.0 % | 10.41 % | 4.73 % | 3.5 ms | 4/6 |
| S3 | 2.45 GHz leak, 90 ms/400 ms | 12.0 % | 24.4 % | 0.39 % | 0.70 % | 95.8 ms | 4/6 |
| S4 | peer at −88 dBm (unheard) | 12.0 % | 0.0 % | 0.43 % | 5.79 % | 2.7 ms | 4/6 |
| S5 | ch 6, −74 dBm, 22 % (reference) | 33.4 % | 0.0 % | 1.94 % | 0.24 % | 11.8 ms | 6/6 |

Same channel costs 45 ms of latency and 1.7 % of retries; the adjacent channel costs 10.4 %
of retries and 3.5 ms of latency. Both are called "congested" in a ticket, and the fix is
different: move to a quieter channel versus narrow the channel or change the width.

## The air-time split is what names the non-WiFi leak

Attributed air time is what carrier sense could decode as an MPDU. Everything else that
holds the medium is counted separately, and only that column separates S3 from S0: both sit
at 12.0 % attributed, and S3 adds 24.4 % of energy with no frame in it.

The split is not a formality. A single "channel utilisation" number averages the two, and
S3's 36.4 % total is under a 40 % budget while its 95.8 ms p99 is 3.8× the limit.

## What a scan can and cannot say

The overlap weight is a raised-cosine spectral mask over a 20 MHz channel: 1.000 at 0 MHz,
0.729 at 5, 0.250 at 10, 0.021 at 15, 0 at 20. The ACI index is
`Σ w(Δf) · 10^((RSSI − (−58))/10)` — and it deliberately leaves same-channel neighbours out,
because those are air time, not leakage. The ch 4 AP at −52 dBm reads
`0.250 × 3.98 = 1.00` against a budget of 0.30.

A scan also stops around −85 dBm. The hidden peer in S4 sits at −88 dBm at the station and
−66 dBm at the AP, so the station's own scan shows an empty channel while the AP's shows a
neighbour at 20 % duty.

## Four judges, one data set

| judge | neighbours detected | cause correct | what it got wrong |
|---|---|---|---|
| retry > 5 % | 1 / 4 | 1 / 4 | calls S1, S3, S4 clean and names only the ACI |
| total occupancy > 40 % | 1 / 4 | 0 / 4 | sees only S1, and cannot name any cause |
| composite, station only | 3 / 4 | 3 / 4 | S4 unresolved: DL PER 5.8 % with a clean up-link |
| composite + AP view | 4 / 4 | 4 / 4 | — (AP retry 1.2 %, peer −66 dBm in its scan) |

The composite rule is ordered from the most specific clue: down-link-only loss first, then
unattributed air time, then the ACI index, then attributed occupancy. A cause the evidence
cannot separate is reported as unresolved rather than pushed into the nearest bucket, and
unresolved is a red gate cell.

## What the logging and the scan interval cost

The same 300 s of S3, kept four ways:

| kept as | samples | p99 | verdict |
|---|---|---|---|
| every frame | 30,000 | 95.8 ms | red |
| per-second max | 300 | 106.0 ms | red |
| per-second mean | 300 | 17.1 ms | green |
| 10 s mean | 30 | 13.6 ms | green |

Jitter has to be kept per frame (or as a per-second max). A logger that writes averages turns
a 95.8 ms tail into 13.6 ms and passes the criterion it was supposed to check.

A retry threshold cannot replace any of this either:

| threshold | caught | missed | false alarm |
|---|---|---|---|
| 1 % | S1, S2 | S3, S4 | S5 (reference, 1.94 %) |
| 2–8 % | S2 | S1, S3, S4 | — |
| 12 % | — | all four | — |

To catch the same-channel case you have to go under 2 %, and at 1 % the reference station on
the same AP turns red on its own. No single retry threshold separates the four.

Scan dwell has the same shape: a 90 ms burst every 400 ms is seen by 48 % of 100 ms dwells,
72 % of 200 ms dwells, and 100 % of 400 ms dwells (85 % / 98 % / 100 % over three scans).

## The gate, and why 4/6 four times is the result

Six criteria: attributed occupancy ≤ 40 %, unattributed ≤ 5 %, ACI index ≤ 0.30, UL retry
≤ 5 % and DL PER ≤ 1 %, jitter p99 ≤ 25 ms, and a cause that was actually attributed.

| scenario | gate | red cells | what they mean |
|---|---|---|---|
| S0, S5 | 6/6 | — | the reference is the level a threshold must stay above |
| S1 | 4/6 | `attr_occ`, `jitter` | pushed back, not corrupted |
| S2 | 4/6 | `aci`, `retry` | corrupted, not pushed back |
| S3 | 4/6 | `unattr_occ`, `jitter` | blocked by energy with no frame in it |
| S4 | 4/6 | `retry`, `cause` | the station cannot see who did it |
| S4 + AP view | 5/6 | `retry` | attribution settles; the down-link still fails |

Every interference scenario lands on the same score with a different pair of red cells, which
is the point: the pass count says how bad it is, the red cell names what to change.

## Files

* `rf_congestion.py` — the spectral mask, the air-time model (carrier-sense visibility at an
  offset, deferral, per-frame latency, up-link retries, down-link PER), five scenarios plus a
  reference, the four judges, three sweeps (logging resolution, retry threshold, scan dwell),
  and the six-criteria gate.
* `gate.py` — CLI over the same report: `--scn S2`, `--ap-view`, exit 1 when the chosen
  scenario is not 6/6.
* `gen_charts.py` — six figures from the measured report and the real trace only.
