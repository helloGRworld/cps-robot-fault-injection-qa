"""비정상·비독립 HIL 스트림 게이트의 핵심 계산을 고정한다(무선 FW QA #18).

여기서 지키는 것은 여섯 가지다.

  · **상수 계약** — #17 의 배치 8개·θ=2.0 %·한쪽 α=2.5 %·1런 6.4447초를 그대로 이어받고,
    구간 8개(10·10·20·40·40·69·191·385)의 합이 765런이다. 9개 시나리오의 참(good/bad).
  · **드리프트 스트림** — 열람 구간 8개의 AR(1) 잠재 상태 p_i = p·exp(σ z_i − σ²/2) 로
    평균은 기준 θ 그대로 두고 σ 가 커질수록 과대산포(var ratio)가 커진다.
  · **버스트 스트림** — 평균 실패율 p_avg = p_base(1−f) + p_burst·f (f=1−exp(−λL/100)) 와
    표본 평균이 맞고, 버스트가 과대산포를 키운다.
  · **점진 회귀 스트림** — 불량 지표의 누적 실패율이 (p_start+p_end)/2 로 수렴한다.
  · **규칙 판정** — 첫 기각에서 정지하고, 정지 열람의 기각 수로 FWER·검출력·오귀인을 센다.
  · **게이트** — 5규칙 × 8기준 = 40칸, 표시값(소수 첫째 자리)으로 판정, 통합 신뢰도 공식.
"""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day18 import gate as ngate
from experiments.wireless.day18 import nonstationary_gate as NG


# ────────────────────────────── 상수와 시나리오 ──────────────────────────────
def test_constants_inherit_the_day17_contract() -> None:
    assert NG.RUN_S == SG.RUN_S == 6.4447
    assert NG.THETA_OK == 2.0 and NG.ALPHA_SIDE == 0.025
    assert NG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765) and NG.N_MAX == 765
    assert NG.M_FULL == 12 and NG.NORMAL_P == 0.005
    assert NG.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert sum(NG.INTERVALS) == NG.N_MAX
    assert NG.REPS_DEFAULT == 50000 and NG.SEED_BASE == 20261222
    assert NG.METHODS == ("SINGLE", "NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK")
    assert NG.ALL_METHODS == NG.METHODS
    assert NG.METHOD_ERROR["BH_POCOCK"] == "FDR"
    assert NG.METHOD_ERROR["BONF_OBF"] == "FWER"
    assert NG.DRIFT_SIGMAS[0] == 0.0 and NG.DRIFT_SIGMAS[-1] == 0.60
    assert NG.DRIFT_PHI == 0.7
    assert NG.BURST_LEN == 12 and NG.BURST_P == 0.35 and NG.BURST_BASE == 0.015
    assert NG.RAMP_ENDS[0] == 0.02 and NG.RAMP_ENDS[-1] == 0.12


def test_scenario_truth_and_bad_metric_placement() -> None:
    assert NG.SCENARIO_ORDER == ["G0", "G1", "G2", "G3", "B1", "B2", "B3", "B4", "B5"]
    assert NG.GOOD_SCENARIOS == ["G0", "G1", "G2", "G3"]
    assert NG.BAD_SCENARIOS == ["B1", "B2", "B3", "B4", "B5"]
    assert all(NG.SCENARIOS[s]["good"] for s in NG.GOOD_SCENARIOS)
    assert all(not NG.SCENARIOS[s]["good"] for s in NG.BAD_SCENARIOS)
    # #17 과 같은 불량 지표 자리: 1개 = 재전송률(3), 3개 = 지터·드롭·재전송(1,2,3)
    g1 = dict(NG.scenario_groups("B1"))
    assert g1 == {tuple(i for i in range(12) if i != 3): 0.005, (3,): 0.05}
    g3 = dict(NG.scenario_groups("B5"))
    assert g3[(1, 2, 3)] == 0.05
    assert len(tuple(i for i in range(12) if i not in (1, 2, 3))) == 9
    # 드리프트 시나리오 G2 는 경계 아래 1.5 % 빌드, B2 는 회귀 5 % + 같은 σ=0.6
    assert NG.SCENARIOS["G2"]["p_good"] == 0.015 and NG.SCENARIOS["G2"]["sigma"] == 0.6
    assert NG.SCENARIOS["B2"]["p_bad"] == 0.05 and NG.SCENARIOS["B2"]["sigma"] == 0.6
    # 정상 빌드 G3 의 버스트 평균 실패율은 기준 아래(1.7 %)다
    f = 1.0 - np.exp(-0.30 * 12 / 100.0)
    assert 0.005 * (1 - f) + 0.35 * f == pytest.approx(0.0171, abs=0.0005)
    assert 0.005 * (1 - f) + 0.35 * f < 0.02


