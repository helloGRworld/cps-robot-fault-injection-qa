"""CAN FD 오류 프레임·ACK 오류·BUS_OFF — TEC/REC 상태 전이·ESI·29비트 중재 모델.

차량 SW QA #32. 실제 차량·ECU·CAN FD 컨트롤러·CANoe 없이 표준 라이브러리만으로
ISO 11898-1:2015 계열 CAN FD 오류 속박(error confinement)을 합성한다. 개인 학습용
합성 모델이며 인증 시험이나 상용 컨트롤러·실차 버스 실측이 아니다.

합성 규칙(ISO 11898-1 계열을 학습용으로 단순화):

  · TEC/REC — 송신 오류 TEC +8 · 수신 오류 REC +1(단, 오류 플래그 뒤 첫 비트가
    dominant 이면 REC +8) · 성공 송신 TEC −1 · 성공 수신 REC −1(REC > 127 이면
    127 로 내린다).
  · 상태 — TEC > 127 또는 REC > 127 이면 error passive, TEC > 255 이면 bus off.
    error passive 를 벗어나려면 TEC 와 REC 가 모두 127 이하여야 한다.
  · ESI — error passive 노드가 보내는 프레임의 ESI 비트는 1, error active 는 0.
  · 오류 플래그 — error active 노드는 dominant 6비트(active), error passive 노드는
    recessive 6비트(passive).
  · BUS_OFF 복구 — 128회의 「11연속 recessive 비트」(= 1,408비트, 500 kbit/s 에서
    2,816 µs)가 연속으로 쌓여야 복구한다. dominant 비트가 끼면 처음부터 다시 센다.
    복구하면 TEC·REC 를 0 으로 되돌린다. 복구 시점에 대기 중인 프레임을 바로 보낸다
    (합성 규약).
  · 확장 프레임(IDE=1) — SOF · 기본 ID 11비트 · SRR(1) · IDE(1) · 확장 ID 18비트 ·
    RRS(0) · FDF(1) · res(0) · BRS · ESI · DLC(4). 중재는 기본 ID 11비트 → SRR/IDE
    → 확장 ID 18비트 순서로 dominant(0)가 이긴다. 같은 기본 ID 면 표준 프레임(RRS=0)
    이 확장 프레임(SRR=1)을 이긴다.
  · CRC 폭 — 데이터 길이 ≤16바이트면 CRC-17, >16바이트면 CRC-21.
  · 프레임 비트·CRC·스터프 — 31편 `canfd_supervision.canfd_frame_model` 의 함수를
    그대로 위임한다(표준 프레임과 같은 규칙, 다항식 0x1685B · 0x102899).
"""

from __future__ import annotations

from dataclasses import dataclass

from experiments.vehicle_sw.canfd_supervision.canfd_frame_model import (
    CRC_POLY,
    DATA_BIT_US,
    DLC_TO_LEN,
    NOMINAL_BIT_US,
    PAD_BYTE,
    SplitMix64,
    crc_canfd,
    crc_field_bits,
    gray_decode3,
    seed_for,
    stuff_bits,
    stuff_count_bits,
    wilson_interval_pct,
)

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------

TEC_PASSIVE = 127
REC_PASSIVE = 127
TEC_BUSOFF = 255
TEC_STEP_UP = 8
REC_STEP_UP = 1
REC_STEP_UP_AFTER_FLAG = 8
REC_CLAMP = 127

BUSOFF_RECOVERY_SEQ = 128
BUSOFF_RECOVERY_SEQ_BITS = 11
BUSOFF_RECOVERY_TOTAL_BITS = BUSOFF_RECOVERY_SEQ * BUSOFF_RECOVERY_SEQ_BITS  # 1,408
BUSOFF_RECOVERY_US = BUSOFF_RECOVERY_TOTAL_BITS * NOMINAL_BIT_US  # 2,816.0
BUSOFF_RECOVERY_127_US = 127 * BUSOFF_RECOVERY_SEQ_BITS * NOMINAL_BIT_US  # 2,794.0

