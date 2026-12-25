"""차량 SW QA #7 — 가상 차량 시간 동기화(gPTP / IEEE 802.1AS 스타일).

표준 라이브러리만으로 gPTP 메시지 코덱(Sync · Follow_Up · Pdelay_Req ·
Pdelay_Resp · Pdelay_Resp_Follow_Up · Announce)과 수신 포트의 시간 동기화 감독
로직(`GptpPort`)을 만든다. 실제 차량·이더넷 스택·하드웨어 PTP 타임스탬핑 NIC·
IEEE 802.1AS/TSN 적합성 인증 실측이 아니다. 합성 가상 시계 상수(ms·ns·ppm)는
모의 값이다.

    · 메시지 헤더 34바이트: transportSpecific·messageType, versionPTP 2,
      messageLength, domainNumber, flags(twoStep 0x0200), correctionField
      (부호 있는 64비트, 2^-16 ns 단위), sourcePortIdentity(10B),
      sequenceId, controlField, logMessageInterval
    · 본문: Sync·Follow_Up·Pdelay_Req 10바이트(타임스탬프 48비트 초 + 32비트
      나노초), Pdelay_Resp·Pdelay_Resp_Follow_Up 20바이트(타임스탬프 +
      requestingPortIdentity), Announce 30바이트(우선순위·품질·GM ID)
    · 감독 임계(합성): Sync 타임아웃 1,000 ms · Follow_Up 50 ms · Pdelay 150 ms
      (재시도 100 ms) · GM 타임아웃 750 ms · 페일오버 한계 1,000 ms ·
      드리프트 한계 100 ppm · 오프셋 경보 1,500 ns · 잠금 밴드 500 ns ·
      스텝 임계 100 µs · 보정 필드 상한 1 ms

    from experiments.vehicle_sw.time_sync_gptp.gptp import (
        GptpMessage, GptpPort, MessageType, decode_message, encode_message,
    )
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from enum import Enum, IntEnum

# ── 합성 가상 시계 상수 ──────────────────────────────────────────────────────
GM_EPOCH_NS = 1_700_000_000 * 1_000_000_000  # 2023-11-14 무렵의 합성 기준 시각
PTP_VERSION = 2
TRANSPORT_SPECIFIC_8021AS = 0x01
HEADER_LEN = 34
TS_LEN = 10
PORT_ID_LEN = 10
RAW_SCALE = 1 << 16  # correctionField 2^-16 ns 단위
FLAG_TWO_STEP = 0x0200

SYNC_INTERVAL_MS = 125.0
ANNOUNCE_INTERVAL_MS = 250.0
PDELAY_INTERVAL_MS = 500.0
FIRST_PDELAY_MS = 10.0
ANNOUNCE_FIRST_MS = 50.0

SYNC_TIMEOUT_MS = 1_000.0
FOLLOW_UP_TIMEOUT_MS = 50.0
PDELAY_TIMEOUT_MS = 150.0
PDELAY_RETRY_MS = 100.0
GM_TIMEOUT_MS = 750.0
FAILOVER_LIMIT_MS = 1_000.0
FAILOVER_MARGIN_MS = FAILOVER_LIMIT_MS - GM_TIMEOUT_MS

DRIFT_LIMIT_PPM = 100.0
MAX_SERVO_PPM = 400.0
OFFSET_ALARM_NS = 1_500
LOCK_BAND_NS = 500
STEP_THRESHOLD_NS = 100_000
MAX_CORRECTION_NS = 1_000_000
PHASE_SLEW_MAX_NS = 20_000
PDELAY_MAX_ROUND_TRIP_NS = 200_000
DRIFT_EWMA_ALPHA = 0.25

#: 가상 환경 지연(합성 값) — gptp_sim 이 사용한다.
GM_BRIDGE_DELAY_NS = 600
BRIDGE_RESIDENCE_NS = 1_200
BRIDGE_RESIDENCE_JITTER_NS = 200
LINK_DELAY_NS = 500
PDELAY_TURNAROUND_NS = 200
FOLLOW_UP_DELAY_MS = 0.2
ANNOUNCE_DELAY_MS = 0.15

DEFAULT_DOMAIN = 0


class MessageType(IntEnum):
    """gPTP 메시지 종류(transportSpecific 뒤 4비트)."""

    SYNC = 0x00
    PDELAY_REQ = 0x02
    PDELAY_RESP = 0x03
    FOLLOW_UP = 0x08
    PDELAY_RESP_FOLLOW_UP = 0x0A
    ANNOUNCE = 0x0B


BODY_LEN: dict[int, int] = {
    int(MessageType.SYNC): 10,
    int(MessageType.PDELAY_REQ): 10,
    int(MessageType.FOLLOW_UP): 10,
    int(MessageType.PDELAY_RESP): 20,
    int(MessageType.PDELAY_RESP_FOLLOW_UP): 20,
    int(MessageType.ANNOUNCE): 30,
}

CONTROL_FIELD: dict[int, int] = {
    int(MessageType.SYNC): 0x00,
    int(MessageType.FOLLOW_UP): 0x02,
    int(MessageType.PDELAY_REQ): 0x05,
    int(MessageType.PDELAY_RESP): 0x05,
    int(MessageType.PDELAY_RESP_FOLLOW_UP): 0x05,
    int(MessageType.ANNOUNCE): 0x05,
}

#: 감독이 남기는 탐지 사유 코드 12개
FAULT_REASONS: tuple[str, ...] = (
    "sync_timeout",
    "followup_missing",
    "pdelay_timeout",
    "clock_drift_excess",
    "asymmetric_path_delay",
    "step_jump_forward",
    "step_jump_backward",
    "timestamp_inversion",
    "domain_id_mismatch",
    "gm_failover_slow",
    "sequence_id_dup_or_skip",
    "correction_field_overflow",
)

REASON_MEANINGS: dict[str, str] = {
    "sync_timeout": "1,000 ms 동안 유효 Sync/Follow_Up 없음 → 홀드오버",
    "followup_missing": "two-step Sync 뒤 50 ms 안에 Follow_Up 없음 → Sync 폐기",
    "pdelay_timeout": (
        "Pdelay 응답 150 ms 타임아웃 → 경로 지연 갱신 중지·100 ms 뒤 재시도"
    ),
    "clock_drift_excess": "추정 드리프트 100 ppm 초과 → 주파수 보상(servo) 적용",
    "asymmetric_path_delay": (
        "드리프트·스텝 없이 오프셋 1,500 ns 초과 → 비대칭 표본 거부"
    ),
    "step_jump_forward": (
        "잠금 뒤 +100 µs 이상 순간 오프셋 점프 → 시계 되돌림"
    ),
    "step_jump_backward": (
        "잠금 뒤 -100 µs 이상 순간 오프셋 점프 → 시계 되돌림"
    ),
    "timestamp_inversion": "Follow_Up 원점 타임스탬프가 직전보다 뒤로 감 → 표본 거부",
    "domain_id_mismatch": "기대 도메인(0) 밖 메시지 → 폐기",
    "gm_failover_slow": "GM 상실 뒤 1,000 ms 안에 새 GM 인수 실패 → 경보·홀드오버",
    "sequence_id_dup_or_skip": (
        "sequenceId 중복(0차) 또는 건너뜀(2차 이상) → 폐기·재동기"
    ),
    "correction_field_overflow": (
        "correctionField 해석값 1 ms 초과(64비트 랩) → 표본 거부"
    ),
}


class DecodeError(ValueError):
    """메시지 디코드 실패 — reason 에 truncated·bad_version·length_mismatch 등."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


