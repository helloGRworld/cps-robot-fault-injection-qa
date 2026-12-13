"""실시간 스케줄링 흔들림 측정 — 야간 E2E 게이트의 시간 문턱을 이 호스트 값으로 정한다.

컨테이너 E2E는 ms 단위 등식을 쓰지 않는다(13편). 그런데 야간 회귀 게이트로 승격하면
"얼마나 늦으면 실패인가"를 숫자로 정해야 하고, 그 숫자를 다른 데서 빌려 오면 안 된다.
호스트가 다르면 흔들림도 다르고, 같은 호스트라도 CPU를 얼마나 쓰느냐에 따라 달라진다.

여기서 재는 것
    · 주기 T 로 깨어나야 하는 스레드가 **실제로 몇 ms 늦게 깨어나는가**(lateness)
    · 부하(바쁜 프로세스 수)를 0 · 절반 · 전부 · 전부+2 로 올리면 그 분포가 어떻게 움직이는가
    · 100 Hz(10 ms · 제어·하트비트)와 10 Hz(100 ms · /cmd_vel_in) 두 주기에서 각각

이 값이 게이트의 문턱 재료가 된다. 예를 들어 정지 반응 예산이 50 ms 라면, 부하가 걸린
호스트의 p99 흔들림을 더하지 않은 50 ms 는 정상 실행에서도 가끔 넘는다.

    python3 experiments/jitter_probe.py                      # 전체 격자(약 1분)
    python3 experiments/jitter_probe.py --duration 4 --json-out reports/jitter/jitter.json
    python3 experiments/jitter_probe.py --rates 100 --loads 0 4

산출물은 `reports/jitter/jitter.json`(gitignore 대상). 측정은 전부 이 프로세스의 실제
`time.perf_counter()` 값이고, 부하는 별도 프로세스다(스레드로 돌리면 GIL 때문에 흔들림이
과장된다 — 컨테이너 안에서 rclpy 실행기와 물리 루프가 경합하는 상황과 다르다).
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import platform
import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "jitter"


# ────────────────────────────── 부하 프로세스 ──────────────────────────────
def _spin(stop: "mp.synchronize.Event", seed: int, cpus: tuple[int, ...] | None = None) -> None:  # type: ignore[name-defined]
    """stop 이 설 때까지 CPU 를 실제로 태운다 — 잠들지 않으므로 선점만 일으킨다."""
    if cpus:
        try:
            os.sched_setaffinity(0, set(cpus))
        except OSError:  # pragma: no cover - 플랫폼 의존
            pass
    x = 1.000001 + seed * 1e-9
    acc = 0.0
    while not stop.is_set():
        for _ in range(50_000):
            x = x * 1.0000001 + 1e-12
            acc += x
        if acc > 1e15:  # 오버플로 방지(값 자체는 의미 없다)
            acc = 0.0


def _start_load(count: int, cpus: tuple[int, ...] | None = None) -> tuple[list, "mp.synchronize.Event"]:  # type: ignore[name-defined]
    stop = mp.Event()
    procs = []
    for i in range(count):
        p = mp.Process(target=_spin, args=(stop, i, cpus), daemon=True)
        p.start()
        procs.append(p)
    return procs, stop


def _stop_load(procs: Sequence, stop) -> None:
    stop.set()
    for p in procs:
        p.join(timeout=2.0)
        if p.is_alive():  # pragma: no cover - 정상 경로에서는 닿지 않는다
            p.terminate()


# ────────────────────────────── 측정 ──────────────────────────────
def percentile(values: Sequence[float], q: float) -> float:
    """선형 보간 백분위수 — 표본이 적어도 p99 를 0 으로 붕괴시키지 않는다."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(ordered[int(pos)])
    return float(ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo))


