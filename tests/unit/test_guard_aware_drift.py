"""20편 — 감시 포함 DR · 파라미터 드리프트 · 온라인 감지 · 자동 재보정.

지키는 것:
  · 다중 주기 시뮬레이터가 1주기·무드리프트에서 19편 simulate_fault_episode 와 같은 결과를 낸다
  · 커미셔닝 사후분포가 19편 run.json 의 posterior_nonlinear(시드 0)와 같다
  · 19편 legacy CEM 정책이 같은 시드에서 재현된다
  · 학습 시나리오 LHS 가 결정론적이고 delay_offset 만큼 지연이 이동한다
  · 드리프트 헬퍼(유격 배수·마찰 배수·추가 지연)가 플랜트 파라미터에 정확히 곱해진다
  · 패리티 잔차 EWMA·CUSUM 이 작은 잔차에는 안 울리고 큰 잔차에는 문턱을 넘는다
  · 잔차 재생의 지연 오프셋 탐색이 지연 +1틱 드리프트를 1틱으로 고른다
  · SysID 리트리거(3회 평균)가 드리프트된 gap·μc·μs 를 5~8 % 안으로 되찾고 지연 2틱을 유지한다
  · gate20 의 감지·드리프트 판정이 숫자를 망가뜨리면 RED 로 뒤집힌다
"""

from __future__ import annotations

import copy
import math
import sys

import pytest

try:
    from experiments.physical_ai import gate20 as g20
    from experiments.physical_ai import guard_aware_drift as G
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import gate20 as g20  # type: ignore
    from experiments.physical_ai import guard_aware_drift as G  # type: ignore

from experiments.physical_ai import nonlinear_closed_loop as N

THETA0 = [1.809805, 0.947106, 0.246969, 0.455637, 0.06649, 0.008081]
SD0 = [0.010878, 0.032611, 0.014838, 0.012318, 0.005235, 0.000315]
POL_GUARD = [4.43, 2.5408, 0.7407, 0.0529]


@pytest.fixture(scope="module")
def mon0():
    return G.make_monitor(THETA0)


# ────────────────────────────── A. 시뮬레이터·커미셔닝 ──────────────────────────────
def test_single_cycle_matches_day19_simulate_fault_episode(mon0) -> None:
    dep = N.deployment_scenarios(5)
    for i, sc in enumerate(dep):
        ref = N.simulate_fault_episode(4000 + i, POL_GUARD, sc, mon0)
        m = G.simulate_episode(
            4000 + i,
            POL_GUARD,
            sc["theta"],
            sc["mass"],
            sc["delay"],
            mon0,
            drift=None,
            cycles=1,
            faults=True,
            t_del_ticks=5.0,
        )
        c = m["cycles"][0]
        assert c["outcome"] == ref["outcome"]
        assert c["max_x"] == pytest.approx(
            ref["max_x"], abs=1e-4
        )  # 19편은 4자리로 반올림해 돌려준다
        assert m["glitch_ticks"] == ref["glitch_ticks"]
        assert m["stall_ticks"] == ref["stall_ticks"]
        assert m["watchdog_triggers"] == ref["watchdog_triggers"]
        assert m["guard_brake_ticks"] == ref["guard_brake_ticks"]


def test_commissioning_posterior_reproduces_day19_seed0() -> None:
    comm = G.commissioning_posterior()
    assert comm["theta_hat"] == pytest.approx(THETA0, abs=1e-6)
    assert comm["sd"] == pytest.approx(SD0, abs=1e-6)
    assert comm["delay"] == 2
    assert comm["rms_mm"] == pytest.approx(3.141, abs=1e-3)


def test_drifted_theta_and_scenario_helpers() -> None:
    th = G.drifted_theta(1.6, 1.5)
    g, b, muc, mus, vs, gap = th
    assert gap == pytest.approx(N.THETA_NL_TRUE[5] * 1.6)
    assert muc == pytest.approx(N.THETA_NL_TRUE[2] * 1.5)
    assert mus == pytest.approx(N.THETA_NL_TRUE[3] * 1.5)
    assert (g, b, vs) == (N.THETA_NL_TRUE[0], N.THETA_NL_TRUE[1], N.THETA_NL_TRUE[4])
    sc = N.deployment_scenarios(3)[1]
    d = G.drift_scenario(sc, 1.6, 1.5, 1)
    assert d["delay"] == sc["delay"] + 1
    assert d["mass"] == sc["mass"]
    assert d["theta"][5] == pytest.approx(sc["theta"][5] * 1.6)


# ────────────────────────────── B. 학습 시나리오·19편 재현 ──────────────────────────────
def test_train_scenarios_deterministic_and_delay_shifted() -> None:
    a = G.train_scenarios(THETA0, SD0, n=32, seed=11, delay_offset=0)
    b = G.train_scenarios(THETA0, SD0, n=32, seed=11, delay_offset=0)
    c = G.train_scenarios(THETA0, SD0, n=32, seed=11, delay_offset=1)
    assert a == b and len(a) == 32
    assert [s["delay"] for s in c] == [s["delay"] + 1 for s in a]
    assert sorted({s["delay"] for s in a}) == [0, 1, 2, 3, 4]
    for s in a:
        assert 1.0 <= s["mass"] <= 2.2


