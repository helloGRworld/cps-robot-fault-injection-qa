"""차량 SW QA #24 — UDS S3 세션 타임아웃 · TesterPresent(0x3E) 상태 복귀 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·ECU·UDS 스택이 아니며
실차 진단 통신과 무관하다. ISO 14229-1 스타일의 S3Server 타이머(5 s) ·
TesterPresent(0x3E 0x00 / 0x80) · DiagnosticSessionControl(0x10) ·
SecurityAccess(0x27) · CommunicationControl(0x28) · WriteDataByIdentifier(0x2E) ·
ReadDataByIdentifier(0x22) · ECUReset(0x11) 을 단순화한 합성 규칙으로 만든
가상 서버 2대(기준·결함)를 락스텝 대조한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 24
TITLE = "차량 SW QA #24: UDS S3 세션 타임아웃·TesterPresent 상태 복귀"
EXPERIMENT = "vehicle_sw/s3_testerpresent"
BASE_SEED = 20261247
DEFAULT_TRIALS = 200

# ── 합성 UDS 규칙 상수 ───────────────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

S3_TIMEOUT_MS = 5000
S3_TIMEOUT_SHORT_MS = 4000

SESSION_DEFAULT = 0x01
SESSION_PROGRAMMING = 0x02
SESSION_EXTENDED = 0x03
SESSION_ORDER: tuple[int, ...] = (
    SESSION_DEFAULT,
    SESSION_PROGRAMMING,
    SESSION_EXTENDED,
)

SID_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_READ_DID = 0x22
SID_SECURITY_ACCESS = 0x27
SID_COMM_CONTROL = 0x28
SID_WRITE_DID = 0x2E
SID_TESTER_PRESENT = 0x3E
SID_UNKNOWN_PROBE = 0x99

RECOGNIZED_SIDS: tuple[int, ...] = (
    SID_SESSION_CONTROL,
    SID_ECU_RESET,
    SID_READ_DID,
    SID_SECURITY_ACCESS,
    SID_COMM_CONTROL,
    SID_WRITE_DID,
    SID_TESTER_PRESENT,
)

COMM_NORMAL = 0x00
COMM_DISABLE_RX_TX = 0x03
COMM_ORDER: tuple[int, ...] = (COMM_NORMAL, COMM_DISABLE_RX_TX)

TP_SUB_POSITIVE = 0x00
TP_SUB_SUPPRESS = 0x80

DID_ACTIVE_SESSION = 0xF186
DID_SESSION_SETTING = 0xF199
DID_ORDER: tuple[int, ...] = (DID_ACTIVE_SESSION, DID_SESSION_SETTING)

RX_ADDRESS = 0x7E0
FOREIGN_ADDRESS = 0x7E8

NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35
NRC_SERVICE_NOT_SUPPORTED_IN_SESSION = 0x7F

SECURITY_KEY_MASK = 0x5AA5
LOGIN_LEVEL_UNLOCKED = 1

RESP_IDLE = "IDLE"
RESP_SUPPRESSED = "SUPPRESSED"
RESP_IGNORED = "IGNORED"
RESP_NEGATIVE_PREFIX = "7F "

RESPONSE_KINDS: tuple[str, ...] = (
    "IDLE",
    "SUPPRESSED",
    "IGNORED",
    "POSITIVE",
    "NEGATIVE",
)

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "S3",
    "TP",
    "SUPP",
    "ADDR",
    "SESSION",
    "SEC",
    "STATE",
    "CFG",
)

LIMITATION_KEY = "timer_jitter_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "timeout_does_not_revert_session",
    "tester_present_not_refreshing",
    "suppress_bit_sends_response",
    "suppress_bit_not_refreshing",
    "invalid_tp_subfunction_accepted",
    "foreign_address_tp_refreshes",
    "unknown_service_refreshes_s3",
    "nrc_does_not_refresh_s3",
    "session_change_not_restarting_s3",
    "programming_without_security_allowed",
    "security_not_locked_on_timeout",
    "comm_control_not_restored_on_timeout",
    "session_did_not_restored_on_timeout",
    "s3_timeout_short_config",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "timeout_does_not_revert_session": "S3",
    "tester_present_not_refreshing": "TP",
    "suppress_bit_sends_response": "SUPP",
    "suppress_bit_not_refreshing": "SUPP",
    "invalid_tp_subfunction_accepted": "TP",
    "foreign_address_tp_refreshes": "ADDR",
    "unknown_service_refreshes_s3": "S3",
    "nrc_does_not_refresh_s3": "S3",
    "session_change_not_restarting_s3": "SESSION",
    "programming_without_security_allowed": "SESSION",
    "security_not_locked_on_timeout": "SEC",
    "comm_control_not_restored_on_timeout": "STATE",
    "session_did_not_restored_on_timeout": "STATE",
    "s3_timeout_short_config": "CFG",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

# ── 결정론 PRNG · 시드 파생 · Wilson 구간 ────────────────────────────────────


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
    """시행 시드에서 파생한 결정론 스트림 시드."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64()


