"""rclpy 없이 ROS2 토픽 흐름을 재현하는 스텁 런타임 (Day 10 E2E).

이 파일이 필요한 이유는 하나다 — **컨테이너 밖에서는 rclpy 가 없어서 실제 노드를 띄울 수 없지만,
"토픽 이름·메시지 필드·왕복 변환·안전정지 전파"는 ROS2 설치와 무관하게 깨질 수 있는 계약**이다.
토픽 이름 한 글자(`/cmd_vel` vs `/cmd_vel_in`)가 틀리면 컨테이너 안에서만 조용히 아무것도 안 움직이고,
`from_ros_odom` 이 quaternion 을 잘못 읽으면 실기에서만 자세가 틀어진다. 그래서 여기서는

    1. ROS2 메시지 클래스의 **속성 트리만** 흉내 낸 스텁을 만들고,
    2. `sim/ros2_bridge.py` · `fault_injector/proxy_node.py` 의 `to_ros_*` / `from_ros_*` **실제 변환
       함수를 그 스텁 위에서 그대로 실행**하며(모듈 전역 이름만 잠시 바꿔 끼운다),
    3. 두 노드(`ROS2BridgeNode`, `FaultProxyNode`)의 **배선(구독/발행/콜백/타이머)** 을 같은 순서로
       재현한 스텁 노드로 토픽 그래프를 닫힌 고리로 돌린다.

즉 이건 ROS2 를 대체하는 시뮬레이터가 아니라 **프로토콜 계약 검사대**다. 실제 ROS2 메시지
직렬화·QoS 전달은 `docker/e2e/ros2_e2e_probe.py` 가 컨테이너에서 확인한다(역할 분담).

## 계약으로 고정하는 것

| 항목 | 값 | 왜 |
|---|---|---|
| 브리지 구독 | `/cmd_vel`(Twist), `/estop`(Bool) | 프록시 출력과 브리지 입력이 만나는 지점 |
| 브리지 발행 | `/odom`(Odometry), `/scan`(LaserScan), `/estop_state`(Bool) | 모니터·프록시가 읽는 텔레메트리 |
| 프록시 구독 | `/cmd_vel_in`, `/odom`, `/scan` | 제어기와 로봇 사이에 끼는 지점 |
| 프록시 발행 | `/cmd_vel`, `/odom_faulty`, `/scan_faulty` | 열화된 링크의 출력 |
| `/estop_state` QoS | transient_local, depth 1 | 늦게 붙은 모니터도 마지막 안전 상태를 받아야 함 |

## 스텁이 일부러 하지 않는 것

- **시간을 흘리지 않는다.** 시각은 전부 시뮬레이션 시계(`sim.time`)에서 온다. 실시간 스레드·타이머가
  없으므로 결과가 비트 단위로 재현되고, CI 에서 흔들리지 않는다.
- **QoS 를 집행하지 않는다.** `transient_local` 은 상수(`TOPIC_CONTRACT`)로 선언만 하고, 컨테이너의
  실제 QoS 동작은 실환경 프로브가 본다.
- **직렬화를 하지 않는다.** 메시지는 파이썬 객체로 그래프에 그대로 실린다(필드 계약만 검사).
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]

# ────────────────────────────── 메시지 계약 ──────────────────────────────
TOPIC_CONTRACT: Dict[str, Dict[str, str]] = {
    "bridge": {
        "sub": ("/cmd_vel", "/estop"),
        "pub": ("/odom", "/scan", "/estop_state"),
    },
    "proxy": {
        "sub": ("/cmd_vel_in", "/odom", "/scan"),
        "pub": ("/cmd_vel", "/odom_faulty", "/scan_faulty"),
    },
}
"""노드별 구독·발행 토픽. `test_ros2_e2e_contract.py` 가 소스와 이 표를 대조한다."""

ESTOP_STATE_QOS = {"depth": 1, "durability": "TRANSIENT_LOCAL"}
"""`/estop_state` 는 늦게 접속한 구독자도 마지막 값을 받아야 한다(브리지 소스의 ESTOP_QOS)."""


# ────────────────────────────── 스텁 메시지 ──────────────────────────────
@dataclass
class Time:
    sec: int = 0
    nanosec: int = 0


@dataclass
class Header:
    stamp: Time = field(default_factory=Time)
    frame_id: str = ""


@dataclass
class Vector3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass
class Quaternion:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    w: float = 1.0


@dataclass
class Point:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass
class Pose:
    position: Point = field(default_factory=Point)
    orientation: Quaternion = field(default_factory=Quaternion)


@dataclass
class PoseWithCovariance:
    pose: Pose = field(default_factory=Pose)
    covariance: List[float] = field(default_factory=lambda: [0.0] * 36)


@dataclass
class Twist:
    linear: Vector3 = field(default_factory=Vector3)
    angular: Vector3 = field(default_factory=Vector3)


@dataclass
class TwistWithCovariance:
    twist: Twist = field(default_factory=Twist)
    covariance: List[float] = field(default_factory=lambda: [0.0] * 36)


@dataclass
class Odometry:
    header: Header = field(default_factory=Header)
    child_frame_id: str = ""
    pose: PoseWithCovariance = field(default_factory=PoseWithCovariance)
    twist: TwistWithCovariance = field(default_factory=TwistWithCovariance)


@dataclass
class LaserScan:
    header: Header = field(default_factory=Header)
    angle_min: float = 0.0
    angle_max: float = 0.0
    angle_increment: float = 0.0
    time_increment: float = 0.0
    scan_time: float = 0.0
    range_min: float = 0.0
    range_max: float = 0.0
    ranges: List[float] = field(default_factory=list)


@dataclass
class Bool:
    data: bool = False


# ────────────────────────────── 토픽 그래프 ──────────────────────────────
class StubPublisher:
    """`create_publisher()` 가 돌려주는 얇은 핸들 — 이름만 들고 그래프로 넘긴다."""

    def __init__(self, graph: "StubTopicGraph", topic: str) -> None:
        self.graph = graph
        self.topic = topic

    def publish(self, msg: object) -> None:
        self.graph.publish(self.topic, msg)


class StubTopicGraph:
    """토픽 이름 → 구독 콜백 목록 · 발행 이력. ROS2 의 pub/sub 을 파이썬 함수 호출로 줄인 것."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, List[Callable[[object], None]]] = {}
        self.history: Dict[str, List[object]] = {}
        self.publish_order: List[
            Tuple[str, float]
        ] = []  # (topic, sim 시각) — 순서 증적

    # ── 배선 ──────────────────────────────────────────────────
    def create_publisher(self, topic: str) -> StubPublisher:
        return StubPublisher(self, topic)

    def create_subscription(
        self, topic: str, callback: Callable[[object], None]
    ) -> Callable:
        self._subscribers.setdefault(topic, []).append(callback)
        return callback

    # ── 전달 ──────────────────────────────────────────────────
    def publish(self, topic: str, msg: object, *, at: Optional[float] = None) -> None:
        self.history.setdefault(topic, []).append(msg)
        self.publish_order.append((topic, -1.0 if at is None else at))
        for callback in list(self._subscribers.get(topic, ())):
            callback(msg)

    def messages(self, topic: str) -> List[object]:
        return list(self.history.get(topic, []))

    def count(self, topic: str) -> int:
        return len(self.history.get(topic, []))

    def clear(self) -> None:
        self.history.clear()
        self.publish_order.clear()

    def subscriber_count(self, topic: str) -> int:
        return len(self._subscribers.get(topic, ()))


