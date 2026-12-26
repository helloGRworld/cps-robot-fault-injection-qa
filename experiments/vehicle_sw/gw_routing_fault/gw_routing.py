"""차량 SW QA #14 — 중앙 게이트웨이 라우팅 표·필터·우선순위 스케줄러 모델.

표준 라이브러리만으로 18바이트 가상 게이트웨이 PDU(헤더 8 + 신호 페이로드 8 +
CRC-16 2)와 라우팅 표(6행), 게이트웨이 필터(발신 포트 허용 목록 · DLC · 신호
범위), 우선순위 큐 8단(각 8칸)을 가진 공유 이그레스 링크 스케줄러, 게이트웨이
감독(우선순위 역전 · 지연 예산 · 큐 오버플로 · 표 무결성), 컨슈머 측 수신기
(누출 · 발신자 · 길이 · 시퀀스 · 범위 · 타임아웃)를 모델링한다.

실제 차량·중앙 게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR COM 스택 실측이
아니며 적합성 인증도 아니다. 학습용 합성 모델이고 시간 상수(ms)·임계·신호
범위는 모두 합성 값이다.
"""

from __future__ import annotations

import struct
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum

# ── 실험 공통 상수 ───────────────────────────────────────────────────────────
#: 차량 SW QA #13(20261236) 다음 고정 시드.
BASE_SEED = 20261237
DEFAULT_TRIALS = 200

#: 프로듀서 발행 주기(100 Hz 합성 값) · 이그레스 링크 슬롯(1프레임/ms).
MESSAGE_PERIOD_MS = 10
EGRESS_SLOT_MS = 1

#: 우선순위 큐 8단(0 이 가장 높음) · 단별 큐 용량 8칸.
PRIORITY_LEVELS = 8
QUEUE_CAPACITY_PER_PRIORITY = 8

#: 기대 메시지가 30 ms(3주기) 오지 않으면 유실 타임아웃.
MESSAGE_TIMEOUT_MS = 30
#: 연속 오류 2회에서 SAFE, 정상 프레임 3연속에서 SAFE 해제.
SAFE_ERROR_THRESHOLD = 2
HEAL_VALID_FRAMES = 3
#: 시퀀스 델타 2(1프레임 단독 누락)까지 허용, 3 이상은 시퀀스 오류.
MAX_TOLERATED_GAP = 2
COUNTER_MOD = 65536

#: 라우팅 표 무결성 주기 검사(50 ms 주기 · 위상 25 ms).
AUDIT_PERIOD_MS = 50
AUDIT_PHASE_MS = 25
#: 게이트웨이 이상 이벤트 뒤 10 ms(한 주기) 깨끗해야 이상 해제.
GW_ANOMALY_CLEAR_MS = 10

#: 컨슈머별 지연 예산(ms) — 안전(ADAS) 20 ms · 편의(BODY)·진단(DIAG) 50 ms.
LATENCY_BUDGET_MS: dict[str, int] = {"ADAS": 20, "BODY": 50, "DIAG": 50}

# ── 포트 · 메시지 · PDU 상수 ─────────────────────────────────────────────────
SOURCE_PORTS: tuple[str, ...] = ("PT", "CH", "BD")
CONSUMER_NAMES: tuple[str, ...] = ("ADAS", "BODY", "DIAG")

MSG_BRAKE_REQ = 0x120
MSG_STEER_ANGLE = 0x121
MSG_DOOR_STATUS = 0x220
MSG_CLIMATE = 0x221
MSG_SEAT_STATUS = 0x222
MSG_DIAG_HEARTBEAT = 0x320

MESSAGE_IDS: tuple[int, ...] = (
    MSG_BRAKE_REQ,
    MSG_STEER_ANGLE,
    MSG_DOOR_STATUS,
    MSG_CLIMATE,
    MSG_SEAT_STATUS,
    MSG_DIAG_HEARTBEAT,
)

#: PDU flags 비트 0 — 안전 관련 메시지 표시.
SAFETY_FLAG = 0x01

#: PDU 레이아웃: src 1 · msg_id 2 · seq 2 · priority 1 · dlc 1 · flags 1 · payload 8
#: + CRC-16 2 = 18바이트. CRC 는 앞 16바이트를 덮는다.
PDU_PREFIX_LEN = 8
PAYLOAD_LEN = 8
PDU_BODY_LEN = 16
PDU_LEN = 18

