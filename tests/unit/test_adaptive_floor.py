"""무선 FW QA #29 — 적응 배수(w_min · P_D) · 버스트 스위치 지표별 전환 테스트."""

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
from experiments.wireless.day28 import gate28 as G28
from experiments.wireless.day28 import loo_drift_map as D28
from experiments.wireless.day29 import adaptive_floor as D29
from experiments.wireless.day29 import gate29 as G29


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=100)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=100)
    ctab = D24.get_cond_table()
    thr_mean = D26.calibrate_mean(cal, n_stable, D26.Q_GRID, ctab)
    thr_sc = D26.calibrate_scatter(cal, n_stable, D26.SCATTER_QS, ctab)
    thr_old = D26.SP25.get_old_thresholds(cal)
    loo_thr = D28.calibrate_loo_map(cal, n_stable, D28.MAP_TOPS, ctab)
    pd_pars = D27.fit_cross_pd(cal, n_stable, D26.N_CAL_DRIFT, max_iter=100)
    tbl = SP22.burst_null_table(rounds=200, seed=7)
    return eb20, ebx, ctab, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day28_contract() -> None:
    assert D29.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D29.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D29.M_FULL == 12 and D29.N_MAX == 765 and D29.THETA_OK == 2.0
    assert len(D29.SCENARIO_ORDER) == 9 and len(D29.GOOD_SCENARIOS) == 4
    assert len(D29.METHODS) == 8 and len(D29.EXTRA_METHODS) == 22
    assert D29.METHODS == (
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_AM",
        "EB_X_AC",
        "EB_X_ACM",
    )
    assert D29.EXTRA_METHODS == (
        "EB_X_AM1",
        "EB_X_AM3",
        "EB_X_AMR",
        "EB_X_AC1",
        "EB_X_AC3",
        "EB_X_ACR",
        "EB_X_LG2",
        "EB_X_LG2R",
        "EB_X_LG2M",
        "EB_X_ACG",
        "EB_X_LG2G",
        "EB_X_AMG",
        "EB_X_LG",
        "EB_X_LU",
        "EB_X_CF",
        "EB_X_CM",
        "EB_X_CM_M",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_2K",
        "EB_X_PD",
        "EB_2S",
    )
    assert set(D29.ALL_METHODS) == set(D29.METHODS) | set(D29.EXTRA_METHODS)
    for m in D29.ALL_METHODS:
        assert m in D29.METHOD_LABELS and m in D29.METHOD_ERROR
    assert D29.MIN_LOOK == 2 and D29.MIN_INFO == 6 and D29.MIN_LOO_INFO == 5
    assert D29.MAP_TOP == "q95" and D29.MAP_TOPS == ("q90", "q95", "q99")
    assert D29.ADAPT_K == 2.0
    assert D29.ADAPT_KS == (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)
    assert D29.ADAPT_STATS == ("wmin", "pd")
    assert D29.BURST_MODE == "stream_max"
    assert D29.BURST_MODES == ("stream_max", "stream_rep", "metric_max", "metric_rep")
    assert D29.STICKY is True and D29.DRIFT_MARGIN == 0.001
    assert D29._HI_OBF is D26._HI_OBF
    assert D29.NEW_KIND == "eb_x_adapt"
    assert len(D29.NEW_RULES) == 14
    assert set(D29.METHOD_KIND) == set(D29.NEW_RULES)
    assert set(D29.NEW_RULES) <= set(D29.EXTRA_METHODS) | set(D29.METHODS)
    assert set(D29.NEW_RULES) <= set(D29.METHOD_SPEC)
    assert all(D29.METHOD_KIND[m] == D29.NEW_KIND for m in D29.NEW_RULES)


def test_adaptive_specs_match_the_paper_claims() -> None:
    s = D29.METHOD_SPEC
    assert s["EB_X_AC"]["stat"] == "wmin" and s["EB_X_AC"]["k"] == 2.0
    assert s["EB_X_AC"]["burst"] == "stream_max" and s["EB_X_AC"]["guard"] is False
    assert s["EB_X_AM"]["stat"] == "pd" and s["EB_X_AM"]["k"] == 2.0
    assert s["EB_X_ACM"]["stat"] == "wmin" and s["EB_X_ACM"]["burst"] == "metric_rep"
    assert s["EB_X_ACR"]["burst"] == "stream_rep"
    assert s["EB_X_ACG"]["guard"] is True and s["EB_X_ACG"]["stat"] == "wmin"
    assert s["EB_X_LG2M"]["mul"] == 2.0 and s["EB_X_LG2M"]["burst"] == "metric_rep"
    assert s["EB_X_LG2R"]["mul"] == 2.0 and s["EB_X_LG2R"]["burst"] == "stream_rep"
    assert s["EB_X_AC1"]["k"] == 1.0 and s["EB_X_AC3"]["k"] == 3.0
    for m in ("EB_X_LG2", "EB_X_LG", "EB_X_LU", "EB_X_CF", "EB_X_CM"):
        assert m not in D29.METHOD_KIND  # #28 모듈로 위임


