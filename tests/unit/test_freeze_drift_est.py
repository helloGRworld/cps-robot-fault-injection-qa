"""29편 — 동결 중 드리프트 성분 분리 추정 · 분할 재동결 단위 테스트.

지키는 것:
  · 새 상수 — TH_TRACK 32 · TH_JUMP 1.5 · TH_SPLIT 31 · C_GRID 4..76 · T_CENTER_FROM_END 400.5
  · 평행선 회귀(seg_slope)가 명시적 OLS 설계행렬과 일치 — c* · 기울기 · 절편 이동 · 변화점 앞 직선
  · 계단은 기울기를 오염시키지 않는다(반면 3W 차분 naive_track 은 계단/600 꼴로 읽고 현재 수준이 흡수)
  · 선형 드리프트의 기울기 회복 · 변화점 앞 직선의 시각 정렬(T_CENTER_FROM_END)
  · split_stat 최댓값 경계 c* · 큰 계단에서 경계 일치 · 선형 드리프트 창에서 오탐 낮음
  · run_policy29 — 기준선 정책이 run_policy28 과 같고 · 게이트 꺼짐(순수 계단) · 추적이 드리프트 위 계단
    알람을 줄인다 · 분할 가드가 겹침 경계에서 두 번째 계단 가시성을 되살린다 · 결정론
  · 기록된 실행의 수치, gate29 가 31/31 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import freeze_drift_est as F
    from experiments.physical_ai import gate29 as g29
    from experiments.physical_ai import compound_refreeze as C28
    from experiments.physical_ai import calib_budget_attribution as D25
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import freeze_drift_est as F  # type: ignore
    from experiments.physical_ai import gate29 as g29  # type: ignore
    from experiments.physical_ai import compound_refreeze as C28  # type: ignore
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore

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
    cand = ROOT / "reports/physical-ai-day29/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — freeze_drift_est.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 추정기 ──────────────────────────────
def test_constants_and_orthogonal_basis() -> None:
    assert F.W0 == 200 and F.V0 == 100 and F.L0 == 300
    assert F.THR == pytest.approx(24.1625, abs=1e-3)
    assert F.TH_TRACK == 32.0 and F.TH_JUMP == 1.5 and F.TH_SPLIT == 31.0
    assert F.C_GRID[0] == 4 and F.C_GRID[-1] == 76 and len(F.C_GRID) == 73
    assert F.SPLIT_GRID[0] == 4 and F.SPLIT_GRID[-1] == 16 and F.SPLIT_BLOCKS == 20
    assert F.T_CENTER_FROM_END == pytest.approx(400.5, abs=1e-9)
    assert F.Z_PER_X == pytest.approx(F._SX * F.BLK_L * F.G_BLK)
    # s0 는 평균 0 · XC 는 [1, s0] 에 직교한다
    assert np.allclose(F._S0.mean(axis=1), 0.0, atol=1e-10)
    assert np.allclose(F._XC.mean(axis=1), 0.0, atol=1e-10)
    assert np.allclose((F._XC * F._S0).sum(axis=1), 0.0, atol=1e-9)
    assert np.allclose((F._XC**2).sum(axis=1), F._NXC, atol=1e-9)


def test_seg_slope_matches_explicit_ols() -> None:
    rng = np.random.default_rng(42)
    n = 3
    T = 1500
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    z[:, 1250:, 0] += 2.0
    cs1, _ = D25.rolling_sums(z)
    t = 1300
    r = F.seg_slope(cs1, t)
    U = C28._blocks(cs1, t)
    b = np.arange(F.BLK_B, dtype=float)
    sse_best, best = None, None
    for c in F.C_GRID:
        Z = np.stack([np.ones(F.BLK_B), F.X_BLK, (b >= c).astype(float)], axis=1)
        B, *_ = np.linalg.lstsq(Z, U[0], rcond=None)
        e = U[0] - Z @ B
        s = float((e**2).sum())
        if sse_best is None or s < sse_best:
            sse_best, best = s, (c, B)
    c_ols, B_ols = best
    assert r["cstar"][0] == c_ols
    # OLS 설계 [1, x, 1[b≥c]] 의 계수: [변화점 앞 절편, x-기울기, 절편 이동]
    beta_x = r["beta"][0, 0] * F.Z_PER_X
    assert beta_x == pytest.approx(B_ols[1, 0], rel=1e-6)
    assert r["jump"][0, 0] == pytest.approx(B_ols[2, 0] / F.G_BLK, rel=1e-6)
    assert r["alpha_pre"][0, 0] == pytest.approx(B_ols[0, 0] / F.G_BLK, rel=1e-6)
    assert r["line_t"][0, 0] == pytest.approx(
        (r["alpha_pre"][0, 0] + r["beta"][0, 0] * F.T_CENTER_FROM_END), rel=1e-9
    )
    assert r["jump_ev"].shape == (n,) and r["tstat"].shape == (n,)


def test_step_does_not_contaminate_slope_but_naive_does() -> None:
    rng = np.random.default_rng(7)
    n = 400
    T = 1500
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, 1100:, 0] += 2.0
    cs1, _ = D25.rolling_sums(z)
    r = F.seg_slope(cs1, 1300)
    nv, lvl = F.naive_track(cs1, 1300)
    # 평행선 회귀: 기울기는 0 근처, 절편 이동은 계단 2σ
    assert abs(float(np.median(r["beta"][:, 0]))) < 0.0003
    assert 1.7 < float(np.median(r["jump"][:, 0])) < 2.2
    assert float(np.median(r["jump_ev"])) > 2.0
    # 3W 차분은 계단이 들어온 몫을 기울기로 읽고(계단 2σ/600 = 0.0033) 현재 수준도 끌어올린다
    assert float(np.median(nv[:, 0])) == pytest.approx(2.0 / 600.0, abs=0.0004)
    assert float(np.median(lvl[:, 0])) == pytest.approx(2.33, abs=0.25)


def test_seg_slope_recovers_drift_and_ignores_multivariate_drift_sign() -> None:
    rng = np.random.default_rng(11)
    n = 200
    T = 1500
    z0 = D25.gen_ar1(rng, n, T, F.PHI)
    z1 = z0.copy()
    z1[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    cs0, _ = D25.rolling_sums(z0)
    cs1, _ = D25.rolling_sums(z1)
    r0 = F.seg_slope(cs0, 1300)
    r1 = F.seg_slope(cs1, 1300)
    assert abs(float(np.median(r0["beta"][:, 0]))) < 0.0003
    assert float(np.median(r1["beta"][:, 0])) == pytest.approx(0.002, abs=0.00015)
    assert float(np.median(r1["jump"][:, 0])) == pytest.approx(0.0, abs=0.1)
    # 드리프트는 계단 증거(jump_ev)를 만들지 않는다
    assert float(np.median(r1["jump_ev"])) < 1.5
    # 변화점 앞 직선은 창 끝 − 400.5틱(블록 39.5 중심)이 x=0 이다
    assert F.T_CENTER_FROM_END + (
        F.BLK_B - 1
    ) / 2.0 * F.BLK_L + F.BLK_L / 2.0 - 0.5 == pytest.approx(F.BLK_SPAN)


def test_beta_plain_matches_plain_regression() -> None:
    rng = np.random.default_rng(13)
    n = 4
    z = D25.gen_ar1(rng, n, 1400, F.PHI)
    cs1, _ = D25.rolling_sums(z)
    r = F.seg_slope(cs1, 1300)
    U = C28._blocks(cs1, 1300)
    U0 = U - U.mean(axis=1, keepdims=True)
    bp = np.einsum("b,nbk->nk", F.X_BLK, U0) / F.BLK_B / F.Z_PER_X
    assert np.allclose(r["beta_plain"], bp, rtol=1e-9, atol=1e-12)


def test_split_stat_detects_step_position_and_ignores_drift() -> None:
    rng = np.random.default_rng(17)
    n = 200
    T = 1400
    t = 1250
    z = D25.gen_ar1(rng, n, T, F.PHI)
    for i in range(n):
        z[i, (t - F.W0) + 10 * F.BLK_L :, 0] += 2.5  # 창 시작 뒤 10블록
    cs1, _ = D25.rolling_sums(z)
    Tm, cb = F.split_stat(cs1, np.full(n, t))
    assert float(np.mean(Tm >= F.TH_SPLIT)) >= 0.95
    assert int(np.median(cb)) == 10
    # 선형 드리프트만 있는 창에서는 문턱이 거의 안 켜진다
    zd = D25.gen_ar1(np.random.default_rng(18), n, T, F.PHI)
    zd[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    csd, _ = D25.rolling_sums(zd)
    Td, _ = F.split_stat(csd, np.full(n, t))
    assert float(np.mean(Td >= F.TH_SPLIT)) <= 0.05


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_run_policy29_baseline_equals_run_policy28() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 2200, F.PHI)
    z[:, 1000:, 0] += 2.5
    st = np.array([1000] * 8)
    a = F.run_policy29(z, st, "CAUSE_K_F1200")
    b = C28.run_policy28(z, st, "CAUSE_K_F1200")
    for k in _METRIC_KEYS:
        assert a.get(k) == b.get(k), k


def test_run_policy29_gated_tracking_stays_off_on_pure_step() -> None:
    z = D25.gen_ar1(np.random.default_rng(78), 8, 2000, F.PHI)
    z[:, 900:, 0] += 2.5
    st = np.array([900] * 8)
    base = F.run_policy29(z, st, "CAUSE_K_F1200")
    trk = F.run_policy29(z, st, "TRACK_F1200")
    assert trk["gate_on_checks_pct"] <= 5.0 and trk["track_share_pct"] <= 10.0
    assert trk["late_alarm_pct"] == base["late_alarm_pct"]
    assert abs(trk["alarm_pct"] - base["alarm_pct"]) < 0.6
    # 게이트 없이 항상 추적하면 잡음 기울기가 들어온다
    ng = F.run_policy29(z, st, "TRACK_NG_F1200")
    assert ng["track_share_pct"] == 100.0


def test_run_policy29_tracking_removes_drift_inflation_but_naive_absorbs_step() -> None:
    rng = np.random.default_rng(79)
    n = 8
    T = 4800
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    t0 = 2300
    z[:, t0:, 0] += 2.0
    st = np.array([t0] * n)
    base = F.run_policy29(z, st, "CAUSE_K_F1200")
    trk = F.run_policy29(z, st, "TRACK_F1200")
    naive = F.run_policy29(z, st, "NAIVE_F1200")
    assert base["freeze_pct"] > 10.0 and trk["freeze_pct"] > 10.0
    assert trk["late_alarm_pct"] < 0.4 * base["late_alarm_pct"]
    assert trk["alarm_pct"] < 0.5 * base["alarm_pct"]
    assert trk["refreezes_per_episode"] >= 0.5
    # 3W 차분은 계단을 먹어 동결이 일찍 풀린다
    assert naive["unfreezes_per_episode"] > trk["unfreezes_per_episode"]


def test_run_policy29_split_guard_restores_second_step_visibility() -> None:
    # gap 1,100틱 — 2차 계단이 재동결 창 안에 든다. 가드 없으면 흡수, 가드 있으면 가시성 회복
    rng = np.random.default_rng(701)
    n = 16
    z, step_t, _, step2_t = F.loop_stream29("step_two_g1100", rng, n)
    plain = F.run_policy29(z, step_t, "TRACK_F1200", None, step2_t)
    split = F.run_policy29(z, step_t, "TRACK_SPLIT_F1200", None, step2_t)
    assert plain["overlap_pct"] == 100.0
    assert plain["late2_alarm_pct"] < 0.5
    assert split["split_refreezes_per_episode"] >= 0.8
    assert split["late2_alarm_pct"] > 3.0
    assert split["detect2_200_pct"] == 100.0


def test_run_policy29_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, F.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    a = F.run_policy29(z, st, "TRACK_SPLIT_F1200")
    b = F.run_policy29(z, st, "TRACK_SPLIT_F1200")
    assert a == b


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["th_track"] == 32.0 and c["th_jump"] == 1.5 and c["th_split"] == 31.0
    assert (
        c["c_grid"] == [4, 76]
        and c["split_grid"] == [4, 16]
        and c["lifetime_f"] == 1200
    )
    assert res["samples"]["slope"] == 6800 and res["samples"]["split"] == 8500
    assert (
        res["samples"]["loop_ticks"] == 11040000
        and res["samples"]["boundary_ticks"] == 4968000
    )
    assert len(res["slope"]["scenarios"]) == 8
    assert len(res["loop"]["rows"]) == 5 * 8
    assert res["loop"]["policies"] == [
        "CAUSE_K_F1200",
        "TRACK_F1200",
        "TRACK_SPLIT_F1200",
        "TRACK_NG_F1200",
        "NAIVE_F1200",
    ]
    assert len(res["boundary"]["rows"]) == 3 * 6
    assert res["boundary"]["gaps"] == [1000, 1100, 1200, 1300, 1400, 1500]


def test_recorded_slope_claims() -> None:
    res = _run_json()
    cal = res["slope"]["calibration"]
    assert cal["n"] == 2000 and cal["q995"] == pytest.approx(31.98, abs=0.05)
    assert cal["threshold"] == 32.0 and cal["fp_pct"] <= 0.6
    sc = res["slope"]["scenarios"]
    assert abs(sc["step_2"]["beta0_median"]) <= 0.00015
    assert sc["step_2"]["jump0_median"] == pytest.approx(1.96, abs=0.05)
    assert sc["step_2"]["naive0_median"] > 0.0018
    assert sc["drift_002"]["beta0_median"] == pytest.approx(0.002, abs=0.0001)
    assert sc["drift_002"]["gate_on_pct"] >= 90.0
    assert sc["d002_step2"]["beta0_median"] == pytest.approx(0.00205, abs=0.0001)
    assert sc["d002_step2"]["gate_on_pct"] == 100.0
    assert sc["d004_step2"]["naive0_median"] > 0.0058  # 3W 차분은 계단만큼 부푼다


def test_recorded_split_claims() -> None:
    res = _run_json()
    sp = res["split"]
    assert sp["null"]["q995"] == pytest.approx(25.2, abs=0.05)
    assert sp["null"]["fp_pct"] <= 0.2 and sp["drift_window"]["fp_pct"] <= 1.0
    p2 = sp["power"]["amp_2"]
    assert all(p2[str(c0)]["detect_pct"] == 100.0 for c0 in (4, 6, 8, 10, 12, 14, 16))
    assert p2["18"]["detect_pct"] <= 60.0
    assert p2["10"]["cstar_median"] == 10


def test_recorded_loop_claims() -> None:
    res = _run_json()
    rows = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    # 드리프트 위 계단 — 추적이 알람 부풂을 끈다
    assert rows[("drift_step", "CAUSE_K_F1200")]["alarm_pct"] == pytest.approx(
        13.7565, abs=0.05
    )
    assert rows[("drift_step", "TRACK_F1200")]["alarm_pct"] == pytest.approx(
        1.2457, abs=0.01
    )
    assert rows[("drift_step", "TRACK_F1200")]["late_alarm_pct"] == pytest.approx(
        4.5, abs=0.05
    )
    assert rows[("drift_step", "TRACK_F1200")][
        "post_refreeze_alarm_pct"
    ] == pytest.approx(0.1671, abs=0.01)
    # 순수 계단 — 게이트가 꺼져 28편 그대로, 3W 차분은 계단을 흡수
    assert rows[("step", "TRACK_F1200")]["gate_on_checks_pct"] <= 1.0
    assert rows[("step", "TRACK_F1200")]["late_alarm_pct"] == pytest.approx(
        4.5333, abs=0.05
    )
    assert rows[("step", "NAIVE_F1200")]["late_alarm_pct"] <= 1.0
    assert rows[("step", "NAIVE_F1200")]["detect_200_pct"] <= 92.0
    # 정상 — 추적이 꺼져 있다
    assert (
        rows[("null", "TRACK_F1200")]["alarm_pct"]
        == rows[("null", "CAUSE_K_F1200")]["alarm_pct"]
    )
    # 분할 가드는 드리프트 동결에서 오작동하지 않는다
    for scen in res["loop"]["scenarios"]:
        assert (
            rows[(scen, "TRACK_F1200")]["alarm_pct"]
            == rows[(scen, "TRACK_SPLIT_F1200")]["alarm_pct"]
        )


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    assert rows[(1100, "TRACK_F1200")]["late2_alarm_pct"] <= 0.15
    assert rows[(1100, "TRACK_SPLIT_F1200")]["late2_alarm_pct"] >= 4.0
    assert rows[(1100, "TRACK_SPLIT_F1200")]["split_refreezes_per_episode"] == 1.0
    assert rows[(1200, "TRACK_F1200")]["late2_alarm_pct"] <= 0.7
    assert rows[(1200, "TRACK_SPLIT_F1200")]["late2_alarm_pct"] >= 4.2
    assert rows[(1000, "TRACK_SPLIT_F1200")]["before_window_pct"] == 100.0
    assert rows[(1000, "TRACK_SPLIT_F1200")]["late2_alarm_pct"] <= 0.25
    assert rows[(1300, "TRACK_SPLIT_F1200")]["split_refreezes_per_episode"] == 0.0


def test_gate29_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g29.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 31


def test_gate29_turns_red_when_slope_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["slope"]["scenarios"]["step_2"]["beta0_median"] = 0.002
    rep = g29.evaluate(res)
    assert not rep["sections"]["slope"]["green"] and not rep["green"]


def test_gate29_turns_red_when_loop_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "drift_step" and row["policy"] == "TRACK_F1200":
            row["alarm_pct"] = 13.0
    rep = g29.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]


def test_gate29_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1100 and row["policy"] == "TRACK_SPLIT_F1200":
            row["late2_alarm_pct"] = 0.1
    rep = g29.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]
