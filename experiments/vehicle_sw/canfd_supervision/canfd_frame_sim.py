"""차량 SW QA #31 — CAN FD 프레임 감독 결함 주입 시뮬레이션.

4개 합성 메시지(0x210·0x221·0x232·0x243)가 100 ms 격자 24스텝(2,400 ms) 타임라인에
주기적으로 송신된다. 6~16스텝(600~1,700 ms) 결함 창에서 결함 15종 + 의도된 한계 1종을
메시지별로 주입하고, 수신 감독기(FrameSupervisor)의 탐지·복구 시각과 사유를 잰다.
정상 3갈래 · 같은 시드 정상 대조 · 고정 벡터를 함께 만든다.

    python3 experiments/vehicle_sw/canfd_supervision/canfd_frame_sim.py \\
        --json reports/vehicle-sw-canfd31/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import platform
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.canfd_supervision import canfd_frame_model as MD

BASE_SEED = 20270102
DEFAULT_TRIALS = 200
TICK_MS = 100
N_TICKS = 24
FAULT_START_TICK = 6
FAULT_END_TICK = 17
RESET_TICK = 18
LATCH_MS = 300.0
FAULT_START_MS = FAULT_START_TICK * TICK_MS

# 정상 3갈래 — 전체 순환 · CRC-17 경계(≤16바이트) · CRC-21 + 패딩(>16바이트).
NORMAL_BRANCHES: dict[str, tuple[int, ...] | None] = {
    "full_cycle": None,
    "crc17_boundary": (0x210, 0x221),
    "crc21_padding": (0x232, 0x243),
}


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 1종 — 대상 메시지·주입 방식·기대 1차 사유."""

    key: str
    fault: str
    target_id: int
    expect_primary: str
    group: str
    description: str
    is_limit: bool = False


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "crc17_corrupt",
        "crc_flip",
        0x221,
        "CRC_MISMATCH",
        "crc",
        "CRC-17 1비트 반전(전송 중)",
    ),
    ScenarioSpec(
        "crc21_corrupt",
        "crc_flip",
        0x232,
        "CRC_MISMATCH",
        "crc",
        "CRC-21 1비트 반전(전송 중)",
    ),
    ScenarioSpec(
        "crc_poly_wrong",
        "crc_poly_wrong",
        0x232,
        "CRC_MISMATCH",
        "crc",
        "24바이트 프레임에 CRC-17 다항식 사용",
    ),
    ScenarioSpec(
        "crc_width_short",
        "crc_width_short",
        0x232,
        "FORM_ERROR",
        "crc",
        "24바이트 프레임에 17비트 CRC 필드",
    ),
    ScenarioSpec(
        "stuff_count_off",
        "stuff_count_delta",
        0x221,
        "STUFF_COUNT_MISMATCH",
        "stuffing",
        "송신측 스터프 카운트 +1 오계수",
    ),
    ScenarioSpec(
        "stuff_count_parity",
        "parity_flip",
        0x232,
        "STUFF_PARITY_ERROR",
        "stuffing",
        "스터프 카운트 패리티 비트 반전",
    ),
    ScenarioSpec(
        "stuff_bit_wrong",
        "stuff_flip",
        0x243,
        "STUFF_ERROR",
        "stuffing",
        "동적 스터프 비트 1개 극성 반전(6연속)",
    ),
    ScenarioSpec(
        "fixed_stuff_flip",
        "fsb_flip",
        0x221,
        "FIXED_STUFF_ERROR",
        "stuffing",
        "CRC 필드 고정 스터프 비트 반전",
    ),
    ScenarioSpec(
        "brs_lost",
        "brs_lost",
        0x243,
        "BRS_MISMATCH",
        "control",
        "32바이트 프레임 BRS=0(가변 속도 미전환)",
    ),
    ScenarioSpec(
        "brs_unexpected",
        "brs_unexpected",
        0x210,
        "BRS_MISMATCH",
        "control",
        "8바이트 프레임 BRS=1(불필요한 전환)",
    ),
    ScenarioSpec(
        "esi_missed_passive",
        "esi_missed_passive",
        0x232,
        "ESI_MISMATCH",
        "control",
        "노드 B error passive 뒤 ESI=0 고정",
    ),
    ScenarioSpec(
        "esi_false_passive",
        "esi_false_passive",
        0x210,
        "ESI_MISMATCH",
        "control",
        "error active 노드 A 가 ESI=1",
    ),
    ScenarioSpec(
        "dlc_understate",
        "dlc_understate",
        0x243,
        "DLC_MISMATCH",
        "length",
        "30바이트 페이로드에 DLC=12(24바이트)",
    ),
    ScenarioSpec(
        "padding_byte_wrong",
        "padding_wrong",
        0x221,
        "PADDING_ERROR",
        "length",
        "13바이트 페이로드의 패딩 3바이트를 0x00 으로",
    ),
    ScenarioSpec(
        "counter_stuck",
        "counter_stuck",
        0x232,
        "COUNTER_ERROR",
        "length",
        "롤링 카운터 결함 창 내내 같은 값으로 고정",
    ),
)

