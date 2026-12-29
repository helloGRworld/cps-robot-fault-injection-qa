"""무선 FW QA #34 — 배경 비율 앵커 경계 테스트."""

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
from experiments.wireless.day29 import gate29 as G29
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day32 import gate32 as G32
from experiments.wireless.day32 import self_dispersion as D32
from experiments.wireless.day33 import bg_rate_adaptive as D33
from experiments.wireless.day33 import gate33 as G33
from experiments.wireless.day34 import gate34 as G34
from experiments.wireless.day34 import rate_anchored as D34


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
        rate_cal,
        anchor_tables,
    )


def _args(t):
    """fitted 16-tuple → evaluate_method 의 tables 뒤 위치 인자."""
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
        rate_cal,
        anchor_tables,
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


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day33_contract() -> None:
    assert D34.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D34.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D34.M_FULL == 12 and D34.N_MAX == 765 and D34.THETA_OK == 2.0
    assert len(D34.SCENARIO_ORDER) == 9 and len(D34.GOOD_SCENARIOS) == 4
    assert D34.METHODS == (
        "OBF",
        "KD15",
        "EB_X",
        "EB_X_DS",
        "EB_X_AC",
        "EB_X_ACDGC",
        "EB_X_ACDGLR",
        "EB_X_ACDGLRS",
        "EB_X_ACDGLRS_AR",
        "EB_X_ACDGLRS_AR_RA",
    )
    assert len(D34.METHODS) == 10 and len(D34.EXTRA_METHODS) == 14
    assert set(D34.ALL_METHODS) == set(D34.METHODS) | set(D34.EXTRA_METHODS)
    assert len(set(D34.ALL_METHODS)) == len(D34.ALL_METHODS)
    for m in D34.ALL_METHODS:
        assert m in D34.METHOD_LABELS and m in D34.METHOD_ERROR
    # #34 설정
    assert D34.ANCHOR_RATES == (0.005, 0.010, 0.015, 0.020)
    assert D34.ANCHOR_CURVE == "obf"
    assert D34.ANCHOR_LEVEL == D34.LEVEL
    assert D34.RA_BG_MAX == 0.006
    assert D34.RA_LV_Q == "q99" and D34.RA_SCHEME == "nearest_log"
    assert D34.RA_LOOK_FROM == 2 and D34.RA_RHO == "x"
    assert D34.RA_RHO_MODES == ("x", "none", "margin")
    assert D34.RA_BG_GRID == (0.005, 0.006, 0.0075, 0.010)
    assert D34.RA_LV_GRID == ("q90", "q95", "q99", "q995")
    assert D34.RA_LOOK_GRID == (2, 3, 4, 5, 6)
    assert D34.RA_OWN_GRID == ("q90", "q95", "q99", None)
    assert D34.SWEEP_SCNS == ("G1", "G2", "G3", "B1", "B4")
    assert D34.SWEEP_SIGMAS == (0.30, 0.45)
    assert D34.SWEEP_PART_A == ("bg_max", "lv_q")
    assert D34.SWEEP_PART_B == ("scheme", "look_from")
    assert D34.SWEEP_PART_C == ("rho", "own_q")
    # 위임: #18~#33 규칙 9개는 #33 모듈로
    assert len(D34.DELEGATED) == 9
    assert set(D34.DELEGATED) == set(D33.METHODS)
    assert "EB_X_ACDGLRS_AR_RA" not in D34.DELEGATED
    assert set(D34.METHOD_SPEC) == set(D34.ALL_METHODS) - set(D34.DELEGATED)


