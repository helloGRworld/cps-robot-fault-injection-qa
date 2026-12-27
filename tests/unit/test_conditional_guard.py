"""무선 FW QA #30 — 조건부 드리프트 가드 · 미세 드리프트 전용 스크린 테스트."""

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
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day30 import gate30 as G30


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
    gate_thr = D30.calibrate_gate(cal, n_stable)
    screen_thr = D30.calibrate_screens(cal, n_stable)
    screen_thr.update(D30.calibrate_col_gate(cal, n_stable))
    return (
        eb20,
        ebx,
        ctab,
        thr_mean,
        thr_sc,
        thr_old,
        loo_thr,
        pd_pars,
        tbl,
        gate_thr,
        screen_thr,
    )


def _args(t):
    """fitted 11-tuple → evaluate_method 위치 인자."""
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr = t
    return (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars, gthr, sthr)


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day29_contract() -> None:
    assert D30.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D30.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D30.M_FULL == 12 and D30.N_MAX == 765 and D30.THETA_OK == 2.0
    assert len(D30.SCENARIO_ORDER) == 9 and len(D30.GOOD_SCENARIOS) == 4
    assert len(D30.METHODS) == 8 and len(D30.EXTRA_METHODS) == 27
    assert D30.METHODS == (
        "OBF",
        "KD15",
        "EB_X",
        "EB_X_DS",
        "EB_X_AC",
        "EB_X_ACG",
        "EB_X_ACGR",
        "EB_X_ACDGC",
    )
    assert set(D30.ALL_METHODS) == set(D30.METHODS) | set(D30.EXTRA_METHODS)
    for m in D30.ALL_METHODS:
        assert m in D30.METHOD_LABELS and m in D30.METHOD_ERROR
    assert D30.MIN_LOOK == 2 and D30.MIN_INFO == 6 and D30.MIN_LOO_INFO == 5
    assert D30.MAP_TOP == "q95" and D30.ADAPT_K == 2.0
    assert D30.GATE_STATS == ("zmax", "slope_max")
    assert D30.GATE_QS == (0.90, 0.95, 0.99)
    assert D30.GATE_STAT == "zmax" and D30.GATE_Q == 0.95
    assert D30.GATE_MODES == ("off", "block", "col")
    assert D30.COL_GATE_STATS == ("z2", "slope2")
    assert D30.COL_GATE_QS == (0.95, 0.97, 0.98, 0.99)
    assert D30.COL_Q == 0.95
    assert D30.SCREEN_STATS == ("old", "excl", "mean")
    assert D30.SCREEN_QS == (0.70, 0.75, 0.80, 0.85, 0.90)
    assert D30.SCREEN_STAT == "excl" and D30.SCREEN_Q == 0.75
    assert D30.SCREEN_MODES == ("sticky", "look")
    assert D30.DRIFT_MARGIN == 0.001 and D30._HI_OBF is D26._HI_OBF
    assert D30.SWEEP_SCNS == ("G1", "G2", "B1", "B4")
    assert D30.SWEEP_SIGMAS == (0.30, 0.45)
    # 위임 대상은 모두 #29 규칙 안에 있다
    assert set(D30.DELEGATED) <= set(D29.ALL_METHODS)
    # 새 규칙 spec 은 위임 대상이 아닌 규칙과 1:1
    assert set(D30.METHOD_SPEC) == set(D30.ALL_METHODS) - set(D30.DELEGATED)
    assert set(D30.DELEGATED) & set(D30.ALL_METHODS) == {
        m for m in D30.ALL_METHODS if m not in D30.METHOD_SPEC
    }


def test_conditional_specs_match_the_claims() -> None:
    s = D30.METHOD_SPEC
    assert s["EB_X_ACGR"]["screen"] == "old" and s["EB_X_ACGR"]["screen_q"] == 0.80
    assert s["EB_X_ACGR"]["gate"] == "zmax" and s["EB_X_ACGR"]["gate_q"] == 0.95
    assert s["EB_X_ACGR"]["gate_mode"] == "off"
    rec = s["EB_X_ACDGC"]
    assert rec["screen"] == "excl" and rec["screen_q"] == 0.75
    assert rec["gate_mode"] == "col" and rec["col_stat"] == "z2"
    assert rec["col_q"] == 0.95 and rec["screen_mode"] == "sticky"
    assert s["EB_X_ACGH"]["gate_mode"] == "block"
    assert s["EB_X_ACGR_B"]["gate"] == "slope_max"
    assert s["EB_X_ACGR_S"]["gate_q"] == 0.99
    assert s["EB_X_ACGC"]["col_q"] == 0.99 and s["EB_X_ACGC_Q95"]["col_q"] == 0.95
    assert s["EB_X_ACG_NS"]["screen_mode"] == "look"
    assert s["EB_X_ACDG"]["screen"] == "excl" and "gate_mode" not in s["EB_X_ACDG"]
    assert s["EB_X_ACDGR"]["screen"] == "mean"
    assert s["EB_X_ACDGC_Q97"]["col_q"] == 0.97 and s["EB_X_ACDGC_Q99"]["col_q"] == 0.99
    for m in ("EB_X_LG2", "EB_X_AM", "EB_X_ACM", "EB_2S"):
        assert m not in D30.METHOD_SPEC  # #29 모듈로 위임