def test_legacy_cem_policy_reproduces_day19() -> None:
    from experiments.physical_ai import nonlinear_closed_loop as NN

    train16 = NN._train_scenarios("dr_sysid_nl", {}, {"theta_hat": THETA0, "sd": SD0})
    pol = NN.cem_policy(train16, seed=7)
    assert pol == pytest.approx([6.8162, 3.9163, 0.4136, 0.1394], abs=1e-4)


# ────────────────────────────── C. 잔차 EWMA·CUSUM ──────────────────────────────
def test_ewma_cusum_do_not_cross_on_small_residual() -> None:
    series = [(t, 0.8) for t in range(40)]
    ec = G.ewma_cusum(series)
    assert max(e for _, e, _ in ec) < G.EWMA_THRESHOLD
    assert max(s for _, _, s in ec) < G.CUSUM_THRESHOLD


def test_ewma_cusum_cross_on_large_residual_after_onset() -> None:
    series = [(t, 0.8) for t in range(20)] + [(t, 3.0) for t in range(20, 40)]
    ec = G.ewma_cusum(series)
    first_e = next(t for t, e, _ in ec if e >= G.EWMA_THRESHOLD)
    first_s = next(t for t, _, s in ec if s >= G.CUSUM_THRESHOLD)
    assert 0 <= first_e - 20 <= 10
    assert 0 <= first_s - 20 <= 15


def test_residual_series_length_on_no_fault_episode(mon0) -> None:
    m = G.simulate_episode(
        9000,
        POL_GUARD,
        N.THETA_NL_TRUE,
        1.0,
        0,
        mon0,
        drift=None,
        cycles=2,
        onset_cycle=99,
        faults=False,
        t_del_ticks=5.0,
    )
    ser = G.residual_series(m["traces"], THETA0, 2, delay=0)
    # 주기마다 150틱, 신선한 측정은 틱 2..149 → 148개 × 2
    assert len(ser) == 2 * (N.T_TICKS - N.DELAY_TRUE)
    assert all(z >= 0.0 for _, z in ser)


# ────────────────────────────── D. 지연 오프셋·SysID 리트리거 ──────────────────────────────
def test_delay_offset_search_picks_extra_tick(mon0) -> None:
    m = G.simulate_episode(
        9000,
        POL_GUARD,
        G.N.THETA_NL_TRUE,
        1.0,
        0,
        mon0,
        drift={"wear": 1.0, "friction": 1.0, "extra_delay": 1},
        cycles=4,
        onset_cycle=1,
        faults=True,
        t_del_ticks=5.0,
    )
    e_hat, rms = G.estimate_delay_offset(m["traces"], [1, 2, 3], THETA0, delay=0)
    assert e_hat == 1
    assert rms["1"] < rms["0"] and rms["1"] < rms["2"]
    m0 = G.simulate_episode(
        9000,
        POL_GUARD,
        G.N.THETA_NL_TRUE,
        1.0,
        0,
        mon0,
        drift={"wear": 1.6, "friction": 1.0, "extra_delay": 0},
        cycles=4,
        onset_cycle=1,
        faults=True,
        t_del_ticks=5.0,
    )
    e0, rms0 = G.estimate_delay_offset(
        m0["traces"],
        [1, 2, 3],
        G.sysid_retrigger(G.drifted_theta(1.6, 1.0), THETA0)["theta_hat"],
        delay=0,
    )
    assert e0 == 0 and rms0["0"] < rms0["1"]


def test_sysid_retrigger_recovers_drifted_parameters() -> None:
    out = G.sysid_retrigger(G.drifted_theta(1.6, 1.5), THETA0)
    th = out["theta_hat"]
    assert out["sensor_delay_pick"] == 2
    assert abs(th[5] - 0.0128) / 0.0128 <= 0.05  # gap
    assert abs(th[2] - 0.39) / 0.39 <= 0.05  # μc
    assert abs(th[3] - 0.69) / 0.69 <= 0.08  # μs
    assert out["fit_rms_mm"] < 3.5


# ────────────────────────────── E. 게이트 판정 ──────────────────────────────
def _run_json() -> dict:
    import json
    from pathlib import Path

    for cand in (
        Path(__file__).resolve().parents[2] / "reports/physical-ai-day20/run.json",
    ):
        if cand.exists():
            return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — guard_aware_drift.py --json 으로 먼저 돌린다")


def test_gate_is_green_on_recorded_run() -> None:
    res = _run_json()
    report = g20.evaluate(res)
    assert report["green"], [
        (g, [c["label"] for c in v["checks"] if not c["ok"]])
        for g, v in report["gates"].items()
        if not v["green"]
    ]
    assert report["total"] == 40


def test_gate_turns_red_if_detection_false_alarms() -> None:
    res = copy.deepcopy(_run_json())
    res["detection"]["conditions"]["nominal"]["ewma_false_alarms"] = 1
    assert not g20.detection_gate(res)["green"]
    res2 = copy.deepcopy(_run_json())
    res2["detection"]["conditions"]["wear1.6"]["ewma_detect_pct"] = 90.0
    assert not g20.detection_gate(res2)["green"]


def test_gate_turns_red_if_recalibration_fails() -> None:
    res = copy.deepcopy(_run_json())
    res["recalibration"]["fric1.5"]["after"]["success_pct"] = 50.0
    assert not g20.recalibration_gate(res)["green"]
    res2 = copy.deepcopy(_run_json())
    res2["guard_aware_dr"]["conditions"]["legacy__guard17"]["success_pct"] = 60.0
    assert not g20.guard_dr_gate(res2)["green"]
