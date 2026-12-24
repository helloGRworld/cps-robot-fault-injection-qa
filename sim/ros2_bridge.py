"""MuJoCo 차동구동 시뮬레이터 ↔ ROS2 토픽 브리지.

`sim/mujoco_sim.py` 의 `HeadlessDiffDriveSim` 을 로봇 노드처럼 다루기 위한 계층.
통신 장애 주입(Day 4~5)의 대상이 되는 "로봇 쪽 끝단"을 이 파일이 정의한다.

토픽 인터페이스
    구독  /cmd_vel     geometry_msgs/Twist   linear.x [m/s], angular.z [rad/s]
    구독  /estop       std_msgs/Bool         true = 비상정지 요청, false = 해제
    발행  /odom        nav_msgs/Odometry     바퀴 엔코더 오도메트리(+ ground truth 부착)
    발행  /scan        sensor_msgs/LaserScan 2D LiDAR 181빔
    발행  /estop_state std_msgs/Bool         현재 E-Stop 상태(하트비트)

설계 포인트
  · **안전 로직을 rclpy 밖에 둔다.** Watchdog 타임아웃과 E-Stop 은 로봇이 통신을
    잃었을 때 "무엇을 하지 않는가"를 정하는 규칙이고, 이 규칙은 ROS2 설치 여부와
    무관하게 검증 가능해야 한다. 그래서 stdlib 만 쓰는 `ROS2BridgeCore` 로 분리하고,
    rclpy 노드는 이 코어에 토픽을 연결하는 얇은 어댑터로 둔다.
  · **시간은 시뮬레이션 시계를 쓴다.** 모든 판단(Watchdog 경과, 메시지 스탬프)을
    `sim.time` 기준으로 하므로 같은 명령 시퀀스를 다시 돌리면 결과가 비트 단위로 같다.
    실시간 대비 속도가 흔들려도 안전 판정이 달라지지 않는다(재현성).
  · **오도메트리와 ground truth 를 분리해 담는다.** 순수 ROS 메시지(/odom)에는 바퀴
    엔코더 적분값만 넣고, 시뮬레이터 정답 자세는 프레임 객체에 별도 필드로 실어
    지표 수집기가 뺄셈 한 번으로 위치 추정 오차를 얻을 수 있게 한다.
  · **정지 후 복귀는 새 명령으로만.** E-Stop 해제나 Watchdog 복구 직후 직전 명령을
    재생하지 않는다. 통신이 끊긴 사이 쌓인 옛 명령을 다시 실행하는 것이 실제 사고의
    흔한 경로이기 때문이다.

사용 예 (헤드리스)
    python3 -m sim.ros2_bridge --demo watchdog
    python3 -m sim.ros2_bridge --demo estop --json
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:  # 타입 힌트 전용: 코어는 MuJoCo 없이도 임포트되어야 한다
    from .mujoco_sim import HeadlessDiffDriveSim, SimSample


# ────────────────────────────── 상태 정의 ──────────────────────────────
class SafetyState(str, Enum):
    """구동 허용 여부를 결정하는 브리지 안전 상태."""

    NOMINAL = "NOMINAL"  # 정상: 최신 /cmd_vel 추종
    WATCHDOG_STOP = "WATCHDOG_STOP"  # 명령 두절: 자동 정지(새 명령 수신 시 복귀)
    ESTOP = "ESTOP"  # 비상정지: 해제 전까지 모든 구동 명령 차단


@dataclass(frozen=True)
class SafetyEvent:
    """안전 상태 전이 1건 (증적 로그 한 줄)."""

    t: float
    kind: str
    state: SafetyState
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "t": round(self.t, 4),
            "kind": self.kind,
            "state": self.state.value,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class BridgeConfig:
    """브리지 동작 파라미터(모두 시뮬레이션 시계 기준)."""

    watchdog_timeout_s: float = 0.5  # 마지막 /cmd_vel 이후 이 시간을 넘기면 자동 정지
    max_linear_speed: float = 0.5  # [m/s] 브리지 명령 상한(기구 상한 이전 1차 방어)
    max_angular_speed: float = 2.0  # [rad/s]
    odom_rate_hz: float = 50.0  # /odom 발행 주기 (제어 주기와 같으면 매 틱)
    scan_rate_hz: float = 10.0  # /scan 발행 주기
    estop_state_rate_hz: float = 2.0  # /estop_state 하트비트 주기
    publish_ground_truth: bool = False  # /ground_truth 토픽 발행 여부(지표 비교용)
    event_log_limit: int = 512  # 보관하는 안전 이벤트 최대 개수

    def __post_init__(self) -> None:
        if self.watchdog_timeout_s <= 0.0:
            raise ValueError("watchdog_timeout_s 는 0 보다 커야 합니다.")
        for name in ("odom_rate_hz", "scan_rate_hz", "estop_state_rate_hz"):
            if getattr(self, name) <= 0.0:
                raise ValueError(f"{name} 는 0 보다 커야 합니다.")
        if self.max_linear_speed <= 0.0 or self.max_angular_speed <= 0.0:
            raise ValueError("속도 상한은 0 보다 커야 합니다.")


@dataclass
class BridgeStats:
    """브리지 처리 카운터 — 장애 주입 결과의 1차 증적."""

    cmd_vel_received: int = 0
    cmd_vel_rejected: int = 0  # E-Stop 중 수신분
    cmd_vel_invalid: int = 0  # NaN/Inf 등 비정상 수신분
    cmd_vel_clamped: int = 0  # 상한 포화 수신분
    watchdog_trips: int = 0
    watchdog_recoveries: int = 0
    estop_engagements: int = 0
    estop_releases: int = 0
    odom_published: int = 0
    scan_published: int = 0
    estop_state_published: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


# ────────────────────────────── 메시지 프레임 ──────────────────────────────
@dataclass(frozen=True)
class Twist:
    """평면 차동구동 명령 — geometry_msgs/Twist 의 linear.x / angular.z 만 쓴다."""

    linear_x: float = 0.0
    angular_z: float = 0.0

    @property
    def is_zero(self) -> bool:
        return self.linear_x == 0.0 and self.angular_z == 0.0

    def is_finite(self) -> bool:
        """NaN/Inf 여부. 통신 잡음으로 들어온 비정상 명령을 걸러내는 데 쓴다."""
        return math.isfinite(self.linear_x) and math.isfinite(self.angular_z)

    def saturated(self, max_linear: float, max_angular: float) -> tuple["Twist", bool]:
        """상한으로 포화한 명령과 '값이 바뀌었는지' 여부를 돌려준다."""
        v = max(-max_linear, min(max_linear, self.linear_x))
        w = max(-max_angular, min(max_angular, self.angular_z))
        out = Twist(v, w)
        return out, (out != self)

    def as_tuple(self) -> tuple[float, float]:
        return self.linear_x, self.angular_z

    @classmethod
    def from_ros(cls, msg: object) -> "Twist":
        """geometry_msgs/Twist → 내부 표현(던지지 않는다: NaN 도 그대로 담아 판정은 코어가 한다)."""
        return cls(float(msg.linear.x), float(msg.angular.z))  # type: ignore[attr-defined]


def _diag_covariance(var_x: float, var_y: float, var_yaw: float) -> tuple[float, ...]:
    """6×6 대각 공분산(ROS 순서 x, y, z, roll, pitch, yaw) 36개 값."""
    diag = (var_x, var_y, 1e-9, 1e-9, 1e-9, var_yaw)
    return tuple(diag[i // 6] if i % 7 == 0 else 0.0 for i in range(36))


POSE_COVARIANCE = _diag_covariance(1e-3, 1e-3, 1e-2)
TWIST_COVARIANCE = _diag_covariance(1e-2, 1e-2, 1e-2)


@dataclass(frozen=True)
class OdometryFrame:
    """/odom 한 건.

    `x, y, yaw, vx, wz` 는 바퀴 엔코더 적분값(로봇이 스스로 아는 자세)이고,
    `truth_*` 는 시뮬레이터 정답 자세다. 둘을 따로 두면 "통신 장애가 위치 추정을
    얼마나 틀어놓았는가"를 나중에 빼기만 하면 된다.
    """

    stamp: float
    x: float
    y: float
    yaw: float
    vx: float
    wz: float
    truth_x: float | None = None
    truth_y: float | None = None
    truth_yaw: float | None = None
    frame_id: str = "odom"
    child_frame_id: str = "base_link"
    pose_covariance: tuple[float, ...] = field(default=POSE_COVARIANCE)
    twist_covariance: tuple[float, ...] = field(default=TWIST_COVARIANCE)

    @property
    def position_error_m(self) -> float | None:
        """오도메트리 위치 오차(정답 대비) [m]. 정답이 없으면 None."""
        if self.truth_x is None or self.truth_y is None:
            return None
        return math.hypot(self.x - self.truth_x, self.y - self.truth_y)

    @property
    def yaw_error_rad(self) -> float | None:
        if self.truth_yaw is None:
            return None
        return _wrap_to_pi(self.yaw - self.truth_yaw)


@dataclass(frozen=True)
class LaserScanFrame:
    """/scan 한 건 — sensor_msgs/LaserScan 과 같은 필드 구성.

    빔 인덱스 0 이 `angle_min`(오른쪽), 마지막 빔이 `angle_max`(왼쪽)이며
    인덱스가 커질수록 반시계 방향이다(ROS REP-103 / sensor_msgs 규약).
    """

    stamp: float
    angle_min: float
    angle_max: float
    angle_increment: float
    ranges: tuple[float, ...]
    range_min: float = 0.05
    range_max: float = 5.0
    time_increment: float = 0.0
    scan_time: float = 0.0
    frame_id: str = "lidar_link"

    @property
    def beam_count(self) -> int:
        return len(self.ranges)

    def range_at(self, angle_rad: float) -> float:
        """지정 각도(로봇 정면 기준, 반시계 +)에 가장 가까운 빔의 거리 [m]."""
        if self.angle_increment == 0.0:
            return self.ranges[0] if self.ranges else self.range_max
        idx = int(round((angle_rad - self.angle_min) / self.angle_increment))
        return self.ranges[min(max(idx, 0), len(self.ranges) - 1)]

    @property
    def front_range(self) -> float:
        return self.range_at(0.0)

    @property
    def left_range(self) -> float:
        return self.range_at(self.angle_max)

    @property
    def right_range(self) -> float:
        return self.range_at(self.angle_min)


@dataclass(frozen=True)
class EstopFrame:
    """/estop_state 한 건."""

    stamp: float
    active: bool
    state: SafetyState
    reason: str = ""


# ────────────────────────────── 코어 상태머신 ──────────────────────────────
class ROS2BridgeCore:
    """rclpy 에 의존하지 않는 브리지 안전 코어.

    입력은 두 가지뿐이다.
        on_cmd_vel(cmd, now)  — 구독 콜백이 부르는 것과 같은 의미
        engage_estop / release_estop(now)
    그리고 매 제어 주기마다 `tick(now)` 가 "이번 주기에 실제로 인가할 명령"을 돌려준다.
    Watchdog 은 `now` 와 마지막 명령 수신 시각만 보므로, 시뮬레이션 시계를 넣으면
    그대로 결정론적 재현이 된다.

    상태 전이
        NOMINAL ──(timeout 초과)──▶ WATCHDOG_STOP ──(새 /cmd_vel)──▶ NOMINAL
        NOMINAL/WATCHDOG_STOP ──(estop true)──▶ ESTOP ──(estop false)──▶ NOMINAL
    """

    def __init__(self, config: BridgeConfig = BridgeConfig()) -> None:
        self.config = config
        self.stats = BridgeStats()
        self._state = SafetyState.NOMINAL
        self._last_cmd = Twist()
        self._last_cmd_t: float | None = (
            None  # None = 아직 명령을 받은 적 없음(Watchdog 미가동)
        )
        self._estop_reason = ""
        self._events: deque[SafetyEvent] = deque(maxlen=config.event_log_limit)

    # ── 조회 ───────────────────────────────────────────────────
    @property
    def state(self) -> SafetyState:
        return self._state

    @property
    def events(self) -> list[SafetyEvent]:
        return list(self._events)

    @property
    def last_cmd(self) -> Twist:
        return self._last_cmd

    @property
    def last_cmd_time(self) -> float | None:
        return self._last_cmd_t

    @property
    def estop_reason(self) -> str:
        return self._estop_reason

    def last_cmd_age(self, now: float) -> float | None:
        """마지막 명령 이후 경과 [s]. 명령을 받은 적이 없으면 None."""
        if self._last_cmd_t is None:
            return None
        return max(0.0, now - self._last_cmd_t)

    def is_driving_allowed(self) -> bool:
        return self._state is SafetyState.NOMINAL

    # ── 입력 ───────────────────────────────────────────────────
    def on_cmd_vel(self, cmd: Twist, now: float) -> Twist:
        """`/cmd_vel` 수신 1건 처리. 실제 인가할 명령(차단 시 영속도)을 돌려준다."""
        self.stats.cmd_vel_received += 1

        # (1) 비정상 값은 버리고 '마지막 수신 시각도 갱신하지 않는다'.
        #     NaN 이 계속 흐르는 상황에서 Watchdog 을 계속 리셋하면 로봇은 영원히
        #     마지막 정상 명령을 들고 달리게 된다 — 통신 장애 주입에서 가장 위험한 조합.
        if not cmd.is_finite():
            self.stats.cmd_vel_invalid += 1
            self._log(
                now,
                "cmd_vel_invalid",
                f"linear={cmd.linear_x!r} angular={cmd.angular_z!r}",
            )
            return Twist()

        # (2) E-Stop 중에는 어떤 명령도 구동으로 이어지지 않는다(수신은 기록만).
        if self._state is SafetyState.ESTOP:
            self.stats.cmd_vel_rejected += 1
            self._log(now, "cmd_vel_rejected_estop", f"cmd={cmd.as_tuple()}")
            return Twist()

        # (3) 브리지 단 상한으로 1차 포화 (기구 상한은 시뮬레이터가 한 번 더 건다)
        effective, clamped = cmd.saturated(
            self.config.max_linear_speed, self.config.max_angular_speed
        )
        if clamped:
            self.stats.cmd_vel_clamped += 1
            self._log(
                now, "cmd_vel_clamped", f"{cmd.as_tuple()} -> {effective.as_tuple()}"
            )

        self._last_cmd = effective
        self._last_cmd_t = now

        # (4) 새 유효 명령이 오면 Watchdog 정지에서 스스로 복귀한다.
        if self._state is SafetyState.WATCHDOG_STOP:
            self.stats.watchdog_recoveries += 1
            self._transition(
                SafetyState.NOMINAL,
                now,
                "watchdog_recovered",
                f"cmd={effective.as_tuple()}",
            )
        return effective

    def engage_estop(self, now: float, reason: str = "operator") -> None:
        """비상정지 인가. 이미 정지 상태여도 사유 로그는 남긴다."""
        if self._state is SafetyState.ESTOP:
            self._log(now, "estop_reiterated", reason)
            return
        self._estop_reason = reason
        self.stats.estop_engagements += 1
        self._transition(SafetyState.ESTOP, now, "estop_engaged", reason)

    def release_estop(self, now: float) -> None:
        """비상정지 해제. 해제 후 첫 구동은 새 `/cmd_vel` 이 와야 시작된다."""
        if self._state is not SafetyState.ESTOP:
            self._log(now, "estop_release_ignored", "not engaged")
            return
        self._estop_reason = ""
        self._last_cmd = Twist()
        self._last_cmd_t = None  # 옛 명령 재생 금지
        self.stats.estop_releases += 1
        self._transition(SafetyState.NOMINAL, now, "estop_released", "")

    # ── 주기 판정 ──────────────────────────────────────────────
    def tick(self, now: float) -> Twist:
        """이번 제어 주기에 인가할 명령을 판정한다(안전 필터의 최종 관문)."""
        if self._state is SafetyState.ESTOP:
            return Twist()

        age = self.last_cmd_age(now)
        if age is None:  # 아직 명령 없음: 서 있기만 한다
            return Twist()

        if age >= self.config.watchdog_timeout_s:
            if self._state is not SafetyState.WATCHDOG_STOP:
                self.stats.watchdog_trips += 1
                self._transition(
                    SafetyState.WATCHDOG_STOP,
                    now,
                    "watchdog_triggered",
                    f"no cmd_vel for {age:.3f}s >= {self.config.watchdog_timeout_s:.3f}s",
                )
            return Twist()

        # 정지 상태인데 아직 타임아웃 이내라면(경계값) 새 명령만이 복귀시킨다 — 그대로 정지 유지
        if self._state is SafetyState.WATCHDOG_STOP:
            return Twist()
        return self._last_cmd

    # ── 발행 카운터 ────────────────────────────────────────────
    def note_published(self, topic: str) -> None:
        """전송 계층이 실제로 내보낸 메시지를 집계한다(발행 성공 증적)."""
        if topic == "odom":
            self.stats.odom_published += 1
        elif topic == "scan":
            self.stats.scan_published += 1
        elif topic == "estop_state":
            self.stats.estop_state_published += 1
        else:
            raise KeyError(f"unknown topic: {topic}")

    # ── 내부 ───────────────────────────────────────────────────
    def _log(self, now: float, kind: str, detail: str = "") -> None:
        self._events.append(SafetyEvent(float(now), kind, self._state, detail))

    def _transition(
        self, new_state: SafetyState, now: float, kind: str, detail: str = ""
    ) -> None:
        self._state = new_state
        self._log(now, kind, detail)

    def status(self, now: float) -> dict[str, object]:
        """현재 안전 상태 스냅샷(로그·리포트용)."""
        age = self.last_cmd_age(now)
        return {
            "state": self._state.value,
            "driving_allowed": self.is_driving_allowed(),
            "last_cmd": list(self._last_cmd.as_tuple()),
            "last_cmd_age_s": None if age is None else round(age, 4),
            "watchdog_timeout_s": self.config.watchdog_timeout_s,
            "estop_reason": self._estop_reason,
            "stats": self.stats.as_dict(),
            "events": [e.as_dict() for e in self._events],
        }


# ────────────────────────────── 유틸 ──────────────────────────────
def _wrap_to_pi(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


# ────────────────────────────── 전송 계층 ──────────────────────────────
# SimBridgeRunner 는 전송 계층을 다음 다섯 메서드로만 본다(덕 타이핑).
#   poll_cmd_vel() -> Optional[Twist]        poll_estop() -> Optional[bool]
#   publish_odom(frame) / publish_scan(frame) / publish_estop_state(frame)
#   publish_ground_truth(frame)  — 설정이 켜진 경우에만 호출된다


class InMemoryTransport:
    """rclpy 없이 브리지를 굴리는 인메모리 전송 계층.

    들어오는 명령은 큐에 쌓고, 나가는 메시지는 리스트에 그대로 보관한다.
    ROS2 가 없는 컨테이너·CI 에서도 "무엇이 몇 Hz 로 나갔는가"를 검증할 수 있고,
    네트워크 지연·유실을 흉내 내고 싶으면 poll 단계만 손대면 된다(Day 4).
    """

    def __init__(self, max_record: int | None = None) -> None:
        self._cmd_vel_in: deque[Twist] = deque()
        self._estop_in: deque[bool] = deque()
        self.max_record = max_record
        self.odom: list[OdometryFrame] = []
        self.scan: list[LaserScanFrame] = []
        self.estop_state: list[EstopFrame] = []
        self.ground_truth: list[OdometryFrame] = []

    # 입력(데모 스크립트·테스트가 주입)
    def send_cmd_vel(self, cmd: Twist) -> None:
        self._cmd_vel_in.append(cmd)

    def send_estop(self, active: bool) -> None:
        self._estop_in.append(bool(active))

    def poll_cmd_vel(self) -> Twist | None:
        return self._cmd_vel_in.popleft() if self._cmd_vel_in else None

    def poll_estop(self) -> bool | None:
        return self._estop_in.popleft() if self._estop_in else None

    # 출력(브리지가 발행)
    def _record(self, bucket: list, frame: object) -> None:
        if self.max_record is not None and len(bucket) >= self.max_record:
            return
        bucket.append(frame)  # type: ignore[arg-type]

    def publish_odom(self, frame: OdometryFrame) -> None:
        self._record(self.odom, frame)

    def publish_scan(self, frame: LaserScanFrame) -> None:
        self._record(self.scan, frame)

    def publish_estop_state(self, frame: EstopFrame) -> None:
        self._record(self.estop_state, frame)

    def publish_ground_truth(self, frame: OdometryFrame) -> None:
        self._record(self.ground_truth, frame)


# ────────────────────────────── 시뮬 연동 루프 ──────────────────────────────
@dataclass(frozen=True)
class BridgeTickResult:
    """제어 주기 1회의 처리 결과."""

    t: float
    state: SafetyState
    command: Twist  # 안전 필터를 통과해 실제로 인가된 명령
    sample: "SimSample"  # 물리 1틱 계측값(정답 자세 + 엔코더 오도메트리)
    odom: OdometryFrame | None = None
    scan: LaserScanFrame | None = None


class SimBridgeRunner:
    """`HeadlessDiffDriveSim` 을 ROS2 노드처럼 굴리는 폐루프 러너.

    1 제어 주기 = 1 물리 틱이며, 매 틱마다
        입력 큐 비우기 → Watchdog/E-Stop 판정 → 시뮬레이터 명령 인가 → 물리 스텝
        → /odom·/scan·/estop_state 발행(발행 주기 도달 시)
    를 수행한다. ROS2 노드든 인메모리 테스트든 같은 러너를 쓰므로, "ROS2 로 돌렸을 때"와
    "테스트로 돌렸을 때"의 안전 거동이 갈라지지 않는다.
    """

    def __init__(
        self,
        sim: "HeadlessDiffDriveSim",
        transport: object,
        config: BridgeConfig = BridgeConfig(),
        core: ROS2BridgeCore | None = None,
    ) -> None:
        self.sim = sim
        self.transport = transport
        self.config = config
        self.core = core if core is not None else ROS2BridgeCore(config)
        self._periods = {
            "odom": 1.0 / config.odom_rate_hz,
            "scan": 1.0 / config.scan_rate_hz,
            "estop_state": 1.0 / config.estop_state_rate_hz,
        }
        self._next = {key: 0.0 for key in self._periods}
        self._last_estop_published: bool | None = None

    # ── 명령 주입(스크립트·테스트 편의) ─────────────────────────
    def send_cmd_vel(self, cmd: Twist) -> None:
        self.transport.send_cmd_vel(cmd)  # type: ignore[attr-defined]

    def send_estop(self, active: bool) -> None:
        self.transport.send_estop(active)  # type: ignore[attr-defined]

    # ── 1 제어 주기 ────────────────────────────────────────────
    def tick(self) -> BridgeTickResult:
        sim = self.sim
        now = sim.time

        # (1) 대기 중인 입력 반영 — ROS2 노드에서는 콜백이 코어를 직접 호출하므로 큐가 비어 있다
        while True:
            cmd = self.transport.poll_cmd_vel()  # type: ignore[attr-defined]
            if cmd is None:
                break
            self.core.on_cmd_vel(cmd, now)
        while True:
            active = self.transport.poll_estop()  # type: ignore[attr-defined]
            if active is None:
                break
            if active:
                self.core.engage_estop(now, "topic:/estop")
            else:
                self.core.release_estop(now)

        # (2) 안전 판정 → 물리 1틱
        command = self.core.tick(now)
        sim.set_cmd_vel(*command.as_tuple())
        sample = sim.step()
        t = sim.time

        # (3) 발행 (주기 도달 시)
        odom = self._publish_odom(t, sample)
        scan = self._publish_scan(t)
        self._publish_estop_state(t)
        return BridgeTickResult(
            t=t,
            state=self.core.state,
            command=command,
            sample=sample,
            odom=odom,
            scan=scan,
        )

    def run(
        self, duration: float, script: Sequence[tuple[float, str, object]] | None = None
    ) -> list[BridgeTickResult]:
        """`duration` 초만큼 굴린다.

        `script` 는 `(t, kind, value)` 목록이다 — kind 는 "cmd_vel"(Twist) 또는
        "estop"(bool). 시뮬레이션 시각이 t 에 도달한 틱의 시작에서 적용되므로,
        같은 스크립트는 항상 같은 시각에 같은 결과를 낸다.
        """
        events = sorted(script or [], key=lambda item: item[0])
        cursor = 0
        results: list[BridgeTickResult] = []
        ticks = max(1, int(round(duration / self.sim.control_period)))
        for _ in range(ticks):
            now = self.sim.time
            while cursor < len(events) and now + 1e-9 >= events[cursor][0]:
                _, kind, value = events[cursor]
                cursor += 1
                self._apply(kind, value)
            results.append(self.tick())
        return results

    def _apply(self, kind: str, value: object) -> None:
        if kind == "cmd_vel":
            assert isinstance(value, Twist)
            self.send_cmd_vel(value)
        elif kind == "estop":
            self.send_estop(bool(value))
        else:
            raise ValueError(f"알 수 없는 스크립트 동작: {kind!r}")

    # ── 발행기 ─────────────────────────────────────────────────
    def _due(self, key: str, t: float) -> bool:
        if t + 1e-9 < self._next[key]:
            return False
        period = self._periods[key]
        while self._next[key] <= t + 1e-9:
            self._next[key] += period
        return True

    def _odom_frame(self, t: float, sample: "SimSample") -> OdometryFrame:
        g = self.sim.geometry
        # 토픽 twist 는 바퀴 엔코더에서 역산한 값 (오도메트리 자세와 같은 출처)
        v = g.wheel_radius * (sample.wheel_left + sample.wheel_right) / 2.0
        w = g.wheel_radius * (sample.wheel_right - sample.wheel_left) / g.track_width
        return OdometryFrame(
            stamp=t,
            x=sample.odom_x,
            y=sample.odom_y,
            yaw=sample.odom_yaw,
            vx=v,
            wz=w,
            truth_x=sample.x,
            truth_y=sample.y,
            truth_yaw=sample.yaw,
        )

    def _publish_odom(self, t: float, sample: "SimSample") -> OdometryFrame | None:
        if not self._due("odom", t):
            return None
        frame = self._odom_frame(t, sample)
        self.transport.publish_odom(frame)  # type: ignore[attr-defined]
        self.core.note_published("odom")
        if self.config.publish_ground_truth:
            self.transport.publish_ground_truth(  # type: ignore[attr-defined]
                OdometryFrame(
                    stamp=t,
                    x=sample.x,
                    y=sample.y,
                    yaw=sample.yaw,
                    vx=sample.v,
                    wz=sample.w,
                    frame_id="map",
                )
            )
        return frame

    def _publish_scan(self, t: float) -> LaserScanFrame | None:
        if not self._due("scan", t):
            return None
        lidar = self.sim.lidar
        half = math.radians(lidar.fov_deg) / 2.0
        increment = (2.0 * half) / (lidar.beams - 1) if lidar.beams > 1 else 0.0
        frame = LaserScanFrame(
            stamp=t,
            angle_min=-half,
            angle_max=half,
            angle_increment=increment,
            ranges=tuple(float(r) for r in self.sim.get_scan()),
            range_min=lidar.min_range,
            range_max=lidar.max_range,
            scan_time=self._periods["scan"],
        )
        self.transport.publish_scan(frame)  # type: ignore[attr-defined]
        self.core.note_published("scan")
        return frame

    def _publish_estop_state(self, t: float) -> EstopFrame | None:
        active = self.core.state is SafetyState.ESTOP
        changed = active != self._last_estop_published
        if changed:
            self._next["estop_state"] = t + self._periods["estop_state"]
        elif not self._due("estop_state", t):
            return None
        frame = EstopFrame(
            stamp=t, active=active, state=self.core.state, reason=self.core.estop_reason
        )
        self.transport.publish_estop_state(frame)  # type: ignore[attr-defined]
        self.core.note_published("estop_state")
        self._last_estop_published = active
        return frame


# ────────────────────────────── rclpy 노드 래퍼 ──────────────────────────────
class ROS2UnavailableError(RuntimeError):
    """rclpy/ROS2 메시지 패키지가 없는 환경에서 ROS2 모드를 요청했을 때."""


try:  # ROS2 런타임이 있으면 실제 노드로 동작한다
    import rclpy
    from builtin_interfaces.msg import Time as TimeMsg
    from geometry_msgs.msg import Twist as TwistMsg
    from nav_msgs.msg import Odometry as OdometryMsg
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile
    from sensor_msgs.msg import LaserScan as LaserScanMsg
    from std_msgs.msg import Bool as BoolMsg

    ROS2_AVAILABLE = True
    ROS2_IMPORT_ERROR: str | None = None
    # E-Stop 상태는 늦게 접속한 노드도 마지막 값을 받아야 하므로 transient_local
    ESTOP_QOS = QoSProfile(
        depth=1,
        history=HistoryPolicy.KEEP_LAST,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )

    class ROS2BridgeNode(Node):  # type: ignore[misc]
        """`SimBridgeRunner` 를 rclpy 타이머로 돌리는 ROS2 노드.

        구독 : /cmd_vel (geometry_msgs/Twist), /estop (std_msgs/Bool)
        발행 : /odom, /scan, /estop_state (+ /ground_truth, 설정 시)

        메시지 스탬프는 시뮬레이션 시계를 쓴다(노드 기동 시 t=0). 같은 궤적을 다시
        비교하려면 소비 노드도 `use_sim_time` 을 켜고 같은 시계를 보게 해야 한다.
        """

        def __init__(
            self,
            sim: "HeadlessDiffDriveSim",
            config: BridgeConfig = BridgeConfig(),
            node_name: str = "robot_sim_bridge",
        ) -> None:
            super().__init__(node_name)
            self.config = config
            self.core = ROS2BridgeCore(config)
            self.pub_odom = self.create_publisher(OdometryMsg, "/odom", 10)
            self.pub_scan = self.create_publisher(LaserScanMsg, "/scan", 10)
            self.pub_estop_state = self.create_publisher(
                BoolMsg, "/estop_state", ESTOP_QOS
            )
            self.pub_ground_truth = (
                self.create_publisher(OdometryMsg, "/ground_truth", 10)
                if config.publish_ground_truth
                else None
            )
            self.runner = SimBridgeRunner(
                sim, RosTopicSink(self), config, core=self.core
            )
            self.create_subscription(TwistMsg, "/cmd_vel", self._on_cmd_vel, 10)
            self.create_subscription(BoolMsg, "/estop", self._on_estop, 10)
            self.timer = self.create_timer(sim.control_period, self._on_tick)
            self.get_logger().info(
                f"bridge up: watchdog={config.watchdog_timeout_s:.2f}s "
                f"odom={config.odom_rate_hz:.0f}Hz scan={config.scan_rate_hz:.0f}Hz "
                f"control={sim.control_period * 1000:.0f}ms"
            )

        # 입력은 토픽 콜백이 코어로 직접 넣는다(지연·유실 주입은 Day 4 프록시가 담당)
        def _on_cmd_vel(self, msg: object) -> None:
            self.core.on_cmd_vel(Twist.from_ros(msg), self.runner.sim.time)

        def _on_estop(self, msg: object) -> None:
            now = self.runner.sim.time
            if bool(msg.data):  # type: ignore[attr-defined]
                self.core.engage_estop(now, "topic:/estop")
            else:
                self.core.release_estop(now)

        def _on_tick(self) -> None:
            self.runner.tick()

    class RosTopicSink:
        """ROS2 토픽으로 발행만 하는 전송 계층. 입력은 노드 콜백이 코어로 직접 넣는다."""

        def __init__(self, node: "ROS2BridgeNode") -> None:
            self._node = node

        def poll_cmd_vel(self) -> Twist | None:
            return None

        def poll_estop(self) -> bool | None:
            return None

        def send_cmd_vel(self, cmd: Twist) -> None:
            raise NotImplementedError(
                "ROS2 모드에서는 /cmd_vel 구독이 명령을 공급합니다."
            )

        def send_estop(self, active: bool) -> None:
            raise NotImplementedError(
                "ROS2 모드에서는 /estop 구독이 E-Stop 을 공급합니다."
            )

        def publish_odom(self, frame: OdometryFrame) -> None:
            self._node.pub_odom.publish(to_ros_odom(frame))

        def publish_scan(self, frame: LaserScanFrame) -> None:
            self._node.pub_scan.publish(to_ros_scan(frame))

        def publish_estop_state(self, frame: EstopFrame) -> None:
            self._node.pub_estop_state.publish(to_ros_bool(frame))

        def publish_ground_truth(self, frame: OdometryFrame) -> None:
            if self._node.pub_ground_truth is not None:
                self._node.pub_ground_truth.publish(to_ros_odom(frame))

except (
    ImportError
) as exc:  # 헤드리스 컨테이너·CI: ROS2 없이도 코어·러너는 그대로 쓸 수 있다
    ROS2_AVAILABLE = False
    ROS2_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

    class ROS2BridgeNode:  # type: ignore[no-redef]  # pragma: no cover - ROS2 미설치 환경
        def __init__(self, *args: object, **kwargs: object) -> None:
            _require_ros2()


# ────────────────────────────── 메시지 변환(ROS2 설치 시에만 동작) ──────────────────────────────
def _require_ros2() -> None:
    if not ROS2_AVAILABLE:
        raise ROS2UnavailableError(
            "rclpy/ROS2 메시지 패키지가 없습니다. ROS2 Humble 컨테이너에서 실행하세요 "
            "(`docker compose -f docker/docker-compose.yml run --rm ros2-sim ...`). "
            f"import error: {ROS2_IMPORT_ERROR}"
        )


def _stamp_msg(t: float) -> "TimeMsg":
    _require_ros2()
    sec = int(math.floor(t))
    nanosec = int(round((t - sec) * 1e9))
    if nanosec >= 1_000_000_000:
        sec += 1
        nanosec -= 1_000_000_000
    return TimeMsg(sec=sec, nanosec=nanosec)


def to_ros_odom(frame: OdometryFrame) -> "OdometryMsg":
    _require_ros2()
    msg = OdometryMsg()
    msg.header.stamp = _stamp_msg(frame.stamp)
    msg.header.frame_id = frame.frame_id
    msg.child_frame_id = frame.child_frame_id
    msg.pose.pose.position.x = frame.x
    msg.pose.pose.position.y = frame.y
    msg.pose.pose.orientation.z = math.sin(frame.yaw / 2.0)
    msg.pose.pose.orientation.w = math.cos(frame.yaw / 2.0)
    msg.pose.covariance = list(frame.pose_covariance)
    msg.twist.twist.linear.x = frame.vx
    msg.twist.twist.angular.z = frame.wz
    msg.twist.covariance = list(frame.twist_covariance)
    return msg


def to_ros_scan(frame: LaserScanFrame) -> "LaserScanMsg":
    _require_ros2()
    msg = LaserScanMsg()
    msg.header.stamp = _stamp_msg(frame.stamp)
    msg.header.frame_id = frame.frame_id
    msg.angle_min = frame.angle_min
    msg.angle_max = frame.angle_max
    msg.angle_increment = frame.angle_increment
    msg.time_increment = frame.time_increment
    msg.scan_time = frame.scan_time
    msg.range_min = frame.range_min
    msg.range_max = frame.range_max
    msg.ranges = list(frame.ranges)
    return msg


def to_ros_bool(frame: EstopFrame) -> "BoolMsg":
    _require_ros2()
    return BoolMsg(data=frame.active)


def to_ros_twist(cmd: Twist) -> "TwistMsg":
    _require_ros2()
    msg = TwistMsg()
    msg.linear.x = cmd.linear_x
    msg.angular.z = cmd.angular_z
    return msg


# ── 역변환(ROS 메시지 → 내부 프레임) ──────────────────────────────
# Day 4 장애 주입 프록시는 토픽을 가로채 값을 망가뜨린 뒤 다시 발행해야 하므로,
# 정방향(to_ros_*)의 반대 경로가 필요하다. 아래 함수들은 rclpy 타입을 참조하지 않고
# 속성만 읽으므로(덕 타이핑) ROS2 가 없는 환경에서도 스텁 메시지로 검증할 수 있다.


def _stamp_to_float(stamp: object) -> float:
    return float(stamp.sec) + float(stamp.nanosec) * 1e-9  # type: ignore[attr-defined]


def from_ros_odom(msg: object) -> OdometryFrame:
    """nav_msgs/Odometry → `OdometryFrame` (roll·pitch = 0 가정의 평면 요).

    정답 자세(truth_*)는 ROS 메시지에 없는 정보라 채우지 않는다. 그래서 프록시를 거친
    /odom 은 위치 추정값만 가지며, 드리프트 측정은 시뮬레이터 쪽 정답과 비교해 얻는다.
    """
    q = msg.pose.pose.orientation  # type: ignore[attr-defined]
    p = msg.pose.pose.position  # type: ignore[attr-defined]
    tw = msg.twist.twist  # type: ignore[attr-defined]
    yaw = _wrap_to_pi(2.0 * math.atan2(float(q.z), float(q.w)))
    return OdometryFrame(
        stamp=_stamp_to_float(msg.header.stamp),  # type: ignore[attr-defined]
        x=float(p.x),
        y=float(p.y),
        yaw=yaw,
        vx=float(tw.linear.x),
        wz=float(tw.angular.z),
        frame_id=str(getattr(msg.header, "frame_id", "odom")),  # type: ignore[attr-defined]
        child_frame_id=str(getattr(msg, "child_frame_id", "base_link")),
    )


def from_ros_scan(msg: object) -> LaserScanFrame:
    """/sensor_msgs/LaserScan → `LaserScanFrame`."""
    return LaserScanFrame(
        stamp=_stamp_to_float(msg.header.stamp),  # type: ignore[attr-defined]
        angle_min=float(msg.angle_min),  # type: ignore[attr-defined]
        angle_max=float(msg.angle_max),  # type: ignore[attr-defined]
        angle_increment=float(msg.angle_increment),  # type: ignore[attr-defined]
        ranges=tuple(float(r) for r in msg.ranges),  # type: ignore[attr-defined]
        range_min=float(msg.range_min),  # type: ignore[attr-defined]
        range_max=float(msg.range_max),  # type: ignore[attr-defined]
        time_increment=float(getattr(msg, "time_increment", 0.0)),
        scan_time=float(getattr(msg, "scan_time", 0.0)),
        frame_id=str(getattr(msg.header, "frame_id", "lidar_link")),  # type: ignore[attr-defined]
    )


def run_node(
    sim: "HeadlessDiffDriveSim",
    config: BridgeConfig = BridgeConfig(),
    node_name: str = "robot_sim_bridge",
) -> None:
    """ROS2 노드를 띄우고 Ctrl-C 까지 spin 한다."""
    _require_ros2()
    rclpy.init()
    node = ROS2BridgeNode(sim, config, node_name)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:  # pragma: no cover - 대화형 종료
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


# ────────────────────────────── 데모 시나리오 ──────────────────────────────
DEMOS = ("drive", "watchdog", "estop", "scan")


def _hold_cmd(
    t0: float, t1: float, cmd: Twist, period: float
) -> list[tuple[float, str, object]]:
    """t0 ~ t1 구간 동안 period 마다 같은 명령을 다시 보내는 스크립트(하트비트)."""
    script: list[tuple[float, str, object]] = []
    t = t0
    while t < t1 - 1e-9:
        script.append((round(t, 4), "cmd_vel", cmd))
        t += period
    return script


def build_script(
    demo: str, *, duration: float, linear: float, angular: float, cmd_period: float
) -> list[tuple[float, str, object]]:
    """데모 이름 → (시각, 동작, 값) 스크립트.

    watchdog : 전진 명령을 끊고 Watchdog 자동 정지 → 새 명령으로 복귀
    estop    : E-Stop 인가 중에도 명령을 계속 보내 차단을 증명 → 해제 후 새 명령으로만 재출발
    """
    if demo == "drive":
        return _hold_cmd(0.0, duration, Twist(linear, angular), cmd_period)

    if demo == "watchdog":
        cut = duration * 0.25
        resume = duration * 0.75
        script = _hold_cmd(0.0, cut, Twist(linear, 0.0), cmd_period)
        script += _hold_cmd(resume, duration, Twist(linear * 0.5, 0.0), cmd_period)
        return script

    if demo == "estop":
        engage = duration * 0.25
        release = duration * 0.55
        resume = duration * 0.65
        script = _hold_cmd(0.0, engage, Twist(linear, 0.0), cmd_period)
        script.append((round(engage, 4), "estop", True))
        script += _hold_cmd(
            engage, release, Twist(linear, 0.0), cmd_period
        )  # 차단되는 명령
        script.append((round(release, 4), "estop", False))
        script += _hold_cmd(resume, duration, Twist(linear, 0.0), cmd_period)
        return script

    if demo == "scan":
        return []

    raise ValueError(f"알 수 없는 데모: {demo!r} (가능: {', '.join(DEMOS)})")


# ────────────────────────────── 요약·리포트 ──────────────────────────────
_STATE_CHANGE_KINDS = {
    "watchdog_triggered",
    "watchdog_recovered",
    "estop_engaged",
    "estop_released",
}


def safety_response(
    results: Sequence[BridgeTickResult],
    trigger_t: float,
    position_tol: float = 0.002,
    hold_ticks: int = 12,
) -> dict[str, object]:
    """안전정지 트리거 시각 이후의 반응을 계산한다.

    속도 순간값으로 정지를 판정하지는 않는다. 실제 프레임은 구동을 끊은 뒤에도
    캐스터를 축으로 한 본체 끄덕임(진동) 때문에 `v` 가 ±0.1 m/s 로 흔들리므로,
    '위치 변화가 0.24 s 동안 2 mm 이내로 잡힌 첫 시각'을 실제 정지로 본다.

    반환값
        command_zero_latency_s : 트리거 → 명령이 (0,0) 으로 바뀐 시각 (브리지 반응)
        full_stop_latency_s    : 트리거 → 본체가 자리적으로 멈춘 시각 (물리 정지)
        stop_distance_m        : 트리거 자세에서 정지까지 넘어간 최대 거리(오버슈트)
    """
    if not results:
        return {}
    start = next((i for i, r in enumerate(results) if r.t >= trigger_t - 1e-9), None)
    if start is None:
        return {}

    zero_idx = next(
        (i for i in range(start, len(results)) if results[i].command.is_zero), None
    )
    settled = len(results) - 1
    for i in range(start, len(results)):
        window = results[i : i + hold_ticks]
        if len(window) < 2:
            break
        xs = [r.sample.x for r in window]
        ys = [r.sample.y for r in window]
        if (max(xs) - min(xs)) <= position_tol and (max(ys) - min(ys)) <= position_tol:
            settled = i
            break

    p0 = results[start].sample
    peak = max(
        math.hypot(r.sample.x - p0.x, r.sample.y - p0.y)
        for r in results[start : min(settled + hold_ticks, len(results))]
    )
    end = results[settled].sample
    return {
        "trigger_t": round(trigger_t, 3),
        "speed_at_trigger_mps": round(abs(p0.v), 3),
        "command_zero_latency_s": (
            None if zero_idx is None else round(results[zero_idx].t - trigger_t, 3)
        ),
        "full_stop_latency_s": round(end.t - trigger_t, 3),
        "stop_distance_m": round(peak, 4),
        "settled_displacement_m": round(math.hypot(end.x - p0.x, end.y - p0.y), 4),
    }


def summarize(
    runner: SimBridgeRunner, results: Sequence[BridgeTickResult], demo: str
) -> dict[str, object]:
    """실행 1회를 지표 dict 로 정리한다(JSON/리포트 공용)."""
    if not results:
        return {}
    core = runner.core
    samples = [r.sample for r in results]
    distance = sum(
        math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(samples, samples[1:])
    )
    first, last = samples[0], samples[-1]
    odom_errors = [math.hypot(s.odom_x - s.x, s.odom_y - s.y) for s in samples]
    yaw_errors = [abs(_wrap_to_pi(s.odom_yaw - s.yaw)) for s in samples]

    sequence = [SafetyState.NOMINAL.value]
    for event in core.events:
        if event.kind in _STATE_CHANGE_KINDS:
            sequence.append(event.state.value)

    sim_time = results[-1].t
    safety: dict[str, object] | None = None
    for kind in ("watchdog_triggered", "estop_engaged"):
        trigger = next((e for e in core.events if e.kind == kind), None)
        if trigger is not None:
            safety = safety_response(results, trigger.t)
            safety["cause"] = kind
            break

    return {
        "demo": demo,
        "ticks": len(results),
        "sim_time_s": round(sim_time, 3),
        "final_state": core.state.value,
        "state_sequence": sequence,
        "distance_m": round(distance, 4),
        "displacement_m": round(math.hypot(last.x - first.x, last.y - first.y), 4),
        "odom_error_m": round(odom_errors[-1], 4),
        "odom_error_max_m": round(max(odom_errors), 4),
        "yaw_error_deg_max": round(math.degrees(max(yaw_errors)), 3),
        "published": {
            "odom": core.stats.odom_published,
            "scan": core.stats.scan_published,
            "estop_state": core.stats.estop_state_published,
        },
        "rates_hz": {
            key: round(count / sim_time, 2) if sim_time > 0 else 0.0
            for key, count in (
                ("odom", core.stats.odom_published),
                ("scan", core.stats.scan_published),
                ("estop_state", core.stats.estop_state_published),
            )
        },
        "watchdog_timeout_s": runner.config.watchdog_timeout_s,
        "safety": safety,
        "stats": core.stats.as_dict(),
        "events": [e.as_dict() for e in core.events],
    }


def print_report(summary: dict[str, object]) -> None:
    sequence = " → ".join(summary["state_sequence"])  # type: ignore[arg-type]
    print(
        f"[{summary['demo']}] {summary['ticks']} ticks · {summary['sim_time_s']} s · "
        f"final={summary['final_state']} ({sequence})"
    )
    print(
        f"  motion : distance={summary['distance_m']:.3f} m  "
        f"displacement={summary['displacement_m']:.3f} m  "
        f"odom_err={summary['odom_error_m']:.3f} m (max {summary['odom_error_max_m']:.3f})"
    )
    pub, rates = summary["published"], summary["rates_hz"]
    print(
        f"  topics : odom={pub['odom']} ({rates['odom']:.1f} Hz)  "  # type: ignore[index]
        f"scan={pub['scan']} ({rates['scan']:.1f} Hz)  "  # type: ignore[index]
        f"estop_state={pub['estop_state']} ({rates['estop_state']:.2f} Hz)  "  # type: ignore[index]
        f"watchdog={summary['watchdog_timeout_s']:.2f} s"
    )
    safety = summary.get("safety")
    if safety:
        zero = safety.get("command_zero_latency_s")
        zero_txt = "-" if zero is None else f"{zero:.2f}s"
        print(
            f"  safety : {safety['cause']} @ t={safety['trigger_t']:.2f}s "
            f"(v={safety['speed_at_trigger_mps']:.2f} m/s) → cmd 0 in {zero_txt}, "
            f"settled +{safety['full_stop_latency_s']:.2f}s / {safety['stop_distance_m'] * 1000:.1f} mm overshoot"
        )
    for event in summary["events"]:  # type: ignore[union-attr]
        print(
            f"    · t={event['t']:>5.2f} {event['kind']:<22} [{event['state']}] {event['detail']}"
        )


def write_csv(results: Sequence[BridgeTickResult], path: Path | str) -> Path:
    """틱 단위 계측값을 CSV 로 남긴다(궤적 비교·플롯용)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "t",
        "state",
        "cmd_v",
        "cmd_w",
        "v",
        "w",
        "x",
        "y",
        "yaw",
        "odom_x",
        "odom_y",
        "odom_yaw",
        "odom_error_m",
    ]
    with path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for r in results:
            s = r.sample
            writer.writerow(
                {
                    "t": round(r.t, 4),
                    "state": r.state.value,
                    "cmd_v": round(r.command.linear_x, 4),
                    "cmd_w": round(r.command.angular_z, 4),
                    "v": round(s.v, 4),
                    "w": round(s.w, 4),
                    "x": round(s.x, 4),
                    "y": round(s.y, 4),
                    "yaw": round(s.yaw, 4),
                    "odom_x": round(s.odom_x, 4),
                    "odom_y": round(s.odom_y, 4),
                    "odom_yaw": round(s.odom_yaw, 4),
                    "odom_error_m": round(
                        math.hypot(s.odom_x - s.x, s.odom_y - s.y), 4
                    ),
                }
            )
    return path


