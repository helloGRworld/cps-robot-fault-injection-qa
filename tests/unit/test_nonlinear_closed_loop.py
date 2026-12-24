"""19편 — 비선형(백래시·히스테리시스 마찰)·부분 관측 SysID + 보정 DR + 17편 안전 감시 닫힌 루프.

지키는 것:
  · 비선형 플랜트 결정론과 물리 — 백래시 유실 운동 2·gap, 스틱션 봉우리, 히스테리시스 루프
  · 부분 관측(위치만·2틱 지연·3 mm 잡음)에서 지연 격자 탐색이 2틱을 찾고, 비선형 모델이
    선형(18편) 모델보다 검증 롤아웃에서 10배 이상 정확하며 파라미터를 되찾는다
  · 선형 모델은 지연을 잘못 고르고 CI95 커버리지가 무너진다(모델 오차)
  · 온라인 EKF·UKF(11상태, 지연 측정)가 단조 수렴하고 위치 추정 RMSE ≤ 2 mm
  · 비선형 SysID 보정 DR 제어기가 DR 없음·선형 보정 DR·±15 % DR 을 이긴다
  · 17편 안전 감시(리미터·정지경계 가드·워치독 폴백)가 글리치·스톨 주입 폐루프에서
    불변식 위반을 줄이고 속도 상한을 지킨다
  · 게이트 36/36 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import math
import random

import pytest

from experiments.physical_ai import gate19 as g19
from experiments.physical_ai import nonlinear_closed_loop as N


@pytest.fixture(scope="module")
def res() -> dict:
    return N.run_all()


# ────────────────────────────── A. 비선형 플랜트 ──────────────────────────────
def test_simulate_nl_is_deterministic_and_has_bench_length() -> None:
    u = N.design_bench()
    a = N.simulate_nl(u, N.THETA_NL_TRUE)
    b = N.simulate_nl(u, N.THETA_NL_TRUE)
    assert a["x"] == b["x"] and a["q"] == b["q"]
    assert len(a["x"]) == len(u) + 1 and a["x"][0] == 0.0
    for k in ("q", "v", "z", "F"):
        assert len(a[k]) == len(u) + 1


def test_designs_have_bench_length_and_bounds() -> None:
    for u in (N.design_bench(), N.design_val()):
        assert len(u) == N.N_BENCH
        assert max(abs(x) for x in u) <= 1.0


def test_backlash_lost_motion_is_two_gap() -> None:
    h = N.hysteresis_metrics()
    assert abs(h["lost_motion_mm"] - 16.0) <= 1.0  # 2·gap = 16 mm
    assert h["play_2gap_mm"] == pytest.approx(16.0)
    # 백래시가 없으면 유실 운동이 없다
    h0 = N.hysteresis_metrics(
        (N.G_TRUE, N.B_TRUE, N.MU_C_TRUE, N.MU_S_TRUE, N.VS_TRUE, 1e-6)
    )
    assert h0["lost_motion_mm"] < 1.5  # 유격이 없으면 남는 건 한 틱 추종분뿐


def test_hysteresis_friction_has_loop_and_stiction_peak() -> None:
    h = N.hysteresis_metrics()
    assert h["friction_loop_area"] > 0.0
    assert abs(h["friction_loop_span"]) >= 0.05
    assert h["breakaway_peak"] > N.MU_C_TRUE  # 정지마찰 봉우리 > 쿨롱 마찰
    assert h["mu_s"] == pytest.approx(N.MU_S_TRUE)


def test_observe_is_delayed_and_missing_before_delay() -> None:
    x = N.simulate_nl(N.design_bench(), N.THETA_NL_TRUE)["x"]
    y = N.observe(x, delay=2, rng=random.Random(1))
    assert y[0] is None and y[1] is None and y[2] is not None
    assert abs(y[2] - x[0]) < 5 * N.X_SIGMA
    assert abs(y[100] - x[98]) < 5 * N.X_SIGMA


# ────────────────────────────── B. 배치 SysID ──────────────────────────────
def test_noiseless_nonlinear_fit_recovers_parameters() -> None:
    u = N.design_bench()
    x = N.simulate_nl(u, N.THETA_NL_TRUE)["x"]
    y: list[float | None] = [None] * (N.N_BENCH + 1)  # 지연 2틱 위치만, 잡음 0
    for t in range(N.DELAY_TRUE, N.N_BENCH + 1):
        y[t] = x[t - N.DELAY_TRUE]
    th, cost = N.fit_output_error(
        lambda uu, t: N.simulate_nl(uu, t)["x"],
        N.THETA_NL_NOMINAL,
        u,
        y,
        N.DELAY_TRUE,
        (N.NL_BOUNDS_LO, N.NL_BOUNDS_HI),
        iters=80,
    )
    for k in range(6):
        assert th[k] == pytest.approx(N.THETA_NL_TRUE[k], rel=1e-2), (k, th[k])
    assert cost < 1e-6


def test_delay_grid_picks_true_delay_for_nonlinear() -> None:
    u = N.design_bench()
    x = N.simulate_nl(u, N.THETA_NL_TRUE)["x"]
    y = N.observe(x, N.DELAY_TRUE, random.Random(1000))
    fd = N.fit_with_delay(
        lambda uu, t: N.simulate_nl(uu, t)["x"],
        N.THETA_NL_NOMINAL,
        u,
        y,
        (N.NL_BOUNDS_LO, N.NL_BOUNDS_HI),
    )
    assert fd["delay"] == N.DELAY_TRUE
    assert len(fd["grid"]) == 5


def test_linear_model_misreads_delay_and_loses_to_nonlinear(res: dict) -> None:
    lin, nl = res["sysid"]["linear"], res["sysid"]["nonlinear"]
    assert lin["delay_median"] == 4 and lin["delay_median"] != N.DELAY_TRUE
    assert (
        nl["delay_median"] == N.DELAY_TRUE
        and nl["delay_picks"]["2"] == res["sysid"]["seeds"]
    )
    assert lin["val_rollout_rms_mm_median"] >= 40.0
    assert nl["val_rollout_rms_mm_median"] <= 5.0
    assert lin["val_rollout_rms_mm_median"] >= 10.0 * nl["val_rollout_rms_mm_median"]
    assert lin["fit_rms_mm_median"] >= 4.0 and nl["fit_rms_mm_median"] <= 3.5


def test_nonlinear_parameters_are_recovered(res: dict) -> None:
    pm = res["sysid"]["nonlinear"]["param_median_rel_pct"]
    names = res["sysid"]["param_names_nl"]
    assert names == ["g", "beta", "mu_c", "mu_s", "v_s", "gap"]
    for name in ("g", "beta", "mu_c", "mu_s", "gap"):
        assert pm[names.index(name)] <= 5.0, (name, pm)
    assert pm[names.index("v_s")] <= 10.0
    assert res["sysid"]["nonlinear"]["rms_rel_err_pct"] <= 10.0
    # 선형 모델은 모델 오차 때문에 CI95 가 진실을 못 덮는다
    assert res["sysid"]["nonlinear"]["ci95_coverage_pct"] >= 70.0
    assert res["sysid"]["linear"]["ci95_coverage_pct"] <= 10.0


def test_posterior_of_nonlinear_seed0_fits_truth(res: dict) -> None:
    post = res["sysid"]["posterior_nonlinear"]
    assert post["delay"] == N.DELAY_TRUE
    for k in range(6):
        assert (
            abs(post["theta_hat"][k] - N.THETA_NL_TRUE[k]) / N.THETA_NL_TRUE[k] < 0.15
        )


# ────────────────────────────── C. 온라인 EKF·UKF ──────────────────────────────
def test_online_estimators_shapes_and_tracking() -> None:
    u = N.design_bench()
    x = N.simulate_nl(u, N.THETA_NL_TRUE)["x"]
    y = N.observe(x, N.DELAY_TRUE, random.Random(1000))
    for fn in (N.ekf_identify, N.ukf_identify):
        hist = fn(u, y)
        assert hist.shape == (len(u) + 1, N.NF)
        # 지연 2틱 상태 x_{t-2}(s[4]) 가 실제 궤적을 수 mm 안에서 따라간다
        err = [hist[t][4] - x[t - 2] for t in range(10, 301)]
        rmse_mm = 1000.0 * math.sqrt(sum(e * e for e in err) / len(err))
        assert rmse_mm <= 3.0


def test_online_error_is_monotone_and_bounded(res: dict) -> None:
    on = res["online"]
    for name in ("ekf", "ukf"):
        at = on[name]["rms_rel_err_pct_at"]
        assert at["60"] > at["120"] > at["180"] > at["300"]
        assert at["300"] <= 15.0
        assert on[name]["pos_rmse_mm"] <= 2.0
    assert (
        abs(
            on["ekf"]["rms_rel_err_pct_at"]["300"]
            - on["ukf"]["rms_rel_err_pct_at"]["300"]
        )
        <= 3.0
    )
    # 배치(전체 궤적)가 온라인보다 정확하다
    assert (
        res["sysid"]["nonlinear"]["rms_rel_err_pct"]
        < on["ekf"]["rms_rel_err_pct_at"]["300"]
    )


# ────────────────────────────── D. 보정 DR ──────────────────────────────
def test_deploy_scenario_ranges() -> None:
    sc0 = N.deploy_scenario_nl(N.THETA_NL_TRUE, 0.0, 0.0, 0.0, 0.0)
    assert sc0[2] == pytest.approx(N.MU_C_TRUE * N.FRICTION_RANGE[0])
    assert sc0[3] == pytest.approx(N.MU_S_TRUE * N.FRICTION_RANGE[0])
    assert sc0[5] == pytest.approx(N.GAP_TRUE * N.WEAR_RANGE[0])
    assert sc0[6] == pytest.approx(N.MASS_RANGE[0]) and sc0[7] == 0
    sc1 = N.deploy_scenario_nl(N.THETA_NL_TRUE, 1.0, 1.0, 1.0, 1.0)
    assert sc1[2] == pytest.approx(N.MU_C_TRUE * N.FRICTION_RANGE[1])
    assert sc1[5] == pytest.approx(N.GAP_TRUE * N.WEAR_RANGE[1])
    assert sc1[6] == pytest.approx(N.MASS_RANGE[1]) and sc1[7] == N.DELAY_MAX
    dep = N.deployment_scenarios(20)
    assert len(dep) == 20
    assert all(0 < d["wear"] < 2 for d in dep)


def test_task_outcome_classification() -> None:
    sim = N.deploy_scenario_nl(N.THETA_NL_TRUE, 0.5, 0.4, 0.0, 0.5)
    good = N.run_task_nl([6.0, 3.0, 0.4, 0.14], sim[:6], sim[6], sim[7], seed=5)
    assert good["outcome"] in ("success", "timeout", "undershoot")
    wild = N.run_task_nl([25.0, 0.05, 0.0, 0.0], sim[:6], sim[6], sim[7], seed=5)
    assert wild["outcome"] == "overshoot" and wild["max_x"] > N.TARGET + N.OVERSHOOT
    assert N._task_outcome(0.49, 0.51, None) == "undershoot"
    assert N._task_outcome(0.50, 0.51, None) == "timeout"
    assert N._task_outcome(0.50, 0.52, 100) == "overshoot"
    assert N._task_outcome(0.50, 0.51, 100) == "success"


def test_training_scenarios_are_stratified_and_in_range() -> None:
    scs = N._train_scenarios(
        "dr_sysid_nl",
        {
            "theta_hat": [1.8, 0.9, 0.26, 0.46, 0.06, 0.008],
            "sd": [0.01, 0.03, 0.015, 0.012, 0.005, 0.0003],
        },
        {
            "theta_hat": [1.8, 0.9, 0.26, 0.46, 0.06, 0.008],
            "sd": [0.01, 0.03, 0.015, 0.012, 0.005, 0.0003],
        },
    )
    assert len(scs) == N.DR_SEEDS_TRAIN
    assert all(s["model"] == "nl" for s in scs)
    assert min(s["mass"] for s in scs) < 1.3 and max(s["mass"] for s in scs) > 1.9
    assert len({s["delay"] for s in scs}) >= 4


def test_dr_ordering(res: dict) -> None:
    c = res["dr"]["conditions"]
    nl = c["dr_sysid_nl"]
    assert nl["success_pct"] >= 90.0
    assert c["no_dr"]["success_pct"] <= 10.0
    assert nl["success_pct"] >= c["dr_sysid_lin"]["success_pct"] + 20.0
    assert nl["success_pct"] >= c["dr_sim_15"]["success_pct"] + 20.0
    assert nl["outcomes"]["overshoot"] == 0
    assert nl["outcomes"]["timeout"] <= 20
    assert nl["worst_x"] <= N.TARGET + N.OVERSHOOT
    # 정책은 4개 (kp, kd, ki, 마찰 FF)
    for v in c.values():
        assert len(v["policy"]) == 4


# ────────────────────────────── E. 17편 안전 감시 닫힌 루프 ──────────────────────────────
def test_fault_episode_is_deterministic() -> None:
    sc = N.deployment_scenarios(1)[0]
    mon = N.MonitorConfig("guard17", g_est=1.81, gap_est=0.00808)
    pol = [6.8, 3.9, 0.41, 0.14]
    a = N.simulate_fault_episode(4000, pol, sc, mon)
    b = N.simulate_fault_episode(4000, pol, sc, mon)
    assert a == b
    assert a["glitch_ticks"] + a["stall_ticks"] > 0


def test_guard_reduces_invariant_violations(res: dict) -> None:
    c = res["closed_loop"]["conditions"]
    nl_g, nl_r = c["dr_sysid_nl__guard17"], c["dr_sysid_nl__raw"]
    assert nl_r["violation_pct"] >= 5.0
    assert nl_g["violation_pct"] <= 2.0
    assert nl_r["violation_pct"] - nl_g["violation_pct"] >= 5.0
    assert nl_r["worst_x"] >= 0.55 and nl_g["worst_x"] <= 0.535
    # 감시의 대가: 성공률 손실은 10 %p 이내
    assert nl_r["success_pct"] - nl_g["success_pct"] <= 10.0


def test_guard_enforces_speed_cap_and_watchdog_fires(res: dict) -> None:
    c = res["closed_loop"]["conditions"]
    assert all(v["over_speed_ticks"] == 0 for v in c.values())
    assert max(v["max_speed_worst"] for v in c.values()) <= 1.25
    g = c["dr_sysid_nl__guard17"]
    assert g["watchdog_triggers_total"] >= 50 and g["fallback_ticks_total"] > 0
    assert g["guard_brake_ticks_total"] > 0
    assert g["glitch_ticks_total"] > 0 and g["stall_ticks_total"] > 0
    assert g["episodes_with_glitch"] > 0 and g["episodes_with_stall"] > 0


def test_guard_rescues_uncalibrated_controller(res: dict) -> None:
    c = res["closed_loop"]["conditions"]
    assert c["no_dr__raw"]["violation_pct"] >= 90.0
    assert c["no_dr__guard17"]["success_pct"] - c["no_dr__raw"]["success_pct"] >= 50.0
    assert (
        c["no_dr__raw"]["violation_pct"] - c["no_dr__guard17"]["violation_pct"] >= 50.0
    )
    assert c["dr_sysid_lin__guard17"]["success_pct"] >= 60.0


# ────────────────────────────── F. 게이트 ──────────────────────────────
def test_gate_is_all_green(res: dict) -> None:
    g = g19.evaluate(res)
    assert g["green"], [
        c for grp in g["gates"].values() for c in grp["checks"] if not c["ok"]
    ]
    assert g["total"] == 36 and g["passed"] == 36


def test_gate_turns_red_when_numbers_break(res: dict) -> None:
    broken = copy.deepcopy(res)
    broken["dr"]["conditions"]["dr_sysid_nl"]["success_pct"] = 40.0
    broken["closed_loop"]["conditions"]["dr_sysid_nl__guard17"]["violation_pct"] = 9.0
    broken["sysid"]["nonlinear"]["delay_median"] = 4
    g = g19.evaluate(broken)
    assert not g["gates"]["dr"]["green"]
    assert not g["gates"]["closed_loop"]["green"]
    assert not g["gates"]["sysid"]["green"]
