"""차량 SW QA #5 — 가상 SOME/IP & SOME/IP-SD 단위 테스트.

SOME/IP 16바이트 헤더와 SOME/IP-SD 엔트리·옵션·페이로드 코덱, 클라이언트
상태기(서비스 발견 · 구독 · 요청/응답 · 이벤트 통지 · 재부팅 플래그 · 타임아웃),
결함 시나리오 14종 + 의도된 한계 1종의 탐지·복구, 게이트 코덱·프로토콜 검사를
확인한다.
"""

from __future__ import annotations

import struct
from typing import Any

import pytest

from experiments.vehicle_sw.someip_sd import gate_someip05 as G
from experiments.vehicle_sw.someip_sd import someip as P
from experiments.vehicle_sw.someip_sd import someip_sim as M
from experiments.vehicle_sw.someip_sd.someip import (
    CLIENT_ID,
    CLIENT_IP,
    CLIENT_PORT,
    EVENT_ID,
    EVENTGROUP_ID,
    INSTANCE_ID,
    L4_UDP,
    METHOD_GET,
    SERVER_IP,
    SERVER_PORT,
    SERVICE_ID,
    MessageType,
    ReturnCode,
    SdClient,
    SdEntry,
    SdEntryType,
    SdOption,
    SdPayload,
    SomeIpMessage,
    SplitMix64,
    SubState,
    build_sd_datagram,
    corrupt_length_field,
    corrupt_sd_option_length,
    decode_sd_entry,
    decode_sd_payload,
    decode_someip,
    find_entry,
    offer_entry,
    patch_u8,
    patch_u16,
    subscribe_ack_entry,
    subscribe_entry,
)


# ── 도우미 ───────────────────────────────────────────────────────────────────
def _offer_dg(
    session: int = 1,
    ttl: int = 3,
    *,
    reboot: bool = False,
    unicast: bool = False,
    corrupt_option: bool = False,
) -> bytes:
    data = build_sd_datagram(
        [offer_entry(num_options=1, ttl=ttl)],
        [SdOption(ip=SERVER_IP, port=SERVER_PORT)],
        session_id=session,
        reboot=reboot,
        unicast=unicast,
    )
    if corrupt_option:
        data = corrupt_sd_option_length(data)
    return data


def _ack_dg(
    session: int = 2,
    ttl: int = 3,
    *,
    eventgroup: int = EVENTGROUP_ID,
) -> bytes:
    return build_sd_datagram(
        [subscribe_ack_entry(eventgroup, ttl=ttl)],
        [],
        session_id=session,
        unicast=True,
    )


def _resp_dg(
    session: int = 1,
    *,
    client_id: int = CLIENT_ID,
    message_type: int = MessageType.RESPONSE,
    return_code: int = ReturnCode.E_OK,
    protocol_version: int = 1,
    interface_version: int = 1,
    payload: bytes = b"RESP",
) -> bytes:
    return SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=client_id,
        session_id=session,
        payload=payload,
        protocol_version=protocol_version,
        interface_version=interface_version,
        message_type=message_type,
        return_code=return_code,
    ).encode()


def _notif_dg(
    session: int = 1,
    seq: int = 1,
    *,
    client_id: int = 0,
    return_code: int = ReturnCode.E_OK,
    protocol_version: int = 1,
    interface_version: int = 1,
) -> bytes:
    value = (seq * 2654435761) & 0xFFFFFFFF
    return SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=EVENT_ID,
        client_id=client_id,
        session_id=session,
        payload=struct.pack(">II", seq, value),
        protocol_version=protocol_version,
        interface_version=interface_version,
        message_type=MessageType.NOTIFICATION,
        return_code=return_code,
    ).encode()


def _subscribed() -> SdClient:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg(session=1))
    c.begin_subscribe(2.0)
    c.on_datagram(5.0, _ack_dg(session=2))
    return c


def _reasons(client: SdClient) -> list[str]:
    return [s.reason for s in client.signals]


# ── SOME/IP 헤더 코덱 ────────────────────────────────────────────────────────
def test_request_header_vector() -> None:
    msg = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=CLIENT_ID,
        session_id=1,
        payload=b"\xde\xad\xbe\xef",
    )
    raw = msg.encode()
    assert raw.hex().upper() == G.REQUEST_HEX
    assert len(raw) == P.HEADER_LEN + 4
    assert raw[:4] == b"\x12\x34\x00\x01"
    assert struct.unpack(">I", raw[4:8])[0] == 12


def test_response_header_vector() -> None:
    msg = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=CLIENT_ID,
        session_id=1,
        payload=b"\xde\xad\xbe\xef",
        message_type=MessageType.RESPONSE,
    )
    assert msg.encode().hex().upper() == G.RESPONSE_HEX
    assert msg.encode()[14] == 0x80


def test_message_id_property() -> None:
    msg = SomeIpMessage(0x1234, 0x8001, 0x0010, 1)
    assert msg.message_id == 0x12348001