# ────────────────────────────── 실제 변환 함수 실행 ──────────────────────────────
_MESSAGE_NAMES = ("TimeMsg", "OdometryMsg", "LaserScanMsg", "BoolMsg", "TwistMsg")
_MISSING = object()


class StubRosRuntime:
    """`sim/ros2_bridge` 의 메시지 클래스·rclpy 가드를 스텁으로 잠시 바꿔 끼우는 컨텍스트.

    이렇게 하면 `to_ros_odom` 같은 **실제 변환 코드**가 실행된다(복사본이 아니다). 스텁이 필드를
    빠뜨리면 변환 함수가 AttributeError 로 즉시 실패하므로, 필드 계약 검사가 공짜로 따라온다.
    """

    def __init__(self) -> None:
        self.graph = StubTopicGraph()

    def __enter__(self) -> "StubRosRuntime":
        import sim.ros2_bridge as bridge

        self._bridge = bridge
        self._saved: Dict[str, object] = {
            name: getattr(bridge, name, _MISSING) for name in _MESSAGE_NAMES
        }
        self._saved_guard = bridge._require_ros2
        bridge.TimeMsg = Time  # type: ignore[attr-defined]
        bridge.OdometryMsg = Odometry  # type: ignore[attr-defined]
        bridge.LaserScanMsg = LaserScan  # type: ignore[attr-defined]
        bridge.BoolMsg = Bool  # type: ignore[attr-defined]
        bridge.TwistMsg = Twist  # type: ignore[attr-defined]
        bridge._require_ros2 = lambda: None  # type: ignore[assignment]
        return self

    def __exit__(self, *exc: object) -> None:
        for name, value in self._saved.items():
            if value is _MISSING:
                if hasattr(self._bridge, name):
                    delattr(self._bridge, name)
            else:
                setattr(self._bridge, name, value)
        self._bridge._require_ros2 = self._saved_guard  # type: ignore[assignment]

    # 편의 접근자
    def to_ros_twist(self, cmd):
        return self._bridge.to_ros_twist(cmd)

    def from_ros_odom(self, msg):
        return self._bridge.from_ros_odom(msg)

    def from_ros_scan(self, msg):
        return self._bridge.from_ros_scan(msg)


