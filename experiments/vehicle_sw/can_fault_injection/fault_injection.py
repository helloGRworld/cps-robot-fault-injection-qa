"""차량 SW QA #1 — 가상 CAN 신호 결함 주입과 Fail-safe 검출 실험.

표준 라이브러리만으로 3개 메시지(VEH_DYN 10 ms · VEH_TQ 20 ms · VEH_BRK 20 ms)의
트래픽을 결정론적(고정 시드 SplitMix64)으로 만들고, 7종 결함을 주입해 수신측
Fail-safe 모니터가 얼마나 빨리·정확히 안전 상태로 들어가는지 잰다.

  · 정상 트래픽(오탐률) — 시나리오 200회 × 5,000 ms(가상 시간), 센서 잡음 포함
  · 결함 시나리오 7종(각 200회) — 첫 결함 프레임 예정 시각 500 ms 고정
      1. frame_drop     VEH_DYN 10 ms, 5프레임 연속 누락 → 타임아웃(30 ms)
      2. jitter_stretch VEH_DYN 10 ms, 주기 10 → 22 ms × 4 → 지터 2회 연속
      3. alive_stuck    VEH_TQ 20 ms, Alive Counter 값 반복 → 2회 연속
      4. alive_skip     VEH_BRK 20 ms, Alive Counter +2씩 건너뜀 → 2회 연속
      5. crc_corrupt    VEH_TQ 20 ms, CRC 바이트 XOR 0x5A → 2회 연속
      6. range_violation VEH_BRK 20 ms, BRK_PRESSURE 300 bar(> 250) → 1회
      7. stuck_at       VEH_DYN 10 ms, 물리 신호 5프레임 동결 → 5회 연속

검출 지연은 '주입 개시 시각(500 ms)'부터 Fail-safe 진입까지 ms 로 잰다.
실제 차량·ECU·CANoe/CAPL·HIL·ISO 26262 인증과는 무관한 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/can_fault_injection/fault_injection.py \\
        --json reports/vehicle-sw-can01/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.can_fault_injection import dbc
from experiments.vehicle_sw.can_fault_injection.dbc import (
    MESSAGE_BY_ID,
    MESSAGE_BY_NAME,
    MESSAGES,
    CanFrame,
    MessageDef,
    alive_value,
    corrupt_crc,
    encode_frame,
    frame_crc_ok,
    in_range,
    raw_to_physical,
    read_signal_raw,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261225
FAULT_ONSET_MS = 500.0
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_NORMAL_DURATION_MS = 5000.0
DEFAULT_FAULT_TRIALS = 200
DEFAULT_FAULT_DURATION_MS = 1000.0
NOISE_LSB_SIGMA = 3.0
ARRIVAL_JITTER_MS = 1.0
FAILSAFE_ACTION = "SAFE_STATE"
FAILSAFE_COMMAND: tuple[tuple[str, float], ...] = (("TQ_REQ", 0.0), ("TQ_EN", 0.0))


# ── 결정론적 PRNG(표준 라이브러리만) ─────────────────────────────────────────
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

    def normal(self, mu: float = 0.0, sigma: float = 1.0) -> float:
        u1 = max(self.uniform(), 1e-12)
        u2 = self.uniform()
        return mu + sigma * math.sqrt(-2.0 * math.log(u1)) * math.cos(
            2.0 * math.pi * u2
        )


# ── 시나리오 정의 ────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 한 개의 계약 — 어느 메시지에 어떤 결함, 무엇이 먼저 잡아야."""

    key: str
    title: str
    message: str
    fault_kind: str
    expected_reason: str
    expected_frames_from_onset: int
    nominal_latency_ms: float
    detail: str


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="frame_drop",
        title="프레임 드롭(연속 5프레임 누락)",
        message="VEH_DYN",
        fault_kind="drop",
        expected_reason="TIMEOUT",
        expected_frames_from_onset=0,
        nominal_latency_ms=20.0,
        detail="VEH_DYN(10 ms) 500~540 ms 5프레임 누락 → 3주기(30 ms) 타임아웃",
    ),
    ScenarioSpec(
        key="jitter_stretch",
        title="주기 지터(10 → 22 ms × 4회)",
        message="VEH_DYN",
        fault_kind="jitter",
        expected_reason="JITTER",
        expected_frames_from_onset=2,
        nominal_latency_ms=34.0,
        detail="VEH_DYN 주기를 22 ms 로 4회 늘림 → 15 ms 상한 위반 2회 연속",
    ),
    ScenarioSpec(
        key="alive_stuck",
        title="Alive Counter 정지(값 반복)",
        message="VEH_TQ",
        fault_kind="alive_stuck",
        expected_reason="ALIVE_STUCK",
        expected_frames_from_onset=2,
        nominal_latency_ms=20.0,
        detail="VEH_TQ(20 ms) Alive Counter 를 500 ms 부터 8 로 고정 → 반복 2회",
    ),
    ScenarioSpec(
        key="alive_skip",
        title="Alive Counter 건너뜀(+2씩 증가)",
        message="VEH_BRK",
        fault_kind="alive_skip",
        expected_reason="ALIVE_SKIP",
        expected_frames_from_onset=2,
        nominal_latency_ms=20.0,
        detail="VEH_BRK(20 ms) Alive Counter 를 500 ms 부터 +2씩 → 홀수 값 누락",
    ),
    ScenarioSpec(
        key="crc_corrupt",
        title="CRC-8 체크섬 변조(XOR 0x5A)",
        message="VEH_TQ",
        fault_kind="crc_corrupt",
        expected_reason="CRC",
        expected_frames_from_onset=2,
        nominal_latency_ms=20.0,
        detail="VEH_TQ(20 ms) 3프레임의 CRC 바이트를 XOR 0x5A 로 뒤집음",
    ),
    ScenarioSpec(
        key="range_violation",
        title="DBC 물리값 범위 이탈(300 bar > 250)",
        message="VEH_BRK",
        fault_kind="range",
        expected_reason="RANGE",
        expected_frames_from_onset=1,
        nominal_latency_ms=0.0,
        detail="VEH_BRK(20 ms) BRK_PRESSURE 를 300.00 bar(DBC 최대 250)로 주입",
    ),
    ScenarioSpec(
        key="stuck_at",
        title="신호 스턱(stuck-at, 5프레임 동결)",
        message="VEH_DYN",
        fault_kind="stuck_at",
        expected_reason="STUCK_AT",
        expected_frames_from_onset=5,
        nominal_latency_ms=40.0,
        detail="VEH_DYN(10 ms) 물리 신호 3개를 490 ms 값으로 동결(Alive 는 계속 증가)",
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}