def test_decode_roundtrip_message() -> None:
    msg = SomeIpMessage(
        0x1234, 0x0002, 0x0010, 7, b"abc",
        protocol_version=1, interface_version=1,
        message_type=MessageType.NOTIFICATION,
    )
    decoded, reason = decode_someip(msg.encode())
    assert reason == "ok"
    assert decoded == msg


def test_decode_truncated() -> None:
    raw = _resp_dg(1)
    assert decode_someip(raw[:15]) == (None, "truncated")
    assert decode_someip(b"") == (None, "truncated")


def test_decode_length_field_mismatch() -> None:
    raw = corrupt_length_field(_resp_dg(1), 4)
    assert decode_someip(raw) == (None, "length_field_mismatch")


def test_decode_length_field_too_small() -> None:
    raw = SomeIpMessage(0x1234, 1, 0x10, 1).encode()
    bad = patch_u8(patch_u8(patch_u8(patch_u8(raw, 4, 0), 5, 0), 6, 0), 7, 4)
    assert decode_someip(bad)[1] == "length_field_mismatch"


def test_decode_empty_payload() -> None:
    msg = SomeIpMessage(0x1234, 1, 0x10, 1)
    decoded, reason = decode_someip(msg.encode())
    assert reason == "ok"
    assert decoded is not None and decoded.payload == b""


def test_header_field_offsets() -> None:
    raw = _resp_dg(3, client_id=0x0042)
    assert raw[8:10] == b"\x00\x42"
    assert raw[10:12] == b"\x00\x03"
    assert raw[12] == 1
    assert raw[13] == 1
    assert raw[14] == 0x80
    assert raw[15] == 0


def test_return_code_values() -> None:
    assert int(ReturnCode.E_OK) == 0x00
    assert int(ReturnCode.E_NOT_OK) == 0x01
    assert int(ReturnCode.E_WRONG_PROTOCOL_VERSION) == 0x07
    assert int(ReturnCode.E_WRONG_INTERFACE_VERSION) == 0x08
    assert int(ReturnCode.E_MALFORMED_MESSAGE) == 0x09
    assert int(ReturnCode.E_WRONG_MESSAGE_TYPE) == 0x0A
    assert len(P.VALID_RETURN_CODES) == 11
    assert 0x7F not in P.VALID_RETURN_CODES


def test_message_type_values() -> None:
    assert int(MessageType.REQUEST) == 0x00
    assert int(MessageType.NOTIFICATION) == 0x02
    assert int(MessageType.RESPONSE) == 0x80
    assert int(MessageType.ERROR) == 0x81


# ── SOME/IP-SD 엔트리·옵션·페이로드 코덱 ────────────────────────────────────
def test_offer_entry_vector() -> None:
    entry = offer_entry(num_options=1)
    assert entry.encode().hex().upper() == G.OFFER_ENTRY_HEX
    assert len(entry.encode()) == 16
    assert entry.encode()[9:12] == b"\x00\x00\x03"


def test_subscribe_entry_vector() -> None:
    entry = subscribe_entry(
        EVENTGROUP_ID, ttl=5, counter=3, initial_data=False, num_options=0
    )
    assert entry.encode().hex().upper() == G.SUBSCRIBE_ENTRY_HEX
    assert entry.encode()[13] == 0x03
    assert entry.encode()[14:16] == b"\x10\x01"


def test_ack_entry_vector() -> None:
    entry = subscribe_ack_entry(ttl=3, counter=1)
    assert entry.encode().hex().upper() == G.ACK_ENTRY_HEX
    assert entry.encode()[13] == 0x81


def test_entry_roundtrip_offer() -> None:
    entry = offer_entry(minor_version=0x00010002, num_options=1)
    decoded, reason = decode_sd_entry(entry.encode())
    assert reason == "ok"
    assert decoded == entry


def test_entry_roundtrip_subscribe() -> None:
    entry = subscribe_entry(counter=5, initial_data=True, num_options=1)
    decoded, reason = decode_sd_entry(entry.encode())
    assert reason == "ok"
    assert decoded == entry
    assert decoded is not None
    assert decoded.counter == 5 and decoded.initial_data is True


def test_entry_roundtrip_ack() -> None:
    entry = subscribe_ack_entry(ttl=0, initial_data=False, counter=0)
    decoded, reason = decode_sd_entry(entry.encode())
    assert reason == "ok"
    assert decoded == entry and decoded is not None
    assert decoded.ttl == 0


def test_entry_unknown_type() -> None:
    raw = patch_u8(offer_entry().encode(), 0, 0x09)
    assert decode_sd_entry(raw) == (None, "sd_unknown_entry_type")


def test_entry_wrong_size() -> None:
    assert decode_sd_entry(b"\x00" * 15) == (None, "sd_length_mismatch")


def test_entry_ttl_24bit() -> None:
    entry = SdEntry(
        entry_type=SdEntryType.OFFER_SERVICE,
        service_id=SERVICE_ID,
        instance_id=INSTANCE_ID,
        major_version=1,
        ttl=0xFFFFFF,
    )
    assert entry.encode()[9:12].hex().upper() == "FFFFFF"
    decoded, _ = decode_sd_entry(entry.encode())
    assert decoded is not None and decoded.ttl == 0xFFFFFF


