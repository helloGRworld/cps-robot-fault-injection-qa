"""차량 SW QA #11 — 가상 크로스 도메인 파이프라인 모델(CODEC · ECU · DTC · UDS).

표준 라이브러리만으로 크로스 도메인 통합 파이프라인의 세 조각을 모델링한다.

  · CAN 프레임 코덱 — 8바이트 클래식 CAN 프레임(`0x180`, 차속):
    16비트 시퀀스 · 16비트 raw 차속(0.01 km/h/LSB) · E2E 제어 바이트
    (4비트 카운터 + alive 비트) · E2E CRC-8(SAE-J1850, DataID 0x0042 + 페이로드)
    · CAN CRC-16(CCITT-FALSE, 앞 6바이트).
  · SOME/IP 이벤트 코덱 — 16바이트 헤더 + 16바이트 페이로드(서비스 0x1234 ·
    이벤트 0x8001, can_seq · 게이트웨이 수신 시각 · 차속 ×100 · quality ·
    e2e_counter · flags · correlation_id).
  · UDS/DTC — 3바이트 DTC 13종(게이트웨이 7 · 컨슈머 6), 8비트 DTC 상태
    바이트(ISO 14229 스타일), `19 02` ReadDTCInformation · `14`
    ClearDiagnosticInformation · NRC `0x22`·`0x31` 응답.

`GatewayEcu`(수신 CRC/E2E 검증 · 매핑 · 송신 큐 · 타임아웃 감독 · DTC · UDS
서버)와 `ConsumerEcu`(상관 시각 · 범위 · 품질 · 타임아웃 · 유실률 감독 · 안전
상태)가 이 코덱 위에서 동작한다. 실제 차량·게이트웨이 ECU·CAN/Ethernet
하드웨어·AUTOSAR 스택이 아니라 합성 시뮬레이션 모델이며, 임계·시간 상수는
모두 합성 값이다.
"""

from __future__ import annotations

import struct
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import IntEnum

# ── 합성 상수 ────────────────────────────────────────────────────────────────
BASE_SEED = 20261235
DEFAULT_TRIALS = 200

#: 시간 상수(ms, 합성) — CAN 주기 · 도착 지연 예산 · E2E 타임아웃.
CAN_PERIOD_MS = 10
CAN_LATENCY_BUDGET_MS = 20
E2E_TIMEOUT_MS = 35
E2E_MAX_DELTA_COUNTER = 2
E2E_ERROR_THRESHOLD = 2
CAN_CRC_ERROR_THRESHOLD = 3
HEAL_VALID_FRAMES = 2

#: SOME/IP 감독(ms, 합성).
SOMEIP_LATENCY_BUDGET_MS = 50
SOMEIP_TIMEOUT_MS = 60
SOMEIP_AGE_MAX_MS = 250
SOMEIP_HEARTBEAT_PERIOD_MS = 10
SOMEIP_DROP_WINDOW_MS = 100
SOMEIP_DROP_RATIO_PCT = 10.0
SOMEIP_DROP_MIN_ADVANCES = 2

#: 게이트웨이 송신 큐 · DTC 수명(합성).
GW_QUEUE_CAPACITY = 8
GW_TX_DELAY_MS = 1
DTC_CONFIRM_HOLD_MS = 50
DTC_PENDING_AGING_MS = 500
STALE_FLAG_WATCHDOG_MS = 100
STALE_LATCH_VALID_FRAMES = 5

#: 차속 신호(합성) — raw 0.01 km/h/LSB, 유효 범위 0~250 km/h.
SPEED_RAW_LSB_KMH = 0.01
SPEED_MIN_KMH = 0.0
SPEED_MAX_KMH = 250.0

#: CAN 프레임(0x180) · E2E DataID.
CAN_ID_SPEED = 0x180
CAN_DLC = 8
E2E_DATA_ID = 0x0042
FLAG_ALIVE = 0x10

#: SOME/IP 서비스 · 이벤트 · 헤더.
SERVICE_ID = 0x1234
INSTANCE_ID = 0x0001
EVENT_ID = 0x8001
SOMEIP_MESSAGE_ID = (SERVICE_ID << 16) | EVENT_ID
SOMEIP_PROTOCOL_VERSION = 1
SOMEIP_INTERFACE_VERSION = 1
SOMEIP_MSG_NOTIFICATION = 0x02
SOMEIP_RET_OK = 0x00
SOMEIP_HEADER_LEN = 16
SOMEIP_EVENT_PAYLOAD_LEN = 16
EVENT_FLAG_RANGE_ERROR = 0x01
EVENT_FLAG_HEARTBEAT = 0x02
EVENT_FLAG_LATCH = 0x04

#: UDS(ISO 14229 스타일) 서비스 · NRC · DTC 상태 비트.
UDS_SID_READ_DTC = 0x19
UDS_SID_CLEAR_DTC = 0x14
UDS_SUB_READ_BY_STATUS_MASK = 0x02
UDS_POSITIVE_OFFSET = 0x40
UDS_NRC_SERVICE_NOT_SUPPORTED = 0x11
UDS_NRC_CONDITIONS_NOT_CORRECT = 0x22
UDS_NRC_REQUEST_OUT_OF_RANGE = 0x31
UDS_DTC_AVAILABILITY_MASK = 0xFF
UDS_READ_DTC_ALL_MASK = 0xFF

STATUS_TEST_FAILED = 0x01
STATUS_TEST_FAILED_THIS_CYCLE = 0x02
STATUS_PENDING = 0x04
STATUS_CONFIRMED = 0x08
STATUS_TEST_NOT_COMPLETED_SINCE_CLEAR = 0x10
STATUS_TEST_FAILED_SINCE_CLEAR = 0x20
STATUS_WARNING_INDICATOR = 0x80
ACTIVE_STATUS_MASK = STATUS_TEST_FAILED | STATUS_TEST_FAILED_THIS_CYCLE

