"""30편 — 재동결 전 최소 가시 시간 · 긴 창 기울기 추정 단위 테스트.

지키는 것:
  · 새 상수 — 1,600틱 창 160블록 · 후보 c 4..156 · T_CENTER_FROM_END_W 800.5 ·
    TH_TRACK 32.0 · TH_TRACK_W 30.0 · M 600 · QUIET_MIN 2 · CONFIRM_EV 2
  · seg_slope_wide 가 명시적 OLS 설계행렬과 일치 — c* · 기울기 · 절편 이동 · 직선
  · 1,600틱 창은 계단에 오염되지 않고(β₀ ≈ 0 · jump ≈ 2) 선형 드리프트를 되찾으며
    같은 스트림에서 표준오차가 800틱 창의 1/2.5 이하다
  · run_policy30 — 기준선 정책이 run_policy29 와 같고 · 단일 계단에서 최소 가시 가드는
    0체크 · gap 1,000 에서 흡수를 되살린다 · 창 뒤(gap 1,500)에서는 잠잠 · 결정론
  · 기록된 실행의 수치, gate30 이 34/34 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import calib_budget_attribution as D25
    from experiments.physical_ai import freeze_drift_est as F29
    from experiments.physical_ai import gate30 as g30
    from experiments.physical_ai import min_visible_track as F
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore
    from experiments.physical_ai import gate30 as g30  # type: ignore
    from experiments.physical_ai import min_visible_track as F  # type: ignore

ROOT = Path(__file__).resolve().parents[2]

_METRIC_KEYS = (
    "alarm_pct",
    "promotions_per_episode",
    "refusals_per_episode",
    "refreezes_per_episode",
    "unfreezes_per_episode",
    "freeze_pct",
    "duty_pct",
    "mean_age",
    "mean_freeze_len",
    "detect_200_pct",
    "median_delay",
    "late_alarm_pct",
    "frozen_pct",
    "freeze_delay_median",
    "post_refreeze_alarm_pct",
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day30/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — min_visible_track.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 긴 창 추정기 ────────────────────────
def test_constants_and_wide_basis() -> None:
    assert F.BLK_N == 160 and F.SPAN_W == 1600
    assert F.BLK_B == 80 and F.BLK_SPAN == 800
    assert F.C_GRID_W[0] == 4 and F.C_GRID_W[-1] == 156 and len(F.C_GRID_W) == 153
    assert F.TH_TRACK == 32.0 and F.TH_TRACK_W == 30.0
    assert F.M_VIS == 600 and F.QUIET_MIN == 2 and F.CONFIRM_EV == 2
    assert F.MVIS_SWEEP == (300, 450, 600, 750)
    assert F.T_CENTER_FROM_END_W == pytest.approx(800.5, abs=1e-9)
    assert F.Z_PER_X_W == pytest.approx(F._SXW * F.BLK_L * F.G_BLK)
    assert F.T_CENTER_FROM_END_W == pytest.approx(
        F.SPAN_W - ((F.BLK_N - 1) / 2.0 * F.BLK_L + F.BLK_L / 2.0 - 0.5)
    )
    # 계단 지시자는 평균 0 · 기울기 방향은 계단에 직교한다
    assert np.allclose(F._S0W.mean(axis=1), 0.0, atol=1e-10)
    assert np.allclose(F._XCW.mean(axis=1), 0.0, atol=1e-10)
    assert np.allclose((F._XCW * F._S0W).sum(axis=1), 0.0, atol=1e-8)
    assert np.allclose((F._XCW**2).sum(axis=1), F._NXCW, atol=1e-8)
    assert np.allclose((F._X_BW**2).mean(), 1.0, atol=1e-12)


def test_seg_slope_wide_matches_explicit_ols() -> None:
    rng = np.random.default_rng(42)
    n = 3
    T = 2500
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    z[:, 2200:, 0] += 2.0
    cs1, _ = D25.rolling_sums(z)
    t = 2400
    r = F.seg_slope_wide(cs1, t)
    U = F.blocks_wide(cs1, t)
    b = np.arange(F.BLK_N, dtype=float)
    sse_best, best = None, None
    for c in F.C_GRID_W:
        Z = np.stack([np.ones(F.BLK_N), F._X_BW, (b >= c).astype(float)], axis=1)
        B, *_ = np.linalg.lstsq(Z, U[0], rcond=None)
        e = U[0] - Z @ B
        s = float((e**2).sum())
        if sse_best is None or s < sse_best:
            sse_best, best = s, (c, B)
    c_ols, B_ols = best
    assert r["cstar"][0] == c_ols
    beta_x = r["beta"][0, 0] * F.Z_PER_X_W
    assert beta_x == pytest.approx(B_ols[1, 0], rel=1e-6)
    assert r["jump"][0, 0] == pytest.approx(B_ols[2, 0] / F.G_BLK, rel=1e-6)
    assert r["alpha_pre"][0, 0] == pytest.approx(B_ols[0, 0] / F.G_BLK, rel=1e-6)
    assert r["line_t"][0, 0] == pytest.approx(
        r["alpha_pre"][0, 0] + r["beta"][0, 0] * F.T_CENTER_FROM_END_W, rel=1e-9
    )
    assert r["jump_ev"].shape == (n,) and r["tstat"].shape == (n,)


def test_wide_step_does_not_contaminate_slope() -> None:
    rng = np.random.default_rng(7)
    n = 300
    T = 2500
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, 2200:, 0] += 2.0
    cs1, _ = D25.rolling_sums(z)
    r = F.seg_slope_wide(cs1, 2400)
    assert abs(float(np.median(r["beta"][:, 0]))) < 0.00015
    assert 1.8 < float(np.median(r["jump"][:, 0])) < 2.15
    assert float(np.median(r["jump_ev"])) > 2.0
    # c* 는 창 [800, 2400) 안의 계단 위치 (2200 → 블록 140 근처)
    assert 132 <= int(np.median(r["cstar"])) <= 152


def test_wide_recovers_drift_and_has_lower_se_than_short() -> None:
    rng = np.random.default_rng(11)
    n = 300
    T = 2500
    z0 = D25.gen_ar1(rng, n, T, F.PHI)
    z1 = z0.copy()
    z1[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    cs0, _ = D25.rolling_sums(z0)
    cs1, _ = D25.rolling_sums(z1)
    r0s, r0w = F29.seg_slope(cs0, 2400), F.seg_slope_wide(cs0, 2400)
    r1s, r1w = F29.seg_slope(cs1, 2400), F.seg_slope_wide(cs1, 2400)
    se_null_s = float(np.median(r0s["se"][:, 0]))
    se_null_w = float(np.median(r0w["se"][:, 0]))
    assert se_null_w <= se_null_s / 2.5
    assert abs(float(np.median(r0w["beta"][:, 0]))) < 0.00015
    assert float(np.median(r1w["beta"][:, 0])) == pytest.approx(0.002, abs=0.0001)
    assert float(np.median(r1w["jump"][:, 0])) == pytest.approx(0.0, abs=0.1)
    se_s = float(np.median(r1s["se"][:, 0]))
    se_w = float(np.median(r1w["se"][:, 0]))
    assert se_w <= se_s / 2.5
    assert se_w * 1200 <= 0.16  # 1,200틱 누적이 0.16σ 아래


def test_beta_plain_wide_matches_plain_regression() -> None:
    rng = np.random.default_rng(13)
    n = 4
    z = D25.gen_ar1(rng, n, 2500, F.PHI)
    cs1, _ = D25.rolling_sums(z)
    r = F.seg_slope_wide(cs1, 2400)
    U = F.blocks_wide(cs1, 2400)
    U0 = U - U.mean(axis=1, keepdims=True)
    bp = np.einsum("b,nbk->nk", F._X_BW, U0) / F.BLK_N / F.Z_PER_X_W
    assert np.allclose(r["beta_plain"], bp, rtol=1e-9, atol=1e-12)


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_run_policy30_baseline_equals_run_policy29() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 2200, F.PHI)
    z[:, 1000:, 0] += 2.5
    st = np.array([1000] * 8)
    for pol in ("CAUSE_K_F1200", "TRACK_SPLIT_F1200"):
        a = F.run_policy30(z, st, pol)
        b = F29.run_policy29(z, st, pol)
        for k in _METRIC_KEYS:
            assert a.get(k) == b.get(k), (pol, k)


def test_min_visible_guard_is_inert_on_single_step() -> None:
    z = D25.gen_ar1(np.random.default_rng(78), 12, 2600, F.PHI)
    z[:, 1000:, 0] += 2.0
    st = np.array([1000] * 12)
    sm = F.run_policy30(z, st, "SMOOTH_SPLIT_F1200")
    smv = F.run_policy30(z, st, "SMOOTH_MV600_F1200")
    assert smv["alarm_pct"] == sm["alarm_pct"]
    assert smv["defer_checks_per_episode"] == 0.0
    assert smv["late_alarm_pct"] == sm["late_alarm_pct"]
    assert smv["gate_on_checks_pct"] <= 5.0


def test_min_visible_guard_restores_before_window_step() -> None:
    # gap 1,000틱 — 두 번째 계단이 재동결 창 앞에 든다. 29편은 흡수, M 600 은 되살린다.
    rng = np.random.default_rng(2)
    n = 16
    z, step_t, _, step2_t = F29.loop_stream29("step_two_g1000", rng, n)
    plain = F.run_policy30(z, step_t, "SMOOTH_SPLIT_F1200", None, step2_t)
    guard = F.run_policy30(z, step_t, "SMOOTH_MV600_F1200", None, step2_t)
    assert plain["before_window_pct"] == 100.0
    assert plain["late2_alarm_pct"] < 1.0
    assert plain["step2_visible_median"] < 300.0
    assert guard["step2_visible_median"] >= 600.0
    assert guard["late2_alarm_pct"] > 20.0
    assert guard["defer_checks_per_episode"] > 0.0
    assert guard["detect2_200_pct"] == 100.0


def test_min_visible_guard_is_quiet_when_step_is_after_window() -> None:
    rng = np.random.default_rng(3)
    n = 16
    z, step_t, _, step2_t = F29.loop_stream29("step_two_g1500", rng, n)
    sm = F.run_policy30(z, step_t, "SMOOTH_SPLIT_F1200", None, step2_t)
    smv = F.run_policy30(z, step_t, "SMOOTH_MV600_F1200", None, step2_t)
    assert smv["defer_checks_per_episode"] <= 2.0
    assert abs(smv["alarm_pct"] - sm["alarm_pct"]) <= 0.15
    assert smv["late2_alarm_pct"] >= 4.5


def test_run_policy30_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, F.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    a = F.run_policy30(z, st, "SMOOTH_MV600_F1200")
    b = F.run_policy30(z, st, "SMOOTH_MV600_F1200")
    assert a == b


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["blk_n"] == 160 and c["span_w"] == 1600
    assert c["c_grid"] == [4, 156] and c["n_c_grid"] == 153
    assert c["th_track"] == 32.0 and c["th_track_w"] == 30.0
    assert c["m_vis"] == 600 and c["quiet_min"] == 2 and c["confirm_ev"] == 2
    assert c["mvis_sweep"] == [300, 450, 600, 750]
    assert c["boundary_gaps"] == [900, 1000, 1100, 1200, 1300, 1400, 1500]
    assert c["sweep_gaps"] == [900, 1000, 1100, 1200]
    assert res["seeds"]["base"] == 291001
    assert res["samples"]["slope"] == 13600 and res["samples"]["slope_streams"] == 6800
    assert res["samples"]["loop_ticks"] == 11040000
    assert res["samples"]["boundary_ticks"] == 7728000
    assert res["samples"]["sweep_ticks"] == 5520000
    assert len(res["slope"]["scenarios"]) == 8
    assert len(res["loop"]["rows"]) == 5 * 8
    assert res["loop"]["policies"] == [
        "CAUSE_K_F1200",
        "TRACK_SPLIT_F1200",
        "SMOOTH_SPLIT_F1200",
        "MV600_F1200",
        "SMOOTH_MV600_F1200",
    ]
    assert len(res["boundary"]["rows"]) == 4 * 7
    assert len(res["sweep"]["rows"]) == 5 * 4
    assert res["gate_probe"]["n"] == 2820
    assert res["runtime_s"] > 0


def test_recorded_smooth_claims() -> None:
    res = _run_json()
    cal = res["slope"]["calibration"]
    assert cal["short"]["n"] == 2000 and cal["short"]["q995"] == 31.83
    assert cal["short"]["threshold"] == 32.0 and cal["short"]["fp_pct"] <= 0.6
    assert cal["wide"]["n"] == 2000 and cal["wide"]["q995"] == 29.26
    assert cal["wide"]["threshold"] == 30.0 and cal["wide"]["fp_pct"] <= 0.5
    sc = res["slope"]["scenarios"]
    assert sc["drift_002"]["short"]["se_median"] == 0.00031
    assert sc["drift_002"]["wide"]["se_median"] == 0.0001
    assert sc["drift_002"]["wide"]["accum_1200"] == 0.126
    assert sc["step_2"]["wide"]["se_median"] == 0.00008
    assert sc["drift_002"]["wide"]["beta0_median"] == 0.002
    assert sc["d002_step2"]["wide"]["beta0_median"] == 0.00201
    assert sc["step_2"]["wide"]["gate_on_pct"] <= 0.5
    assert sc["drift_001"]["short"]["gate_on_pct"] == 37.7
    assert sc["drift_001"]["wide"]["gate_on_pct"] == 100.0
    gp = res["gate_probe"]
    assert gp["short_gate_pct"] == 0.32 and gp["wide_gate_pct"] == 36.24


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    t29 = rows[(1000, "TRACK_SPLIT_F1200")]
    mv = rows[(1000, "SMOOTH_MV600_F1200")]
    assert t29["late2_alarm_pct"] == 0.1667 and t29["step2_visible_median"] == 234.0
    assert mv["late2_alarm_pct"] == 64.65 and mv["step2_visible_median"] == 643.0
    assert mv["alarm_pct"] == 10.3554 and mv["defer_checks_per_episode"] == 16.18
    assert rows[(1100, "SMOOTH_SPLIT_F1200")]["split_refreezes_per_episode"] == 1.0
    assert rows[(1100, "SMOOTH_SPLIT_F1200")]["late2_alarm_pct"] == 4.2556
    assert rows[(900, "SMOOTH_MV600_F1200")]["late2_alarm_pct"] == 66.45
    assert rows[(1300, "SMOOTH_SPLIT_F1200")]["after_refreeze_pct"] == 100.0
    assert rows[(1300, "SMOOTH_SPLIT_F1200")]["split_refreezes_per_episode"] == 0.0
    assert rows[(1400, "SMOOTH_SPLIT_F1200")]["detect2_200_pct"] == 98.33


def test_recorded_sweep_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["mvis"]): x for x in res["sweep"]["rows"]}
    assert rows[(1000, 0)]["late2_alarm_pct"] == 0.1667
    assert rows[(1000, 300)]["late2_alarm_pct"] == 10.0722
    assert rows[(1000, 450)]["late2_alarm_pct"] == 42.5889
    assert rows[(1000, 600)]["late2_alarm_pct"] == 64.65
    assert rows[(1000, 750)]["late2_alarm_pct"] == 64.9444
    assert rows[(1000, 600)]["alarm_pct"] == 10.3554
    assert rows[(1000, 750)]["alarm_pct"] == 12.4043
    assert rows[(1100, 750)]["alarm_pct"] == pytest.approx(4.2279, abs=1e-9)
    assert rows[(1100, 0)]["alarm_pct"] == 4.2159


def test_recorded_loop_claims() -> None:
    res = _run_json()
    rows = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    assert rows[("null", "SMOOTH_MV600_F1200")]["alarm_pct"] == 0.1355
    assert rows[("drift_step", "CAUSE_K_F1200")]["alarm_pct"] == 13.7565
    assert rows[("drift_step", "TRACK_SPLIT_F1200")]["alarm_pct"] == 1.2457
    assert rows[("drift_step", "SMOOTH_SPLIT_F1200")]["alarm_pct"] == 1.3822
    assert rows[("drift_step", "TRACK_SPLIT_F1200")]["freeze_alarm_pct"] == 3.8167
    assert rows[("drift_step", "SMOOTH_SPLIT_F1200")]["freeze_alarm_pct"] == 4.3403
    assert rows[("step", "CAUSE_K_F1200")]["alarm_pct"] == 1.3333
    assert rows[("step", "SMOOTH_SPLIT_F1200")]["alarm_pct"] == 1.3264
    assert (
        rows[("step", "SMOOTH_MV600_F1200")]["alarm_pct"]
        == rows[("step", "SMOOTH_SPLIT_F1200")]["alarm_pct"]
    )
    assert rows[("step", "SMOOTH_MV600_F1200")]["defer_checks_per_episode"] == 0.0
    assert rows[("step_two", "SMOOTH_MV600_F1200")]["alarm_pct"] == 2.6065
    assert rows[("drift_002", "TRACK_SPLIT_F1200")]["alarm_pct"] == 0.2391


def test_gate30_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g30.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 34


def test_gate30_turns_red_when_smooth_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["slope"]["calibration"]["wide"]["q995"] = 31.83
    rep = g30.evaluate(res)
    assert not rep["sections"]["smooth"]["green"] and not rep["green"]


def test_gate30_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1000 and row["policy"] == "SMOOTH_MV600_F1200":
            row["late2_alarm_pct"] = 0.2
    rep = g30.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]


def test_gate30_turns_red_when_sweep_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["sweep"]["rows"]:
        if row["gap"] == 1000 and row["mvis"] == 600:
            row["late2_alarm_pct"] = 0.2
    rep = g30.evaluate(res)
    assert not rep["sections"]["sweep"]["green"] and not rep["green"]


def test_gate30_turns_red_when_loop_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "drift_step" and row["policy"] == "SMOOTH_SPLIT_F1200":
            row["alarm_pct"] = 1.2457
    rep = g30.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]
