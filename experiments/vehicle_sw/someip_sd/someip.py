"""가상 차량 이더넷 SOME/IP & SOME/IP-SD 메시지 코덱과 통신 상태기 (차량 SW QA #5).

표준 라이브러리만으로 SOME/IP 16바이트 헤더(Request · Response · Notification ·
Error)와 SOME/IP-SD(Service Discovery) 페이로드(플래그 · 16바이트 엔트리 · 옵션)를
인코딩·디코딩하고, 서비스 발견(FindService · OfferService)과 이벤트그룹 구독
(SubscribeEventgroup · SubscribeEventgroupAck), 메서드 요청/응답, 이벤트 통지
타임아웃을 판정하는 클라이언트 상태기를 제공한다.

실제 차량·ECU·이더넷/TSN 스택·vsomeip·AUTOSAR 스택 실측이 아니며 AUTOSAR 적합성
인증도 아니다. 학습용 합성 모델이고 가상 시계 상수(ms)는 합성 값이다.
"""

from __future__ import annotations

import math
import socket
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum

# ── SOME/IP 헤더 상수 ────────────────────────────────────────────────────────
PROTOCOL_VERSION = 0x01
INTERFACE_VERSION = 0x01
HEADER_LEN = 16
LENGTH_FIELD_MIN = 8

OFF_LENGTH = 4
OFF_CLIENT_ID = 8
OFF_SESSION_ID = 10
OFF_PROTOCOL_VERSION = 12
OFF_INTERFACE_VERSION = 13
OFF_MESSAGE_TYPE = 14
OFF_RETURN_CODE = 15

# ── SOME/IP-SD 상수 ──────────────────────────────────────────────────────────
SD_SERVICE_ID = 0xFFFF
SD_METHOD_ID = 0x8100
SD_PROTOCOL_VERSION = 0x01
SD_INTERFACE_VERSION = 0x01
SD_ENTRY_LEN = 16
SD_REBOOT_FLAG = 0x80
SD_UNICAST_FLAG = 0x40
SD_EXPLICIT_INITIAL_FLAG = 0x20

IPV4_ENDPOINT_OPTION = 0x04
IPV4_ENDPOINT_OPTION_LEN = 0x0009
L4_TCP = 0x06
L4_UDP = 0x11

# ── 합성 서비스 계약 ─────────────────────────────────────────────────────────
SERVICE_ID = 0x1234
INSTANCE_ID = 0x0001
MAJOR_VERSION = 1
MINOR_VERSION = 0
EVENTGROUP_ID = 0x1001
METHOD_GET = 0x0001
METHOD_SET = 0x0002
EVENT_ID = 0x8001
CLIENT_ID = 0x0010
SERVER_IP = "192.168.0.10"
CLIENT_IP = "192.168.0.20"
SERVER_PORT = 30501
CLIENT_PORT = 30502
SD_PORT = 30490

# ── 가상 시계 상수(ms) — 합성 값 ─────────────────────────────────────────────
OFFER_TTL_S = 3
SUBSCRIBE_TTL_S = 3
OFFER_TTL_MS = OFFER_TTL_S * 1000.0
OFFER_CYCLE_MS = 1000.0
OFFER_EXPIRY_GRACE_MS = 50.0
SUBSCRIBE_ACK_TIMEOUT_MS = 100.0
METHOD_TIMEOUT_MS = 50.0
EVENT_FIRST_DELAY_MS = 20.0
EVENT_PERIOD_MS = 100.0
EVENT_TIMEOUT_MS = 450.0
SUBSCRIBE_DELAY_MS = 2.0
REQUEST_DELAY_MS = 3.0
RECOVERY_DELAY_MS = 25.0
TX_DELAY_MIN_MS = 1.0
TX_DELAY_MAX_MS = 2.0
REBOOT_AT_MS = 700.0
REBOOT_OFFER_DELAY_MS = 10.0


class MessageType(IntEnum):
    """SOME/IP 메시지 타입."""

    REQUEST = 0x00
    REQUEST_NO_RETURN = 0x01
    NOTIFICATION = 0x02
    RESPONSE = 0x80
    ERROR = 0x81


class ReturnCode(IntEnum):
    """SOME/IP 반환 코드."""

    E_OK = 0x00
    E_NOT_OK = 0x01
    E_UNKNOWN_SERVICE = 0x02
    E_UNKNOWN_METHOD = 0x03
    E_NOT_READY = 0x04
    E_NOT_REACHABLE = 0x05
    E_TIMEOUT = 0x06
    E_WRONG_PROTOCOL_VERSION = 0x07
    E_WRONG_INTERFACE_VERSION = 0x08
    E_MALFORMED_MESSAGE = 0x09
    E_WRONG_MESSAGE_TYPE = 0x0A


VALID_RETURN_CODES: frozenset[int] = frozenset(int(rc) for rc in ReturnCode)


