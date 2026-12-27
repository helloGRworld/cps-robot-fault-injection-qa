"""33편 — 분산 보정 창 앞 가드(동결 중 넓힌 창 T_pre 를 국소 분산비 v̂ 로 나눠
49체크 누수 10.5 % → 0.0 % · 문턱 2.0 그대로) 단위 테스트.

지키는 것:
  · 새 상수 — 문턱 2.0 · v̂ 하한 1.0 · 규칙 8(raw20·raw25·raw30·s100·s100u·s100h·s800·
    s800u) · 모드 5(v100c·v100·v100h·v800c·v800) · 경계·루프 10정책 · 세기 7정책 ·
    동결 분산 2시나리오 × 6정책
  · rule_stat — 문턱만 올린 raw25·raw30 을 같은 문턱 2.0 에 맞춰 비교 · s100 은 하한 1
  · 비보정 정책은 32편 run_policy32 에 위임해 같은 수치 · 보정 정책은 분산이 그대로면
    EARLY 와 같다 · 동결 중 분산 드리프트에서 거짓 조기 재동결을 막는다 · 결정론
  · 기록된 실행의 수치, gate33 이 38/38 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai.day32 import early_prewindow_guard as E32
    from experiments.physical_ai.day33 import gate33 as g33
    from experiments.physical_ai.day33 import variance_scaled_guard as V
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore
    from experiments.physical_ai.day32 import (  # type: ignore
        early_prewindow_guard as E32,
    )
    from experiments.physical_ai.day33 import gate33 as g33  # type: ignore
    from experiments.physical_ai.day33 import (  # type: ignore
        variance_scaled_guard as V,
    )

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
    "early_refreezes_per_episode",
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day33/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — variance_scaled_guard.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert V.TH_PRE33 == 2.0 and V.V_FLOOR == 1.0
    assert V.RULES33 == (
        "raw20",
        "raw25",
        "raw30",
        "s100",
        "s100u",
        "s100h",
        "s800",
        "s800u",
    )
    assert V.SCALE_MODES33 == ("v100c", "v100", "v100h", "v800c", "v800")
    assert len(V.CHECKS33) == 49
    assert V.CHECKS33[0] == 1000 and V.CHECKS33[-1] == 2200
    assert V.GAPS32[0] == 300 and V.GAPS32[-1] == 1500 and len(V.GAPS32) == 13
    assert V.VAR_FREEZE_END == 1.5 and V.VAR_FREEZE_RAMP == 1200
    assert V.VF_STEP2_GAP == 700
    assert V.VF_SCEN == ("var_step", "var_step_g700")
    assert V.BASE_POL33 == ("SMOOTH_MV600_F1200", "PRE_F1200")
    assert V.FIX_POL33 == ("EARLY_F1200", "EARLY_T25_F1200", "EARLY_T30_F1200")
    assert V.SCALE_POL33 == (
        "S100_F1200",
        "S100U_F1200",
        "S100H_F1200",
        "S800_F1200",
        "S800U_F1200",
    )
    assert len(V.BOUNDARY_POL33) == 10 and V.LOOP_POL33 == V.BOUNDARY_POL33
    assert len(V.STRENGTH_POL33) == 7 and len(V.VF_POL33) == 6
    # 32편 문턱 · 문을 그대로 물려받는다
    assert V.TH_PRE == E32.TH_PRE == 2.0
    assert V.EARLY_MARGIN == 100 and V.EARLY_MIN == 100 and V.EARLY_QCL == 100.0
    assert V.TH_SPLIT == E32.TH_SPLIT and V.M_VIS == E32.M_VIS
    # 새 정책은 모두 32편 EARLY 골격 + scale 모드
    for name, mode in (
        ("S100_F1200", "v100c"),
        ("S100U_F1200", "v100"),
        ("S100H_F1200", "v100h"),
        ("S800_F1200", "v800c"),
        ("S800U_F1200", "v800"),
    ):
        fl = V.FLAGS33[name]
        assert fl["scale"] == mode and fl["early"] is True
        assert fl["th_early"] == 2.0 and fl["margin"] == 100
        assert fl["track"] == "seg" and fl["split"] is True and fl["wide"] is True
    # 32편 정책은 scale=None 으로 그대로 남는다
    assert V.FLAGS33["EARLY_F1200"]["scale"] is None
    assert V.FLAGS33["EARLY_T25_F1200"]["th_early"] == 2.5
    assert V.FLAGS33["PRE_F1200"]["scale"] is None


def test_rule_stat_puts_every_rule_on_the_same_threshold() -> None:
    tt = np.array([2.0, 2.5, 3.0, 1.0])
    one = np.ones(4)
    # raw25 는 2.5 가 문턱 2.0 에서 켜져야 한다 — 2.5 × 0.8 = 2.0
    assert np.allclose(V.rule_stat(tt, one, one, "raw25"), tt * 0.8)
    assert np.allclose(V.rule_stat(tt, one, one, "raw30"), tt * (2.0 / 3.0))
    assert np.allclose(V.rule_stat(tt, one, one, "raw20"), tt)
    # v̂ = 2 → s100 은 T_pre 를 절반으로, s100h 는 sqrt(2) 로 나눈다
    v2 = np.full(4, 2.0)
    assert np.allclose(V.rule_stat(tt, v2, v2, "s100"), tt / 2.0)
    assert np.allclose(V.rule_stat(tt, v2, v2, "s100h"), tt / np.sqrt(2.0))
    assert np.allclose(V.rule_stat(tt, v2, v2, "s100u"), tt / 2.0)
    assert np.allclose(V.rule_stat(tt, v2, v2, "s800"), tt / 2.0)
    assert np.allclose(V.rule_stat(tt, v2, v2, "s800u"), tt / 2.0)
    # v̂ < 1 — s100(하한 1)은 문턱을 낮추지 않고, s100u 는 낮춘다
    vh = np.full(4, 0.5)
    assert np.allclose(V.rule_stat(tt, vh, vh, "s100"), tt)
    assert np.allclose(V.rule_stat(tt, vh, vh, "s800"), tt)
    assert np.allclose(V.rule_stat(tt, vh, vh, "s100u"), tt * 2.0)
    with pytest.raises(ValueError):
        V.rule_stat(tt, one, one, "nope")


def test_local_vratio_catches_variance_inflation() -> None:
    rng = np.random.default_rng(33)
    T = 1500
    z = D25.gen_ar1(rng, 60, T, V.PHI)
    cs1, cs2 = D25.rolling_sums(z)
    r = V.pre_change_test(cs1, 1400)
    R = np.broadcast_to(V.R_CORR, (60, V.D, V.D))
    v_null = V.local_vratio(cs1, cs2, 1400, r["cstar"], R)
    assert 0.8 < float(np.median(v_null)) < 1.2
    # 뒤 절반을 표준편차 1.5 배로 키우면 v100 이 그만큼(2.25 배) 커진다
    z2 = D25.gen_ar1(rng, 60, T, V.PHI)
    z2[:, T // 2 :, :] *= 1.5
    cs1b, cs2b = D25.rolling_sums(z2)
    rb = V.pre_change_test(cs1b, 1400)
    v_big = V.local_vratio(cs1b, cs2b, 1400, rb["cstar"], R)
    v800 = V.wide_vratio(cs1b, 1400, R, rb)
    assert float(np.median(v_big)) > 1.8
    assert float(np.median(v800)) > 1.2


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_non_scaled_policies_delegate_to_day32() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 2200, V.PHI)
    z[:, 1000:, 0] += 2.5
    st = np.array([1000] * 8)
    for pol in (
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "EARLY_F1200",
        "EARLY_T25_F1200",
        "EARLY_T30_F1200",
    ):
        a = V.run_policy33(z, st, pol)
        b = E32.run_policy32(z, st, pol)
        for k in _METRIC_KEYS:
            assert a.get(k) == b.get(k), (pol, k)


def test_scaled_policy_equals_early_without_variance_change() -> None:
    # gap 700틱 두 번째 계단 — 분산은 그대로라 v̂ ≈ 1, S100 은 EARLY 와 같은 재동결
    rng = np.random.default_rng(V._gap_seed(291101, 700))
    n = 16
    z, step_t, _, step2_t = V.gap_stream(700, rng, n)
    ear = V.run_policy33(z, step_t, "EARLY_F1200", None, step2_t)
    s100 = V.run_policy33(z, step_t, "S100_F1200", None, step2_t)
    assert ear["early_refreezes_per_episode"] == 1.0
    assert s100["early_refreezes_per_episode"] == 1.0
    assert s100["alarm_pct"] == ear["alarm_pct"]
    assert s100["late2_alarm_pct"] == ear["late2_alarm_pct"]
    assert s100["step2_visible_median"] == ear["step2_visible_median"]


def test_scaled_policy_blocks_false_early_refreeze_under_var_drift() -> None:
    # 동결 중 분산 드리프트(var_step, 60스트림 고정 씨드) — 32편 EARLY 는 60스트림 중
    # 2건에서 없는 계단을 조기 재동결했고, S100 은 0건이다(기록과 같은 수치).
    rng = np.random.default_rng(291001 + 600)
    z, t1, _, _ = V.varfreeze_stream("var_step", rng, 60)
    ear = V.run_policy33(z, t1, "EARLY_F1200", None, None)
    s100 = V.run_policy33(z, t1, "S100_F1200", None, None)
    assert ear["early_refreezes_per_episode"] == 0.03
    assert s100["early_refreezes_per_episode"] == 0.0
    assert ear["alarm_pct"] == 4.5243
    assert s100["alarm_pct"] == 4.5554


def test_run_policy33_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, V.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    for pol in ("S100_F1200", "S800_F1200", "EARLY_F1200"):
        assert V.run_policy33(z, st, pol) == V.run_policy33(z, st, pol)


def test_varfreeze_stream_shapes_and_step() -> None:
    rng = np.random.default_rng(5)
    z, t1, clear_t, s2 = V.varfreeze_stream("var_step", rng, 10)
    assert z.shape == (10, V.T_C, V.D) and clear_t is None and s2 is None
    assert (t1 >= 2000).all() and (t1 < 2600).all()
    z2, t2, _, s2b = V.varfreeze_stream("var_step_g700", np.random.default_rng(5), 10)
    assert s2b is not None and (s2b == t2 + 700).all()
    assert z2.shape == z.shape
    # 계단 뒤 1,200틱 뒤 표준편차가 커져 있다 — 분산비 추정치가 1.3 이상
    cs1, cs2 = D25.rolling_sums(z2)
    r = V.pre_change_test(cs1, 3000)
    R = np.broadcast_to(V.R_CORR, (10, V.D, V.D))
    v = V.local_vratio(cs1, cs2, 3000, r["cstar"], R)
    v80 = V.wide_vratio(cs1, 3000, R, r)
    assert float(np.median(v)) > 1.3 and float(np.median(v80)) > 1.1


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["th_pre33"] == 2.0 and c["v_floor"] == 1.0
    assert c["rules"] == list(V.RULES33) and c["scale_modes"] == list(V.SCALE_MODES33)
    assert c["cal_n"] == 200 and c["cal_t"] == 2600 and c["cal_t0"] == 1000
    assert c["cal_checks"] == 49 and c["cal_check_step"] == 25
    assert c["var_freeze_end"] == 1.5 and c["var_freeze_ramp"] == 1200
    assert c["vf_scen"] == ["var_step", "var_step_g700"]
    assert len(c["boundary_pol"]) == 10 and c["loop_pol"] == c["boundary_pol"]
    assert len(c["strength_pol"]) == 7 and len(c["vf_pol"]) == 6
    assert res["seeds"]["base"] == 291001
    assert res["samples"]["calibration_streams"] == 3400
    assert res["samples"]["calibration_checks"] == 166600
    assert res["samples"]["boundary_ticks"] == 35880000
    assert res["samples"]["strength_ticks"] == 7728000
    assert res["samples"]["loop_ticks"] == 22080000
    assert res["samples"]["varfreeze_ticks"] == 3312000
    assert len(res["calibration"]["false"]) == 4
    assert len(res["calibration"]["steps"]) == 8
    assert len(res["calibration"]["amps"]) == 4
    assert len(res["calibration"]["margin"]) == 8
    assert len(res["boundary"]["rows"]) == 13 * 10
    assert len(res["strength"]["rows"]) == 4 * 7
    assert len(res["loop"]["rows"]) == 8 * 10
    assert len(res["varfreeze"]["rows"]) == 2 * 6
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    cal = _run_json()["calibration"]
    f = cal["false"]
    assert f["null"]["per_check_pct"]["raw20"] == 0.0
    assert f["null"]["per_check_pct"]["s100"] == 0.0
    assert f["null"]["per_check_pct"]["s100u"] == 0.01
    assert f["drift_002"]["any_rule_pct"]["raw20"] == 0.0
    assert f["var_drift"]["per_check_pct"]["raw20"] == 0.21
    assert f["var_drift"]["any_rule_pct"]["raw20"] == 10.5
    assert f["var_drift"]["any_rule_pct"]["raw25"] == 1.5
    assert f["var_drift"]["any_rule_pct"]["raw30"] == 0.0
    assert f["var_drift"]["any_rule_pct"]["s100"] == 0.0
    assert f["var_drift"]["any_rule_pct"]["s100h"] == 1.5
    assert f["var_drift"]["any_rule_pct"]["s800"] == 0.0
    assert f["var_drift"]["v100"]["q50"] == 1.649
    assert f["var_drift"]["v800"]["q50"] == 1.472
    assert cal["steps"]["700"]["s100"]["detect_200_pct"] == 100.0
    assert cal["steps"]["700"]["s100"]["delay_median"] == 25.0
    assert cal["steps"]["700"]["raw25"]["delay_median"] == 50.0
    assert cal["amps"]["1.0"]["raw20"]["detect_200_pct"] == 36.5
    assert cal["amps"]["1.0"]["raw25"]["detect_200_pct"] == 10.0
    assert cal["amps"]["1.0"]["s100"]["detect_200_pct"] == 35.0
    assert cal["amps"]["1.0"]["s800"]["detect_200_pct"] == 32.5
    assert cal["amps"]["1.5"]["s100"]["detect_200_pct"] == 99.0
    assert cal["margin"]["s100"]["100"] == 0.0


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    ear = rows[(700, "EARLY_F1200")]
    s100 = rows[(700, "S100_F1200")]
    assert rows[(700, "SMOOTH_MV600_F1200")]["alarm_pct"] == 10.1569
    assert rows[(700, "PRE_F1200")]["alarm_pct"] == 9.521
    assert ear["alarm_pct"] == 2.9562 and ear["late2_alarm_pct"] == 4.6833
    assert s100["alarm_pct"] == 2.9562 and s100["late2_alarm_pct"] == 4.6833
    assert s100["early_refreezes_per_episode"] == 1.0
    assert rows[(500, "S100_F1200")]["alarm_pct"] == 5.9736
    assert rows[(500, "EARLY_F1200")]["alarm_pct"] == 5.9054
    assert rows[(400, "EARLY_T25_F1200")]["alarm_pct"] == 5.0196
    assert rows[(400, "EARLY_F1200")]["alarm_pct"] == 4.3746
    assert rows[(300, "S100_F1200")]["alarm_pct"] == 3.7598
    assert rows[(1100, "S100_F1200")]["alarm_pct"] == 2.9058
    assert rows[(1500, "S100_F1200")]["alarm_pct"] == 2.6612
    assert rows[(1500, "S100_F1200")]["early_refreezes_per_episode"] == 0.0


def test_recorded_strength_and_loop_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    assert st[(1.0, "EARLY_F1200")]["alarm_pct"] == 3.0087
    assert st[(1.0, "S100_F1200")]["alarm_pct"] == 3.0725
    assert st[(1.0, "EARLY_T25_F1200")]["alarm_pct"] == 3.5453
    assert st[(1.5, "S100_F1200")]["alarm_pct"] == 2.0391
    assert st[(1.5, "EARLY_T25_F1200")]["alarm_pct"] == 2.3736
    assert st[(2.0, "S100_F1200")]["alarm_pct"] == 2.9562
    assert st[(3.0, "S100_F1200")]["alarm_pct"] == 7.4699
    assert st[(3.0, "S100_F1200")]["late2_alarm_pct"] == 22.4611
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    for scen, v in (
        ("null", 0.1355),
        ("drift_002", 0.2395),
        ("drift_004", 0.9442),
        ("var_drift", 0.2801),
        ("step", 1.3264),
        ("drift_step", 1.3822),
    ):
        assert lp[(scen, "S100_F1200")]["alarm_pct"] == v
        assert lp[(scen, "EARLY_F1200")]["alarm_pct"] == v
    assert lp[("step_clear", "S100_F1200")]["alarm_pct"] == 1.1036
    assert lp[("step_two", "S100_F1200")]["alarm_pct"] == 2.5699


def test_recorded_varfreeze_claims() -> None:
    res = _run_json()
    vf = {(x["scenario"], x["policy"]): x for x in res["varfreeze"]["rows"]}
    e1 = vf[("var_step", "EARLY_F1200")]
    s1 = vf[("var_step", "S100_F1200")]
    assert e1["early_refreezes_per_episode"] == 0.03
    assert e1["alarm_pct"] == 4.5243
    assert s1["early_refreezes_per_episode"] == 0.0
    assert s1["alarm_pct"] == 4.5554
    assert vf[("var_step", "SMOOTH_MV600_F1200")]["alarm_pct"] == 4.5554
    e2 = vf[("var_step_g700", "EARLY_F1200")]
    s2 = vf[("var_step_g700", "S100_F1200")]
    assert e2["early_refreezes_per_episode"] == 1.07
    assert s2["early_refreezes_per_episode"] == 1.0
    assert e2["alarm_pct"] == 4.2178 and s2["alarm_pct"] == 4.279
    assert s2["late2_alarm_pct"] == 6.3111
    assert vf[("var_step_g700", "SMOOTH_MV600_F1200")]["alarm_pct"] == 10.238


def test_gate33_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g33.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 38


def test_gate33_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["calibration"]["false"]["var_drift"]["any_rule_pct"]["s100"] = 5.0
    rep = g33.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]


def test_gate33_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 700 and row["policy"] == "S100_F1200":
            row["alarm_pct"] = 4.9
    rep = g33.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]


def test_gate33_turns_red_when_varfreeze_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["varfreeze"]["rows"]:
        if row["scenario"] == "var_step" and row["policy"] == "EARLY_F1200":
            row["early_refreezes_per_episode"] = 0.0
    rep = g33.evaluate(res)
    assert not rep["sections"]["varf"]["green"] and not rep["green"]
