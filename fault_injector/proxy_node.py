"""통신·센서 장애 주입 프록시 — 지연 · 지터 · 유실 · 잡음 (Day 4) + 시간 의존 프로파일 (Day 5).

로봇 코드는 한 줄도 고치지 않는다. 대신 **로봇과 제어기 사이의 토픽 경로**에 끼어들어
패킷을 늦추고, 버리고, 망가뜨린다. README 의 원칙 ②("주입기는 ③을 고치지 않는다")를
그대로 구현한 계층이며, 주입 결과가 실기 성능으로 이어지려면 이 분리가 지켜져야 한다.

## 두 개의 경로, 하나의 주입기

| 경로 | 클래스 | 쓰임 |
|---|---|---|
| 인메모리(전송 shim) | `FaultInjectingTransport` — Day 3 `InMemoryTransport` 를 감싼다 | 헤드리스 CI · pytest · CLI 데모 |
| ROS2(rclpy tap) | `FaultProxyNode` — 토픽을 구독해 재발행하는 중간 노드 | 실제 ROS2 스택·Robot Framework 시나리오 |

두 경로는 같은 `FaultInjector` 를 쓴다. 그래서 "CI 에서 통과한 유실률이 컨테이너의 ROS2
실행에서도 같은 확률로 재현되는가"를 같은 시드로 확인할 수 있다.

    제어기 ──/cmd_vel──▶ [프록시: 지연·지터·유실·명령잡음] ──▶ 브리지 ──▶ 시뮬레이터
    제어기 ◀──/odom_faulty── [프록시: 유실·위치잡음] ◀──/odom── 브리지
    제어기 ◀──/scan_faulty── [프록시: 유실·거리잡음] ◀──/scan── 브리지

## 설계 포인트

· **결정론은 스트림 분리에서 나온다.** 채널(cmd_vel/odom/scan) × 목적(drop/delay/noise) 마다
  `random.Random(f"{seed}:{channel}:{purpose}")` 로 독립 스트림을 만든다. 그래서 지연 파라미터를
  0 에서 0.2 s 로 바꿔도 잡음 실현값은 그대로다. 하나의 RNG 로 다 뽑으면 파라미터 하나만
  바꿔도 이후 모든 난수가 밀려 "왜 결과가 달라졌는지" 추적이 불가능해진다.
· **지연은 왜곡이 아니라 이동이다.** 프레임의 `stamp` 는 송신 시각 그대로 두고 도착 시각만
  늦춘다. 소비자는 `(수신 시각 − stamp)` 로 지연을 측정할 수 있고, 지연을 주입했다고 해서
  오도메트리 값이 변하지는 않는다.
· **도착은 제어 주기 격자로 양자화된다.** 20 ms 제어 루프에서 3 ms 지연은 다음 틱에 도착한다.
  이 사실을 숨기지 않고 지표에 드러낸다(`delay_ms` 는 설정값이 아니라 실제 큐 체류 시간).
· **안전 채널은 구조적으로 무손실.** `/estop`·`/estop_state` 는 프로파일과 무관하게 지연·유실·
  잡음 없이 통과한다(`allow_safety_faults=True` 로만 예외). 주입기 버그 하나로 비상정지가
  사라지는 사고를 만들지 않기 위한 가드레일이다.
· **Watchdog 이 보는 것은 "나이"가 아니라 "간격"이다.** 일정한 지연은 명령 간격을 그대로 두므로
  Watchdog 을 울리지 않는다 — 대신 로봇이 늦은 명령을 계속 따르게 된다. 지터·유실만이 간격을
  벌려 안전정지를 부른다. 이 차이가 Day 4 의 핵심 검증 결과다(`--demo latency` vs `--demo jitter`).

## Day 5 — 시간 의존 프로파일 (`fault_injector/profiles.py`)

이 파일은 `FaultProfile` 계약(=`delay_s`/`should_drop`/`corrupt`)과 코어·전송·ROS2 경로를
소유하고, **시간 위에서 모양을 갖는 장애**(핸드오버 스파이크 · RF 간섭 버스트 · 센서
드리프트)는 `profiles.py` 가 구현한다. `_profile_from_args()` 가 그 둘을 연결하는 한 곳이며,
헤드리스 데모와 ROS2 노드가 같은 함수를 쓴다(CLI 로 맞춘 수치가 컨테이너에서도 같다).

    --demo handover  # 끊겼다 붙는 동안 도착이 멈추고, 재결합 순간 몰려 온다  → 링크는 살아 있는데 오탐 정지
    --demo burst     # 짧은 간섭 구간에 연속 유실 → 같은 유실률의 균일 유실보다 위험하다
    --demo drift     # 프레임 시각에 비례하는 바이어스 → 물리는 그대로고 위치 추정만 틀어진다

이 세 데모가 쓰는 지표는 Day 4 에서 이미 계측한 것들이다(`arrival_gap_ms` = Watchdog 이
보는 값, `trips` = 안전정지 횟수, `odom_noise` = 정상 대비 오차). Day 5 에 추가한 것은
`ChannelStats.max_drop_streak`(버스트의 연속 길이) 과 `max_batch`(재결합 직후 몰려 온
프레임 수) 다 — 버스트 위험은 유실률이 아니라 연속 길이로 결정되기 때문이다.

## 사용 예 (헤드리스)

    python3 -m fault_injector.proxy_node --demo baseline
    python3 -m fault_injector.proxy_node --demo latency --latency-ms 400
    python3 -m fault_injector.proxy_node --demo jitter --jitter-ms 350 --json
    python3 -m fault_injector.proxy_node --demo drop --drop-rate 0.2
    python3 -m fault_injector.proxy_node --demo noise --odom-noise-mm 30 --scan-noise-mm 50
    python3 -m fault_injector.proxy_node --demo sweep          # 유실률 → Watchdog 트리거 전이표
    python3 -m fault_injector.proxy_node --demo handover        # Day 5: 핸드오버 스파이크
    python3 -m fault_injector.proxy_node --demo burst --json    # Day 5: RF 간섭 버스트 유실
    python3 -m fault_injector.proxy_node --demo drift --drift-mmps 30   # Day 5: 센서 드리프트

## 사용 예 (ROS2)

    # 다른 터미널에서 브리지가 /cmd_vel 을 구독하고 /odom·/scan 을 발행하는 상태에서
    python3 -m fault_injector.proxy_node --mode ros2 --latency-ms 200 --drop-rate 0.05
    # → /cmd_vel_in 을 /cmd_vel 로, /odom 을 /odom_faulty 로, /scan 을 /scan_faulty 로 중계
"""

from __future__ import annotations

import heapq
import json
import math
import random
import statistics
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Protocol, Sequence

from sim.ros2_bridge import (  # stdlib 만 쓰는 모듈 — rclpy·MuJoCo 없이 임포트된다
    ROS2_AVAILABLE,
    ROS2_IMPORT_ERROR,
    BridgeConfig,
    BridgeTickResult,
    EstopFrame,
    InMemoryTransport,
    LaserScanFrame,
    OdometryFrame,
    SimBridgeRunner,
    Twist,
    _require_ros2,
    _wrap_to_pi,
    from_ros_odom,
    from_ros_scan,
    summarize,
    to_ros_odom,
    to_ros_scan,
    to_ros_twist,
)
from .profiles import (  # 시간 의존 프로파일(Day 5) — 이 모듈은 코어만 소유한다
    BurstLossProfile,
    HandoverSpikeProfile,
    LayeredProfile,
    SensorDriftProfile,
    describe_profile,
    layered,
)

_EPS = 1e-9

# ────────────────────────────── 채널 정의 ──────────────────────────────
FAULTABLE_CHANNELS: tuple[str, ...] = ("cmd_vel", "odom", "scan")
"""장애가 주입되는 데이터 채널. 명령(상향)과 텔레메트리(하향)를 구분해 설정한다."""

SAFETY_CHANNELS: tuple[str, ...] = ("estop", "estop_state")
"""안전 채널. 기본값에서는 프로파일과 무관하게 지연·유실·잡음 없이 통과한다."""

