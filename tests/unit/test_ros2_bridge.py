"""Day 3 — `sim/ros2_bridge.py` 헤드리스 검증.

ROS2(rclpy)가 없는 환경에서도 브리지의 **안전 거동(Watchdog · E-Stop)** 과
**토픽 발행(/odom · /scan)** 을 검증한다. 이게 이중 실행 모드 설계의 목적이다 —
같은 코어를 ROS2 유무와 무관하게 CI 에서 돌릴 수 있어야 한다.

MuJoCo 물리 모델이 필요한 테스트는 `HeadlessDiffDriveSim` 을 쓰므로
`pip install -r requirements.txt` 또는 Docker 컨테이너에서 실행한다.

    pytest -q tests/unit/test_ros2_bridge.py
"""

from __future__ import annotations

import json
import math

import pytest

from sim.ros2_bridge import (
    ROS2_AVAILABLE,
    BridgeConfig,
    InMemoryTransport,
    LaserScanFrame,
    OdometryFrame,
    ROS2BridgeCore,
    ROS2BridgeNode,
    ROS2UnavailableError,
    SafetyState,
    SimBridgeRunner,
    Twist,
    build_script,
    main,
    safety_response,
    summarize,
    to_ros_odom,
)

DT = 0.02          # 제어 주기 [s]
CMD_PERIOD = 0.1   # 데모가 /cmd_vel 을 다시 보내는 주기 [s]


# ────────────────────────────── 픽스처 ──────────────────────────────
@pytest.fixture(scope="module")
def sim_factory():
    """MuJoCo 시뮬레이터 팩토리(모듈 단위 재사용 — 모델 로드가 비싸다)."""
    from sim.mujoco_sim import HeadlessDiffDriveSim

    def make(pose=(0.0, 0.0, 0.0)):
        sim = HeadlessDiffDriveSim()
        if pose != (0.0, 0.0, 0.0):
            sim.reset(pose=pose)
        return sim

    return make


@pytest.fixture()
def runner(sim_factory):
    transport = InMemoryTransport()
    runner = SimBridgeRunner(sim_factory(), transport, BridgeConfig())
    return runner, transport


# ────────────────────────────── 코어: Watchdog ──────────────────────────────
def test_watchdog_holds_command_then_trips_exactly_at_timeout():
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.25))
    core.on_cmd_vel(Twist(0.3, 0.1), 0.0)

    # 타임아웃 직전까지는 마지막 명령을 그대로 유지한다
    assert core.tick(0.24) == Twist(0.3, 0.1)
    assert core.state is SafetyState.NOMINAL

    # 타임아웃 경계에서 자동 정지(fail-safe)
    assert core.tick(0.25) == Twist()
    assert core.state is SafetyState.WATCHDOG_STOP
    assert core.stats.watchdog_trips == 1

    # 이후 틱이 반복돼도 트리거는 1회만 기록된다(로그 폭주 방지)
    for i in range(1, 10):
        assert core.tick(0.25 + i * DT).is_zero
    assert core.stats.watchdog_trips == 1


def test_watchdog_recovers_on_new_command_only():
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.2))
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    core.tick(0.2)
    assert core.state is SafetyState.WATCHDOG_STOP

    # 정지 상태를 유지하는 틱이 지나가도 스스로 복귀하지 않는다
    assert core.tick(0.22).is_zero
    assert core.state is SafetyState.WATCHDOG_STOP

    core.on_cmd_vel(Twist(0.2, 0.0), 0.24)
    assert core.state is SafetyState.NOMINAL
    assert core.stats.watchdog_recoveries == 1
    assert core.tick(0.24) == Twist(0.2, 0.0)


def test_invalid_command_does_not_refresh_watchdog():
    """NaN 이 계속 흐르면 마지막 정상 명령이 영원히 살아남는 사고가 난다 — 재현 방지."""
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.2))
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    for i in range(1, 11):
        t = i * DT
        core.on_cmd_vel(Twist(float("nan"), 0.0), t)
        core.tick(t)
    assert core.stats.cmd_vel_invalid == 10
    assert core.state is SafetyState.WATCHDOG_STOP
    assert core.tick(0.22).is_zero


def test_command_saturation_at_bridge_limits():
    core = ROS2BridgeCore(BridgeConfig(max_linear_speed=0.5, max_angular_speed=2.0))
    core.on_cmd_vel(Twist(9.9, -9.9), 0.0)
    assert core.last_cmd == Twist(0.5, -2.0)
    assert core.stats.cmd_vel_clamped == 1


