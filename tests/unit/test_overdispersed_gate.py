"""과대산포 보정 게이트의 핵심 계산을 고정한다(무선 FW QA #19).

여기서 지키는 것은 여섯 가지다.

  · **상수 계약** — #17·#18 의 배치 8개·θ=2.0 %·한쪽 α=2.5 %·1런 6.4447초를 그대로 이어받고,
    파일럿 120런(열람 4)·ρ 격자·α₂=0.01 이 문서대로 고정돼 있다.
  · **베타-이항 경계** — 구적 가중치가 평균 θ·분산 θ(1−θ)ρ 를 맞추고, ρ=0 이면 #17 이항 경계와
    같으며, ρ 가 커질수록 경계 hi_i 가 단조 증가한다.
  · **스트림 생성기** — 드리프트 평균 유지·과대산포 증가, 버스트 평균 공식 일치, 램프 평균 수렴.
  · **진단** — 가로 분산비 φ̂_cross 는 i.i.d. 에서 1 근처, 버스트에서 크게 오른다.
    파일럿 이진 런 테스트 z 는 버스트에서 음수, i.i.d. 에서 0 근처다.
  · **2단 확인(LOO)** — 고른 초과가 한 구간에 몰린 지표는 확인되지 않고, 모든 구간에 퍼진
    지표는 확인된다.
  · **게이트** — 7규칙 × 8기준 = 56칸, 표시값(소수 첫째 자리)으로 판정, 통합 신뢰도 공식.
"""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day19 import gate as ogate
from experiments.wireless.day19 import overdispersed_gate as OG


# ────────────────────────────── 상수와 시나리오 ──────────────────────────────
def test_constants_inherit_the_day17_contract() -> None:
    assert OG.RUN_S == SG.RUN_S == 6.4447
    assert OG.THETA_OK == 2.0 and OG.ALPHA_SIDE == 0.025
    assert OG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765) and OG.N_MAX == 765
    assert OG.M_FULL == 12 and OG.NORMAL_P == 0.005
    assert OG.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert sum(OG.INTERVALS) == OG.N_MAX
    assert (
        OG.PILOT_IDX == 4
        and OG.PILOT == 120
        and OG.PILOT_INTERVALS == (10, 10, 20, 40, 40)
    )
    assert OG.RHO_GRID == (0.0, 0.0005, 0.001, 0.002, 0.004, 0.008, 0.016)
    assert OG.RHO_STATIC == 0.002 and OG.ALPHA2 == 0.01
    assert OG.SEED_BASE == 20261223 and OG.REPS_DEFAULT == 30000
    assert OG.ALL_METHODS == (
        "FIXED",
        "BB_STATIC",
        "BB_PLUGIN",
        "STAB",
        "FIXED_2S",
        "BB_PLUGIN_2S",
        "STAB_2S",
    )
    assert OG.METHOD_TWO_STAGE["STAB_2S"] and OG.METHOD_TWO_STAGE["FIXED_2S"]
    assert not OG.METHOD_TWO_STAGE["BB_PLUGIN"] and not OG.METHOD_TWO_STAGE["STAB"]
    assert OG.METHOD_BB["STAB"] == "stab" and OG.METHOD_BB["BB_PLUGIN"] == "plugin"
    assert OG.FIXED_HI == (10, 12, 16, 20, 21, 20, 22, 28)


def test_scenario_truth_and_bad_metric_placement() -> None:
    assert OG.SCENARIO_ORDER == ["G0", "G1", "G2", "G3", "B1", "B2", "B3", "B4", "B5"]
    assert OG.GOOD_SCENARIOS == ["G0", "G1", "G2", "G3"]
    assert OG.BAD_SCENARIOS == ["B1", "B2", "B3", "B4", "B5"]
    g1 = dict(OG.scenario_groups("B1"))
    assert g1 == {tuple(i for i in range(12) if i != 3): 0.005, (3,): 0.05}
    g5 = dict(OG.scenario_groups("B5"))
    assert g5[(1, 2, 3)] == 0.05
    assert OG.SCENARIOS["G2"]["p_good"] == 0.015 and OG.SCENARIOS["G2"]["sigma"] == 0.6
    assert OG.SCENARIOS["B3"]["burst_rate"] == 0.30 and OG.SCENARIOS["B3"]["n_bad"] == 1


