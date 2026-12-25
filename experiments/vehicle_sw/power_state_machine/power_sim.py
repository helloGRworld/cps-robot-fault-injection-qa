"""차량 SW QA #6 — 가상 차량 전원 모드 상태머신 결함 주입 시뮬레이션.

표준 라이브러리만으로 전원 상태기(`PowerController`)에 가상 환경(엔진 시동 지연,
NVM 플러시 80 ms, NM 슬립 Ack 15 ms, 배터리 전압)을 붙여 돌린다.

    · 정상 전원 사이클 3갈래 × 200회 — 풀 사이클, ACC 키프얼라이브 타임아웃,
      짧은 ACC 종료
    · 고정 시드 랜덤 퍼징 — 닫힌 루프 랜덤 조작 200회(오탐 0) + 임의 신호 폭풍 200회
      (허용 전이 밖 전이 0 · 안전 조건 없는 RUN 이탈 0 · 플러시 누락 SLEEP 0)
    · 결함 12종 × 200회 + 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종
      1. illegal_direct_sleep_from_run       RUN→SLEEP 직접 전이 요청 거부·순서 종료
      2. crank_low_voltage_brownout          CRANK 중 9.0 V 미만 2표본 → 중단·재시도
      3. wakeup_sleep_race                   SLEEP 확정 1 ms 전 웨이크 경합 → 되살림
      4. stuck_in_shutdown_drain             플러시 걸림 500 ms → 강제 SLEEP
      5. missing_ign_debounce                4 ms 바운스 5엣지 → 채터 동결·정규화
      6. acc_keepalive_timeout_bypass        키프얼라이브 우회 → 30.5 s 감독 강제 종료
      7. double_wakeup_reentry               10 ms 간격 중복 웨이크 → 재진입 차단
      8. can_nm_sleep_without_ack            NM 슬립 Ack 유실 → 100 ms 타임아웃·재시도
      9. watchdog_reset_wrong_mode           리셋 뒤 RUN 복원 → 부팅 검사가 OFF 복원
     10. phantom_wakeup_glitch               1.5 ms 웨이크 글리치 → 상태 유지
     11. reverse_gear_shutdown_unsafe        후진·12 km/h 종료 요청 → 정차까지 보류
     12. nvm_flush_skipped_on_sleep          플러시 생략 SLEEP → 깨워 실제 플러시
    · 의도된 한계 1종 — sensor_bias_within_band_unseen(전압 센서 +0.4 V 편향)

실제 차량·BCM/ECU·AUTOSAR EcuM/BswM 스택 실측이 아니며 적합성 인증도 아니다.
가상 시계 상수(ms)와 환경 지연은 합성 값이다.

    python3 experiments/vehicle_sw/power_state_machine/power_sim.py \\
        --json reports/vehicle-sw-power06/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import heapq
import json
import math
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.power_state_machine import power_fsm as F
from experiments.vehicle_sw.power_state_machine.power_fsm import (
    ACC_KEEPALIVE_MS,
    ACC_SUPERVISOR_MARGIN_MS,
    BOOT_CHECK_MS,
    CRANK_BROWNOUT_SAMPLES,
    CRANK_BROWNOUT_V,
    CRANK_MAX_MS,
    CRANK_MAX_RETRIES,
    CRANK_RETRY_COOLDOWN_MS,
    CRANK_RETRY_RECHECK_MS,
    CRANK_RETRY_V,
    IGN_DEBOUNCE_MS,
    NM_RETRY_BACKOFF_MS,
    NM_SLEEP_ACK_TIMEOUT_MS,
    RUN_VOLT_MAX,
    RUN_VOLT_MIN,
    SAFE_GEARS,
    SHUTDOWN_TIMEOUT_MS,
    VOLT_SENSOR_TOLERANCE_V,
    WAKE_DEBOUNCE_MS,
    WAKE_LATCH_MS,
    Action,
    ActionKind,
    InputEvent,
    InputKind,
    PowerController,
    PowerState,
    SplitMix64,
    Transition,
    median,
    wilson_upper_pct,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261230
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200
DEFAULT_FUZZ_RUNS = 200
DEFAULT_STORM_RUNS = 200

# 합성 환경 지연(ms)·전압(V)
NVM_FLUSH_DELAY_MS = 80.0
NM_ACK_DELAY_MS = 15.0
ENGINE_START_DELAY_MS = 400.0
NORMAL_CRANK_DIP_V = 10.6
RUN_VOLTAGE_V = 14.2
REST_VOLTAGE_V = 12.6
BROWNOUT_V = 7.8
SENSOR_BIAS_V = 0.4
GLITCH_PULSE_MS = 1.5
IGN_BOUNCE_GAP_MS = 4.0

NORMAL_SUITES: tuple[str, ...] = (
    "normal_full_power_cycle",
    "normal_wakeup_acc_timeout_sleep",
    "normal_short_acc_shutdown",
)

STORM_MODES: tuple[str, ...] = ("OFF", "RUN", "ACC", "IGN", "SHUTDOWN")


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 하나의 계약."""

    key: str
    fault_kind: str
    description: str
    controller_fault: str | None
    sim_fault: str | None
    detection: str  # "detected" | "limitation"
    expected_reason: str | None
    latency_window_ms: tuple[float, float]


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "illegal_direct_sleep_from_run",
        "illegal_transition",
        "RUN→SLEEP 직접 전이 요청 → 전이 검증 거부 뒤 순서 있는 종료 경로로 복구",
        None,
        None,
        "detected",
        "illegal_transition",
        (0.0, 1.0),
    ),
    ScenarioSpec(
        "crank_low_voltage_brownout",
        "crank_brownout",
        "CRANK 중 배터리 전압 9.0 V 미만 2표본 → 크랭크 중단·500 ms 쿨다운 뒤 재시도",
        None,
        "brownout_first_crank",
        "detected",
        "crank_brownout",
        (0.0, 10.0),
    ),
    ScenarioSpec(
        "wakeup_sleep_race",
        "wakeup_sleep_race",
        "SLEEP 확정 1 ms 전 웨이크 → 버려진 웨이크를 되살려 OFF 복귀",
        "wakeup_sleep_race",
        None,
        "detected",
        "wakeup_sleep_race",
        (0.0, 3.0),
    ),
    ScenarioSpec(
        "stuck_in_shutdown_drain",
        "shutdown_drain_timeout",
        "SHUTDOWN 에서 NVM 플러시가 끝나지 않음 → 500 ms 뒤 강제 SLEEP(방전 방지)",
        None,
        "drop_flush_done",
        "detected",
        "shutdown_drain_timeout",
        (490.0, 510.0),
    ),
    ScenarioSpec(
        "missing_ign_debounce",
        "ign_chatter",
        "IGN 라인 4 ms 간격 바운스 5엣지 → 20 ms 안 두 번째 전이 탐지·전이 동결",
        "missing_ign_debounce",
        None,
        "detected",
        "ign_chatter",
        (0.0, 10.0),
    ),
    ScenarioSpec(
        "acc_keepalive_timeout_bypass",
        "acc_keepalive_bypass",
        "1차 ACC 키프얼라이브 타이머 우회 → 30 s+500 ms 초과를 감독이 탐지해 강제 종료",
        "acc_keepalive_timeout_bypass",
        None,
        "detected",
        "acc_keepalive_bypass",
        (30_490.0, 30_510.0),
    ),
    ScenarioSpec(
        "double_wakeup_reentry",
        "duplicate_wakeup",
        "10 ms 간격 웨이크 두 번 → 래치 50 ms 안 중복 재진입 차단(초기화 1회)",
        "double_wakeup_reentry",
        None,
        "detected",
        "duplicate_wakeup",
        (0.0, 10.0),
    ),
    ScenarioSpec(
        "can_nm_sleep_without_ack",
        "nm_sleep_ack_timeout",
        "첫 NM 슬립 요청 Ack 유실 → 100 ms 타임아웃, SHUTDOWN 중단·OFF 뒤 재시도",
        None,
        "drop_first_nm_ack",
        "detected",
        "nm_sleep_ack_timeout",
        (90.0, 110.0),
    ),
    ScenarioSpec(
        "watchdog_reset_wrong_mode",
        "wrong_mode_restore",
        "와치독 리셋 뒤 NVM 그림자가 RUN 으로 복원 → 부팅 검사가 OFF 로 안전 복원",
        None,
        None,
        "detected",
        "wrong_mode_restore",
        (10.0, 30.0),
    ),
    ScenarioSpec(
        "phantom_wakeup_glitch",
        "phantom_wakeup_rejected",
        "5 ms 미만 웨이크 글리치(1.5 ms 펄스) → 디바운스가 거부, 상태 유지(SLEEP)",
        None,
        None,
        "detected",
        "phantom_wakeup_rejected",
        (0.0, 5.0),
    ),
    ScenarioSpec(
        "reverse_gear_shutdown_unsafe",
        "unsafe_shutdown_deferred",
        "후진·12 km/h 주행 중 종료 요청 → P·정차까지 보류 뒤 순서 있게 종료",
        None,
        None,
        "detected",
        "unsafe_shutdown_deferred",
        (0.0, 1.0),
    ),
    ScenarioSpec(
        "nvm_flush_skipped_on_sleep",
        "nvm_flush_missing",
        "플러시를 건너뛰고 완료로 보고해 SLEEP 진입 → 깨워 실제 플러시 뒤 재진입",
        "nvm_flush_skipped_on_sleep",
        None,
        "detected",
        "nvm_flush_missing",
        (5.0, 30.0),
    ),
    ScenarioSpec(
        "sensor_bias_within_band_unseen",
        "voltage_sensor_mismatch",
        "전압 센서 +0.4 V 편향(허용 0.5 V 이내) → 교차검사가 못 봄(의도된 한계)",
        None,
        None,
        "limitation",
        None,
        (0.0, 0.0),
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {spec.key: spec for spec in SCENARIOS}


# ── 가상 환경 + 컨트롤러 1대 ────────────────────────────────────────────────
class _Sim:
    """이벤트 힙(가상 환경) + `PowerController` 1대."""

    def __init__(
        self,
        *,
        seed: int,
        controller_fault: str | None = None,
        sim_fault: str | None = None,
    ) -> None:
        self.seed = seed
        self.controller_fault = controller_fault
        self.sim_fault = sim_fault
        rng = SplitMix64(seed)
        faults = frozenset({controller_fault}) if controller_fault else frozenset()
        self.ctrl = PowerController(faults=faults)
        self.heap: list[tuple[float, int, Callable[[], None]]] = []
        self._seq = 0
        self.now = 0.0
        self._action_cursor = 0
        self._trans_cursor = 0
        self._crank_count = 0
        self._nm_req_count = 0
        self.events_sent = 0
        # 합성 환경 지연에 시드별 소량 지터
        self.flush_delay = NVM_FLUSH_DELAY_MS + rng.uniform(-4.0, 4.0)
        self.nm_ack_delay = NM_ACK_DELAY_MS + rng.uniform(-2.0, 2.0)
        self.engine_delay = ENGINE_START_DELAY_MS + rng.uniform(-20.0, 20.0)
        self.run_voltage = RUN_VOLTAGE_V + rng.uniform(-0.05, 0.05)
        self.crank_dip = NORMAL_CRANK_DIP_V + rng.uniform(-0.15, 0.05)

    # 이벤트 힙
    def _push(self, t: float, fn: Callable[[], None]) -> None:
        self._seq += 1
        heapq.heappush(self.heap, (t, self._seq, fn))

    def at(self, t: float, fn: Callable[[], None]) -> None:
        self._push(t, fn)

    def after(self, delay: float, fn: Callable[[], None]) -> None:
        self._push(self.now + delay, fn)

    def _deliver(self, ev: InputEvent) -> None:
        self.now = max(self.now, ev.t)
        self.events_sent += 1
        self.ctrl.handle_input(ev)
        self._pump()

    def inp(self, t: float, kind: InputKind, num: float = 0.0, text: str = "") -> None:
        """시각 t 에 들어올 입력을 예약한다."""
        ev = InputEvent(kind, t, num, text)
        self._push(t, partial(self._deliver, ev))

    def issue_now(self, kind: InputKind, num: float = 0.0, text: str = "") -> None:
        """지금 시각의 입력을 바로 컨트롤러에 넣는다(닫힌 루프 퍼징용)."""
        self.events_sent += 1
        self.ctrl.handle_input(InputEvent(kind, self.now, num, text))
        self._pump()

    def _schedule_input(
        self, delay: float, kind: InputKind, num: float = 0.0, text: str = ""
    ) -> None:
        self.inp(self.now + delay, kind, num, text)

    def wake(self, t: float, duration: float = 10.0) -> None:
        self.inp(t, InputKind.WAKE_HIGH)
        self.inp(t + duration, InputKind.WAKE_LOW)

    # 반응
    def _on_transition(self, tr: Transition) -> None:
        if tr.new is PowerState.CRANK:
            self._crank_count += 1
            attempt = self._crank_count
            if self.sim_fault == "brownout_first_crank" and attempt == 1:
                self._schedule_input(50.0, InputKind.VOLTAGE, BROWNOUT_V)
                self._schedule_input(55.0, InputKind.VOLTAGE, BROWNOUT_V)
                self._schedule_input(80.0, InputKind.VOLTAGE, REST_VOLTAGE_V)
            else:
                self._schedule_input(50.0, InputKind.VOLTAGE, self.crank_dip)
                self._schedule_input(
                    self.engine_delay, InputKind.VOLTAGE, self.run_voltage
                )
                self._schedule_input(
                    self.engine_delay, InputKind.CAN_VOLTAGE, self.run_voltage
                )
                self._schedule_input(
                    self.engine_delay, InputKind.ENGINE_STARTED
                )
        elif tr.new is PowerState.RUN:
            self._schedule_input(1.0, InputKind.VOLTAGE, self.run_voltage)
            self._schedule_input(1.0, InputKind.CAN_VOLTAGE, self.run_voltage)

    def _on_action(self, act: Action) -> None:
        if act.kind is ActionKind.START_FLUSH:
            if self.sim_fault != "drop_flush_done":
                self._schedule_input(self.flush_delay, InputKind.FLUSH_DONE)
        elif act.kind is ActionKind.NM_SLEEP_REQ:
            self._nm_req_count += 1
            if self.sim_fault == "drop_first_nm_ack" and self._nm_req_count == 1:
                return
            self._schedule_input(self.nm_ack_delay, InputKind.NM_ACK)

    def _pump(self) -> None:
        ctrl = self.ctrl
        while self._trans_cursor < len(ctrl.transitions):
            tr = ctrl.transitions[self._trans_cursor]
            self._trans_cursor += 1
            self._on_transition(tr)
        while self._action_cursor < len(ctrl.actions):
            act = ctrl.actions[self._action_cursor]
            self._action_cursor += 1
            self._on_action(act)

    def run_until(self, t: float) -> None:
        """시각 t 까지 컨트롤러 타이머와 환경 이벤트를 시간 순으로 처리한다."""
        while True:
            tc = self.ctrl.next_timer()
            te = self.heap[0][0] if self.heap else math.inf
            nxt = tc if tc <= te else te
            if nxt > t + 1e-9:
                break
            if tc <= te:
                self.now = max(self.now, tc)
                self.ctrl.advance(tc)
            else:
                self.now = max(self.now, te)
                _, _, fn = heapq.heappop(self.heap)
                fn()
            self._pump()
        self.now = max(self.now, t)
        self.ctrl.advance(self.now)
        self._pump()


# ── 정상 시나리오·결함 시나리오 스크립트 ────────────────────────────────────
def _script(sim: _Sim, key: str, inject: bool) -> float:
    """시나리오별 입력 타임라인을 예약하고 종료 시각(ms)을 돌려준다."""
    if key == "normal_full_power_cycle":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        sim.inp(1500.0, InputKind.GEAR_SPEED, 0.0, "P")
        sim.inp(5000.0, InputKind.IGN_LOW)
        sim.inp(5500.0, InputKind.ACC_OFF)
        sim.inp(5600.0, InputKind.SHUTDOWN_REQ)
        return 5900.0
    if key == "normal_wakeup_acc_timeout_sleep":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        return 30_600.0
    if key == "normal_short_acc_shutdown":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(500.0, InputKind.SHUTDOWN_REQ)
        return 750.0
    if key == "illegal_direct_sleep_from_run":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        sim.inp(1500.0, InputKind.GEAR_SPEED, 0.0, "P")
        if inject:
            sim.inp(3000.0, InputKind.DIRECT_SLEEP_REQ)
        else:
            sim.inp(3000.0, InputKind.SHUTDOWN_REQ)
        return 3200.0
    if key == "crank_low_voltage_brownout":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        return 2300.0
    if key == "wakeup_sleep_race":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(500.0, InputKind.ACC_OFF)
        sim.inp(600.0, InputKind.SHUTDOWN_REQ)
        race_t = 600.0 + sim.flush_delay - 1.0  # SLEEP 확정 1 ms 전 웨이크
        sim.wake(race_t, 30.0)
        sim.inp(800.0, InputKind.ACC_ON)
        return 950.0
    if key == "stuck_in_shutdown_drain":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(500.0, InputKind.ACC_OFF)
        sim.inp(600.0, InputKind.SHUTDOWN_REQ)
        return 1250.0
    if key == "missing_ign_debounce":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        t0 = 800.0
        for i in range(4):
            kind = InputKind.IGN_HIGH if i % 2 == 0 else InputKind.IGN_LOW
            sim.inp(t0 + i * IGN_BOUNCE_GAP_MS, kind)
        sim.inp(t0 + 4 * IGN_BOUNCE_GAP_MS, InputKind.IGN_HIGH)
        return 1000.0
    if key == "acc_keepalive_timeout_bypass":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        return 31_500.0
    if key == "double_wakeup_reentry":
        sim.inp(100.0, InputKind.WAKE_HIGH)
        sim.inp(108.0, InputKind.WAKE_LOW)
        sim.inp(110.0, InputKind.WAKE_HIGH)
        sim.inp(125.0, InputKind.WAKE_LOW)
        sim.inp(300.0, InputKind.ACC_ON)
        return 500.0
    if key == "can_nm_sleep_without_ack":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(500.0, InputKind.ACC_OFF)
        sim.inp(600.0, InputKind.SHUTDOWN_REQ)
        return 1000.0
    if key == "watchdog_reset_wrong_mode":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        sim.inp(3000.0, InputKind.WATCHDOG_RESET, 0.0, "RUN" if inject else "OFF")
        sim.inp(3300.0, InputKind.ACC_ON)
        sim.inp(3500.0, InputKind.IGN_HIGH)
        sim.inp(3700.0, InputKind.CRANK_REQ)
        return 4300.0
    if key == "phantom_wakeup_glitch":
        if inject:
            sim.inp(500.0, InputKind.WAKE_HIGH)
            sim.inp(500.0 + GLITCH_PULSE_MS, InputKind.WAKE_LOW)
        return 700.0
    if key == "reverse_gear_shutdown_unsafe":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        sim.inp(1500.0, InputKind.GEAR_SPEED, 0.0, "P")
        sim.inp(2000.0, InputKind.GEAR_SPEED, 12.0, "R")
        if inject:
            sim.inp(2000.0, InputKind.SHUTDOWN_REQ)
        sim.inp(2200.0, InputKind.GEAR_SPEED, 0.0, "P")
        if not inject:
            sim.inp(2200.0, InputKind.SHUTDOWN_REQ)
        return 2500.0
    if key == "nvm_flush_skipped_on_sleep":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(500.0, InputKind.ACC_OFF)
        sim.inp(600.0, InputKind.SHUTDOWN_REQ)
        return 800.0
    if key == "sensor_bias_within_band_unseen":
        sim.wake(100.0)
        sim.inp(300.0, InputKind.ACC_ON)
        sim.inp(600.0, InputKind.IGN_HIGH)
        sim.inp(800.0, InputKind.CRANK_REQ)
        if inject:
            sim.inp(2000.0, InputKind.VOLTAGE, sim.run_voltage + SENSOR_BIAS_V)
            sim.inp(2000.0, InputKind.CAN_VOLTAGE, sim.run_voltage)
        return 2400.0
    raise KeyError(key)


# ── 시험 결과 판정 ─────────────────────────────────────────────────────────
@dataclass
class TrialOutcome:
    """시행 하나의 결과."""

    key: str
    seed: int
    inject: bool
    final_state: str
    detected: bool
    recovered: bool
    latency_ms: float | None
    reason: str | None
    reason_counts: dict[str, int]
    transitions: list[tuple[str, str, str]]
    all_legal: bool


def _recovery_checks(sim: _Sim, key: str) -> dict[str, bool]:
    """시나리오별 복구 판정 술어."""
    c = sim.ctrl
    tr = c.transitions
    checks: dict[str, bool] = {}
    if key == "illegal_direct_sleep_from_run":
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "ordered_path": any(
                t.old is PowerState.SHUTDOWN and t.new is PowerState.SLEEP
                for t in tr
            ),
            "flush_clean": not c.dirty_shadow,
            "illegal_rejected": c.rejected_illegal >= 1,
        }
    elif key == "crank_low_voltage_brownout":
        checks = {
            "final_run": c.state is PowerState.RUN,
            "two_attempts": c.crank_attempts == 2,
            "one_brownout": c.brownout_aborts == 1,
            "one_retry": c.crank_retry_count == 1,
        }
    elif key == "wakeup_sleep_race":
        checks = {
            "final_acc": c.state is PowerState.ACC,
            "wake_replayed": c.wake_race_replays == 1,
            "wake_init_once": c.wake_inits == 1,
        }
    elif key == "stuck_in_shutdown_drain":
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "drain_forced": c.drain_forced_sleeps == 1,
        }
    elif key == "missing_ign_debounce":
        checks = {
            "final_ign": c.state is PowerState.IGN,
            "hold_engaged": c.chatter_bursts == 1,
            "hold_settled": c.ign_hold_settles == 1,
            "single_flip": c.ign_flips == 1,
        }
    elif key == "acc_keepalive_timeout_bypass":
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "flush_clean": not c.dirty_shadow,
            "bypass_recovered": c.keepalive_bypass_recoveries == 1,
        }
    elif key == "double_wakeup_reentry":
        checks = {
            "final_acc": c.state is PowerState.ACC,
            "single_init": c.wake_inits == 1,
            "single_accept": c.accepted_wakes == 1,
        }
    elif key == "can_nm_sleep_without_ack":
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "two_attempts": c.nm_attempts == 2,
            "one_retry": c.nm_retry_count == 1,
            "flush_clean": not c.dirty_shadow,
        }
    elif key == "watchdog_reset_wrong_mode":
        safe_i = next(
            (i for i, t in enumerate(tr) if t.reason == "safe_restore"), -1
        )
        after = [t for t in tr[safe_i + 1:] if t.kind == "edge"] if safe_i >= 0 else []
        checks = {
            "final_run": c.state is PowerState.RUN,
            "safe_restore": c.safe_restores == 1,
            "reinit_sequence": [(t.old.value, t.new.value) for t in after[:4]]
            == [("OFF", "ACC"), ("ACC", "IGN"), ("IGN", "CRANK"), ("CRANK", "RUN")],
        }
    elif key == "phantom_wakeup_glitch":
        checks = {
            "still_sleep": c.state is PowerState.SLEEP,
            "no_wake": c.accepted_wakes == 0,
            "no_init": c.wake_inits == 0,
            "no_transition": len(tr) == 0,
        }
    elif key == "reverse_gear_shutdown_unsafe":
        run_to_acc = next(
            (t for t in tr if t.old is PowerState.RUN and t.new is PowerState.ACC), None
        )
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "flush_clean": not c.dirty_shadow,
            "deferred": c.deferred_shutdown is False,
            "stopped_first": run_to_acc is not None and run_to_acc.t >= 2199.0,
            "ordered_path": any(
                t.old is PowerState.SHUTDOWN and t.new is PowerState.SLEEP
                for t in tr
            ),
        }
    elif key == "nvm_flush_skipped_on_sleep":
        checks = {
            "final_sleep": c.state is PowerState.SLEEP,
            "flush_clean": not c.dirty_shadow,
            "one_recovery": c.flush_recoveries == 1,
            "second_attempt": c.nm_attempts == 2,
        }
    checks["legal_edges_only"] = all(
        (t.kind == "edge" and F.is_legal(t.old, t.new)) or t.kind == "reset_safe"
        for t in tr
    )
    return checks


