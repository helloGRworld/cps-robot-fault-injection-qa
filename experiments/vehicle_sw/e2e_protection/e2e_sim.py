"""차량 SW QA #3 — 가상 AUTOSAR E2E Profile 1·2·5 스타일 종단간 보호 결함 주입 실험.

표준 라이브러리만으로 E2E 보호 프레임(DataID · Alive/Sequence Counter ·
CRC-8/SAE-J1850 · CRC-16/CCITT)을 만들고, 고정 시드로 결함을 주입해 수신측
상태기(OK · REPEATED · WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST)가
얼마나 정확히 잡아내는지 잰다. 실제 차량·ECU·AUTOSAR 스택·ISO 26262 인증과
무관한 합성 시뮬레이션이다.

    · 정상 시퀀스 — P01 · P02 · P05 각 200회 × 400프레임
    · 결함 시나리오 14종 × 200회 — 각 시나리오마다 같은 시드의 정상 대조 200회
      1. single_bit_flip             단일 비트 반전 (P01)
      2. burst_bit_flip              연속 5프레임 비트 반전 (P02)
      3. counter_skip                카운터 +2 건너뜀 (P01)
      4. counter_stuck               카운터 20프레임 동결 (P01)
      5. repeated_frame              직전 프레임 재전송 (P05)
      6. delayed_out_of_order        지연 도착 순서 뒤바뀜 (P05)
      7. dataid_mismatch             DataID 불일치 0x1235 (P02)
      8. silent_loss_beyond_window   13프레임 무음 손실 → delta 14 (P02)
      9. sync_recovery_failure       재시작 뒤 SyncCounterInit 재동기 누락 (P02)
     10. spoofed_crc_wrong_dataid    DataID 0x9999 로 CRC 재계산 (P05)
     11. partial_burst_loss          2프레임 손실 → delta 3 OK_SOME_LOST (P02)
     12. no_new_data_timeout         MaxNoNewOrRepeatedData 15 초과 (P02)
     13. dataid_low_nibble_collision  DataID 하위 니블 충돌 — 미탐 한계 (P01)
     14. crc_check_skipped           수신기 CRC 검사 누락 — 미탐 한계 (P05)

    python3 experiments/vehicle_sw/e2e_protection/e2e_sim.py \\
        --json reports/vehicle-sw-e2e03/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.e2e_protection import e2e_profiles as P
from experiments.vehicle_sw.e2e_protection.e2e_profiles import (
    ANOMALY_STATUSES,
    PROFILE_P01,
    PROFILE_P02,
    PROFILE_P05,
    PROFILES,
    SCENARIO_BY_KEY,
    SCENARIOS,
    E2eProfile,
    E2eReceiver,
    E2eStatus,
    ReceiverFaults,
    ScenarioSpec,
    SplitMix64,
    TrialTrace,
    protect,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261227
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200
FRAME_PERIOD_MS = 10.0
NORMAL_FRAMES = 400
FAULT_FRAMES = 60
ARRIVAL_JITTER_MS = 0.5
DELAYED_FRAME_INDEX = 6
DELAYED_ARRIVAL_MS = 95.0
RESET_AT_MS = 95.0
BURST_FRAMES = 5
STUCK_FRAMES = 20
SILENT_LOSS_FRAMES = 13
PARTIAL_LOSS_FRAMES = 2
NO_NEW_FRAMES = 20

_MASK64 = (1 << 64) - 1


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    """스트림·시행마다 독립적인 64비트 시드."""
    mixed = (
        base_seed * 0x9E3779B1
        + stream_id * 0x85EBCA77
        + trial * 0xC2B2AE3D
        + 0x27D4EB2F
    )
    return mixed & _MASK64


def _build_fault_stream(
    profile: E2eProfile,
    spec: ScenarioSpec,
    rng: SplitMix64,
) -> tuple[list[tuple[float, bytes]], list[float]]:
    """결함 시나리오의 프레임 도착 스트림을 만든다.

    반환: (도착 이벤트 목록, 수신기 재시작 시각 목록)
    """
    key = spec.key
    if key not in SCENARIO_BY_KEY:
        raise ValueError(f"unknown scenario key: {key}")
    onset = spec.onset_frame
    events: list[tuple[float, bytes]] = []
    resets: list[float] = []
    prev_data: bytes | None = None

    for i in range(FAULT_FRAMES):
        counter = i % profile.counter_mod
        data = rng.randbytes(profile.data_length)
        data_id: int | None = None
        arrival = i * FRAME_PERIOD_MS + rng.uniform(0.0, ARRIVAL_JITTER_MS)
        drop = False
        wire_flips: list[int] = []

        if key == "single_bit_flip" and i == onset:
            wire_flips.append(rng.randint(0, profile.data_length * 8 - 1))
        elif key == "burst_bit_flip" and onset <= i < onset + BURST_FRAMES:
            wire_flips.append(rng.randint(0, profile.data_length * 8 - 1))
            if rng.randint(0, 1) == 1:
                wire_flips.append(rng.randint(0, profile.data_length * 8 - 1))
        elif key == "counter_skip" and i >= onset:
            counter = (i + 2) % profile.counter_mod
        elif key == "counter_stuck" and i >= onset:
            counter = (onset - 1) % profile.counter_mod
        elif key == "repeated_frame" and i == onset and prev_data is not None:
            counter = (onset - 1) % profile.counter_mod
            data = prev_data
        elif key == "delayed_out_of_order" and i == DELAYED_FRAME_INDEX:
            arrival = DELAYED_ARRIVAL_MS + rng.uniform(0.0, ARRIVAL_JITTER_MS)
        elif key == "dataid_mismatch" and i == onset:
            data_id = 0x1235
        elif (
            key == "silent_loss_beyond_window"
            and onset <= i < onset + SILENT_LOSS_FRAMES
        ):
            drop = True
        elif key == "sync_recovery_failure":
            if i == onset:
                resets.append(RESET_AT_MS)
            if i >= onset:
                counter = (i - onset) % profile.counter_mod
        elif key == "spoofed_crc_wrong_dataid" and i == onset:
            data_id = 0x9999
        elif key == "partial_burst_loss" and onset <= i < onset + PARTIAL_LOSS_FRAMES:
            drop = True
        elif key == "no_new_data_timeout" and onset <= i < onset + NO_NEW_FRAMES:
            counter = (onset - 1) % profile.counter_mod
        elif key == "dataid_low_nibble_collision" and i == onset:
            data_id = 0x0042
        elif key == "crc_check_skipped" and i == onset:
            wire_flips.append(rng.randint(0, profile.data_length * 8 - 1))

        prev_data = data
        if drop:
            continue
        frame = protect(profile, counter, data, data_id=data_id)
        if wire_flips:
            buf = bytearray(frame)
            for bit_index in wire_flips:
                buf[1 + bit_index // 8] ^= 1 << (bit_index % 8)
            frame = bytes(buf)
        events.append((arrival, frame))
    return events, resets


def _build_control_stream(
    profile: E2eProfile,
    spec: ScenarioSpec,
    rng: SplitMix64,
) -> tuple[list[tuple[float, bytes]], list[float]]:
    """같은 시드의 정상 대조 스트림 — 재시작 셋업만 남기고 결함은 끈다."""
    if spec.key == "sync_recovery_failure":
        return _build_fault_stream(profile, spec, rng)
    events: list[tuple[float, bytes]] = []
    for i in range(FAULT_FRAMES):
        counter = i % profile.counter_mod
        data = rng.randbytes(profile.data_length)
        arrival = i * FRAME_PERIOD_MS + rng.uniform(0.0, ARRIVAL_JITTER_MS)
        events.append((arrival, protect(profile, counter, data)))
    return events, []


def _scenario_faults(spec: ScenarioSpec) -> ReceiverFaults:
    if spec.key == "sync_recovery_failure":
        return ReceiverFaults(skip_resync=True)
    if spec.key == "crc_check_skipped":
        return ReceiverFaults(skip_crc_check=True)
    return ReceiverFaults()


def _run_trace(
    profile: E2eProfile,
    events: Sequence[tuple[float, bytes]],
    resets: Sequence[float],
    faults: ReceiverFaults,
) -> TrialTrace:
    """도착 순서대로 수신기에 넣고 상태 기록을 돌려준다."""
    receiver = E2eReceiver(profile, faults)
    pending = sorted(resets)
    trace = TrialTrace()
    ordered = sorted(events, key=lambda item: item[0])
    for t_ms, frame in ordered:
        while pending and pending[0] <= t_ms:
            receiver.reset()
            pending.pop(0)
        result = receiver.check(frame)
        trace.frames += 1
        trace.statuses[result.status.value] += 1
        trace.reasons[result.reason] += 1
        trace.events.append((t_ms, result.status.value, result.reason))
        if (
            result.status in ANOMALY_STATUSES
            and trace.first_anomaly_ms is None
        ):
            trace.first_anomaly_ms = t_ms
            trace.first_anomaly_status = result.status.value
            trace.first_anomaly_reason = result.reason
    return trace


def _normal_stream(profile: E2eProfile, rng: SplitMix64) -> list[tuple[float, bytes]]:
    """정상 송신 스트림 — 카운터 0 부터 1씩 증가(랩 포함), 데이터는 매 프레임 무작위."""
    events: list[tuple[float, bytes]] = []
    for i in range(NORMAL_FRAMES):
        counter = i % profile.counter_mod
        data = rng.randbytes(profile.data_length)
        arrival = i * FRAME_PERIOD_MS + rng.uniform(0.0, ARRIVAL_JITTER_MS)
        events.append((arrival, protect(profile, counter, data)))
    return events


# ── 정상 대조 ────────────────────────────────────────────────────────────────
def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    profiles: dict[str, Any] = {}
    total_anomalies = 0
    total_frames = 0
    total_wraps = 0
    status_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    for stream_id, name in enumerate(("P01", "P02", "P05"), start=1):
        profile = PROFILES[name]
        anomalies = 0
        frames = 0
        wraps = normal_trials * ((NORMAL_FRAMES - 1) // profile.counter_mod)
        scount: Counter[str] = Counter()
        rcount: Counter[str] = Counter()
        max_delta_seen = 0
        for trial in range(normal_trials):
            rng = SplitMix64(_trial_seed(base_seed, stream_id, trial))
            events = _normal_stream(profile, rng)
            receiver = E2eReceiver(profile)
            for _, frame in events:
                result = receiver.check(frame)
                frames += 1
                scount[result.status.value] += 1
                rcount[result.reason] += 1
                if result.status in ANOMALY_STATUSES:
                    anomalies += 1
                if result.delta is not None and result.status in {
                    E2eStatus.OK,
                    E2eStatus.REPEATED,
                }:
                    max_delta_seen = max(max_delta_seen, result.delta)
        profiles[name] = {
            "trials": normal_trials,
            "frames_per_trial": NORMAL_FRAMES,
            "frames": frames,
            "anomalies": anomalies,
            "false_positive_rate_pct": round(100.0 * anomalies / max(1, frames), 4),
            "counter_mod": profile.counter_mod,
            "counter_wraps": wraps,
            "max_ok_delta": max_delta_seen,
            "status_counts": dict(sorted(scount.items())),
            "reason_counts": dict(sorted(rcount.items())),
        }
        total_anomalies += anomalies
        total_frames += frames
        total_wraps += wraps
        status_counts.update(scount)
        reason_counts.update(rcount)
    trials_total = normal_trials * 3
    return {
        "trials_per_profile": normal_trials,
        "trials": trials_total,
        "profiles": profiles,
        "profile_order": ["P01", "P02", "P05"],
        "frames_per_trial": NORMAL_FRAMES,
        "frames_total": total_frames,
        "counter_wraps": total_wraps,
        "anomalies": total_anomalies,
        "false_positive_rate_pct": round(
            100.0 * total_anomalies / max(1, trials_total), 4
        ),
        "wilson95_upper_pct": round(
            P.wilson_upper_pct(total_anomalies, trials_total), 4
        ),
        "crc_pass_pct": 100.0 if total_anomalies == 0 else None,
        "status_counts": dict(sorted(status_counts.items())),
        "reason_counts": dict(sorted(reason_counts.items())),
    }


# ── 결함 시나리오 ────────────────────────────────────────────────────────────
def _latency_stats(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(P.median(ordered), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
        "p05": round(P.percentile(ordered, 0.05), 3),
        "p95": round(P.percentile(ordered, 0.95), 3),
    }


@dataclass
class ScenarioResult:
    key: str
    trials: int
    detected: int
    latency_ms: list[float]
    control_false_alarms: int
    first_status_counts: Counter[str]
    first_reason_counts: Counter[str]
    extra_ms: list[float]

    def to_dict(self, spec: ScenarioSpec) -> dict[str, Any]:
        detected_rate = round(100.0 * self.detected / max(1, self.trials), 4)
        return {
            "key": spec.key,
            "title": spec.title,
            "profile": spec.profile_name,
            "fault_kind": spec.fault_kind,
            "fault_description": spec.fault_description,
            "expected_status": spec.expected_status,
            "expected_reason": spec.expected_reason,
            "detection": spec.detection,
            "limitation": spec.limitation,
            "detail": spec.detail,
            "onset_frame": spec.onset_frame,
            "onset_ms": round(spec.onset_frame * FRAME_PERIOD_MS, 1),
            "trials": self.trials,
            "detected": self.detected,
            "detection_rate_pct": detected_rate,
            "control_trials": self.trials,
            "control_false_alarms": self.control_false_alarms,
            "latency_ms": _latency_stats(self.latency_ms)
            if spec.detection == "detected"
            else None,
            "late_ms": _latency_stats(self.extra_ms),
            "first_status_counts": dict(sorted(self.first_status_counts.items())),
            "first_reason_counts": dict(sorted(self.first_reason_counts.items())),
        }


def _scenario_block(
    spec: ScenarioSpec, index: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    profile = PROFILES[spec.profile_name]
    fault_stream_id = 100 + index * 2
    control_stream_id = 100 + index * 2 + 1
    faults = _scenario_faults(spec)
    onset_ms = spec.onset_frame * FRAME_PERIOD_MS
    result = ScenarioResult(
        key=spec.key,
        trials=fault_trials,
        detected=0,
        latency_ms=[],
        control_false_alarms=0,
        first_status_counts=Counter(),
        first_reason_counts=Counter(),
        extra_ms=[],
    )
    for trial in range(fault_trials):
        rng = SplitMix64(_trial_seed(base_seed, fault_stream_id, trial))
        events, resets = _build_fault_stream(profile, spec, rng)
        trace = _run_trace(profile, events, resets, faults)
        if trace.first_anomaly_ms is not None:
            result.detected += 1
            result.latency_ms.append(trace.first_anomaly_ms - onset_ms)
            if trace.first_anomaly_status is not None:
                result.first_status_counts[trace.first_anomaly_status] += 1
            if trace.first_anomaly_reason is not None:
                result.first_reason_counts[trace.first_anomaly_reason] += 1
        if spec.key == "no_new_data_timeout":
            for t_ms, _, reason in trace.events:
                if reason == "max_no_new_or_repeated_exceeded":
                    result.extra_ms.append(t_ms - onset_ms)
                    break
        # 같은 시드의 정상 대조 — 결함만 끈다(재시작·재동기는 정상 수신기로).
        rng_c = SplitMix64(_trial_seed(base_seed, control_stream_id, trial))
        events_c, resets_c = _build_control_stream(profile, spec, rng_c)
        trace_c = _run_trace(profile, events_c, resets_c, ReceiverFaults())
        anomalies = sum(
            int(count)
            for status, count in trace_c.statuses.items()
            if status in ANOMALY_STATUSES
        )
        result.control_false_alarms += anomalies
    return result.to_dict(spec)


# ── 벡터·설정 ────────────────────────────────────────────────────────────────
def _vectors() -> dict[str, Any]:
    p01 = PROFILE_P01
    p02 = PROFILE_P02
    p05 = PROFILE_P05
    d01 = bytes(range(p01.data_length))
    d02 = bytes(range(p02.data_length))
    d05 = bytes(range(p05.data_length))
    f01 = protect(p01, 5, d01)
    f02 = protect(p02, 7, d02)
    f05 = protect(p05, 9, d05)
    f01_collision = protect(p01, 5, d01, data_id=0x0042)
    f01_mismatch = protect(p01, 5, d01, data_id=0x0013)
    return {
        "crc8_123456789": f"{P.crc8_sae_j1850(b'123456789'):02X}",
        "crc16_123456789": f"{P.crc16_ccitt_false(b'123456789'):04X}",
        "p01_frame_hex": f01.hex().upper(),
        "p01_frame_len": len(f01),
        "p01_crc": f"{f01[-1]:02X}",
        "p02_frame_hex": f02.hex().upper(),
        "p02_frame_len": len(f02),
        "p02_crc": f"{f02[-1]:02X}",
        "p05_frame_hex": f05.hex().upper(),
        "p05_frame_len": len(f05),
        "p05_crc": f"{int.from_bytes(f05[-2:], 'big'):04X}",
        "p01_low_nibble_collision_hex": f01_collision.hex().upper(),
        "p01_mismatch_hex": f01_mismatch.hex().upper(),
        "p01_low_nibble_collision_same": f01_collision == f01,
        "p01_mismatch_differs": f01_mismatch != f01,
    }


def _profile_config(profile: E2eProfile) -> dict[str, Any]:
    return {
        "name": profile.name,
        "number": profile.number,
        "data_id": f"0x{profile.data_id:04X}",
        "data_length": profile.data_length,
        "max_delta_counter": profile.max_delta_counter,
        "sync_counter_init": profile.sync_counter_init,
        "window_size": profile.window_size,
        "max_no_new_or_repeated_data": profile.max_no_new_or_repeated_data,
        "offset": profile.offset,
        "counter_mod": profile.counter_mod,
        "crc": profile.crc_name,
        "crc_bits": 16 if profile.number == 5 else 8,
        "frame_length": profile.frame_length,
    }


def _status_catalog() -> list[dict[str, str]]:
    return [
        {"status": E2eStatus.INITIAL.value, "meaning": "초기 — 아직 유효 프레임 없음"},
        {
            "status": E2eStatus.OK.value,
            "meaning": "카운터 delta 1(또는 재동기 후 첫 프레임)",
        },
        {
            "status": E2eStatus.REPEATED.value,
            "meaning": "카운터 delta 0 — 같은 카운터 반복",
        },
        {
            "status": E2eStatus.WRONG_SEQUENCE.value,
            "meaning": "카운터 delta > MaxDeltaCounter 또는 재동기 불일치",
        },
        {
            "status": E2eStatus.ERROR.value,
            "meaning": "CRC 불일치 · 길이 오류 · 새 데이터 없음 초과",
        },
        {
            "status": E2eStatus.OK_SOME_LOST.value,
            "meaning": "P02 — 1 < delta ≤ MaxDeltaCounter(일부 프레임 손실)",
        },
    ]


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 대조와 결함 시나리오 14종을 모두 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(spec, index, fault_trials, base_seed)
    elapsed = time.perf_counter() - started

    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    detected_scenarios = [
        spec.key for spec in SCENARIOS if spec.detection == "detected"
    ]
    limitation_scenarios = [
        spec.key for spec in SCENARIOS if spec.detection == "limitation"
    ]
    total_detected = sum(int(scn["detected"]) for scn in scenarios.values())
    total_trials = len(SCENARIOS) * fault_trials
    total_control = sum(int(scn["control_false_alarms"]) for scn in scenarios.values())
    detected_trials_all = sum(
        int(scenarios[key]["trials"]) for key in detected_scenarios
    )
    detected_hits_all = sum(
        int(scenarios[key]["detected"]) for key in detected_scenarios
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/e2e_protection",
        "title": "차량 SW QA #3: 가상 AUTOSAR E2E Profile 1·2·5 종단간 보호 검증과 "
        "결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": {
            "base_seed": base_seed,
            "normal_trials": normal_trials,
            "fault_trials": fault_trials,
            "frame_period_ms": FRAME_PERIOD_MS,
            "normal_frames": NORMAL_FRAMES,
            "fault_frames": FAULT_FRAMES,
            "onset_frame": SCENARIOS[0].onset_frame,
            "arrival_jitter_ms": ARRIVAL_JITTER_MS,
            "delayed_frame_index": DELAYED_FRAME_INDEX,
            "delayed_arrival_ms": DELAYED_ARRIVAL_MS,
            "reset_at_ms": RESET_AT_MS,
            "burst_frames": BURST_FRAMES,
            "stuck_frames": STUCK_FRAMES,
            "silent_loss_frames": SILENT_LOSS_FRAMES,
            "partial_loss_frames": PARTIAL_LOSS_FRAMES,
            "no_new_frames": NO_NEW_FRAMES,
            "profiles": {name: _profile_config(p) for name, p in PROFILES.items()},
        },
        "vectors": _vectors(),
        "status_catalog": _status_catalog(),
        "normal": normal,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_trials,
            "detected": total_detected,
            "detected_scenarios": len(detected_scenarios),
            "limitation_scenarios": len(limitation_scenarios),
            "limitation_keys": limitation_scenarios,
            "detected_only_trials": detected_trials_all,
            "detected_only_hits": detected_hits_all,
            "detected_only_rate_pct": round(
                100.0 * detected_hits_all / max(1, detected_trials_all), 4
            ),
            "control_trials": total_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_anomalies": int(normal["anomalies"]),
            "normal_frames": int(normal["frames_total"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 E2E 보호 결함 주입 실험")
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
        f"normal: 이상 {normal['anomalies']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) 프레임 {normal['frames_total']:,}"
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
            f"{key:28s} 검출 {scn['detected']:>3}/{scn['trials']} "
            f"지연 {lat_text} 대조 오탐 {scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['fault_scenarios']}종 × {args.fault_trials}회 = "
        f"{totals['detected']}/{totals['fault_trials']} 검출 "
        f"(검출 대상 {totals['detected_only_hits']}/{totals['detected_only_trials']} "
        f"{totals['detected_only_rate_pct']} %) · 대조 오탐 "
        f"{totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