# ────────────────────────────── 베타-이항 경계 ──────────────────────────────
def test_beta_quadrature_matches_mean_and_variance() -> None:
    theta = 0.02
    for rho in (0.0005, 0.002, 0.008):
        p, w = OG._beta_quadrature(rho)
        assert w.sum() == pytest.approx(1.0, abs=1e-12)
        assert float((w * p).sum()) == pytest.approx(theta, abs=2e-4)
        var = float((w * p * p).sum()) - float((w * p).sum()) ** 2
        assert var == pytest.approx(theta * (1 - theta) * rho, rel=0.08)


def test_bb_boundary_recovers_binomial_at_rho_zero_and_grows_with_rho() -> None:
    assert OG.bb_boundary_table(0.0) == OG.FIXED_HI
    prev = OG.FIXED_HI
    for rho in OG.RHO_GRID[1:]:
        hi = OG.bb_boundary_table(rho)
        assert len(hi) == 8
        assert all(b >= a for a, b in zip(prev, hi))  # 단조 증가
        assert hi[-1] > OG.FIXED_HI[-1]
        prev = hi
    # 765런 경계는 28 → 31 → 34 → 39 → 47 → 61 → 84
    assert [OG.bb_boundary_table(r)[-1] for r in OG.RHO_GRID] == [
        28,
        31,
        34,
        39,
        47,
        61,
        84,
    ]
    # 소비한 누적 기각 확률은 레벨 α/12 = 0.2083 % 이하
    for rho in (0.0005, 0.002, 0.008):
        cross = OG._BB_CROSS_CACHE[
            ("obf", round(OG.ALPHA_SIDE / 12, 12), round(rho, 10))
        ]
        assert cross <= OG.ALPHA_SIDE / 12 * 100.0 * 1.15  # 표시 단위(%)


def test_rho_snaps_up_to_grid() -> None:
    g = np.array(OG.RHO_GRID)
    idx = OG.rho_to_grid_index(
        np.array([0.0, 0.0001, 0.0005, 0.0006, 0.003, 0.05, -1.0])
    )
    assert list(idx) == [0, 1, 1, 2, 4, 6, 0]
    rs = [0.0, 0.0001, 0.0005, 0.0006, 0.003, 0.05, -1.0]
    assert all(g[i] >= min(r, OG.RHO_CAP) - 1e-12 for i, r in zip(idx, rs))
    assert g[idx[5]] == OG.RHO_CAP  # 격자 끝을 넘으면 상한으로


# ────────────────────────────── 스트림 생성기 ──────────────────────────────
def test_simulate_iid_is_cumulative_deterministic_and_has_pilot() -> None:
    reps = 2000
    hist, pilot = OG.simulate_iid(
        OG.scenario_groups("G1"), reps, np.random.default_rng(7)
    )
    assert len(hist) == 8 and all(h.shape == (reps, 12) for h in hist)
    assert pilot.shape == (reps, 12, OG.PILOT) and pilot.dtype == bool
    for a, b in zip(hist, hist[1:]):
        assert bool((b >= a).all())
    # 파일럿 누적은 이진 결과열의 합과 정확히 같다
    cum = np.cumsum(pilot, axis=-1)
    for i, n in enumerate(OG.LOOKS[: OG.PILOT_IDX + 1]):
        assert np.array_equal(hist[i], cum[..., n - 1])
    assert hist[-1].mean() / OG.N_MAX == pytest.approx(0.02, abs=0.0015)
    again, pilot2 = OG.simulate_iid(
        OG.scenario_groups("G1"), reps, np.random.default_rng(7)
    )
    assert np.array_equal(hist[-1], again[-1]) and np.array_equal(pilot, pilot2)