@contextmanager
def stub_ros2() -> Iterator[StubRosRuntime]:
    with StubRosRuntime() as runtime:
        yield runtime


# ────────────────────────────── 스텁 노드 ──────────────────────────────
def _load_sim_classes():
    from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig

    return HeadlessDiffDriveSim, LidarConfig


class StubTopicSink:
    """`ROS2BridgeNode` 의 `RosTopicSink` 과 같은 역할 — 발행만 토픽으로, 입력은 콜백이 코어로.

    실제 노드는 `RosTopicSink` 를 쓰고 이 클래스는 같은 다섯 메서드를 갖는다. 한 가지 다른 점은
    메시지 변환을 실제 `to_ros_*` 로 한다는 것(= 필드 계약이 여기서도 검사된다).
    """

    def __init__(self, node: "StubBridgeNode") -> None:
        self._node = node

    def poll_cmd_vel(self):
        return None

    def poll_estop(self):
        return None

    def send_cmd_vel(self, cmd) -> None:
        raise NotImplementedError("ROS2 모드에서는 /cmd_vel 구독이 명령을 공급합니다.")

    def send_estop(self, active: bool) -> None:
        raise NotImplementedError("ROS2 모드에서는 /estop 구독이 E-Stop 을 공급합니다.")

    def publish_odom(self, frame) -> None:
        self._node.graph.publish(
            "/odom", self._node.bridge.to_ros_odom(frame), at=self._node.sim_time
        )

    def publish_scan(self, frame) -> None:
        self._node.graph.publish(
            "/scan", self._node.bridge.to_ros_scan(frame), at=self._node.sim_time
        )

    def publish_estop_state(self, frame) -> None:
        self._node.graph.publish(
            "/estop_state", self._node.bridge.to_ros_bool(frame), at=self._node.sim_time
        )

    def publish_ground_truth(self, frame) -> None:
        if self._node.publish_ground_truth:
            self._node.graph.publish(
                "/ground_truth",
                self._node.bridge.to_ros_odom(frame),
                at=self._node.sim_time,
            )