# ────────────────────────────── 코어: E-Stop ──────────────────────────────
def test_estop_blocks_motion_and_ignores_commands():
    core = ROS2BridgeCore(BridgeConfig())
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    core.engage_estop(0.5, "test")
    assert core.state is SafetyState.ESTOP

    # E-Stop 중 인가 명령은 언제나 0 이고, 수신분은 거부로 집계된다
    for i in range(5):
        assert core.on_cmd_vel(Twist(0.3, 0.0), 0.5 + i * DT).is_zero
        assert core.tick(0.5 + i * DT).is_zero
    assert core.stats.cmd_vel_rejected == 5


def test_estop_release_requires_fresh_command():
    core = ROS2BridgeCore(BridgeConfig())
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    core.engage_estop(0.5, "test")
    core.release_estop(1.0)
    assert core.state is SafetyState.NOMINAL

    # 해제 직후 옛 명령을 재생하면 안 된다(끊긴 사이 쌓인 명령 재실행 = 실제 사고 경로)
    assert core.last_cmd_time is None
    assert core.tick(1.0).is_zero

    core.on_cmd_vel(Twist(0.2, 0.0), 1.1)
    assert core.tick(1.1) == Twist(0.2, 0.0)


# ────────────────────────────── 발행: /odom · /scan ──────────────────────────────
def test_drive_publishes_odom_and_scan_at_configured_rates(runner):
    r, transport = runner
    results = r.run(2.0, build_script("drive", duration=2.0, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))

    ticks = len(results)
    assert ticks == pytest.approx(2.0 / DT)
    assert len(transport.odom) == ticks                      # 50 Hz = 매 제어 주기
    assert len(transport.scan) == pytest.approx(10 * 2.0, abs=1)   # 10 Hz
    assert transport.estop_state, "estop_state 하트비트가 없다"

    odom = transport.odom[-1]
    assert isinstance(odom, OdometryFrame)
    assert odom.frame_id == "odom" and odom.child_frame_id == "base_link"
    assert len(odom.pose_covariance) == 36

    scan = transport.scan[0]
    assert isinstance(scan, LaserScanFrame)
    assert scan.beam_count == 181
    assert math.degrees(scan.angle_min) == pytest.approx(-135.0)
    assert math.degrees(scan.angle_max) == pytest.approx(135.0)
    assert math.degrees(scan.angle_increment) == pytest.approx(1.5)
    assert all(scan.range_min <= r <= scan.range_max for r in scan.ranges)
    assert scan.frame_id == "lidar_link"

    # 스탬프는 시뮬레이션 시계로 단조 증가
    stamps = [f.stamp for f in transport.odom]
    assert stamps == sorted(stamps)


def test_scan_beam_order_matches_ros_angle_convention(sim_factory):
    """ranges[0] 은 angle_min(오른쪽) 이어야 한다 — 좌우가 뒤집히면 회피 로직이 반대로 돈다.

    로봇을 (0, -1.0) 로 옮기면 동쪽 벽 모서리가 좌전방(+48°)에만 걸리고 우측(-48°)은 비어 있다.
    """
    r = SimBridgeRunner(sim_factory(pose=(0.0, -1.0, 0.0)), InMemoryTransport(), BridgeConfig())
    r.run(DT)
    scan = r.transport.scan[-1]  # type: ignore[attr-defined]

    left = scan.range_at(math.radians(48))
    right = scan.range_at(math.radians(-48))
    assert left < 3.5, f"좌전방 빔이 벽을 못 봤다: {left:.3f} m"
    assert right > 4.5, f"우측 빔이 비어 있지 않다: {right:.3f} m"
    # 같은 지점을 빔 인덱스로도 확인: +48° 는 정중앙(90)보다 큰 인덱스
    idx = round((math.radians(48) - scan.angle_min) / scan.angle_increment)
    assert idx > scan.beam_count // 2
    assert scan.ranges[idx] == pytest.approx(left)


def test_odom_tracks_ground_truth_within_bounds(runner):
    r, transport = runner
    r.run(1.5, build_script("drive", duration=1.5, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))
    odom = transport.odom[-1]
    truth_disp = math.hypot(odom.truth_x - 0.0, odom.truth_y - 0.0)  # type: ignore[operator]
    assert truth_disp > 0.35, "로봇이 실제로 전진하지 않았다"
    assert odom.position_error_m is not None
    assert odom.position_error_m < 0.05, f"오도메트리 오차 {odom.position_error_m:.3f} m"


