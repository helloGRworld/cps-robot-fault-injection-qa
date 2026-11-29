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

import math
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Deque, Dict, List, Optional, Sequence, Tuple

# ────────────────────────────── 상태 정의 ──────────────────────────────
class SafetyState(str, Enum):
    """구동 허용 여부를 결정하는 브리지 안전 상태."""

    NOMINAL = "NOMINAL"              # 정상: 최신 /cmd_vel 추종
    WATCHDOG_STOP = "WATCHDOG_STOP"  # 명령 두절: 자동 정지(새 명령 수신 시 복귀)
    ESTOP = "ESTOP"                  # 비상정지: 해제 전까지 모든 구동 명령 차단


@dataclass(frozen=True)
class SafetyEvent:
    """안전 상태 전이 1건 (증적 로그 한 줄)."""

    t: float
    kind: str
    state: SafetyState
    detail: str = ""

    def as_dict(self) -> Dict[str, object]:
        return {"t": round(self.t, 4), "kind": self.kind, "state": self.state.value, "detail": self.detail}


@dataclass(frozen=True)
class BridgeConfig:
    """브리지 동작 파라미터(모두 시뮬레이션 시계 기준)."""

    watchdog_timeout_s: float = 0.5   # 마지막 /cmd_vel 이후 이 시간을 넘기면 자동 정지
    max_linear_speed: float = 0.5     # [m/s] 브리지 단에서의 명령 상한(기구 상한 이전 1차 방어)
    max_angular_speed: float = 2.0    # [rad/s]
    odom_rate_hz: float = 50.0        # /odom 발행 주기 (제어 주기와 같으면 매 틱)
    scan_rate_hz: float = 10.0        # /scan 발행 주기
    estop_state_rate_hz: float = 2.0  # /estop_state 하트비트 주기
    publish_ground_truth: bool = False  # /ground_truth 토픽 발행 여부(지표 비교용)
    event_log_limit: int = 512        # 보관하는 안전 이벤트 최대 개수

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
    cmd_vel_rejected: int = 0      # E-Stop 중 수신분
    cmd_vel_invalid: int = 0       # NaN/Inf 등 비정상 수신분
    cmd_vel_clamped: int = 0       # 상한 포화 수신분
    watchdog_trips: int = 0
    watchdog_recoveries: int = 0
    estop_engagements: int = 0
    estop_releases: int = 0
    odom_published: int = 0
    scan_published: int = 0
    estop_state_published: int = 0

    def as_dict(self) -> Dict[str, int]:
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

    def saturated(self, max_linear: float, max_angular: float) -> Tuple["Twist", bool]:
        """상한으로 포화한 명령과 '값이 바뀌었는지' 여부를 돌려준다."""
        v = max(-max_linear, min(max_linear, self.linear_x))
        w = max(-max_angular, min(max_angular, self.angular_z))
        out = Twist(v, w)
        return out, (out != self)

    def as_tuple(self) -> Tuple[float, float]:
        return self.linear_x, self.angular_z

    @classmethod
    def from_ros(cls, msg: object) -> "Twist":
        """geometry_msgs/Twist → 내부 표현(던지지 않는다: NaN 도 그대로 담아 판정은 코어가 한다)."""
        return cls(float(msg.linear.x), float(msg.angular.z))  # type: ignore[attr-defined]


def _diag_covariance(var_x: float, var_y: float, var_yaw: float) -> Tuple[float, ...]:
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
    truth_x: Optional[float] = None
    truth_y: Optional[float] = None
    truth_yaw: Optional[float] = None
    frame_id: str = "odom"
    child_frame_id: str = "base_link"
    pose_covariance: Tuple[float, ...] = field(default=POSE_COVARIANCE)
    twist_covariance: Tuple[float, ...] = field(default=TWIST_COVARIANCE)

    @property
    def position_error_m(self) -> Optional[float]:
        """오도메트리 위치 오차(정답 대비) [m]. 정답이 없으면 None."""
        if self.truth_x is None or self.truth_y is None:
            return None
        return math.hypot(self.x - self.truth_x, self.y - self.truth_y)

    @property
    def yaw_error_rad(self) -> Optional[float]:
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
    ranges: Tuple[float, ...]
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
        self._last_cmd_t: Optional[float] = None   # None = 아직 명령을 받은 적 없음(Watchdog 미가동)
        self._estop_reason = ""
        self._events: Deque[SafetyEvent] = deque(maxlen=config.event_log_limit)

    # ── 조회 ───────────────────────────────────────────────────
    @property
    def state(self) -> SafetyState:
        return self._state

    @property
    def events(self) -> List[SafetyEvent]:
        return list(self._events)

    @property
    def last_cmd(self) -> Twist:
        return self._last_cmd

    @property
    def last_cmd_time(self) -> Optional[float]:
        return self._last_cmd_t

    def last_cmd_age(self, now: float) -> Optional[float]:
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
            self._log(now, "cmd_vel_invalid", f"linear={cmd.linear_x!r} angular={cmd.angular_z!r}")
            return Twist()

        # (2) E-Stop 중에는 어떤 명령도 구동으로 이어지지 않는다(수신은 기록만).
        if self._state is SafetyState.ESTOP:
            self.stats.cmd_vel_rejected += 1
            self._log(now, "cmd_vel_rejected_estop", f"cmd={cmd.as_tuple()}")
            return Twist()

        # (3) 브리지 단 상한으로 1차 포화 (기구 상한은 시뮬레이터가 한 번 더 건다)
        effective, clamped = cmd.saturated(self.config.max_linear_speed, self.config.max_angular_speed)
        if clamped:
            self.stats.cmd_vel_clamped += 1
            self._log(now, "cmd_vel_clamped", f"{cmd.as_tuple()} -> {effective.as_tuple()}")

        self._last_cmd = effective
        self._last_cmd_t = now

        # (4) 새 유효 명령이 오면 Watchdog 정지에서 스스로 복귀한다.
        if self._state is SafetyState.WATCHDOG_STOP:
            self.stats.watchdog_recoveries += 1
            self._transition(SafetyState.NOMINAL, now, "watchdog_recovered", f"cmd={effective.as_tuple()}")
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
        if age is None:                     # 아직 명령 없음: 서 있기만 한다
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

    def _transition(self, new_state: SafetyState, now: float, kind: str, detail: str = "") -> None:
        self._state = new_state
        self._log(now, kind, detail)

    def status(self, now: float) -> Dict[str, object]:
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
