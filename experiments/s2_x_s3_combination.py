"""유실(S2) × 지터(S3) 조합을 '반복 실행'으로 재는 실험 스크립트.

한 번의 8초 실행은 프레임이 80개뿐이라 판정이 시드에 좌우된다. 그래서 같은 조건을
여러 시드로 반복해 **오탐 정지 확률**과 **도착 간격 분포**를 잰다. 단일 실행의 숫자가
우연인지 구조인지는 이렇게만 구분된다.

실행:
  python3 experiments/s2_x_s3_combination.py repeat   # 5조건 × 30시드
  python3 experiments/s2_x_s3_combination.py grid     # 유실 9 × 지터 4 × 10시드
  python3 experiments/s2_x_s3_combination.py cut      # 명령 차단 반응 4조건 × 10시드
  python3 experiments/s2_x_s3_combination.py key 200 25 40   # 핵심 상호작용 셀
  python3 experiments/s2_x_s3_combination.py one 10 200 7    # 한 시드(단일 판정이 속이는 예)

결과는 `reports/s2_x_s3/`(gitignore 대상)에 JSON 으로 남는다.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fault_injector.proxy_node import (  # noqa: E402
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    LinkFault,
    build_demo_script,
    _travel_after,
    _stop_reaction_s,
)
from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig  # noqa: E402
from sim.ros2_bridge import BridgeConfig, InMemoryTransport, SimBridgeRunner, summarize  # noqa: E402

REPO_ROOT = ROOT
OUT = REPO_ROOT / "reports" / "s2_x_s3"
OUT.mkdir(parents=True, exist_ok=True)

BASE_LATENCY_MS = 50.0
DURATION = 8.0
CMD_PERIOD = 0.1
WATCHDOG_S = 0.5
CONTROL_PERIOD = 0.02
LINEAR = 0.3


def run_one(label: str, loss_pct: float, jitter_ms: float, script: str = "hold", seed: int = 0) -> dict:
    """한 조건을 실제 MuJoCo 폐루프로 돌리고 지표 + 시계열을 돌려준다."""
    fault = FaultConfig(
        seed=seed,
        cmd=LinkFault(
            latency_s=BASE_LATENCY_MS / 1000.0,
            jitter_s=jitter_ms / 1000.0,
            drop_rate=loss_pct / 100.0,
        ),
    )
    sim = HeadlessDiffDriveSim(control_period=CONTROL_PERIOD, lidar=LidarConfig(beams=181))
    injector = FaultInjector(fault)
    inner = InMemoryTransport()
    transport = FaultInjectingTransport(inner, injector, clock=lambda: sim.time)
    runner = SimBridgeRunner(sim, transport, BridgeConfig(watchdog_timeout_s=WATCHDOG_S))
    events = build_demo_script(script, duration=DURATION, linear=LINEAR, cmd_period=CMD_PERIOD)
    results = runner.run(DURATION, events)
    summary = summarize(runner, results, label)

    st = injector.stats["cmd_vel"]
    gaps_ms = [g * 1000.0 for g in st.gaps()]
    delays_ms = [d * 1000.0 for d in st.delays]
    t_cut = DURATION * 0.4 if script == "cut" else None
    commands = [r.command.linear_x for r in results if not r.command.is_zero]
    safety = summary.get("safety") or {}
    stop_ticks = sum(1 for r in results if r.state.value != "NOMINAL")

    def pct(values: list[float], q: float) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
        return ordered[idx]

    metrics = {
        "sent": st.sent,
        "delivered": st.delivered,
        "dropped": st.dropped,
        "loss_pct_measured": round(100.0 * st.dropped / st.sent, 2) if st.sent else 0.0,
        "reordered": st.reordered,
        "reordered_per_100": round(100.0 * st.reordered / st.delivered, 1) if st.delivered else 0.0,
        "max_drop_streak": st.max_drop_streak,
        "max_batch": st.max_batch,
        "delay_mean_ms": round(statistics.fmean(delays_ms), 1) if delays_ms else None,
        "delay_p95_ms": round(pct(delays_ms, 0.95), 1) if delays_ms else None,
        "delay_max_ms": round(max(delays_ms), 1) if delays_ms else None,
        "gap_mean_ms": round(statistics.fmean(gaps_ms), 1) if gaps_ms else None,
        "gap_p95_ms": round(pct(gaps_ms, 0.95), 1) if gaps_ms else None,
        "gap_max_ms": round(max(gaps_ms), 1) if gaps_ms else None,
        "watchdog_trips": summary["stats"]["watchdog_trips"],
        "state_sequence": summary["state_sequence"],
        "stop_time_s": round(stop_ticks * CONTROL_PERIOD, 2),
        "distance_m": round(summary["distance_m"], 4),
        "final_x_m": round(results[-1].sample.x, 4),
        "applied_cmd_mean_mps": round(statistics.fmean(commands), 4) if commands else None,
        "odom_error_max_m": summary["odom_error_max_m"],
        "stop_distance_m": safety.get("stop_distance_m"),
        "full_stop_latency_s": safety.get("full_stop_latency_s"),
        "stop_reaction_s": _stop_reaction_s(results, t_cut) if t_cut is not None else None,
        "cut_travel_m": _travel_after(results, t_cut) if t_cut is not None else None,
    }

    timeline = [
        {"t": round(t, 3), "gap_ms": round(g, 1)}
        for t, g in zip(st.arrivals[1:], gaps_ms)
    ]
    trajectory = [
        {
            "t": round(r.t, 3),
            "truth_x": round(r.sample.x, 4),
            "truth_y": round(r.sample.y, 4),
            "odom_x": round(r.odom.x, 4) if r.odom else None,
            "odom_y": round(r.odom.y, 4) if r.odom else None,
            "cmd": round(r.command.linear_x, 4),
            "state": r.state.value,
        }
        for r in results[::2]
    ]
    return {
        "label": label,
        "loss_pct": loss_pct,
        "jitter_ms": jitter_ms,
        "base_latency_ms": BASE_LATENCY_MS,
        "seed": seed,
        "script": script,
        "duration_s": DURATION,
        "cmd_period_s": CMD_PERIOD,
        "watchdog_ms": WATCHDOG_S * 1000,
        "metrics": metrics,
        "timeline": timeline,
        "trajectory": trajectory,
    }


CONDITIONS = [
    ("A_baseline", 0.0, 0.0),
    ("B_loss_10", 10.0, 0.0),
    ("C_jitter_200", 0.0, 200.0),
    ("D_loss10_x_jitter200", 10.0, 200.0),
    ("E_loss20_x_jitter200", 20.0, 200.0),
]


def aggregate(cases: list[dict]) -> dict:
    ms = [c["metrics"] for c in cases]
    gaps = [m["gap_max_ms"] for m in ms]
    trips = [m["watchdog_trips"] for m in ms]
    dist = [m["distance_m"] for m in ms]
    return {
        "label": cases[0]["label"],
        "loss_pct": cases[0]["loss_pct"],
        "jitter_ms": cases[0]["jitter_ms"],
        "runs": len(cases),
        "trip_runs": sum(1 for t in trips if t > 0),
        "trip_rate_pct": round(100.0 * sum(1 for t in trips if t > 0) / len(cases), 1),
        "trip_total": sum(trips),
        "gap_max_mean_ms": round(statistics.fmean(gaps), 1),
        "gap_max_p95_ms": round(sorted(gaps)[int(round(0.95 * (len(gaps) - 1)))], 1),
        "gap_max_min_ms": round(min(gaps), 1),
        "gap_max_max_ms": round(max(gaps), 1),
        "gap_over_400_runs": sum(1 for g in gaps if g > 400),
        "gap_over_500_runs": sum(1 for g in gaps if g > 500),
        "gap_pooled_p99_ms": round(
            sorted(g for c in cases for g in [pt["gap_ms"] for pt in c["timeline"]] if g is not None)[
                int(round(0.99 * (sum(len(c["timeline"]) for c in cases) - 1)))
            ],
            1,
        ),
        "delay_p95_mean_ms": round(statistics.fmean([m["delay_p95_ms"] for m in ms]), 1),
        "reorder_per_100_mean": round(statistics.fmean([m["reordered_per_100"] for m in ms]), 1),
        "loss_pct_mean": round(statistics.fmean([m["loss_pct_measured"] for m in ms]), 2),
        "distance_mean_m": round(statistics.fmean(dist), 4),
        "distance_std_m": round(statistics.pstdev(dist), 4),
        "stop_time_mean_s": round(statistics.fmean([m["stop_time_s"] for m in ms]), 2),
        "stop_time_max_s": max(m["stop_time_s"] for m in ms),
    }


def cmd_repeat() -> None:
    out = []
    t0 = time.time()
    for label, loss, jitter in CONDITIONS:
        cases = []
        for seed in range(30):
            cases.append(run_one(label, loss, jitter, seed=seed))
        agg = aggregate(cases)
        out.append({"aggregate": agg, "cases": cases})
        print(
            f"{label:<22} trips {agg['trip_runs']}/30 ({agg['trip_rate_pct']:>5.1f}%)  "
            f"gap_max mean {agg['gap_max_mean_ms']:>6.1f} p95 {agg['gap_max_p95_ms']:>6.1f} "
            f"[{agg['gap_max_min_ms']:.0f}~{agg['gap_max_max_ms']:.0f}]  "
            f"delay p95 {agg['delay_p95_mean_ms']:>6.1f}  reord {agg['reorder_per_100_mean']:>4.1f}/100  "
            f"dist {agg['distance_mean_m']:.3f}±{agg['distance_std_m']:.3f}  "
            f"stop {agg['stop_time_mean_s']:.2f}s"
        )
    (OUT / "repeat.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"wrote repeat.json in {time.time() - t0:.0f}s")


def cmd_grid() -> None:
    cells = []
    t0 = time.time()
    for jitter in (0.0, 100.0, 200.0, 300.0):
        for loss in (0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0):
            cases = [run_one(f"L{loss:g}_J{jitter:g}", loss, jitter, seed=100 + i) for i in range(10)]
            agg = aggregate(cases)
            cells.append(agg)
            print(
                f"J{jitter:>5g} L{loss:>4g}  trip {agg['trip_runs']:>2}/10  "
                f"gap_max mean {agg['gap_max_mean_ms']:>6.1f} p95 {agg['gap_max_p95_ms']:>6.1f}"
            )
    (OUT / "grid.json").write_text(json.dumps(cells, ensure_ascii=False), encoding="utf-8")
    print(f"wrote grid.json in {time.time() - t0:.0f}s")


def cmd_cut() -> None:
    out = []
    for label, loss, jitter in CONDITIONS[:4]:
        cases = [run_one(label + "_cut", loss, jitter, script="cut", seed=200 + i) for i in range(10)]
        reacts = [c["metrics"]["stop_reaction_s"] for c in cases if c["metrics"]["stop_reaction_s"] is not None]
        travel = [c["metrics"]["cut_travel_m"] for c in cases if c["metrics"]["cut_travel_m"] is not None]
        row = {
            "label": label,
            "loss_pct": loss,
            "jitter_ms": jitter,
            "runs": len(cases),
            "react_mean_s": round(statistics.fmean(reacts), 3),
            "react_min_s": round(min(reacts), 3),
            "react_max_s": round(max(reacts), 3),
            "cut_travel_mean_m": round(statistics.fmean(travel), 4),
            "cut_travel_max_m": round(max(travel), 4),
            "trips": sum(c["metrics"]["watchdog_trips"] for c in cases),
        }
        out.append(row)
        print(row)
    (OUT / "cut.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_key() -> None:
    """핵심 상호작용 셀 — 같은 지터에서 유실만/지터만/겹친 것 3조건을 40시드로."""
    jitter = float(sys.argv[2])
    loss = float(sys.argv[3])
    seeds = int(sys.argv[4]) if len(sys.argv) > 4 else 40
    specs = [
        (f"L{loss:g}_J0", loss, 0.0),
        (f"L0_J{jitter:g}", 0.0, jitter),
        (f"L{loss:g}_J{jitter:g}", loss, jitter),
    ]
    print(
        f"[S2 x S3] base latency {BASE_LATENCY_MS:.0f} ms · heartbeat {CMD_PERIOD * 1000:.0f} ms · "
        f"watchdog {WATCHDOG_S * 1000:.0f} ms · {DURATION:.0f} s x {seeds} seeds"
    )
    print("  condition        trips   gap>400ms   gap_max mean/p95   delay p95   reordered/100  distance")
    out = []
    for label, lo, ji in specs:
        cases = [run_one(label, lo, ji, seed=300 + i) for i in range(seeds)]
        agg = aggregate(cases)
        out.append({"aggregate": agg, "cases": cases})
        print(
            f"  {label:<14} {agg['trip_runs']:>2}/{seeds:<3}  {agg['gap_over_400_runs']:>2}/{seeds:<3}     "
            f"{agg['gap_max_mean_ms']:>6.1f}/{agg['gap_max_p95_ms']:<6.1f}  "
            f"{agg['delay_p95_mean_ms']:>7.1f} ms  {agg['reorder_per_100_mean']:>6.1f}        "
            f"{agg['distance_mean_m']:.4f} m"
        )
    path = OUT / f"key_{sys.argv[2]}_{sys.argv[3]}.json"
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {path}")


def cmd_one() -> None:
    """한 조건 한 시드 — 단일 실행 판정이 어떻게 속이는지 보여주는 용도."""
    loss = float(sys.argv[2])
    jitter = float(sys.argv[3])
    seed = int(sys.argv[4])
    case = run_one(f"L{loss:g}_J{jitter:g}", loss, jitter, seed=seed)
    m = case["metrics"]
    print(
        f"[one] seed={seed} · loss {loss:g}% · jitter ±{jitter:g} ms · {DURATION:.0f} s\n"
        f"  cmd_vel  sent={m['sent']} delivered={m['delivered']} dropped={m['dropped']} "
        f"({m['loss_pct_measured']:.1f}%)  reordered={m['reordered']}\n"
        f"  delay    mean={m['delay_mean_ms']:.1f} ms  p95={m['delay_p95_ms']:.1f} ms  max={m['delay_max_ms']:.1f} ms\n"
        f"  gap      mean={m['gap_mean_ms']:.1f} ms  max={m['gap_max_ms']:.1f} ms  "
        f"(watchdog {WATCHDOG_S * 1000:.0f} ms)\n"
        f"  verdict  watchdog_trips={m['watchdog_trips']}  states={' → '.join(m['state_sequence'])}\n"
        f"  motion   distance={m['distance_m']:.3f} m  stop_time={m['stop_time_s']:.2f} s"
    )


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "repeat"
    {
        "repeat": cmd_repeat,
        "grid": cmd_grid,
        "cut": cmd_cut,
        "key": cmd_key,
        "one": cmd_one,
    }[mode]()
