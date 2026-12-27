"""차량 SW QA #26 — DoIP 라우팅 활성화·논리 주소·KeepAlive 결함 주입 시뮬레이션.

15구간 × 20스텝(100 ms 격자 · 30,000 ms) 합성 타임라인에서 기준·결함 가상
게이트웨이를 락스텝 대조한다. 정상 3갈래 · 결함 14종 + 의도된 한계 1종 ·
같은 시드 정상 대조 · 고정 프로브 40행 · 대표 추적을 만든다.

    python3 experiments/vehicle_sw/doip_routing/doip_sim.py \\
        --json reports/vehicle-sw-doip26/run.json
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

from experiments.vehicle_sw.doip_routing import doip_model as MD
from experiments.vehicle_sw.doip_routing.doip_model import (
    ALIVE_TIMEOUT_MS,
    ALLOWED_ACTIVATOR_TYPES,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BROADCAST_ADDRESS,
    CENTRAL_ACTIVATOR,
    DEFAULT_ACTIVATOR,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    ECU_TARGETS,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    GENERAL_IDLE_MS,
    IDLE_ALIVE_MS,
    LIMITATION_KEY,
    MAX_REGISTRATIONS,
    MAX_SOCKETS,
    NUM_PHASES,
    OP_ACT,
    OP_ALIVE,
    OP_CLOSE,
    OP_CONNECT,
    OP_DIAG,
    OP_IDLE,
    OP_KINDS,
    OP_RESET,
    PHASE_STEPS,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TESTER_ADDRESSES,
    TOTAL_MS,
    TOTAL_STEPS,
    UNKNOWN_SOURCE_ADDRESS,
    UNKNOWN_TARGET,
    UNSUPPORTED_ACTIVATOR,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    Gateway,
    RoutingMonitor,
    format_probe,
    pick_message_id,
    seed_for,
    wilson_interval_pct,
)

TITLE = MD.TITLE
EXPERIMENT = MD.EXPERIMENT
TRACE_SCENARIO = "sa_change_on_active_socket_accepted"
TRACE_TRIAL = 0

T1, T2, T3, T4, T5 = TESTER_ADDRESSES
PROBE_MID = 0x1A

Op = tuple[str, int, int, int, int]


# ── 조작 만들기 ──────────────────────────────────────────────────────────────

_RESET: Op = (OP_RESET, 0, 0, 0, 0)
_IDLE: Op = (OP_IDLE, 0, 0, 0, 0)


def _conn(socket_id: int) -> Op:
    return (OP_CONNECT, socket_id, 0, 0, 0)


def _act(socket_id: int, sa: int, activator: int = 0) -> Op:
    return (OP_ACT, socket_id, sa, activator, 0)


def _diag(socket_id: int, sa: int, target: int) -> Op:
    return (OP_DIAG, socket_id, sa, target, 0)


def _alive(socket_id: int, sa: int) -> Op:
    return (OP_ALIVE, socket_id, sa, 0, 0)


def _close(socket_id: int) -> Op:
    return (OP_CLOSE, socket_id, 0, 0, 0)


def _phase_ops(entries: dict[int, Op]) -> tuple[Op, ...]:
    rows = [_IDLE] * PHASE_STEPS
    rows[0] = _RESET
    for offset, op in entries.items():
        rows[offset] = op
    rows[WINDOW_END_STEP] = _RESET
    return tuple(rows)


# 14 결함 시나리오 + 의도된 한계 1종 — 구간 순서는 SCENARIO_ORDER 와 같다.
PHASE_SCRIPTS: dict[str, tuple[Op, ...]] = {
    "unknown_sa_activation_accepted": _phase_ops({
        6: _conn(1),
        8: _act(1, UNKNOWN_SOURCE_ADDRESS, DEFAULT_ACTIVATOR),
    }),
    "unsupported_activator_type_accepted": _phase_ops({
        6: _conn(1),
        8: _act(1, T1, UNSUPPORTED_ACTIVATOR),
    }),
    "sa_change_on_active_socket_accepted": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _act(1, T2, DEFAULT_ACTIVATOR),
    }),
    "duplicate_sa_other_socket_accepted": _phase_ops({
        3: _conn(1),
        4: _act(1, T1, DEFAULT_ACTIVATOR),
        5: _conn(2),
        8: _act(2, T1, CENTRAL_ACTIVATOR),
    }),
    "fifth_registration_accepted": _phase_ops({
        1: _conn(1),
        2: _act(1, T1, DEFAULT_ACTIVATOR),
        3: _conn(2),
        4: _act(2, T2, DEFAULT_ACTIVATOR),
        5: _conn(3),
        6: _act(3, T3, DEFAULT_ACTIVATOR),
        7: _conn(4),
        8: _act(4, T4, DEFAULT_ACTIVATOR),
        9: _conn(5),
        10: _act(5, T5, DEFAULT_ACTIVATOR),
        12: _alive(1, T1),
    }),
    "unactivated_socket_diag_forwarded": _phase_ops({
        6: _conn(1),
        8: _diag(1, T1, ECU_TARGETS[0]),
    }),
    "source_sa_mismatch_forwarded": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _diag(1, T2, ECU_TARGETS[0]),
    }),
    "unknown_target_forwarded": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _diag(1, T1, UNKNOWN_TARGET),
    }),
    "broadcast_not_fanned_out": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _diag(1, T1, BROADCAST_ADDRESS),
    }),
    "positive_ack_missing": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _diag(1, T1, ECU_TARGETS[1]),
    }),
    "alive_check_not_sent": _phase_ops({
        1: _conn(1),
        2: _act(1, T1, DEFAULT_ACTIVATOR),
    }),
    "alive_check_timeout_ignored": _phase_ops({
        1: _conn(1),
        2: _act(1, T1, DEFAULT_ACTIVATOR),
    }),
    "alive_check_wrong_sa_accepted": _phase_ops({
        1: _conn(1),
        2: _act(1, T1, DEFAULT_ACTIVATOR),
        12: _alive(1, T2),
    }),
    "closed_socket_registration_leaked": _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        6: _conn(2),
        8: _close(1),
        9: _conn(3),
        10: _act(3, T1, DEFAULT_ACTIVATOR),
    }),
    LIMITATION_KEY: _phase_ops({
        4: _conn(1),
        5: _act(1, T1, DEFAULT_ACTIVATOR),
        8: _diag(1, T1, ECU_TARGETS[0]),
    }),
}

SCENARIO_LABELS: dict[str, str] = {
    "unknown_sa_activation_accepted": "출처 주소 범위 밖 활성화 수용",
    "unsupported_activator_type_accepted": "미지원 활성화 타입 수용",
    "sa_change_on_active_socket_accepted": "활성 소켓의 출처 주소 교체 수용",
    "duplicate_sa_other_socket_accepted": "다른 소켓 중복 출처 주소 수용",
    "fifth_registration_accepted": "등록 정원 초과 5번째 수용",
    "unactivated_socket_diag_forwarded": "비활성 소켓 진단 메시지 전달",
    "source_sa_mismatch_forwarded": "출처 주소 불일치 진단 메시지 전달",
    "unknown_target_forwarded": "모르는 대상 주소로의 전달",
    "broadcast_not_fanned_out": "방송 주소 팬아웃 누락",
    "positive_ack_missing": "긍정 응답(0x8002) 누락",
    "alive_check_not_sent": "무활동 소켓 Alive Check 미송신",
    "alive_check_timeout_ignored": "Alive Check 응답 없음 무시",
    "alive_check_wrong_sa_accepted": "Alive Check 잘못된 출처 주소 수용",
    "closed_socket_registration_leaked": "닫힌 소켓의 등록 표 누수",
    LIMITATION_KEY: "TCP 재전송 타이머 표본(관측 불가)",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "unknown_sa_activation_accepted": (
        "0x0F00 활성화 요청을 0x06 이 아닌 0x10 으로 수용"
    ),
    "unsupported_activator_type_accepted": (
        "활성화 타입 0x55 를 0x0C 가 아닌 0x10 으로 수용"
    ),
    "sa_change_on_active_socket_accepted": (
        "활성 소켓 1 의 출처 주소를 0x0E01 로 덮어쓰고 0x10 응답"
    ),
    "duplicate_sa_other_socket_accepted": (
        "소켓 1 에 활성화된 0x0E00 을 소켓 2 에서 0x09 대신 0x10 으로 수용"
    ),
    "fifth_registration_accepted": (
        "등록 정원 4칸이 찬 상태에서 5번째 0x0E04 를 0x07 대신 0x10 으로 수용"
    ),
    "unactivated_socket_diag_forwarded": (
        "TCP 연결만 된 소켓의 진단 메시지를 0x8003(0x02) 대신 전달"
    ),
    "source_sa_mismatch_forwarded": (
        "등록 출처 주소 0x0E00 과 다른 0x0E01 진단 메시지를 전달"
    ),
    "unknown_target_forwarded": (
        "모르는 대상 0x0042 를 0x8003(0x03) 대신 기본 채널 0x0001 로 전달"
    ),
    "broadcast_not_fanned_out": (
        "방송 0xE400 을 ECU 3개가 아닌 0x0003 하나로만 전달"
    ),
    "positive_ack_missing": (
        "정상 진단 메시지의 긍정 응답 0x8002(0x00) 를 보내지 않음"
    ),
    "alive_check_not_sent": (
        "900 ms 무활동 소켓에 Alive Check 요청 0x0007 을 보내지 않음"
    ),
    "alive_check_timeout_ignored": (
        "Alive Check 무응답 300 ms 뒤 소켓을 닫지 않고 등록 유지"
    ),
    "alive_check_wrong_sa_accepted": (
        "다른 출처 주소 0x0E01 응답을 수용해 소켓을 닫지 않음"
    ),
    "closed_socket_registration_leaked": (
        "테스터가 닫은 소켓 1 의 출처 주소 등록을 표에 남겨 재활성화 차단"
    ),
    LIMITATION_KEY: (
        "전달 프레임마다 TCP 재전송 표본 4개 적재(관측 변화 없음)"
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
    "normal_activation_flow",
    "normal_routing_keepalive_flow",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(15구간)",
    "normal_activation_flow": "활성화·주소·정원(5구간)",
    "normal_routing_keepalive_flow": "라우팅·응답·KeepAlive(10구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_activation_flow": ALL_PHASES[:5],
    "normal_routing_keepalive_flow": ALL_PHASES[5:],
}


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _ctx_of(op: Op, mid: int) -> str:
    kind, socket_id, sa, v1, _v2 = op
    if kind == OP_ACT:
        return f"ACT s={socket_id} sa={sa:04X} at={v1:02X}"
    if kind == OP_DIAG:
        return f"DIAG s={socket_id} sa={sa:04X} target={v1:04X} mid={mid:02X}"
    if kind == OP_ALIVE:
        return f"ALIVE s={socket_id} sa={sa:04X}"
    if kind == OP_CLOSE:
        return f"CLOSE s={socket_id}"
    if kind == OP_CONNECT:
        return f"CONNECT s={socket_id}"
    return kind


def _step_detail(op: Op, mid: int) -> str:
    kind, socket_id, sa, v1, _v2 = op
    if kind == OP_CONNECT:
        return f"CONNECT s{socket_id}"
    if kind == OP_ACT:
        return f"ACT s{socket_id} sa={sa:04X} at={v1:02X}"
    if kind == OP_DIAG:
        return f"DIAG s{socket_id} sa={sa:04X} -> {v1:04X} mid={mid:02X}"
    if kind == OP_ALIVE:
        return f"ALIVE s{socket_id} sa={sa:04X}"
    if kind == OP_CLOSE:
        return f"CLOSE s{socket_id}"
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
    """타임라인 1회 — 기준 게이트웨이와 결함 게이트웨이를 락스텝 대조한다."""
    ref = Gateway()
    flt = Gateway()
    mon = RoutingMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []

    ops = 0
    op_counts: dict[str, int] = {k: 0 for k in OP_KINDS}
    out_of_window_fault_events = 0
    mids_seen: list[int] = []
    mid_cache: dict[int, int] = {}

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
        mid = 0
        if op[0] == OP_DIAG:
            cached = mid_cache.get(step.index)
            if cached is None:
                mid = pick_message_id(seed, step.index)
                mid_cache[step.index] = mid
            else:
                mid = cached
            mids_seen.append(mid)
            op = (OP_DIAG, op[1], op[2], op[3], mid)
        op_counts[op[0]] += 1
        if op[0] != OP_IDLE:
            ops += 1
        ref.step(op, step.t_ms)
        flt.step(op, step.t_ms)

        log_before = len(mon.fault_log)
        mon.checkpoint(
            step.t_ms,
            _ctx_of(op, mid),
            ref_view=ref.view(),
            flt_view=flt.view(),
        )
        for when, reason in mon.fault_log[log_before:]:
            emit(when, "fault", reason)
            if has_faults and not (f_start <= when < f_end):
                out_of_window_fault_events += 1
        if collect_trace:
            r_out = "+".join(ref.outputs) or "-"
            f_out = "+".join(flt.outputs) or "-"
            emit(
                step.t_ms,
                "step",
                f"{_step_detail(op, mid)} | ref={r_out} | flt={f_out}",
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
            tuple(mids_seen),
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
        "retransmit_samples_flt": counters_flt.get("retransmit_samples", 0),
        "leak_kept_flt": counters_flt.get("leak_kept", 0),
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
        "max_sockets": MAX_SOCKETS,
        "max_registrations": MAX_REGISTRATIONS,
        "idle_alive_ms": IDLE_ALIVE_MS,
        "alive_timeout_ms": ALIVE_TIMEOUT_MS,
        "general_idle_ms": GENERAL_IDLE_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "step_ms": STEP_MS,
        "phase_steps": PHASE_STEPS,
        "num_phases": NUM_PHASES,
        "total_steps": TOTAL_STEPS,
        "total_ms": TOTAL_MS,
        "window_start_step": WINDOW_START_STEP,
        "window_end_step": WINDOW_END_STEP,
        "window_ms": (WINDOW_END_STEP - WINDOW_START_STEP) * STEP_MS,
        "schedule": {
            "op_steps": TOTAL_STEPS - idle_steps,
            "idle_steps": idle_steps,
            "ops_per_phase": PHASE_STEPS - idle_steps // NUM_PHASES,
        },
        "gateway_address": f"{MD.GATEWAY_ADDRESS:04X}",
        "broadcast_address": f"{BROADCAST_ADDRESS:04X}",
        "tester_min": f"{MD.TESTER_ADDR_MIN:04X}",
        "tester_max": f"{MD.TESTER_ADDR_MAX:04X}",
        "tester_addresses": [f"{a:04X}" for a in TESTER_ADDRESSES],
        "unknown_source_address": f"{UNKNOWN_SOURCE_ADDRESS:04X}",
        "allowed_activator_types": [f"{a:02X}" for a in ALLOWED_ACTIVATOR_TYPES],
        "unsupported_activator": f"{UNSUPPORTED_ACTIVATOR:02X}",
        "ecu_targets": [f"{e:04X}" for e in ECU_TARGETS],
        "unknown_target": f"{UNKNOWN_TARGET:04X}",
        "message_pool_size": MD.MESSAGE_POOL_SIZE,
        "retransmit_samples_per_frame": MD.RETRANSMIT_SAMPLES_PER_FRAME,
        "response_codes": {
            "success": f"{MD.RC_SUCCESS:02X}",
            "unknown_source": f"{MD.RC_UNKNOWN_SOURCE:02X}",
            "all_sockets_busy": f"{MD.RC_ALL_SOCKETS_BUSY:02X}",
            "sa_different": f"{MD.RC_SA_DIFFERENT_ON_SOCKET:02X}",
            "sa_already_active": f"{MD.RC_SA_ALREADY_ACTIVE:02X}",
            "unsupported_type": f"{MD.RC_UNSUPPORTED_ACTIVATION_TYPE:02X}",
        },
        "nack_codes": {
            "invalid_source": f"{MD.NACK_INVALID_SOURCE:02X}",
            "unknown_target": f"{MD.NACK_UNKNOWN_TARGET:02X}",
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
        "message_ids": [pick_message_id(sample_seed, s) for s in (0, 8, 68)],
        "message_ids_base": [
            pick_message_id(base_seed, s) for s in (0, 1, 2)
        ],
    }


def _probe_run(
    steps: Sequence[tuple[int, Op]], faults: Sequence[str] = ()
) -> tuple[Gateway, str]:
    gw = Gateway()
    gw.faults = frozenset(faults)
    for t_ms, op in steps:
        filled = op
        if op[0] == OP_DIAG:
            filled = (OP_DIAG, op[1], op[2], op[3], PROBE_MID)
        gw.step(filled, t_ms)
    return gw, format_probe(gw.view())


def _idle_until(t_start: int, t_end: int) -> list[tuple[int, Op]]:
    return [(t, _IDLE) for t in range(t_start, t_end + 1, STEP_MS)]


def _diag_probe(
    target: int,
    *,
    activate: bool = True,
    source_sa: int = T1,
    faults: Sequence[str] = (),
) -> str:
    steps: list[tuple[int, Op]] = [(0, _conn(1))]
    if activate:
        steps.append((100, _act(1, T1, DEFAULT_ACTIVATOR)))
    steps.append((200, _diag(1, source_sa, target)))
    _gw, detail = _probe_run(steps, faults)
    return detail


def build_probe_vectors() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(name: str, detail: str) -> None:
        rows.append({"name": name, "detail": detail})

    def run(
        name: str,
        steps: Sequence[tuple[int, Op]],
        faults: Sequence[str] = (),
    ) -> None:
        gw, detail = _probe_run(steps, faults)
        add(name, detail)
        return None

    add("empty_view", _probe_run([])[1])
    run("act_success", [(0, _conn(1)), (100, _act(1, T1))])
    run(
        "reactivate_same_sa",
        [(0, _conn(1)), (100, _act(1, T1)), (200, _act(1, T1))],
    )
    run("act_unknown_sa_denied", [(0, _conn(1)), (100, _act(1, 0x0F00))])
    run("act_low_edge_denied", [(0, _conn(1)), (100, _act(1, 0x0DFF))])
    run("act_high_edge_denied", [(0, _conn(1)), (100, _act(1, 0x0F01))])
    run("act_min_ok", [(0, _conn(1)), (100, _act(1, 0x0E00))])
    run("act_max_ok", [(0, _conn(1)), (100, _act(1, 0x0EFF))])
    run(
        "act_unsupported_type_denied",
        [(0, _conn(1)), (100, _act(1, T1, UNSUPPORTED_ACTIVATOR))],
    )
    run(
        "act_central_type_ok",
        [(0, _conn(1)), (100, _act(1, T1, CENTRAL_ACTIVATOR))],
    )
    run(
        "sa_change_denied",
        [
            (0, _conn(1)),
            (100, _act(1, T1)),
            (200, _act(1, T2)),
        ],
    )
    run(
        "fault_sa_change_accepted",
        [
            (0, _conn(1)),
            (100, _act(1, T1)),
            (200, _act(1, T2)),
        ],
        faults=("sa_change_on_active_socket_accepted",),
    )
    run(
        "duplicate_sa_denied",
        [
            (0, _conn(1)),
            (100, _act(1, T1)),
            (200, _conn(2)),
            (300, _act(2, T1)),
        ],
    )
    run(
        "fault_duplicate_sa_accepted",
        [
            (0, _conn(1)),
            (100, _act(1, T1)),
            (200, _conn(2)),
            (300, _act(2, T1)),
        ],
        faults=("duplicate_sa_other_socket_accepted",),
    )
    fill5: list[tuple[int, Op]] = []
    for i, sa in enumerate(TESTER_ADDRESSES):
        fill5.append((200 * i, _conn(i + 1)))
        fill5.append((200 * i + 100, _act(i + 1, sa)))
    run("fifth_registration_denied", fill5)
    run(
        "fault_fifth_registration_accepted",
        fill5,
        faults=("fifth_registration_accepted",),
    )
    run("activation_on_closed_socket", [(100, _act(1, T1))])
    add("diag_ok", _diag_probe(ECU_TARGETS[0]))
    add("diag_broadcast", _diag_probe(BROADCAST_ADDRESS))
    add("diag_unknown_target_nack", _diag_probe(UNKNOWN_TARGET))
    add("diag_unactivated_socket_nack", _diag_probe(ECU_TARGETS[0], activate=False))
    add(
        "diag_source_mismatch_nack",
        _diag_probe(ECU_TARGETS[0], source_sa=T2),
    )
    add(
        "fault_unactivated_forwarded",
        _diag_probe(
            ECU_TARGETS[0],
            activate=False,
            faults=("unactivated_socket_diag_forwarded",),
        ),
    )
    add(
        "fault_source_mismatch_forwarded",
        _diag_probe(
            ECU_TARGETS[0],
            source_sa=T2,
            faults=("source_sa_mismatch_forwarded",),
        ),
    )
    add(
        "fault_unknown_target_forwarded",
        _diag_probe(UNKNOWN_TARGET, faults=("unknown_target_forwarded",)),
    )
    add(
        "fault_broadcast_single_fanout",
        _diag_probe(
            BROADCAST_ADDRESS, faults=("broadcast_not_fanned_out",)
        ),
    )
    add(
        "fault_positive_ack_missing",
        _diag_probe(ECU_TARGETS[1], faults=("positive_ack_missing",)),
    )
    alive_base: list[tuple[int, Op]] = [
        (0, _conn(1)),
        (100, _act(1, T1)),
    ]
    run(
        "alive_check_sent",
        [*alive_base, *_idle_until(200, 1000)],
    )
    run(
        "alive_check_answered_refresh",
        [
            *alive_base,
            *_idle_until(200, 1000),
            (1100, _alive(1, T1)),
            *_idle_until(1200, 1900),
        ],
    )
    run(
        "alive_check_timeout_closes",
        [*alive_base, *_idle_until(200, 1300)],
    )
    run(
        "alive_check_wrong_sa_closes",
        [
            *alive_base,
            *_idle_until(200, 1000),
            (1100, _alive(1, T2)),
        ],
    )
    run(
        "fault_alive_not_sent",
        [*alive_base, *_idle_until(200, 1000)],
        faults=("alive_check_not_sent",),
    )
    run(
        "fault_alive_timeout_ignored",
        [*alive_base, *_idle_until(200, 1300)],
        faults=("alive_check_timeout_ignored",),
    )
    run(
        "fault_alive_wrong_sa_accepted",
        [
            *alive_base,
            *_idle_until(200, 1000),
            (1100, _alive(1, T2)),
        ],
        faults=("alive_check_wrong_sa_accepted",),
    )
    run(
        "tester_close_releases",
        [*alive_base, (200, _close(1))],
    )
    run(
        "re_activate_after_close",
        [
            *alive_base,
            (200, _close(1)),
            (300, _conn(3)),
            (400, _act(3, T1)),
        ],
    )
    run(
        "fault_close_leaks_registration",
        [*alive_base, (200, _close(1))],
        faults=("closed_socket_registration_leaked",),
    )
    run(
        "leaked_registration_blocks_sa",
        [
            *alive_base,
            (200, _close(1)),
            (300, _conn(3)),
            (400, _act(3, T1)),
        ],
        faults=("closed_socket_registration_leaked",),
    )
    run("connected_idle_closes", [(0, _conn(1)), *_idle_until(100, 1500)])
    run(
        "limitation_samples_same_view",
        [*alive_base, (200, _diag(1, T1, ECU_TARGETS[0]))],
        faults=(LIMITATION_KEY,),
    )
    return rows


def _thresholds() -> dict[str, Any]:
    return {
        "max_sockets": MAX_SOCKETS,
        "max_registrations": MAX_REGISTRATIONS,
        "idle_alive_ms": IDLE_ALIVE_MS,
        "alive_timeout_ms": ALIVE_TIMEOUT_MS,
        "general_idle_ms": GENERAL_IDLE_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "step_ms": STEP_MS,
        "phase_steps": PHASE_STEPS,
        "num_phases": NUM_PHASES,
        "total_steps": TOTAL_STEPS,
        "total_ms": TOTAL_MS,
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
            "180/200": list(wilson_interval_pct(180, 200)),
            "0/3000": list(wilson_interval_pct(0, 3000)),
            "0/2800": list(wilson_interval_pct(0, 2800)),
            "2800/2800": list(wilson_interval_pct(2800, 2800)),
            "0/3800": list(wilson_interval_pct(0, 3800)),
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
        "retransmit_samples_flt": sum(
            scenarios[k]["retransmit_samples_flt"] for k in scenario_order
        ),
        "leak_kept_flt": sum(
            scenarios[k]["leak_kept_flt"] for k in scenario_order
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
        description="차량 SW QA #26 DoIP 라우팅 활성화·KeepAlive 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-doip26/run.json"),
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