def test_anchor_specs_match_the_claims() -> None:
    s = D34.METHOD_SPEC
    rec = s["EB_X_ACDGLRS_AR_RA"]
    assert rec["anchor"] is True and rec["anchor_bg_max"] == 0.006
    assert rec["anchor_scheme"] == "nearest_log" and rec["anchor_look_from"] == 2
    assert rec["anchor_rho"] == "x"
    assert rec["adapt_level"] is True and rec["adapt_bg"] is True
    assert rec["adapt_own"] is True
    assert rec["level_q"] == "q99" and rec["own_q"] == "q95"
    assert rec["quiet_q"] == "q99" and rec["bg_level"] == 0.010
    assert s["EB_X_ACDGLRS_AR_RA_BG50"]["anchor_bg_max"] == 0.005
    assert s["EB_X_ACDGLRS_AR_RA_BG75"]["anchor_bg_max"] == 0.0075
    assert s["EB_X_ACDGLRS_AR_RA_BG100"]["anchor_bg_max"] == 0.010
    assert s["EB_X_ACDGLRS_AR_RA_NOBG"]["anchor_bg_max"] == 1.0
    assert s["EB_X_ACDGLRS_AR_RA_CEIL"]["anchor_scheme"] == "ceil"
    assert s["EB_X_ACDGLRS_AR_RA_FLOOR"]["anchor_scheme"] == "floor"
    assert s["EB_X_ACDGLRS_AR_RA_LVQ95"]["level_q"] == "q95"
    assert s["EB_X_ACDGLRS_AR_RA_LVQ995"]["level_q"] == "q995"
    assert s["EB_X_ACDGLRS_AR_RA_FROM4"]["anchor_look_from"] == 4
    assert s["EB_X_ACDGLRS_AR_RA_FROM5"]["anchor_look_from"] == 5
    assert s["EB_X_ACDGLRS_AR_RA_NORHO"]["anchor_rho"] == "none"
    assert s["EB_X_ACDGLRS_AR_RA_MARGIN"]["anchor_rho"] == "margin"
    assert s["EB_X_ACDGLRS_AR_RA_OWNQ90"]["own_q"] == "q90"
    assert s["EB_X_ACDGLRS_AR_RA_NOOWN"]["own_q"] is None
    for m, spec in s.items():
        assert m in D34.EXTRA_METHODS or m == "EB_X_ACDGLRS_AR_RA"
        assert spec["level_mode"] == "reset"
        assert spec["level_q"] in D34.QLABEL
        assert spec["anchor_scheme"] in D34.RATE_SCHEMES
        assert spec["anchor_rho"] in D34.RA_RHO_MODES
        if spec["own_q"] is not None:
            assert spec["own_q"] in D34.QLABEL


# ── 2. 비율 앵커 경계표 ──────────────────────────────────────────────────────
def test_fixed_hi_at_theta_reproduces_day33_fixed() -> None:
    assert D34.fixed_hi_at("obf", D34.LEVEL, D34.THETA) == tuple(D34._HI_FIXED)
    assert D34.fixed_hi_at("obf", D34.LEVEL, 0.02) == (10, 12, 16, 20, 21, 20, 22, 28)


def test_bb_hi_at_theta_02_is_the_day33_obf_table() -> None:
    assert D34.bb_hi_at("obf", 0.0, D34.LEVEL, D34.THETA) == tuple(D34._HI_FIXED)
    for k in (0, 5, 10, 20, 30, 44):
        row = D34.bb_hi_at("obf", float(D34.RHO_FINE[k]), D34.LEVEL, D34.THETA)
        assert row == tuple(int(x) for x in D34._HI_OBF[k])


def test_anchor_table_shapes_and_rho0_rows() -> None:
    tabs = D34.build_anchor_tables()
    assert len(tabs) == 4
    for tb in tabs:
        assert tb.shape == (45, 8) and tb.dtype == np.int32
        assert (np.diff(tb.astype(int), axis=1) >= -60).all()
    assert tabs[0][0].tolist() == [8, 9, 11, 13, 13, 12, 11, 11]
    assert tabs[1][0].tolist() == [9, 11, 13, 16, 16, 15, 15, 18]
    assert tabs[2][0].tolist() == [9, 12, 14, 19, 19, 18, 19, 23]
    assert tabs[3][0].tolist() == [10, 12, 16, 20, 21, 20, 22, 28]
    assert np.array_equal(tabs[3], D34._HI_OBF)


def test_anchor_boundary_shrinks_with_rate_and_widens_with_rho() -> None:
    tabs = D34.build_anchor_tables()
    assert [int(tb[0][7]) for tb in tabs] == [11, 18, 23, 28]
    assert [int(tb[44][7]) for tb in tabs] == [52, 65, 75, 84]
    assert int(tabs[0][0][7]) * 2 < int(tabs[3][0][7])
    # 0.5 % 표는 1.0 %·2.0 % 표보다 모든 칸에서 작거나 같다
    assert (tabs[0] <= tabs[1]).all() and (tabs[0] <= tabs[3]).all()
    assert (tabs[1] <= tabs[3]).all()
    # ρ 가 커지면 같은 비율에서 경계가 넓어진다(열람 7)
    for tb in tabs:
        assert int(tb[0][7]) <= int(tb[10][7]) <= int(tb[44][7])
    assert (tabs[0][44] >= tabs[0][0]).all()