class StubBridgeNode:
    """`sim/ros2_bridge.ROS2BridgeNode` 의 배선을 rclpy 없이 재현한 노드.

    실제 노드와 같은 것: 구독 토픽·콜백 의미(코어 직접 호출), 발행 토픽, `SimBridgeRunner` 로 1틱씩
    도는 구조, `to_ros_*` 변환. 다른 것: 타이머 대신 테스트가 `tick()` 을 부르고, 시간은 시뮬 시계다.
    """

    def __init__(
        self,
        graph: StubTopicGraph,
        *,
        config=None,
        control_period: float = 0.02,
        beams: int = 181,
        publish_ground_truth: bool = False,
    ) -> None:
        from sim.ros2_bridge import (  # 지역 임포트 — 스텁 패치는 이미 적용되어 있다
            BridgeConfig,
            ROS2BridgeCore,
            SimBridgeRunner,
        )

        HeadlessDiffDriveSim, LidarConfig = _load_sim_classes()
        import sim.ros2_bridge as bridge_module

        self.bridge = bridge_module
        self.graph = graph
        self.config = config or BridgeConfig()
        self.publish_ground_truth = publish_ground_truth
        self.sim = HeadlessDiffDriveSim(
            control_period=control_period, lidar=LidarConfig(beams=beams)
        )
        self.core = ROS2BridgeCore(self.config)
        self.runner = SimBridgeRunner(
            self.sim, StubTopicSink(self), self.config, core=self.core
        )
        self.pub_odom = graph.create_publisher("/odom")
        self.pub_scan = graph.create_publisher("/scan")
        self.pub_estop_state = graph.create_publisher("/estop_state")
        if publish_ground_truth:
            self.pub_ground_truth = graph.create_publisher("/ground_truth")
        graph.create_subscription("/cmd_vel", self._on_cmd_vel)
        graph.create_subscription("/estop", self._on_estop)
        self.ticks = 0

    @property
    def sim_time(self) -> float:
        return self.sim.time

    # 실제 노드와 같은 콜백 의미 — 구독 콜백이 코어를 직접 부른다(프록시가 지연을 담당)
    def _on_cmd_vel(self, msg: object) -> None:
        self.core.on_cmd_vel(self.bridge.Twist.from_ros(msg), self.sim.time)

    def _on_estop(self, msg: object) -> None:
        if bool(getattr(msg, "data", False)):
            self.core.engage_estop(self.sim.time, "topic:/estop")
        else:
            self.core.release_estop(self.sim.time)

    def tick(self):
        self.ticks += 1
        return self.runner.tick()


class StubProxyNode:
    """`fault_injector.proxy_node.FaultProxyNode` 의 배선을 rclpy 없이 재현한 프록시.

    실제 노드와 같은 것: 구독 `/cmd_vel_in`·`/odom`·`/scan` → 주입기 → 발행 `/cmd_vel`·`/odom_faulty`·
    `/scan_faulty`, 콜백은 큐 적재만 하고 타이머가 만료분을 flush. 다른 것: 타이머 대신 `flush()`.
    """

    def __init__(self, graph: StubTopicGraph, *, config=None, profile=None) -> None:
        from fault_injector.proxy_node import FaultConfig, FaultInjector

        import fault_injector.proxy_node as proxy_module
        import sim.ros2_bridge as bridge_module

        self.proxy = proxy_module
        self.bridge = bridge_module
        self.graph = graph
        self.injector = FaultInjector(
            FaultConfig() if config is None else config, profile
        )
        self.pub_cmd = graph.create_publisher("/cmd_vel")
        self.pub_odom = graph.create_publisher("/odom_faulty")
        self.pub_scan = graph.create_publisher("/scan_faulty")
        graph.create_subscription("/cmd_vel_in", self._on_cmd_vel)
        graph.create_subscription("/odom", self._on_odom)
        graph.create_subscription("/scan", self._on_scan)
        self._clock: Callable[[], float] = lambda: 0.0

    def bind_clock(self, clock: Callable[[], float]) -> None:
        """지연 계산 기준 시각 — 시뮬레이션 시계를 쓴다(`use_sim_time` 과 같은 의미)."""
        self._clock = clock

    def now(self) -> float:
        return float(self._clock())

    def _on_cmd_vel(self, msg: object) -> None:
        self.injector.transmit("cmd_vel", self.bridge.Twist.from_ros(msg), self.now())

    def _on_odom(self, msg: object) -> None:
        self.injector.transmit("odom", self.bridge.from_ros_odom(msg), self.now())

    def _on_scan(self, msg: object) -> None:
        self.injector.transmit("scan", self.bridge.from_ros_scan(msg), self.now())

    def flush(self) -> int:
        """만료된 프레임을 발행한다(실제 노드의 100 Hz 타이머 1회)."""
        t = self.now()
        emitted = 0
        for payload in self.injector.receive("cmd_vel", t):
            self.pub_cmd.publish(self.bridge.to_ros_twist(payload))
            emitted += 1
        for payload in self.injector.receive("odom", t):
            self.pub_odom.publish(self.bridge.to_ros_odom(payload))
            emitted += 1
        for payload in self.injector.receive("scan", t):
            self.pub_scan.publish(self.bridge.to_ros_scan(payload))
            emitted += 1
        return emitted

    def report(self) -> Dict[str, object]:
        return self.injector.report()


