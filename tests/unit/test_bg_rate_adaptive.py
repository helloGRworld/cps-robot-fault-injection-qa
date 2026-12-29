"""무선 FW QA #33 — 배경 비율에 맞춘 적응 문턱 테스트."""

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
    rate_cal = D33.build_rate_calibration(400, D33.RATE_SEED)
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
    )


def _args(t):
    """fitted 15-tuple → evaluate_method 의 tables 뒤 위치 인자."""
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
    )


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day32_contract() -> None:
    assert D33.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D33.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D33.M_FULL == 12 and D33.N_MAX == 765 and D33.THETA_OK == 2.0
    assert len(D33.SCENARIO_ORDER) == 9 and len(D33.GOOD_SCENARIOS) == 4
    assert D33.METHODS == (
        "OBF",
        "KD15",
        "EB_X",
        "EB_X_DS",
        "EB_X_AC",
        "EB_X_ACDGC",
        "EB_X_ACDGLR",
        "EB_X_ACDGLRS",
        "EB_X_ACDGLRS_AR",
    )
    assert len(D33.METHODS) == 9 and len(D33.EXTRA_METHODS) == 15
    assert set(D33.ALL_METHODS) == set(D33.METHODS) | set(D33.EXTRA_METHODS)
    assert len(set(D33.ALL_METHODS)) == len(D33.ALL_METHODS)
    for m in D33.ALL_METHODS:
        assert m in D33.METHOD_LABELS and m in D33.METHOD_ERROR
    # #33 격자 설정
    assert D33.RATE_GRID == (0.005, 0.010, 0.015, 0.020)
    assert D33.RATE_REPS == 8000 and D33.RATE_SEED == 20261290
    assert D33.RATE_SCHEMES == ("nearest_log", "ceil", "floor")
    assert D33.RATE_SCHEME == "nearest_log"
    assert D33.AR_QUIET_Q == "q99" and D33.AR_OWN_Q == "q95"
    assert D33.EARLY_QLABELS == ("q95", "q90") and D33.EARLY_UNTIL == 3
    assert D33.ADAPT_FROM_GRID == (2, 3, 4, 5, 6)
    assert D33.MIN_LOOK == 2 and D33.MAP_TOP == "q95" and D33.ADAPT_K == 2.0
    assert D33.LV_SMOOTH == 0.5 and D33.LEVEL_Q == "q99"
    assert D33.OWN_Q == "q95" and D33.BG_QUIET_Q == "q95"
    assert D33.BG_LEVEL == 0.010
    assert D33.SWEEP_SCNS == ("G1", "G2", "G3", "B1", "B4")
    assert D33.SWEEP_SIGMAS == (0.30, 0.45)
    assert D33.SWEEP_PART_A == ("scheme", "scope")
    assert D33.SWEEP_PART_B == ("own_q", "bg_q")
    assert D33.SWEEP_PART_C == ("adapt_from", "early")
    # 위임: #18~#29 → #29, #30 → #30, #31 → #31, #32 → #32
    assert set(D33.DELEGATED_29) <= set(D30.DELEGATED)
    assert set(D33.DELEGATED_30) <= set(D30.METHOD_SPEC)
    assert set(D33.DELEGATED_31) <= set(D31.METHOD_SPEC)
    assert set(D33.DELEGATED_32) <= set(D32.METHOD_SPEC)
    sets = (
        set(D33.DELEGATED_29),
        set(D33.DELEGATED_30),
        set(D33.DELEGATED_31),
        set(D33.DELEGATED_32),
    )
    for k in range(len(sets)):
        for j in range(k + 1, len(sets)):
            assert sets[k] & sets[j] == set()
    assert set(D33.METHOD_SPEC) == set(D33.ALL_METHODS) - set(D33.DELEGATED)
    assert "EB_X_ACDGLRS" in D33.DELEGATED_32
    assert "EB_X_ACDGLRS_AR" in D33.METHOD_SPEC


