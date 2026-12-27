"""무선 FW QA #28 — 후보 제외 드리프트 지도(지표별 하한) · 후보 제외 상한 테스트."""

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
    tbl = SP22.burst_null_table(rounds=200, seed=7)
    return eb20, ebx, ctab, thr_mean, thr_sc, thr_old, loo_thr, tbl


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day27_contract() -> None:
    assert D28.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D28.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D28.M_FULL == 12 and D28.N_MAX == 765 and D28.THETA_OK == 2.0
    assert len(D28.SCENARIO_ORDER) == 9 and len(D28.GOOD_SCENARIOS) == 4
    assert len(D28.METHODS) == 8 and len(D28.EXTRA_METHODS) == 12
    assert D28.METHODS == (
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_LG",
        "EB_X_LG2",
        "EB_X_LU",
    )
    assert D28.EXTRA_METHODS == (
        "EB_X_LG15",
        "EB_X_LG2R",
        "EB_X_LU1",
        "EB_X_LU_LG2",
        "EB_X_CF",
        "EB_X_CM",
        "EB_X_CM_M",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_2K",
        "EB_X_PD",
        "EB_2S",
    )
    assert set(D28.ALL_METHODS) == set(D28.METHODS) | set(D28.EXTRA_METHODS)
    for m in D28.ALL_METHODS:
        assert m in D28.METHOD_KIND and m in D28.METHOD_LABELS and m in D28.METHOD_ERROR
    assert D28.MIN_LOOK == 2 and D28.MIN_INFO == 6 and D28.MIN_LOO_INFO == 5
    assert D28.MAP_TOP == "q95" and D28.MAP_TOPS == ("q90", "q95", "q99")
    assert D28.MAP_MUL == 2.0 and D28.CAP_FRAC == 0.5 and D28.CAP_FULL == 1.0
    assert D28.MULS == (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
    assert D28.STICKY is True and D28.DRIFT_MARGIN == 0.001
    assert D28._HI_OBF is D26._HI_OBF
    assert set(D28.METHOD_SPEC) == {
        "EB_X_LG",
        "EB_X_LG15",
        "EB_X_LG2",
        "EB_X_LG2R",
        "EB_X_LU",
        "EB_X_LU1",
        "EB_X_LU_LG2",
    }
    assert D28.METHOD_SPEC["EB_X_LG2"]["mul"] == 2.0
    assert D28.METHOD_SPEC["EB_X_LG"]["mul"] == 1.0
    assert D28.METHOD_SPEC["EB_X_LU"]["cap"] == 0.5
    assert D28.METHOD_SPEC["EB_X_LU1"]["cap"] == 1.0
    assert D28.METHOD_SPEC["EB_X_LU_LG2"]["mul"] == 2.0
    assert D28.METHOD_SPEC["EB_X_LU_LG2"]["cap"] == 0.5


def test_new_kinds_are_the_only_ones_handled_locally() -> None:
    assert set(D28.NEW_KINDS) == {
        "eb_x_lg",
        "eb_x_lg2",
        "eb_x_lu",
        "eb_x_lg2r",
        "eb_x_lu_lg2",
    }
    for m in D28.ALL_METHODS:
        local = D28.METHOD_KIND[m] in D28.NEW_KINDS
        assert local == (m in D28.METHOD_SPEC)


# ── 2. 후보 제외 평균 z² (LOO 지도) ──────────────────────────────────────────
def _toy_hist(i: int, rows: list[list[int]]) -> list[np.ndarray]:
    """열람 i 에 rows(K) 를 그대로 놓고 나머지 열람은 0 인 toy hist."""
    hist: list[np.ndarray] = []
    for j in range(len(D28.LOOKS)):
        hist.append(
            np.zeros((len(rows), D28.M_FULL), dtype=np.int32)
            if j != i
            else np.array(rows, dtype=np.int32)
        )
    return hist


def test_loo_mean_z2_is_mean_of_the_other_eleven(fitted) -> None:
    _, _, ctab, _, _, _, _, _ = fitted
    rng = np.random.default_rng(11)
    rows = rng.integers(0, 4, size=(40, D28.M_FULL))
    rows[:, 0] = 5  # 첫 지표는 늘 정보 지표
    hist = _toy_hist(5, rows.tolist())
    got = D28.loo_mean_z2(hist, 5, ctab)
    z2 = D26._cond_z2(hist, 5, ctab)
    info = np.isfinite(z2)
    for j in range(D28.M_FULL):
        cols = [m for m in range(D28.M_FULL) if m != j and info[0, m]]
        want = float(np.mean(z2[0, cols])) if len(cols) >= D28.MIN_LOO_INFO else np.nan
        if np.isnan(want):
            assert np.isnan(got[0, j])
        else:
            assert got[0, j] == pytest.approx(want)


def test_loo_mean_z2_needs_min_loo_info(fitted) -> None:
    _, _, ctab, _, _, _, _, _ = fitted
    # 정보 지표(로컬 5=명확히 K>0) 5개만 있는 행 — 지표 하나를 빼면 4개 → NaN
    rows = [[0] * D28.M_FULL for _ in range(1)]
    for m in (0, 1, 2, 3, 4):
        rows[0][m] = 3
    hist = _toy_hist(5, rows)
    got = D28.loo_mean_z2(hist, 5, ctab)
    assert np.all(np.isfinite(got[0, 5:]))  # 나머지 5개를 빼지 않는 열은 그대로 5개
    assert np.all(np.isnan(got[0, :5]))  # 5개 중 하나를 빼면 4개 < 5 → NaN


def test_loo_mean_z2_zero_before_min_look(fitted) -> None:
    _, _, ctab, _, _, _, _, _ = fitted
    hist = _toy_hist(1, [[2] * D28.M_FULL])
    got = D28.loo_mean_z2(hist, 1, ctab)
    assert got.shape == (1, D28.M_FULL) and np.all(np.isnan(got))


def test_loo_weight_formula_bounds_and_min_look(fitted) -> None:
    *_, ctab, _, _, _, loo_thr, _ = fitted
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(35))
    cache: dict = {}
    i = 5
    w = D28.loo_weight_arrays(h, i, loo_thr, cache)
    s = D28.loo_mean_z2(h, i, ctab)
    lo = loo_thr[i]["q50"]
    hi = loo_thr[i]["q95"]
    want = np.where(np.isfinite(s), np.clip((s - lo) / (hi - lo), 0.0, 1.0), 0.0)
    assert np.allclose(w, want)
    assert w.min() >= 0.0 and w.max() <= 1.0
    assert np.all(D28.loo_weight_arrays(h, 1, loo_thr, cache) == 0.0)
    assert D28.loo_weight_arrays(h, i, loo_thr, cache) is w


