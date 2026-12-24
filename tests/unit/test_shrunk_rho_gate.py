"""무선 FW QA #20 — 수축 ρ̂(계층 EB) · 조건부 2단 확인 모듈 단위 테스트."""

from __future__ import annotations

import importlib
import math

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import gate as G20
from experiments.wireless.day20 import shrunk_rho_gate as S


def _iid_groups(p: float = 0.02):
    return [(tuple(range(S.M_FULL)), p)]


def _small_cal():
    cal, n_stable = S.build_calibration(n=600, seed=12345)
    return cal, n_stable


# ── 1. 계약 상속 · 격자 ─────────────────────────────────────────────────────
def test_constants_inherit_the_day19_contract() -> None:
    assert S.LOOKS == OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert S.THETA_OK == 2.0 and S.ALPHA_SIDE == 0.025
    assert S.FIXED_HI == tuple(OG.FIXED_HI)
    assert len(S.SCENARIO_ORDER) == 9 and len(S.GOOD_SCENARIOS) == 4
    assert len(S.BAD_SCENARIOS) == 5
    assert (
        S.METHODS
        == tuple(S.METHOD_LABELS)
        == tuple(S.METHOD_EST)
        == tuple(S.METHOD_CONFIRM)
    )
    assert len(S.METHODS) == 8


def test_fine_grid_is_monotone_and_boundaries_match_day19() -> None:
    assert S.RHO_FINE[0] == 0.0 and S.RHO_FINE[-1] == pytest.approx(S.RHO_CAP)
    assert np.all(np.diff(S.RHO_FINE) > 0)
    assert S.HI_FINE.shape == (len(S.RHO_FINE), len(S.LOOKS))
    assert tuple(int(v) for v in S.HI_FINE[0]) == tuple(OG.FIXED_HI)
    # ρ>0 경계는 어느 열람에서도 고정 이항 경계 이상(보수적)
    assert np.all(S.HI_FINE >= S.HI_FINE[0])
    # 전체적으로는 ρ 와 함께 커진다(정확 DP 경계는 ρ 에 대해 국소 1~2칸 진동 가능)
    assert S.HI_FINE[-1, 7] > S.HI_FINE[1, 7]
    assert np.corrcoef(np.arange(len(S.RHO_FINE)), S.HI_FINE[:, 7])[0, 1] > 0.7
    # 촘촘한 격자가 #19 의 7칸 격자 경계를 그대로 포함(같은 ρ 에서 hi 동일)
    for r in OG.RHO_GRID:
        j = int(np.argmin(np.abs(S.RHO_FINE - r)))
        if abs(S.RHO_FINE[j] - r) < 1e-12:
            assert tuple(int(v) for v in S.HI_FINE[j]) == tuple(OG.BB_TABLES[r])


def test_snap_rho_rounds_up_and_caps() -> None:
    g = S.RHO_FINE
    mid = 0.5 * (g[10] + g[11])
    assert int(S.snap_rho(np.array([mid]))[0]) == 11
    assert int(S.snap_rho(np.array([0.0]))[0]) == 0
    assert int(S.snap_rho(np.array([g[11]]))[0]) == 11
    assert int(S.snap_rho(np.array([5.0]))[0]) == len(g) - 1
    assert int(S.snap_rho(np.array([-1.0]))[0]) == 0


# ── 2. 두 증거원 ────────────────────────────────────────────────────────────
def test_cross_dispersion_trimmed_is_near_one_under_iid_and_high_under_burst() -> None:
    reps = 1500
    h_iid, _ = OG.simulate_iid(_iid_groups(), reps, np.random.default_rng(1))
    h_bu, _ = OG.simulate_burst(
        _iid_groups(0.015), 0.30, 12, 0.35, reps, np.random.default_rng(2)
    )
    c_iid = S.cross_dispersion_trimmed(h_iid, 7)
    c_bu = S.cross_dispersion_trimmed(h_bu, 7)
    assert 0.5 < float(np.median(c_iid)) < 1.5
    assert float(np.median(c_bu)) > 1.8 * float(np.median(c_iid))


