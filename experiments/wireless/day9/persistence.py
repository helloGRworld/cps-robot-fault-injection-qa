"""Long-lived state (Persistence) and paired history against a simulated Wi-Fi station.

Three axes, each of them a separate question:

  * **Control** — every event that reaches the app must be executed once, whatever the
    suspend/resume boundary did to the driver's retry queue.
  * **Persistence** — of the firmware's fields, which must survive a suspend, which must be
    reset at the boundary, and which may be re-derived. Getting the class wrong is silent:
    nothing crashes, one field just carries an old value into the next state.
  * **Events** — two histories that end at the same *declared* state must produce the same
    future. If they do not, some state outside the declaration still influences behaviour.

Everything here is a discrete-event model of a station (STA) with TWT power save, group
rekeying, one roam and an app control channel. No hardware, no vendor code; every number in
the report comes from this model on Linux x86_64 / CPython 3.12.16.

    python3 experiments/wireless/day9/persistence.py --json reports/wireless-day9/persistence.json
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import random
from dataclasses import dataclass, field, replace
from pathlib import Path

# ─────────────────────────── field classification ───────────────────────────
# PERSIST  : must come back unchanged after a suspend (monotonic, never behind).
# TRANSIENT: must be at its reset value after a suspend; carrying it over wedges a state
#            machine or double-executes a queued action.
# REBUILD  : cheap to re-derive from the beacon; the price of not persisting it is a few
#            hundred microseconds at resume.
DEVICE_FIELDS: dict[str, str] = {
    "conn": "PERSIST",
    "gtk_epoch": "PERSIST",
    "tx_pn": "PERSIST",
    "applied_hw": "PERSIST",
    "rekey_pending": "TRANSIENT",
    "roam_in_progress": "TRANSIENT",
    "dedupe_window": "TRANSIENT",
    "rssi_dbm": "REBUILD",
    "beacon_seen": "REBUILD",
}

PERSIST_FIELDS = tuple(k for k, v in DEVICE_FIELDS.items() if v == "PERSIST")
TRANSIENT_FIELDS = tuple(k for k, v in DEVICE_FIELDS.items() if v == "TRANSIENT")
REBUILD_FIELDS = tuple(k for k, v in DEVICE_FIELDS.items() if v == "REBUILD")

# ──────────────────────────── simulated constants ───────────────────────────
SP_MS = 8  # service period length inside a TWT wake window
BEACON_MS = 102.4  # beacon interval
DATA_MS = 500  # one broadcast data frame each way per 500 ms
REKEY_MS = 60_000  # AP group rekey period
APP_MS = 3_000  # app control channel (PS / scan config) every 3 s
RETRY_DEPTH = 4  # driver retry queue depth
RETRY_HORIZON_MS = 1_500  # only commands sent this recently are replayed after a resume
DEDUPE_WINDOW = 16  # ids the driver keeps in RAM for duplicate suppression
PN_FLOOR_STEP = 64  # E's always-CRC'd PN floor page advances every 64 sends
ROAM_AT_MS = 300_000  # one disassoc/reassoc inside the 10 minute run
ROAM_GAP_MS = 45  # reauth + reassoc + 4-way handshake


@dataclass(frozen=True)
class Policy:
    """One firmware resume strategy.

    restore       : "defaults" (rebuild from the beacon), "flat" (whole struct from flash),
                    "classified" (the PERSIST set only, TRANSIENT reset).
    dedupe        : "none", "ram" (window in RAM, gone after resume), "highwater"
                    (monotonic id high-water persisted).
    beacon_resync : read the GTK epoch out of the beacon after resume.
    snapshot_crc  : verify the snapshot; on a bad block fall back to the beacon and the
                    CRC'd PN floor page.
    """

    name: str
    restore: str
    dedupe: str
    beacon_resync: bool
    snapshot_crc: bool
    comment: str = ""


POLICIES: dict[str, Policy] = {
    "A": Policy(
        "A",
        "defaults",
        "none",
        True,
        False,
        "suspend loses everything; resume re-derives conn + epoch from the beacon",
    ),
    "B": Policy(
        "B",
        "flat",
        "none",
        False,
        False,
        "one flat struct snapshot, transient flags included, no resync",
    ),
    "C": Policy(
        "C",
        "classified",
        "ram",
        True,
        False,
        "PERSIST set only, but the duplicate window lives in the driver heap",
    ),
    "D": Policy(
        "D",
        "classified",
        "highwater",
        True,
        False,
        "PERSIST set only, duplicate high-water persisted, transient reset",
    ),
    "E": Policy(
        "E",
        "classified",
        "highwater",
        True,
        True,
        "D plus a CRC'd snapshot and a PN floor page for a corrupt block",
    ),
}

RESUME_COST_MS = {"defaults": 3.4, "flat": 0.4, "classified": 1.1}


@dataclass
class State:
    conn: str = "CONNECTED"
    gtk_epoch: int = 0
    tx_pn: int = 0
    applied_hw: int = 0
    rekey_pending: bool = False
    roam_in_progress: bool = False
    dedupe_window: list[int] = field(default_factory=list)
    rssi_dbm: float = -52.0
    beacon_seen: int = 0

    def copy(self) -> "State":
        return replace(self, dedupe_window=list(self.dedupe_window))

    def as_dict(self) -> dict:
        return {
            "conn": self.conn,
            "gtk_epoch": self.gtk_epoch,
            "tx_pn": self.tx_pn,
            "applied_hw": self.applied_hw,
            "rekey_pending": self.rekey_pending,
            "roam_in_progress": self.roam_in_progress,
            "dedupe_window": list(self.dedupe_window),
            "rssi_dbm": round(self.rssi_dbm, 1),
            "beacon_seen": self.beacon_seen,
        }


@dataclass
class Metrics:
    resumes: int = 0
    suspend_ms: int = 0
    awake_ms: int = 0
    frames_tx: int = 0
    pn_reuse: int = 0
    dup_app_exec: int = 0
    app_exec: int = 0
    redundant_rekey: int = 0
    stale_probe: int = 0
    mic_fail: int = 0
    stale_flags: int = 0
    persist_violations: int = 0
    rekey_seen: int = 0
    rekey_completion_dropped: int = 0
    corruptions: int = 0
    corrupt_caught: int = 0
    corrupt_absorbed: int = 0
    wake_lat_ms: list[float] = field(default_factory=list)

    def p95(self, xs: list[float]) -> float:
        if not xs:
            return 0.0
        s = sorted(xs)
        idx = min(len(s) - 1, int(round(0.95 * (len(s) - 1))))
        return round(s[idx], 2)

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "wake_lat_ms"}
        d["wake_lat_p95_ms"] = self.p95(self.wake_lat_ms)
        d["wake_lat_max_ms"] = (
            round(max(self.wake_lat_ms), 2) if self.wake_lat_ms else 0.0
        )
        d["awake_ratio_pct"] = round(
            100.0 * self.awake_ms / max(1, self.awake_ms + self.suspend_ms), 2
        )
        return d


class Sim:
    """Event-driven STA: TWT sleep, group rekey, one roam, app events with a retry queue."""

    def __init__(
        self,
        policy: Policy,
        seed: int,
        twt_ms: int,
        duration_ms: int,
        corrupt_rate: float = 0.0,
    ):
        self.policy = policy
        self.seed = seed
        self.rng = random.Random(seed)
        self.twt_ms = twt_ms
        self.duration_ms = duration_ms
        self.corrupt_rate = corrupt_rate

        self.st = State()
        self.m = Metrics()
        self.ap_gtk_epoch = 0

        self.used_pn: set[tuple[int, int]] = set()
        self.pn_floor = 0  # CRC'd page, only used by E
        self.pn_since_floor = 0
        self.exec_log: dict[
            int, int
        ] = {}  # app seq -> first execution time (harness side)
        self.retry_q: list[tuple[int, int]] = []  # (seq, sent_ms) still unacked
        self.trace: list[tuple] = []
        self.leaks: set[str] = set()

        self._heap: list[tuple[int, int, int, str, dict]] = []
        self._seq = 0
        self.now = 0
        self.inbox: list[tuple[int, str, dict]] = []

    # ── scheduling helpers ────────────────────────────────────────────────
    PRIO = {"wake": 0, "drain": 1, "sleep": 2}

    def at(self, t: int, kind: str, **kw) -> None:
        if t > self.duration_ms:
            return
        self._seq += 1
        heapq.heappush(self._heap, (t, self.PRIO.get(kind, 1), self._seq, kind, kw))

    def _pop(self):
        if not self._heap:
            return None
        return heapq.heappop(self._heap)

    def awake(self, t: int) -> bool:
        if self.twt_ms <= 0:
            return True
        return (t % self.twt_ms) < SP_MS

    def next_awake(self, t: int) -> int:
        if self.awake(t) or self.twt_ms <= 0:
            return t
        return ((t // self.twt_ms) + 1) * self.twt_ms

    # ── state helpers ─────────────────────────────────────────────────────
    def declared(self, st: State | None = None) -> dict:
        d = (st or self.st).as_dict()
        return {k: d[k] for k in PERSIST_FIELDS}

    def residue(self, st: State | None = None) -> dict:
        d = (st or self.st).as_dict()
        return {k: d[k] for k in TRANSIENT_FIELDS}

    def digest(self, st: State | None = None) -> str:
        blob = json.dumps(self.declared(st), sort_keys=True).encode()
        return hashlib.sha1(blob).hexdigest()[:12]

    def _send_data(self, t: int) -> None:
        """One encrypted frame goes out; a PN must never repeat inside an epoch."""
        key = (self.st.gtk_epoch, self.st.tx_pn)
        if key in self.used_pn:
            self.m.pn_reuse += 1
        self.used_pn.add(key)
        self.st.tx_pn += 1
        self.pn_since_floor += 1
        if self.pn_since_floor >= PN_FLOOR_STEP:
            self.pn_floor = self.st.tx_pn
            self.pn_since_floor = 0
        self.m.frames_tx += 1

    # ── suspend / resume ──────────────────────────────────────────────────
    def suspend(self, t: int) -> None:
        self._snap = self.st.copy()
        self._suspend_t = t
        self._corrupt = self.rng.random() < self.corrupt_rate
        if self._corrupt:
            self.m.corruptions += 1
            self._corrupt_field = self.rng.choice(["gtk_epoch", "tx_pn", "applied_hw"])

    def resume(self, t: int) -> None:
        self.m.resumes += 1
        pol = self.policy
        cost = RESUME_COST_MS[pol.restore] + (0.35 if pol.snapshot_crc else 0.0)
        self.m.wake_lat_ms.append(round(cost + self.rng.uniform(-0.15, 0.25), 2))

        snap = getattr(self, "_snap", self.st.copy())
        corrupt = getattr(self, "_corrupt", False)
        field_hit = getattr(self, "_corrupt_field", "")

        if pol.restore == "defaults":
            # nothing survives: conn and epoch come back from the beacon, PN starts at 0
            self.st = State(
                conn="CONNECTED",
                gtk_epoch=self.ap_gtk_epoch,
                tx_pn=0,
                applied_hw=0,
                rssi_dbm=self.st.rssi_dbm,
                beacon_seen=self.st.beacon_seen,
            )
            self.leaks.update({"tx_pn", "applied_hw"})
        elif pol.restore == "flat":
            self.st = snap.copy()
            if corrupt:  # no CRC: the bad value is adopted as-is
                self.m.corrupt_absorbed += 1
                setattr(
                    self.st,
                    field_hit,
                    max(0, getattr(self.st, field_hit) - self.rng.randint(20, 200)),
                )
            if pol.beacon_resync:
                self.st.gtk_epoch = max(self.st.gtk_epoch, self.ap_gtk_epoch)
        else:  # classified
            new = State(rssi_dbm=self.st.rssi_dbm, beacon_seen=self.st.beacon_seen)
            for f in PERSIST_FIELDS:
                setattr(new, f, getattr(snap, f))
            if corrupt:
                if pol.snapshot_crc:
                    # the block fails its CRC and is thrown away: epoch from the beacon and
                    # the PN re-based one full step above the CRC'd floor page (which is
                    # rewritten at the rebase, so two catches in a row still go forward)
                    rebase = max(self.pn_floor, new.tx_pn) + PN_FLOOR_STEP
                    self.pn_floor, self.pn_since_floor = rebase, 0
                    new.gtk_epoch = self.ap_gtk_epoch
                    new.tx_pn = rebase
                    self.m.corrupt_caught += 1
                else:
                    self.m.corrupt_absorbed += 1
                    setattr(
                        new,
                        field_hit,
                        max(0, getattr(new, field_hit) - self.rng.randint(20, 200)),
                    )
            if pol.beacon_resync:
                new.gtk_epoch = max(new.gtk_epoch, self.ap_gtk_epoch)
            self.st = new

        # a transient flag that came back is a stale flag: the state machine wedges
        if self.st.rekey_pending:
            self.m.stale_flags += 1
            self.leaks.add("rekey_pending")
        if self.st.roam_in_progress:
            self.m.stale_flags += 1
            self.leaks.add("roam_in_progress")

        # a persistent counter that went backwards is a persistence violation
        if self.st.tx_pn < snap.tx_pn:
            self.m.persist_violations += 1
        if self.st.gtk_epoch < snap.gtk_epoch:
            self.m.persist_violations += 1
        self.trace.append(
            (
                t,
                "resume",
                self.st.tx_pn,
                self.st.gtk_epoch,
                int(self.st.rekey_pending),
                int(self.st.roam_in_progress),
            )
        )

        # the driver replays what it sent shortly before the suspend and never acked
        for seq, sent in self.retry_q[-RETRY_DEPTH:]:
            if t - sent <= RETRY_HORIZON_MS:
                self.at(self.next_awake(t) + 2, "app_replay", seq=seq)
        if self.st.roam_in_progress:
            self.at(self.next_awake(t) + 1, "probe", seq=0)
        self.at(t, "drain", seq=0)

    # ── inbound frames ────────────────────────────────────────────────────
    def inbound(self, t: int, kind: str, **kw) -> None:
        """The AP buffers while the STA sleeps; the frame is handled at the next SP."""
        self.inbox.append((t, kind, kw))

    def drain(self) -> None:
        """Frames the AP held while the STA slept are handled now, at the service period."""
        items, self.inbox = sorted(self.inbox), []
        for _arrival, kind, kw in items:
            if kind == "rekey_req":
                self.on_rekey_req(self.now)
            elif kind == "beacon":
                self.on_beacon(self.now)
            elif kind == "data":
                self.on_data(self.now)
            elif kind == "app":
                self.on_app(self.now, kw["seq"])

    # ── handlers ──────────────────────────────────────────────────────────
    def on_beacon(self, t: int) -> None:
        self.st.beacon_seen += 1
        self.st.rssi_dbm = -52.0 + self.rng.uniform(-6.0, 3.0)

    def on_rekey_req(self, t: int) -> None:
        self.m.rekey_seen += 1
        self.ap_gtk_epoch += 1
        if self.st.rekey_pending:
            # wedged: the request is a duplicate, the AP ignores it and the flag clears only
            # at the next periodic rekey
            self.m.redundant_rekey += 1
            self.trace.append((t, "rekey-req", "duplicate-dropped", self.ap_gtk_epoch))
            return
        self.st.rekey_pending = True
        self.trace.append((t, "rekey-req", "accepted", self.ap_gtk_epoch))
        self.at(t + self.rng.randint(6, 10), "rekey_done", epoch=self.ap_gtk_epoch)

    def on_rekey_done(self, t: int, epoch: int) -> None:
        if not self.awake(t):
            # the firmware is suspended when its own completion callback fires: it is lost
            self.m.rekey_completion_dropped += 1
            self.trace.append((t, "rekey-done", "dropped-asleep", epoch))
            return
        self.st.rekey_pending = False
        self.st.gtk_epoch = epoch
        self.trace.append((t, "rekey-done", "applied", epoch))

    def on_data(self, t: int) -> None:
        if self.st.gtk_epoch != self.ap_gtk_epoch:
            self.m.mic_fail += 1
            self.trace.append((t, "mic-fail", self.st.gtk_epoch, self.ap_gtk_epoch))
        self._send_data(t)

    def on_app(self, t: int, seq: int, record: bool = True) -> None:
        self.maybe_exec(t, seq, record)

    def maybe_exec(self, t: int, seq: int, record: bool = True) -> None:
        pol = self.policy
        if pol.dedupe == "highwater":
            if seq <= self.st.applied_hw:
                self.trace.append((t, "app", seq, "suppressed"))
                return
        elif pol.dedupe == "ram":
            if seq in self.st.dedupe_window:
                self.trace.append((t, "app", seq, "suppressed"))
                return
            self.st.dedupe_window = (self.st.dedupe_window + [seq])[-DEDUPE_WINDOW:]
        if seq in self.exec_log:  # executed before: this is a second run
            self.m.dup_app_exec += 1
            self.trace.append((t, "app", seq, "exec-duplicate"))
        else:
            self.exec_log[seq] = t
            self.m.app_exec += 1
            self.trace.append((t, "app", seq, "exec"))
        self.st.applied_hw = max(self.st.applied_hw, seq)
        if record:
            self.retry_q = (self.retry_q + [(seq, t)])[-RETRY_DEPTH:]

    def on_roam(self, t: int) -> None:
        self.st.conn = "ASSOC"
        self.st.roam_in_progress = True
        self.trace.append((t, "roam", "start", 0))
        self.at(t + ROAM_GAP_MS, "reassoc")

    def on_reassoc(self, t: int) -> None:
        if not self.awake(t):
            self.trace.append((t, "reassoc", "deferred", 0))
        self.st.conn = "CONNECTED"
        self.st.roam_in_progress = False
        self.trace.append((t, "roam", "done", 0))

    # ── main loop ─────────────────────────────────────────────────────────
    def schedule_run(self) -> None:
        self.at(0, "beacon")
        t = int(BEACON_MS)
        while t < self.duration_ms:
            self.at(t, "beacon")
            t += int(BEACON_MS)
        t = DATA_MS
        while t < self.duration_ms:
            self.at(t, "data")
            t += DATA_MS
        t = REKEY_MS + self.rng.randint(0, 900)
        while t < self.duration_ms:
            self.at(t, "rekey_req")
            t += REKEY_MS
        t, seq = APP_MS, 1
        while t < self.duration_ms:
            self.at(t, "app", seq=seq)
            seq += 1
            t += APP_MS
        self.at(ROAM_AT_MS, "roam")
        if self.twt_ms > 0:
            w = 0
            while w < self.duration_ms:
                self.at(w, "wake")
                self.at(w + SP_MS, "sleep")
                w += self.twt_ms

    def run(self) -> "Sim":
        self.schedule_run()
        while True:
            item = self._pop()
            if item is None:
                break
            t, _p, _s, kind, kw = item
            self.now = t
            if kind == "wake":
                self.resume(t)
                self.m.awake_ms += SP_MS if self.twt_ms > 0 else 0
            elif kind == "sleep":
                self.suspend(t)
                self.m.suspend_ms += max(0, self.twt_ms - SP_MS)
            elif kind == "beacon":
                self.on_beacon(t) if self.awake(t) else self.inbound(t, "beacon")
            elif kind == "data":
                self.on_data(t) if self.awake(t) else self.inbound(t, "data")
            elif kind == "rekey_req":
                self.on_rekey_req(t) if self.awake(t) else self.inbound(t, "rekey_req")
            elif kind == "rekey_done":
                self.on_rekey_done(t, kw["epoch"])
            elif kind == "app":
                if self.awake(t):
                    self.on_app(t, kw["seq"])
                else:
                    self.at(self.next_awake(t), "app", seq=kw["seq"])
            elif kind == "app_replay":
                self.on_app(t, kw["seq"], record=False)
            elif kind == "probe":
                self.m.stale_probe += 1
                self.trace.append((t, "probe", "stale", 0))
            elif kind == "roam":
                self.on_roam(t)
            elif kind == "reassoc":
                self.on_reassoc(t)
            elif kind == "drain":
                self.drain()
        if self.inbox:
            self.drain()
        return self


# ───────────────────────── paired history ─────────────────────────────────
FUTURE_MS = 60_000


def run_history(
    policy: Policy, seed: int, twt_ms: int, duration_ms: int, corrupt_rate: float = 0.0
) -> Sim:
    return Sim(policy, seed, twt_ms, duration_ms, corrupt_rate=corrupt_rate).run()


def inject(dst: State, src: State) -> State:
    """Copy only the declared persistent fields — the harness's definition of 'same state'."""
    out = dst.copy()
    for f in PERSIST_FIELDS:
        setattr(out, f, getattr(src, f))
    return out