def nominal_values(message_name: str, t_ms: float) -> dict[str, float]:
    """시각 t(ms)의 기준 파형 — 모든 값이 DBC 범위 안에 머문다."""
    if message_name == "VEH_DYN":
        return {
            "VEH_SPEED": 60.0 + 15.0 * math.sin(2.0 * math.pi * t_ms / 2000.0),
            "STEER_ANGLE": 30.0 * math.sin(2.0 * math.pi * t_ms / 1500.0 + 0.4),
            "BRAKE_PRESS": 40.0 + 15.0 * math.sin(2.0 * math.pi * t_ms / 1300.0 + 1.2),
        }
    if message_name == "VEH_TQ":
        return {
            "TQ_REQ": 30.0 * math.sin(2.0 * math.pi * t_ms / 1800.0 + 0.7),
            "TQ_EN": 1.0,
        }
    if message_name == "VEH_BRK":
        return {
            "BRK_PEDAL": 30.0 + 20.0 * math.sin(2.0 * math.pi * t_ms / 1700.0 + 1.1),
            "BRK_PRESSURE": 80.0 + 40.0 * math.sin(2.0 * math.pi * t_ms / 1900.0 + 0.2),
        }
    raise ValueError(f"모르는 메시지: {message_name}")


def _generate_stream(
    message: MessageDef,
    rng: SplitMix64,
    duration_ms: float,
    onset_ms: float,
    fault_kind: str | None,
) -> list[CanFrame]:
    """한 메시지의 프레임 열을 만든다 — fault_kind 가 이 메시지에만 적용된다."""
    k0 = int(round(onset_ms / message.cycle_ms))
    frames: list[CanFrame] = []
    frozen: dict[str, float] | None = None
    k = 0
    while k * message.cycle_ms <= duration_ms:
        scheduled = k * message.cycle_ms
        values = nominal_values(message.name, scheduled)
        for sig in message.payload_signals:
            if sig.length > 1:
                values[sig.name] += rng.normal(0.0, NOISE_LSB_SIGMA * sig.scale)
        jitter = rng.uniform(0.0, ARRIVAL_JITTER_MS)
        arrival = scheduled + jitter
        alive = k & 0x0F
        if fault_kind == "stuck_at":
            if k == k0 - 1:
                frozen = dict(values)
            elif k >= k0 and frozen is not None:
                values = dict(frozen)
        in_range_window = fault_kind == "range" and k0 <= k < k0 + 3
        if in_range_window:
            values["BRK_PRESSURE"] = 300.0
        if fault_kind == "alive_stuck" and k >= k0:
            alive = (k0 - 1) & 0x0F
        if fault_kind == "alive_skip" and k >= k0:
            alive = ((k0 - 1) + 2 * (k - (k0 - 1))) & 0x0F
        if fault_kind == "jitter" and k >= k0:
            arrival = scheduled + 12.0 * min(k - k0 + 1, 4) + jitter
        dropped = fault_kind == "drop" and k0 <= k < k0 + 5
        if not dropped:
            frame = encode_frame(
                message, values, alive, arrival, allow_out_of_range=in_range_window
            )
            if fault_kind == "crc_corrupt" and k0 <= k < k0 + 3:
                frame = corrupt_crc(frame, 0x5A)
            frames.append(frame)
        k += 1
    return frames


# ── Fail-safe 모니터 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class MonitorConfig:
    """검출 문턱 — 시나리오 계약과 같은 기본값."""

    alive_error_limit: int = 2
    crc_error_limit: int = 2
    stuck_limit: int = 5
    jitter_error_limit: int = 2
    tick_ms: float = 1.0


@dataclass(frozen=True)
class FailSafeEvent:
    """Fail-safe 진입 사건 — 언제(ms) · 무엇이(TIMEOUT·CRC·…) · 안전 명령."""

    time_ms: float
    reason: str
    message: str
    detail: str = ""
    action: str = FAILSAFE_ACTION
    command: tuple[tuple[str, float], ...] = FAILSAFE_COMMAND


class FailSafeMonitor:
    """수신측 Fail-safe 모니터 — 타임아웃·CRC·지터·Alive·범위·스턱을 감시한다.

    프레임은 도착 시각 순서로 `on_frame` 에 넣고, 시간 경과는 `advance_to` 로
    진행한다(1 ms 틱마다 메시지별 타임아웃을 본다). 한 번 Fail-safe 에 들어가면
    `event` 에 사건을 남기고 더 이상 판정하지 않는다(래치).
    """

    def __init__(
        self,
        messages: Sequence[MessageDef] = MESSAGES,
        config: MonitorConfig | None = None,
    ) -> None:
        self.messages: tuple[MessageDef, ...] = tuple(messages)
        self.config = config or MonitorConfig()
        self.now_ms = 0.0
        self.event: FailSafeEvent | None = None
        self.frames_seen = 0
        self.frames_valid = 0
        names = [m.name for m in self.messages]
        self.last_arrival_ms: dict[str, float | None] = dict.fromkeys(names)
        self.last_alive: dict[str, int] = {}
        self.last_payload: dict[str, tuple[int, ...]] = {}
        self.crc_errors: dict[str, int] = dict.fromkeys(names, 0)
        self.jitter_streak: dict[str, int] = dict.fromkeys(names, 0)
        self.alive_stuck_streak: dict[str, int] = dict.fromkeys(names, 0)
        self.alive_skip_streak: dict[str, int] = dict.fromkeys(names, 0)
        self.stuck_streak: dict[str, int] = dict.fromkeys(names, 0)

    def _enter(
        self, time_ms: float, reason: str, message: str, detail: str = ""
    ) -> None:
        self.event = FailSafeEvent(
            time_ms=time_ms, reason=reason, message=message, detail=detail
        )

    def advance_to(self, t_ms: float) -> None:
        """t_ms 까지 1 ms 틱으로 시간을 진행하며 타임아웃을 검사한다."""
        if self.event is not None:
            return
        tick = self.config.tick_ms
        while self.now_ms < t_ms - 1e-12:
            nxt = min(self.now_ms + tick, t_ms)
            self.now_ms = nxt
            for msg in self.messages:
                last = self.last_arrival_ms[msg.name]
                if last is not None and nxt - last >= msg.timeout_ms:
                    self._enter(nxt, "TIMEOUT", msg.name, f"{msg.timeout_ms} ms")
                    return

    def on_frame(self, frame: CanFrame) -> None:
        """프레임 한 개를 검사한다 — 도착 순서대로 호출한다."""
        if self.event is not None:
            return
        self.advance_to(frame.timestamp_ms)
        if self.event is not None:
            return
        self.frames_seen += 1
        msg = MESSAGE_BY_ID.get(frame.frame_id)
        if msg is None:
            return
        if not frame_crc_ok(msg, frame):
            self.crc_errors[msg.name] += 1
            if self.crc_errors[msg.name] >= self.config.crc_error_limit:
                self._enter(frame.timestamp_ms, "CRC", msg.name, "crc mismatch")
            return
        self.crc_errors[msg.name] = 0
        last = self.last_arrival_ms[msg.name]
        if last is not None:
            dt = frame.timestamp_ms - last
            if dt > msg.jitter_limit_ms:
                self.jitter_streak[msg.name] += 1
                if self.jitter_streak[msg.name] >= self.config.jitter_error_limit:
                    self._enter(
                        frame.timestamp_ms, "JITTER", msg.name, f"dt {dt:.1f} ms"
                    )
                    return
            else:
                self.jitter_streak[msg.name] = 0
        alive = alive_value(msg, frame)
        previous_alive = self.last_alive.get(msg.name)
        if previous_alive is not None:
            expected = (previous_alive + 1) & 0x0F
            if alive == previous_alive:
                self.alive_stuck_streak[msg.name] += 1
                self.alive_skip_streak[msg.name] = 0
                if self.alive_stuck_streak[msg.name] >= self.config.alive_error_limit:
                    self._enter(frame.timestamp_ms, "ALIVE_STUCK", msg.name)
                    return
            elif alive != expected:
                self.alive_skip_streak[msg.name] += 1
                self.alive_stuck_streak[msg.name] = 0
                if self.alive_skip_streak[msg.name] >= self.config.alive_error_limit:
                    self._enter(frame.timestamp_ms, "ALIVE_SKIP", msg.name)
                    return
            else:
                self.alive_stuck_streak[msg.name] = 0
                self.alive_skip_streak[msg.name] = 0
        raw_payload: list[int] = []
        for sig in msg.payload_signals:
            raw = read_signal_raw(frame.data, sig)
            raw_payload.append(raw)
            physical = raw_to_physical(sig, raw)
            if not in_range(sig, physical):
                self._enter(
                    frame.timestamp_ms,
                    "RANGE",
                    msg.name,
                    f"{sig.name}={physical:.2f} (범위 {sig.minimum}~{sig.maximum})",
                )
                return
        current = tuple(raw_payload)
        if self.last_payload.get(msg.name) == current:
            self.stuck_streak[msg.name] += 1
            if self.stuck_streak[msg.name] >= self.config.stuck_limit:
                self._enter(frame.timestamp_ms, "STUCK_AT", msg.name)
                return
        else:
            self.stuck_streak[msg.name] = 0
        self.last_payload[msg.name] = current
        self.last_arrival_ms[msg.name] = frame.timestamp_ms
        self.last_alive[msg.name] = alive
        self.frames_valid += 1


# ── 한 시행 ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class TrialResult:
    """한 시행의 실측 — 검출 여부·사유·지연·진입 시점·프레임 수."""

    seed: int
    scenario: str
    detected: bool
    reason: str | None
    message: str | None
    onset_ms: float
    entered_at_ms: float | None
    latency_ms: float | None
    frames_from_onset: int
    cycles_from_onset: float | None
    action: str | None
    command: dict[str, float]
    frames_seen: int
    frames_valid: int


def run_trial(
    seed: int,
    duration_ms: float,
    scenario: ScenarioSpec | None = None,
    onset_ms: float = FAULT_ONSET_MS,
    config: MonitorConfig | None = None,
) -> TrialResult:
    """고정 시드 한 시행 — 정상(scenario=None) 또는 결함 시나리오 하나."""
    rng = SplitMix64(seed)
    frames: list[CanFrame] = []
    for msg in MESSAGES:
        kind = (
            scenario.fault_kind
            if scenario and scenario.message == msg.name
            else None
        )
        frames.extend(_generate_stream(msg, rng, duration_ms, onset_ms, kind))
    frames.sort(key=lambda f: f.timestamp_ms)
    monitor = FailSafeMonitor(config=config)
    fault_name = scenario.message if scenario else None
    fault_msg = MESSAGE_BY_NAME[fault_name] if fault_name else None
    frames_from_onset = 0
    for frame in frames:
        if monitor.event is not None:
            break
        if frame.timestamp_ms > duration_ms + 1e-9:
            break
        after_onset = frame.timestamp_ms >= onset_ms - 1e-9
        if (
            fault_msg is not None
            and frame.frame_id == fault_msg.frame_id
            and after_onset
        ):
            frames_from_onset += 1
        monitor.on_frame(frame)
    if monitor.event is None:
        monitor.advance_to(duration_ms)
    event = monitor.event
    scenario_key = scenario.key if scenario else "normal"
    if event is None:
        return TrialResult(
            seed=seed,
            scenario=scenario_key,
            detected=False,
            reason=None,
            message=None,
            onset_ms=onset_ms,
            entered_at_ms=None,
            latency_ms=None,
            frames_from_onset=frames_from_onset,
            cycles_from_onset=None,
            action=None,
            command={},
            frames_seen=monitor.frames_seen,
            frames_valid=monitor.frames_valid,
        )
    latency = event.time_ms - onset_ms
    cycle = fault_msg.cycle_ms if fault_msg is not None else 10.0
    return TrialResult(
        seed=seed,
        scenario=scenario_key,
        detected=True,
        reason=event.reason,
        message=event.message,
        onset_ms=onset_ms,
        entered_at_ms=event.time_ms,
        latency_ms=latency,
        frames_from_onset=frames_from_onset,
        cycles_from_onset=latency / cycle,
        action=event.action,
        command=dict(event.command),
        frames_seen=monitor.frames_seen,
        frames_valid=monitor.frames_valid,
    )


# ── 통계 도우미 ──────────────────────────────────────────────────────────────
def percentile(values: Sequence[float], q: float) -> float:
    """선형 보간 분위수(0 ≤ q ≤ 1)."""
    if not values:
        raise ValueError("빈 목록의 분위수는 없다")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _round(value: float, digits: int = 3) -> float:
    return float(round(value, digits))


def latency_stats(values: Sequence[float]) -> dict[str, float]:
    """지연(ms) 통계 — min · median · mean · p95 · max."""
    return {
        "min": _round(min(values)),
        "median": _round(percentile(values, 0.5)),
        "mean": _round(sum(values) / len(values)),
        "p95": _round(percentile(values, 0.95)),
        "max": _round(max(values)),
    }


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95 % 구간(백분율) — 0/n 에서도 상한을 준다."""
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (
        max(0.0, center - half) * 100.0,
        min(1.0, center + half) * 100.0,
    )


# ── 실험 전체 ────────────────────────────────────────────────────────────────
def _dbc_summary() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for msg in MESSAGES:
        rows.append(
            {
                "name": msg.name,
                "frame_id": msg.frame_id_hex,
                "dlc": msg.dlc,
                "cycle_ms": msg.cycle_ms,
                "timeout_ms": msg.timeout_ms,
                "jitter_limit_ms": msg.jitter_limit_ms,
                "signals": [
                    {
                        "name": sig.name,
                        "start_bit": sig.start_bit,
                        "length": sig.length,
                        "byte_order": sig.byte_order,
                        "signed": sig.signed,
                        "scale": sig.scale,
                        "offset": sig.offset,
                        "min": sig.minimum,
                        "max": sig.maximum,
                        "unit": sig.unit,
                    }
                    for sig in msg.signals
                ],
            }
        )
    return rows


def run_experiment(
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    normal_duration_ms: float = DEFAULT_NORMAL_DURATION_MS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
    fault_duration_ms: float = DEFAULT_FAULT_DURATION_MS,
    onset_ms: float = FAULT_ONSET_MS,
) -> dict[str, Any]:
    """정상 오탐률 + 결함 시나리오 7종을 모두 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    config = MonitorConfig()

    normal_results = [
        run_trial(base_seed + i, normal_duration_ms, None, onset_ms, config)
        for i in range(normal_trials)
    ]
    normal_detections = sum(1 for r in normal_results if r.detected)
    normal_frames_seen = sum(r.frames_seen for r in normal_results)
    normal_frames_valid = sum(r.frames_valid for r in normal_results)
    _, fp_upper = wilson_interval(normal_detections, normal_trials)
    fp_reasons: dict[str, int] = {}
    for r in normal_results:
        if r.reason is not None:
            fp_reasons[r.reason] = fp_reasons.get(r.reason, 0) + 1
    normal_block: dict[str, Any] = {
        "trials": normal_trials,
        "duration_ms": normal_duration_ms,
        "detections": normal_detections,
        "false_positive_rate_pct": _round(
            100.0 * normal_detections / normal_trials, 4
        ),
        "wilson95_upper_pct": _round(fp_upper, 4),
        "frames_checked": normal_frames_seen,
        "frames_valid": normal_frames_valid,
        "false_alarm_reasons": dict(sorted(fp_reasons.items())),
        "signal_noise_lsb_sigma": NOISE_LSB_SIGMA,
        "arrival_jitter_ms": ARRIVAL_JITTER_MS,
    }

    scenario_blocks: dict[str, Any] = {}
    for idx, spec in enumerate(SCENARIOS):
        offset = (idx + 1) * 100_000
        results = [
            run_trial(base_seed + offset + i, fault_duration_ms, spec, onset_ms, config)
            for i in range(fault_trials)
        ]
        detected = [r for r in results if r.detected]
        latencies = [r.latency_ms for r in detected if r.latency_ms is not None]
        cycles = [
            r.cycles_from_onset
            for r in detected
            if r.cycles_from_onset is not None
        ]
        frames = [float(r.frames_from_onset) for r in detected]
        entered = [r.entered_at_ms for r in detected if r.entered_at_ms is not None]
        reason_counts: dict[str, int] = {}
        action_counts: dict[str, int] = {}
        message_counts: dict[str, int] = {}
        command_counts: dict[str, int] = {}
        for r in detected:
            reason_counts[str(r.reason)] = reason_counts.get(str(r.reason), 0) + 1
            action_counts[str(r.action)] = action_counts.get(str(r.action), 0) + 1
            message_counts[str(r.message)] = message_counts.get(str(r.message), 0) + 1
            cmd_key = ",".join(f"{k}={v:g}" for k, v in sorted(r.command.items()))
            command_counts[cmd_key] = command_counts.get(cmd_key, 0) + 1
        msg_def = MESSAGE_BY_NAME[spec.message]
        scenario_blocks[spec.key] = {
            "key": spec.key,
            "title": spec.title,
            "detail": spec.detail,
            "message": spec.message,
            "frame_id": msg_def.frame_id_hex,
            "cycle_ms": msg_def.cycle_ms,
            "timeout_ms": msg_def.timeout_ms,
            "jitter_limit_ms": msg_def.jitter_limit_ms,
            "fault_kind": spec.fault_kind,
            "expected_reason": spec.expected_reason,
            "expected_frames_from_onset": spec.expected_frames_from_onset,
            "nominal_latency_ms": spec.nominal_latency_ms,
            "trials": fault_trials,
            "duration_ms": fault_duration_ms,
            "onset_ms": onset_ms,
            "detected": len(detected),
            "missed": fault_trials - len(detected),
            "detection_rate_pct": _round(100.0 * len(detected) / fault_trials, 4),
            "latency_ms": latency_stats(latencies) if latencies else None,
            "latency_cycles": latency_stats(cycles) if cycles else None,
            "frames_from_onset": {
                "min": int(min(frames)) if frames else None,
                "median": int(round(percentile(frames, 0.5))) if frames else None,
                "max": int(max(frames)) if frames else None,
            },
            "fail_safe_entry": {
                "action": FAILSAFE_ACTION,
                "entered_at_ms": latency_stats(entered) if entered else None,
                "reason_counts": dict(sorted(reason_counts.items())),
                "message_counts": dict(sorted(message_counts.items())),
                "action_counts": dict(sorted(action_counts.items())),
                "command_counts": dict(sorted(command_counts.items())),
            },
        }

    elapsed = time.perf_counter() - started
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/can_fault_injection",
        "title": "차량 SW QA #1: 가상 CAN 신호 결함 주입과 Fail-safe 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "numpy": _numpy_version(),
            "stdlib_only": True,
            "python_can_installed": dbc.python_can_available(),
            "socketcan_tested": False,
        },
        "config": {
            "base_seed": base_seed,
            "fault_onset_ms": onset_ms,
            "normal_trials": normal_trials,
            "normal_duration_ms": normal_duration_ms,
            "fault_trials": fault_trials,
            "fault_duration_ms": fault_duration_ms,
            "noise_lsb_sigma": NOISE_LSB_SIGMA,
            "arrival_jitter_ms": ARRIVAL_JITTER_MS,
            "monitor": {
                "alive_error_limit": config.alive_error_limit,
                "crc_error_limit": config.crc_error_limit,
                "stuck_limit": config.stuck_limit,
                "jitter_error_limit": config.jitter_error_limit,
                "tick_ms": config.tick_ms,
            },
            "crc": {
                "name": dbc.CRC8_NAME,
                "poly": dbc.CRC8_POLY,
                "init": dbc.CRC8_INIT,
                "xorout": dbc.CRC8_XOROUT,
                "check_vector": dbc.CRC8_CHECK_VECTOR.decode(),
                "check_value": dbc.CRC8_CHECK_VALUE,
            },
            "dbc": _dbc_summary(),
        },
        "scenario_order": [s.key for s in SCENARIOS],
        "normal": normal_block,
        "scenarios": scenario_blocks,
        "runtime_sec": _round(elapsed, 2),
    }


def _numpy_version() -> str | None:
    try:
        module = __import__("numpy")
    except ImportError:
        return None
    return str(getattr(module, "__version__", ""))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 CAN 결함 주입 실험")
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
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    normal = payload["normal"]
    print(
        f"normal: {normal['detections']}/{normal['trials']} FP "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) frames {normal['frames_checked']:,}"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        print(
            f"{key:15s} 검출 {scn['detected']}/{scn['trials']} "
            f"({scn['detection_rate_pct']} %) latency 중앙 {lat['median']} ms "
            f"프레임 {scn['frames_from_onset']['median']} "
            f"사유 {scn['fail_safe_entry']['reason_counts']}"
        )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
