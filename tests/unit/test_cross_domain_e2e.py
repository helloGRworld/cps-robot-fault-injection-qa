"""차량 SW QA #11 — 가상 크로스 도메인 파이프라인 결함 전파·복구 단위 테스트.

파이프라인 모델(CRC·CAN 프레임·SOME/IP 이벤트·UDS·DTC 저장소·게이트웨이·컨슈머 경계),
시뮬레이션(정상 3갈래·시나리오 12종 + 한계 1종·대조 오탐), 게이트(536검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.cross_domain_e2e import cross_sim as M
from experiments.vehicle_sw.cross_domain_e2e import gate_cross11 as G
from experiments.vehicle_sw.cross_domain_e2e import pipeline as P
from experiments.vehicle_sw.cross_domain_e2e.pipeline import (
    BASE_SEED,
    CAN_LATENCY_BUDGET_MS,
    CAN_PERIOD_MS,
    DTC_BY_CODE,
    DTC_CONFIRM_HOLD_MS,
    DTC_DEFS,
    E2E_DATA_ID,
    E2E_MAX_DELTA_COUNTER,
    E2E_TIMEOUT_MS,
    GW_QUEUE_CAPACITY,
    HEAL_VALID_FRAMES,
    Quality,
    SomeIpEvent,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 30초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _frame(
    seq: int = 0,
    raw: int = 6000,
    counter: int = 0,
    *,
    corrupt_can_crc: bool = False,
    corrupt_e2e_crc: bool = False,
) -> bytes:
    return P.encode_speed_frame(
        seq,
        raw,
        counter,
        corrupt_can_crc=corrupt_can_crc,
        corrupt_e2e_crc=corrupt_e2e_crc,
    )


def _event(
    *,
    can_seq: int = 1,
    counter: int = 1,
    gw_rx_time: int = 1000,
    speed_x100: int = 6000,
    quality: int = int(Quality.NORMAL),
    flags: int = 0,
    correlation_id: int | None = None,
) -> SomeIpEvent:
    return SomeIpEvent(
        client_id=0x0011,
        session_id=7,
        can_seq=can_seq,
        gateway_rx_time_ms=gw_rx_time,
        speed_x100=speed_x100,
        quality=quality,
        e2e_counter=counter,
        flags=flags,
        correlation_id=(
            P.make_correlation_id(can_seq, counter)
            if correlation_id is None
            else correlation_id
        ),
    )


# ── 상수 · 설정 ─────────────────────────────────────────────────────────────
def test_base_seed_is_next_after_flaky() -> None:
    assert BASE_SEED == 20261235


def test_threshold_order() -> None:
    assert 0 < CAN_LATENCY_BUDGET_MS < E2E_TIMEOUT_MS < P.SOMEIP_TIMEOUT_MS
    assert CAN_PERIOD_MS < CAN_LATENCY_BUDGET_MS
    assert E2E_MAX_DELTA_COUNTER == 2
    assert GW_QUEUE_CAPACITY == 8
    assert HEAL_VALID_FRAMES == 2
    assert DTC_CONFIRM_HOLD_MS == 50


def test_speed_limits_and_lsb() -> None:
    assert P.SPEED_RAW_LSB_KMH == 0.01
    assert P.SPEED_MIN_KMH == 0.0
    assert P.SPEED_MAX_KMH == 250.0
    assert E2E_DATA_ID == 0x0042


def test_quality_values() -> None:
    assert [int(q) for q in Quality] == [0, 1, 2, 3]
    assert P.QUALITY_LABELS[int(Quality.NORMAL)] == "NORMAL"
    assert P.QUALITY_LABELS[int(Quality.STALE)] == "STALE"


def test_normal_families_three() -> None:
    assert len(P.NORMAL_FAMILIES) == 3
    assert set(P.NORMAL_FAMILIES) == set(P.NORMAL_FAMILY_LABELS)


def test_someip_constants() -> None:
    assert P.SOMEIP_MESSAGE_ID == 0x12348001
    assert P.SOMEIP_HEADER_LEN == 16
    assert P.SOMEIP_EVENT_PAYLOAD_LEN == 16
    assert P.CAN_ID_SPEED == 0x180
    assert P.CAN_DLC == 8


# ── CRC ─────────────────────────────────────────────────────────────────────
def test_crc16_ccitt_false_check() -> None:
    assert P.crc16_ccitt_false(b"123456789") == 0x29B1
    assert P.crc16_ccitt_false(b"") == 0xFFFF


def test_crc8_sae_j1850_check() -> None:
    assert P.crc8_sae_j1850(b"123456789") == 0x4B
    assert P.crc8_sae_j1850(b"") == 0x00


def test_crc16_detects_single_bit_flip() -> None:
    data = bytearray(b"\x01\x02\x03\x04\x05\x06")
    base = P.crc16_ccitt_false(bytes(data))
    for bit in (0x01, 0x10, 0x80):
        flipped = bytearray(data)
        flipped[3] ^= bit
        assert P.crc16_ccitt_false(bytes(flipped)) != base


def test_crc8_detects_single_bit_flip() -> None:
    data = bytearray(bytes.fromhex("004212341770"))
    base = P.crc8_sae_j1850(bytes(data))
    for bit in (0x01, 0x20, 0x80):
        flipped = bytearray(data)
        flipped[0] ^= bit
        assert P.crc8_sae_j1850(bytes(flipped)) != base


def test_crc16_deterministic() -> None:
    assert P.crc16_ccitt_false(b"abc") == P.crc16_ccitt_false(b"abc")
    assert P.crc8_sae_j1850(b"abc") == P.crc8_sae_j1850(b"abc")


# ── CAN 프레임 코덱 ─────────────────────────────────────────────────────────
def test_e2e_input_layout() -> None:
    raw = P.e2e_input_bytes(0x1234, 6000, 5, True)
    assert raw == bytes.fromhex("0042" + "3412" + "7017" + "15")
    assert len(raw) == 7


def test_e2e_input_alive_bit_clear() -> None:
    raw = P.e2e_input_bytes(0, 0, 3, False)
    assert raw[-1] == 0x03


def test_encode_speed_frame_vector() -> None:
    assert _frame(0x1234, 6000, 5).hex().upper() == "3412701715EF2513"


def test_decode_speed_frame_fields() -> None:
    frame = P.decode_speed_frame(_frame(0x1234, 6000, 5))
    assert frame.seq == 0x1234
    assert frame.raw_speed == 6000
    assert frame.e2e_counter == 5
    assert frame.alive is True
    assert frame.can_crc_ok is True
    assert frame.e2e_crc_ok is True
    assert frame.speed_kmh == 60.0


def test_decode_speed_frame_corrupt_can_crc() -> None:
    frame = P.decode_speed_frame(_frame(0x1234, 6000, 5, corrupt_can_crc=True))
    assert frame.can_crc_ok is False
    assert frame.e2e_crc_ok is True


def test_decode_speed_frame_corrupt_e2e_crc() -> None:
    frame = P.decode_speed_frame(_frame(0x1234, 6000, 5, corrupt_e2e_crc=True))
    assert frame.can_crc_ok is True
    assert frame.e2e_crc_ok is False


def test_decode_speed_frame_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        P.decode_speed_frame(b"\x00" * 7)
    with pytest.raises(ValueError):
        P.decode_speed_frame(b"\x00" * 9)


def test_speed_frame_speed_property_rounding() -> None:
    frame = P.decode_speed_frame(_frame(0, 5050, 0))
    assert frame.speed_kmh == 50.5
    frame2 = P.decode_speed_frame(_frame(0, 25000, 0))
    assert frame2.speed_kmh == 250.0


def test_speed_frame_counter_wraps_nibble() -> None:
    frame = P.decode_speed_frame(_frame(0, 6000, 0x1F))
    assert frame.e2e_counter == 0x0F
    assert frame.alive is True


# ── SOME/IP 이벤트 코덱 ─────────────────────────────────────────────────────
def test_someip_encode_vector() -> None:
    ev = _event(
        can_seq=0x1234,
        counter=5,
        gw_rx_time=1000,
        speed_x100=6000,
        correlation_id=0x2345,
    )
    data = P.encode_someip_event(ev)
    assert (
        data.hex().upper()
        == "1234800100000018001100070101020000001234000003E81770000500002345"
    )
    assert len(data) == 32
    assert data[:16].hex().upper() == "12348001000000180011000701010200"
    assert data[16:].hex().upper() == "00001234000003E81770000500002345"


def test_someip_round_trip() -> None:
    ev = _event(can_seq=0x1234, counter=5, gw_rx_time=1000, speed_x100=6000)
    data = P.encode_someip_event(ev)
    dec = P.decode_someip_event(data)
    assert dec == ev
    assert dec.speed_kmh == 60.0


def test_someip_decode_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        P.decode_someip_event(b"\x00" * 31)


def test_someip_decode_wrong_message_id_raises() -> None:
    data = bytearray(P.encode_someip_event(_event()))
    data[0] = 0x99
    with pytest.raises(ValueError):
        P.decode_someip_event(bytes(data))


def test_someip_decode_wrong_message_type_raises() -> None:
    data = bytearray(P.encode_someip_event(_event()))
    data[14] = 0x01
    with pytest.raises(ValueError):
        P.decode_someip_event(bytes(data))


def test_someip_decode_wrong_length_field_raises() -> None:
    data = bytearray(P.encode_someip_event(_event()))
    data[7] = 0x10
    with pytest.raises(ValueError):
        P.decode_someip_event(bytes(data))


def test_correlation_id_encoding() -> None:
    assert P.make_correlation_id(0x1234, 5) == 0x2345
    assert P.make_correlation_id(0xFFFF, 0x0F) == 0xFFF0 | 0x0F


def test_correlation_id_ok() -> None:
    ev = _event(can_seq=0x1234, counter=5)
    assert P.correlation_id_ok(ev) is True
    bad = _event(can_seq=0x1234, counter=5, correlation_id=0x0000)
    assert P.correlation_id_ok(bad) is False


def test_someip_quality_labels() -> None:
    assert P.QUALITY_LABELS[int(Quality.DEGRADED)] == "DEGRADED"
    assert P.QUALITY_LABELS[int(Quality.SAFE)] == "SAFE"


# ── DTC · UDS ───────────────────────────────────────────────────────────────
def test_dtc_definitions_count_and_uniqueness() -> None:
    assert len(DTC_DEFS) == 13
    assert len({d.code for d in DTC_DEFS}) == 13
    assert len({d.key for d in DTC_DEFS}) == 13
    assert set(DTC_BY_CODE) == {d.code for d in DTC_DEFS}


def test_dtc_sources() -> None:
    gateway = [d for d in DTC_DEFS if d.source == "gateway"]
    consumer = [d for d in DTC_DEFS if d.source == "consumer"]
    assert len(gateway) == 7
    assert len(consumer) == 6
    assert all(d.code >> 16 == 0xC1 for d in gateway)
    assert all(d.code >> 16 == 0xC2 for d in consumer)


def test_dtc_hex_property() -> None:
    assert DTC_BY_CODE[0xC10001].hex == "C10001"
    assert DTC_BY_CODE[0xC20006].hex == "C20006"


def test_dtc_status_label_variants() -> None:
    assert (
        P.dtc_status_label(0x2F)
        == "testFailed|thisCycle|pending|confirmed|failedSinceClear"
    )
    assert P.dtc_status_label(0x08) == "confirmed"
    assert P.dtc_status_label(0x28) == "confirmed|failedSinceClear"
    assert P.dtc_status_label(0x00) == "none"
    assert P.dtc_status_label(0x80) == "warning"


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, 0x00),
        ({"test_failed": True}, 0x01),
        ({"this_cycle": True}, 0x02),
        ({"pending": True}, 0x04),
        ({"confirmed": True}, 0x08),
        ({"failed_since_clear": True}, 0x20),
        ({"warning": True}, 0x80),
        (
            {
                "test_failed": True,
                "this_cycle": True,
                "pending": True,
                "confirmed": True,
                "failed_since_clear": True,
            },
            0x2F,
        ),
    ],
)
def test_encode_dtc_status(kwargs: dict[str, bool], expected: int) -> None:
    assert P.encode_dtc_status(**kwargs) == expected


def test_uds_request_encoders() -> None:
    assert P.uds_read_dtc_request(0xFF) == bytes.fromhex("1902FF")
    assert P.uds_read_dtc_request() == bytes.fromhex("1902FF")
    assert P.uds_clear_dtc_request() == bytes.fromhex("14FFFFFF")
    assert P.uds_clear_dtc_request(0xFFFFFF) == bytes.fromhex("14FFFFFF")


def test_uds_read_response_vectors() -> None:
    assert P.uds_read_dtc_response([(0xC10001, 0x2F)]).hex().upper() == "5902FFC100012F"
    assert P.uds_read_dtc_response([(0xC10002, 0x08)]).hex().upper() == "5902FFC1000208"
    assert P.uds_read_dtc_response([]).hex().upper() == "5902FF"


def test_uds_clear_and_negative_vectors() -> None:
    assert P.uds_clear_positive().hex().upper() == "54"
    assert P.uds_negative(0x14, 0x22).hex().upper() == "7F1422"
    assert P.uds_negative(0x19, 0x31).hex().upper() == "7F1931"


def test_uds_parse_read_response_round_trip() -> None:
    entries = [(0xC10001, 0x2F), (0xC10002, 0x28)]
    resp = P.uds_read_dtc_response(entries)
    assert P.parse_uds_read_response(resp) == entries


def test_uds_parse_read_response_empty() -> None:
    assert P.parse_uds_read_response(bytes.fromhex("5902FF")) == []


def test_uds_parse_read_response_invalid_raises() -> None:
    with pytest.raises(ValueError):
        P.parse_uds_read_response(bytes.fromhex("5901FF"))
    with pytest.raises(ValueError):
        P.parse_uds_read_response(bytes.fromhex("5902FFC1"))


def test_uds_parse_negative() -> None:
    assert P.parse_uds_negative(bytes.fromhex("7F1422")) == (0x14, 0x22)
    assert P.parse_uds_negative(bytes.fromhex("54")) is None
    assert P.parse_uds_negative(bytes.fromhex("7F14")) is None


def test_build_dtc_summary() -> None:
    summary = P.build_dtc_summary([(0xC10001, 0x2F)])
    assert summary == [
        {
            "code": "C10001",
            "key": "can_signal_timeout",
            "status": 0x2F,
            "flags": "testFailed|thisCycle|pending|confirmed|failedSinceClear",
        }
    ]


# ── DTC 저장소 ──────────────────────────────────────────────────────────────
def test_dtc_store_raise_sets_active_bits() -> None:
    store = P.DtcStore("gateway")
    assert store.raise_fault(0xC10001, 100) is True
    assert store.entries[0xC10001].status == 0x27
    assert store.has_active() is True
    assert store.read(0xFF) == [(0xC10001, 0x27)]


def test_dtc_store_raise_twice_is_idempotent() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    assert store.raise_fault(0xC10001, 110) is False
    assert store.fault_onset_t[0xC10001] == 100


def test_dtc_store_confirm_boundary_49_50() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    store.tick(149)
    assert store.entries[0xC10001].status == 0x27
    store.tick(150)
    assert store.entries[0xC10001].status == 0x2F
    assert store.entries[0xC10001].confirmed_at_ms == 150


def test_dtc_store_heal_confirmed_keeps_confirmed() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    store.tick(150)
    store.heal_fault(0xC10001, 200)
    assert store.entries[0xC10001].status == 0x28
    assert store.has_active() is False


def test_dtc_store_heal_unconfirmed_keeps_pending() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10002, 100)
    store.tick(120)
    store.heal_fault(0xC10002, 120)
    assert store.entries[0xC10002].status == 0x24


def test_dtc_store_pending_aging() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10002, 100)
    store.tick(110)
    store.heal_fault(0xC10002, 110)
    store.tick(609)
    assert store.entries[0xC10002].status == 0x24
    store.tick(610)
    assert store.entries[0xC10002].status == 0x20
    assert store.entries[0xC10002].status & P.STATUS_PENDING == 0


def test_dtc_store_reboot_drops_transient() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10002, 100)
    store.tick(120)
    store.heal_fault(0xC10002, 120)
    kept = store.reboot(400)
    assert kept == []
    assert store.read(0xFF) == []


def test_dtc_store_reboot_keeps_confirmed_only() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10002, 100)
    store.tick(150)
    store.heal_fault(0xC10002, 200)
    kept = store.reboot(400)
    assert kept == [0xC10002]
    assert store.entries[0xC10002].status == 0x08


def test_dtc_store_reboot_recorded_in_events() -> None:
    store = P.DtcStore("gateway")
    store.reboot(400)
    assert store.events[-1]["kind"] == "reboot"


def test_dtc_store_clear_rejected_while_active() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    assert store.clear_all(120) is False
    assert store.read(0xFF) == [(0xC10001, 0x27)]


def test_dtc_store_clear_accepted_after_heal() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    store.tick(150)
    store.heal_fault(0xC10001, 200)
    assert store.clear_all(300) is True
    assert store.read(0xFF) == []
    assert store.has_active() is False


def test_dtc_store_read_mask_filters() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    store.tick(150)
    store.heal_fault(0xC10001, 200)
    assert store.read(0x08) == [(0xC10001, 0x28)]
    assert store.read(0x01) == []


def test_dtc_store_heal_unknown_is_noop() -> None:
    store = P.DtcStore("gateway")
    store.heal_fault(0xC10001, 100)
    assert store.entries == {}


def test_dtc_store_final_status_hex_keys() -> None:
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    assert store.final_status() == {"C10001": 0x27}


# ── 게이트웨이 ──────────────────────────────────────────────────────────────
def test_gateway_timeout_boundary_35_36() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(35)
    assert "can_signal_timeout" not in gw.active
    gw.step(36)
    assert "can_signal_timeout" in gw.active
    assert gw.reason_t["gateway:can_signal_timeout"] == 36
    assert gw.dtc.read(0xFF)[0][0] == 0xC10001


def test_gateway_timeout_heals_on_next_frame() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(40)
    assert gw.timeout_active is True
    gw.receive_can(100, _frame(1, 6000, 1))
    assert gw.timeout_active is False
    assert gw.healed_at == 100


def test_gateway_counter_delta2_tolerated() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 2))
    assert "e2e_protection_error" not in gw.active
    assert gw.last_counter == 2


def test_gateway_counter_stuck_raises_after_two() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 0))
    assert "e2e_protection_error" not in gw.active
    gw.receive_can(20, _frame(2, 6000, 0))
    assert "e2e_protection_error" in gw.active
    assert gw.reason_t["gateway:e2e_protection_error"] == 20
    assert gw.dtc.read(0xFF)[0][0] == 0xC10003


def test_gateway_counter_jump_gt_max_fails() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 3))
    assert gw.last_counter == 0
    assert gw.invalid_e2e == 1


def test_gateway_counter_wrap_ok() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 14))
    gw.receive_can(10, _frame(1, 6000, 15))
    gw.receive_can(20, _frame(2, 6000, 0))
    assert gw.active == {}
    assert gw.valid_frames == 3


def test_gateway_e2e_heals_after_two_valid() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 0))
    gw.receive_can(20, _frame(2, 6000, 0))
    assert gw.e2e_active is True
    gw.receive_can(30, _frame(3, 6000, 1))
    assert gw.e2e_active is True
    gw.receive_can(40, _frame(4, 6000, 2))
    assert gw.e2e_active is False
    assert gw.dtc.entries[0xC10003].status & P.STATUS_TEST_FAILED == 0


def test_gateway_crc_three_consecutive_raises() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    for i in range(3):
        gw.receive_can(i * 10, _frame(i, 6000, i, corrupt_can_crc=True))
    assert gw.crc_active is True
    assert gw.reason_t["gateway:can_crc_error"] == 20
    assert gw.valid_frames == 0
    assert gw.forwarded_from_corrupt == 0


def test_gateway_crc_two_errors_not_raised() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0, corrupt_can_crc=True))
    gw.receive_can(10, _frame(1, 6000, 1, corrupt_can_crc=True))
    assert gw.crc_active is False


def test_gateway_crc_heals_after_two_valid() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    for i in range(3):
        gw.receive_can(i * 10, _frame(i, 6000, i, corrupt_can_crc=True))
    gw.receive_can(40, _frame(4, 6000, 0))
    assert gw.crc_active is True
    gw.receive_can(50, _frame(5, 6000, 1))
    assert gw.crc_active is False


def test_gateway_latency_spike_on_slow_gap() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 1))
    gw.receive_can(38, _frame(2, 6000, 2))
    assert "can_latency_spike" in gw.active
    assert gw.reason_t["gateway:can_latency_spike"] == 38


def test_gateway_gap_20ms_is_within_budget() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(20, _frame(1, 6000, 1))
    assert "can_latency_spike" not in gw.active


def test_gateway_mapping_range_clamps_safe() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1, mapping_scale=0.1)
    gw.receive_can(0, _frame(0, 6000, 0))
    assert "gw_mapping_out_of_range" in gw.active
    event = list(gw.queue)[0].event
    assert event.quality == int(Quality.SAFE)
    assert event.speed_x100 == 0
    assert event.flags & P.EVENT_FLAG_RANGE_ERROR


def test_gateway_mapping_boundary_250_ok() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 25000, 0))
    assert "gw_mapping_out_of_range" not in gw.active


def test_gateway_mapping_25001_out_of_range() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 25001, 0))
    assert "gw_mapping_out_of_range" in gw.active


def test_gateway_queue_overflow_at_ninth() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1, queue_capacity=8)
    gw.tx_stall = True
    for i in range(8):
        gw.receive_can(i * 10, _frame(i, 6000, i))
    assert "gw_queue_overflow" not in gw.active
    gw.receive_can(80, _frame(8, 6000, 8))
    assert "gw_queue_overflow" in gw.active
    assert gw.overflow_events == 1
    assert gw.max_queue_depth == 8


def test_gateway_queue_drains_after_stall() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1, queue_capacity=8)
    delivered: list[int] = []
    gw.deliver = lambda t, ev, rx: delivered.append(t)
    gw.tx_stall = True
    for i in range(4):
        gw.receive_can(i * 10, _frame(i, 6000, i))
    gw.step(40)
    assert delivered == []
    gw.tx_stall = False
    gw.receive_can(40, _frame(4, 6000, 4))
    gw.step(41)
    assert len(delivered) == 5
    assert gw.max_latency_ms == 41


def test_gateway_heartbeat_stale_on_timeout() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(40)
    event = list(gw.queue)[0].event
    assert event.quality == int(Quality.STALE)
    assert event.flags & P.EVENT_FLAG_HEARTBEAT


def test_gateway_heartbeat_degraded_on_e2e_error() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 0))
    gw.receive_can(20, _frame(2, 6000, 0))
    gw.step(20)
    qualities = [item.event.quality for item in gw.queue]
    assert int(Quality.DEGRADED) in qualities


def test_gateway_valid_frame_publishes_normal() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    event = list(gw.queue)[0].event
    assert event.quality == int(Quality.NORMAL)
    assert event.speed_x100 == 6000
    assert event.can_seq == 0
    assert event.e2e_counter == 0


def test_gateway_session_id_increments() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.receive_can(10, _frame(1, 6000, 1))
    sessions = [item.event.session_id for item in gw.queue]
    assert sessions == [1, 2]


def test_gateway_uds_read_active_response() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(36)
    gw.step(86)
    resp = gw.uds_request(100, P.uds_read_dtc_request(0xFF))
    assert resp.hex().upper() == "5902FFC100012F"


def test_gateway_uds_read_empty_response() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    resp = gw.uds_request(100, P.uds_read_dtc_request(0xFF))
    assert resp.hex().upper() == "5902FF"


def test_gateway_uds_clear_rejected_while_active() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(36)
    resp = gw.uds_request(50, P.uds_clear_dtc_request())
    assert resp.hex().upper() == "7F1422"


def test_gateway_uds_clear_accepted_after_heal() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(36)
    gw.step(86)
    gw.receive_can(200, _frame(1, 6000, 1))
    resp = gw.uds_request(300, P.uds_clear_dtc_request())
    assert resp.hex().upper() == "54"
    assert gw.uds_request(310, P.uds_read_dtc_request(0xFF)).hex().upper() == "5902FF"


def test_gateway_uds_unsupported_service_negative() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    assert gw.uds_request(10, bytes.fromhex("2201")).hex().upper() == "7F2211"


def test_gateway_uds_read_bad_subfunction_negative() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    assert gw.uds_request(10, bytes.fromhex("1901FF")).hex().upper() == "7F1931"


def test_gateway_uds_log_records() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.uds_request(10, P.uds_read_dtc_request(0xFF))
    assert gw.uds_log == [{"t": 10, "request": "1902FF", "response": "5902FF"}]


def test_gateway_reboot_clears_runtime_keeps_confirmed() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(36)
    gw.step(86)
    kept = gw.reboot(200)
    assert kept == [0xC10001]
    assert gw.active == {}
    assert gw.last_rx_t is None
    assert gw.last_quality is None
    assert gw.reboot_count == 1


def test_gateway_reboot_drops_pending_dtc() -> None:
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, _frame(0, 6000, 0))
    gw.step(36)
    assert gw.reboot(50) == []


# ── 컨슈머 ──────────────────────────────────────────────────────────────────
def test_consumer_accepts_normal() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(can_seq=1, counter=1, gw_rx_time=1000), 1000)
    assert con.state == "NOMINAL"
    assert con.accepted_normal == 1
    assert con.last_speed_kmh == 60.0
    assert con.active == {}


def test_consumer_correlation_age_negative() -> None:
    con = P.ConsumerEcu()
    con.receive(1000, _event(can_seq=1, counter=1, gw_rx_time=1150), 1000)
    assert "someip_correlation_error" in con.active
    assert con.rejected_corr == 1
    assert con.reason_t["consumer:someip_correlation_error"] == 1000


def test_consumer_correlation_age_boundary_250_ok() -> None:
    con = P.ConsumerEcu()
    con.receive(1250, _event(can_seq=1, counter=1, gw_rx_time=1000), 1000)
    assert con.active == {}
    assert con.accepted_normal == 1


def test_consumer_correlation_age_251_rejected() -> None:
    con = P.ConsumerEcu()
    con.receive(1251, _event(can_seq=1, counter=1, gw_rx_time=1000), 1000)
    assert "someip_correlation_error" in con.active


def test_consumer_correlation_id_mismatch_rejected() -> None:
    con = P.ConsumerEcu()
    ev = _event(can_seq=1, counter=1, gw_rx_time=1000, correlation_id=0x0000)
    con.receive(1001, ev, 1000)
    assert "someip_correlation_error" in con.active


def test_consumer_range_boundary_250_ok() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(gw_rx_time=1000, speed_x100=25000), 1000)
    assert con.active == {}
    assert con.last_speed_kmh == 250.0


def test_consumer_range_25001_rejected_safe() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(gw_rx_time=1000, speed_x100=25001), 1000)
    assert "someip_signal_range_error" in con.active
    assert con.state == "SAFE"
    assert con.rejected_range == 1
    assert con.unsafe_value_applied == 0


def test_consumer_flags_range_error_safe_event() -> None:
    con = P.ConsumerEcu()
    ev = _event(
        gw_rx_time=1000,
        quality=int(Quality.SAFE),
        speed_x100=0,
        flags=P.EVENT_FLAG_RANGE_ERROR,
    )
    con.receive(1001, ev, 1000)
    assert "someip_signal_range_error" in con.active
    assert con.state == "SAFE"


def test_consumer_degraded_state_and_dtc() -> None:
    con = P.ConsumerEcu()
    ev = _event(gw_rx_time=1000, quality=int(Quality.DEGRADED))
    con.receive(1001, ev, 1000)
    assert con.state == "DEGRADED"
    assert "someip_quality_degraded" in con.active
    assert con.dtc.read(0xFF)[0][0] == 0xC20004


def test_consumer_stale_state_and_dtc() -> None:
    con = P.ConsumerEcu()
    ev = _event(gw_rx_time=1000, quality=int(Quality.STALE))
    con.receive(1001, ev, 1000)
    assert con.state == "SAFE"
    assert "someip_stale_quality" in con.active
    assert con.dtc.read(0xFF)[0][0] == 0xC20006


def test_consumer_safe_without_flag_has_no_dtc() -> None:
    con = P.ConsumerEcu()
    ev = _event(gw_rx_time=1000, quality=int(Quality.SAFE), speed_x100=0)
    con.receive(1001, ev, 1000)
    assert con.state == "SAFE"
    assert con.active == {}
    assert con.rejected_quality_safe == 1


def test_consumer_timeout_boundary_60_61() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(gw_rx_time=1000), 1000)
    con.step(1061)
    assert "someip_event_timeout" not in con.active
    con.step(1062)
    assert "someip_event_timeout" in con.active
    assert con.state == "SAFE"
    assert con.reason_t["consumer:someip_event_timeout"] == 1062


def test_consumer_heals_after_two_normal() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(gw_rx_time=1000, quality=int(Quality.STALE)), 1000)
    assert con.state == "SAFE"
    con.receive(1101, _event(can_seq=2, counter=2, gw_rx_time=1100), 1100)
    assert con.state == "SAFE"
    con.receive(1111, _event(can_seq=3, counter=3, gw_rx_time=1110), 1110)
    assert con.state == "NOMINAL"
    assert con.active == {}


def test_consumer_drop_rate_raises_and_clears() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(can_seq=0, counter=0, gw_rx_time=1000), 1000)
    con.receive(1011, _event(can_seq=2, counter=1, gw_rx_time=1010), 1010)
    assert "someip_drop_rate_high" not in con.active
    con.receive(1021, _event(can_seq=4, counter=2, gw_rx_time=1020), 1020)
    assert "someip_drop_rate_high" in con.active
    for idx, seq in enumerate(range(5, 15)):
        t = 1100 + idx * 10
        con.receive(t, _event(can_seq=seq, counter=idx % 16, gw_rx_time=t - 1), t - 1)
    assert "someip_drop_rate_high" not in con.active


def test_consumer_single_seq_gap_does_not_raise() -> None:
    con = P.ConsumerEcu()
    con.receive(1001, _event(can_seq=0, counter=0, gw_rx_time=1000), 1000)
    con.receive(1011, _event(can_seq=2, counter=1, gw_rx_time=1010), 1010)
    assert "someip_drop_rate_high" not in con.active


def test_consumer_max_abs_age_tracked() -> None:
    con = P.ConsumerEcu()
    con.receive(1005, _event(gw_rx_time=1000), 1000)
    assert con.max_abs_age_ms == 5


def test_consumer_mark_dropped() -> None:
    con = P.ConsumerEcu()
    con.mark_dropped()
    assert con.dropped_network == 1


# ── 시뮬레이션: SplitMix64 · Wilson · 시나리오 스펙 ─────────────────────────
def test_splitmix64_deterministic() -> None:
    a = M.SplitMix64(12345)
    b = M.SplitMix64(12345)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_splitmix64_randrange_bounds() -> None:
    rng = M.SplitMix64(42)
    values = [rng.randrange(0, 10) for _ in range(100)]
    assert min(values) == 0
    assert max(values) < 10


def test_splitmix64_single_arg() -> None:
    rng = M.SplitMix64(7)
    assert all(0 <= rng.randrange(5) < 5 for _ in range(30))


def test_median_stats() -> None:
    assert M.median([1, 2, 3]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5
    with pytest.raises(ValueError):
        M.median([])


def test_wilson_interval_and_upper() -> None:
    lo, hi = M.wilson_interval_pct(0, 600)
    assert (lo, hi) == (0.0, 0.6362)
    assert M.wilson_upper_pct(0, 200) == 1.8845
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)


def test_stats_helper() -> None:
    st = M._stats([3, 1, 2])
    assert st == {"median": 2.0, "min": 1.0, "max": 3.0}
    assert M._stats([]) is None


def test_scenario_specs_count_and_keys_unique() -> None:
    assert len(M.SCENARIO_SPECS) == 13
    assert len(set(M.SCENARIO_ORDER)) == 13
    assert M.SCENARIO_ORDER == tuple(s.key for s in M.SCENARIO_SPECS)


def test_scenario_specs_target_and_limitation() -> None:
    target = [s for s in M.SCENARIO_SPECS if not s.limitation]
    limit = [s for s in M.SCENARIO_SPECS if s.limitation]
    assert len(target) == 12
    assert len(limit) == 1
    assert all(s.detect_expected for s in target)
    assert limit[0].detect_expected is False


def test_scenario_expected_reasons_labeled() -> None:
    for spec in M.SCENARIO_SPECS:
        assert spec.expected_reasons
        for reason in spec.expected_reasons:
            assert reason in M.REASON_LABELS


def test_trial_seed_deterministic_and_distinct() -> None:
    seeds = [M._trial_seed(BASE_SEED, 0, t) for t in range(5)]
    assert len(set(seeds)) == 5
    assert M._trial_seed(BASE_SEED, 0, 0) == seeds[0]
    assert seeds == [M._trial_seed(BASE_SEED, 0, t) for t in range(5)]


def test_normal_seed_distinct_from_trial_seed() -> None:
    assert M._normal_seed(BASE_SEED, 0, 0) != M._trial_seed(BASE_SEED, 0, 0)


# ── 시뮬레이션: 시나리오별 단건 검증 ─────────────────────────────────────────
@pytest.mark.parametrize(
    "spec", [s for s in M.SCENARIO_SPECS if not s.limitation], ids=lambda s: s.key
)
def test_scenario_single_trial_detects_and_recovers(spec: M.ScenarioSpec) -> None:
    idx = M.SCENARIO_ORDER.index(spec.key)
    seed = M._trial_seed(BASE_SEED, idx, 0)
    result = M.run_trial(spec, seed, 0)
    assert result.detected is True
    assert result.isolated is True
    assert result.recovered is True
    assert result.unsafe_value_applied == 0
    assert result.uds_checks_ok is True
    assert result.final_state == "NOMINAL"
    for reason in spec.expected_reasons:
        assert reason in result.reason_times


@pytest.mark.parametrize(
    "spec", [s for s in M.SCENARIO_SPECS if s.limitation], ids=lambda s: s.key
)
def test_limitation_single_trial_not_detected(spec: M.ScenarioSpec) -> None:
    idx = M.SCENARIO_ORDER.index(spec.key)
    seed = M._trial_seed(BASE_SEED, idx, 0)
    result = M.run_trial(spec, seed, 0)
    assert result.detected is False
    assert result.reason_times == {}
    assert result.final_state == "NOMINAL"
    assert result.max_bias_pct == 1.0
    assert result.recovered is True


@pytest.mark.parametrize("spec", M.SCENARIO_SPECS, ids=lambda s: s.key)
def test_control_single_trial_no_false_alarm(spec: M.ScenarioSpec) -> None:
    idx = M.SCENARIO_ORDER.index(spec.key)
    seed = M._trial_seed(BASE_SEED, idx, 0)
    control = M.run_control(spec, seed, 0)
    assert control["false_alarm"] is False
    assert control["seen_reasons"] == []
    assert control["final_state"] == "NOMINAL"


def test_single_trial_digest_deterministic() -> None:
    spec = M.SCENARIO_BY_KEY["can_drop_propagates_to_dtc"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    a = M.run_trial(spec, seed, 0)
    b = M.run_trial(spec, seed, 0)
    assert a.digest == b.digest


def test_single_trial_trace_collects_kinds() -> None:
    spec = M.SCENARIO_BY_KEY["can_drop_propagates_to_dtc"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    kinds = {e["kind"] for e in raw["trace"]}
    assert {"frame", "publish", "someip", "raise", "clear"} <= kinds


def test_uds_read_scenario_response_vector() -> None:
    spec = M.SCENARIO_BY_KEY["uds_read_dtc_during_active_fault"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert result.uds_log[0]["response"] == "5902FFC100012F"
    assert result.uds_log[0]["ok"] is True
    assert result.detection_latency_ms == 100


def test_uds_clear_scenario_response_vectors() -> None:
    spec = M.SCENARIO_BY_KEY["uds_clear_rejected_until_healed"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert [rec["response"] for rec in result.uds_log] == ["7F1422", "54", "5902FF"]
    assert all(rec["ok"] for rec in result.uds_log)


def test_reboot_scenario_response_vectors() -> None:
    spec = M.SCENARIO_BY_KEY["reboot_clears_transient_keeps_confirmed_dtc"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert [rec["response"] for rec in result.uds_log] == [
        "5902FF",
        "5902FFC1000208",
        "54",
        "5902FF",
    ]
    assert result.rejected_range == 0


def test_mapping_scale_bug_clamped() -> None:
    spec = M.SCENARIO_BY_KEY["gw_mapping_scale_bug"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert result.rejected_range > 0
    assert result.unsafe_value_applied == 0


def test_queue_overflow_metrics() -> None:
    spec = M.SCENARIO_BY_KEY["gw_queue_overflow_latency_spike"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert result.overflow_events >= 4
    assert 110 <= result.max_latency_ms <= 125


def test_normal_family_single_run_has_no_alarm() -> None:
    for idx, family in enumerate(P.NORMAL_FAMILIES):
        raw = M._simulate_normal(family, M._normal_seed(BASE_SEED, idx, 0))
        assert raw["false_alarm"] is False
        assert raw["final_state"] == "NOMINAL"
        assert raw["uds_ok"] is True
        assert raw["max_gap_ms"] <= CAN_LATENCY_BUDGET_MS


def test_normal_family_unknown_raises() -> None:
    with pytest.raises(ValueError):
        M._simulate_normal("no_such_family", 1)


# ── 전체 실험 결과(run fixture) ─────────────────────────────────────────────
def test_run_config(run: dict[str, Any]) -> None:
    cfg = run["config"]
    assert run["schema_version"] == 1
    assert cfg["base_seed"] == BASE_SEED
    assert cfg["normal_trials"] == 200
    assert cfg["fault_trials"] == 200
    assert cfg["scenario_count"] == 12
    assert cfg["limitation_count"] == 1
    assert run["experiment"] == "vehicle_sw/cross_domain_e2e"
    assert run["title"].startswith("차량 SW QA #11")


def test_run_thresholds(run: dict[str, Any]) -> None:
    thr = run["config"]["thresholds"]
    assert thr["e2e_timeout_ms"] == 35
    assert thr["someip_timeout_ms"] == 60
    assert thr["gw_queue_capacity"] == 8
    assert thr["dtc_confirm_hold_ms"] == 50
    assert thr["mapping_scale_bug"] == 0.1
    assert thr["mapping_bias_unseen"] == 0.0101
    assert thr["clock_skew_ms"] == 150
    assert thr["slow_can_period_ms"] == 28


def test_run_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["reasons"] == []
    assert n["frames_emitted"] == 71239
    assert n["events_delivered"] == 70800
    assert n["uds_reads"] == 7200


def test_run_normal_margins(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["max_gap_ms"] == 20
    assert n["min_gap_margin_ms"] == 0
    assert n["max_latency_ms"] == 40
    assert n["min_latency_margin_ms"] == 10
    assert n["max_queue_depth"] == 5
    assert n["counter_wraps"] == 4200
    assert n["tolerated_drops"] == 800


def test_run_normal_families(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]
    assert list(fam) == list(P.NORMAL_FAMILIES)
    for name in P.NORMAL_FAMILIES:
        assert fam[name]["trials"] == 200
        assert fam[name]["false_alarms"] == 0
        assert fam[name]["uds_all_ok"] == 200
        assert fam[name]["uds_reads_total"] == 2400


def test_run_normal_steady_metrics(run: dict[str, Any]) -> None:
    f = run["normal"]["families"]["normal_steady_cruise"]
    assert f["max_gap_ms"] == 10
    assert f["max_latency_ms"] == 2
    assert f["frames_emitted_total"] == 24019
    assert f["tolerated_drops_total"] == 0


def test_run_normal_jitter_metrics(run: dict[str, Any]) -> None:
    f = run["normal"]["families"]["normal_speed_ramp_with_benign_jitter"]
    assert f["max_gap_ms"] == 12
    assert f["min_gap_margin_ms"] == 8
    assert f["max_latency_ms"] == 40
    assert f["min_latency_margin_ms"] == 10
    assert f["max_queue_depth"] == 5


def test_run_normal_drop_metrics(run: dict[str, Any]) -> None:
    f = run["normal"]["families"]["normal_counter_wrap_and_single_drop"]
    assert f["max_gap_ms"] == 20
    assert f["min_gap_margin_ms"] == 0
    assert f["tolerated_drops_total"] == 800
    assert f["counter_wraps_total"] == 1400
    assert f["false_alarms"] == 0


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIO_SPECS if not s.limitation])
def test_scenario_detection_100pct(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["wilson95_upper_pct"] == 100.0
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["final_states"] == ["NOMINAL"]
    assert s["unsafe_value_applied"] == 0


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIO_SPECS if not s.limitation])
def test_scenario_latency_stats_present(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    for fld in (
        "first_detection_latency_ms",
        "detection_latency_ms",
        "recovery_latency_ms",
    ):
        st = s[fld]
        assert st is not None
        assert st["min"] <= st["median"] <= st["max"]
    assert s["propagation_latency_ms"] is not None
    assert s["first_detection_latency_ms"]["median"] >= 0


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIO_SPECS if not s.limitation])
def test_scenario_expected_reasons_all_trials(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    for reason in s["expected_reasons"]:
        assert s["reason_hist"].get(reason) == 200


def test_limitation_scenario_stats(run: dict[str, Any]) -> None:
    s = run["scenarios"]["mapping_bias_within_tolerance_unseen"]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["detection_rate_pct"] == 0.0
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["first_detection_latency_ms"] is None
    assert s["detection_latency_ms"] is None
    assert s["propagation_latency_ms"] is None
    assert s["recovery_latency_ms"] is None
    assert s["max_bias_pct"] == 1.0
    assert s["reason_hist"] == {}
    assert s["control_false_alarms"] == 0
    assert s["recovered"] == 200


def test_scenario_can_drop_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["can_drop_propagates_to_dtc"]
    assert s["first_detection_latency_ms"] == {"median": 30.0, "min": 26.0, "max": 35.0}
    assert s["propagation_latency_ms"] == {"median": 32.0, "min": 27.0, "max": 37.0}
    assert s["recovery_latency_ms"] == {"median": 16.0, "min": 11.0, "max": 21.0}
    assert s["extra_reasons"] == []


def test_scenario_crc_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["can_crc_error_blocked_at_gw"]
    assert s["first_detection_latency_ms"]["median"] == 25.0
    assert s["extra_reasons"] == [
        "consumer:someip_stale_quality",
        "gateway:can_signal_timeout",
    ]


def test_scenario_e2e_counter_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["e2e_counter_stuck_to_someip_degrade"]
    assert s["first_detection_latency_ms"] == {"median": 14.0, "min": 10.0, "max": 19.0}
    assert s["detection_latency_ms"] == {"median": 16.0, "min": 11.0, "max": 21.0}


def test_scenario_queue_overflow_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["gw_queue_overflow_latency_spike"]
    assert s["first_detection_latency_ms"]["median"] == 83.0
    assert s["max_latency_ms"] == {"median": 117.0, "min": 112.0, "max": 122.0}
    assert s["overflow_events"] == {"median": 4.0, "min": 4.0, "max": 5.0}
    assert "consumer:someip_event_timeout" in s["extra_reasons"]
    assert "consumer:someip_drop_rate_high" in s["extra_reasons"]


def test_scenario_mapping_bug_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["gw_mapping_scale_bug"]
    assert s["first_detection_latency_ms"] == {"median": 4.0, "min": 0.0, "max": 9.0}
    assert s["rejected_range"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["max_bias_pct"] == 0.0


def test_scenario_someip_timeout_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["someip_timeout_triggers_safe_state"]
    assert s["first_detection_latency_ms"] == {"median": 56.0, "min": 51.0, "max": 60.0}
    assert s["reason_hist"] == {"consumer:someip_event_timeout": 200}
    assert s["extra_reasons"] == []


def test_scenario_uds_read_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["uds_read_dtc_during_active_fault"]
    assert s["uds_responses"] == {"400": "5902FFC100012F"}
    assert s["uds_checks_ok"] == 200
    assert s["first_detection_latency_ms"] == {
        "median": 100.0,
        "min": 100.0,
        "max": 100.0,
    }


def test_scenario_uds_clear_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["uds_clear_rejected_until_healed"]
    assert s["uds_responses"] == {"450": "7F1422", "750": "54", "800": "5902FF"}
    assert s["first_detection_latency_ms"]["median"] == 150.0
    assert "uds:clear_accepted_after_heal" in s["extra_reasons"]


def test_scenario_compound_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["compound_can_jitter_plus_someip_drop"]
    assert s["first_detection_latency_ms"] == {"median": 33.0, "min": 28.0, "max": 37.0}
    assert s["detection_latency_ms"]["median"] == 117.0
    assert s["propagation_latency_ms"]["median"] == 117.0


def test_scenario_clock_skew_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["clock_skew_breaks_correlation_id"]
    assert s["first_detection_latency_ms"] == {"median": 6.0, "min": 1.0, "max": 11.0}
    assert s["rejected_corr"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["extra_reasons"] == ["consumer:someip_event_timeout"]


def test_scenario_partial_recovery_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["partial_recovery_stale_flag"]
    assert s["first_detection_latency_ms"] == {
        "median": 105.0,
        "min": 100.0,
        "max": 109.0,
    }
    assert s["recovery_latency_ms"] == {"median": 16.0, "min": 11.0, "max": 21.0}


def test_scenario_reboot_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["reboot_clears_transient_keeps_confirmed_dtc"]
    assert s["uds_responses"] == {
        "410": "5902FF",
        "710": "5902FFC1000208",
        "750": "54",
        "800": "5902FF",
    }
    assert s["first_detection_latency_ms"] == {
        "median": 110.0,
        "min": 110.0,
        "max": 110.0,
    }
    assert s["detection_latency_ms"] == {"median": 450.0, "min": 450.0, "max": 450.0}


def test_run_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 12
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 2400
    assert tot["detected"] == 2400
    assert tot["detection_rate_pct"] == 100.0
    assert tot["isolated"] == 2400
    assert tot["recovered"] == 2400
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["control_trials"] == 2600
    assert tot["control_false_alarms"] == 0
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["unsafe_value_applied"] == 0


def test_run_vectors_crc_and_frame(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["crc"]["crc16_ccitt_false_123456789"] == "29B1"
    assert vec["crc"]["crc8_sae_j1850_123456789"] == "4B"
    assert vec["can_frame"]["hex"] == "3412701715EF2513"
    assert vec["can_frame"]["corrupt_can_crc_ok"] is False
    assert vec["can_frame"]["corrupt_e2e_crc_ok"] is False


def test_run_vectors_someip_and_uds(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert (
        vec["someip_event"]["hex"]
        == "1234800100000018001100070101020000001234000003E81770000500002345"
    )
    assert vec["someip_event"]["total_len"] == 32
    assert vec["someip_event"]["roundtrip_equal"] is True
    assert vec["uds"]["read_active_hex"] == "5902FFC100012F"
    assert vec["uds"]["read_confirmed_hex"] == "5902FFC1000208"
    assert vec["uds"]["clear_rejected_hex"] == "7F1422"
    assert vec["uds"]["clear_ok_hex"] == "54"


def test_run_vectors_dtc_and_wilson(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert len(vec["dtc"]) == 13
    assert vec["dtc"]["C10001"]["key"] == "can_signal_timeout"
    assert vec["dtc"]["C20006"]["key"] == "someip_stale_quality"
    assert vec["wilson"]["zero_n600"] == [0.0, 0.6362]
    assert vec["wilson"]["full_n200"] == [98.1155, 100.0]


def test_run_vectors_replay(run: dict[str, Any]) -> None:
    rp = run["vectors"]["replay"]
    assert rp["equal"] is True
    assert rp["digest_a"] == rp["digest_b"]
    assert rp["scenario"] == "can_drop_propagates_to_dtc"


def test_run_trace_first_raise(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    first_raise = next(e for e in trace if e["kind"] == "raise")
    assert first_raise["reason"] == "gateway:can_signal_timeout"
    assert first_raise["t"] == 327


def test_run_runtime_positive(run: dict[str, Any]) -> None:
    assert run["runtime_sec"] > 0
    assert run["platform"]["python"].startswith("3.")


# ── 게이트 ──────────────────────────────────────────────────────────────────
def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 536
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups == {
        "model": {"total": 118, "passed": 118},
        "normal": {"total": 53, "passed": 53},
        "scenario": {"total": 228, "passed": 228},
        "contract": {"total": 127, "passed": 127},
        "replay": {"total": 10, "passed": 10},
    }


def test_gate_check_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


def test_gate_dtc_codes_from_reasons() -> None:
    codes = G._dtc_codes_from_reasons(
        {"gateway:can_signal_timeout": 200, "consumer:someip_stale_quality": 200}
    )
    assert codes == {"gateway": ["C10001"], "consumer": ["C20006"]}
    assert G._dtc_codes_from_reasons({}) == {"gateway": [], "consumer": []}


def test_gate_render_text_contains_pass(
    run: dict[str, Any], gate_checks: list[dict[str, Any]]
) -> None:
    groups = G._group_summary(gate_checks)
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": gate_checks,
        "summary": {
            "passed": 536,
            "total": 536,
            "failed": 0,
            "verdict": "PASS",
            "groups": groups,
        },
    }
    text = G.render_text(gate)
    assert "PASS (536/536)" in text
    assert "정상 3갈래 × 200회: 오탐 0/600" in text
    assert "탐지 2400/2400 (100.0 %)" in text


def test_gate_contract_matches_run(run: dict[str, Any]) -> None:
    assert set(G.SCENARIO_CONTRACT) == set(run["scenario_order"])
    assert G.TOTALS_CONTRACT["detected"] == 2400
    assert G.VECTOR_CONTRACT["can_frame_hex"] == "3412701715EF2513"
    assert G.NORMAL_CONTRACT["trials"] == 600
    assert G.THRESHOLD_CONTRACT["e2e_timeout_ms"] == 35


def test_gate_detect_expected_matches_spec() -> None:
    for key, expected in G.EXPECTED_DTC_BY_SCENARIO.items():
        assert key in M.SCENARIO_BY_KEY
        assert sorted(expected["gateway"]) == expected["gateway"]
        assert sorted(expected["consumer"]) == expected["consumer"]
