"""31편 게이트 — 창 앞 변화점 가드를 한 화면에.

· setup    — 환경 · 30편 상수 그대로 · 새 상수(창 800 · 블록 80 · c 4..76 · TH_PRE 2.0 ·
             gap 600~1,500 · 세기 1.0~3.0σ · M 0~750) · 표본 · 결정론
· calib    — [800, 1600) 창 T_pre 문턱 교정(정상 2,000창 max 1.401 → TH_PRE 2.0
             오탐 0 %) · 선형 드리프트 0 % · 분산 드리프트 0.70 % · 단순 80블록 분할
             검정은 드리프트 100 % · 위치 9곳 검출 99.67~100 % · 세기 1.0→19.33 % ·
             1.5→98.0 % · 2.0→100 %
· boundary — gap 600~1,500: 창 앞(gap 1,000)에서 30편 MV600 10.3554 → PRE 5.6707 % ·
             late2 64.65 → 4.2944 %(흡수 0.1667) · 겹침과 창 뒤는 SMOOTH 와 정확히 같다
· strength — gap 1,000 세기 1.0/1.5/2.0/3.0σ: 가드가 못 잡는 약한 계단은 폴백 M 이
· sweep    — PRE + M 0~750: gap 1,000 에서 폴백이 한 번도 안 켜진다(모두 5.6707 %)
· loop     — 6정책 × 8시나리오: 경계 밖 7시나리오에서 SMOOTH 와 같다(step_clear 만
             pre 0.05회 · +0.031 %p)

  python3 experiments/physical_ai/day31/gate31.py --json <run.json>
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
    from experiments.physical_ai.day31 import prewindow_change_guard as P31
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day31 import prewindow_change_guard as P31  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": lbl, "ok": bool(ok), "value": v} for lbl, ok, v in checks],
    }


def _loop(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["loop"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


def _bnd(res: dict[str, Any], gap: int, policy: str) -> dict[str, Any]:
    for x in res["boundary"]["rows"]:
        if x["gap"] == gap and x["policy"] == policy:
            return x
    raise KeyError((gap, policy))


def _st(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    for x in res["strength"]["rows"]:
        if x["amp2"] == amp and x["policy"] == policy:
            return x
    raise KeyError((amp, policy))


def _sw(res: dict[str, Any], mvis: int) -> dict[str, Any]:
    for x in res["sweep"]["rows"]:
        if x["mvis"] == mvis:
            return x
    raise KeyError(mvis)


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 상수 · 결정론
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

    z = P31.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, P31.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(P31.D25.d2_with_true_cov(z).mean()), 6),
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
            "30편 상수 그대로 — W 200 · V 100 · "
            "L 300 · 임계값 24.1625 · 블록 10틱×80 · "
            "진단 주기 25 · CLEAR_THR 12.59 · h 1 · TH_JUMP 1.5 · TH_SPLIT 31.0 · "
            "TH_TRACK 32.0 · TH_TRACK_W 30.0 · M_VIS 600 · 수명 1,200틱",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["blk_span"] == 800
            and c["check_c"] == 25
            and abs(c["clear_thr"] - 12.59) < 0.01
            and c["h_allow"] == 1
            and c["th_jump"] == 1.5
            and c["th_split"] == 31.0
            and c["th_track"] == 32.0
            and c["th_track_w"] == 30.0
            and c["m_vis"] == 600
            and c["lifetime_f"] == 1200,
            f"thr {c['thr_w200']} · check {c['check_c']} · clear {c['clear_thr']}",
        ),
        (
            "새 상수 — PRE_SPAN 800(=W0 200 + M_VIS 600) · "
            "블록 80 · 후보 c 4..76(73) · "
            "TH_PRE 2.0 · gap 600~1,500(10) · 세기 1.0/1.5/2.0/3.0σ · 위치 9곳 · "
            "M 0/150/300/450/600/750 · 교정 T 1,800(창 [800,1600)) · N_CAL 2,000 · "
            "N_CAL_STEP 300 · T_C 4800 · N_C 60",
            c["pre_span"] == 800
            and c["pre_blocks"] == 80
            and c["pre_grid"] == [4, 76]
            and c["n_pre_grid"] == 73
            and c["th_pre"] == 2.0
            and c["pre_gaps"]
            == [600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500]
            and c["pre_amp"] == [1.0, 1.5, 2.0, 3.0]
            and c["pre_pos"] == [4, 10, 20, 30, 40, 50, 60, 70, 76]
            and c["pre_mvis_m"] == [0, 150, 300, 450, 600, 750]
            and c["cal_t"] == 1800
            and c["cal_t_obs"] == 1600
            and c["n_cal"] == 2000
            and c["n_cal_step"] == 300
            and c["strength_gap"] == 1000
            and c["t_c"] == 4800
            and c["n_c"] == 60,
            f"pre_span {c['pre_span']} · grid {c['pre_grid']} · th_pre {c['th_pre']}",
        ),
        (
            "R 상관행렬 양정치(고유값 0.2712~1.8806) · AR(1) φ=0.6 검증 lag1 0.5994 · "
            "D 6 · φ 0.3",
            abs(s["r_eig"][0] - 0.2712) < 1e-3
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and abs(s["ar1_check"]["lag1"] - 0.6) < 0.01
            and c["D"] == 6
            and abs(c["phi"] - 0.3) < 1e-9,
            f"eig {s['r_eig'][0]}~{s['r_eig'][-1]} · lag1 {s['ar1_check']['lag1']}",
        ),
        (
            "표본 — 교정 창 12,500(4×2,000 + 300×15) · "
            "경계 16,560,000틱(6정책×10gap) · "
            "세기 3,312,000틱(3정책×4세기) · M 스윕 1,656,000틱(6M) · "
            "폐루프 13,248,000틱(6정책×8시나리오)",
            smp["calibration_windows"] == 12500
            and smp["calibration_streams"] == 12500
            and smp["boundary_ticks"] == 16560000
            and smp["strength_ticks"] == 3312000
            and smp["sweep_ticks"] == 1656000
            and smp["loop_ticks"] == 13248000
            and s["sizes"]["n_position"] == 9
            and s["sizes"]["n_amplitude"] == 4
            and s["sizes"]["n_mixed"] == 2
            and s["sizes"]["n_boundary_gaps"] == 10
            and s["sizes"]["n_boundary_policies"] == 6
            and s["sizes"]["n_strength_amps"] == 4
            and s["sizes"]["n_strength_policies"] == 3
            and s["sizes"]["n_sweep_m"] == 6
            and s["sizes"]["n_loop_policies"] == 6
            and s["sizes"]["n_loop_scenarios"] == 8,
            smp,
        ),
        (
            "결정론 — 같은 씨드로 다시 굴린 16스트림 지문이 기록과 일치",
            fp == det,
            f"{fp} vs {det}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 교정 — 창 앞 계단 증거 T_pre 와 단순 블록 분할 검정
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    cal = res["calibration"]
    w = cal["windows"]
    pos = cal["position"]
    amp = cal["amplitude"]
    mix = cal["mixed"]
    thr = cal["split_threshold"]
    det_pos = [pos[k]["step"]["fp_pct"] for k in pos]
    exact = [pos[k]["cstar_exact_pct"] for k in pos]
    cs_ok = all(pos[k]["cstar_median"] == int(k) for k in pos)
    checks = [
        (
            "정상 창 2,000표본 T_pre — q50 0.419 · q90 0.662 · q99 0.996 · "
            "q995 1.126 · q999 1.293 · max 1.401 → 문턱 TH_PRE 2.0 오탐 0.00 %",
            w["null"]["n"] == 2000
            and w["null"]["step"]["q50"] == 0.419
            and w["null"]["step"]["q90"] == 0.662
            and w["null"]["step"]["q99"] == 0.996
            and w["null"]["step"]["q995"] == 1.126
            and w["null"]["step"]["q999"] == 1.293
            and w["null"]["step"]["max"] == 1.401
            and w["null"]["step"]["threshold"] == 2.0
            and w["null"]["step"]["fp_pct"] == 0.0,
            w["null"]["step"],
        ),
        (
            "선형 드리프트에 조용 — δ=0.002 q50 0.418 · q995 1.177 · max 1.652 · "
            "오탐 0.00 % · δ=0.004 q50 0.415 · max 1.457 · 오탐 0.00 % (드리프트는 "
            "기울기 β 가 먹는다)",
            w["drift_002"]["step"]["q50"] == 0.418
            and w["drift_002"]["step"]["q995"] == 1.177
            and w["drift_002"]["step"]["max"] == 1.652
            and w["drift_002"]["step"]["fp_pct"] == 0.0
            and w["drift_004"]["step"]["q50"] == 0.415
            and w["drift_004"]["step"]["max"] == 1.457
            and w["drift_004"]["step"]["fp_pct"] == 0.0,
            {
                "d002": w["drift_002"]["step"],
                "d004": w["drift_004"]["step"],
            },
        ),
        (
            "분산 드리프트(1→1.5 배) — q50 0.763 · "
            "q995 2.086 · q999 2.541 · max 2.985 · "
            "TH_PRE 2.0 오탐 0.70 % (정상·선형 드리프트 0 % 와 비교해 유일한 누수)",
            w["var_drift"]["step"]["q50"] == 0.763
            and w["var_drift"]["step"]["q995"] == 2.086
            and w["var_drift"]["step"]["q999"] == 2.541
            and w["var_drift"]["step"]["max"] == 2.985
            and w["var_drift"]["step"]["fp_pct"] == 0.7,
            w["var_drift"]["step"],
        ),
        (
            "단순 80블록 분할 검정(문턱은 정상 q999 32.9 · "
            "정상 오탐 0.1 %)은 쓰지 못한다 "
            "— δ=0.002 q50 120.185 · q995 174.116 오탐 100.0 %, δ=0.004 q50 430.997 · "
            "q995 541.114 오탐 100.0 %, 분산 드리프트 14.85 %",
            thr == 32.9
            and w["null"]["split"]["fp_pct"] == 0.1
            and w["drift_002"]["split"]["q50"] == 120.185
            and w["drift_002"]["split"]["q995"] == 174.116
            and w["drift_002"]["split"]["fp_pct"] == 100.0
            and w["drift_004"]["split"]["q50"] == 430.997
            and w["drift_004"]["split"]["q995"] == 541.114
            and w["drift_004"]["split"]["fp_pct"] == 100.0
            and w["var_drift"]["split"]["fp_pct"] == 14.85,
            {k: w[k]["split"]["fp_pct"] for k in w},
        ),
        (
            "위치 9곳(블록 4..76) +2σ(300표본씩) — 검출 99.67~100.0 % · "
            "변화점 c* 중앙값이 "
            "모든 위치에서 참 c 와 같다 · c* 정확 95.7~99.3 %",
            len(pos) == 9
            and all(pos[k]["step"]["n"] == 300 for k in pos)
            and cs_ok
            and min(det_pos) == 99.67
            and max(det_pos) == 100.0
            and min(exact) == 95.7
            and max(exact) == 99.3,
            {k: (pos[k]["cstar_median"], pos[k]["step"]["fp_pct"]) for k in pos},
        ),
        (
            "세기(블록 40) — 1.0σ 19.33 %(q50 1.539) · 1.5σ 98.0 %(3.263) · "
            "2.0σ 100.0 %(5.768) · 3.0σ 100.0 %(12.78) — 1.5σ 부터 확실히 잡는다",
            amp["1.0"]["step"]["fp_pct"] == 19.33
            and amp["1.0"]["step"]["q50"] == 1.539
            and amp["1.5"]["step"]["fp_pct"] == 98.0
            and amp["1.5"]["step"]["q50"] == 3.263
            and amp["2.0"]["step"]["fp_pct"] == 100.0
            and amp["2.0"]["step"]["q50"] == 5.768
            and amp["3.0"]["step"]["fp_pct"] == 100.0
            and amp["3.0"]["step"]["q50"] == 12.78,
            {k: (amp[k]["step"]["fp_pct"], amp[k]["step"]["q50"]) for k in amp},
        ),
        (
            "드리프트·분산 위 계단 — δ=0.002+2σ 100.0 %(c* 40) · 분산 드리프트+2σ "
            "100.0 %(c* 40) — 기울기와 계단을 함께 있어도 갈린다",
            mix["drift_002_step_2"]["step"]["fp_pct"] == 100.0
            and mix["drift_002_step_2"]["cstar_median"] == 40
            and mix["drift_002_step_2"]["step"]["q50"] == 5.675
            and mix["var_drift_step_2"]["step"]["fp_pct"] == 100.0
            and mix["var_drift_step_2"]["cstar_median"] == 40
            and mix["var_drift_step_2"]["step"]["q50"] == 5.813,
            {k: (mix[k]["cstar_median"], mix[k]["step"]["fp_pct"]) for k in mix},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 경계 — gap 600~1,500 × 6정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    def B(gap: int, pol: str) -> dict[str, Any]:
        return _bnd(res, gap, pol)

    sm = "SMOOTH_SPLIT_F1200"
    mv = "SMOOTH_MV600_F1200"
    pre = "PRE_F1200"
    t29 = "TRACK_SPLIT_F1200"
    checks = [
        (
            "gap 1,000틱(창 앞 100 %) — PRE: 알람 5.6707 %(30편 MV600 10.3554 · 흡수 "
            "SMOOTH 4.5565) · late2 4.2944 %(MV600 64.65 · "
            "SMOOTH 0.1667) · 창 앞 재동결 "
            "1.0회 · 분할 0 · 유예 0.0 · 검출2 100.0 % · "
            "동결 몫 52.22 % · 동결 중 알람 "
            "10.6678 %(MV600 28.9268) · 평균 동결 1,163.3틱",
            B(1000, pre)["alarm_pct"] == 5.6707
            and B(1000, mv)["alarm_pct"] == 10.3554
            and B(1000, sm)["alarm_pct"] == 4.5565
            and B(1000, pre)["late2_alarm_pct"] == 4.2944
            and B(1000, mv)["late2_alarm_pct"] == 64.65
            and B(1000, sm)["late2_alarm_pct"] == 0.1667
            and B(1000, pre)["pre_refreezes_per_episode"] == 1.0
            and B(1000, pre)["split_refreezes_per_episode"] == 0.0
            and B(1000, pre)["defer_checks_per_episode"] == 0.0
            and B(1000, pre)["detect2_200_pct"] == 100.0
            and B(1000, pre)["freeze_pct"] == 52.22
            and B(1000, pre)["freeze_alarm_pct"] == 10.6678
            and B(1000, mv)["freeze_alarm_pct"] == 28.9268
            and B(1000, pre)["mean_freeze_len"] == 1163.3,
            {
                p: (
                    B(1000, p)["alarm_pct"],
                    B(1000, p)["late2_alarm_pct"],
                    B(1000, p)["freeze_alarm_pct"],
                )
                for p in (sm, mv, pre)
            },
        ),
        (
            "gap 1,000 가격 — 가드는 MV600 보다 4.685 %p 싸고(10.3554 → 5.6707) "
            "알람이 2.71배 낮다(28.9268 → 10.6678 %) · 흡수 SMOOTH 보다 1.114 %p 비싼 "
            "대신 계단을 숨기지 않는다(late2 0.1667 → 4.2944 %) · 검출2 100 % 그대로",
            B(1000, mv)["alarm_pct"] - B(1000, pre)["alarm_pct"] >= 4.6
            and B(1000, pre)["alarm_pct"] - B(1000, sm)["alarm_pct"] <= 1.2
            and B(1000, mv)["freeze_alarm_pct"] / B(1000, pre)["freeze_alarm_pct"]
            >= 2.7
            and B(1000, pre)["late2_alarm_pct"] >= 4.0
            and B(1000, sm)["late2_alarm_pct"] <= 0.25
            and B(1000, pre)["detect2_200_pct"] == 100.0,
            {
                "mv-pre": round(
                    B(1000, mv)["alarm_pct"] - B(1000, pre)["alarm_pct"], 4
                ),
                "pre-sm": round(
                    B(1000, pre)["alarm_pct"] - B(1000, sm)["alarm_pct"], 4
                ),
            },
        ),
        (
            "gap 900틱 — PRE 7.1138 %(late2 10.4833 · 창 앞 재동결 1.02 · 동결 중 알람 "
            "13.3471 %) vs MV600 10.9859(66.45 · 유예 13.13 · 31.8429) vs SMOOTH "
            "6.012(흡수 6.4889)",
            B(900, pre)["alarm_pct"] == 7.1138
            and B(900, pre)["late2_alarm_pct"] == 10.4833
            and B(900, pre)["pre_refreezes_per_episode"] == 1.02
            and B(900, pre)["freeze_alarm_pct"] == 13.3471
            and B(900, mv)["alarm_pct"] == 10.9859
            and B(900, mv)["late2_alarm_pct"] == 66.45
            and B(900, mv)["defer_checks_per_episode"] == 13.13
            and B(900, mv)["freeze_alarm_pct"] == 31.8429
            and B(900, sm)["alarm_pct"] == 6.012
            and B(900, sm)["late2_alarm_pct"] == 6.4889,
            {
                p: (
                    B(900, p)["alarm_pct"],
                    B(900, p)["late2_alarm_pct"],
                    B(900, p)["freeze_alarm_pct"],
                )
                for p in (sm, mv, pre)
            },
        ),
        (
            "gap 600/700/800틱 — PRE 6.2246 / 9.5210 / 8.0572 % · "
            "MV600 8.0786 / 10.1569 "
            "/ 8.0239 · SMOOTH 5.1779 / 8.4109 / 6.8721 · "
            "창 앞 재동결 0.97 / 1.0 / 1.0 "
            "· 세 gap 모두 PRE 가 MV600 보다 싸거나 같다(800 은 +0.03 %p 차)",
            B(600, pre)["alarm_pct"] == 6.2246
            and B(700, pre)["alarm_pct"] == 9.521
            and B(800, pre)["alarm_pct"] == 8.0572
            and B(600, mv)["alarm_pct"] == 8.0786
            and B(700, mv)["alarm_pct"] == 10.1569
            and B(800, mv)["alarm_pct"] == 8.0239
            and B(600, sm)["alarm_pct"] == 5.1779
            and B(700, sm)["alarm_pct"] == 8.4109
            and B(800, sm)["alarm_pct"] == 6.8721
            and B(600, pre)["pre_refreezes_per_episode"] == 0.97
            and B(700, pre)["pre_refreezes_per_episode"] == 1.0
            and B(800, pre)["pre_refreezes_per_episode"] == 1.0
            and all(
                B(g, pre)["alarm_pct"] - B(g, mv)["alarm_pct"] <= 0.05
                for g in (600, 700, 800)
            ),
            {
                g: (B(g, pre)["alarm_pct"], B(g, mv)["alarm_pct"])
                for g in (600, 700, 800)
            },
        ),
        (
            "gap 1,100틱(겹침 100 %) — PRE = SMOOTH 그대로(4.2159 · late2 4.2556 · "
            "분할 1.0 · "
            "창 앞 재동결 0.0) — 분할 가드가 먼저 잡으니 넓힌 창은 안 켜진다",
            B(1100, pre)["alarm_pct"] == B(1100, sm)["alarm_pct"] == 4.2159
            and B(1100, pre)["late2_alarm_pct"] == 4.2556
            and B(1100, pre)["split_refreezes_per_episode"] == 1.0
            and B(1100, pre)["pre_refreezes_per_episode"] == 0.0
            and B(1100, pre)["overlap_pct"] == 100.0,
            {
                p: (
                    B(1100, p)["alarm_pct"],
                    B(1100, p)["split_refreezes_per_episode"],
                    B(1100, p)["pre_refreezes_per_episode"],
                )
                for p in (sm, pre)
            },
        ),
        (
            "gap 1,200틱(겹침 100 %) — PRE = SMOOTH 그대로(2.8873 · "
            "late2 4.5 · 분할 0.83 "
            "· 창 앞 재동결 0.0)",
            B(1200, pre)["alarm_pct"] == B(1200, sm)["alarm_pct"] == 2.8873
            and B(1200, pre)["late2_alarm_pct"] == 4.5
            and B(1200, pre)["split_refreezes_per_episode"] == 0.83
            and B(1200, pre)["pre_refreezes_per_episode"] == 0.0,
            {
                p: (
                    B(1200, p)["alarm_pct"],
                    B(1200, p)["split_refreezes_per_episode"],
                    B(1200, p)["pre_refreezes_per_episode"],
                )
                for p in (sm, pre)
            },
        ),
        (
            "gap 1,300/1,400/1,500틱(창 뒤 100 %) — PRE = SMOOTH 정확히 같다(2.6261 / "
            "2.6870 / 2.6612 · 재동결 0 · 창 앞 재동결 0) · late2 5.0444 / 4.8889 / "
            "4.7167 · 검출2 100 / 98.33 / 100",
            all(
                B(g, pre)["alarm_pct"] == B(g, sm)["alarm_pct"]
                and B(g, pre)["pre_refreezes_per_episode"] == 0.0
                and B(g, pre)["split_refreezes_per_episode"] == 0.0
                and B(g, pre)["after_refreeze_pct"] == 100.0
                for g in (1300, 1400, 1500)
            )
            and B(1300, pre)["alarm_pct"] == 2.6261
            and B(1400, pre)["alarm_pct"] == 2.687
            and B(1500, pre)["alarm_pct"] == 2.6612
            and B(1300, pre)["late2_alarm_pct"] == 5.0444
            and B(1400, pre)["late2_alarm_pct"] == 4.8889
            and B(1500, pre)["late2_alarm_pct"] == 4.7167
            and B(1400, pre)["detect2_200_pct"] == 98.33,
            {g: B(g, pre)["alarm_pct"] for g in (1300, 1400, 1500)},
        ),
        (
            "30편 기록 재현 — SMOOTH_MV600 gap 1,000: 10.3554 · "
            "late2 64.65 · 보인 시간 "
            "643.0 · 유예 16.18 · gap 1,100: 분할 1.0 · "
            "4.2556 · gap 900: 10.9859 · 66.45 "
            "· gap 1,100 SMOOTH = 4.2159 · 29편 TRACK_SPLIT gap 1,000 4.4757",
            B(1000, mv)["step2_visible_median"] == 643.0
            and B(1000, mv)["defer_checks_per_episode"] == 16.18
            and B(1100, mv)["split_refreezes_per_episode"] == 1.0
            and B(1100, mv)["late2_alarm_pct"] == 4.2556
            and B(900, mv)["alarm_pct"] == 10.9859
            and B(1000, t29)["alarm_pct"] == 4.4757
            and B(1000, t29)["late2_alarm_pct"] == 0.1667
            and B(1000, sm)["step2_visible_median"] == 234.0,
            {
                "mv1000": B(1000, mv)["alarm_pct"],
                "t29_1000": B(1000, t29)["alarm_pct"],
                "sm1100": B(1100, sm)["alarm_pct"],
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 세기 스윕 — gap 1,000틱 · 두 번째 계단 1.0/1.5/2.0/3.0σ
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    def S(amp: float, pol: str) -> dict[str, Any]:
        return _st(res, amp, pol)

    sm = "SMOOTH_MV600_F1200"
    pre = "PRE_F1200"
    pmv = "PRE_MV600_F1200"
    b0 = _bnd(res, 1000, sm)
    checks = [
        (
            "세기 2.0σ = 경계 gap 1,000틱 과 같은 스트림 · "
            "같은 값 — SMOOTH_MV600 10.3554"
            " · PRE 5.6707 · PRE_MV600 5.6707 %",
            S(2.0, sm)["alarm_pct"] == b0["alarm_pct"] == 10.3554
            and S(2.0, pre)["alarm_pct"] == 5.6707
            and S(2.0, pmv)["alarm_pct"] == 5.6707
            and S(2.0, pre)["late2_alarm_pct"] == 4.2944,
            {p: S(2.0, p)["alarm_pct"] for p in (sm, pre, pmv)},
        ),
        (
            "1.0σ(가드가 못 잡는 약한 계단) — PRE: 창 앞 재동결 0.13회뿐이라 거의 흡수"
            "(알람 2.4855 · late2 0.2611) · MV600 4.8841(21.1889 · 유예 21.45) · "
            "PRE_MV600 3.9373(14.4333 · 유예 14.03) — 약한 계단은 폴백 M 이 맡는다",
            S(1.0, pre)["alarm_pct"] == 2.4855
            and S(1.0, pre)["late2_alarm_pct"] == 0.2611
            and S(1.0, pre)["pre_refreezes_per_episode"] == 0.13
            and S(1.0, sm)["alarm_pct"] == 4.8841
            and S(1.0, sm)["late2_alarm_pct"] == 21.1889
            and S(1.0, sm)["defer_checks_per_episode"] == 21.45
            and S(1.0, pmv)["alarm_pct"] == 3.9373
            and S(1.0, pmv)["late2_alarm_pct"] == 14.4333
            and S(1.0, pmv)["defer_checks_per_episode"] == 14.03,
            {
                p: (S(1.0, p)["alarm_pct"], S(1.0, p)["late2_alarm_pct"])
                for p in (sm, pre, pmv)
            },
        ),
        (
            "1.5σ — PRE 3.8054(late2 1.5556 · 재동결 0.98) · PRE_MV600 3.8775(2.3222 · "
            "유예 0.28) · "
            "MV600 7.6645(44.95) — 가드 경계 세기에서 PRE 가 MV600 의 절반",
            S(1.5, pre)["alarm_pct"] == 3.8054
            and S(1.5, pre)["late2_alarm_pct"] == 1.5556
            and S(1.5, pre)["pre_refreezes_per_episode"] == 0.98
            and S(1.5, pmv)["alarm_pct"] == 3.8775
            and S(1.5, pmv)["late2_alarm_pct"] == 2.3222
            and S(1.5, pmv)["defer_checks_per_episode"] == 0.28
            and S(1.5, sm)["alarm_pct"] == 7.6645
            and S(1.5, sm)["late2_alarm_pct"] == 44.95,
            {
                p: (S(1.5, p)["alarm_pct"], S(1.5, p)["late2_alarm_pct"])
                for p in (sm, pre, pmv)
            },
        ),
        (
            "3.0σ — PRE 11.2888(late2 20.7944 · "
            "재동결 1.0) vs MV600 14.1717(91.4111) — "
            "세 계단은 계단 전 기준선 위 +3σ 이라 20.8 %/틱, 그래도 MV600 의 1/4 이다",
            S(3.0, pre)["alarm_pct"] == 11.2888
            and S(3.0, pre)["late2_alarm_pct"] == 20.7944
            and S(3.0, pre)["pre_refreezes_per_episode"] == 1.0
            and S(3.0, sm)["alarm_pct"] == 14.1717
            and S(3.0, sm)["late2_alarm_pct"] == 91.4111,
            {
                p: (S(3.0, p)["alarm_pct"], S(3.0, p)["late2_alarm_pct"])
                for p in (sm, pre)
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. M 스윕 — PRE + 최소 가시 폴백 (gap 1,000틱)
# ═══════════════════════════════════════════════════════════════════════════
def sweep_gate(res: dict[str, Any]) -> dict[str, Any]:
    ms = (0, 150, 300, 450, 600, 750)
    rows = [_sw(res, m) for m in ms]
    checks = [
        (
            "gap 1,000틱 M 0~750 — 여섯 M 모두 알람 5.6707 · "
            "late2 4.2944 · 창 앞 재동결 "
            "1.0 · "
            "유예 0.0 — 가드가 60스트림을 다 잡아 최소 가시 폴백이 한 번도 안 켜진다",
            all(
                r["alarm_pct"] == 5.6707
                and r["late2_alarm_pct"] == 4.2944
                and r["pre_refreezes_per_episode"] == 1.0
                and r["defer_checks_per_episode"] == 0.0
                for r in rows
            ),
            {m: _sw(res, m)["alarm_pct"] for m in ms},
        ),
        (
            "PRE_MV600 은 PRE 와 같은 수치 — gap 1,000 경계(PRE 5.6707)와 같고 "
            "약한 계단(세기 1.0σ)에서만 켜진다(세기 스윕: 1.0σ 유예 14.03 · 1.5σ 0.28)",
            _sw(res, 600)["policy"] == "PRE_MV600_F1200"
            and _sw(res, 600)["alarm_pct"] == _bnd(res, 1000, "PRE_F1200")["alarm_pct"]
            and _sw(res, 0)["policy"] == "PRE_F1200"
            and _sw(res, 0)["alarm_pct"] == _sw(res, 750)["alarm_pct"],
            {
                "m0": _sw(res, 0)["policy"],
                "m600": _sw(res, 600)["policy"],
                "m600_alarm": _sw(res, 600)["alarm_pct"],
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 폐루프 — 6정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen: str, pol: str) -> dict[str, Any]:
        return _loop(res, scen, pol)

    ca, tr, sm = "CAUSE_K_F1200", "TRACK_SPLIT_F1200", "SMOOTH_SPLIT_F1200"
    mv, pre, pmv = "SMOOTH_MV600_F1200", "PRE_F1200", "PRE_MV600_F1200"
    pols = (ca, tr, sm, mv, pre, pmv)
    checks = [
        (
            "정상(null) — 6정책 모두 0.1355 % · "
            "동결 0.23 % · 창 앞 재동결 0 · 유예 0 — "
            "가드가 한 번도 켜지지 않는다",
            all(L("null", p)["alarm_pct"] == 0.1355 for p in pols)
            and all(L("null", p)["pre_refreezes_per_episode"] == 0.0 for p in pols)
            and all(L("null", p)["defer_checks_per_episode"] == 0.0 for p in (pre, pmv))
            and L("null", ca)["freeze_pct"] == 0.23,
            {p: L("null", p)["alarm_pct"] for p in pols},
        ),
        (
            "드리프트 δ=0.002 — TRACK_SPLIT 0.2391 · 나머지 0.2395 · δ=0.004 0.9442 · "
            "분산 드리프트 0.2801 — 다섯 드리프트 조합에서 PRE 창 앞 재동결 0 · "
            "SMOOTH 와 "
            "같다",
            L("drift_002", tr)["alarm_pct"] == 0.2391
            and all(
                L("drift_002", p)["alarm_pct"] == 0.2395 for p in (sm, mv, pre, pmv)
            )
            and all(L("drift_004", p)["alarm_pct"] == 0.9442 for p in pols)
            and all(L("var_drift", p)["alarm_pct"] == 0.2801 for p in pols)
            and all(
                L(s, p)["pre_refreezes_per_episode"] == 0.0
                for s in ("drift_002", "drift_004", "var_drift")
                for p in (pre, pmv)
            ),
            {p: L("drift_002", p)["alarm_pct"] for p in (tr, sm, pre)},
        ),
        (
            "순수 계단 +2σ — CAUSE 1.3333 · "
            "TRACK_SPLIT 1.3373 · SMOOTH = PRE = PRE_MV600 "
            "1.3264 %(late 4.5667 · 검출 100.0 · "
            "창 앞 재동결 0 · 유예 0) — 30편 값 그대로",
            L("step", ca)["alarm_pct"] == 1.3333
            and L("step", tr)["alarm_pct"] == 1.3373
            and all(L("step", p)["alarm_pct"] == 1.3264 for p in (sm, mv, pre, pmv))
            and all(
                L("step", p)["pre_refreezes_per_episode"] == 0.0 for p in (pre, pmv)
            )
            and all(L("step", p)["defer_checks_per_episode"] == 0.0 for p in (pre, pmv))
            and L("step", pre)["late_alarm_pct"] == 4.5667
            and L("step", pre)["detect_200_pct"] == 100.0,
            {p: L("step", p)["alarm_pct"] for p in pols},
        ),
        (
            "드리프트 위 계단 — CAUSE 13.7565 · "
            "TRACK_SPLIT 1.2457 · SMOOTH = MV600 = PRE = "
            "PRE_MV600 1.3822(동결 중 알람 4.3403 · "
            "검출 96.67 · 창 앞 재동결 0) — 넓힌 창은 "
            "드리프트 창에서 조용하다",
            L("drift_step", ca)["alarm_pct"] == 13.7565
            and L("drift_step", tr)["alarm_pct"] == 1.2457
            and all(
                L("drift_step", p)["alarm_pct"] == 1.3822 for p in (sm, mv, pre, pmv)
            )
            and all(
                L("drift_step", p)["freeze_alarm_pct"] == 4.3403 for p in (pre, pmv)
            )
            and L("drift_step", pre)["detect_200_pct"] == 96.67
            and L("drift_step", pre)["pre_refreezes_per_episode"] == 0.0,
            {p: L("drift_step", p)["alarm_pct"] for p in (ca, tr, sm, pre)},
        ),
        (
            "step_two(gap 1,600틱) — CAUSE = TRACK_SPLIT 2.5609 · "
            "SMOOTH = PRE 2.5699 · "
            "SMOOTH_MV600 = PRE_MV600 2.6065(유예 0.65) — 창 뒤 계단은 종전 그대로",
            L("step_two", ca)["alarm_pct"] == 2.5609
            and L("step_two", tr)["alarm_pct"] == 2.5609
            and L("step_two", sm)["alarm_pct"] == 2.5699
            and L("step_two", pre)["alarm_pct"] == 2.5699
            and L("step_two", mv)["alarm_pct"] == 2.6065
            and L("step_two", pmv)["alarm_pct"] == 2.6065
            and L("step_two", pmv)["defer_checks_per_episode"] == 0.65,
            {p: L("step_two", p)["alarm_pct"] for p in (ca, tr, sm, mv, pre, pmv)},
        ),
        (
            "step_clear — 가드의 비용: PRE 1.0993 %(창 앞 재동결 0.05회) vs SMOOTH "
            "1.0685(+0.031 %p) · MV600 1.0826(유예 0.32) · TRACK_SPLIT 1.0971 — 해제 "
            "계단을 계단으로 읽는 꼬리 3/60 스트림",
            L("step_clear", sm)["alarm_pct"] == 1.0685
            and L("step_clear", mv)["alarm_pct"] == 1.0826
            and L("step_clear", tr)["alarm_pct"] == 1.0971
            and L("step_clear", pre)["alarm_pct"] == 1.0993
            and L("step_clear", pmv)["alarm_pct"] == 1.0993
            and L("step_clear", pre)["pre_refreezes_per_episode"] == 0.05
            and L("step_clear", pre)["alarm_pct"]
            - L("step_clear", sm)["alarm_pct"]
            <= 0.04,
            {p: L("step_clear", p)["alarm_pct"] for p in (sm, mv, tr, pre)},
        ),
        (
            "가드는 경계 밖에서 잠잠 — PRE 와 SMOOTH 의 알람이 null · drift_002 · "
            "drift_004 · var_drift · step · "
            "drift_step · step_two 일곱 시나리오에서 같다"
            "(step_clear 만 0.031 %p 차)",
            all(
                L(s, pre)["alarm_pct"] == L(s, sm)["alarm_pct"]
                for s in (
                    "null",
                    "drift_002",
                    "drift_004",
                    "var_drift",
                    "step",
                    "drift_step",
                    "step_two",
                )
            )
            and all(
                L(s, pre)["pre_refreezes_per_episode"] == 0.0
                for s in (
                    "null",
                    "drift_002",
                    "drift_004",
                    "var_drift",
                    "step",
                    "drift_step",
                )
            ),
            {
                s: L(s, pre)["alarm_pct"] - L(s, sm)["alarm_pct"]
                for s in ("step_clear", "step_two")
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("calib", "교정 — 창 앞 계단 증거 T_pre · 단순 분할 검정 비교", calib_gate),
    ("boundary", "경계 — gap 600~1,500틱 × 6정책", boundary_gate),
    ("strength", "세기 스윕 — gap 1,000틱 · 1.0/1.5/2.0/3.0σ", strength_gate),
    ("sweep", "M 스윕 — PRE + 최소 가시 폴백", sweep_gate),
    ("loop", "폐루프 — 6정책 × 8시나리오", loop_gate),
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
        "--json", required=True, help="prewindow_change_guard.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("31편 게이트 — 창 앞 변화점 가드")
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