ERROR_FLAG_BITS = 6
ERROR_FLAG_ACTIVE = "active"
ERROR_FLAG_PASSIVE = "passive"

MODE_ACTIVE = "error_active"
MODE_PASSIVE = "error_passive"
MODE_BUSOFF = "bus_off"

# 꼬리 13비트 — CRC 구분자(1) · ACK 슬롯(0) · ACK 구분자(1) · EOF 7(1) · IFS 3(1).
TAIL_BITS: tuple[int, ...] = (1, 0, 1) + (1,) * 7 + (1,) * 3

# 검사 사유 우선순위 — 앞일수록 먼저 보고한다.
REASON_PRIORITY: tuple[str, ...] = (
    "ERROR_FLAG_POLARITY",
    "BUSOFF_RECOVERY_EARLY",
    "BUSOFF_RECOVERY_LATE",
    "BUSOFF_ENTRY_EARLY",
    "ESI_MISMATCH",
    "CRC_WIDTH_MISMATCH",
    "ARB_ID_MISMATCH",
    "ARB_ORDER_MISMATCH",
)


def reason_rank(reason: str) -> int:
    return REASON_PRIORITY.index(reason)


# ---------------------------------------------------------------------------
# 합성 프레임 정의
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FrameSpec:
    """합성 CAN FD 프레임 1종."""

    name: str
    can_id: int
    ext: bool
    dlc: int
    brs: int

    @property
    def data_len(self) -> int:
        return DLC_TO_LEN[self.dlc]


# 노드 A 표준 8바이트(BRS=0 · CRC-17), 노드 B 표준 24바이트(BRS=1 · CRC-21),
# 노드 C·D·E 확장 29비트 프레임(IDE=1) — CRC-17 경계와 CRC-21 을 모두 덮는다.
SPECS: dict[str, FrameSpec] = {
    "A210": FrameSpec("A210", 0x210, False, 8, 0),
    "B232": FrameSpec("B232", 0x232, False, 12, 1),
    "C_EXT16": FrameSpec("C_EXT16", 0x08400001, True, 10, 1),
    "D_EXT24": FrameSpec("D_EXT24", 0x08400002, True, 12, 1),
    "E_EXT8": FrameSpec("E_EXT8", 0x08440000, True, 8, 1),
    "S211": FrameSpec("S211", 0x211, False, 8, 0),
}


def default_payload(spec: FrameSpec) -> list[int]:
    seed = sum(ord(ch) for ch in spec.name)
    return [((seed * 7) + k * 29 + 11) & 0xFF for k in range(spec.data_len)]


def crc_width_for_len(data_len: int) -> int:
    """데이터 길이(바이트) → CRC 폭. ≤16바이트 CRC-17, >16바이트 CRC-21."""
    return 17 if data_len <= 16 else 21


def crc_width_for_dlc(dlc: int) -> int:
    return crc_width_for_len(DLC_TO_LEN[dlc & 0xF])


def int_to_bits(value: int, width: int) -> list[int]:
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def bytes_to_bits(data: list[int] | tuple[int, ...]) -> list[int]:
    out: list[int] = []
    for byte in data:
        out.extend(int_to_bits(byte & 0xFF, 8))
    return out


def std_header(can_id: int, brs: int, esi: int, dlc: int) -> list[int]:
    """표준 프레임 논리 헤더 22비트.

    SOF · ID 11 · RRS · IDE · FDF · res · BRS · ESI · DLC.
    """
    bits = [0]
    bits.extend(int_to_bits(can_id & 0x7FF, 11))
    bits.extend([0, 0, 1, 0, brs & 1, esi & 1])
    bits.extend(int_to_bits(dlc & 0xF, 4))
    return bits


