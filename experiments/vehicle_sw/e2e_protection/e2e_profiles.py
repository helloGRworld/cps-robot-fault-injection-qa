"""차량 SW QA #3 — 가상 AUTOSAR E2E Profile 1·2·5 스타일 종단간 보호 코덱과 수신 상태기.

표준 라이브러리만으로 E2E(End-to-End) 보호 필드(DataID · Alive/Sequence Counter ·
CRC-8/SAE-J1850 · CRC-16/CCITT)를 붙이고, 수신측이 OK · REPEATED ·
WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST 상태를 판정하는 모델이다.

AUTOSAR E2E Profile 1·2·5 의 파라미터 이름(DataID · MaxDeltaCounter ·
MaxNoNewOrRepeatedData · WindowSize · SyncCounterInit)과 상태 이름을 빌렸지만
규칙은 학습용으로 단순화한 모델이다. 상용 AUTOSAR E2E 스택 실측도, ISO 26262
기능안전 인증도 아니다.
"""

from __future__ import annotations

import heapq
import math
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

_MASK64 = (1 << 64) - 1

# ── CRC ──────────────────────────────────────────────────────────────────────
CRC8_SAE_J1850_POLY = 0x1D
CRC8_SAE_J1850_INIT = 0xFF
CRC8_SAE_J1850_XOROUT = 0xFF
CRC16_CCITT_POLY = 0x1021
CRC16_CCITT_INIT = 0xFFFF


def _make_crc8_table() -> tuple[int, ...]:
    table: list[int] = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ CRC8_SAE_J1850_POLY) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
        table.append(crc)
    return tuple(table)


def _make_crc16_table() -> tuple[int, ...]:
    table: list[int] = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ CRC16_CCITT_POLY) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
        table.append(crc)
    return tuple(table)


_CRC8_TABLE = _make_crc8_table()
_CRC16_TABLE = _make_crc16_table()


def crc8_sae_j1850(data: bytes) -> int:
    """CRC-8/SAE-J1850 (poly 0x1D · init 0xFF · xorout 0xFF · 비반사)."""
    crc = CRC8_SAE_J1850_INIT
    for byte in data:
        crc = _CRC8_TABLE[(crc ^ byte) & 0xFF]
    return crc ^ CRC8_SAE_J1850_XOROUT


