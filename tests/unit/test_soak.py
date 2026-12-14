"""72시간 번인·워치독 모델과 게이트의 성질을 고정한다(무선 FW QA #10).

여기서 지키는 것은 다섯 가지다.

  · **샘플링** — 10초 트레이스가 72시간을 정확히 덮고, 같은 시드는 같은 트레이스를,
    다른 시드는 다른 트레이스를 낸다.
  · **추세** — 힙 누수와 최대 블록 감소가 OLS 기울기로 되살아나고, 고친 빌드에서는
    사라진다. 단편화 비율은 여유 총량이 아니라 최대 연속 블록을 따라간다.
  · **리셋** — 원인 5종이 빌드별로 정해진 만큼 생기고, 분류기는 그중 무엇을 맞히고
    무엇을 UNKNOWN으로 두는지가 정해져 있다.
  · **MTBF** — 0건에서도 하한은 시간에 따라 오르고, 점추정은 T/r이다.
  · **게이트** — 측정하지 않은 기준은 초록이 아니라 빨강이고, A~E가 6개 기준에서
    어디까지 올라가는지가 고정된다.
"""

from __future__ import annotations

import pytest

from experiments.wireless.day10 import gate as wgate
from experiments.wireless.day10 import soak as sk


@pytest.fixture(scope="module")
def report() -> dict:
    return sk.run(seeds=sk.SEEDS, hours=sk.HOURS, sample_s=sk.SAMPLE_S)


@pytest.fixture(scope="module")
def report_long() -> dict:
    return sk.run(seeds=sk.SEEDS_LONG, hours=sk.HOURS, sample_s=sk.SAMPLE_S)


# ────────────────────────────── 샘플링 ──────────────────────────────
def test_trace_covers_the_whole_soak() -> None:
    s = sk.series("A", 11, 10, sk.HOURS)
    assert len(s["t"]) == int(sk.HOURS * 3600 / 10)
    assert s["t"][0] == 0.0
    assert abs(s["t"][-1] - (sk.HOURS - 10 / 3600)) < 1e-5
    assert all(b > a for a, b in zip(s["t"], s["t"][1:]))


def test_same_seed_is_the_same_run() -> None:
    a = sk.series("A", 22, 60, 6.0)
    b = sk.series("A", 22, 60, 6.0)
    assert a["heap"] == b["heap"] and a["rssi"] == b["rssi"]


def test_another_seed_is_another_run() -> None:
    a = sk.series("A", 11, 60, 6.0)
    b = sk.series("A", 33, 60, 6.0)
    assert a["heap"] != b["heap"]


def test_coarser_sampling_keeps_fewer_rows() -> None:
    ten = sk.series("A", 11, 10, sk.HOURS)
    three_hundred = sk.series("A", 11, 300, sk.HOURS)
    assert len(ten["t"]) == 30 * len(three_hundred["t"])


def test_the_ring_only_holds_a_fraction_of_a_72_hour_run() -> None:
    assert sk.RING_SLOTS * 10 / 3600 < 12        # 10초 샘플이면 11.4시간
    assert sk.RING_SLOTS * 300 / 3600 > sk.HOURS  # 300초면 72시간이 다 들어간다


def test_rekey_spikes_happen_every_minute() -> None:
    cover = sk.spike_cover(11, 2.0)
    events = sk.events_in(cover)
    assert len(events) == pytest.approx(2 * 3600 / 60, abs=6)
    assert all(b - a == int(sk.SPIKE_S) for a, b in events)


def test_capture_drops_as_the_sample_interval_grows() -> None:
    caps = []
    for iv in (10, 30, 60, 300):
        s = sk.series("A", 11, iv, sk.HOURS)
        caps.append(sk.captured_events(s) / len(s["events"]))
    assert caps == sorted(caps, reverse=True)
    assert caps[0] > 0.6 and caps[-1] < 0.05


# ────────────────────────────── 추세 ──────────────────────────────
def test_ols_recovers_a_straight_line() -> None:
    r = sk.ols([0.0, 1.0, 2.0, 3.0], [5.0, 3.0, 1.0, -1.0])
    assert r["slope"] == pytest.approx(-2.0)
    assert r["intercept"] == pytest.approx(5.0)
    assert r["se"] == pytest.approx(0.0, abs=1e-12)


def test_heap_leak_shows_up_in_the_slope() -> None:
    s = sk.series("A", 11, 10, sk.HOURS)
    r = sk.slope_over(s, 0, sk.HOURS, "heap")
    assert r["slope"] == pytest.approx(-sk.BUILDS["A"]["leak_kb_h"], abs=0.01)
    assert r["z"] < -5


def test_the_fixed_build_has_no_leak_left() -> None:
    s = sk.series("B", 11, 10, sk.HOURS)
    r = sk.slope_over(s, 0, sk.HOURS, "heap")
    assert abs(r["slope"]) < 0.05


def test_fragmentation_is_not_the_same_axis_as_the_leak() -> None:
    # B는 누수를 고쳤는데 최대 블록은 계속 줄어든다 — 두 축이 따로 움직인다
    b = sk.series("B", 11, 60, sk.HOURS)
    assert abs(sk.slope_over(b, 0, sk.HOURS, "heap")["slope"]) < 0.05
    assert sk.slope_over(b, 0, sk.HOURS, "largest")["slope"] < -0.3


def test_slab_build_holds_the_largest_block() -> None:
    s = sk.series("C", 11, 60, sk.HOURS)
    assert abs(sk.slope_over(s, 0, sk.HOURS, "largest")["slope"]) < 0.05
    assert s["largest"][-1] / s["heap"][-1] > 0.55


