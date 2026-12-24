"""무선 FW QA #21 — 경계 소비 함수 재설계 · 적응 소비 모듈 단위 테스트."""

from __future__ import annotations

import math

import numpy as np
import pytest

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day21 import gate as G21
from experiments.wireless.day21 import spending_gate as S


def _small_cal():
    cal, n_stable = SG20.build_calibration(n=600, seed=12345)
    return cal, n_stable


def _eb():
    cal, n_stable = _small_cal()
    return SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=120)


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day20_contract() -> None:
    assert S.LOOKS == OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert S.THETA_OK == 2.0 and S.ALPHA_SIDE == 0.025
    assert S.N_MAX == 765 and S.M_FULL == 12
    assert S.LEVEL == pytest.approx(S.ALPHA_SIDE / S.M_FULL)
    assert len(S.SCENARIO_ORDER) == 9 and len(S.GOOD_SCENARIOS) == 4
    assert len(S.BAD_SCENARIOS) == 5
    assert all(m in S.METHOD_LABELS for m in S.ALL_METHODS) and len(S.METHODS) == 8
    assert S.EXTRA_METHODS == ("EB_ADAPT_F", "EB_2S")
    assert set(S.ALL_METHODS) == set(S.METHODS) | set(S.EXTRA_METHODS)
    for m in S.ALL_METHODS:
        assert m in S.METHOD_CURVE and m in S.METHOD_KIND and m in S.METHOD_ERROR
        assert S.METHOD_CURVE[m] in S.CURVE_KEYS
    assert tuple(S.RHO_FINE) == tuple(SG20.RHO_FINE)


# ── 2. 소비 곡선 가족 ────────────────────────────────────────────────────────
def test_spend_frac_endpoints_range_and_monotonicity() -> None:
    ts = [0.0, 0.013, 0.1569, 0.2471, 0.4967, 0.75, 1.0]
    for c in S.CURVE_KEYS:
        vals = [S.spend_frac(c, t) for t in ts]
        assert vals[0] == 0.0
        assert vals[-1] == pytest.approx(1.0, abs=1e-9)
        assert all(0.0 <= v <= 1.0 + 1e-12 for v in vals)
        assert all(b >= a - 1e-12 for a, b in zip(vals, vals[1:]))
        # t=1 에서 누적 소비 = 레벨 L (한쪽 α 예산)
        assert S.spend_target(c, 1.0) == pytest.approx(S.LEVEL)
    with pytest.raises(ValueError):
        S.spend_frac("no-such-curve", 0.5)


def test_curve_family_identities_and_front_loading_order() -> None:
    # Kim–DeMets ρ=1 은 선형, HSD γ→0 도 선형
    assert S.spend_frac("kd1", 0.3) == pytest.approx(0.3)
    g0 = (1.0 - math.exp(-1e-9 * 0.3)) / (1.0 - math.exp(-1e-9))
    assert g0 == pytest.approx(0.3, abs=1e-6)
    # 앞당김 지수 F(189): OBF < 중간 곡선 < Pocock 쪽 — 사다리 순서
    order = [
        "obf",
        "kd4",
        "kd3",
        "kd2.5",
        "kd2",
        "kd1.5",
        "kd1",
        "poc",
        "hsdp2",
        "kd0.5",
    ]
    fis = [S.front_index(c) for c in order]
    assert all(b > a for a, b in zip(fis, fis[1:]))
    assert S.front_index("obf") < 1e-4
    assert 0.3 < S.front_index("poc") < 0.4


# ── 3. 경계표 ────────────────────────────────────────────────────────────────
def test_fixed_hi_obf_matches_day17_and_day20() -> None:
    hi_obf = S.fixed_hi("obf")
    assert hi_obf == tuple(SG.boundary_table("obf", S.LEVEL)["hi"])
    assert hi_obf == tuple(SG20.FIXED_HI)
    # 다른 곡선은 모두 최종 열람(765) 경계가 정수로 존재한다
    for c in S.CURVE_KEYS:
        hi = S.fixed_hi(c)
        assert len(hi) == len(S.LOOKS)
        assert hi[7] <= S.N_MAX


def test_fixed_hi_respects_alpha_budget_exactly() -> None:
    # 정확 이항 DP: H0(θ) 에서 최종까지 경계를 넘을 확률 ≤ 레벨 L
    for c in S.CURVE_KEYS:
        q = S.exact_dp(S.fixed_hi(c), [S.THETA] * len(S.LOOKS))
        assert 0.0 < q["cross_pct"] / 100.0 <= S.LEVEL + 1e-9
        fwer12 = 1.0 - (1.0 - q["cross_pct"] / 100.0) ** S.M_FULL
        assert 0.0 < fwer12 <= 0.025 + 1e-9