def run_future(
    policy: Policy,
    seed: int,
    st: State,
    epoch: int,
    twt_ms: int,
    t_base: int,
    replayed_seq: int,
) -> list[tuple]:
    """Continue one branch for FUTURE_MS with the injected state and the same future."""
    sim = Sim(policy, seed + 9001, twt_ms, t_base + FUTURE_MS)
    sim.st = st.copy()
    sim.ap_gtk_epoch = epoch
    sim.now = t_base
    sim.at(t_base, "beacon")
    k = 1
    while t_base + int(k * BEACON_MS) < t_base + FUTURE_MS:
        sim.at(t_base + int(k * BEACON_MS), "beacon")
        k += 1
    k = 1
    while k * DATA_MS < FUTURE_MS:
        sim.at(t_base + k * DATA_MS, "data")
        k += 1
    # the same future for both branches: an old id comes back, a rekey lands, a roam, more
    sim.at(t_base + 500, "app", seq=replayed_seq)
    sim.at(t_base + 1_000, "app", seq=replayed_seq + 1)
    sim.at(t_base + 5_000, "rekey_req")
    sim.at(t_base + 12_000, "roam")
    sim.at(t_base + 30_000, "app", seq=replayed_seq + 2)
    if twt_ms > 0:
        w = t_base
        while w < t_base + FUTURE_MS:
            sim.at(w, "wake")
            sim.at(w + SP_MS, "sleep")
            w += twt_ms
    while True:
        item = sim._pop()
        if item is None:
            break
        t, _p, _s, kind, kw = item
        sim.now = t
        if kind == "wake":
            if t > t_base:
                sim.resume(t)
            sim.m.awake_ms += 1
        elif kind == "sleep":
            sim.suspend(t)
        elif kind == "beacon":
            sim.on_beacon(t)
        elif kind == "data":
            sim.on_data(t)
        elif kind == "rekey_req":
            sim.on_rekey_req(t)
        elif kind == "rekey_done":
            sim.on_rekey_done(t, kw["epoch"])
        elif kind == "app":
            sim.on_app(t, kw["seq"])
        elif kind == "roam":
            sim.on_roam(t)
        elif kind == "reassoc":
            sim.on_reassoc(t)
    return sim.trace


