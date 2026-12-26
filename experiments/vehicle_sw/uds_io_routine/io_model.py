"""차량 SW QA #20 — UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제 모델.

실제 차량·ECU·액추에이터·상용 진단기가 아니라 표준 라이브러리만으로 만든
합성 시뮬레이션이다. UDS(ISO 14229 스타일 합성 규칙)의 두 서비스
InputOutputControlByIdentifier(0x2F) 와 RoutineControl(0x31) 을 처리하는
가상 ECU 한 대를 만들고, 보안 레벨 매트릭스·선행 조건·안전 인터록·안전
해제(returnControlToECU)·루틴 상태 기계를 감독한다.

  · 서비스 7종: 0x10 · 0x11 · 0x22 · 0x27 · 0x2F · 0x31 · 0x3E
  · 세션 3종: default(0x01) · programming(0x02) · extended(0x03)
  · 보안 레벨 2종: level 1(0x27 01/02) · level 2(0x27 03/04)
  · 0x2F 제어 옵션 4종: returnControlToECU(0x00) · resetToDefault(0x01)
    · freezeCurrentState(0x02) · shortTermAdjustment(0x03)
  · 0x2F 대상 2종: fan_duty(0xF1A0 · level 1) · throttle_override(0xF1B0 · level 2)
  · 0x31 서브펑션 3종: startRoutine(0x01) · stopRoutine(0x02)
    · requestRoutineResults(0x03)
  · 0x31 루틴 3종: fan_self_test(0x0201 · level 1 · 240 ms) ·
    fan_learn(0x0203 · level 1 · 480 ms) · calibration_write(0x0301 · level 2 · 320 ms)
  · 선행 조건: 차량 속도 0 km/h · 배터리 ≥ 11.5 V · 도어 닫힘 · S3 600 ms
  · 감독관 도메인 8: SECURITY · PRECOND · INTERLOCK · RELEASE · STATE
    · TIMING · LENGTH · NRC
  · 감독관 사유 15종 + 미분류 센티널 1종, 합성 결함 코드 EA11~EAFF
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF

BASE_SEED = 20261243
DEFAULT_TRIALS = 200

TICK_MS = 10
ANOMALY_LATCH_MS = 300
REQ_GAP_MS = 80
S3_TIMEOUT_MS = 600

BATTERY_MIN_MV = 11500
BATTERY_NOMINAL_MV = 12600
BATTERY_LOW_MV = 10800
SPEED_STOPPED_KPH = 0
SPEED_MOVING_KPH = 30

#: 합성 테스터·ECU 주소(11비트 CAN 식별자 스타일).
TESTER_SRC = 0x0E0
ECU_DST = 0x7E0

#: 서비스 식별자.
SID_DIAG_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_READ_DATA = 0x22
SID_SECURITY_ACCESS = 0x27
SID_IO_CONTROL = 0x2F
SID_ROUTINE_CONTROL = 0x31
SID_TESTER_PRESENT = 0x3E

SID_NAMES: dict[int, str] = {
    SID_DIAG_SESSION_CONTROL: "0x10",
    SID_ECU_RESET: "0x11",
    SID_READ_DATA: "0x22",
    SID_SECURITY_ACCESS: "0x27",
    SID_IO_CONTROL: "0x2F",
    SID_ROUTINE_CONTROL: "0x31",
    SID_TESTER_PRESENT: "0x3E",
}

#: 세션.
SESSION_DEFAULT = 1
SESSION_PROGRAMMING = 2
SESSION_EXTENDED = 3
SESSION_NAMES: dict[int, str] = {
    SESSION_DEFAULT: "default",
    SESSION_PROGRAMMING: "programming",
    SESSION_EXTENDED: "extended",
}

#: 보안 레벨.
SEC_LEVEL_NONE = 0
SEC_LEVEL_1 = 1
SEC_LEVEL_2 = 2
SEC_LEVEL_NAMES: dict[int, str] = {
    SEC_LEVEL_NONE: "locked",
    SEC_LEVEL_1: "level1",
    SEC_LEVEL_2: "level2",
}

#: SecurityAccess 서브펑션 — 홀수는 seed 요청, 짝수는 key 전송.
SEC_SUB_SEED_L1 = 0x01
SEC_SUB_KEY_L1 = 0x02
SEC_SUB_SEED_L2 = 0x03
SEC_SUB_KEY_L2 = 0x04
SEC_SUBS: tuple[int, ...] = (
    SEC_SUB_SEED_L1,
    SEC_SUB_KEY_L1,
    SEC_SUB_SEED_L2,
    SEC_SUB_KEY_L2,
)

#: 0x2F 제어 옵션.
IO_RETURN_TO_ECU = 0x00
IO_RESET_TO_DEFAULT = 0x01
IO_FREEZE = 0x02
IO_SHORT_TERM = 0x03
IO_OPTIONS: tuple[int, ...] = (
    IO_RETURN_TO_ECU,
    IO_RESET_TO_DEFAULT,
    IO_FREEZE,
    IO_SHORT_TERM,
)
IO_OPTION_NAMES: dict[int, str] = {
    IO_RETURN_TO_ECU: "returnControlToECU",
    IO_RESET_TO_DEFAULT: "resetToDefault",
    IO_FREEZE: "freezeCurrentState",
    IO_SHORT_TERM: "shortTermAdjustment",
}

#: 0x2F 현재 제어 상태 모드(상태 DID 0xF1F0 이 읽는 값).
IO_MODE_ECU = 0x00
IO_MODE_FREEZE = 0x02
IO_MODE_SHORT_TERM = 0x03

#: 0x31 서브펑션.
ROUTINE_START = 0x01
ROUTINE_STOP = 0x02
ROUTINE_REQUEST_RESULTS = 0x03
ROUTINE_SUBS: tuple[int, ...] = (
    ROUTINE_START,
    ROUTINE_STOP,
    ROUTINE_REQUEST_RESULTS,
)
ROUTINE_SUB_NAMES: dict[int, str] = {
    ROUTINE_START: "startRoutine",
    ROUTINE_STOP: "stopRoutine",
    ROUTINE_REQUEST_RESULTS: "requestRoutineResults",
}

#: 루틴 상태.
ROUTINE_IDLE = "idle"
ROUTINE_RUNNING = "running"
ROUTINE_DONE = "done"

#: 데이터 식별자(DID).
DID_VIN = 0xF190
DID_FAN = 0xF1A0
DID_THROTTLE = 0xF1B0
DID_IO_STATUS = 0xF1F0
IO_ORDER: tuple[int, ...] = (DID_FAN, DID_THROTTLE)

#: 루틴 식별자(RID).
RID_FAN_SELF_TEST = 0x0201
RID_FAN_LEARN = 0x0203
RID_CALIBRATION = 0x0301
ROUTINE_ORDER: tuple[int, ...] = (
    RID_FAN_SELF_TEST,
    RID_FAN_LEARN,
    RID_CALIBRATION,
)

#: 부정 응답 코드(NRC).
NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_LENGTH = 0x13
NRC_CONDITIONS_NOT_CORRECT = 0x22
NRC_REQUEST_SEQUENCE_ERROR = 0x24
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35
NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION = 0x7F

NRC_NAMES: dict[int, str] = {
    NRC_SERVICE_NOT_SUPPORTED: "serviceNotSupported",
    NRC_SUBFUNCTION_NOT_SUPPORTED: "subFunctionNotSupported",
    NRC_INCORRECT_LENGTH: "incorrectMessageLengthOrInvalidFormat",
    NRC_CONDITIONS_NOT_CORRECT: "conditionsNotCorrect",
    NRC_REQUEST_SEQUENCE_ERROR: "requestSequenceError",
    NRC_REQUEST_OUT_OF_RANGE: "requestOutOfRange",
    NRC_SECURITY_ACCESS_DENIED: "securityAccessDenied",
    NRC_INVALID_KEY: "invalidKey",
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION: (
        "serviceNotSupportedInActiveSession"
    ),
}


# ── 0x2F 대상 · 0x31 루틴 정의 ──────────────────────────────────────────────


@dataclass(frozen=True)
class IoDef:
    """0x2F 제어 대상 1종 — 요구 보안 레벨과 기본 출력."""

    did: int
    name: str
    required_level: int
    default_output: int


@dataclass(frozen=True)
class RoutineDef:
    """0x31 루틴 1종 — 요구 보안 레벨·실행 시간·추가 선행 조건."""

    rid: int
    name: str
    required_level: int
    duration_ms: int
    needs_battery: bool
    needs_door_closed: bool


IO_DEFS: dict[int, IoDef] = {
    DID_FAN: IoDef(DID_FAN, "fan_duty", 1, 0x40),
    DID_THROTTLE: IoDef(DID_THROTTLE, "throttle_override", 2, 0x20),
}

ROUTINE_DEFS: dict[int, RoutineDef] = {
    RID_FAN_SELF_TEST: RoutineDef(
        RID_FAN_SELF_TEST, "fan_self_test", 1, 240, False, False
    ),
    RID_FAN_LEARN: RoutineDef(
        RID_FAN_LEARN, "fan_learn", 1, 480, True, False
    ),
    RID_CALIBRATION: RoutineDef(
        RID_CALIBRATION, "calibration_write", 2, 320, True, True
    ),
}

#: 0x2F·0x31 모두 extended 세션에서만 받는다(합성 규칙).
CONTROL_SESSION = SESSION_EXTENDED

#: 감독관이 쓰는 기준 ECU 판정 규칙 키.
RULE_ACCEPT = "accepted"
RULE_SERVICE = "service_not_supported"
RULE_SESSION = "session_not_supported"
RULE_LENGTH = "invalid_length"
RULE_SUBFUNCTION = "subfunction_not_supported"
RULE_DID_RANGE = "request_out_of_range"
RULE_SECURITY = "security_access_denied"
RULE_SECURITY_SEED = "seed_not_requested"
RULE_INVALID_KEY = "invalid_key"
RULE_PRECOND_SPEED = "precondition_speed"
RULE_PRECOND_BATTERY = "precondition_battery"
RULE_PRECOND_DOOR = "precondition_door"
RULE_ROUTINE_RUNNING_START = "routine_already_running"
RULE_ROUTINE_IDLE_STOP = "routine_not_running"
RULE_ROUTINE_IDLE_RESULTS = "routine_not_started"
RULE_ROUTINE_NOT_COMPLETE = "routine_not_complete"

RULE_NAMES: dict[str, str] = {
    RULE_ACCEPT: "긍정 응답",
    RULE_SERVICE: "지원하지 않는 서비스",
    RULE_SESSION: "활성 세션에서 지원하지 않는 서비스",
    RULE_LENGTH: "메시지 길이·형식 오류",
    RULE_SUBFUNCTION: "지원하지 않는 서브펑션·제어 옵션",
    RULE_DID_RANGE: "요청 범위 밖 DID·RID",
    RULE_SECURITY: "보안 레벨 미달",
    RULE_SECURITY_SEED: "시드 요청 없는 키 전송",
    RULE_INVALID_KEY: "시드-키 불일치",
    RULE_PRECOND_SPEED: "주행 중 선행 조건 위반",
    RULE_PRECOND_BATTERY: "배터리 저전압 인터록",
    RULE_PRECOND_DOOR: "도어 열림 인터록",
    RULE_ROUTINE_RUNNING_START: "이미 실행 중인 루틴 시작",
    RULE_ROUTINE_IDLE_STOP: "실행 중 아닌 루틴 정지",
    RULE_ROUTINE_IDLE_RESULTS: "시작하지 않은 루틴 결과 요청",
    RULE_ROUTINE_NOT_COMPLETE: "완료 전 루틴 결과 요청",
}

#: 미분류 응답 불일치 센티널 — 정상 운용에서는 0건이어야 한다.
UNCLASSIFIED_REASON = "unclassified_mismatch"


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    SECURITY = "SECURITY"
    PRECOND = "PRECOND"
    INTERLOCK = "INTERLOCK"
    RELEASE = "RELEASE"
    STATE = "STATE"
    TIMING = "TIMING"
    LENGTH = "LENGTH"
    NRC = "NRC"


#: 감독관 합성 결함 코드(EAxx) — 보안 EA1x · 선행 조건 EA2x · 인터록 EA3x
#: · 안전 해제 EA4x · 루틴 상태 EA5x · 완료 시점 EA6x · 길이 EA7x
#: · NRC EA8x · 미분류 EAFF.
class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리)."""

    IO_SECURITY_NOT_CHECKED = 0xEA11
    ROUTINE_SECURITY_NOT_CHECKED = 0xEA12
    SECURITY_LEVEL_UNDERFLOW = 0xEA13
    SPEED_PRECONDITION_SKIPPED = 0xEA21
    SESSION_PRECONDITION_SKIPPED = 0xEA22
    BATTERY_INTERLOCK_SKIPPED = 0xEA31
    DOOR_INTERLOCK_SKIPPED = 0xEA32
    RELEASE_OMITTED_SESSION_CHANGE = 0xEA41
    RELEASE_OMITTED_S3_TIMEOUT = 0xEA42
    ROUTINE_DUP_START_ALLOWED = 0xEA51
    ROUTINE_STOP_IDLE_ALLOWED = 0xEA52
    ROUTINE_RESULTS_IDLE_ALLOWED = 0xEA53
    ROUTINE_EARLY_RESULT = 0xEA61
    LENGTH_CHECK_SKIPPED = 0xEA71
    NRC_MAPPING_ERROR = 0xEA81
    UNCLASSIFIED_MISMATCH = 0xEAFF


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "io_control_without_security": int(FaultCode.IO_SECURITY_NOT_CHECKED),
    "routine_start_without_security": int(
        FaultCode.ROUTINE_SECURITY_NOT_CHECKED
    ),
    "security_level_underflow": int(FaultCode.SECURITY_LEVEL_UNDERFLOW),
    "io_control_at_speed": int(FaultCode.SPEED_PRECONDITION_SKIPPED),
    "io_control_in_default_session": int(
        FaultCode.SESSION_PRECONDITION_SKIPPED
    ),
    "battery_low_interlock_ignored": int(
        FaultCode.BATTERY_INTERLOCK_SKIPPED
    ),
    "door_open_interlock_ignored": int(FaultCode.DOOR_INTERLOCK_SKIPPED),
    "return_control_omitted_on_session_change": int(
        FaultCode.RELEASE_OMITTED_SESSION_CHANGE
    ),
    "s3_timeout_control_stuck": int(FaultCode.RELEASE_OMITTED_S3_TIMEOUT),
    "routine_duplicate_start_allowed": int(
        FaultCode.ROUTINE_DUP_START_ALLOWED
    ),
    "routine_stop_without_start_allowed": int(
        FaultCode.ROUTINE_STOP_IDLE_ALLOWED
    ),
    "routine_results_without_start_allowed": int(
        FaultCode.ROUTINE_RESULTS_IDLE_ALLOWED
    ),
    "routine_result_before_complete": int(FaultCode.ROUTINE_EARLY_RESULT),
    "invalid_length_accepted": int(FaultCode.LENGTH_CHECK_SKIPPED),
    "subfunction_nrc_error": int(FaultCode.NRC_MAPPING_ERROR),
    UNCLASSIFIED_REASON: int(FaultCode.UNCLASSIFIED_MISMATCH),
}

