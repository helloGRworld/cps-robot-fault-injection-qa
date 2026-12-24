"""Day 5 — `fault_injector/profiles.py` 검증.

시간 의존 프로파일 3종(핸드오버 스파이크 · RF 간섭 버스트 · 센서 드리프트)과 그 합성
(`LayeredProfile`)을 **코어 단위**와 **헤드리스 폐루프** 두 층에서 고정한다. 코어 테스트는
rclpy·MuJoCo 없이 돌고, 통합 테스트는 Day 4 의 `run_case` 지표(`arrival_gap_ms` ·
`watchdog_trips` · `odom_noise`)를 그대로 재사용한다.

이 파일이 고정하는 주장(포트폴리오의 근거)

1. **핸드오버는 지연이 아니라 정지다.** 끊긴 구간에서 보낸 프레임의 지연은 구간 종료까지 남은
   시간에 비례해 줄어들고, 재결합 순간 버퍼가 한꺼번에 풀린다(한 제어 주기에 8프레임). 제어기는
   내내 명령을 보내는데도 도착 간격이 900 ms 벌어져 Watchdog 이 울린다 — 오탐 정지의 실체.
2. **버스트와 균일 유실은 총량이 같아도 다르다.** 같은 40프레임 중 16~17건이 사라져도, 버스트의
   최대 연속 유실은 6프레임, 균일 유실은 3프레임이다. 안전정지를 가르는 것은 유실률이 아니라
   연속 길이이며, 그래서 프로파일이 `max_drop_streak` 를 지표로 남긴다.
3. **드리프트는 측정 시각의 함수다.** 같은 프레임은 링크 지연을 0 에서 0.4 s 로 바꿔도 같은
   바이어스를 받는다(지연은 도착을 옮기고, 드리프트는 값을 옮긴다). 누적처럼 보이지만 상태가
   없으므로 재실행이 비트 단위로 같다.
4. **스케줄 파라미터는 잡음 실현값을 흔들지 않는다.** 창 스케줄의 지터는 해시 기반이라
   `FaultInjector` 의 채널 RNG 스트림을 소비하지 않는다. 프로파일을 켜고 꺼도 잡음 실현값이
   같다는 것을 직접 비교한다.
5. **겹쳐도 결정론은 유지된다.** 지연은 합, 유실은 OR, 잡음은 고정 순서로 체이닝 — 프로파일
   객체는 상태가 없어 같은 인스턴스를 두 번 돌려도 결과가 같다.

    pytest -q tests/unit/test_profiles.py
"""

from __future__ import annotations

import json
import math
import random

import pytest

from fault_injector import proxy_node as P
from fault_injector.profiles import (
    BurstLossProfile,
    CycleWindow,
    HandoverSpikeProfile,
    LayeredProfile,
    SensorDriftProfile,
    describe_profile,
    layered,
)
from fault_injector.proxy_node import (
    ChannelStats,
    FaultConfig,
    FaultInjector,
    LinkFault,
    NoiseConfig,
    UniformFaultProfile,
)
from sim.ros2_bridge import LaserScanFrame, OdometryFrame, SafetyState, Twist

HB = 0.1  # /cmd_vel 하트비트 [s]


# ────────────────────────────── 헬퍼 ──────────────────────────────
def _stream(profile, *, n: int = 40, hb: float = HB) -> ChannelStats:
    """`profile` 로 하트비트 명령 n 개를 시간 위에 흘려보내고 카운터를 돌려준다."""
    injector = FaultInjector(FaultConfig(seed=0), profile)
    t = 0.0
    for _ in range(n):
        injector.transmit("cmd_vel", Twist(0.3, 0.0), t)
        injector.receive("cmd_vel", t)
        t = round(t + hb, 4)
    return injector.stats["cmd_vel"]


def _odom(
    stamp: float, x: float = 0.0, y: float = 0.0, yaw: float = 0.0
) -> OdometryFrame:
    return OdometryFrame(
        stamp=stamp,
        x=x,
        y=y,
        yaw=yaw,
        vx=0.3,
        wz=0.0,
        truth_x=x,
        truth_y=y,
        truth_yaw=yaw,
    )


def _scan(stamp: float, ranges=(0.10, 1.00, 5.00)) -> LaserScanFrame:
    return LaserScanFrame(
        stamp=stamp, angle_min=-1.0, angle_max=1.0, angle_increment=0.5, ranges=ranges
    )


