"""차량 SW QA #21 — DEM 영구 DTC·에이징 주기 백업·리셋 내구성 모델.

실제 차량·ECU·DEM·NVM 플래시·상용 진단기가 아니라 표준 라이브러리만으로
만든 합성 시뮬레이션이다. UDS(ISO 14229 스타일 합성 규칙)의 ReadDTCInformation
(0x19) 조회 서브펑션과 ClearDiagnosticInformation(0x14) 을 처리하는 가상
DEM(Diagnostic Event Manager) 한 대를 만들고, Permanent DTC 승격·에이징
카운터·이중 뱅크 NVM 백업(CRC-16)·리셋 내구성을 감독한다.

  · 서비스 6종: 0x10 · 0x11 · 0x14 · 0x19 · 0x22 · 0x3E
  · 0x19 서브펑션 7종: 0x01 · 0x02 · 0x04 · 0x06 · 0x09 · 0x0A · 0x15
  · 지원 DTC 5종: P0101 · P0300 · P0420 · P0562 · P0171 (3바이트 0x010100…)
  · 상태 바이트 8비트: testFailed 0x01 · testFailedThisOperationCycle 0x02
    · pendingDTC 0x04 · confirmedDTC 0x08 · testNotCompletedSinceLastClear 0x10
    · testFailedSinceLastClear 0x20 · testNotCompletedThisOperationCycle 0x40
    · permanentDTC 0x80 (합성 비트)
  · 영구 DTC 승격: 확정(confirmedDTC) 상태로 동작 사이클이 끝나면 영구 비트를
    세우고 영구 슬롯(3개)을 배정한다. 슬롯이 가득 차면 기존 영구 DTC 를
    퇴거하지 않고 승격을 보류한다.
  · 에이징: 워밍업 최소 상승 22 °C · 최소 가동 1,800 ms · 최소 주행 800 m 를
    모두 채운 워밍업 사이클에서 그 사이클 시험이 완료·통과된 확정·영구 DTC
    의 에이징 카운터를 1 올린다. 임계 3 에서 해제(heal)하고, 재발하면 0 으로
    되돌린다. 보류(pendingDTC)만 있는 DTC 는 에이징하지 않는다.
  · 이중 뱅크 NVM: 에이징 카운터를 gen·aging·CRC-16 레코드로 두 뱅크에
    번갈아 커밋하고, 부팅 때 CRC 가 맞는 유효 뱅크 중 가장 높은 gen 을
    고른다(손상 뱅크는 건너뛴다).
  · 감독관 도메인 8: PROMOTION · CLEAR · AGING · CYCLE · NVM · RECORD
    · SLOT · READ
  · 감독관 사유 13종 + 미분류 센티널 1종, 합성 결함 코드 EB11~EBFF
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF

BASE_SEED = 20261244
DEFAULT_TRIALS = 200

TICK_MS = 10
REQ_GAP_MS = 80
ANOMALY_LATCH_MS = 300

AGING_THRESHOLD = 3
PERM_SLOTS = 3
WARMUP_MIN_RISE_C = 22
WARMUP_MIN_RUNTIME_MS = 1800
WARMUP_MIN_DISTANCE_M = 800
OCCURRENCE_MAX = 255
NVM_WRITE_BUDGET = 160
NVM_WEAR_MULTIPLIER = 4

#: 11비트 CAN 식별자 스타일 합성 주소.
TESTER_SRC = 0x0E0
ECU_DST = 0x7E0

#: 서비스 식별자.
SID_DIAG_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_CLEAR_DIAGNOSTIC_INFORMATION = 0x14
SID_READ_DTC_INFORMATION = 0x19
SID_READ_DATA_BY_IDENTIFIER = 0x22
SID_TESTER_PRESENT = 0x3E

SID_NAMES: dict[int, str] = {
    SID_DIAG_SESSION_CONTROL: "0x10",
    SID_ECU_RESET: "0x11",
    SID_CLEAR_DIAGNOSTIC_INFORMATION: "0x14",
    SID_READ_DTC_INFORMATION: "0x19",
    SID_READ_DATA_BY_IDENTIFIER: "0x22",
    SID_TESTER_PRESENT: "0x3E",
}

#: 0x19 ReadDTCInformation 서브펑션.
SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK = 0x01
SUB_REPORT_DTC_BY_STATUS_MASK = 0x02
SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER = 0x04
SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER = 0x06
SUB_REPORT_SEVERITY_INFORMATION_OF_DTC = 0x09
SUB_REPORT_SUPPORTED_DTC = 0x0A
SUB_REPORT_DTC_WITH_PERMANENT_STATUS = 0x15

SUB_NAMES: dict[int, str] = {
    SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK: "0x01",
    SUB_REPORT_DTC_BY_STATUS_MASK: "0x02",
    SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER: "0x04",
    SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER: "0x06",
    SUB_REPORT_SEVERITY_INFORMATION_OF_DTC: "0x09",
    SUB_REPORT_SUPPORTED_DTC: "0x0A",
    SUB_REPORT_DTC_WITH_PERMANENT_STATUS: "0x15",
}

#: 세션.
SESSION_DEFAULT = 1
SESSION_EXTENDED = 3
SESSION_NAMES: dict[int, str] = {
    SESSION_DEFAULT: "default",
    SESSION_EXTENDED: "extended",
}

#: DID.
DID_BACKUP_STATUS = 0xF1F2

#: DTC 상태 바이트 비트.
STATUS_TEST_FAILED = 0x01
STATUS_TEST_FAILED_THIS_CYCLE = 0x02
STATUS_PENDING = 0x04
STATUS_CONFIRMED = 0x08
STATUS_NOT_COMPLETED_SINCE_CLEAR = 0x10
STATUS_FAILED_SINCE_CLEAR = 0x20
STATUS_NOT_COMPLETED_THIS_CYCLE = 0x40
STATUS_PERMANENT = 0x80

STATUS_INITIAL = (
    STATUS_NOT_COMPLETED_SINCE_CLEAR | STATUS_NOT_COMPLETED_THIS_CYCLE
)
STATUS_AVAILABILITY_MASK = 0xFF
STATUS_OWNED = STATUS_CONFIRMED | STATUS_PERMANENT

STATUS_BIT_NAMES: dict[int, str] = {
    STATUS_TEST_FAILED: "TF",
    STATUS_TEST_FAILED_THIS_CYCLE: "TFTOC",
    STATUS_PENDING: "PD",
    STATUS_CONFIRMED: "CD",
    STATUS_NOT_COMPLETED_SINCE_CLEAR: "TNCSLC",
    STATUS_FAILED_SINCE_CLEAR: "TFSLC",
    STATUS_NOT_COMPLETED_THIS_CYCLE: "TNCTOC",
    STATUS_PERMANENT: "PERM",
}

#: NRC.
NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_LENGTH = 0x13
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION = 0x7F

NRC_NAMES: dict[int, str] = {
    NRC_SERVICE_NOT_SUPPORTED: "serviceNotSupported",
    NRC_SUBFUNCTION_NOT_SUPPORTED: "subFunctionNotSupported",
    NRC_INCORRECT_LENGTH: "incorrectMessageLength",
    NRC_REQUEST_OUT_OF_RANGE: "requestOutOfRange",
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION: "serviceNotSupportedInSession",
}


# ── DTC 정의 ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DtcDef:
    """지원 DTC 1종 — 3바이트 코드·이름·합성 심각도·기능 단위."""

    dtc: int
    name: str
    severity: int
    functional_unit: int


DTC_P0101 = 0x010100
DTC_P0300 = 0x030000
DTC_P0420 = 0x042000
DTC_P0562 = 0x056200
DTC_P0171 = 0x017100

DTC_ORDER: tuple[int, ...] = (
    DTC_P0101,
    DTC_P0300,
    DTC_P0420,
    DTC_P0562,
    DTC_P0171,
)

DTC_DEFS: dict[int, DtcDef] = {
    DTC_P0101: DtcDef(DTC_P0101, "P0101", 0x20, 0x1A),
    DTC_P0300: DtcDef(DTC_P0300, "P0300", 0x40, 0x1B),
    DTC_P0420: DtcDef(DTC_P0420, "P0420", 0x20, 0x21),
    DTC_P0562: DtcDef(DTC_P0562, "P0562", 0x20, 0x28),
    DTC_P0171: DtcDef(DTC_P0171, "P0171", 0x20, 0x1A),
}

DTC_NAMES: dict[int, str] = {d.dtc: d.name for d in DTC_DEFS.values()}


def dtc_name(dtc: int) -> str:
    """DTC 번호를 이름(P0101…)으로."""
    return DTC_NAMES.get(dtc, f"0x{dtc:06X}")


def dtc_bytes(dtc: int) -> bytes:
    """DTC 24비트 코드를 3바이트 빅엔디언으로."""
    return bytes(((dtc >> 16) & 0xFF, (dtc >> 8) & 0xFF, dtc & 0xFF))


def status_bits_text(status: int) -> str:
    """상태 바이트를 켜진 비트 이름 목록으로."""
    names = [name for bit, name in STATUS_BIT_NAMES.items() if status & bit]
    return "|".join(names) if names else "-"


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    PROMOTION = "PROMOTION"
    CLEAR = "CLEAR"
    AGING = "AGING"
    CYCLE = "CYCLE"
    NVM = "NVM"
    RECORD = "RECORD"
    SLOT = "SLOT"
    READ = "READ"


DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)

#: 미분류 응답 불일치 센티널 — 정상 운용에서는 0건이어야 한다.
UNCLASSIFIED_REASON = "unclassified_mismatch"

#: 감독관 사유 13종(시나리오 1:1) + 센티널.
FAULT_REASONS: tuple[str, ...] = (
    "clear_removes_permanent_dtc",
    "warmup_insufficient_clears_permanent",
    "warmup_counter_double_increment",
    "nvm_commit_lost_on_reset",
    "backup_crc_recovery_failed",
    "aging_backup_stale_restored",
    "confirmed_permanent_promotion_missing",
    "pending_early_aging",
    "snapshot_status_bit_mismatch",
    "aging_not_reset_on_recurrence",
    "permanent_slot_eviction",
    "permanent_lost_after_reset",
    "permanent_read_list_missing",
)


class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리) — 승격 EB1x · 소거·에이징·주기 EB2x
    · NVM EB3x · 레코드·슬롯·조회 EB4x · 미분류 EBFF."""

    CLEAR_REMOVES_PERMANENT_DTC = 0xEB11
    WARMUP_INSUFFICIENT_CLEARS_PERMANENT = 0xEB12
    WARMUP_COUNTER_DOUBLE_INCREMENT = 0xEB13
    NVM_COMMIT_LOST_ON_RESET = 0xEB14
    BACKUP_CRC_RECOVERY_FAILED = 0xEB15
    AGING_BACKUP_STALE_RESTORED = 0xEB16
    CONFIRMED_PERMANENT_PROMOTION_MISSING = 0xEB17
    PENDING_EARLY_AGING = 0xEB18
    SNAPSHOT_STATUS_BIT_MISMATCH = 0xEB19
    AGING_NOT_RESET_ON_RECURRENCE = 0xEB1A
    PERMANENT_SLOT_EVICTION = 0xEB1B
    PERMANENT_LOST_AFTER_RESET = 0xEB1C
    PERMANENT_READ_LIST_MISSING = 0xEB1D
    UNCLASSIFIED_MISMATCH = 0xEBFF


