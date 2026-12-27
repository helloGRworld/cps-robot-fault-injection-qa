"""차량 SW QA #27 — DoIP 차량 식별·엔티티 상태 질의 결함 주입 시뮬레이션.

17구간 × 20스텝(100 ms 격자 · 34,000 ms) 합성 타임라인에서 기준·결함 가상
세그먼트를 락스텝 대조한다. 정상 3갈래 · 결함 16종 + 의도된 한계 1종 ·
같은 시드 정상 대조 · 고정 프로브 34행 · 대표 추적을 만든다.

    python3 experiments/vehicle_sw/doip_identification/doip_id_sim.py \\
        --json reports/vehicle-sw-doip27/run.json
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

from experiments.vehicle_sw.doip_identification import doip_id_model as MD
from experiments.vehicle_sw.doip_identification.doip_id_model import (
    ANNOUNCE_COUNT,
    ANNOUNCE_INTERVAL_MS,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BODY_LA,
    CHASSIS_LA,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    DUPLICATE_MULTIPLIER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    GATEWAY_LA,
    LIMITATION_KEY,
    MAX_DATA_SIZE,
    NODE_ORDER,
    NUM_PHASES,
    OP_IDLE,
    OP_KINDS,
    OP_POWER_ON,
    OP_POWERMODE_REQ,
    OP_REQ_VID,
    OP_REQ_VID_EID,
    OP_REQ_VID_VIN,
    OP_RESET,
    OP_SET_POWER,
    OP_STATUS_REQ,
    PHASE_STEPS,
    POWER_NOT_READY,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    UDP_SAMPLES_PER_FRAME,
    VIN_LENGTH,
    VIN_PREFIX,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    DiscoveryMonitor,
    Op,
    Segment,
    VehicleIdentity,
    format_probe,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

TITLE = MD.TITLE
EXPERIMENT = MD.EXPERIMENT
TRACE_SCENARIO = "announcement_wrong_vin"
TRACE_TRIAL = 0

EID_SEL_GATEWAY = 0
EID_SEL_UNKNOWN = 1
VIN_SEL_VEHICLE = 0
VIN_SEL_OTHER = 1


# ── 조작 만들기 ──────────────────────────────────────────────────────────────

_RESET: Op = (OP_RESET, 0, 0)
_IDLE: Op = (OP_IDLE, 0, 0)


def _power_on() -> Op:
    return (OP_POWER_ON, 0, 0)


def _set_power(la: int, mode: int) -> Op:
    return (OP_SET_POWER, la, mode)


def _req_vid() -> Op:
    return (OP_REQ_VID, 0, 0)


def _req_vid_eid(selector: int) -> Op:
    return (OP_REQ_VID_EID, 0, selector)


def _req_vid_vin(selector: int) -> Op:
    return (OP_REQ_VID_VIN, 0, selector)


def _status_req(la: int) -> Op:
    return (OP_STATUS_REQ, la, 0)


def _powermode_req(la: int) -> Op:
    return (OP_POWERMODE_REQ, la, 0)


def _phase_ops(entries: dict[int, Op]) -> tuple[Op, ...]:
    rows = [_IDLE] * PHASE_STEPS
    rows[0] = _RESET
    for offset, op in entries.items():
        rows[offset] = op
    rows[WINDOW_END_STEP] = _RESET
    return tuple(rows)


_ANNOUNCE_SCRIPT: tuple[Op, ...] = _phase_ops({7: _power_on()})


def _discovery_script(request: Op) -> tuple[Op, ...]:
    return _phase_ops({1: _power_on(), 8: request})


_POWER_MODE_SCRIPT: tuple[Op, ...] = _phase_ops({
    1: _power_on(),
    7: _set_power(CHASSIS_LA, POWER_NOT_READY),
    8: _powermode_req(CHASSIS_LA),
})

# 16 결함 시나리오 + 의도된 한계 1종 — 구간 순서는 SCENARIO_ORDER 와 같다.
PHASE_SCRIPTS: dict[str, tuple[Op, ...]] = {
    "announcement_missing": _ANNOUNCE_SCRIPT,
    "announcement_duplicate": _ANNOUNCE_SCRIPT,
    "announcement_wrong_vin": _ANNOUNCE_SCRIPT,
    "announcement_wrong_la": _ANNOUNCE_SCRIPT,
    "announcement_wrong_eid": _ANNOUNCE_SCRIPT,
    "announcement_wrong_far": _ANNOUNCE_SCRIPT,
    "vid_req_node_silent": _discovery_script(_req_vid()),
    "duplicate_vid_response": _discovery_script(_req_vid()),
    "vid_response_wrong_gid": _discovery_script(_req_vid()),
    "eid_filter_ignored": _discovery_script(_req_vid_eid(EID_SEL_GATEWAY)),
    "eid_unknown_answered": _discovery_script(_req_vid_eid(EID_SEL_UNKNOWN)),
    "vin_filter_ignored": _phase_ops({
        1: _power_on(),
        8: _req_vid_vin(VIN_SEL_VEHICLE),
        9: _req_vid_vin(VIN_SEL_OTHER),
    }),
    "entity_status_ignored": _discovery_script(_status_req(GATEWAY_LA)),
    "entity_status_overreports_sockets": _discovery_script(
        _status_req(GATEWAY_LA)
    ),
    "power_mode_always_ready": _POWER_MODE_SCRIPT,
    "power_mode_request_ignored": _POWER_MODE_SCRIPT,
    LIMITATION_KEY: _discovery_script(_req_vid()),
}

SCENARIO_LABELS: dict[str, str] = {
    "announcement_missing": "차량 안내 미송신(게이트웨이)",
    "announcement_duplicate": "차량 안내 중복 송신(게이트웨이)",
    "announcement_wrong_vin": "차량 안내 VIN 불일치",
    "announcement_wrong_la": "차량 안내 논리 주소 오류",
    "announcement_wrong_eid": "차량 안내 EID 오류",
    "announcement_wrong_far": "차량 안내 FAR 0x00 오류",
    "vid_req_node_silent": "방송 식별 요청에 노드 무응답",
    "duplicate_vid_response": "방송 식별 응답 중복",
    "vid_response_wrong_gid": "식별 응답 GID 불일치",
    "eid_filter_ignored": "EID 지정 요청 필터 무시",
    "eid_unknown_answered": "모르는 EID 에 응답",
    "vin_filter_ignored": "VIN 지정 요청 필터 무시",
    "entity_status_ignored": "엔티티 상태 요청 무응답",
    "entity_status_overreports_sockets": "엔티티 상태 소켓 수 과대 보고",
    "power_mode_always_ready": "전원 모드 항상 READY 응답",
    "power_mode_request_ignored": "전원 모드 질의 무응답",
    LIMITATION_KEY: "UDP 수신 버퍼 드롭 표본(관측 불가)",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "announcement_missing": (
        "전원 인가 뒤 게이트웨이 차량 안내 3회를 보내지 않음"
    ),
    "announcement_duplicate": (
        "게이트웨이 차량 안내를 매 회차 두 번씩(6회) 보냄"
    ),
    "announcement_wrong_vin": (
        "게이트웨이 안내의 VIN 마지막 자리를 +1 로 바꿔 보냄"
    ),
    "announcement_wrong_la": (
        "게이트웨이 안내의 논리 주소를 0xE000 대신 0x0001 로 보냄"
    ),
    "announcement_wrong_eid": (
        "게이트웨이 안내의 EID 를 샤시 EID 로 보냄"
    ),
    "announcement_wrong_far": (
        "게이트웨이 안내의 Further Action Required 를 0x00 으로 보냄"
    ),
    "vid_req_node_silent": (
        "0x0001 방송 요청에 샤시 C 가 응답하지 않음"
    ),
    "duplicate_vid_response": (
        "0x0001 방송 요청에 바디 B 가 응답을 두 번 보냄"
    ),
    "vid_response_wrong_gid": (
        "0x0001 응답에서 샤시 C 의 GID 를 다른 값(+1)으로 보냄"
    ),
    "eid_filter_ignored": (
        "0x0002 게이트웨이 EID 지정 요청에 C·B 도 응답"
    ),
    "eid_unknown_answered": (
        "0x0002 모르는 EID 지정 요청에 샤시 C 가 응답"
    ),
    "vin_filter_ignored": (
        "0x0003 은 맞는 VIN 에 응답, 다른 VIN 요청에도 게이트웨이가 응답"
    ),
    "entity_status_ignored": (
        "0x4001 게이트웨이 엔티티 상태 요청에 응답 없음"
    ),
    "entity_status_overreports_sockets": (
        "0x4002 최대 동시 TCP 소켓을 4 대신 8 로 보고"
    ),
    "power_mode_always_ready": (
        "전원 모드 0x00(NOT_READY)인데 0x4004 가 0x01 로 응답"
    ),
    "power_mode_request_ignored": (
        "0x4003 전원 모드 질의에 응답 없음"
    ),
    LIMITATION_KEY: (
        "UDP 수신 프레임마다 버퍼 드롭 표본 4개 적재(관측 변화 없음)"
    ),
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
        specs.append(
            ScenarioSpec(
                key=key,
                switch=key,
                label=SCENARIO_LABELS[key],
                domain=(
                    "—" if key == LIMITATION_KEY else FAULT_DOMAINS[key]
                ),
                description=SCENARIO_DESCRIPTIONS[key],
                fault_start_ms=base + WINDOW_START_STEP * STEP_MS,
                fault_end_ms=base + WINDOW_END_STEP * STEP_MS,
                limitation=key == LIMITATION_KEY,
            )
        )
    return tuple(specs)


SCENARIOS: tuple[ScenarioSpec, ...] = _build_scenarios()
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_flow",
    "normal_discovery_flow",
    "normal_entity_power_flow",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(17구간)",
    "normal_discovery_flow": "차량 안내·식별(12구간)",
    "normal_entity_power_flow": "엔티티 상태·전원 모드(5구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_discovery_flow": ALL_PHASES[:12],
    "normal_entity_power_flow": ALL_PHASES[12:],
}


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _resolve_op(op: Op, identity: VehicleIdentity) -> Op:
    """EID 선택자(-1/0/1)를 현재 시드의 차량 식별자 EID 로 채운다."""
    kind, la, arg = op
    if kind == OP_REQ_VID_EID:
        eid = (
            identity.eid_gateway
            if arg == EID_SEL_GATEWAY
            else identity.eid_unknown
        )
        return (OP_REQ_VID_EID, la, eid)
    return op


def _ctx_of(op: Op) -> str:
    kind, la, arg = op
    if kind == OP_SET_POWER:
        return f"SET_POWER la={la:04X} mode={arg:02X}"
    if kind == OP_REQ_VID_EID:
        return f"REQ_VID_EID eid={arg:012X}"
    if kind == OP_REQ_VID_VIN:
        return f"REQ_VID_VIN sel={arg}"
    if kind == OP_STATUS_REQ:
        return f"STATUS_REQ la={la:04X}"
    if kind == OP_POWERMODE_REQ:
        return f"POWERMODE_REQ la={la:04X}"
    return kind


def _step_detail(op: Op) -> str:
    kind, la, arg = op
    if kind == OP_POWER_ON:
        return "POWER_ON"
    if kind == OP_SET_POWER:
        return f"SET_POWER la={la:04X} mode={arg:02X}"
    if kind == OP_REQ_VID:
        return "REQ_VID (0x0001 방송)"
    if kind == OP_REQ_VID_EID:
        return f"REQ_VID_EID eid={arg:012X}"
    if kind == OP_REQ_VID_VIN:
        which = "vehicle" if arg == VIN_SEL_VEHICLE else "other"
        return f"REQ_VID_VIN ({which})"
    if kind == OP_STATUS_REQ:
        return f"STATUS_REQ la={la:04X}"
    if kind == OP_POWERMODE_REQ:
        return f"POWERMODE_REQ la={la:04X}"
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
    mon = DiscoveryMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []

    ops = 0
    op_counts: dict[str, int] = {k: 0 for k in OP_KINDS}
    out_of_window_fault_events = 0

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

        op = _resolve_op(step.op, identity)
        op_counts[op[0]] += 1
        if op[0] != OP_IDLE:
            ops += 1
        ref.step(op, step.t_ms)
        flt.step(op, step.t_ms)

        log_before = len(mon.fault_log)
        mon.checkpoint(
            step.t_ms,
            _ctx_of(op),
            ref_view=ref.view(),
            flt_view=flt.view(),
        )
        for when, reason in mon.fault_log[log_before:]:
            emit(when, "fault", reason)
            if has_faults and not (f_start <= when < f_end):
                out_of_window_fault_events += 1
        if collect_trace:
            r_out = format_probe(ref.view())
            f_out = format_probe(flt.view())
            emit(
                step.t_ms,
                "step",
                f"{_step_detail(op)} | ref={r_out} | flt={f_out}",
            )

    first_event_t = (
        min(when for when, _ in mon.fault_log) if mon.fault_log else None
    )
    last_event_t = (
        max(when for when, _ in mon.fault_log) if mon.fault_log else None
    )
    recovered = True
    recovery_time_ms: int | None = None
    recovery_latency_ms: int | None = None
    if mon.fault_log:
        if mon.latched:
            recovered = False
        elif last_event_t is not None and mon.latched_cleared_t is not None:
            rt = max(last_event_t + ANOMALY_LATCH_MS, mon.latched_cleared_t)
            recovered = rt < END_MS
            recovery_time_ms = rt if recovered else None
            recovery_latency_ms = rt - last_event_t if recovered else None
        else:
            recovered = False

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
    state_digest = hashlib.sha256(
        digest_payload.encode("utf-8")
    ).hexdigest()[:16]

    return {
        "seed": seed,
        "seen_reasons": sorted(mon.fault_times),
        "reason_times": {
            k: mon.fault_times[k] for k in sorted(mon.fault_times)
        },
        "fault_counts": {
            k: mon.fault_counts[k] for k in sorted(mon.fault_counts)
        },
        "event_count": len(mon.fault_log),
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


def _sum_dict(
    results: Sequence[dict[str, Any]], name: str
) -> dict[str, int]:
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
        "counters_ref_total": {
            k: counter_totals[k] for k in sorted(counter_totals)
        },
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
        if int(row["event_count"]) > 0
        or not bool(row["state_converged_end"])
    )

    def total(name: str) -> int:
        return _sum_metric(results, name)

    first_stats = _stats(first_times)
    first_detection = (
        int(round(first_stats["median"])) if first_stats else None
    )
    last_stats = _stats(last_times)
    last_event = int(round(last_stats["median"])) if last_stats else None
    recovery_stats = _stats(recovery_times)
    recovery_median = (
        int(round(recovery_stats["median"])) if recovery_stats else None
    )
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
        {
            FAULT_DOMAINS[reason]
            for reason in reason_totals
            if reason in FAULT_DOMAINS
        }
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
        "fault_counts_total": {
            k: reason_totals[k] for k in sorted(reason_totals)
        },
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
        "udp_samples_flt": counters_flt.get("udp_rx_samples", 0),
        "out_of_window_false_alarm_trials": out_of_window,
        "state_converged_end": converged_end,
        "distinct_digests": len(
            {str(r["state_digest_end"]) for r in results}
        ),
        "state_digest_end": sorted(
            {str(r["state_digest_end"]) for r in results}
        )[0],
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
        "announce_count": ANNOUNCE_COUNT,
        "announce_interval_ms": ANNOUNCE_INTERVAL_MS,
        "duplicate_multiplier": DUPLICATE_MULTIPLIER,
        "udp_samples_per_frame": UDP_SAMPLES_PER_FRAME,
        "vin_length": VIN_LENGTH,
        "vin_prefix": VIN_PREFIX,
        "node_order": list(NODE_ORDER),
        "logical_addresses": {
            "gateway": f"{GATEWAY_LA:04X}",
            "chassis": f"{CHASSIS_LA:04X}",
            "body": f"{BODY_LA:04X}",
        },
        "node_types": {"gateway": "00", "node": "01"},
        "max_sockets": {"gateway": 4, "chassis": 1, "body": 1},
        "overreport_sockets": 8,
        "max_data_size": MAX_DATA_SIZE,
        "far": {"no_action": "00", "routing_activation": "10"},
        "sync_ok": "00",
        "power_modes": {"not_ready": "00", "ready": "01"},
        "payload_types": {
            "vid_req": "0001",
            "vid_req_eid": "0002",
            "vid_req_vin": "0003",
            "vid_rsp": "0004",
            "entity_status_req": "4001",
            "entity_status_rsp": "4002",
            "powermode_req": "4003",
            "powermode_rsp": "4004",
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
    sample_seed = _trial_seed(base_seed, 3, 0)
    return {
        "base_seed": str(base_seed),
        "seed_for_0": f"{seed_for(base_seed, 0):016X}",
        "seed_for_1": f"{seed_for(base_seed, 1):016X}",
        "trace_seed": str(sample_seed),
        "base_identity": pick_identity(base_seed).as_dict(),
        "trace_identity": pick_identity(sample_seed).as_dict(),
    }


PROBE_IDENTITY: VehicleIdentity = pick_identity(BASE_SEED)


def _probe_run(
    steps: Sequence[tuple[int, Op]],
    faults: Sequence[str] = (),
    fault_from: int | None = None,
) -> tuple[Segment, str]:
    seg = Segment(PROBE_IDENTITY)
    if not faults:
        seg.faults = EMPTY_FAULTS
    for t_ms, op in steps:
        if faults and fault_from is None:
            seg.faults = frozenset(faults)
        elif faults and fault_from is not None:
            seg.faults = (
                frozenset(faults) if t_ms >= fault_from else EMPTY_FAULTS
            )
        seg.step(_resolve_op(op, PROBE_IDENTITY), t_ms)
    return seg, format_probe(seg.view())


def _settled(t_end: int = 400) -> list[tuple[int, Op]]:
    """전원 인가 뒤 안내 3회(100·200·300 ms)가 끝난 시점까지의 준비 스텝."""
    steps: list[tuple[int, Op]] = [(0, _power_on())]
    for t in range(100, t_end, STEP_MS):
        steps.append((t, _IDLE))
    return steps


def _probe_request(
    request: Op,
    *,
    faults: Sequence[str] = (),
    powered: bool = True,
) -> str:
    if powered:
        steps = _settled()
    else:
        steps = []
    steps.append((400 if powered else 0, request))
    _seg, detail = _probe_run(steps, faults=faults)
    return detail


def build_probe_vectors() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(name: str, detail: str) -> None:
        rows.append({"name": name, "detail": detail})

    def run(
        name: str,
        steps: Sequence[tuple[int, Op]],
        faults: Sequence[str] = (),
        fault_from: int | None = None,
    ) -> None:
        _seg, detail = _probe_run(steps, faults=faults, fault_from=fault_from)
        add(name, detail)

    add("empty_view", _probe_run([])[1])
    run("announce_all_nodes", [(0, _power_on()), (100, _IDLE)])
    run(
        "announce_second_slot",
        [(0, _power_on()), (100, _IDLE), (200, _IDLE)],
    )
    run(
        "announce_finished_silent",
        [(0, _power_on()), (100, _IDLE), (200, _IDLE), (300, _IDLE),
         (400, _IDLE)],
    )
    run(
        "announce_after_reset_silent",
        [(0, _power_on()), (100, _IDLE), (200, _RESET), (300, _IDLE)],
    )
    run(
        "fault_announcement_missing",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_missing",),
    )
    run(
        "fault_announcement_duplicate",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_duplicate",),
    )
    run(
        "fault_announcement_wrong_vin",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_wrong_vin",),
    )
    run(
        "fault_announcement_wrong_la",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_wrong_la",),
    )
    run(
        "fault_announcement_wrong_eid",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_wrong_eid",),
    )
    run(
        "fault_announcement_wrong_far",
        [(0, _power_on()), (100, _IDLE)],
        faults=("announcement_wrong_far",),
    )
    add("vid_broadcast_all", _probe_request(_req_vid()))
    add(
        "vid_eid_gateway_only",
        _probe_request(_req_vid_eid(EID_SEL_GATEWAY)),
    )
    add(
        "vid_eid_unknown_silent",
        _probe_request(_req_vid_eid(EID_SEL_UNKNOWN)),
    )
    add(
        "vid_vin_match_all",
        _probe_request(_req_vid_vin(VIN_SEL_VEHICLE)),
    )
    add(
        "vid_vin_other_silent",
        _probe_request(_req_vid_vin(VIN_SEL_OTHER)),
    )
    add(
        "vid_before_power_on_silent",
        _probe_request(_req_vid(), powered=False),
    )
    add(
        "fault_vid_req_node_silent",
        _probe_request(_req_vid(), faults=("vid_req_node_silent",)),
    )
    add(
        "fault_duplicate_vid_response",
        _probe_request(_req_vid(), faults=("duplicate_vid_response",)),
    )
    add(
        "fault_vid_response_wrong_gid",
        _probe_request(_req_vid(), faults=("vid_response_wrong_gid",)),
    )
    add(
        "fault_eid_filter_ignored",
        _probe_request(
            _req_vid_eid(EID_SEL_GATEWAY), faults=("eid_filter_ignored",)
        ),
    )
    add(
        "fault_eid_unknown_answered",
        _probe_request(
            _req_vid_eid(EID_SEL_UNKNOWN), faults=("eid_unknown_answered",)
        ),
    )
    add(
        "fault_vin_filter_ignored",
        _probe_request(
            _req_vid_vin(VIN_SEL_OTHER), faults=("vin_filter_ignored",)
        ),
    )
    add("status_gateway", _probe_request(_status_req(GATEWAY_LA)))
    add("status_chassis", _probe_request(_status_req(CHASSIS_LA)))
    add("status_body", _probe_request(_status_req(BODY_LA)))
    add(
        "fault_entity_status_ignored",
        _probe_request(
            _status_req(GATEWAY_LA), faults=("entity_status_ignored",)
        ),
    )
    add(
        "fault_entity_status_overreports_sockets",
        _probe_request(
            _status_req(GATEWAY_LA),
            faults=("entity_status_overreports_sockets",),
        ),
    )
    add("powermode_ready", _probe_request(_powermode_req(CHASSIS_LA)))
    add(
        "powermode_not_ready_after_set",
        _probe_run([
            *_settled(),
            (400, _set_power(CHASSIS_LA, POWER_NOT_READY)),
            (500, _powermode_req(CHASSIS_LA)),
        ])[1],
    )
    add(
        "powermode_before_power_on",
        _probe_request(_powermode_req(CHASSIS_LA), powered=False),
    )
    add(
        "fault_power_mode_always_ready",
        _probe_run(
            [
                *_settled(),
                (400, _set_power(CHASSIS_LA, POWER_NOT_READY)),
                (500, _powermode_req(CHASSIS_LA)),
            ],
            faults=("power_mode_always_ready",),
        )[1],
    )
    add(
        "fault_power_mode_request_ignored",
        _probe_request(
            _powermode_req(CHASSIS_LA),
            faults=("power_mode_request_ignored",),
        ),
    )
    add(
        "limitation_samples_same_view",
        _probe_run(
            [*_settled(), (400, _req_vid())],
            faults=(LIMITATION_KEY,),
            fault_from=400,
        )[1],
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
        "announce_count": ANNOUNCE_COUNT,
        "announce_interval_ms": ANNOUNCE_INTERVAL_MS,
        "udp_samples_per_frame": UDP_SAMPLES_PER_FRAME,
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
        "kinds": dict(
            sorted(Counter(e["kind"] for e in run["trace"]).items())
        ),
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
    target_keys = [
        k for k in scenario_order if not scenarios[k]["limitation"]
    ]
    limit_keys = [k for k in scenario_order if scenarios[k]["limitation"]]
    target_trials = sum(scenarios[k]["trials"] for k in target_keys)
    detected = sum(scenarios[k]["detected"] for k in target_keys)
    isolated = sum(scenarios[k]["isolated"] for k in target_keys)
    recovered = sum(scenarios[k]["recovered"] for k in target_keys)
    limit_trials = sum(scenarios[k]["trials"] for k in limit_keys)
    limit_detected = sum(scenarios[k]["detected"] for k in limit_keys)
    control_trials = sum(
        scenarios[k]["control_trials"] for k in scenario_order
    )
    control_false = sum(
        scenarios[k]["control_false_alarms"] for k in scenario_order
    )
    detection_rate = (
        round(detected / target_trials * 100.0, 4) if target_trials else 0.0
    )
    control_rate = (
        round(control_false / control_trials * 100.0, 4)
        if control_trials
        else 0.0
    )
    counters_ref = _sum_scen_dict(scenarios, scenario_order, "counters_ref")
    counters_flt = _sum_scen_dict(scenarios, scenario_order, "counters_flt")
    return {
        "target_scenarios": len(target_keys),
        "target_trials": target_trials,
        "detected": detected,
        "detection_rate_pct": detection_rate,
        "wilson95_lower_pct": wilson_interval_pct(
            detected, target_trials
        )[0],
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
        "fault_events": sum(
            scenarios[k]["event_count_total"] for k in target_keys
        ),
        "ops": sum(scenarios[k]["ops"] for k in scenario_order),
        "op_counts": _sum_scen_dict(scenarios, scenario_order, "op_counts"),
        "checkpoints": sum(
            scenarios[k]["checkpoints_total"] for k in scenario_order
        ),
        "counters_ref": counters_ref,
        "counters_flt": counters_flt,
        "udp_samples_flt": sum(
            scenarios[k]["udp_samples_flt"] for k in scenario_order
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
        "match": replay_a["state_digest_end"]
        == replay_b["state_digest_end"],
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
        "generated_at": dt.datetime.now(dt.UTC).isoformat(
            timespec="seconds"
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #27 DoIP 차량 식별·엔티티 상태 질의 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-doip27/run.json"),
    )
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_TRIALS
    )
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