def paired_history(
    policy: Policy,
    seed: int,
    twt_ms: int = 1024,
    T_ms: int = 120_000,
    corrupt_rate: float = 0.0,
) -> dict:
    """Sleep-heavy history X and always-awake history Y, aligned at T, then one future."""
    x = run_history(policy, seed, twt_ms, T_ms, corrupt_rate)
    y = run_history(policy, seed + 7, 0, T_ms, corrupt_rate)

    y_state = inject(y.st, x.st)  # Y is made to look like X: same declared state
    replayed = max(
        1, min(x.st.applied_hw, x.st.applied_hw - 3) if x.st.applied_hw > 3 else 1
    )

    tx = run_future(policy, seed, x.st.copy(), x.ap_gtk_epoch, twt_ms, T_ms, replayed)
    ty = run_future(policy, seed, y_state, x.ap_gtk_epoch, twt_ms, T_ms, replayed)

    leaks = sorted(
        {k for k in TRANSIENT_FIELDS if x.st.as_dict()[k] != y.st.as_dict()[k]}
    )
    first = None
    for i in range(min(len(tx), len(ty))):
        if tx[i] != ty[i]:
            first = {"step": i, "x": list(tx[i]), "y": list(ty[i])}
            break
    if first is None and len(tx) != len(ty):
        first = {
            "step": min(len(tx), len(ty)),
            "x": ["len", len(tx)],
            "y": ["len", len(ty)],
        }
    return {
        "policy": policy.name,
        "seed": seed,
        "diverged": first is not None,
        "first_divergence": first,
        "steps_x": len(tx),
        "steps_y": len(ty),
        "leaked_residue": leaks,
        "declared_digest": x.digest(),
    }