FAULT_CODES: dict[str, int] = {
    "clear_removes_permanent_dtc": int(
        FaultCode.CLEAR_REMOVES_PERMANENT_DTC
    ),
    "warmup_insufficient_clears_permanent": int(
        FaultCode.WARMUP_INSUFFICIENT_CLEARS_PERMANENT
    ),
    "warmup_counter_double_increment": int(
        FaultCode.WARMUP_COUNTER_DOUBLE_INCREMENT
    ),
    "nvm_commit_lost_on_reset": int(FaultCode.NVM_COMMIT_LOST_ON_RESET),
    "backup_crc_recovery_failed": int(FaultCode.BACKUP_CRC_RECOVERY_FAILED),
    "aging_backup_stale_restored": int(FaultCode.AGING_BACKUP_STALE_RESTORED),
    "confirmed_permanent_promotion_missing": int(
        FaultCode.CONFIRMED_PERMANENT_PROMOTION_MISSING
    ),
    "pending_early_aging": int(FaultCode.PENDING_EARLY_AGING),
    "snapshot_status_bit_mismatch": int(
        FaultCode.SNAPSHOT_STATUS_BIT_MISMATCH
    ),
    "aging_not_reset_on_recurrence": int(
        FaultCode.AGING_NOT_RESET_ON_RECURRENCE
    ),
    "permanent_slot_eviction": int(FaultCode.PERMANENT_SLOT_EVICTION),
    "permanent_lost_after_reset": int(FaultCode.PERMANENT_LOST_AFTER_RESET),
    "permanent_read_list_missing": int(
        FaultCode.PERMANENT_READ_LIST_MISSING
    ),
    UNCLASSIFIED_REASON: int(FaultCode.UNCLASSIFIED_MISMATCH),
}

