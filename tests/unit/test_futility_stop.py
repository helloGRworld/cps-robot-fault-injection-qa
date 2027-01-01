"""무선 FW QA #36 — 늦은 열람 무이득 정지(futility stop) 테스트."""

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
from experiments.wireless.day36 import futility_stop as D36
from experiments.wireless.day36 import gate36 as G36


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
    """D36.evaluate_method 호출 — 16 위치 인자 + 새 인자 셋."""
    a = _args(t)
    return D36.evaluate_method(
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


def _ev35(t, h, m, nm, bm):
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


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day35_contract() -> None:
    assert D36.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D36.M_FULL == 12 and D36.N_MAX == 765 and D36.THETA_OK == 2.0
    assert D36.METHODS[:12] == D35.METHODS
    assert D36.METHODS[12:] == (
        "EB_X_ACDGLRS_AR_RA_RM_FS",
        "EB_X_ACDGLRS_AR_RA_RM_FS_L56",
        "EB_X_ACDGLRS_AR_RA_RM_FS_KD2",
        "EB_X_ACDGLRS_AR_RA_RM_KD2",
        "EB_X_ACDGLRS_AR_RA_RM_KD2_U3",
    )
    assert len(D36.METHODS) == 17
    assert len(D36.EXTRA_METHODS) == len(D35.EXTRA_METHODS) + 7
    assert D36.EXTRA_METHODS[: len(D35.EXTRA_METHODS)] == D35.EXTRA_METHODS
    assert set(D36.DELEGATED) == set(D36.ALL_METHODS) & set(D35.ALL_METHODS)
    assert set(D36.DELEGATED) == set(D35.ALL_METHODS)
    assert D36.RM_BG_LEVEL == 0.0075 and D36.RM_SCOPE == "both"
    assert D36.FUT_LAST == 6 and D36.FUT_LOOK == 6 and D36.FUT_GAMMA == 1.0
    assert D36.FUT_SLOPE == 1.0
    assert D36.FUT_GAMMA5 == 0.5 and D36.FUT_LOOKS == (5, 6)
    assert D36.FUT_GAMMA_GRID == (1.0, 0.75, 0.50, 0.30)
    assert [(c, u) for c, u in D36.EARLY_SAFE] == [
        ("poc", 6),
        ("poc", 3),
        ("kd1.5", 6),
        ("kd1.5", 3),
        ("kd2", 6),
        ("kd2", 3),
    ]


def test_specs_match_the_claims() -> None:
    s = D36.METHOD_SPEC
    fs = s["EB_X_ACDGLRS_AR_RA_RM_FS"]
    assert fs["futil_look"] == 6 and fs["futil_gamma"] == 1.0
    assert fs["futil_slope"] == 1.0 and fs["early_curve"] is None
    assert fs["robust_scope"] == "both" and fs["bg_level"] == 0.0075
    l56 = s["EB_X_ACDGLRS_AR_RA_RM_FS_L56"]
    assert l56["futil_look"] == 5 and l56["futil_gamma5"] == 0.5
    fk = s["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]
    assert fk["futil_look"] == 6 and fk["early_curve"] == "kd2"
    assert fk["early_until"] == 6 and fk["early_need_prev"] is True
    kd2 = s["EB_X_ACDGLRS_AR_RA_RM_KD2"]
    assert kd2["futil_look"] is None and kd2["early_curve"] == "kd2"
    assert kd2["early_until"] == 6
    kd2u3 = s["EB_X_ACDGLRS_AR_RA_RM_KD2_U3"]
    assert kd2u3["futil_look"] is None and kd2u3["early_until"] == 3
    assert s["EB_X_ACDGLRS_AR_RA_RM_FS_SL000"]["futil_slope"] == 0.0
    assert s["EB_X_ACDGLRS_AR_RA_RM_FS_AVG"]["futil_slope"] == -1.0
    assert s["EB_X_ACDGLRS_AR_RA_RM_FS_G080"]["futil_gamma"] == 0.80
    assert s["EB_X_ACDGLRS_AR_RA_RM_FS_POC"]["early_curve"] == "poc"
    assert s["EB_X_ACDGLRS_AR_RA_RM_POC_U3"]["early_until"] == 3
    assert s["EB_X_ACDGLRS_AR_RA_RM_POC_U3"]["futil_look"] is None
    # #35 에서 물려받은 규칙의 spec 은 그대로다
    for m in D35.METHOD_SPEC:
        assert s[m] == D35.METHOD_SPEC[m]
    # 새 규칙은 모두 spec 이 있고, 위임 규칙은 #35 spec 이 있던 것만 남는다
    for m in D36.NEW_MAIN + D36.NEW_EXTRA:
        assert m in s
    assert set(s) <= set(D36.NEW_MAIN) | set(D36.NEW_EXTRA) | set(D35.METHOD_SPEC)
    for m in D36.NEW_MAIN + D36.NEW_EXTRA:
        spec = s[m]
        assert spec["robust_scope"] == "both" and spec["robust_q"] == "q99"
        assert spec["bg_level"] == 0.0075
        assert spec["level_q"] == "q99" and spec["own_q"] == "q95"
        assert spec["anchor"] is True and spec["anchor_bg_max"] == 0.006
        if spec["futil_look"] is not None:
            assert spec["futil_look"] in (5, 6)
            assert spec["futil_gamma"] in D36.FUT_GAMMA_GRID + (0.80,)
        if spec["early_curve"] is not None:
            assert spec["early_curve"] in D36.EARLY_CURVES
            assert spec["early_until"] in (3, 6)


def test_labels_cover_all_methods() -> None:
    for m in D36.ALL_METHODS:
        assert m in D36.METHOD_LABELS and D36.METHOD_LABELS[m]
        assert D36.METHOD_ERROR[m] == "FWER"
    for m in D36.EXTRA_METHODS:
        assert m in D36.EXTRA_NOTE


# ── 2. 무이득 경계 · 투영 · γ ────────────────────────────────────────────────
def test_futility_boundary_uses_rho_zero_row_of_anchor_tables() -> None:
    tables = D34.build_anchor_tables()
    bg = np.array([[0.005, 0.010, 0.020, 0.005]])
    b = D36.futility_boundary_at(tables, bg, look=7)
    assert int(b[0, 0]) == int(min(tables[0][0, 7], D36._HI_FIXED[7]))
    assert int(b[0, 1]) == int(min(tables[1][0, 7], D36._HI_FIXED[7]))
    assert int(b[0, 2]) == int(min(tables[3][0, 7], D36._HI_FIXED[7]))
    assert b.dtype == np.int32
    # ρ=0 행: 0.5 % → 11 · 1.0 % → 18 · 2.0 % → 28(= _HI_FIXED[7])
    assert int(b[0, 0]) == 11 and int(b[0, 1]) == 18 and int(b[0, 2]) == 28
    assert int(b[0, 3]) == 11


def test_futility_gamma_per_look() -> None:
    spec = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS_L56"])
    assert D36.futility_gamma_for(spec, 5) == 0.5
    assert D36.futility_gamma_for(spec, 6) == 1.0
    spec6 = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS"])
    assert D36.futility_gamma_for(spec6, 5) == D36.FUT_GAMMA5
    assert D36.futility_gamma_for(spec6, 6) == 1.0


def _toy_hist(reps: int = 1) -> list[np.ndarray]:
    """열람별 누적 계수 — 12열, 앞 열람은 0, 열람 6 에서 K 와 ΔK 를 심는다."""
    hist = [np.zeros((reps, 12), dtype=np.int32) for _ in range(8)]
    return hist


def test_futility_projection_interval_and_slope_formula() -> None:
    h = _toy_hist()
    for i in range(8):
        h[i][0, 0] = 0
    # 열람 5(n=189) K=4, 열람 6(n=380) K=10 → ΔK=6 (구간 길이 191)
    for i in (5, 6, 7):
        h[i][0, 0] = 4 if i == 5 else 10
    ka = h[6][:1]
    alive = np.array([True])
    p_int = 6 / 191.0
    p_avg = 10 / 380.0
    s0 = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS"], futil_slope=0.0)
    s1 = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS"], futil_slope=1.0)
    sm1 = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS"], futil_slope=-1.0)
    proj0 = D36.futility_projection(h, 6, alive, ka, s0)[0, 0]
    proj1 = D36.futility_projection(h, 6, alive, ka, s1)[0, 0]
    projm = D36.futility_projection(h, 6, alive, ka, sm1)[0, 0]
    assert proj0 == pytest.approx(10 + 385 * p_int)
    assert proj1 == pytest.approx(10 + 385 * (p_int + (p_int - p_avg)))
    assert projm == pytest.approx(10 + 385 * p_avg)
    # 상승 추세면 λ=1 투영이 λ=0 보다 크다
    assert proj1 > proj0 > projm


def test_futility_projection_shape_matches_ka() -> None:
    h, _ = OG.simulate_scenario("B4", 120, np.random.default_rng(801))
    alive = np.ones(120, dtype=bool)
    alive[:10] = False
    ka = h[6][alive]
    sp = dict(D36.METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_FS"])
    proj = D36.futility_projection(h, 6, alive, ka, sp)
    assert proj.shape == ka.shape and proj.dtype == np.float64
    assert (proj >= ka).all()


# ── 3. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_delegated_rule_matches_day35(fitted) -> None:
    h, _ = OG.simulate_scenario("B1", 200, np.random.default_rng(802))
    nm, bm = OG._masks("B1")
    for m in D35.ALL_METHODS:
        r36 = _ev(fitted, h, m, nm, bm)
        r35 = _ev35(fitted, h, m, nm, bm)
        for k in r35:
            if isinstance(r35[k], (int, float)) and k not in ("mean_min",):
                assert r36[k] == pytest.approx(r35[k])


def test_evaluate_futility_fields_and_bounds(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(803))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D36.NEW_MAIN + D36.NEW_EXTRA:
        r = _ev(fitted, h, m, nm, bm)
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D36.N_MAX
        assert 0.0 <= r["anchor_stream_pct"] <= 100.0
        assert r["anchor_stream_pct"] <= r["level_stream_pct"] + 1e-9
        assert r["level_stream_pct"] <= r["raw_stream_pct"] + 1e-9
        assert r["early_stream_pct"] <= r["anchor_stream_pct"] + 1e-9
        assert 0.0 <= r["futility_stream_pct"] <= r["stopped_stream_pct"] + 1e-9
        assert set(r["futility_by_look"]) == {"2", "3", "4", "5", "6", "7"}
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])
        spec = D36.METHOD_SPEC[m]
        if spec["futil_look"] is None:
            assert r["futility_stream_pct"] == 0.0
        else:
            # 무이득 정지는 열람 6 에서만 판정한다
            assert r["futility_by_look"]["7"] == 0.0
            if spec["futil_look"] == 6:
                assert r["futility_by_look"]["5"] == 0.0


def test_evaluate_futility_requires_calibration() -> None:
    h, _ = OG.simulate_scenario("B1", 50, np.random.default_rng(804))
    nm, bm = OG._masks("B1")
    with pytest.raises(ValueError):
        D36.evaluate_method(
            h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm,
            {}, {}, {}, {}, {}, {}, {}, {},
            {}, {}, {}, {}, {}, {}, {}, [],
        )


def test_futility_stop_reduces_null_runs_without_raising_false_alarms(fitted) -> None:
    h, _ = OG.simulate_scenario("G0", 600, np.random.default_rng(805))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    rm = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm)
    fs = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm)
    # 정상 스트림 평균 런이 줄고, 차단률은 오르지 않는다(거절이 아니라 종료)
    assert fs["mean_runs"] < rm["mean_runs"] - 30.0
    assert fs["futility_stream_pct"] > 20.0
    assert fs["p_block"] <= rm["p_block"] + 1e-9


