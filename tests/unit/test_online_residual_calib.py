"""24편 — 온라인 잔차 공분산 재추정·자기상관(프리화이트닝) 게이트 단위 테스트.

지키는 것:
  · AR(1) 생성기: 한계 분산 1, lag-k 상관 φ^k, φ=0 이면 백색
  · 불일치 행렬: scale 은 고유값 g², shear 는 [[1,c],[c,1+c²]] 블록 두 개
  · EWMA 공분산: Sherman-Morrison 역행렬이 직접 재귀(S = (1−β)S + βrrᵀ)의 역행렬과 일치
  · 자기 게이트: d² > gate_thr 인 샘플은 공분산 갱신을 건너뛴다
  · d² 검출기(EWMA·CUSUM) 재귀식 · 에피소드 임계값 분위수 · 첫 알람 인덱스
  · φ̂ 추정·프리화이트닝: φ=0.7 에서 φ̂≈0.7, 화이트닝 후 lag-1 ≈ 0
  · apply_fault: 평균 이동·분산 확대·점진 확대(틱 300부터)
  · gate24 가 기록된 실행에서 35/35 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import online_residual_calib as W
    from experiments.physical_ai import gate24 as g24
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import online_residual_calib as W  # type: ignore
    from experiments.physical_ai import gate24 as g24  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day24/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — online_residual_calib.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 스트림·불일치 행렬 ──────────────────────────────
def test_gen_ar1_marginal_variance_and_lag_correlation() -> None:
    z = W.gen_ar1(np.random.default_rng(3), 4000, 300, 0.6)
    assert z.shape == (4000, 300, 4)
    assert float(z.var()) == pytest.approx(1.0, abs=0.02)
    lag1 = float((z[:, 1:, :] * z[:, :-1, :]).sum() / (z[:, :-1, :] ** 2).sum())
    lag2 = float((z[:, 2:, :] * z[:, :-2, :]).sum() / (z[:, :-2, :] ** 2).sum())
    assert lag1 == pytest.approx(0.6, abs=0.015)
    assert lag2 == pytest.approx(0.36, abs=0.015)
    # φ=0 은 틱 간 상관이 없다
    z0 = W.gen_ar1(np.random.default_rng(4), 2000, 200, 0.0)
    lag1_0 = float((z0[:, 1:, :] * z0[:, :-1, :]).sum() / (z0[:, :-1, :] ** 2).sum())
    assert abs(lag1_0) < 0.02


def test_mismatch_matrix_scale_and_shear_spectrum() -> None:
    A = W.mismatch_matrix("scale", 1.5)
    assert np.allclose(A @ A.T, 2.25 * np.eye(4))
    As = W.mismatch_matrix("shear", 1.0)
    eig = np.sort(np.linalg.eigvalsh(As @ As.T))
    # [[1,c],[c,1+c²]] · c=1 → 고유값 (3 ± sqrt(5))/2 ≈ 0.382 · 2.618 각 두 번
    assert eig == pytest.approx([0.381966, 0.381966, 2.618034, 2.618034], abs=1e-4)
    z = np.array([[[1.0, 0.0, 0.0, 0.0]]])
    out = W.apply_mismatch(z, As)
    assert np.allclose(out[0, 0], [1.0, 0.0, 1.0, 0.0])
    with pytest.raises(ValueError):
        W.mismatch_matrix("nope", 1.0)


# ────────────────────────────── B. EWMA 공분산 · 자기 게이트 ──────────────────────────────
def test_ewma_cov_sherman_morrison_matches_direct_recursion() -> None:
    rng = np.random.default_rng(7)
    z = rng.standard_normal((3, 40, 4))
    oc = W.online_ewma_cov(z, beta=0.05)
    S = np.broadcast_to(np.eye(4), (3, 4, 4)).copy()
    for t in range(40):
        r = z[:, t, :]
        d2 = np.einsum("ni,nij,nj->n", r, np.linalg.inv(S), r)
        assert np.allclose(oc["d2"][:, t], d2, rtol=1e-8, atol=1e-8)
        # d² 는 갱신 전 S 로 계산된다(자기 자신을 보지 않는다)
        S = (1.0 - 0.05) * S + 0.05 * r[:, :, None] * r[:, None, :]
        assert np.allclose(
            oc["tr"][:, t], np.trace(S, axis1=1, axis2=2), rtol=1e-9, atol=1e-9
        )
    assert np.allclose(oc["S_inv"], np.linalg.inv(S), rtol=1e-7, atol=1e-7)
    # 대칭성
    assert np.allclose(oc["S_inv"], oc["S_inv"].transpose(0, 2, 1), atol=1e-12)


def test_ewma_cov_converges_and_gate_skips_outliers() -> None:
    z = W.apply_mismatch(
        W.gen_ar1(np.random.default_rng(11), 1000, 600, 0.0),
        W.mismatch_matrix("scale", 1.5),
    )
    oc = W.online_ewma_cov(z, beta=0.02)
    assert float(oc["tr"][:, 500].mean()) == pytest.approx(
        9.0, rel=0.02
    )  # 4성분 × 1.5²
    assert float(oc["d2"][:, 400:].mean()) == pytest.approx(4.2, abs=0.15)

    # 큰 이상 샘플 10σ 는 게이트에서 걸러져 trace 를 거의 못 바꾼다
    z2 = np.zeros((1, 50, 4))
    z2[0, :40] = 0.5 * np.random.default_rng(2).standard_normal((40, 4))
    z2[0, 45] = 10.0
    raw = W.online_ewma_cov(z2, beta=0.05)
    gat = W.online_ewma_cov(z2, beta=0.05, gate_thr=W.CHI2_Q999)
    jump_raw = float(raw["tr"][0, 45] - raw["tr"][0, 44])
    jump_gat = float(gat["tr"][0, 45] - gat["tr"][0, 44])
    assert raw["d2"][0, 45] > W.CHI2_Q999
    assert jump_raw > 5.0 and jump_gat == 0.0


# ────────────────────────────── C. 통계량 · 임계값 · φ̂ ──────────────────────────────
def test_detector_recursions_and_episode_threshold() -> None:
    d2 = np.array([[1.0, 9.0, 2.0, 8.0, 3.0], [4.0, 4.0, 4.0, 4.0, 4.0]])
    ser = W.series_from_d2(d2)
    assert ser["CHI2"] is d2
    e = 4.0
    for t in range(5):
        e = 0.2 * d2[0, t] + 0.8 * e
        assert ser["EWMA"][0, t] == pytest.approx(e)
    c = 0.0
    for t in range(5):
        c = max(0.0, c + d2[0, t] - W.CUSUM_K)
        assert ser["CUSUM"][0, t] == pytest.approx(c)
    assert ser["CUSUM"].min() >= 0.0

    cal = W.d2_of(W.gen_ar1(np.random.default_rng(5), 2000, 300, 0.0))
    thr = W.episode_thresholds(cal)
    assert thr["CHI2"] < thr["CUSUM"] and 20.0 < thr["CHI2"] < 35.0
    hit = W.first_alarm(
        np.array([[0.0, 0.0, 0.0], [1.0, 5.0, 2.0], [3.0, 3.0, 3.0]]), 2.5
    )
    assert hit.tolist() == [-1.0, 1.0, 0.0]


def test_estimate_phi_and_prewhiten_remove_autocorrelation() -> None:
    z = W.gen_ar1(np.random.default_rng(13), 2000, 400, 0.7)
    ph = W.estimate_phi(z, prefix=200)
    assert float(ph.mean()) == pytest.approx(0.7, abs=0.02)
    assert float(ph.std()) < 0.05
    e = W.prewhiten(z, ph)
    lag1 = float((e[:, 1:, :] * e[:, :-1, :]).sum() / (e[:, :-1, :] ** 2).sum())
    assert abs(lag1) < 0.01
    # 정확한 φ 를 넣으면 i.i.d. 단위 정규로 돌아온다
    et = W.prewhiten(z, np.full(2000, 0.7))
    assert float(et.var()) == pytest.approx(1.0, abs=0.02)
    assert float(
        (et[:, 1:, :] * et[:, :-1, :]).sum() / (et[:, :-1, :] ** 2).sum()
    ) == pytest.approx(0.0, abs=0.01)
    # φ̂=0 이면 화이트닝은 항등
    assert np.allclose(W.prewhiten(z, np.zeros(2000)), z)


def test_apply_fault_transforms_from_t_on() -> None:
    z = W.gen_ar1(np.random.default_rng(17), 2, 600, 0.0)
    zm = W.apply_fault(z, "mean_step")
    assert np.allclose(zm[:, : W.T_ON], z[:, : W.T_ON])
    assert np.allclose(zm[:, W.T_ON :, 0] - z[:, W.T_ON :, 0], W.FAULT_MEAN_STEP)
    assert np.allclose(zm[:, W.T_ON :, 1:], z[:, W.T_ON :, 1:])
    zv = W.apply_fault(z, "var_scale")
    assert np.allclose(zv[:, W.T_ON :], z[:, W.T_ON :] * W.FAULT_VAR_SCALE)
    zd = W.apply_fault(z, "var_drift")
    assert np.allclose(zd[:, : W.T_ON], z[:, : W.T_ON])
    mid = W.T_ON + W.DRIFT_TICKS // 2
    assert np.allclose(zd[:, mid], z[:, mid] * 1.3, rtol=1e-12)
    assert np.allclose(
        zd[:, W.T_ON + W.DRIFT_TICKS], z[:, W.T_ON + W.DRIFT_TICKS] * W.FAULT_VAR_SCALE
    )
    assert np.allclose(
        zd[:, W.T_ON + W.DRIFT_TICKS :],
        z[:, W.T_ON + W.DRIFT_TICKS :] * W.FAULT_VAR_SCALE,
    )
    with pytest.raises(ValueError):
        W.apply_fault(z, "nope")


# ────────────────────────────── D. gate24 — 기록된 실행과 변조 ──────────────────────────────
def test_gate24_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g24.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 35


def test_gate24_turns_red_when_mismatch_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["online_cov"]["S3"]["fixed_fpr_pct"] = 0.2
    rep = g24.evaluate(res)
    assert not rep["sections"]["online_cov"]["green"]
    assert not rep["green"]


def test_gate24_turns_red_when_contamination_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["contamination"]["levels"]["0.100"]["RAW"]["trace_ratio"] = 1.0
    rep = g24.evaluate(res)
    assert not rep["sections"]["contamination"]["green"]


def test_gate24_turns_red_when_autocorr_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["autocorr_fpr"]["rows"]["0.90"]["RAW"]["CUSUM"]["episode_fpr_pct"] = 10.0
    rep = g24.evaluate(res)
    assert not rep["sections"]["autocorr_fpr"]["green"]


def test_gate24_turns_red_when_delay_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["autocorr_delay"]["rows"]["0.9"]["mean_step"]["RAW_CAL"]["CUSUM"]["det_pct"] = (
        20.0
    )
    rep = g24.evaluate(res)
    assert not rep["sections"]["autocorr_delay"]["green"]


def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    assert res["constants"]["D"] == 4
    assert res["constants"]["phi_sweep"] == [0.0, 0.2, 0.4, 0.6, 0.75, 0.9]
    assert res["constants"]["faults_D"] == ["mean_step", "var_scale", "var_drift"]
    assert set(res["online_cov"]) == {"S0", "S1", "S2", "S3", "C1", "C2", "C3"}
    assert set(res["contamination"]["levels"]) == {
        "0.000",
        "0.010",
        "0.020",
        "0.050",
        "0.100",
    }
    assert res["samples"]["online_cov"] == 14000
    assert res["determinism"]["S1_first_d2_mean"] == pytest.approx(6.7884, abs=0.01)
