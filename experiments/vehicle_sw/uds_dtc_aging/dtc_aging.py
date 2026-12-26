"""차량 SW QA #16 — UDS DTC 스냅샷·확장 데이터·에이징 카운터 무결성 모델.

표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) DTC 저장소와 조회 서비스
(0x19 ReadDTCInformation 0x01/0x02/0x04/0x06 · 0x14 ClearDiagnosticInformation)를
처리하는 가상 ECU 를 모델링한다. DTC 2종(P0101 · P0300), 8비트 상태 바이트(ISO
14229 비트 배치), Freeze Frame 스냅샷(주행거리·속도·냉각수·전압 7바이트), 확장
데이터 레코드(발생 횟수·에이징 카운터·고장 감지 카운터·마지막 고장 사이클),
에이징 카운터(임계 6회), 보류(Pending)→확정(Confirmed) 승격, 비휘발성 메모리
(NVM) 커밋·소거 마모를 갖는다.

실제 차량·ECU·진단 스택 실측이 아니며 적합성 인증도 아니다. 학습용 합성 모델이고
서비스 서브펑션·상태 비트·임계·레코드 배치·에이징 규칙은 모두 합성 값이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

# ── 실험 공통 상수 ───────────────────────────────────────────────────────────
#: 차량 SW QA #15(20261238) 다음 고정 시드.
BASE_SEED = 20261239
DEFAULT_TRIALS = 200

#: 시뮬레이션 시간 단위(ms) — 모든 시간 상수는 10 ms 배수다.
TICK_MS = 10
#: 동작 사이클 길이 — 점화 켜짐(+0) · 시험(+100) · 조회(+300~) · 소거(+600) ·
#: 조회(+700~) · 점화 꺼짐(+900).
CYCLE_MS = 1000
CYCLE_COUNT = 21
SIM_END_MS = CYCLE_MS * CYCLE_COUNT

#: 에이징 임계 — 고장 없이 완료한 동작 사이클 6회에서 확정 DTC 를 삭제한다(합성).
AGING_THRESHOLD = 6
#: 조기 삭제 결함 시나리오가 쓰는 짧은 임계(합성 결함 값).
EARLY_DELETE_THRESHOLD = 2
#: 감독관 이상 래치(마지막 결함 이벤트 뒤 300 ms 깨끗해야 정상으로 복귀).
ANOMALY_LATCH_MS = 300

#: 고장 감지 카운터(FDC) 증감 단위·상한.
FDC_STEP = 40
FDC_MAX = 127

#: NVM 소거 예산(합성) 과 마모 증폭 배율(한계 시나리오).
NVM_ENDURANCE = 60
WEAR_MULTIPLIER = 4
OCCURRENCE_MAX = 255

# ── 서비스 · 서브펑션 · 그룹 · NRC ──────────────────────────────────────────
SID_CLEAR_DIAGNOSTIC_INFORMATION = 0x14
SID_READ_DTC_INFORMATION = 0x19

SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK = 0x01
SUB_REPORT_DTC_BY_STATUS_MASK = 0x02
SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER = 0x04
SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER = 0x06

GROUP_ALL_DTCS = 0xFFFFFF
SNAPSHOT_RECORD_NUMBER = 0x01
EXT_DATA_RECORD_NUMBER = 0x01
ALL_RECORDS_NUMBER = 0xFF
AVAILABILITY_MASK = 0xFF

#: 상태 바이트 비트(ISO 14229-1 배치, 합성 규칙으로 채운다).
STATUS_TEST_FAILED = 0x01
STATUS_TEST_FAILED_THIS_CYCLE = 0x02
STATUS_PENDING_DTC = 0x04
STATUS_CONFIRMED_DTC = 0x08
STATUS_TEST_NOT_COMPLETED_SINCE_CLEAR = 0x10
STATUS_TEST_FAILED_SINCE_CLEAR = 0x20
STATUS_TEST_NOT_COMPLETED_THIS_CYCLE = 0x40
STATUS_WARNING_INDICATOR = 0x80

#: 합성 DTC 2종(3바이트 DTC 번호).
DTC_P0101 = 0x010100
DTC_P0300 = 0x030000
DTC_NAMES: dict[int, str] = {DTC_P0101: "P0101", DTC_P0300: "P0300"}
DTC_ORDER: tuple[int, ...] = (DTC_P0101, DTC_P0300)

#: 부정 응답 코드(NRC).
NRC_SERVICE_NOT_SUPPORTED = 0x11
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_LENGTH = 0x13
NRC_REQUEST_OUT_OF_RANGE = 0x31

NRC_LABELS: dict[int, str] = {
    NRC_SERVICE_NOT_SUPPORTED: "서비스 미지원",
    NRC_SUBFUNCTION_NOT_SUPPORTED: "서브펑션 미지원",
    NRC_INCORRECT_LENGTH: "길이·형식 오류",
    NRC_REQUEST_OUT_OF_RANGE: "요청 범위 밖(레코드 없음)",
}

#: 스냅샷 7바이트 배치 — 주행거리 3 · 속도 1 · 냉각수 1 · 전압 2(mV).
SNAPSHOT_LEN = 7
#: 확장 데이터 4바이트 배치 — 발생 횟수 · 에이징 · FDC · 마지막 고장 사이클.
EXT_DATA_LEN = 4

MASK64 = 0xFFFFFFFFFFFFFFFF


def dtc_name(dtc: int) -> str:
    """DTC 번호를 이름(P0101·P0300)으로."""
    return DTC_NAMES.get(dtc, f"0x{dtc:06X}")


def dtc_to_bytes(dtc: int) -> bytes:
    return (dtc & 0xFFFFFF).to_bytes(3, "big")


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    STATUS = "STATUS"
    SNAPSHOT = "SNAPSHOT"
    EXTDATA = "EXTDATA"
    AGING = "AGING"
    CLEAR = "CLEAR"
    NVM = "NVM"


#: 감독관 합성 결함 코드(E6xx) — 상태 E61x · 스냅샷 E62x · 확장 E63x ·
#: 에이징 E64x · 소거 E65x · 비휘발 E66x.
class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리)."""

    PENDING_NOT_PROMOTED = 0xE611
    STATUS_BITMASK_ERROR = 0xE612
    STATUS_BYTE_MISMATCH = 0xE613
    SNAPSHOT_OVERWRITE = 0xE621
    SNAPSHOT_MISSING = 0xE622
    SNAPSHOT_WRONG_RECORD = 0xE623
    OCCURRENCE_COUNTER_MISMATCH = 0xE631
    EXTDATA_AGING_MISMATCH = 0xE632
    AGING_COUNTER_NOT_INCREMENTED = 0xE641
    AGING_EARLY_DELETE = 0xE642
    AGING_RESET_MISSING = 0xE643
    CLEAR_RESIDUAL_DATA = 0xE651
    POWER_CYCLE_NVM_LOSS = 0xE661


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "pending_not_promoted_to_confirmed": int(
        FaultCode.PENDING_NOT_PROMOTED
    ),
    "status_bitmask_error": int(FaultCode.STATUS_BITMASK_ERROR),
    "status_byte_mismatch": int(FaultCode.STATUS_BYTE_MISMATCH),
    "snapshot_overwrite": int(FaultCode.SNAPSHOT_OVERWRITE),
    "snapshot_missing": int(FaultCode.SNAPSHOT_MISSING),
    "snapshot_wrong_record": int(FaultCode.SNAPSHOT_WRONG_RECORD),
    "occurrence_counter_mismatch": int(FaultCode.OCCURRENCE_COUNTER_MISMATCH),
    "extdata_aging_mismatch": int(FaultCode.EXTDATA_AGING_MISMATCH),
    "aging_counter_not_incremented": int(
        FaultCode.AGING_COUNTER_NOT_INCREMENTED
    ),
    "aging_early_delete": int(FaultCode.AGING_EARLY_DELETE),
    "aging_reset_missing": int(FaultCode.AGING_RESET_MISSING),
    "clear_residual_data": int(FaultCode.CLEAR_RESIDUAL_DATA),
    "power_cycle_nvm_loss": int(FaultCode.POWER_CYCLE_NVM_LOSS),
}

