"""ISO-TP(ISO 15765-2) 단순 세그먼트·재조립 — 차량 SW QA #2.

클래식 CAN 8바이트 프레임 기준으로 단일 프레임(SF: 페이로드 최대 7바이트),
첫 프레임(FF: 12비트 길이, 최대 4,095바이트), 연속 프레임(CF: 시퀀스 번호
1..15→0)과 흐름 제어 프레임(FC: CTS/WAIT/OVFLW)을 표준 라이브러리만으로
구현한다. 실제 ECU·CANoe/CAPL·ISO-TP 스택 인증이 아니라 실험용 모의 코덱이다.

    · 요청/응답 CAN ID 는 0x7E0(요청) · 0x7E8(응답) — 11비트 클래식 CAN
    · 프레임 길이는 항상 8바이트, 남는 바이트는 0xCC 패딩
    · FF_DL 은 12비트(최대 4,095), CF 시퀀스는 1부터 시작해 15 다음 0 으로 돈다
    · FC 는 CTS(0x30) + 블록 크기(BS) + 최소 간격(STmin) 3바이트
"""

from __future__ import annotations

from dataclasses import dataclass

CAN_FRAME_BYTES = 8
SF_MAX_PAYLOAD = 7
FF_MAX_PAYLOAD = 4095
PAD_BYTE = 0xCC

PCI_SF = 0x0
PCI_FF = 0x1
PCI_CF = 0x2
PCI_FC = 0x3

FLOW_STATUS_CTS = 0x0
FLOW_STATUS_WAIT = 0x1
FLOW_STATUS_OVERFLOW = 0x2


class IsotpError(ValueError):
    """ISO-TP 프레임·길이 계약 위반."""


class IsotpSequenceError(IsotpError):
    """연속 프레임 시퀀스 번호가 기대값과 다르다."""

    def __init__(self, expected: int, got: int) -> None:
        super().__init__(f"CF sequence mismatch: expected {expected}, got {got}")
        self.expected = expected
        self.got = got


class IsotpLengthError(IsotpError):
    """페이로드 길이가 단일 프레임·첫 프레임 한계를 벗어났다."""


@dataclass(frozen=True)
class IsotpFrame:
    """파싱된 ISO-TP 프레임 한 장."""

    kind: str
    payload: bytes = b""
    total_length: int = 0
    seq: int = 0
    flow_status: int = 0
    block_size: int = 0
    st_min: int = 0


def pad_frame(body: bytes) -> bytes:
    """8바이트로 0xCC 를 채운다."""
    if len(body) > CAN_FRAME_BYTES:
        raise IsotpError(f"frame body {len(body)} bytes > {CAN_FRAME_BYTES}")
    return body + bytes([PAD_BYTE]) * (CAN_FRAME_BYTES - len(body))


def flow_control(
    flow_status: int = FLOW_STATUS_CTS,
    block_size: int = 0,
    st_min: int = 5,
) -> bytes:
    """흐름 제어 프레임(PCI 0x30|FS · BS · STmin)."""
    if flow_status not in (FLOW_STATUS_CTS, FLOW_STATUS_WAIT, FLOW_STATUS_OVERFLOW):
        raise IsotpError(f"unknown flow status {flow_status}")
    if not 0 <= block_size <= 0xFF:
        raise IsotpError(f"block size out of range: {block_size}")
    if not 0 <= st_min <= 0xFF:
        raise IsotpError(f"st_min out of range: {st_min}")
    return pad_frame(bytes([0x30 | flow_status, block_size, st_min]))