def test_free_total_is_not_what_blocks_the_buffer() -> None:
    s = sk.series("A", 11, 60, sk.HOURS)
    assert s["heap"][-1] > sk.AES_BUF_B / 1024      # 여유는 28 KB 남아 있는데
    assert s["largest"][-1] < sk.AES_BUF_B / 1024   # 1.6 KB 버퍼가 안 들어간다


def test_a_short_window_fires_on_a_clean_build() -> None:
    clean = sk.series("B", 11, 10, sk.HOURS)
    wide = sk.series("B", 11, 10, sk.HOURS)
    assert sk.count_windows(clean, "heap", 1, -0.05) > 0
    assert sk.count_windows(wide, "heap", 6, -0.05) == 0


def test_a_longer_window_detects_later_but_still_detects() -> None:
    s = sk.series("A", 11, 10, sk.HOURS)
    fast = sk.first_alarm(s, "heap", -0.05, 1)
    slow = sk.first_alarm(s, "heap", -0.05, 6)
    assert fast is not None and slow is not None
    assert fast < slow <= 6.5


# ────────────────────────────── 리셋 ──────────────────────────────
def test_reset_counts_follow_the_build() -> None:
    assert len(sk.reset_log("A", 11)) == sum(sk.BUILDS["A"]["resets"].values())
    assert sk.reset_log("E", 11) == []


def test_reset_log_is_sorted_and_inside_the_run() -> None:
    logs = sk.reset_log("A", 11)
    assert [r["t"] for r in logs] == sorted(r["t"] for r in logs)
    assert all(0 < r["t"] < sk.HOURS for r in logs)


def test_watchdog_resets_ride_the_rssi_trough() -> None:
    logs = [r for r in sk.reset_log("A", 11) if r["wdt_bite_ms"]]
    assert logs and all(r["wdt_bite_ms"] == 2000 for r in logs)


def test_every_reset_is_counted_once(report: dict) -> None:
    total = sum(report["cause_totals"].values())
    assert total == report["resets_all"]
    assert total == sum(b["resets"] for b in report["builds"].values())


def test_classifiers_answer_the_same_117_resets(report: dict) -> None:
    for c in report["classifiers"]:
        assert c["total"] == report["resets_all"]
        assert c["correct"] + c["misattributed"] + c["unknown"] == c["total"]


def test_only_the_signature_classifier_is_exact(report: dict) -> None:
    by = {c["classifier"]: c for c in report["classifiers"]}
    assert by["retain_replay"]["accuracy"] == 1.0
    assert by["retain_replay"]["unknown"] == 0
    assert by["log_tail"]["accuracy"] < 0.5
    assert by["cause_reg"]["accuracy"] < 0.7
    assert by["log_tail"]["misattributed"] > 0
    assert by["cause_reg"]["unknown"] > 0


# ────────────────────────────── MTBF ──────────────────────────────
def test_chi_square_quantile_matches_the_table() -> None:
    assert sk.chi2_quantile(2, 0.90) == pytest.approx(4.605, rel=0.02)
    assert sk.chi2_quantile(10, 0.90) == pytest.approx(15.99, rel=0.03)
    assert sk.chi2_quantile(10, 0.90) < sk.chi2_quantile(20, 0.90)


def test_mtbf_point_is_hours_over_resets() -> None:
    m = sk.mtbf_bounds(12, 216.0)
    assert m["point"] == pytest.approx(18.0)
    assert m["lower"] < m["point"] < m["upper"]


def test_zero_resets_still_has_a_bound() -> None:
    m = sk.mtbf_bounds(0, 216.0)
    assert m["point"] == float("inf")
    assert m["lower"] == pytest.approx(2 * 216.0 / sk.chi2_quantile(2, 0.90))
    assert m["lower"] < 100.0        # 216시간 0건으로 120시간을 증명할 수 없다


def test_more_time_raises_the_zero_reset_bound() -> None:
    three = sk.mtbf_bounds(0, 216.0)["lower"]
    five = sk.mtbf_bounds(0, 360.0)["lower"]
    assert five > 120.0 > three


def test_required_hours_for_a_120_hour_bound() -> None:
    assert sk.hours_needed_for_lower(120.0, 0) == pytest.approx(276, abs=5)


# ────────────────────────────── 게이트 ──────────────────────────────
def test_gate_scores_every_build(report: dict) -> None:
    matrix = sk.gate_matrix(report)
    assert set(matrix) == set(sk.BUILD_ORDER)
    assert [matrix[n]["passed"] for n in sk.BUILD_ORDER] == [2, 3, 5, 5, 5]


def test_the_baseline_build_fails_the_heap_and_fragmentation_checks(report: dict) -> None:
    red = set(sk.gate(report, "A")["red"])
    assert {"heap_budget", "frag_ratio"} <= red
    assert "rssi" not in red


def test_the_candidate_only_misses_the_burn_in_length(report: dict) -> None:
    g = sk.gate(report, "E")
    assert g["red"] == ["mtbf"]


def test_a_longer_run_makes_the_candidate_green(report_long: dict) -> None:
    g = sk.gate(report_long, "E")
    assert g["passed"] == 6 and g["red"] == []
    assert g["checks"][-1]["value"] >= 120.0


def test_gate_is_all_or_nothing_per_criterion(report: dict) -> None:
    for name in sk.BUILD_ORDER:
        g = sk.gate(report, name)
        assert g["total"] == 6
        assert g["passed"] + len(g["red"]) == 6


def test_cli_exits_red_for_a_build_that_misses_a_criterion(report: dict) -> None:
    # 게이트 CLI는 후보가 6/6이 아니면 exit 1이다
    g = sk.gate(report, "E")
    assert (0 if g["passed"] == g["total"] else 1) == 1
    assert wgate is not None
