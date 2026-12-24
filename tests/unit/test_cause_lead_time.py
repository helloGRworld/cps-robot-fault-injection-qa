"""27편 — 알람 원인별 적응 리드 타임 · 보류 재시도 정책 단위 테스트.

지키는 것:
  · v_mean 이 AR(1) 표본 평균의 분산 배수와 일치
  · 상수 — W 200 · V 100 · L 300 · THR 24.1625 · 블록 10×80 = 800 · 진단 주기 25 · 임계값 20/1.30/20 ·
    CLEAR_Q 50 · CLEAR_THR 12.59 · CLEAR_HOLD 2 · H_ALLOW 1
  · diag_batch 의 T_lin·T_step·var 가 블록 평균을 직접 SSE 로 계산한 값과 일치
  · classify 우선순위(분산 > 계단 > 드리프트)와 분산비 스케일 보정
  · run_policy — NEVER 는 승격 0 · CAUSE 는 계단에서 동결 · 결정론
  · 기록된 실행의 진단 정확도·배분·재시도·폐루프 수치
  · gate27 이 기록된 실행에서 35/35 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai import cause_lead_time as C
    from experiments.physical_ai import gate27 as g27
    from experiments.physical_ai import calib_budget_attribution as D25
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import cause_lead_time as C  # type: ignore
    from experiments.physical_ai import gate27 as g27  # type: ignore
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day27/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — cause_lead_time.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 도우미 ──────────────────────────────
def test_v_mean_matches_simulated_ar1_mean_variance() -> None:
    rng = np.random.default_rng(1)
    z = D25.gen_ar1(rng, 4000, 60, C.PHI)
    for n in (5, 10, 50):
        means = z[:, :n, 0].mean(axis=1)
        emp = float(means.var(ddof=1)) * n
        assert emp == pytest.approx(C.v_mean(n), rel=0.08), (n, emp, C.v_mean(n))
    # 큰 n 에서 (1+φ)/(1−φ) 로 수렴
    assert C.v_mean(400) == pytest.approx((1 + C.PHI) / (1 - C.PHI), abs=0.01)


def test_constants_blocks_thresholds_and_clearance() -> None:
    assert C.W0 == 200 and C.V0 == 100 and C.L0 == 300
    assert C.THR == pytest.approx(24.1625, abs=1e-3)
    assert C.BLK_L == 10 and C.BLK_B == 80 and C.BLK_SPAN == 800 == C.BLK_L * C.BLK_B
    assert C.H_VAR == 100 and C.CHECK_C == 25
    assert (C.TH_STEP, C.TH_DRIFT) == (20.0, 20.0) and C.TH_VAR == 1.30
    assert C.CLEAR_Q == 50 and C.CLEAR_HOLD == 2 and C.H_ALLOW == 1
    assert C.CLEAR_THR == pytest.approx(D25.chi2_even_quantile(0.95, 6), abs=0.01)
    assert C.A_MIN == 500 and C.A_MAX == 1500
    assert C.RINV00 == pytest.approx(1.3836, abs=1e-3)
    assert C.V_BLK == pytest.approx(1.7347, abs=1e-3) and C.V_W == pytest.approx(
        1.851, abs=1e-3
    )


# ────────────────────────────── B. 진단 통계 ──────────────────────────────
def test_diag_batch_matches_bruteforce_sse() -> None:
    rng = np.random.default_rng(5)
    z = rng.standard_normal((3, 900, 6)) @ np.linalg.cholesky(D25.R_CORR).T
    cs1, cs2 = D25.rolling_sums(z)
    S = np.stack([np.cov(z[i, :200].T, ddof=1) for i in range(3)])
    t = 880
    tl, ts, va = C.diag_batch(cs1, cs2, t, S)

    # 직접 계산 — 블록 평균 80개, R⁻¹ 계량
    g = math.sqrt(C.BLK_L / C.V_BLK)
    for i in range(3):
        U = np.stack(
            [
                z[
                    i,
                    t - (C.BLK_B - 1 - b) * C.BLK_L - C.BLK_L : t
                    - (C.BLK_B - 1 - b) * C.BLK_L,
                ].mean(axis=0)
                * g
                for b in range(C.BLK_B)
            ]
        )
        mu = U.mean(axis=0)
        sse_c = float(np.einsum("bi,ij,bj->", U - mu, D25.R_INV, U - mu))
        x = np.arange(C.BLK_B, dtype=float)
        x = (x - x.mean()) / np.sqrt(((x - x.mean()) ** 2).mean())
        beta = x @ U / C.BLK_B
        tlin = C.BLK_B * float(beta @ D25.R_INV @ beta)
        sse_l = sse_c - tlin
        best = np.inf
        for c in range(1, C.BLK_B):
            m1, m2 = U[:c].mean(0), U[c:].mean(0)
            sse = float(
                np.einsum("bi,ij,bj->", U[:c] - m1, D25.R_INV, U[:c] - m1)
                + np.einsum("bi,ij,bj->", U[c:] - m2, D25.R_INV, U[c:] - m2)
            )
            best = min(best, sse)
        assert tl[i] == pytest.approx(tlin, rel=1e-9)
        assert ts[i] == pytest.approx(sse_l - best, rel=1e-9)
        recent = z[i, t - 100 : t]
        tr = float(np.trace(np.cov(recent.T, ddof=1)))
        assert va[i] == pytest.approx(tr / float(np.trace(S[i])), rel=1e-9)


def test_classify_priority_and_scale_normalisation() -> None:
    tl = np.array([0.0, 0.0, 30.0, 0.0, 0.0, 10.0])
    ts = np.array([0.0, 30.0, 0.0, 60.0, 0.0, 10.0])
    va = np.array([1.0, 1.0, 1.0, 3.0, 1.4, 1.2])
    pr = C.classify(tl, ts, va)
    assert pr.tolist() == [
        C.PRED_NONE,
        C.PRED_STEP,
        C.PRED_DRIFT,
        C.PRED_VAR,
        C.PRED_VAR,
        C.PRED_NONE,
    ]
    # 분산비로 나눠 보정: T_step 60 이라도 var 3.0 이면 STEP 이 아니다(바로 위 4번)
    assert (
        C.classify(np.array([0.0]), np.array([60.0]), np.array([3.0]))[0] == C.PRED_VAR
    )


def test_diag_batch_rejects_mismatched_window() -> None:
    # 진단 창 800틱 — t < 800 이면 블록 인덱스가 음수가 되므로 계산을 거부한다
    rng = np.random.default_rng(6)
    z = rng.standard_normal((1, 1200, 6))
    cs1, cs2 = D25.rolling_sums(z)
    S = np.eye(6)[None]
    with pytest.raises(ValueError):
        C.diag_batch(cs1, cs2, 500, S)


# ────────────────────────────── C. 폐루프 정책 ──────────────────────────────
def _tiny(seed: int = 5, n: int = 6, T: int = 2000) -> np.ndarray:
    return D25.gen_ar1(np.random.default_rng(seed), n, T, C.PHI)


def test_run_policy_never_never_promotes_and_fixed_does() -> None:
    z = _tiny()
    nev = C.run_policy(z, None, "NEVER")
    fx = C.run_policy(z, None, "FIXED_PROACTIVE")
    assert nev["promotions_per_episode"] == 0.0 and nev["duty_pct"] == 0.0
    assert fx["promotions_per_episode"] >= 3.0 and fx["duty_pct"] > 0.0
    assert nev["alarm_pct"] < 0.5 and fx["alarm_pct"] < 0.5


def test_run_policy_cause_freezes_on_step() -> None:
    z = D25.gen_ar1(np.random.default_rng(9), 4, 1600, C.PHI)
    z[:, 500:, 0] += 2.5
    step_t = np.array([500, 500, 500, 500])
    cause = C.run_policy(z, step_t, "CAUSE")
    adapt = C.run_policy(z, step_t, "ADAPT_PROACTIVE")
    assert cause["freeze_pct"] > 20.0
    assert cause["late_alarm_pct"] > 1.0
    assert cause["promotions_per_episode"] < 1.0
    assert adapt["freeze_pct"] == 0.0


def test_run_policy_is_deterministic() -> None:
    z = _tiny(seed=11, n=4, T=1200)
    a = C.run_policy(z, None, "CAUSE")
    b = C.run_policy(z, None, "CAUSE")
    assert a == b
    c = C.run_policy(z, None, "ADAPT_PROACTIVE")
    assert c["alarm_pct"] == pytest.approx(a["alarm_pct"], abs=0.05)


# ────────────────────────────── D. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["W"] == 200 and c["V"] == 100 and c["L"] == 300 and c["blk_b"] == 80
    assert (
        res["samples"]["diagnose"] == 7500 and res["samples"]["loop_ticks"] == 9936000
    )
    assert set(res["diagnose"]["scenarios"]) == {
        "null",
        "drift_0.001",
        "drift_0.002",
        "drift_0.004",
        "var_0.0002",
        "var_0.0004",
        "var_0.0008",
        "step_10",
        "step_25",
        "step_50",
    }
    assert set(res["allocation"]["rows"]) == {"null", "drift", "var", "step"}
    assert set(res["retry"]["rows"]) == {
        "null",
        "step_verify",
        "step_window",
        "drift_008",
        "drift_012",
    }
    assert len(res["loop"]["rows"]) == 6 * 6
    assert set(res["loop"]["policies"]) == {
        "NEVER",
        "FIXED_PROACTIVE",
        "ADAPT_PROACTIVE",
        "CAUSE_NO_FREEZE",
        "CAUSE_NO_PLAN",
        "CAUSE",
    }


def test_diagnose_recorded() -> None:
    res = _run_json()
    cal = res["diagnose"]["calibration"]
    assert (
        cal["tstep"]["q99"] < 20.0
        and cal["tlin"]["q99"] < 20.0
        and cal["var"]["q99"] < 1.30
    )
    sc = res["diagnose"]["scenarios"]
    assert sc["null"]["accuracy"] == pytest.approx(99.2, abs=0.5)
    assert (
        sc["drift_0.002"]["accuracy"] >= 99.0 and sc["drift_0.004"]["accuracy"] >= 99.0
    )
    assert sc["var_0.0004"]["accuracy"] >= 99.0
    assert sc["step_25"]["accuracy"] >= 92.0
    assert sc["step_25"]["tstep_median"] >= 50.0


def test_allocation_recorded() -> None:
    res = _run_json()
    rows = res["allocation"]["rows"]
    assert rows["drift"]["std"]["lead_alarm_pct"] == pytest.approx(4.03, abs=0.02)
    assert rows["drift"]["cause"]["lead_alarm_pct"] == pytest.approx(0.4975, abs=0.01)
    assert rows["drift"]["cause"]["lead_ticks"] == 200
    assert rows["var"]["cause"]["post_alarm_pct"] == pytest.approx(0.7142, abs=0.01)
    assert rows["step"]["std"]["post_alarm_pct"] == pytest.approx(0.0742, abs=0.005)
    assert rows["step"]["cause"]["after_step_alarm_pct"] == pytest.approx(
        4.755, abs=0.01
    )


def test_retry_recorded() -> None:
    res = _run_json()
    r = res["retry"]["rows"]
    assert r["null"]["RESTART"]["promoted_pct"] == 100.0
    sv = r["step_verify"]
    assert (
        sv["RESTART"]["promoted_pct"] == 100.0
        and sv["RESTART"]["median_ticks"] == 600.0
    )
    assert sv["SLIDE"]["median_ticks"] == 400.0
    assert 40.0 <= sv["EXTEND"]["promoted_pct"] <= 60.0
    assert sv["CAUSE"]["promoted_pct"] <= 20.0
    assert r["step_window"]["CAUSE"]["promoted_pct"] >= 99.5
    assert (
        r["drift_012"]["EXTEND"]["promoted_pct"] <= 88.0
        and r["drift_012"]["CAUSE"]["promoted_pct"] == 100.0
    )


def test_loop_recorded_claims() -> None:
    res = _run_json()
    rows = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    assert rows[("null", "CAUSE")]["alarm_pct"] <= 0.13
    assert rows[("null", "CAUSE")]["promotions_per_episode"] == pytest.approx(
        3.0, abs=0.1
    )
    assert rows[("null", "FIXED_PROACTIVE")]["promotions_per_episode"] >= 12.0
    assert rows[("drift_004", "ADAPT_PROACTIVE")]["alarm_pct"] >= 3.5
    assert rows[("drift_004", "CAUSE")]["alarm_pct"] <= 1.2
    assert rows[("drift_002", "CAUSE")]["alarm_pct"] <= 0.30
    assert rows[("var_drift", "CAUSE")]["alarm_pct"] <= 0.30
    assert rows[("step", "CAUSE")]["late_alarm_pct"] >= 3.5
    assert rows[("step", "ADAPT_PROACTIVE")]["late_alarm_pct"] <= 1.0
    assert rows[("step", "CAUSE")]["freeze_pct"] >= 40.0
    assert rows[("step_clear", "CAUSE")]["rearm_ticks_median"] <= 450.0


def test_gate27_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g27.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 35


def test_gate27_turns_red_when_diagnose_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["diagnose"]["scenarios"]["drift_0.004"]["accuracy"] = 10.0
    rep = g27.evaluate(res)
    assert not rep["sections"]["diagnose"]["green"] and not rep["green"]


def test_gate27_turns_red_when_allocation_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["allocation"]["rows"]["drift"]["cause"]["lead_alarm_pct"] = 3.9
    rep = g27.evaluate(res)
    assert not rep["sections"]["allocation"]["green"] and not rep["green"]


def test_gate27_turns_red_when_retry_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["retry"]["rows"]["step_verify"]["CAUSE"]["promoted_pct"] = 100.0
    rep = g27.evaluate(res)
    assert not rep["sections"]["retry"]["green"] and not rep["green"]


def test_gate27_turns_red_when_loop_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "step" and row["policy"] == "CAUSE":
            row["late_alarm_pct"] = 0.5
    rep = g27.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]
