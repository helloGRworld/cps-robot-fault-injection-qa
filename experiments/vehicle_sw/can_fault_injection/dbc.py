"""가상 CAN/DBC 코덱 — 표준 라이브러리만으로 신호 인코딩·CRC-8·Alive Counter·버스.

차량 SW QA #1 실험의 기반 모듈이다. 실제 차량·ECU·CANoe/CAPL·HIL 없이도 같은
규칙(리틀 엔디안 Intel · 빅 엔디안 Motorola · 부호 있는 2의 보수 · 스케일·오프셋 ·
물리값 범위 · CRC-8/SAE-J1850 · Alive Counter mod 16)을 결정론적으로 재현한다.

    python3 -c "from experiments.vehicle_sw.can_fault_injection import dbc; \\
print(dbc.layout_issues(dbc.VEH_DYN))"

가상 DBC 메시지 3개(10 ms · 20 ms 주기, 8바이트):
  · VEH_DYN (0x120, 10 ms) — 차속 · 조향각 · 브레이크 압력 · Alive · CRC-8
  · VEH_TQ  (0x121, 20 ms) — 조향 토크 요청(빅 엔디안 12비트 부호) · 토크 인에이블 ·
                             Alive · CRC-8
  · VEH_BRK (0x122, 20 ms) — 브레이크 페달 · 요구 압력(빅 엔디안 16비트) · Alive ·
                             CRC-8
"""

from __future__ import annotations

import importlib
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

# ── CRC-8/SAE-J1850 (AUTOSAR E2E Profile 1 계열 체크섬 파라미터) ──────────────
CRC8_NAME = "CRC-8/SAE-J1850"
CRC8_POLY = 0x1D
CRC8_INIT = 0xFF
CRC8_XOROUT = 0xFF
CRC8_CHECK_VECTOR = b"123456789"
CRC8_CHECK_VALUE = 0x4B


def crc8_sae_j1850(data: bytes | bytearray | Iterable[int]) -> int:
    """CRC-8/SAE-J1850 — poly 0x1D · init 0xFF · xorout 0xFF · 비반사."""
    crc = CRC8_INIT
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ CRC8_POLY) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ CRC8_XOROUT


@dataclass(frozen=True)
class SignalDef:
    """DBC 신호 정의 — start_bit 는 DBC 표기(byte*8 + 비트, 바이트 안 LSB=0).

    byte_order 가 "little" 이면 Intel(LCB) — start_bit 가 LSB 이고 비트 번호가
    올라간다. "big" 이면 Motorola(MSB) — start_bit 가 MSB 이고 바이트 안에서
    비트 번호가 내려가다가 0 아래로 가면 다음 바이트의 비트 7(MSB)로 넘어간다.
    """

    name: str
    start_bit: int
    length: int
    byte_order: str
    signed: bool
    scale: float
    offset: float
    minimum: float
    maximum: float
    unit: str = ""


@dataclass(frozen=True)
class MessageDef:
    """가상 CAN 메시지 정의(8바이트, 마지막 바이트가 CRC-8)."""

    name: str
    frame_id: int
    dlc: int
    cycle_ms: float
    timeout_ms: float
    jitter_limit_ms: float
    signals: tuple[SignalDef, ...]
    crc_byte: int = 7
    alive_signal: str = "ALIVE_CNT"
    crc_signal: str = "CRC8"

    def signal(self, name: str) -> SignalDef:
        for sig in self.signals:
            if sig.name == name:
                return sig
        raise KeyError(f"{self.name} 에 신호 {name} 가 없다")

    @property
    def payload_signals(self) -> tuple[SignalDef, ...]:
        """Alive·CRC 를 뺀 물리값(제어·상태) 신호."""
        return tuple(
            sig
            for sig in self.signals
            if sig.name not in (self.alive_signal, self.crc_signal)
        )

    @property
    def frame_id_hex(self) -> str:
        return f"0x{self.frame_id:03X}"


@dataclass(frozen=True)
class CanFrame:
    """CAN 2.0A 프레임 한 개(타임스탬프 단위 ms)."""

    timestamp_ms: float
    frame_id: int
    data: bytes
    is_extended: bool = False
    channel: str | None = None


# ── DBC 신호 배치 ────────────────────────────────────────────────────────────
VEH_DYN = MessageDef(
    name="VEH_DYN",
    frame_id=0x120,
    dlc=8,
    cycle_ms=10.0,
    timeout_ms=30.0,
    jitter_limit_ms=15.0,
    signals=(
        SignalDef("VEH_SPEED", 0, 16, "little", False, 0.01, 0.0, 0.0, 250.0, "km/h"),
        SignalDef(
            "STEER_ANGLE", 16, 16, "little", False, 0.1, -780.0, -780.0, 780.0, "deg"
        ),
        SignalDef(
            "BRAKE_PRESS", 32, 12, "little", False, 0.1, 0.0, 0.0, 250.0, "bar"
        ),
        SignalDef("ALIVE_CNT", 44, 4, "little", False, 1.0, 0.0, 0.0, 15.0, ""),
        SignalDef("CRC8", 56, 8, "little", False, 1.0, 0.0, 0.0, 255.0, ""),
    ),
)