def test_simulate_drift_keeps_mean_and_inflates_dispersion() -> None:
    reps = 4000
    groups = [(tuple(range(12)), 0.02)]
    out = {}
    for sigma in (0.0, 0.20, 0.60):
        hist, pilot = OG.simulate_drift(
            groups, sigma, OG.DRIFT_PHI, reps, np.random.default_rng(11)
        )
        out[sigma] = OG.describe_overdispersion(hist)
        assert pilot.shape == (reps, 12, OG.PILOT)
    for sigma in (0.20, 0.60):
        assert out[sigma]["p_hat_pct"] == pytest.approx(2.0, abs=0.15)
    assert out[0.20]["var_ratio"] > 1.25
    assert out[0.60]["var_ratio"] > 2.5
    assert out[0.60]["var_ratio"] > out[0.20]["var_ratio"] > out[0.0]["var_ratio"]


def test_simulate_burst_mean_matches_formula_and_overdisperses() -> None:
    reps = 4000
    groups = [(tuple(range(12)), OG.BURST_BASE)]
    lam, L, pb = 0.30, OG.BURST_LEN, OG.BURST_P
    f = 1.0 - np.exp(-lam * L / 100.0)
    p_avg = OG.BURST_BASE * (1 - f) + pb * f
    hist, pilot = OG.simulate_burst(groups, lam, L, pb, reps, np.random.default_rng(5))
    od = OG.describe_overdispersion(hist)
    assert od["p_hat_pct"] == pytest.approx(100 * p_avg, abs=0.2)
    assert od["var_ratio"] > 3.0
    assert pilot.shape == (reps, 12, OG.PILOT)
    # 버스트가 없으면 i.i.d. 와 같다
    hist0, _ = OG.simulate_burst(groups, 0.0, L, pb, reps, np.random.default_rng(5))
    assert OG.describe_overdispersion(hist0)["var_ratio"] == pytest.approx(
        1.0, abs=0.12
    )


def test_simulate_ramp_follows_the_ramp_mean() -> None:
    reps = 4000
    hist, pilot = OG.simulate_ramp(
        0.005, 0.005, 0.08, (3,), reps, np.random.default_rng(9)
    )
    assert hist[-1][:, 3].mean() / OG.N_MAX == pytest.approx(0.0425, abs=0.002)
    assert hist[-1][:, 0].mean() / OG.N_MAX == pytest.approx(0.005, abs=0.0008)
    assert pilot.shape == (reps, 12, OG.PILOT)
    for a, b in zip(hist, hist[1:]):
        assert bool((b >= a).all())


# ────────────────────────────── 진단 ──────────────────────────────
def test_cross_dispersion_is_one_under_iid_and_high_under_burst() -> None:
    reps = 2500
    g1, _ = OG.simulate_iid([(tuple(range(12)), 0.02)], reps, np.random.default_rng(21))
    iid = OG.cross_dispersion(g1, 7)
    assert 0.6 <= float(np.median(iid)) <= 1.4
    assert 0.7 <= float(iid.mean()) <= 1.4
    g3, _ = OG.simulate_burst(
        [(tuple(range(12)), 0.005)], 0.30, 12, 0.35, reps, np.random.default_rng(22)
    )
    burst = OG.cross_dispersion(g3, 7)
    assert float(np.median(burst)) > 3.0
    # 불량 지표가 3개 섞여도 중앙값이라 끌려가지 않는다
    b5, _ = OG.simulate_iid(
        [(tuple(i for i in range(12) if i not in (1, 2, 3)), 0.005), ((1, 2, 3), 0.05)],
        reps,
        np.random.default_rng(23),
    )
    assert float(np.median(OG.cross_dispersion(b5, 7))) < 3.0
    # 시간 방향 풀링 Pearson 은 i.i.d. 에서 1 근처
    t = OG.dispersion_phi(g1, 7)
    assert 0.85 <= float(t.mean()) <= 1.15
    assert np.array_equal(OG.phi_combined(g1, 7), np.maximum(t, iid))


