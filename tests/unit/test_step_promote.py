"""35편 — 큰 계단 기준선 승격(3.0σ 두 번째 계단은 계단 전 기준선에 붙들지 않고
계단 뒤 수준으로 올린다 · late2 22.4611 → 0.15 · 되돌림 비용) 단위 테스트.

지키는 것:
  · 새 상수 — Q_TH 8.0 · P_SAFE 25 · 문턱 6/8/10/12 · 승격 모드 3 · 코어 7정책 ·
    세기 10정책 · 되돌림 gap 700 · 800틱 · 2.0/3.0σ · 교정 5세기 × 4관측
  · 새 정책 9개 플래그 — P(threshold·8·25) · PA(always·0) · PJ(jump) ·
    P50/P100/P200(P_SAFE) · Q6/Q10/Q12(문턱) · 34편 정책은 promo=None 위임
  · 34편 run_policy34 위임은 같은 수치 · 승격은 3.0σ 에서만 문턱을 넘고
    late2 를 내린다 · 1.0σ 는 그대로 · 되돌림 스트림 · 결정론
  · 기록된 실행의 수치, gate35 가 48/48 GREEN, 숫자를 망가뜨리면 RED
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day34 import midfreeze_rescale as M34
    from experiments.physical_ai.day35 import gate35 as g35
    from experiments.physical_ai.day35 import step_promote as S
except ImportError:  # 저장소 루트가 sys.path 에 없을 때
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from experiments.physical_ai.day34 import (  # type: ignore
        midfreeze_rescale as M34,
    )
    from experiments.physical_ai.day35 import gate35 as g35  # type: ignore
    from experiments.physical_ai.day35 import step_promote as S  # type: ignore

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
)


def _run_json() -> dict:
    cand = ROOT / "reports/physical-ai-day35/run.json"
    if cand.exists():
        return json.loads(cand.read_text(encoding="utf-8"))
    pytest.skip("run.json 없음 — step_promote.py --json 으로 먼저 돌린다")


# ────────────────────────────── A. 상수 · 정책 ──────────────────────────────
def test_constants_and_policies() -> None:
    assert S.Q_TH == 8.0 and S.P_SAFE == 25
    assert S.PROMO_SAFES == (25, 50, 100, 200)
    assert S.Q_THS == (6.0, 8.0, 10.0, 12.0)
    assert S.PROMO_MODES == ("threshold", "always", "jump")
    assert S.CORE35 == (
        "S100RK_F1200",
        "S100RK_P_F1200",
        "S100RK_PA_F1200",
        "S100RK_PJ_F1200",
        "S100RK_P50_F1200",
        "S100RK_P100_F1200",
        "S100RK_P200_F1200",
    )
    assert len(S.STRENGTH_POL35) == 10
    assert S.STRENGTH_POL35[-3:] == (
        "S100RK_Q6_F1200",
        "S100RK_Q10_F1200",
        "S100RK_Q12_F1200",
    )
    assert S.SMALL_BND_POL35 == ("S100RK_F1200", "S100RK_P_F1200")
    assert S.SMALL_BND_GAPS == (300, 500, 700, 900, 1100, 1300, 1500)
    assert S.LARGE_AMP35 == 3.0
    assert S.REVERT_GAP == 700 and S.REVERT_LEN == 800
    assert S.REVERT_AMPS == (2.0, 3.0)
    assert S.CAL35_AMPS == (0.0, 1.0, 1.5, 2.0, 3.0)
    assert S.CAL35_NS == (25, 50, 100, 200)
    assert S.CAL35_N == 200 and S.CAL35_T == 1400 and S.CAL35_T0 == 1000
    assert S.CAL35_BIAS_AMPS == (2.0, 3.0) and S.CAL35_BIAS_N == 60
    # 34편 문턱 · 문을 그대로 물려받는다
    assert S.THR == M34.THR and S.W0 == M34.W0 and S.BLK_L == M34.BLK_L
    assert S.EARLY_MARGIN == 100 and S.EARLY_MIN == 100 and S.EARLY_QCL == 100.0
    assert S.TH_PRE == M34.TH_PRE and S.TH_VAR == M34.TH_VAR
    for name, mode, q_th, p_safe in (
        ("S100RK_P_F1200", "threshold", 8.0, 25),
        ("S100RK_PA_F1200", "always", 0.0, 25),
        ("S100RK_PJ_F1200", "jump", 8.0, 25),
        ("S100RK_P50_F1200", "threshold", 8.0, 50),
        ("S100RK_P100_F1200", "threshold", 8.0, 100),
        ("S100RK_P200_F1200", "threshold", 8.0, 200),
        ("S100RK_Q6_F1200", "threshold", 6.0, 25),
        ("S100RK_Q10_F1200", "threshold", 10.0, 25),
        ("S100RK_Q12_F1200", "threshold", 12.0, 25),
    ):
        fl = S.FLAGS35[name]
        assert fl["promo"] == mode and fl["q_th"] == q_th
        assert fl["p_safe"] == p_safe
        assert fl["scale"] == "v100c" and fl["fr"] == "full" and fl["fref"] is True
    for name in S.FLAGS35:
        if name not in (
            "S100RK_P_F1200",
            "S100RK_PA_F1200",
            "S100RK_PJ_F1200",
            "S100RK_P50_F1200",
            "S100RK_P100_F1200",
            "S100RK_P200_F1200",
            "S100RK_Q6_F1200",
            "S100RK_Q10_F1200",
            "S100RK_Q12_F1200",
        ):
            assert S.FLAGS35[name]["promo"] is None
    assert len(S.FLAGS35) == 35


def test_revert_stream35_levels_and_times() -> None:
    zz, t1, t3, t2 = S.revert_stream35(3.0, np.random.default_rng(5), 6)
    assert zz.shape == (6, S.T_C, S.D)
    assert np.array_equal(t2, t1 + 700) and np.array_equal(t3, t2 + 800)
    assert (t1 >= 1800).all() and (t1 < 2200).all()
    # 같은 씨드의 계단 없는 스트림과 빼서 수준을 본다(+2 → +5 → +2)
    rg = np.random.default_rng(5)
    z0 = S.D25.gen_ar1(rg, 6, S.T_C, S.PHI)
    t1b = rg.integers(1800, 2200, size=6)
    assert np.array_equal(t1, t1b)
    for i in range(6):
        assert np.allclose(zz[i, : t1[i]] - z0[i, : t1[i]], 0.0)
        assert np.allclose(zz[i, t2[i] : t3[i], 0] - z0[i, t2[i] : t3[i], 0], 5.0)
        assert np.allclose(zz[i, t3[i] :, 0] - z0[i, t3[i] :, 0], 2.0)
        assert np.allclose(zz[i, t1[i] : t2[i], 0] - z0[i, t1[i] : t2[i], 0], 2.0)


# ────────────────────────────── B. 폐루프 정책 ──────────────────────────────
def test_base_policy_delegates_to_day34() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    a = S.run_policy35(z, t1, "S100RK_F1200", None, t2)
    b = M34.run_policy34(z, t1, "S100RK_F1200", None, t2)
    for k in _METRIC_KEYS:
        assert a.get(k) == b.get(k), k
    assert a["promo_per_episode"] == 0.0
    assert a["promo_stream_pct"] == 0.0
    assert a["promo_delay_median"] is None and a["promo_q_median"] is None


def test_promotion_promotes_all_three_sigma_and_lowers_late2() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=3.0)
    base = S.run_policy35(z, t1, "S100RK_F1200", None, t2)
    p = S.run_policy35(z, t1, "S100RK_P_F1200", None, t2)
    pa = S.run_policy35(z, t1, "S100RK_PA_F1200", None, t2)
    pj = S.run_policy35(z, t1, "S100RK_PJ_F1200", None, t2)
    p50 = S.run_policy35(z, t1, "S100RK_P50_F1200", None, t2)
    q10 = S.run_policy35(z, t1, "S100RK_Q10_F1200", None, t2)
    q12 = S.run_policy35(z, t1, "S100RK_Q12_F1200", None, t2)
    assert base["alarm_pct"] == 8.4946 and base["late2_alarm_pct"] == 26.9583
    assert p["alarm_pct"] == 2.3832 and p["late2_alarm_pct"] == 0.25
    assert p["promo_per_episode"] == 1.0 and p["promo_stream_pct"] == 100.0
    assert p["promo_q_median"] == 13.86 and p["promo_q_min"] == 9.32
    assert p["promo_delay_median"] == 50.0
    assert p["promo_reject_per_episode"] == 0.0
    assert p["detect2_200_pct"] == base["detect2_200_pct"] == 100.0
    assert p["freeze_pct"] < base["freeze_pct"]
    # 3.0σ 에서는 문턱이 걸리지 않는다 — PA · Q6(=P 와 같은 flag 값) · Q10 도 승격
    assert pa["alarm_pct"] == p["alarm_pct"] == 2.3832
    assert q10["promo_per_episode"] == 1.0 and q10["late2_alarm_pct"] == 0.25
    # 회귀 jump 즉시 이동 — 승격은 하되 q 가 낮고(PJ) 마무리는 반대로 지연 0
    assert pj["promo_per_episode"] == 1.0 and pj["promo_delay_median"] == 0.0
    assert pj["promo_q_median"] == 10.04 and pj["promo_q_min"] == 6.76
    assert pj["late2_alarm_pct"] == 0.4167 and pj["alarm_pct"] == 2.4076
    # P_SAFE 가 크면 승격이 늦다 · Q12 는 문턱이 높아 일부를 거절한다
    assert p50["promo_delay_median"] == 75.0 and p50["promo_q_min"] == 9.82
    assert q12["promo_per_episode"] == 0.88
    assert q12["promo_reject_per_episode"] > 0.0
    assert q12["late2_alarm_pct"] == 1.8333 and q12["alarm_pct"] == 2.7826


def test_one_sigma_step_is_not_promoted() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 8, amp2=1.0)
    base = S.run_policy35(z, t1, "S100RK_F1200", None, t2)
    p = S.run_policy35(z, t1, "S100RK_P_F1200", None, t2)
    pa = S.run_policy35(z, t1, "S100RK_PA_F1200", None, t2)
    assert base["alarm_pct"] == 3.3967 and base["late2_alarm_pct"] == 12.5417
    assert p["alarm_pct"] == base["alarm_pct"]
    assert p["late2_alarm_pct"] == base["late2_alarm_pct"]
    assert p["promo_per_episode"] == 0.0
    assert p["promo_reject_per_episode"] > 0.0
    # 항상 승격 대조군은 이 1.0σ 에서도 일부(0.12회)를 승격한다
    assert pa["promo_per_episode"] == 0.12
    assert pa["alarm_pct"] == 3.375 and pa["late2_alarm_pct"] == 12.5


def test_run_policy35_is_deterministic() -> None:
    rng = np.random.default_rng(S._gap_seed(291001 + 400, 700))
    z, t1, _, t2 = S.gap_stream(700, rng, 4, amp2=3.0)
    for pol in ("S100RK_F1200", "S100RK_P_F1200", "S100RK_PJ_F1200",
                "S100RK_P200_F1200"):
        assert S.run_policy35(z, t1, pol, None, t2) == S.run_policy35(
            z, t1, pol, None, t2
        )


# ────────────────────────────── C. 기록된 실행 ──────────────────────────────
def test_run_json_records_contract_fields() -> None:
    res = _run_json()
    c = res["constants"]
    assert c["q_th"] == 8.0 and c["p_safe"] == 25
    assert c["promo_safes"] == [25, 50, 100, 200]
    assert c["q_ths"] == [6.0, 8.0, 10.0, 12.0]
    assert c["promo_modes"] == ["threshold", "always", "jump"]
    assert c["core_pol"] == list(S.CORE35)
    assert c["strength_pol"] == list(S.STRENGTH_POL35)
    assert c["small_bnd_pol"] == ["S100RK_F1200", "S100RK_P_F1200"]
    assert c["large_amp"] == 3.0 and c["revert_len"] == 800
    assert c["revert_gap"] == 700 and c["revert_amps"] == [2.0, 3.0]
    assert c["cal_n"] == 200 and c["cal_t"] == 1400 and c["cal_t0"] == 1000
    assert res["seeds"]["base"] == 291001
    smp = res["samples"]
    assert smp["calibration_streams"] == 1000
    assert smp["calibration_checks"] == 4000
    assert smp["bias_streams"] == 120
    assert smp["strength_ticks"] == 11040000
    assert smp["boundary_large_ticks"] == 25116000
    assert smp["boundary_small_ticks"] == 3864000
    assert smp["revert_ticks"] == 3864000
    assert smp["loop_ticks"] == 15456000
    assert smp["varfreeze_ticks"] == 5796000
    assert len(res["calibration"]["rows"]) == 5 * 4
    assert len(res["calibration"]["bias"]) == 2
    assert len(res["strength"]["rows"]) == 4 * 10
    assert len(res["boundary_large"]["rows"]) == 13 * 7
    assert len(res["boundary_small"]["rows"]) == 7 * 2
    assert len(res["revert"]["rows"]) == 2 * 7
    assert len(res["loop"]["rows"]) == 8 * 7
    assert len(res["varfreeze"]["rows"]) == 3 * 7
    assert res["runtime_s"] > 0


def test_recorded_calibration_claims() -> None:
    c = _run_json()["calibration"]
    rows = {(x["amp"], x["n"]): x for x in c["rows"]}
    assert rows[(0.0, 25)]["q50"] == 0.46
    assert rows[(0.0, 25)]["q95"] == 1.01 and rows[(0.0, 25)]["max"] == 2.05
    assert rows[(0.0, 25)]["pass"] == {"6": 0.0, "8": 0.0, "10": 0.0, "12": 0.0}
    assert rows[(1.0, 25)]["q50"] == 1.9 and rows[(1.0, 25)]["max"] == 4.67
    assert rows[(1.5, 25)]["q50"] == 3.61 and rows[(1.5, 25)]["pass"]["8"] == 0.0
    assert rows[(1.5, 25)]["pass"]["6"] == 2.5
    assert rows[(2.0, 25)]["q50"] == 6.08 and rows[(2.0, 25)]["q95"] == 8.88
    assert rows[(2.0, 25)]["pass"]["8"] == 10.5
    assert rows[(2.0, 25)]["pass"]["10"] == 3.0
    assert rows[(3.0, 25)]["q05"] == 9.47 and rows[(3.0, 25)]["q50"] == 13.52
    assert rows[(3.0, 25)]["pass"]["8"] == 99.0
    assert rows[(3.0, 25)]["pass"]["10"] == 92.5
    assert rows[(3.0, 25)]["pass"]["12"] == 69.0
    assert rows[(2.0, 200)]["pass"]["8"] == 2.0
    assert rows[(2.0, 200)]["pass"]["10"] == 0.0
    assert rows[(3.0, 200)]["q50"] == 12.98
    assert rows[(3.0, 200)]["pass"]["8"] == 100.0
    assert rows[(3.0, 200)]["pass"]["10"] == 98.0
    assert [rows[(a, 25)]["q50"] for a in (0.0, 1.0, 1.5, 2.0, 3.0)] == [
        0.46, 1.9, 3.61, 6.08, 13.52
    ]
    b3 = c["bias"]["3.0"]
    assert b3["jump0_median"] == 2.433
    assert b3["q_jump"]["q50"] == 8.15 and b3["q_post"]["q50"] == 10.12
    assert b3["cp_err"]["q05"] == -704.0 and b3["cp_err"]["q50"] == -3.0
    assert b3["cp_err"]["q95"] == 4.0 and b3["cp_err"]["max"] == 5.0
    assert b3["delay"]["q50"] == 39.5 and b3["cstar"] == [6, 76]
    assert c["bias"]["2.0"]["jump0_median"] == 1.755


def test_recorded_strength_and_boundary_claims() -> None:
    res = _run_json()
    st = {(x["amp2"], x["policy"]): x for x in res["strength"]["rows"]}
    b = st[(3.0, "S100RK_F1200")]
    p = st[(3.0, "S100RK_P_F1200")]
    assert b["alarm_pct"] == 7.421 and b["late2_alarm_pct"] == 22.4611
    assert b["freeze_pct"] == 41.65 and b["freeze_alarm_pct"] == 17.4773
    assert p["alarm_pct"] == 1.7957 and p["late2_alarm_pct"] == 0.15
    assert p["promo_per_episode"] == 1.0 and p["promo_stream_pct"] == 100.0
    assert p["promo_q_median"] == 13.17 and p["promo_q_min"] == 9.23
    assert p["promo_delay_median"] == 40.0
    assert p["freeze_pct"] == 23.98 and p["freeze_alarm_pct"] == 6.9226
    assert st[(3.0, "S100RK_PA_F1200")]["late2_alarm_pct"] == 0.15
    assert st[(3.0, "S100RK_PJ_F1200")]["alarm_pct"] == 1.8203
    assert st[(3.0, "S100RK_PJ_F1200")]["late2_alarm_pct"] == 0.2167
    assert st[(3.0, "S100RK_P50_F1200")]["alarm_pct"] == 1.9214
    assert st[(3.0, "S100RK_P100_F1200")]["alarm_pct"] == 2.1866
    assert st[(3.0, "S100RK_P200_F1200")]["alarm_pct"] == 2.7373
    assert st[(3.0, "S100RK_Q10_F1200")]["promo_per_episode"] == 1.0
    assert st[(3.0, "S100RK_Q10_F1200")]["promo_q_min"] == 10.12
    assert st[(3.0, "S100RK_Q12_F1200")]["promo_per_episode"] == 0.88
    assert st[(2.0, "S100RK_F1200")]["alarm_pct"] == 2.9435
    assert st[(2.0, "S100RK_P_F1200")]["promo_per_episode"] == 0.13
    assert st[(2.0, "S100RK_P_F1200")]["alarm_pct"] == 2.85
    assert st[(2.0, "S100RK_PA_F1200")]["alarm_pct"] == 1.8098
    assert st[(2.0, "S100RK_Q6_F1200")]["promo_per_episode"] == 0.72
    assert st[(1.5, "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    assert st[(1.5, "S100RK_P_F1200")]["promo_reject_per_episode"] == 49.0
    assert st[(1.0, "S100RK_P_F1200")]["alarm_pct"] == 3.0736
    assert all(x["detect2_200_pct"] == 100.0 for x in res["strength"]["rows"])
    bl = {(x["gap"], x["policy"]): x for x in res["boundary_large"]["rows"]}
    assert bl[(700, "S100RK_P_F1200")]["alarm_pct"] == 1.7957
    assert bl[(700, "S100RK_P_F1200")]["late2_alarm_pct"] == 0.15
    assert bl[(300, "S100RK_F1200")]["alarm_pct"] == 4.4717
    assert bl[(300, "S100RK_P_F1200")]["alarm_pct"] == 1.9453
    assert bl[(1200, "S100RK_P_F1200")]["promo_per_episode"] == 0.88
    assert bl[(1300, "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    assert bl[(1300, "S100RK_P_F1200")]["alarm_pct"] == 8.1308
    for g in (300, 400, 500, 600, 700, 800, 900, 1000, 1100):
        assert (
            bl[(g, "S100RK_P_F1200")]["alarm_pct"]
            < bl[(g, "S100RK_F1200")]["alarm_pct"]
        )
    for g in (1300, 1400, 1500):
        assert (
            bl[(g, "S100RK_P_F1200")]["alarm_pct"]
            == bl[(g, "S100RK_F1200")]["alarm_pct"]
        )


def test_recorded_small_boundary_and_revert_claims() -> None:
    res = _run_json()
    bs = {(x["gap"], x["policy"]): x for x in res["boundary_small"]["rows"]}
    assert bs[(700, "S100RK_F1200")]["alarm_pct"] == 2.9435
    assert bs[(700, "S100RK_F1200")]["late2_alarm_pct"] == 4.6833
    assert bs[(300, "S100RK_F1200")]["alarm_pct"] == 3.5333
    assert bs[(500, "S100RK_F1200")]["alarm_pct"] == 5.8957
    assert bs[(1500, "S100RK_F1200")]["alarm_pct"] == 2.6072
    assert bs[(500, "S100RK_P_F1200")]["alarm_pct"] == 5.775
    assert bs[(700, "S100RK_P_F1200")]["alarm_pct"] == 2.85
    assert bs[(1300, "S100RK_P_F1200")]["alarm_pct"] == 2.5768
    assert bs[(1300, "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    rv = {(x["amp2"], x["policy"]): x for x in res["revert"]["rows"]}
    b3 = rv[(3.0, "S100RK_F1200")]
    p3 = rv[(3.0, "S100RK_P_F1200")]
    assert b3["alarm_pct"] == 6.9844 and b3["late2_alarm_pct"] == 21.9944
    assert b3["post_clear_alarm_pct"] == 5.9607
    assert p3["alarm_pct"] == 6.5105 and p3["late2_alarm_pct"] == 0.2
    assert p3["post_clear_alarm_pct"] == 15.7575
    assert p3["rearm_pct"] == 20.0
    assert rv[(3.0, "S100RK_PJ_F1200")]["alarm_pct"] == 4.575
    assert rv[(3.0, "S100RK_PJ_F1200")]["post_clear_alarm_pct"] == 9.4267
    assert rv[(3.0, "S100RK_P200_F1200")]["alarm_pct"] == 9.4525
    b2 = rv[(2.0, "S100RK_F1200")]
    p2 = rv[(2.0, "S100RK_P_F1200")]
    pa2 = rv[(2.0, "S100RK_PA_F1200")]
    assert b2["alarm_pct"] == 2.5337 and b2["post_clear_alarm_pct"] == 0.2912
    assert p2["alarm_pct"] == 2.7232 and p2["post_clear_alarm_pct"] == 1.2467
    assert p2["promo_per_episode"] == 0.17
    assert pa2["promo_per_episode"] == 1.15
    assert pa2["post_clear_alarm_pct"] == 4.1131


def test_recorded_loop_and_varfreeze_claims() -> None:
    res = _run_json()
    lp = {(x["scenario"], x["policy"]): x for x in res["loop"]["rows"]}
    for scen, v in (
        ("null", 0.1355),
        ("drift_002", 0.2395),
        ("drift_004", 0.9442),
        ("var_drift", 0.2797),
        ("step", 1.3264),
        ("drift_step", 1.3391),
        ("step_two", 2.5489),
    ):
        for pol in res["loop"]["policies"]:
            assert lp[(scen, pol)]["alarm_pct"] == v
            assert lp[(scen, pol)]["promo_per_episode"] == 0.0
    assert lp[("step_clear", "S100RK_F1200")]["alarm_pct"] == 1.0895
    assert lp[("step_clear", "S100RK_P_F1200")]["alarm_pct"] == 1.0884
    assert lp[("step_clear", "S100RK_P_F1200")]["promo_per_episode"] == 0.02
    assert lp[("step_clear", "S100RK_PA_F1200")]["alarm_pct"] == 1.0862
    vf = {(x["scenario"], x["policy"]): x for x in res["varfreeze"]["rows"]}
    for pol in res["varfreeze"]["policies"]:
        assert vf[("var_step", pol)]["alarm_pct"] == 1.4862
        assert vf[("var_step_3", pol)]["alarm_pct"] == 5.2366
    assert vf[("var_step_g700", "S100RK_F1200")]["alarm_pct"] == 1.9225
    assert vf[("var_step_g700", "S100RK_P_F1200")]["alarm_pct"] == 1.9848
    assert vf[("var_step_g700", "S100RK_P_F1200")]["promo_per_episode"] == 0.0
    assert vf[("var_step_g700", "S100RK_PA_F1200")]["alarm_pct"] == 1.4714
    assert vf[("var_step_g700", "S100RK_PA_F1200")]["promo_per_episode"] == 1.0
    assert vf[("var_step_g700", "S100RK_PA_F1200")]["late2_alarm_pct"] == 0.7278


def test_gate35_is_green_on_recorded_run() -> None:
    res = _run_json()
    rep = g35.evaluate(res)
    assert rep["green"], [
        (k, [c["label"] for c in s["checks"] if not c["ok"]])
        for k, s in rep["sections"].items()
        if not s["green"]
    ]
    assert rep["passed"] == rep["total"] == 48


def test_gate35_turns_red_when_strength_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["strength"]["rows"]:
        if row["amp2"] == 3.0 and row["policy"] == "S100RK_P_F1200":
            row["late2_alarm_pct"] = 22.4611
    rep = g35.evaluate(res)
    assert not rep["sections"]["strength"]["green"] and not rep["green"]


def test_gate35_turns_red_when_revert_claim_breaks() -> None:
    res = copy.deepcopy(_run_json())
    for row in res["revert"]["rows"]:
        if row["amp2"] == 3.0 and row["policy"] == "S100RK_P_F1200":
            row["post_clear_alarm_pct"] = 0.2
    rep = g35.evaluate(res)
    assert not rep["sections"]["revert"]["green"] and not rep["green"]