def test_anchor_tables_json_roundtrip() -> None:
    tabs = D34.build_anchor_tables()
    js = D34.anchor_tables_json(tabs)
    assert set(js) == {"0.005", "0.010", "0.015", "0.020"}
    for rate, tb in zip(D34.ANCHOR_RATES, tabs, strict=True):
        rows = js[f"{rate:.3f}"]
        assert len(rows) == 45 and all(len(r) == 8 for r in rows)
        assert rows[0] == [int(x) for x in tb[0]]


def test_anchor_index_and_rho_index_modes() -> None:
    bg = np.array([[0.0, 0.005, 0.0075, 0.01], [0.02, 0.03, 0.004, 0.012]])
    assert np.array_equal(D34.anchor_index(bg), D33.bucket_index(bg))
    rho = np.array([[0.0, 0.0001, 0.004], [0.016, 0.0005, 0.00001]])
    none = D34.anchor_rho_index(rho, "none")
    x = D34.anchor_rho_index(rho, "x")
    margin = D34.anchor_rho_index(rho, "margin")
    assert none.tolist() == [[0, 0, 0], [0, 0, 0]]
    assert np.array_equal(x, SP22.snap_rho(rho))
    assert np.array_equal(
        margin, SP22.snap_rho(np.clip(rho + D34.DRIFT_MARGIN, 0.0, D34.RHO_CAP))
    )
    assert (margin >= x).all() and (x >= none).all()


def test_anchor_boundary_arrays_lookup() -> None:
    t0 = np.zeros((45, 8), dtype=np.int32) + 1
    t1 = np.zeros((45, 8), dtype=np.int32) + 2
    t0[3, 5] = 10
    t1[3, 5] = 20
    b = np.array([[0, 1], [1, 0]])
    r = np.array([[3, 5], [3, 3]])
    arr = D34.anchor_boundary_arrays([t0, t1], 5, b, r)
    assert arr.tolist() == [[10, 2], [20, 10]]
    assert arr.dtype == np.int32


# ── 3. 격자 적응 수준 인정 ───────────────────────────────────────────────────
def test_level_accept_arrays_adaptive_level_uses_grid(fitted) -> None:
    lthr, bthr, othr = fitted[11], fitted[12], fitted[13]
    rc: dict = {}
    for k, rate in enumerate(D34.RATE_GRID):
        rows = {}
        for i in range(D34.MIN_LOOK, len(D34.LOOKS)):
            rows[str(i)] = {
                "lv": {"q99": 0.0 if k == 0 else 1e9},
                "yt": {"q99": 1e9},
                "yc": {"q99": 1e9},
                "own": {"q95": 1e9},
            }
        rc[str(rate)] = rows
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(401))
    sp = dict(D34.METHOD_SPEC["EB_X_ACDGLRS_AR_RA"])
    cache: dict = {}
    raw, acc = D34.level_accept_arrays(h, 4, sp, lthr, bthr, othr, rc, cache)
    st = D31.level_stat_arrays(h, 4, cache)
    bucket = D33.bucket_index(st["bg_rate"], "nearest_log")
    # 0.5 % 버킷(인덱스 0)만 수준 z 문턱 0.0 — 다른 버킷은 1e9 로 막았다
    expect = (bucket == 0) & (st["z"] > 0.0) & (st["bg_rate"] <= D34.BG_LEVEL)
    assert np.array_equal(acc, expect)
    assert (bucket == 0).any() and (bucket > 0).any()


def test_level_accept_arrays_off_matches_day33_ar(fitted) -> None:
    lthr, bthr, othr, rc = fitted[11], fitted[12], fitted[13], fitted[14]
    h, _ = OG.simulate_scenario("B1", 250, np.random.default_rng(402))
    sp = dict(D34.METHOD_SPEC["EB_X_ACDGLRS_AR_RA"])
    sp["adapt_level"] = False
    raw, acc = D34.level_accept_arrays(h, 4, sp, lthr, bthr, othr, rc, {})
    raw33, acc33 = D33.level_accept_arrays(
        h, 4, D33.METHOD_SPEC["EB_X_ACDGLRS_AR"], lthr, bthr, othr, rc, {}
    )
    assert np.array_equal(raw, raw33) and np.array_equal(acc, acc33)
    assert raw.dtype == bool and acc.dtype == bool
    assert raw.shape == acc.shape == (250, 12)
    assert not (acc & ~raw).any()


