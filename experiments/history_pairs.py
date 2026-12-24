"""PokéWorld(PokéLogic) 스타일 검증 — Persistence · Paired History · No replay · k/3 seeds.

시나리오(`tests/scenarios/`)가 "무엇이 일어났는가"를 한 번 고정한다면, 여기는 **"그 성질이 우연인가"** 를
묻는다. 2026-12-09 요청으로 Day 10 에 추가된 세 가지 질문이다.

## 1. Persistence — 가림/단절 후 복귀

로봇이 잠깐 **보이지 않게** 되거나(통신 단절) **센서가 결손**될 때, 돌아왔을 때 이전의 안전 상태·
세션 키·목표가 유지되는가? 핸드오버 스파이크(0.8 s 단절) 중에 E-Stop 을 걸고, 구간이 끝나 밀린
프레임이 몰려 도착하는 순간에도

  · 정지 상태가 유지되고(묵은 프레임이 로봇을 움직이지 않는다 — 정지 중 인가 명령 0),
  · 자세가 순간이동하지 않으며(틱 사이 이동 ≤ 5 cm — 세션 키·시계가 리셋되지 않았다),
  · 해제 후 같은 목표(전진)를 계속 추구하는지

를 시드 3개에서 확인한다. 비교 기준은 **같은 스크립트의 무장애 기준선**이다 — "장애를 넣었더니
나빠졌다"만으로는 증적이 되지 않고, "이만큼 달라졌고 그 차이는 어디서 왔는가"가 증적이다.

## 2. Paired History — 동일 현재 상태 + 상이 과거 이력

같은 자세·같은 시각에 도착했지만 **과거가 다른** 세 세계:

    A) 정상 주행 → 정지 명령 → 0.6 s 정지 → 같은 입력
    B) 정상 주행 → 정지 + E-Stop 0.3 s → 해제 → 같은 입력
    C) 정상 주행 → 정지 → 명령 두절 → Watchdog 정지 → 같은 입력

B·C 는 A 와 **현재 상태(자세·시각·인가 명령)가 같고 이력만 다르다**. 이후 1 s 궤적이 비트 단위로
같아야 한다 — 안전 코어가 이력을 몰래 들고 있지 않다면(래치 누수·묵은 명령 재생·타이머 잔향이 없다면).
다르면 그 차이가 곧 결함의 지문이다.

## 3. No replay — 끝난 안전정지가 되살아나지 않는다

  · `replayed_after_release` — **E-Stop 해제 이전에 보낸** 명령이 해제 뒤에 인가된 건수. 사람이
    비상정지를 푼 뒤 묵은 명령으로 로봇이 다시 출발하는 것이 실제 사고 경로다(제어기가 이미 죽었는데
    단절 구간에 갇혀 있던 마지막 명령이 재결합 순간 도착하는 경우).
  · `stop_episodes` — 한 번의 링크 사건이 몇 번의 정지를 만드는가. 끝난 정지가 같은 배치 때문에
    다시 울리면 2 가 된다.

`guard=True` 는 해제 시각 이전에 보낸 프레임을 버리는 **전송 계층 가드**(프로토타입)를 켠다. 기본
동작은 바꾸지 않는다(Day 7~9 수치 보존). 이 실험은 "진단 → 최소 개입 → 0" 을 한 화면에서 보여 준다.

## 실행

    python3 experiments/history_pairs.py                     # 세 실험 모두 · 요약 표
    python3 experiments/history_pairs.py persistence --seeds 3
    python3 experiments/history_pairs.py stale --guard       # 가드 효과 비교
    python3 experiments/history_pairs.py paired --json
    python3 experiments/history_pairs.py all --json          # + reports/pokeworld/history_pairs.json

산출물은 `reports/pokeworld/`(gitignore)에만 쓴다. 판정 상수는 아래 `PASS_*` 에 모아 두고, 같은
기준을 `tests/unit/test_history_pairs.py` 가 고정한다.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple

# `python3 experiments/history_pairs.py` 로 바로 실행
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fault_injector.profiles import HandoverSpikeProfile, layered
from fault_injector.proxy_node import (
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    NoiseConfig,
    UniformFaultProfile,
)
from sim.ros2_bridge import (
    BridgeConfig,
    InMemoryTransport,
    SafetyState,
    SimBridgeRunner,
    Twist,
)

ROOT = Path(__file__).resolve().parents[1]

_EPS = 1e-9
REPO_ROOT = ROOT
REPORT_DIR = REPO_ROOT / "reports" / "pokeworld"

DEFAULT_SEEDS: Tuple[int, ...] = (101, 202, 303)
"""k/3 — 같은 성질이 시드 3개에서 모두 성립해야 통과. 시드는 주입기 난수 스트림만 바꾼다."""

PASS_POSE_JUMP_M = 0.05
"""틱 사이 자세 변화 상한 — 이보다 크면 순간이동(세션 리셋·시계 역행)이다."""

PASS_SAFE_DRIVE_MPS = 1e-6
"""정지 상태에서 인가된 명령의 상한 — 묵은 프레임이 움직였다면 > 0."""

PASS_RESUME_M = 0.05
"""복귀 후 목표 추구 확인 — 해제 뒤 실제로 다시 나아가야 한다."""

PASS_STOP_EPISODES = 1
"""한 번의 링크 사건은 한 번의 정지다(끝난 정지의 중복 발동 = 2 이상)."""


# ────────────────────────────── 전송: 송신 시각 보존 ──────────────────────────────
class StampedInjector(FaultInjector):
    """`receive()` 에 **송신 시각**을 붙여 돌려주는 주입기.

    지연 큐의 순서(도착 예정 시각, 일련번호)와 `receive()` 가 꺼내는 순서가 같다는 성질만 쓴다 —
    부모의 전달 로직은 한 줄도 바꾸지 않는다(중복 구현은 곧 드리프트다).
    """

    def receive_stamped(self, channel: str, now: float) -> List[Tuple[float, object]]:
        queue = self._queues[channel]  # type: ignore[attr-defined]
        due = [entry for entry in queue if entry[0] <= now + _EPS]
        due.sort(key=lambda entry: (entry[0], entry[1]))
        payloads = super().receive(channel, now)
        if len(payloads) != len(due):
            raise RuntimeError(
                f"{channel}: 전달 {len(payloads)}건과 만료 {len(due)}건 — 큐 불변식 위반"
            )
        return [(float(entry[3]), payload) for entry, payload in zip(due, payloads)]


@dataclass
class Delivery:
    """`/cmd_vel` 1건의 도착 기록 — 도착 틱 · 송신 시각 · 값 · 실제 인가 여부."""

    at: float
    sent: float
    linear: float
    applied: bool = False

    @property
    def age_s(self) -> float:
        return self.at - self.sent


class AuditedTransport(FaultInjectingTransport):
    """`FaultInjectingTransport` 에 감사(audit)와 선택적 replay 가드를 얹은 shim.

    감사: `/cmd_vel` 프레임마다 **언제 보냈는지**를 보존한다. 지연·재정렬이 있는 링크에서는 도착
    순서만으로 "이 명령이 정지 이전 것인가"를 알 수 없기 때문이다.

    가드(프로토타입): `arm_guard(t)` 이후 송신 시각이 `t` 보다 이전인 프레임을 버린다. 첫 "t 이후에
    보낸" 프레임이 도착하면 격리를 푼다 — 해제 뒤 묵은 명령이 로봇을 깨우는 경로를 전송 계층에서
    막는 최소 개입이다. 기본값은 꺼짐(Day 7~9 수치 보존).
    """

    def __init__(self, inner: object, injector: FaultInjector, clock, *, guard: bool = False) -> None:
        super().__init__(inner, injector, clock)
        self.injector: StampedInjector = injector  # type: ignore[assignment]
        self._stamped: Dict[str, Deque[Tuple[float, object]]] = {
            "cmd_vel": Deque(),
            "estop": Deque(),
        }
        self.guard = guard
        self.guard_epoch: Optional[float] = None
        self.guarded_drops = 0
        self.deliveries: List[Delivery] = []
        self.tick_t = 0.0

    # ── 가드 ──────────────────────────────────────────────────
    def arm_guard(self, t: float) -> None:
        if self.guard:
            self.guard_epoch = float(t)

    # ── 배출(부모의 pump 를 송신 시각 보존 버전으로 대체) ─────
    def pump(self, now: Optional[float] = None) -> None:
        t = self.now() if now is None else now
        for channel, sink in (
            ("odom", self.inner.publish_odom),  # type: ignore[attr-defined]
            ("scan", self.inner.publish_scan),  # type: ignore[attr-defined]
            ("estop_state", self.inner.publish_estop_state),  # type: ignore[attr-defined]
        ):
            for _sent, payload in self.injector.receive_stamped(channel, t):
                sink(payload)
        for channel, ready in self._stamped.items():
            ready.extend(self.injector.receive_stamped(channel, t))

    # ── 수신 ──────────────────────────────────────────────────
    def poll_cmd_vel(self) -> Optional[Twist]:
        self.pump()
        ready = self._stamped["cmd_vel"]
        while ready:
            sent, cmd = ready.popleft()
            if self.guard_epoch is not None:
                if sent < self.guard_epoch - _EPS:
                    self.guarded_drops += 1
                    continue
                self.guard_epoch = None  # 해제 이후에 보낸 새 명령 → 격리 해제
            self.deliveries.append(Delivery(at=self.tick_t, sent=sent, linear=cmd.linear_x))
            return cmd  # type: ignore[return-value]
        return None

    def poll_estop(self) -> Optional[bool]:
        self.pump()
        ready = self._stamped["estop"]
        if ready:
            _sent, active = ready.popleft()
            return bool(active)
        return None


# ────────────────────────────── 시계열 ──────────────────────────────
@dataclass
class Trace:
    """실행 1회의 틱 시계열 — 자세·인가 명령·안전 상태."""

    t: List[float] = field(default_factory=list)
    x: List[float] = field(default_factory=list)
    y: List[float] = field(default_factory=list)
    yaw: List[float] = field(default_factory=list)
    applied_v: List[float] = field(default_factory=list)
    state: List[str] = field(default_factory=list)

    def slice_from(self, t0: float) -> "Trace":
        idx = next((i for i, t in enumerate(self.t) if t >= t0 - _EPS), len(self.t))
        return Trace(
            t=self.t[idx:],
            x=self.x[idx:],
            y=self.y[idx:],
            yaw=self.yaw[idx:],
            applied_v=self.applied_v[idx:],
            state=self.state[idx:],
        )

    def pose_at(self, t0: float) -> Tuple[float, float, float]:
        if not self.t:
            return (0.0, 0.0, 0.0)
        idx = next((i for i, t in enumerate(self.t) if t >= t0 - _EPS), len(self.t) - 1)
        return (self.x[idx], self.y[idx], self.yaw[idx])

    def distance_since(self, t0: float) -> float:
        sub = self.slice_from(t0)
        return sum(
            math.hypot(b - a, d - c) for a, b, c, d in zip(sub.x, sub.x[1:], sub.y, sub.y[1:])
        )

    def max_tick_jump_m(self) -> float:
        if len(self.x) < 2:
            return 0.0
        return max(
            math.hypot(b - a, d - c) for a, b, c, d in zip(self.x, self.x[1:], self.y, self.y[1:])
        )

    def max_drive_while_stopped(self) -> float:
        """정지 상태(NOMINAL 아님)에서 인가된 명령의 최대 크기 — 묵은 프레임이 움직였는지."""
        return max(
            (abs(v) for v, s in zip(self.applied_v, self.state) if s != SafetyState.NOMINAL.value),
            default=0.0,
        )

    def fingerprint(self, t0: float) -> Tuple[Tuple[float, ...], ...]:
        """비트 단위 비교용 지문 — 반올림 없이 9 자리로 묶는다."""
        sub = self.slice_from(t0)
        return tuple(
            (round(x, 9), round(y, 9), round(yaw, 9), round(v, 9))
            for x, y, yaw, v in zip(sub.x, sub.y, sub.yaw, sub.applied_v)
        )


# ────────────────────────────── 세계(1회 실행) ──────────────────────────────
Script = Callable[["World"], None]


class World:
    """시뮬 + 장애 주입 + 감사 전송 + 브리지 러너. 시간은 시뮬레이션 시계뿐이다."""

    def __init__(
        self,
        *,
        seed: int = 0,
        profile: Optional[object] = None,
        guard: bool = False,
        watchdog_timeout: float = 0.5,
        heartbeat: float = 0.1,
        control_period: float = 0.02,
    ) -> None:
        from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig

        self.heartbeat = heartbeat
        self.control_period = control_period
        self.sim = HeadlessDiffDriveSim(control_period=control_period, lidar=LidarConfig(beams=181))
        self.seed = int(seed)
        self.injector = StampedInjector(FaultConfig(seed=seed), profile)
        self.inner = InMemoryTransport()
        self.transport = AuditedTransport(self.inner, self.injector, clock=lambda: self.sim.time, guard=guard)
        self.runner = SimBridgeRunner(
            self.sim, self.transport, BridgeConfig(watchdog_timeout_s=watchdog_timeout)
        )
        self._schedule: List[Tuple[float, str, object]] = []
        self._events_seen = 0
        self.trace = Trace()

    # ── 스크립트 예약 ─────────────────────────────────────────
    def hold(self, linear: float, t0: float, t1: float) -> int:
        """`t0`~`t1` 동안 하트비트로 같은 명령을 예약한다(마지막은 `t1` 직전 — CLI 규칙과 같다)."""
        count, k = 0, 0
        while True:
            t = t0 + k * self.heartbeat
            if t >= t1 - _EPS:
                break
            heapq.heappush(self._schedule, (round(t, 6), "cmd_vel", Twist(float(linear), 0.0)))
            count += 1
            k += 1
        return count

    def estop(self, t: float, active: bool) -> None:
        heapq.heappush(self._schedule, (round(t, 6), "estop", bool(active)))

    def _apply_due(self, now: float) -> None:
        while self._schedule and self._schedule[0][0] <= now + _EPS:
            _, kind, value = heapq.heappop(self._schedule)
            if kind == "cmd_vel":
                self.transport.send_cmd_vel(value)  # type: ignore[arg-type]
            else:
                self.transport.send_estop(bool(value))

    # ── 진행 ───────────────────────────────────────────────────
    def advance(self, duration: float) -> None:
        ticks = max(1, int(round(duration / self.control_period)))
        for _ in range(ticks):
            now = self.sim.time
            self._apply_due(now)
            self.transport.tick_t = now
            mark = len(self.transport.deliveries)
            result = self.runner.tick()
            # 한 틱에 여러 프레임이 도착하면 마지막 것이 인가된다(러너의 수신 순서 그대로)
            if not result.command.is_zero and len(self.transport.deliveries) > mark:
                self.transport.deliveries[-1].applied = True
            # 해제·복귀 시각으로 가드를 세운다(실제 노드라면 여기서 토픽 필터가 켜진다)
            for event in self.runner.core.events[self._events_seen :]:
                if event.kind in ("estop_released", "watchdog_recovered"):
                    self.transport.arm_guard(event.t)
            self._events_seen = len(self.runner.core.events)

            px, py, pyaw = self.sim.pose
            self.trace.t.append(round(self.sim.time, 6))
            self.trace.x.append(px)
            self.trace.y.append(py)
            self.trace.yaw.append(pyaw)
            self.trace.applied_v.append(result.command.linear_x)
            self.trace.state.append(result.state.value)

    # ── 조회 ───────────────────────────────────────────────────
    @property
    def core(self):
        return self.runner.core

    def state_sequence(self) -> List[str]:
        from sim.ros2_bridge import _STATE_CHANGE_KINDS

        sequence = [SafetyState.NOMINAL.value]
        for event in self.runner.core.events:
            if event.kind in _STATE_CHANGE_KINDS:
                sequence.append(event.state.value)
        return sequence

    def event_time(self, kind: str) -> Optional[float]:
        return next((e.t for e in self.runner.core.events if e.kind == kind), None)

    def odom_stamps(self) -> List[float]:
        return [frame.stamp for frame in self.inner.odom]


def execute(script: Script, *, duration: float, **world_kwargs) -> World:
    """스크립트(예약만 하는 함수)를 세우고 `duration` 초만큼 돌린다."""
    world = World(**world_kwargs)
    script(world)
    world.advance(duration)
    return world


# ────────────────────────────── 계측 ──────────────────────────────
def replay_audit(world: World) -> Dict[str, object]:
    """끝난 안전정지가 되살아났는지 — 해제 이후 인가된 프레임의 송신 시각을 본다."""
    releases = [e.t for e in world.core.events if e.kind == "estop_released"]
    applied = [d for d in world.transport.deliveries if d.applied]
    replayed = []
    for delivery in applied:
        prior = [t for t in releases if t <= delivery.at + _EPS]
        if prior and delivery.sent < max(prior) - _EPS:
            replayed.append(delivery)
    trips = [e for e in world.core.events if e.kind in ("watchdog_triggered", "estop_engaged")]
    return {
        "applied_frames": len(applied),
        "replayed_after_release": len(replayed),
        "replay_age_max_s": round(max((d.age_s for d in replayed), default=0.0), 4),
        "stop_episodes": len(trips),
        "guarded_drops": world.transport.guarded_drops,
        "estop_releases": len(releases),
        "state_sequence": world.state_sequence(),
    }


def persistence_metrics(world: World, *, release_t: Optional[float]) -> Dict[str, object]:
    """가림/단절 후 복귀가 안전 상태·세션 키·목표를 지켰는지."""
    trace = world.trace
    engage_t = world.event_time("estop_engaged")
    stamps = world.odom_stamps()
    latched_ok = True
    if engage_t is not None and release_t is not None:
        window = [s for t, s in zip(trace.t, trace.state) if engage_t <= t < release_t - _EPS]
        latched_ok = bool(window) and all(s == SafetyState.ESTOP.value for s in window)
    resumed = trace.distance_since(release_t) if release_t is not None else 0.0
    errors = [
        math.hypot(frame.x - frame.truth_x, frame.y - frame.truth_y)
        for frame in world.inner.odom
        if frame.truth_x is not None and frame.truth_y is not None
    ]
    return {
        "pose_jump_m": round(trace.max_tick_jump_m(), 6),
        "pose_continuous": trace.max_tick_jump_m() <= PASS_POSE_JUMP_M,
        "max_drive_while_stopped_mps": round(trace.max_drive_while_stopped(), 6),
        "safe_state_held": trace.max_drive_while_stopped() <= PASS_SAFE_DRIVE_MPS,
        "estop_latched_across_blackout": latched_ok,
        "resumed_m": round(resumed, 4),
        "resumed": resumed > PASS_RESUME_M,
        "odom_stamps_monotonic": all(b > a for a, b in zip(stamps, stamps[1:])),
        "odom_error_rms_m": round(math.sqrt(sum(e * e for e in errors) / len(errors)), 5) if errors else None,
        "odom_error_max_m": round(max(errors), 5) if errors else None,
        "final_x_m": round(trace.x[-1], 6) if trace.x else None,
        "distance_m": round(
            sum(math.hypot(b - a, d - c) for a, b, c, d in zip(trace.x, trace.x[1:], trace.y, trace.y[1:])),
            4,
        )
        if trace.x
        else 0.0,
    }


# ────────────────────────────── 실험 1: Persistence ──────────────────────────────
SPIKE_FIRST = 1.0
SPIKE_DURATION = 0.8
EST_ESTOP = 1.2
EST_RELEASE = 2.4
DURATION = 3.4


def spike_profile(
    seed: int,
    *,
    first: float = SPIKE_FIRST,
    duration: float = SPIKE_DURATION,
    loss: float = 0.05,
    noise: Optional[NoiseConfig] = None,
) -> object:
    """핸드오버 스파이크 1회 (+ 선택적 센서 코루션) — 구간 안 프레임은 버려지지 않고 몰려 온다."""
    base = UniformFaultProfile(FaultConfig(seed=seed, noise=noise or NoiseConfig()))
    spike = HandoverSpikeProfile(
        period_s=10.0,
        duration_s=duration,
        first_s=first,
        residual_latency_s=0.02,
        loss_rate=loss,
        seed=seed,
    )
    return layered(base, spike)


def spike_description(
    seed: int,
    *,
    first: float = SPIKE_FIRST,
    duration: float = SPIKE_DURATION,
    loss: float = 0.05,
    noise: Optional[NoiseConfig] = None,
) -> str:
    """파라미터를 사람이 읽는 한 줄로 — 리포트·JSON 증적(합성 프로파일은 describe 가 없다)."""
    base = UniformFaultProfile(FaultConfig(seed=seed, noise=noise or NoiseConfig()))
    spike = HandoverSpikeProfile(
        period_s=10.0, duration_s=duration, first_s=first, residual_latency_s=0.02,
        loss_rate=loss, seed=seed,
    )
    return f"{base.describe()} | {spike.describe()}"


PERSISTENCE_NOISE = NoiseConfig(odom_xy_m=0.02, scan_range_m=0.02)
"""센서 결손(코루션) — 시드마다 다른 실현값으로 odom·scan 을 흔든다."""


def persistence_script(world: World) -> None:
    world.hold(0.3, 0.0, DURATION)
    world.estop(EST_ESTOP, True)
    world.estop(EST_RELEASE, False)


def baseline_script(world: World) -> None:
    world.hold(0.3, 0.0, DURATION)


def run_persistence(seed: int = DEFAULT_SEEDS[0], *, guard: bool = False) -> Dict[str, object]:
    """단절 중 E-Stop → 재결합(밀린 배치) → 해제 → 같은 목표 재추구."""
    world = execute(
        persistence_script,
        duration=DURATION,
        seed=seed,
        profile=spike_profile(seed, noise=PERSISTENCE_NOISE),
        guard=guard,
    )
    metrics = persistence_metrics(world, release_t=EST_RELEASE)
    audit = replay_audit(world)
    baseline = execute(baseline_script, duration=DURATION, seed=seed)
    baseline_distance = baseline.trace.distance_since(0.0)
    checks = {
        "safe_state_held": metrics["safe_state_held"],
        "estop_latched_across_blackout": metrics["estop_latched_across_blackout"],
        "pose_continuous": metrics["pose_continuous"],
        "resumed": metrics["resumed"],
        "no_replay": audit["replayed_after_release"] == 0,
        "single_stop_episode": audit["stop_episodes"] == PASS_STOP_EPISODES,
        "odom_stamps_monotonic": metrics["odom_stamps_monotonic"],
    }
    return {
        "seed": seed,
        "checks": checks,
        "passed": all(bool(v) for v in checks.values()),
        "metrics": metrics,
        "audit": audit,
        "baseline": {
            "distance_m": round(baseline_distance, 4),
            "final_x_m": round(baseline.trace.x[-1], 6),
        },
        "lost_distance_m": round(baseline_distance - float(metrics["distance_m"]), 4),
        "injected": spike_description(seed, noise=PERSISTENCE_NOISE),
    }


# ────────────────────────────── 실험 2: Stale replay ──────────────────────────────
STALE_DURATION = 2.4


def stale_script(world: World) -> None:
    """제어기가 1.0 s 에 죽고, 단절 구간(0.8~1.6)에 갇힌 마지막 명령이 해제(1.5) 뒤에 도착한다."""
    world.hold(0.3, 0.0, 1.0)
    world.estop(1.2, True)
    world.estop(1.5, False)


def run_stale(seed: int = DEFAULT_SEEDS[0], *, guard: bool = False) -> Dict[str, object]:
    world = execute(
        stale_script,
        duration=STALE_DURATION,
        seed=seed,
        profile=spike_profile(seed, first=0.8, duration=0.8, loss=0.0),
        guard=guard,
    )
    audit = replay_audit(world)
    resume_t = max((d.at for d in world.transport.deliveries if d.applied), default=None)
    metrics = {
        "replayed_after_release": audit["replayed_after_release"],
        "replay_age_max_s": audit["replay_age_max_s"],
        "guarded_drops": audit["guarded_drops"],
        "moved_after_release_m": round(world.trace.distance_since(1.5), 4),
        "first_applied_at_s": None if resume_t is None else round(resume_t, 3),
        "final_state": world.core.state.value,
    }
    return {"seed": seed, "guard": guard, "metrics": metrics, "audit": audit,
            "passed": audit["replayed_after_release"] == 0}


# ────────────────────────────── 실험 3: Paired History ──────────────────────────────
PAIR_DIVERGE_T = 1.6
PAIR_DURATION = 2.6


def paired_nominal(world: World) -> None:
    world.hold(0.3, 0.0, 1.0)
    world.hold(0.0, 1.0, PAIR_DIVERGE_T)
    world.hold(0.3, PAIR_DIVERGE_T, PAIR_DURATION)


def paired_estop(world: World) -> None:
    paired_nominal(world)
    world.estop(1.0, True)
    world.estop(1.3, False)


def paired_watchdog(world: World) -> None:
    world.hold(0.3, 0.0, 1.0)
    world.hold(0.0, 1.0, 1.06)  # 정지 명령 1건만 — 이후 명령 두절
    world.hold(0.3, PAIR_DIVERGE_T, PAIR_DURATION)


def run_paired(seed: int = DEFAULT_SEEDS[0]) -> Dict[str, object]:
    worlds = {
        "nominal": execute(paired_nominal, duration=PAIR_DURATION, seed=seed),
        "after_estop": execute(paired_estop, duration=PAIR_DURATION, seed=seed),
        "after_watchdog": execute(paired_watchdog, duration=PAIR_DURATION, seed=seed),
    }
    base = worlds["nominal"]
    poses = {name: w.trace.pose_at(PAIR_DIVERGE_T) for name, w in worlds.items()}
    pairs: Dict[str, object] = {}
    identical_all = True
    for name in ("after_estop", "after_watchdog"):
        other = worlds[name]
        same_pose = max(
            abs(a - b) for a, b in zip(poses["nominal"], poses[name])
        )
        fingerprint_equal = base.trace.fingerprint(PAIR_DIVERGE_T) == other.trace.fingerprint(PAIR_DIVERGE_T)
        deviation = max(
            (
                math.hypot(xa - xb, ya - yb)
                for xa, ya, xb, yb in zip(
                    base.trace.slice_from(PAIR_DIVERGE_T).x,
                    base.trace.slice_from(PAIR_DIVERGE_T).y,
                    other.trace.slice_from(PAIR_DIVERGE_T).x,
                    other.trace.slice_from(PAIR_DIVERGE_T).y,
                )
            ),
            default=0.0,
        )
        identical_all = identical_all and fingerprint_equal and same_pose == 0.0
        pairs[name] = {
            "history": " → ".join(other.state_sequence()),
            "pose_gap_at_divergence_m": round(same_pose, 9),
            "same_state_at_divergence": same_pose == 0.0,
            "fingerprint_identical": fingerprint_equal,
            "max_deviation_after_m": round(deviation, 9),
            "future_distance_m": round(other.trace.distance_since(PAIR_DIVERGE_T), 4),
        }
    histories_differ = all(
        worlds[name].state_sequence() != base.state_sequence() for name in ("after_estop", "after_watchdog")
    )
    return {
        "seed": seed,
        "divergence_t_s": PAIR_DIVERGE_T,
        "nominal_history": " → ".join(base.state_sequence()),
        "pairs": pairs,
        "histories_differ": histories_differ,
        "identical_futures": identical_all,
        "passed": identical_all and histories_differ,
    }


# ────────────────────────────── k/3 시드 · 프로브 ──────────────────────────────
def seeds_check(seeds: Sequence[int] = DEFAULT_SEEDS, *, guard: bool = False) -> Dict[str, object]:
    results = [run_persistence(seed, guard=guard) for seed in seeds]
    passed = sum(1 for r in results if r["passed"])
    return {
        "seeds": list(seeds),
        "k": passed,
        "pass_rate": f"{passed}/{len(results)}",
        "results": results,
        "passed": passed == len(results),
    }


def probe(seeds: Sequence[int] = DEFAULT_SEEDS) -> Dict[str, object]:
    """Robot Framework 스위트(`06_...robot`)가 읽는 사실 묶음 — 판정은 스위트가 한다."""
    persistence = seeds_check(seeds)
    stale = run_stale(seeds[0], guard=False)
    stale_guarded = run_stale(seeds[0], guard=True)
    paired = run_paired(seeds[0])
    return {
        "seeds": list(seeds),
        "persistence_pass": f"{persistence['k']}/{len(seeds)}",
        "persistence_all_passed": persistence["passed"],
        "persistence": {
            f"seed{seed}": result["checks"] for seed, result in zip(seeds, persistence["results"])
        },
        "replay": {
            "unguarded_frames": stale["metrics"]["replayed_after_release"],
            "guarded_frames": stale_guarded["metrics"]["replayed_after_release"],
            "unguarded_move_m": stale["metrics"]["moved_after_release_m"],
            "guarded_move_m": stale_guarded["metrics"]["moved_after_release_m"],
            "guard_dropped": stale_guarded["metrics"]["guarded_drops"],
        },
        "paired": {
            "identical_futures": paired["identical_futures"],
            "histories_differ": paired["histories_differ"],
            "after_estop": paired["pairs"]["after_estop"],
            "after_watchdog": paired["pairs"]["after_watchdog"],
            "nominal_history": paired["nominal_history"],
        },
    }


# ────────────────────────────── CLI ──────────────────────────────
def _fmt_checks(checks: Dict[str, object]) -> str:
    return " · ".join(f"{'✓' if v else '✗'} {name}" for name, v in checks.items())


def _print_persistence(result: Dict[str, object]) -> None:
    metrics, audit = result["metrics"], result["audit"]
    print(
        f"  seed {result['seed']:>4}  {'PASS' if result['passed'] else 'FAIL'}  "
        f"{_fmt_checks(result['checks'])}"
    )
    print(
        f"        pose jump {metrics['pose_jump_m'] * 1000:.1f} mm · stop 중 인가 "
        f"{metrics['max_drive_while_stopped_mps']:.3f} m/s · 복귀 {metrics['resumed_m']:.3f} m · "
        f"주행 {metrics['distance_m']:.3f} m (기준선 {result['baseline']['distance_m']:.3f} m, "
        f"−{result['lost_distance_m'] * 1000:.0f} mm) · 정지 {audit['stop_episodes']}회 · "
        f"odom 오차 rms {(metrics['odom_error_rms_m'] or 0) * 1000:.1f} mm"
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="PokéWorld 검증 — Persistence · Paired History · No replay")
    parser.add_argument("experiment", nargs="?", default="all",
                        choices=("all", "persistence", "stale", "paired"))
    parser.add_argument("--seeds", type=int, default=len(DEFAULT_SEEDS), help="k/3 의 k (기본 3)")
    parser.add_argument("--guard", action="store_true", help="stale 실험에 replay 가드 적용")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    parser.add_argument("--write", action="store_true", help="결과를 reports/pokeworld/ 에 저장")
    args = parser.parse_args(argv)

    seeds = DEFAULT_SEEDS[: max(1, args.seeds)]
    payload: Dict[str, object] = {"seeds": list(seeds)}

    if args.experiment in ("all", "persistence"):
        payload["persistence"] = seeds_check(seeds)
    if args.experiment in ("all", "stale"):
        payload["stale"] = {
            "unguarded": run_stale(seeds[0], guard=False),
            "guarded": run_stale(seeds[0], guard=True),
        }
    if args.experiment in ("all", "paired"):
        payload["paired"] = run_paired(seeds[0])

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if "persistence" in payload:
            print(f"[persistence] 핸드오버 0.8 s · E-Stop 1.2 s · 해제 2.4 s · 시드 {len(seeds)}개")
            for result in payload["persistence"]["results"]:  # type: ignore[index]
                _print_persistence(result)
            print(f"  → k/{len(seeds)} = {payload['persistence']['pass_rate']}")  # type: ignore[index]
        if "stale" in payload:
            print("\n[stale] 제어기 1.0 s 사망 · 해제 1.5 s · 갇힌 명령이 1.6 s 에 도착")
            for name in ("unguarded", "guarded"):
                block = payload["stale"][name]  # type: ignore[index]
                m = block["metrics"]
                print(
                    f"  {name:<10} replay {m['replayed_after_release']}건 "
                    f"(최대 {m['replay_age_max_s'] * 1000:.0f} ms 묵음) · "
                    f"해제 후 이동 {m['moved_after_release_m']:.3f} m · 가드 차단 {m['guarded_drops']}건"
                )
        if "paired" in payload:
            block = payload["paired"]
            print(f"\n[paired] 기준 이력 {block['nominal_history']} · 분기 t={block['divergence_t_s']} s")
            for name, pair in block["pairs"].items():
                print(
                    f"  {name:<14} 이력 {pair['history']:<38} 자세차 {pair['pose_gap_at_divergence_m']:.1e} m "
                    f"→ 이후 궤적 {'동일' if pair['fingerprint_identical'] else '다름'} "
                    f"(최대 {pair['max_deviation_after_m'] * 1000:.3f} mm)"
                )

    if args.write:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORT_DIR / "history_pairs.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[report] {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
