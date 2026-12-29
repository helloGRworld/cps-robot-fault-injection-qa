"""차량 SW QA #29 — CAN NM 상태 전이·버스오프 복구 감독 결함 주입 시뮬레이션.

17구간 × 36스텝(100 ms 격자 · 61,200 ms) 합성 타임라인에서 기준·결함 가상 NM
노드를 락스텝 대조한다. 정상 3갈래 · 결함 16종 + 의도된 한계 1종 · 같은 시드 정상
대조 · 고정 프로브 26행 · 대표 추적을 만든다.

    python3 experiments/vehicle_sw/nm_busoff/nm_busoff_sim.py \
        --json reports/vehicle-sw-nm29/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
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

from experiments.vehicle_sw.nm_busoff import nm_busoff_model as MD
from experiments.vehicle_sw.nm_busoff.nm_busoff_model import (
    ANOMALY_LATCH_MS,
    ARB_LOST_SAMPLES_PER_TX,
    BASE_SEED,
    BOFF_EARLY_PER_STEP,
    BOFF_PER_STEP,
    BOFF_RECOVER_SEQ,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERR_BURST_COUNT,
    ERR_STATES,
    FAULT_DOMAINS,
    LIMITATION_KEY,
    NM_ID_BASE,
    NM_MSG_CYCLE_MS,
    NM_REPEAT_EARLY_MS,
    NM_REPEAT_MS,
    NM_STATES,
    NM_TIMEOUT_MS,
    NM_WAIT_BUS_SLEEP_MS,
    NODE_ADDR_POOL,
    NUM_PHASES,
    OP_ERR_BURST,
    OP_IDLE,
    OP_KINDS,
    OP_NET_REQ_OFF,
    OP_NET_REQ_ON,
    OP_PEER_NM,
    OP_RESET,
    PEER_ADDR_POOL,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    SLOW_RECOVERY_DELAY_MS,
    STEP_MS,
    TEC_BUSOFF_TH,
    TEC_PASSIVE_TH,
    TEC_TX_ERR,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    BusIdentity,
    NmMonitor,
    Op,
    Segment,
    format_state,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TITLE = MD.TITLE
EXPERIMENT = MD.EXPERIMENT
TRACE_SCENARIO = "recovery_early"
TRACE_TRIAL = 0


# ── 조작 만들기 ──────────────────────────────────────────────────────────────

_RESET: Op = (OP_RESET, 0, 0)
_IDLE: Op = (OP_IDLE, 0, 0)


def _net_on() -> Op:
    return (OP_NET_REQ_ON, 0, 0)


def _net_off() -> Op:
    return (OP_NET_REQ_OFF, 0, 0)


def _peer(rm: int = 0) -> Op:
    return (OP_PEER_NM, 0, rm)


def _err_burst() -> Op:
    return (OP_ERR_BURST, 0, 0)


def _phase_ops(entries: dict[int, Op]) -> tuple[Op, ...]:
    rows = [_IDLE] * PHASE_STEPS
    rows[0] = _RESET
    for offset, op in entries.items():
        rows[offset] = op
    rows[WINDOW_END_STEP] = _RESET
    return tuple(rows)


_WAKE_HOLD_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        WINDOW_START_STEP: _net_on(),
        8: _peer(0),
        13: _peer(0),
        18: _peer(0),
        23: _peer(0),
        28: _peer(0),
    }
)
_WAKE_ONLY_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        WINDOW_START_STEP: _net_on(),
    }
)
_PASSIVE_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        WINDOW_START_STEP: _peer(1),
        12: _peer(0),
        17: _peer(0),
        22: _peer(0),
        27: _peer(0),
    }
)
_SLEEP_REQ_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _net_on(),
        2: _peer(0),
        8: _net_off(),
        12: _peer(0),
        17: _peer(0),
        22: _peer(0),
        27: _peer(0),
    }
)
_TIMEOUT_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _net_on(),
        2: _peer(0),
        8: _net_off(),
    }
)
_BUS_SLEEP_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _net_on(),
        2: _peer(0),
        7: _net_off(),
    }
)
_RM_REENTER_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _net_on(),
        2: _peer(0),
        8: _net_off(),
        12: _peer(0),
        17: _peer(1),
        22: _peer(0),
        27: _peer(0),
    }
)
_BUS_OFF_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _net_on(),
        7: _err_burst(),
        8: _err_burst(),
        9: _err_burst(),
        10: _err_burst(),
        11: _err_burst(),
        12: _err_burst(),
        13: _err_burst(),
        14: _err_burst(),
    }
)

# 16 결함 시나리오 + 의도된 한계 1종 — 구간 순서는 SCENARIO_ORDER 와 같다.
PHASE_SCRIPTS: dict[str, tuple[Op, ...]] = {
    "wake_ignored": _WAKE_ONLY_SCRIPT,
    "wake_skips_repeat_message": _WAKE_HOLD_SCRIPT,
    "repeat_message_not_exited": _WAKE_HOLD_SCRIPT,
    "repeat_message_exits_early": _WAKE_HOLD_SCRIPT,
    "repeat_bit_tx_missing": _WAKE_HOLD_SCRIPT,
    "ready_sleep_request_ignored": _SLEEP_REQ_SCRIPT,
    "nm_timeout_not_entered": _TIMEOUT_SCRIPT,
    "bus_sleep_still_transmits": _BUS_SLEEP_SCRIPT,
    "passive_wakeup_ignored": _PASSIVE_SCRIPT,
    "repeat_bit_ignored_in_ready_sleep": _RM_REENTER_SCRIPT,
    "nm_rx_not_resetting_timeout": _RM_REENTER_SCRIPT,
    "error_passive_not_entered": _BUS_OFF_SCRIPT,
    "bus_off_not_entered": _BUS_OFF_SCRIPT,
    "bus_off_tx_allowed": _BUS_OFF_SCRIPT,
    "recovery_early": _BUS_OFF_SCRIPT,
    "slow_recovery_delay_skipped": _BUS_OFF_SCRIPT,
    LIMITATION_KEY: _WAKE_HOLD_SCRIPT,
}

SCENARIO_LABELS: dict[str, str] = {
    "wake_ignored": "로컬 기동 무시(버스 슬립 유지)",
    "wake_skips_repeat_message": "기동이 반복 메시지 건너뜀",
    "repeat_message_not_exited": "반복 메시지에 갇힘",
    "repeat_message_exits_early": "반복 메시지 조기 종료(200 ms)",
    "repeat_bit_tx_missing": "반복 메시지 송신 rm 비트 0",
    "ready_sleep_request_ignored": "요청 해제 무시(정상 동작 유지)",
    "nm_timeout_not_entered": "NM 타임아웃 미진입",
    "bus_sleep_still_transmits": "버스 슬립 중 NM PDU 송신",
    "passive_wakeup_ignored": "수동 기동 무시",
    "repeat_bit_ignored_in_ready_sleep": "슬립 준비에서 rm 비트 무시",
    "nm_rx_not_resetting_timeout": "NM 수신이 타임아웃 미갱신",
    "error_passive_not_entered": "오류 수동 상태 미진입",
    "bus_off_not_entered": "버스오프 미진입",
    "bus_off_tx_allowed": "버스오프 중 NM PDU 송신",
    "recovery_early": "버스오프 복구 조기 완료",
    "slow_recovery_delay_skipped": "느린 복구 지연 건너뜀",
    LIMITATION_KEY: "중재 패배 표본(관측 밖)",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "wake_ignored": "BUS_SLEEP 에서 NET_REQ_ON 을 무시하고 버스 슬립에 머문다",
    "wake_skips_repeat_message": "NET_REQ_ON 에 RM 없이 NO 로 바로 들어가 rm=0 송신",
    "repeat_message_not_exited": "반복 타이머 600 ms 가 끝나도 RM 을 벗어나지 않는다",
    "repeat_message_exits_early": "반복 타이머 600 ms 대신 200 ms 로 조기 종료",
    "repeat_bit_tx_missing": "RM 에서 보내는 NM PDU 의 rm 비트를 0 으로 보낸다",
    "ready_sleep_request_ignored": "NO 에서 NET_REQ_OFF 를 무시하고 NO 에 머문다",
    "nm_timeout_not_entered": "RS 에서 NM 타임아웃 1,500 ms 가 지나도 PBS 로 안 간다",
    "bus_sleep_still_transmits": "BS 에서 메시지 주기마다 NM PDU 를 계속 송신",
    "passive_wakeup_ignored": "BS 에서 피어 NM PDU(rm=1)를 받아도 기동하지 않는다",
    "repeat_bit_ignored_in_ready_sleep": "RS 에서 rm=1 수신을 무시하고 RS 에 머문다",
    "nm_rx_not_resetting_timeout": "피어 NM PDU 수신이 NM 타임아웃을 갱신하지 않는다",
    "error_passive_not_entered": "TEC > 127 에도 ERROR_PASSIVE 로 안 가고 ACTIVE 유지",
    "bus_off_not_entered": "TEC > 255 에도 BUS_OFF 로 안 가고 PASSIVE 에 머문다",
    "bus_off_tx_allowed": "BUS_OFF 동안에도 주기가 되면 NM PDU 를 송신한다",
    "recovery_early": "버스오프 복구를 스텝당 32개씩 세어 4스텝 일찍 끝낸다",
    "slow_recovery_delay_skipped": "느린 복구 지연 400 ms 를 건너뛰고 바로 센다",
    LIMITATION_KEY: "NM_TX 마다 중재 패배 표본 4개를 쌓지만 출력·상태는 기준과 같다",
}


@dataclass(frozen=True)
class Step:
    index: int
    t_ms: int
    phase: str
    phase_index: int
    offset: int
    op: Op


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    switch: str
    label: str
    domain: str
    description: str
    fault_start_ms: int
    fault_end_ms: int
    limitation: bool


def _build_timeline() -> tuple[Step, ...]:
    steps: list[Step] = []
    index = 0
    for phase_index, key in enumerate(SCENARIO_ORDER):
        base = phase_index * PHASE_STEPS * STEP_MS
        for offset, op in enumerate(PHASE_SCRIPTS[key]):
            steps.append(
                Step(
                    index=index,
                    t_ms=base + offset * STEP_MS,
                    phase=key,
                    phase_index=phase_index,
                    offset=offset,
                    op=op,
                )
            )
            index += 1
    return tuple(steps)


STEPS: tuple[Step, ...] = _build_timeline()
END_MS = TOTAL_MS
ALL_PHASES: tuple[str, ...] = SCENARIO_ORDER
PHASE_BASE_MS: dict[str, int] = {
    key: i * PHASE_STEPS * STEP_MS for i, key in enumerate(SCENARIO_ORDER)
}


def _build_scenarios() -> tuple[ScenarioSpec, ...]:
    specs: list[ScenarioSpec] = []
    for key in SCENARIO_ORDER:
        base = PHASE_BASE_MS[key]
        is_limit = key == LIMITATION_KEY
        specs.append(
            ScenarioSpec(
                key=key,
                switch=key,
                label=SCENARIO_LABELS[key],
                domain="—" if is_limit else FAULT_DOMAINS[key],
                description=SCENARIO_DESCRIPTIONS[key],
                fault_start_ms=base + WINDOW_START_STEP * STEP_MS,
                fault_end_ms=base + WINDOW_END_STEP * STEP_MS,
                limitation=is_limit,
            )
        )
    return tuple(specs)


SCENARIOS: tuple[ScenarioSpec, ...] = _build_scenarios()
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_flow",
    "normal_wake_repeat",
    "normal_sleep_confine",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(17구간)",
    "normal_wake_repeat": "기동·반복 메시지(5구간)",
    "normal_sleep_confine": "슬립·오류 구속(12구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_wake_repeat": ALL_PHASES[:5],
    "normal_sleep_confine": ALL_PHASES[5:],
}


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _ctx_of(op: Op) -> str:
    kind, _arg1, arg2 = op
    if kind == OP_PEER_NM:
        return f"PEER_NM rm={arg2}"
    return kind


def _step_detail(op: Op) -> str:
    kind, _arg1, arg2 = op
    if kind == OP_NET_REQ_ON:
        return "NET_REQ_ON (로컬 요청)"
    if kind == OP_NET_REQ_OFF:
        return "NET_REQ_OFF (요청 해제)"
    if kind == OP_PEER_NM:
        return f"PEER_NM rm={arg2}"
    if kind == OP_ERR_BURST:
        return f"ERR_BURST x{ERR_BURST_COUNT} (TEC +{ERR_BURST_COUNT * TEC_TX_ERR})"
    return kind


def _stats(values: Sequence[float | int]) -> dict[str, float] | None:
    if not values:
        return None
    clean = [float(v) for v in values]
    return {
        "min": min(clean),
        "median": float(statistics.median(clean)),
        "max": max(clean),
    }


def _run_timeline(
    seed: int,
    faults: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """타임라인 1회 — 기준 노드와 결함 노드를 락스텝 대조한다."""
    identity = pick_identity(seed)
    ref = Segment(identity)
    flt = Segment(identity)
    mon = NmMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []

    ops = 0
    op_counts: dict[str, int] = {k: 0 for k in OP_KINDS}
    out_of_window_fault_events = 0
    last_ctx = OP_IDLE

    def emit(t_ms: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t_ms, "kind": kind, "detail": detail})

    for step in STEPS:
        if step.phase not in phase_set:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            phase_seen.append(step.phase)
            emit(step.t_ms, "phase", step.phase)

        active = EMPTY_FAULTS
        if has_faults and f_start <= step.t_ms < f_end:
            active = faults
        flt.faults = active

        op = step.op
        op_counts[op[0]] += 1
        if op[0] != OP_IDLE:
            ops += 1
            last_ctx = _ctx_of(op)
        ref.step(op, step.offset)
        flt.step(op, step.offset)

        ref_view = ref.view()
        flt_view = flt.view()
        events = mon.checkpoint(
            step.t_ms,
            last_ctx,
            ref_view=ref_view,
            flt_view=flt_view,
        )
        for when, reason in events:
            emit(when, "fault", reason)
        if ref_view != flt_view and has_faults and not (f_start <= step.t_ms < f_end):
            out_of_window_fault_events += 1
        if collect_trace:
            emit(
                step.t_ms,
                "step",
                (
                    f"{_step_detail(op)} | ref={MD.format_view(ref_view)} "
                    f"| flt={MD.format_view(flt_view)}"
                ),
            )

    for when, reason in mon.finalize(END_MS):
        emit(when, "fault", reason)

    first_event_t = mon.first_mismatch_t
    last_event_t = mon.last_mismatch_t
    recovered = True
    recovery_time_ms: int | None = None
    recovery_latency_ms: int | None = None
    if mon.fault_log:
        recovered = False
        if not mon.epoch_open and mon.closed_times and last_event_t is not None:
            closed_t = mon.closed_times[-1]
            rt = max(last_event_t + ANOMALY_LATCH_MS, closed_t)
            recovered = rt < END_MS
            recovery_time_ms = rt if recovered else None
            recovery_latency_ms = rt - last_event_t if recovered else None

    digest_payload = repr(
        (
            ref.state_key(),
            flt.state_key(),
            identity.as_dict(),
            ops,
            mon.checkpoints,
            sorted(mon.fault_counts.items()),
            first_event_t,
            last_event_t,
        )
    )
    state_digest = hashlib.sha256(digest_payload.encode("utf-8")).hexdigest()[:16]

    return {
        "seed": seed,
        "seen_reasons": sorted(mon.fault_times),
        "reason_times": {k: mon.fault_times[k] for k in sorted(mon.fault_times)},
        "fault_counts": {k: mon.fault_counts[k] for k in sorted(mon.fault_counts)},
        "epoch_count": mon.epoch_count,
        "event_count": sum(mon.fault_counts.values()),
        "first_event_time_ms": first_event_t,
        "last_event_time_ms": last_event_t,
        "recovered": recovered,
        "recovery_time_ms": recovery_time_ms,
        "recovery_latency_ms": recovery_latency_ms,
        "affected_domains": list(mon.active_domains()),
        "checkpoints": mon.checkpoints,
        "ops": ops,
        "op_counts": op_counts,
        "counters_ref": dict(ref.counters),
        "counters_flt": dict(flt.counters),
        "out_of_window_fault_events": out_of_window_fault_events,
        "state_converged_end": ref.view() == flt.view(),
        "state_digest_end": state_digest,
        "phases_run": list(phase_seen),
        "end_ms": END_MS,
        "trace": trace,
    }


# ── 시나리오 · 정상 · 대조 ───────────────────────────────────────────────────


def run_trial(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    raw = _run_timeline(
        seed,
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=ALL_PHASES,
    )
    raw["trial"] = trial
    return raw


def run_control(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    raw = _run_timeline(seed, faults=EMPTY_FAULTS, phases=ALL_PHASES)
    raw["trial"] = trial
    return raw


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    raw = _run_timeline(
        seed,
        faults=EMPTY_FAULTS,
        phases=NORMAL_PHASES[family],
    )
    raw["family"] = family
    raw["seed"] = seed
    return raw


def _sum_metric(results: Sequence[dict[str, Any]], name: str) -> int:
    return sum(int(row[name]) for row in results)


def _sum_dict(results: Sequence[dict[str, Any]], name: str) -> dict[str, int]:
    total: dict[str, int] = {}
    for row in results:
        for key, value in row[name].items():
            total[key] = total.get(key, 0) + int(value)
    return {k: total[k] for k in sorted(total)}


def _summarize_normal(
    family: str, results: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    trials = len(results)
    false_alarms = sum(1 for r in results if int(r["event_count"]) > 0)
    rate = round(false_alarms / trials * 100.0, 4) if trials else 0.0
    upper = wilson_interval_pct(false_alarms, trials)[1]
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": rate,
        "wilson95_upper_pct": upper,
        "ops_total": _sum_metric(results, "ops"),
        "op_counts_total": _sum_dict(results, "op_counts"),
        "checkpoints_total": _sum_metric(results, "checkpoints"),
        "counters_ref_total": _sum_dict(results, "counters_ref"),
        "event_count_total": _sum_metric(results, "event_count"),
        "ops_per_trial": _stats([int(r["ops"]) for r in results]),
        "phases": list(NORMAL_PHASES[family]),
    }


def run_normal_suite(
    normal_trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
) -> dict[str, Any]:
    families: dict[str, Any] = {}
    for family_idx, family in enumerate(NORMAL_FAMILIES):
        rows = []
        for trial in range(normal_trials):
            seed = _normal_seed(base_seed, family_idx, trial)
            rows.append(_simulate_normal(family, seed))
        families[family] = _summarize_normal(family, rows)

    trials = sum(int(f["trials"]) for f in families.values())
    false_alarms = sum(int(f["false_alarms"]) for f in families.values())
    rate = round(false_alarms / trials * 100.0, 4) if trials else 0.0
    upper = wilson_interval_pct(false_alarms, trials)[1]
    op_totals: dict[str, int] = {}
    counter_totals: dict[str, int] = {}
    for f in families.values():
        for key, value in f["op_counts_total"].items():
            op_totals[key] = op_totals.get(key, 0) + int(value)
        for key, value in f["counters_ref_total"].items():
            counter_totals[key] = counter_totals.get(key, 0) + int(value)
    return {
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": rate,
        "wilson95_upper_pct": upper,
        "ops_total": sum(int(f["ops_total"]) for f in families.values()),
        "op_counts_total": {k: op_totals[k] for k in sorted(op_totals)},
        "checkpoints_total": sum(
            int(f["checkpoints_total"]) for f in families.values()
        ),
        "counters_ref_total": {k: counter_totals[k] for k in sorted(counter_totals)},
        "event_count_total": sum(
            int(f["event_count_total"]) for f in families.values()
        ),
        "families": families,
    }


def _expected_reasons(spec: ScenarioSpec) -> list[str]:
    return [spec.switch]


def _expected_domains(spec: ScenarioSpec) -> list[str]:
    if spec.switch in FAULT_DOMAINS:
        return [FAULT_DOMAINS[spec.switch]]
    return []


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[dict[str, Any]],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    expected_reasons = _expected_reasons(spec)
    detected = 0
    isolated = 0
    recovered = 0
    extra_seen: set[str] = set()
    reason_totals: Counter[str] = Counter()
    first_times: list[int] = []
    last_times: list[int] = []
    recovery_times: list[int] = []
    recovery_latencies: list[int] = []
    event_counts: list[int] = []
    checkpoints_list: list[int] = []
    out_of_window = 0
    converged_end = 0

    for row in results:
        seen = list(row["seen_reasons"])
        for reason in seen:
            reason_totals[reason] += int(row["fault_counts"][reason])
        extras = sorted(set(seen) - set(expected_reasons))
        extra_seen.update(extras)
        has_event = int(row["event_count"]) > 0
        reason_hit = all(r in seen for r in expected_reasons)
        is_detected = has_event and reason_hit and not extras
        if is_detected:
            detected += 1
        if not extras:
            isolated += 1
        if row["recovered"]:
            recovered += 1
        if row["state_converged_end"]:
            converged_end += 1
        if int(row["out_of_window_fault_events"]) > 0:
            out_of_window += 1
        if row["first_event_time_ms"] is not None:
            first_times.append(int(row["first_event_time_ms"]))
        if row["last_event_time_ms"] is not None:
            last_times.append(int(row["last_event_time_ms"]))
        if row["recovery_time_ms"] is not None:
            recovery_times.append(int(row["recovery_time_ms"]))
        if row["recovery_latency_ms"] is not None:
            recovery_latencies.append(int(row["recovery_latency_ms"]))
        event_counts.append(int(row["event_count"]))
        checkpoints_list.append(int(row["checkpoints"]))

    control_trials = len(controls)
    control_false_alarms = sum(
        1
        for row in controls
        if int(row["event_count"]) > 0 or not bool(row["state_converged_end"])
    )

    def total(name: str) -> int:
        return _sum_metric(results, name)

    first_stats = _stats(first_times)
    first_detection = int(round(first_stats["median"])) if first_stats else None
    last_stats = _stats(last_times)
    last_event = int(round(last_stats["median"])) if last_stats else None
    recovery_stats = _stats(recovery_times)
    recovery_median = int(round(recovery_stats["median"])) if recovery_stats else None
    recovery_latency_stats = _stats(recovery_latencies)
    recovery_latency_median = (
        int(round(recovery_latency_stats["median"]))
        if recovery_latency_stats
        else None
    )
    detection_latency = None
    if first_detection is not None and not spec.limitation:
        detection_latency = first_detection - spec.fault_start_ms

    affected_domains = sorted(
        {FAULT_DOMAINS[reason] for reason in reason_totals if reason in FAULT_DOMAINS}
    )
    counters_ref = _sum_dict(results, "counters_ref")
    counters_flt = _sum_dict(results, "counters_flt")
    return {
        "label": spec.label,
        "domain": spec.domain,
        "family": spec.domain.lower(),
        "switch": spec.switch,
        "description": spec.description,
        "limitation": spec.limitation,
        "expected_reasons": expected_reasons,
        "expected_domains": _expected_domains(spec),
        "fault_start_ms": spec.fault_start_ms,
        "fault_end_ms": spec.fault_end_ms,
        "trials": trials,
        "detected": detected,
        "isolated": isolated,
        "recovered": recovered,
        "control_trials": control_trials,
        "control_false_alarms": control_false_alarms,
        "affected_domains": affected_domains,
        "blast_radius": len(affected_domains),
        "extra_reasons": sorted(extra_seen),
        "fault_counts_total": {k: reason_totals[k] for k in sorted(reason_totals)},
        "event_count_total": total("event_count"),
        "event_count_per_trial": _stats(event_counts),
        "first_detection_time_ms": first_detection,
        "detection_latency_ms": detection_latency,
        "last_event_time_ms": last_event,
        "recovery_time_ms": _stats(recovery_times),
        "recovery_latency_ms": _stats(recovery_latencies),
        "recovery_time_median_ms": recovery_median,
        "recovery_latency_median_ms": recovery_latency_median,
        "ops": total("ops"),
        "op_counts": _sum_dict(results, "op_counts"),
        "checkpoints_total": total("checkpoints"),
        "checkpoints_per_trial": _stats(checkpoints_list),
        "counters_ref": counters_ref,
        "counters_flt": counters_flt,
        "arb_lost_samples_flt": counters_flt.get("arb_lost_samples", 0),
        "out_of_window_false_alarm_trials": out_of_window,
        "state_converged_end": converged_end,
        "distinct_digests": len({str(r["state_digest_end"]) for r in results}),
        "state_digest_end": sorted({str(r["state_digest_end"]) for r in results})[0],
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vector() -> dict[str, Any]:
    idle_steps = sum(1 for s in STEPS if s.op[0] == OP_IDLE)
    return {
        "module_number": MD.MODULE_NUMBER,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "schema_version": SCHEMA_VERSION,
        "step_ms": STEP_MS,
        "phase_steps": PHASE_STEPS,
        "num_phases": NUM_PHASES,
        "total_steps": TOTAL_STEPS,
        "total_ms": TOTAL_MS,
        "window_start_step": WINDOW_START_STEP,
        "window_end_step": WINDOW_END_STEP,
        "window_ms": (WINDOW_END_STEP - WINDOW_START_STEP) * STEP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "timers_ms": {
            "nm_msg_cycle": NM_MSG_CYCLE_MS,
            "nm_repeat": NM_REPEAT_MS,
            "nm_repeat_early": NM_REPEAT_EARLY_MS,
            "nm_timeout": NM_TIMEOUT_MS,
            "nm_wait_bus_sleep": NM_WAIT_BUS_SLEEP_MS,
            "slow_recovery_delay": SLOW_RECOVERY_DELAY_MS,
        },
        "boff": {
            "recover_seq": BOFF_RECOVER_SEQ,
            "per_step": BOFF_PER_STEP,
            "early_per_step": BOFF_EARLY_PER_STEP,
        },
        "error_confinement": {
            "burst_count": ERR_BURST_COUNT,
            "tec_tx_err": TEC_TX_ERR,
            "tec_passive_th": TEC_PASSIVE_TH,
            "tec_busoff_th": TEC_BUSOFF_TH,
            "rec_passive_th": REC_PASSIVE_TH,
        },
        "arb_lost_samples_per_tx": ARB_LOST_SAMPLES_PER_TX,
        "nm_states": list(NM_STATES),
        "err_states": list(ERR_STATES),
        "addr_pools": {
            "node": [f"{a:02X}" for a in NODE_ADDR_POOL],
            "peer": [f"{a:02X}" for a in PEER_ADDR_POOL],
            "nm_id_base": f"{NM_ID_BASE:03X}",
        },
        "schedule": {
            "op_steps": TOTAL_STEPS - idle_steps,
            "idle_steps": idle_steps,
        },
        "domain_order": list(DOMAIN_ORDER),
        "scenario_order": list(SCENARIO_ORDER),
        "normal_families": list(NORMAL_FAMILIES),
    }


def _seed_vector(base_seed: int = BASE_SEED) -> dict[str, Any]:
    trace_idx = SCENARIO_ORDER.index(TRACE_SCENARIO) + 1
    sample_seed = _trial_seed(base_seed, trace_idx, TRACE_TRIAL)
    return {
        "base_seed": str(base_seed),
        "seed_for_0": f"{seed_for(base_seed, 0):016X}",
        "seed_for_1": f"{seed_for(base_seed, 1):016X}",
        "trace_seed": str(sample_seed),
        "base_identity": pick_identity(base_seed).as_dict(),
        "trace_identity": pick_identity(sample_seed).as_dict(),
    }


PROBE_IDENTITY: BusIdentity = pick_identity(BASE_SEED)


def _probe_run(
    steps: Sequence[tuple[int, Op]],
    *,
    faults: Sequence[str] = (),
    until: int | None = None,
) -> tuple[str, str]:
    seg = Segment(PROBE_IDENTITY)
    seg.faults = frozenset(faults)
    by_step: dict[int, Op] = {s: op for s, op in steps}
    last = max((s for s, _ in steps), default=0)
    end = until if until is not None else last + 18
    lines: list[str] = []
    for k in range(end + 1):
        op = by_step.get(k, _IDLE)
        seg.step(op, k)
        for line in seg.outputs:
            lines.append(f"@{k} {line}")
    obs = " ; ".join(lines) if lines else "-"
    return obs, format_state(seg.state_key())


def _bus_off_steps() -> list[tuple[int, Op]]:
    steps: list[tuple[int, Op]] = [(1, _net_on())]
    for k in range(7, 15):
        steps.append((k, _err_burst()))
    return steps


def build_probe_vectors() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def run(
        name: str,
        steps: Sequence[tuple[int, Op]],
        *,
        faults: Sequence[str] = (),
        until: int | None = None,
    ) -> None:
        obs, st = _probe_run(steps, faults=faults, until=until)
        rows.append({"name": name, "detail": f"{obs} || {st}"})

    wake_steps: list[tuple[int, Op]] = [(1, _net_on())]
    wake_release_steps: list[tuple[int, Op]] = [(1, _net_on()), (2, _net_off())]
    rs_reenter_steps: list[tuple[int, Op]] = [
        (1, _net_on()),
        (2, _net_off()),
        (8, _peer(1)),
    ]
    resume_steps: list[tuple[int, Op]] = [
        (1, _net_on()),
        (2, _net_off()),
        (8, _net_on()),
    ]
    peer_reset_steps: list[tuple[int, Op]] = [(1, _net_on()), (2, _peer(0))]
    bus_off_steps = _bus_off_steps()

    run("empty_view", [], until=0)
    run("wake_local_rm", wake_steps, until=3)
    run("wake_local_cycle", wake_steps, until=8)
    run("wake_local_release", wake_release_steps, until=9)
    run("passive_wake", [(1, _peer(1))], until=8)
    run("rm_reenter_in_ready_sleep", rs_reenter_steps, until=10)
    run("resume_from_ready_sleep", resume_steps, until=10)
    run("timeout_to_sleep", wake_release_steps, until=23)
    run("peer_resets_timeout", peer_reset_steps, until=18)
    run("bus_off_recover", bus_off_steps, until=28)
    run("fault_wake_ignored", [(7, _net_on())], faults=("wake_ignored",), until=10)
    run(
        "fault_wake_skips_repeat_message",
        [(7, _net_on())],
        faults=("wake_skips_repeat_message",),
        until=10,
    )
    run(
        "fault_repeat_message_not_exited",
        wake_steps,
        faults=("repeat_message_not_exited",),
        until=14,
    )
    run(
        "fault_repeat_message_exits_early",
        wake_steps,
        faults=("repeat_message_exits_early",),
        until=10,
    )
    run(
        "fault_repeat_bit_tx_missing",
        wake_steps,
        faults=("repeat_bit_tx_missing",),
        until=8,
    )
    run(
        "fault_ready_sleep_request_ignored",
        [(1, _net_on()), (8, _net_off())],
        faults=("ready_sleep_request_ignored",),
        until=9,
    )
    run(
        "fault_nm_timeout_not_entered",
        wake_steps,
        faults=("nm_timeout_not_entered",),
        until=20,
    )
    run(
        "fault_bus_sleep_still_transmits",
        wake_release_steps,
        faults=("bus_sleep_still_transmits",),
        until=28,
    )
    run(
        "fault_passive_wakeup_ignored",
        [(1, _peer(1))],
        faults=("passive_wakeup_ignored",),
        until=4,
    )
    run(
        "fault_repeat_bit_ignored_in_ready_sleep",
        rs_reenter_steps,
        faults=("repeat_bit_ignored_in_ready_sleep",),
        until=10,
    )
    run(
        "fault_nm_rx_not_resetting_timeout",
        peer_reset_steps,
        faults=("nm_rx_not_resetting_timeout",),
        until=18,
    )
    run(
        "fault_error_passive_not_entered",
        bus_off_steps,
        faults=("error_passive_not_entered",),
        until=15,
    )
    run(
        "fault_bus_off_not_entered",
        bus_off_steps,
        faults=("bus_off_not_entered",),
        until=18,
    )
    run(
        "fault_bus_off_tx_allowed",
        bus_off_steps,
        faults=("bus_off_tx_allowed",),
        until=22,
    )
    run(
        "fault_recovery_early",
        bus_off_steps,
        faults=("recovery_early",),
        until=23,
    )
    run(
        "fault_slow_recovery_delay_skipped",
        bus_off_steps,
        faults=("slow_recovery_delay_skipped",),
        until=22,
    )
    run(
        "fault_limit_arbitration_lost",
        wake_steps,
        faults=(LIMITATION_KEY,),
        until=8,
    )
    return rows


def _thresholds() -> dict[str, Any]:
    return {
        "step_ms": STEP_MS,
        "phase_steps": PHASE_STEPS,
        "num_phases": NUM_PHASES,
        "total_steps": TOTAL_STEPS,
        "total_ms": TOTAL_MS,
        "window_start_step": WINDOW_START_STEP,
        "window_end_step": WINDOW_END_STEP,
        "window_ms": (WINDOW_END_STEP - WINDOW_START_STEP) * STEP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "nm_msg_cycle_ms": NM_MSG_CYCLE_MS,
        "nm_repeat_ms": NM_REPEAT_MS,
        "nm_repeat_early_ms": NM_REPEAT_EARLY_MS,
        "nm_timeout_ms": NM_TIMEOUT_MS,
        "nm_wait_bus_sleep_ms": NM_WAIT_BUS_SLEEP_MS,
        "slow_recovery_delay_ms": SLOW_RECOVERY_DELAY_MS,
        "boff_recover_seq": BOFF_RECOVER_SEQ,
        "boff_per_step": BOFF_PER_STEP,
        "boff_early_per_step": BOFF_EARLY_PER_STEP,
        "err_burst_count": ERR_BURST_COUNT,
        "tec_tx_err": TEC_TX_ERR,
        "tec_passive_th": TEC_PASSIVE_TH,
        "tec_busoff_th": TEC_BUSOFF_TH,
        "rec_passive_th": REC_PASSIVE_TH,
        "arb_lost_samples_per_tx": ARB_LOST_SAMPLES_PER_TX,
        "target_scenarios": len(SCENARIO_ORDER) - 1,
        "limitation_scenarios": 1,
        "normal_families": len(NORMAL_FAMILIES),
        "trials_per_scenario": DEFAULT_TRIALS,
        "detection_floor_pct": 100.0,
        "false_alarm_ceiling_pct": 0.0,
    }


def _trace_summary(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario": TRACE_SCENARIO,
        "seed": run["seed"],
        "first_phase": run["phases_run"][0],
        "steps": sum(1 for e in run["trace"] if e["kind"] == "step"),
        "event_count": run["event_count"],
        "fault_events": run["fault_counts"],
        "kinds": dict(sorted(Counter(e["kind"] for e in run["trace"]).items())),
        "first_event_time_ms": run["first_event_time_ms"],
        "last_event_time_ms": run["last_event_time_ms"],
        "recovery_time_ms": run["recovery_time_ms"],
        "recovery_latency_ms": run["recovery_latency_ms"],
        "state_digest_end": run["state_digest_end"],
        "trace": run["trace"],
    }


def _build_vectors(
    base_seed: int,
    trace_run: dict[str, Any],
    replay: dict[str, Any],
) -> dict[str, Any]:
    return {
        "policy": _policy_vector(),
        "seeds": _seed_vector(base_seed),
        "probe_vectors": build_probe_vectors(),
        "wilson": {
            "0/600": list(wilson_interval_pct(0, 600)),
            "0/200": list(wilson_interval_pct(0, 200)),
            "200/200": list(wilson_interval_pct(200, 200)),
            "0/3200": list(wilson_interval_pct(0, 3200)),
            "3200/3200": list(wilson_interval_pct(3200, 3200)),
            "0/3400": list(wilson_interval_pct(0, 3400)),
            "0/4200": list(wilson_interval_pct(0, 4200)),
        },
        "trace": _trace_summary(trace_run),
        "replay": replay,
    }


def _sum_scen_dict(
    scenarios: dict[str, Any],
    scenario_order: Sequence[str],
    name: str,
) -> dict[str, int]:
    total: dict[str, int] = {}
    for key in scenario_order:
        for k, v in scenarios[key][name].items():
            total[k] = total.get(k, 0) + int(v)
    return {k: total[k] for k in sorted(total)}


def _total_summary(
    scenarios: dict[str, Any],
    scenario_order: Sequence[str],
) -> dict[str, Any]:
    target_keys = [k for k in scenario_order if not scenarios[k]["limitation"]]
    limit_keys = [k for k in scenario_order if scenarios[k]["limitation"]]
    target_trials = sum(scenarios[k]["trials"] for k in target_keys)
    detected = sum(scenarios[k]["detected"] for k in target_keys)
    isolated = sum(scenarios[k]["isolated"] for k in target_keys)
    recovered = sum(scenarios[k]["recovered"] for k in target_keys)
    limit_trials = sum(scenarios[k]["trials"] for k in limit_keys)
    limit_detected = sum(scenarios[k]["detected"] for k in limit_keys)
    control_trials = sum(scenarios[k]["control_trials"] for k in scenario_order)
    control_false = sum(scenarios[k]["control_false_alarms"] for k in scenario_order)
    detection_rate = (
        round(detected / target_trials * 100.0, 4) if target_trials else 0.0
    )
    control_rate = (
        round(control_false / control_trials * 100.0, 4) if control_trials else 0.0
    )
    counters_ref = _sum_scen_dict(scenarios, scenario_order, "counters_ref")
    counters_flt = _sum_scen_dict(scenarios, scenario_order, "counters_flt")
    return {
        "target_scenarios": len(target_keys),
        "target_trials": target_trials,
        "detected": detected,
        "detection_rate_pct": detection_rate,
        "wilson95_lower_pct": wilson_interval_pct(detected, target_trials)[0],
        "isolated": isolated,
        "recovered": recovered,
        "limitation_scenarios": len(limit_keys),
        "limitation_trials": limit_trials,
        "limitation_detected": limit_detected,
        "limitation_wilson95_upper_pct": wilson_interval_pct(
            limit_detected, limit_trials
        )[1],
        "control_trials": control_trials,
        "control_false_alarms": control_false,
        "control_false_rate_pct": control_rate,
        "control_wilson95_upper_pct": wilson_interval_pct(
            control_false, control_trials
        )[1],
        "fault_events": sum(scenarios[k]["event_count_total"] for k in target_keys),
        "ops": sum(scenarios[k]["ops"] for k in scenario_order),
        "op_counts": _sum_scen_dict(scenarios, scenario_order, "op_counts"),
        "checkpoints": sum(scenarios[k]["checkpoints_total"] for k in scenario_order),
        "counters_ref": counters_ref,
        "counters_flt": counters_flt,
        "arb_lost_samples_flt": sum(
            scenarios[k]["arb_lost_samples_flt"] for k in scenario_order
        ),
    }


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    normal_trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
) -> dict[str, Any]:
    started = time.time()
    normal = run_normal_suite(normal_trials, base_seed)

    scenarios: dict[str, Any] = {}
    for stream_id, spec in enumerate(SCENARIOS, start=1):
        rows = []
        controls = []
        for trial in range(trials):
            seed = _trial_seed(base_seed, stream_id, trial)
            rows.append(run_trial(spec, seed, trial))
            controls.append(run_control(spec, seed, trial))
        scenarios[spec.key] = summarize_scenario(spec, rows, controls)

    trace_spec = SCENARIO_BY_KEY[TRACE_SCENARIO]
    trace_idx = SCENARIO_ORDER.index(TRACE_SCENARIO) + 1
    trace_seed = _trial_seed(base_seed, trace_idx, TRACE_TRIAL)
    trace_run = _run_timeline(
        trace_seed,
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
        phases=ALL_PHASES,
        collect_trace=True,
    )

    replay_a = _run_timeline(
        trace_seed,
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
    )
    replay_b = _run_timeline(
        trace_seed,
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
    )
    replay = {
        "scenario": TRACE_SCENARIO,
        "seed": trace_seed,
        "digest_a": replay_a["state_digest_end"],
        "digest_b": replay_b["state_digest_end"],
        "match": replay_a["state_digest_end"] == replay_b["state_digest_end"],
    }

    totals = _total_summary(scenarios, SCENARIO_ORDER)
    vectors = _build_vectors(base_seed, trace_run, replay)
    elapsed = round(time.time() - started, 2)
    return {
        "schema_version": SCHEMA_VERSION,
        "module_number": MD.MODULE_NUMBER,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "base_seed": base_seed,
        "trials": trials,
        "normal_trials": normal_trials,
        "scenario_order": list(SCENARIO_ORDER),
        "thresholds": _thresholds(),
        "normal": normal,
        "scenarios": scenarios,
        "totals": totals,
        "vectors": vectors,
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu": os.cpu_count(),
            "machine": platform.machine(),
        },
        "elapsed_s": elapsed,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #29 CAN NM 상태 전이·버스오프 복구 감독 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-nm29/run.json"),
    )
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    run = run_experiment(
        trials=args.trials,
        normal_trials=args.normal_trials,
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"trials={run['trials']} elapsed={run['elapsed_s']}s "
        f"detected={run['totals']['detected']}/"
        f"{run['totals']['target_trials']} "
        f"normal_false={run['normal']['false_alarms']}/"
        f"{run['normal']['trials']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
