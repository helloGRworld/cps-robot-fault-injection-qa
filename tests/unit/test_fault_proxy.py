"""Day 4 — `fault_injector/proxy_node.py` 검증.

ROS2(rclpy)·MuJoCo 없이도 도는 주입기 코어 테스트는 `tests/unit/test_fault_injector.py` 로
분리했고, 여기에는 **헤드리스 MuJoCo 폐루프에 앉혔을 때** "장애가 실제 로봇 거동을 어떻게
바꾸는가"를 재는 통합 테스트만 둔다. Day 3 의 `safety_response` ·
`summarize` 를 그대로 재사용하므로, 장애 주입 결과를 안전정지 지표와 같은 자로 비교한다.
이렇게 나눠 두면 폐루프 검증이 깨졌을 때 "코어가 틀렸나, 조립이 틀렸나"를 먼저 가를 수 있다.

이 파일이 고정하는 주장(포트폴리오의 근거)

1. 같은 시드·같은 스크립트는 비트 단위로 재현된다.
2. **일정 지연은 Watchdog 을 울리지 않는다.** Watchdog 이 보는 것은 명령의 나이가 아니라
   도착 간격이기 때문이다. 대신 끊은 뒤 더 오래 간다(반응 지연 = 링크 지연 + 타임아웃).
3. **간격을 벌리는 장애만 안전정지를 부른다.** 지연이 계단식으로 튀는 순간(핸드오버
   스파이크의 축소판) 살아 있는 링크에서도 오탐 정지가 발생하고, 그 구간의 명령은 전부
   차단된다. 무작위 유실도 하트비트 대비 충분히 크면 같은 일을 한다.
4. 첫 명령부터 100 % 유실되면 Watchdog 은 트리거되지 않는다 — 앵커가 없기 때문이다.
   로봇도 움직이지 않으므로 "안전"하지만, 이 침묵을 정상으로 읽으면 안 된다는 것이
   지표로 드러난다.
5. 센서 잡음은 물리를 바꾸지 않고 관측만 흐린다(궤적 비트 동일, odom 오차만 증가).

    pytest -q tests/unit/test_fault_proxy.py
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from fault_injector import proxy_node as P
from fault_injector.proxy_node import (
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    FaultProxyNode,
    LinkFault,
    NoiseConfig,
    UniformFaultProfile,
)
from sim.ros2_bridge import (
    ROS2_AVAILABLE,
    BridgeConfig,
    InMemoryTransport,
    ROS2UnavailableError,
    SafetyState,
    SimBridgeRunner,
    Twist,
    from_ros_odom,
    from_ros_scan,
    summarize,
)

DT = 0.02  # 제어 주기 [s]
CMD_PERIOD = 0.1  # /cmd_vel 하트비트 [s]


# ────────────────────────────── 픽스처 ──────────────────────────────
@pytest.fixture(scope="module")
def sim_factory():
    """MuJoCo 시뮬레이터 팩토리(모델 로드가 비싸 모듈 단위로 재사용)."""
    from sim.mujoco_sim import HeadlessDiffDriveSim

    def make():
        return HeadlessDiffDriveSim()

    return make


def _ch(report, channel: str):
    return report["channels"][channel]


class StepDelayProfile(UniformFaultProfile):
    """1.0~2.0 s 구간에만 /cmd_vel 지연을 +0.9 s 더하는 프로파일.

    Day 5 의 Wi-Fi 핸드오버 스파이크(`profiles.py`)가 이 모양을 시간 의존 프로파일로
    제품화한다. 여기서는 FaultProfile 이음새가 실제로 동작하는지, 그리고 그 계단이
    "살아 있는 링크에서 안전정지 오탐"을 만드는지 확인하는 데 쓴다.
    """

    def delay_s(self, channel: str, now: float, rng) -> float:
        base = super().delay_s(channel, now, rng)
        if channel == "cmd_vel" and 1.0 <= now < 2.0:
            return base + 0.9
        return base


# ────────────────────────────── 전송 shim ──────────────────────────────
def test_clean_proxy_is_bit_identical_to_direct_transport(sim_factory):
    """지연 0·유실 0 이면 프록시는 투명해야 한다 — 넣는 순간 물리가 바뀌면 안 된다."""
    script = P.build_demo_script(
        "hold", duration=1.0, linear=0.3, cmd_period=CMD_PERIOD
    )

    sim = sim_factory()
    direct = InMemoryTransport()
    direct_results = SimBridgeRunner(sim, direct, BridgeConfig()).run(1.0, script)

    sim2 = sim_factory()
    inner = InMemoryTransport()
    proxy = FaultInjectingTransport(
        inner, FaultInjector(FaultConfig(seed=0)), clock=lambda: sim2.time
    )
    proxy_results = SimBridgeRunner(sim2, proxy, BridgeConfig()).run(1.0, script)

    assert [round(r.sample.x, 12) for r in direct_results] == [
        round(r.sample.x, 12) for r in proxy_results
    ]
    assert [(f.stamp, f.x, f.y, f.yaw) for f in direct.odom] == [
        (f.stamp, f.x, f.y, f.yaw) for f in inner.odom
    ]
    assert len(inner.odom) == len(direct.odom) == len(direct_results)


# ────────────────────────────── 통합: 지연 ──────────────────────────────
def test_constant_latency_delays_motion_but_never_trips_watchdog():
    """일정 지연은 Watchdog 간격을 벌리지 않는다 — 대신 반응이 그만큼 늦어진다."""
    common = dict(script="cut", duration=4.0, cmd_period=CMD_PERIOD)
    baseline = P.run_case("baseline", FaultConfig(seed=0), **common)
    faulty = P.run_case(
        "latency", FaultConfig(seed=0, cmd=LinkFault(latency_s=0.4)), **common
    )
    m0, m1 = baseline["metrics"], faulty["metrics"]

    # (1) 명령은 정확히 0.4 s 늦게 적용된다
    assert m1["first_command_t"] - m0["first_command_t"] == pytest.approx(0.4, abs=DT)
    # (2) 끊은 뒤 정지 반응도 0.4 s 늦다 = 링크 지연 + Watchdog 타임아웃
    assert m1["stop_reaction_s"] - m0["stop_reaction_s"] == pytest.approx(
        0.4, abs=2 * DT
    )
    # (3) 그래서 제어기가 멈춘 뒤 더 멀리 간다(위험의 정체)
    assert m1["cut_travel_m"] - m0["cut_travel_m"] > 0.08
    # (4) 하지만 Watchdog 은 두 경우 모두 정확히 1회(끊은 뒤)만 울린다
    assert m0["watchdog_trips"] == m1["watchdog_trips"] == 1
    assert _ch(faulty["proxy"], "cmd_vel")["reordered"] == 0
    # (5) 지연은 이동이지 왜곡이 아니다 — 프레임 값은 그대로, 도착만 늦다
    stamps_published = {r.odom.stamp for r in _results_of(faulty)}
    stamps_delivered = {f.stamp for f in _inner_of(faulty).odom}
    assert stamps_delivered and stamps_delivered <= stamps_published


def _results_of(case):
    return case["results"]


def _inner_of(case):
    return case["inner"]


# ────────────────────────────── 통합: 유실 ──────────────────────────────
def test_loss_below_heartbeat_tolerance_is_masked():
    case = P.run_case(
        "drop40",
        FaultConfig(seed=0, cmd=LinkFault(drop_rate=0.4)),
        script="hold",
        duration=4.0,
    )
    ch = _ch(case["proxy"], "cmd_vel")
    assert ch["loss_pct"] > 25.0, "유실이 실제로 주입되지 않았다"
    assert case["metrics"]["watchdog_trips"] == 0, (
        "40 % 유실은 하트비트로 흡수돼야 한다"
    )
    assert ch["arrival_gap_ms"]["max"] < 500.0


def test_heavy_loss_trips_watchdog_while_sender_keeps_sending():
    case = P.run_case(
        "drop80",
        FaultConfig(seed=0, cmd=LinkFault(drop_rate=0.8)),
        script="hold",
        duration=4.0,
    )
    assert case["metrics"]["watchdog_trips"] >= 1, "80 % 유실인데 안전정지가 없었다"
    blocked = [r for r in case["results"] if r.state is SafetyState.WATCHDOG_STOP]
    assert blocked and all(r.command.is_zero for r in blocked)


def test_total_loss_from_the_first_command_moves_nothing_and_trips_nothing():
    """첫 명령부터 100 % 유실 — Watchdog 은 앵커가 없어 침묵한다(블라인드 스팟)."""
    case = P.run_case(
        "drop100",
        FaultConfig(seed=0, cmd=LinkFault(drop_rate=1.0)),
        script="hold",
        duration=4.0,
    )
    ch = _ch(case["proxy"], "cmd_vel")
    assert ch["delivered"] == 0 and ch["dropped"] == ch["sent"] == 40
    assert case["metrics"]["watchdog_trips"] == 0
    assert case["metrics"]["distance_m"] == pytest.approx(0.0, abs=1e-6)


def test_step_delay_causes_false_positive_stop_on_a_live_link():
    """핸드오버 스파이크 축소판 — 링크는 살아 있는데 명령 간격이 벌어져 안전정지가 난다."""
    from sim.mujoco_sim import HeadlessDiffDriveSim

    config = FaultConfig(seed=0)
    sim = HeadlessDiffDriveSim()
    injector = FaultInjector(config, StepDelayProfile(config))
    inner = InMemoryTransport()
    transport = FaultInjectingTransport(inner, injector, clock=lambda: sim.time)
    runner = SimBridgeRunner(sim, transport, BridgeConfig(watchdog_timeout_s=0.5))
    script = P.build_demo_script(
        "hold", duration=4.0, linear=0.3, cmd_period=CMD_PERIOD
    )
    results = runner.run(4.0, script)
    summary = summarize(runner, results, "step")

    assert summary["state_sequence"] == ["NOMINAL", "WATCHDOG_STOP", "NOMINAL"]
    trips = [e for e in runner.core.events if e.kind == "watchdog_triggered"]
    assert len(trips) == 1
    # 제어기는 4 s 내내 명령을 보냈다 — 즉 이것은 링크 단절이 아니라 지연 계단이다
    assert len(script) == 40
    blocked = [r for r in results if r.state is SafetyState.WATCHDOG_STOP]
    assert len(blocked) >= 10 and all(r.command.is_zero for r in blocked)
    # 스파이크가 끝나면 같은 링크로 스스로 복귀한다
    assert results[-1].state is SafetyState.NOMINAL
    assert summary["distance_m"] > 0.3


# ────────────────────────────── 통합: 잡음 ──────────────────────────────
def test_command_noise_shifts_applied_velocity_deterministically():
    config = FaultConfig(seed=1, noise=NoiseConfig(cmd_linear_mps=0.05))
    common = dict(script="hold", duration=2.0)
    case = P.run_case("cmd-noise", config, **common)
    again = P.run_case("cmd-noise", config, **common)

    assert case["metrics"]["applied_cmd_mean_mps"] == pytest.approx(0.3, abs=0.02)
    assert 0.03 <= case["metrics"]["applied_cmd_std_mps"] <= 0.07
    assert case["metrics"]["final_x_m"] == again["metrics"]["final_x_m"]


def test_odom_noise_grows_position_error_without_changing_physics():
    clean = P.run_case("clean", FaultConfig(seed=2), script="hold", duration=2.0)
    noisy = P.run_case(
        "odom-noise",
        FaultConfig(seed=2, noise=NoiseConfig(odom_xy_m=0.03)),
        script="hold",
        duration=2.0,
    )
    noise = noisy["metrics"]["odom_noise"]

    assert noise["samples"] == _ch(noisy["proxy"], "odom")["delivered"]
    assert noise["rms_m"] == pytest.approx(
        0.03 * math.sqrt(2.0), rel=0.2
    )  # 2축 가우시안
    assert noise["max_m"] < 0.03 * 6.0
    # 잡음은 관측만 흐린다: 물리 궤적은 기준선과 비트 단위로 같다
    assert noisy["metrics"]["final_x_m"] == clean["metrics"]["final_x_m"]


def test_scan_noise_perturbs_ranges_within_sensor_limits():
    noisy = P.run_case(
        "scan-noise",
        FaultConfig(seed=4, noise=NoiseConfig(scan_range_m=0.05)),
        script="hold",
        duration=2.0,
    )
    delivered = _inner_of(noisy).scan
    assert delivered, "잡음 프레임이 전달되지 않았다"
    assert all(f.range_min <= r <= f.range_max for f in delivered for r in f.ranges)

    metric = noisy["metrics"]["scan_noise"]
    assert metric["frames"] >= 15
    # 포화(최대 거리) 빔은 잡음이 잘리므로 순수 가우시안 구간만 골라 σ 를 확인한다
    assert metric["rms_unclamped_m"] == pytest.approx(0.05, rel=0.15)
    assert metric["max_m"] < 0.05 * 6.0


# ────────────────────────────── 통합: 계측 ──────────────────────────────
def test_proxy_delivery_counts_line_up_with_bridge_publishes():
    case = P.run_case(
        "odom-loss",
        FaultConfig(seed=3, odom=LinkFault(drop_rate=0.3)),
        script="hold",
        duration=2.0,
    )
    ch = _ch(case["proxy"], "odom")
    published = case["summary"]["stats"]["odom_published"]
    assert ch["sent"] == published
    assert ch["delivered"] + ch["dropped"] + ch["pending"] == ch["sent"]
    assert 0 < ch["dropped"] < ch["sent"]
    assert 60.0 <= ch["delivered"] / ch["sent"] * 100.0 <= 85.0


# ────────────────────────────── 메시지 역변환 ──────────────────────────────
def _fake_stamp(t: float):
    sec = int(math.floor(t))
    return SimpleNamespace(sec=sec, nanosec=int(round((t - sec) * 1e9)))


def _fake_odom(t: float, x: float, y: float, yaw: float):
    return SimpleNamespace(
        header=SimpleNamespace(stamp=_fake_stamp(t), frame_id="odom"),
        child_frame_id="base_link",
        pose=SimpleNamespace(
            pose=SimpleNamespace(
                position=SimpleNamespace(x=x, y=y),
                orientation=SimpleNamespace(z=math.sin(yaw / 2), w=math.cos(yaw / 2)),
            )
        ),
        twist=SimpleNamespace(
            twist=SimpleNamespace(
                linear=SimpleNamespace(x=0.2), angular=SimpleNamespace(z=-0.1)
            )
        ),
    )


def _fake_scan(t: float, ranges):
    return SimpleNamespace(
        header=SimpleNamespace(stamp=_fake_stamp(t), frame_id="lidar_link"),
        angle_min=-1.0,
        angle_max=1.0,
        angle_increment=0.5,
        ranges=list(ranges),
        range_min=0.05,
        range_max=5.0,
    )


def test_reverse_message_conversion_matches_frame_fields():
    """프록시가 토픽을 가로채려면 ROS 메시지 → 내부 프레임 역변환이 필요하다(rclpy 불필요)."""
    frame = from_ros_odom(_fake_odom(1.25, 1.5, -0.5, 0.6))
    assert frame.stamp == pytest.approx(1.25)
    assert (frame.x, frame.y) == (1.5, -0.5)
    assert frame.yaw == pytest.approx(0.6, abs=1e-9)
    assert (frame.vx, frame.wz) == (0.2, -0.1)
    assert frame.truth_x is None  # ROS 메시지에는 정답 자세가 없다

    scan = from_ros_scan(_fake_scan(0.5, [1.0, 2.0, 3.0]))
    assert scan.stamp == pytest.approx(0.5)
    assert scan.beam_count == 3
    assert scan.ranges == (1.0, 2.0, 3.0)
    assert scan.frame_id == "lidar_link"


# ────────────────────────────── ROS2 경로 ──────────────────────────────
@pytest.mark.skipif(
    ROS2_AVAILABLE, reason="ROS2 가 설치된 환경에서는 미설치 경로를 검증하지 않는다"
)
def test_fault_proxy_node_requires_rclpy():
    with pytest.raises(ROS2UnavailableError) as excinfo:
        FaultProxyNode(FaultConfig())
    assert "rclpy" in str(excinfo.value)


@pytest.mark.skipif(ROS2_AVAILABLE, reason="ROS2 가 설치된 환경")
def test_cli_ros2_mode_explains_missing_rclpy(capsys):
    assert P.main(["--mode", "ros2", "--latency-ms", "200"]) == 2
    out = capsys.readouterr().out
    assert "ROS2 모드를 쓸 수 없습니다" in out
    assert "rclpy" in out


# ────────────────────────────── CLI ──────────────────────────────
def test_cli_latency_demo_reports_baseline_and_faulty(capsys):
    assert (
        P.main(
            ["--demo", "latency", "--duration", "2", "--latency-ms", "200", "--json"]
        )
        == 0
    )
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{") :])
    assert payload["demo"] == "latency"
    assert payload["cmd_vel_latency_ms"] == 200.0
    baseline, faulty = payload["cases"]["baseline"], payload["cases"]["faulty"]
    assert baseline["metrics"]["first_command_t"] < faulty["metrics"]["first_command_t"]
    assert _ch(faulty["proxy"], "cmd_vel")["delay_ms"]["mean"] == pytest.approx(
        200.0, abs=1.0
    )


def test_cli_sweep_prints_transition_table(capsys):
    assert P.main(["--demo", "sweep", "--duration", "2"]) == 0
    out = capsys.readouterr().out
    assert "[sweep]" in out
    assert "100%" in out
    # 0 % 행은 기준선, 100 % 행은 전달 0건이어야 표가 의미를 갖는다
    rows = [
        line for line in out.splitlines() if line.strip().startswith(("0%", "100%"))
    ]
    assert len(rows) == 2