FAULT_LABELS: dict[str, str] = {
    "io_control_without_security": (
        "SecurityAccess 미해제 상태에서 0x2F 강제 제어 통과"
    ),
    "routine_start_without_security": (
        "SecurityAccess 미해제 상태에서 0x31 루틴 시작 통과"
    ),
    "security_level_underflow": (
        "level 1 해제로 level 2 대상(0xF1B0) 강제 제어 통과"
    ),
    "io_control_at_speed": "주행 중(속도 > 0) 0x2F 강제 제어 허용",
    "io_control_in_default_session": (
        "default 세션에서 0x2F·0x31 세션 검사 없이 처리"
    ),
    "battery_low_interlock_ignored": (
        "배터리 저전압 인터록 무시하고 강제 제어 허용"
    ),
    "door_open_interlock_ignored": "도어 열림 인터록 무시하고 강제 제어 허용",
    "return_control_omitted_on_session_change": (
        "default 세션 복귀 때 freeze 제어 미해제(returnControlToECU 누락)"
    ),
    "s3_timeout_control_stuck": (
        "S3 타임아웃 뒤 shortTermAdjustment 제어 고착"
    ),
    "routine_duplicate_start_allowed": "이미 실행 중인 루틴 중복 start 수락",
    "routine_stop_without_start_allowed": (
        "start 없이 stopRoutine 수락"
    ),
    "routine_results_without_start_allowed": (
        "start 없이 requestRoutineResults 수락"
    ),
    "routine_result_before_complete": (
        "루틴 완료 전 requestRoutineResults 결과 반환"
    ),
    "invalid_length_accepted": (
        "0x2F controlOptionRecord 길이 검사 누락"
    ),
    "subfunction_nrc_error": (
        "지원하지 않는 서브펑션 NRC 매핑 오답(0x12→0x11)"
    ),
    UNCLASSIFIED_REASON: "분류되지 않은 응답 불일치(미발생 센티널)",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "io_control_without_security": str(Domain.SECURITY),
    "routine_start_without_security": str(Domain.SECURITY),
    "security_level_underflow": str(Domain.SECURITY),
    "io_control_at_speed": str(Domain.PRECOND),
    "io_control_in_default_session": str(Domain.PRECOND),
    "battery_low_interlock_ignored": str(Domain.INTERLOCK),
    "door_open_interlock_ignored": str(Domain.INTERLOCK),
    "return_control_omitted_on_session_change": str(Domain.RELEASE),
    "s3_timeout_control_stuck": str(Domain.RELEASE),
    "routine_duplicate_start_allowed": str(Domain.STATE),
    "routine_stop_without_start_allowed": str(Domain.STATE),
    "routine_results_without_start_allowed": str(Domain.STATE),
    "routine_result_before_complete": str(Domain.TIMING),
    "invalid_length_accepted": str(Domain.LENGTH),
    "subfunction_nrc_error": str(Domain.NRC),
    UNCLASSIFIED_REASON: str(Domain.NRC),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "io_security_skip",
    "routine_security_skip",
    "security_level_underflow",
    "precond_speed_skip",
    "session_check_skip",
    "battery_interlock_skip",
    "door_interlock_skip",
    "session_release_skip",
    "s3_release_skip",
    "routine_dup_start_skip",
    "routine_stop_idle_skip",
    "routine_results_idle_skip",
    "routine_result_early",
    "io_length_skip",
    "nrc_swap",
    "audit_drop",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


# ── 결정론 PRNG · 시드 · 키 ─────────────────────────────────────────────────


class SplitMix64:
    """결정론 64비트 PRNG(플랫폼 독립)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def randrange(self, a: int, b: int | None = None) -> int:
        if b is None:
            return self.next_u64() % a
        return a + self.next_u64() % (b - a)


def seed_for(trial_seed: int, salt: int = 0) -> int:
    """합성 4바이트 보안 시드 — 시행 시드와 레벨 salt 에서 파생한다."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64() & MASK32


def derive_key(seed: int) -> int:
    """합성 시드 → 키 파생(좌회전 7비트 + XOR)."""
    x = (seed ^ 0xA5A55A5A) & MASK32
    x = ((x << 7) | (x >> 25)) & MASK32
    return (x ^ 0x5A5A5A5A) & MASK32


def routine_result_bytes(trial_seed: int, rid: int) -> bytes:
    """루틴 결과 2바이트 — 시행 시드와 RID 로 결정론 파생."""
    x = SplitMix64(trial_seed ^ (rid * 0x9E37) ^ 0x52).next_u64()
    return bytes([(x >> 8) & 0xFF, x & 0xFF])


# ── 환경 자극(차량 상태) ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Env:
    """ECU 가 요청을 받는 순간의 차량 상태 스냅샷."""

    speed_kph: int = SPEED_STOPPED_KPH
    battery_mv: int = BATTERY_NOMINAL_MV
    door_open: bool = False

    def label(self) -> str:
        door = "open" if self.door_open else "closed"
        return f"speed={self.speed_kph}km/h, bat={self.battery_mv}mV, {door}"


ENV_NOMINAL = Env()


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def req_session(sub: int) -> bytes:
    return bytes([SID_DIAG_SESSION_CONTROL, sub])


def req_reset(sub: int = 0x01) -> bytes:
    return bytes([SID_ECU_RESET, sub])


def req_tester_present(sub: int = 0x00) -> bytes:
    return bytes([SID_TESTER_PRESENT, sub])


def req_read(did: int = DID_VIN) -> bytes:
    return bytes([SID_READ_DATA, (did >> 8) & 0xFF, did & 0xFF])


def req_seed(level: int = SEC_LEVEL_1) -> bytes:
    sub = SEC_SUB_SEED_L1 if level == SEC_LEVEL_1 else SEC_SUB_SEED_L2
    return bytes([SID_SECURITY_ACCESS, sub])


def req_key(level: int, key: int) -> bytes:
    sub = SEC_SUB_KEY_L1 if level == SEC_LEVEL_1 else SEC_SUB_KEY_L2
    return bytes([SID_SECURITY_ACCESS, sub]) + key.to_bytes(4, "big")


def req_io_control(
    did: int = DID_FAN,
    option: int = IO_SHORT_TERM,
    state: int | None = 0x80,
) -> bytes:
    head = bytes([SID_IO_CONTROL, (did >> 8) & 0xFF, did & 0xFF, option])
    if option == IO_SHORT_TERM:
        return head + bytes([0x00 if state is None else state])
    return head


def req_routine(
    sub: int = ROUTINE_START,
    rid: int = RID_FAN_LEARN,
    extra: bytes = b"",
) -> bytes:
    head = bytes(
        [SID_ROUTINE_CONTROL, sub, (rid >> 8) & 0xFF, rid & 0xFF]
    )
    return head + extra


# ── 요청·결정 ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class UdsRequest:
    """가상 ECU 에 도착한 진단 요청 1건."""

    data: bytes
    src: int = TESTER_SRC
    dst: int = ECU_DST

    @property
    def sid(self) -> int:
        return self.data[0] if self.data else 0

    def as_tuple(self) -> tuple[int, int, str]:
        return (self.src, self.dst, self.data.hex().upper())


@dataclass(frozen=True)
class Decision:
    """ECU 의 결정 1건 — 응답 바이트·판정 규칙·거친 검사 도메인."""

    response: bytes
    rule: str
    checked: tuple[str, ...]

    @property
    def positive(self) -> bool:
        return self.response[:1] != b"\x7f"

    @property
    def nrc(self) -> int | None:
        if self.positive or len(self.response) < 3:
            return None
        return self.response[2]


def _neg(
    sid: int,
    nrc: int,
    rule: str,
    checked: Sequence[str],
) -> Decision:
    """부정 응답 결정(0x7F SID NRC)."""
    return Decision(bytes([0x7F, sid, nrc]), rule, tuple(checked))


def _dedupe(items: Sequence[str]) -> tuple[str, ...]:
    """순서를 지키며 중복 도메인을 지운다."""
    return tuple(dict.fromkeys(items))


# ── 가상 ECU(기준 모드·결함 주입 공용) ──────────────────────────────────────


class UdsEcu:
    """0x2F·0x31 을 처리하는 가상 ECU — 결함 스위치가 비면 기준 ECU 다.

    처리 순서(0x2F): 길이 → 세션 → DID → 제어 옵션 → 보안 레벨 → 선행 조건
    (속도·배터리·도어) → 적용. 0x31: 길이 → 서브펑션 → 세션 → RID → 보안
    레벨 → 상태 기계(이미 실행·미시작·완료 전) → 시작 선행 조건 → 적용.

    세션 전환·S3 타임아웃·ECU 리셋은 보안을 잠그고 실행 중 루틴을 멈추며
    활성 강제 제어를 해제(출력 기본값 복귀)한다. 결함 스위치는 이 해제를
    건너뛰거나 검사 하나를 빠뜨린다.
    """

    def __init__(self, trial_seed: int) -> None:
        self.trial_seed = trial_seed
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.session = SESSION_DEFAULT
        self.unlocked_level = SEC_LEVEL_NONE
        self.pending_seeds: dict[int, int] = {}
        self.io_mode: dict[int, int] = {
            did: IO_MODE_ECU for did in IO_ORDER
        }
        self.io_output: dict[int, int] = {
            did: IO_DEFS[did].default_output for did in IO_ORDER
        }
        self.routine_state: dict[int, str] = {
            rid: ROUTINE_IDLE for rid in ROUTINE_ORDER
        }
        self.routine_start_t: dict[int, int] = {
            rid: -1 for rid in ROUTINE_ORDER
        }
        self.routine_due_t: dict[int, int] = {
            rid: -1 for rid in ROUTINE_ORDER
        }
        self.env = ENV_NOMINAL
        self.last_activity_t = 0
        self.last_release = ""
        self.s3_timeouts = 0
        self.session_changes = 0
        self.io_requests = 0
        self.routine_requests = 0
        self.io_accepted = 0
        self.routine_accepted = 0
        self.seeds_issued = 0
        self.unlock_success = 0
        self.audit_expected = 0
        self.audit_logged = 0

    # ── 상태 관측 ──
    def state_key(self) -> tuple[object, ...]:
        """수렴 판정용 상태 서명 — 세션·보안·제어 모드·출력·루틴 상태."""
        return (
            self.session,
            self.unlocked_level,
            tuple(self.io_mode[d] for d in IO_ORDER),
            tuple(self.io_output[d] for d in IO_ORDER),
            tuple(self.routine_state[r] for r in ROUTINE_ORDER),
        )

    def status_bytes(self) -> bytes:
        """0x22 0xF1F0 이 돌려주는 제어 상태 기록(모드·출력 2쌍)."""
        return bytes(
            [
                self.io_mode[DID_FAN],
                self.io_output[DID_FAN],
                self.io_mode[DID_THROTTLE],
                self.io_output[DID_THROTTLE],
            ]
        )

    def active_override(self) -> bool:
        """강제 제어(freeze·shortTerm)가 하나라도 걸려 있는가."""
        return any(self.io_mode[d] != IO_MODE_ECU for d in IO_ORDER)

    def _read_bytes(self, did: int) -> bytes:
        x = SplitMix64(self.trial_seed ^ (did * 0x9E37)).next_u64()
        return bytes([(x >> 8) & 0xFF, x & 0xFF])

    # ── 감사 ──
    def _log_action(self, kind: str) -> None:
        """강제 제어·루틴·해제 행동 1건을 감사 기록에 남긴다."""
        if kind == "io":
            self.io_accepted += 1
        elif kind == "routine":
            self.routine_accepted += 1
        self.audit_expected += 1
        if "audit_drop" not in self.faults:
            self.audit_logged += 1

    # ── 상태 전이 ──
    def _release_controls(self) -> None:
        for did in IO_ORDER:
            self.io_mode[did] = IO_MODE_ECU
            self.io_output[did] = IO_DEFS[did].default_output

    def _stop_routines(self) -> None:
        for rid in ROUTINE_ORDER:
            self.routine_state[rid] = ROUTINE_IDLE
            self.routine_start_t[rid] = -1
            self.routine_due_t[rid] = -1

    def _transition(
        self, new_session: int, cause: str, *, skip_release: bool
    ) -> None:
        """세션 전이 — 보안 잠금·루틴 정지·강제 제어 해제."""
        had_control = self.active_override()
        self.session = new_session
        self.session_changes += 1
        self.unlocked_level = SEC_LEVEL_NONE
        self.pending_seeds.clear()
        self._stop_routines()
        self.last_release = cause
        if skip_release:
            return
        self._release_controls()
        if had_control or cause == "s3_timeout":
            self._log_action("release")

    def tick(self, t: int) -> None:
        """S3 타임아웃 감시 — 비-default 세션에서 600 ms 무요청이면 복귀."""
        if (
            self.session != SESSION_DEFAULT
            and t - self.last_activity_t >= S3_TIMEOUT_MS
        ):
            self.s3_timeouts += 1
            skip = "s3_release_skip" in self.faults
            self._transition(
                SESSION_DEFAULT, "s3_timeout", skip_release=skip
            )

    # ── 요청 처리 ──
    def submit(self, req: UdsRequest, t: int, env: Env) -> Decision:
        self.env = env
        self.tick(t)
        self.last_activity_t = t
        data = req.data
        if not data:
            return _neg(0, NRC_SERVICE_NOT_SUPPORTED, RULE_SERVICE, ())
        sid = data[0]
        if sid == SID_DIAG_SESSION_CONTROL:
            return self._session_control(data)
        if sid == SID_ECU_RESET:
            return self._ecu_reset(data)
        if sid == SID_TESTER_PRESENT:
            return self._tester_present(data)
        if sid == SID_READ_DATA:
            return self._read_data(data)
        if sid == SID_SECURITY_ACCESS:
            return self._security_access(data)
        if sid == SID_IO_CONTROL:
            self.io_requests += 1
            return self._io_control(data, t)
        if sid == SID_ROUTINE_CONTROL:
            self.routine_requests += 1
            return self._routine_control(data, t)
        return _neg(sid, NRC_SERVICE_NOT_SUPPORTED, RULE_SERVICE, ())

    def _session_control(self, data: bytes) -> Decision:
        sid = SID_DIAG_SESSION_CONTROL
        if len(data) != 2:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH),),
            )
        sub = data[1]
        if sub not in SESSION_NAMES:
            return _neg(
                sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, ()
            )
        if sub != self.session:
            skip = (
                "session_release_skip" in self.faults
                and sub == SESSION_DEFAULT
            )
            self._transition(sub, "session_change", skip_release=skip)
        return Decision(
            bytes([0x50, sub]), RULE_ACCEPT, (str(Domain.PRECOND),)
        )

    def _ecu_reset(self, data: bytes) -> Decision:
        sid = SID_ECU_RESET
        if len(data) != 2:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH),),
            )
        sub = data[1]
        if sub not in (0x01, 0x02, 0x03):
            return _neg(
                sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, ()
            )
        self.session = SESSION_DEFAULT
        self.unlocked_level = SEC_LEVEL_NONE
        self.pending_seeds.clear()
        self._stop_routines()
        self._release_controls()
        self.last_release = "ecu_reset"
        return Decision(
            bytes([0x51, sub]), RULE_ACCEPT, (str(Domain.RELEASE),)
        )

    def _tester_present(self, data: bytes) -> Decision:
        sid = SID_TESTER_PRESENT
        if len(data) != 2:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH),),
            )
        if data[1] != 0x00:
            return _neg(
                sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, ()
            )
        return Decision(bytes([0x7E, 0x00]), RULE_ACCEPT, ())

    def _read_data(self, data: bytes) -> Decision:
        sid = SID_READ_DATA
        if len(data) != 3:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH),),
            )
        did = (data[1] << 8) | data[2]
        if did == DID_VIN:
            body = self._read_bytes(did)
            return Decision(
                bytes([0x62, data[1], data[2]]) + body, RULE_ACCEPT, ()
            )
        if did == DID_IO_STATUS:
            return Decision(
                bytes([0x62, data[1], data[2]]) + self.status_bytes(),
                RULE_ACCEPT,
                (str(Domain.RELEASE),),
            )
        return _neg(sid, NRC_REQUEST_OUT_OF_RANGE, RULE_DID_RANGE, ())

    def _security_access(self, data: bytes) -> Decision:
        sid = SID_SECURITY_ACCESS
        sec = (str(Domain.SECURITY),)
        if len(data) < 2:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH), *sec),
            )
        sub = data[1]
        if sub not in SEC_SUBS:
            return _neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, sec)
        level = (
            SEC_LEVEL_1
            if sub in (SEC_SUB_SEED_L1, SEC_SUB_KEY_L1)
            else SEC_LEVEL_2
        )
        is_seed = sub in (SEC_SUB_SEED_L1, SEC_SUB_SEED_L2)
        expected_len = 2 if is_seed else 6
        if len(data) != expected_len:
            return _neg(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                (str(Domain.LENGTH), *sec),
            )
        if self.session == SESSION_DEFAULT:
            return _neg(
                sid,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
                (str(Domain.PRECOND), *sec),
            )
        if is_seed:
            if self.unlocked_level >= level:
                return Decision(
                    bytes([0x67, sub, 0x00, 0x00, 0x00, 0x00]),
                    RULE_ACCEPT,
                    sec,
                )
            seed = seed_for(self.trial_seed, level - 1)
            self.pending_seeds[level] = seed
            self.seeds_issued += 1
            return Decision(
                bytes([0x67, sub]) + seed.to_bytes(4, "big"),
                RULE_ACCEPT,
                sec,
            )
        pending = self.pending_seeds.get(level)
        if pending is None:
            return _neg(
                sid, NRC_REQUEST_SEQUENCE_ERROR, RULE_SECURITY_SEED, sec
            )
        key = int.from_bytes(data[2:6], "big")
        if key != derive_key(pending):
            self.pending_seeds.pop(level, None)
            return _neg(sid, NRC_INVALID_KEY, RULE_INVALID_KEY, sec)
        if level > self.unlocked_level:
            self.unlocked_level = level
        self.pending_seeds.pop(level, None)
        self.unlock_success += 1
        return Decision(bytes([0x67, sub]), RULE_ACCEPT, sec)

    def _out_nrc(self, nrc: int) -> int:
        """결함 nrc_swap 이면 0x12 ↔ 0x11 매핑을 뒤바꾼다."""
        if "nrc_swap" in self.faults:
            if nrc == NRC_SUBFUNCTION_NOT_SUPPORTED:
                return NRC_SERVICE_NOT_SUPPORTED
            if nrc == NRC_SERVICE_NOT_SUPPORTED:
                return NRC_SUBFUNCTION_NOT_SUPPORTED
        return nrc

    def _reject(
        self,
        sid: int,
        nrc: int,
        rule: str,
        checked: Sequence[str],
    ) -> Decision:
        return _neg(sid, self._out_nrc(nrc), rule, _dedupe(checked))

    def _io_control(self, data: bytes, t: int) -> Decision:
        sid = SID_IO_CONTROL
        faults = self.faults
        checked: list[str] = [str(Domain.LENGTH)]
        if len(data) < 4:
            return self._reject(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH, checked
            )
        option = data[3]
        if option == IO_SHORT_TERM:
            expected: int | None = 5
        elif option in (IO_RETURN_TO_ECU, IO_RESET_TO_DEFAULT, IO_FREEZE):
            expected = 4
        else:
            expected = None
        length_ok = expected is None or len(data) == expected
        if not length_ok and "io_length_skip" not in faults:
            return self._reject(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH, checked
            )
        did = (data[1] << 8) | data[2]
        state = data[4] if len(data) >= 5 else 0x00

        checked.append(str(Domain.PRECOND))
        if (
            self.session == SESSION_DEFAULT
            and "session_check_skip" not in faults
        ):
            return self._reject(
                sid,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
                checked,
            )
        io_def = IO_DEFS.get(did)
        if io_def is None:
            return self._reject(
                sid, NRC_REQUEST_OUT_OF_RANGE, RULE_DID_RANGE, checked
            )
        if option not in IO_OPTIONS:
            return self._reject(
                sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, checked
            )

        checked.append(str(Domain.SECURITY))
        if "io_security_skip" not in faults:
            required = io_def.required_level
            if "security_level_underflow" in faults and required > 1:
                required -= 1
            if self.unlocked_level < required:
                return self._reject(
                    sid, NRC_SECURITY_ACCESS_DENIED, RULE_SECURITY, checked
                )

        if option in (IO_FREEZE, IO_SHORT_TERM):
            checked.extend(
                [str(Domain.PRECOND), str(Domain.INTERLOCK)]
            )
            if (
                self.env.speed_kph > 0
                and "precond_speed_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_SPEED,
                    checked,
                )
            if (
                self.env.battery_mv < BATTERY_MIN_MV
                and "battery_interlock_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_BATTERY,
                    checked,
                )
            if self.env.door_open and "door_interlock_skip" not in faults:
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_DOOR,
                    checked,
                )

        if option == IO_SHORT_TERM:
            self.io_mode[did] = IO_MODE_SHORT_TERM
            self.io_output[did] = state
            value = state
        elif option == IO_FREEZE:
            self.io_mode[did] = IO_MODE_FREEZE
            value = self.io_output[did]
        elif option == IO_RESET_TO_DEFAULT:
            self.io_mode[did] = IO_MODE_ECU
            self.io_output[did] = io_def.default_output
            value = self.io_output[did]
        else:
            self.io_mode[did] = IO_MODE_ECU
            self.io_output[did] = io_def.default_output
            value = self.io_output[did]
        self._log_action("io")
        if option == IO_RETURN_TO_ECU:
            checked.append(str(Domain.RELEASE))
        return Decision(
            bytes([0x6F, data[1], data[2], option, value]),
            RULE_ACCEPT,
            _dedupe(checked),
        )

    def _routine_control(self, data: bytes, t: int) -> Decision:
        sid = SID_ROUTINE_CONTROL
        faults = self.faults
        checked: list[str] = [str(Domain.STATE)]
        if len(data) < 4:
            return self._reject(
                sid, NRC_INCORRECT_LENGTH, RULE_LENGTH,
                [str(Domain.LENGTH)],
            )
        sub = data[1]
        rid = (data[2] << 8) | data[3]
        if sub not in ROUTINE_SUBS:
            return self._reject(
                sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_SUBFUNCTION, checked
            )
        if sub == ROUTINE_REQUEST_RESULTS:
            checked.append(str(Domain.TIMING))
        checked.append(str(Domain.PRECOND))
        if (
            self.session == SESSION_DEFAULT
            and "session_check_skip" not in faults
        ):
            return self._reject(
                sid,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
                checked,
            )
        rdef = ROUTINE_DEFS.get(rid)
        if rdef is None:
            return self._reject(
                sid, NRC_REQUEST_OUT_OF_RANGE, RULE_DID_RANGE, checked
            )
        checked.append(str(Domain.SECURITY))
        if (
            "routine_security_skip" not in faults
            and self.unlocked_level < rdef.required_level
        ):
            return self._reject(
                sid, NRC_SECURITY_ACCESS_DENIED, RULE_SECURITY, checked
            )
        state = self.routine_state[rid]
        if sub == ROUTINE_START:
            if (
                state == ROUTINE_RUNNING
                and "routine_dup_start_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_ROUTINE_RUNNING_START,
                    checked,
                )
            checked.append(str(Domain.INTERLOCK))
            if (
                self.env.speed_kph > 0
                and "precond_speed_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_SPEED,
                    checked,
                )
            if (
                rdef.needs_battery
                and self.env.battery_mv < BATTERY_MIN_MV
                and "battery_interlock_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_BATTERY,
                    checked,
                )
            if (
                rdef.needs_door_closed
                and self.env.door_open
                and "door_interlock_skip" not in faults
            ):
                return self._reject(
                    sid,
                    NRC_CONDITIONS_NOT_CORRECT,
                    RULE_PRECOND_DOOR,
                    checked,
                )
            if state != ROUTINE_RUNNING:
                self.routine_state[rid] = ROUTINE_RUNNING
                self.routine_start_t[rid] = t
                self.routine_due_t[rid] = t + rdef.duration_ms
            self._log_action("routine")
            return Decision(
                bytes([0x71, sub, data[2], data[3], 0x00]),
                RULE_ACCEPT,
                _dedupe(checked),
            )
        if sub == ROUTINE_STOP:
            if state != ROUTINE_RUNNING:
                if "routine_stop_idle_skip" in faults:
                    return Decision(
                        bytes([0x71, sub, data[2], data[3], 0x00]),
                        RULE_ACCEPT,
                        _dedupe(checked),
                    )
                return self._reject(
                    sid,
                    NRC_REQUEST_SEQUENCE_ERROR,
                    RULE_ROUTINE_IDLE_STOP,
                    checked,
                )
            self.routine_state[rid] = ROUTINE_IDLE
            self.routine_start_t[rid] = -1
            self.routine_due_t[rid] = -1
            self._log_action("routine")
            return Decision(
                bytes([0x71, sub, data[2], data[3], 0x00]),
                RULE_ACCEPT,
                _dedupe(checked),
            )
        # requestRoutineResults (0x03)
        if state == ROUTINE_RUNNING and t >= self.routine_due_t[rid]:
            self.routine_state[rid] = ROUTINE_DONE
            state = ROUTINE_DONE
        result = routine_result_bytes(self.trial_seed, rid)
        if state == ROUTINE_IDLE:
            if "routine_results_idle_skip" in faults:
                return Decision(
                    bytes([0x71, sub, data[2], data[3], 0x00, 0x00]),
                    RULE_ACCEPT,
                    _dedupe(checked),
                )
            return self._reject(
                sid,
                NRC_REQUEST_SEQUENCE_ERROR,
                RULE_ROUTINE_IDLE_RESULTS,
                checked,
            )
        if state == ROUTINE_RUNNING:
            if "routine_result_early" in faults:
                return Decision(
                    bytes([0x71, sub, data[2], data[3]]) + result,
                    RULE_ACCEPT,
                    _dedupe(checked),
                )
            return self._reject(
                sid,
                NRC_CONDITIONS_NOT_CORRECT,
                RULE_ROUTINE_NOT_COMPLETE,
                checked,
            )
        return Decision(
            bytes([0x71, sub, data[2], data[3]]) + result,
            RULE_ACCEPT,
            _dedupe(checked),
        )


