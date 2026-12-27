"""무선 FW QA #32 — 후보 열 자기 시간 산포 조용 조건 테스트."""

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
from experiments.wireless.day31 import gate31 as G31
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day32 import gate32 as G32
from experiments.wireless.day32 import self_dispersion as D32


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
    level_thr = D31.calibrate_level(cal, n_stable)
    bg_thr = D31.calibrate_bg(cal, n_stable)
    own_thr = D32.calibrate_own(cal, n_stable)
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
        level_thr,
        bg_thr,
        own_thr,
    )


def _args(t):
    """fitted 14-tuple → evaluate_method 의 tables 뒤 위치 인자."""
    (
        eb20,
        ebx,
        _,
        thr_mean,
        thr_sc,
        thr_old,
        loo_thr,
        pd_pars,
        tbl,
        gthr,
        sthr,
        lthr,
        bthr,
        othr,
    ) = t
    return (
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        {},
        pd_pars,
        gthr,
        sthr,
        lthr,
        bthr,
        othr,
    )


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day31_contract() -> None:
    assert D32.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D32.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D32.M_FULL == 12 and D32.N_MAX == 765 and D32.THETA_OK == 2.0
    assert len(D32.SCENARIO_ORDER) == 9 and len(D32.GOOD_SCENARIOS) == 4
    assert D32.METHODS == (
        "OBF",
        "KD15",
        "EB_X",
        "EB_X_DS",
        "EB_X_AC",
        "EB_X_ACDGC",
        "EB_X_ACDGLR",
        "EB_X_ACDGLRS",
    )
    assert len(D32.METHODS) == 8 and len(D32.EXTRA_METHODS) == 15
    assert set(D32.ALL_METHODS) == set(D32.METHODS) | set(D32.EXTRA_METHODS)
    assert len(set(D32.ALL_METHODS)) == len(D32.ALL_METHODS)
    for m in D32.ALL_METHODS:
        assert m in D32.METHOD_LABELS and m in D32.METHOD_ERROR
    assert D32.MIN_LOOK == 2 and D32.MAP_TOP == "q95" and D32.ADAPT_K == 2.0
    assert D32.LV_SMOOTH == 0.5 and D32.LEVEL_Q == "q99"
    assert D32.OWN_Q == "q95" and D32.BG_QUIET_Q == "q95"
    assert D32.OWN_QLABELS == ("q50", "q75", "q90", "q95", "q99")
    assert D32.BG_QUIET_QLABELS == ("q50", "q75", "q90", "q95", "q99")
    assert D32.BG_LEVEL == 0.010 and D32.BG_LEVELS == (0.0075, 0.010, 0.0125, 0.015)
    assert D32.LEVEL_QLABELS == ("q90", "q95", "q99", "q995", "q999")
    assert D32.LEVEL_MODES == ("guard", "reset")
    assert D32._HI_OBF is D31._HI_OBF and D32._HI_FIXED is D31._HI_FIXED
    assert D32.SWEEP_SCNS == ("G1", "G2", "G3", "B1", "B4")
    assert D32.SWEEP_SIGMAS == (0.30, 0.45)
    # 위임: #18~#29 → #29 모듈, #30 → #30, #31 → #31
    assert set(D32.DELEGATED_29) <= set(D29.ALL_METHODS)
    assert set(D32.DELEGATED_30) <= set(D30.METHOD_SPEC)
    assert set(D32.DELEGATED_31) <= set(D31.METHOD_SPEC)
    assert set(D32.DELEGATED_29) & set(D32.DELEGATED_30) == set()
    assert set(D32.DELEGATED_30) & set(D32.DELEGATED_31) == set()
    assert set(D32.METHOD_SPEC) == set(D32.ALL_METHODS) - set(D32.DELEGATED)
    assert set(D32.DELEGATED) & set(D32.ALL_METHODS) == {
        m for m in D32.ALL_METHODS if m not in D32.METHOD_SPEC
    }
    assert {"OBF", "KD15", "EB_X", "EB_X_DS", "EB_X_AC", "EB_X_ACG"} <= set(
        D32.DELEGATED_29
    )
    assert {"EB_X_ACDGC", "EB_X_ACGR"} <= set(D32.DELEGATED_30)
    assert {"EB_X_ACDGLR", "EB_X_ACDGL"} <= set(D32.DELEGATED_31)
    assert "EB_X_ACDGLRS" in D32.METHOD_SPEC