# ────────────────────────────── 제어기 + 실행 루프 ──────────────────────────────
class StubController:
    """`/cmd_vel_in` 에 하트비트를 보내는 제어기(실제 `ros2 topic pub` 자리)."""

    def __init__(
        self, graph: StubTopicGraph, runtime: StubRosRuntime, topic: str = "/cmd_vel_in"
    ) -> None:
        self.graph = graph
        self.runtime = runtime
        self.pub = graph.create_publisher(topic)
        self.sent = 0

    def send(self, linear: float, angular: float = 0.0) -> None:
        from sim.ros2_bridge import Twist as BridgeTwist

        self.pub.publish(self.runtime.to_ros_twist(BridgeTwist(linear, angular)))
        self.sent += 1


@dataclass
class E2ERun:
    """한 번의 E2E 실행 결과 — 그래프 이력 + 틱별 상태 + 계측."""

    graph: StubTopicGraph
    bridge: StubBridgeNode
    proxy: Optional[StubProxyNode]
    controller: StubController
    results: List[object]
    timeline: List[
        Tuple[float, str, float, float]
    ]  # (t, state, applied_v, distance_from_start)

    def odom_topic(self) -> str:
        return "/odom_faulty" if self.proxy is not None else "/odom"

    def scan_topic(self) -> str:
        return "/scan_faulty" if self.proxy is not None else "/scan"

    def distance(self) -> float:
        return self.timeline[-1][3] if self.timeline else 0.0


