"""RF congestion and interference triage (wireless FW QA day 11).

A 2.4 GHz station shares its channel with four different kinds of neighbour. They all
show up as "the link got worse", and three of them look identical if the only number you
keep is the retry counter:

* **same-channel** — another BSS on ch 6. Carrier sense works, so almost nothing collides;
  what it costs is air time, and air time shows up first as latency.
* **adjacent-channel** — an AP on ch 4, 10 MHz away. The station still decodes enough of
  it to lose the end of its own frames, but carrier sense does not trip, so it transmits
  into it. This one is retries.
* **non-WiFi** — a 2.45 GHz leak (microwave, video link, badly shielded USB 3 hub). The
  energy is real but there is no PLCP header, so it counts as busy air time that cannot
  be attributed to any MPDU. This one is jitter with a clean retry counter.
* **hidden node** — a peer the station cannot hear at all. Up-link retries look normal
  because the station's own transmissions are fine; the damage lands on the AP's
  reception of down-link frames, which a single-ended station cannot attribute.

So the run measures four things that answer four different questions — attributed air
time, unattributed air time, up-link retry rate, down-link PER — plus the scan's spectral
overlap index, and asks whether a rule over them still names the right cause when the
numbers are close.

    python3 experiments/wireless/day11/rf_congestion.py --json reports/wireless-day11/rf.json
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

RUN_S = 300.0  # 5 min per run, 1 ms slots
SLOT_MS = 1
N_MS = int(RUN_S * 1000 / SLOT_MS)
SEEDS = (11, 22, 33)

UL_HZ = 100  # control-loop telemetry, one small frame every 10 ms
DL_HZ = 20  # AP keeps a slow down-link
FRAME_MS = 1.2
RETRY_LIMIT = 7
JITTER_BASE_MS = 0.4

# 2.4 GHz channel centres, 5 MHz apart.
CHANNEL_MHZ = {
    1: 2412,
    2: 2417,
    3: 2422,
    4: 2427,
    5: 2432,
    6: 2437,
    7: 2442,
    8: 2447,
    9: 2452,
    10: 2457,
    11: 2462,
    12: 2467,
    13: 2472,
}
OWN_CHANNEL = 6
OWN_RSSI = -58.0
CH_HALF_BW_MHZ = 10.0  # 20 MHz channel

# ── what the four neighbours look like ───────────────────────────────────────
SCENARIOS = {
    "S0": dict(
        label="간섭 없음",
        kind="clean",
        expected="none",
        neighbors=(),
        nci=None,
        hidden=None,
        retry_base=0.004,
        dl_base=0.002,
    ),
    "S1": dict(
        label="동일 채널 인접 AP",
        kind="same_channel",
        expected="cci",
        neighbors=(dict(name="AP-B", channel=6, rssi=-58.0, duty=0.42, gap_ms=16.0),),
        nci=None,
        hidden=None,
        retry_base=0.004,
        dl_base=0.002,
    ),
    "S2": dict(
        label="인접 채널 AP(ch 4)",
        kind="adjacent_channel",
        expected="aci",
        neighbors=(dict(name="AP-C", channel=4, rssi=-52.0, duty=0.46, gap_ms=6.0),),
        nci=None,
        hidden=None,
        retry_base=0.004,
        dl_base=0.002,
    ),
    "S3": dict(
        label="비WiFi 누설(2.45 GHz)",
        kind="non_wifi",
        expected="nci",
        neighbors=(),
        nci=dict(rssi=-64.0, burst_ms=90, period_ms=400, jitter_ms=15),
        nci_rssi=-64.0,
        hidden=None,
        retry_base=0.004,
        dl_base=0.002,
    ),
    "S4": dict(
        label="숨은 노드(피어 -88 dBm)",
        kind="hidden",
        expected="hidden",
        neighbors=(),
        nci=None,
        hidden=dict(
            rssi=-88.0, duty=0.20, dl_per=0.065, ap_dl_retry=0.012, ap_rssi=-66.0
        ),
        retry_base=0.004,
        dl_base=0.002,
    ),
    # The control: a second station on the same AP, a few metres away. Whatever it sees is
    # the environment, not the device, and it is the level a threshold must stay above.
    "S5": dict(
        label="참조 단말(같은 AP, 4 m)",
        kind="reference",
        expected="none",
        neighbors=(dict(name="AP-D", channel=6, rssi=-74.0, duty=0.22, gap_ms=12.0),),
        nci=None,
        hidden=None,
        retry_base=0.004,
        dl_base=0.002,
    ),
}
SCENARIO_ORDER = list(SCENARIOS)
CAUSES = ("none", "cci", "aci", "nci", "hidden")
CAUSE_KO = dict(
    none="간섭 없음",
    cci="동일 채널",
    aci="인접 채널",
    nci="비WiFi 누설",
    hidden="숨은 노드",
)

# ── gate thresholds ─────────────────────────────────────────────────────────
LIMITS = dict(
    attr_occ_pct=40.0,
    unattr_occ_pct=5.0,
    aci_index=0.30,
    ul_retry_pct=5.0,
    dl_per_pct=1.0,
    jitter_p99_ms=25.0,
)


# ── spectrum ────────────────────────────────────────────────────────────────
def channel_delta_mhz(a: int, b: int) -> float:
    return float(CHANNEL_MHZ[a] - CHANNEL_MHZ[b])


def overlap_weight(delta_mhz: float) -> float:
    """Raised-cosine spectral overlap of two 20 MHz channels, centre distance `delta_mhz`.

    0 MHz → 1.000, 5 MHz → 0.729, 10 MHz → 0.250, 15 MHz → 0.021, 20 MHz → 0.
    This is the share of the neighbour's energy that lands inside our band, and the same
    share of our frames its energy can damage.
    """
    d = abs(float(delta_mhz))
    if d >= 2 * CH_HALF_BW_MHZ:
        return 0.0
    return (0.5 * (1.0 + math.cos(math.pi * d / (2 * CH_HALF_BW_MHZ)))) ** 2


def aci_index(neighbors) -> float:
    """"Adjacent-channel" interference index: Σ w(Δf) · 10^((RSSI_n − RSSI_own)/10).

    Same-channel neighbours are excluded on purpose — they are air time, not leakage,
    and counting them here would make one number answer two questions.
    """
    total = 0.0
    for nb in neighbors:
        w = overlap_weight(channel_delta_mhz(nb["channel"], OWN_CHANNEL))
        if w >= 1.0:
            continue
        total += w * 10.0 ** ((nb["rssi"] - OWN_RSSI) / 10.0)
    return total


def neighbour_index(nb) -> float:
    w = overlap_weight(channel_delta_mhz(nb["channel"], OWN_CHANNEL))
    return w * 10.0 ** ((nb["rssi"] - OWN_RSSI) / 10.0)


# ── the air ─────────────────────────────────────────────────────────────────
def _busy(rng, duty: float, gap_ms: float, n_ms: int) -> np.ndarray:
    """Alternating on/gap air time with the requested duty cycle."""
    busy = np.zeros(n_ms, dtype=bool)
    on_mean = max(1.0, gap_ms * duty / max(1e-6, 1.0 - duty))
    t = int(rng.integers(0, max(1, int(gap_ms))))
    while t < n_ms:
        on = max(1, int(rng.exponential(on_mean)))
        busy[t : t + on] = True
        t += on + max(1, int(rng.exponential(gap_ms)))
    return busy


def _bursts(
    rng, burst_ms: int, period_ms: int, jitter_ms: int, n_ms: int
) -> np.ndarray:
    """A leak that switches on for `burst_ms` out of every `period_ms` (microwave)."""
    busy = np.zeros(n_ms, dtype=bool)
    t = int(rng.integers(0, period_ms))
    while t < n_ms:
        on = burst_ms + int(rng.integers(0, jitter_ms + 1))
        busy[t : t + on] = True
        t += period_ms + int(rng.integers(-jitter_ms, jitter_ms + 1))
    return busy


def _arrivals(rng, hz: int, n_ms: int) -> np.ndarray:
    step = max(1, int(round(1000.0 / hz)))
    base = np.arange(0, n_ms, step)
    jitter = rng.integers(-2, 3, size=len(base))
    return np.clip(base + jitter, 0, n_ms - 1)


def timeline(scn: str, seed: int) -> dict:
    """The air as the station sees it, plus every frame it sent and received."""
    s = SCENARIOS[scn]
    rng = np.random.default_rng(seed * 7919 + sum(map(ord, scn)))
    n = N_MS

    neigh = []
    for nb in s["neighbors"]:
        busy = _busy(rng, nb["duty"], nb["gap_ms"], n)
        w = overlap_weight(channel_delta_mhz(nb["channel"], OWN_CHANNEL))
        # Carrier sense at an offset is unreliable: it trips on a share of the frames
        # roughly equal to the spectral overlap.
        visible = rng.random(n) < w
        neigh.append(
            dict(
                name=nb["name"],
                channel=nb["channel"],
                rssi=nb["rssi"],
                duty=nb["duty"],
                w=w,
                busy=busy,
                visible=visible,
                index=neighbour_index(nb),
            )
        )

    nci_busy = np.zeros(n, dtype=bool)
    if s["nci"]:
        c = s["nci"]
        nci_busy = _bursts(rng, c["burst_ms"], c["period_ms"], c["jitter_ms"], n)

    busy_cs = nci_busy.copy()
    attr = np.zeros(n, dtype=bool)
    for nb in neigh:
        busy_cs |= nb["busy"] & nb["visible"]
        attr |= nb["busy"] & nb["visible"]

    # our own frames: 100 Hz, each 1.2 ms
    arrivals = _arrivals(rng, UL_HZ, n)
    free = np.flatnonzero(~busy_cs)
    pos = np.searchsorted(free, arrivals)
    start = np.where(
        pos < len(free), free[np.clip(pos, 0, max(len(free) - 1, 0))], n - 1
    )
    latency = (
        (start - arrivals) + JITTER_BASE_MS + rng.gamma(2.0, 0.35, size=len(arrivals))
    )

    collide = np.zeros(len(arrivals), dtype=bool)
    for nb in neigh:
        at = nb["busy"][start]
        miss = ~nb["visible"][start]
        collide |= at & miss & (rng.random(len(arrivals)) < nb["w"] * 0.9)
        # an arrival race: the neighbour starts inside our preamble
        race = (~nb["busy"][start]) & nb["busy"][np.minimum(start + 1, n - 1)]
        collide |= race & (rng.random(len(arrivals)) < 0.15 * nb["w"])
    if s["nci"]:
        collide |= nci_busy[start] & (rng.random(len(arrivals)) < 0.03)
    failed = collide | (rng.random(len(arrivals)) < s["retry_base"])

    # down-link: frames arrive from the AP; anything with energy in our band hurts
    dl_at = _arrivals(rng, DL_HZ, n)
    dl_bad = np.zeros(len(dl_at), dtype=bool)
    for nb in neigh:
        share = nb["w"] * (1.0 - nb["w"]) * 0.5
        dl_bad |= nb["busy"][dl_at] & (rng.random(len(dl_at)) < share)
    if s["nci"]:
        dl_bad |= nci_busy[dl_at] & (rng.random(len(dl_at)) < 0.02)
    if s["hidden"]:
        dl_bad |= rng.random(len(dl_at)) < s["hidden"].get("dl_per", 0.0) * 0.9
    dl_bad |= rng.random(len(dl_at)) < s["dl_base"]

    own_duty = UL_HZ * FRAME_MS / 1000.0
    attributed = attr
    return dict(
        scn=scn,
        seed=seed,
        n_ms=n,
        neighbors=neigh,
        nci_busy=nci_busy,
        busy_cs=busy_cs,
        attributed_mask=attributed,
        own_duty=own_duty,
        attr_occ=(attributed.mean() + own_duty),
        unattr_occ=float(nci_busy.mean()),
        arrivals=arrivals,
        start=start,
        latency=latency,
        failed=failed,
        dl_at=dl_at,
        dl_bad=dl_bad,
    )


def features(scn: str, seed: int) -> dict:
    """The five numbers a station can actually keep, per run."""
    t = timeline(scn, seed)
    lat = np.sort(t["latency"])
    return dict(
        scn=scn,
        seed=seed,
        attr_occ_pct=100.0 * t["attr_occ"],
        unattr_occ_pct=100.0 * t["unattr_occ"],
        ul_retry_pct=100.0 * float(t["failed"].mean()),
        dl_per_pct=100.0 * float(t["dl_bad"].mean()),
        jitter_p99_ms=float(np.percentile(lat, 99)),
        jitter_p50_ms=float(np.percentile(lat, 50)),
        jitter_max_ms=float(lat[-1]),
        aci_index=aci_index(SCENARIOS[scn]["neighbors"]),
        n_ul=len(t["arrivals"]),
        n_dl=len(t["dl_at"]),
    )


# ── judging the cause ───────────────────────────────────────────────────────
def scan_bss(scn: str, with_ap_view: bool = False) -> list:
    """What a scan returns. A station stops around -85 dBm; the AP hears more."""
    s = SCENARIOS[scn]
    rows = []
    for nb in s["neighbors"]:
        rows.append(
            dict(
                name=nb["name"],
                channel=nb["channel"],
                rssi=nb["rssi"],
                delta_mhz=channel_delta_mhz(nb["channel"], OWN_CHANNEL),
                weight=overlap_weight(channel_delta_mhz(nb["channel"], OWN_CHANNEL)),
                index=neighbour_index(nb),
                seen_by="station" if nb["rssi"] > -85 else "AP",
            )
        )
    h = s["hidden"]
    if h:
        rows.append(
            dict(
                name="PEER-1",
                channel=OWN_CHANNEL,
                rssi=h.get("ap_rssi", h["rssi"]) if with_ap_view else h["rssi"],
                delta_mhz=0.0,
                weight=1.0,
                index=1.0,
                seen_by="AP" if with_ap_view else "공란(단말 감도 밖)",
            )
        )
    return rows


def classify_single_ended(f: dict) -> dict:
    """What one station can conclude on its own. Ordered from the most specific clue.

    A cause that the evidence cannot separate is reported as unresolved instead of being
    forced into the nearest bucket — an unresolved cause is a red gate cell, not a guess.
    """
    if (
        f["dl_per_pct"] > 2.0
        and f["ul_retry_pct"] < 3.0
        and f["aci_index"] < LIMITS["aci_index"]
        and f["attr_occ_pct"] < 25.0
        and f["jitter_p99_ms"] < LIMITS["jitter_p99_ms"]
    ):
        return dict(
            cause="unresolved",
            label="숨은 노드 의심",
            confidence=0.5,
            why="상향 재전송은 정상인데 하향 PER만 6 %대 · 단말 스캔에 안 보인다",
        )
    if f["unattr_occ_pct"] > LIMITS["unattr_occ_pct"]:
        return dict(
            cause="nci",
            label="비WiFi 누설",
            confidence=0.9,
            why=f"비귀속 점유 {f['unattr_occ_pct']:.1f} % — MPDU로 설명되지 않는 에너지",
        )
    if f["aci_index"] > LIMITS["aci_index"]:
        return dict(
            cause="aci",
            label="인접 채널",
            confidence=0.9,
            why=f"ACI 지수 {f['aci_index']:.2f} · 재전송 {f['ul_retry_pct']:.1f} %",
        )
    if f["attr_occ_pct"] > LIMITS["attr_occ_pct"]:
        return dict(
            cause="cci",
            label="동일 채널",
            confidence=0.9,
            why=f"귀속 점유 {f['attr_occ_pct']:.1f} % — 충돌이 아니라 대기 시간",
        )
    return dict(
        cause="none", label="간섭 없음", confidence=0.9, why="네 지표 모두 한계 안"
    )


def classify_with_ap(f: dict, ap_view: dict) -> dict:
    """Same evidence plus the AP's side: its retry counter and its own scan."""
    out = classify_single_ended(f)
    if out["cause"] != "unresolved":
        return out
    peer = [
        r
        for r in ap_view.get("scan", [])
        if r["seen_by"] == "AP" and r["delta_mhz"] == 0.0
    ]
    if peer and ap_view.get("ap_dl_retry_pct", 0.0) > 1.0:
        return dict(
            cause="hidden",
            label="숨은 노드",
            confidence=0.95,
            why=f"AP 스캔에 {peer[0]['name']} {peer[0]['rssi']:.0f} dBm · "
            f"AP 하향 재전송 {ap_view['ap_dl_retry_pct']:.1f} %",
        )
    return dict(
        cause="unresolved",
        label="원인 미확정",
        confidence=0.3,
        why="AP 시점에도 같은 채널 피어가 없다 — 다른 축을 봐야 한다",
    )


