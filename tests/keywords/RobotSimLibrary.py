"""Robot Framework 커스텀 키워드 — 시뮬 폐루프를 '사람이 읽는 문장'으로 다루는 계층 (Day 6).

README §2 의 아키텍처에서 ① Test Orchestration 이 사는 자리다. ③ 로봇(시뮬레이터·브리지)과
② 장애 주입기(Day 4~5)는 이미 헤드리스 경로로 동작하지만, 그것을 **시나리오 문장**으로 부르려면
"시뮬을 띄운다 / 명령을 보낸다 / 장애를 주입한다 / 안전 상태가 될 때까지 기다린다 / 지표를 읽는다"
라는 동사가 필요하다. 이 파일이 그 동사들이다.

## 무엇을 새로 만들지 않았는가

| 이 계층이 쓰는 것 | 소유자 | 이 파일이 하는 일 |
|---|---|---|
| `HeadlessDiffDriveSim` · `SimBridgeRunner` · `SafetyState` | Day 2~3 `sim/ros2_bridge.py` | 키워드 1회 = 물리 1틱, 상태 판정은 러너 그대로 |
| `FaultInjectingTransport` · `FaultInjector` · `ChannelStats` | Day 4 `fault_injector/proxy_node.py` | 전송 shim 을 그대로 끼워 지연·유실·잡음을 재사용 |
| `HandoverSpikeProfile` · `BurstLossProfile` · `SensorDriftProfile` | Day 5 `fault_injector/profiles.py` | 인자를 그대로 노출, 겹쳐 쓰면 같은 순서로 합성 |

즉 판정 로직(무엇이 합격인가)은 이 파일에 없다. 키워드는 **사실만 만든다** — "안전정지가 1회
났다", "최대 도착 간격이 900 ms 였다". 합격/불합격 판단은 Day 7 시나리오의 `Should Be True` 와
Day 8 리포트·Day 9 CI 가 소비한다. 라이브러리에 판정 임계값을 넣으면 시나리오마다 기준이 다른데도
한 곳에 뭉치고, 리포트에 "왜 떨어졌는지"의 근거가 사라진다.

## 시간 모델 — 시뮬레이션 시계만 쓴다

키워드는 벽시계를 보지 않는다. 모든 진행은 `sim.control_period`(기본 20 ms) 1틱 단위이고,
명령 스케줄은 `SimBridgeRunner.run()` 과 **같은 규칙**으로 적용된다 — 틱 시작 시각이 예약 시각
이상이면 그 틱에서 전송한다. 그래서 같은 시나리오를 다시 돌리면 지표가 비트 단위로 같고,
CLI 데모(`python3 -m fault_injector.proxy_node --demo handover`)와 같은 숫자가 나온다
(`tests/unit/test_keywords.py::test_hold_matches_cli_baseline` 이 이를 고정한다).

`Hold Velocity` 는 하트비트(기본 100 ms)로 같은 명령을 다시 보내며 시간을 진행한다. 실제
제어기가 `/cmd_vel` 을 주기적으로 재전송하는 것과 같은 모양이라, Watchdog 이 보는 **도착 간격**이
시나리오에서 자연스럽게 재현된다.

## 키워드

| 키워드 | 하는 일 | 반환 |
|---|---|---|
| `Start Robot Sim` | 시뮬·주입기·브리지 러너를 새로 만든다(이미 돌고 있으면 재시작) | 설정 스냅샷 |
| `Stop Robot Sim` | 실행을 확정하고 지표 스냅샷을 돌려준다(여러 번 불러도 안전) | 지표 dict |
| `Send Velocity Command` | 지금 시각에 `/cmd_vel` 1건 | - |
| `Hold Velocity` | `duration` 동안 하트비트로 명령을 계속 보낸다 | 보낸 프레임 수 |
| `Advance Simulation Time` | 명령을 보내지 않고 시간만 진행한다(해제 후 무명령 구간) | 진행 틱 수 |
| `Inject Handover Spike` | Wi-Fi 핸드오버 스파이크(끊겼다 붙으며 몰려 옴) | 설명 문자열 |
| `Inject Burst Loss` | RF 간섭 버스트(짧게 연속 유실) | 설명 문자열 |
| `Inject Sensor Drift` | 센서 드리프트(시간 비례 바이어스) | 설명 문자열 |
| `Clear Injected Faults` | 주입을 모두 걷어내고 통과 상태로 되돌린다 | - |
| `Wait Until Safety State` | 그 상태가 될 때까지 틱을 진행(초과 시 실패) | 걸린 시간 [s] |
| `Get Safety State` / `Get State Sequence` | 현재 상태 / `NOMINAL → WATCHDOG_STOP → NOMINAL` | 문자열 |
| `Get Metric` | 지표 하나(점 표기 경로 + 짧은 별칭) | 숫자·문자열 |
| `Run PokéWorld Probe` | Persistence·Paired History·No replay 실험을 돌려 사실 묶음을 돌려준다 | dict |
| `Log Metrics` | 지표 요약을 RF 로그에 남긴다(report.html 증적) | 요약 문자열 |
| `Log Metrics And Stop` | 요약을 남기고 정지 — 공용 Teardown 용 | 요약 문자열 |
| `Engage Emergency Stop` / `Release Emergency Stop` | `/estop` 인가·해제 | - |

## 지표 이름

`Get Metric` 은 점 표기 경로를 그대로 받는다.

    ${gap}=      Get Metric    cmd_vel.arrival_gap_ms.max     # Watchdog 이 보는 최대 도착 간격
    ${streak}=   Get Metric    cmd_vel.max_drop_streak        # 버스트 연속 유실 길이
    ${batch}=    Get Metric    cmd_vel.max_batch              # 핸드오버 재결합 때 몰린 프레임 수
    ${drift}=    Get Metric    odom_noise.rms_m               # 주입된 odom 오차(정상 대비) RMS

자주 쓰는 값은 짧은 별칭도 있다 — `arrival_gap_ms`(= cmd_vel 최대 도착 간격), `max_drop_streak`,
`max_batch`, `loss_pct`, `odom_noise`(= odom 오차 RMS), `odom_noise_max`, `watchdog_trips`,
`distance_m`, `final_x_m`, `odom_error_max_m`, `stop_distance_m`, `full_stop_latency_s`.

`odom_noise` 는 **주입 전후 프레임의 짝**으로 잰다. 러너가 발행한 프레임(주입 전)과 전송 shim 을
통과해 도착한 프레임(주입 후)을 같은 stamp 로 빼므로, "드리프트가 위치 추정을 몇 mm 틀어놓았나"가
물리 정답과 무관하게 나온다(Day 5 `run_case` 의 `odom_noise` 와 같은 정의).

## 스코프와 재시작

`ROBOT_LIBRARY_SCOPE = "SUITE"` — 스위트 하나에 세션 하나다. `Start Robot Sim` 을 다시 부르면
기존 세션을 확정하고 새로 만든다(테스트별 Setup 에서 쓰기 위함). 주입은 세션에 쌓이므로
테스트 사이에는 `Clear Injected Faults` 나 재시작으로 초기화한다.

## 사용 예 (시나리오)

    *** Settings ***
    Resource    ../resources/common.resource      # Suite Setup: Start Simulation / Teardown: Stop Simulation

    *** Test Cases ***
    Handover Spike Causes False Watchdog Stop
        Inject Handover Spike    period=3.0    duration=0.8    first=1.0
        Hold Velocity    0.3    4.0
        Wait Until Safety State    WATCHDOG_STOP    timeout=2.0
        ${gap}=    Get Metric    arrival_gap_ms
        Should Be True    ${gap} > 800    # 링크는 살아 있는데 도착이 멈춰 오탐 정지

## 임포트 조건

이 모듈은 Robot Framework·MuJoCo 없이도 임포트된다(키워드 데코레이터는 폴백, 시뮬레이터는
`Start Robot Sim` 시점에 지연 임포트). `robot --dryrun` 이 MuJoCo 없는 CI 에서도 키워드 해석을
검사할 수 있고, `pytest` 는 라이브러리를 일반 파이썬 객체로 직접 호출해 회귀를 돌린다.
"""