# ────────────────────────────── 1. 창 산술 ──────────────────────────────
def test_cycle_window_is_half_open_and_repeats():
    w = CycleWindow(period_s=3.0, duration_s=0.8, first_s=1.0)

    assert w.active(0.99) is False  # 시작 전
    assert w.active(1.0) is True  # 시작 시각 포함
    assert w.active(1.79) is True
    assert w.active(1.8) is False  # 끝은 열린 구간
    assert w.active(4.0) is True  # 1 + 3 → 다음 주기
    assert w.window(1.3) == (1.0, pytest.approx(1.8), 0)
    assert w.remaining(1.3) == pytest.approx(0.5)
    assert w.index_at(4.05) == 1
    assert w.remaining(2.5) is None


def test_cycle_window_rejects_overlapping_schedule():
    with pytest.raises(ValueError):
        CycleWindow(period_s=1.0, duration_s=1.0)  # 구간이 주기를 넘음
    with pytest.raises(ValueError):
        CycleWindow(
            period_s=1.0, duration_s=0.8, period_jitter_s=0.2
        )  # 지터가 이웃과 겹침
    with pytest.raises(ValueError):
        CycleWindow(period_s=0.0, duration_s=0.1)
    with pytest.raises(ValueError):
        CycleWindow(period_s=1.0, duration_s=0.0)


def test_window_jitter_is_a_hash_not_the_injector_rng():
    """스케줄 지터는 호출 순서와 무관해야 한다 — 스트림을 소비하면 잡음 실현값이 밀린다."""
    kwargs = dict(period_s=4.0, duration_s=0.5, period_jitter_s=0.3)
    w = CycleWindow(seed=7, tag="handover", **kwargs)
    starts = [w.start(i) for i in range(6)]
    again = [CycleWindow(seed=7, tag="handover", **kwargs).start(i) for i in range(6)]

    assert starts == again  # 새 인스턴스도 같은 값
    assert all(abs(s - 4.0 * i) <= 0.3 for i, s in enumerate(starts))  # ±jitter 안
    assert len({round(s, 9) for s in starts}) == 6  # 주기마다 다르다
    assert [
        CycleWindow(seed=8, tag="handover", **kwargs).start(i) for i in range(6)
    ] != starts

    # 창 조회도 지터된 시작 시각을 따라간다
    start = w.start(2)
    assert w.active(start + 0.01) and not w.active(start - 0.01)
    assert w.index_at(start + 0.01) == 2


# ────────────────────────────── 2. 핸드오버 ──────────────────────────────
def test_handover_delay_counts_down_to_reassociation():
    """스파이크 중 지연은 '끊긴 구간이 끝날 때까지 남은 시간 + 잔여 지연'이다."""
    spike = HandoverSpikeProfile(
        period_s=3.0, duration_s=0.8, first_s=1.0, residual_latency_s=0.02
    )
    delays = {
        t: spike.delay_s("cmd_vel", t, None) for t in (0.9, 1.0, 1.4, 1.7, 1.79, 1.8)
    }

    assert delays[0.9] == 0.0 and delays[1.8] == 0.0  # 구간 밖은 지연 없음
    assert delays[1.0] == pytest.approx(0.8 + 0.02)  # 시작 직후가 가장 길다
    assert delays[1.4] == pytest.approx(0.4 + 0.02)
    assert delays[1.7] == pytest.approx(0.1 + 0.02)
    assert [delays[t] for t in (1.0, 1.4, 1.7, 1.79)] == sorted(
        [delays[t] for t in (1.0, 1.4, 1.7, 1.79)], reverse=True
    )
    # 핸드오버는 값을 망가뜨리지 않는다
    payload = Twist(0.3, -0.1)
    assert spike.corrupt("cmd_vel", payload, random.Random(0)) is payload