# ────────────────────────────── 스트림 생성기 ──────────────────────────────
def test_simulate_iid_is_cumulative_and_deterministic() -> None:
    reps = 3000
    hist = NG.simulate_iid(NG.scenario_groups("G1"), reps, np.random.default_rng(7))
    assert len(hist) == 8 and all(h.shape == (reps, 12) for h in hist)
    for a, b in zip(hist, hist[1:]):
        assert bool((b >= a).all())
    rate = hist[-1].mean() / NG.N_MAX
    assert rate == pytest.approx(0.02, abs=0.0015)
    od = NG.overdispersion(hist[-1], np.ones(12, dtype=bool))
    assert 0.85 <= od["var_ratio"] <= 1.2
    again = NG.simulate_iid(NG.scenario_groups("G1"), reps, np.random.default_rng(7))
    assert np.array_equal(hist[-1], again[-1])


def test_simulate_drift_keeps_mean_and_inflates_dispersion() -> None:
    reps = 6000
    groups = [(tuple(range(12)), 0.02)]
    out = {}
    for sigma in (0.0, 0.15, 0.30):
        hist = NG.simulate_drift(
            groups, sigma, NG.DRIFT_PHI, reps, np.random.default_rng(11)
        )
        od = NG.overdispersion(hist[-1], np.ones(12, dtype=bool))
        out[sigma] = od
    # σ=0 은 i.i.d. 와 같다
    assert out[0.0]["var_ratio"] == pytest.approx(1.0, abs=0.08)
    # 평균은 log-normal 보정으로 기준 2 % 그대로
    for sigma in (0.15, 0.30):
        assert out[sigma]["p_hat_pct"] == pytest.approx(2.0, abs=0.12)
    # σ 가 커질수록 과대산포가 커진다
    assert out[0.15]["var_ratio"] > 1.20
    assert out[0.30]["var_ratio"] > 1.6
    assert out[0.30]["var_ratio"] > out[0.15]["var_ratio"] > out[0.0]["var_ratio"]
    # 누적은 단조 증가
    hist = NG.simulate_drift(groups, 0.30, NG.DRIFT_PHI, 500, np.random.default_rng(3))
    for a, b in zip(hist, hist[1:]):
        assert bool((b >= a).all())


def test_simulate_burst_mean_matches_formula_and_overdisperses() -> None:
    reps = 6000
    groups = [(tuple(range(12)), NG.BURST_BASE)]
    lam, L, pb = 0.10, NG.BURST_LEN, NG.BURST_P
    f = 1.0 - np.exp(-lam * L / 100.0)
    p_avg = NG.BURST_BASE * (1 - f) + pb * f
    hist = NG.simulate_burst(groups, lam, L, pb, reps, np.random.default_rng(5))
    od = NG.overdispersion(hist[-1], np.ones(12, dtype=bool))
    assert od["p_hat_pct"] == pytest.approx(100 * p_avg, abs=0.15)
    assert od["var_ratio"] > 1.8
    # λ=0 이면 버스트가 없다
    hist0 = NG.simulate_burst(groups, 0.0, L, pb, reps, np.random.default_rng(5))
    assert NG.overdispersion(hist0[-1], np.ones(12, dtype=bool))[
        "var_ratio"
    ] == pytest.approx(1.0, abs=0.1)
    # 버스트가 잦을수록 과대산포가 크다
    hist2 = NG.simulate_burst(groups, 0.20, L, pb, reps, np.random.default_rng(6))
    assert (
        NG.overdispersion(hist2[-1], np.ones(12, dtype=bool))["var_ratio"]
        > od["var_ratio"]
    )


