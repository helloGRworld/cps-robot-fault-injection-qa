"""CAN FD 프레임 감독 모델 — BRS·ESI·DLC·패딩·CRC-17/21·스터프 카운트.

차량 SW QA #31. 실제 차량·ECU·CAN FD 컨트롤러·CANoe 없이 표준 라이브러리만으로
ISO 11898-1:2015 계열 CAN FD 프레임 구조를 합성한다. 개인 학습용 합성 모델이며
인증 시험이나 상용 컨트롤러 실측이 아니다.

합성 프레임(ISO CAN FD 구조를 단순화한 학습용 규칙):

  · SOF(0) · 11비트 ID · RRS(0) · IDE(0) · FDF(1) · res(0) · BRS · ESI · DLC(4) ·
    DATA(DLC→길이 표) — SOF 부터 데이터 끝까지 동적 스터프(5연속 동일 비트 뒤
    반대 비트).
  · CRC 필드 — 스터프 카운트 3비트 그레이 코드 + 짝수 패리티 1비트 → 고정 스터프 1비트 →
    CRC(데이터 길이 ≤16바이트면 17비트, >16바이트면 21비트, 4비트마다 + 마지막 비트 뒤
    고정 스터프 비트). 고정 스터프 비트는 앞 비트의 반대값이다.
  · CRC 입력 — 동적 스터프 비트를 포함한 SOF~데이터 실제 비트 + 스터프 카운트 4비트.
    고정 스터프 비트는 입력에서 뺀다. 초기값은 최상위 비트만 1(0x10000 · 0x100000),
    출력 반전·최종 XOR 없음.
  · CRC 다항식 — CRC-17 0x1685B · CRC-21 0x102899.
  · 꼬리 — CRC 구분자(1) · ACK 슬롯(0) · ACK 구분자(1) · EOF 7비트(1) · IFS 3비트(1).
  · DLC→데이터 길이 — 0~8 → 0~8바이트 · 9~15 → 12·16·20·24·32·48·64바이트.
  · 패딩 — 메시지 설정의 payload_len 을 넘는 데이터 바이트는 0xAA 로 채운다(합성 규약).

프레임 시간: 중재 구간(SOF~BRS)과 꼬리는 500 kbit/s(2.0 µs/비트), BRS=1 이면 ESI 부터
CRC 필드 끝까지 2 Mbit/s(0.5 µs/비트) — 구간별 비트 수로 계산한다.

수신 감독기(FrameSupervisor)는 물리 비트에서 동적 스터프를 풀고, 스터프 카운트·고정
스터프·CRC·ESI(노드별 오류 카운터 거울 > 127 이면 1 기대)·BRS·DLC·패딩·롤링 카운터·
프레임 시간 예산을 검사한다. 검사 사유는 REASON_PRIORITY 순서로 정렬한다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

MASK64 = (1 << 64) - 1

# DLC 4비트 → 데이터 길이(바이트), ISO 11898-1 CAN FD.
DLC_TO_LEN: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)

# CAN FD CRC 다항식(폭 → 다항식)과 초기 레지스터(최상위 비트만 1).
CRC_POLY: dict[int, int] = {17: 0x1685B, 21: 0x102899}
CRC_INIT: dict[int, int] = {17: 0x10000, 21: 0x100000}

# 합성 패딩 바이트.
PAD_BYTE = 0xAA

# 비트 시간(µs) — 중재 500 kbit/s · 데이터 2 Mbit/s.
NOMINAL_BIT_US = 2.0
DATA_BIT_US = 0.5

# CRC 구분자 · ACK 슬롯 · ACK 구분자 · EOF(7) · IFS(3).
TAIL_BITS: tuple[int, ...] = (1, 0, 1) + (1,) * 7 + (1,) * 3

# 검사 사유 우선순위 — 앞일수록 먼저 보고한다.
REASON_PRIORITY: tuple[str, ...] = (
    "STUFF_ERROR",
    "FORM_ERROR",
    "FIXED_STUFF_ERROR",
    "STUFF_PARITY_ERROR",
    "STUFF_COUNT_MISMATCH",
    "CRC_MISMATCH",
    "ESI_MISMATCH",
    "BRS_MISMATCH",
    "DLC_MISMATCH",
    "PADDING_ERROR",
    "COUNTER_ERROR",
    "FRAME_TOO_LONG",
    "UNKNOWN_ID",
)

# 버스 오류로 세는 사유 — 노드 송신 오류 카운터(TEC)를 +8 한다.
BUS_ERROR_REASONS: frozenset[str] = frozenset({
    "STUFF_ERROR",
    "FORM_ERROR",
    "FIXED_STUFF_ERROR",
    "STUFF_PARITY_ERROR",
    "STUFF_COUNT_MISMATCH",
    "CRC_MISMATCH",
})

# TEC > ERROR_PASSIVE_TEC 이면 송신 노드가 error passive → ESI=1.
ERROR_PASSIVE_TEC = 127
TEC_STEP_UP = 8


@dataclass(frozen=True)
class MessageConfig:
    """합성 메시지 1종의 설정 — ID·주기·페이로드·DLC·BRS·CRC 폭·시간 예산."""

    name: str
    can_id: int
    node: str
    period_ms: int
    offsets_ms: tuple[int, ...]
    payload_len: int
    dlc: int
    brs: int
    crc_width: int
    max_frame_us: float


# 4개 메시지 — CRC-17(≤16바이트)과 CRC-21(>16바이트) 경계, DLC 10·12·13 패딩을 덮는다.
MESSAGES: tuple[MessageConfig, ...] = (
    MessageConfig(
        name="M210",
        can_id=0x210,
        node="A",
        period_ms=50,
        offsets_ms=(0, 50),
        payload_len=8,
        dlc=8,
        brs=0,
        crc_width=17,
        max_frame_us=400.0,
    ),
    MessageConfig(
        name="M221",
        can_id=0x221,
        node="A",
        period_ms=100,
        offsets_ms=(10,),
        payload_len=13,
        dlc=10,
        brs=1,
        crc_width=17,
        max_frame_us=220.0,
    ),
    MessageConfig(
        name="M232",
        can_id=0x232,
        node="B",
        period_ms=100,
        offsets_ms=(30,),
        payload_len=24,
        dlc=12,
        brs=1,
        crc_width=21,
        max_frame_us=260.0,
    ),
    MessageConfig(
        name="M243",
        can_id=0x243,
        node="B",
        period_ms=100,
        offsets_ms=(70,),
        payload_len=30,
        dlc=13,
        brs=1,
        crc_width=21,
        max_frame_us=300.0,
    ),
)

MESSAGE_BY_ID: dict[int, MessageConfig] = {m.can_id: m for m in MESSAGES}
MESSAGE_INDEX: dict[int, int] = {m.can_id: i for i, m in enumerate(MESSAGES)}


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


def seed_for(trial_seed: int, salt: int = 0) -> int:
    """시행 시드에서 파생한 결정론 스트림 시드."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64()


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total)) / denom
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def _bits_to_int(bits: Sequence[int]) -> int:
    value = 0
    for b in bits:
        value = (value << 1) | (b & 1)
    return value