# ── 응답 불일치 분류 ─────────────────────────────────────────────────────────


def classify_mismatch(
    *,
    sid: int,
    did: int | None,
    ref_rule: str,
    ref_response: bytes,
    act_response: bytes,
    unlocked_level: int,
    last_release: str,
) -> str:
    """기준 ECU 와 결함 ECU 의 응답 차이를 감독관 사유 키로 분류한다.

    기준 ECU 의 거부 규칙(ref_rule)과 그 요청의 자극 속성(서비스 · DID ·
    해제 직전 보안 레벨 · 마지막 해제 원인)을 함께 본다.
    """
    if ref_rule == RULE_PRECOND_SPEED:
        return "io_control_at_speed"
    if ref_rule == RULE_SESSION:
        return "io_control_in_default_session"
    if ref_rule == RULE_SECURITY:
        if sid == SID_ROUTINE_CONTROL:
            return "routine_start_without_security"
        if sid == SID_IO_CONTROL:
            if unlocked_level == SEC_LEVEL_NONE:
                return "io_control_without_security"
            return "security_level_underflow"
        return UNCLASSIFIED_REASON
    if ref_rule == RULE_PRECOND_BATTERY:
        return "battery_low_interlock_ignored"
    if ref_rule == RULE_PRECOND_DOOR:
        return "door_open_interlock_ignored"
    if ref_rule == RULE_ROUTINE_RUNNING_START:
        return "routine_duplicate_start_allowed"
    if ref_rule == RULE_ROUTINE_IDLE_STOP:
        return "routine_stop_without_start_allowed"
    if ref_rule == RULE_ROUTINE_IDLE_RESULTS:
        return "routine_results_without_start_allowed"
    if ref_rule == RULE_ROUTINE_NOT_COMPLETE:
        return "routine_result_before_complete"
    if ref_rule == RULE_LENGTH:
        return "invalid_length_accepted"
    if (
        ref_rule == RULE_SUBFUNCTION
        and ref_response[:1] == b"\x7f"
        and act_response[:1] == b"\x7f"
        and len(ref_response) >= 3
        and len(act_response) >= 3
        and ref_response[2] != act_response[2]
    ):
        return "subfunction_nrc_error"
    if (
        ref_rule == RULE_ACCEPT
        and sid == SID_READ_DATA
        and did == DID_IO_STATUS
        and ref_response[:1] == b"\x62"
        and act_response[:1] == b"\x62"
        and ref_response != act_response
    ):
        if last_release == "s3_timeout":
            return "s3_timeout_control_stuck"
        return "return_control_omitted_on_session_change"
    return UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