# ── 4. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_anchor_fields_and_bounds(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(403))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D34.METHOD_SPEC:
        r = D34.evaluate_method(h, m, nm, bm, *a, cache={})
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D34.N_MAX
        assert 0.0 <= r["anchor_stream_pct"] <= 100.0
        assert r["anchor_stream_pct"] <= r["level_stream_pct"] + 1e-9
        assert r["level_stream_pct"] <= r["raw_stream_pct"] + 1e-9
        assert 0.0 <= r["anchor_cell_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_anchor_gate_and_look_from_directions(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(404))
    nm, bm = OG._masks("B1")
    r50 = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA_BG50", nm, bm, *a, cache={})
    r60 = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA", nm, bm, *a, cache={})
    r100 = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA_BG100", nm, bm, *a, cache={})
    assert r50["anchor_stream_pct"] <= r60["anchor_stream_pct"] + 1e-9
    assert r60["anchor_stream_pct"] <= r100["anchor_stream_pct"] + 1e-9
    assert r50["power_any"] <= r60["power_any"] + 1e-9
    assert r60["power_any"] <= r100["power_any"] + 1e-9
    r42 = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA_FROM4", nm, bm, *a, cache={})
    r62 = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA_FROM5", nm, bm, *a, cache={})
    assert r62["anchor_stream_pct"] <= r42["anchor_stream_pct"] + 1e-9
    assert r42["anchor_stream_pct"] <= r60["anchor_stream_pct"] + 1e-9


def test_anchor_rule_detects_more_than_day33_on_b1(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(405))
    nm, bm = OG._masks("B1")
    ar = D34.evaluate_method(h, "EB_X_ACDGLRS_AR", nm, bm, *a, cache={})
    ra = D34.evaluate_method(h, "EB_X_ACDGLRS_AR_RA", nm, bm, *a, cache={})
    assert ra["anchor_stream_pct"] > 0.0
    assert ra["power_any"] >= ar["power_any"] - 1e-9
    assert ra["mean_runs"] <= ar["mean_runs"] + 1e-9


def test_delegated_rule_matches_day33(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr, rc, anchor_tables) = fitted
    h, _ = OG.simulate_scenario("G2", 120, np.random.default_rng(406))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r34 = D34.evaluate_method(
        h, "EB_X_ACDGLRS_AR", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc,
        loo_thr, {}, pd_pars, gthr, sthr, lthr, bthr, othr, rc, anchor_tables, {},
    )
    r33 = D33.evaluate_method(
        h, "EB_X_ACDGLRS_AR", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc,
        loo_thr, {}, pd_pars, gthr, sthr, lthr, bthr, othr, rc, {},
    )
    assert abs(r34["p_block"] - r33["p_block"]) < 1e-9
    assert abs(r34["mean_runs"] - r33["mean_runs"]) < 1e-9


def test_anchor_profile_structure(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr, rc, anchor_tables) = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    hists = {
        "G3": OG.simulate_scenario("G3", 80, np.random.default_rng(407))[0],
        "B4": OG.simulate_scenario("B4", 80, np.random.default_rng(408))[0],
    }
    orig = D34.PROFILE_SCENARIOS
    try:
        D34.PROFILE_SCENARIOS = ("G3", "B4")
        prof = D34.anchor_profile(
            hists, tables, gthr, sthr, lthr, bthr, othr, rc, anchor_tables
        )
    finally:
        D34.PROFILE_SCENARIOS = orig
    looks = {str(i) for i in range(D34.MIN_LOOK, len(D34.LOOKS))}
    for p in prof.values():
        assert 0.0 <= p["stop_pct"] <= 100.0 and p["mean_runs"] <= D34.N_MAX
        assert p["anchor_stream_pct"] <= p["lv_stream_pct"] + 1e-9
        assert set(p["stop_by_look"]) == {str(i) for i in range(len(D34.LOOKS))}
        assert set(p["anchor_by_look"]) == looks
        assert set(p["bg_median_pct"]) == {str(i) for i in range(len(D34.LOOKS))}
        # 살아 있는 스트림의 어느 열람 하나에서 판정 → stop_pct 와 대략 일치
        assert sum(p["stop_by_look"][lk] for lk in looks) > p["stop_pct"] - 1e-6
        for v in p["anchor_by_look"].values():
            assert 0.0 <= v <= 100.0


def test_drift_hist_at_matches_the_sweep_seed() -> None:
    a = D34.drift_hist_at(0.30, 60)
    groups = [(tuple(range(D34.M_FULL)), D34.THETA)]
    b, _ = OG.simulate_drift(
        groups, 0.30, D34.DRIFT_PHI, 60, np.random.default_rng(D34.SEED_BASE + 1000 + 5)
    )
    for x, y in zip(a, b, strict=False):
        assert np.array_equal(x, y)


def test_run_anchor_sweeps_shape(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr, rc, anchor_tables) = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_g = D34.SWEEP_SCNS, D34.SWEEP_SIGMAS
    try:
        D34.SWEEP_SCNS = ("G2", "B1")
        D34.SWEEP_SIGMAS = (0.30,)
        hists = {}
        for k, scn in enumerate(("G2", "B1")):
            rng = np.random.default_rng(140 + k)
            hists[scn] = OG.simulate_scenario(scn, 60, rng)[0]
        out = D34.run_anchor_sweeps(
            60, tables, gthr, sthr, lthr, bthr, othr, rc, anchor_tables, hists,
            groups=("bg_max", "rho"),
        )
    finally:
        D34.SWEEP_SCNS, D34.SWEEP_SIGMAS = orig_s, orig_g
    assert out["scenarios"] == ["G2", "B1"] and out["sigmas"] == [0.3]
    assert set(out) == {"scenarios", "sigmas", "bg_max", "rho"}
    assert [r["label"] for r in out["bg_max"]] == [
        "bg_050",
        "bg_060",
        "bg_075",
        "bg_100",
        "bg_none",
    ]
    assert [r["label"] for r in out["rho"]] == ["rho_x", "rho_none", "rho_margin"]
    for group in ("bg_max", "rho"):
        for row in out[group]:
            assert "label" in row and "spec" in row
            for k in ("G2", "B1", "S30", "G2_lv", "B1_lv", "G2_anc", "B1_anc"):
                assert 0.0 <= row[k] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D34.SCENARIO_ORDER:
        good = D34.SCENARIOS[s]["good"]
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
    r = D34.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D34.N_MAX))