# ── 2. 적응 통계 ─────────────────────────────────────────────────────────────
def test_wmin_from_sticky_is_the_column_minimum() -> None:
    w = np.array([[0.2, 0.9, 0.5, 1.0], [0.7, 0.1, 0.3, 0.6], [0.0, 0.0, 0.0, 0.0]])
    got = D29.wmin_from_sticky(w)
    assert got.shape == (3,)
    assert got.tolist() == [0.2, 0.1, 0.0]


def test_adaptive_stat_pd_passthrough() -> None:
    p = np.array([0.1, 0.9])
    hist = [np.zeros((2, 12), dtype=np.int32)]
    assert D29.adaptive_stat(hist, 5, "pd", p) is p
    assert D29.adaptive_stat(hist, 5, "wmin", p) is None


def test_pd_is_used_per_look_not_accumulated(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(61))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    args = (nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {})
    r = D29.evaluate_method(h, "EB_X_AM", *args, pd_pars=pd_pars, cache={})
    # 평균 배수는 1 + 2·P_D(마지막 살아 있는 열람) — 1~3 사이
    assert 1.0 <= r["mean_mul"] <= 3.0
    cache: dict = {}
    p5 = D27.pd_arrays(h, 5, pd_pars, ebx, cache)["P_D"]
    assert p5.shape == (200,) and p5.min() >= 0.0 and p5.max() <= 1.0


def test_adapt_profile_fields_and_bad_metric_weight(fitted) -> None:
    eb20, ebx, _, thr_mean, _, thr_old, loo_thr, pd_pars, tbl = fitted
    g2, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(62))
    b4, _ = OG.simulate_scenario("B4", 200, np.random.default_rng(63))
    prof = D29.adapt_profile(
        {"G2": g2, "B4": b4}, loo_thr, pd_pars, ebx, thr_old, thr_mean
    )
    for p in prof.values():
        assert 0.0 <= p["mean_wmin"] <= 1.0
        assert 100.0 >= p["wmin_half_pct"] >= 0.0
        assert 100.0 >= p["wmin_full_pct"] >= 0.0
        assert 0.0 <= p["mean_pd"] <= 1.0
        assert 0.0 <= p["pd_last_mean"] <= 1.0
        assert 1.0 <= p["mean_mul_ac"] <= 3.0
        assert 1.0 <= p["mean_mul_am"] <= 3.0
        assert 0.0 <= p["old_guard_pct"] <= 100.0
    assert "bad_w_l5" not in prof["G2"]
    p4 = prof["B4"]
    assert 0.0 <= p4["bad_w_l5"] <= 1.0 and 0.0 <= p4["other_w_l5"] <= 1.0
    assert prof["G2"]["mean_wmin"] > p4["mean_wmin"]


# ── 3. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_adapt_rules_fields_and_bounds(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(64))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    res = {
        m: D29.evaluate_method(
            h,
            m,
            nm,
            bm,
            eb20,
            ebx,
            tbl,
            thr_old,
            thr_mean,
            thr_sc,
            loo_thr,
            {},
            pd_pars,
            {},
        )
        for m in (
            "EB_X_AC",
            "EB_X_ACM",
            "EB_X_ACR",
            "EB_X_AM",
            "EB_X_ACG",
            "EB_X_LG2M",
        )
    }
    for r in res.values():
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D29.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert 0.0 <= r["drift_guard_stream_pct"] <= 100.0
        assert 1.0 <= r["mean_mul"] <= 3.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])
    assert res["EB_X_AC"]["guard_stream_pct"] > 50.0
    assert (
        res["EB_X_ACG"]["drift_guard_stream_pct"]
        >= res["EB_X_AC"]["drift_guard_stream_pct"]
    )
    assert res["EB_X_AM"]["mean_mul"] > res["EB_X_AC"]["mean_mul"]


def test_evaluate_k_override_lowers_drift_blocks(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(65))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    args = (
        "EB_X_AC",
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
    )
    a = D29.evaluate_method(h, *args, {}, override={"k": 1.0})
    b = D29.evaluate_method(h, *args, {}, override={"k": 3.0})
    assert b["p_block"] <= a["p_block"]
    assert b["mean_runs"] >= a["mean_runs"]
    assert b["mean_mul"] >= a["mean_mul"]


