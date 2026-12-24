"""28편 — 드리프트 위 계단(복합 원인) · 재동결 · 동결 수명 단위 테스트.

지키는 것:
  · 새 상수 — T_kink 30 · T_slope 20 · 최근 변화점 c* ≥ 68 · 복합 확인 연속 2회 · 5분류 이름
  · kink_batch 의 T_kink 가 선형+계단 모형의 GLS SSE 감소와 일치, T_slope = T_kink − T_step ≥ 0
  · T_kink 는 선형 드리프트에 불변(추세가 다 설명한다)
  · var_segment 는 계단이 분산 창에 걸쳐도 부풀지 않고, 진짜 분산 드리프트는 잡는다
  · classify5 우선순위와 최근 변화점 조건
  · run_policy28 — NEVER 승격 0 · CAUSE_K 계단 동결 · 수명 F 재동결 · 결정론
  · 기록된 실행의 진단·거절·폐루프 수치, gate28 이 38/38 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai import compound_refreeze as C
    from experiments.physical_ai import gate28 as g28
    from experiments.physical_ai import calib_budget_attribution as D25
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import compound_refreeze as C  # type: ignore
    from experiments.physical_ai import gate28 as g28  # type: ignore
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day28/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — compound_refreeze.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 통계 ──────────────────────────────
def test_constants_and_class_names() -> None:
    assert C.W0 == 200 and C.V0 == 100 and C.L0 == 300
    assert C.THR == pytest.approx(24.1625, abs=1e-3)
    assert C.TH_KINK == 30.0 and C.TH_SLOPE == 20.0
    assert C.C_FRESH == 68 and C.COMP_CONFIRM == 2
    assert C.PRED_NAMES == ("NONE", "DRIFT", "VARIANCE", "STEP", "DRIFT_STEP")
    assert C.BLK_B == 80 and C.H_VAR == 100 and C.CHECK_C == 25
    assert C._HM.shape == (79, 80)
    # 직교화 — 각 열이 1 과 x 에 직교하고 노름 1
    assert np.allclose(C._HM.sum(axis=1), 0.0, atol=1e-10)
    assert np.allclose(C._HM @ C.X_BLK, 0.0, atol=1e-10)
    assert np.allclose((C._HM**2).sum(axis=1), 1.0, atol=1e-10)


def _gls_sse(U: np.ndarray, Z: np.ndarray) -> float:
    Z = np.asarray(Z)
    p = Z.shape[1]
    rhs = (Z.T @ U @ D25.R_INV).reshape(-1)
    G = np.einsum("kl,ij->kilj", Z.T @ Z, D25.R_INV).reshape(p * C.D, p * C.D)
    B = np.linalg.solve(G, rhs).reshape(p, C.D)
    res = U - Z @ B
    return float(np.einsum("bi,ij,bj->", res, D25.R_INV, res))


def test_kink_matches_bruteforce_gls_and_slope_is_nested() -> None:
    rng = np.random.default_rng(21)
    n = 3
    T = 1400
    z = D25.gen_ar1(rng, n, T, C.PHI)
    z[:, 1200:, 0] += 2.0
    z[:, :, 1] += 0.0
    cs1, cs2 = D25.rolling_sums(z)
    S = np.stack([np.cov(z[i, :200].T, ddof=1) for i in range(n)])
    t = 1300
    tl, ts, va_raw = C.C27.diag_batch(cs1, cs2, t, S)
    d = C.diag28(cs1, cs2, t, S)
    assert np.allclose(d["tlin"], tl) and np.allclose(d["tstep"], ts)
    assert np.allclose(d["var_raw"], va_raw)
    g = math.sqrt(C.BLK_L / C.V_BLK)
    b = np.arange(C.BLK_B, dtype=float)
    x = (b - b.mean()) / np.sqrt(((b - b.mean()) ** 2).mean())
    ones = np.ones(C.BLK_B)
    for i in range(n):
        U = (
            np.stack(
                [
                    z[
                        i,
                        t - (C.BLK_B - 1 - k) * C.BLK_L - C.BLK_L : t
                        - (C.BLK_B - 1 - k) * C.BLK_L,
                    ].mean(axis=0)
                    * g
                    for k in range(C.BLK_B)
                ]
            )
            * 1.0
        )
        sse_l = _gls_sse(U, np.stack([ones, x], 1))
        tk_brute = max(
            sse_l - _gls_sse(U, np.stack([ones, x, (b >= c).astype(float)], 1))
            for c in range(1, C.BLK_B)
        )
        sse_step = min(
            _gls_sse(U, np.stack([ones, (b >= c).astype(float)], 1))
            for c in range(1, C.BLK_B)
        )
        assert d["tkink"][i] == pytest.approx(tk_brute, rel=1e-6)
        assert d["tstep"][i] == pytest.approx(sse_l - sse_step, rel=1e-6)
        assert d["tslope"][i] >= -1e-9
        assert d["tslope"][i] == pytest.approx(
            max(d["tkink"][i] - d["tstep"][i], 0.0), abs=1e-9
        )


def test_kink_is_invariant_to_linear_drift() -> None:
    # 선형 드리프트는 블록 창의 선형 적합이 그대로 빼므로 T_kink 가 정상과 같다
    rng = np.random.default_rng(3)
    z0 = D25.gen_ar1(rng, 4, 1300, C.PHI)
    z1 = z0.copy()
    z1[:, :, 0] += 0.004 * np.arange(1300, dtype=float)[None, :]
    cs0 = D25.rolling_sums(z0)
    cs1 = D25.rolling_sums(z1)
    t = 1250
    k0, _ = C.kink_batch(cs0[0], t)
    k1, _ = C.kink_batch(cs1[0], t)
    assert np.allclose(k0, k1, rtol=1e-6, atol=1e-8)
    tl1 = C.C27.diag_batch(*cs1, t, np.stack([np.eye(6)] * 4))[0]
    assert np.all(tl1 > 20.0)  # T_lin 은 드리프트를 본다


def test_var_segment_cleans_step_contamination_but_keeps_variance_drift() -> None:
    # +3σ 계단 뒤 25틱 시점 — 옛 분산비는 부풀고(var_raw > 1.3), 분할 분산비는 1 근처
    rng = np.random.default_rng(31)
    n = 200
    T = 900
    z = D25.gen_ar1(rng, n, T, C.PHI)
    z[:, 825:, 0] += 4.0
    cs1, cs2 = D25.rolling_sums(z)
    S0 = (
        np.einsum(
            "nwi,nwj->nij",
            z[:, :200] - z[:, :200].mean(1, keepdims=True),
            z[:, :200] - z[:, :200].mean(1, keepdims=True),
        )
        / 199
    )
    d = C.diag28(cs1, cs2, 850, S0)
    assert float(np.mean(d["var_raw"] >= 1.30)) >= 0.8
    assert float(np.mean(d["var"] >= 1.30)) <= 0.1
    assert 0.9 <= float(np.median(d["var"])) <= 1.2
    # 진짜 분산 드리프트(스케일 1 → 1.6)는 그대로 잡는다
    rng2 = np.random.default_rng(32)
    z2 = D25.gen_ar1(rng2, n, T, C.PHI)
    z2 = z2 * (1.0 + 0.0008 * np.clip(np.arange(T) - 200, 0, None))[None, :, None]
    cs12, cs22 = D25.rolling_sums(z2)
    S2 = (
        np.einsum(
            "nwi,nwj->nij",
            z2[:, :200] - z2[:, :200].mean(1, keepdims=True),
            z2[:, :200] - z2[:, :200].mean(1, keepdims=True),
        )
        / 199
    )
    d2 = C.diag28(cs12, cs22, 850, S2)
    assert float(np.mean(d2["var"] >= 1.30)) >= 0.9


def test_diag28_rejects_short_window() -> None:
    rng = np.random.default_rng(6)
    z = rng.standard_normal((1, 1200, 6))
    cs1, cs2 = D25.rolling_sums(z)
    with pytest.raises(ValueError):
        C.diag28(cs1, cs2, 500, np.eye(6)[None])


def test_classify5_priority_and_fresh_gate() -> None:
    tl = np.array([0.0, 0.0, 30.0, 60.0, 0.0, 60.0, 60.0, 0.0])
    ts = np.array([0.0, 30.0, 0.0, 60.0, 0.0, 0.0, 0.0, 30.0])
    va = np.array([1.0, 1.0, 1.0, 3.0, 1.4, 1.0, 1.0, 1.0])
    tk = np.array([0.0, 10.0, 10.0, 10.0, 10.0, 40.0, 40.0, 40.0])
    cs = np.array([70, 70, 70, 70, 70, 70, 10, 70])
    pr = C.classify5(tl, ts, va, tk, cs)
    assert pr.tolist() == [
        C.PRED_NONE,
        C.PRED_STEP,
        C.PRED_DRIFT,
        C.PRED_VAR,
        C.PRED_VAR,
        C.PRED_CSTEP,
        C.PRED_DRIFT,
        C.PRED_STEP,
    ]
    # cstar 없이 부르면 최근성 조건 없음 → 6번도 DRIFT_STEP
    assert C.classify5(tl, ts, va, tk)[6] == C.PRED_CSTEP
    # 분산비로 나눠 보정: T_kink 45 라도 var 2.0 이면 22.5 < 30 → VARIANCE
    assert (
        C.classify5(
            np.array([60.0]),
            np.array([0.0]),
            np.array([2.0]),
            np.array([45.0]),
            np.array([70]),
        )[0]
        == C.PRED_VAR
    )


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def _tiny(seed: int = 5, n: int = 6, T: int = 2000) -> np.ndarray:
    return D25.gen_ar1(np.random.default_rng(seed), n, T, C.PHI)


def test_run_policy_never_and_adapt_reference() -> None:
    z = _tiny()
    nev = C.run_policy28(z, None, "NEVER")
    ad = C.run_policy28(z, None, "ADAPT_PROACTIVE")
    assert nev["promotions_per_episode"] == 0.0 and nev["duty_pct"] == 0.0
    assert ad["promotions_per_episode"] >= 1.0 and ad["alarm_pct"] < 0.5


def test_run_policy_cause_k_freezes_on_step_and_lifetime_refreezes() -> None:
    z = D25.gen_ar1(np.random.default_rng(9), 4, 1800, C.PHI)
    z[:, 900:, 0] += 2.5
    step_t = np.array([900, 900, 900, 900])
    k = C.run_policy28(z, step_t, "CAUSE_K")
    f = C.run_policy28(z, step_t, "CAUSE_K_F300")
    ad = C.run_policy28(z, step_t, "ADAPT_PROACTIVE")
    assert k["freeze_pct"] > 20.0 and k["refreezes_per_episode"] == 0.0
    assert k["late_alarm_pct"] > 1.0 and k["frozen_pct"] == 100.0
    assert f["refreezes_per_episode"] >= 1.0
    assert f["alarm_pct"] < k["alarm_pct"]
    assert ad["freeze_pct"] == 0.0


def test_run_policy_compound_drift_step_freezes_earlier() -> None:
    # δ=0.004 드리프트 위 +2.5σ 계단: 복합 진단이 STEP 보다 먼저 동결한다
    rng = np.random.default_rng(12)
    T = 2400
    z = D25.gen_ar1(rng, 4, T, C.PHI)
    z[:, :, 0] += 0.004 * np.arange(T, dtype=float)[None, :]
    t0 = 1300
    z[:, t0:, 0] += 2.5
    step_t = np.array([t0] * 4)
    k = C.run_policy28(z, step_t, "CAUSE_K")
    assert k["frozen_pct"] >= 75.0
    assert k["freeze_delay_median"] is not None and k["freeze_delay_median"] <= 60.0


def test_run_policy28_is_deterministic() -> None:
    z = _tiny(seed=11, n=4, T=1500)
    a = C.run_policy28(z, None, "CAUSE_K_F600")
    b = C.run_policy28(z, None, "CAUSE_K_F600")
    assert a == b


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["W"] == 200 and c["th_kink"] == 30.0 and c["th_slope"] == 20.0
    assert c["lifetimes"]["CAUSE_K_F1200"] == 1200 and c["lifetimes"]["CAUSE_K"] is None
    assert res["samples"]["diagnose"] == 12300 and res["samples"]["refusal"] == 1800
    assert res["samples"]["loop_ticks"] == 17664000
    assert len(res["diagnose"]["scenarios"]) == 18
    assert set(res["refusal"]["rows"]) == {
        "null",
        "step_only",
        "drift_002_only",
        "drift_001_step",
        "drift_002_step",
        "drift_004_step",
    }
    assert len(res["loop"]["rows"]) == 8 * 8
    assert set(res["loop"]["scenarios"]) == {
        "null",
        "drift_002",
        "drift_004",
        "var_drift",
        "step",
        "step_clear",
        "drift_step",
        "step_two",
    }
    assert res["loop"]["policies"] == [
        "NEVER",
        "ADAPT_PROACTIVE",
        "CAUSE",
        "CAUSE_K",
        "CAUSE_K_F2400",
        "CAUSE_K_F1200",
        "CAUSE_K_F600",
        "CAUSE_K_F300",
    ]


def test_diagnose_recorded() -> None:
    res = _run_json()
    cal = res["diagnose"]["calibration"]
    assert cal["tkink"]["q995"] < 30.0 and cal["tslope"]["q995"] < 20.0
    assert cal["tkink"]["q99"] == pytest.approx(27.12, abs=0.1)
    sc = res["diagnose"]["scenarios"]
    assert sc["null"]["accuracy"] >= 98.0 and sc["null"]["pred"]["DRIFT_STEP"] == 0.0
    assert sc["drift_002"]["pred"]["DRIFT"] == 100.0
    # 드리프트 위 계단 — 27편은 DRIFT, 28편은 DRIFT_STEP
    assert sc["d002_s2_25"]["pred"]["DRIFT_STEP"] == pytest.approx(99.3, abs=0.2)
    assert sc["d002_s2_25"]["acc27"] == pytest.approx(94.0, abs=0.5)
    assert (
        sc["d002_s2_100"]["pred"]["DRIFT_STEP"] >= 99.5
        and sc["d002_s2_100"]["acc27"] <= 6.0
    )
    assert sc["d004_s2_50"]["pred"]["DRIFT_STEP"] == 100.0
    # +3σ 계단 — 27편은 VARIANCE, 28편은 STEP
    assert sc["step3_25"]["accuracy"] == pytest.approx(99.5, abs=0.1)
    assert sc["step3_25"]["acc27"] == pytest.approx(56.7, abs=1.0)
    assert (
        sc["step3_25"]["var_raw_median"] > 1.25 and sc["step3_25"]["var_median"] < 1.1
    )
    # T_slope 분리
    assert (
        sc["step_25"]["tslope_median"] < 10.0
        and sc["d002_s2_25"]["tslope_median"] > 100.0
    )


def test_refusal_recorded() -> None:
    res = _run_json()
    r = res["refusal"]["rows"]
    assert r["drift_004_step"]["refused_pct"] == 100.0
    assert r["drift_004_step"]["action27_on_refusal"]["PROMOTE"] == 100.0
    assert r["drift_004_step"]["action28_on_refusal"]["FREEZE"] == 100.0
    assert r["drift_002_step"]["action27_on_refusal"]["PROMOTE"] == pytest.approx(
        3.8, abs=0.5
    )
    assert r["drift_002_step"]["action28_on_refusal"]["PROMOTE"] == 0.0
    assert r["step_only"]["action28_on_refusal"]["FREEZE"] >= 99.5
    assert r["null"]["action28_on_refusal"]["RESTART"] == 100.0


def test_loop_recorded_lifetime_claims() -> None:
    res = _run_json()
    rows = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    # 계단 — 수명이 길수록 알람이 많고, F300 은 가시성을 잃는다
    st = [
        rows[("step", p)]["alarm_pct"]
        for p in (
            "CAUSE_K_F300",
            "CAUSE_K_F600",
            "CAUSE_K_F1200",
            "CAUSE_K_F2400",
            "CAUSE_K",
        )
    ]
    assert st == sorted(st)
    assert rows[("step", "CAUSE_K_F300")]["late_alarm_pct"] <= 1.0
    assert rows[("step", "CAUSE_K_F600")]["late_alarm_pct"] == pytest.approx(
        4.5278, abs=1e-3
    )
    assert rows[("step", "CAUSE_K_F1200")]["post_refreeze_alarm_pct"] <= 0.2
    # 드리프트 위 계단 — 영구 동결(32~35 %) → 수명 1200 은 절반 이하, 재동결 뒤 0.17 %
    assert rows[("drift_step", "CAUSE")]["alarm_pct"] >= 30.0
    assert rows[("drift_step", "CAUSE_K_F1200")]["alarm_pct"] <= 15.0
    assert rows[("drift_step", "CAUSE_K_F1200")]["post_refreeze_alarm_pct"] <= 0.25
    assert rows[("drift_step", "CAUSE_K_F1200")]["late_alarm_pct"] == pytest.approx(
        39.1611, abs=1e-3
    )
    assert rows[("drift_step", "CAUSE_K_F300")]["late_alarm_pct"] <= 5.0
    # 수명 < 회복(800) 이면 재동결이 꼬여 복귀가 늦어진다
    assert rows[("step_clear", "CAUSE_K_F1200")]["rearm_ticks_median"] == pytest.approx(
        380.0, abs=1.0
    )
    assert rows[("step_clear", "CAUSE_K_F600")]["rearm_ticks_median"] >= 1500.0
    assert rows[("step_clear", "CAUSE_K_F600")]["refreezes_per_episode"] == 2.0
    # 두 번째 계단 — F1200 은 검출하고, 영구 동결은 두 번째까지 맞는다
    assert rows[("step_two", "CAUSE_K_F1200")]["detect2_200_pct"] >= 98.0
    assert rows[("step_two", "CAUSE_K_F1200")]["alarm_pct"] <= 2.6
    assert rows[("step_two", "CAUSE_K")]["late2_alarm_pct"] >= 60.0
    # 참고선 — CAUSE 는 그대로(27편 0.2362 %)
    assert rows[("drift_002", "CAUSE")]["alarm_pct"] == pytest.approx(0.2362, abs=1e-3)
    assert rows[("step", "CAUSE")]["freeze_pct"] > 40.0


def test_gate28_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g28.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 38


def test_gate28_turns_red_when_diagnose_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["diagnose"]["scenarios"]["d002_s2_25"]["pred"]["DRIFT_STEP"] = 10.0
    rep = g28.evaluate(res)
    assert not rep["sections"]["diagnose"]["green"] and not rep["green"]


def test_gate28_turns_red_when_refusal_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["refusal"]["rows"]["drift_004_step"]["action28_on_refusal"]["FREEZE"] = 0.0
    rep = g28.evaluate(res)
    assert not rep["sections"]["refusal"]["green"] and not rep["green"]


def test_gate28_turns_red_when_lifetime_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "drift_step" and row["policy"] == "CAUSE_K_F1200":
            row["alarm_pct"] = 30.0
    rep = g28.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]


def test_gate28_turns_red_when_visibility_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "step" and row["policy"] == "CAUSE_K_F1200":
            row["late_alarm_pct"] = 0.5
    rep = g28.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]