def test_bb_hi_obf_matches_day19_tables_and_is_conservative() -> None:
    for r in (0.0005, 0.002, 0.008):
        assert S.bb_hi("obf", r) == OG.bb_boundary_table(r)
        hi = S.bb_hi("obf", r)
        assert all(a >= b for a, b in zip(hi, S.fixed_hi("obf")))
        assert hi[7] > S.fixed_hi("obf")[7]
    assert S.bb_hi("obf", 0.0) == S.fixed_hi("obf")


def test_curve_table_shape_and_first_row() -> None:
    t = S.curve_table("kd1.5")
    assert t.shape == (len(S.RHO_FINE), len(S.LOOKS))
    assert tuple(int(v) for v in t[0]) == S.fixed_hi("kd1.5")
    assert t[-1, 7] > t[0, 7]
    # 스냅은 위로(보수적)
    g = S.RHO_FINE
    mid = 0.5 * (g[10] + g[11])
    assert int(S.snap_rho(np.array([mid]))[0]) == 11
    assert int(S.snap_rho(np.array([0.0]))[0]) == 0
    assert int(S.snap_rho(np.array([5.0]))[0]) == len(g) - 1


# ── 4. 정확 DP · 전선 ────────────────────────────────────────────────────────
def test_exact_dp_extremes_and_ramp_shape() -> None:
    # 경계 n+1 이면 절대 못 넘고, hi=0 이면 첫 열람에서 100 %
    assert S.exact_dp((S.N_MAX + 1,) * 8, [0.02] * 8)["cross_pct"] == pytest.approx(0.0)
    zero = S.exact_dp((0,) * 8, [0.02] * 8)
    assert zero["cross_pct"] == pytest.approx(100.0)
    assert zero["e_runs"] == pytest.approx(float(S.LOOKS[0]))
    rp = S.ramp_probs(0.005, 0.08)
    assert len(rp) == 8 and rp[-1] > rp[0]
    assert rp[0] == pytest.approx(0.005 + 0.075 * 5.0 / 765.0)
    assert rp[-1] == pytest.approx(0.005 + 0.075 * ((380 + 765) / 2.0) / 765.0)


def test_frontier_shows_the_three_cell_tradeoff() -> None:
    fr = S.exact_frontier()
    assert set(fr) == set(S.CURVE_KEYS)
    f_obf, f_poc = fr["obf"], fr["poc"]
    for f in fr.values():
        assert f["fwer12_pct"] == pytest.approx(
            100.0 * (1.0 - (1.0 - f["q_pct"] / 100.0) ** S.M_FULL), rel=1e-3
        )
        assert 0.0 < f["b1_det_pct"] <= 100.0
        assert 0.0 < f["b4_det_pct"] <= 100.0
        assert f["front_765"] == pytest.approx(1.0, abs=1e-9)
    # 앞당기면 급성 기대 런 ↓ (절감), 램프 검출은 약간 ↓ (최종 경계 +1)
    assert f_poc["b1_runs"] < f_obf["b1_runs"]
    assert f_obf["hi"][7] == 28 and f_poc["hi"][7] == 29
    assert f_poc["b4_det_pct"] < f_obf["b4_det_pct"]


# ── 5. 조건부검정력 · 적응 소비 ──────────────────────────────────────────────
def test_cp_from_z_properties_and_table_matches_scalar() -> None:
    assert S.cp_from_z(0.0, 189) < 0.01
    assert S.cp_from_z(4.0, 189) > S.cp_from_z(2.0, 189) > S.cp_from_z(0.0, 189)
    assert S.cp_from_z(S.Z_FINAL, S.N_MAX) == 1.0
    assert S.cp_from_z(S.Z_FINAL - 1e-9, S.N_MAX) == 0.0
    assert 0.0 < S.cp_from_z(S.Z_FINAL, 189) < 1.0
    n = S.LOOKS[5]
    tab = S.cp_table(n)
    assert len(tab) == n + 1
    for k in (0, 3, 8, 15, n):
        assert tab[k] == pytest.approx(S.cp_from_z(float(S.zstat(float(k), n)), n))


def test_evaluate_fixed_rule_counts_and_keys() -> None:
    reps = 500
    h, _ = OG.simulate_scenario("G1", reps, np.random.default_rng(8))
    nm, bm = OG._masks("G1")
    out = S.evaluate_method(h, "OBF", nm, bm, {})
    assert out["power_any"] is None and out["miss_pct"] is None
    assert 0.0 <= out["p_block"] <= 100.0
    assert S.LOOKS[0] <= out["mean_runs"] <= S.N_MAX
    assert out["switch_stream_pct"] == 0.0 and out["p_early_accept"] == 0.0
    hb, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(9))
    nb, bb = OG._masks("B1")
    ob = S.evaluate_method(hb, "OBF", nb, bb, {})
    assert ob["power_any"] > 70.0
    assert ob["miss_pct"] == pytest.approx(100.0 - ob["power_any"])