def test_self_specs_match_the_claims() -> None:
    s = D32.METHOD_SPEC
    rec = s["EB_X_ACDGLRS"]
    assert rec["level_mode"] == "reset" and rec["level_q"] == "q99"
    assert rec["own_q"] == "q95" and rec["quiet_q"] == "q95"
    assert rec["bg_level"] == 0.010
    assert s["EB_X_ACDGLRS_Q75"]["own_q"] == "q75"
    assert s["EB_X_ACDGLRS_Q90"]["own_q"] == "q90"
    assert s["EB_X_ACDGLRS_Q99"]["own_q"] == "q99"
    assert s["EB_X_ACDGLRS_NOOWN"]["own_q"] is None
    assert s["EB_X_ACDGLRS_BQ90"]["quiet_q"] == "q90"
    assert s["EB_X_ACDGLRS_BQ99"]["quiet_q"] == "q99"
    assert s["EB_X_ACDGLRS_NQ"]["quiet_q"] is None
    ng = s["EB_X_ACDGLRS_NG"]
    assert ng["quiet_q"] is None and ng["bg_level"] == 0.0
    assert s["EB_X_ACDGLRS_B75"]["bg_level"] == 0.0075
    assert s["EB_X_ACDGLRS_B125"]["bg_level"] == 0.0125
    assert s["EB_X_ACDGLRS_L90"]["level_q"] == "q90"
    assert s["EB_X_ACDGLRS_GUARD"]["level_mode"] == "guard"
    for m, spec in s.items():
        assert spec["level_mode"] in D32.LEVEL_MODES
        assert spec["level_q"] in D32.QLABEL
        if spec["own_q"] is not None:
            assert spec["own_q"] in D32.QLABEL
        if spec["quiet_q"] is not None:
            assert spec["quiet_q"] in D32.QLABEL
        assert m in D32.EXTRA_METHODS or m == "EB_X_ACDGLRS"


# ── 2. 자기 시간 산포 통계 ───────────────────────────────────────────────────
def test_own_phi_is_pearson_over_intervals(fitted) -> None:
    h, _ = OG.simulate_scenario("G1", 120, np.random.default_rng(301))
    cache: dict = {}
    phi = D32.own_phi_arrays(h, 5, cache)
    assert phi.shape == (120, 12) and np.all(np.isfinite(phi))
    assert float(phi.min()) >= 1e-12
    X2 = SP22.per_metric_x2(h, 5)
    assert np.allclose(phi, np.maximum(X2 / 5, 1e-12))
    lg = D32.own_log_arrays(h, 5, cache)
    assert np.allclose(lg, np.log(phi))
    # 같은 열람은 캐시에서 같은 배열
    assert D32.own_phi_arrays(h, 5, cache) is phi
    assert D32.own_log_arrays(h, 5, cache) is lg


def test_own_log_rises_when_failures_cluster_in_time() -> None:
    h, _ = OG.simulate_scenario("G1", 150, np.random.default_rng(302))
    i = 5
    K = h[i][:, 3].copy()
    h2 = [x.copy() for x in h]
    # 첫 구간(런 10개)에만 실패를 몰아넣는다 — 나머지 구간 증분 0
    for j in range(i + 1):
        h2[j][:, 3] = K
    before = D32.own_log_arrays(h, i, {})[:, 3]
    after = D32.own_log_arrays(h2, i, {})[:, 3]
    has = K > 0
    assert int(has.sum()) > 10
    assert float(after[has].mean()) > float(before[has].mean()) + 0.5
    # K=0 인 열은 움직이지 않는다
    assert np.allclose(after[~has], before[~has])


def test_calibrate_own_quantiles_are_monotone(fitted) -> None:
    othr = fitted[13]
    assert set(othr) == set(range(D32.MIN_LOOK, len(D32.LOOKS)))
    for _, rec in othr.items():
        seq = [rec[q] for q in D32.OWN_QLABELS]
        assert all(a <= b for a, b in zip(seq, seq[1:], strict=False))
        assert rec["n"] == float(D32.LOOKS[_]) and rec["n_stable"] > 0
        assert np.isfinite(rec["q50"]) and rec["q99"] < 5.0