def retry_only(f: dict, thr: float = LIMITS["ul_retry_pct"]) -> dict:
    hit = f["ul_retry_pct"] > thr
    return dict(
        cause="aci" if hit else "none",
        detected=hit,
        label="간섭(재전송 기준)" if hit else "정상",
    )


def occupancy_only(f: dict, thr: float = LIMITS["attr_occ_pct"]) -> dict:
    hit = (f["attr_occ_pct"] + f["unattr_occ_pct"]) > thr
    return dict(
        cause="unknown" if hit else "none",
        detected=hit,
        label="간섭(점유율 기준)" if hit else "정상",
    )


# ── the run ─────────────────────────────────────────────────────────────────
def run(seeds=SEEDS) -> dict:
    rows = {s: [features(s, seed) for seed in seeds] for s in SCENARIO_ORDER}
    per_scn = {}
    for s, rs in rows.items():
        ap_retry = (
            SCENARIOS[s]["hidden"].get("ap_dl_retry", 0.0) * 100.0
            if SCENARIOS[s]["hidden"]
            else 0.0
        )
        f = dict(
            scn=s,
            label=SCENARIOS[s]["label"],  # type: ignore[index]
            expected=SCENARIOS[s]["expected"],
            attr_occ_pct=_mean(r["attr_occ_pct"] for r in rs),
            unattr_occ_pct=_mean(r["unattr_occ_pct"] for r in rs),
            ul_retry_pct=_mean(r["ul_retry_pct"] for r in rs),
            dl_per_pct=_mean(r["dl_per_pct"] for r in rs),
            jitter_p99_ms=_mean(r["jitter_p99_ms"] for r in rs),
            jitter_p50_ms=_mean(r["jitter_p50_ms"] for r in rs),
            jitter_max_ms=max(r["jitter_max_ms"] for r in rs),
            aci_index=aci_index(SCENARIOS[s]["neighbors"]),
            ap_dl_retry_pct=ap_retry,
            ap_scan=scan_bss(s, with_ap_view=True),
            runs=rs,
        )
        per_scn[s] = f

    # three ways to name the cause, scored on the same five runs
    judges = []
    for name in ("retry_only", "occupancy_only", "single_ended", "with_ap"):
        detected = cause_ok = 0
        details = {}
        for s in SCENARIO_ORDER:
            f = per_scn[s]
            if name == "retry_only":
                v = retry_only(f)
                got, det = v["cause"], v["detected"]
            elif name == "occupancy_only":
                v = occupancy_only(f)
                got, det = v["cause"], v["detected"]
            elif name == "single_ended":
                v = classify_single_ended(f)
                got = v["cause"]
                det = got not in ("none", "unresolved")
            else:
                v = classify_with_ap(
                    f, dict(scan=f["ap_scan"], ap_dl_retry_pct=f["ap_dl_retry_pct"])
                )
                got = v["cause"]
                det = got not in ("none", "unresolved")
            truth = f["expected"]
            hit = got == truth
            if truth != "none":
                detected += int(det)
                cause_ok += int(hit)
            elif got != "none" and got != "unresolved":
                detected -= 1  # false alarm on a clean channel costs a point
            details[s] = dict(
                got=got, label=v["label"], truth=truth, hit=hit, detected=det
            )
        judges.append(
            dict(judge=name, detected=detected, causes=cause_ok, of=4, details=details)
        )

    return dict(
        run_s=RUN_S,
        seeds=list(seeds),
        ul_hz=UL_HZ,
        dl_hz=DL_HZ,
        limits=dict(LIMITS),
        scenarios=per_scn,
        judges=judges,
        sweeps=sweeps(per_scn),
        gate=gate_matrix(per_scn),
        gate_ap=gate(per_scn["S4"], ap_view=True),
    )


