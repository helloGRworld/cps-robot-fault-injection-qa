"""차량 SW QA #24 — UDS S3 세션 타임아웃 · TesterPresent 상태 복귀 단위 테스트.

모델(S3 타이머 · TesterPresent · 세션 · 보안 · 통신 제어 · 세션 DID ·
결함 스위치 15종 · 감독관), 시뮬레이션(16구간 82스텝 · 정상 3갈래 ·
시나리오 14종 + 한계 1종 · 대조), 게이트(2,027검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.s3_testerpresent import gate_s3_24 as G
from experiments.vehicle_sw.s3_testerpresent import s3_model as MD
from experiments.vehicle_sw.s3_testerpresent import s3_sim as M
from experiments.vehicle_sw.s3_testerpresent.s3_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    COMM_DISABLE_RX_TX,
    COMM_NORMAL,
    DEFAULT_TRIALS,
    DID_ACTIVE_SESSION,
    DID_SESSION_SETTING,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    FOREIGN_ADDRESS,
    LIMITATION_KEY,
    RECOGNIZED_SIDS,
    RESPONSE_KINDS,
    RX_ADDRESS,
    S3_TIMEOUT_MS,
    S3_TIMEOUT_SHORT_MS,
    SCENARIO_ORDER,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    SESSION_PROGRAMMING,
    STEP_MS,
    TP_SUB_POSITIVE,
    TP_SUB_SUPPRESS,
    UNCLASSIFIED_REASON,
    ControlMonitor,
    Request,
    ServerState,
    SplitMix64,
    access_seed,
    classify_mismatch,
    did_value_for,
    expected_key,
    hex_bytes,
    negative,
    positive,
    response_kind,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]
SCENARIOS_BY_KEY = {s.key: s for s in M.SCENARIOS}
PROBE_SEED = seed_for(BASE_SEED, 0)
PROBE_SV = access_seed(PROBE_SEED)
PROBE_KEY = expected_key(PROBE_SV)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · Wilson ──────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(99)
    values = [rng.randrange(10, 20) for _ in range(50)]
    assert all(10 <= v < 20 for v in values)
    assert all(0 <= rng.randrange(3) < 3 for _ in range(20))


def test_seed_for_deterministic_and_vectors() -> None:
    assert seed_for(BASE_SEED, 0) == seed_for(BASE_SEED, 0)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert f"{seed_for(BASE_SEED, 0):016X}" == "A1F58D30BDE687A9"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "4A95BDD9A1C8F42C"


def test_access_seed_deterministic_and_nonzero() -> None:
    assert access_seed(PROBE_SEED) == access_seed(PROBE_SEED)
    assert access_seed(PROBE_SEED) != 0
    assert f"{access_seed(PROBE_SEED):04X}" == "70FB"
    assert all(
        access_seed(seed_for(BASE_SEED, n)) != 0 for n in range(1, 50)
    )


def test_expected_key_is_xor_mask() -> None:
    for sv in (0, 1, 0x70FB, 0xFFFF, 0x1234):
        assert expected_key(sv) == (sv ^ 0x5AA5)
    assert f"{expected_key(PROBE_SV):04X}" == "2A5E"


def test_did_value_deterministic_and_slots_distinct() -> None:
    a = did_value_for(PROBE_SEED, 0)
    b = did_value_for(PROBE_SEED, 1)
    assert a == did_value_for(PROBE_SEED, 0)
    assert a != 0 and b != 0
    assert a != b
    assert f"{a:04X}" == "01BA"
    assert f"{b:04X}" == "3FF8"


@pytest.mark.parametrize(
    ("succ", "total", "expected"),
    [
        (0, 600, [0.0, 0.6362]),
        (0, 200, [0.0, 1.8845]),
        (200, 200, [98.1155, 100.0]),
        (180, 200, [85.0594, 93.433]),
        (0, 3000, [0.0, 0.1279]),
        (0, 3800, [0.0, 0.101]),
    ],
)
def test_wilson_vectors(
    succ: int, total: int, expected: list[float]
) -> None:
    assert list(wilson_interval_pct(succ, total)) == expected


def test_wilson_empty_total() -> None:
    assert wilson_interval_pct(0, 0) == (0.0, 100.0)


# ── 응답 문자열 ──────────────────────────────────────────────────────────────


def test_hex_and_response_formatters() -> None:
    assert hex_bytes(0x50, 0x03) == "50 03"
    assert positive(0x7E, 0x00) == "7E 00"
    assert negative(0x10, 0x33) == "7F 10 33"


@pytest.mark.parametrize(
    ("resp", "kind"),
    [
        ("IDLE", "IDLE"),
        ("SUPPRESSED", "SUPPRESSED"),
        ("IGNORED", "IGNORED"),
        ("50 03", "POSITIVE"),
        ("62 F1 86 03", "POSITIVE"),
        ("7F 10 33", "NEGATIVE"),
        ("7F 3E 12", "NEGATIVE"),
    ],
)
def test_response_kind(resp: str, kind: str) -> None:
    assert response_kind(resp) == kind


def test_response_kinds_tuple() -> None:
    assert RESPONSE_KINDS == (
        "IDLE",
        "SUPPRESSED",
        "IGNORED",
        "POSITIVE",
        "NEGATIVE",
    )


# ── 서버 기본 · 세션 제어 ────────────────────────────────────────────────────


def _srv(faults: frozenset[str] = EMPTY_FAULTS) -> ServerState:
    s = ServerState()
    s.faults = faults
    return s


def _ask(
    srv: ServerState,
    req: Request,
    t: int = 0,
    sv: int = PROBE_SV,
) -> str:
    return srv.process(req, t, sv)


def test_initial_state_and_view() -> None:
    s = ServerState()
    assert s.session == SESSION_DEFAULT
    assert s.security_level == 0
    assert s.comm_control == COMM_NORMAL
    assert s.session_did == 0
    assert s.s3_armed is False
    assert s.revert_count == 0
    assert s.jitter_samples == 0
    assert s.view() == (1, 0, 0, 0, False)
    assert s.state_key() == repr(s.view())


def test_read_session_default() -> None:
    s = _srv()
    resp = _ask(s, Request(MD.REQ_READ, data=DID_ACTIVE_SESSION))
    assert resp == "62 F1 86 01"
    assert s.s3_armed is False


def test_enter_extended_arms_timer() -> None:
    s = _srv()
    assert _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0) == (
        "50 03"
    )
    assert s.session == SESSION_EXTENDED
    assert s.s3_armed is True
    assert s.last_activity_ms == 0


def test_session_invalid_subfunction() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_SESSION, sub=0x04), 100) == "7F 10 12"
    assert s.session == SESSION_EXTENDED


def test_programming_without_security_denied() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 100)
    assert resp == "7F 10 33"
    assert s.session == SESSION_EXTENDED


def test_programming_after_unlock_allowed() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    assert s.security_level == 1
    resp = _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 200)
    assert resp == "50 02"
    assert s.session == SESSION_PROGRAMMING


def test_return_to_default_resets_state() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    _ask(s, Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 200)
    _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 300)
    assert s.view() == (3, 1, 3, 0x1234, True)
    assert _ask(s, Request(MD.REQ_SESSION, sub=SESSION_DEFAULT), 400) == (
        "50 01"
    )
    assert s.view() == (1, 0, 0, 0, False)


def test_ecu_reset_clears_everything() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    _ask(s, Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 200)
    _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 300)
    assert _ask(s, Request(MD.REQ_ECU_RESET), 400) == "51 01"
    assert s.view() == (1, 0, 0, 0, False)


# ── TesterPresent ────────────────────────────────────────────────────────────


def test_tester_present_positive_refreshes_timer() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 4000) == "7E 00"
    assert s.last_activity_ms == 4000
    assert s.s3_armed is True


def test_tester_present_suppressed_refreshes_timer() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS), 4000)
    assert resp == MD.RESP_SUPPRESSED
    assert s.last_activity_ms == 4000


def test_tester_present_invalid_subfunction() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_TP, sub=0x01), 100) == "7F 3E 12"


def test_tester_present_foreign_address_ignored() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(
        s, Request(MD.REQ_TP_FOREIGN, address=FOREIGN_ADDRESS), 100
    )
    assert resp == MD.RESP_IGNORED
    assert s.last_activity_ms == 0


def test_tester_present_in_default_session_no_timer() -> None:
    s = _srv()
    assert _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 100) == "7E 00"
    assert s.s3_armed is False
    assert s.last_activity_ms == 0


# ── S3 타임아웃 ──────────────────────────────────────────────────────────────


def test_timeout_not_yet_at_4900() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(
        s, Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 4900
    )
    assert resp == "62 F1 86 03"
    assert s.session == SESSION_EXTENDED


def test_timeout_at_5000_reverts_to_default() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(
        s, Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 5000
    )
    assert resp == "62 F1 86 01"
    assert s.session == SESSION_DEFAULT
    assert s.s3_armed is False
    assert s.revert_count == 1


def test_timeout_restores_all_session_state() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    _ask(s, Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 200)
    _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 300)
    assert s.view() == (3, 1, 3, 0x1234, True)
    s.check_timeout(300 + S3_TIMEOUT_MS)
    assert s.view() == (1, 0, 0, 0, False)
    assert s.revert_count == 1


def test_tp_extends_session_to_9800_then_expires_at_9900() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 4900)
    assert s.check_timeout(9800) is False
    assert s.view()[0] == SESSION_EXTENDED
    assert s.check_timeout(9900) is True
    assert s.session == SESSION_DEFAULT


def test_timer_runs_only_when_armed() -> None:
    s = _srv()
    assert s.check_timeout(99999) is False
    assert s.revert_count == 0


def test_negative_response_also_refreshes_timer() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY ^ 1), 4000)
    assert resp == "7F 27 35"
    assert s.last_activity_ms == 4000


def test_unknown_sid_does_not_refresh_timer() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_BAD_SID, data=0x99), 4000)
    assert resp == "7F 99 11"
    assert s.last_activity_ms == 0


def test_session_change_restarts_timer() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 4500)
    assert s.session == SESSION_PROGRAMMING
    assert s.last_activity_ms == 4500
    assert s.check_timeout(9400) is False
    assert s.check_timeout(9500) is True


def test_recognized_sids_constant() -> None:
    assert set(RECOGNIZED_SIDS) == {
        0x10,
        0x11,
        0x22,
        0x27,
        0x28,
        0x2E,
        0x3E,
    }
    assert RX_ADDRESS == 0x7E0
    assert FOREIGN_ADDRESS == 0x7E8


# ── 보안 · 통신 제어 · DID ───────────────────────────────────────────────────


def test_security_seed_in_default_denied() -> None:
    s = _srv()
    resp = _ask(s, Request(MD.REQ_SEC_SEED))
    assert resp == "7F 27 7F"


def test_security_seed_and_key_flow() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    seed_hi = (PROBE_SV >> 8) & 0xFF
    seed_lo = PROBE_SV & 0xFF
    assert _ask(s, Request(MD.REQ_SEC_SEED), 100) == (
        f"67 01 {seed_hi:02X} {seed_lo:02X}"
    )
    assert _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY ^ 1), 200) == (
        "7F 27 35"
    )
    assert s.security_level == 0
    assert _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 300) == "67 02"
    assert s.security_level == 1


def test_comm_control_set_and_invalid() -> None:
    s = _srv()
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 100) == (
        "68 03"
    )
    assert s.comm_control == COMM_DISABLE_RX_TX
    assert _ask(s, Request(MD.REQ_COMM, sub=COMM_NORMAL), 200) == "68 00"
    assert s.comm_control == COMM_NORMAL
    assert _ask(s, Request(MD.REQ_COMM, sub=0x09), 300) == "7F 28 12"


def test_comm_control_in_default_denied() -> None:
    s = _srv()
    assert _ask(s, Request(MD.REQ_COMM, sub=COMM_NORMAL)) == "7F 28 7F"


def test_write_did_only_in_extended() -> None:
    s = _srv()
    assert _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234)) == "7F 2E 7F"
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 200)
    assert _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 300) == (
        "7F 2E 7F"
    )
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 400)
    assert _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 500) == (
        "6E F1 99"
    )
    assert s.session_did == 0x1234
    assert _ask(
        s, Request(MD.REQ_READ, data=DID_SESSION_SETTING), 600
    ) == "62 F1 99 12 34"


def test_read_unknown_did_out_of_range() -> None:
    s = _srv()
    assert _ask(s, Request(MD.REQ_READ, data=0x1234)) == "7F 22 31"


def test_unknown_kind_raises() -> None:
    s = _srv()
    with pytest.raises(ValueError, match="unknown request kind"):
        _ask(s, Request("NOPE"))


# ── 결함 스위치 14종 ─────────────────────────────────────────────────────────


def test_fault_timeout_does_not_revert_session() -> None:
    s = _srv(frozenset({"timeout_does_not_revert_session"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert s.check_timeout(5000) is True
    assert s.session == SESSION_EXTENDED
    assert s.s3_armed is False
    assert s.revert_count == 1


def test_fault_tester_present_not_refreshing() -> None:
    s = _srv(frozenset({"tester_present_not_refreshing"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 4900) == (
        "7E 00"
    )
    assert s.last_activity_ms == 0
    assert s.check_timeout(5000) is True


def test_fault_suppress_bit_sends_response() -> None:
    s = _srv(frozenset({"suppress_bit_sends_response"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS), 100)
    assert resp == "7E 00"
    assert s.last_activity_ms == 100


def test_fault_suppress_bit_not_refreshing() -> None:
    s = _srv(frozenset({"suppress_bit_not_refreshing"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS), 4900)
    assert resp == MD.RESP_SUPPRESSED
    assert s.last_activity_ms == 0


def test_fault_invalid_tp_subfunction_accepted() -> None:
    s = _srv(frozenset({"invalid_tp_subfunction_accepted"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_TP, sub=0x01), 100) == "7E 01"
    assert s.last_activity_ms == 100


def test_fault_foreign_address_tp_refreshes() -> None:
    s = _srv(frozenset({"foreign_address_tp_refreshes"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(
        s, Request(MD.REQ_TP_FOREIGN, address=FOREIGN_ADDRESS), 4900
    )
    assert resp == MD.RESP_IGNORED
    assert s.last_activity_ms == 4900


def test_fault_unknown_service_refreshes_s3() -> None:
    s = _srv(frozenset({"unknown_service_refreshes_s3"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_BAD_SID, data=0x99), 4900) == "7F 99 11"
    assert s.last_activity_ms == 4900


def test_fault_nrc_does_not_refresh_s3() -> None:
    s = _srv(frozenset({"nrc_does_not_refresh_s3"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY ^ 1), 4900) == (
        "7F 27 35"
    )
    assert s.last_activity_ms == 0
    assert s.check_timeout(5000) is True


def test_fault_session_change_not_restarting_s3() -> None:
    s = _srv(frozenset({"session_change_not_restarting_s3"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    assert _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 2000) == (
        "50 02"
    )
    assert s.last_activity_ms == 100
    assert s.check_timeout(5099) is False
    assert s.check_timeout(5100) is True


def test_fault_programming_without_security_allowed() -> None:
    s = _srv(frozenset({"programming_without_security_allowed"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    resp = _ask(s, Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 100)
    assert resp == "50 02"
    assert s.session == SESSION_PROGRAMMING


def test_fault_security_not_locked_on_timeout() -> None:
    s = _srv(frozenset({"security_not_locked_on_timeout"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_SEC_KEY, data=PROBE_KEY), 100)
    s.check_timeout(5100)
    assert s.view() == (1, 1, 0, 0, False)


def test_fault_comm_control_not_restored_on_timeout() -> None:
    s = _srv(frozenset({"comm_control_not_restored_on_timeout"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 100)
    s.check_timeout(5100)
    assert s.view() == (1, 0, 3, 0, False)


def test_fault_session_did_not_restored_on_timeout() -> None:
    s = _srv(frozenset({"session_did_not_restored_on_timeout"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(s, Request(MD.REQ_WRITE_DID, data=0x1234), 100)
    s.check_timeout(5100)
    assert s.view() == (1, 0, 0, 0x1234, False)


def test_fault_s3_timeout_short_config() -> None:
    s = _srv(frozenset({"s3_timeout_short_config"}))
    _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    assert s.check_timeout(S3_TIMEOUT_SHORT_MS - 1) is False
    assert s.check_timeout(S3_TIMEOUT_SHORT_MS) is True
    assert S3_TIMEOUT_SHORT_MS == 4000
    assert S3_TIMEOUT_MS == 5000


def test_limitation_timer_jitter_unobservable() -> None:
    plain = _srv()
    jitter = _srv(frozenset({LIMITATION_KEY}))
    for s in (plain, jitter):
        _ask(s, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
        _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 100)
        _ask(s, Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 200)
    assert jitter.jitter_samples == 2
    assert plain.jitter_samples == 0
    assert jitter.view() == plain.view()


# ── 복사 · 감독관 ────────────────────────────────────────────────────────────


def test_copy_from_copies_observable_state_only() -> None:
    ref = _srv()
    _ask(ref, Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0)
    _ask(ref, Request(MD.REQ_WRITE_DID, data=0x55AA), 100)
    flt = _srv()
    flt.revert_count = 7
    flt.jitter_samples = 9
    flt.copy_from(ref)
    assert flt.view() == ref.view()
    assert flt.last_activity_ms == ref.last_activity_ms
    assert flt.revert_count == 7
    assert flt.jitter_samples == 9


def test_classify_mismatch_cases() -> None:
    assert classify_mismatch("tester_present_not_refreshing", "A", "B") == (
        "tester_present_not_refreshing"
    )
    assert classify_mismatch(LIMITATION_KEY, "A", "A") == LIMITATION_KEY
    assert classify_mismatch("normal", "A", "B") == UNCLASSIFIED_REASON


def test_monitor_no_mismatch_no_flags() -> None:
    mon = ControlMonitor()
    out = mon.checkpoint(
        0,
        "normal",
        ref_view=(1, 0, 0, 0, False),
        flt_view=(1, 0, 0, 0, False),
        ref_resp="62 F1 86 01",
        flt_resp="62 F1 86 01",
        converged=True,
    )
    assert out == []
    assert mon.checkpoints == 1
    assert mon.fault_log == []
    assert mon.latched == {}


def test_monitor_latches_and_clears() -> None:
    mon = ControlMonitor()
    out = mon.checkpoint(
        100,
        "suppress_bit_sends_response",
        ref_view=(3, 0, 0, 0, True),
        flt_view=(3, 0, 0, 0, True),
        ref_resp=MD.RESP_SUPPRESSED,
        flt_resp="7E 00",
        converged=True,
    )
    assert out == ["suppress_bit_sends_response"]
    assert mon.fault_times == {"suppress_bit_sends_response": 100}
    assert mon.active_domains() == ("SUPP",)
    assert mon.latched
    out2 = mon.checkpoint(
        200,
        "normal",
        ref_view=(3, 0, 0, 0, True),
        flt_view=(3, 0, 0, 0, True),
        ref_resp="62 F1 86 03",
        flt_resp="62 F1 86 03",
        converged=True,
    )
    assert out2 == []
    assert mon.latched == {}
    assert mon.latched_cleared_t == 200
    assert mon.active_reason is None


def test_monitor_keeps_active_reason_across_steps() -> None:
    mon = ControlMonitor()
    mon.checkpoint(
        100,
        "security_not_locked_on_timeout",
        ref_view=(1, 0, 0, 0, False),
        flt_view=(1, 1, 0, 0, False),
        ref_resp="7E 00",
        flt_resp="7E 00",
        converged=False,
    )
    mon.checkpoint(
        200,
        "normal",
        ref_view=(1, 0, 0, 0, False),
        flt_view=(1, 1, 0, 0, False),
        ref_resp="7E 00",
        flt_resp="7E 00",
        converged=False,
    )
    assert mon.fault_counts == {"security_not_locked_on_timeout": 2}
    assert mon.fault_times == {"security_not_locked_on_timeout": 100}


def test_monitor_unclassified_reason() -> None:
    mon = ControlMonitor()
    out = mon.checkpoint(
        0,
        "normal",
        ref_view=(1, 0, 0, 0, False),
        flt_view=(3, 0, 0, 0, True),
        ref_resp="X",
        flt_resp="Y",
        converged=False,
    )
    assert out == [UNCLASSIFIED_REASON]


def test_anomaly_latch_constant() -> None:
    assert ANOMALY_LATCH_MS == 300


# ── 스케줄 · 시나리오 정의 ───────────────────────────────────────────────────


def test_schedule_shape() -> None:
    sched = M.build_schedule()
    assert len(sched.steps) == 82
    assert sched.end_ms == 62000
    assert len(sched.phase_order) == 16
    assert sched.phase_order == M.ALL_PHASES
    assert sched.steps[0].t_ms == 0
    assert sched.steps[-1].t_ms == 61600
    times = [s.t_ms for s in sched.steps]
    assert times == sorted(times)
    assert len(set(times)) == 82
    assert all(t % STEP_MS == 0 for t in times)
    counts: dict[str, int] = {}
    for step in sched.steps:
        counts[step.phase] = counts.get(step.phase, 0) + 1
    assert counts["enter_extended"] == 10
    assert sum(counts.values()) == 82


def test_schedule_action_counts() -> None:
    codes = [s.action.code for s in M._BASE_SCHEDULE.steps]
    assert codes.count("SES") == 18
    assert codes.count("TP") == 9
    assert codes.count("TP_FOREIGN") == 1
    assert codes.count("READ") == 11
    assert codes.count("SEC_SEED") == 3
    assert codes.count("SEC_KEY") == 4
    assert codes.count("COMM") == 2
    assert codes.count("WRITE_DID") == 2
    assert codes.count("ECU_RESET") == 13
    assert codes.count("BAD_SID") == 1
    assert codes.count("IDLE") == 18


def test_schedule_ctx_matches_target_scenarios() -> None:
    ctxs = {
        s.action.ctx
        for s in M._BASE_SCHEDULE.steps
        if s.action.ctx != "normal"
    }
    assert ctxs == set(TARGET_KEYS)


def test_scenario_specs_shape() -> None:
    assert len(M.SCENARIOS) == 15
    assert len(TARGET_KEYS) == 14
    assert LIMITATION_KEYS == [LIMITATION_KEY]
    assert [s.key for s in M.SCENARIOS] == list(SCENARIO_ORDER)
    assert len(set(SCENARIO_ORDER)) == 15
    assert set(FAULT_SWITCHES) == set(SCENARIO_ORDER)
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert all(s.switch == s.key for s in M.SCENARIOS)


def test_scenario_windows_in_range_and_on_grid() -> None:
    step_times = {s.t_ms for s in M._BASE_SCHEDULE.steps}
    for spec in M.SCENARIOS:
        assert 0 <= spec.fault_start_ms < spec.fault_end_ms <= 62000
        assert spec.fault_start_ms in step_times
        assert spec.fault_end_ms > spec.fault_start_ms
        assert spec.fault_start_ms % STEP_MS == 0


def test_scenario_domains_distribution() -> None:
    counts = {d: 0 for d in DOMAIN_ORDER}
    for key in TARGET_KEYS:
        counts[FAULT_DOMAINS[key]] += 1
    assert counts == {
        "S3": 3,
        "TP": 2,
        "SUPP": 2,
        "ADDR": 1,
        "SESSION": 2,
        "SEC": 1,
        "STATE": 2,
        "CFG": 1,
    }


def test_normal_phases_contract() -> None:
    assert len(M.NORMAL_FAMILIES) == 3
    assert M.NORMAL_PHASES["normal_full_flow"] == M.ALL_PHASES
    assert len(M.NORMAL_PHASES["normal_session_lifecycle"]) == 3
    assert len(M.NORMAL_PHASES["normal_state_restore"]) == 5
    all_phase_set = set(M.ALL_PHASES)
    for phases in M.NORMAL_PHASES.values():
        assert set(phases) <= all_phase_set


# ── 실행 결과: 정상 3갈래 ────────────────────────────────────────────────────


def test_run_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == BASE_SEED == 20261247
    assert run["experiment"] == "vehicle_sw/s3_testerpresent"
    assert run["title"] == MD.TITLE
    assert run["scenario_order"] == list(SCENARIO_ORDER)
    assert len(run["scenario_order"]) == 15
    assert run["runtime_sec"] >= 0


def test_thresholds_shape(run: dict[str, Any]) -> None:
    th = run["thresholds"]
    assert th["trials_per_scenario"] == DEFAULT_TRIALS == 200
    assert th["normal_trials_per_family"] == 200
    assert th["s3_timeout_ms"] == S3_TIMEOUT_MS == 5000
    assert th["s3_timeout_short_ms"] == S3_TIMEOUT_SHORT_MS == 4000
    assert th["step_ms"] == STEP_MS == 100
    assert th["anomaly_latch_ms"] == ANOMALY_LATCH_MS == 300
    assert th["schedule_end_ms"] == 62000
    assert th["schedule_steps"] == 82
    assert th["schedule_phases"] == 16
    assert th["expected_scenarios"] == 14
    assert th["limitation_scenarios"] == 1
    assert th["scenario_count"] == 15
    assert th["probe_vector_count"] == 35


def test_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials_per_family"] == 200
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["requests_total"] == 19800
    assert n["positive_total"] == 17600
    assert n["negative_total"] == 1200
    assert n["suppressed_total"] == 800
    assert n["ignored_total"] == 200
    assert n["timeouts_ref_total"] == 3400
    assert n["timeouts_flt_total"] == 3400
    assert n["resets_total"] == 3800
    assert n["checkpoints_total"] == 25000
    assert n["event_count_total"] == 0
    assert n["jitter_samples_flt_total"] == 0


def test_normal_histograms(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["response_hist_total"] == {
        "50 02": 200,
        "50 03": 4400,
        "51 01": 3800,
        "62 F1 86 01": 800,
        "62 F1 86 03": 1800,
        "62 F1 99": 1200,
        "67 01": 1000,
        "67 02": 1000,
        "68 03": 800,
        "6E F1 99": 800,
        "7E 00": 1800,
        "7F 10 33": 600,
        "7F 27 35": 200,
        "7F 3E 12": 200,
        "7F 99 11": 200,
        "IGNORED": 200,
        "SUPPRESSED": 800,
    }


@pytest.mark.parametrize(
    ("family", "requests", "checks"),
    [
        ("normal_full_flow", 12800, 16400),
        ("normal_session_lifecycle", 3000, 3600),
        ("normal_state_restore", 4000, 5000),
    ],
)
def test_normal_family_totals(
    run: dict[str, Any], family: str, requests: int, checks: int
) -> None:
    fam = run["normal"]["families"][family]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["requests_total"] == requests
    assert fam["checkpoints_total"] == checks
    assert fam["event_count_total"] == 0


def test_normal_family_phase_lists(run: dict[str, Any]) -> None:
    for family in M.NORMAL_FAMILIES:
        fam = run["normal"]["families"][family]
        assert fam["phases"] == list(M.NORMAL_PHASES[family])
        assert fam["label"] == M.NORMAL_FAMILY_LABELS[family]
        per = fam["requests_per_trial"]
        assert per["min"] == per["median"] == per["max"]


# ── 실행 결과: 시나리오 · 한계 · 대조 ────────────────────────────────────────


def test_totals_scenario(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 14
    assert t["limitation_scenarios"] == 1
    assert t["target_trials"] == 2800
    assert t["detected"] == 2800
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.863
    assert t["wilson95_upper_pct"] == 100.0
    assert t["isolated"] == 3000
    assert t["recovered"] == 3000
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3000
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1279
    assert t["normal_trials"] == 600
    assert t["normal_false_alarms"] == 0
    assert t["normal_wilson95_upper_pct"] == 0.6362


def test_totals_activity(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["requests"] == 192000
    assert t["positive"] == 165000
    assert t["negative"] == 15000
    assert t["suppressed"] == 9000
    assert t["ignored"] == 3000
    assert t["fault_events"] == 3800
    assert t["timeouts_ref"] == 33000
    assert t["timeouts_flt"] == 33000
    assert t["resets"] == 39000
    assert t["session_changes"] == 48000
    assert t["tester_present"] == 27000
    assert t["jitter_samples_flt"] == 10400


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_each_target_detected_full(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["extra_reasons"] == []
    assert s["affected_domains"] == [s["domain"]]
    assert s["blast_radius"] == 1
    assert s["fault_counts_total"] == {
        key: EVENTS_TOTAL[key] * 200,
    }
    assert s["out_of_window_false_alarm_trials"] == 0
    assert s["state_converged_end"] is True


EVENTS_TOTAL: dict[str, int] = {
    **{
        k: v
        for k, v in G.EVENTS_PER_TRIAL.items()
        if not k.startswith("timer_jitter")
    },
}


def test_limitation_scenario(run: dict[str, Any]) -> None:
    s = run["scenarios"][LIMITATION_KEY]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["expected_reasons"] == []
    assert s["affected_domains"] == []
    assert s["fault_counts_total"] == {}
    assert s["event_count_total"] == 0
    assert s["jitter_samples_flt"] == 10400
    assert s["first_detection_time_ms"] is None


@pytest.mark.parametrize(
    ("key", "first", "last", "recovery"),
    [
        ("timeout_does_not_revert_session", 6000, 6100, 6400),
        ("tester_present_not_refreshing", 11300, 11300, 11600),
        ("suppress_bit_sends_response", 11600, 11600, 11900),
        ("suppress_bit_not_refreshing", 16900, 16900, 17200),
        ("invalid_tp_subfunction_accepted", 17200, 17200, 17500),
        ("foreign_address_tp_refreshes", 22500, 22500, 22800),
        ("unknown_service_refreshes_s3", 27800, 27800, 28100),
        ("nrc_does_not_refresh_s3", 33100, 33100, 33400),
        ("session_change_not_restarting_s3", 38700, 38700, 39000),
        ("programming_without_security_allowed", 39100, 39200, 39500),
        ("security_not_locked_on_timeout", 44600, 44700, 45000),
        ("comm_control_not_restored_on_timeout", 50000, 50100, 50400),
        ("session_did_not_restored_on_timeout", 55400, 55500, 55800),
        ("s3_timeout_short_config", 59700, 59700, 60700),
    ],
)
def test_scenario_timings(
    run: dict[str, Any], key: str, first: int, last: int, recovery: int
) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_time_ms"] == first
    assert s["last_event_time_ms"] == last
    assert s["recovery_time_ms"]["median"] == float(recovery)
    assert s["recovery_latency_ms"]["median"] == float(recovery - last)
    assert s["detection_latency_ms"] == first - s["fault_start_ms"]
    per = s["event_count_per_trial"]
    assert per["min"] == per["median"] == per["max"]
    assert per["min"] == EVENTS_TOTAL[key]


def test_detection_latency_summary(run: dict[str, Any]) -> None:
    lat = {
        k: run["scenarios"][k]["detection_latency_ms"]
        for k in TARGET_KEYS
    }
    assert lat["tester_present_not_refreshing"] == 4900
    assert lat["suppress_bit_not_refreshing"] == 4900
    assert lat["foreign_address_tp_refreshes"] == 4900
    assert lat["unknown_service_refreshes_s3"] == 4900
    assert lat["nrc_does_not_refresh_s3"] == 4900
    assert lat["session_change_not_restarting_s3"] == 4900
    assert lat["security_not_locked_on_timeout"] == 0
    assert lat["comm_control_not_restored_on_timeout"] == 0
    assert lat["session_did_not_restored_on_timeout"] == 0
    assert lat["s3_timeout_short_config"] == 4000


def test_scenario_response_histograms(run: dict[str, Any]) -> None:
    full = run["normal"]["families"]["normal_full_flow"][
        "response_hist_total"
    ]
    for key in TARGET_KEYS:
        assert run["scenarios"][key]["response_hist"] == full
    assert full["7E 00"] == 1000
    assert full["SUPPRESSED"] == 600
    assert full["7F 27 35"] == 200


def test_scenario_active_counts(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["requests"] == 64 * 200
        assert s["timeouts_ref"] == 11 * 200
        assert s["timeouts_flt"] == 11 * 200
        assert s["resets"] == 13 * 200
        assert s["session_changes"] == 16 * 200
        assert s["tester_present"] == 9 * 200
        assert s["checkpoints_total"] == 82 * 200


def test_scenario_control_and_isolation_sample() -> None:
    for key in ("timeout_does_not_revert_session", "nrc_does_not_refresh_s3"):
        spec = SCENARIOS_BY_KEY[key]
        stream = SCENARIO_ORDER.index(key)
        controls = [
            M.run_control(
                spec, M._trial_seed(BASE_SEED, stream, trial), trial
            )
            for trial in range(3)
        ]
        assert all(c["event_count"] == 0 for c in controls)
        assert all(c["state_converged_end"] for c in controls)


def test_scenario_trial_isolation_sample() -> None:
    spec = SCENARIOS_BY_KEY["tester_present_not_refreshing"]
    seed = M._trial_seed(BASE_SEED, 1, 7)
    raw = M.run_trial(spec, seed, 7)
    assert raw["injected"] is True
    assert raw["trial"] == 7
    assert raw["seen_reasons"] == ["tester_present_not_refreshing"]
    assert raw["fault_counts"] == {"tester_present_not_refreshing": 1}
    assert raw["first_event_time_ms"] == 11300
    assert raw["recovery_time_ms"] == 11600
    assert raw["affected_domains"] == ["TP"]


# ── 벡터 · 추적 · 재현 ───────────────────────────────────────────────────────


def test_seed_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]["seeds"]
    assert vec["base_seed"] == "20261247"
    assert vec["seed_for_0"] == "A1F58D30BDE687A9"
    assert vec["seed_for_1"] == "4A95BDD9A1C8F42C"
    assert vec["trial_seed_0_0"] == "A1F58D30BDE687A9"
    assert vec["access_seed_sample"] == "70FB"
    assert vec["expected_key_sample"] == "2A5E"
    assert vec["did_sample_0"] == "01BA"
    assert vec["did_sample_1"] == "3FF8"


def test_policy_vector(run: dict[str, Any]) -> None:
    p = run["vectors"]["policy"]
    assert p["s3_timeout_ms"] == 5000
    assert p["s3_timeout_short_ms"] == 4000
    assert p["step_ms"] == 100
    assert p["anomaly_latch_ms"] == 300
    assert p["sessions"] == [1, 2, 3]
    assert p["recognized_sids"] == [
        "0x10",
        "0x11",
        "0x22",
        "0x27",
        "0x28",
        "0x2E",
        "0x3E",
    ]
    assert p["comm_states"] == [0, 3]
    assert p["tp_positive_sub"] == "0x00"
    assert p["tp_suppress_sub"] == "0x80"
    assert p["did_active_session"] == "0xF186"
    assert p["did_session_setting"] == "0xF199"
    assert p["dids"] == ["0xF186", "0xF199"]
    assert p["rx_address"] == "0x7E0"
    assert p["foreign_address"] == "0x7E8"
    assert p["response_kinds"] == list(RESPONSE_KINDS)
    assert p["domains"] == list(DOMAIN_ORDER)


def test_probe_vector_count_and_names(run: dict[str, Any]) -> None:
    probes = run["vectors"]["probe_vectors"]
    assert len(probes) == 35
    names = [p["name"] for p in probes]
    assert len(names) == len(set(names))
    assert probes[0] == {
        "name": "default_read_session",
        "req": "0x22 F186 @default",
        "resp": "62 F1 86 01",
    }


PROBE_EXPECT = {
    "default_read_session": "62 F1 86 01",
    "enter_extended": "50 03",
    "extended_read_session": "62 F1 86 03",
    "tp_positive": "7E 00",
    "tp_suppressed": "SUPPRESSED",
    "tp_invalid_sub": "7F 3E 12",
    "tp_foreign_ignored": "IGNORED",
    "unknown_sid_rejected": "7F 99 11",
    "session_invalid_sub": "7F 10 12",
    "programming_without_security": "7F 10 33",
    "sec_seed_sample": "67 01 70 FB",
    "sec_key_wrong": "7F 27 35",
    "sec_key_ok": "67 02",
    "programming_with_key": "50 02",
    "write_did_in_programming": "7F 2E 7F",
    "back_to_extended": "50 03",
    "comm_disable": "68 03",
    "comm_invalid_sub": "7F 28 12",
    "write_did_extended": "6E F1 99",
    "read_did_setting": "62 F1 99 12 34",
    "read_unknown_did": "7F 22 31",
    "ecu_reset": "51 01",
    "after_reset_read_session": "62 F1 86 01",
    "sec_seed_in_default": "7F 27 7F",
    "comm_in_default": "7F 28 7F",
    "write_did_in_default": "7F 2E 7F",
    "sec_seed_sample_hex": "70 FB",
    "timeout_not_yet_4900": "62 F1 86 03",
    "timeout_at_5000_reverts": "62 F1 86 01",
    "keepalive_tp_alive_9800": "62 F1 86 03",
    "keepalive_tp_timeout_14800": "62 F1 86 01",
    "suppressed_tp_alive_9800": "62 F1 86 03",
    "timeout_clears_security": "7F 10 33",
    "timeout_clears_did": "62 F1 99 00 00",
    "session_change_restarts_s3": "62 F1 86 02",
}


@pytest.mark.parametrize(("name", "resp"), sorted(PROBE_EXPECT.items()))
def test_probe_expected(
    run: dict[str, Any], name: str, resp: str
) -> None:
    probes = {
        p["name"]: p["resp"]
        for p in run["vectors"]["probe_vectors"]
    }
    assert probes[name] == resp


def test_trace_vector(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["scenario"] == "tester_present_not_refreshing"
    assert tr["seed"] == 13292015409244912228
    assert tr["first_phase"] == "enter_extended"
    assert tr["first_req"] == "SES -> ref=50 03 flt=50 03"
    assert tr["first_fault"] == "tester_present_not_refreshing"
    assert tr["event_count"] == 99
    assert tr["kinds"] == {"fault": 1, "phase": 16, "step": 82}
    assert tr["fault_events"] == 1
    assert tr["first_event_time_ms"] == 11300
    assert tr["recovery_time_ms"] == 11600
    assert tr["recovery_latency_ms"] == 300
    assert tr["state_digest_end"] == "5ce825a1299ebee7"
    assert len(tr["events"]) == 99
    assert all({"t", "kind", "detail"} <= set(ev) for ev in tr["events"])


def test_replay_vector(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["scenario"] == "tester_present_not_refreshing"
    assert rep["seed"] == 13292015409244912228
    assert rep["digest_a"] == rep["digest_b"] == "5ce825a1299ebee7"
    assert rep["match"] is True


def test_wilson_vector(run: dict[str, Any]) -> None:
    w = run["vectors"]["wilson"]
    assert w["zero_n600"] == [0.0, 0.6362]
    assert w["zero_n200"] == [0.0, 1.8845]
    assert w["full_n200"] == [98.1155, 100.0]
    assert w["n180_n200"] == [85.0594, 93.433]
    assert w["zero_n3800"] == [0.0, 0.101]
    assert w["zero_n3000"] == [0.0, 0.1279]
    assert w["full_target"] == [99.863, 100.0]
    assert w["zero_n2800"] == [0.0, 0.137]


def test_resp_code_normalization() -> None:
    assert M.resp_code("67 01 70 FB") == "67 01"
    assert M.resp_code("62 F1 99 12 34") == "62 F1 99"
    assert M.resp_code("62 F1 86 03") == "62 F1 86 03"
    assert M.resp_code("7F 10 33") == "7F 10 33"
    assert M.resp_code("SUPPRESSED") == "SUPPRESSED"
    assert M.resp_code("IDLE") == "IDLE"


def test_make_request_covers_all_codes() -> None:
    seed = 123456789
    for step in M._BASE_SCHEDULE.steps:
        req = M._make_request(step.action, seed)
        assert req.kind in MD.REQUEST_KINDS
        assert isinstance(req, Request)


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(
    run: dict[str, Any], checks: list[dict[str, Any]]
) -> None:
    assert len(checks) == 2027
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert all(c["ok"] for c in checks)
    assert len({c["id"] for c in checks}) == len(checks)
    assert run["totals"]["detected"] == 2800


def test_gate_group_counts(checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(checks)
    assert groups == {
        "model": {"total": 207, "passed": 207},
        "normal": {"total": 165, "passed": 165},
        "scenario": {"total": 404, "passed": 404},
        "contract": {"total": 1217, "passed": 1217},
        "replay": {"total": 34, "passed": 34},
    }


def test_gate_contracts_locked() -> None:
    assert G.META_CONTRACT["title"] == MD.TITLE
    assert G.META_CONTRACT["base_seed"] == 20261247
    assert G.META_CONTRACT["scenario_order"] == list(SCENARIO_ORDER)
    assert G.TRACE_EVENT_COUNT == 99
    assert G.TRACE_SEED == 13292015409244912228
    assert G.TOTALS_CONTRACT["detected"] == 2800
    assert G.TOTALS_CONTRACT["control_trials"] == 3000
    assert len(G.SCENARIO_CONTRACT) == 15
    assert len(G.SCENARIO_DIGESTS) == 15


def test_gate_detects_tampered_totals(run: dict[str, Any]) -> None:
    tampered = {
        **run,
        "totals": {**run["totals"], "detected": 2799},
    }
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed
    assert any("detected" in cid for cid in failed)


def test_gate_detects_tampered_scenario(run: dict[str, Any]) -> None:
    scenarios = {
        **run["scenarios"],
        "tester_present_not_refreshing": {
            **run["scenarios"]["tester_present_not_refreshing"],
            "first_detection_time_ms": 11400,
        },
    }
    tampered = {**run, "scenarios": scenarios}
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed
    assert any("tester_present_not_refreshing" in cid for cid in failed)
    assert any("first_detection_time_ms" in cid for cid in failed)


def test_gate_detects_tampered_probe(run: dict[str, Any]) -> None:
    probes = [dict(p) for p in run["vectors"]["probe_vectors"]]
    probes[0]["resp"] = "DEADBEEF"
    vectors = {**run["vectors"], "probe_vectors": probes}
    tampered = {**run, "vectors": vectors}
    checks = G.evaluate(tampered)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert any("probes[0].resp" in cid for cid in failed)


def test_gate_render_text_smoke(
    run: dict[str, Any], checks: list[dict[str, Any]]
) -> None:
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": len(checks),
            "failed": len(checks) - passed,
            "verdict": "PASS",
            "exit_code": 0,
            "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "PASS (2027/2027)" in text
    assert "| tester_present_not_refreshing | 200/200 |" in text
    assert "탐지 2800/2800 (100.0 %)" in text
    assert "한계 0/200" in text