def test_cross_dispersion_is_robust_to_three_bad_metrics_when_trimmed() -> None:
    """B5(3개 지표 동시 5 %) — 절사 3이면 교차 통계가 과대산포로 오인하지 않는다."""
    reps = 1500
    bad = set(OG.SG.BAD_INDEX[3])
    groups = [
        (tuple(i for i in range(S.M_FULL) if i not in bad), 0.005),
        (OG.SG.BAD_INDEX[3], 0.05),
    ]
    h, _ = OG.simulate_iid(groups, reps, np.random.default_rng(3))
    c1 = float(np.median(S.cross_dispersion_trimmed(h, 7, S.CROSS_TRIM_DEFAULT)))
    c3 = float(np.median(S.cross_dispersion_trimmed(h, 7, S.CROSS_TRIM_ROBUST)))
    assert c1 > 3.0 * c3  # 절사 1은 3개 불량에 끌려간다
    assert c3 < 2.0  # 절사 3은 견딘다


def test_raw_log_stats_shapes() -> None:
    h, _ = OG.simulate_iid(_iid_groups(), 200, np.random.default_rng(4))
    yt, yc = S.raw_log_stats(h, 4)
    assert yt.shape == (200,) and yc.shape == (200,)
    assert np.all(np.isfinite(yt)) and np.all(np.isfinite(yc))


# ── 3. EB 사전분포 적합 · 수축 ───────────────────────────────────────────────
def test_calibration_composition_and_seed() -> None:
    cal, n_stable = S.build_calibration(n=1000, seed=777)
    assert len(cal) == len(S.LOOKS)
    assert all(a.shape == (1000, S.M_FULL) for a in cal)
    assert n_stable == int(1000 * S.CAL_MIX[0])
    cal2, _ = S.build_calibration(n=1000, seed=777)
    assert np.array_equal(cal[7], cal2[7])  # 결정론적


def test_fit_eb_prior_returns_valid_hyperparameters() -> None:
    cal, n_stable = _small_cal()
    pars = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    assert set(pars) == set(range(1, len(S.LOOKS)))
    for i, p in pars.items():
        assert 0.0 < p["pi1"] < 1.0
        assert p["tau2"] > 0 and p["vu0"] > 0
        assert p["mu1"] > p["mu0"]  # 슬랩은 영가설 위에 자리한다
        assert p["trim"] == S.CROSS_TRIM_DEFAULT
        assert p["st"] > 0 and p["sc"] > 0


def test_eb_posterior_shrinks_noise_and_keeps_signal() -> None:
    cal, n_stable = _small_cal()
    pars = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    u = np.array([-0.5, 0.0, 0.2, 0.6, 1.2, 2.0, 3.0])
    post = S.eb_posterior(None, 7, pars, u=u)
    assert np.all(np.diff(post["P1"]) > 0)
    assert np.all(np.diff(post["excess"]) > 0)
    assert post["P1"][0] < 0.05 and post["rho"][2] < 1e-3  # 잡음 안은 0 근처로 수축
    assert post["rho"][-1] > 0.001  # 신호는 남는다
    assert np.all(post["rho"] <= S.RHO_CAP)


def test_eb_rho_is_small_on_iid_and_larger_on_burst() -> None:
    cal, n_stable = _small_cal()
    pars = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    reps = 1200
    h_iid, _ = OG.simulate_iid(_iid_groups(), reps, np.random.default_rng(5))
    h_bu, _ = OG.simulate_burst(
        _iid_groups(0.015), 0.30, 12, 0.35, reps, np.random.default_rng(6)
    )
    r_iid = S.eb_rho(h_iid, 7, pars)
    r_bu = S.eb_rho(h_bu, 7, pars)
    assert float(np.median(r_iid)) < 5e-4
    assert float(np.median(r_bu)) > 2.0 * float(np.median(r_iid))
    assert float(np.mean(r_iid < 5e-4)) > 0.5


def test_shrinkage_curve_is_monotone() -> None:
    cal, n_stable = _small_cal()
    pars = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    grid = np.arange(-1.0, 4.01, 0.25)
    c = S.shrinkage_curve(pars[7], grid)
    assert len(c["u"]) == len(grid)
    hi = [
        k for k, x in enumerate(c["u"]) if x >= 0.3
    ]  # 두 집단 사후확률은 먼 왼쪽 꼬리에서 다시 오른다(U자)
    assert np.all(np.diff(np.array(c["P1"])[hi]) >= 0)
    assert np.all(np.diff(np.array(c["excess"])[hi]) >= 0)