FAULT_DOMAINS: dict[str, str] = {
    "clear_removes_permanent_dtc": str(Domain.CLEAR),
    "warmup_insufficient_clears_permanent": str(Domain.CYCLE),
    "warmup_counter_double_increment": str(Domain.CYCLE),
    "nvm_commit_lost_on_reset": str(Domain.NVM),
    "backup_crc_recovery_failed": str(Domain.NVM),
    "aging_backup_stale_restored": str(Domain.NVM),
    "confirmed_permanent_promotion_missing": str(Domain.PROMOTION),
    "pending_early_aging": str(Domain.AGING),
    "snapshot_status_bit_mismatch": str(Domain.RECORD),
    "aging_not_reset_on_recurrence": str(Domain.AGING),
    "permanent_slot_eviction": str(Domain.SLOT),
    "permanent_lost_after_reset": str(Domain.NVM),
    "permanent_read_list_missing": str(Domain.READ),
}

FAULT_LABELS: dict[str, str] = {
    "clear_removes_permanent_dtc": "0x14 소거가 영구 DTC 를 삭제",
    "warmup_insufficient_clears_permanent": (
        "워밍업 조건 미달 사이클을 에이징으로 계산"
    ),
    "warmup_counter_double_increment": "한 워밍업 사이클에 에이징 2회 증가",
    "nvm_commit_lost_on_reset": "NVM 커밋 전 리셋으로 에이징 유실",
    "backup_crc_recovery_failed": "CRC 손상 뱅크를 걸러내지 못함",
    "aging_backup_stale_restored": "부팅 때 가장 오래된 뱅크 선택",
    "confirmed_permanent_promotion_missing": (
        "확정 DTC 의 영구 승격 누락"
    ),
    "pending_early_aging": "보류 DTC 의 조기 에이징 시작",
    "snapshot_status_bit_mismatch": (
        "스냅샷·확장 데이터 상태 바이트에서 영구 비트 누락"
    ),
    "aging_not_reset_on_recurrence": "재발 때 에이징 카운터 미초기화",
    "permanent_slot_eviction": "영구 슬롯 포화 시 가장 오래된 DTC 퇴거",
    "permanent_lost_after_reset": "영구 비트를 NVM 에 커밋하지 않음",
    "permanent_read_list_missing": "0x19 0x15 영구 목록에서 첫 항목 누락",
}

#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "clear_clears_permanent",
    "warmup_ignores_qualification",
    "warm_double_increment",
    "deferred_commit_no_nvm",
    "boot_ignores_crc",
    "boot_picks_oldest_bank",
    "promotion_skipped",
    "pending_aging",
    "ext_status_drops_permanent",
    "fail_keeps_aging",
    "slot_evict_oldest",
    "reset_drops_permanent",
    "perm_list_omits_first",
    "nvm_wear_x4",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


