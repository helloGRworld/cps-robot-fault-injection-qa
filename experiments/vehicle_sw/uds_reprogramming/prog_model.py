"""차량 SW QA #18 — 가상 UDS 재프로그래밍(0x34/0x36/0x37) 모델.

실제 차량·ECU·부트로더·플래시 메모리·상용 진단기가 아니라 표준 라이브러리만으로
만든 합성 시뮬레이션이다. 32비트 가상 메모리 맵(애플리케이션 영역
0x0001_0000~0x0001_2000, 8 KiB)에 8,192바이트 가상 이미지를 32바이트 블록
256개로 나눠 0x34 RequestDownload → 0x36 TransferData(블록 시퀀스 카운터
0x01~0xFF → 0x00 래핑) → 0x37 RequestTransferExit(CRC-32 검증) 흐름으로
내려 쓴다.

  · 서비스: 0x10(세션) · 0x11(리셋) · 0x27(보안 접근) · 0x31(루틴: 지우기)
    · 0x34 · 0x36 · 0x37
  · 메모리: APP_BASE 0x00010000 · 크기 0x2000 · 정렬 32 · 블록 데이터 32
    · maxNumberOfBlockLength 0x22(34 = SID 1 + BSC 1 + 데이터 32)
  · 감독관 도메인 8: ACCESS · ADDRESS · BSC · LENGTH · FLOW · DATA · NVM · NRC
  · 감독관 사유 14종 + 미분류 센티널 1종, 합성 결함 코드 E811~E8FF
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from enum import IntEnum, StrEnum

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF

BASE_SEED = 20261241
DEFAULT_TRIALS = 200

TICK_MS = 10
ANOMALY_LATCH_MS = 300
REQ_GAP_MS = 40
BOOT_DELAY_MS = 40
BLOCK_SLOT_MS = 8
POWER_CYCLE_MS = 400

#: 가상 메모리 맵 — 부트로더 영역(0x0000_0000~0x0001_0000)은 0x34 대상이 아니다.
BOOT_BASE = 0x0000_0000
BOOT_SIZE = 0x0001_0000
APP_BASE = 0x0001_0000
APP_SIZE = 0x0000_2000
APP_END = APP_BASE + APP_SIZE
ALIGN = 32
MAX_BLOCK_DATA = 32
MAX_BLOCK_LENGTH = 1 + 1 + MAX_BLOCK_DATA
MAX_BLOCKS = APP_SIZE // MAX_BLOCK_DATA
SMALL_SIZE = 0x0000_0100
SMALL_BLOCKS = SMALL_SIZE // MAX_BLOCK_DATA
BSC_WRAP_FROM = 0xFF
BSC_WRAP_TO = 0x00
ERASE_BUDGET = 16
WEAR_MULTIPLIER = 4
BITFLIP_BLOCK = 100
BITFLIP_OFFSET = (BITFLIP_BLOCK - 1) * MAX_BLOCK_DATA

#: 서비스 식별자
SID_DIAG_SESSION_CONTROL = 0x10
SID_ECU_RESET = 0x11
SID_SECURITY_ACCESS = 0x27
SID_ROUTINE_CONTROL = 0x31
SID_REQUEST_DOWNLOAD = 0x34
SID_TRANSFER_DATA = 0x36
SID_REQUEST_TRANSFER_EXIT = 0x37

SID_NAMES: dict[int, str] = {
    SID_DIAG_SESSION_CONTROL: "0x10",
    SID_ECU_RESET: "0x11",
    SID_SECURITY_ACCESS: "0x27",
    SID_ROUTINE_CONTROL: "0x31",
    SID_REQUEST_DOWNLOAD: "0x34",
    SID_TRANSFER_DATA: "0x36",
    SID_REQUEST_TRANSFER_EXIT: "0x37",
}

#: 세션
SESSION_DEFAULT = 1
SESSION_PROGRAMMING = 2
SESSION_EXTENDED = 3
SESSION_NAMES: dict[int, str] = {
    SESSION_DEFAULT: "default",
    SESSION_PROGRAMMING: "programming",
    SESSION_EXTENDED: "extended",
}

#: 부정 응답 코드(NRC)
NRC_SUBFUNCTION_NOT_SUPPORTED = 0x12
NRC_INCORRECT_MSG_LENGTH = 0x13
NRC_CONDITIONS_NOT_CORRECT = 0x22
NRC_REQUEST_SEQUENCE_ERROR = 0x24
NRC_REQUEST_OUT_OF_RANGE = 0x31
NRC_SECURITY_ACCESS_DENIED = 0x33
NRC_INVALID_KEY = 0x35
NRC_GENERAL_PROGRAMMING_FAILURE = 0x72
NRC_WRONG_BLOCK_SEQUENCE_COUNTER = 0x73
NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION = 0x7F

NRC_NAMES: dict[int, str] = {
    NRC_SUBFUNCTION_NOT_SUPPORTED: "subFunctionNotSupported",
    NRC_INCORRECT_MSG_LENGTH: "incorrectMessageLengthOrInvalidFormat",
    NRC_CONDITIONS_NOT_CORRECT: "conditionsNotCorrect",
    NRC_REQUEST_SEQUENCE_ERROR: "requestSequenceError",
    NRC_REQUEST_OUT_OF_RANGE: "requestOutOfRange",
    NRC_SECURITY_ACCESS_DENIED: "securityAccessDenied",
    NRC_INVALID_KEY: "invalidKey",
    NRC_GENERAL_PROGRAMMING_FAILURE: "generalProgrammingFailure",
    NRC_WRONG_BLOCK_SEQUENCE_COUNTER: "wrongBlockSequenceCounter",
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION: (
        "serviceNotSupportedInActiveSession"
    ),
}

ROUTINE_ID = 0xFF
ROUTINE_ERASE = 0x00
ALFID_4_4 = 0x44
MAX_BLOCK_LENGTH_FORMAT_IDENTIFIER = 0x20

#: 감독관이 쓰는 규칙 키 — 부정 응답의 원인을 가리킨다.
RULE_SESSION = "session"
RULE_SECURITY = "security"
RULE_FORMAT = "format"
RULE_SEQUENCE = "sequence"
RULE_ADDR_RANGE = "addr_range"
RULE_LENGTH_RANGE = "length_range"
RULE_ALIGNMENT = "alignment"
RULE_BSC = "bsc_wrong"
RULE_CHECKSUM = "checksum"
RULE_KEY = "invalid_key"

#: 미분류 응답 불일치 센티널 — 정상 운용에서는 0건이어야 한다.
UNCLASSIFIED_REASON = "unclassified_mismatch"

FLASH_INIT = b"\xff" * APP_SIZE


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    ACCESS = "ACCESS"
    ADDRESS = "ADDRESS"
    BSC = "BSC"
    LENGTH = "LENGTH"
    FLOW = "FLOW"
    DATA = "DATA"
    NVM = "NVM"
    NRC = "NRC"


#: 감독관 합성 결함 코드(E8xx) — 접근 E81x · 주소 E82x · BSC E83x · 길이 E84x
#: · 흐름 E85x · 데이터 E86x · NVM E87x · NRC E88x · 미분류 E8FF.
class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리)."""

    UNAUTHORIZED_SESSION_REQUEST = 0xE811
    ADDR_OUT_OF_RANGE_ACCEPTED = 0xE821
    LENGTH_OUT_OF_RANGE_ACCEPTED = 0xE822
    ALIGNMENT_VIOLATION_ACCEPTED = 0xE823
    BSC_SKIP_ACCEPTED = 0xE831
    BSC_DUPLICATE_REJECTED = 0xE832
    BSC_WRAP_ERROR = 0xE833
    MAX_BLOCK_LENGTH_EXCEEDED = 0xE841
    TRANSFER_EXIT_EARLY_ACCEPTED = 0xE851
    RESEND_OFFSET_MISMATCH = 0xE861
    CHECKSUM_FAIL_ACCEPTED = 0xE862
    FLASH_WRITE_BITFLIP_UNDETECTED = 0xE863
    INCOMPLETE_FLAG_MISSING = 0xE871
    NRC_MAPPING_ERROR = 0xE881
    UNCLASSIFIED_MISMATCH = 0xE8FF


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "unauthorized_session_request": int(
        FaultCode.UNAUTHORIZED_SESSION_REQUEST
    ),
    "addr_out_of_range_accepted": int(FaultCode.ADDR_OUT_OF_RANGE_ACCEPTED),
    "length_out_of_range_accepted": int(
        FaultCode.LENGTH_OUT_OF_RANGE_ACCEPTED
    ),
    "alignment_violation_accepted": int(
        FaultCode.ALIGNMENT_VIOLATION_ACCEPTED
    ),
    "bsc_skip_accepted": int(FaultCode.BSC_SKIP_ACCEPTED),
    "bsc_duplicate_rejected": int(FaultCode.BSC_DUPLICATE_REJECTED),
    "bsc_wrap_error": int(FaultCode.BSC_WRAP_ERROR),
    "max_block_length_exceeded": int(FaultCode.MAX_BLOCK_LENGTH_EXCEEDED),
    "transfer_exit_early_accepted": int(
        FaultCode.TRANSFER_EXIT_EARLY_ACCEPTED
    ),
    "resend_offset_mismatch": int(FaultCode.RESEND_OFFSET_MISMATCH),
    "checksum_fail_accepted": int(FaultCode.CHECKSUM_FAIL_ACCEPTED),
    "flash_write_bitflip_undetected": int(
        FaultCode.FLASH_WRITE_BITFLIP_UNDETECTED
    ),
    "incomplete_flag_missing": int(FaultCode.INCOMPLETE_FLAG_MISSING),
    "nrc_mapping_error": int(FaultCode.NRC_MAPPING_ERROR),
    UNCLASSIFIED_REASON: int(FaultCode.UNCLASSIFIED_MISMATCH),
}

