"""차량 SW QA #18 — UDS 재프로그래밍(0x34/0x36/0x37) 단위 테스트.

모델(메모리 맵 · 시드·키 · 이미지 · 기준 ECU · 결함 ECU · 감독관 · 분류),
시뮬레이션(스케줄 · 정상 3갈래 · 시나리오 14종 + 한계 1종 · 대조 오탐 · 벡터),
게이트(1,332검사)를 확인한다.
"""

from __future__ import annotations

import zlib
from typing import Any

import pytest

from experiments.vehicle_sw.uds_reprogramming import (
    gate_reprog18 as G,
)
from experiments.vehicle_sw.uds_reprogramming import prog_sim as M
from experiments.vehicle_sw.uds_reprogramming.prog_model import (
    ALIGN,
    APP_BASE,
    APP_END,
    APP_SIZE,
    BASE_SEED,
    BITFLIP_BLOCK,
    BITFLIP_OFFSET,
    BSC_WRAP_FROM,
    BSC_WRAP_TO,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERASE_BUDGET,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_SWITCHES,
    MAX_BLOCK_DATA,
    MAX_BLOCK_LENGTH,
    MAX_BLOCKS,
    NRC_CONDITIONS_NOT_CORRECT,
    NRC_GENERAL_PROGRAMMING_FAILURE,
    NRC_INCORRECT_MSG_LENGTH,
    NRC_INVALID_KEY,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_REQUEST_SEQUENCE_ERROR,
    NRC_SECURITY_ACCESS_DENIED,
    NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION,
    NRC_WRONG_BLOCK_SEQUENCE_COUNTER,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    SESSION_PROGRAMMING,
    SMALL_BLOCKS,
    SMALL_SIZE,
    UNCLASSIFIED_REASON,
    WEAR_MULTIPLIER,
    ProgrammingEcu,
    ReprogMonitor,
    SplitMix64,
    bsc_sequence,
    classify_mismatch,
    corrupt_image,
    derive_key,
    fault_code_hex,
    image_crc_hex,
    make_image,
    req_download,
    req_erase,
    req_exit,
    req_key,
    req_reset,
    req_seed,
    req_session,
    req_transfer,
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
    """전체 실험 1회 실행 결과(약 23초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── PRNG · 시드 · 키 ─────────────────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    for _ in range(50):
        assert 0 <= rng.randrange(10) < 10
        assert 3 <= rng.randrange(3, 9) < 9


def test_seed_for_deterministic_and_distinct() -> None:
    assert seed_for(20261241, 0) == seed_for(20261241, 0)
    assert seed_for(20261241, 0) != seed_for(20261241, 1)
    assert seed_for(20261241, 0) != seed_for(20261240, 0)
    assert 0 <= seed_for(20261241, 0) <= 0xFFFFFFFF


def test_seed_key_vector() -> None:
    seed = seed_for(BASE_SEED, 0)
    assert f"{seed:08X}" == "AFC1DEE7"
    assert f"{derive_key(seed):08X}" == "681804DF"
    assert f"{derive_key(seed ^ 0x01):08X}" == "6818045F"


def test_derive_key_deterministic() -> None:
    assert derive_key(0x12345678) == derive_key(0x12345678)
    assert derive_key(0x12345678) != derive_key(0x12345679)
    assert 0 <= derive_key(0xFFFFFFFF) <= 0xFFFFFFFF


# ── 이미지 · BSC ─────────────────────────────────────────────────────────────


def test_bsc_sequence_wrap() -> None:
    assert bsc_sequence(1) == 0x01
    assert bsc_sequence(255) == 0xFF
    assert bsc_sequence(256) == 0x00
    assert bsc_sequence(257) == 0x01
    assert BSC_WRAP_FROM == 0xFF
    assert BSC_WRAP_TO == 0x00


def test_image_size_and_crc_valid() -> None:
    img = make_image(APP_SIZE, BASE_SEED)
    assert len(img) == APP_SIZE
    body = img[:-4]
    stored = int.from_bytes(img[-4:], "big")
    assert (zlib.crc32(body) & 0xFFFFFFFF) == stored


def test_image_deterministic_and_seed_dependent() -> None:
    assert make_image(APP_SIZE, 1) == make_image(APP_SIZE, 1)
    assert make_image(APP_SIZE, 1) != make_image(APP_SIZE, 2)


def test_image_vectors() -> None:
    img = make_image(APP_SIZE, BASE_SEED)
    assert image_crc_hex(img) == "FE4AA4E0"
    assert img[:MAX_BLOCK_DATA].hex().upper() == (
        "7295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997"
    )
    assert img[BITFLIP_OFFSET:BITFLIP_OFFSET + MAX_BLOCK_DATA].hex(
    ).upper() == (
        "3880B0000CD7214BB5AD031E68EDE9762C32459DE81FBB262C8C6C2FEE0F0875"
    )


def test_corrupt_image_breaks_crc() -> None:
    img = make_image(SMALL_SIZE, 5)
    bad = corrupt_image(img)
    assert len(bad) == len(img)
    assert bad != img
    assert bad[-1] == img[-1] ^ 0x01
    stored = int.from_bytes(bad[-4:], "big")
    assert (zlib.crc32(bad[:-4]) & 0xFFFFFFFF) != stored
    bad_vec = corrupt_image(make_image(SMALL_SIZE, BASE_SEED ^ 0x00BA_D1A6))
    assert image_crc_hex(bad_vec) == "19009515"


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def test_request_encoders() -> None:
    assert req_session(2) == b"\x10\x02"
    assert req_reset() == b"\x11\x01"
    assert req_seed() == b"\x27\x01"
    assert req_key(0x12345678) == b"\x27\x02\x12\x34\x56\x78"
    assert req_erase() == b"\x31\x01\xff\x00"
    assert req_exit() == b"\x37"
    assert req_transfer(0x05, b"\xaa\xbb") == b"\x36\x05\xaa\xbb"
    assert (
        req_download(APP_BASE, APP_SIZE)
        == b"\x34\x00\x44\x00\x01\x00\x00\x00\x00\x20\x00"
    )


def test_request_download_alfid_lengths() -> None:
    assert len(req_download(0x10000, 0x2000, 0x44)) == 11
    assert len(req_download(0x1000, 0x2000, 0x24)) == 9
    assert req_download(0x10000, 0x2000, 0x00) == b"\x34\x00\x00"


# ── 결함 표 ──────────────────────────────────────────────────────────────────


def test_fault_codes_table() -> None:
    assert len(FAULT_CODES) == 15
    assert fault_code_hex("addr_out_of_range_accepted") == "E821"
    assert fault_code_hex("nrc_mapping_error") == "E881"
    assert fault_code_hex(UNCLASSIFIED_REASON) == "E8FF"
    assert set(FAULT_CODES.values()) == set(FAULT_CODES.values())
    assert len(set(FAULT_CODES.values())) == 15


def test_fault_domains_cover_all_domains() -> None:
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(DOMAIN_ORDER) == 8
    assert set(FAULT_DOMAINS) == set(FAULT_CODES)


def test_fault_labels_nonempty() -> None:
    assert set(FAULT_LABELS) == set(FAULT_CODES)
    assert all(label for label in FAULT_LABELS.values())


def test_fault_switches_used_by_scenarios() -> None:
    used = {sw for s in M.SCENARIOS for sw in s.switches}
    assert used == set(FAULT_SWITCHES)
    assert len(FAULT_SWITCHES) == 15
    for s in M.SCENARIOS:
        assert len(s.switches) == 1


def test_scenario_catalog_shape() -> None:
    assert len(M.SCENARIOS) == 15
    assert len(TARGET_KEYS) == 14
    assert len(LIMIT_KEYS) == 1
    assert LIMIT_KEYS == ["erase_wear_unobservable"]
    assert M.SCENARIO_ORDER == tuple(s.key for s in M.SCENARIOS)
    for s in M.SCENARIOS:
        assert s.description
        assert s.label
        if s.limitation:
            assert s.expected_reasons == ()
            assert s.expected_affected == ()
            assert not s.detect_expected
        else:
            assert len(s.expected_reasons) == 1
            assert len(s.expected_affected) == 1


def test_scenario_expected_domains_consistent() -> None:
    for s in M.SCENARIOS:
        for reason in s.expected_reasons:
            assert FAULT_DOMAINS[reason] == s.expected_affected[0]
        assert set(s.expected_affected) <= set(DOMAIN_ORDER)


def test_scenario_windows_within_timeline() -> None:
    for s in M.SCENARIOS:
        assert 0 <= s.fault_start_ms < s.fault_end_ms <= M.SIM_END_MS


def test_thresholds_constants() -> None:
    thr = M._thresholds()
    assert thr["tick_ms"] == 10
    assert thr["req_gap_ms"] == 40
    assert thr["block_slot_ms"] == 8
    assert thr["power_cycle_ms"] == 400
    assert thr["boot_delay_ms"] == 40
    assert thr["anomaly_latch_ms"] == 300
    assert thr["sim_end_ms"] == M.SIM_END_MS
    assert thr["probe_mid_ms"] == M.PROBE_MID
    assert thr["max_blocks"] == 256
    assert thr["small_blocks"] == 8
    assert thr["powerloss_blocks"] == 40
    assert thr["probe_count"] == 17
    assert thr["service_count"] == 7
    assert thr["domain_count"] == 8
    assert thr["reason_count"] == 15
    assert thr["scenario_count"] == 15


def test_normal_families_phase_mapping() -> None:
    assert M.NORMAL_FAMILIES == (
        "normal_nominal_download",
        "normal_validation_probes",
        "normal_recovery_flows",
    )
    assert M.NORMAL_PHASES["normal_nominal_download"] == ("nominal",)
    assert M.NORMAL_PHASES["normal_validation_probes"] == ("probes",)
    assert M.NORMAL_PHASES["normal_recovery_flows"] == (
        "powerloss",
        "abort_resume",
        "badimage",
        "recovery",
    )


# ── 기준 ECU ─────────────────────────────────────────────────────────────────


def _unlocked() -> ProgrammingEcu:
    """프로그래밍 세션 + 보안 해제 상태의 기준 ECU."""
    ecu = ProgrammingEcu(BASE_SEED)
    assert ecu.request(req_session(SESSION_PROGRAMMING)) == b"\x50\x02"
    assert ecu.request(req_seed()) == b"\x67\x01" + seed_for(
        BASE_SEED, 0
    ).to_bytes(4, "big")
    key = derive_key(seed_for(BASE_SEED, 0))
    assert ecu.request(req_key(key)) == b"\x67\x02"
    assert ecu.unlocked
    return ecu


def test_ecu_initial_state() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    assert ecu.session == SESSION_DEFAULT
    assert not ecu.unlocked
    assert ecu.transfer is None
    assert ecu.app_valid and not ecu.prog_in_progress
    assert ecu.boot_mode == "app"
    assert ecu.erase_count == 0
    assert ecu.wear == 0
    assert len(ecu.flash) == APP_SIZE
    assert bytes(ecu.flash) == b"\xff" * APP_SIZE


def test_ecu_session_control() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    assert ecu.request(req_session(2)) == b"\x50\x02"
    assert ecu.session == SESSION_PROGRAMMING
    assert ecu.request(req_session(3)) == b"\x50\x03"
    assert ecu.request(req_session(1)) == b"\x50\x01"
    assert ecu.request(bytes([0x10, 0x99])) == b"\x7f\x10\x12"
    assert ecu.request(bytes([0x10])) == b"\x7f\x10\x13"


def test_ecu_security_access_flow() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    assert ecu.request(req_seed()) == b"\x7f\x27\x7f"
    ecu.request(req_session(2))
    seed = seed_for(BASE_SEED, 0)
    assert ecu.request(req_seed()) == b"\x67\x01" + seed.to_bytes(4, "big")
    bad = derive_key(seed) ^ 0x01
    assert ecu.request(req_key(bad)) == b"\x7f\x27\x35"
    assert not ecu.unlocked
    assert ecu.request(req_key(derive_key(seed))) == b"\x67\x02"
    assert ecu.unlocked
    assert ecu.last_rule is None


def test_ecu_security_key_without_seed() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    ecu.request(req_session(2))
    resp = ecu.request(req_key(0x12345678))
    assert resp == b"\x7f\x27\x24"


def test_ecu_session_change_resets_security() -> None:
    ecu = _unlocked()
    ecu.request(req_session(1))
    assert not ecu.unlocked
    assert ecu.session == SESSION_DEFAULT


def test_ecu_erase_requires_gate() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    assert ecu.request(req_erase()) == b"\x7f\x31\x7f"
    ecu.request(req_session(2))
    assert ecu.request(req_erase()) == b"\x7f\x31\x33"
    ecu = _unlocked()
    assert ecu.request(req_erase()) == b"\x71\x01\xff\x00"
    assert ecu.erase_count == 1
    assert ecu.wear == 1
    assert not ecu.app_valid
    assert ecu.prog_in_progress
    assert ecu.boot_mode == "app"


def test_ecu_erase_bad_routine() -> None:
    ecu = _unlocked()
    assert ecu.request(b"\x31\x01\xff\x02") == b"\x7f\x31\x12"
    assert ecu.request(b"\x31\x01") == b"\x7f\x31\x13"
    assert ecu.request(b"\x31\x03\xff\x00") == b"\x7f\x31\x12"


def _download_ok(ecu: ProgrammingEcu, size: int = APP_SIZE) -> bytes:
    return ecu.request(req_download(APP_BASE, size))


def test_ecu_download_validation_order() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    dl = req_download(APP_BASE, APP_SIZE)
    assert ecu.request(dl) == b"\x7f\x34\x7f"
    ecu.request(req_session(2))
    assert ecu.request(dl) == b"\x7f\x34\x33"
    ecu = _unlocked()
    assert ecu.request(req_download(0xF000, APP_SIZE)) == b"\x7f\x34\x31"
    assert ecu.last_rule == "addr_range"
    assert ecu.request(
        req_download(0x11FE0, APP_SIZE)
    ) == b"\x7f\x34\x31"
    assert ecu.last_rule == "length_range"
    assert ecu.request(req_download(APP_BASE, 0x4000)) == b"\x7f\x34\x31"
    assert ecu.request(
        req_download(0x10010, 0x1000)
    ) == b"\x7f\x34\x31"
    assert ecu.last_rule == "alignment"
    assert ecu.request(
        req_download(APP_BASE, 0x1010)
    ) == b"\x7f\x34\x31"
    assert ecu.request(bytes([0x34, 0x00, 0x44, 0, 1])) == b"\x7f\x34\x13"
    assert ecu.request(b"\x34\x00\x00") == b"\x7f\x34\x13"
    assert ecu.transfer is None


def test_ecu_download_positive_and_sequence() -> None:
    ecu = _unlocked()
    assert _download_ok(ecu) == b"\x74\x20\x00\x22"
    assert ecu.transfer is not None
    assert ecu.transfer.size == APP_SIZE
    assert ecu.transfer.bsc_next == 0x01
    assert ecu.request(req_download(APP_BASE, APP_SIZE)) == b"\x7f\x34\x24"


def test_ecu_transfer_data_requires_transfer() -> None:
    ecu = _unlocked()
    block = b"\x11" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(1, block)) == b"\x7f\x36\x24"


def test_ecu_transfer_data_gates() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    block = b"\x11" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(1, block)) == b"\x7f\x36\x7f"
    ecu.request(req_session(2))
    assert ecu.request(req_transfer(1, block)) == b"\x7f\x36\x33"


def test_ecu_transfer_data_length_rules() -> None:
    ecu = _unlocked()
    _download_ok(ecu)
    assert ecu.request(req_transfer(1, b"")) == b"\x7f\x36\x13"
    too_long = b"\x22" * (MAX_BLOCK_DATA + 1)
    assert ecu.request(req_transfer(1, too_long)) == b"\x7f\x36\x13"
    assert ecu.transfer is not None
    assert ecu.transfer.received == 0


def test_ecu_transfer_data_accept_and_write() -> None:
    ecu = _unlocked()
    _download_ok(ecu)
    block = b"\x33" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(1, block)) == b"\x76\x01"
    assert ecu.transfer is not None
    assert ecu.transfer.received == MAX_BLOCK_DATA
    assert ecu.transfer.last_accepted == 1
    assert ecu.transfer.bsc_next == 2
    assert bytes(ecu.flash[:MAX_BLOCK_DATA]) == block


def test_ecu_transfer_data_wrong_bsc_suspends() -> None:
    ecu = _unlocked()
    _download_ok(ecu)
    block = b"\x44" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(2, block)) == b"\x7f\x36\x73"
    assert ecu.transfer is not None
    assert ecu.transfer.suspended
    assert ecu.transfer.received == 0
    assert ecu.request(req_transfer(1, block)) == b"\x76\x01"
    assert not ecu.transfer.suspended


def test_ecu_transfer_data_duplicate_is_positive_no_write() -> None:
    ecu = _unlocked()
    _download_ok(ecu)
    first = b"\x55" * MAX_BLOCK_DATA
    poison = b"\x99" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(1, first)) == b"\x76\x01"
    assert ecu.request(req_transfer(1, poison)) == b"\x76\x01"
    assert bytes(ecu.flash[:MAX_BLOCK_DATA]) == first
    assert ecu.transfer is not None
    assert ecu.transfer.received == MAX_BLOCK_DATA
    assert ecu.transfer.bsc_next == 2


def test_ecu_transfer_data_wrap_after_ff() -> None:
    ecu = _unlocked()
    _download_ok(ecu)
    block = b"\x01" * MAX_BLOCK_DATA
    for i in range(1, 256):
        assert ecu.request(req_transfer(i, block)) == bytes([0x76, i])
    assert ecu.transfer is not None
    assert ecu.transfer.bsc_next == 0x00
    assert ecu.request(req_transfer(0x00, block)) == b"\x76\x00"
    assert ecu.transfer.bsc_next == 0x01
    assert ecu.transfer.received == 256 * MAX_BLOCK_DATA


def test_ecu_transfer_exit_rules() -> None:
    ecu = _unlocked()
    assert ecu.request(req_exit()) == b"\x7f\x37\x24"
    _download_ok(ecu)
    block = b"\x02" * MAX_BLOCK_DATA
    ecu.request(req_transfer(1, block))
    assert ecu.request(req_exit()) == b"\x7f\x37\x24"
    assert ecu.request(req_exit() + b"\x00") == b"\x7f\x37\x13"


def test_ecu_full_download_success_and_boot() -> None:
    ecu = _unlocked()
    img = make_image(APP_SIZE, BASE_SEED)
    ecu.request(req_erase())
    _download_ok(ecu)
    for i in range(1, MAX_BLOCKS + 1):
        chunk = img[(i - 1) * MAX_BLOCK_DATA:i * MAX_BLOCK_DATA]
        assert ecu.request(req_transfer(bsc_sequence(i), chunk)) == (
            bytes([0x76, bsc_sequence(i)])
        )
    assert ecu.request(req_exit()) == b"\x77"
    assert ecu.app_valid and not ecu.prog_in_progress
    assert bytes(ecu.flash) == img
    assert ecu.request(req_reset()) == b"\x51\x01"
    assert ecu.boot_mode == "app"


def test_ecu_checksum_failure() -> None:
    ecu = _unlocked()
    bad = corrupt_image(make_image(SMALL_SIZE, BASE_SEED))
    ecu.request(req_erase())
    _download_ok(ecu, SMALL_SIZE)
    for i in range(1, SMALL_BLOCKS + 1):
        chunk = bad[(i - 1) * MAX_BLOCK_DATA:i * MAX_BLOCK_DATA]
        assert ecu.request(req_transfer(i, chunk)) == bytes([0x76, i])
    assert ecu.request(req_exit()) == b"\x7f\x37\x72"
    assert not ecu.app_valid
    assert ecu.prog_in_progress
    ecu.request(req_reset())
    assert ecu.boot_mode == "bootloader"


def test_ecu_power_cycle_boot_decision() -> None:
    ecu = _unlocked()
    ecu.request(req_erase())
    ecu.request(req_download(APP_BASE, APP_SIZE))
    ecu.request(req_transfer(1, b"\x01" * MAX_BLOCK_DATA))
    ecu.power_off()
    assert ecu.transfer is None
    assert ecu.session == SESSION_DEFAULT
    ecu.power_on()
    assert ecu.boot_mode == "bootloader"
    assert ecu.prog_in_progress


def test_ecu_state_key_changes_with_state() -> None:
    a = ProgrammingEcu(BASE_SEED)
    b = ProgrammingEcu(BASE_SEED)
    assert a.state_key() == b.state_key()
    b.request(req_session(2))
    assert a.state_key() != b.state_key()


# ── 결함 ECU(스위치 15종) ────────────────────────────────────────────────────


def _faulty(*switches: str) -> ProgrammingEcu:
    ecu = _unlocked()
    ecu.faults = frozenset(switches)
    return ecu


def test_fault_addr_range_skip() -> None:
    ecu = _faulty("addr_range_skip")
    assert ecu.request(req_download(0xF000, APP_SIZE)) == b"\x74\x20\x00\x22"
    assert ecu.transfer is not None
    assert ecu.transfer.address == 0xF000


def test_fault_length_range_skip() -> None:
    ecu = _faulty("length_range_skip")
    assert ecu.request(req_download(0x11FE0, APP_SIZE)) == b"\x74\x20\x00\x22"
    ecu2 = _faulty("length_range_skip")
    assert ecu2.request(req_download(APP_BASE, 0x4000)) == b"\x74\x20\x00\x22"


def test_fault_align_skip() -> None:
    ecu = _faulty("align_skip")
    assert ecu.request(req_download(0x10010, 0x1000)) == b"\x74\x20\x00\x22"
    ecu2 = _faulty("align_skip")
    assert ecu2.request(req_download(APP_BASE, 0x1010)) == b"\x74\x20\x00\x22"


def test_fault_access_gate_skip() -> None:
    ecu = ProgrammingEcu(BASE_SEED)
    ecu.faults = frozenset({"access_gate_skip"})
    assert ecu.request(req_download(APP_BASE, APP_SIZE)) == b"\x74\x20\x00\x22"
    ecu2 = ProgrammingEcu(BASE_SEED)
    ecu2.faults = frozenset({"access_gate_skip"})
    ecu2.request(req_session(2))
    assert ecu2.request(req_download(APP_BASE, APP_SIZE)) == (
        b"\x74\x20\x00\x22"
    )


def test_fault_bsc_skip_allow() -> None:
    ecu = _faulty("bsc_skip_allow")
    _download_ok(ecu)
    block = b"\x07" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(2, block)) == b"\x76\x02"
    assert ecu.request(req_transfer(1, block)) == b"\x76\x01"


def test_fault_bsc_dup_reject() -> None:
    ecu = _faulty("bsc_dup_reject")
    _download_ok(ecu)
    block = b"\x08" * MAX_BLOCK_DATA
    assert ecu.request(req_transfer(1, block)) == b"\x76\x01"
    assert ecu.request(req_transfer(1, block)) == b"\x7f\x36\x73"
    assert ecu.transfer is not None
    assert ecu.transfer.suspended


def test_fault_bsc_wrap_expect_01() -> None:
    ecu = _faulty("bsc_wrap_expect_01")
    _download_ok(ecu)
    block = b"\x09" * MAX_BLOCK_DATA
    for i in range(1, 256):
        assert ecu.request(req_transfer(i, block)) == bytes([0x76, i])
    assert ecu.transfer is not None
    assert ecu.transfer.bsc_next == 0x01
    assert ecu.request(req_transfer(0x00, block)) == b"\x7f\x36\x73"


def test_fault_maxlen_skip() -> None:
    ecu = _faulty("maxlen_skip")
    _download_ok(ecu)
    assert ecu.request(
        req_transfer(1, b"\x0a" * (MAX_BLOCK_DATA + 1))
    ) == b"\x76\x01"
    assert ecu.transfer is not None
    assert ecu.transfer.received == MAX_BLOCK_DATA + 1


def test_fault_resend_offset() -> None:
    ecu = _faulty("resend_offset")
    _download_ok(ecu)
    data = [bytes([0x10 + i]) * MAX_BLOCK_DATA for i in range(5)]
    for i in range(1, 4):
        assert ecu.request(req_transfer(i, data[i])) == bytes([0x76, i])
    assert ecu.request(req_transfer(5, data[4])) == b"\x7f\x36\x73"
    assert ecu.request(req_transfer(4, data[3])) == b"\x76\x04"
    assert bytes(ecu.flash[96:128]) == b"\xff" * MAX_BLOCK_DATA
    assert bytes(ecu.flash[128:160]) == data[3]


def test_fault_exit_early_allow() -> None:
    ecu = _faulty("exit_early_allow")
    ecu.request(req_erase())
    _download_ok(ecu)
    ecu.request(req_transfer(1, b"\x11" * MAX_BLOCK_DATA))
    assert ecu.request(req_exit()) == b"\x77"
    assert ecu.transfer is None
    assert not ecu.app_valid


def test_fault_crc_skip() -> None:
    ecu = _faulty("crc_skip")
    bad = corrupt_image(make_image(SMALL_SIZE, BASE_SEED))
    ecu.request(req_erase())
    _download_ok(ecu, SMALL_SIZE)
    for i in range(1, SMALL_BLOCKS + 1):
        chunk = bad[(i - 1) * MAX_BLOCK_DATA:i * MAX_BLOCK_DATA]
        assert ecu.request(req_transfer(i, chunk)) == bytes([0x76, i])
    assert ecu.request(req_exit()) == b"\x77"
    assert ecu.app_valid and not ecu.prog_in_progress


def test_fault_bitflip_block100() -> None:
    ecu = _faulty("bitflip_block100")
    img = make_image(APP_SIZE, BASE_SEED)
    ecu.request(req_erase())
    _download_ok(ecu)
    for i in range(1, BITFLIP_BLOCK + 1):
        chunk = img[(i - 1) * MAX_BLOCK_DATA:i * MAX_BLOCK_DATA]
        assert ecu.request(req_transfer(bsc_sequence(i), chunk)) == (
            bytes([0x76, bsc_sequence(i)])
        )
    written = bytes(ecu.flash[BITFLIP_OFFSET:BITFLIP_OFFSET + 4])
    assert written[0] == img[BITFLIP_OFFSET] ^ 0x01
    for i in range(BITFLIP_BLOCK + 1, MAX_BLOCKS + 1):
        chunk = img[(i - 1) * MAX_BLOCK_DATA:i * MAX_BLOCK_DATA]
        ecu.request(req_transfer(bsc_sequence(i), chunk))
    assert ecu.request(req_exit()) == b"\x77"
    assert ecu.app_valid
    assert bytes(ecu.flash) != img


def test_fault_incomplete_flag_skip() -> None:
    ecu = _faulty("incomplete_flag_skip")
    assert ecu.request(req_erase()) == b"\x71\x01\xff\x00"
    assert ecu.app_valid
    assert not ecu.prog_in_progress
    _download_ok(ecu)
    ecu.request(req_transfer(1, b"\x01" * MAX_BLOCK_DATA))
    ecu.power_off()
    ecu.power_on()
    assert ecu.boot_mode == "app"


def test_fault_nrc_swap() -> None:
    ecu = _faulty("nrc_swap")
    assert ecu.request(req_download(0xF000, APP_SIZE)) == b"\x7f\x34\x12"
    _download_ok(ecu)
    assert ecu.request(
        req_transfer(2, b"\x01" * MAX_BLOCK_DATA)
    ) == b"\x7f\x36\x22"
    ecu.request(req_session(1))
    assert ecu.request(req_download(0xF000, APP_SIZE)) == b"\x7f\x34\x7f"
    ecu.request(req_session(2))
    key = derive_key(seed_for(BASE_SEED, 0))
    assert ecu.request(req_seed()) == b"\x67\x01" + seed_for(
        BASE_SEED, 0
    ).to_bytes(4, "big")
    assert ecu.request(req_key(key)) == b"\x67\x02"
    assert ecu.request(req_download(0xF000, APP_SIZE)) == b"\x7f\x34\x12"
    assert ecu.request(b"\x34\x00\x00") == b"\x7f\x34\x13"


def test_fault_wear_amplify() -> None:
    ecu = _faulty("wear_amplify")
    ecu.request(req_erase())
    ecu.request(req_erase())
    assert ecu.wear == 2 * WEAR_MULTIPLIER == 8
    assert ecu.erase_count == 2
    ref = _unlocked()
    ref.request(req_erase())
    ref.request(req_erase())
    assert ref.wear == 2 < ERASE_BUDGET


# ── 분류 · 감독관 ────────────────────────────────────────────────────────────


def test_classify_nrc_mismatch() -> None:
    out = classify_mismatch(
        0x34, b"\x7f\x34\x31", b"\x7f\x34\x12", "addr_range", None, False
    )
    assert out == "nrc_mapping_error"


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("addr_range", "addr_out_of_range_accepted"),
        ("length_range", "length_out_of_range_accepted"),
        ("alignment", "alignment_violation_accepted"),
        ("session", "unauthorized_session_request"),
        ("security", "unauthorized_session_request"),
        ("format", UNCLASSIFIED_REASON),
    ],
)
def test_classify_download_accept(rule: str, expected: str) -> None:
    out = classify_mismatch(
        0x34, b"\x7f\x34\x31", b"\x74\x20\x00\x22", rule, None, False
    )
    assert out == expected


def test_classify_bsc_cases() -> None:
    assert (
        classify_mismatch(
            0x36, b"\x76\x01", b"\x7f\x36\x73", None, 0x02, True
        )
        == "bsc_duplicate_rejected"
    )
    assert (
        classify_mismatch(
            0x36, b"\x76\x00", b"\x7f\x36\x73", None, 0x00, False
        )
        == "bsc_wrap_error"
    )
    assert (
        classify_mismatch(
            0x36, b"\x7f\x36\x73", b"\x76\x02", "bsc_wrong", 0x01, False
        )
        == "bsc_skip_accepted"
    )
    assert (
        classify_mismatch(
            0x36,
            b"\x7f\x36\x13",
            b"\x76\x02",
            "format",
            0x02,
            False,
        )
        == "max_block_length_exceeded"
    )
    assert (
        classify_mismatch(
            0x36, b"\x76\x01", b"\x7f\x36\x73", None, 0x03, False
        )
        == UNCLASSIFIED_REASON
    )


def test_classify_exit_cases() -> None:
    assert (
        classify_mismatch(
            0x37, b"\x7f\x37\x24", b"\x77", "sequence", None, False
        )
        == "transfer_exit_early_accepted"
    )
    assert (
        classify_mismatch(
            0x37, b"\x7f\x37\x72", b"\x77", "checksum", None, False
        )
        == "checksum_fail_accepted"
    )
    assert (
        classify_mismatch(
            0x37, b"\x77", b"\x7f\x37\x24", None, None, False
        )
        == UNCLASSIFIED_REASON
    )


def test_monitor_flag_and_clear() -> None:
    mon = ReprogMonitor()
    mon.checkpoint(
        100, {"ADDRESS"}, True, "addr_out_of_range_accepted", False
    )
    assert mon.fault_counts["addr_out_of_range_accepted"] == 1
    assert "addr_out_of_range_accepted" in mon.latched
    assert mon.active_cause == "addr_out_of_range_accepted"
    mon.checkpoint(200, {"ADDRESS"}, False, None, True)
    assert not mon.latched
    assert mon.latched_cleared_t == 200
    assert mon.active_cause is None


def test_monitor_cascade_uses_active_cause() -> None:
    mon = ReprogMonitor()
    mon.checkpoint(
        100, {"BSC", "LENGTH"}, True, "bsc_skip_accepted", False
    )
    mon.checkpoint(
        110, {"DATA"}, True, "flash_write_bitflip_undetected", False
    )
    assert "bsc_skip_accepted" in mon.fault_counts
    assert "flash_write_bitflip_undetected" not in mon.fault_counts
    assert mon.active_cause == "bsc_skip_accepted"
    assert set(mon.active_domains()) == {"BSC"}


def test_monitor_active_cause_cleared_on_converge() -> None:
    mon = ReprogMonitor()
    mon.checkpoint(100, {"BSC"}, True, "bsc_skip_accepted", False)
    mon.checkpoint(150, {"BSC"}, False, None, True)
    assert mon.active_cause is None
    mon.checkpoint(200, {"NVM"}, True, "incomplete_flag_missing", False)
    assert mon.active_cause == "incomplete_flag_missing"


def test_monitor_unclassified_fallback() -> None:
    mon = ReprogMonitor()
    mon.checkpoint(10, {"NRC"}, True, None, False)
    assert mon.active_cause == UNCLASSIFIED_REASON
    assert mon.fault_counts[UNCLASSIFIED_REASON] == 1


def test_monitor_latched_cleared_only_when_all_clear() -> None:
    mon = ReprogMonitor()
    mon.checkpoint(10, {"ACCESS"}, True, "unauthorized_session_request", True)
    mon.checkpoint(20, {"BSC"}, True, "bsc_skip_accepted", False)
    mon.checkpoint(30, {"ACCESS"}, False, None, False)
    assert "unauthorized_session_request" not in mon.latched
    assert "bsc_skip_accepted" in mon.latched
    assert mon.latched_cleared_t is None
    mon.checkpoint(40, {"BSC"}, False, None, True)
    assert mon.latched_cleared_t == 40


# ── 스케줄 ───────────────────────────────────────────────────────────────────


def test_schedule_phases() -> None:
    sched = M.build_schedule(BASE_SEED)
    assert list(sched.phases) == list(M.ALL_PHASES)
    assert sched.phases["nominal"] == (0, 2376)
    assert sched.phases["probes"] == (2376, 6072)
    assert sched.phases["powerloss"] == (6072, 7112)
    assert sched.phases["abort_resume"] == (7112, 7472)
    assert sched.phases["badimage"] == (7472, 7896)
    assert sched.phases["recovery"] == (7896, 10304)
    assert sched.probe_mid == 4136
    assert sched.sim_end == 10304
    assert M.SIM_END_MS == 10304
    assert M.PROBE_MID == 4136


def test_schedule_step_counts() -> None:
    sched = M.build_schedule(BASE_SEED)
    assert len(sched.steps) == 711
    reqs = [s for s in sched.steps if s.op == "req"]
    assert len(reqs) == 705
    assert sum(1 for s in sched.steps if s.op == "boot") == 4
    assert sum(1 for s in sched.steps if s.op == "power_off") == 1
    assert sum(1 for s in sched.steps if s.op == "power_on") == 1
    assert len({s.name for s in reqs}) == len(reqs)


def test_schedule_nominal_blocks_and_wrap() -> None:
    sched = M.build_schedule(BASE_SEED)
    nom_blocks = [
        s for s in sched.steps
        if s.phase == "nominal" and s.op == "req"
        and ":b" in s.name and not s.name.endswith(":boot")
    ]
    assert len(nom_blocks) == 257
    assert nom_blocks[0].req[1] == 0x01
    assert nom_blocks[9].req[1] == 0x0A
    assert nom_blocks[10].name == "nom:b11_wrong"
    assert nom_blocks[10].req[1] == 0x0C
    assert nom_blocks[11].name == "nom:b11_retry"
    assert nom_blocks[11].req[1] == 0x0B
    assert nom_blocks[-1].name == "nom:b256"
    assert nom_blocks[-1].req[1] == 0x00
    assert nom_blocks[-1].t == 2248


def test_schedule_powerloss_blocks() -> None:
    sched = M.build_schedule(BASE_SEED)
    pl_blocks = [
        s for s in sched.steps
        if s.phase == "powerloss" and s.op == "req" and ":b" in s.name
    ]
    assert len(pl_blocks) == 40
    off = next(s for s in sched.steps if s.op == "power_off")
    assert off.t == 6632
    on = next(s for s in sched.steps if s.op == "power_on")
    assert on.t == 7032
    boot = next(
        s for s in sched.steps
        if s.phase == "powerloss" and s.op == "boot"
    )
    assert boot.t == 7072


def test_schedule_probe_vectors_shape() -> None:
    vec = M._probe_vectors(BASE_SEED)
    assert len(vec) == 34
    names = [v["name"] for v in vec]
    assert names[0] == "p01:addr_low"
    assert vec[0]["resp"] == "7F3431"
    assert names[-1] == "p17:exit_early"
    assert vec[-1]["resp"] == "7F3724"
    by_name = {v["name"]: v for v in vec}
    assert by_name["p13:b_skip_start"]["resp"] == "7F3673"
    assert by_name["p14:b02_too_long"]["resp"] == "7F3613"
    assert by_name["p15:b03_skip"]["resp"] == "7F3673"
    assert by_name["p16:b01_dup"]["resp"] == "7601"
    assert by_name["p17:download"]["resp"] == "74200022"
    assert by_name["p06:download"]["resp"] == "7F347F"
    assert by_name["p08:download"]["resp"] == "7F3433"
    assert by_name["p09:format_truncated"]["resp"] == "7F3413"


def test_trace_filter_rules() -> None:
    assert M._traceable("nom:erase")
    assert M._traceable("nom:b1")
    assert M._traceable("nom:b256")
    assert M._traceable("pl:b40")
    assert not M._traceable("nom:b2")
    assert not M._traceable("p01:rearm:10_01")
    assert not M._traceable("p01:rearm:27_01")


# ── Wilson · 통계 ────────────────────────────────────────────────────────────


def test_wilson_helpers() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 3000) == (0.0, 0.1279)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 600) == 0.6362


def test_median_and_stats() -> None:
    assert M.median([1, 2, 3]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5
    assert M.median([]) == 0.0
    assert M._stats([]) is None
    assert M._stats([3, 1, 2]) == {"median": 2.0, "min": 1.0, "max": 3.0}


def test_trial_and_normal_seeds_deterministic() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == M._trial_seed(BASE_SEED, 0, 0)
    assert M._trial_seed(BASE_SEED, 0, 0) != M._trial_seed(BASE_SEED, 1, 0)
    assert M._trial_seed(BASE_SEED, 0, 0) != M._trial_seed(BASE_SEED, 0, 1)
    assert M._normal_seed(BASE_SEED, 0, 0) == M._normal_seed(
        BASE_SEED, 0, 0
    )
    assert M._normal_seed(BASE_SEED, 0, 0) != M._normal_seed(
        BASE_SEED, 1, 0
    )


def test_replay_seed_matches_first_stream() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 14600694199676489689


# ── 시나리오 1회 동작 ────────────────────────────────────────────────────────


def test_simulate_detects_first_scenario() -> None:
    spec = M.SCENARIO_BY_KEY["addr_out_of_range_accepted"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert raw["detected"]
    assert raw["seen_reasons"] == ["addr_out_of_range_accepted"]
    assert raw["affected_domains"] == ["ADDRESS"]
    assert raw["extra_reasons"] == []
    assert raw["first_detection_latency_ms"] == 160
    assert raw["recovery_time_ms"] == 2836
    assert raw["isolated"]
    assert raw["recovered"]
    assert raw["exchanges"] == 705
    assert raw["erase_wear"] == 5


def test_simulate_control_clean() -> None:
    spec = M.SCENARIO_BY_KEY["addr_out_of_range_accepted"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=False)
    assert not raw["seen_reasons"]
    assert not raw["fault_counts"]
    assert raw["erase_wear"] == 5


def test_simulate_limitation_unobservable() -> None:
    spec = M.SCENARIO_BY_KEY["erase_wear_unobservable"]
    seed = M._trial_seed(BASE_SEED, 14, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert not raw["seen_reasons"]
    assert raw["detected"] is False
    assert raw["erase_wear"] == 20
    assert raw["wear_over_budget"] is True


def test_simulate_digest_deterministic() -> None:
    spec = M.SCENARIO_BY_KEY["bsc_wrap_error"]
    seed = M._trial_seed(BASE_SEED, 6, 3)
    a = M._simulate(spec, seed, inject=True)
    b = M._simulate(spec, seed, inject=True)
    assert M._digest_of(a) == M._digest_of(b)
    assert M._digest_of(a) != M._digest_of(
        M._simulate(spec, M._trial_seed(BASE_SEED, 6, 4), inject=True)
    )


def test_normal_run_single_family_clean() -> None:
    seed = M._normal_seed(BASE_SEED, 0, 0)
    raw = M._simulate_normal("normal_nominal_download", seed)
    assert not raw["false_alarm"]
    assert raw["exchanges"] == 264
    assert raw["blocks_ok"] == 256
    assert raw["negative_responses"] == 1
    assert raw["erases"] == 1
    assert raw["resets"] == 1
    assert raw["boots"] == 1
    assert raw["erase_wear"] == 1


# ── 전체 실험 ────────────────────────────────────────────────────────────────


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["title"] == M.TITLE
    assert run["experiment"] == "vehicle_sw/uds_reprogramming"
    assert run["base_seed"] == BASE_SEED == 20261241
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert isinstance(run["runtime_sec"], float)
    assert run["platform"]["python"].startswith("3.12")


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 14
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 2800
    assert tot["detected"] == 2800
    assert tot["isolated"] == 3000
    assert tot["recovered"] == 3000
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["control_trials"] == 3000
    assert tot["control_false_alarms"] == 0
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["exchanges"] == 2115000
    assert tot["blocks_ok"] == 1716000
    assert tot["block_dups"] == 3000
    assert tot["erases"] == 15000
    assert tot["resets"] == 9000
    assert tot["boots"] == 12000
    assert tot["power_cycles"] == 3000
    assert tot["negative_responses"] == 60000
    assert tot["positive_responses"] == 2055000
    assert tot["fault_events"] == 46400
    assert tot["wear_over_budget"] == 200
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.863
    assert tot["wilson95_upper_pct"] == 100.0
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_wilson95_upper_pct"] == 0.1279
    assert tot["normal_wilson95_upper_pct"] == 0.6362


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["exchanges_total"] == 141000
    assert n["blocks_ok_total"] == 114400
    assert n["block_dups_total"] == 200
    assert n["erases_total"] == 1000
    assert n["resets_total"] == 600
    assert n["boots_total"] == 800
    assert n["power_cycles_total"] == 200
    assert n["negative_responses_total"] == 4000
    assert n["positive_responses_total"] == 137000
    assert n["erase_wear_total"] == 1000
    assert n["event_count_total"] == 0


def test_run_experiment_normal_families(run: dict[str, Any]) -> None:
    fams = run["normal"]["families"]
    nom = fams["normal_nominal_download"]
    assert nom["trials"] == 200
    assert nom["exchanges_total"] == 52800
    assert nom["blocks_ok_total"] == 51200
    assert nom["erases_total"] == 200
    assert nom["resets_total"] == 200
    assert nom["boots_total"] == 200
    assert nom["negative_responses_total"] == 200
    assert nom["positive_responses_total"] == 52600
    assert nom["nrc_hist_total"] == {"115": 200}
    probe = fams["normal_validation_probes"]
    assert probe["exchanges_total"] == 20400
    assert probe["blocks_ok_total"] == 1600
    assert probe["block_dups_total"] == 200
    assert probe["negative_responses_total"] == 3200
    assert probe["positive_responses_total"] == 17200
    rec = fams["normal_recovery_flows"]
    assert rec["exchanges_total"] == 67800
    assert rec["blocks_ok_total"] == 61600
    assert rec["erases_total"] == 800
    assert rec["resets_total"] == 400
    assert rec["boots_total"] == 600
    assert rec["power_cycles_total"] == 200
    assert rec["negative_responses_total"] == 600
    assert rec["positive_responses_total"] == 67200


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_target_detected_isolated(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == DEFAULT_TRIALS
    assert s["detected"] == DEFAULT_TRIALS
    assert s["isolated"] == DEFAULT_TRIALS
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["extra_reasons"] == []
    assert s["control_trials"] == DEFAULT_TRIALS
    assert s["control_false_alarms"] == 0
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["wilson95_upper_pct"] == 100.0
    assert s["affected_domains"] == s["expected_affected"]
    assert list(s["reason_hist"]) == s["expected_reasons"]
    assert s["reason_hist"][s["expected_reasons"][0]] == DEFAULT_TRIALS
    assert s["blast_radius"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["wear_over_budget"] == 0
    assert s["erase_wear"]["median"] == 5.0


@pytest.mark.parametrize("key", LIMIT_KEYS)
def test_scenario_limitation_not_detected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["limitation"] is True
    assert s["detect_expected"] is False
    assert s["trials"] == DEFAULT_TRIALS
    assert s["detected"] == 0
    assert s["detection_rate_pct"] == 0.0
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["isolated"] == DEFAULT_TRIALS
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["reason_hist"] == {}
    assert s["affected_domains"] == []
    assert s["extra_reasons"] == []
    assert s["first_detection_latency_ms"] is None
    assert s["recovery_time_ms"] is None
    assert s["erase_wear"] == {"median": 20.0, "min": 20.0, "max": 20.0}
    assert s["wear_over_budget"] == DEFAULT_TRIALS
    assert s["control_false_alarms"] == 0


def test_scenario_latency_table(run: dict[str, Any]) -> None:
    s = run["scenarios"]
    first = {
        k: s[k]["first_detection_latency_ms"]["median"]
        for k in TARGET_KEYS
    }
    assert first == {
        "addr_out_of_range_accepted": 160.0,
        "length_out_of_range_accepted": 360.0,
        "alignment_violation_accepted": 760.0,
        "unauthorized_session_request": 1200.0,
        "bsc_skip_accepted": 1000.0,
        "bsc_duplicate_rejected": 1672.0,
        "bsc_wrap_error": 2248.0,
        "max_block_length_exceeded": 1224.0,
        "resend_after_abort_mismatch": 272.0,
        "transfer_exit_early_accepted": 1896.0,
        "checksum_fail_accepted": 304.0,
        "flash_write_bitflip_undetected": 1000.0,
        "power_loss_incomplete_flag_missing": 1000.0,
        "nrc_mapping_error": 160.0,
    }
    rec = {
        k: s[k]["recovery_time_ms"]["median"] for k in TARGET_KEYS
    }
    assert rec == {
        "addr_out_of_range_accepted": 2836.0,
        "length_out_of_range_accepted": 3236.0,
        "alignment_violation_accepted": 3636.0,
        "unauthorized_session_request": 4396.0,
        "bsc_skip_accepted": 6332.0,
        "bsc_duplicate_rejected": 6108.0,
        "bsc_wrap_error": 6332.0,
        "max_block_length_exceeded": 6332.0,
        "resend_after_abort_mismatch": 7692.0,
        "transfer_exit_early_accepted": 7392.0,
        "checksum_fail_accepted": 8156.0,
        "flash_write_bitflip_undetected": 6332.0,
        "power_loss_incomplete_flag_missing": 7856.0,
        "nrc_mapping_error": 3636.0,
    }


def test_scenario_fault_event_counts(run: dict[str, Any]) -> None:
    s = run["scenarios"]
    ev = {k: s[k]["event_count"]["median"] for k in TARGET_KEYS}
    assert ev["addr_out_of_range_accepted"] == 1.0
    assert ev["length_out_of_range_accepted"] == 2.0
    assert ev["unauthorized_session_request"] == 3.0
    assert ev["bsc_skip_accepted"] == 11.0
    assert ev["bsc_wrap_error"] == 18.0
    assert ev["max_block_length_exceeded"] == 10.0
    assert ev["flash_write_bitflip_undetected"] == 173.0
    assert ev["nrc_mapping_error"] == 5.0
    assert s["erase_wear_unobservable"]["event_count"]["median"] == 0.0


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 1332


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups == {
        "model": {"total": 230, "passed": 230},
        "normal": {"total": 90, "passed": 90},
        "scenario": {"total": 736, "passed": 736},
        "contract": {"total": 206, "passed": 206},
        "replay": {"total": 70, "passed": 70},
    }


def test_gate_detects_tampered_run(
    run: dict[str, Any], gate_checks: list[dict[str, Any]]
) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["totals"]["detected"] = 2799
    bad["scenarios"]["addr_out_of_range_accepted"]["detected"] = 199
    checks = G.evaluate(bad)
    assert any(not c["ok"] for c in checks)
    ids = {c["id"] for c in checks if not c["ok"]}
    assert "scenario.addr_out_of_range_accepted.detected" in ids
    assert "contract.totals.detected" in ids


def test_gate_report_text(
    run: dict[str, Any], gate_checks: list[dict[str, Any]]
) -> None:
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": gate_checks,
        "summary": {
            "passed": len(gate_checks),
            "total": len(gate_checks),
            "failed": 0,
            "verdict": "PASS",
        },
    }
    text = G.render_text(gate)
    assert "차량 SW QA #18" in text
    assert "PASS (1332/1332)" in text
    assert "addr_out_of_range_accepted" in text
    assert "erase_wear_unobservable" in text


def test_vectors_contract_consistency(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["memory"]["app_base"] == APP_BASE
    assert vec["memory"]["app_end"] == APP_END
    assert vec["memory"]["align"] == ALIGN
    assert vec["memory"]["max_block_length"] == MAX_BLOCK_LENGTH == 34
    assert vec["memory"]["max_blocks"] == MAX_BLOCKS == 256
    assert vec["memory"]["bitflip_offset"] == BITFLIP_OFFSET == 3168
    assert vec["memory"]["erase_budget"] == ERASE_BUDGET == 16
    assert vec["phases"]["sim_end"] == M.SIM_END_MS
    assert vec["phases"]["probe_mid"] == M.PROBE_MID
    assert len(vec["probe_vectors"]) == 34
    assert vec["seeds"]["seed"] == "AFC1DEE7"
    assert vec["seeds"]["key"] == "681804DF"
    assert vec["seeds"]["wrong_key"] == "6818045F"
    assert vec["image"]["crc"] == "FE4AA4E0"
    assert vec["image"]["bad_crc"] == "19009515"
    assert len(vec["reasons"]) == 15
    assert vec["replay"]["equal"] is True
    assert vec["replay"]["digest_a"] == (
        "3da82cc3867fedb1d68348c5d66c4d1a4f36ae079bdffcf69530f2a672054741"
    )
    assert vec["trace"]["event_count"] == 64
    assert vec["trace"]["first_fault"] == {
        "t": 2536,
        "kind": "fault",
        "detail": "addr_out_of_range_accepted",
    }
    assert vec["trace"]["kinds"] == ["boot", "fault", "phase", "power", "req"]


def test_gate_contract_matches_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert G.META_CONTRACT["base_seed"] == BASE_SEED
    assert G.META_CONTRACT["scenario_order"] == list(M.SCENARIO_ORDER)
    assert G.MEMORY_CONTRACT == vec["memory"]
    assert G.PHASES_CONTRACT == vec["phases"]
    assert G.IMAGE_CONTRACT == vec["image"]
    assert G.PROBE_CONTRACT == vec["probe_vectors"]
    assert G.WILSON_CONTRACT == vec["wilson"]
    assert G.REPLAY_CONTRACT["digest"] == vec["replay"]["digest_a"]
    assert set(G.SCENARIO_CONTRACT) == set(M.SCENARIO_ORDER)
    assert G.TOTALS_CONTRACT == run["totals"]


def test_wilson_in_gate_recompute_inputs() -> None:
    assert G.WILSON_INPUTS == {
        "zero_n600": (0, 600),
        "zero_n200": (0, 200),
        "full_n200": (200, 200),
        "n180_n200": (180, 200),
        "zero_n3000": (0, 3000),
    }
    assert EMPTY_FAULTS == frozenset()
    assert NRC_REQUEST_OUT_OF_RANGE == 0x31
    assert NRC_REQUEST_SEQUENCE_ERROR == 0x24
    assert NRC_SECURITY_ACCESS_DENIED == 0x33
    assert NRC_SERVICE_NOT_SUPPORTED_IN_ACTIVE_SESSION == 0x7F
    assert NRC_WRONG_BLOCK_SEQUENCE_COUNTER == 0x73
    assert NRC_INVALID_KEY == 0x35
    assert NRC_INCORRECT_MSG_LENGTH == 0x13
    assert NRC_GENERAL_PROGRAMMING_FAILURE == 0x72
    assert NRC_CONDITIONS_NOT_CORRECT == 0x22
    assert SESSION_EXTENDED == 3