class SdEntryType(IntEnum):
    """SOME/IP-SD 엔트리 타입."""

    FIND_SERVICE = 0x00
    OFFER_SERVICE = 0x01
    SUBSCRIBE_EVENTGROUP = 0x06
    SUBSCRIBE_EVENTGROUP_ACK = 0x07


class SubState(StrEnum):
    """클라이언트 구독 상태."""

    NONE = "NONE"
    PENDING = "PENDING"
    SUBSCRIBED = "SUBSCRIBED"
    REJECTED = "REJECTED"
    LOST = "LOST"


# 클라이언트가 결함 신호로 기록하는 사유 카탈로그.
FAULT_REASONS: tuple[str, ...] = (
    "truncated",
    "length_field_mismatch",
    "protocol_version_mismatch",
    "interface_version_mismatch",
    "wrong_message_type",
    "invalid_return_code",
    "client_id_spoof",
    "session_id_mismatch",
    "session_id_duplicate",
    "method_response_timeout",
    "subscribe_ack_timeout",
    "subscribe_nack_rejected",
    "offer_ttl_expired",
    "event_sequence_gap",
    "event_timeout",
    "reboot_flag_reset_missed",
    "sd_length_mismatch",
    "sd_unknown_entry_type",
)


@dataclass(frozen=True)
class Signal:
    """클라이언트가 기록한 결함 신호 하나."""

    time_ms: float
    reason: str
    detail: str = ""


# ── SOME/IP 헤더 ─────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SomeIpMessage:
    """SOME/IP 메시지 하나 — 헤더 16바이트 + 페이로드."""

    service_id: int
    method_id: int
    client_id: int
    session_id: int
    payload: bytes = b""
    protocol_version: int = PROTOCOL_VERSION
    interface_version: int = INTERFACE_VERSION
    message_type: int = MessageType.REQUEST
    return_code: int = ReturnCode.E_OK

    @property
    def message_id(self) -> int:
        return (self.service_id << 16) | self.method_id

    def encode(self) -> bytes:
        length = 8 + len(self.payload)
        request_id = (self.client_id << 16) | self.session_id
        header = struct.pack(
            ">IIIBBBB",
            self.message_id,
            length,
            request_id,
            self.protocol_version,
            self.interface_version,
            int(self.message_type),
            int(self.return_code),
        )
        return header + self.payload


def decode_someip(data: bytes) -> tuple[SomeIpMessage | None, str]:
    """SOME/IP 데이터그램을 푼다 — 구조 오류면 (None, 사유)."""
    if len(data) < HEADER_LEN:
        return None, "truncated"
    message_id, length, request_id, pv, iv, mt, rc = struct.unpack(
        ">IIIBBBB", data[:HEADER_LEN]
    )
    if length < LENGTH_FIELD_MIN or length != len(data) - 8:
        return None, "length_field_mismatch"
    return (
        SomeIpMessage(
            service_id=message_id >> 16,
            method_id=message_id & 0xFFFF,
            client_id=request_id >> 16,
            session_id=request_id & 0xFFFF,
            payload=data[HEADER_LEN:],
            protocol_version=pv,
            interface_version=iv,
            message_type=mt,
            return_code=rc,
        ),
        "ok",
    )


# ── SOME/IP-SD 엔트리·옵션·페이로드 ──────────────────────────────────────────
@dataclass(frozen=True)
class SdEntry:
    """16바이트 SOME/IP-SD 엔트리 — 서비스 엔트리(Find/Offer)와 이벤트그룹
    엔트리(Subscribe/Ack)를 하나의 구조로 다룬다."""

    entry_type: int
    service_id: int
    instance_id: int
    major_version: int
    ttl: int
    minor_version: int = 0
    index1: int = 0
    num_options: int = 0
    reserved: int = 0
    initial_data: bool = False
    counter: int = 0
    eventgroup_id: int = 0

    def encode(self) -> bytes:
        head = struct.pack(
            ">BBBBHHB",
            int(self.entry_type),
            self.index1,
            0,
            self.num_options,
            self.service_id,
            self.instance_id,
            self.major_version,
        )
        ttl = self.ttl.to_bytes(3, "big")
        if self.entry_type in (
            SdEntryType.FIND_SERVICE,
            SdEntryType.OFFER_SERVICE,
        ):
            tail = struct.pack(">I", self.minor_version)
        else:
            flags = (0x80 if self.initial_data else 0) | (self.counter & 0x0F)
            tail = struct.pack(">BBH", self.reserved & 0xFF, flags,
                               self.eventgroup_id)
        return head + ttl + tail