_HEADER_STRUCT = struct.Struct(">BHHBBB8s")
_PAYLOAD_STRUCT = struct.Struct(">HHHH")


class ConsumerState(StrEnum):
    """컨슈머 수신 상태."""

    NOMINAL = "NOMINAL"
    WARN = "WARN"
    SAFE = "SAFE"


class FaultCode(IntEnum):
    """합성 결함 코드(컨슈머 E3xx · 게이트웨이 E4xx)."""

    ROUTE_LEAK = 0xE301
    SOURCE_MISMATCH = 0xE302
    PDU_LENGTH_ERROR = 0xE303
    SEQUENCE_ERROR = 0xE304
    DUPLICATE_DELIVERY = 0xE305
    PLAUSIBILITY_RANGE_ERROR = 0xE306
    ROUTE_LOSS = 0xE307
    PRIORITY_INVERSION = 0xE401
    LATENCY_BUDGET_EXCEEDED = 0xE402
    QUEUE_OVERFLOW = 0xE403
    ROUTE_TABLE_INTEGRITY_ERROR = 0xE404


#: 결함 종류(사유 키) → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "route_leak": int(FaultCode.ROUTE_LEAK),
    "source_mismatch": int(FaultCode.SOURCE_MISMATCH),
    "pdu_length_error": int(FaultCode.PDU_LENGTH_ERROR),
    "sequence_error": int(FaultCode.SEQUENCE_ERROR),
    "duplicate_delivery": int(FaultCode.DUPLICATE_DELIVERY),
    "plausibility_range_error": int(FaultCode.PLAUSIBILITY_RANGE_ERROR),
    "route_loss": int(FaultCode.ROUTE_LOSS),
    "priority_inversion": int(FaultCode.PRIORITY_INVERSION),
    "latency_budget_exceeded": int(FaultCode.LATENCY_BUDGET_EXCEEDED),
    "queue_overflow": int(FaultCode.QUEUE_OVERFLOW),
    "route_table_integrity_error": int(FaultCode.ROUTE_TABLE_INTEGRITY_ERROR),
}

FAULT_LABELS: dict[str, str] = {
    "route_leak": "라우트 누출(예상 밖 메시지 수신)",
    "source_mismatch": "예상 밖 발신 포트",
    "pdu_length_error": "PDU 길이(DLC) 불일치",
    "sequence_error": "시퀀스 델타 초과",
    "duplicate_delivery": "중복 배달(시퀀스 델타 0)",
    "plausibility_range_error": "신호 값 범위 이탈",
    "route_loss": "기대 메시지 30 ms 무수신",
    "priority_inversion": "비안전 프레임이 대기 중 안전 프레임보다 먼저 전송",
    "latency_budget_exceeded": "이그레스 지연 예산 초과",
    "queue_overflow": "우선순위 큐 오버플로",
    "route_table_integrity_error": "라우팅 표 무결성 불일치",
}


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


# ── CRC-16/CCITT-FALSE · CRC-32/ISO-HDLC ────────────────────────────────────


def _build_crc16_table() -> tuple[int, ...]:
    table: list[int] = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
        table.append(crc)
    return tuple(table)


_CRC16_TABLE: tuple[int, ...] = _build_crc16_table()


