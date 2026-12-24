"""18편 — 시스템 식별·도메인 랜덤화·능동 탐색 모델과 게이트를 고정한다.

지키는 것:
  · 벤치 모델 결정론과 물리(정상상태 속도 (g−μ)/β, g↑ → 빠름)
  · 자극 설계 — A-최적이 스텝보다 오차·조건수가 낮고, 피셔 정보가 실제 경계 예측으로 이어진다
  · 가우스-뉴턴은 잡음 없는 궤적에서 θ* 를 되찾고, CI95 커버리지가 유지된다
  · EKF(상태·파라미터 5상태)는 온라인으로 수렴한다
  · 폐루프 과제 분류(성공/오버슈트/언더슈트)와 DR — SysID 보정 DR 이 DR 없음·과넓은 DR 을 이긴다
  · 능동 탐색 — 보정 시뮬레이터 가이드가 300회에 경계를 85 % 이상 덮고, 잔차 0.02 면 무너진다
  · 게이트 21/21 GREEN
"""

from __future__ import annotations

import math
import random

import pytest

from experiments.physical_ai import bottlenecks as B
from experiments.physical_ai import gate18 as g18
from experiments.physical_ai import sysid_active as S


@pytest.fixture(scope="module")
def res() -> dict:
    return S.run_all()


# ────────────────────────────── A. 벤치 모델·SysID ──────────────────────────────
def test_simulate_is_deterministic_and_starts_at_zero() -> None:
    u = S.design_step()
    a = S.simulate(u, S.THETA_TRUE)
    b = S.simulate(u, S.THETA_TRUE)
    assert a == b
    assert len(a) == len(u) + 1 and a[0] == 0.0


def test_terminal_velocity_matches_dynamics() -> None:
    """u=+1 정상상태: g − β·v − μ·tanh(v/V0) = 0."""
    u = [1.0] * 1500  # 30 s — 정상상태까지 충분히
    xs = S.simulate(u, S.THETA_TRUE)
    v_ss = (xs[-1] - xs[-2]) / S.DT
    g, b, mu = S.THETA_TRUE
    resid = g - b * v_ss - mu * math.tanh(v_ss / S.V0)
    assert abs(resid) < 1e-3


def test_simulator_nominal_is_optimistic() -> None:
    u = S.design_step()
    true_end = S.simulate(u, S.THETA_TRUE)[-1]
    sim_end = S.simulate(u, S.THETA_SIM)[-1]
    assert S.THETA_SIM[0] > S.THETA_TRUE[0] and S.THETA_SIM[1] < S.THETA_TRUE[1]
    assert S.THETA_SIM[2] < S.THETA_TRUE[2]


def test_noiseless_fit_recovers_true_parameters() -> None:
    u, _ = S.design_a_optimal(S.THETA_SIM)
    y = S.simulate(u, S.THETA_TRUE)  # 잡음 0
    th, F, cost = S.fit_gauss_newton(S.THETA_SIM, u, y)
    for k in range(3):
        assert th[k] == pytest.approx(S.THETA_TRUE[k], rel=2e-3)
    assert cost < 1e-6
    assert F.shape == (3, 3)


def test_a_optimal_design_is_deterministic_and_well_conditioned() -> None:
    u, blocks = S.design_a_optimal(S.THETA_SIM)
    u2, blocks2 = S.design_a_optimal(S.THETA_SIM)
    assert u == u2 and blocks == blocks2
    assert len(u) == S.N_BENCH and len(blocks) == S.N_BENCH // 15
    assert max(abs(x) for x in u) <= 1.0
    F_a = S.scaled_fisher(S.THETA_TRUE, u)
    F_s = S.scaled_fisher(S.THETA_TRUE, S.design_step())
    import numpy as np

    assert np.linalg.cond(F_a) < np.linalg.cond(F_s) / 50.0