def test_level_accept_subset_of_raw_and_matches_day31_without_own(fitted) -> None:
    lthr, bthr, othr = fitted[11], fitted[12], fitted[13]
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(303))
    cache: dict = {}
    sp = D32.METHOD_SPEC["EB_X_ACDGLRS"]
    raw, acc = D32.level_accept_arrays(h, 4, sp, lthr, bthr, othr, cache)
    assert raw.dtype == bool and acc.dtype == bool
    assert raw.shape == acc.shape == (300, 12)
    assert not (acc & ~raw).any()
    # 자기 조건을 끄면 #31 의 배경 조용(q0.95)과 같다
    noown = D32.METHOD_SPEC["EB_X_ACDGLRS_NOOWN"]
    _, acc_no = D32.level_accept_arrays(h, 4, noown, lthr, bthr, othr, cache)
    sp31 = dict(D31.METHOD_SPEC["EB_X_ACDGLR"])
    sp31["quiet_q"] = "q95"
    _, acc31 = D31.level_accept_arrays(h, 4, sp31, lthr, bthr, {})
    assert np.array_equal(acc_no, acc31)
    # 자기 조건은 부분집합이다
    assert not (acc & ~acc_no).any()
    lp = D32.own_log_arrays(h, 4, cache)
    assert np.array_equal(acc, acc_no & (lp <= float(othr[4]["q95"])))
    # 조건을 모두 끄면 acc == raw
    off = dict(sp)
    off.update(quiet_q=None, bg_level=0.0, own_q=None)
    raw2, acc2 = D32.level_accept_arrays(h, 4, off, lthr, bthr, othr, cache)
    assert np.array_equal(raw2, raw) and np.array_equal(acc2, raw2)
    # NG 는 자기 산포만 켜 둔 배경 조건 없음이다
    ng = D32.METHOD_SPEC["EB_X_ACDGLRS_NG"]
    raw3, acc3 = D32.level_accept_arrays(h, 4, ng, lthr, bthr, othr, cache)
    assert np.array_equal(raw3, raw)
    assert np.array_equal(acc3, raw & (lp <= float(othr[4]["q95"])))
    # 캐시 키가 spec 별로 갈린다
    assert len([k for k in cache if k[0] == "lvacc32"]) >= 3


def test_level_accept_raises_before_min_look() -> None:
    lthr = {i: {"q99": 0.0} for i in range(D32.MIN_LOOK, len(D32.LOOKS))}
    bthr = {
        i: {"yt_q95": 1e9, "yc_q95": 1e9}
        for i in range(D32.MIN_LOOK, len(D32.LOOKS))
    }
    othr = {i: {"q95": 1e9} for i in range(D32.MIN_LOOK, len(D32.LOOKS))}
    h, _ = OG.simulate_scenario("G1", 60, np.random.default_rng(304))
    sp = D32.METHOD_SPEC["EB_X_ACDGLRS"]
    with pytest.raises(KeyError):
        D32.level_accept_arrays(h, 1, sp, lthr, bthr, othr, {})


# ── 3. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_self_rules_fields_and_bounds(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("G2", 250, np.random.default_rng(305))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D32.METHOD_SPEC:
        r = D32.evaluate_method(h, m, nm, bm, *a, cache={})
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D32.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert 0.0 <= r["level_stream_pct"] <= 100.0
        assert 0.0 <= r["raw_stream_pct"] <= 100.0
        assert r["level_stream_pct"] <= r["raw_stream_pct"] + 1e-9
        assert 0.0 <= r["level_cell_pct"] <= 100.0
        assert 0.0 <= r["level_look_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_delegated_rules_match_days_30_and_31(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr) = fitted
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(306))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r32 = D32.evaluate_method(
        h, "EB_X_ACDGLR", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, othr, {},
    )
    r31 = D31.evaluate_method(
        h, "EB_X_ACDGLR", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, {},
    )
    assert abs(r32["p_block"] - r31["p_block"]) < 1e-9
    assert abs(r32["mean_runs"] - r31["mean_runs"]) < 1e-9
    r32c = D32.evaluate_method(
        h, "EB_X_ACDGC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, othr, {},
    )
    r30c = D30.evaluate_method(
        h, "EB_X_ACDGC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, {},
    )
    assert abs(r32c["p_block"] - r30c["p_block"]) < 1e-9