def test_metric_burst_switch_changes_burst_regression_detection(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("B3", 600, np.random.default_rng(66))
    nm, bm = OG._masks("B3")
    args = (
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    ac = D29.evaluate_method(h, "EB_X_AC", *args)
    acm = D29.evaluate_method(h, "EB_X_ACM", *args)
    assert acm["power_any"] >= ac["power_any"]
    assert acm["wrong_reason"] <= ac["wrong_reason"] + 10.0


def test_guard_combined_rule_blocks_no_more_on_drift(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 600, np.random.default_rng(67))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    args = (
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    ac = D29.evaluate_method(h, "EB_X_AC", *args)
    acg = D29.evaluate_method(h, "EB_X_ACG", *args)
    assert acg["p_block"] <= ac["p_block"]
    assert acg["mean_runs"] >= ac["mean_runs"]


def test_delegated_rule_matches_day28(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(68))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r29 = D29.evaluate_method(
        h,
        "EB_X_LG2",
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    r28 = D28.evaluate_method(
        h,
        "EB_X_LG2",
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    assert abs(r29["p_block"] - r28["p_block"]) < 1e-9
    assert abs(r29["mean_runs"] - r28["mean_runs"]) < 1e-9


def test_evaluate_power_and_wrong_reason_with_bad_metric(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(69))
    nm, bm = OG._masks("B1")
    r = D29.evaluate_method(
        h,
        "EB_X_AC",
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    assert 0.0 <= r["power_any"] <= 100.0
    assert 0.0 <= r["miss_pct"] <= 100.0
    assert r["power_any"] + r["miss_pct"] == pytest.approx(100.0)
    assert r["wrong_reason"] >= 0.0 and r["fdr"] >= 0.0


def test_evaluate_eb_2s_extra_path(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(70))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r = D29.evaluate_method(
        h,
        "EB_2S",
        nm,
        bm,
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        {},
    )
    assert "p_block" in r and "guard_stream_pct" in r
    assert "drift_post_stream_pct" in r


# ── 4. 스윕 ──────────────────────────────────────────────────────────────────
def test_k_sweep_shape_and_monotone(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    hists = {
        scn: OG.simulate_scenario(scn, 150, np.random.default_rng(80 + k))[0]
        for k, scn in enumerate(("G2", "B1"))
    }
    tables = (
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
    )
    orig = D29.ADAPT_KS
    orig_s = D29.SWEEP_SCENARIOS
    try:
        D29.ADAPT_KS = (1.0, 3.0)
        D29.SWEEP_SCENARIOS = ("G2", "B1")
        ks = D29.k_sweep(hists, tables)
    finally:
        D29.ADAPT_KS = orig
        D29.SWEEP_SCENARIOS = orig_s
    assert [r["k"] for r in ks] == [1.0, 3.0, 1.0, 3.0]
    assert [r["stat"] for r in ks] == ["wmin", "wmin", "pd", "pd"]
    for r in ks:
        assert set(r["scenarios"]) == {"G2", "B1"}
        assert all(0.0 <= v <= 100.0 for v in r["scenarios"].values())
    assert ks[1]["scenarios"]["G2"] <= ks[0]["scenarios"]["G2"]
    assert ks[3]["scenarios"]["G2"] <= ks[2]["scenarios"]["G2"]


def test_sweep_drift_and_burst_shapes(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_r = D29.DRIFT_SIGMAS, D29.BURST_RATES
    try:
        D29.DRIFT_SIGMAS = (0.3,)
        D29.BURST_RATES = (0.3,)
        ds = D29.run_drift_sweep(120, tables)
        bs = D29.run_burst_sweep(120, tables)
    finally:
        D29.DRIFT_SIGMAS, D29.BURST_RATES = orig_s, orig_r
    assert len(ds) == 1 and ds[0]["sigma"] == 0.3
    assert set(ds[0]["methods"]) == set(D29.METHODS) | set(D29.SWEEP_EXTRA)
    assert set(bs[0]["methods"]) == set(D29.METHODS)
    for row in ds + bs:
        for g in row["methods"].values():
            assert 0.0 <= g["fwer"] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D29.SCENARIO_ORDER:
        good = D29.SCENARIOS[s]["good"]
        grid[s] = dict(
            methods={
                "X": dict(
                    p_block=2.0,
                    power_any=float("nan") if good else 60.0,
                    wrong_reason=float("nan") if good else 4.0,
                    mean_runs=700.0,
                )
            }
        )
    r = D29.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D29.N_MAX))


# ── 5. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D29.ALL_METHODS
    grid = {}
    for s in D29.SCENARIO_ORDER:
        good = D29.SCENARIOS[s]["good"]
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
        scenario_order=D29.SCENARIO_ORDER,
        methods=list(D29.METHODS),
        extra_methods=list(D29.EXTRA_METHODS),
    )


def test_gate29_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G29.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D29.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G29.RECOMMENDED == ("EB_X_AC",)
    assert G29.STANDING == ("EB_X_DS",)
    assert G29.NEW_RULES == ("EB_X_AM", "EB_X_AC", "EB_X_ACM")
    assert len(ev["criteria"]) == 8


def test_gate29_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G29.metrics_for(rep, "EB_X_AC")
    assert set(met) == set(G29.CRIT_KEYS)
    assert len(G29.IID_KEYS) == 3 and len(G29.NONSTATIONARY_KEYS) == 5


def test_gate29_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G29.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate28_and_gate29_share_the_same_criteria_limits() -> None:
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    lim28 = {c[0]: (c[1], c[2], c[3]) for c in G28.CRITERIA}
    lim27 = {c[0]: (c[1], c[2], c[3]) for c in G27.CRITERIA}
    assert lim29 == lim28 == lim27
