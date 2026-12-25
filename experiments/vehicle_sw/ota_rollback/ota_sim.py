"""차량 SW QA #4 — 가상 차량 OTA/부트로더 A/B 슬롯·안티롤백·전원 차단 복구 실험.

표준 라이브러리만으로 OTA 이미지(헤더 + SHA-256 + 모의 HMAC-SHA256 서명)와
A/B 슬롯 플래시, 메타데이터 2뱅크(CRC-32), 부트로더(시험 부팅 → 부팅 커밋 또는
워치독·시험 한도 롤백, 안티롤백, SAFE_RECOVERY)를 모델링하고, 고정 시드로 정상
업데이트·커밋·롤백 시퀀스와 결함 12종을 돌려 탐지·복구율을 잰다.

실제 차량·ECU·하드웨어 HSM·상용 부트로더 실측이 아니며 ISO 24089 인증도 아니다.
가상 시계 상수(ms)는 합성 값이다.

    · 정상 시퀀스 3갈래 × 200회 — 업데이트·커밋 2회 연속, 워치독 롤백, 유휴 부팅
    · 결함 시나리오 12종 × 200회 + 같은 시드 정상 대조 200회/종
      1. download_truncation             다운로드 중단·잘림
      2. image_hash_tamper               페이로드 비트 변조 → 해시 불일치
      3. bad_signature                   서명 비트 변조 → 서명 불일치
      4. anti_rollback_downgrade         안티롤백 — 구버전(sec 1) 다운그레이드
      5. incompatible_hw_id              HW ID 불일치(HW02)
      6. metadata_crc_corruption         메타데이터 활성 뱅크 CRC 손상
      7. power_loss_mid_write            스테이징 도중 전원 차단 → 더러운 슬롯
      8. power_loss_before_boot_commit   커밋 직전 전원 차단 2회 → 시험 한도 롤백
      9. watchdog_boot_loop_auto_rollback  워치독 부팅 루프 → 자동 롤백
     10. slot_swap_stuck                 커밋(슬롯 스와프) 쓰기 미반영
     11. double_fault_both_slots_unbootable  이중 고장 — 양 슬롯 손상(한계)
     12. torn_metadata_write             커밋 메타데이터 쓰기 중 전원 차단(찢김)

    python3 experiments/vehicle_sw/ota_rollback/ota_sim.py \\
        --json reports/vehicle-sw-ota04/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.ota_rollback import bootloader as B
from experiments.vehicle_sw.ota_rollback.bootloader import (
    BANK_COUNT,
    CHUNK_SIZE,
    CHUNKS_PER_IMAGE,
    DEFAULT_HW_ID,
    HEADER_LEN,
    MAX_TRIAL_BOOTS,
    PAYLOAD_LEN,
    PREFIX_LEN,
    SIM_TEST_MATERIAL,
    SLOTS,
    BootloaderDevice,
    BootMetadata,
    BootOutcome,
    CycleReport,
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
    verify_image,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261228
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200

NORMAL_SUITES: tuple[str, ...] = (
    "normal_update_commit",
    "normal_rollback_watchdog",
    "normal_idle_boot",
)


# ── 시나리오 계약 ────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 한 개의 계약."""

    key: str
    title: str
    fault_kind: str
    fault_description: str
    expected_reason: str
    expected_final_state: str
    recovered_expected: bool
    control_final_state: str
    detection: str  # "detected" | "limitation"(복구 한계)
    limitation: str = ""
    detail: str = ""


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="download_truncation",
        title="다운로드 중단·잘림",
        fault_kind="download_truncated",
        fault_description="16 KB 이미지를 헤더 뒤 임의 위치에서 잘라 전달한다",
        expected_reason="truncated",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="payload_len 16,384 와 실제 길이 불일치 · 검증 단계 거부",
    ),
    ScenarioSpec(
        key="image_hash_tamper",
        title="페이로드 변조(해시 불일치)",
        fault_kind="payload_bit_flip",
        fault_description="페이로드의 비트 하나를 뒤집는다",
        expected_reason="hash_mismatch",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="헤더에 적힌 SHA-256 과 페이로드 해시 불일치",
    ),
    ScenarioSpec(
        key="bad_signature",
        title="서명 불일치",
        fault_kind="signature_bit_flip",
        fault_description="서명 32바이트의 비트 하나를 뒤집는다",
        expected_reason="signature_invalid",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="해시는 일치 · HMAC-SHA256 서명만 불일치",
    ),
    ScenarioSpec(
        key="anti_rollback_downgrade",
        title="안티롤백 — 구버전 다운그레이드",
        fault_kind="downgrade_attempt",
        fault_description="v2 커밋(안티롤백 2) 뒤 서명된 구버전 v1(sec 1)을 내민다",
        expected_reason="anti_rollback",
        expected_final_state="B:v2",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="서명·해시는 유효 · security_version 1 < anti_rollback 2",
    ),
    ScenarioSpec(
        key="incompatible_hw_id",
        title="HW ID 불일치",
        fault_kind="hw_id_mismatch",
        fault_description="다른 HW ID(HW02)용으로 서명된 이미지를 보낸다",
        expected_reason="hw_mismatch",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="기기 HW01 · 이미지 HW02 · 서명은 유효",
    ),
    ScenarioSpec(
        key="metadata_crc_corruption",
        title="메타데이터 CRC 손상",
        fault_kind="metadata_crc_corrupt",
        fault_description="활성 메타데이터 뱅크 레코드의 비트 하나를 뒤집는다",
        expected_reason="metadata_crc_fallback",
        expected_final_state="B:v2",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="CRC-32 불일치 → 백업 뱅크로 폴백 → 시험 부팅 재시도·재커밋",
    ),
    ScenarioSpec(
        key="power_loss_mid_write",
        title="스테이징 중 전원 차단",
        fault_kind="power_loss_staging",
        fault_description="이미지 5청크 중 1~4청크 뒤 전원이 끊긴다",
        expected_reason="dirty_staging_erased",
        expected_final_state="B:v2",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="활성 슬롯 무변경 · 재부팅 때 끊긴 비활성 슬롯 정리 · 재시도 성공",
    ),
    ScenarioSpec(
        key="power_loss_before_boot_commit",
        title="커밋 직전 전원 차단 2회",
        fault_kind="power_loss_commit",
        fault_description="시험 부팅·건강 검사 뒤 커밋 쓰기 직전 전원이 두 번 끊긴다",
        expected_reason="trial_exhausted",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="시험 부팅 한도 2회 소진 → pending 슬롯 무효화 → 구 슬롯 롤백",
    ),
    ScenarioSpec(
        key="watchdog_boot_loop_auto_rollback",
        title="워치독 부팅 루프 → 자동 롤백",
        fault_kind="watchdog_boot_loop",
        fault_description="새 슬롯이 부팅은 되지만 건강 검사가 두 번 모두 실패한다",
        expected_reason="trial_exhausted",
        expected_final_state="A:v1",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="워치독 리셋 2회 → 세 번째 부팅에서 시험 한도 소진 롤백",
    ),
    ScenarioSpec(
        key="slot_swap_stuck",
        title="슬롯 스와프(커밋) 미반영",
        fault_kind="commit_write_dropped",
        fault_description="부팅 커밋 메타데이터 쓰기가 조용히 사라진다",
        expected_reason="commit_not_persisted",
        expected_final_state="B:v2",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="커밋 뒤 재읽기에서 활성 슬롯 미전환 검출 → 재부팅·재시험·재커밋",
    ),
    ScenarioSpec(
        key="double_fault_both_slots_unbootable",
        title="이중 고장 — 양 슬롯 손상(복구 한계)",
        fault_kind="both_slots_bit_rot",
        fault_description="시험 대기 v2(B)를 올린 뒤 활성 A 와 대기 B 의"
        " 페이로드 비트를 각각 뒤집는다",
        expected_reason="both_slots_invalid",
        expected_final_state="SAFE_RECOVERY",
        recovered_expected=False,
        control_final_state="B:v2",
        detection="limitation",
        limitation="자동 복구 슬롯이 없다 — 두 슬롯 모두 검증 실패면 SAFE_RECOVERY"
        " 모드로 들어가 복구 이미지·서비스가 필요하다",
        detail="B 검증 실패 → 활성 A 폴백 검증도 실패 → SAFE_RECOVERY",
    ),
    ScenarioSpec(
        key="torn_metadata_write",
        title="커밋 메타데이터 쓰기 중 전원 차단",
        fault_kind="torn_metadata_write",
        fault_description="부팅 커밋 메타데이터 레코드가 절반만 기록되다 끊긴다",
        expected_reason="metadata_crc_fallback",
        expected_final_state="B:v2",
        recovered_expected=True,
        control_final_state="B:v2",
        detection="detected",
        detail="찢어진 뱅크 CRC 실패 → 백업 뱅크로 복귀 → 두 번째 시험·커밋 성공",
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {
    spec.key: spec for spec in SCENARIOS
}


# ── 시행 결과 ────────────────────────────────────────────────────────────────
@dataclass
class TrialOutcome:
    detected: bool
    reason: str
    latency_ms: float | None
    recovered: bool
    final_state: str
    hazard_free: bool
    boots: int
    reboots: int
    trial_boots: int
    signals: list[str]


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    """스트림·시행마다 독립적인 64비트 시드."""
    masked = (1 << 64) - 1
    mixed = (
        base_seed * 0x9E3779B1
        + stream_id * 0x85EBCA77
        + trial * 0xC2B2AE3D
        + 0x27D4EB2F
    )
    return mixed & masked


def _new_device(rng: SplitMix64) -> BootloaderDevice:
    dev = BootloaderDevice(hw_id=DEFAULT_HW_ID)
    dev.provision(rng)
    return dev


def _image(rng: SplitMix64, version: int = 2, security_version: int = 2) -> bytes:
    payload = rng.randbytes(PAYLOAD_LEN)
    return build_image(
        payload,
        image_version=version,
        security_version=security_version,
        hw_id=DEFAULT_HW_ID,
    )


def _stage_and_commit(
    dev: BootloaderDevice, rng: SplitMix64, raw: bytes
) -> CycleReport:
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"setup stage failed: {stage.reason}")
    dev.reboot(rng)
    return dev.power_cycle(rng, health=True)


