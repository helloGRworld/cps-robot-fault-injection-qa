"""36편 — 동결 시작 계단 승격(동결을 부른 계단에도 같은 크기 문턱을 달아 오르면 올리고
내리면 내린다 · gap 1,300~1,500 · 되돌림 · 단일 계단) 단위 테스트.

지키는 것:
  · 새 상수 — FS_Q_TH 8.0 · FS_P_SAFE 25 · FS_SKIP 10 · FS_HORIZON 200 ·
    문턱 6/8/10/12 ·
    P_SAFE 25/50/100 · 추천 FS10 · 코어 7정책 · 세기 10정책
  · 새 정책 8개 플래그 — FS(threshold 8) · FS6 · FS10(추천 · 10) · FS12 · FS50 · FS100 ·
    FSA(always 0) · S(동결 시작 문만) · 35편 정책은 fs=None 위임
  · 35편 run_policy35 위임은 같은 수치 · FS10 은 gap 1,300·단일 3.0σ·되돌림 3.0σ
    에서 문을 열고 2.0σ 단일은 그대로 둔다 · 관측 수명(200틱)이 후보를 버린다 · 결정론
  · 기록된 실행의 수치, gate36 이 48/48 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day35 import step_promote as S35
    from experiments.physical_ai.day36 import freeze_start_promote as S
    from experiments.physical_ai.day36 import gate36 as g36
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai.day35 import (  # type: ignore
        step_promote as S35,
    )
    from experiments.physical_ai.day36 import (  # type: ignore
        freeze_start_promote as S,
    )
    from experiments.physical_ai.day36 import gate36 as g36  # type: ignore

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
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day36/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — freeze_start_promote.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert S.FS_Q_TH == 8.0 and S.FS_P_SAFE == 25
    assert S.FS_SKIP == 10 and S.FS_HORIZON == 200
    assert S.FS_QTHS == (6.0, 8.0, 10.0, 12.0)
    assert S.FS_SAFES == (25, 50, 100)
    assert S.FS_MODES == ("threshold", "always")
    assert S.REC36 == "S100RK_FS10_F1200"
    assert S.CORE36 == (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
        "S100RK_FS12_F1200",
        "S100RK_S_F1200",
        "S100RK_FSA_F1200",
    )
    assert len(S.STRENGTH_POL36) == 10
    assert S.STRENGTH_POL36[-3:] == (
        "S100RK_FS6_F1200",
        "S100RK_FS50_F1200",
        "S100RK_FS100_F1200",
    )
    assert S.SINGLE_AMPS == (2.0, 2.5, 3.0)
    assert S.SINGLE_T_RANGE == (1800, 2200)
    assert S.CAL36_AMPS == (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
    assert S.CAL36_NS == (15, 40, 65, 115, 190)
    assert S.CAL36_N == 200 and S.CAL36_T == 1400
    assert S.CAL36_T0 == 1000 and S.CAL36_TFZ == 1050
    # 35편 상수·문을 그대로 물려받는다
    assert S.Q_TH == S35.Q_TH == 8.0 and S.P_SAFE == S35.P_SAFE == 25
    assert S.THR == S35.THR and S.W0 == 200 and S.BLK_L == 10
    assert S.EARLY_MARGIN == 100 and S.EARLY_MIN == 100 and S.EARLY_QCL == 100.0
    assert S.LARGE_AMP35 == 3.0 and S.REVERT_LEN == 800
    for name, fs, qth, safe in (
        ("S100RK_FS_F1200", "threshold", 8.0, 25),
        ("S100RK_FS6_F1200", "threshold", 6.0, 25),
        ("S100RK_FS10_F1200", "threshold", 10.0, 25),
        ("S100RK_FS12_F1200", "threshold", 12.0, 25),
        ("S100RK_FS50_F1200", "threshold", 8.0, 50),
        ("S100RK_FS100_F1200", "threshold", 8.0, 100),
        ("S100RK_FSA_F1200", "always", 0.0, 25),
        ("S100RK_S_F1200", "threshold", 8.0, 25),
    ):
        fl = S.FLAGS36[name]
        assert fl["fs"] == fs and fl["fs_qth"] == qth and fl["fs_safe"] == safe
        assert fl["scale"] == "v100c" and fl["fr"] == "full" and fl["fref"] is True
    assert S.FLAGS36[S.REC36]["promo"] == "threshold"
    assert S.FLAGS36[S.REC36]["q_th"] == 8.0
    assert S.FLAGS36[S.REC36]["p_safe"] == 25
    assert S.FLAGS36["S100RK_S_F1200"]["promo"] is None
    assert S.FLAGS36["S100RK_FSA_F1200"]["promo"] == "threshold"
    new = {
        "S100RK_FS_F1200",
        "S100RK_FS6_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS12_F1200",
        "S100RK_FS50_F1200",
        "S100RK_FS100_F1200",
        "S100RK_FSA_F1200",
        "S100RK_S_F1200",
    }
    for name in S.FLAGS36:
        if name not in new:
            assert S.FLAGS36[name]["fs"] is None
    assert len(S.FLAGS36) == 43


def test_single_stream36_levels_and_times() -> None:
    zz, t1 = S.single_stream36(2.5, np.random.default_rng(5), 6)
    assert zz.shape == (6, S.T_C, S.D)
    assert (t1 >= 1800).all() and (t1 < 2200).all()
    rg = np.random.default_rng(5)
    z0 = S.D25.gen_ar1(rg, 6, S.T_C, S.PHI)
    t1b = rg.integers(1800, 2200, size=6)
    assert np.array_equal(t1, t1b)
    for i in range(6):
        assert np.allclose(zz[i, : t1[i]] - z0[i, : t1[i]], 0.0)
        assert np.allclose(zz[i, t1[i] :, 0] - z0[i, t1[i] :, 0], 2.5)
        assert np.allclose(zz[i, t1[i] :, 1:] - z0[i, t1[i] :, 1:], 0.0)


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_base_policy_delegates_to_day35() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    a = S.run_policy36(z, t1, "S100RK_F1200", None, t2)
    base35 = S35.run_policy35(z, t1, "S100RK_F1200", None, t2)
    b = S35.run_policy35(z, t1, "S100RK_P_F1200", None, t2)
    for k in _METRIC_KEYS:
        assert a.get(k) == base35.get(k), k
    assert a["alarm_pct"] == 8.4946 and base35["alarm_pct"] == 8.4946
    assert b["alarm_pct"] == 2.3832
    for k in (
        "fs_promo_per_episode",
        "fs_promo_stream_pct",
        "fs_promo_attempt_per_episode",
        "fs_promo_reject_per_episode",
        "fs_drop_per_episode",
    ):
        assert a[k] == 0.0, k
    assert a["fs_promo_delay_median"] is None and a["fs_promo_q_median"] is None


def test_fs10_opens_gap_1300_where_p_is_zero() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 1300))
    z, t1, _, t2 = S.gap_stream(1300, rng, 8, amp2=3.0)
    base = S.run_policy36(z, t1, "S100RK_F1200", None, t2)
    p = S.run_policy36(z, t1, "S100RK_P_F1200", None, t2)
    fs10 = S.run_policy36(z, t1, S.REC36, None, t2)
    fs8 = S.run_policy36(z, t1, "S100RK_FS_F1200", None, t2)
    sonly = S.run_policy36(z, t1, "S100RK_S_F1200", None, t2)
    assert base["alarm_pct"] == 8.5163 and base["late2_alarm_pct"] == 26.7917
    assert p["alarm_pct"] == base["alarm_pct"] and p["promo_per_episode"] == 0.0
    assert fs10["alarm_pct"] == 1.6522 and fs10["late2_alarm_pct"] == 0.0833
    assert fs10["fs_promo_per_episode"] == 1.0
    assert fs10["fs_promo_q_median"] == 12.56 and fs10["fs_promo_q_min"] == 10.55
    assert fs10["fs_promo_delay_median"] == 50.0
    assert fs10["detect2_200_pct"] == 100.0
    assert fs10["promo_per_episode"] == 0.0
    assert fs8["alarm_pct"] == 2.1875 and fs8["fs_promo_q_min"] == 8.16
    assert sonly["alarm_pct"] == fs8["alarm_pct"]
    assert fs10["fs_promo_q_min"] > fs8["fs_promo_q_min"]
    assert fs10["fs_drop_per_episode"] > 0.0


def test_fs10_single_3sigma_and_2sigma() -> None:
    rng = np.random.default_rng(291001 + 900 + 30)
    z, t1 = S.single_stream36(3.0, rng, 8)
    base = S.run_policy36(z, t1, "S100RK_F1200", None, None)
    fs10 = S.run_policy36(z, t1, S.REC36, None, None)
    fs12 = S.run_policy36(z, t1, "S100RK_FS12_F1200", None, None)
    assert base["alarm_pct"] == 5.2663 and base["late_alarm_pct"] == 19.3333
    assert fs10["alarm_pct"] == 0.5761 and fs10["late_alarm_pct"] == 0.5
    assert fs10["fs_promo_per_episode"] == 0.88
    assert fs10["fs_promo_q_median"] == 13.17 and fs10["fs_promo_q_min"] == 10.52
    assert fs10["detect_200_pct"] == 100.0 and fs12["alarm_pct"] == 1.1413
    # 2.0σ 단일 계단은 FS10 이 그대로 둔다 (문턱 10 은 꼬리 0.5 %)
    rg = np.random.default_rng(291001 + 900 + 20)
    z2, t2 = S.single_stream36(2.0, rg, 8)
    a = S.run_policy36(z2, t2, "S100RK_F1200", None, None)
    b = S.run_policy36(z2, t2, S.REC36, None, None)
    assert b["alarm_pct"] == a["alarm_pct"]
    assert b["fs_promo_per_episode"] == 0.0
    assert b["fs_drop_per_episode"] > 0.0


def test_fs10_revert_demotes_baseline() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700) + 30)
    z, t1, t3, t2 = S35.revert_stream35(3.0, rng, 8)
    p = S.run_policy36(z, t1, "S100RK_P_F1200", t3, t2)
    fs10 = S.run_policy36(z, t1, S.REC36, t3, t2)
    base = S.run_policy36(z, t1, "S100RK_F1200", t3, t2)
    assert base["alarm_pct"] == 7.4484 and base["post_clear_alarm_pct"] == 9.5142
    assert p["alarm_pct"] == 9.337 and p["post_clear_alarm_pct"] == 25.7649
    assert fs10["alarm_pct"] == 2.163 and fs10["post_clear_alarm_pct"] == 1.1541
    assert fs10["late2_alarm_pct"] == 0.2917
    assert fs10["fs_promo_per_episode"] == 0.88
    assert fs10["promo_per_episode"] == 1.0
    assert fs10["detect_200_pct"] == 100.0


def test_run_policy36_is_deterministic() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 1300))
    z, t1, _, t2 = S.gap_stream(1300, rng, 4, amp2=3.0)
    for pol in ("S100RK_F1200", S.REC36, "S100RK_FS_F1200", "S100RK_FSA_F1200"):
        assert S.run_policy36(z, t1, pol, None, t2) == S.run_policy36(
            z, t1, pol, None, t2
        )


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["fs_q_th"] == 8.0 and c["fs_p_safe"] == 25
    assert c["fs_q_ths"] == [6.0, 8.0, 10.0, 12.0]
    assert c["fs_safes"] == [25, 50, 100]
    assert c["fs_modes"] == ["threshold", "always"]
    assert c["fs_skip"] == 10 and c["fs_horizon"] == 200
    assert c["rec_pol"] == "S100RK_FS10_F1200"
    assert c["core_pol"] == list(S.CORE36)
    assert c["strength_pol"] == list(S.STRENGTH_POL36)
    assert c["large_amp"] == 3.0 and c["revert_len"] == 800
    assert c["revert_gap"] == 700 and c["revert_amps"] == [2.0, 3.0]
    assert c["single_amps"] == [2.0, 2.5, 3.0]
    assert c["single_t_range"] == [1800, 2200]
    assert c["cal_n"] == 200 and c["cal_t"] == 1400
    assert c["cal_t0"] == 1000 and c["cal_tfz"] == 1050
    assert res["seeds"]["base"] == 291001
    smp = res["samples"]
    assert smp["calibration_streams"] == 1200
    assert smp["calibration_checks"] == 6000
    assert smp["strength_ticks"] == 11040000
    assert smp["boundary_ticks"] == 25116000
    assert smp["single_ticks"] == 5796000
    assert smp["revert_ticks"] == 3864000
    assert smp["loop_ticks"] == 15456000
    assert smp["varfreeze_ticks"] == 5796000
    assert len(res["calibration"]["rows"]) == 6 * 5
    assert len(res["strength"]["rows"]) == 4 * 10
    assert len(res["boundary"]["rows"]) == 13 * 7
    assert len(res["single"]["rows"]) == 3 * 7
    assert len(res["revert"]["rows"]) == 2 * 7
    assert len(res["loop"]["rows"]) == 8 * 7
    assert len(res["varfreeze"]["rows"]) == 3 * 7
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    c = _run_json()["calibration"]
    rows = {(x["amp"], x["n"]): x for x in c["rows"]}
    assert rows[(0.0, 15)]["max"] == 2.18
    assert rows[(0.0, 15)]["pass"] == {"6": 0.0, "8": 0.0, "10": 0.0, "12": 0.0}
    assert rows[(1.0, 40)]["q50"] == 1.72
    assert rows[(1.5, 40)]["q50"] == 3.47 and rows[(1.5, 40)]["max"] == 5.45
    assert rows[(1.5, 15)]["max"] == 8.32
    assert rows[(2.0, 40)]["q50"] == 6.05 and rows[(2.0, 40)]["q95"] == 8.92
    assert rows[(2.0, 40)]["pass"] == {"6": 52.5, "8": 13.0, "10": 0.5, "12": 0.0}
    assert rows[(2.5, 40)]["q50"] == 9.21
    assert rows[(2.5, 40)]["pass"]["8"] == 73.0
    assert rows[(2.5, 40)]["pass"]["10"] == 37.5
    assert rows[(3.0, 40)]["q50"] == 13.39 and rows[(3.0, 40)]["q05"] == 10.2
    assert rows[(3.0, 40)]["pass"]["8"] == 100.0
    assert rows[(3.0, 40)]["pass"]["10"] == 97.0
    assert rows[(3.0, 40)]["pass"]["12"] == 72.0
    assert rows[(3.0, 15)]["q50"] == 13.55
    assert [rows[(a, 40)]["q50"] for a in (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)] == [
        0.31, 1.72, 3.47, 6.05, 9.21, 13.39
    ]


def test_recorded_strength_and_boundary_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    assert st[(3.0, "S100RK_F1200")]["alarm_pct"] == 7.421
    assert st[(3.0, "S100RK_F1200")]["late2_alarm_pct"] == 22.4611
    assert st[(3.0, "S100RK_P_F1200")]["alarm_pct"] == 1.7957
    assert st[(3.0, "S100RK_P_F1200")]["late2_alarm_pct"] == 0.15
    f3 = st[(3.0, S.REC36)]
    assert f3["alarm_pct"] == 1.6496 and f3["late2_alarm_pct"] == 0.1778
    assert f3["fs_promo_per_episode"] == 0.1 and f3["promo_per_episode"] == 0.97
    assert f3["fs_promo_q_median"] == 11.49 and f3["fs_promo_q_min"] == 10.04
    assert f3["fs_promo_delay_median"] == 50.0
    assert st[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.4728
    assert st[(3.0, "S100RK_FS12_F1200")]["alarm_pct"] == 1.7957
    assert st[(3.0, "S100RK_FS12_F1200")]["fs_promo_per_episode"] == 0.0
    assert st[(3.0, "S100RK_FS50_F1200")]["alarm_pct"] == 1.6116
    assert st[(3.0, "S100RK_FS100_F1200")]["alarm_pct"] == 1.6667
    assert st[(3.0, "S100RK_FSA_F1200")]["alarm_pct"] == 0.7543
    assert st[(2.0, "S100RK_F1200")]["alarm_pct"] == 2.9435
    assert st[(2.0, "S100RK_P_F1200")]["alarm_pct"] == 2.85
    assert st[(2.0, S.REC36)]["alarm_pct"] == 2.7149
    assert st[(2.0, S.REC36)]["fs_promo_per_episode"] == 0.07
    assert st[(1.0, "S100RK_FS6_F1200")]["detect2_200_pct"] == 73.33
    assert st[(1.0, "S100RK_FS_F1200")]["detect2_200_pct"] == 90.0
    assert st[(1.0, S.REC36)]["detect2_200_pct"] == 96.67
    assert st[(1.0, "S100RK_FS12_F1200")]["detect2_200_pct"] == 100.0
    assert st[(1.0, "S100RK_FSA_F1200")]["detect2_200_pct"] == 45.0
    assert st[(1.0, S.REC36)]["alarm_pct"] == 2.7196
    assert st[(1.5, S.REC36)]["alarm_pct"] == 1.9174
    assert st[(1.5, "S100RK_FSA_F1200")]["detect2_200_pct"] == 78.33
    bl = {(x["gap"], x["policy"]): x for x in res["boundary"]["rows"]}
    assert bl[(1300, "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    assert bl[(1300, "S100RK_P_F1200")]["alarm_pct"] == 8.1308
    assert bl[(1300, "S100RK_P_F1200")]["late2_alarm_pct"] == 25.7667
    assert bl[(1300, S.REC36)]["alarm_pct"] == 1.7388
    assert bl[(1300, S.REC36)]["late2_alarm_pct"] == 0.1833
    assert bl[(1300, S.REC36)]["fs_promo_per_episode"] == 1.0
    assert bl[(1400, S.REC36)]["alarm_pct"] == 1.8801
    assert bl[(1400, S.REC36)]["late2_alarm_pct"] == 0.4167
    assert bl[(1500, S.REC36)]["alarm_pct"] == 1.8714
    assert bl[(1500, S.REC36)]["late2_alarm_pct"] == 0.65
    for g in (1300, 1400, 1500):
        assert (
            bl[(g, S.REC36)]["alarm_pct"] < bl[(g, "S100RK_P_F1200")]["alarm_pct"]
        )
        assert (
            bl[(g, S.REC36)]["late2_alarm_pct"]
            < bl[(g, "S100RK_P_F1200")]["late2_alarm_pct"]
        )
    assert bl[(300, S.REC36)]["alarm_pct"] == 2.0
    assert bl[(700, S.REC36)]["alarm_pct"] == 1.6496
    assert bl[(1200, S.REC36)]["alarm_pct"] == 2.4851
    assert bl[(700, "S100RK_S_F1200")]["alarm_pct"] == 6.5264
    assert bl[(700, "S100RK_S_F1200")]["late2_alarm_pct"] == 20.1611
    assert bl[(1300, "S100RK_S_F1200")]["alarm_pct"] == 1.5406


def test_recorded_single_and_revert_claims() -> None:
    res = _run_json()
    sg = {(x["amp2"], x["policy"]): x for x in res["single"]["rows"]}
    b3 = sg[(3.0, "S100RK_F1200")]
    f3 = sg[(3.0, S.REC36)]
    assert b3["alarm_pct"] == 6.367 and b3["late_alarm_pct"] == 23.5333
    assert sg[(3.0, "S100RK_P_F1200")]["alarm_pct"] == 6.367
    assert f3["alarm_pct"] == 0.7775 and f3["late_alarm_pct"] == 0.9
    assert f3["fs_promo_per_episode"] == 0.98
    assert f3["fs_promo_q_median"] == 12.75 and f3["fs_promo_q_min"] == 10.0
    assert f3["fs_promo_delay_median"] == 50.0
    assert f3["detect_200_pct"] == 100.0 and f3["median_delay"] == 3.0
    assert f3["freeze_pct"] == 6.02 and b3["freeze_pct"] == 26.18
    assert sg[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 0.7225
    assert sg[(3.0, "S100RK_FS12_F1200")]["alarm_pct"] == 1.7591
    assert sg[(3.0, "S100RK_FSA_F1200")]["alarm_pct"] == 0.5004
    assert sg[(2.5, "S100RK_F1200")]["alarm_pct"] == 3.0656
    assert sg[(2.5, S.REC36)]["alarm_pct"] == 1.6178
    assert sg[(2.5, S.REC36)]["fs_promo_per_episode"] == 0.4
    assert sg[(2.0, S.REC36)]["alarm_pct"] == 1.3696
    assert sg[(2.0, S.REC36)]["fs_promo_per_episode"] == 0.0
    assert sg[(2.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.1333
    assert sg[(2.0, "S100RK_FSA_F1200")]["detect_200_pct"] == 90.0
    rv = {(x["amp2"], x["policy"]): x for x in res["revert"]["rows"]}
    p3, f3r = rv[(3.0, "S100RK_P_F1200")], rv[(3.0, S.REC36)]
    assert rv[(3.0, "S100RK_F1200")]["alarm_pct"] == 6.9844
    assert p3["alarm_pct"] == 6.5105 and p3["post_clear_alarm_pct"] == 15.7575
    assert p3["rearm_pct"] == 20.0
    assert f3r["alarm_pct"] == 2.3373 and f3r["post_clear_alarm_pct"] == 1.0759
    assert f3r["rearm_pct"] == 76.7 and f3r["fs_promo_per_episode"] == 0.67
    assert rv[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.9895
    assert rv[(3.0, "S100RK_FS12_F1200")]["post_clear_alarm_pct"] == 3.2854
    assert rv[(3.0, "S100RK_S_F1200")]["alarm_pct"] == 6.4663
    assert rv[(2.0, "S100RK_F1200")]["alarm_pct"] == 2.5337
    assert rv[(2.0, S.REC36)]["alarm_pct"] == 2.6877
    assert rv[(2.0, S.REC36)]["post_clear_alarm_pct"] == 1.2486


def test_recorded_loop_and_varfreeze_claims() -> None:
    res = _run_json()
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    for scen, v in (
        ("null", 0.1355),
        ("drift_002", 0.2395),
        ("drift_004", 0.9442),
        ("var_drift", 0.2797),
    ):
        for pol in res["loop"]["policies"]:
            if pol == "S100RK_FSA_F1200":  # 문턱 0 대조군은 조용한 곳도 살짝 바뀐다
                continue
            assert lp[(scen, pol)]["alarm_pct"] == v
            assert lp[(scen, pol)]["fs_promo_per_episode"] == 0.0
    assert lp[("step", "S100RK_F1200")]["alarm_pct"] == 1.3264
    assert lp[("step", S.REC36)]["alarm_pct"] == 1.2841
    assert lp[("step", S.REC36)]["fs_promo_per_episode"] == 0.02
    assert lp[("step", "S100RK_FS_F1200")]["alarm_pct"] == 1.1522
    assert lp[("step", S.REC36)]["detect_200_pct"] == 100.0
    assert lp[("step_clear", S.REC36)]["alarm_pct"] == 1.0884
    assert lp[("step_clear", S.REC36)]["post_clear_alarm_pct"] == 0.2646
    assert lp[("step_clear", "S100RK_FS_F1200")]["alarm_pct"] == 0.9917
    assert lp[("step_clear", "S100RK_FS_F1200")]["post_clear_alarm_pct"] == 0.4712
    assert lp[("drift_step", S.REC36)]["alarm_pct"] == 1.3826
    assert lp[("drift_step", S.REC36)]["detect_200_pct"] == 96.67
    assert lp[("drift_step", "S100RK_FS_F1200")]["detect_200_pct"] == 95.0
    assert lp[("step_two", "S100RK_F1200")]["alarm_pct"] == 2.5489
    assert lp[("step_two", S.REC36)]["alarm_pct"] == 2.4391
    assert lp[("step_two", S.REC36)]["late2_alarm_pct"] == 4.2833
    assert lp[("step_two", "S100RK_FSA_F1200")]["detect_200_pct"] == 95.0
    vf = {(x["scenario"], x["policy"]): x for x in res["varfreeze"]["rows"]}
    assert vf[("var_step", "S100RK_P_F1200")]["alarm_pct"] == 1.4862
    assert vf[("var_step", S.REC36)]["alarm_pct"] == 1.4
    assert vf[("var_step_3", "S100RK_P_F1200")]["alarm_pct"] == 5.2366
    assert vf[("var_step_3", S.REC36)]["alarm_pct"] == 0.8536
    assert vf[("var_step_3", S.REC36)]["fs_promo_per_episode"] == 0.97
    assert vf[("var_step_3", "S100RK_FS_F1200")]["alarm_pct"] == 0.7826
    assert vf[("var_step_g700", "S100RK_P_F1200")]["alarm_pct"] == 1.9848
    assert vf[("var_step_g700", S.REC36)]["alarm_pct"] == 1.9478
    assert vf[("var_step_g700", "S100RK_FSA_F1200")]["detect2_200_pct"] == 96.67


def test_gate36_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g36.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 48


def test_gate36_turns_red_when_strength_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["strength"]["rows"]:
        if row["amp2"] == 1.0 and row["policy"] == S.REC36:
            row["detect2_200_pct"] = 100.0
    rep = g36.evaluate(res)
    assert not rep["sections"]["strength"]["green"] and not rep["green"]


def test_gate36_turns_red_when_boundary_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["boundary"]["rows"]:
        if row["gap"] == 1300 and row["policy"] == S.REC36:
            row["late2_alarm_pct"] = 25.7667
    rep = g36.evaluate(res)
    assert not rep["sections"]["bnd"]["green"] and not rep["green"]


def test_gate36_turns_red_when_revert_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["revert"]["rows"]:
        if row["amp2"] == 3.0 and row["policy"] == S.REC36:
            row["post_clear_alarm_pct"] = 15.7575
    rep = g36.evaluate(res)
    assert not rep["sections"]["revert"]["green"] and not rep["green"]