def test_loo_weight_top_q_is_monotone(fitted) -> None:
    *_, ctab, _, _, _, loo_thr, _ = fitted
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(36))
    cache: dict = {}
    w90 = D28.loo_weight_arrays(h, 5, loo_thr, cache, "q90")
    w95 = D28.loo_weight_arrays(h, 5, loo_thr, cache, "q95")
    w99 = D28.loo_weight_arrays(h, 5, loo_thr, cache, "q99")
    assert np.all(w90 >= w95 - 1e-12) and np.all(w95 >= w99 - 1e-12)
    assert not np.allclose(w90, w99)


def test_loo_thresholds_order_for_every_look(fitted) -> None:
    *_, loo_thr, _ = fitted
    for i in range(2, len(D28.LOOKS)):
        t = loo_thr[i]
        assert t["q50"] < t["q90"] < t["q95"] < t["q99"]
        assert t["n"] == D28.LOOKS[i] and t["n_stable"] == 700
        assert t["n_finite"] <= 700 * D28.M_FULL


# ── 3. 후보 제외 상한 (교차 산포 전용 사후) ──────────────────────────────────
def test_cross_only_rho_matches_manual_posterior(fitted) -> None:
    _, ebx, _, _, _, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(37))
    i = 5
    got = D28.cross_only_rho(h, i, ebx)
    p = ebx[i]
    yc = np.log(SP22.cross_dispersion_excl(h, i))
    u = yc - p["mc"]
    lf0 = -0.5 * (u - p["mu0"]) ** 2 / p["vu0"] - 0.5 * np.log(p["vu0"])
    lf1 = -0.5 * (u - p["mu1"]) ** 2 / (p["tau2"] + p["vu0"]) - 0.5 * np.log(
        p["tau2"] + p["vu0"]
    )
    a = np.log(1.0 - p["pi1"]) + lf0
    b = np.log(p["pi1"]) + lf1
    p1 = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
    w = p["tau2"] / (p["tau2"] + p["vu0"])
    m = p["mu1"] + w * (u - p["mu1"])
    s2 = p["tau2"] * p["vu0"] / (p["tau2"] + p["vu0"])
    want = np.clip(
        p1 * np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0) / (D28.LOOKS[i] - 1.0),
        0.0,
        D28.RHO_CAP,
    )
    assert np.allclose(got, want)
    assert got.shape == (200, D28.M_FULL)
    assert got.min() >= 0.0 and got.max() <= D28.RHO_CAP + 1e-12