ALL_CHANNELS: tuple[str, ...] = FAULTABLE_CHANNELS + SAFETY_CHANNELS


# ────────────────────────────── 설정 ──────────────────────────────
@dataclass(frozen=True)
class LinkFault:
    """링크 계층 장애 3종 — 채널 하나에 걸리는 값."""

    latency_s: float = 0.0  # 고정 전송 지연 [s]
    jitter_s: float = 0.0  # 지연 흔들림 ±[s] (균등분포, 0 미만으로는 내려가지 않음)
    drop_rate: float = 0.0  # 패킷 유실 확률 [0, 1]

    def __post_init__(self) -> None:
        if self.latency_s < 0.0:
            raise ValueError(f"latency_s 는 0 이상이어야 합니다: {self.latency_s}")
        if self.jitter_s < 0.0:
            raise ValueError(f"jitter_s 는 0 이상이어야 합니다: {self.jitter_s}")
        if not 0.0 <= self.drop_rate <= 1.0:
            raise ValueError(f"drop_rate 는 0~1 이어야 합니다: {self.drop_rate}")

    @property
    def is_clean(self) -> bool:
        return self.latency_s == 0.0 and self.jitter_s == 0.0 and self.drop_rate == 0.0

    def as_dict(self) -> dict[str, float]:
        return {
            "latency_ms": round(self.latency_s * 1000.0, 3),
            "jitter_ms": round(self.jitter_s * 1000.0, 3),
            "drop_rate": self.drop_rate,
        }


@dataclass(frozen=True)
class NoiseConfig:
    """센서·명령 잡음 크기(표준편차). 채널마다 단위가 다르므로 필드를 나눠 둔다."""

    cmd_linear_mps: float = 0.0  # /cmd_vel linear.x 잡음 σ [m/s]
    cmd_angular_radps: float = 0.0  # /cmd_vel angular.z 잡음 σ [rad/s]
    odom_xy_m: float = 0.0  # /odom x·y 잡음 σ [m] (각 축 독립)
    odom_yaw_rad: float = 0.0  # /odom yaw 잡음 σ [rad]
    scan_range_m: float = 0.0  # /scan 빔 거리 잡음 σ [m] (빔마다 독립)

    def __post_init__(self) -> None:
        for f in self.__dataclass_fields__:
            if getattr(self, f) < 0.0:
                raise ValueError(f"{f} 는 0 이상이어야 합니다: {getattr(self, f)}")

    @property
    def is_clean(self) -> bool:
        return all(getattr(self, f) == 0.0 for f in self.__dataclass_fields__)

    def as_dict(self) -> dict[str, float]:
        return {
            "cmd_linear_mps": self.cmd_linear_mps,
            "cmd_angular_radps": self.cmd_angular_radps,
            "odom_xy_m": self.odom_xy_m,
            "odom_yaw_rad": self.odom_yaw_rad,
            "scan_range_m": self.scan_range_m,
        }


@dataclass(frozen=True)
class FaultConfig:
    """주입 시나리오 1개를 기술하는 파라미터 묶음(시드 포함 = 재현 단위).

    상향(`cmd`)과 하향(`odom`, `scan`)을 따로 두는 이유: 실제 필드에서 Wi-Fi 업링크와
    다운링크는 같은 링크를 쓰지만 QoS·재전송 정책이 달라 유실·지연 특성이 갈린다.
    """

    seed: int = 0
    cmd: LinkFault = LinkFault()
    odom: LinkFault = LinkFault()
    scan: LinkFault = LinkFault()
    # 안전 채널용 설정. 기본값은 "깨끗함"이고, 주입은 FaultInjector(allow_safety_faults=True)
    # 로 명시적으로 켜야만 적용된다(가드레일은 코어에 있고, 값은 여기서 준비만 한다).
    safety: LinkFault = LinkFault()
    noise: NoiseConfig = NoiseConfig()

    def link(self, channel: str) -> LinkFault:
        if channel == "cmd_vel":
            return self.cmd
        if channel == "odom":
            return self.odom
        if channel == "scan":
            return self.scan
        if channel in SAFETY_CHANNELS:
            return self.safety
        raise KeyError(f"알 수 없는 채널입니다: {channel!r} (가능: {ALL_CHANNELS})")

    @property
    def is_clean(self) -> bool:
        return (
            self.cmd.is_clean
            and self.odom.is_clean
            and self.scan.is_clean
            and self.safety.is_clean
            and self.noise.is_clean
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "seed": self.seed,
            "cmd": self.cmd.as_dict(),
            "odom": self.odom.as_dict(),
            "scan": self.scan.as_dict(),
            "safety": self.safety.as_dict(),
            "noise": self.noise.as_dict(),
        }


# ────────────────────────────── 프로파일 ──────────────────────────────
class FaultProfile(Protocol):
    """채널별 장애를 "지금 시각" 기준으로 결정하는 정책.

    Day 4 는 고정 파라미터(`UniformFaultProfile`)만 쓴다. Day 5 의 Wi-Fi 핸드오버 스파이크·
    RF 간섭 버스트·센서 드리프트는 이 프로토콜을 구현한 시간 의존 프로파일로 붙인다.
    `now`(시뮬레이션 시계)를 인자로 받는 이유가 그것이다 — 프로파일이 상태를 갖지 않고도
    "3초 지점부터 2초간 유실 90 %" 같은 시나리오를 표현할 수 있어야 한다.
    """

    def delay_s(self, channel: str, now: float, rng: random.Random) -> float:
        """이 패킷의 전송 지연 [s]."""

    def should_drop(self, channel: str, now: float, rng: random.Random) -> bool:
        """이 패킷을 버릴지."""

    def corrupt(self, channel: str, payload: object, rng: random.Random) -> object:
        """전달될 패킷을 망가뜨린다(잡음). 바꿀 게 없으면 그대로 돌려준다."""


class UniformFaultProfile:
    """고정 파라미터 프로파일 — `FaultConfig` 를 그대로 해석한다."""

    def __init__(self, config: FaultConfig = FaultConfig()) -> None:
        self.config = config

    def delay_s(self, channel: str, now: float, rng: random.Random) -> float:
        link = self.config.link(channel)
        if link.jitter_s <= 0.0:
            return link.latency_s
        # 대칭 지터: 평균은 latency, 폭은 ±jitter (음수 지연은 0 으로 자른다)
        return max(0.0, link.latency_s + rng.uniform(-link.jitter_s, link.jitter_s))

    def should_drop(self, channel: str, now: float, rng: random.Random) -> bool:
        rate = self.config.link(channel).drop_rate
        if rate <= 0.0:
            return (
                False  # 확률 0 이면 난수를 뽑지 않는다(스트림 소비도 결정론적으로 유지)
            )
        if rate >= 1.0:
            return True
        return rng.random() < rate

    def corrupt(self, channel: str, payload: object, rng: random.Random) -> object:
        noise = self.config.noise
        if channel == "cmd_vel":
            if noise.cmd_linear_mps == 0.0 and noise.cmd_angular_radps == 0.0:
                return payload
            assert isinstance(payload, Twist)
            dv = rng.gauss(0.0, noise.cmd_linear_mps) if noise.cmd_linear_mps else 0.0
            dw = (
                rng.gauss(0.0, noise.cmd_angular_radps)
                if noise.cmd_angular_radps
                else 0.0
            )
            return Twist(payload.linear_x + dv, payload.angular_z + dw)

        if channel == "odom":
            if noise.odom_xy_m == 0.0 and noise.odom_yaw_rad == 0.0:
                return payload
            assert isinstance(payload, OdometryFrame)
            x = payload.x + (
                rng.gauss(0.0, noise.odom_xy_m) if noise.odom_xy_m else 0.0
            )
            y = payload.y + (
                rng.gauss(0.0, noise.odom_xy_m) if noise.odom_xy_m else 0.0
            )
            yaw = payload.yaw + (
                rng.gauss(0.0, noise.odom_yaw_rad) if noise.odom_yaw_rad else 0.0
            )
            # truth_* 는 건드리지 않는다: 잡음이 위치 추정을 얼마나 틀어놓았는지 재는 기준값이다
            return replace(payload, x=x, y=y, yaw=_wrap_to_pi(yaw))

        if channel == "scan":
            if noise.scan_range_m == 0.0:
                return payload
            assert isinstance(payload, LaserScanFrame)
            sigma = noise.scan_range_m
            # 실제 LiDAR 도 측정 한계 밖 값을 내보내지 않는다 — 포화시켜 물리적 범위를 지킨다
            ranges = tuple(
                min(
                    payload.range_max, max(payload.range_min, r + rng.gauss(0.0, sigma))
                )
                for r in payload.ranges
            )
            return replace(payload, ranges=ranges)

        return payload  # estop 계열: 잡음 없음

    def describe(self) -> str:
        """로그·리포트 한 줄용 요약(깨끗한 설정이면 빈 문자열 — 합성 설명에서 생략된다)."""
        return "" if self.config.is_clean else _describe_faults(self.config)