LIMIT_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "payload_out_of_range",
        "payload_range",
        0x243,
        "",
        "limit",
        "CRC 가 유효한 범위 초과 신호값(프레임 계층 미관찰)",
        is_limit=True,
    ),
)


def _apply_fault(
    spec: ScenarioSpec,
    cfg: MD.MessageConfig,
    payload: list[int],
    counter: int,
    kwargs: dict[str, Any],
    tick: int,
    frozen: dict[str, int],
) -> list[int]:
    """결함 창에서 대상 프레임에 주입 손잡이를 채운다(페이로드 수정이 있으면 반환)."""
    fault = spec.fault
    if fault == "crc_flip":
        kwargs["crc_flip_index"] = 5 if cfg.crc_width == 17 else 9
    elif fault == "crc_poly_wrong":
        kwargs["crc_poly"] = MD.CRC_POLY[17]
    elif fault == "crc_width_short":
        kwargs["crc_width"] = 17
    elif fault == "stuff_count_delta":
        kwargs["stuff_count_delta"] = 1
    elif fault == "parity_flip":
        kwargs["parity_flip"] = True
    elif fault == "stuff_flip":
        kwargs["stuff_flip_index"] = 0
    elif fault == "fsb_flip":
        kwargs["fixed_stuff_flip_index"] = 2
    elif fault == "brs_lost":
        kwargs["brs"] = 0
    elif fault == "brs_unexpected":
        kwargs["brs"] = 1
    elif fault == "esi_false_passive":
        kwargs["esi"] = 1
    elif fault == "dlc_understate":
        kwargs["dlc"] = 12
    elif fault == "padding_wrong":
        kwargs["pad_byte"] = 0x00
    elif fault == "counter_stuck":
        if "value" not in frozen:
            frozen["value"] = (counter - 1) & 0xFF
        payload[0] = frozen["value"]
    elif fault == "payload_range":
        payload[1] = 0xFF
        payload[2] = 0xFF
    return payload


def _make_run_state(seed: int) -> tuple[dict[int, list[int]], dict[int, int]]:
    """시행 시드로 메시지별 기저 바이트와 시작 카운터를 만든다."""
    bases: dict[int, list[int]] = {}
    counters: dict[int, int] = {}
    for index, cfg in enumerate(MD.MESSAGES):
        basis_rng = MD.SplitMix64(MD.seed_for(seed, 10 + index))
        bases[cfg.can_id] = [
            basis_rng.next_u64() & 0xFF for _ in range(cfg.payload_len)
        ]
        counter_rng = MD.SplitMix64(MD.seed_for(seed, 20 + index))
        counters[cfg.can_id] = counter_rng.next_u64() & 0xFF
    return bases, counters