def encode_isotp(payload: bytes) -> list[bytes]:
    """페이로드를 SF 한 장 또는 FF + CF 여러 장으로 나눈다."""
    length = len(payload)
    if length == 0:
        raise IsotpLengthError("empty ISO-TP payload")
    if length <= SF_MAX_PAYLOAD:
        return [pad_frame(bytes([(PCI_SF << 4) | length]) + payload)]
    if length > FF_MAX_PAYLOAD:
        raise IsotpLengthError(f"payload {length} > {FF_MAX_PAYLOAD}")
    first = bytes([0x10 | ((length >> 8) & 0x0F), length & 0xFF]) + payload[:6]
    frames = [pad_frame(first)]
    rest = payload[6:]
    seq = 1
    while rest:
        chunk, rest = rest[:7], rest[7:]
        frames.append(pad_frame(bytes([(PCI_CF << 4) | seq]) + chunk))
        seq = (seq + 1) & 0x0F
    return frames


def parse_frame(frame: bytes) -> IsotpFrame:
    """8바이트 ISO-TP 프레임을 종류·길이·시퀀스·데이터로 해석한다."""
    if len(frame) != CAN_FRAME_BYTES:
        raise IsotpError(f"frame must be {CAN_FRAME_BYTES} bytes, got {len(frame)}")
    pci = frame[0] >> 4
    if pci == PCI_SF:
        sf_dl = frame[0] & 0x0F
        if not 1 <= sf_dl <= SF_MAX_PAYLOAD:
            raise IsotpError(f"invalid SF_DL {sf_dl}")
        return IsotpFrame(
            kind="SF",
            payload=bytes(frame[1 : 1 + sf_dl]),
            total_length=sf_dl,
        )
    if pci == PCI_FF:
        total = ((frame[0] & 0x0F) << 8) | frame[1]
        if total < 8:
            raise IsotpError(f"invalid FF_DL {total} (must be >= 8)")
        return IsotpFrame(
            kind="FF",
            payload=bytes(frame[2:8]),
            total_length=total,
        )
    if pci == PCI_CF:
        return IsotpFrame(
            kind="CF",
            payload=bytes(frame[1:8]),
            seq=frame[0] & 0x0F,
        )
    if pci == PCI_FC:
        return IsotpFrame(
            kind="FC",
            flow_status=frame[0] & 0x0F,
            block_size=frame[1],
            st_min=frame[2],
        )
    raise IsotpError(f"unknown PCI type 0x{pci:X}")


class IsoTpReassembler:
    """수신 프레임을 SF 또는 FF+CF 스트림으로 재조립한다."""

    def __init__(self) -> None:
        self.expected_len: int | None = None
        self.next_seq = 1
        self._buf = bytearray()
        self.frames_accepted = 0
        self.sequence_errors = 0

    @property
    def in_progress(self) -> bool:
        return self.expected_len is not None

    def reset(self) -> None:
        self.expected_len = None
        self.next_seq = 1
        self._buf = bytearray()

    def feed(self, frame: bytes) -> bytes | None:
        """프레임 한 장을 넣고 완성된 메시지가 있으면 돌려준다."""
        parsed = parse_frame(frame)
        if parsed.kind == "SF":
            if self.expected_len is not None:
                raise IsotpError("single frame arrived during multi-frame transfer")
            self.frames_accepted += 1
            return parsed.payload
        if parsed.kind == "FF":
            if self.expected_len is not None:
                raise IsotpError("first frame arrived during multi-frame transfer")
            self.expected_len = parsed.total_length
            self.next_seq = 1
            self._buf = bytearray(parsed.payload)
            self.frames_accepted += 1
            return None
        if parsed.kind == "CF":
            if self.expected_len is None:
                raise IsotpError("consecutive frame without first frame")
            if parsed.seq != self.next_seq:
                self.sequence_errors += 1
                raise IsotpSequenceError(expected=self.next_seq, got=parsed.seq)
            remaining = self.expected_len - len(self._buf)
            self._buf.extend(parsed.payload[:remaining])
            self.next_seq = (self.next_seq + 1) & 0x0F
            self.frames_accepted += 1
            if len(self._buf) >= self.expected_len:
                message = bytes(self._buf[: self.expected_len])
                self.reset()
                return message
            return None
        raise IsotpError(f"unexpected frame kind {parsed.kind} in message stream")
