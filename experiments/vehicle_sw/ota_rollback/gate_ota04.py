"""차량 SW QA #4 게이트 — 가상 OTA/부트로더 A/B 슬롯·안티롤백 검증의 수치 계약.

`ota_sim.run_experiment()` 결과(run.json)를 입력으로 이미지 코덱(SHA-256 ·
HMAC-SHA256 서명 · 헤더 벡터)·메타데이터 2뱅크(CRC-32)·부트로더 상태기(시험
부팅 · 커밋 · 워치독·시험 한도 롤백 · 안티롤백 · SAFE_RECOVERY)·정상 시퀀스
3갈래·결함 시나리오 12종·정상 대조·재현·설정 계약을 채점하고 `gate.json` 과
텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/ota_rollback/gate_ota04.py \\
        --json reports/vehicle-sw-ota04/run.json \\
        --gate-json reports/vehicle-sw-ota04/gate.json \\
        --txt reports/vehicle-sw-ota04/gate-run.txt
    python3 experiments/vehicle_sw/ota_rollback/gate_ota04.py \\
        --from-json reports/vehicle-sw-ota04/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.ota_rollback import bootloader as B
from experiments.vehicle_sw.ota_rollback import ota_sim as M
from experiments.vehicle_sw.ota_rollback.bootloader import (
    BANK_COUNT,
    CHUNK_SIZE,
    CHUNKS_PER_IMAGE,
    DEFAULT_HW_ID,
    HEADER_LEN,
    IMAGE_BYTES,
    MAX_TRIAL_BOOTS,
    PAYLOAD_LEN,
    PREFIX_LEN,
    SIGNATURE_LEN,
    SIM_KEY_ID,
    BootloaderDevice,
    BootMetadata,
    BootOutcome,
    SlotMeta,
    SlotState,
    SplitMix64,
    build_image,
    decode_bank,
    encode_bank,
    flip_payload_bit,
    flip_signature_bit,
    hmac_sha256,
    verify_image,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-ota04" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-ota04" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-ota04" / "gate-run.txt"

SHA256_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
HMAC_RFC4231_TC2 = (
    "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
)
IMAGE_PREFIX_V2_HEX = "4F544134485730310002000200004000"

# 시나리오별 지연 중앙(ms) 기대 창 — 고정 시드 실측에서 뽑은 수치 계약.
LATENCY_WINDOWS_MS: dict[str, tuple[float, float]] = {
    "download_truncation": (12.0, 13.0),
    "image_hash_tamper": (12.0, 13.0),
    "bad_signature": (12.0, 13.0),
    "anti_rollback_downgrade": (12.0, 13.0),
    "incompatible_hw_id": (12.0, 13.0),
    "metadata_crc_corruption": (103.0, 105.0),
    "power_loss_mid_write": (118.0, 121.0),
    "power_loss_before_boot_commit": (577.0, 583.0),
    "watchdog_boot_loop_auto_rollback": (1278.0, 1285.0),
    "slot_swap_stuck": (11.0, 13.0),
    "double_fault_both_slots_unbootable": (136.0, 139.0),
    "torn_metadata_write": (11.0, 13.0),
}

CLOCK_CONTRACT: dict[str, float] = {
    "meta_load": 3.0,
    "meta_write": 8.0,
    "meta_readback": 3.0,
    "erase": 15.0,
    "chunk_write": 20.0,
    "verify": 12.0,
    "boot": 250.0,
    "health": 100.0,
    "watchdog": 300.0,
    "reboot": 100.0,
    "op_jitter": 1.0,
}

ALL_OUTCOMES: tuple[str, ...] = tuple(o.value for o in BootOutcome)


def _add(
    checks: list[dict[str, Any]],
    cid: str,
    group: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool,
) -> None:
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _hex(data: bytes) -> str:
    return data.hex().upper()


def _vec_payload() -> bytes:
    return bytes((i * 7 + 3) & 0xFF for i in range(PAYLOAD_LEN))


def _vec_image() -> bytes:
    return build_image(_vec_payload(), image_version=2, security_version=2)


# ── 이미지·메타데이터 코덱 ───────────────────────────────────────────────────
def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vectors = run.get("vectors", {})
    sha_abc = hashlib.sha256(b"abc").hexdigest()
    _add(
        checks,
        "sha256_vector",
        "codec",
        "SHA-256('abc') 표준 벡터",
        SHA256_ABC[:16] + "…",
        sha_abc[:16] + "…",
        sha_abc == SHA256_ABC and vectors.get("sha256_abc") == SHA256_ABC,
    )
    hmac_vec = hmac_sha256(b"Jefe", b"what do ya want for nothing?").hex()
    _add(
        checks,
        "hmac_sha256_vector",
        "codec",
        "HMAC-SHA256 RFC 4231 TC2 벡터",
        HMAC_RFC4231_TC2[:16] + "…",
        hmac_vec[:16] + "…",
        hmac_vec == HMAC_RFC4231_TC2 and vectors.get("hmac_rfc4231_tc2") == hmac_vec,
    )
    layout = (
        PREFIX_LEN,
        SIGNATURE_LEN,
        HEADER_LEN,
        PAYLOAD_LEN,
        IMAGE_BYTES,
        CHUNK_SIZE,
        CHUNKS_PER_IMAGE,
    )
    _add(
        checks,
        "header_layout_lengths",
        "codec",
        "헤더 48+32=80 · 페이로드 16,384 · 이미지 16,464바이트 · 4,096바이트 5청크",
        "48/32/80/16384/16464/4096/5",
        "/".join(str(x) for x in layout),
        layout == (48, 32, 80, 16384, 16464, 4096, 5)
        and vectors.get("header_len") == 80
        and vectors.get("image_len") == 16464
        and vectors.get("chunks_per_image") == 5,
    )
    raw = _vec_image()
    _add(
        checks,
        "image_prefix_vector",
        "codec",
        "헤더 접두 16바이트 — OTA4·HW01·v2·sec2·payload_len 0x4000",
        IMAGE_PREFIX_V2_HEX,
        _hex(raw[:16]),
        _hex(raw[:16]) == IMAGE_PREFIX_V2_HEX
        and vectors.get("image_prefix_hex") == IMAGE_PREFIX_V2_HEX,
    )
    digest = hashlib.sha256(_vec_payload()).hexdigest()
    sig = raw[PREFIX_LEN:HEADER_LEN].hex()
    _add(
        checks,
        "image_build_vector",
        "codec",
        "결정적 페이로드 v2 이미지 — SHA-256·서명·꼬리 바이트 일치",
        digest[:12] + "…",
        str(vectors.get("payload_sha256", ""))[:12] + "…",
        digest == vectors.get("payload_sha256")
        and sig == vectors.get("signature_hex")
        and _hex(raw[-8:]) == vectors.get("image_tail_hex"),
    )
    ok_result = verify_image(raw, anti_rollback_version=2)
    _add(
        checks,
        "verify_ok",
        "codec",
        "정상 v2 이미지 검증 통과 · 안티롤백 2",
        "ok",
        ok_result.reason,
        ok_result.ok and ok_result.reason == "ok" and bool(vectors.get("verify_ok")),
    )
    trunc_h = verify_image(raw[: HEADER_LEN - 1], anti_rollback_version=2)
    trunc_p = verify_image(raw[:-1], anti_rollback_version=2)
    _add(
        checks,
        "verify_truncated",
        "codec",
        "헤더 79바이트·페이로드 1바이트 짧음 → truncated",
        "truncated/truncated",
        f"{trunc_h.reason}/{trunc_p.reason}",
        trunc_h.reason == "truncated"
        and trunc_p.reason == "truncated"
        and vectors.get("truncated_header") == "truncated"
        and vectors.get("truncated_payload") == "truncated",
    )
    bad_magic = verify_image(bytes([0x58]) + raw[1:], anti_rollback_version=2)
    _add(
        checks,
        "verify_bad_magic",
        "codec",
        "매직 'OTA4' → 'XTA4' → format_error",
        "format_error",
        bad_magic.reason,
        bad_magic.reason == "format_error"
        and vectors.get("bad_magic") == "format_error",
    )
    hw = verify_image(raw, device_hw_id="HW02", anti_rollback_version=2)
    _add(
        checks,
        "verify_hw_mismatch",
        "codec",
        "기기 HW01 · 이미지 HW02 → hw_mismatch",
        "hw_mismatch",
        hw.reason,
        hw.reason == "hw_mismatch" and vectors.get("hw_mismatch") == "hw_mismatch",
    )
    anti = verify_image(raw, anti_rollback_version=3)
    _add(
        checks,
        "verify_anti_rollback",
        "codec",
        "sec 2 이미지 · 안티롤백 3 → anti_rollback",
        "anti_rollback",
        anti.reason,
        anti.reason == "anti_rollback"
        and vectors.get("anti_rollback") == "anti_rollback",
    )
    tamper = verify_image(flip_payload_bit(raw, 123), anti_rollback_version=2)
    _add(
        checks,
        "verify_hash_tamper",
        "codec",
        "페이로드 비트 하나 뒤집힘 → hash_mismatch",
        "hash_mismatch",
        tamper.reason,
        tamper.reason == "hash_mismatch"
        and vectors.get("hash_mismatch") == "hash_mismatch",
    )
    bad_sig = verify_image(flip_signature_bit(raw, 7), anti_rollback_version=2)
    _add(
        checks,
        "verify_signature_tamper",
        "codec",
        "서명 비트 하나 뒤집힘 → signature_invalid",
        "signature_invalid",
        bad_sig.reason,
        bad_sig.reason == "signature_invalid"
        and vectors.get("signature_invalid") == "signature_invalid",
    )
    wrong_key = build_image(
        _vec_payload(),
        image_version=2,
        security_version=2,
        material=B.WRONG_TEST_MATERIAL,
    )
    wrong_key_res = verify_image(wrong_key, anti_rollback_version=2)
    _add(
        checks,
        "verify_wrong_key",
        "codec",
        "다른 키로 서명 → signature_invalid",
        "signature_invalid",
        wrong_key_res.reason,
        wrong_key_res.reason == "signature_invalid"
        and vectors.get("wrong_key") == "signature_invalid",
    )
    header_tamper = bytes(raw[:8]) + bytes([0, 3]) + raw[10:]
    ht_res = verify_image(header_tamper, anti_rollback_version=2)
    _add(
        checks,
        "verify_header_tamper",
        "codec",
        "헤더 버전 필드 변조(해시는 그대로) → signature_invalid",
        "signature_invalid",
        ht_res.reason,
        ht_res.reason == "signature_invalid"
        and vectors.get("header_tamper") == "signature_invalid",
    )
    both = flip_signature_bit(flip_payload_bit(raw, 5), 5)
    both_res = verify_image(both, anti_rollback_version=2)
    _add(
        checks,
        "verify_order_hash_before_signature",
        "codec",
        "페이로드·서명 둘 다 손상 → 해시를 먼저 봐 hash_mismatch",
        "hash_mismatch",
        both_res.reason,
        both_res.reason == "hash_mismatch",
    )

    meta = BootMetadata(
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
                payload_sha256="a" * 64,
                image_len=IMAGE_BYTES,
            ),
            "B": SlotMeta(),
        },
    )
    record = encode_bank(meta)
    decoded = decode_bank(record)
    _add(
        checks,
        "metadata_roundtrip",
        "codec",
        "메타데이터 encode → decode 왕복 · 레코드 길이",
        "왕복 일치",
        "일치" if decoded == meta else "불일치",
        decoded == meta
        and vectors.get("metadata_roundtrip") is True
        and len(record) == vectors.get("metadata_bank_bytes"),
    )
    corrupt = bytes([record[0] ^ 0x01]) + record[1:]
    _add(
        checks,
        "metadata_crc_detect",
        "codec",
        "뱅크 레코드 CRC-32 비트 1개 뒤집힘 → decode None",
        "None",
        "None" if decode_bank(corrupt) is None else "디코드됨",
        decode_bank(corrupt) is None
        and vectors.get("metadata_corrupt_decode") is True,
    )
    blank = B.MetadataStore().load()
    _add(
        checks,
        "metadata_blank_load",
        "codec",
        "빈 스토어 load → meta None · reason blank",
        "blank/None",
        f"{blank.reason}/{blank.meta}",
        blank.meta is None
        and blank.reason == "blank"
        and vectors.get("metadata_blank_load_reason") == "blank",
    )
    both_bad = B.MetadataStore()
    both_bad.write(meta)
    both_bad.write(B.replace(meta, seq=2))
    both_bad.corrupt_bank(0, 5)
    both_bad.corrupt_bank(1, 5)
    bad_load = both_bad.load()
    _add(
        checks,
        "metadata_both_banks_corrupt",
        "codec",
        "두 뱅크 모두 CRC 손상 → meta None · reason no_valid_bank",
        "no_valid_bank/None",
        f"{bad_load.reason}/{bad_load.meta}",
        bad_load.meta is None
        and bad_load.reason == "no_valid_bank"
        and bad_load.recovered is False,
    )
    single_bad = B.MetadataStore()
    single_bad.write(meta)
    single_bad.corrupt_bank(0, 40)
    s_load = single_bad.load()
    _add(
        checks,
        "metadata_corrupt_only_bank",
        "codec",
        "유일한 뱅크가 손상 → no_valid_bank · recovered 아님",
        "no_valid_bank/False",
        f"{s_load.reason}/{s_load.recovered}",
        s_load.meta is None
        and s_load.reason == "no_valid_bank"
        and s_load.recovered is False
        and vectors.get("metadata_corrupt_only_reason") == "no_valid_bank"
        and vectors.get("metadata_corrupt_only_recovered") is False,
    )
    fallback = B.MetadataStore()
    fallback.write(meta)
    fallback.write(
        B.replace(meta, seq=3, pending_slot="B", trial_boots=1)
    )
    fallback.corrupt_bank(1, 0)
    f_load = fallback.load()
    _add(
        checks,
        "metadata_bank_fallback",
        "codec",
        "최신 뱅크(seq 3) 손상 → 백업 뱅크 seq 1 폴백 · recovered True",
        "seq 1/True/bank_crc_fallback",
        f"{f_load.seq}/{f_load.recovered}/{f_load.reason}",
        f_load.meta is not None
        and f_load.seq == 1
        and f_load.recovered is True
        and f_load.reason == "bank_crc_fallback"
        and vectors.get("metadata_fallback_seq") == 1
        and vectors.get("metadata_fallback_recovered") is True
        and vectors.get("metadata_fallback_reason") == "bank_crc_fallback",
    )


# ── 부트로더 상태기 ──────────────────────────────────────────────────────────
def _fresh() -> BootloaderDevice:
    dev = BootloaderDevice(hw_id=DEFAULT_HW_ID)
    dev.provision()
    return dev


def _stage_v2(dev: BootloaderDevice) -> bytes:
    raw = build_image(
        bytes((i * 5 + 1) & 0xFF for i in range(PAYLOAD_LEN)),
        image_version=2,
        security_version=2,
    )
    stage = dev.ota_stage(raw)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    return raw


def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    dev = _fresh()
    meta = dev.store.load().meta
    _add(
        checks,
        "provision_state",
        "protocol",
        "공장 초기화 — 활성 A v1 · B EMPTY · 안티롤백 1 · seq 1",
        "A:v1/EMPTY/1/1",
        f"{dev.final_state()}/{meta.slots['B'].state.value}/"
        f"{meta.anti_rollback_version}/{meta.seq}"
        if meta is not None
        else "메타데이터 없음",
        meta is not None
        and meta.active_slot == "A"
        and meta.slots["A"].state == SlotState.VALID
        and meta.slots["B"].state == SlotState.EMPTY
        and meta.anti_rollback_version == 1
        and meta.seq == 1
        and dev.final_state() == "A:v1"
        and dev.hazard_free(),
    )
    dev.reboot()
    boot = dev.boot_once()
    _add(
        checks,
        "boot_ok_no_pending",
        "protocol",
        "pending 없음 → BOOT_OK A:v1 · 결함 신호 0",
        "BOOT_OK/A/1/0",
        f"{boot.outcome.value}/{boot.slot}/{boot.image_version}/"
        f"{len(dev.fault_signals())}",
        boot.outcome is BootOutcome.BOOT_OK
        and boot.slot == "A"
        and boot.image_version == 1
        and boot.reason == "ok"
        and not dev.fault_signals(),
    )

    dev = _fresh()
    raw2 = _stage_v2(dev)
    meta = dev.meta
    _add(
        checks,
        "stage_sets_pending",
        "protocol",
        "OTA 스테이징 — 비활성 B pending · 활성 A 무변경 · seq 2",
        "B/0/2",
        f"{meta.pending_slot if meta else None}/"
        f"{meta.trial_boots if meta else None}/{meta.seq if meta else None}",
        meta is not None
        and meta.active_slot == "A"
        and meta.pending_slot == "B"
        and meta.trial_boots == 0
        and meta.slots["B"].state == SlotState.PENDING
        and meta.seq == 2
        and dev.hazard_free() is False,
    )
    bad = dev.ota_stage(raw2[:-1])
    _add(
        checks,
        "stage_rejects_truncated",
        "protocol",
        "잘린 이미지 스테이징 → rejected truncated · pending 유지",
        "truncated/True",
        f"{bad.reason}/{bad.rejected}",
        bad.rejected
        and bad.reason == "truncated"
        and dev.meta is not None
        and dev.meta.pending_slot == "B",
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    trial1 = dev.boot_once()
    trial2 = dev.boot_once()
    trial2_meta = dev.meta
    _add(
        checks,
        "trial_boot_increments",
        "protocol",
        "시험 부팅 두 번 — trial_index 1 → 2 · trial_boots 1 → 2",
        "1/2 · 2",
        f"{trial1.trial_index}/{trial2.trial_index} · "
        f"{trial2_meta.trial_boots if trial2_meta else None}",
        trial1.outcome is BootOutcome.TRIAL_BOOT
        and trial2.outcome is BootOutcome.TRIAL_BOOT
        and trial1.trial_index == 1
        and trial2.trial_index == 2
        and trial2_meta is not None
        and trial2_meta.trial_boots == MAX_TRIAL_BOOTS,
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    commit = dev.commit_boot()
    meta = dev.store.load().meta
    _add(
        checks,
        "commit_activates_new_slot",
        "protocol",
        "건강 검사 통과 → 커밋 — 활성 B v2 · pending 없음 · A VALID 유지",
        "B:v2/None/VALID",
        f"{dev.final_state()}/"
        f"{meta.pending_slot if meta else None}/"
        f"{meta.slots['A'].state.value if meta else None}",
        commit.committed
        and commit.slot == "B"
        and meta is not None
        and meta.active_slot == "B"
        and meta.pending_slot is None
        and meta.trial_boots == 0
        and meta.slots["B"].state == SlotState.VALID
        and meta.slots["A"].state == SlotState.VALID
        and dev.final_state() == "B:v2"
        and dev.hazard_free(),
    )
    _add(
        checks,
        "commit_advances_anti_rollback",
        "protocol",
        "커밋 뒤 안티롤백 1 → 2 (max(1, sec 2))",
        "2",
        str(meta.anti_rollback_version if meta else None),
        meta is not None and meta.anti_rollback_version == 2
        and meta.slots["B"].security_version == 2,
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    cycle = dev.power_cycle(health=False)
    meta = dev.store.load().meta
    signals = [r for _, r in dev.fault_signals()]
    _add(
        checks,
        "watchdog_rollback_after_two_trials",
        "protocol",
        "워치독 2회 → 세 번째 부팅에서 trial_exhausted 롤백 · A:v1 · B INVALID",
        "ROLLED_BACK/A:v1/2회/INVALID",
        f"{cycle.outcome.value}/{dev.final_state()}/{cycle.trial_count}/"
        f"{meta.slots['B'].state.value if meta else None}",
        cycle.outcome is BootOutcome.ROLLED_BACK
        and cycle.slot == "A"
        and cycle.image_version == 1
        and cycle.reason == "trial_exhausted"
        and cycle.trial_count == MAX_TRIAL_BOOTS
        and cycle.boots == 3
        and meta is not None
        and meta.pending_slot is None
        and meta.anti_rollback_version == 1
        and meta.slots["B"].state == SlotState.INVALID
        and signals == ["trial_exhausted"]
        and dev.hazard_free(),
    )

    # 롤백 뒤 다음 업데이트는 정상 동작한다(기기가 막히지 않음).
    raw3 = build_image(
        bytes((i * 3 + 7) & 0xFF for i in range(PAYLOAD_LEN)),
        image_version=3,
        security_version=3,
    )
    stage3 = dev.ota_stage(raw3)
    dev.reboot()
    cycle3 = dev.power_cycle(health=True)
    meta = dev.store.load().meta
    _add(
        checks,
        "update_after_rollback_works",
        "protocol",
        "롤백 뒤 v3 업데이트 — B 에 다시 스테이징 → 커밋 B:v3 · 안티롤백 3",
        "COMMITTED/B:v3/3",
        f"{cycle3.outcome.value}/{dev.final_state()}/"
        f"{meta.anti_rollback_version if meta else None}",
        stage3.ok
        and cycle3.outcome is BootOutcome.COMMITTED
        and dev.final_state() == "B:v3"
        and meta is not None
        and meta.anti_rollback_version == 3
        and dev.hazard_free(),
    )

    dev = _fresh()
    _stage_v2(dev)
    bit = 777
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), bit))
    dev.reboot()
    report = dev.boot_once()
    meta = dev.store.load().meta
    _add(
        checks,
        "pending_verify_fail_rolls_back",
        "protocol",
        "pending 슬롯 비트 로트 → 부팅 검증 hash_mismatch → 활성 A:v1 롤백",
        "ROLLED_BACK/A/hash_mismatch",
        f"{report.outcome.value}/{report.slot}/{report.reason}",
        report.outcome is BootOutcome.ROLLED_BACK
        and report.slot == "A"
        and report.reason == "hash_mismatch"
        and meta is not None
        and meta.pending_slot is None
        and meta.slots["B"].state == SlotState.INVALID
        and dev.hazard_free(),
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    dev.power_cycle(health=True)
    old_image = build_image(
        bytes((i * 11 + 2) & 0xFF for i in range(PAYLOAD_LEN)),
        image_version=1,
        security_version=1,
    )
    downgrade = dev.ota_stage(old_image)
    _add(
        checks,
        "anti_rollback_blocks_downgrade_at_ota",
        "protocol",
        "커밋(v2) 뒤 서명된 v1(sec 1) OTA → anti_rollback 거부 · pending 없음",
        "rejected/anti_rollback",
        f"{downgrade.rejected}/{downgrade.reason}",
        downgrade.rejected
        and downgrade.reason == "anti_rollback"
        and dev.meta is not None
        and dev.meta.pending_slot is None
        and dev.final_state() == "B:v2",
    )

    # 커밋 뒤에는 안티롤백이 구 슬롯(v1) 폴백도 막는다 — 한계가 아니라 설계다.
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), 321))
    dev.reboot()
    report = dev.boot_once()
    signals = [r for _, r in dev.fault_signals()]
    _add(
        checks,
        "anti_rollback_blocks_old_slot_at_boot",
        "protocol",
        "커밋(v2) 뒤 활성 B 손상 → 구 슬롯 A(v1)는 anti_rollback 으로 거부 → "
        "SAFE_RECOVERY",
        "SAFE_RECOVERY/anti_rollback/both_slots_invalid",
        f"{report.outcome.value}/"
        f"{'anti_rollback' if 'anti_rollback' in signals else '-'}/"
        f"{'both_slots_invalid' if 'both_slots_invalid' in signals else '-'}",
        report.outcome is BootOutcome.SAFE_RECOVERY
        and report.reason == "both_slots_invalid"
        and "anti_rollback" in signals
        and "both_slots_invalid" in signals
        and dev.safe_recovery,
    )

    dev = _fresh()
    raw2 = build_image(
        bytes((i * 13 + 5) & 0xFF for i in range(PAYLOAD_LEN)),
        image_version=2,
        security_version=2,
    )
    cut = dev.ota_stage(raw2, stop_after_chunks=2)
    dev.reboot()
    report = dev.boot_once()
    _add(
        checks,
        "dirty_slot_erased_on_boot",
        "protocol",
        "스테이징 2청크 뒤 차단 → 재부팅 때 끊긴 B 정리 · A:v1 부팅",
        "BOOT_OK/A/TRUE/빈 B",
        f"{report.outcome.value}/{report.slot}/{report.dirty_erased}/"
        f"{'빈' if len(dev.flash['B']) == 0 else len(dev.flash['B'])} B",
        cut.power_loss
        and report.outcome is BootOutcome.BOOT_OK
        and report.slot == "A"
        and report.dirty_erased == "B"
        and len(dev.flash["B"]) == 0
        and [r for _, r in dev.fault_signals()] == ["dirty_staging_erased"]
        and dev.hazard_free(),
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    dev.store.pending_fault = "tear"
    torn = dev.commit_boot()
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    _add(
        checks,
        "torn_metadata_write_recovery",
        "protocol",
        "커밋 쓰기 찢김 → 재읽기 폴백(metadata_recovered) → 재부팅 뒤 재시험·"
        "재커밋 B:v2",
        "False/True/COMMITTED/B:v2",
        f"{torn.committed}/{torn.metadata_recovered}/"
        f"{cycle.outcome.value}/{dev.final_state()}",
        torn.committed is False
        and torn.reason == "commit_not_persisted"
        and torn.metadata_recovered is True
        and cycle.outcome is BootOutcome.COMMITTED
        and cycle.trial_count == 1
        and dev.final_state() == "B:v2",
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    dev.boot_once()
    dev.run_health(ok=True)
    dev.store.pending_fault = "drop"
    dropped = dev.commit_boot()
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    _add(
        checks,
        "dropped_commit_write_recovery",
        "protocol",
        "커밋 쓰기 유실 → commit_not_persisted → 재부팅·두 번째 시험 부팅·"
        "커밋 성공",
        "False/COMMITTED/1회(누적 2)/B:v2",
        f"{dropped.committed}/{cycle.outcome.value}/"
        f"{cycle.trial_count}회(누적 {dev.trial_boots_run})/"
        f"{dev.final_state()}",
        dropped.committed is False
        and dropped.reason == "commit_not_persisted"
        and cycle.outcome is BootOutcome.COMMITTED
        and cycle.trial_count == 1
        and dev.trial_boots_run == 2
        and dev.final_state() == "B:v2"
        and dev.hazard_free(),
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.reboot()
    dev.power_cycle(health=True)
    active_bank = dev.store.next_bank ^ 1
    dev.store.corrupt_bank(active_bank, 99)
    dev.reboot()
    cycle = dev.power_cycle(health=True)
    signals = [r for _, r in dev.fault_signals()]
    _add(
        checks,
        "metadata_corruption_recommit",
        "protocol",
        "커밋 뒤 활성 뱅크 손상 → 백업 뱅크 폴백 → 재시험 1회·재커밋 B:v2",
        "COMMITTED/B:v2/True/1",
        f"{cycle.outcome.value}/{dev.final_state()}/"
        f"{cycle.metadata_recovered}/{cycle.trial_count}",
        cycle.outcome is BootOutcome.COMMITTED
        and cycle.metadata_recovered is True
        and cycle.trial_count == 1
        and dev.final_state() == "B:v2"
        and "metadata_crc_fallback" in signals,
    )

    dev = _fresh()
    _stage_v2(dev)
    dev.flash["A"] = bytearray(flip_payload_bit(bytes(dev.flash["A"]), 11))
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), 17))
    dev.reboot()
    report = dev.boot_once()
    signals = [r for _, r in dev.fault_signals()]
    _add(
        checks,
        "double_fault_safe_recovery",
        "protocol",
        "양 슬롯 비트 로트 → SAFE_RECOVERY · both_slots_invalid · 자동 복구 없음",
        "SAFE_RECOVERY/both_slots_invalid",
        f"{report.outcome.value}/"
        f"{'both_slots_invalid' if 'both_slots_invalid' in signals else '-'}",
        report.outcome is BootOutcome.SAFE_RECOVERY
        and report.reason == "both_slots_invalid"
        and "both_slots_invalid" in signals
        and dev.safe_recovery
        and dev.final_state() == "SAFE_RECOVERY",
    )

    dev = _fresh()
    dev.store.corrupt_bank(0, 1)
    dev.reboot()
    report = dev.boot_once()
    _add(
        checks,
        "metadata_both_banks_bad_safe_recovery",
        "protocol",
        "메타데이터 두 뱅크 모두 무효 → SAFE_RECOVERY · safe_recovery_metadata",
        "SAFE_RECOVERY/safe_recovery_metadata",
        f"{report.outcome.value}/{report.reason}",
        report.outcome is BootOutcome.SAFE_RECOVERY
        and report.reason == "safe_recovery_metadata"
        and dev.safe_recovery,
    )

    outcomes = sorted(row["outcome"] for row in M._outcome_catalog())
    _add(
        checks,
        "outcome_catalog",
        "protocol",
        "부팅 결과 카탈로그 5종 — BOOT_OK·TRIAL_BOOT·COMMITTED·ROLLED_BACK·"
        "SAFE_RECOVERY",
        "/".join(sorted(ALL_OUTCOMES)),
        "/".join(outcomes),
        outcomes == sorted(ALL_OUTCOMES),
    )
    reasons = [row["reason"] for row in M._signal_catalog()]
    _add(
        checks,
        "signal_catalog",
        "protocol",
        "검출 사유 카탈로그 12종 == FAULT_REASONS",
        "12/" + "/".join(B.FAULT_REASONS[:2]) + "/…",
        f"{len(reasons)}/{'/'.join(reasons[:2])}/…",
        len(reasons) == len(B.FAULT_REASONS) == 12
        and sorted(reasons) == sorted(B.FAULT_REASONS),
    )


# ── 정상 시퀀스·시나리오·계약 ────────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run.get("normal", {})
    suites = normal.get("suites", {})
    _add(
        checks,
        "normal_suites_contract",
        "normal",
        "정상 시퀀스 3갈래 × 200회 = 600회",
        "600 · 3갈래",
        f"{normal.get('trials')} · {len(suites)}갈래",
        normal.get("trials") == 600
        and normal.get("order") == list(M.NORMAL_SUITES)
        and len(suites) == 3
        and all(suites.get(k, {}).get("trials") == 200 for k in M.NORMAL_SUITES),
    )
    _add(
        checks,
        "normal_false_alarms_zero",
        "normal",
        "정상 시퀀스 오탐 0/600 (0.0 %)",
        "0/600",
        f"{normal.get('false_alarms')}/{normal.get('trials')} "
        f"({normal.get('false_positive_rate_pct')} %)",
        normal.get("false_alarms") == 0
        and float(normal.get("false_positive_rate_pct", -1)) == 0.0,
    )
    _add(
        checks,
        "normal_wilson_upper",
        "normal",
        "Wilson 95 % 상한 0/600 = 0.6362 %",
        "0.6362 %",
        f"{normal.get('wilson95_upper_pct')} %",
        float(normal.get("wilson95_upper_pct", 0)) == 0.6362,
    )
    for name in M.NORMAL_SUITES:
        suite = suites.get(name, {})
        _add(
            checks,
            f"normal_{name}",
            "normal",
            f"{name} — 200회 오탐 0",
            "0/200",
            f"{suite.get('false_alarms')}/{suite.get('trials')}",
            suite.get("trials") == 200 and suite.get("false_alarms") == 0,
        )
    _add(
        checks,
        "normal_counts",
        "normal",
        "업데이트 커밋 400회(2연속 × 200) · 설계된 롤백 200 · 유휴 부팅 200",
        "400/200/200",
        f"{normal.get('updates_committed')}/"
        f"{normal.get('rollbacks_expected')}/{normal.get('idle_boots')}",
        normal.get("updates_committed") == 400
        and normal.get("rollbacks_expected") == 200
        and normal.get("idle_boots") == 200,
    )


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scenarios = run.get("scenarios", {})
    for key in run.get("scenario_order", []):
        scn = scenarios.get(key, {})
        spec = M.SCENARIO_BY_KEY.get(key)
        if spec is None:
            _add(
                checks, f"scn_{key}_known", "scenario", f"{key} 계약 존재",
                "계약", "없음", False,
            )
            continue
        trials = int(scn.get("trials", 0))
        detected = int(scn.get("detected", 0))
        _add(
            checks,
            f"scn_{key}_detected",
            "scenario",
            f"{key} 탐지 200/200 · 사유 {spec.expected_reason}",
            f"200/200 · {spec.expected_reason}",
            f"{detected}/{trials} · "
            f"{'/'.join(scn.get('reason_counts', {})) or '-'}",
            trials == 200
            and detected == trials == 200
            and float(scn.get("detection_rate_pct", 0)) == 100.0
            and scn.get("reason_counts", {})
            == {spec.expected_reason: 200},
        )
        if spec.recovered_expected:
            recovered = int(scn.get("recovered", 0))
            _add(
                checks,
                f"scn_{key}_recovery",
                "scenario",
                f"{key} 자동 복구 200/200 · 최종 {spec.expected_final_state}",
                f"200/200 · {spec.expected_final_state}",
                f"{recovered}/{trials} · "
                f"{'/'.join(scn.get('final_state_counts', {})) or '-'}",
                recovered == trials == 200
                and float(scn.get("recovery_rate_pct", 0)) == 100.0
                and scn.get("final_state_counts", {})
                == {spec.expected_final_state: 200}
                and int(scn.get("hazard_missing", 0)) == 0,
            )
        else:
            recovered = int(scn.get("recovered", 0))
            _add(
                checks,
                f"scn_{key}_limitation",
                "scenario",
                f"{key} 의도된 한계 — 탐지만 200/200 · 자동 복구 0/200 · "
                f"{spec.expected_final_state}",
                f"0/200 · {spec.expected_final_state}",
                f"{recovered}/{trials} · "
                f"{'/'.join(scn.get('final_state_counts', {})) or '-'}",
                recovered == 0
                and float(scn.get("recovery_rate_pct", -1)) == 0.0
                and scn.get("final_state_counts", {})
                == {spec.expected_final_state: 200}
                and bool(spec.limitation)
                and spec.detection == "limitation",
            )
        lat = scn.get("latency_ms")
        low, high = LATENCY_WINDOWS_MS.get(key, (0.0, 0.0))
        lat_ok = (
            isinstance(lat, dict)
            and low <= float(lat["median"]) <= high
            and float(lat["min"]) <= float(lat["median"]) <= float(lat["max"])
        )
        _add(
            checks,
            f"scn_{key}_latency",
            "scenario",
            f"{key} 지연 중앙 {low}~{high} ms 창",
            f"{low}~{high} ms",
            f"{lat['median']} ms ({lat['min']}~{lat['max']})"
            if isinstance(lat, dict)
            else "-",
            lat_ok,
        )
        _add(
            checks,
            f"scn_{key}_control",
            "scenario",
            f"{key} 같은 시드 정상 대조 오탐 0/200 · 최종 "
            f"{spec.control_final_state}",
            f"0/200 · {spec.control_final_state}",
            f"{scn.get('control_false_alarms')}/"
            f"{scn.get('control_trials')} · "
            f"{'/'.join(scn.get('control_final_states', {})) or '-'}",
            int(scn.get("control_trials", 0)) == 200
            and int(scn.get("control_false_alarms", -1)) == 0
            and scn.get("control_final_states", {})
            == {spec.control_final_state: 200},
        )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    cfg = run.get("config", {})
    totals = run.get("totals", {})
    order = run.get("scenario_order", [])
    _add(
        checks,
        "scenario_count_ge_10",
        "contract",
        "결함 주입 시나리오 10종 이상 (12종)",
        ">= 10 · 12",
        f"{len(order)} · {len(M.SCENARIOS)}",
        len(order) >= 10 and len(order) == len(M.SCENARIOS) == 12,
    )
    _add(
        checks,
        "fault_kinds_count",
        "contract",
        "서로 다른 결함 종류 12종",
        "12",
        str(int(run.get("fault_kind_count", 0))),
        int(run.get("fault_kind_count", 0))
        == len(set(run.get("fault_kinds", [])))
        == 12,
    )
    _add(
        checks,
        "seed_contract",
        "contract",
        "고정 시드 20261228",
        "20261228",
        str(cfg.get("base_seed")),
        int(cfg.get("base_seed", 0)) == M.BASE_SEED == 20261228,
    )
    clock = cfg.get("clock_ms", {})
    clock_ok = clock == CLOCK_CONTRACT
    _add(
        checks,
        "clock_contract",
        "contract",
        "가상 시계 상수 11종 — load 3·write 8·readback 3·erase 15·chunk 20·"
        "verify 12·boot 250·health 100·watchdog 300·reboot 100·jitter 1 ms",
        "11/11 일치",
        f"{sum(1 for k, v in CLOCK_CONTRACT.items() if clock.get(k) == v)}/11",
        clock_ok,
    )
    structure = (
        cfg.get("payload_len"),
        cfg.get("chunk_size"),
        cfg.get("chunks_per_image"),
        cfg.get("header_len"),
        cfg.get("prefix_len"),
        cfg.get("signature_len"),
        cfg.get("max_trial_boots"),
        cfg.get("bank_count"),
        cfg.get("hw_id"),
        cfg.get("key_id"),
        cfg.get("slots"),
        cfg.get("normal_suites"),
    )
    _add(
        checks,
        "structure_contract",
        "contract",
        "구조 계약 — 페이로드 16,384 · 4,096바이트 5청크 · 헤더 48+32 · "
        "시험 한도 2 · 뱅크 2 · HW01 · SIM-KEY-01",
        "16384/4096/5/80/48/32/2/2/HW01/SIM-KEY-01",
        "/".join(str(x) for x in structure[:10]),
        structure
        == (
            16384, 4096, 5, 80, 48, 32, 2, 2, DEFAULT_HW_ID, SIM_KEY_ID,
            ["A", "B"], list(M.NORMAL_SUITES),
        )
        and MAX_TRIAL_BOOTS == 2
        and BANK_COUNT == 2,
    )
    signals = [row["reason"] for row in run.get("signal_catalog", [])]
    _add(
        checks,
        "signal_catalog_contract",
        "contract",
        "검출 사유 카탈로그 12종이 FAULT_REASONS 와 일치",
        "12종 일치",
        f"{len(signals)}종",
        len(signals) == 12 and sorted(signals) == sorted(B.FAULT_REASONS),
    )
    expected_totals = (
        12,
        2400,
        2400,
        100.0,
        2200,
        91.6667,
        2200,
        2200,
        100.0,
        1,
        ["double_fault_both_slots_unbootable"],
        2400,
        0,
        600,
        0,
    )
    actual_totals = (
        totals.get("fault_scenarios"),
        totals.get("fault_trials"),
        totals.get("detected"),
        totals.get("detection_rate_pct"),
        totals.get("recovered"),
        totals.get("recovery_rate_pct"),
        totals.get("auto_recovered"),
        totals.get("auto_recovery_trials"),
        totals.get("auto_recovery_rate_pct"),
        totals.get("limitation_scenarios"),
        totals.get("limitation_keys"),
        totals.get("control_trials"),
        totals.get("control_false_alarms"),
        totals.get("normal_trials"),
        totals.get("normal_false_alarms"),
    )
    _add(
        checks,
        "totals_contract",
        "contract",
        "합계 — 탐지 2,400/2,400(100 %) · 복구 2,200/2,400(91.6667 %) · "
        "자동 복구 대상 2,200/2,200(100 %) · 한계 1종 · 대조 0/2,400 · 정상 0/600",
        "2400/2400 · 2200/2400 · 0/2400 · 0/600",
        f"{totals.get('detected')}/{totals.get('fault_trials')} · "
        f"{totals.get('recovered')}/"
        f"{totals.get('fault_trials')} · "
        f"{totals.get('control_false_alarms')}/"
        f"{totals.get('control_trials')} · "
        f"{totals.get('normal_false_alarms')}/"
        f"{totals.get('normal_trials')}",
        actual_totals == expected_totals,
    )
    _add(
        checks,
        "trial_counts_contract",
        "contract",
        "시행 수 — 정상 200/갈래 · 결함 200/종",
        "200/200",
        f"{cfg.get('normal_trials')}/{cfg.get('fault_trials')}",
        int(cfg.get("normal_trials", 0)) == 200
        and int(cfg.get("fault_trials", 0)) == 200,
    )
    vectors = run.get("vectors", {})
    _add(
        checks,
        "vectors_recorded",
        "contract",
        "벡터 기록 — 이미지 16,464바이트 · 메타데이터 뱅크 361바이트 · "
        "키 재료 26바이트",
        "16464/361/26",
        f"{vectors.get('image_len')}/{vectors.get('metadata_bank_bytes')}/"
        f"{vectors.get('material_len')}",
        vectors.get("image_len") == IMAGE_BYTES == 16464
        and vectors.get("metadata_bank_bytes") == 361
        and vectors.get("material_len") == len(B.SIM_TEST_MATERIAL) == 26
        and vectors.get("image_len") == HEADER_LEN + PAYLOAD_LEN,
    )


def _replay_check(checks: list[dict[str, Any]], base_seed: int) -> None:
    """같은 시드 두 번 → 같은 탐지·지연·최종 상태(결정론)."""
    same_all = True
    details: list[str] = []
    keys = ("watchdog_boot_loop_auto_rollback", "torn_metadata_write")
    for key in keys:
        index = [spec.key for spec in M.SCENARIOS].index(key)
        seed = M._trial_seed(base_seed, 100 + index * 2, 0)
        first = M.run_trial(key, SplitMix64(seed), inject=True)
        second = M.run_trial(key, SplitMix64(seed), inject=True)
        same = (
            first.detected == second.detected
            and first.reason == second.reason
            and first.latency_ms == second.latency_ms
            and first.final_state == second.final_state
            and first.reboots == second.reboots
            and first.signals == second.signals
        )
        same_all = same_all and same
        details.append(f"{key}:{'동일' if same else '다름'}")
    _add(
        checks,
        "deterministic_replay",
        "replay",
        "같은 시드 재실행 2종(워치독 롤백·찢긴 커밋 쓰기) → 같은 탐지·지연·복구",
        "동일",
        ", ".join(details),
        same_all,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    base_seed = int(run.get("config", {}).get("base_seed", M.BASE_SEED))
    _replay_check(checks, base_seed)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #4 — 가상 OTA A/B 슬롯·안티롤백·전원 차단 복구 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 결함 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 최종 상태 | "
        "대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        final = "/".join(f"{k} {v}" for k, v in scn["final_state_counts"].items())
        lines.append(
            f"| {key} | {scn['fault_kind']} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {final} "
            f"| {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 시퀀스 3갈래 × 200회: 오탐 {normal['false_alarms']}/"
        f"{normal['trials']} ({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 커밋 {normal['updates_committed']}회"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="차량 SW QA #4 OTA/롤백 게이트")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/ota_rollback",
        "title": "차량 SW QA #4: 가상 OTA A/B 슬롯·안티롤백·전원 차단 복구 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
