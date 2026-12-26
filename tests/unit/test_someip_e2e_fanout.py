"""차량 SW QA #13 — SOME/IP E2E 보호·다중 컨슈머 팬아웃 결함 주입 단위 테스트.

프로토콜 모델(CRC-32 · 동역학 12바이트 · E2E 헤더 · SOME/IP 통지 · E2E 수신기 ·
팬아웃 라우터 · 팬아웃 감독관), 시뮬레이션(정상 3갈래 · 시나리오 12종 + 한계 1종 ·
대조 오탐), 게이트(676검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.someip_e2e_fanout import e2e_fanout as P
from experiments.vehicle_sw.someip_e2e_fanout import fanout_sim as M
from experiments.vehicle_sw.someip_e2e_fanout import gate_fanout13 as G
from experiments.vehicle_sw.someip_e2e_fanout.e2e_fanout import (
    BASE_SEED,
    COUNTER_MOD,
    DATA_ID_DYNAMICS,
    DATA_ID_OTHER,
    DATA_LEN,
    E2E_HEADER_LEN,
    E2E_PAYLOAD_LEN,
    EVENT_TIMEOUT_MS,
    HEAL_VALID_FRAMES,
    MAX_DELTA_COUNTER,
    NOTIFICATION_LEN,
    PORT_LOSS_EXPECTED,
    PORT_LOSS_MIN_COUNT,
    PORT_LOSS_WINDOW_MS,
    PORT_NAMES,
    RESYNC_AFTER_ERRORS,
    ROUTER_BASE_DELAY_MS,
    ROUTER_PORT_CAPACITY,
    SAFE_ERROR_THRESHOLD,
    SOMEIP_HEADER_LEN,
    SOMEIP_MESSAGE_ID_DYNAMICS,
    SOMEIP_MESSAGE_ID_OTHER,
    SUPERVISOR_SESSION_SETTLE_MS,
    ConsumerState,
    DynamicsData,
    E2eReceiver,
    FanoutRouter,
    FanoutSupervisor,
    crc32_iso_hdlc,
    decode_dynamics,
    decode_e2e_payload,
    decode_notification,
    dynamics_in_range,
    encode_dynamics,
    encode_e2e_payload,
    encode_notification,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 36초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _data(
    speed_kmh: float = 60.0,
    *,
    yaw_raw: int = -1200,
    accel_raw: int = 250,
    brake_pct: int = 12,
    gear: int = 3,
    tick: int = 1000,
) -> DynamicsData:
    return DynamicsData(
        speed_raw=int(round(speed_kmh * 100)),
        yaw_raw=yaw_raw,
        accel_raw=accel_raw,
        brake_pct=brake_pct,
        gear=gear,
        flags=0,
        sample_tick=tick,
    )


def _frame(
    counter: int,
    *,
    data_id: int = DATA_ID_DYNAMICS,
    data: DynamicsData | None = None,
    flip: bool = False,
    session: int = 7,
    message_id: int = SOMEIP_MESSAGE_ID_DYNAMICS,
    truncate: bool = False,
) -> bytes:
    payload = encode_e2e_payload(
        data_id, counter, encode_dynamics(data or _data())
    )
    frame = encode_notification(session, payload, message_id=message_id)
    if flip:
        frame = M.flip_speed_bit(frame)
    if truncate:
        frame = M.truncate_payload(frame)
    return frame


def _rx(
    *,
    e2e_enabled: bool = True,
    expected_data_id: int = DATA_ID_DYNAMICS,
    subscribe: bool = True,
) -> E2eReceiver:
    receiver = E2eReceiver(
        "T", e2e_enabled=e2e_enabled, expected_data_id=expected_data_id
    )
    if subscribe:
        receiver.subscribe(0)
    return receiver


# ── 상수 · 임계 ──────────────────────────────────────────────────────────────
def test_base_seed_is_next_after_cross_domain() -> None:
    assert BASE_SEED == 20261236


def test_port_names() -> None:
    assert PORT_NAMES == ("A", "B", "C")


def test_threshold_order() -> None:
    assert 0 < ROUTER_BASE_DELAY_MS < MAX_DELTA_COUNTER
    assert MAX_DELTA_COUNTER <= SAFE_ERROR_THRESHOLD < RESYNC_AFTER_ERRORS
    assert HEAL_VALID_FRAMES == 3
    assert EVENT_TIMEOUT_MS == 60
    assert SUPERVISOR_SESSION_SETTLE_MS == 30


def test_port_loss_thresholds() -> None:
    assert PORT_LOSS_WINDOW_MS == 100
    assert PORT_LOSS_EXPECTED == 10
    assert PORT_LOSS_MIN_COUNT == 5
    assert ROUTER_PORT_CAPACITY == 8


def test_packet_lengths() -> None:
    assert DATA_LEN == 12
    assert E2E_HEADER_LEN == 8
    assert E2E_PAYLOAD_LEN == 20
    assert SOMEIP_HEADER_LEN == 16
    assert NOTIFICATION_LEN == 36
    assert COUNTER_MOD == 65536


def test_ids() -> None:
    assert DATA_ID_DYNAMICS == 0x1A13
    assert DATA_ID_OTHER == 0x1A14
    assert SOMEIP_MESSAGE_ID_DYNAMICS == 0x12348001
    assert SOMEIP_MESSAGE_ID_OTHER == 0x12348002


def test_range_ordering() -> None:
    assert P.SPEED_MIN_KMH < P.SPEED_MAX_KMH
    assert P.YAW_RATE_MIN_DPS < 0 < P.YAW_RATE_MAX_DPS
    assert P.ACCEL_MIN_G < 0 < P.ACCEL_MAX_G
    assert P.BRAKE_MIN_PCT < P.BRAKE_MAX_PCT
    assert P.GEAR_MIN < P.GEAR_MAX


def test_fault_codes_table() -> None:
    codes = list(P.FAULT_CODES.values())
    assert len(codes) == 11
    assert len(set(codes)) == 11
    assert P.FAULT_CODES["e2e_data_id_mismatch"] == 0xE101
    assert P.FAULT_CODES["e2e_crc_error"] == 0xE102
    assert P.FAULT_CODES["e2e_sequence_error"] == 0xE103
    assert P.FAULT_CODES["e2e_repeated_counter"] == 0xE104
    assert P.FAULT_CODES["e2e_length_error"] == 0xE105
    assert P.FAULT_CODES["e2e_timeout"] == 0xE106
    assert P.FAULT_CODES["plausibility_range_error"] == 0xE107
    assert P.FAULT_CODES["fanout_split_verdict"] == 0xE201
    assert P.FAULT_CODES["fanout_value_divergence"] == 0xE202
    assert P.FAULT_CODES["fanout_port_loss"] == 0xE203
    assert P.FAULT_CODES["fanout_port_queue_overflow"] == 0xE204


def test_fault_code_hex() -> None:
    assert P.fault_code_hex("e2e_crc_error") == "E102"
    assert P.fault_code_hex("fanout_value_divergence") == "E202"


def test_fault_labels_cover_codes() -> None:
    assert set(P.FAULT_LABELS) == set(P.FAULT_CODES)


def test_consumer_states() -> None:
    assert [str(s) for s in ConsumerState] == ["NOMINAL", "WARN", "SAFE"]


def test_normal_families() -> None:
    assert len(M.NORMAL_FAMILIES) == 3
    assert set(M.NORMAL_FAMILIES) == set(M.NORMAL_FAMILY_LABELS)


def test_scenario_specs_thirteen() -> None:
    assert len(M.SCENARIO_SPECS) == 13
    assert len(M.SCENARIO_BY_KEY) == 13
    assert M.SCENARIO_ORDER == tuple(s.key for s in M.SCENARIO_SPECS)
    assert sum(1 for s in M.SCENARIO_SPECS if s.limitation) == 1
    assert sum(1 for s in M.SCENARIO_SPECS if s.detect_expected) == 12


def test_reason_label() -> None:
    assert M.reason_label("A:e2e_crc_error") == "A: E2E CRC-32 불일치"
    assert (
        M.reason_label("supervisor:fanout_port_loss")
        == "감독관: 포트 유실(100 ms 창 50 % 미만)"
    )
    assert M.reason_label("B:unknown_kind") == "B: unknown_kind"


# ── CRC-32/ISO-HDLC ──────────────────────────────────────────────────────────
def test_crc32_check_value() -> None:
    assert crc32_iso_hdlc(b"123456789") == 0xCBF43926


def test_crc32_empty() -> None:
    assert crc32_iso_hdlc(b"") == 0x00000000


def test_crc32_a() -> None:
    assert crc32_iso_hdlc(b"a") == 0xE8B7BE43


def test_crc32_deterministic() -> None:
    assert crc32_iso_hdlc(b"vehicle") == crc32_iso_hdlc(b"vehicle")


@pytest.mark.parametrize("pos", [0, 1, 5, 11, 23, 35])
def test_crc32_detects_single_bit_flip(pos: int) -> None:
    frame = _frame(5)
    flipped = bytearray(frame)
    flipped[pos] ^= 0x01
    assert crc32_iso_hdlc(bytes(flipped)) != crc32_iso_hdlc(frame)


# ── 동역학 데이터 ────────────────────────────────────────────────────────────
def test_dynamics_vector() -> None:
    data = DynamicsData(6000, -1200, 250, 12, 3, 0, 1000, 0)
    assert encode_dynamics(data).hex().upper() == "1770FB5000FA0C030003E800"


def test_dynamics_roundtrip() -> None:
    data = DynamicsData(6000, -1200, 250, 12, 3, 1, 1000, 0)
    assert decode_dynamics(encode_dynamics(data)) == data


def test_dynamics_properties() -> None:
    data = DynamicsData(6000, -1200, 250, 12, 3, 0, 1000, 0)
    assert data.speed_kmh == 60.0
    assert data.yaw_rate_dps == -12.0
    assert data.accel_g == 0.25


def test_dynamics_decode_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        decode_dynamics(b"\x00" * (DATA_LEN - 1))


def test_dynamics_in_range_true() -> None:
    assert dynamics_in_range(_data(60.0)) is True


@pytest.mark.parametrize(
    "data",
    [
        _data(400.0),
        DynamicsData(0, 30001, 0, 0, 3, 0, 0, 0),
        DynamicsData(0, 0, 6001, 0, 3, 0, 0, 0),
        DynamicsData(0, 0, 0, 101, 3, 0, 0, 0),
        DynamicsData(0, 0, 0, 0, 5, 0, 0, 0),
    ],
)
def test_dynamics_out_of_range(data: DynamicsData) -> None:
    assert dynamics_in_range(data) is False


@pytest.mark.parametrize(
    "data",
    [
        DynamicsData(30000, 30000, -6000, 100, 4, 0, 0, 0),
        DynamicsData(0, -30000, 6000, 0, 0, 0, 0, 0),
    ],
)
def test_dynamics_boundaries_in_range(data: DynamicsData) -> None:
    assert dynamics_in_range(data) is True


# ── E2E 페이로드 ─────────────────────────────────────────────────────────────
def _e2e_bytes(counter: int = 5) -> bytes:
    return encode_e2e_payload(
        DATA_ID_DYNAMICS, counter, encode_dynamics(_data(60.0))
    )


def test_e2e_vector_hex() -> None:
    raw = encode_e2e_payload(
        DATA_ID_DYNAMICS,
        5,
        encode_dynamics(DynamicsData(6000, -1200, 250, 12, 3, 0, 1000, 0)),
    )
    assert raw.hex().upper() == "1A130005CECEF1DB1770FB5000FA0C030003E800"
    assert raw[:E2E_HEADER_LEN].hex().upper() == "1A130005CECEF1DB"


def test_e2e_length() -> None:
    assert len(_e2e_bytes()) == E2E_PAYLOAD_LEN


def test_e2e_decode_fields() -> None:
    decoded = decode_e2e_payload(_e2e_bytes(5))
    assert decoded.data_id == DATA_ID_DYNAMICS
    assert decoded.counter == 5
    assert decoded.crc == 3469668827
    assert decoded.crc_ok is True
    assert decoded.header_hex == "1A130005CECEF1DB"


def test_e2e_header_hex_property() -> None:
    assert decode_e2e_payload(_e2e_bytes(1)).header_hex.startswith("1A130001")


def test_e2e_encode_wrong_data_length_raises() -> None:
    with pytest.raises(ValueError):
        encode_e2e_payload(DATA_ID_DYNAMICS, 1, b"\x00" * (DATA_LEN - 1))


def test_e2e_decode_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        decode_e2e_payload(_e2e_bytes()[:-1])


def test_e2e_flip_breaks_crc() -> None:
    flipped = bytearray(_e2e_bytes(5))
    flipped[E2E_HEADER_LEN] ^= 0x04
    assert decode_e2e_payload(bytes(flipped)).crc_ok is False


def test_e2e_counter_masked() -> None:
    assert decode_e2e_payload(_e2e_bytes(COUNTER_MOD + 7)).counter == 7


def test_e2e_data_id_change_breaks_crc() -> None:
    swapped = bytearray(_e2e_bytes(5))
    swapped[1] ^= 0x01
    decoded = decode_e2e_payload(bytes(swapped))
    assert decoded.data_id != DATA_ID_DYNAMICS
    assert decoded.crc_ok is False


# ── SOME/IP 통지 ─────────────────────────────────────────────────────────────
def test_someip_vector_hex() -> None:
    frame = encode_notification(7, _e2e_bytes(5))
    expected = (
        "123480010000001C0021000701010200"
        "1A130005CECEF1DB1770FB5000FA0C030003E800"
    )
    assert frame.hex().upper() == expected
    assert len(frame) == NOTIFICATION_LEN


def test_someip_header_hex() -> None:
    frame = encode_notification(7, _e2e_bytes(5))
    assert frame[:SOMEIP_HEADER_LEN].hex().upper() == "123480010000001C0021000701010200"


def test_someip_decode_fields() -> None:
    note = decode_notification(encode_notification(7, _e2e_bytes(5)))
    assert note.message_id == SOMEIP_MESSAGE_ID_DYNAMICS
    assert note.length == 28
    assert note.client_id == 0x0021
    assert note.session_id == 7
    assert note.protocol_version == 1
    assert note.interface_version == 1
    assert note.message_type == 0x02
    assert note.return_code == 0x00


def test_someip_payload_roundtrip() -> None:
    raw = _e2e_bytes(5)
    note = decode_notification(encode_notification(7, raw))
    assert note.payload == raw


def test_someip_decode_short_raises() -> None:
    with pytest.raises(ValueError):
        decode_notification(b"\x00" * (SOMEIP_HEADER_LEN - 1))


def test_someip_other_message_id() -> None:
    frame = encode_notification(
        3, _e2e_bytes(1), message_id=SOMEIP_MESSAGE_ID_OTHER
    )
    assert decode_notification(frame).message_id == SOMEIP_MESSAGE_ID_OTHER


def test_flip_speed_bit_vector() -> None:
    frame = encode_notification(7, _e2e_bytes(5))
    flipped = M.flip_speed_bit(frame)
    assert len(flipped) == NOTIFICATION_LEN
    assert flipped != frame
    assert frame == encode_notification(7, _e2e_bytes(5))
    payload = decode_notification(flipped).payload
    decoded = decode_e2e_payload(payload)
    assert decoded.crc_ok is False
    assert decoded.data_id == DATA_ID_DYNAMICS
    assert decode_dynamics(decoded.data).speed_raw == 4976


def test_flip_speed_bit_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        M.flip_speed_bit(b"\x00" * 10)


def test_truncate_payload_layout() -> None:
    frame = encode_notification(7, _e2e_bytes(5))
    cut = M.truncate_payload(frame)
    assert len(cut) == 32
    note = decode_notification(cut)
    assert note.length == 24
    assert len(note.payload) == 16


def test_truncate_payload_wrong_length_raises() -> None:
    with pytest.raises(ValueError):
        M.truncate_payload(b"\x00" * 10)


# ── E2eReceiver ──────────────────────────────────────────────────────────────
def test_receiver_initial_state() -> None:
    rx = _rx()
    assert rx.state is ConsumerState.NOMINAL
    assert rx.last_counter is None
    assert rx.consecutive_errors == 0


def test_receiver_first_frame_accepted() -> None:
    rx = _rx()
    out = rx.receive(10, _frame(1234))
    assert out.accepted is True
    assert out.reason is None
    assert rx.last_counter == 1234
    assert rx.accepted_count == 1


def test_receiver_sequential_accepted() -> None:
    rx = _rx()
    for idx, counter in enumerate((100, 101, 102)):
        assert rx.receive(10 + idx, _frame(counter)).accepted is True
    assert rx.consecutive_errors == 0


def test_receiver_delta2_tolerated() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    out = rx.receive(20, _frame(102))
    assert out.accepted is True
    assert rx.tolerated_gaps == 1
    assert rx.last_counter == 102


def test_receiver_repeated_counter_warn() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    out = rx.receive(20, _frame(100))
    assert out.accepted is False
    assert out.reason == "e2e_repeated_counter"
    assert rx.state is ConsumerState.WARN
    assert rx.last_counter == 100
    assert rx.fault_counts["e2e_repeated_counter"] == 1


def test_receiver_repeat_then_good_heals() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    rx.receive(20, _frame(100))
    out = rx.receive(30, _frame(101))
    assert out.accepted is True
    assert rx.state is ConsumerState.NOMINAL


def test_receiver_delta3_is_sequence_error() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    out = rx.receive(20, _frame(103))
    assert out.accepted is False
    assert out.reason == "e2e_sequence_error"
    assert rx.state is ConsumerState.WARN
    assert rx.last_counter == 100


def test_receiver_second_sequence_error_safe() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    rx.receive(20, _frame(103))
    rx.receive(30, _frame(106))
    assert rx.state is ConsumerState.SAFE
    assert rx.consecutive_errors == 2
    assert rx.resyncs == 0


def test_receiver_third_sequence_error_resyncs() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    rx.receive(20, _frame(103))
    rx.receive(30, _frame(106))
    out = rx.receive(40, _frame(109))
    assert out.accepted is False
    assert rx.resyncs == 1
    assert rx.last_counter == 109


def test_receiver_resync_then_accepts_next() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    for idx, counter in enumerate((103, 106, 109)):
        rx.receive(20 + idx * 10, _frame(counter))
    assert rx.receive(50, _frame(110)).accepted is True
    assert rx.state is ConsumerState.SAFE
    assert rx.valid_streak == 1


def test_receiver_heal_after_three_valid() -> None:
    rx = _rx()
    rx.receive(10, _frame(100))
    rx.receive(20, _frame(103))
    rx.receive(30, _frame(106))
    rx.receive(40, _frame(109))
    rx.receive(50, _frame(110))
    rx.receive(60, _frame(111))
    assert rx.state is ConsumerState.SAFE
    rx.receive(70, _frame(112))
    assert rx.state is ConsumerState.NOMINAL
    assert rx.valid_streak == 3


def test_receiver_counter_wrap_accepted() -> None:
    rx = _rx()
    assert rx.receive(10, _frame(65535)).accepted is True
    out = rx.receive(20, _frame(0))
    assert out.accepted is True
    assert rx.last_counter == 0


def test_receiver_backward_counter_is_sequence_error() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    out = rx.receive(20, _frame(4))
    assert out.reason == "e2e_sequence_error"


def test_receiver_data_id_mismatch() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    out = rx.receive(20, _frame(6, data_id=DATA_ID_OTHER))
    assert out.accepted is False
    assert out.reason == "e2e_data_id_mismatch"
    assert rx.state is ConsumerState.WARN
    assert rx.last_counter == 5


def test_receiver_expected_data_id_mismatch() -> None:
    rx = _rx(expected_data_id=DATA_ID_OTHER)
    out = rx.receive(10, _frame(5))
    assert out.reason == "e2e_data_id_mismatch"


def test_receiver_crc_error() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    out = rx.receive(20, _frame(6, flip=True))
    assert out.accepted is False
    assert out.reason == "e2e_crc_error"
    assert rx.last_counter == 5


def test_receiver_two_crc_errors_safe() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    rx.receive(20, _frame(6, flip=True))
    rx.receive(30, _frame(7, flip=True))
    assert rx.state is ConsumerState.SAFE


def test_receiver_length_error() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    out = rx.receive(20, _frame(6, truncate=True))
    assert out.reason == "e2e_length_error"


def test_receiver_short_raw_is_length_error() -> None:
    rx = _rx()
    out = rx.receive(10, b"\x00" * 4)
    assert out.reason == "e2e_length_error"
    assert out.session_id == -1


def test_receiver_other_message_id_ignored() -> None:
    rx = _rx()
    out = rx.receive(10, _frame(5, message_id=SOMEIP_MESSAGE_ID_OTHER))
    assert out.ignored is True
    assert out.accepted is False
    assert rx.ignored_count == 1
    assert rx.state is ConsumerState.NOMINAL
    assert rx.last_counter is None


def test_receiver_plausibility_range_error() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    out = rx.receive(20, _frame(6, data=_data(400.0)))
    assert out.accepted is False
    assert out.reason == "plausibility_range_error"
    assert rx.last_counter == 6


def test_receiver_e2e_disabled_accepts_flipped() -> None:
    rx = _rx(e2e_enabled=False)
    out = rx.receive(10, _frame(5, flip=True))
    assert out.accepted is True
    assert out.speed_raw == 4976


def test_receiver_e2e_disabled_skips_sequence() -> None:
    rx = _rx(e2e_enabled=False)
    assert rx.receive(10, _frame(5)).accepted is True
    assert rx.receive(20, _frame(5)).accepted is True
    assert rx.receive(30, _frame(900)).accepted is True
    assert rx.fault_counts == {}


def test_receiver_e2e_disabled_keeps_plausibility() -> None:
    rx = _rx(e2e_enabled=False)
    out = rx.receive(10, _frame(5, data=_data(400.0)))
    assert out.reason == "plausibility_range_error"


def test_receiver_timeout_boundary_59_60() -> None:
    rx = _rx()
    rx.receive(10, _frame(1))
    rx.step(69)
    assert rx.state is ConsumerState.NOMINAL
    assert rx.fault_counts == {}
    rx.step(70)
    assert rx.state is ConsumerState.SAFE
    assert rx.fault_counts["e2e_timeout"] == 1


def test_receiver_timeout_recorded_once() -> None:
    rx = _rx()
    rx.receive(10, _frame(1))
    for t in range(70, 100):
        rx.step(t)
    assert rx.fault_counts["e2e_timeout"] == 1
    assert rx.state is ConsumerState.SAFE


def test_receiver_timeout_latch_clears_on_receive() -> None:
    rx = _rx()
    rx.receive(10, _frame(1))
    rx.step(70)
    rx.receive(80, _frame(2))
    assert rx.timeout_latched is False
    rx.step(139)
    assert rx.fault_counts["e2e_timeout"] == 1
    rx.step(140)
    assert rx.fault_counts["e2e_timeout"] == 2


def test_receiver_heals_after_timeout() -> None:
    rx = _rx()
    rx.receive(10, _frame(1))
    rx.step(70)
    rx.receive(80, _frame(2))
    rx.receive(90, _frame(3))
    assert rx.state is ConsumerState.SAFE
    rx.receive(100, _frame(4))
    assert rx.state is ConsumerState.NOMINAL


def test_receiver_unsubscribed_no_timeout() -> None:
    rx = _rx()
    rx.unsubscribe()
    for t in range(0, 200):
        rx.step(t)
    assert rx.fault_counts == {}
    assert rx.state is ConsumerState.NOMINAL


def test_receiver_subscribed_since_starts_timeout() -> None:
    rx = _rx(subscribe=False)
    rx.subscribe(300)
    rx.step(359)
    assert rx.state is ConsumerState.NOMINAL
    rx.step(360)
    assert rx.state is ConsumerState.SAFE


def test_receiver_load_counter_snapshot() -> None:
    rx = _rx()
    rx.load_counter_snapshot(COUNTER_MOD + 12)
    assert rx.last_counter == 12
    out = rx.receive(10, _frame(20))
    assert out.reason == "e2e_sequence_error"


def test_receiver_fault_log_records() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    rx.receive(20, _frame(5))
    assert rx.fault_log == [(20, "e2e_repeated_counter")]
    assert rx.fault_times == {"e2e_repeated_counter": 20}


def test_receiver_rejected_count() -> None:
    rx = _rx()
    rx.receive(10, _frame(5))
    rx.receive(20, _frame(6, flip=True))
    rx.receive(30, _frame(7, data_id=DATA_ID_OTHER))
    assert rx.rejected_count == 2
    assert rx.accepted_count == 1


def test_receiver_last_accepted_tracks() -> None:
    rx = _rx()
    rx.receive(10, _frame(5, data=_data(61.0)))
    assert rx.last_accepted is not None
    assert rx.last_accepted.speed_kmh == 61.0
    rx.receive(20, _frame(6, flip=True))
    assert rx.last_accepted is not None
    assert rx.last_accepted.speed_kmh == 61.0


# ── FanoutRouter ─────────────────────────────────────────────────────────────
def test_router_enqueue_delivers_after_delay() -> None:
    router = FanoutRouter()
    assert router.enqueue("A", 10, 1, b"x") is True
    assert router.pop_due("A", 10) == []
    due = router.pop_due("A", 11)
    assert len(due) == 1
    assert due[0].payload == b"x"
    assert due[0].session_id == 1
    assert due[0].published_at == 10


def test_router_capacity_eight() -> None:
    router = FanoutRouter()
    for idx in range(ROUTER_PORT_CAPACITY):
        assert router.enqueue("B", idx, idx, b"x") is True
    assert router.enqueue("B", 99, 99, b"x") is False
    assert router.overflow_counts["B"] == 1
    assert router.enqueued_counts["B"] == ROUTER_PORT_CAPACITY
    assert router.max_depth["B"] == ROUTER_PORT_CAPACITY


def test_router_ports_independent() -> None:
    router = FanoutRouter()
    for idx in range(ROUTER_PORT_CAPACITY):
        router.enqueue("A", idx, idx, b"x")
    assert router.enqueue("A", 99, 99, b"x") is False
    assert router.enqueue("B", 99, 99, b"y") is True
    assert router.overflow_counts["B"] == 0
    assert router.overflow_counts["A"] == 1


def test_router_pop_due_max_one_per_tick() -> None:
    router = FanoutRouter()
    for idx in range(3):
        router.enqueue("C", 0, idx, b"x", delay_ms=1)
    assert len(router.pop_due("C", 5)) == 1
    assert len(router.pop_due("C", 5)) == 1
    assert len(router.pop_due("C", 5)) == 1
    assert router.pop_due("C", 5) == []


def test_router_pop_due_unlimited() -> None:
    router = FanoutRouter()
    for idx in range(3):
        router.enqueue("C", 0, idx, b"x", delay_ms=1)
    assert len(router.pop_due("C", 5, max_items=None)) == 3


def test_router_delivered_counts() -> None:
    router = FanoutRouter()
    router.enqueue("A", 0, 1, b"x")
    router.pop_due("A", 1)
    router.pop_due("A", 2)
    assert router.delivered_counts["A"] == 1


def test_router_depth_and_drain() -> None:
    router = FanoutRouter()
    for idx in range(4):
        router.enqueue("A", 0, idx, b"x", delay_ms=1)
    assert router.depth("A") == 4
    router.pop_due("A", 1)
    assert router.depth("A") == 3


def test_router_pause_boundaries() -> None:
    router = FanoutRouter()
    router.set_pause("C", 300, 430)
    assert router.is_paused("C", 299) is False
    assert router.is_paused("C", 300) is True
    assert router.is_paused("C", 429) is True
    assert router.is_paused("C", 430) is False
    assert router.is_paused("A", 300) is False


def test_router_payloads_are_independent_objects() -> None:
    router = FanoutRouter()
    payload = bytearray(b"abc")
    router.enqueue("A", 0, 1, bytes(payload))
    payload[0] = ord("z")
    due = router.pop_due("A", 1)
    assert due[0].payload == b"abc"


def test_router_custom_delay() -> None:
    router = FanoutRouter()
    router.enqueue("A", 0, 1, b"x", delay_ms=6)
    assert router.pop_due("A", 5) == []
    assert len(router.pop_due("A", 6)) == 1


def test_router_default_ports() -> None:
    router = FanoutRouter()
    assert router.ports == PORT_NAMES
    assert set(router.queues) == set(PORT_NAMES)


# ── FanoutSupervisor ─────────────────────────────────────────────────────────
def _outcome(
    accepted: bool,
    speed_raw: int | None = None,
    reason: str | None = None,
    *,
    ignored: bool = False,
) -> P.CheckOutcome:
    return P.CheckOutcome(
        accepted=accepted,
        reason=reason,
        speed_raw=speed_raw,
        data=None,
        session_id=1,
        counter=1,
        ignored=ignored,
    )


def _sup() -> FanoutSupervisor:
    sup = FanoutSupervisor()
    for port in PORT_NAMES:
        sup.set_subscription(port, True, 0)
    return sup


def test_supervisor_all_accept_same_value_clean() -> None:
    sup = _sup()
    for port in PORT_NAMES:
        sup.record_verdict(1, port, _outcome(True, 6000), 10)
    sup.step(40)
    assert sup.fault_counts == {}
    assert sup.closed_sessions == 1


def test_supervisor_session_not_closed_before_settle() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.step(39)
    assert sup.open_sessions
    sup.step(40)
    assert not sup.open_sessions


def test_supervisor_split_verdict() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(False, None, "e2e_crc_error"), 10)
    sup.record_verdict(1, "B", _outcome(True, 6000), 10)
    sup.record_verdict(1, "C", _outcome(True, 6000), 10)
    sup.step(40)
    assert sup.fault_counts["fanout_split_verdict"] == 1
    assert sup.split_sessions == [1]
    assert sup.fault_times["fanout_split_verdict"] == 40


def test_supervisor_all_reject_no_split() -> None:
    sup = _sup()
    for port in PORT_NAMES:
        sup.record_verdict(1, port, _outcome(False, None, "e2e_crc_error"), 10)
    sup.step(40)
    assert sup.fault_counts == {}


def test_supervisor_all_accept_no_split() -> None:
    sup = _sup()
    for port in PORT_NAMES:
        sup.record_verdict(1, port, _outcome(True, 6000), 10)
    sup.step(40)
    assert sup.split_sessions == []


def test_supervisor_value_divergence_majority() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.record_verdict(1, "B", _outcome(True, 6000), 10)
    sup.record_verdict(1, "C", _outcome(True, 4976), 10)
    sup.step(40)
    assert sup.fault_counts["fanout_value_divergence"] == 1
    assert sup.divergent_applied == {"A": 0, "B": 0, "C": 1}
    assert sup.divergence_sessions == [1]


def test_supervisor_divergence_and_split_together() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.record_verdict(1, "B", _outcome(True, 4976), 10)
    sup.record_verdict(1, "C", _outcome(False, None, "e2e_crc_error"), 10)
    sup.step(40)
    assert sup.fault_counts["fanout_split_verdict"] == 1
    assert sup.fault_counts["fanout_value_divergence"] == 1
    assert sup.divergent_applied == {"A": 1, "B": 0, "C": 0}


def test_supervisor_majority_tie_break_deterministic() -> None:
    assert FanoutSupervisor._majority_value([6000, 4976]) == 4976
    assert FanoutSupervisor._majority_value([4976, 6000]) == 4976
    assert FanoutSupervisor._majority_value([6000, 6000, 4976]) == 6000


def test_supervisor_late_verdict_counted() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.step(40)
    sup.record_verdict(1, "B", _outcome(True, 6000), 50)
    assert sup.late_verdicts == 1
    assert sup.verdicts_recorded == 1


def test_supervisor_ignored_not_recorded() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(False, ignored=True), 10)
    assert sup.open_sessions == {}
    assert sup.verdicts_recorded == 0


def test_supervisor_final_flush() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.step(12, final=True)
    assert sup.closed_sessions == 1
    assert sup.closed_ids == {1}


def test_supervisor_port_loss_detected() -> None:
    sup = FanoutSupervisor()
    sup.set_subscription("B", True, 0)
    for t in range(1, 4):
        sup.record_delivery("B", t)
    for t in range(1, 150):
        sup.step(t)
    assert sup.fault_counts.get("fanout_port_loss") == 1
    assert sup.loss_events["B"] == 1
    assert sup.loss_active["B"] is True


def test_supervisor_port_loss_absent_at_threshold() -> None:
    sup = FanoutSupervisor()
    sup.set_subscription("B", True, 0)
    for idx in range(PORT_LOSS_MIN_COUNT):
        sup.record_delivery("B", 10 + idx)
    for t in range(100, 105):
        sup.step(t)
    assert sup.fault_counts.get("fanout_port_loss") is None


def test_supervisor_port_loss_recovers() -> None:
    sup = FanoutSupervisor()
    sup.set_subscription("B", True, 0)
    for t in range(1, 4):
        sup.record_delivery("B", t)
    for t in range(1, 150):
        sup.step(t)
    assert sup.loss_active["B"] is True
    for idx in range(PORT_LOSS_MIN_COUNT):
        sup.record_delivery("B", 150 + idx)
    sup.step(154)
    assert sup.loss_active["B"] is False


def test_supervisor_loss_exempt_before_window() -> None:
    sup = _sup()
    for t in range(0, 99):
        sup.step(t)
    assert sup.fault_counts == {}


def test_supervisor_unsubscribed_port_exempt() -> None:
    sup = FanoutSupervisor()
    sup.set_subscription("C", False, 0)
    for t in range(0, 300):
        sup.step(t)
    assert sup.fault_counts == {}
    assert sup.loss_active["C"] is False


def test_supervisor_subscription_restarts_window() -> None:
    sup = FanoutSupervisor()
    sup.set_subscription("C", True, 300)
    for t in range(300, 399):
        sup.step(t)
    assert sup.fault_counts == {}
    sup.step(400)
    assert sup.fault_counts["fanout_port_loss"] == 1


def test_supervisor_queue_overflow_recorded() -> None:
    sup = _sup()
    sup.note_queue_overflow("C", 380)
    assert sup.fault_counts["fanout_port_queue_overflow"] == 1
    assert sup.fault_times["fanout_port_queue_overflow"] == 380


def test_supervisor_fault_time_first_only() -> None:
    sup = _sup()
    sup.note_queue_overflow("C", 380)
    sup.note_queue_overflow("C", 390)
    assert sup.fault_counts["fanout_port_queue_overflow"] == 2
    assert sup.fault_times["fanout_port_queue_overflow"] == 380


def test_supervisor_single_accept_no_divergence() -> None:
    sup = _sup()
    sup.record_verdict(1, "A", _outcome(True, 6000), 10)
    sup.step(40)
    assert sup.fault_counts == {}


# ── 시뮬레이션 (개별 시나리오) ───────────────────────────────────────────────
@pytest.mark.parametrize(
    "spec", M.SCENARIO_SPECS, ids=[s.key for s in M.SCENARIO_SPECS]
)
def test_sim_control_clean(spec: M.ScenarioSpec) -> None:
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    control = M.run_control(spec, seed, 0)
    assert control["false_alarm"] is False
    assert control["seen_reasons"] == []


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIO_SPECS if s.detect_expected]
)
def test_sim_trial_zero_detected(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(key), 0)
    result = M.run_trial(spec, seed, 0)
    assert result["detected"] is True
    assert result["isolated"] is True
    assert result["recovered"] is True


def test_sim_limitation_trial_zero_unseen() -> None:
    spec = M.SCENARIO_BY_KEY["provider_scale_bias_valid_e2e"]
    seed = M._trial_seed(BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    result = M.run_trial(spec, seed, 0)
    assert result["detected"] is False
    assert result["seen_reasons"] == []
    assert result["max_value_deviation_pct"] > 2.0


def test_sim_same_seed_same_digest() -> None:
    spec = M.SCENARIO_BY_KEY["port_a_payload_bitflip_crc"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    a = M._simulate(spec, seed, inject=True)
    b = M._simulate(spec, seed, inject=True)
    assert M._digest_of(a) == M._digest_of(b)


def test_sim_different_seed_different_digest() -> None:
    spec = M.SCENARIO_BY_KEY["port_a_payload_bitflip_crc"]
    a = M._simulate(spec, M._trial_seed(BASE_SEED, 0, 0), inject=True)
    b = M._simulate(spec, M._trial_seed(BASE_SEED, 0, 1), inject=True)
    assert M._digest_of(a) != M._digest_of(b)


def test_sim_replay_scenario_seed() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 20261296824211


def test_sim_control_ignores_fault_window() -> None:
    spec = M.SCENARIO_BY_KEY["all_ports_payload_bitflip_crc"]
    seed = M._trial_seed(BASE_SEED, 1, 0)
    raw = M._simulate(spec, seed, inject=False)
    assert raw["seen_reasons"] == []
    assert raw["unsafe_value_applied"] == 0


def test_sim_deterministic_normal() -> None:
    seed = M._normal_seed(BASE_SEED, 0, 0)
    a = M._simulate_normal("normal_nominal_fanout", seed)
    b = M._simulate_normal("normal_nominal_fanout", seed)
    assert a == b


def test_sim_flip_speed_bit_helper_speed() -> None:
    frame = _frame(5)
    flipped = M.flip_speed_bit(frame)
    decoded = decode_e2e_payload(decode_notification(flipped).payload)
    assert decode_dynamics(decoded.data).speed_kmh == 49.76


# ── 정상 3갈래 (전체 실행) ───────────────────────────────────────────────────
def test_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["frames_published"] == 72000
    assert n["accepted_total"] == 201037
    assert n["rejected_total"] == 0
    assert n["ignored_total"] == 0
    assert n["tolerated_drops"] == 600
    assert n["resyncs"] == 0
    assert n["counter_wraps"] == 201
    assert n["drops_injected"] == 600
    assert n["other_event_published"] == 12000
    assert n["loss_events"] == 0
    assert n["max_queue_depth"] == 1
    assert n["max_latency_ms"] == 6
    assert n["reasons"] == []


def test_normal_family_nominal(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_nominal_fanout"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["frames_published_total"] == 24000
    assert fam["accepted_total"] == 71914
    assert fam["accepted_by_port"]["A"] == {
        "median": 120.0,
        "min": 119.0,
        "max": 120.0,
    }
    assert fam["tolerated_gaps_total"] == 0
    assert fam["counter_wraps_total"] == 1
    assert fam["max_latency_ms"] == 2
    assert fam["final_states"] == {p: ["NOMINAL"] for p in PORT_NAMES}


def test_normal_family_jitter_drop_wrap(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_jitter_single_drop_and_wrap"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["accepted_total"] == 71226
    assert fam["accepted_by_port"]["B"] == {
        "median": 119.0,
        "min": 118.0,
        "max": 119.0,
    }
    assert fam["rejected_total"] == 0
    assert fam["tolerated_gaps_total"] == 600
    assert fam["resyncs_total"] == 0
    assert fam["counter_wraps_total"] == 200
    assert fam["drops_injected_total"] == 600
    assert fam["max_latency_ms"] == 6


def test_normal_family_late_join_leave(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]["normal_late_join_and_leave"]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["accepted_total"] == 57897
    assert fam["accepted_by_port"]["A"]["median"] == 120.0
    assert fam["accepted_by_port"]["C"] == {
        "median": 50.0,
        "min": 49.0,
        "max": 50.0,
    }
    assert fam["other_event_published_total"] == 12000
    assert fam["loss_events_total"] == 0
    assert fam["late_verdicts_total"] == 0
    assert fam["rejected_total"] == 0


def test_normal_all_families_zero_false_alarms(run: dict[str, Any]) -> None:
    for fam in run["normal"]["families"].values():
        assert fam["false_alarms"] == 0
        assert fam["rejected_total"] == 0


def test_normal_wilson_upper_matches(run: dict[str, Any]) -> None:
    assert run["normal"]["wilson95_upper_pct"] == M.wilson_upper_pct(0, 600)


# ── 시나리오 (전체 실행) ────────────────────────────────────────────────────
TARGET_KEYS = [
    s.key for s in M.SCENARIO_SPECS if s.detect_expected
]

EXPECTED_FIRST: dict[str, dict[str, float]] = {
    "port_a_payload_bitflip_crc": {"median": 6.0, "min": 1.0, "max": 10.0},
    "all_ports_payload_bitflip_crc": {"median": 5.0, "min": 1.0, "max": 10.0},
    "port_b_router_loss_sequence": {"median": 36.0, "min": 31.0, "max": 40.0},
    "ports_a_c_reorder_sequence": {"median": 16.0, "min": 12.0, "max": 21.0},
    "port_a_duplicate_repeated_counter": {
        "median": 6.0,
        "min": 2.0,
        "max": 11.0,
    },
    "port_c_cross_event_data_id_mismatch": {
        "median": 6.0,
        "min": 1.0,
        "max": 10.0,
    },
    "consumer_b_stale_counter_restore": {
        "median": 105.0,
        "min": 100.0,
        "max": 109.0,
    },
    "provider_restart_counter_reset": {
        "median": 106.0,
        "min": 101.0,
        "max": 110.0,
    },
    "provider_truncated_payload_length": {
        "median": 6.0,
        "min": 1.0,
        "max": 10.0,
    },
    "port_c_slow_consumer_queue_overflow": {
        "median": 55.0,
        "min": 50.0,
        "max": 59.0,
    },
    "port_c_e2e_disabled_bitflip_divergence": {
        "median": 36.0,
        "min": 31.0,
        "max": 40.0,
    },
    "all_ports_e2e_valid_range_violation": {
        "median": 6.0,
        "min": 1.0,
        "max": 10.0,
    },
}

EXPECTED_RECOVERY: dict[str, dict[str, float]] = {
    "port_a_payload_bitflip_crc": {"median": 36.0, "min": 31.0, "max": 40.0},
    "all_ports_payload_bitflip_crc": {
        "median": 35.0,
        "min": 31.0,
        "max": 40.0,
    },
    "port_b_router_loss_sequence": {"median": 36.0, "min": 31.0, "max": 40.0},
    "ports_a_c_reorder_sequence": {"median": 5.0, "min": 1.0, "max": 10.0},
    "port_a_duplicate_repeated_counter": {
        "median": 5.0,
        "min": 1.0,
        "max": 10.0,
    },
    "port_c_cross_event_data_id_mismatch": {
        "median": 36.0,
        "min": 31.0,
        "max": 40.0,
    },
    "consumer_b_stale_counter_restore": {
        "median": 55.0,
        "min": 50.0,
        "max": 59.0,
    },
    "provider_restart_counter_reset": {
        "median": 56.0,
        "min": 51.0,
        "max": 60.0,
    },
    "provider_truncated_payload_length": {
        "median": 36.0,
        "min": 31.0,
        "max": 40.0,
    },
    "port_c_slow_consumer_queue_overflow": {
        "median": 57.0,
        "min": 52.0,
        "max": 61.0,
    },
    "all_ports_e2e_valid_range_violation": {
        "median": 26.0,
        "min": 21.0,
        "max": 30.0,
    },
}

EXPECTED_BLAST: dict[str, int] = {
    "port_a_payload_bitflip_crc": 1,
    "all_ports_payload_bitflip_crc": 3,
    "port_b_router_loss_sequence": 1,
    "ports_a_c_reorder_sequence": 2,
    "port_a_duplicate_repeated_counter": 1,
    "port_c_cross_event_data_id_mismatch": 1,
    "consumer_b_stale_counter_restore": 1,
    "provider_restart_counter_reset": 3,
    "provider_truncated_payload_length": 3,
    "port_c_slow_consumer_queue_overflow": 1,
    "port_c_e2e_disabled_bitflip_divergence": 1,
    "all_ports_e2e_valid_range_violation": 3,
    "provider_scale_bias_valid_e2e": 0,
}

EXPECTED_EXTRA: dict[str, list[str]] = {
    "port_a_payload_bitflip_crc": [
        "A:e2e_sequence_error",
        "supervisor:fanout_split_verdict",
    ],
    "all_ports_payload_bitflip_crc": [
        "A:e2e_sequence_error",
        "B:e2e_sequence_error",
        "C:e2e_sequence_error",
    ],
    "port_b_router_loss_sequence": ["supervisor:fanout_split_verdict"],
    "ports_a_c_reorder_sequence": ["supervisor:fanout_split_verdict"],
    "port_a_duplicate_repeated_counter": ["supervisor:fanout_split_verdict"],
    "port_c_cross_event_data_id_mismatch": [
        "C:e2e_sequence_error",
        "supervisor:fanout_split_verdict",
    ],
    "consumer_b_stale_counter_restore": ["supervisor:fanout_split_verdict"],
    "provider_restart_counter_reset": [],
    "provider_truncated_payload_length": [
        "A:e2e_sequence_error",
        "B:e2e_sequence_error",
        "C:e2e_sequence_error",
    ],
    "port_c_slow_consumer_queue_overflow": [
        "C:e2e_timeout",
        "supervisor:fanout_port_loss",
        "supervisor:fanout_split_verdict",
    ],
    "port_c_e2e_disabled_bitflip_divergence": [],
    "all_ports_e2e_valid_range_violation": [],
    "provider_scale_bias_valid_e2e": [],
}


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_detected_200(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["wilson95_upper_pct"] == 100.0


def test_scenario_limitation_unseen(run: dict[str, Any]) -> None:
    s = run["scenarios"]["provider_scale_bias_valid_e2e"]
    assert s["trials"] == 200
    assert s["detected"] == 0
    assert s["detection_rate_pct"] == 0.0
    assert s["reason_hist"] == {}
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["max_value_deviation_pct"] == 2.5091


@pytest.mark.parametrize("key", list(EXPECTED_BLAST))
def test_scenario_isolated_recovered(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0


@pytest.mark.parametrize("key", list(EXPECTED_BLAST))
def test_scenario_blast_radius(run: dict[str, Any], key: str) -> None:
    blast = run["scenarios"][key]["blast_radius"]
    assert blast == {
        "median": float(EXPECTED_BLAST[key]),
        "min": float(EXPECTED_BLAST[key]),
        "max": float(EXPECTED_BLAST[key]),
    }


@pytest.mark.parametrize("key", list(EXPECTED_BLAST))
def test_scenario_extra_reasons(run: dict[str, Any], key: str) -> None:
    assert run["scenarios"][key]["extra_reasons"] == EXPECTED_EXTRA[key]


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_expected_reasons_all_trials(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    for reason in s["expected_reasons"]:
        assert s["reason_hist"][reason] == 200


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_first_detection_stats(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_latency_ms"] == EXPECTED_FIRST[key]


@pytest.mark.parametrize("key", list(EXPECTED_RECOVERY))
def test_scenario_recovery_latency(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["recovery_latency_ms"] == EXPECTED_RECOVERY[key]


@pytest.mark.parametrize(
    ("key", "extra_key"),
    [
        ("port_a_payload_bitflip_crc", "unsafe_value_applied"),
        ("provider_scale_bias_valid_e2e", "max_value_deviation_pct"),
    ],
)
def test_scenario_values_zero_or_bias(
    run: dict[str, Any], key: str, extra_key: str
) -> None:
    s = run["scenarios"][key]
    if extra_key == "unsafe_value_applied":
        assert s[extra_key] == 0
    else:
        assert s[extra_key] > 2.5


def test_scenario_port_a_crc_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_a_payload_bitflip_crc"]
    assert s["affected_consumers"] == ["A"]
    assert s["split_sessions"] == {"median": 31.0, "min": 31.0, "max": 31.0}
    assert s["divergence_sessions"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["resyncs"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["accepted_counts"]["A"]["median"] == 89.0
    assert s["accepted_counts"]["B"]["median"] == 120.0


def test_scenario_all_ports_crc_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["all_ports_payload_bitflip_crc"]
    assert s["affected_consumers"] == ["A", "B", "C"]
    assert s["split_sessions"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["resyncs"] == {"median": 3.0, "min": 3.0, "max": 3.0}
    assert s["accepted_counts"]["A"]["median"] == 89.0
    assert s["accepted_counts"]["C"]["median"] == 89.0


def test_scenario_port_b_loss_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_b_router_loss_sequence"]
    assert s["affected_consumers"] == ["B"]
    assert s["detection_latency_ms"] == {
        "median": 87.0,
        "min": 82.0,
        "max": 91.0,
    }
    assert s["loss_events"] == {"A": 0, "B": 600, "C": 0}
    assert s["split_sessions"] == {"median": 10.0, "min": 10.0, "max": 10.0}
    assert s["resyncs"] == {"median": 8.0, "min": 8.0, "max": 8.0}
    assert s["accepted_counts"]["B"]["median"] == 90.0
    assert s["accepted_counts"]["A"]["median"] == 120.0


def test_scenario_reorder_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["ports_a_c_reorder_sequence"]
    assert s["affected_consumers"] == ["A", "C"]
    assert s["tolerated_gaps"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["split_sessions"] == {"median": 15.0, "min": 15.0, "max": 15.0}
    assert s["resyncs"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["accepted_counts"]["A"]["median"] == 105.0
    assert s["accepted_counts"]["B"]["median"] == 120.0
    assert s["max_queue_depth"] == {"median": 2.0, "min": 2.0, "max": 2.0}


def test_scenario_duplicate_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_a_duplicate_repeated_counter"]
    assert s["affected_consumers"] == ["A"]
    assert s["split_sessions"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["accepted_counts"]["A"]["median"] == 120.0
    assert s["resyncs"] == {"median": 0.0, "min": 0.0, "max": 0.0}


def test_scenario_data_id_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_c_cross_event_data_id_mismatch"]
    assert s["affected_consumers"] == ["C"]
    assert s["split_sessions"] == {"median": 31.0, "min": 31.0, "max": 31.0}
    assert s["accepted_counts"]["C"]["median"] == 89.0
    assert s["accepted_counts"]["A"]["median"] == 120.0


def test_scenario_stale_counter_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["consumer_b_stale_counter_restore"]
    assert s["affected_consumers"] == ["B"]
    assert s["resyncs"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["split_sessions"] == {"median": 3.0, "min": 3.0, "max": 3.0}
    assert s["accepted_counts"]["B"]["median"] == 117.0


def test_scenario_restart_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["provider_restart_counter_reset"]
    assert s["affected_consumers"] == ["A", "B", "C"]
    assert s["resyncs"] == {"median": 3.0, "min": 3.0, "max": 3.0}
    assert s["split_sessions"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["accepted_counts"]["A"]["median"] == 117.0


def test_scenario_truncated_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["provider_truncated_payload_length"]
    assert s["affected_consumers"] == ["A", "B", "C"]
    assert s["reason_hist"] == {
        "A:e2e_length_error": 200,
        "A:e2e_sequence_error": 200,
        "B:e2e_length_error": 200,
        "B:e2e_sequence_error": 200,
        "C:e2e_length_error": 200,
        "C:e2e_sequence_error": 200,
    }
    assert s["resyncs"] == {"median": 3.0, "min": 3.0, "max": 3.0}
    assert s["accepted_counts"]["A"]["median"] == 89.0


def test_scenario_slow_consumer_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_c_slow_consumer_queue_overflow"]
    assert s["affected_consumers"] == ["C"]
    assert s["detection_latency_ms"] == {
        "median": 138.0,
        "min": 138.0,
        "max": 141.0,
    }
    assert s["queue_overflows"] == {"A": 0, "B": 0, "C": 1038}
    assert s["queue_overflow_per_trial"] == {
        "median": 5.0,
        "min": 5.0,
        "max": 6.0,
    }
    assert s["max_queue_depth"] == {"median": 8.0, "min": 8.0, "max": 8.0}
    assert s["loss_events"] == {"A": 0, "B": 0, "C": 200}
    assert s["late_verdicts"] == {"median": 8.0, "min": 8.0, "max": 8.0}
    assert s["resyncs"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["accepted_counts"]["C"]["median"] == 112.0
    assert s["accepted_counts"]["A"]["median"] == 120.0


def test_scenario_e2e_disabled_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["port_c_e2e_disabled_bitflip_divergence"]
    assert s["affected_consumers"] == ["C"]
    assert s["consumer_first_latency_ms"] is None
    assert s["recovery_latency_ms"] is None
    assert s["unsafe_value_applied"] == 6000
    assert s["divergent_applied"] == {"A": 0, "B": 0, "C": 6000}
    assert s["divergence_sessions"] == {"median": 30.0, "min": 30.0, "max": 30.0}
    assert s["max_value_deviation_pct"] == 18.6182
    assert s["reason_hist"] == {"supervisor:fanout_value_divergence": 200}


def test_scenario_range_violation_values(run: dict[str, Any]) -> None:
    s = run["scenarios"]["all_ports_e2e_valid_range_violation"]
    assert s["affected_consumers"] == ["A", "B", "C"]
    assert s["reason_hist"] == {
        "A:plausibility_range_error": 200,
        "B:plausibility_range_error": 200,
        "C:plausibility_range_error": 200,
    }
    assert s["unsafe_value_applied"] == 0
    assert s["accepted_counts"]["A"]["median"] == 90.0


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
    assert tot["divergent_applied"] == 6000
    assert tot["resyncs"] == 4200
    assert tot["tolerated_gaps"] == 6000
    assert tot["queue_overflows"] == 1038


def test_run_meta(run: dict[str, Any]) -> None:
    assert run["base_seed"] == 20261236
    assert run["schema_version"] == 1
    assert run["experiment"] == "vehicle_sw/someip_e2e_fanout"
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert run["runtime_sec"] > 0
    assert run["platform"]["python"].startswith("3.")


def test_run_thresholds(run: dict[str, Any]) -> None:
    th = run["thresholds"]
    assert th["event_period_ms"] == 10
    assert th["event_timeout_ms"] == 60
    assert th["max_delta_counter"] == 2
    assert th["safe_error_threshold"] == 2
    assert th["heal_valid_frames"] == 3
    assert th["resync_after_errors"] == 3
    assert th["router_port_capacity"] == 8
    assert th["speed_max_kmh"] == 300.0
    assert th["bias_pct"] == 2.5
    assert th["slow_consumer_end_ms"] == 430
    assert th["restart_at_ms"] == 400
    assert th["stale_restore_at_ms"] == 400


def test_run_vectors_crc_dynamics(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["crc"]["crc32_iso_hdlc_123456789"] == "CBF43926"
    assert vec["crc"]["crc32_empty"] == "00000000"
    assert vec["crc"]["crc32_a"] == "E8B7BE43"
    assert vec["dynamics"]["hex"] == "1770FB5000FA0C030003E800"
    assert vec["dynamics"]["roundtrip_equal"] is True
    assert vec["dynamics"]["in_range"] is True
    assert vec["dynamics"]["out_of_range_400"] is False
    assert vec["dynamics"]["out_of_range_gear_9"] is False


def test_run_vectors_e2e_someip(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert (
        vec["e2e"]["hex"] == "1A130005CECEF1DB1770FB5000FA0C030003E800"
    )
    assert vec["e2e"]["crc"] == 3469668827
    assert vec["e2e"]["crc_ok"] is True
    assert vec["e2e"]["flipped_crc_ok"] is False
    assert vec["e2e"]["flipped_speed_raw"] == 4976
    assert vec["someip"]["header_hex"] == "123480010000001C0021000701010200"
    assert vec["someip"]["total_len"] == 36
    assert vec["someip"]["length_field"] == 28
    assert vec["someip"]["message_id"] == "12348001"
    assert vec["someip"]["session_id"] == 7
    assert vec["someip"]["roundtrip_equal"] is True
    assert vec["someip"]["truncated_len"] == 32
    assert vec["someip"]["truncated_payload_len"] == 16


def test_run_vectors_receiver_script(run: dict[str, Any]) -> None:
    steps = run["vectors"]["receiver"]["script"]["trace"]
    by_step = {s["step"]: s for s in steps}
    assert by_step["delta2_8"]["accepted"] is True
    assert by_step["repeat_8"]["reason"] == "e2e_repeated_counter"
    assert by_step["repeat_8"]["state"] == "WARN"
    assert by_step["jump_21"]["state"] == "SAFE"
    assert by_step["jump_22_resync"]["last_counter"] == 22
    assert by_step["heal_25"]["state"] == "NOMINAL"
    assert by_step["data_id_other"]["reason"] == "e2e_data_id_mismatch"
    assert by_step["crc_flip"]["reason"] == "e2e_crc_error"
    assert by_step["truncated"]["reason"] == "e2e_length_error"
    assert by_step["range_400"]["reason"] == "plausibility_range_error"
    assert by_step["good_27"]["state"] == "SAFE"
    assert run["vectors"]["receiver"]["script"]["wrap"] == [True, True]
    assert run["vectors"]["receiver"]["e2e_disabled"] == {
        "off_accepted": True,
        "off_speed_raw": 4976,
    }
    assert run["vectors"]["receiver"]["ignored"] == {
        "ignored": True,
        "ignored_count": 1,
    }
    assert run["vectors"]["receiver"]["timeout"] == {
        "state_69": "NOMINAL",
        "state_70": "SAFE",
        "timeout_count": 1,
    }


def test_run_vectors_fault_codes_and_wilson(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["fault_codes"]["e2e_crc_error"] == "E102"
    assert vec["fault_codes"]["e2e_sequence_error"] == "E103"
    assert vec["fault_codes"]["fanout_value_divergence"] == "E202"
    assert vec["wilson"]["zero_n600"] == [0.0, 0.6362]
    assert vec["wilson"]["zero_n200"] == [0.0, 1.8845]
    assert vec["wilson"]["full_n200"] == [98.1155, 100.0]
    assert vec["wilson"]["n180_n200"] == [85.0594, 93.433]


def test_run_vectors_replay(run: dict[str, Any]) -> None:
    rp = run["vectors"]["replay"]
    assert rp["equal"] is True
    assert rp["digest_a"] == rp["digest_b"]
    assert rp["digest_a"] == (
        "33a6ad150fd19aca8c74d4d9c2802fa3e"
        "032cfcb59111dd9ebff3afbc126f9d9"
    )
    assert rp["scenario"] == "port_a_payload_bitflip_crc"
    assert rp["seed"] == 20261296824211


def test_run_trace_first_events(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    assert trace["first_fault"] == {
        "t": 301,
        "kind": "fault",
        "port": "A",
        "detail": "e2e_crc_error",
    }
    assert trace["first_sup_fault"] == {
        "t": 331,
        "kind": "sup_fault",
        "port": "-",
        "detail": "fanout_split_verdict",
    }
    assert len(trace["events"]) == 66


def test_run_trace_port_a_states(run: dict[str, Any]) -> None:
    trace = run["vectors"]["trace"]
    states = [
        [ev["t"], ev["detail"]]
        for ev in trace["events"]
        if ev["kind"] == "state" and ev["port"] == "A"
    ]
    assert states == [[301, "WARN"], [311, "SAFE"], [631, "NOMINAL"]]
    assert any(ev["kind"] == "resync" and ev["port"] == "A" for ev in trace["events"])


def test_run_trace_sorted(run: dict[str, Any]) -> None:
    times = [ev["t"] for ev in run["vectors"]["trace"]["events"]]
    assert times == sorted(times)


# ── 게이트 ──────────────────────────────────────────────────────────────────
def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 676
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups == {
        "model": {"total": 100, "passed": 100},
        "normal": {"total": 85, "passed": 85},
        "scenario": {"total": 352, "passed": 352},
        "contract": {"total": 122, "passed": 122},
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
            "passed": 676,
            "total": 676,
            "failed": 0,
            "verdict": "PASS",
            "groups": groups,
        },
    }
    text = G.render_text(gate)
    assert "PASS (676/676)" in text
    assert "정상 3갈래 × 200회: 오탐 0/600" in text
    assert "탐지 2400/2400 (100.0 %)" in text


def test_gate_contract_matches_run(run: dict[str, Any]) -> None:
    assert set(G.SCENARIO_CONTRACT) == set(run["scenario_order"])
    assert G.TOTALS_CONTRACT["detected"] == 2400
    assert G.VECTOR_CONTRACT["e2e"]["crc"] == 3469668827
    assert G.NORMAL_CONTRACT["trials"] == 600
    assert G.THRESHOLD_CONTRACT["event_timeout_ms"] == 60
    assert G.META_CONTRACT["base_seed"] == 20261236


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
        checks, "model", "demo", {"a": 1, "b": {"c": "x"}}, {"a": 1, "b": {"c": "y"}}
    )
    assert [c["id"] for c in checks] == ["demo.a", "demo.b.c"]
    assert [c["ok"] for c in checks] == [True, False]