def test_runs_test_and_precheck_flags() -> None:
    reps = 2500
    _, p_iid = OG.simulate_iid(
        [(tuple(range(12)), 0.02)], reps, np.random.default_rng(31)
    )
    rt_iid = OG.runs_test_z(p_iid)
    assert abs(float(rt_iid["z"].mean())) < 0.3
    _, p_b = OG.simulate_burst(
        [(tuple(range(12)), 0.005)], 0.30, 12, 0.35, reps, np.random.default_rng(32)
    )
    rt_b = OG.runs_test_z(p_b)
    assert float(rt_b["z"].mean()) < -2.0  # 몰림 = 음수
    # 파일럿에서는 버스트만 분리된다 — i.i.d. 에서는 거의 울리지 않는다
    h_iid, _ = OG.simulate_iid(
        [(tuple(range(12)), 0.02)], reps, np.random.default_rng(33)
    )
    series = OG.precheck_series(h_iid, p_iid)
    assert series[0] is None and series[OG.PILOT_IDX] is not None
    assert float(series[OG.PILOT_IDX]["unstable"].mean()) < 0.25
    h_b, _ = OG.simulate_burst(
        [(tuple(range(12)), 0.005)], 0.30, 12, 0.35, reps, np.random.default_rng(34)
    )
    series_b = OG.precheck_series(h_b, p_b)
    assert float(series_b[OG.PILOT_IDX]["runs_flag"].mean()) > 0.5
    assert float(series_b[OG.PILOT_IDX]["unstable"].mean()) > 0.6
    summ = OG.precheck_summary(series_b)
    assert summ["pilot"]["any"] == pytest.approx(
        100.0 * float(series_b[OG.PILOT_IDX]["unstable"].mean())
    )
    assert summ["last"]["n"] == 765


# ────────────────────────────── 2단 확인 ──────────────────────────────
def test_confirm_loo_keeps_spread_excess_and_drops_single_interval_burst() -> None:
    d = np.array(OG.INTERVALS)
    n = OG.N_MAX
    # (a) 모든 구간에 고르게 퍼진 5 % 회귀 — 확인된다
    spread = np.round(0.05 * d).astype(int)

    def rows(per_interval):
        inc = [np.zeros((1, 12), dtype=int) for _ in range(8)]
        for j in range(8):
            inc[j][0, 3] = int(per_interval[j])
        K = np.zeros((1, 12), dtype=int)
        K[0, 3] = int(np.sum(per_interval))
        return inc, K

    cand = np.zeros((1, 12), dtype=bool)
    cand[0, 3] = True
    inc_a, K_a = rows(spread)
    conf = OG.confirm_loo(inc_a, 7, n, K_a, cand)
    assert bool(conf[0, 3])
    # (b) 마지막 385런 구간 하나에만 몰린 버스트(18건) — 765런 누적 28건을 넘어도 확인되지 않는다
    bursty = np.array([0, 0, 0, 0, 0, 4, 6, 18])  # 합 28 = FIXED 경계와 같은 수
    inc_b, K_b = rows(bursty)
    conf_b = OG.confirm_loo(inc_b, 7, n, K_b, cand)
    assert not bool(conf_b[0, 3])
    # (c) 후보가 많으면 Bonferroni α₂/c 로 더 엄격해진다
    spread2 = np.round(0.04 * d).astype(
        int
    )  # LOO 16건 → c=1 α2=0.01 통과, c=12 α2/12 미달
    inc_c, K_c = rows(spread2)
    cand2 = np.zeros((1, 12), dtype=bool)
    cand2[0, :] = True
    conf1 = OG.confirm_loo(inc_c, 7, n, K_c, cand)
    conf12 = OG.confirm_loo(inc_c, 7, n, K_c, cand2)
    assert bool(conf1[0, 3]) and not bool(conf12[0, 3])


