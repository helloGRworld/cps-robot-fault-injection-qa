"""차량 SW QA #13 — SOME/IP 페이로드 위 E2E 보호와 다중 컨슈머 팬아웃 프로토콜 모델.

표준 라이브러리만으로 SOME/IP 이벤트 통지 헤더(16바이트) + E2E 헤더(8바이트) +
차량 동역학 데이터(12바이트)를 인코딩·디코딩하고, 컨슈머별 E2E 수신기(길이 → DataID
→ CRC-32 → 카운터 델타 → 플라우지빌리티), 포트별 큐가 있는 팬아웃 라우터, 팬아웃
감독관(분열 판정 · 값 불일치 · 포트 유실 · 큐 오버플로)을 모델링한다.

실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 실측이 아니며 적합성 인증도 아니다.
학습용 합성 모델이고 시간 상수(ms)·임계는 모두 합성 값이다.
"""

from __future__ import annotations

import struct
from collections import deque
from dataclasses import dataclass
from enum import IntEnum, StrEnum

# ── 실험 공통 상수 ───────────────────────────────────────────────────────────
#: 차량 SW QA #11(20261235) 다음 고정 시드.
BASE_SEED = 20261236
DEFAULT_TRIALS = 200

#: 프로바이더 이벤트 주기(100 Hz 합성 값).
EVENT_PERIOD_MS = 10

#: 팬아웃 대상 컨슈머 포트 3개.
PORT_NAMES: tuple[str, ...] = ("A", "B", "C")

# ── SOME/IP 헤더 상수 ────────────────────────────────────────────────────────
SERVICE_ID = 0x1234
INSTANCE_ID = 0x0001
EVENT_ID_DYNAMICS = 0x8001
EVENT_ID_OTHER = 0x8002
SOMEIP_MESSAGE_ID_DYNAMICS = (SERVICE_ID << 16) | EVENT_ID_DYNAMICS
SOMEIP_MESSAGE_ID_OTHER = (SERVICE_ID << 16) | EVENT_ID_OTHER
PROTOCOL_VERSION = 0x01
INTERFACE_VERSION = 0x01
MSG_NOTIFICATION = 0x02
RET_OK = 0x00
SOMEIP_HEADER_LEN = 16
CLIENT_ID = 0x0021

# ── E2E 헤더와 데이터 상수 ───────────────────────────────────────────────────
#: 차량 동역학 이벤트의 E2E DataID 와, 라우팅 오염 대조용 다른 이벤트의 DataID.
DATA_ID_DYNAMICS = 0x1A13
DATA_ID_OTHER = 0x1A14
E2E_HEADER_LEN = 8
DATA_LEN = 12
E2E_PAYLOAD_LEN = E2E_HEADER_LEN + DATA_LEN
NOTIFICATION_LEN = SOMEIP_HEADER_LEN + E2E_PAYLOAD_LEN

COUNTER_MOD = 65536
#: 델타 1·2 허용(1프레임 단독 유실까지), 0 = 반복, 3 이상 = 시퀀스 오류(합성 값).
MAX_DELTA_COUNTER = 2
#: 연속 E2E 오류 2회에서 SAFE, 정상 프레임 3연속에서 SAFE 해제.
SAFE_ERROR_THRESHOLD = 2
HEAL_VALID_FRAMES = 3
#: 시퀀스 오류 3연속이면 카운터를 현재 프레임에 재동기(합성 값).
RESYNC_AFTER_ERRORS = 3
#: 구독 중 이벤트가 60 ms 오지 않으면 타임아웃.
EVENT_TIMEOUT_MS = 60

# ── 팬아웃 라우터 · 감독관 상수 ──────────────────────────────────────────────
ROUTER_PORT_CAPACITY = 8
ROUTER_BASE_DELAY_MS = 1
ROUTER_DRAIN_PER_TICK = 1
SUPERVISOR_SESSION_SETTLE_MS = 30
PORT_LOSS_WINDOW_MS = 100
PORT_LOSS_EXPECTED = 10
PORT_LOSS_MIN_RATIO_PCT = 50.0
PORT_LOSS_MIN_COUNT = 5