# ── 2. 램프 서명 · 스크린 통계 ────────────────────────────────────────────────
def test_zmax_is_the_max_over_info_columns(fitted) -> None:
    h, _ = OG.simulate_scenario("B4", 200, np.random.default_rng(101))
    cache: dict = {}
    z = D30.zmax_arrays(h, 5, cache)
    z2 = D30.cond_z2_arrays(h, 5, cache)
    assert z.shape == (200,)
    assert z2.shape == (200, 12)
    fin = np.isfinite(z2)
    expect = np.where(fin.any(axis=1), np.where(fin, z2, 0.0).max(axis=1), 0.0)
    assert np.allclose(z, expect)
    assert float(z.min()) >= 0.0


def test_slope_statistics_relations(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(102))
    cache: dict = {}
    s2 = D30.slope_sq_arrays(h, 4, cache)
    assert s2.shape == (150, 12) and float(s2.min()) >= 0.0
    smax = D30.slope_max_arrays(h, 4, cache)
    sexcl = D30.slope_excl_arrays(h, 4, cache)
    smean = D30.slope_mean_arrays(h, 4, cache)
    assert np.allclose(smax, s2.max(axis=1))
    assert np.allclose(sexcl, (s2.sum(axis=1) - s2.max(axis=1)) / (D30.M_FULL - 1))
    assert np.allclose(smean, s2.mean(axis=1))
    assert np.all(sexcl <= smax + 1e-12)
    assert np.all(smean <= np.maximum(smax, sexcl) + 1e-12)


def test_gate_and_screen_stat_arrays_reject_unknown(fitted) -> None:
    h, _ = OG.simulate_scenario("G1", 50, np.random.default_rng(103))
    with pytest.raises(ValueError):
        D30.gate_stat_arrays(h, 3, "nope", {})
    with pytest.raises(ValueError):
        D30.screen_stat_arrays(h, 3, "nope", {})
    with pytest.raises(ValueError):
        D30.col_stat_arrays(h, 3, "nope", {})
    assert D30.gate_stat_arrays(h, 3, "slope_max", {}).shape == (50,)
    assert D30.col_stat_arrays(h, 3, "z2", {}).shape == (50, 12)


def test_calibrate_gate_quantiles_are_monotone(fitted) -> None:
    gthr = fitted[9]
    for i in range(D30.MIN_LOOK, len(D30.LOOKS)):
        zr = gthr["zmax"][i]
        assert zr["q50"] <= zr["q90"] <= zr["q95"] <= zr["q99"]
        sr = gthr["slope_max"][i]
        assert sr["q50"] <= sr["q90"] <= sr["q95"] <= sr["q99"]
        assert zr["n_stable"] > 0 and zr["n"] == D30.LOOKS[i]


def test_calibrate_screens_quantiles_are_monotone(fitted) -> None:
    sthr = fitted[10]
    qs = D30.SCREEN_QS
    for name in D30.SCREEN_STATS:
        for i in range(D30.MIN_LOOK, len(D30.LOOKS)):
            seq = [sthr[name][q][i] for q in qs]
            assert all(a <= b for a, b in zip(seq, seq[1:], strict=False))
    for name in ("col_z2", "col_slope2"):
        for i in range(D30.MIN_LOOK, len(D30.LOOKS)):
            seq = [sthr[name][q][i] for q in D30.COL_GATE_QS]
            assert all(a <= b for a, b in zip(seq, seq[1:], strict=False))