def _mean(values) -> float:
    vals = list(values)
    return float(sum(vals) / len(vals)) if vals else 0.0


# ── how the measurement itself changes the answer ───────────────────────────
def telemetry_sweep(scn: str = "S3", seed: int = 11) -> list:
    """The same 300 s, logged four ways. Jitter is the number that survives logging."""
    t = timeline(scn, seed)
    lat, arr = t["latency"], t["arrivals"]
    out = []
    for label, keep in (
        ("프레임 단위", None),
        ("초당 최대값", 1000),
        ("초당 평균", -1000),
        ("10초 평균", -10000),
    ):
        if keep is None:
            series = lat
        else:
            width = abs(keep)
            bins = arr // width
            agg = {}
            mode_max = keep > 0
            for b, v in zip(bins, lat):
                if b in agg:
                    agg[b] = max(agg[b], v) if mode_max else agg[b] + v
                else:
                    agg[b] = v if mode_max else v
            if not mode_max:
                counts = {}
                for b in bins:
                    counts[b] = counts.get(b, 0) + 1
                agg = {b: agg[b] / counts[b] for b in agg}
            series = np.array(list(agg.values()))
        out.append(
            dict(
                label=label,
                samples=int(len(series)),
                p99=float(np.percentile(series, 99)),
                p50=float(np.percentile(series, 50)),
                mean=float(np.mean(series)),
            )
        )
    return out