FAULT_LABELS: dict[str, str] = {
    "unauthorized_session_request": (
        "프로그래밍 세션·보안 잠금 없이 0x34 수락"
    ),
    "addr_out_of_range_accepted": "범위 밖 0x34 주소 수락",
    "length_out_of_range_accepted": "영역을 넘는 0x34 길이 수락",
    "alignment_violation_accepted": "정렬 위반 0x34 주소·길이 수락",
    "bsc_skip_accepted": "건너뛴 블록 시퀀스 카운터 수락",
    "bsc_duplicate_rejected": "재전송 중복 BSC를 73으로 거부",
    "bsc_wrap_error": "0xFF 뒤 0x00 대신 0x01 기대(래핑 오류)",
    "max_block_length_exceeded": "maxNumberOfBlockLength 초과 블록 수락",
    "transfer_exit_early_accepted": "미완 전송 0x37 조기 수락",
    "resend_offset_mismatch": "73 뒤 재전송 블록 쓰기 오프셋 어긋남",
    "checksum_fail_accepted": "CRC 불일치 이미지 0x37 수락·유효 표시",
    "flash_write_bitflip_undetected": (
        "쓰기 비트 반전을 버퍼 CRC로 통과시킴"
    ),
    "incomplete_flag_missing": (
        "전원 차단 뒤 미완 플래그 없이 부분 이미지 부팅"
    ),
    "nrc_mapping_error": "부정 응답 코드 매핑 오답(31→12·73→22)",
    UNCLASSIFIED_REASON: "분류되지 않은 응답 불일치(미발생 센티널)",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "unauthorized_session_request": str(Domain.ACCESS),
    "addr_out_of_range_accepted": str(Domain.ADDRESS),
    "length_out_of_range_accepted": str(Domain.ADDRESS),
    "alignment_violation_accepted": str(Domain.ADDRESS),
    "bsc_skip_accepted": str(Domain.BSC),
    "bsc_duplicate_rejected": str(Domain.BSC),
    "bsc_wrap_error": str(Domain.BSC),
    "max_block_length_exceeded": str(Domain.LENGTH),
    "transfer_exit_early_accepted": str(Domain.FLOW),
    "resend_offset_mismatch": str(Domain.DATA),
    "checksum_fail_accepted": str(Domain.DATA),
    "flash_write_bitflip_undetected": str(Domain.DATA),
    "incomplete_flag_missing": str(Domain.NVM),
    "nrc_mapping_error": str(Domain.NRC),
    UNCLASSIFIED_REASON: str(Domain.NRC),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "addr_range_skip",
    "length_range_skip",
    "align_skip",
    "access_gate_skip",
    "bsc_skip_allow",
    "bsc_dup_reject",
    "bsc_wrap_expect_01",
    "maxlen_skip",
    "resend_offset",
    "exit_early_allow",
    "crc_skip",
    "bitflip_block100",
    "incomplete_flag_skip",
    "nrc_swap",
    "wear_amplify",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


# ── 결정론 PRNG · 시드 · 키 · 이미지 ────────────────────────────────────────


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
    """합성 4바이트 시드 — 시행 시드에서 파생한다(0x27 자체는 #15 주제)."""
    mix = (
        trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)
    ) & MASK64
    return SplitMix64(mix).next_u64() & MASK32