# ── 4. 조건부 2단 확인 ───────────────────────────────────────────────────────
def _hist_with_interval_counts(counts: list[int], reps: int = 1, half: int = 6) -> list:
    """열람 7(765런, 구간 8개)의 구간별 실패 수를 지정해 누적 hist 를 만든다."""
    LOOKS = S.LOOKS
    inc = [np.zeros((reps, S.M_FULL), dtype=np.int32) for _ in LOOKS]
    for j, c in enumerate(counts):
        inc[j][:, 0] = c  # 지표 0 에만
    h = []
    running = np.zeros((reps, S.M_FULL), dtype=np.int32)
    for j in range(len(LOOKS)):
        running = running + inc[j]
        h.append(running.copy())
    return h


def test_confirm_two_stage_none_returns_candidate() -> None:
    h = _hist_with_interval_counts([0, 0, 0, 0, 0, 0, 0, 40])
    K = h[7]
    cand = np.zeros((1, S.M_FULL), dtype=bool)
    cand[0, 0] = True
    out, susp = S.confirm_two_stage(h, 7, 765, K, cand, np.array([0]), "none")
    assert np.array_equal(out, cand) and not susp.any()


def test_confirm_two_stage_loo_drops_single_interval_burst_and_keeps_spread() -> None:
    # 한 구간(마지막 385런)에 몰린 버스트 → LOO 는 철회
    h_burst = _hist_with_interval_counts([0, 0, 0, 0, 0, 0, 0, 40])
    cand = np.zeros((1, S.M_FULL), dtype=bool)
    cand[0, 0] = True
    out_b, _ = S.confirm_two_stage(
        h_burst, 7, 765, h_burst[7], cand, np.array([0]), "loo"
    )
    assert not out_b[0, 0]
    # 구간에 고르게 퍼진 5 % 회귀 → LOO 도 인정
    h_spread = _hist_with_interval_counts([0, 1, 2, 4, 4, 8, 19, 40])
    out_s, _ = S.confirm_two_stage(
        h_spread, 7, 765, h_spread[7], cand, np.array([0]), "loo"
    )
    assert out_s[0, 0]


def test_confirm_two_stage_cond_flags_burst_but_not_ramp() -> None:
    cand = np.zeros((1, S.M_FULL), dtype=bool)
    cand[0, 0] = True
    h_burst = _hist_with_interval_counts([0, 0, 0, 0, 0, 0, 0, 40])  # 나머지 조용
    out_b, susp_b = S.confirm_two_stage(
        h_burst, 7, 765, h_burst[7], cand, np.array([0]), "cond"
    )
    assert susp_b[0, 0] and not out_b[0, 0]
    # 램프: 뒤쪽 구간이 이미 θ 위(나머지 실패율 3.9 % > θ) → 의심 아님 → 1차 알람 유지
    h_ramp = _hist_with_interval_counts([0, 1, 2, 4, 5, 8, 17, 40])
    out_r, susp_r = S.confirm_two_stage(
        h_ramp, 7, 765, h_ramp[7], cand, np.array([0]), "cond"
    )
    assert (not susp_r[0, 0]) and out_r[0, 0]


def test_confirm_two_stage_cond_heat_threshold() -> None:
    # 뜨거운 구간이 절반 미만이면(분산) 버스트 의심 아님
    cand = np.zeros((1, S.M_FULL), dtype=bool)
    cand[0, 0] = True
    h = _hist_with_interval_counts([0, 0, 0, 0, 2, 6, 16, 30])
    _, susp = S.confirm_two_stage(
        h, 7, 765, h[7], cand, np.array([0]), "cond", h_thresh=0.99
    )
    assert not susp[0, 0]


# ── 5. 규칙 적용 · 평가 · 게이트 ────────────────────────────────────────────
def test_thresholds_fixed_plugin_and_eb_ranges() -> None:
    cal, n_stable = _small_cal()
    eb = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    eb_rob = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_ROBUST, max_iter=120)
    h, _ = OG.simulate_iid(_iid_groups(), 300, np.random.default_rng(7))
    alive = np.ones(300, dtype=bool)
    cache: dict = {}
    hi_fixed = S._thresholds("FIXED", 7, 765, h, alive, eb, eb_rob, cache)
    assert np.all(hi_fixed == S.FIXED_HI[7])
    hi_eb = S._thresholds("EB", 7, 765, h, alive, eb, eb_rob, cache)
    hi_plug = S._thresholds("BB_PLUGIN", 7, 765, h, alive, eb, eb_rob, cache)
    for arr in (hi_eb, hi_plug):
        assert arr.shape == (300,)
        assert arr.min() >= S.FIXED_HI[7] and arr.max() <= S.HI_FINE[-1, 7]
    # EB 는 i.i.d. 에서 대부분 고정 경계 근처(잡음 수축)
    assert float(np.median(hi_eb)) <= S.FIXED_HI[7] + 2


