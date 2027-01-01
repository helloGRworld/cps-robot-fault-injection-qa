"""39편 — 승격 뒤 사후 확인(PV)과 되돌림(rollback) 단위 테스트.

지키는 것:
  · 새 상수 — PV_DELAY 25 · PV_WIN 50 · PV_SPAN 800 · PV_TH 5.0 · PV_NEXT_TH 4.0 ·
    Q6 (40, 6.0) · FLASH 2.5/3.0σ · 250틱 · 추천 PVD · 코어 10정책 · 세기 19정책
  · 새 정책 13개 플래그 — PV · PVD · PVN · PVS · PVW · PVL · PVH · PVX · FS8_PV ·
    FS8_PVD · FSR_PV · Q6K2 · Q6K2_PV · 38편 정책은 S38.run_policy38 위임(같은 수치)
  · PVD 는 같은 방향 두 번째 계단을 되돌리지 않는다(gap 700 3.0σ = FSC3)
  · 방향 무관 PV 는 같은 방향 두 번째 계단을 되돌려 나빠진다(gap 700 3.0σ)
  · flash 3.0σ(250틱) — PVD 가 되돌려 알람을 7.9592 → 4.6413 로 내린다 · PVN 은 놓치고
    PVS 는 잡는다 · 되돌림 3.0σ — PVD 가 나이 800 에 되돌린다 · 단일 2.5σ 는 되돌림 0
  · 기록된 실행의 수치, gate39 가 52/52 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day38 import fs_confirm as S38
    from experiments.physical_ai.day39 import gate39 as g39
    from experiments.physical_ai.day39 import pv_rollback as S
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai.day38 import fs_confirm as S38  # type: ignore
    from experiments.physical_ai.day39 import gate39 as g39  # type: ignore
    from experiments.physical_ai.day39 import pv_rollback as S  # type: ignore

ROOT = Path(__file__).resolve().parents[2]


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day39/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — pv_rollback.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert S.PV_DELAY == 25 and S.PV_WIN == 50 and S.PV_SPAN == 800
    assert S.PV_TH == 5.0 and S.PV_NEXT_TH == 4.0
    assert S.PV_TH_SWEEP == (3.0, 4.0, 5.0, 6.0, 8.0)
    assert S.PV_AGES == (25, 50, 100, 200, 400, 600)
    assert S.FSC3_Q6_STAGES == ((40, 6.0),)
    assert S.FLASH_AMPS == (2.5, 3.0) and S.FLASH_LEN == 250
    assert S.REC38 == "S100RK_FSC3_F1200"
    assert S.REC39 == "S100RK_FSC3_PVD_F1200"
    assert S.CORE39 == (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
        "S100RK_FSR_F1200",
        "S100RK_FSC3_F1200",
        "S100RK_FSC3_PV_F1200",
        "S100RK_FSC3_PVD_F1200",
        "S100RK_FS8_PV_F1200",
        "S100RK_FSR_PV_F1200",
    )
    assert len(S.CORE39) == 10
    assert len(S.STRENGTH_POL39) == 19
    assert S.STRENGTH_POL39[10:] == (
        "S100RK_FSC3_PVN_F1200",
        "S100RK_FSC3_PVS_F1200",
        "S100RK_FSC3_PVW_F1200",
        "S100RK_FSC3_PVL_F1200",
        "S100RK_FSC3_PVH_F1200",
        "S100RK_FSC3_PVX_F1200",
        "S100RK_FS8_PVD_F1200",
        "S100RK_Q6K2_F1200",
        "S100RK_Q6K2_PV_F1200",
    )
    assert S.CAL39_AMPS == (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
    assert S.CAL38_NS == (15, 40, 65, 90, 115, 140, 165, 190)
    assert S.CAL39_N == 200 and S.CAL39_T == 2200
    assert S.CAL39_T0 == 1000 and S.CAL39_TFZ == 1050
    assert S.FS_SKIP == 10 and S.FS_P_SAFE == 25


def test_flags39_and_pv_parameters() -> None:
    fl = S.FLAGS39
    assert len(fl) == 65
    new = {
        "S100RK_Q6K2_F1200",
        "S100RK_FSC3_PV_F1200",
        "S100RK_FSC3_PVD_F1200",
        "S100RK_FSC3_PVN_F1200",
        "S100RK_FSC3_PVS_F1200",
        "S100RK_FSC3_PVW_F1200",
        "S100RK_FSC3_PVL_F1200",
        "S100RK_FSC3_PVH_F1200",
        "S100RK_FSC3_PVX_F1200",
        "S100RK_FS8_PV_F1200",
        "S100RK_FS8_PVD_F1200",
        "S100RK_FSR_PV_F1200",
        "S100RK_Q6K2_PV_F1200",
    }
    for name in S38.FLAGS38:
        assert fl[name] == S38.FLAGS38[name], name
        assert name not in new
    base = {
        "pv": "refreeze",
        "pv_win": 50,
        "pv_span": 800,
        "pv_th": 5.0,
        "pv_delay": 25,
        "pv_dir": "any",
    }
    assert {k: fl["S100RK_FSC3_PV_F1200"][k] for k in base} == base
    pvd = fl["S100RK_FSC3_PVD_F1200"]
    assert pvd["pv_dir"] == "back" and pvd["pv"] == "refreeze"
    assert pvd["fs_confirm"] == 2 and pvd["fs_ramp"] == S.Q8_STAGES
    pvn = fl["S100RK_FSC3_PVN_F1200"]
    assert (pvn["pv_win"], pvn["pv_span"], pvn["pv_th"]) == (25, 25, 4.0)
    assert fl["S100RK_FSC3_PVS_F1200"]["pv_span"] == 200
    assert fl["S100RK_FSC3_PVW_F1200"]["pv_win"] == 100
    assert fl["S100RK_FSC3_PVL_F1200"]["pv_th"] == 3.0
    assert fl["S100RK_FSC3_PVH_F1200"]["pv_th"] == 8.0
    assert fl["S100RK_FSC3_PVX_F1200"]["pv"] == "restore"
    assert fl["S100RK_FS8_PV_F1200"]["fs"] == "threshold"
    assert fl["S100RK_FS8_PV_F1200"]["pv_win"] == 50
    assert fl["S100RK_FS8_PVD_F1200"]["pv_dir"] == "back"
    assert fl["S100RK_FSR_PV_F1200"]["fs"] == "ramp"
    assert fl["S100RK_Q6K2_F1200"]["fs_ramp"] == ((40, 6.0),)
    assert fl["S100RK_Q6K2_F1200"]["fs_confirm"] == 2
    assert fl["S100RK_Q6K2_F1200"].get("pv") is None
    assert fl["S100RK_Q6K2_PV_F1200"]["pv"] == "refreeze"
    assert sum(1 for v in fl.values() if v.get("pv") is not None) == 12
    for name in S.CORE39[:6]:
        assert fl[name].get("pv") is None, name


def test_run_policy39_delegates_to_day38() -> None:
    rng = np.random.default_rng(291001 + 800 + 30)
    zf, tf = S.flash_stream39(3.0, rng, 4)
    for pol in (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_FS10_F1200",
        "S100RK_FS_F1200",
        "S100RK_FSR_F1200",
        "S100RK_FSC3_F1200",
        "S100RK_FSC_F1200",
        "S100RK_FSC65_F1200",
        "S100RK_FSCK3_F1200",
    ):
        a = S.run_policy39(zf, tf, pol, tf + S.FLASH_LEN, None)
        b = S38.run_policy38(zf, tf, pol, tf + S.FLASH_LEN, None)
        for k in b:
            assert a[k] == b[k], (pol, k)
        assert a["pv"] is None
        assert a["pv_rollbacks_per_episode"] == 0.0
        assert a["pv_pass_stream_pct"] == 0.0
        assert a["pv_rb_delay_median"] is None


# ────────────────────────────── B. 사후 확인 · 되돌림 동작 ─────────────────────
def test_pvd_does_not_rollback_same_direction_second_step() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    f = S.run_policy39(z, t1, S.REC38, None, t2)
    d = S.run_policy39(z, t1, S.REC39, None, t2)
    assert f["alarm_pct"] == 2.2201 and f["late2_alarm_pct"] == 0.2083
    assert d["alarm_pct"] == 2.2201 and d["late2_alarm_pct"] == 0.2083
    assert d["fs_promo_per_episode"] == 0.25
    assert d["pv_rollbacks_per_episode"] == 0.0
    assert d["pv_pass_stream_pct"] == 100.0
    assert d["pv_checks_per_episode"] > 0


def test_pv_any_rollbacks_same_direction_second_step() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    p = S.run_policy39(z, t1, "S100RK_FSC3_PV_F1200", None, t2)
    d = S.run_policy39(z, t1, S.REC39, None, t2)
    assert p["alarm_pct"] == 2.3777 and d["alarm_pct"] == 2.2201
    assert p["pv_rollbacks_per_episode"] == 0.12
    assert p["pv_rb_delay_median"] == 525.0
    assert p["pv_rollback_stream_pct"] == 12.5


def test_flash_pvd_rolls_back_and_cuts_alarms() -> None:
    rng = np.random.default_rng(291001 + 800 + 30)
    zf, tf = S.flash_stream39(3.0, rng, 8)
    f = S.run_policy39(zf, tf, S.REC38, tf + S.FLASH_LEN, None)
    d = S.run_policy39(zf, tf, S.REC39, tf + S.FLASH_LEN, None)
    assert f["alarm_pct"] == 7.9592 and f["post_clear_alarm_pct"] == 14.8588
    assert f["fs_promo_per_episode"] == 2.0 and f["pv_rollbacks_per_episode"] == 0.0
    assert d["alarm_pct"] == 4.6413 and d["post_clear_alarm_pct"] == 8.2997
    assert d["fs_promo_per_episode"] == 1.0
    assert d["pv_rollbacks_per_episode"] == 1.0
    assert d["pv_rollback_stream_pct"] == 100.0
    assert d["pv_rb_delay_median"] == 200.0
    assert d["pv_pass_stream_pct"] == 0.0


def test_flash_pvn_misses_and_pvs_catches() -> None:
    rng = np.random.default_rng(291001 + 800 + 30)
    zf, tf = S.flash_stream39(3.0, rng, 8)
    n = S.run_policy39(zf, tf, "S100RK_FSC3_PVN_F1200", tf + S.FLASH_LEN, None)
    s = S.run_policy39(zf, tf, "S100RK_FSC3_PVS_F1200", tf + S.FLASH_LEN, None)
    x = S.run_policy39(zf, tf, "S100RK_FSC3_PVX_F1200", tf + S.FLASH_LEN, None)
    assert n["alarm_pct"] == 7.9592 and n["pv_rollbacks_per_episode"] == 0.0
    assert n["pv_checks_per_episode"] == 2.0 and n["pv_pass_stream_pct"] == 100.0
    assert s["alarm_pct"] == 4.6413 and s["pv_rollbacks_per_episode"] == 1.0
    assert s["pv_rb_delay_median"] == 200.0
    assert x["alarm_pct"] == 4.6359 and x["pv_rollbacks_per_episode"] == 1.0
    assert x["pv"] == "restore"


def test_revert_pvd_rolls_back_at_age_800() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700) + 30)
    zr, t1, t3, t2 = S.S35.revert_stream35(3.0, rng, 8)
    f = S.run_policy39(zr, t1, S.REC38, t3, t2)
    d = S.run_policy39(zr, t1, S.REC39, t3, t2)
    assert f["alarm_pct"] == 2.0951 and f["post_clear_alarm_pct"] == 161 / 1000
    assert f["pv_rollbacks_per_episode"] == 0.0 and f["rearm_pct"] == 100.0
    assert d["alarm_pct"] == 1.7283 and d["post_clear_alarm_pct"] == 0.1476
    assert d["pv_rollbacks_per_episode"] == 1.0
    assert d["pv_rollback_stream_pct"] == 100.0
    assert d["pv_rb_delay_median"] == 800.0
    assert d["pv_pass_stream_pct"] == 0.0 and d["rearm_pct"] == 100.0


def test_single_25_pvd_passes_without_rollback() -> None:
    rng = np.random.default_rng(291001 + 900 + 25)
    zs, ts = S.single_stream37(2.5, rng, 8)
    f = S.run_policy39(zs, ts, S.REC38, None, None)
    d = S.run_policy39(zs, ts, S.REC39, None, None)
    assert f["alarm_pct"] == 0.9022 and f["fs_promo_per_episode"] == 0.62
    assert d["alarm_pct"] == 0.9022
    assert d["pv_rollbacks_per_episode"] == 0.0
    assert d["pv_pass_stream_pct"] == 62.5


def test_q6k2_pv_rolls_back_more_on_two_step() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    q = S.run_policy39(z, t1, "S100RK_Q6K2_F1200", None, t2)
    qp = S.run_policy39(z, t1, "S100RK_Q6K2_PV_F1200", None, t2)
    assert q["alarm_pct"] == 1.4103 and q["fs_promo_per_episode"] == 1.25
    assert qp["alarm_pct"] == 1.9375
    assert qp["pv_rollbacks_per_episode"] == 0.5
    assert qp["pv_rb_delay_median"] == 625.0


def test_run_policy39_is_deterministic() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 4, amp2=3.0)
    for pol in (S.REC39, "S100RK_FSC3_PV_F1200", "S100RK_FS8_PV_F1200"):
        assert S.run_policy39(z, t1, pol, None, t2) == S.run_policy39(
            z, t1, pol, None, t2
        )


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["pv_delay"] == 25 and c["pv_win"] == 50 and c["pv_span"] == 800
    assert c["pv_th"] == 5.0 and c["pv_next_th"] == 4.0
    assert c["pv_th_sweep"] == [3.0, 4.0, 5.0, 6.0, 8.0]
    assert c["pv_ages"] == [25, 50, 100, 200, 400, 600]
    assert c["fsc3_q6_stages"] == [[40, 6.0]]
    assert c["rec39"] == "S100RK_FSC3_PVD_F1200"
    assert c["core_pol"] == list(S.CORE39)
    assert c["strength_pol"] == list(S.STRENGTH_POL39)
    assert c["flash_amps"] == [2.5, 3.0] and c["flash_len"] == 250
    assert c["cal_ns"] == [15, 40, 65, 90, 115, 140, 165, 190]
    assert c["cal_n"] == 200 and c["cal_t"] == 2200
    assert c["cal_t0"] == 1000 and c["cal_tfz"] == 1050
    assert res["seeds"]["base"] == 291001
    smp = res["samples"]
    assert smp["calibration_streams"] == 1200
    assert smp["calibration_checks"] == 9600
    assert smp["strength_ticks"] == 20976000
    assert smp["boundary_ticks"] == 35880000
    assert smp["single_ticks"] == 8280000
    assert smp["revert_ticks"] == 5520000
    assert smp["flash_ticks"] == 5520000
    assert smp["loop_ticks"] == 22080000
    assert smp["varfreeze_ticks"] == 8280000
    assert len(res["calibration"]["rows"]) == 6 * 8
    assert len(res["calibration"]["promo"]) == 6 * 10
    assert len(res["calibration"]["pv"]["rows"]) == 6 * 6
    assert len(res["calibration"]["pv"]["stream_rb"]) == 6 * 5
    assert len(res["strength"]["rows"]) == 4 * 19
    assert len(res["boundary"]["rows"]) == 13 * 10
    assert len(res["single"]["rows"]) == 3 * 10
    assert len(res["revert"]["rows"]) == 2 * 10
    assert len(res["flash"]["rows"]) == 2 * 10
    assert len(res["loop"]["rows"]) == 8 * 10
    assert len(res["varfreeze"]["rows"]) == 3 * 10


def test_recorded_calibration_claims() -> None:
    res = _run_json()
    rows = {(r["amp"], r["n"]): r for r in res["calibration"]["rows"]}
    promo = {(p["amp"], p["key"]): p["promo_pct"] for p in res["calibration"]["promo"]}
    p20 = [rows[(2.0, n)]["pass"]["8"] for n in (40, 65, 90, 115, 140, 165, 190)]
    p25 = [rows[(2.5, n)]["pass"]["8"] for n in (40, 65, 90, 115, 140, 165, 190)]
    assert p20 == [6.0, 2.0, 2.0, 2.5, 2.0, 2.5, 1.0]
    assert p25 == [76.0, 78.0, 81.0, 83.5, 85.5, 84.5, 83.5]
    assert rows[(2.0, 40)]["q50"] == 5.91
    assert rows[(2.0, 40)]["pass_th"]["q6"] == 47.0
    assert rows[(2.5, 40)]["q50"] == 9.28
    assert rows[(3.0, 40)]["q50"] == 13.23
    assert rows[(3.0, 40)]["pass"]["10"] == 95.0
    assert promo[(2.0, "fs8")] == 7.0 and promo[(2.0, "fsc3")] == 3.0
    assert promo[(2.0, "q6_k2")] == 53.0 and promo[(2.0, "q6_k1")] == 67.0
    assert promo[(2.5, "fs10")] == 47.0 and promo[(2.5, "fs8")] == 91.5
    assert promo[(2.5, "fsc3")] == 86.0 and promo[(2.5, "q6_k2")] == 100.0
    assert promo[(3.0, "fs10")] == 99.0 and promo[(3.0, "fsc3")] == 100.0
    assert promo[(1.5, "q6_k1")] == 1.5 and promo[(1.5, "q6_k2")] == 0.5
    assert promo[(1.0, "q6_k1")] == 0.0


def test_recorded_pv_calibration_claims() -> None:
    res = _run_json()
    pv = res["calibration"]["pv"]
    promoted = {x["amp"]: x["n"] for x in pv["promoted"]}
    assert promoted == {0.0: 0, 1.0: 0, 1.5: 0, 2.0: 6, 2.5: 172, 3.0: 200}
    rows = {(r["amp"], r["age"]): r for r in pv["rows"]}
    assert rows[(3.0, 25)]["q50"] == 0.59 and rows[(3.0, 25)]["max"] == 1.96
    assert rows[(3.0, 50)]["q95"] == 0.78 and rows[(3.0, 50)]["max"] == 1.38
    assert rows[(3.0, 600)]["max"] == 1.15
    assert rows[(2.5, 50)]["max"] == 1.63
    assert rows[(2.0, 25)]["max"] == 1.66
    assert all(
        rows[(a, ag)]["max"] <= 1.96
        for a in (2.0, 2.5, 3.0)
        for ag in (25, 50, 100, 200, 400, 600)
    )
    assert all(
        x["any"] == 0.0 and x["back"] == 0.0
        for x in pv["stream_rb"]
        if x["amp"] in (2.0, 2.5, 3.0)
    )


def test_recorded_strength_claims() -> None:
    res = _run_json()
    st = {(r["amp2"], r["policy"]): r for r in res["strength"]["rows"]}
    f3 = st[(3.0, "S100RK_FSC3_F1200")]
    assert f3["alarm_pct"] == 1.6116 and f3["pv_rollbacks_per_episode"] == 0.0
    assert st[(3.0, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.6116
    assert st[(3.0, "S100RK_FSC3_PVD_F1200")]["pv_pass_stream_pct"] == 100.0
    pv3 = st[(3.0, "S100RK_FSC3_PV_F1200")]
    assert pv3["alarm_pct"] == 1.712 and pv3["pv_rollbacks_per_episode"] == 0.08
    assert st[(3.0, "S100RK_FS_F1200")]["alarm_pct"] == 1.4728
    assert st[(3.0, "S100RK_FS8_PV_F1200")]["alarm_pct"] == 1.5547
    assert st[(3.0, "S100RK_FS8_PVD_F1200")]["alarm_pct"] == 1.4728
    assert st[(3.0, "S100RK_Q6K2_F1200")]["alarm_pct"] == 1.4069
    assert st[(3.0, "S100RK_Q6K2_PV_F1200")]["alarm_pct"] == 1.7924
    assert st[(2.0, "S100RK_FSC3_PV_F1200")]["alarm_pct"] == 2.6098
    assert st[(2.0, "S100RK_FS8_PV_F1200")]["alarm_pct"] == 2.367
    assert st[(1.0, "S100RK_FSC3_F1200")]["detect2_200_pct"] == 93.33
    assert st[(1.0, "S100RK_FS_F1200")]["detect2_200_pct"] == 90.0
    assert st[(1.0, "S100RK_Q6K2_F1200")]["detect2_200_pct"] == 80.0


def test_recorded_boundary_single_claims() -> None:
    res = _run_json()
    bd = {(r["gap"], r["policy"]): r for r in res["boundary"]["rows"]}
    assert bd[(700, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.6116
    assert bd[(700, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.6116
    assert bd[(700, "S100RK_FSC3_PV_F1200")]["alarm_pct"] == 1.712
    assert bd[(900, "S100RK_FSC3_PV_F1200")]["alarm_pct"] == 1.8225
    assert bd[(900, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.9004
    assert bd[(1300, "S100RK_FSC3_F1200")]["alarm_pct"] == 1.804
    assert bd[(1300, "S100RK_FSR_F1200")]["alarm_pct"] == 1.6935
    sg = {(r["amp2"], r["policy"]): r for r in res["single"]["rows"]}
    f25 = sg[(2.5, "S100RK_FSC3_F1200")]
    assert f25["alarm_pct"] == 0.7236 and f25["late_alarm_pct"] == 1.6889
    assert f25["fs_promo_n_median"] == 65.0 and f25["freeze_pct"] == 8.35
    assert sg[(2.5, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 0.7236
    assert sg[(2.5, "S100RK_FSC3_PVD_F1200")]["pv_pass_stream_pct"] == 78.3
    assert sg[(3.0, "S100RK_FSC3_PVD_F1200")]["pv_pass_stream_pct"] == 100.0
    assert sg[(2.5, "S100RK_FS8_PV_F1200")]["alarm_pct"] == 0.5696
    assert sg[(2.0, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.2493


def test_recorded_revert_flash_claims() -> None:
    res = _run_json()
    rv = {(r["amp2"], r["policy"]): r for r in res["revert"]["rows"]}
    assert rv[(3.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.1899
    assert rv[(3.0, "S100RK_FSC3_F1200")]["post_clear_alarm_pct"] == 0.8322
    p3 = rv[(3.0, "S100RK_FSC3_PVD_F1200")]
    assert p3["alarm_pct"] == 1.8917 and p3["post_clear_alarm_pct"] == 0.5271
    assert p3["pv_rollbacks_per_episode"] == 0.67
    assert p3["pv_rollback_stream_pct"] == 66.7
    assert p3["pv_rb_delay_median"] == 800.0
    assert rv[(3.0, "S100RK_FSC3_PV_F1200")]["alarm_pct"] == 2.1489
    assert rv[(2.0, "S100RK_FSC3_F1200")]["alarm_pct"] == 2.5051
    p2 = rv[(2.0, "S100RK_FSC3_PVD_F1200")]
    assert p2["alarm_pct"] == 2.3351 and p2["post_clear_alarm_pct"] == 0.3883
    fl = {(r["amp2"], r["policy"]): r for r in res["flash"]["rows"]}
    f3 = fl[(3.0, "S100RK_FSC3_F1200")]
    assert f3["alarm_pct"] == 6.4812 and f3["post_clear_alarm_pct"] == 11.4014
    q3 = fl[(3.0, "S100RK_FSC3_PVD_F1200")]
    assert q3["alarm_pct"] == 2.2931 and q3["post_clear_alarm_pct"] == 3.0705
    assert q3["fs_promo_per_episode"] == 1.0
    assert q3["pv_rollback_stream_pct"] == 100.0
    assert q3["pv_rb_delay_median"] == 200.0
    assert fl[(2.5, "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.3728
    assert fl[(2.5, "S100RK_FSC3_PVD_F1200")]["pv_rollback_stream_pct"] == 80.0
    assert fl[(3.0, "S100RK_FSR_PV_F1200")]["alarm_pct"] == 2.1913


def test_recorded_loop_varf_claims() -> None:
    res = _run_json()
    lp = {(r["scenario"], r["policy"]): r for r in res["loop"]["rows"]}
    assert lp[("null", "S100RK_FSC3_F1200")]["alarm_pct"] == 0.1355
    assert lp[("step", "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.1851
    assert lp[("step_clear", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.0833
    assert lp[("step_clear", "S100RK_FSC3_F1200")]["post_clear_alarm_pct"] == 0.5014
    sc = lp[("step_clear", "S100RK_FSC3_PVD_F1200")]
    assert sc["alarm_pct"] == 0.9725 and sc["post_clear_alarm_pct"] == 0.249
    assert sc["pv_rollbacks_per_episode"] == 0.1 and sc["rearm_pct"] == 95.0
    assert lp[("step_two", "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 2.2957
    assert lp[("drift_step", "S100RK_FSC3_F1200")]["detect_200_pct"] == 95.0
    vf = {(r["scenario"], r["policy"]): r for r in res["varfreeze"]["rows"]}
    assert vf[("var_step", "S100RK_FSC3_F1200")]["alarm_pct"] == 1.2996
    assert vf[("var_step_3", "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 0.9438
    assert vf[("var_step_g700", "S100RK_FSC3_PVD_F1200")]["alarm_pct"] == 1.8634
    assert vf[("var_step_g700", "S100RK_FSC3_PV_F1200")]["alarm_pct"] == 1.8812


def test_recorded_pairwise_summary() -> None:
    res = _run_json()
    assert g39._pairwise(res, "S100RK_FSC3_PVD_F1200", "S100RK_FSC3_F1200") == (
        5, 30, 0
    )
    assert g39._pairwise(res, "S100RK_FSC3_PV_F1200", "S100RK_FSC3_F1200") == (
        8, 18, 9
    )
    assert g39._pairwise(res, "S100RK_FS8_PV_F1200", "S100RK_FSC3_F1200") == (
        30, 4, 1
    )
    assert g39._pairwise(res, "S100RK_FS8_PV_F1200", "S100RK_FS_F1200") == (
        8, 19, 8
    )
    assert g39._pairwise(res, "S100RK_FSC3_PVD_F1200", "S100RK_FSR_F1200") == (
        23, 4, 8
    )
    assert g39._pairwise(res, "S100RK_FSC3_PVD_F1200", "S100RK_FS10_F1200") == (
        28, 4, 3
    )
    assert g39._mean_alarm(res, "S100RK_FSC3_F1200") == 1.7799
    assert g39._mean_alarm(res, "S100RK_FSC3_PV_F1200") == 1.5873
    assert g39._mean_alarm(res, "S100RK_FSC3_PVD_F1200") == 1.5707
    assert g39._mean_alarm(res, "S100RK_FS8_PV_F1200") == 1.5029
    assert g39._mean_alarm(res, "S100RK_FSR_F1200") == 1.7971
    assert g39._mean_alarm(res, "S100RK_FS10_F1200") == 1.9045


def test_gate39_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g39.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 52


def test_gate39_turns_red_when_flash_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["flash"]["rows"]:
        if row["amp2"] == 3.0 and row["policy"] == "S100RK_FSC3_PVD_F1200":
            row["alarm_pct"] = 6.4812
    rep = g39.evaluate(res)
    assert not rep["sections"]["flash"]["green"] and not rep["green"]


def test_gate39_turns_red_when_composite_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["revert"]["rows"]:
        if row["amp2"] == 3.0 and row["policy"] == "S100RK_FSC3_PVD_F1200":
            row["alarm_pct"] = 2.1899
    rep = g39.evaluate(res)
    assert not rep["sections"]["revert"]["green"] and not rep["green"]