from __future__ import annotations

import heapq
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── 저장소 루트를 임포트 경로에 둔다 ────────────────────────────────
# Robot Framework 는 라이브러리 파일이 있는 디렉터리(tests/keywords)를 sys.path 에 넣는다.
# `sim`·`fault_injector` 패키지는 저장소 루트에 있으므로, 어느 cwd 에서 `robot` 을 돌려도
# 같은 모듈이 잡히도록 루트를 직접 넣는다(중복 삽입 방지).
if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fault_injector.profiles import (
    BurstLossProfile,
    HandoverSpikeProfile,
    SensorDriftProfile,
    describe_profile,
    layered,
)
from fault_injector.proxy_node import (
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    UniformFaultProfile,
    _odom_noise_metrics,
    _scan_noise_metrics,
)
from sim.ros2_bridge import (
    _STATE_CHANGE_KINDS,
    BridgeConfig,
    BridgeTickResult,
    InMemoryTransport,
    SafetyState,
    SimBridgeRunner,
    Twist,
    _wrap_to_pi,
    safety_response,
)

try:  # Robot Framework 가 없어도 임포트 가능해야 한다(pytest·py_compile)
    from robot.api.deco import keyword as _keyword

    ROBOT_FRAMEWORK_AVAILABLE = True
    ROBOT_FRAMEWORK_IMPORT_ERROR: Optional[str] = None
except ImportError as exc:  # pragma: no cover - 환경 의존
    ROBOT_FRAMEWORK_AVAILABLE = False
    ROBOT_FRAMEWORK_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

    def _keyword(name: Any = None, **kwargs: Any):  # type: ignore[misc]
        """RF 미설치 환경용 no-op 데코레이터(`@keyword` / `@keyword("Name")` 둘 다)."""
        if callable(name):
            return name

        def _decorator(func):
            return func

        return _decorator


_EPS = 1e-9
DEFAULT_WATCHDOG_TIMEOUT_S = 0.5
DEFAULT_CONTROL_PERIOD_S = 0.02
DEFAULT_BEAMS = 181
DEFAULT_HEARTBEAT_S = 0.1


def _log_info(message: str) -> None:
    """RF 로그(log.html)로 남긴다. RF 가 없으면 표준출력으로."""
    try:
        from robot.api import logger
    except ImportError:  # pragma: no cover - 환경 의존
        print(message)
    else:
        logger.info(message)


def _load_sim_classes() -> Tuple[type, type]:
    """MuJoCo 의존 클래스는 `Start Robot Sim` 시점에만 가져온다(모듈 임포트는 가볍게)."""
    try:
        from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig
    except ImportError as exc:  # pragma: no cover - 환경 의존
        raise ModuleNotFoundError(
            "MuJoCo 가 설치되어 있지 않아 시뮬레이터를 만들 수 없습니다. "
            "`pip install -r requirements.txt` 또는 Docker(docker/docker-compose.yml)에서 실행하세요. "
            "(`robot --dryrun` 은 MuJoCo 없이도 키워드 해석을 검사합니다.)"
        ) from exc
    return HeadlessDiffDriveSim, LidarConfig


