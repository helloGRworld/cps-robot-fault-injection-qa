"""`FaultInjector` 단위 테스트 — 링크 코어를 시뮬레이터 없이 직접 돌린다.

`fault_injector/proxy_node.py` 의 주입기는 패킷과 시각만 받는 순수 코어다. 그래서 지연·유실·
잡음의 규칙을 **물리 시뮬레이션 없이** 확인할 수 있고, 폐루프 테스트가 실패했을 때 "코어가
틀렸나 / 조립이 틀렸나"를 이 파일만으로 먼저 가를 수 있다. 폐루프 쪽은 `test_fault_proxy.py`.

이 파일이 고정하는 계약

1. 지연은 **도착 예정 시각**으로만 꺼내지고, 같은 예정 시각이면 송신 순서가 지켜진다. 지연 0 은
   프레임을 비트 그대로 통과시킨다(프록시가 개입하는 순간 물리가 바뀌면 안 된다).
2. 채널·목적별로 RNG 스트림이 분리돼 있다 — 같은 시드는 같은 실현값을, 지연만 바꾼 설정은
   **같은 잡음값**을 낳는다. 유실률은 설정값 근처에서 실현된다.
3. 안전 채널(`/estop`, `/estop_state`)은 구조적으로 무손실 우회한다. 위험한 것은 **명시적으로
   켰을 때만** 주입된다.
4. 채널은 서로 독립이다 — 상향이 100 % 죽어도 하향 `/odom` 은 그대로 도착한다. 이 분리가
   "명령 링크 장애"와 "텔레메트리 장애"를 다른 시나리오로 만들 수 있게 한다.
5. 계정이 맞는다 — 보낸 프레임은 **도착·유실·대기 중** 셋 중 하나에 정확히 하나로 들어간다.

    pytest -q tests/unit/test_fault_injector.py
"""

from __future__ import annotations

import pytest

from fault_injector.proxy_node import (
    FaultConfig,
    FaultInjector,
    LinkFault,
    NoiseConfig,
)
from sim.ros2_bridge import Twist


def _ch(report, channel: str):
    return report["channels"][channel]


# ────────────────────────────── 지연 ──────────────────────────────
def test_delay_queue_delivers_on_due_time_in_send_order():
    injector = FaultInjector(FaultConfig(seed=0, cmd=LinkFault(latency_s=0.1)))
    injector.transmit("cmd_vel", Twist(0.1, 0.0), 0.0)
    injector.transmit("cmd_vel", Twist(0.2, 0.0), 0.02)

    assert injector.receive("cmd_vel", 0.099) == []  # 아직 도착 전
    assert [c.linear_x for c in injector.receive("cmd_vel", 0.1)] == [0.1]
    assert injector.pending("cmd_vel") == 1
    assert [c.linear_x for c in injector.receive("cmd_vel", 0.12)] == [0.2]
    assert injector.pending("cmd_vel") == 0


def test_delay_statistics_are_measured_from_actual_residence():
    """리포트의 지연은 설정값 복사가 아니라 큐 체류 시간이어야 한다."""
    config = FaultConfig(seed=5, cmd=LinkFault(latency_s=0.1, jitter_s=0.05))
    injector = FaultInjector(config)
    for i in range(200):
        injector.transmit("cmd_vel", Twist(0.3, 0.0), round(i * 0.01, 4))
    injector.receive("cmd_vel", 10.0)

    stats = _ch(injector.report(), "cmd_vel")
    measured = stats["delay_ms"]
    assert stats["delivered"] == 200
    assert 45.0 <= measured["mean"] <= 155.0  # 0.1 ± 0.05 범위 안
    assert measured["max"] <= 150.0 + 1e-6
    assert measured["p95"] <= measured["max"]
    # 도착 간격은 지연 자체보다 훨씬 고르다(재정렬 버퍼가 간격을 평탄화한다)
    assert stats["arrival_gap_ms"]["max"] < measured["max"]


def test_zero_delay_keeps_frames_bit_identical():
    injector = FaultInjector(FaultConfig(seed=0))
    payload = Twist(0.25, -0.5)
    injector.transmit("cmd_vel", payload, 0.0)
    assert injector.receive("cmd_vel", 0.0) == [payload]


# ────────────────────────────── 결정론 ──────────────────────────────
def _run_stream(seed: int, *, latency_s: float = 0.05) -> list:
    """패킷 i 를 angular_z=i 로 표식하고, 잡음이 실린 linear_x 를 i 순으로 모은다.

    도착 순서는 지연·지터에 따라 달라지므로(그게 정상이다) 패킷 식별자로 정렬해
    "같은 패킷이 같은 잡음값을 받았는가"만 비교한다.
    """
    config = FaultConfig(
        seed=seed,
        cmd=LinkFault(latency_s=latency_s, jitter_s=0.05, drop_rate=0.3),
        noise=NoiseConfig(cmd_linear_mps=0.02),
    )
    injector = FaultInjector(config)
    for i in range(200):
        injector.transmit("cmd_vel", Twist(0.3, float(i)), round(i * 0.01, 4))
    delivered = injector.receive("cmd_vel", 10.0)
    return [
        (int(c.angular_z), round(c.linear_x, 12))
        for c in sorted(delivered, key=lambda c: c.angular_z)
    ]


def test_same_seed_reproduces_and_other_seed_differs():
    assert _run_stream(7) == _run_stream(7)
    assert _run_stream(7) != _run_stream(8)


def test_noise_realisation_is_independent_of_latency_setting():
    """스트림을 채널·목적별로 나눈 이유 — 지연만 바꿨을 때 잡음 실현값이 밀리면 안 된다."""
    assert _run_stream(11, latency_s=0.0) == _run_stream(11, latency_s=0.25)


