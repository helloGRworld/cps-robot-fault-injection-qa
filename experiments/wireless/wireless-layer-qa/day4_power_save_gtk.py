"""저전력(TWT/Power Save) 복귀 후 GTK 동기화 누락 — '연결만 살아있는 좀비' 재현 시뮬레이터.

무선 FW QA #4.

모델
  - 세션 1시간
  - 단말은 TWT/PSM 주기 S(기본 512 ms)마다 W(기본 8 ms) 창에서만 깬다.
  - AP 는 60초마다 GTK 를 갱신하고, 갱신 직후 group key handshake msg1 을
    3회(+40 ms, +80 ms) 재전송한다. 그 시각이 단말의 기상 창과 겹치지 않으면
    단말은 새 GTK 를 못 받는다.
  - 그룹 트래픽(ARP 요청·브로드캐스트)은 초당 1개, 유니캐스트 ping 도 초당 1개.
  - 구 GTK 로 그룹 프레임을 복호화하면 MIC 실패 → 프레임은 조용히 버려진다.
    유니캐스트는 PTK 라 정상.

변형
  A_zombie      MIC 실패를 세기만 하고 아무것도 안 함 → 복구 없음
  B_arp_timeout 앱 ARP 타임아웃(1.2 s)으로 재연결
  C_fixed       MIC 실패 즉시 GTK 재요청(40 ms)
  D_awake       저전력 없음(참조)

실행:
    python3 experiments/wireless/wireless-layer-qa/day4_power_save_gtk.py
    python3 experiments/wireless/wireless-layer-qa/day4_power_save_gtk.py --json reports/wireless-layer-qa/day4.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "wireless-layer-qa"

SESSION_S = 3600.0
GTK_PERIOD_S = 60.0
SP_PERIOD_MS = 512.0  # TWT/PSM 기상 주기
SP_WINDOW_MS = 8.0  # 한 번 깨어 있을 때 창
RETRY_MS = [0.0, 40.0, 80.0]
JITTER_MS = 6.0  # 타이머·클록 오차
GROUP_FPS = 1.0  # ARP·브로드캐스트
UNICAST_FPS = 1.0
SEEDS = [401, 402, 403, 404, 405]
GTK_MISS_ASSUMED = None


@dataclass
class Variant:
    key: str
    label: str
    note: str
    detect: str  # "none" | "arp" | "mic" | "awake"
    recover_s: float  # 탐지 후 복구까지


VARIANTS = [
    Variant(
        "A",
        "A. 좀비 (탐지 없음)",
        "MIC 실패 카운터만 올리고 아무 조치 없음",
        "none",
        0.0,
    ),
    Variant(
        "B",
        "B. ARP 타임아웃으로 재연결",
        "앱이 ARP 실패 1.2초 뒤 스스로 재연결",
        "arp",
        1.2,
    ),
    Variant(
        "C", "C. MIC 실패 즉시 GTK 재요청", "첫 복호화 실패에서 GTK 재요청", "mic", 0.04
    ),
    Variant("D", "D. 항상 깨어 있음 (참조)", "저전력 없음 — 기준선", "awake", 0.0),
]


def in_window(t_ms: float, period: float, window: float) -> bool:
    return (t_ms % period) < window


def gtk_events(rng: np.random.Generator, period: float, window: float) -> list[dict]:
    """60초마다 GTK 갱신 + msg1 3회. 각 갱신이 단말 창에 걸렸는지 기록."""
    out = []
    t = GTK_PERIOD_S
    while t < SESSION_S:
        attempts = []
        hit = False
        for r in RETRY_MS:
            jitter = rng.normal(0, JITTER_MS)
            at_ms = r + max(0.0, jitter)
            attempts.append(at_ms)
            if in_window((t * 1000.0 + at_ms), period, window):
                hit = True
        out.append({"t_s": t, "hit": hit, "attempts_ms": attempts})
        t += GTK_PERIOD_S
    return out


def simulate(
    v: Variant, seed: int, period: float = SP_PERIOD_MS, window: float = SP_WINDOW_MS
) -> dict:
    rng = np.random.default_rng(seed)
    events = gtk_events(rng, period, window)
    awake_misses = sum(1 for e in events if not e["hit"])

    misses = 0 if v.detect == "awake" else awake_misses
    zombie_s = 0.0
    zombie_runs = []
    recovery = []
    group_fail = 0
    group_total = 0
    arp_ok = 0
    arp_total = 0
    unicast_ok = 0
    unicast_total = 0

    miss_times = [e["t_s"] for e in events if (not e["hit"] and v.detect != "awake")]
    # 각 미스마다 좀비 구간을 정한다
    fixed_end = None
    for i, t0 in enumerate(miss_times):
        if v.detect == "none":
            end = SESSION_S
        elif v.detect == "arp":
            end = min(SESSION_S, t0 + v.recover_s)
        else:
            end = min(SESSION_S, t0 + v.recover_s)
        if fixed_end is not None and t0 < fixed_end:
            continue  # 이미 좀비 상태면 새 미스는 이어진 것으로 본다
        fixed_end = end
        dur = end - t0
        zombie_s += dur
        zombie_runs.append(dur)
        recovery.append(v.recover_s * 1000.0 if v.detect != "none" else float("inf"))

    # 1초 단위 그룹/유니캐스트 프레임 판정
    t = 0.0
    zi = 0
    runs_sorted = []
    cursor = 0.0
    for t0 in miss_times:
        if v.detect == "none":
            end = SESSION_S
        else:
            end = min(SESSION_S, t0 + v.recover_s)
        if runs_sorted and t0 < runs_sorted[-1][1]:
            runs_sorted[-1] = (runs_sorted[-1][0], max(runs_sorted[-1][1], end))
        else:
            runs_sorted.append((t0, end))

    while t < SESSION_S:
        in_zombie = any(a <= t < b for a, b in runs_sorted)
        group_total += 1
        arp_total += 1
        unicast_total += 1
        if in_zombie:
            group_fail += 1
        else:
            arp_ok += 1
        unicast_ok += 1
        t += 1.0

    return {
        "rotations": len(events),
        "awake_misses": awake_misses,
        "misses": misses,
        "miss_pct": 100.0 * misses / len(events) if events else 0.0,
        "zombie_s": zombie_s,
        "zombie_pct": 100.0 * zombie_s / SESSION_S,
        "zombie_count": len(runs_sorted),
        "zombie_max_s": max([b - a for a, b in runs_sorted], default=0.0),
        "group_fail": group_fail,
        "group_total": group_total,
        "arp_success_pct": 100.0 * arp_ok / arp_total,
        "ping_success_pct": 100.0 * unicast_ok / unicast_total,
        "recovery_ms_p50": (
            float(np.median(recovery))
            if recovery and np.isfinite(np.median(recovery))
            else float("inf")
        ),
    }


KEYS = [
    "rotations",
    "awake_misses",
    "misses",
    "miss_pct",
    "zombie_s",
    "zombie_pct",
    "zombie_count",
    "zombie_max_s",
    "group_fail",
    "arp_success_pct",
    "ping_success_pct",
    "recovery_ms_p50",
]


def minute_series(v: Variant, seed: int = 401) -> dict:
    """분 단위 ARP/유니캐스트 성공률 (그래프용)."""
    rng = np.random.default_rng(seed)
    events = gtk_events(rng, SP_PERIOD_MS, SP_WINDOW_MS)
    miss_times = [e["t_s"] for e in events if not e["hit"] and v.detect != "awake"]
    runs = []
    for t0 in miss_times:
        end = SESSION_S if v.detect == "none" else min(SESSION_S, t0 + v.recover_s)
        if runs and t0 < runs[-1][1]:
            runs[-1] = (runs[-1][0], max(runs[-1][1], end))
        else:
            runs.append((t0, end))
    arp, ping = [], []
    for m in range(int(SESSION_S // 60)):
        a = b = 0
        for sec in range(m * 60, (m + 1) * 60):
            in_z = any(x <= sec < y for x, y in runs)
            a += 0 if in_z else 1
            b += 1
        arp.append(100.0 * a / b)
        ping.append(100.0)
    return {
        "arp": arp,
        "ping": ping,
        "runs": [[round(x, 1), round(y, 1)] for x, y in runs],
    }


def sweep(periods: list[float]) -> list[dict]:
    rows = []
    for p in periods:
        runs = [simulate(VARIANTS[0], s, period=p) for s in SEEDS[:2]]
        rows.append(
            {
                "period_ms": p,
                "awake_pct": 100.0 * SP_WINDOW_MS / p,
                "miss_pct": float(np.mean([r["miss_pct"] for r in runs])),
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    report = {
        "params": {
            "session_s": SESSION_S,
            "gtk_period_s": GTK_PERIOD_S,
            "sp_period_ms": SP_PERIOD_MS,
            "sp_window_ms": SP_WINDOW_MS,
            "retry_ms": RETRY_MS,
            "jitter_ms": JITTER_MS,
            "group_fps": GROUP_FPS,
            "unicast_fps": UNICAST_FPS,
            "seeds": SEEDS,
        },
        "variants": [],
    }

    for v in VARIANTS:
        runs = [simulate(v, s) for s in SEEDS]
        agg = {"key": v.key, "label": v.label, "note": v.note, "metrics": {}}
        for k in KEYS:
            vals = np.array([r[k] for r in runs], dtype=float)
            finite = vals[np.isfinite(vals)]
            agg["metrics"][k] = {
                "mean": float(finite.mean()) if finite.size else float("inf"),
                "min": float(finite.min()) if finite.size else float("inf"),
                "max": float(finite.max()) if finite.size else float("inf"),
            }
        agg["runs"] = runs
        report["variants"].append(agg)
        m = agg["metrics"]
        print(f"[{v.key}] {v.label}")
        print(
            f"    GTK 갱신 {m['rotations']['mean']:.0f}회 | 미스 {m['misses']['mean']:.0f}회 "
            f"({m['miss_pct']['mean']:.1f}%) | 좀비 {m['zombie_s']['mean']:.0f}s "
            f"({m['zombie_pct']['mean']:.1f}%) / 최장 {m['zombie_max_s']['mean']:.0f}s | "
            f"ARP 성공 {m['arp_success_pct']['mean']:.1f}% | ping {m['ping_success_pct']['mean']:.1f}%"
        )

    report["minute"] = {v.key: minute_series(v) for v in VARIANTS}
    report["sweep"] = sweep([128.0, 256.0, 512.0, 1024.0, 2048.0, 4096.0])
    for r in report["sweep"]:
        print(
            f"    SP {r['period_ms']:6.0f} ms (기상 {r['awake_pct']:5.2f}%) → 미스 {r['miss_pct']:5.1f}%"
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