# ── 차량 동역학 데이터 범위(합성 값) ─────────────────────────────────────────
SPEED_LSB_KMH = 0.01
SPEED_MIN_KMH = 0.0
SPEED_MAX_KMH = 300.0
YAW_RATE_LSB_DPS = 0.01
YAW_RATE_MIN_DPS = -300.0
YAW_RATE_MAX_DPS = 300.0
ACCEL_LSB_G = 0.001
ACCEL_MIN_G = -6.0
ACCEL_MAX_G = 6.0
BRAKE_MIN_PCT = 0
BRAKE_MAX_PCT = 100
GEAR_MIN = 0
GEAR_MAX = 4


class ConsumerState(StrEnum):
    """컨슈머 E2E 수신 상태."""

    NOMINAL = "NOMINAL"
    WARN = "WARN"
    SAFE = "SAFE"


class FaultCode(IntEnum):
    """합성 결함 코드(컨슈머 E1xx · 팬아웃 감독관 E2xx)."""

    E2E_DATA_ID_MISMATCH = 0xE101
    E2E_CRC_ERROR = 0xE102
    E2E_SEQUENCE_ERROR = 0xE103
    E2E_REPEATED_COUNTER = 0xE104
    E2E_LENGTH_ERROR = 0xE105
    E2E_TIMEOUT = 0xE106
    PLAUSIBILITY_RANGE_ERROR = 0xE107
    FANOUT_SPLIT_VERDICT = 0xE201
    FANOUT_VALUE_DIVERGENCE = 0xE202
    FANOUT_PORT_LOSS = 0xE203
    FANOUT_PORT_QUEUE_OVERFLOW = 0xE204


#: 결함 종류(사유 키) → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "e2e_data_id_mismatch": int(FaultCode.E2E_DATA_ID_MISMATCH),
    "e2e_crc_error": int(FaultCode.E2E_CRC_ERROR),
    "e2e_sequence_error": int(FaultCode.E2E_SEQUENCE_ERROR),
    "e2e_repeated_counter": int(FaultCode.E2E_REPEATED_COUNTER),
    "e2e_length_error": int(FaultCode.E2E_LENGTH_ERROR),
    "e2e_timeout": int(FaultCode.E2E_TIMEOUT),
    "plausibility_range_error": int(FaultCode.PLAUSIBILITY_RANGE_ERROR),
    "fanout_split_verdict": int(FaultCode.FANOUT_SPLIT_VERDICT),
    "fanout_value_divergence": int(FaultCode.FANOUT_VALUE_DIVERGENCE),
    "fanout_port_loss": int(FaultCode.FANOUT_PORT_LOSS),
    "fanout_port_queue_overflow": int(FaultCode.FANOUT_PORT_QUEUE_OVERFLOW),
}

FAULT_LABELS: dict[str, str] = {
    "e2e_data_id_mismatch": "E2E DataID 불일치",
    "e2e_crc_error": "E2E CRC-32 불일치",
    "e2e_sequence_error": "E2E 카운터 델타 초과",
    "e2e_repeated_counter": "E2E 카운터 반복(델타 0)",
    "e2e_length_error": "SOME/IP·E2E 길이 불일치",
    "e2e_timeout": "구독 이벤트 60 ms 무수신",
    "plausibility_range_error": "동역학 값 범위 이탈",
    "fanout_split_verdict": "같은 프레임에 컨슈머 수용·거부 분열",
    "fanout_value_divergence": "컨슈머 간 수용 값 불일치",
    "fanout_port_loss": "포트 유실(100 ms 창 50 % 미만)",
    "fanout_port_queue_overflow": "포트 송신 큐 오버플로",
}


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


