"""차량 SW QA #16 — UDS DTC 스냅샷·확장 데이터·에이징 카운터 단위 테스트.

프로토콜 모델(스냅샷 코덱 · 상태 바이트 · 가상 DTC ECU · 감독관 불변식), 시뮬레이션
(정상 3갈래 · 시나리오 13종 + 한계 1종 · 대조 오탐 · 벡터), 게이트(796검사)를
확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.uds_dtc_aging import dtc_aging_sim as M
from experiments.vehicle_sw.uds_dtc_aging import gate_dtcaging16 as G
from experiments.vehicle_sw.uds_dtc_aging.dtc_aging import (
    AGING_THRESHOLD,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CYCLE_COUNT,
    CYCLE_MS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    DTC_ORDER,
    DTC_P0101,
    DTC_P0300,
    EARLY_DELETE_THRESHOLD,
    EMPTY_FAULTS,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_SWITCHES,
    FDC_MAX,
    FDC_STEP,
    NRC_INCORRECT_LENGTH,
    NRC_LABELS,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    NVM_ENDURANCE,
    OCCURRENCE_MAX,
    SID_CLEAR_DIAGNOSTIC_INFORMATION,
    SID_READ_DTC_INFORMATION,
    SIM_END_MS,
    STATUS_CONFIRMED_DTC,
    STATUS_PENDING_DTC,
    STATUS_TEST_FAILED,
    WEAR_MULTIPLIER,
    DtcAgingEcu,
    DtcAgingMonitor,
    Exchange,
    Snapshot,
    SplitMix64,
    dtc_name,
    dtc_to_bytes,
    fault_code_hex,
    hex_bytes,
    negative_response,
    positive_response,
    status_byte_of,
)

TARGET_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected]
LIMIT_KEYS = [k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation]

CTX_A = Snapshot(12000, 62, 88, 14200)
CTX_B = Snapshot(12050, 95, 101, 13100)
CTX_C = Snapshot(12300, 40, 92, 13900)
CLEAR_ALL_CALL = M.CLEAR_ALL_REQUEST


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 11초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _confirmed_ecu() -> DtcAgingEcu:
    """P0101 이 확정된 고정 ECU 상태(문맥 A·B, 발생 2, 에이징 0)."""
    ecu = DtcAgingEcu()
    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", CTX_A, EMPTY_FAULTS)
    ecu.ignition_on(1, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", CTX_B, EMPTY_FAULTS)
    return ecu


def _sync(mon: DtcAgingMonitor, ecu: DtcAgingEcu) -> None:
    """감독관 기준 상태를 ECU 현재 상태로 맞춘다(단위 시험 준비)."""
    mon._resync(ecu.snapshot())


def _trial_raw(key: str, trial: int = 0) -> dict[str, Any]:
    spec = M.SCENARIO_BY_KEY[key]
    idx = list(M.SCENARIO_ORDER).index(key)
    seed = M._trial_seed(M.BASE_SEED, idx, trial)
    return M._simulate(spec, seed, inject=True)


# ── 모델: 스냅샷 코덱 ────────────────────────────────────────────────────────


def test_snapshot_encode_fixed_vectors() -> None:
    assert CTX_A.hex_text() == "00 2E E0 3E 58 37 78"
    assert Snapshot(12050, 95, 101, 13100).hex_text() == (
        "00 2F 12 5F 65 33 2C"
    )
    assert Snapshot(12300, 40, 92, 13900).hex_text() == (
        "00 30 0C 28 5C 36 4C"
    )


def test_snapshot_roundtrip_and_length() -> None:
    raw = CTX_A.encode()
    assert len(raw) == 7
    assert Snapshot.decode(raw) == CTX_A
    assert list(raw) == [0, 46, 224, 62, 88, 55, 120]
    with pytest.raises(ValueError):
        Snapshot.decode(b"\x00\x01")


def test_snapshot_hex_text_matches_hex_bytes() -> None:
    assert hex_bytes(CTX_B.encode()) == CTX_B.hex_text()


# ── 모델: 상태 바이트 ────────────────────────────────────────────────────────


def test_status_table_all_states() -> None:
    table = M._status_table()
    assert table == {
        "new_fail_pending": 0x27,
        "pending_cycle_start": 0x64,
        "pending_passed": 0x24,
        "confirmed_fail": 0xAF,
        "confirmed_cycle_start": 0xEC,
        "confirmed_passed": 0xAC,
    }


def test_status_bits_isolated() -> None:
    assert status_byte_of(
        pending=True,
        confirmed=False,
        failed_this_cycle=False,
        completed_this_cycle=True,
        failed_since_clear=False,
    ) == STATUS_PENDING_DTC
    assert status_byte_of(
        pending=False,
        confirmed=True,
        failed_this_cycle=False,
        completed_this_cycle=True,
        failed_since_clear=False,
    ) == (STATUS_CONFIRMED_DTC | 0x80)
    assert status_byte_of(
        pending=False,
        confirmed=False,
        failed_this_cycle=True,
        completed_this_cycle=True,
        failed_since_clear=False,
    ) == (STATUS_TEST_FAILED | 0x02)


def test_dtc_names_and_bytes() -> None:
    assert dtc_name(DTC_P0101) == "P0101"
    assert dtc_name(DTC_P0300) == "P0300"
    assert dtc_name(0x123456) == "0x123456"
    assert dtc_to_bytes(DTC_P0101) == bytes([0x01, 0x01, 0x00])
    assert DTC_ORDER == (DTC_P0101, DTC_P0300)


# ── 모델: ECU 수명주기 ───────────────────────────────────────────────────────


def test_ecu_first_failure_pending_and_snapshot() -> None:
    ecu = DtcAgingEcu()
    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", CTX_A, EMPTY_FAULTS)
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.status == 0x27
    assert view.occurrence == 1
    assert view.aging == 0
    assert view.fdc == FDC_STEP
    assert view.snapshot == CTX_A
    assert view.pending is True
    assert view.confirmed is False


def test_ecu_second_failure_promotes_and_keeps_snapshot() -> None:
    ecu = _confirmed_ecu()
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.status == 0xAF
    assert view.occurrence == 2
    assert view.confirmed is True
    assert view.snapshot == CTX_A
    assert ecu.promotions == 1
    assert ecu.snapshot_captures == 1


def test_ecu_clean_cycle_clears_fail_but_keeps_pending() -> None:
    ecu = DtcAgingEcu()
    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", CTX_A, EMPTY_FAULTS)
    ecu.ignition_on(1, EMPTY_FAULTS)
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.status == 0x64
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.status == 0x24
    assert view.fdc == 0
    ecu.ignition_on(2, EMPTY_FAULTS)
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.pending is False
    assert view.status == 0x60


def test_ecu_aging_increments_and_resets() -> None:
    ecu = _confirmed_ecu()
    ecu.ignition_on(2, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    ecu.ignition_on(3, EMPTY_FAULTS)
    assert ecu.snapshot().view(DTC_P0101).aging == 1
    ecu.ignition_on(4, EMPTY_FAULTS)
    assert ecu.snapshot().view(DTC_P0101).aging == 2
    ecu.apply_test_result(DTC_P0101, "fail", CTX_C, EMPTY_FAULTS)
    view = ecu.snapshot().view(DTC_P0101)
    assert view.aging == 0
    assert view.occurrence == 3
    assert view.snapshot == CTX_A


def test_ecu_age_out_after_threshold_healed_cycles() -> None:
    ecu = _confirmed_ecu()
    for cycle in range(2, 9):
        ecu.ignition_on(cycle, EMPTY_FAULTS)
        view = ecu.snapshot().view(DTC_P0101)
        if cycle < 2 + AGING_THRESHOLD:
            assert view is not None
            assert view.aging == cycle - 2
            ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    assert ecu.snapshot().view(DTC_P0101) is None
    assert ecu.ageouts == 1


def test_ecu_early_threshold_fault_deletes_at_two() -> None:
    ecu = _confirmed_ecu()
    faults = frozenset({"aging_early_threshold"})
    ecu.ignition_on(2, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    ecu.ignition_on(3, faults)
    assert ecu.snapshot().view(DTC_P0101).aging == 1
    ecu.apply_test_result(DTC_P0101, "pass", None, faults)
    ecu.ignition_on(4, faults)
    assert ecu.snapshot().view(DTC_P0101) is None
    assert EARLY_DELETE_THRESHOLD == 2


def test_ecu_clear_removes_all_records() -> None:
    ecu = _confirmed_ecu()
    resp = ecu.handle(CLEAR_ALL_CALL, EMPTY_FAULTS)
    assert resp.positive is True
    assert resp.raw == bytes([0x54])
    assert ecu.records == {}
    assert ecu.clears == 1


def test_ecu_clear_residual_fault_keeps_snapshot() -> None:
    ecu = _confirmed_ecu()
    faults = frozenset({"clear_keeps_snapshot"})
    ecu.handle(CLEAR_ALL_CALL, faults)
    view = ecu.snapshot().view(DTC_P0101)
    assert view is not None
    assert view.status == 0
    assert view.residual is True
    assert view.snapshot == CTX_A
    assert view.occurrence == 2
    resp = ecu.handle(
        bytes([0x19, 0x02, 0xFF]), faults
    )
    assert resp.raw == bytes([0x59, 0x02, 0xFF])


def test_ecu_nvm_commit_and_wear() -> None:
    ecu = DtcAgingEcu()
    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.ignition_off(EMPTY_FAULTS)
    ecu.ignition_off(EMPTY_FAULTS)
    assert ecu.nvm_commits == 2
    assert ecu.nvm_erases == 2
    wear = frozenset({"nvm_wear_amplified"})
    ecu.ignition_off(wear)
    assert ecu.nvm_commits == 3
    assert ecu.nvm_erases == 2 + WEAR_MULTIPLIER


def test_boot_drops_nvm_fault() -> None:
    ecu = _confirmed_ecu()
    ecu.ignition_on(2, frozenset({"boot_drops_nvm"}))
    assert ecu.records == {}
    assert ecu.boots == 3


def test_occurs_counts_bounded() -> None:
    assert OCCURRENCE_MAX == 255
    assert FDC_MAX == 127


# ── 모델: NRC·응답 ───────────────────────────────────────────────────────────


def test_nrc_labels_and_codes() -> None:
    assert NRC_LABELS[NRC_SERVICE_NOT_SUPPORTED] == "서비스 미지원"
    assert NRC_LABELS[NRC_SUBFUNCTION_NOT_SUPPORTED] == "서브펑션 미지원"
    assert NRC_LABELS[NRC_INCORRECT_LENGTH] == "길이·형식 오류"
    assert NRC_LABELS[NRC_REQUEST_OUT_OF_RANGE] == "요청 범위 밖(레코드 없음)"


def test_response_helpers() -> None:
    pos = positive_response(0x19, 0x02, b"\xff")
    assert pos.positive is True
    assert pos.raw == bytes([0x59, 0x02, 0xFF])
    neg = negative_response(0x19, 0x04, NRC_REQUEST_OUT_OF_RANGE)
    assert neg.positive is False
    assert neg.nrc == NRC_REQUEST_OUT_OF_RANGE
    assert neg.hex_text() == "7F 19 31"


def test_ecu_unsupported_service_and_short_request() -> None:
    ecu = DtcAgingEcu()
    assert ecu.handle(bytes([0x22, 0xF1, 0x90])).nrc == (
        NRC_SERVICE_NOT_SUPPORTED
    )
    assert ecu.handle(b"").nrc == NRC_SERVICE_NOT_SUPPORTED
    assert ecu.handle(bytes([0x19])).nrc == NRC_INCORRECT_LENGTH
    assert ecu.handle(bytes([0x19, 0x07])).nrc == (
        NRC_SUBFUNCTION_NOT_SUPPORTED
    )
    assert ecu.handle(bytes([0x14, 0x12, 0x34, 0x56])).nrc == (
        NRC_REQUEST_OUT_OF_RANGE
    )
    assert ecu.handle(bytes([0x14, 0xFF, 0xFF])).nrc == NRC_INCORRECT_LENGTH


def test_ecu_response_table_fixed_rows() -> None:
    rows = {row["step"]: row for row in M._response_table()}
    assert len(rows) == 21
    assert rows["number_confirmed"]["response"] == "59 01 FF 00 01"
    assert rows["by_mask_confirmed"]["response"] == (
        "59 02 FF 01 01 00 AF"
    )
    assert rows["snapshot_p0101"]["response"] == (
        "59 04 01 01 00 AF 01 00 2E E0 3E 58 37 78"
    )
    assert rows["extdata_p0101"]["response"] == (
        "59 06 01 01 00 AF 01 02 00 50 01"
    )
    assert rows["snapshot_unknown_dtc"]["response"] == "7F 19 31"
    assert rows["snapshot_record_2"]["response"] == "7F 19 31"
    assert rows["extdata_unknown_dtc"]["response"] == "7F 19 31"
    assert rows["bad_subfunction"]["response"] == "7F 19 12"
    assert rows["short_read"]["response"] == "7F 19 13"
    assert rows["short_number"]["response"] == "7F 19 13"
    assert rows["unsupported_service"]["response"] == "7F 22 11"
    assert rows["clear_wrong_group"]["response"] == "7F 14 31"
    assert rows["clear_short"]["response"] == "7F 14 13"
    assert rows["clear_all"]["response"] == "54"
    assert rows["after_clear_by_mask"]["response"] == "59 02 FF"
    assert rows["after_clear_snapshot"]["response"] == "7F 19 31"


def test_ecu_read_length_guards() -> None:
    ecu = _confirmed_ecu()
    assert ecu.handle(bytes([0x19, 0x02])).nrc == NRC_INCORRECT_LENGTH
    assert ecu.handle(
        bytes([0x19, 0x04, 0x01, 0x01, 0x00])
    ).nrc == NRC_INCORRECT_LENGTH
    assert ecu.handle(
        bytes([0x19, 0x06, 0x01, 0x01, 0x00, 0x01, 0x00])
    ).nrc == NRC_INCORRECT_LENGTH


# ── 모델: 감독관 ─────────────────────────────────────────────────────────────


def test_monitor_normal_lifecycle_no_reasons() -> None:
    raw = M._run_steps(
        M._main_steps(),
        M._contexts(12345),
        EMPTY_FAULTS,
        0,
        0,
        inject=False,
    )
    assert raw["seen_reasons"] == []
    assert raw["fault_counts"] == {}


def test_monitor_detects_promotion_missing() -> None:
    raw = _trial_raw("pending_to_confirmed_promotion_missing")
    assert raw["seen_reasons"] == ["pending_not_promoted_to_confirmed"]
    assert raw["reason_times"]["pending_not_promoted_to_confirmed"] == 1100
    assert raw["affected_domains"] == ["STATUS"]


def test_monitor_detects_mask_filter_and_status_byte() -> None:
    mask = _trial_raw("status_bitmask_filter_error")
    assert mask["seen_reasons"] == ["status_bitmask_error"]
    byte = _trial_raw("status_byte_reported_wrong")
    assert byte["seen_reasons"] == ["status_byte_mismatch"]


def test_monitor_detects_snapshot_faults() -> None:
    assert _trial_raw("snapshot_overwrite")["seen_reasons"] == [
        "snapshot_overwrite"
    ]
    assert _trial_raw("snapshot_missing")["seen_reasons"] == [
        "snapshot_missing"
    ]
    assert _trial_raw("snapshot_record_number_error")["seen_reasons"] == [
        "snapshot_wrong_record"
    ]


def test_monitor_detects_extdata_faults() -> None:
    assert _trial_raw(
        "extdata_occurrence_counter_mismatch"
    )["seen_reasons"] == ["occurrence_counter_mismatch"]
    assert _trial_raw("extdata_aging_counter_stale")["seen_reasons"] == [
        "extdata_aging_mismatch"
    ]


def test_monitor_detects_aging_faults() -> None:
    assert _trial_raw("aging_counter_not_incremented")["seen_reasons"] == [
        "aging_counter_not_incremented"
    ]
    assert _trial_raw("aging_counter_early_delete")["seen_reasons"] == [
        "aging_early_delete"
    ]
    assert _trial_raw("aging_reset_missing_on_refailure")[
        "seen_reasons"
    ] == ["aging_reset_missing"]


def test_monitor_detects_clear_and_nvm_faults() -> None:
    assert _trial_raw("clear_residual_data")["seen_reasons"] == [
        "clear_residual_data"
    ]
    assert _trial_raw("power_cycle_nvm_loss")["seen_reasons"] == [
        "power_cycle_nvm_loss"
    ]


def test_monitor_limitation_unobservable() -> None:
    raw = _trial_raw("nvm_erase_wear_unobservable")
    assert raw["seen_reasons"] == []
    assert raw["fault_counts"] == {}
    assert raw["event_count"] == 0
    assert raw["nvm_erases"] == 96
    assert raw["nvm_erases"] > NVM_ENDURANCE


def test_monitor_flags_isolated_per_scenario() -> None:
    for key in TARGET_KEYS:
        raw = _trial_raw(key)
        spec = M.SCENARIO_BY_KEY[key]
        assert raw["affected_domains"] == list(spec.expected_affected), key


def test_monitor_counter_reset_missing_detected_same_time() -> None:
    raw = _trial_raw("aging_reset_missing_on_refailure")
    assert raw["reason_times"]["aging_reset_missing"] == 5100


def test_monitor_clear_residual_detected_at_clear() -> None:
    raw = _trial_raw("clear_residual_data")
    assert raw["reason_times"]["clear_residual_data"] == 19600


def test_monitor_nvm_loss_detected_at_boot() -> None:
    raw = _trial_raw("power_cycle_nvm_loss")
    assert raw["reason_times"]["power_cycle_nvm_loss"] == 19000


# ── 감독관 단위 검사(직접 구축) ──────────────────────────────────────────────


def _exchange(t: int, req: bytes, ecu: DtcAgingEcu,
              faults: frozenset[str] = EMPTY_FAULTS) -> Exchange:
    before = ecu.snapshot()
    resp = ecu.handle(req, faults)
    after = ecu.snapshot()
    return Exchange(t=t, request=req, response=resp, before=before,
                    after=after)


def test_monitor_status_mask_ok_reply() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    mon.observe(_exchange(1300, bytes([0x19, 0x02, 0x08]), ecu))
    assert mon.fault_counts == {}
    mon.observe(_exchange(1400, bytes([0x19, 0x01, 0x08]), ecu))
    assert mon.fault_counts == {}


def test_monitor_flags_mask_filter_switch() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    faults = frozenset({"mask_ignore_confirmed"})
    mon.observe(_exchange(1300, bytes([0x19, 0x02, 0x08]), ecu, faults))
    assert "status_bitmask_error" in mon.fault_counts


def test_monitor_flags_status_byte_switch() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    faults = frozenset({"status_reply_drop_confirmed"})
    mon.observe(_exchange(1300, bytes([0x19, 0x02, 0xFF]), ecu, faults))
    assert mon.fault_counts == {"status_byte_mismatch": 1}


def test_monitor_flags_snapshot_record_wrong_switch() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    faults = frozenset({"snapshot_record_wrong"})
    req = bytes([0x19, 0x04, 0x01, 0x01, 0x00, 0x01])
    mon.observe(_exchange(1300, req, ecu, faults))
    assert mon.fault_counts == {"snapshot_wrong_record": 1}


def test_monitor_flags_extdata_occurrence_and_aging_switches() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    req = bytes([0x19, 0x06, 0x01, 0x01, 0x00, 0x01])
    mon.observe(
        _exchange(1300, req, ecu, frozenset({"extdata_occurrence_frozen"}))
    )
    assert mon.fault_counts == {"occurrence_counter_mismatch": 1}
    mon2 = DtcAgingMonitor()
    _sync(mon2, ecu)
    mon2.observe(
        _exchange(1300, req, ecu, frozenset({"extdata_aging_zero"}))
    )
    assert mon2.fault_counts == {}


def test_monitor_on_clear_residual_detection() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    faults = frozenset({"clear_keeps_snapshot"})
    ex = _exchange(2000, CLEAR_ALL_CALL, ecu, faults)
    mon.on_clear(2000, ex)
    assert mon.fault_counts == {"clear_residual_data": 1}


def test_monitor_on_clear_normal_no_flag() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    ex = _exchange(2000, CLEAR_ALL_CALL, ecu)
    mon.on_clear(2000, ex)
    assert mon.fault_counts == {}
    assert mon.ref == {}


def test_monitor_on_test_result_promotion() -> None:
    ecu = DtcAgingEcu()
    mon = DtcAgingMonitor()
    ecu.ignition_on(0, EMPTY_FAULTS)
    mon.on_cycle_start(0, 0, ecu.snapshot())
    ecu.apply_test_result(DTC_P0101, "fail", CTX_A, EMPTY_FAULTS)
    mon.on_test_result(0, DTC_P0101, "fail", CTX_A, ecu.snapshot())
    assert mon.fault_counts == {}
    ecu.ignition_on(1, EMPTY_FAULTS)
    mon.on_cycle_start(1000, 1, ecu.snapshot())
    ecu.apply_test_result(DTC_P0101, "fail", CTX_B, EMPTY_FAULTS)
    mon.on_test_result(1100, DTC_P0101, "fail", CTX_B, ecu.snapshot())
    assert mon.fault_counts == {}
    assert mon.ref[DTC_P0101].confirmed is True


def test_monitor_nvm_resync_behavior() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    ecu.ignition_on(2, frozenset({"boot_drops_nvm"}))
    mon.on_cycle_start(2000, 2, ecu.snapshot())
    assert mon.fault_counts == {"power_cycle_nvm_loss": 1}
    assert mon.ref == {}
    assert mon.diverged == set()


def test_monitor_latch_clears_on_clean_checkpoint() -> None:
    ecu = _confirmed_ecu()
    mon = DtcAgingMonitor()
    _sync(mon, ecu)
    faults = frozenset({"status_reply_drop_confirmed"})
    mon.observe(_exchange(1300, bytes([0x19, 0x02, 0xFF]), ecu, faults))
    assert "status_byte_mismatch" in mon.latched
    mon.observe(_exchange(1400, bytes([0x19, 0x02, 0xFF]), ecu))
    assert mon.latched == {}
    assert mon.latched_cleared_t == 1400


def test_splitmix_deterministic() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    assert SplitMix64(1).randrange(10, 20) >= 10


# ── 시뮬레이션: 시나리오·정상·대조 ──────────────────────────────────────────


def test_scenario_catalog_shape() -> None:
    assert len(M.SCENARIO_SPECS) == 14
    assert len(TARGET_KEYS) == 13
    assert len(LIMIT_KEYS) == 1
    assert set(FAULT_SWITCHES) == set().union(*M.SCENARIO_FAULTS.values())
    assert len(FAULT_SWITCHES) == 14
    for key in TARGET_KEYS:
        spec = M.SCENARIO_BY_KEY[key]
        assert spec.expected_reasons
        for reason in spec.expected_reasons:
            assert reason in FAULT_CODES, reason
            assert reason in FAULT_LABELS, reason
            assert reason in FAULT_DOMAINS, reason


def test_scenario_fault_domains_complete() -> None:
    assert set(FAULT_DOMAINS) == set(FAULT_CODES)
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(DOMAIN_ORDER) == 6


def test_fault_code_hex_values() -> None:
    assert fault_code_hex("pending_not_promoted_to_confirmed") == "E611"
    assert fault_code_hex("status_bitmask_error") == "E612"
    assert fault_code_hex("status_byte_mismatch") == "E613"
    assert fault_code_hex("snapshot_overwrite") == "E621"
    assert fault_code_hex("snapshot_missing") == "E622"
    assert fault_code_hex("snapshot_wrong_record") == "E623"
    assert fault_code_hex("occurrence_counter_mismatch") == "E631"
    assert fault_code_hex("extdata_aging_mismatch") == "E632"
    assert fault_code_hex("aging_counter_not_incremented") == "E641"
    assert fault_code_hex("aging_early_delete") == "E642"
    assert fault_code_hex("aging_reset_missing") == "E643"
    assert fault_code_hex("clear_residual_data") == "E651"
    assert fault_code_hex("power_cycle_nvm_loss") == "E661"
    assert len(FAULT_CODES) == 13


def test_thresholds_constants() -> None:
    assert AGING_THRESHOLD == 6
    assert EARLY_DELETE_THRESHOLD == 2
    assert ANOMALY_LATCH_MS == 300
    assert CYCLE_MS == 1000
    assert CYCLE_COUNT == 21
    assert SIM_END_MS == 21000
    assert NVM_ENDURANCE == 60
    assert WEAR_MULTIPLIER == 4
    assert DEFAULT_TRIALS == 200
    assert BASE_SEED == 20261239


def test_scenario_first_detection_times() -> None:
    expected = {
        "pending_to_confirmed_promotion_missing": 1100,
        "status_bitmask_filter_error": 1310,
        "status_byte_reported_wrong": 1300,
        "snapshot_overwrite": 1100,
        "snapshot_missing": 100,
        "snapshot_record_number_error": 320,
        "extdata_occurrence_counter_mismatch": 1330,
        "extdata_aging_counter_stale": 3330,
        "aging_counter_not_incremented": 3000,
        "aging_counter_early_delete": 4000,
        "aging_reset_missing_on_refailure": 5100,
        "clear_residual_data": 19600,
        "power_cycle_nvm_loss": 19000,
    }
    for key, value in expected.items():
        raw = _trial_raw(key, 0)
        first = raw["first_event_time_ms"]
        assert first == value, key


def test_scenario_detection_latency_relative_to_start() -> None:
    expected = {
        "pending_to_confirmed_promotion_missing": 1100,
        "status_bitmask_filter_error": 1310,
        "status_byte_reported_wrong": 1300,
        "snapshot_overwrite": 1100,
        "snapshot_missing": 100,
        "snapshot_record_number_error": 320,
        "extdata_occurrence_counter_mismatch": 1330,
        "extdata_aging_counter_stale": 3330,
        "aging_counter_not_incremented": 500,
        "aging_counter_early_delete": 4000,
        "aging_reset_missing_on_refailure": 50,
        "clear_residual_data": 50,
        "power_cycle_nvm_loss": 50,
    }
    for key, value in expected.items():
        raw = _trial_raw(key, 0)
        assert raw["first_detection_latency_ms"] == value, key
        assert raw["detection_latency_ms"] == value, key


def test_scenario_recovery_latencies() -> None:
    expected = {
        "pending_to_confirmed_promotion_missing": 300,
        "status_bitmask_filter_error": 300,
        "status_byte_reported_wrong": 300,
        "snapshot_overwrite": 670,
        "snapshot_missing": 670,
        "snapshot_record_number_error": 300,
        "extdata_occurrence_counter_mismatch": 670,
        "extdata_aging_counter_stale": 670,
        "aging_counter_not_incremented": 300,
        "aging_counter_early_delete": 670,
        "aging_reset_missing_on_refailure": 300,
        "clear_residual_data": 300,
        "power_cycle_nvm_loss": 1000,
    }
    for key, value in expected.items():
        raw = _trial_raw(key, 0)
        assert raw["recovered"] is True, key
        assert raw["recovery_latency_ms"] == value, key


def test_scenario_extra_reasons_none() -> None:
    for key in M.SCENARIO_ORDER:
        raw = _trial_raw(key, 0)
        assert raw["extra_reasons"] == [], key


def test_control_no_false_alarms() -> None:
    for idx, key in enumerate(M.SCENARIO_ORDER):
        spec = M.SCENARIO_BY_KEY[key]
        seed = M._trial_seed(M.BASE_SEED, idx, 0)
        ctl = M.run_control(spec, seed, 0)
        assert ctl["false_alarm"] is False, key


def test_trial_digest_reproducible() -> None:
    spec = M.SCENARIO_BY_KEY["pending_to_confirmed_promotion_missing"]
    seed = M._trial_seed(M.BASE_SEED, 0, 0)
    a = M.run_trial(spec, seed, 0)
    b = M.run_trial(spec, seed, 0)
    assert a["digest"] == b["digest"]
    assert a["digest"] == M._digest_of(a)


def test_trial_seed_changes_contexts_not_verdict() -> None:
    spec = M.SCENARIO_BY_KEY["snapshot_missing"]
    idx = list(M.SCENARIO_ORDER).index("snapshot_missing")
    r0 = M.run_trial(spec, M._trial_seed(M.BASE_SEED, idx, 0), 0)
    r1 = M.run_trial(spec, M._trial_seed(M.BASE_SEED, idx, 1), 1)
    assert r0["digest"] != r1["digest"]
    assert r0["first_event_time_ms"] == r1["first_event_time_ms"] == 100


def test_normal_families_smoke() -> None:
    expected_exchanges = {
        "normal_full_dtc_lifecycle": 110,
        "normal_clear_and_rearm_cycle": 55,
        "normal_read_only_nrc_edges": 35,
    }
    for f_idx, family in enumerate(M.NORMAL_FAMILIES):
        raw = M._simulate_normal(
            family, M._normal_seed(M.BASE_SEED, f_idx, 0)
        )
        assert raw["false_alarm"] is False, family
        assert raw["reasons"] == []
        assert raw["exchanges"] == expected_exchanges[family]


def test_normal_family_nrc_histograms() -> None:
    read_only = M._simulate_normal(
        "normal_read_only_nrc_edges", M._normal_seed(M.BASE_SEED, 2, 0)
    )
    assert set(read_only["nrc_hist"]) == {"11", "12", "13", "31"}
    assert read_only["nrc_hist"]["11"] == 1
    assert read_only["nrc_hist"]["12"] == 1
    assert read_only["nrc_hist"]["13"] == 3
    assert read_only["nrc_hist"]["31"] == 14
    full = M._simulate_normal(
        "normal_full_dtc_lifecycle", M._normal_seed(M.BASE_SEED, 0, 0)
    )
    assert full["nrc_hist"] == {"31": 10}
    assert full["ageouts"] == 1
    assert full["promotions"] == 3
    assert full["clears"] == 3
    assert full["final_state"] == []


def test_normal_clear_rearm_final_state() -> None:
    raw = M._simulate_normal(
        "normal_clear_and_rearm_cycle", M._normal_seed(M.BASE_SEED, 1, 0)
    )
    assert raw["final_state"] == [[DTC_P0300, 0x24, 1, 0]]
    assert raw["clears"] == 2
    assert raw["promotions"] == 2


def test_trace_contains_all_kinds() -> None:
    spec = M.SCENARIO_BY_KEY["pending_to_confirmed_promotion_missing"]
    seed = M._trial_seed(M.BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    kinds = {ev["kind"] for ev in raw["trace"]}
    assert kinds == {"boot", "test", "exchange", "fault", "transition"}
    first_fault = next(ev for ev in raw["trace"] if ev["kind"] == "fault")
    assert first_fault["t"] == 1100


# ── 벡터 ─────────────────────────────────────────────────────────────────────


def test_build_vectors_snapshot_and_status() -> None:
    vec = M.build_vectors()
    assert vec["snapshot_codec"]["A_hex"] == "00 2E E0 3E 58 37 78"
    assert vec["snapshot_codec"]["decode_A"] == vec["snapshot_codec"]["A_hex"]
    assert vec["status_table"]["new_fail_pending"] == 0x27
    assert vec["status_table"]["confirmed_fail"] == 0xAF


def test_build_vectors_aging_boundary() -> None:
    vec = M.build_vectors()
    boundary = vec["aging_boundary"]
    assert boundary["threshold"] == 6
    assert boundary["aging_5_kept"] == {
        "status": "EC",
        "aging": 5,
        "occurrence": 4,
    }
    assert boundary["aging_6_deleted"] is True
    steps = {s["step"]: s["tuple"] for s in vec["lifecycle"]}
    assert steps["c0_fail_A"][0] == "27"
    assert steps["c1_fail_B_promote"][0] == "AF"
    assert steps["c1_fail_B_promote"][3] == 80
    assert steps["c13_boot"] == ["00", 0, 0, 0, ""]


def test_build_vectors_nvm_wear() -> None:
    wear = M.build_vectors()["nvm_wear"]
    assert wear["normal_commits"] == 24
    assert wear["normal_erases"] == 24
    assert wear["wear_commits"] == 24
    assert wear["wear_erases"] == 96
    assert wear["endurance"] == 60
    assert wear["wear_exceeded"] is True
    assert wear["detected"] is False


def test_build_vectors_wilson_bounds() -> None:
    wilson = M.build_vectors()["wilson"]
    assert wilson["zero_n600"] == [0.0, 0.6362]
    assert wilson["zero_n200"] == [0.0, 1.8845]
    assert wilson["full_n200"] == [98.1155, 100.0]
    assert wilson["n180_n200"] == [85.0594, 93.433]
    assert wilson["zero_n2800"] == [0.0, 0.137]


def test_wilson_helpers() -> None:
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 200) == 1.8845
    assert M.median([1, 3, 5]) == 3.0
    assert M.median([1, 3]) == 2.0
    with pytest.raises(ValueError):
        M.median([])
    assert M._stats([]) is None


# ── 전체 실험 집계 ───────────────────────────────────────────────────────────


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    totals = run["totals"]
    assert totals["target_scenarios"] == 13
    assert totals["limitation_scenarios"] == 1
    assert totals["target_trials"] == 2600
    assert totals["detected"] == 2600
    assert totals["detection_rate_pct"] == 100.0
    assert totals["wilson95_lower_pct"] == 99.8525
    assert totals["isolated"] == 2600
    assert totals["recovered"] == 2600
    assert totals["limitation_trials"] == 200
    assert totals["limitation_detected"] == 0
    assert totals["limitation_wilson95_upper_pct"] == 1.8845
    assert totals["control_trials"] == 2800
    assert totals["control_false_alarms"] == 0
    assert totals["control_wilson95_upper_pct"] == 0.137
    assert totals["normal_trials"] == 600
    assert totals["normal_false_alarms"] == 0
    assert totals["normal_wilson95_upper_pct"] == 0.6362


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == BASE_SEED
    assert run["experiment"] == "vehicle_sw/uds_dtc_aging"
    assert run["title"] == "차량 SW QA #16: UDS DTC 스냅샷·에이징 카운터"
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)


def test_run_experiment_scenarios(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        assert s["detected"] == 200
        assert s["isolated"] == 200
        assert s["recovered"] == 200
        assert s["control_false_alarms"] == 0
        assert s["extra_reasons"] == []
        assert s["trials"] == 200


def test_run_experiment_limitation(run: dict[str, Any]) -> None:
    s = run["scenarios"]["nvm_erase_wear_unobservable"]
    assert s["detected"] == 0
    assert s["reason_hist"] == {}
    assert s["affected_domains"] == []
    assert s["nvm_erases"]["median"] == 96.0
    assert s["control_false_alarms"] == 0


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["reasons"] == []
    assert set(normal["families"]) == set(M.NORMAL_FAMILIES)
    for fam in normal["families"].values():
        assert fam["false_alarms"] == 0
        assert fam["trials"] == 200
    assert normal["exchanges_total"] == 40000
    assert normal["positives_total"] == 33400


def test_run_experiment_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["replay"]["equal"] is True
    trace = vec["trace"]
    assert trace["scenario"] == "pending_to_confirmed_promotion_missing"
    assert trace["seed"] == 20261299824220
    assert len(trace["events"]) == 184
    assert trace["first_fault"]["t"] == 1100
    assert trace["first_boot"] == {
        "t": 0,
        "kind": "boot",
        "detail": "cycle_0",
    }
    exchanges = [e for e in trace["events"] if e["kind"] == "exchange"]
    assert len(exchanges) == 110
    assert exchanges[0]["detail"] == "19 02 FF -> 59 02 FF 01 01 00 27"
    assert exchanges[-1]["detail"] == "19 01 08 -> 59 01 FF 00 00"
    transitions = [
        [e["t"], e["detail"]]
        for e in trace["events"]
        if e["kind"] == "transition"
    ]
    assert transitions == [
        [13000, "ageout:P0101"],
        [16600, "clear_all"],
        [19600, "clear_all"],
        [20600, "clear_all"],
    ]


def test_every_scenario_exchanges_fixed() -> None:
    for key in M.SCENARIO_ORDER:
        assert _trial_raw(key)["exchanges"] == 110, key


# ── 게이트 ────────────────────────────────────────────────────────────────────


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_total_count(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 796


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups: dict[str, int] = {}
    for check in gate_checks:
        groups[check["group"]] = groups.get(check["group"], 0) + 1
    assert groups == {
        "model": 131,
        "normal": 77,
        "scenario": 420,
        "contract": 142,
        "replay": 26,
    }


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


def test_gate_detects_tamper_detected(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["scenarios"]["snapshot_overwrite"]["detected"] = 199
    checks = G.evaluate(bad)
    failed_ids = [c["id"] for c in checks if not c["ok"]]
    assert "scenario.snapshot_overwrite.detected" in failed_ids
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
    assert any(c["id"] == "replay.digest_matches" and not c["ok"]
               for c in checks)


def test_gate_detects_tamper_vector(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["status_table"]["confirmed_fail"] = 0
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "status_table.confirmed_fail" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_latency(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["scenarios"]["clear_residual_data"]["first_detection_latency_ms"] = (
        None
    )
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "scenario.clear_residual_data.first_detection_latency_ms"
        and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_response_table(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["response_table"][0]["response"] = "59 01 FF 00 00"
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "response_table.number_confirmed.response" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_totals(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["totals"]["detected"] = 2599
    checks = G.evaluate(bad)
    assert any(c["id"] == "totals.detected" and not c["ok"] for c in checks)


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
    assert "PASS (796/796)" in text
    assert "차량 SW QA #16" in text
    assert "snapshot_overwrite" in text


def test_gate_contract_constants(run: dict[str, Any]) -> None:
    assert G.THRESHOLD_CONTRACT["aging_threshold"] == AGING_THRESHOLD
    assert G.THRESHOLD_CONTRACT["early_delete_threshold"] == (
        EARLY_DELETE_THRESHOLD
    )
    assert G.THRESHOLD_CONTRACT["cycle_count"] == CYCLE_COUNT
    assert G.THRESHOLD_CONTRACT["nvm_endurance"] == NVM_ENDURANCE
    assert G.META_CONTRACT["base_seed"] == BASE_SEED
    assert G.META_CONTRACT["title"] == run["title"]
    assert len(G.META_CONTRACT["scenario_meta"]) == 14
    assert len(G.SCENARIO_CONTRACT) == 14
    assert len(G.FAMILY_CONTRACT) == 3


def test_gate_cli_from_json(tmp_path: Any, run: dict[str, Any]) -> None:
    import json

    run_path = tmp_path / "run.json"
    run_path.write_text(
        json.dumps(run, ensure_ascii=False), encoding="utf-8"
    )
    gate_json = tmp_path / "gate.json"
    txt = tmp_path / "gate.txt"
    code = G.main(
        [
            "--from-json",
            str(run_path),
            "--gate-json",
            str(gate_json),
            "--txt",
            str(txt),
        ]
    )
    assert code == 0
    gate = json.loads(gate_json.read_text(encoding="utf-8"))
    assert gate["summary"]["verdict"] == "PASS"
    assert gate["summary"]["passed"] == 796
    assert "796/796" in txt.read_text(encoding="utf-8")


def test_sim_main_writes_json(tmp_path: Any) -> None:
    import json

    out = tmp_path / "run-small.json"
    code = M.main(
        ["--json", str(out), "--normal-trials", "2", "--fault-trials", "2"]
    )
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["totals"]["target_trials"] == 26
    assert data["totals"]["normal_trials"] == 6
    assert data["base_seed"] == BASE_SEED
    assert data["vectors"]["replay"]["equal"] is True


def test_sim_step_kinds_valid() -> None:
    kinds = {step.kind for step in M._main_steps()}
    assert kinds == {"boot", "test", "read", "clear", "off"}


def test_sim_main_steps_cover_cycle_window() -> None:
    steps = M._main_steps()
    assert max(s.t for s in steps) < SIM_END_MS
    boots = [s.cycle for s in steps if s.kind == "boot"]
    assert boots == list(range(CYCLE_COUNT))
    assert [s.t for s in steps if s.kind == "clear"] == [
        16600, 19600, 20600
    ]


def test_clear_all_call_constant() -> None:
    ec = DtcAgingEcu()
    resp = ec.handle(CLEAR_ALL_CALL, EMPTY_FAULTS)
    assert resp.positive is True
    assert SID_CLEAR_DIAGNOSTIC_INFORMATION == 0x14
    assert SID_READ_DTC_INFORMATION == 0x19
    assert CLEAR_ALL_CALL == bytes([0x14, 0xFF, 0xFF, 0xFF])