def _int_to_bits(value: int, width: int) -> list[int]:
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def bytes_to_bits(data: Sequence[int]) -> list[int]:
    """바이트 열 → 비트 열(MSB 먼저)."""
    out: list[int] = []
    for byte in data:
        out.extend(_int_to_bits(byte & 0xFF, 8))
    return out


def gray_encode3(value: int) -> int:
    """3비트 그레이 코드(0~7)."""
    n = value & 0x7
    return n ^ (n >> 1)


def gray_decode3(code: int) -> int:
    """3비트 그레이 코드 → 이진수(0~7)."""
    g = code & 0x7
    b = g ^ (g >> 1)
    return (b ^ (b >> 2)) & 0x7


def stuff_count_bits(
    count: int, delta: int = 0, parity_flip: bool = False
) -> list[int]:
    """스터프 카운트 4비트 — 그레이 3비트 + 짝수 패리티 1비트."""
    g = gray_encode3((count + delta) & 0x7)
    bits = [(g >> 2) & 1, (g >> 1) & 1, g & 1]
    parity = bits[0] ^ bits[1] ^ bits[2]
    if parity_flip:
        parity ^= 1
    return [*bits, parity]


def crc_canfd(
    bits: Sequence[int],
    width: int,
    *,
    poly: int | None = None,
    init: int | None = None,
) -> int:
    """CAN FD CRC — 비트 열을 MSB 먼저 처리, 초기값 최상위 비트만 1."""
    p = CRC_POLY[width] if poly is None else poly
    reg = CRC_INIT[width] if init is None else init
    mask = (1 << width) - 1
    top = 1 << (width - 1)
    for b in bits:
        nxt = (b & 1) ^ (1 if reg & top else 0)
        reg = (reg << 1) & mask
        if nxt:
            reg ^= p
    return reg


