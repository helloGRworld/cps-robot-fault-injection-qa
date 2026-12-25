"""차량 SW QA #9 — 가상 기능안전 FTTI 안전예산·진단 커버리지 결함 주입 시뮬레이션.

표준 라이브러리만으로 1 ms 틱의 가상 안전 제어기(안전 태스크 5 ms · 샘플 2 ms ·
드라이버 주기 2 ms) 위에서 `FttiBudgetMonitor` 를 돌린다.

  · 정상 감독 3갈래 × 200회 — 조용한 감독, 예산 안에 드는 정상 에피소드 3회,
    정상 에피소드 + 1 ms 지각 공차 → 오탐 0 확인
  · 결함·예산 초과 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회
    + 같은 시드 정상 대조 200회/종
     1. fdti_overrun_slow_debounce     디바운스 3→14주기 → FDTI 65~69 ms > 60 ms
     2. frti_overrun_actuator_lag      액추 지연 12→45 ms → FRTI 48~49 ms > 40
     3. total_ftti_margin_violation    디바운스 11주기·지연 28 ms → 합 > 80 ms
     4. latent_mpf_undetected                 비교기 잠재 고착 → 주기 LFT 가 검출
     5. diagnostic_period_too_long            진단 주기 5→40 ms > 최대 15 ms
     6. watchdog_window_miss                  워치독 서비스 누락 > 20 ms 창
     7. safe_state_transition_stuck           안전 상태 전이 고착 → 30 ms 타임아웃
     8. crc_e2e_plus_delay_compound           E2E CRC 오류 + 11~17 ms 지연(한계 10)
     9. cpu_load_jitter_spike          태스크 4주기 × 3 ms 지각 → 간격 8 ms > 7 ms
    10. priority_inversion_stall              안전 태스크 35 ms 정지 > 15 ms
    11. redundant_path_cut                    리던던트 경로 B 절단 → 2주기 불일치
    12. spfm_dc_below_target           토크 플라우지빌리티 DC 0.92→0.45 → SPFM 88.26 %
    13. common_cause_dual_path_gain_unseen  공통 ×1.07 → 탐지 없이 5.6 % 편향(한계)

실제 차량·ISO 26262 인증·FMEDA 실측이 아니며 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/ftti_safety_budget/ftti_sim.py \\
        --json reports/vehicle-sw-ftti09/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.ftti_safety_budget.ftti_model import (  # noqa: E402
    ACTUATOR_LAG_MS,
    BUDGET_REASONS,
    BUS_MS,
    DIAG_MAX_DTI_MS,
    DRIVER_CYCLE_MS,
    E2E_MAX_DELAY_MS,
    E2E_TIMEOUT_MS,
    FDTI_BUDGET_MS,
    FMEDA_CHECK_PERIOD_MS,
    FMEDA_COMPUTE_MS,
    FMEDA_MODES,
    FRTI_BUDGET_MS,
    FTTI_MS,
    LFM_TARGET_PCT,
    LFT_PERIOD_MS,
    LFT_TEST_MS,
    MARGIN_LIMIT_MS,
    MIN_MARGIN_MS,
    PLAUSIBILITY_DEBOUNCE_CYCLES,
    PMHF_TARGET_PER_H,
    REASON_ORDER,
    RECOVERY_HOLD_MS,
    REDUNDANT_DEBOUNCE_TICKS,
    SAFE_STATE_ACK_MS,
    SAFE_STATE_TIMEOUT_MS,
    SAFETY_TASK_PERIOD_MS,
    SAMPLE_PERIOD_MS,
    SPFM_TARGET_PCT,
    STALL_LIMIT_MS,
    TASK_JITTER_LIMIT_MS,
    TICK_MS,
    WDT_WINDOW_MS,
    Detection,
    FttiBudgetMonitor,
    FttiSample,
    SafetyState,
    SplitMix64,
    compute_fmeda,
    median,
    wilson_upper_pct,
    worst_case_fdti_ms,
    worst_case_frti_ms,
    worst_case_total_ms,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #9: 가상 기능안전 FTTI 안전예산·진단 커버리지 검증"
EXPERIMENT = "vehicle_sw/ftti_safety_budget"
BASE_SEED = 20261233
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200

#: 타임라인(합성 ms)
FAULT_START_MS = 400
INJECT_MS = 300
INJECT_END_MS = FAULT_START_MS + INJECT_MS
RETEST_DELAY_MS = 30
RETEST_PULSE_MS = 60
RETEST_START_MS = INJECT_END_MS + RETEST_DELAY_MS
RETEST_END_MS = RETEST_START_MS + RETEST_PULSE_MS
SAFE_RETRY_MS = 10
SCENARIO_END_MS = 1050
NORMAL_END_MS = 1500

#: 주입 크기(합성 값)
SLOW_DEBOUNCE_CYCLES = 14
LAG_OVERRUN_MS = 45.0
MARGIN_DEBOUNCE_CYCLES = 11
MARGIN_LAG_MS = 28.0
DIAG_SLOW_MS = 40
JITTER_LATE_MS = 3
JITTER_CYCLES = 4
STALL_MS = 35
SPIKE_OFFSET_MS = 2
E2E_INJ_DELAY_MIN_MS = 11
E2E_INJ_DELAY_MAX_MS = 17
E2E_NOMINAL_DELAY_MIN_MS = 2
E2E_NOMINAL_DELAY_MAX_MS = 5
DEGRADED_MODE_KEY = "torque_sensor_drift"
DEGRADED_DC = 0.45
DC_JITTER = 0.005
COMMON_CAUSE_GAIN = 1.07
TORQUE_NOMINAL_PCT = 80.0

NORMAL_SUITES: tuple[str, ...] = (
    "normal_quiet_supervision",
    "normal_compliant_budget_episodes",
    "normal_episodes_with_benign_jitter",
)
#: 정상 에피소드가 신뢰할 수 있는 결함 펄스 창(ms)
NORMAL_PULSES: dict[str, tuple[tuple[int, int], ...]] = {
    "normal_quiet_supervision": (),
    "normal_compliant_budget_episodes": ((250, 310), (650, 710), (1050, 1110)),
    "normal_episodes_with_benign_jitter": ((300, 360), (900, 960)),
}
#: 정상 스위트의 1 ms 지각 공차 횟수(간격 6 ms ≤ 한계 6 ms)
NORMAL_LATE: dict[str, int] = {
    "normal_quiet_supervision": 2,
    "normal_compliant_budget_episodes": 0,
    "normal_episodes_with_benign_jitter": 2,
}
#: 플라우지빌리티 결함 펄스가 있는 시나리오(에피소드 검출)
PULSE_SCENARIOS: frozenset[str] = frozenset(
    {
        "fdti_overrun_slow_debounce",
        "frti_overrun_actuator_lag",
        "total_ftti_margin_violation",
        "safe_state_transition_stuck",
    }
)
#: 재검증 에피소드(설정 복원 뒤 정상 에피소드 1회)를 두는 시나리오
RETEST_SCENARIOS: frozenset[str] = frozenset(
    {
        "fdti_overrun_slow_debounce",
        "frti_overrun_actuator_lag",
        "total_ftti_margin_violation",
    }
)


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    fault_kind: str
    description: str
    detection: str  # "detected" | "limitation"
    expected_reason: str | None
    window_end_ms: int


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "fdti_overrun_slow_debounce",
        "debounce_config_corruption",
        "플라우지빌리티 디바운스 3→14주기 오염 → FDTI 65~69 ms > 예산 60 ms",
        "detected",
        "fdti_budget_exceeded",
        520,
    ),
    ScenarioSpec(
        "frti_overrun_actuator_lag",
        "actuator_lag_excess",
        "액추에이터 반응 지연 12→45 ms → FRTI 48~49 ms > 예산 40 ms",
        "detected",
        "frti_budget_exceeded",
        520,
    ),
    ScenarioSpec(
        "total_ftti_margin_violation",
        "combined_budget_tight",
        "디바운스 11주기(50~54 ms)·지연 28 ms(31~32 ms) → 합 81~86 ms, 여유 20 ms 미만",
        "detected",
        "ftti_margin_violation",
        520,
    ),
    ScenarioSpec(
        "latent_mpf_undetected",
        "latent_mpf_comparator",
        "플라우지빌리티 비교기 잠재 고착(정상 경로 무영향) → 주기 LFT 가 검출",
        "detected",
        "latent_mpf_detected",
        520,
    ),
    ScenarioSpec(
        "diagnostic_period_too_long",
        "diagnostic_period_drift",
        "플라우지빌리티 진단 주기 5→40 ms → 최대 허용 15 ms 초과",
        "detected",
        "diagnostic_period_too_long",
        520,
    ),
    ScenarioSpec(
        "watchdog_window_miss",
        "watchdog_service_suppressed",
        "워치독 서비스 300 ms 누락 → 20 ms 창 초과",
        "detected",
        "watchdog_window_miss",
        520,
    ),
    ScenarioSpec(
        "safe_state_transition_stuck",
        "safe_state_ack_stuck",
        "안전 상태 전이 승인 고착 → 30 ms 타임아웃(FRTI 예산 40 ms 안)",
        "detected",
        "safe_state_transition_stuck",
        520,
    ),
    ScenarioSpec(
        "crc_e2e_plus_delay_compound",
        "e2e_crc_and_delay",
        "E2E CRC 오류 + 11~17 ms 지연 동시(허용 지연 10 ms)",
        "detected",
        "e2e_crc_delay_violation",
        520,
    ),
    ScenarioSpec(
        "cpu_load_jitter_spike",
        "cpu_load_jitter",
        "CPU 부하 스파이크 4주기 × 3 ms 지각 → 태스크 간격 8 ms > 7 ms",
        "detected",
        "cpu_load_jitter_spike",
        520,
    ),
    ScenarioSpec(
        "priority_inversion_stall",
        "mutex_priority_inversion",
        "저우선 태스크 뮤텍스 점유 35 ms → 안전 태스크 15 ms 초과 정지",
        "detected",
        "priority_inversion_stall",
        520,
    ),
    ScenarioSpec(
        "redundant_path_cut",
        "redundant_path_cut",
        "리던던트 토크 경로 B 절단 → 교차검사 2주기 불일치",
        "detected",
        "redundant_path_cut",
        520,
    ),
    ScenarioSpec(
        "spfm_dc_below_target",
        "spfm_dc_degraded",
        "토크 플라우지빌리티 DC 0.92→0.45 → SPFM 88.26 % < 90 %",
        "detected",
        "spfm_dc_below_target",
        520,
    ),
    ScenarioSpec(
        "common_cause_dual_path_gain_unseen",
        "common_cause_dual_path_gain",
        "두 경로 공통 ×1.07 이득 오차 → 정합 일치·범위 안, 탐지 없이 5.6 % 편향(한계)",
        "limitation",
        None,
        INJECT_END_MS,
    ),
)
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}
LIMITATION_KEY = "common_cause_dual_path_gain_unseen"


@dataclass
class TrialOutcome:
    key: str
    inject: bool
    detected: bool
    latency_ms: float | None
    reason: str | None
    detections: int
    cleared: bool
    cleared_at_ms: int | None
    final_state: str
    recovery_ms: int | None
    checks: dict[str, bool] = field(default_factory=dict)
    bias_pct: float | None = None
    episode_count: int = 0
    violating_episode: dict[str, float] | None = None
    min_spfm_pct: float | None = None


class _Rig:
    """1 ms 틱 가상 안전 제어기 + `FttiBudgetMonitor`."""

    def __init__(self, seed: int, key: str, inject: bool) -> None:
        self.rng = SplitMix64(seed)
        self.key = key
        self.inject = inject
        self.spec = SCENARIO_BY_KEY.get(key)
        self.is_scenario = self.spec is not None
        self.suite = "" if self.is_scenario else key
        self.end_ms = SCENARIO_END_MS if self.is_scenario else NORMAL_END_MS
        self.mon = FttiBudgetMonitor()
        # 위상·잡음 추첨(주입/대조가 같은 순서로 뽑는다)
        self.p = self.rng.randrange(SAFETY_TASK_PERIOD_MS)
        self.q = self.rng.randrange(SAMPLE_PERIOD_MS)
        self.r = self.rng.randrange(DRIVER_CYCLE_MS)
        self.qe = self.rng.randrange(SAMPLE_PERIOD_MS)
        self.lft_phase = self.rng.randrange(LFT_PERIOD_MS)
        self.fmeda_phase = self.rng.randrange(FMEDA_CHECK_PERIOD_MS)
        self.e2e_inj_delay = self.rng.randrange(
            E2E_INJ_DELAY_MIN_MS, E2E_INJ_DELAY_MAX_MS + 1
        )
        self.dc_jitter = [
            self.rng.uniform(-DC_JITTER, DC_JITTER) for _ in range(len(FMEDA_MODES))
        ]
        self.late_sched = self._draw_late_sched()
        # 정적 텔레메트리 상태(틱 루프에서 갱신)
        self.latest_plausible = True
        self.latest_redundant_ok = True
        self.latest_sample_t = -1
        self.t_safe: int | None = None
        self.t_ack: int | None = None
        self._safe_planned_for: int | None = None
        self.lft_fail_seen = False
        self.bias_pct: float | None = None
        # 입력 창·스케줄(전부 미리 만든다)
        self.pulse_windows: list[tuple[int, int]] = self._build_pulses()
        self.task_ticks, self.wdt_ticks, self.diag_ticks = self._build_task_plan()
        self.arrivals = self._build_arrivals()
        self.lft_results = self._build_lft()
        self.fmeda_results = self._build_fmeda()

    # ── 입력 계획 ───────────────────────────────────────────────────────────
    def _draw_late_sched(self) -> list[int]:
        n = NORMAL_LATE.get(self.suite, 0)
        if n <= 0:
            return []
        span = self.end_ms // SAFETY_TASK_PERIOD_MS
        out: set[int] = set()
        for _ in range(n):
            out.add(self.p + SAFETY_TASK_PERIOD_MS * self.rng.randrange(2, span))
        return sorted(out)

    def _build_pulses(self) -> list[tuple[int, int]]:
        if not self.is_scenario:
            return list(NORMAL_PULSES.get(self.suite, ()))
        if not self.inject:
            return []
        if self.key in PULSE_SCENARIOS:
            w = [(FAULT_START_MS, INJECT_END_MS)]
            if self.key in RETEST_SCENARIOS:
                w.append((RETEST_START_MS, RETEST_END_MS))
            return w
        return []

    def _sched_ticks(self) -> list[int]:
        return list(range(self.p, self.end_ms, SAFETY_TASK_PERIOD_MS))

    def _build_task_plan(self) -> tuple[set[int], set[int], set[int]]:
        sched = self._sched_ticks()
        starts = set(sched)
        if not self.is_scenario:
            for s in self.late_sched:
                starts.discard(s)
                if s + 1 < self.end_ms:
                    starts.add(s + 1)
        elif self.inject:
            if self.key == "cpu_load_jitter_spike":
                first = [s for s in sched if s >= FAULT_START_MS][:JITTER_CYCLES]
                for s in first:
                    starts.discard(s)
                    if s + JITTER_LATE_MS < self.end_ms:
                        starts.add(s + JITTER_LATE_MS)
            elif self.key == "priority_inversion_stall":
                for s in sched:
                    if FAULT_START_MS <= s < FAULT_START_MS + STALL_MS:
                        starts.discard(s)
        wdt = set(starts)
        if self.inject and self.key == "watchdog_window_miss":
            wdt = {s for s in wdt if not (FAULT_START_MS <= s < INJECT_END_MS)}
        diag = set(starts)
        if self.inject and self.key == "diagnostic_period_too_long":
            t_svc = FAULT_START_MS - (
                (FAULT_START_MS - self.p) % SAFETY_TASK_PERIOD_MS
            )
            slow = set(range(t_svc + DIAG_SLOW_MS, INJECT_END_MS, DIAG_SLOW_MS))
            diag = {s for s in diag if not (FAULT_START_MS <= s < INJECT_END_MS)}
            diag |= slow
        return starts, wdt, diag

    def _build_arrivals(self) -> dict[int, list[tuple[bool, float]]]:
        out: dict[int, list[tuple[bool, float]]] = {}
        inject_e2e = (
            self.inject and self.key == "crc_e2e_plus_delay_compound"
        )
        for s in range(self.qe, self.end_ms, SAMPLE_PERIOD_MS):
            delay = float(
                self.rng.randrange(
                    E2E_NOMINAL_DELAY_MIN_MS, E2E_NOMINAL_DELAY_MAX_MS + 1
                )
            )
            crc_ok = True
            if inject_e2e and FAULT_START_MS <= s < INJECT_END_MS:
                delay = float(self.e2e_inj_delay)
                crc_ok = False
            a = s + int(delay)
            if a < self.end_ms:
                out.setdefault(a, []).append((crc_ok, delay))
        return out

    def _build_lft(self) -> dict[int, str]:
        out: dict[int, str] = {}
        inject_latent = self.inject and self.key == "latent_mpf_undetected"
        for st in range(self.lft_phase, self.end_ms, LFT_PERIOD_MS):
            res_t = st + LFT_TEST_MS
            if res_t >= self.end_ms:
                break
            failed = inject_latent and FAULT_START_MS <= st < INJECT_END_MS
            out[res_t] = "fail" if failed else "pass"
        return out

    def _build_fmeda(self) -> dict[int, tuple[float, float, float]]:
        nom = compute_fmeda(dc_jitter=self.dc_jitter)
        deg = compute_fmeda(
            dc_overrides={DEGRADED_MODE_KEY: DEGRADED_DC}, dc_jitter=self.dc_jitter
        )
        nom_t = (nom["spfm_pct"], nom["lfm_pct"], nom["pmhf_per_h"])
        deg_t = (deg["spfm_pct"], deg["lfm_pct"], deg["pmhf_per_h"])
        out: dict[int, tuple[float, float, float]] = {}
        inject_dc = self.inject and self.key == "spfm_dc_below_target"
        for c in range(self.fmeda_phase, self.end_ms, FMEDA_CHECK_PERIOD_MS):
            rt = c + FMEDA_COMPUTE_MS
            if rt >= self.end_ms:
                break
            degraded = inject_dc and FAULT_START_MS <= c < INJECT_END_MS
            out[rt] = deg_t if degraded else nom_t
        return out

    # ── 틱 ──────────────────────────────────────────────────────────────────
    def _plausible_at(self, t: int) -> bool:
        for a, b in self.pulse_windows:
            if a <= t < b:
                return False
        return True

    def _redundant_ok_at(self, t: int) -> bool:
        inject_cut = self.inject and self.key == "redundant_path_cut"
        if inject_cut and FAULT_START_MS <= t < INJECT_END_MS:
            return False
        return True

    def _plan_safe_tick(self, req: int) -> int:
        lag: float = float(ACTUATOR_LAG_MS)
        overriding = (
            self.inject
            and self.is_scenario
            and FAULT_START_MS <= req < INJECT_END_MS
        )
        if overriding and self.key == "frti_overrun_actuator_lag":
            lag = LAG_OVERRUN_MS
        elif overriding and self.key == "total_ftti_margin_violation":
            lag = MARGIN_LAG_MS
        if overriding and self.key == "safe_state_transition_stuck":
            return INJECT_END_MS + SAFE_RETRY_MS
        base = req + BUS_MS + int(lag)
        return base + ((self.r - base) % DRIVER_CYCLE_MS)

    def tick(self, t: int) -> None:
        mon = self.mon
        sample_tick = t >= self.q and (t - self.q) % SAMPLE_PERIOD_MS == 0
        if sample_tick:
            self.latest_plausible = self._plausible_at(t)
            self.latest_redundant_ok = self._redundant_ok_at(t)
            self.latest_sample_t = t
        task_tick = t in self.task_ticks
        wdt_service = t in self.wdt_ticks
        diag_run = t in self.diag_ticks
        arrivals = self.arrivals.get(t)
        lft = self.lft_results.get(t, "")
        fmeda = self.fmeda_results.get(t)
        safe_ev = self.t_safe is not None and t == self.t_safe
        if safe_ev:
            self.t_safe = None
        ack_ev = self.t_ack is not None and t == self.t_ack
        if ack_ev:
            self.t_ack = None
        # 디바운스 설정 오염(설정 시나리오만)
        if self.inject and self.key == "fdti_overrun_slow_debounce":
            if t == FAULT_START_MS:
                mon.debounce_cycles = SLOW_DEBOUNCE_CYCLES
            elif t == INJECT_END_MS:
                mon.debounce_cycles = PLAUSIBILITY_DEBOUNCE_CYCLES
        elif self.inject and self.key == "total_ftti_margin_violation":
            if t == FAULT_START_MS:
                mon.debounce_cycles = MARGIN_DEBOUNCE_CYCLES
            elif t == INJECT_END_MS:
                mon.debounce_cycles = PLAUSIBILITY_DEBOUNCE_CYCLES

        mon.step(
            FttiSample(
                t_ms=t,
                task_tick=task_tick,
                wdt_service=wdt_service,
                diag_run=diag_run,
                sample_tick=sample_tick,
                plausible=self.latest_plausible,
                sample_t_ms=self.latest_sample_t,
                redundant_ok=self.latest_redundant_ok,
                e2e_arrivals=tuple(arrivals) if arrivals else (),
                lft_result=lft,
                fmeda=fmeda,
                safe_state_ack=ack_ev,
                safe_state_reached=safe_ev,
            )
        )
        if lft == "fail":
            self.lft_fail_seen = True
        if (
            self.inject
            and self.key == LIMITATION_KEY
            and t == FAULT_START_MS
        ):
            self.bias_pct = TORQUE_NOMINAL_PCT * (COMMON_CAUSE_GAIN - 1.0)
        req = mon.safe_request_t
        if req is not None and req != self._safe_planned_for:
            self._safe_planned_for = req
            self.t_safe = self._plan_safe_tick(req)
            stuck = (
                self.inject
                and self.key == "safe_state_transition_stuck"
                and FAULT_START_MS <= req < INJECT_END_MS
            )
            self.t_ack = self.t_safe if stuck else req + SAFE_STATE_ACK_MS


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & 0xFFFFFFFFFFFFFFFF


def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(median(list(values)), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


def run_trial(key: str, seed: int, inject: bool = True) -> TrialOutcome:
    rig = _Rig(seed=seed, key=key, inject=inject)
    mon = rig.mon
    for t in range(0, rig.end_ms, TICK_MS):
        rig.tick(t)
    dets = mon.detections
    first = dets[0] if dets else None
    spec = SCENARIO_BY_KEY.get(key)
    checks: dict[str, bool] = {}
    if inject and spec is not None and spec.detection == "detected":
        checks = _detected_checks(spec, rig, first, dets)
    elif inject and spec is not None:
        checks = {
            "no_detection": not dets,
            "final_nominal": mon.state is SafetyState.NOMINAL,
            "bias_recorded": rig.bias_pct is not None and rig.bias_pct > 0.0,
        }
    else:
        checks = {
            "control_clean": not dets and mon.state is SafetyState.NOMINAL,
        }
    violated: dict[str, float] | None = None
    for ep in mon.episodes:
        if ep.verdict in BUDGET_REASONS:
            violated = {
                "fdti_ms": float(ep.fdti_ms),
                "frti_ms": float(ep.frti_ms),
                "total_ms": float(ep.total_ms),
                "margin_ms": float(ep.margin_ms),
            }
            break
    latency = float(first.t_ms - FAULT_START_MS) if first is not None else None
    recovery_ms = (
        int(mon.cleared_at_ms - first.t_ms)
        if first is not None and mon.cleared_at_ms is not None
        else None
    )
    return TrialOutcome(
        key=key,
        inject=inject,
        detected=first is not None,
        latency_ms=latency,
        reason=first.reason if first is not None else None,
        detections=len(dets),
        cleared=mon.cleared_at_ms is not None,
        cleared_at_ms=mon.cleared_at_ms,
        final_state=mon.state.value,
        recovery_ms=recovery_ms,
        checks=checks,
        bias_pct=round(rig.bias_pct, 4) if rig.bias_pct is not None else None,
        episode_count=len(mon.episodes),
        violating_episode=violated,
        min_spfm_pct=(
            round(mon.min_spfm_pct, 4)
            if spec is not None and spec.expected_reason == "spfm_dc_below_target"
            else None
        ),
    )


def _detected_checks(
    spec: ScenarioSpec,
    rig: _Rig,
    first: Detection | None,
    dets: Sequence[Detection],
) -> dict[str, bool]:
    mon = rig.mon
    detected = first is not None and first.reason == spec.expected_reason
    if spec.key in RETEST_SCENARIOS:
        violated = any(ep.verdict == spec.expected_reason for ep in mon.episodes)
        compliant = any(ep.verdict == "compliant" for ep in mon.episodes)
        evidence = violated and compliant
    elif spec.key == "latent_mpf_undetected":
        evidence = rig.lft_fail_seen
    elif spec.key == "diagnostic_period_too_long":
        evidence = mon.peak_diag_gap_ms >= DIAG_SLOW_MS
    elif spec.key == "watchdog_window_miss":
        evidence = mon.peak_wdt_gap_ms > WDT_WINDOW_MS
    elif spec.key == "safe_state_transition_stuck":
        evidence = any(ep.verdict == "stuck_attributed" for ep in mon.episodes)
    elif spec.key == "crc_e2e_plus_delay_compound":
        evidence = mon.peak_e2e_delay_ms > E2E_MAX_DELAY_MS
    elif spec.key == "cpu_load_jitter_spike":
        evidence = TASK_JITTER_LIMIT_MS < mon.peak_task_interval_ms <= STALL_LIMIT_MS
    elif spec.key == "priority_inversion_stall":
        evidence = mon.peak_task_interval_ms > STALL_LIMIT_MS
    elif spec.key == "redundant_path_cut":
        evidence = mon.peak_redundant_fail_ticks >= REDUNDANT_DEBOUNCE_TICKS
    elif spec.key == "spfm_dc_below_target":
        evidence = mon.min_spfm_pct < SPFM_TARGET_PCT
    else:
        evidence = True
    return {
        "detected": detected,
        "evidence_ok": evidence,
        "single_episode": len(dets) == 1 and mon.clear_count == 1,
        "cleared": mon.cleared_at_ms is not None,
        "final_nominal": mon.state is SafetyState.NOMINAL,
    }


# ── 정상 감독 블록 ──────────────────────────────────────────────────────────
def _run_normal_once(suite: str, seed: int) -> dict[str, float]:
    rig = _Rig(seed=seed, key=suite, inject=False)
    mon = rig.mon
    for t in range(0, rig.end_ms, TICK_MS):
        rig.tick(t)
    eps = mon.episodes
    return {
        "detections": float(len(mon.detections)),
        "ticks": float(rig.end_ms // TICK_MS),
        "episodes": float(len(eps)),
        "violated_episodes": float(sum(1 for e in eps if e.verdict != "compliant")),
        "peak_task_interval_ms": float(mon.peak_task_interval_ms),
        "peak_wdt_gap_ms": float(mon.peak_wdt_gap_ms),
        "peak_diag_gap_ms": float(mon.peak_diag_gap_ms),
        "peak_e2e_delay_ms": float(mon.peak_e2e_delay_ms),
        "peak_e2e_gap_ms": float(mon.peak_e2e_gap_ms),
        "min_spfm_pct": float(mon.min_spfm_pct),
        "min_lfm_pct": float(mon.min_lfm_pct),
        "max_pmhf_per_h": float(mon.max_pmhf_per_h),
        "peak_fdti_ms": float(max((e.fdti_ms for e in eps), default=0)),
        "peak_frti_ms": float(max((e.frti_ms for e in eps), default=0)),
        "min_margin_ms": float(min((e.margin_ms for e in eps), default=1000)),
        "final_state_ok": 1.0 if mon.state is SafetyState.NOMINAL else 0.0,
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    tot_trials = 0
    tot_fa = 0
    tot_ticks = 0
    tot_episodes = 0
    tot_violated = 0
    peaks: dict[str, float] = {
        "peak_task_interval_ms": 0.0,
        "peak_wdt_gap_ms": 0.0,
        "peak_diag_gap_ms": 0.0,
        "peak_e2e_delay_ms": 0.0,
        "peak_e2e_gap_ms": 0.0,
        "max_pmhf_per_h": 0.0,
        "peak_fdti_ms": 0.0,
        "peak_frti_ms": 0.0,
    }
    mins: dict[str, float] = {
        "min_spfm_pct": 100.0,
        "min_lfm_pct": 100.0,
        "min_margin_ms": 1e9,
    }
    for sidx, suite in enumerate(NORMAL_SUITES):
        fa = 0
        s_ticks = 0
        s_ep = 0
        s_viol = 0
        s_peaks = {k: 0.0 for k in peaks}
        s_mins = {k: 1e9 for k in mins}
        s_mins["min_spfm_pct"] = 100.0
        s_mins["min_lfm_pct"] = 100.0
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, 60 + sidx, trial)
            row = _run_normal_once(suite, seed)
            fa += int(row["detections"] > 0)
            s_ticks += int(row["ticks"])
            s_ep += int(row["episodes"])
            s_viol += int(row["violated_episodes"])
            for k in s_peaks:
                s_peaks[k] = max(s_peaks[k], row[k])
            for k in s_mins:
                s_mins[k] = min(s_mins[k], row[k])
        tot_trials += normal_trials
        tot_fa += fa
        tot_ticks += s_ticks
        tot_episodes += s_ep
        tot_violated += s_viol
        for k in peaks:
            peaks[k] = max(peaks[k], s_peaks[k])
        for k in mins:
            mins[k] = min(mins[k], s_mins[k])
        suites[suite] = {
            "trials": normal_trials,
            "false_alarms": fa,
            "ticks": s_ticks,
            "episodes": s_ep,
            "violated_episodes": s_viol,
            "peak_task_interval_ms": round(s_peaks["peak_task_interval_ms"], 3),
            "peak_wdt_gap_ms": round(s_peaks["peak_wdt_gap_ms"], 3),
            "peak_diag_gap_ms": round(s_peaks["peak_diag_gap_ms"], 3),
            "peak_e2e_delay_ms": round(s_peaks["peak_e2e_delay_ms"], 3),
            "peak_e2e_gap_ms": round(s_peaks["peak_e2e_gap_ms"], 3),
            "min_spfm_pct": round(s_mins["min_spfm_pct"], 4),
            "min_lfm_pct": round(s_mins["min_lfm_pct"], 4),
            "max_pmhf_per_h": round(s_peaks["max_pmhf_per_h"], 12),
            "peak_fdti_ms": round(s_peaks["peak_fdti_ms"], 3),
            "peak_frti_ms": round(s_peaks["peak_frti_ms"], 3),
            "min_margin_ms": round(s_mins["min_margin_ms"], 3),
        }
    return {
        "trials": tot_trials,
        "false_alarms": tot_fa,
        "false_positive_rate_pct": round(100.0 * tot_fa / max(1, tot_trials), 4),
        "wilson95_upper_pct": round(wilson_upper_pct(tot_fa, tot_trials), 4),
        "ticks": tot_ticks,
        "episodes": tot_episodes,
        "violated_episodes": tot_violated,
        "margins": {
            "peak_task_interval_ms": round(peaks["peak_task_interval_ms"], 3),
            "peak_wdt_gap_ms": round(peaks["peak_wdt_gap_ms"], 3),
            "peak_diag_gap_ms": round(peaks["peak_diag_gap_ms"], 3),
            "peak_e2e_delay_ms": round(peaks["peak_e2e_delay_ms"], 3),
            "peak_e2e_gap_ms": round(peaks["peak_e2e_gap_ms"], 3),
            "min_spfm_pct": round(mins["min_spfm_pct"], 4),
            "min_lfm_pct": round(mins["min_lfm_pct"], 4),
            "max_pmhf_per_h": round(peaks["max_pmhf_per_h"], 12),
            "peak_fdti_ms": round(peaks["peak_fdti_ms"], 3),
            "peak_frti_ms": round(peaks["peak_frti_ms"], 3),
            "min_margin_ms": round(mins["min_margin_ms"], 3),
        },
        "suites": suites,
    }


# ── 결함 시나리오 블록 ──────────────────────────────────────────────────────
def _scenario_block(
    spec: ScenarioSpec,
    index: int,
    trials: int,
    base_seed: int,
) -> dict[str, Any]:
    detected_n = 0
    recovered_n = 0
    control_fa = 0
    latencies: list[float] = []
    recovery_list: list[float] = []
    reason_counts: Counter[str] = Counter()
    final_statuses: Counter[str] = Counter()
    check_counts: Counter[str] = Counter()
    check_names: list[str] = []
    verdict_counts: Counter[str] = Counter()
    bias_list: list[float] = []
    spfm_list: list[float] = []
    ep_metrics: dict[str, list[float]] = {
        "fdti_ms": [],
        "frti_ms": [],
        "total_ms": [],
        "margin_ms": [],
    }
    for trial in range(trials):
        seed = _trial_seed(base_seed, index + 2, trial)
        out = run_trial(spec.key, seed, inject=True)
        final_statuses[out.final_state] += 1
        if out.reason is not None:
            reason_counts[out.reason] += 1
        if out.detected:
            detected_n += 1
        if spec.detection == "detected" and out.checks and all(out.checks.values()):
            recovered_n += 1
        if out.latency_ms is not None:
            latencies.append(out.latency_ms)
        if out.recovery_ms is not None:
            recovery_list.append(float(out.recovery_ms))
        for name, ok in out.checks.items():
            if name not in check_names:
                check_names.append(name)
            if ok:
                check_counts[name] += 1
        if out.bias_pct is not None:
            bias_list.append(out.bias_pct)
        if out.min_spfm_pct is not None:
            spfm_list.append(out.min_spfm_pct)
        if out.violating_episode is not None:
            for k in ep_metrics:
                ep_metrics[k].append(out.violating_episode[k])
        # 같은 시드 정상 대조(주입 없음)
        ctrl = run_trial(spec.key, seed, inject=False)
        if ctrl.detected or ctrl.final_state != "nominal":
            control_fa += 1
        if ctrl.reason is not None:
            verdict_counts["control:" + ctrl.reason] += 1
    return {
        "key": spec.key,
        "fault_kind": spec.fault_kind,
        "description": spec.description,
        "detection": spec.detection,
        "expected_reason": spec.expected_reason,
        "injection_start_ms": FAULT_START_MS,
        "injection_end_ms": INJECT_END_MS,
        "window_end_ms": spec.window_end_ms,
        "trials": trials,
        "detected": detected_n,
        "recovered": recovered_n,
        "latency_ms": _latency_stats(latencies),
        "recovery_ms": _latency_stats(recovery_list),
        "reason_counts": dict(sorted(reason_counts.items())),
        "final_status_counts": dict(final_statuses),
        "check_counts": {k: check_counts[k] for k in check_names},
        "violating_episode": {
            k: _latency_stats(v) for k, v in ep_metrics.items() if v
        },
        "bias_pct": _latency_stats(bias_list) if bias_list else None,
        "min_spfm_pct": _latency_stats(spfm_list) if spfm_list else None,
        "control_trials": trials,
        "control_false_alarms": control_fa,
        "control_reason_counts": dict(sorted(verdict_counts.items())),
    }


# ── 벡터·계약 ───────────────────────────────────────────────────────────────
def _vectors() -> dict[str, Any]:
    fmeda_nom = compute_fmeda()
    fmeda_deg = compute_fmeda(dc_overrides={DEGRADED_MODE_KEY: DEGRADED_DC})
    return {
        "budget": {
            "ftti_ms": FTTI_MS,
            "fdti_budget_ms": FDTI_BUDGET_MS,
            "frti_budget_ms": FRTI_BUDGET_MS,
            "min_margin_ms": MIN_MARGIN_MS,
            "margin_limit_ms": MARGIN_LIMIT_MS,
            "budget_sum_ms": FDTI_BUDGET_MS + FRTI_BUDGET_MS,
            "nominal_fdti_wc_ms": worst_case_fdti_ms(),
            "nominal_frti_wc_ms": worst_case_frti_ms(),
            "nominal_total_wc_ms": worst_case_total_ms(),
            "nominal_margin_wc_ms": round(
                FTTI_MS - worst_case_total_ms(), 3
            ),
        },
        "timing": {
            "safety_task_period_ms": SAFETY_TASK_PERIOD_MS,
            "sample_period_ms": SAMPLE_PERIOD_MS,
            "driver_cycle_ms": DRIVER_CYCLE_MS,
            "bus_ms": BUS_MS,
            "actuator_lag_ms": ACTUATOR_LAG_MS,
            "plausibility_debounce_cycles": PLAUSIBILITY_DEBOUNCE_CYCLES,
            "diag_max_dti_ms": DIAG_MAX_DTI_MS,
            "wdt_window_ms": WDT_WINDOW_MS,
            "task_jitter_limit_ms": TASK_JITTER_LIMIT_MS,
            "stall_limit_ms": STALL_LIMIT_MS,
            "safe_state_timeout_ms": SAFE_STATE_TIMEOUT_MS,
            "e2e_timeout_ms": E2E_TIMEOUT_MS,
            "e2e_max_delay_ms": E2E_MAX_DELAY_MS,
            "redundant_debounce_ticks": REDUNDANT_DEBOUNCE_TICKS,
            "lft_period_ms": LFT_PERIOD_MS,
            "lft_test_ms": LFT_TEST_MS,
            "fmeda_check_period_ms": FMEDA_CHECK_PERIOD_MS,
            "recovery_hold_ms": RECOVERY_HOLD_MS,
        },
        "fmeda": {
            "asil_level": "B",
            "mode_count": len(FMEDA_MODES),
            "total_fit": round(fmeda_nom["total_fit"], 3),
            "spf_fit": round(fmeda_nom["spf_fit"], 3),
            "rf_fit": round(fmeda_nom["rf_fit"], 3),
            "mpf_latent_fit": round(fmeda_nom["mpf_latent_fit"], 3),
            "mpf_perceived_fit": round(fmeda_nom["mpf_perceived_fit"], 3),
            "safe_fit": round(fmeda_nom["safe_fit"], 3),
            "spf_residual_fit_nominal": round(fmeda_nom["spf_residual_fit"], 3),
            "latent_residual_fit_nominal": round(
                fmeda_nom["latent_residual_fit"], 3
            ),
            "spfm_pct_nominal": round(fmeda_nom["spfm_pct"], 4),
            "lfm_pct_nominal": round(fmeda_nom["lfm_pct"], 4),
            "pmhf_per_h_nominal": round(fmeda_nom["pmhf_per_h"], 12),
            "spf_residual_fit_degraded": round(fmeda_deg["spf_residual_fit"], 3),
            "spfm_pct_degraded": round(fmeda_deg["spfm_pct"], 4),
            "lfm_pct_degraded": round(fmeda_deg["lfm_pct"], 4),
            "pmhf_per_h_degraded": round(fmeda_deg["pmhf_per_h"], 12),
            "spfm_target_pct": SPFM_TARGET_PCT,
            "lfm_target_pct": LFM_TARGET_PCT,
            "pmhf_target_per_h": PMHF_TARGET_PER_H,
            "degraded_mode_key": DEGRADED_MODE_KEY,
            "degraded_dc": DEGRADED_DC,
            "nominal_dc": 0.92,
            "dc_jitter": DC_JITTER,
        },
        "injection": {
            "fault_start_ms": FAULT_START_MS,
            "inject_ms": INJECT_MS,
            "inject_end_ms": INJECT_END_MS,
            "retest_delay_ms": RETEST_DELAY_MS,
            "retest_pulse_ms": RETEST_PULSE_MS,
            "retest_start_ms": RETEST_START_MS,
            "retest_end_ms": RETEST_END_MS,
            "safe_retry_ms": SAFE_RETRY_MS,
            "slow_debounce_cycles": SLOW_DEBOUNCE_CYCLES,
            "lag_overrun_ms": LAG_OVERRUN_MS,
            "margin_debounce_cycles": MARGIN_DEBOUNCE_CYCLES,
            "margin_lag_ms": MARGIN_LAG_MS,
            "diag_slow_ms": DIAG_SLOW_MS,
            "jitter_late_ms": JITTER_LATE_MS,
            "jitter_cycles": JITTER_CYCLES,
            "stall_ms": STALL_MS,
            "spike_offset_ms": SPIKE_OFFSET_MS,
            "e2e_inj_delay_min_ms": E2E_INJ_DELAY_MIN_MS,
            "e2e_inj_delay_max_ms": E2E_INJ_DELAY_MAX_MS,
            "e2e_nominal_delay_min_ms": E2E_NOMINAL_DELAY_MIN_MS,
            "e2e_nominal_delay_max_ms": E2E_NOMINAL_DELAY_MAX_MS,
            "common_cause_gain": COMMON_CAUSE_GAIN,
            "torque_nominal_pct": TORQUE_NOMINAL_PCT,
            "common_cause_bias_pct": round(
                TORQUE_NOMINAL_PCT * (COMMON_CAUSE_GAIN - 1.0), 4
            ),
        },
    }


def _reason_catalog() -> list[dict[str, str]]:
    return [{"reason": r} for r in REASON_ORDER]


def _config(
    normal_trials: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "tick_ms": TICK_MS,
        "normal_end_ms": NORMAL_END_MS,
        "scenario_end_ms": SCENARIO_END_MS,
        "fault_start_ms": FAULT_START_MS,
        "inject_end_ms": INJECT_END_MS,
        "normal_suites": list(NORMAL_SUITES),
        "thresholds": {
            "ftti_ms": FTTI_MS,
            "fdti_budget_ms": FDTI_BUDGET_MS,
            "frti_budget_ms": FRTI_BUDGET_MS,
            "min_margin_ms": MIN_MARGIN_MS,
            "margin_limit_ms": MARGIN_LIMIT_MS,
            "safety_task_period_ms": float(SAFETY_TASK_PERIOD_MS),
            "sample_period_ms": float(SAMPLE_PERIOD_MS),
            "driver_cycle_ms": float(DRIVER_CYCLE_MS),
            "bus_ms": float(BUS_MS),
            "actuator_lag_ms": float(ACTUATOR_LAG_MS),
            "plausibility_debounce_cycles": float(PLAUSIBILITY_DEBOUNCE_CYCLES),
            "diag_max_dti_ms": DIAG_MAX_DTI_MS,
            "wdt_window_ms": WDT_WINDOW_MS,
            "task_jitter_limit_ms": TASK_JITTER_LIMIT_MS,
            "stall_limit_ms": STALL_LIMIT_MS,
            "safe_state_timeout_ms": SAFE_STATE_TIMEOUT_MS,
            "e2e_timeout_ms": E2E_TIMEOUT_MS,
            "e2e_max_delay_ms": E2E_MAX_DELAY_MS,
            "redundant_debounce_ticks": float(REDUNDANT_DEBOUNCE_TICKS),
            "lft_period_ms": float(LFT_PERIOD_MS),
            "lft_test_ms": float(LFT_TEST_MS),
            "fmeda_check_period_ms": float(FMEDA_CHECK_PERIOD_MS),
            "recovery_hold_ms": float(RECOVERY_HOLD_MS),
            "spfm_target_pct": SPFM_TARGET_PCT,
            "lfm_target_pct": LFM_TARGET_PCT,
            "pmhf_target_per_h": PMHF_TARGET_PER_H,
        },
        "environment": {
            "dc_jitter": DC_JITTER,
            "degraded_dc": DEGRADED_DC,
            "common_cause_gain": COMMON_CAUSE_GAIN,
            "torque_nominal_pct": TORQUE_NOMINAL_PCT,
            "e2e_inj_delay_min_ms": float(E2E_INJ_DELAY_MIN_MS),
            "e2e_inj_delay_max_ms": float(E2E_INJ_DELAY_MAX_MS),
            "e2e_nominal_delay_min_ms": float(E2E_NOMINAL_DELAY_MIN_MS),
            "e2e_nominal_delay_max_ms": float(E2E_NOMINAL_DELAY_MAX_MS),
        },
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 3갈래·결함 12종 + 한계 1종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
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
        "experiment": EXPERIMENT,
        "title": TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(normal_trials, fault_trials, base_seed),
        "vectors": _vectors(),
        "reason_catalog": _reason_catalog(),
        "normal": normal,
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
            "normal_episodes": int(normal["episodes"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="가상 기능안전 FTTI 안전예산·진단 커버리지 결함 주입"
    )
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 틱 {normal['ticks']} · "
        f"에피소드 {normal['episodes']}"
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
            f"{key:36s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"사유 {dict(scn['reason_counts'])} 대조 오탐 "
            f"{scn['control_false_alarms']}"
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