def decode_sd_entry(raw: bytes) -> tuple[SdEntry | None, str]:
    """16바이트 SD 엔트리 하나를 푼다."""
    if len(raw) != SD_ENTRY_LEN:
        return None, "sd_length_mismatch"
    entry_type, index1, _index2, num_options, service_id, instance_id, major = (
        struct.unpack(">BBBBHHB", raw[:9])
    )
    ttl = int.from_bytes(raw[9:12], "big")
    if entry_type in (SdEntryType.FIND_SERVICE, SdEntryType.OFFER_SERVICE):
        (minor,) = struct.unpack(">I", raw[12:16])
        return (
            SdEntry(
                entry_type=entry_type,
                service_id=service_id,
                instance_id=instance_id,
                major_version=major,
                ttl=ttl,
                minor_version=minor,
                index1=index1,
                num_options=num_options,
            ),
            "ok",
        )
    if entry_type in (
        SdEntryType.SUBSCRIBE_EVENTGROUP,
        SdEntryType.SUBSCRIBE_EVENTGROUP_ACK,
    ):
        reserved, flags, eventgroup = struct.unpack(">BBH", raw[12:16])
        return (
            SdEntry(
                entry_type=entry_type,
                service_id=service_id,
                instance_id=instance_id,
                major_version=major,
                ttl=ttl,
                index1=index1,
                num_options=num_options,
                reserved=reserved,
                initial_data=bool(flags & 0x80),
                counter=flags & 0x0F,
                eventgroup_id=eventgroup,
            ),
            "ok",
        )
    return None, "sd_unknown_entry_type"


@dataclass(frozen=True)
class SdOption:
    """IPv4 엔드포인트 옵션 — 전체 12바이트(Length 0x0009 + Type 0x04 ...)."""

    option_type: int = IPV4_ENDPOINT_OPTION
    ip: str = SERVER_IP
    protocol: int = L4_UDP
    port: int = SERVER_PORT

    def encode(self) -> bytes:
        try:
            packed_ip = socket.inet_aton(self.ip)
        except OSError as exc:
            raise ValueError(f"IPv4 주소가 아니다: {self.ip}") from exc
        body = (
            struct.pack(">BB", self.option_type, 0x00)
            + packed_ip
            + struct.pack(">BBH", 0x00, self.protocol, self.port)
        )
        # Length 필드는 Length·Type 필드를 뺀 나머지 바이트 수(0x0009)다.
        return struct.pack(">H", len(body) - 1) + body


@dataclass(frozen=True)
class SdPayload:
    """SOME/IP-SD 페이로드 — 플래그(4바이트) + 엔트리 배열 + 옵션 배열."""

    entries: tuple[SdEntry, ...] = ()
    options: tuple[SdOption, ...] = ()
    reboot: bool = False
    unicast: bool = False
    explicit_initial: bool = False

    def encode(self) -> bytes:
        flag_byte = (
            (SD_REBOOT_FLAG if self.reboot else 0)
            | (SD_UNICAST_FLAG if self.unicast else 0)
            | (SD_EXPLICIT_INITIAL_FLAG if self.explicit_initial else 0)
        )
        entries_raw = b"".join(e.encode() for e in self.entries)
        options_raw = b"".join(o.encode() for o in self.options)
        return (
            bytes([flag_byte, 0, 0, 0])
            + struct.pack(">I", len(entries_raw))
            + entries_raw
            + struct.pack(">I", len(options_raw))
            + options_raw
        )


def decode_sd_payload(raw: bytes) -> tuple[SdPayload | None, str]:
    """SD 페이로드를 푼다 — 구조가 어긋나면 (None, 사유)."""
    if len(raw) < 8:
        return None, "sd_length_mismatch"
    reboot = bool(raw[0] & SD_REBOOT_FLAG)
    unicast = bool(raw[0] & SD_UNICAST_FLAG)
    explicit_initial = bool(raw[0] & SD_EXPLICIT_INITIAL_FLAG)
    (entries_len,) = struct.unpack(">I", raw[4:8])
    if entries_len % SD_ENTRY_LEN != 0:
        return None, "sd_length_mismatch"
    pos = 8
    entries_end = pos + entries_len
    if entries_end > len(raw):
        return None, "sd_length_mismatch"
    entries: list[SdEntry] = []
    while pos < entries_end:
        entry, reason = decode_sd_entry(raw[pos:pos + SD_ENTRY_LEN])
        if entry is None:
            return None, reason
        entries.append(entry)
        pos += SD_ENTRY_LEN
    if entries_end + 4 > len(raw):
        return None, "sd_length_mismatch"
    (options_len,) = struct.unpack(">I", raw[entries_end:entries_end + 4])
    pos = entries_end + 4
    options_end = pos + options_len
    if options_end != len(raw):
        return None, "sd_length_mismatch"
    options: list[SdOption] = []
    while pos < options_end:
        if pos + 3 > options_end:
            return None, "sd_length_mismatch"
        (opt_len,) = struct.unpack(">H", raw[pos:pos + 2])
        opt_type = raw[pos + 2]
        total = opt_len + 3
        if pos + total > options_end:
            return None, "sd_length_mismatch"
        if opt_type == IPV4_ENDPOINT_OPTION:
            if opt_len != IPV4_ENDPOINT_OPTION_LEN:
                return None, "sd_length_mismatch"
            ip_text = socket.inet_ntoa(raw[pos + 4:pos + 8])
            protocol = raw[pos + 9]
            (port,) = struct.unpack(">H", raw[pos + 10:pos + 12])
            options.append(
                SdOption(
                    option_type=opt_type,
                    ip=ip_text,
                    protocol=protocol,
                    port=port,
                )
            )
        pos += total
    return (
        SdPayload(
            entries=tuple(entries),
            options=tuple(options),
            reboot=reboot,
            unicast=unicast,
            explicit_initial=explicit_initial,
        ),
        "ok",
    )