def test_prbs_and_designs_have_bench_length() -> None:
    for u in (
        S.design_const(),
        S.design_slow(),
        S.design_step(),
        S.design_prbs(seed=3),
    ):
        assert len(u) == S.N_BENCH
        assert max(abs(x) for x in u) <= 1.0


# ────────────────────────────── B. SysID 실측 ──────────────────────────────
def test_sysid_error_ordering(res: dict) -> None:
    d = res["sysid"]["designs"]
    assert d["none"]["rms_rel_err_pct"] >= 20.0
    assert (
        d["aopt"]["rms_rel_err_pct"]
        < d["step"]["rms_rel_err_pct"]
        < d["prbs"]["rms_rel_err_pct"]
    )
    assert d["aopt"]["rms_rel_err_pct"] <= 0.2
    assert d["const"]["cond_median"] > 1e6  # 정상상태 한 점은 파라미터가 강하게 얽힌다


def test_sysid_ci_coverage_is_calibrated(res: dict) -> None:
    d = res["sysid"]["designs"]
    for k in ("const", "slow", "step", "prbs", "aopt"):
        assert d[k]["ci95_coverage_pct"] >= 80.0
    assert d["aopt"]["ci95_coverage_pct"] >= 90.0
    assert d["aopt"]["cond_median"] < 100.0


def test_ekf_converges_online_and_slower_than_batch(res: dict) -> None:
    at = res["sysid"]["ekf"]["rms_rel_err_pct_at"]
    assert at["60"] > at["120"] > at["180"] > at["300"]
    assert at["120"] <= 5.0 and at["300"] <= 2.0
    # 배치 A-최적(300틱 전체 사용)이 EKF 보다 정확하다
    assert res["sysid"]["designs"]["aopt"]["rms_rel_err_pct"] < at["300"]


def test_posterior_of_aopt_is_close_to_truth(res: dict) -> None:
    post = res["sysid"]["posterior"]["aopt"]
    for k in range(3):
        assert abs(post["theta_hat"][k] - S.THETA_TRUE[k]) / S.THETA_TRUE[k] < 0.01
        assert post["se_rel_pct"][k] < 1.0


# ────────────────────────────── C. 폐루프 과제·DR ──────────────────────────────
def test_run_task_classifies_success_and_overshoot() -> None:
    sim = (S.THETA_SIM[0], S.THETA_SIM[1], S.THETA_SIM[2], 0, 1.0)
    good = S.run_task((6.0, 2.2, 0.0), *sim)
    assert good["outcome"] == "success" and good["time_s"] is not None
    wild = S.run_task((25.0, 0.05, 0.0), *sim)
    assert wild["outcome"] == "overshoot" and wild["max_x"] > S.TARGET + S.OVERSHOOT


def test_deploy_scenario_ranges() -> None:
    g, b, mu, d, m = S.deploy_scenario(S.THETA_TRUE, 0.0, 0.0, 0.0)
    assert mu == pytest.approx(S.THETA_TRUE[2] * S.FRICTION_RANGE[0])
    assert d == 0 and m == pytest.approx(S.MASS_RANGE[0])
    g2, b2, mu2, d2, m2 = S.deploy_scenario(S.THETA_TRUE, 1.0, 1.0, 1.0)
    assert mu2 == pytest.approx(S.THETA_TRUE[2] * S.FRICTION_RANGE[1])
    assert d2 == S.DELAY_MAX and m2 == pytest.approx(S.MASS_RANGE[1])