def test_rate_specs_match_the_claims() -> None:
    s = D33.METHOD_SPEC
    rec = s["EB_X_ACDGLRS_AR"]
    assert rec["level_mode"] == "reset" and rec["level_q"] == "q99"
    assert rec["own_q"] == "q95" and rec["quiet_q"] == "q99"
    assert rec["bg_level"] == 0.010
    assert rec["adapt_level"] is False
    assert rec["adapt_bg"] is True and rec["adapt_own"] is True
    assert rec["scheme"] == "nearest_log" and rec["adapt_from"] == 2
    assert rec["early_q"] is None
    assert s["EB_X_ACDGLRS_AR_Q95"]["quiet_q"] == "q95"
    assert s["EB_X_ACDGLRS_AR_CEIL"]["scheme"] == "ceil"
    assert s["EB_X_ACDGLRS_AR_FLOOR"]["scheme"] == "floor"
    lv = s["EB_X_ACDGLRS_AR_LV"]
    assert lv["adapt_level"] is True and lv["adapt_bg"] is False
    assert lv["adapt_own"] is False
    assert s["EB_X_ACDGLRS_AR_BG"]["adapt_bg"] is True
    assert s["EB_X_ACDGLRS_AR_BG"]["adapt_own"] is False
    assert s["EB_X_ACDGLRS_AR_OWN"]["adapt_own"] is True
    assert s["EB_X_ACDGLRS_AR_OWN"]["adapt_bg"] is False
    all3 = s["EB_X_ACDGLRS_AR_ALL"]
    assert all3["adapt_level"] and all3["adapt_bg"] and all3["adapt_own"]
    assert s["EB_X_ACDGLRS_AR_F5"]["adapt_from"] == 5
    assert s["EB_X_ACDGLRS_AR_F6"]["adapt_from"] == 6
    assert s["EB_X_ACDGLRS_AR_OWNQ90"]["own_q"] == "q90"
    assert s["EB_X_ACDGLRS_AR_OWNQ99"]["own_q"] == "q99"
    assert s["EB_X_ACDGLRS_E95"]["early_q"] == "q95"
    assert s["EB_X_ACDGLRS_E95"]["adapt_bg"] is False
    assert s["EB_X_ACDGLRS_E90"]["early_q"] == "q90"
    ae = s["EB_X_ACDGLRS_AR_E95"]
    assert ae["early_q"] == "q95" and ae["adapt_bg"] is True
    assert s["EB_X_ACDGLRS_AR_GUARD"]["level_mode"] == "guard"
    for m, spec in s.items():
        assert spec["level_mode"] in D33.LEVEL_MODES
        assert spec["level_q"] in D33.QLABEL
        assert spec["scheme"] in D33.RATE_SCHEMES
        if spec["own_q"] is not None:
            assert spec["own_q"] in D33.QLABEL
        if spec["quiet_q"] is not None:
            assert spec["quiet_q"] in D33.QLABEL
        if spec["early_q"] is not None:
            assert spec["early_q"] in D33.EARLY_QLABELS
        assert m in D33.EXTRA_METHODS or m == "EB_X_ACDGLRS_AR"


# ── 2. 배경 비율 격자 캘리브레이션 ───────────────────────────────────────────
def test_build_rate_calibration_shape_and_quantile_order(fitted) -> None:
    rc = fitted[14]
    assert set(rc) == {str(r) for r in D33.RATE_GRID}
    for rate in rc:
        rows = rc[rate]
        assert set(rows) == {str(i) for i in range(D33.MIN_LOOK, len(D33.LOOKS))}
        for i, row in rows.items():
            assert row["n"] == D33.LOOKS[int(i)]
            assert row["n_streams"] == 400
            assert set(row["lv"]) == set(D33.LEVEL_QLABELS)
            assert (
                set(row["yt"]) == set(row["yc"]) == set(row["own"])
                == set(D33.QLABEL)
            )
            for stat in ("yt", "yc", "own"):
                vals = [row[stat][q] for q in ("q50", "q75", "q90", "q95", "q99")]
                assert all(np.isfinite(vals))
                assert all(a <= b + 1e-9 for a, b in zip(vals, vals[1:], strict=False))
            lvals = [row["lv"][q] for q in D33.LEVEL_QLABELS]
            assert all(np.isfinite(lvals))
            assert all(a <= b + 1e-9 for a, b in zip(lvals, lvals[1:], strict=False))


