"""안전 기본값 계약 검사 — 14편에서 살아남은 `watchdog-default-750` 뮤턴트를 잡는 두 번째 그물.

14편의 야간 게이트는 **행동**을 봤다. 토픽 이름·QoS·프레임 id 처럼 바뀌면 곧바로 깨지는 것은
잡았지만, `BridgeConfig()` 의 기본 정지 시간이 0.5 s 에서 0.75 s 로 바뀐 것은 아무도 보지
않았다 — 24개 계약 검사 중 기본값을 인자 없이 쓰는 곳이 없었기 때문이다.

기본값은 "아무도 안 건드리는 상수"가 아니라 **여러 팀이 함께 쓰는 계약**이다. 상위 제어기는
`/cmd_vel` 을 10 Hz 로 보내고, 안전 문서는 "명령이 끊기면 0.75 s 안에 정지"를 약속하고,
모니터는 하트비트를 3번 놓치면 링크 끊김으로 본다. 기본값이 이 약속들 밖으로 나가면 코드는
한 줄도 안 바뀌었는데 로봇의 정지 시간은 바뀐다.

여기서 만드는 두 겹

  ① 계약 검사(`run_checks`)   기본값으로 **실제 상태기계를 돌려** 스펙 안에 있는지 잰다.
     정지 지연은 계산이 아니라 `ROS2BridgeCore` 를 틱 단위로 돌려 나온 값이다.
  ② 스냅샷(`snapshot_diff`)    안전 관련 기본값 전부를 `contracts/safety_defaults.json` 과
     대조한다. ①이 못 잡는 "값은 안전 범위 안이지만 합의된 값은 아닌" 변경을 잡는다.
     ①은 버그를 잡고, ②는 변경을 사람 앞으로 끌고 온다 — 둘은 목적이 다르다.

실행

    python3 experiments/default_contract.py --check
    python3 experiments/default_contract.py --mutants              # 스위트별 뮤턴트 검출력
    python3 experiments/default_contract.py --mutants --json-out reports/contract/matrix.json
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import statistics
import subprocess
import sys
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.ros2_bridge import BridgeConfig, ROS2BridgeCore, SafetyState, Twist

ROOT = Path(__file__).resolve().parents[1]

CONTRACT_PATH = ROOT / "contracts" / "safety_defaults.json"
OUT = ROOT / "reports" / "contract"


# ────────────────────────────── 계약 파일 ──────────────────────────────
@dataclass(frozen=True)
class Contract:
    version: int
    updated: str
    spec: dict[str, float]
    defaults: dict[str, Any]

    # 스펙에서 기본값의 허용 구간을 유도한다 — 숫자를 두 번 적지 않는다.
    def band(self, name: str) -> tuple[float, float]:
        s = self.spec
        if name == "watchdog_timeout_s":
            # 하한: 한 패킷 유실 뒤 도착까지 실측 간격(2주기 + 이 호스트 p99 흔들림)
            # 상한: 정지 예산 - 제어 1주기(정지 명령이 다음 틱에서야 나가므로)
            return (
                2.0 * s["cmd_resend_period_s"] + s["cmd_lateness_p99_s"],
                s["stop_budget_s"] - s["control_period_s"],
            )
        if name == "max_linear_speed":
            return s["demo_cruise_m_s"], s["mechanical_linear_max_m_s"]
        if name == "scan_rate_hz":
            return s["lidar_rate_hz"], s["scan_cpu_budget_hz"]
        if name == "estop_state_rate_hz":
            return s["estop_missed_beats"] / s["estop_detect_budget_s"], 10.0
        if name == "odom_rate_hz":
            return s["odom_control_loop_hz"], 100.0
        if name == "event_log_limit":
            return float(s["postmortem_events_min"]), 4096.0
        if name == "max_angular_speed":
            return 1.0, 3.0
        raise KeyError(f"유도 규칙이 없는 필드: {name}")


def load_contract(path: Path = CONTRACT_PATH) -> Contract:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return Contract(
        version=int(payload["version"]),
        updated=str(payload.get("updated", "")),
        spec=dict(payload["spec"]),
        defaults=dict(payload["defaults"]),
    )


# ────────────────────────────── 검사 결과 ──────────────────────────────
@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    measured: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail, "measured": self.measured}


# ────────────────────────────── 상태기계를 실제로 돌린다 ──────────────────────────────
def stop_latency(
    config: BridgeConfig,
    *,
    resend_period: float,
    control_period: float,
    stream_s: float = 1.0,
) -> dict[str, Any]:
    """`/cmd_vel` 이 10 Hz 로 들어오다 끊긴 뒤, 영속도가 나가기까지의 시간을 잰다.

    계산식(`timeout`)이 아니라 `ROS2BridgeCore.tick` 을 제어 주기 격자로 돌려서 잰다 —
    정지 명령은 다음 틱에서 나가므로 실제 지연은 타임아웃보다 한 주기 길 수 있다.
    """
    core = ROS2BridgeCore(config)
    t = 0.0
    cmd = Twist(0.3, 0.0)
    # 명령 스트림: 0, 0.1, ... stream_s 까지
    while t <= stream_s + 1e-9:
        core.on_cmd_vel(cmd, round(t, 6))
        t = round(t + resend_period, 6)
    last_cmd = round(stream_s, 6)
    # 끊긴 뒤 제어 주기마다 판정
    stop_t = None
    trips_before = core.stats.watchdog_trips
    k = 1
    while k <= int(round(10.0 / control_period)):
        now = round(last_cmd + k * control_period, 6)
        out = core.tick(now)
        if out.is_zero and core.state is SafetyState.WATCHDOG_STOP:
            stop_t = now
            break
        k += 1
    return {
        "config_timeout_s": config.watchdog_timeout_s,
        "last_cmd_t": last_cmd,
        "stop_t": stop_t,
        "stop_latency_s": None if stop_t is None else round(stop_t - last_cmd, 3),
        "trips": core.stats.watchdog_trips - trips_before,
        "state": core.state.value,
    }


def false_trip_on_lost_packet(
    config: BridgeConfig,
    *,
    resend_period: float,
    control_period: float,
    lateness_s: float = 0.005,
    drop_at: float = 0.6,
    horizon: float = 1.4,
) -> dict[str, Any]:
    """10 Hz 스트림에서 **한 패킷만** 빠졌을 때 정지하는가(정지하면 오탐).

    유실된 패킷 다음 패킷은 제 시간에 오지 않는다 — 이 호스트의 p99 흔들림만큼 늦게 도착한다.
    그래서 실제 간격은 `2×주기 + 흔들림` 이고, 타임아웃이 그보다 짧으면 정상 통신에서 멈춘다.
    """
    core = ROS2BridgeCore(config)
    sends: list[float] = []
    t = 0.0
    while t <= horizon + 1e-9:
        if abs(t - drop_at) > 1e-9:  # drop_at 시각의 명령만 유실
            delay = lateness_s if abs(t - (drop_at + resend_period)) < 1e-9 else 0.0
            sends.append(round(t + delay, 6))
        t = round(t + resend_period, 6)

    i = 0
    last: float | None = None
    max_gap = 0.0
    for k in range(int(round(horizon / control_period)) + 1):
        now = round(k * control_period, 6)
        while i < len(sends) and sends[i] <= now + 1e-9:
            core.on_cmd_vel(Twist(0.3, 0.0), sends[i])
            if last is not None:
                max_gap = max(max_gap, sends[i] - last)
            last = sends[i]
            i += 1
        core.tick(now)
    return {
        "config_timeout_s": config.watchdog_timeout_s,
        "dropped_gap_s": round(max_gap, 3),
        "trips": core.stats.watchdog_trips,
        "state": core.state.value,
    }


def postmortem_events(contract: Contract, config: BridgeConfig) -> dict[str, Any]:
    """사고 뒤 남는 안전 이벤트가 최소 몇 개인가 — 링버퍼를 실제로 넘겨 본다."""
    core = ROS2BridgeCore(config)
    for i in range(600):
        core.engage_estop(i * 0.01, "operator")
        core.release_estop(i * 0.01 + 0.005)
    kept = len(core._events)  # noqa: SLF001 - 검사 대상이 그 버퍼 자체다
    return {"event_log_limit": config.event_log_limit, "kept": kept, "fed": 600}


def clamp_ceiling(contract: Contract, config: BridgeConfig) -> dict[str, Any]:
    """브리지 상한이 기구 상한을 넘지 않는가 — 넘긴 명령을 실제로 넣어 본다."""
    core = ROS2BridgeCore(config)
    core.on_cmd_vel(Twist(1.5, 0.0), 0.0)
    accepted = core.last_cmd.linear_x
    return {
        "commanded": 1.5,
        "accepted": accepted,
        "mechanical_max": contract.spec["mechanical_linear_max_m_s"],
        "clamped": core.stats.cmd_vel_clamped,
    }


# ────────────────────────────── 검사 묶음 ──────────────────────────────
def run_checks(contract: Contract | None = None, config: BridgeConfig | None = None) -> list[CheckResult]:
    """기본 설정(`BridgeConfig()`)으로 돌린 8개 검사. 이름은 게이트의 검사 이름이 된다."""
    contract = contract or load_contract()
    cfg = config or BridgeConfig()
    s = contract.spec
    out: list[CheckResult] = []

    # ① 한 패킷 유실로 정지하지 않는다(오탐)
    lost = false_trip_on_lost_packet(
        cfg,
        resend_period=s["cmd_resend_period_s"],
        control_period=s["control_period_s"],
        lateness_s=s["cmd_lateness_p99_s"],
    )
    lo, _ = contract.band("watchdog_timeout_s")
    out.append(
        CheckResult(
            "watchdog_no_false_trip_on_lost_packet",
            lost["trips"] == 0,
            f"한 패킷 유실(간격 {lost['dropped_gap_s']:g} s, 하한 {lo:g} s)에 정지 {lost['trips']}회",
            lost,
        )
    )

    # ② 명령이 끊기면 정지 예산 안에서 멈춘다(미검출)
    stop = stop_latency(
        cfg, resend_period=s["cmd_resend_period_s"], control_period=s["control_period_s"]
    )
    lat = stop["stop_latency_s"]
    out.append(
        CheckResult(
            "watchdog_stops_within_budget",
            lat is not None and lat <= s["stop_budget_s"],
            f"실측 정지 지연 {lat} s (예산 {s['stop_budget_s']:g} s, 설정 {cfg.watchdog_timeout_s:g} s)",
            stop,
        )
    )

    # ③ 브리지 상한이 기구 상한을 넘지 않는다
    clamp = clamp_ceiling(contract, cfg)
    out.append(
        CheckResult(
            "linear_cap_below_mechanical_limit",
            clamp["accepted"] <= clamp["mechanical_max"] + 1e-9,
            f"1.5 m/s 명령 → 인가 {clamp['accepted']:g} m/s (기구 {clamp['mechanical_max']:g})",
            clamp,
        )
    )

    # ④ 사후 분석용 이벤트가 남는다
    buf = postmortem_events(contract, cfg)
    out.append(
        CheckResult(
            "postmortem_buffer_holds_events",
            buf["kept"] >= s["postmortem_events_min"],
            f"링버퍼 보관 {buf['kept']}건 (최소 {s['postmortem_events_min']:g}건)",
            buf,
        )
    )

    # ⑤~⑧ 발행 주기 기본값 — 스펙 산술(발행 주기에는 실측 흔들림이 없다)
    scan_lo, scan_hi = contract.band("scan_rate_hz")
    out.append(
        CheckResult(
            "scan_rate_meets_lidar_and_cpu_budget",
            scan_lo <= cfg.scan_rate_hz <= scan_hi,
            f"기본 {cfg.scan_rate_hz:g} Hz (구간 {scan_lo:g}~{scan_hi:g})",
            {"value": cfg.scan_rate_hz, "band": [scan_lo, scan_hi]},
        )
    )
    estop_lo, _ = contract.band("estop_state_rate_hz")
    detect_s = round((s["estop_missed_beats"] + 1) / cfg.estop_state_rate_hz, 3)
    out.append(
        CheckResult(
            "estop_heartbeat_detects_within_budget",
            cfg.estop_state_rate_hz >= estop_lo,
            f"기본 {cfg.estop_state_rate_hz:g} Hz → 링크 끊김 판정 {detect_s:g} s (예산 {s['estop_detect_budget_s']:g} s)",
            {"value": cfg.estop_state_rate_hz, "detect_s": detect_s, "band_lo": estop_lo},
        )
    )
    odom_lo, odom_hi = contract.band("odom_rate_hz")
    out.append(
        CheckResult(
            "odom_rate_matches_control_loop",
            odom_lo <= cfg.odom_rate_hz <= odom_hi,
            f"기본 {cfg.odom_rate_hz:g} Hz (제어 주기 {1.0 / cfg.odom_rate_hz * 1000:.0f} ms)",
            {"value": cfg.odom_rate_hz, "band": [odom_lo, odom_hi]},
        )
    )
    out.append(
        CheckResult(
            "ground_truth_off_in_production",
            cfg.publish_ground_truth is False,
            f"기본 publish_ground_truth={cfg.publish_ground_truth}",
            {"value": cfg.publish_ground_truth},
        )
    )
    return out


def checks_as_dict(results: Sequence[CheckResult]) -> dict[str, bool]:
    return {r.name: r.ok for r in results}


# ────────────────────────────── 스냅샷 ──────────────────────────────
def snapshot_diff(contract: Contract | None = None, config: BridgeConfig | None = None) -> dict[str, Any]:
    """안전 관련 기본값 전부를 계약 파일과 대조한다 — 범위 안이어도 합의값이 아니면 다르다."""
    contract = contract or load_contract()
    cfg = config or BridgeConfig()
    live = {k: getattr(cfg, k) for k in contract.defaults}
    diff = {k: {"contract": contract.defaults[k], "code": live[k]} for k in contract.defaults if live[k] != contract.defaults[k]}
    return {"version": contract.version, "match": not diff, "diff": diff, "fields": len(contract.defaults)}


# ────────────────────────────── 뮤턴트 캠페인 ──────────────────────────────
@dataclass(frozen=True)
class DefaultMutant:
    mid: str
    path: str
    old: str
    new: str
    why: str


DEFAULT_MUTANTS: tuple[DefaultMutant, ...] = (
    DefaultMutant(
        "watchdog-default-750",
        "sim/ros2_bridge.py",
        "watchdog_timeout_s: float = 0.5",
        "watchdog_timeout_s: float = 0.75",
        "14편에서 24개 계약 검사를 전부 통과한 그 결함",
    ),
    DefaultMutant(
        "watchdog-default-1000",
        "sim/ros2_bridge.py",
        "watchdog_timeout_s: float = 0.5",
        "watchdog_timeout_s: float = 1.0",
        "정지 예산 0.75 s 를 0.25 s 넘긴다",
    ),
    DefaultMutant(
        "watchdog-default-100",
        "sim/ros2_bridge.py",
        "watchdog_timeout_s: float = 0.5",
        "watchdog_timeout_s: float = 0.1",
        "한 패킷만 놓쳐도 정지 — 정지가 아니라 오탐",
    ),
    DefaultMutant(
        "linear-cap-700",
        "sim/ros2_bridge.py",
        "max_linear_speed: float = 0.5",
        "max_linear_speed: float = 0.7",
        "브리지 상한이 기구 상한(0.6)을 넘는다",
    ),
    DefaultMutant(
        "scan-rate-2hz",
        "sim/ros2_bridge.py",
        "scan_rate_hz: float = 10.0",
        "scan_rate_hz: float = 2.0",
        "라이다 5 Hz 보다 느리다 — 장애물을 늦게 본다",
    ),
    DefaultMutant(
        "estop-rate-500mhz",
        "sim/ros2_bridge.py",
        "estop_state_rate_hz: float = 2.0",
        "estop_state_rate_hz: float = 0.5",
        "하트비트가 느려 링크 끊김 판정이 예산을 넘는다",
    ),
    DefaultMutant(
        "event-log-64",
        "sim/ros2_bridge.py",
        "event_log_limit: int = 512",
        "event_log_limit: int = 64",
        "사고 직전 이벤트가 64건만 남는다",
    ),
    DefaultMutant(
        "ground-truth-on",
        "sim/ros2_bridge.py",
        "publish_ground_truth: bool = False",
        "publish_ground_truth: bool = True",
        "정답 자세를 운영 토픽으로 내보낸다 — 지표 비교가 오염된다",
    ),
)

SUITES: dict[str, dict[str, Any]] = {
    # 게이트에 실제로 서는 검사 묶음만 잰다 — 이 파일의 단위 테스트(값 고정·앵커 확인)는
    # 검사 자체가 아니므로 행렬에 넣으면 대조군이 구조적으로 '잡힌다'.
    "e2e": {"argv": ["-m", "pytest", "-q", "tests/e2e"], "checks": 33},
    "default-contract": {
        "argv": ["-m", "experiments.default_contract", "--check", "--scope", "checks", "--quiet", "--json-out", "reports/contract/in-tree.json"],
        "checks": 8,
    },
    "snapshot": {
        "argv": ["-m", "experiments.default_contract", "--check", "--scope", "snapshot", "--quiet", "--json-out", "reports/contract/in-tree.json"],
        "checks": 1,
    },
}

# 대조군 — 안전 범위 **안**의 변경. 검출기가 이걸 잡으면 오탐이다(버그가 아니라 합의값 문제).
CONTROL_MUTANTS: tuple[DefaultMutant, ...] = (
    DefaultMutant(
        "watchdog-default-350",
        "sim/ros2_bridge.py",
        "watchdog_timeout_s: float = 0.5",
        "watchdog_timeout_s: float = 0.35",
        "범위 안(0.205~0.73)의 정지 시간 변경 — 느려지지 않고 빨라진다",
    ),
    DefaultMutant(
        "event-log-1024",
        "sim/ros2_bridge.py",
        "event_log_limit: int = 512",
        "event_log_limit: int = 1024",
        "버퍼를 늘리는 변경 — 사후 분석에 손해가 없다",
    ),
    DefaultMutant(
        "linear-cap-450",
        "sim/ros2_bridge.py",
        "max_linear_speed: float = 0.5",
        "max_linear_speed: float = 0.45",
        "상한을 조금 낮추는 변경 — 데모 주행(0.3)은 그대로다",
    ),
)


def copy_repo(dst: Path) -> None:
    shutil.copytree(
        ROOT,
        dst,
        ignore=shutil.ignore_patterns(".git", "reports", ".pytest_cache", "__pycache__", "*.pyc", "work"),
        dirs_exist_ok=True,
    )


def apply_mutant(tree: Path, mutant: DefaultMutant) -> None:
    target = tree / mutant.path
    text = target.read_text(encoding="utf-8")
    if mutant.old not in text:
        raise AssertionError(f"뮤턴트 앵커를 찾지 못했다: {mutant.mid} ({mutant.path})")
    target.write_text(text.replace(mutant.old, mutant.new, 1), encoding="utf-8")


def run_suite(tree: Path, spec: dict[str, Any], timeout_s: float = 600.0) -> dict[str, Any]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, *spec["argv"]],
        cwd=tree,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    wall = time.perf_counter() - t0
    tail = [line for line in (proc.stdout + proc.stderr).strip().splitlines() if line.strip()]
    summary = tail[-1] if tail else ""
    counts = {k: int(v) for v, k in re.findall(r"(\d+)\s+(passed|failed|skipped|error|errors)", summary)}
    return {
        "killed": proc.returncode != 0,
        "exit": proc.returncode,
        "wall_s": round(wall, 2),
        "checks": spec["checks"],
        "passed": counts.get("passed", 0) or (spec["checks"] if proc.returncode == 0 else 0),
        "failed": counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0),
        "summary": summary,
    }


def campaign(
    out_dir: Path, *, suites: dict[str, dict[str, Any]] | None = None, timeout_s: float = 600.0, with_controls: bool = True
) -> dict[str, Any]:
    """뮤턴트 × 스위트 검출 행렬. '이 검사 묶음이 무엇을 잡고, 무엇을 잘못 잡는가'를 한 표로 만든다.

    대조군(안전 범위 안의 무해한 변경)을 같이 넣는 이유: 검출률만 재면 "전부 잡는 스냅샷"이
    언제나 이긴다. 스냅샷은 잡으라고 만든 게 아니라 멈춰 세우라고 만든 검사이고, 그 비용은
    오탐으로 나타난다.
    """
    suites = suites or SUITES
    rows_spec = [(m, "defect") for m in DEFAULT_MUTANTS]
    if with_controls:
        rows_spec += [(m, "control") for m in CONTROL_MUTANTS]
    out_dir.mkdir(parents=True, exist_ok=True)
    matrix: list[dict[str, Any]] = []
    for mutant, kind in rows_spec:
        tree = out_dir / "trees" / mutant.mid
        if tree.exists():
            shutil.rmtree(tree)
        copy_repo(tree)
        apply_mutant(tree, mutant)
        row: dict[str, Any] = {"mutant": mutant.mid, "why": mutant.why, "kind": kind, "suites": {}}
        for suite, spec in suites.items():
            row["suites"][suite] = run_suite(tree, spec, timeout_s)
        row["killed_by"] = [s for s, r in row["suites"].items() if r["killed"]]
        matrix.append(row)
        marks = " ".join(f"{s}={'KILL' if r['killed'] else 'live'}" for s, r in row["suites"].items())
        print(f"  [{kind:<7}] {mutant.mid:<22} {marks}")

    defects = [r for r in matrix if r["kind"] == "defect"]
    controls = [r for r in matrix if r["kind"] == "control"]
    summary = {
        "defects": len(defects),
        "controls": len(controls),
        "detection_rate": {
            s: round(100.0 * sum(1 for r in defects if r["suites"][s]["killed"]) / max(1, len(defects)), 1)
            for s in suites
        },
        "false_alarm_rate": {
            s: round(100.0 * sum(1 for r in controls if r["suites"][s]["killed"]) / max(1, len(controls)), 1)
            for s in suites
        },
        "survivors": {s: [r["mutant"] for r in defects if not r["suites"][s]["killed"]] for s in suites},
        "cost": {
            s: {
                "checks": max((r["suites"][s]["checks"] for r in matrix), default=0),
                "wall_s": round(statistics.median([r["suites"][s]["wall_s"] for r in matrix]), 2),
            }
            for s in suites
        },
    }
    return {"matrix": matrix, "summary": summary}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="안전 기본값 계약 검사 / 뮤턴트 검출력")
    ap.add_argument("--check", action="store_true", help="계약 검사 8개를 실행하고 표로 보여준다")
    ap.add_argument("--scope", choices=("all", "checks", "snapshot"), default="all", help="게이트 검사 이름으로 쓸 범위")
    ap.add_argument("--mutants", action="store_true", help="뮤턴트 × 스위트 검출 행렬")
    ap.add_argument("--json-out", default=str(OUT / "contract.json"))
    ap.add_argument("--mutant-out", default=str(OUT / "matrix.json"))
    ap.add_argument("--quiet", action="store_true", help="표를 찍지 않는다(검출 행렬이 이 모듈을 부를 때)")
    args = ap.parse_args(argv)
    if not args.check and not args.mutants:
        args.check = True

    payload: dict[str, Any] = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    exit_code = 0

    if args.check:
        contract = load_contract()
        results = run_checks(contract)
        snap = snapshot_diff(contract)
        if not args.quiet:
            print(f"[default-contract] v{contract.version} · {contract.updated} · 검사 {len(results)}개")
            for r in results:
                print(f"  {'PASS' if r.ok else 'FAIL'}  {r.name:<40} {r.detail}")
            print(f"  스냅샷 {'일치' if snap['match'] else '불일치'} — 필드 {snap['fields']}개")
        payload["contract"] = {
            "version": contract.version,
            "checks": [r.as_dict() for r in results],
            "all_ok": all(r.ok for r in results),
            "snapshot": snap,
        }
        if args.scope in ("all", "checks") and not all(r.ok for r in results):
            exit_code = 1
        if args.scope in ("all", "snapshot") and not snap["match"]:
            exit_code = 1

    if args.mutants:
        print(f"[default-contract] 뮤턴트 {len(DEFAULT_MUTANTS)} + 대조군 {len(CONTROL_MUTANTS)} × 스위트 {len(SUITES)}개")
        camp = campaign(Path(args.mutant_out).parent / "trees")
        payload["campaign"] = camp
        print("  검출률 " + " · ".join(f"{s} {v:g} %" for s, v in camp["summary"]["detection_rate"].items()))
        print("  오탐률 " + " · ".join(f"{s} {v:g} %" for s, v in camp["summary"]["false_alarm_rate"].items()))
        for suite, survivors in camp["summary"]["survivors"].items():
            if survivors:
                print(f"  {suite} 생존: {', '.join(survivors)}")
        Path(args.mutant_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.mutant_out).write_text(json.dumps(camp, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  → {args.mutant_out}")

    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  → {out}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