@dataclass(frozen=True)
class GptpMessage:
    """gPTP 메시지 한 개(헤더 34바이트 + 본문)."""

    message_type: int
    domain_number: int = DEFAULT_DOMAIN
    flags: int = FLAG_TWO_STEP
    correction_raw: int = 0
    source_clock_id: int = 0
    source_port: int = 1
    sequence_id: int = 0
    control_field: int = 0
    log_message_interval: int = -3
    timestamp_ns: int = 0
    requesting_clock_id: int = 0
    requesting_port: int = 0
    gm_priority1: int = 128
    gm_clock_quality: int = 0x4A
    grandmaster_clock_id: int = 0

    @property
    def two_step(self) -> bool:
        return bool(self.flags & FLAG_TWO_STEP)


# ── 타임스탬프·포트 ID·보정 필드 도우미 ───────────────────────────────────────
def timestamp_to_bytes(ns: int) -> bytes:
    """48비트 초 + 32비트 나노초(합성 코덱은 둘 다 빅엔디언)."""
    if ns < 0:
        raise ValueError("timestamp must be non-negative")
    seconds, nanos = divmod(ns, 1_000_000_000)
    return seconds.to_bytes(6, "big") + nanos.to_bytes(4, "big")


def bytes_to_timestamp(data: bytes) -> int:
    """10바이트 타임스탬프 → 나노초."""
    if len(data) != TS_LEN:
        raise DecodeError("truncated", f"timestamp len {len(data)}")
    seconds = int.from_bytes(data[:6], "big")
    nanos = int.from_bytes(data[6:10], "big")
    return seconds * 1_000_000_000 + nanos


def port_identity_to_bytes(clock_id: int, port: int) -> bytes:
    """clockIdentity 8바이트 + portNumber 2바이트."""
    return clock_id.to_bytes(8, "big") + port.to_bytes(2, "big")


def bytes_to_port_identity(data: bytes) -> tuple[int, int]:
    """10바이트 PortIdentity → (clockIdentity, portNumber)."""
    if len(data) != PORT_ID_LEN:
        raise DecodeError("truncated", f"port identity len {len(data)}")
    return int.from_bytes(data[:8], "big"), int.from_bytes(data[8:10], "big")


def ns_to_correction_raw(ns: int) -> int:
    """나노초 → correctionField 2^-16 ns 정수."""
    return ns * RAW_SCALE