def access_seed(trial_seed: int) -> int:
    """합성 SecurityAccess 시드 16비트 — 시행 시드에서 파생(0 은 피한다)."""
    value = SplitMix64(trial_seed ^ 0x5EED5EED5EED5EED).next_u64()
    seed_value = value & 0xFFFF
    return seed_value if seed_value else 0x0001


def expected_key(seed_value: int) -> int:
    """합성 sendKey 기대값 — 시드와 고정 마스크의 XOR(교육용 합성 변환)."""
    return (seed_value ^ SECURITY_KEY_MASK) & 0xFFFF


def did_value_for(trial_seed: int, slot: int) -> int:
    """세션 한정 DID(0xF199) 합성 기록값 — 슬롯별 시드 파생(0 은 피한다)."""
    mix = trial_seed ^ (((slot + 1) * 0xD1D0C0DE) & MASK64)
    value = SplitMix64(mix).next_u64() & 0xFFFF
    return value if value else 0x0001


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denom
    )
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def wilson_upper_pct(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


# ── 응답 문자열 ──────────────────────────────────────────────────────────────


def hex_bytes(*values: int) -> str:
    """바이트 값을 공백 구분 대문자 16진수 문자열로 만든다."""
    return " ".join(f"{value & 0xFF:02X}" for value in values)


def positive(*values: int) -> str:
    return hex_bytes(*values)


def negative(sid: int, nrc: int) -> str:
    return hex_bytes(0x7F, sid, nrc)


def response_kind(resp: str) -> str:
    """응답을 대분류(POSITIVE · NEGATIVE · SUPPRESSED · IGNORED · IDLE)로 나눈다."""
    if resp in (RESP_IDLE, RESP_SUPPRESSED, RESP_IGNORED):
        return resp
    if resp.startswith(RESP_NEGATIVE_PREFIX):
        return "NEGATIVE"
    return "POSITIVE"


def session_hex(session: int) -> str:
    return f"0x{session:02X}"


# ── 요청 ─────────────────────────────────────────────────────────────────────

REQ_IDLE = "IDLE"
REQ_SESSION = "SES"
REQ_TP = "TP"
REQ_TP_FOREIGN = "TP_FOREIGN"
REQ_READ = "READ"
REQ_SEC_SEED = "SEC_SEED"
REQ_SEC_KEY = "SEC_KEY"
REQ_COMM = "COMM"
REQ_WRITE_DID = "WRITE_DID"
REQ_ECU_RESET = "ECU_RESET"
REQ_BAD_SID = "BAD_SID"

REQUEST_KINDS: tuple[str, ...] = (
    REQ_IDLE,
    REQ_SESSION,
    REQ_TP,
    REQ_TP_FOREIGN,
    REQ_READ,
    REQ_SEC_SEED,
    REQ_SEC_KEY,
    REQ_COMM,
    REQ_WRITE_DID,
    REQ_ECU_RESET,
    REQ_BAD_SID,
)


@dataclass(frozen=True)
class Request:
    """가상 서버에 도착한 요청 1건."""

    kind: str
    sub: int = 0
    data: int = 0
    address: int = RX_ADDRESS


# ── 가상 수신 서버 (S3Server 타이머 · 세션 · 보안 · 통신 제어 · 세션 DID) ────


class ServerState:
    """합성 UDS 서버 상태 — S3 타이머 만료 시 기본 세션으로 상태 복귀."""

    def __init__(self) -> None:
        self.session = SESSION_DEFAULT
        self.security_level = 0
        self.comm_control = COMM_NORMAL
        self.session_did = 0
        self.s3_armed = False
        self.last_activity_ms = 0
        self.revert_count = 0
        self.jitter_samples = 0
        self.faults: frozenset[str] = EMPTY_FAULTS

    def copy_from(self, other: ServerState) -> None:
        """관측 상태만 기준 서버에서 복사한다(ECU 리셋 복구 · 카운터 유지)."""
        self.session = other.session
        self.security_level = other.security_level
        self.comm_control = other.comm_control
        self.session_did = other.session_did
        self.s3_armed = other.s3_armed
        self.last_activity_ms = other.last_activity_ms

    def view(self) -> tuple[int, int, int, int, bool]:
        """감독관이 대조하는 관측 상태(세션 · 보안 레벨 · 통신 제어 · DID · S3)."""
        return (
            self.session,
            self.security_level,
            self.comm_control,
            self.session_did,
            self.s3_armed,
        )

    def state_key(self) -> str:
        return repr(self.view())

    def enter_default(self) -> None:
        """기본 세션 복귀 — 세션 · 보안 · 통신 제어 · 세션 DID · S3 초기화."""
        self.session = SESSION_DEFAULT
        self.security_level = 0
        self.comm_control = COMM_NORMAL
        self.session_did = 0
        self.s3_armed = False

    def check_timeout(self, t_ms: int) -> bool:
        """S3 만료 확인 — 만료되면 기본 세션으로 복귀한다(결함은 부분 복귀)."""
        if not self.s3_armed:
            return False
        if LIMITATION_KEY in self.faults:
            self.jitter_samples += 1
        timeout_ms = (
            S3_TIMEOUT_SHORT_MS
            if "s3_timeout_short_config" in self.faults
            else S3_TIMEOUT_MS
        )
        if t_ms - self.last_activity_ms < timeout_ms:
            return False
        self.s3_armed = False
        self.revert_count += 1
        if "timeout_does_not_revert_session" in self.faults:
            return True
        self.session = SESSION_DEFAULT
        if "security_not_locked_on_timeout" not in self.faults:
            self.security_level = 0
        if "comm_control_not_restored_on_timeout" not in self.faults:
            self.comm_control = COMM_NORMAL
        if "session_did_not_restored_on_timeout" not in self.faults:
            self.session_did = 0
        return True

    def _refresh_timer(self, t_ms: int) -> None:
        if self.s3_armed:
            self.last_activity_ms = t_ms

    def _foreign_tp_refreshes(self) -> bool:
        return (
            "foreign_address_tp_refreshes" in self.faults and self.s3_armed
        )

    def _unknown_sid_refreshes(self) -> bool:
        return (
            "unknown_service_refreshes_s3" in self.faults and self.s3_armed
        )

    def process(self, req: Request, t_ms: int, seed_value: int = 0) -> str:
        """요청 1건 처리 — 먼저 S3 만료를 보고, 그 다음 서비스를 처리한다."""
        self.check_timeout(t_ms)
        kind = req.kind
        if kind == REQ_IDLE:
            return RESP_IDLE
        if kind == REQ_TP_FOREIGN:
            if self._foreign_tp_refreshes():
                self.last_activity_ms = t_ms
            return RESP_IGNORED
        if kind == REQ_BAD_SID:
            if self._unknown_sid_refreshes():
                self.last_activity_ms = t_ms
            return negative(SID_UNKNOWN_PROBE, NRC_SERVICE_NOT_SUPPORTED)
        resp, timer_handled = self._service(req, t_ms, seed_value)
        if (
            not timer_handled
            and self.s3_armed
            and not (
                resp.startswith(RESP_NEGATIVE_PREFIX)
                and "nrc_does_not_refresh_s3" in self.faults
            )
        ):
            self.last_activity_ms = t_ms
        return resp

    def _service(
        self, req: Request, t_ms: int, seed_value: int
    ) -> tuple[str, bool]:
        kind = req.kind
        if kind == REQ_SESSION:
            return self._session_control(req.sub, t_ms)
        if kind == REQ_TP:
            return self._tester_present(req.sub, t_ms)
        if kind == REQ_READ:
            return self._read_did(req.data), False
        if kind == REQ_SEC_SEED:
            return self._security_seed(seed_value), False
        if kind == REQ_SEC_KEY:
            return self._security_key(req.data, seed_value), False
        if kind == REQ_COMM:
            return self._comm_control(req.sub), False
        if kind == REQ_WRITE_DID:
            return self._write_did(req.data), False
        if kind == REQ_ECU_RESET:
            self.enter_default()
            return positive(0x51, 0x01), True
        raise ValueError(f"unknown request kind {kind}")

    def _session_control(self, sub: int, t_ms: int) -> tuple[str, bool]:
        if sub == SESSION_DEFAULT:
            self.enter_default()
            return positive(0x50, SESSION_DEFAULT), True
        if sub not in (SESSION_PROGRAMMING, SESSION_EXTENDED):
            return (
                negative(
                    SID_SESSION_CONTROL, NRC_SUBFUNCTION_NOT_SUPPORTED
                ),
                False,
            )
        if (
            sub == SESSION_PROGRAMMING
            and self.security_level == 0
            and "programming_without_security_allowed" not in self.faults
        ):
            return (
                negative(
                    SID_SESSION_CONTROL, NRC_SECURITY_ACCESS_DENIED
                ),
                False,
            )
        already_armed = self.s3_armed and self.session != SESSION_DEFAULT
        self.session = sub
        self.s3_armed = True
        skip_restart = (
            already_armed
            and "session_change_not_restarting_s3" in self.faults
        )
        if not skip_restart:
            self.last_activity_ms = t_ms
        return positive(0x50, sub), True

    def _tester_present(self, sub: int, t_ms: int) -> tuple[str, bool]:
        tp_fault = "tester_present_not_refreshing" in self.faults
        if sub == TP_SUB_POSITIVE:
            if not tp_fault:
                self._refresh_timer(t_ms)
            return positive(0x7E, 0x00), True
        if sub == TP_SUB_SUPPRESS:
            skip = tp_fault or (
                "suppress_bit_not_refreshing" in self.faults
            )
            if not skip:
                self._refresh_timer(t_ms)
            if "suppress_bit_sends_response" in self.faults:
                return positive(0x7E, 0x00), True
            return RESP_SUPPRESSED, True
        if "invalid_tp_subfunction_accepted" in self.faults:
            self._refresh_timer(t_ms)
            return positive(0x7E, sub), True
        return (
            negative(
                SID_TESTER_PRESENT, NRC_SUBFUNCTION_NOT_SUPPORTED
            ),
            False,
        )

    def _read_did(self, did: int) -> str:
        if did == DID_ACTIVE_SESSION:
            return positive(0x62, 0xF1, 0x86, self.session)
        if did == DID_SESSION_SETTING:
            hi = (self.session_did >> 8) & 0xFF
            lo = self.session_did & 0xFF
            return positive(0x62, 0xF1, 0x99, hi, lo)
        return negative(SID_READ_DID, NRC_REQUEST_OUT_OF_RANGE)

    def _security_seed(self, seed_value: int) -> str:
        if self.session == SESSION_DEFAULT:
            return negative(
                SID_SECURITY_ACCESS, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        hi = (seed_value >> 8) & 0xFF
        lo = seed_value & 0xFF
        return positive(0x67, 0x01, hi, lo)

    def _security_key(self, key: int, seed_value: int) -> str:
        if self.session == SESSION_DEFAULT:
            return negative(
                SID_SECURITY_ACCESS, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        if key == expected_key(seed_value):
            self.security_level = LOGIN_LEVEL_UNLOCKED
            return positive(0x67, 0x02)
        return negative(SID_SECURITY_ACCESS, NRC_INVALID_KEY)

    def _comm_control(self, sub: int) -> str:
        if self.session == SESSION_DEFAULT:
            return negative(
                SID_COMM_CONTROL, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        if sub in COMM_ORDER:
            self.comm_control = sub
            return positive(0x68, sub)
        return negative(SID_COMM_CONTROL, NRC_SUBFUNCTION_NOT_SUPPORTED)

    def _write_did(self, value: int) -> str:
        if self.session != SESSION_EXTENDED:
            return negative(
                SID_WRITE_DID, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        self.session_did = value & 0xFFFF
        return positive(0x6E, 0xF1, 0x99)


# ── 감독관 ───────────────────────────────────────────────────────────────────


def classify_mismatch(ctx: str, ref_resp: str, flt_resp: str) -> str:
    """기준·결함이 갈린 문맥의 사유를 정한다."""
    if ctx in FAULT_DOMAINS:
        return ctx
    if ctx == LIMITATION_KEY:
        return LIMITATION_KEY
    if ref_resp != flt_resp:
        return UNCLASSIFIED_REASON
    return UNCLASSIFIED_REASON


class ControlMonitor:
    """기준·결함 서버 락스텝 대조 감독관 — 래치 · 사유 · 복구."""

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        self.checkpoints = 0
        self.active_reason: str | None = None

    def _flag(self, t_ms: int, reason: str) -> None:
        self.fault_counts[reason] = self.fault_counts.get(reason, 0) + 1
        if reason not in self.fault_times:
            self.fault_times[reason] = t_ms
        self.fault_log.append((t_ms, reason))
        self.latched[reason] = t_ms

    def active_domains(self) -> tuple[str, ...]:
        domains = {
            FAULT_DOMAINS[reason]
            for reason in self.fault_counts
            if reason in FAULT_DOMAINS
        }
        return tuple(sorted(domains))

    def checkpoint(
        self,
        t_ms: int,
        ctx: str,
        *,
        ref_view: tuple[Any, ...],
        flt_view: tuple[Any, ...],
        ref_resp: str,
        flt_resp: str,
        converged: bool,
    ) -> list[str]:
        self.checkpoints += 1
        state_equal = ref_view == flt_view
        resp_diff = ref_resp != flt_resp
        if state_equal and not resp_diff:
            if converged:
                self.active_reason = None
                if self.latched:
                    self.latched.clear()
                    self.latched_cleared_t = t_ms
            return []
        if self.active_reason is None:
            self.active_reason = classify_mismatch(
                ctx, ref_resp, flt_resp
            )
        self._flag(t_ms, self.active_reason)
        return [self.active_reason]
