"""차량 SW QA #6 — 가상 차량 전원 모드 상태머신 (SLEEP/OFF/ACC/IGN/CRANK/RUN/SHUTDOWN).

표준 라이브러리만으로 전원 모드 상태기(`PowerController`)와 전이 검증·안전 복구
감독 로직을 만든다. 실제 차량·BCM/ECU·AUTOSAR EcuM/BswM 스택 실측이 아니며 적합성
인증도 아니다. 가상 시계 상수(ms)는 합성 값이다.

    · 상태 7개: SLEEP · OFF · ACC · IGN · CRANK · RUN · SHUTDOWN
    · 허용 전이 14개(`LEGAL_EDGES`) — 그 밖의 전이 요청은 거부하고 `illegal_transition`
      으로 기록한 뒤 순서 있는 종료 경로(RUN→ACC→OFF→SHUTDOWN→SLEEP)로 복구한다.
    · 감독(supervisor) 검사: 크랭크 저전압(9.0 V 미만 2표본), IGN 채터(20 ms 안 두 번째
      전이), ACC 키프얼라이브 초과(30 s + 유예 500 ms), 재시작 뒤 복원 모드(OFF 외
      금지),
      SHUTDOWN 배수 지연(500 ms), NM 슬립 Ack 타임아웃(100 ms), NVM 플러시 누락(더티
      그림자), 웨이크업-슬립 경합(경합 창에서 버려진 웨이크), 글리치 웨이크(5 ms 미만
      펄스), 주행/후진 중 종료 요청 지연, RUN 전압/전압 센서 교차검사(허용 0.5 V).

결함 스위치(`faults`)는 컨트롤러 동작을 일부러 망가뜨리는 주입으로, 감독 검사가
그것을 탐지하고 안전 복구하는지 재는다.

    from experiments.vehicle_sw.power_state_machine.power_fsm import (
        PowerController, InputEvent, InputKind, PowerState,
    )
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from enum import Enum

# ── 가상 시계 상수(ms) — 합성 값 ────────────────────────────────────────────
WAKE_DEBOUNCE_MS = 5.0
WAKE_LATCH_MS = 50.0
IGN_DEBOUNCE_MS = 20.0
ACC_KEEPALIVE_MS = 30_000.0
ACC_SUPERVISOR_MARGIN_MS = 500.0
CRANK_MAX_MS = 1_500.0
CRANK_BROWNOUT_V = 9.0
CRANK_BROWNOUT_SAMPLES = 2
CRANK_RETRY_V = 12.0
CRANK_RETRY_COOLDOWN_MS = 500.0
CRANK_RETRY_RECHECK_MS = 100.0
CRANK_MAX_RETRIES = 3
SHUTDOWN_TIMEOUT_MS = 500.0
NM_SLEEP_ACK_TIMEOUT_MS = 100.0
NM_RETRY_BACKOFF_MS = 150.0
BOOT_CHECK_MS = 20.0
RUN_VOLT_MIN = 11.5
RUN_VOLT_MAX = 15.0
VOLT_SENSOR_TOLERANCE_V = 0.5
SAFE_GEARS: tuple[str, ...] = ("P", "N")

#: 컨트롤러 결함 스위치 — 전원 상태기 동작을 망가뜨리는 주입
CONTROLLER_FAULTS: tuple[str, ...] = (
    "wakeup_sleep_race",
    "missing_ign_debounce",
    "acc_keepalive_timeout_bypass",
    "double_wakeup_reentry",
    "nvm_flush_skipped_on_sleep",
)

#: 감독이 남기는 탐지 사유 코드
FAULT_REASONS: tuple[str, ...] = (
    "illegal_transition",
    "crank_brownout",
    "wakeup_sleep_race",
    "shutdown_drain_timeout",
    "ign_chatter",
    "acc_keepalive_bypass",
    "duplicate_wakeup",
    "nm_sleep_ack_timeout",
    "wrong_mode_restore",
    "phantom_wakeup_rejected",
    "unsafe_shutdown_deferred",
    "nvm_flush_missing",
    "voltage_sensor_mismatch",
    "run_voltage_out_of_range",
    "crank_timeout",
)

REASON_MEANINGS: dict[str, str] = {
    "illegal_transition": "허용 전이 표 밖 전이 요청 거부(예: RUN→SLEEP)",
    "crank_brownout": "CRANK 중 배터리 전압 9.0 V 미만 2표본 → 크랭크 중단·재시도",
    "wakeup_sleep_race": "SLEEP 확정 직전 경합에서 버려진 웨이크를 되살려 OFF 로 복귀",
    "shutdown_drain_timeout": "SHUTDOWN 500 ms 초과 → 강제 SLEEP(방전 방지)",
    "ign_chatter": "20 ms 안 두 번째 IGN 전이 → 전이 동결 뒤 정착 레벨로 정규화",
    "acc_keepalive_bypass": "ACC 30 s+500 ms 초과 → 강제 종료 경로로 SLEEP",
    "duplicate_wakeup": "웨이크 래치 50 ms 안 중복 웨이크 → 재진입 차단(초기화 1회)",
    "nm_sleep_ack_timeout": "NM 슬립 Ack 100 ms 타임아웃 → SHUTDOWN 중단·OFF 뒤 재시도",
    "wrong_mode_restore": "재시작 뒤 OFF 외 모드 복원 → OFF 로 강제 안전 복원",
    "phantom_wakeup_rejected": "5 ms 미만 웨이크 글리치 → 상태 유지(SLEEP)",
    "unsafe_shutdown_deferred": "후진/주행 중 종료 요청 → 정차·P/N 까지 보류",
    "nvm_flush_missing": "더티 상태로 SLEEP 진입 → OFF 로 깨워 실제 플러시 뒤 재진입",
    "voltage_sensor_mismatch": "ADC 전압과 CAN 전압 차 허용 0.5 V 초과",
    "run_voltage_out_of_range": "RUN 중 전압이 11.5~15.0 V 밖",
    "crank_timeout": "CRANK 1,500 ms 안에 시동 실패 → IGN 복귀",
}


class PowerState(Enum):
    """가상 차량 전원 모드 7개."""

    SLEEP = "SLEEP"
    OFF = "OFF"
    ACC = "ACC"
    IGN = "IGN"
    CRANK = "CRANK"
    RUN = "RUN"
    SHUTDOWN = "SHUTDOWN"


STATE_ORDER: tuple[str, ...] = tuple(state.value for state in PowerState)

#: 허용 전이 14개 — 이 표에 없는 전이 요청은 전이 검증에서 거부한다.
LEGAL_EDGES: frozenset[tuple[PowerState, PowerState]] = frozenset(
    {
        (PowerState.SLEEP, PowerState.OFF),
        (PowerState.OFF, PowerState.ACC),
        (PowerState.OFF, PowerState.SHUTDOWN),
        (PowerState.ACC, PowerState.OFF),
        (PowerState.ACC, PowerState.IGN),
        (PowerState.ACC, PowerState.SHUTDOWN),
        (PowerState.IGN, PowerState.ACC),
        (PowerState.IGN, PowerState.CRANK),
        (PowerState.CRANK, PowerState.RUN),
        (PowerState.CRANK, PowerState.IGN),
        (PowerState.RUN, PowerState.ACC),
        (PowerState.RUN, PowerState.IGN),
        (PowerState.SHUTDOWN, PowerState.SLEEP),
        (PowerState.SHUTDOWN, PowerState.OFF),
    }
)

#: 전이 검증에서 반드시 거부돼야 하는 대표 비허용 쌍
ILLEGAL_EXAMPLES: tuple[tuple[PowerState, PowerState], ...] = (
    (PowerState.RUN, PowerState.SLEEP),
    (PowerState.SLEEP, PowerState.RUN),
    (PowerState.OFF, PowerState.SLEEP),
    (PowerState.ACC, PowerState.RUN),
    (PowerState.CRANK, PowerState.SLEEP),
    (PowerState.SHUTDOWN, PowerState.RUN),
)


class InputKind(Enum):
    """컨트롤러로 들어오는 입력 종류."""

    WAKE_HIGH = "WAKE_HIGH"
    WAKE_LOW = "WAKE_LOW"
    ACC_ON = "ACC_ON"
    ACC_OFF = "ACC_OFF"
    IGN_HIGH = "IGN_HIGH"
    IGN_LOW = "IGN_LOW"
    CRANK_REQ = "CRANK_REQ"
    DIRECT_SLEEP_REQ = "DIRECT_SLEEP_REQ"
    SHUTDOWN_REQ = "SHUTDOWN_REQ"
    VOLTAGE = "VOLTAGE"
    CAN_VOLTAGE = "CAN_VOLTAGE"
    ENGINE_STARTED = "ENGINE_STARTED"
    FLUSH_DONE = "FLUSH_DONE"
    NM_ACK = "NM_ACK"
    GEAR_SPEED = "GEAR_SPEED"
    WATCHDOG_RESET = "WATCHDOG_RESET"


class ActionKind(Enum):
    """컨트롤러가 환경으로 내는 요청."""

    START_FLUSH = "START_FLUSH"
    NM_SLEEP_REQ = "NM_SLEEP_REQ"


@dataclass(frozen=True)
class InputEvent:
    """시각 t(ms) 에 들어온 입력 하나. num 은 전압·속도, text 는 기어·복원 모드."""

    kind: InputKind
    t: float
    num: float = 0.0
    text: str = ""


@dataclass(frozen=True)
class Detection:
    """감독이 남긴 탐지 하나."""

    code: str
    t: float
    detail: str = ""


@dataclass(frozen=True)
class Transition:
    """상태 전이 하나. kind 는 edge(허용) 또는 reset_safe(재시작 안전 복원)."""

    t: float
    old: PowerState
    new: PowerState
    reason: str
    kind: str = "edge"


@dataclass(frozen=True)
class Action:
    """환경으로 내는 요청 하나. `detail` 은 시도 번호 등."""

    kind: ActionKind
    t: float
    detail: str = ""


def is_legal(old: PowerState, new: PowerState) -> bool:
    """허용 전이 표에 있는지."""
    return (old, new) in LEGAL_EDGES


class PowerController:
    """가상 차량 전원 모드 상태기 + 전이 검증·안전 복구 감독.

    `faults` 에 컨트롤러 결함 스위치가 있으면 해당 동작을 일부러 망가뜨린다.
    감독 검사(탐지·복구)는 결함 여부와 별개로 항상 켜져 있다.
    """

    def __init__(self, *, faults: frozenset[str] = frozenset()) -> None:
        self.faults = faults
        self.t = 0.0
        self.state = PowerState.SLEEP

        # 기록
        self.transitions: list[Transition] = []
        self.detections: list[Detection] = []
        self.actions: list[Action] = []

        # 타이머 힙 (deadline, seq, tag, detail)
        self._timers: list[tuple[float, int, str, str]] = []
        self._seq = 0

        # 웨이크 라인
        self.wake_level_raw = False
        self.wake_stable = False
        self.wake_raw_since: float | None = None
        self.last_wake_accept_t: float | None = None
        self._wake_edge_dropped = False

        # IGN 라인·디바운스
        self.ign_raw_level = 0
        self.ign_raw_since: float | None = None
        self.last_ign_transition_t: float | None = None
        self.chatter_hold_until: float | None = None
        self._hold_last_edge = 0.0
        self.ign_flips = 0
        self.chatter_bursts = 0
        self.ign_hold_settles = 0

        # 차량 상태·전압
        self.gear = "P"
        self.speed = 0.0
        self.voltage = 12.6
        self.can_voltage = 12.6
        self._crank_low_samples = 0

        # ACC
        self.acc_since: float | None = None
        self.primary_keepalive_due: float | None = None

        # 크랭크
        self.crank_attempts = 0
        self.brownout_aborts = 0
        self.crank_retry_count = 0
        self.crank_retry_due: float | None = None
        self._crank_started: float | None = None

        # SHUTDOWN·NVM
        self.shutdown_since: float | None = None
        self.flush_requested = False
        self.flush_done = False
        self.nm_ack = False
        self.nm_attempts = 0
        self.shutdown_forced = False
        self.nm_retry_count = 0
        self.nm_retry_due: float | None = None
        self.dirty_shadow = True
        self.recovery_wait_off = False

        # 복구·보류 카운터
        self.deferred_shutdown = False
        self.deferred_ign_off = False
        self.rejected_illegal = 0
        self.wake_inits = 0
        self.accepted_wakes = 0
        self.wake_race_replays = 0
        self.keepalive_bypass_recoveries = 0
        self.flush_recoveries = 0
        self.drain_forced_sleeps = 0
        self.sleep_entries = 0
        self.safe_restores = 0
        self.reinit_required = False
        self.post_reset = False
        self._reset_t = 0.0
        self.unsafe_run_off = 0

    # ── 타이머 ────────────────────────────────────────────────────────────
    def _schedule(self, deadline: float, tag: str, detail: str = "") -> None:
        self._seq += 1
        heapq.heappush(self._timers, (deadline, self._seq, tag, detail))

    def next_timer(self) -> float:
        """다음 내부 타이머 만기 시각(없으면 inf)."""
        return self._timers[0][0] if self._timers else math.inf

    def advance(self, t: float) -> None:
        """시각 t 까지 만기인 내부 타이머를 차례로 처리한다."""
        while self._timers and self._timers[0][0] <= t + 1e-9:
            deadline, _seq, tag, detail = heapq.heappop(self._timers)
            self.t = max(self.t, deadline)
            self._fire(tag, detail, deadline)
        self.t = max(self.t, t)

    def _fire(self, tag: str, detail: str, deadline: float) -> None:
        if tag == "wake_debounce":
            if (
                self.wake_level_raw
                and self.wake_raw_since is not None
                and abs(self.wake_raw_since + WAKE_DEBOUNCE_MS - deadline) < 1e-6
            ):
                self._on_wake_accepted()
        elif tag == "ign_debounce":
            if (
                self.ign_raw_since is not None
                and abs(self.ign_raw_since - float(detail)) < 1e-6
            ):
                self._apply_ign_level(self.ign_raw_level)
        elif tag == "ign_hold_settle":
            if self.chatter_hold_until is not None and abs(
                self._hold_last_edge - float(detail)
            ) < 1e-6:
                self.chatter_hold_until = None
                self.ign_hold_settles += 1
                self._apply_ign_level(self.ign_raw_level)
        elif tag == "acc_keepalive":
            if (
                self.state is PowerState.ACC
                and self.acc_since is not None
                and abs(self.acc_since - float(detail)) < 1e-6
            ):
                self._begin_orderly_shutdown("keepalive_timeout")
        elif tag == "acc_overstay":
            if (
                self.state is PowerState.ACC
                and self.acc_since is not None
                and abs(self.acc_since - float(detail)) < 1e-6
            ):
                overstay = self.t - self.acc_since
                self.keepalive_bypass_recoveries += 1
                self._detect("acc_keepalive_bypass", f"overstay={overstay:.0f}ms")
                self._begin_orderly_shutdown("keepalive_bypass_recovery")
        elif tag == "crank_deadline":
            if (
                self.state is PowerState.CRANK
                and self._crank_started is not None
                and abs(self._crank_started - float(detail)) < 1e-6
            ):
                elapsed = self.t - self._crank_started
                self._detect("crank_timeout", f"crank={elapsed:.0f}ms")
                self._request(PowerState.IGN, "crank_timeout_abort")
        elif tag == "crank_retry":
            if (
                self.state is PowerState.IGN
                and self.crank_retry_due is not None
                and abs(self.crank_retry_due - deadline) < 1e-6
            ):
                if (
                    self.ign_raw_level == 1
                    and self.voltage >= CRANK_RETRY_V
                    and self.crank_retry_count < CRANK_MAX_RETRIES
                ):
                    self.crank_retry_count += 1
                    self._request(PowerState.CRANK, "crank_retry")
                else:
                    self.crank_retry_due = self.t + CRANK_RETRY_RECHECK_MS
                    self._schedule(self.crank_retry_due, "crank_retry", f"{self.t:.3f}")
        elif tag == "shutdown_timeout":
            if (
                self.state is PowerState.SHUTDOWN
                and self.shutdown_since is not None
                and abs(self.shutdown_since - float(detail)) < 1e-6
                and not (self.flush_done and self.nm_ack)
            ):
                self.shutdown_forced = True
                self.drain_forced_sleeps += 1
                self._detect(
                    "shutdown_drain_timeout",
                    f"flush_done={int(self.flush_done)} nm_ack={int(self.nm_ack)}",
                )
                self._request(PowerState.SLEEP, "drain_timeout_force")
        elif tag == "nm_ack_timeout":
            if (
                self.state is PowerState.SHUTDOWN
                and self.shutdown_since is not None
                and abs(self.shutdown_since - float(detail)) < 1e-6
                and not self.nm_ack
            ):
                self.nm_retry_count += 1
                self._detect("nm_sleep_ack_timeout", f"attempt={self.nm_attempts}")
                self._request(PowerState.OFF, "nm_abort")
                self.nm_retry_due = self.t + NM_RETRY_BACKOFF_MS
                self._schedule(self.nm_retry_due, "nm_retry", f"{self.t:.3f}")
        elif tag == "nm_retry":
            if (
                self.state is PowerState.OFF
                and self.nm_retry_due is not None
                and abs(self.nm_retry_due - deadline) < 1e-6
            ):
                self._begin_orderly_shutdown("nm_retry")
        elif tag == "boot_check":
            if abs(self._reset_t - float(detail)) < 1e-6:
                self.post_reset = False
                if self.state is not PowerState.OFF:
                    self.safe_restores += 1
                    self._detect("wrong_mode_restore", f"restored={self.state.value}")
                    self._apply(PowerState.OFF, "safe_restore", kind="reset_safe")

    # ── 입력 처리 ─────────────────────────────────────────────────────────
    def handle_input(self, ev: InputEvent) -> None:
        """입력 하나를 시각 ev.t 에 처리한다."""
        self.t = max(self.t, ev.t)
        kind = ev.kind
        if kind is InputKind.WAKE_HIGH:
            self._on_wake_high()
        elif kind is InputKind.WAKE_LOW:
            self._on_wake_low()
        elif kind is InputKind.ACC_ON:
            self._on_acc_on()
        elif kind is InputKind.ACC_OFF:
            self._on_acc_off()
        elif kind is InputKind.IGN_HIGH:
            self._on_ign_edge(1)
        elif kind is InputKind.IGN_LOW:
            self._on_ign_edge(0)
        elif kind is InputKind.CRANK_REQ:
            self._on_crank_req()
        elif kind is InputKind.DIRECT_SLEEP_REQ:
            self._request(PowerState.SLEEP, "direct_sleep_req")
        elif kind is InputKind.SHUTDOWN_REQ:
            self._on_shutdown_req()
        elif kind is InputKind.VOLTAGE:
            self._on_voltage(ev.num)
        elif kind is InputKind.CAN_VOLTAGE:
            self.can_voltage = ev.num
        elif kind is InputKind.ENGINE_STARTED:
            if self.state is PowerState.CRANK:
                self._request(PowerState.RUN, "engine_started")
        elif kind is InputKind.FLUSH_DONE:
            self._on_flush_done()
        elif kind is InputKind.NM_ACK:
            self._on_nm_ack()
        elif kind is InputKind.GEAR_SPEED:
            self._on_gear_speed(ev.text or "P", ev.num)
        elif kind is InputKind.WATCHDOG_RESET:
            self._on_watchdog_reset(ev.text)

    def _detect(self, code: str, detail: str = "") -> None:
        self.detections.append(Detection(code, self.t, detail))

    def _safe_to_stop(self) -> bool:
        return self.speed <= 0.0 and self.gear in SAFE_GEARS

    # ── 웨이크 라인 ───────────────────────────────────────────────────────
    def _on_wake_high(self) -> None:
        self.wake_level_raw = True
        self.wake_raw_since = self.t
        self._wake_edge_dropped = False
        if (
            "wakeup_sleep_race" in self.faults
            and self.state is PowerState.SHUTDOWN
            and (self.flush_done or self.nm_ack)
        ):
            # 결함: SLEEP 확정 직전 경합 창에서 들어온 웨이크를 버린다
            self._wake_edge_dropped = True
            return
        self._schedule(self.t + WAKE_DEBOUNCE_MS, "wake_debounce", f"{self.t:.3f}")

    def _on_wake_low(self) -> None:
        was_high = self.wake_level_raw
        self.wake_level_raw = False
        if (
            was_high
            and self.wake_raw_since is not None
            and self.t - self.wake_raw_since < WAKE_DEBOUNCE_MS
            and not self.wake_stable
        ):
            pulse = self.t - self.wake_raw_since
            self._detect("phantom_wakeup_rejected", f"pulse={pulse:.2f}ms")
        self.wake_raw_since = None
        self.wake_stable = False

    def _on_wake_accepted(self) -> None:
        self._wake_edge_dropped = False
        self.wake_stable = True
        duplicate = (
            self.last_wake_accept_t is not None
            and self.t - self.last_wake_accept_t < WAKE_LATCH_MS
        )
        if duplicate:
            if "double_wakeup_reentry" in self.faults:
                dt = self.t - (self.last_wake_accept_t or self.t)
                self._detect("duplicate_wakeup", f"dt={dt:.1f}ms")
            return
        self.last_wake_accept_t = self.t
        self.accepted_wakes += 1
        self.wake_inits += 1
        if self.state is PowerState.SLEEP:
            self._request(PowerState.OFF, "wake")
        elif self.state is PowerState.SHUTDOWN:
            self._request(PowerState.OFF, "wake_abort")

    # ── 스위치·신호 ───────────────────────────────────────────────────────
    def _on_acc_on(self) -> None:
        if self.state is PowerState.OFF:
            self._request(PowerState.ACC, "acc_on")

    def _on_acc_off(self) -> None:
        if self.state is PowerState.ACC:
            self._request(PowerState.OFF, "acc_off")

    def _on_ign_edge(self, level: int) -> None:
        if self.ign_raw_level == level:
            return
        self.ign_raw_level = level
        self.ign_raw_since = self.t
        if self.chatter_hold_until is not None:
            # 채터 보류 중: 원시 레벨만 갱신하고 정착 타이머를 민다
            self._hold_last_edge = self.t
            self._schedule(self.t + IGN_DEBOUNCE_MS, "ign_hold_settle", f"{self.t:.3f}")
            return
        if "missing_ign_debounce" in self.faults:
            self._apply_ign_level(level)  # 결함: 디바운스 없이 즉시 전이
        else:
            self._schedule(self.t + IGN_DEBOUNCE_MS, "ign_debounce", f"{self.t:.3f}")

    def _apply_ign_level(self, level: int) -> None:
        if level == 1:
            if self.state is PowerState.ACC:
                if self._ign_transition_check():
                    return
                self.ign_flips += 1
                self._request(PowerState.IGN, "ign_on")
        else:
            if self.state is PowerState.IGN:
                if self._ign_transition_check():
                    return
                self.ign_flips += 1
                self._request(PowerState.ACC, "ign_off")
            elif self.state is PowerState.RUN:
                if self._safe_to_stop():
                    self._request(PowerState.ACC, "ign_off")
                else:
                    self.deferred_ign_off = True

    def _ign_transition_check(self) -> bool:
        """20 ms 안 두 번째 IGN 전이면 채터로 기록하고 전이를 동결한다(True)."""
        if self.chatter_hold_until is not None:
            return True
        if (
            self.last_ign_transition_t is not None
            and self.t - self.last_ign_transition_t < IGN_DEBOUNCE_MS
        ):
            self.chatter_bursts += 1
            dt = self.t - self.last_ign_transition_t
            self._detect("ign_chatter", f"dt={dt:.1f}ms")
            self.chatter_hold_until = self.t + IGN_DEBOUNCE_MS
            self._hold_last_edge = self.t
            self._schedule(self.t + IGN_DEBOUNCE_MS, "ign_hold_settle", f"{self.t:.3f}")
            return True
        self.last_ign_transition_t = self.t
        return False

    def _on_crank_req(self) -> None:
        if self.state is PowerState.IGN:
            self._request(PowerState.CRANK, "crank_req")

    def _on_shutdown_req(self) -> None:
        if self.state in (
            PowerState.RUN,
            PowerState.IGN,
            PowerState.ACC,
            PowerState.OFF,
        ):
            self._begin_orderly_shutdown("shutdown_req")

    def _on_voltage(self, value: float) -> None:
        self.voltage = value
        if self.state is PowerState.CRANK:
            if value < CRANK_BROWNOUT_V:
                self._crank_low_samples += 1
                if self._crank_low_samples >= CRANK_BROWNOUT_SAMPLES:
                    self._crank_low_samples = 0
                    self.brownout_aborts += 1
                    self._detect("crank_brownout", f"{value:.1f}V")
                    self._request(PowerState.IGN, "crank_abort")
            else:
                self._crank_low_samples = 0
        elif self.state is PowerState.RUN:
            if not (RUN_VOLT_MIN <= value <= RUN_VOLT_MAX):
                self._detect("run_voltage_out_of_range", f"{value:.1f}V")
            if abs(value - self.can_voltage) > VOLT_SENSOR_TOLERANCE_V:
                self._detect(
                    "voltage_sensor_mismatch",
                    f"adc={value:.1f} can={self.can_voltage:.1f}",
                )

    def _on_flush_done(self) -> None:
        self.dirty_shadow = False
        if (
            self.state is PowerState.SHUTDOWN
            and self.flush_requested
            and not self.flush_done
        ):
            self.flush_done = True
            self._maybe_commit_sleep()
        elif self.state is PowerState.OFF and self.recovery_wait_off:
            self.recovery_wait_off = False
            self._begin_orderly_shutdown("flush_recovery")

    def _on_nm_ack(self) -> None:
        if self.state is PowerState.SHUTDOWN and not self.nm_ack:
            self.nm_ack = True
            self._maybe_commit_sleep()

    def _maybe_commit_sleep(self) -> None:
        if (
            self.state is PowerState.SHUTDOWN
            and self.flush_done
            and self.nm_ack
            and not self.shutdown_forced
        ):
            self._request(PowerState.SLEEP, "shutdown_complete")

    def _on_gear_speed(self, gear: str, speed: float) -> None:
        self.gear = gear
        self.speed = speed
        if self.state is PowerState.RUN and self._safe_to_stop():
            if self.deferred_shutdown:
                self.deferred_shutdown = False
                self._begin_orderly_shutdown("deferred_shutdown_resume")
            if self.deferred_ign_off:
                self.deferred_ign_off = False
                self._request(PowerState.ACC, "ign_off")

    def _on_watchdog_reset(self, restored_text: str) -> None:
        restored = PowerState(restored_text) if restored_text else PowerState.OFF
        self._timers.clear()
        self.wake_level_raw = False
        self.wake_raw_since = None
        self.wake_stable = False
        self._wake_edge_dropped = False
        self.ign_raw_level = 0
        self.ign_raw_since = None
        self.last_ign_transition_t = None
        self.chatter_hold_until = None
        self.acc_since = None
        self.primary_keepalive_due = None
        self.crank_retry_due = None
        self._crank_started = None
        self.shutdown_since = None
        self.flush_requested = False
        self.flush_done = False
        self.nm_ack = False
        self.shutdown_forced = False
        self.deferred_shutdown = False
        self.deferred_ign_off = False
        self.recovery_wait_off = False
        self.last_wake_accept_t = None
        self.dirty_shadow = True
        self.state = restored
        self.post_reset = True
        self.reinit_required = True
        self._reset_t = self.t
        self._schedule(self.t + BOOT_CHECK_MS, "boot_check", f"{self._reset_t:.3f}")

    # ── 전이 요청·적용 ────────────────────────────────────────────────────
    def _request(self, new: PowerState, reason: str) -> bool:
        old = self.state
        if new is old:
            return False
        legal = (old, new) in LEGAL_EDGES
        if (
            legal
            and new is PowerState.SLEEP
            and old is PowerState.SHUTDOWN
            and not (self.flush_done and self.nm_ack)
            and not self.shutdown_forced
        ):
            legal = False
        if legal:
            self._apply(new, reason)
            return True
        self.rejected_illegal += 1
        self._detect("illegal_transition", f"{old.value}->{new.value}")
        if (
            new is PowerState.SLEEP
            and old is not PowerState.SLEEP
            and old is not PowerState.SHUTDOWN
        ):
            self._begin_orderly_shutdown("illegal_sleep_recovery")
        return False

    def _begin_orderly_shutdown(self, reason: str = "orderly_shutdown") -> None:
        if self.state in (PowerState.SLEEP, PowerState.SHUTDOWN, PowerState.CRANK):
            return
        if self.state is PowerState.RUN and not self._safe_to_stop():
            if not self.deferred_shutdown:
                self.deferred_shutdown = True
                self._detect(
                    "unsafe_shutdown_deferred",
                    f"gear={self.gear} speed={self.speed:g}",
                )
            return
        for _ in range(4):
            st = self.state
            if st in (PowerState.RUN, PowerState.IGN):
                self._request(PowerState.ACC, reason)
            elif st is PowerState.ACC:
                self._request(PowerState.OFF, reason)
            elif st is PowerState.OFF:
                self._request(PowerState.SHUTDOWN, reason)
                break
            else:
                break

    def _apply(self, new: PowerState, reason: str, *, kind: str = "edge") -> None:
        old = self.state
        self.state = new
        self.transitions.append(Transition(self.t, old, new, reason, kind))
        if old is PowerState.RUN and new is PowerState.ACC and not self._safe_to_stop():
            self.unsafe_run_off += 1
        if new in (
            PowerState.ACC,
            PowerState.IGN,
            PowerState.CRANK,
            PowerState.RUN,
        ):
            self.dirty_shadow = True
        if new is PowerState.OFF:
            self._on_enter_off()
        elif new is PowerState.ACC:
            self._on_enter_acc()
        elif new is PowerState.IGN:
            self._on_enter_ign(reason)
        elif new is PowerState.CRANK:
            self._on_enter_crank()
        elif new is PowerState.RUN:
            self._on_enter_run()
        elif new is PowerState.SHUTDOWN:
            self._on_enter_shutdown()
        elif new is PowerState.SLEEP:
            self._on_enter_sleep()

    def _on_enter_off(self) -> None:
        self.acc_since = None
        self.primary_keepalive_due = None
        self.crank_retry_due = None
        self.shutdown_since = None
        self.flush_requested = False
        self.flush_done = False
        self.nm_ack = False
        self.shutdown_forced = False

    def _on_enter_acc(self) -> None:
        self.acc_since = self.t
        if "acc_keepalive_timeout_bypass" in self.faults:
            self.primary_keepalive_due = None  # 결함: 1차 키프얼라이브 타이머 우회
        else:
            self.primary_keepalive_due = self.t + ACC_KEEPALIVE_MS
            self._schedule(
                self.primary_keepalive_due,
                "acc_keepalive",
                f"{self.acc_since:.3f}",
            )
        self._schedule(
            self.t + ACC_KEEPALIVE_MS + ACC_SUPERVISOR_MARGIN_MS,
            "acc_overstay",
            f"{self.acc_since:.3f}",
        )

    def _on_enter_ign(self, reason: str) -> None:
        self.acc_since = None
        self.primary_keepalive_due = None
        self.crank_retry_due = None
        if reason == "crank_abort":
            self.crank_retry_due = self.t + CRANK_RETRY_COOLDOWN_MS
            self._schedule(self.crank_retry_due, "crank_retry", f"{self.t:.3f}")

    def _on_enter_crank(self) -> None:
        self.crank_attempts += 1
        self._crank_low_samples = 0
        self._crank_started = self.t
        self.crank_retry_due = None
        self._schedule(self.t + CRANK_MAX_MS, "crank_deadline", f"{self.t:.3f}")

    def _on_enter_run(self) -> None:
        self.crank_retry_due = None
        self.deferred_ign_off = False

    def _on_enter_shutdown(self) -> None:
        self.shutdown_since = self.t
        self.shutdown_forced = False
        self.nm_ack = False
        self.flush_requested = False
        self.flush_done = False
        if "nvm_flush_skipped_on_sleep" in self.faults:
            self.flush_done = True  # 결함: 플러시를 건너뛰고 완료로 보고
        elif self.dirty_shadow:
            self.flush_requested = True
            self.actions.append(Action(ActionKind.START_FLUSH, self.t))
        else:
            self.flush_done = True
        self.nm_attempts += 1
        self.actions.append(
            Action(ActionKind.NM_SLEEP_REQ, self.t, str(self.nm_attempts))
        )
        self._schedule(
            self.t + NM_SLEEP_ACK_TIMEOUT_MS, "nm_ack_timeout", f"{self.t:.3f}"
        )
        self._schedule(
            self.t + SHUTDOWN_TIMEOUT_MS, "shutdown_timeout", f"{self.t:.3f}"
        )

    def _on_enter_sleep(self) -> None:
        self.sleep_entries += 1
        self.acc_since = None
        self.primary_keepalive_due = None
        self.shutdown_since = None
        forced = self.shutdown_forced
        self.shutdown_forced = False
        if self.dirty_shadow and not forced:
            # 감독: 더티인데 플러시 없이 SLEEP 진입 → 깨워서 실제 플러시 뒤 재진입
            self.flush_recoveries += 1
            self.recovery_wait_off = True
            self._detect("nvm_flush_missing", "dirty_before_sleep")
            self._apply(PowerState.OFF, "flush_recovery_wake")
            self.flush_requested = True
            self.actions.append(Action(ActionKind.START_FLUSH, self.t))
            return
        if self._wake_edge_dropped and self.wake_level_raw:
            # 감독: SLEEP 확정 경합에서 버려진 웨이크를 되살린다
            self._wake_edge_dropped = False
            self.wake_race_replays += 1
            self.wake_stable = True
            self._detect("wakeup_sleep_race", "wake_dropped_at_sleep_commit")
            self._request(PowerState.OFF, "wake_race_replay")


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

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))

    def randint(self, low: int, high: int) -> int:
        """폐구간 [low, high] 정수."""
        return low + int(self.next_u64() % (high - low + 1))


def median(values: list[float]) -> float:
    """중앙값(짝수 개면 가운데 두 값의 평균)."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("빈 목록의 중앙값은 없다")
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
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