def test_bucket_index_schemes() -> None:
    bg = np.array([[0.0, 0.005, 0.0075, 0.01], [0.0125, 0.015, 0.0175, 0.02]])
    ceil = D33.bucket_index(bg, "ceil")
    floor = D33.bucket_index(bg, "floor")
    near = D33.bucket_index(bg, "nearest_log")
    assert ceil.shape == floor.shape == near.shape == bg.shape
    assert ceil.dtype == floor.dtype == near.dtype == np.int32
    # 0 → 첫 격자, 2 % 이상 → 마지막 격자로 잘린다
    assert ceil[0, 0] == floor[0, 0] == near[0, 0] == 0
    assert ceil[1, 3] == floor[1, 3] == near[1, 3] == 3
    # 0.75 %(격자 사이)는 올림 1.0 %, 내림 0.5 % — 로그 최근접은 둘 중 하나
    assert ceil[0, 2] == 1 and floor[0, 2] == 0 and near[0, 2] in (0, 1)
    # 1.25 % → 올림 1.5 %, 내림 1.0 %
    assert ceil[1, 0] == 2 and floor[1, 0] == 1
    # 격자 위의 값은 그 격자
    assert ceil[0, 1] == floor[0, 1] == near[0, 1] == 0
    assert ceil[0, 3] == floor[0, 3] == near[0, 3] == 1
    with pytest.raises(ValueError):
        D33.bucket_index(bg, "unknown")


def test_rate_threshold_arrays_and_scalar() -> None:
    rc = {
        "0.005": {"2": {"lv": {"q99": 1.0}, "yt": {"q95": 2.0}, "yc": {"q95": 3.0}}},
        "0.01": {"2": {"lv": {"q99": 4.0}, "yt": {"q95": 5.0}, "yc": {"q95": 6.0}}},
        "0.015": {"2": {"lv": {"q99": 7.0}, "yt": {"q95": 8.0}, "yc": {"q95": 9.0}}},
        "0.02": {"2": {"lv": {"q99": 10.0}, "yt": {"q95": 11.0}, "yc": {"q95": 12.0}}},
    }
    b = np.array([[0, 1], [2, 3]], dtype=np.int32)
    arr = D33.rate_threshold_arrays(rc, 2, "yc", "q95", b)
    assert np.array_equal(arr, np.array([[3.0, 6.0], [9.0, 12.0]]))
    assert D33.rate_threshold_scalar(rc, 2, "lv", "q99", 0.015) == 7.0


# ── 3. 적응 인정 ─────────────────────────────────────────────────────────────
def test_adaptive_off_matches_day32_base(fitted) -> None:
    lthr, bthr, othr, rc = fitted[11], fitted[12], fitted[13], fitted[14]
    h, _ = OG.simulate_scenario("B1", 250, np.random.default_rng(330))
    cache: dict = {}
    raw, acc = D33.level_accept_arrays(
        h, 4, D33.D32.METHOD_SPEC["EB_X_ACDGLRS"], lthr, bthr, othr, rc, cache
    )
    raw32, acc32 = D32.level_accept_arrays(
        h, 4, D32.METHOD_SPEC["EB_X_ACDGLRS"], lthr, bthr, othr, {}
    )
    assert np.array_equal(raw, raw32) and np.array_equal(acc, acc32)
    assert raw.dtype == bool and acc.dtype == bool
    assert raw.shape == acc.shape == (250, 12)
    assert not (acc & ~raw).any()


def test_adaptive_threshold_selection_uses_bucket(fitted) -> None:
    """격자 문턱이 스트림의 배경 비율 버킷을 따라 고르게 쓰이는지."""
    lthr, bthr, othr = fitted[11], fitted[12], fitted[13]
    rc = {}
    for k, rate in enumerate(D33.RATE_GRID):
        rows = {}
        for i in range(D33.MIN_LOOK, len(D33.LOOKS)):
            rows[str(i)] = {
                "lv": {"q99": 0.0},
                "yt": {"q95": 1e9 if k == 0 else -1e9},
                "yc": {"q95": 1e9},
                "own": {"q95": 1e9},
            }
        rc[str(rate)] = rows
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(331))
    sp = dict(D33.METHOD_SPEC["EB_X_ACDGLRS_AR_Q95"])
    cache: dict = {}
    raw, acc = D33.level_accept_arrays(h, 4, sp, lthr, bthr, othr, rc, cache)
    st = D31.level_stat_arrays(h, 4, cache)
    bucket = D33.bucket_index(st["bg_rate"], "nearest_log")
    # 0.5 % 버킷(인덱스 0)만 배경 시간 산포 문턱을 통과하도록 만든 가짜 표
    # (자기 산포 문턱도 가짜 표라 모든 버킷에서 1e9 = 항상 통과)
    expect = raw & (bucket == 0) & (st["bg_rate"] <= D33.BG_LEVEL)
    assert np.array_equal(acc, expect)
    assert (bucket == 0).any() and (bucket > 0).any()


