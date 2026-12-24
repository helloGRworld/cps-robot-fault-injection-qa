"""Host bus contention and log timestamp synchronisation (wireless FW QA day 12).

A wireless firmware test bench reads its log over the same host that runs the radio:
UART carries the console log, SPI moves the radar/coexistence traffic, SDIO moves the
WLAN data.  Two things get confused when the bench misses a log line or puts the wrong
time next to it:

* **Bus occupancy is not latency.**  A bus can sit under a 60 % budget and still stall
  the logger for 25 ms at a time if it does so in one long burst; a 40 % duty split into
  1 ms slices barely delays anything.  What the logger feels is the length of the block
  in front of it, not the average share of the second.
* **A timestamp is taken with the device's clock, at enqueue time.**  The host sees it
  after the queue wait, after the UART serialisation and after the USB bridge polled the
  bytes.  The device clock also drifts from the host clock.  So

      offset(t) = boot_offset + drift_ppm * t + queue_wait + serialisation + usb_poll

  and a sync that only removes `boot_offset` (one shot at boot) still leaves the drift.
  A 1 Hz hardware sync pulse measures the first two terms; the device can report the
  queue wait in the log line; the serialisation is a known constant.  What remains is
  the USB poll jitter, and that is the residual the gate should see.

    python3 experiments/wireless/day12/bus_sync.py --json reports/wireless-day12/bus.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
from collections import deque
from pathlib import Path

import numpy as np

# ── bench constants ─────────────────────────────────────────────────────────
RUN_S = 600.0
RUN_MS = RUN_S * 1000.0
SEEDS = (12, 23, 34)

UART_BAUD = 115200  # 8N1: 10 bit per byte
BYTES_PER_MS = UART_BAUD / 10.0 / 1000.0
LINE_BYTES = 80
LINE_TX_MS = LINE_BYTES / BYTES_PER_MS  # 6.944 ms per 80-byte line
RING_BYTES = 4096  # 51 lines of 80 B
TICK_MS = 1.0  # DUT timestamp resolution
BOOT_OFFSET_MS = 431.7  # DUT clock offset at t = 0
USB_POLL_MS = 1.0  # host polls the USB-UART bridge every 1 ms
USB_MEAN_MS = USB_POLL_MS / 2.0

LOG_BASE_HZ = 20.0
STORM = dict(period_s=30.0, duration_s=8.0, rate_hz=250.0)  # extra lines on top of base

DRIFT_PPM_NORMAL = 12.0
SYNC_INTERVAL_MS = 1000.0

# ── what the six bench set-ups look like ────────────────────────────────────
SCENARIOS = {
    "S0": dict(
        label="정상 부하",
        drift_ppm=DRIFT_PPM_NORMAL,
        sync="periodic",
        spi=dict(burst_ms=4.0, period_ms=100.0),
        sdio=dict(burst_ms=2.0, period_ms=50.0),
        storm=False,
        expected="none",
    ),
    "S1": dict(
        label="로그 폭주(UART)",
        drift_ppm=DRIFT_PPM_NORMAL,
        sync="periodic",
        spi=dict(burst_ms=4.0, period_ms=100.0),
        sdio=dict(burst_ms=2.0, period_ms=50.0),
        storm=True,
        expected="uart_storm",
    ),
    "S2": dict(
        label="SPI 버스트",
        drift_ppm=DRIFT_PPM_NORMAL,
        sync="periodic",
        spi=dict(burst_ms=36.0, period_ms=50.0),
        sdio=dict(burst_ms=2.0, period_ms=50.0),
        storm=False,
        expected="spi_burst",
    ),
    "S3": dict(
        label="SDIO 버스트",
        drift_ppm=DRIFT_PPM_NORMAL,
        sync="periodic",
        spi=dict(burst_ms=4.0, period_ms=100.0),
        sdio=dict(burst_ms=25.0, period_ms=45.0),
        storm=False,
        expected="sdio_burst",
    ),
    "S4": dict(
        label="클록 이탈(동기 1회)",
        drift_ppm=150.0,
        sync="once",
        spi=dict(burst_ms=4.0, period_ms=100.0),
        sdio=dict(burst_ms=2.0, period_ms=50.0),
        storm=False,
        expected="drift",
    ),
    "S5": dict(
        label="참조(±40 ppm)",
        drift_ppm=40.0,
        sync="periodic",
        spi=dict(burst_ms=4.0, period_ms=100.0),
        sdio=dict(burst_ms=2.0, period_ms=50.0),
        storm=False,
        expected="none",
    ),
}
SCENARIO_ORDER = list(SCENARIOS)

# ── the six release criteria ───────────────────────────────────────────────
LIMITS = dict(
    bus_occ=60.0,
    log_loss=0.1,
    queue_p99=20.0,
    resid_p99=15.0,
    drift_err=10.0,
    sync_gap=2.0,
)

GATE_LABELS = {
    "bus_occ": "최대 버스 점유율",
    "log_loss": "로그 손실",
    "queue_p99": "대기 지연 p99",
    "resid_p99": "동기화 잔차 p99",
    "drift_err": "드리프트 추정 오차",
    "sync_gap": "동기 간격 최대",
}
GATE_UNITS = {
    "bus_occ": "%",
    "log_loss": "%",
    "queue_p99": "ms",
    "resid_p99": "ms",
    "drift_err": "ppm",
    "sync_gap": "s",
}
SYNC_METHODS = ("M0", "M1", "M2", "M3", "M4")
SYNC_METHOD_LABELS = {
    "M0": "보정 없음",
    "M1": "부팅 1회 보정",
    "M2": "로그 줄 선형회귀",
    "M3": "1 Hz 동기 펄스",
    "M4": "동기 펄스 + 큐 지연 보상",
}


# ── bus blocking intervals ──────────────────────────────────────────────────
def periodic_blocks(
    spec: dict | None, run_ms: float = RUN_MS, phase_ms: float = 0.0
) -> np.ndarray:
    """Periodic [start, end) intervals during which the bus holds the shared DMA."""
    if not spec:
        return np.zeros((0, 2), dtype=float)
    burst = float(spec["burst_ms"])
    period = float(spec["period_ms"])
    starts = np.arange(phase_ms, run_ms, period)
    ends = np.minimum(starts + burst, run_ms)
    return np.stack([starts, ends], axis=1)


def merge_intervals(intervals: np.ndarray) -> np.ndarray:
    """Sort and merge overlapping [start, end) intervals."""
    arr = np.asarray(intervals, dtype=float)
    if arr.size == 0:
        return np.zeros((0, 2), dtype=float)
    arr = arr[np.argsort(arr[:, 0])]
    out = []
    cs, ce = float(arr[0, 0]), float(arr[0, 1])
    for s, e in arr[1:]:
        if s <= ce:
            ce = max(ce, float(e))
        else:
            out.append((cs, ce))
            cs, ce = float(s), float(e)
    out.append((cs, ce))
    return np.array(out, dtype=float)


def scenario_blocks(scn: dict) -> np.ndarray:
    """SPI and SDIO bursts merged: either one holds the DMA the logger needs."""
    spi = periodic_blocks(scn.get("spi"), phase_ms=3.0)
    sdio = periodic_blocks(scn.get("sdio"), phase_ms=7.0)
    return merge_intervals(np.concatenate([spi, sdio], axis=0))


def bus_occupancy_pct(spec: dict | None, run_ms: float = RUN_MS) -> float:
    """Share of the run the bus is busy, from its burst spec."""
    blocks = periodic_blocks(spec, run_ms=run_ms)
    if blocks.size == 0:
        return 0.0
    return float(100.0 * np.sum(blocks[:, 1] - blocks[:, 0]) / run_ms)


def next_free(t: float, starts: np.ndarray, ends: np.ndarray) -> float:
    """Earliest time >= t at which the logger can start a line.

    A block only stops a line from *starting*; once the UART has the line on the wire it
    finishes it.  So if t falls inside a block, the start is the end of that block.
    `starts`/`ends` are merged (sorted, non-overlapping), so one bisect is enough.
    """
    if len(starts) == 0:
        return float(t)
    i = int(np.searchsorted(ends, t, side="right"))
    if i < len(starts) and starts[i] <= t:
        t = float(ends[i])
    return float(t)


# ── log production ──────────────────────────────────────────────────────────
def produce_events(
    seed: int, storm: bool = False, storm_spec: dict = STORM
) -> np.ndarray:
    """Event times (host ms) of the log lines the firmware tries to write.

    Poisson arrivals: logs are not a metronome, and a fixed phase against a periodic bus
    block would make the wait depend on the phase rather than on the block itself.
    """
    rng = np.random.default_rng(seed)
    mean_base = 1000.0 / LOG_BASE_HZ
    gaps = rng.exponential(mean_base, int(RUN_MS / mean_base * 1.3) + 100)
    base = 10.0 + np.cumsum(gaps)
    parts = [base[base < RUN_MS]]
    if storm:
        per = storm_spec["period_s"] * 1000.0
        dur = storm_spec["duration_s"] * 1000.0
        mean_storm = 1000.0 / storm_spec["rate_hz"]
        m = int(dur / mean_storm * 1.5) + 50
        for k in range(int(RUN_MS / per)):
            t0 = k * per + 5000.0
            ts = t0 + np.cumsum(rng.exponential(mean_storm, m))
            parts.append(ts[ts < t0 + dur])
    times = np.sort(np.concatenate(parts))
    return times[(times >= 0.0) & (times < RUN_MS)]


# ── the run ─────────────────────────────────────────────────────────────────
def simulate(
    scn: dict,
    seed: int,
    *,
    ring_bytes: int | None = None,
    baud: float | None = None,
    blocks: np.ndarray | None = None,
    nbin: int = 20,
) -> dict:
    """One 10-minute run: enqueue, drain, drop, timestamp, and sync the lines."""
    ring_bytes = RING_BYTES if ring_bytes is None else int(ring_bytes)
    baud = UART_BAUD if baud is None else float(baud)
    line_tx = LINE_BYTES * 10.0 / baud * 1000.0
    cap = max(1, ring_bytes // LINE_BYTES)

    if blocks is None:
        blocks = scenario_blocks(scn)
    bs = blocks[:, 0] if len(blocks) else np.zeros(0)
    be = blocks[:, 1] if len(blocks) else np.zeros(0)

    times = produce_events(seed, storm=scn.get("storm", False))
    n = len(times)
    acc = np.zeros(n, dtype=bool)
    start = np.zeros(n)
    end = np.zeros(n)
    wait = np.zeros(n)

    active: deque[float] = deque()  # end times of lines still in the ring (FIFO)
    prev_end = -1e18
    nf = next_free
    for i in range(n):
        te = float(times[i])
        while active and active[0] <= te:
            active.popleft()
        if len(active) >= cap:
            continue  # ring full: the line is dropped, not delayed
        acc[i] = True
        s = nf(te if te > prev_end else prev_end, bs, be)
        e = s + line_tx
        start[i] = s
        end[i] = e
        wait[i] = s - te
        prev_end = e
        active.append(e)

    te = times[acc]
    st = start[acc]
    en = end[acc]
    wt = wait[acc]

    rng_usb = np.random.default_rng(seed * 7 + 1)
    usb = rng_usb.uniform(0.0, USB_POLL_MS, len(te))
    arrival = en + usb  # when the host has the last byte

    ppm = float(scn["drift_ppm"])

    def mcu(t):
        return BOOT_OFFSET_MS + t * (1.0 + ppm * 1e-6)

    ts = np.round(mcu(te))  # DUT timestamps, 1 ms tick
    q_rep = np.round(mcu(st)) - ts  # queue wait the DUT can report in the line (ticks)

    # hardware sync pulse: DUT timestamps it, host captures it with 1 ms resolution
    rng_p = np.random.default_rng(seed * 13 + 2)
    mode = scn.get("sync", "periodic")
    interval_ms = float(scn.get("sync_interval_ms", SYNC_INTERVAL_MS))
    if mode == "once":
        p = np.array([0.0])
    else:
        p = np.arange(int(RUN_MS / interval_ms)) * interval_ms
    dut_p = np.round(mcu(p))
    host_p = p + rng_p.uniform(0.0, TICK_MS, len(p))
    y_off = dut_p - host_p
    if len(p) == 1:
        a, b = float(y_off[0]), 0.0
    else:
        xm = host_p.mean()
        ym = y_off.mean()
        b = float(((host_p - xm) * (y_off - ym)).sum() / ((host_p - xm) ** 2).sum())
        a = float(ym - b * xm)

    host_ev = arrival - line_tx - USB_MEAN_MS  # host estimate of the event time

    def resid(a_: float, b_: float) -> np.ndarray:
        t_est = (ts - a_) / (1.0 + b_)
        return t_est - host_ev

    r0 = ts - host_ev  # no calibration at all
    a1 = float(ts[0] - host_ev[0]) if len(ts) else 0.0
    r1 = resid(a1, 0.0)  # boot one-shot
    # M2: the log lines themselves as anchors (least-squares offset vs host time)
    x = host_ev
    yy = ts - host_ev
    xm = x.mean()
    ym = yy.mean()
    b2 = float(((x - xm) * (yy - ym)).sum() / ((x - xm) ** 2).sum())
    a2 = float(ym - b2 * xm)
    r2 = resid(a2, b2)
    r3 = resid(a, b)  # 1 Hz sync pulse
    r4 = r3 + q_rep  # + the DUT-reported queue wait

    def p99(arr: np.ndarray) -> float:
        return float(np.percentile(np.abs(arr), 99)) if len(arr) else 0.0

    spi_occ = bus_occupancy_pct(scn.get("spi"))
    sdio_occ = bus_occupancy_pct(scn.get("sdio"))
    uart_occ = 100.0 * len(te) * line_tx / RUN_MS
    occ = {"UART": uart_occ, "SPI": spi_occ, "SDIO": sdio_occ}
    who = max(occ, key=occ.get)

    n_prod = int(n)
    n_rec = int(len(te))
    loss_pct = 100.0 * (n_prod - n_rec) / n_prod if n_prod else 0.0
    drift_est = b * 1e6
    sync_gap_s = RUN_S if mode == "once" else interval_ms / 1000.0

    # binned offset curves for the chart (M1: boot-only, M3: 1 Hz sync pulse)
    edges = np.linspace(0.0, RUN_MS, nbin + 1)
    idx = np.clip(np.digitize(te, edges) - 1, 0, nbin - 1)
    cnt = np.maximum(np.bincount(idx, minlength=nbin), 1)
    curve = dict(
        bin_s=RUN_S / nbin,
        t_s=((edges[:-1] + edges[1:]) / 2.0 / 1000.0).tolist(),
        m1_ms=(np.bincount(idx, weights=r1, minlength=nbin) / cnt).tolist(),
        m3_ms=(np.bincount(idx, weights=r3, minlength=nbin) / cnt).tolist(),
    )

    return dict(
        produced=n_prod,
        received=n_rec,
        loss_pct=loss_pct,
        uart_occ_pct=uart_occ,
        spi_occ_pct=spi_occ,
        sdio_occ_pct=sdio_occ,
        bus_occ_pct=max(occ.values()),
        bus_occ_who=who,
        queue_p50_ms=float(np.percentile(wt, 50)) if n_rec else 0.0,
        queue_p99_ms=float(np.percentile(wt, 99)) if n_rec else 0.0,
        queue_max_ms=float(wt.max()) if n_rec else 0.0,
        resid_p99_ms={m: p99(r) for m, r in zip(SYNC_METHODS, (r0, r1, r2, r3, r4))},
        drift_true_ppm=ppm,
        drift_est_ppm=float(drift_est),
        drift_err_ppm=float(abs(drift_est - ppm)),
        sync_gap_s=float(sync_gap_s),
        sync_anchors=int(len(p)),
        line_tx_ms=float(line_tx),
        ring_lines=int(cap),
        offset_curve=curve,
    )


# ── the gate ────────────────────────────────────────────────────────────────
def evaluate(m: dict) -> dict:
    """Six release criteria. Every cell is a measured number, and the red cell names the fix."""
    checks = []

    def add(key: str, ok: bool, value: float, note: str) -> None:
        checks.append(
            dict(
                key=key,
                label=GATE_LABELS[key],
                ok=bool(ok),
                value=round(float(value), 3),
                limit=LIMITS[key],
                unit=GATE_UNITS[key],
                note=note,
            )
        )

    add(
        "bus_occ",
        m["bus_occ_pct"] <= LIMITS["bus_occ"],
        m["bus_occ_pct"],
        f"{m['bus_occ_who']} {m['bus_occ_pct']:.1f} % "
        f"(UART {m['uart_occ_pct']:.1f} · SPI {m['spi_occ_pct']:.1f} · SDIO {m['sdio_occ_pct']:.1f}) "
        f"· 예산 {LIMITS['bus_occ']:.0f} %",
    )
    add(
        "log_loss",
        m["loss_pct"] <= LIMITS["log_loss"],
        m["loss_pct"],
        f"손실 {m['produced'] - m['received']:,} / {m['produced']:,} 줄 · 예산 {LIMITS['log_loss']} %",
    )
    add(
        "queue_p99",
        m["queue_p99_ms"] <= LIMITS["queue_p99"],
        m["queue_p99_ms"],
        f"큐 대기 p99 · 한계 {LIMITS['queue_p99']:.0f} ms",
    )
    add(
        "resid_p99",
        m["resid_p99_ms"]["M3"] <= LIMITS["resid_p99"],
        m["resid_p99_ms"]["M3"],
        f"1 Hz 동기 펄스 후 잔차 p99 · 한계 {LIMITS['resid_p99']:.0f} ms",
    )
    add(
        "drift_err",
        m["drift_err_ppm"] <= LIMITS["drift_err"],
        m["drift_err_ppm"],
        f"추정 {m['drift_est_ppm']:.1f} ppm vs 실제 {m['drift_true_ppm']:.0f} ppm",
    )
    add(
        "sync_gap",
        m["sync_gap_s"] <= LIMITS["sync_gap"],
        m["sync_gap_s"],
        f"동기 간격 {m['sync_gap_s']:.1f} s · 한계 {LIMITS['sync_gap']:.0f} s",
    )

    red = [c["key"] for c in checks if not c["ok"]]
    return dict(
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=red,
    )


def _mean(values) -> float:
    vals = list(values)
    return float(sum(vals) / len(vals)) if vals else 0.0


# ── sweeps: what changes the number ─────────────────────────────────────────
def baud_sweep(
    seed: int = SEEDS[0], bauds=(57600, 115200, 230400, 460800, 921600)
) -> list:
    """Under the same log storm, move the console baud rate."""
    scn = SCENARIOS["S1"]
    out = []
    for baud in bauds:
        r = simulate(scn, seed, baud=baud)
        out.append(
            dict(
                baud=int(baud),
                loss_pct=r["loss_pct"],
                uart_occ_pct=r["uart_occ_pct"],
                queue_p99_ms=r["queue_p99_ms"],
                queue_max_ms=r["queue_max_ms"],
                received=r["received"],
                produced=r["produced"],
            )
        )
    return out


def ring_sweep(seed: int = SEEDS[0], sizes_kb=(1, 2, 4, 8, 16, 32, 64)) -> list:
    """A bigger ring buffer trades dropped lines for older lines."""
    scn = SCENARIOS["S1"]
    out = []
    for kb in sizes_kb:
        r = simulate(scn, seed, ring_bytes=kb * 1024)
        out.append(
            dict(
                ring_kb=int(kb),
                ring_lines=r["ring_lines"],
                loss_pct=r["loss_pct"],
                queue_p99_ms=r["queue_p99_ms"],
                queue_max_ms=r["queue_max_ms"],
                received=r["received"],
            )
        )
    return out


def burst_sweep(
    seed: int = SEEDS[0],
    duty: float = 0.4,
    bursts_ms=(0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0),
) -> list:
    """Same average duty, longer blocks: occupancy stays 40 % and the wait grows with the block."""
    out = []
    for b in bursts_ms:
        scn = dict(
            SCENARIOS["S0"],
            spi=dict(burst_ms=float(b), period_ms=float(b) / duty),
            sdio=None,
        )
        r = simulate(scn, seed)
        g = evaluate(r)
        out.append(
            dict(
                burst_ms=float(b),
                duty_pct=100.0 * duty,
                bus_occ_pct=r["bus_occ_pct"],
                queue_p99_ms=r["queue_p99_ms"],
                queue_max_ms=r["queue_max_ms"],
                resid_p99_ms=r["resid_p99_ms"]["M3"],
                gate_passed=g["passed"],
                red=g["red"],
            )
        )
    return out


def drift_sweep(
    seed: int = SEEDS[0], ppms=(0.0, 10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0)
) -> list:
    """Clock drift with one boot-time calibration vs a 1 Hz sync pulse."""
    out = []
    for ppm in ppms:
        once = simulate(dict(SCENARIOS["S0"], drift_ppm=float(ppm), sync="once"), seed)
        per = simulate(
            dict(SCENARIOS["S0"], drift_ppm=float(ppm), sync="periodic"), seed
        )
        out.append(
            dict(
                drift_ppm=float(ppm),
                once_resid_p99_ms=once["resid_p99_ms"]["M3"],
                periodic_resid_p99_ms=per["resid_p99_ms"]["M3"],
                once_drift_err_ppm=once["drift_err_ppm"],
                periodic_drift_err_ppm=per["drift_err_ppm"],
            )
        )
    return out


def sync_interval_sweep(
    seed: int = SEEDS[0],
    ppm: float = 150.0,
    intervals_s=(0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0),
) -> list:
    """How far apart the hardware sync pulses can be at 150 ppm before the residual climbs."""
    out = []
    for t_s in intervals_s:
        scn = dict(
            SCENARIOS["S0"],
            drift_ppm=float(ppm),
            sync="periodic",
            sync_interval_ms=float(t_s) * 1000.0,
        )
        r = simulate(scn, seed)
        out.append(
            dict(
                interval_s=float(t_s),
                anchors=r["sync_anchors"],
                resid_p99_ms=r["resid_p99_ms"]["M3"],
                drift_err_ppm=r["drift_err_ppm"],
            )
        )
    return out


def sweeps(seed: int = SEEDS[0]) -> dict:
    return dict(
        baud=baud_sweep(seed),
        ring=ring_sweep(seed),
        burst=burst_sweep(seed),
        drift=drift_sweep(seed),
        sync_interval=sync_interval_sweep(seed),
    )


# ── the whole report ────────────────────────────────────────────────────────
def run(seeds=SEEDS) -> dict:
    per_scn = {}
    for s in SCENARIO_ORDER:
        rs = [simulate(SCENARIOS[s], seed) for seed in seeds]
        produced = int(round(_mean(r["produced"] for r in rs)))
        received = int(round(_mean(r["received"] for r in rs)))
        m = dict(
            scn=s,
            label=SCENARIOS[s]["label"],
            expected=SCENARIOS[s]["expected"],
            produced=produced,
            received=received,
            loss_pct=(100.0 * (produced - received) / produced if produced else 0.0),
            uart_occ_pct=_mean(r["uart_occ_pct"] for r in rs),
            spi_occ_pct=_mean(r["spi_occ_pct"] for r in rs),
            sdio_occ_pct=_mean(r["sdio_occ_pct"] for r in rs),
            bus_occ_pct=_mean(r["bus_occ_pct"] for r in rs),
            bus_occ_who=rs[0]["bus_occ_who"],
            queue_p50_ms=_mean(r["queue_p50_ms"] for r in rs),
            queue_p99_ms=_mean(r["queue_p99_ms"] for r in rs),
            queue_max_ms=max(r["queue_max_ms"] for r in rs),
            resid_p99_ms={
                k: _mean(r["resid_p99_ms"][k] for r in rs) for k in SYNC_METHODS
            },
            drift_true_ppm=rs[0]["drift_true_ppm"],
            drift_est_ppm=_mean(r["drift_est_ppm"] for r in rs),
            drift_err_ppm=_mean(r["drift_err_ppm"] for r in rs),
            sync_gap_s=rs[0]["sync_gap_s"],
            sync_anchors=int(rs[0]["sync_anchors"]),
            line_tx_ms=rs[0]["line_tx_ms"],
            ring_lines=int(rs[0]["ring_lines"]),
            offset_curve={
                k: rs[0]["offset_curve"][k] for k in ("bin_s", "t_s", "m1_ms", "m3_ms")
            },
            seeds_detail=[
                dict(
                    loss_pct=r["loss_pct"],
                    queue_p99_ms=r["queue_p99_ms"],
                    resid_p99_ms=r["resid_p99_ms"]["M3"],
                )
                for r in rs
            ],
        )
        m["gate"] = evaluate(m)
        per_scn[s] = m

    # the same S4 hardware, with the 1 Hz sync pulse turned on: what the fix buys
    fix = simulate(dict(SCENARIOS["S4"], sync="periodic"), seeds[0])
    s4_synced = dict(
        label="S4 + 1 Hz 동기 펄스",
        drift_ppm=150.0,
        resid_p99_ms=fix["resid_p99_ms"],
        drift_err_ppm=fix["drift_err_ppm"],
        offset_curve=fix["offset_curve"],
    )

    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
        run_s=RUN_S,
        seeds=list(seeds),
        line_bytes=LINE_BYTES,
        uart_baud=UART_BAUD,
        line_tx_ms=LINE_TX_MS,
        ring_bytes=RING_BYTES,
        tick_ms=TICK_MS,
        boot_offset_ms=BOOT_OFFSET_MS,
        usb_poll_ms=USB_POLL_MS,
        base_hz=LOG_BASE_HZ,
        storm=dict(STORM),
        limits=dict(LIMITS),
        env=env,
        scenarios=per_scn,
        gate={s: per_scn[s]["gate"] for s in SCENARIO_ORDER},
        s4_synced=s4_synced,
        sweeps=sweeps(),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--seeds", type=int, default=3)
    args = ap.parse_args()

    rep = run(SEEDS[: args.seeds])
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))

    print(
        f"run {rep['run_s']:.0f}s seeds={rep['seeds']} line={rep['line_bytes']}B "
        f"{rep['line_tx_ms']:.3f}ms @ {rep['uart_baud']} bps ring={rep['ring_bytes']}B"
    )
    print(
        f"{'':3} {'시나리오':<20} {'손실%':>7} {'UART':>6} {'SPI':>6} {'SDIO':>6} "
        f"{'큐p99':>8} {'잔차p99':>8} {'드리프트':>8}  gate"
    )
    for s in SCENARIO_ORDER:
        m = rep["scenarios"][s]
        g = m["gate"]
        print(
            f"{s:3} {m['label']:<20} {m['loss_pct']:7.2f} {m['uart_occ_pct']:6.1f} "
            f"{m['spi_occ_pct']:6.1f} {m['sdio_occ_pct']:6.1f} {m['queue_p99_ms']:8.1f} "
            f"{m['resid_p99_ms']['M3']:8.1f} {m['drift_err_ppm']:8.2f}  "
            f"{g['passed']}/6 red={g['red']}"
        )
    print(" methods (resid p99 ms)")
    for s in SCENARIO_ORDER:
        r = rep["scenarios"][s]["resid_p99_ms"]
        print(f"  {s}: " + "  ".join(f"{k}={r[k]:.2f}" for k in SYNC_METHODS))
    sw = rep["sweeps"]
    print(" baud sweep (S1)")
    for e in sw["baud"]:
        print(
            f"   {e['baud']:>7} bps  loss {e['loss_pct']:6.2f}%  uart {e['uart_occ_pct']:5.1f}%  "
            f"queue p99 {e['queue_p99_ms']:7.1f} ms"
        )
    print(" ring sweep (S1)")
    for e in sw["ring"]:
        print(
            f"   {e['ring_kb']:>3} KB ({e['ring_lines']:>3} lines) loss {e['loss_pct']:6.2f}%  "
            f"queue p99 {e['queue_p99_ms']:8.1f} ms max {e['queue_max_ms']:8.1f} ms"
        )
    print(" burst sweep (40 % duty)")
    for e in sw["burst"]:
        print(
            f"   burst {e['burst_ms']:>5.1f} ms occ {e['bus_occ_pct']:5.1f}%  "
            f"queue p99 {e['queue_p99_ms']:6.1f} ms  resid p99 {e['resid_p99_ms']:6.1f} ms  "
            f"gate {e['gate_passed']}/6"
        )
    print(" drift sweep")
    for e in sw["drift"]:
        print(
            f"   {e['drift_ppm']:5.0f} ppm  once p99 {e['once_resid_p99_ms']:8.2f} ms  "
            f"1 Hz p99 {e['periodic_resid_p99_ms']:7.2f} ms  err {e['periodic_drift_err_ppm']:6.2f} ppm"
        )
    print(" sync interval sweep (150 ppm)")
    for e in sw["sync_interval"]:
        print(
            f"   {e['interval_s']:>5} s anchors {e['anchors']:>4}  resid p99 "
            f"{e['resid_p99_ms']:7.2f} ms  err {e['drift_err_ppm']:6.2f} ppm"
        )


if __name__ == "__main__":
    main()
