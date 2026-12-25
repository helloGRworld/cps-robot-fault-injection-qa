"""차량 SW QA #4 — 가상 차량 OTA/부트로더 A/B 슬롯 모델.

표준 라이브러리만으로 OTA 이미지 헤더·SHA-256 해시·모의 HMAC-SHA256 서명, A/B
슬롯 플래시, 메타데이터 2뱅크(CRC-32), 시험 부팅(trial boot)·부팅 커밋·워치독
롤백·안티롤백·안전 복구(SAFE_RECOVERY) 부트로더 상태기를 만든다.

실제 차량·ECU·하드웨어 HSM·상용 부트로더 실측이 아니며 ISO 24089 인증도 아니다.
서명 키는 공개된 모의 테스트 키(비밀 아님)다. 가상 시계 상수(ms)는 합성 값이다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

# ── 형식 상수 ────────────────────────────────────────────────────────────────
MAGIC = b"OTA4"
DEFAULT_HW_ID = "HW01"
SIM_KEY_ID = "SIM-KEY-01"
# 공개 모의 테스트 키 — 비밀 값이 아니며 실제 HSM 키가 아니다.
SIM_TEST_MATERIAL = b"ota-sim-public-test-key-v1"
WRONG_TEST_MATERIAL = b"ota-sim-wrong-key-v1"

PREFIX_STRUCT = struct.Struct(">4s4sHHI32s")
PREFIX_LEN = PREFIX_STRUCT.size  # 48 = magic 4 + hw 4 + ver 2 + sec 2 + len 4 + sha 32
SIGNATURE_LEN = 32
HEADER_LEN = PREFIX_LEN + SIGNATURE_LEN  # 80
PAYLOAD_LEN = 16384
CHUNK_SIZE = 4096
IMAGE_BYTES = HEADER_LEN + PAYLOAD_LEN  # 16464
CHUNKS_PER_IMAGE = (IMAGE_BYTES + CHUNK_SIZE - 1) // CHUNK_SIZE  # 5
SLOTS: tuple[str, str] = ("A", "B")
MAX_TRIAL_BOOTS = 2
BANK_COUNT = 2

# 가상 시계 상수(ms) — 합성 상수이며 실측값이 아니다.
META_LOAD_MS = 3.0
META_WRITE_MS = 8.0
META_READBACK_MS = 3.0
ERASE_MS = 15.0
CHUNK_WRITE_MS = 20.0
VERIFY_MS = 12.0
BOOT_MS = 250.0
HEALTH_MS = 100.0
WATCHDOG_MS = 300.0
REBOOT_MS = 100.0
OP_JITTER_MS = 1.0

# 검출 사유 — 이 문자열들이 이벤트 로그에 남으면 결함 신호로 센다.
FAULT_REASONS: tuple[str, ...] = (
    "truncated",
    "format_error",
    "hw_mismatch",
    "anti_rollback",
    "hash_mismatch",
    "signature_invalid",
    "metadata_crc_fallback",
    "dirty_staging_erased",
    "trial_exhausted",
    "commit_not_persisted",
    "both_slots_invalid",
    "safe_recovery_metadata",
)


class SlotState(StrEnum):
    EMPTY = "EMPTY"
    VALID = "VALID"
    PENDING = "PENDING"
    INVALID = "INVALID"


class BootOutcome(StrEnum):
    BOOT_OK = "BOOT_OK"
    TRIAL_BOOT = "TRIAL_BOOT"
    COMMITTED = "COMMITTED"
    ROLLED_BACK = "ROLLED_BACK"
    SAFE_RECOVERY = "SAFE_RECOVERY"


def other_slot(slot: str) -> str:
    """A↔B."""
    return "B" if slot == "A" else "A"


# ── 이미지 형식 ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ImageHeader:
    magic: bytes
    hw_id: str
    image_version: int
    security_version: int
    payload_len: int
    payload_sha256: bytes
    signature: bytes


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    reason: str
    header: ImageHeader | None = None


def _hw_bytes(hw_id: str) -> bytes:
    raw = hw_id.encode("ascii", errors="replace")[:4]
    return raw.ljust(4, b"\x00")


def hmac_sha256(material: bytes, message: bytes) -> bytes:
    """HMAC-SHA256 — 모의 서명(표준 라이브러리 hmac). 실제 HSM 서명이 아니다."""
    return hmac.new(material, message, hashlib.sha256).digest()


def build_image(
    payload: bytes,
    *,
    image_version: int,
    security_version: int,
    hw_id: str = DEFAULT_HW_ID,
    material: bytes = SIM_TEST_MATERIAL,
) -> bytes:
    """OTA 이미지 — 헤더 접두 48바이트 + HMAC-SHA256 서명 32바이트 + 페이로드."""
    digest = hashlib.sha256(payload).digest()
    prefix = PREFIX_STRUCT.pack(
        MAGIC,
        _hw_bytes(hw_id),
        image_version,
        security_version,
        len(payload),
        digest,
    )
    return prefix + hmac_sha256(material, prefix) + payload


def parse_header(raw: bytes) -> ImageHeader | None:
    """헤더 80바이트를 꺼낸다 — 길이가 모자라거나 매직이 다르면 None."""
    if len(raw) < HEADER_LEN:
        return None
    magic, hw_raw, image_version, security_version, payload_len, digest = (
        PREFIX_STRUCT.unpack_from(raw, 0)
    )
    if magic != MAGIC:
        return None
    return ImageHeader(
        magic=magic,
        hw_id=hw_raw.rstrip(b"\x00").decode("ascii", errors="replace"),
        image_version=image_version,
        security_version=security_version,
        payload_len=payload_len,
        payload_sha256=digest,
        signature=raw[PREFIX_LEN:HEADER_LEN],
    )


def verify_image(
    raw: bytes,
    *,
    device_hw_id: str = DEFAULT_HW_ID,
    anti_rollback_version: int,
    material: bytes = SIM_TEST_MATERIAL,
) -> VerifyResult:
    """검증 순서 — 헤더·길이 → HW ID → 안티롤백 → 페이로드 해시 → 서명."""
    if len(raw) < HEADER_LEN:
        return VerifyResult(False, "truncated")
    if raw[:4] != MAGIC:
        return VerifyResult(False, "format_error")
    header = parse_header(raw)
    if header is None:
        return VerifyResult(False, "format_error")
    if header.payload_len != len(raw) - HEADER_LEN:
        return VerifyResult(False, "truncated", header)
    if header.hw_id != device_hw_id:
        return VerifyResult(False, "hw_mismatch", header)
    if header.security_version < anti_rollback_version:
        return VerifyResult(False, "anti_rollback", header)
    payload = raw[HEADER_LEN:]
    if hashlib.sha256(payload).digest() != header.payload_sha256:
        return VerifyResult(False, "hash_mismatch", header)
    if not hmac.compare_digest(
        hmac_sha256(material, raw[:PREFIX_LEN]), header.signature
    ):
        return VerifyResult(False, "signature_invalid", header)
    return VerifyResult(True, "ok", header)


def flip_bit(raw: bytes, bit_index: int) -> bytes:
    """raw 의 절대 비트 위치 하나를 뒤집은 사본(비트 로트·변조 모의)."""
    if not 0 <= bit_index < len(raw) * 8:
        raise ValueError(f"bit index out of range: {bit_index}")
    buf = bytearray(raw)
    buf[bit_index // 8] ^= 1 << (bit_index % 8)
    return bytes(buf)


def flip_payload_bit(raw: bytes, payload_bit: int) -> bytes:
    """페이로드 안의 비트 하나를 뒤집는다(해시만 깨지는 변조)."""
    payload_len = len(raw) - HEADER_LEN
    if payload_len <= 0:
        raise ValueError("image has no payload")
    return flip_bit(raw, HEADER_LEN * 8 + (payload_bit % (payload_len * 8)))


def flip_signature_bit(raw: bytes, signature_bit: int) -> bytes:
    """서명 필드 안의 비트 하나를 뒤집는다(해시는 그대로, 서명만 깨짐)."""
    return flip_bit(
        raw, PREFIX_LEN * 8 + (signature_bit % (SIGNATURE_LEN * 8))
    )


# ── 메타데이터 2뱅크 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SlotMeta:
    state: SlotState = SlotState.EMPTY
    image_version: int = 0
    security_version: int = 0
    payload_sha256: str = ""
    image_len: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "image_version": self.image_version,
            "security_version": self.security_version,
            "payload_sha256": self.payload_sha256,
            "image_len": self.image_len,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SlotMeta:
        return cls(
            state=SlotState(str(data["state"])),
            image_version=int(data["image_version"]),
            security_version=int(data["security_version"]),
            payload_sha256=str(data["payload_sha256"]),
            image_len=int(data["image_len"]),
        )


@dataclass(frozen=True)
class BootMetadata:
    seq: int
    active_slot: str
    pending_slot: str | None
    trial_boots: int
    anti_rollback_version: int
    slots: dict[str, SlotMeta]

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "active_slot": self.active_slot,
            "pending_slot": self.pending_slot,
            "trial_boots": self.trial_boots,
            "anti_rollback_version": self.anti_rollback_version,
            "slots": {name: self.slots[name].to_dict() for name in SLOTS},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BootMetadata:
        slots_raw = data["slots"]
        if not isinstance(slots_raw, dict):
            raise TypeError("slots must be an object")
        pending = data["pending_slot"]
        return cls(
            seq=int(data["seq"]),
            active_slot=str(data["active_slot"]),
            pending_slot=None if pending is None else str(pending),
            trial_boots=int(data["trial_boots"]),
            anti_rollback_version=int(data["anti_rollback_version"]),
            slots={
                name: SlotMeta.from_dict(slots_raw[name]) for name in SLOTS
            },
        )


def encode_bank(meta: BootMetadata) -> bytes:
    """뱅크 레코드 — CRC-32(4바이트 빅엔디언) + 정규화 JSON 페이로드."""
    payload = json.dumps(
        meta.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return crc.to_bytes(4, "big") + payload


def decode_bank(record: bytes | None) -> BootMetadata | None:
    """뱅크 레코드를 읽고 CRC-32 와 스키마를 검증한다 — 깨졌으면 None."""
    if record is None or len(record) < 5:
        return None
    crc = int.from_bytes(record[:4], "big")
    payload = record[4:]
    if (zlib.crc32(payload) & 0xFFFFFFFF) != crc:
        return None
    try:
        data = json.loads(payload.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        meta = BootMetadata.from_dict(data)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None
    if meta.active_slot not in SLOTS:
        return None
    if meta.pending_slot is not None and meta.pending_slot not in SLOTS:
        return None
    return meta


@dataclass(frozen=True)
class MetadataLoad:
    meta: BootMetadata | None
    reason: str  # "ok" | "bank_crc_fallback" | "no_valid_bank" | "blank"
    recovered: bool
    valid_banks: tuple[int, ...]
    corrupted_banks: tuple[int, ...]
    seq: int | None


class MetadataStore:
    """메타데이터 2뱅크 플래시 모델 — 번갈아 쓰고 불러올 때 CRC-32 로 고른다."""

    def __init__(self) -> None:
        self.banks: list[bytes | None] = [None, None]
        self.next_bank = 0
        self.writes = 0
        self.torn_writes = 0
        self.dropped_writes = 0
        self.pending_fault: str | None = None  # "tear" | "drop" | None

    def write(self, meta: BootMetadata) -> str:
        """다음 뱅크에 레코드를 쓴다 → 결과 "ok" | "torn" | "dropped"."""
        self.writes += 1
        fault = self.pending_fault
        self.pending_fault = None
        if fault == "drop":
            # 슬롯 스와프 미반영 — 쓰기가 조용히 사라진다(뱅크 선택도 그대로).
            self.dropped_writes += 1
            return "dropped"
        record = encode_bank(meta)
        if fault == "tear":
            # 전원 차단 — 레코드 앞 절반만 기록된다.
            record = record[: len(record) // 2]
            self.torn_writes += 1
        self.banks[self.next_bank] = record
        self.next_bank ^= 1
        return "torn" if fault == "tear" else "ok"

    def load(self) -> MetadataLoad:
        valid: list[tuple[int, int, BootMetadata]] = []
        corrupted: list[int] = []
        for index, record in enumerate(self.banks):
            if record is None:
                continue
            meta = decode_bank(record)
            if meta is None:
                corrupted.append(index)
            else:
                valid.append((meta.seq, index, meta))
        if not valid:
            reason = "no_valid_bank" if corrupted else "blank"
            return MetadataLoad(None, reason, False, (), tuple(corrupted), None)
        valid.sort(key=lambda item: item[0])
        seq, _index, meta = valid[-1]
        recovered = bool(corrupted) and len(valid) == 1
        reason = "bank_crc_fallback" if recovered else "ok"
        return MetadataLoad(
            meta,
            reason,
            recovered,
            tuple(item[1] for item in valid),
            tuple(corrupted),
            seq,
        )

    def corrupt_bank(self, index: int, bit_index: int = 0) -> bool:
        """뱅크 레코드의 비트 하나를 뒤집는다(비트 로트 모의) → 성공 여부."""
        record = self.banks[index]
        if record is None:
            return False
        self.banks[index] = flip_bit(record, bit_index % (len(record) * 8))
        return True


# ── 부팅·업데이트 보고서 ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class BootReport:
    outcome: BootOutcome
    slot: str | None
    image_version: int
    reason: str
    trial_index: int = 0
    metadata_recovered: bool = False
    dirty_erased: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class StageReport:
    ok: bool
    reason: str
    target: str | None = None
    rejected: bool = False
    power_loss: bool = False
    image_version: int = 0
    security_version: int = 0


@dataclass(frozen=True)
class CommitReport:
    committed: bool
    reason: str
    slot: str | None = None
    metadata_recovered: bool = False


@dataclass(frozen=True)
class CycleReport:
    outcome: BootOutcome
    slot: str | None
    image_version: int
    reason: str
    boots: int
    reboots: int
    trial_count: int
    commit_attempts: int
    metadata_recovered: bool
    dirty_erased: tuple[str, ...]


# ── 가상 ECU ────────────────────────────────────────────────────────────────
class BootloaderDevice:
    """가상 차량 ECU — A/B 슬롯 플래시, 메타데이터 2뱅크, 부트로더 상태기."""

    def __init__(self, *, hw_id: str = DEFAULT_HW_ID) -> None:
        self.hw_id = hw_id
        self.flash: dict[str, bytearray] = {name: bytearray() for name in SLOTS}
        self.store = MetadataStore()
        self.meta: BootMetadata | None = None
        self.clock_ms = 0.0
        self.events: list[tuple[float, str]] = []
        self.boots = 0
        self.reboots = 0
        self.trial_boots_run = 0
        self.running_slot: str | None = None
        self.running_version = 0
        self.safe_recovery = False
        self.last_outcome: str = ""
        self.health_checks = 0
        self.watchdogs = 0

    # ── 시계·기록 ──
    def advance(self, base_ms: float, rng: Any | None = None) -> None:
        jitter = 0.0 if rng is None else float(rng.uniform(0.0, OP_JITTER_MS))
        self.clock_ms += base_ms + jitter

    def event(self, reason: str) -> None:
        self.events.append((self.clock_ms, reason))

    def fault_signals(self) -> list[tuple[float, str]]:
        """결함 신호로 보는 이벤트만 시간순으로 돌려준다."""
        return [(t, r) for t, r in self.events if r in FAULT_REASONS]

    def final_state(self) -> str:
        if self.safe_recovery or self.running_slot is None:
            return "SAFE_RECOVERY" if self.safe_recovery else "NONE"
        return f"{self.running_slot}:v{self.running_version}"

    def hazard_free(self) -> bool:
        """미완료 pending·더러운 비활성 슬롯이 남아 있지 않은가."""
        load = self.store.load()
        meta = load.meta
        if meta is None or meta.pending_slot is not None:
            return False
        for name in SLOTS:
            state = meta.slots[name].state
            if state == SlotState.EMPTY and len(self.flash[name]) > 0:
                return False
        return True

    # ── 메타데이터 쓰기 ──
    def _persist(
        self, meta: BootMetadata, rng: Any | None = None
    ) -> BootMetadata:
        persisted = replace(meta, seq=meta.seq + 1)
        self.store.write(persisted)
        self.meta = persisted
        self.advance(META_WRITE_MS, rng)
        return persisted

    # ── 공장 초기화 ──
    def provision(
        self,
        rng: Any | None = None,
        *,
        payload_len: int = PAYLOAD_LEN,
        image_version: int = 1,
        security_version: int = 1,
    ) -> bytes:
        """슬롯 A 에 v1 이미지를 쓰고 메타데이터를 초기화한다."""
        payload = (
            rng.randbytes(payload_len) if rng is not None else bytes(payload_len)
        )
        raw = build_image(
            payload,
            image_version=image_version,
            security_version=security_version,
            hw_id=self.hw_id,
        )
        header = parse_header(raw)
        if header is None:
            raise RuntimeError("provision image parse failed")
        self.flash["A"] = bytearray(raw)
        slots = {
            "A": SlotMeta(
                state=SlotState.VALID,
                image_version=header.image_version,
                security_version=header.security_version,
                payload_sha256=header.payload_sha256.hex(),
                image_len=len(raw),
            ),
            "B": SlotMeta(),
        }
        meta = BootMetadata(
            seq=0,
            active_slot="A",
            pending_slot=None,
            trial_boots=0,
            anti_rollback_version=header.security_version,
            slots=slots,
        )
        self._persist(meta, rng)
        self.running_slot = "A"
        self.running_version = header.image_version
        return raw

    # ── 재부팅 ──
    def reboot(self, rng: Any | None = None) -> None:
        self.advance(REBOOT_MS, rng)
        self.reboots += 1
        self.running_slot = None

    # ── 부트로더 한 번 통과 ──
    def boot_once(self, rng: Any | None = None) -> BootReport:
        """전원 투입 뒤 부트로더 한 번 — 메타데이터 로드·검증·시험 부팅·롤백."""
        self.boots += 1
        self.safe_recovery = False
        self.running_slot = None
        self.advance(META_LOAD_MS, rng)
        load = self.store.load()
        if load.meta is None:
            self.safe_recovery = True
            self.last_outcome = BootOutcome.SAFE_RECOVERY.value
            self.event("safe_recovery_metadata")
            return BootReport(
                BootOutcome.SAFE_RECOVERY,
                None,
                0,
                "safe_recovery_metadata",
                detail=load.reason,
            )
        recovered = load.recovered
        if recovered:
            self.event("metadata_crc_fallback")
        meta = load.meta
        self.meta = meta
        dirty = self._clean_dirty_slot(rng, meta)

        pending = meta.pending_slot
        if pending is not None:
            if meta.trial_boots >= MAX_TRIAL_BOOTS:
                return self._rollback_exhausted(rng, meta, recovered, dirty)
            candidate = pending
        else:
            candidate = meta.active_slot

        self.advance(VERIFY_MS, rng)
        result = verify_image(
            bytes(self.flash[candidate]),
            device_hw_id=self.hw_id,
            anti_rollback_version=meta.anti_rollback_version,
        )
        if not result.ok:
            return self._handle_verify_failure(
                rng, meta, candidate, result.reason, recovered, dirty
            )
        header = result.header
        if header is None:
            raise RuntimeError("verified image has no header")

        if pending is not None:
            new_meta = self._persist(
                replace(meta, trial_boots=meta.trial_boots + 1), rng
            )
            self.trial_boots_run += 1
            self.advance(BOOT_MS, rng)
            self.running_slot = candidate
            self.running_version = header.image_version
            self.last_outcome = BootOutcome.TRIAL_BOOT.value
            self.event("trial_boot")
            return BootReport(
                BootOutcome.TRIAL_BOOT,
                candidate,
                header.image_version,
                "trial_boot",
                trial_index=new_meta.trial_boots,
                metadata_recovered=recovered,
                dirty_erased=dirty,
            )
        self.advance(BOOT_MS, rng)
        self.running_slot = candidate
        self.running_version = header.image_version
        self.last_outcome = BootOutcome.BOOT_OK.value
        self.event("boot_ok")
        return BootReport(
            BootOutcome.BOOT_OK,
            candidate,
            header.image_version,
            "ok",
            metadata_recovered=recovered,
            dirty_erased=dirty,
        )

    def _clean_dirty_slot(
        self, rng: Any | None, meta: BootMetadata
    ) -> str | None:
        """EMPTY 상태인데 플래시에 내용이 남은 슬롯(끊긴 스테이징)을 지운다."""
        dirty: str | None = None
        for name in SLOTS:
            state = meta.slots[name].state
            if state == SlotState.EMPTY and len(self.flash[name]) > 0:
                self.flash[name] = bytearray()
                self.advance(ERASE_MS, rng)
                self.event("dirty_staging_erased")
                dirty = name
        return dirty

    def _rollback_exhausted(
        self,
        rng: Any | None,
        meta: BootMetadata,
        recovered: bool,
        dirty: str | None,
    ) -> BootReport:
        """시험 부팅 한도(MAX_TRIAL_BOOTS)를 넘겼다 — pending 슬롯을 버리고 롤백."""
        pending = meta.pending_slot
        if pending is None:
            raise RuntimeError("rollback without pending slot")
        self.event("trial_exhausted")
        slots = dict(meta.slots)
        slots[pending] = replace(slots[pending], state=SlotState.INVALID)
        marked = replace(meta, pending_slot=None, trial_boots=0, slots=slots)
        self._persist(marked, rng)
        return self._boot_known_good(
            rng, marked, marked.active_slot, "trial_exhausted", recovered, dirty
        )

    def _handle_verify_failure(
        self,
        rng: Any | None,
        meta: BootMetadata,
        candidate: str,
        reason: str,
        recovered: bool,
        dirty: str | None,
    ) -> BootReport:
        """후보 슬롯 검증 실패 — INVALID 표시 뒤 다른 슬롯으로 폴백한다."""
        self.event(reason)
        slots = dict(meta.slots)
        slots[candidate] = replace(slots[candidate], state=SlotState.INVALID)
        marked = replace(meta, pending_slot=None, trial_boots=0, slots=slots)
        if candidate == meta.active_slot:
            fallback = other_slot(candidate)
            if marked.slots[fallback].state == SlotState.VALID:
                marked = replace(marked, active_slot=fallback)
                self._persist(marked, rng)
                return self._boot_known_good(
                    rng, marked, fallback, reason, recovered, dirty
                )
            self._persist(marked, rng)
            self.event("both_slots_invalid")
            self.safe_recovery = True
            self.last_outcome = BootOutcome.SAFE_RECOVERY.value
            return BootReport(
                BootOutcome.SAFE_RECOVERY,
                None,
                0,
                "both_slots_invalid",
                metadata_recovered=recovered,
                dirty_erased=dirty,
            )
        self._persist(marked, rng)
        return self._boot_known_good(
            rng, marked, marked.active_slot, reason, recovered, dirty
        )

    def _boot_known_good(
        self,
        rng: Any | None,
        meta: BootMetadata,
        fallback: str,
        reason: str,
        recovered: bool,
        dirty: str | None,
    ) -> BootReport:
        """폴백 슬롯을 검증하고 부팅한다. 그것도 실패하면 SAFE_RECOVERY."""
        self.advance(VERIFY_MS, rng)
        result = verify_image(
            bytes(self.flash[fallback]),
            device_hw_id=self.hw_id,
            anti_rollback_version=meta.anti_rollback_version,
        )
        if not result.ok:
            self.event(result.reason)
            self.event("both_slots_invalid")
            slots = dict(meta.slots)
            slots[fallback] = replace(slots[fallback], state=SlotState.INVALID)
            self._persist(replace(meta, slots=slots), rng)
            self.safe_recovery = True
            self.last_outcome = BootOutcome.SAFE_RECOVERY.value
            return BootReport(
                BootOutcome.SAFE_RECOVERY,
                None,
                0,
                "both_slots_invalid",
                metadata_recovered=recovered,
                dirty_erased=dirty,
            )
        header = result.header
        if header is None:
            raise RuntimeError("verified image has no header")
        self.advance(BOOT_MS, rng)
        self.running_slot = fallback
        self.running_version = header.image_version
        if meta.active_slot != fallback:
            meta = replace(meta, active_slot=fallback)
            self._persist(meta, rng)
        self.last_outcome = BootOutcome.ROLLED_BACK.value
        self.event("rolled_back")
        return BootReport(
            BootOutcome.ROLLED_BACK,
            fallback,
            header.image_version,
            reason,
            metadata_recovered=recovered,
            dirty_erased=dirty,
        )

    # ── 시험 부팅 뒤 건강 검사·커밋·워치독 ──
    def run_health(self, rng: Any | None = None, *, ok: bool = True) -> bool:
        self.health_checks += 1
        self.advance(HEALTH_MS, rng)
        if not ok:
            self.event("health_check_failed")
        return ok

    def watchdog_reset(self, rng: Any | None = None) -> None:
        """부팅 커밋 전 워치독 만료 → 리셋."""
        self.watchdogs += 1
        self.advance(WATCHDOG_MS, rng)
        self.advance(REBOOT_MS, rng)
        self.reboots += 1
        self.running_slot = None
        self.event("watchdog_reset")

    def commit_boot(self, rng: Any | None = None) -> CommitReport:
        """부팅 커밋 — 활성 슬롯 전환·안티롤백 진행을 쓰고 재읽기로 확인한다."""
        meta = self.meta
        if meta is None or meta.pending_slot is None:
            return CommitReport(False, "no_pending")
        pending = meta.pending_slot
        raw = bytes(self.flash[pending])
        header = parse_header(raw)
        if header is None:
            return CommitReport(False, "no_header")
        slots = dict(meta.slots)
        slots[pending] = SlotMeta(
            state=SlotState.VALID,
            image_version=header.image_version,
            security_version=header.security_version,
            payload_sha256=header.payload_sha256.hex(),
            image_len=len(raw),
        )
        new_meta = replace(
            meta,
            active_slot=pending,
            pending_slot=None,
            trial_boots=0,
            anti_rollback_version=max(
                meta.anti_rollback_version, header.security_version
            ),
            slots=slots,
        )
        persisted = self._persist(new_meta, rng)
        self.advance(META_READBACK_MS, rng)
        load = self.store.load()
        if load.recovered:
            self.event("metadata_crc_fallback")
        readback = load.meta
        committed = (
            readback is not None
            and readback.seq == persisted.seq
            and readback.active_slot == pending
            and readback.pending_slot is None
        )
        if not committed:
            self.event("commit_not_persisted")
            if readback is not None:
                self.meta = readback
            return CommitReport(
                False, "commit_not_persisted", pending, load.recovered
            )
        self.meta = readback
        self.running_slot = pending
        self.running_version = header.image_version
        self.last_outcome = BootOutcome.COMMITTED.value
        self.event("committed")
        return CommitReport(True, "committed", pending, load.recovered)

    def power_cycle(
        self,
        rng: Any | None = None,
        *,
        health: Sequence[bool] | bool = True,
        max_steps: int = 10,
    ) -> CycleReport:
        """전원 투입부터 안정 상태까지 — 시험 부팅·건강 검사·커밋·롤백을 반복."""
        if isinstance(health, bool):
            plan: list[bool] = [health] * max_steps
        else:
            plan = [bool(h) for h in health]
        boots_start = self.boots
        reboots_start = self.reboots
        trials = 0
        commit_tries = 0
        recovered = False
        dirty: list[str] = []
        outcome = BootOutcome.SAFE_RECOVERY
        reason = "max_steps"
        slot: str | None = None
        version = 0
        for _ in range(max_steps):
            report = self.boot_once(rng)
            recovered = recovered or report.metadata_recovered
            if report.dirty_erased is not None:
                dirty.append(report.dirty_erased)
            if report.outcome is BootOutcome.TRIAL_BOOT:
                trials += 1
                ok = plan[trials - 1] if trials - 1 < len(plan) else True
                self.run_health(rng, ok=ok)
                if not ok:
                    self.watchdog_reset(rng)
                    continue
                commit_tries += 1
                commit = self.commit_boot(rng)
                if commit.committed:
                    outcome = BootOutcome.COMMITTED
                    reason = "committed"
                    slot = commit.slot
                    version = self.running_version
                    break
                # 커밋 쓰기가 반영되지 않았다 — 재부팅 뒤 다시 시험하고
                # 시험 한도를 넘기면 롤백된다.
                self.reboot(rng)
                continue
            outcome = report.outcome
            reason = report.reason
            slot = report.slot
            version = report.image_version
            break
        return CycleReport(
            outcome=outcome,
            slot=slot,
            image_version=version,
            reason=reason,
            boots=self.boots - boots_start,
            reboots=self.reboots - reboots_start,
            trial_count=trials,
            commit_attempts=commit_tries,
            metadata_recovered=recovered,
            dirty_erased=tuple(dirty),
        )

    # ── OTA 스테이징 ──
    def ota_stage(
        self,
        raw: bytes,
        rng: Any | None = None,
        *,
        stop_after_chunks: int | None = None,
    ) -> StageReport:
        """OTA 업데이트 — 검증 → 비활성 슬롯 지우기·쓰기 → 재읽기 검증 → pending."""
        meta = self.meta
        if meta is None:
            self.meta = self.store.load().meta
            meta = self.meta
        if meta is None:
            return StageReport(False, "no_metadata")
        self.advance(VERIFY_MS, rng)
        result = verify_image(
            raw,
            device_hw_id=self.hw_id,
            anti_rollback_version=meta.anti_rollback_version,
        )
        if not result.ok:
            self.event(result.reason)
            return StageReport(False, result.reason, rejected=True)
        header = result.header
        if header is None:
            return StageReport(False, "format_error", rejected=True)
        target = other_slot(meta.active_slot)
        self.flash[target] = bytearray()
        self.advance(ERASE_MS, rng)
        chunks = [raw[i : i + CHUNK_SIZE] for i in range(0, len(raw), CHUNK_SIZE)]
        limit = len(chunks) if stop_after_chunks is None else stop_after_chunks
        for chunk in chunks[:limit]:
            self.flash[target].extend(chunk)
            self.advance(CHUNK_WRITE_MS, rng)
        if stop_after_chunks is not None:
            self.event("power_loss_staging")
            return StageReport(
                False,
                "power_loss_staging",
                target=target,
                power_loss=True,
                image_version=header.image_version,
                security_version=header.security_version,
            )
        self.advance(VERIFY_MS, rng)
        readback = verify_image(
            bytes(self.flash[target]),
            device_hw_id=self.hw_id,
            anti_rollback_version=meta.anti_rollback_version,
        )
        if not readback.ok:
            self.event(readback.reason)
            return StageReport(
                False, f"readback_{readback.reason}", target=target, rejected=True
            )
        slots = dict(meta.slots)
        slots[target] = SlotMeta(
            state=SlotState.PENDING,
            image_version=header.image_version,
            security_version=header.security_version,
            payload_sha256=header.payload_sha256.hex(),
            image_len=len(raw),
        )
        updated = replace(meta, pending_slot=target, trial_boots=0, slots=slots)
        self._persist(updated, rng)
        self.event("staged")
        return StageReport(
            True,
            "staged",
            target=target,
            image_version=header.image_version,
            security_version=header.security_version,
        )


# ── 통계·난수 도우미 ─────────────────────────────────────────────────────────
_MASK64 = (1 << 64) - 1


class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    def __init__(self, seed: int) -> None:
        self.state = seed & _MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & _MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
        return z ^ (z >> 31)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))

    def randint(self, low: int, high: int) -> int:
        """폐구간 [low, high] 정수."""
        span = high - low + 1
        return low + int(self.next_u64() % span)

    def randbytes(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            out.extend(self.next_u64().to_bytes(8, "big"))
        return bytes(out[:n])


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("빈 목록의 중앙값은 없다")
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def wilson_upper_pct(k: int, n: int, z: float = 1.96) -> float:
    """Wilson 95 % 구간의 상한(백분율) — 0/n 에서도 상한을 준다."""
    if n <= 0:
        return 100.0
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return min(1.0, center + half) * 100.0


def percentile(values: Sequence[float], q: float) -> float:
    """선형 보간 분위수(0 ≤ q ≤ 1)."""
    if not values:
        raise ValueError("빈 목록의 분위수는 없다")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac
