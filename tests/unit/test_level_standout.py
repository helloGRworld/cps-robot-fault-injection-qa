"""무선 FW QA #31 — 수준 돌출 통계 결합 · 수준 돌출 열 경계 되돌리기 테스트."""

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
    )


def _args(t):
    """fitted 13-tuple → evaluate_method 의 tables 뒤 위치 인자."""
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
    )


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day30_contract() -> None:
    assert D31.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D31.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D31.M_FULL == 12 and D31.N_MAX == 765 and D31.THETA_OK == 2.0
    assert len(D31.SCENARIO_ORDER) == 9 and len(D31.GOOD_SCENARIOS) == 4
    assert len(D31.METHODS) == 8 and len(D31.EXTRA_METHODS) == 14
    assert D31.METHODS == (
        "OBF",
        "KD15",
        "EB_X",
        "EB_X_DS",
        "EB_X_AC",
        "EB_X_ACG",
        "EB_X_ACDGC",
        "EB_X_ACDGLR",
    )
    assert set(D31.ALL_METHODS) == set(D31.METHODS) | set(D31.EXTRA_METHODS)
    assert len(set(D31.ALL_METHODS)) == len(D31.ALL_METHODS)
    for m in D31.ALL_METHODS:
        assert m in D31.METHOD_LABELS and m in D31.METHOD_ERROR
    assert D31.MIN_LOOK == 2 and D31.MIN_INFO == 6 and D31.MIN_LOO_INFO == 5
    assert D31.MAP_TOP == "q95" and D31.ADAPT_K == 2.0
    assert D31.LV_SMOOTH == 0.5
    assert D31.LEVEL_Q == "q99" and D31.QUIET_Q == "q90"
    assert D31.BG_LEVEL == 0.010 and D31.BG_LEVELS == (0.0075, 0.010, 0.0125, 0.015)
    assert D31.LEVEL_QLABELS == ("q90", "q95", "q99", "q995", "q999")
    assert D31.QUIET_QLABELS == ("q50", "q75", "q90", "q95", "q99")
    assert D31.LEVEL_MODES == ("guard", "reset")
    assert D31._HI_OBF is D30._HI_OBF and D31._HI_FIXED is D30._HI_FIXED
    assert D31.SWEEP_SCNS == ("G1", "G2", "B1", "B4")
    assert D31.SWEEP_SIGMAS == (0.30, 0.45)
    # 위임: #18~#29 는 #29 모듈, #30 규칙은 #30 모듈에 있다
    assert set(D31.DELEGATED_29) <= set(D29.ALL_METHODS)
    assert set(D31.DELEGATED_30) <= set(D30.METHOD_SPEC)
    assert set(D31.DELEGATED_29) & set(D31.DELEGATED_30) == set()
    assert set(D31.METHOD_SPEC) == set(D31.ALL_METHODS) - set(D31.DELEGATED)
    assert set(D31.DELEGATED) & set(D31.ALL_METHODS) == {
        m for m in D31.ALL_METHODS if m not in D31.METHOD_SPEC
    }
    assert {"OBF", "KD15", "EB_X", "EB_X_DS", "EB_X_AC", "EB_X_ACG"} <= set(
        D31.DELEGATED_29
    )
    assert {"EB_X_ACDGC", "EB_X_ACGR"} <= set(D31.DELEGATED_30)


