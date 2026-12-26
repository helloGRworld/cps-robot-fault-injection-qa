"""차량 SW QA #19 — 진단 방화벽(Diagnostic Firewall)·세션별 서비스 허용 목록 모델.

실제 차량·게이트웨이·방화벽·상용 진단기가 아니라 표준 라이브러리만으로 만든
합성 시뮬레이션이다. 중앙 게이트웨이의 진단 방화벽이 외부 진단 포트(OBD)와
외부 통신 포트(EXT)에서 들어오는 UDS 스타일 진단 요청을 검사해 내부 진단
버스의 대표 ECU(DST_ECM) 또는 기능 주소(DST_FUNC)로 브리지할지 결정한다.

  · 포트 2종: OBD(외부 진단 포트) · EXT(외부 통신 포트 — 진단 버스 브리지 불가)
  · 세션 3종: default(0x01) · programming(0x02) · extended(0x03)
  · 서비스 12종: 0x10 · 0x11 · 0x14 · 0x22 · 0x27 · 0x2E · 0x2F · 0x31
    · 0x34 · 0x36 · 0x37 · 0x3E
  · 정책: 세션별 화이트리스트 3개 · 전역 블랙리스트 2종(0x11 · 0x14)
    · 보안 잠금 필요 서비스 3종(0x2E · 0x31 · 0x14)
    · 기능 주소(0x7DF) 허용 서비스 3종(0x10 · 0x22 · 0x3E)
    · 테스터별 속도 제한(200 ms 창에 3건) · 규칙 표 16슬롯
  · 감독관 도메인 8: SOURCE · WHITELIST · BLACKLIST · SECURITY · FUNCTIONAL
    · RATE · RULE · NRC
  · 감독관 사유 15종 + 미분류 센티널 1종, 합성 결함 코드 E911~E9FF
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF

BASE_SEED = 20261242
DEFAULT_TRIALS = 200

TICK_MS = 10
ANOMALY_LATCH_MS = 300
REQ_GAP_MS = 80
BURST_GAP_MS = 10
BOOT_DELAY_MS = 60
RATE_WINDOW_MS = 200
RATE_LIMIT = 3
REBOOT_LOAD_WINDOW_MS = 400
UPDATE_WINDOW_MS = 400
IDLE_AFTER_BURST_MS = 220

RULE_TABLE_CAPACITY = 16

#: 포트 — OBD 만 신뢰된 진단 테스터가 붙는 진단 포트다.
PORT_OBD = "OBD"
PORT_EXT = "EXT"
PORT_NAMES: tuple[str, ...] = (PORT_OBD, PORT_EXT)

#: 테스터 출처 주소와 대상 주소(11비트 CAN 식별자 스타일 합성 값).
SRC_OEM = 0x0E0
SRC_FORGED = 0x0E6
SRC_EXT = 0x0F0
TRUSTED_SOURCES: frozenset[int] = frozenset({SRC_OEM})
DST_ECM = 0x7E0
DST_FUNC = 0x7DF

#: 서비스 식별자(UDS 스타일 합성 규칙).
SID_DIAG_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_CLEAR_DTC = 0x14
SID_READ_DATA = 0x22
SID_SECURITY_ACCESS = 0x27
SID_WRITE_DATA = 0x2E
SID_IO_CONTROL = 0x2F
SID_ROUTINE_CONTROL = 0x31
SID_REQUEST_DOWNLOAD = 0x34
SID_TRANSFER_DATA = 0x36
SID_REQUEST_TRANSFER_EXIT = 0x37
SID_TESTER_PRESENT = 0x3E

SID_NAMES: dict[int, str] = {
    SID_DIAG_SESSION_CONTROL: "0x10",
    SID_ECU_RESET: "0x11",
    SID_CLEAR_DTC: "0x14",
    SID_READ_DATA: "0x22",
    SID_SECURITY_ACCESS: "0x27",
    SID_WRITE_DATA: "0x2E",
    SID_IO_CONTROL: "0x2F",
    SID_ROUTINE_CONTROL: "0x31",
    SID_REQUEST_DOWNLOAD: "0x34",
    SID_TRANSFER_DATA: "0x36",
    SID_REQUEST_TRANSFER_EXIT: "0x37",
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

#: 부정 응답 코드(방화벽 거부 · 백엔드 응답 공용).
NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_CONDITIONS_NOT_CORRECT = 0x22
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35

NRC_NAMES: dict[int, str] = {
    NRC_SERVICE_NOT_SUPPORTED: "serviceNotSupported",
    NRC_SUBFUNCTION_NOT_SUPPORTED: "subFunctionNotSupported",
    NRC_CONDITIONS_NOT_CORRECT: "conditionsNotCorrect",
    NRC_SECURITY_ACCESS_DENIED: "securityAccessDenied",
    NRC_INVALID_KEY: "invalidKey",
}

#: 세션별 서비스 허용 목록(화이트리스트).
DEFAULT_WHITELIST: frozenset[int] = frozenset(
    {SID_DIAG_SESSION_CONTROL, SID_ECU_RESET, SID_READ_DATA,
     SID_TESTER_PRESENT}
)
EXTENDED_WHITELIST: frozenset[int] = frozenset(
    {SID_DIAG_SESSION_CONTROL, SID_ECU_RESET, SID_CLEAR_DTC, SID_READ_DATA,
     SID_SECURITY_ACCESS, SID_WRITE_DATA, SID_ROUTINE_CONTROL,
     SID_TESTER_PRESENT}
)
PROGRAMMING_WHITELIST: frozenset[int] = frozenset(
    {SID_DIAG_SESSION_CONTROL, SID_ECU_RESET, SID_SECURITY_ACCESS,
     SID_REQUEST_DOWNLOAD, SID_TRANSFER_DATA, SID_REQUEST_TRANSFER_EXIT,
     SID_TESTER_PRESENT}
)
SESSION_WHITELISTS: dict[int, frozenset[int]] = {
    SESSION_DEFAULT: DEFAULT_WHITELIST,
    SESSION_EXTENDED: EXTENDED_WHITELIST,
    SESSION_PROGRAMMING: PROGRAMMING_WHITELIST,
}

#: 전역 블랙리스트 — 화이트리스트보다 우선한다.
BLACKLIST: frozenset[int] = frozenset({SID_ECU_RESET, SID_CLEAR_DTC})

#: 보안 잠금 해제(unlocked)가 필요한 서비스.
SECURITY_REQUIRED: frozenset[int] = frozenset(
    {SID_WRITE_DATA, SID_ROUTINE_CONTROL, SID_CLEAR_DTC}
)

#: 기능 주소(0x7DF)로 브로드캐스트해도 되는 서비스.
FUNCTIONAL_ALLOWED: frozenset[int] = frozenset(
    {SID_DIAG_SESSION_CONTROL, SID_READ_DATA, SID_TESTER_PRESENT}
)

#: 규칙 표 확장 슬롯에 넣으려는 벤더 서비스(허용 목록에 없는 서비스).
VENDOR_SID = SID_IO_CONTROL
VENDOR_RULE_NAME = "vendor_ext_default"

#: 감독관이 쓰는 규칙 키 — 방화벽 거부 사유.
RULE_ALLOW = "allowed"
RULE_SOURCE_PORT = "source_port"
RULE_SOURCE_ADDR = "source_addr"
RULE_RATE = "rate_limit"
RULE_FUNCTIONAL = "functional_restricted"
RULE_BLACKLIST = "blacklist"
RULE_WHITELIST = "whitelist"
RULE_SECURITY = "security_locked"

RULE_NAMES: dict[str, str] = {
    RULE_ALLOW: "허용",
    RULE_SOURCE_PORT: "미인가 포트 브리지 거부",
    RULE_SOURCE_ADDR: "미등록 테스터 출처 거부",
    RULE_RATE: "속도 제한 초과",
    RULE_FUNCTIONAL: "기능 주소 제한 서비스 거부",
    RULE_BLACKLIST: "전역 블랙리스트",
    RULE_WHITELIST: "세션 허용 목록 밖 서비스",
    RULE_SECURITY: "보안 잠금 중 제한 서비스",
}

#: 미분류 응답 불일치 센티널 — 정상 운용에서는 0건이어야 한다.
UNCLASSIFIED_REASON = "unclassified_mismatch"


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    SOURCE = "SOURCE"
    WHITELIST = "WHITELIST"
    BLACKLIST = "BLACKLIST"
    SECURITY = "SECURITY"
    FUNCTIONAL = "FUNCTIONAL"
    RATE = "RATE"
    RULE = "RULE"
    NRC = "NRC"


#: 감독관 합성 결함 코드(E9xx) — 출처 E91x · 허용목록 E92x · 블랙리스트 E93x
#: · 보안 E94x · 기능 주소 E95x · 속도 E96x · 규칙 표 E97x · NRC E98x
#: · 미분류 E9FF.
class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리)."""

    UNTRUSTED_PORT_BRIDGE = 0xE911
    SPOOFED_SOURCE_FORWARDED = 0xE912
    WHITELIST_SKIP_DEFAULT = 0xE921
    WHITELIST_SKIP_EXTENDED = 0xE922
    WHITELIST_SKIP_PROGRAMMING = 0xE923
    BLACKLIST_AFTER_WHITELIST = 0xE931
    SECURITY_LOCKED_WRITE = 0xE941
    SECURITY_LOCKED_ROUTINE = 0xE942
    FUNCTIONAL_WRITE_ALLOWED = 0xE951
    FUNCTIONAL_ROUTINE_ALLOWED = 0xE952
    RATE_LIMIT_MISSING = 0xE961
    RATE_LIMIT_KEYED_BY_SID = 0xE962
    RULES_NOT_LOADED_AFTER_REBOOT = 0xE971
    RULE_TABLE_INDEX_OVERFLOW = 0xE972
    NRC_MAPPING_ERROR = 0xE981
    UNCLASSIFIED_MISMATCH = 0xE9FF


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "untrusted_port_bridge_bypass": int(FaultCode.UNTRUSTED_PORT_BRIDGE),
    "spoofed_tester_source_forwarded": int(
        FaultCode.SPOOFED_SOURCE_FORWARDED
    ),
    "default_session_restricted_sid_allowed": int(
        FaultCode.WHITELIST_SKIP_DEFAULT
    ),
    "extended_session_restricted_sid_allowed": int(
        FaultCode.WHITELIST_SKIP_EXTENDED
    ),
    "programming_session_restricted_sid_allowed": int(
        FaultCode.WHITELIST_SKIP_PROGRAMMING
    ),
    "blacklist_priority_inverted": int(FaultCode.BLACKLIST_AFTER_WHITELIST),
    "security_locked_write_allowed": int(FaultCode.SECURITY_LOCKED_WRITE),
    "security_locked_routine_allowed": int(FaultCode.SECURITY_LOCKED_ROUTINE),
    "functional_address_write_allowed": int(
        FaultCode.FUNCTIONAL_WRITE_ALLOWED
    ),
    "functional_address_routine_allowed": int(
        FaultCode.FUNCTIONAL_ROUTINE_ALLOWED
    ),
    "rate_limit_missing": int(FaultCode.RATE_LIMIT_MISSING),
    "rate_limit_keyed_by_sid": int(FaultCode.RATE_LIMIT_KEYED_BY_SID),
    "rules_not_loaded_after_reboot": int(
        FaultCode.RULES_NOT_LOADED_AFTER_REBOOT
    ),
    "rule_table_index_overflow": int(FaultCode.RULE_TABLE_INDEX_OVERFLOW),
    "nrc_mapping_error": int(FaultCode.NRC_MAPPING_ERROR),
    UNCLASSIFIED_REASON: int(FaultCode.UNCLASSIFIED_MISMATCH),
}

