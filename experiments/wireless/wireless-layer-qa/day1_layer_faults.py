"""무선 링크 4계층(PHY · MAC · Driver · SDK) 장애 주입 시뮬레이터.

텔레메트리 프레임 256 B 를 100 Hz(10 ms 간격)로 60초, 총 6,000프레임 보낸다.
링크를 PHY -> MAC -> Driver(호스트 큐) -> SDK(앱 콜백) 순서로 통과시키고,
계층마다 다른 장애를 하나씩만 켠 뒤 아래를 잰다.

  - CRC 오류 프레임 수 (PHY)
  - 재전송 프레임 수 / 재전송률 (MAC, PHY 재전송도 여기로 올라온다)
  - 드라이버 큐 드롭 수 (Driver)
  - SDK 콜백 지연으로 데드라인을 넘긴 수 (SDK)
  - 앱 체감 지연 p50 / p95 / p99, 데드라인(50 ms) 내 도착률

실행:
    python3 experiments/wireless/wireless-layer-qa/day1_layer_faults.py
    python3 experiments/wireless/wireless-layer-qa/day1_layer_faults.py --json reports/wireless-layer-qa/day1.json
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "wireless-layer-qa"

FRAME_BYTES = 256
FRAME_BITS = FRAME_BYTES * 8
INTERVAL_MS = 10.0  # 100 Hz
DURATION_S = 60.0
N_FRAMES = int(DURATION_S * 1000 / INTERVAL_MS)
DEADLINE_MS = 50.0  # 텔레메트리 신선도 요구
AIR_MS = 1.2  # 1회 전송 점유 시간
RETRY_LIMIT = 7
SEEDS = [101, 102, 103, 104, 105]


@dataclass
class Scenario:
    name: str
    label: str
    ber: float = 2.0e-7  # PHY 비트 오류율
    access_lo: float = 0.30  # MAC 채널 접근 지연(ms)
    access_hi: float = 1.20
    cw_extra: float = 0.0  # 경합 시 백오프 추가 확률
    collision_p: float = 0.0  # 충돌로 재전송되는 확률(CRC 오류 없음)
    service_ms: float = 1.00  # 드라이버 1프레임 처리 시간
    qcap: int = 128  # 드라이버 큐 용량
    stall_cycle_s: float = 0.0  # 드라이버/이벤트루프 정지 주기
    stall_ms: float = 0.0  # 정지 길이
    stall_target: str = ""  # "driver" | "sdk"


SCENARIOS = [
    Scenario("baseline", "정상 링크"),
    Scenario("phy", "PHY — RF 열화 (BER 2.8e-5)", ber=2.8e-5),
    Scenario(
        "mac",
        "MAC — 경합·충돌 (CW 2배 35 %, 충돌 9 %)",
        cw_extra=0.35,
        access_lo=1.2,
        access_hi=6.0,
        collision_p=0.09,
    ),
    Scenario(
        "driver",
        "Driver — SDIO 정지 (5 s마다 700 ms, 큐 32)",
        service_ms=1.0,
        qcap=32,
        stall_cycle_s=5.0,
        stall_ms=700.0,
        stall_target="driver",
    ),
    Scenario(
        "sdk",
        "SDK — 이벤트루프 정지 (2.5 s마다 80 ms)",
        stall_cycle_s=2.5,
        stall_ms=80.0,
        stall_target="sdk",
    ),
]


@dataclass
class Frame:
    idx: int
    t_send: float
    crc_error: bool = False
    attempts: int = 0
    t_mac_done: float = 0.0
    access: float = 0.0
    drop_driver: bool = False
    t_deliver: float = 0.0
    timeout: bool = False
    latency: float = 0.0


def _crc_prob(ber: float, bits: int) -> float:
    return 1.0 - (1.0 - ber) ** bits


def _stall_overlap(t0: float, t1: float, cycle_s: float, stall_ms: float) -> float:
    """[t0,t1] 구간이 주기 정지 창에 겹친 시간(ms)."""
    if cycle_s <= 0 or stall_ms <= 0:
        return 0.0
    cycle = cycle_s * 1000.0
    total = 0.0
    k = math.floor(t0 / cycle)
    while True:
        s = k * cycle + cycle - stall_ms
        e = k * cycle + cycle
        lo, hi = max(t0, s), min(t1, e)
        if hi > lo:
            total += hi - lo
        if s > t1:
            break
        k += 1
    return total


def run_once(sc: Scenario, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    p_crc = _crc_prob(sc.ber, FRAME_BITS)
    frames: list[Frame] = []

    # ── PHY + MAC: 프레임마다 전송 시도와 백오프를 뽑는다 ─────────────
    for i in range(N_FRAMES):
        t = i * INTERVAL_MS
        f = Frame(i, t)
        clock = t
        crc_ever = False
        for attempt in range(1, RETRY_LIMIT + 1):
            f.attempts = attempt
            # 채널 접근(백오프). 802.11 처럼 재전송마다 CW 가 2배로 늘고,
            # 경합 장애면 처음부터 긴 백오프가 걸린다.
            width = 4.0 * (2 ** (attempt - 1))
            if rng.random() < sc.cw_extra:
                backoff = rng.uniform(width, width + 18.0)
            else:
                backoff = rng.uniform(
                    sc.access_lo, min(sc.access_lo + width, sc.access_hi + width)
                )
            clock += backoff + AIR_MS
            if rng.random() < p_crc:
                crc_ever = True
                continue  # CRC 실패 -> 재전송
            if rng.random() < sc.collision_p:
                continue  # 충돌 -> 재전송(CRC 오류는 아님)
            break
        else:
            # 재전송 한도 소진: MAC 에서 버린다(프레임 유실)
            f.crc_error = crc_ever
            f.t_mac_done = clock
            f.drop_driver = True  # 집계는 driver_drop 이 아니라 mac_drop
            f.latency = float("nan")
            f.timeout = True
            f.attempts = -RETRY_LIMIT
            frames.append(f)
            continue
        f.crc_error = crc_ever
        f.t_mac_done = clock
        f.access = clock - t - f.attempts * AIR_MS
        frames.append(f)

    # ── Driver: 단일 서버 큐. 정지 창에서는 배출이 멈춘다 ─────────────
    mac_ok = [f for f in frames if f.attempts > 0]
    mac_ok.sort(key=lambda f: f.t_mac_done)
    queue: list[Frame] = []
    free_at = -1e9
    driver_drops = 0
    dropped: set[int] = set()
    for f in mac_ok:
        arrive = f.t_mac_done
        # 이미 처리가 시작된 프레임은 큐에서 빠진다
        while queue and queue[0].t_deliver <= arrive:
            queue.pop(0)
        start = max(arrive, free_at)
        if sc.stall_target == "driver":
            # 버스 정지 창 안에서는 배출이 멈춘다 -> 창 끝까지 밀린다
            cycle = sc.stall_cycle_s * 1000.0
            k = math.floor(start / cycle)
            s = k * cycle + cycle - sc.stall_ms
            if s <= start < k * cycle + cycle:
                start = k * cycle + cycle
        if len(queue) >= sc.qcap:
            driver_drops += 1
            dropped.add(f.idx)
            f.attempts = 0
            f.timeout = True
            f.latency = float("nan")
            continue
        f.t_deliver = start
        queue.append(f)
        free_at = start + sc.service_ms
    mac_ok = [f for f in mac_ok if f.idx not in dropped]

    # ── SDK: 콜백 전달. 이벤트루프 정지 창에 걸리면 창 끝까지 밀린다 ──
    for f in mac_ok:
        d = f.t_deliver
        if sc.stall_target == "sdk":
            cycle = sc.stall_cycle_s * 1000.0
            k = math.floor(d / cycle)
            s = k * cycle + cycle - sc.stall_ms
            if s <= d < k * cycle + cycle:
                d = k * cycle + cycle + 0.1
        f.t_deliver = d
        f.latency = d - f.t_send
        f.timeout = f.latency > DEADLINE_MS

    delivered = [f for f in mac_ok if not f.timeout]
    lat = np.array([f.latency for f in delivered])
    # MAC 재전송률: 시도 2회 이상 비율
    retried = sum(1 for f in mac_ok if f.attempts > 1)
    crc_frames = sum(1 for f in mac_ok if f.crc_error)
    mac_drops = N_FRAMES - len(mac_ok)
    timeouts = sum(1 for f in mac_ok if f.timeout)

    # 최장 연속 미도착(버스트 유실)
    worst = cur = 0
    for f in frames:
        gone = (f.attempts <= 0) or f.timeout
        cur = cur + 1 if gone else 0
        worst = max(worst, cur)

    return {
        "seed": seed,
        "sent": N_FRAMES,
        "mac_drop": mac_drops,
        "driver_drop": driver_drops,
        "crc_frames": crc_frames,
        "retried": retried,
        "timeouts": timeouts,
        "delivered": len(delivered),
        "delivery_pct": 100.0 * len(delivered) / N_FRAMES,
        "p50": float(np.percentile(lat, 50)) if len(lat) else float("nan"),
        "p95": float(np.percentile(lat, 95)) if len(lat) else float("nan"),
        "p99": float(np.percentile(lat, 99)) if len(lat) else float("nan"),
        "burst": worst,
        "access_p95": float(np.percentile([f.access for f in mac_ok], 95))
        if mac_ok
        else float("nan"),
        "mean_attempts": float(np.mean([f.attempts for f in mac_ok]))
        if mac_ok
        else 0.0,
        "_lat": lat.tolist(),
        "_timeline": [(f.idx, f.latency if f.attempts > 0 else None) for f in frames],
    }


def aggregate(sc: Scenario) -> dict:
    runs = [run_once(sc, s) for s in SEEDS]
    keys = [
        "mac_drop",
        "driver_drop",
        "crc_frames",
        "retried",
        "timeouts",
        "delivered",
        "delivery_pct",
        "p50",
        "p95",
        "p99",
        "burst",
        "access_p95",
        "mean_attempts",
    ]
    agg = {
        "name": sc.name,
        "label": sc.label,
        "seeds": SEEDS,
        "sent": N_FRAMES,
        "metrics": {},
    }
    for k in keys:
        vals = np.array([r[k] for r in runs], dtype=float)
        agg["metrics"][k] = {
            "mean": float(vals.mean()),
            "min": float(vals.min()),
            "max": float(vals.max()),
        }
    # 대표 런(중앙값)의 타임라인·분포를 그림용으로 보관
    idx = int(np.argsort([r["p95"] for r in runs])[len(runs) // 2])
    agg["timeline"] = runs[idx]["_timeline"]
    agg["lat_sample"] = runs[idx]["_lat"]
    return agg


def naive_checks(sc: Scenario) -> dict:
    """계층 카운터 없이 '그냥 돌리는' 검사 3종의 통과 여부.

    ping      : 1 Hz 32 B 프로브 60발, 손실 2 % 이하 + p95 RTT 25 ms 이하
    throughput: 벌크 전송 처리량(이론 12 Mbps) 8 Mbps 이상
    telemetry : 앱 프레임 99.5 % 이상이 50 ms 안에 도착
    """
    sim = run_once(sc, SEEDS[0])
    p_bit = sc.ber
    p_crc_ping = _crc_prob(p_bit, 32 * 8)
    rng = np.random.default_rng(SEEDS[0] + 900)
    rtts, lost = [], 0
    for i in range(60):
        ok = False
        rtt = 0.0
        for attempt in range(1, RETRY_LIMIT + 1):
            rtt += rng.uniform(sc.access_lo, sc.access_hi) * 2 + AIR_MS * 2
            if rng.random() < p_crc_ping:
                continue
            ok = True
            break
        if ok:
            rtts.append(rtt)
        else:
            lost += 1
    ping_loss = 100.0 * lost / 60
    ping_p95 = float(np.percentile(rtts, 95)) if rtts else 999.0
    ping_ok = ping_loss <= 2.0 and ping_p95 <= 25.0

    # 벌크 처리량: 시도당 점유 시간이 늘면 그만큼 처리량이 깎인다
    eff = 12.0 / max(sim["mean_attempts"], 1.0)
    thr = eff * (sim["delivery_pct"] / 100.0)
    thr_ok = thr >= 8.0

    tel_ok = sim["delivery_pct"] >= 99.5
    return {
        "ping": {"loss_pct": ping_loss, "p95_ms": ping_p95, "pass": ping_ok},
        "throughput": {"mbps": thr, "pass": thr_ok},
        "telemetry": {"delivery_pct": sim["delivery_pct"], "pass": tel_ok},
        "passes": int(ping_ok) + int(thr_ok) + int(tel_ok),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    report = {"scenarios": []}
    for sc in SCENARIOS:
        agg = aggregate(sc)
        agg["naive"] = naive_checks(sc)
        report["scenarios"].append(agg)
        m = agg["metrics"]
        n = agg["naive"]
        print(
            f"[{sc.name:8s}] 도달 {m['delivery_pct']['mean']:6.2f}%  "
            f"p50 {m['p50']['mean']:6.2f}  p95 {m['p95']['mean']:7.2f}  "
            f"p99 {m['p99']['mean']:7.2f} ms | CRC {m['crc_frames']['mean']:5.0f}  "
            f"재전송 {m['retried']['mean']:5.0f}  큐드롭 {m['driver_drop']['mean']:5.0f}  "
            f"타임아웃 {m['timeouts']['mean']:5.0f} | "
            f"ping {'PASS' if n['ping']['pass'] else 'FAIL'} "
            f"({n['ping']['p95_ms']:.1f} ms, 손실 {n['ping']['loss_pct']:.1f}%) "
            f"thr {'PASS' if n['throughput']['pass'] else 'FAIL'} ({n['throughput']['mbps']:.1f} Mbps) "
            f"tel {'PASS' if n['telemetry']['pass'] else 'FAIL'}"
        )

    if args.json:
        p = Path(args.json)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, ensure_ascii=False, indent=1))
        print("saved", p)


if __name__ == "__main__":
    main()