def test_self_condition_cuts_burst_acceptance_not_acute(fitted) -> None:
    a = _args(fitted)
    hg3, _ = OG.simulate_scenario("G3", 400, np.random.default_rng(307))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    g3_base = D32.evaluate_method(hg3, "EB_X_ACDGLRS_NOOWN", nm, bm, *a, cache={})
    g3_self = D32.evaluate_method(hg3, "EB_X_ACDGLRS", nm, bm, *a, cache={})
    assert g3_self["level_stream_pct"] < 0.6 * g3_base["level_stream_pct"]
    hb1, _ = OG.simulate_scenario("B1", 400, np.random.default_rng(308))
    nm1, bm1 = OG._masks("B1")
    b1_base = D32.evaluate_method(hb1, "EB_X_ACDGLRS_NOOWN", nm1, bm1, *a, cache={})
    b1_self = D32.evaluate_method(hb1, "EB_X_ACDGLRS", nm1, bm1, *a, cache={})
    assert b1_self["level_stream_pct"] >= 0.9 * b1_base["level_stream_pct"]
    assert b1_self["power_any"] >= 0.9 * b1_base["power_any"]


def test_reset_beats_guard_and_no_gate_raises_drift(fitted) -> None:
    a = _args(fitted)
    hg2, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(309))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    guard = D32.evaluate_method(hg2, "EB_X_ACDGLRS_GUARD", nm, bm, *a, cache={})
    reset = D32.evaluate_method(hg2, "EB_X_ACDGLRS", nm, bm, *a, cache={})
    nogate = D32.evaluate_method(hg2, "EB_X_ACDGLRS_NG", nm, bm, *a, cache={})
    assert guard["level_stream_pct"] == reset["level_stream_pct"]
    assert guard["p_block"] <= reset["p_block"] + 1e-9
    assert nogate["p_block"] > reset["p_block"]
    hb1, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(310))
    nm1, bm1 = OG._masks("B1")
    lo = D32.evaluate_method(hb1, "EB_X_ACDGLRS_Q75", nm1, bm1, *a, cache={})
    hi = D32.evaluate_method(hb1, "EB_X_ACDGLRS", nm1, bm1, *a, cache={})
    assert hi["level_stream_pct"] >= lo["level_stream_pct"]
    assert hi["power_any"] >= lo["power_any"] - 1e-9


def test_evaluate_power_and_wrong_reason_with_bad_metric(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(311))
    nm, bm = OG._masks("B1")
    r = D32.evaluate_method(h, "EB_X_ACDGLRS", nm, bm, *a, cache={})
    assert 0.0 <= r["power_any"] <= 100.0
    assert 0.0 <= r["miss_pct"] <= 100.0
    assert r["power_any"] + r["miss_pct"] == pytest.approx(100.0)
    assert r["wrong_reason"] >= 0.0 and r["fdr"] >= 0.0


# ── 4. 진단 · 스윕 ───────────────────────────────────────────────────────────
def test_own_profile_keys_and_bounds(fitted) -> None:
    lthr, bthr, othr = fitted[11], fitted[12], fitted[13]
    g2, _ = OG.simulate_scenario("G2", 120, np.random.default_rng(312))
    g3, _ = OG.simulate_scenario("G3", 120, np.random.default_rng(313))
    prof = D32.own_profile({"G2": g2, "G3": g3}, lthr, bthr, othr)
    for p in prof.values():
        for k in (
            "raw_stream_pct",
            "bg_stream_pct",
            "acc_stream_pct",
            "acc_cell_pct",
        ):
            assert 0.0 <= p[k] <= 100.0
        assert p["acc_stream_pct"] <= p["bg_stream_pct"] + 1e-9
        assert p["bg_stream_pct"] <= p["raw_stream_pct"] + 1e-9
        assert set(p["acc_by_look"]) == set(range(D32.MIN_LOOK, len(D32.LOOKS)))
        assert set(p["bg_by_look"]) == set(range(D32.MIN_LOOK, len(D32.LOOKS)))
        for k in p["acc_by_look"]:
            assert p["acc_by_look"][k] <= p["bg_by_look"][k] + 1e-9
            assert p["bg_by_look"][k] <= p["raw_by_look"][k] + 1e-9
    # 버스트 스트림은 자기 조건이 크게 깎고, 드리프트는 배경이 먼저 깎는다
    assert prof["G3"]["raw_stream_pct"] > prof["G3"]["acc_stream_pct"]
    assert prof["G3"]["bg_stream_pct"] > 2.0 * prof["G3"]["acc_stream_pct"]