def derive_key(seed: int) -> int:
    """합성 시드 → 키 파생(좌회전 7비트 + XOR)."""
    x = (seed ^ 0xA5A55A5A) & MASK32
    x = ((x << 7) | (x >> 25)) & MASK32
    return (x ^ 0x5A5A5A5A) & MASK32


def _fill_bytes(seed: int, count: int) -> bytes:
    """SplitMix64 스트림에서 바이트 count 개를 결정론적으로 뽑는다."""
    out = bytearray()
    x = seed & MASK64
    while len(out) < count:
        x = (x + 0x9E3779B97F4A7C15) & MASK64
        z = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        out += (z ^ (z >> 31)).to_bytes(8, "big")
    return bytes(out[:count])


def make_image(size: int, trial_seed: int) -> bytes:
    """가상 이미지 — 앞 size-4 바이트 본문 + 뒤 4바이트 CRC-32(빅엔디언)."""
    body = _fill_bytes(trial_seed ^ 0x1A2B3C4D5E6F7788, size - 4)
    crc = zlib.crc32(body) & MASK32
    return body + crc.to_bytes(4, "big")


def corrupt_image(image: bytes) -> bytes:
    """마지막 CRC 바이트 하나를 반전한 불량 이미지."""
    return image[:-1] + bytes([image[-1] ^ 0x01])