def test_early_look_only_relaxes_first_looks(fitted) -> None:
    lthr, bthr, othr, rc = fitted[11], fitted[12], fitted[13], fitted[14]
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(332))
    sp = dict(D33.METHOD_SPEC["EB_X_ACDGLRS_E95"])
    sp["adapt_bg"] = sp["adapt_own"] = True
    sp["quiet_q"] = D33.AR_QUIET_Q
    base = dict(sp)
    base["early_q"] = None
    c1: dict = {}
    c2: dict = {}
    _, a3 = D33.level_accept_arrays(h, 3, sp, lthr, bthr, othr, rc, c1)
    _, b3 = D33.level_accept_arrays(h, 3, base, lthr, bthr, othr, rc, c2)
    _, a5 = D33.level_accept_arrays(h, 5, sp, lthr, bthr, othr, rc, c1)
    _, b5 = D33.level_accept_arrays(h, 5, base, lthr, bthr, othr, rc, c2)
    assert a3.sum() >= b3.sum()
    assert np.array_equal(a5, b5)


def test_adapt_from_skips_earlier_looks(fitted) -> None:
    lthr, bthr, othr, rc = fitted[11], fitted[12], fitted[13], fitted[14]
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(333))
    base = dict(D32.METHOD_SPEC["EB_X_ACDGLRS"])
    base.update(adapt_bg=False, adapt_own=False, scheme="nearest_log",
                adapt_from=2, early_q=None, early_until=3)
    late = dict(D33.METHOD_SPEC["EB_X_ACDGLRS_AR_F6"])
    _, a3 = D33.level_accept_arrays(h, 3, late, lthr, bthr, othr, rc, {})
    _, b3 = D33.level_accept_arrays(h, 3, base, lthr, bthr, othr, rc, {})
    assert np.array_equal(a3, b3)
    _, a6 = D33.level_accept_arrays(h, 6, late, lthr, bthr, othr, rc, {})
    _, b6 = D33.level_accept_arrays(h, 6, base, lthr, bthr, othr, rc, {})
    assert a6.sum() >= b6.sum()


def test_level_accept_raises_before_min_look() -> None:
    lthr = {i: {"q99": 0.0} for i in range(D33.MIN_LOOK, len(D33.LOOKS))}
    bthr = {
        i: {"yt_q95": 1e9, "yc_q95": 1e9}
        for i in range(D33.MIN_LOOK, len(D33.LOOKS))
    }
    othr = {i: {"q95": 1e9} for i in range(D33.MIN_LOOK, len(D33.LOOKS))}
    h, _ = OG.simulate_scenario("G1", 60, np.random.default_rng(334))
    sp = D33.METHOD_SPEC["EB_X_ACDGLRS_AR"]
    with pytest.raises(KeyError):
        D33.level_accept_arrays(h, 1, sp, lthr, bthr, othr, {}, {})