# ── CRC-32/ISO-HDLC (IEEE 802.3, reflected) ──────────────────────────────────


def _build_crc32_table() -> tuple[int, ...]:
    table: list[int] = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xEDB88320
            else:
                crc >>= 1
        table.append(crc)
    return tuple(table)


_CRC32_TABLE: tuple[int, ...] = _build_crc32_table()


def crc32_iso_hdlc(data: bytes) -> int:
    """CRC-32/ISO-HDLC. `123456789` → `0xCBF43926`."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc = (crc >> 8) ^ _CRC32_TABLE[(crc ^ byte) & 0xFF]
    return crc ^ 0xFFFFFFFF


# ── 차량 동역학 데이터(12바이트) ─────────────────────────────────────────────


@dataclass(frozen=True)
class DynamicsData:
    """SOME/IP 이벤트 페이로드의 차량 동역학 데이터 12바이트."""

    speed_raw: int
    yaw_raw: int
    accel_raw: int
    brake_pct: int
    gear: int
    flags: int
    sample_tick: int
    reserved: int = 0

    @property
    def speed_kmh(self) -> float:
        return round(self.speed_raw * SPEED_LSB_KMH, 4)

    @property
    def yaw_rate_dps(self) -> float:
        return round(self.yaw_raw * YAW_RATE_LSB_DPS, 4)

    @property
    def accel_g(self) -> float:
        return round(self.accel_raw * ACCEL_LSB_G, 4)


_DYNAMICS_STRUCT = struct.Struct(">HhhBBBHB")


def encode_dynamics(data: DynamicsData) -> bytes:
    """차량 동역학 데이터를 12바이트로 인코딩한다."""
    return _DYNAMICS_STRUCT.pack(
        data.speed_raw & 0xFFFF,
        data.yaw_raw,
        data.accel_raw,
        data.brake_pct & 0xFF,
        data.gear & 0xFF,
        data.flags & 0xFF,
        data.sample_tick & 0xFFFF,
        data.reserved & 0xFF,
    )


def decode_dynamics(raw: bytes) -> DynamicsData:
    """12바이트 차량 동역학 데이터를 디코드한다."""
    if len(raw) != DATA_LEN:
        raise ValueError(f"dynamics data must be {DATA_LEN} bytes, got {len(raw)}")
    speed_raw, yaw_raw, accel_raw, brake, gear, flags, tick, reserved = (
        _DYNAMICS_STRUCT.unpack(raw)
    )
    return DynamicsData(
        speed_raw=int(speed_raw),
        yaw_raw=int(yaw_raw),
        accel_raw=int(accel_raw),
        brake_pct=int(brake),
        gear=int(gear),
        flags=int(flags),
        sample_tick=int(tick),
        reserved=int(reserved),
    )


def dynamics_in_range(data: DynamicsData) -> bool:
    """E2E 를 통과한 값이 물리 범위 안인지(플라우지빌리티)."""
    speed = data.speed_raw * SPEED_LSB_KMH
    if not (SPEED_MIN_KMH <= speed <= SPEED_MAX_KMH):
        return False
    yaw = data.yaw_raw * YAW_RATE_LSB_DPS
    if not (YAW_RATE_MIN_DPS <= yaw <= YAW_RATE_MAX_DPS):
        return False
    accel = data.accel_raw * ACCEL_LSB_G
    if not (ACCEL_MIN_G <= accel <= ACCEL_MAX_G):
        return False
    if not (BRAKE_MIN_PCT <= data.brake_pct <= BRAKE_MAX_PCT):
        return False
    return GEAR_MIN <= data.gear <= GEAR_MAX


# ── E2E 헤더(8바이트): DataID(2) · Counter(2) · CRC-32(4) ────────────────────


@dataclass(frozen=True)
class E2ePayload:
    """디코드된 E2E 페이로드(헤더 8 + 데이터 12 = 20바이트)."""

    data_id: int
    counter: int
    crc: int
    data: bytes
    crc_ok: bool

    @property
    def header_hex(self) -> str:
        return f"{self.data_id:04X}{self.counter:04X}{self.crc:08X}"


def _e2e_crc(data_id: int, counter: int, data: bytes) -> int:
    covered = struct.pack(">HH", data_id & 0xFFFF, counter & 0xFFFF) + data
    return crc32_iso_hdlc(covered)


def encode_e2e_payload(data_id: int, counter: int, data: bytes) -> bytes:
    """E2E 헤더(DataID · 16비트 카운터 · CRC-32) + 데이터를 만든다."""
    if len(data) != DATA_LEN:
        raise ValueError(f"E2E data must be {DATA_LEN} bytes, got {len(data)}")
    crc = _e2e_crc(data_id, counter, data)
    return struct.pack(">HHI", data_id & 0xFFFF, counter & 0xFFFF, crc) + data


def decode_e2e_payload(raw: bytes) -> E2ePayload:
    """E2E 페이로드를 디코드하고 CRC-32 를 다시 계산한다."""
    if len(raw) != E2E_PAYLOAD_LEN:
        raise ValueError(
            f"E2E payload must be {E2E_PAYLOAD_LEN} bytes, got {len(raw)}"
        )
    data_id, counter, stored = struct.unpack(">HHI", raw[:E2E_HEADER_LEN])
    data = bytes(raw[E2E_HEADER_LEN:])
    calc = _e2e_crc(data_id, counter, data)
    return E2ePayload(
        data_id=int(data_id),
        counter=int(counter),
        crc=int(stored),
        data=data,
        crc_ok=stored == calc,
    )


# ── SOME/IP 이벤트 통지(16 + 8 + 12 = 36바이트) ──────────────────────────────


@dataclass(frozen=True)
class SomeIpNotification:
    """디코드된 SOME/IP 이벤트 통지 헤더."""

    message_id: int
    length: int
    client_id: int
    session_id: int
    protocol_version: int
    interface_version: int
    message_type: int
    return_code: int
    payload: bytes


def encode_notification(
    session_id: int,
    e2e_payload: bytes,
    *,
    message_id: int = SOMEIP_MESSAGE_ID_DYNAMICS,
    client_id: int = CLIENT_ID,
) -> bytes:
    """SOME/IP 이벤트 통지(16바이트 헤더 + E2E 페이로드)를 만든다."""
    request_id = ((client_id & 0xFFFF) << 16) | (session_id & 0xFFFF)
    header = struct.pack(
        ">IIIBBBB",
        message_id & 0xFFFFFFFF,
        8 + len(e2e_payload),
        request_id,
        PROTOCOL_VERSION,
        INTERFACE_VERSION,
        MSG_NOTIFICATION,
        RET_OK,
    )
    return header + e2e_payload


def decode_notification(raw: bytes) -> SomeIpNotification:
    """SOME/IP 이벤트 통지 헤더를 디코드한다(헤더 16바이트 미만이면 ValueError)."""
    if len(raw) < SOMEIP_HEADER_LEN:
        raise ValueError(
            f"SOME/IP notification must be at least {SOMEIP_HEADER_LEN} bytes"
        )
    message_id, length, request_id, proto, iface, msg_type, ret_code = (
        struct.unpack(">IIIBBBB", raw[:SOMEIP_HEADER_LEN])
    )
    return SomeIpNotification(
        message_id=int(message_id),
        length=int(length),
        client_id=(request_id >> 16) & 0xFFFF,
        session_id=request_id & 0xFFFF,
        protocol_version=int(proto),
        interface_version=int(iface),
        message_type=int(msg_type),
        return_code=int(ret_code),
        payload=bytes(raw[SOMEIP_HEADER_LEN:]),
    )


# ── 컨슈머별 E2E 수신기 ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class CheckOutcome:
    """프레임 1개에 대한 컨슈머 판정."""

    accepted: bool
    reason: str | None
    speed_raw: int | None
    data: DynamicsData | None
    session_id: int
    counter: int | None
    ignored: bool = False


class E2eReceiver:
    """SOME/IP 이벤트 페이로드 위 E2E 보호를 검사하는 컨슈머 수신기.

    검사 순서: SOME/IP 길이 → E2E DataID → CRC-32 → 16비트 카운터 델타 →
    동역학 값 범위. 오류 1회는 WARN, 2연속은 SAFE, 정상 3연속에 SAFE 해제.
    카운터가 3연속 시퀀스 오류면 현재 프레임 카운터로 재동기한다.
    """

    def __init__(
        self,
        port: str,
        *,
        expected_data_id: int = DATA_ID_DYNAMICS,
        expected_message_id: int = SOMEIP_MESSAGE_ID_DYNAMICS,
        max_delta_counter: int = MAX_DELTA_COUNTER,
        e2e_enabled: bool = True,
        timeout_ms: int = EVENT_TIMEOUT_MS,
    ) -> None:
        self.port = port
        self.expected_data_id = expected_data_id
        self.expected_message_id = expected_message_id
        self.max_delta_counter = max_delta_counter
        self.e2e_enabled = e2e_enabled
        self.timeout_ms = timeout_ms
        self.state = ConsumerState.NOMINAL
        self.last_counter: int | None = None
        self.consecutive_errors = 0
        self.valid_streak = 0
        self.subscribed = False
        self.subscribed_since: int | None = None
        self.last_rx_time: int | None = None
        self.timeout_latched = False
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.accepted_count = 0
        self.rejected_count = 0
        self.ignored_count = 0
        self.tolerated_gaps = 0
        self.resyncs = 0
        self.last_accepted: DynamicsData | None = None

    # ── 구독 · 상태 주입 ──
    def subscribe(self, t: int) -> None:
        self.subscribed = True
        self.subscribed_since = t
        self.last_rx_time = t
        self.timeout_latched = False

    def unsubscribe(self) -> None:
        self.subscribed = False
        self.subscribed_since = None
        self.timeout_latched = False

    def load_counter_snapshot(self, value: int) -> None:
        """NVM 등에서 묵은 카운터 상태를 복원한 척 한다(결함 주입용)."""
        self.last_counter = value % COUNTER_MOD

    # ── 내부 ──
    def _record(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))

    def _fail(self, t: int, kind: str) -> None:
        self.consecutive_errors += 1
        self.valid_streak = 0
        self._record(t, kind)
        if self.consecutive_errors >= SAFE_ERROR_THRESHOLD:
            self.state = ConsumerState.SAFE
        else:
            self.state = ConsumerState.WARN

    def _reject(
        self, t: int, kind: str, session_id: int, counter: int | None
    ) -> CheckOutcome:
        self._fail(t, kind)
        self.rejected_count += 1
        return CheckOutcome(
            accepted=False,
            reason=kind,
            speed_raw=None,
            data=None,
            session_id=session_id,
            counter=counter,
        )

    def _accept(self, t: int, data: DynamicsData) -> None:
        self.consecutive_errors = 0
        self.valid_streak += 1
        if self.state is ConsumerState.SAFE:
            if self.valid_streak >= HEAL_VALID_FRAMES:
                self.state = ConsumerState.NOMINAL
        elif self.state is ConsumerState.WARN:
            self.state = ConsumerState.NOMINAL
        self.accepted_count += 1
        self.last_accepted = data

    def _touch(self, t: int) -> None:
        self.last_rx_time = t
        self.timeout_latched = False

    # ── 수신 ──
    def receive(self, t: int, raw: bytes) -> CheckOutcome:
        """프레임 1개를 검사한다."""
        if len(raw) < SOMEIP_HEADER_LEN:
            self._touch(t)
            return self._reject(t, "e2e_length_error", -1, None)
        note = decode_notification(raw)
        if note.message_id != self.expected_message_id:
            self.ignored_count += 1
            return CheckOutcome(
                accepted=False,
                reason=None,
                speed_raw=None,
                data=None,
                session_id=note.session_id,
                counter=None,
                ignored=True,
            )
        self._touch(t)
        payload = note.payload
        if note.length != 8 + len(payload) or len(payload) != E2E_PAYLOAD_LEN:
            return self._reject(t, "e2e_length_error", note.session_id, None)
        e2e = decode_e2e_payload(payload)
        counter = e2e.counter
        if self.e2e_enabled:
            if e2e.data_id != self.expected_data_id:
                return self._reject(t, "e2e_data_id_mismatch", note.session_id, counter)
            if not e2e.crc_ok:
                return self._reject(t, "e2e_crc_error", note.session_id, counter)
            if self.last_counter is None:
                self.last_counter = counter
            else:
                delta = (counter - self.last_counter) % COUNTER_MOD
                if delta == 0:
                    return self._reject(
                        t, "e2e_repeated_counter", note.session_id, counter
                    )
                if delta > self.max_delta_counter:
                    self._fail(t, "e2e_sequence_error")
                    self.rejected_count += 1
                    if self.consecutive_errors >= RESYNC_AFTER_ERRORS:
                        self.resyncs += 1
                        self.last_counter = counter
                    return CheckOutcome(
                        accepted=False,
                        reason="e2e_sequence_error",
                        speed_raw=None,
                        data=None,
                        session_id=note.session_id,
                        counter=counter,
                    )
                self.last_counter = counter
                if delta == 2:
                    self.tolerated_gaps += 1
        data = decode_dynamics(e2e.data)
        if not dynamics_in_range(data):
            return self._reject(
                t, "plausibility_range_error", note.session_id, counter
            )
        self._accept(t, data)
        return CheckOutcome(
            accepted=True,
            reason=None,
            speed_raw=data.speed_raw,
            data=data,
            session_id=note.session_id,
            counter=counter,
        )

    # ── 1 ms 틱: 구독 타임아웃 ──
    def step(self, t: int) -> None:
        if not self.subscribed:
            return
        if self.last_rx_time is None:
            return
        if t - self.last_rx_time < self.timeout_ms or self.timeout_latched:
            return
        self.timeout_latched = True
        self.consecutive_errors = max(
            self.consecutive_errors + 1, SAFE_ERROR_THRESHOLD
        )
        self.valid_streak = 0
        self.state = ConsumerState.SAFE
        self._record(t, "e2e_timeout")


# ── 팬아웃 라우터(포트별 큐 · 지연 · 백프레셔) ───────────────────────────────


@dataclass(frozen=True)
class QueuedFrame:
    """라우터 포트 큐의 프레임 1개."""

    deliver_at: int
    published_at: int
    session_id: int
    payload: bytes


class FanoutRouter:
    """프로바이더 이벤트를 컨슈머 포트 3개로 복사·배분하는 팬아웃 라우터.

    포트마다 독립 큐(8칸)와 지연을 갖는다 — 한 포트의 오염·지연·정체가 다른
    포트의 사본에 번지지 않는다. 큐가 가득 차면 그 포트의 프레임만 버린다.
    """

    def __init__(
        self,
        ports: tuple[str, ...] = PORT_NAMES,
        *,
        capacity: int = ROUTER_PORT_CAPACITY,
        base_delay_ms: int = ROUTER_BASE_DELAY_MS,
    ) -> None:
        self.ports = tuple(ports)
        self.capacity = capacity
        self.base_delay_ms = base_delay_ms
        self.queues: dict[str, deque[QueuedFrame]] = {p: deque() for p in self.ports}
        self.overflow_counts: dict[str, int] = {p: 0 for p in self.ports}
        self.enqueued_counts: dict[str, int] = {p: 0 for p in self.ports}
        self.delivered_counts: dict[str, int] = {p: 0 for p in self.ports}
        self.max_depth: dict[str, int] = {p: 0 for p in self.ports}
        self.pause_windows: dict[str, tuple[int, int] | None] = {
            p: None for p in self.ports
        }

    def set_pause(self, port: str, start_ms: int, end_ms: int) -> None:
        """포트가 [start, end) 동안 배달을 멈춘다(느린 컨슈머 백프레셔)."""
        self.pause_windows[port] = (start_ms, end_ms)

    def is_paused(self, port: str, t: int) -> bool:
        window = self.pause_windows[port]
        return window is not None and window[0] <= t < window[1]

    def enqueue(
        self,
        port: str,
        t: int,
        session_id: int,
        payload: bytes,
        *,
        delay_ms: int | None = None,
    ) -> bool:
        """포트 큐에 프레임 사본을 넣는다. 가득 차면 버리고 False."""
        queue = self.queues[port]
        if len(queue) >= self.capacity:
            self.overflow_counts[port] += 1
            return False
        delay = self.base_delay_ms if delay_ms is None else delay_ms
        queue.append(
            QueuedFrame(
                deliver_at=t + delay,
                published_at=t,
                session_id=session_id,
                payload=payload,
            )
        )
        self.enqueued_counts[port] += 1
        if len(queue) > self.max_depth[port]:
            self.max_depth[port] = len(queue)
        return True

    def pop_due(
        self, port: str, t: int, *, max_items: int | None = ROUTER_DRAIN_PER_TICK
    ) -> list[QueuedFrame]:
        """배달 시각이 된 프레임을 꺼낸다. 한 틱에 `max_items` 개까지."""
        queue = self.queues[port]
        out: list[QueuedFrame] = []
        while queue and queue[0].deliver_at <= t:
            if max_items is not None and len(out) >= max_items:
                break
            out.append(queue.popleft())
            self.delivered_counts[port] += 1
        return out

    def depth(self, port: str) -> int:
        return len(self.queues[port])


# ── 팬아웃 감독관(분열 판정 · 값 불일치 · 포트 유실 · 큐 오버플로) ────────────


@dataclass(frozen=True)
class ConsumerVerdict:
    """같은 세션(프레임)에 대한 한 컨슈머의 판정."""

    accepted: bool
    speed_raw: int | None
    reason: str | None
    t: int


class FanoutSupervisor:
    """세 컨슈머의 판정을 세션 단위로 모아 팬아웃 이상을 감시한다.

    · 분열 판정: 같은 세션을 한 컨슈머는 수용하고 다른 컨슈머는 거부
    · 값 불일치: 같은 세션을 둘 이상이 수용했는데 수용 값이 서로 다름
      (다수 값과 다른 값을 수용한 컨슈머의 적용 횟수를 따로 센다)
    · 포트 유실: 구독 중인 포트가 최근 100 ms 창에서 10프레임의 50 % 미만 수신
    · 큐 오버플로: 라우터 포트 큐가 프레임을 버림
    """

    def __init__(
        self,
        ports: tuple[str, ...] = PORT_NAMES,
        *,
        settle_ms: int = SUPERVISOR_SESSION_SETTLE_MS,
        loss_window_ms: int = PORT_LOSS_WINDOW_MS,
        loss_expected: int = PORT_LOSS_EXPECTED,
        loss_min_count: int = PORT_LOSS_MIN_COUNT,
    ) -> None:
        self.ports = tuple(ports)
        self.settle_ms = settle_ms
        self.loss_window_ms = loss_window_ms
        self.loss_expected = loss_expected
        self.loss_min_count = loss_min_count
        self.open_sessions: dict[int, dict[str, ConsumerVerdict]] = {}
        self.session_first_t: dict[int, int] = {}
        self.closed_ids: set[int] = set()
        self.closed_sessions = 0
        self.late_verdicts = 0
        self.verdicts_recorded = 0
        self.split_sessions: list[int] = []
        self.divergence_sessions: list[int] = []
        self.divergent_applied: dict[str, int] = {p: 0 for p in self.ports}
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.delivery_times: dict[str, deque[int]] = {
            p: deque() for p in self.ports
        }
        self.subscribed: dict[str, bool] = {p: False for p in self.ports}
        self.subscribed_since: dict[str, int] = {p: 0 for p in self.ports}
        self.loss_active: dict[str, bool] = {p: False for p in self.ports}
        self.loss_events: dict[str, int] = {p: 0 for p in self.ports}

    # ── 기록 ──
    def _record(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))

    def set_subscription(self, port: str, subscribed: bool, t: int) -> None:
        self.subscribed[port] = subscribed
        if subscribed:
            self.subscribed_since[port] = t
        else:
            self.loss_active[port] = False

    def record_delivery(self, port: str, t: int) -> None:
        """컨슈머가 구독 이벤트 프레임 1개를 받았음을 기록한다."""
        self.delivery_times[port].append(t)

    def record_verdict(
        self, session_id: int, port: str, outcome: CheckOutcome, t: int
    ) -> None:
        if outcome.ignored:
            return
        if session_id in self.closed_ids:
            self.late_verdicts += 1
            return
        if session_id not in self.open_sessions:
            self.open_sessions[session_id] = {}
            self.session_first_t[session_id] = t
        self.open_sessions[session_id][port] = ConsumerVerdict(
            accepted=outcome.accepted,
            speed_raw=outcome.speed_raw,
            reason=outcome.reason,
            t=t,
        )
        self.verdicts_recorded += 1

    def note_queue_overflow(self, port: str, t: int) -> None:
        self._record(t, "fanout_port_queue_overflow")

    # ── 세션 마감 ──
    @staticmethod
    def _majority_value(values: list[int]) -> int:
        counts: dict[int, int] = {}
        for value in values:
            counts[value] = counts.get(value, 0) + 1
        return max(counts, key=lambda key: (counts[key], -key))

    def _close_session(self, session_id: int, t: int) -> None:
        verdicts = self.open_sessions.pop(session_id)
        self.session_first_t.pop(session_id, None)
        self.closed_ids.add(session_id)
        self.closed_sessions += 1
        accepted = {
            p: v
            for p, v in verdicts.items()
            if v.accepted and v.speed_raw is not None
        }
        rejected = [p for p, v in verdicts.items() if not v.accepted]
        if accepted and rejected:
            self.split_sessions.append(session_id)
            self._record(t, "fanout_split_verdict")
        if len(accepted) >= 2:
            values = [v.speed_raw for v in accepted.values() if v.speed_raw is not None]
            if len(set(values)) > 1:
                self.divergence_sessions.append(session_id)
                self._record(t, "fanout_value_divergence")
                majority = self._majority_value(values)
                for port, verdict in accepted.items():
                    if verdict.speed_raw != majority:
                        self.divergent_applied[port] += 1

    def step(self, t: int, *, final: bool = False) -> None:
        """1 ms 틱: 포트 유실 창과 세션 마감을 갱신한다."""
        cutoff = t - self.loss_window_ms
        for port in self.ports:
            dq = self.delivery_times[port]
            while dq and dq[0] < cutoff:
                dq.popleft()
        for port in self.ports:
            if not self.subscribed[port]:
                self.loss_active[port] = False
                continue
            if t < self.subscribed_since[port] + self.loss_window_ms:
                continue
            if len(self.delivery_times[port]) < self.loss_min_count:
                if not self.loss_active[port]:
                    self.loss_active[port] = True
                    self.loss_events[port] += 1
                    self._record(t, "fanout_port_loss")
            else:
                self.loss_active[port] = False
        for session_id in sorted(self.open_sessions):
            if final or t - self.session_first_t[session_id] >= self.settle_ms:
                self._close_session(session_id, t)

    def any_loss_active(self) -> bool:
        return any(self.loss_active.values())