def test_handover_flushes_queued_frames_into_one_batch():
    """재결합 순간 버퍼가 풀리며 여러 프레임이 한 제어 주기에 도착한다(오탐 정지의 원인)."""
    stats = _stream(
        layered(
            UniformFaultProfile(FaultConfig(seed=0)),
            HandoverSpikeProfile(period_s=3.0, duration_s=0.8, first_s=1.0),
        )
    )
    gaps = [b - a for a, b in zip(stats.arrivals, stats.arrivals[1:])]

    assert stats.sent == stats.delivered == 40  # 유실 0 — 링크는 살아 있다
    assert stats.max_batch >= 8, f"flush 크기 {stats.max_batch} — 몰려 오지 않았다"
    assert max(gaps) == pytest.approx(0.9, abs=1e-6)  # 0.9 s 침묵 > watchdog 0.5 s
    assert stats.reordered >= 7, "재결합 직후 옛 명령이 새 명령을 덮어쓰지 않았다"


def test_handover_loss_stays_inside_the_outage():
    stats = _stream(
        HandoverSpikeProfile(period_s=3.0, duration_s=0.8, first_s=1.0, loss_rate=1.0)
    )
    # 0 ~ 3.9 s 구간에서 [1.0, 1.8) 과 [4.0, 4.8) 만 켜진다 → 첫 주기 8프레임만 유실
    assert stats.dropped == 8
    assert stats.sent == 40
    assert stats.max_drop_streak == 8


def test_handover_loss_rate_is_partial_when_configured():
    stats = _stream(
        HandoverSpikeProfile(period_s=3.0, duration_s=0.8, first_s=1.0, loss_rate=0.5)
    )
    assert 2 <= stats.dropped < 8, f"구간 8프레임 중 {stats.dropped}건 유실"


# ────────────────────────────── 3. 버스트 ──────────────────────────────
def test_burst_is_consecutive_unlike_uniform_loss_at_the_same_ratio():
    """총 유실량이 비슷해도 버스트는 연속 6프레임, 균일 유실은 3프레임이다."""
    burst = _stream(
        layered(
            UniformFaultProfile(FaultConfig(seed=0)),
            BurstLossProfile(period_s=1.5, burst_s=0.6, first_s=0.5),
        )
    )
    uniform = _stream(
        UniformFaultProfile(FaultConfig(seed=0, cmd=LinkFault(drop_rate=0.42)))
    )

    assert burst.dropped == 17 and uniform.dropped == 16  # 총량은 거의 같다
    assert burst.max_drop_streak == 6  # 버스트 길이 / 하트비트
    assert uniform.max_drop_streak == 3
    assert burst.max_drop_streak > uniform.max_drop_streak + 1

    gaps = [b - a for a, b in zip(burst.arrivals, burst.arrivals[1:])]
    assert max(gaps) == pytest.approx(0.7, abs=1e-6)  # 0.6 s 버스트 + 하트비트


def test_burst_loss_rate_and_extra_latency_are_bounded_to_the_window():
    partial = _stream(
        layered(
            UniformFaultProfile(FaultConfig(seed=2)),
            BurstLossProfile(
                period_s=1.5, burst_s=0.6, first_s=0.5, loss_rate=0.5, seed=2
            ),
        )
    )
    assert 3 <= partial.dropped <= 12, f"반쪽 유실 설정에서 {partial.dropped}건"

    burst = BurstLossProfile(
        extra_latency_s=0.25, period_s=1.5, burst_s=0.6, first_s=0.5
    )
    assert burst.delay_s("cmd_vel", 0.7, None) == pytest.approx(0.25)  # 버스트 안
    assert burst.delay_s("cmd_vel", 1.2, None) == 0.0  # 밖
    assert burst.should_drop("cmd_vel", 1.2, random.Random(0)) is False


def test_burst_jitter_keeps_windows_disjoint():
    burst = BurstLossProfile(period_s=2.0, burst_s=0.4, period_jitter_s=0.3, seed=3)
    starts = [burst.window.start(i) for i in range(10)]
    assert all(abs(starts[i + 1] - starts[i] - 2.0) <= 2 * 0.3 + 1e-9 for i in range(9))
    # 어떤 시각이든 켜진 구간은 최대 하나
    for t in [i * 0.05 for i in range(100)]:
        active = [i for i in range(10) if starts[i] <= t < starts[i] + 0.4]
        assert len(active) <= 1