def test_futility_stop_does_not_touch_acute_regression_detection(fitted) -> None:
    h, _ = OG.simulate_scenario("B1", 500, np.random.default_rng(806))
    nm, bm = OG._masks("B1")
    rm = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm)
    fs = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm)
    assert fs["power_any"] >= rm["power_any"] - 2.0
    assert fs["futility_stream_pct"] <= 2.0
    assert np.isfinite(fs["wrong_reason"]) and fs["wrong_reason"] <= 5.0


def test_futility_stop_costs_ramp_detection_less_with_slope(fitted) -> None:
    h, _ = OG.simulate_scenario("B4", 600, np.random.default_rng(807))
    nm, bm = OG._masks("B4")
    avg = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS_AVG", nm, bm)
    sl0 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS_SL000", nm, bm)
    sl1 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm)
    # 기울기를 반영할수록 점진 회귀를 덜 잃는다
    assert sl1["power_any"] >= sl0["power_any"] - 1e-9
    assert sl0["power_any"] >= avg["power_any"] - 1e-9
    assert sl1["futility_stream_pct"] <= avg["futility_stream_pct"] + 1e-9


def test_futility_stop_never_raises_fwer_on_drift_and_burst(fitted) -> None:
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for scn in ("G2", "G3"):
        h, _ = OG.simulate_scenario(scn, 400, np.random.default_rng(808))
        rm = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM", nm, bm)
        fs = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm)
        assert fs["p_block"] <= rm["p_block"] + 1e-9
        assert fs["mean_runs"] <= rm["mean_runs"] + 1e-9


