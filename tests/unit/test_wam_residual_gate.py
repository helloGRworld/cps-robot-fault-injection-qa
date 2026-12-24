"""23편 — World Action Model 예측 잔차 감시 게이트 단위 테스트.

지키는 것:
  · 기준 궤적(끝점·단조) · 명목 플랜트는 절대 안 미끄러지고 2 mm 안에서 추종
  · 잡음 0 이면 명목 예측기와 실제 플랜트의 H=1 잔차가 0 (예측기가 실제와 같은 식)
  · 미끄럼 고장은 접촉 불일치를 만들고, 3틱 지속 마스크가 첫 2틱을 버린다
  · 가림 고장은 40틱 동안 관측을 고정한다
  · 백색화: 명목 d² 기대값 4(접촉 성분은 0 + 분산 하한) · z 성분 분산 1
  · EWMA·CUSUM 재귀식 · 임계값 분위수 · 첫 알람 인덱스
  · 지평이 길수록 신호(d²)가 커진다 · 마찰은 속도 성분, 미끄럼은 접촉 성분
  · gate23 이 기록된 실행에서 44/44 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import wam_residual_gate as W
    from experiments.physical_ai import gate23 as g23
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import wam_residual_gate as W  # type: ignore
    from experiments.physical_ai import gate23 as g23  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day23/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — wam_residual_gate.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 시뮬레이터 · 명목 예측기 ──────────────────────────────
def test_reference_path_endpoints_and_monotone() -> None:
    ref = W.REF
    assert ref.shape == (W.TICKS, 2)
    assert np.allclose(ref[0], [0.0, 0.0], atol=1e-12)
    assert np.allclose(ref[-1], [W.X_AMP, W.Y_AMP], atol=1e-12)
    assert np.all(np.diff(ref[:, 0]) >= -1e-12)
    assert np.all(np.diff(ref[:, 1]) >= -1e-12)
    # x 는 X_END 에서 끝나고 y 는 Y_END 에서 끝난다
    assert np.allclose(ref[W.X_END, 0], W.X_AMP, atol=1e-12)
    assert np.allclose(ref[W.Y_END, 1], W.Y_AMP, atol=1e-12)


def test_nominal_plant_never_slips_and_tracks_within_2mm() -> None:
    ep = W.simulate_actual(
        64, np.random.default_rng(5), W.FAULTS["F0_nominal"], collect_trace=True
    )
    assert float(ep["slip_ticks"].sum()) == 0.0
    assert float(ep["trace_c"][:, W.CARRY_START : W.CARRY_END].min()) == 1.0
    err_x = np.abs(ep["trace_p"][:, W.CARRY_END - 1, 0] - W.X_AMP).mean()
    err_y = np.abs(ep["trace_p"][:, W.CARRY_END - 1, 1] - W.Y_AMP).mean()
    assert err_x < 0.002 and err_y < 0.002
    assert float(ep["trace_a"].max()) < W.A_MAX <= W.A_GRIP_NOM


def test_noise_free_nominal_residual_is_zero_for_one_step(monkeypatch) -> None:
    monkeypatch.setattr(W, "SIG_P", 0.0)
    monkeypatch.setattr(W, "SIG_V", 0.0)
    monkeypatch.setattr(W, "P_GLITCH", 0.0)
    ep = W.simulate_actual(4, np.random.default_rng(11), W.FAULTS["F0_nominal"])
    res = W.rollout_residuals(ep, 1)
    assert np.abs(res).max() < 1e-12


def test_slip_fault_starts_when_grip_limit_binds_and_mask_skips_two_ticks(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        W, "P_GLITCH", 0.0
    )  # 구조 확인용 — 글리치가 3틱 연속을 끊지 않게
    ep = W.simulate_actual(8, np.random.default_rng(232101), W.FAULTS["F4_slip"])
    first = ep["slip_first"]
    assert np.all(first >= W.T_ON) and np.all(first < W.TICKS)
    assert 76.0 <= float(first.mean()) <= 84.0
    res = W.rollout_residuals(ep, 1)
    # 원시 접촉 불일치(관측 − 예측)를 직접 계산해 3틱 연속 마스크와 정확히 같은지 본다
    cpred = np.array([1.0 if W.in_carry(t) else 0.0 for t in range(1, W.TICKS)])
    raw = ep["c_obs"][:, 1:] - cpred
    expected = np.zeros_like(raw)
    for t in range(2, raw.shape[1]):
        hit = (
            (raw[:, t] != 0.0)
            & (raw[:, t] == raw[:, t - 1])
            & (raw[:, t] == raw[:, t - 2])
        )
        expected[:, t] = np.where(hit, raw[:, t], 0.0)
    assert np.array_equal(res[:, :, 4], expected)
    assert (res[:, :, 4] <= 0.0).all()
    for i in range(8):
        kept = np.where(res[i, :, 4] != 0.0)[0]
        assert kept.size > 0
        # 마스크는 원시 불일치가 시작된 관측 시점(t0)보다 앞설 수 없고, 최소 2틱 뒤에야 켜진다
        assert kept[0] >= int(first[i]) - 1 + 2
        assert res[i, kept[0], 4] == -1.0


def test_nominal_contact_residual_is_silent_after_mask() -> None:
    ep = W.simulate_actual(32, np.random.default_rng(77), W.FAULTS["F0_nominal"])
    for H in (1, 8):
        res = W.rollout_residuals(ep, H)
        assert np.abs(res[:, :, 4]).max() == 0.0


def test_occlusion_freezes_observation_for_window(monkeypatch) -> None:
    monkeypatch.setattr(W, "SIG_P", 0.0)
    monkeypatch.setattr(W, "SIG_V", 0.0)
    monkeypatch.setattr(W, "P_GLITCH", 0.0)
    ep = W.simulate_actual(2, np.random.default_rng(3), W.FAULTS["F3_occlusion"])
    lo, hi = W.T_ON, W.T_ON + W.OCC_LEN
    frozen = ep["p_obs"][:, lo:hi]
    assert np.allclose(frozen, ep["p_obs"][:, lo - 1 : lo])
    # 창이 끝나면 관측이 다시 움직인다
    assert not np.allclose(ep["p_obs"][:, hi], ep["p_obs"][:, lo - 1])
    # 가림 시나리오에서도 접촉 플래그 불일치는 생기지 않는다(관측 지연일 뿐 접촉은 유지)
    res = W.rollout_residuals(ep, 1)
    assert np.abs(res[:, :, 4]).max() == 0.0


# ────────────────────────────── B. 백색화 · 통계량 · 검출기 ──────────────────────────────
def test_whitener_gives_expected_chi2_dof_on_calibration() -> None:
    cal = W.simulate_actual(600, np.random.default_rng(21), W.FAULTS["F0_nominal"])
    res = W.rollout_residuals(cal, 1)
    wh = W.fit_whitener(res)
    st = W.residual_stats(res, wh)
    # 접촉 성분은 명목 0 → 활성 4자유도
    assert st["d2"].mean() == pytest.approx(4.0, abs=0.25)
    assert st["d2"].std() == pytest.approx(np.sqrt(8.0), abs=0.25)
    z = st["z"]
    for k in (0, 1, 2, 3):
        assert z[:, :, k].mean() == pytest.approx(0.0, abs=0.01)
        assert z[:, :, k].std() == pytest.approx(1.0, abs=0.02)
    assert z[:, :, 4].std() == pytest.approx(0.0, abs=1e-9)
    assert wh["sd"][4] == pytest.approx(W.CONTACT_VAR_FLOOR**0.5)
    assert np.allclose(wh["mu"], 0.0, atol=1e-3)


def test_ewma_and_cusum_recursions_match_manual_loop() -> None:
    stat = np.array([[1.0, 9.0, 2.0, 8.0, 3.0], [4.0, 4.0, 4.0, 4.0, 4.0]])
    ew = W.detector_series(stat, "EWMA", 5.0)
    z = 5.0
    for t in range(stat.shape[1]):
        z = W.EWMA_LAMBDA * stat[0, t] + (1 - W.EWMA_LAMBDA) * z
        assert ew[0, t] == pytest.approx(z)
    cu = W.detector_series(stat, "CUSUM", 3.0)
    c = 0.0
    for t in range(stat.shape[1]):
        c = max(0.0, c + stat[0, t] - 3.0)
        assert cu[0, t] == pytest.approx(c)
    # CUSUM 은 비음수, EWMA 는 첫 틱에서 기준선(5.0)과 관측의 평균
    assert cu.min() >= 0.0
    assert ew[0, 0] == pytest.approx(0.2 * 1.0 + 0.8 * 5.0)
    assert W.detector_series(stat, "CHI2", 3.0) is stat


def test_quantile_threshold_and_first_alarm() -> None:
    rng = np.random.default_rng(0)
    maxima = rng.random(20000)
    for fpr in (0.01, 0.05, 0.10):
        thr = W.quantile_threshold(maxima, fpr)
        assert (maxima > thr).mean() == pytest.approx(fpr, abs=0.004)
    assert W.quantile_threshold(maxima, 0.01) > W.quantile_threshold(maxima, 0.10)
    series = np.array([[0.0, 0.0, 0.0], [1.0, 5.0, 2.0], [3.0, 3.0, 3.0]])
    idx = W.first_alarm(series, 2.5)
    assert idx.tolist() == [-1.0, 1.0, 0.0]


def test_horizon_amplifies_parametric_residual() -> None:
    cal = W.simulate_actual(500, np.random.default_rng(31), W.FAULTS["F0_nominal"])
    ep = W.simulate_actual(60, np.random.default_rng(32), W.FAULTS["F2_load"])
    means = []
    for H in (1, 2, 4, 8):
        res_cal = W.rollout_residuals(cal, H)
        wh = W.fit_whitener(res_cal)
        st = W.residual_stats(W.rollout_residuals(ep, H), wh)
        means.append(float(st["d2"][:, W.T_ON :].mean()))
    assert means == sorted(means) and means[3] > 2.0 * means[0]


def test_residual_signature_friction_velocity_and_slip_contact() -> None:
    cal = W.simulate_actual(500, np.random.default_rng(41), W.FAULTS["F0_nominal"])
    wh = {H: W.fit_whitener(W.rollout_residuals(cal, H)) for H in (1, 8)}
    fr = W.simulate_actual(60, np.random.default_rng(42), W.FAULTS["F1_friction"])
    sl = W.simulate_actual(60, np.random.default_rng(43), W.FAULTS["F4_slip"])
    st_fr1 = W.residual_stats(W.rollout_residuals(fr, 1), wh[1])["z"]
    st_fr8 = W.residual_stats(W.rollout_residuals(fr, 8), wh[8])["z"]
    st_sl1 = W.residual_stats(W.rollout_residuals(sl, 1), wh[1])["z"]
    # 마찰: 한 스텝은 미미, 8스텝은 속도 성분이 크다
    assert np.abs(st_fr1[:, :, 2]).mean() < 1.0
    assert np.abs(st_fr8[:, :, 2]).mean() > np.abs(st_fr8[:, :, 0]).mean()
    # 미끄럼: 접촉 성분이 압도적 (속도 성분보다 5배 이상)
    assert np.abs(st_sl1[:, :, 4]).mean() > 15.0
    assert np.abs(st_sl1[:, :, 4]).mean() > 5.0 * np.abs(st_sl1[:, :, 2]).mean()


# ────────────────────────────── C. gate23 — 기록된 실행과 변조 ──────────────────────────────
def test_gate23_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g23.evaluate(res)
    assert rep["green"], [
        (n, [c["label"] for c in g["checks"] if not c["ok"]])
        for n, g in rep["gates"].items()
        if not g["green"]
    ]
    assert rep["passed"] == rep["total"] == 44


def test_gate23_turns_red_when_calibration_is_broken() -> None:
    res = copy.deepcopy(_run_json())
    res["nominal_fpr"]["1"]["CHI2"]["fpr_pct"] = 3.0
    rep = g23.evaluate(res)
    assert not rep["gates"]["calibration"]["green"]
    assert not rep["green"]


def test_gate23_turns_red_when_one_step_blindness_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["detection"]["F1_friction"]["1"]["CHI2"]["det_rate_pct"] = 80.0
    rep = g23.evaluate(res)
    assert not rep["gates"]["detection"]["green"]


def test_gate23_turns_red_when_union_fpr_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["union"]["BONF_UNION"]["nominal_union_fpr_pct"] = (
        res["union"]["NAIVE_UNION"]["nominal_union_fpr_pct"] + 1.0
    )
    rep = g23.evaluate(res)
    assert not rep["gates"]["tradeoff"]["green"]


def test_gate23_turns_red_when_signature_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["dist_summary"]["F3_occlusion"]["8"]["abs_z_mean"][0] = 3.0
    rep = g23.evaluate(res)
    assert not rep["gates"]["residual_signature"]["green"]


def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    assert res["constants"]["horizons"] == [1, 2, 4, 8]
    assert res["constants"]["detectors"] == ["CHI2", "EWMA", "CUSUM", "DIAG"]
    assert set(res["detection"]) == {
        "F1_friction",
        "F2_load",
        "F3_occlusion",
        "F4_slip",
        "F5_wear",
    }
    assert res["samples"]["episodes_total"] == 12500
    assert res["onset_ref_mean"]["F4_slip"] == pytest.approx(80.57, abs=0.01)
