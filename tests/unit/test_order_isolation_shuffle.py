"""차량 SW QA #17 — 테스트 순서 셔플링·격리(polluter/victim) 단위 테스트.

모델(스위트 · 셔플 · RNG 기준 난수 · 하네스 · 진단기 · 감독관), 시뮬레이션
(정상 3갈래 · 시나리오 14종 + 한계 1종 · 대조 오탐 · 벡터), 게이트(1208검사)를
확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.order_isolation_shuffle import (
    gate_isolation17 as G,
)
from experiments.vehicle_sw.order_isolation_shuffle import isolation_sim as M
from experiments.vehicle_sw.order_isolation_shuffle.isolation_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BASELINE_STATE,
    CANARY_PAIR_PROBES,
    CANARY_PREFIX,
    CANARY_PREFIX_PROBES,
    CANARY_VICTIM,
    CARRIER_OF,
    CARRIERS,
    CLEANER_TESTS,
    DOMAIN_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_SWITCHES,
    POLLUTER_OF,
    RESIDUE_REASON,
    RNG_TESTS,
    SIM_END_MS,
    SUITE,
    SUITE_SPECS,
    VICTIM_OF,
    CheckRecord,
    Harness,
    IsolationMonitor,
    SplitMix64,
    StateView,
    diagnose_pair,
    diagnose_prefix,
    fault_code_hex,
    reference_draw,
    reference_order,
    rng_seed_for,
    session_seed_for,
)

TARGET_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected
]
LIMIT_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation
]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 7초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── PRNG · 시드 · 셔플 ───────────────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(BASE_SEED)
    values = [rng.randrange(10) for _ in range(200)]
    assert all(0 <= v < 10 for v in values)
    assert set(values) == set(range(10))
    values2 = [rng.randrange(3, 7) for _ in range(200)]
    assert all(3 <= v < 7 for v in values2)


def test_rng_seed_for_deterministic_and_distinct() -> None:
    assert rng_seed_for(42, "I") == rng_seed_for(42, "I")
    assert rng_seed_for(42, "I") != rng_seed_for(42, "J")
    assert rng_seed_for(42, "I") != rng_seed_for(43, "I")


def test_reference_draw_matches_manual() -> None:
    seed = rng_seed_for(BASE_SEED, "I")
    rng = SplitMix64(seed)
    expected = (
        rng.next_u64() % 1_000_000,
        rng.next_u64() % 1_000_000,
    )
    assert reference_draw(BASE_SEED, "I") == expected


def test_reference_order_is_permutation() -> None:
    order = reference_order(BASE_SEED)
    assert sorted(order) == sorted(SUITE)
    assert len(order) == len(SUITE)


def test_reference_order_deterministic() -> None:
    assert reference_order(7) == reference_order(7)


def test_reference_order_vector() -> None:
    assert ",".join(reference_order(BASE_SEED)) == (
        "D,B,C,I,E,A,G,J,F,H"
    )
    assert ",".join(reference_order(BASE_SEED + 1)) == (
        "G,J,H,D,F,E,C,B,A,I"
    )


def test_reference_order_differs_by_seed() -> None:
    orders = {reference_order(s) for s in range(1, 30)}
    assert len(orders) > 20


def test_session_seed_for_deterministic() -> None:
    assert session_seed_for(5, 0) == session_seed_for(5, 0)
    assert session_seed_for(5, 0) != session_seed_for(5, 1)
    assert session_seed_for(5, 0) != session_seed_for(6, 0)


# ── 스위트 · 사유 표 ─────────────────────────────────────────────────────────


def test_suite_shape() -> None:
    assert SUITE == ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J")
    roles = [s.role for s in SUITE_SPECS]
    assert roles.count("polluter") == 4
    assert roles.count("victim") == 4
    assert roles.count("rng") == 2
    assert CARRIERS == ("singleton", "env", "tmp", "cache")
    assert RNG_TESTS == frozenset({"I", "J"})
    assert CLEANER_TESTS == frozenset({"A", "C", "E", "G"})


def test_polluter_victim_pairs() -> None:
    assert POLLUTER_OF == {"B": "A", "D": "C", "F": "E", "H": "G"}
    assert VICTIM_OF == {"A": "B", "C": "D", "E": "F", "G": "H"}
    assert CARRIER_OF == {
        "A": "singleton",
        "B": "singleton",
        "C": "env",
        "D": "env",
        "E": "tmp",
        "F": "tmp",
        "G": "cache",
        "H": "cache",
    }


def test_fault_codes_table() -> None:
    assert len(FAULT_CODES) == 14
    assert fault_code_hex("singleton_residue") == "E711"
    assert fault_code_hex("cache_residue") == "E714"
    assert fault_code_hex("rng_seed_mismatch") == "E721"
    assert fault_code_hex("order_dependent_verdict") == "E731"
    assert fault_code_hex("pair_polluter_wrong") == "E741"
    assert fault_code_hex("prefix_backtrace_failed") == "E744"
    assert fault_code_hex("teardown_missing") == "E751"
    assert fault_code_hex("retry_masked_failure") == "E761"
    assert fault_code_hex("shuffle_permutation_incomplete") == "E772"
    assert set(FAULT_LABELS) == set(FAULT_CODES)


def test_fault_domains_cover_all_domains() -> None:
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(DOMAIN_ORDER) == 7
    for reason in FAULT_CODES:
        assert reason in FAULT_DOMAINS


def test_residue_reason_map() -> None:
    assert RESIDUE_REASON == {
        "singleton": "singleton_residue",
        "env": "env_residue",
        "tmp": "tmpdir_residue",
        "cache": "cache_residue",
    }


def test_fault_switches_used_by_scenarios() -> None:
    assert len(FAULT_SWITCHES) == 15
    used = {sw for spec in M.SCENARIOS for sw in spec.switches}
    assert used <= set(FAULT_SWITCHES)
    assert used == set(FAULT_SWITCHES)


# ── 상태 스냅샷 · 하네스 ─────────────────────────────────────────────────────


def test_state_view_baseline_clean() -> None:
    assert BASELINE_STATE.is_clean() is True
    assert BASELINE_STATE.polluted_carriers() == ()
    assert BASELINE_STATE.canonical() == (
        "mode=comfort;qa=-;tmp=-;cache=-;timers=-"
    )


def test_state_view_polluted_carriers() -> None:
    view = StateView("sport", "hil", ("export.bin",), (("speed", 42),),
                     ("refresh",))
    assert view.polluted_carriers() == (
        "singleton", "env", "tmp", "cache"
    )
    assert view.is_clean() is False
    assert view.canonical() == (
        "mode=sport;qa=hil;tmp=export.bin;cache=speed=42;timers=refresh"
    )


def test_state_view_single_carrier() -> None:
    view = StateView("sport", None, (), (), ())
    assert view.polluted_carriers() == ("singleton",)
    assert view.is_clean() is False


def test_harness_fresh_state_clean() -> None:
    h = Harness()
    assert h.state_view().is_clean() is True
    assert h.body_runs == 0


def test_harness_polluter_writes_carrier() -> None:
    h = Harness()
    verdict, draws, body_ms = h.run_body("A", 1)
    assert verdict == "PASS"
    assert draws is None
    assert body_ms == 10
    assert h.singleton["cfg.mode"] == "sport"
    assert h.state_view().polluted_carriers() == ("singleton",)
    h.run_body("C", 1)
    h.run_body("E", 1)
    h.run_body("G", 1)
    assert h.state_view().polluted_carriers() == (
        "singleton", "env", "tmp", "cache"
    )


def test_harness_victim_clean_pass() -> None:
    h = Harness()
    for key in ("B", "D", "F", "H"):
        verdict, draws, _ = h.run_body(key, 1)
        assert verdict == "PASS"
        assert draws is None


@pytest.mark.parametrize(
    ("polluter", "victim"),
    [("A", "B"), ("C", "D"), ("E", "F"), ("G", "H")],
)
def test_harness_victim_fails_after_polluter(
    polluter: str, victim: str
) -> None:
    h = Harness()
    h.run_body(polluter, 1)
    verdict, _, _ = h.run_body(victim, 1)
    assert verdict == "FAIL"


@pytest.mark.parametrize(
    ("polluter", "victim"),
    [("A", "B"), ("C", "D"), ("E", "F"), ("G", "H")],
)
def test_harness_teardown_restores_baseline(
    polluter: str, victim: str
) -> None:
    h = Harness()
    h.run_body(polluter, 1)
    assert h.run_teardown(polluter) == "clean"
    assert h.state_view().is_clean() is True
    verdict, _, _ = h.run_body(victim, 1)
    assert verdict == "PASS"


@pytest.mark.parametrize(
    ("polluter", "switch", "carrier"),
    [
        ("A", "singleton_clean_skip", "singleton"),
        ("C", "env_clean_skip", "env"),
        ("E", "tmp_clean_skip", "tmp"),
        ("G", "cache_clean_skip", "cache"),
    ],
)
def test_harness_clean_skip_keeps_residue(
    polluter: str, switch: str, carrier: str
) -> None:
    h = Harness()
    h.run_body(polluter, 1)
    assert h.run_teardown(polluter, frozenset({switch})) == "clean"
    assert h.state_view().polluted_carriers() == (carrier,)


def test_harness_teardown_missing_A() -> None:
    h = Harness()
    h.run_body("A", 1)
    assert h.run_teardown("A", frozenset({"teardown_omit_A"})) == "missing"
    assert h.singleton["cfg.mode"] == "sport"
    assert h.run_teardown("B") == "not_applicable"


def test_harness_rng_reseed_matches_reference() -> None:
    h = Harness()
    for key in ("I", "J"):
        verdict, draws, _ = h.run_body(key, 99)
        assert verdict == "PASS"
        assert draws == reference_draw(99, key)


def test_harness_rng_leak_mismatch() -> None:
    h = Harness()
    verdict, draws, _ = h.run_body("I", 99)
    assert verdict == "PASS"
    verdict2, draws2, _ = h.run_body(
        "J", 99, frozenset({"rng_reseed_skip"})
    )
    assert draws2 != reference_draw(99, "J")
    assert verdict2 == "FAIL"
    assert draws2 != draws


def test_harness_latency_pollution_fast_path() -> None:
    h = Harness()
    _, _, first_ms = h.run_body("A", 1)
    assert first_ms == 10
    _, _, fast_ms = h.run_body(
        "B", 1, frozenset({"latency_pollution"})
    )
    assert fast_ms == 4
    h2 = Harness()
    _, _, normal_ms = h2.run_body("B", 1)
    assert normal_ms == 10


# ── 진단기 ───────────────────────────────────────────────────────────────────


def test_diagnose_pair() -> None:
    assert diagnose_pair(CANARY_PAIR_PROBES) == "A"
    probes = (("A", "B", "PASS"), ("C", "B", "FAIL"))
    assert diagnose_pair(probes) == "C"


def test_diagnose_pair_none() -> None:
    probes = (("A", "B", "PASS"), ("C", "B", "PASS"))
    assert diagnose_pair(probes) is None


def test_diagnose_prefix() -> None:
    assert diagnose_prefix(CANARY_PREFIX_PROBES, CANARY_VICTIM) == ("A",)
    assert tuple(CANARY_PREFIX) == ("A",)


def test_diagnose_prefix_empty() -> None:
    assert diagnose_prefix(((("A", "B"), "PASS"),), "B") == ()
    assert diagnose_prefix(CANARY_PREFIX_PROBES, "D") == ()


# ── 감독관 ───────────────────────────────────────────────────────────────────


def _clean_record(
    test: str = "B", verdict: str = "PASS", t: int = 100
) -> CheckRecord:
    return CheckRecord(
        t=t,
        test=test,
        verdict=verdict,
        draws=None,
        state=BASELINE_STATE,
        teardown="not_applicable",
    )


def test_monitor_observe_order_clean() -> None:
    mon = IsolationMonitor()
    order = reference_order(BASE_SEED)
    mon.observe_order(0, order, BASE_SEED)
    assert mon.fault_counts == {}
    assert mon.latched == {}
    assert mon.observed_orders == 1


def test_monitor_observe_order_mismatch() -> None:
    mon = IsolationMonitor()
    mon.observe_order(0, SUITE, BASE_SEED)
    assert mon.fault_times == {"shuffle_order_mismatch": 0}
    assert mon.active_domains() == ("SHUFFLE",)


def test_monitor_observe_order_incomplete() -> None:
    mon = IsolationMonitor()
    order = reference_order(BASE_SEED)
    bad = list(order[:-1]) + [order[0]]
    mon.observe_order(0, bad, BASE_SEED)
    assert mon.fault_times == {"shuffle_permutation_incomplete": 0}


def test_monitor_observe_check_clean() -> None:
    mon = IsolationMonitor()
    mon.observe_check(100, _clean_record(), BASE_SEED)
    assert mon.fault_counts == {}
    assert mon.observed_checks == 1


@pytest.mark.parametrize(
    ("view", "reason"),
    [
        (StateView("sport", None, (), (), ()), "singleton_residue"),
        (StateView("comfort", "hil", (), (), ()), "env_residue"),
        (
            StateView("comfort", None, ("export.bin",), (), ()),
            "tmpdir_residue",
        ),
        (
            StateView("comfort", None, (), (("speed", 42),), ()),
            "cache_residue",
        ),
    ],
)
def test_monitor_residue_reasons(
    view: StateView, reason: str
) -> None:
    mon = IsolationMonitor()
    rec = CheckRecord(
        t=100, test="B", verdict="PASS", draws=None, state=view,
        teardown="not_applicable",
    )
    mon.observe_check(100, rec, BASE_SEED)
    assert reason in mon.fault_times
    assert mon.active_domains() == ("STATE",)


def test_monitor_residue_cascade_suppresses_order() -> None:
    mon = IsolationMonitor()
    view = StateView("sport", None, (), (), ())
    rec = CheckRecord(
        t=100, test="B", verdict="FAIL", draws=None, state=view,
        teardown="not_applicable",
    )
    mon.observe_check(100, rec, BASE_SEED)
    assert "order_dependent_verdict" not in mon.fault_times
    assert mon.fault_times == {"singleton_residue": 100}


def test_monitor_teardown_missing_cascade() -> None:
    mon = IsolationMonitor()
    view = StateView("sport", None, (), (), ())
    rec = CheckRecord(
        t=50, test="A", verdict="PASS", draws=None, state=view,
        teardown="missing",
    )
    mon.observe_check(50, rec, BASE_SEED)
    assert mon.fault_times == {"teardown_missing": 50}
    assert "singleton" in mon.omitted_carriers
    # 다음 점검에서도 잔류·victim 실패가 cascade 로 묶인다.
    fail = CheckRecord(
        t=150, test="B", verdict="FAIL", draws=None, state=view,
        teardown="not_applicable",
    )
    mon.observe_check(150, fail, BASE_SEED)
    assert set(mon.fault_times) == {"teardown_missing"}


def test_monitor_omitted_carriers_cleared_on_clean() -> None:
    mon = IsolationMonitor()
    view = StateView("sport", None, (), (), ())
    rec = CheckRecord(
        t=50, test="A", verdict="PASS", draws=None, state=view,
        teardown="missing",
    )
    mon.observe_check(50, rec, BASE_SEED)
    assert mon.omitted_carriers == {"singleton"}
    mon.observe_check(1000, _clean_record(), BASE_SEED)
    assert mon.omitted_carriers == set()


def test_monitor_order_dependent_verdict() -> None:
    mon = IsolationMonitor()
    rec = CheckRecord(
        t=3034, test="B", verdict="FAIL", draws=None,
        state=BASELINE_STATE, teardown="not_applicable",
    )
    mon.observe_check(3034, rec, BASE_SEED)
    assert mon.fault_times == {"order_dependent_verdict": 3034}
    assert mon.active_domains() == ("ORDER",)


def test_monitor_rng_mismatch() -> None:
    mon = IsolationMonitor()
    wrong = (1, 2)
    rec = CheckRecord(
        t=70, test="I", verdict="FAIL", draws=wrong,
        state=BASELINE_STATE, teardown="not_applicable",
    )
    mon.observe_check(70, rec, BASE_SEED)
    assert mon.fault_times == {"rng_seed_mismatch": 70}
    assert "order_dependent_verdict" not in mon.fault_times


def test_monitor_rng_match_no_reason() -> None:
    mon = IsolationMonitor()
    good = reference_draw(BASE_SEED, "I")
    rec = CheckRecord(
        t=70, test="I", verdict="PASS", draws=good,
        state=BASELINE_STATE, teardown="not_applicable",
    )
    mon.observe_check(70, rec, BASE_SEED)
    assert mon.fault_counts == {}


def test_monitor_pair_decision_wrong_and_missing() -> None:
    mon = IsolationMonitor()
    mon.observe_pair_decision(7000, "E")
    assert mon.fault_times == {"pair_polluter_wrong": 7000}
    mon2 = IsolationMonitor()
    mon2.observe_pair_decision(7000, None)
    assert mon2.fault_times == {"pair_polluter_missing": 7000}
    mon3 = IsolationMonitor()
    mon3.observe_pair_decision(7000, "A")
    assert mon3.fault_counts == {}


def test_monitor_prefix_decision_reasons() -> None:
    mon = IsolationMonitor()
    mon.observe_prefix_decision(7500, ("A", "E"))
    assert mon.fault_times == {"prefix_not_minimal": 7500}
    mon2 = IsolationMonitor()
    mon2.observe_prefix_decision(7500, ())
    assert mon2.fault_times == {"prefix_backtrace_failed": 7500}
    mon3 = IsolationMonitor()
    mon3.observe_prefix_decision(7500, ("A",))
    assert mon3.fault_counts == {}


def test_monitor_trace_verify() -> None:
    mon = IsolationMonitor()
    mon.observe_trace_verify(7600, "A", ("A",))
    assert mon.fault_counts == {}
    mon2 = IsolationMonitor()
    mon2.observe_trace_verify(7600, None, ("A", "E"))
    assert set(mon2.fault_times) == {
        "pair_polluter_missing", "prefix_not_minimal"
    }


def test_monitor_retry_reasons() -> None:
    mon = IsolationMonitor()
    mon.observe_retry(7800, "FAIL", "PASS", "masked")
    assert mon.fault_times == {"retry_masked_failure": 7800}
    mon2 = IsolationMonitor()
    mon2.observe_retry(7800, "FAIL", "FAIL", "persistent")
    assert mon2.fault_counts == {}


def test_monitor_latch_clears_on_clean_check() -> None:
    mon = IsolationMonitor()
    mon.observe_order(0, SUITE, BASE_SEED)
    assert mon.latched != {}
    mon.observe_order(1000, reference_order(BASE_SEED), BASE_SEED)
    assert mon.latched == {}
    assert mon.latched_cleared_t == 1000


def test_monitor_latched_cleared_only_when_all_clear() -> None:
    mon = IsolationMonitor()
    mon.observe_order(0, SUITE, BASE_SEED)
    mon.observe_check(70, _clean_record(), BASE_SEED)
    assert mon.latched != {}
    assert mon.latched_cleared_t is None
    mon.observe_order(1000, reference_order(BASE_SEED), BASE_SEED)
    assert mon.latched == {}
    assert mon.latched_cleared_t == 1000


# ── 시나리오 카탈로그 ────────────────────────────────────────────────────────


def test_scenario_catalog_shape() -> None:
    assert len(M.SCENARIOS) == 15
    assert len(TARGET_KEYS) == 14
    assert LIMIT_KEYS == ["latency_pollution_no_outcome_change"]
    assert M.SCENARIO_ORDER == tuple(s.key for s in M.SCENARIOS)
    assert len(set(M.SCENARIO_ORDER)) == 15
    for spec in M.SCENARIOS:
        assert spec.expected_reasons or spec.limitation
        assert 0 <= spec.fault_start_ms < spec.fault_end_ms <= SIM_END_MS


def test_scenario_expected_domains_consistent() -> None:
    for spec in M.SCENARIOS:
        for reason in spec.expected_reasons:
            assert FAULT_DOMAINS[reason] in spec.expected_affected
        if spec.limitation:
            assert spec.expected_reasons == ()
            assert spec.expected_affected == ()


def test_scenario_single_domain_each() -> None:
    for spec in M.SCENARIOS:
        if spec.limitation:
            continue
        assert len(spec.expected_affected) == 1
        domains = {FAULT_DOMAINS[r] for r in spec.expected_reasons}
        assert domains == set(spec.expected_affected)


def test_scenario_windows_match_phases() -> None:
    by_key = M.SCENARIO_BY_KEY
    assert by_key["singleton_state_residue"].fault_end_ms == 1000
    assert by_key["polluter_victim_sequential"].fault_start_ms == 3000
    assert by_key["polluter_victim_sequential"].fault_end_ms == 6600
    assert by_key["pair_backtrace_wrong_polluter"].fault_end_ms == 7100
    assert by_key["prefix_backtrace_failed"].fault_end_ms == 7600
    assert by_key["retry_masks_order_dependent"].fault_start_ms == 7700
    assert by_key["shuffle_seed_not_applied"].fault_end_ms == 1000
    assert by_key["latency_pollution_no_outcome_change"].fault_end_ms == (
        SIM_END_MS
    )


def test_thresholds_constants() -> None:
    thr = M._thresholds()
    assert thr["tick_ms"] == 10
    assert thr["test_slot_ms"] == 100
    assert thr["session_ms"] == 1000
    assert thr["session_count"] == 3
    assert thr["pair_start_ms"] == 3000
    assert thr["pair_slot_ms"] == 40
    assert thr["pair_count"] == 90
    assert thr["diag_start_ms"] == 6600
    assert thr["retry_check_ms"] == 7800
    assert thr["solo_start_ms"] == 8000
    assert thr["sim_end_ms"] == SIM_END_MS
    assert thr["anomaly_latch_ms"] == ANOMALY_LATCH_MS
    assert thr["suite_size"] == 10
    assert thr["polluter_count"] == 4
    assert thr["victim_count"] == 4
    assert thr["rng_test_count"] == 2
    assert thr["carrier_count"] == 4
    assert thr["domain_count"] == 7
    assert thr["scenario_count"] == 15


def test_normal_families_phase_mapping() -> None:
    assert M.NORMAL_FAMILIES == (
        "normal_shuffle_sessions",
        "normal_pair_certificate",
        "normal_diagnoser_selftest",
    )
    assert M.NORMAL_PHASES["normal_shuffle_sessions"] == ("sessions",)
    assert M.NORMAL_PHASES["normal_pair_certificate"] == ("pairs",)
    assert M.NORMAL_PHASES["normal_diagnoser_selftest"] == (
        "canary", "retry", "solo"
    )


# ── Wilson ───────────────────────────────────────────────────────────────────


def test_wilson_helpers() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 3000) == (0.0, 0.1279)
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)
    assert M.wilson_upper_pct(0, 600) == 0.6362


def test_median_and_stats() -> None:
    assert M.median([1, 2, 3]) == 2.0
    assert M.median([1, 2, 3, 4]) == 2.5
    assert M.median([]) == 0.0
    assert M._stats([]) is None
    assert M._stats([3, 1, 2]) == {"median": 2.0, "min": 1.0, "max": 3.0}


# ── 전체 실험 ────────────────────────────────────────────────────────────────


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["title"] == M.TITLE
    assert run["experiment"] == "vehicle_sw/order_isolation_shuffle"
    assert run["base_seed"] == BASE_SEED == 20261240
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert isinstance(run["runtime_sec"], float)
    assert run["platform"]["python"] == "3.12.16" or run[
        "platform"
    ]["python"].startswith("3.12")


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["target_scenarios"] == 14
    assert tot["limitation_scenarios"] == 1
    assert tot["target_trials"] == 2800
    assert tot["detected"] == 2800
    assert tot["isolated"] == 3000
    assert tot["recovered"] == 3000
    assert tot["limitation_trials"] == 200
    assert tot["limitation_detected"] == 0
    assert tot["control_trials"] == 3000
    assert tot["control_false_alarms"] == 0
    assert tot["normal_trials"] == 600
    assert tot["normal_false_alarms"] == 0
    assert tot["runs"] == 660000
    assert tot["pair_failures"] == 800
    assert tot["teardown_missing"] == 200
    assert tot["fault_events"] == 7240
    assert tot["detection_rate_pct"] == 100.0
    assert tot["wilson95_lower_pct"] == 99.863
    assert tot["limitation_wilson95_upper_pct"] == 1.8845
    assert tot["control_wilson95_upper_pct"] == 0.1279
    assert tot["normal_wilson95_upper_pct"] == 0.6362


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["runs_total"] == 44000
    assert n["session_runs_total"] == 6000
    assert n["pair_runs_total"] == 36000
    assert n["solo_runs_total"] == 2000
    assert n["order_checks_total"] == 600
    assert n["pairs_total"] == 18000
    assert n["canary_steps_total"] == 1600
    assert n["retries_total"] == 200
    assert n["teardown_clean_total"] == 17600
    assert n["failed_verdicts_total"] == 0
    assert n["pair_failures_total"] == 0
    assert n["fast_runs_total"] == 0
    assert n["event_count_total"] == 0


def test_run_experiment_normal_families(run: dict[str, Any]) -> None:
    fam = run["normal"]["families"]
    assert fam["normal_shuffle_sessions"]["runs_total"] == 6000
    assert fam["normal_shuffle_sessions"]["order_checks_total"] == 600
    assert fam["normal_shuffle_sessions"]["teardown_clean_total"] == 2400
    assert fam["normal_pair_certificate"]["runs_total"] == 36000
    assert fam["normal_pair_certificate"]["pairs_total"] == 18000
    assert fam["normal_pair_certificate"]["teardown_clean_total"] == 14400
    assert fam["normal_diagnoser_selftest"]["runs_total"] == 2000
    assert fam["normal_diagnoser_selftest"]["canary_steps_total"] == 1600
    assert fam["normal_diagnoser_selftest"]["retries_total"] == 200
    for family in fam.values():
        assert family["trials"] == 200
        assert family["false_alarms"] == 0
        assert family["failed_verdicts_total"] == 0
        assert family["event_count_total"] == 0


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_run_experiment_scenario_detected(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    spec = M.SCENARIO_BY_KEY[key]
    assert s["trials"] == 200
    assert s["detected"] == 200
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["isolated"] == 200
    assert s["recovered"] == 200
    assert s["extra_reasons"] == []
    assert s["affected_domains"] == list(spec.expected_affected)
    assert s["control_false_alarms"] == 0
    assert s["control_trials"] == 200
    assert s["reason_hist"] == {
        reason: 200 for reason in spec.expected_reasons
    }
    assert s["blast_radius"] == {"median": 1.0, "min": 1.0, "max": 1.0}


def test_run_experiment_limitation(run: dict[str, Any]) -> None:
    s = run["scenarios"]["latency_pollution_no_outcome_change"]
    assert s["limitation"] is True
    assert s["detect_expected"] is False
    assert s["detected"] == 0
    assert s["trials"] == 200
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["reason_hist"] == {}
    assert s["fault_counts_total"] == {}
    assert s["affected_domains"] == []
    assert s["first_detection_latency_ms"] is None
    assert s["event_count"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["fast_runs"]["min"] > 0
    assert s["control_false_alarms"] == 0


def test_run_experiment_first_detection_ranges(run: dict[str, Any]) -> None:
    sc = run["scenarios"]
    state = sc["singleton_state_residue"]["first_detection_latency_ms"]
    assert state["min"] == 70.0
    assert state["max"] == 970.0
    assert sc["rng_seed_leak"]["first_detection_latency_ms"]["max"] == (
        870.0
    )
    assert sc["polluter_victim_sequential"][
        "first_detection_latency_ms"
    ] == {"median": 34.0, "min": 34.0, "max": 34.0}
    assert sc["pair_backtrace_wrong_polluter"][
        "first_detection_latency_ms"
    ] == {"median": 400.0, "min": 400.0, "max": 400.0}
    assert sc["prefix_backtrace_not_minimal"][
        "first_detection_latency_ms"
    ] == {"median": 900.0, "min": 900.0, "max": 900.0}
    assert sc["retry_masks_order_dependent"][
        "first_detection_latency_ms"
    ] == {"median": 100.0, "min": 100.0, "max": 100.0}
    assert sc["shuffle_seed_not_applied"][
        "first_detection_latency_ms"
    ] == {"median": 0.0, "min": 0.0, "max": 0.0}


def test_run_experiment_recovery_times(run: dict[str, Any]) -> None:
    sc = run["scenarios"]
    for key in (
        "singleton_state_residue",
        "tmpdir_leftover",
        "env_var_pollution",
        "timer_cache_not_reset",
    ):
        assert sc[key]["recovery_time_ms"] == {
            "median": 1270.0, "min": 1270.0, "max": 1270.0
        }
    assert sc["polluter_victim_sequential"]["recovery_time_ms"] == {
        "median": 5734.0, "min": 5734.0, "max": 5734.0
    }
    assert sc["pair_backtrace_wrong_polluter"][
        "recovery_time_ms"
    ] == {"median": 7500.0, "min": 7500.0, "max": 7500.0}
    assert sc["prefix_backtrace_failed"]["recovery_time_ms"] == {
        "median": 7800.0, "min": 7800.0, "max": 7800.0
    }
    assert sc["retry_masks_order_dependent"]["recovery_time_ms"] == {
        "median": 8100.0, "min": 8100.0, "max": 8100.0
    }
    assert sc["shuffle_seed_not_applied"]["recovery_time_ms"] == {
        "median": 1000.0, "min": 1000.0, "max": 1000.0
    }
    assert sc["rng_seed_leak"]["recovery_time_ms"]["min"] == 1070.0
    assert sc["rng_seed_leak"]["recovery_time_ms"]["max"] == 1870.0


def test_run_experiment_runs_constant(run: dict[str, Any]) -> None:
    for s in run["scenarios"].values():
        assert s["runs"] == {"median": 220.0, "min": 220.0, "max": 220.0}
        assert s["session_runs"]["median"] == 30.0
        assert s["pair_runs"]["median"] == 180.0
        assert s["solo_runs"]["median"] == 10.0
        assert s["order_checks"]["median"] == 3.0
        assert s["pairs"]["median"] == 90.0
        assert s["canary_steps"]["median"] == 8.0
        assert s["retries"]["median"] == 1.0


def test_run_experiment_vectors(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert len(vec["suite"]) == 10
    assert vec["state"]["baseline"] == (
        "mode=comfort;qa=-;tmp=-;cache=-;timers=-"
    )
    assert vec["state"]["after_all_polluted"] == [
        "singleton", "env", "tmp", "cache"
    ]
    assert len(vec["shuffle_vectors"]) == 3
    assert vec["shuffle_vectors"][0]["order"] == "D,B,C,I,E,A,G,J,F,H"
    assert len(vec["draw_vectors"]) == 3
    assert vec["draw_vectors"][0]["draw"] == [171811, 898945]
    assert vec["canary"]["pair_answer"] == "A"
    assert vec["canary"]["prefix_answer"] == ["A"]
    assert vec["canary"]["retry"] == ["FAIL", "FAIL", "persistent"]
    assert len(vec["reasons"]) == 14
    assert len(vec["reasons_by_domain"]) == 7
    assert vec["wilson"]["zero_n600"] == [0.0, 0.6362]
    assert vec["wilson"]["zero_n3000"] == [0.0, 0.1279]


def test_run_experiment_replay_equal(run: dict[str, Any]) -> None:
    rp = run["vectors"]["replay"]
    assert rp["equal"] is True
    assert rp["digest_a"] == rp["digest_b"]
    assert len(rp["digest_a"]) == 64
    assert rp["scenario"] == "singleton_state_residue"
    assert rp["scenario"] == M.SCENARIO_ORDER[0]


def test_run_experiment_trace(run: dict[str, Any]) -> None:
    tr = run["vectors"]["trace"]
    assert tr["scenario"] == "singleton_state_residue"
    assert tr["first_order"]["t"] == 0
    assert tr["first_order"]["detail"].startswith("session_0:")
    assert tr["first_fault"]["detail"] == "singleton_residue"
    assert tr["first_run"]["detail"] == "I:PASS"
    assert tr["first_diagnose"]["detail"] == "pair=A"
    assert tr["first_retry"]["detail"].endswith("persistent")
    assert tr["event_count"] == len(tr["events"]) == 64
    assert tr["kinds"] == [
        "diagnose", "fault", "order", "pairs", "retry", "run", "solo",
        "teardown",
    ]
    times = [ev["t"] for ev in tr["events"]]
    assert times == sorted(times)


def test_trial_digest_reproducible() -> None:
    spec = M.SCENARIO_BY_KEY["rng_seed_leak"]
    seed = M._trial_seed(BASE_SEED, 0, 3)
    a = M._simulate(spec, seed, inject=True)
    b = M._simulate(spec, seed, inject=True)
    assert M._digest_of(a) == M._digest_of(b)
    other = M._simulate(spec, seed + 1, inject=True)
    assert M._digest_of(other) != M._digest_of(a)


def test_simulate_control_clean() -> None:
    spec = M.SCENARIO_BY_KEY["teardown_cleaner_omitted"]
    control = M.run_control(spec, 12345, 0)
    assert control["false_alarm"] is False
    assert control["seen_reasons"] == []


def test_simulate_inject_detected() -> None:
    spec = M.SCENARIO_BY_KEY["teardown_cleaner_omitted"]
    result = M._simulate(spec, 12345, inject=True)
    assert result["detected"] is True
    assert result["seen_reasons"] == ["teardown_missing"]
    assert result["isolated"] is True


def test_simulate_limitation_no_reason() -> None:
    spec = M.SCENARIO_BY_KEY["latency_pollution_no_outcome_change"]
    result = M._simulate(spec, 12345, inject=True)
    assert result["detected"] is False
    assert result["seen_reasons"] == []
    assert result["fast_runs"] > 0
    assert result["failed_verdicts"] == 0


def test_normal_family_simulation_single() -> None:
    for family in M.NORMAL_FAMILIES:
        raw = M._simulate_normal(family, 777)
        assert raw["false_alarm"] is False
        assert raw["event_count"] == 0


def test_run_experiment_small_trials() -> None:
    small = M.run_experiment(trials=2, normal_trials=2)
    assert small["totals"]["target_trials"] == 28
    assert small["totals"]["limitation_trials"] == 2
    assert small["totals"]["normal_trials"] == 6
    assert small["totals"]["control_trials"] == 30
    assert small["base_seed"] == BASE_SEED


# ── 게이트 ───────────────────────────────────────────────────────────────────


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []


def test_gate_total_count(gate_checks: list[dict[str, Any]]) -> None:
    assert len(gate_checks) == 1208


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["model"] == {"total": 173, "passed": 173}
    assert groups["normal"] == {"total": 92, "passed": 92}
    assert groups["scenario"] == {"total": 706, "passed": 706}
    assert groups["contract"] == {"total": 182, "passed": 182}
    assert groups["replay"] == {"total": 55, "passed": 55}


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))


def test_gate_detects_tamper_detected(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["scenarios"]["env_var_pollution"]["detected"] = 199
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "scenario.env_var_pollution.detected" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_title(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["title"] = "차량 SW QA #17: 다른 제목"
    checks = G.evaluate(bad)
    assert any(c["id"] == "meta.title" and not c["ok"] for c in checks)


def test_gate_detects_tamper_digest(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["replay"]["digest_a"] = "0" * 64
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "replay.digest_a" and not c["ok"] for c in checks
    )


def test_gate_detects_tamper_vector(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["shuffle_vectors"][0]["order"] = "A,B,C,D,E,F,G,H,I,J"
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "model.shuffle.0.order" and not c["ok"] for c in checks
    )


def test_gate_detects_tamper_latency(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["scenarios"]["retry_masks_order_dependent"][
        "first_detection_latency_ms"
    ]["median"] = 101.0
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "scenario.retry_masks_order_dependent."
        "first_detection_latency_ms" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_totals(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["totals"]["detected"] = 2799
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "totals.detected" and not c["ok"] for c in checks
    )
    assert any(
        c["id"] == "totals.recompute.detected" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_normal(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["normal"]["false_alarms"] = 1
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "normal.total.false_alarms" and not c["ok"]
        for c in checks
    )


def test_gate_detects_tamper_trace(run: dict[str, Any]) -> None:
    import copy

    bad = copy.deepcopy(run)
    bad["vectors"]["trace"]["events"][0]["detail"] = "session_0:X"
    checks = G.evaluate(bad)
    assert any(
        c["id"] == "trace.first_order" and not c["ok"] for c in checks
    )


def test_gate_render_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "summary": {
            "passed": len(checks),
            "total": len(checks),
            "failed": 0,
            "verdict": "PASS",
        },
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks[:3],
    }
    text = G.render_text(gate)
    assert "PASS (1208/1208)" in text
    assert "차량 SW QA #17" in text
    assert "singleton_state_residue" in text
    assert "latency_pollution_no_outcome_change" in text


def test_gate_contract_constants(run: dict[str, Any]) -> None:
    assert G.META_CONTRACT["base_seed"] == BASE_SEED
    assert G.META_CONTRACT["title"] == run["title"]
    assert len(G.META_CONTRACT["scenario_meta"]) == 15
    assert len(G.SCENARIO_CONTRACT) == 15
    assert len(G.FAMILY_CONTRACT) == 3
    assert len(G.REASONS_CONTRACT) == 14
    assert len(G.SUITE_CONTRACT) == 10
    assert G.THRESHOLD_CONTRACT["sim_end_ms"] == SIM_END_MS
    assert G.THRESHOLD_CONTRACT["scenario_count"] == 15
    assert G.WILSON_CONTRACT["zero_n600"] == [0.0, 0.6362]


def test_gate_cli_from_json(
    tmp_path: Any, run: dict[str, Any]
) -> None:
    import json

    run_path = tmp_path / "run.json"
    run_path.write_text(
        json.dumps(run, ensure_ascii=False), encoding="utf-8"
    )
    gate_json = tmp_path / "gate.json"
    txt = tmp_path / "gate.txt"
    code = G.main(
        [
            "--from-json",
            str(run_path),
            "--gate-json",
            str(gate_json),
            "--txt",
            str(txt),
        ]
    )
    assert code == 0
    gate = json.loads(gate_json.read_text(encoding="utf-8"))
    assert gate["summary"]["verdict"] == "PASS"
    assert gate["summary"]["passed"] == 1208
    assert "1208/1208" in txt.read_text(encoding="utf-8")


def test_sim_main_writes_json(tmp_path: Any) -> None:
    import json

    out = tmp_path / "run-small.json"
    code = M.main(
        [
            "--json", str(out), "--trials", "2", "--normal-trials", "2"
        ]
    )
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["totals"]["target_trials"] == 28
    assert data["totals"]["normal_trials"] == 6
    assert data["base_seed"] == BASE_SEED
    assert data["vectors"]["replay"]["equal"] is True


def test_fault_labels_are_korean() -> None:
    for key, label in FAULT_LABELS.items():
        assert label
        assert key in FAULT_CODES
