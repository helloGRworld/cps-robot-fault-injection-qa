"""차량 SW QA #9 — 가상 기능안전(ISO 26262 스타일) FTTI 안전예산·진단 커버리지 모델.

표준 라이브러리만으로 FTTI(Fault Tolerant Time Interval) 예산을 FDTI(결함 검출 시간) +
FRTI(결함 반응 시간) + 설계 여유로 분해하고, 안전 메커니즘의 진단 주기(DTI)·디바운스·
반응 체인(버스 전달 + 액추에이터 지연 + 드라이버 주기 양자화)·워치독 창·E2E(CRC·지연·
타임아웃)·잠재 고장 시험(LFT)·FMEDA 진단 커버리지(DC)를 하나의 감독기
`FttiBudgetMonitor` 로 묶은 합성 모델이다.

  · 예산: FTTI 100 ms = FDTI 예산 60 ms + FRTI 예산 40 ms, 설계 여유 최소 20 ms
    → FDTI + FRTI ≤ 80 ms 여야 여유가 남는다.
  · FMEDA: 합성 결함 목록 12종(SPF 7 · RF 1 · MPF 잠재 2 · MPF 인지 1 · Safe 1)의
    고장률(FIT)과 DC 로 SPFM·LFM·PMHF 를 계산한다(ASIL B 목표 SPFM ≥ 90 %, LFM ≥ 60 %,
    PMHF < 1e-7 /h).

실제 차량·ISO 26262 인증·FMEDA 실측이 아니며, 임계·고장률·환경 상수는 모두 합성 값이다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

# ── 시간 상수(합성 값, ms) ──────────────────────────────────────────────────
TICK_MS = 1
SAFETY_TASK_PERIOD_MS = 5
SAMPLE_PERIOD_MS = 2
DRIVER_CYCLE_MS = 2
BUS_MS = 3
ACTUATOR_LAG_MS = 12

FTTI_MS = 100.0
FDTI_BUDGET_MS = 60.0
FRTI_BUDGET_MS = 40.0
MIN_MARGIN_MS = 20.0
MARGIN_LIMIT_MS = FTTI_MS - MIN_MARGIN_MS

PLAUSIBILITY_DEBOUNCE_CYCLES = 3
DIAG_MAX_DTI_MS = 15.0
WDT_WINDOW_MS = 20.0
TASK_JITTER_LIMIT_MS = 7.0
STALL_LIMIT_MS = 15.0
SAFE_STATE_TIMEOUT_MS = 30.0
SAFE_STATE_ACK_MS = 2
E2E_TIMEOUT_MS = 20.0
E2E_MAX_DELAY_MS = 10.0
REDUNDANT_DEBOUNCE_TICKS = 2
LFT_PERIOD_MS = 50
LFT_TEST_MS = 2
FMEDA_CHECK_PERIOD_MS = 20
FMEDA_COMPUTE_MS = 1
RECOVERY_HOLD_MS = 100
RECOVERY_HOLD_TICKS = RECOVERY_HOLD_MS // TICK_MS

# ── FMEDA 목표(ASIL B 스타일, 합성) ─────────────────────────────────────────
ASIL_LEVEL = "B"
SPFM_TARGET_PCT = 90.0
LFM_TARGET_PCT = 60.0
PMHF_TARGET_PER_H = 1e-7
FIT_PER_H = 1e-9

#: 탐지 사유 17종 — 앞이 우선순위다(같은 틱에 여러 조건이 참이면 앞의 사유를 래치).
REASON_ORDER: tuple[str, ...] = (
    "watchdog_window_miss",
    "priority_inversion_stall",
    "cpu_load_jitter_spike",
    "diagnostic_period_too_long",
    "e2e_message_timeout",
    "e2e_crc_error",
    "e2e_delay_exceeded",
    "e2e_crc_delay_violation",
    "redundant_path_cut",
    "safe_state_transition_stuck",
    "fdti_budget_exceeded",
    "frti_budget_exceeded",
    "ftti_margin_violation",
    "latent_mpf_detected",
    "spfm_dc_below_target",
    "lfm_below_target",
    "pmhf_above_target",
)

#: 예산 위반 사유 3종(에피소드 판정).
BUDGET_REASONS: frozenset[str] = frozenset(
    {"fdti_budget_exceeded", "frti_budget_exceeded", "ftti_margin_violation"}
)


class SafetyState(StrEnum):
    """감독기 래치 상태."""

    NOMINAL = "nominal"
    ACTIVE = "active"


def worst_case_fdti_ms(
    debounce_cycles: int = PLAUSIBILITY_DEBOUNCE_CYCLES,
    task_period_ms: int = SAFETY_TASK_PERIOD_MS,
) -> float:
    """디바운스 최악 검출 시간 — (디바운스−1)×주기 + 태스크 정렬 지연(주기−1)."""
    return float((debounce_cycles - 1) * task_period_ms + (task_period_ms - 1))


def worst_case_frti_ms(actuator_lag_ms: float = ACTUATOR_LAG_MS) -> float:
    """반응 최악 시간 — 버스 전달 + 액추에이터 지연 + 드라이버 주기 양자화(주기−1)."""
    return float(BUS_MS + actuator_lag_ms + (DRIVER_CYCLE_MS - 1))


def worst_case_total_ms(
    debounce_cycles: int = PLAUSIBILITY_DEBOUNCE_CYCLES,
    actuator_lag_ms: float = ACTUATOR_LAG_MS,
) -> float:
    return worst_case_fdti_ms(debounce_cycles) + worst_case_frti_ms(actuator_lag_ms)


# ── FMEDA(합성 결함 목록) ───────────────────────────────────────────────────
@dataclass(frozen=True)
class FaultMode:
    """합성 FMEDA 결함 모드 한 줄."""

    key: str
    description: str
    category: str  # "SPF" | "RF" | "MPF_latent" | "MPF_perceived" | "safe"
    fit: float
    mechanism: str
    dc: float  # SPF·RF: 안전 메커니즘 DC, MPF_latent: 잠재 고장 시험 DC, 그 외 0.0


FMEDA_MODES: tuple[FaultMode, ...] = (
    FaultMode(
        "torque_sensor_drift",
        "토크 센서 드리프트(단일 채널)",
        "SPF",
        120.0,
        "torque_plausibility",
        0.92,
    ),
    FaultMode(
        "torque_adc_stuck",
        "토크 ADC 고착",
        "SPF",
        80.0,
        "adc_reference_check",
        0.92,
    ),
    FaultMode(
        "torque_can_crc_corruption",
        "토크 CAN 메시지 CRC 오염",
        "SPF",
        60.0,
        "e2e_crc",
        0.99,
    ),
    FaultMode(
        "torque_can_message_delay",
        "토크 CAN 메시지 지연",
        "SPF",
        40.0,
        "e2e_timeout",
        0.95,
    ),
    FaultMode(
        "cpu_register_corruption",
        "CPU 레지스터 비트 오염",
        "SPF",
        50.0,
        "cpu_lockstep",
        0.99,
    ),
    FaultMode(
        "safety_task_hang",
        "안전 태스크 정지",
        "SPF",
        30.0,
        "watchdog",
        0.99,
    ),
    FaultMode(
        "torque_cmd_path_stuck",
        "토크 명령 경로 고착",
        "SPF",
        25.0,
        "redundant_path_crosscheck",
        0.90,
    ),
    FaultMode(
        "sensor_supply_short",
        "센서 공급 레일 단락",
        "RF",
        10.0,
        "none",
        0.0,
    ),
    FaultMode(
        "plausibility_comparator_stuck",
        "플라우지빌리티 비교기 잠재 고착",
        "MPF_latent",
        15.0,
        "lifecycle_lft",
        0.95,
    ),
    FaultMode(
        "watchdog_clock_drift",
        "워치독 클록 드리프트",
        "MPF_latent",
        10.0,
        "lifecycle_lft",
        0.90,
    ),
    FaultMode(
        "shared_adc_reference_drift",
        "공유 ADC 레퍼런스 드리프트",
        "MPF_perceived",
        12.0,
        "perceived",
        0.0,
    ),
    FaultMode(
        "mcu_power_loss_safe",
        "MCU 전원 상실(안전 상태)",
        "safe",
        300.0,
        "safe",
        0.0,
    ),
)


def compute_fmeda(
    dc_overrides: dict[str, float] | None = None,
    dc_jitter: Sequence[float] | None = None,
) -> dict[str, float]:
    """합성 FMEDA 표로 SPFM·LFM·PMHF 를 계산한다.

    · SPFM = 1 − (Σ_SPF λ·(1−DC) + Σ_RF λ) / Σ_전체 λ
    · LFM  = 1 − Σ_latent λ·(1−DC_LFT) / (Σ_latent λ + Σ_perceived λ)
    · PMHF(/h) = (Σ_SPF 잔여 + Σ_RF + Σ_latent 잔여) × 1e-9
    """
    total = 0.0
    spf_fit = 0.0
    rf_fit = 0.0
    latent_fit = 0.0
    perceived_fit = 0.0
    safe_fit = 0.0
    spf_residual = 0.0
    latent_residual = 0.0
    for idx, mode in enumerate(FMEDA_MODES):
        total += mode.fit
        dc = mode.dc
        if dc_overrides is not None and mode.key in dc_overrides:
            dc = dc_overrides[mode.key]
        if dc_jitter is not None:
            dc = min(1.0, max(0.0, dc + dc_jitter[idx]))
        if mode.category == "SPF":
            spf_fit += mode.fit
            spf_residual += mode.fit * (1.0 - dc)
        elif mode.category == "RF":
            rf_fit += mode.fit
        elif mode.category == "MPF_latent":
            latent_fit += mode.fit
            latent_residual += mode.fit * (1.0 - dc)
        elif mode.category == "MPF_perceived":
            perceived_fit += mode.fit
        else:
            safe_fit += mode.fit
    spfm_pct = 100.0 * (1.0 - (spf_residual + rf_fit) / total)
    lfm_pct = 100.0 * (1.0 - latent_residual / (latent_fit + perceived_fit))
    pmhf_per_h = (spf_residual + rf_fit + latent_residual) * FIT_PER_H
    return {
        "total_fit": total,
        "spf_fit": spf_fit,
        "rf_fit": rf_fit,
        "mpf_latent_fit": latent_fit,
        "mpf_perceived_fit": perceived_fit,
        "safe_fit": safe_fit,
        "spf_residual_fit": spf_residual,
        "latent_residual_fit": latent_residual,
        "spfm_pct": spfm_pct,
        "lfm_pct": lfm_pct,
        "pmhf_per_h": pmhf_per_h,
    }


# ── 모니터 입출력 ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class FttiSample:
    """1 ms 틱에 감독기가 받는 이벤트·텔레메트리 스냅샷(합성)."""

    t_ms: int
    task_tick: bool = False
    wdt_service: bool = False
    diag_run: bool = False
    sample_tick: bool = False
    plausible: bool = True
    sample_t_ms: int = -1
    redundant_ok: bool = True
    e2e_arrivals: tuple[tuple[bool, float], ...] = ()
    lft_result: str = ""
    fmeda: tuple[float, float, float] | None = None
    safe_state_ack: bool = False
    safe_state_reached: bool = False


@dataclass(frozen=True)
class Detection:
    t_ms: int
    reason: str


@dataclass(frozen=True)
class EpisodeResult:
    """한 결함 에피소드의 FTTI 예산 분해 결과."""

    t_fault_ms: int
    t_detect_ms: int
    t_safe_ms: int
    fdti_ms: int
    frti_ms: int
    total_ms: int
    margin_ms: int
    verdict: str  # "compliant" | 예산 위반 사유 | "stuck_attributed"


class FttiBudgetMonitor:
    """가상 기능안전 FTTI 예산·진단 커버리지 감독기.

    매 틱 `step()` 을 호출하면 텔레메트리에서 규칙 조건을 갱신하고, 위반이 없을 때
    처음 위반이 뜨면 사유를 래치(latch)한다. 래치 중에는 같은 사유의 조건이
    `RECOVERY_HOLD_MS`(100 ms) 연속 사라져야 복구한다.

    결함 에피소드는 플라우지빌리티 진단(`diag_run`)의 디바운스로 검출 시각을 잡고,
    안전 상태 도달(`safe_state_reached`)에서 FDTI·FRTI·총합·여유를 계산해 예산과
    비교한다. `debounce_cycles` 는 설정 오염 시나리오가 바꿀 수 있는 값이다.
    """

    def __init__(self, debounce_cycles: int = PLAUSIBILITY_DEBOUNCE_CYCLES) -> None:
        self.debounce_cycles = debounce_cycles
        # 에피소드 상태
        self.in_episode = False
        self.ep_t_fault: int | None = None
        self.ep_debounce = 0
        self.ep_t_detect: int | None = None
        self.ep_evaluated = False
        self.ep_stuck_flagged = False
        self.safe_request_t: int | None = None
        self.safe_reached = False
        self.safe_ack_received = False
        self.episode_violation = False
        self.episode_violation_reason: str | None = None
        self.episodes: list[EpisodeResult] = []
        # 텔레메트리 상태
        self.latest_plausible = True
        self.latest_sample_t: int | None = None
        self.pending_bad_sample_t: int | None = None
        self.latest_redundant_ok = True
        self.last_task_t: int | None = None
        self.last_task_interval: int | None = None
        self.last_wdt_t: int | None = None
        self.last_diag_t: int | None = None
        self.last_diag_gap: int | None = None
        self.last_e2e_t: int | None = None
        self.last_e2e_class: str | None = None
        self.last_lft_passed: bool | None = None
        self.last_spfm_pct: float | None = None
        self.last_lfm_pct: float | None = None
        self.last_pmhf_per_h: float | None = None
        self.redundant_fail_ticks = 0
        # 래치
        self.state = SafetyState.NOMINAL
        self.active_reason: str | None = None
        self.engaged_at_ms: int | None = None
        self.cleared_at_ms: int | None = None
        self.clear_count = 0
        self.clean_ticks = 0
        self.detections: list[Detection] = []
        # 정상 여유 관찰용 피크
        self.peak_task_interval_ms = 0
        self.peak_wdt_gap_ms = 0
        self.peak_diag_gap_ms = 0
        self.peak_e2e_delay_ms = 0.0
        self.peak_e2e_gap_ms = 0
        self.peak_redundant_fail_ticks = 0
        self.min_spfm_pct = 100.0
        self.min_lfm_pct = 100.0
        self.max_pmhf_per_h = 0.0

    # ── 이벤트 처리 ─────────────────────────────────────────────────────────
    def step(self, s: FttiSample) -> None:
        t = s.t_ms
        if s.sample_tick:
            self.latest_plausible = s.plausible
            self.latest_sample_t = s.sample_t_ms if s.sample_t_ms >= 0 else t
            self.latest_redundant_ok = s.redundant_ok
            if s.plausible:
                self.pending_bad_sample_t = None
            elif self.pending_bad_sample_t is None:
                self.pending_bad_sample_t = self.latest_sample_t

        if s.task_tick:
            if self.last_task_t is not None:
                interval = t - self.last_task_t
                self.last_task_interval = interval
                if interval > self.peak_task_interval_ms:
                    self.peak_task_interval_ms = interval
            self.last_task_t = t
            if s.wdt_service:
                if self.last_wdt_t is not None:
                    wgap_s = t - self.last_wdt_t
                    if wgap_s > self.peak_wdt_gap_ms:
                        self.peak_wdt_gap_ms = wgap_s
                self.last_wdt_t = t
            if self.latest_redundant_ok:
                self.redundant_fail_ticks = 0
            else:
                self.redundant_fail_ticks += 1
                if self.redundant_fail_ticks > self.peak_redundant_fail_ticks:
                    self.peak_redundant_fail_ticks = self.redundant_fail_ticks

        if s.diag_run:
            if self.last_diag_t is not None:
                gap = t - self.last_diag_t
                self.last_diag_gap = gap
                if gap > self.peak_diag_gap_ms:
                    self.peak_diag_gap_ms = gap
            self.last_diag_t = t
            self._on_plausibility_check(t)

        for crc_ok, delay in s.e2e_arrivals:
            if self.last_e2e_t is not None:
                gap_e = t - self.last_e2e_t
                if gap_e > self.peak_e2e_gap_ms:
                    self.peak_e2e_gap_ms = gap_e
            self.last_e2e_t = t
            if delay > self.peak_e2e_delay_ms:
                self.peak_e2e_delay_ms = delay
            crc_bad = not crc_ok
            delay_bad = delay > E2E_MAX_DELAY_MS
            if crc_bad and delay_bad:
                self.last_e2e_class = "e2e_crc_delay_violation"
            elif crc_bad:
                self.last_e2e_class = "e2e_crc_error"
            elif delay_bad:
                self.last_e2e_class = "e2e_delay_exceeded"
            else:
                self.last_e2e_class = None

        if s.lft_result:
            self.last_lft_passed = s.lft_result == "pass"

        if s.fmeda is not None:
            spfm, lfm, pmhf = s.fmeda
            self.last_spfm_pct = spfm
            self.last_lfm_pct = lfm
            self.last_pmhf_per_h = pmhf
            if spfm < self.min_spfm_pct:
                self.min_spfm_pct = spfm
            if lfm < self.min_lfm_pct:
                self.min_lfm_pct = lfm
            if pmhf > self.max_pmhf_per_h:
                self.max_pmhf_per_h = pmhf

        if s.safe_state_ack and self.safe_request_t is not None:
            self.safe_ack_received = True

        if s.safe_state_reached:
            self._on_safe_state(t)

        if self.last_wdt_t is not None:
            wgap = t - self.last_wdt_t
            if wgap > self.peak_wdt_gap_ms:
                self.peak_wdt_gap_ms = wgap

        violation = self._first_violation(t)
        if (
            violation == "safe_state_transition_stuck"
            and self.in_episode
            and self.ep_t_detect is not None
            and not self.ep_evaluated
        ):
            self.ep_stuck_flagged = True

        if self.state is SafetyState.NOMINAL:
            if violation is not None:
                self._engage(t, violation)
        else:
            if self._active_condition(self.active_reason or "", t):
                self.clean_ticks = 0
            else:
                self.clean_ticks += 1
                if self.clean_ticks >= RECOVERY_HOLD_TICKS:
                    self._release(t)

    # ── 에피소드 상태 기계 ──────────────────────────────────────────────────
    def _on_plausibility_check(self, t: int) -> None:
        if not self.latest_plausible:
            if not self.in_episode:
                self.in_episode = True
                if self.pending_bad_sample_t is not None:
                    self.ep_t_fault = self.pending_bad_sample_t
                elif self.latest_sample_t is not None:
                    self.ep_t_fault = self.latest_sample_t
                else:
                    self.ep_t_fault = t
                self.ep_debounce = 0
                self.ep_t_detect = None
                self.ep_evaluated = False
                self.ep_stuck_flagged = False
            if self.ep_t_detect is None:
                self.ep_debounce += 1
                if self.ep_debounce >= self.debounce_cycles:
                    self.ep_t_detect = t
                    self.safe_request_t = t
                    self.safe_reached = False
                    self.safe_ack_received = False
        elif self.in_episode:
            if self.ep_t_detect is not None and not self.ep_evaluated:
                return  # 반응이 아직 진행 중 — 에피소드를 유지한다
            self._close_episode()

    def _close_episode(self) -> None:
        self.in_episode = False
        self.ep_t_fault = None
        self.ep_debounce = 0
        self.ep_t_detect = None
        self.ep_evaluated = False
        self.ep_stuck_flagged = False

    def _on_safe_state(self, t: int) -> None:
        if self.safe_request_t is None:
            return
        self.safe_reached = True
        self.safe_ack_received = True
        self.safe_request_t = None
        if not self.in_episode or self.ep_t_detect is None or self.ep_evaluated:
            return
        t_fault = self.ep_t_fault if self.ep_t_fault is not None else self.ep_t_detect
        fdti = self.ep_t_detect - t_fault
        frti = t - self.ep_t_detect
        total = t - t_fault
        margin = int(FTTI_MS) - total
        if self.ep_stuck_flagged:
            verdict = "stuck_attributed"
        elif fdti > FDTI_BUDGET_MS:
            verdict = "fdti_budget_exceeded"
        elif frti > FRTI_BUDGET_MS:
            verdict = "frti_budget_exceeded"
        elif total > MARGIN_LIMIT_MS:
            verdict = "ftti_margin_violation"
        else:
            verdict = "compliant"
        self.episodes.append(
            EpisodeResult(
                t_fault_ms=t_fault,
                t_detect_ms=self.ep_t_detect,
                t_safe_ms=t,
                fdti_ms=fdti,
                frti_ms=frti,
                total_ms=total,
                margin_ms=margin,
                verdict=verdict,
            )
        )
        if verdict in BUDGET_REASONS:
            self.episode_violation = True
            self.episode_violation_reason = verdict
        elif verdict == "compliant":
            self.episode_violation = False
            self.episode_violation_reason = None
        self.ep_evaluated = True
        if self.latest_plausible:
            self._close_episode()

    # ── 규칙 조건 ───────────────────────────────────────────────────────────
    def _first_violation(self, t: int) -> str | None:
        """우선순위 순으로 첫 위반 사유를 돌려준다(없으면 None)."""
        lw = self.last_wdt_t
        if lw is not None and t - lw > WDT_WINDOW_MS:
            return "watchdog_window_miss"
        lt = self.last_task_t
        if lt is not None and t - lt > STALL_LIMIT_MS:
            return "priority_inversion_stall"
        iv = self.last_task_interval
        if iv is not None and iv > STALL_LIMIT_MS:
            return "priority_inversion_stall"
        if iv is not None and TASK_JITTER_LIMIT_MS < iv <= STALL_LIMIT_MS:
            return "cpu_load_jitter_spike"
        dg = self.last_diag_gap
        if dg is not None and dg > DIAG_MAX_DTI_MS:
            return "diagnostic_period_too_long"
        ec = self.last_e2e_class
        if ec is not None:
            return ec
        le = self.last_e2e_t
        if le is not None and t - le > E2E_TIMEOUT_MS:
            return "e2e_message_timeout"
        if self.redundant_fail_ticks >= REDUNDANT_DEBOUNCE_TICKS:
            return "redundant_path_cut"
        sr = self.safe_request_t
        if (
            sr is not None
            and not self.safe_reached
            and not self.safe_ack_received
            and t - sr > SAFE_STATE_TIMEOUT_MS
        ):
            return "safe_state_transition_stuck"
        if self.episode_violation and self.episode_violation_reason is not None:
            return self.episode_violation_reason
        if self.last_lft_passed is False:
            return "latent_mpf_detected"
        sp = self.last_spfm_pct
        if sp is not None:
            if sp < SPFM_TARGET_PCT:
                return "spfm_dc_below_target"
            lp = self.last_lfm_pct
            if lp is not None and lp < LFM_TARGET_PCT:
                return "lfm_below_target"
            pm = self.last_pmhf_per_h
            if pm is not None and pm > PMHF_TARGET_PER_H:
                return "pmhf_above_target"
        return None

    def _active_condition(self, reason: str, t: int) -> bool:
        """래치된 사유의 조건이 지금도 참인지(복구 판정)."""
        if reason == "watchdog_window_miss":
            return self.last_wdt_t is not None and t - self.last_wdt_t > WDT_WINDOW_MS
        if reason == "priority_inversion_stall":
            if self.last_task_t is not None and t - self.last_task_t > STALL_LIMIT_MS:
                return True
            return (
                self.last_task_interval is not None
                and self.last_task_interval > STALL_LIMIT_MS
            )
        if reason == "cpu_load_jitter_spike":
            return (
                self.last_task_interval is not None
                and TASK_JITTER_LIMIT_MS < self.last_task_interval <= STALL_LIMIT_MS
            )
        if reason == "diagnostic_period_too_long":
            dg = self.last_diag_gap
            return dg is not None and dg > DIAG_MAX_DTI_MS
        if reason in ("e2e_crc_error", "e2e_delay_exceeded", "e2e_crc_delay_violation"):
            return self.last_e2e_class == reason
        if reason == "e2e_message_timeout":
            return self.last_e2e_t is not None and t - self.last_e2e_t > E2E_TIMEOUT_MS
        if reason == "redundant_path_cut":
            return self.redundant_fail_ticks >= REDUNDANT_DEBOUNCE_TICKS
        if reason == "safe_state_transition_stuck":
            return (
                self.safe_request_t is not None
                and not self.safe_reached
                and not self.safe_ack_received
                and t - self.safe_request_t > SAFE_STATE_TIMEOUT_MS
            )
        if reason in BUDGET_REASONS:
            return self.episode_violation and self.episode_violation_reason == reason
        if reason == "latent_mpf_detected":
            return self.last_lft_passed is False
        if reason == "spfm_dc_below_target":
            sp = self.last_spfm_pct
            return sp is not None and sp < SPFM_TARGET_PCT
        if reason == "lfm_below_target":
            return self.last_lfm_pct is not None and self.last_lfm_pct < LFM_TARGET_PCT
        if reason == "pmhf_above_target":
            return (
                self.last_pmhf_per_h is not None
                and self.last_pmhf_per_h > PMHF_TARGET_PER_H
            )
        return False

    def _engage(self, t: int, reason: str) -> None:
        self.state = SafetyState.ACTIVE
        self.active_reason = reason
        self.engaged_at_ms = t
        self.clean_ticks = 0
        self.detections.append(Detection(t_ms=t, reason=reason))

    def _release(self, t: int) -> None:
        self.state = SafetyState.NOMINAL
        self.active_reason = None
        self.cleared_at_ms = t
        self.clear_count += 1
        self.clean_ticks = 0


# ── 유틸 ────────────────────────────────────────────────────────────────────
class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    _MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.state = seed & self._MASK

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & self._MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self._MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self._MASK
        return z ^ (z >> 31)

    def randrange(self, start: int, stop: int | None = None) -> int:
        """0 이상 stop 미만(또는 start 이상 stop 미만) 정수 균등."""
        if stop is None:
            stop = start
            start = 0
        span = stop - start
        if span <= 0:
            raise ValueError("empty range")
        return start + int((self.next_u64() >> 11) % span)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))


def median(values: Sequence[float]) -> float:
    """중앙값(짝수 개면 가운데 두 값의 평균)."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("빈 목록의 중앙값은 없다")
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def wilson_upper_pct(k: int, n: int, z: float = 1.96) -> float:
    """Wilson 95 % 구간의 상한(백분율) — 0/n 에서도 상한을 준다."""
    if n <= 0:
        return 100.0
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return min(1.0, center + half) * 100.0