def build_sd_datagram(
    entries: Sequence[SdEntry],
    options: Sequence[SdOption],
    *,
    session_id: int,
    reboot: bool = False,
    unicast: bool = False,
    client_id: int = 0,
    protocol_version: int = SD_PROTOCOL_VERSION,
    interface_version: int = SD_INTERFACE_VERSION,
    message_type: int = MessageType.NOTIFICATION,
    return_code: int = ReturnCode.E_OK,
) -> bytes:
    """SD 엔트리·옵션으로 SOME/IP-SD 데이터그램을 만든다."""
    payload = SdPayload(
        entries=tuple(entries),
        options=tuple(options),
        reboot=reboot,
        unicast=unicast,
    ).encode()
    return SomeIpMessage(
        service_id=SD_SERVICE_ID,
        method_id=SD_METHOD_ID,
        client_id=client_id,
        session_id=session_id,
        payload=payload,
        protocol_version=protocol_version,
        interface_version=interface_version,
        message_type=message_type,
        return_code=return_code,
    ).encode()


# ── 바이트 패치 도우미 (결함 주입·벡터) ─────────────────────────────────────
def patch_u8(data: bytes, offset: int, value: int) -> bytes:
    buf = bytearray(data)
    buf[offset] = value & 0xFF
    return bytes(buf)


def patch_u16(data: bytes, offset: int, value: int) -> bytes:
    buf = bytearray(data)
    buf[offset:offset + 2] = struct.pack(">H", value & 0xFFFF)
    return bytes(buf)


def patch_u32(data: bytes, offset: int, value: int) -> bytes:
    buf = bytearray(data)
    buf[offset:offset + 4] = struct.pack(">I", value & 0xFFFFFFFF)
    return bytes(buf)


def corrupt_length_field(data: bytes, delta: int = 4) -> bytes:
    """SOME/IP Length 필드만 선언값 + delta 로 어긋나게 바꾼다."""
    (declared,) = struct.unpack(">I", data[OFF_LENGTH:OFF_LENGTH + 4])
    return patch_u32(data, OFF_LENGTH, declared + delta)


def corrupt_sd_option_length(data: bytes) -> bytes:
    """SD 첫 옵션의 Length 필드를 1 늘려 옵션 배열 경계를 어긋나게 바꾼다."""
    (entries_len,) = struct.unpack(">I", data[20:24])
    opt_off = 24 + entries_len + 4
    return patch_u16(data, opt_off, IPV4_ENDPOINT_OPTION_LEN + 1)


def offer_entry(
    service_id: int = SERVICE_ID,
    instance_id: int = INSTANCE_ID,
    major_version: int = MAJOR_VERSION,
    ttl: int = OFFER_TTL_S,
    *,
    minor_version: int = MINOR_VERSION,
    num_options: int = 1,
) -> SdEntry:
    return SdEntry(
        entry_type=SdEntryType.OFFER_SERVICE,
        service_id=service_id,
        instance_id=instance_id,
        major_version=major_version,
        ttl=ttl,
        minor_version=minor_version,
        num_options=num_options,
    )


def find_entry(
    service_id: int = SERVICE_ID,
    instance_id: int = INSTANCE_ID,
    major_version: int = MAJOR_VERSION,
    *,
    minor_version: int = 0xFFFFFFFF,
) -> SdEntry:
    return SdEntry(
        entry_type=SdEntryType.FIND_SERVICE,
        service_id=service_id,
        instance_id=instance_id,
        major_version=major_version,
        ttl=0,
        minor_version=minor_version,
        num_options=0,
    )


def subscribe_entry(
    eventgroup_id: int = EVENTGROUP_ID,
    *,
    service_id: int = SERVICE_ID,
    instance_id: int = INSTANCE_ID,
    major_version: int = MAJOR_VERSION,
    ttl: int = SUBSCRIBE_TTL_S,
    counter: int = 1,
    initial_data: bool = True,
    num_options: int = 1,
) -> SdEntry:
    return SdEntry(
        entry_type=SdEntryType.SUBSCRIBE_EVENTGROUP,
        service_id=service_id,
        instance_id=instance_id,
        major_version=major_version,
        ttl=ttl,
        initial_data=initial_data,
        counter=counter,
        eventgroup_id=eventgroup_id,
        num_options=num_options,
    )