def image_crc_hex(image: bytes) -> str:
    """이미지가 담은 CRC-32 값(뒤 4바이트)의 16진 표기."""
    return image[-4:].hex().upper()


def bsc_sequence(index: int) -> int:
    """블록 번호(1부터)의 블록 시퀀스 카운터 — 0xFF 다음은 0x00."""
    return index & 0xFF


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def req_session(sub: int) -> bytes:
    return bytes([SID_DIAG_SESSION_CONTROL, sub])


def req_reset() -> bytes:
    return bytes([SID_ECU_RESET, 0x01])


def req_seed() -> bytes:
    return bytes([SID_SECURITY_ACCESS, 0x01])


def req_key(key: int) -> bytes:
    return bytes([SID_SECURITY_ACCESS, 0x02]) + key.to_bytes(4, "big")


def req_erase() -> bytes:
    return bytes(
        [SID_ROUTINE_CONTROL, 0x01, ROUTINE_ID, ROUTINE_ERASE]
    )


def req_download(address: int, size: int, alfid: int = ALFID_4_4) -> bytes:
    addr_len = (alfid >> 4) & 0x0F
    size_len = alfid & 0x0F
    out = bytearray([SID_REQUEST_DOWNLOAD, 0x00, alfid])
    if addr_len:
        out += address.to_bytes(addr_len, "big")
    if size_len:
        out += size.to_bytes(size_len, "big")
    return bytes(out)


def req_transfer(bsc: int, data: bytes) -> bytes:
    return bytes([SID_TRANSFER_DATA, bsc]) + data


def req_exit() -> bytes:
    return bytes([SID_REQUEST_TRANSFER_EXIT])