#: 정상 흐름 3갈래.
NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_steady_cruise",
    "normal_speed_ramp_with_benign_jitter",
    "normal_counter_wrap_and_single_drop",
)
NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_steady_cruise": "정상 정속 순항(60 km/h 부근, 변동 없음)",
    "normal_speed_ramp_with_benign_jitter": (
        "20→120 km/h 램프 + 양성 지터(간격 8~12 ms · 지연 2~40 ms)"
    ),
    "normal_counter_wrap_and_single_drop": (
        "E2E 카운터 랩(15→0) + 간헐 단일 프레임 드롭(델타 2 허용)"
    ),
}


class Quality(IntEnum):
    """게이트웨이가 SOME/IP 이벤트에 싣는 품질 등급."""

    NORMAL = 0
    DEGRADED = 1
    STALE = 2
    SAFE = 3


QUALITY_LABELS: dict[int, str] = {
    int(Quality.NORMAL): "NORMAL",
    int(Quality.DEGRADED): "DEGRADED",
    int(Quality.STALE): "STALE",
    int(Quality.SAFE): "SAFE",
}


# ── CRC ─────────────────────────────────────────────────────────────────────
def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE(poly 0x1021 · init 0xFFFF · reflect 없음 · xorout 0)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def crc8_sae_j1850(data: bytes) -> int:
    """CRC-8/SAE-J1850(poly 0x1D · init 0xFF · xorout 0xFF)."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x1D) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ 0xFF


# ── CAN 프레임 코덱 ──────────────────────────────────────────────────────────
def e2e_input_bytes(seq: int, raw_speed: int, counter: int, alive: bool) -> bytes:
    """E2E CRC-8 입력 — DataID(2B, 빅엔디언) + 페이로드(seq 2B · raw 2B · 제어 1B)."""
    ctrl = (counter & 0x0F) | (FLAG_ALIVE if alive else 0)
    return bytes(
        [
            (E2E_DATA_ID >> 8) & 0xFF,
            E2E_DATA_ID & 0xFF,
            seq & 0xFF,
            (seq >> 8) & 0xFF,
            raw_speed & 0xFF,
            (raw_speed >> 8) & 0xFF,
            ctrl,
        ]
    )


@dataclass(frozen=True)
class CanSpeedFrame:
    """디코드된 8바이트 차속 CAN 프레임(`0x180`)."""

    seq: int
    raw_speed: int
    e2e_counter: int
    alive: bool
    e2e_crc: int
    can_crc16: int
    data: bytes
    can_crc_ok: bool
    e2e_crc_ok: bool

    @property
    def speed_kmh(self) -> float:
        return round(self.raw_speed * SPEED_RAW_LSB_KMH, 4)


def encode_speed_frame(
    seq: int,
    raw_speed: int,
    e2e_counter: int,
    *,
    alive: bool = True,
    corrupt_can_crc: bool = False,
    corrupt_e2e_crc: bool = False,
) -> bytes:
    """8바이트 CAN 프레임을 만든다. `corrupt_*` 는 결함 주입용 1비트 반전이다."""
    seq16 = seq & 0xFFFF
    raw16 = raw_speed & 0xFFFF
    ctrl = (e2e_counter & 0x0F) | (FLAG_ALIVE if alive else 0)
    crc8 = crc8_sae_j1850(e2e_input_bytes(seq16, raw16, e2e_counter, alive))
    if corrupt_e2e_crc:
        crc8 ^= 0x01
    head = bytes(
        [
            seq16 & 0xFF,
            (seq16 >> 8) & 0xFF,
            raw16 & 0xFF,
            (raw16 >> 8) & 0xFF,
            ctrl,
            crc8,
        ]
    )
    crc16 = crc16_ccitt_false(head)
    if corrupt_can_crc:
        crc16 ^= 0x0001
    return head + bytes([crc16 & 0xFF, (crc16 >> 8) & 0xFF])


def decode_speed_frame(data: bytes) -> CanSpeedFrame:
    """8바이트 CAN 프레임을 디코드하고 CAN CRC·E2E CRC 를 다시 계산한다."""
    if len(data) != CAN_DLC:
        raise ValueError(f"CAN speed frame must be {CAN_DLC} bytes, got {len(data)}")
    seq = data[0] | (data[1] << 8)
    raw = data[2] | (data[3] << 8)
    ctrl = data[4]
    counter = ctrl & 0x0F
    alive = bool(ctrl & FLAG_ALIVE)
    e2e_crc = data[5]
    stored_crc16 = data[6] | (data[7] << 8)
    calc_crc16 = crc16_ccitt_false(data[:6])
    calc_crc8 = crc8_sae_j1850(e2e_input_bytes(seq, raw, counter, alive))
    return CanSpeedFrame(
        seq=seq,
        raw_speed=raw,
        e2e_counter=counter,
        alive=alive,
        e2e_crc=e2e_crc,
        can_crc16=stored_crc16,
        data=bytes(data),
        can_crc_ok=stored_crc16 == calc_crc16,
        e2e_crc_ok=e2e_crc == calc_crc8,
    )


# ── SOME/IP 이벤트 코덱 ──────────────────────────────────────────────────────
def make_correlation_id(can_seq: int, e2e_counter: int) -> int:
    """CAN 프레임과 SOME/IP 이벤트를 잇는 16비트 상관 ID.

    seq 하위 12비트를 왼쪽 4비트 시프트하고 카운터 4비트를 붙인다.
    """
    return (((can_seq & 0x0FFF) << 4) | (e2e_counter & 0x0F)) & 0xFFFF


@dataclass(frozen=True)
class SomeIpEvent:
    """게이트웨이가 이더넷 도메인으로 보내는 SOME/IP 이벤트(`0x1234.0001.8001`)."""

    client_id: int
    session_id: int
    can_seq: int
    gateway_rx_time_ms: int
    speed_x100: int
    quality: int
    e2e_counter: int
    flags: int
    correlation_id: int

    @property
    def speed_kmh(self) -> float:
        return round(self.speed_x100 / 100.0, 4)


def encode_someip_event(event: SomeIpEvent) -> bytes:
    """16바이트 SOME/IP 헤더 + 16바이트 페이로드."""
    payload = struct.pack(
        ">IIHBBBBH",
        event.can_seq & 0xFFFFFFFF,
        event.gateway_rx_time_ms & 0xFFFFFFFF,
        event.speed_x100 & 0xFFFF,
        event.quality & 0xFF,
        event.e2e_counter & 0x0F,
        event.flags & 0xFF,
        0,
        event.correlation_id & 0xFFFF,
    )
    header = struct.pack(
        ">IIIBBBB",
        SOMEIP_MESSAGE_ID,
        8 + len(payload),
        ((event.client_id & 0xFFFF) << 16) | (event.session_id & 0xFFFF),
        SOMEIP_PROTOCOL_VERSION,
        SOMEIP_INTERFACE_VERSION,
        SOMEIP_MSG_NOTIFICATION,
        SOMEIP_RET_OK,
    )
    return header + payload


def decode_someip_event(data: bytes) -> SomeIpEvent:
    """SOME/IP 이벤트 프레임을 디코드한다. 헤더가 어긋나면 ValueError."""
    if len(data) != SOMEIP_HEADER_LEN + SOMEIP_EVENT_PAYLOAD_LEN:
        raise ValueError(f"SOME/IP event must be 32 bytes, got {len(data)}")
    message_id, length, request_id, proto, iface, msg_type, ret_code = struct.unpack(
        ">IIIBBBB", data[:SOMEIP_HEADER_LEN]
    )
    if message_id != SOMEIP_MESSAGE_ID:
        raise ValueError(f"unexpected SOME/IP message id 0x{message_id:08X}")
    if length != 8 + SOMEIP_EVENT_PAYLOAD_LEN:
        raise ValueError(f"unexpected SOME/IP length {length}")
    if proto != SOMEIP_PROTOCOL_VERSION or iface != SOMEIP_INTERFACE_VERSION:
        raise ValueError("unexpected SOME/IP protocol/interface version")
    if msg_type != SOMEIP_MSG_NOTIFICATION or ret_code != SOMEIP_RET_OK:
        raise ValueError("not a SOME/IP notification")
    can_seq, gw_rx_time, speed_x100, quality, counter, flags, _reserved, corr = (
        struct.unpack(">IIHBBBBH", data[SOMEIP_HEADER_LEN:])
    )
    return SomeIpEvent(
        client_id=(request_id >> 16) & 0xFFFF,
        session_id=request_id & 0xFFFF,
        can_seq=can_seq,
        gateway_rx_time_ms=gw_rx_time,
        speed_x100=speed_x100,
        quality=quality,
        e2e_counter=counter,
        flags=flags,
        correlation_id=corr,
    )


def correlation_id_ok(event: SomeIpEvent) -> bool:
    """페이로드의 correlation_id 가 can_seq·e2e_counter 와 맞는지."""
    return event.correlation_id == make_correlation_id(event.can_seq, event.e2e_counter)


# ── DTC 정의 ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class DtcDef:
    """3바이트 DTC 한 건의 정의."""

    code: int
    key: str
    source: str
    label: str

    @property
    def hex(self) -> str:
        return f"{self.code:06X}"


DTC_DEFS: tuple[DtcDef, ...] = (
    DtcDef(0xC10001, "can_signal_timeout", "gateway", "CAN 신호 타임아웃(E2E 35 ms)"),
    DtcDef(0xC10002, "can_crc_error", "gateway", "CAN 프레임 CRC-16 오류 3연속"),
    DtcDef(0xC10003, "e2e_protection_error", "gateway", "E2E 카운터/보호 실패 2연속"),
    DtcDef(0xC10004, "gw_queue_overflow", "gateway", "게이트웨이 송신 큐 오버플로"),
    DtcDef(
        0xC10005,
        "gw_mapping_out_of_range",
        "gateway",
        "매핑 차속 범위 이탈(0~250 km/h)",
    ),
    DtcDef(0xC10006, "can_latency_spike", "gateway", "CAN 도착 간격 예산 20 ms 초과"),
    DtcDef(
        0xC10007,
        "stale_quality_latch",
        "gateway",
        "부분 복구 후 STALE 품질 플래그 고착",
    ),
    DtcDef(0xC20001, "someip_event_timeout", "consumer", "SOME/IP 이벤트 60 ms 무수신"),
    DtcDef(
        0xC20002, "someip_correlation_error", "consumer", "SOME/IP 상관 시각 범위 이탈"
    ),
    DtcDef(0xC20003, "someip_signal_range_error", "consumer", "SOME/IP 차속 범위 이탈"),
    DtcDef(
        0xC20004, "someip_quality_degraded", "consumer", "SOME/IP DEGRADED 품질 통지"
    ),
    DtcDef(
        0xC20005, "someip_drop_rate_high", "consumer", "SOME/IP 이벤트 유실률 10 % 초과"
    ),
    DtcDef(0xC20006, "someip_stale_quality", "consumer", "SOME/IP STALE 품질 통지"),
)
DTC_BY_KEY: dict[str, DtcDef] = {d.key: d for d in DTC_DEFS}
DTC_BY_CODE: dict[int, DtcDef] = {d.code: d for d in DTC_DEFS}

DTC_CAN_SIGNAL_TIMEOUT = DTC_BY_KEY["can_signal_timeout"].code
DTC_CAN_CRC_ERROR = DTC_BY_KEY["can_crc_error"].code
DTC_E2E_PROTECTION_ERROR = DTC_BY_KEY["e2e_protection_error"].code
DTC_GW_QUEUE_OVERFLOW = DTC_BY_KEY["gw_queue_overflow"].code
DTC_GW_MAPPING_OUT_OF_RANGE = DTC_BY_KEY["gw_mapping_out_of_range"].code
DTC_CAN_LATENCY_SPIKE = DTC_BY_KEY["can_latency_spike"].code
DTC_STALE_QUALITY_LATCH = DTC_BY_KEY["stale_quality_latch"].code
DTC_SOMEIP_EVENT_TIMEOUT = DTC_BY_KEY["someip_event_timeout"].code
DTC_SOMEIP_CORRELATION_ERROR = DTC_BY_KEY["someip_correlation_error"].code
DTC_SOMEIP_SIGNAL_RANGE_ERROR = DTC_BY_KEY["someip_signal_range_error"].code
DTC_SOMEIP_QUALITY_DEGRADED = DTC_BY_KEY["someip_quality_degraded"].code
DTC_SOMEIP_DROP_RATE_HIGH = DTC_BY_KEY["someip_drop_rate_high"].code
DTC_SOMEIP_STALE_QUALITY = DTC_BY_KEY["someip_stale_quality"].code


def dtc_status_label(status: int) -> str:
    """DTC 상태 바이트를 사람이 읽는 플래그 문자열로."""
    flags = []
    if status & STATUS_TEST_FAILED:
        flags.append("testFailed")
    if status & STATUS_TEST_FAILED_THIS_CYCLE:
        flags.append("thisCycle")
    if status & STATUS_PENDING:
        flags.append("pending")
    if status & STATUS_CONFIRMED:
        flags.append("confirmed")
    if status & STATUS_TEST_FAILED_SINCE_CLEAR:
        flags.append("failedSinceClear")
    if status & STATUS_WARNING_INDICATOR:
        flags.append("warning")
    return "|".join(flags) if flags else "none"


# ── UDS 인코더/디코더 ─────────────────────────────────────────────────────────
def uds_read_dtc_request(mask: int = UDS_READ_DTC_ALL_MASK) -> bytes:
    """`19 02 <mask>` — ReadDTCInformation(reportDTCByStatusMask)."""
    return bytes([UDS_SID_READ_DTC, UDS_SUB_READ_BY_STATUS_MASK, mask & 0xFF])


def uds_read_dtc_response(entries: Sequence[tuple[int, int]]) -> bytes:
    """`59 02 <availability> [DTC 3B + status 1B]...` 양성 응답."""
    out = bytearray(
        [
            UDS_SID_READ_DTC + UDS_POSITIVE_OFFSET,
            UDS_SUB_READ_BY_STATUS_MASK,
            UDS_DTC_AVAILABILITY_MASK,
        ]
    )
    for code, status in entries:
        out += bytes(
            [(code >> 16) & 0xFF, (code >> 8) & 0xFF, code & 0xFF, status & 0xFF]
        )
    return bytes(out)


def uds_clear_dtc_request(group: int = 0xFFFFFF) -> bytes:
    """`14 <group 3B>` — ClearDiagnosticInformation."""
    return bytes(
        [
            UDS_SID_CLEAR_DTC,
            (group >> 16) & 0xFF,
            (group >> 8) & 0xFF,
            group & 0xFF,
        ]
    )


def uds_clear_positive() -> bytes:
    return bytes([UDS_SID_CLEAR_DTC + UDS_POSITIVE_OFFSET])


def uds_negative(sid: int, nrc: int) -> bytes:
    return bytes([0x7F, sid & 0xFF, nrc & 0xFF])


def parse_uds_read_response(response: bytes) -> list[tuple[int, int]]:
    """`59 02` 응답에서 (DTC 코드, 상태 바이트) 목록을 꺼낸다."""
    if (
        len(response) < 3
        or response[0] != 0x59
        or response[1] != UDS_SUB_READ_BY_STATUS_MASK
    ):
        raise ValueError("not a positive ReadDTCInformation response")
    if (len(response) - 3) % 4 != 0:
        raise ValueError("malformed ReadDTCInformation response length")
    entries: list[tuple[int, int]] = []
    for i in range(3, len(response), 4):
        code = (response[i] << 16) | (response[i + 1] << 8) | response[i + 2]
        entries.append((code, response[i + 3]))
    return entries


def parse_uds_negative(response: bytes) -> tuple[int, int] | None:
    """부정 응답(`7F <sid> <nrc>`)이면 (sid, nrc), 아니면 None."""
    if len(response) == 3 and response[0] == 0x7F:
        return response[1], response[2]
    return None


# ── DTC 저장소 ───────────────────────────────────────────────────────────────
@dataclass
class DtcEntry:
    """DTC 한 건의 상태와 최초/확정 시각."""

    code: int
    status: int = 0
    first_seen_ms: int | None = None
    confirmed_at_ms: int | None = None


@dataclass
class DtcStore:
    """ECU 하나의 DTC 저장소 — 활성화·확정(50 ms 유지)·치유·에이징·재부팅·UDS 삭제."""

    source: str
    entries: dict[int, DtcEntry] = field(default_factory=dict)
    fault_onset_t: dict[int, int] = field(default_factory=dict)
    heal_t: dict[int, int] = field(default_factory=dict)
    events: list[dict[str, object]] = field(default_factory=list)

    def raise_fault(self, code: int, t: int) -> bool:
        """시험 실패를 기록한다. 새로 활성화되면 True."""
        entry = self.entries.get(code)
        if entry is None:
            entry = DtcEntry(code=code)
            self.entries[code] = entry
        if not (entry.status & STATUS_TEST_FAILED):
            entry.status |= (
                STATUS_TEST_FAILED
                | STATUS_TEST_FAILED_THIS_CYCLE
                | STATUS_PENDING
                | STATUS_TEST_FAILED_SINCE_CLEAR
            )
            if entry.first_seen_ms is None:
                entry.first_seen_ms = t
            self.fault_onset_t[code] = t
            self.heal_t.pop(code, None)
            self.events.append(
                {
                    "source": self.source,
                    "code": code,
                    "key": DTC_BY_CODE[code].key,
                    "t": t,
                    "kind": "set",
                }
            )
            return True
        return False

    def tick(self, t: int) -> None:
        """매 틱 — 활성 고장이 50 ms 이어지면 확정한다.

        치유된 미확정 DTC 는 500 ms 뒤 pending 을 내린다.
        """
        for code, entry in self.entries.items():
            onset = self.fault_onset_t.get(code)
            if entry.status & STATUS_TEST_FAILED:
                if (
                    not (entry.status & STATUS_CONFIRMED)
                    and onset is not None
                    and t - onset >= DTC_CONFIRM_HOLD_MS
                ):
                    entry.status |= STATUS_CONFIRMED
                    entry.confirmed_at_ms = t
                    self.events.append(
                        {
                            "source": self.source,
                            "code": code,
                            "key": DTC_BY_CODE[code].key,
                            "t": t,
                            "kind": "confirmed",
                        }
                    )
            else:
                healed = self.heal_t.get(code)
                if (
                    healed is not None
                    and not (entry.status & STATUS_CONFIRMED)
                    and t - healed >= DTC_PENDING_AGING_MS
                ):
                    entry.status &= ~STATUS_PENDING

    def heal_fault(self, code: int, t: int) -> None:
        """고장 조건이 사라졌다 — testFailed 를 내리고 치유 시각을 기록한다."""
        entry = self.entries.get(code)
        if entry is None or not (entry.status & STATUS_TEST_FAILED):
            return
        entry.status &= ~ACTIVE_STATUS_MASK
        if entry.status & STATUS_CONFIRMED:
            entry.status &= ~STATUS_PENDING
        self.heal_t[code] = t
        self.fault_onset_t.pop(code, None)
        self.events.append(
            {
                "source": self.source,
                "code": code,
                "key": DTC_BY_CODE[code].key,
                "t": t,
                "kind": "heal",
            }
        )

    def reboot(self, t: int) -> list[int]:
        """재부팅 — 미확정(transient) DTC 는 지우고 확정(confirmed) DTC 는 남긴다."""
        kept: dict[int, DtcEntry] = {}
        for code, entry in self.entries.items():
            if entry.status & STATUS_CONFIRMED:
                kept[code] = DtcEntry(
                    code=code,
                    status=STATUS_CONFIRMED,
                    first_seen_ms=entry.first_seen_ms,
                    confirmed_at_ms=entry.confirmed_at_ms,
                )
        self.entries = kept
        self.fault_onset_t.clear()
        self.heal_t.clear()
        self.events.append(
            {
                "source": self.source,
                "code": None,
                "key": "reboot",
                "t": t,
                "kind": "reboot",
                "kept": sorted(kept),
            }
        )
        return sorted(kept)

    def clear_all(self, t: int) -> bool:
        """UDS `14` 전체 삭제 — 활성(testFailed) DTC 가 있으면 거부(False)."""
        if self.has_active():
            return False
        self.entries.clear()
        self.fault_onset_t.clear()
        self.heal_t.clear()
        self.events.append(
            {
                "source": self.source,
                "code": None,
                "key": "uds_clear",
                "t": t,
                "kind": "clear",
            }
        )
        return True

    def has_active(self) -> bool:
        return any(bool(e.status & STATUS_TEST_FAILED) for e in self.entries.values())

    def read(self, mask: int = UDS_READ_DTC_ALL_MASK) -> list[tuple[int, int]]:
        return sorted(
            (code, e.status) for code, e in self.entries.items() if e.status & mask
        )

    def final_status(self) -> dict[str, int]:
        return {f"{code:06X}": e.status for code, e in sorted(self.entries.items())}


# ── 게이트웨이 ECU ───────────────────────────────────────────────────────────
@dataclass
class QueuedEvent:
    """게이트웨이 송신 큐 항목(enqueue·CAN 수신·예정 송신 시각, SOME/IP 이벤트)."""

    enqueue_t: int
    can_rx_t: int
    due_ms: int
    event: SomeIpEvent


DeliverFn = Callable[[int, SomeIpEvent, int], None]


class GatewayEcu:
    """CAN → E2E 검증 → 매핑 → SOME/IP 발행 → UDS/DTC 를 담당하는 가상 게이트웨이."""

    def __init__(
        self,
        *,
        mapping_scale: float = SPEED_RAW_LSB_KMH,
        queue_capacity: int = GW_QUEUE_CAPACITY,
        tx_delay_ms: int = GW_TX_DELAY_MS,
        e2e_enabled: bool = True,
    ) -> None:
        self.mapping_scale = mapping_scale
        self.queue_capacity = queue_capacity
        self.tx_delay_ms = tx_delay_ms
        self.e2e_enabled = e2e_enabled
        self.clock_skew_ms = 0
        self.tx_stall = False
        self.latch_injected = False
        self.deliver: DeliverFn | None = None

        self.queue: deque[QueuedEvent] = deque()
        self.dtc = DtcStore("gateway")
        self.active: dict[str, int] = {}
        self.reason_t: dict[str, int] = {}
        self.events: list[dict[str, object]] = []
        self.uds_log: list[dict[str, object]] = []

        self.last_rx_t: int | None = None
        self.last_valid_rx_t: int | None = None
        self.last_seq: int | None = None
        self.last_counter: int | None = None
        self.last_valid_speed_kmh = 0.0
        self.last_quality: int | None = None
        self.last_publish_t: int | None = None
        self.last_heartbeat_t: int | None = None
        self.healed_at: int | None = None

        self.session_id = 0
        self.valid_frames = 0
        self.frames_received = 0
        self.invalid_can_crc = 0
        self.invalid_e2e = 0
        self.forwarded_dirty = 0
        self.forwarded_from_corrupt = 0
        self.forwarded_from_e2e_invalid = 0
        self.consecutive_can_crc = 0
        self.consecutive_e2e = 0
        self.consecutive_valid = 0
        self.gap_ok_streak = 0
        self.latency_ok_streak = 0
        self.latch_normal_streak = 0

        self.overflow_events = 0
        self.latency_budget_exceeded = 0
        self.max_latency_ms = 0
        self.max_queue_depth = 0
        self.latency_samples: list[int] = []
        self.reboot_count = 0

    # ── 내부 헬퍼 ──
    def _raise(self, reason: str, code: int, t: int) -> bool:
        if reason in self.active:
            return False
        self.active[reason] = code
        self.dtc.raise_fault(code, t)
        full = f"gateway:{reason}"
        self.reason_t.setdefault(full, t)
        self.events.append(
            {"t": t, "who": "gateway", "kind": "raise", "reason": full, "code": code}
        )
        return True

    def _clear(self, reason: str, t: int) -> None:
        code = self.active.pop(reason, None)
        if code is None:
            return
        self.dtc.heal_fault(code, t)
        self.events.append(
            {
                "t": t,
                "who": "gateway",
                "kind": "clear",
                "reason": f"gateway:{reason}",
                "code": code,
            }
        )

    def _publish(self, t: int, quality: int, speed_x100: int, flags: int) -> None:
        self.session_id = (self.session_id + 1) & 0xFFFF
        seq = self.last_seq if self.last_seq is not None else 0
        counter = self.last_counter if self.last_counter is not None else 0
        event = SomeIpEvent(
            client_id=0x0011,
            session_id=self.session_id,
            can_seq=seq,
            gateway_rx_time_ms=(t + self.clock_skew_ms) & 0xFFFFFFFF,
            speed_x100=speed_x100 & 0xFFFF,
            quality=quality,
            e2e_counter=counter,
            flags=flags,
            correlation_id=make_correlation_id(seq, counter),
        )
        if len(self.queue) >= self.queue_capacity:
            self.overflow_events += 1
            self.latency_ok_streak = 0
            self._raise("gw_queue_overflow", DTC_GW_QUEUE_OVERFLOW, t)
            return
        self.queue.append(
            QueuedEvent(
                enqueue_t=t, can_rx_t=t, due_ms=t + self.tx_delay_ms, event=event
            )
        )
        self.max_queue_depth = max(self.max_queue_depth, len(self.queue))
        self.last_publish_t = t
        self.last_quality = quality
        self.events.append(
            {
                "t": t,
                "who": "gateway",
                "kind": "publish",
                "quality": QUALITY_LABELS.get(int(quality), str(quality)),
                "speed_x100": speed_x100,
                "flags": flags,
            }
        )

    def _heartbeat(self, t: int, quality: int, flags: int) -> None:
        self.last_heartbeat_t = t
        self._publish(
            t,
            quality,
            round(self.last_valid_speed_kmh * 100),
            flags | EVENT_FLAG_HEARTBEAT,
        )

    def current_quality(self, t: int) -> tuple[int, int]:
        """현재 상태의 SOME/IP 품질 등급과 플래그."""
        if self.timeout_active or self.crc_active:
            return int(Quality.STALE), EVENT_FLAG_HEARTBEAT
        if self.e2e_active:
            return int(Quality.DEGRADED), 0
        if self.latch_injected:
            return int(Quality.STALE), EVENT_FLAG_LATCH
        return int(Quality.NORMAL), 0

    @property
    def timeout_active(self) -> bool:
        return "can_signal_timeout" in self.active

    @property
    def e2e_active(self) -> bool:
        return "e2e_protection_error" in self.active

    @property
    def crc_active(self) -> bool:
        return "can_crc_error" in self.active

    # ── 수신 경로 ──
    def receive_can(self, t: int, data: bytes) -> CanSpeedFrame:
        """CAN 프레임 한 장 수신 — CRC-16 → E2E → 카운터 → 매핑 → 발행."""
        self.frames_received += 1
        frame = decode_speed_frame(data)

        if not frame.can_crc_ok:
            self.invalid_can_crc += 1
            self.consecutive_can_crc += 1
            self.consecutive_e2e = 0
            self.consecutive_valid = 0
            if self.consecutive_can_crc >= CAN_CRC_ERROR_THRESHOLD:
                self._raise("can_crc_error", DTC_CAN_CRC_ERROR, t)
            return frame

        # CAN CRC 통과 = ECU 살아 있음 → 타임아웃 해제(이 프레임은 카운터 재동기)
        # + 도착 간격 감독
        resync = self.timeout_active
        if self.timeout_active:
            self._clear("can_signal_timeout", t)
            self.healed_at = t
        if self.last_rx_t is not None:
            gap = t - self.last_rx_t
            if CAN_LATENCY_BUDGET_MS < gap <= E2E_TIMEOUT_MS:
                self._raise("can_latency_spike", DTC_CAN_LATENCY_SPIKE, t)
                self.gap_ok_streak = 0
            elif gap <= CAN_LATENCY_BUDGET_MS:
                self.gap_ok_streak += 1
                if self.gap_ok_streak >= HEAL_VALID_FRAMES:
                    self._clear("can_latency_spike", t)
        self.last_rx_t = t
        self.consecutive_can_crc = 0

        # E2E 검증 — CRC-8 → 카운터 연속성(1..MaxDeltaCounter)
        if self.e2e_enabled:
            if not frame.e2e_crc_ok:
                return self._e2e_fail(t, frame)
            if self.last_counter is not None and not resync:
                delta = (frame.e2e_counter - self.last_counter) & 0x0F
                if delta == 0 or delta > E2E_MAX_DELTA_COUNTER:
                    return self._e2e_fail(t, frame)

        # 정상 프레임
        self.consecutive_e2e = 0
        self.consecutive_valid += 1
        self.valid_frames += 1
        self.last_valid_rx_t = t
        self.last_seq = frame.seq
        self.last_counter = frame.e2e_counter

        if self.consecutive_valid >= HEAL_VALID_FRAMES:
            if self.e2e_active:
                self._clear("e2e_protection_error", t)
            if self.crc_active:
                self._clear("can_crc_error", t)

        speed = round(frame.raw_speed * self.mapping_scale, 4)
        if speed < SPEED_MIN_KMH or speed > SPEED_MAX_KMH:
            if not self._has("gw_mapping_out_of_range"):
                self._raise("gw_mapping_out_of_range", DTC_GW_MAPPING_OUT_OF_RANGE, t)
            self._publish(t, int(Quality.SAFE), 0, EVENT_FLAG_RANGE_ERROR)
            return frame

        if self._has("gw_mapping_out_of_range"):
            self._clear("gw_mapping_out_of_range", t)
        self.last_valid_speed_kmh = speed
        if self.e2e_active:
            quality, flags = int(Quality.DEGRADED), 0
        elif self.crc_active:
            quality, flags = int(Quality.STALE), 0
        elif self.latch_injected:
            quality, flags = int(Quality.STALE), EVENT_FLAG_LATCH
        else:
            quality, flags = int(Quality.NORMAL), 0
        self._publish(t, quality, round(speed * 100), flags)
        if quality == int(Quality.NORMAL):
            self.latch_normal_streak += 1
            if self.latch_normal_streak >= HEAL_VALID_FRAMES and self._has(
                "stale_quality_after_partial_recovery"
            ):
                self._clear("stale_quality_after_partial_recovery", t)
        else:
            self.latch_normal_streak = 0
        return frame

    def _has(self, reason: str) -> bool:
        return reason in self.active

    def _e2e_fail(self, t: int, frame: CanSpeedFrame) -> CanSpeedFrame:
        self.invalid_e2e += 1
        self.consecutive_e2e += 1
        self.consecutive_valid = 0
        if self.consecutive_e2e >= E2E_ERROR_THRESHOLD:
            self._raise("e2e_protection_error", DTC_E2E_PROTECTION_ERROR, t)
        return frame

    # ── 매 틱 ──
    def step(self, t: int) -> None:
        self.dtc.tick(t)

        if self.last_rx_t is not None and t - self.last_rx_t > E2E_TIMEOUT_MS:
            self._raise("can_signal_timeout", DTC_CAN_SIGNAL_TIMEOUT, t)
            self.consecutive_valid = 0

        if (
            self.last_heartbeat_t is None
            or t - self.last_heartbeat_t >= SOMEIP_HEARTBEAT_PERIOD_MS
        ):
            if self.timeout_active or self.crc_active:
                self._heartbeat(t, int(Quality.STALE), EVENT_FLAG_HEARTBEAT)
            elif self.e2e_active:
                self._heartbeat(t, int(Quality.DEGRADED), EVENT_FLAG_HEARTBEAT)

        if (
            self.latch_injected
            and self.healed_at is not None
            and t - self.healed_at >= STALE_FLAG_WATCHDOG_MS
            and self.consecutive_valid >= STALE_LATCH_VALID_FRAMES
            and self.last_quality == int(Quality.STALE)
            and not self._has("stale_quality_after_partial_recovery")
        ):
            self._raise(
                "stale_quality_after_partial_recovery", DTC_STALE_QUALITY_LATCH, t
            )

        while self.queue and not self.tx_stall and self.queue[0].due_ms <= t:
            item = self.queue.popleft()
            latency = t - item.can_rx_t
            self.latency_samples.append(latency)
            if latency > self.max_latency_ms:
                self.max_latency_ms = latency
            if latency > SOMEIP_LATENCY_BUDGET_MS:
                self.latency_budget_exceeded += 1
                self.latency_ok_streak = 0
            else:
                self.latency_ok_streak += 1
            if self.deliver is not None:
                self.deliver(t, item.event, item.can_rx_t)
        if self.latency_ok_streak >= HEAL_VALID_FRAMES and self._has(
            "gw_queue_overflow"
        ):
            self._clear("gw_queue_overflow", t)

    # ── UDS 서버 ──
    def uds_request(self, t: int, request: bytes) -> bytes:
        """가상 게이트웨이 UDS 서버 — `19 02` 읽기 · `14` 전체 삭제."""
        if (
            len(request) >= 3
            and request[0] == UDS_SID_READ_DTC
            and request[1] == UDS_SUB_READ_BY_STATUS_MASK
        ):
            response = uds_read_dtc_response(self.dtc.read(request[2]))
        elif len(request) == 4 and request[0] == UDS_SID_CLEAR_DTC:
            if self.dtc.clear_all(t):
                response = uds_clear_positive()
            else:
                response = uds_negative(
                    UDS_SID_CLEAR_DTC, UDS_NRC_CONDITIONS_NOT_CORRECT
                )
        elif len(request) >= 2 and request[0] == UDS_SID_READ_DTC:
            response = uds_negative(UDS_SID_READ_DTC, UDS_NRC_REQUEST_OUT_OF_RANGE)
        else:
            response = uds_negative(
                request[0] if request else 0, UDS_NRC_SERVICE_NOT_SUPPORTED
            )
        self.uds_log.append(
            {
                "t": t,
                "request": request.hex().upper(),
                "response": response.hex().upper(),
            }
        )
        return response

    # ── 재부팅 ──
    def reboot(self, t: int) -> list[int]:
        """게이트웨이 재부팅 — 런타임 상태 초기화, DTC 저장소는 재부팅 규칙대로."""
        kept = self.dtc.reboot(t)
        self.queue.clear()
        self.active.clear()
        self.last_rx_t = None
        self.last_valid_rx_t = None
        self.last_seq = None
        self.last_counter = None
        self.last_quality = None
        self.last_publish_t = None
        self.last_heartbeat_t = None
        self.healed_at = None
        self.consecutive_can_crc = 0
        self.consecutive_e2e = 0
        self.consecutive_valid = 0
        self.gap_ok_streak = 0
        self.latency_ok_streak = 0
        self.latch_normal_streak = 0
        self.reboot_count += 1
        self.events.append({"t": t, "who": "gateway", "kind": "reboot", "kept": kept})
        return kept


# ── 컨슈머 ECU ───────────────────────────────────────────────────────────────
class ConsumerEcu:
    """SOME/IP 이벤트를 받아 상관 시각·범위·품질·타임아웃·유실률을 감독한다."""

    def __init__(self) -> None:
        self.dtc = DtcStore("consumer")
        self.active: dict[str, int] = {}
        self.reason_t: dict[str, int] = {}
        self.events: list[dict[str, object]] = []
        self.state = "NOMINAL"
        self.clock_offset_ms = 0

        self.last_alive_t: int | None = None
        self.last_normal_t: int | None = None
        self.last_speed_kmh: float | None = None
        self.last_can_seq: int | None = None
        self.normal_streak = 0
        self.received = 0
        self.accepted_normal = 0
        self.accepted_degraded = 0
        self.accepted_stale = 0
        self.rejected_corr = 0
        self.rejected_range = 0
        self.rejected_quality_safe = 0
        self.dropped_network = 0
        self.unsafe_value_applied = 0
        self.max_abs_age_ms = 0
        self.max_bias_pct = 0.0
        self.drop_window: deque[tuple[int, int]] = deque()
        self.drop_rate_max_pct = 0.0
        self.rate_samples: list[dict[str, object]] = []

    def _raise(self, reason: str, code: int, t: int) -> None:
        if reason in self.active:
            return
        self.active[reason] = code
        self.dtc.raise_fault(code, t)
        full = f"consumer:{reason}"
        self.reason_t.setdefault(full, t)
        self.events.append(
            {"t": t, "who": "consumer", "kind": "raise", "reason": full, "code": code}
        )

    def _clear(self, reason: str, t: int) -> None:
        code = self.active.pop(reason, None)
        if code is None:
            return
        self.dtc.heal_fault(code, t)
        self.events.append(
            {
                "t": t,
                "who": "consumer",
                "kind": "clear",
                "reason": f"consumer:{reason}",
                "code": code,
            }
        )

    def _reset_seq_baseline(self) -> None:
        """NORMAL 이 아닌 통지·거부를 사이에 두면 유실률 기준선을 새로 잡는다."""
        self.last_can_seq = None
        self.drop_window.clear()

    def _clear_all(self, t: int) -> None:
        for reason in list(self.active):
            if reason == "someip_drop_rate_high":
                continue
            self._clear(reason, t)

    def receive(self, t: int, event: SomeIpEvent, can_rx_t: int) -> None:
        """SOME/IP 이벤트 한 건 수신(배달 시각 `t`, 게이트웨이 수신 시각 `can_rx_t`)."""
        self.received += 1

        # ① correlation_id · 상관 시각 검증
        age = t - (event.gateway_rx_time_ms - self.clock_offset_ms)
        self.max_abs_age_ms = max(self.max_abs_age_ms, abs(age))
        if (not correlation_id_ok(event)) or age < 0 or age > SOMEIP_AGE_MAX_MS:
            self.rejected_corr += 1
            self.normal_streak = 0
            self._reset_seq_baseline()
            self._raise("someip_correlation_error", DTC_SOMEIP_CORRELATION_ERROR, t)
            return

        self.last_alive_t = t
        quality = int(event.quality)

        if quality == int(Quality.NORMAL):
            speed = event.speed_x100 / 100.0
            if speed < SPEED_MIN_KMH or speed > SPEED_MAX_KMH:
                self.rejected_range += 1
                self.normal_streak = 0
                self._reset_seq_baseline()
                self._raise(
                    "someip_signal_range_error", DTC_SOMEIP_SIGNAL_RANGE_ERROR, t
                )
                self.state = "SAFE"
                return
            self.accepted_normal += 1
            self.last_normal_t = t
            self.last_speed_kmh = speed
            self.normal_streak += 1
            if self.normal_streak >= HEAL_VALID_FRAMES:
                self._clear_all(t)
                self.state = "NOMINAL"
            self._track_sequence(t, event.can_seq)
            return

        self.normal_streak = 0
        self._reset_seq_baseline()
        if quality == int(Quality.DEGRADED):
            self.accepted_degraded += 1
            self.state = "DEGRADED"
            self._raise("someip_quality_degraded", DTC_SOMEIP_QUALITY_DEGRADED, t)
            return

        if event.flags & EVENT_FLAG_RANGE_ERROR:
            self.rejected_range += 1
            self.state = "SAFE"
            self._raise("someip_signal_range_error", DTC_SOMEIP_SIGNAL_RANGE_ERROR, t)
            return

        # STALE / SAFE — 게이트웨이가 원인 도메인 고장을 통지한 것
        if quality == int(Quality.STALE):
            self.accepted_stale += 1
            self.state = "SAFE"
            self._raise("someip_stale_quality", DTC_SOMEIP_STALE_QUALITY, t)
            return

        if quality == int(Quality.SAFE):
            self.rejected_quality_safe += 1
            self.state = "SAFE"
            return

        # 알 수 없는 품질 → 범위 오류로 격리
        self.rejected_range += 1
        self.state = "SAFE"
        self._raise("someip_signal_range_error", DTC_SOMEIP_SIGNAL_RANGE_ERROR, t)

    def _track_sequence(self, t: int, can_seq: int) -> None:
        missing = 0
        if self.last_can_seq is not None and can_seq > self.last_can_seq:
            missing = can_seq - self.last_can_seq - 1
        if self.last_can_seq is None or can_seq > self.last_can_seq:
            self.last_can_seq = can_seq
            self.drop_window.append((t, missing))
        while self.drop_window and t - self.drop_window[0][0] > SOMEIP_DROP_WINDOW_MS:
            self.drop_window.popleft()
        missing_sum = sum(m for _, m in self.drop_window)
        received_in_window = len(self.drop_window)
        if received_in_window + missing_sum == 0:
            return
        ratio_pct = 100.0 * missing_sum / (received_in_window + missing_sum)
        self.drop_rate_max_pct = max(self.drop_rate_max_pct, ratio_pct)
        if (
            received_in_window >= SOMEIP_DROP_MIN_ADVANCES
            and missing_sum >= 2
            and ratio_pct > SOMEIP_DROP_RATIO_PCT
        ):
            self._raise("someip_drop_rate_high", DTC_SOMEIP_DROP_RATE_HIGH, t)
        elif (
            missing_sum == 0
            and received_in_window >= 3
            and "someip_drop_rate_high" in self.active
        ):
            self._clear("someip_drop_rate_high", t)

    def step(self, t: int) -> None:
        self.dtc.tick(t)
        if self.last_alive_t is not None and t - self.last_alive_t > SOMEIP_TIMEOUT_MS:
            if "someip_event_timeout" not in self.active:
                self.state = "SAFE"
                self._reset_seq_baseline()
                self._raise("someip_event_timeout", DTC_SOMEIP_EVENT_TIMEOUT, t)

    def mark_dropped(self) -> None:
        self.dropped_network += 1


def build_dtc_summary(entries: Sequence[tuple[int, int]]) -> list[dict[str, object]]:
    """UDS read 응답 항목을 사람이 읽는 요약으로."""
    return [
        {
            "code": f"{code:06X}",
            "key": DTC_BY_CODE[code].key,
            "status": status,
            "flags": dtc_status_label(status),
        }
        for code, status in entries
    ]


def encode_dtc_status(
    *,
    test_failed: bool = False,
    this_cycle: bool = False,
    pending: bool = False,
    confirmed: bool = False,
    failed_since_clear: bool = False,
    warning: bool = False,
) -> int:
    """테스트용 상태 바이트 조립."""
    status = 0
    if test_failed:
        status |= STATUS_TEST_FAILED
    if this_cycle:
        status |= STATUS_TEST_FAILED_THIS_CYCLE
    if pending:
        status |= STATUS_PENDING
    if confirmed:
        status |= STATUS_CONFIRMED
    if failed_since_clear:
        status |= STATUS_TEST_FAILED_SINCE_CLEAR
    if warning:
        status |= STATUS_WARNING_INDICATOR
    return status