# ────────────────────────────── 지표 ──────────────────────────────
def _percentile(values: Sequence[float], q: float) -> float | None:
    """nearest-rank 백분위수(작은 표본에서도 값이 튀지 않게)."""
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


@dataclass
class ChannelStats:
    """채널 하나의 주입 결과 카운터 — "몇 개를 보냈고 몇 개가 도착했는가"의 증적."""

    sent: int = 0
    dropped: int = 0
    delivered: int = 0
    reordered: int = 0  # 도착 순서가 송신 순서와 뒤바뀐 횟수(지터의 부작용)
    drop_streak: int = 0  # 현재 연속 유실 길이(프레임 수)
    max_drop_streak: int = 0  # 최대 연속 유실 길이 — 버스트 간섭의 실제 지표(Day 5)
    max_batch: int = (
        0  # 한 번의 receive 에서 나온 최대 프레임 수 — 핸드오버 flush 지표(Day 5)
    )
    delays: list[float] = field(
        default_factory=list
    )  # 실제 큐 체류 시간 [s] (수신 시점 측정)
    arrivals: list[float] = field(default_factory=list)  # 도착 시각 [s] — 간격 통계용

    def gaps(self) -> list[float]:
        """도착 간격 [s]. Watchdog 이 실제로 보는 값이다(지연 크기가 아니라 간격)."""
        return [b - a for a, b in zip(self.arrivals, self.arrivals[1:])]

    def as_dict(self, *, pending: int = 0) -> dict[str, object]:
        delays_ms = [d * 1000.0 for d in self.delays]
        gaps_ms = [g * 1000.0 for g in self.gaps()]
        return {
            "sent": self.sent,
            "dropped": self.dropped,
            "delivered": self.delivered,
            "pending": pending,
            "reordered": self.reordered,
            "max_drop_streak": self.max_drop_streak,
            "max_batch": self.max_batch,
            "loss_pct": round(100.0 * self.dropped / self.sent, 2)
            if self.sent
            else 0.0,
            "delay_ms": {
                "mean": round(statistics.fmean(delays_ms), 3) if delays_ms else None,
                "p95": _round(_percentile(delays_ms, 0.95)),
                "max": round(max(delays_ms), 3) if delays_ms else None,
            },
            "arrival_gap_ms": {
                "mean": round(statistics.fmean(gaps_ms), 3) if gaps_ms else None,
                "max": round(max(gaps_ms), 3) if gaps_ms else None,
            },
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


# ────────────────────────────── 주입기 코어 ──────────────────────────────
class FaultInjector:
    """패킷 단위 장애 주입기 — 시각을 인자로 받는 순수 코어.

    `transmit(channel, payload, now)` 로 패킷을 넣고, `receive(channel, now)` 로 그 시각까지
    도착했어야 하는 패킷을 꺼낸다. 시각을 밖에서 주입하므로 시뮬레이션 시계를 쓰면 같은
    시퀀스가 비트 단위로 재현되고, 실시간 ROS2 노드에서는 노드 시계를 그대로 넣는다.

    전송 순서
        1. 안전 채널이면 지연 0 으로 즉시 큐에 넣는다(유실·잡음 없음)
        2. 유실 판정 → 버리면 통계만 남기고 끝
        3. 잡음 적용(송신 시점 1회. 지연을 바꿔도 같은 패킷은 같은 잡음값을 갖는다)
        4. 지연 계산 → 도착 예정 시각과 함께 힙에 넣는다
    """

    def __init__(
        self,
        config: FaultConfig = FaultConfig(),
        profile: FaultProfile | None = None,
        *,
        allow_safety_faults: bool = False,
    ) -> None:
        self.config = config
        self.profile: FaultProfile = (
            profile if profile is not None else UniformFaultProfile(config)
        )
        self.allow_safety_faults = allow_safety_faults
        self.seed = config.seed
        self.stats: dict[str, ChannelStats] = {
            channel: ChannelStats() for channel in ALL_CHANNELS
        }
        self._rngs: dict[tuple[str, str], random.Random] = {}
        self._queues: dict[str, list[tuple[float, int, object, float]]] = {
            channel: [] for channel in ALL_CHANNELS
        }
        self._last_seq: dict[str, int] = {channel: -1 for channel in ALL_CHANNELS}
        self._seq = 0

    # ── 결정론적 난수 스트림 ───────────────────────────────────
    def _rng(self, channel: str, purpose: str) -> random.Random:
        """채널·목적별 독립 스트림. 문자열 시드는 CPython 에서 sha512 기반이라 프로세스 간에도 같다."""
        key = (channel, purpose)
        rng = self._rngs.get(key)
        if rng is None:
            rng = random.Random(f"{self.seed}:{channel}:{purpose}")
            self._rngs[key] = rng
        return rng

    # ── 송신 ───────────────────────────────────────────────────
    def transmit(self, channel: str, payload: object, now: float) -> bool:
        """패킷 1개를 링크에 올린다. 큐에 들어갔으면 True, 유실됐으면 False."""
        if channel not in self.stats:
            raise KeyError(f"알 수 없는 채널: {channel!r} (가능: {ALL_CHANNELS})")
        st = self.stats[channel]
        st.sent += 1

        if channel in SAFETY_CHANNELS and not self.allow_safety_faults:
            self._push(channel, payload, now, now)
            return True

        if self.profile.should_drop(channel, now, self._rng(channel, "drop")):
            st.dropped += 1
            st.drop_streak += 1
            st.max_drop_streak = max(st.max_drop_streak, st.drop_streak)
            return False

        st.drop_streak = 0  # 유실이 끊겼다 — 버스트 길이 계측용
        payload = self.profile.corrupt(channel, payload, self._rng(channel, "noise"))
        delay = max(
            0.0, float(self.profile.delay_s(channel, now, self._rng(channel, "delay")))
        )
        self._push(channel, payload, now, now + delay)
        return True

    def _push(self, channel: str, payload: object, sent: float, due: float) -> None:
        self._seq += 1
        heapq.heappush(self._queues[channel], (due, self._seq, payload, sent))

    # ── 수신 ───────────────────────────────────────────────────
    def receive(self, channel: str, now: float) -> list[object]:
        """`now` 까지 도착했어야 하는 패킷을 도착 순서대로 돌려준다."""
        queue = self._queues[channel]
        out: list[object] = []
        st = self.stats[channel]
        while queue and queue[0][0] <= now + _EPS:
            due, seq, payload, sent = heapq.heappop(queue)
            if seq < self._last_seq[channel]:
                st.reordered += (
                    1  # 지터로 늦게 도착한 옛 패킷이 새 패킷을 덮어쓰는 상황
                )
            self._last_seq[channel] = max(self._last_seq[channel], seq)
            st.delivered += 1
            st.delays.append(due - sent)  # 설정값이 아니라 실제 체류 시간을 기록한다
            st.arrivals.append(now)
            out.append(payload)
        if len(out) > st.max_batch:
            st.max_batch = len(out)  # 핸드오버 재결합 직후의 '몰림' 크기
        return out

    def pending(self, channel: str) -> int:
        """아직 도착하지 않은(지연 중인) 패킷 수."""
        return len(self._queues[channel])

    # ── 보고 ───────────────────────────────────────────────────
    def report(self) -> dict[str, object]:
        channels = {
            channel: self.stats[channel].as_dict(pending=self.pending(channel))
            for channel in ALL_CHANNELS
        }
        sent = sum(st["sent"] for st in channels.values())  # type: ignore[index]
        dropped = sum(st["dropped"] for st in channels.values())  # type: ignore[index]
        delivered = sum(st["delivered"] for st in channels.values())  # type: ignore[index]
        return {
            "seed": self.seed,
            "config": self.config.as_dict(),
            "channels": channels,
            "totals": {
                "sent": sent,
                "dropped": dropped,
                "delivered": delivered,
                "loss_pct": round(100.0 * dropped / sent, 2) if sent else 0.0,
                "reordered": sum(st["reordered"] for st in channels.values()),  # type: ignore[index]
            },
        }


# ────────────────────────────── 인메모리 전송 프록시 ──────────────────────────────
class FaultInjectingTransport:
    """Day 3 `InMemoryTransport` 를 감싸 장애를 주입하는 전송 shim.

    `SimBridgeRunner` 가 보는 다섯 메서드(`poll_cmd_vel`·`poll_estop`·`publish_odom`·
    `publish_scan`·`publish_estop_state`)를 그대로 구현하므로 러너·코어는 한 줄도 바뀌지
    않는다. 이것이 "로봇 코드를 고치지 않고 전송 계층만 개입한다"는 원칙의 실체다.

    방향
        상향(제어기 → 로봇) : `send_cmd_vel` → 주입기 → `poll_cmd_vel`
        하향(로봇 → 제어기) : `publish_*` → 주입기 → `inner.publish_*`

    시계
        `clock` 은 필수다. 시뮬레이션에서는 `lambda: sim.time` 을 넘겨 결정론을 얻고,
        실시간 소스에서는 `time.monotonic` 을 넘긴다. 기본값을 숨겨 두면 지연 큐가
        시계 없이 영원히 차 있는 사고가 나므로 의도적으로 인자를 강제했다.
    """

    def __init__(self, inner: object, injector: FaultInjector, clock) -> None:
        self.inner = inner
        self.injector = injector
        self.clock = clock
        self._ready: dict[str, deque[object]] = {"cmd_vel": deque(), "estop": deque()}

    def now(self) -> float:
        return float(self.clock())

    # ── 상향: 제어기 → 로봇 ────────────────────────────────────
    def send_cmd_vel(self, cmd: Twist) -> None:
        self.injector.transmit("cmd_vel", cmd, self.now())

    def send_estop(self, active: bool) -> None:
        self.injector.transmit("estop", bool(active), self.now())

    def poll_cmd_vel(self) -> Twist | None:
        self.pump()
        ready = self._ready["cmd_vel"]
        return ready.popleft() if ready else None  # type: ignore[return-value]

    def poll_estop(self) -> bool | None:
        self.pump()
        ready = self._ready["estop"]
        return ready.popleft() if ready else None  # type: ignore[return-value]

    # ── 하향: 로봇 → 제어기 ────────────────────────────────────
    def publish_odom(self, frame: OdometryFrame) -> None:
        self._emit("odom", frame)

    def publish_scan(self, frame: LaserScanFrame) -> None:
        self._emit("scan", frame)

    def publish_estop_state(self, frame: EstopFrame) -> None:
        self._emit("estop_state", frame)

    def publish_ground_truth(self, frame: OdometryFrame) -> None:
        # 정답 자세는 지표 비교용 내부 채널이다 — 지연·유실을 주입하면 측정 기준이 흔들린다
        self.inner.publish_ground_truth(frame)  # type: ignore[attr-defined]

    def _emit(self, channel: str, payload: object) -> None:
        now = self.now()
        self.injector.transmit(channel, payload, now)
        # 지연 0 인 프레임은 같은 제어 주기에 내보낸다. 다음 틱까지 미루면 지연 측정에
        # 20 ms 파이프라인 오차가 섞여 "0 ms 설정 = 0 ms 도착"이 성립하지 않는다.
        self.pump(now)

    # ── 큐 배출 ────────────────────────────────────────────────
    def pump(self, now: float | None = None) -> None:
        """도착 예정 시각이 지난 패킷을 목적지로 내보낸다(제어 주기마다 호출)."""
        t = self.now() if now is None else now
        for channel, sink in (
            ("odom", self.inner.publish_odom),  # type: ignore[attr-defined]
            ("scan", self.inner.publish_scan),  # type: ignore[attr-defined]
            ("estop_state", self.inner.publish_estop_state),  # type: ignore[attr-defined]
        ):
            for payload in self.injector.receive(channel, t):
                sink(payload)
        for channel, ready in self._ready.items():
            ready.extend(self.injector.receive(channel, t))


# ────────────────────────────── ROS2 프록시 노드 ──────────────────────────────
if ROS2_AVAILABLE:  # rclpy 가 있는 환경에서만 실제 노드로 정의된다
    import rclpy
    from geometry_msgs.msg import Twist as TwistMsg
    from nav_msgs.msg import Odometry as OdometryMsg
    from rclpy.node import Node
    from sensor_msgs.msg import LaserScan as LaserScanMsg

    class FaultProxyNode(Node):  # type: ignore[misc]
        """ROS2 토픽 중간에서 지연·지터·유실·잡음을 주입하는 프록시 노드.

        구독 → 발행
            /cmd_vel_in → [명령 지연·지터·유실·잡음] → /cmd_vel
            /odom       → [텔레메트리 유실·위치잡음]   → /odom_faulty
            /scan       → [텔레메트리 유실·거리잡음]   → /scan_faulty

        브리지(`ROS2BridgeNode` 는 /cmd_vel 을 구독하고 /odom·/scan 을 발행한다)를 그대로
        두고 remap 또는 이 프록시의 기본 토픽명으로 사이에 끼운다. 인메모리 경로와 같은
        `FaultInjector` 를 쓰므로 시드가 같으면 같은 확률·같은 잡음 실현값이 나온다.

        시각은 노드 시계를 쓴다. `use_sim_time` 을 켜면 시뮬레이션 시계를 따라가고,
        끄면 벽시계 기준으로 지연을 잰다(둘 다 허용 — 다만 재현 비교에는 sim time 권장).
        """

        def __init__(
            self,
            config: FaultConfig = FaultConfig(),
            *,
            profile: FaultProfile | None = None,
            node_name: str = "fault_proxy",
            cmd_vel_in: str = "/cmd_vel_in",
            cmd_vel_out: str = "/cmd_vel",
            odom_in: str = "/odom",
            odom_out: str = "/odom_faulty",
            scan_in: str = "/scan",
            scan_out: str = "/scan_faulty",
            flush_rate_hz: float = 100.0,
            log_period_s: float = 5.0,
        ) -> None:
            super().__init__(node_name)
            self.injector = FaultInjector(config, profile)
            self.pub_cmd = self.create_publisher(TwistMsg, cmd_vel_out, 10)
            self.pub_odom = self.create_publisher(OdometryMsg, odom_out, 10)
            self.pub_scan = self.create_publisher(LaserScanMsg, scan_out, 10)
            self.create_subscription(TwistMsg, cmd_vel_in, self._on_cmd_vel, 10)
            self.create_subscription(OdometryMsg, odom_in, self._on_odom, 10)
            self.create_subscription(LaserScanMsg, scan_in, self._on_scan, 10)
            self._log_period_s = max(1e-3, log_period_s)
            self._last_log_t = 0.0
            # 수신 콜백은 큐에 넣기만 하고, 지연 만료분은 이 타이머가 내보낸다.
            # 콜백에서 바로 publish 하면 지연이 0 이 되어 주입이 사라진다.
            self.flush_timer = self.create_timer(1.0 / flush_rate_hz, self._flush)
            self.get_logger().info(
                f"fault proxy up: {cmd_vel_in}->{cmd_vel_out}, {odom_in}->{odom_out}, "
                f"{scan_in}->{scan_out} | " + _describe_faults(config, profile)
            )

        # ── 시각 ───────────────────────────────────────────────
        def now(self) -> float:
            return self.get_clock().now().nanoseconds / 1e9

        # ── 구독 콜백: 큐 적재 ─────────────────────────────────
        def _on_cmd_vel(self, msg: object) -> None:
            self.injector.transmit("cmd_vel", Twist.from_ros(msg), self.now())

        def _on_odom(self, msg: object) -> None:
            self.injector.transmit("odom", from_ros_odom(msg), self.now())

        def _on_scan(self, msg: object) -> None:
            self.injector.transmit("scan", from_ros_scan(msg), self.now())

        # ── 타이머: 지연 만료분 발행 ───────────────────────────
        def _flush(self) -> None:
            t = self.now()
            for payload in self.injector.receive("cmd_vel", t):
                self.pub_cmd.publish(to_ros_twist(payload))  # type: ignore[arg-type]
            for payload in self.injector.receive("odom", t):
                self.pub_odom.publish(to_ros_odom(payload))  # type: ignore[arg-type]
            for payload in self.injector.receive("scan", t):
                self.pub_scan.publish(to_ros_scan(payload))  # type: ignore[arg-type]
            if t - self._last_log_t >= self._log_period_s:
                self._last_log_t = t
                totals = self.injector.report()["totals"]
                self.get_logger().info(
                    f"proxy: sent={totals['sent']} delivered={totals['delivered']} "
                    f"dropped={totals['dropped']} ({totals['loss_pct']:.1f}%) "
                    f"reordered={totals['reordered']}"
                )

        def report(self) -> dict[str, object]:
            return self.injector.report()

else:  # 헤드리스 컨테이너·CI: 존재만 하고 쓰면 명확한 힌트와 함께 실패한다

    class FaultProxyNode:  # type: ignore[no-redef]  # pragma: no cover - ROS2 미설치 환경
        def __init__(self, *args: object, **kwargs: object) -> None:
            _require_ros2()


def run_proxy_node(
    config: FaultConfig = FaultConfig(),
    *,
    profile: FaultProfile | None = None,
    node_name: str = "fault_proxy",
    **topic_kwargs: object,
) -> None:
    """ROS2 프록시 노드를 띄우고 Ctrl-C 까지 spin 한다."""
    _require_ros2()
    rclpy.init()
    node = FaultProxyNode(config, profile=profile, node_name=node_name, **topic_kwargs)  # type: ignore[arg-type]
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:  # pragma: no cover - 대화형 종료
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


def _describe_faults(config: FaultConfig, profile: FaultProfile | None = None) -> str:
    """로그 한 줄용 장애 요약 — 프로파일이 있으면 그쪽 설명을 그대로 쓴다."""
    from_profile = describe_profile(profile)
    if from_profile:
        return from_profile
    parts: list[str] = []
    for channel in FAULTABLE_CHANNELS:
        link = config.link(channel)
        if link.is_clean:
            continue
        parts.append(
            f"{channel}: {link.latency_s * 1000:.0f}ms±{link.jitter_s * 1000:.0f} "
            f"loss {link.drop_rate * 100:.0f}%"
        )
    noise = config.noise
    for name in ("cmd_linear_mps", "odom_xy_m", "scan_range_m"):
        value = getattr(noise, name)
        if value:
            parts.append(f"noise {name}={value:.3f}")
    return " | ".join(parts) if parts else "no faults (pass-through)"


# ────────────────────────────── 헤드리스 케이스 실행 ──────────────────────────────
def _load_sim_classes() -> tuple[type, type]:
    """MuJoCo 의존 클래스는 데모 진입 시점에만 가져온다(주입기 코어는 stdlib 만 쓴다)."""
    try:
        from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig
    except ImportError as exc:  # pragma: no cover - 환경 의존
        raise ModuleNotFoundError(
            "MuJoCo 데모를 돌리려면 `pip install -r requirements.txt` 또는 Docker 환경이 필요합니다. "
            "주입기 코어(FaultInjector)와 ROS2 프록시는 MuJoCo 없이도 동작합니다."
        ) from exc
    return HeadlessDiffDriveSim, LidarConfig


def _hold_commands(
    t0: float, t1: float, cmd: Twist, period: float
) -> list[tuple[float, str, object]]:
    """t0 ~ t1 동안 period 마다 같은 명령을 다시 보내는 하트비트 스크립트."""
    out: list[tuple[float, str, object]] = []
    t = t0
    while t < t1 - _EPS:
        out.append((round(t, 4), "cmd_vel", cmd))
        t += period
    return out


def build_demo_script(
    kind: str, *, duration: float, linear: float, cmd_period: float
) -> list[tuple[float, str, object]]:
    """데모 스크립트 2종.

    hold : 끝까지 명령을 계속 보낸다 — 잡음·지연이 "따라가는 동안" 어떻게 보이는지 본다
    cut  : 40 % 지점에서 제어기가 명령을 끊는다 — Watchdog 자동 정지까지의 거리를 잰다
    """
    if kind == "hold":
        return _hold_commands(0.0, duration, Twist(linear, 0.0), cmd_period)
    if kind == "cut":
        return _hold_commands(0.0, duration * 0.4, Twist(linear, 0.0), cmd_period)
    raise ValueError(f"알 수 없는 스크립트: {kind!r} (가능: hold, cut)")


def _first_command_t(results: Sequence[BridgeTickResult]) -> float | None:
    """로봇이 처음으로 0 이 아닌 명령을 받아 적용한 틱의 시각."""
    for r in results:
        if not r.command.is_zero:
            return round(r.t, 4)
    return None


def _stop_reaction_s(results: Sequence[BridgeTickResult], t_cut: float) -> float | None:
    """제어기가 명령을 끊은 시각 → 브리지가 명령을 0 으로 만든 시각 [s].

    "정지 반응 = 링크 지연 + Watchdog 타임아웃"이라는 사실을 한 숫자로 보여준다.
    기준선은 watchdog_timeout 그 자체이고, 지연을 주입하면 그만큼 늦어진다.
    """
    start = next((i for i, r in enumerate(results) if r.t >= t_cut - _EPS), None)
    if start is None:
        return None
    for r in results[start:]:
        if r.command.is_zero:
            return round(r.t - t_cut, 4)
    return None


def _travel_after(results: Sequence[BridgeTickResult], t_cut: float) -> float | None:
    """제어기가 명령을 끊은 자세에서 실제로 멈출 때까지 더 나아간 거리 [m].

    총 주행 거리로는 지연의 위험을 볼 수 없다 — 늦게 출발한 만큼 덜 가고 늦게 멈춘 만큼
    더 가서 상쇄되기 때문이다. 안전 지표는 "끊은 뒤에도 얼마나 더 갔는가"다.
    """
    start = next((i for i, r in enumerate(results) if r.t >= t_cut - _EPS), None)
    if start is None:
        return None
    p0 = results[start].sample
    return round(
        max(math.hypot(r.sample.x - p0.x, r.sample.y - p0.y) for r in results[start:]),
        5,
    )


def _rms(values: Sequence[float]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else 0.0


def _odom_noise_metrics(
    clean: Sequence[OdometryFrame | None], faulty: Sequence[OdometryFrame]
) -> dict[str, object]:
    """같은 stamp 의 정상/잡음 프레임을 짝지어 위치 오차 분포를 잰다."""
    by_stamp = {round(f.stamp, 6): f for f in faulty}
    deltas = [
        math.hypot(c.x - f.x, c.y - f.y)
        for c in clean
        if c is not None and (f := by_stamp.get(round(c.stamp, 6))) is not None
    ]
    if not deltas:
        return {"samples": 0, "rms_m": None, "max_m": None}
    return {
        "samples": len(deltas),
        "rms_m": round(_rms(deltas), 5),
        "max_m": round(max(deltas), 5),
    }


def _scan_noise_metrics(
    clean: Sequence[LaserScanFrame | None], faulty: Sequence[LaserScanFrame]
) -> dict[str, object]:
    """빔 단위 거리 오차 — 잡음 주입이 실제로 σ 만큼 흔들었는지 확인한다."""
    by_stamp = {round(f.stamp, 6): f for f in faulty}
    diffs: list[float] = []
    unclamped: list[float] = []
    matched = 0
    for c in clean:
        if c is None:
            continue
        f = by_stamp.get(round(c.stamp, 6))
        if f is None or len(f.ranges) != len(c.ranges):
            continue
        matched += 1
        for cr, fr in zip(c.ranges, f.ranges):
            diffs.append(fr - cr)
            # 포화된 빔(최대 거리 = 무반사)은 잡음이 잘리므로 σ 추정에서 뺀다
            if f.range_min < fr < f.range_max:
                unclamped.append(fr - cr)
    if not diffs:
        return {
            "frames": 0,
            "beams": 0,
            "rms_m": None,
            "rms_unclamped_m": None,
            "max_m": None,
        }
    return {
        "frames": matched,
        "beams": len(diffs),
        "rms_m": round(_rms(diffs), 5),
        "rms_unclamped_m": round(_rms(unclamped), 5),
        "max_m": round(max(abs(d) for d in diffs), 5),
    }


def run_case(
    label: str,
    fault: FaultConfig = FaultConfig(),
    *,
    profile: FaultProfile | None = None,
    duration: float = 4.0,
    linear: float = 0.3,
    cmd_period: float = 0.1,
    watchdog_timeout: float = 0.5,
    script: str = "cut",
    beams: int = 181,
    control_period: float = 0.02,
) -> dict[str, object]:
    """장애 설정 1개로 시뮬 폐루프를 돌리고 지표를 모은다(CLI·테스트 공용).

    `profile` 을 주면`FaultConfig` 의 고정 파라미터 대신 그 프로파일이 주입을 결정한다(Day 5).
    `fault` 는 리포트에 실리는 설정 사본으로 남는다.
    """
    HeadlessDiffDriveSim, LidarConfig = _load_sim_classes()
    sim = HeadlessDiffDriveSim(
        control_period=control_period, lidar=LidarConfig(beams=beams)
    )
    injector = FaultInjector(fault, profile)
    inner = InMemoryTransport()
    transport = FaultInjectingTransport(inner, injector, clock=lambda: sim.time)
    runner = SimBridgeRunner(
        sim, transport, BridgeConfig(watchdog_timeout_s=watchdog_timeout)
    )
    events = build_demo_script(
        script, duration=duration, linear=linear, cmd_period=cmd_period
    )
    results = runner.run(duration, events)
    summary = summarize(runner, results, label)

    commands = [r.command.linear_x for r in results if not r.command.is_zero]
    safety = summary.get("safety") or {}
    t_cut = duration * 0.4 if script == "cut" else None
    metrics: dict[str, object] = {
        "first_command_t": _first_command_t(results),
        "distance_m": summary["distance_m"],
        "final_x_m": round(results[-1].sample.x, 6),
        "watchdog_trips": summary["stats"]["watchdog_trips"],  # type: ignore[index]
        "odom_error_max_m": summary["odom_error_max_m"],
        "stop_distance_m": safety.get("stop_distance_m"),
        "command_zero_latency_s": safety.get("command_zero_latency_s"),
        "full_stop_latency_s": safety.get("full_stop_latency_s"),
        "stop_reaction_s": _stop_reaction_s(results, t_cut)
        if t_cut is not None
        else None,
        "cut_travel_m": _travel_after(results, t_cut) if t_cut is not None else None,
        "applied_cmd_mean_mps": round(statistics.fmean(commands), 5)
        if commands
        else None,
        "applied_cmd_std_mps": round(statistics.pstdev(commands), 5)
        if len(commands) > 1
        else None,
        "odom_noise": _odom_noise_metrics([r.odom for r in results], inner.odom),
        "scan_noise": _scan_noise_metrics([r.scan for r in results], inner.scan),
    }
    return {
        "label": label,
        "config": fault.as_dict(),
        "metrics": metrics,
        "summary": summary,
        "proxy": injector.report(),
        # 원자료(분석·테스트용). CLI JSON 에는 _compact() 로 걸러서 내보낸다.
        "results": results,
        "inner": inner,
    }


def _compact(case: dict[str, object]) -> dict[str, object]:
    """프레임 원자료를 뺀 JSON 안전 사본."""
    return {
        key: value for key, value in case.items() if key not in ("results", "inner")
    }


# ────────────────────────────── 데모 ──────────────────────────────
DEMOS = (
    "baseline",
    "latency",
    "jitter",
    "drop",
    "noise",
    "sweep",
    "handover",  # Day 5: Wi-Fi 핸드오버 스파이크
    "burst",  # Day 5: RF 간섭 버스트 유실
    "drift",  # Day 5: 센서 드리프트
)

PROFILE_DEMOS: tuple[str, ...] = ("handover", "burst", "drift")
"""고정 파라미터(`FaultConfig`)가 아니라 시간 의존 프로파일(`profiles.py`)로 주입하는 데모."""

SWEEP_DROP_RATES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)


def _config_from_args(args: object) -> FaultConfig:
    """CLI 인자 → `FaultConfig` (데모별 기본값은 데모 함수가 덮어쓴다)."""
    return FaultConfig(
        seed=args.seed,  # type: ignore[attr-defined]
        cmd=LinkFault(
            latency_s=args.latency_ms / 1000.0,  # type: ignore[attr-defined]
            jitter_s=args.jitter_ms / 1000.0,  # type: ignore[attr-defined]
            drop_rate=args.drop_rate,  # type: ignore[attr-defined]
        ),
        odom=LinkFault(
            latency_s=args.odom_latency_ms / 1000.0,  # type: ignore[attr-defined]
            drop_rate=args.odom_drop_rate,  # type: ignore[attr-defined]
        ),
        scan=LinkFault(drop_rate=args.scan_drop_rate),  # type: ignore[attr-defined]
        noise=NoiseConfig(
            cmd_linear_mps=args.cmd_noise_mps,  # type: ignore[attr-defined]
            odom_xy_m=args.odom_noise_mm / 1000.0,  # type: ignore[attr-defined]
            scan_range_m=args.scan_noise_mm / 1000.0,  # type: ignore[attr-defined]
        ),
    )


def _profile_from_args(
    args: object, config: FaultConfig | None = None
) -> FaultProfile | None:
    """데모 이름 → 시간 의존 프로파일 (해당 없으면 None).

    헤드리스 데모와 ROS2 노드가 **같은 함수**로 프로파일을 만들게 해서, CLI 로 수치를 맞춘
    조건이 컨테이너의 실 ROS2 스택에서도 같은 모양으로 재현되게 한다. 고정 파라미터는
    `UniformFaultProfile` 로 앞에 깔아 `--latency-ms` 같은 기존 인자와 자연스럽게 겹친다.
    """
    base = UniformFaultProfile(
        config if config is not None else _config_from_args(args)
    )
    demo = getattr(args, "demo", "baseline")
    if demo == "handover":
        spike = HandoverSpikeProfile(
            period_s=args.spike_period,  # type: ignore[attr-defined]
            duration_s=args.spike_duration,  # type: ignore[attr-defined]
            first_s=args.spike_first,  # type: ignore[attr-defined]
            residual_latency_s=args.spike_residual_ms / 1000.0,  # type: ignore[attr-defined]
            loss_rate=args.spike_loss,  # type: ignore[attr-defined]
            period_jitter_s=args.window_jitter,  # type: ignore[attr-defined]
            seed=args.seed,  # type: ignore[attr-defined]
        )
        return layered(base, spike)
    if demo == "burst":
        burst = BurstLossProfile(
            period_s=args.burst_period,  # type: ignore[attr-defined]
            burst_s=args.burst_length,  # type: ignore[attr-defined]
            first_s=args.burst_first,  # type: ignore[attr-defined]
            loss_rate=args.burst_loss,  # type: ignore[attr-defined]
            extra_latency_s=args.burst_latency_ms / 1000.0,  # type: ignore[attr-defined]
            period_jitter_s=args.window_jitter,  # type: ignore[attr-defined]
            seed=args.seed,  # type: ignore[attr-defined]
        )
        return layered(base, burst)
    if demo == "drift":
        drift = SensorDriftProfile(
            odom_drift_mps=args.drift_mmps / 1000.0,  # type: ignore[attr-defined]
            yaw_drift_radps=args.drift_yaw_mradps / 1000.0,  # type: ignore[attr-defined]
            scan_drift_mps=args.drift_scan_mmps / 1000.0,  # type: ignore[attr-defined]
            heading_rad=math.radians(args.drift_heading_deg),  # type: ignore[attr-defined]
            start_s=args.drift_start,  # type: ignore[attr-defined]
        )
        return layered(base, drift)
    return None


def _run_demo(args: object) -> dict[str, object]:
    """데모 이름별 실행 + 비교 payload.

    모든 데모가 **기준선(장애 0)** 을 함께 돌린다. "장애를 넣었더니 나빠졌다"만으로는
    증적이 되지 않고, "같은 시드의 기준선 대비 이만큼 달라졌다"가 판정 근거가 된다.
    """
    common = dict(
        duration=args.duration,  # type: ignore[attr-defined]
        linear=args.linear,  # type: ignore[attr-defined]
        cmd_period=args.cmd_period,  # type: ignore[attr-defined]
        watchdog_timeout=args.watchdog_timeout,  # type: ignore[attr-defined]
        beams=args.beams,  # type: ignore[attr-defined]
        control_period=args.control_period,  # type: ignore[attr-defined]
    )
    clean = FaultConfig(seed=args.seed)  # type: ignore[attr-defined]

    if args.demo == "baseline":  # type: ignore[attr-defined]
        case = run_case("baseline", clean, script="cut", **common)
        return {"demo": "baseline", "cases": {"baseline": _compact(case)}}

    if args.demo == "sweep":  # type: ignore[attr-defined]
        rows = []
        for rate in SWEEP_DROP_RATES:
            fault = FaultConfig(
                seed=args.seed,  # type: ignore[attr-defined]
                cmd=LinkFault(drop_rate=rate),
            )
            case = run_case(f"drop {rate:.0%}", fault, script="cut", **common)
            m = case["metrics"]
            rows.append(
                {
                    "drop_rate": rate,
                    "watchdog_trips": m["watchdog_trips"],
                    "first_command_t": m["first_command_t"],
                    "stop_distance_m": m["stop_distance_m"],
                    "stop_reaction_s": m["stop_reaction_s"],
                    "cut_travel_m": m["cut_travel_m"],
                    "distance_m": m["distance_m"],
                    "delivered": case["proxy"]["channels"]["cmd_vel"]["delivered"],  # type: ignore[index]
                    "sent": case["proxy"]["channels"]["cmd_vel"]["sent"],  # type: ignore[index]
                    "pending": case["proxy"]["channels"]["cmd_vel"]["pending"],  # type: ignore[index]
                    "loss_pct": case["proxy"]["channels"]["cmd_vel"]["loss_pct"],  # type: ignore[index]
                }
            )
        return {"demo": "sweep", "sweep": rows}

    fault = _config_from_args(args)
    # jitter·핸드오버·버스트는 "보내는 쪽은 멀쩡한데 Watchdog 이 우는가"(오탐)를 보려고 명령을
    # 계속 보낸다. latency·drop 은 "끊은 뒤 얼마나 더 가는가"(반응 지연)를 보려고 40 %에서 끊는다.
    # 드리프트는 물리를 바꾸지 않으므로 주행 중에 오차가 자라는 모습을 보려고 계속 보낸다.
    script = "hold" if args.demo in ("noise", "jitter") + PROFILE_DEMOS else "cut"  # type: ignore[attr-defined]
    profile = _profile_from_args(args, fault)
    baseline = run_case("baseline", clean, script=script, **common)
    faulty = run_case(args.demo, fault, profile=profile, script=script, **common)  # type: ignore[arg-type]
    payload: dict[str, object] = {
        "demo": args.demo,  # type: ignore[dict-item]
        "cases": {"baseline": _compact(baseline), "faulty": _compact(faulty)},
    }
    if profile is not None:
        payload["profile"] = describe_profile(profile)
    return payload


def _fmt_s(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}s"


def _fmt_mm(value: float | None) -> str:
    return "-" if value is None else f"{value * 1000:.1f} mm"


def _case_line(name: str, case: dict[str, object]) -> str:
    m = case["metrics"]
    proxy = case["proxy"]["channels"]  # type: ignore[index]
    cmd = proxy["cmd_vel"]  # type: ignore[index]
    delay = cmd["delay_ms"]  # type: ignore[index]
    delay_txt = (
        "-" if delay["mean"] is None else f"{delay['mean']:.0f}/{delay['p95']:.0f} ms"
    )
    return (
        f"  {name:<9} first_cmd={_fmt_s(m['first_command_t']):>6}  "  # type: ignore[index]
        f"trips={m['watchdog_trips']}  "  # type: ignore[index]
        f"react={_fmt_s(m['stop_reaction_s']):>6}  "  # type: ignore[index]
        f"cut_travel={_fmt_mm(m['cut_travel_m']):>9}  "  # type: ignore[index]
        f"dist={m['distance_m']:.3f} m  odom_err={_fmt_mm(m['odom_error_max_m']):>9}  "  # type: ignore[index]
        f"cmd {cmd['delivered']}/{cmd['sent']}+{cmd['pending']}  delay {delay_txt}  "
        f"reord={cmd['reordered']}"
    )


def _noise_line(case: dict[str, object]) -> str:
    m = case["metrics"]
    odom = m["odom_noise"]  # type: ignore[index]
    scan = m["scan_noise"]  # type: ignore[index]
    return (
        f"  noise    : odom rms/max={_fmt_mm(odom['rms_m'])}/{_fmt_mm(odom['max_m'])} "
        f"({odom['samples']} frames) · scan rms/max={_fmt_mm(scan['rms_m'])}/{_fmt_mm(scan['max_m'])} "
        f"({scan['beams']} beams)"
    )


def _print_demo(payload: dict[str, object], args: object) -> None:
    demo = payload["demo"]
    if demo == "sweep":
        rows = payload["sweep"]  # type: ignore[assignment]
        print(
            f"[sweep] /cmd_vel 유실률 → Watchdog (seed={args.seed}, heartbeat={args.cmd_period:.2f}s, "
            f"watchdog={args.watchdog_timeout:.2f}s, cut at {args.duration * 0.4:.1f}s)"
        )
        print(
            "  drop   delivered/sent(+inflight)  trips  first_cmd  react   cut_travel   distance"
        )
        for row in rows:  # type: ignore[union-attr]
            print(
                f"  {row['drop_rate']:>4.0%}   {row['delivered']:>4}/{row['sent']:<4}(+{row['pending']:<2})       "
                f"{row['watchdog_trips']:>3}   {_fmt_s(row['first_command_t']):>8}  "
                f"{_fmt_s(row['stop_reaction_s']):>6}  {_fmt_mm(row['cut_travel_m']):>10}  "
                f"{row['distance_m']:.3f} m"
            )
        return

    cases = payload["cases"]  # type: ignore[assignment]
    baseline = cases["baseline"]  # type: ignore[index]
    detail = payload.get("profile") or _describe_faults(_config_from_args(args))
    print(
        f"[{demo}] seed={args.seed} · {args.duration:.1f} s · watchdog={args.watchdog_timeout:.2f} s · "
        + str(detail)
    )
    print(_case_line("baseline", baseline))
    if "faulty" in cases:  # type: ignore[operator]
        faulty = cases["faulty"]  # type: ignore[index]
        print(_case_line(str(demo), faulty))
        base_first = baseline["metrics"]["first_command_t"]  # type: ignore[index]
        fault_first = faulty["metrics"]["first_command_t"]  # type: ignore[index]
        if base_first is not None and fault_first is not None:
            print(f"  Δ first_cmd: +{(fault_first - base_first) * 1000:.0f} ms")
        if demo in PROFILE_DEMOS:
            seq = " → ".join(faulty["summary"]["state_sequence"])  # type: ignore[index]
            print(f"  states   : {seq}")
        if demo == "handover":
            cmd = faulty["proxy"]["channels"]["cmd_vel"]  # type: ignore[index]
            gap = cmd["arrival_gap_ms"]  # type: ignore[index]
            print(
                f"  flush    : 최대 도착 간격 {gap['max']:.0f} ms · 한 번에 몰려 도착 "
                f"{cmd['max_batch']}프레임 (연속 유실 {cmd['max_drop_streak']}, 옛 명령 덮어쓰기 {cmd['reordered']}건) — "
                f"제어기는 내내 명령을 보냈지만 링크가 끊겼다 붙으며 도착이 멈춘 뒤 한꺼번에 돌아온다"
            )
        if demo == "burst":
            cmd = faulty["proxy"]["channels"]["cmd_vel"]  # type: ignore[index]
            gap = cmd["arrival_gap_ms"]  # type: ignore[index]
            print(
                f"  burst    : 최대 연속 유실 {cmd['max_drop_streak']}프레임 "
                f"(전체 유실 {cmd['loss_pct']:.0f}%) · 최대 도착 간격 {gap['max']:.0f} ms "
                f"(watchdog {args.watchdog_timeout * 1000:.0f} ms) — 유실률이 아니라 연속 길이가 정지 여부를 가른다"
            )
        if demo == "noise" or demo == "drift":
            print(_noise_line(faulty))
            same_physics = (
                baseline["metrics"]["final_x_m"] == faulty["metrics"]["final_x_m"]
            )  # type: ignore[index]
            print(f"  physics identical to baseline: {same_physics}")
            if demo == "drift":
                print(
                    "  note     : 위 odom_err 열은 프록시 앞단(바퀴 엔코더) 값이라 주입과 무관하다 — "
                    "주입 드리프트는 noise 줄의 '정답 대비 오차'로 읽는다"
                )
        if demo == "jitter":
            cmd = faulty["proxy"]["channels"]["cmd_vel"]  # type: ignore[index]
            gap = cmd["arrival_gap_ms"]  # type: ignore[index]
            print(
                f"  gap      : 최대 도착 간격 {gap['max']:.0f} ms (watchdog {args.watchdog_timeout * 1000:.0f} ms) · "
                f"재정렬 {cmd['reordered']}건 — 지터 단독으로는 재정렬 버퍼가 간격을 평탄화해 "
                f"안전정지가 나지 않고, 대신 오래된 명령이 새 명령을 덮어쓴다"
            )


# ────────────────────────────── CLI ──────────────────────────────
def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="ROS2 토픽 지연·지터·유실·잡음 주입 프록시"
    )
    parser.add_argument("--mode", choices=("headless", "ros2"), default="headless")
    parser.add_argument("--demo", choices=DEMOS, default="baseline")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--duration", type=float, default=4.0, help="[s] 시뮬레이션 시간"
    )
    parser.add_argument("--linear", type=float, default=0.3, help="[m/s] 데모 선속도")
    parser.add_argument(
        "--cmd-period", type=float, default=0.1, help="[s] /cmd_vel 하트비트"
    )
    parser.add_argument("--watchdog-timeout", type=float, default=0.5, help="[s]")
    parser.add_argument(
        "--latency-ms", type=float, default=0.0, help="[ms] /cmd_vel 고정 지연"
    )
    parser.add_argument(
        "--jitter-ms", type=float, default=0.0, help="[ms] /cmd_vel 지연 지터 ±"
    )
    parser.add_argument(
        "--drop-rate", type=float, default=0.0, help="/cmd_vel 유실 확률"
    )
    parser.add_argument(
        "--odom-latency-ms", type=float, default=0.0, help="[ms] /odom 지연"
    )
    parser.add_argument(
        "--odom-drop-rate", type=float, default=0.0, help="/odom 유실 확률"
    )
    parser.add_argument(
        "--scan-drop-rate", type=float, default=0.0, help="/scan 유실 확률"
    )
    parser.add_argument(
        "--cmd-noise-mps", type=float, default=0.0, help="[m/s] 명령 선속도 잡음 σ"
    )
    parser.add_argument(
        "--odom-noise-mm", type=float, default=0.0, help="[mm] /odom 위치 잡음 σ"
    )
    parser.add_argument(
        "--scan-noise-mm", type=float, default=0.0, help="[mm] /scan 거리 잡음 σ"
    )
    # ── Day 5: 시간 의존 프로파일 ────────────────────────────────
    parser.add_argument(
        "--window-jitter",
        type=float,
        default=0.0,
        help="[s] 스파이크·버스트 시작 시각 흔들림 ±",
    )
    parser.add_argument(
        "--spike-period", type=float, default=3.0, help="[s] 핸드오버 주기"
    )
    parser.add_argument(
        "--spike-duration",
        type=float,
        default=0.8,
        help="[s] 링크가 끊긴 채로 있는 시간",
    )
    parser.add_argument(
        "--spike-first", type=float, default=1.0, help="[s] 첫 핸드오버 시각"
    )
    parser.add_argument(
        "--spike-residual-ms", type=float, default=20.0, help="[ms] 재결합 후 남는 지연"
    )
    parser.add_argument(
        "--spike-loss", type=float, default=0.0, help="핸드오버 구간 유실률"
    )
    parser.add_argument(
        "--burst-period", type=float, default=1.5, help="[s] 간섭 버스트 주기"
    )
    parser.add_argument(
        "--burst-length",
        type=float,
        default=0.6,
        help="[s] 버스트 길이(연속 유실 구간)",
    )
    parser.add_argument(
        "--burst-first", type=float, default=0.5, help="[s] 첫 버스트 시각"
    )
    parser.add_argument(
        "--burst-loss", type=float, default=1.0, help="버스트 구간 유실률"
    )
    parser.add_argument(
        "--burst-latency-ms", type=float, default=0.0, help="[ms] 버스트 중 재전송 지연"
    )
    parser.add_argument(
        "--drift-mmps", type=float, default=20.0, help="[mm/s] /odom 위치 드리프트율"
    )
    parser.add_argument(
        "--drift-yaw-mradps",
        type=float,
        default=10.0,
        help="[mrad/s] /odom yaw 드리프트율",
    )
    parser.add_argument(
        "--drift-scan-mmps",
        type=float,
        default=0.0,
        help="[mm/s] /scan 거리 드리프트율",
    )
    parser.add_argument(
        "--drift-heading-deg", type=float, default=0.0, help="[deg] 위치 드리프트 방향"
    )
    parser.add_argument(
        "--drift-start", type=float, default=0.0, help="[s] 드리프트 시작 시각"
    )
    parser.add_argument("--beams", type=int, default=181)
    parser.add_argument("--control-period", type=float, default=0.02)
    parser.add_argument("--node-name", default="fault_proxy")
    parser.add_argument("--cmd-vel-in", default="/cmd_vel_in")
    parser.add_argument("--cmd-vel-out", default="/cmd_vel")
    parser.add_argument("--odom-in", default="/odom")
    parser.add_argument("--odom-out", default="/odom_faulty")
    parser.add_argument("--scan-in", default="/scan")
    parser.add_argument("--scan-out", default="/scan_faulty")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    args = parser.parse_args(argv)
    config = _config_from_args(args)

    if args.mode == "ros2":
        if not ROS2_AVAILABLE:
            print(f"ROS2 모드를 쓸 수 없습니다 — {ROS2_IMPORT_ERROR}")
            print(
                "힌트: docker compose -f docker/docker-compose.yml run --rm ros2-sim bash"
            )
            return 2
        print(f"장애 주입 프록시 기동: {args.node_name} (Ctrl-C 로 종료)")
        run_proxy_node(
            config,
            profile=_profile_from_args(args, config),
            node_name=args.node_name,
            cmd_vel_in=args.cmd_vel_in,
            cmd_vel_out=args.cmd_vel_out,
            odom_in=args.odom_in,
            odom_out=args.odom_out,
            scan_in=args.scan_in,
            scan_out=args.scan_out,
        )
        return 0

    payload = _run_demo(args)
    payload.update(
        {
            "seed": args.seed,
            "duration_s": args.duration,
            "cmd_period_s": args.cmd_period,
            "watchdog_timeout_s": args.watchdog_timeout,
            "cmd_vel_latency_ms": args.latency_ms,
            "cmd_vel_jitter_ms": args.jitter_ms,
            "cmd_vel_drop_rate": args.drop_rate,
        }
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_demo(payload, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
