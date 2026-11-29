"""통신·센서 장애 주입 프록시 — 지연 · 지터 · 유실 · 잡음 (Day 4).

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

## 사용 예 (헤드리스)

    python3 -m fault_injector.proxy_node --demo baseline
    python3 -m fault_injector.proxy_node --demo latency --latency-ms 400
    python3 -m fault_injector.proxy_node --demo jitter --jitter-ms 350 --json
    python3 -m fault_injector.proxy_node --demo drop --drop-rate 0.2
    python3 -m fault_injector.proxy_node --demo noise --odom-noise-mm 30 --scan-noise-mm 50
    python3 -m fault_injector.proxy_node --demo sweep          # 유실률 → Watchdog 트리거 전이표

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
import time
from dataclasses import dataclass, field, replace
from typing import Deque, Dict, List, Optional, Protocol, Sequence, Tuple

from sim.ros2_bridge import (  # stdlib 만 쓰는 모듈 — rclpy·MuJoCo 없이 임포트된다
    EstopFrame,
    LaserScanFrame,
    OdometryFrame,
    Twist,
    _wrap_to_pi,
)

_EPS = 1e-9

# ────────────────────────────── 채널 정의 ──────────────────────────────
FAULTABLE_CHANNELS: Tuple[str, ...] = ("cmd_vel", "odom", "scan")
"""장애가 주입되는 데이터 채널. 명령(상향)과 텔레메트리(하향)를 구분해 설정한다."""

SAFETY_CHANNELS: Tuple[str, ...] = ("estop", "estop_state")
"""안전 채널. 기본값에서는 프로파일과 무관하게 지연·유실·잡음 없이 통과한다."""

ALL_CHANNELS: Tuple[str, ...] = FAULTABLE_CHANNELS + SAFETY_CHANNELS


# ────────────────────────────── 설정 ──────────────────────────────
@dataclass(frozen=True)
class LinkFault:
    """링크 계층 장애 3종 — 채널 하나에 걸리는 값."""

    latency_s: float = 0.0     # 고정 전송 지연 [s]
    jitter_s: float = 0.0      # 지연 흔들림 ±[s] (균등분포, 0 미만으로는 내려가지 않음)
    drop_rate: float = 0.0     # 패킷 유실 확률 [0, 1]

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

    def as_dict(self) -> Dict[str, float]:
        return {
            "latency_ms": round(self.latency_s * 1000.0, 3),
            "jitter_ms": round(self.jitter_s * 1000.0, 3),
            "drop_rate": self.drop_rate,
        }


@dataclass(frozen=True)
class NoiseConfig:
    """센서·명령 잡음 크기(표준편차). 채널마다 단위가 다르므로 필드를 나눠 둔다."""

    cmd_linear_mps: float = 0.0     # /cmd_vel linear.x 잡음 σ [m/s]
    cmd_angular_radps: float = 0.0  # /cmd_vel angular.z 잡음 σ [rad/s]
    odom_xy_m: float = 0.0          # /odom x·y 잡음 σ [m] (각 축 독립)
    odom_yaw_rad: float = 0.0       # /odom yaw 잡음 σ [rad]
    scan_range_m: float = 0.0       # /scan 빔 거리 잡음 σ [m] (빔마다 독립)

    def __post_init__(self) -> None:
        for f in self.__dataclass_fields__:
            if getattr(self, f) < 0.0:
                raise ValueError(f"{f} 는 0 이상이어야 합니다: {getattr(self, f)}")

    @property
    def is_clean(self) -> bool:
        return all(getattr(self, f) == 0.0 for f in self.__dataclass_fields__)

    def as_dict(self) -> Dict[str, float]:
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
    noise: NoiseConfig = NoiseConfig()

    def link(self, channel: str) -> LinkFault:
        if channel == "cmd_vel":
            return self.cmd
        if channel == "odom":
            return self.odom
        if channel == "scan":
            return self.scan
        raise KeyError(f"장애 주입 대상이 아닌 채널입니다: {channel!r} (가능: {FAULTABLE_CHANNELS})")

    @property
    def is_clean(self) -> bool:
        return self.cmd.is_clean and self.odom.is_clean and self.scan.is_clean and self.noise.is_clean

    def as_dict(self) -> Dict[str, object]:
        return {
            "seed": self.seed,
            "cmd": self.cmd.as_dict(),
            "odom": self.odom.as_dict(),
            "scan": self.scan.as_dict(),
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
            return False          # 확률 0 이면 난수를 뽑지 않는다(스트림 소비도 결정론적으로 유지)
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
            dw = rng.gauss(0.0, noise.cmd_angular_radps) if noise.cmd_angular_radps else 0.0
            return Twist(payload.linear_x + dv, payload.angular_z + dw)

        if channel == "odom":
            if noise.odom_xy_m == 0.0 and noise.odom_yaw_rad == 0.0:
                return payload
            assert isinstance(payload, OdometryFrame)
            x = payload.x + (rng.gauss(0.0, noise.odom_xy_m) if noise.odom_xy_m else 0.0)
            y = payload.y + (rng.gauss(0.0, noise.odom_xy_m) if noise.odom_xy_m else 0.0)
            yaw = payload.yaw + (rng.gauss(0.0, noise.odom_yaw_rad) if noise.odom_yaw_rad else 0.0)
            # truth_* 는 건드리지 않는다: 잡음이 위치 추정을 얼마나 틀어놓았는지 재는 기준값이다
            return replace(payload, x=x, y=y, yaw=_wrap_to_pi(yaw))

        if channel == "scan":
            if noise.scan_range_m == 0.0:
                return payload
            assert isinstance(payload, LaserScanFrame)
            sigma = noise.scan_range_m
            # 실제 LiDAR 도 측정 한계 밖 값을 내보내지 않는다 — 포화시켜 물리적 범위를 지킨다
            ranges = tuple(
                min(payload.range_max, max(payload.range_min, r + rng.gauss(0.0, sigma)))
                for r in payload.ranges
            )
            return replace(payload, ranges=ranges)

        return payload  # estop 계열: 잡음 없음


# ────────────────────────────── 지표 ──────────────────────────────
def _percentile(values: Sequence[float], q: float) -> Optional[float]:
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
    reordered: int = 0          # 도착 순서가 송신 순서와 뒤바뀐 횟수(지터의 부작용)
    delays: List[float] = field(default_factory=list)  # 실제 큐 체류 시간 [s]

    def as_dict(self, *, pending: int = 0) -> Dict[str, object]:
        delays_ms = [d * 1000.0 for d in self.delays]
        return {
            "sent": self.sent,
            "dropped": self.dropped,
            "delivered": self.delivered,
            "pending": pending,
            "reordered": self.reordered,
            "loss_pct": round(100.0 * self.dropped / self.sent, 2) if self.sent else 0.0,
            "delay_ms": {
                "mean": round(statistics.fmean(delays_ms), 3) if delays_ms else None,
                "p95": _round(_percentile(delays_ms, 0.95)),
                "max": round(max(delays_ms), 3) if delays_ms else None,
            },
        }


def _round(value: Optional[float]) -> Optional[float]:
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
        profile: Optional[FaultProfile] = None,
        *,
        allow_safety_faults: bool = False,
    ) -> None:
        self.config = config
        self.profile: FaultProfile = profile if profile is not None else UniformFaultProfile(config)
        self.allow_safety_faults = allow_safety_faults
        self.seed = config.seed
        self.stats: Dict[str, ChannelStats] = {channel: ChannelStats() for channel in ALL_CHANNELS}
        self._rngs: Dict[Tuple[str, str], random.Random] = {}
        self._queues: Dict[str, List[Tuple[float, int, object]]] = {
            channel: [] for channel in ALL_CHANNELS
        }
        self._last_seq: Dict[str, int] = {channel: -1 for channel in ALL_CHANNELS}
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
            self._push(channel, payload, now, 0.0)
            return True

        if self.profile.should_drop(channel, now, self._rng(channel, "drop")):
            st.dropped += 1
            return False

        payload = self.profile.corrupt(channel, payload, self._rng(channel, "noise"))
        delay = max(0.0, float(self.profile.delay_s(channel, now, self._rng(channel, "delay"))))
        self._push(channel, payload, now + delay, delay)
        return True

    def _push(self, channel: str, payload: object, due: float, delay: float) -> None:
        self._seq += 1
        if delay > 0.0:
            self.stats[channel].delays.append(delay)
        heapq.heappush(self._queues[channel], (due, self._seq, payload))

    # ── 수신 ───────────────────────────────────────────────────
    def receive(self, channel: str, now: float) -> List[object]:
        """`now` 까지 도착했어야 하는 패킷을 도착 순서대로 돌려준다."""
        queue = self._queues[channel]
        out: List[object] = []
        st = self.stats[channel]
        while queue and queue[0][0] <= now + _EPS:
            _, seq, payload = heapq.heappop(queue)
            if seq < self._last_seq[channel]:
                st.reordered += 1      # 지터로 늦게 도착한 옛 패킷이 새 패킷을 덮어쓰는 상황
            self._last_seq[channel] = max(self._last_seq[channel], seq)
            st.delivered += 1
            out.append(payload)
        return out

    def pending(self, channel: str) -> int:
        """아직 도착하지 않은(지연 중인) 패킷 수."""
        return len(self._queues[channel])

    # ── 보고 ───────────────────────────────────────────────────
    def report(self) -> Dict[str, object]:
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