def negative_control(policy: Policy, seed: int) -> dict:
    """Same harness, but one declared field really differs: the comparator must notice."""
    x = run_history(policy, seed, 1024, 120_000)
    y = run_history(policy, seed + 7, 0, 120_000)
    y_state = inject(y.st, x.st)
    y_state.gtk_epoch += 1  # a genuinely different declared state
    replayed = max(1, x.st.applied_hw - 3)
    tx = run_future(policy, seed, x.st.copy(), x.ap_gtk_epoch, 1024, 120_000, replayed)
    ty = run_future(policy, seed, y_state, x.ap_gtk_epoch, 1024, 120_000, replayed)
    return {"policy": policy.name, "seed": seed, "detected": tx != ty}


# ───────────────────────────── experiment ─────────────────────────────────
DURATION_MS = 600_000
TWT_MS = 1024
SEEDS = (11, 23, 37)
PAIR_SEEDS = (101, 202, 303, 404, 505, 606, 707, 808, 909, 1010)
CORRUPT_RATES = (0.0, 0.002, 0.005, 0.02)

TOTAL_KEYS = (
    "frames_tx",
    "pn_reuse",
    "dup_app_exec",
    "app_exec",
    "redundant_rekey",
    "stale_probe",
    "mic_fail",
    "stale_flags",
    "persist_violations",
    "rekey_seen",
    "rekey_completion_dropped",
    "corruptions",
    "corrupt_caught",
    "corrupt_absorbed",
    "resumes",
)