# ────────────────────────────── 시뮬레이터 폐루프 안전정지 ──────────────────────────────
def test_watchdog_stops_moving_robot_in_sim(runner):
    r, transport = runner
    results = r.run(4.0, build_script("watchdog", duration=4.0, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))
    summary = summarize(r, results, "watchdog")

    assert summary["state_sequence"] == ["NOMINAL", "WATCHDOG_STOP", "NOMINAL"]
    assert summary["stats"]["watchdog_trips"] == 1  # type: ignore[index]

    safety = summary["safety"]
    assert safety is not None
    assert safety["command_zero_latency_s"] <= DT + 1e-9, "명령 0 인가가 1 제어 주기를 넘었다"
    assert safety["stop_distance_m"] < 0.03, f"정지 오버슈트 {safety['stop_distance_m']:.3f} m"
    # 정지 후에는 실제로 서 있어야 한다(정지 구간 위치 변동 < 2 mm)
    after = [x.sample for x in results if x.t > safety["trigger_t"] + 0.6 and x.state is SafetyState.WATCHDOG_STOP]
    assert after, "정지 구간 샘플이 없다"
    assert max(p.x for p in after) - min(p.x for p in after) < 0.002


def test_estop_stops_robot_while_commands_keep_arriving(runner):
    r, transport = runner
    results = r.run(3.0, build_script("estop", duration=3.0, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))
    summary = summarize(r, results, "estop")

    assert summary["state_sequence"] == ["NOMINAL", "ESTOP", "NOMINAL"]
    # E-Stop 중에도 명령은 계속 들어왔고 전부 차단됐다
    assert summary["stats"]["cmd_vel_rejected"] >= 5  # type: ignore[index]
    blocked = [x for x in results if x.state is SafetyState.ESTOP]
    assert blocked and all(x.command.is_zero for x in blocked)
    assert all(abs(x.sample.v) < 0.25 for x in blocked[5:]), "E-Stop 후 로봇이 계속 달렸다"

    safety = summary["safety"]
    assert safety["cause"] == "estop_engaged"
    assert safety["command_zero_latency_s"] <= DT + 1e-9


def test_release_without_new_command_does_not_move(runner):
    r, transport = runner
    results = r.run(3.5, build_script("estop", duration=3.5, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))
    events = {e.kind: e for e in r.core.events}
    release_t = events["estop_released"].t
    resume = [x for x in results if x.t > release_t and x.t < release_t + 0.3]
    assert len(resume) > 5
    span = max(x.sample.x for x in resume) - min(x.sample.x for x in resume)
    assert span < 0.002, f"해제 후 새 명령 없이 {span * 1000:.1f} mm 움직였다"

    # 새 명령이 오면 다시 달린다
    assert results[-1].sample.x > resume[-1].sample.x + 0.05


def test_safety_response_measures_settle_not_spike(runner):
    r, transport = runner
    results = r.run(4.0, build_script("watchdog", duration=4.0, linear=0.3, angular=0.0, cmd_period=CMD_PERIOD))
    trigger = next(e.t for e in r.core.events if e.kind == "watchdog_triggered")
    resp = safety_response(results, trigger)
    assert resp["command_zero_latency_s"] <= DT + 1e-9
    assert 0.0 < resp["full_stop_latency_s"] < 1.0
    assert resp["stop_distance_m"] < 0.03


# ────────────────────────────── 재현성 ──────────────────────────────
def test_identical_runs_reproduce_bitwise(sim_factory):
    def run_once():
        r = SimBridgeRunner(sim_factory(), InMemoryTransport(), BridgeConfig())
        res = r.run(1.0, build_script("drive", duration=1.0, linear=0.3, angular=0.2, cmd_period=CMD_PERIOD))
        return [(round(x.sample.x, 9), round(x.sample.yaw, 9)) for x in res]

    assert run_once() == run_once()


# ────────────────────────────── ROS2 유무 ──────────────────────────────
@pytest.mark.skipif(ROS2_AVAILABLE, reason="ROS2 가 설치된 환경에서는 미설치 경로를 검증하지 않는다")
def test_without_ros2_node_raises_with_hint(sim_factory):
    with pytest.raises(ROS2UnavailableError) as excinfo:
        ROS2BridgeNode(sim_factory(), BridgeConfig())
    assert "rclpy" in str(excinfo.value)
    with pytest.raises(ROS2UnavailableError):
        to_ros_odom(OdometryFrame(stamp=0.0, x=0.0, y=0.0, yaw=0.0, vx=0.0, wz=0.0))


# ────────────────────────────── CLI ──────────────────────────────
def test_cli_watchdog_demo_prints_json(capsys):
    assert main(["--demo", "watchdog", "--duration", "3", "--json"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{") :])
    assert payload["demo"] == "watchdog"
    assert payload["final_state"] == "NOMINAL"
    assert payload["stats"]["watchdog_trips"] == 1
    assert payload["published"]["odom"] == pytest.approx(150, abs=1)
    assert payload["safety"]["command_zero_latency_s"] <= DT + 1e-9


def test_cli_scan_demo(capsys):
    assert main(["--demo", "scan"]) == 0
    out = capsys.readouterr().out
    assert "181 beams" in out
    assert "[-135.0, +135.0]" in out
