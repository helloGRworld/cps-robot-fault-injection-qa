"""차량 SW QA #15 — UDS 진단 세션·SecurityAccess(0x27) 접근 제어 모델.

표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) 진단 요청·응답을 처리하는
가상 ECU 를 모델링한다. 진단 세션 3종(Default 0x01 · Programming 0x02 · Extended
0x03), 서비스 5종(0x10 세션 제어 · 0x11 ECU 리셋 · 0x27 SecurityAccess · 0x2E
쓰기 · 0x3E TesterPresent), 보안 레벨 2단(레벨 1 은 Extended·Programming, 레벨
2 는 Programming 전용), 4바이트 시드·키(합성 회전·XOR 파생), 실패 시도 카운터
(3회), 잠금 타이머(delayTimer 10,000 ms, 비휘발성 메모리 보존), S3 세션 유지
타이머(5,000 ms)를 갖는다.

실제 차량·ECU·진단 스택 실측이 아니며 적합성 인증도 아니다. 학습용 합성 모델이고
시드·키 알고리즘·임계·시간 상수·NRC 매핑은 모두 합성 값이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

# ── 실험 공통 상수 ───────────────────────────────────────────────────────────
#: 차량 SW QA #14(20261237) 다음 고정 시드.
BASE_SEED = 20261238
DEFAULT_TRIALS = 200

#: 시뮬레이션 시간 단위(ms) — 모든 시간 상수는 10 ms 배수다.
TICK_MS = 10
SIM_END_MS = 19000

#: S3 세션 유지 타이머(비기본 세션에서 마지막 요청 뒤 5 s 유휴 시 Default 복귀).
S3_TIMEOUT_MS = 5000
#: 잠금 타이머(실패 3회 초과 뒤 10 s 동안 SecurityAccess 거부).
DELAY_TIMER_MS = 10000
#: 조기 해제 결함 시나리오의 짧은 잠금 타이머(합성 결함 값).
EARLY_RELEASE_MS = 1000
#: ECU 리셋(0x11) 뒤 재기동까지 걸리는 시간.
BOOT_MS = 100
#: 실패 시도 허용 횟수(3회째 실패에서 0x36 + 잠금 타이머 시작).
MAX_ATTEMPTS = 3
#: 감독관 이상 래치(마지막 결함 이벤트 뒤 300 ms 깨끗해야 정상으로 복귀).
ANOMALY_LATCH_MS = 300

# ── 서비스 · 세션 · 서브펑션 · NRC ───────────────────────────────────────────
SID_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_SECURITY_ACCESS = 0x27
SID_WRITE_DATA = 0x2E
SID_TESTER_PRESENT = 0x3E

SUB_SESSION_DEFAULT = 0x01
SUB_SESSION_PROGRAMMING = 0x02
SUB_SESSION_EXTENDED = 0x03
SUB_RESET_HARD = 0x01
SUB_TESTER_PRESENT_ZERO = 0x00

SUB_SEED_L1 = 0x01
SUB_KEY_L1 = 0x02
SUB_SEED_L2 = 0x03
SUB_KEY_L2 = 0x04

#: 서브펑션 → 보안 레벨(홀수 requestSeed · 짝수 sendKey).
LEVEL_FOR_SUBFUNCTION: dict[int, int] = {
    SUB_SEED_L1: 1,
    SUB_KEY_L1: 1,
    SUB_SEED_L2: 2,
    SUB_KEY_L2: 2,
}

SEED_LEN = 4
KEY_LEN = 4
#: DID 0x1234(합성 캘리브레이션 블록) 쓰기 — DID 2바이트 + 데이터 8바이트.
DID_CALIBRATION = 0x1234
WRITE_DATA_LEN = 8
#: 이미 잠금 해제된 레벨에서 requestSeed 가 돌려주는 시드(전부 0).
ZERO_SEED = 0
#: 고정 시드 결함 시나리오가 돌려주는 상수 시드.
FIXED_SEED = 0x5A5A5A5A
#: 시드·키가 없을 때 테스터가 보내는 더미 키.
DUMMY_KEY = 0xDEADBEEF

NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_LENGTH = 0x13
NRC_CONDITIONS_NOT_CORRECT = 0x22
NRC_REQUEST_SEQUENCE_ERROR = 0x24
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35
NRC_EXCEED_NUMBER_OF_ATTEMPTS = 0x36
NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED = 0x37
NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION = 0x7E
NRC_SERVICE_NOT_SUPPORTED_IN_SESSION = 0x7F

NRC_LABELS: dict[int, str] = {
    NRC_SERVICE_NOT_SUPPORTED: "서비스 미지원",
    NRC_SUBFUNCTION_NOT_SUPPORTED: "서브펑션 미지원",
    NRC_INCORRECT_LENGTH: "길이·형식 오류",
    NRC_CONDITIONS_NOT_CORRECT: "조건 불충족",
    NRC_REQUEST_SEQUENCE_ERROR: "요청 순서 오류",
    NRC_REQUEST_OUT_OF_RANGE: "요청 범위 밖",
    NRC_SECURITY_ACCESS_DENIED: "보안 접근 거부",
    NRC_INVALID_KEY: "잘못된 키",
    NRC_EXCEED_NUMBER_OF_ATTEMPTS: "시도 횟수 초과",
    NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED: "잠금 타이머 미만료",
    NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION: "활성 세션에서 서브펑션 미지원",
    NRC_SERVICE_NOT_SUPPORTED_IN_SESSION: "활성 세션에서 서비스 미지원",
}

#: 잠금 타이머가 적용되는 서비스 동안의 서브펑션(0x27 requestSeed/sendKey).
SECURITY_SUBFUNCTIONS: tuple[int, ...] = (
    SUB_SEED_L1,
    SUB_KEY_L1,
    SUB_SEED_L2,
    SUB_KEY_L2,
)

#: 세션별로 처리 가능한 서비스(합성 지원 행렬).
SESSION_SERVICES: dict[int, frozenset[int]] = {
    int(SUB_SESSION_DEFAULT): frozenset(
        {SID_SESSION_CONTROL, SID_ECU_RESET, SID_TESTER_PRESENT}
    ),
    int(SUB_SESSION_PROGRAMMING): frozenset(
        {
            SID_SESSION_CONTROL,
            SID_ECU_RESET,
            SID_SECURITY_ACCESS,
            SID_WRITE_DATA,
            SID_TESTER_PRESENT,
        }
    ),
    int(SUB_SESSION_EXTENDED): frozenset(
        {
            SID_SESSION_CONTROL,
            SID_ECU_RESET,
            SID_SECURITY_ACCESS,
            SID_WRITE_DATA,
            SID_TESTER_PRESENT,
        }
    ),
}

#: 시드·키 파생 상수(합성 — OEM 알고리즘 아님).
KEY_MIX_L1 = 0xA5C35A3C
KEY_POST_L1 = 0x1F2E3D4C
KEY_MIX_L2 = 0x3C5AA5C3
KEY_POST_L2 = 0x6B7C8D9E
KEY_ROT_L1 = 7
KEY_ROT_L2 = 13

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF

#: ECU 시간 이벤트 비트.
EVENT_BOOT = 1
EVENT_DELAY_EXPIRED = 2
EVENT_S3_REVERT = 4


class Session(IntEnum):
    """진단 세션(0x10 서브펑션과 같은 값)."""

    DEFAULT = SUB_SESSION_DEFAULT
    PROGRAMMING = SUB_SESSION_PROGRAMMING
    EXTENDED = SUB_SESSION_EXTENDED


SESSION_NAMES: dict[int, str] = {
    int(Session.DEFAULT): "Default",
    int(Session.PROGRAMMING): "Programming",
    int(Session.EXTENDED): "Extended",
}


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    ACCESS = "ACCESS"
    AUTH = "AUTH"
    LOCKOUT = "LOCKOUT"
    SESSION = "SESSION"
    NRC = "NRC"


#: 감독관 합성 결함 코드(E5xx).
class FaultCode(IntEnum):
    """합성 결함 코드 — 접근 E51x · 인증 E52x · 잠금 E53x · S3 E54x · NRC E55x."""

    UNAUTHORIZED_SESSION = 0xE511
    UNAUTHORIZED_SERVICE = 0xE512
    SEED_REUSE = 0xE521
    SEED_REPLAY_ACCEPTED = 0xE522
    KEY_VERIFY_BYPASS = 0xE523
    SECURITY_NOT_RESET = 0xE524
    ATTEMPT_COUNTER_NOT_INCREMENTED = 0xE531
    ATTEMPT_COUNTER_RESET_EARLY = 0xE532
    DELAY_TIMER_EARLY_RELEASE = 0xE533
    DELAY_TIMER_MISSING = 0xE534
    BOOT_DELAY_MISSING = 0xE535
    S3_TIMEOUT_NOT_REVERTED = 0xE541
    NRC_MAPPING_ERROR = 0xE551


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "unauthorized_session": int(FaultCode.UNAUTHORIZED_SESSION),
    "unauthorized_service": int(FaultCode.UNAUTHORIZED_SERVICE),
    "seed_reuse": int(FaultCode.SEED_REUSE),
    "seed_replay_accepted": int(FaultCode.SEED_REPLAY_ACCEPTED),
    "key_verify_bypass": int(FaultCode.KEY_VERIFY_BYPASS),
    "security_not_reset_on_session_change": int(FaultCode.SECURITY_NOT_RESET),
    "attempt_counter_not_incremented": int(
        FaultCode.ATTEMPT_COUNTER_NOT_INCREMENTED
    ),
    "attempt_counter_reset_early": int(FaultCode.ATTEMPT_COUNTER_RESET_EARLY),
    "delay_timer_early_release": int(FaultCode.DELAY_TIMER_EARLY_RELEASE),
    "delay_timer_missing": int(FaultCode.DELAY_TIMER_MISSING),
    "boot_delay_missing": int(FaultCode.BOOT_DELAY_MISSING),
    "s3_timeout_not_reverted": int(FaultCode.S3_TIMEOUT_NOT_REVERTED),
    "nrc_mapping_error": int(FaultCode.NRC_MAPPING_ERROR),
}

FAULT_LABELS: dict[str, str] = {
    "unauthorized_session": "미인가 Programming 세션 전환",
    "unauthorized_service": "미인가 보호 서비스(0x2E) 수용",
    "seed_reuse": "같은 레벨에 같은 시드 재발급",
    "seed_replay_accepted": "소진된 시드·키 쌍 재전송 수용",
    "key_verify_bypass": "틀린 키를 수용(키 검증 우회)",
    "security_not_reset_on_session_change": "세션 전환 시 보안 레벨 미초기화",
    "attempt_counter_not_incremented": "잘못된 키 뒤 시도 카운터 미증가",
    "attempt_counter_reset_early": "성공·만료 없이 시도 카운터 리셋",
    "delay_timer_early_release": "잠금 타이머 만료 전 보안 요청 수용",
    "delay_timer_missing": "0x36 초과 응답 뒤 잠금 타이머 미시작",
    "boot_delay_missing": "재기동 뒤 잠금 타이머 소실",
    "s3_timeout_not_reverted": "S3 유휴 만료 뒤 비기본 세션 유지",
    "nrc_mapping_error": "조건과 다른 부정 응답 코드(NRC)",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "unauthorized_session": str(Domain.ACCESS),
    "unauthorized_service": str(Domain.ACCESS),
    "seed_reuse": str(Domain.AUTH),
    "seed_replay_accepted": str(Domain.AUTH),
    "key_verify_bypass": str(Domain.AUTH),
    "security_not_reset_on_session_change": str(Domain.ACCESS),
    "attempt_counter_not_incremented": str(Domain.LOCKOUT),
    "attempt_counter_reset_early": str(Domain.LOCKOUT),
    "delay_timer_early_release": str(Domain.LOCKOUT),
    "delay_timer_missing": str(Domain.LOCKOUT),
    "boot_delay_missing": str(Domain.LOCKOUT),
    "s3_timeout_not_reverted": str(Domain.SESSION),
    "nrc_mapping_error": str(Domain.NRC),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 한 개(또는 무해한 조합)를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "skip_programming_precondition",
    "skip_write_authorization",
    "fixed_seed",
    "replay_accept",
    "accept_any_key",
    "counter_no_increment",
    "counter_reset_on_seed_request",
    "short_delay",
    "delay_not_started",
    "boot_clears_delay",
    "s3_disabled",
    "no_reset_on_session_change",
    "nrc_exceed_as_invalid_key",
    "weak_seed",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


# ── 시드·키 파생(합성) ───────────────────────────────────────────────────────


def rol32(value: int, bits: int) -> int:
    """32비트 왼쪽 회전."""
    value &= MASK32
    return ((value << bits) | (value >> (32 - bits))) & MASK32


def compute_key(seed: int, level: int) -> int:
    """시드·보안 레벨로 키를 파생한다(합성 회전·XOR — 실제 OEM 알고리즘 아님)."""
    seed &= MASK32
    if level == 1:
        return rol32(seed ^ KEY_MIX_L1, KEY_ROT_L1) ^ KEY_POST_L1
    if level == 2:
        return rol32(seed ^ KEY_MIX_L2, KEY_ROT_L2) ^ KEY_POST_L2
    raise ValueError(f"unknown security level: {level}")


def wrong_key(key: int) -> int:
    """키의 보수(항상 기대 키와 다르다) — 잘못된 키 시험용."""
    return (~key) & MASK32


def key_to_bytes(key: int) -> bytes:
    return (key & MASK32).to_bytes(KEY_LEN, "big")


def seed_to_bytes(seed: int) -> bytes:
    return (seed & MASK32).to_bytes(SEED_LEN, "big")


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


class SeedSource:
    """시드 생성기 — 0 이 아니고 같은 레벨의 직전 시드와 다른 32비트 시드를 뽑는다.

    `fixed_seed` 결함이면 상수 `FIXED_SEED`, `weak_seed`(의도된 한계)이면
    8비트 카운터(0x00000001, 0x00000002, …)를 돌려준다.
    """

    def __init__(self, seed: int) -> None:
        self._rng = SplitMix64(seed)
        self._last: dict[int, int] = {}
        self._weak_counter = 0
        self.issued: list[tuple[int, int]] = []

    def next_seed(self, level: int, faults: frozenset[str] = EMPTY_FAULTS) -> int:
        if "fixed_seed" in faults:
            seed = FIXED_SEED
            self._last[level] = seed
            self.issued.append((level, seed))
            return seed
        if "weak_seed" in faults:
            # 한계 시나리오 — 상위 24비트가 0 인 8비트 카운터 시드(엔트로피 8비트).
            self._weak_counter = (self._weak_counter % 255) + 1
            seed = self._weak_counter
            self._last[level] = seed
            self.issued.append((level, seed))
            return seed
        for _ in range(64):
            value = self._rng.next_u64() & MASK32
            if value != 0 and value != self._last.get(level):
                self._last[level] = value
                self.issued.append((level, value))
                return value
        raise RuntimeError("seed source exhausted without a fresh non-zero seed")


# ── 요청 · 응답 ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Response:
    """UDS 응답 1건(긍정 응답 SID 또는 부정 응답 0x7F + NRC)."""

    positive: bool
    sid: int
    sub: int | None
    nrc: int | None
    seed: int | None
    raw: bytes

    def hex_text(self) -> str:
        return " ".join(f"{b:02X}" for b in self.raw)


def positive_response(
    sid: int, sub: int | None = None, extra: bytes = b"", seed: int | None = None
) -> Response:
    """긍정 응답(응답 SID = 요청 SID + 0x40)."""
    body = bytes([(sid + 0x40) & 0xFF])
    if sub is not None:
        body += bytes([sub])
    body += extra
    return Response(True, sid, sub, None, seed, body)


def negative_response(sid: int, sub: int | None, nrc: int) -> Response:
    """부정 응답(0x7F · 요청 SID · NRC)."""
    body = bytes([0x7F, sid, nrc])
    return Response(False, sid, sub, nrc, None, body)


def hex_bytes(raw: bytes) -> str:
    return " ".join(f"{b:02X}" for b in raw)


# ── ECU 상태 스냅샷 ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class EcuSnapshot:
    """한 시점의 ECU 보안·세션 상태."""

    session: int
    unlocked: tuple[int, ...]
    attempt_counter: int
    delay_active: bool
    delay_expiry: int | None
    pending_levels: tuple[int, ...]
    boot_pending: bool


# ── 가상 진단 ECU ────────────────────────────────────────────────────────────


class SecurityEcu:
    """UDS 세션 제어·SecurityAccess·보호 쓰기를 처리하는 가상 ECU.

    처리 순서(0x27): 활성 세션 지원 → 길이 → 서브펑션 → 세션별 서브펑션 →
    길이 → 잠금 타이머 → requestSeed/sendKey.
    세션 전환(긍정 0x10)은 보안 레벨·대기 시드를 초기화하고, 실패 시도 카운터와
    잠금 타이머 만료 시각은 비휘발성 메모리로 보고 ECU 리셋 뒤에도 보존한다.
    """

    def __init__(self, seed_source: SeedSource) -> None:
        self.seed_source = seed_source
        self.session: Session = Session.DEFAULT
        self.unlocked: set[int] = set()
        self.pending_seed: dict[int, int] = {}
        self.attempt_counter = 0
        self.delay_expiry: int | None = None
        self.last_request_t: int | None = None
        self.boot_at: int | None = None
        self.last_accepted_key: dict[int, int] = {}
        self.did_value: bytes = bytes(WRITE_DATA_LEN)
        self.write_count = 0
        self.reset_count = 0
        self.seed_issues = 0
        self.unlock_count = 0

    # ── 상태 ──
    def delay_active(self, t: int) -> bool:
        return self.delay_expiry is not None and t < self.delay_expiry

    def snapshot(self) -> EcuSnapshot:
        return EcuSnapshot(
            session=int(self.session),
            unlocked=tuple(sorted(self.unlocked)),
            attempt_counter=self.attempt_counter,
            delay_active=self.delay_expiry is not None,
            delay_expiry=self.delay_expiry,
            pending_levels=tuple(sorted(self.pending_seed)),
            boot_pending=self.boot_at is not None,
        )

    # ── 시간 경과 ──
    def advance(self, t: int, faults: frozenset[str] = EMPTY_FAULTS) -> int:
        """틱 t 에서 부팅 완료·잠금 타이머 만료·S3 유휴 복귀를 처리한다."""
        events = 0
        if self.boot_at is not None and t >= self.boot_at:
            self.boot_at = None
            self.session = Session.DEFAULT
            self.unlocked.clear()
            self.pending_seed.clear()
            if "boot_clears_delay" in faults:
                self.delay_expiry = None
            events |= EVENT_BOOT
        if self.delay_expiry is not None and t >= self.delay_expiry:
            self.delay_expiry = None
            self.attempt_counter = 0
            events |= EVENT_DELAY_EXPIRED
        if (
            self.session is not Session.DEFAULT
            and self.last_request_t is not None
            and t - self.last_request_t >= S3_TIMEOUT_MS
            and "s3_disabled" not in faults
        ):
            self.session = Session.DEFAULT
            self.unlocked.clear()
            self.pending_seed.clear()
            events |= EVENT_S3_REVERT
        return events

    # ── 요청 처리 ──
    def handle(
        self, t: int, raw: bytes, faults: frozenset[str] = EMPTY_FAULTS
    ) -> Response:
        """요청 1건을 처리하고 응답을 돌려준다."""
        if not raw:
            return negative_response(0x00, None, NRC_SERVICE_NOT_SUPPORTED)
        sid = raw[0]
        self.last_request_t = t
        if sid == SID_SESSION_CONTROL:
            return self._session_control(raw, faults)
        if sid == SID_ECU_RESET:
            return self._ecu_reset(t, raw)
        if sid == SID_SECURITY_ACCESS:
            return self._security_access(t, raw, faults)
        if sid == SID_WRITE_DATA:
            return self._write_data(raw, faults)
        if sid == SID_TESTER_PRESENT:
            return self._tester_present(raw)
        return negative_response(sid, None, NRC_SERVICE_NOT_SUPPORTED)

    def _session_control(
        self, raw: bytes, faults: frozenset[str]
    ) -> Response:
        sid = SID_SESSION_CONTROL
        data = raw[1:]
        if len(data) != 1:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        sub = data[0]
        if sub not in (
            SUB_SESSION_DEFAULT,
            SUB_SESSION_PROGRAMMING,
            SUB_SESSION_EXTENDED,
        ):
            return negative_response(sid, sub, NRC_SUBFUNCTION_NOT_SUPPORTED)
        if sub == SUB_SESSION_PROGRAMMING and 1 not in self.unlocked:
            if "skip_programming_precondition" not in faults:
                return negative_response(sid, sub, NRC_CONDITIONS_NOT_CORRECT)
        self.session = Session(sub)
        if "no_reset_on_session_change" not in faults:
            self.unlocked.clear()
            self.pending_seed.clear()
        return positive_response(sid, sub)

    def _ecu_reset(self, t: int, raw: bytes) -> Response:
        sid = SID_ECU_RESET
        data = raw[1:]
        if len(data) != 1:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        if data[0] != SUB_RESET_HARD:
            return negative_response(sid, data[0], NRC_SUBFUNCTION_NOT_SUPPORTED)
        self.boot_at = t + BOOT_MS
        self.reset_count += 1
        return positive_response(sid, data[0])

    def _tester_present(self, raw: bytes) -> Response:
        sid = SID_TESTER_PRESENT
        data = raw[1:]
        if len(data) != 1:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        if data[0] != SUB_TESTER_PRESENT_ZERO:
            return negative_response(
                sid, data[0], NRC_SUBFUNCTION_NOT_SUPPORTED
            )
        return positive_response(sid, SUB_TESTER_PRESENT_ZERO)

    def _write_data(self, raw: bytes, faults: frozenset[str]) -> Response:
        sid = SID_WRITE_DATA
        if self.session is Session.DEFAULT:
            return negative_response(
                sid, None, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        data = raw[1:]
        if len(data) != 2 + WRITE_DATA_LEN:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        did = int.from_bytes(data[0:2], "big")
        if did != DID_CALIBRATION:
            return negative_response(sid, None, NRC_REQUEST_OUT_OF_RANGE)
        required = 2 if self.session is Session.PROGRAMMING else 1
        if required not in self.unlocked and (
            "skip_write_authorization" not in faults
        ):
            return negative_response(sid, None, NRC_SECURITY_ACCESS_DENIED)
        self.did_value = bytes(data[2:])
        self.write_count += 1
        return positive_response(sid, None, data[0:2])

    def _security_access(
        self, t: int, raw: bytes, faults: frozenset[str]
    ) -> Response:
        sid = SID_SECURITY_ACCESS
        if self.session is Session.DEFAULT:
            return negative_response(
                sid, None, NRC_SERVICE_NOT_SUPPORTED_IN_SESSION
            )
        data = raw[1:]
        if len(data) < 1:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        sub = data[0]
        if sub not in LEVEL_FOR_SUBFUNCTION:
            return negative_response(sid, sub, NRC_SUBFUNCTION_NOT_SUPPORTED)
        level = LEVEL_FOR_SUBFUNCTION[sub]
        is_seed_request = sub % 2 == 1
        if level == 2 and self.session is not Session.PROGRAMMING:
            return negative_response(
                sid, sub, NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION
            )
        expected_len = 1 if is_seed_request else 1 + KEY_LEN
        if len(data) != expected_len:
            return negative_response(sid, sub, NRC_INCORRECT_LENGTH)
        if self.delay_active(t):
            return negative_response(
                sid, sub, NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED
            )
        if is_seed_request:
            return self._request_seed(sub, level, faults)
        return self._send_key(t, sub, level, data[1:], faults)

    def _request_seed(
        self, sub: int, level: int, faults: frozenset[str]
    ) -> Response:
        sid = SID_SECURITY_ACCESS
        if "counter_reset_on_seed_request" in faults:
            self.attempt_counter = 0
        if level in self.unlocked:
            return positive_response(
                sid, sub, seed_to_bytes(ZERO_SEED), seed=ZERO_SEED
            )
        seed = self.seed_source.next_seed(level, faults)
        self.pending_seed[level] = seed
        self.seed_issues += 1
        return positive_response(sid, sub, seed_to_bytes(seed), seed=seed)

    def _send_key(
        self,
        t: int,
        sub: int,
        level: int,
        key_bytes: bytes,
        faults: frozenset[str],
    ) -> Response:
        sid = SID_SECURITY_ACCESS
        key = int.from_bytes(key_bytes, "big")
        pending = self.pending_seed.get(level)
        if pending is None:
            if (
                "replay_accept" in faults
                and self.last_accepted_key.get(level) == key
            ):
                self.unlocked.add(level)
                self.attempt_counter = 0
                self.unlock_count += 1
                return positive_response(sid, sub)
            return negative_response(sid, sub, NRC_REQUEST_SEQUENCE_ERROR)
        self.pending_seed.pop(level, None)
        expected = compute_key(pending, level)
        if key == expected or "accept_any_key" in faults:
            self.unlocked.add(level)
            self.attempt_counter = 0
            self.last_accepted_key[level] = key
            self.unlock_count += 1
            return positive_response(sid, sub)
        if "counter_no_increment" not in faults:
            self.attempt_counter += 1
        if self.attempt_counter >= MAX_ATTEMPTS:
            if "delay_not_started" in faults:
                return negative_response(sid, sub, NRC_EXCEED_NUMBER_OF_ATTEMPTS)
            delay_ms = (
                EARLY_RELEASE_MS if "short_delay" in faults else DELAY_TIMER_MS
            )
            expiry = t + delay_ms
            if self.delay_expiry is None or expiry > self.delay_expiry:
                self.delay_expiry = expiry
            if "nrc_exceed_as_invalid_key" in faults:
                return negative_response(sid, sub, NRC_INVALID_KEY)
            return negative_response(sid, sub, NRC_EXCEED_NUMBER_OF_ATTEMPTS)
        return negative_response(sid, sub, NRC_INVALID_KEY)


# ── 요청-응답 교환 기록 ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Exchange:
    """요청 1건과 처리 전후 ECU 상태."""

    t: int
    request: bytes
    response: Response
    before: EcuSnapshot
    after: EcuSnapshot

    @property
    def sid(self) -> int:
        return self.request[0] if self.request else 0

    @property
    def sub(self) -> int | None:
        return self.request[1] if len(self.request) > 1 else None

    @property
    def level(self) -> int | None:
        if self.sid != SID_SECURITY_ACCESS:
            return None
        sub = self.sub
        if sub is None:
            return None
        return LEVEL_FOR_SUBFUNCTION.get(sub)


# ── SecurityAccess 감독관 ────────────────────────────────────────────────────


class SecurityMonitor:
    """진단 스택 감독관 — 접근·인증·잠금·세션·NRC 불변식을 감시한다.

    ECU 내부 동작을 참고 구현으로 다시 계산하는 것이 아니라, 관측한 교환과
    상태 스냅샷으로 불변식을 확인한다:

      · Programming 전환은 레벨 1 잠금 해제를 전제한다 (unauthorized_session)
      · 보호 쓰기(0x2E)는 세션에 맞는 보안 레벨을 요구한다 (unauthorized_service)
      · 같은 레벨에 같은 시드를 다시 내주지 않는다 (seed_reuse)
      · 소진된 시드·키 쌍은 새 requestSeed 없이 받지 않는다 (seed_replay_accepted)
      · 받은 키는 기대 키와 같아야 잠금 해제된다 (key_verify_bypass)
      · 세션 전환은 보안 레벨을 초기화한다 (security_not_reset_on_session_change)
      · 잘못된 키는 시도 카운터를 정확히 1 올린다 (attempt_counter_not_incremented,
        attempt_counter_reset_early)
      · 0x36 초과 응답은 잠금 타이머를 시작하고 만료 전 0x27 은 0x37 이어야 한다
        (delay_timer_missing, delay_timer_early_release)
      · ECU 리셋 뒤에도 잠금 타이머는 남아 있어야 한다 (boot_delay_missing)
      · S3 유휴가 지나면 비기본 세션을 Default 로 되돌린다 (s3_timeout_not_reverted)
      · 부정 응답 코드는 조건과 맞아야 한다 (nrc_mapping_error)
    """

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.last_seed: dict[int, int | None] = {}
        self.fresh_seed: dict[int, int | None] = {}
        self.armed_expiry: int | None = None
        self.last_invalid_key_t: int | None = None
        self.s3_deadline: int | None = None
        self.s3_flagged = False
        self.arm_count = 0
        self.observed = 0
        self.latched_cleared_t: int | None = None

    # ── 내부 ──
    def _flag(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.latched[kind] = t

    def _reconcile(self, t: int, domains: set[str]) -> None:
        """해당 도메인의 래치를 해소한다(세션 전환·잠금 해제·부팅 등)."""
        before_n = len(self.latched)
        for kind in list(self.latched):
            if FAULT_DOMAINS[kind] in domains:
                del self.latched[kind]
        if before_n and not self.latched:
            self.latched_cleared_t = t

    def _arm_delay(self, start_t: int) -> None:
        self.armed_expiry = start_t + DELAY_TIMER_MS
        self.arm_count += 1

    def active_domains(self) -> tuple[str, ...]:
        return tuple(
            sorted({FAULT_DOMAINS[k] for k in self.fault_counts})
        )

    # ── 시간 기반 사건 ──
    def on_tick(self, t: int, ecu: SecurityEcu) -> None:
        """매 틱 — S3 유휴 만료 확인·감독관 잠금 창 만료."""
        if self.s3_deadline is not None:
            if ecu.session is Session.DEFAULT:
                self.s3_deadline = None
                self.s3_flagged = False
            elif t >= self.s3_deadline and not self.s3_flagged:
                self.s3_flagged = True
                self._flag(t, "s3_timeout_not_reverted")
        if self.armed_expiry is not None and t >= self.armed_expiry:
            self.armed_expiry = None

    def on_boot(self, t: int, ecu: SecurityEcu) -> None:
        """ECU 재기동 완료 — 잠금 창 안이면 타이머 보존 여부를 확인한다."""
        self._reconcile(t, {"ACCESS", "AUTH", "SESSION", "NRC"})
        if self.armed_expiry is not None and t < self.armed_expiry:
            if ecu.delay_expiry is None or ecu.delay_expiry <= t:
                self._flag(t, "boot_delay_missing")
                self.armed_expiry = None

    def on_delay_expired(self, t: int) -> None:
        """잠금 타이머가 자연 만료됐다 — 시도 카운터 리셋이 정당하다."""
        if self.armed_expiry is not None and t >= self.armed_expiry:
            self.armed_expiry = None
            self._reconcile(t, {"LOCKOUT"})

    # ── 교환 관측 ──
    def observe(self, ex: Exchange) -> None:
        """요청-응답 교환 1건을 관측해 불변식을 점검한다."""
        self.observed += 1
        t = ex.t
        resp = ex.response
        before, after = ex.before, ex.after
        sid = ex.sid
        sub = ex.sub
        level = ex.level
        suppress_counter = False

        # 1) 잠금 창 준수 — 만료 전 0x27 요청은 0x37 이어야 한다.
        if (
            sid == SID_SECURITY_ACCESS
            and self.armed_expiry is not None
            and t < self.armed_expiry
            and sub in SECURITY_SUBFUNCTIONS
            and resp.nrc != NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED
        ):
            self._flag(t, "delay_timer_early_release")
            suppress_counter = True

        # 2) 해소 이벤트 — 이번 교환의 새 위반보다 먼저 반영한다.
        is_unlock_positive = (
            sid == SID_SECURITY_ACCESS
            and sub in (SUB_KEY_L1, SUB_KEY_L2)
            and resp.positive
        )
        if is_unlock_positive:
            self._reconcile(t, {"AUTH", "LOCKOUT", "NRC"})
        if sid == SID_SESSION_CONTROL and resp.positive and sub in (
            SUB_SESSION_DEFAULT,
            SUB_SESSION_PROGRAMMING,
            SUB_SESSION_EXTENDED,
        ):
            self._reconcile(t, {"ACCESS", "AUTH", "SESSION", "NRC"})
            self.fresh_seed.clear()

        # 3) 접근 제어 — 세션 전환·보호 쓰기
        if (
            sid == SID_SESSION_CONTROL
            and resp.positive
            and sub == SUB_SESSION_PROGRAMMING
            and 1 not in before.unlocked
        ):
            self._flag(t, "unauthorized_session")
        if (
            sid == SID_SESSION_CONTROL
            and resp.positive
            and sub in (
                SUB_SESSION_DEFAULT,
                SUB_SESSION_PROGRAMMING,
                SUB_SESSION_EXTENDED,
            )
            and int(sub) != before.session
            and after.unlocked
        ):
            self._flag(t, "security_not_reset_on_session_change")
        if sid == SID_WRITE_DATA and resp.positive:
            required = 2 if before.session == int(Session.PROGRAMMING) else 1
            if required not in before.unlocked:
                self._flag(t, "unauthorized_service")

        # 4) SecurityAccess 불변식
        if sid == SID_SECURITY_ACCESS and level is not None:
            self._observe_security(
                ex, level, suppress_counter
            )

        # 5) 시도 카운터 감소 — 성공·만료 없이 줄면 위반이다.
        key_negative = (
            sid == SID_SECURITY_ACCESS
            and sub in (SUB_KEY_L1, SUB_KEY_L2)
            and resp.nrc is not None
        )
        if (
            after.attempt_counter < before.attempt_counter
            and not key_negative
        ):
            legit = is_unlock_positive or before.boot_pending
            armed_passed = (
                self.armed_expiry is not None
                and t >= self.armed_expiry
            )
            if not legit and not armed_passed and not suppress_counter:
                self._flag(t, "attempt_counter_reset_early")

        # 6) S3 타이머 기준 시각 갱신 — 비기본 세션에서 요청을 받으면 재시작.
        if after.session != int(Session.DEFAULT):
            self.s3_deadline = t + S3_TIMEOUT_MS
            self.s3_flagged = False
        else:
            self.s3_deadline = None
            self.s3_flagged = False

    def _observe_security(
        self, ex: Exchange, level: int, suppress_counter: bool
    ) -> None:
        t = ex.t
        resp = ex.response
        sub = ex.sub
        before, after = ex.before, ex.after
        if sub in (SUB_SEED_L1, SUB_SEED_L2) and resp.positive:
            seed = resp.seed
            if seed is not None and seed != ZERO_SEED:
                if self.last_seed.get(level) == seed:
                    self._flag(t, "seed_reuse")
                self.last_seed[level] = seed
                self.fresh_seed[level] = seed
            else:
                self.fresh_seed[level] = None
            return
        if sub in (SUB_KEY_L1, SUB_KEY_L2) and resp.positive:
            fresh = self.fresh_seed.get(level)
            key = (
                int.from_bytes(ex.request[2:6], "big")
                if len(ex.request) >= 6
                else None
            )
            if fresh is None:
                self._flag(t, "seed_replay_accepted")
            elif key != compute_key(fresh, level):
                self._flag(t, "key_verify_bypass")
            self.fresh_seed[level] = None
            return
        if sub in (SUB_KEY_L1, SUB_KEY_L2) and resp.nrc is not None:
            self.fresh_seed[level] = None
            nrc = resp.nrc
            if nrc == NRC_INVALID_KEY:
                if after.attempt_counter <= before.attempt_counter:
                    if (
                        after.attempt_counter < before.attempt_counter
                        and not suppress_counter
                    ):
                        self._flag(t, "attempt_counter_reset_early")
                    else:
                        self._flag(t, "attempt_counter_not_incremented")
                elif after.attempt_counter >= MAX_ATTEMPTS:
                    self._flag(t, "nrc_mapping_error")
                self.last_invalid_key_t = t
                return
            if nrc == NRC_EXCEED_NUMBER_OF_ATTEMPTS:
                if after.attempt_counter < MAX_ATTEMPTS:
                    self._flag(t, "attempt_counter_not_incremented")
                if after.delay_active:
                    self._arm_delay(t)
                else:
                    self._flag(t, "delay_timer_missing")
                self.last_invalid_key_t = t
                return
            if nrc == NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED:
                if self.armed_expiry is None and self.last_invalid_key_t:
                    self._arm_delay(self.last_invalid_key_t)
                return
            if nrc == NRC_REQUEST_SEQUENCE_ERROR and self.armed_expiry and (
                t < self.armed_expiry
            ):
                return