def run_variant(name: str, corrupt_rate: float = 0.0) -> dict:
    policy = POLICIES[name]
    runs = []
    for seed in SEEDS:
        sim = run_history(policy, seed, TWT_MS, DURATION_MS, corrupt_rate)
        d = sim.m.as_dict()
        d["seed"] = seed
        d["declared_digest"] = sim.digest()
        d["residue_leaked_fields"] = sorted(sim.leaks)
        runs.append(d)
    pairs = [paired_history(policy, s, TWT_MS) for s in PAIR_SEEDS]
    ctrl = [negative_control(policy, s) for s in PAIR_SEEDS[:2]]
    agg = {
        "policy": name,
        "comment": policy.comment,
        "runs": runs,
        "pairs_total": len(pairs),
        "pairs_diverged": sum(1 for p in pairs if p["diverged"]),
        "pairs": pairs,
        "negative_control_detected": sum(1 for c in ctrl if c["detected"]),
        "negative_control_total": len(ctrl),
    }
    agg["totals"] = {k: sum(r[k] for r in runs) for k in TOTAL_KEYS}
    agg["wake_lat_p95_ms"] = max(r["wake_lat_p95_ms"] for r in runs)
    agg["awake_ratio_pct"] = round(max(r["awake_ratio_pct"] for r in runs), 2)
    return agg


