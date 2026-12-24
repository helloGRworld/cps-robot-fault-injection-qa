"""핸드오버·Beacon Loss — 로밍 중 미도착 구간, 재연결 지연, Beacon 유실률 재현 시뮬레이터.

무선 FW QA #5.

모델
  - 복도 48 m 를 0.8 m/s(약 4.8 km/h)로 60초 동안 걷는다.
  - AP1 은 0 m, AP2 는 40 m. 둘은 서로 다른 채널이다.
  - RSSI = -35 dBm - 30*log10(d[m]) + AR(1) 잡음(σ 1.8 dB, τ 150 ms).
  - 단말은 20 ms(50 pps)마다 앱 프레임을 보내고, AP 는 102.4 ms 마다 Beacon 을 보낸다.
  - 로밍 판단: 서빙 RSSI < 임계값(TH) 이고 후보가 서빙보다 히스테리시스(H) dB 이상 좋으면 스캔.
               연속 Beacon 미스가 N 회를 넘어도 스캔(비콘 미스 트리거).
  - 로밍 절차: 전수 스캔(11채널 × 35 ms) → 스캔 끝에서 후보 재확인 → auth → reassoc.
    사전 스캔(백그라운드)이 있으면 후보 채널만 8 ms, FT 면 auth 생략.
  - 스캔 구간에는 프레임이 도착하지 않는다(미도착 구간). 그동안 생성된 프레임은 큐에
    쌓였다가 연결이 돌아온 직후 한꺼번에 전송된다(버스트).
  - 스캔 끝에서 후보가 2 dB 이상 좋지 않으면 원래 AP 로 복귀한다(불필요 스캔).
  - 간섭 버스트 3회(12 s/27 s/43 s, 180~260 ms)는 Beacon 과 앱 프레임을 90 % 확률로 지운다.

변형
  A_sticky    TH -80 dBm, H 10 dB, 미스 12회 — 늦게 넘어간다
  B_default   TH -72 dBm, H 5 dB,  미스 6회  — 흔한 기본값
  C_pingpong  TH -68 dBm, H 1 dB,  미스 2회  — 일찍, 자주 넘어간다
  D_optimized B 와 같은 판단 + 사전 스캔(백그라운드) + FT(인증 생략)

실행:
    python3 experiments/wireless/wireless-layer-qa/day5_handover_beacon.py
    python3 experiments/wireless/wireless-layer-qa/day5_handover_beacon.py --json reports/wireless-layer-qa/day5.json
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "wireless-layer-qa"

WALK_S = 70.0
SPEED = 0.8  # m/s
AP1_X, AP2_X = 0.0, 40.0
PAUSE_FROM_S, PAUSE_TO_S = 25.0, 35.0  # 두 AP 중간(20 m)에서 10초 멈춤
PAUSE_X = 20.0
P0_DBM = -35.0
PATH_N = 30.0  # 10*n = 30 dB/decade
NOISE_SIGMA = 1.2  # 빠른 잡음 (ms 단위)
SHADOW_SIGMA = 2.5  # 느린 음영 (사람·짐이 지나가며 생기는 변화, 초 단위)
NOISE_TAU_MS = 120.0
SHADOW_TAU_MS = 2500.0
SENS_DBM = -84.0
BEACON_MS = 102.4
FRAME_MS = 20.0
COOLDOWN_MS = 1500.0
MIN_GAIN_DB = 2.0
QUEUE_MAX = 100
INTERFERENCE = [(12000.0, 200.0), (27000.0, 260.0), (43000.0, 180.0)]
SEEDS = [501, 502, 503, 504, 505]


@dataclass
class Variant:
    key: str
    label: str
    note: str
    th: float
    hyst: float
    miss_n: int
    prescan: bool = False
    ft: bool = False


VARIANTS = [
    Variant(
        "A", "A. 늦은 로밍 (Sticky)", "TH -80 · H 10 dB · 미스 12회", -80.0, 10.0, 12
    ),
    Variant("B", "B. 기본값", "TH -72 · H 5 dB · 미스 6회", -72.0, 5.0, 6),
    Variant(
        "C", "C. 잦은 로밍 (Ping-Pong)", "TH -68 · H 1 dB · 미스 2회", -68.0, 1.0, 2
    ),
    Variant(
        "D",
        "D. 사전 스캔 + FT",
        "B 와 같은 판단, 스캔 8 ms · 인증 생략",
        -72.0,
        5.0,
        6,
        True,
        True,
    ),
]


def frame_loss(rssi: float) -> float:
    """재전송을 포함한 실효 손실률. -76 dBm 위에서는 2 % 미만."""
    if rssi >= -68.0:
        return 0.003
    if rssi >= -76.0:
        return 0.003 + (-68.0 - rssi) / 8.0 * 0.017
    if rssi >= -80.0:
        return 0.020 + (-76.0 - rssi) / 4.0 * 0.080
    if rssi >= SENS_DBM:
        return 0.100 + (-80.0 - rssi) / 4.0 * 0.500
    return 0.92


def beacon_loss(rssi: float) -> float:
    if rssi >= -76.0:
        return 0.0
    if rssi >= SENS_DBM:
        return (-76.0 - rssi) / 8.0 * 0.75
    return 0.95


def in_interference(t: float) -> bool:
    return any(s <= t < s + d for s, d in INTERFERENCE)


def position(t_s: float) -> float:
    """0→20 m 걷고, 20 m 에서 10초 멈춤, 다시 48 m 까지 걷는다."""
    if t_s <= PAUSE_FROM_S:
        return SPEED * t_s
    if t_s <= PAUSE_TO_S:
        return PAUSE_X
    return PAUSE_X + SPEED * (t_s - PAUSE_TO_S)


def simulate(v: Variant, seed: int, keep_timeline: bool = False) -> dict:
    rng = np.random.default_rng(seed)
    rho_f = math.exp(-1.0 / NOISE_TAU_MS)
    sig_f = math.sqrt(1.0 - rho_f * rho_f) * NOISE_SIGMA
    rho_s = math.exp(-1.0 / SHADOW_TAU_MS)
    sig_s = math.sqrt(1.0 - rho_s * rho_s) * SHADOW_SIGMA

    noise = {1: 0.0, 2: 0.0}
    shadow = {1: 0.0, 2: 0.0}
    cur = 1
    state = "conn"
    state_end = 0.0
    last_roam_end = -10_000.0
    miss_count = 0
    next_beacon = BEACON_MS * 0.4
    next_frame = 0.0
    roam: dict | None = None

    frames_total = 0
    frames_lost_weak = 0
    frames_lost_blackout = 0
    delivered = 0
    last_delivered = -1.0
    max_gap = 0.0

    beacons_expected = 0
    beacons_missed = 0
    miss_runs: list[int] = []
    cur_miss_run = 0

    weak_ms = 0
    roams: list[dict] = []
    switched = 0
    by_reason = {"rssi": 0, "beacon": 0}
    spurious = 0
    wasted_ms = 0.0
    queue: list[float] = []
    bursts: list[int] = []
    timeline: list[int] = []
    per_sec: list[list[int]] = [[0, 0] for _ in range(int(WALK_S))]

    total_ms = int(WALK_S * 1000)

    def close_scan(t: float, switched_ap: bool) -> None:
        nonlocal state, last_roam_end, miss_count, roam, spurious, wasted_ms
        dur = t - roam["t_ms"]
        roam.update(dur_ms=dur, burst=len(queue), switched=switched_ap)
        roams.append(roam)
        bursts.append(len(queue))
        queue.clear()
        if not switched_ap:
            spurious += 1
            wasted_ms += dur
        state = "conn"
        last_roam_end = t
        miss_count = 0
        roam = None

    for t in range(total_ms):
        x = position(t / 1000.0)
        d1 = max(1.0, abs(x - AP1_X))
        d2 = max(1.0, abs(x - AP2_X))
        for k, d in ((1, d1), (2, d2)):
            noise[k] = rho_f * noise[k] + sig_f * rng.standard_normal()
            shadow[k] = rho_s * shadow[k] + sig_s * rng.standard_normal()
        rssi = {
            1: P0_DBM - PATH_N * math.log10(d1) + noise[1] + shadow[1],
            2: P0_DBM - PATH_N * math.log10(d2) + noise[2] + shadow[2],
        }

        interfered = in_interference(t)

        # ── Beacon 수신 판정 ──
        if t >= next_beacon:
            beacons_expected += 1
            p = beacon_loss(rssi[cur])
            if interfered:
                p = max(p, 0.90)
            if state != "conn" or rssi[cur] < SENS_DBM:
                beacons_missed += 1
                miss_count += 1
                cur_miss_run += 1
            elif rng.random() < p:
                beacons_missed += 1
                miss_count += 1
                cur_miss_run += 1
            else:
                miss_count = 0
                if cur_miss_run:
                    miss_runs.append(cur_miss_run)
                cur_miss_run = 0
            next_beacon += BEACON_MS

        # ── 앱 프레임 ──
        if t >= next_frame:
            next_frame += FRAME_MS
            frames_total += 1
            sec = min(int(t // 1000), int(WALK_S) - 1)
            ok = False
            if state == "conn":
                p = frame_loss(rssi[cur])
                if interfered:
                    p = max(p, 0.90)
                ok = rng.random() >= p
                if not ok:
                    frames_lost_weak += 1
            else:
                frames_lost_blackout += 1
                queue.append(t)
                if len(queue) > QUEUE_MAX:
                    queue.pop(0)
            per_sec[sec][1] += 1
            if ok:
                delivered += 1
                per_sec[sec][0] += 1
                max_gap = max(max_gap, t - last_delivered)
                last_delivered = t
            if keep_timeline:
                timeline.append(1 if ok else 0)

        # ── 상태 전이 ──
        if state == "scan" and t >= state_end:
            target = roam["target"]
            need = max(0.5, v.hyst * 0.5)  # 스캔 끝 재확인 — 히스테리시스의 절반
            if rssi[target] > rssi[cur] + need and rssi[target] >= SENS_DBM:
                state = "auth"
                state_end = t + (0.0 if v.ft else 4.0 + rng.uniform(0, 2))
            else:
                close_scan(t, switched_ap=False)  # 후보 없음 → 원래 AP 복귀
        elif state == "auth" and t >= state_end:
            state = "reassoc"
            state_end = t + 6.0 + rng.uniform(0, 4)
        elif state == "reassoc" and t >= state_end:
            cur = roam["target"]
            switched += 1
            close_scan(t, switched_ap=True)

        # ── 로밍 판단 ──
        if state == "conn":
            if rssi[cur] < -78.0:
                weak_ms += 1
            if t % 10 == 0 and t - last_roam_end >= COOLDOWN_MS:
                cand = 3 - cur
                reason = None
                if rssi[cur] < v.th and rssi[cand] > rssi[cur] + v.hyst:
                    reason = "rssi"
                elif miss_count >= v.miss_n:
                    reason = "beacon"
                if reason:
                    by_reason[reason] += 1
                    if v.prescan:
                        scan = 8.0 + rng.uniform(0, 3)
                    else:
                        # 후보 채널을 모르면 11개 채널 전수 스캔(채널당 35 ms) + probe 대기
                        scan = 385.0 + rng.uniform(0, 60)
                        if rssi[cur] < -78.0:
                            scan += 60.0  # 약전계에서는 probe 응답을 더 오래 기다린다
                    roam = {
                        "t_ms": t,
                        "dur_ms": 0.0,
                        "burst": 0,
                        "reason": reason,
                        "scan_ms": scan,
                        "target": cand,
                        "from": cur,
                        "rssi_from": rssi[cur],
                        "rssi_to": rssi[cand],
                    }
                    state = "scan"
                    state_end = t + scan

    if cur_miss_run:
        miss_runs.append(cur_miss_run)

    per_sec_pct = [100.0 * a / b if b else 100.0 for a, b in per_sec]
    return {
        "roams": switched,
        "roams_rssi": by_reason["rssi"],
        "roams_beacon": by_reason["beacon"],
        "spurious": spurious,
        "wasted_ms": wasted_ms,
        "blackout_ms": sum(r["dur_ms"] for r in roams),
        "roam_p50_ms": float(np.median([r["dur_ms"] for r in roams])) if roams else 0.0,
        "roam_p95_ms": float(np.percentile([r["dur_ms"] for r in roams], 95))
        if roams
        else 0.0,
        "roam_max_ms": max([r["dur_ms"] for r in roams], default=0.0),
        "burst_mean": float(np.mean(bursts)) if bursts else 0.0,
        "burst_max": max(bursts, default=0),
        "frames_total": frames_total,
        "frames_lost_weak": frames_lost_weak,
        "frames_lost_blackout": frames_lost_blackout,
        "delivery_pct": 100.0 * delivered / frames_total,
        "max_gap_ms": max_gap,
        "gaps_over_150": sum(1 for r in roams if r["dur_ms"] > 150.0),
        "beacon_expected": beacons_expected,
        "beacon_missed": beacons_missed,
        "beacon_loss_pct": 100.0 * beacons_missed / beacons_expected,
        "beacon_miss_max_run": max(miss_runs, default=0),
        "weak_dwell_s": weak_ms / 1000.0,
        "worst_1s_pct": min(per_sec_pct) if per_sec_pct else 100.0,
        "per_sec": [round(p, 1) for p in per_sec_pct],
        "timeline": timeline,
        "roam_detail": roams,
    }


KEYS = [
    "roams",
    "roams_rssi",
    "roams_beacon",
    "spurious",
    "wasted_ms",
    "blackout_ms",
    "roam_p50_ms",
    "roam_p95_ms",
    "roam_max_ms",
    "burst_mean",
    "burst_max",
    "frames_total",
    "frames_lost_weak",
    "frames_lost_blackout",
    "delivery_pct",
    "max_gap_ms",
    "gaps_over_150",
    "beacon_expected",
    "beacon_missed",
    "beacon_loss_pct",
    "beacon_miss_max_run",
    "weak_dwell_s",
    "worst_1s_pct",
]


def run_variant(v: Variant, seeds: list[int], timeline: bool = False) -> dict:
    runs = [simulate(v, s, keep_timeline=timeline) for s in seeds]
    agg = {
        "key": v.key,
        "label": v.label,
        "note": v.note,
        "params": {
            "th": v.th,
            "hyst": v.hyst,
            "miss_n": v.miss_n,
            "prescan": v.prescan,
            "ft": v.ft,
        },
        "metrics": {},
    }
    for k in KEYS:
        vals = np.array([r[k] for r in runs], dtype=float)
        agg["metrics"][k] = {
            "mean": float(vals.mean()),
            "min": float(vals.min()),
            "max": float(vals.max()),
        }
    agg["runs"] = [{k: r[k] for k in KEYS} for r in runs]
    agg["timeline"] = runs[0]["timeline"]
    agg["per_sec"] = runs[0]["per_sec"]
    agg["roam_detail"] = runs[0]["roam_detail"]
    return agg


def sweep_hyst(values: list[float]) -> list[dict]:
    rows = []
    for h in values:
        v = Variant("H", "H", "", -72.0, h, 6)
        runs = [simulate(v, s) for s in SEEDS[:3]]
        rows.append(
            {
                "hyst": h,
                "roams": float(np.mean([r["roams"] for r in runs])),
                "lost_frames": float(
                    np.mean(
                        [
                            r["frames_lost_weak"] + r["frames_lost_blackout"]
                            for r in runs
                        ]
                    )
                ),
                "blackout_ms": float(np.mean([r["blackout_ms"] for r in runs])),
                "weak_s": float(np.mean([r["weak_dwell_s"] for r in runs])),
                "max_gap": float(np.mean([r["max_gap_ms"] for r in runs])),
            }
        )
    return rows


def sweep_miss(values: list[int]) -> list[dict]:
    rows = []
    for n in values:
        v = Variant("N", "N", "", -74.0, 4.0, n)
        runs = [simulate(v, s) for s in SEEDS[:3]]
        rows.append(
            {
                "miss_n": n,
                "roams": float(np.mean([r["roams"] for r in runs])),
                "spurious": float(np.mean([r["spurious"] for r in runs])),
                "wasted_ms": float(np.mean([r["wasted_ms"] for r in runs])),
                "blackout_ms": float(np.mean([r["blackout_ms"] for r in runs])),
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    report = {
        "params": {
            "walk_s": WALK_S,
            "speed_mps": SPEED,
            "ap1_x": AP1_X,
            "ap2_x": AP2_X,
            "pause_s": [PAUSE_FROM_S, PAUSE_TO_S],
            "pause_x": PAUSE_X,
            "p0_dbm": P0_DBM,
            "path_n": PATH_N,
            "noise_sigma": NOISE_SIGMA,
            "shadow_sigma": SHADOW_SIGMA,
            "noise_tau_ms": NOISE_TAU_MS,
            "shadow_tau_ms": SHADOW_TAU_MS,
            "sens_dbm": SENS_DBM,
            "beacon_ms": BEACON_MS,
            "frame_ms": FRAME_MS,
            "cooldown_ms": COOLDOWN_MS,
            "min_gain_db": MIN_GAIN_DB,
            "queue_max": QUEUE_MAX,
            "interference": INTERFERENCE,
            "seeds": SEEDS,
        },
        "variants": [],
    }

    for v in VARIANTS:
        agg = run_variant(v, SEEDS, timeline=True)
        report["variants"].append(agg)
        m = agg["metrics"]
        print(f"[{v.key}] {v.label}  ({v.note})")
        print(
            f"    로밍 {m['roams']['mean']:.1f}회 (불필요 스캔 {m['spurious']['mean']:.1f}) | "
            f"미도착 {m['blackout_ms']['mean']:.0f} ms "
            f"(p95 {m['roam_p95_ms']['mean']:.0f} · 최대 {m['roam_max_ms']['mean']:.0f}) | "
            f"버스트 평균 {m['burst_mean']['mean']:.1f} 프레임"
        )
        print(
            f"    도달률 {m['delivery_pct']['mean']:.2f}% (최악 1초 {m['worst_1s_pct']['mean']:.1f}%) | "
            f"최장 공백 {m['max_gap_ms']['mean']:.0f} ms | Beacon 유실 "
            f"{m['beacon_loss_pct']['mean']:.1f}% ({m['beacon_missed']['mean']:.0f}/"
            f"{m['beacon_expected']['mean']:.0f}) | 약전계 {m['weak_dwell_s']['mean']:.1f} s"
        )

    report["sweep_hyst"] = sweep_hyst(
        [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0, 12.0]
    )
    report["sweep_miss"] = sweep_miss([1, 2, 3, 4, 6, 8, 10, 12])
    print(
        "    H 스윕:",
        ", ".join(
            f"{r['hyst']:.0f}dB→로밍 {r['roams']:.1f}·손실 {r['lost_frames']:.0f}"
            for r in report["sweep_hyst"]
        ),
    )
    print(
        "    미스 스윕:",
        ", ".join(
            f"{r['miss_n']}회→로밍 {r['roams']:.1f}·불필요 "
            f"{r['spurious']:.1f}·낭비 {r['wasted_ms']:.0f}ms"
            for r in report["sweep_miss"]
        ),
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
