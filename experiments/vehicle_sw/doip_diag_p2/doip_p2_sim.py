"""차량 SW QA #28 — DoIP 진단 라우팅·P2/P2* 응답 타임아웃 감독 결함 주입 시뮬레이션.

17구간 × 36스텝(100 ms 격자 · 61,200 ms) 합성 타임라인에서 기준·결함 가상
세그먼트를 락스텝 대조한다. 정상 3갈래 · 결함 16종 + 의도된 한계 1종 · 같은 시드
정상 대조 · 고정 프로브 25행 · 대표 추적을 만든다.

    python3 experiments/vehicle_sw/doip_diag_p2/doip_p2_sim.py \\
        --json reports/vehicle-sw-doip28/run.json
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

from experiments.vehicle_sw.doip_diag_p2 import doip_p2_model as MD
from experiments.vehicle_sw.doip_diag_p2.doip_p2_model import (
    ACK_BAD,
    ACK_LATENCY_STEPS,
    ACK_OK,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BCM_LA,
    DEFAULT_TRIALS,
    DID_POOL_NOTE,
    DOMAIN_ORDER,
    ECM_LA,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FWD_LATENCY_STEPS,
    GATEWAY_LA,
    INTERNAL_QUEUE_SAMPLES_PER_REQUEST,
    LIMITATION_KEY,
    NACK_INVALID_SA,
    NACK_UNKNOWN_TARGET,
    NODE_NAME_BY_LA,
    NRC_RESPONSE_PENDING,
    NUM_PHASES,
    OP_DIAG_RDBI,
    OP_DIAG_ROUTINE,
    OP_IDLE,
    OP_KINDS,
    OP_RA_CONFIRM,
    OP_RA_REQ,
    OP_RA_REQ_CONFIRM,
    OP_RESET,
    P2_MS,
    P2STAR_MS,
    PENDING_MAX,
    PHASE_STEPS,
    POS_SID_OFFSET,
    RA_CODE_CONFIRM,
    RA_CODE_SUCCESS,
    RA_CODE_UNSUPPORTED_TYPE,
    RA_RSP_LATENCY_STEPS,
    RESP_LATENCY_STEPS,
    ROUTINE_FINAL_DELAY_STEPS,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    SID_RDBI,
    SID_ROUTINE,
    STEP_MS,
    T_ACK_MS,
    T_CONFIRM_MS,
    T_RA_MS,
    TCU_LA,
    TESTER_LA,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    DiagIdentity,
    DiagMonitor,
    Op,
    Segment,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TITLE = MD.TITLE
EXPERIMENT = MD.EXPERIMENT
TRACE_SCENARIO = "pending_final_after_p2star"
TRACE_TRIAL = 0

NODE_ORDER: tuple[str, ...] = ("T", "G", "ECM", "TCU", "BCM")


def _node(la: int) -> str:
    name = NODE_NAME_BY_LA.get(la)
    if name is not None:
        return name
    return f"{la:04X}"


# ── 조작 만들기 ──────────────────────────────────────────────────────────────

_RESET: Op = (OP_RESET, 0, 0)
_IDLE: Op = (OP_IDLE, 0, 0)


def _ra_req() -> Op:
    return (OP_RA_REQ, 0, 0)


def _ra_req_confirm() -> Op:
    return (OP_RA_REQ_CONFIRM, 0, 0)


def _ra_confirm() -> Op:
    return (OP_RA_CONFIRM, 0, 0)


def _diag_rdbi(target: int) -> Op:
    return (OP_DIAG_RDBI, target, 0)


def _diag_routine(target: int) -> Op:
    return (OP_DIAG_ROUTINE, target, 0)


def _phase_ops(entries: dict[int, Op]) -> tuple[Op, ...]:
    rows = [_IDLE] * PHASE_STEPS
    rows[0] = _RESET
    for offset, op in entries.items():
        rows[offset] = op
    rows[WINDOW_END_STEP] = _RESET
    return tuple(rows)


_RA_DEFAULT_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        WINDOW_START_STEP: _ra_req(),
    }
)
_RA_CONFIRM_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        WINDOW_START_STEP: _ra_req_confirm(),
        WINDOW_START_STEP + 2: _ra_confirm(),
    }
)
_DIAG_RDBI_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _ra_req(),
        WINDOW_START_STEP: _diag_rdbi(ECM_LA),
    }
)
_DIAG_ROUTINE_SCRIPT: tuple[Op, ...] = _phase_ops(
    {
        1: _ra_req(),
        WINDOW_START_STEP: _diag_routine(ECM_LA),
    }
)

# 16 결함 시나리오 + 의도된 한계 1종 — 구간 순서는 SCENARIO_ORDER 와 같다.
PHASE_SCRIPTS: dict[str, tuple[Op, ...]] = {
    "ra_gateway_silent": _RA_DEFAULT_SCRIPT,
    "ra_wrong_response_code": _RA_DEFAULT_SCRIPT,
    "ra_wrong_tester_la": _RA_DEFAULT_SCRIPT,
    "ra_confirmation_loop": _RA_CONFIRM_SCRIPT,
    "ack_missing": _DIAG_RDBI_SCRIPT,
    "ack_wrong_code": _DIAG_RDBI_SCRIPT,
    "nack_for_valid_target": _DIAG_RDBI_SCRIPT,
    "forward_wrong_target": _DIAG_RDBI_SCRIPT,
    "response_wrong_source": _DIAG_RDBI_SCRIPT,
    "response_misrouted_tester": _DIAG_RDBI_SCRIPT,
    "response_missing": _DIAG_RDBI_SCRIPT,
    "response_after_p2": _DIAG_RDBI_SCRIPT,
    "response_wrong_sid": _DIAG_RDBI_SCRIPT,
    "pending_no_final": _DIAG_ROUTINE_SCRIPT,
    "pending_final_after_p2star": _DIAG_ROUTINE_SCRIPT,
    "pending_exceeds_max": _DIAG_ROUTINE_SCRIPT,
    LIMITATION_KEY: _DIAG_RDBI_SCRIPT,
}

SCENARIO_LABELS: dict[str, str] = {
    "ra_gateway_silent": "게이트웨이 라우팅 활성화 무응답",
    "ra_wrong_response_code": "활성화 응답 코드 오류(0x06)",
    "ra_wrong_tester_la": "활성화 응답 Tester LA 불일치",
    "ra_confirmation_loop": "2단계 활성화 확인 반복(0x11)",
    "ack_missing": "진단 메시지 ACK 누락",
    "ack_wrong_code": "진단 메시지 ACK 코드 오류",
    "nack_for_valid_target": "유효 대상에 NACK(0x03)",
    "forward_wrong_target": "진단 요청을 다른 ECU 로 전달",
    "response_wrong_source": "응답 출처 주소 불일치",
    "response_misrouted_tester": "응답을 다른 Tester LA 로 라우팅",
    "response_missing": "UDS 응답 없음(P2 타임아웃)",
    "response_after_p2": "P2 뒤 늦은 응답",
    "response_wrong_sid": "긍정 응답 SID 불일치",
    "pending_no_final": "0x78 뒤 최종 응답 없음(P2* 타임아웃)",
    "pending_final_after_p2star": "0x78 뒤 P2* 지난 최종 응답",
    "pending_exceeds_max": "0x78 횟수 상한 초과(6회)",
    LIMITATION_KEY: "ECU 내부 큐 깊이 표본(관측 밖)",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "ra_gateway_silent": (
        "0x0005 에 게이트웨이가 0x0006 을 보내지 않음 → T_RA 300 ms 타임아웃"
    ),
    "ra_wrong_response_code": (
        "0x0006 응답 코드를 0x10 대신 0x06(지원하지 않는 활성화 타입)으로 보냄"
    ),
    "ra_wrong_tester_la": ("0x0006 의 Tester LA 를 0x0E80 대신 0x0E81 로 보냄"),
    "ra_confirmation_loop": (
        "활성화 타입 0xE0 의 확인 0x0005 뒤에도 0x11(확인 필요)을 다시 보냄"
    ),
    "ack_missing": ("0x8001 요청 뒤 0x8002 ACK 를 보내지 않음 → T_ACK 100 ms 타임아웃"),
    "ack_wrong_code": "0x8002 ACK 코드를 0x00 대신 0x10 으로 보냄",
    "nack_for_valid_target": (
        "존재하는 대상 ECU 요청에 0x8002 대신 0x8003 NACK 코드 0x03"
    ),
    "forward_wrong_target": (
        "ECM(0x0100) 대상 요청을 TCU(0x0200)로 전달 → TCU 가 응답"
    ),
    "response_wrong_source": "ECM 요청에 BCM(0x0300) 논리 주소로 응답",
    "response_misrouted_tester": ("ECU 응답을 Tester 0x0E80 대신 0x0E81 로 라우팅"),
    "response_missing": ("ECM 이 긍정 응답을 보내지 않음 → P2 200 ms 타임아웃"),
    "response_after_p2": ("ECM 이 요청 +300 ms 에 긍정 응답 → P2 타임아웃 뒤 도착"),
    "response_wrong_sid": "0x22 요청에 SID 0x63(0x62 대신)으로 응답",
    "pending_no_final": (
        "0x31 루틴 요청에 0x78 만 보내고 최종 응답 없음 → P2* 1,500 ms 타임아웃"
    ),
    "pending_final_after_p2star": ("0x78 뒤 최종 응답을 P2* +100 ms 에 보냄"),
    "pending_exceeds_max": ("0x31 요청에 NRC 0x78 을 6회 보냄(합성 상한 5회)"),
    LIMITATION_KEY: ("전달마다 내부 진단 큐 깊이 표본 4개를 쌓지만 출력은 기준과 같음"),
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
    "normal_routing_flow",
    "normal_diag_flow",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(17구간)",
    "normal_routing_flow": "라우팅 활성화(4구간)",
    "normal_diag_flow": "진단·응답 타이머(13구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_routing_flow": ALL_PHASES[:4],
    "normal_diag_flow": ALL_PHASES[4:],
}


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _ctx_of(op: Op) -> str:
    kind, la, _arg = op
    if kind in (OP_DIAG_RDBI, OP_DIAG_ROUTINE):
        return f"{kind} tgt={_node(la)}"
    return kind


def _step_detail(op: Op) -> str:
    kind, la, _arg = op
    if kind == OP_RA_REQ:
        return "RA_REQ 0x0005 type=00"
    if kind == OP_RA_REQ_CONFIRM:
        return "RA_REQ 0x0005 type=E0"
    if kind == OP_RA_CONFIRM:
        return "RA_CONFIRM 0x0005 type=E0"
    if kind == OP_DIAG_RDBI:
        return f"DIAG_RDBI tgt={_node(la)} (0x8001 22)"
    if kind == OP_DIAG_ROUTINE:
        return f"DIAG_ROUTINE tgt={_node(la)} (0x8001 31 01)"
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
    """타임라인 1회 — 기준 세그먼트와 결함 세그먼트를 락스텝 대조한다."""
    identity = pick_identity(seed)
    ref = Segment(identity)
    flt = Segment(identity)
    mon = DiagMonitor()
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


def _summarize_normal(family: str, results: Sequence[dict[str, Any]]) -> dict[str, Any]:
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
        int(round(recovery_latency_stats["median"])) if recovery_latency_stats else None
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
        "internal_queue_samples_flt": counters_flt.get("internal_queue_samples", 0),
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
            "t_ra": T_RA_MS,
            "t_confirm": T_CONFIRM_MS,
            "t_ack": T_ACK_MS,
            "p2": P2_MS,
            "p2star": P2STAR_MS,
        },
        "pending_max": PENDING_MAX,
        "latencies_steps": {
            "ra_rsp": RA_RSP_LATENCY_STEPS,
            "ack": ACK_LATENCY_STEPS,
            "fwd": FWD_LATENCY_STEPS,
            "resp": RESP_LATENCY_STEPS,
            "routine_final_delay": ROUTINE_FINAL_DELAY_STEPS,
        },
        "internal_queue_samples_per_request": (INTERNAL_QUEUE_SAMPLES_PER_REQUEST),
        "logical_addresses": {
            "tester": f"{TESTER_LA:04X}",
            "gateway": f"{GATEWAY_LA:04X}",
            "ecm": f"{ECM_LA:04X}",
            "tcu": f"{TCU_LA:04X}",
            "bcm": f"{BCM_LA:04X}",
        },
        "payload_types": {
            "ra_req": "0005",
            "ra_rsp": "0006",
            "diag": "8001",
            "ack": "8002",
            "nack": "8003",
        },
        "ra_codes": {
            "success": f"{RA_CODE_SUCCESS:02X}",
            "confirm": f"{RA_CODE_CONFIRM:02X}",
            "unsupported_type": f"{RA_CODE_UNSUPPORTED_TYPE:02X}",
        },
        "ack_codes": {"ok": f"{ACK_OK:02X}", "bad": f"{ACK_BAD:02X}"},
        "nack_codes": {
            "invalid_sa": f"{NACK_INVALID_SA:02X}",
            "unknown_target": f"{NACK_UNKNOWN_TARGET:02X}",
        },
        "uds": {
            "rdbi": f"{SID_RDBI:02X}",
            "routine": f"{SID_ROUTINE:02X}",
            "pos_offset": f"{POS_SID_OFFSET:02X}",
            "nrc_pending": f"{NRC_RESPONSE_PENDING:02X}",
        },
        "did_pool": [f"{d:04X}" for d in MD.DIDS],
        "rid_pool": [f"{r:04X}" for r in MD.RIDS],
        "note": DID_POOL_NOTE,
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


PROBE_IDENTITY: DiagIdentity = pick_identity(BASE_SEED)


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
    state = seg.state_key()
    pend = state[3]
    if pend is None:
        pend_s = "-"
    else:
        pend_s = f"{_node(pend[0])}:{pend[1]:02X}:{pend[2]}:{pend[3]}"
    st_s = f"ra={state[0]} route={int(bool(state[1]))} res={state[2]} pend={pend_s}"
    obs = " ; ".join(lines) if lines else "-"
    return obs, st_s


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

    ra_steps: list[tuple[int, Op]] = [(1, _ra_req())]
    rdbi_steps: list[tuple[int, Op]] = [
        (1, _ra_req()),
        (4, _diag_rdbi(ECM_LA)),
    ]
    routine_steps: list[tuple[int, Op]] = [
        (1, _ra_req()),
        (4, _diag_routine(ECM_LA)),
    ]
    confirm_steps: list[tuple[int, Op]] = [
        (1, _ra_req_confirm()),
        (3, _ra_confirm()),
    ]

    run("empty_view", [], until=0)
    run("ra_default_ok", ra_steps, until=3)
    run("ra_central_first", [(1, _ra_req_confirm())], until=3)
    run("ra_central_confirm_ok", confirm_steps, until=5)
    run(
        "fault_ra_gateway_silent",
        ra_steps,
        faults=("ra_gateway_silent",),
        until=6,
    )
    run(
        "fault_ra_wrong_response_code",
        ra_steps,
        faults=("ra_wrong_response_code",),
        until=3,
    )
    run(
        "fault_ra_wrong_tester_la",
        ra_steps,
        faults=("ra_wrong_tester_la",),
        until=3,
    )
    run(
        "fault_ra_confirmation_loop",
        confirm_steps,
        faults=("ra_confirmation_loop",),
        until=5,
    )
    run("diag_before_activation", [(1, _diag_rdbi(ECM_LA))], until=4)
    run(
        "diag_unknown_target",
        [(1, _ra_req()), (4, _diag_rdbi(0x0999))],
        until=7,
    )
    run("rdbi_ok", rdbi_steps, until=8)
    run("routine_ok", routine_steps, until=11)
    run("fault_ack_missing", rdbi_steps, faults=("ack_missing",), until=8)
    run(
        "fault_ack_wrong_code",
        rdbi_steps,
        faults=("ack_wrong_code",),
        until=8,
    )
    run(
        "fault_nack_for_valid_target",
        rdbi_steps,
        faults=("nack_for_valid_target",),
        until=8,
    )
    run(
        "fault_forward_wrong_target",
        rdbi_steps,
        faults=("forward_wrong_target",),
        until=8,
    )
    run(
        "fault_response_wrong_source",
        rdbi_steps,
        faults=("response_wrong_source",),
        until=8,
    )
    run(
        "fault_response_misrouted_tester",
        rdbi_steps,
        faults=("response_misrouted_tester",),
        until=8,
    )
    run(
        "fault_response_missing",
        rdbi_steps,
        faults=("response_missing",),
        until=10,
    )
    run(
        "fault_response_after_p2",
        rdbi_steps,
        faults=("response_after_p2",),
        until=10,
    )
    run(
        "fault_response_wrong_sid",
        rdbi_steps,
        faults=("response_wrong_sid",),
        until=8,
    )
    run(
        "fault_pending_no_final",
        routine_steps,
        faults=("pending_no_final",),
        until=23,
    )
    run(
        "fault_pending_final_after_p2star",
        routine_steps,
        faults=("pending_final_after_p2star",),
        until=24,
    )
    run(
        "fault_pending_exceeds_max",
        routine_steps,
        faults=("pending_exceeds_max",),
        until=16,
    )
    run(
        "fault_limit_queue_depth",
        rdbi_steps,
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
        "t_ra_ms": T_RA_MS,
        "t_confirm_ms": T_CONFIRM_MS,
        "t_ack_ms": T_ACK_MS,
        "p2_ms": P2_MS,
        "p2star_ms": P2STAR_MS,
        "pending_max": PENDING_MAX,
        "internal_queue_samples_per_request": (INTERNAL_QUEUE_SAMPLES_PER_REQUEST),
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
        "internal_queue_samples_flt": sum(
            scenarios[k]["internal_queue_samples_flt"] for k in scenario_order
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
        description="차량 SW QA #28 DoIP 진단 라우팅·P2/P2* 타임아웃 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-doip28/run.json"),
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