VEH_TQ = MessageDef(
    name="VEH_TQ",
    frame_id=0x121,
    dlc=8,
    cycle_ms=20.0,
    timeout_ms=60.0,
    jitter_limit_ms=30.0,
    signals=(
        SignalDef("TQ_REQ", 7, 12, "big", True, 0.1, 0.0, -100.0, 100.0, "%"),
        SignalDef("TQ_EN", 11, 1, "little", False, 1.0, 0.0, 0.0, 1.0, ""),
        SignalDef("ALIVE_CNT", 16, 4, "little", False, 1.0, 0.0, 0.0, 15.0, ""),
        SignalDef("CRC8", 56, 8, "little", False, 1.0, 0.0, 0.0, 255.0, ""),
    ),
)

VEH_BRK = MessageDef(
    name="VEH_BRK",
    frame_id=0x122,
    dlc=8,
    cycle_ms=20.0,
    timeout_ms=60.0,
    jitter_limit_ms=30.0,
    signals=(
        SignalDef("BRK_PEDAL", 0, 8, "little", False, 0.5, 0.0, 0.0, 100.0, "%"),
        SignalDef(
            "BRK_PRESSURE", 15, 16, "big", False, 0.01, 0.0, 0.0, 250.0, "bar"
        ),
        SignalDef("ALIVE_CNT", 32, 4, "little", False, 1.0, 0.0, 0.0, 15.0, ""),
        SignalDef("CRC8", 56, 8, "little", False, 1.0, 0.0, 0.0, 255.0, ""),
    ),
)

MESSAGES: tuple[MessageDef, ...] = (VEH_DYN, VEH_TQ, VEH_BRK)
MESSAGE_BY_NAME: dict[str, MessageDef] = {m.name: m for m in MESSAGES}
MESSAGE_BY_ID: dict[int, MessageDef] = {m.frame_id: m for m in MESSAGES}


# ── 비트 배치·인코딩·디코딩 ──────────────────────────────────────────────────
def bit_positions_msb_first(signal: SignalDef) -> tuple[int, ...]:
    """신호가 차지하는 비트 위치(byte*8 + bit_in_byte) — 값의 MSB 부터."""
    if signal.length <= 0:
        raise ValueError(f"{signal.name}: length 는 1 이상이어야 한다")
    if signal.byte_order == "little":
        return tuple(signal.start_bit + i for i in range(signal.length - 1, -1, -1))
    if signal.byte_order == "big":
        positions: list[int] = []
        byte_index = signal.start_bit // 8
        bit_index = signal.start_bit % 8
        for _ in range(signal.length):
            positions.append(byte_index * 8 + bit_index)
            bit_index -= 1
            if bit_index < 0:
                byte_index += 1
                bit_index = 7
        return tuple(positions)
    raise ValueError(f"{signal.name}: 모르는 byte_order {signal.byte_order!r}")


def layout_issues(message: MessageDef) -> list[str]:
    """신호 겹침·프레임 경계 이탈·CRC 바이트 침범을 검사해 문제 목록을 돌려준다."""
    issues: list[str] = []
    owner: dict[int, str] = {}
    limit = message.dlc * 8
    for sig in message.signals:
        for pos in bit_positions_msb_first(sig):
            if pos < 0 or pos >= limit:
                issues.append(f"{message.name}/{sig.name}: 비트 {pos} 가 프레임 밖")
                continue
            if pos in owner:
                issues.append(
                    f"{message.name}: {owner[pos]} 와 {sig.name} 가 "
                    f"비트 {pos} 에서 겹침"
                )
            owner[pos] = sig.name
    for bit in range(message.crc_byte * 8, message.crc_byte * 8 + 8):
        if owner.get(bit) != message.crc_signal:
            issues.append(f"{message.name}: CRC 바이트 비트 {bit} 가 {owner.get(bit)}")
    return issues


def physical_to_raw(signal: SignalDef, physical: float) -> int:
    """물리값 → 원시 정수(반올림). 범위 검사는 호출자가 한다."""
    return int(round((physical - signal.offset) / signal.scale))


def raw_to_physical(signal: SignalDef, raw: int) -> float:
    """원시 정수 → 물리값(raw * scale + offset)."""
    return raw * signal.scale + signal.offset