def test_simulate_ramp_follows_the_ramp_mean() -> None:
    reps = 6000
    hist = NG.simulate_ramp(0.005, 0.005, 0.08, (3,), reps, np.random.default_rng(9))
    # 불량 지표: 런 비율 t 의 평균이 (0.5+8)/2 = 4.25 %
    assert hist[-1][:, 3].mean() / NG.N_MAX == pytest.approx(0.0425, abs=0.002)
    # 정상 지표는 0.5 % i.i.d.
    assert hist[-1][:, 0].mean() / NG.N_MAX == pytest.approx(0.005, abs=0.0008)
    # 누적 실패율은 열람이 갈수록 오른다 (첫 열람 0.6 % 근처 → 마지막 4.25 %)
    early = hist[1][:, 3].mean() / NG.LOOKS[1]
    late = hist[-1][:, 3].mean() / NG.N_MAX
    assert early == pytest.approx(0.005 + 0.075 * (10 / 765), abs=0.001)
    assert late > early
    for a, b in zip(hist, hist[1:]):
        assert bool((b >= a).all())


# ────────────────────────────── 규칙 판정 ──────────────────────────────
def test_evaluate_method_stops_at_first_rejection() -> None:
    # 직접 만든 2개 스트림: rep0 은 n=80(열람 3)에서 BONF×OBF 경계 20 을 넘고, rep1 은 끝까지 못 넘는다
    hi3 = SG.boundary_table("obf", SG.ALPHA_SIDE / 12)["hi"][3]
    assert hi3 == 20
    hist = [np.zeros((2, 12), dtype=np.int32) for _ in NG.LOOKS]
    for i in range(3, 8):
        hist[i][0, 3] = 20  # 불량 지표(재전송률)가 열람 3부터 계속 기각
    hist[-1][1, 0] = hi3 - 1  # rep1 은 어느 열람에서도 경계 아래
    bad = np.zeros(12, dtype=bool)
    bad[3] = True
    out = NG.evaluate_method(hist, "BONF_OBF", ~bad, bad)
    assert out["p_block"] == pytest.approx(50.0)
    assert out["power_any"] == pytest.approx(50.0)
    assert out["mean_runs"] == pytest.approx((80 + 765) / 2.0)
    assert out["fwer"] == pytest.approx(0.0)  # 기각된 것은 불량 지표뿐
    assert out["wrong_reason"] == pytest.approx(0.0)
    # SINGLE 은 마지막 열람에서만 본다 — 같은 자료에서 20 < 24 라 기각 없음
    single = NG.evaluate_method(hist, "SINGLE", ~bad, bad)
    assert single["p_block"] == 0.0 and single["mean_runs"] == 765.0


def test_evaluate_method_null_scenario_and_wrong_reason() -> None:
    reps = 4000
    # G1 경계 2.0 % — SINGLE 23.8 % · BONF×OBF 2.4 % (50,000회 실측과 Monte Carlo 오차 안)
    hist = NG.simulate_scenario("G1", reps, np.random.default_rng(31))
    null_mask = np.ones(12, dtype=bool)
    bad_mask = np.zeros(12, dtype=bool)
    single = NG.evaluate_method(hist, "SINGLE", null_mask, bad_mask)
    bonf = NG.evaluate_method(hist, "BONF_OBF", null_mask, bad_mask)
    assert single["p_block"] == pytest.approx(23.8, abs=3.0)
    assert single["mean_runs"] == 765.0 and single["power_any"] is None
    assert bonf["p_block"] == pytest.approx(2.4, abs=1.2)
    assert bonf["fwer"] == pytest.approx(bonf["p_block"], abs=1e-9)
    # B3(회귀 5 % + 버스트) — BH×Pocock 은 차단은 자주 하지만 회귀 지표를 못 짚는 오귀인이 크다
    hist_b = NG.simulate_scenario("B3", reps, np.random.default_rng(32))
    nm, bm = NG._masks("B3")
    bh = NG.evaluate_method(hist_b, "BH_POCOCK", nm, bm)
    ob = NG.evaluate_method(hist_b, "BONF_OBF", nm, bm)
    assert bh["p_block"] > 95.0 and bh["wrong_reason"] > 35.0
    assert ob["wrong_reason"] < bh["wrong_reason"]
    assert bh["wrong_reason"] <= bh["p_block"] and bh["miss_pct"] == pytest.approx(
        100 - bh["power_any"]
    )


