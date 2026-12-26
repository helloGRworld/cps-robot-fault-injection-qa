"""차량 SW QA #14 — 게이트웨이 라우팅 표·필터·우선순위 결함 주입 단위 테스트.

프로토콜 모델(CRC-16/CRC-32 · 18바이트 PDU · 라우팅 표 다이제스트 · 우선순위
스케줄러 · 게이트웨이 감독 · 컨슈머 수신기), 시뮬레이션(정상 3갈래 · 시나리오
12종 + 한계 1종 · 대조 오탐), 게이트(703검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.gw_routing_fault import gate_gwrouting14 as G
from experiments.vehicle_sw.gw_routing_fault import gw_routing as P
from experiments.vehicle_sw.gw_routing_fault import routing_sim as M
from experiments.vehicle_sw.gw_routing_fault.gw_routing import (
    AUDIT_PERIOD_MS,
    AUDIT_PHASE_MS,
    BASE_SEED,
    CONSUMER_NAMES,
    COUNTER_MOD,
    EGRESS_SLOT_MS,
    EXPECTED_BY_CONSUMER,
    GOLDEN_BY_MSG,
    GOLDEN_DIGEST,
    GOLDEN_ROWS,
    GOLDEN_TABLE,
    GW_ANOMALY_CLEAR_MS,
    LATENCY_BUDGET_MS,
    MAX_TOLERATED_GAP,
    MESSAGE_IDS,
    MESSAGE_PERIOD_MS,
    MESSAGE_TIMEOUT_MS,
    MSG_BRAKE_REQ,
    MSG_CLIMATE,
    MSG_DIAG_HEARTBEAT,
    MSG_DOOR_STATUS,
    MSG_SEAT_STATUS,
    MSG_STEER_ANGLE,
    PAYLOAD_LEN,
    PDU_LEN,
    PRIORITY_LEVELS,
    QUEUE_CAPACITY_PER_PRIORITY,
    SAFE_ERROR_THRESHOLD,
    SAFETY_FLAG,
    SOURCE_PORTS,
    ConsumerState,
    EgressConsumer,
    EgressScheduler,
    GatewaySupervisor,
    RouteTable,
    SignalSpec,
    build_expected,
    crc16_ccitt_false,
    crc32_iso_hdlc,
    decode_pdu,
    decode_signals,
    encode_payload,
    encode_pdu,
    fault_code_hex,
    signals_in_range,
)

TARGET_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected]
LIMIT_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 60초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _frame(
    msg_id: int,
    seq: int,
    *,
    src_port: str | None = None,
    dlc: int | None = None,
    signals: tuple[int, int, int] | None = None,
    priority: int | None = None,
    emit_t: int = 0,
) -> P.QueuedFrame:
    return M._frame_for(
        msg_id,
        seq,
        src_port=src_port,
        dlc=dlc,
        signals=signals,
        priority=priority,
        emit_t=emit_t,
    )


def _adas() -> EgressConsumer:
    return EgressConsumer("ADAS", EXPECTED_BY_CONSUMER["ADAS"])


def _body() -> EgressConsumer:
    return EgressConsumer("BODY", EXPECTED_BY_CONSUMER["BODY"])


def _trial_raw(key: str, trial: int = 0, inject: bool = True) -> dict[str, Any]:
    spec = M.SCENARIO_BY_KEY[key]
    stream_id = M.SCENARIO_ORDER.index(key)
    seed = M._trial_seed(M.BASE_SEED, stream_id, trial)
    return M._simulate(spec, seed, inject=inject)


# ── 상수 · 임계 ──────────────────────────────────────────────────────────────
def test_base_seed_is_next_after_fanout() -> None:
    assert BASE_SEED == 20261237


def test_consumer_names() -> None:
    assert CONSUMER_NAMES == ("ADAS", "BODY", "DIAG")


def test_source_ports() -> None:
    assert SOURCE_PORTS == ("PT", "CH", "BD")


def test_message_ids() -> None:
    assert MESSAGE_IDS == (0x120, 0x121, 0x220, 0x221, 0x222, 0x320)


def test_threshold_values() -> None:
    assert MESSAGE_PERIOD_MS == 10
    assert EGRESS_SLOT_MS == 1
    assert PRIORITY_LEVELS == 8
    assert QUEUE_CAPACITY_PER_PRIORITY == 8
    assert MESSAGE_TIMEOUT_MS == 30
    assert SAFE_ERROR_THRESHOLD == 2
    assert MAX_TOLERATED_GAP == 2
    assert COUNTER_MOD == 65536


def test_audit_constants() -> None:
    assert AUDIT_PERIOD_MS == 50
    assert AUDIT_PHASE_MS == 25
    assert GW_ANOMALY_CLEAR_MS == 10


def test_latency_budgets() -> None:
    assert LATENCY_BUDGET_MS == {"ADAS": 20, "BODY": 50, "DIAG": 50}


def test_pdu_lengths() -> None:
    assert PDU_LEN == 18
    assert PAYLOAD_LEN == 8
    assert P.PDU_BODY_LEN == 16


# ── 골든 라우팅 표 ───────────────────────────────────────────────────────────
def test_golden_rows_count() -> None:
    assert len(GOLDEN_ROWS) == 6
    assert len(MESSAGE_IDS) == 6


def test_golden_msg_ids_unique() -> None:
    assert len({r.msg_id for r in GOLDEN_ROWS}) == 6


def test_golden_destinations() -> None:
    dsts = {r.msg_id: r.dst for r in GOLDEN_ROWS}
    assert dsts[MSG_BRAKE_REQ] == "ADAS"
    assert dsts[MSG_STEER_ANGLE] == "ADAS"
    assert dsts[MSG_DOOR_STATUS] == "BODY"
    assert dsts[MSG_CLIMATE] == "BODY"
    assert dsts[MSG_SEAT_STATUS] == "BODY"
    assert dsts[MSG_DIAG_HEARTBEAT] == "DIAG"


def test_golden_priorities() -> None:
    prio = {r.msg_id: r.priority for r in GOLDEN_ROWS}
    assert prio[MSG_BRAKE_REQ] == 1
    assert prio[MSG_STEER_ANGLE] == 1
    assert prio[MSG_DOOR_STATUS] == 5
    assert prio[MSG_CLIMATE] == 5
    assert prio[MSG_SEAT_STATUS] == 5
    assert prio[MSG_DIAG_HEARTBEAT] == 6


def test_golden_safety_flags() -> None:
    safety = {r.msg_id: r.safety for r in GOLDEN_ROWS}
    assert safety[MSG_BRAKE_REQ] is True
    assert safety[MSG_STEER_ANGLE] is True
    assert safety[MSG_DOOR_STATUS] is False
    assert safety[MSG_DIAG_HEARTBEAT] is False


def test_golden_sources() -> None:
    src = {r.msg_id: r.src_port for r in GOLDEN_ROWS}
    assert src[MSG_BRAKE_REQ] == "PT"
    assert src[MSG_STEER_ANGLE] == "CH"
    assert src[MSG_DOOR_STATUS] == "BD"
    assert src[MSG_DIAG_HEARTBEAT] == "PT"


def test_golden_lookup_unique() -> None:
    for msg_id in MESSAGE_IDS:
        assert len(GOLDEN_TABLE.lookup(msg_id)) == 1


def test_golden_lookup_unknown() -> None:
    assert GOLDEN_TABLE.lookup(0x7FF) == []


def test_route_table_digest_format() -> None:
    assert len(GOLDEN_DIGEST) == 8
    assert int(GOLDEN_DIGEST, 16) >= 0


def test_route_table_digest_changes_on_dst() -> None:
    rows = list(GOLDEN_ROWS)
    idx = MESSAGE_IDS.index(MSG_STEER_ANGLE)
    rows[idx] = M.replace(rows[idx], dst="BODY")
    assert RouteTable(rows).digest() != GOLDEN_DIGEST


def test_route_table_digest_changes_on_priority() -> None:
    rows = list(GOLDEN_ROWS)
    idx = MESSAGE_IDS.index(MSG_BRAKE_REQ)
    rows[idx] = M.replace(rows[idx], priority=7)
    assert RouteTable(rows).digest() != GOLDEN_DIGEST


def test_route_table_digest_changes_on_source() -> None:
    rows = list(GOLDEN_ROWS)
    idx = MESSAGE_IDS.index(MSG_BRAKE_REQ)
    rows[idx] = M.replace(rows[idx], src_port="BD")
    assert RouteTable(rows).digest() != GOLDEN_DIGEST


def test_route_table_digest_changes_on_extra_row() -> None:
    mirror = M.replace(GOLDEN_BY_MSG[MSG_BRAKE_REQ], dst="BODY")
    table = RouteTable(GOLDEN_ROWS + (mirror,))
    assert len(table.rows) == 7
    assert len(table.lookup(MSG_BRAKE_REQ)) == 2
    assert table.digest() != GOLDEN_DIGEST


def test_route_table_digest_cached() -> None:
    table = RouteTable(GOLDEN_ROWS)
    first = table.digest()
    assert table.digest() == first
    assert first == GOLDEN_DIGEST


def test_route_table_canonical_contains_rows() -> None:
    canon = GOLDEN_TABLE.canonical()
    assert canon.count(";") == 5
    assert "PT|120|ADAS|1|1|8|brake_pct:0..100" in canon
    assert "CH|121|ADAS|1|1|8|steer_raw:-7800..7800" in canon


def test_expected_by_consumer_counts() -> None:
    assert len(EXPECTED_BY_CONSUMER["ADAS"]) == 2
    assert len(EXPECTED_BY_CONSUMER["BODY"]) == 3
    assert len(EXPECTED_BY_CONSUMER["DIAG"]) == 1


def test_expected_matches_golden_rows() -> None:
    for consumer in CONSUMER_NAMES:
        exp = EXPECTED_BY_CONSUMER[consumer]
        rows = build_expected(consumer)
        assert set(exp) == set(rows)
        for msg_id, item in exp.items():
            assert item.src_port == GOLDEN_BY_MSG[msg_id].src_port
            assert item.dlc == GOLDEN_BY_MSG[msg_id].dlc
            assert item.signals == GOLDEN_BY_MSG[msg_id].signals


def test_signals_in_range_boundaries() -> None:
    specs = (
        SignalSpec("a", 0, 100),
        SignalSpec("b", 0, 500),
        SignalSpec("c", 0, 100),
    )
    assert signals_in_range(specs, (0, 0, 0)) is True
    assert signals_in_range(specs, (100, 500, 100)) is True
    assert signals_in_range(specs, (101, 0, 0)) is False
    assert signals_in_range(specs, (0, 501, 0)) is False
    assert signals_in_range(specs, (0, 0, -1)) is False


def test_steer_signal_range_signed() -> None:
    specs = GOLDEN_BY_MSG[MSG_STEER_ANGLE].signals
    assert signals_in_range(specs, (-7800, 0, 0)) is True
    assert signals_in_range(specs, (7800, 500, 2000)) is True
    assert signals_in_range(specs, (7801, 0, 0)) is False
    assert signals_in_range(specs, (-7801, 0, 0)) is False


# ── CRC · PDU ────────────────────────────────────────────────────────────────
def test_crc16_check_value() -> None:
    assert crc16_ccitt_false(b"123456789") == 0x29B1


def test_crc16_empty() -> None:
    assert crc16_ccitt_false(b"") == 0xFFFF


def test_crc32_check_value() -> None:
    assert crc32_iso_hdlc(b"123456789") == 0xCBF43926


def test_crc32_empty() -> None:
    assert crc32_iso_hdlc(b"") == 0


def test_encode_payload_length() -> None:
    raw = encode_payload((24, 180, 3))
    assert len(raw) == PAYLOAD_LEN
    assert raw == bytes.fromhex("001800B400030000")


def test_encode_payload_negative_wraps() -> None:
    raw = encode_payload((-1234, 50, 300))
    assert raw[:2] == bytes.fromhex("FB2E")


def test_encode_decode_pdu_roundtrip() -> None:
    raw = encode_pdu("PT", MSG_BRAKE_REQ, 5, 1, 8, SAFETY_FLAG, encode_payload(
        (24, 180, 3)
    ))
    pdu = decode_pdu(raw)
    assert pdu.src_port == "PT"
    assert pdu.msg_id == MSG_BRAKE_REQ
    assert pdu.seq == 5
    assert pdu.priority == 1
    assert pdu.dlc == 8
    assert pdu.flags == SAFETY_FLAG
    assert pdu.crc_ok is True
    assert pdu.safety is True
    assert decode_signals(pdu.msg_id, pdu.payload) == (24, 180, 3)


def test_pdu_golden_hex() -> None:
    raw = encode_pdu(
        "PT", MSG_BRAKE_REQ, 5, 1, 8, SAFETY_FLAG, encode_payload((24, 180, 3))
    )
    assert raw.hex().upper() == "0001200005010801001800B4000300007407"


def test_pdu_len_18() -> None:
    raw = encode_pdu("PT", MSG_BRAKE_REQ, 0, 0, 8, 0, bytes(8))
    assert len(raw) == PDU_LEN


def test_pdu_crc_flip_detected() -> None:
    raw = bytearray(
        encode_pdu("PT", MSG_BRAKE_REQ, 5, 1, 8, 1, encode_payload((24, 180, 3)))
    )
    raw[-1] ^= 0x01
    assert decode_pdu(bytes(raw)).crc_ok is False


def test_pdu_payload_bit_flip_detected() -> None:
    raw = bytearray(
        encode_pdu("PT", MSG_BRAKE_REQ, 5, 1, 8, 1, encode_payload((24, 180, 3)))
    )
    raw[8] ^= 0x01
    assert decode_pdu(bytes(raw)).crc_ok is False


def test_encode_pdu_bad_length() -> None:
    with pytest.raises(ValueError):
        encode_pdu("PT", MSG_BRAKE_REQ, 0, 0, 8, 0, bytes(6))


def test_decode_pdu_bad_length() -> None:
    with pytest.raises(ValueError):
        decode_pdu(bytes(17))


def test_decode_pdu_unknown_source_index() -> None:
    raw = bytearray(
        encode_pdu("PT", MSG_BRAKE_REQ, 5, 1, 8, 1, encode_payload((24, 180, 3)))
    )
    raw[0] = 9
    # CRC check is against the modified body; src label falls back to "#9"
    assert decode_pdu(bytes(raw)).src_port == "#9"


def test_steer_signed_roundtrip() -> None:
    raw = encode_pdu(
        "CH", MSG_STEER_ANGLE, 7, 1, 8, 1, encode_payload((-1234, 50, 300))
    )
    pdu = decode_pdu(raw)
    assert pdu.src_port == "CH"
    assert decode_signals(pdu.msg_id, pdu.payload) == (-1234, 50, 300)


def test_steer_pdu_golden_hex() -> None:
    raw = encode_pdu(
        "CH", MSG_STEER_ANGLE, 7, 1, 8, 1, encode_payload((-1234, 50, 300))
    )
    assert raw.hex().upper() == "0101210007010801FB2E0032012C0000F134"


def test_decode_signals_short_payload() -> None:
    with pytest.raises(ValueError):
        decode_signals(MSG_BRAKE_REQ, bytes(5))


def test_decode_signals_unsigned_for_brake() -> None:
    assert decode_signals(MSG_BRAKE_REQ, bytes.fromhex("00B4000300000000")) == (
        180,
        3,
        0,
    )


def test_fault_codes_hex() -> None:
    assert fault_code_hex("route_leak") == "E301"
    assert fault_code_hex("route_loss") == "E307"
    assert fault_code_hex("priority_inversion") == "E401"
    assert fault_code_hex("route_table_integrity_error") == "E404"


# ── 우선순위 스케줄러 ────────────────────────────────────────────────────────
def _three_frames() -> list[P.QueuedFrame]:
    return [
        _frame(MSG_BRAKE_REQ, 1, emit_t=10),
        _frame(MSG_DOOR_STATUS, 1, emit_t=10),
        _frame(MSG_DIAG_HEARTBEAT, 1, emit_t=10),
    ]


def test_scheduler_normal_order() -> None:
    sched = EgressScheduler()
    for item in _three_frames():
        sched.enqueue(item)
    order = [sched.dequeue().name for _ in range(3)]
    assert order == ["BRAKE_REQ", "DOOR_STATUS", "DIAG_HEARTBEAT"]


def test_scheduler_inverted_order() -> None:
    sched = EgressScheduler()
    for item in _three_frames():
        sched.enqueue(item)
    order = [sched.dequeue(inverted=True).name for _ in range(3)]
    assert order == ["DIAG_HEARTBEAT", "DOOR_STATUS", "BRAKE_REQ"]


def test_scheduler_fifo_within_priority() -> None:
    sched = EgressScheduler()
    sched.enqueue(_frame(MSG_DOOR_STATUS, 1))
    sched.enqueue(_frame(MSG_DOOR_STATUS, 2))
    assert sched.dequeue().seq == 1
    assert sched.dequeue().seq == 2


def test_scheduler_empty_returns_none() -> None:
    assert EgressScheduler().dequeue() is None


def test_scheduler_waiting_safety_tracks() -> None:
    sched = EgressScheduler()
    sched.enqueue(_frame(MSG_BRAKE_REQ, 1))
    assert sched.waiting_safety == 1
    sched.enqueue(_frame(MSG_DOOR_STATUS, 1))
    assert sched.waiting_safety == 1
    sched.dequeue()
    assert sched.waiting_safety == 0


def test_scheduler_waiting_safety_dsts() -> None:
    sched = EgressScheduler()
    sched.enqueue(_frame(MSG_BRAKE_REQ, 1))
    sched.enqueue(_frame(MSG_STEER_ANGLE, 1))
    sched.enqueue(_frame(MSG_DOOR_STATUS, 1))
    assert sched.waiting_safety_dsts() == {"ADAS"}


def test_scheduler_overflow_on_ninth() -> None:
    sched = EgressScheduler()
    results = [_frame(MSG_DOOR_STATUS, seq) for seq in range(9)]
    oks = [sched.enqueue(item) for item in results]
    assert oks[:8] == [True] * 8
    assert oks[8] is False
    assert sched.overflow_counts[5] == 1
    assert sched.max_depth[5] == 8
    assert sched.max_queue_depth() == 8
    assert sched.max_level_depth() == 8


def test_scheduler_total_depth() -> None:
    sched = EgressScheduler()
    sched.enqueue(_frame(MSG_BRAKE_REQ, 1))
    sched.enqueue(_frame(MSG_DOOR_STATUS, 1))
    sched.enqueue(_frame(MSG_DIAG_HEARTBEAT, 1))
    assert sched.total_depth() == 3
    sched.dequeue()
    assert sched.total_depth() == 2


def test_scheduler_priority_clamped() -> None:
    sched = EgressScheduler()
    assert sched.enqueue(_frame(MSG_DOOR_STATUS, 1, priority=99)) is True
    assert sched.enqueue(_frame(MSG_DOOR_STATUS, 2, priority=-3)) is True
    assert sched.queues[PRIORITY_LEVELS - 1]
    assert sched.queues[0]


def test_scheduler_counter_accuracy() -> None:
    sched = EgressScheduler()
    sched.enqueue(_frame(MSG_DOOR_STATUS, 1))
    sched.enqueue(_frame(MSG_DOOR_STATUS, 2))
    sched.dequeue()
    assert sched.enqueued_counts[5] == 2
    assert sched.delivered_counts[5] == 1
    assert sched.overflow_counts[5] == 0


# ── 게이트웨이 감독 ──────────────────────────────────────────────────────────
def test_supervisor_overflow_records() -> None:
    sup = GatewaySupervisor()
    sup.note_overflow(10, 5)
    sup.note_overflow(20, 5)
    assert sup.queue_overflow_total == 2
    assert sup.queue_overflow_by_level == {5: 2}
    assert sup.fault_counts["queue_overflow"] == 2
    assert sup.fault_times["queue_overflow"] == 10


def test_supervisor_inversion_affected() -> None:
    sup = GatewaySupervisor()
    sup.note_priority_inversion(30, {"ADAS"})
    sup.note_priority_inversion(40, {"ADAS"})
    assert sup.inversion_events == 2
    assert sup.inversion_affected["ADAS"] == 2
    assert sup.inversion_affected["BODY"] == 0
    assert sup.fault_counts["priority_inversion"] == 2


def test_supervisor_latency_within_budget() -> None:
    sup = GatewaySupervisor()
    sup.note_latency(10, _frame(MSG_BRAKE_REQ, 1, emit_t=0), 20)
    assert sup.latency_violations["ADAS"] == 0
    assert sup.max_latency_ms == 20


def test_supervisor_latency_over_budget() -> None:
    sup = GatewaySupervisor()
    sup.note_latency(10, _frame(MSG_BRAKE_REQ, 1, emit_t=0), 21)
    assert sup.latency_violations["ADAS"] == 1
    assert sup.total_latency_violations() == 1
    assert sup.fault_counts["latency_budget_exceeded"] == 1


def test_supervisor_latency_body_budget() -> None:
    sup = GatewaySupervisor()
    sup.note_latency(10, _frame(MSG_DOOR_STATUS, 1, emit_t=0), 50)
    assert sup.latency_violations["BODY"] == 0
    sup.note_latency(20, _frame(MSG_DOOR_STATUS, 1, emit_t=0), 51)
    assert sup.latency_violations["BODY"] == 1
    assert sup.max_latency_by_consumer["BODY"] == 51


def test_supervisor_anomaly_window() -> None:
    sup = GatewaySupervisor()
    assert sup.anomaly_active(0) is False
    sup.note_overflow(100, 5)
    assert sup.anomaly_active(100) is True
    assert sup.anomaly_active(109) is True
    assert sup.anomaly_active(110) is False


def test_supervisor_audit_due() -> None:
    sup = GatewaySupervisor()
    assert sup.audit_due(25) is True
    assert sup.audit_due(75) is True
    assert sup.audit_due(0) is False
    assert sup.audit_due(50) is False


def test_supervisor_check_table_ok() -> None:
    sup = GatewaySupervisor()
    assert sup.check_table(25, GOLDEN_TABLE, GOLDEN_DIGEST) is True
    assert sup.audit_checks == 1
    assert sup.audit_failures == 0
    assert sup.audit_mismatch is False


def test_supervisor_check_table_mismatch_and_clear() -> None:
    sup = GatewaySupervisor()
    mirror = RouteTable(
        GOLDEN_ROWS
        + (M.replace(GOLDEN_BY_MSG[MSG_BRAKE_REQ], dst="BODY"),)
    )
    assert sup.check_table(325, mirror, GOLDEN_DIGEST) is False
    assert sup.audit_failures == 1
    assert sup.audit_mismatch is True
    assert sup.fault_times["route_table_integrity_error"] == 325
    assert sup.check_table(625, GOLDEN_TABLE, GOLDEN_DIGEST) is True
    assert sup.audit_mismatch is False
    assert sup.audit_failures == 1


# ── 컨슈머 수신기 경계 ───────────────────────────────────────────────────────
def test_consumer_initial_state() -> None:
    rx = _adas()
    assert rx.state is ConsumerState.NOMINAL
    assert rx.accepted_count == 0
    assert rx.rejected_count == 0


def test_consumer_first_frame_accepted() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_BRAKE_REQ, 0))
    assert out.accepted is True
    assert out.state == "NOMINAL"
    assert rx.accepted_count == 1


def test_consumer_delta2_tolerated() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 0))
    out = rx.receive(20, _frame(MSG_BRAKE_REQ, 2))
    assert out.accepted is True
    assert out.reason is None
    assert rx.tolerated_gaps == 1
    assert rx.state is ConsumerState.NOMINAL


def test_consumer_duplicate_delta0() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 3))
    out = rx.receive(20, _frame(MSG_BRAKE_REQ, 3))
    assert out.accepted is False
    assert out.reason == "duplicate_delivery"
    assert out.state == "WARN"
    assert rx.rejected_count == 1


def test_consumer_sequence_error_resync() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 4))
    out = rx.receive(20, _frame(MSG_BRAKE_REQ, 10))
    assert out.accepted is False
    assert out.reason == "sequence_error"
    assert rx.last_seq[MSG_BRAKE_REQ] == 10
    assert rx.resyncs == 1


def test_consumer_after_sequence_error_accepts_next() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 4))
    rx.receive(20, _frame(MSG_BRAKE_REQ, 10))
    out = rx.receive(30, _frame(MSG_BRAKE_REQ, 11))
    assert out.accepted is True
    assert rx.state is ConsumerState.NOMINAL


def test_consumer_route_leak() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    assert out.accepted is False
    assert out.reason == "route_leak"
    assert out.state == "WARN"
    assert rx.leak_counts[MSG_DOOR_STATUS] == 1


def test_consumer_leak_twice_safe() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    out = rx.receive(20, _frame(MSG_DOOR_STATUS, 2))
    assert out.state == "SAFE"
    assert rx.leak_counts[MSG_DOOR_STATUS] == 2


def test_consumer_leak_does_not_touch_seq() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    assert out.seq == 1
    assert rx.last_seq[MSG_BRAKE_REQ] is None


def test_consumer_source_mismatch() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_BRAKE_REQ, 15, src_port="BD"))
    assert out.accepted is False
    assert out.reason == "source_mismatch"
    assert rx.last_seq[MSG_BRAKE_REQ] is None


def test_consumer_source_mismatch_does_not_advance_seq() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 15))
    out = rx.receive(20, _frame(MSG_BRAKE_REQ, 16, src_port="BD"))
    assert out.reason == "source_mismatch"
    assert rx.last_seq[MSG_BRAKE_REQ] == 15
    out2 = rx.receive(30, _frame(MSG_BRAKE_REQ, 16))
    assert out2.accepted is True


def test_consumer_dlc_mismatch() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_BRAKE_REQ, 1, dlc=6))
    assert out.accepted is False
    assert out.reason == "pdu_length_error"


def test_consumer_range_brake_pct() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_BRAKE_REQ, 1, signals=(250, 100, 0)))
    assert out.accepted is False
    assert out.reason == "plausibility_range_error"


def test_consumer_range_steer() -> None:
    rx = _adas()
    out = rx.receive(10, _frame(MSG_STEER_ANGLE, 1, signals=(9000, 0, 0)))
    assert out.accepted is False
    assert out.reason == "plausibility_range_error"


def test_consumer_range_climate_body() -> None:
    rx = _body()
    out = rx.receive(10, _frame(MSG_CLIMATE, 1, signals=(900, 1, 1)))
    assert out.accepted is False
    assert out.reason == "plausibility_range_error"


def test_consumer_range_reject_advances_seq() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 15))
    rx.receive(20, _frame(MSG_BRAKE_REQ, 16, signals=(250, 100, 0)))
    assert rx.last_seq[MSG_BRAKE_REQ] == 16
    out = rx.receive(30, _frame(MSG_BRAKE_REQ, 17))
    assert out.accepted is True


def test_consumer_warn_then_safe_on_two_faults() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    assert rx.state is ConsumerState.WARN
    rx.receive(20, _frame(MSG_DOOR_STATUS, 2))
    assert rx.state is ConsumerState.SAFE


def test_consumer_heal_three_valid_frames() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    rx.receive(20, _frame(MSG_DOOR_STATUS, 2))
    assert rx.state is ConsumerState.SAFE
    rx.receive(30, _frame(MSG_BRAKE_REQ, 1))
    assert rx.state is ConsumerState.SAFE
    rx.receive(40, _frame(MSG_BRAKE_REQ, 2))
    assert rx.state is ConsumerState.SAFE
    rx.receive(50, _frame(MSG_BRAKE_REQ, 3))
    assert rx.state is ConsumerState.NOMINAL


def test_consumer_warn_heals_with_one_valid() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    assert rx.state is ConsumerState.WARN
    rx.receive(20, _frame(MSG_BRAKE_REQ, 1))
    assert rx.state is ConsumerState.NOMINAL


def test_consumer_timeout_boundary_29ms() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.receive(100, _frame(MSG_STEER_ANGLE, 1))
    rx.step(129)
    assert rx.state is ConsumerState.NOMINAL
    assert "route_loss" not in rx.fault_counts


def test_consumer_timeout_30ms() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.receive(100, _frame(MSG_STEER_ANGLE, 1))
    rx.step(130)
    assert rx.state is ConsumerState.SAFE
    assert rx.fault_counts["route_loss"] == 2
    assert rx.loss_latched == {MSG_BRAKE_REQ, MSG_STEER_ANGLE}


def test_consumer_timeout_latched_once() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.receive(100, _frame(MSG_STEER_ANGLE, 1))
    rx.step(130)
    rx.step(131)
    rx.step(140)
    assert rx.fault_counts["route_loss"] == 2


def test_consumer_resync_after_timeout() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.receive(100, _frame(MSG_STEER_ANGLE, 1))
    rx.step(130)
    out = rx.receive(140, _frame(MSG_BRAKE_REQ, 50))
    assert out.accepted is True
    assert out.reason is None
    assert rx.resyncs == 1
    assert MSG_BRAKE_REQ not in rx.loss_latched
    assert rx.last_seq[MSG_BRAKE_REQ] == 50


def test_consumer_timeout_not_counted_rejected() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.step(130)
    assert rx.rejected_count == 0


def test_consumer_step_ignores_latched_msg() -> None:
    rx = _adas()
    rx.receive(100, _frame(MSG_BRAKE_REQ, 1))
    rx.step(130)
    before = rx.fault_counts["route_loss"]
    rx.step(200)
    assert rx.fault_counts["route_loss"] == before


def test_consumer_last_accepted_only_on_accept() -> None:
    rx = _adas()
    rx.receive(10, _frame(MSG_BRAKE_REQ, 1, signals=(11, 12, 13)))
    rx.receive(20, _frame(MSG_BRAKE_REQ, 2, signals=(250, 0, 0)))
    assert rx.last_accepted[MSG_BRAKE_REQ] == (11, 12, 13)


def test_consumer_ignores_other_msg_timeout() -> None:
    rx = _body()
    rx.receive(10, _frame(MSG_DOOR_STATUS, 1))
    rx.receive(10, _frame(MSG_CLIMATE, 1))
    rx.receive(10, _frame(MSG_SEAT_STATUS, 1))
    rx.step(39)
    assert rx.state is ConsumerState.NOMINAL
    rx.step(40)
    assert rx.state is ConsumerState.SAFE
    assert rx.fault_counts["route_loss"] == 3


def test_consumer_diag_only_heartbeat() -> None:
    rx = EgressConsumer("DIAG", EXPECTED_BY_CONSUMER["DIAG"])
    out = rx.receive(10, _frame(MSG_DIAG_HEARTBEAT, 1))
    assert out.accepted is True
    leak = rx.receive(20, _frame(MSG_BRAKE_REQ, 1))
    assert leak.reason == "route_leak"


# ── 시뮬레이션 도우미 ────────────────────────────────────────────────────────
def test_scenario_specs_count() -> None:
    assert len(M.SCENARIO_SPECS) == 13
    assert len(TARGET_KEYS) == 12
    assert len(LIMIT_KEYS) == 1


def test_scenario_keys_unique() -> None:
    assert len(set(M.SCENARIO_ORDER)) == 13


def test_scenario_expected_consumers_valid() -> None:
    for spec in M.SCENARIO_SPECS:
        assert set(spec.expected_affected) <= set(CONSUMER_NAMES)


def test_scenario_expected_reasons_scoped() -> None:
    for spec in M.SCENARIO_SPECS:
        for reason in spec.expected_reasons:
            scope, _, kind = reason.partition(":")
            assert scope == "gw" or scope in CONSUMER_NAMES
            assert kind in P.FAULT_CODES


def test_scenario_window_bounds() -> None:
    for spec in M.SCENARIO_SPECS:
        assert 0 < spec.fault_start_ms < spec.fault_end_ms <= M.SIM_END_MS


def test_limitation_spec_flags() -> None:
    spec = M.SCENARIO_BY_KEY["priority_inversion_staggered_no_burst"]
    assert spec.limitation is True
    assert spec.detect_expected is False
    assert spec.expected_affected == ()


def test_reason_label() -> None:
    assert M.reason_label("ADAS:route_loss").startswith("ADAS: ")
    assert M.reason_label("gw:priority_inversion").startswith("게이트웨이: ")


def test_splitmix64_deterministic() -> None:
    a = M.SplitMix64(12345)
    b = M.SplitMix64(12345)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_splitmix64_randrange_bounds() -> None:
    rng = M.SplitMix64(99)
    vals = [rng.randrange(0, 10) for _ in range(200)]
    assert min(vals) >= 0
    assert max(vals) <= 9


def test_trial_seed_matches_replay() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 20261297824214


def test_wilson_zero_n600() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)


def test_wilson_zero_n200() -> None:
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)


def test_wilson_full_n200() -> None:
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)


def test_wilson_180_n200() -> None:
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)


def test_wilson_upper_matches() -> None:
    assert M.wilson_upper_pct(0, 200) == 1.8845


def test_median_odd_and_even() -> None:
    assert M.median([3, 1, 2]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5


def test_median_empty_raises() -> None:
    with pytest.raises(ValueError):
        M.median([])


def test_stats_empty_none() -> None:
    assert M._stats([]) is None


def test_stats_values() -> None:
    assert M._stats([1, 3, 5]) == {"median": 3.0, "min": 1.0, "max": 5.0}


def test_base_signals_in_range() -> None:
    rng = M.SplitMix64(777)
    for msg_id in MESSAGE_IDS:
        for _ in range(20):
            vals = M._base_signals(msg_id, rng)
            specs = GOLDEN_BY_MSG[msg_id].signals
            assert signals_in_range(specs, vals)


def test_frame_for_defaults() -> None:
    frame = M._frame_for(MSG_BRAKE_REQ, 3)
    row = GOLDEN_BY_MSG[MSG_BRAKE_REQ]
    assert frame.dst == row.dst
    assert frame.src_port == row.src_port
    assert frame.priority == row.priority
    assert frame.dlc == row.dlc
    assert frame.safety is True


def test_frame_for_override() -> None:
    frame = M._frame_for(MSG_BRAKE_REQ, 3, src_port="BD", dlc=6)
    assert frame.src_port == "BD"
    assert frame.dlc == 6


def test_poisoned_table_none_for_normal_key() -> None:
    assert M._poisoned_table(None) is None
    assert M._poisoned_table("filter_omit_range_brake_pct") is None


def test_poisoned_table_mirror() -> None:
    table = M._poisoned_table("route_poison_brake_mirror_duplicate")
    assert table is not None
    assert len(table.rows) == 7
    assert len(table.lookup(MSG_BRAKE_REQ)) == 2
    assert table.digest() != GOLDEN_DIGEST


def test_poisoned_table_steer_to_body() -> None:
    table = M._poisoned_table("route_poison_steer_to_body")
    assert table is not None
    row = table.lookup(MSG_STEER_ANGLE)[0]
    assert row.dst == "BODY"
    assert table.lookup(MSG_BRAKE_REQ)[0].dst == "ADAS"


def test_poisoned_table_swap() -> None:
    table = M._poisoned_table("route_poison_swap_brake_door")
    assert table is not None
    assert table.lookup(MSG_BRAKE_REQ)[0].dst == "BODY"
    assert table.lookup(MSG_DOOR_STATUS)[0].dst == "ADAS"
    assert table.lookup(MSG_CLIMATE)[0].dst == "BODY"


def test_poisoned_table_source_field() -> None:
    table = M._poisoned_table("route_poison_source_field")
    assert table is not None
    assert table.lookup(MSG_BRAKE_REQ)[0].src_port == "BD"


def test_poisoned_table_diag_to_adas() -> None:
    table = M._poisoned_table("route_poison_diag_hb_to_adas")
    assert table is not None
    assert table.lookup(MSG_DIAG_HEARTBEAT)[0].dst == "ADAS"


def test_poisoned_table_safety_demoted() -> None:
    table = M._poisoned_table("priority_poison_safety_demoted_with_burst")
    assert table is not None
    assert table.lookup(MSG_BRAKE_REQ)[0].priority == 7
    assert table.lookup(MSG_STEER_ANGLE)[0].priority == 7
    assert table.lookup(MSG_DOOR_STATUS)[0].priority == 5


def test_priority_safety_below_body_in_golden_is_high() -> None:
    assert GOLDEN_BY_MSG[MSG_BRAKE_REQ].priority < (
        GOLDEN_BY_MSG[MSG_DOOR_STATUS].priority
    )
    assert GOLDEN_BY_MSG[MSG_DOOR_STATUS].priority < (
        GOLDEN_BY_MSG[MSG_DIAG_HEARTBEAT].priority
    )


def test_stagger_offsets_distinct() -> None:
    offsets = list(M.STAGGER_OFFSETS.values())
    assert len(set(offsets)) == 6
    assert M.SPOOF_OFFSET_MS not in offsets


def test_normal_families_three() -> None:
    assert len(M.NORMAL_FAMILIES) == 3


def test_single_miss_frames_distinct() -> None:
    assert len(set(M.SINGLE_MISS_FRAME.values())) == 6


# ── 시뮬레이션 단일 시행 ─────────────────────────────────────────────────────
@pytest.mark.parametrize("key", TARGET_KEYS)
def test_sim_trial_zero_detected(key: str) -> None:
    raw = _trial_raw(key)
    assert raw["detected"] is True
    assert raw["isolated"] is True
    assert raw["recovered"] is True


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_sim_control_clean(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    seed = M._trial_seed(M.BASE_SEED, M.SCENARIO_ORDER.index(key), 0)
    ctl = M.run_control(spec, seed, 0)
    assert ctl["false_alarm"] is False
    assert ctl["seen_reasons"] == []


def test_sim_limitation_trial_zero_unseen() -> None:
    raw = _trial_raw("priority_inversion_staggered_no_burst")
    assert raw["detected"] is False
    assert raw["seen_reasons"] == []
    assert raw["inversion_events"] == 0
    assert raw["affected_consumers"] == []


def test_sim_limitation_control_clean() -> None:
    spec = M.SCENARIO_BY_KEY["priority_inversion_staggered_no_burst"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    assert M.run_control(spec, seed, 0)["false_alarm"] is False


def test_sim_same_seed_same_digest() -> None:
    spec = M.SCENARIO_BY_KEY["route_poison_steer_to_body"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    a = M._digest_of(M._simulate(spec, seed, inject=True))
    b = M._digest_of(M._simulate(spec, seed, inject=True))
    assert a == b


def test_sim_different_seed_different_digest() -> None:
    spec = M.SCENARIO_BY_KEY["route_poison_steer_to_body"]
    a = M._digest_of(M._simulate(spec, M._trial_seed(BASE_SEED, 0, 0), True))
    b = M._digest_of(M._simulate(spec, M._trial_seed(BASE_SEED, 0, 1), True))
    assert a != b


def test_sim_replay_matches_contract() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 20261297824214


def test_sim_control_ignores_fault_window() -> None:
    spec = M.SCENARIO_BY_KEY["route_poison_steer_to_body"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    control = M._simulate(spec, seed, inject=False)
    assert control["seen_reasons"] == []
    assert control["audit_failures"] == 0
    assert all(v == "NOMINAL" for v in control["final_states"].values())


def test_sim_deterministic_normal() -> None:
    seed = M._normal_seed(BASE_SEED, 0, 0)
    a = M._simulate_normal("normal_staggered_flow", seed)
    b = M._simulate_normal("normal_staggered_flow", seed)
    assert a == b


def test_sim_normal_staggered_clean() -> None:
    out = M._simulate_normal("normal_staggered_flow", M._normal_seed(BASE_SEED, 0, 0))
    assert out["false_alarm"] is False
    assert out["max_queue_depth"] == 1
    assert out["max_latency_ms"] == 1


def test_sim_normal_collision_clean() -> None:
    out = M._simulate_normal(
        "normal_phase_collision_queueing", M._normal_seed(BASE_SEED, 1, 0)
    )
    assert out["false_alarm"] is False
    assert out["max_queue_depth"] == 6
    assert out["max_latency_ms"] <= 6


def test_sim_normal_single_gap_clean() -> None:
    out = M._simulate_normal(
        "normal_single_gap_wrap_and_reload", M._normal_seed(BASE_SEED, 2, 0)
    )
    assert out["false_alarm"] is False
    assert out["drops_injected"] == 6
    assert out["tolerated_gaps"] == 6
    assert out["table_reloads"] == 1


def test_sim_trace_collects_kinds() -> None:
    spec = M.SCENARIO_BY_KEY["route_poison_steer_to_body"]
    raw = M._simulate(
        spec, M._trial_seed(BASE_SEED, 0, 0), inject=True, collect_trace=True
    )
    kinds = {ev["kind"] for ev in raw["trace"]}
    assert {"fault", "gw_fault", "audit", "timeout", "state"} <= kinds


def test_sim_trace_sorted() -> None:
    spec = M.SCENARIO_BY_KEY["route_poison_steer_to_body"]
    raw = M._simulate(
        spec, M._trial_seed(BASE_SEED, 0, 0), inject=True, collect_trace=True
    )
    times = [ev["t"] for ev in raw["trace"]]
    assert times == sorted(times)


# ── 정상 3갈래 (전체 실행) ───────────────────────────────────────────────────
def test_normal_totals(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["false_positive_rate_pct"] == 0.0
    assert normal["wilson95_upper_pct"] == 0.6362
    assert normal["frames_published"] == 430800
    assert normal["accepted_total"] == 430133
    assert normal["rejected_total"] == 0
    assert normal["tolerated_drops"] == 1200
    assert normal["drops_injected"] == 1200
    assert normal["table_reloads"] == 200
    assert normal["counter_wraps"] == 204
    assert normal["resyncs"] == 0
    assert normal["reasons"] == []


def test_normal_clean_metrics(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["inversion_events"] == 0
    assert normal["latency_violation_total"] == 0
    assert normal["queue_overflow_total"] == 0
    assert normal["audit_failures"] == 0
    assert normal["max_queue_depth"] == 6
    assert normal["max_level_depth"] == 3
    assert normal["max_latency_ms"] == 6


def test_normal_family_staggered(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_staggered_flow"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["frames_published_total"] == 144000
    assert fam["accepted_total"] == 143879
    assert fam["tolerated_gaps_total"] == 0
    assert fam["max_queue_depth"] == 1
    assert fam["max_latency_ms"] == 1


def test_normal_family_collision(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_phase_collision_queueing"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["frames_published_total"] == 144000
    assert fam["accepted_total"] == 143575
    assert fam["max_queue_depth"] == 6
    assert fam["max_level_depth"] == 3
    assert fam["max_latency_ms"] == 6


def test_normal_family_single_gap(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_single_gap_wrap_and_reload"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["frames_published_total"] == 142800
    assert fam["accepted_total"] == 142679
    assert fam["tolerated_gaps_total"] == 1200
    assert fam["drops_injected_total"] == 1200
    assert fam["table_reloads_total"] == 200
    assert fam["counter_wraps_total"] == 201


def test_normal_families_all_nominal(run: dict[str, Any]) -> None:
    for fam in run["normal"]["families"].values():
        assert fam["final_states"] == {
            c: ["NOMINAL"] for c in CONSUMER_NAMES
        }
        assert fam["false_alarms"] == 0


def test_normal_wilson_upper_matches(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["wilson95_upper_pct"] == M.wilson_upper_pct(
        normal["false_alarms"], normal["trials"]
    )


# ── 시나리오 13종 (전체 실행) ────────────────────────────────────────────────
@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_detected_200(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_isolated_recovered(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_expected_reasons_all_trials(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    for reason in s["expected_reasons"]:
        assert s["reason_hist"].get(reason) == 200


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_affected_subset(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert set(s["affected_consumers"]) <= set(s["expected_affected"])
    assert s["blast_radius"]["max"] <= len(s["expected_affected"])


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_latency_stats_present(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    for field in (
        "first_detection_latency_ms",
        "detection_latency_ms",
        "recovery_latency_ms",
    ):
        stat = s[field]
        assert stat is not None
        assert stat["min"] <= stat["median"] <= stat["max"]


def test_scenario_limitation_unseen(run: dict[str, Any]) -> None:
    s = run["scenarios"]["priority_inversion_staggered_no_burst"]
    assert s["trials"] == 200
    assert s["detected"] == 0
    assert s["detection_rate_pct"] == 0.0
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["reason_hist"] == {}
    assert s["extra_reasons"] == []
    assert s["affected_consumers"] == []
    assert s["inversion_events"]["max"] == 0
    assert s["latency_violation_total"] == 0
    assert s["first_detection_latency_ms"] is None
    assert s["detection_latency_ms"] is None
    assert s["recovery_latency_ms"] is None
    assert s["isolated"] == 200
    assert s["recovered"] == 200


def test_scenario_poison_steer_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["route_poison_steer_to_body"]
    assert s["affected_consumers"] == ["ADAS", "BODY"]
    assert s["blast_radius"] == {"median": 2.0, "min": 2.0, "max": 2.0}
    assert s["first_detection_latency_ms"] == {
        "median": 5.0,
        "min": 1.0,
        "max": 10.0,
    }
    assert s["detection_latency_ms"] == {"median": 25.0, "min": 25.0, "max": 30.0}
    assert s["recovery_latency_ms"] == {"median": 30.0, "min": 25.0, "max": 34.0}
    assert s["reason_hist"] == {
        "ADAS:route_loss": 200,
        "BODY:route_leak": 200,
        "gw:route_table_integrity_error": 200,
    }
    assert s["extra_reasons"] == []


def test_scenario_poison_mirror_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["route_poison_brake_mirror_duplicate"]
    assert s["affected_consumers"] == ["BODY"]
    assert s["blast_radius"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["first_detection_latency_ms"] == {
        "median": 7.5,
        "min": 2.0,
        "max": 11.0,
    }
    assert s["recovery_latency_ms"] == {"median": 27.5, "min": 24.0, "max": 33.0}
    assert s["reason_hist"] == {
        "BODY:route_leak": 200,
        "gw:route_table_integrity_error": 200,
    }


def test_scenario_poison_swap_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["route_poison_swap_brake_door"]
    assert s["affected_consumers"] == ["ADAS", "BODY"]
    assert s["first_detection_latency_ms"] == {
        "median": 3.0,
        "min": 1.0,
        "max": 6.0,
    }
    assert s["detection_latency_ms"] == {"median": 28.0, "min": 25.0, "max": 30.0}
    assert s["reason_hist"] == {
        "ADAS:route_leak": 200,
        "ADAS:route_loss": 200,
        "BODY:route_leak": 200,
        "BODY:route_loss": 200,
        "gw:route_table_integrity_error": 200,
    }


def test_scenario_poison_source_field_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["route_poison_source_field"]
    assert s["affected_consumers"] == ["ADAS"]
    assert s["first_detection_latency_ms"] == {
        "median": 25.0,
        "min": 21.0,
        "max": 25.0,
    }
    assert s["recovery_latency_ms"] == {"median": 50.0, "min": 50.0, "max": 50.0}
    assert s["reason_hist"] == {
        "ADAS:route_loss": 200,
        "gw:route_table_integrity_error": 200,
    }


def test_scenario_poison_diag_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["route_poison_diag_hb_to_adas"]
    assert s["affected_consumers"] == ["ADAS", "DIAG"]
    assert s["first_detection_latency_ms"] == {
        "median": 5.0,
        "min": 1.0,
        "max": 10.0,
    }
    assert s["reason_hist"] == {
        "ADAS:route_leak": 200,
        "DIAG:route_loss": 200,
        "gw:route_table_integrity_error": 200,
    }


def test_scenario_filter_range_brake_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["filter_omit_range_brake_pct"]
    assert s["affected_consumers"] == ["ADAS"]
    assert s["reason_hist"] == {"ADAS:plausibility_range_error": 200}
    assert s["first_detection_latency_ms"] == {
        "median": 6.5,
        "min": 1.0,
        "max": 10.0,
    }
    assert s["recovery_latency_ms"] == {"median": 2.0, "min": 2.0, "max": 2.0}
    assert s["audit_failures"]["max"] == 0


def test_scenario_filter_dlc_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["filter_omit_dlc_check"]
    assert s["affected_consumers"] == ["ADAS"]
    assert s["reason_hist"] == {
        "ADAS:pdu_length_error": 200,
        "ADAS:sequence_error": 200,
    }
    assert s["extra_reasons"] == ["ADAS:sequence_error"]
    assert s["audit_failures"]["max"] == 0
    assert s["resyncs"]["median"] == 1.0


def test_scenario_filter_source_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["filter_omit_source_allowlist"]
    assert s["affected_consumers"] == ["ADAS"]
    assert s["reason_hist"] == {"ADAS:source_mismatch": 200}
    assert s["first_detection_latency_ms"] == {
        "median": 5.0,
        "min": 1.0,
        "max": 10.0,
    }
    assert s["recovery_latency_ms"] == {"median": 3.0, "min": 3.0, "max": 3.0}


def test_scenario_filter_climate_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["filter_omit_range_climate_temp"]
    assert s["affected_consumers"] == ["BODY"]
    assert s["reason_hist"] == {"BODY:plausibility_range_error": 200}
    assert s["first_detection_latency_ms"] == {
        "median": 6.0,
        "min": 1.0,
        "max": 10.0,
    }


def test_scenario_inversion_burst_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["priority_inversion_with_body_burst"]
    assert s["affected_consumers"] == ["ADAS", "BODY", "DIAG"]
    assert s["blast_radius"] == {"median": 2.0, "min": 2.0, "max": 3.0}
    assert s["first_detection_latency_ms"] == {
        "median": 3.0,
        "min": 0.0,
        "max": 7.0,
    }
    assert s["detection_latency_ms"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["recovery_latency_ms"] == {"median": 5.0, "min": 1.0, "max": 8.0}
    assert s["reason_hist"] == {
        "ADAS:route_loss": 200,
        "BODY:route_loss": 70,
        "BODY:sequence_error": 152,
        "DIAG:route_loss": 51,
        "gw:latency_budget_exceeded": 200,
        "gw:priority_inversion": 200,
        "gw:queue_overflow": 200,
    }
    assert s["extra_reasons"] == [
        "BODY:route_loss",
        "BODY:sequence_error",
        "DIAG:route_loss",
    ]
    assert s["queue_overflows"]["5"] == 739
    assert s["max_level_depth"]["max"] == 8.0


def test_scenario_inversion_collision_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["priority_inversion_phase_collision"]
    assert s["affected_consumers"] == ["ADAS"]
    assert s["reason_hist"] == {"gw:priority_inversion": 200}
    assert s["extra_reasons"] == []
    assert s["first_detection_latency_ms"] == {
        "median": 3.0,
        "min": 0.0,
        "max": 8.0,
    }
    assert s["recovery_latency_ms"] == {"median": 10.0, "min": 10.0, "max": 10.0}
    assert s["latency_violation_total"] == 0
    assert s["max_latency_ms"] == {"median": 6.0, "min": 6.0, "max": 6.0}
    assert s["inversion_events"] == {"median": 120.0, "min": 118.0, "max": 121.0}


def test_scenario_priority_poison_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["priority_poison_safety_demoted_with_burst"]
    assert s["affected_consumers"] == ["ADAS", "DIAG"]
    assert s["first_detection_latency_ms"] == {
        "median": 2.0,
        "min": 0.0,
        "max": 7.0,
    }
    assert s["detection_latency_ms"] == {"median": 53.0, "min": 52.0, "max": 55.0}
    assert s["recovery_latency_ms"] == {"median": 18.0, "min": 8.0, "max": 18.0}
    assert s["reason_hist"] == {
        "ADAS:route_loss": 200,
        "ADAS:sequence_error": 200,
        "DIAG:route_loss": 200,
        "gw:latency_budget_exceeded": 200,
        "gw:priority_inversion": 200,
        "gw:route_table_integrity_error": 200,
    }
    assert s["extra_reasons"] == ["ADAS:sequence_error"]
    assert s["audit_failures"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["queue_overflow_per_trial"]["max"] == 0.0


def test_scenario_priority_poison_max_latency(run: dict[str, Any]) -> None:
    s = run["scenarios"]["priority_poison_safety_demoted_with_burst"]
    assert s["max_latency_by_consumer"]["ADAS"] == 56
    assert s["max_latency_by_consumer"]["BODY"] < 50
    assert s["max_latency_by_consumer"]["DIAG"] < 50


# ── 합계 · 메타 · 벡터 ───────────────────────────────────────────────────────
def test_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 12
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 2400
    assert tot["detected"] == 2400
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.8402
    assert tot["isolated"] == 2400
    assert tot["recovered"] == 2400
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_trials"] == 2600
    assert tot["control_false_alarms"] == 0
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["normal_wilson95_upper_pct"] == 0.6362


def test_totals_event_sums(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["inversion_events"] == 39496
    assert tot["latency_violations"] == 1722
    assert tot["queue_overflows"] == 739
    assert tot["audit_failures"] == 6200
    assert tot["resyncs"] == 4151
    assert tot["tolerated_gaps"] == 139


def test_run_meta(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == 20261237
    assert run["experiment"] == "vehicle_sw/gw_routing_fault"
    assert run["title"].startswith("차량 SW QA #14: ")
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)


def test_run_thresholds(run: dict[str, Any]) -> None:
    thr = run["thresholds"]
    assert thr["message_timeout_ms"] == 30
    assert thr["queue_capacity_per_priority"] == 8
    assert thr["latency_budget_adas_ms"] == 20
    assert thr["latency_budget_body_ms"] == 50
    assert thr["audit_period_ms"] == 50
    assert thr["audit_phase_ms"] == 25
    assert thr["golden_table_digest"] == GOLDEN_DIGEST


def test_vectors_crc_pdu(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["crc"] == {
        "crc16_ccitt_false_123456789": "29B1",
        "crc16_empty": "FFFF",
        "crc32_iso_hdlc_123456789": "CBF43926",
        "crc32_empty": "00000000",
    }
    pdu = vec["pdu"]
    assert pdu["hex"] == "0001200005010801001800B4000300007407"
    assert pdu["crc_hex"] == "7407"
    assert pdu["len"] == 18
    assert pdu["signals"] == [24, 180, 3]
    assert pdu["crc_ok"] is True
    assert pdu["flipped_crc_ok"] is False
    assert vec["pdu_steer"]["signals"] == [-1234, 50, 300]


def test_vectors_table(run: dict[str, Any]) -> None:
    table = run["vectors"]["table"]
    assert table["rows"] == 6
    assert table["digest"] == GOLDEN_DIGEST
    assert table["msg_ids"] == [288, 289, 544, 545, 546, 800]
    assert table["priorities"]["120"] == 1
    assert table["dsts"]["121"] == "ADAS"
    assert table["mirror_digest_differs"] is True
    assert table["mirror_rows"] == 7


def test_vectors_scheduler(run: dict[str, Any]) -> None:
    sched = run["vectors"]["scheduler"]
    assert sched["normal_order"] == ["BRAKE_REQ", "DOOR_STATUS", "DIAG_HEARTBEAT"]
    assert sched["inverted_order"] == ["DIAG_HEARTBEAT", "DOOR_STATUS", "BRAKE_REQ"]
    assert sched["waiting_after_safety"] == 1
    assert sched["waiting_after_dequeue"] == 0
    assert sched["overflow_results"] == [True] * 8 + [False]
    assert sched["overflow_counts"] == 1
    assert sched["max_depth"] == 8


def test_vectors_consumer_trace_steps(run: dict[str, Any]) -> None:
    steps = run["vectors"]["consumer"]["trace"]
    assert len(steps) == 18
    by_step = {s["step"]: s for s in steps}
    assert by_step["gap_3_delta2"]["accepted"] is True
    assert by_step["dup_3"]["reason"] == "duplicate_delivery"
    assert by_step["jump_10"]["reason"] == "sequence_error"
    assert by_step["leak_door"]["reason"] == "route_leak"
    assert by_step["leak_door_again"]["state"] == "SAFE"
    assert by_step["spoof_15"]["reason"] == "source_mismatch"
    assert by_step["short_15"]["reason"] == "pdu_length_error"
    assert by_step["range_16"]["reason"] == "plausibility_range_error"
    assert by_step["good_17"]["accepted"] is True
    assert by_step["good_17"]["state"] == "NOMINAL"


def test_vectors_consumer_timeout(run: dict[str, Any]) -> None:
    timeout = run["vectors"]["consumer"]["timeout"]
    assert timeout["state_129"] == "NOMINAL"
    assert timeout["state_130"] == "SAFE"
    assert timeout["fault_counts"] == {"route_loss": 2}
    assert timeout["after"] == {
        "accepted": True,
        "reason": None,
        "resyncs": 1,
        "state": "SAFE",
    }


def test_vectors_fault_codes_wilson(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["fault_codes"] == {
        "route_leak": "E301",
        "route_loss": "E307",
        "priority_inversion": "E401",
        "route_table_integrity_error": "E404",
    }
    assert vec["wilson"]["zero_n600"] == [0.0, 0.6362]
    assert vec["wilson"]["full_n200"] == [98.1155, 100.0]


def test_vectors_replay(run: dict[str, Any]) -> None:
    rp = run["vectors"]["replay"]
    assert rp["scenario"] == "route_poison_steer_to_body"
    assert rp["seed"] == 20261297824214
    assert rp["equal"] is True
    assert rp["digest_a"] == rp["digest_b"]
    assert len(rp["digest_a"]) == 64


def test_run_trace_first_events(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["first_fault"] == {
        "t": 303,
        "kind": "fault",
        "port": "BODY",
        "detail": "route_leak",
    }
    assert trace["first_gw_fault"] == {
        "t": 325,
        "kind": "gw_fault",
        "port": "-",
        "detail": "route_table_integrity_error",
    }
    assert trace["first_audit"] == {
        "t": 325,
        "kind": "audit",
        "port": "-",
        "detail": "MISMATCH",
    }


def test_run_trace_counts(run: dict[str, Any]) -> None:
    events = run["vectors"]["trace"]["events"]
    assert len(events) == 105
    assert sorted({ev["kind"] for ev in events}) == [
        "audit",
        "fault",
        "gw_fault",
        "state",
        "timeout",
    ]
    adas_states = [
        [ev["t"], ev["detail"]]
        for ev in events
        if ev["kind"] == "state" and ev["port"] == "ADAS"
    ]
    assert adas_states == [[323, "SAFE"], [351, "NOMINAL"]]
    audit_times = [ev["t"] for ev in events if ev["kind"] == "audit"]
    assert audit_times == [325, 375, 425, 475, 525, 575]


def test_run_trace_sorted(run: dict[str, Any]) -> None:
    times = [ev["t"] for ev in run["vectors"]["trace"]["events"]]
    assert times == sorted(times)


# ── 게이트 ───────────────────────────────────────────────────────────────────
def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 703
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups == {
        "model": {"total": 109, "passed": 109},
        "normal": {"total": 85, "passed": 85},
        "scenario": {"total": 365, "passed": 365},
        "contract": {"total": 127, "passed": 127},
        "replay": {"total": 17, "passed": 17},
    }


def test_gate_check_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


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
            "passed": 703,
            "total": 703,
            "failed": 0,
            "verdict": "PASS",
            "groups": groups,
        },
    }
    text = G.render_text(gate)
    assert "PASS (703/703)" in text
    assert "정상 3갈래 × 200회: 오탐 0/600" in text
    assert "탐지 2400/2400 (100.0 %)" in text


def test_gate_contract_matches_run(run: dict[str, Any]) -> None:
    assert set(G.SCENARIO_CONTRACT) == set(run["scenario_order"])
    assert G.TOTALS_CONTRACT["detected"] == 2400
    assert G.VECTOR_CONTRACT["pdu"]["crc_hex"] == "7407"
    assert G.NORMAL_CONTRACT["trials"] == 600
    assert G.THRESHOLD_CONTRACT["message_timeout_ms"] == 30
    assert G.META_CONTRACT["base_seed"] == 20261237
    assert G.REPLAY_CONTRACT["seed"] == 20261297824214


def test_gate_contract_fields_complete() -> None:
    for key, spec in M.SCENARIO_BY_KEY.items():
        meta = G.META_CONTRACT["scenario_meta"][key]
        assert meta["detect_expected"] == spec.detect_expected
        assert meta["limitation"] == spec.limitation
        assert meta["fault_start_ms"] == spec.fault_start_ms
        assert meta["fault_end_ms"] == spec.fault_end_ms


def test_gate_leaf_checks_helper() -> None:
    checks: list[dict[str, Any]] = []
    G._leaf_checks(
        checks,
        "model",
        "demo",
        {"a": 1, "b": {"c": "x"}},
        {"a": 1, "b": {"c": "y"}},
    )
    assert [c["id"] for c in checks] == ["demo.a", "demo.b.c"]
    assert [c["ok"] for c in checks] == [True, False]


def test_gate_evaluate_detects_tamper(run: dict[str, Any]) -> None:
    tampered = dict(run)
    tampered["totals"] = dict(run["totals"])
    tampered["totals"]["detected"] = 2399
    checks = G.evaluate(tampered)
    assert any(not c["ok"] for c in checks)