# ── 결정론 PRNG · CRC ───────────────────────────────────────────────────────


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


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE(다항식 0x1021 · 초기값 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def bank_crc(dtc: int, gen: int, aging: int) -> int:
    """NVM 뱅크 레코드(dtc 3B + gen 1B + aging 1B)의 CRC-16."""
    payload = dtc_bytes(dtc) + bytes((gen & 0xFF, aging & 0xFF))
    return crc16(payload)


def snapshot_for(trial_seed: int, dtc: int) -> bytes:
    """첫 고장 스냅샷 5바이트 — 냉각수 · RPM(2B) · 속도 · 부하."""
    x = SplitMix64(trial_seed ^ (dtc * 0x9E37) ^ 0x51).next_u64()
    coolant = 86 + (x % 8)
    rpm = 2200 + ((x >> 8) % 900)
    speed = 38 + ((x >> 20) % 24)
    load = 32 + ((x >> 28) % 30)
    return bytes(
        (
            coolant & 0xFF,
            (rpm >> 8) & 0xFF,
            rpm & 0xFF,
            speed & 0xFF,
            load & 0xFF,
        )
    )


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def req_session(sub: int = SESSION_EXTENDED) -> bytes:
    return bytes((SID_DIAG_SESSION_CONTROL, sub))


def req_reset(sub: int = 0x01) -> bytes:
    return bytes((SID_ECU_RESET, sub))


def req_clear(group: int = 0xFFFFFF) -> bytes:
    return bytes((SID_CLEAR_DIAGNOSTIC_INFORMATION,)) + group.to_bytes(
        3, "big"
    )


def req_tester_present(sub: int = 0x00) -> bytes:
    return bytes((SID_TESTER_PRESENT, sub))


def req_read_did(did: int = DID_BACKUP_STATUS) -> bytes:
    return bytes((SID_READ_DATA_BY_IDENTIFIER,)) + did.to_bytes(2, "big")


def req_read_count(mask: int) -> bytes:
    return bytes(
        (SID_READ_DTC_INFORMATION, SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
         mask)
    )


def req_read_mask(mask: int) -> bytes:
    return bytes(
        (SID_READ_DTC_INFORMATION, SUB_REPORT_DTC_BY_STATUS_MASK, mask)
    )


def req_read_supported() -> bytes:
    return bytes(
        (SID_READ_DTC_INFORMATION, SUB_REPORT_SUPPORTED_DTC)
    )


def req_read_permanent() -> bytes:
    return bytes(
        (SID_READ_DTC_INFORMATION, SUB_REPORT_DTC_WITH_PERMANENT_STATUS)
    )


def req_read_severity(dtc: int) -> bytes:
    return bytes(
        (SID_READ_DTC_INFORMATION, SUB_REPORT_SEVERITY_INFORMATION_OF_DTC)
    ) + dtc_bytes(dtc)


def req_read_ext(dtc: int, record: int = 0x01) -> bytes:
    return bytes(
        (
            SID_READ_DTC_INFORMATION,
            SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER,
        )
    ) + dtc_bytes(dtc) + bytes((record,))


def req_read_snapshot(dtc: int, record: int = 0x01) -> bytes:
    return bytes(
        (
            SID_READ_DTC_INFORMATION,
            SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER,
        )
    ) + dtc_bytes(dtc) + bytes((record,))


def negative_response(sid: int, nrc: int) -> bytes:
    """부정 응답 3바이트(7F <SID> <NRC>)."""
    return bytes((0x7F, sid & 0xFF, nrc & 0xFF))


# ── 이벤트·스케줄 자료형 ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class WarmStats:
    """워밍업 사이클 자극 — 합성 측정값."""

    cycle: int
    coolant_start_c: int
    coolant_rise_c: int
    runtime_ms: int
    distance_m: int

    @property
    def qualified(self) -> bool:
        return (
            self.coolant_rise_c >= WARMUP_MIN_RISE_C
            and self.runtime_ms >= WARMUP_MIN_RUNTIME_MS
            and self.distance_m >= WARMUP_MIN_DISTANCE_M
        )

    @property
    def failed(self) -> tuple[str, ...]:
        out: list[str] = []
        if self.coolant_rise_c < WARMUP_MIN_RISE_C:
            out.append("rise")
        if self.runtime_ms < WARMUP_MIN_RUNTIME_MS:
            out.append("runtime")
        if self.distance_m < WARMUP_MIN_DISTANCE_M:
            out.append("distance")
        return tuple(out)

    def label(self) -> str:
        return (
            f"warm(c{self.cycle} rise={self.coolant_rise_c} "
            f"runtime={self.runtime_ms} dist={self.distance_m} "
            f"{'OK' if self.qualified else 'NG'})"
        )


@dataclass(frozen=True)
class Event:
    """스케줄 1스텝 — 요청(바이트) 또는 환경 자극."""

    t: int
    kind: str
    name: str = ""
    dtc: int | None = None
    result: str | None = None
    warm: WarmStats | None = None
    data: bytes = b""


# ── NVM 뱅크·레코드·뷰 ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class Bank:
    """NVM 이중 뱅크 1개 — 세대·에이징·CRC-16."""

    gen: int
    aging: int
    crc: int

    def valid(self, dtc: int) -> bool:
        return self.crc == bank_crc(dtc, self.gen, self.aging)


def initial_banks(dtc: int) -> list[Bank]:
    """초기 뱅크 2개(둘 다 gen 0 · aging 0 · 유효 CRC)."""
    return [
        Bank(0, 0, bank_crc(dtc, 0, 0)),
        Bank(0, 0, bank_crc(dtc, 0, 0)),
    ]


@dataclass
class DtcRecord:
    """DTC 1종의 RAM 레코드."""

    dtc: int
    status: int = STATUS_INITIAL
    occurrence: int = 0
    aging: int = 0
    warm_cycles: int = 0
    snapshot: bytes | None = None
    failed_this_cycle: bool = False


@dataclass
class NvmImage:
    """NVM 이미지 — 상태·발생 횟수·스냅샷·뱅크·영구 순서."""

    status: dict[int, int] = field(default_factory=dict)
    occurrence: dict[int, int] = field(default_factory=dict)
    warm_cycles: dict[int, int] = field(default_factory=dict)
    snapshot: dict[int, bytes | None] = field(default_factory=dict)
    banks: dict[int, list[Bank]] = field(default_factory=dict)
    perm_order: list[int] = field(default_factory=list)

    def copy(self) -> NvmImage:
        return NvmImage(
            status=dict(self.status),
            occurrence=dict(self.occurrence),
            warm_cycles=dict(self.warm_cycles),
            snapshot=dict(self.snapshot),
            banks={k: list(v) for k, v in self.banks.items()},
            perm_order=list(self.perm_order),
        )


@dataclass(frozen=True)
class EcuView:
    """감독관이 대조하는 ECU 상태 스냅샷."""

    status: tuple[int, ...]
    occurrence: tuple[int, ...]
    aging: tuple[int, ...]
    warm_cycles: tuple[int, ...]
    snapshot: tuple[bytes | None, ...]
    perm_order: tuple[int, ...]
    banks: tuple[tuple[Bank, ...], ...]

    def observable(self) -> tuple[object, ...]:
        return (
            self.status,
            self.occurrence,
            self.aging,
            self.warm_cycles,
            self.snapshot,
            self.perm_order,
        )

    def state_key(self) -> tuple[object, ...]:
        return self.observable() + (self.banks,)

    def status_of(self, dtc: int) -> int:
        return self.status[DTC_ORDER.index(dtc)]

    def aging_of(self, dtc: int) -> int:
        return self.aging[DTC_ORDER.index(dtc)]

    def banks_of(self, dtc: int) -> tuple[Bank, ...]:
        return self.banks[DTC_ORDER.index(dtc)]


# ── 합성 DEM ECU ─────────────────────────────────────────────────────────────


class DemEcu:
    """합성 DEM ECU — 영구 DTC 승격·에이징·이중 뱅크 NVM·리셋 내구성."""

    def __init__(self, seed: int, faults: frozenset[str] = EMPTY_FAULTS) -> None:
        self.seed = seed
        self.faults = faults
        self.session = SESSION_DEFAULT
        self.cycle = 0
        self.cycle_qualified = False
        self.perm_order: list[int] = []
        self.records: dict[int, DtcRecord] = {
            d: DtcRecord(d) for d in DTC_ORDER
        }
        self.nvm = NvmImage(
            status={d: STATUS_INITIAL for d in DTC_ORDER},
            occurrence={d: 0 for d in DTC_ORDER},
            warm_cycles={d: 0 for d in DTC_ORDER},
            snapshot={d: None for d in DTC_ORDER},
            banks={d: initial_banks(d) for d in DTC_ORDER},
            perm_order=[],
        )
        self.commits = 0
        self.wear = 0
        self.resets = 0
        self.clears = 0
        self.heals = 0
        self.promotions = 0
        self.evictions = 0
        self.deferred_promotions = 0
        self.fail_events = 0
        self.pass_events = 0
        self.warm_events = 0
        self.qualified_warm_events = 0
        self.requests = 0
        self.negatives = 0
        self.corruptions = 0

    # ── 상태 커밋 ──

    def _charge_wear(self) -> None:
        self.commits += 1
        mult = (
            NVM_WEAR_MULTIPLIER if "nvm_wear_x4" in self.faults else 1
        )
        self.wear += mult

    def _commit_status(self, dtc: int) -> None:
        rec = self.records[dtc]
        self.nvm.status[dtc] = rec.status
        self.nvm.occurrence[dtc] = rec.occurrence
        self.nvm.warm_cycles[dtc] = rec.warm_cycles
        self.nvm.snapshot[dtc] = rec.snapshot
        self.nvm.perm_order = list(self.perm_order)
        self._charge_wear()

    def _commit_bank(self, dtc: int, aging: int) -> None:
        banks = self.nvm.banks[dtc]
        valid = [
            (idx, b) for idx, b in enumerate(banks) if b.valid(dtc)
        ]
        if valid:
            active_idx, active = max(valid, key=lambda p: p[1].gen)
            max_gen = active.gen
        else:
            active_idx = min(
                range(len(banks)), key=lambda i: banks[i].gen
            )
            max_gen = max(b.gen for b in banks)
        target = 1 - active_idx
        gen = (max_gen + 1) & 0xFF
        aging8 = aging & 0xFF
        banks[target] = Bank(gen, aging8, bank_crc(dtc, gen, aging8))
        self._charge_wear()

    # ── 레코드 초기화·수렴 ──

    def _reset_record(self, dtc: int) -> None:
        rec = self.records[dtc]
        rec.status = STATUS_INITIAL
        rec.occurrence = 0
        rec.aging = 0
        rec.warm_cycles = 0
        rec.snapshot = None
        rec.failed_this_cycle = False
        if dtc in self.perm_order:
            self.perm_order.remove(dtc)
        self._commit_status(dtc)
        self._commit_bank(dtc, 0)

    def copy_from(self, other: DemEcu) -> None:
        """수렴용 상태 복사(결함 창이 닫힌 뒤 첫 재기동에서만 호출)."""
        self.session = other.session
        self.cycle = other.cycle
        self.cycle_qualified = other.cycle_qualified
        self.perm_order = list(other.perm_order)
        self.records = {
            d: DtcRecord(
                dtc=r.dtc,
                status=r.status,
                occurrence=r.occurrence,
                aging=r.aging,
                warm_cycles=r.warm_cycles,
                snapshot=r.snapshot,
                failed_this_cycle=r.failed_this_cycle,
            )
            for d, r in other.records.items()
        }
        self.nvm = other.nvm.copy()

    def view(self) -> EcuView:
        return EcuView(
            status=tuple(self.records[d].status for d in DTC_ORDER),
            occurrence=tuple(self.records[d].occurrence for d in DTC_ORDER),
            aging=tuple(self.records[d].aging for d in DTC_ORDER),
            warm_cycles=tuple(self.records[d].warm_cycles for d in DTC_ORDER),
            snapshot=tuple(self.records[d].snapshot for d in DTC_ORDER),
            perm_order=tuple(self.perm_order),
            banks=tuple(
                tuple(self.nvm.banks[d]) for d in DTC_ORDER
            ),
        )

    # ── 이벤트 처리 ──

    def handle(self, ev: Event) -> bytes | None:
        """이벤트 1건 처리 — 요청이면 응답 바이트, 자극이면 None."""
        if ev.kind == "power_on":
            self._on_power_on()
            return None
        if ev.kind == "power_off":
            self._on_power_off()
            return None
        if ev.kind == "monitor":
            self._on_monitor(ev.dtc or 0, ev.result or "")
            return None
        if ev.kind == "warm":
            self._on_warm(ev.warm or WarmStats(0, 20, 0, 0, 0))
            return None
        if ev.kind == "nvm_corrupt":
            self._on_nvm_corrupt(ev.dtc or 0)
            return None
        if ev.kind == "request":
            return self._on_request(ev.data)
        return None

    def _on_power_on(self) -> None:
        self.cycle += 1
        self.cycle_qualified = False
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            rec.status = (
                rec.status
                & ~(STATUS_TEST_FAILED | STATUS_TEST_FAILED_THIS_CYCLE)
            ) | STATUS_NOT_COMPLETED_THIS_CYCLE
            rec.failed_this_cycle = False

    def _on_power_off(self) -> None:
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            if not rec.failed_this_cycle:
                owned = rec.status & STATUS_OWNED
                if not owned and (rec.status & STATUS_PENDING):
                    if "pending_aging" in self.faults and rec.aging > 0:
                        pass
                    else:
                        rec.status &= ~STATUS_PENDING
                        self._commit_status(dtc)
            if (rec.status & STATUS_CONFIRMED) and not (
                rec.status & STATUS_PERMANENT
            ):
                self._promote(dtc)
        self.cycle_qualified = False

    def _promote(self, dtc: int) -> None:
        rec = self.records[dtc]
        if (
            "slot_evict_oldest" in self.faults
            and len(self.perm_order) >= PERM_SLOTS
        ):
            victim = self.perm_order.pop(0)
            vrec = self.records[victim]
            vrec.status &= ~STATUS_PERMANENT
            self._commit_status(victim)
            self.evictions += 1
        if len(self.perm_order) >= PERM_SLOTS:
            self.deferred_promotions += 1
            return
        self.promotions += 1
        if "promotion_skipped" in self.faults:
            return
        rec.status |= STATUS_PERMANENT
        self.perm_order.append(dtc)
        if "reset_drops_permanent" in self.faults:
            # 결함: 영구 비트를 NVM 에 커밋하지 않는다(리셋 뒤 유실).
            return
        self._commit_status(dtc)

    def _on_monitor(self, dtc: int, result: str) -> None:
        rec = self.records[dtc]
        if result == "fail":
            pending_before = bool(rec.status & STATUS_PENDING)
            rec.status &= ~(
                STATUS_NOT_COMPLETED_SINCE_CLEAR
                | STATUS_NOT_COMPLETED_THIS_CYCLE
            )
            rec.status |= (
                STATUS_TEST_FAILED
                | STATUS_TEST_FAILED_THIS_CYCLE
                | STATUS_FAILED_SINCE_CLEAR
                | STATUS_PENDING
            )
            if pending_before:
                rec.status |= STATUS_CONFIRMED
            rec.failed_this_cycle = True
            rec.occurrence = min(OCCURRENCE_MAX, rec.occurrence + 1)
            if rec.snapshot is None:
                rec.snapshot = snapshot_for(self.seed, dtc)
            if "fail_keeps_aging" not in self.faults:
                rec.aging = 0
                self._commit_bank(dtc, 0)
            self._commit_status(dtc)
            self.fail_events += 1
        elif result == "pass":
            rec.status &= ~(
                STATUS_TEST_FAILED
                | STATUS_TEST_FAILED_THIS_CYCLE
                | STATUS_NOT_COMPLETED_SINCE_CLEAR
                | STATUS_NOT_COMPLETED_THIS_CYCLE
            )
            self._commit_status(dtc)
            self.pass_events += 1

    def _eligible(self, rec: DtcRecord) -> bool:
        """에이징 자격 — 확정·영구 DTC 가 이번 사이클 시험을 통과해 완료한 상태."""
        if not (rec.status & STATUS_OWNED):
            return False
        if rec.failed_this_cycle:
            return False
        if rec.status & STATUS_TEST_FAILED:
            return False
        return not (rec.status & STATUS_NOT_COMPLETED_THIS_CYCLE)

    def _on_warm(self, stats: WarmStats) -> None:
        self.warm_events += 1
        qualified = stats.qualified
        if qualified:
            self.qualified_warm_events += 1
            self.cycle_qualified = True
        effective = qualified or (
            "warmup_ignores_qualification" in self.faults
        )
        if not effective:
            return
        inc_base = 2 if "warm_double_increment" in self.faults else 1
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            if not self._eligible(rec):
                continue
            rec.aging = min(255, rec.aging + inc_base)
            rec.warm_cycles = min(255, rec.warm_cycles + 1)
            if rec.aging >= AGING_THRESHOLD:
                self.heals += 1
                self._reset_record(dtc)
            elif "deferred_commit_no_nvm" not in self.faults:
                self._commit_bank(dtc, rec.aging)
                self._commit_status(dtc)
        if "pending_aging" in self.faults:
            self._age_pending()

    def _age_pending(self) -> None:
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            if rec.status & STATUS_OWNED:
                continue
            if not (rec.status & STATUS_PENDING):
                continue
            if rec.failed_this_cycle:
                continue
            rec.aging = min(255, rec.aging + 1)
            rec.warm_cycles = min(255, rec.warm_cycles + 1)
            if rec.aging >= AGING_THRESHOLD:
                self.heals += 1
                self._reset_record(dtc)
            else:
                self._commit_bank(dtc, rec.aging)
                self._commit_status(dtc)

    def _on_nvm_corrupt(self, dtc: int) -> None:
        """합성 NVM 손상 자극 — 두 ECU 의 최고 세대 뱅크 에이징 바이트 반전."""
        banks = self.nvm.banks[dtc]
        idx = max(range(len(banks)), key=lambda i: banks[i].gen)
        b = banks[idx]
        flipped = (b.aging ^ 0x5A) & 0xFF
        banks[idx] = Bank(b.gen, flipped, b.crc)
        self.corruptions += 1

    def _reload_from_nvm(self) -> None:
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            rec.status = self.nvm.status[dtc]
            rec.occurrence = self.nvm.occurrence[dtc]
            rec.warm_cycles = self.nvm.warm_cycles[dtc]
            rec.snapshot = self.nvm.snapshot[dtc]
            rec.failed_this_cycle = False
            banks = self.nvm.banks[dtc]
            valid = [b for b in banks if b.valid(dtc)]
            chosen: Bank | None
            if "boot_ignores_crc" in self.faults:
                chosen = max(banks, key=lambda b: b.gen)
            elif "boot_picks_oldest_bank" in self.faults:
                chosen = min(valid, key=lambda b: b.gen) if valid else None
            else:
                chosen = max(valid, key=lambda b: b.gen) if valid else None
            rec.aging = chosen.aging if chosen is not None else 0
        self.perm_order = list(self.nvm.perm_order)
        self.cycle_qualified = False

    def _clear(self) -> None:
        self.clears += 1
        if "clear_clears_permanent" in self.faults:
            for dtc in DTC_ORDER:
                self._reset_record(dtc)
            self.perm_order.clear()
            return
        for dtc in DTC_ORDER:
            rec = self.records[dtc]
            if rec.status & STATUS_PERMANENT:
                rec.status = STATUS_PERMANENT
                rec.occurrence = 0
                rec.snapshot = None
                self._commit_status(dtc)
            else:
                self._reset_record(dtc)

    # ── 요청 처리 ──

    def _on_request(self, raw: bytes) -> bytes:
        self.requests += 1
        if not raw:
            self.negatives += 1
            return b""
        sid = raw[0]
        if sid == SID_DIAG_SESSION_CONTROL:
            if len(raw) != 2:
                return self._neg(sid, NRC_INCORRECT_LENGTH)
            sub = raw[1] & 0x7F
            if sub not in (SESSION_DEFAULT, SESSION_EXTENDED):
                return self._neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED)
            self.session = sub
            return bytes((0x50, sub))
        if sid == SID_ECU_RESET:
            if len(raw) != 2:
                return self._neg(sid, NRC_INCORRECT_LENGTH)
            sub = raw[1] & 0x7F
            if sub != 0x01:
                return self._neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED)
            self._reload_from_nvm()
            self.resets += 1
            return bytes((0x51, 0x01))
        if sid == SID_CLEAR_DIAGNOSTIC_INFORMATION:
            if len(raw) != 4:
                return self._neg(sid, NRC_INCORRECT_LENGTH)
            group = int.from_bytes(raw[1:4], "big")
            if group != 0xFFFFFF:
                return self._neg(sid, NRC_REQUEST_OUT_OF_RANGE)
            self._clear()
            return b"\x54"
        if sid == SID_TESTER_PRESENT:
            if len(raw) != 2:
                return self._neg(sid, NRC_INCORRECT_LENGTH)
            sub = raw[1] & 0x7F
            if sub != 0x00:
                return self._neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED)
            return bytes((0x7E, 0x00))
        if sid == SID_READ_DATA_BY_IDENTIFIER:
            if len(raw) != 3:
                return self._neg(sid, NRC_INCORRECT_LENGTH)
            did = int.from_bytes(raw[1:3], "big")
            if did != DID_BACKUP_STATUS:
                return self._neg(sid, NRC_REQUEST_OUT_OF_RANGE)
            return self._resp_backup_status()
        if sid == SID_READ_DTC_INFORMATION:
            return self._on_read_dtc(raw)
        return self._neg(sid, NRC_SERVICE_NOT_SUPPORTED)

    def _neg(self, sid: int, nrc: int) -> bytes:
        self.negatives += 1
        return negative_response(sid, nrc)

    def _on_read_dtc(self, raw: bytes) -> bytes:
        if len(raw) < 2:
            return self._neg(SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH)
        sub = raw[1] & 0x7F
        if sub in (
            SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
            SUB_REPORT_DTC_BY_STATUS_MASK,
        ):
            if len(raw) != 3:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH
                )
            return self._resp_by_mask(sub, raw[2])
        if sub in (
            SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER,
            SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER,
        ):
            if len(raw) != 6:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH
                )
            dtc = int.from_bytes(raw[2:5], "big")
            record = raw[5]
            if dtc not in DTC_DEFS or record != 0x01:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_REQUEST_OUT_OF_RANGE
                )
            if sub == SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER:
                return self._resp_snapshot(dtc)
            return self._resp_ext(dtc)
        if sub == SUB_REPORT_SEVERITY_INFORMATION_OF_DTC:
            if len(raw) != 5:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH
                )
            dtc = int.from_bytes(raw[2:5], "big")
            if dtc not in DTC_DEFS:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_REQUEST_OUT_OF_RANGE
                )
            return self._resp_severity(dtc)
        if sub == SUB_REPORT_SUPPORTED_DTC:
            if len(raw) != 2:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH
                )
            return self._resp_supported()
        if sub == SUB_REPORT_DTC_WITH_PERMANENT_STATUS:
            if len(raw) != 2:
                return self._neg(
                    SID_READ_DTC_INFORMATION, NRC_INCORRECT_LENGTH
                )
            return self._resp_permanent()
        return self._neg(
            SID_READ_DTC_INFORMATION, NRC_SUBFUNCTION_NOT_SUPPORTED
        )

    # ── 응답 생성 ──

    def _resp_by_mask(self, sub: int, mask: int) -> bytes:
        hits = [
            d for d in DTC_ORDER if self.records[d].status & mask
        ]
        if sub == SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK:
            count = len(hits)
            return bytes(
                (
                    0x59,
                    sub,
                    STATUS_AVAILABILITY_MASK,
                    (count >> 8) & 0xFF,
                    count & 0xFF,
                )
            )
        out = bytearray((0x59, sub, STATUS_AVAILABILITY_MASK))
        for d in hits:
            out += dtc_bytes(d) + bytes((self.records[d].status,))
        return bytes(out)

    def _resp_visible_status(self, dtc: int) -> int:
        status = self.records[dtc].status
        if "ext_status_drops_permanent" in self.faults:
            status &= ~STATUS_PERMANENT
        return status

    def _resp_snapshot(self, dtc: int) -> bytes:
        rec = self.records[dtc]
        if rec.snapshot is None:
            return self._neg(
                SID_READ_DTC_INFORMATION, NRC_REQUEST_OUT_OF_RANGE
            )
        return (
            bytes((0x59, SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER))
            + dtc_bytes(dtc)
            + bytes((self._resp_visible_status(dtc), 0x01))
            + rec.snapshot
        )

    def _active_gen(self, dtc: int) -> int:
        banks = self.nvm.banks[dtc]
        valid = [b for b in banks if b.valid(dtc)]
        return max((b.gen for b in valid), default=0) & 0xFF

    def _resp_ext(self, dtc: int) -> bytes:
        rec = self.records[dtc]
        return (
            bytes((0x59, SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER))
            + dtc_bytes(dtc)
            + bytes(
                (
                    self._resp_visible_status(dtc),
                    0x01,
                    rec.occurrence,
                    rec.aging,
                    rec.warm_cycles,
                    self._active_gen(dtc),
                )
            )
        )

    def _resp_severity(self, dtc: int) -> bytes:
        spec = DTC_DEFS[dtc]
        return (
            bytes((0x59, SUB_REPORT_SEVERITY_INFORMATION_OF_DTC))
            + bytes((spec.severity, spec.functional_unit))
            + dtc_bytes(dtc)
            + bytes((self.records[dtc].status,))
        )

    def _resp_supported(self) -> bytes:
        out = bytearray(
            (0x59, SUB_REPORT_SUPPORTED_DTC, STATUS_AVAILABILITY_MASK)
        )
        for dtc in DTC_ORDER:
            out += dtc_bytes(dtc) + bytes((self.records[dtc].status,))
        return bytes(out)

    def _resp_permanent(self) -> bytes:
        order = list(self.perm_order)
        if "perm_list_omits_first" in self.faults and order:
            order = order[1:]
        out = bytearray(
            (
                0x59,
                SUB_REPORT_DTC_WITH_PERMANENT_STATUS,
                STATUS_AVAILABILITY_MASK,
            )
        )
        for dtc in order:
            out += dtc_bytes(dtc) + bytes((self.records[dtc].status,))
        return bytes(out)

    def _resp_backup_status(self) -> bytes:
        perm_count = len(self.perm_order)
        free = max(0, PERM_SLOTS - perm_count)
        gen_max = max(self._active_gen(d) for d in DTC_ORDER)
        aging_sum = sum(self.records[d].aging for d in self.perm_order)
        return bytes(
            (
                0x62,
                (DID_BACKUP_STATUS >> 8) & 0xFF,
                DID_BACKUP_STATUS & 0xFF,
                perm_count & 0xFF,
                free & 0xFF,
                gen_max & 0xFF,
                aging_sum & 0xFF,
            )
        )


