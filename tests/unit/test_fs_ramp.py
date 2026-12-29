"""37편 — 동결 시작 문의 단계 문턱(관측 나이에 따라 Q12→Q10→Q8) 단위 테스트.

지키는 것:
  · 새 상수 — RAMP_STAGES (40→12 · 65→10 · 115→8) · RAMP2 · RAMP3 · 수명 200/400 ·
    RAMP_MIN_N 40 · RAMP_THS 8/10/12 · 추천 FSR · 코어 8정책 · 세기 11정책
  · 새 정책 4개 플래그 — FSR(3단) · FSR2(12→8) · FSR3(10→8) · FSRH400(수명 400)
    · 36편 정책은 S36.run_policy36 위임(같은 수치)
  · ramp_threshold — n=15 inf · 40 12 · 65 10 · 90 10 · 115 8 · 190 8
  · FSR 은 2.5σ 단일 계단을 n=115 의 Q8 문턱에서 열고(승격 0.38 → 0.62),
    2.0σ 단일은 이른 문턱(Q12·Q10)에서 닫아 둔다 · gap 1,300 · 되돌림 3.0σ · 결정론
  · 기록된 실행의 수치, gate37 이 48/48 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day36 import freeze_start_promote as S36
    from experiments.physical_ai.day37 import fs_ramp as S
    from experiments.physical_ai.day37 import gate37 as g37
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai.day36 import (  # type: ignore
        freeze_start_promote as S36,
    )
    from experiments.physical_ai.day37 import fs_ramp as S  # type: ignore
    from experiments.physical_ai.day37 import gate37 as g37  # type: ignore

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
    "early_delay2_median",
    "freeze_alarm_pct",
    "rescales_per_episode",
    "freeze_rescales_per_episode",
    "freeze_rescaled_stream_pct",
    "promo_per_episode",
    "promo_delay_median",
    "promo_q_median",
    "promo_q_min",
    "fs_promo_per_episode",
    "fs_promo_q_median",
    "fs_promo_q_min",
    "fs_promo_delay_median",
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day37/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — fs_ramp.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert S.RAMP_STAGES == ((40, 12.0), (65, 10.0), (115, 8.0))
    assert S.RAMP2_STAGES == ((40, 12.0), (115, 8.0))
    assert S.RAMP3_STAGES == ((40, 10.0), (115, 8.0))
    assert S.RAMP_HORIZON == 200 and S.H400_HORIZON == 400
    assert S.RAMP_MIN_N == 40 and S.RAMP_THS == (8.0, 10.0, 12.0)
    assert S.REC37 == "S100RK_FSR_F1200"
    assert S.CORE37 == (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
        "S100RK_FSR_F1200",
        "S100RK_FSR2_F1200",
        "S100RK_FSR3_F1200",
        "S100RK_FSRH400_F1200",
    )
    assert len(S.CORE37) == 8 and len(S.STRENGTH_POL37) == 11
    assert S.STRENGTH_POL37[-3:] == (
        "S100RK_FS12_F1200",
        "S100RK_FSA_F1200",
        "S100RK_FS6_F1200",
    )
    assert S.CAL36_AMPS == (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
    assert S.CAL37_NS == (15, 40, 65, 90, 115, 140, 190)
    assert S.CAL36_N == 200 and S.CAL36_T == 1400
    assert S.CAL36_T0 == 1000 and S.CAL36_TFZ == 1050
    # 36편 상수·문을 그대로 물려받는다
    assert S.FS_SKIP == 10 and S.FS_HORIZON == 200 and S.FS_P_SAFE == 25
    assert S.THR == S36.THR and S.W0 == 200 and S.BLK_L == 10
    for name, stages, hor in (
        ("S100RK_FSR_F1200", S.RAMP_STAGES, 200),
        ("S100RK_FSR2_F1200", S.RAMP2_STAGES, 200),
        ("S100RK_FSR3_F1200", S.RAMP3_STAGES, 200),
        ("S100RK_FSRH400_F1200", S.RAMP_STAGES, 400),
    ):
        fl = S.FLAGS37[name]
        assert fl["fs"] == "ramp" and fl["fs_ramp"] == stages
        assert fl["fs_horizon"] == hor
        assert fl["scale"] == "v100c" and fl["fr"] == "full" and fl["fref"] is True
        assert fl["promo"] == "threshold" and fl["q_th"] == 8.0
        assert fl["p_safe"] == 25
    new = {
        "S100RK_FSR_F1200",
        "S100RK_FSR2_F1200",
        "S100RK_FSR3_F1200",
        "S100RK_FSRH400_F1200",
    }
    assert len(S.FLAGS37) == 47
    for name in S.FLAGS36:
        assert S.FLAGS37[name] == S.FLAGS36[name], name
        assert name not in new


def test_ramp_threshold_schedule() -> None:
    ns = np.array([15, 40, 65, 90, 115, 140, 190])
    th = S.ramp_threshold(ns, S.RAMP_STAGES)
    assert np.isinf(th[0])
    assert list(th[1:]) == [12.0, 10.0, 10.0, 8.0, 8.0, 8.0]
    th2 = S.ramp_threshold(ns, S.RAMP2_STAGES)
    assert list(th2[1:]) == [12.0, 12.0, 12.0, 8.0, 8.0, 8.0]
    th3 = S.ramp_threshold(ns, S.RAMP3_STAGES)
    assert list(th3[1:]) == [10.0, 10.0, 10.0, 8.0, 8.0, 8.0]
    # 스칼라도 배열처럼 — inf(15) → 12(40) → 8(115)
    assert np.isinf(float(S.ramp_threshold(15, S.RAMP_STAGES)))
    assert float(S.ramp_threshold(40, S.RAMP_STAGES)) == 12.0
    assert float(S.ramp_threshold(115, S.RAMP_STAGES)) == 8.0


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_day36_policies_delegate_to_day36() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    for pol in (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
    ):
        a = S.run_policy37(z, t1, pol, None, t2)
        b = S36.run_policy36(z, t1, pol, None, t2)
        for k in _METRIC_KEYS:
            assert a[k] == b[k], (pol, k)
        assert a["fs_promo_n_median"] is None
        assert a["fs_promo_q12_per_episode"] == 0.0
    a = S.run_policy37(z, t1, "S100RK_FS10_F1200", None, t2)
    assert a["alarm_pct"] == 2.3832
    assert S.run_policy37(z, t1, "S100RK_F1200", None, t2)["alarm_pct"] == 8.4946
    assert S.run_policy37(z, t1, "S100RK_FS_F1200", None, t2)["alarm_pct"] == 2.1793


def test_fsr_on_gap700_3sigma() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    r = S.run_policy37(z, t1, S.REC37, None, t2)
    assert r["alarm_pct"] == 2.2038 and r["late2_alarm_pct"] == 0.2083
    assert r["fs_promo_per_episode"] == 0.25 and r["promo_per_episode"] == 0.88
    assert r["fs_promo_q_median"] == 13.54 and r["fs_promo_q_min"] == 13.54
    assert r["fs_promo_n_median"] == 40.0
    assert r["fs_promo_q12_per_episode"] == 0.12
    assert r["fs_promo_q10_per_episode"] == 0.0
    assert r["fs_promo_q8_per_episode"] == 0.0
    assert r["detect2_200_pct"] == 100.0


def test_fsr_gap1300_promotes_at_q12_and_q10() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 1300))
    z, t1, _, t2 = S.gap_stream(1300, rng, 8, amp2=3.0)
    p = S.run_policy37(z, t1, "S100RK_P_F1200", None, t2)
    fs10 = S.run_policy37(z, t1, "S100RK_FS10_F1200", None, t2)
    fsr = S.run_policy37(z, t1, S.REC37, None, t2)
    assert p["alarm_pct"] == 8.5163 and p["late2_alarm_pct"] == 26.7917
    assert p["promo_per_episode"] == 0.0
    assert fs10["alarm_pct"] == 1.6522 and fs10["fs_promo_per_episode"] == 1.0
    assert fsr["alarm_pct"] == 1.7201 and fsr["fs_promo_per_episode"] == 1.0
    assert fsr["fs_promo_n_median"] == 52.5
    assert fsr["fs_promo_q_min"] == 10.29
    assert fsr["fs_promo_q12_per_episode"] == 0.5
    assert fsr["fs_promo_q10_per_episode"] == 0.5
    assert fsr["fs_promo_q8_per_episode"] == 0.0
    assert fsr["late2_alarm_pct"] == 0.0833 and fsr["detect2_200_pct"] == 100.0


def test_fsr_single_25_opens_late_at_q8() -> None:
    rng = np.random.default_rng(291001 + 900 + 25)
    z, t1 = S.single_stream37(2.5, rng, 8)
    fs10 = S.run_policy37(z, t1, "S100RK_FS10_F1200", None, None)
    fsr = S.run_policy37(z, t1, S.REC37, None, None)
    fs8 = S.run_policy37(z, t1, "S100RK_FS_F1200", None, None)
    assert fs10["alarm_pct"] == 1.4402 and fs10["fs_promo_per_episode"] == 0.38
    assert fsr["alarm_pct"] == 0.9158 and fsr["late_alarm_pct"] == 2.5417
    assert fsr["fs_promo_per_episode"] == 0.62
    assert fsr["fs_promo_n_median"] == 115.0
    assert fsr["fs_promo_delay_median"] == 125.0
    assert fsr["fs_promo_q_median"] == 8.4 and fsr["fs_promo_q_min"] == 8.32
    assert fsr["fs_promo_q12_per_episode"] == 0.0
    assert fsr["fs_promo_q10_per_episode"] == 0.25
    assert fsr["fs_promo_q8_per_episode"] == 0.38
    assert fs8["alarm_pct"] == 0.8913 and fs8["fs_promo_per_episode"] == 0.62
    assert fsr["detect_200_pct"] == 100.0


def test_fsr_single_20_waits_for_late_evidence() -> None:
    rng = np.random.default_rng(291001 + 900 + 20)
    z, t1 = S.single_stream37(2.0, rng, 8)
    fs10 = S.run_policy37(z, t1, "S100RK_FS10_F1200", None, None)
    fsr = S.run_policy37(z, t1, S.REC37, None, None)
    fs8 = S.run_policy37(z, t1, "S100RK_FS_F1200", None, None)
    assert fs10["alarm_pct"] == 1.1603
    assert fs10["fs_promo_per_episode"] == 0.0
    assert fsr["alarm_pct"] == 0.9647
    assert fsr["fs_promo_per_episode"] == 0.12
    assert fsr["fs_promo_n_median"] == 115.0
    assert fsr["fs_promo_q12_per_episode"] == 0.0
    assert fsr["fs_promo_q10_per_episode"] == 0.0
    assert fsr["fs_promo_q8_per_episode"] == 0.12
    assert fs8["alarm_pct"] == 0.9538
    assert fs8["fs_promo_delay_median"] == 50.0
    # 같은 2.0σ 에서 FSR 은 Q8 문턱에 닿아야 승격한다 — q 최소 8.79
    assert fsr["fs_promo_q_min"] == 8.79


def test_fsr_revert_3sigma_demotes_baseline() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700) + 30)
    z, t1, t3, t2 = S.S35.revert_stream35(3.0, rng, 8)
    p = S.run_policy37(z, t1, "S100RK_P_F1200", t3, t2)
    fs10 = S.run_policy37(z, t1, "S100RK_FS10_F1200", t3, t2)
    fsr = S.run_policy37(z, t1, S.REC37, t3, t2)
    assert p["alarm_pct"] == 9.337 and p["post_clear_alarm_pct"] == 25.7649
    assert fs10["alarm_pct"] == 2.163 and fs10["post_clear_alarm_pct"] == 1.1541
    assert fs10["rearm_pct"] == 75.0 and fs10["fs_promo_per_episode"] == 0.88
    assert fsr["alarm_pct"] == 1.9511 and fsr["post_clear_alarm_pct"] == 0.1476
    assert fsr["rearm_pct"] == 87.5 and fsr["fs_promo_per_episode"] == 1.0
    assert fsr["fs_promo_n_median"] == 40.0
    assert fsr["fs_promo_q12_per_episode"] == 0.75
    assert fsr["fs_promo_q10_per_episode"] == 0.12
    assert fsr["fs_promo_q8_per_episode"] == 0.12
    assert fsr["detect_200_pct"] == 100.0


def test_run_policy37_is_deterministic() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 1300))
    z, t1, _, t2 = S.gap_stream(1300, rng, 4, amp2=3.0)
    for pol in (S.REC37, "S100RK_FSR2_F1200", "S100RK_FSRH400_F1200"):
        assert S.run_policy37(z, t1, pol, None, t2) == S.run_policy37(
            z, t1, pol, None, t2
        )


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["ramp_stages"] == [[40, 12.0], [65, 10.0], [115, 8.0]]
    assert c["ramp2_stages"] == [[40, 12.0], [115, 8.0]]
    assert c["ramp3_stages"] == [[40, 10.0], [115, 8.0]]
    assert c["ramp_horizon"] == 200 and c["h400_horizon"] == 400
    assert c["ramp_min_n"] == 40
    assert c["ramp_ths"] == [8.0, 10.0, 12.0]
    assert c["rec_pol"] == "S100RK_FSR_F1200"
    assert c["core_pol"] == list(S.CORE37)
    assert c["strength_pol"] == list(S.STRENGTH_POL37)
    assert c["cal_ns"] == [15, 40, 65, 90, 115, 140, 190]
    assert c["cal_n"] == 200 and c["cal_t"] == 1400
    assert c["cal_t0"] == 1000 and c["cal_tfz"] == 1050
    assert res["seeds"]["base"] == 291001
    smp = res["samples"]
    assert smp["calibration_streams"] == 1200
    assert smp["calibration_checks"] == 8400
    assert smp["strength_ticks"] == 12144000
    assert smp["boundary_ticks"] == 28704000
    assert smp["single_ticks"] == 6624000
    assert smp["revert_ticks"] == 4416000
    assert smp["loop_ticks"] == 17664000
    assert smp["varfreeze_ticks"] == 6624000
    assert len(res["calibration"]["rows"]) == 6 * 7
    assert len(res["strength"]["rows"]) == 4 * 11
    assert len(res["boundary"]["rows"]) == 13 * 8
    assert len(res["single"]["rows"]) == 3 * 8
    assert len(res["revert"]["rows"]) == 2 * 8
    assert len(res["loop"]["rows"]) == 8 * 8
    assert len(res["varfreeze"]["rows"]) == 3 * 8
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    c = _run_json()["calibration"]
    rows = {(x["amp"], x["n"]): x for x in c["rows"]}
    th_exp = {
        15: None,
        40: 12.0,
        65: 10.0,
        90: 10.0,
        115: 8.0,
        140: 8.0,
        190: 8.0,
    }
    assert all(r["th"] == th_exp[r["n"]] for r in c["rows"])
    assert c["ramp_stages"] == [[40, 12.0], [65, 10.0], [115, 8.0]]
    assert rows[(0.0, 15)]["max"] == 2.18
    assert rows[(0.0, 40)]["q50"] == 0.31
    assert rows[(0.0, 40)]["pass_th"] == 0.0
    assert rows[(1.0, 40)]["q50"] == 1.72 and rows[(1.0, 40)]["pass_th"] == 0.0
    assert rows[(1.5, 40)]["max"] == 5.45
    assert rows[(1.5, 40)]["pass_th"] == 0.0
    assert rows[(2.0, 40)]["q50"] == 6.05
    assert rows[(2.0, 40)]["pass"] == {"6": 52.5, "8": 13.0, "10": 0.5, "12": 0.0}
    assert [rows[(2.0, n)]["pass_th"] for n in (40, 65, 90, 115, 140, 190)] == [
        0.0,
        0.0,
        0.0,
        5.0,
        4.0,
        2.0,
    ]
    assert rows[(2.5, 40)]["q50"] == 9.21
    assert rows[(2.5, 40)]["pass"]["8"] == 73.0
    assert [rows[(2.5, n)]["pass_th"] for n in (40, 65, 90, 115, 140, 190)] == [
        8.5,
        31.5,
        28.0,
        76.5,
        78.5,
        78.5,
    ]
    assert rows[(3.0, 40)]["q50"] == 13.39
    assert rows[(3.0, 40)]["pass"]["10"] == 97.0
    assert rows[(3.0, 40)]["pass"]["12"] == 72.0
    assert [rows[(3.0, n)]["pass_th"] for n in (40, 65, 90, 115, 140, 190)] == [
        72.0,
        99.0,
        99.0,
        100.0,
        100.0,
        100.0,
    ]
    assert rows[(3.0, 115)]["pass"]["10"] == 99.5
    assert rows[(3.0, 190)]["pass"]["12"] == 80.5
    assert rows[(2.5, 115)]["q50"] == 9.01
    # 36편과 겹치는 (2.5, 40) pass8 · (1.5, 40) max 는 그대로다
    assert rows[(2.5, 40)]["q95"] == 12.54
    assert rows[(1.5, 40)]["q95"] == 4.97


def test_recorded_strength_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    fsr = "S100RK_FSR_F1200"
    assert st[(3.0, "S100RK_F1200")]["alarm_pct"] == 7.421
    assert st[(3.0, "S100RK_F1200")]["late2_alarm_pct"] == 22.4611
    assert st[(3.0, "S100RK_P_F1200")]["alarm_pct"] == 1.7957
    assert st[(3.0, "S100RK_P_F1200")]["late2_alarm_pct"] == 0.15
    assert st[(3.0, "S100RK_FS10_F1200")]["alarm_pct"] == 1.6496
    assert st[(3.0, "S100RK_FS10_F1200")]["fs_promo_per_episode"] == 0.1
    r3 = st[(3.0, fsr)]
    assert r3["alarm_pct"] == 1.6312 and r3["late2_alarm_pct"] == 0.1833
    assert r3["fs_promo_per_episode"] == 0.15 and r3["promo_per_episode"] == 0.93
    assert r3["fs_promo_q_min"] == 10.24 and r3["fs_promo_q_max"] == 14.78
    assert r3["fs_promo_n_median"] == 40.0
    assert st[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.4728
    assert st[(3.0, "S100RK_FS12_F1200")]["alarm_pct"] == 1.7957
    assert st[(3.0, "S100RK_FS12_F1200")]["fs_promo_per_episode"] == 0.0
    assert st[(3.0, "S100RK_FSA_F1200")]["alarm_pct"] == 0.7543
    assert st[(3.0, "S100RK_FSA_F1200")]["fs_promo_per_episode"] == 3.95
    assert st[(3.0, "S100RK_FS6_F1200")]["alarm_pct"] == 1.1783
    assert st[(2.0, "S100RK_FS10_F1200")]["alarm_pct"] == 2.7149
    assert st[(2.0, "S100RK_FS10_F1200")]["late2_alarm_pct"] == 4.3778
    assert st[(2.0, fsr)]["alarm_pct"] == 2.6627
    assert st[(2.0, fsr)]["late2_alarm_pct"] == 4.3056
    assert st[(2.0, fsr)]["fs_promo_per_episode"] == 0.08
    assert st[(2.0, "S100RK_FS_F1200")]["alarm_pct"] == 2.4906
    assert st[(2.0, "S100RK_P_F1200")]["alarm_pct"] == 2.85
    assert st[(1.5, "S100RK_FS10_F1200")]["alarm_pct"] == 1.9174
    assert st[(1.5, fsr)]["alarm_pct"] == 1.8848
    assert st[(1.5, fsr)]["late2_alarm_pct"] == 1.7389
    assert st[(1.5, fsr)]["detect2_200_pct"] == 98.33
    assert st[(1.5, "S100RK_FS_F1200")]["alarm_pct"] == 1.7127
    assert st[(1.5, "S100RK_FSA_F1200")]["detect2_200_pct"] == 78.33
    assert st[(1.0, "S100RK_FS10_F1200")]["alarm_pct"] == 2.7196
    assert st[(1.0, fsr)]["alarm_pct"] == 2.6938
    assert st[(1.0, fsr)]["detect2_200_pct"] == 95.0
    assert st[(1.0, "S100RK_FS10_F1200")]["detect2_200_pct"] == 96.67
    assert st[(1.0, "S100RK_FS_F1200")]["detect2_200_pct"] == 90.0
    assert st[(1.0, "S100RK_FS12_F1200")]["detect2_200_pct"] == 100.0
    assert st[(1.0, "S100RK_FS6_F1200")]["detect2_200_pct"] == 73.33
    assert st[(1.0, "S100RK_FSA_F1200")]["detect2_200_pct"] == 45.0
    for a in (1.0, 1.5, 2.0, 3.0):
        assert st[(a, fsr)]["alarm_pct"] < st[(a, "S100RK_FS10_F1200")]["alarm_pct"]


def test_recorded_boundary_claims() -> None:
    res = _run_json()
    bl = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    fsr = "S100RK_FSR_F1200"
    assert bl[(1300, "S100RK_P_F1200")]["alarm_pct"] == 8.1308
    assert bl[(1300, "S100RK_P_F1200")]["late2_alarm_pct"] == 25.7667
    assert bl[(1300, "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    assert bl[(1300, "S100RK_FS10_F1200")]["alarm_pct"] == 1.7388
    assert bl[(1300, "S100RK_FS10_F1200")]["late2_alarm_pct"] == 0.1833
    r = bl[(1300, fsr)]
    assert r["alarm_pct"] == 1.6935 and r["late2_alarm_pct"] == 0.2056
    assert r["fs_promo_per_episode"] == 1.05 and r["fs_promo_n_median"] == 40.0
    assert r["fs_promo_q_min"] == 10.35 and r["fs_promo_q_max"] == 19.85
    assert r["fs_promo_q12_per_episode"] == 0.7 and r["fs_promo_q10_per_episode"] == 0.3
    assert r["detect2_200_pct"] == 100.0
    assert bl[(1400, fsr)]["alarm_pct"] == 1.8301
    assert bl[(1400, fsr)]["late2_alarm_pct"] == 0.1889
    assert bl[(1400, "S100RK_FS10_F1200")]["late2_alarm_pct"] == 0.4167
    assert bl[(1500, fsr)]["alarm_pct"] == 1.7228
    assert bl[(1500, fsr)]["late2_alarm_pct"] == 0.0944
    assert bl[(1500, "S100RK_FS10_F1200")]["late2_alarm_pct"] == 0.65
    assert bl[(1200, "S100RK_FS10_F1200")]["alarm_pct"] == 2.4851
    r12 = bl[(1200, fsr)]
    assert r12["alarm_pct"] == 2.4232 and r12["late2_alarm_pct"] == 1.6
    assert r12["fs_promo_per_episode"] == 0.08
    assert r12["fs_promo_n_median"] == 115.0 and r12["fs_promo_q_median"] == 8.8
    assert bl[(1200, "S100RK_FS_F1200")]["alarm_pct"] == 2.2149
    assert bl[(300, fsr)]["alarm_pct"] == 1.9083
    assert bl[(600, fsr)]["alarm_pct"] == 1.7663
    assert bl[(700, fsr)]["alarm_pct"] == 1.6312
    assert bl[(1000, fsr)]["alarm_pct"] == 1.929
    assert bl[(1100, fsr)]["alarm_pct"] == 1.779
    assert bl[(300, "S100RK_FS10_F1200")]["alarm_pct"] == 2.0
    assert bl[(500, fsr)]["alarm_pct"] == 1.8833
    assert bl[(500, "S100RK_FS10_F1200")]["alarm_pct"] == 1.8819
    gaps = res["boundary"]["gaps"]
    assert len(gaps) == 13
    wins = sum(
        bl[(g, fsr)]["alarm_pct"] < bl[(g, "S100RK_FS10_F1200")]["alarm_pct"]
        for g in gaps
    )
    assert wins == 12
    assert bl[(1300, "S100RK_FSR2_F1200")]["alarm_pct"] == 1.737
    assert bl[(1300, "S100RK_FSR3_F1200")]["alarm_pct"] == 1.6605
    assert bl[(1300, "S100RK_FSRH400_F1200")]["alarm_pct"] == 1.6609
    assert bl[(1300, "S100RK_FS_F1200")]["alarm_pct"] == 1.5406


def test_recorded_single_claims() -> None:
    res = _run_json()
    sg = {(x["amp2"], x["policy"]): x for x in res["single"]["rows"]}
    fsr = "S100RK_FSR_F1200"
    b3 = sg[(3.0, "S100RK_F1200")]
    assert b3["alarm_pct"] == 6.367 and b3["late_alarm_pct"] == 23.5333
    d3 = sg[(3.0, "S100RK_FS10_F1200")]
    assert d3["alarm_pct"] == 0.7775 and d3["late_alarm_pct"] == 0.9
    f3 = sg[(3.0, fsr)]
    assert f3["alarm_pct"] == 0.7678 and f3["late_alarm_pct"] == 0.7056
    assert f3["fs_promo_per_episode"] == 1.0 and f3["fs_promo_n_median"] == 40.0
    assert f3["fs_promo_q12_per_episode"] == 0.67
    assert f3["fs_promo_q10_per_episode"] == 0.3
    assert f3["fs_promo_q8_per_episode"] == 0.03
    assert f3["fs_promo_q_min"] == 8.89 and f3["fs_promo_q_max"] == 19.6
    assert sg[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 0.7225
    assert sg[(3.0, "S100RK_FSR3_F1200")]["alarm_pct"] == 0.7355
    d25 = sg[(2.5, "S100RK_FS10_F1200")]
    assert d25["alarm_pct"] == 1.6178 and d25["late_alarm_pct"] == 5.5944
    assert d25["fs_promo_per_episode"] == 0.4
    assert d25["freeze_pct"] == 18.23 and d25["mean_freeze_len"] == 887.3
    f25 = sg[(2.5, fsr)]
    assert f25["alarm_pct"] == 0.808 and f25["late_alarm_pct"] == 1.8944
    assert f25["fs_promo_per_episode"] == 0.77
    assert f25["fs_promo_n_median"] == 115.0
    assert f25["fs_promo_delay_median"] == 125.0
    assert f25["fs_promo_q_median"] == 9.35
    assert f25["fs_promo_q_min"] == 8.02 and f25["fs_promo_q_max"] == 14.55
    assert f25["fs_promo_q12_per_episode"] == 0.07
    assert f25["fs_promo_q10_per_episode"] == 0.25
    assert f25["fs_promo_q8_per_episode"] == 0.45
    assert f25["freeze_pct"] == 8.59 and f25["mean_freeze_len"] == 589.1
    assert f25["frozen_pct"] == 100.0 and f25["detect_200_pct"] == 100.0
    assert sg[(2.5, "S100RK_FS_F1200")]["alarm_pct"] == 0.5696
    assert sg[(2.5, "S100RK_FS_F1200")]["late_alarm_pct"] == 1.2222
    assert sg[(2.5, "S100RK_FSR2_F1200")]["alarm_pct"] == 0.8409
    assert sg[(2.5, "S100RK_FSR3_F1200")]["alarm_pct"] == 0.7819
    assert sg[(2.5, "S100RK_FSRH400_F1200")]["alarm_pct"] == 0.7167
    assert sg[(2.5, "S100RK_FSRH400_F1200")]["late_alarm_pct"] == 1.4333
    d20 = sg[(2.0, "S100RK_FS10_F1200")]
    assert d20["alarm_pct"] == 1.3696 and d20["fs_promo_per_episode"] == 0.0
    f20 = sg[(2.0, fsr)]
    assert f20["alarm_pct"] == 1.308 and f20["fs_promo_per_episode"] == 0.03
    assert f20["fs_promo_n_median"] == 115.0
    assert f20["fs_promo_q8_per_episode"] == 0.03
    assert sg[(2.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.1333
    assert sg[(2.0, "S100RK_FS_F1200")]["fs_promo_per_episode"] == 0.13
    assert sg[(2.0, "S100RK_FSR2_F1200")]["alarm_pct"] == 1.308
    assert sg[(2.0, "S100RK_FSR3_F1200")]["alarm_pct"] == 1.308
    assert sg[(2.0, "S100RK_FSRH400_F1200")]["alarm_pct"] == 1.2797
    assert sg[(2.0, "S100RK_FSRH400_F1200")]["fs_promo_per_episode"] == 0.05


def test_recorded_revert_claims() -> None:
    res = _run_json()
    rv = {(x["amp2"], x["policy"]): x for x in res["revert"]["rows"]}
    fsr = "S100RK_FSR_F1200"
    assert rv[(3.0, "S100RK_F1200")]["alarm_pct"] == 6.9844
    assert rv[(3.0, "S100RK_F1200")]["post_clear_alarm_pct"] == 5.9607
    assert rv[(3.0, "S100RK_P_F1200")]["alarm_pct"] == 6.5105
    assert rv[(3.0, "S100RK_P_F1200")]["post_clear_alarm_pct"] == 15.7575
    d3 = rv[(3.0, "S100RK_FS10_F1200")]
    assert d3["alarm_pct"] == 2.3373 and d3["post_clear_alarm_pct"] == 1.0759
    assert d3["fs_promo_per_episode"] == 0.67 and d3["rearm_pct"] == 76.7
    f3 = rv[(3.0, fsr)]
    assert f3["alarm_pct"] == 2.1239 and f3["post_clear_alarm_pct"] == 0.8575
    assert f3["fs_promo_per_episode"] == 0.9 and f3["rearm_pct"] == 78.3
    assert f3["late2_alarm_pct"] == 0.1722 and f3["promo_per_episode"] == 1.18
    assert f3["fs_promo_q12_per_episode"] == 0.48
    assert f3["fs_promo_q10_per_episode"] == 0.2
    assert f3["fs_promo_q8_per_episode"] == 0.02
    assert f3["fs_promo_n_median"] == 40.0
    assert f3["fs_promo_q_min"] == 9.52 and f3["fs_promo_q_max"] == 20.71
    assert rv[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.9895
    assert rv[(3.0, "S100RK_FS_F1200")]["post_clear_alarm_pct"] == 0.8557
    assert rv[(3.0, "S100RK_FSR2_F1200")]["alarm_pct"] == 2.1583
    assert rv[(3.0, "S100RK_FSR3_F1200")]["alarm_pct"] == 2.1011
    d2 = rv[(2.0, "S100RK_FS10_F1200")]
    assert d2["alarm_pct"] == 2.6877 and d2["post_clear_alarm_pct"] == 1.2486
    assert d2["fs_promo_per_episode"] == 0.02 and d2["rearm_pct"] == 81.7
    f2 = rv[(2.0, fsr)]
    assert f2["alarm_pct"] == 2.6062 and f2["post_clear_alarm_pct"] == 1.2467
    assert f2["fs_promo_per_episode"] == 0.07 and f2["rearm_pct"] == 81.7
    assert rv[(2.0, "S100RK_FS_F1200")]["alarm_pct"] == 2.3877
    assert rv[(2.0, "S100RK_FS_F1200")]["post_clear_alarm_pct"] == 0.8831
    assert rv[(2.0, "S100RK_P_F1200")]["alarm_pct"] == 2.7232
    assert rv[(2.0, "S100RK_F1200")]["alarm_pct"] == 2.5337


def test_recorded_loop_and_varfreeze_claims() -> None:
    res = _run_json()
    fsr = "S100RK_FSR_F1200"
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    for scen, v in (
        ("null", 0.1355),
        ("drift_002", 0.2395),
        ("drift_004", 0.9442),
        ("var_drift", 0.2797),
    ):
        for pol in res["loop"]["policies"]:
            assert lp[(scen, pol)]["alarm_pct"] == v
            assert lp[(scen, pol)]["fs_promo_per_episode"] == 0.0
    assert lp[("step", "S100RK_FS10_F1200")]["alarm_pct"] == 1.2841
    assert lp[("step", "S100RK_FS10_F1200")]["fs_promo_per_episode"] == 0.02
    fs = lp[("step", fsr)]
    assert fs["alarm_pct"] == 1.2312 and fs["fs_promo_per_episode"] == 0.05
    assert fs["fs_promo_n_median"] == 115.0
    assert fs["fs_promo_q8_per_episode"] == 0.05
    assert lp[("step", "S100RK_FS_F1200")]["alarm_pct"] == 1.1522
    assert lp[("step", "S100RK_FSR3_F1200")]["alarm_pct"] == 1.1888
    assert lp[("step_clear", "S100RK_FS10_F1200")]["alarm_pct"] == 1.0884
    assert lp[("step_clear", "S100RK_FS10_F1200")]["post_clear_alarm_pct"] == 0.2646
    sc = lp[("step_clear", fsr)]
    assert sc["alarm_pct"] == 1.1116 and sc["post_clear_alarm_pct"] == 0.4277
    assert sc["rearm_pct"] == 90.0
    assert lp[("step_clear", "S100RK_FS_F1200")]["alarm_pct"] == 0.9917
    assert lp[("step_clear", "S100RK_FS_F1200")]["post_clear_alarm_pct"] == 0.4712
    ds = lp[("drift_step", fsr)]
    assert ds["alarm_pct"] == 1.408 and ds["detect_200_pct"] == 96.67
    assert ds["fs_promo_n_median"] == 65.0 and ds["fs_promo_per_episode"] == 0.9
    assert lp[("drift_step", "S100RK_FS10_F1200")]["alarm_pct"] == 1.3826
    assert lp[("drift_step", "S100RK_FS_F1200")]["detect_200_pct"] == 95.0
    assert lp[("drift_step", "S100RK_F1200")]["alarm_pct"] == 1.3391
    st = lp[("step_two", fsr)]
    assert st["alarm_pct"] == 2.3428 and st["late2_alarm_pct"] == 4.05
    assert st["fs_promo_per_episode"] == 0.12 and st["fs_promo_n_median"] == 115.0
    assert lp[("step_two", "S100RK_FS10_F1200")]["alarm_pct"] == 2.4391
    assert lp[("step_two", "S100RK_FS_F1200")]["alarm_pct"] == 2.1833
    vf = {(x["scenario"], x["policy"]): x for x in res["varfreeze"]["rows"]}
    assert vf[("var_step", "S100RK_FS10_F1200")]["alarm_pct"] == 1.4
    assert vf[("var_step", fsr)]["alarm_pct"] == 1.3772
    assert vf[("var_step", fsr)]["fs_promo_n_median"] == 65.0
    assert vf[("var_step", "S100RK_FS_F1200")]["alarm_pct"] == 1.2058
    assert vf[("var_step", "S100RK_F1200")]["alarm_pct"] == 1.4862
    assert vf[("var_step_3", "S100RK_FS10_F1200")]["alarm_pct"] == 0.8536
    v3 = vf[("var_step_3", fsr)]
    assert v3["alarm_pct"] == 0.7975 and v3["fs_promo_per_episode"] == 1.0
    assert v3["fs_promo_n_median"] == 40.0
    assert v3["fs_promo_q12_per_episode"] == 0.83
    assert vf[("var_step_3", "S100RK_FS_F1200")]["alarm_pct"] == 0.7826
    assert vf[("var_step_g700", "S100RK_P_F1200")]["alarm_pct"] == 1.9848
    assert vf[("var_step_g700", "S100RK_FS10_F1200")]["alarm_pct"] == 1.9478
    vg = vf[("var_step_g700", fsr)]
    assert vg["alarm_pct"] == 1.9083 and vg["late2_alarm_pct"] == 2.45
    assert vg["fs_promo_per_episode"] == 0.05
    assert vf[("var_step_g700", "S100RK_FS_F1200")]["alarm_pct"] == 1.8279


def test_gate37_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g37.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 48


def test_gate37_turns_red_when_single_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["single"]["rows"]:
        if row["amp2"] == 2.5 and row["policy"] == "S100RK_FSR_F1200":
            row["alarm_pct"] = 1.6178
    rep = g37.evaluate(res)
    assert not rep["sections"]["single"]["green"] and not rep["green"]


def test_gate37_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1300 and row["policy"] == "S100RK_FSR_F1200":
            row["late2_alarm_pct"] = 25.7667
    rep = g37.evaluate(res)
    assert not rep["sections"]["bnd"]["green"] and not rep["green"]


def test_gate37_turns_red_when_calib_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["calibration"]["rows"]:
        if row["amp"] == 2.0 and row["n"] == 115:
            row["pass_th"] = 0.0
    rep = g37.evaluate(res)
    assert not rep["sections"]["calib"]["green"] and not rep["green"]
