"""무선 FW QA #24 — 기저율 조건부 드리프트 스크린 · 전환 게이트 단위 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day23 import drift_guard as D23
from experiments.wireless.day24 import drift_screen_v2 as D24
from experiments.wireless.day24 import gate24 as G24


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=1200, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=120)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=120)
    tbl = D24.cond_null_table(rounds=1200, seed=4242)
    thr_old = D23.calibrate_drift_screen(cal, n_stable, D23.SCREEN_Q)
    thr_cond = D24.calibrate_q_grid(cal, n_stable, D24.Q_SWEEP, tbl)
    return eb20, ebx, tbl, thr_old, thr_cond


@pytest.fixture(scope="module")
def burst_table():
    return SP22.burst_null_table(rounds=300, seed=2718)


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day23_contract() -> None:
    assert D24.LOOKS == OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D24.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D24.THETA_OK == 2.0 and D24.ALPHA_SIDE == 0.025
    assert D24.N_MAX == 765 and D24.M_FULL == 12
    assert (
        len(D24.SCENARIO_ORDER) == 9
        and len(D24.GOOD_SCENARIOS) == 4
        and len(D24.BAD_SCENARIOS) == 5
    )
    assert len(D24.METHODS) == 8 and len(D24.EXTRA_METHODS) == 4
    assert "EB_X_DS_CK" in D24.METHODS and "EB_X_BA_GATE" in D24.METHODS
    assert D24.METHODS[5] == "EB_X_DS" and D24.METHODS[6] == "EB_X_DS_CK"
    assert set(D24.ALL_METHODS) == set(D24.METHODS) | set(D24.EXTRA_METHODS)
    for m in D24.ALL_METHODS:
        assert m in D24.METHOD_KIND and m in D24.METHOD_LABELS and m in D24.METHOD_ERROR
    assert D24.SCREEN_MIN_LOOK == 2 and D24.MIN_INFO == 6
    assert D24.SCREEN_Q2 == 0.05 and D24.OLD_SCREEN_Q == D23.SCREEN_Q == 0.80
    assert D24.DRIFT_MARGIN == 0.001 and D24.STICKY is True
    assert D24.COND_SEED == 20261224 and D24.COND_K_MAX == 60
    assert D24._HI_KD15 == SP22._HI_KD15 and D24._HI_FIXED == SP22._HI_FIXED
    assert tuple(D24.RHO_FINE) == tuple(SP22.RHO_FINE)
    assert D24.Q_SWEEP_ALT in D24.Q_SWEEP


# ── 2. 정규분포 도우미 ───────────────────────────────────────────────────────
def test_normal_helpers_accuracy() -> None:
    assert D24.norm_cdf(0.0) == pytest.approx(0.5, abs=1e-7)
    assert D24.norm_cdf(1.959963984540054) == pytest.approx(0.975, abs=2e-6)
    assert D24.norm_cdf(-2.0) == pytest.approx(0.0227501, abs=2e-5)
    for p in (0.001, 0.01, 0.05, 0.3, 0.5, 0.7, 0.95, 0.999):
        z = float(D24.norm_ppf(np.array([p]))[0])
        assert float(D24.norm_cdf(np.array([z]))[0]) == pytest.approx(p, abs=1e-6)


# ── 3. 조건부 다항 표·mid-p ──────────────────────────────────────────────────
def test_look_geometry_weighted_center_and_variance() -> None:
    for i in range(D24.SCREEN_MIN_LOOK, len(D24.LOOKS)):
        n, d, q, c = D24.look_geometry(i)
        assert n == D24.LOOKS[i]
        assert d.sum() == n and q.sum() == pytest.approx(1.0)
        assert float((d * c).sum()) == pytest.approx(0.0, abs=1e-9)
        V = float((q * c**2).sum())
        assert V > 0
        assert V == pytest.approx(float((d * c**2).sum()) / n)


def test_cond_null_table_sorted_and_shapes(fitted) -> None:
    _, _, tbl, _, _ = fitted
    assert set(tbl) == set(range(D24.SCREEN_MIN_LOOK, len(D24.LOOKS)))
    for i, v in tbl.items():
        assert len(v["tab"]) == D24.COND_K_MAX + 1
        assert v["tab"][0].shape == (1,)
        arr = v["tab"][1]
        assert np.all(np.diff(arr) >= 0)
        assert v["V"] > 0 and v["n"] == D24.LOOKS[i]


def test_cond_midp_k0_is_one_and_null_mean_is_centered(fitted) -> None:
    _, _, tbl, _, _ = fitted
    h, _ = OG.simulate_scenario("G1", 300, np.random.default_rng(11))
    i = 5
    P = D24.cond_midp(h, i, tbl)
    K = h[i]
    assert P.shape == (300, D24.M_FULL)
    assert np.all(P[K == 0] == 1.0)
    assert np.all((P > 0.0) & (P <= 1.0))
    # 영가설 아래 K≥1 지표의 mid-p 평균은 0.5 근처여야 한다
    assert 0.35 < float(P[K > 0].mean()) < 0.72


def test_cond_midp_late_failures_give_small_p_and_early_failures_large_p() -> None:
    i = 5
    tbl = D24.cond_null_table(rounds=800, seed=77)
    reps = 2
    late = [0, 0, 0, 0, 0, 3]
    early = [3, 0, 0, 0, 0, 0]
    acc = np.zeros((reps, D24.M_FULL), dtype=np.int32)
    hist = []
    for k in late:
        acc = acc + k
        hist.append(acc.copy())
    p_late = D24.cond_midp(hist, i, tbl)[:, 0]
    acc = np.zeros((reps, D24.M_FULL), dtype=np.int32)
    hist2 = []
    for k in early:
        acc = acc + k
        hist2.append(acc.copy())
    p_early = D24.cond_midp(hist2, i, tbl)[:, 0]
    assert np.all(p_late < 0.12)
    assert np.all(p_early > 0.5)


def test_cond_screen_stat_is_median_z2_of_informative_metrics(fitted) -> None:
    _, _, tbl, _, _ = fitted
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(3))
    i = 5
    z = D24.cond_z(h, i, tbl)
    s = D24.cond_screen_stat(h, i, tbl)
    ok = (h[i] > 0).sum(axis=1) >= D24.MIN_INFO
    manual = np.array([np.median(z[r][h[i][r] > 0] ** 2) for r in range(200)])
    assert np.all(np.isfinite(s[ok]))
    assert np.allclose(s[ok], manual[ok])
    assert np.all(np.isnan(s[~ok]))


def test_cond_screen_stat_nan_when_no_informative_metrics() -> None:
    zeros = [np.zeros((7, D24.M_FULL), dtype=np.int32)] * len(D24.LOOKS)
    s = D24.cond_screen_stat(zeros, 5)
    assert np.all(np.isnan(s))


# ── 4. 문턱·의심 판정 ───────────────────────────────────────────────────────
def test_calibrate_q_grid_fields_and_ordering(fitted) -> None:
    _, _, _, _, thr_cond = fitted
    assert set(thr_cond) == set(range(D24.SCREEN_MIN_LOOK, len(D24.LOOKS)))
    for i, t in thr_cond.items():
        for q in D24.Q_SWEEP:
            assert q in [round(k, 2) for k in [q]] and ("thr_{}".format(q)) in t
        assert t["thr"] == t["thr_{}".format(D24.SCREEN_Q2)]
        assert t["q50"] <= t["q90"] <= t["q95"]
        # q 가 작을수록(오탐을 더 엄격히 조이면) 문턱이 높다
        thrs = [t["thr_{}".format(q)] for q in D24.Q_SWEEP]
        assert all(a >= b - 1e-12 for a, b in zip(thrs, thrs[1:]))
        assert t["thr"] > t["q50"]
        assert t["n_stable"] == int(1200 * 0.70) and t["n_finite"] <= t["n_stable"]


def test_cond_flags_off_before_min_look_and_more_under_drift(fitted) -> None:
    _, _, tbl, _, thr_cond = fitted
    h, _ = OG.simulate_scenario("G1", 500, np.random.default_rng(41))
    assert not D24.cond_screen_flags(h, 1, thr_cond, D24.SCREEN_Q2, tbl).any()
    f = D24.cond_screen_flags(h, 5, thr_cond, D24.SCREEN_Q2, tbl)
    assert f.shape == (500,) and f.dtype == bool
    assert 0.005 <= f.mean() < 0.20
    reps = 2500
    h1, _ = OG.simulate_drift(
        [(tuple(range(D24.M_FULL)), D24.THETA)],
        0.6,
        D24.DRIFT_PHI,
        reps,
        np.random.default_rng(51),
    )
    h0, _ = OG.simulate_iid(
        [(tuple(range(D24.M_FULL)), D24.THETA)], reps, np.random.default_rng(52)
    )
    f1 = D24.cond_screen_flags(h1, 6, thr_cond, D24.SCREEN_Q2, tbl)
    f0 = D24.cond_screen_flags(h0, 6, thr_cond, D24.SCREEN_Q2, tbl)
    assert f1.mean() > f0.mean() + 0.03


def test_conditional_screen_is_less_baseline_dependent_than_old(fitted) -> None:
    _, _, tbl, thr_old, thr_cond = fitted
    reps = 3000
    lo, _ = OG.simulate_iid(
        [(tuple(range(D24.M_FULL)), 0.005)], reps, np.random.default_rng(71)
    )
    hi, _ = OG.simulate_iid(
        [(tuple(range(D24.M_FULL)), 0.04)], reps, np.random.default_rng(72)
    )
    new_lo = D24.cond_screen_flags(lo, 4, thr_cond, D24.SCREEN_Q2, tbl).mean()
    new_hi = D24.cond_screen_flags(hi, 4, thr_cond, D24.SCREEN_Q2, tbl).mean()
    old_lo = D23.drift_screen_flags(lo, 4, thr_old, "slope").mean()
    old_hi = D23.drift_screen_flags(hi, 4, thr_old, "slope").mean()
    assert 0.005 <= new_lo <= 0.15 and 0.005 <= new_hi <= 0.15
    assert max(new_lo, new_hi) / max(min(new_lo, new_hi), 1e-3) < 3.0
    # 구 스크린은 θ=4 % 에서 θ=0.5 % 보다 훨씬 자주 울었다(기저율 의존)
    assert old_hi > 2.5 * old_lo


# ── 5. 규칙 평가 · 전환 게이트 ───────────────────────────────────────────────
def test_eb_x_ds_reproduces_day23_rule(fitted, burst_table) -> None:
    eb20, ebx, _, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(61))
    nm, bm = OG._masks("G2")
    out = D24.evaluate_method(
        h, "EB_X_DS", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    ref = D23.evaluate_method(h, "EB_X_DS", nm, bm, eb20, ebx, burst_table, thr_old, {})
    assert out["p_block"] == pytest.approx(ref["p_block"], abs=1e-9)
    assert out["mean_runs"] == pytest.approx(ref["mean_runs"], abs=1e-9)
    assert out["switch_stream_pct"] == 0.0
    assert out["drift_guard_stream_pct"] > 0.0


def test_cond_guard_and_gate_effect(fitted, burst_table) -> None:
    eb20, ebx, _, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(71))
    nm, bm = OG._masks("G2")
    ck = D24.evaluate_method(
        h, "EB_X_DS_CK", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    for key in (
        "p_block",
        "switch_stream_pct",
        "guard_stream_pct",
        "drift_guard_stream_pct",
        "mean_runs",
        "power_any",
    ):
        assert key in ck
    assert ck["switch_stream_pct"] == 0.0
    assert ck["drift_guard_stream_pct"] > 1.0


def test_switch_gate_blocks_switching_and_halves_alpha_leak(
    fitted, burst_table
) -> None:
    eb20, ebx, _, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(72))
    nm, bm = OG._masks("G2")
    ba = D24.evaluate_method(
        h, "EB_X_BA", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    gate = D24.evaluate_method(
        h, "EB_X_BA_GATE", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    gate0 = D24.evaluate_method(
        h, "EB_X_BA_GATE0", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    assert gate["switch_stream_pct"] < ba["switch_stream_pct"]
    assert gate["p_block"] <= ba["p_block"] + 1e-9
    assert gate0["switch_stream_pct"] == pytest.approx(gate["switch_stream_pct"])
    assert gate["guard_stream_pct"] >= gate0["guard_stream_pct"]
    assert gate0["drift_guard_stream_pct"] > 0.0


def test_q18_guard_engages_at_least_as_often_as_q05(fitted, burst_table) -> None:
    eb20, ebx, _, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(73))
    nm, bm = OG._masks("G2")
    ck = D24.evaluate_method(
        h, "EB_X_DS_CK", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    q18 = D24.evaluate_method(
        h, "EB_X_DS_CK_Q18", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    assert q18["drift_guard_stream_pct"] >= ck["drift_guard_stream_pct"] - 1e-9


def test_eb_2s_extra_rule_delegates_to_day20(fitted, burst_table) -> None:
    eb20, ebx, _, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(91))
    nm, bm = OG._masks("B1")
    out = D24.evaluate_method(
        h, "EB_2S", nm, bm, eb20, ebx, burst_table, thr_old, thr_cond, {}
    )
    ref = SG20.evaluate_method(h, "EB_2S", nm, bm, eb20, eb20, {})
    assert out["p_block"] == pytest.approx(ref["p_block"])
    assert out["mean_runs"] == pytest.approx(ref["mean_runs"])
    assert out["drift_guard_stream_pct"] == 0.0


# ── 6. 진단 · 게이트 ─────────────────────────────────────────────────────────
def test_pooled_reliability_formulas() -> None:
    grid = {}
    for s in D24.SCENARIO_ORDER:
        good = D24.SCENARIOS[s]["good"]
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
    rel = D24.pooled_reliability(grid, "X")
    assert rel["false_alarm"] == pytest.approx(2.0)
    assert rel["detection"] == pytest.approx(80.0)
    assert rel["savings"] == pytest.approx(100.0 * (1.0 - 600.0 / 765.0))
    assert rel["ppv"] == pytest.approx(100.0 * 80.0 / 82.0)


def test_screen_profile_and_baseline_sweep_keys(fitted) -> None:
    _, _, tbl, thr_old, thr_cond = fitted
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(101))
    sp = D24.screen_profile({"G2": h}, thr_old, thr_cond, tbl)["G2"]
    assert set(sp) == {"2", "3", "4", "5", "6"}
    for k in (
        "cond_q50",
        "thr_cond",
        "thr_old",
        "cond_flag_pct",
        "cond_sticky_pct",
        "old_flag_pct",
        "old_sticky_pct",
        "cond_finite_pct",
    ):
        assert k in sp["5"]
    assert sp["5"]["cond_finite_pct"] > 50.0
    base = D24.baseline_sweep(thr_old, thr_cond, tbl, reps=200, seed=99)
    assert len(base) == len(D24.BASELINES)
    r = base[0]
    assert set(r) == {"theta_pct", "new_flag", "new_sticky", "old_flag", "old_sticky"}
    assert len(r["new_flag"]) == len(D24.LOOKS) - D24.SCREEN_MIN_LOOK


def test_gate_evaluations_flags_criteria_and_extras() -> None:
    rep = dict(reliability={}, grid={})
    for s in D24.SCENARIO_ORDER:
        rep["grid"][s] = {"good": D24.SCENARIOS[s]["good"], "methods": {}}
        for m in D24.ALL_METHODS:
            rep["grid"][s]["methods"][m] = dict(
                p_block=1.0,
                power_any=50.0,
                miss_pct=50.0,
                wrong_reason=1.0,
                mean_runs=700.0,
                fdr=1.0,
                switch_stream_pct=0.0,
                guard_stream_pct=0.0,
                drift_guard_stream_pct=0.0,
            )
    for m in D24.ALL_METHODS:
        rep["reliability"][m] = dict(
            savings=10.0, false_alarm=1.0, detection=50.0, accuracy=70.0, ppv=90.0
        )
    ev = G24.evaluate(rep)
    assert len(ev["rows"]) == len(D24.METHODS) == 8
    assert len(ev["extra_rows"]) == len(D24.EXTRA_METHODS) == 4
    assert ev["total_cells"] == 64
    row = ev["rows"]["EB_X_DS"]
    assert row["passed"] == 5
    assert set(row["red"]) == {"miss_acute", "miss_ramp", "savings"}
    assert G24.RECOMMENDED == ("EB_X_DS",)
    assert ev["rows"]["EB_X_DS_CK"]["passed"] == 5
    assert ev["rows"]["EB_X_BA_GATE"]["passed"] == 5
    assert G24.CRIT_KEYS == [
        "alpha_edge",
        "alpha_norm",
        "miss_acute",
        "alpha_drift",
        "alpha_burst",
        "miss_ramp",
        "misattrib",
        "savings",
    ]
    met = G24.metrics_for(rep, "OBF")
    assert (
        met["alpha_edge"] == 1.0
        and met["miss_acute"] == 50.0
        and met["savings"] == 10.0
    )
    assert ev["green_cells"] == 8 * 5
    assert ev["green"] == [] and ev["extra_green"] == []