FAULT_LABELS: dict[str, str] = {
    "pending_not_promoted_to_confirmed": (
        "두 번째 고장 사이클인데 확정(Confirmed) 미승격"
    ),
    "status_bitmask_error": "0x19 상태 마스크 필터 선택 오답",
    "status_byte_mismatch": "보고된 DTC 상태 바이트 불일치",
    "snapshot_overwrite": "Freeze Frame 스냅샷 덮어쓰기·내용 불일치",
    "snapshot_missing": "확정 DTC 스냅샷 누락(0x31)",
    "snapshot_wrong_record": "스냅샷 레코드 번호 오답",
    "occurrence_counter_mismatch": "확장 데이터 발생 횟수 불일치",
    "extdata_aging_mismatch": "확장 데이터 에이징 값 불일치",
    "aging_counter_not_incremented": "에이징 카운터 미증가·증가 오류",
    "aging_early_delete": "에이징 임계 전 조기 삭제",
    "aging_reset_missing": "재고장 뒤 에이징 카운터 미초기화",
    "clear_residual_data": "0x14 소거 잔여 데이터 오염",
    "power_cycle_nvm_loss": "전원 재인가 때 NVM 저장분 유실",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "pending_not_promoted_to_confirmed": str(Domain.STATUS),
    "status_bitmask_error": str(Domain.STATUS),
    "status_byte_mismatch": str(Domain.STATUS),
    "snapshot_overwrite": str(Domain.SNAPSHOT),
    "snapshot_missing": str(Domain.SNAPSHOT),
    "snapshot_wrong_record": str(Domain.SNAPSHOT),
    "occurrence_counter_mismatch": str(Domain.EXTDATA),
    "extdata_aging_mismatch": str(Domain.EXTDATA),
    "aging_counter_not_incremented": str(Domain.AGING),
    "aging_early_delete": str(Domain.AGING),
    "aging_reset_missing": str(Domain.AGING),
    "clear_residual_data": str(Domain.CLEAR),
    "power_cycle_nvm_loss": str(Domain.NVM),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "no_promotion",
    "mask_ignore_confirmed",
    "status_reply_drop_confirmed",
    "snapshot_overwrite",
    "snapshot_not_stored",
    "snapshot_record_wrong",
    "extdata_occurrence_frozen",
    "extdata_aging_zero",
    "aging_no_increment",
    "aging_early_threshold",
    "aging_no_reset_on_fail",
    "clear_keeps_snapshot",
    "boot_drops_nvm",
    "nvm_wear_amplified",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


# ── 결정론 PRNG ──────────────────────────────────────────────────────────────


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


# ── 스냅샷·레코드 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Snapshot:
    """Freeze Frame 스냅샷(첫 고장 시점의 운전 문맥, 7바이트 합성 배치)."""

    odometer_km: int
    speed_kph: int
    coolant_c: int
    voltage_mv: int

    def encode(self) -> bytes:
        return (
            (self.odometer_km & 0xFFFFFF).to_bytes(3, "big")
            + bytes([self.speed_kph & 0xFF, self.coolant_c & 0xFF])
            + (self.voltage_mv & 0xFFFF).to_bytes(2, "big")
        )

    def hex_text(self) -> str:
        return " ".join(f"{b:02X}" for b in self.encode())

    @classmethod
    def decode(cls, raw: bytes) -> Snapshot:
        if len(raw) != SNAPSHOT_LEN:
            raise ValueError(f"snapshot must be {SNAPSHOT_LEN} bytes")
        return cls(
            odometer_km=int.from_bytes(raw[0:3], "big"),
            speed_kph=raw[3],
            coolant_c=raw[4],
            voltage_mv=int.from_bytes(raw[5:7], "big"),
        )


def status_byte_of(
    *,
    pending: bool,
    confirmed: bool,
    failed_this_cycle: bool,
    completed_this_cycle: bool,
    failed_since_clear: bool,
) -> int:
    """합성 상태 바이트 계산(ISO 14229 비트 배치)."""
    value = 0
    if failed_this_cycle:
        value |= STATUS_TEST_FAILED | STATUS_TEST_FAILED_THIS_CYCLE
    if pending:
        value |= STATUS_PENDING_DTC
    if confirmed:
        value |= STATUS_CONFIRMED_DTC | STATUS_WARNING_INDICATOR
    if failed_since_clear:
        value |= STATUS_TEST_FAILED_SINCE_CLEAR
    if not completed_this_cycle:
        value |= STATUS_TEST_NOT_COMPLETED_THIS_CYCLE
    return value


@dataclass
class DtcRecord:
    """가상 ECU 의 DTC 저장 레코드(가변)."""

    dtc: int
    pending: bool = False
    confirmed: bool = False
    failed_this_cycle: bool = False
    completed_this_cycle: bool = True
    failed_since_clear: bool = False
    occurrence: int = 0
    aging: int = 0
    fdc: int = 0
    last_fail_cycle: int = 0
    snapshot: Snapshot | None = None
    residual: bool = False

    def status_byte(self) -> int:
        if self.residual:
            return 0
        return status_byte_of(
            pending=self.pending,
            confirmed=self.confirmed,
            failed_this_cycle=self.failed_this_cycle,
            completed_this_cycle=self.completed_this_cycle,
            failed_since_clear=self.failed_since_clear,
        )

    def ext_data(self) -> bytes:
        return bytes(
            [
                self.occurrence & 0xFF,
                self.aging & 0xFF,
                self.fdc & 0xFF,
                self.last_fail_cycle & 0xFF,
            ]
        )


@dataclass(frozen=True)
class DtcView:
    """한 시점의 DTC 레코드 불변 뷰(교환 스냅샷·감독관 비교용)."""

    dtc: int
    status: int
    pending: bool
    confirmed: bool
    occurrence: int
    aging: int
    fdc: int
    last_fail_cycle: int
    snapshot: Snapshot | None
    residual: bool


@dataclass(frozen=True)
class EcuSnapshot:
    """한 시점의 ECU DTC 저장소 상태."""

    cycle: int
    records: tuple[DtcView, ...]
    boots: int
    clears: int
    nvm_commits: int
    nvm_erases: int

    def view(self, dtc: int) -> DtcView | None:
        for view in self.records:
            if view.dtc == dtc:
                return view
        return None


# ── 응답 ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Response:
    """UDS 응답 1건(긍정 응답 SID 또는 부정 응답 0x7F + NRC)."""

    positive: bool
    sid: int
    sub: int | None
    nrc: int | None
    raw: bytes

    def hex_text(self) -> str:
        return " ".join(f"{b:02X}" for b in self.raw)


def positive_response(
    sid: int, sub: int | None = None, extra: bytes = b""
) -> Response:
    """긍정 응답(응답 SID = 요청 SID + 0x40)."""
    body = bytes([(sid + 0x40) & 0xFF])
    if sub is not None:
        body += bytes([sub])
    body += extra
    return Response(True, sid, sub, None, body)


def negative_response(sid: int, sub: int | None, nrc: int) -> Response:
    """부정 응답(0x7F · 요청 SID · NRC)."""
    body = bytes([0x7F, sid, nrc])
    return Response(False, sid, sub, nrc, body)


def hex_bytes(raw: bytes) -> str:
    return " ".join(f"{b:02X}" for b in raw)


# ── 가상 DTC 에이징 ECU ──────────────────────────────────────────────────────


class DtcAgingEcu:
    """DTC 저장·에이징·조회·소거·NVM 커밋을 처리하는 가상 ECU.

    합성 규칙:
      · 동작 사이클 시작(점화 켜짐)에서 직전 사이클을 완료 처리한다:
        - 고장이 없던 사이클이면 확정 DTC 의 에이징 카운터를 1 올리고, 임계
          (6)에 닿으면 DTC 를 삭제한다(에이징 아웃).
        - 확정이 아닌 보류 DTC 는 고장 없는 사이클을 마치면 보류 비트를 지운다.
        - 이번 사이클의 시험 실패 비트를 지우고 '이번 사이클 미시험' 비트를 세운다.
      · 시험 결과:
        - 실패: 보류 비트를 세우고, 직전부터 보류였으면 확정으로 승격한다.
          발생 횟수 +1, FDC +40(상한 127), 첫 고장이면 스냅샷을 저장하고,
          에이징 카운터를 0 으로 초기화한다.
        - 통과: 시험 실패 비트를 지우고 FDC −40(하한 0).
      · 0x14 0xFFFFFF: 모든 DTC 레코드를(상태·스냅샷·확장 데이터) 지운다.
      · 점화 꺼짐·소거 시 NVM 커밋(소거 1회, 마모 증폭 결함이면 4회).
    """

    def __init__(self) -> None:
        self.records: dict[int, DtcRecord] = {}
        self.cycle = -1
        self.boots = 0
        self.clears = 0
        self.nvm_commits = 0
        self.nvm_erases = 0
        self.promotions = 0
        self.ageouts = 0
        self.snapshot_captures = 0
        self.failures = 0
        self.passes = 0
        self.reads = 0
        self.last_events: list[str] = []

    # ── 상태 ──
    def snapshot(self) -> EcuSnapshot:
        views = tuple(
            DtcView(
                dtc=r.dtc,
                status=r.status_byte(),
                pending=r.pending,
                confirmed=r.confirmed,
                occurrence=r.occurrence,
                aging=r.aging,
                fdc=r.fdc,
                last_fail_cycle=r.last_fail_cycle,
                snapshot=r.snapshot,
                residual=r.residual,
            )
            for r in sorted(self.records.values(), key=lambda x: x.dtc)
        )
        return EcuSnapshot(
            cycle=self.cycle,
            records=views,
            boots=self.boots,
            clears=self.clears,
            nvm_commits=self.nvm_commits,
            nvm_erases=self.nvm_erases,
        )

    # ── NVM ──
    def _commit_nvm(self, faults: frozenset[str]) -> None:
        self.nvm_commits += 1
        if "nvm_wear_amplified" in faults:
            self.nvm_erases += WEAR_MULTIPLIER
        else:
            self.nvm_erases += 1

    # ── 사이클 ──
    def _complete_cycle(self, faults: frozenset[str]) -> None:
        threshold = (
            EARLY_DELETE_THRESHOLD
            if "aging_early_threshold" in faults
            else AGING_THRESHOLD
        )
        for dtc in list(self.records):
            record = self.records[dtc]
            if record.residual or record.failed_this_cycle:
                continue
            if record.confirmed:
                if "aging_no_increment" not in faults:
                    record.aging += 1
                if record.aging >= threshold:
                    del self.records[dtc]
                    self.ageouts += 1
                    self.last_events.append(f"ageout:{dtc_name(dtc)}")
            elif record.pending:
                record.pending = False

    def ignition_on(self, cycle: int, faults: frozenset[str]) -> None:
        """점화 켜짐 — 직전 사이클 완료 처리 뒤 새 사이클을 시작한다."""
        self.last_events = []
        if self.cycle >= 0:
            self._complete_cycle(faults)
        self.cycle = cycle
        self.boots += 1
        if "boot_drops_nvm" in faults:
            self.records.clear()
        for record in self.records.values():
            if record.residual:
                continue
            record.failed_this_cycle = False
            record.completed_this_cycle = False

    def ignition_off(self, faults: frozenset[str]) -> None:
        """점화 꺼짐 — NVM 커밋."""
        self._commit_nvm(faults)

    # ── 시험 결과 ──
    def apply_test_result(
        self,
        dtc: int,
        result: str,
        ctx: Snapshot | None,
        faults: frozenset[str],
    ) -> None:
        """동작 사이클 중 DTC 시험 결과(fail·pass)를 반영한다."""
        self.last_events = []
        if result == "pass":
            self.passes += 1
            record = self.records.get(dtc)
            if record is not None and not record.residual:
                record.failed_this_cycle = False
                record.completed_this_cycle = True
                record.fdc = max(0, record.fdc - FDC_STEP)
            return
        if result != "fail":
            raise ValueError(f"unknown test result: {result}")
        self.failures += 1
        record = self.records.get(dtc)
        if record is None:
            record = DtcRecord(dtc=dtc, completed_this_cycle=True)
            self.records[dtc] = record
        if record.residual:
            record.residual = False
            record.pending = False
            record.confirmed = False
        pending_before = record.pending
        record.pending = True
        record.failed_this_cycle = True
        record.completed_this_cycle = True
        record.failed_since_clear = True
        if pending_before and "no_promotion" not in faults:
            if not record.confirmed:
                self.promotions += 1
            record.confirmed = True
        record.occurrence = min(OCCURRENCE_MAX, record.occurrence + 1)
        record.fdc = min(FDC_MAX, record.fdc + FDC_STEP)
        record.last_fail_cycle = self.cycle & 0xFF
        if ctx is not None:
            if record.snapshot is None:
                if "snapshot_not_stored" not in faults:
                    record.snapshot = ctx
                    self.snapshot_captures += 1
            elif "snapshot_overwrite" in faults:
                record.snapshot = ctx
                self.snapshot_captures += 1
        if "aging_no_reset_on_fail" not in faults:
            record.aging = 0

    # ── 0x14 소거 ──
    def clear_all(self, faults: frozenset[str]) -> None:
        """ClearDiagnosticInformation(0xFFFFFF) — 레코드 전체 소거."""
        self.clears += 1
        self._commit_nvm(faults)
        if "clear_keeps_snapshot" in faults:
            for record in self.records.values():
                record.pending = False
                record.confirmed = False
                record.failed_this_cycle = False
                record.completed_this_cycle = True
                record.failed_since_clear = False
                record.residual = True
            return
        self.records.clear()

    # ── 요청 처리 ──
    def handle(
        self, raw: bytes, faults: frozenset[str] = EMPTY_FAULTS
    ) -> Response:
        """UDS 요청 1건을 처리하고 응답을 돌려준다."""
        if not raw:
            return negative_response(0x00, None, NRC_SERVICE_NOT_SUPPORTED)
        sid = raw[0]
        if sid == SID_CLEAR_DIAGNOSTIC_INFORMATION:
            return self._handle_clear(raw, faults)
        if sid == SID_READ_DTC_INFORMATION:
            return self._handle_read_dtc(raw, faults)
        return negative_response(sid, None, NRC_SERVICE_NOT_SUPPORTED)

    def _handle_clear(
        self, raw: bytes, faults: frozenset[str]
    ) -> Response:
        sid = SID_CLEAR_DIAGNOSTIC_INFORMATION
        data = raw[1:]
        if len(data) != 3:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        group = int.from_bytes(data, "big")
        if group != GROUP_ALL_DTCS:
            return negative_response(sid, None, NRC_REQUEST_OUT_OF_RANGE)
        self.clear_all(faults)
        return positive_response(sid)

    def _select(self, effective_mask: int) -> list[DtcRecord]:
        out: list[DtcRecord] = []
        for dtc in sorted(self.records):
            record = self.records[dtc]
            status = record.status_byte()
            if status != 0 and (status & effective_mask) != 0:
                out.append(record)
        return out

    def _handle_read_dtc(
        self, raw: bytes, faults: frozenset[str]
    ) -> Response:
        sid = SID_READ_DTC_INFORMATION
        self.reads += 1
        data = raw[1:]
        if len(data) < 1:
            return negative_response(sid, None, NRC_INCORRECT_LENGTH)
        sub = data[0]
        if sub in (
            SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
            SUB_REPORT_DTC_BY_STATUS_MASK,
        ):
            if len(data) != 2:
                return negative_response(sid, sub, NRC_INCORRECT_LENGTH)
            mask = data[1]
            if "mask_ignore_confirmed" in faults:
                mask &= ~STATUS_CONFIRMED_DTC
            selected = self._select(mask)
            if sub == SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK:
                count = len(selected)
                extra = bytes(
                    [
                        AVAILABILITY_MASK,
                        (count >> 8) & 0xFF,
                        count & 0xFF,
                    ]
                )
                return positive_response(sid, sub, extra)
            body = bytearray([AVAILABILITY_MASK])
            for record in selected:
                status = record.status_byte()
                if "status_reply_drop_confirmed" in faults:
                    status &= ~STATUS_CONFIRMED_DTC
                body += dtc_to_bytes(record.dtc)
                body.append(status)
            return positive_response(sid, sub, bytes(body))
        if sub in (
            SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER,
            SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER,
        ):
            if len(data) != 5:
                return negative_response(sid, sub, NRC_INCORRECT_LENGTH)
            dtc = int.from_bytes(data[1:4], "big")
            record_no = data[4]
            if record_no not in (SNAPSHOT_RECORD_NUMBER, ALL_RECORDS_NUMBER):
                return negative_response(sid, sub, NRC_REQUEST_OUT_OF_RANGE)
            found = self.records.get(dtc)
            if found is None:
                return negative_response(sid, sub, NRC_REQUEST_OUT_OF_RANGE)
            if sub == SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER:
                if found.snapshot is None:
                    return negative_response(
                        sid, sub, NRC_REQUEST_OUT_OF_RANGE
                    )
                rec_no = SNAPSHOT_RECORD_NUMBER
                if "snapshot_record_wrong" in faults:
                    rec_no = 0x02
                extra = (
                    dtc_to_bytes(dtc)
                    + bytes([found.status_byte(), rec_no])
                    + found.snapshot.encode()
                )
                return positive_response(sid, sub, extra)
            occurrence = found.occurrence
            if "extdata_occurrence_frozen" in faults:
                occurrence = 1
            aging = found.aging
            if "extdata_aging_zero" in faults:
                aging = 0
            extra = (
                dtc_to_bytes(dtc)
                + bytes([found.status_byte(), EXT_DATA_RECORD_NUMBER])
                + bytes(
                    [
                        occurrence & 0xFF,
                        aging & 0xFF,
                        found.fdc & 0xFF,
                        found.last_fail_cycle & 0xFF,
                    ]
                )
            )
            return positive_response(sid, sub, extra)
        return negative_response(sid, sub, NRC_SUBFUNCTION_NOT_SUPPORTED)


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


# ── DTC 무결성 감독관 ────────────────────────────────────────────────────────


@dataclass
class RefRecord:
    """감독관의 정상 규칙 기준 상태(ECU 코드와 독립으로 규칙을 다시 적용)."""

    dtc: int
    pending: bool = False
    confirmed: bool = False
    failed_this_cycle: bool = False
    completed_this_cycle: bool = True
    failed_since_clear: bool = False
    occurrence: int = 0
    aging: int = 0
    fdc: int = 0
    last_fail_cycle: int = 0
    snapshot: Snapshot | None = None

    def status_byte(self) -> int:
        return status_byte_of(
            pending=self.pending,
            confirmed=self.confirmed,
            failed_this_cycle=self.failed_this_cycle,
            completed_this_cycle=self.completed_this_cycle,
            failed_since_clear=self.failed_since_clear,
        )


class DtcAgingMonitor:
    """DTC 저장소 감독관 — 상태·스냅샷·확장 데이터·에이징·소거·NVM 불변식.

    관측한 시험 결과로 정상 규칙의 기준 상태를 다시 계산하고, ECU 내부 상태
    스냅샷과 조회 응답을 기준과 대조한다. 도메인별 점검이 통과한 관측이 나오면
    그 도메인의 래치를 해소한다.
    """

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.ref: dict[int, RefRecord] = {}
        self.removed_reason: dict[int, str] = {}
        self.diverged: set[int] = set()
        self.cycle = -1
        self.observed = 0
        self.checkpoints = 0
        self.latched_cleared_t: int | None = None

    # ── 내부 ──
    def _flag(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.latched[kind] = t

    def _clear_domain(self, t: int, domain: str) -> None:
        before = len(self.latched)
        for kind in list(self.latched):
            if FAULT_DOMAINS[kind] == domain:
                del self.latched[kind]
        if before and not self.latched:
            self.latched_cleared_t = t

    def _finish(
        self, t: int, evaluated: set[str], reasons: list[str]
    ) -> None:
        """도메인별 점검 결과를 반영한다(위반은 래치, 통과는 해소)."""
        self.checkpoints += 1
        unique = list(dict.fromkeys(reasons))
        flagged_domains = {FAULT_DOMAINS[r] for r in unique}
        for kind in unique:
            self._flag(t, kind)
        for domain in sorted(evaluated):
            if domain in flagged_domains:
                continue
            self._clear_domain(t, domain)

    def active_domains(self) -> tuple[str, ...]:
        return tuple(sorted({FAULT_DOMAINS[k] for k in self.fault_counts}))

    def _resync(self, snap: EcuSnapshot) -> None:
        """NVM 유실을 확정한 뒤 기준 상태를 재기동 직후 ECU 상태로 맞춘다."""
        self.ref.clear()
        self.removed_reason.clear()
        self.diverged.clear()
        for view in snap.records:
            self.ref[view.dtc] = RefRecord(
                dtc=view.dtc,
                pending=view.pending,
                confirmed=view.confirmed,
                failed_this_cycle=False,
                completed_this_cycle=not bool(
                    view.status & STATUS_TEST_NOT_COMPLETED_THIS_CYCLE
                ),
                failed_since_clear=bool(
                    view.status & STATUS_TEST_FAILED_SINCE_CLEAR
                ),
                occurrence=view.occurrence,
                aging=view.aging,
                fdc=view.fdc,
                last_fail_cycle=view.last_fail_cycle,
                snapshot=view.snapshot,
            )

    # ── 기준 상태 갱신 ──
    def on_cycle_start(
        self, t: int, cycle: int, snap: EcuSnapshot
    ) -> None:
        """점화 켜짐 — 직전 사이클 완료 처리 뒤 ECU 상태와 대조."""
        if self.cycle >= 0:
            for dtc in list(self.ref):
                record = self.ref[dtc]
                if record.failed_this_cycle:
                    continue
                if record.confirmed:
                    record.aging += 1
                    if record.aging >= AGING_THRESHOLD:
                        del self.ref[dtc]
                        self.removed_reason[dtc] = "ageout"
                elif record.pending:
                    record.pending = False
        for record in self.ref.values():
            record.failed_this_cycle = False
            record.completed_this_cycle = False
        self.cycle = cycle
        reasons = self._internal_reasons(snap, "boot")
        if "power_cycle_nvm_loss" in reasons:
            self._resync(snap)
            reasons = ["power_cycle_nvm_loss"]
        self._finish(
            t,
            {"STATUS", "AGING", "SNAPSHOT", "EXTDATA", "NVM"},
            reasons,
        )

    def on_test_result(
        self, t: int, dtc: int, result: str, ctx: Snapshot | None,
        snap: EcuSnapshot,
    ) -> None:
        """시험 결과 1건을 기준 상태에 반영하고 ECU 상태와 대조."""
        if result == "fail":
            record = self.ref.get(dtc)
            if record is None:
                record = RefRecord(dtc=dtc)
                self.ref[dtc] = record
                self.removed_reason.pop(dtc, None)
            pending_before = record.pending
            record.pending = True
            record.failed_this_cycle = True
            record.completed_this_cycle = True
            record.failed_since_clear = True
            if pending_before:
                record.confirmed = True
            record.occurrence = min(OCCURRENCE_MAX, record.occurrence + 1)
            record.fdc = min(FDC_MAX, record.fdc + FDC_STEP)
            record.last_fail_cycle = self.cycle & 0xFF
            if record.snapshot is None and ctx is not None:
                record.snapshot = ctx
            record.aging = 0
        elif result == "pass":
            record = self.ref.get(dtc)
            if record is not None:
                record.failed_this_cycle = False
                record.completed_this_cycle = True
                record.fdc = max(0, record.fdc - FDC_STEP)
        else:
            raise ValueError(f"unknown test result: {result}")
        reasons = self._internal_reasons(snap, "test")
        self._finish(
            t, {"STATUS", "AGING", "SNAPSHOT", "EXTDATA"}, reasons
        )

    def on_clear(self, t: int, ex: Exchange) -> None:
        """0x14 소거 응답 — 기준 상태를 비우고 잔여 데이터를 점검한다."""
        self.observed += 1
        for dtc in list(self.ref):
            self.removed_reason[dtc] = "clear"
        self.ref.clear()
        self.diverged.clear()
        reasons = self._internal_reasons(ex.after, "clear")
        self._finish(
            t,
            {"STATUS", "AGING", "SNAPSHOT", "EXTDATA", "CLEAR"},
            reasons,
        )

    def observe(self, ex: Exchange) -> None:
        """0x19 조회 교환 1건 — 내부 상태와 조회 응답을 함께 점검한다."""
        self.observed += 1
        reasons = self._internal_reasons(ex.after, "read")
        reasons += self._reply_reasons(ex)
        self._finish(
            ex.t,
            {"STATUS", "AGING", "SNAPSHOT", "EXTDATA", "CLEAR"},
            reasons,
        )

    # ── 내부 상태 대조 ──
    def _internal_reasons(
        self, snap: EcuSnapshot, kind: str
    ) -> list[str]:
        reasons: list[str] = []
        ids = sorted(set(self.ref) | {v.dtc for v in snap.records})
        for dtc in ids:
            ref = self.ref.get(dtc)
            view = snap.view(dtc)
            if ref is not None and view is not None:
                if dtc in self.diverged:
                    continue
                reasons += self._compare_present(ref, view)
                continue
            if ref is not None and view is None:
                self.diverged.add(dtc)
                if kind == "boot":
                    if ref.aging == 0:
                        reasons.append("power_cycle_nvm_loss")
                    else:
                        reasons.append("aging_early_delete")
                elif self.removed_reason.get(dtc) == "clear":
                    reasons.append("clear_residual_data")
                else:
                    reasons.append("aging_early_delete")
                continue
            if ref is None and view is not None:
                if self.removed_reason.get(dtc) == "ageout":
                    reasons.append("aging_counter_not_incremented")
                else:
                    reasons.append("clear_residual_data")
        self.diverged = {d for d in self.diverged if d in self.ref}
        return reasons

    @staticmethod
    def _compare_present(ref: RefRecord, view: DtcView) -> list[str]:
        reasons: list[str] = []
        if ref.confirmed and not view.confirmed:
            reasons.append("pending_not_promoted_to_confirmed")
            return reasons
        if ref.pending != view.pending or ref.confirmed != view.confirmed:
            reasons.append("status_byte_mismatch")
        if ref.snapshot != view.snapshot:
            if view.snapshot is None:
                reasons.append("snapshot_missing")
            else:
                reasons.append("snapshot_overwrite")
        if ref.occurrence != view.occurrence:
            reasons.append("occurrence_counter_mismatch")
        if ref.aging != view.aging:
            if ref.aging == 0:
                reasons.append("aging_reset_missing")
            else:
                reasons.append("aging_counter_not_incremented")
        return reasons

    # ── 조회 응답 대조 ──
    @staticmethod
    def _internal_selected(
        snap: EcuSnapshot, mask: int
    ) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for view in snap.records:
            if view.status != 0 and (view.status & mask) != 0:
                out.append((view.dtc, view.status))
        return out

    def _reply_reasons(self, ex: Exchange) -> list[str]:
        raw = ex.request
        if not raw or raw[0] != SID_READ_DTC_INFORMATION:
            return []
        if len(raw) < 2:
            return []
        sub = raw[1]
        expected_len = (
            3
            if sub
            in (
                SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
                SUB_REPORT_DTC_BY_STATUS_MASK,
            )
            else 6
        )
        if sub in (
            SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
            SUB_REPORT_DTC_BY_STATUS_MASK,
            SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER,
            SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER,
        ) and len(raw) != expected_len:
            return []
        resp = ex.response
        after = ex.after
        if sub in (
            SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
            SUB_REPORT_DTC_BY_STATUS_MASK,
        ):
            return self._mask_reply_reasons(sub, raw, resp, after)
        if sub == SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER:
            return self._snapshot_reply_reasons(raw, resp, after)
        if sub == SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER:
            return self._extdata_reply_reasons(raw, resp, after)
        return []

    @classmethod
    def _mask_reply_reasons(
        cls, sub: int, raw: bytes, resp: Response, after: EcuSnapshot
    ) -> list[str]:
        reasons: list[str] = []
        mask = raw[2] if len(raw) > 2 else 0
        expected = cls._internal_selected(after, mask)
        if sub == SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK:
            if not resp.positive or len(resp.raw) != 5:
                reasons.append("status_bitmask_error")
                return reasons
            count = int.from_bytes(resp.raw[3:5], "big")
            if resp.raw[2] != AVAILABILITY_MASK or count != len(expected):
                reasons.append("status_bitmask_error")
            return reasons
        if not resp.positive or len(resp.raw) < 3:
            reasons.append("status_bitmask_error")
            return reasons
        body = resp.raw[3:]
        if resp.raw[2] != AVAILABILITY_MASK or len(body) % 4 != 0:
            reasons.append("status_bitmask_error")
            return reasons
        actual: list[tuple[int, int]] = []
        for i in range(0, len(body), 4):
            dtc = int.from_bytes(body[i : i + 3], "big")
            actual.append((dtc, body[i + 3]))
        exp_map = dict(expected)
        for dtc, status in actual:
            if dtc in exp_map and status != exp_map[dtc]:
                reasons.append("status_byte_mismatch")
                break
        if [d for d, _ in actual] != [d for d, _ in expected]:
            reasons.append("status_bitmask_error")
        return reasons

    @staticmethod
    def _snapshot_reply_reasons(
        raw: bytes, resp: Response, after: EcuSnapshot
    ) -> list[str]:
        reasons: list[str] = []
        if len(raw) < 5:
            return reasons
        dtc = int.from_bytes(raw[2:5], "big")
        view = after.view(dtc)
        has_snapshot = view is not None and view.snapshot is not None
        if has_snapshot:
            if not resp.positive:
                reasons.append("snapshot_missing")
                return reasons
            body = resp.raw[2:]
            if len(body) < 5 + SNAPSHOT_LEN:
                reasons.append("snapshot_missing")
                return reasons
            echo_dtc = int.from_bytes(body[0:3], "big")
            status = body[3]
            record_no = body[4]
            data = body[5 : 5 + SNAPSHOT_LEN]
            if echo_dtc != dtc or record_no != SNAPSHOT_RECORD_NUMBER:
                reasons.append("snapshot_wrong_record")
            if (
                view is not None
                and view.snapshot is not None
                and data != view.snapshot.encode()
            ):
                reasons.append("snapshot_overwrite")
            if view is not None and status != view.status:
                reasons.append("status_byte_mismatch")
            return reasons
        if resp.positive:
            reasons.append("clear_residual_data")
        return reasons

    @staticmethod
    def _extdata_reply_reasons(
        raw: bytes, resp: Response, after: EcuSnapshot
    ) -> list[str]:
        reasons: list[str] = []
        if len(raw) < 5:
            return reasons
        dtc = int.from_bytes(raw[2:5], "big")
        view = after.view(dtc)
        if view is None:
            if resp.positive:
                reasons.append("clear_residual_data")
            return reasons
        if not resp.positive:
            reasons.append("occurrence_counter_mismatch")
            return reasons
        body = resp.raw[2:]
        if len(body) < 5 + EXT_DATA_LEN:
            reasons.append("occurrence_counter_mismatch")
            return reasons
        status = body[3]
        occurrence = body[5]
        aging = body[6]
        if occurrence != view.occurrence:
            reasons.append("occurrence_counter_mismatch")
        if aging != view.aging:
            reasons.append("extdata_aging_mismatch")
        if status != view.status:
            reasons.append("status_byte_mismatch")
        return reasons