def test_dr_ordering_and_tradeoff(res: dict) -> None:
    c = res["dr"]["conditions"]
    assert c["no_dr"]["success_pct"] <= 30.0
    assert c["dr_sysid_aopt"]["success_pct"] >= 90.0
    assert c["dr_sysid_prbs"]["success_pct"] >= 90.0
    assert c["dr_sysid_aopt"]["success_pct"] >= c["no_dr"]["success_pct"] + 60.0
    assert c["dr_sysid_aopt"]["p90_time_s"] <= c["dr_sim_15"]["p90_time_s"]
    assert (
        c["dr_sim_50"]["success_pct"] <= 50.0
    )  # 과넓은 DR 은 느려서 데드라인에 걸린다
    assert (
        c["no_dr"]["outcomes"]["overshoot"] >= 100
    )  # 지연을 모르는 DR 없음은 오버슈트로 죽는다
    # 시뮬레이터 노미널에서는 모두 성공하지만, DR 없음만 1.5 s 이하로 빠르다(느린 대가로 안전)
    for k, v in c.items():
        assert v["sim_nominal_outcome"] == "success"
    assert (
        c["no_dr"]["sim_nominal_time_s"]
        < c["dr_sysid_aopt"]["sim_nominal_time_s"]
        < c["dr_sim_50"]["sim_nominal_time_s"]
    )


# ────────────────────────────── D. 능동 탐색 ──────────────────────────────
def test_sim_boundary_anchors_lie_on_simulated_boundary() -> None:
    for gap in ((0.0, 0.0, 0.0), B.SIM_GAP):
        for mode, f, p, l in S._sim_boundary_anchors(gap)[::19]:
            ms = B.sim_margins(f, p, l, gap)
            k = {"slip": 0, "overload": 1, "latency": 2}[mode]
            assert abs(ms[k]) < 1e-9
            assert all(m > -1e-9 for i, m in enumerate(ms) if i != k)


def test_exploration_ordering(res: dict) -> None:
    m = res["exploration"]["methods"]
    assert m["sim_calibrated"]["coverage_pct"] >= 85.0
    assert m["uniform"]["coverage_pct"] <= 5.0
    assert m["lhs"]["coverage_pct"] <= 5.0
    assert (
        m["sim_raw"]["coverage_pct"] <= 5.0
    )  # 보정 안 된 시뮬레이터 경계는 0.1 어긋나 있다
    assert m["bisect_active"]["coverage_pct"] >= m["uniform"]["coverage_pct"]
    assert (
        m["sim_calibrated"]["coverage_pct"] >= 4.0 * m["bisect_active"]["coverage_pct"]
    )
    assert len(m["sim_calibrated"]["curve"]) == len(res["exploration"]["checkpoints"])
    assert m["sim_calibrated"]["curve"] == sorted(m["sim_calibrated"]["curve"])


def test_exploration_residual_cliff(res: dict) -> None:
    sweep = {
        round(x["residual"], 3): x["coverage_pct"]
        for x in res["exploration"]["residual_sweep"]
    }
    assert sweep[0.0] >= 85.0
    assert sweep[0.01] >= 85.0 and sweep[-0.01] >= 85.0
    assert sweep[0.02] <= 20.0 and sweep[-0.02] <= 20.0
    assert sweep[0.015] <= 75.0  # 0.015 에서 이미 무너지기 시작한다


def test_every_method_uses_the_full_budget(res: dict) -> None:
    # 커버리지는 300회 예산 기준 — 108칸 앵커(17편과 동일)
    assert res["exploration"]["budget"] == 300
    assert res["exploration"]["anchors"] == len(B.boundary_anchors()) == 108


# ────────────────────────────── E. 게이트 ──────────────────────────────
def test_gate_is_all_green(res: dict) -> None:
    g = g18.evaluate(res)
    assert g["green"], [
        c for grp in g["gates"].values() for c in grp["checks"] if not c["ok"]
    ]
    assert g["total"] == 21 and g["passed"] == 21


def test_gate_turns_red_when_calibration_is_removed(res: dict) -> None:
    import copy

    broken = copy.deepcopy(res)
    broken["exploration"]["methods"]["sim_calibrated"]["coverage_pct"] = 12.0
    broken["dr"]["conditions"]["dr_sysid_aopt"]["success_pct"] = 23.0
    g = g18.evaluate(broken)
    assert not g["gates"]["exploration"]["green"]
    assert not g["gates"]["dr"]["green"]