def correction_raw_to_ns(raw: int) -> int:
    """correctionField 정수 → 반올림한 나노초."""
    if raw >= 0:
        return (raw + RAW_SCALE // 2) // RAW_SCALE
    return -((-raw + RAW_SCALE // 2) // RAW_SCALE)


def correction_overflowed(raw: int) -> bool:
    """해석한 보정값이 상한(±1 ms)을 넘거나 64비트 랩 흔적이 있는지."""
    if raw <= -(1 << 62) or raw >= (1 << 62):
        return True
    return abs(correction_raw_to_ns(raw)) > MAX_CORRECTION_NS


# ── 메시지 인코드·디코드 ────────────────────────────────────────────────────
def encode_message(msg: GptpMessage) -> bytes:
    """`GptpMessage` → 바이트열(헤더 34 + 본문)."""
    mtype = msg.message_type
    if mtype not in BODY_LEN:
        raise ValueError(f"unknown message type: {mtype}")
    body_len = BODY_LEN[mtype]
    total = HEADER_LEN + body_len
    head = bytearray(HEADER_LEN)
    head[0] = ((TRANSPORT_SPECIFIC_8021AS & 0x0F) << 4) | (mtype & 0x0F)
    head[1] = PTP_VERSION & 0x0F
    head[2:4] = total.to_bytes(2, "big")
    head[4] = msg.domain_number & 0xFF
    head[5] = 0
    head[6:8] = (msg.flags & 0xFFFF).to_bytes(2, "big")
    head[8:16] = int(msg.correction_raw).to_bytes(8, "big", signed=True)
    head[16:20] = b"\x00\x00\x00\x00"
    head[20:28] = msg.source_clock_id.to_bytes(8, "big")
    head[28:30] = msg.source_port.to_bytes(2, "big")
    head[30:32] = (msg.sequence_id & 0xFFFF).to_bytes(2, "big")
    control = msg.control_field or CONTROL_FIELD[mtype]
    head[32] = control & 0xFF
    head[33] = msg.log_message_interval.to_bytes(1, "big", signed=True)[0]

    body = bytearray()
    if mtype in (
        int(MessageType.SYNC),
        int(MessageType.FOLLOW_UP),
        int(MessageType.PDELAY_REQ),
    ):
        body += timestamp_to_bytes(msg.timestamp_ns)
    elif mtype in (
        int(MessageType.PDELAY_RESP),
        int(MessageType.PDELAY_RESP_FOLLOW_UP),
    ):
        body += timestamp_to_bytes(msg.timestamp_ns)
        body += port_identity_to_bytes(msg.requesting_clock_id, msg.requesting_port)
    elif mtype == int(MessageType.ANNOUNCE):
        body += timestamp_to_bytes(msg.timestamp_ns)  # originTimestamp
        body += (0).to_bytes(2, "big")  # currentUtcOffset
        body += b"\x00"  # reserved
        body += bytes([msg.gm_priority1 & 0xFF])
        body += (msg.gm_clock_quality & 0xFFFFFFFF).to_bytes(4, "big")
        body += b"\x80"  # grandmasterPriority2
        body += msg.grandmaster_clock_id.to_bytes(8, "big")
        body += (0).to_bytes(2, "big")  # stepsRemoved
        body += b"\x20"  # timeSource(내부 오실레이터)
    if len(body) != body_len:
        raise AssertionError("body length mismatch in encoder")
    return bytes(head) + bytes(body)


def decode_message(data: bytes) -> GptpMessage:
    """바이트열 → `GptpMessage`. 형식 오류는 `DecodeError`."""
    if len(data) < HEADER_LEN:
        raise DecodeError("truncated", f"len {len(data)} < {HEADER_LEN}")
    mtype = data[0] & 0x0F
    version = data[1] & 0x0F
    if version != PTP_VERSION:
        raise DecodeError("bad_version", f"version {version}")
    msg_len = int.from_bytes(data[2:4], "big")
    if msg_len != len(data):
        raise DecodeError("length_mismatch", f"field {msg_len} != actual {len(data)}")
    if mtype not in BODY_LEN:
        raise DecodeError("unknown_type", f"type 0x{mtype:02X}")
    body = data[HEADER_LEN:]
    if len(body) != BODY_LEN[mtype]:
        raise DecodeError("body_length_mismatch", f"len {len(body)}")
    flags = int.from_bytes(data[6:8], "big")
    corr = int.from_bytes(data[8:16], "big", signed=True)
    source_clock = int.from_bytes(data[20:28], "big")
    source_port = int.from_bytes(data[28:30], "big")
    seq = int.from_bytes(data[30:32], "big")
    control = data[32]
    log_interval = int.from_bytes(data[33:34], "big", signed=True)

    fields: dict[str, int] = {}
    if mtype in (
        int(MessageType.SYNC),
        int(MessageType.FOLLOW_UP),
        int(MessageType.PDELAY_REQ),
    ):
        fields["timestamp_ns"] = bytes_to_timestamp(body[:TS_LEN])
    elif mtype in (
        int(MessageType.PDELAY_RESP),
        int(MessageType.PDELAY_RESP_FOLLOW_UP),
    ):
        fields["timestamp_ns"] = bytes_to_timestamp(body[:TS_LEN])
        req_clock, req_port = bytes_to_port_identity(body[TS_LEN:TS_LEN + PORT_ID_LEN])
        fields["requesting_clock_id"] = req_clock
        fields["requesting_port"] = req_port
    elif mtype == int(MessageType.ANNOUNCE):
        fields["timestamp_ns"] = bytes_to_timestamp(body[:TS_LEN])
        fields["gm_priority1"] = body[13]
        fields["gm_clock_quality"] = int.from_bytes(body[14:18], "big")
        fields["grandmaster_clock_id"] = int.from_bytes(body[19:27], "big")
    return GptpMessage(
        message_type=mtype,
        domain_number=data[4],
        flags=flags,
        correction_raw=corr,
        source_clock_id=source_clock,
        source_port=source_port,
        sequence_id=seq,
        control_field=control,
        log_message_interval=log_interval,
        **fields,
    )


def build_sync(
    *,
    sequence_id: int,
    source_clock_id: int,
    domain_number: int = DEFAULT_DOMAIN,
    correction_raw: int = 0,
    source_port: int = 1,
) -> GptpMessage:
    """two-step Sync 메시지(본문 타임스탬프 0)."""
    return GptpMessage(
        message_type=int(MessageType.SYNC),
        domain_number=domain_number,
        flags=FLAG_TWO_STEP,
        correction_raw=correction_raw,
        source_clock_id=source_clock_id,
        source_port=source_port,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.SYNC)],
        log_message_interval=-3,
        timestamp_ns=0,
    )


def build_follow_up(
    *,
    sequence_id: int,
    source_clock_id: int,
    origin_ns: int,
    correction_raw: int = 0,
    domain_number: int = DEFAULT_DOMAIN,
    source_port: int = 1,
) -> GptpMessage:
    """Follow_Up 메시지(preciseOriginTimestamp + correctionField)."""
    return GptpMessage(
        message_type=int(MessageType.FOLLOW_UP),
        domain_number=domain_number,
        flags=FLAG_TWO_STEP,
        correction_raw=correction_raw,
        source_clock_id=source_clock_id,
        source_port=source_port,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.FOLLOW_UP)],
        log_message_interval=-3,
        timestamp_ns=origin_ns,
    )