def ext_header(can_id: int, brs: int, esi: int, dlc: int) -> list[int]:
    """확장 프레임 논리 헤더 41비트.

    SOF · 기본 ID 11 · SRR · IDE · 확장 ID 18 · RRS · FDF · res · BRS · ESI · DLC.
    """
    bits = [0]
    bits.extend(int_to_bits((can_id >> 18) & 0x7FF, 11))
    bits.extend([1, 1])  # SRR(1) · IDE(1)
    bits.extend(int_to_bits(can_id & 0x3FFFF, 18))
    bits.extend([0, 1, 0, brs & 1, esi & 1])  # RRS · FDF · res · BRS · ESI
    bits.extend(int_to_bits(dlc & 0xF, 4))
    return bits


def header_len(ext: bool) -> int:
    return 41 if ext else 22


def brs_bit_index(ext: bool) -> int:
    """논리 헤더 안 BRS 비트의 0-기반 위치(표준 16 · 확장 35)."""
    return header_len(ext) - 6


@dataclass(frozen=True)
class EncodedFrame:
    """합성 프레임 1개의 비트 열과 필드."""

    name: str
    bits: tuple[int, ...]
    bit_count: int
    stuff_count: int
    stuff_count_bits: tuple[int, ...]
    stuff_count_field: int
    crc: int
    crc_width: int
    duration_us: float
    brs: int
    esi: int
    dlc: int
    data_len: int
    ide: int
    base_id: int
    ext_id: int


def encode_frame(
    spec: FrameSpec,
    payload: list[int] | None = None,
    *,
    esi: int = 0,
    brs: int | None = None,
    dlc: int | None = None,
    crc_width: int | None = None,
    force_ide: int | None = None,
) -> EncodedFrame:
    """합성 CAN FD 프레임 1개(확장 프레임은 IDE=1)를 물리 비트 열로 만든다."""
    brs_v = spec.brs if brs is None else brs
    dlc_v = spec.dlc if dlc is None else dlc
    data_len = DLC_TO_LEN[dlc_v]
    width = crc_width_for_len(data_len) if crc_width is None else crc_width
    ide = (1 if spec.ext else 0) if force_ide is None else force_ide
    data = list(default_payload(spec) if payload is None else payload)[:data_len]
    if len(data) < data_len:
        data.extend([PAD_BYTE] * (data_len - len(data)))
    header = (
        ext_header(spec.can_id, brs_v, esi, dlc_v)
        if ide == 1
        else std_header(spec.can_id, brs_v, esi, dlc_v)
    )
    logical = header + bytes_to_bits(data)
    stuffed, positions = stuff_bits(logical)
    count = len(positions)
    sc = stuff_count_bits(count)
    crc = crc_canfd([*stuffed, *sc], width)
    field, _fsb_pos, _crc_pos = crc_field_bits(sc, int_to_bits(crc, width))
    bits = tuple([*stuffed, *field, *TAIL_BITS])
    n = len(bits)
    brs_idx = brs_bit_index(ide == 1)
    if brs_v == 1:
        nominal = (brs_idx + 1) + len(TAIL_BITS)
        data_bits = n - nominal
    else:
        nominal = n
        data_bits = 0
    duration = nominal * NOMINAL_BIT_US + data_bits * DATA_BIT_US
    return EncodedFrame(
        name=spec.name,
        bits=bits,
        bit_count=n,
        stuff_count=count,
        stuff_count_bits=tuple(sc),
        stuff_count_field=sum(b << (3 - i) for i, b in enumerate(sc[:3])),
        crc=crc,
        crc_width=width,
        duration_us=round(duration, 3),
        brs=brs_v,
        esi=esi,
        dlc=dlc_v,
        data_len=data_len,
        ide=ide,
        base_id=(spec.can_id >> 18) & 0x7FF if ide == 1 else spec.can_id & 0x7FF,
        ext_id=(spec.can_id & 0x3FFFF) if ide == 1 else 0,
    )


# ---------------------------------------------------------------------------
# 29비트 확장 ID 중재
# ---------------------------------------------------------------------------