def stuff_bits(bits: Sequence[int]) -> tuple[list[int], list[int]]:
    """동적 스터프 — 5연속 동일 비트 뒤 반대 비트 삽입, 스터프 비트 위치 반환."""
    stuffed: list[int] = []
    positions: list[int] = []
    last = -1
    run = 0
    for b in bits:
        stuffed.append(b)
        if b == last:
            run += 1
        else:
            last = b
            run = 1
        if run == 5:
            sb = 1 - b
            positions.append(len(stuffed))
            stuffed.append(sb)
            last = sb
            run = 1
    return stuffed, positions


def logical_header(can_id: int, brs: int, esi: int, dlc: int) -> list[int]:
    """SOF~DLC 논리 비트 22개 — SOF(1)·ID(11)·RRS·IDE·FDF·res·BRS·ESI·DLC(4)."""
    bits = [0]
    bits.extend(_int_to_bits(can_id & 0x7FF, 11))
    bits.extend([0, 0, 1, 0, brs & 1, esi & 1])
    bits.extend(_int_to_bits(dlc & 0xF, 4))
    return bits


def crc_field_bits(
    sc: Sequence[int], crc_bits: Sequence[int]
) -> tuple[list[int], list[int], list[int]]:
    """CRC 필드 — 스터프 카운트 4 + 고정 스터프 + CRC(4비트마다·마지막 뒤 고정 스터프).

    반환: (필드 비트, 고정 스터프 위치 목록, CRC 비트 위치 목록) — 필드 안 상대 위치.
    """
    out: list[int] = list(sc)
    fsb_pos: list[int] = []
    crc_pos: list[int] = []
    prev = out[-1]
    out.append(1 - prev)
    fsb_pos.append(len(out) - 1)
    prev = out[-1]
    last = len(crc_bits)
    for index, bit in enumerate(crc_bits, start=1):
        crc_pos.append(len(out))
        out.append(bit)
        prev = bit
        if index % 4 == 0 or index == last:
            out.append(1 - prev)
            fsb_pos.append(len(out) - 1)
            prev = out[-1]
    return out, fsb_pos, crc_pos


def encode_frame(
    cfg: MessageConfig,
    payload: Sequence[int],
    *,
    brs: int | None = None,
    esi: int = 0,
    dlc: int | None = None,
    pad_byte: int = PAD_BYTE,
    crc_width: int | None = None,
    crc_poly: int | None = None,
    stuff_count_delta: int = 0,
    parity_flip: bool = False,
    stuff_flip_index: int | None = None,
    fixed_stuff_flip_index: int | None = None,
    crc_flip_index: int | None = None,
) -> tuple[int, ...]:
    """합성 CAN FD 프레임 1개를 물리 비트 열로 만든다(결함 손잡이 포함)."""
    brs_v = cfg.brs if brs is None else brs
    dlc_v = cfg.dlc if dlc is None else dlc
    width = cfg.crc_width if crc_width is None else crc_width
    data_len = DLC_TO_LEN[dlc_v]
    data = list(payload[:data_len])
    if len(data) < data_len:
        data.extend([pad_byte] * (data_len - len(data)))
    header = logical_header(cfg.can_id, brs_v, esi, dlc_v)
    logical = header + bytes_to_bits(data)
    stuffed, positions = stuff_bits(logical)
    count = len(positions)
    if stuff_flip_index is not None and len(positions) > stuff_flip_index:
        stuffed[positions[stuff_flip_index]] ^= 1
    sc = stuff_count_bits(count, delta=stuff_count_delta, parity_flip=parity_flip)
    crc = crc_canfd([*stuffed, *sc], width, poly=crc_poly)
    crc_bits = _int_to_bits(crc, width)
    field, fsb_pos, crc_pos = crc_field_bits(sc, crc_bits)
    body_len = len(stuffed)
    bits = [*stuffed, *field, *TAIL_BITS]
    if fixed_stuff_flip_index is not None and len(fsb_pos) > fixed_stuff_flip_index:
        bits[body_len + fsb_pos[fixed_stuff_flip_index]] ^= 1
    if crc_flip_index is not None and len(crc_pos) > crc_flip_index:
        bits[body_len + crc_pos[crc_flip_index]] ^= 1
    return tuple(bits)


@dataclass
class ParsedFrame:
    """물리 비트에서 읽은 프레임 필드와 구조 검사 결과."""

    stuff_ok: bool
    form_ok: bool
    fsb_ok: bool
    parity_ok: bool
    stuff_count_ok: bool
    crc_ok: bool
    can_id: int
    brs: int
    esi: int
    dlc: int
    data: bytes
    stuff_count_actual: int
    stuff_count_field: int
    crc_received: int
    crc_calc: int
    crc_width: int
    duration_us: float
    bit_count: int


