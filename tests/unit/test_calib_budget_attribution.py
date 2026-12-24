"""25편 — 온라인 캘리브레이션 예산(W·K) · MYT 성분별 귀인 게이트 단위 테스트.

지키는 것:
  · χ²₆ 분위수(22.4577 · 5.3481)와 F 분위수(불완전 베타) 왕복 정확도, χ²₁ Bonferroni 임계 14.17
  · R 상관행렬 양정치 · 그룹 배정(위치·속도·토크·접촉)
  · AR(1) 생성기 한계 분산 1 · lag-1 φ · 성분 상관 R
  · d² 평균 = 6 (χ²₆) · rolling_sums/window_estimate 가 직접 계산(평균·표본공분산 ddof=1)과 일치
  · MYT 조건부 기여: 귀무에서 χ²₁(평균 1) · 토크 +3σ 면 조건부 토크 ≈19 > 접촉 ≈9.3 로 argmax 가 토크를 짚는다
  · MYT 직교 분해: 항의 합 = d², 귀무에서 각 항 평균 1 — 순서 의존이라 귀인은 순서무관 조건부가 더 안정적
  · 그룹 조건부 = d²_all − T²_{−G} 가법성
  · attribute(): 상관 구조에서도 이동 성분의 그룹을 짚는다
  · run_episodes(): 알람 시 동결 가드가 재적합을 한 주기 미루고 알람을 이어 간다
  · gate25 가 기록된 실행에서 38/38 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import calib_budget_attribution as W
    from experiments.physical_ai import gate25 as g25
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as W  # type: ignore
    from experiments.physical_ai import gate25 as g25  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day25/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — calib_budget_attribution.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 분포 · 상수 ──────────────────────────────
def test_chi2_even_quantiles_match_closed_form() -> None:
    assert W.chi2_even_quantile(0.999, 6) == pytest.approx(22.4577, abs=1e-3)
    assert W.chi2_even_quantile(0.5, 6) == pytest.approx(5.3481, abs=1e-3)
    # df=2: e^{-x/2}=0.001 → x = 2 ln 1000
    assert W.chi2_even_quantile(0.999, 2) == pytest.approx(2 * np.log(1000), abs=1e-6)
    assert W.CHI2_Q999 == pytest.approx(22.4577, abs=1e-3)
    assert W.CHI2_MEDIAN == pytest.approx(5.3481, abs=1e-3)
    # 생존함수 단조 감소
    assert W.chi2_even_sf(10.0, 6) > W.chi2_even_sf(20.0, 6) > W.chi2_even_sf(30.0, 6)


def test_f_quantile_cdf_roundtrip_and_monotone() -> None:
    for d2 in (44, 94, 194, 394):
        x = W.f_quantile(0.999, 6, d2)
        assert W.f_cdf(x, 6, d2) == pytest.approx(0.999, abs=1e-6)
    # F 보정 임계값 c(W) = 6(W−1)/(W−6)·F(6,W−6) — W 가 클수록 χ²₆ 22.458 로 수렴하는 단조 감소
    cs = [
        6 * (w - 1) / (w - 6) * W.f_quantile(0.999, 6, w - 6)
        for w in (50, 100, 200, 400, 800, 1600)
    ]
    assert all(cs[i] > cs[i + 1] for i in range(5))
    assert cs[0] > 25.0 and cs[-1] < 22.9 and cs[-1] > 22.4577


def test_chi1_bonferroni_threshold() -> None:
    assert W.CHI1_BONF == pytest.approx(14.1739, abs=1e-2)
    assert W.chi1_quantile(0.5) == pytest.approx(0.4549, abs=1e-3)
    # P(Z² > x) = 2(1−Φ(√x)) — 정규분포로 검산
    z = np.sqrt(W.CHI1_BONF)
    assert 2 * (1 - W.norm_cdf(z)) == pytest.approx(W.COND_ALPHA, rel=1e-6)


def test_r_corr_positive_definite_and_groups() -> None:
    eig = np.linalg.eigvalsh(W.R_CORR)
    assert eig.min() > 0.25 and eig.max() == pytest.approx(1.8806, abs=1e-3)
    assert np.allclose(W.R_CORR, W.R_CORR.T) and np.allclose(np.diag(W.R_CORR), 1.0)
    covered = sorted(i for g in W.GROUP_IDS for i in W.GROUPS[g])
    assert covered == list(range(W.D))
    assert [W.COMP_GROUP[i] for i in range(W.D)] == [
        "POS",
        "POS",
        "VEL",
        "VEL",
        "TOR",
        "CON",
    ]
    assert W.R_CORR[4, 5] == pytest.approx(-0.60)


# ────────────────────────────── B. 스트림 · 통계량 ──────────────────────────────
def test_gen_ar1_marginal_variance_lag_and_cross_correlation() -> None:
    z = W.gen_ar1(np.random.default_rng(11), 800, 200, 0.6)
    assert z.shape == (800, 200, 6)
    assert float(z.var()) == pytest.approx(1.0, abs=0.02)
    lag1 = float((z[:, 1:] * z[:, :-1]).sum() / (z[:, :-1] ** 2).sum())
    assert lag1 == pytest.approx(0.6, abs=0.02)
    # 성분 상관이 R 을 따른다 (px–vx 0.50, torque–contact −0.60)
    assert float(
        np.corrcoef(z[..., 0].ravel(), z[..., 2].ravel())[0, 1]
    ) == pytest.approx(0.50, abs=0.02)
    assert float(
        np.corrcoef(z[..., 4].ravel(), z[..., 5].ravel())[0, 1]
    ) == pytest.approx(-0.60, abs=0.02)


def test_d2_with_true_cov_mean_is_chi2_six() -> None:
    z = W.gen_ar1(np.random.default_rng(12), 400, 200, 0.3)
    d2 = W.d2_with_true_cov(z)
    assert float(d2.mean()) == pytest.approx(6.0, abs=0.15)
    assert float(d2.var()) == pytest.approx(12.0, abs=1.0)


def test_rolling_sums_and_window_estimate_match_direct() -> None:
    r = (
        np.random.default_rng(13).standard_normal((4, 80, 6))
        @ np.linalg.cholesky(W.R_CORR).T
    )
    cs1, cs2 = W.rolling_sums(r)
    t, Wn = 60, 25
    m, inv = W.window_estimate(cs1, cs2, t, Wn)
    win = r[:, t - Wn : t, :]
    m_direct = win.mean(axis=1)
    S_direct = np.stack([np.cov(win[i].T, ddof=1) for i in range(r.shape[0])])
    assert np.allclose(m, m_direct)
    assert np.allclose(inv, np.linalg.inv(S_direct), atol=1e-8)
    # 누적합 항등식: cs1[:, t] − cs1[:, t−W] = 창 합
    assert np.allclose(cs1[:, t] - cs1[:, t - Wn], win.sum(axis=1))


def test_myt_conditional_terms_are_chi2_one_under_null() -> None:
    rng = np.random.default_rng(14)
    z = rng.standard_normal((40000, 6)) @ np.linalg.cholesky(W.R_CORR).T
    cond = W.myt_conditional_terms(z)
    assert cond.shape == z.shape
    for j in range(6):
        assert float(cond[:, j].mean()) == pytest.approx(1.0, abs=0.04)  # χ²₁ 평균 1
    # 독립(R=I)이면 조건부 기여는 z_j² 그대로
    zi = rng.standard_normal((10, 6))
    assert np.allclose(W.myt_conditional_terms(zi, np.eye(6)), zi**2)


def test_myt_conditional_terms_pick_torque_under_contact_coupling() -> None:
    rng = np.random.default_rng(15)
    z = rng.standard_normal((4000, 6)) @ np.linalg.cholesky(W.R_CORR).T
    z[:, 4] += 3.0  # 토크만 +3σ — 표준화 좌표에서 다른 성분의 주변 z² 평균은 1 그대로
    cond = W.myt_conditional_terms(z)
    assert float((z[:, 4] ** 2).mean()) == pytest.approx(10.0, abs=0.3)
    assert float((z[:, 5] ** 2).mean()) == pytest.approx(1.0, abs=0.15)
    # 조건부(전체 조건)에서는 토크 ≈ 19 가 접촉 ≈ 9.3 을 압도 — 상관(−0.6)으로 예측이 −1.8 어긋나 접촉 항도 오르지만 절반이다
    assert float(cond[:, 4].mean()) == pytest.approx(19.0, abs=1.0)
    assert float(cond[:, 5].mean()) == pytest.approx(9.3, abs=0.7)
    assert float((np.argmax(cond, axis=1) == 4).mean()) > 0.90


def test_myt_ordered_terms_sum_to_d2_and_depend_on_order() -> None:
    rng = np.random.default_rng(17)
    z = rng.standard_normal((2000, 6)) @ np.linalg.cholesky(W.R_CORR).T
    ordt = W.myt_ordered_terms(z)
    assert np.allclose(ordt.sum(axis=1), W.d2_with_true_cov(z))
    for j in range(6):
        assert float(ordt[:, j].mean()) == pytest.approx(1.0, abs=0.15)  # 귀무에서 χ²₁
    # 접촉(마지막) 이동은 자기 항이 대부분을 차지하지만, 토크(5번째) 이동은 뒤의 접촉 항으로도 샌다
    zc = z.copy()
    zc[:, 5] += 3.0
    oc = W.myt_ordered_terms(zc)
    assert float(oc[:, 5].mean()) > float(oc[:, 4].mean()) * 3
    zt = z.copy()
    zt[:, 4] += 3.0
    ot = W.myt_ordered_terms(zt)
    assert (
        float(ot[:, 5].mean()) > 5.0
    )  # 뒤따르는 접촉 항이 토크 이동의 예측 불일치를 받는다


def test_group_conditional_scores_add_up_to_d2() -> None:
    rng = np.random.default_rng(16)
    z = rng.standard_normal((200, 6)) @ np.linalg.cholesky(W.R_CORR).T
    dall = W.d2_with_true_cov(z)
    gc = W.group_conditional_scores(z)
    for g in W.GROUP_IDS:
        rest = [k for k in range(6) if k not in W.GROUPS[g]]
        sub = W.R_CORR[np.ix_(rest, rest)]
        dr = np.einsum("ni,ij,nj->n", z[:, rest], np.linalg.inv(sub), z[:, rest])
        assert np.allclose(gc[g], dall - dr)
        assert float(gc[g].mean()) == pytest.approx(len(W.GROUPS[g]), abs=0.15)
    gm = W.group_marginal_scores(z)
    assert float(gm["POS"].mean()) == pytest.approx(2.0, abs=0.15)


def test_attribute_points_to_shifted_group() -> None:
    for fam in ("POS", "VEL", "TOR", "CON"):
        z = np.zeros((1, 6))
        z[0] += W.fault_vector(fam, 5.0)
        a = W.attribute(z[0])
        assert a["marginal_var"] == fam and a["marginal_group"] == fam
        assert a["myt_cond_var"] == fam and a["myt_cond_group"] == fam
        assert a["top_cond_value"] > 20.0
    with pytest.raises(ValueError):
        W.fault_vector("NOPE", 1.0)
    assert W.fault_vector("POS", 2.0).tolist() == [2.0, 0, 0, 0, 0, 0]


def test_run_episodes_guard_delays_refit_one_cycle() -> None:
    # 결정론적 스트림: 0 이다가 틱 250~299 만 px 에 +25 — 가드는 재적합을 한 주기 미뤄 알람을 25틱 더 잇는다
    r = np.random.default_rng(24).standard_normal((2, 400, 6))
    r[:, 250:300, 0] += 25.0
    thr = W.CHI2_Q999
    res_g = W.run_episodes(r, 50, 25, thr, guard=True)
    res_n = W.run_episodes(r, 50, 25, thr, guard=False)
    assert res_g["alarms"][:, 250:275].all() and res_n["alarms"][:, 250:275].all()
    # 가드 없음: t=275 재적합이 창 [225,275) 의 절반(+25)을 삼켜 평균이 12.5 로 뛰고 d² 가 25²/1 대비 비교 —
    # 알람이 곧바로 꺼진다. 가드: t=275 재적합을 건너뛰어 275~299 도 알람.
    assert not res_n["alarms"][:, 276:300].any()
    assert res_g["alarms"][:, 276:299].all()
    # 고장이 없는 앞 구간에는 알람이 없다
    assert not res_g["alarms"][:, :250].any() and not res_n["alarms"][:, :250].any()


# ────────────────────────────── C. gate25 — 기록된 실행과 변조 ──────────────────────────────
def test_gate25_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g25.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 39


def test_gate25_turns_red_when_window_tail_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["window_tail"]["25"]["fpr_chi2_pct"] = 0.1
    rep = g25.evaluate(res)
    assert not rep["sections"]["window_tail"]["green"] and not rep["green"]


def test_gate25_turns_red_when_drift_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["drift"]["rows"]:
        if row["scenario"] == "scale_drift" and row["W"] == 50 and row["K"] == 25:
            row["alarm_ticks_pct"] = 5.0
    rep = g25.evaluate(res)
    assert not rep["sections"]["drift"]["green"] and not rep["green"]


def test_gate25_turns_red_when_guard_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["drift"]["rows"]:
        if (
            row["scenario"] == "step_fault"
            and row["W"] == 200
            and row["K"] == 100
            and not row["guard"]
        ):
            row["late_alarm_pct"] = 5.0
    rep = g25.evaluate(res)
    assert not rep["sections"]["step_guard"]["green"] and not rep["green"]


def test_gate25_turns_red_when_attribution_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["attribution"]["amps"]["3.0"]["overall_accuracy_pct"]["myt_cond_var"] = 80.0
    rep = g25.evaluate(res)
    assert not rep["sections"]["attribution"]["green"] and not rep["green"]


def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    assert res["constants"]["D"] == 6 and res["constants"]["phi"] == 0.3
    assert res["constants"]["groups"] == ["POS", "VEL", "TOR", "CON"]
    assert res["constants"]["components"] == [
        "pos_x",
        "pos_y",
        "vel_x",
        "vel_y",
        "torque",
        "contact",
    ]
    assert set(res["window_tail"]) == {"25", "50", "100", "200", "400", "800", "1600"}
    assert res["samples"]["window_tail"] == 352500
    assert res["samples"]["drift_episodes"] == 15000
    assert res["samples"]["attribution_episodes"] == 20000
    assert set(res["attribution"]["amps"]) == {"3.0", "2.0"}
    assert len(res["drift"]["rows"]) == 75  # (4시나리오×15칸) + step 가드 없음 15칸
    assert res["determinism"]["d2_mean_16x120"] == pytest.approx(5.9607, abs=0.01)
