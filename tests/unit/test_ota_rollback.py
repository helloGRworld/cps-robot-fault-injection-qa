"""차량 SW QA #4 — 가상 OTA/부트로더 A/B 슬롯·안티롤백·전원 차단 복구 단위 테스트.

이미지 헤더·SHA-256·모의 HMAC-SHA256 서명, 메타데이터 2뱅크(CRC-32), 부트로더
상태기(시험 부팅·커밋·워치독·시험 한도 롤백·안티롤백·SAFE_RECOVERY), 결함 시나리오
12종과 게이트 코덱·프로토콜 검사를 확인한다.
"""

from __future__ import annotations

import hashlib
import zlib
from typing import Any

import pytest

from experiments.vehicle_sw.ota_rollback import bootloader as B
from experiments.vehicle_sw.ota_rollback import gate_ota04 as G
from experiments.vehicle_sw.ota_rollback import ota_sim as M
from experiments.vehicle_sw.ota_rollback.bootloader import (
    CHUNKS_PER_IMAGE,
    DEFAULT_HW_ID,
    HEADER_LEN,
    MAX_TRIAL_BOOTS,
    PAYLOAD_LEN,
    PREFIX_LEN,
    SIGNATURE_LEN,
    BootloaderDevice,
    BootMetadata,
    BootOutcome,
    MetadataStore,
    SlotMeta,
    SlotState,
    SplitMix64,
    build_image,
    decode_bank,
    encode_bank,
    flip_payload_bit,
    flip_signature_bit,
    hmac_sha256,
    parse_header,
    verify_image,
)


def _fresh(seed: int = 1) -> BootloaderDevice:
    dev = BootloaderDevice(hw_id=DEFAULT_HW_ID)
    dev.provision(SplitMix64(seed))
    return dev


def _image(
    seed: int = 2, version: int = 2, security_version: int = 2, hw_id: str = "HW01"
) -> bytes:
    payload = SplitMix64(seed).randbytes(PAYLOAD_LEN)
    return build_image(
        payload,
        image_version=version,
        security_version=security_version,
        hw_id=hw_id,
    )


def _staged(seed: int = 1, image_seed: int = 2) -> BootloaderDevice:
    dev = _fresh(seed)
    stage = dev.ota_stage(_image(image_seed))
    assert stage.ok is True
    return dev


def _committed_v2(seed: int = 1, image_seed: int = 2) -> BootloaderDevice:
    dev = _staged(seed, image_seed)
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    assert cycle.outcome is BootOutcome.COMMITTED
    return dev


def _sample_meta() -> BootMetadata:
    return BootMetadata(
        seq=1,
        active_slot="A",
        pending_slot=None,
        trial_boots=0,
        anti_rollback_version=1,
        slots={
            "A": SlotMeta(
                state=SlotState.VALID,
                image_version=1,
                security_version=1,
                payload_sha256="0" * 64,
                image_len=HEADER_LEN + PAYLOAD_LEN,
            ),
            "B": SlotMeta(),
        },
    )


