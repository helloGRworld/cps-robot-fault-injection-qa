"""윌슨 CI 릴리스 게이트와 게이트의 성질을 고정한다(무선 FW QA #14).

여기서 지키는 것은 다섯 가지다.

  · **윌슨 구간** — 0/5 의 상한은 43.4 %, 5/5 의 하한은 56.6 %, 0/73 의 상한은 5.0 %.
  · **표본 수** — 0실패로 θ 를 증명하는 최소 n = z²(1−θ)/θ: 2 % → 189, 0.5 % → 765,
    0.2 % → 1917. '결정적'(하한 95 %)의 최저 단가는 0/73 이다.
  · **세 값 판정** — 구간 전체가 θ 아래면 PROVEN, 위면 REFUTED, 걸치면 UNDECIDED.
  · **분류** — RED 는 하한 ≥ 95 % 일 때만, FLAKY 는 상한 < 95 %, 아니면 PENDING.
  · **게이트** — 같은 6개 기준으로 기존 5회 게이트는 30/36, 윌슨 게이트는 33/36.
    빨간 칸: 기존은 오탐(S1·S2)·미탐(S3)·RED 오인(S4), 윌슨은 경계 빌드(S2)뿐.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.wireless.day13 import hil_auto as D13
from experiments.wireless.day14 import gate as wgate
from experiments.wireless.day14 import wilson_gate as W

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def report() -> dict:
    return W.run()


@pytest.fixture(scope="module")
def per(report: dict) -> dict:
    return report["scenarios"]


# ────────────────────────────── 상수와 런 시간 ──────────────────────────────
def test_run_time_matches_the_day13_bench_loop() -> None:
    day13 = (D13.OFF_MS + D13.boot_mean_ms() + D13.PRECHECK_MS + D13.TEST_MS) / 1000.0
    assert W.RUN_S == pytest.approx(day13, abs=1e-3)
    assert W.RUN_S == pytest.approx(6.4447, abs=1e-3)


def test_thresholds_and_ladder_are_the_ones_the_article_names() -> None:
    assert W.THETA_OK == 2.0
    assert W.THETA_DET == 95.0
    assert W.Z95 == 1.96
    assert W.PR_RUNS == 5
    assert W.LADDER == (20, 73, 189, 765, 1917)


def test_each_ladder_rung_is_a_zero_failure_bound() -> None:
    bounds = {n: W.wilson(0, n)[1] for n in W.LADDER}
    assert bounds[20] == pytest.approx(16.1, abs=0.05)
    assert bounds[73] == pytest.approx(5.0, abs=0.05)
    assert bounds[189] == pytest.approx(2.0, abs=0.02)
    assert bounds[765] == pytest.approx(0.5, abs=0.01)
    assert bounds[1917] == pytest.approx(0.2, abs=0.01)


# ────────────────────────────── 윌슨 구간 ──────────────────────────────
def test_wilson_zero_of_five_is_an_upper_bound_not_zero() -> None:
    lo, hi = W.wilson(0, 5)
    assert lo == 0.0
    assert hi == pytest.approx(43.45, abs=0.05)


def test_wilson_all_fail_lower_bound_is_56_6_pct() -> None:
    lo, hi = W.wilson(5, 5)
    assert lo == pytest.approx(56.55, abs=0.05)
    assert hi == 100.0


def test_wilson_one_of_five_and_four_of_five() -> None:
    lo1, hi1 = W.wilson(1, 5)
    lo4, hi4 = W.wilson(4, 5)
    assert lo1 == pytest.approx(3.62, abs=0.05)
    assert hi1 == pytest.approx(62.45, abs=0.05)
    assert lo4 == pytest.approx(37.55, abs=0.05)
    assert hi4 == pytest.approx(96.38, abs=0.05)


def test_wilson_zero_failure_bounds_at_the_ladder() -> None:
    assert W.wilson(0, 20)[1] == pytest.approx(16.11, abs=0.05)
    assert W.wilson(0, 73)[1] == pytest.approx(5.00, abs=0.02)
    assert W.wilson(0, 189)[1] == pytest.approx(1.99, abs=0.02)
    assert W.wilson(0, 765)[1] == pytest.approx(0.50, abs=0.01)
    assert W.wilson(0, 1917)[1] == pytest.approx(0.20, abs=0.01)


def test_wilson_all_fail_at_73_reaches_a_95pct_lower_bound() -> None:
    lo, hi = W.wilson(73, 73)
    assert lo == pytest.approx(95.0, abs=0.02)
    assert W.wilson(72, 73)[0] == pytest.approx(92.64, abs=0.05)


def test_wilson_passes_stay_inside_zero_to_hundred_and_are_ordered() -> None:
    for n in (5, 20, 73, 189):
        prev_lo, prev_hi = -1.0, -1.0
        for k in range(n + 1):
            lo, hi = W.wilson(k, n)
            assert 0.0 <= lo <= hi <= 100.0
            assert lo >= prev_lo - 1e-9 and hi >= prev_hi - 1e-9
            prev_lo, prev_hi = lo, hi


def test_wilson_of_zero_trials_is_the_whole_range() -> None:
    assert W.wilson(0, 0) == (0.0, 100.0)


def test_wilson_vector_matches_the_scalar_formula() -> None:
    ks = [0, 1, 2, 8, 20]
    lo, hi = W.wilson_vec(ks, [20, 20, 20, 189, 73])
    for i, (k, n) in enumerate(zip(ks, [20, 20, 20, 189, 73])):
        a, b = W.wilson(k, n)
        assert float(lo[i]) == pytest.approx(a, abs=1e-9)
        assert float(hi[i]) == pytest.approx(b, abs=1e-9)


# ────────────────────────────── 표본 수 ──────────────────────────────
@pytest.mark.parametrize(
    "theta,n", [(0.2, 1917), (0.5, 765), (1.0, 381), (2.0, 189), (5.0, 73)]
)
def test_min_n_zero_hits_the_named_sample_size(theta: float, n: int) -> None:
    assert W.min_n_zero(theta) == n


def test_min_n_zero_is_the_smallest_n_and_the_previous_does_not_pass() -> None:
    for theta in (0.2, 0.5, 1.0, 2.0, 5.0, 10.0):
        n = W.min_n_zero(theta)
        assert W.wilson(0, n)[1] <= theta + 1e-9
        if n > 1:
            assert W.wilson(0, n - 1)[1] > theta


def test_a_tighter_confidence_needs_more_runs() -> None:
    assert W.min_n_zero(2.0, W.Z90) == 133
    assert W.min_n_zero(2.0, W.Z95) == 189
    assert W.min_n_zero(2.0, W.Z99) == 326


@pytest.mark.parametrize(
    "det,n", [(50.0, 4), (80.0, 16), (90.0, 35), (95.0, 73), (99.0, 381)]
)
def test_min_n_deterministic_hits_the_named_sample_size(det: float, n: int) -> None:
    assert W.min_n_deterministic(det) == n


def test_73_runs_is_the_cheapest_deterministic_proof_at_95() -> None:
    assert W.min_n_deterministic(95.0) == W.LADDER[1] == 73
    assert W.wilson(73, 73)[0] >= 95.0
    assert W.wilson(72, 72)[0] < 95.0


# ────────────────────────────── 세 값 판정 ──────────────────────────────
def test_release_verdict_three_values() -> None:
    assert W.release_verdict(0, 189) == W.PROVEN
    assert W.release_verdict(1, 189) == W.UNDECIDED
    assert W.release_verdict(7, 189) == W.UNDECIDED
    assert W.release_verdict(8, 189) == W.REFUTED


def test_release_verdict_at_five_runs() -> None:
    assert W.release_verdict(0, 5) == W.UNDECIDED  # 상한 43.4 % — 증명 아님
    assert W.release_verdict(1, 5) == W.REFUTED  # 하한 3.62 % > 2 %
    assert W.release_verdict(5, 5) == W.REFUTED


def test_release_verdict_at_twenty_runs() -> None:
    assert W.release_verdict(0, 20) == W.UNDECIDED
    assert W.release_verdict(1, 20) == W.UNDECIDED
    assert W.release_verdict(2, 20) == W.REFUTED


def test_release_verdict_of_no_runs_is_undecided() -> None:
    assert W.release_verdict(0, 0) == W.UNDECIDED


# ────────────────────────────── RED / FLAKY 분류 ──────────────────────────────
def test_failure_kind_red_needs_a_95pct_lower_bound() -> None:
    assert W.failure_kind(73, 73) == W.RED
    assert W.failure_kind(72, 73) == W.KIND_PENDING
    assert W.failure_kind(5, 5) == W.KIND_PENDING


def test_failure_kind_flaky_when_the_upper_bound_is_below_95() -> None:
    assert W.failure_kind(1, 5) == W.FLAKY
    assert W.failure_kind(2, 20) == W.FLAKY
    assert W.failure_kind(70, 73) == W.RED or W.failure_kind(70, 73) == W.KIND_PENDING
    assert W.failure_kind(50, 73) == W.FLAKY
    assert W.failure_kind(1, 73) == W.FLAKY


def test_failure_kind_of_deterministic_build_needs_73_runs() -> None:
    # all-fail at 20 and 72 is still pending; only 73 resolves RED
    for n in W.LADDER:
        kind = W.failure_kind(n, n)
        assert kind == (W.RED if n >= 73 else W.KIND_PENDING)


def test_legacy_verdict_count_rule() -> None:
    assert W.legacy_verdict(0, 5) == W.LEGACY_GREEN
    assert W.legacy_verdict(1, 5) == W.LEGACY_FLAKY
    assert W.legacy_verdict(4, 5) == W.LEGACY_FLAKY
    assert W.legacy_verdict(5, 5) == W.LEGACY_RED
    assert W.legacy_verdict(0, 0) == W.LEGACY_RED


# ────────────────────────────── 계단 ──────────────────────────────
def test_release_path_stops_at_189_when_zero_failures() -> None:
    path = W.release_path({20: 0, 73: 0, 189: 0, 765: 0, 1917: 0})
    assert path["verdict"] == W.PROVEN and path["station"] == 189 and path["decided"]


def test_release_path_stops_at_20_when_it_is_already_refuted() -> None:
    path = W.release_path({20: 2, 73: 5, 189: 10, 765: 20, 1917: 40})
    assert path["verdict"] == W.REFUTED and path["kind"] == W.FLAKY
    assert path["station"] == 20


def test_release_path_keeps_going_while_kind_is_pending() -> None:
    path = W.release_path({20: 20, 73: 73, 189: 189, 765: 765, 1917: 1917})
    assert (
        path["verdict"] == W.REFUTED and path["kind"] == W.RED and path["station"] == 73
    )


def test_release_path_returns_undecided_at_the_cap() -> None:
    path = W.release_path({20: 0, 73: 1, 189: 3, 765: 12, 1917: 39})
    assert path["verdict"] == W.UNDECIDED and path["station"] == 1917
    assert not path["decided"]


# ────────────────────────────── 시뮬레이션 ──────────────────────────────
def test_simulate_is_deterministic_and_seed_sensitive() -> None:
    a = W.simulate(0.10, seed=14, trials=400)
    b = W.simulate(0.10, seed=14, trials=400)
    c = W.simulate(0.10, seed=28, trials=400)
    assert a == b
    assert a != c


def test_simulate_outcomes_add_up_to_the_trials() -> None:
    r = W.simulate(0.10, seed=14, trials=1000)
    assert r["legacy_green"] + r["legacy_flaky"] + r["legacy_red"] == 1000
    assert r["pr_blocked"] + r["pr_provisional"] == 1000
    assert (
        r["proven"]
        + r["refuted_flaky"]
        + r["refuted_red"]
        + r["unproven"]
        + r["refuted_pending"]
    ) == 1000
    assert sum(r["station_counts"].values()) == 1000


def test_simulate_legacy_matches_the_binomial_for_70pct() -> None:
    r = W.simulate(0.70, seed=14, trials=6000)
    assert r["legacy_red"] / 6000 * 100.0 == pytest.approx(0.70**5 * 100.0, abs=1.5)


def test_simulate_legacy_misses_a_10pct_bug_about_59pct_of_the_time() -> None:
    r = W.simulate(0.10, seed=14, trials=6000)
    assert r["legacy_green"] / 6000 * 100.0 == pytest.approx(0.90**5 * 100.0, abs=1.2)


def test_simulate_wilson_never_calls_70pct_deterministic() -> None:
    r = W.simulate(0.70, seed=14, trials=1000)
    assert r["refuted_red"] == 0
    assert r["refuted_flaky"] > 950


def test_simulate_wilson_labels_a_100pct_regression_red_at_73() -> None:
    r = W.simulate(1.0, seed=14, trials=200)
    assert r["refuted_red"] == 200
    assert r["station_counts"][73] == 200


def test_simulate_wilson_proves_a_point_one_pct_build() -> None:
    r = W.simulate(0.001, seed=14, trials=1500)
    assert r["proven"] > 1480
    assert r["refuted_flaky"] + r["refuted_red"] <= 5
    assert r["runs_sum"] / 1500 < 600


# ────────────────────────────── 시나리오 ──────────────────────────────
def test_scenarios_cover_two_healthy_one_boundary_two_flaky_one_red() -> None:
    assert W.SCENARIO_ORDER == ["S0", "S1", "S2", "S3", "S4", "S5"]
    assert [W.SCENARIOS[s]["expected"] for s in W.SCENARIO_ORDER] == [
        "healthy",
        "healthy",
        "healthy",
        "flaky",
        "flaky",
        "red",
    ]
    assert [W.SCENARIOS[s]["p"] for s in W.SCENARIO_ORDER] == [
        0.001,
        0.005,
        0.010,
        0.10,
        0.70,
        1.0,
    ]


def test_truth_of_each_scenario() -> None:
    assert W.truth_of("S2") == dict(
        healthy=True, want=W.PROVEN, kind=None, expected="healthy"
    )
    assert W.truth_of("S3")["kind"] == W.FLAKY
    assert W.truth_of("S5")["kind"] == W.RED


def test_report_s0_is_proven_and_never_refuted(per: dict) -> None:
    m = per["S0"]
    assert m["wilson"]["proven"] > 99.0
    assert m["wilson"]["refuted_flaky"] < 0.1
    assert m["gate_wilson"]["passed"] == 6
    assert m["legacy"]["green"] > 98.5


def test_report_s1_wilson_saves_the_false_alarm(per: dict) -> None:
    m = per["S1"]
    assert m["legacy"]["flaky"] > 2.0  # 5회 오탐 2.5 %
    assert m["wilson"]["proven"] > 98.0
    assert m["wilson"]["refuted_flaky"] < 1.0
    assert m["gate_wilson"]["passed"] == 6
    assert m["gate_legacy"]["red"] == ["false_block"]


def test_report_s2_boundary_build_is_the_only_wilson_red(per: dict) -> None:
    m = per["S2"]
    assert m["wilson"]["proven"] > 92.0
    assert m["wilson"]["unproven"] > 2.0
    assert m["wilson"]["mean_min"] > 120.0
    assert set(m["gate_wilson"]["red"]) == {"decision", "false_block", "budget"}
    assert m["gate_wilson"]["passed"] == 3


def test_report_s3_ten_pct_bug_is_missed_by_legacy_and_blocked_by_wilson(
    per: dict,
) -> None:
    m = per["S3"]
    assert 55.0 < m["legacy"]["green"] < 61.0
    assert m["gate_legacy"]["red"] == ["decision", "false_pass"]
    assert m["wilson"]["refuted_flaky"] > 99.0
    assert m["gate_wilson"]["passed"] == 6


def test_report_s4_legacy_calls_a_flaky_bug_red_17pct(per: dict) -> None:
    m = per["S4"]
    assert 15.0 < m["legacy"]["red"] < 19.0
    assert set(m["gate_legacy"]["red"]) == {"kind", "no_false_red"}
    assert m["wilson"]["refuted_flaky"] > 99.0
    assert m["wilson"]["refuted_red"] == 0.0
    assert m["gate_wilson"]["passed"] == 6


def test_report_s5_deterministic_regression_needs_73_runs(per: dict) -> None:
    m = per["S5"]
    assert m["wilson"]["refuted_red"] == 100.0
    assert m["wilson"]["mean_runs"] == pytest.approx(73.0, abs=0.1)
    assert m["wilson"]["mean_min"] == pytest.approx(73 * W.RUN_S / 60.0, abs=0.05)
    assert m["gate_legacy"]["passed"] == 6 and m["gate_wilson"]["passed"] == 6


def test_wilson_outcomes_sum_to_100(per: dict) -> None:
    for m in per.values():
        w = m["wilson"]
        total = (
            w["proven"]
            + w["refuted_flaky"]
            + w["refuted_red"]
            + w["unproven"]
            + w["refuted_pending"]
        )
        assert total == pytest.approx(100.0, abs=1e-6)
        assert sum(w["stations"].values()) == pytest.approx(100.0, abs=1e-6)


def test_legacy_gate_score_beats_the_wilson_gate_by_the_numbers_in_the_article(
    per: dict,
) -> None:
    legacy = sum(per[s]["gate_legacy"]["passed"] for s in W.SCENARIO_ORDER)
    wilson = sum(per[s]["gate_wilson"]["passed"] for s in W.SCENARIO_ORDER)
    assert legacy == 30
    assert wilson == 33


# ────────────────────────────── 게이트 판정 함수 ──────────────────────────────
def test_gate_helpers_expose_the_six_checks() -> None:
    assert list(W.GATE_LABELS) == [
        "decision",
        "false_block",
        "false_pass",
        "kind",
        "no_false_red",
        "budget",
    ]
    assert W.GATE_LIMITS["decision"] == 95.0
    assert W.GATE_LIMITS["budget"] == 120.0


def test_gate_accepts_a_healthy_build_at_the_limits() -> None:
    m = dict(
        truth=dict(healthy=True, kind=None),
        legacy=dict(green=95.0, flaky=1.0, red=0.0),
        wilson=dict(
            proven=95.0,
            refuted_flaky=0.0,
            refuted_red=0.0,
            refuted_pending=0.0,
            unproven=5.0,
            mean_runs=100.0,
            mean_min=120.0,
        ),
    )
    g = W.evaluate(m, policy="wilson")
    assert g["passed"] == 6 and g["red"] == []


def test_gate_rejects_a_healthy_build_blocked_two_pct() -> None:
    m = dict(
        truth=dict(healthy=True, kind=None),
        legacy=dict(green=98.0, flaky=2.0, red=0.0),
        wilson=dict(
            proven=98.0,
            refuted_flaky=2.0,
            refuted_red=0.0,
            refuted_pending=0.0,
            unproven=0.0,
            mean_runs=100.0,
            mean_min=10.0,
        ),
    )
    assert W.evaluate(m, policy="legacy")["red"] == ["false_block"]
    assert W.evaluate(m, policy="wilson")["red"] == ["false_block"]


def test_gate_red_cells_for_a_flaky_build_called_red() -> None:
    m = dict(
        truth=dict(healthy=False, kind=W.FLAKY),
        legacy=dict(green=0.0, flaky=83.0, red=17.0),
        wilson=dict(
            proven=0.0,
            refuted_flaky=100.0,
            refuted_red=0.0,
            refuted_pending=0.0,
            unproven=0.0,
            mean_runs=22.0,
            mean_min=2.4,
        ),
    )
    assert set(W.evaluate(m, policy="legacy")["red"]) == {"kind", "no_false_red"}
    assert W.evaluate(m, policy="wilson")["passed"] == 6


def test_gate_red_claim_for_a_deterministic_build() -> None:
    m = dict(
        truth=dict(healthy=False, kind=W.RED),
        legacy=dict(green=0.0, flaky=0.0, red=100.0),
        wilson=dict(
            proven=0.0,
            refuted_flaky=0.0,
            refuted_red=100.0,
            refuted_pending=0.0,
            unproven=0.0,
            mean_runs=73.0,
            mean_min=7.8,
        ),
    )
    assert W.evaluate(m, policy="wilson")["passed"] == 6
    m["wilson"]["refuted_red"] = 50.0
    m["wilson"]["refuted_flaky"] = 50.0
    g = W.evaluate(m, policy="wilson")
    assert "no_false_red" in g["red"] and "kind" in g["red"]


# ────────────────────────────── 스윕 ──────────────────────────────
def test_p_sweep_legacy_green_falls_and_red_starts_only_high(report: dict) -> None:
    rows = report["sweeps"]["p"]
    assert rows[0]["p_pct"] == 0.05 and rows[-1]["p_pct"] == 100.0
    assert rows[0]["legacy_green"] == pytest.approx(100.0, abs=0.5)
    assert rows[-1]["legacy_red"] == pytest.approx(100.0, abs=0.01)
    assert [r["legacy_green"] for r in rows] == sorted(
        [r["legacy_green"] for r in rows], reverse=True
    )
    i10 = [r["p_pct"] for r in rows].index(10.0)
    assert rows[i10]["proven"] == 0.0 and rows[i10]["flaky"] > 99.0


def test_p_sweep_at_the_threshold_shows_the_multi_look_false_alarm(
    report: dict,
) -> None:
    rows = report["sweeps"]["p"]
    i2 = [r["p_pct"] for r in rows].index(2.0)
    r2 = rows[i2]
    assert r2["flaky"] + r2["red"] > 10.0  # 임계값에 딱 걸린 빌드
    assert r2["unproven"] + r2["proven"] > 70.0
    i1 = [r["p_pct"] for r in rows].index(1.0)
    assert rows[i1]["flaky"] + rows[i1]["red"] < 5.0


def test_n_sweep_rows_sum_to_100_and_proven_rises_with_n(report: dict) -> None:
    for ser in report["sweeps"]["n"]:
        for r in ser["rows"]:
            assert r["proven"] + r["flaky"] + r["red"] + r[
                "undecided"
            ] == pytest.approx(100.0, abs=0.05)
    one = [s for s in report["sweeps"]["n"] if s["p_pct"] == 1.0][0]["rows"]
    assert one[0]["proven"] < 1.0
    assert one[-1]["proven"] > 90.0
    bad = [s for s in report["sweeps"]["n"] if s["p_pct"] == 10.0][0]["rows"]
    assert bad[0]["flaky"] > 50.0 and bad[-1]["flaky"] > 99.0


def test_threshold_sweep_rows(report: dict) -> None:
    th = {r["theta_pct"]: r for r in report["sweeps"]["threshold"]}
    assert th[2.0]["n95"] == 189
    assert th[0.5]["n95"] == 765
    assert th[0.2]["n95"] == 1917
    assert th[2.0]["min95"] == pytest.approx(189 * W.RUN_S / 60.0, abs=0.1)
    assert th[2.0]["n90"] < th[2.0]["n95"] < th[2.0]["n99"]


def test_kind_sweep_legacy_red_is_p_pow_5(report: dict) -> None:
    rows = {r["p_pct"]: r for r in report["sweeps"]["kind"]["rows"]}
    assert rows[70.0]["legacy_red5"] == pytest.approx(16.81, abs=0.05)
    assert rows[100.0]["legacy_red5"] == pytest.approx(100.0)
    assert rows[70.0]["red_by_n"][73] < 0.01  # 0.7^73 ≈ 0
    assert rows[100.0]["red_by_n"][20] == 0.0  # 20런으로는 RED 증명 불가
    assert rows[100.0]["red_by_n"][73] == pytest.approx(100.0)
    det = {
        d["theta_det_pct"]: d["n"] for d in report["sweeps"]["kind"]["deterministic"]
    }
    assert det[95.0] == 73 and det[90.0] == 35


def test_report_records_the_environment_and_parameters(report: dict) -> None:
    assert report["trials"] == W.TRIALS
    assert report["seeds"] == list(W.SEEDS)
    assert report["theta_ok"] == 2.0 and report["theta_det"] == 95.0
    assert report["min_n_zero"]["2.0"] == 189
    assert report["min_n_det_95"] == 73
    assert report["env"]["python"]
    assert report["ladder_bounds"]["73"] == pytest.approx(5.0, abs=0.05)


# ────────────────────────────── CLI ──────────────────────────────
def test_gate_module_exposes_the_same_scenarios() -> None:
    assert wgate.SCENARIO_ORDER == W.SCENARIO_ORDER


def test_gate_cli_exit_codes_match_the_scenario() -> None:
    ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day14.gate",
            "--scn",
            "S0",
            "--policy",
            "wilson",
            "--seeds",
            "1",
            "--trials",
            "300",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day14.gate",
            "--scn",
            "S2",
            "--policy",
            "wilson",
            "--seeds",
            "1",
            "--trials",
            "300",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0 and "S0 wilson: 6/6" in ok.stdout
    assert bad.returncode == 1 and "RED" in bad.stdout


def test_wilson_gate_cli_writes_the_report(tmp_path: Path) -> None:
    out = tmp_path / "gate.json"
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day14.wilson_gate",
            "--seeds",
            "1",
            "--trials",
            "200",
            "--json",
            str(out),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0
    rep = json.loads(out.read_text())
    assert "scenarios" in rep and "S5" in rep["scenarios"]
    assert "sweeps" in rep