def retry_threshold_sweep(per_scn: dict) -> list:
    """Move the retry-only threshold and watch which neighbours disappear."""
    out = []
    for thr in (1.0, 2.0, 3.0, 5.0, 8.0, 12.0):
        caught, missed, false_alarm = [], [], []
        for s in SCENARIO_ORDER:
            f = per_scn[s]
            v = retry_only(f, thr)
            if f["expected"] == "none":
                if v["detected"]:
                    false_alarm.append(s)
            elif v["detected"]:
                caught.append(s)
            else:
                missed.append(s)
        out.append(
            dict(
                threshold_pct=thr,
                caught=caught,
                missed=missed,
                caught_n=len(caught),
                false_alarm=false_alarm,
                false_alarm_n=len(false_alarm),
            )
        )
    return out


def scan_dwell_sweep() -> list:
    """A scan that dwells 100 ms per channel cannot see a 90 ms burst every 400 ms."""
    burst, period = 90, 400
    out = []
    for dwell in (25, 50, 100, 200, 400, 800):
        single = min(1.0, (dwell + burst) / period)
        out.append(
            dict(
                dwell_ms=dwell,
                single_pct=100.0 * single,
                three_pct=100.0 * (1.0 - (1.0 - single) ** 3),
            )
        )
    return out