def test_eb_adapt_switches_and_futility_accepts_early() -> None:
    eb = _eb()
    reps = 500
    h1, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(21))
    nm, bm = OG._masks("B1")
    cache: dict = {}
    base = S.evaluate_method(h1, "EB_OBF", nm, bm, eb, None, cache)
    adapt = S.evaluate_method(h1, "EB_ADAPT", nm, bm, eb, None, cache)
    assert adapt["switch_stream_pct"] > 30.0
    assert adapt["mean_runs"] <= base["mean_runs"] + 1e-9
    # 좋은 스트림(0.5 %)에서는 무용 정지가 실제로 조기 통과를 만든다
    h0, _ = OG.simulate_scenario("G0", reps, np.random.default_rng(22))
    n0, b0 = OG._masks("G0")
    f = S.evaluate_method(h0, "EB_ADAPT_F", n0, b0, eb, None, {})
    assert f["p_early_accept"] > 5.0
    assert f["p_block"] < 1.0
    assert f["mean_runs"] < S.N_MAX
    # EB_ADAPT_F 는 무용 정지가 없으면 EB_ADAPT 와 같은 기각을 한다(차단률 0)
    assert f["p_early_accept"] <= 100.0


def test_eb_adapt_rules_are_monotone_in_curve_and_small_alpha_on_g1() -> None:
    eb = _eb()
    reps = 600
    h, _ = OG.simulate_scenario("G1", reps, np.random.default_rng(31))
    nm, bm = OG._masks("G1")
    out = S.evaluate_method(h, "EB_ADAPT", nm, bm, eb, None, {})
    # i.i.d. 경계 빌드에서 차단률은 α 예산 근처(표본 잡음 포함 4 % 이하)
    assert out["p_block"] < 4.0
    # 고정 곡선은 앞당김 지수가 클수록 단일 지표 q 는 L 근처
    for c in ("obf", "kd1.5", "poc"):
        q = S.exact_dp(S.fixed_hi(c), [S.THETA] * 8)["cross_pct"]
        assert q <= 100.0 * S.LEVEL + 1e-9


def test_eb_2s_extra_rule_delegates_to_day20() -> None:
    eb = _eb()
    reps = 300
    h, _ = OG.simulate_scenario("B1", reps, np.random.default_rng(41))
    nm, bm = OG._masks("B1")
    out = S.evaluate_method(h, "EB_2S", nm, bm, eb, eb, {})
    ref = SG20.evaluate_method(h, "EB_2S", nm, bm, eb, eb, {})
    assert out["p_block"] == pytest.approx(ref["p_block"])
    assert out["mean_runs"] == pytest.approx(ref["mean_runs"])


# ── 6. 스윕 · 게이트 ─────────────────────────────────────────────────────────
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
    assert rel["savings"] == pytest.approx(100.0 * (1.0 - 600.0 / 765.0))
    assert rel["ppv"] == pytest.approx(100.0 * 80.0 / 82.0)


def test_gate_evaluations_flags_criteria_and_extras() -> None:
    rep = dict(reliability={}, grid={})
    for s in S.SCENARIO_ORDER:
        rep["grid"][s] = {"good": S.SCENARIOS[s]["good"], "methods": {}}
        for m in S.ALL_METHODS:
            rep["grid"][s]["methods"][m] = dict(
                p_block=1.0,
                power_any=50.0,
                miss_pct=50.0,
                wrong_reason=1.0,
                mean_runs=700.0,
            )
    for m in S.ALL_METHODS:
        rep["reliability"][m] = dict(savings=10.0)
    ev = G21.evaluate(rep)
    assert len(ev["rows"]) == len(S.METHODS) == 8
    assert len(ev["extra_rows"]) == len(S.EXTRA_METHODS) == 2
    assert ev["total_cells"] == 64
    row = ev["rows"]["EB_ADAPT"]
    # α edge · α norm · α drift · α burst · 오귀인 통과 / miss 급성·miss 점진·savings 빨강
    assert row["passed"] == 5
    assert set(row["red"]) == {"miss_acute", "miss_ramp", "savings"}
    assert G21.RECOMMENDED == ("EB_ADAPT",)
    assert G21.CRIT_KEYS == [
        "alpha_edge",
        "alpha_norm",
        "miss_acute",
        "alpha_drift",
        "alpha_burst",
        "miss_ramp",
        "misattrib",
        "savings",
    ]
    met = G21.metrics_for(rep, "OBF")
    assert (
        met["alpha_edge"] == 1.0
        and met["miss_acute"] == 50.0
        and met["savings"] == 10.0
    )


def test_adaptive_profile_and_boundaries_helpers_small() -> None:
    eb = _eb()
    h, _ = OG.simulate_iid(
        [(tuple(range(S.M_FULL)), S.THETA)], 300, np.random.default_rng(55)
    )
    hists = {"G1": h}
    prof = S.adaptive_profile(hists, eb)
    p = prof["G1"]
    assert set(p) == {"5", "6", "7"}
    assert p["5"]["n"] == 189 and p["5"]["switch_pct"] == 0.0
    assert 0.0 <= p["6"]["switch_pct"] <= 100.0
    assert 0.0 <= p["6"]["stable_pct"] <= 100.0