# ── 4. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_rate_rules_fields_and_bounds(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(335))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    for m in D33.METHOD_SPEC:
        r = D33.evaluate_method(h, m, nm, bm, *a, cache={})
        assert 0.0 <= r["p_block"] <= 100.0 and r["mean_runs"] <= D33.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert 0.0 <= r["level_stream_pct"] <= 100.0
        assert 0.0 <= r["raw_stream_pct"] <= 100.0
        assert r["level_stream_pct"] <= r["raw_stream_pct"] + 1e-9
        assert 0.0 <= r["level_cell_pct"] <= 100.0
        assert 0.0 <= r["level_look_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])


def test_delegated_rule_matches_day32(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr, rc) = fitted
    h, _ = OG.simulate_scenario("G2", 120, np.random.default_rng(336))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r33 = D33.evaluate_method(
        h, "EB_X_ACDGLRS", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, othr, rc, {},
    )
    r32 = D32.evaluate_method(
        h, "EB_X_ACDGLRS", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr,
        {}, pd_pars, gthr, sthr, lthr, bthr, othr, {},
    )
    assert abs(r33["p_block"] - r32["p_block"]) < 1e-9
    assert abs(r33["mean_runs"] - r32["mean_runs"]) < 1e-9


def test_adaptive_scope_and_early_look_directions(fitted) -> None:
    a = _args(fitted)
    hb1, _ = OG.simulate_scenario("B1", 250, np.random.default_rng(337))
    nm, bm = OG._masks("B1")
    base = D33.evaluate_method(hb1, "EB_X_ACDGLRS", nm, bm, *a, cache={})
    ar = D33.evaluate_method(hb1, "EB_X_ACDGLRS_AR", nm, bm, *a, cache={})
    all3 = D33.evaluate_method(hb1, "EB_X_ACDGLRS_AR_ALL", nm, bm, *a, cache={})
    e95 = D33.evaluate_method(hb1, "EB_X_ACDGLRS_E95", nm, bm, *a, cache={})
    assert ar["level_stream_pct"] >= base["level_stream_pct"]
    assert ar["power_any"] >= base["power_any"] - 1e-9
    # 수준 z 적응을 더해도 결과가 같다(inert)
    assert abs(all3["p_block"] - ar["p_block"]) < 1e-9
    assert abs(all3["mean_runs"] - ar["mean_runs"]) < 1e-9
    # 이른 열람 완화는 인정은 늘리지만 탐지력은 그대로
    assert e95["level_stream_pct"] >= base["level_stream_pct"] - 1e-9
    assert abs(e95["power_any"] - base["power_any"]) < 1e-9


def test_evaluate_power_and_wrong_reason_with_bad_metric(fitted) -> None:
    a = _args(fitted)
    h, _ = OG.simulate_scenario("B1", 250, np.random.default_rng(338))
    nm, bm = OG._masks("B1")
    r = D33.evaluate_method(h, "EB_X_ACDGLRS_AR", nm, bm, *a, cache={})
    assert 0.0 <= r["power_any"] <= 100.0
    assert 0.0 <= r["miss_pct"] <= 100.0
    assert r["power_any"] + r["miss_pct"] == pytest.approx(100.0)
    assert r["wrong_reason"] >= 0.0 and r["fdr"] >= 0.0


# ── 5. 진단 · 스윕 ───────────────────────────────────────────────────────────
def test_rate_profile_keys_and_bounds(fitted) -> None:
    lthr, bthr, othr, rc = fitted[11], fitted[12], fitted[13], fitted[14]
    g2, _ = OG.simulate_scenario("G2", 100, np.random.default_rng(339))
    b1, _ = OG.simulate_scenario("B1", 100, np.random.default_rng(340))
    orig = D33.PROFILE_SCENARIOS
    try:
        D33.PROFILE_SCENARIOS = ("G2", "B1")
        prof = D33.rate_profile({"G2": g2, "B1": b1}, rc, lthr, bthr, othr)
    finally:
        D33.PROFILE_SCENARIOS = orig
    for p in prof.values():
        for k in ("raw_stream_pct", "base_stream_pct", "ad_stream_pct"):
            assert 0.0 <= p[k] <= 100.0
        assert p["ad_stream_pct"] <= p["raw_stream_pct"] + 1e-9
        assert p["base_stream_pct"] <= p["raw_stream_pct"] + 1e-9
        looks = {str(i) for i in range(D33.MIN_LOOK, len(D33.LOOKS))}
        assert set(p["raw_by_look"]) == looks
        assert set(p["base_by_look"]) == looks
        assert set(p["ad_by_look"]) == looks
        assert set(p["bucket_share_by_look"]) == looks
        for lk in looks:
            shares = p["bucket_share_by_look"][lk]
            assert set(shares) == {f"{r:.3f}" for r in D33.RATE_GRID}
            assert sum(shares.values()) == pytest.approx(100.0, abs=1e-6)
            assert 0.0 <= p["ad_by_look"][lk] <= 100.0
        assert "bg_rate_med_pct" in p["bucket_median_by_look"]["7"]


def test_drift_hist_at_matches_the_sweep_seed() -> None:
    a = D33.drift_hist_at(0.30, 60)
    groups = [(tuple(range(D33.M_FULL)), D33.THETA)]
    b, _ = OG.simulate_drift(
        groups, 0.30, D33.DRIFT_PHI, 60, np.random.default_rng(D33.SEED_BASE + 1000 + 5)
    )
    for x, y in zip(a, b, strict=False):
        assert np.array_equal(x, y)


def test_run_rate_sweeps_shape(fitted) -> None:
    (eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, pd_pars, tbl, gthr, sthr,
     lthr, bthr, othr, rc) = fitted
    tables = (eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, pd_pars)
    orig_s, orig_g = D33.SWEEP_SCNS, D33.SWEEP_SIGMAS
    try:
        D33.SWEEP_SCNS = ("G2", "B1")
        D33.SWEEP_SIGMAS = (0.30,)
        hists = {}
        for k, scn in enumerate(("G2", "B1")):
            rng = np.random.default_rng(140 + k)
            hists[scn] = OG.simulate_scenario(scn, 60, rng)[0]
        out = D33.run_rate_sweeps(
            60, tables, gthr, sthr, lthr, bthr, othr, rc, hists,
            groups=("scheme", "early"),
        )
    finally:
        D33.SWEEP_SCNS, D33.SWEEP_SIGMAS = orig_s, orig_g
    assert out["scenarios"] == ["G2", "B1"] and out["sigmas"] == [0.3]
    assert set(out) == {"scenarios", "sigmas", "scheme", "early"}
    assert [r["label"] for r in out["scheme"]] == [
        f"scheme_{s}" for s in D33.RATE_SCHEMES
    ]
    assert [r["label"] for r in out["early"]] == [
        "early_none",
        "early_q95",
        "early_q90",
    ]
    for group in ("scheme", "early"):
        for row in out[group]:
            assert "label" in row and "spec" in row
            for k in ("G2", "B1", "S30", "G2_lv", "B1_lv"):
                assert 0.0 <= row[k] <= 100.0


def test_pooled_reliability_formula() -> None:
    grid = {}
    for s in D33.SCENARIO_ORDER:
        good = D33.SCENARIOS[s]["good"]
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
    r = D33.pooled_reliability(grid, "X")
    assert r["false_alarm"] == pytest.approx(2.0)
    assert r["detection"] == pytest.approx(60.0)
    assert r["miss"] == pytest.approx(40.0)
    assert r["ppv"] == pytest.approx(100.0 * 60.0 / 62.0)
    assert r["savings"] == pytest.approx(100.0 * (1.0 - 700.0 / D33.N_MAX))


# ── 6. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D33.ALL_METHODS
    grid = {}
    for s in D33.SCENARIO_ORDER:
        good = D33.SCENARIOS[s]["good"]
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
        scenario_order=D33.SCENARIO_ORDER,
        methods=list(D33.METHODS),
        extra_methods=list(D33.EXTRA_METHODS),
    )


def test_gate33_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G33.evaluate(rep)
    assert ev["total_cells"] == 72
    # α edge·α norm·α drift·α burst·오귀인 5칸 × 9규칙
    assert ev["green_cells"] == 45
    for m in D33.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G33.RECOMMENDED == ("EB_X_ACDGLRS_AR",)
    assert G33.STANDING == ("EB_X_ACDGLRS",)
    assert G33.NEW_RULES == ("EB_X_ACDGLRS_AR",)
    assert len(ev["criteria"]) == 8


def test_gate33_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G33.metrics_for(rep, "EB_X_ACDGLRS_AR")
    assert set(met) == set(G33.CRIT_KEYS)
    assert len(G33.IID_KEYS) == 3 and len(G33.NONSTATIONARY_KEYS) == 5


def test_gate33_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G33.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 1
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate33_shares_criteria_limits_with_day32() -> None:
    lim33 = {c[0]: (c[1], c[2], c[3]) for c in G33.CRITERIA}
    lim32 = {c[0]: (c[1], c[2], c[3]) for c in G32.CRITERIA}
    lim29 = {c[0]: (c[1], c[2], c[3]) for c in G29.CRITERIA}
    assert lim33 == lim32 == lim29
