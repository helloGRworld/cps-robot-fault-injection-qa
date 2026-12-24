"""21편 — 제약 조건부 재보정 · 지연 드리프트 보상 단위 테스트.

지키는 것:
  · simulate_episode21(lead=0, qguard=False) 이 20편 G.simulate_episode 와 같은 결과를 낸다
  · 커미셔닝 사후분포가 19편 시드 0 과 같다
  · 지연 +2틱 드리프트도 잔차 재생 지연 오프셋 탐색이 e=2 로 고른다
  · SysID 리트리거(3회 평균)가 복합 드리프트의 gap·μc·μs 를 5~8 % 안으로 되찾는다
  · 예측 지평 보상(lead_ticks)과 대기명령 가드(qguard)가 시뮬레이터에서 실제로 작동한다
  · 제약 CEM 이 결정론적이고, 위반율·건수·에피소드 수가 서로 맞는다
  · gate21 이 기록된 실행에서 GREEN 이고, 숫자를 망가뜨리면 RED 로 뒤집힌다
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import gate21 as g21
    from experiments.physical_ai import constrained_recal as C
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import gate21 as g21  # type: ignore
    from experiments.physical_ai import constrained_recal as C  # type: ignore

G, N = C.G, C.N

THETA0 = [1.809805, 0.947106, 0.246969, 0.455637, 0.06649, 0.008081]
SD0 = [0.010878, 0.032611, 0.014838, 0.012318, 0.005235, 0.000315]
POL_GUARD = [4.43, 2.5408, 0.7407, 0.0529]


@pytest.fixture(scope="module")
def mon0():
    return G.make_monitor(THETA0)


def _run_json() -> dict:
    for cand in (
        Path(__file__).resolve().parents[2] / "reports/physical-ai-day21/run.json",
    ):
        if cand.exists():
            return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — constrained_recal.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 시뮬레이터 동등성 ──────────────────────────────
def test_single_cycle_matches_day20_simulate_episode(mon0) -> None:
    dep = N.deployment_scenarios(6)
    for i, sc in enumerate(dep):
        ref = G.simulate_episode(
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
        m = C.simulate_episode21(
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
        r = ref["cycles"][0]
        assert c["outcome"] == r["outcome"]
        assert c["max_x"] == pytest.approx(r["max_x"], abs=1e-9)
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


def test_predictor_lead_and_qguard_are_active(mon0) -> None:
    # 지연 +2틱 드리프트 한 판에서 lead_ticks=2 는 예측 지평을 바꾸고, qguard 는 제동 개입을 바꾼다
    dep = N.deployment_scenarios(20)
    dd = G.drifted_deployment(dep, C.CONDITIONS["delay+2"])
    base = C.evaluate(POL_GUARD, dd, mon0, 7.0, 0.0, False)
    lead = C.evaluate(POL_GUARD, dd, mon0, 7.0, 2.0, False)
    qg = C.evaluate(POL_GUARD, dd, mon0, 7.0, 2.0, True)
    assert (
        base["worst_x"] != pytest.approx(lead["worst_x"], abs=1e-9)
        or base["success_pct"] != lead["success_pct"]
    )
    assert qg["guard_brake_ticks_total"] > 0
    assert qg["guard_brake_ticks_total"] != lead["guard_brake_ticks_total"] or qg[
        "worst_x"
    ] != pytest.approx(lead["worst_x"], abs=1e-9)


# ────────────────────────────── B. 지연 오프셋 · SysID ──────────────────────────────
def test_delay_offset_search_picks_two_ticks_for_delay_plus2(mon0) -> None:
    th_new = G.sysid_retrigger(G.drifted_theta(1.0, 1.0), THETA0)["theta_hat"]
    dr = C.CONDITIONS["delay+2"]
    e_hat, rms = G.estimate_delay_offset(
        G.simulate_episode(
            G.DET_SEEDS[0],
            POL_GUARD,
            N.THETA_NL_TRUE,
            1.0,
            0,
            mon0,
            drift=dr,
            cycles=4,
            onset_cycle=1,
            faults=True,
            t_del_ticks=5.0,
        )["traces"],
        [1, 2, 3],
        th_new,
        delay=0,
    )
    assert e_hat == 2
    assert rms["2"] < rms["1"] and rms["2"] < rms["0"]


def test_sysid_retrigger_recovers_combined_drift() -> None:
    out = G.sysid_retrigger(G.drifted_theta(1.6, 1.5), THETA0)
    th = out["theta_hat"]
    assert out["sensor_delay_pick"] == 2
    assert abs(th[5] - 0.0128) / 0.0128 <= 0.05  # gap 0.008×1.6
    assert abs(th[2] - 0.39) / 0.39 <= 0.05  # μc 0.26×1.5
    assert abs(th[3] - 0.69) / 0.69 <= 0.08  # μs 0.46×1.5
    assert out["fit_rms_mm"] < 3.5


# ────────────────────────────── C. 제약 CEM ──────────────────────────────
def test_constrained_cem_is_deterministic_and_fields_consistent(mon0) -> None:
    th = THETA0
    scs = G.train_scenarios(th, SD0, 8, 11, delay_offset=0)
    a = C.cem_constrained(
        scs, mon0, 5.0, POL_GUARD, (0.7, 0.4, 0.2, 0.05), seed=7, gens=1, pop=2, elite=1
    )
    b = C.cem_constrained(
        scs, mon0, 5.0, POL_GUARD, (0.7, 0.4, 0.2, 0.05), seed=7, gens=1, pop=2, elite=1
    )
    assert a["policy"] == b["policy"] and a["train_perf"] == b["train_perf"]
    assert a["train_episodes"] == 8 * len(C.TRAIN_STREAMS)
    assert a["train_violations"] == int(
        round(a["train_viol_rate"] * a["train_episodes"])
    )
    assert a["train_viol_pct"] == pytest.approx(100.0 * a["train_viol_rate"], abs=0.011)
    assert len(a["lam_history"]) == 1 and len(a["elite_v_history"]) == 1


# ────────────────────────────── D. 게이트 판정 ──────────────────────────────
def test_gate_is_green_on_recorded_run() -> None:
    res = _run_json()
    report = g21.evaluate(res)
    assert report["green"], [
        (g, [c["label"] for c in v["checks"] if not c["ok"]])
        for g, v in report["gates"].items()
        if not v["green"]
    ]
    assert report["total"] == 43


def test_gate_turns_red_if_constraint_fails() -> None:
    res = copy.deepcopy(_run_json())
    res["constrained_recal"]["conditions"]["fric1.5"]["cem"]["train_viol_pct"] = 3.1
    assert not g21.constrained_gate(res)["green"]
    res2 = copy.deepcopy(_run_json())
    res2["constrained_recal"]["conditions"]["wear1.6"]["after"]["violation_pct"] = 2.0
    assert not g21.constrained_gate(res2)["green"]


def test_gate_turns_red_if_delay_compensation_fails() -> None:
    res = copy.deepcopy(_run_json())
    res["delay_compensation"]["delay+1"]["after"]["success_pct"] = 60.0
    assert not g21.delay_comp_gate(res)["green"]
    res2 = copy.deepcopy(_run_json())
    res2["delay_search"]["delay+2"]["picks"] = {"0": 10, "1": 0, "2": 0}
    assert not g21.delay_sysid_gate(res2)["green"]


def test_gate_turns_red_if_baseline_repro_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["baseline20"]["repro"]["legacy__guard17"]["success_pct"] = 60.0
    assert not g21.baseline_gate(res)["green"]
    res2 = copy.deepcopy(_run_json())
    res2["constrained_recal"]["ablation_8stream_comb"]["after"]["violation_pct"] = 2.0
    assert not g21.constrained_gate(res2)["green"]