# ────────────────────────────── 4. 드리프트 ──────────────────────────────
def test_drift_bias_is_linear_in_stamp_and_leaves_truth_alone():
    drift = SensorDriftProfile(odom_drift_mps=0.05, yaw_drift_radps=0.0)
    rng = random.Random(0)

    for stamp, expected in ((0.0, 0.0), (1.0, 0.05), (2.0, 0.10), (4.0, 0.20)):
        out = drift.corrupt("odom", _odom(stamp, x=1.0), rng)
        assert out.x == pytest.approx(1.0 + expected)  # 위치만 이동
        assert (out.truth_x, out.truth_y) == (1.0, 0.0)  # 정답은 그대로(오차 측정 기준)
        assert out.stamp == stamp and out.vx == 0.3

    assert drift.corrupt("odom", _odom(2.0, x=1.0), rng).y == pytest.approx(0.0)


def test_drift_direction_and_yaw_are_parameterised():
    drift = SensorDriftProfile(
        odom_drift_mps=0.1, yaw_drift_radps=0.5, heading_rad=math.pi / 2
    )
    out = drift.corrupt("odom", _odom(3.0, x=2.0, y=-1.0), random.Random(0))
    assert out.x == pytest.approx(2.0, abs=1e-9)  # 90° 방향이면 x 는 그대로
    assert out.y == pytest.approx(-1.0 + 0.3)  # 0.1 m/s × 3 s
    assert out.yaw == pytest.approx(1.5, abs=1e-9)

    wrapped = SensorDriftProfile(yaw_drift_radps=1.0).corrupt(
        "odom", _odom(4.0, yaw=3.0), random.Random(0)
    )
    assert -math.pi <= wrapped.yaw <= math.pi  # 3.0 + 4.0 → 감김
    assert wrapped.yaw == pytest.approx(3.0 + 4.0 - 2 * math.pi, abs=1e-9)


def test_drift_scan_bias_is_clamped_to_sensor_limits():
    drift = SensorDriftProfile(scan_drift_mps=0.02, channels=("scan",))
    out = drift.corrupt("scan", _scan(10.0), random.Random(0))

    assert out.ranges == pytest.approx((0.30, 1.20, 5.00))  # 하한 0.05, 상한 5.0 포화
    assert all(0.05 <= r <= 5.0 for r in out.ranges)
    # 정지 상태(시작 전)에서는 아무것도 바뀌지 않는다
    assert drift.corrupt("scan", _scan(0.0), random.Random(0)).ranges == (
        0.10,
        1.00,
        5.00,
    )


def test_zero_drift_and_out_of_channel_payloads_are_untouched():
    idle = SensorDriftProfile()
    frame = _odom(5.0, x=2.0, yaw=0.2)
    assert idle.corrupt("odom", frame, random.Random(0)) is frame
    assert idle.delay_s("odom", 5.0, None) == 0.0
    assert idle.should_drop("odom", 5.0, None) is False

    only_odom = SensorDriftProfile(odom_drift_mps=0.1, channels=("odom",))
    scan = _scan(5.0)
    assert only_odom.corrupt("scan", scan, random.Random(0)) is scan  # 채널 스코프


def test_drift_values_are_independent_of_link_latency():
    """지연은 도착을 옮기고 드리프트는 값을 옮긴다 — 둘을 독립으로 쌓을 수 있어야 한다."""

    def delivered(latency_s: float):
        config = FaultConfig(seed=3, odom=LinkFault(latency_s=latency_s))
        profile = layered(
            UniformFaultProfile(config), SensorDriftProfile(odom_drift_mps=0.05)
        )
        injector = FaultInjector(config, profile)
        for i in range(50):
            stamp = round(i * 0.02, 4)
            injector.transmit("odom", _odom(stamp), stamp)
        frames = injector.receive("odom", 10.0)
        return [
            (round(f.stamp, 6), round(f.x, 9))
            for f in sorted(frames, key=lambda f: f.stamp)
        ]

    assert delivered(0.0) == delivered(0.4)