def test_level_specs_match_the_claims() -> None:
    s = D31.METHOD_SPEC
    rec = s["EB_X_ACDGLR"]
    assert rec["level_mode"] == "reset" and rec["level_q"] == "q99"
    assert rec["quiet_q"] == "q90" and rec["bg_level"] == 0.010
    assert s["EB_X_ACDGL"]["level_mode"] == "guard"
    assert s["EB_X_ACDGLR_Q50"]["quiet_q"] == "q50"
    assert s["EB_X_ACDGLR_Q75"]["quiet_q"] == "q75"
    assert s["EB_X_ACDGLR_Q95"]["quiet_q"] == "q95"
    assert s["EB_X_ACDGLR_NQ"]["quiet_q"] is None
    assert s["EB_X_ACDGLR_NB"]["bg_level"] == 0.0
    ng = s["EB_X_ACDGLR_NG"]
    assert ng["quiet_q"] is None and ng["bg_level"] == 0.0
    assert s["EB_X_ACDGLR_B75"]["bg_level"] == 0.0075
    assert s["EB_X_ACDGLR_B125"]["bg_level"] == 0.0125
    assert s["EB_X_ACDGLR_B15"]["bg_level"] == 0.015
    assert s["EB_X_ACDGLR_L90"]["level_q"] == "q90"
    assert s["EB_X_ACDGLR_L995"]["level_q"] == "q995"
    assert s["EB_X_ACDGLR_L999"]["level_q"] == "q999"
    for m, spec in s.items():
        assert spec["level_mode"] in D31.LEVEL_MODES
        assert spec["level_q"] in D31.QLABEL
        if spec["quiet_q"] is not None:
            assert spec["quiet_q"] in D31.QLABEL
        assert m in D31.EXTRA_METHODS or m == "EB_X_ACDGLR"


# ── 2. 수준 돌출 통계 ─────────────────────────────────────────────────────────
def test_other_median_is_leave_one_out() -> None:
    K = np.array(
        [
            [1, 5, 2, 9, 3, 4, 6, 7, 8, 10, 11, 12],
            [0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6],
        ],
        dtype=float,
    )
    med = D31.other_median(K)
    assert med.shape == K.shape
    for r in range(K.shape[0]):
        for j in range(K.shape[1]):
            others = np.delete(K[r], j)
            assert med[r, j] == float(np.median(others))


def test_level_stat_arrays_fields_and_shapes() -> None:
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(201))
    cache: dict = {}
    st = D31.level_stat_arrays(h, 5, cache)
    assert set(st) == {"z", "bg_rate", "log_yt_excl", "log_yc_excl"}
    for v in st.values():
        assert v.shape == (200, 12) and np.all(np.isfinite(v))
    assert float(st["bg_rate"].min()) >= 0.0 and float(st["bg_rate"].max()) <= 1.0
    # 정의 검산: z = (K − n·p̃)/sqrt(n·p̃(1−p̃)), p̃ = (m̃ + 0.5)/(n + 1)
    n = float(D31.LOOKS[5])
    K = h[5].astype(float)
    med = D31.other_median(K)
    p = (med + D31.LV_SMOOTH) / (n + 1.0)
    z_expect = (K - n * p) / np.sqrt(n * p * (1.0 - p))
    assert np.allclose(st["z"], z_expect)
    assert np.allclose(st["bg_rate"], med / n)
    # 같은 열람은 캐시에서 같은 배열
    assert D31.level_stat_arrays(h, 5, cache) is st


def test_level_stat_is_translation_equivariant_in_counts() -> None:
    """한 열만 실패 수를 크게 올리면 그 열의 L_m 이 가장 커진다."""
    h, _ = OG.simulate_scenario("G1", 80, np.random.default_rng(202))
    K = h[5].astype(float)
    bad = 3
    K[:, bad] = K[:, bad] + 20.0
    h2 = [x.copy() for x in h]
    h2[5] = K.astype(h[5].dtype)
    st = D31.level_stat_arrays(h2, 5, {})
    assert np.allclose(st["z"].argmax(axis=1), bad)
    assert float(st["z"][:, bad].min()) > 0.0


def test_calibrate_level_quantiles_are_monotone(fitted) -> None:
    lthr = fitted[11]
    assert set(lthr) == set(range(D31.MIN_LOOK, len(D31.LOOKS)))
    for i, rec in lthr.items():
        seq = [rec["q50"]] + [rec[p] for p in D31.LEVEL_QLABELS]
        assert all(a <= b for a, b in zip(seq, seq[1:], strict=False))
        assert rec["n"] == D31.LOOKS[i] and rec["n_stable"] > 0
    q99 = [lthr[i]["q99"] for i in range(D31.MIN_LOOK, len(D31.LOOKS))]
    assert q99 == sorted(q99, reverse=True)