def measure_periodic(period_s: float, duration_s: float, warmup_s: float = 0.3) -> dict:
    """주기 격자에 맞춰 깨어나며 lateness(ms)를 모은다.

    격자는 `t0 + k·period` 로 고정한다. 한 틱이 크게 늦으면 다음 틱이 그만큼 당겨져
    음수 lateness 가 생기는데, 그건 흔들림이 아니라 밀린 빚을 갚는 것이다. 그래서 격자를
    앞으로 당기지 않고, 빚을 갚을 수 없을 만큼 밀린 주기는 `missed` 로 따로 센다.
    """
    samples: list[float] = []
    missed = 0
    t0 = time.perf_counter()
    warmup_end = t0 + warmup_s
    end = t0 + duration_s
    k = 0
    while True:
        k += 1
        deadline = t0 + k * period_s
        if deadline >= end:
            break
        now = time.perf_counter()
        if now < deadline:
            time.sleep(deadline - now)
        now = time.perf_counter()
        late_ms = (now - deadline) * 1000.0
        if now >= warmup_end:
            samples.append(late_ms)
        if late_ms > period_s * 1000.0:
            missed += int(late_ms // (period_s * 1000.0))
    return {
        "period_ms": round(period_s * 1000.0, 3),
        "samples": len(samples),
        "missed": missed,
        "p50": round(percentile(samples, 0.50), 3),
        "p95": round(percentile(samples, 0.95), 3),
        "p99": round(percentile(samples, 0.99), 3),
        "max": round(max(samples), 3) if samples else None,
        "mean": round(statistics.fmean(samples), 3) if samples else None,
        "over_period_pct": round(100.0 * sum(1 for s in samples if s > period_s * 1000.0) / len(samples), 2)
        if samples
        else None,
    }


def _cgroup_cpu_quota() -> str:
    """컨테이너라면 실제로 쓸 수 있는 CPU 양 — 호스트 nproc 만 적으면 오해를 만든다."""
    for path in ("/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/cpu/cpu.cfs_quota_us"):
        try:
            text = Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if path.endswith("cpu.max"):
            quota, _, period = text.partition(" ")
            if quota != "max":
                try:
                    return f"{int(quota) / int(period):.2f} cpu (cpu.max)"
                except (ValueError, ZeroDivisionError):
                    return text
            return "unlimited (cpu.max)"
        return f"{text} us/100ms ({Path(path).name})"
    return "unknown"


def environment() -> dict:
    return {
        "platform": platform.platform(terse=True),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "cpu_count_affinity": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "cpu_quota": _cgroup_cpu_quota(),
        "loadavg_before": [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None,
    }


def run_grid(
    rates: Iterable[float], loads: Iterable[int], duration_s: float, pin: tuple[int, ...] | None = None
) -> list[dict]:
    results = []
    original_affinity = os.sched_getaffinity(0) if hasattr(os, "sched_getaffinity") else None
    for load in loads:
        procs, stop = _start_load(load, pin)
        if pin and original_affinity is not None:
            os.sched_setaffinity(0, set(pin))  # 측정 스레드도 같은 CPU 로 묶는다(1 vCPU 컨테이너 흉내)
        time.sleep(0.3)  # 부하가 실제로 CPU 를 잡을 때까지
        try:
            for rate in rates:
                m = measure_periodic(1.0 / rate, duration_s)
                m["load_procs"] = load
                m["rate_hz"] = rate
                m["load_per_cpu"] = round(load / max(1, len(pin) if pin else (os.cpu_count() or 1)), 2)
                m["pinned_cpus"] = list(pin) if pin else None
                results.append(m)
                print(
                    f"  rate {rate:>5.0f} Hz · load {load:>2} "
                    f"p50 {m['p50']:>7.3f} p95 {m['p95']:>8.3f} p99 {m['p99']:>8.3f} "
                    f"max {m['max'] if m['max'] is not None else float('nan'):>8.3f} ms · missed {m['missed']}"
                )
        finally:
            _stop_load(procs, stop)
            if pin and original_affinity is not None:
                os.sched_setaffinity(0, original_affinity)
        time.sleep(0.2)
    return results


def default_loads() -> list[int]:
    cpus = os.cpu_count() or 1
    return sorted({0, max(1, cpus // 2), cpus, cpus + 2})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="실시간 스케줄링 흔들림 측정(jitter)")
    ap.add_argument("--rates", type=float, nargs="+", default=[100.0, 10.0], help="깨어날 주기 [Hz]")
    ap.add_argument("--loads", type=int, nargs="+", default=None, help="바쁜 프로세스 수(기본: 0·절반·전부·전부+2)")
    ap.add_argument("--duration", type=float, default=6.0, help="조건당 측정 시간 [s]")
    ap.add_argument("--pin", type=int, default=None, help="측정·부하를 N 개 CPU 에 묶는다(1 vCPU 컨테이너 흉내)")
    ap.add_argument("--json-out", default=str(OUT / "jitter.json"))
    args = ap.parse_args(argv)

    pin = tuple(range(args.pin)) if args.pin else None
    loads = args.loads if args.loads is not None else ([0, 1, 2] if pin else default_loads())
    env = environment()
    print(
        f"[jitter] {env['platform']} · python {env['python']} · cpu {env['cpu_count']} "
        f"(affinity {env['cpu_count_affinity']}, quota {env['cpu_quota']}) · "
        f"rates {args.rates} Hz · loads {loads}" + (f" · pinned to {list(pin)} CPU" if pin else "")
    )
    started = time.time()
    grid = run_grid(args.rates, loads, args.duration, pin)
    payload = {
        "meta": {
            **env,
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "duration_s": args.duration,
            "pinned_cpus": list(pin) if pin else None,
            "wall_s": round(time.time() - started, 2),
            "note": "lateness = 실제 기상 시각 - 주기 격자. 부하는 별도 프로세스(스레드 아님).",
        },
        "grid": grid,
    }
    # 게이트가 바로 쓸 수 있는 요약: 가장 무거운 부하에서의 p99 를 조건별로
    worst: dict[str, float] = {}
    for rate in {g["rate_hz"] for g in grid}:
        cells = [g for g in grid if g["rate_hz"] == rate]
        heavy = max(cells, key=lambda c: c["load_procs"])
        worst[f"{rate:g}hz"] = heavy["p99"]
    payload["worst_p99_ms_by_rate"] = worst

    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  → {out} · 최악 p99 " + ", ".join(f"{k} {v:g} ms" for k, v in worst.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
