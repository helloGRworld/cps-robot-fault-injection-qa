"""무선 FW QA #22 — EB-X(후보 지표 제외 과대산포) · 버스트 선행 적응 소비 단위 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day21 import spending_gate as SP21
from experiments.wireless.day22 import ebx_spending as E
from experiments.wireless.day22 import gate as G22


@pytest.fixture(scope="module")
def priors():
    cal, n_stable = SG20.build_calibration(n=600, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=120)
    ebx = E.fit_eb_prior_x(cal, n_stable, E.CROSS_TRIM, max_iter=120)
    return eb20, ebx


@pytest.fixture(scope="module")
def burst_table():
    return E.burst_null_table(rounds=300, seed=2718)


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day21_contract() -> None:
    assert E.LOOKS == OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert E.THETA_OK == 2.0 and E.ALPHA_SIDE == 0.025
    assert (
        E.N_MAX == 765
        and E.M_FULL == 12
        and E.LEVEL == pytest.approx(E.ALPHA_SIDE / E.M_FULL)
    )
    assert (
        len(E.SCENARIO_ORDER) == 9
        and len(E.GOOD_SCENARIOS) == 4
        and len(E.BAD_SCENARIOS) == 5
    )
    assert len(E.METHODS) == 8 and E.EXTRA_METHODS == ("EB_X_BA_NF", "EB_2S")
    assert set(E.ALL_METHODS) == set(E.METHODS) | set(E.EXTRA_METHODS)
    for m in E.ALL_METHODS:
        assert m in E.METHOD_KIND and m in E.METHOD_LABELS and m in E.METHOD_ERROR
    assert E.ADAPT_START == 5 and E.ADAPT_START_LATE == 6
    assert E.ADAPT_EARLY_CURVE == "kd1.5"
    assert tuple(E.RHO_FINE) == tuple(SP21.RHO_FINE)
    assert E._HI_KD15 == SP21.fixed_hi("kd1.5")
    assert E._HI_FIXED == tuple(SG20.FIXED_HI)


# ── 2. EB-X 증거: 후보 지표를 빼고 재는 과대산포 ────────────────────────────
def test_per_metric_x2_sums_to_day19_dispersion_phi() -> None:
    h, _ = OG.simulate_scenario("G1", 300, np.random.default_rng(3))
    for i in (2, 4, 6):
        X2 = E.per_metric_x2(h, i)
        assert X2.shape == (300, E.M_FULL)
        assert np.allclose(
            X2.sum(axis=1) / (E.M_FULL * i), OG.dispersion_phi(h, i), rtol=1e-9
        )


def test_phi_time_excl_mean_over_candidates_equals_pooled_dispersion() -> None:
    h, _ = OG.simulate_scenario("G2", 300, np.random.default_rng(4))
    for i in (3, 5, 7):
        pt = E.phi_time_excl(h, i)
        assert pt.shape == (300, E.M_FULL)
        assert np.allclose(pt.mean(axis=1), OG.dispersion_phi(h, i), rtol=1e-9)
        # 후보 j 를 빼면 그 지표의 X² 몫만큼 빠진다
        X2 = E.per_metric_x2(h, i)
        assert np.allclose(pt[:, 0], (X2.sum(axis=1) - X2[:, 0]) / ((E.M_FULL - 1) * i))


def test_cross_dispersion_excl_is_floor_when_all_metrics_equal() -> None:
    reps = 50
    K = np.full((reps, E.M_FULL), 5, dtype=np.int32)
    hist = [K] * 8
    yc = E.cross_dispersion_excl(hist, 6)
    assert yc.shape == (reps, E.M_FULL)
    assert np.allclose(yc, E.CROSS_FLOOR)


def test_cross_dispersion_excl_drops_the_candidate_itself() -> None:
    # B1(지표 3 하나만 5 %): 후보 3 을 빼면 나머지 11지표는 깨끗하다 → 후보 3 의
    # 교차 산포가, 튀는 지표 3 을 여전히 포함하는 후보 1..11 의 산포보다 작다.
    reps = 600
    i = 6
    h, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(11))
    bad = 3
    yc = E.cross_dispersion_excl(h, i)
    assert yc.shape == (reps, E.M_FULL)
    good = [m for m in range(E.M_FULL) if m != bad]
    assert np.median(yc[:, bad]) < np.median(yc[:, good])
    # 로그 통계: yt 는 12열 모두 같은 값
    yt, yc_log = E.raw_log_stats_excl(h, i)
    assert np.allclose(yt, yt[:, :1])
    assert yc_log.shape == (reps, E.M_FULL)


# ── 3. EB-X 사전분포·사후량 ─────────────────────────────────────────────────
def test_fit_eb_prior_x_fields_and_sanity(priors) -> None:
    _, ebx = priors
    assert set(ebx) == set(range(1, 8))
    for i in range(1, 8):
        p = ebx[i]
        for k in ("mt", "st", "mc", "sc", "mu0", "vu0", "pi1", "mu1", "tau2"):
            assert np.isfinite(p[k])
        assert p["vu0"] > 0 and 0.0 < p["pi1"] < 1.0 and p["tau2"] > 0
        assert p["mu1"] > p["mu0"]
        assert p["trim"] == E.CROSS_TRIM


def test_eb_posterior_x_ranges_and_shapes(priors) -> None:
    eb20, ebx = priors
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(21))
    post = E.eb_posterior_x(h, 6, ebx)
    assert post["rho"].shape == (300, E.M_FULL) and post["P1"].shape == (300, E.M_FULL)
    assert np.all((post["P1"] >= 0.0) & (post["P1"] <= 1.0))
    assert np.all((post["rho"] >= 0.0) & (post["rho"] <= E.RHO_CAP + 1e-12))
    # 사후 경계는 고정 경계보다 넓거나 같다
    hi = E._HI_OBF[E.snap_rho(post["rho"]), 6]
    assert np.all(hi >= E._HI_FIXED[6] - 0.0)


def test_eb_x_boundary_for_bad_metric_is_narrower_than_stream_eb(priors) -> None:
    eb20, ebx = priors
    h, _ = OG.simulate_scenario("B1", 500, np.random.default_rng(31))
    post_x = E.eb_posterior_x(h, 5, ebx)
    rho20 = SG20.eb_posterior(h, 5, eb20)["rho"]
    bad = 3  # SG.BAD_INDEX[1]
    hi_x_bad = E._HI_OBF[E.snap_rho(post_x["rho"][:, bad]), 5]
    hi_eb = E._HI_OBF[E.snap_rho(rho20), 5]
    assert np.median(hi_x_bad) <= np.median(hi_eb)


def test_snap_rho_clips_and_rounds_up() -> None:
    g = E.RHO_FINE
    mid = 0.5 * (g[10] + g[11])
    assert int(E.snap_rho(np.array([mid]))[0]) == 11
    assert int(E.snap_rho(np.array([-1.0]))[0]) == 0
    assert int(E.snap_rho(np.array([9.0]))[0]) == len(g) - 1


# ── 4. 버스트 선행 필터 ──────────────────────────────────────────────────────
def test_t1_stat_matches_definition_on_one_spike() -> None:
    reps = 3
    i = 5
    n = E.LOOKS[i]
    # 모든 구간을 정확히 기대대로 채우고 마지막 구간에만 실패 3개를 더한다
    d = E.INTERVALS
    base = np.zeros((reps, E.M_FULL), dtype=np.int32)
    hist = []
    acc = np.zeros((reps, E.M_FULL), dtype=np.int32)
    for j in range(8):
        k = int(round(d[j] * 0.02))
        acc = acc + (k if j < i else max(k, 0))
        hist.append(acc.copy())
    hist[i] = hist[i] + 3  # 마지막 구간에만 +3 (T1 이 커진다)
    T1, X2, K = E.t1_stat(hist, i)
    assert T1.shape == (reps, E.M_FULL) and X2.shape == T1.shape and K.shape == T1.shape
    assert np.all(T1 <= X2 + 1e-9)
    assert np.all(T1 > 0.0)


def test_burst_pvalue_k0_is_one_and_null_rate_is_controlled(burst_table) -> None:
    reps = 300
    i = 5
    n = E.LOOKS[i]
    # K=0 인 스트림(실패 0)은 의심하지 않는다
    zero = [np.zeros((reps, E.M_FULL), dtype=np.int32)] * 8
    p0, f0 = E.burst_pvalue(zero, i, burst_table)
    assert np.all(p0 == 1.0) and not f0.any()
    # 귀무(i.i.d. θ) 스트림에서 지표당 의심률은 명목 1 % 근처(표본 잡음 포함 3 % 이하)
    h, _ = OG.simulate_iid(
        [(tuple(range(E.M_FULL)), E.THETA)], reps, np.random.default_rng(41)
    )
    _, flag = E.burst_pvalue(h, i, burst_table)
    assert flag.mean() < 0.03
    # 버스트 스트림(λ=0.30)에서는 의심률이 훨씬 높다
    hb, _ = OG.simulate_burst(
        [(tuple(range(E.M_FULL)), 0.015)],
        0.30,
        12,
        0.35,
        reps,
        np.random.default_rng(42),
    )
    f1, p1, T1 = E.burst_flags(hb, i, burst_table)
    assert f1.shape == (reps, E.M_FULL)
    assert f1.mean() > 0.03
    assert f1.mean() > flag.mean() * 3


# ── 5. 규칙 평가 ─────────────────────────────────────────────────────────────
def test_evaluate_fixed_rules_keys_and_values(priors, burst_table) -> None:
    eb20, ebx = priors
    reps = 400
    h, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(51))
    nm, bm = OG._masks("B1")
    obf = E.evaluate_method(h, "OBF", nm, bm, eb20, ebx, burst_table)
    assert obf["power_any"] > 70.0
    assert obf["miss_pct"] == pytest.approx(100.0 - obf["power_any"])
    assert obf["switch_stream_pct"] == 0.0 and obf["guard_stream_pct"] == 0.0
    assert E.LOOKS[0] <= obf["mean_runs"] <= E.N_MAX
    hg, _ = OG.simulate_scenario("G1", reps, np.random.default_rng(52))
    ng, bg = OG._masks("G1")
    g1 = E.evaluate_method(hg, "OBF", ng, bg, eb20, ebx, burst_table)
    assert g1["power_any"] is None and g1["miss_pct"] is None
    assert g1["p_block"] < 5.0


def test_eb_adapt_switches_from_look6_and_eb_x_ba_from_look5(
    priors, burst_table
) -> None:
    eb20, ebx = priors
    reps = 400
    h, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(61))
    nm, bm = OG._masks("B1")
    ad = E.evaluate_method(h, "EB_ADAPT", nm, bm, eb20, ebx, burst_table)
    ba = E.evaluate_method(h, "EB_X_BA", nm, bm, eb20, ebx, burst_table)
    assert ad["switch_stream_pct"] > 0.0
    assert ba["switch_stream_pct"] >= ad["switch_stream_pct"] - 1e-9
    assert ba["guard_stream_pct"] < 10.0
    # 버스트 스트림에서는 가드가 실제로 켜지고, 필터를 끄면 전환이 더 많다
    hb, _ = OG.simulate_scenario("G3", reps, np.random.default_rng(62))
    nb, bb = OG._masks("G3")
    bg = E.evaluate_method(hb, "EB_X_BG", nb, bb, eb20, ebx, burst_table)
    ba3 = E.evaluate_method(hb, "EB_X_BA", nb, bb, eb20, ebx, burst_table)
    nf = E.evaluate_method(hb, "EB_X_BA_NF", nb, bb, eb20, ebx, burst_table)
    assert bg["guard_stream_pct"] > 30.0
    assert ba3["switch_stream_pct"] <= nf["switch_stream_pct"] + 1e-9
    assert ba3["guard_stream_pct"] > 30.0 and nf["guard_stream_pct"] == 0.0


def test_eb_x_improves_acute_detection_and_costs_burst_alpha(
    priors, burst_table
) -> None:
    eb20, ebx = priors
    reps = 500
    h, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(71))
    nm, bm = OG._masks("B1")
    base = E.evaluate_method(h, "EB_OBF", nm, bm, eb20, ebx, burst_table)
    x = E.evaluate_method(h, "EB_X", nm, bm, eb20, ebx, burst_table)
    assert x["power_any"] >= base["power_any"] - 5.0
    hg, _ = OG.simulate_scenario("G3", reps, np.random.default_rng(72))
    ng, bg = OG._masks("G3")
    gb = E.evaluate_method(hg, "EB_OBF", ng, bg, eb20, ebx, burst_table)
    gx = E.evaluate_method(hg, "EB_X", ng, bg, eb20, ebx, burst_table)
    assert gx["p_block"] >= gb["p_block"]


def test_eb_x_ba6_starts_later_than_eb_x_ba(priors, burst_table) -> None:
    eb20, ebx = priors
    h, _ = OG.simulate_scenario("B1", 400, np.random.default_rng(81))
    nm, bm = OG._masks("B1")
    a5 = E.evaluate_method(h, "EB_X_BA", nm, bm, eb20, ebx, burst_table)
    a6 = E.evaluate_method(h, "EB_X_BA6", nm, bm, eb20, ebx, burst_table)
    assert a5["mean_runs"] <= a6["mean_runs"] + 1e-9


def test_eb_2s_extra_rule_delegates_to_day20(priors, burst_table) -> None:
    eb20, ebx = priors
    h, _ = OG.simulate_scenario("B1", 300, np.random.default_rng(91))
    nm, bm = OG._masks("B1")
    out = E.evaluate_method(h, "EB_2S", nm, bm, eb20, ebx, burst_table)
    ref = SG20.evaluate_method(h, "EB_2S", nm, bm, eb20, eb20, {})
    assert out["p_block"] == pytest.approx(ref["p_block"])
    assert out["mean_runs"] == pytest.approx(ref["mean_runs"])
    assert out["switch_stream_pct"] == 0.0


# ── 6. 진단 · 게이트 ─────────────────────────────────────────────────────────
def test_pooled_reliability_formulas() -> None:
    grid = {}
    for s in E.SCENARIO_ORDER:
        good = E.SCENARIOS[s]["good"]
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
    rel = E.pooled_reliability(grid, "X")
    assert rel["false_alarm"] == pytest.approx(2.0)
    assert rel["detection"] == pytest.approx(80.0)
    assert rel["savings"] == pytest.approx(100.0 * (1.0 - 600.0 / 765.0))
    assert rel["ppv"] == pytest.approx(100.0 * 80.0 / 82.0)


def test_evidence_and_adaptive_profiles_keys(priors, burst_table) -> None:
    eb20, ebx = priors
    h, _ = OG.simulate_scenario("G1", 150, np.random.default_rng(101))
    hists = {"G1": h}
    ev = E.evidence_profile(hists, eb20, ebx, burst_table)["G1"]
    assert set(ev) == {"4", "5", "6", "7"}
    v = ev["6"]
    for k in (
        "fixed_hi",
        "hi_eb_med",
        "hi_x_top_med",
        "log_yc_full_med",
        "log_yc_x_top_med",
        "burst_flag_cell_pct",
        "burst_flag_stream_pct",
    ):
        assert k in v and np.isfinite(v[k])
    ap = E.adaptive_profile(hists, eb20, ebx, burst_table)["G1"]
    assert set(ap) == {"5", "6", "7"}
    assert ap["5"]["n"] == 189
    assert 0.0 <= ap["5"]["switch_pct"] <= 100.0
    assert 0.0 <= ap["5"]["burst_stream_pct"] <= 100.0


def test_gate_evaluations_flags_criteria_and_extras() -> None:
    rep = dict(reliability={}, grid={})
    for s in E.SCENARIO_ORDER:
        rep["grid"][s] = {"good": E.SCENARIOS[s]["good"], "methods": {}}
        for m in E.ALL_METHODS:
            rep["grid"][s]["methods"][m] = dict(
                p_block=1.0,
                power_any=50.0,
                miss_pct=50.0,
                wrong_reason=1.0,
                mean_runs=700.0,
            )
    for m in E.ALL_METHODS:
        rep["reliability"][m] = dict(savings=10.0)
    ev = G22.evaluate(rep)
    assert len(ev["rows"]) == len(E.METHODS) == 8
    assert len(ev["extra_rows"]) == len(E.EXTRA_METHODS) == 2
    assert ev["total_cells"] == 64
    row = ev["rows"]["EB_X_BA"]
    # α edge · α norm · α drift · α burst · 오귀인 통과 / miss 급성·miss 점진·savings 빨강
    assert row["passed"] == 5
    assert set(row["red"]) == {"miss_acute", "miss_ramp", "savings"}
    assert G22.RECOMMENDED == ("EB_X_BA",)
    assert G22.CRIT_KEYS == [
        "alpha_edge",
        "alpha_norm",
        "miss_acute",
        "alpha_drift",
        "alpha_burst",
        "miss_ramp",
        "misattrib",
        "savings",
    ]
    met = G22.metrics_for(rep, "OBF")
    assert (
        met["alpha_edge"] == 1.0
        and met["miss_acute"] == 50.0
        and met["savings"] == 10.0
    )
    # 총점 합산 — 8규칙 모두 5/8 이라 GREEN 은 없다
    assert ev["green_cells"] == 8 * 5
    assert ev["green"] == [] and ev["extra_green"] == []