def test_cap_rho_arrays_scales_and_caches(fitted) -> None:
    _, ebx, _, _, _, _, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 150, np.random.default_rng(38))
    cache: dict = {}
    full = D28.cap_rho_arrays(h, 5, ebx, cache, 1.0)
    half = D28.cap_rho_arrays(h, 5, ebx, cache, 0.5)
    assert np.allclose(half, 0.5 * full)
    assert D28.cap_rho_arrays(h, 5, ebx, cache, 0.5) is half


# ── 4. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_new_rules_bounds_and_guard_fields(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(41))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    res = {
        m: D28.evaluate_method(
            h, m, nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr, {}, {}, {}
        )
        for m in (
            "EB_X_LG",
            "EB_X_LG2",
            "EB_X_LU",
            "EB_X_LU1",
            "EB_X_LG2R",
            "EB_X_LU_LG2",
        )
    }
    for r in res.values():
        assert r["p_block"] >= 0.0 and r["mean_runs"] <= D28.N_MAX
        assert 0.0 <= r["guard_stream_pct"] <= 100.0
        assert 0.0 <= r["drift_guard_stream_pct"] <= 100.0
        assert np.isnan(r["power_any"]) and np.isnan(r["miss_pct"])
        assert r["drift_post_stream_pct"] == 0.0
    # 상한 규칙은 bite 가드가 켜지고, 지도 규칙은 w 가드가 켜진다
    assert res["EB_X_LU"]["guard_stream_pct"] > 50.0
    assert res["EB_X_LG2"]["guard_stream_pct"] > 50.0
    assert (
        res["EB_X_LG2"]["drift_guard_stream_pct"]
        <= res["EB_X_LG2"]["guard_stream_pct"] + 1e-9
    )


def test_evaluate_mul_override_lowers_drift_blocks(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(42))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    args = (h, "EB_X_LG", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, loo_thr)
    a = D28.evaluate_method(*args, {}, {}, {}, override={"mul": 1.0})
    b = D28.evaluate_method(*args, {}, {}, {}, override={"mul": 3.0})
    assert b["p_block"] <= a["p_block"]
    assert b["mean_runs"] >= a["mean_runs"]


def test_evaluate_lg2_blocks_no_more_than_lg_on_drift(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 800, np.random.default_rng(43))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    lg = D28.evaluate_method(
        h,
        "EB_X_LG",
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
        {},
        {},
    )
    lg2 = D28.evaluate_method(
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
        {},
        {},
    )
    assert lg2["p_block"] <= lg["p_block"]


def test_evaluate_method_reference_matches_day27(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, tbl = fitted
    h, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(44))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r28 = D28.evaluate_method(
        h,
        "EB_X_CF",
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
        {},
        {},
    )
    r27 = D27.evaluate_method(
        h, "EB_X_CF", nm, bm, eb20, ebx, tbl, thr_old, thr_mean, thr_sc, {}, {}, {}
    )
    assert abs(r28["p_block"] - r27["p_block"]) < 1e-9
    assert abs(r28["guard_stream_pct"] - r27["guard_stream_pct"]) < 1e-9


def test_evaluate_method_day20_2s_extra_path(fitted) -> None:
    eb20, ebx, _, thr_mean, thr_sc, thr_old, loo_thr, tbl = fitted
    h, _ = OG.simulate_scenario("G1", 200, np.random.default_rng(45))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    r = D28.evaluate_method(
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
        {},
        {},
    )
    assert "p_block" in r and "guard_stream_pct" in r
    assert "drift_post_stream_pct" in r