# ────────────────────────────── 통합 신뢰도 · 게이트 ──────────────────────────────
def _fake_grid(p_block_good: float = 0.0, p_bad: float = 100.0) -> dict:
    grid = {}
    for s, sc in NG.SCENARIOS.items():
        methods = {}
        for m in NG.METHODS:
            good = sc["good"]
            methods[m] = dict(
                p_block=p_block_good if good else p_bad,
                fwer=p_block_good if good else 0.0,
                fdr=0.0,
                power_any=None if good else p_bad,
                miss_pct=None if good else 100.0 - p_bad,
                wrong_reason=None if good else 0.0,
                mean_runs=765.0 * 0.70,
                mean_min=765.0 * 0.70 * NG.RUN_S / 60.0,
            )
        grid[s] = dict(scn=s, good=bool(sc["good"]), n_bad=sc["n_bad"], methods=methods)
    return grid


def test_pooled_reliability_formulas() -> None:
    grid = _fake_grid(p_block_good=25.0, p_bad=90.0)
    rel = NG.pooled_reliability(grid, "BONF_OBF")
    assert rel["false_alarm"] == pytest.approx(25.0)
    assert rel["detection"] == pytest.approx(90.0)
    assert rel["miss"] == pytest.approx(10.0)
    assert rel["accuracy"] == pytest.approx(0.5 * (75.0 + 90.0))
    assert rel["ppv"] == pytest.approx(100.0 * 90.0 / 115.0)
    assert rel["f1"] == pytest.approx(2.0 * 90.0 / (2.0 * 90.0 + 25.0 + 10.0), rel=1e-2)
    assert rel["savings"] == pytest.approx(30.0)
    assert rel["bad_max_min"] == pytest.approx(765.0 * 0.70 * NG.RUN_S / 60.0)


def _fake_report() -> dict:
    """게이트 계산용 최소 리포트 — 모든 규칙이 8/8 이 되도록 값을 채운다."""
    grid = {}
    for s, sc in NG.SCENARIOS.items():
        methods = {}
        for m in NG.METHODS:
            good = sc["good"]
            pb = (0.0 if s == "G0" else 2.0) if good else 99.0
            methods[m] = dict(
                p_block=pb,
                fwer=pb if good else 0.0,
                fdr=0.0,
                power_any=None if good else 99.0,
                miss_pct=None if good else 1.0,
                wrong_reason=None if good else 0.0,
                mean_runs=765.0 * 0.6,
                mean_min=765.0 * 0.6 * NG.RUN_S / 60.0,
            )
        grid[s] = dict(scn=s, good=bool(good), n_bad=sc["n_bad"], methods=methods)
    rel = {
        m: dict(savings=30.0, false_alarm=1.0, detection=99.0, accuracy=99.0, ppv=99.0)
        for m in NG.METHODS
    }
    return dict(
        grid=grid,
        reliability=rel,
        reps=50000,
        seed_base=NG.SEED_BASE,
        env=dict(system="Linux", machine="x86_64", cpu=4, python="3.12", numpy="2.5.4"),
        scenario_order=NG.SCENARIO_ORDER,
        scenarios=NG.SCENARIOS,
        looks=list(NG.LOOKS),
        drift_sweep_sigmas=list(NG.DRIFT_SIGMAS),
        drift_phi=NG.DRIFT_PHI,
        drift_sweep=[
            dict(
                sigma=0.0,
                overdispersion=dict(var_ratio=1.0),
                methods={m: dict(fwer=2.0) for m in NG.METHODS},
            )
        ],
        burst_sweep=[
            dict(
                rate=0.0,
                p_avg_pct=1.5,
                overdispersion=dict(var_ratio=1.0),
                methods={m: dict(fwer=1.0) for m in NG.METHODS},
                iid_ref={m: dict(fwer=1.0) for m in NG.METHODS},
            )
        ],
        ramp_sweep=[
            dict(
                p_end_pct=8.0,
                methods={m: dict(power_any=99.0, mean_runs=765.0) for m in NG.METHODS},
            )
        ],
    )