# ── 1. 이미지 코덱 ───────────────────────────────────────────────────────────
def test_sha256_standard_vector() -> None:
    assert (
        hashlib.sha256(b"abc").hexdigest()
        == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_hmac_sha256_rfc4231_tc2() -> None:
    digest = hmac_sha256(b"Jefe", b"what do ya want for nothing?").hex()
    assert (
        digest
        == "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
    )


def test_header_layout_constants() -> None:
    assert PREFIX_LEN == 48
    assert SIGNATURE_LEN == 32
    assert HEADER_LEN == 80
    assert B.IMAGE_BYTES == 16464
    assert CHUNKS_PER_IMAGE == 5
    assert MAX_TRIAL_BOOTS == 2
    assert B.BANK_COUNT == 2


def test_build_image_length_and_parse_roundtrip() -> None:
    raw = _image(3)
    assert len(raw) == HEADER_LEN + PAYLOAD_LEN
    header = parse_header(raw)
    assert header is not None
    assert header.magic == b"OTA4"
    assert header.hw_id == "HW01"
    assert header.image_version == 2
    assert header.security_version == 2
    assert header.payload_len == PAYLOAD_LEN
    assert header.signature == raw[PREFIX_LEN:HEADER_LEN]


def test_image_prefix_vector() -> None:
    raw = _image(5)
    assert raw[:16].hex().upper() == "4F544134485730310002000200004000"
    assert raw[:4] == b"OTA4"


def test_parse_header_rejects_short_and_bad_magic() -> None:
    raw = _image(5)
    assert parse_header(raw[: HEADER_LEN - 1]) is None
    assert parse_header(b"XXXX" + raw[4:]) is None


def test_verify_valid_image_ok() -> None:
    result = verify_image(_image(5), anti_rollback_version=2)
    assert result.ok is True
    assert result.reason == "ok"
    assert result.header is not None


def test_verify_truncated_header() -> None:
    raw = _image(5)
    assert verify_image(raw[: HEADER_LEN - 1], anti_rollback_version=2).reason == (
        "truncated"
    )


def test_verify_truncated_payload() -> None:
    raw = _image(5)
    assert verify_image(raw[:-1], anti_rollback_version=2).reason == "truncated"


def test_verify_bad_magic() -> None:
    raw = _image(5)
    assert verify_image(bytes([0x58]) + raw[1:], anti_rollback_version=2).reason == (
        "format_error"
    )


def test_verify_hw_mismatch() -> None:
    raw = _image(5)
    result = verify_image(raw, device_hw_id="HW02", anti_rollback_version=2)
    assert result.reason == "hw_mismatch"


def test_verify_anti_rollback() -> None:
    raw = _image(5, 2, 2)
    assert verify_image(raw, anti_rollback_version=3).reason == "anti_rollback"
    assert verify_image(raw, anti_rollback_version=2).ok is True


def test_verify_hash_tamper() -> None:
    raw = _image(5)
    tampered = flip_payload_bit(raw, 1234)
    assert verify_image(tampered, anti_rollback_version=2).reason == "hash_mismatch"


def test_verify_signature_tamper() -> None:
    raw = _image(5)
    tampered = flip_signature_bit(raw, 7)
    assert verify_image(tampered, anti_rollback_version=2).reason == (
        "signature_invalid"
    )


def test_verify_wrong_key() -> None:
    payload = SplitMix64(9).randbytes(PAYLOAD_LEN)
    raw = build_image(
        payload,
        image_version=2,
        security_version=2,
        material=B.WRONG_TEST_MATERIAL,
    )
    assert verify_image(raw, anti_rollback_version=2).reason == (
        "signature_invalid"
    )


def test_verify_detects_header_tamper_by_signature() -> None:
    raw = _image(5, 2, 2)
    tampered = bytes(raw[:8]) + bytes([0, 3]) + raw[10:]
    assert verify_image(tampered, anti_rollback_version=2).reason == (
        "signature_invalid"
    )


def test_verify_checks_hash_before_signature() -> None:
    raw = _image(5)
    both = flip_signature_bit(flip_payload_bit(raw, 5), 5)
    assert verify_image(both, anti_rollback_version=2).reason == "hash_mismatch"


def test_flip_bit_out_of_range_raises() -> None:
    raw = _image(5)
    with pytest.raises(ValueError):
        B.flip_bit(raw, len(raw) * 8)
    with pytest.raises(ValueError):
        B.flip_payload_bit(raw[:HEADER_LEN], 0)


# ── 2. 메타데이터 2뱅크 ──────────────────────────────────────────────────────
def test_metadata_encode_decode_roundtrip() -> None:
    meta = _sample_meta()
    record = encode_bank(meta)
    assert record[:4] == (zlib.crc32(record[4:]) & 0xFFFFFFFF).to_bytes(4, "big")
    assert decode_bank(record) == meta


def test_metadata_crc_detect_single_bit() -> None:
    record = encode_bank(_sample_meta())
    bad = bytes([record[0] ^ 0x01]) + record[1:]
    assert decode_bank(bad) is None
    assert decode_bank(None) is None
    assert decode_bank(b"") is None


def test_metadata_decode_rejects_bad_schema() -> None:
    record = encode_bank(_sample_meta())
    payload = b'{"seq": 1}'
    fake = (zlib.crc32(payload) & 0xFFFFFFFF).to_bytes(4, "big") + payload
    assert decode_bank(fake) is None
    assert decode_bank(record[:3]) is None


def test_metadata_store_blank_and_first_write() -> None:
    store = MetadataStore()
    blank = store.load()
    assert blank.meta is None
    assert blank.reason == "blank"
    assert blank.recovered is False
    store.write(_sample_meta())
    load = store.load()
    assert load.meta is not None
    assert load.seq == 1
    assert load.reason == "ok"
    assert load.valid_banks == (0,)


def test_metadata_store_alternates_banks() -> None:
    store = MetadataStore()
    meta = _sample_meta()
    store.write(meta)
    store.write(B.replace(meta, seq=2))
    assert store.next_bank == 0
    assert store.banks[0] is not None
    assert store.banks[1] is not None


def test_metadata_store_newest_seq_wins() -> None:
    store = MetadataStore()
    meta = _sample_meta()
    store.write(meta)
    store.write(B.replace(meta, seq=7, pending_slot="B", trial_boots=1))
    load = store.load()
    assert load.seq == 7
    assert load.meta is not None
    assert load.meta.pending_slot == "B"


def test_metadata_store_corrupt_bank_fallback() -> None:
    store = MetadataStore()
    meta = _sample_meta()
    store.write(meta)
    store.write(B.replace(meta, seq=3, pending_slot="B", trial_boots=1))
    assert store.corrupt_bank(1, 0) is True
    load = store.load()
    assert load.meta is not None
    assert load.seq == 1
    assert load.recovered is True
    assert load.reason == "bank_crc_fallback"
    assert load.corrupted_banks == (1,)


def test_metadata_store_both_banks_corrupt() -> None:
    store = MetadataStore()
    meta = _sample_meta()
    store.write(meta)
    store.write(B.replace(meta, seq=2))
    store.corrupt_bank(0, 5)
    store.corrupt_bank(1, 5)
    load = store.load()
    assert load.meta is None
    assert load.reason == "no_valid_bank"
    assert load.recovered is False


def test_metadata_store_corrupt_blank_bank_returns_false() -> None:
    store = MetadataStore()
    assert store.corrupt_bank(0, 0) is False


def test_metadata_store_drop_and_tear_faults() -> None:
    store = MetadataStore()
    meta = _sample_meta()
    store.pending_fault = "drop"
    assert store.write(meta) == "dropped"
    assert store.dropped_writes == 1
    assert store.banks[0] is None
    store.pending_fault = "tear"
    assert store.write(meta) == "torn"
    assert store.torn_writes == 1
    assert store.load().meta is None


# ── 3. 부트로더 상태기 ───────────────────────────────────────────────────────
def test_provision_state() -> None:
    dev = _fresh()
    load = dev.store.load()
    meta = load.meta
    assert meta is not None
    assert meta.seq == 1
    assert meta.active_slot == "A"
    assert meta.pending_slot is None
    assert meta.anti_rollback_version == 1
    assert meta.slots["A"].state == SlotState.VALID
    assert meta.slots["B"].state == SlotState.EMPTY
    assert dev.final_state() == "A:v1"
    assert dev.hazard_free() is True


def test_boot_without_metadata_enters_safe_recovery() -> None:
    dev = BootloaderDevice()
    report = dev.boot_once()
    assert report.outcome is BootOutcome.SAFE_RECOVERY
    assert report.reason == "safe_recovery_metadata"
    assert dev.safe_recovery is True
    assert dev.final_state() == "SAFE_RECOVERY"


def test_boot_ok_no_pending() -> None:
    dev = _fresh()
    dev.reboot()
    report = dev.boot_once()
    assert report.outcome is BootOutcome.BOOT_OK
    assert report.slot == "A"
    assert report.image_version == 1
    assert report.reason == "ok"
    assert dev.fault_signals() == []


def test_ota_stage_sets_pending() -> None:
    dev = _fresh()
    stage = dev.ota_stage(_image())
    assert stage.ok is True
    assert stage.reason == "staged"
    assert stage.target == "B"
    assert dev.meta is not None
    assert dev.meta.seq == 2
    assert dev.meta.active_slot == "A"
    assert dev.meta.pending_slot == "B"
    assert dev.meta.trial_boots == 0
    assert dev.meta.slots["B"].state == SlotState.PENDING
    assert dev.hazard_free() is False


def test_ota_stage_stays_on_active_slot() -> None:
    dev = _committed_v2()
    stage = dev.ota_stage(_image(seed=3, version=3, security_version=3))
    assert stage.ok is True
    assert stage.target == "A"
    assert dev.meta is not None
    assert dev.meta.active_slot == "B"
    assert dev.meta.pending_slot == "A"


@pytest.mark.parametrize(
    ("raw_kind", "reason"),
    [
        ("truncated", "truncated"),
        ("hw", "hw_mismatch"),
        ("anti", "anti_rollback"),
        ("hash", "hash_mismatch"),
        ("signature", "signature_invalid"),
    ],
)
def test_ota_stage_rejects_bad_image(raw_kind: str, reason: str) -> None:
    dev = _fresh()
    raw = _image()
    if raw_kind == "truncated":
        bad = raw[:-1]
    elif raw_kind == "hw":
        bad = _image(hw_id="HW02")
    elif raw_kind == "anti":
        bad = _image(version=1, security_version=0)
    elif raw_kind == "hash":
        bad = flip_payload_bit(raw, 9)
    else:
        bad = flip_signature_bit(raw, 9)
    stage = dev.ota_stage(bad)
    assert stage.rejected is True
    assert stage.reason == reason
    assert dev.meta is not None
    assert dev.meta.pending_slot is None
    assert len(dev.flash["B"]) == 0


def test_stage_power_loss_leaves_partial_slot_and_no_pending() -> None:
    dev = _fresh()
    raw = _image()
    stage = dev.ota_stage(raw, stop_after_chunks=2)
    assert stage.power_loss is True
    assert stage.reason == "power_loss_staging"
    assert dev.meta is not None
    assert dev.meta.pending_slot is None
    assert len(dev.flash["B"]) == 2 * B.CHUNK_SIZE
    assert dev.fault_signals() == []
    assert [r for _, r in dev.events][-1] == "power_loss_staging"


def test_boot_erases_dirty_inactive_slot() -> None:
    dev = _fresh()
    dev.ota_stage(_image(), stop_after_chunks=2)
    dev.reboot()
    report = dev.boot_once()
    assert report.outcome is BootOutcome.BOOT_OK
    assert report.slot == "A"
    assert report.dirty_erased == "B"
    assert len(dev.flash["B"]) == 0
    assert [r for _, r in dev.fault_signals()] == ["dirty_staging_erased"]
    assert dev.hazard_free() is True


def test_trial_boot_increments_and_index() -> None:
    dev = _staged()
    dev.reboot()
    first = dev.boot_once()
    second = dev.boot_once()
    assert first.outcome is BootOutcome.TRIAL_BOOT
    assert first.trial_index == 1
    assert second.trial_index == 2
    assert dev.meta is not None
    assert dev.meta.trial_boots == 2
    assert dev.running_slot == "B"
    assert dev.running_version == 2


def test_commit_activates_new_slot_and_advances_anti_rollback() -> None:
    dev = _staged()
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    commit = dev.commit_boot()
    meta = dev.store.load().meta
    assert commit.committed is True
    assert commit.slot == "B"
    assert meta is not None
    assert meta.active_slot == "B"
    assert meta.pending_slot is None
    assert meta.trial_boots == 0
    assert meta.anti_rollback_version == 2
    assert meta.slots["B"].state == SlotState.VALID
    assert meta.slots["A"].state == SlotState.VALID
    assert dev.final_state() == "B:v2"
    assert dev.hazard_free() is True


def test_commit_without_pending_refused() -> None:
    dev = _fresh()
    commit = dev.commit_boot()
    assert commit.committed is False
    assert commit.reason == "no_pending"


def test_trial_exhausted_auto_rollback() -> None:
    dev = _staged()
    dev.reboot()
    cycle = dev.power_cycle(health=False)
    meta = dev.store.load().meta
    assert cycle.outcome is BootOutcome.ROLLED_BACK
    assert cycle.slot == "A"
    assert cycle.image_version == 1
    assert cycle.reason == "trial_exhausted"
    assert cycle.trial_count == MAX_TRIAL_BOOTS
    assert cycle.boots == 3
    assert meta is not None
    assert meta.pending_slot is None
    assert meta.anti_rollback_version == 1
    assert meta.slots["B"].state == SlotState.INVALID
    assert [r for _, r in dev.fault_signals()] == ["trial_exhausted"]
    assert dev.final_state() == "A:v1"
    assert dev.hazard_free() is True


def test_repeated_health_failures_count_watchdogs() -> None:
    dev = _staged()
    dev.reboot()
    cycle = dev.power_cycle(health=False)
    assert dev.watchdogs == 2
    assert dev.health_checks == 2
    assert cycle.outcome is BootOutcome.ROLLED_BACK


def test_update_after_rollback_works() -> None:
    dev = _staged()
    dev.reboot()
    dev.power_cycle(health=False)
    stage = dev.ota_stage(_image(seed=3, version=3, security_version=3))
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    meta = dev.store.load().meta
    assert stage.ok is True
    assert cycle.outcome is BootOutcome.COMMITTED
    assert dev.final_state() == "B:v3"
    assert meta is not None
    assert meta.anti_rollback_version == 3


def test_pending_verify_failure_rolls_back_to_active() -> None:
    dev = _staged()
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), 100))
    dev.reboot()
    report = dev.boot_once()
    meta = dev.store.load().meta
    assert report.outcome is BootOutcome.ROLLED_BACK
    assert report.slot == "A"
    assert report.reason == "hash_mismatch"
    assert meta is not None
    assert meta.pending_slot is None
    assert meta.slots["B"].state == SlotState.INVALID
    assert dev.hazard_free() is True