# ────────────────────────────── 5. 합성 ──────────────────────────────
def test_layered_profile_sums_delay_ors_loss_and_chains_corruption():
    config = FaultConfig(
        seed=0, cmd=LinkFault(latency_s=0.05), noise=NoiseConfig(odom_xy_m=0.01)
    )
    spike = HandoverSpikeProfile(
        period_s=3.0, duration_s=0.8, first_s=1.0, residual_latency_s=0.02
    )
    profile = LayeredProfile((UniformFaultProfile(config), spike))

    assert profile.delay_s("cmd_vel", 0.5, random.Random(0)) == pytest.approx(0.05)
    assert profile.delay_s("cmd_vel", 1.4, random.Random(0)) == pytest.approx(
        0.05 + 0.4 + 0.02
    )

    lossy = LayeredProfile(
        (
            UniformFaultProfile(FaultConfig(seed=0, cmd=LinkFault(drop_rate=1.0))),
            BurstLossProfile(),
        )
    )
    assert (
        lossy.should_drop("cmd_vel", 0.0, random.Random(0)) is True
    )  # 앞에서 버리면 끝

    # 잡음 → 드리프트 순서로 체이닝: 같은 시드의 잡음 실현값에 드리프트가 더해진다
    drift = SensorDriftProfile(odom_drift_mps=0.05)
    frame = _odom(2.0, x=1.0)
    noisy = UniformFaultProfile(config).corrupt("odom", frame, random.Random(4)).x
    combined = (
        LayeredProfile((UniformFaultProfile(config), drift))
        .corrupt("odom", frame, random.Random(4))
        .x
    )
    assert combined == pytest.approx(noisy + 0.1)

    assert "handover" in describe_profile(profile)
    assert describe_profile(None) == ""


def test_layered_profile_requires_a_profile():
    with pytest.raises(ValueError):
        LayeredProfile(())
    with pytest.raises(ValueError):
        layered(None, None)
    one = BurstLossProfile()
    assert layered(one) is one  # 하나면 감싸지 않는다
    assert isinstance(layered(None, one, HandoverSpikeProfile()), LayeredProfile)


def test_profile_does_not_disturb_the_noise_stream():
    """스파이크를 켜고 꺼도 같은 패킷이 같은 잡음값을 받는다(스케줄은 RNG 를 쓰지 않는다)."""
    noise = NoiseConfig(cmd_linear_mps=0.02)

    def realised(profile):
        config = FaultConfig(seed=5, noise=noise)
        injector = FaultInjector(
            config, layered(UniformFaultProfile(config), profile) if profile else None
        )
        for i in range(60):
            injector.transmit("cmd_vel", Twist(0.3, float(i)), round(i * HB, 4))
        frames = injector.receive("cmd_vel", 20.0)
        return [
            (int(c.angular_z), round(c.linear_x, 12))
            for c in sorted(frames, key=lambda c: c.angular_z)
        ]

    spike = HandoverSpikeProfile(
        period_s=3.0, duration_s=0.8, first_s=1.0, loss_rate=0.0
    )
    burst = BurstLossProfile(
        period_s=1.5, burst_s=0.6, first_s=0.5, loss_rate=0.0, extra_latency_s=0.05
    )

    assert realised(spike) == realised(None)
    assert realised(burst) == realised(None)


# ────────────────────────────── 6. 헤드리스 폐루프 ──────────────────────────────
def test_handover_trips_the_watchdog_on_a_link_that_never_died():
    config = FaultConfig(seed=0)
    profile = layered(
        UniformFaultProfile(config),
        HandoverSpikeProfile(period_s=3.0, duration_s=0.8, first_s=1.0),
    )
    case = P.run_case("handover", config, profile=profile, script="hold", duration=4.0)
    metrics, cmd = case["metrics"], case["proxy"]["channels"]["cmd_vel"]

    assert case["summary"]["state_sequence"] == ["NOMINAL", "WATCHDOG_STOP", "NOMINAL"]
    assert metrics["watchdog_trips"] == 1  # 스파이크마다 한 번
    assert (
        cmd["max_batch"] >= 8 and cmd["reordered"] >= 7
    )  # 몰려 온 옛 명령이 새 명령을 덮어씀
    assert cmd["arrival_gap_ms"]["max"] >= 800.0  # watchdog 500 ms 를 넘겼다
    blocked = [r for r in case["results"] if r.state is SafetyState.WATCHDOG_STOP]
    assert blocked and all(r.command.is_zero for r in blocked)  # 정지 구간은 명령 0
    assert case["results"][-1].state is SafetyState.NOMINAL  # 같은 링크로 스스로 복귀
    assert metrics["distance_m"] > 0.9  # 정지 후 주행 재개