def parse_frame(bits: Sequence[int]) -> ParsedFrame:
    """물리 비트 열을 풀어 필드와 구조(스터프·형식·고정 스터프·CRC)를 검사한다."""
    n = len(bits)
    logical: list[int] = []
    i = 0
    run = 0
    last = -1
    stuff_count = 0
    stuff_ok = True
    form_ok = True
    brs_phys: int | None = None
    total: int | None = None
    while i < n:
        if total is not None and len(logical) >= total:
            break
        b = bits[i]
        if run == 5:
            if b != 1 - last:
                stuff_ok = False
                break
            stuff_count += 1
            last = b
            run = 1
            i += 1
            continue
        logical.append(b)
        if len(logical) == 17:
            brs_phys = i
        if b == last:
            run += 1
        else:
            last = b
            run = 1
        if len(logical) == 22:
            total = 22 + 8 * DLC_TO_LEN[_bits_to_int(logical[18:22])]
        i += 1
    if stuff_ok and total is not None and len(logical) >= total and run == 5:
        if i < n:
            if bits[i] != 1 - last:
                stuff_ok = False
            else:
                stuff_count += 1
            i += 1
        else:
            form_ok = False
    body_len = i

    if len(logical) < 22:
        return ParsedFrame(
            stuff_ok=stuff_ok,
            form_ok=False,
            fsb_ok=True,
            parity_ok=True,
            stuff_count_ok=True,
            crc_ok=False,
            can_id=0,
            brs=0,
            esi=0,
            dlc=0,
            data=b"",
            stuff_count_actual=stuff_count,
            stuff_count_field=-1,
            crc_received=0,
            crc_calc=0,
            crc_width=0,
            duration_us=n * NOMINAL_BIT_US,
            bit_count=n,
        )

    can_id = _bits_to_int(logical[1:12])
    rrs, ide, fdf, res = logical[12], logical[13], logical[14], logical[15]
    brs, esi = logical[16], logical[17]
    dlc = _bits_to_int(logical[18:22])
    data_len = DLC_TO_LEN[dlc]
    need = 22 + 8 * data_len
    data_bits = logical[22:need]
    if len(data_bits) < 8 * data_len:
        form_ok = False
        data_bits = [*data_bits, *([0] * (8 * data_len - len(data_bits)))]
    data = bytes(_bits_to_int(data_bits[k : k + 8]) for k in range(0, 8 * data_len, 8))
    if (rrs, ide, fdf, res) != (0, 0, 1, 0) or logical[0] != 0:
        form_ok = False

    width = 17 if data_len <= 16 else 21
    pos = body_len
    sc4: list[int] = []
    if stuff_ok and pos + 4 <= n:
        sc4 = list(bits[pos : pos + 4])
        pos += 4
    else:
        form_ok = False
    fsb_ok = True
    crc_bits: list[int] = []
    if stuff_ok:
        prev = sc4[-1] if sc4 else 0
        if pos < n:
            if bits[pos] != 1 - prev:
                fsb_ok = False
            prev = bits[pos]
            pos += 1
        else:
            form_ok = False
        while len(crc_bits) < width and pos < n:
            crc_bits.append(bits[pos])
            prev = bits[pos]
            pos += 1
            if len(crc_bits) % 4 == 0 or len(crc_bits) == width:
                if pos < n:
                    if bits[pos] != 1 - prev:
                        fsb_ok = False
                    prev = bits[pos]
                    pos += 1
                else:
                    form_ok = False
        if len(crc_bits) < width:
            form_ok = False
    crc_field_end = pos
    if stuff_ok:
        if list(bits[pos:]) != list(TAIL_BITS):
            form_ok = False
    else:
        form_ok = False

    if brs == 1 and brs_phys is not None and crc_field_end > brs_phys:
        data_bits_n = crc_field_end - (brs_phys + 1)
        nominal_bits = (brs_phys + 1) + max(0, n - crc_field_end)
    else:
        data_bits_n = 0
        nominal_bits = n
    duration_us = nominal_bits * NOMINAL_BIT_US + data_bits_n * DATA_BIT_US

    parity_ok = True
    sc_value = -1
    if len(sc4) == 4:
        gray = (sc4[0] << 2) | (sc4[1] << 1) | sc4[2]
        parity_ok = ((sc4[0] + sc4[1] + sc4[2] + sc4[3]) % 2) == 0
        sc_value = gray_decode3(gray)
    stuff_count_ok = parity_ok and sc_value == (stuff_count % 8)

    crc_ok = False
    crc_calc = 0
    crc_rec = 0
    if stuff_ok and len(crc_bits) == width and len(sc4) == 4:
        crc_calc = crc_canfd([*bits[:body_len], *sc4], width)
        crc_rec = _bits_to_int(crc_bits)
        crc_ok = crc_calc == crc_rec

    return ParsedFrame(
        stuff_ok=stuff_ok,
        form_ok=form_ok,
        fsb_ok=fsb_ok,
        parity_ok=parity_ok,
        stuff_count_ok=stuff_count_ok,
        crc_ok=crc_ok,
        can_id=can_id,
        brs=brs,
        esi=esi,
        dlc=dlc,
        data=data,
        stuff_count_actual=stuff_count,
        stuff_count_field=sc_value,
        crc_received=crc_rec,
        crc_calc=crc_calc,
        crc_width=width,
        duration_us=duration_us,
        bit_count=n,
    )