def test_entry_counter_masked() -> None:
    entry = subscribe_entry(counter=0x1F, initial_data=True)
    assert entry.encode()[13] == 0x8F
    assert entry.encode()[12] == 0x00


def test_option_vector() -> None:
    option = SdOption(
        option_type=P.IPV4_ENDPOINT_OPTION,
        ip="192.168.1.100",
        protocol=L4_UDP,
        port=30490,
    )
    raw = option.encode()
    assert raw.hex().upper() == G.ENDPOINT_OPTION_HEX
    assert len(raw) == 12
    assert raw[:2] == b"\x00\x09"


def test_option_bad_ip() -> None:
    with pytest.raises(ValueError):
        SdOption(ip="not-an-ip").encode()


def test_option_disable_marker_l4() -> None:
    option = SdOption(protocol=P.L4_TCP, port=30501)
    raw = option.encode()
    assert raw[8] == 0x00
    assert raw[9] == P.L4_TCP
    assert raw[10:12] == b"\x77\x25"


def test_payload_flags_encode() -> None:
    payload = SdPayload(reboot=True, unicast=True, explicit_initial=True)
    flags = payload.encode()[0]
    assert flags == P.SD_REBOOT_FLAG | P.SD_UNICAST_FLAG | P.SD_EXPLICIT_INITIAL_FLAG


def test_payload_roundtrip() -> None:
    payload = SdPayload(
        entries=(offer_entry(num_options=1),),
        options=(SdOption(),),
        reboot=True,
        unicast=False,
    )
    decoded, reason = decode_sd_payload(payload.encode())
    assert reason == "ok"
    assert decoded == payload


def test_payload_offer_layout() -> None:
    payload = SdPayload(entries=(offer_entry(num_options=1),), options=(SdOption(),))
    raw = payload.encode()
    assert len(raw) == 40
    assert struct.unpack(">I", raw[4:8])[0] == 16
    assert struct.unpack(">I", raw[24:28])[0] == 12


def test_payload_entries_len_misaligned() -> None:
    raw = bytearray(SdPayload(entries=(offer_entry(),)).encode())
    raw[7] = 15
    assert decode_sd_payload(bytes(raw)) == (None, "sd_length_mismatch")


def test_payload_entries_overrun() -> None:
    raw = bytearray(SdPayload(entries=(offer_entry(),)).encode())
    raw[7] = 32
    assert decode_sd_payload(bytes(raw))[1] == "sd_length_mismatch"


def test_payload_options_overrun() -> None:
    raw = SdPayload(entries=(offer_entry(num_options=1),), options=(SdOption(),))
    raw_bytes = raw.encode()
    bad = corrupt_sd_option_length(
        SomeIpMessage(
            service_id=P.SD_SERVICE_ID,
            method_id=P.SD_METHOD_ID,
            client_id=0,
            session_id=1,
            payload=raw_bytes,
            message_type=MessageType.NOTIFICATION,
        ).encode()
    )
    msg, _ = decode_someip(bad)
    assert msg is not None
    assert decode_sd_payload(msg.payload)[1] == "sd_length_mismatch"


def test_payload_options_trailing_bytes() -> None:
    raw = SdPayload(entries=(), options=()).encode() + b"\x00"
    assert decode_sd_payload(raw)[1] == "sd_length_mismatch"


def test_payload_too_short() -> None:
    assert decode_sd_payload(b"\x00" * 7)[1] == "sd_length_mismatch"


def test_payload_options_len_mismatch() -> None:
    raw = bytearray(SdPayload(entries=(), options=()).encode())
    raw[4:8] = b"\x00\x00\x00\x00"
    raw[8:12] = b"\x00\x00\x00\x05"
    assert decode_sd_payload(bytes(raw))[1] == "sd_length_mismatch"


def test_build_sd_datagram_header() -> None:
    raw = _offer_dg(session=1)
    assert raw[:4] == b"\xff\xff\x81\x00"
    assert struct.unpack(">I", raw[4:8])[0] == 48
    assert raw[8:12] == b"\x00\x00\x00\x01"
    assert raw[12:16] == b"\x01\x01\x02\x00"


def test_build_sd_datagram_reboot_flag() -> None:
    raw = _offer_dg(session=1, reboot=True, unicast=True)
    assert raw[16] == 0xC0
    assert raw[17:20] == b"\x00\x00\x00"


def test_offer_datagram_full_vector() -> None:
    assert _offer_dg(session=1).hex().upper() == G.OFFER_DATAGRAM_HEX
    assert len(_offer_dg(session=1)) == 56


def test_find_entry_and_datagram_len() -> None:
    entry = find_entry()
    assert entry.ttl == 0
    assert entry.minor_version == 0xFFFFFFFF
    data = build_sd_datagram([entry], [], session_id=1)
    assert len(data) == 44


