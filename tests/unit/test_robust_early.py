"""무선 FW QA #35 — 중앙값 로버스트 배경 산포 + 이른 열람 앵커 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day24 import drift_screen_v2 as D24
from experiments.wireless.day26 import drift_prior_gate as D26
from experiments.wireless.day27 import two_stage_key as D27
from experiments.wireless.day28 import loo_drift_map as D28
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day32 import self_dispersion as D32
from experiments.wireless.day33 import bg_rate_adaptive as D33
from experiments.wireless.day34 import rate_anchored as D34
from experiments.wireless.day35 import gate35 as G35
from experiments.wireless.day35 import robust_early as D35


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
    rate_cal = D33.build_rate_calibration(300, D33.RATE_SEED)
    anchor_tables = D34.build_anchor_tables()
    rob_cal = D35.build_robust_calibration(300, D33.RATE_SEED)
    early_tables = D35.build_early_tables()
    return (
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        pd_pars,
        gate_thr,
        screen_thr,
        level_thr,
        bg_thr,
        own_thr,
        rate_cal,
        anchor_tables,
        rob_cal,
        early_tables,
    )


def _args(t):
    """fitted 17-tuple → evaluate_method 의 위치 인자 16개."""
    (
        eb20,
        ebx,
        tbl,
        thr_old,
        thr_mean,
        thr_sc,
        loo_thr,
        pd_pars,
        gthr,
        sthr,
        lthr,
        bthr,
        othr,
        rate_cal,
        anchor_tables,
        _rob_cal,
        _early_tables,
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
        rate_cal,
        anchor_tables,
    )


def _ev(t, h, m, nm, bm):
    """D35.evaluate_method 호출 — 16 위치 인자 + 새 인자 셋."""
    a = _args(t)
    return D35.evaluate_method(
        h,
        m,
        nm,
        bm,
        a[0],
        a[1],
        a[2],
        a[3],
        a[4],
        a[5],
        a[6],
        a[7],
        a[8],
        a[9],
        a[10],
        a[11],
        a[12],
        a[13],
        a[14],
        a[15],
        None,
        t[15],
        t[16],
    )


def _ev34(t, h, m, nm, bm):
    """D34.evaluate_method 호출 — 같은 16 위치 인자."""
    a = _args(t)
    return D34.evaluate_method(
        h,
        m,
        nm,
        bm,
        a[0],
        a[1],
        a[2],
        a[3],
        a[4],
        a[5],
        a[6],
        a[7],
        a[8],
        a[9],
        a[10],
        a[11],
        a[12],
        a[13],
        a[14],
        a[15],
        None,
    )


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day34_contract() -> None:
    assert D35.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D35.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D35.M_FULL == 12 and D35.N_MAX == 765 and D35.THETA_OK == 2.0
    assert len(D35.SCENARIO_ORDER) == 9 and len(D35.GOOD_SCENARIOS) == 4
    assert D35.METHODS[:10] == D34.METHODS
    assert D35.METHODS[10:] == (
        "EB_X_ACDGLRS_AR_RA_RM",
        "EB_X_ACDGLRS_AR_RA_RM_EA",
    )
    assert len(D35.METHODS) == 12 and len(D35.EXTRA_METHODS) == 9
    assert D35.RATE_GRID == (0.005, 0.010, 0.015, 0.020)
    assert D35.RATE_REPS == 8000 and D35.RATE_SEED == 20261290
    assert D35.EARLY_RATE == 0.005 and D35.EARLY_CURVE == "poc"
    assert D35.EARLY_UNTIL == 6 and D35.EARLY_NEED_PREV is True
    assert D35.RM_QUIET_Q == "q99" and D35.RM_SCOPE == "both"
    assert D35.RM_BG_LEVEL == 0.0075 and D35.RM_BG_GRID == (0.005, 0.0075, 0.010)
    assert D35.RM_SCOPES == ("off", "trim2", "yc", "both")
    assert set(D35.METHOD_SPEC) == set(D35.ALL_METHODS) - set(D35.DELEGATED)
    assert set(D35.DELEGATED) == set(D35.ALL_METHODS) & set(D34.ALL_METHODS)
    assert D35.METHODS[:10] == D35.DELEGATED


def test_specs_match_the_claims() -> None:
    s = D35.METHOD_SPEC
    rm = s["EB_X_ACDGLRS_AR_RA_RM"]
    assert rm["robust_scope"] == "both" and rm["robust_q"] == "q99"
    assert rm["bg_level"] == 0.0075
    assert rm["early_curve"] is None
    assert rm["anchor"] is True and rm["anchor_bg_max"] == 0.006
    assert rm["level_q"] == "q99" and rm["own_q"] == "q95"
    assert rm["quiet_q"] == "q99" and rm["adapt_level"] is True
    ea = s["EB_X_ACDGLRS_AR_RA_RM_EA"]
    assert ea["early_curve"] == "poc" and ea["early_until"] == 6
    assert ea["early_need_prev"] is True
    assert ea["robust_scope"] == "both" and ea["bg_level"] == 0.0075
    assert s["EB_X_ACDGLRS_AR_RA_RM_YC"]["robust_scope"] == "yc"
    assert s["EB_X_ACDGLRS_AR_RA_RM_TRIM2"]["robust_scope"] == "trim2"
    assert s["EB_X_ACDGLRS_AR_RA_RM_BG100"]["bg_level"] == 0.010
    assert s["EB_X_ACDGLRS_AR_RA_RM_Q95"]["robust_q"] == "q95"
    assert s["EB_X_ACDGLRS_AR_RA_RM_Q995"]["robust_q"] == "q995"
    assert s["EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST"]["early_need_prev"] is False
    assert s["EB_X_ACDGLRS_AR_RA_RM_EA_U4"]["early_until"] == 4
    assert s["EB_X_ACDGLRS_AR_RA_RM_EA_KD15"]["early_curve"] == "kd1.5"
    assert s["EB_X_ACDGLRS_AR_RA_RM_EA_KD2"]["early_curve"] == "kd2"
    for m, spec in s.items():
        assert m in D35.EXTRA_METHODS or m in D35.NEW_METHODS
        assert spec["level_mode"] == "reset"
        assert spec["robust_scope"] in D35.RM_SCOPES
        assert spec["robust_q"] in D35.QLABEL
        if spec["early_curve"] is not None:
            assert spec["early_curve"] in D35.EARLY_CURVES
        assert spec["bg_level"] in D35.RM_BG_GRID


# ── 2. 중앙값 제외 통계 ──────────────────────────────────────────────────────
def test_median_excluding_is_the_median_of_the_other_columns() -> None:
    vals = np.array([[1.0, 2.0, 3.0, 4.0]])
    out = D35.median_excluding(vals)
    # 4열이면 후보를 뺀 3개의 중앙값: 1을 빼면 3, 4를 빼면 2
    assert out.tolist() == [[3.0, 3.0, 2.0, 2.0]]
    rng = np.random.default_rng(11)
    big = rng.normal(size=(50, 12))
    med = D35.median_excluding(big)
    for r in range(50):
        for j in range(12):
            others = np.delete(big[r], j)
            assert med[r, j] == pytest.approx(float(np.median(others)))
    assert big.shape == med.shape


def test_median_excluding_ignores_two_outliers() -> None:
    vals = np.zeros((1, 12))
    vals[0, 1] = 500.0
    vals[0, 2] = 400.0
    med = D35.median_excluding(vals)
    assert med[0, 1] == 0.0 and med[0, 2] == 0.0 and med[0, 0] == 0.0
    # 후보가 아닌 열에서도 튀는 열 둘은 중앙값을 바꾸지 않는다
    assert float(med.max()) == 0.0


def test_median_excluding_rejects_odd_columns() -> None:
    with pytest.raises(ValueError):
        D35.median_excluding(np.zeros((2, 5)))


def test_robust_dispersion_arrays_shapes_and_robustness() -> None:
    h, _ = OG.simulate_scenario("B5", 400, np.random.default_rng(701))
    cache: dict = {}
    rd = D35.robust_dispersion_arrays(h, 6, cache)
    assert rd["yt_med"].shape == rd["yc_med"].shape == rd["yc_t2"].shape == (400, 12)
    for v in rd.values():
        assert np.isfinite(v).all()
    # 같은 열람을 다시 부르면 캐시
    rd2 = D35.robust_dispersion_arrays(h, 6, cache)
    assert rd2 is rd
    # B5(3개 지표 5 %)에서 회귀 열의 교차 중앙값은 정상 열과 크게 다르지 않다
    nm, bm = OG._masks("B5")
    assert abs(float(np.median(rd["yc_med"][:, bm]))) < 2.0
    # #34 의 trim=1 교차 산포는 회귀 열에서 크게 부풀어 있다
    yc34 = np.log(np.maximum(SP22.cross_dispersion_excl(h, 6, 1), 1e-3))
    assert float(np.median(yc34[:, bm])) > float(np.median(rd["yc_med"][:, bm])) + 0.5


def test_robust_calibration_shape_and_cross_section_key() -> None:
    cal: dict = dict(D35.build_robust_calibration(120, D33.RATE_SEED))
    assert set(cal) == {"0.0050", "0.0100", "0.0150", "0.0200"}
    for rate in cal:
        assert set(cal[rate]) == {"2", "3", "4", "5", "6", "7"}
        for look in cal[rate]:
            row = cal[rate][look]
            assert set(row) == {"n", "streams", "yt_med", "yc_med", "yc_t2"}
            assert row["streams"] == 120.0
            for stat in ("yt_med", "yc_med", "yc_t2"):
                assert set(row[stat]) == set(D35.QLABEL)
                qs = [row[stat][q] for q in ("q50", "q90", "q99")]
                assert qs[0] <= qs[1] <= qs[2]
    thr = D35.robust_threshold_arrays(
        cal, 4, "yc_med", "q99", np.array([[0, 1], [3, 2]])
    )
    assert thr.shape == (2, 2)
    assert thr[0, 0] == cal["0.0050"]["4"]["yc_med"]["q99"]
    assert thr[1, 0] == cal["0.0200"]["4"]["yc_med"]["q99"]
    assert D35.robust_threshold_scalar(cal, 4, "yc_med", "q99", 0.010) == pytest.approx(
        cal["0.0100"]["4"]["yc_med"]["q99"]
    )


# ── 3. 이른 열람 앵커 경계표 ─────────────────────────────────────────────────
def test_early_tables_are_pocock_at_half_percent() -> None:
    tabs = D35.build_early_tables()
    assert set(tabs) == {"poc", "kd1.5", "kd2"}
    for tb in tabs.values():
        assert tb.shape == (45, 8) and tb.dtype == np.int32
    assert tabs["poc"][0].tolist() == [3, 4, 4, 5, 5, 6, 9, 12]
    assert tabs["kd1.5"][0].tolist() == [4, 4, 5, 5, 6, 7, 9, 12]
    assert tabs["kd2"][0].tolist() == [4, 5, 5, 6, 6, 7, 9, 11]
    # ρ 최상단에서는 경계가 넓어진다
    assert int(tabs["poc"][44][7]) == 53
    assert (tabs["poc"][44] >= tabs["poc"][0]).all()
    # 이른 열람(3..5)에서 Pocock 표는 #34 OBF 앵커 경계보다 낮다
    obf = D34.anchor_table(0.005, "obf", D34.LEVEL)[0]
    for i in (3, 4, 5):
        assert int(tabs["poc"][0][i]) < int(obf[i])
    # #34 OBF 표를 그대로 다시 만든 것과 같다
    assert np.array_equal(
        D34.anchor_table(0.005, "obf", D34.LEVEL), D34.build_anchor_tables()[0]
    )


def test_early_tables_json_and_boundary_arrays() -> None:
    tabs = D35.build_early_tables(("poc",))
    js = D35.early_tables_json(tabs)
    assert set(js) == {"poc"}
    assert len(js["poc"]) == 45 and all(len(r) == 8 for r in js["poc"])
    assert js["poc"][0] == [3, 4, 4, 5, 5, 6, 9, 12]
    tb = np.zeros((45, 8), dtype=np.int32)
    tb[3, 4] = 7
    tb[5, 4] = 9
    r_idx = np.array([[3, 5], [5, 3]])
    b_idx = np.zeros((2, 2), dtype=np.int32)
    arr = D35.early_boundary_arrays(tb, 4, b_idx, r_idx)
    assert arr.tolist() == [[7, 9], [9, 7]]
    assert arr.dtype == np.int32


# ── 4. 수준 돌출 인정과 규칙 평가 ────────────────────────────────────────────
def test_level_accept_robust_off_matches_day34(fitted) -> None:
    lthr, bthr, othr, rc, rob_cal = (
        fitted[10],
        fitted[11],
        fitted[12],
        fitted[13],
        fitted[15],
    )
    h, _ = OG.simulate_scenario("B1", 250, np.random.default_rng(702))
    sp = D35._spec(robust_scope="off", bg_level=D34.BG_LEVEL)
    raw, acc = D35.level_accept_arrays(h, 4, sp, lthr, bthr, othr, rc, rob_cal, {})
    raw34, acc34 = D34.level_accept_arrays(
        h, 4, dict(D34.METHOD_SPEC["EB_X_ACDGLRS_AR_RA"]), lthr, bthr, othr, rc, {}
    )
    assert np.array_equal(raw, raw34) and np.array_equal(acc, acc34)


def test_level_accept_robust_both_uses_median_stats(fitted) -> None:
    lthr, bthr, othr, rc, rob_cal = (
        fitted[10],
        fitted[11],
        fitted[12],
        fitted[13],
        fitted[15],
    )
    h, _ = OG.simulate_scenario("B5", 400, np.random.default_rng(703))
    sp = D35._spec(robust_scope="both", bg_level=0.0075)
    cache: dict = {}
    raw, acc = D35.level_accept_arrays(h, 6, sp, lthr, bthr, othr, rc, rob_cal, cache)
    st = D31.level_stat_arrays(h, 6, cache)
    rd = D35.robust_dispersion_arrays(h, 6, cache)
    bucket = D33.bucket_index(st["bg_rate"], "nearest_log")
    lth = D33.rate_threshold_arrays(rc, 6, "lv", "q99", bucket)
    yt = D35.robust_threshold_arrays(rob_cal, 6, "yt_med", "q99", bucket)
    yc = D35.robust_threshold_arrays(rob_cal, 6, "yc_med", "q99", bucket)
    own = D33.rate_threshold_arrays(rc, 6, "own", "q95", bucket)
    own_log = D32.own_log_arrays(h, 6, cache)
    expect = (
        (st["z"] > lth)
        & (rd["yt_med"] <= yt)
        & (rd["yc_med"] <= yc)
        & (st["bg_rate"] <= 0.0075)
        & (own_log <= own)
    )
    assert np.array_equal(acc, expect)
    assert not (acc & ~raw).any() and acc.shape == (400, 12)


def test_evaluate_robust_fields_and_bounds(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(704))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D35.METHOD_SPEC:
        r = _ev(fitted, h, m, nm, bm)
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D35.N_MAX
        assert 0.0 <= r["anchor_stream_pct"] <= 100.0
        assert r["anchor_stream_pct"] <= r["level_stream_pct"] + 1e-9
        assert r["level_stream_pct"] <= r["raw_stream_pct"] + 1e-9
        assert 0.0 <= r["early_stream_pct"] <= r["anchor_stream_pct"] + 1e-9
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_evaluate_robust_requires_calibration() -> None:
    h, _ = OG.simulate_scenario("B1", 50, np.random.default_rng(705))
    nm, bm = OG._masks("B1")
    with pytest.raises(ValueError):
        D35.evaluate_method(
            h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm,
            {}, {}, {}, {}, {}, {}, {}, {},
            {}, {}, {}, {}, {}, {}, {}, [],
        )


def test_delegated_rule_matches_day34(fitted) -> None:
    h, _ = OG.simulate_scenario("B1", 200, np.random.default_rng(706))
    nm, bm = OG._masks("B1")
    r35 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA", nm, bm)
    r34 = _ev34(fitted, h, "EB_X_ACDGLRS_AR_RA", nm, bm)
    for k in ("p_block", "mean_runs", "anchor_stream_pct", "level_stream_pct"):
        assert r35[k] == pytest.approx(r34[k])


def test_robust_median_detects_more_b5_than_day34(fitted) -> None:
    h, _ = OG.simulate_scenario("B5", 600, np.random.default_rng(707))
    nm, bm = OG._masks("B5")
    base = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA", nm, bm)
    rm = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm)
    assert base["power_any"] < 20.0
    assert rm["power_any"] > base["power_any"] + 20.0
    assert rm["level_stream_pct"] > base["level_stream_pct"]


def test_early_anchor_with_persistence_is_not_more_aggressive_than_without(
    fitted,
) -> None:
    h, _ = OG.simulate_scenario("G3", 400, np.random.default_rng(708))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    on = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_EA", nm, bm)
    off = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST", nm, bm)
    assert on["early_stream_pct"] <= off["early_stream_pct"] + 1e-9
    assert on["p_block"] <= off["p_block"] + 1e-9
    # 이른 앵커는 앵커 범위 안에서만 작동한다
    assert on["early_stream_pct"] <= on["anchor_stream_pct"] + 1e-9


def test_bg_level_direction(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(709))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r75 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm)
    r100 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_BG100", nm, bm)
    assert r75["level_stream_pct"] <= r100["level_stream_pct"] + 1e-9


# ── 5. 진단 · 스윕 · 게이트 ──────────────────────────────────────────────────
def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D35.SCENARIO_ORDER:
        good = D35.SCENARIOS[s]["good"]
        grid[s] = dict(
            methods={
                "m": dict(
                    p_block=1.0 if good else 0.0,
                    power_any=float("nan") if good else 90.0,
                    wrong_reason=0.0 if good else 2.0,
                    mean_runs=765.0 if good else 382.5,
                )
            }
        )
    r = D35.pooled_reliability(grid, "m")
    assert r["false_alarm"] == pytest.approx(1.0)
    assert r["detection"] == pytest.approx(90.0)
    assert r["accuracy"] == pytest.approx(94.5)
    want = 100.0 * (1.0 - (4 * 765.0 + 5 * 382.5) / 9 / 765.0)
    assert r["savings"] == pytest.approx(want)


def test_robust_profile_structure(fitted) -> None:
    (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, _pd, gthr, sthr, lthr,
     bthr, othr, rc, anc, rob_cal, early) = fitted
    tbls: tuple = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, {})
    h, _ = OG.simulate_scenario("B5", 150, np.random.default_rng(710))
    hists = {"B5": h}
    saved = D35.PROFILE_SCENARIOS
    D35.PROFILE_SCENARIOS = ("B5",)  # type: ignore[assignment]
    try:
        prof = D35.robust_profile(
            hists, tbls, gthr, sthr, lthr, bthr, othr, rc, anc, rob_cal, early
        )
    finally:
        D35.PROFILE_SCENARIOS = saved
    p = prof["B5"]
    assert set(p) >= {
        "stop_pct", "mean_runs", "raw_stream_pct", "lv_stream_pct",
        "anchor_stream_pct", "early_stream_pct", "early_by_look",
        "stop_by_look", "bg_median_pct",
    }
    assert p["early_stream_pct"] <= p["anchor_stream_pct"] + 1e-9
    assert p["anchor_stream_pct"] <= p["lv_stream_pct"] + 1e-9
    assert p["lv_stream_pct"] <= p["raw_stream_pct"] + 1e-9
    assert p["stop_pct"] > 50.0
    assert set(p["stop_by_look"]) <= {str(i) for i in range(8)}


def test_sweep_specs_group_order_and_labels() -> None:
    specs = D35._sweep_specs(D35.SWEEP_GROUPS)
    labels = [lab for _, lab, _ in specs]
    assert len(labels) == len(set(labels))
    assert [lab for g, lab, _ in specs if g == "early_curve"] == [
        "curve_poc", "curve_kd1.5", "curve_kd2"
    ]
    assert [lab for g, lab, _ in specs if g == "early_until"] == [
        "until_3", "until_4", "until_5", "until_6"
    ]
    assert [lab for g, lab, _ in specs if g == "robust_scope"] == [
        "scope_off", "scope_trim2", "scope_yc", "scope_both"
    ]
    assert [lab for g, lab, _ in specs if g == "gate"] == [
        "bg_050", "bg_075", "bg_100"
    ]
    assert [lab for g, lab, _ in specs if g == "early_gate"] == [
        "persist_on", "persist_off"
    ]
    # 운영점과 같은 spec 이 스윕에도 있다
    row = dict((lab, sp) for _, lab, sp in specs)
    assert row["scope_both"] == D35.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM"]
    assert row["bg_075"] == D35.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM"]
    assert row["persist_on"] == D35.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_EA"]


def test_run_robust_sweeps_shape(fitted) -> None:
    (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, _pd, gthr, sthr, lthr,
     bthr, othr, rc, anc, rob_cal, early) = fitted
    tbls: tuple = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, {})
    h, _ = OG.simulate_scenario("G1", 80, np.random.default_rng(711))
    hists = {"G1": h}
    saved = (D35.SWEEP_SCNS, D35.SWEEP_SIGMAS)
    D35.SWEEP_SCNS = ("G1",)  # type: ignore[assignment]
    D35.SWEEP_SIGMAS = ()  # type: ignore[assignment]
    try:
        sw = D35.run_robust_sweeps(
            80, tbls, gthr, sthr, lthr, bthr, othr, rc, anc, rob_cal, early,
            hists, ("early_gate",),
        )
    finally:
        D35.SWEEP_SCNS, D35.SWEEP_SIGMAS = saved[0], saved[1]
    assert sw["scenarios"] == ["G1"]
    rows = sw["early_gate"]
    assert [r["label"] for r in rows] == ["persist_on", "persist_off"]
    for r in rows:
        assert 0.0 <= r["G1"] <= 100.0
        assert r["G1_ear"] <= r["G1_anc"] + 1e-9


def test_gate35_criteria_and_shares_day34_limits() -> None:
    from experiments.wireless.day34 import gate34 as G34

    assert G35.CRITERIA == G34.CRITERIA
    assert G35.RECOMMENDED == ("EB_X_ACDGLRS_AR_RA_RM",)
    assert G35.NEW_RULES == (
        "EB_X_ACDGLRS_AR_RA_RM",
        "EB_X_ACDGLRS_AR_RA_RM_EA",
    )
    assert G35.CRIT_KEYS == [
        "alpha_edge", "alpha_norm", "miss_acute", "alpha_drift",
        "alpha_burst", "miss_ramp", "misattrib", "savings",
    ]
    assert G35.IID_KEYS == G34.IID_KEYS
    assert G35.NONSTATIONARY_KEYS == G34.NONSTATIONARY_KEYS
    assert G35.SCN_SHORT == G34.SCN_SHORT
    assert len(G35.SCN_SHORT) == 9


def test_gate35_contracts_fail_gracefully_on_empty_rep() -> None:
    ck = G35.contracts({})
    assert ck and all(ok is False for _, ok, _ in ck)
    assert isinstance(ck[0], tuple) and len(ck[0]) == 3


def test_gate35_criteria_count() -> None:
    assert len(G35.CRITERIA) == 8
    assert len(G35.D35.METHODS) * len(G35.CRITERIA) == 96