def test_evaluate_method_counts_and_keys() -> None:
    cal, n_stable = _small_cal()
    eb = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_DEFAULT, max_iter=120)
    eb_rob = S.fit_eb_prior(cal, n_stable, S.CROSS_TRIM_ROBUST, max_iter=120)
    reps = 600
    h, _ = OG.simulate_scenario("G1", reps, np.random.default_rng(8))
    null_mask, bad_mask = S._masks("G1")
    out = S.evaluate_method(h, "EB", null_mask, bad_mask, eb, eb_rob, {})
    assert out["power_any"] is None and out["wrong_reason"] is None
    assert 0.0 <= out["p_block"] <= 100.0 and 0.0 <= out["fwer"] <= 100.0
    assert out["mean_runs"] <= 765 and out["n_alarms"] >= int(
        round(reps * out["p_block"] / 100)
    )
    hb, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(9))
    nb_null, nb_bad = S._masks("B1")
    outb = S.evaluate_method(hb, "FIXED", nb_null, nb_bad, eb, eb_rob, {})
    assert 0.0 <= outb["power_any"] <= 100.0 and outb["miss_pct"] == pytest.approx(
        100 - outb["power_any"]
    )


def test_pooled_reliability_formulas() -> None:
    grid = {}
    for s in S.SCENARIO_ORDER:
        good = S.SCENARIOS[s]["good"]
        grid[s] = {
            "methods": {
                "X": dict(
                    p_block=2.0 if good else 80.0,
                    power_any=None if good else 80.0,
                    wrong_reason=None if good else 4.0,
                    mean_runs=600.0,
                )
            }
        }
    rel = S.pooled_reliability(grid, "X")
    assert rel["false_alarm"] == pytest.approx(2.0)
    assert rel["detection"] == pytest.approx(80.0)
    assert rel["accuracy"] == pytest.approx(0.5 * (98.0 + 80.0))
    assert rel["ppv"] == pytest.approx(100.0 * 80.0 / 82.0)
    assert rel["savings"] == pytest.approx(100.0 * (1 - 600.0 / 765.0))


def test_gate_evaluations_flags_and_criteria() -> None:
    rep = dict(reliability={}, grid={})
    for s in S.SCENARIO_ORDER:
        rep["grid"][s] = {"good": S.SCENARIOS[s]["good"], "methods": {}}
        for m in S.METHODS:
            rep["grid"][s]["methods"][m] = dict(
                p_block=1.0,
                power_any=50.0,
                miss_pct=50.0,
                wrong_reason=1.0,
                mean_runs=700.0,
            )
    for m in S.METHODS:
        rep["reliability"][m] = dict(savings=10.0)
    ev = G20.evaluate(rep)
    assert len(ev["rows"]) == len(S.METHODS)
    assert ev["total_cells"] == len(S.METHODS) * 8 == 64
    row = ev["rows"]["EB_COND"]
    assert row["passed"] == 5  # α edge · α norm · α drift · α burst · 오귀인
    assert set(row["red"]) == {"miss_acute", "miss_ramp", "savings"}
    assert G20.RECOMMENDED == ("EB_2S",)
    assert set(G20.CRIT_KEYS) == {c[0] for c in G20.CRITERIA}
    m = G20.metrics_for(rep, "FIXED")
    assert m["alpha_edge"] == 1.0 and m["miss_acute"] == 50.0 and m["savings"] == 10.0


def test_eb_prior_robust_variant_differs_and_is_deterministic() -> None:
    cal, n_stable = _small_cal()
    p1 = S.fit_eb_prior(cal, n_stable, 1, max_iter=120)
    p3 = S.fit_eb_prior(cal, n_stable, 3, max_iter=120)
    assert p1[7]["trim"] == 1 and p3[7]["trim"] == 3
    assert p1[7]["mc"] != p3[7]["mc"]
    h, _ = OG.simulate_iid(_iid_groups(), 300, np.random.default_rng(11))
    assert np.array_equal(S.eb_rho(h, 7, p1), S.eb_rho(h, 7, p1))
    assert math.isfinite(float(np.mean(S.eb_rho(h, 7, p1))))
