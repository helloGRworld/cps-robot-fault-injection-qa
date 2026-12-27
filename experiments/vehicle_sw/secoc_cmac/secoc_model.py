"""차량 SW QA #23 — SecOC 스타일 인증 PDU · 신선도 값 · 키 수명 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·ECU·HSM·상용 AUTOSAR
SecOC 스택이 아니며, 실제 암호키·실차 인증과 무관하다. 표준 라이브러리의
HMAC-SHA256 을 절단해 합성 MAC 을 만들고, 신선도 값(FV)은
TripCounter(2B) + ResetCounter(1B) + MessageCounter(2B) 로 조립한다.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 23
TITLE = (
    "차량 SW QA #23: SecOC CMAC 신선도 값·키 수명·재전송 공격 결함 주입"
)
EXPERIMENT = "vehicle_sw/secoc_cmac"
BASE_SEED = 20261246
DEFAULT_TRIALS = 200

# ── 합성 프로토콜 상수 ───────────────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 80
ANOMALY_LATCH_MS = 300

MAC_BITS = 24
MAC_LEN = MAC_BITS // 8
FRESHNESS_WINDOW = 4
RESYNC_WINDOW = 12
VERIFY_FAIL_THRESHOLD = 3
VERIFY_LOCKOUT_MS = 480
MAX_BUILD_ATTEMPTS = 4
KEY_GRACE_MS = 400

TRIP_MAX = 0xFFFF
RESET_MAX = 0xFF
MESSAGE_MAX = 0xFFFF
AUTH_CAN_ID = 0x180
FV_SYNC_CAN_ID = 0x7F0
PAYLOAD_LEN = 8
SYNC_PAYLOAD = bytes(PAYLOAD_LEN)

DOMAIN_AUTH = "AUTH_PDU"
DOMAIN_FV_SYNC = "FV_SYNC"
DOMAIN_GENERIC = "GENERIC"
MAC_VERSION = "v1"
MAC_TAG_PREFIX = "SECOC23"

KEY_EPOCHS: tuple[int, ...] = (0, 1, 2)
KEY_IDS: dict[int, int] = {0: 0x10, 1: 0x11, 2: 0x12}
# 합성 키 파생의 루트 라벨 — 실제 비밀값이 아닌 공개 교육용 상수다.
SYNTHETIC_KDF_ROOT = b"SECOC23-EDUCATIONAL-SYNTHETIC-KDF-ROOT-NOT-REAL"
KEY_DERIVE_DOMAIN = "SECOC23|KEY|v1"

# ── 상태 코드 ────────────────────────────────────────────────────────────────

STATUS_ACCEPTED = "ACCEPTED"
STATUS_REJECT_MAC_INVALID = "REJECT_MAC_INVALID"
STATUS_REJECT_LENGTH_MISMATCH = "REJECT_LENGTH_MISMATCH"
STATUS_REJECT_REPLAY_DUPLICATE = "REJECT_REPLAY_DUPLICATE"
STATUS_REJECT_REPLAY_OLD = "REJECT_REPLAY_OLD"
STATUS_REJECT_FV_GAP = "REJECT_FV_GAP"
STATUS_REJECT_KEY_EXPIRED = "REJECT_KEY_EXPIRED"
STATUS_REJECT_KEY_UNKNOWN = "REJECT_KEY_UNKNOWN"
STATUS_REJECT_LOCKOUT = "REJECT_LOCKOUT"
STATUS_RESYNC_ACCEPTED = "RESYNC_ACCEPTED"
STATUS_RESYNC_REJECTED_MAC = "RESYNC_REJECTED_MAC"
STATUS_RESYNC_REJECTED_LENGTH = "RESYNC_REJECTED_LENGTH"
STATUS_RESYNC_REJECTED_KEY = "RESYNC_REJECTED_KEY"
STATUS_RESYNC_REJECTED_OUT_OF_WINDOW = "RESYNC_REJECTED_OUT_OF_WINDOW"
STATUS_RESYNC_REJECTED_ROLLBACK = "RESYNC_REJECTED_ROLLBACK"
STATUS_BUILT = "BUILT"
STATUS_BUILD_BUDGET_EXHAUSTED = "BUILD_BUDGET_EXHAUSTED"

STATUS_ORDER: tuple[str, ...] = (
    STATUS_ACCEPTED,
    STATUS_REJECT_MAC_INVALID,
    STATUS_REJECT_LENGTH_MISMATCH,
    STATUS_REJECT_REPLAY_DUPLICATE,
    STATUS_REJECT_REPLAY_OLD,
    STATUS_REJECT_FV_GAP,
    STATUS_REJECT_KEY_EXPIRED,
    STATUS_REJECT_KEY_UNKNOWN,
    STATUS_REJECT_LOCKOUT,
    STATUS_RESYNC_ACCEPTED,
    STATUS_RESYNC_REJECTED_MAC,
    STATUS_RESYNC_REJECTED_LENGTH,
    STATUS_RESYNC_REJECTED_KEY,
    STATUS_RESYNC_REJECTED_OUT_OF_WINDOW,
    STATUS_RESYNC_REJECTED_ROLLBACK,
    STATUS_BUILT,
    STATUS_BUILD_BUDGET_EXHAUSTED,
)

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "FV",
    "MAC",
    "KEY",
    "REPLAY",
    "RESYNC",
    "AUTH",
    "LENGTH",
    "CONFIG",
)

LIMITATION_KEY = "key_material_leak_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "replay_old_frame_accepted",
    "out_of_order_lower_counter_accepted",
    "resync_beyond_window_accepted",
    "resync_rolls_counter_backward",
    "key_expired_frame_accepted",
    "key_rotation_not_applied",
    "key_epoch_rollback_accepted",
    "mac_excludes_freshness",
    "tampered_payload_accepted",
    "mac_prefix_only_compare",
    "mac_length_mismatch_accepted",
    "verify_fail_threshold_ignored",
    "build_attempt_budget_ignored",
    "domain_separation_omitted",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "replay_old_frame_accepted": "REPLAY",
    "out_of_order_lower_counter_accepted": "REPLAY",
    "resync_beyond_window_accepted": "RESYNC",
    "resync_rolls_counter_backward": "RESYNC",
    "key_expired_frame_accepted": "KEY",
    "key_rotation_not_applied": "KEY",
    "key_epoch_rollback_accepted": "KEY",
    "mac_excludes_freshness": "FV",
    "tampered_payload_accepted": "MAC",
    "mac_prefix_only_compare": "MAC",
    "mac_length_mismatch_accepted": "LENGTH",
    "verify_fail_threshold_ignored": "AUTH",
    "build_attempt_budget_ignored": "CONFIG",
    "domain_separation_omitted": "AUTH",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

# ── 결정론 PRNG · Wilson 구간 ────────────────────────────────────────────────


class SplitMix64:
    """결정론 64비트 PRNG(플랫폼 독립)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def randrange(self, a: int, b: int | None = None) -> int:
        if b is None:
            return self.next_u64() % a
        return a + self.next_u64() % (b - a)