def run_trial(key: str, seed: int, *, inject: bool = True) -> TrialOutcome:
    """시나리오 하나를 한 번 돌린다. `inject=False` 는 같은 시드 정상 대조."""
    spec = SCENARIO_BY_KEY[key]
    sim = _Sim(
        seed=seed,
        controller_fault=spec.controller_fault if inject else None,
        sim_fault=spec.sim_fault if inject else None,
    )
    end_t = _script(sim, key, inject)
    sim.run_until(end_t)
    c = sim.ctrl
    codes = [d.code for d in c.detections]
    counts = dict(Counter(codes))
    checks = _recovery_checks(sim, key)
    detected = len(codes) > 0
    recovered = detected and all(checks.values())
    latency: float | None = None
    reason: str | None = None
    if codes:
        # 기대 사유(또는 첫 탐지)의 첫 발생 시각에서 결함 시작 시각을 뺀다
        if spec.expected_reason is not None and spec.expected_reason in counts:
            target = spec.expected_reason
        else:
            target = codes[0]
        reason = target
        first_t = next(d.t for d in c.detections if d.code == target)
        latency = round(first_t - window_anchor(key, sim), 3)
    return TrialOutcome(
        key=key,
        seed=seed,
        inject=inject,
        final_state=c.state.value,
        detected=detected,
        recovered=recovered,
        latency_ms=latency,
        reason=reason,
        reason_counts=counts,
        transitions=[(t.old.value, t.new.value, t.reason) for t in c.transitions],
        all_legal=checks["legal_edges_only"],
    )