def test_reject_at_look_uses_fixed_for_none_and_beta_binomial_for_plugin() -> None:
    hi = OG.FIXED_HI[7]
    K = np.zeros((3, 12), dtype=np.int32)
    K[0, 0] = hi - 1  # FIXED 경계 아래
    K[1, 0] = hi  # FIXED 경계
    K[2, 0] = OG.bb_boundary_table(0.002)[7]  # ρ=0.002 경계(39)
    phi = np.zeros(3)
    phi[1] = 1.0 + (0.002 * (765 - 1))  # ρ̂=0.002 → 격자 0.002
    phi[2] = 1.0 + (0.002 * (765 - 1))
    none = OG.reject_at_look("FIXED", 7, 765, K, phi, None, OG.BB_TABLES, OG.FIXED_HI)
    assert list(none[:, 0]) == [False, True, True]
    plug = OG.reject_at_look(
        "BB_PLUGIN", 7, 765, K, phi, None, OG.BB_TABLES, OG.FIXED_HI
    )
    assert list(plug[:, 0]) == [False, False, True]  # 28 < 39 경계
    # STAB: 비정상으로 분리되지 않은 표본은 고정 이항 경계를 그대로 쓴다
    unstable = np.array([False, True, True])
    stab = OG.reject_at_look(
        "STAB", 7, 765, K, phi, unstable, OG.BB_TABLES, OG.FIXED_HI
    )
    assert list(stab[:, 0]) == [False, False, True]
    # i=0 은 추정 전이라 모든 규칙이 고정 경계
    K0 = np.full((1, 12), 10, dtype=np.int32)
    assert bool(
        OG.reject_at_look(
            "BB_PLUGIN", 0, 10, K0, np.array([5.0]), None, OG.BB_TABLES, OG.FIXED_HI
        )[0, 0]
    )
    # 고정 ρ0 경계는 static_rho 인자로 바꿀 수 있다
    r0 = OG.reject_at_look(
        "BB_STATIC", 7, 765, K, None, None, OG.BB_TABLES, OG.FIXED_HI, static_rho=0.016
    )
    assert list(r0[:, 0]) == [False, False, False]  # ρ=0.016 경계 84


def test_evaluate_method_counts_stops_and_two_stage_confirmation() -> None:
    reps = 4
    hist = [np.zeros((reps, 12), dtype=np.int32) for _ in OG.LOOKS]
    # rep0: 불량 지표(3)가 모든 구간에 고르게 5 % → 열람 7 에서 1차 기각 + 2단 확인
    spread = np.round(0.05 * np.array(OG.INTERVALS)).astype(int)
    hist[7][0] = 0
    for j, n in enumerate(OG.LOOKS):
        hist[7][0] = hist[7][0]  # noqa: B018 - 사유: rep0 자기 대입 잔여(동작 없음)
    cum = np.cumsum(spread)
    for j, n in enumerate(OG.LOOKS):
        hist[j][0] = 0
        hist[j][0, 3] = cum[j]
    # rep1: 같은 28건이지만 마지막 구간 버스트에 몰림 → 2단 확인에서 철회
    bursty = np.array([0, 0, 0, 0, 0, 4, 6, 18])
    cb = np.cumsum(bursty)
    for j in range(8):
        hist[j][1] = 0
        hist[j][1, 3] = cb[j]
    # rep2, rep3: 아무 일도 없음
    bad = np.zeros(12, dtype=bool)
    bad[3] = True
    null_mask = ~bad
    fixed = OG.evaluate_method(hist, "FIXED", null_mask, bad)
    assert fixed["p_block"] == pytest.approx(50.0)  # rep0·rep1 둘 다 경계 28 이상
    assert fixed["power_any"] == pytest.approx(50.0)
    two = OG.evaluate_method(hist, "FIXED_2S", null_mask, bad)
    assert two["p_block"] == pytest.approx(25.0)  # 버스트 몰림은 철회
    assert two["power_any"] == pytest.approx(25.0)
    assert two["wrong_reason"] == pytest.approx(0.0)
    # 정상 지표가 몰려 넘으면 차단이지만 오귀인으로 센다
    hist2 = [h.copy() for h in hist]
    for j in range(8):
        hist2[j][1, 3] = cb[j]
        hist2[j][1, 0] = 0
    # rep1 의 28건을 정상 지표 0 으로 옮기고 불량 지표 3 은 0
    for j in range(8):
        hist2[j][1, 0] = cb[j]
        hist2[j][1, 3] = 0
    wrong = OG.evaluate_method(hist2, "FIXED", null_mask, bad)
    assert wrong["wrong_reason"] == pytest.approx(25.0)