def test_subscribe_datagram_len() -> None:
    data = build_sd_datagram(
        [subscribe_entry(num_options=1)],
        [SdOption(ip=CLIENT_IP, port=CLIENT_PORT)],
        session_id=1,
    )
    assert len(data) == 56


def test_patch_helpers() -> None:
    raw = _resp_dg(1)
    assert patch_u8(raw, P.OFF_PROTOCOL_VERSION, 2)[12] == 2
    assert patch_u16(raw, P.OFF_SESSION_ID, 0x0102)[10:12] == b"\x01\x02"
    assert patch_u16(raw, P.OFF_CLIENT_ID, 0x1234)[8:10] == b"\x12\x34"


# ── 클라이언트 — 서비스 발견·구독 ────────────────────────────────────────────
def test_clean_flow() -> None:
    c = _subscribed()
    req = c.begin_request(6.0, b"Q")
    c.on_datagram(8.0, _resp_dg(req.session_id))
    for i in range(1, 4):
        c.on_datagram(20.0 + i * 10, _notif_dg(session=i, seq=i))
    assert _reasons(c) == []
    assert c.sub_state is SubState.SUBSCRIBED
    assert c.service_available
    assert c.offer_endpoint == (SERVER_IP, SERVER_PORT)
    assert c.response_ok_count == 1
    assert c.events_ok == 3
    assert c.last_response_latency_ms == 2.0


def test_offer_other_service_ignored() -> None:
    c = SdClient()
    data = build_sd_datagram(
        [offer_entry(service_id=0x9999, num_options=1)],
        [SdOption()],
        session_id=1,
    )
    c.on_datagram(0.0, data)
    assert not c.service_available
    assert _reasons(c) == []


def test_offer_other_major_ignored() -> None:
    c = SdClient()
    data = build_sd_datagram(
        [offer_entry(major_version=2, num_options=1)],
        [SdOption()],
        session_id=1,
    )
    c.on_datagram(0.0, data)
    assert not c.service_available


def test_offer_without_option_ignored() -> None:
    c = SdClient()
    data = build_sd_datagram(
        [offer_entry(num_options=0)], [], session_id=1
    )
    c.on_datagram(0.0, data)
    assert not c.service_available
    assert _reasons(c) == []


def test_offer_option_index_out_of_range() -> None:
    c = SdClient()
    entry = offer_entry(num_options=2)
    data = build_sd_datagram([entry], [SdOption()], session_id=1)
    c.on_datagram(0.0, data)
    assert not c.service_available


def test_offer_ttl_zero_stop() -> None:
    c = _subscribed()
    stop = build_sd_datagram(
        [offer_entry(ttl=0, num_options=1)],
        [SdOption()],
        session_id=3,
    )
    c.on_datagram(6.0, stop)
    assert _reasons(c) == []
    assert not c.service_available
    assert c.sub_state is SubState.LOST


def test_offer_expiry_boundary() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg(ttl=3))
    c.tick(3049.99)
    assert _reasons(c) == []
    c.tick(3050.01)
    assert _reasons(c) == ["offer_ttl_expired"]
    assert not c.service_available
    assert c.offer_expiry_ms is None


def test_offer_expiry_marks_subscription_lost() -> None:
    c = _subscribed()
    c.on_datagram(5.0, _offer_dg(session=3, ttl=1))
    c.tick(1054.99)
    assert _reasons(c) == []
    c.tick(1055.02)
    assert _reasons(c) == ["offer_ttl_expired"]
    assert c.sub_state is SubState.LOST


def test_subscribe_ack_timeout_boundary() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg())
    c.begin_subscribe(100.0)
    assert c.sub_state is SubState.PENDING
    c.tick(199.99)
    assert _reasons(c) == []
    c.tick(200.01)
    assert _reasons(c) == ["subscribe_ack_timeout"]
    assert c.sub_state is SubState.NONE
    assert c.sub_deadline_ms is None


def test_subscribe_count_and_state() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg())
    c.begin_subscribe(2.0)
    c.begin_subscribe(3.0)
    assert c.subscribe_count == 2
    c.on_datagram(5.0, _ack_dg(session=2))
    assert c.sub_state is SubState.SUBSCRIBED
    assert c.subscribe_ack_count == 1


def test_begin_subscribe_resets_event_baseline() -> None:
    c = _subscribed()
    c.on_datagram(20.0, _notif_dg(1, 1))
    c.on_datagram(30.0, _notif_dg(2, 2))
    c.begin_subscribe(40.0)
    assert c.last_event_session is None
    assert c.last_event_seq is None
    assert c.last_event_time_ms is None


def test_subscribe_nack() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg())
    c.begin_subscribe(2.0)
    c.on_datagram(5.0, _ack_dg(ttl=0))
    assert _reasons(c) == ["subscribe_nack_rejected"]
    assert c.sub_state is SubState.REJECTED
    assert c.subscribe_ack_count == 0


def test_ack_other_eventgroup_ignored() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg())
    c.begin_subscribe(2.0)
    c.on_datagram(5.0, _ack_dg(eventgroup=0x2002))
    assert _reasons(c) == []
    assert c.sub_state is SubState.PENDING


