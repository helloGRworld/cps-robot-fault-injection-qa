"""차량 SW QA #5 게이트 — 가상 SOME/IP & SOME/IP-SD 결함 검증의 수치 계약.

`someip_sim.run_experiment()` 결과(run.json)를 입력으로 SOME/IP 헤더·SD 엔트리·
옵션 코덱(벡터·왕복·길이 불일치), 클라이언트 상태기(구독·요청/응답·이벤트·
재부팅 플래그), 정상 시퀀스 3갈래, 결함 14종 + 의도된 한계 1종, 정상 대조, 재현·
설정 계약을 채점하고 `gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료
코드 1.

    python3 experiments/vehicle_sw/someip_sd/gate_someip05.py \\
        --json reports/vehicle-sw-someip05/run.json \\
        --gate-json reports/vehicle-sw-someip05/gate.json \\
        --txt reports/vehicle-sw-someip05/gate-run.txt
    python3 experiments/vehicle_sw/someip_sd/gate_someip05.py \\
        --from-json reports/vehicle-sw-someip05/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import struct
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.someip_sd import someip as P
from experiments.vehicle_sw.someip_sd import someip_sim as M
from experiments.vehicle_sw.someip_sd.someip import (
    CLIENT_ID,
    CLIENT_IP,
    CLIENT_PORT,
    EVENT_ID,
    EVENTGROUP_ID,
    INSTANCE_ID,
    MAJOR_VERSION,
    METHOD_GET,
    SERVER_IP,
    SERVER_PORT,
    SERVICE_ID,
    MessageType,
    ReturnCode,
    SdClient,
    SdOption,
    SomeIpMessage,
    SubState,
    build_sd_datagram,
    corrupt_length_field,
    corrupt_sd_option_length,
    offer_entry,
    subscribe_ack_entry,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-someip05" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-someip05" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-someip05" / "gate-run.txt"

REQUEST_HEX = "123400010000000C0010000101010000DEADBEEF"
RESPONSE_HEX = "123400010000000C0010000101018000DEADBEEF"
OFFER_ENTRY_HEX = "01000001123400010100000300000000"
SUBSCRIBE_ENTRY_HEX = "06000000123400010100000500031001"
ACK_ENTRY_HEX = "07000000123400010100000300811001"
ENDPOINT_OPTION_HEX = "00090400C0A801640011771A"
OFFER_DATAGRAM_HEX = (
    "FFFF8100000000300000000101010200"
    "000000000000001001000001123400010100000300000000"
    "0000000C00090400C0A8000A00117725"
)

LATENCY_WINDOWS_MS: dict[str, tuple[float, float]] = {
    "offer_ttl_expired": (2050.0, 2065.0),
    "subscribe_ack_timeout": (90.0, 105.0),
    "subscribe_nack_rejected": (1.0, 2.5),
    "method_response_timeout": (45.0, 52.0),
    "session_id_jump_or_dup": (1.0, 2.5),
    "protocol_version_mismatch": (1.0, 2.5),
    "interface_version_mismatch": (1.0, 2.5),
    "invalid_return_code": (1.0, 2.5),
    "length_field_mismatch": (1.0, 2.5),
    "event_burst_drop": (295.0, 360.0),
    "client_id_spoof": (1.0, 2.5),
    "reboot_flag_reset_missed": (285.0, 300.0),
    "malformed_sd_option_overrun": (1.0, 2.5),
    "wrong_message_type": (1.0, 2.5),
}

EXPECTED_REASON_COUNTS: dict[str, dict[str, int]] = {
    "offer_ttl_expired": {"offer_ttl_expired": 200},
    "subscribe_ack_timeout": {"subscribe_ack_timeout": 200},
    "subscribe_nack_rejected": {"subscribe_nack_rejected": 200},
    "method_response_timeout": {"method_response_timeout": 200},
    "session_id_jump_or_dup": {
        "session_id_duplicate": 102,
        "session_id_mismatch": 98,
    },
    "protocol_version_mismatch": {"protocol_version_mismatch": 200},
    "interface_version_mismatch": {"interface_version_mismatch": 200},
    "invalid_return_code": {"invalid_return_code": 200},
    "length_field_mismatch": {"length_field_mismatch": 200},
    "event_burst_drop": {"event_sequence_gap": 45, "event_timeout": 155},
    "client_id_spoof": {"client_id_spoof": 200},
    "reboot_flag_reset_missed": {"reboot_flag_reset_missed": 200},
    "malformed_sd_option_overrun": {"sd_length_mismatch": 200},
    "wrong_message_type": {"wrong_message_type": 200},
    "source_endpoint_spoof_unseen": {},
}

CLOCK_CONTRACT: dict[str, float] = {
    "offer_ttl": 3000.0,
    "offer_cycle": 1000.0,
    "offer_expiry_grace": 50.0,
    "subscribe_ack_timeout": 100.0,
    "method_timeout": 50.0,
    "event_first_delay": 20.0,
    "event_period": 100.0,
    "event_timeout": 450.0,
    "subscribe_delay": 2.0,
    "request_delay": 3.0,
    "recovery_delay": 25.0,
    "tx_delay_min": 1.0,
    "tx_delay_max": 2.0,
    "reboot_at": 700.0,
    "reboot_offer_delay": 10.0,
}


def _add(
    checks: list[dict[str, Any]],
    cid: str,
    group: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool,
) -> None:
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _reasons(client: SdClient) -> list[str]:
    return [s.reason for s in client.signals]


# ── 코덱 검사 ────────────────────────────────────────────────────────────────
def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run.get("vectors", {})
    offer = offer_entry(num_options=1)
    payload = P.SdPayload(entries=(offer,), options=(SdOption(),)).encode()
    find_kinds = (
        vec.get("header_len"),
        vec.get("sd_entry_len"),
        vec.get("option_len"),
    )
    _add(
        checks,
        "codec_lengths",
        "codec",
        "헤더 16 · SD 엔트리 16 · IPv4 엔드포인트 옵션 12바이트",
        "16/16/12",
        "/".join(str(x) for x in find_kinds),
        find_kinds == (16, 16, 12),
    )
    _add(
        checks,
        "request_hex_vector",
        "codec",
        "REQUEST 헤더 벡터 (service 0x1234 · method 0x0001 · client 0x0010 · "
        "session 1 · length 12)",
        REQUEST_HEX,
        vec.get("request_hex"),
        vec.get("request_hex") == REQUEST_HEX,
    )
    _add(
        checks,
        "response_hex_vector",
        "codec",
        "RESPONSE 헤더 벡터 (type 0x80 · return 0x00)",
        RESPONSE_HEX,
        vec.get("response_hex"),
        vec.get("response_hex") == RESPONSE_HEX,
    )
    _add(
        checks,
        "offer_entry_hex_vector",
        "codec",
        "OfferService 엔트리 16바이트 벡터 (num_options 1 · TTL 3 · minor 0)",
        OFFER_ENTRY_HEX,
        vec.get("offer_entry_hex"),
        vec.get("offer_entry_hex") == OFFER_ENTRY_HEX,
    )
    _add(
        checks,
        "subscribe_entry_hex_vector",
        "codec",
        "SubscribeEventgroup 엔트리 벡터 (TTL 5 · counter 3 · eventgroup "
        "0x1001) — 문서 예제와 같은 바이트",
        SUBSCRIBE_ENTRY_HEX,
        vec.get("subscribe_entry_hex"),
        vec.get("subscribe_entry_hex") == SUBSCRIBE_ENTRY_HEX,
    )
    _add(
        checks,
        "ack_entry_hex_vector",
        "codec",
        "SubscribeEventgroupAck 엔트리 벡터 (I-flag 1 · counter 1 · TTL 3)",
        ACK_ENTRY_HEX,
        vec.get("ack_entry_hex"),
        vec.get("ack_entry_hex") == ACK_ENTRY_HEX,
    )
    _add(
        checks,
        "endpoint_option_hex_vector",
        "codec",
        "IPv4 엔드포인트 옵션 벡터 (Length 0x0009 · Type 0x04 · "
        "192.168.1.100 · UDP 30490)",
        ENDPOINT_OPTION_HEX,
        vec.get("endpoint_option_hex"),
        vec.get("endpoint_option_hex") == ENDPOINT_OPTION_HEX,
    )
    _add(
        checks,
        "offer_datagram_hex_vector",
        "codec",
        "OfferService SD 데이터그램 전체 벡터 (56바이트 · SOME/IP length 48)",
        OFFER_DATAGRAM_HEX,
        vec.get("offer_datagram_hex"),
        vec.get("offer_datagram_hex") == OFFER_DATAGRAM_HEX
        and vec.get("offer_datagram_len") == 56
        and vec.get("offer_datagram_length_field") == 48,
    )
    _add(
        checks,
        "reboot_flag_vector",
        "codec",
        "재부팅+유니캐스트 플래그 바이트 0xC0 (SD flags)",
        "C0",
        vec.get("reboot_flag_hex"),
        vec.get("reboot_flag_hex") == "C0",
    )
    _add(
        checks,
        "sd_payload_layout",
        "codec",
        "SD 페이로드 40바이트 = 플래그 4 + 엔트리 16 + 옵션 12 + 길이 필드 8",
        "40",
        str(len(payload)),
        len(payload) == 40,
    )
    _add(
        checks,
        "find_datagram_len",
        "codec",
        "FindService SD 데이터그램 44바이트 (옵션 없음)",
        "44",
        str(vec.get("find_datagram_len")),
        vec.get("find_datagram_len") == 44,
    )
    _add(
        checks,
        "subscribe_datagram_len",
        "codec",
        "SubscribeEventgroup SD 데이터그램 56바이트 (엔드포인트 옵션 포함)",
        "56",
        str(vec.get("subscribe_datagram_len")),
        vec.get("subscribe_datagram_len") == 56,
    )
    roundtrips = (
        vec.get("roundtrip_message"),
        vec.get("roundtrip_response"),
        vec.get("roundtrip_entry_offer"),
        vec.get("roundtrip_entry_subscribe"),
        vec.get("roundtrip_entry_ack"),
        vec.get("roundtrip_option"),
    )
    _add(
        checks,
        "roundtrip_all",
        "codec",
        "메시지 2종 · 엔트리 3종 · 옵션 왕복(encode→decode) 일치",
        "6/6",
        f"{sum(1 for x in roundtrips if x)}/6",
        all(roundtrips),
    )
    _add(
        checks,
        "decode_offer_endpoint",
        "codec",
        "Offer SD 디코드 — 엔트리 1 · 옵션 1 · 엔드포인트 192.168.0.10:30501",
        "1/1/192.168.0.10/30501",
        f"{vec.get('decoded_offer_entries')}/{vec.get('decoded_offer_options')}"
        f"/{vec.get('decoded_offer_ip')}/{vec.get('decoded_offer_port')}",
        vec.get("decoded_offer_entries") == 1
        and vec.get("decoded_offer_options") == 1
        and vec.get("decoded_offer_ip") == SERVER_IP
        and vec.get("decoded_offer_port") == SERVER_PORT,
    )
    _add(
        checks,
        "decoded_endpoint_protocol",
        "codec",
        "디코드한 옵션의 L4 프로토콜 UDP(0x11)",
        "0x11",
        f"0x{vec.get('endpoint_option_hex', '')[18:20]}",
        vec.get("endpoint_option_hex", "")[18:20] == "11",
    )
    _add(
        checks,
        "length_mismatch_reason",
        "codec",
        "Length 필드 +4 → decode_someip 가 length_field_mismatch 로 거부",
        "length_field_mismatch",
        vec.get("length_mismatch_reason"),
        vec.get("length_mismatch_reason") == "length_field_mismatch",
    )
    _add(
        checks,
        "truncated_reason",
        "codec",
        "15바이트 데이터그램 → truncated 로 거부",
        "truncated",
        vec.get("truncated_reason"),
        vec.get("truncated_reason") == "truncated",
    )
    _add(
        checks,
        "bad_sd_option_reason",
        "codec",
        "옵션 Length 0x000A(경계 초과) → sd_length_mismatch",
        "sd_length_mismatch",
        vec.get("bad_sd_reason"),
        vec.get("bad_sd_reason") == "sd_length_mismatch",
    )
    _add(
        checks,
        "bad_entry_type_reason",
        "codec",
        "알 수 없는 엔트리 타입 0x09 → sd_unknown_entry_type",
        "sd_unknown_entry_type",
        vec.get("bad_entry_reason"),
        vec.get("bad_entry_reason") == "sd_unknown_entry_type",
    )
    _add(
        checks,
        "return_code_table",
        "codec",
        "반환 코드 11종(E_OK 0x00~E_WRONG_MESSAGE_TYPE 0x0A) · 0x7F 미정의",
        "11종 · 0x7F 미정의",
        f"{vec.get('valid_return_code_count')}종 · "
        f"0x7F={vec.get('unknown_return_code')}",
        vec.get("valid_return_code_count") == 11
        and vec.get("unknown_return_code") is False
        and int(ReturnCode.E_OK) == 0
        and int(ReturnCode.E_WRONG_MESSAGE_TYPE) == 0x0A,
    )
    _add(
        checks,
        "ttl_24bit_max",
        "codec",
        "TTL 24비트 최대 0xFFFFFF (오프셋 9~11 빅엔디언)",
        "FFFFFF",
        vec.get("ttl_max_hex"),
        vec.get("ttl_max_hex") == "FFFFFF",
    )
    _add(
        checks,
        "counter_nibble_mask",
        "codec",
        "counter 0x1F → 하위 4비트 0x0F + I-flag 0x80 = 0x8F",
        "8F",
        vec.get("counter_mask_hex"),
        vec.get("counter_mask_hex") == "8F",
    )


# ── 프로토콜 상태기 검사 (시뮬레이션과 별도로 직접 구동) ────────────────────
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


def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    # 1. 정상 흐름 — 신호 0 · 구독 · 요청/응답 · 통지
    c = _subscribed()
    req1 = c.begin_request(6.0, b"Q1")
    c.on_datagram(8.0, _resp_dg(req1.session_id))
    req2 = c.begin_request(9.0, b"Q2")
    c.on_datagram(11.0, _resp_dg(req2.session_id))
    for i in range(1, 4):
        c.on_datagram(20.0 + i * 10, _notif_dg(session=i, seq=i))
    ok = (
        _reasons(c) == []
        and c.sub_state is SubState.SUBSCRIBED
        and c.service_available
        and c.offer_endpoint == (SERVER_IP, SERVER_PORT)
        and c.response_ok_count == 2
        and c.events_ok == 3
        and req1.session_id == 1
        and req2.session_id == 2
        and c.last_response_latency_ms == 2.0
    )
    _add(
        checks,
        "proto_clean_flow",
        "protocol",
        "Offer→Subscribe→Ack→Request 2회/Response→Notification 3회 — "
        "신호 0 · 응답 2 · 통지 3 · 엔드포인트 등록",
        "신호 0 · 응답 2 · 통지 3",
        f"신호 {len(_reasons(c))} · 응답 {c.response_ok_count} · "
        f"통지 {c.events_ok}",
        ok,
    )

    # 2. StopOffer(TTL 0) — 정상 철수, 신호 없음
    c2 = _subscribed()
    stop = build_sd_datagram(
        [offer_entry(ttl=0, num_options=1)],
        [SdOption(ip=SERVER_IP, port=SERVER_PORT)],
        session_id=3,
    )
    c2.on_datagram(6.0, stop)
    ok = (
        _reasons(c2) == []
        and not c2.service_available
        and c2.sub_state is SubState.LOST
    )
    _add(
        checks,
        "proto_stop_offer_clean",
        "protocol",
        "Offer TTL=0(StopOffer) — 신호 없이 서비스 내림·구독 LOST",
        "신호 0 · down/LOST",
        f"신호 {len(_reasons(c2))} · "
        f"{'up' if c2.service_available else 'down'}/{c2.sub_state.value}",
        ok,
    )

    # 3. Offer TTL 만료 — 유예 50 ms
    c3 = SdClient()
    c3.on_datagram(0.0, _offer_dg(ttl=3))
    c3.tick(3049.9)
    before = _reasons(c3)
    c3.tick(3050.1)
    ok = (
        before == []
        and _reasons(c3) == ["offer_ttl_expired"]
        and not c3.service_available
    )
    _add(
        checks,
        "proto_offer_expiry_boundary",
        "protocol",
        "Offer TTL 3,000 ms + 유예 50 ms — 3,049.9 무신호 · 3,050.1 만료",
        "[] → [offer_ttl_expired]",
        f"{before} → {_reasons(c3)}",
        ok,
    )

    # 4. SubscribeAck 타임아웃 경계
    c4 = SdClient()
    c4.on_datagram(0.0, _offer_dg())
    c4.begin_subscribe(100.0)
    c4.tick(199.99)
    before = _reasons(c4)
    c4.tick(200.01)
    ok = (
        before == []
        and _reasons(c4) == ["subscribe_ack_timeout"]
        and c4.sub_state is SubState.NONE
    )
    _add(
        checks,
        "proto_subscribe_ack_timeout",
        "protocol",
        "구독 Ack 100 ms 경계 — 199.99 무신호 · 200.01 타임아웃 · NONE",
        "[] → [subscribe_ack_timeout] · NONE",
        f"{before} → {_reasons(c4)} · {c4.sub_state.value}",
        ok,
    )

    # 5. NACK(TTL 0) 거부
    c5 = SdClient()
    c5.on_datagram(0.0, _offer_dg())
    c5.begin_subscribe(2.0)
    c5.on_datagram(5.0, _ack_dg(ttl=0))
    ok = (
        _reasons(c5) == ["subscribe_nack_rejected"]
        and c5.sub_state is SubState.REJECTED
    )
    _add(
        checks,
        "proto_subscribe_nack",
        "protocol",
        "SubscribeAck TTL=0 → subscribe_nack_rejected · REJECTED",
        "[subscribe_nack_rejected] · REJECTED",
        f"{_reasons(c5)} · {c5.sub_state.value}",
        ok,
    )

    # 6. 메서드 응답 타임아웃 경계
    c6 = _subscribed()
    c6.begin_request(10.0, b"Q")
    c6.tick(59.99)
    before = _reasons(c6)
    c6.tick(60.01)
    ok = (
        before == []
        and _reasons(c6) == ["method_response_timeout"]
        and c6.pending_session is None
    )
    _add(
        checks,
        "proto_method_timeout_boundary",
        "protocol",
        "메서드 응답 50 ms 경계 — 59.99 무신호 · 60.01 타임아웃 · 대기 해제",
        "[] → [method_response_timeout]",
        f"{before} → {_reasons(c6)}",
        ok,
    )

    # 7~13. 응답 결함 7종
    response_faults: tuple[tuple[str, str, bytes], ...] = (
        (
            "proto_protocol_version",
            "protocol_version_mismatch",
            _resp_dg(1, protocol_version=2),
        ),
        (
            "proto_interface_version",
            "interface_version_mismatch",
            _resp_dg(1, interface_version=2),
        ),
        (
            "proto_invalid_return_code",
            "invalid_return_code",
            _resp_dg(1, return_code=0x7F),
        ),
        (
            "proto_client_id_spoof",
            "client_id_spoof",
            _resp_dg(1, client_id=0x0099),
        ),
        (
            "proto_session_jump",
            "session_id_mismatch",
            _resp_dg(4),
        ),
        (
            "proto_wrong_message_type",
            "wrong_message_type",
            _resp_dg(1, message_type=MessageType.REQUEST),
        ),
        (
            "proto_length_mismatch",
            "length_field_mismatch",
            corrupt_length_field(_resp_dg(1), 4),
        ),
    )
    for cid, expected, data in response_faults:
        c_x = _subscribed()
        c_x.begin_request(10.0, b"Q")
        c_x.on_datagram(12.0, data)
        ok = (
            _reasons(c_x) == [expected]
            and c_x.pending_session is None
            and c_x.response_ok_count == 0
        )
        _add(
            checks,
            cid,
            "protocol",
            f"응답 결함 → {expected} · 응답 미수락 · 대기 해제",
            f"[{expected}]",
            str(_reasons(c_x)),
            ok,
        )

    # 14. E_NOT_OK RESPONSE 는 유효한 반환 코드지만 RESPONSE 에는 오류
    c7 = _subscribed()
    c7.begin_request(10.0, b"Q")
    c7.on_datagram(
        12.0, _resp_dg(1, return_code=ReturnCode.E_NOT_OK)
    )
    ok = (
        _reasons(c7) == ["invalid_return_code"]
        and c7.response_ok_count == 0
    )
    _add(
        checks,
        "proto_response_not_ok",
        "protocol",
        "RESPONSE 에 E_NOT_OK(0x01) → invalid_return_code",
        "[invalid_return_code]",
        str(_reasons(c7)),
        ok,
    )

    # 15. ERROR + E_NOT_OK 는 정상 오류 응답으로 수락, ERROR + E_OK 는 결함
    c8 = _subscribed()
    c8.begin_request(10.0, b"Q")
    c8.on_datagram(
        12.0,
        _resp_dg(
            1, message_type=MessageType.ERROR, return_code=ReturnCode.E_NOT_OK
        ),
    )
    accepted = c8.response_ok_count == 1 and _reasons(c8) == []
    c9 = _subscribed()
    c9.begin_request(10.0, b"Q")
    c9.on_datagram(
        12.0,
        _resp_dg(1, message_type=MessageType.ERROR, return_code=ReturnCode.E_OK),
    )
    rejected = _reasons(c9) == ["invalid_return_code"]
    _add(
        checks,
        "proto_error_message_semantics",
        "protocol",
        "ERROR+E_NOT_OK 수락 · ERROR+E_OK 는 invalid_return_code",
        "수락 · 거부",
        f"{'수락' if accepted else '거부'} · "
        f"{'거부' if rejected else '수락'}",
        accepted and rejected,
    )

    # 16. 세션 중복 — 두 번째 요청 자리에 1번 세션 응답
    c10 = _subscribed()
    m1 = c10.begin_request(10.0, b"Q1")
    c10.on_datagram(12.0, _resp_dg(m1.session_id))
    c10.begin_request(13.0, b"Q2")
    c10.on_datagram(15.0, _resp_dg(1))
    ok = (
        _reasons(c10) == ["session_id_duplicate"]
        and c10.response_ok_count == 1
        and c10.pending_session is None
    )
    _add(
        checks,
        "proto_session_duplicate",
        "protocol",
        "둘째 요청 대기 중 1번 세션 응답 → session_id_duplicate · 대기 해제",
        "[session_id_duplicate] · 응답 1",
        f"{_reasons(c10)} · 응답 {c10.response_ok_count}",
        ok,
    )

    # 17. 이벤트 점프 — 세션·seq 3→6
    c11 = _subscribed()
    for i in range(1, 4):
        c11.on_datagram(20.0 + i * 10, _notif_dg(session=i, seq=i))
    before = _reasons(c11)
    c11.on_datagram(60.0, _notif_dg(session=6, seq=6))
    ok = (
        before == []
        and _reasons(c11) == ["event_sequence_gap"]
        and c11.events_ok == 4
        and c11.last_event_session == 6
    )
    _add(
        checks,
        "proto_event_gap",
        "protocol",
        "통지 세션 3→6 점프 → event_sequence_gap · 새 기준으로 재동기",
        "[] → [event_sequence_gap] · 통지 4",
        f"{before} → {_reasons(c11)} · 통지 {c11.events_ok}",
        ok,
    )

    # 18. 이벤트 타임아웃 — 450 ms 경계와 재동기
    c12 = _subscribed()
    c12.on_datagram(30.0, _notif_dg(session=1, seq=1))
    c12.tick(479.99)
    before = _reasons(c12)
    c12.tick(480.01)
    after_timeout = _reasons(c12)
    c12.on_datagram(630.0, _notif_dg(session=7, seq=7))
    ok = (
        before == []
        and after_timeout == ["event_timeout"]
        and _reasons(c12) == ["event_timeout"]
        and c12.events_ok == 2
        and c12.event_timeout_flagged is False
    )
    _add(
        checks,
        "proto_event_timeout_boundary",
        "protocol",
        "통지 450 ms 경계 — 479.99 무신호 · 480.01 타임아웃 · 다음 통지 재동기",
        "[] → [event_timeout] · 통지 2",
        f"{before} → {after_timeout} · 통지 {c12.events_ok}",
        ok,
    )

    # 19. 통지 seq 되돌아감 → session_id_duplicate
    c13 = _subscribed()
    c13.on_datagram(30.0, _notif_dg(session=1, seq=1))
    c13.on_datagram(40.0, _notif_dg(session=2, seq=2))
    c13.on_datagram(50.0, _notif_dg(session=3, seq=2))
    ok = _reasons(c13) == ["session_id_duplicate"] and c13.events_ok == 2
    _add(
        checks,
        "proto_event_seq_back",
        "protocol",
        "통지 seq 2→2 되돌아감 → session_id_duplicate · 미수락",
        "[session_id_duplicate] · 통지 2",
        f"{_reasons(c13)} · 통지 {c13.events_ok}",
        ok,
    )

    # 20. 통지 세션 되돌아감(재부팅 플래그 없음) → reboot_flag_reset_missed
    c14 = _subscribed()
    for i in range(1, 4):
        c14.on_datagram(20.0 + i * 10, _notif_dg(session=i, seq=i))
    c14.on_datagram(60.0, _notif_dg(session=1, seq=4))
    ok = (
        _reasons(c14) == ["reboot_flag_reset_missed"]
        and c14.sub_state is SubState.LOST
        and c14.events_ok == 3
    )
    _add(
        checks,
        "proto_event_session_regression",
        "protocol",
        "통지 세션 3→1 되돌아감 → reboot_flag_reset_missed · 구독 LOST",
        "[reboot_flag_reset_missed] · LOST",
        f"{_reasons(c14)} · {c14.sub_state.value}",
        ok,
    )

    # 21. 재부팅 플래그(정상) — 조용히 초기화 후 재구독
    c15 = _subscribed()
    c15.begin_request(6.0, b"Q")
    c15.on_datagram(8.0, _resp_dg(1))
    c15.on_datagram(20.0, _offer_dg(session=1, reboot=True))
    silent = (
        _reasons(c15) == []
        and c15.reboot_seen_count == 1
        and c15.sub_state is SubState.LOST
        and c15.service_available
    )
    c15.begin_subscribe(22.0)
    c15.on_datagram(25.0, _ack_dg(session=2))
    ok = silent and c15.sub_state is SubState.SUBSCRIBED
    _add(
        checks,
        "proto_reboot_flag_clean",
        "protocol",
        "재부팅 플래그 Offer — 신호 0 · 재부팅 1회 인지 · LOST → 재구독 OK",
        "신호 0 · 재부팅 1 · SUBSCRIBED",
        f"신호 {len(_reasons(c15))} · 재부팅 {c15.reboot_seen_count} · "
        f"{c15.sub_state.value}",
        ok,
    )

    # 22. 재부팅 플래그 누락 — SD 세션 2 → 2 되돌아감
    c16 = _subscribed()
    c16.on_datagram(20.0, _offer_dg(session=2, reboot=False))
    ok = (
        _reasons(c16) == ["reboot_flag_reset_missed"]
        and c16.service_available
        and c16.sub_state is SubState.LOST
    )
    _add(
        checks,
        "proto_sd_session_regression",
        "protocol",
        "SD 세션 2→2(플래그 없음) → reboot_flag_reset_missed · LOST",
        "[reboot_flag_reset_missed] · LOST",
        f"{_reasons(c16)} · {c16.sub_state.value}",
        ok,
    )

    # 23. SD 옵션 Length 초과 → sd_length_mismatch · 서비스 미등록
    c17 = SdClient()
    c17.on_datagram(0.0, _offer_dg(corrupt_option=True))
    ok = (
        _reasons(c17) == ["sd_length_mismatch"]
        and not c17.service_available
    )
    _add(
        checks,
        "proto_sd_option_overrun",
        "protocol",
        "SD 옵션 Length 0x000A → sd_length_mismatch · 서비스 미등록",
        "[sd_length_mismatch] · down",
        f"{_reasons(c17)} · "
        f"{'up' if c17.service_available else 'down'}",
        ok,
    )

    # 24. SD Protocol Version 0x02 → protocol_version_mismatch
    c18 = SdClient()
    bad_sd_pv = build_sd_datagram(
        [offer_entry(num_options=1)],
        [SdOption()],
        session_id=1,
        protocol_version=0x02,
    )
    c18.on_datagram(0.0, bad_sd_pv)
    ok = (
        _reasons(c18) == ["protocol_version_mismatch"]
        and not c18.service_available
    )
    _add(
        checks,
        "proto_sd_protocol_version",
        "protocol",
        "SD 헤더 Protocol Version 0x02 → protocol_version_mismatch",
        "[protocol_version_mismatch]",
        str(_reasons(c18)),
        ok,
    )

    # 25. 구독 전 통지는 무시
    c19 = SdClient()
    c19.on_datagram(0.0, _notif_dg(session=1, seq=1))
    ok = _reasons(c19) == [] and c19.events_ok == 0
    _add(
        checks,
        "proto_notification_while_unsubscribed",
        "protocol",
        "구독 전 도착한 통지 — 무시(신호 0 · 통지 0)",
        "신호 0 · 통지 0",
        f"신호 {len(_reasons(c19))} · 통지 {c19.events_ok}",
        ok,
    )

    # 26~29. 통지 결함 4종
    notif_faults: tuple[tuple[str, str, bytes], ...] = (
        (
            "proto_notify_client_id",
            "client_id_spoof",
            _notif_dg(1, 1, client_id=0x0011),
        ),
        (
            "proto_notify_return_code",
            "invalid_return_code",
            _notif_dg(1, 1, return_code=0x01),
        ),
        (
            "proto_notify_interface_version",
            "interface_version_mismatch",
            _notif_dg(1, 1, interface_version=2),
        ),
        (
            "proto_notify_protocol_version",
            "protocol_version_mismatch",
            _notif_dg(1, 1, protocol_version=2),
        ),
    )
    for cid, expected, data in notif_faults:
        c_n = _subscribed()
        c_n.on_datagram(30.0, data)
        ok = _reasons(c_n) == [expected] and c_n.events_ok == 0
        _add(
            checks,
            cid,
            "protocol",
            f"통지 결함 → {expected} · 미수락",
            f"[{expected}] · 통지 0",
            f"{_reasons(c_n)} · 통지 {c_n.events_ok}",
            ok,
        )

    # 30. 다른 인스턴스·이벤트그룹 Ack 는 무시
    c20 = SdClient()
    c20.on_datagram(0.0, _offer_dg())
    c20.begin_subscribe(2.0)
    c20.on_datagram(5.0, _ack_dg(eventgroup=0x2002))
    ok = _reasons(c20) == [] and c20.sub_state is SubState.PENDING
    _add(
        checks,
        "proto_ack_other_eventgroup_ignored",
        "protocol",
        "다른 이벤트그룹(0x2002) Ack — 무시하고 PENDING 유지",
        "신호 0 · PENDING",
        f"신호 {len(_reasons(c20))} · {c20.sub_state.value}",
        ok,
    )


# ── 정상 시퀀스·시나리오·계약 검사 ──────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run.get("normal", {})
    suites = normal.get("suites", {})
    _add(
        checks,
        "normal_trials_600",
        "normal",
        "정상 시퀀스 3갈래 × 200회 = 600회",
        "600 · 3갈래",
        f"{normal.get('trials')} · {len(suites)}갈래",
        normal.get("trials") == 600
        and list(suites) == list(M.NORMAL_SUITES)
        and normal.get("suite_order") == list(M.NORMAL_SUITES),
    )
    rate = normal.get("false_positive_rate_pct")
    bound = normal.get("wilson95_upper_pct")
    _add(
        checks,
        "normal_zero_false_alarm",
        "normal",
        "정상 600회 오탐 0 (0.0 % · Wilson 95 % 상한 0.6362 %)",
        "0/600 · 0.0 % · 0.6362 %",
        f"{normal.get('false_alarms')}/{normal.get('trials')} · "
        f"{rate} % · {bound} %",
        normal.get("false_alarms") == 0
        and rate == 0.0
        and bound == 0.6362,
    )
    find = suites.get("normal_find_subscribe_flow", {})
    ok = (
        find.get("false_alarms") == 0
        and find.get("final_states") == {"up/SUBSCRIBED": 200}
        and find.get("requests_ok", {}).get("min") == 2
        and find.get("events_ok", {}).get("median") == 9.0
        and find.get("subscribes", {}).get("median") == 1.0
        and find.get("offers_accepted", {}).get("median") == 1.0
    )
    _add(
        checks,
        "normal_find_flow_contract",
        "normal",
        "Find→Offer→Subscribe→Ack→요청 2회→통지 9회 — 200/200 오탐 0",
        "응답 2 · 통지 9 · 구독 1 · Offer 1",
        f"응답 {find.get('requests_ok', {}).get('min')} · "
        f"통지 {find.get('events_ok', {}).get('median')} · "
        f"구독 {find.get('subscribes', {}).get('median')} · "
        f"Offer {find.get('offers_accepted', {}).get('median')}",
        ok,
    )
    periodic = suites.get("normal_periodic_offer_renewal", {})
    ok = (
        periodic.get("false_alarms") == 0
        and periodic.get("final_states") == {"up/SUBSCRIBED": 200}
        and periodic.get("offers_accepted", {}).get("min") == 2
        and periodic.get("events_ok", {}).get("median") == 12.0
        and periodic.get("subscribes", {}).get("median") == 1.0
    )
    _add(
        checks,
        "normal_periodic_renewal_contract",
        "normal",
        "주기 Offer 갱신(0 ms·1,000 ms) — Offer 2회 수락 · 통지 12회 · 200/200",
        "Offer 2 · 통지 12 · 구독 1",
        f"Offer {periodic.get('offers_accepted', {}).get('median')} · "
        f"통지 {periodic.get('events_ok', {}).get('median')} · "
        f"구독 {periodic.get('subscribes', {}).get('median')}",
        ok,
    )
    reboot = suites.get("normal_server_reboot_with_flag", {})
    ok = (
        reboot.get("false_alarms") == 0
        and reboot.get("final_states") == {"up/SUBSCRIBED": 200}
        and reboot.get("reboots_seen", {}).get("min") == 1
        and reboot.get("subscribes", {}).get("min") == 2
        and reboot.get("offers_accepted", {}).get("median") == 3.0
        and reboot.get("events_ok", {}).get("median") == 13.0
    )
    _add(
        checks,
        "normal_reboot_flag_contract",
        "normal",
        "재부팅 플래그 정상 수신 — 재부팅 1회 인지 · 재구독 2회째 · "
        "통지 13회 · 200/200",
        "재부팅 1 · 구독 2 · 통지 13 · Offer 3",
        f"재부팅 {reboot.get('reboots_seen', {}).get('min')} · "
        f"구독 {reboot.get('subscribes', {}).get('min')} · "
        f"통지 {reboot.get('events_ok', {}).get('median')} · "
        f"Offer {reboot.get('offers_accepted', {}).get('median')}",
        ok,
    )
    ev = normal.get("events_ok", {})
    _add(
        checks,
        "normal_events_stats",
        "normal",
        "정상 통지 수 매 시행 9~13개(중앙 12)",
        "중앙 12 · 9~13",
        f"중앙 {ev.get('median')} · {ev.get('min')}~{ev.get('max')}",
        ev.get("median") == 12.0 and ev.get("min") == 9
        and ev.get("max") == 13,
    )


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    scenarios = run.get("scenarios", {})
    cfg = run.get("config", {})
    trials = int(cfg.get("fault_trials", 0))
    for spec in M.SCENARIOS:
        key = spec.key
        scn = scenarios.get(key, {})
        is_detected = spec.detection == "detected"
        expected_det = trials if is_detected else 0
        _add(
            checks,
            f"{key}__detected",
            "scenario",
            f"[{key}] 탐지 {expected_det}/{trials}",
            expected_det,
            scn.get("detected"),
            scn.get("detected") == expected_det
            and scn.get("trials") == trials,
        )
        _add(
            checks,
            f"{key}__reasons",
            "scenario",
            f"[{key}] 검출 사유 분포 {EXPECTED_REASON_COUNTS[key]}",
            EXPECTED_REASON_COUNTS[key],
            scn.get("reason_counts"),
            scn.get("reason_counts") == EXPECTED_REASON_COUNTS[key],
        )
        _add(
            checks,
            f"{key}__signals",
            "scenario",
            f"[{key}] 결함 신호 = 검출 사유(여분 신호 0)",
            scn.get("reason_counts"),
            scn.get("signal_counts"),
            scn.get("signal_counts") == scn.get("reason_counts"),
        )
        if is_detected:
            lat = scn.get("latency_ms") or {}
            lo, hi = LATENCY_WINDOWS_MS[key]
            median = lat.get("median")
            _add(
                checks,
                f"{key}__latency",
                "scenario",
                f"[{key}] 지연 중앙 {median} ms ∈ [{lo}, {hi}]",
                f"[{lo}, {hi}]",
                median,
                isinstance(median, (int, float)) and lo <= median <= hi,
            )
        else:
            _add(
                checks,
                f"{key}__latency",
                "scenario",
                f"[{key}] 한계 시나리오 — 검출·지연 없음(None)",
                "None",
                scn.get("latency_ms"),
                scn.get("latency_ms") is None,
            )
        exp_rec = trials if spec.recovered_expected else 0
        _add(
            checks,
            f"{key}__recovered",
            "scenario",
            f"[{key}] 복구 {exp_rec}/{trials} (기대 {spec.recovered_expected})",
            exp_rec,
            scn.get("recovered"),
            scn.get("recovered") == exp_rec,
        )
        _add(
            checks,
            f"{key}__final_state",
            "scenario",
            f"[{key}] 최종 상태 up/SUBSCRIBED {trials}/{trials}",
            {"up/SUBSCRIBED": trials},
            scn.get("final_state_counts"),
            scn.get("final_state_counts") == {"up/SUBSCRIBED": trials},
        )
        _add(
            checks,
            f"{key}__control",
            "scenario",
            f"[{key}] 같은 시드 정상 대조 오탐 0/{trials} · 최종 up/SUBSCRIBED",
            f"0 · up/SUBSCRIBED {trials}",
            f"{scn.get('control_false_alarms')} · "
            f"{scn.get('control_final_states')}",
            scn.get("control_false_alarms") == 0
            and scn.get("control_final_states")
            == {"up/SUBSCRIBED": trials},
        )

    # 다중 사유 시나리오의 사유별 지연 창
    drop = scenarios.get("event_burst_drop", {})
    lbr = drop.get("latency_by_reason", {})
    gap_lat = (lbr.get("event_sequence_gap") or {}).get("median")
    to_lat = (lbr.get("event_timeout") or {}).get("median")
    _add(
        checks,
        "event_burst_drop__latency_by_reason",
        "scenario",
        "event_burst_drop 사유별 지연 — 점프(3개) ≈301.5 ms · "
        "타임아웃(4개 이상) ≈351.5 ms",
        "gap∈[301,302] · timeout∈[351,352.1]",
        f"gap={gap_lat} · timeout={to_lat}",
        isinstance(gap_lat, (int, float))
        and 301.0 <= gap_lat <= 302.0
        and isinstance(to_lat, (int, float))
        and 351.0 <= to_lat <= 352.1,
    )
    sess = scenarios.get("session_id_jump_or_dup", {})
    sbr = sess.get("latency_by_reason", {})
    dup_lat = (sbr.get("session_id_duplicate") or {}).get("median")
    jmp_lat = (sbr.get("session_id_mismatch") or {}).get("median")
    _add(
        checks,
        "session_id_split_latency",
        "scenario",
        "session_id_jump_or_dup 두 모드 모두 탐지 — 중복 102 · 점프 98 · "
        "지연 1~2.5 ms",
        "중복∈[1,2.5] · 점프∈[1,2.5]",
        f"중복={dup_lat} · 점프={jmp_lat}",
        isinstance(dup_lat, (int, float))
        and 1.0 <= dup_lat <= 2.5
        and isinstance(jmp_lat, (int, float))
        and 1.0 <= jmp_lat <= 2.5,
    )


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    cfg = run.get("config", {})
    totals = run.get("totals", {})
    order = run.get("scenario_order", [])
    detected_specs = [s for s in M.SCENARIOS if s.detection == "detected"]
    limitation_specs = [s for s in M.SCENARIOS if s.detection == "limitation"]
    _add(
        checks,
        "scenario_count",
        "contract",
        "결함 시나리오 15종 = 탐지 대상 14종 + 의도된 한계 1종",
        "15 · 14 · 1",
        f"{len(order)} · {len(detected_specs)} · {len(limitation_specs)}",
        len(order) == len(M.SCENARIOS) == 15
        and len(order) == len(set(order))
        and len(detected_specs) == 14
        and len(limitation_specs) == 1,
    )
    kinds = run.get("fault_kinds", [])
    _add(
        checks,
        "fault_kinds_count",
        "contract",
        "서로 다른 결함 종류 15종",
        "15",
        f"{run.get('fault_kind_count')} · {len(set(kinds))}",
        int(run.get("fault_kind_count", 0))
        == len(set(kinds))
        == 15,
    )
    _add(
        checks,
        "seed_contract",
        "contract",
        "고정 시드 20261229",
        "20261229",
        str(cfg.get("base_seed")),
        int(cfg.get("base_seed", 0)) == M.BASE_SEED == 20261229,
    )
    clock = cfg.get("clock_ms", {})
    clock_hits = sum(
        1 for k, v in CLOCK_CONTRACT.items() if clock.get(k) == v
    )
    _add(
        checks,
        "clock_contract",
        "contract",
        "가상 시계 상수 15종 — Offer TTL 3,000 · 주기 1,000 · 유예 50 · "
        "Ack 100 · 메서드 50 · 통지 100 · 이벤트 타임아웃 450 · "
        "전달 지연 1~2 · 재부팅 700 ms",
        "15/15 일치",
        f"{clock_hits}/15",
        clock == CLOCK_CONTRACT,
    )
    structure = (
        cfg.get("service_id"),
        cfg.get("instance_id"),
        cfg.get("major_version"),
        cfg.get("minor_version"),
        cfg.get("eventgroup_id"),
        cfg.get("method_id"),
        cfg.get("event_id"),
        cfg.get("client_id"),
        cfg.get("server_endpoint"),
        cfg.get("client_endpoint"),
        cfg.get("sd_port"),
        cfg.get("header_len"),
        cfg.get("sd_entry_len"),
        cfg.get("offer_ttl_s"),
        cfg.get("subscribe_ttl_s"),
    )
    _add(
        checks,
        "structure_contract",
        "contract",
        "구조 계약 — 서비스 0x1234/인스턴스 1/이벤트그룹 0x1001 · "
        "메서드 1·이벤트 0x8001 · 클라이언트 0x0010 · "
        "192.168.0.10:30501/192.168.0.20:30502 · SD 30490 · TTL 3초",
        "0x1234/1/1/0/0x1001/1/0x8001/0x10/…:30501/…:30502/30490/16/16/3/3",
        "/".join(str(x) for x in structure[:13]),
        structure
        == (
            SERVICE_ID,
            INSTANCE_ID,
            MAJOR_VERSION,
            0,
            EVENTGROUP_ID,
            METHOD_GET,
            EVENT_ID,
            CLIENT_ID,
            f"{SERVER_IP}:{SERVER_PORT}",
            f"{CLIENT_IP}:{CLIENT_PORT}",
            P.SD_PORT,
            16,
            16,
            3,
            3,
        )
        and P.SD_PORT == 30490
        and CLIENT_PORT == 30502,
    )
    signals = [row["reason"] for row in run.get("signal_catalog", [])]
    expected_reasons = sorted(
        set(P.FAULT_REASONS)
    )
    _add(
        checks,
        "signal_catalog_contract",
        "contract",
        "검출 사유 카탈로그 18종이 FAULT_REASONS 와 일치",
        "18종 일치",
        f"{len(signals)}종",
        len(signals) == 18 and sorted(signals) == expected_reasons,
    )
    used = {
        r
        for scn in run.get("scenarios", {}).values()
        for r in scn.get("reason_counts", {})
    }
    required = {
        r for spec in M.SCENARIOS for r in spec.expected_reasons
    }
    _add(
        checks,
        "expected_reason_coverage",
        "contract",
        "시나리오 기대 사유 16종이 실제 검출 사유와 일치·카탈로그 안에 있음",
        "16종 포함",
        f"기대 {len(required)}종 · 사용 {len(used)}종",
        required <= used <= set(signals) and len(required) == 16,
    )
    expected_totals = (
        15,
        3000,
        14,
        2800,
        2800,
        100.0,
        2800,
        100.0,
        1,
        ["source_endpoint_spoof_unseen"],
        200,
        0,
        3000,
        0,
        600,
        0,
    )
    actual_totals = (
        totals.get("fault_scenarios"),
        totals.get("fault_trials"),
        totals.get("detected_scenarios"),
        totals.get("target_trials"),
        totals.get("detected"),
        totals.get("detection_rate_pct"),
        totals.get("recovered"),
        totals.get("recovery_rate_pct"),
        totals.get("limitation_scenarios"),
        totals.get("limitation_keys"),
        totals.get("limitation_trials"),
        totals.get("limitation_detected"),
        totals.get("control_trials"),
        totals.get("control_false_alarms"),
        totals.get("normal_trials"),
        totals.get("normal_false_alarms"),
    )
    _add(
        checks,
        "totals_contract",
        "contract",
        "합계 — 탐지 2,800/2,800(100 %) · 복구 2,800/2,800(100 %) · "
        "한계 1종 0/200 · 대조 0/3,000 · 정상 0/600",
        "2800/2800 · 2800/2800 · 0/200 · 0/3000 · 0/600",
        f"{totals.get('detected')}/{totals.get('target_trials')} · "
        f"{totals.get('recovered')}/{totals.get('target_trials')} · "
        f"{totals.get('limitation_detected')}/"
        f"{totals.get('limitation_trials')} · "
        f"{totals.get('control_false_alarms')}/"
        f"{totals.get('control_trials')} · "
        f"{totals.get('normal_false_alarms')}/"
        f"{totals.get('normal_trials')}",
        actual_totals == expected_totals,
    )
    _add(
        checks,
        "trial_counts_contract",
        "contract",
        "시행 수 — 정상 200/갈래 · 결함 200/종",
        "200/200",
        f"{cfg.get('normal_trials')}/{cfg.get('fault_trials')}",
        int(cfg.get("normal_trials", 0)) == 200
        and int(cfg.get("fault_trials", 0)) == 200,
    )
    vec = run.get("vectors", {})
    rt_keys = (
        "roundtrip_message",
        "roundtrip_response",
        "roundtrip_entry_offer",
        "roundtrip_entry_subscribe",
        "roundtrip_entry_ack",
        "roundtrip_option",
    )
    rt_ok = sum(1 for k in rt_keys if vec.get(k))
    _add(
        checks,
        "vectors_recorded",
        "contract",
        "벡터 기록 — Offer 데이터그램 56바이트(length 48) · Find 44바이트 · "
        "옵션 12바이트 · 왕복 6/6",
        "56/48/44/12/6",
        f"{vec.get('offer_datagram_len')}/"
        f"{vec.get('offer_datagram_length_field')}/"
        f"{vec.get('find_datagram_len')}/{vec.get('option_len')}/{rt_ok}",
        vec.get("offer_datagram_len") == 56
        and vec.get("offer_datagram_length_field") == 48
        and vec.get("find_datagram_len") == 44
        and vec.get("option_len") == 12
        and rt_ok == 6,
    )


def _replay_check(checks: list[dict[str, Any]], base_seed: int) -> None:
    """같은 시드 두 번 → 같은 탐지·지연·최종 상태(결정론)."""
    same_all = True
    details: list[str] = []
    keys = ("event_burst_drop", "reboot_flag_reset_missed")
    for key in keys:
        index = [spec.key for spec in M.SCENARIOS].index(key)
        seed = M._trial_seed(base_seed, 100 + index * 2, 0)
        first = M.run_trial(key, seed, inject=True)
        second = M.run_trial(key, seed, inject=True)
        same = (
            first.detected == second.detected
            and first.reason == second.reason
            and first.latency_ms == second.latency_ms
            and first.final_state == second.final_state
            and first.signals == second.signals
            and first.events_ok == second.events_ok
        )
        same_all = same_all and same
        details.append(f"{key}:{'동일' if same else '다름'}")
    _add(
        checks,
        "deterministic_replay",
        "replay",
        "같은 시드 재실행 2종(이벤트 연속 유실·재부팅 플래그 누락) → "
        "같은 탐지·지연·복구",
        "동일",
        ", ".join(details),
        same_all,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    base_seed = int(run.get("config", {}).get("base_seed", M.BASE_SEED))
    _replay_check(checks, base_seed)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(
            check["group"], {"passed": 0, "total": 0}
        )
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #5 — 가상 SOME/IP & SOME/IP-SD 결함 주입 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 결함 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 최종 상태 | "
        "대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        final = "/".join(
            f"{k} {v}" for k, v in scn["final_state_counts"].items()
        )
        lines.append(
            f"| {key} | {scn['fault_kind']} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {final} "
            f"| {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 시퀀스 3갈래 × 200회: 오탐 {normal['false_alarms']}/"
        f"{normal['trials']} ({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 통지 중앙 "
        f"{normal['events_ok']['median']}개"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="차량 SW QA #5 SOME/IP 게이트")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument(
        "--from-json", type=Path, help="저장된 run.json 으로 재채점"
    )
    parser.add_argument(
        "--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS
    )
    parser.add_argument(
        "--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS
    )
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/someip_sd",
        "title": "차량 SW QA #5: 가상 SOME/IP & SOME/IP-SD 결함 주입 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
