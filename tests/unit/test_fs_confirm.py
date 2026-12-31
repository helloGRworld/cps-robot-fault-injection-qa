"""38편 — 동결 시작 문의 연속 확인(문턱을 넘은 체크 K회 연속) 단위 테스트.

지키는 것:
  · 새 상수 — CONF_STAGES (40→10 · 90→8) · CONF65 (40→10 · 65→8) · Q8 (40→8) ·
    CONF_K 2 · CONF_K3 3 · 추천 FSC3 · 코어 9정책 · 세기 12정책
  · 새 정책 5개 플래그 — FSC3(Q8 고정 + K2) · FSC(2단 + K2) · FSC1(37편 문턱 + K2) ·
    FSC65 · FSCK3(K3) · 37편 정책은 S37.run_policy37 위임(같은 수치)
  · ramp_threshold — CONF n=15 inf · 40 10 · 65 10 · 90 8 · 190 8
  · FSC3 는 단일 2.5σ 에서 두 체크(n 40·65)를 지나 n=65 에 승격하고 2.0σ 승격을
    FS 의 절반 가까이 줄인다 · gap 700 · gap 1,300 · 되돌림 3.0σ · 결정론
  · 기록된 실행의 수치, gate38 이 47/47 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day37 import fs_ramp as S37
    from experiments.physical_ai.day38 import fs_confirm as S
    from experiments.physical_ai.day38 import gate38 as g38
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai.day37 import fs_ramp as S37  # type: ignore
    from experiments.physical_ai.day38 import fs_confirm as S  # type: ignore
    from experiments.physical_ai.day38 import gate38 as g38  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day38/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — fs_confirm.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert S.CONF_STAGES == ((40, 10.0), (90, 8.0))
    assert S.CONF65_STAGES == ((40, 10.0), (65, 8.0))
    assert S.Q8_STAGES == ((40, 8.0),)
    assert S.CONF_K == 2 and S.CONF_K3 == 3
    assert S.REC38 == "S100RK_FSC3_F1200"
    assert S.CORE38 == (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
        "S100RK_FSR_F1200",
        "S100RK_FSC3_F1200",
        "S100RK_FSC_F1200",
        "S100RK_FSC1_F1200",
        "S100RK_FSC65_F1200",
    )
    assert len(S.CORE38) == 9 and len(S.STRENGTH_POL38) == 12
    assert S.STRENGTH_POL38[-3:] == (
        "S100RK_FSCK3_F1200",
        "S100RK_FSR2_F1200",
        "S100RK_FS12_F1200",
    )
    assert S.CAL36_AMPS == (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
    assert S.CAL38_NS == (15, 40, 65, 90, 115, 140, 165, 190)
    assert S.CAL36_N == 200 and S.CAL36_T == 1400
    assert S.CAL36_T0 == 1000 and S.CAL36_TFZ == 1050
    assert S.RAMP_HORIZON == 200 and S.FS_SKIP == 10 and S.FS_P_SAFE == 25


def test_flags38_and_delegation() -> None:
    new = {
        "S100RK_FSC3_F1200",
        "S100RK_FSC_F1200",
        "S100RK_FSC1_F1200",
        "S100RK_FSC65_F1200",
        "S100RK_FSCK3_F1200",
    }
    assert len(S.FLAGS38) == 52
    for name in S37.FLAGS37:
        assert S.FLAGS38[name] == S37.FLAGS37[name], name
        assert name not in new
    for name in ("S100RK_FSC3_F1200", "S100RK_FSC_F1200", "S100RK_FSC1_F1200",
                 "S100RK_FSC65_F1200"):
        fl = S.FLAGS38[name]
        assert fl["fs"] == "ramp" and fl["fs_confirm"] == 2
        assert fl["fs_horizon"] == 200
    assert S.FLAGS38["S100RK_FSC3_F1200"]["fs_ramp"] == S.Q8_STAGES
    assert S.FLAGS38["S100RK_FSC_F1200"]["fs_ramp"] == S.CONF_STAGES
    assert S.FLAGS38["S100RK_FSC1_F1200"]["fs_ramp"] == S.RAMP_STAGES
    assert S.FLAGS38["S100RK_FSC65_F1200"]["fs_ramp"] == S.CONF65_STAGES
    assert S.FLAGS38["S100RK_FSCK3_F1200"]["fs_confirm"] == 3
    assert S.FLAGS38["S100RK_FSC3_F1200"]["scale"] == "v100c"
    assert S.FLAGS38["S100RK_FSC3_F1200"]["promo"] == "threshold"


def test_confirm_threshold_schedule() -> None:
    ns = np.array([15, 40, 65, 90, 115, 140, 190])
    th = S.ramp_threshold(ns, S.CONF_STAGES)
    assert np.isinf(th[0])
    assert list(th[1:]) == [10.0, 10.0, 8.0, 8.0, 8.0, 8.0]
    th65 = S.ramp_threshold(ns, S.CONF65_STAGES)
    assert list(th65[1:]) == [10.0, 8.0, 8.0, 8.0, 8.0, 8.0]
    th8 = S.ramp_threshold(40, S.Q8_STAGES)
    assert float(th8) == 8.0
    assert np.isinf(float(S.ramp_threshold(15, S.Q8_STAGES)))


def test_day37_policies_delegate_to_day37() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    for pol in (
        "S100RK_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FSR_F1200",
        "S100RK_FSR2_F1200",
    ):
        a = S.run_policy38(z, t1, pol, None, t2)
        b = S37.run_policy37(z, t1, pol, None, t2)
        for k in b:
            assert a[k] == b[k], (pol, k)
        assert a["fs_confirm"] == 1
        assert a["fs_streak_wait_per_episode"] == 0.0


# ────────────────────────────── B. 연속 확인 동작 ──────────────────────────────
def test_fsc3_on_gap700_3sigma_waits_one_check() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    f = S.run_policy38(z, t1, S.REC38, None, t2)
    r = S.run_policy38(z, t1, "S100RK_FSR_F1200", None, t2)
    assert r["alarm_pct"] == 2.2038 and r["fs_promo_n_median"] == 40.0
    assert f["alarm_pct"] == 2.2201 and f["late2_alarm_pct"] == 0.2083
    assert f["fs_promo_per_episode"] == 0.25 and f["promo_per_episode"] == 0.88
    assert f["fs_promo_n_median"] == 65.0
    assert f["fs_promo_delay_median"] == 75.0
    assert f["fs_promo_q_median"] == 12.24
    assert f["fs_streak_wait_per_episode"] == 0.38
    assert f["fs_promo_q8_per_episode"] == 0.12  # 스트림 기준(에피소드 0.25)
    assert f["detect2_200_pct"] == 100.0


def test_fsc3_gap1300_promotes_at_n65() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 1300))
    z, t1, _, t2 = S.gap_stream(1300, rng, 8, amp2=3.0)
    p = S.run_policy38(z, t1, "S100RK_P_F1200", None, t2)
    r = S.run_policy38(z, t1, "S100RK_FSR_F1200", None, t2)
    f = S.run_policy38(z, t1, S.REC38, None, t2)
    assert p["alarm_pct"] == 8.5163 and p["late2_alarm_pct"] == 26.7917
    assert r["alarm_pct"] == 1.7201 and r["fs_promo_n_median"] == 52.5
    assert f["alarm_pct"] == 1.7935 and f["fs_promo_n_median"] == 65.0
    assert f["fs_promo_delay_median"] == 75.0
    assert f["fs_promo_q_median"] == 13.06
    assert f["fs_streak_wait_per_episode"] == 1.12
    assert f["late2_alarm_pct"] == 0.0833 and f["detect2_200_pct"] == 100.0


def test_fsc3_single_25_promotes_at_n65() -> None:
    rng = np.random.default_rng(291001 + 900 + 25)
    z, t1 = S.single_stream37(2.5, rng, 8)
    fs10 = S.run_policy38(z, t1, "S100RK_FS10_F1200", None, None)
    fsr = S.run_policy38(z, t1, "S100RK_FSR_F1200", None, None)
    f = S.run_policy38(z, t1, S.REC38, None, None)
    assert fs10["alarm_pct"] == 1.4402 and fs10["fs_promo_per_episode"] == 0.38
    assert fsr["alarm_pct"] == 0.9158 and fsr["fs_promo_n_median"] == 115.0
    assert fsr["fs_promo_delay_median"] == 125.0
    assert f["alarm_pct"] == 0.9022 and f["late_alarm_pct"] == 2.5417
    assert f["fs_promo_per_episode"] == 0.62
    assert f["fs_promo_n_median"] == 65.0
    assert f["fs_promo_delay_median"] == 75.0
    assert f["fs_promo_q_median"] == 9.61
    assert f["fs_promo_q_min"] == 8.43
    assert f["fs_streak_wait_per_episode"] == 0.62
    assert f["fs_promo_q8_per_episode"] == 0.62
    assert f["detect_200_pct"] == 100.0


def test_fsc_ramp_with_confirm_is_not_better() -> None:
    rng = np.random.default_rng(291001 + 900 + 25)
    z, t1 = S.single_stream37(2.5, rng, 8)
    fsc = S.run_policy38(z, t1, "S100RK_FSC_F1200", None, None)
    f = S.run_policy38(z, t1, S.REC38, None, None)
    assert fsc["alarm_pct"] == 0.9158 and fsc["fs_promo_n_median"] == 115.0
    assert fsc["fs_streak_wait_per_episode"] == 0.75
    assert fsc["alarm_pct"] > f["alarm_pct"]


def test_fsc3_single_20_reduces_promotion() -> None:
    rng = np.random.default_rng(291001 + 900 + 20)
    z, t1 = S.single_stream37(2.0, rng, 8)
    fs10 = S.run_policy38(z, t1, "S100RK_FS10_F1200", None, None)
    fsr = S.run_policy38(z, t1, "S100RK_FSR_F1200", None, None)
    f = S.run_policy38(z, t1, S.REC38, None, None)
    assert fs10["alarm_pct"] == 1.1603 and fs10["fs_promo_per_episode"] == 0.0
    assert fsr["alarm_pct"] == 0.9647 and fsr["fs_promo_per_episode"] == 0.12
    assert fsr["fs_promo_n_median"] == 115.0
    assert f["alarm_pct"] == 0.9674 and f["fs_promo_per_episode"] == 0.12
    assert f["fs_promo_n_median"] == 65.0
    assert f["fs_promo_q_median"] == 9.3
    assert f["fs_streak_wait_per_episode"] == 0.12


def test_fsc3_revert_3sigma() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700) + 30)
    z, t1, t3, t2 = S.S35.revert_stream35(3.0, rng, 8)
    r = S.run_policy38(z, t1, "S100RK_FSR_F1200", t3, t2)
    f = S.run_policy38(z, t1, S.REC38, t3, t2)
    assert r["alarm_pct"] == 1.9511 and r["post_clear_alarm_pct"] == 0.1476
    assert r["rearm_pct"] == 87.5 and r["fs_promo_n_median"] == 40.0
    assert f["alarm_pct"] == 2.0951 and f["post_clear_alarm_pct"] == 0.161
    assert f["rearm_pct"] == 100.0 and f["fs_promo_n_median"] == 65.0
    assert f["fs_promo_delay_median"] == 75.0
    assert f["detect_200_pct"] == 100.0


def test_run_policy38_is_deterministic() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 4, amp2=3.0)
    for pol in (S.REC38, "S100RK_FSC_F1200", "S100RK_FSCK3_F1200"):
        assert S.run_policy38(z, t1, pol, None, t2) == S.run_policy38(
            z, t1, pol, None, t2
        )


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["conf_stages"] == [[40, 10.0], [90, 8.0]]
    assert c["conf65_stages"] == [[40, 10.0], [65, 8.0]]
    assert c["q8_stages"] == [[40, 8.0]]
    assert c["conf_k"] == 2 and c["conf_k3"] == 3
    assert c["rec_pol"] == "S100RK_FSC3_F1200"
    assert c["core_pol"] == list(S.CORE38)
    assert c["strength_pol"] == list(S.STRENGTH_POL38)
    assert c["cal_ns"] == [15, 40, 65, 90, 115, 140, 165, 190]
    assert c["cal_n"] == 200 and c["cal_t"] == 1400
    assert c["cal_t0"] == 1000 and c["cal_tfz"] == 1050
    assert res["seeds"]["base"] == 291001
    smp = res["samples"]
    assert smp["calibration_streams"] == 1200
    assert smp["calibration_checks"] == 9600
    assert smp["strength_ticks"] == 13248000
    assert smp["boundary_ticks"] == 32292000
    assert smp["single_ticks"] == 7452000
    assert smp["revert_ticks"] == 4968000
    assert smp["loop_ticks"] == 19872000
    assert smp["varfreeze_ticks"] == 7452000
    assert len(res["calibration"]["rows"]) == 6 * 8
    assert len(res["calibration"]["promo"]) == 6 * 9
    assert len(res["strength"]["rows"]) == 4 * 12
    assert len(res["boundary"]["rows"]) == 13 * 9
    assert len(res["single"]["rows"]) == 3 * 9
    assert len(res["revert"]["rows"]) == 2 * 9
    assert len(res["loop"]["rows"]) == 8 * 9
    assert len(res["varfreeze"]["rows"]) == 3 * 9


def test_recorded_calibration_claims() -> None:
    res = _run_json()
    rows = {(r["amp"], r["n"]): r for r in res["calibration"]["rows"]}
    promo = {(p["amp"], p["key"]): p["promo_pct"] for p in res["calibration"]["promo"]}
    p20 = [rows[(2.0, n)]["pass"]["8"] for n in (40, 65, 90, 115, 140, 165, 190)]
    assert p20 == [13.0, 8.0, 6.0, 5.0, 4.0, 3.5, 2.0]
    assert rows[(2.0, 40)]["q50"] == 6.05 and rows[(2.0, 40)]["pass"]["10"] == 0.5
    assert rows[(2.5, 40)]["q50"] == 9.21 and rows[(2.5, 40)]["pass"]["8"] == 73.0
    assert rows[(3.0, 40)]["q50"] == 13.39
    assert promo[(2.0, "fs8")] == 15.0 and promo[(2.0, "fs8_k2")] == 8.0
    assert promo[(2.0, "fsr")] == 6.0 and promo[(2.0, "conf_k1")] == 7.0
    assert promo[(2.0, "conf")] == 5.0 and promo[(2.0, "conf_k3")] == 4.0
    assert promo[(2.5, "fs10")] == 44.5 and promo[(2.5, "fs8")] == 87.0
    assert promo[(2.5, "fs8_k2")] == 83.0 and promo[(2.5, "fsr")] == 82.5
    assert promo[(2.5, "conf")] == 81.5 and promo[(3.0, "conf")] == 100.0


def test_recorded_strength_claims() -> None:
    res = _run_json()
    st = {(r["amp2"], r["policy"]): r for r in res["strength"]["rows"]}
    f3 = st[(3.0, "S100RK_FSC3_F1200")]
    assert f3["alarm_pct"] == 1.6116 and f3["late2_alarm_pct"] == 0.1778
    assert f3["fs_promo_per_episode"] == 0.18 and f3["fs_promo_n_median"] == 65.0
    assert f3["fs_promo_delay_median"] == 75.0 and f3["fs_promo_q_median"] == 13.07
    assert st[(3.0, "S100RK_FSR_F1200")]["alarm_pct"] == 1.6312
    assert st[(3.0, "S100RK_FS10_F1200")]["alarm_pct"] == 1.6496
    assert st[(1.0, "S100RK_FSC3_F1200")]["detect2_200_pct"] == 93.33
    assert st[(1.0, "S100RK_FSR_F1200")]["detect2_200_pct"] == 95.0
    assert st[(1.0, "S100RK_FS10_F1200")]["detect2_200_pct"] == 96.67
    assert st[(2.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.6605
    assert st[(1.5, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.8652
    assert st[(3.0, "S100RK_FSC_F1200")]["alarm_pct"] == 1.6449
    assert st[(3.0, "S100RK_FSCK3_F1200")]["alarm_pct"] == 1.6514


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    bd = {(r["gap"], r["policy"]): r for r in res["boundary"]["rows"]}
    assert bd[(1300, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.804
    assert bd[(1300, "S100RK_FSC3_F1200")]["fs_streak_wait_per_episode"] == 1.15
    assert bd[(1300, "S100RK_FSR_F1200")]["alarm_pct"] == 1.6935
    assert bd[(1300, "S100RK_FS10_F1200")]["alarm_pct"] == 1.7388
    assert bd[(1400, "S100RK_FSC3_F1200")]["late2_alarm_pct"] == 0.1611
    assert bd[(1500, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.7645
    assert bd[(1200, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.3707
    assert bd[(1200, "S100RK_FSC3_F1200")]["fs_promo_n_median"] == 65.0
    assert bd[(700, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.6116
    assert bd[(300, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.9203


def test_recorded_single_claims() -> None:
    res = _run_json()
    sg = {(r["amp2"], r["policy"]): r for r in res["single"]["rows"]}
    f25 = sg[(2.5, "S100RK_FSC3_F1200")]
    assert f25["alarm_pct"] == 0.7236 and f25["late_alarm_pct"] == 1.6889
    assert f25["fs_promo_per_episode"] == 0.78
    assert f25["fs_promo_n_median"] == 65.0
    assert f25["fs_promo_delay_median"] == 75.0
    assert f25["fs_promo_q_median"] == 9.26
    assert f25["fs_streak_wait_per_episode"] == 0.88
    assert f25["freeze_pct"] == 8.35 and f25["mean_freeze_len"] == 520.2
    assert sg[(2.5, "S100RK_FSR_F1200")]["alarm_pct"] == 0.808
    assert sg[(2.5, "S100RK_FS10_F1200")]["alarm_pct"] == 1.6178
    f20 = sg[(2.0, "S100RK_FSC3_F1200")]
    assert f20["alarm_pct"] == 1.2493 and f20["fs_promo_per_episode"] == 0.07
    assert f20["fs_promo_stream_pct"] == 6.7 and f20["fs_promo_n_median"] == 77.5
    assert sg[(2.0, "S100RK_FS_F1200")]["fs_promo_per_episode"] == 0.13
    assert sg[(3.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 0.7018
    assert sg[(3.0, "S100RK_FSC3_F1200")]["late_alarm_pct"] == 0.1444
    assert sg[(2.5, "S100RK_FSC_F1200")]["alarm_pct"] == 0.8533


def test_recorded_revert_loop_varf_claims() -> None:
    res = _run_json()
    rv = {(r["amp2"], r["policy"]): r for r in res["revert"]["rows"]}
    assert rv[(3.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.1899
    assert rv[(3.0, "S100RK_FSC3_F1200")]["post_clear_alarm_pct"] == 0.8322
    assert rv[(2.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.5051
    assert rv[(3.0, "S100RK_FSR_F1200")]["alarm_pct"] == 2.1239
    lp = {(r["scenario"], r["policy"]): r for r in res["loop"]["rows"]}
    assert lp[("step", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.1851
    assert lp[("step_clear", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.0833
    assert lp[("step_two", "S100RK_FSC3_F1200")]["alarm_pct"] == 2.2957
    assert lp[("drift_step", "S100RK_FSC3_F1200")]["detect_200_pct"] == 95.0
    assert lp[("null", "S100RK_FSC3_F1200")]["alarm_pct"] == 0.1355
    vf = {(r["scenario"], r["policy"]): r for r in res["varfreeze"]["rows"]}
    assert vf[("var_step", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.2996
    assert vf[("var_step_3", "S100RK_FSC3_F1200")]["alarm_pct"] == 0.9438
    assert vf[("var_step_g700", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.8634


def test_recorded_pairwise_summary() -> None:
    res = _run_json()
    assert g38._pairwise(res, "S100RK_FSC3_F1200", "S100RK_FSR_F1200") == (20, 4, 9)
    assert g38._pairwise(res, "S100RK_FSC3_F1200", "S100RK_FS10_F1200") == (
        26,
        4,
        3,
    )
    assert g38._pairwise(res, "S100RK_FSC_F1200", "S100RK_FSR_F1200") == (2, 9, 22)
    assert g38._mean_alarm(res, "S100RK_FS10_F1200") == 1.652
    assert g38._mean_alarm(res, "S100RK_FSR_F1200") == 1.5815
    assert g38._mean_alarm(res, "S100RK_FSC3_F1200") == 1.5724
    assert g38._mean_alarm(res, "S100RK_FSC_F1200") == 1.6079


def test_gate38_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g38.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 47


def test_gate38_turns_red_when_single_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["single"]["rows"]:
        if row["amp2"] == 2.5 and row["policy"] == "S100RK_FSC3_F1200":
            row["alarm_pct"] = 0.808
    rep = g38.evaluate(res)
    assert not rep["sections"]["single"]["green"] and not rep["green"]


def test_gate38_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1200 and row["policy"] == "S100RK_FSC3_F1200":
            row["alarm_pct"] = 2.4851
    rep = g38.evaluate(res)
    assert not rep["sections"]["bnd"]["green"] and not rep["green"]


def test_gate38_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["calibration"]["rows"]:
        if row["amp"] == 2.0 and row["n"] == 115:
            row["pass_th"] = dict.fromkeys(row["pass_th"], 0.0)
    rep = g38.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]