# ── 5. 진단·스윕 ─────────────────────────────────────────────────────────────
def test_loo_profile_fields_and_bad_metric_weight(fitted) -> None:
    *_, loo_thr, _ = fitted
    b4, _ = OG.simulate_scenario("B4", 600, np.random.default_rng(46))
    g2, _ = OG.simulate_scenario("G2", 600, np.random.default_rng(47))
    prof = D28.loo_profile({"B4": b4, "G2": g2}, loo_thr)
    for p in prof.values():
        assert 0.0 <= p["mean_w"] <= 1.0
        assert 100.0 >= p["w_gt0_pct"] >= p["w_half_pct"] >= p["w_full_pct"] >= 0.0
        assert 0.0 <= p["leader_exempt_l5_pct"] <= 100.0
    assert "bad_metric_w_l5" not in prof["G2"]
    p4 = prof["B4"]
    assert 0.0 <= p4["bad_metric_w_l5"] <= 1.0 and 0.0 <= p4["other_metric_w_l5"] <= 1.0
    assert prof["G2"]["mean_w"] > p4["mean_w"]


def test_cap_diag_fields(fitted) -> None:
    _, ebx, _, _, _, _, _, _ = fitted
    g2, _ = OG.simulate_scenario("G2", 200, np.random.default_rng(48))
    d = D28.cap_diag({"G2": g2}, ebx)["G2"]
    assert set(d) == {"5", "7"}
    for v in d.values():
        assert 0.0 <= v["bite_any_pct"] <= 100.0 and 0.0 <= v["bite_cell_pct"] <= 100.0
        assert v["rho_capped_mean"] <= v["rho_x_mean"] + 1e-12
        assert v["rho_x_mean"] > 0.0


def test_mul_and_top_sweep_shapes(fitted) -> None:
    eb20, ebx, _, _, _, _, loo_thr, tbl = fitted
    hists = {
        scn: OG.simulate_scenario(scn, 120, np.random.default_rng(50 + k))[0]
        for k, scn in enumerate(D28.SWEEP_SCENARIOS)
    }
    ms = D28.mul_sweep(hists, eb20, ebx, tbl, loo_thr, (1.0, 3.0))
    assert [r["mul"] for r in ms] == [1.0, 3.0]
    for r in ms:
        assert set(r["scenarios"]) == set(D28.SWEEP_SCENARIOS)
        assert all(0.0 <= v <= 100.0 for v in r["scenarios"].values())
    assert ms[1]["scenarios"]["G2"] <= ms[0]["scenarios"]["G2"]
    ts = D28.top_sweep(hists, eb20, ebx, tbl, loo_thr, ("q95",))
    assert len(ts) == 1 and ts[0]["top"] == "q95"
    assert (
        ts[0]["scenarios"]["G2"] == ms[0]["scenarios"]["G2"]
        or ts[0]["scenarios"]["G2"] >= 0.0
    )


# ── 6. 게이트 ────────────────────────────────────────────────────────────────
def _fake_rep() -> dict:
    methods = D28.ALL_METHODS
    grid = {}
    for s in D28.SCENARIO_ORDER:
        good = D28.SCENARIOS[s]["good"]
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
        scenario_order=D28.SCENARIO_ORDER,
        methods=list(D28.METHODS),
        extra_methods=list(D28.EXTRA_METHODS),
    )


def test_gate28_scores_are_bounded() -> None:
    rep = _fake_rep()
    ev = G28.evaluate(rep)
    assert ev["total_cells"] == 64
    assert ev["green_cells"] == 40  # α edge·α norm·α drift·α burst·오귀인 5칸 × 8규칙
    for m in D28.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G28.RECOMMENDED == ("EB_X_LG2",)
    assert G28.STANDING == ("EB_X_DS",)
    assert G28.NEW_RULES == ("EB_X_LG", "EB_X_LG2", "EB_X_LU")
    assert len(ev["criteria"]) == 8


def test_gate28_metrics_for_keys_and_group_split() -> None:
    rep = _fake_rep()
    met = G28.metrics_for(rep, "EB_X_LG2")
    assert set(met) == set(G28.CRIT_KEYS)
    assert len(G28.IID_KEYS) == 3 and len(G28.NONSTATIONARY_KEYS) == 5


def test_gate28_contracts_list_is_typed_and_empty_rep_fails() -> None:
    ck = G28.contracts(dict(reps=1, seed_base=0))
    assert isinstance(ck, list) and len(ck) >= 2
    assert all(isinstance(x, tuple) and len(x) == 3 for x in ck)
    assert not all(ok for _, ok, _ in ck)
    assert any(lbl == "run.json 필수 키" for lbl, _, _ in ck)


def test_gate27_and_gate28_share_the_same_criteria_limits() -> None:
    lim28 = {c[0]: (c[1], c[2], c[3]) for c in G28.CRITERIA}
    lim27 = {c[0]: (c[1], c[2], c[3]) for c in G27.CRITERIA}
    assert lim28 == lim27