@dataclass(frozen=True)
class FrameCheck:
    """프레임 1개 감독 결과."""

    ok: bool
    primary: str
    reasons: tuple[str, ...]
    can_id: int
    brs: int
    esi: int
    dlc: int
    data_len: int
    counter: int
    duration_us: float
    bus_error: bool
    stuff_count_actual: int
    stuff_count_field: int


class FrameSupervisor:
    """수신 감독기 — 구조 검사 + 메시지 설정 대조 + 노드 오류 카운터 거울."""

    def __init__(self, configs: dict[int, MessageConfig] | None = None) -> None:
        self.configs = dict(MESSAGE_BY_ID) if configs is None else dict(configs)
        self.tec: dict[str, int] = {"A": 0, "B": 0}
        self.last_counter: dict[int, int] = {}

    def reset_tec(self) -> None:
        """RESET 사건 — 노드별 오류 카운터를 0으로 되돌린다."""
        for node in self.tec:
            self.tec[node] = 0

    def check(self, bits: Sequence[int], time_ms: float) -> FrameCheck:
        p = parse_frame(bits)
        reasons: set[str] = set()
        if not p.stuff_ok:
            reasons.add("STUFF_ERROR")
        if not p.form_ok:
            reasons.add("FORM_ERROR")
        if not p.fsb_ok:
            reasons.add("FIXED_STUFF_ERROR")
        if not p.parity_ok:
            reasons.add("STUFF_PARITY_ERROR")
        if not p.stuff_count_ok:
            reasons.add("STUFF_COUNT_MISMATCH")
        if not p.crc_ok:
            reasons.add("CRC_MISMATCH")
        cfg = self.configs.get(p.can_id)
        counter = p.data[0] if p.data else -1
        if cfg is None:
            reasons.add("UNKNOWN_ID")
        else:
            node = cfg.node
            if p.esi != (1 if self.tec[node] > ERROR_PASSIVE_TEC else 0):
                reasons.add("ESI_MISMATCH")
            if p.brs != cfg.brs:
                reasons.add("BRS_MISMATCH")
            if p.dlc != cfg.dlc:
                reasons.add("DLC_MISMATCH")
            if len(p.data) >= cfg.payload_len and len(p.data) == DLC_TO_LEN[p.dlc]:
                if any(b != PAD_BYTE for b in p.data[cfg.payload_len :]):
                    reasons.add("PADDING_ERROR")
            if p.data:
                ctr = p.data[0]
                last = self.last_counter.get(p.can_id)
                if last is not None and ctr != ((last + 1) & 0xFF):
                    reasons.add("COUNTER_ERROR")
                self.last_counter[p.can_id] = ctr
            if p.duration_us > cfg.max_frame_us:
                reasons.add("FRAME_TOO_LONG")
            bus_error = any(r in BUS_ERROR_REASONS for r in reasons)
            if bus_error:
                self.tec[node] = min(255, self.tec[node] + TEC_STEP_UP)
            elif self.tec[node] > 0:
                self.tec[node] -= 1
        ordered = tuple(r for r in REASON_PRIORITY if r in reasons)
        return FrameCheck(
            ok=not ordered,
            primary=ordered[0] if ordered else "",
            reasons=ordered,
            can_id=p.can_id,
            brs=p.brs,
            esi=p.esi,
            dlc=p.dlc,
            data_len=len(p.data),
            counter=counter,
            duration_us=p.duration_us,
            bus_error=bool(reasons & BUS_ERROR_REASONS),
            stuff_count_actual=p.stuff_count_actual,
            stuff_count_field=p.stuff_count_field,
        )


def make_payload(can_id: int, counter: int, base: Sequence[int]) -> list[int]:
    """롤링 카운터(바이트 0) + 시드 기저 바이트로 페이로드를 만든다."""
    cfg = MESSAGE_BY_ID[can_id]
    payload = list(base[: cfg.payload_len])
    payload[0] = counter & 0xFF
    return payload
