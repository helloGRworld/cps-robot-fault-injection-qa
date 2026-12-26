"""차량 SW QA #21 — DEM 영구 DTC·에이징 주기 백업·리셋 내구성 단위 테스트.

모델(DTC 정의 · 상태 비트 · CRC-16 · 스냅샷 · 요청 인코더 · 가상 DEM ECU ·
불일치 분류 · 감독관 · 결함 스위치 14종), 시뮬레이션(스케줄 14구간 ·
시나리오 13종 + 한계 1종 · 대조 오탐 · 벡터), 게이트(1,502검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.dem_permanent_dtc import dem_sim as M
from experiments.vehicle_sw.dem_permanent_dtc import gate_dem21 as G
from experiments.vehicle_sw.dem_permanent_dtc.dem_model import (
    AGING_THRESHOLD,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    DEFAULT_TRIALS,
    DID_BACKUP_STATUS,
    DOMAIN_ORDER,
    DTC_DEFS,
    DTC_ORDER,
    DTC_P0101,
    DTC_P0171,
    DTC_P0300,
    DTC_P0420,
    DTC_P0562,
    EMPTY_FAULTS,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_REASONS,
    FAULT_SWITCHES,
    NRC_INCORRECT_LENGTH,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    NVM_WEAR_MULTIPLIER,
    NVM_WRITE_BUDGET,
    PERM_SLOTS,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    STATUS_AVAILABILITY_MASK,
    STATUS_CONFIRMED,
    STATUS_FAILED_SINCE_CLEAR,
    STATUS_INITIAL,
    STATUS_NOT_COMPLETED_SINCE_CLEAR,
    STATUS_NOT_COMPLETED_THIS_CYCLE,
    STATUS_PENDING,
    STATUS_PERMANENT,
    STATUS_TEST_FAILED,
    STATUS_TEST_FAILED_THIS_CYCLE,
    UNCLASSIFIED_REASON,
    WARMUP_MIN_DISTANCE_M,
    WARMUP_MIN_RISE_C,
    WARMUP_MIN_RUNTIME_MS,
    Bank,
    ControlMonitor,
    DemEcu,
    Event,
    SplitMix64,
    WarmStats,
    bank_crc,
    classify_mismatch,
    crc16,
    dtc_bytes,
    dtc_name,
    fault_code_hex,
    negative_response,
    req_clear,
    req_read_count,
    req_read_did,
    req_read_ext,
    req_read_mask,
    req_read_permanent,
    req_read_severity,
    req_read_snapshot,
    req_read_supported,
    req_reset,
    req_session,
    req_tester_present,
    request_ctx,
    seed_for,
    snapshot_for,
    status_bits_text,
)

WARM_Q = WarmStats(1, 20, 25, 2000, 1000)
WARM_NQ_RISE = WarmStats(1, 20, 10, 2000, 1000)
WARM_NQ_RUNTIME = WarmStats(1, 20, 25, 1000, 1000)
WARM_NQ_DIST = WarmStats(1, 20, 25, 2000, 500)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────


def make_ecu(faults: frozenset[str] = EMPTY_FAULTS) -> DemEcu:
    return DemEcu(BASE_SEED, faults)


def req(ecu: DemEcu, data: bytes) -> bytes:
    out = ecu.handle(Event(t=0, kind="request", data=data))
    return out or b""


def stim(
    ecu: DemEcu,
    kind: str,
    dtc: int | None = None,
    result: str | None = None,
    warm: WarmStats | None = None,
) -> None:
    ecu.handle(
        Event(t=0, kind=kind, dtc=dtc, result=result, warm=warm)
    )


def arm_permanent(ecu: DemEcu, dtc: int) -> None:
    """두 번의 연속 실패 사이클로 확정 → 승격까지 만든다."""
    stim(ecu, "power_on")
    stim(ecu, "monitor", dtc, "fail")
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    stim(ecu, "monitor", dtc, "fail")
    stim(ecu, "power_off")
    stim(ecu, "power_on")


def age_once(ecu: DemEcu, dtc: int, warm: WarmStats = WARM_Q) -> None:
    """시험 통과 + 워밍업 1회(현재 사이클)."""
    stim(ecu, "monitor", dtc, "pass")
    stim(ecu, "warm", warm=warm)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · CRC · 스냅샷 ───────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5
    assert SplitMix64(1).next_u64() != SplitMix64(2).next_u64()


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    vals = [rng.randrange(10) for _ in range(50)]
    assert all(0 <= v < 10 for v in vals)
    vals2 = [rng.randrange(3, 7) for _ in range(50)]
    assert all(3 <= v < 7 for v in vals2)


def test_seed_for_deterministic_and_distinct() -> None:
    assert seed_for(BASE_SEED, 0) == seed_for(BASE_SEED, 0)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert f"{seed_for(BASE_SEED, 0):016X}" == "AD195A348D30BF8B"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "D0E5E6FA49AF09E2"


def test_crc16_check_value() -> None:
    assert crc16(b"") == 0xFFFF
    assert crc16(b"123456789") == 0x29B1


def test_bank_crc_vectors() -> None:
    assert f"{bank_crc(DTC_P0101, 0, 0):04X}" == "CDE9"
    assert f"{bank_crc(DTC_P0101, 1, 1):04X}" == "EEF9"
    assert f"{bank_crc(DTC_P0101, 2, 0x5A):04X}" == "5034"


def test_snapshot_vectors() -> None:
    expect = {
        DTC_P0101: "5709F63923",
        DTC_P0300: "5D0B2C382B",
        DTC_P0420: "56099D3729",
        DTC_P0562: "5D0B752E2A",
        DTC_P0171: "5B09D12F21",
    }
    for dtc, hexstr in expect.items():
        snap = snapshot_for(BASE_SEED, dtc)
        assert len(snap) == 5
        assert snap.hex().upper() == hexstr


def test_bank_valid_detects_tamper() -> None:
    good = Bank(3, 2, bank_crc(DTC_P0101, 3, 2))
    assert good.valid(DTC_P0101)
    tampered = Bank(3, 0x5A, good.crc)
    assert not tampered.valid(DTC_P0101)
    assert not Bank(3, 2, good.crc ^ 1).valid(DTC_P0101)


def test_initial_banks() -> None:
    ecu = make_ecu()
    for dtc in DTC_ORDER:
        banks = ecu.nvm.banks[dtc]
        assert len(banks) == 2
        assert all(b.gen == 0 and b.aging == 0 for b in banks)
        assert all(b.valid(dtc) for b in banks)


# ── 표 ───────────────────────────────────────────────────────────────────────


def test_dtc_defs_table() -> None:
    assert DTC_ORDER == (
        DTC_P0101, DTC_P0300, DTC_P0420, DTC_P0562, DTC_P0171
    )
    assert [dtc_name(d) for d in DTC_ORDER] == [
        "P0101", "P0300", "P0420", "P0562", "P0171"
    ]
    assert dtc_bytes(DTC_P0101) == b"\x01\x01\x00"
    assert dtc_bytes(DTC_P0420) == b"\x04\x20\x00"
    assert DTC_DEFS[DTC_P0101].severity == 0x20
    assert DTC_DEFS[DTC_P0300].severity == 0x40
    assert DTC_DEFS[DTC_P0420].functional_unit == 0x21
    assert DTC_DEFS[DTC_P0562].functional_unit == 0x28
    assert dtc_name(0x123456) == "0x123456"


def test_status_bits_constants() -> None:
    assert STATUS_TEST_FAILED == 0x01
    assert STATUS_TEST_FAILED_THIS_CYCLE == 0x02
    assert STATUS_PENDING == 0x04
    assert STATUS_CONFIRMED == 0x08
    assert STATUS_NOT_COMPLETED_SINCE_CLEAR == 0x10
    assert STATUS_FAILED_SINCE_CLEAR == 0x20
    assert STATUS_NOT_COMPLETED_THIS_CYCLE == 0x40
    assert STATUS_PERMANENT == 0x80
    assert STATUS_INITIAL == 0x50
    assert STATUS_AVAILABILITY_MASK == 0xFF
    assert status_bits_text(0x27) == "TF|TFTOC|PD|TFSLC"
    assert status_bits_text(0xEC) == "PD|CD|TFSLC|TNCTOC|PERM"
    assert status_bits_text(0x00) == "-"


def test_nrc_constants() -> None:
    assert NRC_SERVICE_NOT_SUPPORTED == 0x11
    assert NRC_SUBFUNCTION_NOT_SUPPORTED == 0x12
    assert NRC_INCORRECT_LENGTH == 0x13
    assert NRC_REQUEST_OUT_OF_RANGE == 0x31
    assert NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION == 0x7F
    assert negative_response(0x22, 0x31) == b"\x7F\x22\x31"


def test_fault_codes_table() -> None:
    assert len(FAULT_REASONS) == 13
    assert len(FAULT_CODES) == 14
    assert len({fault_code_hex(k) for k in FAULT_CODES}) == 14
    assert all(fault_code_hex(k).startswith("EB") for k in FAULT_CODES)
    assert fault_code_hex(UNCLASSIFIED_REASON) == "EBFF"
    assert fault_code_hex("clear_removes_permanent_dtc") == "EB11"
    assert fault_code_hex("permanent_read_list_missing") == "EB1D"
    assert set(FAULT_DOMAINS.values()) <= set(DOMAIN_ORDER)
    assert len(DOMAIN_ORDER) == 8
    for key in FAULT_REASONS:
        assert FAULT_LABELS[key]


def test_fault_switches_and_scenarios() -> None:
    assert len(FAULT_SWITCHES) == 14
    assert len(M.SCENARIOS) == 14
    assert len(TARGET_KEYS) == 13
    assert len(LIMITATION_KEYS) == 1
    assert {s.switch for s in M.SCENARIOS} == set(FAULT_SWITCHES)
    for spec in M.SCENARIOS:
        if spec.limitation:
            assert spec.expected_reasons == ()
            assert spec.expected_domains == ()
        else:
            assert len(spec.expected_reasons) == 1
            reason = spec.expected_reasons[0]
            assert reason in FAULT_REASONS
            assert spec.expected_domains == (FAULT_DOMAINS[reason],)
            assert spec.first_mark and spec.last_mark


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def test_request_encoders() -> None:
    assert req_session() == b"\x10\x03"
    assert req_session(SESSION_DEFAULT) == b"\x10\x01"
    assert req_reset() == b"\x11\x01"
    assert req_clear() == b"\x14\xFF\xFF\xFF"
    assert req_clear(0x000000) == b"\x14\x00\x00\x00"
    assert req_tester_present() == b"\x3E\x00"
    assert req_read_did() == b"\x22\xF1\xF2"
    assert req_read_did(DID_BACKUP_STATUS) == b"\x22\xF1\xF2"
    assert req_read_count(0x08) == b"\x19\x01\x08"
    assert req_read_mask(0xFF) == b"\x19\x02\xFF"
    assert req_read_supported() == b"\x19\x0A"
    assert req_read_permanent() == b"\x19\x15"
    assert req_read_severity(DTC_P0101) == b"\x19\x09\x01\x01\x00"
    assert req_read_ext(DTC_P0300) == b"\x19\x06\x03\x00\x00\x01"
    assert req_read_snapshot(DTC_P0420) == b"\x19\x04\x04\x20\x00\x01"


def test_warmstats_qualified_and_failed() -> None:
    assert WARM_Q.qualified
    assert WARM_Q.failed == ()
    assert not WARM_NQ_RISE.qualified
    assert WARM_NQ_RISE.failed == ("rise",)
    assert WARM_NQ_RUNTIME.failed == ("runtime",)
    assert WARM_NQ_DIST.failed == ("distance",)
    assert "OK" in WARM_Q.label()
    assert "NG" in WARM_NQ_RISE.label()
    assert WARMUP_MIN_RISE_C == 22
    assert WARMUP_MIN_RUNTIME_MS == 1800
    assert WARMUP_MIN_DISTANCE_M == 800
    boundary = WarmStats(
        1, 20, WARMUP_MIN_RISE_C, WARMUP_MIN_RUNTIME_MS,
        WARMUP_MIN_DISTANCE_M,
    )
    assert boundary.qualified


# ── ECU 기본 동작 ────────────────────────────────────────────────────────────


def test_ecu_initial_state() -> None:
    ecu = make_ecu()
    assert ecu.session == SESSION_DEFAULT
    assert ecu.cycle == 0
    assert ecu.perm_order == []
    assert ecu.wear == 0 and ecu.commits == 0
    for dtc in DTC_ORDER:
        rec = ecu.records[dtc]
        assert rec.status == STATUS_INITIAL
        assert rec.occurrence == 0
        assert rec.aging == 0
        assert rec.snapshot is None
    assert req(ecu, req_read_permanent()) == b"\x59\x15\xFF"
    assert req(ecu, req_read_did()) == b"\x62\xF1\xF2\x00\x03\x00\x00"


def test_fail_sets_pending() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    rec = ecu.records[DTC_P0101]
    assert rec.status == 0x27
    assert rec.occurrence == 1
    assert rec.snapshot == snapshot_for(BASE_SEED, DTC_P0101)
    assert rec.failed_this_cycle
    assert rec.aging == 0
    active = max(ecu.nvm.banks[DTC_P0101], key=lambda b: b.gen)
    assert (active.gen, active.aging) == (1, 0)
    assert active.valid(DTC_P0101)
    assert ecu.fail_events == 1


def test_pass_clears_failed_bits() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    stim(ecu, "monitor", DTC_P0101, "pass")
    rec = ecu.records[DTC_P0101]
    assert rec.status == 0x24
    assert not (rec.status & STATUS_TEST_FAILED)
    assert not (rec.status & STATUS_NOT_COMPLETED_THIS_CYCLE)
    assert ecu.pass_events == 1


def test_power_off_clears_pending_after_clean_cycle() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    stim(ecu, "monitor", DTC_P0101, "pass")
    stim(ecu, "power_off")
    assert ecu.records[DTC_P0101].status & STATUS_PENDING
    assert "P0101" not in [
        dtc_name(d) for d in ecu.perm_order
    ]
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "pass")
    stim(ecu, "power_off")
    assert not (ecu.records[DTC_P0101].status & STATUS_PENDING)


def test_confirmed_on_second_fail() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    assert ecu.records[DTC_P0101].status == 0x64
    stim(ecu, "monitor", DTC_P0101, "fail")
    rec = ecu.records[DTC_P0101]
    assert rec.status == 0x2F
    assert rec.status & STATUS_CONFIRMED
    assert not (rec.status & STATUS_PERMANENT)
    assert rec.occurrence == 2
    assert ecu.promotions == 0


def test_promote_permanent_at_power_off() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    rec = ecu.records[DTC_P0101]
    assert rec.status == 0xEC
    assert rec.status & STATUS_PERMANENT
    assert ecu.perm_order == [DTC_P0101]
    assert ecu.promotions == 1
    assert req(ecu, req_read_permanent()) == (
        b"\x59\x15\xFF\x01\x01\x00\xEC"
    )
    assert req(ecu, req_read_did()) == b"\x62\xF1\xF2\x01\x02\x02\x00"


def test_clear_keeps_permanent() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    assert req(ecu, req_clear()) == b"\x54"
    rec = ecu.records[DTC_P0101]
    assert rec.status == STATUS_PERMANENT
    assert rec.occurrence == 0
    assert rec.snapshot is None
    assert ecu.perm_order == [DTC_P0101]
    assert req(ecu, req_read_permanent()) == (
        b"\x59\x15\xFF\x01\x01\x00\x80"
    )
    assert req(ecu, req_read_snapshot(DTC_P0101)) == b"\x7F\x19\x31"
    assert ecu.clears == 1


def test_clear_resets_non_permanent() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0300, "fail")
    assert req(ecu, req_clear()) == b"\x54"
    rec = ecu.records[DTC_P0300]
    assert rec.status == STATUS_INITIAL
    assert rec.occurrence == 0
    assert rec.snapshot is None
    assert ecu.perm_order == []


def test_read_supported_format() -> None:
    ecu = make_ecu()
    resp = req(ecu, req_read_supported())
    assert resp[:3] == b"\x59\x0A\xFF"
    assert len(resp) == 3 + 5 * 4
    assert resp[3:7] == b"\x01\x01\x00\x50"
    assert resp[-4:] == b"\x01\x71\x00\x50"


def test_read_severity_format() -> None:
    ecu = make_ecu()
    assert req(ecu, req_read_severity(DTC_P0101)) == (
        b"\x59\x09\x20\x1A\x01\x01\x00\x50"
    )
    assert req(ecu, req_read_severity(DTC_P0300)) == (
        b"\x59\x09\x40\x1B\x03\x00\x00\x50"
    )
    assert req(ecu, req_read_severity(DTC_P0420)) == (
        b"\x59\x09\x20\x21\x04\x20\x00\x50"
    )


def test_read_ext_format() -> None:
    ecu = make_ecu()
    assert req(ecu, req_read_ext(DTC_P0101)) == (
        b"\x59\x06\x01\x01\x00\x50\x01\x00\x00\x00\x00"
    )
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    resp = req(ecu, req_read_ext(DTC_P0101))
    assert resp[:2] == b"\x59\x06"
    assert resp[5] == 0x27
    assert resp[6] == 0x01
    assert resp[7] == 0x01
    assert resp[8] == 0x00
    assert resp[9] == 0x00
    assert resp[10] == 0x01


def test_read_mask_and_count() -> None:
    ecu = make_ecu()
    assert req(ecu, req_read_count(0x04)) == b"\x59\x01\xFF\x00\x00"
    assert req(ecu, req_read_mask(0x04)) == b"\x59\x02\xFF"
    arm_permanent(ecu, DTC_P0101)
    assert req(ecu, req_read_count(0x08)) == b"\x59\x01\xFF\x00\x01"
    mask = req(ecu, req_read_mask(0x08))
    assert mask == b"\x59\x02\xFF\x01\x01\x00\xEC"
    assert req(ecu, req_read_count(0xFF)) == b"\x59\x01\xFF\x00\x05"


def test_read_snapshot_record() -> None:
    ecu = make_ecu()
    assert req(ecu, req_read_snapshot(DTC_P0101)) == b"\x7F\x19\x31"
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    resp = req(ecu, req_read_snapshot(DTC_P0101))
    assert resp[:6] == b"\x59\x04\x01\x01\x00\x27"
    assert resp[6] == 0x01
    assert resp[7:] == snapshot_for(BASE_SEED, DTC_P0101)


def test_nrc_matrix() -> None:
    ecu = make_ecu()
    assert req(ecu, b"\x19\x07") == b"\x7F\x19\x12"
    assert req(ecu, b"\x19\x06\x01\x01\x00") == b"\x7F\x19\x13"
    assert req(ecu, b"\x19\x09\x09\x09\x09") == b"\x7F\x19\x31"
    assert req(ecu, b"\x22\xF1\x90") == b"\x7F\x22\x31"
    assert req(ecu, b"\x2E\xF1\x90\x00") == b"\x7F\x2E\x11"
    assert req(ecu, b"\x14\x00\x00\x00") == b"\x7F\x14\x31"
    assert req(ecu, b"\x11\x02") == b"\x7F\x11\x12"
    assert req(ecu, b"\x19\x06\x01\x01\x00\x02") == b"\x7F\x19\x31"
    assert req(ecu, b"\x10\x02") == b"\x7F\x10\x12"
    assert req(ecu, b"\x3E\x01") == b"\x7F\x3E\x12"
    assert req(ecu, b"\x14\xFF\xFF") == b"\x7F\x14\x13"
    assert req(ecu, b"\x19") == b"\x7F\x19\x13"
    assert ecu.negatives >= 12


def test_session_and_tester_present() -> None:
    ecu = make_ecu()
    assert req(ecu, req_session(SESSION_EXTENDED)) == b"\x50\x03"
    assert ecu.session == SESSION_EXTENDED
    assert req(ecu, req_session(SESSION_DEFAULT)) == b"\x50\x01"
    assert ecu.session == SESSION_DEFAULT
    assert req(ecu, req_tester_present()) == b"\x7E\x00"


# ── 에이징 · 워밍업 · 해제 · 재발 ───────────────────────────────────────────


def test_warm_requires_completed_pass() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    # power_on 직후(시험 미완료 TNCTOC 0x40)에는 워밍업해도 에이징하지 않는다.
    assert ecu.records[DTC_P0101].status & STATUS_NOT_COMPLETED_THIS_CYCLE
    stim(ecu, "warm", warm=WARM_Q)
    assert ecu.records[DTC_P0101].aging == 0


def test_warm_qualified_increments_and_commits() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    before_gen = max(b.gen for b in ecu.nvm.banks[DTC_P0101])
    age_once(ecu, DTC_P0101)
    rec = ecu.records[DTC_P0101]
    assert rec.aging == 1
    assert rec.warm_cycles == 1
    after = ecu.nvm.banks[DTC_P0101]
    active = max(after, key=lambda b: b.gen)
    assert active.gen == before_gen + 1
    assert active.aging == 1
    assert active.valid(DTC_P0101)
    assert ecu.qualified_warm_events == 1


@pytest.mark.parametrize(
    "warm", [WARM_NQ_RISE, WARM_NQ_RUNTIME, WARM_NQ_DIST]
)
def test_warm_unqualified_does_not_age(warm: WarmStats) -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    stim(ecu, "monitor", DTC_P0101, "pass")
    stim(ecu, "warm", warm=warm)
    assert ecu.records[DTC_P0101].aging == 0
    assert ecu.records[DTC_P0101].warm_cycles == 0
    assert ecu.heals == 0


def test_heal_at_threshold() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    for i in range(AGING_THRESHOLD):
        age_once(ecu, DTC_P0101)
        if i < AGING_THRESHOLD - 1:
            assert ecu.records[DTC_P0101].aging == i + 1
            stim(ecu, "power_off")
            stim(ecu, "power_on")
    rec = ecu.records[DTC_P0101]
    assert rec.status == STATUS_INITIAL
    assert rec.aging == 0
    assert rec.occurrence == 0
    assert rec.snapshot is None
    assert ecu.perm_order == []
    assert ecu.heals == 1
    assert req(ecu, req_read_permanent()) == b"\x59\x15\xFF"


def test_recurrence_resets_aging() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].aging == 1
    stim(ecu, "monitor", DTC_P0101, "fail")
    rec = ecu.records[DTC_P0101]
    assert rec.aging == 0
    active = max(ecu.nvm.banks[DTC_P0101], key=lambda b: b.gen)
    assert active.aging == 0
    assert rec.status == 0xAF
    assert rec.status & STATUS_PERMANENT
    assert rec.status & STATUS_PENDING
    assert rec.occurrence == 3


def test_pending_not_aged_by_reference() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0562, "fail")
    stim(ecu, "monitor", DTC_P0562, "pass")
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0562, "pass")
    stim(ecu, "warm", warm=WARM_Q)
    assert ecu.records[DTC_P0562].aging == 0
    stim(ecu, "power_off")
    assert not (ecu.records[DTC_P0562].status & STATUS_PENDING)
    assert ecu.records[DTC_P0562].status == STATUS_FAILED_SINCE_CLEAR


def test_slots_full_defers_promotion() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    arm_permanent(ecu, DTC_P0300)
    arm_permanent(ecu, DTC_P0420)
    assert len(ecu.perm_order) == PERM_SLOTS == 3
    arm_permanent(ecu, DTC_P0562)
    rec = ecu.records[DTC_P0562]
    assert rec.status & STATUS_CONFIRMED
    assert not (rec.status & STATUS_PERMANENT)
    assert ecu.perm_order == [DTC_P0101, DTC_P0300, DTC_P0420]
    assert ecu.deferred_promotions >= 1
    assert ecu.evictions == 0


def test_reset_preserves_permanent_and_aging() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "pass")
    resp = req(ecu, req_reset())
    assert resp == b"\x51\x01"
    assert ecu.perm_order == [DTC_P0101]
    assert ecu.records[DTC_P0101].aging == 1
    assert ecu.records[DTC_P0101].status & STATUS_PERMANENT
    assert ecu.records[DTC_P0101].occurrence == 2
    assert ecu.resets == 1


def test_reset_reload_clears_failed_this_cycle() -> None:
    ecu = make_ecu()
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    assert ecu.records[DTC_P0101].failed_this_cycle
    req(ecu, req_reset())
    assert not ecu.records[DTC_P0101].failed_this_cycle


def test_corrupt_active_bank_falls_back_to_older() -> None:
    ecu = make_ecu()
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "pass")
    stim(ecu, "warm", warm=WARM_Q)
    assert ecu.records[DTC_P0101].aging == 2
    stim(ecu, "nvm_corrupt", DTC_P0101)
    banks = ecu.nvm.banks[DTC_P0101]
    newest = max(banks, key=lambda b: b.gen)
    assert newest.aging == 2 ^ 0x5A
    assert not newest.valid(DTC_P0101)
    req(ecu, req_reset())
    assert ecu.records[DTC_P0101].aging == 1
    assert ecu.corruptions == 1


def test_unknown_event_kind_returns_none() -> None:
    ecu = make_ecu()
    assert ecu.handle(Event(t=0, kind="no_such_kind")) is None


def test_copy_from_converges_state() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"clear_clears_permanent"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    req(ref, req_clear())
    req(flt, req_clear())
    assert ref.perm_order == [DTC_P0101]
    assert flt.perm_order == []
    flt.copy_from(ref)
    assert flt.view().state_key() == ref.view().state_key()
    assert flt.perm_order == [DTC_P0101]


# ── 결함 스위치 14종 ─────────────────────────────────────────────────────────


def test_fault_clear_clears_permanent() -> None:
    ecu = make_ecu(frozenset({"clear_clears_permanent"}))
    arm_permanent(ecu, DTC_P0101)
    assert req(ecu, req_clear()) == b"\x54"
    assert ecu.perm_order == []
    assert ecu.records[DTC_P0101].status == STATUS_INITIAL


def test_fault_warmup_ignores_qualification() -> None:
    ecu = make_ecu(frozenset({"warmup_ignores_qualification"}))
    arm_permanent(ecu, DTC_P0101)
    stim(ecu, "monitor", DTC_P0101, "pass")
    stim(ecu, "warm", warm=WARM_NQ_RISE)
    assert ecu.records[DTC_P0101].aging == 1


def test_fault_warm_double_increment() -> None:
    ecu = make_ecu(frozenset({"warm_double_increment"}))
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].aging == 2
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].status == STATUS_INITIAL
    assert ecu.heals == 1


def test_fault_deferred_commit_no_nvm() -> None:
    ecu = make_ecu(frozenset({"deferred_commit_no_nvm"}))
    arm_permanent(ecu, DTC_P0101)
    before = [Bank(b.gen, b.aging, b.crc) for b in
              ecu.nvm.banks[DTC_P0101]]
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].aging == 1
    after = ecu.nvm.banks[DTC_P0101]
    assert [(b.gen, b.aging) for b in after] == [
        (b.gen, b.aging) for b in before
    ]
    req(ecu, req_reset())
    assert ecu.records[DTC_P0101].aging == 0


def test_fault_boot_ignores_crc() -> None:
    ecu = make_ecu(frozenset({"boot_ignores_crc"}))
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    stim(ecu, "nvm_corrupt", DTC_P0101)
    req(ecu, req_reset())
    assert ecu.records[DTC_P0101].aging == 1 ^ 0x5A


def test_fault_boot_picks_oldest_bank() -> None:
    ecu = make_ecu(frozenset({"boot_picks_oldest_bank"}))
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].aging == 2
    req(ecu, req_reset())
    assert ecu.records[DTC_P0101].aging == 1


def test_fault_promotion_skipped() -> None:
    ecu = make_ecu(frozenset({"promotion_skipped"}))
    arm_permanent(ecu, DTC_P0101)
    rec = ecu.records[DTC_P0101]
    assert rec.status & STATUS_CONFIRMED
    assert not (rec.status & STATUS_PERMANENT)
    assert ecu.perm_order == []
    assert ecu.promotions == 1


def test_fault_pending_aging() -> None:
    ecu = make_ecu(frozenset({"pending_aging"}))
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0562, "fail")
    stim(ecu, "monitor", DTC_P0562, "pass")
    stim(ecu, "power_off")
    for i in range(3):
        stim(ecu, "power_on")
        stim(ecu, "monitor", DTC_P0562, "pass")
        stim(ecu, "warm", warm=WARM_Q)
        if i < 2:
            stim(ecu, "power_off")
    rec = ecu.records[DTC_P0562]
    assert ecu.heals == 1
    assert rec.status == STATUS_INITIAL
    assert rec.aging == 0


def test_fault_pending_aging_keeps_pending_before_heal() -> None:
    ecu = make_ecu(frozenset({"pending_aging"}))
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0562, "fail")
    stim(ecu, "monitor", DTC_P0562, "pass")
    stim(ecu, "power_off")
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0562, "pass")
    stim(ecu, "warm", warm=WARM_Q)
    assert ecu.records[DTC_P0562].aging == 1
    stim(ecu, "power_off")
    assert ecu.records[DTC_P0562].status & STATUS_PENDING
    assert req(ecu, req_read_ext(DTC_P0562))[5] & STATUS_PENDING


def test_fault_ext_status_drops_permanent() -> None:
    ecu = make_ecu(frozenset({"ext_status_drops_permanent"}))
    arm_permanent(ecu, DTC_P0101)
    rec = ecu.records[DTC_P0101]
    assert rec.status == 0xEC
    ext = req(ecu, req_read_ext(DTC_P0101))
    assert ext[5] == 0x6C
    assert req(ecu, req_read_permanent())[-1] == 0xEC
    assert req(ecu, req_read_severity(DTC_P0101))[-1] == 0xEC


def test_fault_fail_keeps_aging() -> None:
    ecu = make_ecu(frozenset({"fail_keeps_aging"}))
    arm_permanent(ecu, DTC_P0101)
    age_once(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].aging == 1
    stim(ecu, "monitor", DTC_P0101, "fail")
    assert ecu.records[DTC_P0101].aging == 1
    active = max(ecu.nvm.banks[DTC_P0101], key=lambda b: b.gen)
    assert active.aging == 1


def test_fault_slot_evict_oldest() -> None:
    ecu = make_ecu(frozenset({"slot_evict_oldest"}))
    arm_permanent(ecu, DTC_P0101)
    arm_permanent(ecu, DTC_P0300)
    arm_permanent(ecu, DTC_P0420)
    arm_permanent(ecu, DTC_P0562)
    assert ecu.perm_order == [DTC_P0300, DTC_P0420, DTC_P0562]
    assert ecu.evictions == 1
    evicted = ecu.records[DTC_P0101]
    assert not (evicted.status & STATUS_PERMANENT)
    assert req(ecu, req_read_permanent())[:3] == b"\x59\x15\xFF"
    listed = req(ecu, req_read_permanent())
    assert b"\x01\x01\x00" not in listed
    assert b"\x05\x62\x00" in listed


def test_fault_reset_drops_permanent() -> None:
    ecu = make_ecu(frozenset({"reset_drops_permanent"}))
    arm_permanent(ecu, DTC_P0101)
    assert ecu.records[DTC_P0101].status & STATUS_PERMANENT
    assert ecu.perm_order == [DTC_P0101]
    assert not (ecu.nvm.status[DTC_P0101] & STATUS_PERMANENT)
    req(ecu, req_reset())
    assert ecu.perm_order == []
    assert not (ecu.records[DTC_P0101].status & STATUS_PERMANENT)


def test_fault_perm_list_omits_first() -> None:
    ecu = make_ecu(frozenset({"perm_list_omits_first"}))
    arm_permanent(ecu, DTC_P0101)
    arm_permanent(ecu, DTC_P0300)
    listed = req(ecu, req_read_permanent())
    assert listed == b"\x59\x15\xFF\x03\x00\x00\xEC"
    assert ecu.perm_order == [DTC_P0101, DTC_P0300]


def test_fault_nvm_wear_x4() -> None:
    ecu = make_ecu(frozenset({"nvm_wear_x4"}))
    stim(ecu, "power_on")
    stim(ecu, "monitor", DTC_P0101, "fail")
    assert ecu.wear == ecu.commits * NVM_WEAR_MULTIPLIER
    assert ecu.wear > 0
    assert NVM_WRITE_BUDGET > 112
    assert NVM_WRITE_BUDGET < 112 * NVM_WEAR_MULTIPLIER


# ── 불일치 분류 · 감독관 ─────────────────────────────────────────────────────


def _views(
    fault_switch: str | None, script: Any
) -> tuple[Any, Any]:
    ref = make_ecu()
    faults = frozenset({fault_switch}) if fault_switch else EMPTY_FAULTS
    flt = make_ecu(faults)
    script(ref, False)
    script(flt, True)
    return ref.view(), flt.view()


def test_classify_green_when_equal() -> None:
    ref = make_ecu()
    flt = make_ecu()
    assert classify_mismatch(
        "read_supported", ref.view(), flt.view(), b"\x59", b"\x59",
        last_state_event="pass", last_warm_qualified=True,
    ) == []


def test_classify_response_only_permanent_list() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"perm_list_omits_first"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    out = classify_mismatch(
        "read_permanent", ref.view(), flt.view(),
        b"\x59\x15\xFF\x01\x01\x00\xEC", b"\x59\x15\xFF",
        last_state_event="pass", last_warm_qualified=True,
    )
    assert out == ["permanent_read_list_missing"]


def test_classify_response_only_status_byte() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"ext_status_drops_permanent"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    out = classify_mismatch(
        "read_ext", ref.view(), flt.view(),
        b"\x59\x06\x01\x01\x00\xEC\x01\x02\x00\x00\x02",
        b"\x59\x06\x01\x01\x00\x6C\x01\x02\x00\x00\x02",
        last_state_event="pass", last_warm_qualified=True,
    )
    assert out == ["snapshot_status_bit_mismatch"]


def test_classify_response_only_gen_byte() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"deferred_commit_no_nvm"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    age_once(ref, DTC_P0101)
    age_once(flt, DTC_P0101)
    ref_gen = max(ref.nvm.banks[DTC_P0101],
                  key=lambda b: b.gen).gen
    flt_gen = max(flt.nvm.banks[DTC_P0101],
                  key=lambda b: b.gen).gen
    out = classify_mismatch(
        "read_ext", ref.view(), flt.view(),
        bytes([0x59, 0x06, 1, 1, 0, 0x80, 1, 2, 1, 1, ref_gen]),
        bytes([0x59, 0x06, 1, 1, 0, 0x80, 1, 2, 1, 1, flt_gen]),
        last_state_event="pass", last_warm_qualified=True,
    )
    assert ref_gen == 3
    assert flt_gen == 2
    assert out == ["nvm_commit_lost_on_reset"]


def test_classify_reset_commit_lost() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"deferred_commit_no_nvm"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    age_once(ref, DTC_P0101)
    age_once(flt, DTC_P0101)
    req(ref, req_reset())
    req(flt, req_reset())
    out = classify_mismatch(
        "reset", ref.view(), flt.view(), b"", b"",
        last_state_event="reset", last_warm_qualified=True,
    )
    assert out == ["nvm_commit_lost_on_reset"]


def test_classify_reset_crc_failure() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"boot_ignores_crc"}))
    for ecu in (ref, flt):
        arm_permanent(ecu, DTC_P0101)
        age_once(ecu, DTC_P0101)
        stim(ecu, "nvm_corrupt", DTC_P0101)
        req(ecu, req_reset())
    out = classify_mismatch(
        "reset", ref.view(), flt.view(), b"", b"",
        last_state_event="reset", last_warm_qualified=True,
    )
    assert out == ["backup_crc_recovery_failed"]


def test_classify_reset_stale_restored() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"boot_picks_oldest_bank"}))
    for ecu in (ref, flt):
        arm_permanent(ecu, DTC_P0101)
        age_once(ecu, DTC_P0101)
        stim(ecu, "power_off")
        stim(ecu, "power_on")
        age_once(ecu, DTC_P0101)
        req(ecu, req_reset())
    out = classify_mismatch(
        "reset", ref.view(), flt.view(), b"", b"",
        last_state_event="reset", last_warm_qualified=True,
    )
    assert out == ["aging_backup_stale_restored"]


def test_classify_clear_permanent_removed() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"clear_clears_permanent"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    req(ref, req_clear())
    req(flt, req_clear())
    out = classify_mismatch(
        "clear", ref.view(), flt.view(), b"\x54", b"\x54",
        last_state_event="clear", last_warm_qualified=True,
    )
    assert out == ["clear_removes_permanent_dtc"]


def test_classify_promotion_missing() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"promotion_skipped"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    out = classify_mismatch(
        "promote", ref.view(), flt.view(), b"", b"",
        last_state_event="promote", last_warm_qualified=True,
    )
    assert out == ["confirmed_permanent_promotion_missing"]


def test_classify_slot_eviction() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"slot_evict_oldest"}))
    for ecu in (ref, flt):
        arm_permanent(ecu, DTC_P0101)
        arm_permanent(ecu, DTC_P0300)
        arm_permanent(ecu, DTC_P0420)
    arm_permanent(ref, DTC_P0562)
    arm_permanent(flt, DTC_P0562)
    out = classify_mismatch(
        "promote", ref.view(), flt.view(), b"", b"",
        last_state_event="promote", last_warm_qualified=True,
    )
    assert out == ["permanent_slot_eviction"]


def test_classify_reset_permanent_lost() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"reset_drops_permanent"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    req(ref, req_reset())
    req(flt, req_reset())
    out = classify_mismatch(
        "reset", ref.view(), flt.view(), b"", b"",
        last_state_event="reset", last_warm_qualified=True,
    )
    assert out == ["permanent_lost_after_reset"]


def test_classify_recurrence() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"fail_keeps_aging"}))
    for ecu in (ref, flt):
        arm_permanent(ecu, DTC_P0101)
        age_once(ecu, DTC_P0101)
        stim(ecu, "monitor", DTC_P0101, "fail")
    out = classify_mismatch(
        "fail", ref.view(), flt.view(), b"", b"",
        last_state_event="fail", last_warm_qualified=True,
    )
    assert out == ["aging_not_reset_on_recurrence"]


def test_classify_warm_insufficient_and_double() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"warmup_ignores_qualification"}))
    for ecu in (ref, flt):
        arm_permanent(ecu, DTC_P0300)
        stim(ecu, "monitor", DTC_P0300, "pass")
        stim(ecu, "warm", warm=WARM_NQ_RISE)
    out = classify_mismatch(
        "warm", ref.view(), flt.view(), b"", b"",
        last_state_event="warm", last_warm_qualified=False,
    )
    assert out == ["warmup_insufficient_clears_permanent"]

    ref2 = make_ecu()
    flt2 = make_ecu(frozenset({"warm_double_increment"}))
    for ecu in (ref2, flt2):
        arm_permanent(ecu, DTC_P0300)
        age_once(ecu, DTC_P0300)
    out2 = classify_mismatch(
        "warm", ref2.view(), flt2.view(), b"", b"",
        last_state_event="warm", last_warm_qualified=True,
    )
    assert out2 == ["warmup_counter_double_increment"]


def test_classify_pending_early_aging() -> None:
    ref = make_ecu()
    flt = make_ecu(frozenset({"pending_aging"}))
    for ecu in (ref, flt):
        stim(ecu, "power_on")
        stim(ecu, "monitor", DTC_P0562, "fail")
        stim(ecu, "monitor", DTC_P0562, "pass")
        stim(ecu, "power_off")
        stim(ecu, "power_on")
        stim(ecu, "monitor", DTC_P0562, "pass")
        stim(ecu, "warm", warm=WARM_Q)
    out = classify_mismatch(
        "warm", ref.view(), flt.view(), b"", b"",
        last_state_event="warm", last_warm_qualified=True,
    )
    assert out == ["pending_early_aging"]


def test_monitor_flags_and_clears_on_converged() -> None:
    mon = ControlMonitor()
    ref = make_ecu()
    flt = make_ecu(frozenset({"clear_clears_permanent"}))
    arm_permanent(ref, DTC_P0101)
    arm_permanent(flt, DTC_P0101)
    mon.note("pass")
    assert mon.checkpoint(
        0, "read_permanent", ref=ref.view(), flt=flt.view(),
        ref_resp=b"\x59", flt_resp=b"\x59", converged=True,
    ) == []
    mon.note("clear")
    req(ref, req_clear())
    req(flt, req_clear())
    out = mon.checkpoint(
        80, "clear", ref=ref.view(), flt=flt.view(),
        ref_resp=b"\x54", flt_resp=b"\x54", converged=False,
    )
    assert out == ["clear_removes_permanent_dtc"]
    assert mon.active_reason == "clear_removes_permanent_dtc"
    assert mon.active_domains() == ("CLEAR",)
    # 상태가 갈린 동안에는 같은 사유로 계속 래치한다.
    out2 = mon.checkpoint(
        160, "read_permanent", ref=ref.view(), flt=flt.view(),
        ref_resp=b"\x59\x15\xFF\x01\x01\x00\x80", flt_resp=b"\x59\x15\xFF",
        converged=False,
    )
    assert out2 == ["clear_removes_permanent_dtc"]
    assert mon.fault_counts["clear_removes_permanent_dtc"] == 2
    # 수렴하면 래치가 풀린다.
    flt.copy_from(ref)
    mon.checkpoint(
        240, "read_permanent", ref=ref.view(), flt=flt.view(),
        ref_resp=b"\x59\x15\xFF", flt_resp=b"\x59\x15\xFF",
        converged=True,
    )
    assert mon.latched == {}
    assert mon.active_reason is None
    assert mon.latched_cleared_t == 240


def test_monitor_unclassified_sentinel() -> None:
    mon = ControlMonitor()
    ref = make_ecu()
    flt = make_ecu()
    flt.records[DTC_P0101].status = 0x01
    out = mon.checkpoint(
        0, "read_supported", ref=ref.view(), flt=flt.view(),
        ref_resp=b"\x59", flt_resp=b"\x59", converged=False,
    )
    assert out == [UNCLASSIFIED_REASON]
    assert mon.fault_counts == {UNCLASSIFIED_REASON: 1}


def test_monitor_note_state_events_only() -> None:
    mon = ControlMonitor()
    mon.note("pass")
    assert mon.last_state_event == "pass"
    mon.note("power_on")
    assert mon.last_state_event == "pass"
    mon.note("read_ext")
    assert mon.last_state_event == "pass"
    mon.note("warm", warm_qualified=True)
    assert mon.last_state_event == "warm"
    assert mon.last_warm_qualified is True
    mon.note("reset")
    assert mon.last_state_event == "reset"
    assert mon.last_warm_qualified is True


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"", "empty"),
        (b"\x10\x03", "session"),
        (b"\x11\x01", "reset"),
        (b"\x14\xFF\xFF\xFF", "clear"),
        (b"\x3E\x00", "tester_present"),
        (b"\x22\xF1\xF2", "read_did"),
        (b"\x19\x01\x08", "read_count"),
        (b"\x19\x02\xFF", "read_mask"),
        (b"\x19\x04\x01\x01\x00\x01", "read_snapshot"),
        (b"\x19\x06\x01\x01\x00\x01", "read_ext"),
        (b"\x19\x09\x01\x01\x00", "read_severity"),
        (b"\x19\x0A", "read_supported"),
        (b"\x19\x15", "read_permanent"),
        (b"\x19\x07", "read_unknown"),
        (b"\x19", "read_bad"),
        (b"\x2E\xF1\x90", "unknown_service"),
    ],
)
def test_request_ctx(data: bytes, expected: str) -> None:
    assert request_ctx(data) == expected


# ── 시뮬레이션·스케줄 ────────────────────────────────────────────────────────


def test_schedule_shape() -> None:
    sched = M._BASE_SCHEDULE
    assert len(sched.steps) == 243
    assert sched.end_ms == 19440
    assert len(sched.phases) == 14
    assert list(sched.phases) == list(M.ALL_PHASES)
    assert sched.steps[0].t == 0
    assert [s.t for s in sched.steps] == [
        80 * i for i in range(243)
    ]
    prev_end = 0
    for name in M.ALL_PHASES:
        start, end = sched.phases[name]
        assert start < end
        assert start == prev_end
        prev_end = end
    assert prev_end == sched.end_ms


def test_schedule_step_kinds() -> None:
    sched = M._BASE_SCHEDULE
    kinds: dict[str, int] = {}
    for s in sched.steps:
        kinds[s.kind] = kinds.get(s.kind, 0) + 1
    assert kinds["power_on"] == 54
    assert kinds["power_off"] == 49
    assert kinds["request"] == 75
    assert kinds["monitor"] == 41
    assert kinds["warm"] == 23
    assert kinds["nvm_corrupt"] == 1


def test_schedule_marks_and_windows() -> None:
    sched = M._BASE_SCHEDULE
    for spec in M.SCENARIOS:
        if spec.limitation:
            w = M.fault_window(spec, sched)
            assert w == (0, sched.end_ms + 1)
            continue
        assert spec.first_mark in sched.marks
        assert spec.last_mark in sched.marks
        start, end = M.fault_window(spec, sched)
        assert start < end
        assert 0 <= start < end <= sched.end_ms + 1
        assert sched.marks[spec.first_mark] - start == 80
        assert sched.marks[spec.last_mark] + 10 == end
    windows = {
        spec.key: M.fault_window(spec, sched)
        for spec in M.SCENARIOS
    }
    assert windows["clear_removes_permanent_dtc"] == (3760, 3850)
    assert windows["nvm_commit_lost_on_reset"] == (7440, 7690)
    assert windows["permanent_lost_after_reset"] == (17520, 17930)
    # 결함 창은 겹치지 않는다(한 번에 한 시나리오).
    spans = sorted(
        w for k, w in windows.items()
        if k != "nvm_write_wear_unobservable"
    )
    for (_a_start, a_end), (b_start, _b_end) in zip(
        spans, spans[1:], strict=False
    ):
        assert a_end < b_start


def test_normal_phase_mapping() -> None:
    assert M.NORMAL_FAMILIES == (
        "normal_full_lifecycle",
        "normal_clear_reset_boundary",
        "normal_warmup_backup_aging",
    )
    covered: list[str] = []
    for fam in M.NORMAL_FAMILIES:
        covered.extend(M.NORMAL_PHASES[fam])
    assert set(covered) == set(M.ALL_PHASES)
    assert M.NORMAL_PHASES["normal_full_lifecycle"] == M.ALL_PHASES
    assert M.NORMAL_PHASES["normal_clear_reset_boundary"] == (
        "nominal_promotion", "clear_boundary",
    )
    assert len(M.NORMAL_PHASES["normal_warmup_backup_aging"]) == 6
    for fam in M.NORMAL_FAMILIES:
        assert set(M.NORMAL_PHASES[fam]) <= set(M.ALL_PHASES)


def test_wilson_interval_pct_values() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 2800) == (0.0, 0.137)
    assert M.wilson_interval_pct(2600, 2600) == (99.8525, 100.0)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 200) == 1.8845


def test_median_and_stats() -> None:
    assert M.median([3, 1, 2]) == 2.0
    assert M.median([4, 1, 2, 3]) == 2.5
    assert M.median([]) == 0.0
    assert M._stats([None, None]) is None
    assert M._stats([5, 1, 3]) == {"min": 1.0, "median": 3.0, "max": 5.0}


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIOS])
def test_single_scenario_expected_reason(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert tuple(raw["seen_reasons"]) == tuple(sorted(spec.expected_reasons))
    assert raw["state_converged_end"] is True
    if spec.limitation:
        assert raw["event_count"] == 0
        assert raw["wear_flt"] == raw["wear_ref"] * NVM_WEAR_MULTIPLIER
        assert raw["wear_over_budget_flt"] is True
        assert raw["wear_over_budget_ref"] is False
    else:
        assert raw["event_count"] > 0
        assert raw["first_event_time_ms"] is not None
        assert raw["recovered"] is True
        assert raw["affected_domains"] == list(spec.expected_domains)
        assert raw["fault_start_ms"] <= raw["first_event_time_ms"]
        control = M._simulate(spec, seed, inject=False)
        assert control["seen_reasons"] == []
        assert control["event_count"] == 0


def test_replay_digest_deterministic() -> None:
    seed = M._trial_seed(BASE_SEED, 0, 0)
    spec = M.SCENARIO_BY_KEY["clear_removes_permanent_dtc"]
    a = M._simulate(spec, seed, inject=True)
    b = M._simulate(spec, seed, inject=True)
    assert a["state_digest_end"] == b["state_digest_end"]
    assert a["state_digest_end"] == "69df55fc9e2faa55"


def test_build_vectors_shape() -> None:
    vec = M.build_vectors()
    for key in (
        "policy", "seeds", "results", "phases", "probe_vectors",
        "reasons", "reasons_by_domain", "trace", "replay",
    ):
        assert key in vec
    assert len(vec["probe_vectors"]) == 41
    assert len(vec["reasons"]) == 14
    assert vec["seeds"]["base_seed"] == "20261244"
    assert vec["seeds"]["crc16_empty"] == "FFFF"
    assert vec["seeds"]["crc16_p0101_0000"] == "CDE9"
    assert vec["seeds"]["crc16_p0101_0101"] == "EEF9"
    assert vec["seeds"]["crc16_p0101_025A"] == "5034"
    assert vec["seeds"]["snap_p0101"] == "5709F63923"
    assert vec["phases"]["end_ms"] == 19440
    assert vec["phases"]["step_count"] == 243
    assert vec["trace"]["event_count"] == 94
    assert vec["trace"]["kinds"] == {"fault": 5, "phase": 14, "req": 75}
    assert vec["trace"]["first_fault"] == "clear_removes_permanent_dtc"
    assert vec["replay"]["match"] is True
    probes = {p["name"]: p for p in vec["probe_vectors"]}
    assert probes["init_read_permanent"]["resp"] == "5915FF"
    assert probes["lc_promoted_permanent"]["resp"] == "5915FF010100AF"
    assert probes["lc_after_clear_permanent"]["resp"] == (
        "5915FF01010080"
    )
    assert probes["lc_healed_permanent"]["resp"] == "5915FF"
    assert probes["nrc_bad_subfunction"]["resp"] == "7F1912"


# ── 전체 실험 ────────────────────────────────────────────────────────────────


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["experiment"] == "vehicle_sw/dem_permanent_dtc"
    assert run["base_seed"] == 20261244
    assert run["title"].startswith("차량 SW QA #21")
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert len(run["scenarios"]) == 14
    assert run["platform"]["python"]


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 13
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 2600
    assert tot["detected"] == 2600
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.8525
    assert tot["isolated"] == 2800
    assert tot["recovered"] == 2800
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_trials"] == 2800
    assert tot["control_false_alarms"] == 0
    assert tot["control_wilson95_upper_pct"] == 0.137
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["normal_wilson95_upper_pct"] == 0.6362
    assert tot["exchanges"] == 210000
    assert tot["read_requests"] == 190400
    assert tot["negative_responses"] == 2800
    assert tot["positive_responses"] == 207200
    assert tot["positive_responses"] + tot["negative_responses"] == (
        tot["exchanges"]
    )
    assert tot["fault_events"] == 11000
    assert tot["heals"] == 8400
    assert tot["promotions"] == 16800
    assert tot["wear_ref"] == 313600
    assert tot["wear_flt"] == 382600
    assert tot["wear_over_budget_flt"] == 200


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    normal = run["normal"]
    assert normal["trials"] == 600
    assert normal["false_alarms"] == 0
    assert normal["false_positive_rate_pct"] == 0.0
    assert normal["wilson95_upper_pct"] == 0.6362
    assert normal["wilson95_lower_pct"] == 0.0
    assert normal["exchanges_total"] == 25000
    assert normal["read_requests_total"] == 22400
    assert normal["positive_responses_total"] == 24600
    assert normal["negative_responses_total"] == 400
    assert normal["positive_responses_total"] + (
        normal["negative_responses_total"]
    ) == normal["exchanges_total"]
    assert normal["heals_total"] == 800
    assert normal["promotions_total"] == 2000
    assert normal["deferred_promotions_total"] == 1000
    assert normal["resets_total"] == 1800
    assert normal["clears_total"] == 800
    assert normal["commits_total"] == 36600
    assert normal["wear_total"] == 36600
    assert normal["event_count_total"] == 0
    assert normal["nrc_hist_total"] == {"49": 400}
    assert normal["read_hist_total"] == {
        "read_ext": 10800,
        "read_mask": 400,
        "read_permanent": 6000,
        "read_severity": 1400,
        "read_snapshot": 1000,
        "read_supported": 2800,
    }


def test_run_experiment_normal_families(run: dict[str, Any]) -> None:
    fams = run["normal"]["families"]
    assert list(fams) == list(M.NORMAL_FAMILIES)
    full = fams["normal_full_lifecycle"]
    assert full["exchanges_total"] == 15000
    assert full["read_requests_total"] == 13600
    assert full["heals_total"] == 600
    assert full["promotions_total"] == 1200
    assert full["deferred_promotions_total"] == 1000
    assert full["resets_total"] == 1000
    assert full["clears_total"] == 400
    assert full["commits_total"] == 22400
    boundary = fams["normal_clear_reset_boundary"]
    assert boundary["exchanges_total"] == 5200
    assert boundary["heals_total"] == 200
    assert boundary["clears_total"] == 400
    assert boundary["commits_total"] == 7800
    backup = fams["normal_warmup_backup_aging"]
    assert backup["exchanges_total"] == 4800
    assert backup["heals_total"] == 0
    assert backup["resets_total"] == 600
    assert backup["commits_total"] == 6400
    assert sum(f["false_alarms"] for f in fams.values()) == 0
    assert sum(f["trials"] for f in fams.values()) == 600
    assert boundary["phases"] == [
        "nominal_promotion", "clear_boundary"
    ]


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_target_detected_isolated(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    spec = M.SCENARIO_BY_KEY[key]
    assert s["detected"] == 200
    assert s["trials"] == 200
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["extra_reasons"] == []
    assert s["blast_radius"] == 1
    assert s["affected_domains"] == list(spec.expected_domains)
    assert list(s["reason_hist"]) == list(spec.expected_reasons)
    assert s["state_converged_end"] is True
    assert s["wear_over_budget_flt"] == 0
    assert s["first_detection_time_ms"] is not None
    assert s["recovery_latency_ms"] == {
        "min": 300.0, "median": 300.0, "max": 300.0,
    }


@pytest.mark.parametrize("key", LIMITATION_KEYS)
def test_scenario_limitation_unobservable(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["trials"] == 200
    assert s["isolated"] == 200
    assert s["event_count"] == 0
    assert s["reason_hist"] == {}
    assert s["affected_domains"] == []
    assert s["wear_over_budget_flt"] == 200
    assert s["wear_over_budget_ref"] == 0
    assert s["wear_flt"] == s["wear_ref"] * NVM_WEAR_MULTIPLIER
    assert s["control_false_alarms"] == 0


def test_scenario_specific_latencies(run: dict[str, Any]) -> None:
    scn = run["scenarios"]
    expect = {
        "clear_removes_permanent_dtc": 3840,
        "warmup_insufficient_clears_permanent": 5360,
        "warmup_counter_double_increment": 18480,
        "nvm_commit_lost_on_reset": 7600,
        "backup_crc_recovery_failed": 8960,
        "aging_backup_stale_restored": 9840,
        "confirmed_permanent_promotion_missing": 11440,
        "pending_early_aging": 12640,
        "snapshot_status_bit_mismatch": 14160,
        "aging_not_reset_on_recurrence": 14800,
        "permanent_slot_eviction": 15920,
        "permanent_read_list_missing": 16640,
        "permanent_lost_after_reset": 17920,
    }
    for key, first in expect.items():
        assert scn[key]["first_detection_time_ms"] == first
        assert scn[key]["detection_latency_ms"] == {
            "min": float(first - scn[key]["fault_start_ms"]),
            "median": float(first - scn[key]["fault_start_ms"]),
            "max": float(first - scn[key]["fault_start_ms"]),
        }
    assert scn["pending_early_aging"]["event_count"] == 14
    assert scn["warmup_insufficient_clears_permanent"]["event_count"] == 13
    assert scn["permanent_slot_eviction"]["evictions_flt"] == 200


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 1502
    groups = G._group_summary(checks)
    assert groups == {
        "model": {"total": 312, "passed": 312},
        "normal": {"total": 79, "passed": 79},
        "scenario": {"total": 190, "passed": 190},
        "contract": {"total": 900, "passed": 900},
        "replay": {"total": 21, "passed": 21},
    }


def test_gate_contract_matches_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert G.POLICY_CONTRACT == vec["policy"]
    assert G.SEED_CONTRACT == vec["seeds"]
    assert G.PHASES_CONTRACT == vec["phases"]
    assert G.PROBE_CONTRACT == vec["probe_vectors"]
    assert G.WILSON_CONTRACT == vec["wilson"]
    assert G.REPLAY_CONTRACT["digest_a"] == vec["replay"]["digest_a"]
    assert len(G.SCENARIO_CONTRACT) == 14
    assert len(G.PROBE_CONTRACT) == 41
    assert G.META_CONTRACT["base_seed"] == 20261244
    assert G.META_CONTRACT["experiment"] == run["experiment"]
    assert G.TRACE_CONTRACT["event_count"] == 94
    assert G.TRACE_CONTRACT["first_fault"] == (
        "clear_removes_permanent_dtc"
    )
    assert G.REASONS_CONTRACT["nvm_commit_lost_on_reset"] == [
        "EB14", "NVM"
    ]
    assert G.REASONS_CONTRACT[UNCLASSIFIED_REASON] == [
        "EBFF", "UNCLASSIFIED"
    ]
    assert G.SCENARIO_DIGESTS["permanent_lost_after_reset"] == (
        "b3ab6d7ae020a1b5"
    )
    assert G.TRACE_EVENT_COUNT == 94
    assert G.TRACE_SEED == 12473099824732880779
    assert len(G.SCENARIO_ORDER_CONTRACT) == 14
    assert len(G.SCENARIO_DIGESTS) == 14


def test_gate_detects_tampering(run: dict[str, Any]) -> None:
    tampered = dict(run)
    tampered["totals"] = dict(run["totals"])
    tampered["totals"]["detected"] = 2599
    checks = G.evaluate(tampered)
    assert any(not c["ok"] for c in checks)
    tampered2 = dict(run)
    tampered2["scenarios"] = dict(run["scenarios"])
    s = dict(run["scenarios"]["pending_early_aging"])
    s["detected"] = 199
    tampered2["scenarios"]["pending_early_aging"] = s
    checks2 = G.evaluate(tampered2)
    assert any(not c["ok"] for c in checks2)


def test_gate_summary_and_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    gate = {
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": len(checks),
            "failed": 0,
            "verdict": "PASS",
            "exit_code": 0,
        },
    }
    text = G.render_text(gate)
    assert "PASS (1502/1502)" in text
    assert "nvm_commit_lost_on_reset | 200/200" in text
    assert "nvm_write_wear_unobservable | 0/200" in text
    assert "정상 3갈래 × 200회: 오탐 0/600" in text
    assert "한계 0/200" in text


def test_gate_wilson_inputs() -> None:
    assert G.WILSON_INPUTS["zero_n600"] == (0, 600)
    assert G.WILSON_INPUTS["full_target"] == (2600, 2600)
    assert G.WILSON_INPUTS["zero_n2800"] == (0, 2800)
    assert DEFAULT_TRIALS == 200
    assert ANOMALY_LATCH_MS == 300