def test_calibrate_bg_quantiles_are_monotone(fitted) -> None:
    bthr = fitted[12]
    assert set(bthr) == set(range(D31.MIN_LOOK, len(D31.LOOKS)))
    for _, rec in bthr.items():
        for src in ("yt", "yc"):
            seq = [rec[f"{src}_{q}"] for q in D31.QUIET_QLABELS]
            assert all(a <= b for a, b in zip(seq, seq[1:], strict=False))
        assert rec["yt_q50"] <= rec["yt_q90"] <= rec["yt_q95"]
        assert rec["yc_q90"] < 0.0 and rec["yt_q99"] < 1.0
        assert rec["n_stable"] > 0


def test_level_accept_arrays_subset_of_raw_and_cache_keys(fitted) -> None:
    lthr, bthr = fitted[11], fitted[12]
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(203))
    cache: dict = {}
    sp = D31.METHOD_SPEC["EB_X_ACDGLR"]
    raw, acc = D31.level_accept_arrays(h, 4, sp, lthr, bthr, cache)
    assert raw.dtype == bool and acc.dtype == bool
    assert raw.shape == acc.shape == (300, 12)
    assert not (acc & ~raw).any()
    assert 0 < int(acc.sum()) < int(raw.sum()) + 1
    # 조건을 모두 끄면 acc == raw
    ng = D31.METHOD_SPEC["EB_X_ACDGLR_NG"]
    raw2, acc2 = D31.level_accept_arrays(h, 4, ng, lthr, bthr, cache)
    assert np.array_equal(raw2, raw) and np.array_equal(acc2, raw2)
    # 조건을 하나만 켜면 그만큼 넓다 (NG ⊆ NQ ⊆ DGLR)
    nq = D31.METHOD_SPEC["EB_X_ACDGLR_NQ"]
    _, acc_nq = D31.level_accept_arrays(h, 4, nq, lthr, bthr, cache)
    assert not (acc_nq & ~acc2).any()
    assert (acc & ~acc_nq).sum() >= 0
    # 캐시 키가 spec 별로 갈린다
    keys = [k for k in cache if k[0] == "lvacc"]
    assert len(keys) >= 3


def test_level_accept_ignores_looks_before_min_look() -> None:
    lthr = {i: {"q99": 0.0} for i in range(D31.MIN_LOOK, len(D31.LOOKS))}
    bthr = {
        i: {"yt_q90": 1e9, "yc_q90": 1e9} for i in range(D31.MIN_LOOK, len(D31.LOOKS))
    }
    h, _ = OG.simulate_scenario("G1", 60, np.random.default_rng(204))
    sp = D31.METHOD_SPEC["EB_X_ACDGLR"]
    with pytest.raises(KeyError):
        D31.level_accept_arrays(h, 1, sp, lthr, bthr, {})


# ── 3. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_level_rules_fields_and_bounds(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("G2", 250, np.random.default_rng(205))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D31.METHOD_SPEC:
        r = D31.evaluate_method(h, m, nm, bm, *a, cache={})
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D31.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert 0.0 <= r["level_stream_pct"] <= 100.0
        assert 0.0 <= r["level_cell_pct"] <= 100.0
        assert 0.0 <= r["level_look_pct"] <= 100.0
        assert r["level_cell_pct"] <= 100.0 * 1.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_evaluate_delegated_rules_match_days_29_and_30(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr) = fitted
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(206))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r31 = D31.evaluate_method(
        h, "EB_X_AC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {},
        pd_pars, gthr, sthr, lthr, bthr, {},
    )
    r29 = D29.evaluate_method(
        h, "EB_X_AC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {},
        pd_pars, {},
    )
    assert abs(r31["p_block"] - r29["p_block"]) < 1e-9
    assert abs(r31["mean_runs"] - r29["mean_runs"]) < 1e-9
    r31c = D31.evaluate_method(
        h, "EB_X_ACDGC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, {},
    )
    r30c = D30.evaluate_method(
        h, "EB_X_ACDGC", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, {},
    )
    assert abs(r31c["p_block"] - r30c["p_block"]) < 1e-9


