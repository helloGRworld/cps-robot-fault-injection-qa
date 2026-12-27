"""34편 — 동결 중 분산 재척도(동결 중 var_pred 면 S_act 를 그만큼 키운다 ·
v̂ 기준선을 동결 진입 때 고정 · var_step 알람 4.5554 → 1.4862) 단위 테스트.

지키는 것:
  · 새 상수 — 재척도 모드 3(full·sqrt·th15) · 문턱 1.50 · var_step_3 3.0σ ·
    동결 분산 3시나리오 · 교정 4계열 × 6모드 · 경계·루프·세기·동결 분산 9정책
  · 새 정책 5개 플래그 — S100R(full · v̂ 는 S_act) · S100RK(full · 고정) ·
    S100RKH(sqrt · 고정) · S100RKT(th15 · 고정) · EARLYR(full · v̂ 없음)
  · 기준 정책 4개는 33편 run_policy33 에 위임해 같은 수치 · 동결 중 재척도는
    var_step 알람을 내리고 동결 구조는 그대로 · var_step_3 스트림 · 결정론
  · 기록된 실행의 수치, gate34 가 36/36 GREEN, 숫자를 망가뜨리면 RED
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
    from experiments.physical_ai.day33 import variance_scaled_guard as V33
    from experiments.physical_ai.day34 import gate34 as g34
    from experiments.physical_ai.day34 import midfreeze_rescale as M
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai import calib_budget_attribution as D25  # type: ignore
    from experiments.physical_ai.day33 import (  # type: ignore
        variance_scaled_guard as V33,
    )
    from experiments.physical_ai.day34 import gate34 as g34  # type: ignore
    from experiments.physical_ai.day34 import (  # type: ignore
        midfreeze_rescale as M,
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
    "freeze_alarm_pct",
    "rescales_per_episode",
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day34/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — midfreeze_rescale.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert M.FR_MODES == ("full", "sqrt", "th15")
    assert M.FR_TH15 == 1.5
    assert M.TH_VAR == 1.3 and M.TH_PRE33 == 2.0 and M.V_FLOOR == 1.0
    assert M.VAR_STEP3_AMP == 3.0
    assert M.VAR_FREEZE_END == 1.5 and M.VAR_FREEZE_RAMP == 1200
    assert M.VF_STEP2_GAP == 700
    assert M.VF_SCEN == ("var_step", "var_step_g700", "var_step_3")
    assert M.CAL_FAMS == ("null", "drift_002", "drift_004", "var_drift")
    assert M.CAL_MODES == ("raw20", "s100", "s100R", "s100RK", "s100RH", "s100RT")
    assert M.BASE_POL34 == ("SMOOTH_MV600_F1200", "PRE_F1200")
    assert M.E32_POL34 == ("EARLY_F1200",)
    assert M.S100_POL34 == ("S100_F1200",)
    assert M.FR_POL34 == (
        "S100R_F1200",
        "S100RK_F1200",
        "S100RKH_F1200",
        "S100RKT_F1200",
        "EARLYR_F1200",
    )
    assert len(M.BOUNDARY_POL34) == 9
    assert M.LOOP_POL34 == M.BOUNDARY_POL34
    assert M.STRENGTH_POL34 == M.BOUNDARY_POL34
    assert M.VF_POL34 == M.BOUNDARY_POL34
    assert len(M.CHECKS33) == 49
    assert M.GAPS32[0] == 300 and M.GAPS32[-1] == 1500 and len(M.GAPS32) == 13
    # 33편 문턱 · 문을 그대로 물려받는다
    assert M.TH_PRE == V33.TH_PRE == 2.0
    assert M.EARLY_MARGIN == 100 and M.EARLY_MIN == 100 and M.EARLY_QCL == 100.0
    assert M.TH_SPLIT == V33.TH_SPLIT and M.M_VIS == V33.M_VIS
    for name, fr, fref, scale in (
        ("S100R_F1200", "full", False, "v100c"),
        ("S100RK_F1200", "full", True, "v100c"),
        ("S100RKH_F1200", "sqrt", True, "v100c"),
        ("S100RKT_F1200", "th15", True, "v100c"),
        ("EARLYR_F1200", "full", False, None),
    ):
        fl = M.FLAGS34[name]
        assert fl["fr"] == fr and fl["fref"] is fref and fl["scale"] == scale
        assert fl["early"] is True and fl["th_early"] == 2.0 and fl["margin"] == 100
        assert fl["track"] == "seg" and fl["split"] is True and fl["wide"] is True
    for name in ("SMOOTH_MV600_F1200", "PRE_F1200", "EARLY_F1200", "S100_F1200"):
        assert M.FLAGS34[name]["fr"] is None and M.FLAGS34[name]["fref"] is False


def test_varfreeze_stream34_delegates_and_adds_three_sigma() -> None:
    for scen in ("var_step", "var_step_g700"):
        a = V33.varfreeze_stream(scen, np.random.default_rng(5), 4)
        b = M.varfreeze_stream34(scen, np.random.default_rng(5), 4)
        assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
        if a[3] is None:
            assert b[3] is None
        else:
            assert np.array_equal(a[3], b[3])
    z3, t3, clear3, s3 = M.varfreeze_stream34("var_step_3", np.random.default_rng(5), 6)
    za, t3a, _, _ = M.varfreeze_stream34("var_step", np.random.default_rng(5), 6)
    assert z3.shape == (6, M.T_C, M.D) and clear3 is None and s3 is None
    assert np.array_equal(t3, t3a)
    assert (t3 >= 2000).all() and (t3 < 2600).all()
    for i in range(6):
        assert np.array_equal(z3[i, : t3[i]], za[i, : t3[i]])
        assert np.allclose(
            z3[i, t3[i] :, 0] - za[i, t3[i] :, 0], M.VAR_STEP3_AMP - 2.0
        )
    with pytest.raises(ValueError):
        M.varfreeze_stream34("nope", np.random.default_rng(5), 2)


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_base_policies_delegate_to_day33() -> None:
    z = D25.gen_ar1(np.random.default_rng(77), 8, 1400, M.PHI)
    z[:, 900:, 0] += 2.5
    st = np.array([900] * 8)
    for pol in (
        "SMOOTH_MV600_F1200",
        "PRE_F1200",
        "EARLY_F1200",
        "S100_F1200",
    ):
        a = M.run_policy34(z, st, pol)
        b = V33.run_policy33(z, st, pol)
        for k in _METRIC_KEYS:
            assert a.get(k) == b.get(k), (pol, k)
        assert a["freeze_rescales_per_episode"] == 0.0
        assert a["freeze_rescaled_stream_pct"] == 0.0
        assert a["s_trace_ratio_end"] is None


def test_freeze_rescale_lowers_var_step_alarm() -> None:
    # 동결 중 분산이 자라는 var_step · 8스트림 — S100 은 동결 중 알람이 잡음 성장으로
    # 부풀고, S100RK 는 S_act 를 var 만큼 키워 그 몫을 걷어 낸다(동결 구조는 그대로).
    rng = np.random.default_rng(291001 + 600)
    z, t1, _, _ = M.varfreeze_stream34("var_step", rng, 8)
    s100 = M.run_policy34(z, t1, "S100_F1200", None, None)
    rk = M.run_policy34(z, t1, "S100RK_F1200", None, None)
    assert s100["alarm_pct"] == 4.731
    assert rk["alarm_pct"] == 1.7201
    assert s100["freeze_rescales_per_episode"] == 0.0
    assert rk["freeze_rescales_per_episode"] == 2.12
    assert rk["freeze_rescaled_stream_pct"] == 100.0
    assert rk["freeze_pct"] == s100["freeze_pct"]
    assert rk["early_refreezes_per_episode"] == s100["early_refreezes_per_episode"]
    assert rk["unfreezes_per_episode"] == s100["unfreezes_per_episode"]
    assert rk["s_trace_ratio_end"] > 1.8
    # 세 재척도 모드(반재척도 · 문턱 1.50)는 그 사이 또는 위에 있다
    rh = M.run_policy34(z, t1, "S100RKH_F1200", None, None)
    rt = M.run_policy34(z, t1, "S100RKT_F1200", None, None)
    assert rk["alarm_pct"] <= rh["alarm_pct"] <= rt["alarm_pct"] < s100["alarm_pct"]


def test_run_policy34_is_deterministic() -> None:
    z = D25.gen_ar1(np.random.default_rng(80), 4, 1800, M.PHI)
    z[:, 900:, 0] += 2.0
    st = np.array([900] * 4)
    for pol in ("S100_F1200", "S100RK_F1200", "S100RKT_F1200", "EARLYR_F1200"):
        assert M.run_policy34(z, st, pol) == M.run_policy34(z, st, pol)


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["fr_modes"] == ["full", "sqrt", "th15"]
    assert c["fr_th15"] == 1.5 and c["var_step3_amp"] == 3.0
    assert c["vf_scen"] == ["var_step", "var_step_g700", "var_step_3"]
    assert c["cal_modes"] == list(M.CAL_MODES)
    assert c["cal_n"] == 200 and c["cal_t"] == 2600 and c["cal_t0"] == 1000
    assert c["cal_checks"] == 49 and c["cal_check_step"] == 25
    assert c["var_freeze_end"] == 1.5 and c["var_freeze_ramp"] == 1200
    assert len(c["boundary_pol"]) == 9 and c["loop_pol"] == c["boundary_pol"]
    assert c["strength_pol"] == c["boundary_pol"] and c["vf_pol"] == c["boundary_pol"]
    assert res["seeds"]["base"] == 291001
    assert res["samples"]["calibration_streams"] == 800
    assert res["samples"]["calibration_checks"] == 39200
    assert res["samples"]["boundary_ticks"] == 32292000
    assert res["samples"]["strength_ticks"] == 9936000
    assert res["samples"]["loop_ticks"] == 19872000
    assert res["samples"]["varfreeze_ticks"] == 7452000
    assert len(res["calibration"]["families"]) == 4
    assert len(res["boundary"]["rows"]) == 13 * 9
    assert len(res["strength"]["rows"]) == 4 * 9
    assert len(res["loop"]["rows"]) == 8 * 9
    assert len(res["varfreeze"]["rows"]) == 3 * 9
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    fam = _run_json()["calibration"]["families"]
    v = fam["var_drift"]["modes"]
    assert v["raw20"]["any_pct"] == 10.5 and v["raw20"]["per_check_pct"] == 0.21
    assert v["raw20"]["max_stat"] == {"q50": 1.475, "q95": 2.251, "max": 2.747}
    assert v["s100"]["any_pct"] == 0.0
    assert v["s100"]["max_stat"] == {"q50": 0.876, "q95": 1.333, "max": 1.639}
    assert v["s100R"]["any_pct"] == 8.0 and v["s100R"]["per_check_pct"] == 0.16
    assert v["s100R"]["max_stat"] == {"q50": 1.406, "q95": 2.172, "max": 2.708}
    assert v["s100R"]["mean_scale_end"] == 1.873
    assert v["s100RK"]["any_pct"] == 0.0 and v["s100RH"]["any_pct"] == 0.0
    assert v["s100RT"]["any_pct"] == 0.0
    assert v["raw20"]["trigger_check_pct"] == 97.19
    assert v["s100R"]["trigger_check_pct"] == 4.08
    assert v["s100RH"]["trigger_check_pct"] == 7.52
    assert v["s100RT"]["trigger_check_pct"] == 2.18
    for m in M.CAL_MODES:
        assert fam["null"]["modes"][m]["any_pct"] == 0.0
        assert fam["drift_002"]["modes"][m]["any_pct"] == 0.0
        assert fam["drift_004"]["modes"][m]["any_pct"] == 0.0


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    rows = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    rk = "S100RK_F1200"
    s100 = "S100_F1200"
    assert rows[(700, s100)]["alarm_pct"] == 2.9562
    assert rows[(700, rk)]["alarm_pct"] == 2.9435
    assert rows[(700, rk)]["late2_alarm_pct"] == 4.6833
    assert rows[(700, "S100RKT_F1200")]["alarm_pct"] == 2.9562
    assert rows[(300, rk)]["alarm_pct"] == 3.5333
    assert rows[(400, rk)]["alarm_pct"] == 4.1149
    assert rows[(500, "S100R_F1200")]["alarm_pct"] == 6.1047
    assert rows[(500, rk)]["alarm_pct"] == 5.8957
    assert rows[(1100, rk)]["alarm_pct"] == rows[(1100, s100)]["alarm_pct"] == 2.9058
    assert rows[(1300, rk)]["alarm_pct"] == 2.5768
    assert rows[(1500, rk)]["alarm_pct"] == 2.6072
    for g in res["boundary"]["gaps"]:
        assert rows[(g, rk)]["alarm_pct"] <= rows[(g, s100)]["alarm_pct"] + 1e-9
        assert rows[(g, rk)]["early_refreezes_per_episode"] == (
            rows[(g, s100)]["early_refreezes_per_episode"]
        )


def test_recorded_strength_and_loop_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    assert st[(1.0, "S100RK_F1200")]["alarm_pct"] == 3.0725
    assert st[(1.5, "S100RK_F1200")]["alarm_pct"] == 2.033
    assert st[(2.0, "S100RK_F1200")]["alarm_pct"] == 2.9435
    assert st[(3.0, "S100RK_F1200")]["alarm_pct"] == 7.421
    assert st[(3.0, "S100RK_F1200")]["late2_alarm_pct"] == 22.4611
    assert st[(3.0, "S100_F1200")]["alarm_pct"] == 7.4699
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    for scen, v in (
        ("null", 0.1355),
        ("drift_002", 0.2395),
        ("drift_004", 0.9442),
        ("step", 1.3264),
    ):
        for p in res["loop"]["policies"]:
            assert lp[(scen, p)]["alarm_pct"] == v
    assert lp[("var_drift", "S100RK_F1200")]["alarm_pct"] == 0.2797
    assert lp[("drift_step", "S100RK_F1200")]["alarm_pct"] == 1.3391
    assert lp[("step_clear", "S100RK_F1200")]["alarm_pct"] == 1.0895
    assert lp[("step_two", "S100RK_F1200")]["alarm_pct"] == 2.5489


def test_recorded_varfreeze_claims() -> None:
    res = _run_json()
    vf = {(x["scenario"], x["policy"]): x for x in res["varfreeze"]["rows"]}
    s100 = vf[("var_step", "S100_F1200")]
    rk = vf[("var_step", "S100RK_F1200")]
    assert s100["alarm_pct"] == 4.5554 and s100["freeze_alarm_pct"] == 16.4924
    assert rk["alarm_pct"] == 1.4862 and rk["freeze_alarm_pct"] == 5.0335
    assert rk["freeze_rescales_per_episode"] == 2.33
    assert rk["s_trace_ratio_end"] == 2.209
    assert vf[("var_step", "S100R_F1200")]["early_refreezes_per_episode"] == 0.02
    g7 = vf[("var_step_g700", "S100RK_F1200")]
    g7s = vf[("var_step_g700", "S100_F1200")]
    assert g7s["alarm_pct"] == 4.279 and g7s["late2_alarm_pct"] == 6.3111
    assert g7["alarm_pct"] == 1.9225 and g7["late2_alarm_pct"] == 2.3056
    assert g7["early_refreezes_per_episode"] == 1.0
    assert vf[("var_step_g700", "S100R_F1200")]["early_refreezes_per_episode"] == 1.07
    v3 = vf[("var_step_3", "S100RK_F1200")]
    assert v3["alarm_pct"] == 5.2366
    assert vf[("var_step_3", "S100_F1200")]["alarm_pct"] == 11.0192
    assert vf[("var_step_3", "S100R_F1200")]["early_refreezes_per_episode"] == 0.05
    assert v3["early_refreezes_per_episode"] == 0.0


def test_gate34_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g34.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 36


def test_gate34_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    res["calibration"]["families"]["var_drift"]["modes"]["s100R"]["any_pct"] = 0.0
    rep = g34.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]


def test_gate34_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 700 and row["policy"] == "S100RK_F1200":
            row["alarm_pct"] = 4.9
    rep = g34.evaluate(res)
    assert not rep["sections"]["boundary"]["green"] and not rep["green"]


def test_gate34_turns_red_when_varfreeze_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["varfreeze"]["rows"]:
        if row["scenario"] == "var_step" and row["policy"] == "S100RK_F1200":
            row["alarm_pct"] = 4.5554
    rep = g34.evaluate(res)
    assert not rep["sections"]["varf"]["green"] and not rep["green"]