# ── 감독관 — 불일치 분류 ─────────────────────────────────────────────────────


def _max_valid_gen(dtc: int, banks: Sequence[Bank]) -> int:
    valid = [b.gen for b in banks if b.valid(dtc)]
    return max(valid) if valid else 0


def classify_mismatch(
    ctx: str,
    ref: EcuView,
    flt: EcuView,
    ref_resp: bytes,
    flt_resp: bytes,
    *,
    last_state_event: str,
    last_warm_qualified: bool,
) -> list[str]:
    """기준 ECU 와 결함 ECU 의 첫 불일치를 사유 키로 분류한다."""
    state_equal = ref.observable() == flt.observable()
    resp_diff = ref_resp != flt_resp
    if state_equal and not resp_diff:
        return []
    if state_equal:
        if ctx == "read_permanent":
            return ["permanent_read_list_missing"]
        if ctx in ("read_ext", "read_snapshot"):
            status_diff = (
                len(ref_resp) > 5
                and len(flt_resp) > 5
                and ref_resp[5] != flt_resp[5]
            )
            if status_diff:
                return ["snapshot_status_bit_mismatch"]
            gen_diff = (
                ctx == "read_ext"
                and len(ref_resp) > 10
                and len(flt_resp) > 10
                and ref_resp[10] != flt_resp[10]
                and ref_resp[:10] == flt_resp[:10]
            )
            if gen_diff:
                return ["nvm_commit_lost_on_reset"]
            return [UNCLASSIFIED_REASON]
        return [UNCLASSIFIED_REASON]

    perm_ref = set(ref.perm_order)
    perm_flt = set(flt.perm_order)

    if last_state_event == "clear" and (perm_ref - perm_flt):
        return ["clear_removes_permanent_dtc"]

    if last_state_event == "reset":
        if perm_ref - perm_flt:
            return ["permanent_lost_after_reset"]
        for idx, dtc in enumerate(DTC_ORDER):
            if ref.aging[idx] != flt.aging[idx]:
                return [_classify_reset_aging(dtc, ref, flt, idx)]
        return [UNCLASSIFIED_REASON]

    if last_state_event == "fail":
        for idx in range(len(DTC_ORDER)):
            if ref.aging[idx] != flt.aging[idx]:
                return ["aging_not_reset_on_recurrence"]
        return [UNCLASSIFIED_REASON]

    if last_state_event == "promote":
        if perm_flt - perm_ref:
            if perm_ref - perm_flt:
                return ["permanent_slot_eviction"]
            return [UNCLASSIFIED_REASON]
        if perm_ref - perm_flt:
            return ["confirmed_permanent_promotion_missing"]
        return [UNCLASSIFIED_REASON]

    if last_state_event == "warm":
        for idx in range(len(DTC_ORDER)):
            ref_owned = bool(ref.status[idx] & STATUS_OWNED)
            if not ref_owned:
                if (
                    ref.aging[idx] != flt.aging[idx]
                    or ref.status[idx] != flt.status[idx]
                ):
                    return ["pending_early_aging"]
        for idx in range(len(DTC_ORDER)):
            if (
                ref.aging[idx] != flt.aging[idx]
                or ref.status[idx] != flt.status[idx]
            ):
                if last_warm_qualified:
                    return ["warmup_counter_double_increment"]
                return ["warmup_insufficient_clears_permanent"]
        return [UNCLASSIFIED_REASON]

    if last_state_event == "power_off":
        for idx in range(len(DTC_ORDER)):
            if ref.status[idx] == flt.status[idx]:
                continue
            flt_pending = bool(flt.status[idx] & STATUS_PENDING)
            ref_pending = bool(ref.status[idx] & STATUS_PENDING)
            if flt_pending and not ref_pending:
                return ["pending_early_aging"]
        return [UNCLASSIFIED_REASON]

    return [UNCLASSIFIED_REASON]