def corruption_sweep() -> list[dict]:
    out = []
    for rate in CORRUPT_RATES:
        row = {"rate": rate}
        for name in ("C", "D", "E"):
            policy = POLICIES[name]
            reuse = caught = absorbed = corruptions = 0
            for seed in SEEDS:
                sim = run_history(policy, seed, TWT_MS, DURATION_MS, rate)
                reuse += sim.m.pn_reuse
                caught += sim.m.corrupt_caught
                absorbed += sim.m.corrupt_absorbed
                corruptions += sim.m.corruptions
            row[name] = {
                "pn_reuse": reuse,
                "corruptions": corruptions,
                "caught": caught,
                "absorbed": absorbed,
            }
        out.append(row)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--no-sweep", action="store_true")
    args = ap.parse_args(argv)

    report = {
        "twt_ms": TWT_MS,
        "duration_ms": DURATION_MS,
        "seeds": list(SEEDS),
        "pair_seeds": list(PAIR_SEEDS),
        "fields": DEVICE_FIELDS,
        "variants": [],
    }
    for name in POLICIES:
        v = run_variant(name)
        report["variants"].append(v)
        t = v["totals"]
        print(
            f"[{name}] resume {t['resumes']:>5}  pn_reuse {t['pn_reuse']:>6}  "
            f"dup {t['dup_app_exec']:>4}  stale {t['stale_flags']:>4}  "
            f"mic {t['mic_fail']:>5}  rekey_drop {t['rekey_completion_dropped']:>3}  "
            f"pairs {v['pairs_diverged']}/{v['pairs_total']}  "
            f"ctrl {v['negative_control_detected']}/{v['negative_control_total']}  "
            f"p95 {v['wake_lat_p95_ms']} ms"
        )
    if not args.no_sweep:
        report["corruption_sweep"] = corruption_sweep()
        for row in report["corruption_sweep"]:
            print("rate", row["rate"], {k: row[k] for k in ("C", "D", "E")})
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
