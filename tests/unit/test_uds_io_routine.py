"""차량 SW QA #20 — UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제 단위 테스트.

모델(0x2F 대상·루틴 정의 · 시드·키 · 결과 벡터 · 요청 인코더 · 가상 ECU ·
불일치 분류 · 감독관), 시뮬레이션(스케줄 · 정상 3갈래 · 시나리오 15종 +
한계 1종 · 대조 오탐 · 벡터), 게이트(1,674검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.uds_io_routine import gate_io20 as G
from experiments.vehicle_sw.uds_io_routine import io_sim as M
from experiments.vehicle_sw.uds_io_routine.io_model import (
    BASE_SEED,
    BATTERY_LOW_MV,
    BATTERY_MIN_MV,
    BATTERY_NOMINAL_MV,
    DID_FAN,
    DID_IO_STATUS,
    DID_THROTTLE,
    DID_VIN,
    DOMAIN_ORDER,
    ECU_DST,
    EMPTY_FAULTS,
    ENV_NOMINAL,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_SWITCHES,
    IO_DEFS,
    IO_FREEZE,
    IO_MODE_ECU,
    IO_MODE_FREEZE,
    IO_MODE_SHORT_TERM,
    IO_OPTIONS,
    IO_ORDER,
    IO_RESET_TO_DEFAULT,
    IO_RETURN_TO_ECU,
    IO_SHORT_TERM,
    NRC_CONDITIONS_NOT_CORRECT,
    NRC_INCORRECT_LENGTH,
    NRC_INVALID_KEY,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_REQUEST_SEQUENCE_ERROR,
    NRC_SECURITY_ACCESS_DENIED,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    RID_CALIBRATION,
    RID_FAN_LEARN,
    RID_FAN_SELF_TEST,
    ROUTINE_DEFS,
    ROUTINE_IDLE,
    ROUTINE_ORDER,
    ROUTINE_REQUEST_RESULTS,
    ROUTINE_START,
    ROUTINE_STOP,
    S3_TIMEOUT_MS,
    SEC_LEVEL_1,
    SEC_LEVEL_2,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    SESSION_NAMES,
    SID_IO_CONTROL,
    SID_NAMES,
    SID_ROUTINE_CONTROL,
    SPEED_MOVING_KPH,
    TESTER_SRC,
    UNCLASSIFIED_REASON,
    ControlMonitor,
    Env,
    SplitMix64,
    UdsEcu,
    UdsRequest,
    classify_mismatch,
    derive_key,
    fault_code_hex,
    req_io_control,
    req_key,
    req_read,
    req_reset,
    req_routine,
    req_seed,
    req_session,
    req_tester_present,
    routine_result_bytes,
    seed_for,
)

TARGET_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected
]
LIMIT_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation
]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 14초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _req(data: bytes) -> UdsRequest:
    return UdsRequest(data)


def _fresh(faults: frozenset[str] = EMPTY_FAULTS) -> UdsEcu:
    ecu = UdsEcu(BASE_SEED)
    ecu.faults = faults
    return ecu


def _go(ecu: UdsEcu, data: bytes, t: int, env: Env = ENV_NOMINAL) -> Any:
    return ecu.submit(_req(data), t, env)


def _key(level: int) -> int:
    return derive_key(seed_for(BASE_SEED, level - 1))


def _unlock(ecu: UdsEcu, level: int = 1, t: int = 0) -> None:
    """Extended 세션으로 열고 지정 보안 레벨을 해제한다(테스트 준비용)."""
    _go(ecu, req_session(SESSION_EXTENDED), t)
    _go(ecu, req_seed(level), t + 20)
    _go(ecu, req_key(level, _key(level)), t + 40)


# ── PRNG · 시드 · 키 · 결과 ──────────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert all(0 <= v <= 0xFFFFFFFFFFFFFFFF for v in seq_a)


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    values = [rng.randrange(10, 20) for _ in range(200)]
    assert all(10 <= v < 20 for v in values)
    assert len(set(values)) > 1


def test_seed_for_deterministic_and_distinct() -> None:
    assert seed_for(BASE_SEED, 0) == seed_for(BASE_SEED, 0)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED + 1, 0)


def test_seed_key_vector() -> None:
    s1 = seed_for(BASE_SEED, 0)
    s2 = seed_for(BASE_SEED, 1)
    assert f"{s1:08X}" == "F9F70A2E"
    assert f"{derive_key(s1):08X}" == "73726074"
    assert f"{derive_key(s1 ^ 0x01):08X}" == "737260F4"
    assert f"{s2:08X}" == "DA35D0FD"
    assert f"{derive_key(s2):08X}" == "921F09E5"


def test_derive_key_deterministic() -> None:
    assert derive_key(0) == derive_key(0)
    assert derive_key(1) != derive_key(2)
    assert 0 <= derive_key(0xDEADBEEF) <= 0xFFFFFFFF


def test_routine_result_vectors() -> None:
    assert routine_result_bytes(BASE_SEED, RID_FAN_SELF_TEST) == b"\x30\xe4"
    assert routine_result_bytes(BASE_SEED, RID_FAN_LEARN) == b"\x4f\x6c"
    assert routine_result_bytes(BASE_SEED, RID_CALIBRATION) == b"\x4b\x5a"
    assert routine_result_bytes(BASE_SEED, RID_FAN_LEARN) != (
        routine_result_bytes(BASE_SEED + 1, RID_FAN_LEARN)
    )


# ── 정책 표 · 사유 표 ────────────────────────────────────────────────────────


def test_io_defs_table() -> None:
    assert IO_ORDER == (DID_FAN, DID_THROTTLE)
    assert IO_DEFS[DID_FAN].required_level == 1
    assert IO_DEFS[DID_THROTTLE].required_level == 2
    assert IO_DEFS[DID_FAN].default_output == 0x40
    assert IO_DEFS[DID_THROTTLE].default_output == 0x20
    assert IO_DEFS[DID_FAN].name == "fan_duty"


def test_routine_defs_table() -> None:
    assert ROUTINE_ORDER == (RID_FAN_SELF_TEST, RID_FAN_LEARN,
                             RID_CALIBRATION)
    assert ROUTINE_DEFS[RID_FAN_SELF_TEST].duration_ms == 240
    assert ROUTINE_DEFS[RID_FAN_LEARN].duration_ms == 480
    assert ROUTINE_DEFS[RID_CALIBRATION].duration_ms == 320
    assert ROUTINE_DEFS[RID_FAN_SELF_TEST].required_level == 1
    assert ROUTINE_DEFS[RID_FAN_LEARN].required_level == 1
    assert ROUTINE_DEFS[RID_CALIBRATION].required_level == 2
    assert ROUTINE_DEFS[RID_FAN_SELF_TEST].needs_battery is False
    assert ROUTINE_DEFS[RID_FAN_LEARN].needs_battery is True
    assert ROUTINE_DEFS[RID_CALIBRATION].needs_door_closed is True


def test_services_sessions_options() -> None:
    assert sorted(SID_NAMES) == [
        0x10, 0x11, 0x22, 0x27, 0x2F, 0x31, 0x3E,
    ]
    assert sorted(SESSION_NAMES) == [1, 2, 3]
    assert IO_OPTIONS == (0x00, 0x01, 0x02, 0x03)
    assert TESTER_SRC == 0x0E0
    assert ECU_DST == 0x7E0
    assert S3_TIMEOUT_MS == 600
    assert BATTERY_MIN_MV == 11500
    assert BATTERY_NOMINAL_MV == 12600
    assert BATTERY_LOW_MV == 10800


def test_fault_codes_table() -> None:
    assert len(FAULT_CODES) == 16
    assert fault_code_hex("io_control_without_security") == "EA11"
    assert fault_code_hex("routine_start_without_security") == "EA12"
    assert fault_code_hex("security_level_underflow") == "EA13"
    assert fault_code_hex("io_control_at_speed") == "EA21"
    assert fault_code_hex("io_control_in_default_session") == "EA22"
    assert fault_code_hex("battery_low_interlock_ignored") == "EA31"
    assert fault_code_hex("door_open_interlock_ignored") == "EA32"
    assert fault_code_hex("return_control_omitted_on_session_change") == (
        "EA41"
    )
    assert fault_code_hex("s3_timeout_control_stuck") == "EA42"
    assert fault_code_hex("routine_duplicate_start_allowed") == "EA51"
    assert fault_code_hex("routine_stop_without_start_allowed") == "EA52"
    assert fault_code_hex("routine_results_without_start_allowed") == (
        "EA53"
    )
    assert fault_code_hex("routine_result_before_complete") == "EA61"
    assert fault_code_hex("invalid_length_accepted") == "EA71"
    assert fault_code_hex("subfunction_nrc_error") == "EA81"
    assert fault_code_hex(UNCLASSIFIED_REASON) == "EAFF"


def test_fault_domains_cover_all_domains() -> None:
    assert len(DOMAIN_ORDER) == 8
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert FAULT_DOMAINS["subfunction_nrc_error"] == "NRC"
    assert FAULT_DOMAINS["invalid_length_accepted"] == "LENGTH"
    assert FAULT_DOMAINS["routine_result_before_complete"] == "TIMING"
    assert FAULT_DOMAINS["s3_timeout_control_stuck"] == "RELEASE"


def test_fault_labels_nonempty() -> None:
    assert set(FAULT_LABELS) == set(FAULT_CODES)
    assert all(FAULT_LABELS[k] for k in FAULT_LABELS)


def test_fault_switches_used_by_scenarios() -> None:
    used: set[str] = set()
    for spec in M.SCENARIOS:
        assert len(spec.switches) == 1
        used.update(spec.switches)
    assert used == set(FAULT_SWITCHES)
    assert len(FAULT_SWITCHES) == 16


def test_env_label() -> None:
    assert ENV_NOMINAL.label() == "speed=0km/h, bat=12600mV, closed"
    moving = Env(speed_kph=SPEED_MOVING_KPH)
    assert "speed=30km/h" in moving.label()
    assert "open" in Env(door_open=True).label()


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def test_request_encoders() -> None:
    assert req_session(3) == b"\x10\x03"
    assert req_reset() == b"\x11\x01"
    assert req_tester_present() == b"\x3e\x00"
    assert req_read(DID_IO_STATUS) == b"\x22\xf1\xf0"
    assert req_seed(SEC_LEVEL_1) == b"\x27\x01"
    assert req_seed(SEC_LEVEL_2) == b"\x27\x03"
    assert req_key(SEC_LEVEL_1, 0x11223344) == b"\x27\x02\x11\x22\x33\x44"
    assert req_key(SEC_LEVEL_2, 0x01020304) == b"\x27\x04\x01\x02\x03\x04"
    assert req_io_control(DID_FAN, IO_SHORT_TERM, 0x80) == (
        b"\x2f\xf1\xa0\x03\x80"
    )
    assert req_io_control(DID_FAN, IO_FREEZE) == b"\x2f\xf1\xa0\x02"
    assert req_io_control(DID_FAN, IO_RETURN_TO_ECU) == b"\x2f\xf1\xa0\x00"
    assert req_io_control(DID_THROTTLE, IO_SHORT_TERM, None) == (
        b"\x2f\xf1\xb0\x03\x00"
    )
    assert req_routine(ROUTINE_START, RID_FAN_LEARN) == b"\x31\x01\x02\x03"
    assert req_routine(
        ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST
    ) == b"\x31\x03\x02\x01"
    assert req_routine(ROUTINE_STOP, RID_CALIBRATION, b"\xaa") == (
        b"\x31\x02\x03\x01\xaa"
    )


def test_uds_request_sid_and_tuple() -> None:
    req = _req(req_read(DID_VIN))
    assert req.sid == 0x22
    assert req.src == TESTER_SRC
    assert req.dst == ECU_DST
    assert req.as_tuple() == (TESTER_SRC, ECU_DST, "22F190")
    assert _req(b"").sid == 0


# ── 가상 ECU — 기본 · 세션 · 보안 ────────────────────────────────────────────


def test_ecu_initial_state() -> None:
    ecu = _fresh()
    assert ecu.session == SESSION_DEFAULT
    assert ecu.unlocked_level == 0
    assert ecu.status_bytes() == bytes([0, 0x40, 0, 0x20])
    assert ecu.active_override() is False
    assert not any(
        ecu.routine_state[r] != ROUTINE_IDLE for r in ROUTINE_ORDER
    )


def test_ecu_session_control() -> None:
    ecu = _fresh()
    dec = _go(ecu, req_session(SESSION_EXTENDED), 0)
    assert dec.response == b"\x50\x03"
    assert ecu.session == SESSION_EXTENDED
    assert _go(ecu, req_session(9), 20).response == b"\x7f\x10\x12"
    assert _go(ecu, b"\x10", 40).response == b"\x7f\x10\x13"
    assert _go(ecu, req_session(SESSION_DEFAULT), 60).response == b"\x50\x01"
    assert ecu.session == SESSION_DEFAULT


def test_ecu_security_seed_and_key() -> None:
    ecu = _fresh()
    _go(ecu, req_session(SESSION_EXTENDED), 0)
    dec = _go(ecu, req_seed(SEC_LEVEL_1), 20)
    seed = seed_for(BASE_SEED, 0)
    assert dec.response == bytes([0x67, 0x01]) + seed.to_bytes(4, "big")
    # 잘못된 키 → 0x35, 시드 무효화 뒤 다시 요청해야 한다.
    bad = _go(ecu, req_key(SEC_LEVEL_1, seed ^ 0x1234), 40)
    assert bad.response == bytes([0x7F, 0x27, NRC_INVALID_KEY])
    assert ecu.unlocked_level == 0
    again = _go(ecu, req_key(SEC_LEVEL_1, derive_key(seed)), 60)
    assert again.response == bytes([0x7F, 0x27, NRC_REQUEST_SEQUENCE_ERROR])
    _go(ecu, req_seed(SEC_LEVEL_1), 80)
    ok = _go(ecu, req_key(SEC_LEVEL_1, derive_key(seed)), 100)
    assert ok.response == b"\x67\x02"
    assert ecu.unlocked_level == 1


def test_ecu_security_level2_and_already_unlocked() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    assert _go(ecu, req_seed(SEC_LEVEL_1), 80).response == (
        b"\x67\x01\x00\x00\x00\x00"
    )
    dec = _go(ecu, req_seed(SEC_LEVEL_2), 100)
    seed2 = seed_for(BASE_SEED, 1)
    assert dec.response == bytes([0x67, 0x03]) + seed2.to_bytes(4, "big")
    _go(ecu, req_key(SEC_LEVEL_2, derive_key(seed2)), 120)
    assert ecu.unlocked_level == 2


def test_ecu_security_errors() -> None:
    ecu = _fresh()
    # default 세션에서는 0x27 불가.
    assert _go(ecu, req_seed(SEC_LEVEL_1), 0).response == bytes(
        [0x7F, 0x27, NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION]
    )
    _go(ecu, req_session(SESSION_EXTENDED), 20)
    assert _go(ecu, b"\x27\x09", 40).response == bytes(
        [0x7F, 0x27, NRC_SUBFUNCTION_NOT_SUPPORTED]
    )
    assert _go(ecu, b"\x27\x02\x00\x11\x22\x33", 60).response == bytes(
        [0x7F, 0x27, NRC_REQUEST_SEQUENCE_ERROR]
    )
    assert _go(ecu, b"\x27\x01\x00", 80).response == bytes(
        [0x7F, 0x27, NRC_INCORRECT_LENGTH]
    )
    assert _go(ecu, b"\x27\x02\x00\x00", 100).response == bytes(
        [0x7F, 0x27, NRC_INCORRECT_LENGTH]
    )


def test_ecu_session_change_locks_security() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    assert ecu.unlocked_level == 1
    _go(ecu, req_session(SESSION_DEFAULT), 80)
    assert ecu.unlocked_level == 0


# ── 가상 ECU — 0x2F 제어 ─────────────────────────────────────────────────────


def test_ecu_io_short_term_freeze_reset_return() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    dec = _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    assert dec.response == bytes.fromhex("6FF1A00380")
    assert ecu.io_mode[DID_FAN] == IO_MODE_SHORT_TERM
    assert ecu.io_output[DID_FAN] == 0x80
    assert ecu.status_bytes() == bytes.fromhex("03800020")
    dec = _go(ecu, req_io_control(DID_FAN, IO_FREEZE), 100)
    assert dec.response == bytes.fromhex("6FF1A00280")
    assert ecu.io_mode[DID_FAN] == IO_MODE_FREEZE
    dec = _go(ecu, req_io_control(DID_FAN, IO_RESET_TO_DEFAULT), 120)
    assert dec.response == bytes.fromhex("6FF1A00140")
    assert ecu.io_mode[DID_FAN] == IO_MODE_ECU
    assert ecu.io_output[DID_FAN] == 0x40
    _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x55), 140)
    dec = _go(ecu, req_io_control(DID_FAN, IO_RETURN_TO_ECU), 160)
    assert dec.response == bytes.fromhex("6FF1A00040")
    assert ecu.io_output[DID_FAN] == 0x40


def test_ecu_io_security_level_matrix() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    # 0xF1A0(level 1)은 통과, 0xF1B0(level 2)는 거부.
    assert _go(
        ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80
    ).positive
    dec = _go(ecu, req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), 100)
    assert dec.response == bytes([0x7F, 0x2F, NRC_SECURITY_ACCESS_DENIED])
    assert dec.rule == "security_access_denied"
    # level 2 해제 뒤에는 통과.
    _go(ecu, req_seed(SEC_LEVEL_2), 120)
    _go(ecu, req_key(SEC_LEVEL_2, _key(2)), 140)
    ok = _go(ecu, req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), 160)
    assert ok.response == bytes.fromhex("6FF1B00399")


def test_ecu_io_preconditions() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    req = req_io_control(DID_FAN, IO_SHORT_TERM, 0x80)
    moving = Env(speed_kph=SPEED_MOVING_KPH)
    dec = _go(ecu, req, 80, moving)
    assert dec.response == bytes([0x7F, 0x2F, NRC_CONDITIONS_NOT_CORRECT])
    assert dec.rule == "precondition_speed"
    low = Env(battery_mv=BATTERY_LOW_MV)
    dec = _go(ecu, req, 100, low)
    assert dec.response == bytes([0x7F, 0x2F, NRC_CONDITIONS_NOT_CORRECT])
    assert dec.rule == "precondition_battery"
    door = Env(door_open=True)
    dec = _go(ecu, req, 120, door)
    assert dec.response == bytes([0x7F, 0x2F, NRC_CONDITIONS_NOT_CORRECT])
    assert dec.rule == "precondition_door"
    # 해제 옵션(returnControlToECU)은 선행 조건 없이 통과한다.
    ok = _go(ecu, req_io_control(DID_FAN, IO_RETURN_TO_ECU), 140, moving)
    assert ok.response == bytes.fromhex("6FF1A00040")


def test_ecu_io_session_length_range_option() -> None:
    ecu = _fresh()
    # default 세션 → 0x7F.
    dec = _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 0)
    assert dec.response == bytes(
        [0x7F, 0x2F, NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION]
    )
    assert dec.rule == "session_not_supported"
    _unlock(ecu, 1, 20)
    # 길이 오류 — 짧은 기록 · 남는 바이트.
    dec = _go(ecu, b"\x2f\xf1\xa0\x03", 100)
    assert dec.response == bytes([0x7F, 0x2F, NRC_INCORRECT_LENGTH])
    assert dec.rule == "invalid_length"
    dec = _go(ecu, b"\x2f\xf1\xa0\x00\x00", 120)
    assert dec.response == bytes([0x7F, 0x2F, NRC_INCORRECT_LENGTH])
    # 범위 밖 DID · 지원하지 않는 옵션.
    dec = _go(ecu, req_io_control(0xF1FF, IO_SHORT_TERM, 0x80), 140)
    assert dec.response == bytes([0x7F, 0x2F, NRC_REQUEST_OUT_OF_RANGE])
    dec = _go(ecu, req_io_control(DID_FAN, 0x04), 160)
    assert dec.response == bytes(
        [0x7F, 0x2F, NRC_SUBFUNCTION_NOT_SUPPORTED]
    )
    assert dec.rule == "subfunction_not_supported"


def test_ecu_io_unknown_service_and_empty() -> None:
    ecu = _fresh()
    assert _go(ecu, b"", 0).response == bytes(
        [0x7F, 0x00, NRC_SERVICE_NOT_SUPPORTED]
    )
    assert _go(ecu, b"\x99\x00", 20).response == bytes(
        [0x7F, 0x99, NRC_SERVICE_NOT_SUPPORTED]
    )


# ── 가상 ECU — 결함 스위치(0x2F·보안·인터록) ────────────────────────────────


def test_fault_io_security_skip() -> None:
    ecu = _fresh(frozenset({"io_security_skip"}))
    _go(ecu, req_session(SESSION_EXTENDED), 0)
    dec = _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 20)
    assert dec.response == bytes.fromhex("6FF1A00380")
    assert ecu.io_mode[DID_FAN] == IO_MODE_SHORT_TERM


def test_fault_routine_security_skip() -> None:
    ecu = _fresh(frozenset({"routine_security_skip"}))
    _go(ecu, req_session(SESSION_EXTENDED), 0)
    dec = _go(ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 20)
    assert dec.response == bytes.fromhex("7101020100")
    assert ecu.routine_state[RID_FAN_SELF_TEST] == "running"


def test_fault_security_level_underflow() -> None:
    ecu = _fresh(frozenset({"security_level_underflow"}))
    _unlock(ecu, 1, 0)
    dec = _go(ecu, req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), 80)
    assert dec.response == bytes.fromhex("6FF1B00399")
    # level 0 은 여전히 거부(level 1 대상)·level 2 대상 아님.
    ecu2 = _fresh(frozenset({"security_level_underflow"}))
    _go(ecu2, req_session(SESSION_EXTENDED), 0)
    denied = _go(ecu2, req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), 20)
    assert denied.response == bytes(
        [0x7F, 0x2F, NRC_SECURITY_ACCESS_DENIED]
    )


def test_fault_precond_current_checks() -> None:
    cases = [
        ("precond_speed_skip", Env(speed_kph=SPEED_MOVING_KPH)),
        ("battery_interlock_skip", Env(battery_mv=BATTERY_LOW_MV)),
        ("door_interlock_skip", Env(door_open=True)),
    ]
    for switch, env in cases:
        ecu = _fresh(frozenset({switch}))
        _unlock(ecu, 1, 0)
        dec = _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80, env)
        assert dec.response == bytes.fromhex("6FF1A00380")


def test_fault_session_check_skip_default() -> None:
    ecu = _fresh(frozenset({"session_check_skip"}))
    # default 세션에서 세션 검사를 건너뛰어 보안 거부(0x33)까지 간다.
    dec = _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 0)
    assert dec.response == bytes([0x7F, 0x2F, NRC_SECURITY_ACCESS_DENIED])
    dec = _go(ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 20)
    assert dec.response == bytes([0x7F, 0x31, NRC_SECURITY_ACCESS_DENIED])


def test_fault_io_length_skip() -> None:
    ecu = _fresh(frozenset({"io_length_skip"}))
    _unlock(ecu, 1, 0)
    dec = _go(ecu, b"\x2f\xf1\xa0\x03", 80)
    assert dec.response == bytes.fromhex("6FF1A00300")
    dec = _go(ecu, b"\x2f\xf1\xa0\x00\x00", 100)
    assert dec.response == bytes.fromhex("6FF1A00040")


def test_fault_nrc_swap() -> None:
    ecu = _fresh(frozenset({"nrc_swap"}))
    _unlock(ecu, 1, 0)
    dec = _go(ecu, req_routine(0x04, RID_FAN_SELF_TEST), 80)
    assert dec.response == bytes([0x7F, 0x31, NRC_SERVICE_NOT_SUPPORTED])
    dec = _go(ecu, req_io_control(DID_FAN, 0x04), 100)
    assert dec.response == bytes([0x7F, 0x2F, NRC_SERVICE_NOT_SUPPORTED])
    # 다른 NRC(0x33)는 그대로다.
    dec = _go(ecu, req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), 120)
    assert dec.response == bytes([0x7F, 0x2F, NRC_SECURITY_ACCESS_DENIED])


# ── 안전 해제 — 세션 복귀 · S3 타임아웃 · 리셋 ───────────────────────────────


def test_session_change_releases_freeze() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    _go(ecu, req_io_control(DID_FAN, IO_FREEZE), 80)
    assert ecu.io_mode[DID_FAN] == IO_MODE_FREEZE
    _go(ecu, req_session(SESSION_DEFAULT), 100)
    assert ecu.io_mode[DID_FAN] == IO_MODE_ECU
    assert ecu.io_output[DID_FAN] == 0x40
    assert ecu.last_release == "session_change"


def test_fault_session_release_skip() -> None:
    ecu = _fresh(frozenset({"session_release_skip"}))
    _unlock(ecu, 1, 0)
    _go(ecu, req_io_control(DID_FAN, IO_FREEZE), 80)
    dec = _go(ecu, req_session(SESSION_DEFAULT), 100)
    assert dec.response == b"\x50\x01"
    assert ecu.io_mode[DID_FAN] == IO_MODE_FREEZE
    # 다음 세션 전이(재진입)는 해제한다.
    _go(ecu, req_session(SESSION_EXTENDED), 120)
    assert ecu.io_mode[DID_FAN] == IO_MODE_ECU


def test_s3_timeout_release_and_fault() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    dec = _go(ecu, req_read(DID_IO_STATUS), 80 + S3_TIMEOUT_MS)
    assert ecu.session == SESSION_DEFAULT
    assert ecu.s3_timeouts == 1
    assert ecu.io_mode[DID_FAN] == IO_MODE_ECU
    assert dec.response == bytes.fromhex("62F1F000400020")
    assert ecu.last_release == "s3_timeout"

    ecu2 = _fresh(frozenset({"s3_release_skip"}))
    _unlock(ecu2, 1, 0)
    _go(ecu2, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    dec2 = _go(ecu2, req_read(DID_IO_STATUS), 80 + S3_TIMEOUT_MS)
    assert ecu2.session == SESSION_DEFAULT
    assert ecu2.io_mode[DID_FAN] == IO_MODE_SHORT_TERM
    assert dec2.response == bytes.fromhex("62F1F003800020")


def test_s3_timeout_not_before_boundary() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    _go(ecu, req_read(DID_IO_STATUS), 80 + S3_TIMEOUT_MS - 1)
    assert ecu.session == SESSION_EXTENDED
    assert ecu.s3_timeouts == 0
    # 요청이 활동 시각을 갱신해 다시 600 ms 뒤에야 타임아웃.
    _go(ecu, req_read(DID_IO_STATUS), 80 + S3_TIMEOUT_MS + 500)
    assert ecu.session == SESSION_EXTENDED
    last = 80 + S3_TIMEOUT_MS + 500
    _go(ecu, req_read(DID_IO_STATUS), last + S3_TIMEOUT_MS - 1)
    assert ecu.session == SESSION_EXTENDED
    _go(ecu, req_read(DID_IO_STATUS), last + 2 * S3_TIMEOUT_MS - 1)
    assert ecu.session == SESSION_DEFAULT
    assert ecu.s3_timeouts == 1


def test_ecu_reset_releases_everything() -> None:
    ecu = _fresh()
    _unlock(ecu, 2, 0)
    _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    _go(ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 100)
    dec = _go(ecu, req_reset(), 120)
    assert dec.response == b"\x51\x01"
    assert ecu.session == SESSION_DEFAULT
    assert ecu.unlocked_level == 0
    assert ecu.io_mode[DID_FAN] == IO_MODE_ECU
    assert ecu.routine_state[RID_FAN_SELF_TEST] == ROUTINE_IDLE
    assert _go(ecu, b"\x11\x09", 140).response == bytes(
        [0x7F, 0x11, NRC_SUBFUNCTION_NOT_SUPPORTED]
    )
    assert _go(ecu, b"\x11", 160).response == bytes(
        [0x7F, 0x11, NRC_INCORRECT_LENGTH]
    )


# ── 가상 ECU — 0x31 루틴 상태 기계 ──────────────────────────────────────────


def test_routine_lifecycle() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    start = _go(ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 80)
    assert start.response == bytes.fromhex("7101020300")
    assert ecu.routine_state[RID_FAN_LEARN] == "running"
    # 실행 중 중복 start → 0x22.
    dup = _go(ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 160)
    assert dup.response == bytes([0x7F, 0x31, NRC_CONDITIONS_NOT_CORRECT])
    assert dup.rule == "routine_already_running"
    # 완료 전 결과 요청 → 0x22.
    early = _go(ecu, req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN), 240)
    assert early.response == bytes(
        [0x7F, 0x31, NRC_CONDITIONS_NOT_CORRECT]
    )
    assert early.rule == "routine_not_complete"
    # 480 ms 뒤 결과 → 71 03 + 결과 2바이트.
    done = _go(
        ecu, req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN), 560
    )
    result = routine_result_bytes(BASE_SEED, RID_FAN_LEARN)
    assert done.response == b"\x71\x03\x02\x03" + result
    assert ecu.routine_state[RID_FAN_LEARN] == "done"
    # 완료 뒤 stop → 0x24(실행 중 아님).
    stop = _go(ecu, req_routine(ROUTINE_STOP, RID_FAN_LEARN), 580)
    assert stop.response == bytes([0x7F, 0x31, NRC_REQUEST_SEQUENCE_ERROR])
    assert stop.rule == "routine_not_running"


def test_routine_stop_while_running() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    _go(ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 80)
    dec = _go(ecu, req_routine(ROUTINE_STOP, RID_FAN_LEARN), 120)
    assert dec.response == bytes.fromhex("7102020300")
    assert ecu.routine_state[RID_FAN_LEARN] == ROUTINE_IDLE
    idle = _go(
        ecu, req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN), 140
    )
    assert idle.response == bytes([0x7F, 0x31, NRC_REQUEST_SEQUENCE_ERROR])
    assert idle.rule == "routine_not_started"


def test_routine_security_and_range() -> None:
    ecu = _fresh()
    _go(ecu, req_session(SESSION_EXTENDED), 0)
    dec = _go(ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 20)
    assert dec.response == bytes([0x7F, 0x31, NRC_SECURITY_ACCESS_DENIED])
    _go(ecu, req_seed(SEC_LEVEL_1), 40)
    _go(ecu, req_key(SEC_LEVEL_1, _key(1)), 60)
    # level 2 루틴은 거부.
    dec = _go(ecu, req_routine(ROUTINE_START, RID_CALIBRATION), 80)
    assert dec.response == bytes([0x7F, 0x31, NRC_SECURITY_ACCESS_DENIED])
    dec = _go(ecu, req_routine(ROUTINE_START, 0x0999), 100)
    assert dec.response == bytes([0x7F, 0x31, NRC_REQUEST_OUT_OF_RANGE])
    dec = _go(ecu, req_routine(0x09, RID_FAN_SELF_TEST), 120)
    assert dec.response == bytes(
        [0x7F, 0x31, NRC_SUBFUNCTION_NOT_SUPPORTED]
    )
    dec = _go(ecu, b"\x31\x01\x02", 140)
    assert dec.response == bytes([0x7F, 0x31, NRC_INCORRECT_LENGTH])


def test_routine_preconditions() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    # fan_learn 은 배터리 인터록이 필요하다.
    dec = _go(
        ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 80,
        Env(battery_mv=BATTERY_LOW_MV),
    )
    assert dec.rule == "precondition_battery"
    # fan_self_test 는 배터리 조건이 없다.
    ok = _go(
        ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 100,
        Env(battery_mv=BATTERY_LOW_MV),
    )
    assert ok.positive
    # 속도 > 0 이면 거부.
    dec = _go(
        ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 120,
        Env(speed_kph=SPEED_MOVING_KPH),
    )
    assert dec.rule == "precondition_speed"
    # calibration 은 level 2 + 도어 닫힘.
    ecu2 = _fresh()
    _unlock(ecu2, 2, 0)
    dec = _go(
        ecu2, req_routine(ROUTINE_START, RID_CALIBRATION), 80,
        Env(door_open=True),
    )
    assert dec.rule == "precondition_door"
    ok = _go(
        ecu2, req_routine(ROUTINE_START, RID_CALIBRATION), 100, ENV_NOMINAL
    )
    assert ok.positive


def test_routine_fault_switches() -> None:
    # 중복 start 수락 — 상태는 그대로.
    ecu = _fresh(frozenset({"routine_dup_start_skip"}))
    _unlock(ecu, 1, 0)
    _go(ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 80)
    dec = _go(ecu, req_routine(ROUTINE_START, RID_FAN_LEARN), 160)
    assert dec.response == bytes.fromhex("7101020300")
    assert ecu.routine_start_t[RID_FAN_LEARN] == 80
    # start 없이 stop / results 수락.
    ecu2 = _fresh(
        frozenset({"routine_stop_idle_skip", "routine_results_idle_skip"})
    )
    _unlock(ecu2, 1, 0)
    dec = _go(ecu2, req_routine(ROUTINE_STOP, RID_FAN_LEARN), 80)
    assert dec.response == bytes.fromhex("7102020300")
    dec = _go(ecu2, req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN), 100)
    assert dec.response == bytes.fromhex("710302030000")
    # 완료 전 결과 반환.
    ecu3 = _fresh(frozenset({"routine_result_early"}))
    _unlock(ecu3, 1, 0)
    _go(ecu3, req_routine(ROUTINE_START, RID_FAN_LEARN), 80)
    dec = _go(ecu3, req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN), 160)
    assert dec.response == (
        b"\x71\x03\x02\x03" + routine_result_bytes(BASE_SEED, RID_FAN_LEARN)
    )


def test_ecu_audit_counters_and_drop() -> None:
    ecu = _fresh()
    _unlock(ecu, 1, 0)
    _go(ecu, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    _go(ecu, req_routine(ROUTINE_START, RID_FAN_SELF_TEST), 100)
    _go(ecu, req_session(SESSION_DEFAULT), 120)
    assert ecu.audit_expected == 3
    assert ecu.audit_logged == 3
    dropped = _fresh(frozenset({"audit_drop"}))
    _unlock(dropped, 1, 0)
    _go(dropped, req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), 80)
    assert dropped.audit_expected == 1
    assert dropped.audit_logged == 0


def test_ecu_state_key_and_read() -> None:
    ecu = _fresh()
    before = ecu.state_key()
    _unlock(ecu, 1, 0)
    assert ecu.state_key() != before
    dec = _go(ecu, req_read(DID_VIN), 80)
    assert dec.response[:3] == b"\x62\xf1\x90"
    assert len(dec.response) == 5
    assert _go(ecu, req_read(0xF1FF), 100).response == bytes(
        [0x7F, 0x22, NRC_REQUEST_OUT_OF_RANGE]
    )
    assert _go(ecu, b"\x22\xf1", 120).response == bytes(
        [0x7F, 0x22, NRC_INCORRECT_LENGTH]
    )
    assert _go(ecu, b"\x3e\x01", 140).response == bytes(
        [0x7F, 0x3E, NRC_SUBFUNCTION_NOT_SUPPORTED]
    )
    assert _go(ecu, b"\x3e", 160).response == bytes(
        [0x7F, 0x3E, NRC_INCORRECT_LENGTH]
    )


# ── 불일치 분류 ──────────────────────────────────────────────────────────────


def _classify(**kw: Any) -> str:
    base: dict[str, Any] = {
        "sid": SID_IO_CONTROL,
        "did": DID_FAN,
        "ref_rule": "accepted",
        "ref_response": b"\x6f\xf1\xa0\x03\x80",
        "act_response": b"\x6f\xf1\xa0\x03\x80",
        "unlocked_level": 0,
        "last_release": "",
    }
    base.update(kw)
    return classify_mismatch(**base)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {
                "ref_rule": "security_access_denied",
                "ref_response": b"\x7f\x2f\x33",
                "act_response": b"\x6f\xf1\xa0\x03\x80",
                "unlocked_level": 0,
            },
            "io_control_without_security",
        ),
        (
            {
                "sid": SID_ROUTINE_CONTROL,
                "ref_rule": "security_access_denied",
                "ref_response": b"\x7f\x31\x33",
                "act_response": b"\x71\x01\x02\x01\x00",
                "unlocked_level": 0,
            },
            "routine_start_without_security",
        ),
        (
            {
                "did": DID_THROTTLE,
                "ref_rule": "security_access_denied",
                "ref_response": b"\x7f\x2f\x33",
                "act_response": b"\x6f\xf1\xb0\x03\x99",
                "unlocked_level": 1,
            },
            "security_level_underflow",
        ),
        (
            {
                "ref_rule": "precondition_speed",
                "ref_response": b"\x7f\x2f\x22",
                "act_response": b"\x6f\xf1\xa0\x03\x80",
            },
            "io_control_at_speed",
        ),
        (
            {
                "ref_rule": "session_not_supported",
                "ref_response": b"\x7f\x2f\x7f",
                "act_response": b"\x7f\x2f\x33",
            },
            "io_control_in_default_session",
        ),
        (
            {
                "ref_rule": "precondition_battery",
                "ref_response": b"\x7f\x2f\x22",
                "act_response": b"\x6f\xf1\xa0\x03\x80",
            },
            "battery_low_interlock_ignored",
        ),
        (
            {
                "ref_rule": "precondition_door",
                "ref_response": b"\x7f\x2f\x22",
                "act_response": b"\x6f\xf1\xa0\x03\x80",
            },
            "door_open_interlock_ignored",
        ),
    ],
)
def test_classify_security_precondition(
    kwargs: dict[str, Any], expected: str
) -> None:
    assert _classify(**kwargs) == expected


@pytest.mark.parametrize(
    ("ref_rule", "expected"),
    [
        ("routine_already_running", "routine_duplicate_start_allowed"),
        ("routine_not_running", "routine_stop_without_start_allowed"),
        ("routine_not_started", "routine_results_without_start_allowed"),
        ("routine_not_complete", "routine_result_before_complete"),
        ("invalid_length", "invalid_length_accepted"),
    ],
)
def test_classify_state_timing_length(ref_rule: str, expected: str) -> None:
    assert _classify(
        sid=SID_ROUTINE_CONTROL,
        ref_rule=ref_rule,
        ref_response=b"\x7f\x31\x22",
        act_response=b"\x71\x01",
    ) == expected


def test_classify_nrc_swap() -> None:
    got = _classify(
        sid=SID_ROUTINE_CONTROL,
        ref_rule="subfunction_not_supported",
        ref_response=b"\x7f\x31\x12",
        act_response=b"\x7f\x31\x11",
    )
    assert got == "subfunction_nrc_error"
    # 같은 NRC 라면 불일치가 아니다 → 미분류가 아니라 일반 규칙으로.
    same = _classify(
        sid=SID_ROUTINE_CONTROL,
        ref_rule="subfunction_not_supported",
        ref_response=b"\x7f\x31\x12",
        act_response=b"\x7f\x31\x12",
    )
    assert same == UNCLASSIFIED_REASON


def test_classify_release_status() -> None:
    base = {
        "sid": 0x22,
        "did": DID_IO_STATUS,
        "ref_rule": "accepted",
        "ref_response": bytes.fromhex("62F1F000400020"),
        "act_response": bytes.fromhex("62F1F002400020"),
    }
    assert _classify(**base, last_release="session_change") == (
        "return_control_omitted_on_session_change"
    )
    assert _classify(**base, last_release="s3_timeout") == (
        "s3_timeout_control_stuck"
    )
    assert _classify(**base) == (
        "return_control_omitted_on_session_change"
    )
    # 다른 DID 의 응답 차이는 미분류.
    assert _classify(
        sid=0x22,
        did=DID_VIN,
        ref_rule="accepted",
        ref_response=bytes.fromhex("62F1903008"),
        act_response=bytes.fromhex("62F1903009"),
    ) == UNCLASSIFIED_REASON


def test_classify_unclassified_fallback() -> None:
    assert _classify(
        ref_rule="request_out_of_range",
        ref_response=b"\x7f\x2f\x31",
        act_response=b"\x6f\xf1\xa0\x03\x80",
    ) == UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


def test_monitor_flag_and_clear() -> None:
    mon = ControlMonitor()
    mon.checkpoint(100, {"SECURITY"}, True, "io_control_without_security",
                   False)
    assert mon.fault_counts == {"io_control_without_security": 1}
    assert bool(mon.latched)
    mon.checkpoint(180, {"SECURITY"}, False, None, True)
    assert not mon.latched
    assert mon.latched_cleared_t == 180
    assert mon.active_cause is None


def test_monitor_cascade_uses_active_cause() -> None:
    mon = ControlMonitor()
    mon.checkpoint(100, {"SECURITY"}, True, "io_control_without_security",
                   False)
    mon.checkpoint(180, {"SECURITY"}, True, "nrc_mapping_error", False)
    assert list(mon.fault_counts) == ["io_control_without_security"]
    assert mon.fault_counts["io_control_without_security"] == 2


def test_monitor_unclassified_fallback() -> None:
    mon = ControlMonitor()
    mon.checkpoint(0, set(), True, None, False)
    assert mon.fault_times == {UNCLASSIFIED_REASON: 0}


def test_monitor_release_requires_converged() -> None:
    mon = ControlMonitor()
    mon.checkpoint(
        6880, {"RELEASE"}, True,
        "return_control_omitted_on_session_change", False,
    )
    # 상태가 아직 어긋난 채 RELEASE 가 평가돼도 래치는 유지된다.
    mon.checkpoint(6960, {"RELEASE"}, False, None, False)
    assert mon.latched
    mon.checkpoint(7200, {"RELEASE"}, False, None, True)
    assert not mon.latched
    assert mon.latched_cleared_t == 7200


def test_monitor_latched_cleared_only_when_all_clear() -> None:
    mon = ControlMonitor()
    mon.checkpoint(10, {"SECURITY", "NRC"}, True, "subfunction_nrc_error",
                   False)
    mon.checkpoint(20, {"NRC"}, False, None, True)
    assert not mon.latched
    mon.checkpoint(30, {"SECURITY"}, True, "io_control_without_security",
                   False)
    mon.checkpoint(40, {"SECURITY"}, True, "io_control_without_security",
                   False)
    assert mon.fault_counts["io_control_without_security"] == 2


# ── 스케줄 ───────────────────────────────────────────────────────────────────


def test_schedule_phases_count_and_contiguous() -> None:
    phases = list(M.BASE_PHASES)
    assert phases == list(M.ALL_PHASES)
    assert len(phases) == 11
    spans = [M.BASE_PHASES[p] for p in phases]
    assert spans[0][0] == 0
    for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
        assert end == start


def test_schedule_phase_spans() -> None:
    spans = M.BASE_PHASES
    assert spans["nominal"] == (0, 2960)
    assert spans["speed_precond"] == (2960, 3680)
    assert spans["access_matrix"] == (5120, 6320)
    assert spans["s3_timeout"] == (7440, 9260)
    assert spans["routine_state"] == (9260, 11900)
    assert spans["final_check"][1] == M.SIM_END_MS == 15420


def test_schedule_step_counts() -> None:
    steps = M._BASE_SCHEDULE.steps
    reqs = [s for s in steps if s.op == "req"]
    envs = [s for s in steps if s.op == "env"]
    assert len(reqs) == 159
    assert len(envs) == 17
    assert sum(1 for s in reqs if s.vector) == 49
    assert sum(1 for s in reqs if s.data[0] == SID_IO_CONTROL) == 39
    assert sum(1 for s in reqs if s.data[0] == SID_ROUTINE_CONTROL) == 26


def test_schedule_marks() -> None:
    m = M.MARKS
    assert m["speed_probe"] == 3280
    assert m["battery_probe"] == 4000
    assert m["door_probe"] == 4720
    assert m["access_default"] == 5200
    assert m["access_underflow"] == 5840
    assert m["release_default"] == 6800
    assert m["s3_read"] == 8700
    assert m["r_w2"] == 9660
    assert m["len_probe2"] == 12300
    assert m["nrc_probe2"] == 13020


def test_windows_within_timeline() -> None:
    names = [
        "WIN_SPEED", "WIN_BATTERY", "WIN_DOOR", "WIN_SESSION_DEFAULT",
        "WIN_IO_NOSEC", "WIN_ROUTINE_NOSEC", "WIN_UNDERFLOW",
        "WIN_SESSION_RELEASE", "WIN_S3", "WIN_DUP_START",
        "WIN_EARLY_RESULT", "WIN_STOP_IDLE", "WIN_RESULTS_IDLE",
        "WIN_LENGTH", "WIN_SUBFUNC", "WIN_WHOLE",
    ]
    for name in names:
        start, end = getattr(M, name)
        assert 0 <= start < end <= M.SIM_END_MS
    for spec in M.SCENARIOS:
        assert 0 <= spec.fault_start_ms < spec.fault_end_ms
        assert spec.fault_end_ms <= M.SIM_END_MS


def test_scenario_catalog_shape() -> None:
    assert len(M.SCENARIOS) == 16
    assert len(TARGET_KEYS) == 15
    assert LIMIT_KEYS == ["audit_log_drop_unobservable"]
    assert M.SCENARIO_ORDER == tuple(M.SCENARIO_BY_KEY)
    assert len(M.SCENARIO_ORDER) == 16
    assert all(len(s.expected_reasons) == 1 for s in M.SCENARIOS
               if not s.limitation)


def test_scenario_expected_domains_consistent() -> None:
    for spec in M.SCENARIOS:
        if spec.limitation:
            assert spec.expected_reasons == ()
            assert spec.expected_affected == ()
            continue
        reason = spec.expected_reasons[0]
        assert FAULT_DOMAINS[reason] == spec.expected_affected[0]
        assert spec.switches[0] in FAULT_SWITCHES
    domains = {s.expected_affected[0] for s in M.SCENARIOS
               if not s.limitation}
    assert domains == set(DOMAIN_ORDER)


def test_scenario_windows_match_constants() -> None:
    assert M.SCENARIO_BY_KEY["s3_timeout_control_stuck"].fault_start_ms == (
        M.WIN_S3[0]
    )
    assert M.SCENARIO_BY_KEY["io_control_at_speed"].fault_end_ms == 3360
    assert M.SCENARIO_BY_KEY["security_level_underflow"].fault_start_ms == (
        5760
    )
    assert M.SCENARIO_BY_KEY["audit_log_drop_unobservable"].fault_end_ms == (
        M.SIM_END_MS
    )


def test_each_phase_resets_env_to_nominal() -> None:
    first_env: dict[str, Env] = {}
    for step in M._BASE_SCHEDULE.steps:
        if step.op == "env" and step.phase not in first_env:
            first_env[step.phase] = step.env
    assert sorted(first_env) == sorted(M.ALL_PHASES)
    assert all(env == ENV_NOMINAL for env in first_env.values())


def test_s3_gap_exceeds_timeout() -> None:
    tp = M._BASE_SCHEDULE.marks["s3_idle_start"] - M.REQ_GAP_MS
    read_t = M.MARKS["s3_read"]
    assert read_t - tp >= M.S3_TIMEOUT_MS + 100
    # 다른 구간의 요청 간격은 S3 타임아웃보다 짧아야 한다.
    times = [(s.t, s.phase) for s in M._BASE_SCHEDULE.steps
             if s.op == "req" and s.phase != "s3_timeout"]
    same_phase = [
        (b[0] - a[0], a[1])
        for a, b in zip(times, times[1:], strict=False)
        if a[1] == b[1]
    ]
    assert max(gap for gap, _ in same_phase) < M.S3_TIMEOUT_MS


# ── 통계 도우미 ──────────────────────────────────────────────────────────────


def test_wilson_helpers() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 3200) == (0.0, 0.1199)
    assert M.wilson_interval_pct(3000, 3000) == (99.8721, 100.0)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 200) == 1.8845


def test_median_and_stats() -> None:
    assert M.median([3, 1, 2]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5
    assert M.median([]) == 0.0
    assert M._stats([]) is None
    assert M._stats([1, None, 3]) == {
        "median": 2.0, "min": 1.0, "max": 3.0,
    }


def test_trial_and_normal_seeds_deterministic() -> None:
    a = M._trial_seed(BASE_SEED, 0, 0)
    assert a == M._trial_seed(BASE_SEED, 0, 0)
    assert a != M._trial_seed(BASE_SEED, 0, 1)
    assert a != M._trial_seed(BASE_SEED, 1, 0)
    n = M._normal_seed(BASE_SEED, 0, 0)
    assert n == M._normal_seed(BASE_SEED, 0, 0)
    assert n != M._normal_seed(BASE_SEED, 1, 0)
    assert n != a


def test_replay_seed_matches_first_stream() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 14520471745613409841
    vec = M.build_vectors()
    assert vec["replay"]["seed"] == M._trial_seed(BASE_SEED, 0, 0)
    assert vec["replay"]["equal"] is True
    assert vec["replay"]["scenario"] == M.SCENARIO_ORDER[0]


# ── 시뮬레이션 1회 ───────────────────────────────────────────────────────────


def test_simulate_first_scenario() -> None:
    spec = M.SCENARIOS[0]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert raw["detected"] is True
    assert raw["seen_reasons"] == ["io_control_without_security"]
    assert raw["affected_domains"] == ["SECURITY"]
    assert raw["first_event_time_ms"] == 5360
    assert raw["first_detection_latency_ms"] == 240
    assert raw["recovery_time_ms"] == 5660
    assert raw["event_count"] == 1
    assert raw["exchanges"] == 159
    assert raw["io_requests"] == 39
    assert raw["routine_requests"] == 26
    assert raw["state_converged_end"] is True
    assert raw["audit_gap"] == 0
    assert raw["audit_expected"] == 36
    assert raw["s3_timeouts"] == 1
    assert raw["isolated"] is True


def test_simulate_trace_first_events() -> None:
    spec = M.SCENARIOS[0]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    trace = raw["trace"]
    assert trace[0] == {"t": 0, "kind": "phase", "detail": "nominal"}
    faults = [ev for ev in trace if ev["kind"] == "fault"]
    assert faults == [
        {"t": 5360, "kind": "fault", "detail": "io_control_without_security"}
    ]
    reqs = [ev for ev in trace if ev["kind"] == "req"]
    assert any(
        ev["t"] == 5360
        and ev["detail"] == "ac:io_no_security_denied -> 7F2F33 "
        "[NEG:security_access_denied]"
        for ev in reqs
    )
    envs = [ev for ev in trace if ev["kind"] == "env"]
    assert envs[0]["t"] == 0


def test_simulate_control_clean_all() -> None:
    for idx, spec in enumerate(M.SCENARIOS):
        seed = M._trial_seed(BASE_SEED, idx, 0)
        ctrl = M.run_control(spec, seed, 0)
        assert ctrl["false_alarm"] is False
        assert ctrl["seen_reasons"] == []


def test_simulate_all_targets_one_trial() -> None:
    for idx, key in enumerate(TARGET_KEYS):
        spec = M.SCENARIO_BY_KEY[key]
        seed = M._trial_seed(BASE_SEED, M.SCENARIOS.index(spec), 0)
        raw = M._simulate(spec, seed, inject=True)
        assert raw["detected"] is True, key
        assert raw["seen_reasons"] == [key]
        assert raw["extra_reasons"] == []
        assert raw["affected_domains"] == list(spec.expected_affected)
        assert raw["blast_radius"] == 1
        assert raw["recovered"] is True
        assert raw["state_converged_end"] is True
        assert raw["audit_gap"] == 0
        assert raw["isolated"] is True
        _ = idx


def test_simulate_limitation_unobservable() -> None:
    spec = M.SCENARIO_BY_KEY["audit_log_drop_unobservable"]
    seed = M._trial_seed(BASE_SEED, 15, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert raw["detected"] is False
    assert raw["event_count"] == 0
    assert raw["seen_reasons"] == []
    assert raw["audit_expected"] == 34
    assert raw["audit_logged"] == 0
    assert raw["audit_gap"] == 34
    assert raw["state_converged_end"] is True


def test_simulate_digest_deterministic() -> None:
    spec = M.SCENARIOS[3]
    seed = M._trial_seed(BASE_SEED, 3, 0)
    a = M.run_trial(spec, seed, 0)
    b = M.run_trial(spec, seed, 0)
    assert a["digest"] == b["digest"]
    c = M.run_trial(spec, M._trial_seed(BASE_SEED, 3, 1), 1)
    assert c["digest"] == a["digest"]


def test_simulate_release_scenarios() -> None:
    seed = M._trial_seed(BASE_SEED, 7, 0)
    raw = M._simulate(M.SCENARIO_BY_KEY["return_control_omitted_on_session_change"],
                      seed, inject=True)
    assert raw["reason_times"] == {"return_control_omitted_on_session_change": 6880}
    assert raw["recovery_time_ms"] == 7200
    assert raw["first_detection_latency_ms"] == 80
    seed = M._trial_seed(BASE_SEED, 8, 0)
    raw = M._simulate(M.SCENARIO_BY_KEY["s3_timeout_control_stuck"],
                      seed, inject=True)
    assert raw["reason_times"] == {"s3_timeout_control_stuck": 8700}
    assert raw["first_detection_latency_ms"] == 700
    assert raw["recovery_time_ms"] == 9020


def test_simulate_two_probe_scenarios() -> None:
    seed = M._trial_seed(BASE_SEED, 13, 0)
    raw = M._simulate(M.SCENARIO_BY_KEY["invalid_length_accepted"],
                      seed, inject=True)
    assert raw["event_count"] == 2
    assert raw["fault_counts"]["invalid_length_accepted"] == 2
    assert raw["first_event_time_ms"] == 12220
    assert raw["recovery_time_ms"] == 12600
    seed = M._trial_seed(BASE_SEED, 14, 0)
    raw = M._simulate(M.SCENARIO_BY_KEY["subfunction_nrc_error"],
                      seed, inject=True)
    assert raw["event_count"] == 2
    assert raw["fault_counts"]["subfunction_nrc_error"] == 2
    assert raw["first_event_time_ms"] == 12940
    assert raw["recovery_time_ms"] == 13320


def test_normal_run_single_family_clean() -> None:
    for idx, fam in enumerate(M.NORMAL_FAMILIES):
        raw = M._simulate_normal(fam, M._normal_seed(BASE_SEED, idx, 0))
        assert raw["false_alarm"] is False
        assert raw["phases_run"] == sorted(M.NORMAL_PHASES[fam])
        assert raw["event_count"] == 0
        assert raw["audit_gap"] == 0
        assert raw["state_converged_end"] is True


def test_normal_families_phase_mapping() -> None:
    covered: list[str] = []
    for fam in M.NORMAL_FAMILIES:
        covered.extend(M.NORMAL_PHASES[fam])
    assert sorted(covered) == sorted(M.ALL_PHASES)
    assert len(covered) == len(set(covered))
    assert M.NORMAL_PHASES["normal_control_flow"] == (
        "nominal", "final_check",
    )


def test_build_vectors_shape() -> None:
    vec = M.build_vectors()
    for key in (
        "policy", "results", "phases", "seeds", "probe_vectors",
        "reasons", "reasons_by_domain", "wilson", "replay", "trace",
    ):
        assert key in vec
    assert len(vec["probe_vectors"]) == 49
    assert len(vec["reasons"]) == 16
    assert vec["seeds"]["seed_l1"] == "F9F70A2E"
    assert vec["seeds"]["key_l1"] == "73726074"
    assert vec["seeds"]["wrong_key_l1"] == "737260F4"
    assert vec["seeds"]["key_l2"] == "921F09E5"
    assert vec["results"] == {
        "fan_self_test": "30E4",
        "fan_learn": "4F6C",
        "calibration_write": "4B5A",
    }
    assert vec["phases"]["sim_end"] == M.SIM_END_MS
    assert vec["trace"]["kinds"] == ["env", "fault", "phase", "req"]
    assert vec["trace"]["event_count"] > 0


# ── 전체 실험 ────────────────────────────────────────────────────────────────


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["experiment"] == "vehicle_sw/uds_io_routine"
    assert run["base_seed"] == 20261243
    assert run["title"].startswith("차량 SW QA #20")
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert len(run["scenarios"]) == 16
    assert run["platform"]["python"]


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 15
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 3000
    assert tot["detected"] == 3000
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.8721
    assert tot["isolated"] == 3200
    assert tot["recovered"] == 3200
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_trials"] == 3200
    assert tot["control_false_alarms"] == 0
    assert tot["control_wilson95_upper_pct"] == 0.1199
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["normal_wilson95_upper_pct"] == 0.6362
    assert tot["exchanges"] == 508800
    assert tot["io_requests"] == 124800
    assert tot["routine_requests"] == 83200
    assert tot["negative_responses"] == 83200
    assert tot["positive_responses"] == 425600
    assert tot["positive_responses"] + tot["negative_responses"] == (
        tot["exchanges"]
    )
    assert tot["fault_events"] == 3400
    assert tot["audit_gap"] == 6800
    assert tot["audit_dropped_trials"] == 200


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["false_positive_rate_pct"] == 0.0
    assert normal["wilson95_upper_pct"] == 0.6362
    assert normal["wilson95_lower_pct"] == 0.0
    assert normal["exchanges_total"] == 31800
    assert normal["io_requests_total"] == 7800
    assert normal["routine_requests_total"] == 5200
    assert normal["negative_responses_total"] == 5200
    assert normal["positive_responses_total"] == 26600
    assert normal["positive_responses_total"] + (
        normal["negative_responses_total"]
    ) == normal["exchanges_total"]
    assert normal["event_count_total"] == 0
    assert normal["audit_gap_total"] == 0
    assert normal["nrc_hist_total"] == {
        "127": 800, "18": 400, "19": 400, "34": 1200, "36": 800,
        "51": 1400, "53": 200,
    }


def test_run_experiment_normal_families(run: dict[str, Any]) -> None:
    fams = run["normal"]["families"]
    assert list(fams) == list(M.NORMAL_FAMILIES)
    assert fams["normal_control_flow"]["exchanges_total"] == 9800
    assert fams["normal_precondition_matrix"]["exchanges_total"] == 8400
    assert fams["normal_release_routine_edges"]["exchanges_total"] == 13600
    assert sum(f["false_alarms"] for f in fams.values()) == 0
    assert sum(f["trials"] for f in fams.values()) == 600
    assert fams["normal_control_flow"]["phases"] == [
        "nominal", "final_check",
    ]


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_target_detected_isolated(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["detected"] == 200
    assert s["trials"] == 200
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["wilson95_upper_pct"] == 100.0
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["extra_reasons"] == []
    assert s["blast_radius"] == {
        "median": 1.0, "min": 1.0, "max": 1.0,
    }
    assert s["affected_domains"] == s["expected_affected"]
    assert s["audit_gap_total"] == 0
    assert s["state_converged_end"] is True


def test_scenario_limitation_not_detected(run: dict[str, Any]) -> None:
    s = run["scenarios"]["audit_log_drop_unobservable"]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["detection_rate_pct"] == 0.0
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["event_count"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["audit_dropped_trials"] == 200
    assert s["audit_gap_total"] == 6800
    assert s["audit_logged"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["state_converged_end"] is True


def test_scenario_latency_table(run: dict[str, Any]) -> None:
    expected_first = {
        "io_control_without_security": 240,
        "routine_start_without_security": 320,
        "security_level_underflow": 80,
        "io_control_at_speed": 320,
        "io_control_in_default_session": 80,
        "battery_low_interlock_ignored": 320,
        "door_open_interlock_ignored": 320,
        "return_control_omitted_on_session_change": 80,
        "s3_timeout_control_stuck": 700,
        "routine_duplicate_start_allowed": 80,
        "routine_stop_without_start_allowed": 80,
        "routine_results_without_start_allowed": 80,
        "routine_result_before_complete": 80,
        "invalid_length_accepted": 320,
        "subfunction_nrc_error": 320,
    }
    expected_recovery = {
        "io_control_without_security": 5660,
        "routine_start_without_security": 5740,
        "security_level_underflow": 6140,
        "io_control_at_speed": 3580,
        "io_control_in_default_session": 5500,
        "battery_low_interlock_ignored": 4300,
        "door_open_interlock_ignored": 5020,
        "return_control_omitted_on_session_change": 7200,
        "s3_timeout_control_stuck": 9020,
        "routine_duplicate_start_allowed": 10060,
        "routine_stop_without_start_allowed": 11000,
        "routine_results_without_start_allowed": 11720,
        "routine_result_before_complete": 10620,
        "invalid_length_accepted": 12600,
        "subfunction_nrc_error": 13320,
    }
    for key, first in expected_first.items():
        s = run["scenarios"][key]
        assert s["first_detection_latency_ms"]["median"] == first
        assert s["detection_latency_ms"]["median"] == first
        assert s["recovery_time_ms"]["median"] == expected_recovery[key]


def test_scenario_event_counts(run: dict[str, Any]) -> None:
    single = [
        k for k in TARGET_KEYS
        if k not in ("invalid_length_accepted", "subfunction_nrc_error")
    ]
    for key in single:
        assert run["scenarios"][key]["event_count"]["median"] == 1
        assert run["scenarios"][key]["reason_hist"] == {key: 200}
    for key in ("invalid_length_accepted", "subfunction_nrc_error"):
        s = run["scenarios"][key]
        assert s["event_count"]["median"] == 2
        assert s["fault_counts_total"] == {key: 400}
        assert s["reason_hist"] == {key: 200}


def test_scenario_exchange_totals(run: dict[str, Any]) -> None:
    for key in M.SCENARIO_ORDER:
        s = run["scenarios"][key]
        assert s["exchanges"]["max"] == 159
        assert s["io_requests"]["max"] == 39
        assert s["routine_requests"]["max"] == 26
        assert s["positive_responses"]["max"] + (
            s["negative_responses"]["max"]
        ) == 159
        assert s["checkpoints"]["max"] == 159
        assert s["env_events"]["max"] == 17
    assert run["scenarios"]["io_control_without_security"][
        "positive_responses"
    ]["max"] == 133


def test_vectors_contract_consistency(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert G.POLICY_CONTRACT == vec["policy"]
    assert G.RESULTS_CONTRACT == vec["results"]
    assert G.SEED_CONTRACT == vec["seeds"]
    assert G.PHASES_CONTRACT == vec["phases"]
    assert G.PROBE_CONTRACT == vec["probe_vectors"]
    assert G.WILSON_CONTRACT == vec["wilson"]
    assert G.REPLAY_CONTRACT["digest"] == vec["replay"]["digest_a"]
    assert len(G.SCENARIO_CONTRACT) == 16
    assert len(G.PROBE_CONTRACT) == 49


def test_gate_contract_matches_vectors(run: dict[str, Any]) -> None:
    assert G.META_CONTRACT["base_seed"] == 20261243
    assert G.META_CONTRACT["experiment"] == run["experiment"]
    assert G.META_CONTRACT["scenario_order"] == run["scenario_order"]
    assert G.REASONS_CONTRACT["io_control_at_speed"] == ["EA21", "PRECOND"]
    assert G.REASONS_CONTRACT["s3_timeout_control_stuck"] == [
        "EA42", "RELEASE",
    ]
    assert G.REASONS_CONTRACT[UNCLASSIFIED_REASON] == ["EAFF", "NRC"]
    assert G.TRACE_CONTRACT["first_fault"] == {
        "t": 5360, "kind": "fault", "detail": "io_control_without_security",
    }
    assert G.TRACE_CONTRACT["event_count"] == 188


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 1674
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups: dict[str, dict[str, int]] = {}
    for c in gate_checks:
        g = groups.setdefault(c["group"], {"total": 0, "passed": 0})
        g["total"] += 1
        if c["ok"]:
            g["passed"] += 1
    assert groups == {
        "model": {"total": 457, "passed": 457},
        "normal": {"total": 86, "passed": 86},
        "scenario": {"total": 835, "passed": 835},
        "contract": {"total": 222, "passed": 222},
        "replay": {"total": 74, "passed": 74},
    }


@pytest.mark.parametrize(
    ("mutate", "expected_fail"),
    [
        (
            lambda r: r["scenarios"]["io_control_at_speed"].update(
                {"detected": 199}
            ),
            "scenario.io_control_at_speed.detected",
        ),
        (
            lambda r: r["normal"].update({"false_alarms": 1}),
            "normal.false_alarms",
        ),
        (
            lambda r: r["totals"].update({"detected": 2999}),
            "contract.totals.detected",
        ),
        (
            lambda r: r["scenarios"]["s3_timeout_control_stuck"].update(
                {"extra_reasons": ["subfunction_nrc_error"]}
            ),
            "scenario.s3_timeout_control_stuck.extra_reasons",
        ),
        (
            lambda r: r["vectors"]["replay"].update({"equal": False}),
            "replay.equal",
        ),
        (
            lambda r: r["vectors"]["wilson"].update(
                {"zero_n600": [0.0, 0.9]}
            ),
            "model.wilson.zero_n600",
        ),
    ],
)
def test_gate_detects_tampered_run(
    run: dict[str, Any], mutate: Any, expected_fail: str
) -> None:
    import copy

    tampered = copy.deepcopy(run)
    mutate(tampered)
    checks = G.evaluate(tampered)
    failed_ids = {c["id"] for c in checks if not c["ok"]}
    assert expected_fail in failed_ids
    assert any(not c["ok"] for c in checks)


def test_gate_report_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "summary": {
            "passed": sum(1 for c in checks if c["ok"]),
            "total": len(checks),
            "failed": sum(1 for c in checks if not c["ok"]),
            "verdict": "PASS",
        },
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
    }
    text = G.render_text(gate)
    assert "차량 SW QA #20 — UDS 0x2F·0x31" in text
    assert "PASS (1674/1674)" in text
    assert "[PASS] scenario.io_control_at_speed.detected" in text
    assert "audit_log_drop_unobservable" in text
    assert "[FAIL]" not in text


def test_wilson_in_gate_recompute_inputs() -> None:
    assert G.WILSON_INPUTS["zero_n600"] == (0, 600)
    assert G.WILSON_INPUTS["full_n3000"] == (3000, 3000)
    assert len(G.SCENARIO_CONTRACT) == 16
    assert len(G.PROBE_CONTRACT) == 49
    assert G.META_CONTRACT["base_seed"] == 20261243
    assert G.META_CONTRACT["schema_version"] == 1
