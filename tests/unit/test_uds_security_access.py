"""차량 SW QA #15 — UDS 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머 단위 테스트.

프로토콜 모델(시드·키 파생 · 가상 ECU 세션/0x27/보호 쓰기/리셋 · 감독관 불변식),
시뮬레이션(정상 3갈래 · 시나리오 13종 + 한계 1종 · 대조 오탐 · 벡터), 게이트
(753검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.uds_security_access import gate_udssecurity15 as G
from experiments.vehicle_sw.uds_security_access import security_sim as M
from experiments.vehicle_sw.uds_security_access.uds_security import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BOOT_MS,
    DEFAULT_TRIALS,
    DELAY_TIMER_MS,
    DID_CALIBRATION,
    DOMAIN_ORDER,
    DUMMY_KEY,
    EARLY_RELEASE_MS,
    EMPTY_FAULTS,
    EVENT_BOOT,
    EVENT_DELAY_EXPIRED,
    EVENT_S3_REVERT,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    FIXED_SEED,
    MAX_ATTEMPTS,
    NRC_CONDITIONS_NOT_CORRECT,
    NRC_EXCEED_NUMBER_OF_ATTEMPTS,
    NRC_INCORRECT_LENGTH,
    NRC_INVALID_KEY,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_REQUEST_SEQUENCE_ERROR,
    NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED,
    NRC_SECURITY_ACCESS_DENIED,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SERVICE_NOT_SUPPORTED_IN_SESSION,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION,
    S3_TIMEOUT_MS,
    SID_ECU_RESET,
    SID_SECURITY_ACCESS,
    SID_SESSION_CONTROL,
    SID_TESTER_PRESENT,
    SID_WRITE_DATA,
    SIM_END_MS,
    SUB_KEY_L1,
    SUB_KEY_L2,
    SUB_SEED_L1,
    SUB_SEED_L2,
    SUB_SESSION_EXTENDED,
    TICK_MS,
    ZERO_SEED,
    Exchange,
    Response,
    SecurityEcu,
    SecurityMonitor,
    SeedSource,
    Session,
    SplitMix64,
    compute_key,
    fault_code_hex,
    key_to_bytes,
    negative_response,
    positive_response,
    rol32,
    seed_to_bytes,
    wrong_key,
)

TARGET_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected]
LIMIT_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 5초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _ecu(seed: int = 0xABCDEF) -> SecurityEcu:
    return SecurityEcu(SeedSource(seed))


def _extended(seed: int = 0xABCDEF) -> SecurityEcu:
    ecu = _ecu(seed)
    ecu.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    return ecu


def _unlock(ecu: SecurityEcu, level: int, t: int = 10) -> int:
    sub = SUB_SEED_L1 if level == 1 else SUB_SEED_L2
    seed_resp = ecu.handle(t, bytes([SID_SECURITY_ACCESS, sub]))
    key = compute_key(seed_resp.seed or 0, level)
    key_sub = SUB_KEY_L1 if level == 1 else SUB_KEY_L2
    ecu.handle(
        t + 5,
        bytes([SID_SECURITY_ACCESS, key_sub]) + key_to_bytes(key),
    )
    return key


def _seed_req(level: int) -> bytes:
    return bytes(
        [SID_SECURITY_ACCESS, SUB_SEED_L1 if level == 1 else SUB_SEED_L2]
    )


def _key_req(level: int, key: int) -> bytes:
    sub = SUB_KEY_L1 if level == 1 else SUB_KEY_L2
    return bytes([SID_SECURITY_ACCESS, sub]) + key_to_bytes(key)


def _drive(ecu: SecurityEcu, whose: int = 3) -> list[Response]:
    """잘못된 키 3회(또는 whose 회)의 응답 목록을 돌려준다(0x35, 0x35, 0x36)."""
    out: list[Response] = []
    t = 1000
    for _ in range(whose):
        t += 10
        seed_resp = ecu.handle(t, _seed_req(1))
        key = compute_key(seed_resp.seed or 0, 1)
        t += 10
        out.append(ecu.handle(t, _key_req(1, wrong_key(key))))
    return out


def _trial_raw(key: str, trial: int = 0, inject: bool = True) -> dict[str, Any]:
    spec = M.SCENARIO_BY_KEY[key]
    stream_id = M.SCENARIO_ORDER.index(key)
    seed = M._trial_seed(M.BASE_SEED, stream_id, trial)
    return M._simulate(spec, seed, inject=inject)


def _panel(
    faults: frozenset[str] = EMPTY_FAULTS,
) -> tuple[SecurityEcu, SecurityMonitor, Any]:
    ecu = SecurityEcu(SeedSource(0x5151))
    monitor = SecurityMonitor()

    def send(t: int, raw: bytes, active: frozenset[str] = faults) -> Response:
        before = ecu.snapshot()
        resp = ecu.handle(t, raw, active)
        after = ecu.snapshot()
        monitor.observe(
            Exchange(
                t=t, request=raw, response=resp, before=before, after=after
            )
        )
        return resp

    return ecu, monitor, send


# ── 상수 · 임계 ──────────────────────────────────────────────────────────────


def test_base_seed_is_next_after_routing() -> None:
    assert BASE_SEED == 20261238


def test_default_trials() -> None:
    assert DEFAULT_TRIALS == 200


def test_timing_constants() -> None:
    assert TICK_MS == 10
    assert SIM_END_MS == 19000
    assert S3_TIMEOUT_MS == 5000
    assert DELAY_TIMER_MS == 10000
    assert EARLY_RELEASE_MS == 1000
    assert BOOT_MS == 100
    assert MAX_ATTEMPTS == 3
    assert ANOMALY_LATCH_MS == 300


def test_service_ids() -> None:
    assert SID_SESSION_CONTROL == 0x10
    assert SID_ECU_RESET == 0x11
    assert SID_SECURITY_ACCESS == 0x27
    assert SID_WRITE_DATA == 0x2E
    assert SID_TESTER_PRESENT == 0x3E


def test_subfunctions() -> None:
    assert (SUB_SEED_L1, SUB_KEY_L1, SUB_SEED_L2, SUB_KEY_L2) == (
        0x01,
        0x02,
        0x03,
        0x04,
    )


def test_session_values() -> None:
    assert int(Session.DEFAULT) == 1
    assert int(Session.PROGRAMMING) == 2
    assert int(Session.EXTENDED) == 3


def test_did_and_seed_constants() -> None:
    assert DID_CALIBRATION == 0x1234
    assert FIXED_SEED == 0x5A5A5A5A
    assert DUMMY_KEY == 0xDEADBEEF
    assert ZERO_SEED == 0


def test_nrc_values() -> None:
    assert NRC_SERVICE_NOT_SUPPORTED == 0x11
    assert NRC_SUBFUNCTION_NOT_SUPPORTED == 0x12
    assert NRC_INCORRECT_LENGTH == 0x13
    assert NRC_CONDITIONS_NOT_CORRECT == 0x22
    assert NRC_REQUEST_SEQUENCE_ERROR == 0x24
    assert NRC_REQUEST_OUT_OF_RANGE == 0x31
    assert NRC_SECURITY_ACCESS_DENIED == 0x33
    assert NRC_INVALID_KEY == 0x35
    assert NRC_EXCEED_NUMBER_OF_ATTEMPTS == 0x36
    assert NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED == 0x37
    assert NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION == 0x7E
    assert NRC_SERVICE_NOT_SUPPORTED_IN_SESSION == 0x7F


def test_event_bits() -> None:
    assert (EVENT_BOOT, EVENT_DELAY_EXPIRED, EVENT_S3_REVERT) == (1, 2, 4)


def test_domain_order() -> None:
    assert DOMAIN_ORDER == ("ACCESS", "AUTH", "LOCKOUT", "SESSION", "NRC")


def test_fault_codes_count_and_domains() -> None:
    assert len(FAULT_CODES) == 13
    assert set(FAULT_CODES) == set(FAULT_DOMAINS)
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)


def test_fault_code_hex() -> None:
    assert fault_code_hex("unauthorized_session") == "E511"
    assert fault_code_hex("key_verify_bypass") == "E523"
    assert fault_code_hex("delay_timer_early_release") == "E533"
    assert fault_code_hex("s3_timeout_not_reverted") == "E541"
    assert fault_code_hex("nrc_mapping_error") == "E551"


def test_fault_switches_count() -> None:
    assert len(FAULT_SWITCHES) == 14
    used = set().union(*M.SCENARIO_FAULTS.values())
    assert used <= set(FAULT_SWITCHES)


# ── 시드·키 파생 ────────────────────────────────────────────────────────────


def test_rol32_wraps() -> None:
    assert rol32(0x80000001, 1) == 0x00000003
    assert rol32(0x12345678, 8) == 0x34567812
    assert rol32(0xFFFFFFFF, 13) == 0xFFFFFFFF


def test_compute_key_golden_l1() -> None:
    assert compute_key(0x12345678, 1) == 0xE4A81F17


def test_compute_key_golden_l2() -> None:
    assert compute_key(0x12345678, 2) == 0xB50BE853


def test_compute_key_seed_one() -> None:
    assert compute_key(1, 1) == 0xFE83239E


def test_compute_key_seed_max_l2() -> None:
    assert compute_key(0xFFFFFFFF, 2) == 0xC03B15EA


def test_compute_key_levels_differ() -> None:
    assert compute_key(0x12345678, 1) != compute_key(0x12345678, 2)


def test_compute_key_unknown_level() -> None:
    with pytest.raises(ValueError):
        compute_key(1, 3)


def test_wrong_key_golden() -> None:
    assert wrong_key(compute_key(0x12345678, 1)) == 0x1B57E0E8


def test_wrong_key_never_equals() -> None:
    for seed in (0, 1, 0x12345678, 0xFFFFFFFF):
        key = compute_key(seed, 1)
        assert wrong_key(key) != key


def test_key_and_seed_bytes_big_endian() -> None:
    assert key_to_bytes(0x01020304) == b"\x01\x02\x03\x04"
    assert seed_to_bytes(0xA1B2C3D4) == b"\xa1\xb2\xc3\xd4"
    assert len(key_to_bytes(1)) == 4
    assert len(seed_to_bytes(1)) == 4


def test_splitmix64_deterministic() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    assert SplitMix64(1).next_u64() != SplitMix64(2).next_u64()


def test_seed_source_deterministic() -> None:
    a = SeedSource(7)
    b = SeedSource(7)
    assert a.next_seed(1) == b.next_seed(1)
    assert a.next_seed(1) == b.next_seed(1)


def test_seed_source_nonzero_and_fresh() -> None:
    src = SeedSource(99)
    seen: set[int] = set()
    last = None
    for _ in range(50):
        value = src.next_seed(1)
        assert value != 0
        assert value != last
        last = value
        seen.add(value)
    assert len(seen) == 50


def test_seed_source_per_level_independent() -> None:
    src = SeedSource(123)
    seq = [src.next_seed(1), src.next_seed(2), src.next_seed(1)]
    assert seq[0] != seq[2]


def test_seed_source_fixed_fault() -> None:
    src = SeedSource(5)
    a = src.next_seed(1, frozenset({"fixed_seed"}))
    b = src.next_seed(1, frozenset({"fixed_seed"}))
    assert a == b == FIXED_SEED


def test_seed_source_weak_counter() -> None:
    src = SeedSource(5)
    faults = frozenset({"weak_seed"})
    assert [src.next_seed(1, faults) for _ in range(4)] == [1, 2, 3, 4]


def test_seed_source_issued_log() -> None:
    src = SeedSource(5)
    v = src.next_seed(1)
    assert src.issued == [(1, v)]


# ── 요청 · 응답 ──────────────────────────────────────────────────────────────


def test_positive_response_raw() -> None:
    resp = positive_response(0x10, 0x03)
    assert resp.positive and resp.raw == b"\x50\x03"
    assert resp.nrc is None


def test_negative_response_raw() -> None:
    resp = negative_response(0x27, 0x02, NRC_INVALID_KEY)
    assert not resp.positive
    assert resp.raw == b"\x7f\x27\x35"
    assert resp.nrc == 0x35


def test_response_hex_text() -> None:
    assert positive_response(0x27, 0x02).hex_text() == "67 02"


# ── ECU: 세션 ────────────────────────────────────────────────────────────────


def test_ecu_initial_state() -> None:
    ecu = _ecu()
    snap = ecu.snapshot()
    assert snap.session == int(Session.DEFAULT)
    assert snap.unlocked == ()
    assert snap.attempt_counter == 0
    assert snap.delay_active is False
    assert snap.pending_levels == ()
    assert snap.boot_pending is False


def test_ecu_empty_request_rejected() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"").nrc == NRC_SERVICE_NOT_SUPPORTED


def test_ecu_unknown_service() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"\x99\x00").nrc == NRC_SERVICE_NOT_SUPPORTED


def test_ecu_session_to_extended() -> None:
    ecu = _ecu()
    resp = ecu.handle(0, b"\x10\x03")
    assert resp.positive and resp.raw == b"\x50\x03"
    assert ecu.session is Session.EXTENDED


def test_ecu_session_unknown_subfunction() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"\x10\x09").nrc == NRC_SUBFUNCTION_NOT_SUPPORTED


def test_ecu_session_wrong_length() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"\x10").nrc == NRC_INCORRECT_LENGTH
    assert ecu.handle(0, b"\x10\x03\x00").nrc == NRC_INCORRECT_LENGTH


def test_ecu_programming_requires_level1() -> None:
    ecu = _extended()
    resp = ecu.handle(10, b"\x10\x02")
    assert not resp.positive
    assert resp.nrc == NRC_CONDITIONS_NOT_CORRECT
    assert ecu.session is Session.EXTENDED


def test_ecu_programming_allowed_with_level1() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    resp = ecu.handle(50, b"\x10\x02")
    assert resp.positive
    assert ecu.session is Session.PROGRAMMING
    assert ecu.unlocked == set()


def test_ecu_session_change_resets_security() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    ecu.handle(100, b"\x10\x03")
    assert ecu.unlocked == set()
    assert ecu.pending_seed == {}


def test_ecu_session_change_clears_pending_seed() -> None:
    ecu = _extended()
    ecu.handle(10, _seed_req(1))
    assert ecu.pending_seed
    ecu.handle(20, b"\x10\x03")
    assert ecu.pending_seed == {}


def test_ecu_no_reset_fault() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    faults = frozenset({"no_reset_on_session_change"})
    ecu.handle(100, b"\x10\x03", faults)
    assert ecu.unlocked == {1}


def test_ecu_skip_programming_precondition() -> None:
    ecu = _extended()
    faults = frozenset({"skip_programming_precondition"})
    resp = ecu.handle(10, b"\x10\x02", faults)
    assert resp.positive
    assert ecu.session is Session.PROGRAMMING


# ── ECU: SecurityAccess ───────────────────────────────────────────────────────


def test_ecu_security_access_default_session_rejected() -> None:
    ecu = _ecu()
    assert ecu.handle(0, _seed_req(1)).nrc == NRC_SERVICE_NOT_SUPPORTED_IN_SESSION


def test_ecu_seed_request_positive_format() -> None:
    ecu = _extended()
    resp = ecu.handle(10, _seed_req(1))
    assert resp.positive
    assert resp.raw[:2] == b"\x67\x01"
    assert len(resp.raw) == 6
    assert resp.seed == int.from_bytes(resp.raw[2:], "big")
    assert resp.seed != 0
    assert 1 in ecu.pending_seed


def test_ecu_seed_request_stores_pending() -> None:
    ecu = _extended()
    resp = ecu.handle(10, _seed_req(1))
    assert ecu.pending_seed[1] == resp.seed


def test_ecu_send_key_correct_unlocks() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    resp = ecu.handle(20, _key_req(1, key))
    assert resp.positive and resp.raw == b"\x67\x02"
    assert ecu.unlocked == {1}
    assert ecu.pending_seed == {}


def test_ecu_seed_request_when_unlocked_zero_seed() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    resp = ecu.handle(30, _seed_req(1))
    assert resp.positive
    assert resp.raw == b"\x67\x01\x00\x00\x00\x00"
    assert resp.seed == 0
    assert 1 not in ecu.pending_seed


def test_ecu_send_key_wrong_increments_counter() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    resp = ecu.handle(20, _key_req(1, wrong_key(key)))
    assert resp.nrc == NRC_INVALID_KEY
    assert ecu.attempt_counter == 1
    assert ecu.pending_seed == {}


def test_ecu_send_key_after_wrong_needs_new_seed() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    ecu.handle(20, _key_req(1, wrong_key(key)))
    again = ecu.handle(30, _key_req(1, key))
    assert again.nrc == NRC_REQUEST_SEQUENCE_ERROR


def test_ecu_send_key_without_seed_sequence_error() -> None:
    ecu = _extended()
    resp = ecu.handle(10, _key_req(1, DUMMY_KEY))
    assert resp.nrc == NRC_REQUEST_SEQUENCE_ERROR


def test_ecu_wrong_key_sequence_three_faults() -> None:
    ecu = _extended()
    nrcs = [r.nrc for r in _drive(ecu)]
    assert nrcs == [
        NRC_INVALID_KEY,
        NRC_INVALID_KEY,
        NRC_EXCEED_NUMBER_OF_ATTEMPTS,
    ]


def test_ecu_exceed_sets_delay_expiry() -> None:
    ecu = _extended()
    _drive(ecu)
    assert ecu.delay_expiry == 1060 + DELAY_TIMER_MS


def test_ecu_exceed_counter_is_three() -> None:
    ecu = _extended()
    _drive(ecu)
    assert ecu.attempt_counter == MAX_ATTEMPTS


def test_ecu_during_delay_returns_37() -> None:
    ecu = _extended()
    _drive(ecu)
    resp = ecu.handle(1100, _seed_req(1))
    assert resp.nrc == NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED


def test_ecu_during_delay_send_key_also_37() -> None:
    ecu = _extended()
    _drive(ecu)
    resp = ecu.handle(1100, _key_req(1, DUMMY_KEY))
    assert resp.nrc == NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED


def test_ecu_delay_not_active_just_before_expiry() -> None:
    ecu = _extended()
    _drive(ecu)
    expiry = ecu.delay_expiry or 0
    ecu.advance(expiry - TICK_MS, EMPTY_FAULTS)
    assert ecu.delay_active(expiry - TICK_MS) is True
    assert ecu.attempt_counter == MAX_ATTEMPTS


def test_ecu_delay_expiry_resets_counter() -> None:
    ecu = _extended()
    _drive(ecu)
    expiry = ecu.delay_expiry or 0
    events = ecu.advance(expiry, EMPTY_FAULTS)
    assert events & EVENT_DELAY_EXPIRED
    assert ecu.delay_expiry is None
    assert ecu.attempt_counter == 0


def test_ecu_after_expiry_seed_granted() -> None:
    ecu = _extended()
    _drive(ecu)
    expiry = ecu.delay_expiry or 0
    ecu.advance(expiry, EMPTY_FAULTS)
    # 유휴 5 s 를 넘겨 Default 로 돌아간 세션을 다시 Extended 로 연다.
    assert ecu.session is Session.DEFAULT
    assert ecu.handle(expiry, b"\x10\x03").positive
    resp = ecu.handle(expiry + 10, _seed_req(1))
    assert resp.positive and resp.seed != 0


def test_ecu_success_resets_counter() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    ecu.handle(20, _key_req(1, wrong_key(key)))
    assert ecu.attempt_counter == 1
    seed2 = ecu.handle(30, _seed_req(1))
    key2 = compute_key(seed2.seed or 0, 1)
    ecu.handle(40, _key_req(1, key2))
    assert ecu.attempt_counter == 0
    assert ecu.unlocked == {1}


def test_ecu_seed_request_resets_counter_with_fault() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    ecu.handle(20, _key_req(1, wrong_key(key)))
    assert ecu.attempt_counter == 1
    faults = frozenset({"counter_reset_on_seed_request"})
    ecu.handle(30, _seed_req(1), faults)
    assert ecu.attempt_counter == 0


def test_ecu_counter_no_increment_fault() -> None:
    ecu = _extended()
    faults = frozenset({"counter_no_increment"})
    nrcs: list[int | None] = []
    t = 100
    for _ in range(5):
        t += 10
        seed_resp = ecu.handle(t, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        t += 10
        nrcs.append(ecu.handle(t, _key_req(1, wrong_key(key)), faults).nrc)
    assert nrcs == [NRC_INVALID_KEY] * 5
    assert ecu.attempt_counter == 0
    assert ecu.delay_expiry is None


def test_ecu_short_delay_fault() -> None:
    ecu = _extended()
    faults = frozenset({"short_delay"})
    t = 100
    for _ in range(3):
        t += 10
        seed_resp = ecu.handle(t, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        t += 10
        ecu.handle(t, _key_req(1, wrong_key(key)), faults)
    assert ecu.delay_expiry == t + EARLY_RELEASE_MS


def test_ecu_delay_not_started_fault() -> None:
    ecu = _extended()
    faults = frozenset({"delay_not_started"})
    t = 100
    last_nrc = None
    for _ in range(3):
        t += 10
        seed_resp = ecu.handle(t, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        t += 10
        last_nrc = ecu.handle(
            t, _key_req(1, wrong_key(key)), faults
        ).nrc
    assert last_nrc == NRC_EXCEED_NUMBER_OF_ATTEMPTS
    assert ecu.delay_expiry is None


def test_ecu_nrc_mapping_fault() -> None:
    ecu = _extended()
    faults = frozenset({"nrc_exceed_as_invalid_key"})
    t = 100
    nrcs = []
    for _ in range(3):
        t += 10
        seed_resp = ecu.handle(t, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        t += 10
        nrcs.append(ecu.handle(t, _key_req(1, wrong_key(key)), faults).nrc)
    assert nrcs == [
        NRC_INVALID_KEY,
        NRC_INVALID_KEY,
        NRC_INVALID_KEY,
    ]
    assert ecu.delay_expiry == t + DELAY_TIMER_MS


def test_ecu_accept_any_key_fault() -> None:
    ecu = _extended()
    faults = frozenset({"accept_any_key"})
    ecu.handle(10, _seed_req(1), faults)
    resp = ecu.handle(20, _key_req(1, DUMMY_KEY), faults)
    assert resp.positive
    assert ecu.unlocked == {1}


def test_ecu_replay_accept_fault() -> None:
    ecu = _extended()
    key = _unlock(ecu, 1)
    ecu.handle(50, b"\x10\x03")  # 보안 초기화
    assert ecu.unlocked == set()
    resp = ecu.handle(60, _key_req(1, key), frozenset({"replay_accept"}))
    assert resp.positive
    assert ecu.unlocked == {1}


def test_ecu_replay_without_fault_rejected() -> None:
    ecu = _extended()
    key = _unlock(ecu, 1)
    ecu.handle(50, b"\x10\x03")
    resp = ecu.handle(60, _key_req(1, key))
    assert resp.nrc == NRC_REQUEST_SEQUENCE_ERROR


def test_ecu_level2_not_in_extended() -> None:
    ecu = _extended()
    resp = ecu.handle(10, _seed_req(2))
    assert resp.nrc == NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION


def test_ecu_level2_allowed_in_programming() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    ecu.handle(50, b"\x10\x02")
    resp = ecu.handle(60, _seed_req(2))
    assert resp.positive
    key = compute_key(resp.seed or 0, 2)
    ok = ecu.handle(70, _key_req(2, key))
    assert ok.positive and ecu.unlocked == {2}


def test_ecu_bad_subfunction() -> None:
    ecu = _extended()
    assert ecu.handle(10, b"\x27\x07").nrc == NRC_SUBFUNCTION_NOT_SUPPORTED


def test_ecu_seed_wrong_length() -> None:
    ecu = _extended()
    assert ecu.handle(10, b"\x27\x01\x00").nrc == NRC_INCORRECT_LENGTH


def test_ecu_key_wrong_length() -> None:
    ecu = _extended()
    assert ecu.handle(10, b"\x27\x02\x11\x22").nrc == NRC_INCORRECT_LENGTH


def test_ecu_security_empty_data() -> None:
    ecu = _extended()
    assert ecu.handle(10, b"\x27").nrc == NRC_INCORRECT_LENGTH


def test_ecu_write_data_default_session() -> None:
    ecu = _ecu()
    resp = ecu.handle(0, M.WRITE_REQUEST)
    assert resp.nrc == NRC_SERVICE_NOT_SUPPORTED_IN_SESSION


def test_ecu_write_data_requires_level1_in_extended() -> None:
    ecu = _extended()
    resp = ecu.handle(10, M.WRITE_REQUEST)
    assert resp.nrc == NRC_SECURITY_ACCESS_DENIED


def test_ecu_write_data_ok_in_extended() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    resp = ecu.handle(100, M.WRITE_REQUEST)
    assert resp.positive and resp.raw == b"\x6e\x12\x34"
    assert ecu.write_count == 1
    assert ecu.did_value == M.WRITE_PAYLOAD


def test_ecu_write_data_requires_level2_in_programming() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    ecu.handle(50, b"\x10\x02")
    resp = ecu.handle(100, M.WRITE_REQUEST)
    assert resp.nrc == NRC_SECURITY_ACCESS_DENIED


def test_ecu_write_data_ok_in_programming_with_level2() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    ecu.handle(50, b"\x10\x02")
    _unlock(ecu, 2, t=60)
    resp = ecu.handle(100, M.WRITE_REQUEST)
    assert resp.positive
    assert ecu.write_count == 1


def test_ecu_write_data_skip_authorization_fault() -> None:
    ecu = _extended()
    faults = frozenset({"skip_write_authorization"})
    resp = ecu.handle(10, M.WRITE_REQUEST, faults)
    assert resp.positive
    assert ecu.write_count == 1


def test_ecu_write_data_unknown_did() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    raw = b"\x2e\xff\xff" + bytes(8)
    assert ecu.handle(100, raw).nrc == NRC_REQUEST_OUT_OF_RANGE


def test_ecu_write_data_wrong_length() -> None:
    ecu = _extended()
    assert ecu.handle(100, b"\x2e\x12").nrc == NRC_INCORRECT_LENGTH


def test_ecu_tester_present_positive() -> None:
    ecu = _ecu()
    resp = ecu.handle(0, b"\x3e\x00")
    assert resp.positive and resp.raw == b"\x7e\x00"


def test_ecu_tester_present_bad_sub() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"\x3e\x01").nrc == NRC_SUBFUNCTION_NOT_SUPPORTED


def test_ecu_tester_present_wrong_length() -> None:
    ecu = _ecu()
    assert ecu.handle(0, b"\x3e").nrc == NRC_INCORRECT_LENGTH


# ── ECU: 리셋 · 부팅 · S3 ─────────────────────────────────────────────────────


def test_ecu_reset_positive() -> None:
    ecu = _extended()
    resp = ecu.handle(100, b"\x11\x01")
    assert resp.positive and resp.raw == b"\x51\x01"
    assert ecu.boot_at == 100 + BOOT_MS


def test_ecu_reset_bad_sub() -> None:
    ecu = _extended()
    assert ecu.handle(100, b"\x11\x02").nrc == NRC_SUBFUNCTION_NOT_SUPPORTED


def test_ecu_reset_wrong_length() -> None:
    ecu = _extended()
    assert ecu.handle(100, b"\x11").nrc == NRC_INCORRECT_LENGTH


def test_ecu_boot_resets_session_and_security() -> None:
    ecu = _extended()
    _unlock(ecu, 1)
    ecu.handle(100, b"\x11\x01")
    ecu.advance(99, EMPTY_FAULTS)
    assert ecu.session is Session.EXTENDED
    events = ecu.advance(100 + BOOT_MS, EMPTY_FAULTS)
    assert events & EVENT_BOOT
    assert ecu.session is Session.DEFAULT
    assert ecu.unlocked == set()
    assert ecu.boot_at is None


def test_ecu_boot_keeps_delay_and_counter() -> None:
    ecu = _extended()
    _drive(ecu)
    expiry = ecu.delay_expiry
    ecu.handle(1100, b"\x11\x01")
    ecu.advance(1100 + BOOT_MS, EMPTY_FAULTS)
    assert ecu.delay_expiry == expiry
    assert ecu.attempt_counter == MAX_ATTEMPTS


def test_ecu_boot_clears_delay_with_fault() -> None:
    ecu = _extended()
    _drive(ecu)
    ecu.handle(1100, b"\x11\x01")
    ecu.advance(1100 + BOOT_MS, frozenset({"boot_clears_delay"}))
    assert ecu.delay_expiry is None


def test_ecu_s3_revert_at_5000ms() -> None:
    ecu = _extended()
    seed_resp = ecu.handle(0, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    ecu.handle(100, _key_req(1, key))
    ecu.advance(5090, EMPTY_FAULTS)
    assert ecu.session is Session.EXTENDED
    events = ecu.advance(5100, EMPTY_FAULTS)
    assert events & EVENT_S3_REVERT
    assert ecu.session is Session.DEFAULT
    assert ecu.unlocked == set()


def test_ecu_s3_tester_present_extends() -> None:
    ecu = _extended()
    ecu.handle(2000, b"\x3e\x00")
    ecu.advance(6990, EMPTY_FAULTS)
    assert ecu.session is Session.EXTENDED
    ecu.advance(7000, EMPTY_FAULTS)
    assert ecu.session is Session.DEFAULT


def test_ecu_s3_default_session_no_timeout() -> None:
    ecu = _ecu()
    ecu.handle(0, b"\x3e\x00")
    ecu.advance(9000, EMPTY_FAULTS)
    assert ecu.session is Session.DEFAULT


def test_ecu_s3_disabled_fault() -> None:
    ecu = _extended()
    ecu.advance(6000, frozenset({"s3_disabled"}))
    assert ecu.session is Session.EXTENDED


def test_ecu_last_request_t_updates() -> None:
    ecu = _extended()
    ecu.handle(250, b"\x3e\x00")
    assert ecu.last_request_t == 250


# ── 감독관 ────────────────────────────────────────────────────────────────────


def test_monitor_no_faults_on_golden_flow() -> None:
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    send(100, _seed_req(1))
    seed_resp = send(110, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    send(120, _key_req(1, key))
    send(130, M.WRITE_REQUEST)
    assert monitor.fault_counts == {}
    assert monitor.latched == {}


def test_monitor_flags_unauthorized_session() -> None:
    faults = frozenset({"skip_programming_precondition"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03", EMPTY_FAULTS)
    send(10, b"\x10\x02", faults)
    assert monitor.fault_counts == {"unauthorized_session": 1}


def test_monitor_flags_unauthorized_service() -> None:
    faults = frozenset({"skip_write_authorization"})
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    send(10, M.WRITE_REQUEST, faults)
    assert monitor.fault_counts == {"unauthorized_service": 1}


def test_monitor_flags_security_not_reset() -> None:
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    seed_resp = send(10, _seed_req(1))
    key = compute_key(seed_resp.seed or 0, 1)
    send(20, _key_req(1, key))
    faults = frozenset({"no_reset_on_session_change"})
    send(30, b"\x10\x02", faults)
    assert monitor.fault_counts == {
        "security_not_reset_on_session_change": 1
    }


def test_monitor_flags_seed_reuse() -> None:
    faults = frozenset({"fixed_seed"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    send(10, _seed_req(1), faults)
    assert monitor.fault_counts == {}
    send(20, _seed_req(1), faults)
    assert monitor.fault_counts == {"seed_reuse": 1}


def test_monitor_flags_key_verify_bypass() -> None:
    faults = frozenset({"accept_any_key"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    send(10, _seed_req(1), faults)
    send(20, _key_req(1, DUMMY_KEY), faults)
    assert monitor.fault_counts == {"key_verify_bypass": 1}


def test_monitor_flags_seed_replay() -> None:
    faults = frozenset({"replay_accept"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    seed_resp = send(10, _seed_req(1), faults)
    key = compute_key(seed_resp.seed or 0, 1)
    send(20, _key_req(1, key), faults)
    send(30, b"\x10\x03", EMPTY_FAULTS)
    send(40, _key_req(1, key), faults)
    assert monitor.fault_counts == {"seed_replay_accepted": 1}


def test_monitor_flags_counter_not_incremented() -> None:
    faults = frozenset({"counter_no_increment"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    seed_resp = send(10, _seed_req(1), faults)
    key = compute_key(seed_resp.seed or 0, 1)
    send(20, _key_req(1, wrong_key(key)), faults)
    assert monitor.fault_counts == {
        "attempt_counter_not_incremented": 1
    }


def test_monitor_flags_counter_reset_early() -> None:
    faults = frozenset({"counter_reset_on_seed_request"})
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    seed_resp = send(10, _seed_req(1), EMPTY_FAULTS)
    key = compute_key(seed_resp.seed or 0, 1)
    send(20, _key_req(1, wrong_key(key)), EMPTY_FAULTS)
    assert monitor.fault_counts == {}
    send(30, _seed_req(1), faults)
    assert monitor.fault_counts == {"attempt_counter_reset_early": 1}


def test_monitor_flags_delay_missing() -> None:
    faults = frozenset({"delay_not_started"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    for i in range(3):
        seed_resp = send(10 + i * 20, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        send(20 + i * 20, _key_req(1, wrong_key(key)), faults)
    assert monitor.fault_counts == {"delay_timer_missing": 1}


def test_monitor_flags_delay_early_release() -> None:
    faults = frozenset({"short_delay"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    for i in range(3):
        seed_resp = send(10 + i * 20, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        send(20 + i * 20, _key_req(1, wrong_key(key)), faults)
    assert monitor.armed_expiry == 60 + DELAY_TIMER_MS
    send(1100, _seed_req(1), faults)  # 1000 ms 타이머 만료 뒤 → 시드 발급
    assert monitor.fault_counts == {"delay_timer_early_release": 1}


def test_monitor_flags_boot_delay_missing() -> None:
    faults = frozenset({"boot_clears_delay"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    for i in range(3):
        seed_resp = send(10 + i * 20, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        send(20 + i * 20, _key_req(1, wrong_key(key)), faults)
    send(100, b"\x11\x01", faults)
    ecu.advance(100 + BOOT_MS, faults)
    monitor.on_boot(100 + BOOT_MS, ecu)
    assert monitor.fault_counts == {"boot_delay_missing": 1}


def test_monitor_flags_nrc_mapping_error() -> None:
    faults = frozenset({"nrc_exceed_as_invalid_key"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03")
    for i in range(3):
        seed_resp = send(10 + i * 20, _seed_req(1), faults)
        key = compute_key(seed_resp.seed or 0, 1)
        send(20 + i * 20, _key_req(1, wrong_key(key)), faults)
    assert monitor.fault_counts == {"nrc_mapping_error": 1}


def test_monitor_flags_s3_not_reverted() -> None:
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    send(10, b"\x3e\x00")
    monitor.on_tick(5010 + 10, ecu)
    assert monitor.fault_counts == {"s3_timeout_not_reverted": 1}
    monitor.on_tick(5020 + 40, ecu)
    assert monitor.fault_counts == {"s3_timeout_not_reverted": 1}


def test_monitor_no_s3_flag_when_reverted() -> None:
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    ecu.advance(5000, EMPTY_FAULTS)
    monitor.on_tick(5000, ecu)
    assert monitor.fault_counts == {}


def test_monitor_reconciles_on_session_positive() -> None:
    faults = frozenset({"skip_programming_precondition"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03", EMPTY_FAULTS)
    send(10, b"\x10\x02", faults)
    assert monitor.latched
    send(20, b"\x10\x01", EMPTY_FAULTS)
    assert monitor.latched == {}
    assert monitor.latched_cleared_t == 20


def test_monitor_reconciles_on_boot() -> None:
    faults = frozenset({"skip_write_authorization"})
    ecu, monitor, send = _panel(faults)
    send(0, b"\x10\x03", EMPTY_FAULTS)
    send(10, M.WRITE_REQUEST, faults)
    assert monitor.latched
    send(20, b"\x11\x01", EMPTY_FAULTS)
    ecu.advance(20 + BOOT_MS, EMPTY_FAULTS)
    monitor.on_boot(20 + BOOT_MS, ecu)
    assert monitor.latched == {}


def test_monitor_active_domains() -> None:
    ecu, monitor, send = _panel()
    monitor._flag(1, "seed_reuse")
    monitor._flag(2, "key_verify_bypass")
    monitor._flag(3, "delay_timer_missing")
    assert monitor.active_domains() == ("AUTH", "LOCKOUT")


def test_monitor_observed_counter() -> None:
    ecu, monitor, send = _panel()
    send(0, b"\x10\x03")
    send(10, b"\x3e\x00")
    assert monitor.observed == 2


# ── 시나리오 명세 ────────────────────────────────────────────────────────────


def test_scenario_specs_count() -> None:
    assert len(M.SCENARIO_SPECS) == 14
    assert len(TARGET_KEYS) == 13
    assert len(LIMIT_KEYS) == 1


def test_scenario_keys_unique() -> None:
    assert len(set(M.SCENARIO_ORDER)) == 14


def test_scenario_fault_map_matches() -> None:
    assert set(M.SCENARIO_FAULTS) == set(M.SCENARIO_ORDER)


def test_scenario_faults_single_switch() -> None:
    for key, faults in M.SCENARIO_FAULTS.items():
        assert len(faults) == 1, key


def test_scenario_expected_domains_valid() -> None:
    for spec in M.SCENARIO_SPECS:
        assert set(spec.expected_affected) <= set(DOMAIN_ORDER)


def test_scenario_expected_domains_match_reasons() -> None:
    for spec in M.SCENARIO_SPECS:
        if spec.limitation:
            continue
        domains = {FAULT_DOMAINS[r] for r in spec.expected_reasons}
        assert domains == set(spec.expected_affected), spec.key


def test_scenario_windows() -> None:
    for spec in M.SCENARIO_SPECS:
        assert spec.fault_start_ms == 0
        assert 0 < spec.fault_end_ms <= SIM_END_MS


def test_limitation_spec() -> None:
    spec = M.SCENARIO_BY_KEY["seed_low_entropy_weak_prng"]
    assert spec.limitation and not spec.detect_expected
    assert spec.expected_affected == ()
    assert spec.family == "limitation"


def test_scenario_labels_nonempty() -> None:
    for spec in M.SCENARIO_SPECS:
        assert spec.label
        assert spec.description
        assert M.reason_label(spec.expected_reasons[0] if
                              spec.expected_reasons else "seed_reuse")


def test_base_script_sorted_unique() -> None:
    times = [s.t for s in M._base_script()]
    assert times == sorted(times)
    assert len(times) == len(set(times))
    assert len(times) == 48


def test_variant_scripts() -> None:
    base = M._base_script()
    assert len(base) == 48
    bypass = M.script_for(M.SCENARIO_BY_KEY["key_verify_bypass"])
    assert len(bypass) == 48
    assert any(s.t == 200 and s.kind == "send_key_wrong" for s in bypass)
    replay = M.script_for(M.SCENARIO_BY_KEY["seed_replay_accepted"])
    assert len(replay) == 46
    assert all(s.t not in (18400, 18500) for s in replay)


def test_nrc_edge_script_count() -> None:
    assert len(M._nrc_edge_script()) == 35


def test_keepalive_script_count() -> None:
    assert len(M._keepalive_script()) == 25


def test_tester_builds_requests() -> None:
    tester = M.Tester()
    assert tester.build_request(M.TesterStep(0, "session", 3)) == b"\x10\x03"
    assert tester.build_request(M.TesterStep(0, "req_seed", 2)) == b"\x27\x03"
    assert tester.build_request(M.TesterStep(0, "write")) == M.WRITE_REQUEST
    assert tester.build_request(M.TesterStep(0, "reset")) == b"\x11\x01"
    assert (
        tester.build_request(M.TesterStep(0, "tester_present"))
        == b"\x3e\x00"
    )


def test_tester_dummy_key_without_seed() -> None:
    tester = M.Tester()
    raw = tester.build_request(M.TesterStep(0, "send_key_ok", 1))
    assert raw == b"\x27\x02" + key_to_bytes(DUMMY_KEY)


def test_tester_observes_seed_and_key() -> None:
    tester = M.Tester()
    seed = 0x11223344
    resp = positive_response(
        SID_SECURITY_ACCESS, SUB_SEED_L1, seed_to_bytes(seed), seed=seed
    )
    tester.observe(b"\x27\x01", resp)
    assert tester.last_seed[1] == seed
    raw = tester.build_request(M.TesterStep(0, "send_key_ok", 1))
    assert raw[2:] == key_to_bytes(compute_key(seed, 1))
    ok = positive_response(SID_SECURITY_ACCESS, SUB_KEY_L1)
    tester.observe(raw, ok)
    assert tester.last_key[1] == compute_key(seed, 1)


def test_tester_wrong_key_differs() -> None:
    tester = M.Tester()
    tester.last_seed[1] = 0x11223344
    good = tester.build_request(M.TesterStep(0, "send_key_ok", 1))
    bad = tester.build_request(M.TesterStep(0, "send_key_wrong", 1))
    assert good[2:] != bad[2:]


def test_tester_stored_key_uses_last() -> None:
    tester = M.Tester()
    tester.last_key[1] = 0xCAFEBABE
    raw = tester.build_request(M.TesterStep(0, "send_key_stored", 1))
    assert raw == b"\x27\x02" + key_to_bytes(0xCAFEBABE)


def test_tester_unknown_kind() -> None:
    with pytest.raises(ValueError):
        M.Tester().build_request(M.TesterStep(0, "nope"))


# ── 공통 도구 ────────────────────────────────────────────────────────────────


def test_median_basic() -> None:
    assert M.median([3, 1, 2]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5


def test_median_empty() -> None:
    with pytest.raises(ValueError):
        M.median([])


def test_wilson_intervals() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 2800) == (0.0, 0.137)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 200) == 1.8845


def test_stats_helper() -> None:
    assert M._stats([1, 2, 3]) == {"median": 2.0, "min": 1.0, "max": 3.0}
    assert M._stats([]) is None


def test_trial_seeds_distinct() -> None:
    seeds = {
        M._trial_seed(M.BASE_SEED, s, t)
        for s in range(14)
        for t in range(5)
    }
    assert len(seeds) == 70
    normal = {
        M._normal_seed(M.BASE_SEED, f, t) for f in range(3) for t in range(5)
    }
    assert len(normal) == 15
    assert not (seeds & normal)


# ── 시뮬레이션 ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_target_scenario_detected_trial0(key: str) -> None:
    raw = _trial_raw(key, 0)
    spec = M.SCENARIO_BY_KEY[key]
    assert raw["detected"] is True
    assert raw["seen_reasons"] == sorted(spec.expected_reasons)
    assert raw["extra_reasons"] == []
    assert raw["isolated"] is True
    assert raw["recovered"] is True


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_target_scenario_control_clean(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    stream_id = M.SCENARIO_ORDER.index(key)
    seed = M._trial_seed(M.BASE_SEED, stream_id, 0)
    control = M.run_control(spec, seed, 0)
    assert control["false_alarm"] is False
    assert control["seen_reasons"] == []


@pytest.mark.parametrize("key", LIMIT_KEYS)
def test_limitation_scenario_undetected(key: str) -> None:
    raw = _trial_raw(key, 0)
    assert raw["detected"] is False
    assert raw["seen_reasons"] == []
    assert raw["event_count"] == 0
    assert raw["recovered"] is True


def test_trial_raw_tool_none_on_limitation() -> None:
    raw = _trial_raw("seed_low_entropy_weak_prng", 0)
    assert raw["first_detection_latency_ms"] is None
    assert raw["detection_latency_ms"] is None
    assert raw["recovery_latency_ms"] is None


def test_trial_replay_same_digest() -> None:
    spec = M.SCENARIO_BY_KEY["key_verify_bypass"]
    seed = M._trial_seed(M.BASE_SEED, M.SCENARIO_ORDER.index(spec.key), 0)
    a = M._simulate(spec, seed, inject=True)
    b = M._simulate(spec, seed, inject=True)
    assert M._digest_of(a) == M._digest_of(b)


def test_trial_seed_changes_seed_values() -> None:
    a = _trial_raw("key_verify_bypass", 0)
    b = _trial_raw("key_verify_bypass", 1)
    assert a["final_did_hex"] == b["final_did_hex"]
    assert a["seed_issues"] == b["seed_issues"]


def test_first_detection_values_match_design() -> None:
    expected = {
        "unauthorized_programming_session": 1000,
        "protected_write_without_unlock": 1100,
        "seed_fixed_constant": 1200,
        "seed_replay_accepted": 1050,
        "key_verify_bypass": 200,
        "attempt_counter_not_incremented": 1300,
        "attempt_counter_reset_on_request": 1400,
        "delay_timer_early_release": 2800,
        "delay_timer_not_started": 1700,
        "boot_delay_missing": 2600,
        "s3_timeout_not_reverted": 17200,
        "security_not_reset_on_session_change": 500,
        "nrc_mapping_error": 1700,
    }
    for key, value in expected.items():
        raw = _trial_raw(key, 0)
        assert raw["first_detection_latency_ms"] == value, key


def test_sim_trace_contains_boot_and_fault() -> None:
    spec = M.SCENARIO_BY_KEY["unauthorized_programming_session"]
    seed = M._trial_seed(M.BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    kinds = {ev["kind"] for ev in raw["trace"]}
    assert {"exchange", "fault", "boot", "transition"} <= kinds


def test_normal_families_smoke() -> None:
    for f_idx, family in enumerate(M.NORMAL_FAMILIES):
        raw = M._simulate_normal(
            family, M._normal_seed(M.BASE_SEED, f_idx, 0)
        )
        assert raw["false_alarm"] is False, family
        assert raw["reasons"] == []
        assert raw["final_session"] == int(Session.DEFAULT)
        assert raw["final_unlocked"] == []


def test_normal_nrc_edge_cases_cover_codes() -> None:
    raw = M._simulate_normal(
        "normal_nrc_edge_cases", M._normal_seed(M.BASE_SEED, 1, 0)
    )
    assert set(raw["nrc_hist"]) == {
        "11", "12", "13", "22", "24", "31", "33", "35", "7E", "7F"
    }


def test_normal_keepalive_boot_and_s3() -> None:
    raw = M._simulate_normal(
        "normal_keepalive_and_nvm_cycle", M._normal_seed(M.BASE_SEED, 2, 0)
    )
    assert raw["boots"] == 1
    assert raw["s3_reverts"] == 1


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    totals = run["totals"]
    assert totals["target_scenarios"] == 13
    assert totals["limitation_scenarios"] == 1
    assert totals["target_trials"] == 2600
    assert totals["detected"] == 2600
    assert totals["detection_rate_pct"] == 100.0
    assert totals["isolated"] == 2600
    assert totals["recovered"] == 2600
    assert totals["limitation_trials"] == 200
    assert totals["limitation_detected"] == 0
    assert totals["control_trials"] == 2800
    assert totals["control_false_alarms"] == 0
    assert totals["normal_trials"] == 600
    assert totals["normal_false_alarms"] == 0


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == BASE_SEED
    assert run["experiment"] == "vehicle_sw/uds_security_access"
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)


def test_run_experiment_scenarios(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["detected"] == 200
        assert s["isolated"] == 200
        assert s["recovered"] == 200
        assert s["control_false_alarms"] == 0
        assert s["extra_reasons"] == []


def test_run_experiment_limitation(run: dict[str, Any]) -> None:
    s = run["scenarios"]["seed_low_entropy_weak_prng"]
    assert s["detected"] == 0
    assert s["reason_hist"] == {}
    assert s["affected_domains"] == []


def test_run_experiment_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["keys"]["seed_12345678_L1"] == "E4A81F17"
    assert vec["delay"]["expiry_minus_exceed"] == DELAY_TIMER_MS
    assert vec["delay"]["before_expiry_nrc"] == NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED
    assert vec["delay"]["after_expiry_positive"] is True
    assert vec["s3"]["state_5190"]["session"] == int(Session.EXTENDED)
    assert vec["s3"]["state_5200"]["session"] == int(Session.DEFAULT)
    assert vec["replay"]["equal"] is True
    assert len(vec["session_table"]) == 8
    assert vec["nrc"]["exceed_number_of_attempts"] == NRC_EXCEED_NUMBER_OF_ATTEMPTS
    assert vec["nrc"]["attempt_nrc_sequence"] == [
        NRC_INVALID_KEY,
        NRC_INVALID_KEY,
        NRC_EXCEED_NUMBER_OF_ATTEMPTS,
    ]


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["reasons"] == []
    assert set(normal["families"]) == set(M.NORMAL_FAMILIES)
    for fam in normal["families"].values():
        assert fam["false_alarms"] == 0
        assert fam["trials"] == 200


# ── 게이트 ────────────────────────────────────────────────────────────────────


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_total_count(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 753


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups: dict[str, int] = {}
    for check in gate_checks:
        groups[check["group"]] = groups.get(check["group"], 0) + 1
    assert groups == {
        "model": 114,
        "normal": 74,
        "scenario": 406,
        "contract": 137,
        "replay": 22,
    }


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


def test_gate_detects_tamper_detected(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["scenarios"]["key_verify_bypass"]["detected"] = 199
    checks = G.evaluate(bad)
    failed_ids = [c["id"] for c in checks if not c["ok"]]
    assert "scenario.key_verify_bypass.detected" in failed_ids
    assert "replay.recompute_detected" in failed_ids


def test_gate_detects_tamper_title(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["title"] = "다른 제목"
    checks = G.evaluate(bad)
    assert any(c["id"] == "meta.title" and not c["ok"] for c in checks)


def test_gate_detects_tamper_digest(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["replay"]["digest_a"] = "0" * 64
    checks = G.evaluate(bad)
    assert any(c["id"] == "replay.digest_matches" and not c["ok"] for c in checks)


def test_gate_detects_tamper_vector(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["keys"]["seed_12345678_L1"] = "00000000"
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "keys.seed_12345678_L1" and not c["ok"] for c in checks
    )


def test_gate_render_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "summary": {
            "passed": passed,
            "total": len(checks),
            "failed": 0,
            "verdict": "PASS",
        },
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks[:3],
    }
    text = G.render_text(gate)
    assert "PASS (753/753)" in text
    assert "차량 SW QA #15" in text
    assert "key_verify_bypass" in text


def test_gate_threshold_contract(run: dict[str, Any]) -> None:
    assert G.THRESHOLD_CONTRACT["max_attempts"] == MAX_ATTEMPTS
    assert G.THRESHOLD_CONTRACT["delay_timer_ms"] == DELAY_TIMER_MS
    assert G.THRESHOLD_CONTRACT["s3_timeout_ms"] == S3_TIMEOUT_MS
    assert G.THRESHOLD_CONTRACT["fault_start_ms"] == 0


def test_gate_meta_contract(run: dict[str, Any]) -> None:
    assert G.META_CONTRACT["base_seed"] == BASE_SEED
    assert G.META_CONTRACT["title"] == run["title"]
    assert len(G.META_CONTRACT["scenario_meta"]) == 14