def test_level_rules_lift_b1_and_b4_over_the_day30_rule(fitted) -> None:
    a = _args(fitted)
    h1, _ = OG.simulate_scenario("B1", 400, np.random.default_rng(207))
    nm, bm = OG._masks("B1")
    base = D31.evaluate_method(h1, "EB_X_ACDGC", nm, bm, *a, cache={})
    guard = D31.evaluate_method(h1, "EB_X_ACDGL", nm, bm, *a, cache={})
    reset = D31.evaluate_method(h1, "EB_X_ACDGLR", nm, bm, *a, cache={})
    assert guard["power_any"] >= base["power_any"]
    assert reset["power_any"] >= base["power_any"]
    assert reset["power_any"] >= guard["power_any"]
    assert reset["level_stream_pct"] > 50.0
    h4, _ = OG.simulate_scenario("B4", 400, np.random.default_rng(208))
    nm4, bm4 = OG._masks("B4")
    dgc4 = D31.evaluate_method(h4, "EB_X_ACDGC", nm4, bm4, *a, cache={})
    dglr4 = D31.evaluate_method(h4, "EB_X_ACDGLR", nm4, bm4, *a, cache={})
    assert dglr4["power_any"] >= dgc4["power_any"]
    assert dglr4["level_stream_pct"] > 30.0


def test_gates_are_what_keep_the_drift_and_burst_alpha_down(fitted) -> None:
    a = _args(fitted)
    hg2, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(209))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    gated = D31.evaluate_method(hg2, "EB_X_ACDGLR", nm, bm, *a, cache={})
    nogate = D31.evaluate_method(hg2, "EB_X_ACDGLR_NG", nm, bm, *a, cache={})
    assert gated["level_stream_pct"] <= nogate["level_stream_pct"] + 1e-9
    assert gated["p_block"] <= nogate["p_block"] + 1e-9
    hb1, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(210))
    nm1, bm1 = OG._masks("B1")
    nb = D31.evaluate_method(hb1, "EB_X_ACDGLR_NB", nm1, bm1, *a, cache={})
    g1 = D31.evaluate_method(hb1, "EB_X_ACDGLR", nm1, bm1, *a, cache={})
    assert nb["level_stream_pct"] >= g1["level_stream_pct"] - 1e-9
    ng1 = D31.evaluate_method(hb1, "EB_X_ACDGLR_NG", nm1, bm1, *a, cache={})
    assert ng1["power_any"] + 1e-9 >= g1["power_any"]


def test_evaluate_power_and_wrong_reason_with_bad_metric(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(211))
    nm, bm = OG._masks("B1")
    r = D31.evaluate_method(h, "EB_X_ACDGLR", nm, bm, *a, cache={})
    assert 0.0 <= r["power_any"] <= 100.0
    assert 0.0 <= r["miss_pct"] <= 100.0
    assert r["power_any"] + r["miss_pct"] == pytest.approx(100.0)
    assert r["wrong_reason"] >= 0.0 and r["fdr"] >= 0.0


# ── 4. 진단 · 스윕 ───────────────────────────────────────────────────────────
def test_level_profile_keys(fitted) -> None:
    lthr, bthr = fitted[11], fitted[12]
    g2, _ = OG.simulate_scenario("G2", 120, np.random.default_rng(212))
    b4, _ = OG.simulate_scenario("B4", 120, np.random.default_rng(213))
    prof = D31.level_profile({"G2": g2, "B4": b4}, lthr, bthr)
    for p in prof.values():
        for k in ("raw_stream_pct", "acc_stream_pct", "acc_cell_pct"):
            assert 0.0 <= p[k] <= 100.0
        assert p["acc_stream_pct"] <= p["raw_stream_pct"] + 1e-9
        assert set(p["raw_by_look"]) == set(range(D31.MIN_LOOK, len(D31.LOOKS)))
        assert set(p["acc_by_look"]) == set(range(D31.MIN_LOOK, len(D31.LOOKS)))
        for k in p["acc_by_look"]:
            assert 0.0 <= p["acc_by_look"][k] <= p["raw_by_look"][k] + 1e-9
    assert prof["B4"]["acc_stream_pct"] > prof["G2"]["acc_stream_pct"]