def _update_v2(dev: BootloaderDevice, rng: SplitMix64) -> CycleReport:
    """전제 조건 — v2(sec 2)를 커밋해 활성 B · 안티롤백 2 로 만든다."""
    return _stage_and_commit(dev, rng, _image(rng, 2, 2))


# ── 결함 시나리오 12종 ───────────────────────────────────────────────────────
# 각 함수는 기기를 조작하고, 결함을 주입했으면 onset 시각(ms)을 돌려준다.
# inject=False 는 같은 시드의 정상 대조 — 결함만 끈다.
Runner = Callable[[BootloaderDevice, SplitMix64, bool], float | None]


def _scn_download_truncation(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    cut = HEADER_LEN + rng.randint(1, PAYLOAD_LEN - 1)
    if not inject:
        _stage_and_commit(dev, rng, raw)
        return None
    onset = dev.clock_ms
    dev.ota_stage(raw[:cut], rng)
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_image_hash_tamper(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    bit = rng.randint(0, PAYLOAD_LEN * 8 - 1)
    if not inject:
        _stage_and_commit(dev, rng, raw)
        return None
    onset = dev.clock_ms
    dev.ota_stage(flip_payload_bit(raw, bit), rng)
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_bad_signature(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    bit = rng.randint(0, B.SIGNATURE_LEN * 8 - 1)
    if not inject:
        _stage_and_commit(dev, rng, raw)
        return None
    onset = dev.clock_ms
    dev.ota_stage(flip_signature_bit(raw, bit), rng)
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_anti_rollback_downgrade(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    _update_v2(dev, rng)
    downgrade = _image(rng, 1, 1)
    if not inject:
        return None
    onset = dev.clock_ms
    dev.ota_stage(downgrade, rng)
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_incompatible_hw_id(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    payload = rng.randbytes(PAYLOAD_LEN)
    raw_other = build_image(
        payload, image_version=2, security_version=2, hw_id="HW02"
    )
    raw_same = build_image(
        payload, image_version=2, security_version=2, hw_id=DEFAULT_HW_ID
    )
    if not inject:
        _stage_and_commit(dev, rng, raw_same)
        return None
    onset = dev.clock_ms
    dev.ota_stage(raw_other, rng)
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_metadata_crc_corruption(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    _update_v2(dev, rng)
    bit = rng.randint(0, 4096)
    if inject:
        active_bank = dev.store.next_bank ^ 1
        dev.store.corrupt_bank(active_bank, bit)
        onset = dev.clock_ms
        dev.reboot(rng)
        dev.power_cycle(rng, health=True)
        return onset
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return None


def _scn_power_loss_mid_write(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    chunks_before_cut = rng.randint(1, CHUNKS_PER_IMAGE - 1)
    if not inject:
        _stage_and_commit(dev, rng, raw)
        return None
    dev.ota_stage(raw, rng, stop_after_chunks=chunks_before_cut)
    onset = dev.events[-1][0]
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    # 재시도 — 끊긴 스테이징은 부팅 때 지워졌고, 처음부터 다시 올린다.
    retry_raw = _image(rng, 2, 2)
    stage = dev.ota_stage(retry_raw, rng)
    if stage.ok:
        dev.reboot(rng)
        dev.power_cycle(rng, health=True)
    return onset


def _scn_power_loss_before_boot_commit(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    dev.reboot(rng)
    if not inject:
        dev.power_cycle(rng, health=True)
        return None
    onset: float | None = None
    for _ in range(MAX_TRIAL_BOOTS):
        boot = dev.boot_once(rng)
        if boot.outcome is not BootOutcome.TRIAL_BOOT:
            break
        dev.run_health(rng, ok=True)
        if onset is None:
            onset = dev.clock_ms
        dev.event("power_loss_before_commit")
        dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_watchdog_boot_loop_auto_rollback(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    dev.reboot(rng)
    if not inject:
        dev.power_cycle(rng, health=True)
        return None
    onset: float | None = None
    for _ in range(MAX_TRIAL_BOOTS):
        boot = dev.boot_once(rng)
        if boot.outcome is not BootOutcome.TRIAL_BOOT:
            break
        if onset is None:
            onset = dev.clock_ms
        dev.run_health(rng, ok=False)
        dev.watchdog_reset(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_slot_swap_stuck(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    dev.reboot(rng)
    boot = dev.boot_once(rng)
    if boot.outcome is not BootOutcome.TRIAL_BOOT:
        raise RuntimeError(f"expected trial boot: {boot.outcome}")
    dev.run_health(rng, ok=True)
    onset = dev.clock_ms
    if inject:
        dev.store.pending_fault = "drop"
    commit = dev.commit_boot(rng)
    if not commit.committed:
        dev.reboot(rng)
        dev.power_cycle(rng, health=True)
    return onset if inject else None


def _scn_double_fault_both_slots_unbootable(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    bit_b = rng.randint(0, PAYLOAD_LEN * 8 - 1)
    bit_a = rng.randint(0, PAYLOAD_LEN * 8 - 1)
    if not inject:
        dev.reboot(rng)
        dev.power_cycle(rng, health=True)
        return None
    # v1(활성 A)과 v2(시험 대기 B) 페이로드 둘 다 비트 로트.
    dev.flash["A"] = bytearray(flip_payload_bit(bytes(dev.flash["A"]), bit_a))
    dev.flash["B"] = bytearray(flip_payload_bit(bytes(dev.flash["B"]), bit_b))
    onset = dev.clock_ms
    dev.reboot(rng)
    dev.power_cycle(rng, health=True)
    return onset


def _scn_torn_metadata_write(
    dev: BootloaderDevice, rng: SplitMix64, inject: bool
) -> float | None:
    raw = _image(rng, 2, 2)
    stage = dev.ota_stage(raw, rng)
    if not stage.ok:
        raise RuntimeError(f"stage failed: {stage.reason}")
    dev.reboot(rng)
    boot = dev.boot_once(rng)
    if boot.outcome is not BootOutcome.TRIAL_BOOT:
        raise RuntimeError(f"expected trial boot: {boot.outcome}")
    dev.run_health(rng, ok=True)
    onset = dev.clock_ms
    if inject:
        dev.store.pending_fault = "tear"
    commit = dev.commit_boot(rng)
    if not commit.committed:
        dev.reboot(rng)
        dev.power_cycle(rng, health=True)
    return onset if inject else None


_RUNNERS: dict[str, Runner] = {
    "download_truncation": _scn_download_truncation,
    "image_hash_tamper": _scn_image_hash_tamper,
    "bad_signature": _scn_bad_signature,
    "anti_rollback_downgrade": _scn_anti_rollback_downgrade,
    "incompatible_hw_id": _scn_incompatible_hw_id,
    "metadata_crc_corruption": _scn_metadata_crc_corruption,
    "power_loss_mid_write": _scn_power_loss_mid_write,
    "power_loss_before_boot_commit": _scn_power_loss_before_boot_commit,
    "watchdog_boot_loop_auto_rollback": _scn_watchdog_boot_loop_auto_rollback,
    "slot_swap_stuck": _scn_slot_swap_stuck,
    "double_fault_both_slots_unbootable": (
        _scn_double_fault_both_slots_unbootable
    ),
    "torn_metadata_write": _scn_torn_metadata_write,
}


def run_trial(
    key: str, rng: SplitMix64, *, inject: bool = True
) -> TrialOutcome:
    """한 시행 — 새 기기를 초기화하고 시나리오를 돌린 뒤 계약대로 채점한다."""
    spec = SCENARIO_BY_KEY[key]
    dev = _new_device(rng)
    onset = _RUNNERS[key](dev, rng, inject)
    signals = dev.fault_signals()
    hit = next(
        ((t, r) for t, r in signals if r == spec.expected_reason), None
    )
    detected = hit is not None
    latency: float | None = None
    if hit is not None and onset is not None:
        latency = round(hit[0] - onset, 3)
    final = dev.final_state()
    hazard_free = dev.hazard_free()
    if spec.recovered_expected:
        recovered = final == spec.expected_final_state and hazard_free
    else:
        recovered = False
    return TrialOutcome(
        detected=detected,
        reason=hit[1] if hit is not None else "",
        latency_ms=latency,
        recovered=recovered,
        final_state=final,
        hazard_free=hazard_free,
        boots=dev.boots,
        reboots=dev.reboots,
        trial_boots=dev.trial_boots_run,
        signals=[r for _, r in signals],
    )


def control_false_alarm(
    spec: ScenarioSpec, rng: SplitMix64
) -> tuple[bool, str]:
    """같은 시드의 정상 대조 — 결함 신호 0 · 기대 최종 상태 · 위험 잔여 없음."""
    dev = _new_device(rng)
    _RUNNERS[spec.key](dev, rng, False)
    signals = dev.fault_signals()
    final = dev.final_state()
    clean = (
        not signals
        and final == spec.control_final_state
        and dev.hazard_free()
    )
    return (not clean), final


# ── 정상 시퀀스 3갈래 ────────────────────────────────────────────────────────
def _normal_update_commit(rng: SplitMix64) -> tuple[bool, str]:
    """v2 커밋 → v3(다른 슬롯) 커밋 — 연속 업데이트 교대."""
    dev = _new_device(rng)
    raw2 = _image(rng, 2, 2)
    stage2 = dev.ota_stage(raw2, rng)
    dev.reboot(rng)
    cycle2 = dev.power_cycle(rng, health=True)
    raw3 = _image(rng, 3, 3)
    stage3 = dev.ota_stage(raw3, rng)
    dev.reboot(rng)
    cycle3 = dev.power_cycle(rng, health=True)
    load = dev.store.load()
    meta = load.meta
    ok = (
        stage2.ok
        and stage3.ok
        and cycle2.outcome is BootOutcome.COMMITTED
        and cycle2.slot == "B"
        and cycle2.image_version == 2
        and cycle2.trial_count == 1
        and cycle3.outcome is BootOutcome.COMMITTED
        and cycle3.slot == "A"
        and cycle3.image_version == 3
        and cycle3.trial_count == 1
        and meta is not None
        and meta.active_slot == "A"
        and meta.anti_rollback_version == 3
        and dev.final_state() == "A:v3"
        and dev.hazard_free()
        and not dev.fault_signals()
    )
    detail = (
        f"{cycle2.outcome}/{cycle3.outcome} final={dev.final_state()}"
    )
    return (not ok), detail


def _normal_rollback_watchdog(rng: SplitMix64) -> tuple[bool, str]:
    """새 슬롯 건강 검사 실패 → 워치독 2회 → 자동 롤백(설계된 복구 경로)."""
    dev = _new_device(rng)
    raw2 = _image(rng, 2, 2)
    stage = dev.ota_stage(raw2, rng)
    dev.reboot(rng)
    cycle = dev.power_cycle(rng, health=False)
    load = dev.store.load()
    meta = load.meta
    signals = [r for _, r in dev.fault_signals()]
    ok = (
        stage.ok
        and cycle.outcome is BootOutcome.ROLLED_BACK
        and cycle.slot == "A"
        and cycle.image_version == 1
        and cycle.reason == "trial_exhausted"
        and cycle.trial_count == MAX_TRIAL_BOOTS
        and meta is not None
        and meta.anti_rollback_version == 1
        and meta.slots["B"].state == SlotState.INVALID
        and dev.final_state() == "A:v1"
        and dev.hazard_free()
        and signals == ["trial_exhausted"]
    )
    return (not ok), f"{cycle.outcome}/{cycle.reason}"


def _normal_idle_boot(rng: SplitMix64) -> tuple[bool, str]:
    """업데이트 없이 재부팅 — 활성 슬롯 정상 부팅."""
    dev = _new_device(rng)
    dev.reboot(rng)
    cycle = dev.power_cycle(rng, health=True)
    ok = (
        cycle.outcome is BootOutcome.BOOT_OK
        and cycle.slot == "A"
        and cycle.image_version == 1
        and cycle.trial_count == 0
        and dev.final_state() == "A:v1"
        and dev.hazard_free()
        and not dev.fault_signals()
    )
    return (not ok), f"{cycle.outcome}"


_NORMAL_RUNNERS: dict[str, Callable[[SplitMix64], tuple[bool, str]]] = {
    "normal_update_commit": _normal_update_commit,
    "normal_rollback_watchdog": _normal_rollback_watchdog,
    "normal_idle_boot": _normal_idle_boot,
}


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    total_false = 0
    total_trials = 0
    for stream, name in enumerate(NORMAL_SUITES, start=1):
        false_alarms = 0
        details: Counter[str] = Counter()
        for trial in range(normal_trials):
            rng = SplitMix64(_trial_seed(base_seed, stream, trial))
            bad, detail = _NORMAL_RUNNERS[name](rng)
            if bad:
                false_alarms += 1
                details[detail] += 1
        suites[name] = {
            "trials": normal_trials,
            "false_alarms": false_alarms,
            "false_alarm_rate_pct": round(
                100.0 * false_alarms / max(1, normal_trials), 4
            ),
            "false_alarm_details": dict(sorted(details.items())),
        }
        total_false += false_alarms
        total_trials += normal_trials
    return {
        "order": list(NORMAL_SUITES),
        "suites": suites,
        "trials": total_trials,
        "false_alarms": total_false,
        "false_positive_rate_pct": round(
            100.0 * total_false / max(1, total_trials), 4
        ),
        "wilson95_upper_pct": round(
            B.wilson_upper_pct(total_false, total_trials), 4
        ),
        "updates_committed": normal_trials * 2,
        "rollbacks_expected": normal_trials,
        "idle_boots": normal_trials,
    }


# ── 결함 시나리오 집계 ───────────────────────────────────────────────────────
def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(B.median(ordered), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
        "p05": round(B.percentile(ordered, 0.05), 3),
        "p95": round(B.percentile(ordered, 0.95), 3),
    }


def _scenario_block(
    spec: ScenarioSpec, index: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    fault_stream = 100 + index * 2
    control_stream = 100 + index * 2 + 1
    detected = 0
    recovered = 0
    control_false = 0
    control_final: Counter[str] = Counter()
    latencies: list[float] = []
    reason_counts: Counter[str] = Counter()
    final_counts: Counter[str] = Counter()
    signal_counts: Counter[str] = Counter()
    boots: list[int] = []
    reboots: list[int] = []
    trial_boots: list[int] = []
    hazard_missing = 0
    for trial in range(fault_trials):
        rng = SplitMix64(_trial_seed(base_seed, fault_stream, trial))
        outcome = run_trial(spec.key, rng, inject=True)
        if outcome.detected:
            detected += 1
            if outcome.reason:
                reason_counts[outcome.reason] += 1
        if outcome.latency_ms is not None:
            latencies.append(outcome.latency_ms)
        if outcome.recovered:
            recovered += 1
        final_counts[outcome.final_state] += 1
        if not outcome.hazard_free:
            hazard_missing += 1
        for sig in outcome.signals:
            signal_counts[sig] += 1
        boots.append(outcome.boots)
        reboots.append(outcome.reboots)
        trial_boots.append(outcome.trial_boots)
        rng_c = SplitMix64(_trial_seed(base_seed, control_stream, trial))
        false_alarm, final = control_false_alarm(spec, rng_c)
        control_final[final] += 1
        if false_alarm:
            control_false += 1
    return {
        "key": spec.key,
        "title": spec.title,
        "fault_kind": spec.fault_kind,
        "fault_description": spec.fault_description,
        "expected_reason": spec.expected_reason,
        "expected_final_state": spec.expected_final_state,
        "recovered_expected": spec.recovered_expected,
        "control_final_state": spec.control_final_state,
        "detection": spec.detection,
        "limitation": spec.limitation,
        "detail": spec.detail,
        "trials": fault_trials,
        "detected": detected,
        "detection_rate_pct": round(
            100.0 * detected / max(1, fault_trials), 4
        ),
        "recovered": recovered,
        "recovery_rate_pct": round(
            100.0 * recovered / max(1, fault_trials), 4
        ),
        "latency_ms": _latency_stats(latencies),
        "reason_counts": dict(sorted(reason_counts.items())),
        "final_state_counts": dict(sorted(final_counts.items())),
        "signal_counts": dict(sorted(signal_counts.items())),
        "hazard_missing": hazard_missing,
        "boots": {
            "median": round(B.median(boots), 3),
            "max": max(boots),
        },
        "reboots": {
            "median": round(B.median(reboots), 3),
            "max": max(reboots),
        },
        "trial_boots": {
            "median": round(B.median(trial_boots), 3),
            "max": max(trial_boots),
        },
        "control_trials": fault_trials,
        "control_false_alarms": control_false,
        "control_final_states": dict(sorted(control_final.items())),
    }


# ── 벡터·설정·카탈로그 ───────────────────────────────────────────────────────
def _vectors() -> dict[str, Any]:
    payload = bytes((i * 7 + 3) & 0xFF for i in range(PAYLOAD_LEN))
    raw = build_image(payload, image_version=2, security_version=2)
    digest = hashlib.sha256(payload).hexdigest()
    hmac_vec = hmac_sha256(b"Jefe", b"what do ya want for nothing?").hex()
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
                payload_sha256="0" * 64,
                image_len=HEADER_LEN + PAYLOAD_LEN,
            ),
            "B": SlotMeta(),
        },
    )
    record = encode_bank(meta)
    store = MetadataStore()
    store.write(meta)
    store.corrupt_bank(0, 40)
    corrupted = store.load()
    bad_meta = BootMetadata(
        seq=5,
        active_slot="B",
        pending_slot="A",
        trial_boots=1,
        anti_rollback_version=2,
        slots=meta.slots,
    )
    second = MetadataStore()
    second.write(meta)
    second.write(replace(bad_meta, seq=3))
    second.corrupt_bank(1, 0)
    fallback = second.load()
    return {
        "sha256_abc": hashlib.sha256(b"abc").hexdigest(),
        "hmac_rfc4231_tc2": hmac_vec,
        "header_len": HEADER_LEN,
        "prefix_len": PREFIX_LEN,
        "signature_len": B.SIGNATURE_LEN,
        "payload_len": PAYLOAD_LEN,
        "image_len": len(raw),
        "chunks_per_image": CHUNKS_PER_IMAGE,
        "chunk_size": CHUNK_SIZE,
        "payload_sha256": digest,
        "signature_hex": raw[PREFIX_LEN:HEADER_LEN].hex(),
        "image_prefix_hex": raw[:16].hex().upper(),
        "image_tail_hex": raw[-8:].hex().upper(),
        "verify_ok": verify_image(raw, anti_rollback_version=2).ok,
        "verify_reason": verify_image(raw, anti_rollback_version=2).reason,
        "truncated_header": verify_image(
            raw[: HEADER_LEN - 1], anti_rollback_version=2
        ).reason,
        "truncated_payload": verify_image(
            raw[:-1], anti_rollback_version=2
        ).reason,
        "bad_magic": verify_image(
            bytes([0x58]) + raw[1:], anti_rollback_version=2
        ).reason,
        "hw_mismatch": verify_image(
            raw, device_hw_id="HW02", anti_rollback_version=2
        ).reason,
        "anti_rollback": verify_image(
            raw, anti_rollback_version=3
        ).reason,
        "hash_mismatch": verify_image(
            flip_payload_bit(raw, 123), anti_rollback_version=2
        ).reason,
        "signature_invalid": verify_image(
            flip_signature_bit(raw, 7), anti_rollback_version=2
        ).reason,
        "wrong_key": verify_image(
            build_image(
                payload,
                image_version=2,
                security_version=2,
                material=B.WRONG_TEST_MATERIAL,
            ),
            anti_rollback_version=2,
        ).reason,
        "header_tamper": verify_image(
            bytes(raw[:8]) + bytes([0, 3]) + raw[10:],
            anti_rollback_version=2,
        ).reason,
        "metadata_bank_bytes": len(record),
        "metadata_roundtrip": decode_bank(record) is not None,
        "metadata_corrupt_decode": decode_bank(
            bytes([record[0] ^ 0x01]) + record[1:]
        )
        is None,
        "metadata_blank_load_reason": MetadataStore().load().reason,
        "metadata_corrupt_only_reason": corrupted.reason,
        "metadata_corrupt_only_recovered": corrupted.recovered,
        "metadata_fallback_seq": fallback.seq,
        "metadata_fallback_recovered": fallback.recovered,
        "metadata_fallback_reason": fallback.reason,
        "key_id": B.SIM_KEY_ID,
        "material_len": len(SIM_TEST_MATERIAL),
    }


def _outcome_catalog() -> list[dict[str, str]]:
    return [
        {
            "outcome": BootOutcome.BOOT_OK.value,
            "meaning": "활성 슬롯 검증 통과 — 정상 부팅",
        },
        {
            "outcome": BootOutcome.TRIAL_BOOT.value,
            "meaning": "pending 슬롯 시험 부팅 — 시험 횟수 증가",
        },
        {
            "outcome": BootOutcome.COMMITTED.value,
            "meaning": "건강 검사 통과 → 활성 슬롯 전환·안티롤백 진행",
        },
        {
            "outcome": BootOutcome.ROLLED_BACK.value,
            "meaning": "시험 한도·검증 실패 → 구 슬롯으로 폴백 부팅",
        },
        {
            "outcome": BootOutcome.SAFE_RECOVERY.value,
            "meaning": "양 슬롯 검증 실패 — 복구 이미지·서비스 필요",
        },
    ]


def _signal_catalog() -> list[dict[str, str]]:
    meanings = {
        "truncated": "헤더·페이로드 길이가 헤더의 payload_len 과 다름",
        "format_error": "매직 불일치 — 이미지가 아님",
        "hw_mismatch": "이미지 HW ID 가 기기와 다름",
        "anti_rollback": "security_version < anti_rollback_version",
        "hash_mismatch": "페이로드 SHA-256 불일치",
        "signature_invalid": "HMAC-SHA256 서명 불일치",
        "metadata_crc_fallback": "메타데이터 활성 뱅크 CRC 실패 → 백업 뱅크 사용",
        "dirty_staging_erased": "EMPTY 슬롯에 남은 끊긴 스테이징을 지움",
        "trial_exhausted": "시험 부팅 한도 소진 → pending 무효화·롤백",
        "commit_not_persisted": "커밋 뒤 재읽기에서 활성 슬롯 미전환",
        "both_slots_invalid": "양 슬롯 검증 실패 → SAFE_RECOVERY",
        "safe_recovery_metadata": "메타데이터 두 뱅크 모두 무효 → SAFE_RECOVERY",
    }
    return [
        {"reason": reason, "meaning": meanings[reason]}
        for reason in B.FAULT_REASONS
    ]


def _config(normal_trials: int, fault_trials: int, base_seed: int) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "normal_suites": list(NORMAL_SUITES),
        "payload_len": PAYLOAD_LEN,
        "chunk_size": CHUNK_SIZE,
        "chunks_per_image": CHUNKS_PER_IMAGE,
        "header_len": HEADER_LEN,
        "prefix_len": PREFIX_LEN,
        "signature_len": B.SIGNATURE_LEN,
        "max_trial_boots": MAX_TRIAL_BOOTS,
        "bank_count": BANK_COUNT,
        "hw_id": DEFAULT_HW_ID,
        "slots": list(SLOTS),
        "key_id": B.SIM_KEY_ID,
        "clock_ms": {
            "meta_load": B.META_LOAD_MS,
            "meta_write": B.META_WRITE_MS,
            "meta_readback": B.META_READBACK_MS,
            "erase": B.ERASE_MS,
            "chunk_write": B.CHUNK_WRITE_MS,
            "verify": B.VERIFY_MS,
            "boot": B.BOOT_MS,
            "health": B.HEALTH_MS,
            "watchdog": B.WATCHDOG_MS,
            "reboot": B.REBOOT_MS,
            "op_jitter": B.OP_JITTER_MS,
        },
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 시퀀스 3갈래와 결함 시나리오 12종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(
            spec, index, fault_trials, base_seed
        )
    elapsed = time.perf_counter() - started

    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    detected_scenarios = [s.key for s in SCENARIOS if s.detection == "detected"]
    limitation_scenarios = [
        s.key for s in SCENARIOS if s.detection == "limitation"
    ]
    total_detected = sum(int(s["detected"]) for s in scenarios.values())
    total_recovered = sum(int(s["recovered"]) for s in scenarios.values())
    total_trials = len(SCENARIOS) * fault_trials
    total_control = sum(
        int(s["control_false_alarms"]) for s in scenarios.values()
    )
    auto_keys = [s.key for s in SCENARIOS if s.recovered_expected]
    auto_trials = sum(int(scenarios[k]["trials"]) for k in auto_keys)
    auto_recovered = sum(int(scenarios[k]["recovered"]) for k in auto_keys)
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/ota_rollback",
        "title": "차량 SW QA #4: 가상 OTA A/B 슬롯·안티롤백·전원 차단 복구 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(normal_trials, fault_trials, base_seed),
        "vectors": _vectors(),
        "outcome_catalog": _outcome_catalog(),
        "signal_catalog": _signal_catalog(),
        "normal": normal,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_trials,
            "detected": total_detected,
            "detection_rate_pct": round(
                100.0 * total_detected / max(1, total_trials), 4
            ),
            "recovered": total_recovered,
            "recovery_rate_pct": round(
                100.0 * total_recovered / max(1, total_trials), 4
            ),
            "auto_recovery_trials": auto_trials,
            "auto_recovered": auto_recovered,
            "auto_recovery_rate_pct": round(
                100.0 * auto_recovered / max(1, auto_trials), 4
            ),
            "limitation_scenarios": len(limitation_scenarios),
            "limitation_keys": limitation_scenarios,
            "detected_scenarios": len(detected_scenarios),
            "control_trials": total_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_false_alarms": int(normal["false_alarms"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 OTA/부트로더 결함 주입 실험")
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %)"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        print(
            f"{key:36s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"대조 오탐 {scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['fault_scenarios']}종 × {args.fault_trials}회 = "
        f"탐지 {totals['detected']}/{totals['fault_trials']} · 복구 "
        f"{totals['recovered']}/{totals['fault_trials']} (자동 복구 대상 "
        f"{totals['auto_recovered']}/{totals['auto_recovery_trials']}) · "
        f"대조 오탐 {totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