def _run_timeline(
    seed: int,
    spec: ScenarioSpec | None = None,
    *,
    branch_ids: tuple[int, ...] | None = None,
    fault_enabled: bool = True,
) -> dict[str, Any]:
    """타임라인 1회 — 프레임을 만들고 감독기로 검사해 탐지·복구를 정리한다."""
    bases, counters = _make_run_state(seed)
    jitter_rng = MD.SplitMix64(MD.seed_for(seed, 30))
    supervisor = MD.FrameSupervisor()
    sender_tec: dict[str, int] = {"A": 0, "B": 0}
    ids = tuple(cfg.can_id for cfg in MD.MESSAGES) if branch_ids is None else branch_ids
    frames = 0
    frame_log: list[tuple[float, bool]] = []
    violations: list[dict[str, Any]] = []
    reason_counts: Counter[str] = Counter()
    primary_counts: Counter[str] = Counter()
    message_frames: Counter[int] = Counter()
    message_violations: Counter[int] = Counter()
    max_duration = 0.0
    max_tec = 0
    frozen: dict[str, int] = {}
    for tick in range(N_TICKS):
        t0 = tick * TICK_MS
        if tick == RESET_TICK:
            supervisor.reset_tec()
            sender_tec["A"] = 0
            sender_tec["B"] = 0
        due: list[tuple[float, MD.MessageConfig]] = []
        for cfg in MD.MESSAGES:
            if cfg.can_id not in ids:
                continue
            for offset in cfg.offsets_ms:
                jitter = (jitter_rng.next_u64() % 900) / 1000.0
                due.append((t0 + offset + jitter, cfg))
        due.sort(key=lambda item: item[0])
        in_window = (
            fault_enabled
            and spec is not None
            and FAULT_START_TICK <= tick < FAULT_END_TICK
        )
        for start_ms, cfg in due:
            counter = counters[cfg.can_id]
            counters[cfg.can_id] = (counter + 1) & 0xFF
            payload = MD.make_payload(cfg.can_id, counter, bases[cfg.can_id])
            esi = 1 if sender_tec[cfg.node] > MD.ERROR_PASSIVE_TEC else 0
            kwargs: dict[str, Any] = {"esi": esi}
            if in_window and spec is not None:
                if spec.fault == "esi_missed_passive":
                    if tick < 14:
                        if cfg.can_id in (0x232, 0x243):
                            kwargs["crc_flip_index"] = 4
                    elif cfg.can_id == 0x243:
                        kwargs["crc_flip_index"] = 4
                    elif cfg.can_id == 0x232:
                        kwargs["esi"] = 0
                elif cfg.can_id == spec.target_id:
                    payload = _apply_fault(
                        spec, cfg, payload, counter, kwargs, tick, frozen
                    )
            bits = MD.encode_frame(cfg, payload, **kwargs)
            check = supervisor.check(bits, start_ms)
            end_ms = round(start_ms + check.duration_us / 1000.0, 3)
            frames += 1
            message_frames[cfg.can_id] += 1
            max_duration = max(max_duration, check.duration_us)
            max_tec = max(max_tec, max(supervisor.tec.values()))
            if check.bus_error:
                sender_tec[cfg.node] = min(255, sender_tec[cfg.node] + MD.TEC_STEP_UP)
            elif sender_tec[cfg.node] > 0:
                sender_tec[cfg.node] -= 1
            frame_log.append((end_ms, check.ok))
            if not check.ok:
                violations.append({
                    "t": end_ms,
                    "tick": tick,
                    "id": cfg.can_id,
                    "primary": check.primary,
                    "reasons": list(check.reasons),
                })
                reason_counts.update(check.reasons)
                primary_counts.update([check.primary])
                message_violations[cfg.can_id] += 1
    expect = "" if spec is None else spec.expect_primary
    expected_times = [v["t"] for v in violations if expect and expect in v["reasons"]]
    last_ms = violations[-1]["t"] if violations else None
    recovery_ms = None
    if last_ms is not None:
        deadline = last_ms + LATCH_MS
        for end_ms, ok in frame_log:
            if ok and end_ms >= deadline:
                recovery_ms = end_ms
                break
    return {
        "frames": frames,
        "violations": len(violations),
        "detected": bool(expected_times),
        "first_ms": violations[0]["t"] if violations else None,
        "expected_ms": min(expected_times) if expected_times else None,
        "last_ms": last_ms,
        "recovery_ms": recovery_ms,
        "reason_counts": dict(sorted(reason_counts.items())),
        "primary_counts": dict(sorted(primary_counts.items())),
        "message_frames": {f"0x{k:03X}": v for k, v in sorted(message_frames.items())},
        "message_violations": {
            f"0x{k:03X}": v for k, v in sorted(message_violations.items())
        },
        "max_duration_us": round(max_duration, 3),
        "max_tec": max_tec,
    }