def test_drop_rate_matches_configuration():
    def dropped(rate: float, seed: int = 3) -> int:
        injector = FaultInjector(FaultConfig(seed=seed, cmd=LinkFault(drop_rate=rate)))
        for i in range(2000):
            injector.transmit("cmd_vel", Twist(0.3, 0.0), i * 0.01)
        return injector.stats["cmd_vel"].dropped

    assert dropped(0.0) == 0
    assert dropped(1.0) == 2000
    rate = dropped(0.3) / 2000
    assert 0.25 <= rate <= 0.35, f"유실률 {rate:.3f} 가 설정 0.30 과 너무 다르다"
    assert dropped(0.3) == dropped(0.3)  # 같은 시드는 같은 유실 패턴


def test_jitter_causes_reordering_within_bounds():
    config = FaultConfig(seed=2, cmd=LinkFault(latency_s=0.1, jitter_s=0.3))
    injector = FaultInjector(config)
    for i in range(200):
        injector.transmit("cmd_vel", Twist(float(i), 0.0), round(i * 0.05, 4))
    injector.receive("cmd_vel", 20.0)

    stats = injector.stats["cmd_vel"]
    assert stats.reordered > 0, "지터가 있는데 재정렬이 한 번도 없었다"
    assert all(0.0 <= d <= 0.4 + 1e-9 for d in stats.delays)


# ────────────────────────────── 안전 채널 우회 ──────────────────────────────
def test_safety_channels_bypass_every_fault():
    injector = FaultInjector(
        FaultConfig(
            seed=0,
            cmd=LinkFault(latency_s=0.5, drop_rate=1.0),
            noise=NoiseConfig(cmd_linear_mps=0.1),
        )
    )
    injector.transmit("estop", True, 0.0)
    injector.transmit("estop_state", "state", 0.0)
    assert injector.receive("estop", 0.0) == [True]
    assert injector.receive("estop_state", 0.0) == ["state"]
    assert injector.stats["estop"].dropped == 0


def test_safety_faults_only_when_explicitly_enabled():
    injector = FaultInjector(
        FaultConfig(seed=0, safety=LinkFault(drop_rate=1.0)), allow_safety_faults=True
    )
    injector.transmit("estop", True, 0.0)
    assert injector.receive("estop", 0.0) == []
    assert injector.stats["estop"].dropped == 1


def test_config_validation_rejects_nonsense():
    with pytest.raises(ValueError):
        LinkFault(drop_rate=1.5)
    with pytest.raises(ValueError):
        LinkFault(latency_s=-0.1)
    with pytest.raises(ValueError):
        NoiseConfig(odom_xy_m=-1.0)
    with pytest.raises(KeyError):
        FaultConfig().link("bogus")
    assert FaultConfig().link("estop").is_clean  # 안전 채널 기본값은 무손실


# ────────────────────────────── 채널 독립 · 계정 ──────────────────────────────
def test_a_dead_command_link_still_delivers_odometry():
    """상향이 전멸해도 하향 텔레메트리는 살아 있어야 한다 — 장애를 채널 단위로 격리한다."""
    injector = FaultInjector(
        FaultConfig(
            seed=4, cmd=LinkFault(drop_rate=1.0), odom=LinkFault(latency_s=0.05)
        )
    )
    for i in range(5):
        injector.transmit("cmd_vel", Twist(0.3, 0.0), i * 0.1)
        injector.transmit("odom", {"i": i}, i * 0.1)
    assert injector.receive("cmd_vel", 1.0) == []
    assert injector.receive("odom", 1.0) == [{"i": i} for i in range(5)]
    assert injector.stats["cmd_vel"].dropped == 5
    assert injector.stats["odom"].dropped == 0


def test_every_transmitted_frame_is_delivered_dropped_or_still_pending():
    config = FaultConfig(
        seed=9,
        cmd=LinkFault(latency_s=0.2, jitter_s=0.1, drop_rate=0.3),
        odom=LinkFault(latency_s=0.05),
    )
    injector = FaultInjector(config)
    for i in range(100):
        injector.transmit("cmd_vel", Twist(0.3, 0.0), i * 0.01)
        injector.transmit("odom", {"i": i}, i * 0.01)
    injector.receive("cmd_vel", 0.5)  # 일부러 중간까지만 꺼낸다 — 남은 것은 '대기 중'
    injector.receive("odom", 0.5)
    injector.receive("estop", 0.5)

    report = injector.report()
    for channel, stats in report["channels"].items():
        assert (
            stats["sent"] == stats["delivered"] + stats["dropped"] + stats["pending"]
        ), channel
        assert stats["pending"] == injector.pending(channel)
    totals = report["totals"]
    assert totals["sent"] == sum(s["sent"] for s in report["channels"].values())
    assert totals["dropped"] > 0 and totals["delivered"] > 0
    # 손실률도 카운터에서 나온 값이어야 한다 — 전체 합계는 보낸 적 없는 안전 채널까지 분모에 들어간다
    cmd = report["channels"]["cmd_vel"]
    assert cmd["loss_pct"] == round(100.0 * cmd["dropped"] / cmd["sent"], 2)
    assert 0 < cmd["dropped"] < cmd["sent"]
    assert report["channels"]["odom"]["loss_pct"] == 0.0


def test_unknown_channel_is_rejected_before_it_is_counted():
    injector = FaultInjector(FaultConfig(seed=0))
    with pytest.raises(KeyError):
        injector.transmit(
            "cmd_val", Twist(0.3, 0.0), 0.0
        )  # 오타는 조용히 사라지면 안 된다
    assert all(stats.sent == 0 for stats in injector.stats.values())
