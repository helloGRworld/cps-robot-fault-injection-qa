"""차량 SW QA #25 — DEM 이벤트 메모리 우선순위 · 포화 퇴출 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·ECU·AUTOSAR DEM 스택이 아니며
실차 진단과 무관하다. AUTOSAR DEM 스타일의 이벤트 메모리(정원 12칸) ·
이벤트 우선순위(숫자가 작을수록 높음) · 발생 횟수 · 에이징 카운터 ·
확인(Confirmed)/보류(Pending) 보호 · 우선순위·발생 횟수 퇴출 규칙을 단순화한
합성 규칙으로 만든 가상 메모리 2대(기준·결함)를 락스텝 대조한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 25
TITLE = "차량 SW QA #25: DEM 이벤트 메모리 우선순위·포화 퇴출 결함 주입"
EXPERIMENT = "vehicle_sw/dem_priority"
BASE_SEED = 20261248
DEFAULT_TRIALS = 200

# ── 합성 DEM 규칙 상수 ───────────────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

MEMORY_CAPACITY = 12
AGING_LIMIT = 4
CONFIRM_MIN_CYCLES = 2

# 우선순위 — AUTOSAR DemEventPriority 처럼 숫자가 작을수록 높은 우선순위다.
PRIO_CRITICAL = 1
PRIO_HIGH = 5
PRIO_MEDIUM = 20
PRIO_LOW = 50

PRIORITY_SCALE: tuple[tuple[str, int], ...] = (
    ("CRITICAL", PRIO_CRITICAL),
    ("HIGH", PRIO_HIGH),
    ("MEDIUM", PRIO_MEDIUM),
    ("LOW", PRIO_LOW),
)

EVENT_COUNT = 48
CRITICAL_EVENTS: tuple[int, ...] = tuple(range(0, 6))
HIGH_EVENTS: tuple[int, ...] = tuple(range(6, 16))
MEDIUM_EVENTS: tuple[int, ...] = tuple(range(16, 28))
LOW_EVENTS: tuple[int, ...] = tuple(range(28, 48))
DTC_BASE = 0xC100

# DTC 상태 바이트 비트(ISO 14229-1 스타일 단순화)
ST_TF = 0x01  # testFailed
ST_TFTOC = 0x02  # testFailedThisOperationCycle
ST_PDTC = 0x04  # pendingDTC
ST_CDTC = 0x08  # confirmedDTC
ST_TFSLC = 0x20  # testFailedSinceLastClear

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_FAIL = "FAIL"
OP_OK = "OK"
OP_CYCLE = "CYCLE"
OP_AGE = "AGE"
OP_CLEAR = "CLEAR"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_FAIL,
    OP_OK,
    OP_CYCLE,
    OP_AGE,
    OP_CLEAR,
    OP_IDLE,
)

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "PRIO",
    "PROTECT",
    "TIE",
    "DUP",
    "COUNT",
    "AGING",
    "CLEAR",
    "STATUS",
    "CAP",
)

LIMITATION_KEY = "displacement_wear_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "no_displacement_on_full",
    "displace_higher_priority",
    "displace_when_lower_priority",
    "displace_confirmed_allowed",
    "displace_pending_allowed",
    "tie_ignores_occurrence",
    "duplicate_entry_created",
    "occurrence_not_incremented",
    "aging_ages_pending",
    "confirmed_never_ages",
    "clear_keeps_confirmed",
    "pending_not_set",
    "confirmed_too_early",
    "capacity_over_accepts",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "no_displacement_on_full": "PRIO",
    "displace_higher_priority": "PRIO",
    "displace_when_lower_priority": "PRIO",
    "displace_confirmed_allowed": "PROTECT",
    "displace_pending_allowed": "PROTECT",
    "tie_ignores_occurrence": "TIE",
    "duplicate_entry_created": "DUP",
    "occurrence_not_incremented": "COUNT",
    "aging_ages_pending": "AGING",
    "confirmed_never_ages": "AGING",
    "clear_keeps_confirmed": "CLEAR",
    "pending_not_set": "STATUS",
    "confirmed_too_early": "STATUS",
    "capacity_over_accepts": "CAP",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()


def event_priority(event_id: int) -> int:
    """이벤트 ID → 우선순위(숫자가 작을수록 높다)."""
    if event_id < 0 or event_id >= EVENT_COUNT:
        raise ValueError(f"unknown event id {event_id}")
    if event_id < 6:
        return PRIO_CRITICAL
    if event_id < 16:
        return PRIO_HIGH
    if event_id < 28:
        return PRIO_MEDIUM
    return PRIO_LOW


def event_dtc(event_id: int) -> int:
    """이벤트 ID → 합성 3바이트 DTC 번호."""
    if event_id < 0 or event_id >= EVENT_COUNT:
        raise ValueError(f"unknown event id {event_id}")
    return DTC_BASE * 0x100 + event_id


def dtc_hex(event_id: int) -> str:
    """합성 DTC 를 'C1 00 1C' 형태로 표기한다."""
    code = event_dtc(event_id)
    return f"{code >> 16 & 0xFF:02X} {code >> 8 & 0xFF:02X} {code & 0xFF:02X}"


# ── 결정론 PRNG · 시드 파생 · Wilson 구간 ────────────────────────────────────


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


def pool_offset(seed: int, pool_len: int) -> int:
    """시드가 정하는 풀 회전 오프셋."""
    return SplitMix64(seed ^ 0x50_0F_F1_CE_5E_ED).next_u64() % pool_len


def pick_pool_event(seed: int, pool: tuple[int, ...], index: int) -> int:
    """풀에서 index 번째 이벤트를 고른다 — 시드가 회전 오프셋을 정한다."""
    return pool[(pool_offset(seed, len(pool)) + index) % len(pool)]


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


# ── 이벤트 메모리 항목 ───────────────────────────────────────────────────────


@dataclass
class DemEntry:
    """이벤트 메모리 1칸 — 저장 순번(store_seq)이 가장 먼저 저장된 순서를 센다."""

    event_id: int
    priority: int
    occurrence: int
    aging: int
    status: int
    store_seq: int
    failed_cycles: int = 0
    failed_this_cycle: bool = False


def entry_label(entry: DemEntry) -> str:
    """관측용 한 줄 표기 — '28:27:1:4' (이벤트:상태:발생:에이징)."""
    return (
        f"{entry.event_id}:{entry.status:02X}:"
        f"{entry.occurrence}:{entry.aging}"
    )


def format_view(view: tuple[tuple[int, int, int, int], ...]) -> str:
    """관측 뷰 → 문자열(빈 메모리는 '(empty)')."""
    if not view:
        return "(empty)"
    return " ".join(
        f"{eid}:{status:02X}:{occ}:{aging}"
        for eid, status, occ, aging in view
    )


# ── 가상 DEM 이벤트 메모리 ───────────────────────────────────────────────────


class DemMemory:
    """합성 DEM 이벤트 메모리 — 정원 12칸 · 우선순위 퇴출 · 보호 · 에이징."""

    def __init__(self) -> None:
        self.entries: list[DemEntry] = []
        self.next_seq = 0
        self.op_cycle = 0
        self.aging_cycles = 0
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.stores = 0
        self.displacements = 0
        self.rejections = 0
        self.aged_out = 0
        self.clears = 0
        self.duplicates = 0
        self.updates = 0
        self.wear_samples = 0

    # 관측 ---------------------------------------------------------------

    def view(self) -> tuple[tuple[int, int, int, int], ...]:
        """감독관이 대조하는 관측 상태 — 이벤트 ID 순 정렬."""
        return tuple(
            sorted(
                (e.event_id, e.status, e.occurrence, e.aging)
                for e in self.entries
            )
        )

    def state_key(self) -> str:
        return format_view(self.view())

    def find(self, event_id: int) -> DemEntry | None:
        for e in self.entries:
            if e.event_id == event_id:
                return e
        return None

    def occupied(self) -> int:
        return len(self.entries)

    # 조작 ---------------------------------------------------------------

    def apply(self, kind: str, event_id: int = 0) -> str:
        if kind == OP_FAIL:
            return self.report_failed(event_id)
        if kind == OP_OK:
            return self.report_passed(event_id)
        if kind == OP_CYCLE:
            self.start_operation_cycle()
            return "cycle"
        if kind == OP_AGE:
            return self.aging_cycle()
        if kind == OP_CLEAR:
            return self.clear_dtc()
        if kind == OP_IDLE:
            return "idle"
        raise ValueError(f"unknown op kind {kind}")

    def _protected(self, entry: DemEntry) -> bool:
        """확인·보류 보호 — 기본 규칙은 둘 다 퇴출 불가다."""
        faults = self.faults
        if entry.status & ST_CDTC and "displace_confirmed_allowed" not in faults:
            return True
        if entry.status & ST_PDTC and "displace_pending_allowed" not in faults:
            return True
        return False

    def _select_victim(self, new_priority: int) -> DemEntry | None:
        """포화 시 퇴출 후보 선택 — 우선순위 최하 · 발생 횟수 최소 · 먼저 저장."""
        faults = self.faults
        if "no_displacement_on_full" in faults:
            return None
        candidates = [e for e in self.entries if not self._protected(e)]
        if not candidates:
            return None
        weakest_priority = max(e.priority for e in candidates)
        if (
            "displace_when_lower_priority" not in faults
            and new_priority > weakest_priority
        ):
            return None
        if "displace_higher_priority" in faults:
            return min(candidates, key=lambda e: (e.priority, e.store_seq))
        if "tie_ignores_occurrence" in faults:
            return max(candidates, key=lambda e: (e.priority, -e.store_seq))
        return max(
            candidates,
            key=lambda e: (e.priority, -e.occurrence, -e.store_seq),
        )

    def _new_status(self) -> int:
        status = ST_TF | ST_TFTOC | ST_TFSLC
        if "pending_not_set" not in self.faults:
            status |= ST_PDTC
        if "confirmed_too_early" in self.faults:
            status |= ST_CDTC
        return status

    def _note_wear(self) -> None:
        if LIMITATION_KEY in self.faults:
            self.wear_samples += 1

    def _append_entry(self, event_id: int) -> DemEntry:
        entry = DemEntry(
            event_id=event_id,
            priority=event_priority(event_id),
            occurrence=1,
            aging=AGING_LIMIT,
            status=self._new_status(),
            store_seq=self.next_seq,
            failed_cycles=1,
            failed_this_cycle=True,
        )
        self.next_seq += 1
        self.entries.append(entry)
        self.stores += 1
        self._note_wear()
        return entry

    def report_failed(self, event_id: int) -> str:
        """모니터의 FAILED 보고 — 신규 저장 · 갱신 · 포화 퇴출을 처리한다."""
        faults = self.faults
        priority = event_priority(event_id)
        entry = self.find(event_id)
        if entry is None:
            full = len(self.entries) >= MEMORY_CAPACITY
            if full and "capacity_over_accepts" not in faults:
                victim = self._select_victim(priority)
                if victim is None:
                    self.rejections += 1
                    return "rejected"
                self.entries.remove(victim)
                self.displacements += 1
                self._note_wear()
                self._append_entry(event_id)
                return "replaced"
            self._append_entry(event_id)
            return "stored"
        if "duplicate_entry_created" in faults and (
            len(self.entries) < MEMORY_CAPACITY
        ):
            self._append_entry(event_id)
            self.duplicates += 1
            return "duplicated"
        if "occurrence_not_incremented" not in faults:
            entry.occurrence += 1
        entry.status |= ST_TF | ST_TFTOC | ST_TFSLC
        if "pending_not_set" not in faults:
            entry.status |= ST_PDTC
        if not entry.failed_this_cycle:
            entry.failed_cycles += 1
            entry.failed_this_cycle = True
        threshold = (
            1 if "confirmed_too_early" in faults else CONFIRM_MIN_CYCLES
        )
        if entry.failed_cycles >= threshold:
            entry.status |= ST_CDTC
        self.updates += 1
        return "updated"

    def report_passed(self, event_id: int) -> str:
        """모니터의 PASSED 보고 — testFailed 비트만 지운다."""
        entry = self.find(event_id)
        if entry is None:
            return "ignored"
        entry.status &= ~ST_TF
        return "passed"

    def start_operation_cycle(self) -> None:
        """새 운영 사이클 시작 — TFTOC 를 지우고 깨끗한 사이클이면 보류 해제."""
        self.op_cycle += 1
        for entry in self.entries:
            if (entry.status & ST_TFTOC) == 0:
                entry.status &= ~ST_PDTC
            entry.status &= ~ST_TFTOC
            entry.failed_this_cycle = False

    def aging_cycle(self) -> str:
        """에이징 사이클 — 실패 아님·보류 아님 항목만 카운터를 1 줄인다."""
        self.aging_cycles += 1
        removed = 0
        for entry in list(self.entries):
            can_age = (entry.status & ST_TF) == 0
            if (
                entry.status & ST_PDTC
                and "aging_ages_pending" not in self.faults
            ):
                can_age = False
            if (
                entry.status & ST_CDTC
                and "confirmed_never_ages" in self.faults
            ):
                can_age = False
            if not can_age:
                continue
            entry.aging -= 1
            if entry.aging <= 0:
                self.entries.remove(entry)
                self.aged_out += 1
                removed += 1
        return f"aged:{removed}" if removed else "aged"

    def clear_dtc(self) -> str:
        """ClearAllDTCInformation — 이벤트 메모리 전체를 비운다."""
        self.clears += 1
        if "clear_keeps_confirmed" in self.faults:
            kept = [e for e in self.entries if e.status & ST_CDTC]
            self.entries = kept
            return f"cleared_kept:{len(kept)}"
        self.entries = []
        return "cleared"


# ── 감독관 ───────────────────────────────────────────────────────────────────


def classify_mismatch(ctx: str, ref_key: str, flt_key: str) -> str:
    """기준·결함 관측이 갈린 문맥의 사유를 정한다."""
    if ctx in FAULT_DOMAINS:
        return ctx
    if ctx == LIMITATION_KEY:
        return LIMITATION_KEY
    if ref_key != flt_key:
        return UNCLASSIFIED_REASON
    return UNCLASSIFIED_REASON


class ControlMonitor:
    """기준·결함 메모리 락스텝 대조 감독관 — 래치 · 사유 · 복구."""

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
    ) -> list[str]:
        self.checkpoints += 1
        if ref_view == flt_view:
            self.active_reason = None
            if self.latched:
                self.latched.clear()
                self.latched_cleared_t = t_ms
            return []
        if self.active_reason is None:
            self.active_reason = classify_mismatch(
                ctx, repr(ref_view), repr(flt_view)
            )
        self._flag(t_ms, self.active_reason)
        return [self.active_reason]