def arb_bits(can_id: int, ext: bool) -> list[int]:
    """중재 비트 열(SOF 제외).

    기본 ID 11 + 표준 RRS·IDE, 또는 확장 SRR·IDE·ID 18.
    """
    base = ((can_id >> 18) & 0x7FF) if ext else (can_id & 0x7FF)
    bits = int_to_bits(base, 11)
    if ext:
        bits.extend([1, 1])
        bits.extend(int_to_bits(can_id & 0x3FFFF, 18))
    else:
        bits.extend([0, 0])
    return bits


@dataclass(frozen=True)
class ArbResult:
    """중재 1회의 결과 — 승자와 갈린 비트 위치(SOF 다음 1-기반)."""

    winner: str
    diff_bit: int
    field: str
    winner_id: str
    loser_id: str


def arbitrate(id_a: int, ext_a: bool, id_b: int, ext_b: bool) -> ArbResult:
    """두 프레임 비트별 중재 — dominant(0) 우선, 같은 기본 ID 면 표준 우선."""
    a = arb_bits(id_a, ext_a)
    b = arb_bits(id_b, ext_b)
    for position, (x, y) in enumerate(zip(a, b, strict=True), start=1):
        if x != y:
            if position <= 11:
                field = "base_id"
            elif position <= 13:
                field = "rrs_ide"
            else:
                field = "ext_id"
            if x == 0:
                return ArbResult("A", position, field, f"0x{id_a:X}", f"0x{id_b:X}")
            return ArbResult("B", position, field, f"0x{id_b:X}", f"0x{id_a:X}")
    return ArbResult("TIE", 0, "none", f"0x{id_a:X}", f"0x{id_b:X}")


def arbitrate_faulty(
    fault: str | None, id_a: int, ext_a: bool, id_b: int, ext_b: bool
) -> ArbResult:
    """결함 있는 중재기 — `ext_id_truncated` 는 확장 18비트를 보지 않는다."""
    if fault == "ext_id_truncated" and ext_a and ext_b:
        base_a = (id_a >> 18) & 0x7FF
        base_b = (id_b >> 18) & 0x7FF
        if base_a != base_b:
            return arbitrate(id_a, ext_a, id_b, ext_b)
        return ArbResult("B", 12, "rrs_ide", f"0x{id_b:X}", f"0x{id_a:X}")
    return arbitrate(id_a, ext_a, id_b, ext_b)


# ---------------------------------------------------------------------------
# 오류 속박 상태 기계 (TEC/REC · error passive · bus off)
# ---------------------------------------------------------------------------