def _parse_channels(text: str) -> Tuple[str, ...]:
    """`"cmd_vel odom"` / `"cmd_vel,odom"` → 채널 튜플. 빈 문자열이면 cmd_vel."""
    parts = tuple(part for part in text.replace(",", " ").split() if part)
    return parts or ("cmd_vel",)


# ────────────────────────────── 세션 ──────────────────────────────
class RobotSimSession:
    """헤드리스 폐루프 1회 — RF 키워드가 조작하는 상태 묶음.

    `run_case()`(Day 5)와 같은 부품 조립이다: MuJoCo 시뮬 + 브리지 러너 + 장애 주입 전송 shim.
    다른 점은 실행을 **한 번에 끝내지 않고 틱 단위로 나눠** 키워드가 사이사이에 개입한다는 것뿐이다.

    명령 스케줄
        `send_command()` 는 즉시 전송(다음 틱에 적용)이고, `hold()` 는 `(예약 시각, 값)` 을
        힙에 넣고 `advance_to()` 가 틱 시작마다 만기분을 전송한다 — `SimBridgeRunner.run()` 의
        스크립트 적용 규칙과 같다. 그래서 CLI 데모와 지표가 일치한다.
    """

    def __init__(
        self,
        *,
        watchdog_timeout_s: float = DEFAULT_WATCHDOG_TIMEOUT_S,
        control_period: float = DEFAULT_CONTROL_PERIOD_S,
        beams: int = DEFAULT_BEAMS,
        heartbeat: float = DEFAULT_HEARTBEAT_S,
        seed: int = 0,
    ) -> None:
        HeadlessDiffDriveSim, LidarConfig = _load_sim_classes()
        self.control_period = float(control_period)
        self.heartbeat = float(heartbeat)
        if self.heartbeat <= 0.0:
            raise ValueError(f"heartbeat 는 0 보다 커야 합니다: {heartbeat}")
        self.seed = int(seed)

        self.sim = HeadlessDiffDriveSim(
            control_period=self.control_period, lidar=LidarConfig(beams=int(beams))
        )
        self.config = FaultConfig(seed=self.seed)
        self.uniform = UniformFaultProfile(self.config)  # 통과 상태(고정 파라미터 없음)
        self.injector = FaultInjector(self.config)
        self.inner = InMemoryTransport()
        self.transport = FaultInjectingTransport(
            self.inner, self.injector, clock=lambda: self.sim.time
        )
        self.runner = SimBridgeRunner(
            self.sim,
            self.transport,
            BridgeConfig(watchdog_timeout_s=float(watchdog_timeout_s)),
        )

        self.results: List[BridgeTickResult] = []
        self._schedule: List[Tuple[float, float, float]] = []  # (시각, linear, angular)
        self._profiles: List[object] = []
        self.injections: List[Dict[str, str]] = []
        self.finished_metrics: Optional[Dict[str, object]] = None

    # ── 설정 ───────────────────────────────────────────────────
    @property
    def sim_time(self) -> float:
        return round(self.sim.time, 6)

    def snapshot(self) -> Dict[str, object]:
        """기동 설정 스냅샷(로그·리포트용)."""
        return {
            "sim_time_s": self.sim_time,
            "control_period_s": self.control_period,
            "heartbeat_s": self.heartbeat,
            "watchdog_timeout_s": self.runner.config.watchdog_timeout_s,
            "beams": self.sim.lidar.beams,
            "seed": self.seed,
            "injected": [entry["describe"] for entry in self.injections],
        }

    # ── 시간 진행 ──────────────────────────────────────────────
    def advance_to(self, target: float) -> int:
        """시뮬 시각이 `target` 에 닿을 때까지 틱을 진행한다(예약된 명령은 만기 틱에 전송)."""
        ticks = 0
        while self.sim.time + _EPS < target:
            now = self.sim.time
            while self._schedule and self._schedule[0][0] <= now + _EPS:
                _, linear, angular = heapq.heappop(self._schedule)
                self.transport.send_cmd_vel(Twist(linear, angular))
            self.results.append(self.runner.tick())
            ticks += 1
        return ticks

    def advance(self, duration: float) -> int:
        """`duration` 초만큼 진행한다."""
        if duration < -_EPS:
            raise ValueError(f"duration 은 0 이상이어야 합니다: {duration}")
        return self.advance_to(self.sim.time + max(0.0, duration))

    def send_command(self, linear: float, angular: float = 0.0) -> None:
        """지금 시각에 `/cmd_vel` 1건을 전송한다(다음 틱에 브리지가 수신)."""
        self.transport.send_cmd_vel(Twist(float(linear), float(angular)))

    def hold(
        self,
        linear: float,
        duration: float,
        angular: float = 0.0,
        period: Optional[float] = None,
    ) -> int:
        """`duration` 동안 `period` 마다 같은 명령을 다시 보낸다(제어기 하트비트).

        마지막 명령은 `duration` **직전**에 보낸다 — CLI 데모의 `_hold_commands` 와 같은 규칙이라
        같은 조건에서 지표가 같아진다.
        """
        period = self.heartbeat if period is None or period == 0.0 else float(period)
        if period <= 0.0:
            raise ValueError(f"period 는 0 보다 커야 합니다: {period}")
        if duration <= 0.0:
            raise ValueError(f"duration 은 0 보다 커야 합니다: {duration}")
        t0 = self.sim.time
        end = t0 + float(duration)
        count = 0
        k = 0
        t_send = t0
        while t_send < end - _EPS:
            heapq.heappush(
                self._schedule, (round(t_send, 6), float(linear), float(angular))
            )
            count += 1
            k += 1
            t_send = t0 + k * period
        self.advance_to(end)
        return count

    # ── 주입 ───────────────────────────────────────────────────
    def inject(self, profile: object, label: str) -> str:
        """프로파일을 세션에 얹는다(이미 얹힌 것 위에 합성 — README §2 '장애는 겹쳐서 온다')."""
        self._profiles.append(profile)
        self.injector.profile = layered(self.uniform, *self._profiles)
        description = describe_profile(profile)
        self.injections.append({"label": label, "describe": description})
        _log_info(f"[inject] {label} @ t={self.sim_time:.2f}s — {description}")
        return description

    def clear_injections(self) -> None:
        self._profiles.clear()
        self.injections.clear()
        self.injector.profile = self.uniform
        _log_info("[inject] 모두 해제 — 통과 상태")

    # ── 상태 ───────────────────────────────────────────────────
    @property
    def state(self) -> SafetyState:
        return self.runner.core.state

    def state_sequence(self) -> List[str]:
        sequence = [SafetyState.NOMINAL.value]
        for event in self.runner.core.events:
            if event.kind in _STATE_CHANGE_KINDS:
                sequence.append(event.state.value)
        return sequence

    def wait_until_state(self, state: str, timeout: float) -> float:
        """`state` 가 될 때까지 틱을 진행하고 걸린 시간을 돌려준다. 초과하면 AssertionError."""
        wanted = state.strip().upper()
        valid = tuple(item.value for item in SafetyState)
        if wanted not in valid:
            raise AssertionError(
                f"알 수 없는 안전 상태 {state!r} — 가능: {', '.join(valid)}"
            )
        if timeout <= 0.0:
            raise ValueError(f"timeout 은 0 보다 커야 합니다: {timeout}")
        start = self.sim.time
        deadline = start + float(timeout)
        while self.state.value != wanted:
            if self.sim.time + _EPS >= deadline:
                sequence = " → ".join(self.state_sequence())
                raise AssertionError(
                    f"{timeout:.2f}s 안에 안전 상태 {wanted} 에 도달하지 못했습니다 "
                    f"(현재 {self.state.value}, t={self.sim_time:.2f}s, 이력 {sequence}). "
                    "명령 하트비트·Watchdog 타임아웃·주입 구간을 확인하세요."
                )
            self.advance(self.control_period)
        return round(self.sim.time - start, 4)

    # ── 지표 ───────────────────────────────────────────────────
    def metrics(self) -> Dict[str, object]:
        """지금까지의 실행을 지표 dict 로 정리한다(필요할 때 계산 — 실행은 건드리지 않는다)."""
        core = self.runner.core
        stats = core.stats
        report = self.injector.report()
        sequence = self.state_sequence()
        totals = report["totals"]

        result: Dict[str, object] = {
            "ticks": len(self.results),
            "sim_time_s": self.sim_time,
            "final_state": core.state.value,
            "state_sequence": sequence,
            "state_sequence_text": " → ".join(sequence),
            "state_transitions": max(0, len(sequence) - 1),
            "watchdog_trips": stats.watchdog_trips,
            "watchdog_recoveries": stats.watchdog_recoveries,
            "estop_engagements": stats.estop_engagements,
            "estop_releases": stats.estop_releases,
            "cmd_vel_received": stats.cmd_vel_received,
            "cmd_vel_rejected": stats.cmd_vel_rejected,
            "cmd_vel_clamped": stats.cmd_vel_clamped,
            "odom_published": stats.odom_published,
            "scan_published": stats.scan_published,
            "sent_total": totals["sent"],
            "dropped_total": totals["dropped"],
            "delivered_total": totals["delivered"],
            "loss_pct_total": totals["loss_pct"],
            "reordered_total": totals["reordered"],
            "watchdog_timeout_s": self.runner.config.watchdog_timeout_s,
        }
        for channel in ("cmd_vel", "odom", "scan", "estop", "estop_state"):
            result[channel] = report["channels"][channel]

        samples = [r.sample for r in self.results]
        if samples:
            distance = sum(
                math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(samples, samples[1:])
            )
            first, last = samples[0], samples[-1]
            odom_errors = [math.hypot(s.odom_x - s.x, s.odom_y - s.y) for s in samples]
            yaw_errors = [abs(_wrap_to_pi(s.odom_yaw - s.yaw)) for s in samples]
            commands = [
                r.command.linear_x for r in self.results if not r.command.is_zero
            ]
            result.update(
                {
                    "distance_m": round(distance, 4),
                    "displacement_m": round(
                        math.hypot(last.x - first.x, last.y - first.y), 4
                    ),
                    "final_x_m": round(last.x, 6),
                    "final_y_m": round(last.y, 6),
                    "odom_error_max_m": round(max(odom_errors), 4),
                    "odom_error_final_m": round(odom_errors[-1], 4),
                    "yaw_error_max_deg": round(math.degrees(max(yaw_errors)), 3),
                    "applied_cmd_mean_mps": (
                        round(statistics.fmean(commands), 5) if commands else None
                    ),
                }
            )
        else:
            result.update(
                {
                    "distance_m": 0.0,
                    "displacement_m": 0.0,
                    "final_x_m": 0.0,
                    "final_y_m": 0.0,
                    "odom_error_max_m": None,
                    "odom_error_final_m": None,
                    "yaw_error_max_deg": None,
                    "applied_cmd_mean_mps": None,
                }
            )

        # 주입 전(러너 발행) vs 주입 후(도착) 짝 — Day 5 `run_case` 와 같은 정의
        result["odom_noise"] = _odom_noise_metrics(
            [r.odom for r in self.results], self.inner.odom
        )
        result["scan_noise"] = _scan_noise_metrics(
            [r.scan for r in self.results], self.inner.scan
        )

        # 첫 안전 트리거의 반응(브리지가 명령을 0 으로 만든 시각 · 물리 정지까지의 거리)
        trigger = next(
            (
                e
                for e in core.events
                if e.kind in ("watchdog_triggered", "estop_engaged")
            ),
            None,
        )
        if trigger is not None and samples:
            response = safety_response(self.results, trigger.t)
            result.update(
                {
                    "safety_cause": trigger.kind,
                    "safety_trigger_t": response.get("trigger_t"),
                    "stop_distance_m": response.get("stop_distance_m"),
                    "command_zero_latency_s": response.get("command_zero_latency_s"),
                    "full_stop_latency_s": response.get("full_stop_latency_s"),
                }
            )
        else:
            result.update(
                {
                    "safety_cause": None,
                    "safety_trigger_t": None,
                    "stop_distance_m": None,
                    "command_zero_latency_s": None,
                    "full_stop_latency_s": None,
                }
            )
        return result

    def metrics_text(self) -> str:
        """로그 한 장에 남길 요약(대표 지표만 — 원자료는 RF log.html 의 반환값에 있다)."""
        m = self.metrics()
        cmd = m["cmd_vel"]  # type: ignore[index]
        odom_noise = m["odom_noise"]  # type: ignore[index]
        gap = cmd["arrival_gap_ms"]  # type: ignore[index]
        delay = cmd["delay_ms"]  # type: ignore[index]

        def _ms(value: Optional[float]) -> str:
            return "-" if value is None else f"{value:.0f} ms"

        def _m(value: Optional[float]) -> str:
            return "-" if value is None else f"{value * 1000:.1f} mm"

        lines = [
            f"[sim] t={m['sim_time_s']}s · ticks={m['ticks']} · final={m['final_state']} "
            f"({m['state_sequence_text']})",
            f"  motion  : distance={m['distance_m']} m · final_x={m['final_x_m']} m · "
            f"odom_err max={_m(m['odom_error_max_m'])}",
            f"  safety  : watchdog={m['watchdog_trips']}회 · estop={m['estop_engagements']}회 · "
            f"정지까지 {_ms(m['full_stop_latency_s'])} / {_m(m['stop_distance_m'])}",
            f"  cmd_vel : delivered={cmd['delivered']}/{cmd['sent']} "
            f"(loss {cmd['loss_pct']}%) · gap max={_ms(gap['max'])} · "
            f"delay mean/p95={_ms(delay['mean'])}/{_ms(delay['p95'])} · "
            f"streak={cmd['max_drop_streak']} · batch={cmd['max_batch']} · "
            f"reordered={cmd['reordered']}",
            f"  odom    : injected rms/max={_m(odom_noise['rms_m'])}/{_m(odom_noise['max_m'])} "
            f"({odom_noise['samples']} frames)",
        ]
        text = "\n".join(lines)
        _log_info(text)
        return text