def test_ack_without_pending_ignored() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg())
    c.on_datagram(5.0, _ack_dg(session=2))
    assert _reasons(c) == []
    assert c.sub_state is SubState.NONE


# ── 클라이언트 — 요청/응답 ───────────────────────────────────────────────────
def test_begin_request_fields() -> None:
    c = _subscribed()
    msg = c.begin_request(10.0, b"PAYLOAD")
    assert msg.service_id == SERVICE_ID
    assert msg.method_id == METHOD_GET
    assert msg.client_id == CLIENT_ID
    assert msg.session_id == 1
    assert msg.message_type == MessageType.REQUEST
    assert msg.return_code == ReturnCode.E_OK
    assert msg.payload == b"PAYLOAD"
    assert c.pending_session == 1
    assert c.pending_deadline_ms == 60.0


def test_begin_request_while_pending_raises() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    with pytest.raises(RuntimeError):
        c.begin_request(11.0, b"Q")


def test_method_timeout_boundary() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.tick(59.99)
    assert _reasons(c) == []
    c.tick(60.01)
    assert _reasons(c) == ["method_response_timeout"]
    assert c.pending_session is None
    assert 1 in c.abandoned_sessions


def test_response_ok_clears_pending() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.5, _resp_dg(1))
    assert c.pending_session is None
    assert c.response_ok_count == 1
    assert c.completed_sessions == {1}
    assert c.last_response_latency_ms == 2.5
    assert _reasons(c) == []


def test_response_client_id_spoof() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, client_id=0x0099))
    assert _reasons(c) == ["client_id_spoof"]
    assert c.pending_session is None
    assert c.response_ok_count == 0


def test_response_session_jump() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(4))
    assert _reasons(c) == ["session_id_mismatch"]
    assert c.pending_session is None
    assert c.completed_sessions == set()


def test_response_session_duplicate() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q1")
    c.on_datagram(12.0, _resp_dg(1))
    c.begin_request(13.0, b"Q2")
    c.on_datagram(15.0, _resp_dg(1))
    assert _reasons(c) == ["session_id_duplicate"]
    assert c.pending_session is None
    assert c.response_ok_count == 1


def test_response_unsolicited_ignored_after_abandon() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(4))
    assert _reasons(c) == ["session_id_mismatch"]
    c.on_datagram(13.0, _resp_dg(1))
    assert _reasons(c) == ["session_id_mismatch"]
    assert c.response_ok_count == 0


def test_response_unsolicited_new_session_signal() -> None:
    c = _subscribed()
    c.on_datagram(12.0, _resp_dg(9))
    assert _reasons(c) == ["session_id_mismatch"]


def test_response_protocol_version_mismatch() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, protocol_version=2))
    assert _reasons(c) == ["protocol_version_mismatch"]
    assert c.pending_session is None


def test_response_interface_version_mismatch() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, interface_version=2))
    assert _reasons(c) == ["interface_version_mismatch"]
    assert c.pending_session is None


def test_response_invalid_return_code() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, return_code=0x7F))
    assert _reasons(c) == ["invalid_return_code"]
    assert c.pending_session is None


def test_response_e_not_ok_rejected() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, return_code=ReturnCode.E_NOT_OK))
    assert _reasons(c) == ["invalid_return_code"]
    assert c.response_ok_count == 0


def test_error_with_error_code_accepted() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(
        12.0,
        _resp_dg(
            1, message_type=MessageType.ERROR,
            return_code=ReturnCode.E_NOT_OK,
        ),
    )
    assert _reasons(c) == []
    assert c.response_ok_count == 1


def test_error_with_e_ok_rejected() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(
        12.0,
        _resp_dg(1, message_type=MessageType.ERROR, return_code=ReturnCode.E_OK),
    )
    assert _reasons(c) == ["invalid_return_code"]


def test_response_wrong_message_type() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1, message_type=MessageType.REQUEST))
    assert _reasons(c) == ["wrong_message_type"]
    assert c.pending_session is None


def test_response_length_mismatch_clears_pending() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, corrupt_length_field(_resp_dg(1), 4))
    assert _reasons(c) == ["length_field_mismatch"]
    assert c.pending_session is None


def test_response_truncated_clears_pending() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q")
    c.on_datagram(12.0, _resp_dg(1)[:12])
    assert _reasons(c) == ["truncated"]
    assert c.pending_session is None


def test_second_session_progression() -> None:
    c = _subscribed()
    c.begin_request(10.0, b"Q1")
    c.on_datagram(12.0, _resp_dg(1))
    msg = c.begin_request(13.0, b"Q2")
    assert msg.session_id == 2
    c.on_datagram(15.0, _resp_dg(2))
    assert c.response_ok_count == 2
    assert c.completed_sessions == {1, 2}
    assert _reasons(c) == []


# ── 클라이언트 — 통지·재부팅 ─────────────────────────────────────────────────
def test_notification_while_unsubscribed_ignored() -> None:
    c = SdClient()
    c.on_datagram(0.0, _notif_dg(1, 1))
    assert _reasons(c) == []
    assert c.events_ok == 0