def test_gamma_and_slope_direction(fitted) -> None:
    h, _ = OG.simulate_scenario("G0", 600, np.random.default_rng(809))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    g10 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS", nm, bm)
    g08 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_FS_G080", nm, bm)
    # γ 가 낮을수록 후보 생존 판정이 넓어 자주 살아남는다 → 무이득 종료가 적다
    assert g08["futility_stream_pct"] <= g10["futility_stream_pct"] + 1e-9
    assert g08["mean_runs"] >= g10["mean_runs"] - 1e-9


def test_kd2_early_anchor_is_safe_end(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(810))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    ea = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_EA", nm, bm)
    kd2 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_KD2", nm, bm)
    kd2u3 = _ev(fitted, h, "EB_X_ACDGLRS_AR_RA_RM_KD2_U3", nm, bm)
    # KD2 곡선 · 열람 ≤3 은 Pocock 보다 이른 앵커 작동이 적다
    assert kd2["early_stream_pct"] <= ea["early_stream_pct"] + 1e-9
    assert kd2u3["early_stream_pct"] <= kd2["early_stream_pct"] + 1e-9


# ── 4. 신뢰도 · 진단 · 스윕 ──────────────────────────────────────────────────
def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D36.SCENARIO_ORDER:
        good = D36.SCENARIOS[s]["good"]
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
    r = D36.pooled_reliability(grid, "m")
    assert r["false_alarm"] == pytest.approx(1.0)
    assert r["detection"] == pytest.approx(90.0)
    assert r["accuracy"] == pytest.approx(94.5)
    want = 100.0 * (1.0 - (4 * 765.0 + 5 * 382.5) / 9 / 765.0)
    assert r["savings"] == pytest.approx(want)


