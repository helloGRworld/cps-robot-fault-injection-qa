"""Watchdog 단위 테스트 — 안전 코어의 시간 판정만 떼어서 고정한다.

`sim/ros2_bridge.py` 의 `ROS2BridgeCore` 는 시각을 인자로 받는 순수 상태기계다. 물리도
rclpy 도 필요 없으므로, 여기서는 **"명령이 끊긴 뒤 정확히 언제 멈추고, 무엇이 그것을
되살리는가"** 만 다룬다. 폐루프에서 같은 거동을 재는 통합 테스트는 `test_ros2_bridge.py` 에 있다.

이 파일이 고정하는 계약

1. 정지는 타임아웃 **경계에서** 일어난다(`age >= timeout`). 그 전까지는 마지막 명령을 그대로
   유지하고, 지나면 영속도로 떨어진다.
2. 트리거는 **끊긴 구간마다 1회**다. 틱이 반복돼도, 이미 정지 상태인데 또 넘겨도 카운터가
   부풀지 않는다(로그 폭주 방지). 반대로 구간이 두 번이면 두 번 센다.
3. 복귀는 **새 유효 명령으로만** 일어난다. 정지 유지 틱이 지나가도 스스로 돌아오지 않고,
   복귀가 나이 계산을 되감지도 않는다(복귀 직후 새 명령 시각이 기준).
4. 비정상 값(NaN)은 수신 카운터만 올리고 **나이 시계를 갱신하지 않는다**. NaN 이 계속 흐르는
   동안 Watchdog 이 계속 리셋되면 로봇은 마지막 정상 명령을 들고 영원히 달린다.
5. 명령을 한 번도 받지 않았으면 Watchdog 은 침묵한다(트리거 0). 콜드스타트를 고장으로
   세면 게이트 ④(처음부터 죽은 링크)가 거짓 실패한다.
6. E-Stop 이 Watchdog 보다 상위다 — 정지 중 비상정지가 걸리면 상태는 ESTOP 이고, 해제 뒤에는
   옛 명령을 재생하지 않는다.

    pytest -q tests/unit/test_watchdog.py
"""

from __future__ import annotations

import pytest

from sim.ros2_bridge import BridgeConfig, ROS2BridgeCore, SafetyState, Twist

DT = 0.02  # 제어 주기 [s]


# ────────────────────────────── 경계 ──────────────────────────────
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


def test_watchdog_timeout_must_be_positive():
    """0 초 타임아웃은 '영원히 기다림'이 아니라 '설정 실수'다 — 기동 시점에 막는다."""
    with pytest.raises(ValueError):
        BridgeConfig(watchdog_timeout_s=0.0)
    with pytest.raises(ValueError):
        BridgeConfig(watchdog_timeout_s=-0.5)


# ────────────────────────────── 복귀 ──────────────────────────────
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


def test_watchdog_counts_each_gap_once_while_recovery_keeps_the_new_command_clock():
    """복귀는 시계를 되감지 않는다 — 새 명령 시각부터 다시 세고, 다음 구간은 또 한 번 센다."""
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.2))
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    assert core.tick(0.2).is_zero
    assert core.stats.watchdog_trips == 1

    core.on_cmd_vel(Twist(0.25, 0.0), 0.25)          # 복귀
    assert core.state is SafetyState.NOMINAL
    assert core.tick(0.44) == Twist(0.25, 0.0)       # 0.19 s — 아직 살아 있다
    assert core.state is SafetyState.NOMINAL

    assert core.tick(0.45).is_zero                   # 0.20 s — 두 번째 구간, 두 번째 트리거
    assert core.stats.watchdog_trips == 2
    assert core.stats.watchdog_recoveries == 1


# ────────────────────────────── 비정상 입력 ──────────────────────────────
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


# ────────────────────────────── 콜드스타트 · 우선순위 ──────────────────────────────
def test_watchdog_is_silent_before_the_first_command():
    """명령이 한 번도 없었던 시간은 '끊긴 시간'이 아니다 — 침묵을 고장으로 세지 않는다."""
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.2))
    assert core.last_cmd_age(10.0) is None
    for t in (0.0, 0.2, 5.0):
        assert core.tick(t).is_zero
    assert core.stats.watchdog_trips == 0
    assert core.state is SafetyState.NOMINAL


def test_estop_outranks_a_watchdog_stop():
    """정지 중 비상정지는 상태를 ESTOP 으로 올리고, 해제해도 옛 명령을 재생하지 않는다."""
    core = ROS2BridgeCore(BridgeConfig(watchdog_timeout_s=0.2))
    core.on_cmd_vel(Twist(0.3, 0.0), 0.0)
    core.tick(0.2)
    assert core.state is SafetyState.WATCHDOG_STOP

    core.engage_estop(0.3, "operator")
    assert core.state is SafetyState.ESTOP
    assert core.stats.watchdog_trips == 1              # 정지 사실은 그대로 남는다
    assert core.on_cmd_vel(Twist(0.3, 0.0), 1.0).is_zero
    assert core.stats.cmd_vel_rejected == 1

    core.release_estop(1.1)
    assert core.state is SafetyState.NOMINAL
    assert core.last_cmd_time is None                  # 해제 뒤 첫 구동은 새 명령부터
    assert core.tick(1.1).is_zero
    assert core.stats.watchdog_trips == 1