def build_pdelay_req(
    *, sequence_id: int, source_clock_id: int, domain_number: int = DEFAULT_DOMAIN
) -> GptpMessage:
    """Pdelay_Req 메시지."""
    return GptpMessage(
        message_type=int(MessageType.PDELAY_REQ),
        domain_number=domain_number,
        flags=0,
        source_clock_id=source_clock_id,
        source_port=1,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.PDELAY_REQ)],
        log_message_interval=0,
    )


def build_pdelay_resp(
    *,
    sequence_id: int,
    source_clock_id: int,
    request_receipt_ns: int,
    requesting_clock_id: int,
    requesting_port: int = 1,
    domain_number: int = DEFAULT_DOMAIN,
) -> GptpMessage:
    """Pdelay_Resp 메시지(requestReceiptTimestamp t2 + 요청 포트)."""
    return GptpMessage(
        message_type=int(MessageType.PDELAY_RESP),
        domain_number=domain_number,
        flags=0,
        source_clock_id=source_clock_id,
        source_port=1,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.PDELAY_RESP)],
        log_message_interval=0,
        timestamp_ns=request_receipt_ns,
        requesting_clock_id=requesting_clock_id,
        requesting_port=requesting_port,
    )


def build_pdelay_resp_follow_up(
    *,
    sequence_id: int,
    source_clock_id: int,
    response_origin_ns: int,
    requesting_clock_id: int,
    requesting_port: int = 1,
    domain_number: int = DEFAULT_DOMAIN,
) -> GptpMessage:
    """Pdelay_Resp_Follow_Up 메시지(responseOriginTimestamp t3)."""
    return GptpMessage(
        message_type=int(MessageType.PDELAY_RESP_FOLLOW_UP),
        domain_number=domain_number,
        flags=0,
        source_clock_id=source_clock_id,
        source_port=1,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.PDELAY_RESP_FOLLOW_UP)],
        log_message_interval=0,
        timestamp_ns=response_origin_ns,
        requesting_clock_id=requesting_clock_id,
        requesting_port=requesting_port,
    )


def build_announce(
    *,
    sequence_id: int,
    source_clock_id: int,
    grandmaster_clock_id: int,
    priority1: int = 128,
    origin_ns: int = 0,
    domain_number: int = DEFAULT_DOMAIN,
) -> GptpMessage:
    """Announce 메시지(BMCA 참고용 최소 본문)."""
    return GptpMessage(
        message_type=int(MessageType.ANNOUNCE),
        domain_number=domain_number,
        flags=0,
        source_clock_id=source_clock_id,
        source_port=1,
        sequence_id=sequence_id,
        control_field=CONTROL_FIELD[int(MessageType.ANNOUNCE)],
        log_message_interval=0,
        timestamp_ns=origin_ns,
        gm_priority1=priority1,
        grandmaster_clock_id=grandmaster_clock_id,
    )


# ── 수신 포트 상태·탐지·행동 ─────────────────────────────────────────────────
class PortStatus(Enum):
    """수신 포트 동기화 상태."""

    ACQUIRING = "ACQUIRING"
    LOCKED = "LOCKED"
    HOLDOVER = "HOLDOVER"


class ActionKind(Enum):
    """포트가 시뮬레이터(네트워크)에 내는 요청."""

    SEND_PDELAY_REQ = "SEND_PDELAY_REQ"


@dataclass(frozen=True)
class Detection:
    """감독이 남긴 탐지 하나."""

    code: str
    t_ms: float
    detail: str = ""


@dataclass(frozen=True)
class PortAction:
    """네트워크로 내는 요청 하나(sequenceId 포함)."""

    kind: ActionKind
    t_ms: float
    sequence_id: int = 0


@dataclass(frozen=True)
class PendingSync:
    """two-step Sync 를 받고 Follow_Up 을 기다리는 표본."""

    sequence_id: int
    rx_local_ns: int
    t_ms: float