def test_futility_profile_structure(fitted) -> None:
    (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, _pd, gthr, sthr, lthr,
     bthr, othr, rc, anc, rob_cal, early) = fitted
    tbls: tuple = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, {})
    h, _ = OG.simulate_scenario("G0", 120, np.random.default_rng(811))
    hists = {"G0": h}
    saved = D36.PROFILE_SCENARIOS
    D36.PROFILE_SCENARIOS = ("G0",)  # type: ignore[assignment]
    try:
        prof = D36.futility_profile(
            hists, tbls, gthr, sthr, lthr, bthr, othr, rc, anc, rob_cal, early
        )
    finally:
        D36.PROFILE_SCENARIOS = saved
    p = prof["G0"]
    assert set(p) >= {
        "stop_pct",
        "stopped_any_pct",
        "mean_runs",
        "lv_stream_pct",
        "anchor_stream_pct",
        "futility_stream_pct",
        "futility_by_look",
        "lv_by_look",
        "rej_by_look",
        "alive_by_look",
    }
    assert 0.0 <= p["futility_stream_pct"] <= 100.0
    assert p["stopped_any_pct"] >= p["stop_pct"] - 1e-9
    assert p["futility_by_look"].get("6", 0.0) >= 0.0


def test_sweep_specs_group_order_and_labels() -> None:
    specs = D36._sweep_specs(D36.SWEEP_GROUPS)
    labels = [label for _, label, _ in specs]
    assert len(labels) == len(set(labels))
    g = D36.SWEEP_GROUPS
    assert g == (
        "futil_gamma",
        "futil_slope",
        "futil_look",
        "futil_early",
        "early_safe",
    )
    by_group: dict[str, list[dict]] = {}
    for grp, _lbl, spec in specs:
        by_group.setdefault(grp, []).append(spec)
    assert [s["futil_gamma"] for s in by_group["futil_gamma"]] == list(
        D36.FUT_GAMMA_GRID
    )
    assert all(s["futil_look"] == 6 for s in by_group["futil_gamma"])
    assert [s["futil_slope"] for s in by_group["futil_slope"]] == list(
        D36.FUT_SLOPE_GRID
    ) + [-1.0]
    assert by_group["futil_look"][0]["futil_look"] == 6
    assert all(s["futil_look"] == 5 for s in by_group["futil_look"][1:])
    assert all(s["futil_look"] == 6 for s in by_group["futil_early"])
    assert by_group["futil_early"][0]["early_curve"] is None
    assert all(s["futil_look"] is None for s in by_group["early_safe"])
    assert len(by_group["early_safe"]) == 6
    sub = D36._sweep_specs(D36.SWEEP_PART_C)
    assert {g for g, _, _ in sub} == set(D36.SWEEP_PART_C)


def test_gate36_criteria_and_shares_day35_limits() -> None:
    assert G36.CRITERIA == G35.CRITERIA
    assert G36.CRIT_KEYS == G35.CRIT_KEYS
    assert G36.IID_KEYS == G35.IID_KEYS
    assert G36.NONSTATIONARY_KEYS == G35.NONSTATIONARY_KEYS
    assert len(G36.CRITERIA) == 8
    assert G36.RECOMMENDED == ("EB_X_ACDGLRS_AR_RA_RM_FS_KD2",)
    assert G36.STANDING == ("EB_X_ACDGLRS_AR_RA_RM",) or G36.STANDING == (
        "EB_X_ACDGLRS_AR_RA",
    )
    assert G36.NEW_RULES == D36.NEW_MAIN


def test_gate36_contracts_fail_gracefully_on_empty_rep() -> None:
    ck = G36.contracts({})
    assert ck and not all(ok for _, ok, _ in ck)
