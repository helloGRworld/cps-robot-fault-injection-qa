"""Day 10 — 실환경 ROS2 토픽 흐름의 **프로토콜 계약**을 rclpy 없이 고정한다.

컨테이너(ROS2 Humble)에서는 `docker/e2e/ros2_e2e_probe.py` 가 실제 rclpy 노드 3개(브리지·프록시·
모니터)를 띄워 같은 흐름을 확인한다. 이 파일은 그 흐름이 **CI 에서도** 돈다는 것을 보장한다 —
rclpy 가 없어도 깨질 수 있는 것(토픽 이름·메시지 필드·왕복 변환·안전정지 전파·텔레메트리 지연)을
스텁 런타임 위에서 실제 변환 코드로 검사한다.

검사하는 계약
    ① 노드 소스가 선언한 토픽 = `stub_ros2.TOPIC_CONTRACT` (한 글자만 틀려도 실기에서 침묵한다)
    ② `/estop_state` QoS 는 transient_local (늦게 붙은 모니터가 마지막 상태를 놓치지 않는다)
    ③ 제어기 → `/cmd_vel_in` → 프록시 → `/cmd_vel` → 브리지 → 물리 → `/odom`·`/scan` → 프록시 →
       `/odom_faulty`·`/scan_faulty` 의 닫힌 고리가 실제로 돈다
    ④ `/estop` 은 링크 장애(100 % 유실·500 ms 지연)를 우회해 1 제어 주기 안에 정지를 전파한다
    ⑤ Watchdog 정지는 `/estop_state` 에 나타나지 않는다(Bool 은 E-Stop 래치 전용) — 문서화된 계약
    ⑥ 텔레메트리 지연은 링크를 늦출 뿐 브리지 발행률을 바꾸지 않는다

    pytest -q tests/e2e
    docker/e2e/run_e2e.sh            # rclpy 있으면 실제 노드 프로브, 없으면 이 파일
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from fault_injector.profiles import BurstLossProfile
from fault_injector.proxy_node import FaultConfig, LinkFault
from sim.ros2_bridge import (
    BridgeConfig,
    LaserScanFrame,
    OdometryFrame,
    SafetyState,
    Twist,
)
from tests.e2e.stub_ros2 import (
    ESTOP_STATE_QOS,
    REPO_ROOT,
    TOPIC_CONTRACT,
    StubRosRuntime,
    default_topic_arguments,
    run_e2e,
    topics_declared_in_source,
)

BRIDGE_SOURCE = REPO_ROOT / "sim" / "ros2_bridge.py"
PROXY_SOURCE = REPO_ROOT / "fault_injector" / "proxy_node.py"


# ────────────────────────────── ① 토픽 이름 계약 ──────────────────────────────
def test_bridge_topics_match_the_node_source():
    """브리지가 구독/발행하는 토픽이 계약 표와 소스에서 같아야 한다."""
    subscribed = topics_declared_in_source(BRIDGE_SOURCE, "subscription")
    published = topics_declared_in_source(BRIDGE_SOURCE, "publisher")

    assert set(subscribed) == set(TOPIC_CONTRACT["bridge"]["sub"])
    # `/ground_truth` 는 publish_ground_truth 설정에서만 켜지는 선택 토픽이다
    assert set(published) - {"/ground_truth"} == set(TOPIC_CONTRACT["bridge"]["pub"])
    assert "/ground_truth" in published, (
        "정답 자세 토픽 선언이 사라졌다(리포트 비교 기준)"
    )


def test_proxy_topics_match_its_default_arguments():
    """프록시는 토픽을 기본 인자로 받는다 — 기본값이 곧 배선 계약이다."""
    defaults = default_topic_arguments(PROXY_SOURCE)
    assert (
        defaults["cmd_vel_in"],
        defaults["odom_in"],
        defaults["scan_in"],
    ) == TOPIC_CONTRACT["proxy"]["sub"]
    assert (
        defaults["cmd_vel_out"],
        defaults["odom_out"],
        defaults["scan_out"],
    ) == TOPIC_CONTRACT["proxy"]["pub"]


def test_stub_graph_wires_the_same_topics_as_the_contract():
    run = run_e2e(duration=0.4)
    for topic in TOPIC_CONTRACT["bridge"]["sub"] + TOPIC_CONTRACT["proxy"]["sub"]:
        assert run.graph.subscriber_count(topic) >= 1, f"{topic} 에 구독자가 없다"
    for topic in TOPIC_CONTRACT["proxy"]["pub"]:
        assert run.graph.count(topic) > 0, f"{topic} 으로 발행된 메시지가 없다"


def test_estop_state_qos_is_transient_local_in_source():
    """`/estop_state` 는 늦게 접속한 구독자도 마지막 값을 받아야 한다."""
    text = BRIDGE_SOURCE.read_text(encoding="utf-8")
    assert "DurabilityPolicy.TRANSIENT_LOCAL" in text
    assert "ESTOP_QOS" in text
    assert ESTOP_STATE_QOS == {"depth": 1, "durability": "TRANSIENT_LOCAL"}


# ────────────────────────────── ② 메시지 왕복 ──────────────────────────────
def test_odometry_roundtrip_preserves_pose_and_twist():
    frame = OdometryFrame(
        stamp=1.234,
        x=1.5,
        y=-0.25,
        yaw=0.7,
        vx=0.31,
        wz=-0.2,
        truth_x=1.6,
        truth_y=-0.2,
    )
    with StubRosRuntime() as runtime:
        msg = runtime._bridge.to_ros_odom(frame)
        back = runtime.from_ros_odom(msg)
    assert (
        msg.header.stamp.sec == 1 and abs(msg.header.stamp.nanosec - 234_000_000) <= 1
    )
    assert back.stamp == pytest.approx(frame.stamp, abs=1e-6)
    assert (back.x, back.y) == pytest.approx((frame.x, frame.y))
    assert back.yaw == pytest.approx(frame.yaw, abs=1e-9)
    assert (back.vx, back.wz) == pytest.approx((frame.vx, frame.wz))
    assert back.frame_id == "odom" and back.child_frame_id == "base_link"
    assert len(msg.pose.covariance) == 36 and len(msg.twist.covariance) == 36


def test_laser_scan_roundtrip_preserves_geometry():
    frame = LaserScanFrame(
        stamp=0.5,
        angle_min=math.radians(-135),
        angle_max=math.radians(135),
        angle_increment=math.radians(1.5),
        ranges=tuple(1.0 + 0.01 * i for i in range(181)),
        scan_time=0.1,
    )
    with StubRosRuntime() as runtime:
        msg = runtime._bridge.to_ros_scan(frame)
        back = runtime.from_ros_scan(msg)
    assert back.beam_count == 181
    assert (back.angle_min, back.angle_max) == pytest.approx(
        (frame.angle_min, frame.angle_max)
    )
    assert back.ranges == pytest.approx(frame.ranges)
    assert back.scan_time == pytest.approx(0.1) and back.frame_id == "lidar_link"


def test_twist_roundtrip_and_estop_bool():
    with StubRosRuntime() as runtime:
        msg = runtime.to_ros_twist(Twist(0.42, -0.15))
        assert (msg.linear.x, msg.angular.z) == (0.42, -0.15)
        assert Twist.from_ros(msg) == Twist(0.42, -0.15)
        assert runtime._bridge.to_ros_bool(_estop_frame(True)).data is True


def _estop_frame(active: bool):
    from sim.ros2_bridge import EstopFrame

    return EstopFrame(stamp=0.0, active=active, state=SafetyState.ESTOP)


# ────────────────────────────── ③ 닫힌 고리 ──────────────────────────────
def test_cmd_vel_flow_drives_the_robot_through_the_proxy():
    run = run_e2e(duration=2.0)
    assert run.controller.sent == 20
    assert run.graph.count("/cmd_vel") == run.controller.sent, (
        "프록시가 명령을 흘리지 않았다"
    )
    assert run.graph.count("/cmd_vel_in") == run.controller.sent
    assert [m.linear.x for m in run.graph.messages("/cmd_vel")] == [0.3] * 20
    assert run.distance() > 0.5, (
        f"닫힌 고리가 로봇을 움직이지 못했다: {run.distance():.3f} m"
    )
    assert run.bridge.core.state is SafetyState.NOMINAL


def test_odom_and_scan_arrive_on_the_telemetry_topics_at_configured_rates():
    run = run_e2e(duration=2.0)
    odom = run.graph.messages("/odom")
    odom_faulty = run.graph.messages("/odom_faulty")
    scan = run.graph.messages("/scan")
    scan_faulty = run.graph.messages("/scan_faulty")

    assert len(odom) == 100, f"/odom 50 Hz 가 아니다: {len(odom)}"
    assert len(odom_faulty) == len(odom), "지연 0 에서는 프록시가 프레임을 잃지 않는다"
    assert len(scan) == 21 and len(scan_faulty) == 21, (
        f"/scan 10 Hz 가 아니다: {len(scan)}"
    )

    first = odom_faulty[0]
    assert first.header.frame_id == "odom" and first.child_frame_id == "base_link"
    yaw = 2.0 * math.atan2(first.pose.pose.orientation.z, first.pose.pose.orientation.w)
    assert abs(yaw) < 1e-6
    xs = [m.pose.pose.position.x for m in odom_faulty]
    # 엔코더 오도메트리는 슬립으로 mm 단위 뒤춤이 있다 — 추세(전진)만 본다
    assert xs[-1] - xs[0] > 0.5, (
        f"/odom x 가 전진을 반영하지 않는다: {xs[0]:.3f} → {xs[-1]:.3f}"
    )
    assert all(b >= a - 2e-3 for a, b in zip(xs, xs[1:])), (
        "오도메트리가 비정상적으로 뒤로 갔다"
    )

    scan0 = scan_faulty[0]
    assert len(scan0.ranges) == 181 and scan0.header.frame_id == "lidar_link"
    assert scan0.angle_min == pytest.approx(math.radians(-135))
    assert all(scan0.range_min <= r <= scan0.range_max for r in scan0.ranges)

    # 상태 하트비트도 흐른다(2 Hz · 변화 시 즉시)
    assert run.graph.count("/estop_state") >= 3


# ────────────────────────────── ④ E-Stop 전파 ──────────────────────────────
def test_estop_stops_the_robot_within_one_control_cycle():
    run = run_e2e(duration=2.5, estop_at=1.0, estop_release_at=2.0)
    at_estop = next(d for t, s, v, d in run.timeline if t >= 1.0 - 1e-9)
    after = next(d for t, s, v, d in run.timeline if t >= 1.5 - 1e-9)
    # 인가 명령은 ESTOP 상태인 모든 틱에서 0 이다(진입 틱은 직전 명령이 이미 인가된 뒤다)
    assert all(v == 0.0 for t, s, v, _ in run.timeline if s == "ESTOP"), (
        "E-Stop 중 인가 명령이 0 이 아니다"
    )
    assert after - at_estop < 0.02, f"E-Stop 후 {after - at_estop:.3f} m 더 갔다"
    assert any(m.data is True for m in run.graph.messages("/estop_state"))
    assert run.bridge.core.state is SafetyState.NOMINAL
    assert run.timeline[-1][3] > after + 0.1, "해제 후 새 명령으로 재출발하지 않았다"


def test_estop_release_without_a_fresh_command_does_not_replay_the_old_one():
    """해제 직후 옛 명령 재생 금지 — 끊긴 사이 쌓인 명령 재실행이 실제 사고 경로다."""
    run = run_e2e(
        duration=3.0, estop_at=0.8, stop_commands_at=0.9, estop_release_at=2.0
    )
    at_release = next(d for t, s, v, d in run.timeline if t >= 2.0 - 1e-9)
    assert run.bridge.core.state is SafetyState.NOMINAL
    assert run.distance() - at_release < 0.002, "해제 후 새 명령 없이 움직였다"
    assert run.bridge.core.stats.watchdog_trips == 0, (
        "해제가 last_cmd 를 지웠으므로 Watchdog 이 울릴 수 없다"
    )


def test_estop_bypasses_a_dead_and_slow_command_link():
    """안전 채널은 구조적 무손실 — 명령 링크가 100 % 유실·500 ms 지연이어도 정지는 도착한다."""
    config = FaultConfig(cmd=LinkFault(latency_s=0.5, drop_rate=1.0))
    run = run_e2e(duration=2.5, proxy_config=config, estop_at=1.0, estop_release_at=2.0)
    report = run.proxy.report()["channels"]["cmd_vel"]
    assert report["sent"] > 0 and report["delivered"] == 0, (
        "죽은 링크에서 명령이 전달됐다"
    )
    assert run.distance() < 0.01, "명령이 한 건도 도착하지 않았는데 로봇이 움직였다"
    assert any(m.data is True for m in run.graph.messages("/estop_state"))
    assert all(v == 0.0 for t, s, v, _ in run.timeline if t >= 1.0 - 1e-9)


def test_burst_loss_does_not_block_the_estop_channel():
    profile = BurstLossProfile(period_s=0.5, burst_s=0.4, first_s=0.3, loss_rate=1.0)
    run = run_e2e(duration=2.0, proxy_profile=profile, estop_at=1.4)
    # 100 ms 하트비트 · 0.4 s 버스트 → 연속 4 프레임 유실(같은 총량의 균일 유실은 2~3)
    assert run.proxy.injector.stats["cmd_vel"].max_drop_streak >= 4, (
        "버스트가 명령을 연속으로 버리지 않았다"
    )
    assert any(m.data is True for m in run.graph.messages("/estop_state"))
    assert run.bridge.core.state is SafetyState.ESTOP


# ────────────────────────────── ⑤ Watchdog 계약 ──────────────────────────────
def test_watchdog_stop_is_visible_only_through_odom_not_estop_state():
    """`/estop_state` Bool 은 E-Stop 래치 전용이다 — Watchdog 정지는 텔레메트리로만 보인다.

    이건 의도된 계약이다: Watchdog 은 자동 복귀하는 상태이고, E-Stop 은 사람이 푼다.
    Bool 하나에 둘을 섞으면 모니터가 \"사람이 눌렀나\"를 알 수 없다. 그래서 관측자는
    `/odom` twist 가 0 이 되는 것으로 정지를 읽어야 한다(README·ARCHITECTURE 에 명시).
    """
    run = run_e2e(duration=2.0, stop_commands_at=1.0)
    assert run.bridge.core.state is SafetyState.WATCHDOG_STOP
    assert not any(m.data is True for m in run.graph.messages("/estop_state")), (
        "Watchdog 정지가 E-Stop 으로 보고됐다"
    )
    odom_v = [m.twist.twist.linear.x for m in run.graph.messages("/odom_faulty")]
    assert abs(odom_v[-1]) < 2e-3, (
        f"정지 후 /odom twist 가 남아 있다: {odom_v[-1]:.4f} m/s"
    )
    stopped = next(d for t, s, v, d in run.timeline if t >= 1.8 - 1e-9)
    assert run.timeline[-1][3] - stopped < 0.01, "Watchdog 정지 후에도 로봇이 나아갔다"


# ────────────────────────────── ⑥ 텔레메트리 지연 ──────────────────────────────
def test_telemetry_latency_delays_the_faulty_topic_but_not_the_bridge():
    config = FaultConfig(odom=LinkFault(latency_s=0.1))
    run = run_e2e(duration=1.0, proxy_config=config)
    odom = run.graph.messages("/odom")
    delayed = run.graph.messages("/odom_faulty")
    assert len(odom) == 50, "프록시가 브리지 발행을 막았다"
    assert len(delayed) == 45, (
        f"100 ms 지연이면 마지막 5 프레임이 아직 이동 중이다: {len(delayed)}"
    )
    last_stamp = delayed[-1].header.stamp.sec + delayed[-1].header.stamp.nanosec * 1e-9
    assert 0.85 <= last_stamp <= 0.92, f"도착한 마지막 프레임 stamp {last_stamp:.3f}s"
    stats = run.proxy.report()["channels"]["odom"]
    assert stats["delay_ms"]["mean"] == pytest.approx(100, abs=1)


# ────────────────────────────── ⑦ 결정론 ──────────────────────────────
def test_the_whole_stack_is_deterministic():
    def once():
        run = run_e2e(duration=1.2, estop_at=0.6, estop_release_at=0.9)
        return run.timeline

    assert once() == once()