def test_anti_rollback_blocks_downgrade_at_ota() -> None:
    dev = _committed_v2()
    old = build_image(
        SplitMix64(11).randbytes(PAYLOAD_LEN),
        image_version=1,
        security_version=1,
    )
    stage = dev.ota_stage(old)
    assert stage.rejected is True
    assert stage.reason == "anti_rollback"
    assert dev.meta is not None
    assert dev.meta.pending_slot is None
    assert dev.final_state() == "B:v2"


def test_anti_rollback_blocks_old_slot_fallback_after_commit() -> None:
    dev = _committed_v2()
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), 55))
    dev.reboot()
    report = dev.boot_once()
    signals = [r for _, r in dev.fault_signals()]
    assert report.outcome is BootOutcome.SAFE_RECOVERY
    assert report.reason == "both_slots_invalid"
    assert "hash_mismatch" in signals
    assert "anti_rollback" in signals
    assert "both_slots_invalid" in signals


def test_metadata_corruption_falls_back_and_recommits() -> None:
    dev = _committed_v2()
    active_bank = dev.store.next_bank ^ 1
    dev.store.corrupt_bank(active_bank, 42)
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    signals = [r for _, r in dev.fault_signals()]
    assert cycle.outcome is BootOutcome.COMMITTED
    assert cycle.metadata_recovered is True
    assert cycle.trial_count == 1
    assert dev.final_state() == "B:v2"
    assert "metadata_crc_fallback" in signals
    assert dev.hazard_free() is True