# ── 가상 ECU(기준 모드·결함 주입 공용) ──────────────────────────────────────


@dataclass
class Transfer:
    """진행 중인 다운로드 전송 상태."""

    address: int
    size: int
    received: int = 0
    bsc_next: int = 0x01
    last_accepted: int | None = None
    suspended: bool = False

    def as_tuple(
        self,
    ) -> tuple[int, int, int, int, int | None, bool]:
        return (
            self.address,
            self.size,
            self.received,
            self.bsc_next,
            self.last_accepted,
            self.suspended,
        )


class ProgrammingEcu:
    """가상 재프로그래밍 대상 ECU — 결함 스위치가 비어 있으면 기준 ECU 다.

    NVM 상태(app_valid · prog_in_progress · flash)와 휘발성 상태(session ·
    unlocked · transfer)를 나눠 들고, 부팅 판정은 `app_valid and not
    prog_in_progress`일 때만 app 이다.
    """

    def __init__(self, trial_seed: int) -> None:
        self.trial_seed = trial_seed
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed: int | None = None
        self.unlock_seq = 0
        self.transfer: Transfer | None = None
        self.flash = bytearray(FLASH_INIT)
        self.app_valid = True
        self.prog_in_progress = False
        self.boot_mode = "app"
        self.last_rule: str | None = None
        self.erase_count = 0
        self.wear = 0
        self.received_buffer = bytearray()

    # ── 상태 관측 ──
    def state_key(self) -> tuple[object, ...]:
        """수렴 판정용 상태 서명 — 부팅 모드·마모는 제외한다."""
        tr = self.transfer
        tr_key = None if tr is None else tr.as_tuple()
        return (
            self.session,
            self.unlocked,
            self.seed,
            tr_key,
            self.app_valid,
            self.prog_in_progress,
            self.unlock_seq,
            self.erase_count,
        )

    def _boot_target(self) -> str:
        if self.app_valid and not self.prog_in_progress:
            return "app"
        return "bootloader"

    def power_off(self) -> None:
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed = None
        self.transfer = None

    def power_on(self) -> None:
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed = None
        self.transfer = None
        self.boot_mode = self._boot_target()

    def _apply_reset(self) -> None:
        self.session = SESSION_DEFAULT
        self.unlocked = False
        self.seed = None
        self.transfer = None
        self.boot_mode = self._boot_target()

    # ── 부정 응답 ──
    def _neg(self, sid: int, nrc: int, rule: str) -> bytes:
        self.last_rule = rule
        return bytes([0x7F, sid, nrc])

    def _neg_range(self, sid: int, rule: str) -> bytes:
        """0x31(NRC) — nrc_swap 결함이면 0x12로 바꿔 보낸다."""
        if "nrc_swap" in self.faults:
            return self._neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED, rule)
        return self._neg(sid, NRC_REQUEST_OUT_OF_RANGE, rule)

    def _neg_bsc(self) -> bytes:
        """0x73(NRC) — nrc_swap 결함이면 0x22로 바꿔 보낸다."""
        if "nrc_swap" in self.faults:
            return self._neg(
                SID_TRANSFER_DATA, NRC_CONDITIONS_NOT_CORRECT, RULE_BSC
            )
        return self._neg(
            SID_TRANSFER_DATA,
            NRC_WRONG_BLOCK_SEQUENCE_COUNTER,
            RULE_BSC,
        )

    # ── 요청 처리 ──
    def request(self, req: bytes) -> bytes:
        self.last_rule = None
        sid = req[0]
        if sid == SID_DIAG_SESSION_CONTROL:
            return self._session_control(req)
        if sid == SID_ECU_RESET:
            return self._ecu_reset(req)
        if sid == SID_SECURITY_ACCESS:
            return self._security_access(req)
        if sid == SID_ROUTINE_CONTROL:
            return self._routine_control(req)
        if sid == SID_REQUEST_DOWNLOAD:
            return self._request_download(req)
        if sid == SID_TRANSFER_DATA:
            return self._transfer_data(req)
        if sid == SID_REQUEST_TRANSFER_EXIT:
            return self._request_transfer_exit(req)
        return self._neg(sid, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_FORMAT)

    def _session_control(self, req: bytes) -> bytes:
        if len(req) != 2:
            return self._neg(
                SID_DIAG_SESSION_CONTROL,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        sub = req[1]
        if sub not in SESSION_NAMES:
            return self._neg(
                SID_DIAG_SESSION_CONTROL,
                NRC_SUBFUNCTION_NOT_SUPPORTED,
                RULE_FORMAT,
            )
        self.session = sub
        self.unlocked = False
        self.seed = None
        self.transfer = None
        return bytes([0x50, sub])

    def _ecu_reset(self, req: bytes) -> bytes:
        if len(req) != 2 or req[1] != 0x01:
            return self._neg(
                SID_ECU_RESET, NRC_SUBFUNCTION_NOT_SUPPORTED, RULE_FORMAT
            )
        self._apply_reset()
        return bytes([0x51, 0x01])

    def _security_access(self, req: bytes) -> bytes:
        if len(req) < 2:
            return self._neg(
                SID_SECURITY_ACCESS,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        if self.session == SESSION_DEFAULT:
            return self._neg(
                SID_SECURITY_ACCESS,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
            )
        sub = req[1]
        if sub == 0x01 and len(req) == 2:
            seed = seed_for(self.trial_seed, 0)
            self.unlock_seq += 1
            self.seed = seed
            return bytes([0x67, 0x01]) + seed.to_bytes(4, "big")
        if sub == 0x02 and len(req) == 6:
            if self.seed is None:
                return self._neg(
                    SID_SECURITY_ACCESS,
                    NRC_REQUEST_SEQUENCE_ERROR,
                    RULE_SEQUENCE,
                )
            key = int.from_bytes(req[2:6], "big")
            if key == derive_key(self.seed):
                self.unlocked = True
                self.seed = None
                return bytes([0x67, 0x02])
            return self._neg(
                SID_SECURITY_ACCESS, NRC_INVALID_KEY, RULE_KEY
            )
        return self._neg(
            SID_SECURITY_ACCESS,
            NRC_SUBFUNCTION_NOT_SUPPORTED,
            RULE_FORMAT,
        )

    def _routine_control(self, req: bytes) -> bytes:
        if len(req) != 4:
            return self._neg(
                SID_ROUTINE_CONTROL,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        if req[1] != 0x01 or req[2] != ROUTINE_ID:
            return self._neg(
                SID_ROUTINE_CONTROL,
                NRC_SUBFUNCTION_NOT_SUPPORTED,
                RULE_FORMAT,
            )
        if self.session != SESSION_PROGRAMMING:
            return self._neg(
                SID_ROUTINE_CONTROL,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
            )
        if not self.unlocked:
            return self._neg(
                SID_ROUTINE_CONTROL,
                NRC_SECURITY_ACCESS_DENIED,
                RULE_SECURITY,
            )
        if req[3] != ROUTINE_ERASE:
            return self._neg(
                SID_ROUTINE_CONTROL,
                NRC_SUBFUNCTION_NOT_SUPPORTED,
                RULE_FORMAT,
            )
        self.transfer = None
        self.flash[:] = FLASH_INIT
        self.erase_count += 1
        if "wear_amplify" in self.faults:
            self.wear += WEAR_MULTIPLIER
        else:
            self.wear += 1
        if "incomplete_flag_skip" not in self.faults:
            self.app_valid = False
            self.prog_in_progress = True
        self.received_buffer = bytearray()
        return bytes([0x71, 0x01, ROUTINE_ID, ROUTINE_ERASE])

    def _request_download(self, req: bytes) -> bytes:
        faults = self.faults
        gate = "access_gate_skip" in faults
        if self.session != SESSION_PROGRAMMING and not gate:
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
            )
        if not self.unlocked and not gate:
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_SECURITY_ACCESS_DENIED,
                RULE_SECURITY,
            )
        if len(req) < 3:
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        dfi = req[1]
        alfid = req[2]
        addr_len = (alfid >> 4) & 0x0F
        size_len = alfid & 0x0F
        if dfi != 0 or not (1 <= addr_len <= 4 and 1 <= size_len <= 4):
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        if len(req) != 3 + addr_len + size_len:
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        if self.transfer is not None:
            return self._neg(
                SID_REQUEST_DOWNLOAD,
                NRC_REQUEST_SEQUENCE_ERROR,
                RULE_SEQUENCE,
            )
        address = int.from_bytes(req[3:3 + addr_len], "big")
        size = int.from_bytes(req[3 + addr_len:], "big")
        if "addr_range_skip" not in faults:
            if address < APP_BASE or address >= APP_END:
                return self._neg_range(
                    SID_REQUEST_DOWNLOAD, RULE_ADDR_RANGE
                )
        if "length_range_skip" not in faults:
            if size == 0 or address + size > APP_END:
                return self._neg_range(
                    SID_REQUEST_DOWNLOAD, RULE_LENGTH_RANGE
                )
        if "align_skip" not in faults:
            if address % ALIGN != 0 or size % ALIGN != 0:
                return self._neg_range(
                    SID_REQUEST_DOWNLOAD, RULE_ALIGNMENT
                )
        self.transfer = Transfer(address=address, size=size)
        self.received_buffer = bytearray()
        return bytes(
            [
                0x74,
                MAX_BLOCK_LENGTH_FORMAT_IDENTIFIER,
            ]
        ) + MAX_BLOCK_LENGTH.to_bytes(2, "big")

    def _write_flash(self, pos: int, payload: bytes) -> None:
        if pos < 0 or pos + len(payload) > APP_SIZE:
            return
        self.flash[pos:pos + len(payload)] = payload

    def _transfer_data(self, req: bytes) -> bytes:
        faults = self.faults
        gate = "access_gate_skip" in faults
        if self.session != SESSION_PROGRAMMING and not gate:
            return self._neg(
                SID_TRANSFER_DATA,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
            )
        if not self.unlocked and not gate:
            return self._neg(
                SID_TRANSFER_DATA,
                NRC_SECURITY_ACCESS_DENIED,
                RULE_SECURITY,
            )
        if self.transfer is None:
            return self._neg(
                SID_TRANSFER_DATA,
                NRC_REQUEST_SEQUENCE_ERROR,
                RULE_SEQUENCE,
            )
        if len(req) < 3:
            return self._neg(
                SID_TRANSFER_DATA,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        bsc = req[1]
        data = req[2:]
        dlen = len(data)
        too_long = "maxlen_skip" not in faults and len(req) > MAX_BLOCK_LENGTH
        if dlen == 0 or too_long:
            return self._neg(
                SID_TRANSFER_DATA,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        tr = self.transfer
        if bsc == tr.last_accepted:
            if "bsc_dup_reject" in faults:
                tr.suspended = True
                return self._neg_bsc()
            return bytes([0x76, bsc])
        if bsc != tr.bsc_next and "bsc_skip_allow" not in faults:
            tr.suspended = True
            return self._neg_bsc()
        offset = tr.received
        if "resend_offset" in faults and tr.suspended:
            offset += dlen
        payload = data
        if "bitflip_block100" in faults and tr.received == BITFLIP_OFFSET:
            payload = bytes([data[0] ^ 0x01]) + data[1:]
        self._write_flash(tr.address - APP_BASE + offset, payload)
        self.received_buffer += data
        tr.received += dlen
        tr.last_accepted = bsc
        tr.suspended = False
        if "bsc_wrap_expect_01" in faults and bsc == BSC_WRAP_FROM:
            tr.bsc_next = 0x01
        else:
            tr.bsc_next = (bsc + 1) & 0xFF
        return bytes([0x76, bsc])

    def _request_transfer_exit(self, req: bytes) -> bytes:
        faults = self.faults
        gate = "access_gate_skip" in faults
        if len(req) != 1:
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_INCORRECT_MSG_LENGTH,
                RULE_FORMAT,
            )
        if self.session != SESSION_PROGRAMMING and not gate:
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
                RULE_SESSION,
            )
        if not self.unlocked and not gate:
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_SECURITY_ACCESS_DENIED,
                RULE_SECURITY,
            )
        tr = self.transfer
        if tr is None:
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_REQUEST_SEQUENCE_ERROR,
                RULE_SEQUENCE,
            )
        if tr.received != tr.size:
            if "exit_early_allow" in faults:
                self.transfer = None
                return bytes([0x77])
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_REQUEST_SEQUENCE_ERROR,
                RULE_SEQUENCE,
            )
        if "crc_skip" in faults:
            self.transfer = None
            self.app_valid = True
            self.prog_in_progress = False
            return bytes([0x77])
        if "bitflip_block100" in faults:
            image = bytes(self.received_buffer[:tr.size])
        else:
            start = tr.address - APP_BASE
            image = bytes(self.flash[start:start + tr.size])
        stored = int.from_bytes(image[tr.size - 4:tr.size], "big")
        computed = zlib.crc32(image[:tr.size - 4]) & MASK32
        self.transfer = None
        if computed != stored:
            return self._neg(
                SID_REQUEST_TRANSFER_EXIT,
                NRC_GENERAL_PROGRAMMING_FAILURE,
                RULE_CHECKSUM,
            )
        self.app_valid = True
        self.prog_in_progress = False
        return bytes([0x77])


