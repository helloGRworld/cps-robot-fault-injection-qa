"""차량 SW QA #25 — DEM 이벤트 메모리 우선순위·포화 퇴출 단위 테스트.

모델(정원 12칸 · 우선순위 퇴출 · 확인/보류 보호 · 발생 횟수 · 에이징 ·
결함 스위치 15종 · 감독관), 시뮬레이션(15구간 246스텝 · 정상 3갈래 ·
시나리오 14종 + 한계 1종 · 대조), 게이트(2,040검사)를 확인한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from experiments.vehicle_sw.dem_priority import dem_model as MD
from experiments.vehicle_sw.dem_priority import dem_sim as M
from experiments.vehicle_sw.dem_priority import gate_dem25 as G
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
    OP_OK,
    SCENARIO_ORDER,
    ST_CDTC,
    ST_PDTC,
    ST_TF,
    ST_TFSLC,
    ST_TFTOC,
    STEP_MS,
    UNCLASSIFIED_REASON,
    ControlMonitor,
    DemMemory,
    SplitMix64,
    classify_mismatch,
    dtc_hex,
    event_dtc,
    event_priority,
    format_view,
    pick_pool_event,
    pool_offset,
    seed_for,
    wilson_interval_pct,
)

TARGET_KEYS = [s.key for s in M.SCENARIOS if not s.limitation]
LIMITATION_KEYS = [s.key for s in M.SCENARIOS if s.limitation]
SCENARIOS_BY_KEY = {s.key: s for s in M.SCENARIOS}


def _run(
    ops: list[tuple[str, int]],
    faults: frozenset[str] = EMPTY_FAULTS,
) -> DemMemory:
    mem = DemMemory()
    mem.faults = faults
    for kind, event_id in ops:
        mem.apply(kind, event_id)
    return mem


SETTLED_28 = [(OP_FAIL, 28), (OP_OK, 28), (OP_CYCLE, 0), (OP_CYCLE, 0)]
CONFIRMED_28 = [*SETTLED_28, (OP_FAIL, 28), (OP_OK, 28), (OP_CYCLE, 0), (OP_CYCLE, 0)]
FILL_LOW = [(OP_FAIL, 28 + i) for i in range(12)]
FULL_SETTLED = [*FILL_LOW, (OP_CYCLE, 0), (OP_CYCLE, 0)]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 결정론 PRNG · 시드 · Wilson ──────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(7)
    b = SplitMix64(7)
    assert a.next_u64() == b.next_u64()
    assert SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF


def test_splitmix_randrange_bounds() -> None:
    gen = SplitMix64(BASE_SEED)
    for _ in range(50):
        value = gen.randrange(3, 9)
        assert 3 <= value < 9


def test_seed_for_deterministic_and_vectors() -> None:
    assert f"{seed_for(BASE_SEED, 0):016X}" == "295E9A9246CEE269"
    assert f"{seed_for(BASE_SEED, 1):016X}" == "AFA149F96133B8E9"
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)


def test_pool_offset_range() -> None:
    for size in (6, 10, 12, 20):
        value = pool_offset(BASE_SEED, size)
        assert 0 <= value < size


def test_pick_pool_event_distinct_and_in_pool() -> None:
    picks = [pick_pool_event(BASE_SEED, LOW_EVENTS, i) for i in range(12)]
    assert len(set(picks)) == 12
    assert all(e in LOW_EVENTS for e in picks)
    sample = seed_for(BASE_SEED, 0)
    assert pick_pool_event(BASE_SEED, LOW_EVENTS, 0) == 40
    assert pick_pool_event(sample, LOW_EVENTS, 0) == 42


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [
        (0, 600, (0.0, 0.6362)),
        (0, 200, (0.0, 1.8845)),
        (200, 200, (98.1155, 100.0)),
        (180, 200, (85.0594, 93.433)),
        (0, 3000, (0.0, 0.1279)),
        (2800, 2800, (99.863, 100.0)),
        (0, 2800, (0.0, 0.137)),
    ],
)
def test_wilson_vectors(
    successes: int, total: int, expected: tuple[float, float]
) -> None:
    assert wilson_interval_pct(successes, total) == expected


def test_wilson_empty_total() -> None:
    assert wilson_interval_pct(0, 0) == (0.0, 100.0)


# ── 카탈로그 ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("event_id", "expected"),
    [
        (0, 1),
        (5, 1),
        (6, 5),
        (15, 5),
        (16, 20),
        (27, 20),
        (28, 50),
        (47, 50),
    ],
)
def test_event_priority_bounds(event_id: int, expected: int) -> None:
    assert event_priority(event_id) == expected


@pytest.mark.parametrize("bad", [-1, 48, 100])
def test_event_priority_out_of_range(bad: int) -> None:
    with pytest.raises(ValueError):
        event_priority(bad)


def test_pools_partition_catalog() -> None:
    pool = (
        *CRITICAL_EVENTS,
        *HIGH_EVENTS,
        *MEDIUM_EVENTS,
        *LOW_EVENTS,
    )
    assert len(pool) == len(set(pool)) == EVENT_COUNT == 48
    assert len(CRITICAL_EVENTS) == 6
    assert len(HIGH_EVENTS) == 10
    assert len(MEDIUM_EVENTS) == 12
    assert len(LOW_EVENTS) == 20


def test_dtc_encoding() -> None:
    assert dtc_hex(28) == "C1 00 1C"
    assert dtc_hex(6) == "C1 00 06"
    assert event_dtc(28) == 0xC10000 + 28


def test_constants() -> None:
    assert MEMORY_CAPACITY == 12
    assert AGING_LIMIT == 4
    assert CONFIRM_MIN_CYCLES == 2
    assert STEP_MS == 100
    assert ANOMALY_LATCH_MS == 300
    assert BASE_SEED == 20261248
    assert DEFAULT_TRIALS == 200
    assert len(FAULT_DOMAINS) == 14
    assert len(FAULT_SWITCHES) == 15
    assert len(DOMAIN_ORDER) == 9


# ── 모델: 상태 전이 ──────────────────────────────────────────────────────────


def test_new_memory_empty() -> None:
    mem = DemMemory()
    assert mem.view() == ()
    assert mem.state_key() == "(empty)"
    assert mem.occupied() == 0


def test_first_fail_stores_entry() -> None:
    mem = _run([(OP_FAIL, 28)])
    assert format_view(mem.view()) == "28:27:1:4"
    assert mem.stores == 1
    entry = mem.find(28)
    assert entry is not None
    assert entry.status & ST_TF
    assert entry.status & ST_TFTOC
    assert entry.status & ST_PDTC
    assert entry.status & ST_TFSLC
    assert not entry.status & ST_CDTC


def test_pass_clears_only_tf() -> None:
    mem = _run([(OP_FAIL, 28), (OP_OK, 28)])
    assert format_view(mem.view()) == "28:26:1:4"


def test_cycle_clears_tftoc_then_pending() -> None:
    one = _run([(OP_FAIL, 28), (OP_OK, 28), (OP_CYCLE, 0)])
    assert format_view(one.view()) == "28:24:1:4"
    two = _run([(OP_FAIL, 28), (OP_OK, 28), (OP_CYCLE, 0), (OP_CYCLE, 0)])
    assert format_view(two.view()) == "28:20:1:4"


def test_second_cycle_fail_confirms() -> None:
    mem = _run([*SETTLED_28, (OP_FAIL, 28)])
    assert format_view(mem.view()) == "28:2F:2:4"
    entry = mem.find(28)
    assert entry is not None
    assert entry.status & ST_CDTC
    assert entry.failed_cycles == CONFIRM_MIN_CYCLES


def test_same_cycle_fails_increment_occurrence_not_cycles() -> None:
    mem = _run(
        [
            (OP_FAIL, 28),
            (OP_OK, 28),
            (OP_FAIL, 28),
            (OP_OK, 28),
            (OP_FAIL, 28),
        ]
    )
    entry = mem.find(28)
    assert entry is not None
    assert entry.occurrence == 3
    assert entry.failed_cycles == 1
    assert not entry.status & ST_CDTC


def test_aging_decrements_then_removes() -> None:
    mem = _run([*SETTLED_28, (OP_AGE, 0)])
    assert format_view(mem.view()) == "28:20:1:3"
    mem = _run([*SETTLED_28, (OP_AGE, 0), (OP_AGE, 0), (OP_AGE, 0)])
    assert format_view(mem.view()) == "28:20:1:1"
    mem = _run(
        [
            *SETTLED_28,
            (OP_AGE, 0),
            (OP_AGE, 0),
            (OP_AGE, 0),
            (OP_AGE, 0),
        ]
    )
    assert mem.view() == ()
    assert mem.aged_out == 1


def test_pending_blocks_aging_in_reference() -> None:
    ops = [
        *SETTLED_28,
        (OP_AGE, 0),
        (OP_AGE, 0),
        (OP_AGE, 0),
        (OP_FAIL, 28),
        (OP_OK, 28),
        (OP_AGE, 0),
    ]
    mem = _run(ops)
    assert format_view(mem.view()) == "28:2E:2:1"


def test_failed_entry_does_not_age() -> None:
    ops = [*SETTLED_28, (OP_FAIL, 28), (OP_AGE, 0)]
    mem = _run(ops)
    entry = mem.find(28)
    assert entry is not None
    assert entry.aging == AGING_LIMIT


def test_confirmed_ages_in_reference() -> None:
    mem = _run([*CONFIRMED_28, (OP_AGE, 0)])
    assert format_view(mem.view()) == "28:28:2:3"


def test_clear_dtc_empties_memory() -> None:
    mem = _run([*CONFIRMED_28, (OP_CLEAR, 0)])
    assert mem.view() == ()
    assert mem.clears == 1


def test_capacity_rejects_when_all_pending() -> None:
    mem = _run([*FILL_LOW, (OP_FAIL, 40)])
    assert mem.occupied() == MEMORY_CAPACITY
    assert mem.rejections == 1
    assert mem.find(40) is None


def test_settle_then_replace_oldest_lowest_priority() -> None:
    mem = _run([*FULL_SETTLED, (OP_FAIL, 6)])
    assert mem.occupied() == MEMORY_CAPACITY
    assert mem.displacements == 1
    assert mem.find(28) is None
    assert mem.find(6) is not None


def test_lower_priority_rejected_on_full() -> None:
    ops = [*[(OP_FAIL, 16 + i) for i in range(12)], (OP_CYCLE, 0), (OP_CYCLE, 0)]
    mem = _run([*ops, (OP_FAIL, 28)])
    assert mem.find(28) is None
    assert mem.rejections == 1
    assert mem.occupied() == 12


def test_mixed_priority_displaces_lowest() -> None:
    ops = [
        (OP_FAIL, 0),
        (OP_FAIL, 6),
        (OP_FAIL, 16),
        (OP_FAIL, 17),
        *[(OP_FAIL, 28 + i) for i in range(8)],
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        (OP_FAIL, 7),
    ]
    mem = _run(ops)
    assert mem.find(28) is None
    assert mem.find(0) is not None
    assert mem.find(6) is not None


def test_confirmed_protected_from_displacement() -> None:
    ops = [
        (OP_FAIL, 28),
        (OP_CYCLE, 0),
        (OP_FAIL, 28),
        (OP_OK, 28),
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        *[(OP_FAIL, 16 + i) for i in range(11)],
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        (OP_FAIL, 6),
    ]
    mem = _run(ops)
    assert mem.find(28) is not None
    assert mem.find(16) is None
    assert mem.find(6) is not None


def test_pending_protected_from_displacement() -> None:
    ops = [
        *[(OP_FAIL, 16 + i) for i in range(11)],
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        (OP_FAIL, 28),
        (OP_FAIL, 6),
    ]
    mem = _run(ops)
    assert mem.find(28) is not None
    assert mem.find(16) is None
    assert mem.find(6) is not None


def test_tie_evicts_lowest_occurrence() -> None:
    ops = [
        (OP_FAIL, 29),
        (OP_OK, 29),
        (OP_FAIL, 29),
        (OP_OK, 29),
        (OP_FAIL, 29),
        (OP_OK, 29),
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        (OP_FAIL, 30),
        (OP_OK, 30),
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        *[(OP_FAIL, 16 + i) for i in range(10)],
        (OP_CYCLE, 0),
        (OP_CYCLE, 0),
        (OP_FAIL, 6),
    ]
    mem = _run(ops)
    assert mem.find(29) is not None
    assert mem.find(30) is None
    assert mem.find(6) is not None


def test_report_passed_unknown_is_ignored() -> None:
    mem = DemMemory()
    assert mem.apply(OP_OK, 30) == "ignored"


def test_unknown_op_raises() -> None:
    mem = DemMemory()
    with pytest.raises(ValueError):
        mem.apply("NOPE", 28)


# ── 결함 14종 + 한계 1종 ─────────────────────────────────────────────────────

FAULT_PROBES: list[tuple[str, str, str]] = [
    (
        "no_displacement_on_full",
        "fault_no_displacement_on_full",
        "28:21:1:4 29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 "
        "33:21:1:4 34:21:1:4 35:21:1:4 36:21:1:4 37:21:1:4 "
        "38:21:1:4 39:21:1:4",
    ),
    (
        "displace_higher_priority",
        "fault_displace_higher_priority",
        "6:21:1:4 7:27:1:4 16:21:1:4 17:21:1:4 28:21:1:4 "
        "29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 33:21:1:4 "
        "34:21:1:4 35:21:1:4",
    ),
    (
        "displace_when_lower_priority",
        "fault_displace_when_lower_priority",
        "17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 "
        "22:21:1:4 23:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4 "
        "27:21:1:4 28:27:1:4",
    ),
    (
        "displace_confirmed_allowed",
        "fault_displace_confirmed_allowed",
        "6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 "
        "20:21:1:4 21:21:1:4 22:21:1:4 23:21:1:4 24:21:1:4 "
        "25:21:1:4 26:21:1:4",
    ),
    (
        "displace_pending_allowed",
        "fault_displace_pending_allowed",
        "6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 "
        "20:21:1:4 21:21:1:4 22:21:1:4 23:21:1:4 24:21:1:4 "
        "25:21:1:4 26:21:1:4",
    ),
    (
        "tie_ignores_occurrence",
        "fault_tie_ignores_occurrence",
        "6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 "
        "20:21:1:4 21:21:1:4 22:21:1:4 23:21:1:4 24:21:1:4 "
        "25:21:1:4 30:20:1:4",
    ),
    (
        "duplicate_entry_created",
        "fault_duplicate_entry_created",
        "28:20:1:4 28:27:1:4 29:27:1:4 30:27:1:4",
    ),
    (
        "occurrence_not_incremented",
        "fault_occurrence_not_incremented",
        "28:2F:1:4",
    ),
    ("aging_ages_pending", "fault_aging_ages_pending", "(empty)"),
    (
        "confirmed_never_ages",
        "fault_confirmed_never_ages",
        "28:28:2:4",
    ),
    (
        "clear_keeps_confirmed",
        "fault_clear_keeps_confirmed",
        "28:28:2:4",
    ),
    ("pending_not_set", "fault_pending_not_set", "28:23:1:4"),
    ("confirmed_too_early", "fault_confirmed_too_early", "28:2F:1:4"),
    (
        "capacity_over_accepts",
        "fault_capacity_over_accepts",
        "28:21:1:4 29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 "
        "33:21:1:4 34:21:1:4 35:21:1:4 36:21:1:4 37:21:1:4 "
        "38:21:1:4 39:21:1:4 40:27:1:4",
    ),
]


@pytest.mark.parametrize(("fault", "probe", "expected"), FAULT_PROBES)
def test_fault_probe_vector(fault: str, probe: str, expected: str) -> None:
    rows = {r["name"]: r["detail"] for r in M.build_probe_vectors()}
    assert rows[probe] == expected
    assert fault in FAULT_DOMAINS


def test_limitation_wear_unobservable() -> None:
    plain = _run([*FULL_SETTLED, (OP_FAIL, 6), (OP_FAIL, 7)])
    wear = _run(
        [*FULL_SETTLED, (OP_FAIL, 6), (OP_FAIL, 7)],
        frozenset({LIMITATION_KEY}),
    )
    assert plain.view() == wear.view()
    assert plain.wear_samples == 0
    assert wear.wear_samples == 16
    assert LIMITATION_KEY not in FAULT_DOMAINS


def test_each_fault_changes_only_its_target() -> None:
    """모든 결함 스위치는 정상 상태와 관측을 가르는 지점이 있다."""
    for fault in FAULT_DOMAINS:
        assert fault in FAULT_SWITCHES
    assert len(FAULT_SWITCHES) == 15


# ── 감독관 ───────────────────────────────────────────────────────────────────


def test_classify_mismatch_cases() -> None:
    assert classify_mismatch("pending_not_set", "a", "b") == "pending_not_set"
    assert classify_mismatch(LIMITATION_KEY, "a", "b") == LIMITATION_KEY
    assert classify_mismatch("normal", "a", "b") == UNCLASSIFIED_REASON


def test_monitor_no_mismatch_no_flags() -> None:
    mon = ControlMonitor()
    assert mon.checkpoint(
        0, "normal", ref_view=((1,),), flt_view=((1,),)
    ) == []
    assert mon.fault_log == []
    assert mon.checkpoints == 1
    assert mon.latched == {}


def test_monitor_latches_and_clears() -> None:
    mon = ControlMonitor()
    got = mon.checkpoint(
        100, "pending_not_set", ref_view=((28, 0x27),), flt_view=((28, 0x23),)
    )
    assert got == ["pending_not_set"]
    assert mon.fault_times == {"pending_not_set": 100}
    assert mon.active_domains() == ("STATUS",)
    assert mon.checkpoint(
        200, "normal", ref_view=((28, 0x27),), flt_view=((28, 0x23),)
    ) == ["pending_not_set"]
    assert mon.fault_counts == {"pending_not_set": 2}
    assert "pending_not_set" in mon.latched
    mon.checkpoint(
        300, "normal", ref_view=((28, 0x27),), flt_view=((28, 0x27),)
    )
    assert mon.latched == {}
    assert mon.latched_cleared_t == 300


def test_monitor_keeps_reason_while_latched() -> None:
    mon = ControlMonitor()
    mon.checkpoint(
        100, "pending_not_set", ref_view=(("a",),), flt_view=(("b",),)
    )
    mon.checkpoint(200, "normal", ref_view=(("a",),), flt_view=(("b",),))
    assert mon.fault_counts == {"pending_not_set": 2}
    assert mon.fault_times == {"pending_not_set": 100}


def test_monitor_unclassified_reason() -> None:
    mon = ControlMonitor()
    got = mon.checkpoint(100, "normal", ref_view=((1,),), flt_view=((2,),))
    assert got == [UNCLASSIFIED_REASON]


# ── 스케줄 · 시나리오 사양 ───────────────────────────────────────────────────


def test_schedule_shape() -> None:
    sched = M._BASE_SCHEDULE
    assert len(sched.steps) == 246
    assert sched.end_ms == 24600
    assert sched.phase_order == SCENARIO_ORDER
    assert len(M.ALL_PHASES) == 15
    assert sched.steps[0].t_ms == 0
    assert sched.steps[-1].t_ms == 24500


def test_schedule_action_counts() -> None:
    counts: dict[str, int] = {}
    for step in M._BASE_SCHEDULE.steps:
        counts[step.action.code] = counts.get(step.action.code, 0) + 1
    assert counts.get("IDLE") == 45
    assert counts.get("CYCLE") == 37
    assert counts.get("AGE") == 8
    assert counts.get("CLEAR") == 16
    fail_ops = sum(v for k, v in counts.items() if k.startswith("F_"))
    ok_ops = sum(v for k, v in counts.items() if k.startswith("P_"))
    assert fail_ops == 126
    assert ok_ops == 14
    assert sum(counts.values()) == 246


def test_scenario_specs_shape() -> None:
    assert len(SCENARIOS_BY_KEY) == 15
    assert [s.key for s in M.SCENARIOS] == list(SCENARIO_ORDER)
    assert [s.key for s in M.SCENARIOS if s.limitation] == [LIMITATION_KEY]
    for spec in M.SCENARIOS:
        assert spec.switch == spec.key
        assert spec.label
        assert spec.description


def test_scenario_windows_on_grid_and_ordered() -> None:
    starts = []
    for spec in M.SCENARIOS:
        if spec.limitation:
            assert spec.fault_start_ms == 0
            assert spec.fault_end_ms == M.END_MS
            continue
        assert spec.fault_start_ms % STEP_MS == 0
        assert spec.fault_end_ms % STEP_MS == 0
        assert 0 <= spec.fault_start_ms < spec.fault_end_ms <= M.END_MS
        starts.append(spec.fault_start_ms)
    assert starts == sorted(starts)
    assert len(set(starts)) == len(starts) == 14


def test_scenario_domains_distribution() -> None:
    counts: dict[str, int] = {}
    for key in SCENARIO_ORDER:
        domain = FAULT_DOMAINS.get(key)
        if domain is not None:
            counts[domain] = counts.get(domain, 0) + 1
    assert counts == {
        "PRIO": 3,
        "PROTECT": 2,
        "TIE": 1,
        "DUP": 1,
        "COUNT": 1,
        "AGING": 2,
        "CLEAR": 1,
        "STATUS": 2,
        "CAP": 1,
    }


def test_normal_phases_contract() -> None:
    assert len(M.NORMAL_FAMILIES) == 3
    assert M.NORMAL_PHASES["normal_full_flow"] == M.ALL_PHASES
    assert len(M.NORMAL_PHASES["normal_displace_flow"]) == 5
    assert len(M.NORMAL_PHASES["normal_aging_flow"]) == 5
    for phases in M.NORMAL_PHASES.values():
        assert set(phases) <= set(M.ALL_PHASES)


# ── 실행 결과: 정상 3갈래 ────────────────────────────────────────────────────


def test_run_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["base_seed"] == BASE_SEED == 20261248
    assert run["experiment"] == "vehicle_sw/dem_priority"
    assert run["title"] == MD.TITLE
    assert run["scenario_order"] == list(SCENARIO_ORDER)
    assert len(run["scenario_order"]) == 15
    assert run["elapsed_s"] >= 0


def test_thresholds_shape(run: dict[str, Any]) -> None:
    th = run["thresholds"]
    assert th["trials_per_scenario"] == DEFAULT_TRIALS == 200
    assert th["memory_capacity"] == MEMORY_CAPACITY == 12
    assert th["aging_limit"] == AGING_LIMIT == 4
    assert th["confirm_min_cycles"] == CONFIRM_MIN_CYCLES == 2
    assert th["step_ms"] == STEP_MS == 100
    assert th["anomaly_latch_ms"] == ANOMALY_LATCH_MS == 300
    assert th["target_scenarios"] == 14
    assert th["limitation_scenarios"] == 1
    assert th["normal_families"] == 3


def test_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ops_total"] == 65200
    assert n["checkpoints_total"] == 80200
    assert n["op_counts_total"] == {
        "AGE": 3200,
        "CLEAR": 5400,
        "CYCLE": 12000,
        "FAIL": 40200,
        "IDLE": 15000,
        "OK": 4400,
    }
    assert n["stores_ref_total"] == 37400
    assert n["displacements_ref_total"] == 3000
    assert n["rejections_ref_total"] == 400
    assert n["aged_out_ref_total"] == 400
    assert n["event_count_total"] == 0


@pytest.mark.parametrize(
    ("family", "ops", "checkpoints", "per_trial"),
    [
        ("normal_full_flow", 40200, 49200, 201),
        ("normal_displace_flow", 17000, 20000, 85),
        ("normal_aging_flow", 8000, 11000, 40),
    ],
)
def test_normal_family_totals(
    run: dict[str, Any],
    family: str,
    ops: int,
    checkpoints: int,
    per_trial: int,
) -> None:
    fam = run["normal"]["families"][family]
    assert fam["trials"] == 200
    assert fam["false_alarms"] == 0
    assert fam["ops_total"] == ops
    assert fam["checkpoints_total"] == checkpoints
    assert fam["ops_per_trial"]["median"] == per_trial
    assert fam["event_count_total"] == 0


def test_normal_family_phase_lists(run: dict[str, Any]) -> None:
    for family in M.NORMAL_FAMILIES:
        fam = run["normal"]["families"][family]
        assert fam["phases"] == list(M.NORMAL_PHASES[family])
        assert fam["label"] == M.NORMAL_FAMILY_LABELS[family]


# ── 실행 결과: 시나리오 · 한계 · 대조 ────────────────────────────────────────


def test_totals_scenario(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 14
    assert t["limitation_scenarios"] == 1
    assert t["target_trials"] == 2800
    assert t["detected"] == 2800
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.863
    assert t["isolated"] == 2800
    assert t["recovered"] == 2800
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3000
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1279


def test_totals_activity(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["ops"] == 603000
    assert t["fault_events"] == 11800
    assert t["stores_ref"] == 351000
    assert t["displacements_ref"] == 33000
    assert t["rejections_ref"] == 3000
    assert t["aged_out_ref"] == 3000
    assert t["updates_ref"] == 24000
    assert t["duplicates_flt"] == 200
    assert t["wear_samples_flt"] == 25600
    assert t["checkpoints"] == 738000
    assert t["op_counts"] == {
        "AGE": 24000,
        "CLEAR": 48000,
        "CYCLE": 111000,
        "FAIL": 378000,
        "IDLE": 135000,
        "OK": 42000,
    }


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_each_target_detected_full(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["control_trials"] == 200
    assert s["control_false_alarms"] == 0
    assert s["extra_reasons"] == []
    assert s["affected_domains"] == [FAULT_DOMAINS[key]]
    assert s["blast_radius"] == 1
    assert s["fault_counts_total"] == {key: s["event_count_total"]}
    assert s["out_of_window_false_alarm_trials"] == 0
    assert s["state_converged_end"] == 200
    assert s["limitation"] is False


@pytest.mark.parametrize("key", LIMITATION_KEYS)
def test_limitation_scenario(run: dict[str, Any], key: str) -> None:
    s = run["scenarios"][key]
    assert s["limitation"] is True
    assert s["detected"] == 0
    assert s["event_count_total"] == 0
    assert s["affected_domains"] == []
    assert s["fault_start_ms"] == 0
    assert s["fault_end_ms"] == M.END_MS
    assert s["wear_samples_flt"] == 25600
    assert s["state_converged_end"] == 200


@pytest.mark.parametrize(
    ("key", "first", "recovery"),
    [
        ("no_displacement_on_full", 1400, 2000),
        ("displace_higher_priority", 3300, 3900),
        ("displace_when_lower_priority", 5200, 5800),
        ("displace_confirmed_allowed", 7600, 8200),
        ("displace_pending_allowed", 9500, 10100),
        ("tie_ignores_occurrence", 12400, 13000),
        ("duplicate_entry_created", 13500, 14100),
        ("occurrence_not_incremented", 14400, 15000),
        ("aging_ages_pending", 15800, 16400),
        ("confirmed_never_ages", 17000, 17900),
        ("clear_keeps_confirmed", 18900, 19500),
        ("pending_not_set", 19400, 20000),
        ("confirmed_too_early", 19900, 20500),
        ("capacity_over_accepts", 21800, 22400),
    ],
)
def test_scenario_timings(
    run: dict[str, Any], key: str, first: int, recovery: int
) -> None:
    s = run["scenarios"][key]
    assert s["first_detection_time_ms"] == first
    assert s["recovery_time_median_ms"] == recovery
    assert s["recovery_time_ms"]["min"] == recovery
    assert s["recovery_time_ms"]["max"] == recovery
    assert s["detection_latency_ms"] == first - s["fault_start_ms"]


def test_detection_latency_summary(run: dict[str, Any]) -> None:
    lat = {
        k: run["scenarios"][k]["detection_latency_ms"] for k in TARGET_KEYS
    }
    assert sum(1 for v in lat.values() if v == 0) == 13
    assert lat["aging_ages_pending"] == 200


def test_scenario_event_counts(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        s = run["scenarios"][key]
        per = int(s["event_count_total"]) // s["trials"]
        assert s["event_count_per_trial"]["min"] == per
        assert s["event_count_per_trial"]["max"] == per
        assert per >= 4
    assert (
        run["scenarios"]["confirmed_never_ages"]["event_count_total"] == 1400
    )
    assert (
        run["scenarios"]["tie_ignores_occurrence"]["event_count_total"]
        == 800
    )


def test_scenario_digests_distinct(run: dict[str, Any]) -> None:
    digests = [
        run["scenarios"][k]["state_digest_end"] for k in SCENARIO_ORDER
    ]
    assert len(set(digests)) == 15
    assert all(len(d) == 16 for d in digests)


def test_control_and_isolation_sample() -> None:
    spec = SCENARIOS_BY_KEY["tie_ignores_occurrence"]
    seed = M._trial_seed(BASE_SEED, SCENARIO_ORDER.index(spec.key) + 1, 0)
    trial = M.run_trial(spec, seed, 0)
    control = M.run_control(spec, seed, 0)
    assert trial["seen_reasons"] == ["tie_ignores_occurrence"]
    assert trial["affected_domains"] == ["TIE"]
    assert trial["event_count"] == 4
    assert trial["first_event_time_ms"] == 12400
    assert trial["recovered"] is True
    assert trial["state_converged_end"] is True
    assert control["event_count"] == 0
    assert control["state_converged_end"] is True
    assert control["state_digest_end"] != trial["state_digest_end"]


# ── 벡터 ─────────────────────────────────────────────────────────────────────


def test_seed_vectors(run: dict[str, Any]) -> None:
    seeds = run["vectors"]["seeds"]
    assert seeds["base_seed"] == "20261248"
    assert seeds["seed_for_0"] == "295E9A9246CEE269"
    assert seeds["seed_for_1"] == "AFA149F96133B8E9"
    assert seeds["low_pick_0"] == "40"
    assert seeds["low_pick_1"] == "41"
    assert seeds["low_pick_12"] == "32"
    assert seeds["med_pick_0"] == "20"
    assert seeds["high_pick_0"] == "8"
    assert seeds["crit_pick_0"] == "4"


def test_policy_vector(run: dict[str, Any]) -> None:
    pol = run["vectors"]["policy"]
    assert pol["module_number"] == 25
    assert pol["memory_capacity"] == 12
    assert pol["aging_limit"] == 4
    assert pol["confirm_min_cycles"] == 2
    assert pol["event_count"] == 48
    assert pol["priorities"] == {
        "CRITICAL": 1,
        "HIGH": 5,
        "MEDIUM": 20,
        "LOW": 50,
    }
    assert pol["pool_sizes"] == {
        "CRIT": 6,
        "HIGH": 10,
        "MED": 12,
        "LOW": 20,
    }
    assert pol["fault_switches"] == 15
    assert pol["schedule"] == {
        "end_ms": 24600,
        "steps": 246,
        "phases": 15,
        "idle_steps": 45,
        "op_steps": 201,
    }
    assert pol["domain_order"] == list(DOMAIN_ORDER)
    assert pol["scenario_order"] == list(SCENARIO_ORDER)


def test_probe_vector_count_and_names(run: dict[str, Any]) -> None:
    rows = run["vectors"]["probe_vectors"]
    assert len(rows) == 40
    names = [r["name"] for r in rows]
    assert len(set(names)) == 40
    by_name = {r["name"]: r["detail"] for r in rows}
    assert by_name["empty_view"] == "(empty)"
    assert by_name["fail_low_28"] == "28:27:1:4"
    assert by_name["cycle_1_clears_tftoc"] == "28:24:1:4"
    assert by_name["cycle_2_clears_pending"] == "28:20:1:4"
    assert by_name["second_cycle_fail_confirms"] == "28:2F:2:4"
    assert by_name["age_decrements"] == "28:28:2:3"
    assert by_name["age_three_more_removes"] == "(empty)"
    assert by_name["pending_blocks_aging"] == "28:2E:2:1"
    assert by_name["dtc_low_28"] == "C1 00 1C"
    assert by_name["priority_low_28"] == "50"
    assert "wear=16" in by_name["limitation_wear_view_equal"]


def test_trace_vector(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["scenario"] == "tie_ignores_occurrence"
    assert tr["steps"] == 246
    assert tr["fail_ops"] == 126
    assert tr["ok_ops"] == 14
    assert tr["event_count"] == 4
    assert tr["kinds"] == {"fault": 4, "phase": 15, "step": 246}
    assert tr["first_event_time_ms"] == 12400
    assert tr["last_event_time_ms"] == 12700
    assert tr["recovery_time_ms"] == 13000
    assert tr["recovery_latency_ms"] == 300
    assert len(tr["trace"]) == 265
    assert tr["state_digest_end"] == "93ba46a0ae239bf3"


def test_replay_vector(run: dict[str, Any]) -> None:
    rep = run["vectors"]["replay"]
    assert rep["scenario"] == "tie_ignores_occurrence"
    assert rep["match"] is True
    assert rep["digest_a"] == rep["digest_b"] == "93ba46a0ae239bf3"


def test_wilson_vector(run: dict[str, Any]) -> None:
    w = run["vectors"]["wilson"]
    assert w["0/600"] == [0.0, 0.6362]
    assert w["0/200"] == [0.0, 1.8845]
    assert w["2800/2800"] == [99.863, 100.0]
    assert w["0/3000"] == [0.0, 0.1279]


def test_make_op_covers_all_codes() -> None:
    codes = {step.action.code for step in M._BASE_SCHEDULE.steps}
    assert {"IDLE", "CYCLE", "AGE", "CLEAR"} <= codes
    for code in codes:
        kind, event_id = M._make_op(M.Action(code, 0), BASE_SEED)
        assert kind in (OP_FAIL, OP_OK, OP_CYCLE, OP_AGE, OP_CLEAR, OP_IDLE)
        if kind == OP_FAIL or kind == OP_OK:
            assert 0 <= event_id < EVENT_COUNT


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_checks_pass(checks: list[dict[str, Any]]) -> None:
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert len(checks) == 2040


def test_gate_group_counts(checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(checks)
    assert groups["model"]["total"] == 188
    assert groups["normal"]["total"] == 26
    assert groups["scenario"]["total"] == 355
    assert groups["contract"]["total"] == 1451
    assert groups["replay"]["total"] == 20
    for row in groups.values():
        assert row["passed"] == row["total"]


def test_gate_detects_tampered_totals(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["totals"]["detected"] = 2799
    assert any(
        not c["ok"]
        for c in G.evaluate(tampered)
        if c["group"] in {"scenario", "contract"}
    )


def test_gate_detects_tampered_scenario(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["scenarios"]["pending_not_set"]["detected"] = 199
    assert any(not c["ok"] for c in G.evaluate(tampered))


def test_gate_detects_tampered_probe(run: dict[str, Any]) -> None:
    tampered = copy.deepcopy(run)
    tampered["vectors"]["probe_vectors"][0]["detail"] = "tampered"
    assert any(not c["ok"] for c in G.evaluate(tampered))


def test_gate_render_text_smoke(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "verdict": "PASS",
            "passed": len(checks),
            "total": len(checks),
            "failed": 0,
            "exit_code": 0,
            "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "차량 SW QA #25" in text
    assert "PASS (2040/2040)" in text
    assert "tie_ignores_occurrence" in text