def test_torn_commit_write_triggers_fallback_and_retry() -> None:
    dev = _staged()
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    dev.store.pending_fault = "tear"
    torn = dev.commit_boot()
    assert torn.committed is False
    assert torn.reason == "commit_not_persisted"
    assert torn.metadata_recovered is True
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    assert cycle.outcome is BootOutcome.COMMITTED
    assert dev.final_state() == "B:v2"
    assert dev.trial_boots_run == 2


def test_dropped_commit_write_detected_by_readback() -> None:
    dev = _staged()
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    dev.store.pending_fault = "drop"
    dropped = dev.commit_boot()
    assert dropped.committed is False
    assert dropped.reason == "commit_not_persisted"
    assert dev.meta is not None
    assert dev.meta.active_slot == "A"
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    assert cycle.outcome is BootOutcome.COMMITTED
    assert dev.final_state() == "B:v2"
    assert dev.trial_boots_run == 2
    assert dev.hazard_free() is True


def test_double_fault_enters_safe_recovery() -> None:
    dev = _staged()
    dev.flash["A"] = bytearray(flip_payload_bit(bytes(dev.flash["A"]), 11))
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), 17))
    dev.reboot()
    report = dev.boot_once()
    signals = [r for _, r in dev.fault_signals()]
    assert report.outcome is BootOutcome.SAFE_RECOVERY
    assert report.reason == "both_slots_invalid"
    assert signals.count("hash_mismatch") == 2
    assert "both_slots_invalid" in signals
    assert dev.final_state() == "SAFE_RECOVERY"


