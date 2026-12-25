"""차량 SW QA #10 — 가상 회귀 스위트 플레이키 진단·시드 재현·ddmin 축소 단위 테스트.

모델 상수·패턴 13종, SplitMix64·Wilson 구간, 오라클 경계(양성·음성·순서 반전),
ddmin(합성 벡터·1-최소·비실패·순서 보존), 시뮬레이션(정상 3갈래·패턴 12종·한계 1종·
대조·안정 재현), 게이트(731검사)를 확인한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from experiments.vehicle_sw.flaky_delta_debug import flaky_model as F
from experiments.vehicle_sw.flaky_delta_debug import flaky_sim as M
from experiments.vehicle_sw.flaky_delta_debug import gate_flaky10 as G
from experiments.vehicle_sw.flaky_delta_debug.flaky_model import (
    BASE_SEED,
    BENIGN_JITTER_MS,
    BITFLIP_RATE,
    CLOCK_BOUNDARY_MS,
    CLOCK_EDGE_MS,
    DEADLINE_MS,
    JITTER_LIMIT_MS,
    JITTER_SPIKE_MS,
    LIMITATION_KEY,
    MAX_RETRIES,
    NORMAL_FAMILIES,
    PATTERN_BY_KEY,
    PATTERNS,
    RARE_BRANCH_RATE,
    SUITE_SIZE,
    SUITE_TESTS,
    TARGET_KEYS,
    THRESHOLD_STEP_MS,
    TIMEOUT_MS,
    TRACE_BASE_LEN,
    TRACE_SPREAD,
    EventKind,
    SplitMix64,
    TraceEvent,
    classify_signature,
    ddmin,
    median,
    oracle_fails,
    reduction_pct,
    signature,
    verify_one_minimal,
    wilson_interval_pct,
    wilson_upper_pct,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 4초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _ev(kind: str, idx: int = 0) -> TraceEvent:
    return TraceEvent(
        idx=idx,
        code=f"E{idx + 1:02d}",
        kind=kind,
        target="test",
        detail=f"test {kind}",
    )


def _noise(n: int = 3) -> list[TraceEvent]:
    return [
        TraceEvent(idx=i, code=f"N{i + 1:02d}", kind="nominal",
                   target="suite_harness", detail="power_on")
        for i in range(n)
    ]


# ── 상수·패턴 목록 ──────────────────────────────────────────────────────────
def test_base_seed_is_next_after_ftti() -> None:
    assert BASE_SEED == 20261234


def test_suite_size_and_tests() -> None:
    assert SUITE_SIZE == 24
    assert len(SUITE_TESTS) == 24
    assert len(set(SUITE_TESTS)) == 24


def test_max_retries_and_trace_bounds() -> None:
    assert MAX_RETRIES == 3
    assert TRACE_BASE_LEN == 40
    assert TRACE_SPREAD == 7


def test_pattern_counts() -> None:
    assert len(PATTERNS) == 13
    assert len(TARGET_KEYS) == 12
    assert len(LIMITATION_KEY) > 0
    assert LIMITATION_KEY == "background_bitflip_rare_unseen"
    assert LIMITATION_KEY not in TARGET_KEYS


def test_pattern_keys_unique() -> None:
    keys = [p.key for p in PATTERNS]
    assert len(keys) == len(set(keys))


def test_every_target_test_in_suite_and_distinct() -> None:
    tests = [PATTERN_BY_KEY[k].test for k in TARGET_KEYS]
    assert len(tests) == len(set(tests))
    assert all(t in SUITE_TESTS for t in tests)


def test_limitation_test_in_suite() -> None:
    assert PATTERN_BY_KEY[LIMITATION_KEY].test in SUITE_TESTS


@pytest.mark.parametrize(
    ("key", "prior"),
    [
        ("timing_jitter_race", 0.15),
        ("order_dependent_state_leak", 0.10),
        ("async_callback_reorder", 0.20),
        ("uninitialized_buffer_flake", 0.06),
        ("shared_temp_resource_contention", 0.12),
        ("clock_boundary_rounding", 0.09),
        ("seed_dependent_rare_fault", 0.05),
        ("retry_masks_real_bug", 0.25),
        ("intermittent_bus_drop", 0.07),
        ("timeout_threshold_border", 0.11),
        ("two_event_interaction_bug", 0.08),
        ("three_event_min_repro", 0.04),
        ("background_bitflip_rare_unseen", BITFLIP_RATE),
    ],
)
def test_prior_values(key: str, prior: float) -> None:
    assert PATTERN_BY_KEY[key].prior_p == prior


def test_thresholds() -> None:
    assert JITTER_LIMIT_MS == 5.0
    assert BENIGN_JITTER_MS == 2.0
    assert JITTER_SPIKE_MS == 9.0
    assert DEADLINE_MS == 10.0
    assert TIMEOUT_MS == 100.0
    assert THRESHOLD_STEP_MS == 101.2
    assert CLOCK_BOUNDARY_MS == 1000.0
    assert CLOCK_EDGE_MS == 999.6
    assert RARE_BRANCH_RATE == 0.03125
    assert BITFLIP_RATE == 0.0002


def test_threshold_relationships() -> None:
    assert JITTER_SPIKE_MS > JITTER_LIMIT_MS >= BENIGN_JITTER_MS
    assert THRESHOLD_STEP_MS > TIMEOUT_MS
    assert CLOCK_EDGE_MS < CLOCK_BOUNDARY_MS


def test_normal_families() -> None:
    assert len(NORMAL_FAMILIES) == 3
    assert NORMAL_FAMILIES == (
        "normal_stable_suite",
        "normal_benign_jitter",
        "normal_ordered_callback",
    )
    assert set(NORMAL_FAMILIES) == set(F.NORMAL_FAMILY_LABELS)


def test_event_kind_is_str_enum() -> None:
    assert EventKind.JITTER_SPIKE == "jitter_spike"
    assert str(EventKind.NOMINAL) == "nominal"


# ── TraceEvent ──────────────────────────────────────────────────────────────
def test_trace_event_round_trip() -> None:
    ev = TraceEvent(idx=3, code="E01", kind="jitter_spike", target="t", detail="d")
    raw = ev.to_dict()
    assert raw == {
        "idx": 3,
        "code": "E01",
        "kind": "jitter_spike",
        "target": "t",
        "detail": "d",
    }
    assert TraceEvent.from_dict(raw) == ev


def test_trace_event_frozen() -> None:
    ev = _ev("nominal")
    with pytest.raises(FrozenInstanceError):
        ev.__setattr__("kind", "x")


# ── 유틸 ────────────────────────────────────────────────────────────────────
def test_splitmix64_first3() -> None:
    rng = SplitMix64(BASE_SEED)
    got = [rng.next_u64(), rng.next_u64(), rng.next_u64()]
    assert got == [
        17045974672623189491,
        6548209977744377522,
        2579461086850455227,
    ]


def test_splitmix64_same_seed_same_stream() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]


def test_splitmix64_randrange_bounds() -> None:
    rng = SplitMix64(7)
    vals = [rng.randrange(7) for _ in range(200)]
    assert min(vals) >= 0
    assert max(vals) <= 6
    assert len(set(vals)) > 1


def test_splitmix64_randrange_two_args() -> None:
    rng = SplitMix64(7)
    assert all(5 <= rng.randrange(5, 9) < 9 for _ in range(50))


def test_splitmix64_randrange_empty_raises() -> None:
    with pytest.raises(ValueError):
        SplitMix64(1).randrange(3, 3)


def test_splitmix64_uniform_range() -> None:
    rng = SplitMix64(11)
    vals = [rng.uniform() for _ in range(100)]
    assert all(0.0 <= v < 1.0 for v in vals)
    assert rng.uniform(10.0, 20.0) >= 10.0


def test_median_odd_even() -> None:
    assert median([3.0, 1.0, 2.0]) == 2.0
    assert median([4.0, 1.0, 3.0, 2.0]) == 2.5


def test_median_empty_raises() -> None:
    with pytest.raises(ValueError):
        median([])


def test_wilson_upper_zero() -> None:
    assert round(wilson_upper_pct(0, 600), 4) == 0.6362
    assert round(wilson_upper_pct(0, 200), 4) == 1.8846


def test_wilson_interval_known() -> None:
    lo, hi = wilson_interval_pct(30, 200)
    assert round(lo, 4) == 10.7135
    assert round(hi, 4) == 20.6057


def test_wilson_interval_zero_n() -> None:
    assert wilson_interval_pct(0, 0) == (0.0, 100.0)


def test_wilson_full_range() -> None:
    assert round(wilson_upper_pct(200, 200), 4) == 100.0
    assert wilson_interval_pct(200, 200)[0] > 90.0


def test_wilson_lower_non_negative() -> None:
    assert wilson_interval_pct(0, 10)[0] >= 0.0


def test_reduction_pct_cases() -> None:
    assert reduction_pct(40, 2) == 95.0
    assert round(reduction_pct(46, 3), 3) == 93.478
    assert reduction_pct(40, 40) == 0.0
    assert reduction_pct(0, 0) == 0.0


# ── 오라클 ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_oracle_positive(spec: F.PatternSpec) -> None:
    evs = [_ev(kind, i) for i, (kind, _t, _d) in enumerate(spec.essential)]
    assert oracle_fails(spec.key, evs) is True


@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_oracle_negative_noise_only(spec: F.PatternSpec) -> None:
    assert oracle_fails(spec.key, _noise(5)) is False


@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_oracle_negative_empty(spec: F.PatternSpec) -> None:
    assert oracle_fails(spec.key, []) is False


@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_oracle_noise_does_not_matter(spec: F.PatternSpec) -> None:
    evs = [_ev(kind, i) for i, (kind, _t, _d) in enumerate(spec.essential)]
    assert oracle_fails(spec.key, _noise(3) + evs + _noise(3)) is True


@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_oracle_drop_each_essential(spec: F.PatternSpec) -> None:
    evs = [_ev(kind, i) for i, (kind, _t, _d) in enumerate(spec.essential)]
    if len(evs) < 2:
        return
    for i in range(len(evs)):
        assert oracle_fails(spec.key, evs[:i] + evs[i + 1 :]) is False


def test_oracle_timing_reversed_order() -> None:
    evs = [_ev("deadline_check", 0), _ev("jitter_spike", 1)]
    assert oracle_fails("timing_jitter_race", evs) is False


def test_oracle_leak_reversed_order() -> None:
    evs = [_ev("leak_read", 0), _ev("leak_write", 1)]
    assert oracle_fails("order_dependent_state_leak", evs) is False


def test_oracle_callback_ordered_is_ok() -> None:
    evs = [_ev("cb_a", 0), _ev("cb_b", 1)]
    assert oracle_fails("async_callback_reorder", evs) is False


def test_oracle_bus_reversed_order() -> None:
    evs = [_ev("bus_read", 0), _ev("bus_drop", 1)]
    assert oracle_fails("intermittent_bus_drop", evs) is False


def test_oracle_retry_reversed_order() -> None:
    evs = [_ev("recheck_no_retry", 0), _ev("corrupt", 1)]
    assert oracle_fails("retry_masks_real_bug", evs) is False


def test_oracle_benign_jitter_is_not_a_spike() -> None:
    evs = [_ev("benign_jitter", 0), _ev("deadline_check", 1)]
    assert oracle_fails("timing_jitter_race", evs) is False


def test_oracle_and_rules_order_free() -> None:
    assert oracle_fails(
        "three_event_min_repro",
        [_ev("event_r"), _ev("event_q"), _ev("event_p")],
    )
    assert oracle_fails(
        "two_event_interaction_bug", [_ev("event_y"), _ev("event_x")]
    )
    assert oracle_fails(
        "clock_boundary_rounding", [_ev("clock_check"), _ev("clock_edge")]
    )


def test_oracle_unknown_pattern_raises() -> None:
    with pytest.raises(KeyError):
        oracle_fails("no_such_pattern", [])


def test_signature_ignores_nominal() -> None:
    assert signature(_noise(2) + [_ev("jitter_spike")]) == ("jitter_spike",)


def test_signature_sorted_unique() -> None:
    sig = signature([_ev("cb_b"), _ev("cb_a"), _ev("cb_a")])
    assert sig == ("cb_a", "cb_b")


def test_classify_none_for_noise() -> None:
    assert classify_signature(("nominal",)) is None


def test_classify_none_for_unknown() -> None:
    assert classify_signature(("jitter_spike",)) is None


@pytest.mark.parametrize("spec", PATTERNS, ids=[p.key for p in PATTERNS])
def test_classify_each_pattern(spec: F.PatternSpec) -> None:
    assert classify_signature(spec.minimal_kinds) == spec.key


def test_minimal_kinds_are_sorted_and_unique() -> None:
    for spec in PATTERNS:
        assert list(spec.minimal_kinds) == sorted(set(spec.minimal_kinds))


# ── ddmin ───────────────────────────────────────────────────────────────────
def test_ddmin_vector_single() -> None:
    events = [
        TraceEvent(idx=i, code=f"E{i + 1:02d}", kind=k, target="s", detail=k)
        for i, k in enumerate(["nominal"] * 40)
    ]
    events[17] = TraceEvent(idx=17, code="E18", kind="slow_step", target="s",
                            detail="slow")
    minimal, calls = ddmin(
        events, lambda s: oracle_fails("timeout_threshold_border", s)
    )
    assert len(minimal) == 1
    assert minimal[0].kind == "slow_step"
    assert calls == 9
    assert reduction_pct(40, len(minimal)) == 97.5


def test_ddmin_vector_pair() -> None:
    kinds: list[str] = ["nominal"] * 40
    kinds[9] = "jitter_spike"
    kinds[31] = "deadline_check"
    events = [
        TraceEvent(idx=i, code=f"E{i + 1:02d}", kind=k, target="s", detail=k)
        for i, k in enumerate(kinds)
    ]
    minimal, calls = ddmin(
        events, lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert [e.kind for e in minimal] == ["jitter_spike", "deadline_check"]
    assert calls == 74
    assert round(reduction_pct(40, 2), 3) == 95.0


def test_ddmin_vector_triple() -> None:
    kinds: list[str] = ["nominal"] * 46
    kinds[5] = "event_p"
    kinds[21] = "event_q"
    kinds[39] = "event_r"
    events = [
        TraceEvent(idx=i, code=f"E{i + 1:02d}", kind=k, target="s", detail=k)
        for i, k in enumerate(kinds)
    ]
    minimal, calls = ddmin(
        events, lambda s: oracle_fails("three_event_min_repro", s)
    )
    assert sorted(e.kind for e in minimal) == ["event_p", "event_q", "event_r"]
    assert calls == 110
    assert round(reduction_pct(46, 3), 3) == 93.478


def test_ddmin_non_failing_returns_empty() -> None:
    minimal, calls = ddmin(
        _noise(3), lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert minimal == []
    assert calls == 1


def test_ddmin_empty_returns_empty() -> None:
    empty: list[TraceEvent] = []
    minimal, calls = ddmin(
        empty, lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert minimal == []
    assert calls == 1


def test_ddmin_single_element_kept() -> None:
    minimal, calls = ddmin(
        [_ev("slow_step")], lambda s: oracle_fails("timeout_threshold_border", s)
    )
    assert [e.kind for e in minimal] == ["slow_step"]
    assert calls == 1


def test_ddmin_result_is_1_minimal() -> None:
    events = _noise(8) + [_ev("jitter_spike", 8), _ev("deadline_check", 9)]

    def test(sub: Sequence[TraceEvent]) -> bool:
        return oracle_fails("timing_jitter_race", sub)

    minimal, _calls = ddmin(events, test)
    ok, _n = verify_one_minimal(minimal, test)
    assert ok is True
    assert len(minimal) == 2


def test_ddmin_keeps_relative_order() -> None:
    events = _noise(5) + [_ev("leak_write", 5), _ev("leak_read", 6)]
    minimal, _calls = ddmin(
        events, lambda s: oracle_fails("order_dependent_state_leak", s)
    )
    idxs = [e.idx for e in minimal]
    assert idxs == sorted(idxs)
    assert idxs == [5, 6]


def test_ddmin_is_subsequence() -> None:
    events = _noise(6) + [_ev("event_p", 6), _ev("event_q", 7), _ev("event_r", 8)]
    minimal, _calls = ddmin(
        events, lambda s: oracle_fails("three_event_min_repro", s)
    )
    assert all(e in events for e in minimal)


def test_ddmin_minimal_reproduces_failure() -> None:
    events = _noise(10) + [_ev("bus_drop", 10), _ev("bus_read", 11)]
    minimal, _calls = ddmin(
        events, lambda s: oracle_fails("intermittent_bus_drop", s)
    )
    assert oracle_fails("intermittent_bus_drop", minimal) is True


def test_verify_one_minimal_negative() -> None:
    noisy = [_ev("jitter_spike"), _ev("nominal"), _ev("deadline_check")]
    ok, _n = verify_one_minimal(
        noisy, lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert ok is False


def test_verify_one_minimal_empty_false() -> None:
    ok, n = verify_one_minimal(
        [], lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert ok is False
    assert n == 0


def test_verify_one_minimal_calls() -> None:
    events = [_ev("jitter_spike", 0), _ev("deadline_check", 1)]
    ok, n = verify_one_minimal(
        events, lambda s: oracle_fails("timing_jitter_race", s)
    )
    assert ok is True
    assert n == 2


def test_ddmin_and_rule_pair() -> None:
    events = [_ev("temp_hold_b", 0), _ev("temp_hold_a", 1)]
    minimal, _calls = ddmin(
        events, lambda s: oracle_fails("shared_temp_resource_contention", s)
    )
    assert len(minimal) == 2


def test_ddmin_any_rule_single() -> None:
    trace = _noise(9)
    trace[4] = _ev("rare_branch", 4)
    minimal, _calls = ddmin(
        trace, lambda s: oracle_fails("seed_dependent_rare_fault", s)
    )
    assert [e.kind for e in minimal] == ["rare_branch"]


# ── 시뮬레이션 단위 ─────────────────────────────────────────────────────────
def test_trial_seed_deterministic_and_distinct() -> None:
    a = M._trial_seed(BASE_SEED, 0, 0)
    assert a == M._trial_seed(BASE_SEED, 0, 0)
    assert a != M._trial_seed(BASE_SEED, 0, 1)
    assert a != M._trial_seed(BASE_SEED, 1, 0)


def test_run_trial_same_seed_identical() -> None:
    seed = M._trial_seed(BASE_SEED, 0, 2)
    a = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    b = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    assert a == b
    assert a.failed is True


def test_run_trial_inject_false_never_fails() -> None:
    for trial in range(30):
        seed = M._trial_seed(BASE_SEED, 0, trial)
        out = M.run_trial("timing_jitter_race", seed, trial=trial, inject=False)
        assert out.failed is False
        assert out.suite_visible_fail is False


def test_run_trial_failing_trace_essentials() -> None:
    seed = M._trial_seed(BASE_SEED, 0, 2)
    out = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    assert out.essential == ("jitter_spike", "deadline_check")
    assert 40 <= out.trace_len <= 47


def test_run_trial_failing_trace_is_entry_constrained() -> None:
    seed = M._trial_seed(BASE_SEED, 0, 2)
    out = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    ess = [e for e in out.trace if e.code.startswith("E")]
    nom = [e for e in out.trace if e.code.startswith("N")]
    assert [e.code for e in ess] == ["E01", "E02"]
    assert len(ess) == 2
    assert len(nom) == out.trace_len - 2
    assert all(e.kind == "nominal" for e in nom)


def test_run_trial_retry_masks_visible() -> None:
    seed = M._trial_seed(BASE_SEED, 7, 10)
    out = M.run_trial("retry_masks_real_bug", seed, trial=10, inject=True)
    assert out.failed is True
    assert out.suite_visible_fail is False


def test_run_trial_non_retry_visible_equals_failed() -> None:
    seed = M._trial_seed(BASE_SEED, 0, 2)
    out = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    assert out.suite_visible_fail is True


def test_build_trace_length_range() -> None:
    spec = PATTERN_BY_KEY["timing_jitter_race"]
    lengths = {len(M.build_trace(spec, SplitMix64(100 + i))) for i in range(60)}
    assert min(lengths) >= spec.base_len
    assert max(lengths) <= spec.base_len + spec.spread
    assert len(lengths) > 1


def test_build_trace_essential_codes() -> None:
    spec = PATTERN_BY_KEY["three_event_min_repro"]
    trace = M.build_trace(spec, SplitMix64(5))
    codes = [e.code for e in trace if e.code.startswith("E")]
    assert codes == ["E01", "E02", "E03"]
    kinds = [e.kind for e in trace if e.code.startswith("E")]
    assert kinds == ["event_p", "event_q", "event_r"]


def test_stabilized_trace_reproduces() -> None:
    spec = PATTERN_BY_KEY["timing_jitter_race"]
    seed = M._trial_seed(BASE_SEED, 0, 2)
    out = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    minimal, _ = ddmin(list(out.trace),
                       lambda s: oracle_fails("timing_jitter_race", s))
    for env in range(20):
        fresh = M.build_stabilized_trace(
            spec, minimal, SplitMix64(M._stabilize_seed(seed, env))
        )
        assert oracle_fails("timing_jitter_race", fresh) is True


def test_normal_trace_families_pass() -> None:
    for fam in NORMAL_FAMILIES:
        res = M._run_normal_once(fam, 12345)
        assert res["failures"] == 0
        assert res["tests_executed"] == SUITE_SIZE


def test_normal_benign_jitter_has_two_benign_events() -> None:
    trace = M._normal_trace("normal_benign_jitter", SplitMix64(99))
    assert sum(1 for e in trace if e.kind == "benign_jitter") == 2


def test_normal_ordered_callback_order() -> None:
    trace = M._normal_trace("normal_ordered_callback", SplitMix64(99))
    kinds = [e.kind for e in trace]
    assert kinds.index("cb_a") < kinds.index("cb_b")


def test_normal_stable_has_no_essential() -> None:
    trace = M._normal_trace("normal_stable_suite", SplitMix64(99))
    assert all(e.kind == "nominal" for e in trace)


# ── 전체 실험 ───────────────────────────────────────────────────────────────
def test_run_normal_block(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["tests_executed"] == 14400
    assert n["tests_per_run"] == 24
    assert list(n["families"]) == list(NORMAL_FAMILIES)


def test_run_normal_families_detail(run: dict[str, Any]) -> None:
    for fam in NORMAL_FAMILIES:
        got = run["normal"]["families"][fam]
        assert got["trials"] == 200
        assert got["failures"] == 0
        assert got["tests_executed"] == 4800
        assert got["trace_len"]["min"] >= 40.0
        assert got["trace_len"]["max"] <= 47.0


def test_run_scenario_order(run: dict[str, Any]) -> None:
    assert run["scenario_order"] == [p.key for p in PATTERNS]
    assert list(G.SCENARIO_CONTRACT) == [p.key for p in PATTERNS]


def test_run_totals_relations(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 12
    assert t["target_trials"] == 2400
    assert t["ddmin_runs"] == t["reproduced"]
    assert t["one_minimal_ok"] == t["reproduced"]
    assert t["signature_ok"] == t["reproduced"]
    assert t["diagnosis_ok"] == t["reproduced"]
    assert t["stabilized_checks"] == t["reproduced"] * 200
    assert t["stabilized_fails"] == t["stabilized_checks"]
    assert t["seed_replay_identical"] == t["seed_replay_total"] == 2600
    assert t["limitation_reproduced"] == 0
    assert t["control_false_alarms"] == 0
    assert t["normal_false_alarms"] == 0


def test_run_totals_reproduced_count(run: dict[str, Any]) -> None:
    assert run["totals"]["reproduced"] == 261
    assert run["totals"]["repro_rate_pct"] == 10.875
    assert run["totals"]["suite_visible_fail"] == 224


def test_run_totals_reduction(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["reduction_pct_mean"] == 95.845
    assert t["orig_len_mean"] == 45.364
    assert t["min_len_mean"] == 1.889
    assert t["total_ddmin_calls"] == 14287
    assert t["calls_mean"] == 54.739


def test_run_each_target_scenario_reproduced(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        scn = run["scenarios"][key]
        assert scn["trials"] == 200
        assert scn["reproduced"] > 0
        assert scn["ddmin_runs"] == scn["reproduced"]
        assert scn["one_minimal_ok"] == scn["reproduced"]
        assert scn["diagnosis_ok"] == scn["reproduced"]
        assert scn["seed_replay_identical"] == 200
        assert scn["control_false_alarms"] == 0
        assert scn["stabilized_fails"] == scn["stabilized_checks"]


def test_run_scenario_contract_values(run: dict[str, Any]) -> None:
    for key, exp in G.SCENARIO_CONTRACT.items():
        scn = run["scenarios"][key]
        assert scn["reproduced"] == exp["reproduced"]
        assert scn["repro_rate_pct"] == exp["repro_rate_pct"]
        assert scn["wilson95_lower_pct"] == exp["wilson95_lower_pct"]
        assert scn["wilson95_upper_pct"] == exp["wilson95_upper_pct"]
        assert scn["first_failure_trial"] == exp["first_failure_trial"]
        assert scn["min_len"] == exp["min_len"]
        assert scn["reduction_pct"] == exp["reduction_pct"]
        assert scn["calls"] == exp["calls"]


def test_run_min_len_by_pattern_kind(run: dict[str, Any]) -> None:
    one_event = (
        "seed_dependent_rare_fault",
        "timeout_threshold_border",
    )
    two_event = (
        "timing_jitter_race",
        "order_dependent_state_leak",
        "async_callback_reorder",
        "uninitialized_buffer_flake",
        "shared_temp_resource_contention",
        "clock_boundary_rounding",
        "retry_masks_real_bug",
        "intermittent_bus_drop",
        "two_event_interaction_bug",
    )
    for key in one_event:
        assert run["scenarios"][key]["min_len"] == {"median": 1.0, "min": 1.0,
                                                   "max": 1.0}
    for key in two_event:
        assert run["scenarios"][key]["min_len"] == {"median": 2.0, "min": 2.0,
                                                   "max": 2.0}
    assert run["scenarios"]["three_event_min_repro"]["min_len"] == {
        "median": 3.0, "min": 3.0, "max": 3.0,
    }


def test_run_retry_scenario_masked(run: dict[str, Any]) -> None:
    scn = run["scenarios"]["retry_masks_real_bug"]
    assert scn["reproduced"] == 37
    assert scn["suite_visible_fail"] == 0
    assert scn["orig_len"]["min"] >= 45.0
    assert scn["orig_len"]["max"] <= 52.0


def test_run_limitation_unseen(run: dict[str, Any]) -> None:
    lim = run["scenarios"][LIMITATION_KEY]
    assert lim["reproduced"] == 0
    assert lim["ddmin_runs"] == 0
    assert lim["orig_len"] is None
    assert lim["min_len"] is None
    assert lim["reduction_pct"] is None
    assert lim["diagnosed"] == {}
    assert lim["control_false_alarms"] == 0


def test_run_wilson_brackets_rate(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        scn = run["scenarios"][key]
        assert scn["wilson95_lower_pct"] < scn["repro_rate_pct"]
        assert scn["repro_rate_pct"] < scn["wilson95_upper_pct"]


def test_run_reduction_between_bounds(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        scn = run["scenarios"][key]
        assert 90.0 < scn["reduction_pct"]["median"] < 99.0
        assert scn["orig_len"]["min"] >= 38.0
        assert scn["orig_len"]["max"] <= 53.0


def test_run_each_trial_runs_count(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        scn = run["scenarios"][key]
        assert scn["stabilized_checks"] == scn["reproduced"] * 200
        assert scn["calls"]["max"] >= scn["calls"]["min"]


def test_run_diagnosed_matches_self(run: dict[str, Any]) -> None:
    for key in TARGET_KEYS:
        assert run["scenarios"][key]["diagnosed"] == {
            key: run["scenarios"][key]["ddmin_runs"]
        }


def test_run_vectors_wilson(run: dict[str, Any]) -> None:
    w = run["vectors"]["wilson"]
    assert w["zero_n600_upper_pct"] == 0.6362
    assert w["zero_n200_upper_pct"] == 1.8846
    assert w["k30_n200_lower_pct"] == 10.7135
    assert w["k30_n200_upper_pct"] == 20.6057
    assert w["k8_n200_lower_pct"] == 2.0405
    assert w["k8_n200_upper_pct"] == 7.6933


def test_run_vectors_ddmin(run: dict[str, Any]) -> None:
    d = run["vectors"]["ddmin"]
    assert d["single"]["minimal_len"] == 1
    assert d["single"]["calls"] == 9
    assert d["pair"]["minimal_len"] == 2
    assert d["pair"]["calls"] == 74
    assert d["triple"]["minimal_len"] == 3
    assert d["triple"]["calls"] == 110
    assert d["pair"]["one_minimal"] is True


def test_run_vectors_trace(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["key"] == "timing_jitter_race"
    assert tr["len"] == 43
    assert tr["essential_codes"] == ["E01", "E02"]
    assert tr["essential_kinds"] == ["jitter_spike", "deadline_check"]
    assert tr["nominal_count"] == 41
    assert tr["first_event"]["code"] == "N01"


def test_run_vectors_seed(run: dict[str, Any]) -> None:
    s = run["vectors"]["seed"]
    assert s["base_seed"] == 20261234
    assert s["splitmix_first3"] == [
        17045974672623189491,
        6548209977744377522,
        2579461086850455227,
    ]
    assert s["trial_seed_stream0_trial0"] == 20261294824205
    assert s["stabilize_seed_sample"] == 634928195935334785


def test_run_config(run: dict[str, Any]) -> None:
    cfg = run["config"]
    assert cfg["base_seed"] == BASE_SEED
    assert cfg["fault_trials"] == 200
    assert cfg["normal_trials"] == 200
    assert cfg["stabilize_trials"] == 200
    assert cfg["suite_size"] == 24
    assert cfg["max_retries"] == 3
    assert cfg["pattern_count"] == 12
    assert cfg["limitation_count"] == 1
    assert cfg["suite_tests"] == list(SUITE_TESTS)


def test_run_config_thresholds(run: dict[str, Any]) -> None:
    assert run["config"]["thresholds"] == G.THRESHOLD_CONTRACT


def test_run_experiment_deterministic() -> None:
    a = M.run_experiment(normal_trials=2, fault_trials=2, stabilize_trials=2)
    b = M.run_experiment(normal_trials=2, fault_trials=2, stabilize_trials=2)
    a.pop("generated_at")
    b.pop("generated_at")
    a.pop("runtime_sec")
    b.pop("runtime_sec")
    assert a == b


def test_run_small_experiment_shape() -> None:
    small = M.run_experiment(normal_trials=3, fault_trials=3, stabilize_trials=2)
    assert small["normal"]["trials"] == 9
    assert small["totals"]["target_trials"] == 36
    assert len(small["scenarios"]) == 13


def test_sim_main_prints_without_json(capsys: pytest.CaptureFixture[str]) -> None:
    rc = M.main(["--normal-trials", "2", "--fault-trials", "2",
                 "--stabilize-trials", "2"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "normal:" in out
    assert "totals:" in out


# ── 게이트 ──────────────────────────────────────────────────────────────────
def test_gate_all_checks_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 731


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["model"] == {"passed": 164, "total": 164}
    assert groups["ddmin"] == {"passed": 35, "total": 35}
    assert groups["normal"] == {"passed": 30, "total": 30}
    assert groups["scenario"] == {"passed": 425, "total": 425}
    assert groups["contract"] == {"passed": 69, "total": 69}
    assert groups["replay"] == {"passed": 8, "total": 8}


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


def test_gate_each_group_has_expected_prefixes(
    gate_checks: list[dict[str, Any]],
) -> None:
    for c in gate_checks:
        assert c["id"].startswith(c["group"])


def test_gate_render_text_contains_verdict(
    run: dict[str, Any], gate_checks: list[dict[str, Any]],
) -> None:
    gate = {
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "checks": gate_checks,
        "summary": {
            "passed": 731,
            "total": 731,
            "failed": 0,
            "verdict": "PASS",
        },
    }
    text = G.render_text(gate)
    assert "게이트 — PASS (731/731)" in text
    assert "timing_jitter_race" in text


def test_gate_scenario_contract_covers_all_targets() -> None:
    assert list(G.SCENARIO_CONTRACT) == list(TARGET_KEYS) + [LIMITATION_KEY]


def test_gate_totals_contract_matches_run(
    run: dict[str, Any],
) -> None:
    assert G.TOTALS_CONTRACT == run["totals"]


def test_gate_compare_tree_reports_mismatch() -> None:
    checks: list[dict[str, Any]] = []
    G._cmp_tree(
        checks, "x", {"a": 1, "b": {"c": 2}}, {"a": 1, "b": {"c": 3}}, "x"
    )
    bad = [c for c in checks if not c["ok"]]
    assert len(bad) == 1
    assert bad[0]["id"] == "x.b.c"


def test_ddmin_sequence_protocol_accepts_lists() -> None:
    def test(sub: Sequence[int]) -> bool:
        return 1 in sub and 2 in sub

    minimal, calls = ddmin(list(range(10)), test)
    assert minimal == [1, 2]
    assert calls > 0