# ── 응답 불일치 분류 ─────────────────────────────────────────────────────────


def classify_mismatch(
    sid: int,
    expected: bytes,
    actual: bytes,
    ref_rule: str | None,
    ref_bsc_next: int | None,
    ref_dup: bool,
) -> str:
    """기준 응답과 실제 응답의 차이를 감독관 사유 키로 분류한다."""
    exp_neg = expected[0] == 0x7F
    act_neg = actual[0] == 0x7F
    if exp_neg and act_neg and expected[2] != actual[2]:
        return "nrc_mapping_error"
    if sid == SID_REQUEST_DOWNLOAD and exp_neg and not act_neg:
        if ref_rule == RULE_ADDR_RANGE:
            return "addr_out_of_range_accepted"
        if ref_rule == RULE_LENGTH_RANGE:
            return "length_out_of_range_accepted"
        if ref_rule == RULE_ALIGNMENT:
            return "alignment_violation_accepted"
        if ref_rule in (RULE_SESSION, RULE_SECURITY):
            return "unauthorized_session_request"
        return UNCLASSIFIED_REASON
    if sid == SID_TRANSFER_DATA:
        if not exp_neg and act_neg:
            if ref_dup:
                return "bsc_duplicate_rejected"
            if ref_bsc_next == BSC_WRAP_TO:
                return "bsc_wrap_error"
            return UNCLASSIFIED_REASON
        if exp_neg and not act_neg:
            if ref_rule == RULE_BSC:
                return "bsc_skip_accepted"
            if ref_rule == RULE_FORMAT:
                return "max_block_length_exceeded"
            return UNCLASSIFIED_REASON
    if (
        sid == SID_REQUEST_TRANSFER_EXIT
        and exp_neg
        and not act_neg
    ):
        if ref_rule == RULE_SEQUENCE:
            return "transfer_exit_early_accepted"
        if ref_rule == RULE_CHECKSUM:
            return "checksum_fail_accepted"
        return UNCLASSIFIED_REASON
    return UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


class ReprogMonitor:
    """재프로그래밍 감독관 — 8개 도메인 불변식을 감시한다.

    기준 ECU(결함 스위치 없음)의 응답과 상태를 정답으로 두고, 실제 ECU 의
    응답·플래시·부팅 판정과 대조한다. 어긋난 관측은 사유 키로 기록해 래치하고,
    해당 도메인의 점검이 통과한 관측이 나오면 그 도메인의 래치를 해소한다.
    상태가 아직 어긋나 있는 동안의 후속 불일치는 cascade 로 묶어 같은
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
            self._clear_domain(t, domain)
        if converged:
            self.active_cause = None

    def active_domains(self) -> tuple[str, ...]:
        return tuple(sorted({FAULT_DOMAINS[k] for k in self.fault_counts}))