def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE(poly 0x1021 · init 0xFFFF). `123456789` → `0x29B1`."""
    crc = 0xFFFF
    for byte in data:
        idx = ((crc >> 8) ^ byte) & 0xFF
        crc = ((crc << 8) & 0xFFFF) ^ _CRC16_TABLE[idx]
    return crc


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


# ── 신호 정의 · 라우팅 표 ────────────────────────────────────────────────────


@dataclass(frozen=True)
class SignalSpec:
    """메시지 신호 하나의 이름과 허용 범위(합성 값)."""

    name: str
    lo: int
    hi: int


@dataclass(frozen=True)
class RouteRow:
    """라우팅 표 한 행 — 메시지 정의이자 게이트웨이 필터 봉투(envelope)."""

    src_port: str
    msg_id: int
    name: str
    dst: str
    priority: int
    safety: bool
    signals: tuple[SignalSpec, SignalSpec, SignalSpec]
    dlc: int = PAYLOAD_LEN


#: 골든 라우팅 표(6행). 우선순위는 0 이 가장 높고 안전(ADAS) 1 < 편의(BODY) 5 <
#: 진단(DIAG) 6 이다.
GOLDEN_ROWS: tuple[RouteRow, ...] = (
    RouteRow(
        "PT",
        MSG_BRAKE_REQ,
        "BRAKE_REQ",
        "ADAS",
        1,
        True,
        (
            SignalSpec("brake_pct", 0, 100),
            SignalSpec("decel_raw", 0, 500),
            SignalSpec("slip_pct", 0, 100),
        ),
    ),
    RouteRow(
        "CH",
        MSG_STEER_ANGLE,
        "STEER_ANGLE",
        "ADAS",
        1,
        True,
        (
            SignalSpec("steer_raw", -7800, 7800),
            SignalSpec("steer_rate", 0, 500),
            SignalSpec("torque_raw", 0, 2000),
        ),
    ),
    RouteRow(
        "BD",
        MSG_DOOR_STATUS,
        "DOOR_STATUS",
        "BODY",
        5,
        False,
        (
            SignalSpec("door_state", 0, 3),
            SignalSpec("lock_state", 0, 1),
            SignalSpec("window_pct", 0, 100),
        ),
    ),
    RouteRow(
        "BD",
        MSG_CLIMATE,
        "CLIMATE",
        "BODY",
        5,
        False,
        (
            SignalSpec("temp_raw", 0, 800),
            SignalSpec("fan_level", 0, 7),
            SignalSpec("mode", 0, 5),
        ),
    ),
    RouteRow(
        "BD",
        MSG_SEAT_STATUS,
        "SEAT_STATUS",
        "BODY",
        5,
        False,
        (
            SignalSpec("seat_pos", 0, 100),
            SignalSpec("heat_level", 0, 3),
            SignalSpec("recline_pct", 0, 100),
        ),
    ),
    RouteRow(
        "PT",
        MSG_DIAG_HEARTBEAT,
        "DIAG_HEARTBEAT",
        "DIAG",
        6,
        False,
        (
            SignalSpec("dtc_count", 0, 255),
            SignalSpec("uptime_raw", 0, 65535),
            SignalSpec("mode", 0, 3),
        ),
    ),
)

GOLDEN_BY_MSG: dict[int, RouteRow] = {row.msg_id: row for row in GOLDEN_ROWS}


class RouteTable:
    """게이트웨이 라우팅 표 — msg_id 로 행을 찾고, 표 전체 다이제스트를 만든다."""

    def __init__(self, rows: Sequence[RouteRow]) -> None:
        self.rows: tuple[RouteRow, ...] = tuple(rows)
        self._digest: str | None = None

    def lookup(self, msg_id: int) -> list[RouteRow]:
        """msg_id 에 맞는 행 전부(중복 행이 있으면 팬아웃처럼 전부 돌려준다)."""
        return [row for row in self.rows if row.msg_id == msg_id]

    def canonical(self) -> str:
        """표 무결성 다이제스트용 정규 직렬화(행 정렬 후 필드 열거)."""
        ordered = sorted(
            self.rows, key=lambda r: (r.msg_id, r.dst, r.src_port, r.priority)
        )
        parts: list[str] = []
        for row in ordered:
            env = "/".join(
                f"{spec.name}:{spec.lo}..{spec.hi}" for spec in row.signals
            )
            parts.append(
                f"{row.src_port}|{row.msg_id:03X}|{row.dst}|{row.priority}|"
                f"{int(row.safety)}|{row.dlc}|{env}"
            )
        return ";".join(parts)

    def digest(self) -> str:
        """표 정규 직렬화의 CRC-32/ISO-HDLC(8자리 16진)."""
        if self._digest is None:
            self._digest = f"{crc32_iso_hdlc(self.canonical().encode()):08X}"
        return self._digest


GOLDEN_TABLE = RouteTable(GOLDEN_ROWS)
GOLDEN_DIGEST = GOLDEN_TABLE.digest()


@dataclass(frozen=True)
class ExpectedMessage:
    """컨슈머가 기대하는 메시지 1종의 검사 기준."""

    msg_id: int
    name: str
    src_port: str
    safety: bool
    dlc: int
    signals: tuple[SignalSpec, SignalSpec, SignalSpec]


def build_expected(
    consumer: str, rows: Sequence[RouteRow] = GOLDEN_ROWS
) -> dict[int, ExpectedMessage]:
    """골든 표에서 컨슈머가 받아야 할 메시지 기대 표를 만든다."""
    out: dict[int, ExpectedMessage] = {}
    for row in rows:
        if row.dst == consumer:
            out[row.msg_id] = ExpectedMessage(
                msg_id=row.msg_id,
                name=row.name,
                src_port=row.src_port,
                safety=row.safety,
                dlc=row.dlc,
                signals=row.signals,
            )
    return out


EXPECTED_BY_CONSUMER: dict[str, dict[int, ExpectedMessage]] = {
    name: build_expected(name) for name in CONSUMER_NAMES
}


def signals_in_range(
    specs: tuple[SignalSpec, SignalSpec, SignalSpec],
    signals: tuple[int, int, int],
) -> bool:
    """세 신호가 모두 허용 범위 안인지(플라우지빌리티·필터 공용)."""
    return all(
        spec.lo <= val <= spec.hi
        for spec, val in zip(specs, signals, strict=True)
    )


# ── 18바이트 게이트웨이 PDU ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Pdu:
    """디코드된 게이트웨이 PDU."""

    src_port: str
    msg_id: int
    seq: int
    priority: int
    dlc: int
    flags: int
    payload: bytes
    crc: int
    crc_ok: bool

    @property
    def safety(self) -> bool:
        return bool(self.flags & SAFETY_FLAG)


def encode_payload(signals: tuple[int, int, int]) -> bytes:
    """신호 3개(16비트) + 예약 2바이트 = 8바이트 페이로드."""
    s0, s1, s2 = signals
    return _PAYLOAD_STRUCT.pack(s0 & 0xFFFF, s1 & 0xFFFF, s2 & 0xFFFF, 0)


def decode_signals(msg_id: int, payload: bytes) -> tuple[int, int, int]:
    """페이로드에서 신호 3개를 읽는다. 조향각(0x121) 첫 신호는 부호 있는 16비트."""
    if len(payload) < 6:
        raise ValueError(f"signal payload must be at least 6 bytes, got {len(payload)}")
    s0, s1, s2 = struct.unpack(">HHH", payload[:6])
    if msg_id == MSG_STEER_ANGLE and s0 >= 0x8000:
        s0 -= 0x10000
    return (int(s0), int(s1), int(s2))


def encode_pdu(
    src_port: str,
    msg_id: int,
    seq: int,
    priority: int,
    dlc: int,
    flags: int,
    payload: bytes,
) -> bytes:
    """18바이트 PDU 를 만든다(앞 16바이트 CRC-16/CCITT-FALSE 덧붙임)."""
    if len(payload) != PAYLOAD_LEN:
        raise ValueError(f"payload must be {PAYLOAD_LEN} bytes, got {len(payload)}")
    head = _HEADER_STRUCT.pack(
        SOURCE_PORTS.index(src_port),
        msg_id & 0xFFFF,
        seq & 0xFFFF,
        priority & 0xFF,
        dlc & 0xFF,
        flags & 0xFF,
        payload,
    )
    return head + struct.pack(">H", crc16_ccitt_false(head))


def decode_pdu(raw: bytes) -> Pdu:
    """18바이트 PDU 를 디코드하고 CRC-16 을 다시 계산한다."""
    if len(raw) != PDU_LEN:
        raise ValueError(f"PDU must be {PDU_LEN} bytes, got {len(raw)}")
    src_idx, msg_id, seq, priority, dlc, flags, payload = _HEADER_STRUCT.unpack(
        raw[:PDU_BODY_LEN]
    )
    stored = struct.unpack(">H", raw[PDU_BODY_LEN:PDU_LEN])[0]
    calc = crc16_ccitt_false(raw[:PDU_BODY_LEN])
    src = SOURCE_PORTS[src_idx] if src_idx < len(SOURCE_PORTS) else f"#{src_idx}"
    return Pdu(
        src_port=src,
        msg_id=int(msg_id),
        seq=int(seq),
        priority=int(priority),
        dlc=int(dlc),
        flags=int(flags),
        payload=bytes(payload),
        crc=int(stored),
        crc_ok=stored == calc,
    )


# ── 우선순위 스케줄러(공유 이그레스 링크) ────────────────────────────────────


@dataclass(frozen=True)
class QueuedFrame:
    """이그레스 큐에 들어간 프레임 1개(라우팅 표 행에서 채운 메타데이터)."""

    emit_t: int
    dst: str
    msg_id: int
    name: str
    src_port: str
    seq: int
    priority: int
    dlc: int
    flags: int
    signals: tuple[int, int, int]
    safety: bool


class EgressScheduler:
    """공유 이그레스 링크 1개 — 우선순위 큐 8단(단별 8칸) · 틱당 1프레임 전송.

    정상 모드(`inverted=False`)는 번호가 작은 우선순위(0)부터 꺼낸다. 결함
    주입(`inverted=True`)은 반대로 번호가 큰 우선순위부터 꺼내 우선순위를
    뒤집는다. 어느 모드든 큐가 가득 차면 그 프레임을 버린다(오버플로).
    """

    def __init__(
        self,
        *,
        levels: int = PRIORITY_LEVELS,
        capacity: int = QUEUE_CAPACITY_PER_PRIORITY,
    ) -> None:
        self.levels = levels
        self.capacity = capacity
        self.queues: list[deque[QueuedFrame]] = [deque() for _ in range(levels)]
        self.overflow_counts: dict[int, int] = {p: 0 for p in range(levels)}
        self.enqueued_counts: dict[int, int] = {p: 0 for p in range(levels)}
        self.delivered_counts: dict[int, int] = {p: 0 for p in range(levels)}
        self.max_depth: dict[int, int] = {p: 0 for p in range(levels)}
        self.max_total_depth = 0
        self._total_depth = 0
        self.waiting_safety = 0

    def enqueue(self, frame: QueuedFrame) -> bool:
        """프레임을 우선순위 큐에 넣는다. 큐가 가득 차면 버리고 False."""
        level = max(0, min(self.levels - 1, frame.priority))
        queue = self.queues[level]
        if len(queue) >= self.capacity:
            self.overflow_counts[level] += 1
            return False
        queue.append(frame)
        self.enqueued_counts[level] += 1
        self._total_depth += 1
        if self._total_depth > self.max_total_depth:
            self.max_total_depth = self._total_depth
        if len(queue) > self.max_depth[level]:
            self.max_depth[level] = len(queue)
        if frame.safety:
            self.waiting_safety += 1
        return True

    def _pick_level(self, *, inverted: bool) -> int | None:
        order = (
            range(self.levels - 1, -1, -1) if inverted else range(self.levels)
        )
        for level in order:
            if self.queues[level]:
                return level
        return None

    def dequeue(self, *, inverted: bool = False) -> QueuedFrame | None:
        """한 틱에 프레임 1개를 꺼낸다(비어 있으면 None)."""
        level = self._pick_level(inverted=inverted)
        if level is None:
            return None
        frame = self.queues[level].popleft()
        self.delivered_counts[level] += 1
        self._total_depth -= 1
        if frame.safety:
            self.waiting_safety -= 1
        return frame

    def waiting_safety_dsts(self) -> set[str]:
        """큐에서 대기 중인 안전 프레임들의 목적지 컨슈머 집합."""
        return {
            frame.dst
            for queue in self.queues
            for frame in queue
            if frame.safety
        }

    def total_depth(self) -> int:
        return self._total_depth

    def max_queue_depth(self) -> int:
        """우선순위 단을 합친 최대 대기 프레임 수."""
        return self.max_total_depth

    def max_level_depth(self) -> int:
        """한 우선순위 단에서의 최대 깊이(단별 용량 8칸 대비)."""
        return max(self.max_depth.values())

    def total_overflows(self) -> int:
        return sum(self.overflow_counts.values())


# ── 게이트웨이 감독 ──────────────────────────────────────────────────────────


class GatewaySupervisor:
    """게이트웨이 측 감독 — 역전 · 지연 예산 · 큐 오버플로 · 표 무결성."""

    def __init__(
        self,
        *,
        budgets: dict[str, int] | None = None,
        audit_period_ms: int = AUDIT_PERIOD_MS,
        audit_phase_ms: int = AUDIT_PHASE_MS,
        anomaly_clear_ms: int = GW_ANOMALY_CLEAR_MS,
    ) -> None:
        self.budgets: dict[str, int] = dict(
            LATENCY_BUDGET_MS if budgets is None else budgets
        )
        self.audit_period_ms = audit_period_ms
        self.audit_phase_ms = audit_phase_ms
        self.anomaly_clear_ms = anomaly_clear_ms
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.inversion_events = 0
        self.inversion_affected: dict[str, int] = {c: 0 for c in CONSUMER_NAMES}
        self.latency_violations: dict[str, int] = {c: 0 for c in CONSUMER_NAMES}
        self.queue_overflow_total = 0
        self.queue_overflow_by_level: dict[int, int] = {}
        self.audit_checks = 0
        self.audit_failures = 0
        self.audit_mismatch = False
        self.max_latency_ms = 0
        self.max_latency_by_consumer: dict[str, int] = {
            c: 0 for c in CONSUMER_NAMES
        }
        self.last_anomaly_t: int | None = None
        self.anomaly_events = 0

    def _record(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.last_anomaly_t = t
        self.anomaly_events += 1

    def anomaly_active(self, t: int) -> bool:
        """마지막 게이트웨이 이상 이벤트로부터 `anomaly_clear_ms` 안인가."""
        if self.last_anomaly_t is None:
            return False
        return t < self.last_anomaly_t + self.anomaly_clear_ms

    def note_overflow(self, t: int, level: int) -> None:
        self.queue_overflow_total += 1
        self.queue_overflow_by_level[level] = (
            self.queue_overflow_by_level.get(level, 0) + 1
        )
        self._record(t, "queue_overflow")

    def note_priority_inversion(self, t: int, waiting_dsts: set[str]) -> None:
        self.inversion_events += 1
        for dst in waiting_dsts:
            self.inversion_affected[dst] += 1
        self._record(t, "priority_inversion")

    def note_latency(self, t: int, frame: QueuedFrame, latency_ms: int) -> None:
        """프레임 1개의 이그레스 지연을 기록하고 예산 초과면 결함으로 남긴다."""
        if latency_ms > self.max_latency_ms:
            self.max_latency_ms = latency_ms
        if latency_ms > self.max_latency_by_consumer[frame.dst]:
            self.max_latency_by_consumer[frame.dst] = latency_ms
        budget = self.budgets.get(frame.dst, 50)
        if latency_ms > budget:
            self.latency_violations[frame.dst] += 1
            self._record(t, "latency_budget_exceeded")

    def audit_due(self, t: int) -> bool:
        return t % self.audit_period_ms == self.audit_phase_ms

    def check_table(self, t: int, table: RouteTable, golden_digest: str) -> bool:
        """라우팅 표 주기 무결성 검사. 골든 다이제스트와 다르면 결함 기록."""
        self.audit_checks += 1
        ok = table.digest() == golden_digest
        self.audit_mismatch = not ok
        if not ok:
            self.audit_failures += 1
            self._record(t, "route_table_integrity_error")
        return ok

    def total_latency_violations(self) -> int:
        return sum(self.latency_violations.values())


# ── 컨슈머 측 수신기 ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ReceiveOutcome:
    """프레임 1개에 대한 컨슈머 판정."""

    accepted: bool
    reason: str | None
    msg_id: int
    seq: int
    state: str


class EgressConsumer:
    """컨슈머 측 수신 검사 — 누출 · 발신자 · 길이 · 시퀀스 · 범위 · 타임아웃.

    검사 순서: 기대 목록(누출) → 발신 포트 → DLC → 시퀀스 델타 → 신호 범위.
    오류 1회는 WARN, 2연속은 SAFE, 정상 3연속에 SAFE 해제. 시퀀스 델타 2
    (1프레임 단독 누락)는 허용, 3 이상은 시퀀스 오류로 현재 시퀀스에 재동기.
    타임아웃 뒤 첫 프레임도 재동기로 받는다.
    """

    def __init__(
        self,
        name: str,
        expected: dict[int, ExpectedMessage],
        *,
        timeout_ms: int = MESSAGE_TIMEOUT_MS,
        max_tolerated_gap: int = MAX_TOLERATED_GAP,
    ) -> None:
        self.name = name
        self.expected = dict(expected)
        self.timeout_ms = timeout_ms
        self.max_tolerated_gap = max_tolerated_gap
        self.state = ConsumerState.NOMINAL
        self.consecutive_errors = 0
        self.valid_streak = 0
        self.last_seq: dict[int, int | None] = {m: None for m in self.expected}
        self.last_rx_time: dict[int, int] = {m: 0 for m in self.expected}
        self.loss_latched: set[int] = set()
        self.resync_pending: set[int] = set()
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.accepted_count = 0
        self.rejected_count = 0
        self.tolerated_gaps = 0
        self.resyncs = 0
        self.leak_counts: dict[int, int] = {}
        self.last_accepted: dict[int, tuple[int, int, int]] = {}

    # ── 내부 ──
    def _record(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))

    def _fail(self, t: int, kind: str, msg_id: int, seq: int) -> ReceiveOutcome:
        self.consecutive_errors += 1
        self.valid_streak = 0
        self._record(t, kind)
        if self.consecutive_errors >= SAFE_ERROR_THRESHOLD:
            self.state = ConsumerState.SAFE
        else:
            self.state = ConsumerState.WARN
        self.rejected_count += 1
        return ReceiveOutcome(
            accepted=False,
            reason=kind,
            msg_id=msg_id,
            seq=seq,
            state=str(self.state),
        )

    def _accept(self, t: int, frame: QueuedFrame) -> ReceiveOutcome:
        self.consecutive_errors = 0
        self.valid_streak += 1
        if self.state is ConsumerState.SAFE:
            if self.valid_streak >= HEAL_VALID_FRAMES:
                self.state = ConsumerState.NOMINAL
        elif self.state is ConsumerState.WARN:
            self.state = ConsumerState.NOMINAL
        self.accepted_count += 1
        self.last_accepted[frame.msg_id] = frame.signals
        return ReceiveOutcome(
            accepted=True,
            reason=None,
            msg_id=frame.msg_id,
            seq=frame.seq,
            state=str(self.state),
        )

    # ── 수신 ──
    def receive(self, t: int, frame: QueuedFrame) -> ReceiveOutcome:
        """프레임 1개를 검사한다."""
        exp = self.expected.get(frame.msg_id)
        if exp is None:
            self.leak_counts[frame.msg_id] = (
                self.leak_counts.get(frame.msg_id, 0) + 1
            )
            return self._fail(t, "route_leak", frame.msg_id, frame.seq)
        self.last_rx_time[frame.msg_id] = t
        was_lost = frame.msg_id in self.loss_latched
        self.loss_latched.discard(frame.msg_id)
        if frame.src_port != exp.src_port:
            return self._fail(t, "source_mismatch", frame.msg_id, frame.seq)
        if frame.dlc != exp.dlc:
            return self._fail(t, "pdu_length_error", frame.msg_id, frame.seq)
        last = self.last_seq[frame.msg_id]
        if was_lost:
            self.last_seq[frame.msg_id] = frame.seq
            self.resync_pending.discard(frame.msg_id)
            self.resyncs += 1
        elif last is None:
            self.last_seq[frame.msg_id] = frame.seq
        else:
            delta = (frame.seq - last) % COUNTER_MOD
            if delta == 0:
                return self._fail(
                    t, "duplicate_delivery", frame.msg_id, frame.seq
                )
            self.last_seq[frame.msg_id] = frame.seq
            if delta > self.max_tolerated_gap:
                self.resyncs += 1
                return self._fail(t, "sequence_error", frame.msg_id, frame.seq)
            if delta == 2:
                self.tolerated_gaps += 1
        if not signals_in_range(exp.signals, frame.signals):
            return self._fail(
                t, "plausibility_range_error", frame.msg_id, frame.seq
            )
        return self._accept(t, frame)

    # ── 1 ms 틱: 기대 메시지 타임아웃 ──
    def step(self, t: int) -> None:
        for msg_id in self.expected:
            if msg_id in self.loss_latched:
                continue
            if t - self.last_rx_time[msg_id] < self.timeout_ms:
                continue
            self.loss_latched.add(msg_id)
            self.resync_pending.add(msg_id)
            self._record(t, "route_loss")
            self.consecutive_errors = max(
                self.consecutive_errors + 1, SAFE_ERROR_THRESHOLD
            )
            self.valid_streak = 0
            self.state = ConsumerState.SAFE