def _classify_reset_aging(
    dtc: int, ref: EcuView, flt: EcuView, idx: int
) -> str:
    """리셋 뒤 에이징 불일치 — 손상 뱅크 사용·오래된 뱅크·커밋 유실 구분."""
    rb = ref.banks[idx]
    fb = flt.banks[idx]
    ref_gen = _max_valid_gen(dtc, rb)
    flt_valid_gen = [b.gen for b in fb if b.valid(dtc)]
    flt_gen = max(flt_valid_gen) if flt_valid_gen else 0
    flt_max_all = max(b.gen for b in fb)
    bad_newest = [
        b
        for b in fb
        if b.gen == flt_max_all and not b.valid(dtc)
    ]
    if (
        bad_newest
        and flt_max_all > flt_gen
        and flt.aging[idx] == bad_newest[0].aging
    ):
        return "backup_crc_recovery_failed"
    if flt_gen == ref_gen and flt.aging[idx] != ref.aging[idx]:
        return "aging_backup_stale_restored"
    if flt_gen < ref_gen:
        return "nvm_commit_lost_on_reset"
    return UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


class ControlMonitor:
    """기준·결함 ECU 락스텝 대조 감독관 — 래치 · 사유 기록 · 복구 판정."""

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        self.checkpoints = 0
        self.active_reason: str | None = None
        self.last_state_event = ""
        self.last_warm_qualified = False

    def _flag(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.latched[kind] = t

    def active_domains(self) -> tuple[str, ...]:
        return tuple(
            sorted({FAULT_DOMAINS[k] for k in self.fault_counts if k in
                    FAULT_DOMAINS})
        )

    def note(
        self,
        ctx: str,
        *,
        warm_qualified: bool | None = None,
    ) -> None:
        """유의미한 상태 이벤트만 기억한다(power_on·읽기는 유지)."""
        if warm_qualified is not None:
            self.last_warm_qualified = warm_qualified
        if ctx in ("clear", "reset", "promote", "power_off", "warm",
                   "fail", "pass"):
            self.last_state_event = ctx

    def checkpoint(
        self,
        t: int,
        ctx: str,
        *,
        ref: EcuView,
        flt: EcuView,
        ref_resp: bytes,
        flt_resp: bytes,
        converged: bool,
    ) -> list[str]:
        self.checkpoints += 1
        state_equal = ref.observable() == flt.observable()
        resp_diff = ref_resp != flt_resp
        if state_equal and not resp_diff:
            if converged:
                self.active_reason = None
                if self.latched:
                    self.latched.clear()
                    self.latched_cleared_t = t
            return []
        if self.active_reason is None:
            reasons = classify_mismatch(
                ctx,
                ref,
                flt,
                ref_resp,
                flt_resp,
                last_state_event=self.last_state_event,
                last_warm_qualified=self.last_warm_qualified,
            )
            self.active_reason = (
                reasons[0] if reasons else UNCLASSIFIED_REASON
            )
        self._flag(t, self.active_reason)
        return [self.active_reason]


# ── 입력 ICTX 판별 ───────────────────────────────────────────────────────────


def request_ctx(data: bytes) -> str:
    """요청 바이트를 감독관 문맥 키로."""
    if not data:
        return "empty"
    sid = data[0]
    if sid == SID_DIAG_SESSION_CONTROL:
        return "session"
    if sid == SID_ECU_RESET:
        return "reset"
    if sid == SID_CLEAR_DIAGNOSTIC_INFORMATION:
        return "clear"
    if sid == SID_TESTER_PRESENT:
        return "tester_present"
    if sid == SID_READ_DATA_BY_IDENTIFIER:
        return "read_did"
    if sid == SID_READ_DTC_INFORMATION:
        if len(data) < 2:
            return "read_bad"
        sub = data[1] & 0x7F
        if sub == SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK:
            return "read_count"
        if sub == SUB_REPORT_DTC_BY_STATUS_MASK:
            return "read_mask"
        if sub == SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER:
            return "read_snapshot"
        if sub == SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER:
            return "read_ext"
        if sub == SUB_REPORT_SEVERITY_INFORMATION_OF_DTC:
            return "read_severity"
        if sub == SUB_REPORT_SUPPORTED_DTC:
            return "read_supported"
        if sub == SUB_REPORT_DTC_WITH_PERMANENT_STATUS:
            return "read_permanent"
        return "read_unknown"
    return "unknown_service"
