"""차량 SW QA #6 — 가상 차량 전원 모드 상태머신 단위 테스트.

상태표(7상태·허용 전이 14개), 전이 검증·디바운스·타이머·안전 복구, 결함 시나리오
12종 + 의도된 한계 1종의 탐지·복구, 정상 3갈래·랜덤 퍼징·신호 폭풍 불변식, 게이트
채점을 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.power_state_machine import gate_power06 as G
from experiments.vehicle_sw.power_state_machine import power_fsm as F
from experiments.vehicle_sw.power_state_machine import power_sim as M
from experiments.vehicle_sw.power_state_machine.power_fsm import (
    InputEvent,
    InputKind,
    PowerController,
    PowerState,
    SplitMix64,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 0.5초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _send(
    ctrl: PowerController,
    t: float,
    kind: InputKind,
    num: float = 0.0,
    text: str = "",
) -> None:
    ctrl.advance(t)
    ctrl.handle_input(InputEvent(kind, t, num, text))


def _drive_to_run(ctrl: PowerController, t0: float = 0.0) -> None:
    _send(ctrl, t0 + 100.0, InputKind.WAKE_HIGH)
    _send(ctrl, t0 + 110.0, InputKind.WAKE_LOW)
    _send(ctrl, t0 + 300.0, InputKind.ACC_ON)
    _send(ctrl, t0 + 600.0, InputKind.IGN_HIGH)
    _send(ctrl, t0 + 800.0, InputKind.CRANK_REQ)
    _send(ctrl, t0 + 850.0, InputKind.VOLTAGE, 10.6)
    _send(ctrl, t0 + 1200.0, InputKind.ENGINE_STARTED)
    _send(ctrl, t0 + 1201.0, InputKind.CAN_VOLTAGE, 14.2)
    _send(ctrl, t0 + 1201.0, InputKind.VOLTAGE, 14.2)


def _codes(ctrl: PowerController) -> list[str]:
    return [d.code for d in ctrl.detections]


def _path(ctrl: PowerController) -> list[str]:
    return [f"{t.old.value}->{t.new.value}" for t in ctrl.transitions]


# ── 상태표 ──────────────────────────────────────────────────────────────────
def test_state_order_has_seven_states() -> None:
    assert F.STATE_ORDER == (
        "SLEEP",
        "OFF",
        "ACC",
        "IGN",
        "CRANK",
        "RUN",
        "SHUTDOWN",
    )


def test_legal_edge_count_14() -> None:
    assert len(F.LEGAL_EDGES) == 14


def test_legal_edges_contain_expected_cycle() -> None:
    cycle = [
        (PowerState.SLEEP, PowerState.OFF),
        (PowerState.OFF, PowerState.ACC),
        (PowerState.ACC, PowerState.IGN),
        (PowerState.IGN, PowerState.CRANK),
        (PowerState.CRANK, PowerState.RUN),
        (PowerState.RUN, PowerState.ACC),
        (PowerState.ACC, PowerState.OFF),
        (PowerState.OFF, PowerState.SHUTDOWN),
        (PowerState.SHUTDOWN, PowerState.SLEEP),
    ]
    assert all(edge in F.LEGAL_EDGES for edge in cycle)


def test_illegal_examples_are_not_legal() -> None:
    assert len(F.ILLEGAL_EXAMPLES) == 6
    assert all(not F.is_legal(a, b) for a, b in F.ILLEGAL_EXAMPLES)


def test_no_self_transition_in_table() -> None:
    assert all(a is not b for a, b in F.LEGAL_EDGES)


def test_fault_reasons_catalog_has_meanings() -> None:
    assert len(F.FAULT_REASONS) == 15
    assert all(F.REASON_MEANINGS[r] for r in F.FAULT_REASONS)


def test_controller_fault_switches_five() -> None:
    assert len(F.CONTROLLER_FAULTS) == 5


def test_threshold_constants() -> None:
    assert F.WAKE_DEBOUNCE_MS == 5.0
    assert F.WAKE_LATCH_MS == 50.0
    assert F.IGN_DEBOUNCE_MS == 20.0
    assert F.ACC_KEEPALIVE_MS == 30_000.0
    assert F.ACC_SUPERVISOR_MARGIN_MS == 500.0
    assert F.CRANK_BROWNOUT_V == 9.0
    assert F.CRANK_BROWNOUT_SAMPLES == 2
    assert F.CRANK_RETRY_COOLDOWN_MS == 500.0
    assert F.SHUTDOWN_TIMEOUT_MS == 500.0
    assert F.NM_SLEEP_ACK_TIMEOUT_MS == 100.0
    assert F.NM_RETRY_BACKOFF_MS == 150.0
    assert F.BOOT_CHECK_MS == 20.0
    assert F.VOLT_SENSOR_TOLERANCE_V == 0.5


# ── 도우미 ──────────────────────────────────────────────────────────────────
def test_splitmix64_deterministic() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_splitmix64_uniform_bounds() -> None:
    rng = SplitMix64(7)
    values = [rng.uniform(25.0, 240.0) for _ in range(200)]
    assert all(25.0 <= v < 240.0 for v in values)


def test_median_odd_and_even() -> None:
    assert F.median([3.0, 1.0, 2.0]) == 2.0
    assert F.median([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_wilson_upper_zero_of_600() -> None:
    assert round(F.wilson_upper_pct(0, 600), 4) == 0.6362


def test_wilson_upper_zero_of_200() -> None:
    assert round(F.wilson_upper_pct(0, 200), 4) == 1.8846


def test_trial_seed_distinct() -> None:
    seeds = {M._trial_seed(M.BASE_SEED, s, t) for s in range(5) for t in range(20)}
    assert len(seeds) == 100


# ── 컨트롤러 기초 동작 ──────────────────────────────────────────────────────
def test_initial_state_sleep() -> None:
    assert PowerController().state is PowerState.SLEEP


def test_wake_debounce_5ms() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    c.advance(104.9)
    assert c.state is PowerState.SLEEP
    c.advance(105.0)
    assert c.state is PowerState.OFF
    assert len(c.detections) == 0


def test_wake_glitch_under_5ms_rejected() -> None:
    c = PowerController()
    _send(c, 500.0, InputKind.WAKE_HIGH)
    _send(c, 501.5, InputKind.WAKE_LOW)
    c.advance(700.0)
    assert _codes(c) == ["phantom_wakeup_rejected"]
    assert c.state is PowerState.SLEEP
    assert len(c.transitions) == 0


def test_acc_on_ignored_in_sleep() -> None:
    c = PowerController()
    _send(c, 50.0, InputKind.ACC_ON)
    assert c.state is PowerState.SLEEP
    assert len(c.transitions) == 0


def test_ign_debounce_20ms() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    c.advance(619.9)
    assert c.state is PowerState.ACC
    c.advance(620.0)
    assert c.state is PowerState.IGN
    assert len(c.detections) == 0


def test_ign_bounce_debounced_single_transition() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    for i, kind in enumerate(
        (
            InputKind.IGN_HIGH,
            InputKind.IGN_LOW,
            InputKind.IGN_HIGH,
            InputKind.IGN_LOW,
            InputKind.IGN_HIGH,
        )
    ):
        _send(c, 800.0 + i * 4.0, kind)
    c.advance(1000.0)
    assert c.state is PowerState.IGN
    assert c.ign_flips == 1
    assert len(c.detections) == 0


def test_ign_bounce_without_debounce_detected() -> None:
    c = PowerController(faults=frozenset({"missing_ign_debounce"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    for i, kind in enumerate(
        (
            InputKind.IGN_HIGH,
            InputKind.IGN_LOW,
            InputKind.IGN_HIGH,
            InputKind.IGN_LOW,
            InputKind.IGN_HIGH,
        )
    ):
        _send(c, 800.0 + i * 4.0, kind)
    c.advance(1000.0)
    assert _codes(c) == ["ign_chatter"]
    assert c.chatter_bursts == 1
    assert c.ign_flips == 1
    assert c.ign_hold_settles == 1
    assert c.state is PowerState.IGN


def test_full_key_cycle_nine_transitions() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 5000.0, InputKind.IGN_LOW)
    _send(c, 5500.0, InputKind.ACC_OFF)
    _send(c, 5600.0, InputKind.SHUTDOWN_REQ)
    _send(c, 5615.0, InputKind.NM_ACK)
    _send(c, 5680.0, InputKind.FLUSH_DONE)
    c.advance(5900.0)
    assert _path(c) == [
        "SLEEP->OFF",
        "OFF->ACC",
        "ACC->IGN",
        "IGN->CRANK",
        "CRANK->RUN",
        "RUN->ACC",
        "ACC->OFF",
        "OFF->SHUTDOWN",
        "SHUTDOWN->SLEEP",
    ]
    assert _codes(c) == []
    assert not c.dirty_shadow


def test_shutdown_waits_for_flush_and_nm_ack() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 580.0, InputKind.FLUSH_DONE)
    assert c.state is PowerState.SHUTDOWN
    _send(c, 590.0, InputKind.NM_ACK)
    assert c.state is PowerState.SLEEP


def test_shutdown_drain_timeout_500ms() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 515.0, InputKind.NM_ACK)
    c.advance(999.9)
    assert c.state is PowerState.SHUTDOWN
    c.advance(1000.0)
    assert _codes(c) == ["shutdown_drain_timeout"]
    assert c.state is PowerState.SLEEP
    assert c.drain_forced_sleeps == 1


def test_nm_ack_timeout_aborts_and_retries() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 580.0, InputKind.FLUSH_DONE)
    c.advance(600.0)
    assert _codes(c) == ["nm_sleep_ack_timeout"]
    assert c.state is PowerState.OFF
    c.advance(749.9)
    assert c.state is PowerState.OFF
    c.advance(750.0)
    assert c.state is PowerState.SHUTDOWN
    assert c.nm_retry_count == 1
    _send(c, 765.0, InputKind.NM_ACK)
    assert c.state is PowerState.SLEEP
    assert c.nm_attempts == 2


def test_acc_keepalive_timeout_at_30300() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    c.advance(30_299.9)
    assert c.state is PowerState.ACC
    c.advance(30_300.0)
    assert c.state is PowerState.SHUTDOWN
    assert len(c.detections) == 0


def test_acc_keepalive_bypass_supervisor() -> None:
    c = PowerController(faults=frozenset({"acc_keepalive_timeout_bypass"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    c.advance(30_300.0)
    assert c.state is PowerState.ACC
    c.advance(30_800.0)
    assert _codes(c) == ["acc_keepalive_bypass"]
    _send(c, 30_815.0, InputKind.NM_ACK)
    _send(c, 30_880.0, InputKind.FLUSH_DONE)
    assert c.state is PowerState.SLEEP
    assert not c.dirty_shadow


def test_crank_brownout_needs_two_samples() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    _send(c, 800.0, InputKind.CRANK_REQ)
    _send(c, 850.0, InputKind.VOLTAGE, 7.8)
    assert c.state is PowerState.CRANK
    assert len(c.detections) == 0
    _send(c, 855.0, InputKind.VOLTAGE, 7.8)
    assert c.state is PowerState.IGN
    assert _codes(c) == ["crank_brownout"]


def test_crank_brownout_retries_after_cooldown() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    _send(c, 800.0, InputKind.CRANK_REQ)
    _send(c, 850.0, InputKind.VOLTAGE, 7.8)
    _send(c, 855.0, InputKind.VOLTAGE, 7.8)
    _send(c, 880.0, InputKind.VOLTAGE, 12.6)
    c.advance(1354.9)
    assert c.state is PowerState.IGN
    _send(c, 1355.0, InputKind.VOLTAGE, 10.6)
    assert c.state is PowerState.CRANK
    assert c.crank_attempts == 2
    assert c.crank_retry_count == 1
    _send(c, 1755.0, InputKind.ENGINE_STARTED)
    assert c.state is PowerState.RUN


def test_crank_timeout_1500ms() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    _send(c, 800.0, InputKind.CRANK_REQ)
    c.advance(2299.9)
    assert c.state is PowerState.CRANK
    c.advance(2300.0)
    assert c.state is PowerState.IGN
    assert _codes(c) == ["crank_timeout"]


def test_illegal_direct_sleep_from_run_rejected() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 3000.0, InputKind.DIRECT_SLEEP_REQ)
    assert _codes(c) == ["illegal_transition"]
    assert c.detections[0].detail == "RUN->SLEEP"
    assert c.rejected_illegal == 1
    _send(c, 3015.0, InputKind.NM_ACK)
    _send(c, 3080.0, InputKind.FLUSH_DONE)
    c.advance(3200.0)
    assert _path(c)[-4:] == [
        "RUN->ACC",
        "ACC->OFF",
        "OFF->SHUTDOWN",
        "SHUTDOWN->SLEEP",
    ]
    assert not c.dirty_shadow


def test_illegal_direct_sleep_from_acc_rejected() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 400.0, InputKind.DIRECT_SLEEP_REQ)
    _send(c, 415.0, InputKind.NM_ACK)
    _send(c, 480.0, InputKind.FLUSH_DONE)
    assert _codes(c) == ["illegal_transition"]
    assert c.state is PowerState.SLEEP
    assert not c.dirty_shadow


def test_direct_sleep_in_shutdown_before_ready_rejected() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 400.0, InputKind.SHUTDOWN_REQ)
    _send(c, 401.0, InputKind.DIRECT_SLEEP_REQ)
    assert _codes(c) == ["illegal_transition"]
    assert c.state is PowerState.SHUTDOWN


def test_wakeup_sleep_race_replayed_with_fault() -> None:
    c = PowerController(faults=frozenset({"wakeup_sleep_race"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.ACC_OFF)
    _send(c, 600.0, InputKind.SHUTDOWN_REQ)
    _send(c, 615.0, InputKind.NM_ACK)
    _send(c, 679.0, InputKind.WAKE_HIGH)
    _send(c, 680.0, InputKind.FLUSH_DONE)
    c.advance(700.0)
    assert _codes(c) == ["wakeup_sleep_race"]
    assert c.state is PowerState.OFF
    assert c.wake_race_replays == 1


def test_wakeup_sleep_race_control_no_detection() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.ACC_OFF)
    _send(c, 600.0, InputKind.SHUTDOWN_REQ)
    _send(c, 615.0, InputKind.NM_ACK)
    _send(c, 679.0, InputKind.WAKE_HIGH)
    _send(c, 680.0, InputKind.FLUSH_DONE)
    c.advance(720.0)
    assert c.state is PowerState.OFF
    assert len(c.detections) == 0


def test_wake_during_shutdown_aborts() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 400.0, InputKind.ACC_OFF)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 510.0, InputKind.WAKE_HIGH)
    c.advance(520.0)
    assert c.state is PowerState.OFF
    assert len(c.detections) == 0


def test_double_wakeup_normal_latch() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 110.0, InputKind.WAKE_HIGH)
    _send(c, 125.0, InputKind.WAKE_LOW)
    assert c.wake_inits == 1
    assert len(c.detections) == 0


def test_double_wakeup_fault_detected() -> None:
    c = PowerController(faults=frozenset({"double_wakeup_reentry"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 110.0, InputKind.WAKE_HIGH)
    _send(c, 125.0, InputKind.WAKE_LOW)
    assert _codes(c) == ["duplicate_wakeup"]
    assert c.wake_inits == 1


def test_wake_latch_expires_after_50ms() -> None:
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 160.0, InputKind.WAKE_HIGH)
    _send(c, 170.0, InputKind.WAKE_LOW)
    assert c.wake_inits == 2
    assert len(c.detections) == 0


def test_unsafe_shutdown_deferred_until_safe() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 2000.0, InputKind.GEAR_SPEED, 12.0, "R")
    _send(c, 2000.0, InputKind.SHUTDOWN_REQ)
    assert _codes(c) == ["unsafe_shutdown_deferred"]
    assert c.state is PowerState.RUN
    c.advance(2199.0)
    assert c.state is PowerState.RUN
    _send(c, 2200.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 2215.0, InputKind.NM_ACK)
    _send(c, 2280.0, InputKind.FLUSH_DONE)
    assert c.state is PowerState.SLEEP
    assert not c.dirty_shadow


def test_gear_r_speed_zero_still_unsafe() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "R")
    _send(c, 2000.0, InputKind.SHUTDOWN_REQ)
    assert c.state is PowerState.RUN
    assert c.deferred_shutdown


def test_ign_off_deferred_while_moving() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 40.0, "D")
    _send(c, 2000.0, InputKind.IGN_LOW)
    c.advance(2100.0)
    assert c.state is PowerState.RUN
    assert c.deferred_ign_off
    _send(c, 2200.0, InputKind.GEAR_SPEED, 0.0, "P")
    c.advance(2300.0)
    assert c.state is PowerState.ACC
    assert len(c.detections) == 0


def test_watchdog_restore_off_ok() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "OFF")
    c.advance(3020.0)
    assert c.state is PowerState.OFF
    assert len(c.detections) == 0


def test_watchdog_restore_run_forced_off() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "RUN")
    c.advance(3019.9)
    assert c.state is PowerState.RUN
    assert len(c.detections) == 0
    c.advance(3020.0)
    assert _codes(c) == ["wrong_mode_restore"]
    assert c.state is PowerState.OFF
    safe = [t for t in c.transitions if t.kind == "reset_safe"]
    assert len(safe) == 1
    assert safe[0].old is PowerState.RUN and safe[0].new is PowerState.OFF


def test_watchdog_restore_acc_also_wrong() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "ACC")
    c.advance(3020.0)
    assert _codes(c) == ["wrong_mode_restore"]
    assert c.state is PowerState.OFF


def test_nvm_flush_skipped_detected_and_recovered() -> None:
    c = PowerController(faults=frozenset({"nvm_flush_skipped_on_sleep"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.ACC_OFF)
    _send(c, 600.0, InputKind.SHUTDOWN_REQ)
    _send(c, 615.0, InputKind.NM_ACK)
    assert _codes(c) == ["nvm_flush_missing"]
    assert c.state is PowerState.OFF
    assert c.flush_recoveries == 1
    assert c.actions[-1].kind.value == "START_FLUSH"
    _send(c, 695.0, InputKind.FLUSH_DONE)
    _send(c, 710.0, InputKind.NM_ACK)
    assert c.state is PowerState.SLEEP
    assert not c.dirty_shadow
    assert c.nm_attempts == 2
    assert len(c.detections) == 1


def test_run_voltage_out_of_range() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.CAN_VOLTAGE, 10.9)
    _send(c, 2000.0, InputKind.VOLTAGE, 10.9)
    assert _codes(c) == ["run_voltage_out_of_range"]


def test_voltage_sensor_mismatch_over_tolerance() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.VOLTAGE, 14.8)
    assert _codes(c) == ["voltage_sensor_mismatch"]


def test_voltage_sensor_bias_within_tolerance_unseen() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.VOLTAGE, 14.6)
    assert len(c.detections) == 0


def test_run_voltage_bounds_inclusive() -> None:
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.CAN_VOLTAGE, 11.5)
    _send(c, 2000.0, InputKind.VOLTAGE, 11.5)
    _send(c, 2001.0, InputKind.CAN_VOLTAGE, 15.0)
    _send(c, 2001.0, InputKind.VOLTAGE, 15.0)
    assert len(c.detections) == 0


# ── 시나리오 단위 시험(고정 시드 1회씩) ─────────────────────────────────────
DETECTED_KEYS = [s.key for s in M.SCENARIOS if s.detection == "detected"]


@pytest.mark.parametrize("key", DETECTED_KEYS)
def test_scenario_detected_and_recovered(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    out = M.run_trial(key, M._trial_seed(M.BASE_SEED, 2, 0), inject=True)
    assert out.detected
    assert out.recovered
    assert out.reason == spec.expected_reason
    assert out.all_legal
    assert out.latency_ms is not None
    lo, hi = spec.latency_window_ms
    assert lo <= out.latency_ms <= hi


@pytest.mark.parametrize("key", DETECTED_KEYS)
def test_scenario_single_expected_reason(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    out = M.run_trial(key, M._trial_seed(M.BASE_SEED, 3, 0), inject=True)
    assert out.reason_counts == {spec.expected_reason: 1}


@pytest.mark.parametrize("key", DETECTED_KEYS)
def test_scenario_control_clean(key: str) -> None:
    out = M.run_trial(key, M._trial_seed(M.BASE_SEED, 4, 0), inject=False)
    assert not out.detected
    assert out.latency_ms is None
    assert out.all_legal


def test_limitation_sensor_bias_unseen() -> None:
    out = M.run_trial(
        "sensor_bias_within_band_unseen",
        M._trial_seed(M.BASE_SEED, 10, 0),
        inject=True,
    )
    assert not out.detected
    assert out.final_state == "RUN"


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIOS])
def test_scenario_contract_known(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    contract = G.SCENARIO_CONTRACT[key]
    assert spec.fault_kind == contract["reason"] or contract["reason"] is None
    assert tuple(contract["window"]) == spec.latency_window_ms


# ── 정상·퍼징·폭풍 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("suite", M.NORMAL_SUITES)
def test_normal_suite_zero_detections(suite: str) -> None:
    row = M.run_normal_trial(suite, M._trial_seed(M.BASE_SEED, 70, 0))
    assert row["detections"] == []
    assert row["final_state"] == "SLEEP"
    assert row["all_legal"]
    assert row["flush_clean"]
    assert row["unsafe_run_off"] == 0


def test_normal_full_cycle_nine_transitions() -> None:
    seed = M._trial_seed(M.BASE_SEED, 71, 0)
    row = M.run_normal_trial("normal_full_power_cycle", seed)
    assert row["transitions"] == 9


def test_normal_acc_timeout_and_short_five_transitions() -> None:
    a = M.run_normal_trial(
        "normal_wakeup_acc_timeout_sleep", M._trial_seed(M.BASE_SEED, 72, 0)
    )
    seed_b = M._trial_seed(M.BASE_SEED, 73, 0)
    b = M.run_normal_trial("normal_short_acc_shutdown", seed_b)
    assert a["transitions"] == 5
    assert b["transitions"] == 5


def test_fuzz_trials_zero_detections_and_invariants() -> None:
    for i in range(10):
        row = M.run_fuzz_trial(M._trial_seed(M.BASE_SEED, 901, i))
        assert row["detections"] == []
        assert row["illegal_edges"] == 0
        assert row["unsafe_run_off"] == 0
        assert row["transitions"] > 0


def test_storm_trials_never_accept_illegal_transition() -> None:
    for i in range(10):
        row = M.run_storm_trial(M._trial_seed(M.BASE_SEED, 1501, i))
        assert row["illegal_edges"] == 0
        assert row["unsafe_run_off"] == 0
        assert row["dirty_sleep"] == 0


# ── 실험·게이트 계약 ────────────────────────────────────────────────────────
def test_run_experiment_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["fault_scenarios"] == 13
    assert tot["detected_scenarios"] == 12
    assert tot["limitation_scenarios"] == 1
    assert tot["detected"] == 2400
    assert tot["recovered"] == 2400
    assert tot["detection_rate_pct"] == 100.0
    assert tot["recovery_rate_pct"] == 100.0
    assert tot["limitation_detected"] == 0
    assert tot["control_false_alarms"] == 0


def test_run_experiment_normal_and_fuzz(run: dict[str, Any]) -> None:
    assert run["normal"]["trials"] == 600
    assert run["normal"]["false_alarms"] == 0
    assert run["normal"]["wilson95_upper_pct"] == 0.6362
    assert run["fuzz"]["runs"] == 200
    assert run["fuzz"]["false_alarms"] == 0
    assert run["fuzz"]["state_coverage"] == 7
    assert run["fuzz"]["invariant_violations"] == 0
    assert run["storm"]["runs"] == 200
    assert run["storm"]["invariant_violations"] == 0


def test_run_experiment_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["state_count"] == 7
    assert vec["legal_edge_count"] == 14
    assert vec["thresholds"]["acc_keepalive_ms"] == 30_000.0
    assert vec["debounce_ms"]["ign_debounce"] == 20.0
    assert vec["environment"]["nvm_flush_delay_ms"] == 80.0


def test_gate_all_checks_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 220


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["codec"] == {"passed": 48, "total": 48}
    assert groups["protocol"] == {"passed": 54, "total": 54}
    assert groups["normal"] == {"passed": 27, "total": 27}
    assert groups["scenario"] == {"passed": 77, "total": 77}
    assert groups["contract"] == {"passed": 13, "total": 13}
    assert groups["replay"] == {"passed": 1, "total": 1}


def test_gate_evaluate_on_reduced_run_flags_failures() -> None:
    small = M.run_experiment(
        normal_trials=2, fault_trials=2, fuzz_runs=2, storm_runs=2
    )
    checks = G.evaluate(small)
    assert any(not c["ok"] for c in checks)


def test_scenario_contract_covers_all_scenarios() -> None:
    assert [s.key for s in M.SCENARIOS] == list(G.SCENARIO_CONTRACT)


def test_signal_catalog_matches_reasons(run: dict[str, Any]) -> None:
    catalog = run["signal_catalog"]
    assert [row["reason"] for row in catalog] == list(F.FAULT_REASONS)
    assert all(row["meaning"] for row in catalog)


def test_render_text_mentions_verdict(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "summary": {
            "passed": passed,
            "total": len(checks),
            "verdict": "PASS",
            "exit_code": 0,
        },
        "checks": checks,
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "fuzz": run["fuzz"],
        "storm": run["storm"],
    }
    text = G.render_text(gate)
    assert "차량 SW QA #6" in text
    assert "PASS (220/220)" in text