def window_anchor(key: str, sim: _Sim) -> float:
    """결함 시작 시각(탐지 지연의 기준점) — 시나리오별 고정 값."""
    if key == "illegal_direct_sleep_from_run":
        return 3000.0
    if key == "crank_low_voltage_brownout":
        return 850.0
    if key == "wakeup_sleep_race":
        return 600.0 + sim.flush_delay - 1.0
    if key == "stuck_in_shutdown_drain":
        return 600.0
    if key == "missing_ign_debounce":
        return 800.0
    if key == "acc_keepalive_timeout_bypass":
        return 300.0
    if key == "double_wakeup_reentry":
        return 110.0
    if key == "can_nm_sleep_without_ack":
        return 600.0
    if key == "watchdog_reset_wrong_mode":
        return 3000.0
    if key == "phantom_wakeup_glitch":
        return 500.0
    if key == "reverse_gear_shutdown_unsafe":
        return 2000.0
    if key == "nvm_flush_skipped_on_sleep":
        return 600.0
    return 0.0


def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(median(list(values)), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & 0xFFFFFFFFFFFFFFFF


# ── 정상 블록 ──────────────────────────────────────────────────────────────
def run_normal_trial(suite: str, seed: int) -> dict[str, Any]:
    """정상 전원 시퀀스 한 번."""
    sim = _Sim(seed=seed)
    end_t = _script(sim, suite, True)
    sim.run_until(end_t)
    c = sim.ctrl
    return {
        "final_state": c.state.value,
        "detections": [d.code for d in c.detections],
        "transitions": len(c.transitions),
        "all_legal": all(
            t.kind == "edge" and F.is_legal(t.old, t.new) for t in c.transitions
        ),
        "flush_clean": not c.dirty_shadow,
        "sleep_entries": c.sleep_entries,
        "unsafe_run_off": c.unsafe_run_off,
        "wake_inits": c.wake_inits,
        "rejected_illegal": c.rejected_illegal,
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    total_fa = 0
    total = 0
    all_trans: list[int] = []
    final_counts: Counter[str] = Counter()
    invariant_violations = 0
    flush_clean_total = 0
    sleep_entries_total = 0
    for sidx, suite in enumerate(NORMAL_SUITES):
        fa = 0
        finals: Counter[str] = Counter()
        trans: list[int] = []
        viol = 0
        flush_clean = 0
        sleeps = 0
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, 60 + sidx, trial)
            row = run_normal_trial(suite, seed)
            if row["detections"]:
                fa += 1
            finals[row["final_state"]] += 1
            trans.append(int(row["transitions"]))
            all_trans.append(int(row["transitions"]))
            flush_clean += int(bool(row["flush_clean"]))
            sleeps += int(row["sleep_entries"])
            viol += int(not row["all_legal"])
            viol += int(row["unsafe_run_off"] > 0)
            viol += int(row["rejected_illegal"] > 0)
            total += 1
        total_fa += fa
        invariant_violations += viol
        flush_clean_total += flush_clean
        sleep_entries_total += sleeps
        final_counts.update(finals)
        suites[suite] = {
            "trials": normal_trials,
            "false_alarms": fa,
            "final_state_counts": dict(finals),
            "transitions": {
                "min": min(trans),
                "median": median([float(x) for x in trans]),
                "max": max(trans),
            },
            "flush_clean": flush_clean,
            "sleep_entries": sleeps,
            "invariant_violations": viol,
        }
    return {
        "trials": total,
        "false_alarms": total_fa,
        "false_positive_rate_pct": round(100.0 * total_fa / max(1, total), 4),
        "wilson95_upper_pct": round(wilson_upper_pct(total_fa, total), 4),
        "transition_median": median([float(x) for x in all_trans]),
        "final_state_counts": dict(final_counts),
        "invariant_violations": invariant_violations,
        "flush_clean": flush_clean_total,
        "sleep_entries": sleep_entries_total,
        "suites": suites,
    }


# ── 랜덤 퍼징(닫힌 루프 정상 조작) ─────────────────────────────────────────
def run_fuzz_trial(seed: int, max_steps: int = 26) -> dict[str, Any]:
    """랜덤하지만 정상 조작인 닫힌 루프 시퀀스 — 오탐 0·불변식 위반 0 이어야 한다."""
    sim = _Sim(seed=seed)
    rng = SplitMix64(seed ^ 0x5AA5F00D)
    states_seen: set[str] = set()
    actions = 0
    for _step in range(max_steps):
        gap = rng.uniform(25.0, 240.0)
        sim.run_until(sim.now + gap)
        c = sim.ctrl
        st = c.state
        states_seen.add(st.value)
        r = rng.uniform(0.0, 1.0)
        safe = c.speed <= 0.0 and c.gear in SAFE_GEARS
        if st is PowerState.SLEEP:
            if not c.wake_level_raw and r < 0.75:
                sim.issue_now(InputKind.WAKE_HIGH)
                low_t = sim.now + rng.uniform(14.0, 45.0)
                sim.at(low_t, lambda: sim.issue_now(InputKind.WAKE_LOW))
                actions += 1
        elif st is PowerState.OFF:
            if r < 0.5:
                sim.issue_now(InputKind.ACC_ON)
                actions += 1
            elif r < 0.75:
                sim.issue_now(InputKind.SHUTDOWN_REQ)
                actions += 1
        elif st is PowerState.ACC:
            if r < 0.42:
                sim.issue_now(InputKind.IGN_HIGH)
                actions += 1
            elif r < 0.66:
                sim.issue_now(InputKind.ACC_OFF)
                actions += 1
            elif r < 0.84:
                sim.issue_now(InputKind.SHUTDOWN_REQ)
                actions += 1
        elif st is PowerState.IGN:
            if r < 0.55:
                sim.issue_now(InputKind.CRANK_REQ)
                actions += 1
            elif r < 0.85:
                sim.issue_now(InputKind.IGN_LOW)
                actions += 1
        elif st is PowerState.RUN:
            if not safe:
                if r < 0.55:
                    sim.issue_now(InputKind.GEAR_SPEED, 0.0, "P")
                    actions += 1
            elif r < 0.3:
                gear = "D" if rng.uniform(0.0, 1.0) < 0.6 else "R"
                sim.issue_now(InputKind.GEAR_SPEED, rng.uniform(8.0, 60.0), gear)
                actions += 1
            elif r < 0.55:
                if c.ign_raw_level == 1:
                    sim.issue_now(InputKind.IGN_LOW)
                    actions += 1
            elif r < 0.7:
                sim.issue_now(InputKind.SHUTDOWN_REQ)
                actions += 1
        # CRANK·SHUTDOWN: 환경 응답(시동·플러시·Ack)을 기다린다
    sim.run_until(sim.now + 700.0)
    c = sim.ctrl
    states_seen.add(c.state.value)
    codes = [d.code for d in c.detections]
    illegal_edges = sum(
        1 for t in c.transitions if t.kind == "edge" and not F.is_legal(t.old, t.new)
    )
    return {
        "seed": seed,
        "actions": actions,
        "events": sim.events_sent,
        "transitions": len(c.transitions),
        "final_state": c.state.value,
        "detections": codes,
        "illegal_edges": illegal_edges,
        "unsafe_run_off": c.unsafe_run_off,
        "states_seen": sorted(states_seen),
    }


def _fuzz_block(runs: int, base_seed: int) -> dict[str, Any]:
    fa = 0
    total_det = 0
    trans: list[int] = []
    events = 0
    actions = 0
    viol = 0
    states: set[str] = set()
    det_reasons: Counter[str] = Counter()
    for i in range(runs):
        seed = _trial_seed(base_seed, 900 + i, i)
        row = run_fuzz_trial(seed)
        codes = row["detections"]
        if codes:
            fa += 1
            total_det += len(codes)
            det_reasons.update(codes)
        trans.append(int(row["transitions"]))
        events += int(row["events"])
        actions += int(row["actions"])
        states.update(row["states_seen"])
        viol += int(row["illegal_edges"]) + int(row["unsafe_run_off"])
    return {
        "runs": runs,
        "false_alarms": fa,
        "false_positive_rate_pct": round(100.0 * fa / max(1, runs), 4),
        "wilson95_upper_pct": round(wilson_upper_pct(fa, runs), 4),
        "detections_total": total_det,
        "detection_reasons": dict(det_reasons),
        "invariant_violations": viol,
        "transitions_per_run": {
            "min": min(trans),
            "median": median([float(x) for x in trans]),
            "max": max(trans),
        },
        "transitions_total": sum(trans),
        "events_total": events,
        "actions_total": actions,
        "states_covered": sorted(states),
        "state_coverage": len(states),
    }


# ── 랜덤 신호 폭풍(적대적 원시 입력) ───────────────────────────────────────
def run_storm_trial(seed: int, max_steps: int = 40) -> dict[str, Any]:
    """임의 원시 입력 폭풍 — 탐지는 정상이지만 허용 밖 전이는 절대 수락되면 안 된다."""
    sim = _Sim(seed=seed)
    rng = SplitMix64(seed ^ 0x7E57C0DE)
    for _step in range(max_steps):
        sim.run_until(sim.now + rng.uniform(1.0, 90.0))
        pick = rng.randint(0, 15)
        if pick == 0:
            sim.issue_now(InputKind.WAKE_HIGH)
        elif pick == 1:
            sim.issue_now(InputKind.WAKE_LOW)
        elif pick == 2:
            sim.issue_now(InputKind.ACC_ON)
        elif pick == 3:
            sim.issue_now(InputKind.ACC_OFF)
        elif pick == 4:
            sim.issue_now(InputKind.IGN_HIGH)
        elif pick == 5:
            sim.issue_now(InputKind.IGN_LOW)
        elif pick == 6:
            sim.issue_now(InputKind.CRANK_REQ)
        elif pick == 7:
            sim.issue_now(InputKind.DIRECT_SLEEP_REQ)
        elif pick == 8:
            sim.issue_now(InputKind.SHUTDOWN_REQ)
        elif pick == 9:
            sim.issue_now(InputKind.VOLTAGE, rng.uniform(7.8, 14.6))
        elif pick == 10:
            sim.issue_now(InputKind.CAN_VOLTAGE, rng.uniform(12.0, 14.6))
        elif pick == 11:
            gear = ("P", "D", "R", "N")[rng.randint(0, 3)]
            sim.issue_now(InputKind.GEAR_SPEED, rng.uniform(0.0, 40.0), gear)
        elif pick == 12:
            mode = STORM_MODES[rng.randint(0, len(STORM_MODES) - 1)]
            sim.issue_now(InputKind.WATCHDOG_RESET, 0.0, mode)
        elif pick == 13:
            sim.issue_now(InputKind.WAKE_HIGH)
            glitch_t = sim.now + GLITCH_PULSE_MS
            sim.at(glitch_t, lambda: sim.issue_now(InputKind.WAKE_LOW))
        elif pick == 14:
            # IGN 3엣지 바운스
            lvl = sim.ctrl.ign_raw_level
            for k in range(3):
                is_low = (lvl == 1) == (k % 2 == 0)
                kind = InputKind.IGN_LOW if is_low else InputKind.IGN_HIGH
                t_b = sim.now + k * 3.0
                sim.at(t_b, partial(sim.issue_now, kind))
        else:
            fallback = (
                InputKind.ACC_ON
                if sim.ctrl.state is PowerState.OFF
                else InputKind.CRANK_REQ
            )
            sim.issue_now(fallback)
    sim.run_until(sim.now + 900.0)
    c = sim.ctrl
    codes = [d.code for d in c.detections]
    illegal_edges = sum(
        1 for t in c.transitions if t.kind == "edge" and not F.is_legal(t.old, t.new)
    )
    reset_safe_bad = sum(
        1
        for t in c.transitions
        if t.kind == "reset_safe" and t.new is not PowerState.OFF
    )
    dirty_sleep = sum(1 for d in c.detections if d.code == "nvm_flush_missing")
    return {
        "seed": seed,
        "events": sim.events_sent,
        "transitions": len(c.transitions),
        "final_state": c.state.value,
        "detections": codes,
        "illegal_edges": illegal_edges + reset_safe_bad,
        "unsafe_run_off": c.unsafe_run_off,
        "dirty_sleep": dirty_sleep,
        "rejected_illegal": c.rejected_illegal,
    }


def _storm_block(runs: int, base_seed: int) -> dict[str, Any]:
    total_det = 0
    trans: list[int] = []
    events = 0
    illegal_edges = 0
    unsafe_run_off = 0
    dirty_sleep = 0
    rejected_illegal = 0
    det_reasons: Counter[str] = Counter()
    for i in range(runs):
        seed = _trial_seed(base_seed, 1500 + i, i)
        row = run_storm_trial(seed)
        codes = row["detections"]
        total_det += len(codes)
        det_reasons.update(codes)
        trans.append(int(row["transitions"]))
        events += int(row["events"])
        illegal_edges += int(row["illegal_edges"])
        unsafe_run_off += int(row["unsafe_run_off"])
        dirty_sleep += int(row["dirty_sleep"])
        rejected_illegal += int(row["rejected_illegal"])
    return {
        "runs": runs,
        "events_total": events,
        "transitions_total": sum(trans),
        "transitions_per_run": {
            "min": min(trans),
            "median": median([float(x) for x in trans]),
            "max": max(trans),
        },
        "detections_total": total_det,
        "detection_reasons": dict(det_reasons),
        "illegal_edges": illegal_edges,
        "unsafe_run_off": unsafe_run_off,
        "dirty_sleep": dirty_sleep,
        "rejected_illegal": rejected_illegal,
        "invariant_violations": illegal_edges + unsafe_run_off + dirty_sleep,
    }


# ── 결함 시나리오 블록 ─────────────────────────────────────────────────────
def _scenario_block(
    spec: ScenarioSpec, index: int, trials: int, base_seed: int
) -> dict[str, Any]:
    detected_n = 0
    recovered_n = 0
    control_fa = 0
    latencies: list[float] = []
    reason_counts: Counter[str] = Counter()
    final_states: Counter[str] = Counter()
    control_finals: Counter[str] = Counter()
    for trial in range(trials):
        seed = _trial_seed(base_seed, index + 2, trial)
        out = run_trial(spec.key, seed, inject=True)
        final_states[out.final_state] += 1
        reason_counts.update(out.reason_counts)
        if out.detected:
            detected_n += 1
        if out.recovered:
            recovered_n += 1
        if out.latency_ms is not None:
            latencies.append(out.latency_ms)
        ctrl = run_trial(spec.key, seed, inject=False)
        control_finals[ctrl.final_state] += 1
        if ctrl.detected:
            control_fa += 1
    return {
        "key": spec.key,
        "fault_kind": spec.fault_kind,
        "description": spec.description,
        "detection": spec.detection,
        "expected_reason": spec.expected_reason,
        "trials": trials,
        "detected": detected_n,
        "recovered": recovered_n,
        "latency_ms": _latency_stats(latencies),
        "reason_counts": dict(reason_counts),
        "final_state_counts": dict(final_states),
        "control_trials": trials,
        "control_false_alarms": control_fa,
        "control_final_state_counts": dict(control_finals),
    }


# ── 계약·벡터 ──────────────────────────────────────────────────────────────
def _vectors() -> dict[str, Any]:
    edges = sorted(
        ([a.value, b.value] for a, b in F.LEGAL_EDGES),
        key=lambda pair: (F.STATE_ORDER.index(pair[0]), F.STATE_ORDER.index(pair[1])),
    )
    return {
        "states": list(F.STATE_ORDER),
        "state_count": len(F.STATE_ORDER),
        "legal_edges": edges,
        "legal_edge_count": len(F.LEGAL_EDGES),
        "illegal_examples": [[a.value, b.value] for a, b in F.ILLEGAL_EXAMPLES],
        "controller_faults": list(F.CONTROLLER_FAULTS),
        "fault_reasons": list(F.FAULT_REASONS),
        "debounce_ms": {
            "wake_debounce": WAKE_DEBOUNCE_MS,
            "wake_latch": WAKE_LATCH_MS,
            "ign_debounce": IGN_DEBOUNCE_MS,
        },
        "thresholds": {
            "acc_keepalive_ms": ACC_KEEPALIVE_MS,
            "acc_supervisor_margin_ms": ACC_SUPERVISOR_MARGIN_MS,
            "crank_max_ms": CRANK_MAX_MS,
            "crank_brownout_v": CRANK_BROWNOUT_V,
            "crank_brownout_samples": CRANK_BROWNOUT_SAMPLES,
            "crank_retry_v": CRANK_RETRY_V,
            "crank_retry_cooldown_ms": CRANK_RETRY_COOLDOWN_MS,
            "crank_retry_recheck_ms": CRANK_RETRY_RECHECK_MS,
            "crank_max_retries": CRANK_MAX_RETRIES,
            "shutdown_timeout_ms": SHUTDOWN_TIMEOUT_MS,
            "nm_sleep_ack_timeout_ms": NM_SLEEP_ACK_TIMEOUT_MS,
            "nm_retry_backoff_ms": NM_RETRY_BACKOFF_MS,
            "boot_check_ms": BOOT_CHECK_MS,
            "run_volt_min": RUN_VOLT_MIN,
            "run_volt_max": RUN_VOLT_MAX,
            "volt_sensor_tolerance_v": VOLT_SENSOR_TOLERANCE_V,
        },
        "environment": {
            "nvm_flush_delay_ms": NVM_FLUSH_DELAY_MS,
            "nm_ack_delay_ms": NM_ACK_DELAY_MS,
            "engine_start_delay_ms": ENGINE_START_DELAY_MS,
            "run_voltage_v": RUN_VOLTAGE_V,
            "rest_voltage_v": REST_VOLTAGE_V,
            "brownout_v": BROWNOUT_V,
            "sensor_bias_v": SENSOR_BIAS_V,
            "glitch_pulse_ms": GLITCH_PULSE_MS,
            "ign_bounce_gap_ms": IGN_BOUNCE_GAP_MS,
        },
    }


def _signal_catalog() -> list[dict[str, str]]:
    return [
        {"reason": code, "meaning": F.REASON_MEANINGS.get(code, "")}
        for code in F.FAULT_REASONS
    ]


def _config(
    normal_trials: int,
    fault_trials: int,
    fuzz_runs: int,
    storm_runs: int,
    base_seed: int,
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "fuzz_runs": fuzz_runs,
        "storm_runs": storm_runs,
        "normal_suites": list(NORMAL_SUITES),
        "scenarios": [spec.key for spec in SCENARIOS],
        "state_order": list(F.STATE_ORDER),
        "legal_edge_count": len(F.LEGAL_EDGES),
        "controller_faults": list(F.CONTROLLER_FAULTS),
        "fault_reason_count": len(F.FAULT_REASONS),
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
    fuzz_runs: int = DEFAULT_FUZZ_RUNS,
    storm_runs: int = DEFAULT_STORM_RUNS,
) -> dict[str, Any]:
    """정상 3갈래·퍼징 2종·결함 12종 + 한계 1종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    fuzz = _fuzz_block(fuzz_runs, base_seed)
    storm = _storm_block(storm_runs, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(spec, index, fault_trials, base_seed)
    elapsed = time.perf_counter() - started

    target_specs = [s for s in SCENARIOS if s.detection == "detected"]
    limitation_specs = [s for s in SCENARIOS if s.detection == "limitation"]
    target_trials = len(target_specs) * fault_trials
    detected = sum(int(scenarios[s.key]["detected"]) for s in target_specs)
    recovered = sum(int(scenarios[s.key]["recovered"]) for s in target_specs)
    limitation_detected = sum(
        int(scenarios[s.key]["detected"]) for s in limitation_specs
    )
    total_control = sum(int(s["control_false_alarms"]) for s in scenarios.values())
    total_fault_trials = len(SCENARIOS) * fault_trials
    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/power_state_machine",
        "title": "차량 SW QA #6: 가상 차량 전원 모드 상태머신 전이 검증·결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(
            normal_trials, fault_trials, fuzz_runs, storm_runs, base_seed
        ),
        "vectors": _vectors(),
        "signal_catalog": _signal_catalog(),
        "normal": normal,
        "fuzz": fuzz,
        "storm": storm,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_fault_trials,
            "detected_scenarios": len(target_specs),
            "target_trials": target_trials,
            "detected": detected,
            "detection_rate_pct": round(100.0 * detected / max(1, target_trials), 4),
            "recovered": recovered,
            "recovery_rate_pct": round(100.0 * recovered / max(1, target_trials), 4),
            "limitation_scenarios": len(limitation_specs),
            "limitation_keys": [s.key for s in limitation_specs],
            "limitation_trials": len(limitation_specs) * fault_trials,
            "limitation_detected": limitation_detected,
            "control_trials": total_fault_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_false_alarms": int(normal["false_alarms"]),
            "fuzz_runs": int(fuzz["runs"]),
            "fuzz_false_alarms": int(fuzz["false_alarms"]),
            "storm_runs": int(storm["runs"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 차량 전원 상태머신 결함 주입")
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS)
    parser.add_argument("--fuzz-runs", type=int, default=DEFAULT_FUZZ_RUNS)
    parser.add_argument("--storm-runs", type=int, default=DEFAULT_STORM_RUNS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
        fuzz_runs=args.fuzz_runs,
        storm_runs=args.storm_runs,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    fuzz = payload["fuzz"]
    storm = payload["storm"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %)"
    )
    print(
        f"fuzz: 오탐 {fuzz['false_alarms']}/{fuzz['runs']} · 불변식 위반 "
        f"{fuzz['invariant_violations']} · 상태 커버 {fuzz['state_coverage']}"
    )
    print(
        f"storm: 허용 밖 전이 {storm['illegal_edges']} · 안전 밖 RUN 이탈 "
        f"{storm['unsafe_run_off']} · 플러시 누락 SLEEP {storm['dirty_sleep']} · "
        f"탐지 {storm['detections_total']}"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        print(
            f"{key:32s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"대조 오탐 {scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['detected_scenarios']}종 × {args.fault_trials}회 = "
        f"탐지 {totals['detected']}/{totals['target_trials']} · 복구 "
        f"{totals['recovered']}/{totals['target_trials']} · 한계 "
        f"{totals['limitation_scenarios']}종 탐지 {totals['limitation_detected']}/"
        f"{totals['limitation_trials']} · 대조 오탐 "
        f"{totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