def test_gate_criteria_directions_and_red_cells() -> None:
    assert len(ngate.CRITERIA) == 8 and len(ngate.CRIT_KEYS) == 8
    assert len(ngate.IID_KEYS) == 3 and len(ngate.NONSTATIONARY_KEYS) == 5
    assert ngate.RECOMMENDED == ("BONF_OBF", "HOLM_OBF", "BH_POCOCK")
    ev = ngate.evaluate(_fake_report())
    assert ev["total_cells"] == 40 and ev["green_cells"] == 40
    assert ev["green"] == list(NG.METHODS)
    assert ev["green_iid"] == 15 and ev["green_nonstationary"] == 25

    # 비정상 기준 빨간 칸: BONF×OBF 드리프트 차단률 31.7 % → red, BH×Pocock 버스트 85.4 % → red
    rep = _fake_report()
    rep["grid"]["G2"]["methods"]["BONF_OBF"]["p_block"] = 31.7
    rep["grid"]["G3"]["methods"]["BH_POCOCK"]["p_block"] = 85.4
    rep["grid"]["B3"]["methods"]["BH_POCOCK"]["wrong_reason"] = 53.5
    rep["grid"]["B4"]["methods"]["BH_POCOCK"]["power_any"] = 75.9
    rep["grid"]["B4"]["methods"]["BH_POCOCK"]["miss_pct"] = 24.1
    rep["reliability"]["BH_POCOCK"]["savings"] = 31.6
    rep["reliability"]["BONF_OBF"]["savings"] = 13.5
    ev2 = ngate.evaluate(rep)
    bonf = ev2["rows"]["BONF_OBF"]
    assert bonf["red"] == ["alpha_drift", "savings"] and bonf["passed"] == 6
    assert bonf["iid_passed"] == 3 and bonf["nonstationary_passed"] == 3
    bh = ev2["rows"]["BH_POCOCK"]
    assert set(bh["red"]) == {"alpha_burst", "miss_ramp", "misattrib"}
    assert bh["passed"] == 5 and bh["nonstationary_passed"] == 2
    assert ev2["green"] == ["SINGLE", "NAIVE", "HOLM_OBF"]
    assert ev2["green_cells"] == 35
    assert ev2["green_iid"] == 15 and ev2["green_nonstationary"] == 20
    # 표시값(소수 첫째 자리) 판정: 2.54 → 2.5 통과, 2.56 → 2.6 빨강
    rep3 = _fake_report()
    rep3["grid"]["G1"]["methods"]["BONF_OBF"]["p_block"] = 2.54
    assert ngate.evaluate(rep3)["rows"]["BONF_OBF"]["passed"] == 8
    rep3["grid"]["G1"]["methods"]["BONF_OBF"]["p_block"] = 2.56
    ev3 = ngate.evaluate(rep3)
    assert ev3["rows"]["BONF_OBF"]["passed"] == 7
    assert ev3["rows"]["BONF_OBF"]["red"] == ["alpha_edge"]
    # 리포트에 제목·기준·판정이 찍힌다
    text = ngate.render_text(ngate.evaluate(_fake_report()), _fake_report())
    assert "무선 FW QA #18" in text and "실행 환경: Linux" in text
    assert "GREEN: SINGLE, NAIVE, BONF_OBF, HOLM_OBF, BH_POCOCK" in text
    assert "5규칙 40/40칸 통과 (i.i.d. 15/15 · 비정상 25/25)" in text
    text2 = ngate.render_text(ev2, rep)
    assert "5규칙 35/40칸 통과 (i.i.d. 15/15 · 비정상 20/25)" in text2
    assert "BONF_OBF: 6/8" in text2 and "BH_POCOCK: 5/8" in text2