# ────────────────────────────── RF 라이브러리 ──────────────────────────────
class RobotSimLibrary:
    """시뮬 폐루프 키워드 모음(RF 스코프: 스위트).

    시나리오는 이 키워드들로 "무슨 일이 일어났는가"만 서술하고, 합격 판정은 테스트 쪽
    `Should Be True` 와 Day 8 리포트가 맡는다.
    """

    ROBOT_LIBRARY_SCOPE = "SUITE"
    ROBOT_LIBRARY_VERSION = "0.7.0"
    ROBOT_LIBRARY_DOC_FORMAT = "ROBOT"

    def __init__(self) -> None:
        self._session: Optional[RobotSimSession] = None

    @property
    def session(self) -> Optional[RobotSimSession]:
        """현재 세션 — 시계열(틱별 궤적·프레임 지연)을 읽는 쪽(리포트 생성기)을 위한 통로.

        키워드는 지표(`Get Metric`)와 상태만 노출한다. 그림을 그리려면 틱 단위 원자료가 필요한데,
        시나리오가 쓰는 것과 **같은** 실행에서 읽어야 지표와 그림이 어긋나지 않는다.
        실행 중이 아니면 None(새 세션은 `Start Robot Sim`).
        """
        return self._session

    # ── 세션 수명 ──────────────────────────────────────────────
    @_keyword("Start Robot Sim")
    def start_robot_sim(
        self,
        watchdog_timeout: float = DEFAULT_WATCHDOG_TIMEOUT_S,
        control_period: float = DEFAULT_CONTROL_PERIOD_S,
        beams: int = DEFAULT_BEAMS,
        heartbeat: float = DEFAULT_HEARTBEAT_S,
        seed: int = 0,
    ) -> Dict[str, object]:
        """시뮬레이터·장애 주입기·브리지 러너를 새로 만든다.

        이미 실행 중이면 기존 실행을 확정(`Stop Robot Sim` 과 같은 정리)하고 새로 시작한다 —
        테스트별 `[Setup] Start Robot Sim` 으로 매번 같은 초기 조건에서 시작하기 위한 동작이다.

        `watchdog_timeout` 은 브리지의 명령 두절 판정 [s], `control_period` 는 물리 1틱 [s],
        `heartbeat` 는 `Hold Velocity` 의 기본 재전송 주기 [s] 다. `seed` 는 주입 난수 스트림.
        """
        if self._session is not None:
            _log_info("[sim] 재시작 — 기존 실행을 확정합니다")
            self._session.metrics()  # 마지막 지표 계산(로그용) 후 버린다
        self._session = RobotSimSession(
            watchdog_timeout_s=watchdog_timeout,
            control_period=control_period,
            beams=beams,
            heartbeat=heartbeat,
            seed=seed,
        )
        snapshot = self._session.snapshot()
        _log_info(
            f"[sim] start — watchdog={watchdog_timeout:.2f}s · control={control_period * 1000:.0f}ms "
            f"· heartbeat={heartbeat * 1000:.0f}ms · beams={beams} · seed={seed}"
        )
        return snapshot

    @_keyword("Stop Robot Sim")
    def stop_robot_sim(self) -> Dict[str, object]:
        """실행을 확정하고 지표 스냅샷을 돌려준다. 아직 시작하지 않았으면 빈 dict(여러 번 불러도 안전)."""
        if self._session is None:
            _log_info("[sim] stop — 실행 중인 세션이 없습니다")
            return {}
        metrics = self._session.metrics()
        self._session.finished_metrics = metrics
        _log_info(
            f"[sim] stop — t={metrics['sim_time_s']}s · final={metrics['final_state']}"
        )
        self._session = None
        return metrics

    # ── 명령 ───────────────────────────────────────────────────
    @_keyword("Send Velocity Command")
    def send_velocity_command(self, linear: float, angular: float = 0.0) -> None:
        """지금 시각에 `/cmd_vel` 1건을 보낸다(다음 제어 틱에 브리지가 수신).

        `linear` [m/s], `angular` [rad/s]. 주기적 재전송이 필요하면 `Hold Velocity` 를 쓰고,
        "명령을 끊는다"는 이 키워드 이후 아무것도 보내지 않는 것으로 표현한다.
        """
        session = self._require_session()
        session.send_command(linear, angular)
        _log_info(f"[cmd] t={session.sim_time:.2f}s linear={linear} angular={angular}")

    @_keyword("Hold Velocity")
    def hold_velocity(
        self, linear: float, duration: float, angular: float = 0.0, period: float = 0.0
    ) -> int:
        """`duration` 초 동안 하트비트로 같은 `/cmd_vel` 을 다시 보내며 시간을 진행한다.

        `period` 를 생략하면 세션 기본 하트비트(100 ms)를 쓴다. 실제 제어기가 명령을 계속
        보내는 상황(로봇이 멈췄는지 보는 시나리오)을 이 한 줄로 만든다. 반환값은 보낸 프레임 수.
        """
        session = self._require_session()
        sent = session.hold(
            linear, duration, angular, None if period == 0.0 else period
        )
        _log_info(
            f"[cmd] hold t={session.sim_time:.2f}s — {sent} frames (linear={linear}, "
            f"angular={angular}, period={period or session.heartbeat:.2f}s)"
        )
        return sent

    @_keyword("Advance Simulation Time")
    def advance_simulation_time(self, seconds: float) -> int:
        """명령을 한 건도 보내지 않고 `seconds` 만큼 시간만 진행한다.

        "해제 후에도 새 명령이 없으면 움직이지 않는다"를 확인하려면 **무명령 구간**이 필요하다 —
        `Hold Velocity 0` 은 새 명령을 계속 보내는 것이라 그 증명이 되지 않는다. 반환값은 진행 틱 수.
        """
        session = self._require_session()
        ticks = session.advance(seconds)
        _log_info(
            f"[sim] 명령 없이 {seconds:.2f}s 진행 — {ticks} ticks @ t={session.sim_time:.2f}s"
        )
        return ticks

    @_keyword("Engage Emergency Stop")
    def engage_emergency_stop(self) -> None:
        """`/estop` 을 인가한다 — 해제 전까지 모든 구동 명령이 차단된다."""
        session = self._require_session()
        session.transport.send_estop(True)
        session.advance(session.control_period)  # 구독 콜백이 처리할 최소 1틱
        _log_info(
            f"[estop] engaged @ t={session.sim_time:.2f}s → {session.state.value}"
        )

    @_keyword("Release Emergency Stop")
    def release_emergency_stop(self) -> None:
        """`/estop` 을 해제한다. 해제 후 첫 구동은 **새 명령**으로만 시작된다(옛 명령 재생 없음)."""
        session = self._require_session()
        session.transport.send_estop(False)
        session.advance(session.control_period)
        _log_info(
            f"[estop] released @ t={session.sim_time:.2f}s → {session.state.value}"
        )

    # ── 주입 ───────────────────────────────────────────────────
    @_keyword("Inject Handover Spike")
    def inject_handover_spike(
        self,
        period: float = 3.0,
        duration: float = 0.8,
        first: Optional[float] = None,
        residual_ms: float = 20.0,
        loss: float = 0.0,
        jitter: float = 0.0,
        channels: str = "cmd_vel",
    ) -> str:
        """Wi-Fi 핸드오버 스파이크 — 끊긴 구간이 끝나면 밀린 프레임이 몰려 온다.

        `period` 마다 `duration` 초씩 링크가 "끊긴 것처럼" 되고(보낸 프레임은 구간 종료까지
        대기), 끝나는 순간 한꺼번에 도착한다. 제어기는 내내 명령을 보내는데 로봇 도착은 멈추므로
        **오탐 안전정지**가 난다.

        `first` 는 첫 스파이크 시각(시뮬레이션 절대 시각). 생략하면 지금부터. `residual_ms` 는
        재결합 후 남는 지연, `loss` 는 구간 안 유실률, `jitter` 는 주기마다 시작 시각을 ±흔든다
        (구간이 겹치지 않게 `duration + 2·jitter < period`). `channels` 는 공백/쉼표 구분.
        """
        session = self._require_session()
        profile = HandoverSpikeProfile(
            period_s=period,
            duration_s=duration,
            first_s=session.sim_time if first is None else float(first),
            residual_latency_s=float(residual_ms) / 1000.0,
            loss_rate=loss,
            period_jitter_s=jitter,
            channels=_parse_channels(channels),
            seed=session.seed,
        )
        return session.inject(profile, "handover spike")

    @_keyword("Inject Burst Loss")
    def inject_burst_loss(
        self,
        period: float = 1.5,
        length: float = 0.6,
        first: Optional[float] = None,
        loss: float = 1.0,
        latency_ms: float = 0.0,
        jitter: float = 0.0,
        channels: str = "cmd_vel",
    ) -> str:
        """RF 간섭 버스트 — 짧은 구간에서 패킷이 **연속으로** 사라진다.

        균일 유실과 같은 평균에서도 위험한 이유가 이 모양이다: 안전 여유를 가르는 것은 유실률이
        아니라 `max_drop_streak`(연속 길이)다. `length` 초 구간 동안 `loss` 확률로 버리고,
        `latency_ms` 는 버스트 중 재전송 대기 지연을 더한다. `first` 생략 시 지금부터.
        """
        session = self._require_session()
        profile = BurstLossProfile(
            period_s=period,
            burst_s=length,
            first_s=session.sim_time if first is None else float(first),
            loss_rate=loss,
            extra_latency_s=float(latency_ms) / 1000.0,
            period_jitter_s=jitter,
            channels=_parse_channels(channels),
            seed=session.seed,
        )
        return session.inject(profile, "burst loss")

    @_keyword("Inject Sensor Drift")
    def inject_sensor_drift(
        self,
        odom_mmps: float = 20.0,
        yaw_mradps: float = 10.0,
        scan_mmps: float = 0.0,
        heading_deg: float = 0.0,
        start: Optional[float] = None,
        channels: str = "odom scan",
    ) -> str:
        """센서 드리프트 — 시간에 비례해 커지는 바이어스(엔코더 스케일 오차·자이로 바이어스).

        물리는 그대로 두고 **위치 추정만** 틀어놓는다. 그래서 안전정지 없이 "조용히 지도에서
        벗어나는" 실패 모드가 된다. `odom_mmps` [mm/s] 는 `heading_deg` 방향으로, `yaw_mradps`
        는 yaw, `scan_mmps` 는 LiDAR 거리(센서 한계로 포화)에 더해진다. `start` 는 드리프트
        시작 시각(생략 시 지금부터).
        """
        session = self._require_session()
        profile = SensorDriftProfile(
            odom_drift_mps=float(odom_mmps) / 1000.0,
            yaw_drift_radps=float(yaw_mradps) / 1000.0,
            scan_drift_mps=float(scan_mmps) / 1000.0,
            heading_rad=math.radians(float(heading_deg)),
            start_s=session.sim_time if start is None else float(start),
            channels=_parse_channels(channels),
        )
        return session.inject(profile, "sensor drift")

    @_keyword("Clear Injected Faults")
    def clear_injected_faults(self) -> None:
        """주입을 모두 걷어내고 통과 상태로 되돌린다(이미 큐에 들어간 프레임은 그대로 도착)."""
        self._require_session().clear_injections()

    # ── 상태 대기·조회 ─────────────────────────────────────────
    @_keyword("Wait Until Safety State")
    def wait_until_safety_state(self, state: str, timeout: float = 5.0) -> float:
        """안전 상태가 `state` 가 될 때까지 틱을 진행하고 걸린 시간 [s] 을 돌려준다.

        `NOMINAL`·`WATCHDOG_STOP`·`ESTOP` 중 하나. `timeout` 안에 도달하지 못하면 현재 상태와
        상태 이력을 담아 실패한다 — "정지하지 않았다"가 곧 테스트 실패여야 할 때 쓴다.
        """
        elapsed = self._require_session().wait_until_state(state, timeout)
        _log_info(f"[state] {state.upper()} 도달 — {elapsed:.2f}s 소요")
        return elapsed

    @_keyword("Get Safety State")
    def get_safety_state(self) -> str:
        """현재 안전 상태(`NOMINAL`·`WATCHDOG_STOP`·`ESTOP`)."""
        return self._require_session().state.value

    @_keyword("Get State Sequence")
    def get_state_sequence(self) -> str:
        """지금까지의 상태 전이를 `NOMINAL → WATCHDOG_STOP → NOMINAL` 처럼 돌려준다."""
        return " → ".join(self._require_session().state_sequence())

    # ── 지표 ───────────────────────────────────────────────────
    @_keyword("Get Metric")
    def get_metric(self, name: str) -> Any:
        """지표 하나를 읽는다 — 점 표기 경로 또는 짧은 별칭.

        예: `cmd_vel.arrival_gap_ms.max`, `cmd_vel.max_drop_streak`, `cmd_vel.max_batch`,
        `odom_noise.rms_m`, `watchdog_trips`, `distance_m`, `final_x_m`, `stop_distance_m`.
        별칭: `arrival_gap_ms`(=cmd_vel 최대 도착 간격), `max_drop_streak`, `max_batch`, `loss_pct`,
        `odom_noise`(=odom 오차 RMS), `odom_noise_max`, `watchdog_trips`.
        """
        session = self._require_session()
        metrics = session.metrics()
        path = _METRIC_ALIASES.get(name, name)
        node: Any = metrics
        walked: List[str] = []
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                available = ", ".join(sorted(_METRIC_ALIASES))
                raise AssertionError(
                    f"지표 {name!r} 를 찾을 수 없습니다 (해석 경로 {path!r}, "
                    f"{'.'.join(walked) or '루트'} 까지 확인). 별칭: {available}"
                )
            node = node[part]
            walked.append(part)
        if node is None:
            raise AssertionError(
                f"지표 {name!r} 값이 없습니다 — 이 실행에서 해당 사건이 없었는지 확인하세요 "
                "(예: 안전정지 0회면 stop_distance_m·full_stop_latency_s 가 비어 있습니다)."
            )
        return node

    @_keyword("Log Metrics")
    def log_metrics(self) -> str:
        """대표 지표 요약을 RF 로그(log.html·report.html)에 남긴다."""
        return self._require_session().metrics_text()

    @_keyword("Log Metrics And Stop")
    def log_metrics_and_stop(self) -> str:
        """지표 요약을 남기고 정지한다 — 공용 Suite Teardown 용(실행 중이 아니면 조용히 통과)."""
        if self._session is None:
            return ""
        text = self._session.metrics_text()
        self.stop_robot_sim()
        return text

    @_keyword("Run PokéWorld Probe")
    def run_pokeworld_probe(self, seeds: int = 3) -> Dict[str, object]:
        """PokéWorld 검증(Persistence · Paired History · No replay)을 돌려 **사실 묶음**을 돌려준다.

        이 키워드도 판정을 하지 않는다 — 세 실험을 독립 세션에서 돌려 숫자만 돌려주고, 합격/불합격은
        시나리오(`tests/scenarios/06_...robot`)의 `Should Be ...` 가 정한다. 스위트 세션(Sim)과
        섞이지 않도록 별도 세계를 쓰므로 이 키워드는 시작/정지 순서와 무관하다.

        `seeds` 는 k/3 의 k 다(기본 3). 실험 코드는 `experiments/history_pairs.py` 에 있다.
        """
        from experiments.history_pairs import DEFAULT_SEEDS, probe

        chosen = DEFAULT_SEEDS[: max(1, int(seeds))]
        facts = probe(chosen)
        _log_info(
            "[pokeworld] "
            f"persistence={facts['persistence_pass']} · "
            f"replay unguarded/guarded={facts['replay']['unguarded_frames']}/"
            f"{facts['replay']['guarded_frames']} · "
            f"paired identical={facts['paired']['identical_futures']} "
            f"histories_differ={facts['paired']['histories_differ']}"
        )
        return facts

    # ── 내부 ───────────────────────────────────────────────────
    def _require_session(self) -> RobotSimSession:
        if self._session is None:
            raise AssertionError(
                "시뮬이 실행 중이 아닙니다 — `Start Robot Sim` 을 먼저 부르세요 "
                "(공용 리소스 `tests/resources/common.resource` 의 `Start Simulation` 을 Suite Setup 으로 부르세요)."
            )
        return self._session


