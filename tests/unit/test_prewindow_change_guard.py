"""31편 — 창 앞 변화점 가드(넓힌 창 [t−800, t) · TH_PRE 2.0) 단위 테스트.

지키는 것:
  · 새 상수 — PRE_SPAN 800 · 블록 80 · 후보 c 4..76 · TH_PRE 2.0 · 정책 6종 · 스윕 목록
  · pre_change_test 가 seg_slope 의 jump_ev 를 그대로 쓰고 cp = t − (80 − c*)·10 이며
    계단 위치·시각을 찾고 선형 드리프트에는 0 에 가깝다
  · 단순 80블록 분할 검정은 드리프트 창에서 켜진다(평행선 회귀 증거로 바꾼 이유)
  · gap_stream 이 29편 loop_stream29 와 같은 스트림(같은 씨드)
  · run_policy31 — pre 없는 정책은 run_policy30 과 같은 수치 · gap 1,000 에서 계단을
    흡수하지도(0.17 %) 창 고가(65 %/틱)로 보이지도 않는다 · gap 1,100/1,200/1,500 에서는
    SMOOTH 와 같다 · 약한 계단 1.0σ 는 폴백 M 이 맡는다 · 결정론
  · 기록된 실행의 수치, gate31 이 34/34 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai import min_visible_track as M30
    from experiments.physical_ai.day31 import gate31 as g31
    from experiments.physical_ai.day31 import prewindow_change_guard as F
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore
    from experiments.physical_ai import min_visible_track as M30  # type: ignore
    from experiments.physical_ai.day31 import gate31 as g31  # type: ignore
    from experiments.physical_ai.day31 import prewindow_change_guard as F  # type: ignore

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
    "late2_alarm_pct",
    "step2_visible_median",
    "split_refreezes_per_episode",
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day31/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — prewindow_change_guard.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 창 앞 계단 증거 ─────────────────────
def test_constants_and_pre_grid() -> None:
    assert F.W0 == 200 and F.M_VIS == 600
    assert F.PRE_SPAN == 800 == F.W0 + F.M_VIS
    assert F.PRE_BLOCKS == 80 and F.BLK_B == 80 and F.BLK_L == 10
    assert F.PRE_GRID[0] == 4 and F.PRE_GRID[-1] == 76 and len(F.PRE_GRID) == 73
    assert F.TH_PRE == 2.0
    assert F.TH_TRACK == 32.0 and F.TH_TRACK_W == 30.0 and F.TH_JUMP == 1.5
    assert F.TH_SPLIT == 31.0 and F.SPLIT_BLOCKS == 20
    assert F.PRE_GAPS == (600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500)
    assert F.PRE_AMP == (1.0, 1.5, 2.0, 3.0)
    assert F.PRE_MVIS_M == (0, 150, 300, 450, 600, 750)
    assert F.LOOP_POL == (
        "CAUSE_K_F1200",
        "TRACK_SPLIT_F1200",
        "SMOOTH_SPLIT_F1200",
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "PRE_MV600_F1200",
    )
    assert F.BOUNDARY_POL == F.LOOP_POL
    assert F.STRENGTH_POL == (
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "PRE_MV600_F1200",
    )
    assert F.FLAGS31["PRE_F1200"] == dict(
        track="seg", split=True, wide=True, mvis=None, pre=True
    )
    assert F.FLAGS31["PRE_MV600_F1200"]["mvis"] == 600
    assert F.FLAGS31["PRE_MV600_F1200"]["pre"] is True
    assert F.FLAGS31["SMOOTH_MV600_F1200"]["pre"] is False
    assert "PRE_MV300_F1200" in F.FLAGS31 and "PRE_MV150_F1200" in F.FLAGS31
    assert "PRE_MV450_F1200" in F.FLAGS31 and "PRE_MV750_F1200" in F.FLAGS31
    # 29·30편 문턱은 그대로 물려받는다
    assert F.TH_TRACK == M30.TH_TRACK and F.TH_SPLIT == M30.TH_SPLIT
    assert F.M_VIS == M30.M_VIS and F.TH_TRACK_W == M30.TH_TRACK_W


def test_pre_change_test_delegates_to_seg_slope_and_maps_cp() -> None:
    rng = np.random.default_rng(41)
    n = 5
    T = 1800
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, 1200:, 0] += 2.0
    cs1, _ = D25.rolling_sums(z)
    t = 1600
    r = F.pre_change_test(cs1, t)
    s29 = F29.seg_slope(cs1, t)
    assert np.array_equal(r["tstat"], s29["jump_ev"])
    assert np.array_equal(r["cstar"], s29["cstar"])
    assert np.array_equal(r["cp"], t - (F.BLK_B - r["cstar"]) * F.BLK_L)
    assert int(np.median(r["cstar"])) == 40
    assert int(np.median(r["cp"])) == 1200
    assert float(np.median(r["tstat"])) > F.TH_PRE


def test_pre_change_test_is_quiet_under_linear_drift() -> None:
    rng = np.random.default_rng(43)
    n = 200
    T = 1800
    for delta in (0.002, 0.004):
        z = D25.gen_ar1(rng, n, T, F.PHI)
        z[:, :, 0] += delta * np.arange(T, dtype=float)[None, :]
        cs1, _ = D25.rolling_sums(z)
        je = F.pre_change_test(cs1, 1600)["tstat"]
        assert float(np.median(je)) < 0.7
        assert float((je >= F.TH_PRE).mean()) < 0.02
        assert float(je.max()) < 2.5


def test_wide_blocked_split_fires_on_drift_while_step_evidence_does_not() -> None:
    rng = np.random.default_rng(47)
    n = 150
    T = 1800
    z = D25.gen_ar1(rng, n, T, F.PHI)
    z[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
    cs1, _ = D25.rolling_sums(z)
    ts = np.full(n, 1600)
    split_max, _ = F.wide_blocked_split(cs1, ts)
    step_ev = F.pre_change_test(cs1, ts)["tstat"]
    assert float(np.median(split_max)) > 60.0
    assert float(np.median(step_ev)) < 0.7
    # 정상 창의 단순 분할 검정은 훨씬 작다
    z0 = D25.gen_ar1(rng, n, T, F.PHI)
    cs0, _ = D25.rolling_sums(z0)
    split0, _ = F.wide_blocked_split(cs0, ts)
    assert float(np.median(split0)) < 20.0


def test_gap_stream_matches_loop_stream29() -> None:
    a = F.gap_stream(1000, np.random.default_rng(291901), 8)
    b = F29.loop_stream29("step_two_g1000", np.random.default_rng(291901), 8)
    for i in range(4):
        assert np.array_equal(a[i], b[i])
    c = F.gap_stream(1000, np.random.default_rng(291901), 8, amp2=2.0)
    assert np.array_equal(a[0], c[0])


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_run_policy31_without_pre_equals_run_policy30() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 2200, F.PHI)
    z[:, 1000:, 0] += 2.5
    st = np.array([1000] * 8)
    for pol in (
        "CAUSE_K_F1200",
        "TRACK_SPLIT_F1200",
        "SMOOTH_SPLIT_F1200",
        "SMOOTH_MV600_F1200",
    ):
        a = F.run_policy31(z, st, pol)
        b = M30.run_policy30(z, st, pol)
        for k in _METRIC_KEYS:
            assert a.get(k) == b.get(k), (pol, k)
        assert a["pre_refreezes_per_episode"] == 0.0


def test_pre_guard_restores_before_window_step_cheaply() -> None:
    # gap 1,000틱 — 두 번째 계단이 재동결 창 앞에 든다. 30편 MV600 은 65 %/틱,
    # 창 앞 가드는 계단 전 수준으로 재동결해 약 4.5 %/틱으로 보여 준다.
    rng = np.random.default_rng(2)
    n = 16
    z, step_t, _, step2_t = F.gap_stream(1000, rng, n)
    sm = F.run_policy31(z, step_t, "SMOOTH_SPLIT_F1200", None, step2_t)
    mv = F.run_policy31(z, step_t, "SMOOTH_MV600_F1200", None, step2_t)
    pre = F.run_policy31(z, step_t, "PRE_F1200", None, step2_t)
    assert sm["late2_alarm_pct"] < 1.0  # 흡수
    assert mv["late2_alarm_pct"] > 20.0  # 보이지만 비싸다
    assert mv["alarm_pct"] > sm["alarm_pct"] + 3.0
    assert pre["pre_refreezes_per_episode"] == 1.0
    assert pre["late2_alarm_pct"] > 2.0  # 보인다
    assert pre["alarm_pct"] < mv["alarm_pct"] - 2.0  # 싸다
    assert pre["defer_checks_per_episode"] == 0.0
    assert pre["detect2_200_pct"] == 100.0
    assert pre["split_refreezes_per_episode"] == 0.0


@pytest.mark.parametrize("gap", [1100, 1200, 1500])
def test_pre_guard_is_inert_when_step_overlaps_or_follows(gap: int) -> None:
    rng = np.random.default_rng(3)
    n = 12
    z, step_t, _, step2_t = F.gap_stream(gap, rng, n)
    sm = F.run_policy31(z, step_t, "SMOOTH_SPLIT_F1200", None, step2_t)
    pre = F.run_policy31(z, step_t, "PRE_F1200", None, step2_t)
    assert pre["alarm_pct"] == sm["alarm_pct"]
    assert pre["late2_alarm_pct"] == sm["late2_alarm_pct"]
    assert pre["pre_refreezes_per_episode"] == 0.0


def test_min_visible_fallback_engages_on_weak_step() -> None:
    rng = np.random.default_rng(5)
    n = 16
    z, step_t, _, step2_t = F.gap_stream(1000, rng, n, amp2=1.0)
    pre = F.run_policy31(z, step_t, "PRE_F1200", None, step2_t)
    pmv = F.run_policy31(z, step_t, "PRE_MV600_F1200", None, step2_t)
    assert pre["defer_checks_per_episode"] == 0.0
    assert pre["late2_alarm_pct"] < 1.0  # 1.0σ 는 가드가 못 잡아 흡수
    assert pmv["defer_checks_per_episode"] > 0.0  # 폴백 M 이 맡는다
    assert pmv["late2_alarm_pct"] > pre["late2_alarm_pct"] + 5.0


def test_run_policy31_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, F.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    a = F.run_policy31(z, st, "PRE_MV600_F1200")
    b = F.run_policy31(z, st, "PRE_MV600_F1200")
    assert a == b


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["pre_span"] == 800 and c["pre_blocks"] == 80
    assert c["pre_grid"] == [4, 76] and c["n_pre_grid"] == 73
    assert c["th_pre"] == 2.0 and c["m_vis"] == 600
    assert c["pre_gaps"] == [600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500]
    assert c["pre_amp"] == [1.0, 1.5, 2.0, 3.0]
    assert c["pre_mvis_m"] == [0, 150, 300, 450, 600, 750]
    assert c["strength_gap"] == 1000
    assert res["seeds"]["base"] == 291001
    assert res["samples"]["calibration_windows"] == 12500
    assert res["samples"]["boundary_ticks"] == 16560000
    assert res["samples"]["strength_ticks"] == 3312000
    assert res["samples"]["sweep_ticks"] == 1656000
    assert res["samples"]["loop_ticks"] == 13248000
    assert len(res["calibration"]["windows"]) == 4
    assert len(res["calibration"]["position"]) == 9
    assert len(res["calibration"]["amplitude"]) == 4
    assert len(res["calibration"]["mixed"]) == 2
    assert len(res["boundary"]["rows"]) == 6 * 10
    assert len(res["strength"]["rows"]) == 3 * 4
    assert len(res["sweep"]["rows"]) == 6
    assert len(res["loop"]["rows"]) == 6 * 8
    assert res["loop"]["policies"] == list(F.LOOP_POL)
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    w = _run_json()["calibration"]["windows"]
    assert w["null"]["step"]["n"] == 2000
    assert w["null"]["step"]["q995"] == 1.126
    assert w["null"]["step"]["max"] == 1.401
    assert w["null"]["step"]["fp_pct"] == 0.0
    assert w["drift_002"]["step"]["max"] == 1.652
    assert w["drift_002"]["step"]["fp_pct"] == 0.0
    assert w["drift_004"]["step"]["fp_pct"] == 0.0
    assert w["var_drift"]["step"]["fp_pct"] == 0.7
    assert w["drift_002"]["split"]["fp_pct"] == 100.0
    assert w["drift_004"]["split"]["fp_pct"] == 100.0
    assert w["null"]["split"]["fp_pct"] == 0.1


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    pre = rows[(1000, "PRE_F1200")]
    mv = rows[(1000, "SMOOTH_MV600_F1200")]
    sm = rows[(1000, "SMOOTH_SPLIT_F1200")]
    assert pre["alarm_pct"] == 5.6707 and pre["late2_alarm_pct"] == 4.2944
    assert pre["pre_refreezes_per_episode"] == 1.0
    assert mv["alarm_pct"] == 10.3554 and mv["late2_alarm_pct"] == 64.65
    assert sm["alarm_pct"] == 4.5565 and sm["late2_alarm_pct"] == 0.1667
    assert rows[(900, "PRE_F1200")]["alarm_pct"] == 7.1138
    assert rows[(1100, "PRE_F1200")]["alarm_pct"] == 4.2159
    assert rows[(1200, "PRE_F1200")]["alarm_pct"] == 2.8873
    assert rows[(1500, "PRE_F1200")]["alarm_pct"] == 2.6612
    assert rows[(1100, "PRE_F1200")]["split_refreezes_per_episode"] == 1.0
    assert rows[(1400, "PRE_F1200")]["detect2_200_pct"] == 98.33


def test_recorded_strength_and_sweep_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    assert st[(2.0, "PRE_F1200")]["alarm_pct"] == 5.6707
    assert st[(1.0, "PRE_F1200")]["alarm_pct"] == 2.4855
    assert st[(1.0, "PRE_MV600_F1200")]["late2_alarm_pct"] == 14.4333
    assert st[(1.5, "PRE_F1200")]["alarm_pct"] == 3.8054
    assert st[(3.0, "PRE_F1200")]["late2_alarm_pct"] == 20.7944
    sw = {x["mvis"]: x for x in res["sweep"]["rows"]}
    assert all(sw[m]["alarm_pct"] == 5.6707 for m in sw)
    assert all(sw[m]["defer_checks_per_episode"] == 0.0 for m in sw)


def test_recorded_loop_claims() -> None:
    res = _run_json()
    rows = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    assert rows[("null", "PRE_F1200")]["alarm_pct"] == 0.1355
    assert rows[("drift_002", "PRE_F1200")]["alarm_pct"] == 0.2395
    assert rows[("drift_step", "CAUSE_K_F1200")]["alarm_pct"] == 13.7565
    assert rows[("drift_step", "TRACK_SPLIT_F1200")]["alarm_pct"] == 1.2457
    assert rows[("drift_step", "PRE_F1200")]["alarm_pct"] == 1.3822
    assert rows[("step", "PRE_F1200")]["alarm_pct"] == 1.3264
    assert rows[("step_two", "PRE_F1200")]["alarm_pct"] == 2.5699
    assert rows[("step_two", "PRE_MV600_F1200")]["alarm_pct"] == 2.6065
    assert rows[("step_clear", "PRE_F1200")]["alarm_pct"] == 1.0993
    assert rows[("step_clear", "PRE_F1200")]["pre_refreezes_per_episode"] == 0.05
    assert rows[("step_clear", "SMOOTH_SPLIT_F1200")]["alarm_pct"] == 1.0685


def test_gate31_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g31.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 34


def test_gate31_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["calibration"]["windows"]["drift_002"]["split"]["fp_pct"] = 0.0
    rep = g31.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]


def test_gate31_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1000 and row["policy"] == "PRE_F1200":
            row["alarm_pct"] = 0.5
    rep = g31.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]


def test_gate31_turns_red_when_strength_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["strength"]["rows"]:
        if row["amp2"] == 1.0 and row["policy"] == "PRE_MV600_F1200":
            row["late2_alarm_pct"] = 0.1
    rep = g31.evaluate(res)
    assert not rep["sections"]["strength"]["green"] and not rep["green"]


def test_gate31_turns_red_when_loop_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "step" and row["policy"] == "PRE_F1200":
            row["alarm_pct"] = 1.3373
    rep = g31.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]