def test_notification_accepted_updates_state() -> None:
    c = _subscribed()
    c.on_datagram(20.0, _notif_dg(1, 1))
    assert c.events_ok == 1
    assert c.last_event_session == 1
    assert c.last_event_seq == 1
    assert c.last_event_time_ms == 20.0
    assert _reasons(c) == []


def test_notification_gap_signal() -> None:
    c = _subscribed()
    for i in range(1, 4):
        c.on_datagram(20.0 + i * 10, _notif_dg(i, i))
    c.on_datagram(60.0, _notif_dg(6, 6))
    assert _reasons(c) == ["event_sequence_gap"]
    assert c.events_ok == 4
    assert c.last_event_session == 6
    assert c.last_event_seq == 6


def test_notification_timeout_boundary_and_resync() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1))
    c.tick(479.99)
    assert _reasons(c) == []
    c.tick(480.01)
    assert _reasons(c) == ["event_timeout"]
    assert c.event_timeout_flagged is True
    c.on_datagram(630.0, _notif_dg(7, 7))
    assert _reasons(c) == ["event_timeout"]
    assert c.events_ok == 2
    assert c.event_timeout_flagged is False
    assert c.last_event_session == 7


def test_notification_seq_back_not_accepted() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1))
    c.on_datagram(40.0, _notif_dg(2, 2))
    c.on_datagram(50.0, _notif_dg(3, 2))
    assert _reasons(c) == ["session_id_duplicate"]
    assert c.events_ok == 2
    assert c.last_event_session == 2


def test_notification_session_regression() -> None:
    c = _subscribed()
    for i in range(1, 4):
        c.on_datagram(20.0 + i * 10, _notif_dg(i, i))
    c.on_datagram(60.0, _notif_dg(1, 4))
    assert _reasons(c) == ["reboot_flag_reset_missed"]
    assert c.sub_state is SubState.LOST
    assert c.events_ok == 3


def test_notification_short_payload() -> None:
    c = _subscribed()
    msg = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=EVENT_ID,
        client_id=0,
        session_id=1,
        payload=b"\x00\x01",
        message_type=MessageType.NOTIFICATION,
    )
    c.on_datagram(30.0, msg.encode())
    assert _reasons(c) == ["length_field_mismatch"]
    assert c.events_ok == 0


def test_notification_client_id_check() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1, client_id=0x0011))
    assert _reasons(c) == ["client_id_spoof"]
    assert c.events_ok == 0


def test_notification_return_code_check() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1, return_code=0x01))
    assert _reasons(c) == ["invalid_return_code"]


def test_notification_interface_version_check() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1, interface_version=2))
    assert _reasons(c) == ["interface_version_mismatch"]


def test_notification_protocol_version_check() -> None:
    c = _subscribed()
    c.on_datagram(30.0, _notif_dg(1, 1, protocol_version=2))
    assert _reasons(c) == ["protocol_version_mismatch"]


def test_reboot_flag_clean_reset() -> None:
    c = _subscribed()
    c.begin_request(6.0, b"Q")
    c.on_datagram(8.0, _resp_dg(1))
    c.on_datagram(20.0, _offer_dg(session=1, reboot=True))
    assert _reasons(c) == []
    assert c.reboot_seen_count == 1
    assert c.sub_state is SubState.LOST
    assert c.service_available
    assert c.pending_session is None
    c.begin_subscribe(22.0)
    c.on_datagram(25.0, _ack_dg(session=2))
    assert c.sub_state is SubState.SUBSCRIBED
    c.on_datagram(50.0, _notif_dg(1, 1))
    assert _reasons(c) == []
    assert c.events_ok == 1


def test_reboot_flag_latch_clears_after_normal_sd() -> None:
    c = _subscribed()
    c.on_datagram(20.0, _offer_dg(session=1, reboot=True))
    assert c.reboot_flag_latched is True
    c.on_datagram(30.0, _offer_dg(session=2))
    assert c.reboot_flag_latched is False
    assert _reasons(c) == []


def test_sd_session_regression_signal() -> None:
    c = _subscribed()
    c.on_datagram(20.0, _offer_dg(session=2, reboot=False))
    assert _reasons(c) == ["reboot_flag_reset_missed"]
    assert c.sub_state is SubState.LOST
    assert c.service_available
    assert c.reboot_seen_count == 0


def test_sd_protocol_version_mismatch() -> None:
    c = SdClient()
    data = build_sd_datagram(
        [offer_entry(num_options=1)],
        [SdOption()],
        session_id=1,
        protocol_version=0x02,
    )
    c.on_datagram(0.0, data)
    assert _reasons(c) == ["protocol_version_mismatch"]
    assert not c.service_available


def test_sd_wrong_message_type() -> None:
    c = SdClient()
    data = build_sd_datagram(
        [offer_entry(num_options=1)],
        [SdOption()],
        session_id=1,
        message_type=MessageType.REQUEST,
    )
    c.on_datagram(0.0, data)
    assert _reasons(c) == ["wrong_message_type"]
    assert not c.service_available