# ────────────────────────────── CLI ──────────────────────────────
def _load_sim_classes() -> tuple[type, type]:
    """MuJoCo 의존 클래스는 CLI 진입 시점에만 가져온다(코어는 stdlib 만 쓴다)."""
    try:
        from .mujoco_sim import HeadlessDiffDriveSim, LidarConfig
    except ImportError:  # `python3 sim/ros2_bridge.py` 직접 실행
        from mujoco_sim import HeadlessDiffDriveSim, LidarConfig  # type: ignore[no-redef]
    return HeadlessDiffDriveSim, LidarConfig


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MuJoCo 차동구동 시뮬레이터 ↔ ROS2 브리지"
    )
    parser.add_argument("--mode", choices=("headless", "ros2"), default="headless")
    parser.add_argument("--demo", choices=DEMOS, default="drive")
    parser.add_argument(
        "--duration", type=float, default=4.0, help="[s] 시뮬레이션 시간"
    )
    parser.add_argument("--linear", type=float, default=0.3, help="[m/s] 데모 선속도")
    parser.add_argument(
        "--angular", type=float, default=0.0, help="[rad/s] 데모 각속도"
    )
    parser.add_argument(
        "--cmd-period", type=float, default=0.1, help="[s] /cmd_vel 재전송 주기"
    )
    parser.add_argument("--watchdog-timeout", type=float, default=0.5, help="[s]")
    parser.add_argument(
        "--max-linear", type=float, default=0.5, help="[m/s] 브리지 명령 상한"
    )
    parser.add_argument(
        "--max-angular", type=float, default=2.0, help="[rad/s] 브리지 명령 상한"
    )
    parser.add_argument("--odom-rate", type=float, default=50.0, help="[Hz]")
    parser.add_argument("--scan-rate", type=float, default=10.0, help="[Hz]")
    parser.add_argument(
        "--ground-truth", action="store_true", help="/ground_truth 토픽도 발행"
    )
    parser.add_argument("--beams", type=int, default=181)
    parser.add_argument("--control-period", type=float, default=0.02)
    parser.add_argument("--model", default=None)
    parser.add_argument("--node-name", default="robot_sim_bridge")
    parser.add_argument("--csv", default=None, help="틱 단위 CSV 저장 경로")
    parser.add_argument("--json", action="store_true", help="요약을 JSON 으로 출력")
    args = parser.parse_args(argv)

    HeadlessDiffDriveSim, LidarConfig = _load_sim_classes()
    config = BridgeConfig(
        watchdog_timeout_s=args.watchdog_timeout,
        max_linear_speed=args.max_linear,
        max_angular_speed=args.max_angular,
        odom_rate_hz=args.odom_rate,
        scan_rate_hz=args.scan_rate,
        publish_ground_truth=args.ground_truth,
    )
    sim = HeadlessDiffDriveSim(
        args.model,
        control_period=args.control_period,
        lidar=LidarConfig(beams=args.beams),
    )

    if args.mode == "ros2":
        if not ROS2_AVAILABLE:
            print(f"ROS2 모드를 쓸 수 없습니다 — {ROS2_IMPORT_ERROR}")
            print(
                "힌트: docker compose -f docker/docker-compose.yml run --rm ros2-sim bash"
            )
            return 2
        print(f"ROS2 브리지 노드 기동: {args.node_name} (Ctrl-C 로 종료)")
        run_node(sim, config, args.node_name)
        return 0

    transport = InMemoryTransport()
    runner = SimBridgeRunner(sim, transport, config)

    if args.demo == "scan":
        runner.run(sim.control_period)
        frame = transport.scan[-1]
        print(
            f"scan  : {frame.beam_count} beams · angle "
            f"[{math.degrees(frame.angle_min):+.1f}, {math.degrees(frame.angle_max):+.1f}]° · "
            f"inc={math.degrees(frame.angle_increment):.3f}°"
        )
        print(
            f"        min={min(frame.ranges):.3f} m  front={frame.front_range:.3f} m  "
            f"left={frame.left_range:.3f} m  right={frame.right_range:.3f} m"
        )
        print("        first 8:", [round(r, 3) for r in frame.ranges[:8]])
        return 0

    script = build_script(
        args.demo,
        duration=args.duration,
        linear=args.linear,
        angular=args.angular,
        cmd_period=args.cmd_period,
    )
    results = runner.run(args.duration, script)
    summary = summarize(runner, results, args.demo)

    if args.csv:
        print(f"csv   : {write_csv(results, args.csv)}")
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print_report(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