def in_range(signal: SignalDef, physical: float, tol: float = 1e-9) -> bool:
    """DBC 최소·최대 안의 물리값인가(부동소수점 오차 허용)."""
    return signal.minimum - tol <= physical <= signal.maximum + tol


def _write_raw(buf: bytearray, signal: SignalDef, raw: int) -> None:
    mask = (1 << signal.length) - 1
    raw &= mask
    positions = bit_positions_msb_first(signal)
    for index, pos in enumerate(positions):
        bit_value = (raw >> (signal.length - 1 - index)) & 1
        byte_index, bit_index = divmod(pos, 8)
        if bit_value:
            buf[byte_index] |= 1 << bit_index
        else:
            buf[byte_index] &= ~(1 << bit_index) & 0xFF


def read_signal_raw(data: bytes | bytearray, signal: SignalDef) -> int:
    raw = 0
    for pos in bit_positions_msb_first(signal):
        byte_index, bit_index = divmod(pos, 8)
        raw = (raw << 1) | ((data[byte_index] >> bit_index) & 1)
    if signal.signed and raw >= (1 << (signal.length - 1)):
        raw -= 1 << signal.length
    return raw


def encode_frame(
    message: MessageDef,
    values: dict[str, float],
    alive: int,
    timestamp_ms: float = 0.0,
    *,
    allow_out_of_range: bool = False,
) -> CanFrame:
    """물리값 사전으로 프레임을 만든다 — Alive Counter 와 CRC-8 을 마지막에 채운다.

    allow_out_of_range=True 는 결함 주입(범위 이탈 프레임)을 만들 때만 쓴다.
    """
    buf = bytearray(message.dlc)
    for sig in message.payload_signals:
        if sig.name not in values:
            raise ValueError(f"{message.name}: {sig.name} 값이 없다")
        physical = values[sig.name]
        if not allow_out_of_range and not in_range(sig, physical):
            raise ValueError(
                f"{message.name}/{sig.name}: {physical} 가 [{sig.minimum}, "
                f"{sig.maximum}] 밖이다"
            )
        _write_raw(buf, sig, physical_to_raw(sig, physical))
    alive_sig = message.signal(message.alive_signal)
    _write_raw(buf, alive_sig, alive & ((1 << alive_sig.length) - 1))
    buf[message.crc_byte] = crc8_sae_j1850(bytes(buf[: message.crc_byte]))
    return CanFrame(
        timestamp_ms=timestamp_ms,
        frame_id=message.frame_id,
        data=bytes(buf),
    )


def decode_frame(message: MessageDef, frame: CanFrame) -> dict[str, float]:
    """프레임의 모든 신호(Alive·CRC 포함)를 물리값으로 읽는다."""
    if frame.frame_id != message.frame_id:
        raise ValueError(
            f"프레임 ID 0x{frame.frame_id:X} 가 "
            f"{message.name}({message.frame_id_hex}) 와 다르다"
        )
    if len(frame.data) != message.dlc:
        raise ValueError(f"{message.name}: DLC {len(frame.data)} != {message.dlc}")
    return {
        sig.name: raw_to_physical(sig, read_signal_raw(frame.data, sig))
        for sig in message.signals
    }


def payload_raw(message: MessageDef, frame: CanFrame) -> tuple[int, ...]:
    """Alive·CRC 를 뺀 물리 신호의 원시 정수 튜플(스턱 판정용, 부호 유지)."""
    return tuple(read_signal_raw(frame.data, sig) for sig in message.payload_signals)


def alive_value(message: MessageDef, frame: CanFrame) -> int:
    """프레임의 Alive Counter 원시값(0..15)."""
    return read_signal_raw(frame.data, message.signal(message.alive_signal))


def frame_crc_ok(message: MessageDef, frame: CanFrame) -> bool:
    """CRC 바이트가 앞선 바이트들의 CRC-8/SAE-J1850 과 같은가."""
    if frame.frame_id != message.frame_id or len(frame.data) != message.dlc:
        return False
    expected = crc8_sae_j1850(frame.data[: message.crc_byte])
    return frame.data[message.crc_byte] == expected


def corrupt_crc(frame: CanFrame, mask: int = 0x5A) -> CanFrame:
    """CRC 바이트만 XOR 로 뒤집은 결함 프레임을 돌려준다."""
    data = bytearray(frame.data)
    data[-1] ^= mask & 0xFF
    return CanFrame(
        timestamp_ms=frame.timestamp_ms,
        frame_id=frame.frame_id,
        data=bytes(data),
        is_extended=frame.is_extended,
        channel=frame.channel,
    )