def _stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {
        "min": round(min(values), 3),
        "median": round(statistics.median(values), 3),
        "max": round(max(values), 3),
        "mean": round(statistics.fmean(values), 3),
    }


def _aggregate(
    runs: Sequence[dict[str, Any]], spec: ScenarioSpec | None
) -> dict[str, Any]:
    total = len(runs)
    detected = sum(1 for r in runs if r["detected"])
    with_violation = sum(1 for r in runs if r["violations"] > 0)
    first = [r["first_ms"] for r in runs if r["first_ms"] is not None]
    expected = [r["expected_ms"] for r in runs if r["expected_ms"] is not None]
    last = [r["last_ms"] for r in runs if r["last_ms"] is not None]
    recovery = [r["recovery_ms"] for r in runs if r["recovery_ms"] is not None]
    frames = sum(r["frames"] for r in runs)
    violations = sum(r["violations"] for r in runs)
    reasons: Counter[str] = Counter()
    primaries: Counter[str] = Counter()
    per_message_frames: Counter[str] = Counter()
    per_message_violations: Counter[str] = Counter()
    max_tec = 0
    for r in runs:
        reasons.update(r["reason_counts"])
        primaries.update(r["primary_counts"])
        per_message_frames.update(r["message_frames"])
        per_message_violations.update(r["message_violations"])
        max_tec = max(max_tec, r["max_tec"])
    lo, hi = MD.wilson_interval_pct(detected, total)
    delay = None
    if expected and spec is not None:
        delay_values = [
            round(r["expected_ms"] - FAULT_START_MS, 3)
            for r in runs
            if r["expected_ms"] is not None
        ]
        delay = _stats(delay_values)
    return {
        "key": "" if spec is None else spec.key,
        "attempts": total,
        "detected": detected,
        "detection_pct": round(100.0 * detected / total, 4) if total else 0.0,
        "wilson_pct": [lo, hi],
        "with_violation": with_violation,
        "frames": frames,
        "violations": violations,
        "expected_primary": "" if spec is None else spec.expect_primary,
        "first_ms": _stats([float(v) for v in first]),
        "expected_ms": _stats([float(v) for v in expected]),
        "last_ms": _stats([float(v) for v in last]),
        "recovery_ms": _stats([float(v) for v in recovery]),
        "detect_delay_ms": delay,
        "reason_counts": dict(sorted(reasons.items())),
        "primary_counts": dict(sorted(primaries.items())),
        "message_frames": dict(sorted(per_message_frames.items())),
        "message_violations": dict(sorted(per_message_violations.items())),
        "max_tec": max_tec,
    }


def _fixed_vectors() -> dict[str, Any]:
    """고정 벡터 — 메시지별 정상 프레임 1개(고정 페이로드)와 CRC·스터프·시간."""
    vectors: dict[str, Any] = {}
    for index, cfg in enumerate(MD.MESSAGES):
        payload = [((index + 1) * 17 + k * 29) & 0xFF for k in range(cfg.payload_len)]
        payload[0] = 0x10 + index
        bits = MD.encode_frame(cfg, payload, esi=0)
        parsed = MD.parse_frame(bits)
        digest = hashlib.sha256(bytes(bits)).hexdigest()[:16]
        sc = MD.stuff_count_bits(parsed.stuff_count_actual)
        vectors[cfg.name] = {
            "can_id": f"0x{cfg.can_id:03X}",
            "payload_hex": bytes(payload).hex().upper(),
            "dlc": cfg.dlc,
            "data_len": MD.DLC_TO_LEN[cfg.dlc],
            "brs": cfg.brs,
            "crc_width": cfg.crc_width,
            "crc_hex": f"0x{parsed.crc_received:05X}",
            "crc_calc_hex": f"0x{parsed.crc_calc:05X}",
            "stuff_count": parsed.stuff_count_actual,
            "stuff_count_mod8": parsed.stuff_count_actual % 8,
            "stuff_count_bits": "".join(str(b) for b in sc),
            "stuff_count_field": parsed.stuff_count_field,
            "bit_count": parsed.bit_count,
            "duration_us": round(parsed.duration_us, 3),
            "bits_sha256_16": digest,
            "ok": parsed.stuff_ok
            and parsed.form_ok
            and parsed.fsb_ok
            and parsed.parity_ok
            and parsed.stuff_count_ok
            and parsed.crc_ok,
        }
    return vectors


