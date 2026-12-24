"""시간 의존 장애 프로파일 — Wi-Fi 핸드오버 · RF 간섭 버스트 · 센서 드리프트 (Day 5).

Day 4 의 `FaultConfig` 는 **시간을 모르는** 파라미터 묶음이다("지연 200 ms, 유실 5 %"는
언제나 같다). 그런데 필드에서 로봇을 무너뜨리는 장애는 대부분 **시간 위에서 모양을 갖는다**:
핸드오버는 몇 초마다 한 번 링크를 끊고, RF 간섭은 짧게 몰려오고, 센서 바이어스는 주행할수록
커진다. 이 파일은 그 세 가지를 `FaultProfile` 프로토콜 구현으로 제품화한다.

| 프로파일 | 물리 현상 | 주입 모양 | 파라미터 |
|---|---|---|---|
| `HandoverSpikeProfile` | AP 로밍 중 링크 단절 후 재결합 | 끊긴 구간이 끝나는 시각까지 대기 → 한꺼번에 도착(flush) | 주기 · 지속 · 잔여 지연 · 구간 유실률 |
| `BurstLossProfile` | RF 간섭 · 혼잡 버스트 | 버스트 구간에서 연속 유실 | 주기 · 버스트 길이 · 유실률 · 재전송 지연 |
| `SensorDriftProfile` | 엔코더 스케일 오차 · 자이로 바이어스 | 프레임 시각에 비례하는 바이어스 | 드리프트율 · 방향 · 시작 시각 |

## 설계 포인트

· **스파이크는 '지연을 더하는' 것이 아니라 '끊긴 구간을 기다리는' 것이다.** 핸드오버 중에는
  프레임이 늦게 오는 게 아니라 **오지 않는다**. 로밍이 끝나면 버퍼에 쌓인 프레임이 한꺼번에
  풀린다. 그래서 구간 안에서 보낸 패킷의 지연은 `구간 종료 − 현재` 로 줄어들고, 마지막 패킷과
  첫 정상 패킷이 거의 동시에 도착한다. 이 '몰림'이 Watchdog 이 보는 **도착 간격**을 벌려
  오탐 정지를 만든다 — 일정 지연을 더하는 모델(Day 4 `--demo latency`)로는 이 현상이 재현되지
  않는다. 같은 이유로 `--demo handover` 는 제어기가 명령을 끊지 않는데도 안전정지가 난다.

· **버스트와 균일 유실은 같은 평균에서도 다른 결과를 낸다.** 균일 유실은 프레임마다 독립이라
  하트비트 하나가 빠져도 다음 프레임이 곧 도착한다. 간섭 버스트는 **연속으로** 사라져 도착
  간격이 버스트 길이만큼 벌어진다. 안전 여유를 결정하는 것은 유실률이 아니라 **연속 길이**다.

· **드리프트의 시간 기준은 주입 시각이 아니라 프레임의 타임스탬프다.** 바이어스는 "이 값을
  언제 측정했는가"의 함수이므로, 링크에 지연을 걸어도 같은 프레임은 같은 바이어스를 받는다
  (Day 4 에서 지연 파라미터를 바꿔도 잡음 실현값이 변하지 않게 만든 성질의 연장). 또 누적
  오차처럼 보이지만 프로파일은 상태를 갖지 않는다 — 시각만 알면 값이 나오므로 재현·단위테스트가
  쉽다.

· **스케줄 흔들림은 공유 RNG 를 쓰지 않는다.** `FaultInjector` 의 채널×목적 RNG 스트림을
  스케줄에 쓰면 주기 하나를 바꿨을 때 난수 소비 순서가 밀려 잡음 실현값까지 달라진다. 그래서
  주기 지터는 `blake2b(seed:tag:index)` 해시로 만든다 — 호출 순서·플랫폼과 무관하게 같은 값.

· **겹쳐 쓰는 것이 기본값이다.** README 원칙 "장애는 겹쳐서 온다"에 따라 `LayeredProfile` 로
  고정 파라미터(`UniformFaultProfile`) 위에 시간 의존 프로파일을 얹는다. 지연은 합, 유실은 OR,
  잡음은 순차 적용이며 **순서가 결정론의 일부**다(앞 프로파일이 유실시키면 뒤 프로파일은 그
  패킷의 난수를 소비하지 않는다). 그래서 `layered()` 는 항상 같은 순서로 쌓는다.

· **안전 채널 가드레일은 그대로다.** `/estop`·`/estop_state` 는 어떤 프로파일도 손대지 못한다
  (우회는 `FaultInjector` 코어에 있고, 프로파일은 그 판단에 관여하지 않는다).

## 사용 예 (헤드리스 시뮬레이션)

    python3 -m fault_injector.proxy_node --demo handover
    python3 -m fault_injector.proxy_node --demo handover --spike-period 6 --spike-outage 1.2 --spike-loss 0.4
    python3 -m fault_injector.proxy_node --demo burst --burst-length 0.7 --burst-period 2.0 --json
    python3 -m fault_injector.proxy_node --demo drift --drift-mmps 30 --drift-yaw-mradps 20
    python3 -m fault_injector.proxy_node --demo drift --drift-heading-deg 90 --json

## 사용 예 (코드에서 직접)

    from fault_injector.profiles import HandoverSpikeProfile, layered
    from fault_injector.proxy_node import FaultConfig, FaultInjector, UniformFaultProfile

    config = FaultConfig(seed=0)
    profile = layered(UniformFaultProfile(config), HandoverSpikeProfile(period_s=4.0))
    injector = FaultInjector(config, profile)

## 사용 예 (ROS2 노드)

    python3 -m fault_injector.proxy_node --mode ros2 --demo handover
    # → /cmd_vel_in → [핸드오버 스파이크] → /cmd_vel

`FaultProfile` 프로토콜 자체는 `proxy_node.py` 가 소유한다(Day 4 계약). 이 모듈은 그 계약을
구현만 하고, 프로토콜을 런타임에 임포트하지 않는다(순환 임포트 방지 — `proxy_node` 가 이 모듈을
데모 구성에 쓴다).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Iterable

from sim.ros2_bridge import LaserScanFrame, OdometryFrame, _wrap_to_pi

if TYPE_CHECKING:  # 타입 검사기 전용 — 런타임 순환 임포트를 만들지 않는다
    from .proxy_node import FaultProfile

_EPS = 1e-9


# ────────────────────────────── 스케줄 산술 ──────────────────────────────
def _unit_noise(seed: int, tag: str, index: int) -> float:
    """[-1, 1) 결정론적 의사난수 (해시 기반).

    프로파일은 `FaultInjector` 가 넘겨주는 채널×목적 RNG 스트림도 쓸 수 있지만, **스케줄**
    (스파이크/버스트가 언제 켜지는가)에는 쓰지 않는다. 스케줄 파라미터를 하나 바꾸면 난수
    소비 순서가 밀려 잡음 실현값까지 달라지고, 그러면 "무엇 때문에 결과가 달라졌는가"를
    분리할 수 없기 때문이다. 해시는 호출 순서·프로세스와 무관하게 같은 값을 준다.
    """
    digest = hashlib.blake2b(
        f"{seed}:{tag}:{index}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, "big") / float(1 << 63) - 1.0


@dataclass(frozen=True)
class CycleWindow:
    """`first_s` 부터 `period_s` 마다 `duration_s` 동안 켜지는 구간의 산술.

    상태가 없다 — `window(now)` 는 같은 시각에 대해 언제, 몇 번 불러도 같은 답을 준다.
    시뮬레이션에서는 `sim.time` 을, ROS2 노드에서는 노드 시계를 그대로 넣으면 된다.

    `period_jitter_s` 는 주기마다 시작 시각을 ±만큼 흔든다(핸드오버 이벤트는 메트로놈처럼
    일어나지 않는다). 흔들어도 **구간이 겹치지 않도록** 생성 시 검증한다 — 겹치면 "한 번에
    한 스파이크"라는 모델과 지표 해석이 깨진다.
    """

    period_s: float
    duration_s: float
    first_s: float = 0.0
    period_jitter_s: float = 0.0
    seed: int = 0
    tag: str = "window"

    def __post_init__(self) -> None:
        if not math.isfinite(self.period_s) or self.period_s <= 0.0:
            raise ValueError(
                f"period_s 는 0 보다 큰 유한값이어야 합니다: {self.period_s}"
            )
        if not math.isfinite(self.duration_s) or self.duration_s <= 0.0:
            raise ValueError(
                f"duration_s 는 0 보다 큰 유한값이어야 합니다: {self.duration_s}"
            )
        if self.period_jitter_s < 0.0:
            raise ValueError(
                f"period_jitter_s 는 0 이상이어야 합니다: {self.period_jitter_s}"
            )
        if self.duration_s + 2.0 * self.period_jitter_s >= self.period_s:
            raise ValueError(
                "구간이 이웃 주기와 겹칩니다 — duration + 2·jitter < period 여야 합니다 "
                f"(duration={self.duration_s}, jitter={self.period_jitter_s}, period={self.period_s})"
            )

    # ── 구간 계산 ──────────────────────────────────────────────
    def start(self, index: int) -> float:
        """`index` 번째 구간의 시작 시각 [s]."""
        jitter = 0.0
        if self.period_jitter_s > 0.0:
            jitter = self.period_jitter_s * _unit_noise(self.seed, self.tag, index)
        return self.first_s + index * self.period_s + jitter

    def window(self, now: float) -> tuple[float, float, int] | None:
        """`now` 가 속한 구간 `(start, end, index)`. 구간 밖이면 None. 끝은 열린 구간(end-exclusive)."""
        if now < self.first_s - self.period_jitter_s:
            return None
        nominal = int(math.floor((now - self.first_s) / self.period_s))
        # 지터가 시작 시각을 옮길 수 있으므로 이웃 주기까지 확인한다(jitter < period/2 는 검증됨).
        for index in (nominal - 1, nominal, nominal + 1):
            if index < 0:
                continue
            start = self.start(index)
            if start <= now + _EPS and now < start + self.duration_s:
                return start, start + self.duration_s, index
        return None

    def active(self, now: float) -> bool:
        return self.window(now) is not None

    def remaining(self, now: float) -> float | None:
        """구간이 끝나기까지 남은 시간 [s]. 구간 밖이면 None."""
        found = self.window(now)
        return None if found is None else found[1] - now

    def index_at(self, now: float) -> int | None:
        """`now` 가 속한 구간의 순번(증적용)."""
        found = self.window(now)
        return None if found is None else found[2]

    def describe(self) -> str:
        jitter = f"±{self.period_jitter_s:.2f}" if self.period_jitter_s else ""
        return (
            f"period {self.period_s:.2f}{jitter}s, on {self.duration_s:.2f}s, "
            f"first {self.first_s:.2f}s"
        )


def _channel_text(channels: Iterable[str]) -> str:
    return "/".join(channels)


# ────────────────────────────── 1. Wi-Fi 핸드오버 ──────────────────────────────
@dataclass(frozen=True)
class HandoverSpikeProfile:
    """Wi-Fi AP 핸드오버 스파이크 — 주기적으로 링크가 끊겼다가 재결합하며 프레임이 몰려 온다.

    구간(=`duration_s`) 안에서 보낸 패킷의 지연은 **"구간이 끝날 때까지 남은 시간 + 잔여 지연"**
    이다. 그래서

      · 스파이크 시작 직후 패킷은 가장 오래 기다리고(≈ duration), 끝날 무렵 패킷은 거의 즉시 온다.
      · 구간이 끝나는 순간 버퍼가 한꺼번에 풀려 **한 제어 주기에 여러 프레임이 도착**한다.
      · 제어기는 내내 명령을 보내고 있는데도(링크 단절이 아니라 로밍) 로봇 쪽 도착 간격이
        벌어져 Watchdog 이 울린다 → **오탐 정지**. 스파이크가 끝나면 같은 링크로 스스로 복귀한다.

    `loss_rate` 는 재결합 중 버퍼가 넘쳐 사라지는 프레임 비율이다(구간 안에서만 적용).
    실제 핸드오버는 무손실이 아니라 재전송·버퍼 오버플로가 섞이므로 기본값을 0 이 아닌 값으로
    두지 않고, 시나리오에서 명시하게 했다(지표를 깨끗하게 읽으려면 0 부터 시작하는 편이 낫다).
    """

    period_s: float = 3.0
    duration_s: float = 0.8
    first_s: float = 1.0
    residual_latency_s: float = 0.02
    loss_rate: float = 0.0
    period_jitter_s: float = 0.0
    channels: tuple[str, ...] = ("cmd_vel",)
    seed: int = 0
    window: CycleWindow = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.residual_latency_s < 0.0:
            raise ValueError(
                f"residual_latency_s 는 0 이상이어야 합니다: {self.residual_latency_s}"
            )
        if not 0.0 <= self.loss_rate <= 1.0:
            raise ValueError(f"loss_rate 는 0~1 이어야 합니다: {self.loss_rate}")
        object.__setattr__(
            self,
            "window",
            CycleWindow(
                period_s=self.period_s,
                duration_s=self.duration_s,
                first_s=self.first_s,
                period_jitter_s=self.period_jitter_s,
                seed=self.seed,
                tag="handover",
            ),
        )

    # ── FaultProfile ──────────────────────────────────────────
    def delay_s(self, channel: str, now: float, rng: object) -> float:
        if channel not in self.channels:
            return 0.0
        remaining = self.window.remaining(now)
        if remaining is None:
            return 0.0
        return max(0.0, remaining) + self.residual_latency_s

    def should_drop(self, channel: str, now: float, rng) -> bool:
        if channel not in self.channels or not self.window.active(now):
            return False
        if self.loss_rate <= 0.0:
            return False  # 확률 0 이면 난수를 뽑지 않는다(스트림 보존)
        if self.loss_rate >= 1.0:
            return True
        return rng.random() < self.loss_rate

    def corrupt(self, channel: str, payload: object, rng: object) -> object:
        return payload  # 핸드오버는 값을 망가뜨리지 않는다 — 도착만 미룬다

    def describe(self) -> str:
        return (
            f"handover[{_channel_text(self.channels)}]: {self.window.describe()}, "
            f"residual {self.residual_latency_s * 1000:.0f}ms, loss {self.loss_rate:.0%}"
        )


# ────────────────────────────── 2. RF 간섭 버스트 ──────────────────────────────
@dataclass(frozen=True)
class BurstLossProfile:
    """RF 간섭 버스트 유실 — 짧은 혼잡 구간 동안 패킷이 **연속으로** 사라진다.

    균일 유실(`UniformFaultProfile.drop_rate`)과 다른 점은 분포다. 균일 유실은 100 ms 하트비트에서
    한 프레임이 빠져도 200 ms 안에 다음 프레임이 도착해 Watchdog(500 ms)이 흡수한다. 버스트는
    같은 평균 유실률에서도 **연속 길이**가 타임아웃을 넘으면 안전정지를 부른다. 그래서 이
    프로파일의 핵심 지표는 유실률이 아니라 `ChannelStats.max_drop_streak`(연속 유실 프레임 수)다.

    `extra_latency_s` 는 버스트 중 재전송 대기로 늘어나는 지연을 모델링한다(기본 0 = 손실만).
    """

    period_s: float = 1.5
    burst_s: float = 0.6
    first_s: float = 0.5
    loss_rate: float = 1.0
    extra_latency_s: float = 0.0
    period_jitter_s: float = 0.0
    channels: tuple[str, ...] = ("cmd_vel",)
    seed: int = 0
    window: CycleWindow = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not 0.0 <= self.loss_rate <= 1.0:
            raise ValueError(f"loss_rate 는 0~1 이어야 합니다: {self.loss_rate}")
        if self.extra_latency_s < 0.0:
            raise ValueError(
                f"extra_latency_s 는 0 이상이어야 합니다: {self.extra_latency_s}"
            )
        object.__setattr__(
            self,
            "window",
            CycleWindow(
                period_s=self.period_s,
                duration_s=self.burst_s,
                first_s=self.first_s,
                period_jitter_s=self.period_jitter_s,
                seed=self.seed,
                tag="burst",
            ),
        )

    # ── FaultProfile ──────────────────────────────────────────
    def delay_s(self, channel: str, now: float, rng: object) -> float:
        if channel not in self.channels or not self.window.active(now):
            return 0.0
        return self.extra_latency_s

    def should_drop(self, channel: str, now: float, rng) -> bool:
        if channel not in self.channels or not self.window.active(now):
            return False
        if self.loss_rate <= 0.0:
            return False
        if self.loss_rate >= 1.0:
            return True
        return rng.random() < self.loss_rate

    def corrupt(self, channel: str, payload: object, rng: object) -> object:
        return payload

    def describe(self) -> str:
        extra = (
            f", +{self.extra_latency_s * 1000:.0f}ms" if self.extra_latency_s else ""
        )
        return (
            f"burst[{_channel_text(self.channels)}]: {self.window.describe()}, "
            f"loss {self.loss_rate:.0%}{extra}"
        )


# ────────────────────────────── 3. 센서 드리프트 ──────────────────────────────
@dataclass(frozen=True)
class SensorDriftProfile:
    """센서 드리프트 — 시간에 비례해 커지는 바이어스(엔코더 스케일 오차 · 자이로 바이어스).

    모델
        `bias(t) = rate · (stamp − start_s)`, `t ≥ 0`. 위치 드리프트는 `heading_rad` 방향으로
        더하고, yaw 는 `yaw_drift_radps` 로 누적한 뒤 `[-π, π]` 로 감는다. `/scan` 은 거리
        바이어스로 더하되 센서 한계(`range_min`~`range_max`)로 포화시킨다.

    시간 기준
        **프레임의 `stamp`** 다. 주입 시각을 쓰면 링크에 지연을 걸었을 때 같은 프레임이 다른
        바이어스를 받아 "드리프트"와 "지연"의 효과가 섞인다. 측정 시각의 함수로 두면 두 장애를
        독립으로 쌓을 수 있다(`test_drift_values_are_independent_of_link_latency`).

    상태가 없다
        누적 오차처럼 보이지만 값은 시각만의 함수다. 일정 속도(0.3 m/s)로 주행하는 동안의
        등속 바이어스는 실제로 **바퀴 반지름 스케일 오차**와 같은 모양이므로, `odom_drift_mps`
        는 대략 `스케일 오차 × 주행 속도` 로 읽으면 된다(예: 3 % 오차 · 0.3 m/s ≈ 9 mm/s).

    정답 자세(`truth_*`)는 건드리지 않는다 — 드리프트가 위치 추정을 얼마나 틀어놓았는지 재는
    기준값이기 때문이다(잡음과 같은 원칙).
    """

    odom_drift_mps: float = 0.0  # /odom 위치 바이어스 증가율 [m/s]
    yaw_drift_radps: float = 0.0  # /odom yaw 바이어스 증가율 [rad/s]
    scan_drift_mps: float = 0.0  # /scan 거리 바이어스 증가율 [m/s]
    heading_rad: float = 0.0  # 위치 바이어스가 자라는 방향(로봇 정면 = 0)
    start_s: float = 0.0  # 이 시각부터 드리프트 시작(주행 구간만 흉내낼 때)
    channels: tuple[str, ...] = ("odom", "scan")

    def __post_init__(self) -> None:
        for name in ("odom_drift_mps", "yaw_drift_radps", "scan_drift_mps"):
            value = getattr(self, name)
            if not math.isfinite(value):
                raise ValueError(f"{name} 는 유한값이어야 합니다: {value}")

    # ── FaultProfile ──────────────────────────────────────────
    def delay_s(self, channel: str, now: float, rng: object) -> float:
        return 0.0  # 드리프트는 시간 지연이 아니다

    def should_drop(self, channel: str, now: float, rng: object) -> bool:
        return False  # 드리프트는 유실이 아니다

    def corrupt(self, channel: str, payload: object, rng: object) -> object:
        if channel not in self.channels:
            return payload
        stamp = getattr(payload, "stamp", None)
        if stamp is None:  # 타임스탬프를 모르는 페이로드는 건드리지 않는다
            return payload
        elapsed = float(stamp) - self.start_s
        if elapsed <= 0.0:
            return payload  # 드리프트 시작 전

        if channel == "odom":
            if not isinstance(payload, OdometryFrame):
                return payload
            if self.odom_drift_mps == 0.0 and self.yaw_drift_radps == 0.0:
                return payload
            offset = self.odom_drift_mps * elapsed
            dx = offset * math.cos(self.heading_rad)
            dy = offset * math.sin(self.heading_rad)
            yaw = _wrap_to_pi(payload.yaw + self.yaw_drift_radps * elapsed)
            return replace(payload, x=payload.x + dx, y=payload.y + dy, yaw=yaw)

        if channel == "scan":
            if not isinstance(payload, LaserScanFrame) or self.scan_drift_mps == 0.0:
                return payload
            bias = self.scan_drift_mps * elapsed
            ranges = tuple(
                min(payload.range_max, max(payload.range_min, r + bias))
                for r in payload.ranges
            )
            return replace(payload, ranges=ranges)

        return payload

    def describe(self) -> str:
        parts = []
        if self.odom_drift_mps:
            parts.append(
                f"{self.odom_drift_mps * 1000:.1f}mm/s@{math.degrees(self.heading_rad):.0f}°"
            )
        if self.yaw_drift_radps:
            parts.append(f"yaw {math.degrees(self.yaw_drift_radps):.3f}°/s")
        if self.scan_drift_mps:
            parts.append(f"scan {self.scan_drift_mps * 1000:.1f}mm/s")
        body = ", ".join(parts) if parts else "no drift"
        return (
            f"drift[{_channel_text(self.channels)}]: {body}, from {self.start_s:.2f}s"
        )


# ────────────────────────────── 합성 ──────────────────────────────
@dataclass(frozen=True)
class LayeredProfile:
    """여러 프로파일을 겹쳐 쓰는 합성 프로파일 — "장애는 겹쳐서 온다"(README §2).

    합성 규칙
        지연 = 각 프로파일의 합 (큐에 들어가는 도착 예정 시각이 밀린다)
        유실 = 하나라도 버리면 버림 (앞에서 버리면 뒤는 그 패킷의 난수를 소비하지 않는다)
        잡음 = 앞에서 뒤로 순차 적용 (뒤 프로파일은 앞이 망가뜨린 값을 받는다)

    순서가 결정론의 일부다. 같은 시드·같은 순서면 같은 결과가 나오고, 순서를 바꾸면 난수 소비
    순서가 바뀌어 결과도 바뀐다. 그래서 `layered()` 는 넘긴 순서를 그대로 보존한다.
    """

    profiles: tuple[object, ...]

    def __post_init__(self) -> None:
        if not self.profiles:
            raise ValueError("LayeredProfile 은 최소 1개의 프로파일이 필요합니다")

    def delay_s(self, channel: str, now: float, rng) -> float:
        return sum(p.delay_s(channel, now, rng) for p in self.profiles)  # type: ignore[attr-defined]

    def should_drop(self, channel: str, now: float, rng) -> bool:
        return any(p.should_drop(channel, now, rng) for p in self.profiles)  # type: ignore[attr-defined]

    def corrupt(self, channel: str, payload: object, rng) -> object:
        for profile in self.profiles:
            payload = profile.corrupt(channel, payload, rng)  # type: ignore[attr-defined]
        return payload

    def describe(self) -> str:
        return " + ".join(
            text for text in (describe_profile(p) for p in self.profiles) if text
        )


def layered(base: object, *extra: object) -> object:
    """기준 프로파일 위에 시간 의존 프로파일을 얹는다(넘긴 순서 보존).

    프로파일이 하나면 합성 객체를 만들지 않는다 — 덕 타이핑으로 동작하므로 굳이 감쌀 필요가 없다.
    """
    profiles = tuple(p for p in (base, *extra) if p is not None)
    if not profiles:
        raise ValueError("layered() 에 최소 1개의 프로파일이 필요합니다")
    return profiles[0] if len(profiles) == 1 else LayeredProfile(profiles)


def describe_profile(profile: object) -> str:
    """로그·리포트 한 줄용 프로파일 설명(없으면 빈 문자열)."""
    if profile is None:
        return ""
    describe = getattr(profile, "describe", None)
    if callable(describe):
        return str(describe())
    return type(profile).__name__
