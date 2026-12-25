"""차량 SW QA #2 — 가상 UDS 진단·DTC 디바운싱·NRC 결함 주입 단위 테스트.

ISO-TP 세그먼트/재조립, UDS 서버 응답 계약(NRC·세션·보안·DID·DTC), DTC
디바운서 상태 전이, 가상 채널 타임아웃(P2/P2*/N_Cr), 시나리오 시행과 게이트
프로토콜 검사를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.uds_diagnostics import gate_uds02 as G
from experiments.vehicle_sw.uds_diagnostics import isotp
from experiments.vehicle_sw.uds_diagnostics import uds_server as S
from experiments.vehicle_sw.uds_diagnostics import uds_sim as M
from experiments.vehicle_sw.uds_diagnostics.isotp import (
    IsotpError,
    IsotpLengthError,
    IsoTpReassembler,
    IsotpSequenceError,
)
from experiments.vehicle_sw.uds_diagnostics.uds_server import (
    ServerFaults,
    SplitMix64,
    UdsServer,
    mock_key_from_seed,
)


def _ready_extended(seed: int = 1, faults: ServerFaults | None = None) -> UdsServer:
    server = UdsServer(seed, faults)
    server.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    return server


def _unlock(server: UdsServer, t: float = 1.0) -> float:
    plan = server.handle(M.req_security_seed(), t)
    assert plan.final is not None and plan.final[:2] == bytes([0x67, 0x01])
    seed_value = int.from_bytes(plan.final[2:6], "big")
    plan = server.handle(M.req_security_key(mock_key_from_seed(seed_value)), t + 1.0)
    assert plan.final == bytes([0x67, 0x02])
    return t + 2.0


# ── 1. ISO-TP 코덱 ───────────────────────────────────────────────────────────
def test_sf_pci_vector_and_padding() -> None:
    frames = isotp.encode_isotp(bytes([0x22, 0xF1, 0x90]))
    assert len(frames) == 1
    assert frames[0].hex().upper() == "0322F190CCCCCCCC"
    assert len(frames[0]) == isotp.CAN_FRAME_BYTES


def test_mf_pci_vector_and_cf_sequence() -> None:
    frames = isotp.encode_isotp(bytes(range(20)))
    assert len(frames) == 3
    assert frames[0][:2] == bytes([0x10, 0x14])
    assert frames[1][0] == 0x21
    assert frames[2][0] == 0x22
    assert frames[0][2:8] == bytes(range(6))
    assert frames[1][1:8] == bytes(range(6, 13))


@pytest.mark.parametrize("length", [1, 7, 8, 20, 64, 120, 300])
def test_roundtrip_lengths(length: int) -> None:
    payload = bytes((i * 11 + 5) & 0xFF for i in range(length))
    frames = isotp.encode_isotp(payload)
    reasm = IsoTpReassembler()
    out: bytes | None = None
    for frame in frames:
        assert len(frame) == isotp.CAN_FRAME_BYTES
        out = reasm.feed(frame)
    assert out == payload
    assert not reasm.in_progress


def test_cf_sequence_wraps_at_15() -> None:
    frames = isotp.encode_isotp(bytes(120))
    seqs = [frame[0] & 0x0F for frame in frames[1:]]
    assert seqs == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 0, 1]


def test_sequence_error_raises() -> None:
    frames = isotp.encode_isotp(bytes(range(20)))
    reasm = IsoTpReassembler()
    assert reasm.feed(frames[0]) is None
    bad = bytes([0x22]) + frames[1][1:]
    with pytest.raises(IsotpSequenceError) as excinfo:
        reasm.feed(bad)
    assert excinfo.value.expected == 1
    assert excinfo.value.got == 2
    assert reasm.sequence_errors == 1


def test_length_guard() -> None:
    assert len(isotp.encode_isotp(bytes(4095))) == 1 + 585
    with pytest.raises(IsotpLengthError):
        isotp.encode_isotp(bytes(4096))
    with pytest.raises(IsotpLengthError):
        isotp.encode_isotp(b"")


def test_flow_control_and_parse_frame() -> None:
    fc = isotp.flow_control(isotp.FLOW_STATUS_CTS, 0, 5)
    assert fc.hex().upper() == "300005CCCCCCCCCC"
    parsed = isotp.parse_frame(fc)
    assert parsed.kind == "FC"
    assert parsed.flow_status == 0
    assert parsed.block_size == 0
    assert parsed.st_min == 5
    wait = isotp.parse_frame(isotp.flow_control(isotp.FLOW_STATUS_WAIT, 2, 10))
    assert wait.flow_status == 1 and wait.block_size == 2 and wait.st_min == 10


def test_parse_frame_rejects_malformed() -> None:
    with pytest.raises(IsotpError):
        isotp.parse_frame(b"\x03\x22\xF1")
    with pytest.raises(IsotpError):
        isotp.parse_frame(bytes([0x00]) + bytes(7))
    with pytest.raises(IsotpError):
        isotp.parse_frame(bytes([0x10, 0x05]) + bytes(6))
    with pytest.raises(IsotpError):
        isotp.parse_frame(bytes([0x40]) + bytes(7))


# ── 2. UDS 서버 — NRC·세션 ───────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("payload", "expected_nrc"),
    [
        (bytes([0x2E, 0xF1, 0x90, 0x00]), 0x11),
        (bytes([0x10, 0x05]), 0x12),
        (bytes([0x10]), 0x13),
        (bytes([0x22, 0xF1]), 0x13),
        (bytes([0x22, 0xF1, 0xA0]), 0x33),
        (bytes([0x14, 0xFF, 0xFF, 0xFF]), 0x7F),
        (bytes([0x27, 0x01]), 0x7E),
        (bytes([0x22, 0x12, 0x34]), 0x31),
        (bytes([0x3E, 0x05]), 0x12),
        (bytes([0x3E]), 0x13),
    ],
)
def test_default_session_nrc_vectors(payload: bytes, expected_nrc: int) -> None:
    server = UdsServer(1)
    plan = server.handle(payload, 0.0)
    assert plan.final is not None
    assert plan.final[:2] == bytes([0x7F, payload[0] or 0x00]) or payload[0] == 0x00
    assert plan.final[2] == expected_nrc


def test_extended_session_probes() -> None:
    server = _ready_extended(2)
    key_len = server.handle(bytes([0x27, 0x02, 0x11, 0x22, 0x33]), 1.0)
    assert key_len.final == bytes([0x7F, 0x27, 0x13])
    bad_sub = server.handle(bytes([0x27, 0x04]), 2.0)
    assert bad_sub.final == bytes([0x7F, 0x27, 0x12])
    bad_seq = server.handle(M.req_security_key(0x01020304), 3.0)
    assert bad_seq.final == bytes([0x7F, 0x27, 0x24])


def test_session_control_positive_encodes_p2() -> None:
    server = UdsServer(3)
    plan = server.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    assert plan.final == bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    plan = server.handle(M.req_session(S.SESSION_DEFAULT), 1.0)
    assert plan.final == bytes([0x50, 0x01])
    assert server.session == S.SESSION_DEFAULT


def test_s3_timeout_downgrades_and_locks() -> None:
    server = _ready_extended(4)
    _unlock(server, 1.0)
    assert server.security_unlocked is True
    # TesterPresent 없이 S3 5,000 ms 초과
    plan = server.handle(M.req_read_did(0xF1A0), 6000.0)
    assert plan.final == bytes([0x7F, 0x22, 0x33])
    assert server.session == S.SESSION_DEFAULT
    assert server.security_unlocked is False
    plan = server.handle(M.req_security_seed(), 6001.0)
    assert plan.final == bytes([0x7F, 0x27, 0x7E])


def test_tester_present_extends_s3() -> None:
    server = _ready_extended(5)
    assert server.handle(M.req_tester_present(), 4000.0).final == bytes([0x7E, 0x00])
    plan = server.handle(M.req_clear_dtc(), 6000.0)
    assert plan.final == bytes([0x54])
    assert server.session == S.SESSION_EXTENDED


def test_tester_present_suppress_bit() -> None:
    server = UdsServer(6)
    assert server.handle(bytes([0x3E, 0x80]), 0.0).final is None
    assert server.handle(M.req_session(0x83), 1.0).final is None
    assert server.session == S.SESSION_EXTENDED


def test_s3_timeout_ignored_fault_keeps_session() -> None:
    server = _ready_extended(7, ServerFaults(ignore_s3_timeout=True))
    _unlock(server, 1.0)
    plan = server.handle(M.req_read_did(0xF1A0), 6000.0)
    assert plan.final is not None
    assert plan.final[:3] == bytes([0x62, 0xF1, 0xA0])
    assert server.session == S.SESSION_EXTENDED


# ── 3. UDS 서버 — 보안 접근·DID ──────────────────────────────────────────────
def test_seed_key_mock_vector() -> None:
    assert mock_key_from_seed(0x12345678) == 0x1CD09558
    assert mock_key_from_seed(0) == 0x5A5A5A5A


def test_security_unlock_and_protected_did() -> None:
    server = _ready_extended(8)
    locked = server.handle(M.req_read_did(0xF1A0), 1.0)
    assert locked.final == bytes([0x7F, 0x22, 0x33])
    _unlock(server, 2.0)
    unlocked = server.handle(M.req_read_did(0xF1A0), 5.0)
    assert unlocked.final is not None
    assert unlocked.final[:3] == bytes([0x62, 0xF1, 0xA0])
    assert unlocked.final[3:] == S.CAL_SIGNATURE


def test_security_invalid_key_and_lockout() -> None:
    server = _ready_extended(9)
    now = 1.0
    for _ in range(S.SECURITY_FAIL_ATTEMPTS):
        seed_plan = server.handle(M.req_security_seed(), now)
        assert seed_plan.final is not None
        assert seed_plan.final[:2] == bytes([0x67, 0x01])
        seed_value = int.from_bytes(seed_plan.final[2:6], "big")
        wrong = server.handle(
            M.req_security_key(mock_key_from_seed(seed_value) ^ 0x10), now + 1.0
        )
        assert wrong.final == bytes([0x7F, 0x27, 0x35])
        now += 2.0
    assert server.security_lock_events == 1
    locked = server.handle(M.req_security_seed(), now)
    assert locked.final == bytes([0x7F, 0x27, 0x37])
    lock_until = server.security_lock_until_ms
    lock_t = now - 1.0
    server.handle(M.req_tester_present(), lock_t + 4000.0)
    server.handle(M.req_tester_present(), lock_t + 8000.0)
    released = server.handle(M.req_security_seed(), lock_until + 1.0)
    assert released.final is not None and released.final[:2] == bytes([0x67, 0x01])
    assert server.security_fail_count == 0


def test_security_no_lockout_fault() -> None:
    server = _ready_extended(10, ServerFaults(no_lockout=True))
    now = 1.0
    for _ in range(S.SECURITY_FAIL_ATTEMPTS):
        seed_plan = server.handle(M.req_security_seed(), now)
        assert seed_plan.final is not None
        seed_value = int.from_bytes(seed_plan.final[2:6], "big")
        server.handle(
            M.req_security_key(mock_key_from_seed(seed_value) ^ 0x10), now + 1.0
        )
        now += 2.0
    probe = server.handle(M.req_security_seed(), now)
    assert probe.final is not None and probe.final[:2] == bytes([0x67, 0x01])
    assert server.security_lock_events == 0


def test_protected_did_skip_security_fault() -> None:
    server = UdsServer(11, ServerFaults(skip_security_check=True))
    plan = server.handle(M.req_read_did(0xF1A0), 0.0)
    assert plan.final is not None
    assert plan.final[:3] == bytes([0x62, 0xF1, 0xA0])


def test_read_did_public_vin_and_unknown() -> None:
    server = UdsServer(12)
    plan = server.handle(M.req_read_did(0xF190), 0.0)
    assert plan.final == bytes([0x62, 0xF1, 0x90]) + S.VIN
    assert len(plan.final or b"") == 20
    unknown = server.handle(M.req_read_did(0x1234), 1.0)
    assert unknown.final == bytes([0x7F, 0x22, 0x31])
    truncated = server.handle(bytes([0x22, 0xF1]), 2.0)
    assert truncated.final == bytes([0x7F, 0x22, 0x13])


# ── 4. DTC 디바운싱 ──────────────────────────────────────────────────────────
def _feed(server: UdsServer, pattern: list[bool], start: float = 1.0) -> float:
    t = start
    for failed in pattern:
        server.sample_dtc(0, failed, t)
        t += S.SAMPLE_PERIOD_MS
    return t


def test_dtc_debounce_lifecycle() -> None:
    server = _ready_extended(13)
    _feed(server, [True] * 2)
    assert server.dtcs[0].state == "PREFAILED"
    assert server.dtcs[0].status == 0
    _feed(server, [True], start=21.0)
    assert server.dtcs[0].state == "FAILED"
    assert server.dtcs[0].status & S.DTC_TEST_FAILED
    assert not (server.dtcs[0].status & S.DTC_CONFIRMED)
    _feed(server, [True] * 3, start=31.0)
    assert server.dtcs[0].state == "CONFIRMED"
    assert server.dtcs[0].status == 0xAF
    assert server.dtcs[0].confirmed_at_sample == 6
    t = _feed(server, [False] * 2, start=61.0)
    assert server.dtcs[0].status & S.DTC_TEST_FAILED
    _feed(server, [False], start=t)
    assert server.dtcs[0].state == "HEALED"
    assert server.dtcs[0].status == 0x28
    assert server.dtcs[0].healed_at_sample == 9
    server.handle(M.req_clear_dtc(), 200.0)
    assert server.dtcs[0].status == 0
    assert server.dtcs[0].state == "PASSED"


def test_dtc_chatter_does_not_confirm() -> None:
    server = _ready_extended(14)
    t = 1.0
    for _ in range(30):
        for failed in (True, True, False):
            server.sample_dtc(0, failed, t)
            t += S.SAMPLE_PERIOD_MS
    assert server.dtcs[0].status == 0
    assert server.dtcs[0].confirmed_at_sample is None
    _feed(server, [True] * 3, start=t)
    assert server.dtcs[0].status & S.DTC_TEST_FAILED
    assert not (server.dtcs[0].status & S.DTC_CONFIRMED)


def test_dtc_chatter_fault_confirms() -> None:
    server = _ready_extended(15, ServerFaults(confirm_on_chatter=True))
    t = 1.0
    for _ in range(30):
        for failed in (True, True, False):
            server.sample_dtc(0, failed, t)
            t += S.SAMPLE_PERIOD_MS
    assert server.dtcs[0].status & S.DTC_CONFIRMED
    assert server.dtcs[0].confirmed_at_sample == 8


def test_dtc_confirm_early_and_late_faults() -> None:
    early = _ready_extended(16, ServerFaults(confirm_offset=-1))
    _feed(early, [True] * 5)
    assert early.dtcs[0].status & S.DTC_CONFIRMED
    late = _ready_extended(17, ServerFaults(confirm_offset=1))
    _feed(late, [True] * 6)
    assert not (late.dtcs[0].status & S.DTC_CONFIRMED)
    _feed(late, [True], start=61.0)
    assert late.dtcs[0].status & S.DTC_CONFIRMED


def test_dtc_heal_early_and_stuck_faults() -> None:
    early = _ready_extended(18, ServerFaults(heal_early=True))
    _feed(early, [True] * 6)
    _feed(early, [False], start=61.0)
    assert early.dtcs[0].state == "HEALED"
    stuck = _ready_extended(19, ServerFaults(heal_stuck=True))
    _feed(stuck, [True] * 6)
    _feed(stuck, [False] * 3, start=61.0)
    assert stuck.dtcs[0].status & S.DTC_TEST_FAILED


def test_dtc_read_status_mask() -> None:
    server = _ready_extended(20)
    _feed(server, [True] * 6)
    mask_failed = server.handle(M.req_read_dtc(S.DTC_TEST_FAILED), 100.0)
    assert mask_failed.final is not None and len(mask_failed.final) == 7
    assert mask_failed.final[3:6] == S.DTC_MOTOR_TORQUE.to_bytes(3, "big")
    assert mask_failed.final[6] == 0xAF
    mask_pending = server.handle(M.req_read_dtc(S.DTC_PENDING), 101.0)
    assert mask_pending.final is not None and len(mask_pending.final) == 7
    mask_none = server.handle(
        M.req_read_dtc(S.DTC_TEST_NOT_COMPLETED_SINCE_CLEAR), 102.0
    )
    assert mask_none.final == bytes([0x59, 0x02, 0xFF])
    count = server.handle(M.req_dtc_count(S.DTC_CONFIRMED), 103.0)
    assert count.final == bytes([0x59, 0x01, 0xFF, 0x00, 0x00, 0x01])
    unsupported = server.handle(bytes([0x19, 0x0A]), 104.0)
    assert unsupported.final == bytes([0x7F, 0x19, 0x12])


# ── 5. ClearDTC 조건 ─────────────────────────────────────────────────────────
def test_clear_conditions() -> None:
    server = _ready_extended(21)
    _feed(server, [True] * 6)
    driving = server.handle(M.req_clear_dtc(), 100.0)
    assert driving.final == bytes([0x7F, 0x14, 0x22])
    server.vehicle_speed_kph = 30.0
    still_active = server.handle(M.req_clear_dtc(), 101.0)
    assert still_active.final == bytes([0x7F, 0x14, 0x22])
    server.vehicle_speed_kph = 0.0
    _feed(server, [False] * 3, start=102.0)
    ok = server.handle(M.req_clear_dtc(), 200.0)
    assert ok.final == bytes([0x54])
    assert server.dtcs[0].status == 0
    assert server.clear_count == 1


def test_clear_faults() -> None:
    ignores = _ready_extended(22, ServerFaults(clear_ignores_conditions=True))
    _feed(ignores, [True] * 6)
    ignores.vehicle_speed_kph = 30.0
    assert ignores.handle(M.req_clear_dtc(), 100.0).final == bytes([0x54])
    refuses = _ready_extended(23, ServerFaults(clear_refuses_valid=True))
    assert refuses.handle(M.req_clear_dtc(), 100.0).final == bytes([0x7F, 0x14, 0x22])


def test_clear_requires_extended_and_all_group() -> None:
    server = UdsServer(24)
    assert server.handle(M.req_clear_dtc(), 0.0).final == bytes([0x7F, 0x14, 0x7F])
    server = _ready_extended(25)
    wrong_group = server.handle(bytes([0x14, 0x00, 0x00, 0x01]), 1.0)
    assert wrong_group.final == bytes([0x7F, 0x14, 0x31])
    bad_len = server.handle(bytes([0x14, 0xFF]), 2.0)
    assert bad_len.final == bytes([0x7F, 0x14, 0x13])


# ── 6. 가상 채널·테스터 타임아웃 ────────────────────────────────────────────
def test_transact_fast_single_frame() -> None:
    server = UdsServer(26)
    out = M.transact(server, M.req_read_did(0xF1A0), 0.0)
    assert out.timeout is None
    assert out.payload == bytes([0x7F, 0x22, 0x33])
    assert out.frames_rx == 1
    assert out.fc_sent == 0
    assert 2.0 < out.elapsed_ms < S.P2_MS
    short = M.transact(server, M.req_session(S.SESSION_EXTENDED), 100.0)
    assert short.payload == bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    assert short.frames_rx == 1


def test_transact_slow_pending_and_multiframe() -> None:
    server = _ready_extended(27)
    out = M.transact(server, M.req_read_dtc(0xFF), 0.0)
    assert out.payload == bytes([0x59, 0x02, 0xFF])
    assert out.pending_seen is True
    assert out.frames_rx == 2
    assert S.P2_MS < out.elapsed_ms < S.P2_STAR_MS
    vin = M.transact(server, M.req_read_did(0xF190), 200.0)
    assert vin.payload == bytes([0x62, 0xF1, 0x90]) + S.VIN
    assert vin.frames_rx == 3
    assert vin.fc_sent == 1
    assert vin.sequence_errors == 0


def test_transact_p2_timeout_and_response_lost() -> None:
    server = UdsServer(28)
    delayed = M.transact(
        server, M.req_read_did(0xF187), 0.0, M.ChannelFault(extra_final_delay_ms=80.0)
    )
    assert delayed.payload is None
    assert delayed.timeout == "P2"
    assert delayed.elapsed_ms == pytest.approx(S.P2_MS)
    lost = M.transact(
        server, M.req_read_did(0xF187), 0.0, M.ChannelFault(drop_final=True)
    )
    assert lost.timeout == "P2"


def test_transact_p2star_timeout() -> None:
    server = _ready_extended(29)
    out = M.transact(
        server,
        M.req_read_dtc(0xFF),
        0.0,
        M.ChannelFault(extra_final_delay_ms=5100.0),
    )
    assert out.timeout == "P2*"
    assert out.pending_seen is True
    assert out.elapsed_ms > S.P2_STAR_MS
    assert out.elapsed_ms < S.P2_STAR_MS + 100.0


def test_transact_pending_missing_timeout() -> None:
    server = _ready_extended(30)
    out = M.transact(
        server, M.req_read_dtc(0xFF), 0.0, M.ChannelFault(drop_pending=True)
    )
    assert out.timeout == "P2"
    assert out.pending_seen is False


def test_transact_cf_loss_ncr_timeout() -> None:
    server = UdsServer(31)
    out = M.transact(
        server, M.req_read_did(0xF190), 0.0, M.ChannelFault(drop_cf_number=2)
    )
    assert out.timeout == "N_CR"
    assert out.frames_rx == 2
    assert S.N_CR_MS < out.elapsed_ms < S.N_CR_MS + 40.0
    healthy = M.transact(server, M.req_read_did(0xF190), 0.0)
    assert healthy.payload == bytes([0x62, 0xF1, 0x90]) + S.VIN


def test_transact_rejects_multiframe_request() -> None:
    server = UdsServer(32)
    with pytest.raises(ValueError):
        M.transact(server, bytes(10), 0.0)


# ── 7. 시나리오·게이트 ───────────────────────────────────────────────────────
@pytest.mark.parametrize("key", list(M.SCENARIO_BY_KEY))
def test_each_scenario_detects_fault_and_control_clean(key: str) -> None:
    fault = M.run_trial(key, 555_001, faults_on=True)
    control = M.run_trial(key, 555_001, faults_on=False)
    spec = M.SCENARIO_BY_KEY[key]
    assert fault.detected is True
    assert fault.reason == spec.expected_reason
    assert fault.latency_ms is not None
    low, high = spec.latency_window_ms
    assert low <= fault.latency_ms <= high
    assert control.detected is False
    assert control.reason == ""


def test_scenario_count_and_fault_kinds() -> None:
    assert len(M.SCENARIOS) == 17
    assert len({s.key for s in M.SCENARIOS}) == 17
    assert len({s.fault_kind for s in M.SCENARIOS}) == 16


def test_normal_trials_have_no_anomaly() -> None:
    for seed in (1_000_001, 1_000_002, 1_000_003):
        bad, detail = M._normal_diagnostic_trial(seed)
        assert bad is False
        assert detail["pending_steps"] == 2
        assert detail["multiframe_steps"] == 3
        assert detail["timeouts"] == 0
    bad_dtc, dtc_detail = M._normal_dtc_trial(1_000_001)
    assert bad_dtc is False
    assert dtc_detail["status_after_confirm"] == "0xAF"
    assert dtc_detail["status_after_heal"] == "0x28"
    assert dtc_detail["cleared_records"] == 0


def test_run_experiment_small_is_deterministic() -> None:
    first = M.run_experiment(normal_trials=1, fault_trials=1)
    second = M.run_experiment(normal_trials=1, fault_trials=1)
    assert first["scenario_order"] == second["scenario_order"]
    assert first["normal"]["requests_total"] == 12
    assert first["totals"]["fault_scenarios"] == 17
    assert first["totals"]["fault_trials"] == 17
    assert first["totals"]["detected"] == 17
    assert first["totals"]["control_false_alarms"] == 0
    assert first["runtime_sec"] >= 0.0
    for key in first["scenario_order"]:
        assert first["scenarios"][key]["detected"] == 1
        first_lat = first["scenarios"][key]["latency_ms"]
        assert first_lat == second["scenarios"][key]["latency_ms"]


def test_gate_isotp_and_protocol_checks_all_pass() -> None:
    checks: list[dict[str, Any]] = []
    G._isotp_checks(checks)
    G._protocol_checks(checks)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 9 + 14


def test_wilson_upper_for_zero_of_200() -> None:
    low, high = M.wilson_interval(0, 200)
    assert low == 0.0
    assert high == pytest.approx(1.8846, abs=1e-4)


def test_splitmix64_is_deterministic() -> None:
    a = SplitMix64(20261226)
    b = SplitMix64(20261226)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    assert a.uniform(2.0, 12.0) != SplitMix64(1).uniform(2.0, 12.0)