def sweeps(per_scn: dict | None = None) -> dict:
    if per_scn is None:
        per_scn = scenario_means()
    return dict(
        telemetry=telemetry_sweep(),
        retry=retry_threshold_sweep(per_scn),
        dwell=scan_dwell_sweep(),
    )


def scenario_means(seeds=SEEDS) -> dict:
    """Just the five numbers per scenario — enough for the sweeps and the gate notes."""
    out = {}
    for s in SCENARIO_ORDER:
        rs = [features(s, seed) for seed in seeds]
        out[s] = {
            k: _mean(r[k] for r in rs)
            for k in (
                "attr_occ_pct",
                "unattr_occ_pct",
                "ul_retry_pct",
                "dl_per_pct",
                "jitter_p99_ms",
                "aci_index",
            )
        }
        out[s]["expected"] = SCENARIOS[s]["expected"]
    return out


# ── the gate ────────────────────────────────────────────────────────────────
def gate(scn_or_features, ap_view: bool = False) -> dict:
    """Six release criteria. Every one of them is a measurement; a value that was not
    measured is red, and a cause that could not be attributed is red too."""
    f = scn_or_features
    checks = []

    def add(key, ko, ok, value, note):
        checks.append(dict(key=key, label=ko, ok=bool(ok), value=value, note=note))

    add(
        "attr_occ",
        "귀속 점유율",
        f["attr_occ_pct"] <= LIMITS["attr_occ_pct"],
        round(f["attr_occ_pct"], 1),
        f"동일 채널 대기 시간 · 예산 {LIMITS['attr_occ_pct']:.0f} %",
    )
    add(
        "unattr_occ",
        "비귀속 점유율",
        f["unattr_occ_pct"] <= LIMITS["unattr_occ_pct"],
        round(f["unattr_occ_pct"], 1),
        f"MPDU로 설명되지 않는 에너지 · 예산 {LIMITS['unattr_occ_pct']:.0f} %",
    )
    add(
        "aci",
        "인접 채널 간섭지수",
        f["aci_index"] <= LIMITS["aci_index"],
        round(f["aci_index"], 2),
        f"Σ w(Δf)·전력비 · 예산 {LIMITS['aci_index']:.2f}",
    )
    add(
        "retry",
        "재전송·PER",
        f["ul_retry_pct"] <= LIMITS["ul_retry_pct"]
        and f["dl_per_pct"] <= LIMITS["dl_per_pct"],
        round(f["ul_retry_pct"], 1),
        f"상향 재전송 {LIMITS['ul_retry_pct']:.0f} % · 하향 PER {LIMITS['dl_per_pct']:.1f} % "
        f"(측정 {f['dl_per_pct']:.2f} %)",
    )
    add(
        "jitter",
        "지터 p99",
        f["jitter_p99_ms"] <= LIMITS["jitter_p99_ms"],
        round(f["jitter_p99_ms"], 1),
        f"제어 주기 100 ms의 1/4 · 한계 {LIMITS['jitter_p99_ms']:.0f} ms",
    )

    verdict = (
        classify_with_ap(
            f,
            dict(
                scan=f.get("ap_scan", []), ap_dl_retry_pct=f.get("ap_dl_retry_pct", 0.0)
            ),
        )
        if ap_view
        else classify_single_ended(f)
    )
    add(
        "cause",
        "원인 귀속",
        verdict["cause"] not in ("unresolved",),
        verdict["label"],
        verdict["why"],
    )

    red = [c["key"] for c in checks if not c["ok"]]
    return dict(
        label=f.get("label", ""),
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=red,
    )


