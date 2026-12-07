"""실패 시드 리플레이 — 게이트가 남긴 숫자 한 줄을 시간축 위에 다시 펼친다.

게이트가 빨간불을 켰을 때 CI 로그에 남는 것은 숫자 한 줄이다:

    loss60_detected  trip_rate_pct >= 90  got 97.2  trips 35/36  CI95 85.8~99.5%

여기서 알 수 있는 건 "36번 중 1번이 안 걸렸다"뿐이다. 왜 안 걸렸는지는 모른다. 이 스크립트는
그 시드를 **같은 조건·같은 시드로 다시 돌려** 시간축 위에 펼친다.

  · cmd_vel 이 언제 나갔고(유실 포함) 언제 도착했는가
  · 브리지가 본 '마지막 명령 이후 경과 시간'(age)이 언제 얼마나 올라갔는가
  · Watchdog 임계값과의 여유가 몇 ms 였는가
  · 그 순간 로봇이 실제로 얼마나 더 갔는가

출력은 JSON(판정) · CSV(시계열 2종) · PNG(타임라인) 네 가지다.

    python3 experiments/replay.py --seed 2035
    python3 experiments/replay.py --seed 2035 --loss 60 --jitter 200 --watchdog 500
    python3 experiments/replay.py --seed 2035 --expect 700.0   # 게이트 기록과 비교

숫자가 게이트 기록(`--expect`)과 다르면 그 자체가 재현성 실패다 — 종료코드 1 로 알린다.
산출물은 `reports/replay/seed<번호>/`(gitignore 대상)에 남는다.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 저장소 루트
sys.path.insert(0, str(ROOT))

from fault_injector.proxy_node import (  # noqa: E402
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    LinkFault,
    _stop_reaction_s,
    build_demo_script,
)
from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig  # noqa: E402
from sim.ros2_bridge import BridgeConfig, InMemoryTransport, SimBridgeRunner, summarize  # noqa: E402

OUT = ROOT / "reports" / "replay"
BASE_LATENCY_MS = 50.0
DURATION = 8.0
CMD_PERIOD = 0.1
CONTROL_PERIOD = 0.02
LINEAR = 0.3


def run_seed_detail(
    *,
    seed: int,
    loss_pct: float,
    jitter_ms: float,
    scenario: str = "hold",
    watchdog_ms: float = 500.0,
    duration: float = DURATION,
    base_latency_ms: float = BASE_LATENCY_MS,
    beams: int = 181,
) -> dict:
    """시드 1개를 실제 MuJoCo 폐루프로 돌리고 틱 단위 궤적까지 남긴다.

    `experiments/gate.py` 의 `run_seed()` 와 같은 부품·같은 시간 규칙을 쓰되, 전송 시각과 도착
    시각을 따로 기록한다(패킷 단위 유실 여부까지 필요하므로 `injector.transmit` 을 감싼다).
    """
    fault = FaultConfig(
        seed=seed,
        cmd=LinkFault(
            latency_s=base_latency_ms / 1000.0,
            jitter_s=jitter_ms / 1000.0,
            drop_rate=loss_pct / 100.0,
        ),
    )
    sim = HeadlessDiffDriveSim(control_period=CONTROL_PERIOD, lidar=LidarConfig(beams=beams))
    injector = FaultInjector(fault)
    inner = InMemoryTransport()
    transport = FaultInjectingTransport(inner, injector, clock=lambda: sim.time)
    runner = SimBridgeRunner(sim, transport, BridgeConfig(watchdog_timeout_s=watchdog_ms / 1000.0))
    events = build_demo_script(scenario, duration=duration, linear=LINEAR, cmd_period=CMD_PERIOD)

    sends: list[tuple[float, bool]] = []
    transmit_orig = injector.transmit

    def transmit(channel: str, payload: object, now: float) -> bool:
        ok = transmit_orig(channel, payload, now)
        if channel == "cmd_vel":
            sends.append((round(now, 4), bool(ok)))
        return ok

    injector.transmit = transmit  # type: ignore[method-assign]
    results = runner.run(duration, events)
    summary = summarize(runner, results, "replay")

    st = injector.stats["cmd_vel"]
    arrivals = [round(a, 4) for a in st.arrivals]
    delivered_sends = [t for t, ok in sends if ok]

    # 도착 i번째 = 송신 성공 i번째 (지터로 순서가 바뀌는 경우는 reordered 로 따로 센다)
    packets = []
    for i, (arr, sent) in enumerate(zip(arrivals, delivered_sends)):
        prev = arrivals[i - 1] if i else None
        packets.append(
            {
                "i": i,
                "t_send": sent,
                "t_arrive": arr,
                "delay_ms": round((arr - sent) * 1000.0, 1),
                "gap_ms": None if prev is None else round((arr - prev) * 1000.0, 1),
            }
        )

    # 브리지가 본 age(마지막 명령 이후 경과) — 도착 시각만으로 계산된다
    ticks = []
    max_age = 0.0
    max_age_t = 0.0
    first_breach_t: float | None = None
    for r in results:
        t = round(r.t, 3)
        ages = [a for a in arrivals if a <= t + 1e-9]
        age_ms = round((t - ages[-1]) * 1000.0, 1) if ages else None
        if age_ms is not None and age_ms > max_age:
            max_age, max_age_t = age_ms, t
        if first_breach_t is None and age_ms is not None and age_ms >= watchdog_ms:
            first_breach_t = t
        ticks.append(
            {
                "t": t,
                "age_ms": age_ms,
                "state": r.state.value,
                "cmd_linear": round(r.command.linear_x, 4),
                "x": round(r.sample.x, 4),
            }
        )

    gaps = [p["gap_ms"] for p in packets if p["gap_ms"] is not None]
    max_gap = max(gaps) if gaps else 0.0
    t_cut = duration * 0.4 if scenario == "cut" else None
    return {
        "seed": seed,
        "stop_reaction_s": _stop_reaction_s(results, t_cut) if t_cut is not None else None,
        "condition": {
            "loss_pct": loss_pct,
            "jitter_ms": jitter_ms,
            "scenario": scenario,
            "base_latency_ms": base_latency_ms,
        },
        "watchdog_ms": watchdog_ms,
        "duration_s": duration,
        "trips": summary["stats"]["watchdog_trips"],
        "final_state": summary["final_state"],
        "distance_m": summary["distance_m"],
        "sent": len(sends),
        "dropped": sum(1 for _, ok in sends if not ok),
        "delivered": len(delivered_sends),
        "measured_loss_pct": round(100.0 * sum(1 for _, ok in sends if not ok) / max(1, len(sends)), 1),
        "gap_max_ms": round(max_gap, 1),
        "gap_p50_ms": round(statistics.median(gaps), 1) if gaps else None,
        "gap_p95_ms": round(sorted(gaps)[int(round(0.95 * (len(gaps) - 1)))], 1) if gaps else None,
        "age_max_ms": round(max_age, 1),
        "age_max_at_s": max_age_t,
        "first_breach_s": first_breach_t,
        "margin_ms": round(watchdog_ms - max_age, 1),
        "breached": max_age >= watchdog_ms,
        "packets": packets,
        "ticks": ticks,
        "sends": [{"t": t, "delivered": ok} for t, ok in sends],
    }


def verdict(detail: dict) -> dict:
    """이 시드가 '놓친 것'인지 '정상 통과'인지 판정한다(gap 이 아니라 age 기준)."""
    tripped = detail["trips"] > 0
    breached = detail["breached"]
    if breached and not tripped:
        kind, why = "MISSED_BREACH", "age crossed the watchdog threshold but no stop was logged"
    elif tripped and not breached:
        kind, why = "EARLY_TRIP", "stop fired while age stayed below the threshold (false positive)"
    elif tripped and breached:
        kind, why = "DETECTED", "the threshold crossing was caught exactly"
    else:
        kind, why = "NOT_EXERCISED", "the link never stayed silent long enough to be a stop candidate"
    return {
        "kind": kind,
        "reason": why,
        "tripped": tripped,
        "breached": breached,
        "age_max_ms": detail["age_max_ms"],
        "watchdog_ms": detail["watchdog_ms"],
        "margin_ms": detail["margin_ms"],
    }


def write_artifacts(detail: dict, outdir: Path, *, reason: str = "", repro: str = "") -> dict:
    """시드 1개의 아티팩트 묶음(JSON·CSV 2종·PNG)을 쓴다."""
    outdir.mkdir(parents=True, exist_ok=True)
    tag = f"seed{detail['seed']}"
    v = verdict(detail)

    summary = {k: val for k, val in detail.items() if k not in ("packets", "ticks", "sends")}
    summary["verdict"] = v
    summary["artifact_reason"] = reason
    summary["repro"] = repro or f"python3 experiments/replay.py --seed {detail['seed']}"
    summary["files"] = {
        "summary": f"{tag}.json",
        "ticks_csv": f"{tag}_ticks.csv",
        "packets_csv": f"{tag}_packets.csv",
        "timeline_png": f"{tag}_timeline.png",
    }
    (outdir / f"{tag}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    with (outdir / f"{tag}_ticks.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["t", "age_ms", "state", "cmd_linear", "x"])
        w.writeheader()
        w.writerows(detail["ticks"])

    with (outdir / f"{tag}_packets.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["i", "t_send", "t_arrive", "delay_ms", "gap_ms"])
        w.writeheader()
        w.writerows(detail["packets"])

    plot_timeline(detail, outdir / f"{tag}_timeline.png")
    return {
        "seed": detail["seed"],
        "dir": str(outdir),
        "verdict": v["kind"],
        "files": summary["files"],
        "reason": reason,
        "repro": summary["repro"],
        "gap_max_ms": detail["gap_max_ms"],
        "age_max_ms": detail["age_max_ms"],
        "margin_ms": detail["margin_ms"],
    }


def plot_timeline(detail: dict, path: Path) -> None:
    """타임라인 PNG — 위: age(Watchdog 이 보는 값), 아래: 실제 주행.

    축 레이블은 ASCII 로 둔다 — CJK 폰트가 없는 CI 컨테이너에서도 그림이 같게 나오도록.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, blue, red, green, grey = "#1f2430", "#2f6db5", "#c0392b", "#2e8b57", "#7f8794"
    ticks = detail["ticks"]
    ts = [r["t"] for r in ticks]
    ages = [r["age_ms"] if r["age_ms"] is not None else 0.0 for r in ticks]
    xs = [r["x"] for r in ticks]
    cmds = [r["cmd_linear"] for r in ticks]
    wd = detail["watchdog_ms"]

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.0, 5.4), dpi=170, sharex=True, gridspec_kw={"height_ratios": [1.35, 1]}
    )
    ax1.axhspan(wd, max(max(ages) * 1.15, wd + 80), color="#f7e6e4", zorder=0)
    ax1.axhline(wd, color=red, linestyle="--", linewidth=1.4)
    ax1.text(0.05, wd - 62, f"watchdog {wd:g} ms", color=red, fontsize=9.2)
    ax1.step(ts, ages, where="post", color=blue, linewidth=1.2, label="age since last command")
    for s in detail["sends"]:
        if not s["delivered"]:
            ax1.axvline(s["t"], color=red, alpha=0.16, linewidth=3.0, zorder=0)
    ax1.scatter([detail["age_max_at_s"]], [detail["age_max_ms"]], color=ink, s=30, zorder=4)
    ax1.annotate(
        f"max {detail['age_max_ms']:.0f} ms · margin {detail['margin_ms']:.0f} ms",
        xy=(detail["age_max_at_s"], detail["age_max_ms"]),
        xytext=(detail["age_max_at_s"] - 1.7, detail["age_max_ms"] + 130),
        fontsize=9.4,
        color=ink,
        arrowprops=dict(arrowstyle="->", color=ink, linewidth=1.0),
    )
    ax1.set_ylim(0, max(max(ages) * 1.15, wd + 200))
    ax1.set_ylabel("age (ms)", fontsize=9.5)
    cond = detail["condition"]
    ax1.set_title(
        f"seed {detail['seed']} · loss {cond['loss_pct']:g} % ±{cond['jitter_ms']:g} ms · "
        f"trips {detail['trips']} · verdict {verdict(detail)['kind']}",
        fontsize=11.2,
        color=ink,
        pad=10,
    )
    ax1.text(
        0.995,
        0.92,
        "faint verticals = dropped /cmd_vel",
        transform=ax1.transAxes,
        ha="right",
        fontsize=8.6,
        color=grey,
    )
    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)
    ax1.grid(axis="y", color="#eef1f6", linewidth=0.8)
    ax1.set_axisbelow(True)

    ax2.step(ts, cmds, where="post", color=green, linewidth=1.2)
    ax2.set_ylabel("applied command (m/s)", fontsize=9.5, color=green)
    ax2.set_ylim(-0.02, 0.42)
    ax2b = ax2.twinx()
    ax2b.plot(ts, xs, color=grey, linewidth=1.2, linestyle="-")
    ax2b.set_ylabel("position x (m)", fontsize=9.5, color=grey)
    ax2.set_xlabel("simulation time (s)", fontsize=9.5)
    for sp in ("top",):
        ax2.spines[sp].set_visible(False)
        ax2b.spines[sp].set_visible(False)
    ax2.grid(axis="y", color="#eef1f6", linewidth=0.8)
    ax2.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser(description="실패 시드 1개를 같은 조건으로 다시 돌려 아티팩트로 남긴다")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--loss", type=float, default=60.0, help="명령 유실률 [%%]")
    ap.add_argument("--jitter", type=float, default=200.0, help="지연 지터 [ms]")
    ap.add_argument("--scenario", choices=("hold", "cut"), default="hold")
    ap.add_argument("--watchdog", type=float, default=500.0, help="Watchdog 타임아웃 [ms]")
    ap.add_argument("--duration", type=float, default=DURATION)
    ap.add_argument("--base-latency", type=float, default=BASE_LATENCY_MS, help="기본 링크 지연 [ms]")
    ap.add_argument("--out", default=str(OUT), help="산출물 디렉터리(기본 reports/replay)")
    ap.add_argument("--expect", default="", help="게이트가 기록한 gap_max_ms (재현성 비교용)")
    args = ap.parse_args()

    detail = run_seed_detail(
        seed=args.seed,
        loss_pct=args.loss,
        jitter_ms=args.jitter,
        scenario=args.scenario,
        watchdog_ms=args.watchdog,
        duration=args.duration,
        base_latency_ms=args.base_latency,
    )
    v = verdict(detail)
    outdir = Path(args.out) / f"seed{args.seed}"
    info = write_artifacts(
        detail,
        outdir,
        reason="manual replay of a failed seed",
        repro=(
            f"python3 experiments/replay.py --seed {args.seed} --loss {args.loss:g} "
            f"--jitter {args.jitter:g} --watchdog {args.watchdog:g}"
        ),
    )

    print(
        f"[replay] seed {args.seed} · loss {args.loss:g}% ±{args.jitter:g} ms · watchdog {args.watchdog:g} ms"
    )
    print(
        f"  sent {detail['sent']} · dropped {detail['dropped']} ({detail['measured_loss_pct']:g} %) · "
        f"delivered {detail['delivered']}"
    )
    print(
        f"  gap  p50 {detail['gap_p50_ms']} ms · p95 {detail['gap_p95_ms']} ms · max {detail['gap_max_ms']} ms"
    )
    print(
        f"  age  max {detail['age_max_ms']} ms (t={detail['age_max_at_s']} s) · margin {detail['margin_ms']:g} ms"
    )
    print(
        f"  trips {detail['trips']} · final {detail['final_state']} · distance {detail['distance_m']} m"
    )
    print(f"  verdict {v['kind']} — {v['reason']}")
    code = 0
    if args.expect:
        same = abs(float(args.expect) - detail["gap_max_ms"]) < 1e-6
        print(
            f"  gate recorded {args.expect} ms vs replay {detail['gap_max_ms']} ms → "
            f"{'match' if same else 'MISMATCH'}"
        )
        code = 0 if same else 1
    print(f"  → {info['dir']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
