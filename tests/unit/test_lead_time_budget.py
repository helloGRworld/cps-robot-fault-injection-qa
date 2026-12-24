"""26편 — 리드 타임 예산 · 기준선 수명 · 오래된 기준선 폐기 규칙 단위 테스트.

지키는 것:
  · 비중심 χ²₆ 생존함수(Poisson 혼합)가 λ=0 에서 χ²₆ 과 같고 λ 에 단조 증가, 직접 합과 일치
  · λ₀/λ₁/λ₁₀ 이 해 — nc_chi2_sf(THR, 6, λ₀)=0.001 · λ₁=0.01 · λ₁₀=0.10, 1 % 수명 상수 1.2416
  · 창 W=200 의 F 보정 임계값 24.1625 · 만료 예산 A_min = W/2+V+L = 500 · δ_crit 0.0031
  · win_stats 가 np.cov(ddof=1) 과 일치 · mahal 이 직접 이차형식과 일치
  · run_closed_loop — EVICT 는 블라인드 틱이 있고 PROACTIVE 는 0 · NEVER 는 승격 0
  · 결정론 — 같은 입력이면 같은 결과
  · gate26 이 기록된 실행에서 35/35 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import lead_time_budget as W
    from experiments.physical_ai import gate26 as g26
    from experiments.physical_ai import calib_budget_attribution as D25
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import lead_time_budget as W  # type: ignore
    from experiments.physical_ai import gate26 as g26  # type: ignore
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day26/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — lead_time_budget.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 분포 · 상수 ──────────────────────────────
def test_nc_chi2_sf_matches_chi2_at_zero_and_is_monotone() -> None:
    x = W.THR
    assert W.nc_chi2_sf(x, 6, 0.0) == pytest.approx(D25.chi2_even_sf(x, 6), rel=1e-12)
    vals = [W.nc_chi2_sf(x, 6, lam) for lam in (0.0, 1.0, 3.0, 6.0, 10.0, 20.0)]
    assert all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))
    assert vals[0] < 0.001 < vals[1]
    # 직접 Poisson 혼합과 대조
    lam = 5.0
    direct = sum(
        math.exp(-lam / 2)
        * (lam / 2) ** k
        / math.factorial(k)
        * D25.chi2_even_sf(x, 6 + 2 * k)
        for k in range(60)
    )
    assert W.nc_chi2_sf(x, 6, lam) == pytest.approx(direct, rel=1e-10)


def test_lambda_levels_solve_target_fpr() -> None:
    assert W.LAM0 == pytest.approx(0.4856, abs=1e-3)
    assert W.LAM1 == pytest.approx(3.1518, abs=1e-3)
    assert W.LAM10 == pytest.approx(8.9015, abs=1e-3)
    assert W.nc_chi2_sf(W.THR, 6, W.LAM0) == pytest.approx(0.001, rel=1e-3)
    assert W.nc_chi2_sf(W.THR, 6, W.LAM1) == pytest.approx(0.01, rel=1e-3)
    assert W.nc_chi2_sf(W.THR, 6, W.LAM10) == pytest.approx(0.10, rel=1e-3)


def test_constants_threshold_lifetime_constant_and_budget() -> None:
    assert W.W0 == 200 and W.V0 == 100 and W.L0 == 300
    assert W.THR == pytest.approx(24.1625, abs=1e-3)
    # a*(δ) = W/2 + A_STAR_CONST/δ
    assert W.A_STAR_CONST == pytest.approx(1.2416, abs=1e-3)
    assert W.W0 / 2 + W.A_STAR_CONST / 0.002 == pytest.approx(720.8, abs=0.2)
    assert W.W0 / 2 + W.A_STAR_CONST / 0.004 == pytest.approx(410.4, abs=0.2)
    # 리드 타임 예산: A_min = W/2 + V + L = 1.5W + 2V
    assert W.AGE_AT_PROMOTION == 200.0
    assert W.A_MIN == 500 == int(1.5 * W.W0 + 2 * W.V0)
    assert W.DELTA_CRIT == pytest.approx(
        W.A_STAR_CONST / (W.A_MIN - W.W0 / 2), rel=1e-12
    )
    assert W.DELTA_CRIT == pytest.approx(0.0031, abs=2e-4)
    assert W.RINV00 == pytest.approx(1.3836, abs=1e-3)
    assert W.C_HOTELLING == 1.25


def test_win_stats_and_mahal_match_direct_computation() -> None:
    rng = np.random.default_rng(3)
    r = rng.standard_normal((5, 120, 6)) @ np.linalg.cholesky(D25.R_CORR).T
    cs1, cs2 = D25.rolling_sums(r)
    m, inv = W.win_stats(cs1, cs2, 100, 40)
    win = r[:, 60:100, :]
    m_dir = win.mean(axis=1)
    S_dir = np.stack([np.cov(win[i].T, ddof=1) for i in range(5)])
    assert np.allclose(m, m_dir)
    assert np.allclose(inv, np.linalg.inv(S_dir), atol=1e-9)
    x = r[:, 100, :] - m
    d2 = W.mahal(x, inv)
    manual = np.array([x[i] @ inv[i] @ x[i] for i in range(5)])
    assert np.allclose(d2, manual)
    # 에피소드 부분선택 — idx 로 일부만 뽑아도 같은 값
    idx = np.array([1, 3])
    m2, inv2 = W.win_stats(cs1, cs2, 100, 40, idx)
    assert np.allclose(m2, m_dir[idx]) and np.allclose(inv2, np.linalg.inv(S_dir[idx]))


# ────────────────────────────── B. 폐루프 규칙 ──────────────────────────────
def _tiny_stream(seed: int = 5, n: int = 12, T: int = 1400) -> np.ndarray:
    return D25.gen_ar1(np.random.default_rng(seed), n, T, W.PHI)


def test_closed_loop_evict_is_blind_and_proactive_is_not() -> None:
    z = _tiny_stream()
    step = np.full(z.shape[0], -1, dtype=int)
    evict = W.run_closed_loop(z, step, "FIXED_EVICT")
    hold = W.run_closed_loop(z, step, "FIXED_HOLD")
    pro = W.run_closed_loop(z, step, "FIXED_PROACTIVE")
    never = W.run_closed_loop(z, step, "NEVER")
    # EVICT: 만료 뒤 리드 타임 L=300 이 블라인드 → 켜진 기간 비율이 100 % 미만
    assert evict["blind_pct"] > 15.0 and evict["active_pct"] < 90.0
    assert evict["promotions_per_episode"] >= 1.0
    # HOLD·PROACTIVE 는 블라인드 0 (옛 기준선을 계속 씀)
    assert hold["blind_pct"] == 0.0 and pro["blind_pct"] == 0.0
    assert (
        hold["promotions_per_episode"] >= 1.0 and pro["promotions_per_episode"] >= 1.0
    )
    # NEVER: 승격 없음 · 기준선 나이 평균이 가장 큼
    assert (
        never["promotions_per_episode"] == 0.0 and never["mean_age"] > hold["mean_age"]
    )
    # PROACTIVE 는 HOLD 보다 승격이 잦고 기준선 나이가 짧다 (만료 전에 미리 바꿔 끼운다)
    assert pro["promotions_per_episode"] > hold["promotions_per_episode"]
    assert pro["mean_age"] <= hold["mean_age"]
    assert pro["duty_pct"] > 0.0 and hold["duty_pct"] > 0.0
    # 결정론
    again = W.run_closed_loop(z, step, "FIXED_EVICT")
    assert again == evict


def test_closed_loop_adaptive_expiry_is_never_shorter_than_floor() -> None:
    z = _tiny_stream(seed=6)
    step = np.full(z.shape[0], -1, dtype=int)
    ad = W.run_closed_loop(z, step, "ADAPT_PROACTIVE")
    fx = W.run_closed_loop(z, step, "FIXED_PROACTIVE")
    # 정상 스트림에서는 적응 만료(하한 500 이상)가 고정 500 보다 승격이 적거나 같다
    assert ad["promotions_per_episode"] <= fx["promotions_per_episode"]
    assert ad["blind_pct"] == 0.0


def test_closed_loop_detects_step_only_when_baseline_active() -> None:
    z = D25.gen_ar1(np.random.default_rng(9), 4, 1300, W.PHI)
    step_t = np.array([400, 400, 400, 400])
    z[:, 400:, 0] += 5.0
    pro = W.run_closed_loop(z, step_t, "FIXED_PROACTIVE")
    assert pro["detect_200_pct"] == 100.0 and pro["median_delay"] is not None
    assert pro["median_delay"] <= 5.0


# ────────────────────────────── C. 기록된 실행 · 게이트 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["W"] == 200 and c["V"] == 100 and c["L"] == 300
    assert c["a_min"] == 500 and c["a_max"] == 1500 and c["a_fixed"] == 500
    assert set(res["lead_time"]) == {"null", "drift", "step"}
    assert set(res["lead_time"]["null"]) == {"HOLD", "EVICT", "SHRINK"}
    assert set(res["lifetime"]["mean_drift"]) == {
        "0.001",
        "0.002",
        "0.003",
        "0.004",
        "0.006",
        "0.008",
        "0.01",
    }
    assert set(res["lifetime"]["var_drift"]) == {"0.0001", "0.0002", "0.0004"}
    assert len(res["lifetime"]["mean_drift"]["0.004"]["ages_fine"]) == 55
    assert (
        res["samples"]["lead_time"] == 1800000
        and res["samples"]["eviction_ticks"] == 19320000
    )
    assert len(res["eviction"]["rows"]) == 7 * 6
    assert set(res["holdout"]) == {"null", "step_holdout", "step_window", "drift"}
    assert res["holdout"]["null"]["100"]["refuse_h1_pct"] == pytest.approx(
        1.25, abs=1e-6
    )


def test_lifetime_a_star_agrees_between_theory_and_simulation() -> None:
    res = _run_json()
    md = res["lifetime"]["mean_drift"]
    for k in ("0.002", "0.003", "0.004", "0.006", "0.008", "0.01"):
        th, sim = md[k]["a_star_theory"], md[k]["a_1pct_sim"]
        assert sim is not None
        assert abs(th - sim) / sim <= 0.08, (k, th, sim)
    assert md["0.002"]["a_star_theory"] >= 500.0 > md["0.004"]["a_star_theory"]


def test_lead_time_anatomy_recorded() -> None:
    res = _run_json()
    lt = res["lead_time"]
    assert lt["drift"]["HOLD"]["lead_alarm_pct"] == pytest.approx(4.0489, abs=1e-3)
    assert lt["drift"]["SHRINK"]["lead_alarm_pct"] == pytest.approx(0.7167, abs=1e-3)
    assert lt["drift"]["EVICT"]["lead_alarm_pct"] == 0.0
    assert lt["step"]["HOLD"]["lead_step_detect_pct"] == 100.0
    assert lt["step"]["SHRINK"]["lead_step_detect_pct"] == pytest.approx(68.5, abs=0.1)
    assert lt["step"]["EVICT"]["lead_step_detect_pct"] == 0.0
    assert lt["step"]["HOLD"]["promoted_alarm_pct"] == pytest.approx(0.0772, abs=1e-3)


def test_holdout_refusal_recorded() -> None:
    res = _run_json()
    ho = res["holdout"]
    assert ho["null"]["100"]["refuse_h1_pct"] == pytest.approx(1.25, abs=1e-6)
    assert ho["null"]["100"]["refuse_h0_pct"] == pytest.approx(12.25, abs=1e-6)
    assert ho["step_holdout"]["100"]["refuse_h1_pct"] == pytest.approx(88.75, abs=1e-6)
    assert (
        ho["step_window"]["100"]["refuse_h1_pct"]
        <= ho["null"]["100"]["refuse_h1_pct"] + 0.01
    )
    dr = ho["drift"]
    assert dr["0.01"]["100"]["refuse_h1_pct"] == pytest.approx(14.25, abs=1e-6)
    assert dr["0.002"]["100"]["refuse_h1_pct"] < dr["0.01"]["100"]["refuse_h1_pct"]


def test_gate26_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g26.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 35


def test_gate26_turns_red_when_lead_time_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["lead_time"]["drift"]["HOLD"]["lead_alarm_pct"] = 0.2
    rep = g26.evaluate(res)
    assert not rep["sections"]["lead_time"]["green"] and not rep["green"]


def test_gate26_turns_red_when_lifetime_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["lifetime"]["mean_drift"]["0.004"]["a_1pct_sim"] = 900.0
    rep = g26.evaluate(res)
    assert not rep["sections"]["lifetime"]["green"] and not rep["green"]


def test_gate26_turns_red_when_eviction_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["eviction"]["rows"]:
        if row["scenario"] == "step" and row["policy"] == "FIXED_EVICT":
            row["detect_200_pct"] = 100.0
    rep = g26.evaluate(res)
    assert not rep["sections"]["eviction"]["green"] and not rep["green"]


def test_gate26_turns_red_when_promotion_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["holdout"]["step_holdout"]["100"]["refuse_h1_pct"] = 20.0
    rep = g26.evaluate(res)
    assert not rep["sections"]["promotion"]["green"] and not rep["green"]
