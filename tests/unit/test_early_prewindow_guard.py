"""32편 — 조기 창 앞 가드(동결 중 25틱마다 넓힌 창 [t−800, t) · T_pre ≥ 문턱 ·
cp ≥ freeze_start + 100 · qcl ≥ 100) 단위 테스트.

지키는 것:
  · 새 상수 — EARLY_MARGIN 100 · EARLY_MIN 100 · EARLY_QCL 100 · 문턱 2.0/2.5/3.0 ·
    정책 10종 · 경계 gap 300~1,500(13) · 교정 200스트림 × 49체크
  · early 조기 가드 — gap 700틱에서 31편 PRE 는 수명을 기다려 늦게 보이고
    (late2 51 %),
    EARLY 는 바로 재동결해 계단을 조용히 보인다 ·
    gap 1,300/1,500 에서는 SMOOTH 와 같다 ·
    step_clear 에서 qcl 하한 없는 NOQCL 은 해제 계단을 조기 재동결해 비싸다
  · 비조기 정책은 run_policy31 에 위임해 같은 수치 · 결정론
  · 기록된 실행의 수치, gate32 가 36/36 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai.day31 import prewindow_change_guard as P31
    from experiments.physical_ai.day32 import early_prewindow_guard as F
    from experiments.physical_ai.day32 import gate32 as g32
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore
    from experiments.physical_ai.day31 import (  # type: ignore
        prewindow_change_guard as P31,
    )
    from experiments.physical_ai.day32 import (  # type: ignore
        early_prewindow_guard as F,
    )
    from experiments.physical_ai.day32 import gate32 as g32  # type: ignore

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
    cand = ROOT / "reports/physical-ai-day32/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — early_prewindow_guard.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert F.EARLY_MARGIN == 100 and F.EARLY_MIN == 100 and F.EARLY_QCL == 100.0
    assert F.EARLY_THS == (2.0, 2.5, 3.0)
    assert F.EARLY_MARGINS == (0, 50, 100, 200)
    assert F.GAPS32 == (
        300,
        400,
        500,
        600,
        700,
        800,
        900,
        1000,
        1100,
        1200,
        1300,
        1400,
        1500,
    )
    assert F.STRENGTH_GAP32 == 700
    assert F.EARLY_CAL_N == 200 and F.EARLY_CAL_T == 2600
    assert F.EARLY_CAL_CHECK0 == 1000 and F.EARLY_CAL_CHECK1 == 2200
    assert F.EARLY_CAL_CHECK_STEP == 25
    assert F.EARLY_CAL_GAPS == (300, 400, 500, 600, 700, 800, 900, 1000)
    assert F.BASE_POL32 == (
        "SMOOTH_SPLIT_F1200",
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "PRE_MV600_F1200",
    )
    assert F.EARLY_POL32 == (
        "EARLY_M0_F1200",
        "EARLY_NOQCL_F1200",
        "EARLY_F1200",
        "EARLY_T25_F1200",
        "EARLY_T30_F1200",
        "EARLY_MV600_F1200",
    )
    assert len(F.BOUNDARY_POL32) == 10 and F.LOOP_POL32 == F.BOUNDARY_POL32
    assert F.STRENGTH_POL32 == (
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "EARLY_F1200",
        "EARLY_MV600_F1200",
    )
    assert F.FLAGS32["EARLY_F1200"]["early"] is True
    assert F.FLAGS32["EARLY_F1200"]["th_early"] == 2.0
    assert F.FLAGS32["EARLY_F1200"]["margin"] == 100
    assert F.FLAGS32["EARLY_T25_F1200"]["th_early"] == 2.5
    assert F.FLAGS32["EARLY_T30_F1200"]["th_early"] == 3.0
    assert F.FLAGS32["EARLY_M0_F1200"]["margin"] == 0
    assert F.FLAGS32["EARLY_NOQCL_F1200"]["need_qcl"] is False
    assert F.FLAGS32["EARLY_MV600_F1200"]["mvis"] == 600
    assert F.FLAGS32["PRE_F1200"]["early"] is False
    # 31편 문턱은 그대로 물려받는다
    assert F.TH_PRE == P31.TH_PRE == 2.0
    assert F.TH_SPLIT == P31.TH_SPLIT and F.M_VIS == P31.M_VIS


def test_rule_any_pct_counts_any_check_with_margin() -> None:
    tt = np.array([[2.5, 0.5], [0.4, 0.6], [2.2, 0.1]])
    cc = np.array([[1100, 1200], [1300, 1400], [1050, 1200]])
    # 1행: 1번째 체크가 문턱 · cp 1100 ≥ 1000 + 100 → 켜짐
    # 3행: T_pre 2.2 지만 cp 1050 < 1100 → 마진 100 에서는 안 켜진다
    assert F._rule_any_pct(tt, cc, 2.0, 1000, 100) == pytest.approx(33.33, abs=0.01)
    assert F._rule_any_pct(tt, cc, 2.0, 1000, 50) == pytest.approx(66.67, abs=0.01)
    assert F._rule_any_pct(tt, cc, 2.6, 1000, 100) == 0.0


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_non_early_policies_delegate_to_run_policy31() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 2200, F.PHI)
    z[:, 1000:, 0] += 2.5
    st = np.array([1000] * 8)
    for pol in (
        "CAUSE_K_F1200",
        "TRACK_SPLIT_F1200",
        "SMOOTH_SPLIT_F1200",
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "PRE_MV600_F1200",
    ):
        a = F.run_policy32(z, st, pol)
        b = P31.run_policy31(z, st, pol)
        for k in _METRIC_KEYS:
            assert a.get(k) == b.get(k), (pol, k)
        assert a["early_refreezes_per_episode"] == 0.0
        assert a["early_delay2_median"] is None


def test_early_guard_cuts_gap700_late2_and_sees_step_early() -> None:
    # gap 700틱 — 31편 PRE 는 수명 만료(계단 +532틱)까지 기다려 late2 50 %/틱,
    # EARLY 는 계단 +63틱에 재동결해 약 4.7 %/틱으로 보여 준다.
    rng = np.random.default_rng(F._gap_seed(291101, 700))
    n = 16
    z, step_t, _, step2_t = F.gap_stream(700, rng, n)
    pre = F.run_policy32(z, step_t, "PRE_F1200", None, step2_t)
    ear = F.run_policy32(z, step_t, "EARLY_F1200", None, step2_t)
    assert pre["pre_refreezes_per_episode"] == 1.0
    assert pre["late2_alarm_pct"] > 30.0  # 수명을 기다린다
    assert ear["early_refreezes_per_episode"] == 1.0
    assert ear["early_after_steps_pct"] == 100.0
    assert ear["early_delay2_median"] is not None
    assert ear["early_delay2_median"] <= 150.0
    assert ear["step2_visible_median"] is not None
    assert ear["step2_visible_median"] <= 150.0
    assert pre["step2_visible_median"] is not None
    assert pre["step2_visible_median"] >= 400.0
    assert ear["late2_alarm_pct"] < 10.0  # 계단을 조용히 보인다
    assert ear["alarm_pct"] < pre["alarm_pct"] - 3.0
    assert ear["detect2_200_pct"] == 100.0


def test_early_guard_reaches_small_gap_outside_day31_window() -> None:
    # gap 500틱 — 31편 PRE 의 수명 만료 창 [t−800, t) 밖이라 못 잡던 자리
    rng = np.random.default_rng(F._gap_seed(291101, 500))
    n = 12
    z, step_t, _, step2_t = F.gap_stream(500, rng, n)
    pre = F.run_policy32(z, step_t, "PRE_F1200", None, step2_t)
    ear = F.run_policy32(z, step_t, "EARLY_F1200", None, step2_t)
    assert pre["early_refreezes_per_episode"] == 0.0
    assert pre["late2_alarm_pct"] > 0.0
    assert ear["early_refreezes_per_episode"] >= 0.8
    assert ear["early_after_steps_pct"] >= 80.0
    assert ear["alarm_pct"] < pre["alarm_pct"] - 1.0


@pytest.mark.parametrize("gap", [1300, 1500])
def test_early_guard_is_inert_after_first_lifetime(gap: int) -> None:
    rng = np.random.default_rng(F._gap_seed(291101, gap))
    n = 12
    z, step_t, _, step2_t = F.gap_stream(gap, rng, n)
    sm = F.run_policy32(z, step_t, "SMOOTH_SPLIT_F1200", None, step2_t)
    ear = F.run_policy32(z, step_t, "EARLY_F1200", None, step2_t)
    assert ear["alarm_pct"] == sm["alarm_pct"]
    assert ear["late2_alarm_pct"] == sm["late2_alarm_pct"]
    assert ear["early_refreezes_per_episode"] == 0.0


def test_qcl_gate_blocks_release_step_on_step_clear() -> None:
    # step_clear — 해제 계단을 조기 재동결하면 기준선이 계단 위(+2σ)에 남아 비싸다.
    # qcl 하한(NOQCL)은 그것을 잡고, EARLY(qcl ≥ 100)는 거의 안 켜진다.
    si = F.LOOP_SCEN.index("step_clear")
    rng = np.random.default_rng(291001 + 300 + 100 * si)
    n = 12
    z, st, ct, s2 = F29.loop_stream29("step_clear", rng, n)
    sm = F.run_policy32(z, st, "SMOOTH_SPLIT_F1200", ct, s2)
    ear = F.run_policy32(z, st, "EARLY_F1200", ct, s2)
    noq = F.run_policy32(z, st, "EARLY_NOQCL_F1200", ct, s2)
    assert noq["early_refreezes_per_episode"] >= 0.75
    assert noq["alarm_pct"] > ear["alarm_pct"] + 0.5
    assert ear["early_refreezes_per_episode"] <= 0.15
    assert ear["alarm_pct"] - sm["alarm_pct"] <= 0.2


def test_first_step_does_not_retrigger_with_margin() -> None:
    # 순수 계단 +2σ — 동결을 부른 첫 계단이 창에 남아 있어도 조기 가드는 다시 안 켜진다
    si = F.LOOP_SCEN.index("step")
    rng = np.random.default_rng(291001 + 300 + 100 * si)
    n = 12
    z, st, ct, s2 = F29.loop_stream29("step", rng, n)
    sm = F.run_policy32(z, st, "SMOOTH_SPLIT_F1200", None, None)
    for pol in ("EARLY_M0_F1200", "EARLY_F1200", "EARLY_T25_F1200"):
        r = F.run_policy32(z, st, pol, None, None)
        assert r["early_refreezes_per_episode"] == 0.0
        assert r["alarm_pct"] == sm["alarm_pct"]


def test_run_policy32_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, F.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    a = F.run_policy32(z, st, "EARLY_F1200")
    b = F.run_policy32(z, st, "EARLY_F1200")
    assert a == b


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["early_margin"] == 100 and c["early_min"] == 100
    assert c["early_ths"] == [2.0, 2.5, 3.0]
    assert c["early_margins"] == [0, 50, 100, 200]
    assert c["pre_gaps"] == [300, 400, 500, 600, 700, 800, 900, 1000,
                             1100, 1200, 1300, 1400, 1500]
    assert c["strength_gap"] == 700
    assert c["cal_n"] == 200 and c["cal_t"] == 2600 and c["cal_t0"] == 1000
    assert c["cal_checks"] == 49 and c["cal_check_step"] == 25
    assert len(c["boundary_pol"]) == 10 and c["loop_pol"] == c["boundary_pol"]
    assert res["seeds"]["base"] == 291001
    assert res["samples"]["calibration_streams"] == 3400
    assert res["samples"]["calibration_checks"] == 166600
    assert res["samples"]["boundary_ticks"] == 35880000
    assert res["samples"]["strength_ticks"] == 4416000
    assert res["samples"]["loop_ticks"] == 22080000
    assert len(res["calibration"]["false"]) == 4
    assert len(res["calibration"]["steps"]) == 8
    assert len(res["calibration"]["amps"]) == 4
    assert len(res["calibration"]["margin"]) == 3
    assert len(res["boundary"]["rows"]) == 13 * 10
    assert len(res["strength"]["rows"]) == 4 * 4
    assert len(res["loop"]["rows"]) == 8 * 10
    assert res["loop"]["policies"] == list(F.LOOP_POL32)
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    cal = _run_json()["calibration"]
    f = cal["false"]
    assert f["null"]["per_check_pct"]["2.0"] == 0.0
    assert f["null"]["max_tpre"]["max"] == 1.917
    assert f["drift_002"]["any_rule_pct"]["2.0"]["100"] == 0.0
    assert f["var_drift"]["per_check_pct"]["2.0"] == 0.21
    assert f["var_drift"]["any_rule_pct"]["2.0"]["100"] == 10.5
    assert f["var_drift"]["any_rule_pct"]["2.5"]["100"] == 1.5
    assert f["var_drift"]["any_rule_pct"]["3.0"]["100"] == 0.0
    assert cal["steps"]["700"]["2.0"]["detect_200_pct"] == 100.0
    assert cal["steps"]["700"]["2.0"]["delay_median"] == 25.0
    assert cal["amps"]["1.0"]["detect_200_pct"] == 36.5
    assert cal["amps"]["1.5"]["detect_200_pct"] == 99.0
    assert cal["margin"]["2.0"]["100"] == 0.0


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    pre = rows[(700, "PRE_F1200")]
    ear = rows[(700, "EARLY_F1200")]
    assert pre["alarm_pct"] == 9.521 and pre["late2_alarm_pct"] == 51.3389
    assert ear["alarm_pct"] == 2.9562 and ear["late2_alarm_pct"] == 4.6833
    assert ear["early_refreezes_per_episode"] == 1.0
    assert ear["step2_visible_median"] == 63.0
    assert rows[(600, "EARLY_F1200")]["alarm_pct"] == 3.6315
    assert rows[(400, "EARLY_F1200")]["alarm_pct"] == 4.3746
    assert rows[(1100, "EARLY_F1200")]["alarm_pct"] == 2.8888
    assert rows[(1200, "EARLY_F1200")]["early_refreezes_per_episode"] == 0.75
    assert rows[(1500, "EARLY_F1200")]["alarm_pct"] == 2.6612
    assert rows[(1500, "EARLY_F1200")]["early_refreezes_per_episode"] == 0.0
    assert rows[(1000, "SMOOTH_MV600_F1200")]["alarm_pct"] == 10.3554


def test_recorded_strength_and_loop_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    assert st[(2.0, "EARLY_F1200")]["alarm_pct"] == 2.9562
    assert st[(1.5, "EARLY_F1200")]["alarm_pct"] == 2.0225
    assert st[(1.5, "PRE_F1200")]["late2_alarm_pct"] == 34.9278
    assert st[(1.0, "EARLY_F1200")]["alarm_pct"] == 3.0087
    assert st[(3.0, "EARLY_F1200")]["alarm_pct"] == 7.4699
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    assert lp[("step_clear", "EARLY_F1200")]["alarm_pct"] == 1.1036
    assert lp[("step_clear", "EARLY_NOQCL_F1200")]["alarm_pct"] == 2.1543
    assert lp[("step_clear", "EARLY_F1200")]["early_refreezes_per_episode"] == 0.02
    assert lp[("step_clear", "EARLY_M0_F1200")]["early_refreezes_per_episode"] == 0.08
    assert lp[("step", "EARLY_F1200")]["alarm_pct"] == 1.3264
    assert lp[("step", "EARLY_F1200")]["early_refreezes_per_episode"] == 0.0
    assert lp[("null", "EARLY_F1200")]["alarm_pct"] == 0.1355
    assert lp[("step_two", "EARLY_F1200")]["alarm_pct"] == 2.5699


def test_gate32_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g32.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 36


def test_gate32_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["calibration"]["false"]["var_drift"]["any_rule_pct"]["2.0"]["100"] = 0.0
    rep = g32.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]


def test_gate32_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 700 and row["policy"] == "EARLY_F1200":
            row["alarm_pct"] = 0.5
    rep = g32.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]


def test_gate32_turns_red_when_strength_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["strength"]["rows"]:
        if row["amp2"] == 1.5 and row["policy"] == "EARLY_F1200":
            row["late2_alarm_pct"] = 0.1
    rep = g32.evaluate(res)
    assert not rep["sections"]["strength"]["green"] and not rep["green"]


def test_gate32_turns_red_when_loop_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["loop"]["rows"]:
        if row["scenario"] == "step_clear" and row["policy"] == "EARLY_NOQCL_F1200":
            row["alarm_pct"] = 1.1
    rep = g32.evaluate(res)
    assert not rep["sections"]["loop"]["green"] and not rep["green"]
