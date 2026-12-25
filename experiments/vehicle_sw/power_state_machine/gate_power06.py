"""차량 SW QA #6 게이트 — 가상 차량 전원 모드 상태머신의 수치 계약.

`power_sim.run_experiment()` 결과(run.json)를 입력으로 상태표·임계 상수·컨트롤러
동작(전이 검증·디바운스·타이머·복구), 정상 3갈래·퍼징 2종, 결함 12종 + 의도된 한계
1종, 정상 대조, 재현·설정 계약을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/power_state_machine/gate_power06.py \\
        --json reports/vehicle-sw-power06/run.json \\
        --gate-json reports/vehicle-sw-power06/gate.json \\
        --txt reports/vehicle-sw-power06/gate-run.txt
    python3 experiments/vehicle_sw/power_state_machine/gate_power06.py \\
        --from-json reports/vehicle-sw-power06/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.power_state_machine import power_fsm as F
from experiments.vehicle_sw.power_state_machine import power_sim as M
from experiments.vehicle_sw.power_state_machine.power_fsm import (
    InputEvent,
    InputKind,
    PowerController,
    PowerState,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-power06" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-power06" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-power06" / "gate-run.txt"

EXPECTED_STATES = ("SLEEP", "OFF", "ACC", "IGN", "CRANK", "RUN", "SHUTDOWN")
EXPECTED_EDGES: tuple[tuple[str, str], ...] = (
    ("SLEEP", "OFF"),
    ("OFF", "ACC"),
    ("OFF", "SHUTDOWN"),
    ("ACC", "OFF"),
    ("ACC", "IGN"),
    ("ACC", "SHUTDOWN"),
    ("IGN", "ACC"),
    ("IGN", "CRANK"),
    ("CRANK", "RUN"),
    ("CRANK", "IGN"),
    ("RUN", "ACC"),
    ("RUN", "IGN"),
    ("SHUTDOWN", "SLEEP"),
    ("SHUTDOWN", "OFF"),
)

# 시나리오별 계약: (기대 사유, 기대 최종 상태, 지연 중앙값, 지연 창)
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "illegal_direct_sleep_from_run": {
        "reason": "illegal_transition",
        "final": "SLEEP",
        "median": 0.0,
        "window": (0.0, 1.0),
    },
    "crank_low_voltage_brownout": {
        "reason": "crank_brownout",
        "final": "RUN",
        "median": 5.0,
        "window": (0.0, 10.0),
    },
    "wakeup_sleep_race": {
        "reason": "wakeup_sleep_race",
        "final": "ACC",
        "median": 1.0,
        "window": (0.0, 3.0),
    },
    "stuck_in_shutdown_drain": {
        "reason": "shutdown_drain_timeout",
        "final": "SLEEP",
        "median": 500.0,
        "window": (490.0, 510.0),
    },
    "missing_ign_debounce": {
        "reason": "ign_chatter",
        "final": "IGN",
        "median": 4.0,
        "window": (0.0, 10.0),
    },
    "acc_keepalive_timeout_bypass": {
        "reason": "acc_keepalive_bypass",
        "final": "SLEEP",
        "median": 30_500.0,
        "window": (30_490.0, 30_510.0),
    },
    "double_wakeup_reentry": {
        "reason": "duplicate_wakeup",
        "final": "ACC",
        "median": 5.0,
        "window": (0.0, 10.0),
    },
    "can_nm_sleep_without_ack": {
        "reason": "nm_sleep_ack_timeout",
        "final": "SLEEP",
        "median": 100.0,
        "window": (90.0, 110.0),
    },
    "watchdog_reset_wrong_mode": {
        "reason": "wrong_mode_restore",
        "final": "RUN",
        "median": 20.0,
        "window": (10.0, 30.0),
    },
    "phantom_wakeup_glitch": {
        "reason": "phantom_wakeup_rejected",
        "final": "SLEEP",
        "median": 1.5,
        "window": (0.0, 5.0),
    },
    "reverse_gear_shutdown_unsafe": {
        "reason": "unsafe_shutdown_deferred",
        "final": "SLEEP",
        "median": 0.0,
        "window": (0.0, 1.0),
    },
    "nvm_flush_skipped_on_sleep": {
        "reason": "nvm_flush_missing",
        "final": "SLEEP",
        "median": 14.834,
        "window": (5.0, 30.0),
    },
    "sensor_bias_within_band_unseen": {
        "reason": None,
        "final": "RUN",
        "median": None,
        "window": (0.0, 0.0),
    },
}

THRESHOLD_CONTRACT: dict[str, float] = {
    "acc_keepalive_ms": 30_000.0,
    "acc_supervisor_margin_ms": 500.0,
    "crank_max_ms": 1_500.0,
    "crank_brownout_v": 9.0,
    "crank_brownout_samples": 2.0,
    "crank_retry_v": 12.0,
    "crank_retry_cooldown_ms": 500.0,
    "crank_retry_recheck_ms": 100.0,
    "crank_max_retries": 3.0,
    "shutdown_timeout_ms": 500.0,
    "nm_sleep_ack_timeout_ms": 100.0,
    "nm_retry_backoff_ms": 150.0,
    "boot_check_ms": 20.0,
    "run_volt_min": 11.5,
    "run_volt_max": 15.0,
    "volt_sensor_tolerance_v": 0.5,
}

ENV_CONTRACT: dict[str, float] = {
    "nvm_flush_delay_ms": 80.0,
    "nm_ack_delay_ms": 15.0,
    "engine_start_delay_ms": 400.0,
    "run_voltage_v": 14.2,
    "rest_voltage_v": 12.6,
    "brownout_v": 7.8,
    "sensor_bias_v": 0.4,
    "glitch_pulse_ms": 1.5,
    "ign_bounce_gap_ms": 4.0,
}

DEBOUNCE_CONTRACT: dict[str, float] = {
    "wake_debounce": 5.0,
    "wake_latch": 50.0,
    "ign_debounce": 20.0,
}


def _add(
    checks: list[dict[str, Any]],
    cid: str,
    group: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool,
) -> None:
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _send(
    ctrl: PowerController,
    t: float,
    kind: InputKind,
    num: float = 0.0,
    text: str = "",
) -> None:
    """시각 t 까지 타이머를 진행한 뒤 입력 하나를 넣는다."""
    ctrl.advance(t)
    ctrl.handle_input(InputEvent(kind, t, num, text))


def _drive_to_run(ctrl: PowerController, t0: float = 0.0) -> float:
    """표준 경로(SLEEP→OFF→…→RUN)를 t0 기준으로 진행하고 RUN 시각을 돌려준다."""
    _send(ctrl, t0 + 100.0, InputKind.WAKE_HIGH)
    _send(ctrl, t0 + 110.0, InputKind.WAKE_LOW)
    _send(ctrl, t0 + 300.0, InputKind.ACC_ON)
    _send(ctrl, t0 + 600.0, InputKind.IGN_HIGH)
    _send(ctrl, t0 + 800.0, InputKind.CRANK_REQ)
    _send(ctrl, t0 + 850.0, InputKind.VOLTAGE, 10.6)
    _send(ctrl, t0 + 1200.0, InputKind.ENGINE_STARTED)
    _send(ctrl, t0 + 1201.0, InputKind.CAN_VOLTAGE, 14.2)
    _send(ctrl, t0 + 1201.0, InputKind.VOLTAGE, 14.2)
    return t0 + 1200.0


def _codes(ctrl: PowerController) -> list[str]:
    return [d.code for d in ctrl.detections]


def _path(ctrl: PowerController) -> list[str]:
    return [f"{t.old.value}->{t.new.value}" for t in ctrl.transitions]


# ── 상태표·상수 계약 ────────────────────────────────────────────────────────
def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run.get("vectors", {})
    states = vec.get("states", [])
    _add(
        checks,
        "codec_states_7",
        "codec",
        "상태 7개 순서(SLEEP·OFF·ACC·IGN·CRANK·RUN·SHUTDOWN)",
        list(EXPECTED_STATES),
        states,
        tuple(states) == EXPECTED_STATES and vec.get("state_count") == 7,
    )
    edges = [tuple(e) for e in vec.get("legal_edges", [])]
    _add(
        checks,
        "codec_edge_count_14",
        "codec",
        "허용 전이 14개 · 중복 없음",
        "14 unique",
        f"{len(edges)} / {len(set(edges))}",
        len(edges) == 14
        and len(set(edges)) == 14
        and vec.get("legal_edge_count") == 14,
    )
    for old, new in EXPECTED_EDGES:
        cid = f"codec_edge_{old.lower()}_{new.lower()}"
        _add(
            checks,
            cid,
            "codec",
            f"허용 전이 {old}->{new}",
            True,
            (old, new) in edges,
            (old, new) in edges,
        )
    illegal = [tuple(e) for e in vec.get("illegal_examples", [])]
    _add(
        checks,
        "codec_illegal_examples_absent",
        "codec",
        "대표 비허용 쌍 6개 모두 전이표에 없음",
        "6 absent",
        sum(1 for e in illegal if e not in edges),
        len(illegal) == 6 and all(e not in edges for e in illegal),
    )
    _add(
        checks,
        "codec_no_self_edges",
        "codec",
        "자기 전이 0개",
        0,
        sum(1 for a, b in edges if a == b),
        all(a != b for a, b in edges),
    )
    _add(
        checks,
        "codec_controller_faults_5",
        "codec",
        "컨트롤러 결함 스위치 5개",
        list(F.CONTROLLER_FAULTS),
        vec.get("controller_faults"),
        vec.get("controller_faults") == list(F.CONTROLLER_FAULTS)
        and len(F.CONTROLLER_FAULTS) == 5,
    )
    _add(
        checks,
        "codec_fault_reasons_15",
        "codec",
        "탐지 사유 코드 15개 · 카탈로그 일치",
        15,
        vec.get("fault_reasons", []),
        vec.get("fault_reasons") == list(F.FAULT_REASONS)
        and len(F.FAULT_REASONS) == 15,
    )
    deb = vec.get("debounce_ms", {})
    for key, want in DEBOUNCE_CONTRACT.items():
        _add(
            checks,
            f"codec_debounce_{key}",
            "codec",
            f"디바운스 {key} = {want:g} ms",
            want,
            deb.get(key),
            deb.get(key) == want,
        )
    thr = vec.get("thresholds", {})
    for key, want in THRESHOLD_CONTRACT.items():
        _add(
            checks,
            f"codec_threshold_{key}",
            "codec",
            f"임계 {key} = {want:g}",
            want,
            thr.get(key),
            thr.get(key) == want,
        )
    env = vec.get("environment", {})
    for key, want in ENV_CONTRACT.items():
        _add(
            checks,
            f"codec_env_{key}",
            "codec",
            f"합성 환경 상수 {key} = {want:g}",
            want,
            env.get(key),
            env.get(key) == want,
        )


# ── 컨트롤러 동작 검사 ──────────────────────────────────────────────────────
def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    # 초기 상태·웨이크 디바운스
    c = PowerController()
    _add(
        checks,
        "p_initial_sleep",
        "protocol",
        "전원 상태기 초기 상태 SLEEP",
        "SLEEP",
        c.state.value,
        c.state is PowerState.SLEEP,
    )
    _send(c, 100.0, InputKind.WAKE_HIGH)
    c.advance(104.9)
    before = c.state.value
    c.advance(105.0)
    after = c.state.value
    _add(
        checks,
        "p_wake_debounce_5ms",
        "protocol",
        "웨이크 5 ms 디바운스 — 104.9 ms SLEEP 유지, 105.0 ms OFF",
        "SLEEP->OFF",
        f"{before}->{after}",
        before == "SLEEP" and after == "OFF",
    )
    _add(
        checks,
        "p_wake_no_detection",
        "protocol",
        "정상 웨이크는 탐지 0",
        0,
        len(c.detections),
        len(c.detections) == 0,
    )

    # 글리치 웨이크
    c = PowerController()
    _send(c, 500.0, InputKind.WAKE_HIGH)
    _send(c, 501.5, InputKind.WAKE_LOW)
    c.advance(600.0)
    _add(
        checks,
        "p_phantom_glitch_rejected",
        "protocol",
        "1.5 ms 웨이크 펄스 → phantom_wakeup_rejected · SLEEP 유지 · 전이 0",
        "phantom_wakeup_rejected/SLEEP/0",
        f"{_codes(c)}/{c.state.value}/{len(c.transitions)}",
        _codes(c) == ["phantom_wakeup_rejected"]
        and c.state is PowerState.SLEEP
        and len(c.transitions) == 0,
    )

    # ACC_ON in SLEEP 무시 · OFF 에서 ACC
    c = PowerController()
    _send(c, 50.0, InputKind.ACC_ON)
    _add(
        checks,
        "p_acc_on_ignored_in_sleep",
        "protocol",
        "SLEEP 에서 ACC_ON 무시",
        "SLEEP/0 transitions",
        f"{c.state.value}/{len(c.transitions)}",
        c.state is PowerState.SLEEP and len(c.transitions) == 0,
    )
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _add(
        checks,
        "p_acc_on_from_off",
        "protocol",
        "OFF 에서 ACC_ON → ACC · 경로 SLEEP->OFF->ACC",
        ["SLEEP->OFF", "OFF->ACC"],
        _path(c),
        _path(c) == ["SLEEP->OFF", "OFF->ACC"],
    )

    # IGN 디바운스 20 ms
    c = PowerController()
    _drive_to_run(c)
    c2 = PowerController()
    _send(c2, 100.0, InputKind.WAKE_HIGH)
    _send(c2, 110.0, InputKind.WAKE_LOW)
    _send(c2, 300.0, InputKind.ACC_ON)
    _send(c2, 600.0, InputKind.IGN_HIGH)
    c2.advance(619.9)
    before = c2.state.value
    c2.advance(620.0)
    after = c2.state.value
    _add(
        checks,
        "p_ign_debounce_20ms",
        "protocol",
        "IGN 20 ms 디바운스 — 619.9 ms ACC 유지, 620.0 ms IGN",
        "ACC->IGN",
        f"{before}->{after}",
        before == "ACC" and after == "IGN",
    )
    _add(
        checks,
        "p_ign_debounce_no_detection",
        "protocol",
        "디바운스된 단일 IGN 엣지는 탐지 0",
        0,
        len(c2.detections),
        len(c2.detections) == 0,
    )

    # IGN 바운스(정상 디바운스: 전이 1회)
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
    ign_flips = [p for p in _path(c) if p in ("ACC->IGN", "IGN->ACC")]
    _add(
        checks,
        "p_ign_bounce_normal_single_transition",
        "protocol",
        "정상 디바운스는 5엣지 바운스에도 ACC->IGN 전이 1회 · 탐지 0",
        "1/0",
        f"{len(ign_flips)}/{len(c.detections)}",
        ign_flips == ["ACC->IGN"] and len(c.detections) == 0,
    )

    # IGN 바운스(디바운스 결함 → 채터 탐지·동결)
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
    _add(
        checks,
        "p_ign_chatter_detected_once",
        "protocol",
        "디바운스 결함: 4 ms 두 번째 전이에서 ign_chatter 1회",
        ["ign_chatter"],
        _codes(c),
        _codes(c) == ["ign_chatter"] and c.chatter_bursts == 1,
    )
    _add(
        checks,
        "p_ign_chatter_hold_normalized",
        "protocol",
        "채터 동결 뒤 정착 레벨로 정규화 — 최종 IGN · 전이 1회 · 정착 1회",
        "IGN/1/1",
        f"{c.state.value}/{c.ign_flips}/{c.ign_hold_settles}",
        c.state is PowerState.IGN
        and c.ign_flips == 1
        and c.ign_hold_settles == 1,
    )
    det_chatter = next(d for d in c.detections if d.code == "ign_chatter")
    _add(
        checks,
        "p_ign_chatter_time_804",
        "protocol",
        "ign_chatter 탐지 시각 804.0 ms (결함 시작 800 ms + 4 ms)",
        804.0,
        det_chatter.t,
        det_chatter.t == 804.0,
    )

    # 전체 키 사이클
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 5000.0, InputKind.IGN_LOW)
    _send(c, 5500.0, InputKind.ACC_OFF)
    _send(c, 5600.0, InputKind.SHUTDOWN_REQ)
    c.advance(5650.0)
    mid = c.state.value
    _send(c, 5680.0, InputKind.NM_ACK)
    _send(c, 5680.0, InputKind.FLUSH_DONE)
    c.advance(5900.0)
    expected_path = [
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
    _add(
        checks,
        "p_full_key_cycle_path",
        "protocol",
        "전체 키 사이클 9전이 경로",
        expected_path,
        _path(c),
        _path(c) == expected_path,
    )
    _add(
        checks,
        "p_full_key_cycle_shutdown_waits_flush",
        "protocol",
        "SHUTDOWN 뒤 플러시·NM Ack 전에는 SLEEP 아님(5650 ms SHUTDOWN)",
        "SHUTDOWN",
        mid,
        mid == "SHUTDOWN",
    )
    _add(
        checks,
        "p_full_key_cycle_no_detection",
        "protocol",
        "정상 전체 사이클 탐지 0 · 더티 아님",
        0,
        len(c.detections),
        len(c.detections) == 0 and not c.dirty_shadow,
    )

    # 플러시·NM Ack 둘 다 있어야 SLEEP
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 580.0, InputKind.FLUSH_DONE)
    st_after_flush = c.state.value
    _send(c, 590.0, InputKind.NM_ACK)
    _add(
        checks,
        "p_sleep_needs_both_flush_and_nm_ack",
        "protocol",
        "FLUSH_DONE 만으로는 SLEEP 아님(SHUTDOWN), NM_ACK 뒤 SLEEP",
        "SHUTDOWN->SLEEP",
        f"{st_after_flush}->{c.state.value}",
        st_after_flush == "SHUTDOWN" and c.state is PowerState.SLEEP,
    )

    # SHUTDOWN 배수 지연(플러시 걸림)
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 515.0, InputKind.NM_ACK)
    c.advance(999.9)
    before = c.state.value
    c.advance(1000.0)
    _add(
        checks,
        "p_drain_timeout_at_500ms",
        "protocol",
        "SHUTDOWN 500 ms 경과(플러시 걸림) → shutdown_drain_timeout · 강제 SLEEP",
        "SHUTDOWN->SLEEP/drain",
        f"{before}->{c.state.value}/{_codes(c)}",
        before == "SHUTDOWN"
        and c.state is PowerState.SLEEP
        and _codes(c) == ["shutdown_drain_timeout"]
        and c.drain_forced_sleeps == 1,
    )

    # NM Ack 타임아웃 → 중단·재시도
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 580.0, InputKind.FLUSH_DONE)
    c.advance(599.9)
    before = c.state.value
    c.advance(600.0)
    det = _codes(c)
    st_abort = c.state.value
    c.advance(749.9)
    st_before_retry = c.state.value
    c.advance(750.0)
    st_recheck = c.state.value
    _send(c, 750.0, InputKind.NM_ACK)
    _add(
        checks,
        "p_nm_timeout_abort_to_off",
        "protocol",
        "NM Ack 100 ms 타임아웃 → nm_sleep_ack_timeout · SHUTDOWN->OFF 중단",
        "SHUTDOWN->OFF",
        f"{before}->{st_abort}",
        before == "SHUTDOWN"
        and st_abort == "OFF"
        and det == ["nm_sleep_ack_timeout"],
    )
    _add(
        checks,
        "p_nm_retry_backoff_150ms",
        "protocol",
        "NM 재시도 150 ms 뒤(749.9 ms OFF, 750.0 ms SHUTDOWN) 재진입 · 재시도 1회",
        "OFF->SHUTDOWN/1",
        f"{st_before_retry}->{st_recheck}/{c.nm_retry_count}",
        st_before_retry == "OFF"
        and st_recheck == "SHUTDOWN"
        and c.nm_retry_count == 1,
    )
    _add(
        checks,
        "p_nm_retry_completes_sleep",
        "protocol",
        "두 번째 NM Ack(750 ms) → SLEEP · 시도 2회",
        "SLEEP/2",
        f"{c.state.value}/{c.nm_attempts}",
        c.state is PowerState.SLEEP and c.nm_attempts == 2,
    )

    # ACC 키프얼라이브 타임아웃(정상) vs 우회(감독)
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    c.advance(30_299.9)
    before = c.state.value
    c.advance(30_300.0)
    tail = _path(c)[-2:]
    _add(
        checks,
        "p_keepalive_timeout_30300",
        "protocol",
        "정상 ACC 키프얼라이브 30,300 ms → ACC->OFF->SHUTDOWN · 탐지 0",
        "ACC->SHUTDOWN/[ACC->OFF, OFF->SHUTDOWN]/0",
        f"{before}->{c.state.value}/{tail}/{len(c.detections)}",
        before == "ACC"
        and c.state is PowerState.SHUTDOWN
        and tail == ["ACC->OFF", "OFF->SHUTDOWN"]
        and len(c.detections) == 0,
    )
    _send(c, 30_380.0, InputKind.NM_ACK)
    _send(c, 30_380.0, InputKind.FLUSH_DONE)
    _add(
        checks,
        "p_keepalive_timeout_reaches_sleep",
        "protocol",
        "정상 키프얼라이브 종료가 플러시(80 ms)·NM Ack 를 거쳐 30,380 ms SLEEP",
        "SLEEP",
        f"{c.state.value}/{not c.dirty_shadow}",
        c.state is PowerState.SLEEP and not c.dirty_shadow and len(c.detections) == 0,
    )

    c = PowerController(faults=frozenset({"acc_keepalive_timeout_bypass"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    c.advance(30_799.9)
    before = c.state.value
    c.advance(30_800.0)
    _add(
        checks,
        "p_keepalive_bypass_supervisor",
        "protocol",
        "타이머 우회: 30,300 ms ACC 유지, 30,800 ms 감독 탐지·종료 경로",
        "ACC->SHUTDOWN/acc_keepalive_bypass",
        f"{before}->{c.state.value}/{_codes(c)}",
        before == "ACC"
        and c.state is PowerState.SHUTDOWN
        and _codes(c) == ["acc_keepalive_bypass"],
    )
    _send(c, 30_815.0, InputKind.NM_ACK)
    _send(c, 30_880.0, InputKind.FLUSH_DONE)
    _add(
        checks,
        "p_keepalive_bypass_recovers_sleep",
        "protocol",
        "키프얼라이브 우회 복구 — 플러시 깨끗한 SLEEP",
        "SLEEP/clean",
        f"{c.state.value}/{not c.dirty_shadow}",
        c.state is PowerState.SLEEP and not c.dirty_shadow,
    )

    # 크랭크 브라운아웃
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    _send(c, 800.0, InputKind.CRANK_REQ)
    _send(c, 850.0, InputKind.VOLTAGE, 7.8)
    one = (c.state.value, len(c.detections))
    _send(c, 855.0, InputKind.VOLTAGE, 7.8)
    _add(
        checks,
        "p_brownout_needs_two_samples",
        "protocol",
        "저전압 1표본은 아직 탐지 없음(CRANK), 2표본째에 crank_brownout · IGN 복귀",
        "CRANK/no det -> IGN/crank_brownout",
        f"{one} -> {c.state.value}/{_codes(c)}",
        one == ("CRANK", 0)
        and c.state is PowerState.IGN
        and _codes(c) == ["crank_brownout"],
    )
    _send(c, 880.0, InputKind.VOLTAGE, 12.6)
    c.advance(1354.9)
    before_retry = c.state.value
    _send(c, 1355.0, InputKind.VOLTAGE, 10.6)
    _add(
        checks,
        "p_brownout_retry_after_500ms",
        "protocol",
        "중단(855 ms)+500 ms 쿨다운(1,354.9 ms IGN, 1,355 ms) 재시도 CRANK · 시도 2회",
        "IGN->CRANK/2",
        f"{before_retry}->{c.state.value}/{c.crank_attempts}",
        before_retry == "IGN"
        and c.state is PowerState.CRANK
        and c.crank_attempts == 2
        and c.crank_retry_count == 1,
    )
    _send(c, 1755.0, InputKind.ENGINE_STARTED)
    _add(
        checks,
        "p_brownout_retry_reaches_run",
        "protocol",
        "재시도 크랭크 뒤 ENGINE_STARTED → RUN",
        "RUN",
        c.state.value,
        c.state is PowerState.RUN,
    )

    # 크랭크 타임아웃
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 600.0, InputKind.IGN_HIGH)
    _send(c, 800.0, InputKind.CRANK_REQ)
    c.advance(2299.9)
    before = c.state.value
    c.advance(2300.0)
    _add(
        checks,
        "p_crank_timeout_1500ms",
        "protocol",
        "CRANK 1,500 ms 시동 실패 → crank_timeout · IGN 복귀",
        "CRANK->IGN/crank_timeout",
        f"{before}->{c.state.value}/{_codes(c)}",
        before == "CRANK"
        and c.state is PowerState.IGN
        and _codes(c) == ["crank_timeout"],
    )

    # 전이 검증: RUN→SLEEP 직접 요청
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 3000.0, InputKind.DIRECT_SLEEP_REQ)
    ill = next((d for d in c.detections if d.code == "illegal_transition"), None)
    _add(
        checks,
        "p_illegal_run_to_sleep_rejected",
        "protocol",
        "RUN→SLEEP 직접 요청 거부(illegal_transition, 상세 RUN->SLEEP)",
        "illegal_transition/RUN->SLEEP",
        f"{ill.code if ill else None}/{ill.detail if ill else None}",
        ill is not None and ill.detail == "RUN->SLEEP" and c.rejected_illegal == 1,
    )
    _send(c, 3015.0, InputKind.NM_ACK)
    _send(c, 3080.0, InputKind.FLUSH_DONE)
    c.advance(3200.0)
    _add(
        checks,
        "p_illegal_recovery_orderly_path",
        "protocol",
        "거부 뒤 순서 있는 경로 RUN→ACC→OFF→SHUTDOWN→SLEEP · 플러시 깨끗",
        "RUN->ACC/RUN->ACC tail",
        _path(c)[-4:],
        _path(c)[-4:]
        == ["RUN->ACC", "ACC->OFF", "OFF->SHUTDOWN", "SHUTDOWN->SLEEP"]
        and not c.dirty_shadow
        and c.state is PowerState.SLEEP,
    )
    c2 = PowerController()
    _send(c2, 100.0, InputKind.WAKE_HIGH)
    _send(c2, 110.0, InputKind.WAKE_LOW)
    _send(c2, 300.0, InputKind.ACC_ON)
    _send(c2, 400.0, InputKind.DIRECT_SLEEP_REQ)
    _send(c2, 415.0, InputKind.NM_ACK)
    _send(c2, 480.0, InputKind.FLUSH_DONE)
    c2.advance(600.0)
    _add(
        checks,
        "p_illegal_acc_to_sleep_rejected",
        "protocol",
        "ACC→SLEEP 직접 요청도 거부 → ACC->OFF->SHUTDOWN->SLEEP 복구",
        "illegal_transition/SLEEP",
        f"{_codes(c2)}/{c2.state.value}",
        _codes(c2) == ["illegal_transition"]
        and c2.state is PowerState.SLEEP
        and not c2.dirty_shadow,
    )
    c3 = PowerController()
    _send(c3, 100.0, InputKind.WAKE_HIGH)
    _send(c3, 110.0, InputKind.WAKE_LOW)
    _send(c3, 300.0, InputKind.ACC_ON)
    _send(c3, 400.0, InputKind.SHUTDOWN_REQ)
    _send(c3, 401.0, InputKind.DIRECT_SLEEP_REQ)
    _add(
        checks,
        "p_direct_sleep_while_shutdown_not_ready",
        "protocol",
        "SHUTDOWN 준비(플러시·Ack) 전 SLEEP 요청 거부",
        "illegal_transition/SHUTDOWN",
        f"{_codes(c3)}/{c3.state.value}",
        _codes(c3) == ["illegal_transition"] and c3.state is PowerState.SHUTDOWN,
    )

    # 웨이크업-슬립 경합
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
    _add(
        checks,
        "p_wake_sleep_race_replayed",
        "protocol",
        "SLEEP 확정 1 ms 전 웨이크(결함) → wakeup_sleep_race · SLEEP->OFF 되살림",
        "wakeup_sleep_race/OFF",
        f"{_codes(c)}/{c.state.value}",
        _codes(c) == ["wakeup_sleep_race"]
        and c.state is PowerState.OFF
        and c.wake_race_replays == 1,
    )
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
    _add(
        checks,
        "p_wake_sleep_race_control_no_detection",
        "protocol",
        "정상 대조: 같은 타이밍 웨이크가 디바운스 뒤(684 ms) SLEEP->OFF · 탐지 0",
        "OFF/0 detections",
        f"{c.state.value}/{len(c.detections)}",
        c.state is PowerState.OFF and len(c.detections) == 0,
    )
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 400.0, InputKind.ACC_OFF)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 510.0, InputKind.WAKE_HIGH)
    c.advance(520.0)
    _add(
        checks,
        "p_wake_during_shutdown_aborts",
        "protocol",
        "SHUTDOWN 초기(준비 전) 웨이크 → 웨이크 종료 경로로 OFF 복귀 · 탐지 0",
        "OFF/0 detections",
        f"{c.state.value}/{len(c.detections)}",
        c.state is PowerState.OFF and len(c.detections) == 0,
    )

    # 중복 웨이크
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 110.0, InputKind.WAKE_HIGH)
    _send(c, 125.0, InputKind.WAKE_LOW)
    _add(
        checks,
        "p_double_wakeup_normal_latch",
        "protocol",
        "정상 래치: 10 ms 간격 웨이크 두 번 → 초기화 1회 · 탐지 0",
        "1/0",
        f"{c.wake_inits}/{len(c.detections)}",
        c.wake_inits == 1 and len(c.detections) == 0,
    )
    c = PowerController(faults=frozenset({"double_wakeup_reentry"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 110.0, InputKind.WAKE_HIGH)
    _send(c, 125.0, InputKind.WAKE_LOW)
    _add(
        checks,
        "p_double_wakeup_fault_detected",
        "protocol",
        "결함: 두 번째 웨이크에서 duplicate_wakeup · 재진입 차단(초기화 1회)",
        "duplicate_wakeup/1",
        f"{_codes(c)}/{c.wake_inits}",
        _codes(c) == ["duplicate_wakeup"] and c.wake_inits == 1,
    )
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 108.0, InputKind.WAKE_LOW)
    _send(c, 160.0, InputKind.WAKE_HIGH)
    _send(c, 170.0, InputKind.WAKE_LOW)
    _add(
        checks,
        "p_wake_latch_expires_after_50ms",
        "protocol",
        "래치 50 ms 경과 뒤 웨이크(60 ms)는 새 초기화 2회 · 탐지 0",
        "2/0",
        f"{c.wake_inits}/{len(c.detections)}",
        c.wake_inits == 2 and len(c.detections) == 0,
    )

    # 후진·주행 중 종료 보류
    c = PowerController()
    _drive_to_run(c)
    _send(c, 1500.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 2000.0, InputKind.GEAR_SPEED, 12.0, "R")
    _send(c, 2000.0, InputKind.SHUTDOWN_REQ)
    _add(
        checks,
        "p_unsafe_shutdown_deferred",
        "protocol",
        "후진·12 km/h 종료 요청 → unsafe_shutdown_deferred · RUN 유지",
        "unsafe_shutdown_deferred/RUN",
        f"{_codes(c)}/{c.state.value}",
        _codes(c) == ["unsafe_shutdown_deferred"]
        and c.state is PowerState.RUN
        and c.deferred_shutdown,
    )
    c.advance(2199.0)
    still_run = c.state.value
    _send(c, 2200.0, InputKind.GEAR_SPEED, 0.0, "P")
    _send(c, 2215.0, InputKind.NM_ACK)
    _send(c, 2280.0, InputKind.FLUSH_DONE)
    c.advance(2500.0)
    _add(
        checks,
        "p_unsafe_shutdown_resumes_after_safe",
        "protocol",
        "정차·P 전환(2200 ms)까지 RUN 유지, 뒤 순서 종료 → SLEEP",
        "RUN->SLEEP",
        f"{still_run}->{c.state.value}",
        still_run == "RUN"
        and c.state is PowerState.SLEEP
        and not c.dirty_shadow
        and len(c.detections) == 1,
    )
    c2 = PowerController()
    _drive_to_run(c2)
    _send(c2, 1500.0, InputKind.GEAR_SPEED, 0.0, "R")
    _send(c2, 2000.0, InputKind.SHUTDOWN_REQ)
    _add(
        checks,
        "p_gear_r_speed_zero_not_safe",
        "protocol",
        "후진 기어(R)·0 km/h 도 안전 아님 → 보류",
        "RUN/deferred",
        f"{c2.state.value}/{c2.deferred_shutdown}",
        c2.state is PowerState.RUN and c2.deferred_shutdown,
    )
    c3 = PowerController()
    _drive_to_run(c3)
    _send(c3, 1500.0, InputKind.GEAR_SPEED, 40.0, "D")
    _send(c3, 2000.0, InputKind.IGN_LOW)
    c3.advance(2100.0)
    deferred_ign = (c3.state.value, c3.deferred_ign_off)
    _send(c3, 2200.0, InputKind.GEAR_SPEED, 0.0, "P")
    c3.advance(2300.0)
    _add(
        checks,
        "p_ign_off_deferred_while_moving",
        "protocol",
        "주행 중 IGN_LOW → 보류(RUN 유지), 정차·P 뒤 ACC",
        "RUN/True -> ACC",
        f"{deferred_ign} -> {c3.state.value}",
        deferred_ign == ("RUN", True)
        and c3.state is PowerState.ACC
        and len(c3.detections) == 0,
    )
    c4 = PowerController()
    _drive_to_run(c4)
    _send(c4, 1500.0, InputKind.GEAR_SPEED, 0.0, "N")
    _send(c4, 2000.0, InputKind.SHUTDOWN_REQ)
    _add(
        checks,
        "p_gear_n_speed_zero_safe",
        "protocol",
        "N 기어·정차도 안전 조건 충족 → 보류 없이 종료 경로(SHUTDOWN)",
        "SHUTDOWN/False",
        f"{c4.state.value}/{c4.deferred_shutdown}",
        c4.state is PowerState.SHUTDOWN
        and not c4.deferred_shutdown
        and len(c4.detections) == 0,
    )

    # 와치독 리셋
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "OFF")
    c.advance(3020.0)
    _add(
        checks,
        "p_watchdog_restore_off_ok",
        "protocol",
        "리셋 뒤 OFF 복원은 정상 · 탐지 0 · OFF",
        "OFF/0 detections",
        f"{c.state.value}/{len(c.detections)}",
        c.state is PowerState.OFF and len(c.detections) == 0,
    )
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "RUN")
    c.advance(3019.9)
    before_state = c.state.value
    before_det = len(c.detections)
    c.advance(3020.0)
    safe_tr = [t for t in c.transitions if t.kind == "reset_safe"]
    _add(
        checks,
        "p_watchdog_wrong_mode_restore",
        "protocol",
        "리셋 뒤 RUN 복원 → 부팅 검사 20 ms 에서 wrong_mode_restore · OFF 강제",
        "RUN/no det -> OFF/wrong_mode_restore",
        f"{before_state}/{before_det} -> {c.state.value}/{_codes(c)}",
        before_state == "RUN"
        and before_det == 0
        and c.state is PowerState.OFF
        and _codes(c) == ["wrong_mode_restore"]
        and len(safe_tr) == 1
        and safe_tr[0].old is PowerState.RUN
        and safe_tr[0].new is PowerState.OFF,
    )
    c = PowerController()
    _drive_to_run(c)
    _send(c, 3000.0, InputKind.WATCHDOG_RESET, 0.0, "ACC")
    c.advance(3020.0)
    _add(
        checks,
        "p_watchdog_restore_acc_also_wrong",
        "protocol",
        "리셋 뒤 ACC 복원도 잘못된 모드 → OFF 안전 복원",
        "wrong_mode_restore/OFF",
        f"{_codes(c)}/{c.state.value}",
        _codes(c) == ["wrong_mode_restore"] and c.state is PowerState.OFF,
    )

    # NVM 플러시 누락
    c = PowerController(faults=frozenset({"nvm_flush_skipped_on_sleep"}))
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.ACC_OFF)
    _send(c, 600.0, InputKind.SHUTDOWN_REQ)
    _send(c, 615.0, InputKind.NM_ACK)
    _add(
        checks,
        "p_flush_skipped_detected_on_sleep_entry",
        "protocol",
        "플러시 생략(완료 거짓 보고) SLEEP 진입 → nvm_flush_missing · OFF 로 깨움",
        "nvm_flush_missing/OFF",
        f"{_codes(c)}/{c.state.value}",
        _codes(c) == ["nvm_flush_missing"]
        and c.state is PowerState.OFF
        and c.flush_recoveries == 1,
    )
    _add(
        checks,
        "p_flush_skipped_recovery_requests_flush",
        "protocol",
        "복구가 실제 START_FLUSH 요청을 냄(NM 은 1회)",
        "START_FLUSH/1",
        f"{c.actions[-1].kind.value}/{c.nm_attempts}",
        c.actions[-1].kind.value == "START_FLUSH" and c.nm_attempts == 1,
    )
    _send(c, 695.0, InputKind.FLUSH_DONE)
    _send(c, 710.0, InputKind.NM_ACK)
    c.advance(720.0)
    _add(
        checks,
        "p_flush_skipped_recovery_sleep_clean",
        "protocol",
        "FLUSH_DONE 뒤 재진입 → 더티 아닌 SLEEP · 시도 2회 · 추가 탐지 없음",
        "SLEEP/clean/2",
        f"{c.state.value}/{not c.dirty_shadow}/{c.nm_attempts}/{len(c.detections)}",
        c.state is PowerState.SLEEP
        and not c.dirty_shadow
        and c.nm_attempts == 2
        and len(c.detections) == 1,
    )

    # 전압 감독
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.CAN_VOLTAGE, 10.9)
    _send(c, 2000.0, InputKind.VOLTAGE, 10.9)
    _add(
        checks,
        "p_run_voltage_out_of_range",
        "protocol",
        "RUN 중 10.9 V(<11.5 V) → run_voltage_out_of_range",
        ["run_voltage_out_of_range"],
        _codes(c),
        _codes(c) == ["run_voltage_out_of_range"],
    )
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.VOLTAGE, 14.8)
    _add(
        checks,
        "p_voltage_sensor_mismatch_over_tolerance",
        "protocol",
        "ADC 14.8 V vs CAN 14.2 V(차 0.6 V > 0.5 V) → voltage_sensor_mismatch",
        ["voltage_sensor_mismatch"],
        _codes(c),
        _codes(c) == ["voltage_sensor_mismatch"],
    )
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.VOLTAGE, 14.6)
    _add(
        checks,
        "p_voltage_sensor_bias_within_tolerance",
        "protocol",
        "ADC 14.6 V vs CAN 14.2 V(차 0.4 V ≤ 0.5 V) → 탐지 없음(의도된 한계)",
        0,
        len(c.detections),
        len(c.detections) == 0,
    )
    c = PowerController()
    _drive_to_run(c)
    _send(c, 2000.0, InputKind.CAN_VOLTAGE, 11.5)
    _send(c, 2000.0, InputKind.VOLTAGE, 11.5)
    _send(c, 2001.0, InputKind.CAN_VOLTAGE, 15.0)
    _send(c, 2001.0, InputKind.VOLTAGE, 15.0)
    _add(
        checks,
        "p_run_voltage_bounds_inclusive",
        "protocol",
        "RUN 전압 경계 11.5 V·15.0 V 는 정상",
        0,
        len(c.detections),
        len(c.detections) == 0,
    )

    # 직선 경로(ACC→SHUTDOWN 는 ACC→OFF→SHUTDOWN 로)
    c = PowerController()
    _send(c, 100.0, InputKind.WAKE_HIGH)
    _send(c, 110.0, InputKind.WAKE_LOW)
    _send(c, 300.0, InputKind.ACC_ON)
    _send(c, 500.0, InputKind.SHUTDOWN_REQ)
    _send(c, 515.0, InputKind.NM_ACK)
    _send(c, 580.0, InputKind.FLUSH_DONE)
    c.advance(600.0)
    _add(
        checks,
        "p_shutdown_from_acc_orderly",
        "protocol",
        "ACC 종료 요청 → ACC->OFF->SHUTDOWN->SLEEP",
        ["ACC->OFF", "OFF->SHUTDOWN", "SHUTDOWN->SLEEP"],
        _path(c)[-3:],
        _path(c)[-3:] == ["ACC->OFF", "OFF->SHUTDOWN", "SHUTDOWN->SLEEP"],
    )


# ── 정상·퍼징 검사 ──────────────────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run.get("normal", {})
    fuzz = run.get("fuzz", {})
    storm = run.get("storm", {})
    _add(
        checks,
        "normal_trials_600",
        "normal",
        "정상 시퀀스 3갈래 × 200회 = 600회",
        600,
        normal.get("trials"),
        normal.get("trials") == 600,
    )
    _add(
        checks,
        "normal_false_alarms_0",
        "normal",
        "정상 오탐 0/600",
        "0/600",
        f"{normal.get('false_alarms')}/{normal.get('trials')}",
        normal.get("false_alarms") == 0,
    )
    _add(
        checks,
        "normal_rate_0",
        "normal",
        "정상 오탐률 0.0 %",
        0.0,
        normal.get("false_positive_rate_pct"),
        normal.get("false_positive_rate_pct") == 0.0,
    )
    _add(
        checks,
        "normal_wilson_06362",
        "normal",
        "Wilson 95 % 상한 0.6362 %",
        0.6362,
        normal.get("wilson95_upper_pct"),
        normal.get("wilson95_upper_pct") == 0.6362,
    )
    suites = normal.get("suites", {})
    _add(
        checks,
        "normal_suites_3",
        "normal",
        "정상 갈래 3개",
        list(M.NORMAL_SUITES),
        list(suites),
        list(suites) == list(M.NORMAL_SUITES),
    )
    for suite in M.NORMAL_SUITES:
        row = suites.get(suite, {})
        _add(
            checks,
            f"normal_{suite}_clean",
            "normal",
            f"{suite}: 오탐 0 · 최종 SLEEP 200 · 불변식 위반 0",
            "0/200 SLEEP/0",
            f"{row.get('false_alarms')}/{row.get('final_state_counts')}/{row.get('invariant_violations')}",
            row.get("false_alarms") == 0
            and row.get("final_state_counts") == {"SLEEP": 200}
            and row.get("invariant_violations") == 0,
        )
    expected_median = {
        "normal_full_power_cycle": 9.0,
        "normal_wakeup_acc_timeout_sleep": 5.0,
        "normal_short_acc_shutdown": 5.0,
    }
    for suite, want in expected_median.items():
        got = suites.get(suite, {}).get("transitions", {}).get("median")
        _add(
            checks,
            f"normal_{suite}_transitions_median",
            "normal",
            f"{suite}: 전이 수 중앙 {want:g}",
            want,
            got,
            got == want,
        )
    _add(
        checks,
        "normal_invariant_violations_0",
        "normal",
        "정상 600회 불변식 위반 0 · 플러시 깨끗한 SLEEP 600",
        "0/600",
        f"{normal.get('invariant_violations')}/{normal.get('flush_clean')}",
        normal.get("invariant_violations") == 0 and normal.get("flush_clean") == 600,
    )
    _add(
        checks,
        "normal_sleep_entries_600",
        "normal",
        "정상 600회 모두 SLEEP 복귀",
        600,
        normal.get("sleep_entries"),
        normal.get("sleep_entries") == 600,
    )

    _add(
        checks,
        "fuzz_runs_200",
        "normal",
        "닫힌 루프 랜덤 퍼징 200회",
        200,
        fuzz.get("runs"),
        fuzz.get("runs") == 200,
    )
    _add(
        checks,
        "fuzz_false_alarms_0",
        "normal",
        "퍼징 오탐 0/200 (탐지 0건)",
        "0/200 / 0 detections",
        f"{fuzz.get('false_alarms')}/{fuzz.get('runs')} / "
        f"{fuzz.get('detections_total')}",
        fuzz.get("false_alarms") == 0 and fuzz.get("detections_total") == 0,
    )
    _add(
        checks,
        "fuzz_rate_0",
        "normal",
        "퍼징 오탐률 0.0 % · Wilson 95 % 상한 1.8846 %",
        "0.0 / 1.8846",
        f"{fuzz.get('false_positive_rate_pct')} / {fuzz.get('wilson95_upper_pct')}",
        fuzz.get("false_positive_rate_pct") == 0.0
        and fuzz.get("wilson95_upper_pct") == 1.8846,
    )
    _add(
        checks,
        "fuzz_invariant_violations_0",
        "normal",
        "퍼징 200회 불변식 위반 0",
        0,
        fuzz.get("invariant_violations"),
        fuzz.get("invariant_violations") == 0,
    )
    _add(
        checks,
        "fuzz_state_coverage_7",
        "normal",
        "퍼징이 상태 7개 모두 방문",
        list(F.STATE_ORDER),
        fuzz.get("states_covered"),
        fuzz.get("state_coverage") == 7
        and set(fuzz.get("states_covered", [])) == set(F.STATE_ORDER),
    )
    tp = fuzz.get("transitions_per_run", {})
    _add(
        checks,
        "fuzz_transitions_volume",
        "normal",
        "퍼징 전이 총계 ≥ 3,000 · 회당 중앙 ≥ 15",
        "≥3000 / ≥15",
        f"{fuzz.get('transitions_total')} / {tp.get('median')}",
        int(fuzz.get("transitions_total", 0)) >= 3000
        and float(tp.get("median", 0)) >= 15,
    )
    _add(
        checks,
        "fuzz_actions_events_volume",
        "normal",
        "퍼징 조작 ≥ 3,000 · 이벤트 ≥ 5,000",
        "≥3000 / ≥5000",
        f"{fuzz.get('actions_total')} / {fuzz.get('events_total')}",
        int(fuzz.get("actions_total", 0)) >= 3000
        and int(fuzz.get("events_total", 0)) >= 5000,
    )

    _add(
        checks,
        "storm_runs_200",
        "normal",
        "임의 신호 폭풍 200회",
        200,
        storm.get("runs"),
        storm.get("runs") == 200,
    )
    _add(
        checks,
        "storm_illegal_edges_0",
        "normal",
        "폭풍 속에서도 허용 전이 밖 전이 수락 0",
        0,
        storm.get("illegal_edges"),
        storm.get("illegal_edges") == 0,
    )
    _add(
        checks,
        "storm_unsafe_run_off_0",
        "normal",
        "안전 조건 없는 RUN→ACC 이탈 0",
        0,
        storm.get("unsafe_run_off"),
        storm.get("unsafe_run_off") == 0,
    )
    _add(
        checks,
        "storm_dirty_sleep_0",
        "normal",
        "플러시 누락 SLEEP 0",
        0,
        storm.get("dirty_sleep"),
        storm.get("dirty_sleep") == 0,
    )
    _add(
        checks,
        "storm_invariant_violations_0",
        "normal",
        "폭풍 200회 불변식 위반 0",
        0,
        storm.get("invariant_violations"),
        storm.get("invariant_violations") == 0,
    )
    reasons = storm.get("detection_reasons", {})
    _add(
        checks,
        "storm_detections_expected",
        "normal",
        "폭풍 탐지는 정당 — 총계 > 0, illegal_transition == rejected_illegal",
        ">0 / equal",
        f"{storm.get('detections_total')} / "
        f"{reasons.get('illegal_transition')} vs {storm.get('rejected_illegal')}",
        int(storm.get("detections_total", 0)) > 0
        and reasons.get("illegal_transition") == storm.get("rejected_illegal")
        and int(reasons.get("phantom_wakeup_rejected", 0)) > 0,
    )
    _add(
        checks,
        "storm_volume",
        "normal",
        "폭풍 이벤트 ≥ 8,000 · 전이 ≥ 800",
        "≥8000 / ≥800",
        f"{storm.get('events_total')} / {storm.get('transitions_total')}",
        int(storm.get("events_total", 0)) >= 8000
        and int(storm.get("transitions_total", 0)) >= 800,
    )


# ── 시나리오 검사 ───────────────────────────────────────────────────────────
def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    scenarios = run.get("scenarios", {})
    for key in run.get("scenario_order", []):
        scn = scenarios.get(key, {})
        spec = M.SCENARIO_BY_KEY.get(key)
        contract = SCENARIO_CONTRACT.get(key)
        if spec is None or contract is None:
            _add(
                checks,
                f"scn_{key}_known",
                "scenario",
                f"알 수 없는 시나리오 {key}",
                False,
                True,
                False,
            )
            continue
        trials = scn.get("trials")
        is_limit = spec.detection == "limitation"
        if is_limit:
            _add(
                checks,
                f"scn_{key}_detected_0",
                "scenario",
                f"{key}: 의도된 한계 — 탐지 0/200 (사유 {spec.fault_kind})",
                "0/200",
                f"{scn.get('detected')}/{trials}",
                scn.get("detected") == 0 and trials == 200,
            )
            _add(
                checks,
                f"scn_{key}_reason_none",
                "scenario",
                f"{key}: 탐지 사유 없음(교차검사 0.5 V 허용 이내)",
                {},
                scn.get("reason_counts"),
                scn.get("reason_counts") == {},
            )
            _add(
                checks,
                f"scn_{key}_latency_none",
                "scenario",
                f"{key}: 지연 없음(탐지 없음)",
                None,
                scn.get("latency_ms"),
                scn.get("latency_ms") is None,
            )
        else:
            _add(
                checks,
                f"scn_{key}_detected_200",
                "scenario",
                f"{key}: 탐지 200/200",
                "200/200",
                f"{scn.get('detected')}/{trials}",
                scn.get("detected") == 200 and trials == 200,
            )
            _add(
                checks,
                f"scn_{key}_recovered_200",
                "scenario",
                f"{key}: 안전 복구 200/200",
                "200/200",
                f"{scn.get('recovered')}/{trials}",
                scn.get("recovered") == 200,
            )
            _add(
                checks,
                f"scn_{key}_reason_counts",
                "scenario",
                f"{key}: 탐지 사유 {contract['reason']} 200회",
                {contract["reason"]: 200},
                scn.get("reason_counts"),
                scn.get("reason_counts") == {contract["reason"]: 200},
            )
            lat = scn.get("latency_ms") or {}
            lo, hi = contract["window"]
            _add(
                checks,
                f"scn_{key}_latency_window",
                "scenario",
                f"{key}: 지연 중앙 {contract['median']} ms · 범위 [{lo:g}, {hi:g}]",
                f"{contract['median']} / [{lo:g},{hi:g}]",
                f"{lat.get('median')} / [{lat.get('min')},{lat.get('max')}]",
                lat.get("median") == contract["median"]
                and lat.get("min") is not None
                and lat.get("max") is not None
                and lo <= lat["min"] <= lat["max"] <= hi,
            )
        _add(
            checks,
            f"scn_{key}_final_state",
            "scenario",
            f"{key}: 최종 상태 {contract['final']} 200회",
            {contract["final"]: 200},
            scn.get("final_state_counts"),
            scn.get("final_state_counts") == {contract["final"]: 200},
        )
        _add(
            checks,
            f"scn_{key}_control_clean",
            "scenario",
            f"{key}: 같은 시드 정상 대조 오탐 0/200 · 최종 {contract['final']}",
            f"0/200 {contract['final']}",
            f"{scn.get('control_false_alarms')}/{scn.get('control_trials')} "
            f"{scn.get('control_final_state_counts')}",
            scn.get("control_false_alarms") == 0
            and scn.get("control_trials") == 200
            and scn.get("control_final_state_counts") == {contract["final"]: 200},
        )


# ── 설정·합계 계약 ──────────────────────────────────────────────────────────
def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    cfg = run.get("config", {})
    tot = run.get("totals", {})
    _add(
        checks,
        "contract_schema",
        "contract",
        "schema_version 1 · experiment vehicle_sw/power_state_machine",
        "1/vehicle_sw/power_state_machine",
        f"{run.get('schema_version')}/{run.get('experiment')}",
        run.get("schema_version") == 1
        and run.get("experiment") == "vehicle_sw/power_state_machine",
    )
    _add(
        checks,
        "contract_base_seed",
        "contract",
        "고정 시드 20261230",
        20261230,
        cfg.get("base_seed"),
        cfg.get("base_seed") == 20261230,
    )
    _add(
        checks,
        "contract_trial_counts",
        "contract",
        "normal 200 · fault 200 · fuzz 200 · storm 200",
        "200/200/200/200",
        "/".join(
            str(cfg.get(k))
            for k in ("normal_trials", "fault_trials", "fuzz_runs", "storm_runs")
        ),
        cfg.get("normal_trials") == 200
        and cfg.get("fault_trials") == 200
        and cfg.get("fuzz_runs") == 200
        and cfg.get("storm_runs") == 200,
    )
    _add(
        checks,
        "contract_scenario_order_13",
        "contract",
        "시나리오 13개 순서(결함 12 + 한계 1)",
        [s.key for s in M.SCENARIOS],
        run.get("scenario_order"),
        run.get("scenario_order") == [s.key for s in M.SCENARIOS]
        and len(run.get("scenario_order", [])) == 13,
    )
    _add(
        checks,
        "contract_fault_kinds_13",
        "contract",
        "결함 종류 13가지(탐지 사유 기준)",
        13,
        run.get("fault_kind_count"),
        run.get("fault_kind_count") == 13,
    )
    _add(
        checks,
        "contract_totals_detected",
        "contract",
        "결함 12종 × 200회 = 탐지 2,400/2,400 (100.0 %)",
        "2400/2400 100.0",
        f"{tot.get('detected')}/{tot.get('target_trials')} "
        f"{tot.get('detection_rate_pct')}",
        tot.get("detected") == 2400
        and tot.get("target_trials") == 2400
        and tot.get("detection_rate_pct") == 100.0,
    )
    _add(
        checks,
        "contract_totals_recovered",
        "contract",
        "안전 복구 2,400/2,400 (100.0 %)",
        "2400/2400 100.0",
        f"{tot.get('recovered')}/{tot.get('target_trials')} "
        f"{tot.get('recovery_rate_pct')}",
        tot.get("recovered") == 2400 and tot.get("recovery_rate_pct") == 100.0,
    )
    _add(
        checks,
        "contract_limitation",
        "contract",
        "의도된 한계 1종(sensor_bias_within_band_unseen) 탐지 0/200",
        "0/200",
        f"{tot.get('limitation_detected')}/{tot.get('limitation_trials')}",
        tot.get("limitation_scenarios") == 1
        and tot.get("limitation_keys") == ["sensor_bias_within_band_unseen"]
        and tot.get("limitation_detected") == 0
        and tot.get("limitation_trials") == 200,
    )
    _add(
        checks,
        "contract_control_0_of_2600",
        "contract",
        "같은 시드 정상 대조 오탐 0/2,600",
        "0/2600",
        f"{tot.get('control_false_alarms')}/{tot.get('control_trials')}",
        tot.get("control_false_alarms") == 0 and tot.get("control_trials") == 2600,
    )
    _add(
        checks,
        "contract_normal_fuzz_totals",
        "contract",
        "정상 0/600 · 퍼징 0/200 · 폭풍 200회",
        "0/600 0/200 200",
        f"{tot.get('normal_false_alarms')}/{tot.get('normal_trials')} "
        f"{tot.get('fuzz_false_alarms')}/{tot.get('fuzz_runs')} "
        f"{tot.get('storm_runs')}",
        tot.get("normal_trials") == 600
        and tot.get("normal_false_alarms") == 0
        and tot.get("fuzz_runs") == 200
        and tot.get("fuzz_false_alarms") == 0
        and tot.get("storm_runs") == 200,
    )
    catalog = run.get("signal_catalog", [])
    _add(
        checks,
        "contract_signal_catalog",
        "contract",
        "탐지 사유 카탈로그 15개 · 사유 코드와 일치 · 의미 전부 비어 있지 않음",
        15,
        len(catalog),
        len(catalog) == 15
        and [row["reason"] for row in catalog] == list(F.FAULT_REASONS)
        and all(row["meaning"] for row in catalog),
    )
    _add(
        checks,
        "contract_stdlib_only",
        "contract",
        "표준 라이브러리만 사용(stdlib_only true) · 실행 60초 이내",
        "True / <60 s",
        f"{run.get('environment', {}).get('stdlib_only')} / {run.get('runtime_sec')} s",
        run.get("environment", {}).get("stdlib_only") is True
        and float(run.get("runtime_sec", 999)) < 60.0,
    )
    _add(
        checks,
        "contract_title",
        "contract",
        "제목 차량 SW QA #6",
        "차량 SW QA #6",
        run.get("title"),
        str(run.get("title", "")).startswith("차량 SW QA #6"),
    )


# ── 재현 검사 ───────────────────────────────────────────────────────────────
def _replay_check(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    base_seed = int(run.get("config", {}).get("base_seed", M.BASE_SEED))
    seed = M._trial_seed(base_seed, 4, 0)  # wakeup_sleep_race
    out = M.run_trial("wakeup_sleep_race", seed, inject=True)
    stored = run.get("scenarios", {}).get("wakeup_sleep_race", {})
    _add(
        checks,
        "replay_wakeup_sleep_race",
        "replay",
        "같은 시드 재실행 → 탐지·복구·지연 일치",
        f"True/True/{SCENARIO_CONTRACT['wakeup_sleep_race']['median']}",
        f"{out.detected}/{out.recovered}/{out.latency_ms}",
        out.detected
        and out.recovered
        and out.latency_ms == SCENARIO_CONTRACT["wakeup_sleep_race"]["median"]
        and stored.get("detected") == 200,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_check(checks, run)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #6 — 가상 차량 전원 모드 상태머신 결함 주입 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 탐지 사유 | 최종 상태 | "
        "대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        final = "/".join(f"{k} {v}" for k, v in scn["final_state_counts"].items())
        reasons = ", ".join(f"{k} {v}" for k, v in scn["reason_counts"].items()) or "—"
        lines.append(
            f"| {key} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {reasons} | {final} "
            f"| {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    fuzz = gate["fuzz"]
    storm = gate["storm"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %)"
    )
    lines.append(
        f"- 랜덤 퍼징 200회: 오탐 {fuzz['false_alarms']}/{fuzz['runs']} · 불변식 위반 "
        f"{fuzz['invariant_violations']} · 상태 커버 {fuzz['state_coverage']}/7 · "
        f"전이 {fuzz['transitions_total']}"
    )
    lines.append(
        f"- 신호 폭풍 200회: 허용 밖 전이 {storm['illegal_edges']} · 안전 밖 RUN 이탈 "
        f"{storm['unsafe_run_off']} · 플러시 누락 SLEEP {storm['dirty_sleep']} · "
        f"정당 탐지 {storm['detections_total']}"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="차량 SW QA #6 전원 상태머신 게이트")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS)
    parser.add_argument("--fuzz-runs", type=int, default=M.DEFAULT_FUZZ_RUNS)
    parser.add_argument("--storm-runs", type=int, default=M.DEFAULT_STORM_RUNS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
            fuzz_runs=args.fuzz_runs,
            storm_runs=args.storm_runs,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/power_state_machine",
        "title": "차량 SW QA #6: 가상 차량 전원 모드 상태머신 전이 검증·결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "fuzz": run["fuzz"],
        "storm": run["storm"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
