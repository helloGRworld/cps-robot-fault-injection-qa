"""무선 FW QA #27 — 2단 열쇠 · 조건부 평균 z² 경계 지도 · 교차 전용 사후 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day24 import drift_screen_v2 as D24
from experiments.wireless.day26 import drift_prior_gate as D26
from experiments.wireless.day27 import gate27 as G27
from experiments.wireless.day27 import two_stage_key as D27


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=100)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=100)
    n_drift = int(round(1000 * SG20.CAL_MIX[1]))
    dpar = D26.fit_drift_prior(cal, n_stable, n_drift, ebx, max_iter=100)
    pdpar = D27.fit_cross_pd(cal, n_stable, n_drift, max_iter=100)
    ctab = D24.get_cond_table()
    thr_mean = D26.calibrate_mean(cal, n_stable, D26.Q_GRID, ctab)
    thr_med = D26.calibrate_median_with_mean(cal, n_stable, D26.Q_GRID, ctab)
    for i in range(D26.MIN_LOOK, len(D26.LOOKS)):
        thr_mean[i].update(thr_med[i])
    thr_sc = D26.calibrate_scatter(cal, n_stable, D26.SCATTER_QS, ctab)
    thr_old = D26.SP25.get_old_thresholds(cal)
    return eb20, ebx, dpar, pdpar, thr_mean, thr_sc, thr_old, ctab


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day26_contract() -> None:
    assert D27.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D27.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D27.M_FULL == 12 and D27.N_MAX == 765 and D27.THETA_OK == 2.0
    assert len(D27.SCENARIO_ORDER) == 9 and len(D27.GOOD_SCENARIOS) == 4
    assert len(D27.METHODS) == 8 and len(D27.EXTRA_METHODS) == 7
    assert D27.METHODS == (
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_2K",
        "EB_X_CM",
        "EB_X_PD",
    )
    assert D27.EXTRA_METHODS == (
        "EB_X_CF",
        "EB_X_DR",
        "EB_X_2K_M",
        "EB_X_CM_M",
        "EB_X_PF",
        "EB_X_DS_CK",
        "EB_2S",
    )
    assert set(D27.ALL_METHODS) == set(D27.METHODS) | set(D27.EXTRA_METHODS)
    for m in D27.ALL_METHODS:
        assert m in D27.METHOD_KIND and m in D27.METHOD_LABELS and m in D27.METHOD_ERROR
    assert D27.MIN_LOOK == 2 and D27.MIN_INFO == 6
    assert D27.Q_SLOPE == D24.SCREEN_Q2 == 0.05
    assert D27.TRIG_Q == 0.10 and D27.SCREEN_Q == 0.05
    assert D27.MAP_TOP_Q == "0.05" and D27.SCATTER_Q == 0.05
    assert D27.SCATTER_QS == D26.SCATTER_QS
    assert D27.PRIOR_DRIFT == 0.15 and D27.N_CAL_DRIFT == 1200
    assert D27.STICKY is True and D27.DRIFT_MARGIN == 0.001
    assert D27._HI_OBF is D26._HI_OBF
    assert set(D27.METHOD_SPEC) == {"EB_X_2K", "EB_X_2K_M", "EB_X_CM", "EB_X_CM_M"}


# ── 2. 평균(z²) 스크린 (평균 통계를 쓴다) ────────────────────────────────────
def test_mean_screen_stat_is_the_mean_branch(fitted) -> None:
    *_, ctab = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(31))
    cache: dict = {}
    got = D27.mean_screen_stat(h, 5, cache)
    want = D26.cond_stat_arrays(h, 5, cache)[1]
    assert np.allclose(got, want, equal_nan=True)
    assert D27.mean_screen_stat(h, 5, cache) is want


def test_mean_screen_flags_compare_mean_stat_not_median(fitted) -> None:
    _, _, _, _, thr_mean, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(32))
    cache: dict = {}
    i = 5
    fl = D27.mean_screen_flags(h, i, 0.05, thr_mean, cache)
    s_mean = D26.cond_stat_arrays(h, i, cache)[1]
    want = np.where(np.isfinite(s_mean), s_mean > thr_mean[i]["thr_0.05"], False)
    assert np.array_equal(fl, want)
    # #26 mean_flag_arrays 와 다른 플래그여야 한다(중앙값 통계 오사용 차이)
    old = D26.mean_flag_arrays(h, i, 0.05, thr_mean, {})
    assert not np.array_equal(fl, old)
    assert fl.sum() > old.sum()


def test_mean_screen_flags_min_look_and_q_monotone(fitted) -> None:
    _, _, _, _, thr_mean, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(33))
    cache: dict = {}
    assert not D27.mean_screen_flags(h, 1, 0.05, thr_mean, cache).any()
    f05 = D27.mean_screen_flags(h, 7, 0.05, thr_mean, cache)
    f20 = D27.mean_screen_flags(h, 7, 0.20, thr_mean, cache)
    assert f05.dtype == bool and f20.sum() >= f05.sum()
    assert D27.mean_screen_flags(h, 7, 0.05, thr_mean, cache) is f05


# ── 3. 2단 열쇠 ──────────────────────────────────────────────────────────────
def test_twostage_flags_are_trigger_and_screen(fitted) -> None:
    _, _, _, _, thr_mean, thr_sc, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(34))
    cache: dict = {}
    spec = dict(D27.METHOD_SPEC["EB_X_2K"])
    trig, scr = D27.twostage_flag_arrays(h, 6, spec, thr_mean, thr_sc, cache)
    want_t = D26.scatter_flag_arrays(h, 6, 0.10, thr_sc, cache)
    want_s = D27.mean_screen_flags(h, 6, 0.05, thr_mean, cache)
    assert np.array_equal(trig, want_t) and np.array_equal(scr, want_s)
    assert (trig & scr).sum() <= trig.sum()


# ── 4. 조건부 평균 z² 경계 지도 ──────────────────────────────────────────────
def test_map_weight_formula_and_bounds(fitted) -> None:
    *_, ctab = fitted
    _, _, _, _, thr_mean, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(35))
    cache: dict = {}
    i = 5
    w = D27.map_weight_arrays(h, i, thr_mean, cache)
    s = D26.cond_stat_arrays(h, i, cache)[1]
    lo = thr_mean[i]["q50"]
    hi = thr_mean[i]["thr_0.05"]
    want = np.where(np.isfinite(s), np.clip((s - lo) / (hi - lo), 0.0, 1.0), 0.0)
    assert np.allclose(w, want)
    assert w.min() >= 0.0 and w.max() <= 1.0
    assert np.all(D27.map_weight_arrays(h, 1, thr_mean, cache) == 0.0)


def test_map_thresholds_order_for_every_look(fitted) -> None:
    _, _, _, _, thr_mean, _, _, _ = fitted
    for i in range(2, len(D27.LOOKS)):
        t = thr_mean[i]
        assert t["q50"] < t["thr_0.05"]
        assert t["thr_0.05"] >= t["thr_0.1"] >= t["thr_0.2"] > t["q50"]


# ── 5. 교차 전용 드리프트 사후 ───────────────────────────────────────────────
def test_cross_log_excl_matches_day22_cross_dispersion() -> None:
    h, _ = OG.simulate_scenario("G1", 300, np.random.default_rng(36))
    for i in (3, 5, 7):
        want = np.log(SP22.cross_dispersion_excl(h, i))
        got = D27.cross_log_excl(h, i)
        assert got.shape == want.shape
        assert np.allclose(got, want)


def test_fit_cross_pd_uses_drift_block_only(fitted) -> None:
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    a = D27.fit_cross_pd(cal, n_stable, 200, max_iter=100)
    b = D27.fit_cross_pd(cal, n_stable, 600, max_iter=100)
    assert set(a) == set(range(1, len(D27.LOOKS)))
    assert any(abs(a[i]["mu_d"] - b[i]["mu_d"]) > 1e-9 for i in a)
    for v in a.values():
        assert v["n_drift"] == 200 and v["n_samples"] == 200 * 12
        assert v["tau_d2"] >= 1e-4 and 0.0 < v["pi_d"] <= 1.0
        assert abs(v["mu0"]) < 1e-9 and v["vu0"] > 0.0
        assert np.isfinite(v["mu_d"]) and np.isfinite(v["mc"])


def test_cross_pd_posterior_bounded_and_charges_drift(fitted) -> None:
    _, ebx, _, pdpar, _, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(37))
    g1, _ = OG.simulate_scenario("G1", 400, np.random.default_rng(38))
    rho2 = SP22.eb_posterior_x(g2, 7, ebx)["rho"]
    rho1 = SP22.eb_posterior_x(g1, 7, ebx)["rho"]
    d2 = D27.cross_pd_posterior(g2, 7, pdpar, rho2)
    d1 = D27.cross_pd_posterior(g1, 7, pdpar, rho1)
    assert d2["P_D"].shape == (400,)
    assert np.all((d2["P_D"] >= 0.0) & (d2["P_D"] <= 1.0))
    assert np.all((d2["rho"] >= 0.0) & (d2["rho"] <= D27.RHO_CAP + 1e-12))
    assert d2["P_D"].mean() > d1["P_D"].mean()
    assert d2["rho"].mean() >= d2["rho_s"].mean() - 1e-12
    # 풀링 yt 없이도 지표별 결합 우도비가 정규화된다 — rho_d 는 단조 비음수
    assert np.all(d2["rho_d"] >= 0.0)


def test_cross_pd_prior_odds_shift_p_d(fitted) -> None:
    _, ebx, _, pdpar, _, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(39))
    rho = SP22.eb_posterior_x(g2, 7, ebx)["rho"]
    lo = D27.cross_pd_posterior(g2, 7, pdpar, rho, prior_d=0.05)
    hi = D27.cross_pd_posterior(g2, 7, pdpar, rho, prior_d=0.30)
    assert hi["P_D"].mean() > lo["P_D"].mean()
    assert np.all(hi["rho"] >= lo["rho"] - 1e-12)


def test_pd_arrays_is_cached_and_uses_ebx_rho(fitted) -> None:
    _, ebx, _, pdpar, _, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(40))
    cache: dict = {}
    a = D27.pd_arrays(g2, 7, pdpar, ebx, cache)
    b = D27.pd_arrays(g2, 7, pdpar, ebx, cache)
    assert a is b
    assert np.allclose(a["rho_s"], SP22.eb_posterior_x(g2, 7, ebx)["rho"])


# ── 6. 규칙 평가·진단·게이트 ─────────────────────────────────────────────────
def test_evaluate_method_new_rules_and_bounds(fitted) -> None:
    eb20, ebx, dpar, pdpar, thr_mean, thr_sc, thr_old, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=7)
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(41))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    common = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, dpar, pdpar)
    res = {
        m: D27.evaluate_method(h, m, nm, bm, *common, {})
        for m in ("EB_X_2K", "EB_X_CM", "EB_X_PD", "EB_X_2K_M", "EB_X_CM_M")
    }
    for r in res.values():
        assert r["p_block"] >= 0.0 and r["mean_runs"] <= D27.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])
    assert res["EB_X_CM"]["guard_stream_pct"] > res["EB_X_2K"]["guard_stream_pct"]
    assert res["EB_X_PD"]["drift_post_stream_pct"] > 0.0
    assert res["EB_X_2K"]["drift_guard_stream_pct"] <= res["EB_X_2K"][
        "guard_stream_pct"
    ]


def test_evaluate_method_override_moves_screen_q(fitted) -> None:
    eb20, ebx, dpar, pdpar, thr_mean, thr_sc, thr_old, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=8)
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(42))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    args = (
        h, "EB_X_2K", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, dpar, pdpar
    )
    a = D27.evaluate_method(*args, {}, override={"screen_q": 0.05})
    b = D27.evaluate_method(*args, {}, override={"screen_q": 0.20})
    assert b["guard_stream_pct"] >= a["guard_stream_pct"]


def test_evaluate_method_reference_matches_day26(fitted) -> None:
    eb20, ebx, dpar, _, thr_mean, thr_sc, thr_old, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=9)
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(43))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r27 = D27.evaluate_method(
        h, "EB_X_CF", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, dpar, {}, {}
    )
    r26 = D26.evaluate_method(
        h, "EB_X_CF", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, dpar, {}
    )
    assert abs(r27["p_block"] - r26["p_block"]) < 1e-9
    assert abs(r27["guard_stream_pct"] - r26["guard_stream_pct"]) < 1e-9


def test_evaluate_method_day20_2s_extra_path(fitted) -> None:
    eb20, ebx, dpar, pdpar, thr_mean, thr_sc, thr_old, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=10)
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(44))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r = D27.evaluate_method(
        h, "EB_2S", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, dpar, pdpar, {}
    )
    assert "p_block" in r and "guard_stream_pct" in r
    assert "drift_post_stream_pct" in r


def test_twostage_profile_joint_le_trigger(fitted) -> None:
    _, _, _, _, thr_mean, thr_sc, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(45))
    prof = D27.twostage_profile({"G2": h}, thr_mean, thr_sc)
    p = prof["G2"]
    assert 0.0 <= p["k2_1005"] <= p["sc10"] <= 100.0
    assert p["m05"] >= 0.0 and p["m20"] >= p["m05"]


def test_map_diag_ranges(fitted) -> None:
    _, _, _, _, thr_mean, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(46))
    d = D27.map_diag({"G2": h}, thr_mean)["G2"]
    assert 0.0 <= d["mean_w"] <= 1.0
    assert 100.0 >= d["w_gt0_pct"] >= d["w_half_pct"] >= d["w_full_pct"] >= 0.0
    assert len(d["s_mean_l7_q"]) == 6


def test_pd_diag_fields(fitted) -> None:
    _, ebx, dpar, pdpar, _, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(47))
    d = D27.pd_diag({"G2": h}, pdpar, ebx, dpar)["G2"]
    assert set(d) == {"5", "6", "7"}
    for lk in ("5", "6", "7"):
        v = d[lk]
        assert 0.0 <= v["p_d_ge50_pct"] <= 100.0
        assert 0.0 <= v["p_d_mean"] <= 1.0
        assert 0.0 <= v["dr_p_d_ge50_pct"] <= 100.0
        assert v["rho_d_med"] >= 0.0 and v["rho_pd_med"] >= 0.0


def _fake_rep() -> dict:
    methods = D27.ALL_METHODS
    grid = {}
    for s in D27.SCENARIO_ORDER:
        good = D27.SCENARIOS[s]["good"]
        grid[s] = dict(
            scn=s,
            good=good,
            n_bad=0 if good else 1,
            methods={
                m: dict(
                    p_block=1.0,
                    power_any=float("nan") if good else 50.0,
                    miss_pct=float("nan") if good else 50.0,
                    wrong_reason=float("nan") if good else 1.0,
                    mean_runs=700.0,
                    fdr=0.0,
                    fwer=0.0,
                    mean_min=1.0,
                    mc_se=0.0,
                    switch_stream_pct=0.0,
                    guard_stream_pct=0.0,
                    drift_guard_stream_pct=0.0,
                    drift_post_stream_pct=0.0,
                )
                for m in methods
            },
        )
    rel = {
        m: dict(
            false_alarm=1.0,
            detection=50.0,
            miss=50.0,
            accuracy=74.5,
            ppv=98.0,
            wrong_reason=1.0,
            savings=5.0,
        )
        for m in methods
    }
    return dict(
        grid=grid,
        reliability=rel,
        scenario_order=D27.SCENARIO_ORDER,
        methods=list(D27.METHODS),
        extra_methods=list(D27.EXTRA_METHODS),
    )


def test_gate27_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G27.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D27.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G27.RECOMMENDED == ("EB_X_DS",)
    assert len(ev["criteria"]) == 8


def test_gate27_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G27.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)