# ────────────────────────────── 통합 신뢰도 · 게이트 ──────────────────────────────
def test_pooled_reliability_formulas() -> None:
    grid = {}
    for s, sc in OG.SCENARIOS.items():
        methods = {}
        for m in OG.ALL_METHODS:
            good = sc["good"]
            methods[m] = dict(
                p_block=25.0 if good else 90.0,
                wrong_reason=None if good else 1.0,
                mean_runs=765.0 * 0.70,
                mean_min=(765.0 * 0.70) * OG.RUN_S / 60.0,
            )
        grid[s] = dict(scn=s, good=bool(sc["good"]), n_bad=sc["n_bad"], methods=methods)
    rel = OG.pooled_reliability(grid, "FIXED")
    assert rel["false_alarm"] == pytest.approx(25.0)
    assert rel["detection"] == pytest.approx(90.0)
    assert rel["accuracy"] == pytest.approx(0.5 * (75.0 + 90.0))
    assert rel["ppv"] == pytest.approx(100.0 * 90.0 / 115.0)
    assert rel["savings"] == pytest.approx(30.0)
    assert rel["wrong_reason"] == pytest.approx(1.0)


def _fake_report() -> dict:
    grid = {}
    for s, sc in OG.SCENARIOS.items():
        methods = {}
        for m in OG.ALL_METHODS:
            good = sc["good"]
            pb = (0.0 if s == "G0" else 2.0) if good else 99.0
            methods[m] = dict(
                p_block=pb,
                fwer=pb if good else 0.0,
                fdr=0.0,
                wrong_reason=None if good else 1.0,
                miss_pct=None if good else 1.0,
                power_any=None if good else 99.0,
                mean_runs=765.0 * 0.6,
                mean_min=765.0 * 0.6 * OG.RUN_S / 60.0,
            )
        grid[s] = dict(scn=s, good=bool(sc["good"]), n_bad=sc["n_bad"], methods=methods)
    rel = {
        m: dict(savings=30.0, false_alarm=1.0, detection=99.0, accuracy=99.0, ppv=99.0)
        for m in OG.ALL_METHODS
    }
    return dict(
        grid=grid,
        reliability=rel,
        reps=OG.REPS_DEFAULT,
        seed_base=OG.SEED_BASE,
        env=dict(system="Linux", machine="x86_64", cpu=4, python="3.12", numpy="2.5.4"),
        scenario_order=OG.SCENARIO_ORDER,
        scenarios=OG.SCENARIOS,
        looks=list(OG.LOOKS),
        rho_grid=list(OG.RHO_GRID),
        fixed_hi=list(OG.FIXED_HI),
        bb_hi={str(r): list(OG.bb_boundary_table(r)) for r in OG.RHO_GRID},
        drift_sweep=[
            dict(
                sigma=0.0,
                overdispersion=dict(var_ratio=1.0),
                precheck=dict(last=dict(any=10.0)),
                methods={m: dict(fwer=2.0) for m in OG.ALL_METHODS},
            )
        ],
        burst_sweep=[
            dict(
                rate=0.0,
                p_avg_pct=1.5,
                overdispersion=dict(var_ratio=1.0),
                precheck=dict(last=dict(any=10.0)),
                methods={m: dict(fwer=1.0) for m in OG.ALL_METHODS},
                iid_ref={m: dict(fwer=1.0) for m in OG.ALL_METHODS},
            )
        ],
        ramp_sweep=[
            dict(
                p_end_pct=8.0, methods={m: dict(power_any=99.0) for m in OG.ALL_METHODS}
            )
        ],
        rho_static_sweep=[
            dict(
                rho=0.0,
                hi=list(OG.FIXED_HI),
                results={
                    s: dict(p_block=1.0, power_any=99.0)
                    for s in ("G1", "G2", "G3", "B1", "B2", "B3")
                },
            )
        ],
        diag={
            s: dict(by_look={"4": dict(any=10.0), "7": dict(any=20.0)})
            for s in OG.SCENARIO_ORDER
        },
    )