def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021 · init 0xFFFF · xorout 0x0000 · 비반사)."""
    crc = CRC16_CCITT_INIT
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ _CRC16_TABLE[((crc >> 8) ^ byte) & 0xFF]
    return crc


# ── 프로토콜 파라미터 ────────────────────────────────────────────────────────
@dataclass(frozen=True)
class E2eProfile:
    """E2E 프로파일 한 개의 파라미터 — AUTOSAR E2E 의 이름을 빌린 학습용 모델."""

    name: str
    number: int
    data_id: int
    data_length: int
    max_delta_counter: int
    sync_counter_init: int = 0
    window_size: int = 10
    max_no_new_or_repeated_data: int = 0
    offset: int = 0

    @property
    def counter_mod(self) -> int:
        """카운터가 되돌아가는 크기 — P01 16(4비트) · P02 64 · P05 256(8비트)."""
        if self.number == 1:
            return 16
        if self.number == 2:
            return 64
        return 256

    @property
    def crc_bytes(self) -> int:
        return 2 if self.number == 5 else 1

    @property
    def frame_length(self) -> int:
        """와이어 프레임 길이 — 카운터 1바이트 + 데이터 + CRC."""
        return 1 + self.data_length + self.crc_bytes

    @property
    def crc_name(self) -> str:
        return "CRC-16/CCITT-FALSE" if self.number == 5 else "CRC-8/SAE-J1850"

    def with_overrides(self, **changes: object) -> E2eProfile:
        """일부 파라미터만 바꾼 사본(게이트의 경계 검사용)."""
        values: dict[str, object] = {
            "name": self.name,
            "number": self.number,
            "data_id": self.data_id,
            "data_length": self.data_length,
            "max_delta_counter": self.max_delta_counter,
            "sync_counter_init": self.sync_counter_init,
            "window_size": self.window_size,
            "max_no_new_or_repeated_data": self.max_no_new_or_repeated_data,
            "offset": self.offset,
        }
        values.update(changes)
        return E2eProfile(
            name=str(values["name"]),
            number=int(str(values["number"])),
            data_id=int(str(values["data_id"])),
            data_length=int(str(values["data_length"])),
            max_delta_counter=int(str(values["max_delta_counter"])),
            sync_counter_init=int(str(values["sync_counter_init"])),
            window_size=int(str(values["window_size"])),
            max_no_new_or_repeated_data=int(
                str(values["max_no_new_or_repeated_data"])
            ),
            offset=int(str(values["offset"])),
        )


PROFILE_P01 = E2eProfile(
    name="P01",
    number=1,
    data_id=0x0012,
    data_length=8,
    max_delta_counter=1,
)
PROFILE_P02 = E2eProfile(
    name="P02",
    number=2,
    data_id=0x1234,
    data_length=12,
    max_delta_counter=3,
    window_size=10,
    max_no_new_or_repeated_data=15,
)
PROFILE_P05 = E2eProfile(
    name="P05",
    number=5,
    data_id=0x2234,
    data_length=16,
    max_delta_counter=1,
    offset=2,
)
PROFILES: dict[str, E2eProfile] = {
    PROFILE_P01.name: PROFILE_P01,
    PROFILE_P02.name: PROFILE_P02,
    PROFILE_P05.name: PROFILE_P05,
}


# ── 프레임 보호·파싱 ─────────────────────────────────────────────────────────
def crc_input(
    profile: E2eProfile,
    counter: int,
    data: bytes,
    data_id: int | None = None,
) -> bytes:
    """CRC 가 덮는 바이트 — 프로파일마다 DataID·카운터·데이터 범위가 다르다.

    · P01: DataID 하위 니블 4비트 + 카운터 하위 니블 4비트 + 데이터 전체
    · P02: DataID 16비트(상위·하위 바이트) + 카운터 1바이트 + 데이터 전체
    · P05: DataID 16비트 + 카운터 1바이트 + Offset 뒤 데이터
    """
    did = profile.data_id if data_id is None else data_id
    if profile.number == 1:
        return bytes([did & 0x0F, counter & 0x0F]) + data
    if profile.number == 2:
        return bytes([(did >> 8) & 0xFF, did & 0xFF, counter & 0xFF]) + data
    return bytes([(did >> 8) & 0xFF, did & 0xFF, counter & 0xFF]) + data[
        profile.offset :
    ]


def compute_crc(
    profile: E2eProfile,
    counter: int,
    data: bytes,
    data_id: int | None = None,
) -> int:
    payload = crc_input(profile, counter, data, data_id)
    if profile.number == 5:
        return crc16_ccitt_false(payload)
    return crc8_sae_j1850(payload)


def protect(
    profile: E2eProfile,
    counter: int,
    data: bytes,
    *,
    data_id: int | None = None,
) -> bytes:
    """송신측 보호 — 카운터 1바이트 + 데이터 + CRC 를 붙인 프레임을 만든다."""
    if len(data) != profile.data_length:
        raise ValueError(f"data length {len(data)} != {profile.data_length}")
    counter = counter % profile.counter_mod
    crc = compute_crc(profile, counter, data, data_id)
    if profile.number == 1:
        header = bytes([counter & 0x0F])
    else:
        header = bytes([counter & 0xFF])
    if profile.number == 5:
        return header + data + crc.to_bytes(2, "big")
    return header + data + bytes([crc])


@dataclass(frozen=True)
class ParsedFrame:
    counter: int
    data: bytes
    crc: int
    crc_expected: int
    crc_ok: bool
    length_ok: bool


def parse(profile: E2eProfile, frame: bytes) -> ParsedFrame:
    """수신측 파싱 — 길이·카운터·데이터·CRC 를 꺼내고 기대 CRC 를 다시 계산한다."""
    if len(frame) != profile.frame_length:
        return ParsedFrame(0, b"", 0, 0, False, False)
    counter = frame[0] & (0x0F if profile.number == 1 else 0xFF)
    data = frame[1 : 1 + profile.data_length]
    if profile.number == 5:
        crc = int.from_bytes(frame[-2:], "big")
    else:
        crc = frame[-1]
    expected = compute_crc(profile, counter, data)
    return ParsedFrame(counter, data, crc, expected, crc == expected, True)


# ── 수신 상태 ────────────────────────────────────────────────────────────────
class E2eStatus(StrEnum):
    INITIAL = "INITIAL"
    OK = "OK"
    REPEATED = "REPEATED"
    WRONG_SEQUENCE = "WRONG_SEQUENCE"
    ERROR = "ERROR"
    OK_SOME_LOST = "OK_SOME_LOST"


ANOMALY_STATUSES: frozenset[str] = frozenset(
    {
        E2eStatus.REPEATED,
        E2eStatus.WRONG_SEQUENCE,
        E2eStatus.ERROR,
        E2eStatus.OK_SOME_LOST,
    }
)


@dataclass
class ReceiverFaults:
    """수신측 결함 스위치 — 결함 주입 시나리오가 켠다."""

    skip_crc_check: bool = False
    skip_resync: bool = False


@dataclass(frozen=True)
class CheckResult:
    status: E2eStatus
    reason: str
    counter: int
    delta: int | None
    crc_ok: bool


class E2eReceiver:
    """E2E 수신 상태기 — 프레임마다 상태를 판정하고 마지막 카운터를 기억한다."""

    def __init__(
        self, profile: E2eProfile, faults: ReceiverFaults | None = None
    ) -> None:
        self.profile = profile
        self.faults = faults or ReceiverFaults()
        self.initialized = False
        self.last_counter: int | None = None
        self.no_new_or_repeated = 0
        self.last_status = E2eStatus.INITIAL
        self.checks = 0
        self.restarts = 0
        self.status_counts: Counter[str] = Counter()
        self.reason_counts: Counter[str] = Counter()

    def reset(self) -> None:
        """ECU 재시작 — INITIAL 로 돌아간다.

        결함 skip_resync 면 옛 카운터·초기화 상태를 그대로 들고 있어 SyncCounterInit
        재동기를 하지 못한다.
        """
        self.restarts += 1
        if self.faults.skip_resync and self.initialized:
            return
        self.initialized = False
        self.last_counter = None
        self.no_new_or_repeated = 0
        self.last_status = E2eStatus.INITIAL

    def _finish(
        self,
        status: E2eStatus,
        reason: str,
        counter: int,
        delta: int | None,
        crc_ok: bool,
    ) -> CheckResult:
        self.last_status = status
        self.status_counts[status.value] += 1
        self.reason_counts[reason] += 1
        return CheckResult(status, reason, counter, delta, crc_ok)

    def check(self, frame: bytes) -> CheckResult:
        self.checks += 1
        p = self.profile
        parsed = parse(p, frame)
        if not parsed.length_ok:
            return self._finish(E2eStatus.ERROR, "length", 0, None, False)
        if not self.faults.skip_crc_check and not parsed.crc_ok:
            return self._finish(
                E2eStatus.ERROR, "crc_mismatch", parsed.counter, None, False
            )
        counter = parsed.counter
        if not self.initialized:
            delta0 = (counter - p.sync_counter_init) % p.counter_mod
            if delta0 == 0:
                self.initialized = True
                self.last_counter = counter
                self.no_new_or_repeated = 0
                return self._finish(
                    E2eStatus.OK, "sync_counter_init", counter, delta0, True
                )
            if delta0 <= p.max_delta_counter:
                self.initialized = True
                self.last_counter = counter
                self.no_new_or_repeated = 0
                return self._finish(
                    E2eStatus.OK, "sync_within_delta", counter, delta0, True
                )
            return self._finish(
                E2eStatus.WRONG_SEQUENCE,
                "sync_counter_mismatch",
                counter,
                delta0,
                True,
            )
        if self.last_counter is None:
            return self._finish(E2eStatus.ERROR, "state", counter, None, True)
        delta = (counter - self.last_counter) % p.counter_mod
        if delta == 0:
            self.no_new_or_repeated += 1
            if (
                p.max_no_new_or_repeated_data > 0
                and self.no_new_or_repeated > p.max_no_new_or_repeated_data
            ):
                self.no_new_or_repeated = 0
                return self._finish(
                    E2eStatus.ERROR,
                    "max_no_new_or_repeated_exceeded",
                    counter,
                    delta,
                    True,
                )
            return self._finish(
                E2eStatus.REPEATED, "counter_repeated", counter, delta, True
            )
        self.no_new_or_repeated = 0
        if delta <= p.max_delta_counter:
            self.last_counter = counter
            if delta == 1:
                return self._finish(
                    E2eStatus.OK, "counter_ok", counter, delta, True
                )
            if p.number == 2:
                return self._finish(
                    E2eStatus.OK_SOME_LOST, "some_lost", counter, delta, True
                )
            return self._finish(
                E2eStatus.OK, "counter_within_delta", counter, delta, True
            )
        reason = (
            "counter_delta_beyond_window"
            if delta > p.window_size
            else "counter_delta"
        )
        self.last_counter = counter
        return self._finish(
            E2eStatus.WRONG_SEQUENCE, reason, counter, delta, True
        )


# ── 통계·난수 도우미 ─────────────────────────────────────────────────────────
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


def median(values: list[float]) -> float:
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


def percentile(values: list[float], q: float) -> float:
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


class FrameQueue:
    """도착 시각 순으로 프레임을 내보내는 이벤트 큐(동시각은 넣은 순서대로)."""

    def __init__(self) -> None:
        self._heap: list[tuple[float, int, bytes]] = []
        self._seq = 0

    def push(self, t_ms: float, frame: bytes) -> None:
        heapq.heappush(self._heap, (t_ms, self._seq, frame))
        self._seq += 1

    def __len__(self) -> int:
        return len(self._heap)

    def pop(self) -> tuple[float, bytes]:
        t_ms, _, frame = heapq.heappop(self._heap)
        return t_ms, frame


@dataclass
class TrialTrace:
    """한 시행의 수신 상태 기록."""

    frames: int = 0
    first_anomaly_ms: float | None = None
    first_anomaly_status: str | None = None
    first_anomaly_reason: str | None = None
    statuses: Counter[str] = field(default_factory=Counter)
    reasons: Counter[str] = field(default_factory=Counter)
    events: list[tuple[float, str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 한 개의 계약."""

    key: str
    title: str
    profile_name: str
    fault_kind: str
    fault_description: str
    expected_status: str
    expected_reason: str
    onset_frame: int
    latency_window_ms: tuple[float, float] | None
    detection: str  # "detected" | "limitation"
    limitation: str = ""
    detail: str = ""


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="single_bit_flip",
        title="단일 비트 반전",
        profile_name="P01",
        fault_kind="bit_flip_single",
        fault_description="프레임 한 장의 데이터 1비트를 반전한다",
        expected_status="ERROR",
        expected_reason="crc_mismatch",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10 · 무작위 비트 위치 1개 · CRC-8 불일치",
    ),
    ScenarioSpec(
        key="burst_bit_flip",
        title="연속 비트 반전 5프레임",
        profile_name="P02",
        fault_kind="bit_flip_burst",
        fault_description="연속 5프레임에 1~2비트씩 반전한다",
        expected_status="ERROR",
        expected_reason="crc_mismatch",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10~14 · 프레임마다 1~2비트 · 첫 프레임에서 ERROR",
    ),
    ScenarioSpec(
        key="counter_skip",
        title="카운터 건너뜀",
        profile_name="P01",
        fault_kind="counter_skip",
        fault_description="카운터를 +2 건너뛴다(delta 2 > MaxDeltaCounter 1)",
        expected_status="WRONG_SEQUENCE",
        expected_reason="counter_delta",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10 부터 카운터 +2 · 4비트 mod 16",
    ),
    ScenarioSpec(
        key="counter_stuck",
        title="카운터 동결",
        profile_name="P01",
        fault_kind="counter_stuck",
        fault_description="카운터를 20프레임 동안 9로 동결한다",
        expected_status="REPEATED",
        expected_reason="counter_repeated",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10~29 · 카운터 9 고정 · REPEATED",
    ),
    ScenarioSpec(
        key="repeated_frame",
        title="프레임 재전송(리플레이)",
        profile_name="P05",
        fault_kind="frame_replay",
        fault_description="직전 프레임을 한 번 더 보낸다(같은 카운터·데이터·CRC)",
        expected_status="REPEATED",
        expected_reason="counter_repeated",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10 = frame 9 사본 · CRC-16 은 유효 · 카운터 delta 0",
    ),
    ScenarioSpec(
        key="delayed_out_of_order",
        title="지연 도착 순서 뒤바뀜",
        profile_name="P05",
        fault_kind="delayed_out_of_order",
        fault_description="frame 6 을 95 ms 에 도착시켜 frame 7~9 가 먼저 받히게 한다",
        expected_status="WRONG_SEQUENCE",
        expected_reason="counter_delta",
        onset_frame=6,
        latency_window_ms=(10.0, 11.0),
        detection="detected",
        detail="frame 6 예정 60 ms → 도착 95 ms · frame 7 에서 delta 2 · "
        "뒤늦은 frame 6 은 delta 255",
    ),
    ScenarioSpec(
        key="dataid_mismatch",
        title="DataID 불일치",
        profile_name="P02",
        fault_kind="dataid_mismatch",
        fault_description="틀린 DataID 0x1235 로 CRC 를 계산한 프레임을 보낸다",
        expected_status="ERROR",
        expected_reason="crc_mismatch",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="기대 DataID 0x1234 · CRC 는 0x1235 기준 · 16비트 DataID",
    ),
    ScenarioSpec(
        key="silent_loss_beyond_window",
        title="무음 손실 — WindowSize 초과",
        profile_name="P02",
        fault_kind="silent_loss",
        fault_description="13프레임을 조용히 버려 다음 카운터 delta 가 14가 된다",
        expected_status="WRONG_SEQUENCE",
        expected_reason="counter_delta_beyond_window",
        onset_frame=10,
        latency_window_ms=(125.0, 135.0),
        detection="detected",
        detail="frame 10~22 유실 · frame 23 delta 14 > WindowSize 10",
    ),
    ScenarioSpec(
        key="sync_recovery_failure",
        title="재시작 동기 복구 실패",
        profile_name="P02",
        fault_kind="sync_resync_skipped",
        fault_description="수신기 재시작 뒤 SyncCounterInit 0 재동기를 하지 않는다",
        expected_status="WRONG_SEQUENCE",
        expected_reason="counter_delta_beyond_window",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="90 ms 뒤 재시작 + 송신 카운터 0 재시작 · 옛 카운터 9 기준 delta 55",
    ),
    ScenarioSpec(
        key="spoofed_crc_wrong_dataid",
        title="위조 CRC + 틀린 DataID",
        profile_name="P05",
        fault_kind="spoofed_crc",
        fault_description="DataID 0x9999 로 CRC-16 을 다시 계산한 위조 프레임",
        expected_status="ERROR",
        expected_reason="crc_mismatch",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="위조 프레임 자체는 CRC 유효 · 수신 기대 DataID 0x2234",
    ),
    ScenarioSpec(
        key="partial_burst_loss",
        title="부분 버스트 손실",
        profile_name="P02",
        fault_kind="partial_burst_loss",
        fault_description="2프레임을 버려 다음 카운터 delta 가 3이 된다",
        expected_status="OK_SOME_LOST",
        expected_reason="some_lost",
        onset_frame=10,
        latency_window_ms=(15.0, 25.0),
        detection="detected",
        detail="frame 10·11 유실 · frame 12 delta 3 ≤ MaxDeltaCounter 3",
    ),
    ScenarioSpec(
        key="no_new_data_timeout",
        title="새 데이터 없음 초과",
        profile_name="P02",
        fault_kind="no_new_data_timeout",
        fault_description="카운터 정지를 20프레임 계속해 MaxNoNewOrRepeatedData 15 "
        "초과",
        expected_status="REPEATED",
        expected_reason="counter_repeated",
        onset_frame=10,
        latency_window_ms=(0.0, 1.0),
        detection="detected",
        detail="frame 10~29 카운터 9 고정 · frame 25 에 ERROR 초과",
    ),
    ScenarioSpec(
        key="dataid_low_nibble_collision",
        title="DataID 하위 니블 충돌(한계)",
        profile_name="P01",
        fault_kind="dataid_low_nibble_collision",
        fault_description="DataID 0x0012 → 0x0042(하위 니블 동일)로 보호한다",
        expected_status="OK",
        expected_reason="counter_ok",
        onset_frame=10,
        latency_window_ms=None,
        detection="limitation",
        limitation="P01 은 DataID 하위 4비트만 CRC 에 넣어 하위 니블이 같은 "
        "DataID 를 구분하지 못한다",
        detail="0x0012·0x0042 모두 하위 니블 2 · CRC 입력 동일 · 수신 상태 OK",
    ),
    ScenarioSpec(
        key="crc_check_skipped",
        title="수신기 CRC 검사 누락(한계)",
        profile_name="P05",
        fault_kind="crc_check_skipped",
        fault_description="수신기가 CRC 검사를 건너뛰고 1비트 반전 프레임을 받는다",
        expected_status="OK",
        expected_reason="counter_ok",
        onset_frame=10,
        latency_window_ms=None,
        detection="limitation",
        limitation="수신 상태만 보는 검증기로는 CRC 검사 누락 결함을 잡지 못한다 — "
        "원시 프레임 CRC 를 따로 봐야 한다",
        detail="수신기 skip_crc_check + frame 10 1비트 반전 · 상태 OK",
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {spec.key: spec for spec in SCENARIOS}