def test_sd_option_overrun_signal() -> None:
    c = SdClient()
    c.on_datagram(0.0, _offer_dg(corrupt_option=True))
    assert _reasons(c) == ["sd_length_mismatch"]
    assert not c.service_available


def test_unknown_datagram_type_signal() -> None:
    c = SdClient()
    raw = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=CLIENT_ID,
        session_id=1,
        message_type=MessageType.REQUEST_NO_RETURN,
    ).encode()
    c.on_datagram(1.0, raw)
    assert _reasons(c) == ["wrong_message_type"]


def test_next_deadline_tracks_earliest() -> None:
    c = SdClient()
    assert c.next_deadline_ms() is None
    c.on_datagram(0.0, _offer_dg(ttl=3))
    assert c.next_deadline_ms() == 3050.0
    c.begin_subscribe(10.0)
    assert c.next_deadline_ms() == 110.0
    c.on_datagram(20.0, _ack_dg(session=2))
    c.begin_request(30.0, b"Q")
    assert c.next_deadline_ms() == 80.0
    c.on_datagram(35.0, _resp_dg(1))
    c.on_datagram(40.0, _notif_dg(1, 1))
    assert c.next_deadline_ms() == 490.0


# ── 시뮬레이션 — 정상·결함·한계·대조 ─────────────────────────────────────────
def test_normal_find_flow_clean() -> None:
    plan = M._normal_plan("normal_find_subscribe_flow")
    out = M._Sim(plan, 12345, inject=False).run()
    assert out.signals == []
    assert out.final_state == "up/SUBSCRIBED"
    assert out.requests_ok == 2
    assert out.events_ok == 9
    assert out.subscribes == 1
    assert out.offers_accepted == 1


def test_normal_periodic_renewal_clean() -> None:
    out = M._Sim(
        M._normal_plan("normal_periodic_offer_renewal"), 12345, inject=False
    ).run()
    assert out.signals == []
    assert out.final_state == "up/SUBSCRIBED"
    assert out.offers_accepted == 2
    assert out.events_ok == 12


def test_normal_reboot_with_flag_clean() -> None:
    out = M._Sim(
        M._normal_plan("normal_server_reboot_with_flag"), 12345, inject=False
    ).run()
    assert out.signals == []
    assert out.final_state == "up/SUBSCRIBED"
    assert out.reboots_seen == 1
    assert out.subscribes == 2
    assert out.offers_accepted == 3
    assert out.events_ok == 13


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("offer_ttl_expired", "offer_ttl_expired"),
        ("subscribe_ack_timeout", "subscribe_ack_timeout"),
        ("subscribe_nack_rejected", "subscribe_nack_rejected"),
        ("method_response_timeout", "method_response_timeout"),
        ("protocol_version_mismatch", "protocol_version_mismatch"),
        ("interface_version_mismatch", "interface_version_mismatch"),
        ("invalid_return_code", "invalid_return_code"),
        ("length_field_mismatch", "length_field_mismatch"),
        ("client_id_spoof", "client_id_spoof"),
        ("reboot_flag_reset_missed", "reboot_flag_reset_missed"),
        ("malformed_sd_option_overrun", "sd_length_mismatch"),
        ("wrong_message_type", "wrong_message_type"),
    ],
)
def test_scenario_single_reason_detected_and_recovered(
    key: str, expected: str
) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    for trial in range(3):
        seed = M._trial_seed(M.BASE_SEED, 500 + trial, 0)
        out = M.run_trial(key, seed, inject=True)
        assert out.detected is True
        assert out.reason == expected
        assert out.reason in spec.expected_reasons
        assert out.recovered is True
        assert out.final_state == "up/SUBSCRIBED"
        assert out.latency_ms is not None and out.latency_ms > 0
        lo, hi = G.LATENCY_WINDOWS_MS[key]
        assert lo <= out.latency_ms <= hi


@pytest.mark.parametrize("trial", range(6))
def test_scenario_session_jump_or_dup(trial: int) -> None:
    seed = M._trial_seed(M.BASE_SEED, 501, trial)
    out = M.run_trial("session_id_jump_or_dup", seed, inject=True)
    assert out.detected is True
    assert out.reason in ("session_id_mismatch", "session_id_duplicate")
    assert out.recovered is True
    assert out.final_state == "up/SUBSCRIBED"


@pytest.mark.parametrize("trial", range(6))
def test_scenario_event_burst_drop(trial: int) -> None:
    seed = M._trial_seed(M.BASE_SEED, 502, trial)
    out = M.run_trial("event_burst_drop", seed, inject=True)
    assert out.detected is True
    assert out.reason in ("event_sequence_gap", "event_timeout")
    assert out.recovered is True
    assert out.events_after_signal >= 1
    assert out.probe_ok is True


def test_scenario_limitation_not_detected() -> None:
    out = M.run_trial("source_endpoint_spoof_unseen", 999, inject=True)
    assert out.detected is False
    assert out.reason == ""
    assert out.recovered is False
    assert out.final_state == "up/SUBSCRIBED"
    assert out.requests_ok == 2