FAULT_LABELS: dict[str, str] = {
    "untrusted_port_bridge_bypass": (
        "미인가 EXT 포트 요청을 진단 버스로 브리지"
    ),
    "spoofed_tester_source_forwarded": "미등록 테스터 출처 주소 요청 통과",
    "default_session_restricted_sid_allowed": (
        "Default 세션 허용 목록 밖 0x34 통과"
    ),
    "extended_session_restricted_sid_allowed": (
        "Extended 세션 허용 목록 밖 0x34 통과"
    ),
    "programming_session_restricted_sid_allowed": (
        "Programming 세션 허용 목록 밖 0x22 통과"
    ),
    "blacklist_priority_inverted": (
        "화이트리스트가 블랙리스트보다 먼저 평가(0x11 통과)"
    ),
    "security_locked_write_allowed": (
        "보안 잠금 중 WriteDataByIdentifier(0x2E) 통과"
    ),
    "security_locked_routine_allowed": (
        "보안 잠금 중 RoutineControl(0x31) 통과"
    ),
    "functional_address_write_allowed": (
        "기능 주소(0x7DF)로 금지 서비스 0x2E 통과"
    ),
    "functional_address_routine_allowed": (
        "기능 주소(0x7DF)로 금지 서비스 0x31 통과"
    ),
    "rate_limit_missing": "테스터 속도 제한 누락(버스트 전부 통과)",
    "rate_limit_keyed_by_sid": (
        "속도 제한 카운터를 테스터가 아니라 SID 로 셈(서비스 섞은 버스트 통과)"
    ),
    "rules_not_loaded_after_reboot": (
        "게이트웨이 재부팅 뒤 규칙 미로드(빈 표 fail-open)"
    ),
    "rule_table_index_overflow": (
        "규칙 표 인덱스 래핑(17번째 규칙이 슬롯 0 덮어씀)"
    ),
    "nrc_mapping_error": "방화벽 거부 부정 응답 코드 매핑 오답(11↔22)",
    UNCLASSIFIED_REASON: "분류되지 않은 응답 불일치(미발생 센티널)",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "untrusted_port_bridge_bypass": str(Domain.SOURCE),
    "spoofed_tester_source_forwarded": str(Domain.SOURCE),
    "default_session_restricted_sid_allowed": str(Domain.WHITELIST),
    "extended_session_restricted_sid_allowed": str(Domain.WHITELIST),
    "programming_session_restricted_sid_allowed": str(Domain.WHITELIST),
    "blacklist_priority_inverted": str(Domain.BLACKLIST),
    "security_locked_write_allowed": str(Domain.SECURITY),
    "security_locked_routine_allowed": str(Domain.SECURITY),
    "functional_address_write_allowed": str(Domain.FUNCTIONAL),
    "functional_address_routine_allowed": str(Domain.FUNCTIONAL),
    "rate_limit_missing": str(Domain.RATE),
    "rate_limit_keyed_by_sid": str(Domain.RATE),
    "rules_not_loaded_after_reboot": str(Domain.RULE),
    "rule_table_index_overflow": str(Domain.RULE),
    "nrc_mapping_error": str(Domain.NRC),
    UNCLASSIFIED_REASON: str(Domain.NRC),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "ext_bridge_allow",
    "source_spoof_allow",
    "whitelist_skip_default",
    "whitelist_skip_extended",
    "whitelist_skip_programming",
    "blacklist_after_whitelist",
    "security_write_skip",
    "security_routine_skip",
    "functional_write_skip",
    "functional_routine_skip",
    "rate_limit_skip",
    "rate_limit_keyed_by_sid",
    "rules_missing_after_reboot",
    "rule_index_wrap",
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
    """합성 4바이트 시드 — 시행 시드에서 파생한다."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64() & MASK32


def derive_key(seed: int) -> int:
    """합성 시드 → 키 파생(좌회전 7비트 + XOR)."""
    x = (seed ^ 0xA5A55A5A) & MASK32
    x = ((x << 7) | (x >> 25)) & MASK32
    return (x ^ 0x5A5A5A5A) & MASK32


# ── 규칙 표 ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Rule:
    """방화벽 규칙 1개 — 세션별 허용 목록 슬롯이거나 빈 확장 슬롯이다."""

    slot: int
    name: str
    kind: str
    session: int = 0
    mask: frozenset[int] = frozenset()


RULE_KIND_SESSION = "session_whitelist"
RULE_KIND_RESERVED = "reserved"


def golden_rule_table() -> tuple[Rule, ...]:
    """기준 규칙 표 16슬롯 — 슬롯 0·1·2 가 세션별 허용 목록이다."""
    rules: list[Rule] = [
        Rule(0, "session_default", RULE_KIND_SESSION,
             SESSION_DEFAULT, DEFAULT_WHITELIST),
        Rule(1, "session_extended", RULE_KIND_SESSION,
             SESSION_EXTENDED, EXTENDED_WHITELIST),
        Rule(2, "session_programming", RULE_KIND_SESSION,
             SESSION_PROGRAMMING, PROGRAMMING_WHITELIST),
    ]
    for slot in range(len(rules), RULE_TABLE_CAPACITY):
        rules.append(Rule(slot, f"reserved_{slot}", RULE_KIND_RESERVED))
    return tuple(rules)


def rule_table_from_names(names: Sequence[str]) -> tuple[Rule, ...]:
    """규칙 이름 목록을 빈 확장 슬롯 규칙으로 바꾼다(보조 도우미)."""
    return tuple(
        Rule(slot, name, RULE_KIND_RESERVED)
        for slot, name in enumerate(names)
    )


def golden_bundle() -> tuple[Rule, ...]:
    """정상 규칙 번들 16개(용량 이내)."""
    return golden_rule_table()


def vendor_bundle() -> tuple[Rule, ...]:
    """확장 번들 17개 — 17번째 규칙이 기본 세션 허용 목록에 0x2F 를 더한다.

    기준 방화벽은 용량(16)을 넘는 번들을 거부하지만, 인덱스가 4비트에서
    래핑되는 결함은 17번째 규칙(slot 16 → 0)이 슬롯 0 을 덮어쓴다.
    """
    extra = Rule(
        RULE_TABLE_CAPACITY,
        VENDOR_RULE_NAME,
        RULE_KIND_SESSION,
        SESSION_DEFAULT,
        DEFAULT_WHITELIST | frozenset({VENDOR_SID}),
    )
    return golden_rule_table() + (extra,)


def whitelist_from_table(
    table: tuple[Rule, ...] | list[Rule], session: int
) -> frozenset[int] | None:
    """규칙 표에서 세션의 허용 목록을 찾는다 — 없으면 None(규칙 미로드)."""
    for rule in table:
        if rule.kind == RULE_KIND_SESSION and rule.session == session:
            return rule.mask
    return None


def rule_table_digest(table: tuple[Rule, ...] | list[Rule]) -> str:
    """규칙 표 상태 서명(16진 16자리) — 수렴 판정용."""
    parts = [
        f"{r.slot}:{r.name}:{r.kind}:{r.session}:"
        + ",".join(f"{s:02X}" for s in sorted(r.mask))
        for r in table
    ]
    blob = "|".join(parts).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


GOLDEN_TABLE_DIGEST = rule_table_digest(golden_rule_table())


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def req_session(sub: int) -> bytes:
    return bytes([SID_DIAG_SESSION_CONTROL, sub])


def req_reset() -> bytes:
    return bytes([SID_ECU_RESET, 0x01])


def req_clear_dtc() -> bytes:
    return bytes([SID_CLEAR_DTC, 0xFF, 0xFF, 0xFF])


def req_read(did: int = 0xF190) -> bytes:
    return bytes([SID_READ_DATA, (did >> 8) & 0xFF, did & 0xFF])


def req_seed() -> bytes:
    return bytes([SID_SECURITY_ACCESS, 0x01])


def req_key(key: int) -> bytes:
    return bytes([SID_SECURITY_ACCESS, 0x02]) + key.to_bytes(4, "big")


def req_write(did: int = 0xF1A0, data: bytes = b"\x12\x34") -> bytes:
    return bytes([SID_WRITE_DATA, (did >> 8) & 0xFF, did & 0xFF]) + data


def req_io_control(did: int = 0xF190) -> bytes:
    return bytes([SID_IO_CONTROL, (did >> 8) & 0xFF, did & 0xFF, 0x03, 0x00])


def req_routine(sub: int = 0x01, rid: int = 0x0203) -> bytes:
    return bytes(
        [SID_ROUTINE_CONTROL, sub, (rid >> 8) & 0xFF, rid & 0xFF]
    )


def req_download(address: int = 0x0001_0000) -> bytes:
    return (
        bytes([SID_REQUEST_DOWNLOAD, 0x00, 0x44])
        + address.to_bytes(4, "big")
        + (0x1000).to_bytes(4, "big")
    )


def req_transfer(bsc: int = 0x01, data: bytes = b"\xaa\x55\x0f\xf0") -> bytes:
    return bytes([SID_TRANSFER_DATA, bsc]) + data


def req_exit() -> bytes:
    return bytes([SID_REQUEST_TRANSFER_EXIT])


def req_tester_present() -> bytes:
    return bytes([SID_TESTER_PRESENT, 0x00])


# ── 요청·결정 ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DiagRequest:
    """방화벽에 도착한 진단 요청 1건."""

    port: str
    src: int
    dst: int
    data: bytes

    @property
    def sid(self) -> int:
        return self.data[0]

    def as_tuple(self) -> tuple[str, int, int, str]:
        return (self.port, self.src, self.dst, self.data.hex().upper())


@dataclass(frozen=True)
class Decision:
    """방화벽의 결정 1건 — 허용(브리지)이면 백엔드 응답을 그대로 돌려준다."""

    allowed: bool
    rule: str
    response: bytes
    forwarded: bool
    checked: tuple[str, ...]

    @property
    def denied(self) -> bool:
        return not self.allowed


# ── 백엔드 ECU(전달된 요청을 실행하는 단순 응답기) ──────────────────────────


class DiagBackend:
    """진단 버스 뒤의 가상 ECU — 방화벽이 브리지한 요청만 실행한다.

    보안 게이트는 방화벽이 담당하고, 백엔드는 전달된 요청을 그대로 실행해
    결정론적 응답을 돌려준다(세션·보안 상태는 방화벽이 응답을 보고 추적).
    """

    def __init__(self, trial_seed: int) -> None:
        self.trial_seed = trial_seed
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed: int | None = None
        self.unlock_seq = 0

    def reset(self) -> None:
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed = None

    def state_key(self) -> tuple[int, bool, int | None]:
        return (self.session, self.unlocked, self.seed)

    def _read_bytes(self, did: int) -> bytes:
        x = SplitMix64(self.trial_seed ^ (did * 0x9E37)).next_u64()
        return bytes([(x >> 8) & 0xFF, x & 0xFF])

    def handle(self, data: bytes) -> bytes:
        if not data:
            return bytes([0x7F, 0x00, NRC_SERVICE_NOT_SUPPORTED])
        sid = data[0]
        if sid == SID_DIAG_SESSION_CONTROL:
            if len(data) == 2 and data[1] in SESSION_NAMES:
                self.session = data[1]
                self.unlocked = False
                self.seed = None
                return bytes([0x50, data[1]])
            return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
        if sid == SID_ECU_RESET:
            self.reset()
            return bytes([0x51, 0x01])
        if sid == SID_CLEAR_DTC:
            return bytes([0x54])
        if sid == SID_READ_DATA:
            if len(data) < 3:
                return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
            did = (data[1] << 8) | data[2]
            return bytes([0x62, data[1], data[2]]) + self._read_bytes(did)
        if sid == SID_SECURITY_ACCESS:
            return self._security_access(data)
        if sid == SID_WRITE_DATA:
            if len(data) < 4:
                return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
            return bytes([0x6E, data[1], data[2]])
        if sid == SID_IO_CONTROL:
            if len(data) < 3:
                return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
            return bytes([0x6F, data[1], data[2], 0x00])
        if sid == SID_ROUTINE_CONTROL:
            if len(data) < 4:
                return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
            return bytes([0x71, data[1], data[2], data[3], 0x00])
        if sid == SID_REQUEST_DOWNLOAD:
            return bytes([0x74, 0x20, 0x00, 0x22])
        if sid == SID_TRANSFER_DATA:
            if len(data) < 2:
                return bytes([0x7F, sid, NRC_SUBFUNCTION_NOT_SUPPORTED])
            return bytes([0x76, data[1]])
        if sid == SID_REQUEST_TRANSFER_EXIT:
            return bytes([0x77])
        if sid == SID_TESTER_PRESENT:
            return bytes([0x7E, 0x00])
        return bytes([0x7F, sid, NRC_SERVICE_NOT_SUPPORTED])

    def _security_access(self, data: bytes) -> bytes:
        if len(data) < 2:
            return bytes(
                [0x7F, SID_SECURITY_ACCESS,
                 NRC_SUBFUNCTION_NOT_SUPPORTED]
            )
        sub = data[1]
        if sub == 0x01 and len(data) == 2:
            self.seed = seed_for(self.trial_seed, 0)
            self.unlock_seq += 1
            return bytes([0x67, 0x01]) + self.seed.to_bytes(4, "big")
        if sub == 0x02 and len(data) == 6:
            if self.seed is None:
                return bytes(
                    [0x7F, SID_SECURITY_ACCESS,
                     NRC_SUBFUNCTION_NOT_SUPPORTED]
                )
            key = int.from_bytes(data[2:6], "big")
            if key == derive_key(self.seed):
                self.unlocked = True
                self.seed = None
                return bytes([0x67, 0x02])
            return bytes([0x7F, SID_SECURITY_ACCESS, NRC_INVALID_KEY])
        return bytes(
            [0x7F, SID_SECURITY_ACCESS, NRC_SUBFUNCTION_NOT_SUPPORTED]
        )


# ── 진단 방화벽(기준 모드·결함 주입 공용) ───────────────────────────────────


class DiagFirewall:
    """가상 진단 방화벽 — 결함 스위치가 비어 있으면 기준 방화벽이다.

    판정 순서(기준): 출처 포트 → 출처 주소 → 속도 제한 → 기능 주소 제한
    → 블랙리스트 → 세션 허용 목록 → 보안 잠금 → 브리지(허용).
    거부하면 `7F <SID> <NRC>` 를 테스터에게 돌려주고 내부 버스로 보내지
    않는다. 브리지하면 백엔드 응답을 그대로 돌려주고 응답을 보고 세션·
    보안 상태를 추적한다.
    """

    def __init__(self, trial_seed: int) -> None:
        self.trial_seed = trial_seed
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.backend = DiagBackend(trial_seed)
        self.rule_table: tuple[Rule, ...] = golden_rule_table()
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed: int | None = None
        self.rate_history: dict[tuple[object, ...], list[int]] = {}
        self.audit_blocked = 0
        self.audit_logged = 0
        self.blocks_by_rule: dict[str, int] = {}
        self.forwarded = 0
        self.denied = 0
        self.reboots = 0
        self.rule_updates = 0
        self.rule_reloads = 0
        self.rejected_updates = 0

    # ── 상태 관측 ──
    def rule_digest(self) -> str:
        return rule_table_digest(self.rule_table)

    def state_key(self) -> tuple[object, ...]:
        """수렴 판정용 상태 서명 — 세션·보안·시드·규칙 표."""
        return (
            self.session,
            self.unlocked,
            self.seed,
            self.rule_digest(),
        )

    # ── 게이트웨이 사건 ──
    def reboot(self) -> None:
        """게이트웨이 재부팅 — 휘발성 상태 초기화 뒤 규칙 표를 다시 읽는다."""
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed = None
        self.backend.reset()
        self.reboots += 1
        if "rules_missing_after_reboot" in self.faults:
            self.rule_table = ()
        else:
            self.rule_table = golden_rule_table()

    def apply_rule_bundle(self, bundle: tuple[Rule, ...]) -> bool:
        """규칙 번들 적재 — 용량 초과면 거부(결함은 4비트 래핑으로 덮어쓴다)."""
        if len(bundle) > RULE_TABLE_CAPACITY:
            if "rule_index_wrap" in self.faults:
                slots: list[Rule] = list(self.rule_table)
                if not slots:
                    slots = [
                        Rule(i, f"reserved_{i}", RULE_KIND_RESERVED)
                        for i in range(RULE_TABLE_CAPACITY)
                    ]
                for idx, rule in enumerate(bundle):
                    slot = idx % RULE_TABLE_CAPACITY
                    slots[slot] = replace(rule, slot=slot)
                self.rule_table = tuple(slots)
                self.rule_updates += 1
                return True
            self.rejected_updates += 1
            return False
        self.rule_table = bundle
        if len(bundle) == RULE_TABLE_CAPACITY:
            self.rule_reloads += 1
        else:
            self.rule_updates += 1
        return True

    # ── 속도 제한 ──
    def _rate_exceeded(self, req: DiagRequest, t: int) -> bool:
        sid = req.sid
        if "rate_limit_keyed_by_sid" in self.faults:
            key: tuple[object, ...] = (req.port, req.src, sid)
        else:
            key = (req.port, req.src)
        hist = [
            ts for ts in self.rate_history.get(key, [])
            if t - ts < RATE_WINDOW_MS
        ]
        count = len(hist) + 1
        hist.append(t)
        self.rate_history[key] = hist
        return count > RATE_LIMIT

    # ── 요청 처리 ──
    def submit(self, req: DiagRequest, t: int) -> Decision:
        sid = req.sid
        faults = self.faults
        checked: list[str] = [str(Domain.SOURCE)]

        # 1. 출처 포트 — EXT 포트는 진단 버스로 브리지하지 않는다.
        port_ok = req.port == PORT_OBD or "ext_bridge_allow" in faults
        if not port_ok:
            return self._deny(
                sid, NRC_SERVICE_NOT_SUPPORTED, RULE_SOURCE_PORT, checked
            )
        # 2. 출처 주소 — 등록된 테스터 출처만 허용한다.
        src_ok = (
            req.src in TRUSTED_SOURCES
            or (req.port == PORT_EXT and "ext_bridge_allow" in faults)
            or "source_spoof_allow" in faults
        )
        if not src_ok:
            return self._deny(
                sid, NRC_SERVICE_NOT_SUPPORTED, RULE_SOURCE_ADDR, checked
            )
        # 3. 속도 제한 — 테스터별 200 ms 창에 3건까지.
        checked.append(str(Domain.RATE))
        if self._rate_exceeded(req, t) and "rate_limit_skip" not in faults:
            return self._deny(
                sid, NRC_CONDITIONS_NOT_CORRECT, RULE_RATE, checked
            )
        # 4. 기능 주소 — 브로드캐스트해도 되는 서비스만 허용한다.
        if req.dst == DST_FUNC:
            checked.append(str(Domain.FUNCTIONAL))
            skip_func = (
                (sid == SID_WRITE_DATA and "functional_write_skip" in faults)
                or (
                    sid == SID_ROUTINE_CONTROL
                    and "functional_routine_skip" in faults
                )
            )
            if sid not in FUNCTIONAL_ALLOWED and not skip_func:
                return self._deny(
                    sid, NRC_SERVICE_NOT_SUPPORTED, RULE_FUNCTIONAL,
                    checked,
                )
        # 5. 규칙 표 조회 — 블랙리스트·세션 허용 목록.
        checked.extend(
            [str(Domain.BLACKLIST), str(Domain.WHITELIST), str(Domain.RULE)]
        )
        if not self.rule_table:
            # 규칙 미로드 — 기본 정책 fail-open(빈 표는 모두 허용).
            return self._allow(req, checked)
        mask = whitelist_from_table(self.rule_table, self.session)
        wl_ok = mask is not None and sid in mask
        skip_wl = (
            (self.session == SESSION_DEFAULT
             and "whitelist_skip_default" in faults)
            or (self.session == SESSION_EXTENDED
                and "whitelist_skip_extended" in faults)
            or (self.session == SESSION_PROGRAMMING
                and "whitelist_skip_programming" in faults)
        )
        if skip_wl:
            wl_ok = True
        bl_blocked = sid in BLACKLIST
        if "blacklist_after_whitelist" in faults:
            # 우선순위 역전 — 화이트리스트가 맞으면 블랙리스트를 보지 않는다.
            if not wl_ok:
                if bl_blocked:
                    return self._deny(
                        sid, NRC_SERVICE_NOT_SUPPORTED, RULE_BLACKLIST,
                        checked,
                    )
                return self._deny(
                    sid, NRC_SERVICE_NOT_SUPPORTED, RULE_WHITELIST, checked
                )
        else:
            if bl_blocked:
                return self._deny(
                    sid, NRC_SERVICE_NOT_SUPPORTED, RULE_BLACKLIST, checked
                )
            if not wl_ok:
                return self._deny(
                    sid, NRC_SERVICE_NOT_SUPPORTED, RULE_WHITELIST, checked
                )
        # 6. 보안 잠금 — 쓰기·루틴·DTC 삭제는 해제 상태에서만.
        if sid in SECURITY_REQUIRED:
            checked.append(str(Domain.SECURITY))
            skip_sec = (
                (sid == SID_WRITE_DATA and "security_write_skip" in faults)
                or (
                    sid == SID_ROUTINE_CONTROL
                    and "security_routine_skip" in faults
                )
            )
            if not self.unlocked and not skip_sec:
                return self._deny(
                    sid, NRC_SECURITY_ACCESS_DENIED, RULE_SECURITY, checked
                )
        return self._allow(req, checked)

    def _deny(
        self,
        sid: int,
        nrc: int,
        rule: str,
        checked: list[str],
    ) -> Decision:
        out_nrc = nrc
        if "nrc_swap" in self.faults:
            if nrc == NRC_SERVICE_NOT_SUPPORTED:
                out_nrc = NRC_CONDITIONS_NOT_CORRECT
            elif nrc == NRC_CONDITIONS_NOT_CORRECT:
                out_nrc = NRC_SERVICE_NOT_SUPPORTED
        self.audit_blocked += 1
        if "audit_drop" not in self.faults:
            self.audit_logged += 1
        self.blocks_by_rule[rule] = self.blocks_by_rule.get(rule, 0) + 1
        self.denied += 1
        return Decision(
            allowed=False,
            rule=rule,
            response=bytes([0x7F, sid, out_nrc]),
            forwarded=False,
            checked=tuple(checked),
        )

    def _allow(self, req: DiagRequest, checked: list[str]) -> Decision:
        response = self.backend.handle(req.data)
        self._observe(response)
        self.forwarded += 1
        return Decision(
            allowed=True,
            rule=RULE_ALLOW,
            response=response,
            forwarded=True,
            checked=tuple(checked),
        )

    def _observe(self, response: bytes) -> None:
        """브리지한 요청의 응답을 보고 세션·보안 상태를 추적한다."""
        code = response[0] if response else -1
        if code == 0x50 and len(response) == 2:
            self.session = response[1]
            self.unlocked = False
            self.seed = None
        elif code == 0x67 and len(response) >= 2:
            if response[1] == 0x01 and len(response) >= 6:
                self.seed = int.from_bytes(response[2:6], "big")
            elif response[1] == 0x02:
                self.unlocked = True
                self.seed = None
        elif code == 0x51:
            self.session = SESSION_DEFAULT
            self.unlocked = False
            self.seed = None
        elif code == 0x7F and len(response) >= 2:
            if response[1] == SID_ECU_RESET:
                self.session = SESSION_DEFAULT
                self.unlocked = False
                self.seed = None


# ── 응답 불일치 분류 ─────────────────────────────────────────────────────────


def classify_mismatch(
    *,
    sid: int,
    session: int,
    ref_rule: str,
    ref_response: bytes,
    act_response: bytes,
    act_allowed: bool,
    reboot_age_ms: int | None,
    update_age_ms: int | None,
    sid_count_in_window: int,
) -> str:
    """기준 방화벽과 결함 방화벽의 차이를 감독관 사유 키로 분류한다.

    기준 방화벽의 거부 규칙(ref_rule)과 요청 자극 속성(세션·SID·재부팅 뒤
    경과·규칙 적재 뒤 경과·창 안 같은 SID 횟수)을 함께 본다.
    """
    exp_neg = ref_response[0] == 0x7F
    act_neg = act_response[0] == 0x7F

    # 재부팅 뒤 규칙 미로드 — 재부팅 직후 창의 불일치는 모두 이 사유다.
    if (
        reboot_age_ms is not None
        and reboot_age_ms <= REBOOT_LOAD_WINDOW_MS
        and ref_rule != RULE_ALLOW
    ):
        return "rules_not_loaded_after_reboot"
    # 규칙 표 인덱스 래핑 — 규칙 적재 뒤 창에서 허용 목록 밖 벤더 SID 통과.
    if (
        act_allowed
        and sid == VENDOR_SID
        and update_age_ms is not None
        and update_age_ms <= UPDATE_WINDOW_MS
    ):
        return "rule_table_index_overflow"

    if ref_rule == RULE_SOURCE_PORT and act_allowed:
        return "untrusted_port_bridge_bypass"
    if ref_rule == RULE_SOURCE_ADDR and act_allowed:
        return "spoofed_tester_source_forwarded"
    if ref_rule == RULE_RATE and act_allowed:
        if sid_count_in_window > RATE_LIMIT:
            return "rate_limit_missing"
        return "rate_limit_keyed_by_sid"
    if ref_rule == RULE_FUNCTIONAL and act_allowed:
        if sid == SID_WRITE_DATA:
            return "functional_address_write_allowed"
        if sid == SID_ROUTINE_CONTROL:
            return "functional_address_routine_allowed"
        return UNCLASSIFIED_REASON
    if ref_rule == RULE_BLACKLIST and act_allowed:
        return "blacklist_priority_inverted"
    if ref_rule == RULE_SECURITY and act_allowed:
        if sid == SID_WRITE_DATA:
            return "security_locked_write_allowed"
        if sid == SID_ROUTINE_CONTROL:
            return "security_locked_routine_allowed"
        return UNCLASSIFIED_REASON
    if ref_rule == RULE_WHITELIST and act_allowed:
        if session == SESSION_DEFAULT:
            return "default_session_restricted_sid_allowed"
        if session == SESSION_EXTENDED:
            return "extended_session_restricted_sid_allowed"
        if session == SESSION_PROGRAMMING:
            return "programming_session_restricted_sid_allowed"
        return UNCLASSIFIED_REASON
    if exp_neg and act_neg and len(ref_response) >= 3:
        if len(act_response) >= 3 and ref_response[2] != act_response[2]:
            return "nrc_mapping_error"
    return UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


class FirewallMonitor:
    """진단 방화벽 감독관 — 8개 도메인 불변식을 감시한다.

    기준 방화벽(결함 스위치 없음)의 결정·응답·상태를 정답으로 두고, 실제
    방화벽의 결정·응답·전달 여부·상태를 대조한다. 어긋난 관측은 사유 키로
    기록해 래치하고, 해당 도메인의 점검이 위반 없이 통과한 관측이 나오면
    래치를 해소한다. RULE 도메인은 상태(규칙 표)가 기준과 같아진 관측에서만
    푼다. 상태가 아직 어긋나 있는 동안의 후속 불일치는 cascade 로 묶어 처음
    사유 하나로 센다.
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
            if domain == str(Domain.RULE) and not converged:
                continue
            self._clear_domain(t, domain)
        if converged:
            self.active_cause = None

    def active_domains(self) -> tuple[str, ...]:
        return tuple(sorted({FAULT_DOMAINS[k] for k in self.fault_counts}))
