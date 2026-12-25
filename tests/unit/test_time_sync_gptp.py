"""차량 SW QA #7 — 가상 차량 gPTP 시간 동기화 단위 테스트.

메시지 코덱(6종·헤더 34B·correctionField 64비트 2^-16 ns·타임스탬프 10B),
수신 포트 감독(임계·검증 순서·servo·홀드오버·페일오버), 결함 시나리오 12종 +
의도된 한계 1종의 탐지·복구, 정상 3갈래, 게이트 채점을 확인한다.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from experiments.vehicle_sw.time_sync_gptp import gate_gptp07 as G
from experiments.vehicle_sw.time_sync_gptp import gptp as F
from experiments.vehicle_sw.time_sync_gptp import gptp_sim as M
from experiments.vehicle_sw.time_sync_gptp.gptp import (
    BRIDGE_RESIDENCE_NS,
    FLAG_TWO_STEP,
    FOLLOW_UP_DELAY_MS,
    GM_BRIDGE_DELAY_NS,
    GM_EPOCH_NS,
    LINK_DELAY_NS,
    DecodeError,
    GptpMessage,
    GptpPort,
    MessageType,
    PortStatus,
    SplitMix64,
    build_announce,
    build_follow_up,
    build_pdelay_req,
    build_pdelay_resp,
    build_pdelay_resp_follow_up,
    build_sync,
    bytes_to_port_identity,
    bytes_to_timestamp,
    correction_overflowed,
    correction_raw_to_ns,
    decode_message,
    encode_message,
    median,
    ns_to_correction_raw,
    port_identity_to_bytes,
    timestamp_to_bytes,
    wilson_upper_pct,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 14초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _port(
    initial_offset_ns: int = 0, drift_ppm: float = 0.0
) -> GptpPort:
    """초점 검사용 포트 — 자동 Pdelay 틱을 끄고 경로 지연 500 ns 를 둔다."""
    port = GptpPort(
        clock_id=M.ECU_CLOCK_IDS[0],
        initial_offset_ns=initial_offset_ns,
        drift_ppm=drift_ppm,
    )
    port._timers.clear()
    port.mean_path_delay_ns = LINK_DELAY_NS
    port.pdelay_valid = True
    port.gm_clock_id = M.PRIMARY_GM_ID
    return port


def _sync(
    port: GptpPort,
    t_sync: float,
    seq: int,
    *,
    follow: bool = True,
    origin_override: int | None = None,
    corr_fu_override: int | None = None,
    domain: int = 0,
    extra_ns: int = 0,
    gm_id: int = M.PRIMARY_GM_ID,
) -> None:
    residence = BRIDGE_RESIDENCE_NS
    corr_raw = ns_to_correction_raw(GM_BRIDGE_DELAY_NS + residence)
    origin = GM_EPOCH_NS + round(t_sync * 1_000_000.0)
    path_ms = (GM_BRIDGE_DELAY_NS + residence + LINK_DELAY_NS) / 1_000_000.0
    extra_ms = extra_ns / 1_000_000.0
    sync_msg = build_sync(
        sequence_id=seq,
        source_clock_id=gm_id,
        domain_number=domain,
        correction_raw=corr_raw,
    )
    port.deliver(sync_msg, t_sync + path_ms + extra_ms)
    if not follow:
        return
    follow_msg = build_follow_up(
        sequence_id=seq,
        source_clock_id=gm_id,
        origin_ns=origin if origin_override is None else origin_override,
        correction_raw=(
            corr_raw if corr_fu_override is None else corr_fu_override
        ),
        domain_number=domain,
    )
    port.deliver(
        follow_msg,
        t_sync + FOLLOW_UP_DELAY_MS + path_ms + extra_ms,
    )


def _lock(port: GptpPort) -> None:
    _sync(port, 125.0, 0)
    _sync(port, 250.0, 1)


def _codes(port: GptpPort) -> list[str]:
    return [d.code for d in port.detections]


# ── 코덱 ────────────────────────────────────────────────────────────────────
def test_message_type_values() -> None:
    assert int(MessageType.SYNC) == 0x00
    assert int(MessageType.PDELAY_REQ) == 0x02
    assert int(MessageType.PDELAY_RESP) == 0x03
    assert int(MessageType.FOLLOW_UP) == 0x08
    assert int(MessageType.PDELAY_RESP_FOLLOW_UP) == 0x0A
    assert int(MessageType.ANNOUNCE) == 0x0B


def test_header_and_body_lengths() -> None:
    assert F.HEADER_LEN == 34
    assert F.BODY_LEN == {0: 10, 2: 10, 8: 10, 3: 20, 10: 20, 11: 30}


def test_control_fields_match_message_type() -> None:
    assert F.CONTROL_FIELD[0] == 0x00
    assert F.CONTROL_FIELD[8] == 0x02
    assert F.CONTROL_FIELD[2] == 0x05
    assert F.CONTROL_FIELD[11] == 0x05


@pytest.mark.parametrize("name", list(M._sample_messages()))
def test_encode_decode_roundtrip(name: str) -> None:
    msg = M._sample_messages()[name]
    raw = encode_message(msg)
    assert decode_message(raw) == msg


@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("sync", 44),
        ("follow_up", 44),
        ("pdelay_req", 44),
        ("pdelay_resp", 54),
        ("pdelay_resp_follow_up", 54),
        ("announce", 64),
    ],
)
def test_message_sizes(name: str, want: int) -> None:
    assert len(encode_message(M._sample_messages()[name])) == want


@pytest.mark.parametrize("name", list(G.EXPECTED_HEX))
def test_hex_vectors(name: str) -> None:
    raw = encode_message(M._sample_messages()[name])
    assert raw.hex().upper() == G.EXPECTED_HEX[name]


def test_decode_truncated() -> None:
    raw = encode_message(M._sample_messages()["sync"])
    with pytest.raises(DecodeError) as exc:
        decode_message(raw[:20])
    assert exc.value.reason == "truncated"


def test_decode_bad_version() -> None:
    raw = bytearray(encode_message(M._sample_messages()["sync"]))
    raw[1] = 0x01
    with pytest.raises(DecodeError) as exc:
        decode_message(bytes(raw))
    assert exc.value.reason == "bad_version"


def test_decode_length_mismatch() -> None:
    raw = bytearray(encode_message(M._sample_messages()["sync"]))
    raw[2:4] = (len(raw) + 1).to_bytes(2, "big")
    with pytest.raises(DecodeError) as exc:
        decode_message(bytes(raw))
    assert exc.value.reason == "length_mismatch"


def test_decode_unknown_type() -> None:
    raw = bytearray(encode_message(M._sample_messages()["sync"]))
    raw[0] = (raw[0] & 0xF0) | 0x0F
    with pytest.raises(DecodeError) as exc:
        decode_message(bytes(raw))
    assert exc.value.reason == "unknown_type"


def test_decode_body_length_mismatch() -> None:
    raw = bytearray(encode_message(M._sample_messages()["sync"])) + b"\x00"
    raw[2:4] = len(raw).to_bytes(2, "big")
    with pytest.raises(DecodeError) as exc:
        decode_message(bytes(raw))
    assert exc.value.reason == "body_length_mismatch"


@pytest.mark.parametrize(
    "ns",
    [
        GM_EPOCH_NS,
        GM_EPOCH_NS + 123_456_789,
        GM_EPOCH_NS + 999_999_999,
    ],
)
def test_timestamp_roundtrip(ns: int) -> None:
    assert len(timestamp_to_bytes(ns)) == 10
    assert bytes_to_timestamp(timestamp_to_bytes(ns)) == ns


def test_timestamp_negative_rejected() -> None:
    with pytest.raises(ValueError):
        timestamp_to_bytes(-1)


def test_port_identity_roundtrip() -> None:
    raw = port_identity_to_bytes(M.ECU_CLOCK_IDS[2], 3)
    assert len(raw) == 10
    assert bytes_to_port_identity(raw) == (M.ECU_CLOCK_IDS[2], 3)


@pytest.mark.parametrize("ns", [0, 1_800, -1_500, 1_000_000])
def test_correction_scale_roundtrip(ns: int) -> None:
    assert correction_raw_to_ns(ns_to_correction_raw(ns)) == ns


def test_correction_overflow_boundary() -> None:
    assert not correction_overflowed(ns_to_correction_raw(1_000_000))
    assert correction_overflowed(ns_to_correction_raw(1_500_000))
    wrapped = M._Sim._wrapped_correction(ns_to_correction_raw(1_800))
    assert correction_overflowed(wrapped)
    assert correction_raw_to_ns(wrapped) < -(1 << 40)


def test_two_step_property() -> None:
    two = build_sync(sequence_id=1, source_clock_id=M.PRIMARY_GM_ID)
    one = GptpMessage(message_type=0, flags=0)
    assert two.flags == FLAG_TWO_STEP
    assert two.two_step is True
    assert one.two_step is False


def test_encode_unknown_type_raises() -> None:
    with pytest.raises(ValueError):
        encode_message(GptpMessage(message_type=0x0F))


def test_announce_fields_roundtrip() -> None:
    msg = build_announce(
        sequence_id=7,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
        priority1=140,
        origin_ns=GM_EPOCH_NS + 50_000_000,
    )
    out = decode_message(encode_message(msg))
    assert out.gm_priority1 == 140
    assert out.grandmaster_clock_id == M.PRIMARY_GM_ID
    assert out.timestamp_ns == GM_EPOCH_NS + 50_000_000


def test_pdelay_requesting_fields_roundtrip() -> None:
    msg = build_pdelay_resp(
        sequence_id=7,
        source_clock_id=M.BRIDGE_CLOCK_ID,
        request_receipt_ns=GM_EPOCH_NS + 500,
        requesting_clock_id=M.ECU_CLOCK_IDS[0],
        requesting_port=1,
    )
    out = decode_message(encode_message(msg))
    assert out.requesting_clock_id == M.ECU_CLOCK_IDS[0]
    assert out.requesting_port == 1
    assert out.timestamp_ns == GM_EPOCH_NS + 500


def test_pdelay_req_and_followup_builders_roundtrip() -> None:
    req = build_pdelay_req(
        sequence_id=9, source_clock_id=M.ECU_CLOCK_IDS[1]
    )
    fu = build_pdelay_resp_follow_up(
        sequence_id=9,
        source_clock_id=M.BRIDGE_CLOCK_ID,
        response_origin_ns=GM_EPOCH_NS + 700,
        requesting_clock_id=M.ECU_CLOCK_IDS[1],
    )
    assert decode_message(encode_message(req)) == req
    assert decode_message(encode_message(fu)) == fu


def test_splitmix_reproducible() -> None:
    a = SplitMix64(123)
    b = SplitMix64(123)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_median_values() -> None:
    assert median([3.0, 1.0, 2.0]) == 2.0
    assert median([4.0, 1.0]) == 2.5
    with pytest.raises(ValueError):
        median([])


def test_wilson_upper() -> None:
    assert round(wilson_upper_pct(0, 600), 4) == 0.6362
    assert wilson_upper_pct(0, 0) == 100.0


# ── 포트: 초기화·Pdelay ────────────────────────────────────────────────────
def test_initial_port_state() -> None:
    p = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    assert p.status is PortStatus.ACQUIRING
    assert p.local_offset_ns == 0
    assert p.expected_domain == 0


def test_first_pdelay_tick_emits_request() -> None:
    p = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    p.advance(10.0)
    assert len(p.actions) == 1
    act = p.actions[0]
    assert act.kind.name == "SEND_PDELAY_REQ"
    assert act.sequence_id == 1
    assert p.pdelay_pending is True


def test_pdelay_normal_exchange_via_sim() -> None:
    sim = M._Sim(
        seed=M._trial_seed(M.BASE_SEED, 60, 0),
        key="normal_initial_lock_steady",
        inject=False,
    )
    sim.run_until(M._script(sim, "normal_initial_lock_steady", False))
    for port in sim.ports:
        assert port.mean_path_delay_ns == 500
        assert port.pdelay_successes == 6
        assert port.pdelay_timeouts == 0
        assert port.detections == []


def test_pdelay_timeout_then_retry_due() -> None:
    p = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    p.advance(10.0)
    p.advance(159.9)
    assert p.detections == []
    p.advance(160.1)
    assert _codes(p) == ["pdelay_timeout"]
    assert p.pdelay_valid is False
    assert p.pdelay_timeouts == 1
    assert 259.9 <= p.next_timer() <= 260.2


def test_pdelay_resp_wrong_requester_ignored() -> None:
    p = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    p.advance(10.0)
    resp = build_pdelay_resp(
        sequence_id=1,
        source_clock_id=M.BRIDGE_CLOCK_ID,
        request_receipt_ns=GM_EPOCH_NS + 500,
        requesting_clock_id=M.ECU_CLOCK_IDS[1],
    )
    p.deliver(resp, 10.5)
    assert p.pdelay_has_resp is False
    assert p.mean_path_delay_ns is None


def test_pdelay_followup_without_resp_ignored() -> None:
    p = GptpPort(clock_id=M.ECU_CLOCK_IDS[0])
    p.advance(10.0)
    fu = build_pdelay_resp_follow_up(
        sequence_id=1,
        source_clock_id=M.BRIDGE_CLOCK_ID,
        response_origin_ns=GM_EPOCH_NS + 700,
        requesting_clock_id=M.ECU_CLOCK_IDS[0],
    )
    p.deliver(fu, 10.5)
    assert p.mean_path_delay_ns is None
    assert p.pdelay_valid is False


def test_clock_time_and_adjust() -> None:
    p = _port(initial_offset_ns=1_000)
    p.advance(10.0)
    assert p.local_time_ns() == GM_EPOCH_NS + 10_000_000 + 1_000
    p.adjust_clock_ns(-1_000)
    assert p.local_offset_ns == 0


def test_inject_drift_extra_ppm() -> None:
    p = _port(drift_ppm=10.0)
    p.inject_drift_extra_ppm(230.0)
    assert p.drift_ppm == 240.0


# ── 포트: 획득·잠금·검증 ─────────────────────────────────────────────────
def test_acquire_first_sample_sets_acquiring() -> None:
    p = _port(initial_offset_ns=2_000_000)
    _sync(p, 125.0, 0)
    assert p.status is PortStatus.ACQUIRING
    assert p.acq_samples == 1
    assert p.local_offset_ns == 0
    assert p.detections == []


def test_acquire_second_sample_locks() -> None:
    p = _port()
    _lock(p)
    assert p.status is PortStatus.LOCKED
    assert p.locked_once is True
    assert p.lock_time_ms is not None
    assert p.local_offset_ns == 0
    assert p.detections == []


def test_acquire_offset_and_drift_compensated() -> None:
    p = _port(initial_offset_ns=4_000_000, drift_ppm=20.0)
    _lock(p)
    assert p.status is PortStatus.LOCKED
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS
    assert math.isclose(p.servo_freq_ppm, -20.0, abs_tol=0.5)
    assert p.detections == []


def test_domain_mismatch_sync_rejected() -> None:
    p = _port()
    _lock(p)
    wrong = build_sync(
        sequence_id=2, source_clock_id=M.PRIMARY_GM_ID, domain_number=1
    )
    p.deliver(wrong, 375.0)
    assert _codes(p) == ["domain_id_mismatch"]
    assert p.domain_mismatch_count == 1
    assert p.pending_sync is None
    assert p.status is PortStatus.LOCKED


def test_domain_mismatch_followup_rejected() -> None:
    p = _port()
    _lock(p)
    sync_msg = build_sync(
        sequence_id=2, source_clock_id=M.PRIMARY_GM_ID
    )
    p.deliver(sync_msg, 375.0)
    wrong_fu = build_follow_up(
        sequence_id=2,
        source_clock_id=M.PRIMARY_GM_ID,
        origin_ns=GM_EPOCH_NS + 375_000_000,
        domain_number=1,
    )
    p.deliver(wrong_fu, 375.2)
    assert p.domain_mismatch_count == 1
    assert _codes(p) == ["domain_id_mismatch"]
    assert p.accepted_syncs == 2


def test_domain_mismatch_announce_rejected() -> None:
    p = _port()
    ann = build_announce(
        sequence_id=1,
        source_clock_id=M.BACKUP_GM_ID,
        grandmaster_clock_id=M.BACKUP_GM_ID,
        domain_number=1,
    )
    p.deliver(ann, 50.0)
    assert _codes(p) == ["domain_id_mismatch"]
    assert p.gm_clock_id == M.PRIMARY_GM_ID


def test_sequence_duplicate_detected() -> None:
    p = _port()
    _lock(p)
    accepted = p.accepted_syncs
    _sync(p, 375.0, 1)
    assert _codes(p) == ["sequence_id_dup_or_skip"]
    assert p.seq_dup_count == 1
    assert p.seq_skip_count == 0
    assert p.accepted_syncs == accepted


def test_sequence_skip_detected() -> None:
    p = _port()
    _lock(p)
    _sync(p, 375.0, 3)
    assert _codes(p) == ["sequence_id_dup_or_skip"]
    assert p.seq_skip_count == 1
    assert p.seq_dup_count == 0
    assert p.last_seq_id == 3


def test_sequence_wraparound_is_contiguous() -> None:
    p = _port()
    _sync(p, 125.0, 65_535)
    _sync(p, 250.0, 0)
    assert p.detections == []
    assert p.status is PortStatus.LOCKED


def test_followup_timeout_boundary() -> None:
    p = _port()
    _lock(p)
    _sync(p, 375.0, 2, follow=False)
    p.advance(425.001)
    assert p.detections == []
    p.advance(425.003)
    assert _codes(p) == ["followup_missing"]
    assert p.followup_missing_count == 1
    assert p.pending_sync is None


def test_followup_missing_recovers_next_pair() -> None:
    p = _port()
    _lock(p)
    _sync(p, 375.0, 2, follow=False)
    p.advance(425.003)
    _sync(p, 500.0, 3)
    assert _codes(p) == ["followup_missing"]
    assert p.status is PortStatus.LOCKED
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_orphan_followup_ignored() -> None:
    p = _port()
    _lock(p)
    fu = build_follow_up(
        sequence_id=9,
        source_clock_id=M.PRIMARY_GM_ID,
        origin_ns=GM_EPOCH_NS + 500_000_000,
    )
    p.deliver(fu, 500.0)
    assert p.detections == []
    assert p.accepted_syncs == 2


def test_correction_overflow_rejected() -> None:
    p = _port()
    _lock(p)
    wrapped = M._Sim._wrapped_correction(
        ns_to_correction_raw(GM_BRIDGE_DELAY_NS + BRIDGE_RESIDENCE_NS)
    )
    _sync(p, 375.0, 2, corr_fu_override=wrapped)
    assert _codes(p) == ["correction_field_overflow"]
    assert p.correction_overflow_count == 1
    assert p.pending_sync is None
    assert p.accepted_syncs == 2


def test_timestamp_inversion_rejected() -> None:
    p = _port()
    _lock(p)
    last_origin = p.last_origin_ns
    _sync(
        p,
        375.0,
        2,
        origin_override=(last_origin or 0) - 2_000_000,
    )
    assert _codes(p) == ["timestamp_inversion"]
    assert p.inversion_count == 1
    assert p.last_origin_ns == last_origin


def test_timestamp_inversion_recovers_next_pair() -> None:
    p = _port()
    _lock(p)
    last_origin = p.last_origin_ns or 0
    _sync(p, 375.0, 2, origin_override=last_origin - 2_000_000)
    _sync(p, 500.0, 3)
    assert _codes(p) == ["timestamp_inversion"]
    assert p.status is PortStatus.LOCKED
    assert p.last_origin_ns is not None
    assert p.last_origin_ns > last_origin


def test_step_forward_rolls_back() -> None:
    p = _port()
    _lock(p)
    p.inject_step_ns(5_000_000)
    _sync(p, 375.0, 2)
    assert _codes(p) == ["step_jump_forward"]
    assert p.step_forward_count == 1
    assert p.step_rollbacks == 1
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_step_backward_rolls_back() -> None:
    p = _port()
    _lock(p)
    p.inject_step_ns(-3_000_000)
    _sync(p, 375.0, 2)
    assert _codes(p) == ["step_jump_backward"]
    assert p.step_backward_count == 1
    assert p.step_rollbacks == 1
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_small_offset_within_band_not_step() -> None:
    p = _port()
    _lock(p)
    p.inject_step_ns(1_000)
    _sync(p, 375.0, 2)
    assert p.detections == []
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_drift_excess_detected_and_compensated() -> None:
    p = _port()
    _lock(p)
    p.inject_drift_extra_ppm(230.0)
    _sync(p, 375.0, 2)
    _sync(p, 500.0, 3)
    assert _codes(p) == ["clock_drift_excess"]
    assert p.drift_excess_count == 2
    assert abs(p.servo_freq_ppm + p.drift_ppm) < 5.0
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_asymmetric_path_delay_rejected() -> None:
    p = _port()
    _lock(p)
    _sync(p, 375.0, 2, extra_ns=4_000)
    assert _codes(p) == ["asymmetric_path_delay"]
    assert p.asym_rejections == 1
    assert p.local_offset_ns == 0


def test_asymmetric_burst_then_normal_recovers() -> None:
    p = _port()
    _lock(p)
    _sync(p, 375.0, 2, extra_ns=4_000)
    _sync(p, 500.0, 3)
    assert _codes(p) == ["asymmetric_path_delay"]
    assert p.status is PortStatus.LOCKED
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_sync_timeout_boundary() -> None:
    p = _port()
    _lock(p)
    last_sync_t = p.last_sync_t_ms or 0.0
    p.advance(last_sync_t + 999.9)
    assert p.detections == []
    p.advance(last_sync_t + 1_000.0)
    assert _codes(p) == ["sync_timeout"]
    assert p.sync_timeouts == 1
    assert p.status is PortStatus.HOLDOVER


def test_sync_timeout_resume_relocks() -> None:
    p = _port()
    _lock(p)
    last_sync_t = p.last_sync_t_ms or 0.0
    p.advance(last_sync_t + 1_000.0)
    _sync(p, 1_375.0, 2)
    assert _codes(p) == ["sync_timeout"]
    assert p.status is PortStatus.LOCKED
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_gm_timeout_then_failover_slow() -> None:
    p = _port()
    ann = build_announce(
        sequence_id=0,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
        origin_ns=GM_EPOCH_NS + 50_000_000,
    )
    p.deliver(ann, 50.15)
    _lock(p)
    p.advance(800.2)
    assert p.gm_lost is True
    assert p.status is PortStatus.HOLDOVER
    assert p.detections == []
    p.advance(1_050.2)
    assert _codes(p) == ["gm_failover_slow"]
    assert p.gm_failover_slow_count == 1


def test_backup_announce_adopts_and_relocks() -> None:
    p = _port()
    ann = build_announce(
        sequence_id=0,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
        origin_ns=GM_EPOCH_NS + 50_000_000,
    )
    p.deliver(ann, 50.15)
    _lock(p)
    p.advance(1_050.2)
    backup = build_announce(
        sequence_id=1_000,
        source_clock_id=M.BACKUP_GM_ID,
        grandmaster_clock_id=M.BACKUP_GM_ID,
        priority1=140,
        origin_ns=GM_EPOCH_NS + 1_100_000_000,
    )
    p.deliver(backup, 1_100.0)
    assert p.gm_clock_id == M.BACKUP_GM_ID
    assert p.gm_changes == 1
    assert p.status is PortStatus.ACQUIRING
    _sync(p, 1_125.0, 0, gm_id=M.BACKUP_GM_ID)
    _sync(p, 1_250.0, 1, gm_id=M.BACKUP_GM_ID)
    assert p.status is PortStatus.LOCKED
    assert abs(p.local_offset_ns) <= F.LOCK_BAND_NS


def test_announce_change_resets_sequence_without_false_alarm() -> None:
    p = _port()
    ann = build_announce(
        sequence_id=0,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
    )
    p.deliver(ann, 50.15)
    _lock(p)
    backup = build_announce(
        sequence_id=500,
        source_clock_id=M.BACKUP_GM_ID,
        grandmaster_clock_id=M.BACKUP_GM_ID,
        priority1=140,
    )
    p.deliver(backup, 400.0)
    _sync(p, 425.0, 7, gm_id=M.BACKUP_GM_ID)
    _sync(p, 550.0, 8, gm_id=M.BACKUP_GM_ID)
    assert p.detections == []
    assert p.status is PortStatus.LOCKED


def test_periodic_announce_keeps_sync_timeout_armed() -> None:
    p = _port()
    ann = build_announce(
        sequence_id=0,
        source_clock_id=M.PRIMARY_GM_ID,
        grandmaster_clock_id=M.PRIMARY_GM_ID,
    )
    p.deliver(ann, 50.15)
    _lock(p)
    last_sync_t = p.last_sync_t_ms or 0.0
    for k in range(1, 5):
        later = build_announce(
            sequence_id=k,
            source_clock_id=M.PRIMARY_GM_ID,
            grandmaster_clock_id=M.PRIMARY_GM_ID,
        )
        p.deliver(later, 50.15 + 250.0 * k)
    p.advance(last_sync_t + 1_000.1)
    assert _codes(p) == ["sync_timeout"]


# ── 시나리오·실험·게이트 계약 ────────────────────────────────────────────────
def test_thirteen_scenarios_and_order() -> None:
    keys = [s.key for s in M.SCENARIOS]
    assert len(keys) == 13
    assert len(set(keys)) == 13
    assert len({s.fault_kind for s in M.SCENARIOS}) == 13
    assert [s.key for s in M.SCENARIOS] == list(G.SCENARIO_CONTRACT)


def test_fault_reasons_twelve_with_meanings() -> None:
    assert len(F.FAULT_REASONS) == 12
    assert all(F.REASON_MEANINGS[r] for r in F.FAULT_REASONS)
    assert set(F.REASON_MEANINGS) == set(F.FAULT_REASONS)


def test_normal_suites_three() -> None:
    assert M.NORMAL_SUITES == (
        "normal_initial_lock_steady",
        "normal_pdelay_refresh",
        "normal_fast_gm_failover",
    )


def test_normal_block_full(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["false_positive_rate_pct"] == 0.0
    assert normal["wilson95_upper_pct"] == 0.6362
    assert normal["ecus_locked"] == 2400
    assert normal["max_abs_final_offset_ns"] == 0
    assert normal["pdelay_successes"] == 14_400
    assert normal["accepted_syncs"] == 52_000


def test_normal_suite_initial(run: dict[str, Any]) -> None:
    row = run["normal"]["suites"]["normal_initial_lock_steady"]
    assert row["trials"] == 200
    assert row["false_alarms"] == 0
    assert row["ecus_locked"] == 800
    assert row["accepted_syncs"] == 18_400
    assert row["lock_time_max_ms"] == pytest.approx(250.2025, abs=0.001)


def test_normal_suite_pdelay_refresh(run: dict[str, Any]) -> None:
    row = run["normal"]["suites"]["normal_pdelay_refresh"]
    assert row["trials"] == 200
    assert row["false_alarms"] == 0
    assert row["pdelay_successes"] == 4_800
    assert row["accepted_syncs"] == 16_000


def test_normal_suite_fast_failover(run: dict[str, Any]) -> None:
    row = run["normal"]["suites"]["normal_fast_gm_failover"]
    assert row["trials"] == 200
    assert row["false_alarms"] == 0
    assert row["backup_adopted_all"] == 200
    assert row["lock_time_max_ms"] == pytest.approx(1_850.2025, abs=0.001)


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIOS if s.detection == "detected"]
)
def test_detected_scenarios_full_run(run: dict[str, Any], key: str) -> None:
    scn = run["scenarios"][key]
    contract = G.SCENARIO_CONTRACT[key]
    assert scn["trials"] == 200
    assert scn["detected"] == 200
    assert scn["recovered"] == 200
    assert scn["reason_counts"] == {
        contract["reason"]: contract["reason_count"]
    }
    assert scn["latency_ms"]["median"] == contract["median"]
    assert scn["final_status_counts"] == {"LOCKED": 200}
    assert scn["final_offset_ns"]["min"] == 0
    assert scn["final_offset_ns"]["max"] == 0
    assert scn["other_ecus_clean"] == 200
    assert scn["control_false_alarms"] == 0
    assert scn["control_final_state_counts"] == {"LOCKED": 200}


def test_sequence_dup_and_skip_split(run: dict[str, Any]) -> None:
    scn = run["scenarios"]["sequence_id_dup_or_skip"]
    assert scn["dup_ok"] == 100
    assert scn["skip_ok"] == 100
    assert scn["latency_ms"]["min"] == 0.002
    assert scn["latency_ms"]["max"] == 1.002


def test_limitation_standing_asymmetry(run: dict[str, Any]) -> None:
    scn = run["scenarios"]["standing_asymmetry_600ns_unseen"]
    assert scn["trials"] == 200
    assert scn["detected"] == 0
    assert scn["recovered"] == 0
    assert scn["reason_counts"] == {}
    assert scn["latency_ms"] is None
    assert scn["final_offset_ns"]["min"] == -612
    assert scn["final_offset_ns"]["max"] == -612
    assert scn["final_status_counts"] == {"LOCKED": 200}
    assert scn["control_false_alarms"] == 0


def test_all_scenarios_control_zero(run: dict[str, Any]) -> None:
    for spec in M.SCENARIOS:
        scn = run["scenarios"][spec.key]
        assert scn["control_false_alarms"] == 0
        assert scn["control_final_state_counts"] == {"LOCKED": 200}


def test_totals_full_run(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["fault_scenarios"] == 13
    assert tot["detected_scenarios"] == 12
    assert tot["limitation_scenarios"] == 1
    assert tot["detected"] == 2400
    assert tot["recovered"] == 2400
    assert tot["detection_rate_pct"] == 100.0
    assert tot["recovery_rate_pct"] == 100.0
    assert tot["limitation_detected"] == 0
    assert tot["control_trials"] == 2600
    assert tot["control_false_alarms"] == 0
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0


def test_vectors_roundtrip_all_true(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["header_len"] == 34
    assert all(vec["roundtrip"].values())
    assert vec["overflow_detected"] is True
    assert vec["fault_target"] == "ECU2_ADAS"
    assert vec["thresholds"]["sync_timeout_ms"] == 1000.0
    assert vec["environment"]["asym_burst_ns"] == 4000.0


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIOS])
def test_control_trials_have_no_detection(key: str) -> None:
    seed = M._trial_seed(M.BASE_SEED, 2, 0)
    subtype = "dup" if G.SCENARIO_CONTRACT[key]["median"] else "skip"
    if not subtype:
        subtype = "dup"
    out = M.run_trial(key, seed, inject=False, subtype=subtype)
    assert out.detected is False
    assert out.other_detections == 0
    assert out.final_status == "LOCKED"
    assert out.final_offset_ns == 0


def test_replay_is_deterministic() -> None:
    seed = M._trial_seed(M.BASE_SEED, 2, 0)
    a = M.run_trial("sync_timeout", seed, inject=True)
    b = M.run_trial("sync_timeout", seed, inject=True)
    assert a == b
    assert a.latency_ms == 875.002


def test_replay_sequence_skip() -> None:
    seed = M._trial_seed(M.BASE_SEED, 13, 1)
    out = M.run_trial(
        "sequence_id_dup_or_skip", seed, inject=True, subtype="skip"
    )
    assert out.detected is True
    assert out.recovered is True
    assert out.checks["one_skip"] is True


def test_gate_all_checks_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 242


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["codec"] == {"passed": 63, "total": 63}
    assert groups["protocol"] == {"passed": 25, "total": 25}
    assert groups["normal"] == {"passed": 23, "total": 23}
    assert groups["scenario"] == {"passed": 117, "total": 117}
    assert groups["contract"] == {"passed": 12, "total": 12}
    assert groups["replay"] == {"passed": 2, "total": 2}


def test_gate_flags_reduced_run() -> None:
    small = M.run_experiment(normal_trials=2, fault_trials=2)
    checks = G.evaluate(small)
    assert any(not c["ok"] for c in checks)


def test_signal_catalog_matches_reasons(run: dict[str, Any]) -> None:
    catalog = run["signal_catalog"]
    assert [row["reason"] for row in catalog] == list(F.FAULT_REASONS)
    assert all(row["meaning"] for row in catalog)


def test_render_text_mentions_verdict(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "summary": {
            "passed": passed,
            "total": len(checks),
            "verdict": "PASS",
            "exit_code": 0,
        },
        "checks": checks,
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
    }
    text = G.render_text(gate)
    assert "차량 SW QA #7" in text
    assert "PASS (242/242)" in text


def test_gate_main_from_json(
    run: dict[str, Any], tmp_path: Path
) -> None:
    run_path = tmp_path / "run.json"
    run_path.write_text(
        json.dumps(run, ensure_ascii=False), encoding="utf-8"
    )
    gate_path = tmp_path / "gate.json"
    txt_path = tmp_path / "gate-run.txt"
    code = G.main(
        [
            "--from-json",
            str(run_path),
            "--gate-json",
            str(gate_path),
            "--txt",
            str(txt_path),
        ]
    )
    assert code == 0
    saved = json.loads(gate_path.read_text(encoding="utf-8"))
    assert saved["summary"]["verdict"] == "PASS"
    assert saved["summary"]["total"] == 242
    assert "PASS (242/242)" in txt_path.read_text(encoding="utf-8")