def test_gate_criteria_directions_and_red_cells() -> None:
    assert len(ogate.CRITERIA) == 8 and len(ogate.CRIT_KEYS) == 8
    assert len(ogate.IID_KEYS) == 3 and len(ogate.NONSTATIONARY_KEYS) == 5
    assert ogate.RECOMMENDED == ("BB_PLUGIN_2S", "STAB_2S")
    ev = ogate.evaluate(_fake_report())
    assert ev["total_cells"] == 56 and ev["green_cells"] == 56
    assert ev["green"] == list(OG.ALL_METHODS)
    assert ev["green_iid"] == 21 and ev["green_nonstationary"] == 35

    # #18 실측 빨간 칸이 그대로 재현되는지: FIXED 드리프트 31.1 · 버스트 65.3 · 오귀인 19.2
    rep = _fake_report()
    rep["grid"]["G2"]["methods"]["FIXED"]["p_block"] = 31.1
    rep["grid"]["G3"]["methods"]["FIXED"]["p_block"] = 65.3
    rep["grid"]["B3"]["methods"]["FIXED"]["wrong_reason"] = 19.2
    rep["grid"]["B4"]["methods"]["FIXED"]["power_any"] = 81.7
    rep["grid"]["B4"]["methods"]["FIXED"]["miss_pct"] = 18.3
    rep["reliability"]["FIXED"]["savings"] = 13.6
    ev2 = ogate.evaluate(rep)
    fixed = ev2["rows"]["FIXED"]
    assert set(fixed["red"]) == {
        "alpha_drift",
        "alpha_burst",
        "miss_ramp",
        "misattrib",
        "savings",
    }
    assert (
        fixed["passed"] == 3
        and fixed["iid_passed"] == 3
        and fixed["nonstationary_passed"] == 0
    )
    # 표시값(소수 첫째 자리) 판정
    rep3 = _fake_report()
    rep3["grid"]["G1"]["methods"]["BB_PLUGIN"]["p_block"] = 2.54
    assert ogate.evaluate(rep3)["rows"]["BB_PLUGIN"]["passed"] == 8
    rep3["grid"]["G1"]["methods"]["BB_PLUGIN"]["p_block"] = 2.56
    ev3 = ogate.evaluate(rep3)
    assert ev3["rows"]["BB_PLUGIN"]["passed"] == 7
    assert ev3["rows"]["BB_PLUGIN"]["red"] == ["alpha_edge"]
    text = ogate.render_text(ogate.evaluate(_fake_report()), _fake_report())
    assert "무선 FW QA #19" in text and "실행 환경: Linux" in text
    assert "7규칙 56/56칸 통과 (i.i.d. 21/21 · 비정상 35/35)" in text
    text2 = ogate.render_text(ev2, rep)
    assert "FIXED: 3/8" in text2 and "7규칙" in text2