def test_bursts_trip_the_watchdog_repeatedly_but_the_mission_continues():
    config = FaultConfig(seed=0)
    profile = layered(
        UniformFaultProfile(config),
        BurstLossProfile(period_s=1.5, burst_s=0.6, first_s=0.5),
    )
    case = P.run_case("burst", config, profile=profile, script="hold", duration=4.0)
    metrics, cmd = case["metrics"], case["proxy"]["channels"]["cmd_vel"]

    assert metrics["watchdog_trips"] >= 2  # 버스트마다 반복
    assert cmd["max_drop_streak"] == 6
    assert cmd["loss_pct"] == pytest.approx(42.5, abs=1.0)
    assert case["summary"]["state_sequence"].count("NOMINAL") >= 3
    assert metrics["distance_m"] > 0.8  # 버스트 사이에 다시 달린다


def test_drift_degrades_odometry_without_touching_the_physics():
    config = FaultConfig(seed=0)
    clean = P.run_case("baseline", FaultConfig(seed=0), script="hold", duration=4.0)
    drifted = P.run_case(
        "drift",
        config,
        profile=layered(
            UniformFaultProfile(config),
            SensorDriftProfile(odom_drift_mps=0.02, yaw_drift_radps=0.01),
        ),
        script="hold",
        duration=4.0,
    )

    noise = drifted["metrics"]["odom_noise"]
    assert noise["max_m"] == pytest.approx(0.08, abs=0.005)  # 20 mm/s × 4 s
    assert 0.035 <= noise["rms_m"] <= 0.055
    assert drifted["metrics"]["scan_noise"]["rms_m"] == pytest.approx(
        0.0
    )  # 채널 스코프(스캔은 손대지 않음)
    assert drifted["metrics"]["watchdog_trips"] == 0  # 안전정지는 나지 않는다
    assert (
        drifted["metrics"]["final_x_m"] == clean["metrics"]["final_x_m"]
    )  # 물리 bit 동일


def test_profile_instance_is_stateless_and_reproducible():
    config = FaultConfig(seed=0)
    profile = layered(
        UniformFaultProfile(config),
        BurstLossProfile(period_s=1.5, burst_s=0.6, first_s=0.5),
    )
    first = P.run_case("burst", config, profile=profile, script="hold", duration=2.0)
    second = P.run_case("burst", config, profile=profile, script="hold", duration=2.0)

    assert first["metrics"]["final_x_m"] == second["metrics"]["final_x_m"]
    assert first["metrics"]["watchdog_trips"] == second["metrics"]["watchdog_trips"]
    assert first["metrics"] == second["metrics"]


# ────────────────────────────── 7. CLI · 노드 연결 ──────────────────────────────
@pytest.mark.parametrize("demo", P.PROFILE_DEMOS)
def test_each_profile_demo_reports_its_profile_and_metrics(demo, capsys):
    assert P.main(["--demo", demo, "--duration", "2", "--json"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{") :])

    assert payload["demo"] == demo
    assert demo in payload["profile"]  # 어떤 프로파일로 돌렸는지 남는다
    assert payload["cases"]["faulty"]["metrics"]["distance_m"] > 0.3


def test_fixed_parameter_demos_have_no_profile(capsys):
    assert P.main(["--demo", "baseline", "--duration", "1", "--json"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{") :])
    assert "profile" not in payload


def test_handover_cli_text_reports_the_flush(capsys):
    assert P.main(["--demo", "handover", "--duration", "4"]) == 0
    out = capsys.readouterr().out

    assert "[handover]" in out and "flush" in out
    assert "한 번에 몰려 도착" in out
    assert "NOMINAL → WATCHDOG_STOP → NOMINAL" in out


@pytest.mark.skipif(
    P.ROS2_AVAILABLE, reason="ROS2 가 설치된 환경에서는 미설치 경로를 검증하지 않는다"
)
def test_ros2_mode_accepts_a_profile_demo(capsys):
    """프로파일 데모를 ROS2 모드로 넘겨도 노드 생성 전에 같은 안내로 끝난다(rclpy 없음)."""
    assert P.main(["--mode", "ros2", "--demo", "burst"]) == 2
    assert "rclpy" in capsys.readouterr().out


def test_uniform_profile_describes_only_real_faults():
    assert UniformFaultProfile(FaultConfig()).describe() == ""
    described = UniformFaultProfile(
        FaultConfig(seed=0, cmd=LinkFault(latency_s=0.2))
    ).describe()
    assert "cmd_vel" in described and "200ms" in described