# ────────────────────────────── 지표 별칭 ──────────────────────────────
# 시나리오에서 채널 이름을 매번 쓰지 않아도 되게 한 단축 이름. 기본 채널은 cmd_vel(상향 명령)이다 —
# 안전 판정이 걸리는 곳이 거기이기 때문. 다른 채널은 점 표기로 직접 지정한다(`odom.loss_pct`).
_METRIC_ALIASES: Dict[str, str] = {
    "arrival_gap_ms": "cmd_vel.arrival_gap_ms.max",
    "mean_arrival_gap_ms": "cmd_vel.arrival_gap_ms.mean",
    "max_drop_streak": "cmd_vel.max_drop_streak",
    "max_batch": "cmd_vel.max_batch",
    "loss_pct": "cmd_vel.loss_pct",
    "reordered": "cmd_vel.reordered",
    "delivered": "cmd_vel.delivered",
    "sent": "cmd_vel.sent",
    "delay_mean_ms": "cmd_vel.delay_ms.mean",
    "delay_p95_ms": "cmd_vel.delay_ms.p95",
    "delay_max_ms": "cmd_vel.delay_ms.max",
    "odom_noise": "odom_noise.rms_m",
    "odom_noise_max": "odom_noise.max_m",
    "scan_noise": "scan_noise.rms_m",
    "scan_noise_max": "scan_noise.max_m",
    "watchdog_trips": "watchdog_trips",
    "watchdog_recoveries": "watchdog_recoveries",
    "estop_engagements": "estop_engagements",
    "state": "final_state",
    "distance_m": "distance_m",
    "displacement_m": "displacement_m",
    "final_x_m": "final_x_m",
    "odom_error_max_m": "odom_error_max_m",
    "stop_distance_m": "stop_distance_m",
    "command_zero_latency_s": "command_zero_latency_s",
    "full_stop_latency_s": "full_stop_latency_s",
}

__all__ = [
    "ROBOT_FRAMEWORK_AVAILABLE",
    "ROBOT_FRAMEWORK_IMPORT_ERROR",
    "RobotSimLibrary",
    "RobotSimSession",
]
