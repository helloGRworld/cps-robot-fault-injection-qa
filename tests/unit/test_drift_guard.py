"""무선 FW QA #23 — 드리프트 인식 가드(시간 방향 기울기 스크린 · EB-X 경계 하한) 단위 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day23 import drift_guard as D
from experiments.wireless.day23 import gate as G23


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=600, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=120)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=120)
    thr = D.calibrate_drift_screen(cal, n_stable, D.SCREEN_Q)
    return eb20, ebx, thr


@pytest.fixture(scope="module")
def burst_table():
    return SP22.burst_null_table(rounds=300, seed=2718)


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day22_contract() -> None:
    assert D.LOOKS == OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D.THETA_OK == 2.0 and D.ALPHA_SIDE == 0.025
    assert D.N_MAX == 765 and D.M_FULL == 12
    assert (
        len(D.SCENARIO_ORDER) == 9
        and len(D.GOOD_SCENARIOS) == 4
        and len(D.BAD_SCENARIOS) == 5
    )
    assert len(D.METHODS) == 8 and D.EXTRA_METHODS == ("EB_X_BA_DSA", "EB_2S")
    assert "EB_X_DS" in D.METHODS
    assert set(D.ALL_METHODS) == set(D.METHODS) | set(D.EXTRA_METHODS)
    for m in D.ALL_METHODS:
        assert m in D.METHOD_KIND and m in D.METHOD_LABELS and m in D.METHOD_ERROR
    assert D.SCREEN_Q == 0.80 and D.SCREEN_MIN_LOOK == 2
    assert D.ACF_MIN_FAIL == 3 and D.ACF_MIN_METRICS == 4
    assert D.DRIFT_MARGIN == 0.001 and D.STICKY is True
    assert D._HI_KD15 == SP22._HI_KD15 and D._HI_FIXED == SP22._HI_FIXED
    assert tuple(D.RHO_FINE) == tuple(SP22.RHO_FINE)


# ── 2. 시간 방향 기울기 통계 ─────────────────────────────────────────────────
def test_metric_slope_z_zero_for_flat_counts() -> None:
    # 모든 구간이 기대대로(d_j·p) 균일하면 기울기 z 는 0 이다
    i = 5
    p = 0.02
    acc = np.zeros((4, D.M_FULL), dtype=np.int32)
    hist = []
    for d in D.INTERVALS:
        acc = acc + int(round(d * p))
        hist.append(acc.copy())
    z = D.metric_slope_z(hist, i)
    assert z.shape == (4, D.M_FULL)
    # 반올림 때문에 완전히 0 은 아니지만 매우 작다
    assert np.all(np.abs(z) < 1.0)


def test_metric_slope_z_positive_for_rising_rate_and_symmetric() -> None:
    i = 5
    # 앞 구간은 적게, 뒤 구간은 많이 실패 → 양의 기울기
    reps = 2
    ks = [0, 0, 0, 2, 4, 12]
    acc = np.zeros((reps, D.M_FULL), dtype=np.int32)
    hist = []
    for k in ks:
        acc = acc + k
        hist.append(acc.copy())
    z = D.metric_slope_z(hist, i)
    assert np.all(z > 0.5)
    # 앞은 많고 뒤는 적게 → 부호가 반대로 뒤집힌다(구간 길이가 달라 크기는 같지 않다)
    rev = list(reversed(ks))
    acc = np.zeros((reps, D.M_FULL), dtype=np.int32)
    hist2 = []
    for k in rev:
        acc = acc + k
        hist2.append(acc.copy())
    z2 = D.metric_slope_z(hist2, i)
    assert np.all(z2 < -0.5)


def test_slope_screen_stat_is_median_of_squared_z() -> None:
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(3))
    i = 4
    z = D.metric_slope_z(h, i)
    s = D.slope_screen_stat(h, i)
    assert s.shape == (200,)
    assert np.allclose(s, np.median(z**2, axis=1))


# ── 3. 자기상관 통계 ─────────────────────────────────────────────────────────
def test_metric_acf1_positive_for_persistent_and_negative_for_alternating() -> None:
    i = 5
    # 번갈아 튀는 구간 잔차 → 음의 자기상관, 몰려 있는 구간 → 양의 자기상관
    alt = [5, 0, 5, 0, 0, 0]
    acc = np.zeros((1, D.M_FULL), dtype=np.int32)
    hist = []
    for k in alt:
        acc = acc + k
        hist.append(acc.copy())
    a_alt = D.metric_acf1(hist, i)
    run = [4, 4, 0, 0, 0, 0]
    acc = np.zeros((1, D.M_FULL), dtype=np.int32)
    hist2 = []
    for k in run:
        acc = acc + k
        hist2.append(acc.copy())
    a_run = D.metric_acf1(hist2, i)
    assert np.all(a_alt < 0) and np.all(a_run > 0)


def test_acf_screen_stat_requires_enough_metrics_with_failures() -> None:
    # K가 모두 0 이면 K≥3 지표가 없어 NaN
    zeros = [np.zeros((5, D.M_FULL), dtype=np.int32)] * 8
    a = D.acf_screen_stat(zeros, 5)
    assert np.all(np.isnan(a))
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(4))
    a2 = D.acf_screen_stat(h, 5)
    assert a2.shape == (200,)
    assert np.isfinite(a2).mean() > 0.5


# ── 4. 스크린 문턱·의심 판정 ─────────────────────────────────────────────────
def test_calibrate_drift_screen_fields_and_ordering(fitted) -> None:
    _, _, thr = fitted
    assert set(thr) == set(range(D.SCREEN_MIN_LOOK, len(D.LOOKS)))
    for i in range(D.SCREEN_MIN_LOOK, len(D.LOOKS)):
        t = thr[i]
        assert np.isfinite(t["thr_slope"]) and t["thr_slope"] > 0
        assert t["slope_q50"] <= t["thr_slope"] + 1e-12
        assert t["n_stable"] == int(600 * 0.70)


def test_drift_screen_flags_off_before_min_look_and_rare_under_iid(fitted) -> None:
    _, _, thr = fitted
    h, _ = OG.simulate_scenario("G1", 400, np.random.default_rng(41))
    assert not D.drift_screen_flags(h, 1, thr, "slope").any()
    f = D.drift_screen_flags(h, 5, thr, "slope")
    assert f.shape == (400,) and f.dtype == bool
    # 문턱은 안정 캘리브레이션의 q90 — i.i.d. θ 스트림에서 의심률은 대략 10 % 안팎
    assert 0.0 <= f.mean() < 0.35


def test_drift_screen_flags_more_under_drift_than_iid(fitted) -> None:
    _, _, thr = fitted
    reps = 1500
    h1, _ = OG.simulate_drift(
        [(tuple(range(D.M_FULL)), D.THETA)],
        0.6,
        D.DRIFT_PHI,
        reps,
        np.random.default_rng(51),
    )
    f1 = D.drift_screen_flags(h1, 6, thr, "slope")
    h0, _ = OG.simulate_iid(
        [(tuple(range(D.M_FULL)), D.THETA)], reps, np.random.default_rng(52)
    )
    f0 = D.drift_screen_flags(h0, 6, thr, "slope")
    assert f1.mean() > f0.mean() + 0.05


def test_slope_acf_channel_is_superset_of_slope_channel(fitted) -> None:
    _, _, thr = fitted
    h, _ = OG.simulate_scenario("G3", 600, np.random.default_rng(61))
    fs = D.drift_screen_flags(h, 5, thr, "slope")
    fa = D.drift_screen_flags(h, 5, thr, "slope_acf")
    assert np.all(fa[fs]), "기울기 의심은 자기를 포함한 채널에서도 의심이어야 한다"
    assert fa.sum() >= fs.sum()


# ── 5. 규칙 평가 · 가드 ──────────────────────────────────────────────────────
def test_evaluate_drift_guarded_rule_keys_and_effect(fitted, burst_table) -> None:
    eb20, ebx, thr = fitted
    reps = 500
    h, _ = OG.simulate_scenario("G2", reps, np.random.default_rng(71))
    nm, bm = OG._masks("G2")
    ba = D.evaluate_method(h, "EB_X_BA", nm, bm, eb20, ebx, burst_table, thr)
    ds = D.evaluate_method(h, "EB_X_BA_DS", nm, bm, eb20, ebx, burst_table, thr)
    for key in (
        "p_block",
        "switch_stream_pct",
        "guard_stream_pct",
        "drift_guard_stream_pct",
        "mean_runs",
        "power_any",
    ):
        assert key in ds and key in ba
    # 드리프트 스트림에서는 가드가 실제로 켜진다
    assert ds["drift_guard_stream_pct"] > 5.0
    # 가드는 드리프트 α 를 줄이고 전환을 막는다
    assert ds["p_block"] <= ba["p_block"] + 1e-9
    assert ds["switch_stream_pct"] <= ba["switch_stream_pct"] + 1e-9
    assert ba["drift_guard_stream_pct"] == 0.0


def test_margin_zero_variant_never_more_conservative(fitted, burst_table) -> None:
    eb20, ebx, thr = fitted
    reps = 500
    h, _ = OG.simulate_scenario("G2", reps, np.random.default_rng(72))
    nm, bm = OG._masks("G2")
    ds = D.evaluate_method(h, "EB_X_BA_DS", nm, bm, eb20, ebx, burst_table, thr)
    ds0 = D.evaluate_method(h, "EB_X_BA_DS0", nm, bm, eb20, ebx, burst_table, thr)
    assert ds0["p_block"] >= ds["p_block"] - 1e-9


def test_eb_x_ds_has_no_adaptive_spending(fitted, burst_table) -> None:
    eb20, ebx, thr = fitted
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(81))
    nm, bm = OG._masks("B1")
    out = D.evaluate_method(h, "EB_X_DS", nm, bm, eb20, ebx, burst_table, thr)
    assert out["switch_stream_pct"] == 0.0
    assert out["drift_guard_stream_pct"] > 0.0
    assert out["power_any"] < 99.0


def test_eb_2s_extra_rule_delegates_to_day20(fitted, burst_table) -> None:
    eb20, ebx, thr = fitted
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(91))
    nm, bm = OG._masks("B1")
    out = D.evaluate_method(h, "EB_2S", nm, bm, eb20, ebx, burst_table, thr)
    ref = SG20.evaluate_method(h, "EB_2S", nm, bm, eb20, eb20, {})
    assert out["p_block"] == pytest.approx(ref["p_block"])
    assert out["mean_runs"] == pytest.approx(ref["mean_runs"])
    assert out["drift_guard_stream_pct"] == 0.0


# ── 6. 진단 · 게이트 ─────────────────────────────────────────────────────────
def test_pooled_reliability_formulas() -> None:
    grid = {}
    for s in D.SCENARIO_ORDER:
        good = D.SCENARIOS[s]["good"]
        grid[s] = {
            "methods": {
                "X": dict(
                    p_block=2.0 if good else 80.0,
                    power_any=None if good else 80.0,
                    wrong_reason=None if good else 4.0,
                    mean_runs=600.0,
                )
            }
        }
    rel = D.pooled_reliability(grid, "X")
    assert rel["false_alarm"] == pytest.approx(2.0)
    assert rel["detection"] == pytest.approx(80.0)
    assert rel["savings"] == pytest.approx(100.0 * (1.0 - 600.0 / 765.0))
    assert rel["ppv"] == pytest.approx(100.0 * 80.0 / 82.0)


def test_screen_and_guard_profiles_keys(fitted) -> None:
    eb20, ebx, thr = fitted
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(101))
    hists = {"G2": h}
    sp = D.screen_profile(hists, thr)["G2"]
    assert set(sp) == {"2", "3", "4", "5", "6"}
    for k in (
        "thr_slope",
        "slope_q50",
        "flag_slope_pct",
        "flag_acf_pct",
        "sticky_slope_pct",
    ):
        assert k in sp["5"]
    gp = D.guard_profile(hists, eb20, ebx, thr)["G2"]
    assert set(gp) == {"5", "6"}
    for k in (
        "hi_eb_med",
        "hi_x_hot_med",
        "hi_floor_med",
        "floor_bind_pct",
        "screen_flag_pct",
    ):
        assert k in gp["5"] and np.isfinite(gp["5"][k])


def test_gate_evaluations_flags_criteria_and_extras() -> None:
    rep = dict(reliability={}, grid={})
    for s in D.SCENARIO_ORDER:
        rep["grid"][s] = {"good": D.SCENARIOS[s]["good"], "methods": {}}
        for m in D.ALL_METHODS:
            rep["grid"][s]["methods"][m] = dict(
                p_block=1.0,
                power_any=50.0,
                miss_pct=50.0,
                wrong_reason=1.0,
                mean_runs=700.0,
            )
    for m in D.ALL_METHODS:
        rep["reliability"][m] = dict(savings=10.0)
    ev = G23.evaluate(rep)
    assert len(ev["rows"]) == len(D.METHODS) == 8
    assert len(ev["extra_rows"]) == len(D.EXTRA_METHODS) == 2
    assert ev["total_cells"] == 64
    row = ev["rows"]["EB_X_DS"]
    assert row["passed"] == 5
    assert set(row["red"]) == {"miss_acute", "miss_ramp", "savings"}
    assert G23.RECOMMENDED == ("EB_X_DS",)
    assert ev["rows"]["EB_X_BA_DS"]["passed"] == 5
    assert G23.CRIT_KEYS == [
        "alpha_edge",
        "alpha_norm",
        "miss_acute",
        "alpha_drift",
        "alpha_burst",
        "miss_ramp",
        "misattrib",
        "savings",
    ]
    met = G23.metrics_for(rep, "OBF")
    assert (
        met["alpha_edge"] == 1.0
        and met["miss_acute"] == 50.0
        and met["savings"] == 10.0
    )
    assert ev["green_cells"] == 8 * 5
    assert ev["green"] == [] and ev["extra_green"] == []