# ── 5. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D34.ALL_METHODS
    grid = {}
    for s in D34.SCENARIO_ORDER:
        good = D34.SCENARIOS[s]["good"]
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
                    anchor_stream_pct=0.0,
                    anchor_cell_pct=0.0,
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
        scenario_order=D34.SCENARIO_ORDER,
        methods=list(D34.METHODS),
        extra_methods=list(D34.EXTRA_METHODS),
    )


def test_gate34_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G34.evaluate(rep)
    assert ev["total_cells"] == 80
    # α edge·α norm·α drift·α burst·오귀인 5칸 × 10규칙
    assert ev["green_cells"] == 50
    for m in D34.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G34.RECOMMENDED == ("EB_X_ACDGLRS_AR_RA",)
    assert G34.STANDING == ("EB_X_ACDGLRS_AR",)
    assert G34.NEW_RULES == ("EB_X_ACDGLRS_AR_RA",)
    assert len(ev["criteria"]) == 8


def test_gate34_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G34.metrics_for(rep, "EB_X_ACDGLRS_AR_RA")
    assert set(met) == set(G34.CRIT_KEYS)
    assert len(G34.IID_KEYS) == 3 and len(G34.NONSTATIONARY_KEYS) == 5


def test_gate34_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G34.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 1
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate34_shares_criteria_limits_with_day33() -> None:
    lim34 = {c[0]: (c[1], c[2], c[3]) for c in G34.CRITERIA}
    lim33 = {c[0]: (c[1], c[2], c[3]) for c in G33.CRITERIA}
    lim32 = {c[0]: (c[1], c[2], c[3]) for c in G32.CRITERIA}
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    assert lim34 == lim33 == lim32 == lim29