@pytest.mark.parametrize("spec", M.SCENARIOS, ids=[s.key for s in M.SCENARIOS])
def test_scenario_control_clean(spec: M.ScenarioSpec) -> None:
    for trial in range(2):
        seed = M._trial_seed(M.BASE_SEED, 600 + trial, 0)
        out = M.run_trial(spec.key, seed, inject=False)
        assert out.signals == []
        assert out.final_state == "up/SUBSCRIBED"
        assert out.requests_ok >= 2
        assert out.events_ok >= 5


def test_scenario_latency_identity_checks() -> None:
    out = M.run_trial("method_response_timeout", 4242, inject=True)
    assert out.latency_ms is not None
    assert 45.0 <= out.latency_ms <= 52.0
    assert out.probe_ok is True


def test_scenario_offer_expiry_long_latency() -> None:
    out = M.run_trial("offer_ttl_expired", 4242, inject=True)
    assert out.reason == "offer_ttl_expired"
    assert out.latency_ms is not None
    assert 2050.0 <= out.latency_ms <= 2065.0
    assert out.requests_ok == 3
    assert out.events_after_signal >= 1


def test_scenario_reboot_latency() -> None:
    out = M.run_trial("reboot_flag_reset_missed", 4242, inject=True)
    assert out.reason == "reboot_flag_reset_missed"
    assert out.latency_ms is not None
    assert 285.0 <= out.latency_ms <= 300.0
    assert out.events_after_signal >= 1


def test_replay_determinism() -> None:
    seed = M._trial_seed(M.BASE_SEED, 100 + 9 * 2, 0)
    first = M.run_trial("event_burst_drop", seed, inject=True)
    second = M.run_trial("event_burst_drop", seed, inject=True)
    assert first == second


def test_trial_seed_distinct() -> None:
    seeds = {M._trial_seed(M.BASE_SEED, s, t) for s in range(5) for t in range(5)}
    assert len(seeds) == 25


def test_experiment_small_shape() -> None:
    run = M.run_experiment(normal_trials=1, fault_trials=1)
    assert run["experiment"] == "vehicle_sw/someip_sd"
    assert run["scenario_order"] == [s.key for s in M.SCENARIOS]
    assert len(run["scenario_order"]) == 15
    assert run["totals"]["fault_scenarios"] == 15
    assert run["totals"]["limitation_keys"] == [
        "source_endpoint_spoof_unseen"
    ]
    assert run["config"]["base_seed"] == M.BASE_SEED == 20261229
    assert run["vectors"]["offer_datagram_len"] == 56


def test_signal_catalog_covers_fault_reasons() -> None:
    catalog = M._signal_catalog()
    assert [row["reason"] for row in catalog] == list(P.FAULT_REASONS)
    assert len(catalog) == 18


def test_scenario_specs_consistent() -> None:
    keys = [s.key for s in M.SCENARIOS]
    assert len(keys) == len(set(keys)) == 15
    for spec in M.SCENARIOS:
        assert spec.plan.key == spec.key
        for reason in spec.expected_reasons:
            assert reason in P.FAULT_REASONS
        if spec.detection == "detected":
            assert spec.recovered_expected is True
            assert spec.expected_reasons
        else:
            assert spec.detection == "limitation"
            assert spec.expected_reasons == ()


def test_splitmix64_deterministic() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    assert a.randint(2, 4) in (2, 3, 4)
    assert len(SplitMix64(1).randbytes(13)) == 13


def test_stats_helpers() -> None:
    assert P.median([3.0, 1.0, 2.0]) == 2.0
    assert P.median([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert round(P.wilson_upper_pct(0, 600), 4) == 0.6362
    assert P.percentile([1.0, 2.0, 3.0], 0.5) == 2.0
    with pytest.raises(ValueError):
        P.median([])


# ── 게이트 코덱·프로토콜 검사 ────────────────────────────────────────────────
def test_gate_codec_checks_all_pass() -> None:
    checks: list[dict[str, Any]] = []
    G._codec_checks(checks, {"vectors": M._vectors()})
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 22


def test_gate_protocol_checks_all_pass() -> None:
    checks: list[dict[str, Any]] = []
    G._protocol_checks(checks)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 30


def test_gate_demo_helpers_decode() -> None:
    msg, reason = decode_someip(G._resp_dg(1))
    assert reason == "ok" and msg is not None
    assert msg.message_type == MessageType.RESPONSE
    msg_n, reason_n = decode_someip(G._notif_dg(1, 1))
    assert reason_n == "ok" and msg_n is not None
    assert msg_n.message_type == MessageType.NOTIFICATION
    sd_msg, sd_reason = decode_someip(G._offer_dg())
    assert sd_reason == "ok" and sd_msg is not None
    payload, p_reason = decode_sd_payload(sd_msg.payload)
    assert p_reason == "ok" and payload is not None
    assert payload.entries[0].entry_type == SdEntryType.OFFER_SERVICE