def subscribe_ack_entry(
    eventgroup_id: int = EVENTGROUP_ID,
    *,
    service_id: int = SERVICE_ID,
    instance_id: int = INSTANCE_ID,
    major_version: int = MAJOR_VERSION,
    ttl: int = SUBSCRIBE_TTL_S,
    counter: int = 1,
    initial_data: bool = True,
    num_options: int = 0,
) -> SdEntry:
    return SdEntry(
        entry_type=SdEntryType.SUBSCRIBE_EVENTGROUP_ACK,
        service_id=service_id,
        instance_id=instance_id,
        major_version=major_version,
        ttl=ttl,
        initial_data=initial_data,
        counter=counter,
        eventgroup_id=eventgroup_id,
        num_options=num_options,
    )


# ── 클라이언트 상태기 ────────────────────────────────────────────────────────
class SdClient:
    """SOME/IP-SD 구독자 + SOME/IP 요청 클라이언트의 합성 상태기.

    `on_datagram(now_ms, data)` 로 들어온 데이터그램을 헤더 → SD/응답/통지 순으로
    검증하고, `tick(now_ms)` 로 TTL·구독 Ack·메서드 응답·이벤트 타임아웃을 본다.
    이상을 찾으면 `signals` 에 (시각, 사유)를 남긴다.
    """

    def __init__(
        self,
        *,
        client_id: int = CLIENT_ID,
        service_id: int = SERVICE_ID,
        instance_id: int = INSTANCE_ID,
        major_version: int = MAJOR_VERSION,
        eventgroup_id: int = EVENTGROUP_ID,
        interface_version: int = INTERFACE_VERSION,
    ) -> None:
        self.client_id = client_id
        self.service_id = service_id
        self.instance_id = instance_id
        self.major_version = major_version
        self.eventgroup_id = eventgroup_id
        self.interface_version = interface_version

        self.signals: list[Signal] = []

        self.service_available = False
        self.offer_endpoint: tuple[str, int] | None = None
        self.offer_expiry_ms: float | None = None
        self.offers_accepted = 0

        self.sub_state = SubState.NONE
        self.sub_deadline_ms: float | None = None
        self.subscribe_count = 0
        self.subscribe_ack_count = 0

        self.session_counter = 0
        self.pending_session: int | None = None
        self.pending_sent_ms: float | None = None
        self.pending_deadline_ms: float | None = None
        self.completed_sessions: set[int] = set()
        self.abandoned_sessions: set[int] = set()
        self.request_count = 0
        self.response_ok_count = 0
        self.last_response_latency_ms: float | None = None

        self.last_sd_session: int | None = None
        self.reboot_flag_latched = False
        self.reboot_seen_count = 0

        self.last_event_session: int | None = None
        self.last_event_seq: int | None = None
        self.last_event_time_ms: float | None = None
        self.event_timeout_flagged = False
        self.events_ok = 0

    # ── 신호 기록 ────────────────────────────────────────────────────────────
    def _signal(self, now_ms: float, reason: str, detail: str = "") -> None:
        self.signals.append(
            Signal(time_ms=round(now_ms, 3), reason=reason, detail=detail)
        )

    def first_signal(self) -> Signal | None:
        return self.signals[0] if self.signals else None

    # ── 송신 메시지 만들기 ───────────────────────────────────────────────────
    def build_find(self, sd_session_id: int) -> bytes:
        return build_sd_datagram(
            [find_entry(self.service_id, self.instance_id, self.major_version)],
            [],
            session_id=sd_session_id,
        )

    def build_subscribe(self, sd_session_id: int, counter: int = 1) -> bytes:
        entry = subscribe_entry(
            self.eventgroup_id,
            service_id=self.service_id,
            instance_id=self.instance_id,
            major_version=self.major_version,
            counter=counter,
        )
        option = SdOption(ip=CLIENT_IP, port=CLIENT_PORT, protocol=L4_UDP)
        return build_sd_datagram([entry], [option], session_id=sd_session_id)

    def begin_subscribe(self, now_ms: float) -> None:
        self.sub_state = SubState.PENDING
        self.sub_deadline_ms = now_ms + SUBSCRIBE_ACK_TIMEOUT_MS
        self.subscribe_count += 1
        self.last_event_session = None
        self.last_event_seq = None
        self.last_event_time_ms = None
        self.event_timeout_flagged = False

    def begin_request(self, now_ms: float, payload: bytes) -> SomeIpMessage:
        if self.pending_session is not None:
            raise RuntimeError("이미 진행 중인 요청이 있다")
        self.session_counter += 1
        session = self.session_counter
        self.pending_session = session
        self.pending_sent_ms = now_ms
        self.pending_deadline_ms = now_ms + METHOD_TIMEOUT_MS
        self.request_count += 1
        return SomeIpMessage(
            service_id=self.service_id,
            method_id=METHOD_GET,
            client_id=self.client_id,
            session_id=session,
            payload=payload,
            interface_version=self.interface_version,
            message_type=MessageType.REQUEST,
            return_code=ReturnCode.E_OK,
        )

    def _fail_pending(self) -> None:
        if self.pending_session is not None:
            self.abandoned_sessions.add(self.pending_session)
        self.pending_session = None
        self.pending_sent_ms = None
        self.pending_deadline_ms = None

    def _reset_peer_state(self) -> None:
        """서버 재부팅을 인지했을 때 피어 상태를 초기화한다(정상 동작)."""
        self.service_available = False
        self.offer_endpoint = None
        self.offer_expiry_ms = None
        if self.sub_state in (SubState.SUBSCRIBED, SubState.PENDING):
            self.sub_state = SubState.LOST
        self.sub_deadline_ms = None
        self.pending_session = None
        self.pending_sent_ms = None
        self.pending_deadline_ms = None
        self.last_event_session = None
        self.last_event_seq = None
        self.last_event_time_ms = None
        self.event_timeout_flagged = False

    # ── 타임아웃 ─────────────────────────────────────────────────────────────
    def next_deadline_ms(self) -> float | None:
        deadlines: list[float] = []
        if self.service_available and self.offer_expiry_ms is not None:
            deadlines.append(self.offer_expiry_ms + OFFER_EXPIRY_GRACE_MS)
        if self.sub_state is SubState.PENDING and self.sub_deadline_ms:
            deadlines.append(self.sub_deadline_ms)
        if self.pending_session is not None and self.pending_deadline_ms:
            deadlines.append(self.pending_deadline_ms)
        if (
            self.sub_state is SubState.SUBSCRIBED
            and self.last_event_time_ms is not None
            and not self.event_timeout_flagged
        ):
            deadlines.append(self.last_event_time_ms + EVENT_TIMEOUT_MS)
        return min(deadlines) if deadlines else None

    def tick(self, now_ms: float) -> None:
        """만료된 타이머를 판정한다."""
        if (
            self.service_available
            and self.offer_expiry_ms is not None
            and now_ms >= self.offer_expiry_ms + OFFER_EXPIRY_GRACE_MS
        ):
            self._signal(
                now_ms,
                "offer_ttl_expired",
                f"expired_at={round(self.offer_expiry_ms, 3)}",
            )
            self.service_available = False
            self.offer_endpoint = None
            self.offer_expiry_ms = None
            if self.sub_state is SubState.SUBSCRIBED:
                self.sub_state = SubState.LOST
            self.last_event_time_ms = None
            self.event_timeout_flagged = False
        if (
            self.sub_state is SubState.PENDING
            and self.sub_deadline_ms is not None
            and now_ms >= self.sub_deadline_ms
        ):
            self._signal(
                now_ms,
                "subscribe_ack_timeout",
                f"deadline={round(self.sub_deadline_ms, 3)}",
            )
            self.sub_state = SubState.NONE
            self.sub_deadline_ms = None
        if (
            self.pending_session is not None
            and self.pending_deadline_ms is not None
            and now_ms >= self.pending_deadline_ms
        ):
            self._signal(
                now_ms,
                "method_response_timeout",
                f"session={self.pending_session}",
            )
            self._fail_pending()
        if (
            self.sub_state is SubState.SUBSCRIBED
            and self.last_event_time_ms is not None
            and not self.event_timeout_flagged
            and now_ms >= self.last_event_time_ms + EVENT_TIMEOUT_MS
        ):
            self._signal(
                now_ms,
                "event_timeout",
                f"last_event={round(self.last_event_time_ms, 3)}",
            )
            self.event_timeout_flagged = True

    # ── 수신 ─────────────────────────────────────────────────────────────────
    def on_datagram(self, now_ms: float, data: bytes) -> None:
        """SOME/IP 데이터그램 하나를 검증·처리한다."""
        msg, reason = decode_someip(data)
        if msg is None:
            self._signal(now_ms, reason, f"bytes={len(data)}")
            # 단일 요청만 진행 중인 모델 — 프레이밍 오류 데이터그램은 그 응답으로 본다.
            if self.pending_session is not None:
                self._fail_pending()
            return
        if msg.service_id == SD_SERVICE_ID and msg.method_id == SD_METHOD_ID:
            self._on_sd(now_ms, msg)
            return
        if msg.message_type in (MessageType.RESPONSE, MessageType.ERROR):
            self._on_response(now_ms, msg)
            return
        if msg.message_type == MessageType.NOTIFICATION:
            self._on_notification(now_ms, msg)
            return
        self._signal(
            now_ms, "wrong_message_type",
            f"type=0x{int(msg.message_type):02X}",
        )
        if msg.session_id == self.pending_session:
            self._fail_pending()

    def _entry_endpoint(
        self, sd: SdPayload, entry: SdEntry
    ) -> tuple[str, int] | None:
        start = entry.index1
        stop = start + entry.num_options
        if start < 0 or stop > len(sd.options):
            return None
        for option in sd.options[start:stop]:
            if option.option_type == IPV4_ENDPOINT_OPTION:
                return (option.ip, option.port)
        return None

    def _on_sd(self, now_ms: float, msg: SomeIpMessage) -> None:
        if msg.protocol_version != PROTOCOL_VERSION:
            self._signal(
                now_ms, "protocol_version_mismatch",
                f"sd_pv=0x{msg.protocol_version:02X}",
            )
            return
        if msg.message_type != MessageType.NOTIFICATION:
            self._signal(
                now_ms, "wrong_message_type",
                f"sd_type=0x{int(msg.message_type):02X}",
            )
            return
        sd, reason = decode_sd_payload(msg.payload)
        if sd is None:
            self._signal(now_ms, reason, f"sd_bytes={len(msg.payload)}")
            return

        # 재부팅 플래그 상승 모서리 → 피어 상태 초기화(정상).
        if sd.reboot:
            if not self.reboot_flag_latched:
                self._reset_peer_state()
                self.reboot_seen_count += 1
            self.reboot_flag_latched = True
            self.last_sd_session = msg.session_id
        elif (
            self.last_sd_session is not None
            and msg.session_id <= self.last_sd_session
        ):
            # 재부팅 플래그를 못 본 채 SD 세션이 되돌아갔다.
            self._signal(
                now_ms, "reboot_flag_reset_missed",
                f"sd_session {self.last_sd_session}->{msg.session_id}",
            )
            self._reset_peer_state()
            self.last_sd_session = msg.session_id
            self.reboot_flag_latched = False
        else:
            self.reboot_flag_latched = False
            if (
                self.last_sd_session is None
                or msg.session_id > self.last_sd_session
            ):
                self.last_sd_session = msg.session_id

        for entry in sd.entries:
            if entry.entry_type == SdEntryType.OFFER_SERVICE:
                self._apply_offer(now_ms, sd, entry)
            elif entry.entry_type == SdEntryType.SUBSCRIBE_EVENTGROUP_ACK:
                self._apply_subscribe_ack(now_ms, entry)

    def _apply_offer(self, now_ms: float, sd: SdPayload, entry: SdEntry) -> None:
        if (
            entry.service_id != self.service_id
            or entry.instance_id != self.instance_id
            or entry.major_version != self.major_version
        ):
            return
        if entry.ttl == 0:
            # StopOffer — 정상 철수.
            self.service_available = False
            self.offer_endpoint = None
            self.offer_expiry_ms = None
            if self.sub_state is SubState.SUBSCRIBED:
                self.sub_state = SubState.LOST
                self.last_event_time_ms = None
            return
        endpoint = self._entry_endpoint(sd, entry)
        if endpoint is None:
            return
        self.offer_endpoint = endpoint
        self.service_available = True
        self.offer_expiry_ms = now_ms + entry.ttl * 1000.0
        self.offers_accepted += 1

    def _apply_subscribe_ack(self, now_ms: float, entry: SdEntry) -> None:
        if (
            entry.service_id != self.service_id
            or entry.instance_id != self.instance_id
            or entry.eventgroup_id != self.eventgroup_id
        ):
            return
        if self.sub_state is not SubState.PENDING:
            return
        if entry.ttl == 0:
            self._signal(now_ms, "subscribe_nack_rejected", "ack_ttl=0")
            self.sub_state = SubState.REJECTED
            self.sub_deadline_ms = None
            return
        self.sub_state = SubState.SUBSCRIBED
        self.sub_deadline_ms = None
        self.subscribe_ack_count += 1

    def _on_response(self, now_ms: float, msg: SomeIpMessage) -> None:
        if msg.message_type not in (MessageType.RESPONSE, MessageType.ERROR):
            self._signal(
                now_ms, "wrong_message_type",
                f"type=0x{int(msg.message_type):02X}",
            )
            if msg.session_id == self.pending_session:
                self._fail_pending()
            return
        if msg.client_id != self.client_id:
            self._signal(
                now_ms, "client_id_spoof",
                f"client_id=0x{msg.client_id:04X}",
            )
            self._fail_pending()
            return
        if self.pending_session is None:
            if msg.session_id in self.abandoned_sessions:
                return
            if msg.session_id in self.completed_sessions:
                self._signal(
                    now_ms, "session_id_duplicate",
                    f"session={msg.session_id}",
                )
            else:
                self._signal(
                    now_ms, "session_id_mismatch",
                    f"session={msg.session_id}",
                )
            return
        if msg.session_id != self.pending_session:
            if msg.session_id in self.completed_sessions:
                self._signal(
                    now_ms, "session_id_duplicate",
                    f"session={msg.session_id} pending={self.pending_session}",
                )
            else:
                self._signal(
                    now_ms, "session_id_mismatch",
                    f"session={msg.session_id} pending={self.pending_session}",
                )
            self._fail_pending()
            return
        if msg.protocol_version != PROTOCOL_VERSION:
            self._signal(
                now_ms, "protocol_version_mismatch",
                f"pv=0x{msg.protocol_version:02X}",
            )
            self._fail_pending()
            return
        if msg.interface_version != self.interface_version:
            self._signal(
                now_ms, "interface_version_mismatch",
                f"iv=0x{msg.interface_version:02X}",
            )
            self._fail_pending()
            return
        bad_rc = msg.return_code not in VALID_RETURN_CODES or (
            msg.message_type == MessageType.RESPONSE
            and msg.return_code != ReturnCode.E_OK
        ) or (
            msg.message_type == MessageType.ERROR
            and msg.return_code == ReturnCode.E_OK
        )
        if bad_rc:
            self._signal(
                now_ms, "invalid_return_code",
                f"rc=0x{msg.return_code:02X}",
            )
            self._fail_pending()
            return
        if self.pending_sent_ms is not None:
            self.last_response_latency_ms = round(
                now_ms - self.pending_sent_ms, 3
            )
        self.completed_sessions.add(msg.session_id)
        self.pending_session = None
        self.pending_sent_ms = None
        self.pending_deadline_ms = None
        self.response_ok_count += 1

    def _on_notification(self, now_ms: float, msg: SomeIpMessage) -> None:
        if self.sub_state is not SubState.SUBSCRIBED:
            return
        if msg.protocol_version != PROTOCOL_VERSION:
            self._signal(
                now_ms, "protocol_version_mismatch",
                f"pv=0x{msg.protocol_version:02X}",
            )
            return
        if msg.interface_version != self.interface_version:
            self._signal(
                now_ms, "interface_version_mismatch",
                f"iv=0x{msg.interface_version:02X}",
            )
            return
        if msg.return_code != ReturnCode.E_OK:
            self._signal(
                now_ms, "invalid_return_code",
                f"rc=0x{msg.return_code:02X}",
            )
            return
        if msg.client_id != 0:
            self._signal(
                now_ms, "client_id_spoof",
                f"notify_client_id=0x{msg.client_id:04X}",
            )
            return
        if len(msg.payload) < 4:
            self._signal(now_ms, "length_field_mismatch",
                         f"payload={len(msg.payload)}")
            return
        (seq,) = struct.unpack(">I", msg.payload[:4])

        if (
            self.last_event_session is not None
            and msg.session_id <= self.last_event_session
        ):
            self._signal(
                now_ms, "reboot_flag_reset_missed",
                f"event_session {self.last_event_session}->{msg.session_id}",
            )
            self._reset_peer_state()
            return

        session_jump = (
            self.last_event_session is not None
            and msg.session_id > self.last_event_session + 1
        )
        seq_jump = self.last_event_seq is not None and seq > self.last_event_seq + 1
        seq_back = self.last_event_seq is not None and seq <= self.last_event_seq
        if seq_back:
            self._signal(
                now_ms, "session_id_duplicate",
                f"seq {self.last_event_seq}->{seq}",
            )
            return
        if (session_jump or seq_jump) and not self.event_timeout_flagged:
            self._signal(
                now_ms, "event_sequence_gap",
                f"session {self.last_event_session}->{msg.session_id} "
                f"seq {self.last_event_seq}->{seq}",
            )

        self.last_event_session = msg.session_id
        self.last_event_seq = seq
        self.last_event_time_ms = now_ms
        self.event_timeout_flagged = False
        self.events_ok += 1


# ── 결정론 PRNG·통계 (에피소드 자체 포함) ────────────────────────────────────
_MASK64 = (1 << 64) - 1


class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    def __init__(self, seed: int) -> None:
        self.state = seed & _MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & _MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
        return z ^ (z >> 31)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))

    def randint(self, low: int, high: int) -> int:
        """폐구간 [low, high] 정수."""
        span = high - low + 1
        return low + int(self.next_u64() % span)

    def randbytes(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            out.extend(self.next_u64().to_bytes(8, "big"))
        return bytes(out[:n])


def median(values: Sequence[float]) -> float:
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
    half = z * math.sqrt(
        p * (1.0 - p) / n + z * z / (4.0 * n * n)
    ) / denom
    return min(1.0, center + half) * 100.0


def percentile(values: Sequence[float], q: float) -> float:
    """선형 보간 분위수(0 ≤ q ≤ 1)."""
    if not values:
        raise ValueError("빈 목록의 분위수는 없다")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac
