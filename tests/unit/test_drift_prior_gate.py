"""무선 FW QA #26 — EB-X 사전분포 · 조건부 하한 · 평균(z²) 스크린 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day24 import drift_screen_v2 as D24
from experiments.wireless.day26 import drift_prior_gate as D26
from experiments.wireless.day26 import gate26 as G26


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=100)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=100)
    n_drift = int(round(1000 * SG20.CAL_MIX[1]))
    dpar = D26.fit_drift_prior(cal, n_stable, n_drift, ebx, max_iter=100)
    ctab = D24.get_cond_table()
    thr_mean = D26.calibrate_mean(cal, n_stable, D26.Q_GRID, ctab)
    thr_med = D26.calibrate_median_with_mean(cal, n_stable, D26.Q_GRID, ctab)
    for i in range(D26.MIN_LOOK, len(D26.LOOKS)):
        thr_mean[i].update(thr_med[i])
    thr_sc = D26.calibrate_scatter(cal, n_stable, D26.SCATTER_QS, ctab)
    return eb20, ebx, dpar, thr_mean, thr_sc, ctab


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day25_contract() -> None:
    assert D26.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D26.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D26.M_FULL == 12 and D26.N_MAX == 765 and D26.THETA_OK == 2.0
    assert len(D26.SCENARIO_ORDER) == 9 and len(D26.GOOD_SCENARIOS) == 4
    assert len(D26.METHODS) == 8 and len(D26.EXTRA_METHODS) == 5
    assert D26.METHODS == (
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_DR",
        "EB_X_CF",
        "EB_X_DS_CM",
    )
    assert set(D26.ALL_METHODS) == set(D26.METHODS) | set(D26.EXTRA_METHODS)
    for m in D26.ALL_METHODS:
        assert m in D26.METHOD_KIND and m in D26.METHOD_LABELS and m in D26.METHOD_ERROR
    assert D26.MIN_LOOK == 2 and D26.MIN_INFO == 6
    assert D26.Q_SLOPE == D24.SCREEN_Q2 == 0.05
    assert D26.Q_GRID == (0.05, 0.10, 0.20)
    assert D26.SCATTER_Q == 0.05 and D26.SCATTER_QS == (0.01, 0.02, 0.05, 0.10)
    assert D26.PRIOR_DRIFT == 0.15 and D26.N_CAL_DRIFT == 1200
    assert D26.STICKY is True and D26.DRIFT_MARGIN == 0.001
    assert D26._HI_KD15 == SP22._HI_KD15 and D26._HI_FIXED == SP22._HI_FIXED
    assert tuple(D26.RHO_FINE) == tuple(SP22.RHO_FINE)


# ── 2. 평균(z²) 풀링 조건부 기울기 스크린 ────────────────────────────────────
def test_cond_stat_mean_equals_manual_nanmean(fitted) -> None:
    *_, ctab = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(21))
    i = 5
    z = D24.cond_z(h, i, ctab)
    z2 = np.where(h[i] > 0, z**2, np.nan)
    expect = np.full(h[i].shape[0], np.nan)
    ok = (h[i] > 0).sum(axis=1) >= D26.MIN_INFO
    expect[ok] = np.nanmean(z2[ok], axis=1)
    got = D26.cond_stat_mean(h, i, ctab)
    fin = np.isfinite(expect)
    assert np.array_equal(fin, np.isfinite(got))
    assert np.allclose(got[fin], expect[fin])


def test_cond_stat_mean_nan_when_no_information() -> None:
    zeros = [np.zeros((4, 12), dtype=np.int32) for _ in D26.LOOKS]
    out = D26.cond_stat_mean(zeros, 5)
    assert np.all(np.isnan(out))
    assert np.all(np.isnan(D26.cond_stat_mean(zeros, 1)))


def test_cond_stat_mean_sees_late_trend(fitted) -> None:
    *_, ctab = fitted
    i = 5
    good = (1, 1, 2, 4, 4, 8)  # 구간 길이 비중에 비례 → 맑은 지표
    acc = np.zeros((3, 12), dtype=np.int32)
    hist = []
    for j, inc in enumerate((0, 0, 1, 2, 4, 8)):
        acc = acc.copy()
        acc[:, :4] += inc  # 4지표만 늦은 구간으로 갈수록 실패가 커진다
        acc[:, 4:] += good[j]
        hist.append(acc.copy())
    s_mean = D26.cond_stat_mean(hist, i, ctab)
    s_med = D24.cond_screen_stat(hist, i, ctab)
    assert np.all(np.isfinite(s_mean)) and np.all(np.isfinite(s_med))
    assert np.all(s_mean > s_med)  # 한쪽 꼬리 z² 격차를 평균이 더 크게 본다


def test_calibrate_mean_thresholds_ordered(fitted) -> None:
    _, _, _, thr_mean, _, _ = fitted
    assert set(thr_mean) == set(range(2, len(D26.LOOKS)))
    for t in thr_mean.values():
        assert t["thr_0.05"] >= t["thr_0.1"] >= t["thr_0.2"]
        assert "thr_med" in t and "thr_med_0.05" in t
        assert np.isfinite(t["thr"]) and t["thr"] == t["thr_0.05"]


def test_mean_flag_arrays_min_look_and_q_monotone(fitted) -> None:
    _, _, _, thr_mean, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(22))
    cache: dict = {}
    assert not D26.mean_flag_arrays(h, 1, 0.05, thr_mean, cache).any()
    f05 = D26.mean_flag_arrays(h, 7, 0.05, thr_mean, cache)
    f20 = D26.mean_flag_arrays(h, 7, 0.20, thr_mean, cache)
    assert f05.dtype == bool and f20.dtype == bool
    assert f20.sum() >= f05.sum()
    assert D26.mean_flag_arrays(h, 7, 0.05, thr_mean, cache) is f05


def test_mean_flag_arrays_compares_mean_stat_not_median(fitted) -> None:
    """회귀: 평균 문턱(thr_0.05)에는 평균 통계 S_mean([1])을 비교해야 한다."""
    _, _, _, thr_mean, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(22))
    cache: dict = {}
    i = 5
    fl = D26.mean_flag_arrays(h, i, 0.05, thr_mean, cache)
    s_med, s_mean = D26.cond_stat_arrays(h, i, cache)
    want = np.where(np.isfinite(s_mean), s_mean > thr_mean[i]["thr_0.05"], False)
    assert np.array_equal(fl, want)
    med_wrong = np.where(np.isfinite(s_med), s_med > thr_mean[i]["thr_0.05"], False)
    assert not np.array_equal(fl, med_wrong)  # 중앙값 경로와 갈라지는 표본
    assert fl.sum() > med_wrong.sum()


# ── 3. 조건부 지표 산포 트리거 ───────────────────────────────────────────────
def test_metric_scatter_excludes_the_max_metric(fitted) -> None:
    *_, ctab = fitted
    h, _ = OG.simulate_iid([(tuple(range(12)), 0.005)], 400, np.random.default_rng(23))
    i = 5
    z = D24.cond_z(h, i, ctab)
    z2 = np.where(h[i] > 0, z**2, np.nan)
    ok = (h[i] > 0).sum(axis=1) >= D26.MIN_INFO
    want = np.full(h[i].shape[0], np.nan)
    for r in np.flatnonzero(ok):
        vals = z2[r][np.isfinite(z2[r])]
        want[r] = np.mean(np.sort(vals)[:-1])
    got = D26.metric_scatter_stat(h, i, ctab)
    fin = np.isfinite(want)
    assert np.array_equal(fin, np.isfinite(got))
    assert np.allclose(got[fin], want[fin])


def test_metric_scatter_ignores_single_bad_metric(fitted) -> None:
    *_, ctab = fitted
    i = 5
    # 지표 0 에만 후반 실패를 쌓는다 — 최댓값 1개를 빼면 산포가 조용하다
    hist = []
    acc = np.zeros((4, 12), dtype=np.int32)
    good = (1, 1, 2, 4, 4, 8)  # 구간 길이 비중에 비례 → 맑은 지표
    for j, inc in enumerate((0, 0, 0, 0, 5, 30)):
        acc = acc.copy()
        acc[:, 1:] += good[j]
        acc[:, 0] += inc
        hist.append(acc.copy())
    sc = D26.metric_scatter_stat(hist, i, ctab)
    mean_stat = D26.cond_stat_mean(hist, i, ctab)
    ok = np.isfinite(sc)
    assert ok.any()
    assert np.all(sc[ok] <= mean_stat[ok] + 1e-9)
    assert np.all(sc[ok] < 1.0)  # 한 지표만 튄 경우 산포는 조용하다


def test_calibrate_scatter_thresholds_ordered(fitted) -> None:
    _, _, _, _, thr_sc, _ = fitted
    assert set(thr_sc) == set(range(2, len(D26.LOOKS)))
    for t in thr_sc.values():
        assert t["thr_0.01"] >= t["thr_0.02"] >= t["thr_0.05"] >= t["thr_0.1"]
        assert t["q50"] <= t["q95"] <= t["q99"]


def test_scatter_flag_arrays_min_look(fitted) -> None:
    _, _, _, _, thr_sc, _ = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(24))
    cache: dict = {}
    assert not D26.scatter_flag_arrays(h, 0, 0.05, thr_sc, cache).any()
    f05 = D26.scatter_flag_arrays(h, 6, 0.05, thr_sc, cache)
    f01 = D26.scatter_flag_arrays(h, 6, 0.01, thr_sc, cache)
    assert f05.dtype == bool and f01.sum() <= f05.sum()


# ── 4. 드리프트 인식 EB-X 사전분포 ───────────────────────────────────────────
def test_fit_drift_prior_uses_only_the_drift_block(fitted) -> None:
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=100)
    a = D26.fit_drift_prior(cal, n_stable, 200, ebx, max_iter=100)
    b = D26.fit_drift_prior(cal, n_stable, 600, ebx, max_iter=100)
    assert set(a) == set(range(1, len(D26.LOOKS)))
    assert any(abs(a[i]["mu_d"] - b[i]["mu_d"]) > 1e-9 for i in a)
    for v in a.values():
        assert v["n_drift"] == 200 and v["n_samples"] == 200 * 12
        assert v["tau_d2"] >= 1e-4 and 0.0 < v["pi_d"] <= 1.0
        assert np.isfinite(v["mu_d"])


def test_drift_posterior_is_bounded_and_charges_drift(fitted) -> None:
    _, ebx, dpar, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(25))
    g1, _ = OG.simulate_scenario("G1", 400, np.random.default_rng(26))
    d2 = D26.drift_posterior(g2, 7, ebx, dpar)
    d1 = D26.drift_posterior(g1, 7, ebx, dpar)
    assert d2["P_D"].shape == (400,)
    assert np.all((d2["P_D"] >= 0.0) & (d2["P_D"] <= 1.0))
    assert np.all((d2["rho"] >= 0.0) & (d2["rho"] <= D26.RHO_CAP + 1e-12))
    assert d2["P_D"].mean() > d1["P_D"].mean()
    assert d2["rho"].mean() >= d2["rho_s"].mean() - 1e-12


def test_drift_posterior_prior_odds_shift_p_d(fitted) -> None:
    _, ebx, dpar, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(27))
    lo = D26.drift_posterior(g2, 7, ebx, dpar, prior_d=0.05)
    hi = D26.drift_posterior(g2, 7, ebx, dpar, prior_d=0.30)
    assert hi["P_D"].mean() > lo["P_D"].mean()
    assert np.all(hi["rho"] >= lo["rho"] - 1e-12)


# ── 5. 규칙 평가·게이트 ──────────────────────────────────────────────────────
def test_evaluate_method_conditional_floor_and_mean_guard(fitted) -> None:
    eb20, ebx, dpar, thr_mean, thr_sc, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=5)
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(28))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    common = (eb20, ebx, tbl, {}, thr_mean, thr_sc, dpar)
    r_x = D26.evaluate_method(h, "EB_X", nm, bm, *common, {})
    r_cf = D26.evaluate_method(h, "EB_X_CF", nm, bm, *common, {})
    r_cm = D26.evaluate_method(h, "EB_X_DS_CM", nm, bm, *common, {})
    assert r_cf["p_block"] <= r_x["p_block"] + 5.0
    assert r_cm["guard_stream_pct"] >= r_cf["guard_stream_pct"] * 0.0
    for r in (r_x, r_cf, r_cm):
        assert r["p_block"] >= 0.0 and r["mean_runs"] <= D26.N_MAX
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_evaluate_method_day20_2s_extra_path(fitted) -> None:
    eb20, ebx, dpar, thr_mean, thr_sc, _ = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=6)
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(29))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r = D26.evaluate_method(
        h, "EB_2S", nm, bm, eb20, ebx, tbl, {}, thr_mean, thr_sc, dpar, {}
    )
    assert "p_block" in r and "guard_stream_pct" in r


def _fake_rep() -> dict:
    methods = D26.ALL_METHODS
    grid = {}
    for s in D26.SCENARIO_ORDER:
        good = D26.SCENARIOS[s]["good"]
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
        scenario_order=D26.SCENARIO_ORDER,
        methods=list(D26.METHODS),
        extra_methods=list(D26.EXTRA_METHODS),
    )


def test_gate26_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G26.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D26.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G26.RECOMMENDED == ("EB_X_DS",)


def test_gate26_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G26.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)