class ControlMonitor:
    """0x2F·0x31 감독관 — 8개 도메인 불변식을 감시한다.

    기준 ECU(결함 스위치 없음)의 응답을 정답으로 두고 실제 ECU 의 응답을
    대조한다. 어긋난 관측은 사유 키로 기록해 래치하고, 기준 ECU 가 그
    요청에서 거친 검사 도메인이 위반 없이 통과한 관측이 나오면 래치를 푼다.
    RELEASE 도메인은 상태(제어 모드·출력)가 기준과 같아진 관측에서만 푼다.
    상태가 아직 어긋나 있는 동안의 후속 불일치는 cascade 로 묶어 처음 사유
    하나로 센다.
    """

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        self.active_cause: str | None = None
        self.checkpoints = 0
        self.flags = 0

    def _flag(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.latched[kind] = t
        self.flags += 1

    def _clear_domain(self, t: int, domain: str) -> None:
        before = len(self.latched)
        for kind in list(self.latched):
            if FAULT_DOMAINS[kind] == domain:
                del self.latched[kind]
        if before and not self.latched:
            self.latched_cleared_t = t

    def checkpoint(
        self,
        t: int,
        evaluated: set[str],
        mismatch: bool,
        specific: str | None,
        converged: bool,
    ) -> None:
        """점검 1회 — 위반은 래치, 위반 없는 도메인은 래치 해소."""
        self.checkpoints += 1
        reasons: list[str] = []
        if mismatch:
            cause = self.active_cause or specific
            if cause is None:
                cause = UNCLASSIFIED_REASON
            if self.active_cause is None:
                self.active_cause = cause
            reasons.append(cause)
        flagged_domains = {FAULT_DOMAINS[r] for r in reasons}
        for reason in reasons:
            self._flag(t, reason)
        for domain in sorted(evaluated):
            if domain in flagged_domains:
                continue
            if domain == str(Domain.RELEASE) and not converged:
                continue
            self._clear_domain(t, domain)
        if converged:
            self.active_cause = None

    def active_domains(self) -> tuple[str, ...]:
        return tuple(sorted({FAULT_DOMAINS[k] for k in self.fault_counts}))
