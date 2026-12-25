"""가상 UDS(ISO 14229 스타일) 진단 서버 — 차량 SW QA #2.

표준 라이브러리만으로 진단 세션·보안 접근·DID 읽기·DTC 읽기/소거·
TesterPresent 를 처리하는 모의 ECU 를 만든다. 표준의 전체 서비스·전체 상태
비트 규칙을 인증한 구현이 아니라 실험용 부분집합이며, Seed/Key 변환도
OEM 알고리즘이 아닌 공개 모의 함수다.

    · 세션: Default(0x01) / Extended(0x03), S3 타이머 5,000 ms
    · 서비스: 0x10·0x22·0x19·0x14·0x27·0x3E (미지원 서비스 0x11)
    · NRC: 0x11·0x12·0x13·0x22·0x24·0x31·0x33·0x35·0x37·0x78·0x7E·0x7F
    · DTC 디바운싱: 연속 실패 3표본에 Failed · 6표본에 Confirmed · 3표본 정상에 Healed
    · 응답 지연: 빠른 응답 2~12 ms, 느린 서비스는 0x78(ResponsePending) 뒤 60~95 ms
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# ── UDS 상수 ─────────────────────────────────────────────────────────────────
SID_DIAGNOSTIC_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_CLEAR_DIAGNOSTIC_INFORMATION = 0x14
SID_READ_DTC_INFORMATION = 0x19
SID_READ_DATA_BY_IDENTIFIER = 0x22
SID_SECURITY_ACCESS = 0x27
SID_WRITE_DATA_BY_IDENTIFIER = 0x2E
SID_ROUTINE_CONTROL = 0x31
SID_TESTER_PRESENT = 0x3E
SID_NEGATIVE_RESPONSE = 0x7F

SESSION_DEFAULT = 0x01
SESSION_EXTENDED = 0x03

NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_MESSAGE_LENGTH = 0x13
NRC_CONDITIONS_NOT_CORRECT = 0x22
NRC_REQUEST_SEQUENCE_ERROR = 0x24
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35
NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED = 0x37
NRC_RESPONSE_PENDING = 0x78
NRC_SUBFUNCTION_NOT_IN_SESSION = 0x7E
NRC_SERVICE_NOT_IN_SESSION = 0x7F

SERVICE_NAMES: dict[int, str] = {
    0x10: "DiagnosticSessionControl",
    0x11: "ECUReset",
    0x14: "ClearDiagnosticInformation",
    0x19: "ReadDTCInformation",
    0x22: "ReadDataByIdentifier",
    0x27: "SecurityAccess",
    0x2E: "WriteDataByIdentifier",
    0x31: "RoutineControl",
    0x3E: "TesterPresent",
}

NRC_NAMES: dict[int, str] = {
    0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLengthOrInvalidFormat",
    0x22: "conditionsNotCorrect",
    0x24: "requestSequenceError",
    0x31: "requestOutOfRange",
    0x33: "securityAccessDenied",
    0x35: "invalidKey",
    0x37: "requiredTimeDelayNotExpired",
    0x78: "requestCorrectlyReceived-ResponsePending",
    0x7E: "subFunctionNotSupportedInActiveSession",
    0x7F: "serviceNotSupportedInActiveSession",
}

# ── DTC 상태 비트(ISO 14229-1 DTCStatus) ──────────────────────────────────────
DTC_TEST_FAILED = 0x01
DTC_TEST_FAILED_THIS_CYCLE = 0x02
DTC_PENDING = 0x04
DTC_CONFIRMED = 0x08
DTC_TEST_NOT_COMPLETED_SINCE_CLEAR = 0x10
DTC_TEST_FAILED_SINCE_CLEAR = 0x20
DTC_TEST_NOT_COMPLETED_THIS_CYCLE = 0x40
DTC_WARNING_INDICATOR = 0x80

STATUS_BIT_NAMES: dict[int, str] = {
    0x01: "testFailed",
    0x02: "testFailedThisOperationCycle",
    0x04: "pendingDTC",
    0x08: "confirmedDTC",
    0x10: "testNotCompletedSinceLastClear",
    0x20: "testFailedSinceLastClear",
    0x40: "testNotCompletedThisOperationCycle",
    0x80: "warningIndicatorRequested",
}

# ── 가상 DID 목록 ────────────────────────────────────────────────────────────
VIN = b"KNAGU81BPA1234567"
PART_NUMBER = b"39100-KD000"
SW_VERSION = b"SW 1.4.2"
CAL_SIGNATURE = b"CAL-SIG-4A7F90C2"

PUBLIC_DIDS: dict[int, bytes] = {
    0xF190: VIN,
    0xF187: PART_NUMBER,
    0xF195: SW_VERSION,
    0x0100: b"UDS-SIM",
}
PROTECTED_DIDS: dict[int, bytes] = {
    0xF1A0: CAL_SIGNATURE,
}
PUBLIC_DID_NAMES: dict[int, str] = {
    0xF190: "VIN",
    0xF187: "부품 번호",
    0xF195: "소프트웨어 버전",
    0x0100: "시뮬레이터 식별",
}
PROTECTED_DID_NAMES: dict[int, str] = {
    0xF1A0: "보정 서명(보호 DID)",
}

# ── 가상 DTC 목록 ────────────────────────────────────────────────────────────
DTC_MOTOR_TORQUE = 0xC10001
DTC_COOLANT_TEMP = 0xC10002
DTC_BUS_TIMEOUT = 0xC10003


@dataclass(frozen=True)
class DtcSpec:
    """DTC 한 건의 코드·키·설명."""

    code: int
    key: str
    title: str


DTC_SPECS: tuple[DtcSpec, ...] = (
    DtcSpec(DTC_MOTOR_TORQUE, "motor_torque", "모터 토크 센서 범위 초과"),
    DtcSpec(DTC_COOLANT_TEMP, "coolant_temp", "냉각수 온도 센서 회로 이상"),
    DtcSpec(DTC_BUS_TIMEOUT, "bus_timeout", "통신 버스 타임아웃"),
)

# ── 응답 시간·보안·디바운스 계약 ─────────────────────────────────────────────
P2_MS = 50.0
P2_STAR_MS = 5000.0
S3_MS = 5000.0
N_CR_MS = 1000.0
SECURITY_LOCKOUT_MS = 10000.0
SECURITY_FAIL_ATTEMPTS = 3
SAMPLE_PERIOD_MS = 10.0

FAIL_THRESHOLD = 3
CONFIRM_THRESHOLD = 6
HEAL_THRESHOLD = 3

SEED_KEY_XOR = 0x5A5A5A5A
SEED_KEY_ROTATE_BITS = 5

FAST_DELAY_MIN_MS = 2.0
FAST_DELAY_MAX_MS = 12.0
SLOW_PENDING_MIN_MS = 3.0
SLOW_PENDING_MAX_MS = 10.0
SLOW_FINAL_MIN_MS = 60.0
SLOW_FINAL_MAX_MS = 95.0

_MASK64 = (1 << 64) - 1


class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    def __init__(self, seed: int) -> None:
        self.state = seed & _MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & _MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
        return z ^ (z >> 31)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))


def mock_key_from_seed(seed: int) -> int:
    """모의 Seed→Key 변환 — 좌회전 5비트 뒤 0x5A5A5A5A XOR(OEM 알고리즘 아님)."""
    seed &= 0xFFFFFFFF
    rot = ((seed << SEED_KEY_ROTATE_BITS) | (seed >> (32 - SEED_KEY_ROTATE_BITS)))
    return (rot ^ SEED_KEY_XOR) & 0xFFFFFFFF


def misclassify_nrc(nrc: int) -> int:
    """NRC 오분류 결함 — 0x13↔0x12, 0x7E·0x7F→0x11."""
    return {
        0x13: 0x12,
        0x12: 0x11,
        0x7E: 0x11,
        0x7F: 0x11,
    }.get(nrc, nrc)


@dataclass(frozen=True)
class ServerFaults:
    """ECU 동작 결함 주입 스위치(시나리오마다 하나씩 켠다)."""

    ignore_s3_timeout: bool = False
    nrc_misclassify: bool = False
    skip_security_check: bool = False
    no_lockout: bool = False
    confirm_on_chatter: bool = False
    confirm_offset: int = 0
    heal_stuck: bool = False
    heal_early: bool = False
    clear_ignores_conditions: bool = False
    clear_refuses_valid: bool = False


@dataclass(frozen=True)
class DebounceFaults:
    """DTC 디바운서에 내려보내는 결함 스위치."""

    confirm_offset: int = 0
    ignore_pass_reset: bool = False
    heal_stuck: bool = False
    heal_early: bool = False


@dataclass(frozen=True)
class DebounceConfig:
    """DTC 디바운스 문턱(연속 표본 수)."""

    fail_threshold: int = FAIL_THRESHOLD
    confirm_threshold: int = CONFIRM_THRESHOLD
    heal_threshold: int = HEAL_THRESHOLD


@dataclass
class ReplyPlan:
    """서버가 만든 응답 계획 — 최종 응답과 그 전 0x78 예약."""

    final: bytes | None
    final_delay_ms: float
    pending: bytes | None = None
    pending_delay_ms: float = 0.0


class DtcDebouncer:
    """Fault Counter 기반 Prefailed/Failed/Confirmed/Pending/Healed 상태 기계."""

    def __init__(
        self,
        code: int,
        config: DebounceConfig | None = None,
        faults: DebounceFaults | None = None,
    ) -> None:
        self.code = code
        self.config = config or DebounceConfig()
        self.faults = faults or DebounceFaults()
        self.state = "PASSED"
        self.status = 0
        self.fail_streak = 0
        self.pass_streak = 0
        self.samples = 0
        self.failed_at_sample: int | None = None
        self.confirmed_at_sample: int | None = None
        self.healed_at_sample: int | None = None

    def clear(self) -> None:
        """ClearDiagnosticInformation — 상태·카운터·이력을 모두 지운다."""
        self.state = "PASSED"
        self.status = 0
        self.fail_streak = 0
        self.pass_streak = 0
        self.samples = 0
        self.failed_at_sample = None
        self.confirmed_at_sample = None
        self.healed_at_sample = None

    def feed(self, failed: bool) -> str:
        """모니터 표본 한 개를 먹이고 새 상태 이름을 돌려준다."""
        self.samples += 1
        if failed:
            return self._feed_failed()
        return self._feed_passed()

    def _feed_failed(self) -> str:
        self.pass_streak = 0
        self.fail_streak += 1
        if self.fail_streak < self.config.fail_threshold:
            if self.state in ("PASSED", "HEALED"):
                self.state = "PREFAILED"
            return self.state
        if not (self.status & DTC_TEST_FAILED):
            self.failed_at_sample = self.samples
        self.status |= (
            DTC_TEST_FAILED
            | DTC_TEST_FAILED_THIS_CYCLE
            | DTC_PENDING
            | DTC_TEST_FAILED_SINCE_CLEAR
        )
        confirm_at = max(
            1, self.config.confirm_threshold + self.faults.confirm_offset
        )
        if self.fail_streak >= confirm_at:
            if not (self.status & DTC_CONFIRMED):
                self.confirmed_at_sample = self.samples
            self.status |= DTC_CONFIRMED | DTC_WARNING_INDICATOR
            self.state = "CONFIRMED"
        elif self.state != "CONFIRMED":
            self.state = "FAILED"
        return self.state

    def _feed_passed(self) -> str:
        self.pass_streak += 1
        if not self.faults.ignore_pass_reset:
            self.fail_streak = 0
        if self.faults.heal_stuck or not (self.status & DTC_TEST_FAILED):
            return self.state
        heal_at = 1 if self.faults.heal_early else self.config.heal_threshold
        if self.pass_streak >= heal_at:
            self.status &= ~(
                DTC_TEST_FAILED
                | DTC_TEST_FAILED_THIS_CYCLE
                | DTC_PENDING
                | DTC_WARNING_INDICATOR
            )
            self.state = "HEALED"
            self.healed_at_sample = self.samples
        return self.state

    def matches(self, mask: int) -> bool:
        """ReadDTCInformation 상태 마스크에 걸리는지."""
        return bool(self.status & mask)


def status_bits(status: int) -> list[str]:
    """상태 바이트에서 켜진 비트 이름 목록."""
    return [
        name
        for bit, name in STATUS_BIT_NAMES.items()
        if status & bit
    ]


class UdsServer:
    """가상 UDS 진단 서버(모의 ECU)."""

    def __init__(
        self,
        seed: int,
        faults: ServerFaults | None = None,
        config: DebounceConfig | None = None,
    ) -> None:
        self.rng = SplitMix64(seed)
        self.faults = faults or ServerFaults()
        self.debounce_config = config or DebounceConfig()
        self.session = SESSION_DEFAULT
        self.s3_deadline_ms: float | None = None
        self.security_unlocked = False
        self.seed_issued: int | None = None
        self.seed_counter = 0
        self.security_fail_count = 0
        self.security_lock_until_ms = 0.0
        self.vehicle_speed_kph = 0.0
        self.request_count = 0
        self.s3_expirations = 0
        self.security_fail_events = 0
        self.security_lock_events = 0
        self.security_unlock_count = 0
        self.clear_count = 0
        debounce_faults = DebounceFaults(
            confirm_offset=self.faults.confirm_offset,
            ignore_pass_reset=self.faults.confirm_on_chatter,
            heal_stuck=self.faults.heal_stuck,
            heal_early=self.faults.heal_early,
        )
        self.dtcs: list[DtcDebouncer] = [
            DtcDebouncer(spec.code, self.debounce_config, debounce_faults)
            for spec in DTC_SPECS
        ]

    # ── 시간 진행 ────────────────────────────────────────────────────────────
    def advance(self, now_ms: float) -> None:
        """S3 타임아웃을 판정한다 — Extended 세션이면 Default 로 돌아간다."""
        if self.session != SESSION_EXTENDED or self.s3_deadline_ms is None:
            return
        if now_ms <= self.s3_deadline_ms:
            return
        self.s3_expirations += 1
        if self.faults.ignore_s3_timeout:
            self.s3_deadline_ms = now_ms + S3_MS
            return
        self.session = SESSION_DEFAULT
        self.security_unlocked = False
        self.seed_issued = None
        self.s3_deadline_ms = None

    def sample_dtc(self, index: int, failed: bool, now_ms: float) -> str:
        """모니터 표본 한 개를 DTC 디바운서에 넣는다."""
        self.advance(now_ms)
        return self.dtcs[index].feed(failed)

    # ── 응답 계획 ────────────────────────────────────────────────────────────
    def _fast(self, response: bytes) -> ReplyPlan:
        return ReplyPlan(
            final=response,
            final_delay_ms=self.rng.uniform(FAST_DELAY_MIN_MS, FAST_DELAY_MAX_MS),
        )

    def _slow(self, sid: int, response: bytes) -> ReplyPlan:
        return ReplyPlan(
            final=response,
            final_delay_ms=self.rng.uniform(SLOW_FINAL_MIN_MS, SLOW_FINAL_MAX_MS),
            pending=bytes([SID_NEGATIVE_RESPONSE, sid, NRC_RESPONSE_PENDING]),
            pending_delay_ms=self.rng.uniform(SLOW_PENDING_MIN_MS, SLOW_PENDING_MAX_MS),
        )

    def _neg(self, sid: int, nrc: int) -> ReplyPlan:
        code = misclassify_nrc(nrc) if self.faults.nrc_misclassify else nrc
        return self._fast(bytes([SID_NEGATIVE_RESPONSE, sid, code]))

    @staticmethod
    def _suppressed(suppress: bool, plan: ReplyPlan) -> ReplyPlan:
        if suppress:
            return ReplyPlan(final=None, final_delay_ms=0.0)
        return plan

    # ── 요청 처리 ────────────────────────────────────────────────────────────
    def handle(self, payload: bytes, now_ms: float) -> ReplyPlan:
        """요청 메시지 하나를 처리해 응답 계획을 돌려준다."""
        self.advance(now_ms)
        if self.session == SESSION_EXTENDED:
            self.s3_deadline_ms = now_ms + S3_MS
        self.request_count += 1
        if len(payload) == 0:
            return self._neg(0x00, NRC_INCORRECT_MESSAGE_LENGTH)
        sid = payload[0]
        if sid == SID_DIAGNOSTIC_SESSION_CONTROL:
            return self._session_control(payload, now_ms)
        if sid == SID_TESTER_PRESENT:
            return self._tester_present(payload)
        if sid == SID_READ_DATA_BY_IDENTIFIER:
            return self._read_did(payload)
        if sid == SID_READ_DTC_INFORMATION:
            return self._read_dtc(payload)
        if sid == SID_CLEAR_DIAGNOSTIC_INFORMATION:
            return self._clear_dtc(payload)
        if sid == SID_SECURITY_ACCESS:
            return self._security_access(payload, now_ms)
        return self._neg(sid, NRC_SERVICE_NOT_SUPPORTED)

    def _session_control(self, payload: bytes, now_ms: float) -> ReplyPlan:
        if len(payload) != 2:
            return self._neg(SID_DIAGNOSTIC_SESSION_CONTROL,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        sub = payload[1] & 0x7F
        suppress = bool(payload[1] & 0x80)
        if sub == SESSION_DEFAULT:
            self.session = SESSION_DEFAULT
            self.security_unlocked = False
            self.seed_issued = None
            self.s3_deadline_ms = None
            return self._suppressed(suppress, self._fast(bytes([0x50, 0x01])))
        if sub == SESSION_EXTENDED:
            self.session = SESSION_EXTENDED
            self.s3_deadline_ms = now_ms + S3_MS
            p2_star_units = int(self.p2_star_units())
            response = bytes(
                [
                    0x50,
                    0x03,
                    (int(P2_MS) >> 8) & 0xFF,
                    int(P2_MS) & 0xFF,
                    (p2_star_units >> 8) & 0xFF,
                    p2_star_units & 0xFF,
                ]
            )
            return self._suppressed(suppress, self._fast(response))
        return self._neg(SID_DIAGNOSTIC_SESSION_CONTROL,
                         NRC_SUBFUNCTION_NOT_SUPPORTED)

    @staticmethod
    def p2_star_units() -> int:
        """P2* 를 ISO 14229 응답 인코딩 단위(10 ms)로 바꾼다."""
        return int(P2_STAR_MS // 10.0)

    def _tester_present(self, payload: bytes) -> ReplyPlan:
        if len(payload) != 2:
            return self._neg(SID_TESTER_PRESENT, NRC_INCORRECT_MESSAGE_LENGTH)
        sub = payload[1] & 0x7F
        suppress = bool(payload[1] & 0x80)
        if sub != 0x00:
            return self._neg(SID_TESTER_PRESENT, NRC_SUBFUNCTION_NOT_SUPPORTED)
        return self._suppressed(suppress, self._fast(bytes([0x7E, 0x00])))

    def _read_did(self, payload: bytes) -> ReplyPlan:
        if len(payload) < 3 or (len(payload) - 1) % 2 != 0:
            return self._neg(SID_READ_DATA_BY_IDENTIFIER,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        out = bytearray([0x62])
        for offset in range(1, len(payload), 2):
            did = (payload[offset] << 8) | payload[offset + 1]
            if did in PUBLIC_DIDS:
                data = PUBLIC_DIDS[did]
            elif did in PROTECTED_DIDS:
                if not self.security_unlocked and not self.faults.skip_security_check:
                    return self._neg(SID_READ_DATA_BY_IDENTIFIER,
                                     NRC_SECURITY_ACCESS_DENIED)
                data = PROTECTED_DIDS[did]
            else:
                return self._neg(SID_READ_DATA_BY_IDENTIFIER,
                                 NRC_REQUEST_OUT_OF_RANGE)
            out.extend(payload[offset : offset + 2])
            out.extend(data)
        return self._fast(bytes(out))

    def _read_dtc(self, payload: bytes) -> ReplyPlan:
        if len(payload) < 2:
            return self._neg(SID_READ_DTC_INFORMATION,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        sub = payload[1] & 0x7F
        suppress = bool(payload[1] & 0x80)
        if sub == 0x02:
            if len(payload) != 3:
                return self._neg(SID_READ_DTC_INFORMATION,
                                 NRC_INCORRECT_MESSAGE_LENGTH)
            mask = payload[2]
            records = bytearray()
            for dtc in self.dtcs:
                if dtc.matches(mask):
                    records.extend(dtc.code.to_bytes(3, "big"))
                    records.append(dtc.status)
            response = bytes([0x59, 0x02, 0xFF]) + bytes(records)
            return self._suppressed(suppress,
                                    self._slow(SID_READ_DTC_INFORMATION, response))
        if sub == 0x01:
            if len(payload) != 3:
                return self._neg(SID_READ_DTC_INFORMATION,
                                 NRC_INCORRECT_MESSAGE_LENGTH)
            mask = payload[2]
            count = sum(1 for dtc in self.dtcs if dtc.matches(mask))
            response = bytes(
                [0x59, 0x01, 0xFF, 0x00, (count >> 8) & 0xFF, count & 0xFF]
            )
            return self._fast(response)
        return self._neg(SID_READ_DTC_INFORMATION, NRC_SUBFUNCTION_NOT_SUPPORTED)

    def _clear_dtc(self, payload: bytes) -> ReplyPlan:
        if len(payload) != 4:
            return self._neg(SID_CLEAR_DIAGNOSTIC_INFORMATION,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        if self.session != SESSION_EXTENDED:
            return self._neg(SID_CLEAR_DIAGNOSTIC_INFORMATION,
                             NRC_SERVICE_NOT_IN_SESSION)
        group = int.from_bytes(payload[1:4], "big")
        if group != 0xFFFFFF:
            return self._neg(SID_CLEAR_DIAGNOSTIC_INFORMATION,
                             NRC_REQUEST_OUT_OF_RANGE)
        active_fault = any(d.status & DTC_TEST_FAILED for d in self.dtcs)
        conditions_ok = self.vehicle_speed_kph <= 0.0 and not active_fault
        if self.faults.clear_refuses_valid:
            return self._neg(SID_CLEAR_DIAGNOSTIC_INFORMATION,
                             NRC_CONDITIONS_NOT_CORRECT)
        if not conditions_ok and not self.faults.clear_ignores_conditions:
            return self._neg(SID_CLEAR_DIAGNOSTIC_INFORMATION,
                             NRC_CONDITIONS_NOT_CORRECT)
        for dtc in self.dtcs:
            dtc.clear()
        self.clear_count += 1
        return self._fast(bytes([0x54]))

    def _security_access(self, payload: bytes, now_ms: float) -> ReplyPlan:
        if len(payload) < 2:
            return self._neg(SID_SECURITY_ACCESS,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        sub = payload[1] & 0x7F
        if self.session != SESSION_EXTENDED:
            return self._neg(SID_SECURITY_ACCESS, NRC_SUBFUNCTION_NOT_IN_SESSION)
        if sub not in (0x01, 0x02):
            return self._neg(SID_SECURITY_ACCESS, NRC_SUBFUNCTION_NOT_SUPPORTED)
        lock_active = (
            now_ms < self.security_lock_until_ms and not self.faults.no_lockout
        )
        if lock_active:
            return self._neg(SID_SECURITY_ACCESS,
                             NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED)
        if self.security_lock_until_ms > 0.0 and now_ms >= self.security_lock_until_ms:
            self.security_fail_count = 0
            self.security_lock_until_ms = 0.0
        if sub == 0x01:
            if len(payload) != 2:
                return self._neg(SID_SECURITY_ACCESS,
                                 NRC_INCORRECT_MESSAGE_LENGTH)
            if self.security_unlocked:
                return self._fast(bytes([0x67, 0x01, 0, 0, 0, 0]))
            self.seed_counter += 1
            seed = self.rng.next_u64() & 0xFFFFFFFF
            if seed == 0:
                seed = 0xA5A5A5A5
            self.seed_issued = seed
            response = bytes([0x67, 0x01]) + seed.to_bytes(4, "big")
            return self._slow(SID_SECURITY_ACCESS, response)
        if len(payload) != 6:
            return self._neg(SID_SECURITY_ACCESS,
                             NRC_INCORRECT_MESSAGE_LENGTH)
        if self.seed_issued is None:
            return self._neg(SID_SECURITY_ACCESS, NRC_REQUEST_SEQUENCE_ERROR)
        key = int.from_bytes(payload[2:6], "big")
        expected = mock_key_from_seed(self.seed_issued)
        self.seed_issued = None
        if key == expected:
            self.security_unlocked = True
            self.security_fail_count = 0
            self.security_unlock_count += 1
            return self._fast(bytes([0x67, 0x02]))
        self.security_fail_count += 1
        self.security_fail_events += 1
        if (
            self.security_fail_count >= SECURITY_FAIL_ATTEMPTS
            and not self.faults.no_lockout
        ):
            self.security_lock_until_ms = now_ms + SECURITY_LOCKOUT_MS
            self.security_lock_events += 1
        return self._neg(SID_SECURITY_ACCESS, NRC_INVALID_KEY)

    # ── 요약 ────────────────────────────────────────────────────────────────
    def dtc_status_bytes(self) -> dict[str, Any]:
        """DTC 별 상태 바이트·비트 이름(디버그·게이트 확인용)."""
        return {
            f"0x{dtc.code:06X}": {
                "status": f"0x{dtc.status:02X}",
                "state": dtc.state,
                "bits": status_bits(dtc.status),
                "samples": dtc.samples,
            }
            for dtc in self.dtcs
        }