def gate_matrix(per_scn: dict) -> dict:
    return {s: gate(f) for s, f in per_scn.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--seeds", type=int, default=3)
    args = ap.parse_args()

    seeds = SEEDS[: args.seeds]
    rep = run(seeds)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))

    print(
        f"run {rep['run_s']:.0f}s seeds={rep['seeds']} UL {rep['ul_hz']}Hz DL {rep['dl_hz']}Hz"
    )
    print(
        f"{'':3} {'시나리오':<22} {'귀속':>6} {'비귀속':>6} {'재전송':>6} {'PER':>5} "
        f"{'p99':>6} {'ACI':>5}  gate"
    )
    for s in SCENARIO_ORDER:
        f = rep["scenarios"][s]
        g = rep["gate"][s]
        print(
            f"{s:3} {f['label']:<22} {f['attr_occ_pct']:6.1f} {f['unattr_occ_pct']:6.1f} "
            f"{f['ul_retry_pct']:6.2f} {f['dl_per_pct']:5.2f} {f['jitter_p99_ms']:6.1f} "
            f"{f['aci_index']:5.2f}  {g['passed']}/6 red={g['red']}"
        )
    print(" judges")
    for j in rep["judges"]:
        print(
            f"   {j['judge']:<14} 간섭 검출 {j['detected']}/{j['of']}  "
            f"원인 적중 {j['causes']}/{j['of']}"
        )
    print(" telemetry (S3)")
    for e in rep["sweeps"]["telemetry"]:
        print(
            f"   {e['label']:<10} n={e['samples']:>5} p99 {e['p99']:6.1f} ms  "
            f"p50 {e['p50']:5.2f}  mean {e['mean']:5.2f}"
        )
    print(" retry threshold")
    for e in rep["sweeps"]["retry"]:
        print(
            f"   >{e['threshold_pct']:>4.0f}% caught {e['caught']} missed {e['missed']} "
            f"false_alarm {e['false_alarm']}"
        )
    print(" scan dwell")
    for e in rep["sweeps"]["dwell"]:
        print(
            f"   dwell {e['dwell_ms']:>4} ms single {e['single_pct']:5.1f}% "
            f"3 scans {e['three_pct']:5.1f}%"
        )
    print(
        " gate with the AP's view (S4):",
        rep["gate_ap"]["passed"],
        "/6",
        "red",
        rep["gate_ap"]["red"],
    )


if __name__ == "__main__":
    main()
