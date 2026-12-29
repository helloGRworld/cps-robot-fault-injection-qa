"""차량 SW QA #30 — 다중 노드 CAN NM 경합·NM PDU 페이로드 비트 검증 시뮬레이션.

17구간 × 36스텝(100 ms 격자 · 61,200 ms) 합성 타임라인에서 기준·결함 가상 NM
버스를 락스텝 대조한다. 정상 3갈래 · 결함 16종 + 의도된 한계 1종 · 같은 시드 정상
대조 · 고정 프로브 · 대표 추적을 만든다.

    python3 experiments/vehicle_sw/nm_contention/nm_contention_sim.py \
        --json reports/vehicle-sw-nm30/run.json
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

from experiments.vehicle_sw.nm_contention import nm_contention_model as MD
from experiments.vehicle_sw.nm_contention.nm_contention_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CBV_AWB,
    CBV_PNI,
    CBV_RMR,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERR_COUNTER_STEP,
    ERR_STATES,
    FAULT_DOMAINS,
    LIMITATION_KEY,
    NM_AWAKE,
    NM_MSG_CYCLE_MS,
    NM_REPEAT_MS,
    NM_STATES,
    NM_TIMEOUT_MS,
    NM_WAIT_BUS_SLEEP_MS,
    NODE_ADDR_POOL,
    NUM_NODES,
    NUM_PHASES,
    OP_IDLE,
    OP_KINDS,
    OP_NET_REQ_OFF,
    OP_NET_REQ_ON,
    OP_RESET,
    OP_RX_ERR,
    PDU_LEN,
    PEER_ADDR_POOL,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    RX_ERR_BURST_COUNT,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TEC_PASSIVE_TH,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    Bus,
    BusIdentity,
    NmMonitor,
    Op,
    describe_op,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TITLE = MD.TITLE
EXPERIMENT = MD.EXPERIMENT
TRACE_SCENARIO = "rmr_bit_stuck_rs"
TRACE_TRIAL = 0


# ── 조작 만들기 ──────────────────────────────────────────────────────────────

_RESET: Op = (OP_RESET, 0, 0)
_IDLE: Op = (OP_IDLE, 0, 0)


def _net_on(mask: int = 0x1) -> Op:
    return (OP_NET_REQ_ON, mask, 0)


def _net_off(mask: int = 0x1) -> Op:
    return (OP_NET_REQ_OFF, mask, 0)


def _rx_err(mask: int = 0x1) -> Op:
    return (OP_RX_ERR, mask, 0)


def _phase_ops(entries: dict[int, Op]) -> tuple[Op, ...]:
    rows = [_IDLE] * PHASE_STEPS
    rows[0] = _RESET
    for offset, op in entries.items():
        rows[offset] = op
    rows[WINDOW_END_STEP] = _RESET
    return tuple(rows)


_WAKE_ALL_SCRIPT: tuple[Op, ...] = _phase_ops({WINDOW_START_STEP: _net_on(0xF)})
_WAKE_A_SCRIPT: tuple[Op, ...] = _phase_ops({WINDOW_START_STEP: _net_on(0x1)})
_WAKE_RELEASE_SCRIPT: tuple[Op, ...] = _phase_ops(
    {WINDOW_START_STEP: _net_on(0x1), 8: _net_off(0x1)}
)
_RX_ERR_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        7: _rx_err(0x1),
        8: _rx_err(0x1),
        9: _rx_err(0x1),
        10: _rx_err(0x1),
        11: _rx_err(0x1),
        12: _net_on(0x1),
    }
)

# 16 결함 시나리오 + 의도된 한계 1종 — 구간 순서는 SCENARIO_ORDER 와 같다.
PHASE_SCRIPTS: dict[str, tuple[Op, ...]] = {
    "arb_lost_not_retried": _WAKE_ALL_SCRIPT,
    "arb_winner_highest_id": _WAKE_ALL_SCRIPT,
    "arb_lost_counts_tec": _WAKE_ALL_SCRIPT,
    "arb_collision_allowed": _WAKE_ALL_SCRIPT,
    "awb_missing": _WAKE_A_SCRIPT,
    "awb_sticky": _WAKE_A_SCRIPT,
    "passive_wake_sets_awb": _WAKE_A_SCRIPT,
    "rmr_bit_missing": _WAKE_A_SCRIPT,
    "rmr_bit_stuck_rs": _WAKE_RELEASE_SCRIPT,
    "src_id_wrong": _WAKE_A_SCRIPT,
    "reserved_bits_nonzero": _WAKE_A_SCRIPT,
    "payload_len_short": _WAKE_A_SCRIPT,
    "rx_error_not_counted": _RX_ERR_SCRIPT,
    "rx_error_counts_tec": _RX_ERR_SCRIPT,
    "rec_passive_not_entered": _RX_ERR_SCRIPT,
    "rec_not_decrementing": _RX_ERR_SCRIPT,
    LIMITATION_KEY: _WAKE_ALL_SCRIPT,
}

SCENARIO_LABELS: dict[str, str] = {
    "arb_lost_not_retried": "중재 패배 노드 재시도 안 함",
    "arb_winner_highest_id": "중재가 높은 슬롯 승리(역순)",
    "arb_lost_counts_tec": "중재 패배를 송신 오류로 세어 TEC 증가",
    "arb_collision_allowed": "중재 패배 노드도 같은 스텝에 송신",
    "awb_missing": "능동 기동 첫 PDU AWB=0",
    "awb_sticky": "능동 기동 비트가 다음 PDU 에도 남음",
    "passive_wake_sets_awb": "수동 기동인데 AWB=1",
    "rmr_bit_missing": "RM 인데 RMR=0",
    "rmr_bit_stuck_rs": "RS 인데 RMR=1(버스 전체 RM 재진입)",
    "src_id_wrong": "소스 ID 바이트 오류(+0x40)",
    "reserved_bits_nonzero": "예약 비트(bit3) 1",
    "payload_len_short": "PDU 길이 8→6",
    "rx_error_not_counted": "수신 오류를 REC 에 안 셈",
    "rx_error_counts_tec": "수신 오류를 TEC 에 셈",
    "rec_passive_not_entered": "REC > 127 인데 ERROR_PASSIVE 미진입",
    "rec_not_decrementing": "성공 수신이 REC 를 안 깎음",
    LIMITATION_KEY: "버스 부하 표본(관측 밖)",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "arb_lost_not_retried": "중재 패배 노드가 다음 스텝에 재시도 없이 주기를 넘긴다",
    "arb_winner_highest_id": "중재가 가장 높은 슬롯을 이긴 노드로 고른다",
    "arb_lost_counts_tec": "중재 패배마다 TEC 를 +8 올린다(송신 오류로 오인)",
    "arb_collision_allowed": "중재에서 진 노드도 같은 스텝에 자기 프레임을 보낸다",
    "awb_missing": "로컬 기동 뒤 첫 NM PDU 의 AWB 비트를 0 으로 보낸다",
    "awb_sticky": "능동 기동 AWB 비트를 첫 PDU 뒤에도 지우지 않는다",
    "passive_wake_sets_awb": "수동 기동으로 깨어난 노드가 첫 PDU 에 AWB=1 을 세운다",
    "rmr_bit_missing": "REPEAT_MESSAGE 상태에서 RMR 비트를 0 으로 보낸다",
    "rmr_bit_stuck_rs": "READY_SLEEP 상태에서 RMR 비트를 1 로 보낸다",
    "src_id_wrong": "소스 ID 바이트에 주소 +0x40 을 쓴다",
    "reserved_bits_nonzero": "제어 비트 벡터 예약 비트 bit3 을 1 로 보낸다",
    "payload_len_short": "NM PDU 길이를 8 대신 6 으로 보낸다",
    "rx_error_not_counted": "RX_ERR 버스트를 받아도 REC 를 올리지 않는다",
    "rx_error_counts_tec": "RX_ERR 버스트를 REC 대신 TEC 에 올린다",
    "rec_passive_not_entered": "REC > 127 이어도 ERROR_PASSIVE 로 안 간다",
    "rec_not_decrementing": "성공 수신이 REC 를 1 깎지 않는다",
    LIMITATION_KEY: "프레임이 나간 스텝마다 1+중재 패배 수를 표본으로 쌓는다(관측 밖)",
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
    "normal_contend_wake",
    "normal_payload_rxerr",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(17구간)",
    "normal_contend_wake": "경합·기동(구간 0~6)",
    "normal_payload_rxerr": "페이로드·수신 오류(구간 7~16)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_contend_wake": ALL_PHASES[:7],
    "normal_payload_rxerr": ALL_PHASES[7:],
}


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _ctx_of(op: Op) -> str:
    return describe_op(op)


def _step_detail(op: Op) -> str:
    kind, arg1, _arg2 = op
    if kind == OP_NET_REQ_ON:
        return f"NET_REQ_ON mask={arg1:02X} (로컬 요청)"
    if kind == OP_NET_REQ_OFF:
        return f"NET_REQ_OFF mask={arg1:02X} (요청 해제)"
    if kind == OP_RX_ERR:
        return f"RX_ERR mask={arg1:02X} (REC +{RX_ERR_BURST_COUNT * ERR_COUNTER_STEP})"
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
    """타임라인 1회 — 기준 버스와 결함 버스를 락스텝 대조한다."""
    identity = pick_identity(seed)
    ref = Bus(identity)
    flt = Bus(identity)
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
    epoch_counts: list[int] = []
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
        epoch_counts.append(int(row["epoch_count"]))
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
        "epoch_count_per_trial": _stats(epoch_counts),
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
        "bus_load_samples_flt": counters_flt.get("bus_load_samples", 0),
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
        "num_nodes": NUM_NODES,
        "timers_ms": {
            "nm_msg_cycle": NM_MSG_CYCLE_MS,
            "nm_repeat": NM_REPEAT_MS,
            "nm_timeout": NM_TIMEOUT_MS,
            "nm_wait_bus_sleep": NM_WAIT_BUS_SLEEP_MS,
        },
        "counters": {
            "err_counter_step": ERR_COUNTER_STEP,
            "rx_err_burst_count": RX_ERR_BURST_COUNT,
            "tec_passive_th": TEC_PASSIVE_TH,
            "rec_passive_th": REC_PASSIVE_TH,
        },
        "pdu": {
            "len": PDU_LEN,
            "cbv_rmr": CBV_RMR,
            "cbv_awb": CBV_AWB,
            "cbv_pni": CBV_PNI,
        },
        "nm_states": list(NM_STATES),
        "nm_awake": list(NM_AWAKE),
        "err_states": list(ERR_STATES),
        "addr_pools": {
            "node": [f"{a:02X}" for a in NODE_ADDR_POOL],
            "peer": [f"{a:02X}" for a in PEER_ADDR_POOL],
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
    bus = Bus(PROBE_IDENTITY)
    bus.faults = frozenset(faults)
    by_step: dict[int, Op] = {s: op for s, op in steps}
    last = max((s for s, _ in steps), default=0)
    end = until if until is not None else last + 18
    lines: list[str] = []
    for k in range(end + 1):
        op = by_step.get(k, _IDLE)
        bus.step(op, k)
        for line in bus.outputs:
            lines.append(f"@{k} {line}")
    obs = " ; ".join(lines) if lines else "-"
    return obs, MD.format_state(bus.state_key())


def _rx_err_steps(count: int = 5, mask: int = 0x1) -> list[tuple[int, Op]]:
    return [(k, _rx_err(mask)) for k in range(count)]


def _burst_then_wake_steps() -> list[tuple[int, Op]]:
    steps: list[tuple[int, Op]] = [(k, _rx_err(0x1)) for k in range(5)]
    steps.append((5, _net_on(0x1)))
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

    wake_steps: list[tuple[int, Op]] = [(1, _net_on(0x1))]
    wake_release_steps: list[tuple[int, Op]] = [
        (1, _net_on(0x1)),
        (2, _net_off(0x1)),
    ]
    all_wake_steps: list[tuple[int, Op]] = [(1, _net_on(0xF))]
    rx_err_steps = _rx_err_steps(5)
    burst_wake_steps = _burst_then_wake_steps()

    run("empty_view", [], until=0)
    run("wake_local_first_tx", wake_steps, until=1)
    run("wake_local_contention", wake_steps, until=4)
    run("all_wake_4way_contention", all_wake_steps, until=4)
    run("wake_release_to_ready_sleep", wake_release_steps, until=7)
    run("timeout_to_bus_sleep", wake_release_steps, until=25)
    run("rx_err_to_passive", rx_err_steps, until=5)
    run("rx_err_decay_after_rx", burst_wake_steps, until=10)
    run(
        "fault_arb_lost_not_retried",
        all_wake_steps,
        faults=("arb_lost_not_retried",),
        until=10,
    )
    run(
        "fault_arb_winner_highest_id",
        all_wake_steps,
        faults=("arb_winner_highest_id",),
        until=10,
    )
    run(
        "fault_arb_lost_counts_tec",
        all_wake_steps,
        faults=("arb_lost_counts_tec",),
        until=9,
    )
    run(
        "fault_arb_collision_allowed",
        all_wake_steps,
        faults=("arb_collision_allowed",),
        until=8,
    )
    run("fault_awb_missing", wake_steps, faults=("awb_missing",), until=8)
    run("fault_awb_sticky", wake_steps, faults=("awb_sticky",), until=12)
    run(
        "fault_passive_wake_sets_awb",
        wake_steps,
        faults=("passive_wake_sets_awb",),
        until=10,
    )
    run("fault_rmr_bit_missing", wake_steps, faults=("rmr_bit_missing",), until=8)
    run(
        "fault_rmr_bit_stuck_rs",
        wake_release_steps,
        faults=("rmr_bit_stuck_rs",),
        until=14,
    )
    run("fault_src_id_wrong", wake_steps, faults=("src_id_wrong",), until=8)
    run(
        "fault_reserved_bits_nonzero",
        wake_steps,
        faults=("reserved_bits_nonzero",),
        until=8,
    )
    run(
        "fault_payload_len_short",
        wake_steps,
        faults=("payload_len_short",),
        until=8,
    )
    run(
        "fault_rx_error_not_counted",
        rx_err_steps,
        faults=("rx_error_not_counted",),
        until=5,
    )
    run(
        "fault_rx_error_counts_tec",
        rx_err_steps,
        faults=("rx_error_counts_tec",),
        until=5,
    )
    run(
        "fault_rec_passive_not_entered",
        rx_err_steps,
        faults=("rec_passive_not_entered",),
        until=5,
    )
    run(
        "fault_rec_not_decrementing",
        burst_wake_steps,
        faults=("rec_not_decrementing",),
        until=10,
    )
    run(
        "fault_limit_bus_load_sample",
        all_wake_steps,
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
        "num_nodes": NUM_NODES,
        "nm_msg_cycle_ms": NM_MSG_CYCLE_MS,
        "nm_repeat_ms": NM_REPEAT_MS,
        "nm_timeout_ms": NM_TIMEOUT_MS,
        "nm_wait_bus_sleep_ms": NM_WAIT_BUS_SLEEP_MS,
        "err_counter_step": ERR_COUNTER_STEP,
        "rx_err_burst_count": RX_ERR_BURST_COUNT,
        "tec_passive_th": TEC_PASSIVE_TH,
        "rec_passive_th": REC_PASSIVE_TH,
        "pdu_len": PDU_LEN,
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
        "bus_load_samples_flt": sum(
            scenarios[k]["bus_load_samples_flt"] for k in scenario_order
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
        description="차량 SW QA #30 다중 노드 CAN NM 경합·페이로드 비트 검증 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-nm30/run.json"),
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