def test_drift_hist_at_matches_the_sweep_seed() -> None:
    a = D32.drift_hist_at(0.30, 60)
    groups = [(tuple(range(D32.M_FULL)), D32.THETA)]
    b, _ = OG.simulate_drift(
        groups, 0.30, D32.DRIFT_PHI, 60, np.random.default_rng(D32.SEED_BASE + 1000 + 5)
    )
    for x, y in zip(a, b, strict=False):
        assert np.array_equal(x, y)


def test_run_own_sweeps_shape(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr) = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_g = D32.SWEEP_SCNS, D32.SWEEP_SIGMAS
    try:
        D32.SWEEP_SCNS = ("G2", "G3")
        D32.SWEEP_SIGMAS = (0.30,)
        hists = {}
        for k, scn in enumerate(("G2", "G3")):
            rng = np.random.default_rng(130 + k)
            hists[scn] = OG.simulate_scenario(scn, 60, rng)[0]
        out = D32.run_own_sweeps(
            60, tables, gthr, sthr, lthr, bthr, othr, hists, groups=("own_q", "bg_q")
        )
    finally:
        D32.SWEEP_SCNS, D32.SWEEP_SIGMAS = orig_s, orig_g
    assert out["scenarios"] == ["G2", "G3"] and out["sigmas"] == [0.3]
    assert set(out) == {"scenarios", "sigmas", "own_q", "bg_q"}
    assert len(out["own_q"]) == len(D32.OWN_QLABELS) + 1
    assert len(out["bg_q"]) == len(D32.BG_QUIET_QLABELS) + 1
    assert [r["label"] for r in out["own_q"]][0] == "own_q50"
    assert out["own_q"][-1]["label"] == "no_own"
    assert out["own_q"][-1]["spec"]["own_q"] is None
    assert out["bg_q"][-1]["label"] == "no_bg_time"
    for group in ("own_q", "bg_q"):
        for row in out[group]:
            assert "label" in row and "spec" in row
            for k in ("G2", "G3", "S30", "G2_lv", "G3_lv"):
                assert 0.0 <= row[k] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D32.SCENARIO_ORDER:
        good = D32.SCENARIOS[s]["good"]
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
    r = D32.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D32.N_MAX))


# ── 5. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D32.ALL_METHODS
    grid = {}
    for s in D32.SCENARIO_ORDER:
        good = D32.SCENARIOS[s]["good"]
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
                    level_stream_pct=0.0,
                    raw_stream_pct=0.0,
                    level_cell_pct=0.0,
                    level_look_pct=0.0,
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
        scenario_order=D32.SCENARIO_ORDER,
        methods=list(D32.METHODS),
        extra_methods=list(D32.EXTRA_METHODS),
    )


def test_gate32_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G32.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D32.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G32.RECOMMENDED == ("EB_X_ACDGLRS",)
    assert G32.STANDING == ("EB_X_ACDGLR",)
    assert G32.NEW_RULES == ("EB_X_ACDGLRS",)
    assert len(ev["criteria"]) == 8


def test_gate32_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G32.metrics_for(rep, "EB_X_ACDGLRS")
    assert set(met) == set(G32.CRIT_KEYS)
    assert len(G32.IID_KEYS) == 3 and len(G32.NONSTATIONARY_KEYS) == 5


def test_gate32_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G32.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate32_and_day31_share_the_same_criteria_limits() -> None:
    lim32 = {c[0]: (c[1], c[2], c[3]) for c in G32.CRITERIA}
    lim31 = {c[0]: (c[1], c[2], c[3]) for c in G31.CRITERIA}
    lim30 = {c[0]: (c[1], c[2], c[3]) for c in G30.CRITERIA}
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    lim28 = {c[0]: (c[1], c[2], c[3]) for c in G28.CRITERIA}
    lim27 = {c[0]: (c[1], c[2], c[3]) for c in G27.CRITERIA}
    assert lim32 == lim31 == lim30 == lim29 == lim28 == lim27