def run_e2e(
    *,
    duration: float = 2.0,
    heartbeat: float = 0.1,
    linear: float = 0.3,
    proxy_config=None,
    proxy_profile=None,
    bridge_config=None,
    estop_at: Optional[float] = None,
    estop_release_at: Optional[float] = None,
    stop_commands_at: Optional[float] = None,
    with_proxy: bool = True,
    beams: int = 181,
    watchdog_timeout: float = 0.5,
) -> E2ERun:
    """스텁 노드 2개(브리지·프록시) + 제어기를 실제 시간 순서로 돌린다.

    한 제어 주기(= 물리 1틱)의 순서는 실제 스택과 같다.

        ① 제어기 → `/cmd_vel_in` 발행
        ② 프록시 flush → 지연 0 인 명령이 `/cmd_vel` 로 도착 → 브리지 콜백
        ③ 브리지 tick → 안전 판정 → 물리 1틱 → `/odom`·`/scan`·`/estop_state` 발행
        ④ 프록시 flush → 텔레메트리가 `/odom_faulty`·`/scan_faulty` 로 도착

    `estop_at`/`estop_release_at` 은 `/estop` 토픽(Bool)을 발행한다 — 브리지가 직접 구독하는 안전 토픽.
    `stop_commands_at` 이후로는 하트비트를 끊는다(Watchdog 자동 정지 확인).
    """
    from sim.ros2_bridge import BridgeConfig, Twist as BridgeTwist

    with StubRosRuntime() as runtime:
        graph = runtime.graph
        bridge = StubBridgeNode(
            graph,
            config=bridge_config or BridgeConfig(watchdog_timeout_s=watchdog_timeout),
            beams=beams,
        )
        proxy = (
            StubProxyNode(graph, config=proxy_config, profile=proxy_profile)
            if with_proxy
            else None
        )
        if proxy is not None:
            proxy.bind_clock(lambda: bridge.sim_time)  # `use_sim_time` 과 같은 의미
        controller = StubController(graph, runtime)
        estop_pub = graph.create_publisher("/estop")

        period = 0.02
        results: List[object] = []
        timeline: List[Tuple[float, str, float, float]] = []
        start_xy = bridge.sim.pose[:2]
        last_cmd_send = -1.0
        estop_state = False
        release_done = False

        ticks = max(1, int(round(duration / period)))
        for _ in range(ticks):
            now = bridge.sim.time

            # ① 제어기 하트비트 (마지막 명령은 구간 직전에 보낸다 — CLI 데모와 같은 규칙)
            if stop_commands_at is None or now < stop_commands_at - 1e-9:
                if now + 1e-9 >= last_cmd_send + heartbeat:
                    controller.send(linear)
                    last_cmd_send = now

            # ② 안전 토픽 — 안전 채널은 주입을 우회하므로 프록시를 거치지 않는다
            if estop_at is not None and not estop_state and now + 1e-9 >= estop_at:
                estop_pub.publish(Bool(True))
                estop_state = True
            if (
                estop_state
                and estop_release_at is not None
                and not release_done
                and now + 1e-9 >= estop_release_at
            ):
                estop_pub.publish(Bool(False))
                release_done = True

            if proxy is not None:
                proxy.flush()  # ② 명령 도착

            result = bridge.tick()  # ③
            results.append(result)

            if proxy is not None:
                proxy.flush()  # ④ 텔레메트리 도착

            sample = result.sample
            distance = math.hypot(sample.x - start_xy[0], sample.y - start_xy[1])
            timeline.append(
                (
                    round(result.t, 6),
                    result.state.value,
                    result.command.linear_x,
                    round(distance, 6),
                )
            )

        return E2ERun(
            graph=graph,
            bridge=bridge,
            proxy=proxy,
            controller=controller,
            results=results,
            timeline=timeline,
        )


# ────────────────────────────── 소스 대조 도우미 ──────────────────────────────
def topics_declared_in_source(path: Path, kind: str) -> Tuple[str, ...]:
    """소스에서 `create_publisher(...)` / `create_subscription(...)` 의 토픽 문자열을 뽑는다.

    문자열 리터럴만 본다 — 노드 배선이 기본 인자로 토픽을 받는 경우(프록시)는
    `default_topic_arguments()` 로 읽는다.
    """
    text = path.read_text(encoding="utf-8")
    pattern = rf"create_{kind}\([^)]*?[\"'](/[a-z_]+)[\"']"
    found = re.findall(pattern, text)
    # 순서를 보존하면서 중복 제거
    unique: List[str] = []
    for topic in found:
        if topic not in unique:
            unique.append(topic)
    return tuple(unique)


def default_topic_arguments(path: Path) -> Dict[str, str]:
    """`cmd_vel_in: str = "/cmd_vel_in"` 같은 기본 인자 6개를 읽는다(프록시 배선 계약)."""
    text = path.read_text(encoding="utf-8")
    pairs = re.findall(
        r"(cmd_vel_in|cmd_vel_out|odom_in|odom_out|scan_in|scan_out)\s*:\s*str\s*=\s*[\"']([^\"']+)[\"']",
        text,
    )
    return {name: topic for name, topic in pairs}
