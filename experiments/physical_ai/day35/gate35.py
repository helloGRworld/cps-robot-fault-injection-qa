"""35편 게이트 — 큰 계단 기준선 승격을 한 화면에.

· setup    — 환경 · 34편 상수 그대로 · 새 상수(Q_TH 8.0 · P_SAFE 25 · 문턱 6/8/10/12 ·
             되돌림 gap 700 · 800틱 · 2.0/3.0σ) · 정책 플래그 · 표본 수 · 결정론
· calib    — 계단 크기 통계 Q: 0σ max 2.05 · 1.0σ pass6 0.0 · 1.5σ pass8 0.0 ·
             2.0σ q50 6.08 · pass8 10.5 · 3.0σ q50 13.52 · pass8 99.0 · 회귀 jump 편향
             (3.0σ jump0 중앙 2.433 · q_jump 8.15 < q_post 10.12)
· strength — gap 700 세기: 3.0σ late2 22.4611 → P 0.15 · alarm 7.4210 → 1.7957 ·
             promo 1.0 · q_min 9.23 · 2.0σ P promo 0.13 · PA 2.0σ 1.8098/0.1056 ·
             Q10/Q12
· bnd3     — 큰 계단(3.0σ) 경계 gap 300~1,500: gap 300~1,100 P 가 S100RK 보다
             모두 낮다 · gap 1,200 promo 0.88 · gap 1,300~1,500 promo 0 (남은 한계)
· bnd2     — 작은 계단(2.0σ) 경계 7곳: S100RK 는 34편과 같다 · P 차이 ≤ 0.13 %p
· revert   — 큰 계단이 800틱 뒤 되돌아오면: 3.0σ 총 알람 6.9844 → 6.5105 ·
             되돌림 뒤 5.9607 → 15.7575 · 2.0σ 되돌림 뒤 PA 4.1131 vs P 1.2467
· loop     — 8시나리오: null·drift·var_drift·step·drift_step·step_two 그대로 ·
             step_clear 1.0895 → 1.0884 (promo 0.02)
· varf     — 동결 중 분산: var_step 1.4862 · var_step_3 5.2366 그대로 ·
             var_step_g700 P 1.9848 (promo 0) · PA 1.4714 (promo 1.0)

  python3 experiments/physical_ai/day35/gate35.py --json <run.json>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[3]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day35 import step_promote as S35
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day35 import (  # type: ignore
        step_promote as S35,
    )


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": lbl, "ok": bool(ok), "value": v} for lbl, ok, v in checks],
    }


def _b3(res: dict[str, Any], gap: int, policy: str) -> dict[str, Any]:
    for x in res["boundary_large"]["rows"]:
        if x["gap"] == gap and x["policy"] == policy:
            return x
    raise KeyError((gap, policy))


def _b2(res: dict[str, Any], gap: int, policy: str) -> dict[str, Any]:
    for x in res["boundary_small"]["rows"]:
        if x["gap"] == gap and x["policy"] == policy:
            return x
    raise KeyError((gap, policy))


def _st(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    for x in res["strength"]["rows"]:
        if x["amp2"] == amp and x["policy"] == policy:
            return x
    raise KeyError((amp, policy))


def _rv(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    for x in res["revert"]["rows"]:
        if x["amp2"] == amp and x["policy"] == policy:
            return x
    raise KeyError((amp, policy))


def _lp(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["loop"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


def _vf(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["varfreeze"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


def _cq(res: dict[str, Any], amp: float, n: int) -> dict[str, Any]:
    for x in res["calibration"]["rows"]:
        if x["amp"] == amp and x["n"] == n:
            return x
    raise KeyError((amp, n))


def _near(a: Any, b: float, tol: float = 1e-4) -> bool:
    return a is not None and abs(float(a) - b) < tol


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 상수 · 정책 · 결정론
# ═══════════════════════════════════════════════════════════════════════════
def setup_gate(res: dict[str, Any]) -> dict[str, Any]:
    env, c, s, smp, det = (
        res["env"],
        res["constants"],
        res["setup"],
        res["samples"],
        res["determinism"],
    )
    import numpy as np

    z = S35.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, S35.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(S35.D25.d2_with_true_cov(z).mean()), 6),
        "lag1_mean": round(
            float(
                np.mean(
                    (z[:, 1:] * z[:, :-1]).sum(axis=(1, 2))
                    / (z[:, :-1] ** 2).sum(axis=(1, 2))
                )
            ),
            6,
        ),
    }
    fl = S35.FLAGS35
    checks = [
        (
            "환경 — Linux x86_64 · CPython 3.12.x · numpy 2.5.4 · 4 vCPU",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"]
            and env["numpy"] == "2.5.4"
            and env["cpu"] == 4,
            f"{env['platform']} · CPython {env['python']} · "
            f"numpy {env['numpy']} · {env['cpu']} vCPU",
        ),
        (
            "34편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · "
            "블록 10틱×80 · "
            "TH_PRE 2.0 · TH_VAR 1.30 · TH15 1.5 · TH_TRACK 32.0 · TH_JUMP 1.5 · "
            "TH_SPLIT 31.0 · 분할 20블록 · 진단 25 · CLEAR_THR 12.59 · h 1 · "
            "M_VIS 600 · 수명 1,200틱 · EARLY_MARGIN 100 · EARLY_MIN 100 · "
            "EARLY_QCL 100.0 · WARM 800 · T 4,800 · N 60",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and _near(c["thr_w200"], 24.1625, 1e-3)
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["th_pre"] == 2.0
            and c["th_var"] == 1.3
            and c["fr_th15"] == 1.5
            and c["th_track"] == 32.0
            and c["th_jump"] == 1.5
            and c["th_split"] == 31.0
            and c["split_blocks"] == 20
            and c["check_c"] == 25
            and _near(c["clear_thr"], 12.59, 0.01)
            and c["h_allow"] == 1
            and c["m_vis"] == 600
            and c["quiet_min"] == 2
            and c["confirm_ev"] == 2
            and c["lifetime_f"] == 1200
            and c["warm"] == 800
            and c["t_c"] == 4800
            and c["n_c"] == 60
            and c["early_margin"] == 100
            and c["early_min"] == 100
            and c["early_qcl"] == 100.0,
            f"thr {c['thr_w200']} · blk {c['blk_l']}×{c['blk_b']} · "
            f"check {c['check_c']} · th_pre {c['th_pre']} · th_var {c['th_var']}",
        ),
        (
            "새 상수 — Q_TH 8.0 · P_SAFE 25 · P_SAFE 민감도 25/50/100/200 · "
            "문턱 6/8/10/12 · 승격 모드 threshold/always/jump · 코어 7정책 · "
            "세기 10정책 · 작은 경계 7곳 × 2정책 · 큰 계단 3.0σ · "
            "되돌림 gap 700 · 800틱 · 2.0/3.0σ · "
            "교정 5세기(0/1.0/1.5/2.0/3.0σ) × 4관측(25/50/100/200) × 200스트림 · "
            "회귀 편향 60스트림 × 2세기 · 분산 드리프트 3시나리오",
            c["q_th"] == 8.0
            and c["p_safe"] == 25
            and c["promo_safes"] == [25, 50, 100, 200]
            and c["q_ths"] == [6.0, 8.0, 10.0, 12.0]
            and c["promo_modes"] == ["threshold", "always", "jump"]
            and len(c["core_pol"]) == 7
            and len(c["strength_pol"]) == 10
            and c["small_bnd_pol"] == ["S100RK_F1200", "S100RK_P_F1200"]
            and c["small_bnd_gaps"] == [300, 500, 700, 900, 1100, 1300, 1500]
            and c["large_amp"] == 3.0
            and c["revert_gap"] == 700
            and c["revert_len"] == 800
            and c["revert_amps"] == [2.0, 3.0]
            and c["cal_amps"] == [0.0, 1.0, 1.5, 2.0, 3.0]
            and c["cal_ns"] == [25, 50, 100, 200]
            and c["cal_n"] == 200
            and c["cal_t"] == 1400
            and c["cal_t0"] == 1000
            and c["cal_qths"] == [6.0, 8.0, 10.0, 12.0]
            and c["cal_bias_amps"] == [2.0, 3.0]
            and c["cal_bias_n"] == 60
            and c["cal_step1"] == 2.0
            and c["vf_scen"] == ["var_step", "var_step_g700", "var_step_3"]
            and c["pre_gaps"]
            == [300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500]
            and c["pre_amp"] == [1.0, 1.5, 2.0, 3.0]
            and c["strength_gap"] == 700,
            f"q_th {c['q_th']} · p_safe {c['p_safe']} · core {len(c['core_pol'])} · "
            f"strength {len(c['strength_pol'])} · cal {len(c['cal_amps'])}×"
            f"{len(c['cal_ns'])}",
        ),
        (
            "정책 플래그 — P threshold·Q8·25 · PA always·Q0 · PJ jump · "
            "P50/P100/P200 P_SAFE 50/100/200 · Q6/Q10/Q12 문턱 6/10/12 · "
            "34편 정책 26개는 promo=None 위임 · 신규 9정책",
            fl["S100RK_P_F1200"]["promo"] == "threshold"
            and fl["S100RK_P_F1200"]["q_th"] == 8.0
            and fl["S100RK_P_F1200"]["p_safe"] == 25
            and fl["S100RK_PA_F1200"]["promo"] == "always"
            and fl["S100RK_PA_F1200"]["q_th"] == 0.0
            and fl["S100RK_PJ_F1200"]["promo"] == "jump"
            and fl["S100RK_P50_F1200"]["p_safe"] == 50
            and fl["S100RK_P100_F1200"]["p_safe"] == 100
            and fl["S100RK_P200_F1200"]["p_safe"] == 200
            and fl["S100RK_Q6_F1200"]["q_th"] == 6.0
            and fl["S100RK_Q10_F1200"]["q_th"] == 10.0
            and fl["S100RK_Q12_F1200"]["q_th"] == 12.0
            and all(
                fl[p]["promo"] == "threshold" and fl[p]["q_th"] == 8.0
                for p in ("S100RK_P50_F1200", "S100RK_P100_F1200",
                          "S100RK_P200_F1200")
            )
            and all(
                fl[p]["promo"] is None
                for p in (
                    "SMOOTH_MV600_F1200",
                    "PRE_F1200",
                    "EARLY_F1200",
                    "S100_F1200",
                    "S100RK_F1200",
                )
            )
            and len(fl) == 35,
            f"FLAGS35 {len(fl)}개 · 신규 9 · "
            f"S100RK_F1200 promo {fl['S100RK_F1200']['promo']}",
        ),
        (
            "결정론 지문 · 표본 수 — d2_mean 6.1xx · lag1 0.3xx · "
            "세기 40런 · 큰 경계 91런 · 작은 경계 14런 · 되돌림 14런 · "
            "루프 56런 · 분산 21런 · 교정 1,000스트림 × 4관측",
            _near(det["d2_mean_16x120"], fp["d2_mean_16x120"], 1e-6)
            and _near(det["lag1_mean"], fp["lag1_mean"], 1e-6)
            and abs(fp["d2_mean_16x120"] - 6.1) < 0.2
            and abs(fp["lag1_mean"] - 0.32) < 0.05
            and smp["strength_ticks"] == 4 * 10 * 60 * 4600
            and smp["boundary_large_ticks"] == 13 * 7 * 60 * 4600
            and smp["boundary_small_ticks"] == 7 * 2 * 60 * 4600
            and smp["revert_ticks"] == 7 * 2 * 60 * 4600
            and smp["loop_ticks"] == 7 * 8 * 60 * 4600
            and smp["varfreeze_ticks"] == 7 * 3 * 60 * 4600
            and smp["calibration_streams"] == 1000
            and smp["calibration_checks"] == 4000
            and smp["bias_streams"] == 120
            and len(s["r_eig"]) == 6,
            f"d2 {fp['d2_mean_16x120']} · lag1 {fp['lag1_mean']} · "
            f"ticks str {smp['strength_ticks']} bnd3 {smp['boundary_large_ticks']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 교정 — 계단 크기 통계 Q 분포 · 문턱 통과율 · 회귀 jump 편향
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    c = res["calibration"]
    q0 = _cq(res, 0.0, 25)
    q1 = _cq(res, 1.0, 25)
    q15 = _cq(res, 1.5, 25)
    q2 = _cq(res, 2.0, 25)
    q3 = _cq(res, 3.0, 25)
    q2b = _cq(res, 2.0, 200)
    q3b = _cq(res, 3.0, 200)
    b2 = c["bias"]["2.0"]
    b3 = c["bias"]["3.0"]
    checks = [
        (
            "귀무(0σ) — Q q50 0.46 · q95 1.01 · max 2.05 · 문턱 6/8/10/12 통과 0.0 %",
            _near(q0["q50"], 0.46, 0.01)
            and _near(q0["q95"], 1.01, 0.01)
            and _near(q0["max"], 2.05, 0.01)
            and q0["pass"] == {"6": 0.0, "8": 0.0, "10": 0.0, "12": 0.0},
            f"q50 {q0['q50']} · q95 {q0['q95']} · max {q0['max']} · "
            f"pass {q0['pass']}",
        ),
        (
            "1.0σ — q50 1.9 · max 4.67 · 문턱 6 통과 0.0 %",
            _near(q1["q50"], 1.9, 0.01)
            and _near(q1["max"], 4.67, 0.01)
            and q1["pass"]["6"] == 0.0,
            f"q50 {q1['q50']} · max {q1['max']} · pass6 {q1['pass']['6']}",
        ),
        (
            "1.5σ — q50 3.61 · 문턱 8 통과 0.0 % · 문턱 6 2.5 %",
            _near(q15["q50"], 3.61, 0.01)
            and q15["pass"]["8"] == 0.0
            and q15["pass"]["6"] == 2.5,
            f"q50 {q15['q50']} · pass6 {q15['pass']['6']} · "
            f"pass8 {q15['pass']['8']}",
        ),
        (
            "2.0σ (25틱) — q50 6.08 · q95 8.88 · pass8 10.5 % · pass10 3.0 %",
            _near(q2["q50"], 6.08, 0.01)
            and _near(q2["q95"], 8.88, 0.01)
            and q2["pass"]["8"] == 10.5
            and q2["pass"]["10"] == 3.0,
            f"q50 {q2['q50']} · q95 {q2['q95']} · pass8 {q2['pass']['8']} · "
            f"pass10 {q2['pass']['10']}",
        ),
        (
            "3.0σ (25틱) — q05 9.47 · q50 13.52 · pass8 99.0 % · pass10 92.5 % · "
            "pass12 69.0 %",
            _near(q3["q05"], 9.47, 0.01)
            and _near(q3["q50"], 13.52, 0.01)
            and q3["pass"]["8"] == 99.0
            and q3["pass"]["10"] == 92.5
            and q3["pass"]["12"] == 69.0,
            f"q05 {q3['q05']} · q50 {q3['q50']} · pass8 {q3['pass']['8']} · "
            f"pass10 {q3['pass']['10']} · pass12 {q3['pass']['12']}",
        ),
        (
            "관측 200틱 — 2.0σ pass8 2.0 % · pass10 0.0 % · 3.0σ q50 12.98 · "
            "pass8 100.0 % · pass10 98.0 % (창이 길수록 흩어짐이 준다)",
            q2b["pass"]["8"] == 2.0
            and q2b["pass"]["10"] == 0.0
            and _near(q3b["q50"], 12.98, 0.01)
            and q3b["pass"]["8"] == 100.0
            and q3b["pass"]["10"] == 98.0,
            f"2.0σ pass8 {q2b['pass']['8']} · 3.0σ q50 {q3b['q50']} · "
            f"pass8 {q3b['pass']['8']} · pass10 {q3b['pass']['10']}",
        ),
        (
            "Q 중앙값은 세기 순 — n=25 0.46 < 1.9 < 3.61 < 6.08 < 13.52 · "
            "n=200 0.11 < 1.54 < 3.35 < 5.72 < 12.98",
            [_cq(res, a, 25)["q50"] for a in (0.0, 1.0, 1.5, 2.0, 3.0)]
            == [0.46, 1.9, 3.61, 6.08, 13.52]
            and [_cq(res, a, 200)["q50"] for a in (0.0, 1.0, 1.5, 2.0, 3.0)]
            == [0.11, 1.54, 3.35, 5.72, 12.98],
            "n=25 "
            + " < ".join(str(_cq(res, a, 25)["q50"])
                         for a in (0.0, 1.0, 1.5, 2.0, 3.0))
            + " · n=200 "
            + " < ".join(str(_cq(res, a, 200)["q50"])
                         for a in (0.0, 1.0, 1.5, 2.0, 3.0)),
        ),
        (
            "회귀 jump 편향(창에 첫 계단 2σ 가 함께 남은 gap 700) — 3.0σ jump0 중앙 "
            "2.433(참 3.0) · q_jump 8.15 < q_post 10.12 · 2.0σ jump0 1.755",
            _near(b3["jump0_median"], 2.433, 0.001)
            and _near(b3["q_jump"]["q50"], 8.15, 0.01)
            and _near(b3["q_post"]["q50"], 10.12, 0.01)
            and b3["q_jump"]["q50"] < b3["q_post"]["q50"]
            and _near(b2["jump0_median"], 1.755, 0.001)
            and b2["jump0_median"] < 2.0
            and b3["jump0_median"] < 3.0 and b3["jump0_median"] > 2.0,
            f"3.0σ jump0 {b3['jump0_median']} ({b3['jump0_min']}~"
            f"{b3['jump0_max']}) · q_jump {b3['q_jump']['q50']} · "
            f"q_post {b3['q_post']['q50']} · 2.0σ jump0 {b2['jump0_median']}",
        ),
        (
            "cp 는 블록 경계 — 3.0σ cp−t2 q05 −704(첫 계단으로 걸림) · q50 −3 · "
            "q95 +4 · max +5 (한 블록 10틱 안) · 지연 q50 39.5틱",
            b3["cp_err"]["q05"] == -704.0
            and b3["cp_err"]["q50"] == -3.0
            and b3["cp_err"]["q95"] == 4.0
            and b3["cp_err"]["max"] == 5.0
            and _near(b3["delay"]["q50"], 39.5, 0.01)
            and b3["cstar"] == [6, 76],
            f"cp err {b3['cp_err']} · delay {b3['delay']['q50']} · "
            f"cstar {b3['cstar']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 세기 스윕 — gap 700틱 · 1.0/1.5/2.0/3.0σ × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    base = _st(res, 3.0, "S100RK_F1200")
    p = _st(res, 3.0, "S100RK_P_F1200")
    pa = _st(res, 3.0, "S100RK_PA_F1200")
    pj = _st(res, 3.0, "S100RK_PJ_F1200")
    p50 = _st(res, 3.0, "S100RK_P50_F1200")
    p100 = _st(res, 3.0, "S100RK_P100_F1200")
    p200 = _st(res, 3.0, "S100RK_P200_F1200")
    q6 = _st(res, 3.0, "S100RK_Q6_F1200")
    q10 = _st(res, 3.0, "S100RK_Q10_F1200")
    q12 = _st(res, 3.0, "S100RK_Q12_F1200")
    b2 = _st(res, 2.0, "S100RK_F1200")
    p2 = _st(res, 2.0, "S100RK_P_F1200")
    pa2 = _st(res, 2.0, "S100RK_PA_F1200")
    q62 = _st(res, 2.0, "S100RK_Q6_F1200")
    q102 = _st(res, 2.0, "S100RK_Q10_F1200")
    b15 = _st(res, 1.5, "S100RK_F1200")
    p15 = _st(res, 1.5, "S100RK_P_F1200")
    pa15 = _st(res, 1.5, "S100RK_PA_F1200")
    b1 = _st(res, 1.0, "S100RK_F1200")
    p1 = _st(res, 1.0, "S100RK_P_F1200")
    pa1 = _st(res, 1.0, "S100RK_PA_F1200")
    all_rows = res["strength"]["rows"]
    checks = [
        (
            "기준선 34편 S100RK 3.0σ — alarm 7.4210 · late2 22.4611 · "
            "detect2 100.0 · freeze 41.65 % · 동결 알람 17.4773",
            _near(base["alarm_pct"], 7.421)
            and _near(base["late2_alarm_pct"], 22.4611)
            and _near(base["detect2_200_pct"], 100.0, 1e-6)
            and _near(base["freeze_pct"], 41.65, 0.01)
            and _near(base["freeze_alarm_pct"], 17.4773),
            f"alarm {base['alarm_pct']} · late2 {base['late2_alarm_pct']} · "
            f"freeze {base['freeze_pct']} · fza {base['freeze_alarm_pct']}",
        ),
        (
            "추천 P 3.0σ — alarm 1.7957(−75.8 %) · late2 0.15(−99.3 %) · "
            "promo 1.0 · 60/60 스트림 · q 중앙 13.17 · q 최소 9.23 · 지연 40틱",
            _near(p["alarm_pct"], 1.7957)
            and _near(p["late2_alarm_pct"], 0.15)
            and _near(p["promo_per_episode"], 1.0)
            and _near(p["promo_stream_pct"], 100.0, 0.01)
            and _near(p["promo_q_median"], 13.17)
            and _near(p["promo_q_min"], 9.23)
            and _near(p["promo_delay_median"], 40.0, 0.01)
            and round((base["late2_alarm_pct"] - p["late2_alarm_pct"])
                      / base["late2_alarm_pct"] * 100, 1) == 99.3
            and round((base["alarm_pct"] - p["alarm_pct"])
                      / base["alarm_pct"] * 100, 1) == 75.8,
            f"alarm {p['alarm_pct']} · late2 {p['late2_alarm_pct']} · "
            f"promo {p['promo_per_episode']} · q {p['promo_q_min']}~"
            f"{p['promo_q_median']} · delay {p['promo_delay_median']}",
        ),
        (
            "추천 P 는 동결을 푼다 — freeze 41.65 → 23.98 % · 동결 알람 "
            "17.4773 → 6.9226 % · detect2 100.0 유지 · 검출 지연 유지",
            _near(p["freeze_pct"], 23.98, 0.01)
            and _near(p["freeze_alarm_pct"], 6.9226)
            and _near(p["detect2_200_pct"], 100.0, 1e-6)
            and _near(p["delay2_median"], base["delay2_median"], 1e-6)
            and _near(p["early_delay2_median"], base["early_delay2_median"]),
            f"freeze {p['freeze_pct']} · fza {p['freeze_alarm_pct']} · "
            f"detect2 {p['detect2_200_pct']} · delay2 "
            f"{p['delay2_median']} / {base['delay2_median']}",
        ),
        (
            "3.0σ 에서는 문턱이 걸리지 않는다 — PA·Q6 = P (1.7957 · 0.15) · "
            "PJ 1.8203 · 0.2167 (q 중앙 9.65 · 회귀 jump 60/60 승격)",
            _near(pa["alarm_pct"], 1.7957)
            and _near(pa["late2_alarm_pct"], 0.15)
            and _near(q6["alarm_pct"], 1.7957)
            and _near(q6["late2_alarm_pct"], 0.15)
            and _near(pj["alarm_pct"], 1.8203)
            and _near(pj["late2_alarm_pct"], 0.2167)
            and _near(pj["promo_q_median"], 9.65)
            and _near(pj["promo_per_episode"], 1.0),
            f"PA {pa['alarm_pct']}/{pa['late2_alarm_pct']} · "
            f"Q6 {q6['alarm_pct']}/{q6['late2_alarm_pct']} · "
            f"PJ {pj['alarm_pct']}/{pj['late2_alarm_pct']} "
            f"(q {pj['promo_q_median']})",
        ),
        (
            "P_SAFE 민감도 3.0σ — 25: 1.7957/0.15 · 50: 19214→1.9214/0.1222 · "
            "100: 2.1866/0.1611 · 200: 2.7373/0.1056 (늦게 승격할수록 알람이 크다)",
            _near(p50["alarm_pct"], 1.9214)
            and _near(p50["late2_alarm_pct"], 0.1222)
            and _near(p100["alarm_pct"], 2.1866)
            and _near(p100["late2_alarm_pct"], 0.1611)
            and _near(p200["alarm_pct"], 2.7373)
            and _near(p200["late2_alarm_pct"], 0.1056)
            and p50["alarm_pct"] > p["alarm_pct"]
            and p100["alarm_pct"] > p50["alarm_pct"]
            and p200["alarm_pct"] > p100["alarm_pct"],
            f"P25 {p['alarm_pct']} · P50 {p50['alarm_pct']} · "
            f"P100 {p100['alarm_pct']} · P200 {p200['alarm_pct']}",
        ),
        (
            "문턱 민감도 3.0σ — Q10 promo 1.0 (q 최소 10.12 · 재검사 1.18) "
            "alarm 1.8105/0.1611 · Q12 promo 0.88 · alarm 2.2877/1.8389",
            _near(q10["promo_per_episode"], 1.0)
            and _near(q10["promo_q_min"], 10.12)
            and _near(q10["promo_attempt_per_episode"], 1.18)
            and _near(q10["alarm_pct"], 1.8105)
            and _near(q10["late2_alarm_pct"], 0.1611)
            and _near(q12["promo_per_episode"], 0.88)
            and _near(q12["alarm_pct"], 2.2877)
            and _near(q12["late2_alarm_pct"], 1.8389)
            and _near(q12["promo_reject_per_episode"], 6.25),
            f"Q10 {q10['alarm_pct']}/{q10['late2_alarm_pct']} promo "
            f"{q10['promo_per_episode']} q_min {q10['promo_q_min']} · "
            f"Q12 {q12['alarm_pct']}/{q12['late2_alarm_pct']} promo "
            f"{q12['promo_per_episode']}",
        ),
        (
            "2.0σ — S100RK 2.9435/4.6833 · P promo 0.13 (문턱 꼬리) 2.85/4.2278 · "
            "PA promo 1.0 1.8098/0.1056 · PJ 1.8199/0.1333 · "
            "Q6 promo 0.72 2.0493/1.1111 · Q10 promo 0.02 3.0116/4.9667",
            _near(b2["alarm_pct"], 2.9435)
            and _near(b2["late2_alarm_pct"], 4.6833)
            and _near(p2["promo_per_episode"], 0.13)
            and _near(p2["alarm_pct"], 2.85)
            and _near(p2["late2_alarm_pct"], 4.2278)
            and _near(pa2["promo_per_episode"], 1.0)
            and _near(pa2["alarm_pct"], 1.8098)
            and _near(pa2["late2_alarm_pct"], 0.1056)
            and _near(q62["promo_per_episode"], 0.72)
            and _near(q62["alarm_pct"], 2.0493)
            and _near(q62["late2_alarm_pct"], 1.1111)
            and _near(q102["promo_per_episode"], 0.02)
            and _near(q102["alarm_pct"], 3.0116)
            and _near(q102["late2_alarm_pct"], 4.9667),
            f"P {p2['alarm_pct']}/{p2['late2_alarm_pct']} promo "
            f"{p2['promo_per_episode']} · PA {pa2['alarm_pct']}/"
            f"{pa2['late2_alarm_pct']} · Q6 {q62['promo_per_episode']} · "
            f"Q10 {q102['promo_per_episode']}",
        ),
        (
            "1.5σ — S100RK 2.033/1.5389 · P promo 0.0 (거절 49.0회/시행) "
            "2.0725/1.7167 · PA promo 1.0 1.663/0.1333",
            _near(b15["alarm_pct"], 2.033)
            and _near(b15["late2_alarm_pct"], 1.5389)
            and _near(p15["promo_per_episode"], 0.0)
            and _near(p15["promo_reject_per_episode"], 49.0)
            and _near(p15["alarm_pct"], 2.0725)
            and _near(p15["late2_alarm_pct"], 1.7167)
            and _near(pa15["promo_per_episode"], 1.0)
            and _near(pa15["alarm_pct"], 1.663)
            and _near(pa15["late2_alarm_pct"], 0.1333),
            f"P {p15['alarm_pct']}/{p15['late2_alarm_pct']} promo "
            f"{p15['promo_per_episode']} rej {p15['promo_reject_per_episode']} · "
            f"PA {pa15['alarm_pct']}/{pa15['late2_alarm_pct']}",
        ),
        (
            "1.0σ — S100RK 3.0725/11.0 · P 3.0736/11.0222 promo 0.0 · "
            "PA promo 0.38 3.0127/10.8333",
            _near(b1["alarm_pct"], 3.0725)
            and _near(b1["late2_alarm_pct"], 11.0)
            and _near(p1["alarm_pct"], 3.0736)
            and _near(p1["late2_alarm_pct"], 11.0222)
            and _near(p1["promo_per_episode"], 0.0)
            and _near(pa1["promo_per_episode"], 0.38)
            and _near(pa1["alarm_pct"], 3.0127)
            and _near(pa1["late2_alarm_pct"], 10.8333),
            f"P {p1['alarm_pct']}/{p1['late2_alarm_pct']} promo "
            f"{p1['promo_per_episode']} · PA {pa1['alarm_pct']}/"
            f"{pa1['late2_alarm_pct']} promo {pa1['promo_per_episode']}",
        ),
        (
            "검출 손실 없음 — 40행 전부 detect2 200틱 100.0 % · gap 알람 0.0 %",
            all(x["detect2_200_pct"] == 100.0 for x in all_rows)
            and all(x["gap_alarm_pct"] == 0.0 for x in all_rows)
            and len(all_rows) == 40,
            f"rows {len(all_rows)} · detect2 최소 "
            f"{min(x['detect2_200_pct'] for x in all_rows)} · gap 최대 "
            f"{max(x['gap_alarm_pct'] for x in all_rows)}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_large_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps_hi = (300, 400, 500, 600, 700, 800, 900, 1000, 1100)
    pairs = [
        (g,
         _b3(res, g, "S100RK_F1200")["alarm_pct"],
         _b3(res, g, "S100RK_P_F1200")["alarm_pct"],
         _b3(res, g, "S100RK_P_F1200")["late2_alarm_pct"])
        for g in gaps_hi
    ]
    s100 = [p[1] for p in pairs]
    p_al = [p[2] for p in pairs]
    p_l2 = [p[3] for p in pairs]
    promo_hi = [_b3(res, g, "S100RK_P_F1200")["promo_per_episode"] for g in gaps_hi]
    g700b = _b3(res, 700, "S100RK_F1200")
    g700p = _b3(res, 700, "S100RK_P_F1200")
    g1200 = _b3(res, 1200, "S100RK_P_F1200")
    g1300 = _b3(res, 1300, "S100RK_P_F1200")
    g1300b = _b3(res, 1300, "S100RK_F1200")
    beat = sum(1 for a, b in zip(s100, p_al, strict=True) if b < a)
    mean_p = round(sum(p_al) / len(p_al), 4)
    mean_b = round(sum(s100) / len(s100), 4)
    l2_mean = round(sum(p_l2) / len(p_l2), 4)
    checks = [
        (
            "gap 300~1,100 아홉 곳 모두 P < S100RK (알람) — 9/9 · "
            "P 평균 1.9011 · S100RK 평균 6.0884 · late2 평균 1.079",
            beat == 9
            and _near(mean_p, 1.9011)
            and _near(mean_b, 6.0884)
            and _near(l2_mean, 1.079),
            f"beat {beat}/9 · mean alarm P {mean_p} vs S100RK {mean_b} · "
            f"late2 {l2_mean}",
        ),
        (
            "gap 300~1,100 에서 P 승격률 1.0 (gap 600 0.98) · P 알람 최대 2.0562 · "
            "최소 1.6351 · late2 최대 2.9667 (gap 400)",
            min(promo_hi) == 0.98
            and max(promo_hi) == 1.0
            and _near(max(p_al), 2.0562)
            and _near(min(p_al), 1.6351)
            and _near(max(p_l2), 2.9667)
            and _near(promo_hi[0], 1.0)
            and _near(promo_hi[3], 0.98),
            f"promo {promo_hi} · alarm {min(p_al)}~{max(p_al)} · "
            f"late2 max {max(p_l2)}",
        ),
        (
            "gap 700 P = 세기 스윕과 같은 값 — alarm 1.7957 · late2 0.15 · "
            "S100RK 7.421/22.4611 · detect2 100.0",
            _near(g700p["alarm_pct"], 1.7957)
            and _near(g700p["late2_alarm_pct"], 0.15)
            and _near(g700b["alarm_pct"], 7.421)
            and _near(g700b["late2_alarm_pct"], 22.4611)
            and _near(g700p["detect2_200_pct"], 100.0, 1e-6),
            f"P {g700p['alarm_pct']}/{g700p['late2_alarm_pct']} · "
            f"S100RK {g700b['alarm_pct']}/{g700b['late2_alarm_pct']}",
        ),
        (
            "gap 1,200(수명 만료 겹침) — P promo 0.88 · alarm 2.5149 · "
            "late2 1.9333 (S100RK 8.3529/25.1889)",
            _near(g1200["promo_per_episode"], 0.88)
            and _near(g1200["alarm_pct"], 2.5149)
            and _near(g1200["late2_alarm_pct"], 1.9333)
            and _near(_b3(res, 1200, "S100RK_F1200")["alarm_pct"], 8.3529)
            and _near(_b3(res, 1200, "S100RK_F1200")["late2_alarm_pct"], 25.1889),
            f"promo {g1200['promo_per_episode']} · alarm {g1200['alarm_pct']} · "
            f"late2 {g1200['late2_alarm_pct']}",
        ),
        (
            "남은 한계 — gap 1,300~1,500 은 승격 0 (조기 가드 마진 100틱에 걸림) · "
            "P = S100RK 그대로 · gap 1,300 alarm 8.1308 · late2 25.7667",
            _near(g1300["promo_per_episode"], 0.0)
            and _near(g1300["alarm_pct"], g1300b["alarm_pct"])
            and _near(g1300["late2_alarm_pct"], g1300b["late2_alarm_pct"])
            and _near(g1300["alarm_pct"], 8.1308)
            and _near(g1300["late2_alarm_pct"], 25.7667)
            and all(
                _b3(res, g, "S100RK_P_F1200")["alarm_pct"]
                == _b3(res, g, "S100RK_F1200")["alarm_pct"]
                for g in (1300, 1400, 1500)
            )
            and all(
                _b3(res, g, "S100RK_P_F1200")["promo_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
            ),
            f"g1300 promo {g1300['promo_per_episode']} alarm "
            f"{g1300['alarm_pct']} late2 {g1300['late2_alarm_pct']}",
        ),
        (
            "gap 300~1,100 평균 알람 — P25 1.9011 · P50 1.8723 · P100 2.1087 · "
            "P200 2.6268 · PA 1.9159 · PJ 2.3777 (P50 이 가장 낮지만 P25 와 0.03 차)",
            _near(round(sum(_b3(res, g, "S100RK_P50_F1200")["alarm_pct"]
                            for g in gaps_hi) / 9, 4), 1.8723)
            and _near(round(sum(_b3(res, g, "S100RK_P100_F1200")["alarm_pct"]
                                for g in gaps_hi) / 9, 4), 2.1087)
            and _near(round(sum(_b3(res, g, "S100RK_P200_F1200")["alarm_pct"]
                                for g in gaps_hi) / 9, 4), 2.6268)
            and _near(round(sum(_b3(res, g, "S100RK_PA_F1200")["alarm_pct"]
                                for g in gaps_hi) / 9, 4), 1.9159)
            and _near(round(sum(_b3(res, g, "S100RK_PJ_F1200")["alarm_pct"]
                                for g in gaps_hi) / 9, 4), 2.3777),
            "P25 "
            + str(mean_p)
            + " · P50 1.8723 · P100 2.1087 · P200 2.6268 · PA 1.9159 · "
            "PJ 2.3777",
        ),
        (
            "P_SAFE 클수록 late2 는 더 낮고 알람은 더 높다 — 평균 late2 "
            "P25 1.079 · P50 0.5228 · P100 0.187 · P200 0.1278 · "
            "PJ 3.1722 (회귀 jump 잔여 0.57σ)",
            _near(round(sum(_b3(res, g, "S100RK_P50_F1200")["late2_alarm_pct"]
                            for g in gaps_hi) / 9, 4), 0.5228)
            and _near(round(sum(_b3(res, g, "S100RK_P100_F1200")["late2_alarm_pct"]
                                for g in gaps_hi) / 9, 4), 0.187)
            and _near(round(sum(_b3(res, g, "S100RK_P200_F1200")["late2_alarm_pct"]
                                for g in gaps_hi) / 9, 4), 0.1278)
            and _near(round(sum(_b3(res, g, "S100RK_PJ_F1200")["late2_alarm_pct"]
                                for g in gaps_hi) / 9, 4), 3.1722),
            "P25 1.079 · P50 0.5228 · P100 0.187 · P200 0.1278 · PJ 3.1722",
        ),
        (
            "큰 계단 경계 전수 — 13 gap × 7정책 91행 · detect2 전부 100.0 %",
            len(res["boundary_large"]["rows"]) == 91
            and all(
                x["detect2_200_pct"] == 100.0
                for x in res["boundary_large"]["rows"]
            )
            and all(x["amp2"] == 3.0 for x in res["boundary_large"]["rows"]),
            f"rows {len(res['boundary_large']['rows'])} · detect2 최소 "
            f"{min(x['detect2_200_pct'] for x in res['boundary_large']['rows'])}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 작은 계단 경계 — gap 7곳 · 2.0σ × 2정책(S100RK · P)
# ═══════════════════════════════════════════════════════════════════════════
def boundary_small_gate(res: dict[str, Any]) -> dict[str, Any]:
    ref34 = {300: 3.5333, 500: 5.8957, 700: 2.9435, 900: 2.7674, 1100: 2.9058,
             1300: 2.5768, 1500: 2.6072}
    l34 = {300: 3.4111, 500: 2.6889, 700: 4.6833, 900: 4.1389, 1100: 4.2667,
           1300: 5.0444, 1500: 4.6056}
    gaps = (300, 500, 700, 900, 1100, 1300, 1500)
    same = all(
        _near(_b2(res, g, "S100RK_F1200")["alarm_pct"], ref34[g])
        and _near(_b2(res, g, "S100RK_F1200")["late2_alarm_pct"], l34[g])
        for g in gaps
    )
    diffs = [
        _b2(res, g, "S100RK_P_F1200")["alarm_pct"]
        - _b2(res, g, "S100RK_F1200")["alarm_pct"]
        for g in gaps
    ]
    promos = [_b2(res, g, "S100RK_P_F1200")["promo_per_episode"] for g in gaps]
    checks = [
        (
            "S100RK(승격 없음) 은 34편 경계와 같다 — gap 300 3.5333 · 500 5.8957 · "
            "700 2.9435 · 900 2.7674 · 1100 2.9058 · 1300 2.5768 · 1500 2.6072",
            same,
            "alarm "
            + " · ".join(
                f"{g} {_b2(res, g, 'S100RK_F1200')['alarm_pct']}" for g in gaps
            ),
        ),
        (
            "P 는 2.0σ 에서 거의 그대로 — 알람 차 −0.1207 ~ +0.0000 %p · "
            "가장 큰 차 gap 500 5.8957 → 5.7750",
            _near(min(diffs), -0.1207)
            and _near(max(diffs), 0.0)
            and _near(_b2(res, 500, "S100RK_P_F1200")["alarm_pct"], 5.775)
            and _near(_b2(res, 700, "S100RK_P_F1200")["alarm_pct"], 2.85),
            f"diff {round(min(diffs), 4)} ~ {round(max(diffs), 4)} · "
            f"g500 {_b2(res, 500, 'S100RK_P_F1200')['alarm_pct']} · "
            f"g700 {_b2(res, 700, 'S100RK_P_F1200')['alarm_pct']}",
        ),
        (
            "2.0σ 승격률은 0.0~0.13 뿐 — gap 1300·1500 은 승격 0 이라 동일 · "
            "gap 700 0.13 (문턱 8 꼬리)",
            promos == [0.1, 0.03, 0.13, 0.08, 0.1, 0.0, 0.0]
            and _near(_b2(res, 1300, "S100RK_P_F1200")["alarm_pct"], 2.5768)
            and _near(_b2(res, 1500, "S100RK_P_F1200")["alarm_pct"], 2.6072),
            f"promo {promos}",
        ),
        (
            "작은 경계 전수 — 7 gap × 2정책 14행 · detect2 전부 100.0 % · 2.0σ",
            len(res["boundary_small"]["rows"]) == 14
            and all(
                x["detect2_200_pct"] == 100.0
                for x in res["boundary_small"]["rows"]
            )
            and all(x["amp2"] == 2.0 for x in res["boundary_small"]["rows"]),
            f"rows {len(res['boundary_small']['rows'])} · detect2 최소 "
            f"{min(x['detect2_200_pct'] for x in res['boundary_small']['rows'])}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 되돌림 — 두 번째 계단이 800틱 뒤 원래대로 (gap 700 · 2.0/3.0σ)
# ═══════════════════════════════════════════════════════════════════════════
def revert_gate(res: dict[str, Any]) -> dict[str, Any]:
    b3 = _rv(res, 3.0, "S100RK_F1200")
    p3 = _rv(res, 3.0, "S100RK_P_F1200")
    pa3 = _rv(res, 3.0, "S100RK_PA_F1200")
    pj3 = _rv(res, 3.0, "S100RK_PJ_F1200")
    p50 = _rv(res, 3.0, "S100RK_P50_F1200")
    p100 = _rv(res, 3.0, "S100RK_P100_F1200")
    p200 = _rv(res, 3.0, "S100RK_P200_F1200")
    b2 = _rv(res, 2.0, "S100RK_F1200")
    p2 = _rv(res, 2.0, "S100RK_P_F1200")
    pa2 = _rv(res, 2.0, "S100RK_PA_F1200")
    pj2 = _rv(res, 2.0, "S100RK_PJ_F1200")
    checks = [
        (
            "3.0σ 되돌림 기준선 S100RK — 총 알람 6.9844 · late2 21.9944 · "
            "되돌림 뒤 5.9607 · 재무장 73.3 %",
            _near(b3["alarm_pct"], 6.9844)
            and _near(b3["late2_alarm_pct"], 21.9944)
            and _near(b3["post_clear_alarm_pct"], 5.9607)
            and _near(b3["rearm_pct"], 73.3),
            f"alarm {b3['alarm_pct']} · late2 {b3['late2_alarm_pct']} · "
            f"post {b3['post_clear_alarm_pct']} · rearm {b3['rearm_pct']}",
        ),
        (
            "3.0σ 되돌림에서 P — late2 21.9944 → 0.2 라도 되돌림 뒤 알람 "
            "5.9607 → 15.7575 (2.64배) · 총 6.9844 → 6.5105 (−6.8 %) · "
            "재무장 73.3 → 20.0 % · PA = P",
            _near(p3["late2_alarm_pct"], 0.2)
            and _near(p3["post_clear_alarm_pct"], 15.7575)
            and _near(p3["alarm_pct"], 6.5105)
            and _near(pa3["alarm_pct"], 6.5105)
            and _near(pa3["post_clear_alarm_pct"], 15.7575)
            and round((b3["post_clear_alarm_pct"] - p3["post_clear_alarm_pct"])
                      / b3["post_clear_alarm_pct"] * 100, 1) == -164.4
            and round((b3["alarm_pct"] - p3["alarm_pct"])
                      / b3["alarm_pct"] * 100, 1) == 6.8
            and _near(p3["rearm_pct"], 20.0, 0.01),
            f"late2 {p3['late2_alarm_pct']} · post {p3['post_clear_alarm_pct']} "
            f"· total {p3['alarm_pct']} · rearm {p3['rearm_pct']}",
        ),
        (
            "3.0σ 되돌림 PJ — 총 4.5750 · late2 0.2611 · 되돌림 뒤 9.4267 "
            "(회귀 jump 가 0.57σ 덜 올려 반대 계단이 약하다) · "
            "P50 7.8377 · P100 8.829 · P200 9.4525",
            _near(pj3["alarm_pct"], 4.575)
            and _near(pj3["late2_alarm_pct"], 0.2611)
            and _near(pj3["post_clear_alarm_pct"], 9.4267)
            and _near(p50["alarm_pct"], 7.8377)
            and _near(p50["post_clear_alarm_pct"], 19.6729)
            and _near(p100["alarm_pct"], 8.829)
            and _near(p100["post_clear_alarm_pct"], 22.2778)
            and _near(p200["alarm_pct"], 9.4525)
            and _near(p200["post_clear_alarm_pct"], 22.5811),
            f"PJ {pj3['alarm_pct']}/{pj3['post_clear_alarm_pct']} · "
            f"P50 {p50['alarm_pct']} · P100 {p100['alarm_pct']} · "
            f"P200 {p200['alarm_pct']}",
        ),
        (
            "2.0σ 되돌림 기준선 S100RK — 총 2.5337 · late2 4.9333 · "
            "되돌림 뒤 0.2912",
            _near(b2["alarm_pct"], 2.5337)
            and _near(b2["late2_alarm_pct"], 4.9333)
            and _near(b2["post_clear_alarm_pct"], 0.2912),
            f"alarm {b2['alarm_pct']} · late2 {b2['late2_alarm_pct']} · "
            f"post {b2['post_clear_alarm_pct']}",
        ),
        (
            "2.0σ 되돌림 — P promo 0.17 총 2.7232 · 되돌림 뒤 1.2467 · "
            "PA promo 1.15 총 2.8862 · 되돌림 뒤 4.1131 · PJ 3.1728",
            _near(p2["promo_per_episode"], 0.17)
            and _near(p2["alarm_pct"], 2.7232)
            and _near(p2["post_clear_alarm_pct"], 1.2467)
            and _near(pa2["promo_per_episode"], 1.15)
            and _near(pa2["alarm_pct"], 2.8862)
            and _near(pa2["post_clear_alarm_pct"], 4.1131)
            and _near(pj2["post_clear_alarm_pct"], 3.1728)
            and pa2["post_clear_alarm_pct"] > 3 * p2["post_clear_alarm_pct"],
            f"P {p2['alarm_pct']}/post {p2['post_clear_alarm_pct']} promo "
            f"{p2['promo_per_episode']} · PA {pa2['alarm_pct']}/post "
            f"{pa2['post_clear_alarm_pct']} promo {pa2['promo_per_episode']}",
        ),
        (
            "되돌림 전수 — 2세기 × 7정책 14행 · detect2 전부 100.0 % · "
            "S100RK 는 승격 0 · PA 만 1.0 이상",
            len(res["revert"]["rows"]) == 14
            and all(
                x["detect2_200_pct"] == 100.0 for x in res["revert"]["rows"]
            )
            and _rv(res, 3.0, "S100RK_F1200")["promo_per_episode"] == 0.0
            and _rv(res, 2.0, "S100RK_F1200")["promo_per_episode"] == 0.0
            and pa3["promo_per_episode"] > 1.0
            and pa2["promo_per_episode"] > 1.0,
            f"rows {len(res['revert']['rows'])} · PA promo {pa3['promo_per_episode']}"
            f"/{pa2['promo_per_episode']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# G. 폐루프 — 8시나리오 × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    same_scen = {
        "null": 0.1355,
        "drift_002": 0.2395,
        "drift_004": 0.9442,
        "var_drift": 0.2797,
        "step": 1.3264,
        "drift_step": 1.3391,
        "step_two": 2.5489,
    }
    pols = res["loop"]["policies"]
    ident = all(
        _lp(res, sc, pol)["alarm_pct"] == v
        for sc, v in same_scen.items()
        for pol in pols
    )
    zero = all(
        _lp(res, sc, pol)["promo_per_episode"] == 0.0
        for sc, _ in same_scen.items()
        for pol in pols
    )
    sc_b = _lp(res, "step_clear", "S100RK_F1200")
    sc_p = _lp(res, "step_clear", "S100RK_P_F1200")
    sc_pa = _lp(res, "step_clear", "S100RK_PA_F1200")
    checks = [
        (
            "일곱 시나리오는 34편 S100RK 와 같은 값 — null 0.1355 · drift_002 "
            "0.2395 · drift_004 0.9442 · var_drift 0.2797 · step 1.3264 · "
            "drift_step 1.3391 · step_two 2.5489 (7정책 모두 · 승격 0)",
            ident and zero,
            " · ".join(
                f"{sc} {_lp(res, sc, 'S100RK_P_F1200')['alarm_pct']}"
                for sc in same_scen
            ),
        ),
        (
            "step_clear 만 승격 0.02 (60스트림 중 1) — S100RK 1.0895 → "
            "P 1.0884 · PA 1.0862 · P100 1.0902",
            _near(sc_b["alarm_pct"], 1.0895)
            and _near(sc_p["alarm_pct"], 1.0884)
            and _near(sc_pa["alarm_pct"], 1.0862)
            and _near(sc_p["promo_per_episode"], 0.02)
            and _near(_lp(res, "step_clear", "S100RK_P100_F1200")["alarm_pct"],
                      1.0902),
            f"S100RK {sc_b['alarm_pct']} · P {sc_p['alarm_pct']} (promo "
            f"{sc_p['promo_per_episode']}) · PA {sc_pa['alarm_pct']}",
        ),
        (
            "폐루프 검출은 S100RK 와 같다 — step 100.0 · step_clear 98.33 · "
            "drift_step 96.67 · step_two 100.0(두 번째 계단 100.0 · late2 4.3) · "
            "step_clear 되돌림 뒤 알람 0.2345 → 0.2646 (+0.03 %p)",
            all(
                _lp(res, sc, pol)["detect_200_pct"] == v
                for sc, v in (
                    ("step", 100.0),
                    ("step_clear", 98.33),
                    ("drift_step", 96.67),
                    ("step_two", 100.0),
                )
                for pol in pols
            )
            and all(
                _lp(res, "step_two", pol)["late2_alarm_pct"] == 4.3
                for pol in pols
            )
            and _near(sc_b["post_clear_alarm_pct"], 0.2345)
            and _near(sc_p["post_clear_alarm_pct"], 0.2646)
            and len(res["loop"]["rows"]) == 56,
            f"step_clear detect200 {sc_p['detect_200_pct']} · post_clear "
            f"{sc_b['post_clear_alarm_pct']} → {sc_p['post_clear_alarm_pct']} · "
            f"rows {len(res['loop']['rows'])}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# H. 동결 중 분산 드리프트 — 3시나리오 × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    pols = res["varfreeze"]["policies"]
    vs = _vf(res, "var_step", "S100RK_P_F1200")
    v3 = _vf(res, "var_step_3", "S100RK_P_F1200")
    g7b = _vf(res, "var_step_g700", "S100RK_F1200")
    g7p = _vf(res, "var_step_g700", "S100RK_P_F1200")
    g7a = _vf(res, "var_step_g700", "S100RK_PA_F1200")
    g7j = _vf(res, "var_step_g700", "S100RK_PJ_F1200")
    checks = [
        (
            "var_step · var_step_3 은 34편 S100RK 그대로 — 1.4862 · 5.2366 "
            "(7정책 모두 · 승격 0 · 조기 재동결 0)",
            all(_vf(res, "var_step", pol)["alarm_pct"] == 1.4862 for pol in pols)
            and all(
                _vf(res, "var_step_3", pol)["alarm_pct"] == 5.2366 for pol in pols
            )
            and _near(vs["promo_per_episode"], 0.0)
            and _near(v3["promo_per_episode"], 0.0)
            and _near(vs["early_refreezes_per_episode"], 0.0)
            and _near(v3["early_refreezes_per_episode"], 0.0),
            f"var_step {vs['alarm_pct']} · var_step_3 {v3['alarm_pct']}",
        ),
        (
            "var_step_g700(2.0σ 두 번째 계단) — S100RK 1.9225 · P promo 0.0 "
            "1.9848 (+0.0623: 경계 블록 비움 몫) · PA promo 1.0 1.4714 · "
            "late2 2.3056 → 0.7278 · PJ 1.458",
            _near(g7b["alarm_pct"], 1.9225)
            and _near(g7p["alarm_pct"], 1.9848)
            and _near(g7p["promo_per_episode"], 0.0)
            and _near(g7a["alarm_pct"], 1.4714)
            and _near(g7a["promo_per_episode"], 1.0)
            and _near(g7a["late2_alarm_pct"], 0.7278)
            and _near(g7b["late2_alarm_pct"], 2.3056)
            and _near(g7j["alarm_pct"], 1.458),
            f"S100RK {g7b['alarm_pct']} · P {g7p['alarm_pct']} · "
            f"PA {g7a['alarm_pct']} (late2 {g7a['late2_alarm_pct']}) · "
            f"PJ {g7j['alarm_pct']}",
        ),
        (
            "분산 드리프트 전수 — 3시나리오 × 7정책 21행 · 조기 재동결은 "
            "var_step_g700 에서만 1.0",
            len(res["varfreeze"]["rows"]) == 21
            and all(
                _vf(res, "var_step_g700", pol)["early_refreezes_per_episode"]
                == 1.0
                for pol in pols
            ),
            f"rows {len(res['varfreeze']['rows'])} · g700 early "
            f"{g7p['early_refreezes_per_episode']}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — 계단 크기 통계 Q · 문턱 통과율 · 회귀 jump 편향", calib_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0~3.0σ × 10정책", strength_gate),
    ("bnd3", "큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 7정책", boundary_large_gate),
    ("bnd2", "작은 계단 경계 — gap 7곳 · 2.0σ × 2정책", boundary_small_gate),
    ("revert", "되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)", revert_gate),
    ("loop", "폐루프 — 7정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 7정책", varfreeze_gate),
)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"sections": {}, "passed": 0, "total": 0}
    for key, label, fn in SECTIONS:
        pack = fn(res)
        pack["label"] = label
        out["sections"][key] = pack
        out["passed"] += pack["passed"]
        out["total"] += pack["total"]
    out["green"] = out["passed"] == out["total"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--json", required=True, help="step_promote.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("35편 게이트 — 큰 계단 기준선 승격")
    lines.append(
        f"종합: {ev['passed']}/{ev['total']} · {'GREEN' if ev['green'] else 'RED'}"
    )
    for key, label, _ in SECTIONS:
        s = ev["sections"][key]
        lines.append("")
        lines.append(
            f"[{key}] {label} — {s['passed']}/{s['total']} "
            f"{'GREEN' if s['green'] else 'RED'}"
        )
        for c in s["checks"]:
            mark = "PASS" if c["ok"] else "FAIL"
            lines.append(f"  {mark}  {c['label']}")
            lines.append(f"        → {c['value']}")

    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.txt:
        p = Path(args.txt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return 0 if ev["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
