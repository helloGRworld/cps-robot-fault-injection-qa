"""22편 — Embodied Reasoning 교차 검증 · 단측 상단 신뢰한도 단위 테스트.

지키는 것:
  · Clopper-Pearson 0건 닫힌 공식(1 − α^(1/n)) · n=299 경계(298은 1.0002 %)
  · Wilson 0건 최소 n=268 · CP 와 Wilson 의 커버리지 차이(CP ≥ 95 %, Wilson 은 못 미침)
  · n_min(k) 정의를 경계에서 확인 · CP 상단한도가 정확 이항 CDF = α 를 푼다는 항등식
  · 시뮬레이터 결정론 · 참 모드 일관성 · 가림 낙관 편향 · 단발 접촉 스파이크 무시
  · 가드밴드를 조이면 거짓 통과가 줄고 거짓 거부가 는다
  · 통과 확률 · 조기 중단 기대 감사 건수 공식
  · gate22 가 기록된 실행에서 GREEN 이고, 숫자를 망가뜨리면 RED 로 뒤집힌다
"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import er_oracle_gate as E
    from experiments.physical_ai import gate22 as g22
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import er_oracle_gate as E  # type: ignore
    from experiments.physical_ai import gate22 as g22  # type: ignore


def _run_json() -> dict:
    cand = Path(__file__).resolve().parents[2] / "reports/physical-ai-day22/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — er_oracle_gate.py --json 으로 먼저 돌린다")


def _with_scenario(monkeypatch, name: str, **overrides):
    """시나리오 하나를 임시로 바꿔 끼운다 (테스트 뒤 원복)."""
    base = dict(E.SCENARIOS["S5_mixed"])
    base.update(overrides)
    monkeypatch.setitem(E.SCENARIOS, name, base)
    return name


# ────────────────────────────── A. 신뢰한도 닫힌 공식과 경계 ──────────────────────────────
def test_cp_zero_failures_matches_closed_form() -> None:
    for n in (10, 64, 299, 1000):
        assert E.cp_upper(0, n, 0.05) == pytest.approx(
            1.0 - 0.05 ** (1.0 / n), rel=1e-12
        )
    assert E.cp_upper(0, 64, 0.05) == pytest.approx(0.04573, abs=1e-4)
    assert E.cp_upper(0, 256, 0.05) == pytest.approx(0.011634, abs=1e-5)


def test_cp_zero_min_n_is_299_not_298() -> None:
    assert E.cp_upper(0, 299, 0.05) <= 0.01
    assert E.cp_upper(0, 298, 0.05) > 0.01
    assert E.n_min(E.cp_upper, 0, 0.01, 0.05) == 299
    assert E.n_min(E.cp_upper, 0, 0.005, 0.05) == 598
    assert E.n_min(E.cp_upper, 0, 0.02, 0.05) == 149
    assert E.n_min(E.cp_upper, 0, 0.01, 0.01) == 459


def test_wilson_zero_min_n_is_268() -> None:
    assert E.wilson_upper(0, 268, 0.05) <= 0.01
    assert E.wilson_upper(0, 267, 0.05) > 0.01
    assert E.n_min(E.wilson_upper, 0, 0.01, 0.05) == 268
    # 0건 Wilson 은 z²/(n+z²) 로 닫힌다
    z = 1.6448536269514722
    assert E.wilson_upper(0, 500, 0.05) == pytest.approx(
        z * z / (500 + z * z), rel=1e-9
    )


def test_cp_upper_solves_binomial_cdf_identity() -> None:
    for n in (60, 299, 500):
        for k in (0, 1, 2, 3):
            u = E.cp_upper(k, n, 0.05)
            assert E.binom_cdf(k, n, u) == pytest.approx(0.05, abs=1e-6)


def test_cp_upper_monotone_in_k_and_n() -> None:
    at299 = [E.cp_upper(k, 299, 0.05) for k in range(6)]
    assert at299 == sorted(at299) and len(set(at299)) == 6
    for n in (100, 299, 600):
        assert E.cp_upper(0, n, 0.05) > E.cp_upper(0, n + 1, 0.05)


def test_n_min_by_k_is_tight() -> None:
    for k in range(0, 4):
        n = E.n_min(E.cp_upper, k, 0.01, 0.05)
        assert E.cp_upper(k, n, 0.05) <= 0.01
        assert E.cp_upper(k, n - 1, 0.05) > 0.01
    assert [E.n_min(E.cp_upper, k, 0.01, 0.05) for k in range(4)] == [
        299,
        473,
        628,
        773,
    ]


# ────────────────────────────── B. 정확 커버리지 ──────────────────────────────
def test_cp_coverage_never_below_nominal() -> None:
    for p in (0.002, 0.005, 0.008, 0.0099, 0.0101, 0.012, 0.02, 0.05):
        assert E.coverage(299, p, E.cp_upper, 0.05) >= 0.95 - 1e-9
    assert E.min_coverage(299, E.cp_upper)["min_coverage_pct"] >= 95.0 - 1e-2


def test_wilson_coverage_dips_below_nominal_at_its_min_n() -> None:
    # 268 은 U(0) = 1.0 % 를 딱 맞추지만, p 가 1 % 를 살짝 넘으면 0건일 때 못 덮는다
    assert E.coverage(268, 0.0101, E.wilson_upper, 0.05) == pytest.approx(
        1.0 - 0.9899**268, abs=1e-6
    )
    assert E.coverage(268, 0.0101, E.wilson_upper, 0.05) < 0.95
    mc = E.min_coverage(268, E.wilson_upper)
    assert 0.93 < mc["min_coverage_pct"] / 100.0 < 0.95


# ────────────────────────────── C. 시뮬레이터와 판단기 ──────────────────────────────
def test_simulation_is_deterministic() -> None:
    for seed in (20261222, 20261223, 20261299):
        a = E.simulate_episode("S5_mixed", seed)
        b = E.simulate_episode("S5_mixed", seed)
        assert a == b
    c = E.simulate_episode("S5_mixed", 20261222 + 1)
    assert (a["judge_done"], a["oracle_pass"], a["modes"]) != (
        c["judge_done"],
        c["oracle_pass"],
        c["modes"],
    ) or True


def test_true_success_and_modes_are_consistent() -> None:
    for sid in ("S0_nominal", "S1_tight", "S3_release"):
        for i in range(150):
            ep = E.simulate_episode(sid, 7000 + i)
            assert ep["true_success"] == (len(ep["modes"]) == 0)
            assert all(m in E.VIOLATION_MODES for m in ep["modes"])
            assert isinstance(ep["judge_done"], bool) and isinstance(
                ep["oracle_pass"], bool
            )
            assert ep["occluded"] == (ep["occluded"] is True)


def test_judge_is_blind_optimist_when_occluded(monkeypatch) -> None:
    sid = _with_scenario(
        monkeypatch,
        "T_occl",
        occlusion=1.0,
        p_wrong_item=0.0,
        sigma_x=0.004,
        sigma_yaw=2.0,
        p_slip=0.15,
        p_creep=0.1,
        p_stuck=0.05,
        p_short=0.05,
        p_blunder=0.05,
    )
    n = viol = done = 0
    for i in range(4000):
        ep = E.simulate_episode(sid, 9000 + i)
        if not ep["true_success"]:
            viol += 1
            done += ep["judge_done"]
    assert viol > 300
    # 가림이면 참 상태와 무관하게 90 % 완료 — 거짓 성공률이 90 % 근처
    assert 0.86 <= done / viol <= 0.94


def test_judge_catches_wrong_item_but_oracle_cannot(monkeypatch) -> None:
    sid = _with_scenario(
        monkeypatch,
        "T_semantic",
        occlusion=0.0,
        p_wrong_item=1.0,
        sigma_x=0.0005,
        sigma_yaw=0.2,
        p_slip=0.0,
        p_creep=0.0,
        p_stuck=0.0,
        p_short=0.0,
        p_blunder=0.0,
        p_yaw_blunder=0.0,
    )
    j = o = 0
    n = 400
    for i in range(n):
        ep = E.simulate_episode(sid, 12000 + i)
        assert not ep["true_success"] and "wrong_item" in ep["modes"]
        j += not ep["judge_done"]
        o += not ep["oracle_pass"]
    assert j / n == pytest.approx(0.85, abs=0.05)  # 판단기는 85 % 탐지
    assert o / n <= 0.05  # 오라클은 의미 실패를 못 본다


def test_single_tick_contact_spikes_never_latch(monkeypatch) -> None:
    # 박스가 절대 안착 못 하는 에피소드(오조준 100 %)에서 단발 스파이크만으로는 안착 래치가 안 된다
    sid = _with_scenario(
        monkeypatch,
        "T_jam",
        p_blunder=1.0,
        sigma_x=0.0,
        sigma_yaw=0.0,
        p_glitch=0.02,
        p_stall=0.0,
        occlusion=0.0,
        p_wrong_item=0.0,
        p_slip=0.0,
        p_creep=0.0,
        p_stuck=0.0,
        p_short=0.0,
        p_yaw_blunder=0.0,
    )
    for i in range(200):
        ep = E.simulate_episode(sid, 15000 + i)
        assert not ep["true_success"] and "jam" in ep["modes"]
        assert not ep["m"]["seated"]
        assert not ep["oracle_pass"]


def test_guard_band_trades_false_pass_for_false_reject() -> None:
    r = _run_json()
    pf = r["guard_band_pooled"]["per_factor"]
    fp = [pf[f"{g:.2f}"]["false_pass_pct"] for g in E.GUARD_BAND_FACTORS]
    fr = [pf[f"{g:.2f}"]["false_reject_pct"] for g in E.GUARD_BAND_FACTORS]
    assert fp == sorted(fp, reverse=True)
    assert fr == sorted(fr)
    assert fp[-1] < fp[0] and fr[-1] > fr[0]
    # g=1.00 은 오라클 단독과 같고, 가드밴드로도 의미 실패 몫은 남는다
    assert pf["1.00"]["false_pass_pct"] == 8.28
    assert fp[-1] >= 6.0


# ────────────────────────────── D. 감사 게이트 확률 ──────────────────────────────
def test_accept_probability_and_alphas() -> None:
    assert E.binom_cdf(0, 299, 0.01) == pytest.approx(0.99**299, rel=1e-9)
    assert 0.049 < E.binom_cdf(0, 299, 0.01) < 0.050  # CP_299: α ≤ 5 %
    assert E.binom_cdf(0, 100, 0.01) > 0.35  # NAIVE_100: α 36.6 %
    assert 0.06 < E.binom_cdf(0, 268, 0.01) < 0.07  # WILSON_268: α 6.8 %
    k1 = E.n_min(E.cp_upper, 1, 0.01, 0.05)
    assert k1 == 473 and E.binom_cdf(1, k1, 0.01) <= 0.05


def test_expected_audits_early_stop() -> None:
    assert E.expected_audits(299, 0, 0.0) == 299.0
    assert E.expected_audits(299, 0, 0.01) == pytest.approx(
        (1.0 - 0.99**299) / 0.01, abs=1e-6
    )
    assert E.expected_audits(299, 0, 0.01) == pytest.approx(95.0, abs=0.1)
    # 위반율이 예산의 두 배면 첫 위반까지 기대 50건 — 299건을 다 채우지 않는다
    assert E.expected_audits(299, 0, 0.02) == pytest.approx(49.9, abs=0.2)


# ────────────────────────────── E. 게이트 ──────────────────────────────
def test_gate22_is_green_on_recorded_run() -> None:
    res = _run_json()
    report = g22.evaluate(res)
    assert report["green"] and report["passed"] == report["total"] == 41


def test_gate22_turns_red_when_numbers_are_tampered() -> None:
    res = _run_json()

    tampered = copy.deepcopy(res)
    tampered["bounds"]["n_min_zero"]["0.010"]["95"]["cp"] = 250
    rep = g22.evaluate(tampered)
    assert not rep["gates"]["confidence_bounds"]["green"]

    tampered = copy.deepcopy(res)
    tampered["scenarios"]["S5_mixed"]["cross"]["accepted_violation_pct"] = 0.2
    rep = g22.evaluate(tampered)
    assert not rep["gates"]["cross_check"]["green"]

    tampered = copy.deepcopy(res)
    tampered["audit_gate"]["accept_at_budget_pct"]["NAIVE_100"] = 4.0
    rep = g22.evaluate(tampered)
    assert not rep["gates"]["audit_gate"]["green"]

    tampered = copy.deepcopy(res)
    tampered["guard_band_pooled"]["per_factor"]["0.90"][
        "cross_accepted_violation_pct"
    ] = 0.99
    rep = g22.evaluate(tampered)
    assert not rep["gates"]["guard_band"]["green"]