@dataclass
class GptpPort:
    """가상 차량 ECU 하나의 gPTP 수신 포트 + 시간 동기화 감독·servo.

    시각 `t_ms` 는 가상 GM 기준 상대 시각이고, `local_offset_ns` 는 그 순간의
    참 로컬 시계 오프셋(로컬 - GM, ns)이다. `advance(t)` 가 (drift_ppm +
    servo_freq_ppm)·Δt 만큼 오프셋을 진행시킨다(1 ms × 1 ppm = 1 ns).
    """

    clock_id: int
    expected_domain: int = DEFAULT_DOMAIN
    port_number: int = 1
    initial_offset_ns: int = 0
    drift_ppm: float = 0.0
    t_ms: float = 0.0
    local_offset_ns: int = 0
    servo_freq_ppm: float = 0.0
    drift_est_ppm: float = 0.0
    status: PortStatus = PortStatus.ACQUIRING
    locked_once: bool = False
    lock_time_ms: float | None = None

    mean_path_delay_ns: int | None = None
    pdelay_valid: bool = False
    pdelay_seq: int = 0
    pdelay_pending: bool = False
    pdelay_send_t_ms: float = 0.0
    pdelay_send_t_local_ns: int = 0
    pdelay_resp_t4_local_ns: int = 0
    pdelay_resp_t2_ns: int = 0
    pdelay_resp_seq: int = 0
    pdelay_has_resp: bool = False

    pending_sync: PendingSync | None = None
    last_seq_id: int | None = None
    last_origin_ns: int | None = None
    prev_offset_after_ns: int = 0
    prev_follow_t_ms: float | None = None
    needs_acquire: bool = True
    acq_samples: int = 0

    gm_clock_id: int | None = None
    gm_lost: bool = False
    last_announce_t_ms: float | None = None
    last_sync_t_ms: float | None = None
    gm_epoch: int = 0
    sync_epoch: int = 0
    followup_epoch: int = 0
    pdelay_epoch: int = 0
    pdelay_tick_epoch: int = 0

    detections: list[Detection] = field(default_factory=list)
    actions: list[PortAction] = field(default_factory=list)

    # 관측 카운터
    accepted_syncs: int = 0
    rejected_samples: int = 0
    sync_timeouts: int = 0
    followup_missing_count: int = 0
    pdelay_timeouts: int = 0
    pdelay_successes: int = 0
    pdelay_retry_successes: int = 0
    drift_excess_count: int = 0
    drift_alarm_active: bool = False
    asym_rejections: int = 0
    step_rollbacks: int = 0
    step_forward_count: int = 0
    step_backward_count: int = 0
    inversion_count: int = 0
    domain_mismatch_count: int = 0
    gm_failover_slow_count: int = 0
    seq_dup_count: int = 0
    seq_skip_count: int = 0
    correction_overflow_count: int = 0
    gm_changes: int = 0

    _timers: list[tuple[float, int, str, str]] = field(default_factory=list)
    _seq: int = 0

    def __post_init__(self) -> None:
        self.local_offset_ns = self.initial_offset_ns
        self._schedule(FIRST_PDELAY_MS, "pdelay_tick", "0")

    # ── 시계·타이머 ────────────────────────────────────────────────────────
    def local_time_ns(self) -> int:
        """현재 t_ms 에서의 참 로컬 시계 값(ns)."""
        gm_time = GM_EPOCH_NS + round(self.t_ms * 1_000_000.0)
        return gm_time + self.local_offset_ns

    def adjust_clock_ns(self, delta_ns: int) -> None:
        """로컬 시계 위상 보정(양수면 로컬이 GM 쪽으로 앞당겨짐)."""
        self.local_offset_ns += delta_ns

    def inject_step_ns(self, delta_ns: int) -> None:
        """로컬 시계에 순간 스텝 주입(환경 결함)."""
        self.local_offset_ns += delta_ns

    def inject_drift_extra_ppm(self, extra_ppm: float) -> None:
        """로컬 오실레이터 드리프트에 추가 ppm 주입."""
        self.drift_ppm += extra_ppm

    def _schedule(self, deadline: float, tag: str, detail: str = "") -> None:
        self._seq += 1
        heapq.heappush(self._timers, (deadline, self._seq, tag, detail))

    def next_timer(self) -> float:
        """다음 내부 타이머 만기(없으면 inf)."""
        return self._timers[0][0] if self._timers else math.inf

    def advance(self, t_ms: float) -> None:
        """시각 t_ms 까지 오프셋을 진행하고 만기 타이머를 차례로 처리한다."""
        while self._timers and self._timers[0][0] <= t_ms + 1e-9:
            deadline, _seq, tag, detail = heapq.heappop(self._timers)
            self._integrate(deadline)
            self.t_ms = max(self.t_ms, deadline)
            self._fire(tag, detail, deadline)
        self._integrate(t_ms)
        self.t_ms = max(self.t_ms, t_ms)

    def _integrate(self, t_ms: float) -> None:
        dt = t_ms - self.t_ms
        if dt <= 0.0:
            return
        rate = self.drift_ppm + self.servo_freq_ppm
        self.local_offset_ns += round(rate * dt)

    def _fire(self, tag: str, detail: str, deadline: float) -> None:
        if tag == "pdelay_tick":
            if detail == f"{self.pdelay_tick_epoch}":
                self._start_pdelay()
        elif tag == "pdelay_timeout":
            if detail == f"{self.pdelay_epoch}" and self.pdelay_pending:
                self.pdelay_timeouts += 1
                self.pdelay_pending = False
                self.pdelay_valid = False
                self.pdelay_has_resp = False
                self._detect("pdelay_timeout", f"seq={self.pdelay_seq}")
                self.pdelay_tick_epoch += 1
                self._schedule(
                    self.t_ms + PDELAY_RETRY_MS,
                    "pdelay_tick",
                    f"{self.pdelay_tick_epoch}",
                )
        elif tag == "followup_timeout":
            if (
                self.pending_sync is not None
                and detail == f"{self.followup_epoch}"
            ):
                seq = self.pending_sync.sequence_id
                self.pending_sync = None
                self.followup_missing_count += 1
                self.rejected_samples += 1
                self._detect("followup_missing", f"seq={seq}")
        elif tag == "sync_timeout":
            if detail == f"{self.sync_epoch}" and not self.gm_lost:
                if self.last_sync_t_ms is not None:
                    self.sync_timeouts += 1
                    self.status = PortStatus.HOLDOVER
                    self.needs_acquire = False
                    self.pending_sync = None
                    self.last_seq_id = None
                    self._invalidate_followup()
                    self._detect(
                        "sync_timeout",
                        f"silence={self.t_ms - self.last_sync_t_ms:.3f}ms",
                    )
                    self.sync_epoch += 1
        elif tag == "gm_timeout":
            if (
                detail == f"{self.gm_epoch}"
                and not self.gm_lost
                and self.last_announce_t_ms is not None
            ):
                self.gm_lost = True
                self.status = PortStatus.HOLDOVER
                self.needs_acquire = True
                self.pending_sync = None
                self._invalidate_followup()
                self.sync_epoch += 1
                # 마지막 Announce + 1,000 ms 에 페일오버 한계 검사
                self._schedule(
                    self.last_announce_t_ms + FAILOVER_LIMIT_MS,
                    "failover_timeout",
                    f"{self.gm_epoch}",
                )
        elif tag == "failover_timeout":
            if detail == f"{self.gm_epoch}" and self.gm_lost:
                self.gm_failover_slow_count += 1
                delay = self.t_ms - (self.last_announce_t_ms or self.t_ms)
                self._detect("gm_failover_slow", f"silence={delay:.0f}ms")

    # ── Pdelay 교환 ────────────────────────────────────────────────────────
    def _start_pdelay(self) -> None:
        if self.pdelay_pending:
            return
        self.pdelay_seq = self.pdelay_seq + 1
        self.pdelay_pending = True
        self.pdelay_has_resp = False
        self.pdelay_send_t_ms = self.t_ms
        self.pdelay_send_t_local_ns = self.local_time_ns()
        self.actions.append(
            PortAction(ActionKind.SEND_PDELAY_REQ, self.t_ms, self.pdelay_seq)
        )
        self.pdelay_epoch += 1
        self._schedule(
            self.t_ms + PDELAY_TIMEOUT_MS, "pdelay_timeout", f"{self.pdelay_epoch}"
        )

    def _finish_pdelay_ok(self, mean_ns: int) -> None:
        self.mean_path_delay_ns = mean_ns
        self.pdelay_valid = True
        self.pdelay_pending = False
        self.pdelay_has_resp = False
        self.pdelay_successes += 1
        if self.pdelay_timeouts > 0:
            self.pdelay_retry_successes += 1
        self.pdelay_epoch += 1  # 타임아웃 타이머 무효화
        self.pdelay_tick_epoch += 1
        self._schedule(
            self.t_ms + PDELAY_INTERVAL_MS,
            "pdelay_tick",
            f"{self.pdelay_tick_epoch}",
        )

    # ── 메시지 수신 ────────────────────────────────────────────────────────
    def deliver(self, msg: GptpMessage, t_ms: float) -> None:
        """시각 t_ms 에 메시지 한 개를 전달한다."""
        self.advance(t_ms)
        mtype = msg.message_type
        if mtype == int(MessageType.SYNC):
            self._on_sync(msg)
        elif mtype == int(MessageType.FOLLOW_UP):
            self._on_follow_up(msg)
        elif mtype == int(MessageType.PDELAY_RESP):
            self._on_pdelay_resp(msg)
        elif mtype == int(MessageType.PDELAY_RESP_FOLLOW_UP):
            self._on_pdelay_resp_follow_up(msg)
        elif mtype == int(MessageType.ANNOUNCE):
            self._on_announce(msg)
        elif mtype == int(MessageType.PDELAY_REQ):
            # 요청은 브리지가 받는다 — 수신 포트는 무시
            return

    def _domain_ok(self, msg: GptpMessage) -> bool:
        if msg.domain_number != self.expected_domain:
            self.domain_mismatch_count += 1
            self._detect(
                "domain_id_mismatch",
                f"domain={msg.domain_number} expected={self.expected_domain}",
            )
            return False
        return True

    def _detect(self, code: str, detail: str = "") -> None:
        self.detections.append(Detection(code, self.t_ms, detail))

    def _invalidate_followup(self) -> None:
        self.followup_epoch += 1

    def _arm_sync_timeout(self) -> None:
        self.sync_epoch += 1
        if self.last_sync_t_ms is not None and not self.gm_lost:
            self._schedule(
                self.last_sync_t_ms + SYNC_TIMEOUT_MS,
                "sync_timeout",
                f"{self.sync_epoch}",
            )

    def _on_announce(self, msg: GptpMessage) -> None:
        if not self._domain_ok(msg):
            return
        changed = (
            self.gm_clock_id is not None
            and msg.source_clock_id != self.gm_clock_id
        )
        if changed or self.gm_lost:
            self.gm_changes += 1
            # 새 GM(또는 백업) 인수 — sequence·origin 기준을 새로 시작한다
            self.last_seq_id = None
            self.last_origin_ns = None
            self.needs_acquire = True
            self.acq_samples = 0
            self.prev_offset_after_ns = 0
            self.prev_follow_t_ms = None
            self.status = PortStatus.ACQUIRING
            self.gm_lost = False
            self.last_sync_t_ms = None
            self.sync_epoch += 1
        self.gm_epoch += 1  # gm_timeout·failover_timeout 무효화
        self.gm_clock_id = msg.source_clock_id
        self.last_announce_t_ms = self.t_ms
        self._schedule(
            self.t_ms + GM_TIMEOUT_MS, "gm_timeout", f"{self.gm_epoch}"
        )

    def _on_sync(self, msg: GptpMessage) -> None:
        if not self._domain_ok(msg):
            return
        if self.gm_lost:
            # 새 GM Announce 를 아직 못 받은 Sync 는 무시
            return
        if self.gm_clock_id is None:
            self.gm_clock_id = msg.source_clock_id
        elif msg.source_clock_id != self.gm_clock_id:
            return
        seq = msg.sequence_id & 0xFFFF
        if self.last_seq_id is not None:
            diff = (seq - self.last_seq_id) & 0xFFFF
            if diff == 0:
                self.seq_dup_count += 1
                self.rejected_samples += 1
                self._detect("sequence_id_dup_or_skip", f"dup seq={seq}")
                return
            if diff > 1:
                self.seq_skip_count += 1
                self._detect(
                    "sequence_id_dup_or_skip", f"skip {self.last_seq_id}->{seq}"
                )
                # 건너뛴 표본은 받아들이되 드리프트 기준은 새로 시작한다
                self.prev_follow_t_ms = None
                self.prev_offset_after_ns = 0
        self.last_seq_id = seq
        if self.pending_sync is not None:
            # 이전 Follow_Up 없이 새 Sync 가 왔다 — 조용히 대체
            self.pending_sync = None
        self.pending_sync = PendingSync(seq, self.local_time_ns(), self.t_ms)
        self.followup_epoch += 1
        self._schedule(
            self.t_ms + FOLLOW_UP_TIMEOUT_MS,
            "followup_timeout",
            f"{self.followup_epoch}",
        )
        self.last_sync_t_ms = self.t_ms
        self._arm_sync_timeout()

    def _on_follow_up(self, msg: GptpMessage) -> None:
        if not self._domain_ok(msg):
            return
        pending = self.pending_sync
        if pending is None or pending.sequence_id != (msg.sequence_id & 0xFFFF):
            return
        if correction_overflowed(msg.correction_raw):
            self.correction_overflow_count += 1
            self.rejected_samples += 1
            self._detect(
                "correction_field_overflow",
                f"raw={msg.correction_raw}",
            )
            self._clear_pending()
            return
        origin = msg.timestamp_ns
        if self.last_origin_ns is not None and origin <= self.last_origin_ns:
            self.inversion_count += 1
            self.rejected_samples += 1
            self._detect(
                "timestamp_inversion",
                f"delta={origin - self.last_origin_ns}ns",
            )
            self._clear_pending()
            return
        corr_ns = correction_raw_to_ns(msg.correction_raw)
        path_ns = self.mean_path_delay_ns or 0
        offset_meas = pending.rx_local_ns - (origin + corr_ns + path_ns)
        self.last_origin_ns = origin
        self.accepted_syncs += 1
        self._clear_pending()
        self._process_offset(offset_meas)

    def _clear_pending(self) -> None:
        self.pending_sync = None
        self._invalidate_followup()

    def _on_pdelay_resp(self, msg: GptpMessage) -> None:
        if not self._domain_ok(msg):
            return
        if not self.pdelay_pending:
            return
        if (msg.sequence_id & 0xFFFF) != (self.pdelay_seq & 0xFFFF):
            return
        if (
            msg.requesting_clock_id != self.clock_id
            or msg.requesting_port != self.port_number
        ):
            return
        self.pdelay_resp_t4_local_ns = self.local_time_ns()
        self.pdelay_resp_t2_ns = msg.timestamp_ns
        self.pdelay_resp_seq = msg.sequence_id
        self.pdelay_has_resp = True

    def _on_pdelay_resp_follow_up(self, msg: GptpMessage) -> None:
        if not self._domain_ok(msg):
            return
        if not self.pdelay_pending or not self.pdelay_has_resp:
            return
        if (msg.sequence_id & 0xFFFF) != (self.pdelay_resp_seq & 0xFFFF):
            return
        if (
            msg.requesting_clock_id != self.clock_id
            or msg.requesting_port != self.port_number
        ):
            return
        t1 = self.pdelay_send_t_local_ns
        t2 = self.pdelay_resp_t2_ns
        t3 = msg.timestamp_ns
        t4 = self.pdelay_resp_t4_local_ns
        round_trip = (t4 - t1) - (t3 - t2)
        if round_trip < 0 or round_trip > PDELAY_MAX_ROUND_TRIP_NS:
            return
        self._finish_pdelay_ok(round_trip // 2)

    # ── 오프셋 처리·servo ─────────────────────────────────────────────────
    def _process_offset(self, offset_meas: int) -> None:
        # 새 GM 인수 직후: 첫 표본은 조대 스텝, 둘째 표본에서 드리프트 추정·잠금
        if self.needs_acquire:
            if self.acq_samples == 0:
                self.adjust_clock_ns(-offset_meas)
                self.prev_offset_after_ns = 0
                self.prev_follow_t_ms = self.t_ms
                self.acq_samples = 1
                self.status = PortStatus.ACQUIRING
                return
            dt = self.t_ms - (self.prev_follow_t_ms or self.t_ms)
            delta = offset_meas - self.prev_offset_after_ns
            if dt > 0.0:
                rate_ppm = delta / dt
                intrinsic_ppm = rate_ppm - self.servo_freq_ppm
                self.drift_est_ppm = intrinsic_ppm
                self.servo_freq_ppm = max(
                    -MAX_SERVO_PPM, min(MAX_SERVO_PPM, -intrinsic_ppm)
                )
            self.adjust_clock_ns(-offset_meas)
            self.prev_offset_after_ns = 0
            self.prev_follow_t_ms = self.t_ms
            self.acq_samples += 1
            self.needs_acquire = False
            self.status = PortStatus.LOCKED
            self._mark_locked()
            return

        # 홀드오버에서 같은 GM 이 돌아오면 위상만 맞추고 잠금
        if self.status is PortStatus.HOLDOVER:
            self.adjust_clock_ns(-offset_meas)
            self.prev_offset_after_ns = 0
            self.prev_follow_t_ms = self.t_ms
            self.status = PortStatus.LOCKED
            return

        if self.prev_follow_t_ms is None:
            self.prev_offset_after_ns = offset_meas
            self.prev_follow_t_ms = self.t_ms
            return
        dt = self.t_ms - self.prev_follow_t_ms
        if dt <= 0.0:
            return
        delta = offset_meas - self.prev_offset_after_ns
        rate_ppm = delta / dt
        intrinsic_ppm = rate_ppm - self.servo_freq_ppm

        # 1) 순간 스텝 점프 — 기준 오프셋에서 100 µs 이상 벗어남
        if abs(delta) >= STEP_THRESHOLD_NS:
            if delta > 0:
                self.step_forward_count += 1
                self._detect("step_jump_forward", f"delta={delta}ns")
            else:
                self.step_backward_count += 1
                self._detect("step_jump_backward", f"delta={delta}ns")
            self.rejected_samples += 1
            self.adjust_clock_ns(-delta)
            self.step_rollbacks += 1
            self.prev_offset_after_ns = 0
            self.prev_follow_t_ms = self.t_ms
            return

        # 2) 드리프트 한계 초과 — 주파수 보상 적용·잔여 위상 slew
        if abs(intrinsic_ppm) > DRIFT_LIMIT_PPM:
            self.drift_excess_count += 1
            self.drift_est_ppm = intrinsic_ppm
            self.servo_freq_ppm = max(
                -MAX_SERVO_PPM, min(MAX_SERVO_PPM, -intrinsic_ppm)
            )
            if not self.drift_alarm_active:
                self.drift_alarm_active = True
                self._detect(
                    "clock_drift_excess",
                    f"drift={intrinsic_ppm:.1f}ppm",
                )
            phase = max(-PHASE_SLEW_MAX_NS, min(PHASE_SLEW_MAX_NS, offset_meas))
            self.adjust_clock_ns(-phase)
            self.prev_offset_after_ns = offset_meas - phase
            self.prev_follow_t_ms = self.t_ms
            return

        # 3) 오프셋 경보 밴드 초과 — 드리프트·스텝 없이 1,500 ns 넘음(비대칭)
        if abs(offset_meas) > OFFSET_ALARM_NS:
            self.asym_rejections += 1
            self.rejected_samples += 1
            self._detect(
                "asymmetric_path_delay",
                f"offset={offset_meas}ns",
            )
            return

        # 정상: 드리프트 EWMA 갱신·주파수 보상·위상 slew
        if abs(intrinsic_ppm) < DRIFT_LIMIT_PPM * 0.5:
            self.drift_alarm_active = False
        alpha = DRIFT_EWMA_ALPHA
        self.drift_est_ppm = (
            (1.0 - alpha) * self.drift_est_ppm + alpha * intrinsic_ppm
        )
        self.servo_freq_ppm = max(
            -MAX_SERVO_PPM, min(MAX_SERVO_PPM, -self.drift_est_ppm)
        )
        phase = max(-PHASE_SLEW_MAX_NS, min(PHASE_SLEW_MAX_NS, offset_meas))
        self.adjust_clock_ns(-phase)
        self.prev_offset_after_ns = offset_meas - phase
        self.prev_follow_t_ms = self.t_ms

    def _mark_locked(self) -> None:
        self.locked_once = True
        self.lock_time_ms = self.t_ms


class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    _MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.state = seed & self._MASK

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & self._MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self._MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self._MASK
        return z ^ (z >> 31)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))

    def randint(self, low: int, high: int) -> int:
        """폐구간 [low, high] 정수."""
        return low + int(self.next_u64() % (high - low + 1))


def median(values: list[float]) -> float:
    """중앙값(짝수 개면 가운데 두 값의 평균)."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("빈 목록의 중앙값은 없다")
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def wilson_upper_pct(k: int, n: int, z: float = 1.96) -> float:
    """Wilson 95 % 구간의 상한(백분율) — 0/n 에서도 상한을 준다."""
    if n <= 0:
        return 100.0
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return min(1.0, center + half) * 100.0
