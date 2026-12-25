"""차량 SW QA #8 — 가상 차량 HIL 센서/액추에이터 플라우지빌리티 모니터(합성).

표준 라이브러리만으로 12비트 ADC 감각 채널(가속 페달 이중 채널 APS1·APS2 ·
브레이크 페달 BPP · 스로틀 피드백 TPS)과 4륜 휠 스피드 펄스 카운트 · 조향각(SAS) ·
ADC 샘플 시각을 CAN 스타일 8바이트 프레임으로 부호화하고, 경계값(레일 단락·동작
범위)·변화율 한계·이중 채널 정합·채널 고착·브레이크/가속 겹침 · 브레이크 스위치
히스테리시스와 채터링 디바운스 · 액추에이터 추종(고착·지연) · 휠 스피드 고착 ·
앞뒤 축 불일치 · 조향각-요 래이트 정합 · ADC 표본 나이(stale)를 감독하는
`HilSensorMonitor` 를 제공한다.

실제 차량·ADC 하드웨어·dSPACE/NI HIL 장비·ISO 26262 인증 실측이 아니며 임계와
환경 상수는 모두 개인 학습용 합성 값이다.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import StrEnum

# ── 시간·ADC 기준 ────────────────────────────────────────────────────────────
TICK_MS = 10
ADC_MAX = 4095
ADC_VREF_MV = 5000.0
ADC_LSB_MV = ADC_VREF_MV / ADC_MAX

#: 동작 범위와 레일(단락) 경계 — mV
OPERATING_MIN_MV = 200.0
OPERATING_MAX_MV = 4800.0
RAIL_LOW_MV = 100.0
RAIL_HIGH_MV = 4900.0

#: 아날로그 채널 전달 특성(mV = 0% 기준 + %당 mV)
APS1_ZERO_MV = 500.0
APS1_MV_PER_PCT = 40.0
APS2_ZERO_MV = 250.0
APS2_MV_PER_PCT = 20.0
BPP_ZERO_MV = 500.0
BPP_MV_PER_PCT = 40.0
TPS_ZERO_MV = 500.0
TPS_MV_PER_PCT = 40.0

#: 이중 채널·변화율·글리치·고착
DUAL_CHANNEL_TOL_PCT = 3.0
DUAL_CHANNEL_DEBOUNCE_TICKS = 3
FROZEN_CHANNEL_TICKS = 10
FROZEN_CHANNEL_OTHER_DELTA_PCT = 3.0
RATE_LIMIT_PCT_PER_TICK = 25.0
GLITCH_DEVIATION_PCT = 35.0
GLITCH_DEV_RAW = int(round(GLITCH_DEVIATION_PCT / 100.0 * ADC_MAX))
GLITCH_WINDOW = 3

#: 브레이크 스위치 히스테리시스·디바운스·채터
BRAKE_SWITCH_ON_PCT = 12.0
BRAKE_SWITCH_OFF_PCT = 5.0
BRAKE_SWITCH_DEBOUNCE_TICKS = 2
CHATTER_WINDOW_MS = 100
CHATTER_TRANSITIONS = 4

#: 브레이크/가속 겹침
OVERLAP_APP_PCT = 20.0
OVERLAP_BPP_PCT = 20.0
OVERLAP_DEBOUNCE_TICKS = 5

#: 액추에이터 추종
ACTUATOR_ERROR_PCT = 10.0
ACTUATOR_STUCK_TICKS = 10
ACTUATOR_LAG_TICKS = 25
ACTUATOR_STATIC_WINDOW_TICKS = 16
ACTUATOR_STATIC_PCT = 1.0
ACTUATOR_GRACE_MS = 600

#: ADC 표본 나이
STALE_ADC_AGE_MS = 50

#: 휠 스피드(펄스 카운트) — 96 이빨 · 바퀴 둘레 2.0 m · 100 ms 창
WHEEL_TEETH = 96
TIRE_CIRCUMFERENCE_M = 2.0
WHEEL_WINDOW_MS = 100
WHEEL_FRAME_MS = 50
WHEEL_KMH_PER_COUNT = (
    (TIRE_CIRCUMFERENCE_M / WHEEL_TEETH) / (WHEEL_WINDOW_MS / 1000.0) * 3.6
)
WHEEL_FREEZE_FRAMES = 5
WHEEL_FREEZE_PARTNER_DELTA_KMH = 2.25
WHEEL_AXLE_TOL_KMH = 4.0
WHEEL_CHECK_DEBOUNCE_FRAMES = 2
STEER_TOL_KMH = 3.0
STEER_MIN_SPEED_KMH = 10.0
TRACK_M = 1.6
WHEELBASE_M = 2.75

#: 복구 홀드오프
RECOVERY_HOLD_MS = 300
RECOVERY_HOLD_TICKS = RECOVERY_HOLD_MS // TICK_MS

# ── CAN 스타일 프레임 ID ────────────────────────────────────────────────────
FRAME_ID_PEDAL = 0x310
FRAME_ID_THROTTLE_STEER = 0x311
FRAME_ID_WHEEL = 0x312
FRAME_ID_ADC_STATUS = 0x313

ANALOG_CHANNELS: tuple[str, ...] = ("aps1", "aps2", "bpp", "tps")

# ── 탐지 사유·안전 동작 ─────────────────────────────────────────────────────
REASON_ORDER: tuple[str, ...] = (
    "stale_adc_sample_age",
    "adc_short_to_ground",
    "adc_short_to_battery",
    "adc_out_of_range",
    "rate_of_change_limit_exceed",
    "sensor_frozen_open_circuit",
    "dual_channel_drift_mismatch",
    "implausible_brake_accel_overlap",
    "hysteresis_chatter_fault",
    "actuator_stuck_command",
    "actuator_feedback_lag",
    "sensor_freeze_while_moving",
    "wheel_speed_axle_mismatch",
    "steering_angle_mismatch",
)


class FaultAction(StrEnum):
    """탐지 뒤 차량이 취하는 안전 동작(합성 정책)."""

    NONE = "none"
    TORQUE_CUT = "torque_cut"
    LIMP_HOME = "limp_home"
    DEGRADE_SPEED_LIMIT = "degrade_speed_limit"
    SENSOR_TIMEOUT_HOLD = "sensor_timeout_hold"
    FILTERED_NO_ACTION = "filtered_no_action"


class FaultState(StrEnum):
    NORMAL = "normal"
    ACTIVE = "active"


REASON_ACTION: dict[str, FaultAction] = {
    "stale_adc_sample_age": FaultAction.SENSOR_TIMEOUT_HOLD,
    "adc_short_to_ground": FaultAction.TORQUE_CUT,
    "adc_short_to_battery": FaultAction.TORQUE_CUT,
    "adc_out_of_range": FaultAction.TORQUE_CUT,
    "rate_of_change_limit_exceed": FaultAction.TORQUE_CUT,
    "sensor_frozen_open_circuit": FaultAction.TORQUE_CUT,
    "dual_channel_drift_mismatch": FaultAction.TORQUE_CUT,
    "implausible_brake_accel_overlap": FaultAction.TORQUE_CUT,
    "hysteresis_chatter_fault": FaultAction.LIMP_HOME,
    "actuator_stuck_command": FaultAction.LIMP_HOME,
    "actuator_feedback_lag": FaultAction.LIMP_HOME,
    "sensor_freeze_while_moving": FaultAction.DEGRADE_SPEED_LIMIT,
    "wheel_speed_axle_mismatch": FaultAction.DEGRADE_SPEED_LIMIT,
    "steering_angle_mismatch": FaultAction.DEGRADE_SPEED_LIMIT,
    "spike_glitch_rejected": FaultAction.FILTERED_NO_ACTION,
}

#: 동작별 허용 토크 상한(%) — 엔진/모터 ECU 가 적용하는 값
TORQUE_ALLOW_BY_ACTION: dict[FaultAction, float] = {
    FaultAction.NONE: 100.0,
    FaultAction.TORQUE_CUT: 0.0,
    FaultAction.LIMP_HOME: 7.0,
    FaultAction.DEGRADE_SPEED_LIMIT: 100.0,
    FaultAction.SENSOR_TIMEOUT_HOLD: 20.0,
    FaultAction.FILTERED_NO_ACTION: 100.0,
}

#: 동작별 속도 제한(km/h) — 제한이 없는 동작은 None
SPEED_LIMIT_BY_ACTION: dict[FaultAction, float | None] = {
    FaultAction.NONE: None,
    FaultAction.TORQUE_CUT: None,
    FaultAction.LIMP_HOME: None,
    FaultAction.DEGRADE_SPEED_LIMIT: 80.0,
    FaultAction.SENSOR_TIMEOUT_HOLD: None,
    FaultAction.FILTERED_NO_ACTION: None,
}


# ── ADC 변환 ────────────────────────────────────────────────────────────────
def adc_to_mv(raw: int) -> float:
    """12비트 ADC 코드 → mA 아님, 밀리볼트(mV)."""
    return raw * ADC_VREF_MV / ADC_MAX


def mv_to_adc(mv: float) -> int:
    """mV → 12비트 ADC 코드(0..4095 로 포화)."""
    code = int(round(mv * ADC_MAX / ADC_VREF_MV))
    if code < 0:
        return 0
    if code > ADC_MAX:
        return ADC_MAX
    return code


def aps1_pct(mv: float) -> float:
    return (mv - APS1_ZERO_MV) / APS1_MV_PER_PCT


def aps2_pct(mv: float) -> float:
    return (mv - APS2_ZERO_MV) / APS2_MV_PER_PCT


def bpp_pct(mv: float) -> float:
    return (mv - BPP_ZERO_MV) / BPP_MV_PER_PCT


def tps_pct(mv: float) -> float:
    return (mv - TPS_ZERO_MV) / TPS_MV_PER_PCT


def aps1_mv(pct: float) -> float:
    return APS1_ZERO_MV + APS1_MV_PER_PCT * pct


def aps2_mv(pct: float) -> float:
    return APS2_ZERO_MV + APS2_MV_PER_PCT * pct


def bpp_mv(pct: float) -> float:
    return BPP_ZERO_MV + BPP_MV_PER_PCT * pct


def tps_mv(pct: float) -> float:
    return TPS_ZERO_MV + TPS_MV_PER_PCT * pct


# ── 휠 스피드·조향각 변환 ───────────────────────────────────────────────────
def wheel_count_to_kmh(count: float) -> float:
    """100 ms 창 펄스 카운트 → 차속(km/h)."""
    return count * WHEEL_KMH_PER_COUNT


def kmh_to_wheel_count(kmh: float) -> float:
    return kmh / WHEEL_KMH_PER_COUNT


def steering_expected_lr_delta_kmh(mean_speed_kmh: float, steering_deg: float) -> float:
    """자전거 모델 yaw rate 로 본 좌우 휠 스피드 차(우 - 좌, km/h)."""
    v_mps = mean_speed_kmh / 3.6
    yaw_rate = v_mps * math.tan(math.radians(steering_deg)) / WHEELBASE_M
    return yaw_rate * TRACK_M * 3.6


# ── 프레임 코덱 ─────────────────────────────────────────────────────────────
class FrameError(ValueError):
    """프레임 길이·ID·체크섬·필드 범위 오류."""


@dataclass(frozen=True)
class SensorFrame:
    frame_id: int
    data: bytes

    @property
    def dlc(self) -> int:
        return len(self.data)


@dataclass(frozen=True)
class PedalFrame:
    aps1_raw: int
    aps2_raw: int
    bpp_raw: int
    rolling: int


@dataclass(frozen=True)
class ThrottleSteerFrame:
    tps_raw: int
    tps_cmd_x10: int
    sas_x10: int
    rolling: int


@dataclass(frozen=True)
class WheelFrame:
    fl: int
    fr: int
    rl: int
    rr: int
    window_ms: int
    seq: int


@dataclass(frozen=True)
class AdcStatusFrame:
    seq: int
    ts_ms: int


def frame_checksum(payload: bytes) -> int:
    return sum(payload) & 0xFF


def _u16(value: int) -> bytes:
    return value.to_bytes(2, "big")


def _i16(value: int) -> bytes:
    return value.to_bytes(2, "big", signed=True)


def _frame(frame_id: int, payload: bytes) -> SensorFrame:
    return SensorFrame(
        frame_id=frame_id, data=payload + bytes([frame_checksum(payload)])
    )


def _check(frame: SensorFrame, expected_id: int, expected_len: int) -> bytes:
    if frame.frame_id != expected_id:
        raise FrameError(f"frame_id 0x{frame.frame_id:03X} != 0x{expected_id:03X}")
    if frame.dlc != expected_len + 1:
        raise FrameError(f"dlc {frame.dlc} != {expected_len + 1}")
    payload = frame.data[:expected_len]
    if frame_checksum(payload) != frame.data[expected_len]:
        raise FrameError("checksum mismatch")
    return payload


def _check_adc12(name: str, value: int) -> None:
    if value < 0 or value > ADC_MAX:
        raise FrameError(f"{name} 12-bit range: {value}")


def pack_pedal_frame(
    aps1_raw: int, aps2_raw: int, bpp_raw: int, rolling: int
) -> SensorFrame:
    _check_adc12("aps1", aps1_raw)
    _check_adc12("aps2", aps2_raw)
    _check_adc12("bpp", bpp_raw)
    payload = (
        _u16(aps1_raw)
        + _u16(aps2_raw)
        + _u16(bpp_raw)
        + bytes([rolling & 0xFF])
    )
    return _frame(FRAME_ID_PEDAL, payload)


def unpack_pedal_frame(frame: SensorFrame) -> PedalFrame:
    p = _check(frame, FRAME_ID_PEDAL, 7)
    aps1 = int.from_bytes(p[0:2], "big")
    aps2 = int.from_bytes(p[2:4], "big")
    bpp = int.from_bytes(p[4:6], "big")
    _check_adc12("aps1", aps1)
    _check_adc12("aps2", aps2)
    _check_adc12("bpp", bpp)
    return PedalFrame(aps1_raw=aps1, aps2_raw=aps2, bpp_raw=bpp, rolling=p[6])


def pack_throttle_steer_frame(
    tps_raw: int, tps_cmd_x10: int, sas_x10: int, rolling: int
) -> SensorFrame:
    _check_adc12("tps", tps_raw)
    if tps_cmd_x10 < 0 or tps_cmd_x10 > 1000:
        raise FrameError(f"tps_cmd_x10 range: {tps_cmd_x10}")
    if sas_x10 < -5400 or sas_x10 > 5400:
        raise FrameError(f"sas_x10 range: {sas_x10}")
    payload = (
        _u16(tps_raw)
        + _u16(tps_cmd_x10)
        + _i16(sas_x10)
        + bytes([rolling & 0xFF])
    )
    return _frame(FRAME_ID_THROTTLE_STEER, payload)


def unpack_throttle_steer_frame(frame: SensorFrame) -> ThrottleSteerFrame:
    p = _check(frame, FRAME_ID_THROTTLE_STEER, 7)
    tps = int.from_bytes(p[0:2], "big")
    _check_adc12("tps", tps)
    return ThrottleSteerFrame(
        tps_raw=tps,
        tps_cmd_x10=int.from_bytes(p[2:4], "big"),
        sas_x10=int.from_bytes(p[4:6], "big", signed=True),
        rolling=p[6],
    )


def pack_wheel_frame(
    fl: int, fr: int, rl: int, rr: int, window_ms: int, seq: int
) -> SensorFrame:
    for name, value in (("fl", fl), ("fr", fr), ("rl", rl), ("rr", rr)):
        if value < 0 or value > 255:
            raise FrameError(f"{name} 8-bit count range: {value}")
    if window_ms < 0 or window_ms > 255:
        raise FrameError(f"window_ms range: {window_ms}")
    payload = bytes([fl, fr, rl, rr, window_ms, seq & 0xFF, 0])
    return _frame(FRAME_ID_WHEEL, payload)


def unpack_wheel_frame(frame: SensorFrame) -> WheelFrame:
    p = _check(frame, FRAME_ID_WHEEL, 7)
    return WheelFrame(
        fl=p[0], fr=p[1], rl=p[2], rr=p[3], window_ms=p[4], seq=p[5]
    )


def pack_adc_status_frame(seq: int, ts_ms: int) -> SensorFrame:
    if seq < 0 or seq > 0xFFFF:
        raise FrameError(f"seq range: {seq}")
    if ts_ms < 0 or ts_ms > 0xFFFFFFFF:
        raise FrameError(f"ts_ms range: {ts_ms}")
    payload = _u16(seq) + ts_ms.to_bytes(4, "big")
    return _frame(FRAME_ID_ADC_STATUS, payload)


def unpack_adc_status_frame(frame: SensorFrame) -> AdcStatusFrame:
    p = _check(frame, FRAME_ID_ADC_STATUS, 6)
    return AdcStatusFrame(
        seq=int.from_bytes(p[0:2], "big"),
        ts_ms=int.from_bytes(p[2:6], "big"),
    )


# ── 신호 처리 필터 ──────────────────────────────────────────────────────────
def median3(a: int, b: int, c: int) -> int:
    if a > b:
        a, b = b, a
    if b > c:
        b, c = c, b
    if a > b:
        a, b = b, a
    return b


class GlitchFilter:
    """3표본 중앙값 스파이크 필터.

    한 표본만 크게 벗어나면 보류(출력은 중앙값 유지)하고, 다음 표본이 돌아오면
    글리치로 확정해 True 를 돌려준다. 다음 표본도 벗어나 있으면 계단 변화로 보고
    두 표본을 함께 이력에 넣어 수용한다.
    """

    def __init__(self) -> None:
        self._hist: deque[int] = deque(maxlen=GLITCH_WINDOW)
        self._pending: int | None = None
        self.glitch_count = 0
        self.last_glitch_raw: int | None = None

    def update(self, raw: int, t_ms: int) -> tuple[int, bool]:
        if len(self._hist) < GLITCH_WINDOW:
            self._hist.append(raw)
            return raw, False
        med = median3(self._hist[0], self._hist[1], self._hist[2])
        if abs(raw - med) > GLITCH_DEV_RAW:
            if self._pending is not None and abs(raw - self._pending) <= GLITCH_DEV_RAW:
                self._hist.append(self._pending)
                self._hist.append(raw)
                self._pending = None
                return self._median(), False
            if self._pending is not None:
                self._pending = raw
                return med, False
            self._pending = raw
            return med, False
        if self._pending is not None:
            self._pending = None
            self.glitch_count += 1
            self._hist.append(raw)
            return self._median(), True
        self._hist.append(raw)
        return self._median(), False

    def _median(self) -> int:
        return median3(self._hist[0], self._hist[1], self._hist[2])


class HysteresisSwitch:
    """상단 임계에서 켜지고 하단 임계에서 꺼지는 히스테리시스 스위치."""

    def __init__(self, on_pct: float, off_pct: float) -> None:
        if off_pct > on_pct:
            raise ValueError("off_pct must be <= on_pct")
        self.on_pct = on_pct
        self.off_pct = off_pct
        self.state = False

    def feed(self, pct: float) -> bool:
        if self.state:
            if pct < self.off_pct:
                self.state = False
        elif pct >= self.on_pct:
            self.state = True
        return self.state


class Debouncer:
    """N 연속 표본이 같은 값일 때만 출력을 바꾸는 디바운서."""

    def __init__(self, ticks: int) -> None:
        if ticks < 1:
            raise ValueError("ticks must be >= 1")
        self.ticks = ticks
        self.state = False
        self._count = 0

    def feed(self, value: bool) -> bool:
        if value == self.state:
            self._count = 0
            return self.state
        self._count += 1
        if self._count >= self.ticks:
            self.state = value
            self._count = 0
        return self.state


# ── 모니터 입출력 ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class HilSample:
    """한 10 ms 틱에 모니터가 받는 센서 스냅샷(합성 HIL 프레임 해석값)."""

    t_ms: int
    aps1_raw: int
    aps2_raw: int
    bpp_raw: int
    tps_raw: int
    adc_ts_ms: int
    adc_seq: int
    brake_switch: bool
    wheel_counts: tuple[int, int, int, int]
    wheel_frame_new: bool
    sas_x10: int
    tps_cmd_pct: float


@dataclass(frozen=True)
class Detection:
    t_ms: int
    reason: str
    action: FaultAction
    torque_allow_pct: float
    channel: str = ""
    detail: str = ""


# ── 모니터 ──────────────────────────────────────────────────────────────────
class HilSensorMonitor:
    """가상 차량 HIL 센서/액추에이터 플라우지빌리티 감독기.

    매 틱 `step()` 을 호출하면 규칙 조건을 갱신하고, 고장이 없을 때 처음
    위반이 뜨면 사유·안전 동작을 래치(latch)한다. 래치 중에는 같은 사유의 조건이
    `RECOVERY_HOLD_MS` 동안 사라져야 복구한다. 복구 직후에는 액추에이터 규칙에
    `ACTUATOR_GRACE_MS` 유예를 준다(토크 상한이 바뀌면 스로틀이 따라올 시간).
    """

    def __init__(self) -> None:
        self._gf_aps1 = GlitchFilter()
        self._gf_aps2 = GlitchFilter()
        self._gf_bpp = GlitchFilter()
        self._gf_tps = GlitchFilter()
        self._p1_prev: float | None = None
        self._a1_same = 0
        self._a1_same_ref: float = 0.0
        self._a1_prev_raw = -1
        self._a2_same = 0
        self._a2_same_ref: float = 0.0
        self._a2_prev_raw = -1
        self._dual_count = 0
        self._overlap_count = 0
        self._switch_prev = False
        self._transition_times: deque[int] = deque(maxlen=16)
        self._hyst = HysteresisSwitch(BRAKE_SWITCH_ON_PCT, BRAKE_SWITCH_OFF_PCT)
        self._deb = Debouncer(BRAKE_SWITCH_DEBOUNCE_TICKS)
        self._tps_hist: deque[float] = deque(maxlen=ACTUATOR_STATIC_WINDOW_TICKS)
        self._err_ticks = 0
        self._act_grace_until = -1
        self._prev_counts: list[int] | None = None
        self._unchanged = [0, 0, 0, 0]
        self._freeze_ref = [0.0, 0.0, 0.0, 0.0]
        self._freeze_cond = False
        self._axle_count = 0
        self._axle_cond = False
        self._steer_count = 0
        self._steer_cond = False
        self._clean_ticks = 0
        self._recovery_reset_pending = False

        self.state = FaultState.NORMAL
        self.active_reason: str | None = None
        self.active_channel = ""
        self.safe_action = FaultAction.NONE
        self.torque_allow_pct = 100.0
        self.speed_limit_kmh: float | None = None
        self.detections: list[Detection] = []
        self.engaged_at_ms: int | None = None
        self.cleared_at_ms: int | None = None
        self.clear_count = 0
        self.glitch_events = 0
        self.brake_switch_state = False
        self.switch_rise_count = 0
        self.switch_fall_count = 0
        self.torque_dropped = False
        self.last_adc_pct: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self.last_tps_cmd_pct = 0.0
        self.min_operating_margin_mv = 9999.0
        self.peak_dual_diff_pct = 0.0
        self.peak_rate_pct_per_tick = 0.0
        self.peak_actuator_err_pct = 0.0
        self.peak_steer_delta_err_kmh = 0.0
        self.peak_axle_diff_kmh = 0.0
        self.peak_chatter_transitions = 0
        self.peak_overlap_ticks = 0
        self.peak_adc_age_ms = 0

    # ── 규칙 조건 ───────────────────────────────────────────────────────────
    def step(self, s: HilSample) -> None:
        t = s.t_ms
        f_aps1, gl1 = self._gf_aps1.update(s.aps1_raw, t)
        f_aps2, gl2 = self._gf_aps2.update(s.aps2_raw, t)
        f_bpp, glb = self._gf_bpp.update(s.bpp_raw, t)
        f_tps, glt = self._gf_tps.update(s.tps_raw, t)
        glitch = gl1 or gl2 or glb or glt
        if glitch and self.state is FaultState.NORMAL:
            ch = (
                "aps1" if gl1 else "aps2" if gl2 else "bpp" if glb else "tps"
            )
            self.glitch_events += 1
            self.detections.append(
                Detection(
                    t_ms=t,
                    reason="spike_glitch_rejected",
                    action=FaultAction.FILTERED_NO_ACTION,
                    torque_allow_pct=TORQUE_ALLOW_BY_ACTION[
                        FaultAction.FILTERED_NO_ACTION
                    ],
                    channel=ch,
                    detail="median filter rejected single-sample spike",
                )
            )

        # 1) ADC 표본 나이
        age = t - s.adc_ts_ms
        if age > self.peak_adc_age_ms:
            self.peak_adc_age_ms = age
        stale = age > STALE_ADC_AGE_MS

        # 2) 레일 단락·동작 범위
        range_reason: str | None = None
        range_channel = ""
        for name, raw in (
            ("aps1", f_aps1),
            ("aps2", f_aps2),
            ("bpp", f_bpp),
            ("tps", f_tps),
        ):
            mv = adc_to_mv(raw)
            margin = min(mv - OPERATING_MIN_MV, OPERATING_MAX_MV - mv)
            if margin < self.min_operating_margin_mv:
                self.min_operating_margin_mv = margin
            if mv <= RAIL_LOW_MV:
                range_reason = "adc_short_to_ground"
                range_channel = name
                break
            if mv >= RAIL_HIGH_MV:
                range_reason = "adc_short_to_battery"
                range_channel = name
                break
            if mv < OPERATING_MIN_MV or mv > OPERATING_MAX_MV:
                range_reason = "adc_out_of_range"
                range_channel = name
                break

        p1 = (adc_to_mv(f_aps1) - APS1_ZERO_MV) / APS1_MV_PER_PCT
        p2 = (adc_to_mv(f_aps2) - APS2_ZERO_MV) / APS2_MV_PER_PCT
        bpp = (adc_to_mv(f_bpp) - BPP_ZERO_MV) / BPP_MV_PER_PCT
        tps = (adc_to_mv(f_tps) - TPS_ZERO_MV) / TPS_MV_PER_PCT
        self.last_adc_pct = (p1, p2, bpp, tps)

        # 3) 가속 페달 변화율 한계
        rate = False
        if self._p1_prev is not None:
            delta = abs(p1 - self._p1_prev)
            if delta > self.peak_rate_pct_per_tick:
                self.peak_rate_pct_per_tick = delta
            rate = delta > RATE_LIMIT_PCT_PER_TICK
        self._p1_prev = p1

        # 4) 단일 채널 고착(개방 회로) — 날신호(raw)가 비트 단위로 고정, 다른 채널 변화
        if s.aps1_raw == self._a1_prev_raw:
            self._a1_same += 1
        else:
            self._a1_same = 0
            self._a1_same_ref = p2
        self._a1_prev_raw = s.aps1_raw
        if s.aps2_raw == self._a2_prev_raw:
            self._a2_same += 1
        else:
            self._a2_same = 0
            self._a2_same_ref = p1
        self._a2_prev_raw = s.aps2_raw
        frozen_ch = ""
        if (
            self._a1_same >= FROZEN_CHANNEL_TICKS
            and abs(p2 - self._a1_same_ref) >= FROZEN_CHANNEL_OTHER_DELTA_PCT
        ):
            frozen_ch = "aps1"
        elif (
            self._a2_same >= FROZEN_CHANNEL_TICKS
            and abs(p1 - self._a2_same_ref) >= FROZEN_CHANNEL_OTHER_DELTA_PCT
        ):
            frozen_ch = "aps2"
        frozen = frozen_ch != ""

        # 5) 이중 채널 정합
        dual_diff = abs(p1 - p2)
        if dual_diff > self.peak_dual_diff_pct:
            self.peak_dual_diff_pct = dual_diff
        if dual_diff > DUAL_CHANNEL_TOL_PCT:
            self._dual_count += 1
        else:
            self._dual_count = 0
        # 한 채널이 비트 단위로 고정돼 보이면(고착 후보) 이중 채널 불일치는 보류한다
        suspect_frozen = self._a1_same >= 3 or self._a2_same >= 3
        dual_raw = self._dual_count >= DUAL_CHANNEL_DEBOUNCE_TICKS
        dual = dual_raw and not suspect_frozen

        # 6) 브레이크/가속 겹침
        if p1 > OVERLAP_APP_PCT and bpp > OVERLAP_BPP_PCT:
            self._overlap_count += 1
        else:
            self._overlap_count = 0
        if self._overlap_count > self.peak_overlap_ticks:
            self.peak_overlap_ticks = self._overlap_count
        overlap = self._overlap_count >= OVERLAP_DEBOUNCE_TICKS

        # 7) 브레이크 스위치 히스테리시스·디바운스·채터
        prev_sw_state = self.brake_switch_state
        self.brake_switch_state = self._deb.feed(self._hyst.feed(bpp))
        if self.brake_switch_state and not prev_sw_state:
            self.switch_rise_count += 1
        elif prev_sw_state and not self.brake_switch_state:
            self.switch_fall_count += 1
        sw = s.brake_switch
        if sw != self._switch_prev:
            self._switch_prev = sw
            self._transition_times.append(t)
        while (
            self._transition_times
            and t - self._transition_times[0] > CHATTER_WINDOW_MS
        ):
            self._transition_times.popleft()
        n_tr = len(self._transition_times)
        if n_tr > self.peak_chatter_transitions:
            self.peak_chatter_transitions = n_tr
        chatter = n_tr >= CHATTER_TRANSITIONS

        # 8) 액추에이터 추종(고착·지연)
        self.last_tps_cmd_pct = s.tps_cmd_pct
        err = abs(s.tps_cmd_pct - tps)
        if err > self.peak_actuator_err_pct:
            self.peak_actuator_err_pct = err
        self._tps_hist.append(tps)
        if err > ACTUATOR_ERROR_PCT:
            self._err_ticks += 1
        else:
            self._err_ticks = 0
        if t < self._act_grace_until:
            self._err_ticks = 0
            stuck = False
            lag = False
        else:
            full = len(self._tps_hist) == ACTUATOR_STATIC_WINDOW_TICKS
            static = full and abs(tps - self._tps_hist[0]) <= ACTUATOR_STATIC_PCT
            stuck = self._err_ticks >= ACTUATOR_STUCK_TICKS and static
            lag = self._err_ticks >= ACTUATOR_LAG_TICKS and not static

        # 9) 휠 스피드(새 프레임마다)
        if s.wheel_frame_new:
            self._update_wheels(s, bpp)

        # ── 위반 목록(우선순위 순) ──────────────────────────────────────────
        violation: str | None = None
        channel = ""
        if stale:
            violation = "stale_adc_sample_age"
        elif range_reason is not None:
            violation = range_reason
            channel = range_channel
        elif rate:
            violation = "rate_of_change_limit_exceed"
            channel = "aps1"
        elif frozen:
            violation = "sensor_frozen_open_circuit"
            channel = frozen_ch
        elif dual:
            violation = "dual_channel_drift_mismatch"
            channel = "aps1/aps2"
        elif overlap:
            violation = "implausible_brake_accel_overlap"
        elif chatter:
            violation = "hysteresis_chatter_fault"
        elif stuck:
            violation = "actuator_stuck_command"
            channel = "tps"
        elif lag:
            violation = "actuator_feedback_lag"
            channel = "tps"
        elif self._freeze_cond:
            violation = "sensor_freeze_while_moving"
            channel = "wheel"
        elif self._axle_cond:
            violation = "wheel_speed_axle_mismatch"
            channel = "wheel"
        elif self._steer_cond:
            violation = "steering_angle_mismatch"
            channel = "sas"

        if self.state is FaultState.NORMAL:
            if violation is not None:
                self._engage(t, violation, channel)
        else:
            active_cond = self._condition(
                self.active_reason or "",
                stale=stale,
                range_reason=range_reason,
                rate=rate,
                frozen=frozen,
                dual=dual_raw,
                overlap=overlap,
                chatter=chatter,
                stuck=stuck,
                lag=lag,
            )
            if active_cond:
                self._clean_ticks = 0
                self._recovery_reset_pending = False
            else:
                self._clean_ticks += 1
                if (
                    self._clean_ticks >= RECOVERY_HOLD_TICKS
                    and not self._recovery_reset_pending
                ):
                    self._release(t)
            if t >= self._act_grace_until:
                self._recovery_reset_pending = False

    def _condition(
        self,
        reason: str,
        *,
        stale: bool,
        range_reason: str | None,
        rate: bool,
        frozen: bool,
        dual: bool,
        overlap: bool,
        chatter: bool,
        stuck: bool,
        lag: bool,
    ) -> bool:
        if reason == "stale_adc_sample_age":
            return stale
        if reason in (
            "adc_short_to_ground",
            "adc_short_to_battery",
            "adc_out_of_range",
        ):
            return range_reason == reason
        if reason == "rate_of_change_limit_exceed":
            return rate
        if reason == "sensor_frozen_open_circuit":
            return frozen
        if reason == "dual_channel_drift_mismatch":
            return dual
        if reason == "implausible_brake_accel_overlap":
            return overlap
        if reason == "hysteresis_chatter_fault":
            return chatter
        if reason == "actuator_stuck_command":
            return stuck
        if reason == "actuator_feedback_lag":
            return lag
        if reason == "sensor_freeze_while_moving":
            return self._freeze_cond
        if reason == "wheel_speed_axle_mismatch":
            return self._axle_cond
        if reason == "steering_angle_mismatch":
            return self._steer_cond
        return False

    def _engage(self, t: int, reason: str, channel: str) -> None:
        action = REASON_ACTION[reason]
        self.state = FaultState.ACTIVE
        self.active_reason = reason
        self.active_channel = channel
        self.safe_action = action
        allow = TORQUE_ALLOW_BY_ACTION[action]
        if allow != self.torque_allow_pct:
            self._act_grace_until = t + ACTUATOR_GRACE_MS
        if allow < 100.0:
            self.torque_dropped = True
        self.torque_allow_pct = allow
        self.speed_limit_kmh = SPEED_LIMIT_BY_ACTION[action]
        self.engaged_at_ms = t
        self._clean_ticks = 0
        self.detections.append(
            Detection(
                t_ms=t,
                reason=reason,
                action=action,
                torque_allow_pct=allow,
                channel=channel,
            )
        )

    def _release(self, t: int) -> None:
        self.state = FaultState.NORMAL
        self.cleared_at_ms = t
        self.clear_count += 1
        self.active_reason = None
        self.active_channel = ""
        self.safe_action = FaultAction.NONE
        if self.torque_allow_pct != 100.0:
            self._act_grace_until = t + ACTUATOR_GRACE_MS
        self.torque_allow_pct = 100.0
        self.speed_limit_kmh = None
        self._clean_ticks = 0
        self._recovery_reset_pending = True
        # 카운터 초기화(필터 이력은 유지)
        self._dual_count = 0
        self._overlap_count = 0
        self._a1_same = 0
        self._a2_same = 0
        self._a1_same_ref = self.last_adc_pct[1]
        self._a2_same_ref = self.last_adc_pct[0]
        self._err_ticks = 0
        self._unchanged = [0, 0, 0, 0]
        self._freeze_cond = False
        self._axle_count = 0
        self._axle_cond = False
        self._steer_count = 0
        self._steer_cond = False
        self._transition_times.clear()

    def _update_wheels(self, s: HilSample, bpp: float) -> None:
        del bpp
        c = list(s.wheel_counts)
        kmh = [x * WHEEL_KMH_PER_COUNT for x in c]
        if self._prev_counts is None:
            self._prev_counts = c
            return
        # 동결(고착) — 한 바퀴 카운트가 그대로인데 같은 옆(앞뒤 짝) 바퀴는 변함
        freeze = False
        for i in range(4):
            partner = (i + 2) % 4
            if c[i] == self._prev_counts[i]:
                self._unchanged[i] += 1
            else:
                self._unchanged[i] = 0
                self._freeze_ref[i] = kmh[partner]
            if (
                self._unchanged[i] >= WHEEL_FREEZE_FRAMES
                and abs(kmh[partner] - self._freeze_ref[i])
                >= WHEEL_FREEZE_PARTNER_DELTA_KMH
            ):
                freeze = True
        self._freeze_cond = freeze
        # 앞뒤 축 불일치
        front = (kmh[0] + kmh[1]) / 2.0
        rear = (kmh[2] + kmh[3]) / 2.0
        axle_diff = abs(front - rear)
        if axle_diff > self.peak_axle_diff_kmh:
            self.peak_axle_diff_kmh = axle_diff
        if axle_diff > WHEEL_AXLE_TOL_KMH:
            self._axle_count += 1
        else:
            self._axle_count = 0
        self._axle_cond = self._axle_count >= WHEEL_CHECK_DEBOUNCE_FRAMES
        # 조향각-좌우 차
        mean_speed = sum(kmh) / 4.0
        sas_deg = s.sas_x10 / 10.0
        if mean_speed >= STEER_MIN_SPEED_KMH:
            expected = steering_expected_lr_delta_kmh(mean_speed, sas_deg)
            measured = (kmh[1] + kmh[3]) / 2.0 - (kmh[0] + kmh[2]) / 2.0
            err = abs(measured - expected)
            if err > self.peak_steer_delta_err_kmh:
                self.peak_steer_delta_err_kmh = err
            if err > STEER_TOL_KMH:
                self._steer_count += 1
            else:
                self._steer_count = 0
        else:
            self._steer_count = 0
        self._steer_cond = self._steer_count >= WHEEL_CHECK_DEBOUNCE_FRAMES
        self._prev_counts = c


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

    def signed(self) -> float:
        """[-1, 1) 균등 난수."""
        return self.uniform() * 2.0 - 1.0

    def noise(self, sigma: float) -> float:
        """Irwin–Hall 근사 가우시안 잡음(σ ≈ sigma) — 난수 1개(16비트×4)로 만든다."""
        u = self.next_u64()
        acc = (
            (u & 0xFFFF)
            + ((u >> 16) & 0xFFFF)
            + ((u >> 32) & 0xFFFF)
            + ((u >> 48) & 0xFFFF)
        ) / 65536.0
        return (acc - 2.0) * sigma * 1.7320508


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