def test_both_metadata_banks_corrupt_safe_recovery() -> None:
    dev = _fresh()
    dev.store.corrupt_bank(0, 2)
    dev.reboot()
    report = dev.boot_once()
    assert report.outcome is BootOutcome.SAFE_RECOVERY
    assert report.reason == "safe_recovery_metadata"
    assert dev.safe_recovery is True


def test_hazard_free_and_final_state_helpers() -> None:
    dev = _fresh()
    assert dev.final_state() == "A:v1"
    assert dev.hazard_free() is True
    dev.ota_stage(_image())
    assert dev.hazard_free() is False
    dev.reboot()
    dev.power_cycle(health=True)
    assert dev.final_state() == "B:v2"
    assert dev.hazard_free() is True
    dev.safe_recovery = True
    assert dev.final_state() == "SAFE_RECOVERY"
    dev.running_slot = None
    dev.safe_recovery = False
    assert dev.final_state() == "NONE"


def test_power_cycle_commits_after_one_trial() -> None:
    dev = _staged()
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    assert cycle.outcome is BootOutcome.COMMITTED
    assert cycle.trial_count == 1
    assert cycle.boots == 1
    assert cycle.metadata_recovered is False
    assert dev.running_slot == "B"


# ── 4. 시나리오·시뮬레이션 ──────────────────────────────────────────────────
def test_scenario_count_and_unique_keys() -> None:
    assert len(M.SCENARIOS) == 12
    assert len({s.key for s in M.SCENARIOS}) == 12
    assert len({s.fault_kind for s in M.SCENARIOS}) == 12
    assert set(M._RUNNERS) == {s.key for s in M.SCENARIOS}
    limitation = [s for s in M.SCENARIOS if s.detection == "limitation"]
    assert [s.key for s in limitation] == [
        "double_fault_both_slots_unbootable"
    ]
    assert all(s.limitation for s in limitation)


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIOS])
def test_scenario_trial_zero(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    index = [s.key for s in M.SCENARIOS].index(key)
    seed = M._trial_seed(M.BASE_SEED, 100 + index * 2, 0)
    outcome = M.run_trial(key, SplitMix64(seed), inject=True)
    assert outcome.detected is True
    assert outcome.reason == spec.expected_reason
    assert outcome.final_state == spec.expected_final_state
    assert outcome.hazard_free is True
    assert outcome.latency_ms is not None
    low, high = G.LATENCY_WINDOWS_MS[key]
    assert low <= outcome.latency_ms <= high
    assert outcome.recovered is spec.recovered_expected


@pytest.mark.parametrize("key", [s.key for s in M.SCENARIOS])
def test_scenario_control_has_no_false_alarm(key: str) -> None:
    spec = M.SCENARIO_BY_KEY[key]
    index = [s.key for s in M.SCENARIOS].index(key)
    seed = M._trial_seed(M.BASE_SEED, 100 + index * 2 + 1, 0)
    false_alarm, final = M.control_false_alarm(spec, SplitMix64(seed))
    assert false_alarm is False
    assert final == spec.control_final_state


@pytest.mark.parametrize("name", M.NORMAL_SUITES)
def test_normal_suite_first_trials(name: str) -> None:
    runner = M._NORMAL_RUNNERS[name]
    for trial in range(3):
        seed = M._trial_seed(M.BASE_SEED, 1, trial)
        bad, detail = runner(SplitMix64(seed))
        assert bad is False, detail


def test_run_experiment_small_is_deterministic() -> None:
    first = M.run_experiment(normal_trials=1, fault_trials=1)
    second = M.run_experiment(normal_trials=1, fault_trials=1)
    assert first["scenario_order"] == second["scenario_order"]
    assert first["normal"]["trials"] == 3
    assert first["normal"]["false_alarms"] == 0
    assert first["totals"]["fault_scenarios"] == 12
    assert first["totals"]["fault_trials"] == 12
    assert first["totals"]["detected"] == 12
    assert first["totals"]["recovered"] == 11
    assert first["totals"]["limitation_scenarios"] == 1
    assert first["totals"]["control_false_alarms"] == 0
    for key in first["scenario_order"]:
        scn = first["scenarios"][key]
        assert scn["detected"] == second["scenarios"][key]["detected"]
        assert scn["latency_ms"] == second["scenarios"][key]["latency_ms"]
        assert scn["recovered"] == second["scenarios"][key]["recovered"]


def test_vectors_match_gate_constants() -> None:
    vectors = M._vectors()
    assert vectors["sha256_abc"] == G.SHA256_ABC
    assert vectors["hmac_rfc4231_tc2"] == G.HMAC_RFC4231_TC2
    assert vectors["image_prefix_hex"] == G.IMAGE_PREFIX_V2_HEX
    assert vectors["verify_ok"] is True
    assert vectors["metadata_fallback_seq"] == 1
    assert vectors["metadata_fallback_recovered"] is True
    assert vectors["metadata_bank_bytes"] == 361
    assert vectors["image_len"] == 16464


def test_wilson_upper_for_zero_of_600() -> None:
    upper = B.wilson_upper_pct(0, 600)
    assert upper == pytest.approx(0.6362, abs=1e-3)


def test_median_percentile_and_splitmix() -> None:
    values = [4.0, 1.0, 3.0, 2.0]
    assert B.median(values) == 2.5
    assert B.percentile(values, 0.0) == 1.0
    assert B.percentile(values, 1.0) == 4.0
    assert B.percentile(values, 0.5) == 2.5
    with pytest.raises(ValueError):
        B.median([])
    a = SplitMix64(20261228)
    b = SplitMix64(20261228)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    rng = SplitMix64(7)
    assert all(0 <= rng.randint(0, 9) <= 9 for _ in range(50))
    assert len(rng.randbytes(13)) == 13


def test_trial_outcome_reason_and_signals_for_watchdog() -> None:
    spec = M.SCENARIO_BY_KEY["watchdog_boot_loop_auto_rollback"]
    index = [s.key for s in M.SCENARIOS].index(spec.key)
    seed = M._trial_seed(M.BASE_SEED, 100 + index * 2, 0)
    outcome = M.run_trial(spec.key, SplitMix64(seed))
    assert outcome.reboots == 3
    assert outcome.boots == 3
    assert outcome.trial_boots == 2
    assert outcome.signals == ["trial_exhausted"]
    assert outcome.recovered is True


# ── 5. 게이트 코덱·프로토콜 검사 ──────────────────────────────────────────────
def test_gate_codec_and_protocol_checks_all_pass() -> None:
    checks: list[dict[str, Any]] = []
    G._codec_checks(checks, {"vectors": M._vectors()})
    G._protocol_checks(checks)
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 21 + 20


def test_gate_codec_check_catches_bad_verify_flag() -> None:
    checks: list[dict[str, Any]] = []
    vectors = M._vectors()
    vectors["verify_ok"] = False
    G._codec_checks(checks, {"vectors": vectors})
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == ["verify_ok"]


def test_gate_replay_check_passes() -> None:
    checks: list[dict[str, Any]] = []
    G._replay_check(checks, M.BASE_SEED)
    assert len(checks) == 1
    assert checks[0]["ok"] is True


def test_gate_outcome_list_matches_enum() -> None:
    assert sorted(G.ALL_OUTCOMES) == sorted(o.value for o in BootOutcome)