def test_gate_flag_and_screen_flag_shapes_and_rates(fitted) -> None:
    gthr, sthr = fitted[9], fitted[10]
    h, _ = OG.simulate_scenario("G1", 300, np.random.default_rng(104))
    cache: dict = {}
    g = D30.gate_flag_arrays(h, 5, "zmax", 0.95, gthr, cache)
    s = D30.screen_flag_arrays(h, 5, "excl", 0.75, sthr, cache)
    assert g.dtype == bool and g.shape == (300,)
    assert s.dtype == bool and s.shape == (300,)
    assert 0.0 < float(g.mean()) < 0.5
    assert 0.0 < float(s.mean()) < 0.5
    zero = D30.gate_flag_arrays(h, 0, "zmax", 0.95, gthr, cache)
    assert not zero.any()
    assert not D30.screen_flag_arrays(h, 0, "excl", 0.75, sthr, cache).any()
    hot = D30.col_gate_arrays(h, 5, "z2", 0.95, sthr, cache)
    assert hot.dtype == bool and hot.shape == (300, 12)
    assert 0.0 < float(hot.mean()) < 0.25
    # look 5 의 zmax 문턱은 col_z2 q0.95 문턱보다 크다 (최댓값 vs 열 하나)
    assert gthr["zmax"][5]["q95"] > sthr["col_z2"][0.95][5]


# ── 3. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_guard_rules_fields_and_bounds(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(105))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in ("EB_X_AC", "EB_X_ACG", "EB_X_ACGR", "EB_X_ACDGC", "EB_X_ACGC",
              "EB_X_ACDG", "EB_X_ACGH", "EB_X_ACDGR"):
        r = D30.evaluate_method(h, m, nm, bm, *a, cache={})
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D30.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])
        if "screen_any_pct" in r:
            assert r["screen_any_pct"] <= 100.0
    r_ac = D30.evaluate_method(h, "EB_X_AC", nm, bm, *a, cache={})
    r_dgc = D30.evaluate_method(h, "EB_X_ACDGC", nm, bm, *a, cache={})
    assert r_dgc["p_block"] <= r_ac["p_block"]
    assert r_dgc["mean_runs"] >= r_ac["mean_runs"]


def test_col_gate_leaves_the_ramp_culprit_alone(fitted) -> None:
    h, _ = OG.simulate_scenario("B4", 400, np.random.default_rng(106))
    nm, bm = OG._masks("B4")
    no_gate = dict(screen="excl", screen_q=0.75, screen_mode="sticky", gate_mode="none")
    col = dict(screen="excl", screen_q=0.75, screen_mode="sticky", gate_mode="col",
               col_stat="z2", col_q=0.95)
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr = fitted
    r0 = D30._evaluate_guard(
        h, no_gate, nm, bm, eb20, ebx, tbl, loo_thr, gthr, sthr, {}
    )
    r1 = D30._evaluate_guard(h, col, nm, bm, eb20, ebx, tbl, loo_thr, gthr, sthr, {})
    assert r1["power_any"] >= r0["power_any"]
    assert r1["guard_stream_pct"] <= r0["guard_stream_pct"] + 1e-9


def test_gate_off_blocks_guard_when_ramp_signature_seen(fitted) -> None:
    h, _ = OG.simulate_scenario("B4", 400, np.random.default_rng(107))
    nm, bm = OG._masks("B4")
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr = fitted
    plain = dict(screen="old", screen_q=0.80, screen_mode="sticky", gate_mode="none")
    gate_off = dict(screen="old", screen_q=0.80, screen_mode="sticky", gate="zmax",
                    gate_q=0.95, gate_mode="off")
    r_plain = D30._evaluate_guard(
        h, plain, nm, bm, eb20, ebx, tbl, loo_thr, gthr, sthr, {}
    )
    r_gate = D30._evaluate_guard(
        h, gate_off, nm, bm, eb20, ebx, tbl, loo_thr, gthr, sthr, {}
    )
    assert r_gate["guard_stream_pct"] <= r_plain["guard_stream_pct"]
    assert r_gate["power_any"] >= r_plain["power_any"]
    assert r_gate["drift_post_stream_pct"] > 0.0


def test_delegated_rule_matches_day29(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr = fitted
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(108))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r30 = D30.evaluate_method(
        h, "EB_X_AC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {},
        pd_pars, gthr, sthr, {},
    )
    r29 = D29.evaluate_method(
        h, "EB_X_AC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {},
        pd_pars, {},
    )
    assert abs(r30["p_block"] - r29["p_block"]) < 1e-9
    assert abs(r30["mean_runs"] - r29["mean_runs"]) < 1e-9


def test_evaluate_power_and_wrong_reason_with_bad_metric(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(109))
    nm, bm = OG._masks("B1")
    r = D30.evaluate_method(h, "EB_X_ACDGC", nm, bm, *a, cache={})
    assert 0.0 <= r["power_any"] <= 100.0
    assert 0.0 <= r["miss_pct"] <= 100.0
    assert r["power_any"] + r["miss_pct"] == pytest.approx(100.0)
    assert r["wrong_reason"] >= 0.0 and r["fdr"] >= 0.0