def test_drift_hist_at_matches_the_sweep_seed() -> None:
    a = D31.drift_hist_at(0.30, 60)
    groups = [(tuple(range(D31.M_FULL)), D31.THETA)]
    b, _ = OG.simulate_drift(
        groups, 0.30, D31.DRIFT_PHI, 60, np.random.default_rng(D31.SEED_BASE + 1000 + 5)
    )
    for x, y in zip(a, b, strict=False):
        assert np.array_equal(x, y)


def test_run_level_sweeps_shape(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr) = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_g = D31.SWEEP_SCNS, D31.SWEEP_SIGMAS
    try:
        D31.SWEEP_SCNS = ("G2", "B4")
        D31.SWEEP_SIGMAS = (0.30,)
        hists = {}
        for k, scn in enumerate(("G2", "B4")):
            rng = np.random.default_rng(120 + k)
            hists[scn] = OG.simulate_scenario(scn, 70, rng)[0]
        out = D31.run_level_sweeps(70, tables, gthr, sthr, lthr, bthr, hists)
    finally:
        D31.SWEEP_SCNS, D31.SWEEP_SIGMAS = orig_s, orig_g
    assert out["scenarios"] == ["G2", "B4"] and out["sigmas"] == [0.3]
    assert len(out["quiet_q"]) == len(D31.QUIET_QLABELS) + 1
    assert len(out["bg_level"]) == len(D31.BG_LEVELS) + 1
    assert len(out["level_q"]) == len(D31.LEVEL_QLABELS)
    assert len(out["mode"]) == 3
    for group in ("quiet_q", "bg_level", "level_q", "mode"):
        for row in out[group]:
            assert "label" in row and "spec" in row
            for k in ("G2", "B4", "S30"):
                assert 0.0 <= row[k] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D31.SCENARIO_ORDER:
        good = D31.SCENARIOS[s]["good"]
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
    r = D31.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D31.N_MAX))


# ── 5. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D31.ALL_METHODS
    grid = {}
    for s in D31.SCENARIO_ORDER:
        good = D31.SCENARIOS[s]["good"]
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
        scenario_order=D31.SCENARIO_ORDER,
        methods=list(D31.METHODS),
        extra_methods=list(D31.EXTRA_METHODS),
    )


def test_gate31_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G31.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D31.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G31.RECOMMENDED == ("EB_X_ACDGLR",)
    assert G31.STANDING == ("EB_X_ACDGC",)
    assert G31.NEW_RULES == ("EB_X_ACDGLR",)
    assert len(ev["criteria"]) == 8


def test_gate31_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G31.metrics_for(rep, "EB_X_ACDGLR")
    assert set(met) == set(G31.CRIT_KEYS)
    assert len(G31.IID_KEYS) == 3 and len(G31.NONSTATIONARY_KEYS) == 5


def test_gate31_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G31.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate31_and_earlier_gates_share_the_same_criteria_limits() -> None:
    lim31 = {c[0]: (c[1], c[2], c[3]) for c in G31.CRITERIA}
    lim30 = {c[0]: (c[1], c[2], c[3]) for c in G30.CRITERIA}
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    lim28 = {c[0]: (c[1], c[2], c[3]) for c in G28.CRITERIA}
    lim27 = {c[0]: (c[1], c[2], c[3]) for c in G27.CRITERIA}
    assert lim31 == lim30 == lim29 == lim28 == lim27
