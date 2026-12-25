"""차량 SW QA #3 — 가상 AUTOSAR E2E Profile 1·2·5 보호 단위 테스트.

CRC-8/SAE-J1850 · CRC-16/CCITT-FALSE 코덱, 프레임 벡터(DataID · 카운터 · CRC),
수신 상태기(OK · REPEATED · WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST),
SyncCounterInit 재동기·MaxDeltaCounter·MaxNoNewOrRepeatedData 경계, 결함 시나리오
14종과 게이트 코덱·프로토콜 검사를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.e2e_protection import e2e_profiles as P
from experiments.vehicle_sw.e2e_protection import e2e_sim as M
from experiments.vehicle_sw.e2e_protection import gate_e2e03 as G
from experiments.vehicle_sw.e2e_protection.e2e_profiles import (
    PROFILE_P01,
    PROFILE_P02,
    PROFILE_P05,
    PROFILES,
    SCENARIO_BY_KEY,
    SCENARIOS,
    E2eProfile,
    E2eReceiver,
    E2eStatus,
    ReceiverFaults,
    SplitMix64,
    protect,
)


def _data(profile: E2eProfile, seed: int = 0) -> bytes:
    return bytes(((seed + i * 11 + 3) & 0xFF) for i in range(profile.data_length))


def _receiver_after(profile: E2eProfile, counters: list[int]) -> E2eReceiver:
    receiver = E2eReceiver(profile)
    for index, counter in enumerate(counters):
        frame = protect(profile, counter, _data(profile, index))
        receiver.check(frame)
    return receiver


# ── 1. CRC 코덱 ──────────────────────────────────────────────────────────────
def test_crc8_sae_j1850_vector() -> None:
    assert P.crc8_sae_j1850(b"123456789") == 0x4B


def test_crc16_ccitt_false_vector() -> None:
    assert P.crc16_ccitt_false(b"123456789") == 0x29B1


def test_crc8_empty_input() -> None:
    assert P.crc8_sae_j1850(b"") == 0x00


def test_crc16_empty_input() -> None:
    assert P.crc16_ccitt_false(b"") == P.CRC16_CCITT_INIT


def test_crc8_detects_all_single_bit_flips() -> None:
    base = bytes(range(8))
    original = P.crc8_sae_j1850(base)
    for bit in range(len(base) * 8):
        buf = bytearray(base)
        buf[bit // 8] ^= 1 << (bit % 8)
        assert P.crc8_sae_j1850(bytes(buf)) != original


def test_crc16_detects_all_single_bit_flips() -> None:
    base = bytes(range(16))
    original = P.crc16_ccitt_false(base)
    for bit in range(len(base) * 8):
        buf = bytearray(base)
        buf[bit // 8] ^= 1 << (bit % 8)
        assert P.crc16_ccitt_false(bytes(buf)) != original


def test_crc8_detects_burst_up_to_8_bits() -> None:
    base = bytes(range(8))
    original = P.crc8_sae_j1850(base)
    for start in range(0, len(base) * 8 - 8):
        buf = bytearray(base)
        buf[start // 8] ^= 0xFF
        buf[start // 8 + 1] ^= 0xFF
        assert P.crc8_sae_j1850(bytes(buf)) != original


def test_crc16_depends_on_every_byte() -> None:
    base = bytes(range(16))
    original = P.crc16_ccitt_false(base)
    for idx in range(len(base)):
        buf = bytearray(base)
        buf[idx] ^= 0x01
        assert P.crc16_ccitt_false(bytes(buf)) != original


# ── 2. 프로파일 파라미터와 프레임 벡터 ───────────────────────────────────────
def test_profile_parameters() -> None:
    assert PROFILE_P01.counter_mod == 16
    assert PROFILE_P02.counter_mod == 64
    assert PROFILE_P05.counter_mod == 256
    lengths = (
        PROFILE_P01.frame_length,
        PROFILE_P02.frame_length,
        PROFILE_P05.frame_length,
    )
    assert lengths == (10, 14, 19)
    assert PROFILE_P01.crc_name == "CRC-8/SAE-J1850"
    assert PROFILE_P05.crc_name == "CRC-16/CCITT-FALSE"
    assert PROFILE_P02.window_size == 10
    assert PROFILE_P02.max_no_new_or_repeated_data == 15
    assert PROFILE_P05.offset == 2


def test_p01_frame_vector() -> None:
    frame = protect(PROFILE_P01, 5, bytes(range(8)))
    assert frame.hex().upper() == "050001020304050607BB"
    assert P.parse(PROFILE_P01, frame).crc_ok is True


def test_p02_frame_vector() -> None:
    frame = protect(PROFILE_P02, 7, bytes(range(12)))
    assert frame.hex().upper() == "07000102030405060708090A0B0F"
    assert P.parse(PROFILE_P02, frame).crc_ok is True


def test_p05_frame_vector() -> None:
    frame = protect(PROFILE_P05, 9, bytes(range(16)))
    assert frame.hex().upper() == "09000102030405060708090A0B0C0D0E0F499E"
    parsed = P.parse(PROFILE_P05, frame)
    assert parsed.crc_ok is True
    assert parsed.crc == 0x499E


def test_p01_dataid_uses_low_nibble_only() -> None:
    base = protect(PROFILE_P01, 5, bytes(range(8)), data_id=0x0012)
    same_nibble = protect(PROFILE_P01, 5, bytes(range(8)), data_id=0x0042)
    diff_nibble = protect(PROFILE_P01, 5, bytes(range(8)), data_id=0x0013)
    assert same_nibble == base
    assert diff_nibble != base
    assert P.parse(PROFILE_P01, diff_nibble).crc_ok is False


def test_p02_dataid_uses_full_16_bits() -> None:
    base = protect(PROFILE_P02, 7, bytes(range(12)), data_id=0x1234)
    wrong = protect(PROFILE_P02, 7, bytes(range(12)), data_id=0x1235)
    assert wrong != base
    assert P.parse(PROFILE_P02, wrong).crc_ok is False


def test_p05_offset_skips_prefix_bytes() -> None:
    data = bytearray(bytes(range(16)))
    base_crc = P.compute_crc(PROFILE_P05, 9, bytes(data))
    data[0] ^= 0xFF
    data[1] ^= 0xFF
    assert P.compute_crc(PROFILE_P05, 9, bytes(data)) == base_crc
    data[2] ^= 0x01
    assert P.compute_crc(PROFILE_P05, 9, bytes(data)) != base_crc


@pytest.mark.parametrize("name", ["P01", "P02", "P05"])
def test_roundtrip_counter_and_data(name: str) -> None:
    profile = PROFILES[name]
    counter = profile.counter_mod - 1
    data = _data(profile, 7)
    parsed = P.parse(profile, protect(profile, counter, data))
    assert parsed.length_ok is True
    assert parsed.crc_ok is True
    assert parsed.counter == counter
    assert parsed.data == data


def test_counter_is_masked_to_profile_width() -> None:
    p01 = P.parse(PROFILE_P01, protect(PROFILE_P01, 21, bytes(range(8))))
    p05 = P.parse(PROFILE_P05, protect(PROFILE_P05, 265, bytes(range(16))))
    assert p01.counter == 5
    assert p05.counter == 9


def test_protect_rejects_wrong_data_length() -> None:
    with pytest.raises(ValueError):
        protect(PROFILE_P01, 0, b"\x00")


def test_parse_rejects_wrong_length() -> None:
    short = protect(PROFILE_P01, 0, bytes(range(8)))[:-1]
    parsed = P.parse(PROFILE_P01, short)
    assert parsed.length_ok is False
    assert parsed.crc_ok is False


# ── 3. 수신 상태기 ───────────────────────────────────────────────────────────
def test_initial_status_is_initial() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    assert receiver.last_status is E2eStatus.INITIAL
    assert receiver.initialized is False
    assert receiver.checks == 0


def test_first_frame_with_sync_counter_init_is_ok() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    result = receiver.check(protect(PROFILE_P01, 0, bytes(range(8))))
    assert result.status is E2eStatus.OK
    assert result.reason == "sync_counter_init"
    assert receiver.initialized is True
    assert receiver.last_counter == 0


def test_first_frame_within_max_delta_is_ok() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    result = receiver.check(protect(PROFILE_P01, 1, bytes(range(8))))
    assert result.status is E2eStatus.OK
    assert result.reason == "sync_within_delta"


def test_first_frame_beyond_max_delta_is_wrong_sequence() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    result = receiver.check(protect(PROFILE_P01, 5, bytes(range(8))))
    assert result.status is E2eStatus.WRONG_SEQUENCE
    assert result.reason == "sync_counter_mismatch"
    assert receiver.initialized is False


def test_delta_one_is_ok() -> None:
    receiver = _receiver_after(PROFILE_P01, [0, 1, 2, 3])
    assert receiver.status_counts["OK"] == 4
    assert receiver.last_counter == 3


def test_repeated_counter_is_repeated() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    receiver.check(protect(PROFILE_P01, 0, bytes(range(8))))
    result = receiver.check(protect(PROFILE_P01, 0, bytes(range(8))))
    assert result.status is E2eStatus.REPEATED
    assert result.reason == "counter_repeated"
    assert result.delta == 0


def test_counter_skip_is_wrong_sequence() -> None:
    receiver = _receiver_after(PROFILE_P01, [0, 1])
    result = receiver.check(protect(PROFILE_P01, 3, bytes(range(8))))
    assert result.status is E2eStatus.WRONG_SEQUENCE
    assert result.reason == "counter_delta"
    assert result.delta == 2


def test_resync_after_wrong_sequence() -> None:
    receiver = _receiver_after(PROFILE_P01, [0, 1, 3])
    assert receiver.last_counter == 3
    result = receiver.check(protect(PROFILE_P01, 4, bytes(range(8))))
    assert result.status is E2eStatus.OK


def test_p02_some_lost_within_max_delta() -> None:
    receiver = E2eReceiver(PROFILE_P02)
    receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
    for delta, expected in ((1, E2eStatus.OK), (2, E2eStatus.OK_SOME_LOST)):
        receiver = E2eReceiver(PROFILE_P02)
        receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
        result = receiver.check(
            protect(PROFILE_P02, delta, bytes(range(12)))
        )
        assert result.status is expected
        if expected is E2eStatus.OK_SOME_LOST:
            assert result.reason == "some_lost"


def test_p02_delta_beyond_window_is_wrong_sequence() -> None:
    receiver = E2eReceiver(PROFILE_P02)
    receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
    result = receiver.check(protect(PROFILE_P02, 14, bytes(range(12))))
    assert result.status is E2eStatus.WRONG_SEQUENCE
    assert result.reason == "counter_delta_beyond_window"


def test_p02_delta_within_window_but_over_max_delta() -> None:
    receiver = E2eReceiver(PROFILE_P02)
    receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
    result = receiver.check(protect(PROFILE_P02, 5, bytes(range(12))))
    assert result.status is E2eStatus.WRONG_SEQUENCE
    assert result.reason == "counter_delta"


def test_p02_max_no_new_or_repeated_timeout() -> None:
    receiver = E2eReceiver(PROFILE_P02)
    frame = protect(PROFILE_P02, 0, bytes(range(12)))
    receiver.check(frame)
    results = [receiver.check(frame) for _ in range(16)]
    assert [r.status for r in results[:15]] == [E2eStatus.REPEATED] * 15
    assert results[15].status is E2eStatus.ERROR
    assert results[15].reason == "max_no_new_or_repeated_exceeded"


def test_p01_has_no_repeated_timeout() -> None:
    receiver = E2eReceiver(PROFILE_P01)
    frame = protect(PROFILE_P01, 0, bytes(range(8)))
    receiver.check(frame)
    results = [receiver.check(frame) for _ in range(25)]
    assert all(r.status is E2eStatus.REPEATED for r in results)


def test_crc_error_is_error() -> None:
    frame = bytearray(protect(PROFILE_P05, 0, bytes(range(16))))
    frame[3] ^= 0x01
    result = E2eReceiver(PROFILE_P05).check(bytes(frame))
    assert result.status is E2eStatus.ERROR
    assert result.reason == "crc_mismatch"
    assert result.crc_ok is False


def test_length_error_is_error() -> None:
    frame = protect(PROFILE_P01, 0, bytes(range(8)))[:-1]
    result = E2eReceiver(PROFILE_P01).check(frame)
    assert result.status is E2eStatus.ERROR
    assert result.reason == "length"


def test_counter_wrap_all_profiles() -> None:
    for profile in (PROFILE_P01, PROFILE_P02, PROFILE_P05):
        counters = [*range(profile.counter_mod), 0, 1]
        receiver = _receiver_after(profile, counters)
        assert receiver.status_counts.get("OK", 0) == len(counters)
        assert set(receiver.status_counts) == {"OK"}


def test_reset_returns_to_initial_and_accepts_sync_counter_init() -> None:
    receiver = _receiver_after(PROFILE_P02, [0, 1, 2, 3, 4, 5])
    receiver.reset()
    assert receiver.initialized is False
    assert receiver.last_counter is None
    assert receiver.restarts == 1
    result = receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
    assert result.status is E2eStatus.OK
    assert result.reason == "sync_counter_init"


def test_skip_resync_fault_rejects_sync_frame_after_reset() -> None:
    receiver = E2eReceiver(PROFILE_P02, ReceiverFaults(skip_resync=True))
    for counter in range(10):
        receiver.check(protect(PROFILE_P02, counter, bytes(range(12))))
    receiver.reset()
    assert receiver.initialized is True
    result = receiver.check(protect(PROFILE_P02, 0, bytes(range(12))))
    assert result.status is E2eStatus.WRONG_SEQUENCE
    assert result.reason == "counter_delta_beyond_window"


def test_skip_crc_check_fault_accepts_corrupted_frame() -> None:
    frame = bytearray(protect(PROFILE_P05, 0, bytes(range(16))))
    frame[3] ^= 0x01
    healthy = E2eReceiver(PROFILE_P05).check(bytes(frame))
    faulty = E2eReceiver(PROFILE_P05, ReceiverFaults(skip_crc_check=True)).check(
        bytes(frame)
    )
    assert healthy.status is E2eStatus.ERROR
    assert faulty.status is E2eStatus.OK


def test_status_catalog_has_six_statuses() -> None:
    assert [row["status"] for row in M._status_catalog()] == list(G.ALL_STATUSES)


# ── 4. 결함 시나리오·시뮬레이션 ──────────────────────────────────────────────
def _trial(spec: P.ScenarioSpec, trial: int = 0) -> tuple[M.TrialTrace, M.TrialTrace]:
    profile = PROFILES[spec.profile_name]
    index = SCENARIOS.index(spec)
    fault_seed = M._trial_seed(M.BASE_SEED, 100 + index * 2, trial)
    control_seed = M._trial_seed(M.BASE_SEED, 100 + index * 2 + 1, trial)
    events, resets = M._build_fault_stream(
        profile, spec, SplitMix64(fault_seed)
    )
    fault_trace = M._run_trace(profile, events, resets, M._scenario_faults(spec))
    events_c, resets_c = M._build_control_stream(
        profile, spec, SplitMix64(control_seed)
    )
    control_trace = M._run_trace(profile, events_c, resets_c, ReceiverFaults())
    return fault_trace, control_trace


@pytest.mark.parametrize("key", [s.key for s in SCENARIOS if s.detection == "detected"])
def test_detected_scenario_first_status_and_reason(key: str) -> None:
    spec = SCENARIO_BY_KEY[key]
    trace, control = _trial(spec, 0)
    assert trace.first_anomaly_ms is not None
    assert trace.first_anomaly_status == spec.expected_status
    assert trace.first_anomaly_reason == spec.expected_reason
    onset_ms = spec.onset_frame * M.FRAME_PERIOD_MS
    latency = trace.first_anomaly_ms - onset_ms
    assert spec.latency_window_ms is not None
    low, high = spec.latency_window_ms
    assert low <= latency <= high
    assert not (set(control.statuses) & P.ANOMALY_STATUSES)


@pytest.mark.parametrize(
    "key", [s.key for s in SCENARIOS if s.detection == "limitation"]
)
def test_limitation_scenario_is_not_visible_in_status_stream(key: str) -> None:
    spec = SCENARIO_BY_KEY[key]
    trace, control = _trial(spec, 0)
    assert trace.first_anomaly_ms is None
    assert set(trace.statuses) == {"OK"}
    assert set(control.statuses) == {"OK"}


def test_scenario_count_and_fault_kinds() -> None:
    assert len(SCENARIOS) == 14
    assert len({s.key for s in SCENARIOS}) == 14
    assert len({s.fault_kind for s in SCENARIOS}) == 14
    detected = [s for s in SCENARIOS if s.detection == "detected"]
    limitation = [s for s in SCENARIOS if s.detection == "limitation"]
    assert len(detected) == 12
    assert len(limitation) == 2
    assert all(s.latency_window_ms is None for s in limitation)


def test_no_new_data_timeout_records_exceeded_at() -> None:
    spec = SCENARIO_BY_KEY["no_new_data_timeout"]
    trace, _ = _trial(spec, 0)
    exceeded = [
        t_ms for t_ms, _, reason in trace.events
        if reason == "max_no_new_or_repeated_exceeded"
    ]
    assert trace.first_anomaly_status == "REPEATED"
    assert len(exceeded) >= 1
    onset_ms = spec.onset_frame * M.FRAME_PERIOD_MS
    assert 150.0 <= exceeded[0] - onset_ms <= 151.0


def test_burst_bit_flip_cancelled_bits_still_detected() -> None:
    spec = SCENARIO_BY_KEY["burst_bit_flip"]
    max_latency = 0.0
    for trial in range(30):
        trace, _ = _trial(spec, trial)
        assert trace.first_anomaly_ms is not None
        onset_ms = spec.onset_frame * M.FRAME_PERIOD_MS
        max_latency = max(max_latency, trace.first_anomaly_ms - onset_ms)
    assert max_latency <= 11.0


def test_normal_stream_has_no_anomaly() -> None:
    profile = PROFILE_P01
    events = M._normal_stream(profile, SplitMix64(12345))
    trace = M._run_trace(profile, events, [], ReceiverFaults())
    assert trace.frames == M.NORMAL_FRAMES
    assert trace.first_anomaly_ms is None
    assert set(trace.statuses) == {"OK"}
    assert trace.statuses["OK"] == M.NORMAL_FRAMES


def test_run_experiment_small_is_deterministic() -> None:
    first = M.run_experiment(normal_trials=1, fault_trials=1)
    second = M.run_experiment(normal_trials=1, fault_trials=1)
    assert first["scenario_order"] == second["scenario_order"]
    assert first["normal"]["anomalies"] == 0
    assert first["normal"]["trials"] == 3
    assert first["normal"]["frames_total"] == 1_200
    assert first["totals"]["fault_scenarios"] == 14
    assert first["totals"]["fault_trials"] == 14
    assert first["totals"]["detected"] == 12
    assert first["totals"]["detected_only_hits"] == 12
    assert first["totals"]["limitation_scenarios"] == 2
    assert first["totals"]["control_false_alarms"] == 0
    for key in first["scenario_order"]:
        scn = first["scenarios"][key]
        assert scn["detected"] == second["scenarios"][key]["detected"]
        assert scn["latency_ms"] == second["scenarios"][key]["latency_ms"]


def test_vectors_record_low_nibble_collision() -> None:
    vectors = M._vectors()
    assert vectors["crc8_123456789"] == "4B"
    assert vectors["crc16_123456789"] == "29B1"
    assert vectors["p01_low_nibble_collision_same"] is True
    assert vectors["p01_mismatch_differs"] is True


def test_wilson_upper_for_zero_of_600() -> None:
    upper = P.wilson_upper_pct(0, 600)
    assert upper == pytest.approx(0.6362, abs=1e-3)


def test_percentile_and_median() -> None:
    values = [4.0, 1.0, 3.0, 2.0]
    assert P.median(values) == 2.5
    assert P.percentile(values, 0.0) == 1.0
    assert P.percentile(values, 1.0) == 4.0
    assert P.percentile(values, 0.5) == 2.5
    with pytest.raises(ValueError):
        P.median([])


def test_splitmix64_is_deterministic() -> None:
    a = SplitMix64(20261227)
    b = SplitMix64(20261227)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    rng = SplitMix64(7)
    assert all(0 <= rng.randint(0, 9) <= 9 for _ in range(50))
    assert len(rng.randbytes(13)) == 13


def test_frame_queue_orders_by_time() -> None:
    queue = P.FrameQueue()
    queue.push(30.0, b"c")
    queue.push(10.0, b"a")
    queue.push(20.0, b"b")
    queue.push(20.0, b"b2")
    assert [queue.pop()[1] for _ in range(4)] == [b"a", b"b", b"b2", b"c"]
    assert len(queue) == 0


# ── 5. 게이트 코덱·프로토콜 검사 ──────────────────────────────────────────────
def test_gate_codec_and_protocol_checks_all_pass() -> None:
    checks: list[dict[str, Any]] = []
    run = {"vectors": M._vectors()}
    G._codec_checks(checks, run)
    G._protocol_checks(checks)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 12 + 19


def test_gate_codec_check_catches_bad_vector() -> None:
    checks: list[dict[str, Any]] = []
    vectors = M._vectors()
    vectors["p01_frame_hex"] = "00"
    G._codec_checks(checks, {"vectors": vectors})
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == ["p01_frame_vector"]


def test_gate_replay_check_passes() -> None:
    checks: list[dict[str, Any]] = []
    G._replay_check(checks, M.BASE_SEED)
    assert len(checks) == 1
    assert checks[0]["ok"] is True


def test_gate_status_list_matches_enum() -> None:
    assert sorted(G.ALL_STATUSES) == sorted(s.value for s in E2eStatus)