@dataclass
class Confinement:
    """노드 1개의 CAN 오류 속박 상태와 결함 손잡이."""

    fault: str | None = None
    tec: int = 0
    rec: int = 0
    bus_off: bool = False
    ever_bus_off: bool = False

    def mode(self) -> str:
        if self.bus_off:
            return MODE_BUSOFF
        if self.fault == "passive_entry_at_127":
            if self.tec >= TEC_PASSIVE or self.rec >= REC_PASSIVE:
                return MODE_PASSIVE
        elif self.fault == "passive_exit_ignores_rec":
            if self.tec > TEC_PASSIVE:
                return MODE_PASSIVE
        else:
            if self.tec > TEC_PASSIVE or self.rec > REC_PASSIVE:
                return MODE_PASSIVE
        return MODE_ACTIVE

    def is_passive(self) -> bool:
        return self.mode() == MODE_PASSIVE

    def esi(self) -> int:
        return 1 if self.is_passive() else 0

    def error_flag(self) -> str:
        if self.fault == "error_flag_passive_active":
            return ERROR_FLAG_ACTIVE
        return ERROR_FLAG_PASSIVE if self.is_passive() else ERROR_FLAG_ACTIVE

    def _enter_bus_off(self) -> None:
        self.bus_off = True
        self.ever_bus_off = True

    def on_tx_error(self, kind: str = "bit") -> None:
        """송신 오류 — 표준 TEC +8. `ack_error_uncounted` 는 ACK 오류를 세지 않는다."""
        if self.bus_off:
            return
        if self.fault == "ack_error_uncounted" and kind == "ack":
            inc = 0
        elif self.fault == "tec_step_1":
            inc = 1
        else:
            inc = TEC_STEP_UP
        self.tec += inc
        if self.fault == "busoff_at_255":
            if self.tec >= TEC_BUSOFF:
                self._enter_bus_off()
        elif self.tec > TEC_BUSOFF:
            self._enter_bus_off()

    def on_tx_ok(self) -> None:
        if self.bus_off:
            return
        if self.fault == "tec_no_decay":
            return
        if self.tec > 0:
            self.tec -= 1

    def on_rx_error(self, after_flag: bool = False) -> None:
        """수신 오류 — REC +1(오류 플래그 뒤 첫 비트 dominant 예외는 +8)."""
        if self.bus_off:
            return
        if self.fault == "rec_step_8":
            self.rec += 8
        elif self.fault == "rec_step_2":
            self.rec += 2
        else:
            self.rec += REC_STEP_UP_AFTER_FLAG if after_flag else REC_STEP_UP

    def on_rx_ok(self) -> None:
        """성공 수신 — REC > 127 이면 127 로 내리고, 아니면 −1."""
        if self.bus_off:
            return
        if self.rec > REC_PASSIVE:
            self.rec = REC_CLAMP
        elif self.rec > 0:
            self.rec -= 1

    def recovery_threshold_bits(self) -> int | None:
        """BUS_OFF 복구에 필요한 연속 recessive 비트 수 — 표준 1,408."""
        if self.fault == "busoff_no_recovery":
            return None
        if self.fault == "busoff_recovery_127":
            return (BUSOFF_RECOVERY_SEQ - 1) * BUSOFF_RECOVERY_SEQ_BITS
        return BUSOFF_RECOVERY_TOTAL_BITS

    def recover(self) -> None:
        """BUS_OFF 복구 — 128×11 recessive 뒤 error active, TEC·REC 는 0 으로."""
        self.bus_off = False
        if self.fault == "busoff_no_reset":
            return
        self.tec = 0
        self.rec = 0


def wilson(successes: int, total: int) -> tuple[float, float]:
    return wilson_interval_pct(successes, total)


def splitmix(seed: int, salt: int = 0) -> SplitMix64:
    return SplitMix64(seed_for(seed, salt))


__all__ = [
    "BUSOFF_RECOVERY_127_US",
    "BUSOFF_RECOVERY_SEQ",
    "BUSOFF_RECOVERY_SEQ_BITS",
    "BUSOFF_RECOVERY_TOTAL_BITS",
    "BUSOFF_RECOVERY_US",
    "CRC_POLY",
    "DATA_BIT_US",
    "DLC_TO_LEN",
    "ERROR_FLAG_ACTIVE",
    "ERROR_FLAG_BITS",
    "ERROR_FLAG_PASSIVE",
    "MODE_ACTIVE",
    "MODE_BUSOFF",
    "MODE_PASSIVE",
    "NOMINAL_BIT_US",
    "PAD_BYTE",
    "REC_CLAMP",
    "REC_PASSIVE",
    "REC_STEP_UP",
    "REC_STEP_UP_AFTER_FLAG",
    "REASON_PRIORITY",
    "SPECS",
    "SplitMix64",
    "TAIL_BITS",
    "TEC_BUSOFF",
    "TEC_PASSIVE",
    "TEC_STEP_UP",
    "ArbResult",
    "Confinement",
    "EncodedFrame",
    "FrameSpec",
    "arb_bits",
    "arbitrate",
    "arbitrate_faulty",
    "bytes_to_bits",
    "crc_width_for_dlc",
    "crc_width_for_len",
    "default_payload",
    "encode_frame",
    "ext_header",
    "gray_decode3",
    "header_len",
    "int_to_bits",
    "reason_rank",
    "splitmix",
    "std_header",
    "wilson",
]
