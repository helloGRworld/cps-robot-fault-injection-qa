"""차량 SW QA #10 — 가상 회귀 스위트 플레이키(Flaky) 진단·시드 재현·최소 반례 축소 모델.

표준 라이브러리만으로 가상 회귀 스위트(테스트 24개)의 플레이키 패턴 12종과 의도된
한계 1종을 모델링한다. 각 패턴은 "실패한 실행에서 기록된 이벤트 트레이스" 위의
오라클(oracle_fails)과, 그 오라클로 실패를 재현하는 최소 이벤트 부분집합을 찾는
ddmin(Delta Debugging, Zeller & Hildebrandt) 으로 이뤄진다.

  · `TraceEvent` — 트레이스 한 줄(번호·코드·종류·대상·설명). 노이즈 이벤트(`nominal`)는
    오라클에 영향을 주지 않고, 핵심 이벤트만 실패 조건을 만든다.
  · `oracle_fails(pattern, events)` — 부분집합을 "다시 실행"하는 오라클. 패턴마다 규칙이
    다르다(선행 관계 · 동시 존재 · 단일 이벤트).
  · `ddmin(sequence, test)` — Zeller의 ddmin. 1-최소(1-minimal) 부분집합을 반환한다.
  · `classify_signature(signature)` — ddmin 결과의 잔여 이벤트 서명으로 패턴을 분류한다.
  · `wilson_interval_pct` / `wilson_upper_pct` — 200회 시행 재현율의 Wilson 95 % 구간.

실제 차량·실제 CI 인프라·상용 테스트 프레임워크가 아니며, 확률·임계·트레이스 길이는
모두 합성 값이다.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar

T = TypeVar("T")

# ── 합성 상수 ────────────────────────────────────────────────────────────────
BASE_SEED = 20261234
SUITE_SIZE = 24
MAX_RETRIES = 3
DEFAULT_TRIALS = 200
STABILIZE_TRIALS = 200

#: 지터 한계(ms) — 한계 안의 지터(`benign_jitter`)는 실패를 만들지 않는다.
JITTER_LIMIT_MS = 5.0
BENIGN_JITTER_MS = 2.0
JITTER_SPIKE_MS = 9.0
DEADLINE_MS = 10.0

#: 타임아웃 임계(ms) — 경계 위의 한 스텝만 실패를 만든다.
TIMEOUT_MS = 100.0
THRESHOLD_STEP_MS = 101.2

#: 클록 경계 반올림(ms) — 999.6 ms 가 1000 ms 로 반올림된다.
CLOCK_BOUNDARY_MS = 1000.0
CLOCK_EDGE_MS = 999.6

#: 희귀 분기 확률과 배경 비트플립 확률(합성).
RARE_BRANCH_RATE = 1.0 / 32.0
BITFLIP_RATE = 1.0 / 5000.0

#: 트레이스 길이 범위 — 기본 길이 + 0..spread.
TRACE_BASE_LEN = 40
TRACE_SPREAD = 7

#: 가상 회귀 스위트 24개 테스트(실제 제품 테스트 아님 — 이름만 합성).
SUITE_TESTS: tuple[str, ...] = (
    "tc01_boot_sequence",
    "tc02_can_wakeup",
    "tc03_uds_session",
    "tc04_dtc_read",
    "tc05_power_mode",
    "tc06_charge_handshake",
    "tc07_torque_request",
    "tc08_pedal_plausibility",
    "tc09_steering_center",
    "tc10_brake_switch",
    "tc11_wheel_speed",
    "tc12_gps_time_sync",
    "tc13_someip_subscribe",
    "tc14_e2e_crc",
    "tc15_ota_rollback",
    "tc16_watchdog_service",
    "tc17_sensor_calibration",
    "tc18_diag_routine",
    "tc19_thermal_derate",
    "tc20_gear_shift",
    "tc21_limp_home",
    "tc22_sleep_entry",
    "tc23_wake_latency",
    "tc24_report_export",
)

#: 노이즈 이벤트에 돌아가며 붙는 정상 동작 이름.
NOMINAL_OPS: tuple[str, ...] = (
    "power_on",
    "cfg_load",
    "can_init",
    "sensor_read",
    "stim_start",
    "wait_10ms",
    "cb_register",
    "can_rx",
    "assert_range",
    "cleanup",
    "report",
)


class EventKind(StrEnum):
    """트레이스 이벤트 종류 — 실패 조건에 쓰이는 핵심 이벤트와 노이즈."""

    NOMINAL = "nominal"
    BENIGN_JITTER = "benign_jitter"
    JITTER_SPIKE = "jitter_spike"
    DEADLINE_CHECK = "deadline_check"
    LEAK_WRITE = "leak_write"
    LEAK_READ = "leak_read"
    CB_B = "cb_b"
    CB_A = "cb_a"
    MEM_DIRTY = "mem_dirty"
    MEM_READ = "mem_read"
    TEMP_HOLD_A = "temp_hold_a"
    TEMP_HOLD_B = "temp_hold_b"
    CLOCK_EDGE = "clock_edge"
    CLOCK_CHECK = "clock_check"
    RARE_BRANCH = "rare_branch"
    CORRUPT = "corrupt"
    RECHECK_NO_RETRY = "recheck_no_retry"
    BUS_DROP = "bus_drop"
    BUS_READ = "bus_read"
    SLOW_STEP = "slow_step"
    EVENT_X = "event_x"
    EVENT_Y = "event_y"
    EVENT_P = "event_p"
    EVENT_Q = "event_q"
    EVENT_R = "event_r"
    BITFLIP = "bitflip"


@dataclass(frozen=True)
class TraceEvent:
    """실패한 실행에서 기록된 트레이스 한 줄."""

    idx: int
    code: str
    kind: str
    target: str
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {
            "idx": self.idx,
            "code": self.code,
            "kind": self.kind,
            "target": self.target,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> TraceEvent:
        return cls(
            idx=int(str(raw["idx"])),
            code=str(raw["code"]),
            kind=str(raw["kind"]),
            target=str(raw["target"]),
            detail=str(raw["detail"]),
        )


@dataclass(frozen=True)
class PatternSpec:
    """플레이키 패턴 하나의 합성 정의."""

    key: str
    label: str
    test: str
    prior_p: float
    base_len: int
    spread: int
    essential: tuple[tuple[str, str, str], ...]
    minimal_kinds: tuple[str, ...]
    family: str


def _ess(kind: EventKind, target: str, detail: str) -> tuple[str, str, str]:
    return (str(kind), target, detail)


PATTERNS: tuple[PatternSpec, ...] = (
    PatternSpec(
        key="timing_jitter_race",
        label="타이밍 지터 레이스",
        test="tc09_steering_center",
        prior_p=0.15,
        base_len=40,
        spread=7,
        essential=(
            _ess(
                EventKind.JITTER_SPIKE,
                "steering_task",
                f"late {JITTER_SPIKE_MS:.0f} ms > limit {JITTER_LIMIT_MS:.0f} ms",
            ),
            _ess(
                EventKind.DEADLINE_CHECK,
                "steering_task",
                f"deadline {DEADLINE_MS:.0f} ms missed",
            ),
        ),
        minimal_kinds=("deadline_check", "jitter_spike"),
        family="timing",
    ),
    PatternSpec(
        key="order_dependent_state_leak",
        label="테스트 순서 의존 상태 누수",
        test="tc17_sensor_calibration",
        prior_p=0.10,
        base_len=42,
        spread=7,
        essential=(
            _ess(
                EventKind.LEAK_WRITE,
                "tc16_watchdog_service",
                "global cal_cache written, cleanup skipped",
            ),
            _ess(
                EventKind.LEAK_READ,
                "tc17_sensor_calibration",
                "stale cal_cache read",
            ),
        ),
        minimal_kinds=("leak_read", "leak_write"),
        family="order",
    ),
    PatternSpec(
        key="async_callback_reorder",
        label="비동기 콜백 순서 역전",
        test="tc13_someip_subscribe",
        prior_p=0.20,
        base_len=44,
        spread=7,
        essential=(
            _ess(
                EventKind.CB_B,
                "someip_rx_cb",
                "subscribe_ack before offer",
            ),
            _ess(
                EventKind.CB_A,
                "someip_rx_cb",
                "offer arrives after ack",
            ),
        ),
        minimal_kinds=("cb_a", "cb_b"),
        family="async",
    ),
    PatternSpec(
        key="uninitialized_buffer_flake",
        label="초기화 안 된 버퍼 잔류값",
        test="tc02_can_wakeup",
        prior_p=0.06,
        base_len=38,
        spread=7,
        essential=(
            _ess(
                EventKind.MEM_DIRTY,
                "rx_buffer_pool",
                "stale byte 0xA5 in slot 3",
            ),
            _ess(
                EventKind.MEM_READ,
                "tc02_can_wakeup",
                "uninitialized slot 3 read",
            ),
        ),
        minimal_kinds=("mem_dirty", "mem_read"),
        family="memory",
    ),
    PatternSpec(
        key="shared_temp_resource_contention",
        label="공유 임시 자원 경합",
        test="tc24_report_export",
        prior_p=0.12,
        base_len=41,
        spread=7,
        essential=(
            _ess(
                EventKind.TEMP_HOLD_A,
                "shard_a",
                "temp/report.tmp held",
            ),
            _ess(
                EventKind.TEMP_HOLD_B,
                "shard_b",
                "temp/report.tmp collides",
            ),
        ),
        minimal_kinds=("temp_hold_a", "temp_hold_b"),
        family="resource",
    ),
    PatternSpec(
        key="clock_boundary_rounding",
        label="클록 경계 반올림",
        test="tc12_gps_time_sync",
        prior_p=0.09,
        base_len=43,
        spread=7,
        essential=(
            _ess(
                EventKind.CLOCK_EDGE,
                "gps_time_servo",
                f"tick {CLOCK_EDGE_MS:.1f} ms rounds to {CLOCK_BOUNDARY_MS:.0f}",
            ),
            _ess(
                EventKind.CLOCK_CHECK,
                "tc12_gps_time_sync",
                "elapsed < 1000 asserted",
            ),
        ),
        minimal_kinds=("clock_check", "clock_edge"),
        family="clock",
    ),
    PatternSpec(
        key="seed_dependent_rare_fault",
        label="시드 의존 희귀 분기",
        test="tc22_sleep_entry",
        prior_p=0.05,
        base_len=40,
        spread=7,
        essential=(
            _ess(
                EventKind.RARE_BRANCH,
                "sleep_scheduler",
                f"rng draw < {RARE_BRANCH_RATE:.5f}",
            ),
        ),
        minimal_kinds=("rare_branch",),
        family="random",
    ),
    PatternSpec(
        key="retry_masks_real_bug",
        label="재시도가 덮은 실제 결함",
        test="tc08_pedal_plausibility",
        prior_p=0.25,
        base_len=45,
        spread=7,
        essential=(
            _ess(
                EventKind.CORRUPT,
                "pedal_crc_table",
                "cached crc table entry corrupted",
            ),
            _ess(
                EventKind.RECHECK_NO_RETRY,
                "tc08_pedal_plausibility",
                "retry disabled rerun exposes",
            ),
        ),
        minimal_kinds=("corrupt", "recheck_no_retry"),
        family="retry",
    ),
    PatternSpec(
        key="intermittent_bus_drop",
        label="간헐 버스 프레임 드롭",
        test="tc03_uds_session",
        prior_p=0.07,
        base_len=42,
        spread=7,
        essential=(
            _ess(
                EventKind.BUS_DROP,
                "can_rx_ring",
                "frame 0x7E8 dropped",
            ),
            _ess(
                EventKind.BUS_READ,
                "tc03_uds_session",
                "response timeout expected",
            ),
        ),
        minimal_kinds=("bus_drop", "bus_read"),
        family="bus",
    ),
    PatternSpec(
        key="timeout_threshold_border",
        label="타임아웃 임계 경계",
        test="tc06_charge_handshake",
        prior_p=0.11,
        base_len=39,
        spread=7,
        essential=(
            _ess(
                EventKind.SLOW_STEP,
                "charge_handshake",
                f"step {THRESHOLD_STEP_MS:.1f} ms > {TIMEOUT_MS:.0f} ms",
            ),
        ),
        minimal_kinds=("slow_step",),
        family="timeout",
    ),
    PatternSpec(
        key="two_event_interaction_bug",
        label="두 이벤트 상호작용 결함",
        test="tc05_power_mode",
        prior_p=0.08,
        base_len=44,
        spread=7,
        essential=(
            _ess(
                EventKind.EVENT_X,
                "power_mode",
                "ACC edge at 12 V dip",
            ),
            _ess(
                EventKind.EVENT_Y,
                "power_mode",
                "wake ping in same tick",
            ),
        ),
        minimal_kinds=("event_x", "event_y"),
        family="interaction",
    ),
    PatternSpec(
        key="three_event_min_repro",
        label="세 이벤트 최소 반례",
        test="tc11_wheel_speed",
        prior_p=0.04,
        base_len=46,
        spread=7,
        essential=(
            _ess(
                EventKind.EVENT_P,
                "can_gateway",
                "gateway reset",
            ),
            _ess(
                EventKind.EVENT_Q,
                "can_gateway",
                "queued stale frame",
            ),
            _ess(
                EventKind.EVENT_R,
                "tc11_wheel_speed",
                "wake latch stuck",
            ),
        ),
        minimal_kinds=("event_p", "event_q", "event_r"),
        family="interaction",
    ),
    PatternSpec(
        key="background_bitflip_rare_unseen",
        label="초희귀 배경 비트플립(한계)",
        test="tc19_thermal_derate",
        prior_p=BITFLIP_RATE,
        base_len=40,
        spread=7,
        essential=(
            _ess(
                EventKind.BITFLIP,
                "derate_lookup",
                "background RAM bit flip",
            ),
        ),
        minimal_kinds=("bitflip",),
        family="limitation",
    ),
)

LIMITATION_KEY = "background_bitflip_rare_unseen"
TARGET_KEYS: tuple[str, ...] = tuple(p.key for p in PATTERNS if p.key != LIMITATION_KEY)
PATTERN_BY_KEY: dict[str, PatternSpec] = {p.key: p for p in PATTERNS}

# ── 정상(결함 없는) 스위트 3갈래 ────────────────────────────────────────────
NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_stable_suite",
    "normal_benign_jitter",
    "normal_ordered_callback",
)
NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_stable_suite": "결함 없는 결정론 스위트 24개",
    "normal_benign_jitter": f"한계 {JITTER_LIMIT_MS:.0f} ms 안 지터 "
    f"{BENIGN_JITTER_MS:.0f} ms 2회(양성)",
    "normal_ordered_callback": "콜백 A → B 정상 순서",
}

#: 패턴별 오라클 규칙 — (앞, 뒤) 순서가 필요하거나 모두 존재하거나 하나만 있으면 실패.
_BEFORE_RULES: dict[str, tuple[str, str]] = {
    "timing_jitter_race": ("jitter_spike", "deadline_check"),
    "order_dependent_state_leak": ("leak_write", "leak_read"),
    "async_callback_reorder": ("cb_b", "cb_a"),
    "uninitialized_buffer_flake": ("mem_dirty", "mem_read"),
    "retry_masks_real_bug": ("corrupt", "recheck_no_retry"),
    "intermittent_bus_drop": ("bus_drop", "bus_read"),
}
_AND_RULES: dict[str, tuple[str, ...]] = {
    "shared_temp_resource_contention": ("temp_hold_a", "temp_hold_b"),
    "clock_boundary_rounding": ("clock_edge", "clock_check"),
    "two_event_interaction_bug": ("event_x", "event_y"),
    "three_event_min_repro": ("event_p", "event_q", "event_r"),
}
_ANY_RULES: dict[str, tuple[str, ...]] = {
    "seed_dependent_rare_fault": ("rare_branch",),
    "timeout_threshold_border": ("slow_step",),
    "background_bitflip_rare_unseen": ("bitflip",),
}


def _kinds(events: Sequence[TraceEvent]) -> list[str]:
    return [str(e.kind) for e in events]


def _has_before(kinds: Sequence[str], first: str, second: str) -> bool:
    try:
        start = kinds.index(first)
    except ValueError:
        return False
    for i in range(start + 1, len(kinds)):
        if kinds[i] == second:
            return True
    return False


def oracle_fails(pattern: str, events: Sequence[TraceEvent]) -> bool:
    """이벤트 부분집합을 다시 실행해 실패가 재현되는지 판정하는 오라클."""
    kinds = _kinds(events)
    if pattern in _BEFORE_RULES:
        first, second = _BEFORE_RULES[pattern]
        return _has_before(kinds, first, second)
    if pattern in _AND_RULES:
        return all(k in kinds for k in _AND_RULES[pattern])
    if pattern in _ANY_RULES:
        return any(k in kinds for k in _ANY_RULES[pattern])
    raise KeyError(pattern)


def signature(events: Sequence[TraceEvent]) -> tuple[str, ...]:
    """최소 반례의 잔여 이벤트 종류(노이즈 제외) — 원인 분류에 쓴다."""
    return tuple(sorted({str(e.kind) for e in events if str(e.kind) != "nominal"}))


def classify_signature(sig: Sequence[str]) -> str | None:
    """잔여 이벤트 서명으로 플레이키 패턴을 분류한다."""
    wanted = tuple(sorted(sig))
    for spec in PATTERNS:
        if spec.minimal_kinds == wanted:
            return spec.key
    return None


# ── ddmin (Delta Debugging, Zeller & Hildebrandt) ───────────────────────────
@dataclass(frozen=True)
class DdminOutcome:
    """ddmin 실행 결과 — 원본 길이, 최소 반례 길이, 오라클 호출 수, 1-최소 여부."""

    original_len: int
    minimal_len: int
    calls: int
    reduction_pct: float
    one_minimal: bool
    one_minimal_calls: int


def _split_chunks(items: Sequence[T], n: int) -> list[list[T]]:
    """items 를 n 개 조각으로 나눈다(앞 len % n 개 조각이 하나씩 더 크다)."""
    total = len(items)
    chunks: list[list[T]] = []
    start = 0
    for i in range(n):
        size = total // n + (1 if i < total % n else 0)
        chunks.append(list(items[start : start + size]))
        start += size
    return chunks


def ddmin(
    sequence: Sequence[T],
    test: Callable[[Sequence[T]], bool],
) -> tuple[list[T], int]:
    """Zeller 의 ddmin — test 를 만족하는 1-최소 부분집합과 오라클 호출 수.

    test(부분집합) 이 참이면 실패가 재현된다. 전체 집합이 이미 거짓이면 빈 목록을
    돌려준다(축소할 실패가 없다). 반환된 목록은 1-최소: 어떤 한 원소를 빼도 test 가
    거짓이다.
    """
    calls = 0

    def run(sub: Sequence[T]) -> bool:
        nonlocal calls
        calls += 1
        return test(sub)

    c = list(sequence)
    if not c:
        run(c)
        return [], calls
    if not run(c):
        return [], calls

    n = 2
    while len(c) >= 2:
        chunks = _split_chunks(c, n)
        reduced = False
        for chunk in chunks:
            if chunk and run(chunk):
                c = chunk
                n = 2
                reduced = True
                break
        if not reduced:
            for i in range(len(chunks)):
                comp = [x for j, ch in enumerate(chunks) if j != i for x in ch]
                if comp and run(comp):
                    c = comp
                    n = max(n - 1, 2)
                    reduced = True
                    break
        if not reduced:
            if n >= len(c):
                break
            n = min(2 * n, len(c))
    return c, calls


def verify_one_minimal(
    minimal: Sequence[T],
    test: Callable[[Sequence[T]], bool],
) -> tuple[bool, int]:
    """1-최소 검증 — 원소를 하나씩 빼서 모두 test 가 거짓인지 확인한다."""
    calls = 0
    for i in range(len(minimal)):
        calls += 1
        sub = [x for j, x in enumerate(minimal) if j != i]
        if test(sub):
            return False, calls
    if not minimal:
        return False, calls
    return True, calls


def reduction_pct(original_len: int, minimal_len: int) -> float:
    """축소율(%) = (원본 − 최소) / 원본 × 100."""
    if original_len <= 0:
        return 0.0
    return 100.0 * (original_len - minimal_len) / original_len


# ── 유틸 ────────────────────────────────────────────────────────────────────
class SplitMix64:
    """고정 시드 재현용 64비트 SplitMix64 PRNG — 외부 의존성 없음."""

    _MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.state = seed & self._MASK

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & self._MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self._MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self._MASK
        return z ^ (z >> 31)

    def randrange(self, start: int, stop: int | None = None) -> int:
        """0 이상 stop 미만(또는 start 이상 stop 미만) 정수 균등."""
        if stop is None:
            stop = start
            start = 0
        span = stop - start
        if span <= 0:
            raise ValueError("empty range")
        return start + int((self.next_u64() >> 11) % span)

    def uniform(self, low: float = 0.0, high: float = 1.0) -> float:
        return low + (high - low) * (self.next_u64() / float(1 << 64))


def median(values: Sequence[float]) -> float:
    """중앙값(짝수 개면 가운데 두 값의 평균)."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("빈 목록의 중앙값은 없다")
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def wilson_interval_pct(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95 % 구간(백분율, 하한·상한) — 0/n 에서도 하한 0·상한을 준다."""
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (max(0.0, center - half) * 100.0, min(1.0, center + half) * 100.0)


def wilson_upper_pct(k: int, n: int, z: float = 1.96) -> float:
    """Wilson 95 % 구간의 상한(백분율) — 0/n 에서도 상한을 준다."""
    return wilson_interval_pct(k, n, z)[1]