# ── 가상 CAN 버스와 어댑터 인터페이스 ─────────────────────────────────────────
class BusAdapter(Protocol):
    """프레임 송수신 어댑터 계약 — 가상 버스와 python-can/SocketCAN 이 함께 따른다."""

    def send(self, frame: CanFrame) -> None:
        """프레임 한 개를 버스로 보낸다."""
        ...

    def recv(self, timeout_s: float | None = None) -> CanFrame | None:
        """프레임 한 개를 받는다(없으면 None)."""
        ...


@dataclass
class BusNode:
    """가상 버스에 붙은 노드 하나 — inbox 와 송수신 카운터."""

    name: str
    inbox: deque[CanFrame] = field(default_factory=deque)
    sent: int = 0
    received: int = 0


class VirtualCanBus:
    """결정론적 인메모리 CAN 버스 — 보낸 노드를 뺀 모든 노드의 inbox 로 배달한다."""

    def __init__(self) -> None:
        self._nodes: list[BusNode] = []
        self.trace: list[CanFrame] = []

    def attach(self, name: str) -> BusNode:
        node = BusNode(name=name)
        self._nodes.append(node)
        return node

    def publish(self, sender: BusNode, frame: CanFrame) -> None:
        self.trace.append(frame)
        sender.sent += 1
        for node in self._nodes:
            if node is sender:
                continue
            node.inbox.append(frame)
            node.received += 1

    @property
    def nodes(self) -> tuple[BusNode, ...]:
        return tuple(self._nodes)


class VirtualBusAdapter:
    """`BusAdapter` 구현 — 가상 버스 노드 하나를 어댑터로 감싼다."""

    def __init__(self, bus: VirtualCanBus, node: BusNode | str | None = None) -> None:
        self.bus = bus
        if isinstance(node, BusNode):
            self.node = node
        elif isinstance(node, str):
            self.node = bus.attach(node)
        else:
            self.node = bus.attach("node")

    def send(self, frame: CanFrame) -> None:
        self.bus.publish(self.node, frame)

    def recv(self, timeout_s: float | None = None) -> CanFrame | None:
        if not self.node.inbox:
            return None
        return self.node.inbox.popleft()


def _load_python_can() -> Any:
    """python-can 모듈을 지연 import 한다(없으면 안내하는 RuntimeError)."""
    try:
        return importlib.import_module("can")
    except ImportError as exc:
        raise RuntimeError(
            "python-can 이 설치되어 있지 않다 — pip install python-can 후 "
            "SocketCAN(vcan0) 어댑터를 쓸 수 있다"
        ) from exc


def python_can_available() -> bool:
    """python-can 이 이 환경에 설치되어 있는가(CI 미설치 시 False)."""
    try:
        importlib.import_module("can")
    except ImportError:
        return False
    return True


class PythonCanAdapter:
    """python-can Bus(덕 타이핑)를 `BusAdapter` 로 감싼다.

    can 모듈은 생성 시점에만 읽는다 — message_cls 를 주면 python-can 없이도
    변환 논리를 시험할 수 있다(CI 단위 테스트는 가짜 메시지 클래스를 쓴다).
    실제 SocketCAN(vcan0) 왕복은 python-can 이 설치된 호스트에서만 검증된다.
    """

    def __init__(self, bus: Any, message_cls: Any | None = None) -> None:
        self._bus = bus
        if message_cls is None:
            message_cls = _load_python_can().Message
        self._message_cls = message_cls

    def send(self, frame: CanFrame) -> None:
        message = self._message_cls(
            arbitration_id=frame.frame_id,
            data=bytes(frame.data),
            is_extended_id=frame.is_extended,
        )
        self._bus.send(message)

    def recv(self, timeout_s: float | None = None) -> CanFrame | None:
        message = self._bus.recv(timeout=timeout_s)
        if message is None:
            return None
        seconds = getattr(message, "timestamp", None) or 0.0
        return CanFrame(
            timestamp_ms=float(seconds) * 1000.0,
            frame_id=int(message.arbitration_id),
            data=bytes(message.data),
            is_extended=bool(getattr(message, "is_extended_id", False)),
            channel=getattr(message, "channel", None),
        )


def open_socketcan(
    channel: str = "vcan0", bitrate: int = 500_000
) -> PythonCanAdapter:
    """python-can SocketCAN 버스(vcan0)를 연다 — python-can 미설치 시 RuntimeError.

    호스트 준비: sudo modprobe vcan && sudo ip link add dev vcan0 type vcan &&
    sudo ip link set up vcan0 && pip install python-can
    """
    can = _load_python_can()
    bus = can.interface.Bus(channel=channel, interface="socketcan", bitrate=bitrate)
    return PythonCanAdapter(bus, can.Message)
