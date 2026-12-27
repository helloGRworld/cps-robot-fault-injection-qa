"""차량 SW QA #25 — DEM 이벤트 메모리 우선순위·포화 퇴출 시뮬레이션.

가상 DEM 이벤트 메모리 2대(기준·결함)를 15구간 245스텝(100 ms 격자,
24,500 ms)으로 락스텝 대조한다. 정상 흐름 3갈래 × 200회, 결함 시나리오
14종 × 200회, 의도된 한계 1종 × 200회, 같은 시드 정상 대조 200회/종을
측정한다. 개인 학습·합성 가상 시뮬레이션이며 실제 차량·ECU·AUTOSAR DEM
스택이 아니다.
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.dem_priority import dem_model as MD
from experiments.vehicle_sw.dem_priority.dem_model import (
    AGING_LIMIT,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CONFIRM_MIN_CYCLES,
    CRITICAL_EVENTS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    EVENT_COUNT,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    HIGH_EVENTS,
    LIMITATION_KEY,
    LOW_EVENTS,
    MEDIUM_EVENTS,
    MEMORY_CAPACITY,
    OP_AGE,
    OP_CLEAR,
    OP_CYCLE,
    OP_FAIL,
    OP_IDLE,
    OP_KINDS,
    OP_OK,
    PRIORITY_SCALE,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TITLE,
    ControlMonitor,
    DemMemory,
    dtc_hex,
    event_priority,
    format_view,
    pick_pool_event,
    pool_offset,
    seed_for,
    wilson_interval_pct,
)

EXPERIMENT = "vehicle_sw/dem_priority"
TRACE_SCENARIO = "tie_ignores_occurrence"
TRACE_TRIAL = 0

_POOLS: dict[str, tuple[int, ...]] = {
    "CRIT": CRITICAL_EVENTS,
    "HIGH": HIGH_EVENTS,
    "MED": MEDIUM_EVENTS,
    "LOW": LOW_EVENTS,
}

# ── 15구간 타임라인 (100 ms 격자) ────────────────────────────────────────────


@dataclass(frozen=True)
class Action:
    code: str
    param: int = 0
    ctx: str = "normal"


@dataclass(frozen=True)
class Step:
    t_ms: int
    phase: str
    action: Action


@dataclass(frozen=True)
class Schedule:
    steps: tuple[Step, ...]
    end_ms: int
    phase_order: tuple[str, ...]


@dataclass(frozen=True)
class EpisodeSpec:
    key: str
    label: str
    domain: str
    description: str
    pre: tuple[Action, ...]
    window: tuple[Action, ...]
    post: tuple[Action, ...]
    limitation: bool = False


def _a(code: str, param: int = 0) -> Action:
    return Action(code, param)


def _fail(pool: str, indexes: Sequence[int]) -> tuple[Action, ...]:
    return tuple(_a(f"F_{pool}", i) for i in indexes)


def _pass(pool: str, indexes: Sequence[int]) -> tuple[Action, ...]:
    return tuple(_a(f"P_{pool}", i) for i in indexes)


def _seq(*items: Action | tuple[Action, ...]) -> tuple[Action, ...]:
    out: list[Action] = []
    for item in items:
        if isinstance(item, tuple):
            out.extend(item)
        else:
            out.append(item)
    return tuple(out)


_CYCLE = _a("CYCLE")
_AGE = _a("AGE")
_CLEAR = _a("CLEAR")
_IDLE = _a("IDLE")
_POST = (_IDLE, _IDLE, _IDLE, _CLEAR)

EPISODES: tuple[EpisodeSpec, ...] = (
    EpisodeSpec(
        key="no_displacement_on_full",
        label="정원 포화 시 퇴출 누락",
        domain="PRIO",
        description=(
            "정원 12칸이 찬 상태에서 더 높은 우선순위 HIGH 가 와도 "
            "퇴출 없이 거부함"
        ),
        pre=_seq(_fail("LOW", range(0, 12)), _CYCLE, _CYCLE),
        window=_fail("HIGH", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="displace_higher_priority",
        label="퇴출 대상을 최고 우선순위로 선택",
        domain="PRIO",
        description=(
            "퇴출 후보를 우선순위 최하(LOW) 대신 최고(CRITICAL)로 뽑아 "
            "핵심 이벤트를 지움"
        ),
        pre=_seq(
            _fail("CRIT", [0]),
            _fail("HIGH", [0]),
            _fail("MED", [0, 1]),
            _fail("LOW", range(0, 8)),
            _CYCLE,
            _CYCLE,
        ),
        window=_fail("HIGH", [1]),
        post=_POST,
    ),
    EpisodeSpec(
        key="displace_when_lower_priority",
        label="더 낮은 우선순위가 정원을 밀어냄",
        domain="PRIO",
        description=(
            "새 이벤트 우선순위(LOW 50)가 최약 후보(MEDIUM 20)보다 "
            "낮은데도 퇴출함"
        ),
        pre=_seq(_fail("MED", range(0, 12)), _CYCLE, _CYCLE),
        window=_fail("LOW", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="displace_confirmed_allowed",
        label="확인(Confirmed) DTC 보호 무시",
        domain="PROTECT",
        description=(
            "확인된 LOW 항목을 보호하지 않고 더 높은 우선순위 이벤트로 "
            "퇴출함"
        ),
        pre=_seq(
            _fail("LOW", [0]),
            _CYCLE,
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _CYCLE,
            _fail("MED", range(0, 11)),
            _CYCLE,
            _CYCLE,
        ),
        window=_fail("HIGH", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="displace_pending_allowed",
        label="보류(Pending) DTC 보호 무시",
        domain="PROTECT",
        description=(
            "보류 상태 LOW 항목을 보호하지 않고 더 높은 우선순위 "
            "이벤트로 퇴출함"
        ),
        pre=_seq(_fail("MED", range(0, 11)), _CYCLE, _CYCLE, _fail("LOW", [0])),
        window=_fail("HIGH", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="tie_ignores_occurrence",
        label="동일 우선순위 퇴출에서 발생 횟수 무시",
        domain="TIE",
        description=(
            "같은 LOW 우선순위에서 발생 횟수 1 인 항목 대신 먼저 저장된 "
            "발생 3 항목을 퇴출함"
        ),
        pre=_seq(
            _fail("LOW", [1]),
            _pass("LOW", [1]),
            _fail("LOW", [1]),
            _pass("LOW", [1]),
            _fail("LOW", [1]),
            _pass("LOW", [1]),
            _CYCLE,
            _CYCLE,
            _fail("LOW", [2]),
            _pass("LOW", [2]),
            _CYCLE,
            _CYCLE,
            _fail("MED", range(0, 10)),
            _CYCLE,
            _CYCLE,
        ),
        window=_fail("HIGH", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="duplicate_entry_created",
        label="재실패 시 중복 슬롯 생성",
        domain="DUP",
        description=(
            "이미 저장된 이벤트의 재실패를 갱신 대신 새 슬롯 추가로 처리해 "
            "같은 이벤트가 두 칸을 차지함"
        ),
        pre=_seq(
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _CYCLE,
            _fail("LOW", [1]),
            _fail("LOW", [2]),
        ),
        window=_fail("LOW", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="occurrence_not_incremented",
        label="발생 횟수 증가 누락",
        domain="COUNT",
        description="같은 이벤트가 다시 실패해도 occurrence 가 1 에 머묾",
        pre=_seq(_fail("LOW", [0]), _pass("LOW", [0]), _CYCLE, _CYCLE),
        window=_fail("LOW", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="aging_ages_pending",
        label="보류 항목에 에이징 적용",
        domain="AGING",
        description=(
            "보류(Pending) 상태 항목의 에이징 카운터를 줄여 카운터 1 에서 "
            "삭제함"
        ),
        pre=_seq(
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _CYCLE,
            _AGE,
            _AGE,
            _AGE,
        ),
        window=_seq(_fail("LOW", [0]), _pass("LOW", [0]), _AGE),
        post=_POST,
    ),
    EpisodeSpec(
        key="confirmed_never_ages",
        label="확인 항목이 에이징되지 않음",
        domain="AGING",
        description=(
            "확인(Confirmed) 항목의 에이징 카운터가 줄지 않아 정상 "
            "회복(heal)이 되지 않음"
        ),
        pre=_seq(
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _CYCLE,
        ),
        window=(_AGE,),
        post=_seq(_AGE, _AGE, _AGE, _IDLE, _IDLE, _IDLE, _CLEAR),
    ),
    EpisodeSpec(
        key="clear_keeps_confirmed",
        label="ClearDTC 뒤 확인 항목 잔존",
        domain="CLEAR",
        description=(
            "ClearAllDTCInformation 이 확인 항목을 지우지 않고 남김"
        ),
        pre=_seq(
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _fail("LOW", [0]),
            _pass("LOW", [0]),
            _CYCLE,
            _CYCLE,
            _fail("LOW", [1]),
            _pass("LOW", [1]),
            _CYCLE,
            _CYCLE,
        ),
        window=(_CLEAR,),
        post=_POST,
    ),
    EpisodeSpec(
        key="pending_not_set",
        label="실패 시 보류(Pending) 비트 미설정",
        domain="STATUS",
        description="첫 실패에서 pendingDTC 비트(0x04)를 세우지 않음",
        pre=(),
        window=_fail("LOW", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="confirmed_too_early",
        label="첫 실패에 확인(Confirmed) 조기 설정",
        domain="STATUS",
        description=(
            "확인 임계 2개 운영 사이클 전인 첫 실패에서 confirmedDTC "
            "비트(0x08)를 세움"
        ),
        pre=(),
        window=_fail("HIGH", [0]),
        post=_POST,
    ),
    EpisodeSpec(
        key="capacity_over_accepts",
        label="정원 12칸 초과 수용",
        domain="CAP",
        description=(
            "정원 검사 오프바이원으로 13번째 슬롯을 퇴출 없이 저장함"
        ),
        pre=_seq(_fail("LOW", range(0, 12)), _CYCLE, _CYCLE),
        window=_fail("LOW", [12]),
        post=_POST,
    ),
    EpisodeSpec(
        key=LIMITATION_KEY,
        label="퇴출·저장 NVM 쓰기 마모 관측 불가(한계)",
        domain="PRIO",
        description=(
            "저장·퇴출마다 NVM 쓰기 표본을 세지만 관측 상태는 기준과 같음"
        ),
        pre=(),
        window=_seq(
            _fail("LOW", range(0, 12)),
            _CYCLE,
            _CYCLE,
            _fail("HIGH", range(0, 5)),
        ),
        post=_POST,
        limitation=True,
    ),
)


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    label: str
    domain: str
    description: str
    switch: str
    fault_start_ms: int
    fault_end_ms: int
    limitation: bool = False


def _build_plan() -> tuple[Schedule, tuple[ScenarioSpec, ...]]:
    steps: list[Step] = []
    specs: list[ScenarioSpec] = []
    index = 0

    def push(phase: str, action: Action, ctx: str) -> None:
        nonlocal index
        steps.append(
            Step(index * STEP_MS, phase, Action(action.code, action.param, ctx))
        )
        index += 1

    for ep in EPISODES:
        for act in ep.pre:
            push(ep.key, act, "normal")
        win_start = index * STEP_MS
        for act in ep.window:
            push(ep.key, act, ep.key)
        post = list(ep.post)
        for pos, act in enumerate(post):
            closing_clear = (
                pos == len(post) - 1 and act.code == "CLEAR"
            )
            push(ep.key, act, "normal" if closing_clear else ep.key)
        win_end = (index - 1) * STEP_MS
        specs.append(
            ScenarioSpec(
                key=ep.key,
                label=ep.label,
                domain=ep.domain,
                description=ep.description,
                switch=ep.key,
                fault_start_ms=win_start,
                fault_end_ms=win_end,
                limitation=ep.limitation,
            )
        )
    end_ms = index * STEP_MS
    final_specs = tuple(
        replace(spec, fault_start_ms=0, fault_end_ms=end_ms)
        if spec.limitation
        else spec
        for spec in specs
    )
    phase_order = tuple(ep.key for ep in EPISODES)
    return Schedule(tuple(steps), end_ms, phase_order), final_specs


_BASE_SCHEDULE, SCENARIOS = _build_plan()
END_MS = _BASE_SCHEDULE.end_ms
ALL_PHASES: tuple[str, ...] = _BASE_SCHEDULE.phase_order
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_flow",
    "normal_displace_flow",
    "normal_aging_flow",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(15구간)",
    "normal_displace_flow": "정원 채움·우선순위 퇴출·보호(5구간)",
    "normal_aging_flow": "에이징·초기화·상태 비트(5구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_displace_flow": ALL_PHASES[:5],
    "normal_aging_flow": ALL_PHASES[8:13],
}


# ── 조작 만들기 · 타임라인 실행 ──────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _make_op(action: Action, seed: int) -> tuple[str, int]:
    """타임라인 동작 1건 → (조작 종류, 이벤트 ID). 풀 선택은 시드가 정한다."""
    code = action.code
    if code == "IDLE":
        return OP_IDLE, 0
    if code == "CYCLE":
        return OP_CYCLE, 0
    if code == "AGE":
        return OP_AGE, 0
    if code == "CLEAR":
        return OP_CLEAR, 0
    head, _, pool_name = code.partition("_")
    pool = _POOLS[pool_name]
    event_id = pick_pool_event(seed, pool, action.param)
    if head == "F":
        return OP_FAIL, event_id
    return OP_OK, event_id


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
    """타임라인 1회 — 기준 메모리와 결함 메모리를 락스텝 대조한다."""
    sched = _BASE_SCHEDULE
    ref = DemMemory()
    flt = DemMemory()
    mon = ControlMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []

    ops = 0
    op_counts: dict[str, int] = {k: 0 for k in OP_KINDS}
    outcome_ref: dict[str, int] = {}
    outcome_flt: dict[str, int] = {}
    out_of_window_fault_events = 0

    def emit(t_ms: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t_ms, "kind": kind, "detail": detail})

    for step in sched.steps:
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

        kind, event_id = _make_op(step.action, seed)
        op_counts[kind] += 1
        if kind != OP_IDLE:
            ops += 1
        out_ref = ref.apply(kind, event_id)
        out_flt = flt.apply(kind, event_id)
        outcome_ref[out_ref] = outcome_ref.get(out_ref, 0) + 1
        outcome_flt[out_flt] = outcome_flt.get(out_flt, 0) + 1

        log_before = len(mon.fault_log)
        mon.checkpoint(
            step.t_ms,
            step.action.ctx,
            ref_view=ref.view(),
            flt_view=flt.view(),
        )
        for when, reason in mon.fault_log[log_before:]:
            emit(when, "fault", reason)
            if has_faults and not (f_start <= when < f_end):
                out_of_window_fault_events += 1
        if collect_trace:
            emit(
                step.t_ms,
                "step",
                f"{step.action.code}#{event_id} "
                f"-> ref={out_ref} flt={out_flt}",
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
            recovered = rt < sched.end_ms
            recovery_time_ms = rt if recovered else None
            recovery_latency_ms = (
                rt - last_event_t if recovered else None
            )
        else:
            recovered = False

    digest_payload = repr(
        (
            ref.state_key(),
            flt.state_key(),
            ref.stores,
            ref.displacements,
            ref.rejections,
            ref.aged_out,
            ref.clears,
            ref.updates,
            flt.stores,
            flt.displacements,
            flt.rejections,
            flt.aged_out,
            flt.clears,
            flt.updates,
            flt.duplicates,
            flt.wear_samples,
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
        "outcome_ref": {
            k: outcome_ref[k] for k in sorted(outcome_ref)
        },
        "outcome_flt": {
            k: outcome_flt[k] for k in sorted(outcome_flt)
        },
        "stores_ref": ref.stores,
        "displacements_ref": ref.displacements,
        "rejections_ref": ref.rejections,
        "aged_out_ref": ref.aged_out,
        "clears_ref": ref.clears,
        "updates_ref": ref.updates,
        "stores_flt": flt.stores,
        "displacements_flt": flt.displacements,
        "rejections_flt": flt.rejections,
        "aged_out_flt": flt.aged_out,
        "clears_flt": flt.clears,
        "duplicates_flt": flt.duplicates,
        "wear_samples_flt": flt.wear_samples,
        "out_of_window_fault_events": out_of_window_fault_events,
        "state_converged_end": ref.view() == flt.view(),
        "state_digest_end": state_digest,
        "phases_run": list(phase_seen),
        "end_ms": sched.end_ms,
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
        "stores_ref_total": _sum_metric(results, "stores_ref"),
        "displacements_ref_total": _sum_metric(results, "displacements_ref"),
        "rejections_ref_total": _sum_metric(results, "rejections_ref"),
        "aged_out_ref_total": _sum_metric(results, "aged_out_ref"),
        "clears_ref_total": _sum_metric(results, "clears_ref"),
        "updates_ref_total": _sum_metric(results, "updates_ref"),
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
    for f in families.values():
        for key, value in f["op_counts_total"].items():
            op_totals[key] = op_totals.get(key, 0) + int(value)
    return {
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": rate,
        "wilson95_upper_pct": upper,
        "ops_total": sum(int(f["ops_total"]) for f in families.values()),
        "op_counts_total": {
            k: op_totals[k] for k in sorted(op_totals)
        },
        "checkpoints_total": sum(
            int(f["checkpoints_total"]) for f in families.values()
        ),
        "stores_ref_total": sum(
            int(f["stores_ref_total"]) for f in families.values()
        ),
        "displacements_ref_total": sum(
            int(f["displacements_ref_total"]) for f in families.values()
        ),
        "rejections_ref_total": sum(
            int(f["rejections_ref_total"]) for f in families.values()
        ),
        "aged_out_ref_total": sum(
            int(f["aged_out_ref_total"]) for f in families.values()
        ),
        "clears_ref_total": sum(
            int(f["clears_ref_total"]) for f in families.values()
        ),
        "updates_ref_total": sum(
            int(f["updates_ref_total"]) for f in families.values()
        ),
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
    last_event = (
        int(round(last_stats["median"])) if last_stats else None
    )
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
        "outcome_ref": _sum_dict(results, "outcome_ref"),
        "outcome_flt": _sum_dict(results, "outcome_flt"),
        "stores_ref": total("stores_ref"),
        "displacements_ref": total("displacements_ref"),
        "rejections_ref": total("rejections_ref"),
        "aged_out_ref": total("aged_out_ref"),
        "clears_ref": total("clears_ref"),
        "updates_ref": total("updates_ref"),
        "stores_flt": total("stores_flt"),
        "displacements_flt": total("displacements_flt"),
        "rejections_flt": total("rejections_flt"),
        "aged_out_flt": total("aged_out_flt"),
        "clears_flt": total("clears_flt"),
        "duplicates_flt": total("duplicates_flt"),
        "wear_samples_flt": total("wear_samples_flt"),
        "checkpoints_total": total("checkpoints"),
        "checkpoints_per_trial": _stats(checkpoints_list),
        "out_of_window_false_alarm_trials": out_of_window,
        "state_converged_end": converged_end,
        "state_digest_end": sorted(
            {str(r["state_digest_end"]) for r in results}
        )[0],
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vector() -> dict[str, Any]:
    idle_steps = sum(
        1 for s in _BASE_SCHEDULE.steps if s.action.code == "IDLE"
    )
    return {
        "module_number": MD.MODULE_NUMBER,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "schema_version": SCHEMA_VERSION,
        "memory_capacity": MEMORY_CAPACITY,
        "aging_limit": AGING_LIMIT,
        "confirm_min_cycles": CONFIRM_MIN_CYCLES,
        "step_ms": STEP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "event_count": EVENT_COUNT,
        "priorities": dict(PRIORITY_SCALE),
        "pool_sizes": {
            "CRIT": len(CRITICAL_EVENTS),
            "HIGH": len(HIGH_EVENTS),
            "MED": len(MEDIUM_EVENTS),
            "LOW": len(LOW_EVENTS),
        },
        "status_bits": {
            "TF": MD.ST_TF,
            "TFTOC": MD.ST_TFTOC,
            "PDTC": MD.ST_PDTC,
            "CDTC": MD.ST_CDTC,
            "TFSLC": MD.ST_TFSLC,
        },
        "domain_order": list(DOMAIN_ORDER),
        "op_kinds": list(OP_KINDS),
        "fault_switches": len(FAULT_SWITCHES),
        "scenario_order": list(SCENARIO_ORDER),
        "schedule": {
            "end_ms": END_MS,
            "steps": len(_BASE_SCHEDULE.steps),
            "phases": len(ALL_PHASES),
            "idle_steps": idle_steps,
            "op_steps": len(_BASE_SCHEDULE.steps) - idle_steps,
        },
    }


def _seed_vector() -> dict[str, str]:
    low = pick_pool_event(BASE_SEED, LOW_EVENTS, 0)
    sample = seed_for(BASE_SEED, 0)
    return {
        "base_seed": str(BASE_SEED),
        "seed_for_0": f"{seed_for(BASE_SEED, 0):016X}",
        "seed_for_1": f"{seed_for(BASE_SEED, 1):016X}",
        "low_offset": str(pool_offset(sample, len(LOW_EVENTS))),
        "med_offset": str(pool_offset(sample, len(MEDIUM_EVENTS))),
        "high_offset": str(pool_offset(sample, len(HIGH_EVENTS))),
        "crit_offset": str(pool_offset(sample, len(CRITICAL_EVENTS))),
        "low_pick_0": str(low),
        "low_pick_1": str(pick_pool_event(BASE_SEED, LOW_EVENTS, 1)),
        "low_pick_12": str(pick_pool_event(BASE_SEED, LOW_EVENTS, 12)),
        "med_pick_0": str(pick_pool_event(BASE_SEED, MEDIUM_EVENTS, 0)),
        "high_pick_0": str(pick_pool_event(BASE_SEED, HIGH_EVENTS, 0)),
        "crit_pick_0": str(pick_pool_event(BASE_SEED, CRITICAL_EVENTS, 0)),
    }


def _probe_run(
    ops: Sequence[tuple[str, int]],
    faults: frozenset[str] = EMPTY_FAULTS,
) -> str:
    mem = DemMemory()
    mem.faults = faults
    for kind, event_id in ops:
        mem.apply(kind, event_id)
    return format_view(mem.view())


def build_probe_vectors() -> list[dict[str, str]]:
    """고정 이벤트 ID 로 규칙 경계를 직접 실행한 프로브 행."""
    rows: list[dict[str, str]] = []

    def add(name: str, detail: str) -> None:
        rows.append({"name": name, "detail": detail})

    f = OP_FAIL
    p = OP_OK
    c = OP_CYCLE
    a = OP_AGE
    cl = OP_CLEAR

    add("empty_view", _probe_run([]))
    add("fail_low_28", _probe_run([(f, 28)]))
    add("pass_clears_tf", _probe_run([(f, 28), (p, 28)]))
    add("cycle_1_clears_tftoc", _probe_run([(f, 28), (p, 28), (c, 0)]))
    add(
        "cycle_2_clears_pending",
        _probe_run([(f, 28), (p, 28), (c, 0), (c, 0)]),
    )
    settled = [(f, 28), (p, 28), (c, 0), (c, 0)]
    add("second_cycle_fail_confirms", _probe_run([*settled, (f, 28)]))
    add(
        "pass_after_confirm",
        _probe_run([*settled, (f, 28), (p, 28)]),
    )
    add(
        "cycle_after_confirm",
        _probe_run([*settled, (f, 28), (p, 28), (c, 0)]),
    )
    add(
        "cycle_2_after_confirm",
        _probe_run([*settled, (f, 28), (p, 28), (c, 0), (c, 0)]),
    )
    confirmed = [*settled, (f, 28), (p, 28), (c, 0), (c, 0)]
    add("age_decrements", _probe_run([*confirmed, (a, 0)]))
    add(
        "age_three_more_removes",
        _probe_run([*confirmed, (a, 0), (a, 0), (a, 0), (a, 0)]),
    )
    aged_once = [
        (f, 28),
        (p, 28),
        (c, 0),
        (c, 0),
        (a, 0),
        (a, 0),
        (a, 0),
    ]
    add("aging_down_to_1", _probe_run(aged_once))
    add(
        "pending_blocks_aging",
        _probe_run([*aged_once, (f, 28), (p, 28), (a, 0)]),
    )
    add(
        "fault_aging_ages_pending",
        _probe_run(
            [*aged_once, (f, 28), (p, 28), (a, 0)],
            frozenset({"aging_ages_pending"}),
        ),
    )
    add(
        "fault_confirmed_never_ages",
        _probe_run(
            [*confirmed, (a, 0)],
            frozenset({"confirmed_never_ages"}),
        ),
    )

    fill_low = [(f, 28 + i) for i in range(12)]
    full_settled = [*fill_low, (c, 0), (c, 0)]
    add(
        "displace_oldest_lowest_priority",
        _probe_run([*full_settled, (f, 6)]),
    )
    add(
        "fault_no_displacement_on_full",
        _probe_run(
            [*full_settled, (f, 6)],
            frozenset({"no_displacement_on_full"}),
        ),
    )
    mixed = [
        (f, 0),
        (f, 6),
        (f, 16),
        (f, 17),
        *[(f, 28 + i) for i in range(8)],
        (c, 0),
        (c, 0),
    ]
    add("displace_mixed_priority", _probe_run([*mixed, (f, 7)]))
    add(
        "fault_displace_higher_priority",
        _probe_run(
            [*mixed, (f, 7)],
            frozenset({"displace_higher_priority"}),
        ),
    )
    add(
        "lower_priority_rejected",
        _probe_run([*[(f, 16 + i) for i in range(12)], (c, 0), (c, 0), (f, 28)]),
    )
    add(
        "fault_displace_when_lower_priority",
        _probe_run(
            [*[(f, 16 + i) for i in range(12)], (c, 0), (c, 0), (f, 28)],
            frozenset({"displace_when_lower_priority"}),
        ),
    )
    confirmed_only = [
        (f, 28),
        (c, 0),
        (f, 28),
        (p, 28),
        (c, 0),
        (c, 0),
        *[(f, 16 + i) for i in range(11)],
        (c, 0),
        (c, 0),
    ]
    add("confirmed_protected", _probe_run([*confirmed_only, (f, 6)]))
    add(
        "fault_displace_confirmed_allowed",
        _probe_run(
            [*confirmed_only, (f, 6)],
            frozenset({"displace_confirmed_allowed"}),
        ),
    )
    pending_only = [
        *[(f, 16 + i) for i in range(11)],
        (c, 0),
        (c, 0),
        (f, 28),
    ]
    add("pending_protected", _probe_run([*pending_only, (f, 6)]))
    add(
        "fault_displace_pending_allowed",
        _probe_run(
            [*pending_only, (f, 6)],
            frozenset({"displace_pending_allowed"}),
        ),
    )
    tie_setup = [
        (f, 29),
        (p, 29),
        (f, 29),
        (p, 29),
        (f, 29),
        (p, 29),
        (c, 0),
        (c, 0),
        (f, 30),
        (p, 30),
        (c, 0),
        (c, 0),
        *[(f, 16 + i) for i in range(10)],
        (c, 0),
        (c, 0),
    ]
    add("tie_lowest_occurrence_evicted", _probe_run([*tie_setup, (f, 6)]))
    add(
        "fault_tie_ignores_occurrence",
        _probe_run(
            [*tie_setup, (f, 6)],
            frozenset({"tie_ignores_occurrence"}),
        ),
    )
    dup_setup = [
        (f, 28),
        (p, 28),
        (c, 0),
        (c, 0),
        (f, 29),
        (f, 30),
    ]
    add("refail_updates_in_place", _probe_run([*dup_setup, (f, 28)]))
    add(
        "fault_duplicate_entry_created",
        _probe_run(
            [*dup_setup, (f, 28)],
            frozenset({"duplicate_entry_created"}),
        ),
    )
    add(
        "fault_occurrence_not_incremented",
        _probe_run(
            [*settled, (f, 28)],
            frozenset({"occurrence_not_incremented"}),
        ),
    )
    two_entries = [
        *confirmed,
        (f, 29),
        (p, 29),
        (c, 0),
        (c, 0),
    ]
    add("clear_removes_all", _probe_run([*two_entries, (cl, 0)]))
    add(
        "fault_clear_keeps_confirmed",
        _probe_run(
            [*two_entries, (cl, 0)],
            frozenset({"clear_keeps_confirmed"}),
        ),
    )
    add(
        "fault_pending_not_set",
        _probe_run([(f, 28)], frozenset({"pending_not_set"})),
    )
    add(
        "fault_confirmed_too_early",
        _probe_run([(f, 28)], frozenset({"confirmed_too_early"})),
    )
    add(
        "fault_capacity_over_accepts",
        _probe_run(
            [*full_settled, (f, 40)],
            frozenset({"capacity_over_accepts"}),
        ),
    )
    mem = DemMemory()
    mem.faults = frozenset({LIMITATION_KEY})
    for kind, event_id in [*full_settled, (f, 6), (f, 7)]:
        mem.apply(kind, event_id)
    add(
        "limitation_wear_view_equal",
        f"view={format_view(mem.view())} wear={mem.wear_samples}",
    )
    add("dtc_low_28", dtc_hex(28))
    add("dtc_high_6", dtc_hex(6))
    add("priority_low_28", str(event_priority(28)))
    add("priority_high_6", str(event_priority(6)))
    return rows


def _thresholds() -> dict[str, Any]:
    return {
        "memory_capacity": MEMORY_CAPACITY,
        "aging_limit": AGING_LIMIT,
        "confirm_min_cycles": CONFIRM_MIN_CYCLES,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "step_ms": STEP_MS,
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
        "fail_ops": int(run["op_counts"].get(OP_FAIL, 0)),
        "ok_ops": int(run["op_counts"].get(OP_OK, 0)),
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
        "seeds": _seed_vector(),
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
        "outcome_ref": _sum_scen_dict(scenarios, scenario_order, "outcome_ref"),
        "outcome_flt": _sum_scen_dict(scenarios, scenario_order, "outcome_flt"),
        "stores_ref": sum(
            scenarios[k]["stores_ref"] for k in scenario_order
        ),
        "displacements_ref": sum(
            scenarios[k]["displacements_ref"] for k in scenario_order
        ),
        "rejections_ref": sum(
            scenarios[k]["rejections_ref"] for k in scenario_order
        ),
        "aged_out_ref": sum(
            scenarios[k]["aged_out_ref"] for k in scenario_order
        ),
        "clears_ref": sum(scenarios[k]["clears_ref"] for k in scenario_order),
        "updates_ref": sum(
            scenarios[k]["updates_ref"] for k in scenario_order
        ),
        "duplicates_flt": sum(
            scenarios[k]["duplicates_flt"] for k in scenario_order
        ),
        "wear_samples_flt": sum(
            scenarios[k]["wear_samples_flt"] for k in scenario_order
        ),
        "checkpoints": sum(
            scenarios[k]["checkpoints_total"] for k in scenario_order
        ),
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


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    normal_trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
) -> dict[str, Any]:
    started = time.time()
    normal = run_normal_suite(normal_trials, base_seed)

    scenarios: dict[str, Any] = {}
    trace_run: dict[str, Any] = {}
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

    replay_seed = _trial_seed(
        base_seed, SCENARIO_ORDER.index(TRACE_SCENARIO) + 1, TRACE_TRIAL
    )
    replay_a = _run_timeline(
        replay_seed,
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
    )
    replay_b = _run_timeline(
        replay_seed,
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
    )
    replay = {
        "scenario": TRACE_SCENARIO,
        "seed": replay_seed,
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
        description="차량 SW QA #25 DEM 이벤트 메모리 우선순위 시뮬레이션"
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("reports/vehicle-sw-dem25/run.json"),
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
    t = run["totals"]
    n = run["normal"]
    print(
        f"elapsed {run['elapsed_s']}s · normal false {n['false_alarms']}/"
        f"{n['trials']} ({n['false_positive_rate_pct']} %) · "
        f"detected {t['detected']}/{t['target_trials']} "
        f"({t['detection_rate_pct']} %) · limitation "
        f"{t['limitation_detected']}/{t['limitation_trials']} · "
        f"control {t['control_false_alarms']}/{t['control_trials']}"
    )
    for key in SCENARIO_ORDER:
        s = run["scenarios"][key]
        print(
            f"{key}: detected {s['detected']}/{s['trials']} · "
            f"first {s['first_detection_time_ms']} · "
            f"recovery {s['recovery_time_median_ms']} · "
            f"events {s['event_count_total']} · "
            f"window {s['fault_start_ms']}~{s['fault_end_ms']} · "
            f"digest {s['state_digest_end']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
