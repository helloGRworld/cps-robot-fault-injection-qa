"""통신·센서 장애 주입 계층.

두 파일로 나뉜다.

| 파일 | 소유하는 것 |
|---|---|
| `fault_injector.proxy_node` | `FaultProfile` 계약, 코어 `FaultInjector`, 인메모리 전송 프록시(`FaultInjectingTransport`), ROS2 프록시 노드(`FaultProxyNode`), CLI 데모 |
| `fault_injector.profiles` | 시간 의존 프로파일 — Wi-Fi 핸드오버 스파이크 · RF 간섭 버스트 유실 · 센서 드리프트 · 합성(`LayeredProfile`) |

Day 4 까지는 코어·전송·노드가 한 파일에 있었다. 셋이 **같은 주입 규칙**을 공유해야 하기
때문이다(규칙이 갈라지면 CI 에서 통과한 시나리오가 실 ROS2 스택에서 재현되지 않는다).
Day 5 에서 프로파일만 별도 모듈로 뺀 이유는 반대다 — 프로파일은 **계약(`FaultProfile`)만**
알면 되는 순수 정책이라, 시나리오가 늘어나도 코어·전송·노드를 건드리지 않게 하려는 것이다.
`profiles.py` 는 `proxy_node` 를 임포트하지 않으므로 순환 임포트가 없다.

이 패키지는 rclpy·MuJoCo 없이 임포트된다. ROS2 노드는 rclpy 가 있을 때만 정의되고,
시뮬레이터는 CLI 진입 시점에 지연 임포트된다.

내보내기는 지연 바인딩(PEP 562)이다. `python3 -m fault_injector.proxy_node` 로 CLI 를
돌릴 때 패키지 초기화가 모듈을 미리 임포트하면 같은 파일이 `__main__` 과
`fault_injector.proxy_node` 로 두 번 로드되어 runpy 경고가 나고, 전역 상태(예: 서브모듈의
클래스 동일성)가 갈라진다.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # 타입 검사기·IDE 용
    from .profiles import (
        BurstLossProfile,
        CycleWindow,
        HandoverSpikeProfile,
        LayeredProfile,
        SensorDriftProfile,
        describe_profile,
        layered,
    )
    from .proxy_node import (
        ALL_CHANNELS,
        FAULTABLE_CHANNELS,
        SAFETY_CHANNELS,
        ChannelStats,
        FaultConfig,
        FaultInjector,
        FaultProfile,
        LinkFault,
        NoiseConfig,
        UniformFaultProfile,
    )

_FROM_PROXY_NODE = (
    "ALL_CHANNELS",
    "FAULTABLE_CHANNELS",
    "SAFETY_CHANNELS",
    "ChannelStats",
    "FaultConfig",
    "FaultInjector",
    "FaultProfile",
    "LinkFault",
    "NoiseConfig",
    "UniformFaultProfile",
)

_FROM_PROFILES = (
    "BurstLossProfile",
    "CycleWindow",
    "HandoverSpikeProfile",
    "LayeredProfile",
    "SensorDriftProfile",
    "describe_profile",
    "layered",
)

__all__ = list(_FROM_PROXY_NODE) + list(_FROM_PROFILES)


def __getattr__(name: str) -> Any:
    if name in _FROM_PROFILES:
        from . import profiles

        return getattr(profiles, name)
    if name in _FROM_PROXY_NODE:
        from . import proxy_node

        return getattr(proxy_node, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