# ── 4. 진단 · 스윕 ───────────────────────────────────────────────────────────
def test_guard_profile_keys(fitted) -> None:
    gthr, sthr = fitted[9], fitted[10]
    g2, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(110))
    b4, _ = OG.simulate_scenario("B4", 200, np.random.default_rng(111))
    prof = D30.guard_profile({"G2": g2, "B4": b4}, gthr, sthr)
    for p in prof.values():
        assert 0.0 <= p["gate_seen_pct"] <= 100.0
        assert 0.0 <= p["screen_sticky_pct"] <= 100.0
        assert 0.0 <= p["col_hot_pct"] <= 100.0
        assert set(p["gate_by_look"]) == set(range(D30.MIN_LOOK, len(D30.LOOKS)))
        assert set(p["screen_by_look"]) == set(range(D30.MIN_LOOK, len(D30.LOOKS)))
    assert prof["G2"]["screen_sticky_pct"] > prof["B4"]["screen_sticky_pct"]


def test_drift_hist_at_matches_the_sweep_seed() -> None:
    a = D30.drift_hist_at(0.30, 60)
    groups = [(tuple(range(D30.M_FULL)), D30.THETA)]
    b, _ = OG.simulate_drift(
        groups, 0.30, D30.DRIFT_PHI, 60, np.random.default_rng(D30.SEED_BASE + 1000 + 5)
    )
    for x, y in zip(a, b, strict=False):
        assert np.array_equal(x, y)


def test_run_guard_sweeps_shape(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_g = D30.SWEEP_SCNS, D30.SWEEP_SIGMAS
    try:
        D30.SWEEP_SCNS = ("G2", "B4")
        D30.SWEEP_SIGMAS = (0.30,)
        hists = {"G2": None, "B4": None}
        for k, scn in enumerate(("G2", "B4")):
            h = OG.simulate_scenario(scn, 80, np.random.default_rng(120 + k))[0]
            hists[scn] = h
        out = D30.run_guard_sweeps(80, tables, gthr, sthr, hists)
    finally:
        D30.SWEEP_SCNS, D30.SWEEP_SIGMAS = orig_s, orig_g
    assert out["scenarios"] == ["G2", "B4"] and out["sigmas"] == [0.3]
    assert len(out["col_q"]) == len(D30.COL_GATE_QS) + 1  # + no_col_gate
    assert len(out["screen_q"]) == len(D30.SCREEN_QS)
    assert len(out["screen_stat"]) == len(D30.SCREEN_STATS)
    assert len(out["stream_gate"]) == len(D30.GATE_QS) + 1  # + slope_max
    assert len(out["gate_mode"]) == 4
    for group in ("col_q", "screen_q", "screen_stat", "stream_gate", "gate_mode"):
        for row in out[group]:
            for k in ("G2", "B4", "S30"):
                assert 0.0 <= row[k] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D30.SCENARIO_ORDER:
        good = D30.SCENARIOS[s]["good"]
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
    r = D30.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D30.N_MAX))


# ── 5. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D30.ALL_METHODS
    grid = {}
    for s in D30.SCENARIO_ORDER:
        good = D30.SCENARIOS[s]["good"]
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
        scenario_order=D30.SCENARIO_ORDER,
        methods=list(D30.METHODS),
        extra_methods=list(D30.EXTRA_METHODS),
    )


def test_gate30_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G30.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D30.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G30.RECOMMENDED == ("EB_X_ACDGC",)
    assert G30.STANDING == ("EB_X_DS",)
    assert G30.NEW_RULES == ("EB_X_ACGR", "EB_X_ACDGC")
    assert len(ev["criteria"]) == 8


def test_gate30_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G30.metrics_for(rep, "EB_X_ACDGC")
    assert set(met) == set(G30.CRIT_KEYS)
    assert len(G30.IID_KEYS) == 3 and len(G30.NONSTATIONARY_KEYS) == 5


def test_gate30_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G30.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate30_and_earlier_gates_share_the_same_criteria_limits() -> None:
    lim30 = {c[0]: (c[1], c[2], c[3]) for c in G30.CRITERIA}
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    lim28 = {c[0]: (c[1], c[2], c[3]) for c in G28.CRITERIA}
    lim27 = {c[0]: (c[1], c[2], c[3]) for c in G27.CRITERIA}
    assert lim30 == lim29 == lim28 == lim27