def _constants() -> dict[str, Any]:
    return {
        "dlc_to_len": list(MD.DLC_TO_LEN),
        "crc_poly": {str(k): v for k, v in MD.CRC_POLY.items()},
        "crc_init": {str(k): v for k, v in MD.CRC_INIT.items()},
        "pad_byte": MD.PAD_BYTE,
        "nominal_bit_us": MD.NOMINAL_BIT_US,
        "data_bit_us": MD.DATA_BIT_US,
        "tail_bits": "".join(str(b) for b in MD.TAIL_BITS),
        "error_passive_tec": MD.ERROR_PASSIVE_TEC,
        "tec_step_up": MD.TEC_STEP_UP,
        "reason_priority": list(MD.REASON_PRIORITY),
    }


def _configs() -> list[dict[str, Any]]:
    return [
        {
            "name": cfg.name,
            "can_id": f"0x{cfg.can_id:03X}",
            "node": cfg.node,
            "period_ms": cfg.period_ms,
            "offsets_ms": list(cfg.offsets_ms),
            "payload_len": cfg.payload_len,
            "dlc": cfg.dlc,
            "data_len": MD.DLC_TO_LEN[cfg.dlc],
            "pad_len": MD.DLC_TO_LEN[cfg.dlc] - cfg.payload_len,
            "brs": cfg.brs,
            "crc_width": cfg.crc_width,
            "max_frame_us": cfg.max_frame_us,
        }
        for cfg in MD.MESSAGES
    ]


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    seed: int = BASE_SEED,
    *,
    normal_trials: int | None = None,
) -> dict[str, Any]:
    """전체 실험 — 정상 3갈래 · 결함 15종 · 한계 1종 · 같은 시드 대조."""
    started = time.time()
    n_normal = trials if normal_trials is None else normal_trials
    normal: dict[str, Any] = {}
    normal_frames = 0
    normal_alarms = 0
    for branch_index, (branch_name, branch_ids) in enumerate(NORMAL_BRANCHES.items()):
        runs = []
        for rep in range(n_normal):
            trial_seed = MD.seed_for(seed, 1000 + branch_index * 100000 + rep)
            runs.append(_run_timeline(trial_seed, None, branch_ids=branch_ids))
        agg = _aggregate(runs, None)
        agg["name"] = branch_name
        agg["false_alarm_runs"] = sum(1 for r in runs if r["violations"] > 0)
        normal[branch_name] = agg
        normal_frames += agg["frames"]
        normal_alarms += agg["false_alarm_runs"]
    total_normal_runs = n_normal * len(NORMAL_BRANCHES)
    normal_lo, normal_hi = MD.wilson_interval_pct(normal_alarms, total_normal_runs)
    normal["total"] = {
        "runs": total_normal_runs,
        "frames": normal_frames,
        "false_alarm_runs": normal_alarms,
        "false_alarm_pct": round(100.0 * normal_alarms / total_normal_runs, 4),
        "wilson_pct": [normal_lo, normal_hi],
    }

    scenarios: dict[str, Any] = {}
    control_runs = 0
    control_violations = 0
    control_reasons: Counter[str] = Counter()
    for s_index, spec in enumerate([*SCENARIOS, *LIMIT_SPECS]):
        runs = []
        for rep in range(trials):
            trial_seed = MD.seed_for(seed, 5000 + s_index * 100000 + rep)
            runs.append(_run_timeline(trial_seed, spec, fault_enabled=True))
        agg = _aggregate(runs, spec)
        agg.update({
            "fault": spec.fault,
            "target_id": f"0x{spec.target_id:03X}",
            "group": spec.group,
            "description": spec.description,
            "is_limit": spec.is_limit,
        })
        scenarios[spec.key] = agg
        for rep in range(trials):
            trial_seed = MD.seed_for(seed, 5000 + s_index * 100000 + rep)
            ctrl = _run_timeline(trial_seed, spec, fault_enabled=False)
            control_runs += 1
            if ctrl["violations"] > 0:
                control_violations += 1
                control_reasons.update(ctrl["reason_counts"])

    c_lo, c_hi = MD.wilson_interval_pct(control_violations, control_runs)
    control = {
        "attempts": control_runs,
        "runs_with_violation": control_violations,
        "pct": round(100.0 * control_violations / control_runs, 4)
        if control_runs
        else 0.0,
        "wilson_pct": [c_lo, c_hi],
        "reason_counts": dict(sorted(control_reasons.items())),
    }

    fault_specs = [s for s in SCENARIOS]
    fault_detected = sum(scenarios[s.key]["detected"] for s in fault_specs)
    fault_attempts = trials * len(fault_specs)
    limit_spec = LIMIT_SPECS[0]
    totals = {
        "fault_scenarios": len(fault_specs),
        "limit_scenarios": len(LIMIT_SPECS),
        "fault_attempts": fault_attempts,
        "fault_detected": fault_detected,
        "fault_detection_pct": round(100.0 * fault_detected / fault_attempts, 4)
        if fault_attempts
        else 0.0,
        "fault_wilson_pct": list(
            MD.wilson_interval_pct(fault_detected, fault_attempts)
        ),
        "limit_attempts": trials,
        "limit_detected": scenarios[limit_spec.key]["detected"],
        "limit_wilson_pct": list(
            MD.wilson_interval_pct(scenarios[limit_spec.key]["detected"], trials)
        ),
        "normal_runs": total_normal_runs,
        "normal_frames": normal_frames,
        "normal_false_alarms": normal_alarms,
        "normal_wilson_pct": [normal_lo, normal_hi],
        "control_attempts": control_runs,
        "control_violations": control_violations,
        "control_wilson_pct": [c_lo, c_hi],
        "scenario_runs": trials * (len(SCENARIOS) + len(LIMIT_SPECS)),
    }
    elapsed = round(time.time() - started, 2)
    try:
        import os

        cpu = os.cpu_count() or 0
    except Exception:  # pragma: no cover - 방어적
        cpu = 0
    return {
        "meta": {
            "episode": "vehicle-sw-canfd31",
            "title": "CAN FD BRS·ESI·CRC-17/21·DLC 패딩 감독 결함 주입(합성)",
            "seed": seed,
            "trials": trials,
            "normal_trials": n_normal,
            "tick_ms": TICK_MS,
            "n_ticks": N_TICKS,
            "fault_start_tick": FAULT_START_TICK,
            "fault_end_tick": FAULT_END_TICK,
            "reset_tick": RESET_TICK,
            "fault_start_ms": FAULT_START_MS,
            "latch_ms": LATCH_MS,
            "elapsed_s": elapsed,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": cpu,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        },
        "constants": _constants(),
        "configs": _configs(),
        "fixed_vectors": _fixed_vectors(),
        "normal": normal,
        "scenarios": scenarios,
        "control": control,
        "totals": totals,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="CAN FD 프레임 감독 결함 주입 시뮬레이션"
    )
    parser.add_argument("--json", help="run.json 출력 경로")
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--normal-trials", type=int, default=None)
    parser.add_argument("--seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    run = run_experiment(args.trials, args.seed, normal_trials=args.normal_trials)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n")
    totals = run["totals"]
    print(
        f"trials={run['meta']['trials']} elapsed={run['meta']['elapsed_s']}s "
        f"fault={totals['fault_detected']}/{totals['fault_attempts']} "
        f"limit={totals['limit_detected']}/{totals['limit_attempts']} "
        f"normal_fa={totals['normal_false_alarms']}/{totals['normal_runs']} "
        f"control={totals['control_violations']}/{totals['control_attempts']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