def seed_for(trial_seed: int, salt: int = 0) -> int:
    """시행 시드에서 파생한 결정론 스트림 시드."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64()


def payload_for(seed: int, counter: int) -> bytes:
    """시드와 프레임 번호로 만드는 합성 8바이트 페이로드."""
    value = SplitMix64(seed ^ ((counter + 1) * 0x9E3779B97F4A7C15))
    raw = value.next_u64()
    return raw.to_bytes(8, "big")


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denom
    )
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def wilson_upper_pct(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


# ── 신선도 값 · 프레임 ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class FreshnessValue:
    """TripCounter(16b) + ResetCounter(8b) + MessageCounter(16b) = 5바이트."""

    trip: int
    reset: int
    message: int

    def to_bytes(self) -> bytes:
        return (
            (self.trip & TRIP_MAX).to_bytes(2, "big")
            + (self.reset & RESET_MAX).to_bytes(1, "big")
            + (self.message & MESSAGE_MAX).to_bytes(2, "big")
        )

    def session(self) -> tuple[int, int]:
        return (self.trip, self.reset)

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.trip, self.reset, self.message)

    def to_hex(self) -> str:
        return self.to_bytes().hex().upper()


@dataclass(frozen=True)
class AuthFrame:
    """인증 PDU — CAN ID · 키 epoch · FV · 페이로드 · 절단 MAC."""

    can_id: int
    epoch: int
    fv: FreshnessValue
    payload: bytes
    mac: bytes

    def header_hex(self) -> str:
        return (
            f"{self.can_id:03X} e{self.epoch} "
            f"{self.fv.to_hex()} {self.payload.hex().upper()} "
            f"{self.mac.hex().upper()}"
        )


@dataclass(frozen=True)
class SyncFrame:
    """FV 동기화 프레임 — 제안 FV 와 FV_SYNC 도메인 MAC."""

    epoch: int
    proposed: FreshnessValue
    mac: bytes

    def header_hex(self) -> str:
        return (
            f"7F0 e{self.epoch} {self.proposed.to_hex()} "
            f"{self.mac.hex().upper()}"
        )


# ── 합성 키 파생 · MAC ───────────────────────────────────────────────────────


def derive_epoch_key(epoch: int) -> bytes:
    """합성 epoch 키 파생 — 실제 비밀키가 아닌 공개 라벨 기반 HMAC."""
    message = f"{KEY_DERIVE_DOMAIN}|epoch={epoch}".encode()
    return hmac.new(SYNTHETIC_KDF_ROOT, message, hashlib.sha256).digest()


SYNTHETIC_KEYRING: dict[int, bytes] = {
    epoch: derive_epoch_key(epoch) for epoch in KEY_EPOCHS
}


def mac_input(
    domain: str,
    can_id: int,
    epoch: int,
    fv: FreshnessValue,
    payload: bytes,
) -> bytes:
    """도메인 분리 태그 + 헤더 + FV + 길이 + 페이로드."""
    tag = f"{MAC_TAG_PREFIX}|{domain}|{MAC_VERSION}|".encode("ascii")
    return (
        tag
        + (can_id & 0xFFFF).to_bytes(2, "big")
        + bytes((epoch & 0xFF,))
        + fv.to_bytes()
        + bytes((len(payload) & 0xFF,))
        + payload
    )


def mac_input_without_fv(
    domain: str,
    can_id: int,
    epoch: int,
    payload: bytes,
) -> bytes:
    """FV 를 MAC 입력에서 뺀 결함 비교용 입력."""
    tag = f"{MAC_TAG_PREFIX}|{domain}|{MAC_VERSION}|".encode("ascii")
    return (
        tag
        + (can_id & 0xFFFF).to_bytes(2, "big")
        + bytes((epoch & 0xFF,))
        + bytes((len(payload) & 0xFF,))
        + payload
    )


def compute_mac(
    key: bytes,
    domain: str,
    can_id: int,
    epoch: int,
    fv: FreshnessValue,
    payload: bytes,
) -> bytes:
    """HMAC-SHA256 앞 MAC_LEN(3)바이트를 잘라 합성 절단 MAC 을 만든다."""
    data = mac_input(domain, can_id, epoch, fv, payload)
    digest = hmac.new(key, data, hashlib.sha256).digest()
    return digest[:MAC_LEN]


def compute_mac_without_fv(
    key: bytes,
    domain: str,
    can_id: int,
    epoch: int,
    payload: bytes,
) -> bytes:
    data = mac_input_without_fv(domain, can_id, epoch, payload)
    digest = hmac.new(key, data, hashlib.sha256).digest()
    return digest[:MAC_LEN]


def auth_mac(
    epoch: int,
    fv: FreshnessValue,
    payload: bytes,
    *,
    domain: str = DOMAIN_AUTH,
    can_id: int = AUTH_CAN_ID,
) -> bytes:
    key = SYNTHETIC_KEYRING[epoch]
    return compute_mac(key, domain, can_id, epoch, fv, payload)


def auth_mac_without_fv(
    epoch: int,
    payload: bytes,
    *,
    domain: str = DOMAIN_AUTH,
    can_id: int = AUTH_CAN_ID,
) -> bytes:
    key = SYNTHETIC_KEYRING[epoch]
    return compute_mac_without_fv(key, domain, can_id, epoch, payload)


def sync_mac(epoch: int, proposed: FreshnessValue) -> bytes:
    key = SYNTHETIC_KEYRING[epoch]
    return compute_mac(
        key,
        DOMAIN_FV_SYNC,
        FV_SYNC_CAN_ID,
        epoch,
        proposed,
        SYNC_PAYLOAD,
    )


def build_auth_frame(
    epoch: int,
    fv: FreshnessValue,
    payload: bytes,
    **overrides: Any,
) -> AuthFrame:
    """정상 AUTH_PDU MAC 으로 인증 PDU 를 만든다."""
    domain = str(overrides.get("domain", DOMAIN_AUTH))
    mac = auth_mac(epoch, fv, payload, domain=domain)
    return AuthFrame(AUTH_CAN_ID, epoch, fv, payload, mac)


def build_sync_frame(epoch: int, proposed: FreshnessValue) -> SyncFrame:
    return SyncFrame(epoch, proposed, sync_mac(epoch, proposed))


def build_result(
    forced_failures: int, *, ignore_budget: bool = False
) -> tuple[str, int]:
    """빌드 시도 예산(4회) 판정 — (상태, 소모한 시도 횟수)."""
    limit = MAX_BUILD_ATTEMPTS
    if ignore_budget:
        limit = max(MAX_BUILD_ATTEMPTS + 1, forced_failures + 1)
    attempts = 0
    while attempts < limit:
        attempts += 1
        if attempts > forced_failures:
            return STATUS_BUILT, attempts
    return STATUS_BUILD_BUDGET_EXHAUSTED, MAX_BUILD_ATTEMPTS


# ── 가상 수신 ECU ────────────────────────────────────────────────────────────


class ReceiverState:
    """SecOC 스타일 수신 검증기 — 키 epoch · FV 추적 · 잠금 · 합성 결함."""

    def __init__(self) -> None:
        self.keyring: dict[int, bytes] = dict(SYNTHETIC_KEYRING)
        self.active_epoch = 0
        self.grace_epoch: int | None = None
        self.grace_until_ms = 0
        self.last_trip = 0
        self.last_reset = 0
        self.last_msg = 0
        self.verify_fail_count = 0
        self.lockout_until_ms = 0
        self.leak_copies = 0
        self.faults: frozenset[str] = EMPTY_FAULTS

    def copy_from(self, other: ReceiverState) -> None:
        """기준 수신기 상태를 결함 수신기에 복사한다(리셋·재키잉 복구)."""
        self.active_epoch = other.active_epoch
        self.grace_epoch = other.grace_epoch
        self.grace_until_ms = other.grace_until_ms
        self.last_trip = other.last_trip
        self.last_reset = other.last_reset
        self.last_msg = other.last_msg
        self.verify_fail_count = other.verify_fail_count
        self.lockout_until_ms = other.lockout_until_ms
        self.leak_copies = other.leak_copies

    def view(self) -> tuple[Any, ...]:
        """감독관이 대조하는 관측 상태."""
        return (
            self.active_epoch,
            self.grace_epoch,
            self.grace_until_ms,
            self.last_trip,
            self.last_reset,
            self.last_msg,
            self.lockout_until_ms,
        )

    def state_key(self) -> str:
        return repr(self.view())

    def rotate(self, new_epoch: int, t_ms: int) -> bool:
        if "key_rotation_not_applied" in self.faults:
            return False
        previous = self.active_epoch
        self.active_epoch = new_epoch
        self.grace_epoch = previous
        self.grace_until_ms = t_ms + KEY_GRACE_MS
        return True

    def reload_keys(self, ref: ReceiverState) -> None:
        self.copy_from(ref)

    def hard_reset_session(self, trip: int, reset: int) -> None:
        self.last_trip = trip
        self.last_reset = reset
        self.last_msg = 0
        self.verify_fail_count = 0
        self.lockout_until_ms = 0

    def _select_key(
        self, frame_epoch: int, t_ms: int
    ) -> tuple[bytes | None, str | None]:
        if frame_epoch == self.active_epoch:
            return self.keyring.get(frame_epoch), None
        if (
            frame_epoch == self.grace_epoch
            and t_ms < self.grace_until_ms
        ):
            return self.keyring.get(frame_epoch), None
        if frame_epoch in self.keyring:
            expired_ok = (
                "key_expired_frame_accepted" in self.faults
                or "key_epoch_rollback_accepted" in self.faults
            )
            if expired_ok:
                return self.keyring[frame_epoch], None
            return None, STATUS_REJECT_KEY_EXPIRED
        return None, STATUS_REJECT_KEY_UNKNOWN

    def _mac_check(
        self,
        key: bytes,
        frame: AuthFrame,
    ) -> tuple[bool, str | None]:
        domain = DOMAIN_AUTH
        if "domain_separation_omitted" in self.faults:
            domain = DOMAIN_GENERIC
        if "mac_excludes_freshness" in self.faults:
            expected = compute_mac_without_fv(
                key, domain, frame.can_id, frame.epoch, frame.payload
            )
        else:
            expected = compute_mac(
                key,
                domain,
                frame.can_id,
                frame.epoch,
                frame.fv,
                frame.payload,
            )
        if len(frame.mac) != MAC_LEN:
            if "mac_length_mismatch_accepted" in self.faults:
                return expected[: len(frame.mac)] == frame.mac, None
            return False, STATUS_REJECT_LENGTH_MISMATCH
        if "mac_prefix_only_compare" in self.faults:
            return expected[:1] == frame.mac[:1], None
        return hmac.compare_digest(expected, frame.mac), None

    def _sync_mac_check(
        self,
        key: bytes,
        frame: SyncFrame,
    ) -> tuple[bool, str | None]:
        if len(frame.mac) != MAC_LEN:
            return False, STATUS_RESYNC_REJECTED_LENGTH
        expected = compute_mac(
            key,
            DOMAIN_FV_SYNC,
            FV_SYNC_CAN_ID,
            frame.epoch,
            frame.proposed,
            SYNC_PAYLOAD,
        )
        return hmac.compare_digest(expected, frame.mac), None

    def _accept_fv(self, fv: FreshnessValue) -> None:
        self.last_trip = fv.trip
        self.last_reset = fv.reset
        self.last_msg = fv.message
        self.verify_fail_count = 0

    def _check_freshness(self, fv: FreshnessValue) -> str:
        incoming_session = fv.session()
        last_session = (self.last_trip, self.last_reset)
        if incoming_session < last_session:
            if "replay_old_frame_accepted" in self.faults:
                self._accept_fv(fv)
                return STATUS_ACCEPTED
            return STATUS_REJECT_REPLAY_OLD
        if incoming_session > last_session:
            if 1 <= fv.message <= FRESHNESS_WINDOW:
                self._accept_fv(fv)
                return STATUS_ACCEPTED
            return STATUS_REJECT_FV_GAP
        delta = fv.message - self.last_msg
        if delta == 0:
            if "replay_old_frame_accepted" in self.faults:
                self._accept_fv(fv)
                return STATUS_ACCEPTED
            return STATUS_REJECT_REPLAY_DUPLICATE
        if delta < 0:
            lower_ok = (
                "out_of_order_lower_counter_accepted" in self.faults
                and -delta <= FRESHNESS_WINDOW
            )
            if lower_ok or "replay_old_frame_accepted" in self.faults:
                self._accept_fv(fv)
                return STATUS_ACCEPTED
            return STATUS_REJECT_REPLAY_OLD
        if delta > FRESHNESS_WINDOW:
            return STATUS_REJECT_FV_GAP
        self._accept_fv(fv)
        return STATUS_ACCEPTED

    def verify(self, frame: AuthFrame, t_ms: int) -> str:
        """인증 PDU 검증 — 잠금 · 키 정책 · 길이 · MAC · 신선도 순."""
        if self.lockout_until_ms and t_ms >= self.lockout_until_ms:
            self.lockout_until_ms = 0
            self.verify_fail_count = 0
        if self.lockout_until_ms and t_ms < self.lockout_until_ms:
            return STATUS_REJECT_LOCKOUT
        key, key_error = self._select_key(frame.epoch, t_ms)
        if key is None:
            return key_error or STATUS_REJECT_KEY_UNKNOWN
        if "key_material_leak_unobservable" in self.faults:
            self.leak_copies += 1
        mac_ok, length_error = self._mac_check(key, frame)
        if length_error is not None:
            return length_error
        if not mac_ok and "tampered_payload_accepted" in self.faults:
            mac_ok = True
        if not mac_ok:
            if "verify_fail_threshold_ignored" not in self.faults:
                self.verify_fail_count += 1
                if self.verify_fail_count >= VERIFY_FAIL_THRESHOLD:
                    self.lockout_until_ms = t_ms + VERIFY_LOCKOUT_MS
                    self.verify_fail_count = 0
            return STATUS_REJECT_MAC_INVALID
        return self._check_freshness(frame.fv)

    def verify_sync(self, frame: SyncFrame, t_ms: int) -> str:
        """FV 동기화 제안 검증 — 키 · MAC · 전진 폭 · 역행 여부."""
        key, _key_error = self._select_key(frame.epoch, t_ms)
        if key is None:
            return STATUS_RESYNC_REJECTED_KEY
        mac_ok, length_error = self._sync_mac_check(key, frame)
        if length_error is not None:
            return length_error
        if not mac_ok:
            return STATUS_RESYNC_REJECTED_MAC
        proposed = frame.proposed
        incoming_session = proposed.session()
        last_session = (self.last_trip, self.last_reset)
        if incoming_session < last_session:
            if "resync_rolls_counter_backward" in self.faults:
                self._accept_fv(proposed)
                return STATUS_RESYNC_ACCEPTED
            return STATUS_RESYNC_REJECTED_ROLLBACK
        if incoming_session > last_session:
            if 1 <= proposed.message <= RESYNC_WINDOW:
                self._accept_fv(proposed)
                return STATUS_RESYNC_ACCEPTED
            beyond_ok = (
                proposed.message > RESYNC_WINDOW
                and "resync_beyond_window_accepted" in self.faults
            )
            if beyond_ok:
                self._accept_fv(proposed)
                return STATUS_RESYNC_ACCEPTED
            return STATUS_RESYNC_REJECTED_OUT_OF_WINDOW
        delta = proposed.message - self.last_msg
        if delta <= 0:
            if "resync_rolls_counter_backward" in self.faults:
                self._accept_fv(proposed)
                return STATUS_RESYNC_ACCEPTED
            return STATUS_RESYNC_REJECTED_ROLLBACK
        if delta > RESYNC_WINDOW:
            if "resync_beyond_window_accepted" in self.faults:
                self._accept_fv(proposed)
                return STATUS_RESYNC_ACCEPTED
            return STATUS_RESYNC_REJECTED_OUT_OF_WINDOW
        self._accept_fv(proposed)
        return STATUS_RESYNC_ACCEPTED


# ── 감독관 ───────────────────────────────────────────────────────────────────


def classify_mismatch(ctx: str, ref_resp: str, flt_resp: str) -> str:
    """기준·결함 응답이 갈린 문맥의 사유를 정한다."""
    if ctx in FAULT_DOMAINS:
        return ctx
    if ctx == LIMITATION_KEY:
        return LIMITATION_KEY
    if ref_resp != flt_resp:
        return UNCLASSIFIED_REASON
    return UNCLASSIFIED_REASON


class ControlMonitor:
    """기준·결함 수신기 락스텝 대조 감독관 — 래치 · 사유 · 복구."""

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        self.checkpoints = 0
        self.active_reason: str | None = None

    def _flag(self, t_ms: int, reason: str) -> None:
        self.fault_counts[reason] = self.fault_counts.get(reason, 0) + 1
        if reason not in self.fault_times:
            self.fault_times[reason] = t_ms
        self.fault_log.append((t_ms, reason))
        self.latched[reason] = t_ms

    def active_domains(self) -> tuple[str, ...]:
        domains = {
            FAULT_DOMAINS[reason]
            for reason in self.fault_counts
            if reason in FAULT_DOMAINS
        }
        return tuple(sorted(domains))

    def checkpoint(
        self,
        t_ms: int,
        ctx: str,
        *,
        ref_view: tuple[Any, ...],
        flt_view: tuple[Any, ...],
        ref_resp: str,
        flt_resp: str,
        converged: bool,
    ) -> list[str]:
        self.checkpoints += 1
        state_equal = ref_view == flt_view
        resp_diff = ref_resp != flt_resp
        if state_equal and not resp_diff:
            if converged:
                self.active_reason = None
                if self.latched:
                    self.latched.clear()
                    self.latched_cleared_t = t_ms
            return []
        if self.active_reason is None:
            self.active_reason = classify_mismatch(
                ctx, ref_resp, flt_resp
            )
        self._flag(t_ms, self.active_reason)
        return [self.active_reason]
