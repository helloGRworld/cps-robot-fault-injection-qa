"""34편 게이트 — 동결 중 분산 재척도를 한 화면에.

· setup    — 환경 · 33편 상수 그대로 · 새 상수(재척도 모드 3 · 문턱 1.50 ·
             var_step_3 3.0σ · 교정 모드 6 · 9정책) · 정책 플래그 · 표본 수 · 결정론
· calib    — 200스트림 × 49체크 반복 점검: 분산 드리프트 누수 raw20 10.5 % ·
             s100 0.0 % · naive s100R 8.0 % · 고정 s100RK·RH·RT 0.0 % ·
             var_pred 진입률 · 재척도 배수
· boundary — gap 300~1,500 × 9정책: S100RK 는 12 gap 에서 S100 보다 낮고 gap 1,100 에서
             같다(최대 −0.2597 %p gap 400) · naive S100R 은 gap 500 에서 +0.1311 %p 손해
· strength — gap 700 세기: 1.0σ 3.0725 동일 · 1.5σ 2.0391 → 2.0330 ·
             2.0σ 2.9562 → 2.9435 · 3.0σ 7.4699 → 7.4210(late2 22.4611 그대로)
· loop     — 8시나리오 × 9정책: null·drift·step 그대로 · drift_step 1.3822 → 1.3391 ·
             step_clear 1.1036 → 1.0895 · step_two 2.5699 → 2.5489
· varf     — 동결 중 분산 드리프트 3시나리오: var_step 4.5554 → 1.4862 · var_step_g700
             4.2790 → 1.9225(late2 6.3111 → 2.3056) · var_step_3 11.0192 → 5.2366 ·
             거짓 조기 재동결 naive 0.02 → 고정 0.0

  python3 experiments/physical_ai/day34/gate34.py --json <run.json>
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
    from experiments.physical_ai.day34 import midfreeze_rescale as M34
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day34 import (  # type: ignore
        midfreeze_rescale as M34,
    )


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": lbl, "ok": bool(ok), "value": v} for lbl, ok, v in checks],
    }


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


def _cal(res: dict[str, Any], fam: str, mode: str) -> dict[str, Any]:
    return res["calibration"]["families"][fam]["modes"][mode]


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

    z = M34.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, M34.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(M34.D25.d2_with_true_cov(z).mean()), 6),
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
    fl = M34.FLAGS34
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
            "33편 상수 그대로 — W 200 · V 100 · L "
            "300 · 임계값 24.1625 · 블록 10틱×80 · "
            "진단 25 · CLEAR_THR 12.59 · h 1 · C_FRESH "
            "68 · TH_JUMP 1.5 · TH_SPLIT 31.0 · "
            "분할 20블록 · TH_TRACK 32.0 · TH_TRACK_W "
            "30.0 · M_VIS 600 · 수명 1,200틱 · "
            "창 앞 문턱 2.0 · EARLY_MARGIN 100 · EARLY_MIN 100 · EARLY_QCL 100.0 · "
            "TH_VAR 1.30 · TH_PRE33 2.0 · v̂ 하한 1.0",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["pre_span"] == 800
            and c["pre_blocks"] == 80
            and c["check_c"] == 25
            and abs(c["clear_thr"] - 12.59) < 0.01
            and c["h_allow"] == 1
            and c["c_fresh"] == 68
            and c["th_jump"] == 1.5
            and c["th_split"] == 31.0
            and c["split_blocks"] == 20
            and c["th_track"] == 32.0
            and c["th_track_w"] == 30.0
            and c["m_vis"] == 600
            and c["lifetime_f"] == 1200
            and c["th_pre"] == 2.0
            and c["th_pre33"] == 2.0
            and c["early_margin"] == 100
            and c["early_min"] == 100
            and c["early_qcl"] == 100.0
            and c["th_var"] == 1.3
            and c["v_floor"] == 1.0
            and c["quiet_min"] == 2
            and c["confirm_ev"] == 2,
            f"thr {c['thr_w200']} · check {c['check_c']} · th_var {c['th_var']} · "
            f"th_pre33 {c['th_pre33']} · v_floor {c['v_floor']}",
        ),
        (
            "새 상수 — 재척도 모드 3(full·sqrt·th15) "
            "· 문턱 1.50 · var_step_3 계단 3.0σ · "
            "동결 분산 3시나리오(var_step·var_step_g700·var_step_3) · 교정 4계열 × "
            "6모드(raw20·s100·s100R·s100RK·s100RH·s100RT) · 200스트림 × 49체크(25틱 · "
            "1,000~2,200) · 경계 13 gap × 9정책 · 세기 4 × 9 · 루프 8 × 9 · "
            "분산 드리프트 1.5배 · 램프 1,200틱 · 두 번째 계단 gap 700",
            c["fr_modes"] == ["full", "sqrt", "th15"]
            and c["fr_th15"] == 1.5
            and c["var_step3_amp"] == 3.0
            and c["var_freeze_end"] == 1.5
            and c["var_freeze_ramp"] == 1200
            and c["vf_step2_gap"] == 700
            and c["vf_scen"] == ["var_step", "var_step_g700", "var_step_3"]
            and c["cal_fams"] == ["null", "drift_002", "drift_004", "var_drift"]
            and c["cal_modes"]
            == ["raw20", "s100", "s100R", "s100RK", "s100RH", "s100RT"]
            and c["cal_n"] == 200
            and c["cal_t"] == 2600
            and c["cal_t0"] == 1000
            and c["cal_checks"] == 49
            and c["cal_check_step"] == 25
            and c["pre_gaps"]
            == [300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500]
            and c["pre_amp"] == [1.0, 1.5, 2.0, 3.0]
            and c["strength_gap"] == 700
            and len(c["boundary_pol"]) == 9
            and c["loop_pol"] == c["boundary_pol"]
            and c["strength_pol"] == c["boundary_pol"]
            and c["vf_pol"] == c["boundary_pol"],
            f"modes {c['fr_modes']} · th15 {c['fr_th15']} · "
            f"pol {len(c['boundary_pol'])} · cal_modes {len(c['cal_modes'])}",
        ),
        (
            "새 정책 5개 플래그 — S100R full·v̂ 재척도 S · S100RK full·고정 · "
            "S100RKH sqrt·고정 · S100RKT th15·고정 · EARLYR full·v̂ 없음 · "
            "기준 4정책(SMOOTH_MV600·PRE·EARLY·S100)은 fr=None · fref=False 위임",
            fl["S100R_F1200"]["fr"] == "full"
            and fl["S100R_F1200"]["fref"] is False
            and fl["S100R_F1200"]["scale"] == "v100c"
            and fl["S100RK_F1200"]["fr"] == "full"
            and fl["S100RK_F1200"]["fref"] is True
            and fl["S100RKH_F1200"]["fr"] == "sqrt"
            and fl["S100RKH_F1200"]["fref"] is True
            and fl["S100RKT_F1200"]["fr"] == "th15"
            and fl["S100RKT_F1200"]["fref"] is True
            and fl["EARLYR_F1200"]["fr"] == "full"
            and fl["EARLYR_F1200"]["fref"] is False
            and fl["EARLYR_F1200"]["scale"] is None
            and all(
                fl[p]["fr"] is None and fl[p]["fref"] is False
                for p in (
                    "SMOOTH_MV600_F1200",
                    "PRE_F1200",
                    "EARLY_F1200",
                    "S100_F1200",
                )
            ),
            {
                p: (fl[p]["fr"], fl[p]["fref"], fl[p]["scale"])
                for p in fl
                if p.startswith(("S100R", "EARLYR"))
            },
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
            "표본 — 교정 800스트림 × 49체크 = 39,200점검 · "
            "경계 32,292,000틱(9정책×13gap) · 세기 9,936,000틱(9정책×4세기) · "
            "폐루프 19,872,000틱(9정책×8시나리오) · "
            "동결 분산 7,452,000틱(9정책×3시나리오)",
            smp["calibration_streams"] == 800
            and smp["calibration_checks"] == 39200
            and smp["boundary_ticks"] == 32292000
            and smp["strength_ticks"] == 9936000
            and smp["loop_ticks"] == 19872000
            and smp["varfreeze_ticks"] == 7452000
            and s["sizes"]["n_cal"] == 200
            and s["sizes"]["n_cal_checks"] == 49
            and s["sizes"]["n_cal_fams"] == 4
            and s["sizes"]["n_cal_modes"] == 6
            and s["sizes"]["n_boundary_gaps"] == 13
            and s["sizes"]["n_boundary_policies"] == 9
            and s["sizes"]["n_strength_amps"] == 4
            and s["sizes"]["n_strength_policies"] == 9
            and s["sizes"]["n_loop_policies"] == 9
            and s["sizes"]["n_loop_scenarios"] == 8
            and s["sizes"]["n_vf_scenarios"] == 3
            and s["sizes"]["n_vf_policies"] == 9,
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
# B. 교정 — 49체크 반복 점검 · 재척도 모드별 누수 · var_pred 진입률
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    modes = res["calibration"]["modes"]
    c = res["calibration"]
    n_ok = all(
        _cal(res, "null", m)["per_check_pct"] == 0.0
        and _cal(res, "null", m)["any_pct"] == 0.0
        for m in modes
    )
    d2_ok = all(
        _cal(res, "drift_002", m)["per_check_pct"] == 0.0
        and _cal(res, "drift_002", m)["any_pct"] == 0.0
        and _cal(res, "drift_004", m)["per_check_pct"] == 0.0
        and _cal(res, "drift_004", m)["any_pct"] == 0.0
        for m in modes
    )
    checks = [
        (
            "정상 200스트림 × 49체크 — 전 6모드 체크당 "
            "· 누적 0.0 % · max q50 raw20 0.918 · "
            "s100 0.898 · q95 1.299 · 1.289 · max 1.917 · var_pred 진입(null) 체크당 "
            "0.03 %(raw20·s100) → 재척도 모드 0.01 % · 스트림 0.5 %",
            n_ok
            and _cal(res, "null", "raw20")["max_stat"]
            == {"q50": 0.918, "q95": 1.299, "max": 1.917}
            and _cal(res, "null", "s100")["max_stat"]
            == {"q50": 0.898, "q95": 1.289, "max": 1.917}
            and _cal(res, "null", "raw20")["trigger_check_pct"] == 0.03
            and _cal(res, "null", "s100")["trigger_check_pct"] == 0.03
            and _cal(res, "null", "s100R")["trigger_check_pct"] == 0.01
            and _cal(res, "null", "s100RK")["trigger_check_pct"] == 0.01
            and _cal(res, "null", "s100RH")["trigger_check_pct"] == 0.01
            and _cal(res, "null", "s100RT")["trigger_check_pct"] == 0.0
            and _cal(res, "null", "raw20")["trigger_stream_pct"] == 0.5,
            {
                "null_max_s100": _cal(res, "null", "s100")["max_stat"],
                "trigger": {
                    m: _cal(res, "null", m)["trigger_check_pct"] for m in modes
                },
            },
        ),
        (
            "선형 드리프트에 조용 — δ0.002·δ0.004 전 6모드 체크당 · 누적 0.0 % · "
            "max q50 raw20 0.920 · 0.913 · s100 0.904 · 0.900 · "
            "var_pred 진입 0.01 %(δ0.002 · 재척도 모드 포함) · 0.0 %(δ0.004)",
            d2_ok
            and _cal(res, "drift_002", "raw20")["max_stat"]
            == {"q50": 0.92, "q95": 1.269, "max": 1.913}
            and _cal(res, "drift_004", "raw20")["max_stat"]
            == {"q50": 0.913, "q95": 1.289, "max": 1.677}
            and _cal(res, "drift_002", "s100")["max_stat"]
            == {"q50": 0.904, "q95": 1.244, "max": 1.823}
            and _cal(res, "drift_004", "s100")["max_stat"]
            == {"q50": 0.9, "q95": 1.267, "max": 1.673}
            and _cal(res, "drift_002", "raw20")["trigger_check_pct"] == 0.01
            and _cal(res, "drift_002", "s100RK")["trigger_check_pct"] == 0.01
            and _cal(res, "drift_004", "raw20")["trigger_check_pct"] == 0.0
            and _cal(res, "drift_004", "s100RK")["trigger_check_pct"] == 0.0,
            {
                "d002_s100": _cal(res, "drift_002", "s100")["max_stat"],
                "d004_s100": _cal(res, "drift_004", "s100")["max_stat"],
            },
        ),
        (
            "33편 재현 — 분산 드리프트(1→1.5 배): raw20 체크당 0.21 % · 누적 10.5 % · "
            "max q50 1.475 · q95 2.251 · max 2.747 "
            "· s100 0.0 %(0.876 · 1.333 · 1.639) · "
            "var_pred 진입 체크당 97.19 %(스트림 100.0 %)",
            _cal(res, "var_drift", "raw20")["per_check_pct"] == 0.21
            and _cal(res, "var_drift", "raw20")["any_pct"] == 10.5
            and _cal(res, "var_drift", "raw20")["max_stat"]
            == {"q50": 1.475, "q95": 2.251, "max": 2.747}
            and _cal(res, "var_drift", "s100")["per_check_pct"] == 0.0
            and _cal(res, "var_drift", "s100")["any_pct"] == 0.0
            and _cal(res, "var_drift", "s100")["max_stat"]
            == {"q50": 0.876, "q95": 1.333, "max": 1.639}
            and _cal(res, "var_drift", "raw20")["trigger_check_pct"] == 97.19
            and _cal(res, "var_drift", "s100")["trigger_check_pct"] == 97.19
            and _cal(res, "var_drift", "s100")["trigger_stream_pct"] == 100.0,
            {
                "raw20_any": _cal(res, "var_drift", "raw20")["any_pct"],
                "s100_any": _cal(res, "var_drift", "s100")["any_pct"],
            },
        ),
        (
            "함정 — naive s100R(재척도 후 v̂ 도 재척도된 S 기준)은 33편 보호가 풀린다: "
            "누적 8.0 %(체크당 0.16 %) · max q50 1.406 · q95 2.172 · max 2.708 · "
            "var_pred 진입 4.08 % · 끝 재척도 배수 1.873",
            _cal(res, "var_drift", "s100R")["per_check_pct"] == 0.16
            and _cal(res, "var_drift", "s100R")["any_pct"] == 8.0
            and _cal(res, "var_drift", "s100R")["max_stat"]
            == {"q50": 1.406, "q95": 2.172, "max": 2.708}
            and _cal(res, "var_drift", "s100R")["trigger_check_pct"] == 4.08
            and _cal(res, "var_drift", "s100R")["mean_scale_end"] == 1.873,
            {
                "any": _cal(res, "var_drift", "s100R")["any_pct"],
                "max": _cal(res, "var_drift", "s100R")["max_stat"],
            },
        ),
        (
            "기준선 고정 — s100RK 는 0.0 %(max 가 "
            "s100 과 같다 0.876 · 1.333 · 1.639) · "
            "반재척도 s100RH 0.0 % · 문턱 1.50 s100RT 0.0 % · "
            "진입률 RH 7.52 % · RT 2.18 % · 끝 재척도 배수 1.75 · 1.602",
            _cal(res, "var_drift", "s100RK")["per_check_pct"] == 0.0
            and _cal(res, "var_drift", "s100RK")["any_pct"] == 0.0
            and _cal(res, "var_drift", "s100RK")["max_stat"]
            == _cal(res, "var_drift", "s100")["max_stat"]
            and _cal(res, "var_drift", "s100RH")["any_pct"] == 0.0
            and _cal(res, "var_drift", "s100RT")["any_pct"] == 0.0
            and _cal(res, "var_drift", "s100RH")["trigger_check_pct"] == 7.52
            and _cal(res, "var_drift", "s100RT")["trigger_check_pct"] == 2.18
            and _cal(res, "var_drift", "s100RH")["mean_scale_end"] == 1.75
            and _cal(res, "var_drift", "s100RT")["mean_scale_end"] == 1.602
            and _cal(res, "var_drift", "s100RK")["mean_scale_end"] == 1.873,
            {
                "any": {
                    m: _cal(res, "var_drift", m)["any_pct"]
                    for m in ("s100R", "s100RK", "s100RH", "s100RT")
                },
                "scale_end": {
                    m: _cal(res, "var_drift", m)["mean_scale_end"]
                    for m in ("s100R", "s100RK", "s100RH", "s100RT")
                },
            },
        ),
        (
            "재척도가 정상·드리프트를 건드리지 않는다 — 끝 재척도 배수: 정상·δ0.002 "
            "s100R·s100RK 1.002 · s100RH 1.001 · s100RT 1.0 · δ0.004 전 모드 1.0 · "
            "교정 스트림 800 · 점검 39,200",
            _cal(res, "null", "s100RK")["mean_scale_end"] == 1.002
            and _cal(res, "drift_002", "s100RK")["mean_scale_end"] == 1.002
            and _cal(res, "null", "s100RH")["mean_scale_end"] == 1.001
            and _cal(res, "null", "s100RT")["mean_scale_end"] == 1.0
            and _cal(res, "drift_004", "s100RK")["mean_scale_end"] == 1.0
            and c["n"] == 200
            and c["checks"] == 49
            and c["th_var"] == 1.3
            and c["th15"] == 1.5,
            {m: _cal(res, "null", m)["mean_scale_end"] for m in modes},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 경계 — gap 300~1,500틱 × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps = res["boundary"]["gaps"]
    pols = res["boundary"]["policies"]
    rk = "S100RK_F1200"
    s100 = "S100_F1200"
    diffs = {
        p: round(
            max(
                _bnd(res, g, p)["alarm_pct"] - _bnd(res, g, s100)["alarm_pct"]
                for g in gaps
            ),
            4,
        )
        for p in pols
    }
    checks = [
        (
            "gap 700 — 33편 재현: MV600 10.1569 · PRE 9.5210 · EARLY 2.9562 · "
            "S100 2.9562(late2 4.6833 · 조기 1.0 · 한 번에 보인 63틱 · 동결 42.09 % · "
            "동결 중 알람 6.7622 %) · S100RK 2.9435(late2 4.6833 · 조기 1.0 · "
            "동결 중 알람 6.7321 · 동결 재척도 0.1) · S100R 2.9435 · S100RKH 2.9489 · "
            "S100RKT 2.9562(재척도 0) · EARLYR 2.9435",
            _bnd(res, 700, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.1569
            and _bnd(res, 700, "PRE_F1200")["alarm_pct"] == 9.521
            and _bnd(res, 700, "EARLY_F1200")["alarm_pct"] == 2.9562
            and _bnd(res, 700, s100)["alarm_pct"] == 2.9562
            and _bnd(res, 700, s100)["late2_alarm_pct"] == 4.6833
            and _bnd(res, 700, s100)["early_refreezes_per_episode"] == 1.0
            and _bnd(res, 700, s100)["step2_visible_median"] == 63.0
            and _bnd(res, 700, s100)["freeze_pct"] == 42.09
            and _bnd(res, 700, s100)["freeze_alarm_pct"] == 6.7622
            and _bnd(res, 700, rk)["alarm_pct"] == 2.9435
            and _bnd(res, 700, rk)["late2_alarm_pct"] == 4.6833
            and _bnd(res, 700, rk)["early_refreezes_per_episode"] == 1.0
            and _bnd(res, 700, rk)["freeze_alarm_pct"] == 6.7321
            and _bnd(res, 700, rk)["freeze_rescales_per_episode"] == 0.1
            and _bnd(res, 700, "S100R_F1200")["alarm_pct"] == 2.9435
            and _bnd(res, 700, "S100RKH_F1200")["alarm_pct"] == 2.9489
            and _bnd(res, 700, "S100RKT_F1200")["alarm_pct"] == 2.9562
            and _bnd(res, 700, "S100RKT_F1200")["freeze_rescales_per_episode"] == 0.0
            and _bnd(res, 700, "EARLYR_F1200")["alarm_pct"] == 2.9435,
            {p: _bnd(res, 700, p)["alarm_pct"] for p in pols},
        ),
        (
            "gap 300 — EARLY 3.7587 · S100 3.7598 · S100RK 3.5333(−0.2265) · "
            "S100RKH 3.6380 · S100RKT 3.7598 · EARLYR "
            "3.5322 · MV600 4.9460 · PRE 3.8649",
            _bnd(res, 300, "EARLY_F1200")["alarm_pct"] == 3.7587
            and _bnd(res, 300, s100)["alarm_pct"] == 3.7598
            and _bnd(res, 300, rk)["alarm_pct"] == 3.5333
            and _bnd(res, 300, "S100RKH_F1200")["alarm_pct"] == 3.638
            and _bnd(res, 300, "S100RKT_F1200")["alarm_pct"] == 3.7598
            and _bnd(res, 300, "EARLYR_F1200")["alarm_pct"] == 3.5322
            and _bnd(res, 300, "SMOOTH_MV600_F1200")["alarm_pct"] == 4.946
            and _bnd(res, 300, "PRE_F1200")["alarm_pct"] == 3.8649,
            {p: _bnd(res, 300, p)["alarm_pct"] for p in pols},
        ),
        (
            "gap 400 — EARLY·S100 4.3746 · S100RK 4.1149(−0.2597 · 최대 이득) · "
            "S100RKH 4.2489 · S100RKT 4.3746 · EARLYR "
            "4.1149 · MV600 7.8159 · PRE 5.9812",
            _bnd(res, 400, "EARLY_F1200")["alarm_pct"] == 4.3746
            and _bnd(res, 400, s100)["alarm_pct"] == 4.3746
            and _bnd(res, 400, rk)["alarm_pct"] == 4.1149
            and _bnd(res, 400, "S100RKH_F1200")["alarm_pct"] == 4.2489
            and _bnd(res, 400, "S100RKT_F1200")["alarm_pct"] == 4.3746
            and _bnd(res, 400, "EARLYR_F1200")["alarm_pct"] == 4.1149
            and _bnd(res, 400, "SMOOTH_MV600_F1200")["alarm_pct"] == 7.8159
            and _bnd(res, 400, "PRE_F1200")["alarm_pct"] == 5.9812,
            {p: _bnd(res, 400, p)["alarm_pct"] for p in pols},
        ),
        (
            "gap 500 — naive S100R 만 손해: S100 5.9736 → S100R 6.1047(+0.1311) · "
            "S100RK 5.8957(−0.0779) · EARLY 5.9054 · EARLYR 5.8304 · S100RKH 5.9304 · "
            "S100RKT 5.9736 · PRE 8.6862 · MV600 10.4920",
            _bnd(res, 500, s100)["alarm_pct"] == 5.9736
            and _bnd(res, 500, "S100R_F1200")["alarm_pct"] == 6.1047
            and round(
                _bnd(res, 500, "S100R_F1200")["alarm_pct"]
                - _bnd(res, 500, s100)["alarm_pct"],
                4,
            )
            == 0.1311
            and _bnd(res, 500, rk)["alarm_pct"] == 5.8957
            and _bnd(res, 500, "EARLY_F1200")["alarm_pct"] == 5.9054
            and _bnd(res, 500, "EARLYR_F1200")["alarm_pct"] == 5.8304
            and _bnd(res, 500, "S100RKH_F1200")["alarm_pct"] == 5.9304
            and _bnd(res, 500, "S100RKT_F1200")["alarm_pct"] == 5.9736
            and _bnd(res, 500, "PRE_F1200")["alarm_pct"] == 8.6862
            and _bnd(res, 500, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.492,
            {p: _bnd(res, 500, p)["alarm_pct"] for p in pols},
        ),
        (
            "gap 600·800 — 600: EARLY·S100 3.6315 · S100RK 3.5551 · S100RKH 3.5938 · "
            "EARLYR 3.5551 · 800: EARLY 2.7279 · S100 2.7290 · S100RK 2.7192 · "
            "S100RKH 2.7217 · S100RKT 2.7290 · EARLYR 2.7181",
            _bnd(res, 600, "EARLY_F1200")["alarm_pct"] == 3.6315
            and _bnd(res, 600, s100)["alarm_pct"] == 3.6315
            and _bnd(res, 600, rk)["alarm_pct"] == 3.5551
            and _bnd(res, 600, "S100RKH_F1200")["alarm_pct"] == 3.5938
            and _bnd(res, 600, "EARLYR_F1200")["alarm_pct"] == 3.5551
            and _bnd(res, 800, "EARLY_F1200")["alarm_pct"] == 2.7279
            and _bnd(res, 800, s100)["alarm_pct"] == 2.729
            and _bnd(res, 800, rk)["alarm_pct"] == 2.7192
            and _bnd(res, 800, "S100RKH_F1200")["alarm_pct"] == 2.7217
            and _bnd(res, 800, "S100RKT_F1200")["alarm_pct"] == 2.729
            and _bnd(res, 800, "EARLYR_F1200")["alarm_pct"] == 2.7181,
            {
                g: {p: _bnd(res, g, p)["alarm_pct"] for p in (s100, rk, "EARLYR_F1200")}
                for g in (600, 800)
            },
        ),
        (
            "gap 900·1,000 — 900: EARLY 2.8134 · S100 2.8163 · S100RK 2.7674 · "
            "S100RKH 2.7895 · EARLYR 2.7645 · 1,000: EARLY 2.8942 · S100 2.9062 · "
            "S100RK 2.8837 · S100RKH 2.8931 · EARLYR 2.8717",
            _bnd(res, 900, "EARLY_F1200")["alarm_pct"] == 2.8134
            and _bnd(res, 900, s100)["alarm_pct"] == 2.8163
            and _bnd(res, 900, rk)["alarm_pct"] == 2.7674
            and _bnd(res, 900, "S100RKH_F1200")["alarm_pct"] == 2.7895
            and _bnd(res, 900, "EARLYR_F1200")["alarm_pct"] == 2.7645
            and _bnd(res, 1000, "EARLY_F1200")["alarm_pct"] == 2.8942
            and _bnd(res, 1000, s100)["alarm_pct"] == 2.9062
            and _bnd(res, 1000, rk)["alarm_pct"] == 2.8837
            and _bnd(res, 1000, "S100RKH_F1200")["alarm_pct"] == 2.8931
            and _bnd(res, 1000, "EARLYR_F1200")["alarm_pct"] == 2.8717,
            {
                g: {p: _bnd(res, g, p)["alarm_pct"] for p in (s100, rk, "EARLYR_F1200")}
                for g in (900, 1000)
            },
        ),
        (
            "gap 1,100 — EARLY·EARLYR 2.8888 · S100·S100RK·S100RTH 2.9058 (재척도가 "
            "아무것도 바꾸지 않는다: S100RK = S100)",
            _bnd(res, 1100, "EARLY_F1200")["alarm_pct"] == 2.8888
            and _bnd(res, 1100, s100)["alarm_pct"] == 2.9058
            and _bnd(res, 1100, rk)["alarm_pct"] == 2.9058
            and _bnd(res, 1100, "S100RKH_F1200")["alarm_pct"] == 2.9058
            and _bnd(res, 1100, "S100RKT_F1200")["alarm_pct"] == 2.9058
            and _bnd(res, 1100, "EARLYR_F1200")["alarm_pct"] == 2.8888,
            {p: _bnd(res, 1100, p)["alarm_pct"] for p in pols},
        ),
        (
            "gap 1,200~1,500 — 1,200: S100 2.8859 → S100RK 2.8511 · 1,300/1,400/1,500: "
            "2.6261 · 2.6870 · 2.6612 → S100RK 2.5768 · 2.6286 · 2.6072 · S100RKH "
            "2.8674 · 2.5924 · 2.6496 · 2.6293 · 조기 재동결 0(전 정책)",
            _bnd(res, 1200, s100)["alarm_pct"] == 2.8859
            and _bnd(res, 1200, rk)["alarm_pct"] == 2.8511
            and _bnd(res, 1200, "S100RKH_F1200")["alarm_pct"] == 2.8674
            and all(
                _bnd(res, g, s100)["alarm_pct"] == a
                and _bnd(res, g, rk)["alarm_pct"] == b
                and _bnd(res, g, "S100RKH_F1200")["alarm_pct"] == c
                for g, a, b, c in (
                    (1300, 2.6261, 2.5768, 2.5924),
                    (1400, 2.687, 2.6286, 2.6496),
                    (1500, 2.6612, 2.6072, 2.6293),
                )
            )
            and all(
                _bnd(res, g, p)["early_refreezes_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
                for p in pols
            ),
            {g: _bnd(res, g, rk)["alarm_pct"] for g in (1200, 1300, 1400, 1500)},
        ),
        (
            "경계 비용 — S100RK − S100: 12 gap 에서 "
            "낮고 gap 1,100 에서 0.0 · 최대 이득 "
            "−0.2597 %p(gap 400) · 손해 없음(최대 차 0.0) · naive S100R 최대 차 "
            "+0.1311 %p(gap 500) · late2 최대 차 0.0 "
            "%p · 조기 재동결 13 gap 모두 S100 과 "
            "같다 · detect2 200틱 100.0 %(gap ≤1,300 "
            "· gap 1,400 은 98.33 % 로 S100 과 같다)",
            diffs[rk] == 0.0
            and round(
                min(
                    _bnd(res, g, rk)["alarm_pct"] - _bnd(res, g, s100)["alarm_pct"]
                    for g in gaps
                ),
                4,
            )
            == -0.2597
            and diffs["S100R_F1200"] == 0.1311
            and all(
                _bnd(res, g, rk)["late2_alarm_pct"]
                <= _bnd(res, g, s100)["late2_alarm_pct"]
                for g in gaps
            )
            and all(
                _bnd(res, g, rk)["early_refreezes_per_episode"]
                == _bnd(res, g, s100)["early_refreezes_per_episode"]
                for g in gaps
            )
            and all(
                _bnd(res, g, rk)["detect2_200_pct"]
                == _bnd(res, g, s100)["detect2_200_pct"]
                for g in gaps
            )
            and all(
                _bnd(res, g, rk)["detect2_200_pct"] == 100.0
                for g in gaps
                if g <= 1300
            )
            and _bnd(res, 1400, rk)["detect2_200_pct"] == 98.33,
            {k: v for k, v in diffs.items() if k in (rk, "S100R_F1200")},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 세기 스윕 — gap 700틱 · 두 번째 계단 1.0/1.5/2.0/3.0σ × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    rk = "S100RK_F1200"
    e = "EARLY_F1200"
    s100 = "S100_F1200"
    checks = [
        (
            "1.0σ — MV600 3.7301 · PRE 3.6464 · "
            "EARLY 3.0087(late2 10.5444 · 조기 0.4) · "
            "S100 3.0725(late2 11.0 · 조기 0.38) · S100RK·RKH·RKT 3.0725(동일 · "
            "동결 재척도 0) · EARLYR 3.0087",
            _st(res, 1.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 3.7301
            and _st(res, 1.0, "PRE_F1200")["alarm_pct"] == 3.6464
            and _st(res, 1.0, e)["alarm_pct"] == 3.0087
            and _st(res, 1.0, e)["late2_alarm_pct"] == 10.5444
            and _st(res, 1.0, e)["early_refreezes_per_episode"] == 0.4
            and _st(res, 1.0, s100)["alarm_pct"] == 3.0725
            and _st(res, 1.0, s100)["late2_alarm_pct"] == 11.0
            and _st(res, 1.0, s100)["early_refreezes_per_episode"] == 0.38
            and all(
                _st(res, 1.0, p)["alarm_pct"] == 3.0725
                and _st(res, 1.0, p)["late2_alarm_pct"] == 11.0
                and _st(res, 1.0, p)["early_refreezes_per_episode"] == 0.38
                and _st(res, 1.0, p)["freeze_rescales_per_episode"] == 0.0
                for p in (rk, "S100RKH_F1200", "S100RKT_F1200", "S100R_F1200")
            )
            and _st(res, 1.0, "EARLYR_F1200")["alarm_pct"] == 3.0087,
            {p: _st(res, 1.0, p)["alarm_pct"] for p in res["strength"]["policies"]},
        ),
        (
            "1.5σ — EARLY 2.0225(late2 1.5389 · 한 "
            "번에 보인 74틱) · S100 2.0391(75틱) · "
            "S100RK 2.0330(75틱 · 재척도 0.03 · 스트림 3.3 %) · S100RKH 2.0366 · "
            "S100RKT 2.0391 · EARLYR 2.0163 · PRE 6.4018 · MV600 6.3565",
            _st(res, 1.5, e)["alarm_pct"] == 2.0225
            and _st(res, 1.5, e)["late2_alarm_pct"] == 1.5389
            and _st(res, 1.5, e)["step2_visible_median"] == 74.0
            and _st(res, 1.5, s100)["alarm_pct"] == 2.0391
            and _st(res, 1.5, s100)["step2_visible_median"] == 75.0
            and _st(res, 1.5, rk)["alarm_pct"] == 2.033
            and _st(res, 1.5, rk)["freeze_rescales_per_episode"] == 0.03
            and _st(res, 1.5, rk)["freeze_rescaled_stream_pct"] == 3.3
            and _st(res, 1.5, rk)["late2_alarm_pct"] == 1.5389
            and _st(res, 1.5, rk)["step2_visible_median"] == 75.0
            and _st(res, 1.5, "S100RKH_F1200")["alarm_pct"] == 2.0366
            and _st(res, 1.5, "S100RKT_F1200")["alarm_pct"] == 2.0391
            and _st(res, 1.5, "EARLYR_F1200")["alarm_pct"] == 2.0163
            and _st(res, 1.5, "PRE_F1200")["alarm_pct"] == 6.4018
            and _st(res, 1.5, "SMOOTH_MV600_F1200")["alarm_pct"] == 6.3565,
            {p: _st(res, 1.5, p)["alarm_pct"] for p in res["strength"]["policies"]},
        ),
        (
            "2.0σ — EARLY·S100·S100RKT 2.9562 · S100RK "
            "2.9435(재척도 0.1 · 스트림 10.0 %) · "
            "S100RKH 2.9489 · EARLYR 2.9435 · EARLY 계열 late2 4.6833 모두 · "
            "PRE 9.5210(late2 51.3389) · MV600 10.1569",
            _st(res, 2.0, e)["alarm_pct"] == 2.9562
            and _st(res, 2.0, s100)["alarm_pct"] == 2.9562
            and _st(res, 2.0, rk)["alarm_pct"] == 2.9435
            and _st(res, 2.0, rk)["freeze_rescales_per_episode"] == 0.1
            and _st(res, 2.0, rk)["freeze_rescaled_stream_pct"] == 10.0
            and _st(res, 2.0, "S100RKH_F1200")["alarm_pct"] == 2.9489
            and _st(res, 2.0, "S100RKT_F1200")["alarm_pct"] == 2.9562
            and _st(res, 2.0, "EARLYR_F1200")["alarm_pct"] == 2.9435
            and all(
                _st(res, 2.0, p)["late2_alarm_pct"] == 4.6833
                for p in res["strength"]["policies"]
                if p not in ("SMOOTH_MV600_F1200", "PRE_F1200")
            )
            and _st(res, 2.0, "PRE_F1200")["alarm_pct"] == 9.521
            and _st(res, 2.0, "PRE_F1200")["late2_alarm_pct"] == 51.3389
            and _st(res, 2.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.1569,
            {p: _st(res, 2.0, p)["alarm_pct"] for p in res["strength"]["policies"]},
        ),
        (
            "3.0σ — EARLY·S100 7.4699 · S100RK "
            "7.4210(동결 중 알람 17.4773 · 재척도 0.1 · "
            "스트림 8.3 % · 끝 배수 1.011) · S100RKH 7.4435 · S100RKT 7.4699 · "
            "EARLYR 7.4210 · late2 22.4611 · 조기 1.0 · 한 번에 보인 43틱 그대로 · "
            "PRE 17.0312 · MV600 11.5428 · 세기 비용 S100RK − EARLY: 1.0σ +0.0638 · "
            "1.5σ +0.0105 · 2.0σ −0.0127 · 3.0σ −0.0489",
            _st(res, 3.0, e)["alarm_pct"] == 7.4699
            and _st(res, 3.0, s100)["alarm_pct"] == 7.4699
            and _st(res, 3.0, rk)["alarm_pct"] == 7.421
            and _st(res, 3.0, rk)["freeze_alarm_pct"] == 17.4773
            and _st(res, 3.0, rk)["freeze_rescales_per_episode"] == 0.1
            and _st(res, 3.0, rk)["freeze_rescaled_stream_pct"] == 8.3
            and _st(res, 3.0, rk)["s_trace_ratio_end"] == 1.011
            and _st(res, 3.0, "S100RKH_F1200")["alarm_pct"] == 7.4435
            and _st(res, 3.0, "S100RKT_F1200")["alarm_pct"] == 7.4699
            and _st(res, 3.0, "EARLYR_F1200")["alarm_pct"] == 7.421
            and all(
                _st(res, 3.0, p)["late2_alarm_pct"] == 22.4611
                and _st(res, 3.0, p)["early_refreezes_per_episode"] == 1.0
                and _st(res, 3.0, p)["step2_visible_median"] == 43.0
                for p in res["strength"]["policies"]
                if p not in ("SMOOTH_MV600_F1200", "PRE_F1200")
            )
            and _st(res, 3.0, "PRE_F1200")["alarm_pct"] == 17.0312
            and _st(res, 3.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 11.5428
            and round(_st(res, 1.0, rk)["alarm_pct"] - _st(res, 1.0, e)["alarm_pct"], 4)
            == 0.0638
            and round(_st(res, 1.5, rk)["alarm_pct"] - _st(res, 1.5, e)["alarm_pct"], 4)
            == 0.0105
            and round(_st(res, 2.0, rk)["alarm_pct"] - _st(res, 2.0, e)["alarm_pct"], 4)
            == -0.0127
            and round(_st(res, 3.0, rk)["alarm_pct"] - _st(res, 3.0, e)["alarm_pct"], 4)
            == -0.0489,
            {
                p: _st(res, 3.0, p)["alarm_pct"] for p in res["strength"]["policies"]
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 폐루프 — 9정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    pols = res["loop"]["policies"]
    rk = "S100RK_F1200"
    s100 = "S100_F1200"
    flat = {
        "null": 0.1355,
        "drift_002": 0.2395,
        "drift_004": 0.9442,
        "step": 1.3264,
    }
    checks = [
        (
            "건드리지 않는 네 시나리오 — 9정책 모두 같다: null 0.1355 · "
            "drift_002 0.2395 · drift_004 0.9442 · step 1.3264 · 동결 재척도 0.0",
            all(
                _lp(res, s, p)["alarm_pct"] == v
                and _lp(res, s, p)["freeze_rescales_per_episode"] == 0.0
                for s, v in flat.items()
                for p in pols
            ),
            {s: _lp(res, s, s100)["alarm_pct"] for s in flat},
        ),
        (
            "분산·드리프트 계열 — var_drift S100 0.2801 "
            "→ S100RK 0.2797(S100RKH·RKT 0.2801) · "
            "drift_step 1.3822 → 1.3391(S100RKH 1.3565 "
            "· RKT 1.3822 · 재척도 0.07 · 6.7 %) · "
            "step_clear 1.1036 → 1.0895(S100RKH 1.0942 · SMOOTH 1.0826 · PRE 1.0993) · "
            "step_two 2.5699 → 2.5489(late2 4.4222 → 4.3 · MV600 2.6065)",
            _lp(res, "var_drift", s100)["alarm_pct"] == 0.2801
            and _lp(res, "var_drift", rk)["alarm_pct"] == 0.2797
            and _lp(res, "var_drift", "S100RKH_F1200")["alarm_pct"] == 0.2801
            and _lp(res, "var_drift", "S100RKT_F1200")["alarm_pct"] == 0.2801
            and _lp(res, "drift_step", s100)["alarm_pct"] == 1.3822
            and _lp(res, "drift_step", rk)["alarm_pct"] == 1.3391
            and _lp(res, "drift_step", rk)["freeze_rescales_per_episode"] == 0.07
            and _lp(res, "drift_step", rk)["freeze_rescaled_stream_pct"] == 6.7
            and _lp(res, "drift_step", "S100RKH_F1200")["alarm_pct"] == 1.3565
            and _lp(res, "drift_step", "S100RKT_F1200")["alarm_pct"] == 1.3822
            and _lp(res, "step_clear", s100)["alarm_pct"] == 1.1036
            and _lp(res, "step_clear", rk)["alarm_pct"] == 1.0895
            and _lp(res, "step_clear", "S100RKH_F1200")["alarm_pct"] == 1.0942
            and _lp(res, "step_clear", "SMOOTH_MV600_F1200")["alarm_pct"] == 1.0826
            and _lp(res, "step_clear", "PRE_F1200")["alarm_pct"] == 1.0993
            and _lp(res, "step_two", s100)["alarm_pct"] == 2.5699
            and _lp(res, "step_two", rk)["alarm_pct"] == 2.5489
            and _lp(res, "step_two", rk)["late2_alarm_pct"] == 4.3
            and _lp(res, "step_two", s100)["late2_alarm_pct"] == 4.4222
            and _lp(res, "step_two", "SMOOTH_MV600_F1200")["alarm_pct"] == 2.6065,
            {
                s: {
                    "s100": _lp(res, s, s100)["alarm_pct"],
                    "rk": _lp(res, s, rk)["alarm_pct"],
                }
                for s in ("var_drift", "drift_step", "step_clear", "step_two")
            },
        ),
        (
            "폐루프 비용 없음 — 8시나리오에서 S100RK "
            "는 S100 과 같거나 낮다(최대 차 0.0 · "
            "최대 이득 −0.0431 %p drift_step) · EARLYR 은 S100R 과 같은 값(var_drift "
            "0.2797 · drift_step 1.3391 · step_clear 1.0895 · step_two 2.5489)",
            all(
                _lp(res, s, rk)["alarm_pct"] <= _lp(res, s, s100)["alarm_pct"]
                for s in ("null", "drift_002", "drift_004", "var_drift", "step",
                          "drift_step", "step_clear", "step_two")
            )
            and all(
                _lp(res, s, "EARLYR_F1200")["alarm_pct"]
                == _lp(res, s, "S100R_F1200")["alarm_pct"]
                for s in ("var_drift", "drift_step", "step_clear", "step_two")
            )
            and round(
                min(
                    _lp(res, s, rk)["alarm_pct"] - _lp(res, s, s100)["alarm_pct"]
                    for s in ("null", "drift_002", "drift_004", "var_drift", "step",
                              "drift_step", "step_clear", "step_two")
                ),
                4,
            )
            == -0.0431,
            {
                s: round(
                    _lp(res, s, rk)["alarm_pct"] - _lp(res, s, s100)["alarm_pct"], 4
                )
                for s in ("drift_step", "step_clear", "step_two")
            },
        ),
        (
            "동결 구조 그대로 — 8시나리오에서 S100RK 의 freeze_pct · unfreezes · "
            "promotions · early_refreezes 가 S100 과 같다(재척도는 알람만 바꾼다)",
            all(
                _lp(res, s, rk)["freeze_pct"] == _lp(res, s, s100)["freeze_pct"]
                and _lp(res, s, rk)["unfreezes_per_episode"]
                == _lp(res, s, s100)["unfreezes_per_episode"]
                and _lp(res, s, rk)["promotions_per_episode"]
                == _lp(res, s, s100)["promotions_per_episode"]
                and _lp(res, s, rk)["early_refreezes_per_episode"]
                == _lp(res, s, s100)["early_refreezes_per_episode"]
                for s in ("null", "drift_002", "drift_004", "var_drift", "step",
                          "drift_step", "step_clear", "step_two")
            ),
            "freeze·unfreeze·promotion·early 동일",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 동결 중 분산 드리프트 — 3시나리오 × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    rk = "S100RK_F1200"
    s100 = "S100_F1200"
    e = "EARLY_F1200"
    vs = {p: _vf(res, "var_step", p) for p in res["varfreeze"]["policies"]}
    g7 = {p: _vf(res, "var_step_g700", p) for p in res["varfreeze"]["policies"]}
    v3 = {p: _vf(res, "var_step_3", p) for p in res["varfreeze"]["policies"]}
    checks = [
        (
            "var_step — 33편 재현: S100 4.5554(동결 26.78 % · 동결 중 알람 16.4924 · "
            "조기 0.0 · 재척도 0.0) · EARLY 4.5243(조기 0.03) · MV600·PRE 4.5554 · "
            "S100RK 1.4862(동결 중 알람 5.0335 · 조기 "
            "0.0 · 재척도 2.33 · 스트림 100.0 % · "
            "끝 배수 2.209) · S100R 1.4822(조기 0.02) "
            "· S100RKH 1.8076(동결 중 알람 6.2333 · "
            "재척도 4.23) · S100RKT 2.0120(동결 중 알람 6.9963 · 재척도 1.40) · "
            "EARLYR 1.4826(조기 0.03)",
            vs[s100]["alarm_pct"] == 4.5554
            and vs[s100]["freeze_pct"] == 26.78
            and vs[s100]["freeze_alarm_pct"] == 16.4924
            and vs[s100]["early_refreezes_per_episode"] == 0.0
            and vs[s100]["freeze_rescales_per_episode"] == 0.0
            and vs[e]["alarm_pct"] == 4.5243
            and vs[e]["early_refreezes_per_episode"] == 0.03
            and vs["SMOOTH_MV600_F1200"]["alarm_pct"] == 4.5554
            and vs["PRE_F1200"]["alarm_pct"] == 4.5554
            and vs[rk]["alarm_pct"] == 1.4862
            and vs[rk]["freeze_alarm_pct"] == 5.0335
            and vs[rk]["early_refreezes_per_episode"] == 0.0
            and vs[rk]["freeze_rescales_per_episode"] == 2.33
            and vs[rk]["freeze_rescaled_stream_pct"] == 100.0
            and vs[rk]["s_trace_ratio_end"] == 2.209
            and vs["S100R_F1200"]["alarm_pct"] == 1.4822
            and vs["S100R_F1200"]["early_refreezes_per_episode"] == 0.02
            and vs["S100RKH_F1200"]["alarm_pct"] == 1.8076
            and vs["S100RKH_F1200"]["freeze_alarm_pct"] == 6.2333
            and vs["S100RKH_F1200"]["freeze_rescales_per_episode"] == 4.23
            and vs["S100RKT_F1200"]["alarm_pct"] == 2.012
            and vs["S100RKT_F1200"]["freeze_alarm_pct"] == 6.9963
            and vs["S100RKT_F1200"]["freeze_rescales_per_episode"] == 1.4
            and vs["EARLYR_F1200"]["alarm_pct"] == 1.4826
            and vs["EARLYR_F1200"]["early_refreezes_per_episode"] == 0.03,
            {p: vs[p]["alarm_pct"] for p in vs},
        ),
        (
            "var_step_g700 — S100 4.2790(late2 6.3111 "
            "· 조기 1.00 · 동결 중 알람 9.7551 · "
            "한 번에 보인 58틱 · 재동결 뒤 4.4986) → "
            "S100RK 1.9225(late2 2.3056 · 조기 1.00 · "
            "동결 중 알람 4.2547 · 58틱 · 재척도 2.83 · 재동결 뒤 1.4505) · "
            "S100R 1.9022(조기 1.07 · late2 2.2944) · S100RKH 2.3344(late2 3.3556) · "
            "S100RKT 2.5746(late2 5.0667) · EARLY "
            "4.2178(조기 1.07 · late2 6.3667 · 57틱) · "
            "MV600 10.2380(late2 58.0389) · PRE 11.7366(late2 59.2944)",
            g7[s100]["alarm_pct"] == 4.279
            and g7[s100]["late2_alarm_pct"] == 6.3111
            and g7[s100]["early_refreezes_per_episode"] == 1.0
            and g7[s100]["freeze_alarm_pct"] == 9.7551
            and g7[s100]["step2_visible_median"] == 58.0
            and g7[s100]["post_refreeze_alarm_pct"] == 4.4986
            and g7[rk]["alarm_pct"] == 1.9225
            and g7[rk]["late2_alarm_pct"] == 2.3056
            and g7[rk]["early_refreezes_per_episode"] == 1.0
            and g7[rk]["freeze_alarm_pct"] == 4.2547
            and g7[rk]["step2_visible_median"] == 58.0
            and g7[rk]["freeze_rescales_per_episode"] == 2.83
            and g7[rk]["post_refreeze_alarm_pct"] == 1.4505
            and g7["S100R_F1200"]["alarm_pct"] == 1.9022
            and g7["S100R_F1200"]["early_refreezes_per_episode"] == 1.07
            and g7["S100R_F1200"]["late2_alarm_pct"] == 2.2944
            and g7["S100RKH_F1200"]["alarm_pct"] == 2.3344
            and g7["S100RKH_F1200"]["late2_alarm_pct"] == 3.3556
            and g7["S100RKT_F1200"]["alarm_pct"] == 2.5746
            and g7["S100RKT_F1200"]["late2_alarm_pct"] == 5.0667
            and g7[e]["alarm_pct"] == 4.2178
            and g7[e]["early_refreezes_per_episode"] == 1.07
            and g7[e]["late2_alarm_pct"] == 6.3667
            and g7[e]["step2_visible_median"] == 57.0
            and g7["SMOOTH_MV600_F1200"]["alarm_pct"] == 10.238
            and g7["SMOOTH_MV600_F1200"]["late2_alarm_pct"] == 58.0389
            and g7["PRE_F1200"]["alarm_pct"] == 11.7366
            and g7["PRE_F1200"]["late2_alarm_pct"] == 59.2944,
            {p: g7[p]["alarm_pct"] for p in g7},
        ),
        (
            "var_step_3(새 시나리오 · 첫 계단 +3σ) "
            "— S100 11.0192(동결 중 알람 39.5347 · "
            "조기 0.0) · EARLY 10.8062(조기 0.10) "
            "· S100RK 5.2366(동결 중 알람 18.2514 · "
            "조기 0.0 · 재척도 2.45 · 끝 배수 2.219) · S100R 5.2083(조기 0.05) · "
            "S100RKH 6.0906 · S100RKT 6.3254(재척도 1.48) · EARLYR 5.1909(조기 0.10) · "
            "MV600 11.0587 · PRE 11.0192",
            v3[s100]["alarm_pct"] == 11.0192
            and v3[s100]["freeze_alarm_pct"] == 39.5347
            and v3[s100]["early_refreezes_per_episode"] == 0.0
            and v3[e]["alarm_pct"] == 10.8062
            and v3[e]["early_refreezes_per_episode"] == 0.1
            and v3[rk]["alarm_pct"] == 5.2366
            and v3[rk]["freeze_alarm_pct"] == 18.2514
            and v3[rk]["early_refreezes_per_episode"] == 0.0
            and v3[rk]["freeze_rescales_per_episode"] == 2.45
            and v3[rk]["s_trace_ratio_end"] == 2.219
            and v3["S100R_F1200"]["alarm_pct"] == 5.2083
            and v3["S100R_F1200"]["early_refreezes_per_episode"] == 0.05
            and v3["S100RKH_F1200"]["alarm_pct"] == 6.0906
            and v3["S100RKT_F1200"]["alarm_pct"] == 6.3254
            and v3["S100RKT_F1200"]["freeze_rescales_per_episode"] == 1.48
            and v3["EARLYR_F1200"]["alarm_pct"] == 5.1909
            and v3["EARLYR_F1200"]["early_refreezes_per_episode"] == 0.1
            and v3["SMOOTH_MV600_F1200"]["alarm_pct"] == 11.0587
            and v3["PRE_F1200"]["alarm_pct"] == 11.0192,
            {p: v3[p]["alarm_pct"] for p in v3},
        ),
        (
            "거짓 조기 재동결 — naive S100R 은 v̂ 보호가 풀려 다시 생긴다: var_step "
            "EARLY 0.03 · S100R 0.02 · S100RK·RKH·RKT 0.0 · var_step_g700 EARLY 1.07 · "
            "S100R 1.07 · S100RK·RKH·RKT 1.00 · var_step_3 EARLY 0.10 · S100R 0.05 · "
            "S100RK·RKH·RKT 0.0",
            vs[e]["early_refreezes_per_episode"] == 0.03
            and vs["S100R_F1200"]["early_refreezes_per_episode"] == 0.02
            and all(
                vs[p]["early_refreezes_per_episode"] == 0.0
                for p in (rk, "S100RKH_F1200", "S100RKT_F1200")
            )
            and g7[e]["early_refreezes_per_episode"] == 1.07
            and g7["S100R_F1200"]["early_refreezes_per_episode"] == 1.07
            and all(
                g7[p]["early_refreezes_per_episode"] == 1.0
                for p in (rk, "S100RKH_F1200", "S100RKT_F1200")
            )
            and v3[e]["early_refreezes_per_episode"] == 0.1
            and v3["S100R_F1200"]["early_refreezes_per_episode"] == 0.05
            and all(
                v3[p]["early_refreezes_per_episode"] == 0.0
                for p in (rk, "S100RKH_F1200", "S100RKT_F1200")
            ),
            {
                "var_step": {p: vs[p]["early_refreezes_per_episode"] for p in
                             (e, "S100R_F1200", rk)},
                "g700": {p: g7[p]["early_refreezes_per_episode"] for p in
                         (e, "S100R_F1200", rk)},
                "step3": {p: v3[p]["early_refreezes_per_episode"] for p in
                          (e, "S100R_F1200", rk)},
            },
        ),
        (
            "동결 구조·검출 그대로 — var_step S100RK = S100: 동결 26.78 % · 평균 동결 "
            "835.4틱 · 해제 0.42 · 승격 1.63 · 재동결 0.87 · 첫 계단 검출 100.0(지연 "
            "15틱 · 동결 지연 28틱) · var_step_g700 검출2 100.0 · 한 번에 보인 58틱 · "
            "조기 1.00 · var_step_3 첫 계단 검출 100.0(지연 2틱)",
            vs[rk]["freeze_pct"] == 26.78
            and vs[rk]["freeze_pct"] == vs[s100]["freeze_pct"]
            and vs[rk]["mean_freeze_len"] == 835.4
            and vs[rk]["unfreezes_per_episode"] == 0.42
            and vs[rk]["promotions_per_episode"] == 1.63
            and vs[rk]["refreezes_per_episode"] == 0.87
            and vs[rk]["detect_200_pct"] == 100.0
            and vs[rk]["median_delay"] == 15.0
            and vs[rk]["freeze_delay_median"] == 28.0
            and g7[rk]["detect2_200_pct"] == 100.0
            and g7[rk]["step2_visible_median"] == 58.0
            and g7[rk]["early_refreezes_per_episode"] == 1.0
            and g7[rk]["detect_200_pct"] == 100.0
            and g7[rk]["median_delay"] == 19.0
            and g7[rk]["freeze_delay_median"] == 31.0
            and v3[rk]["detect_200_pct"] == 100.0
            and v3[rk]["median_delay"] == 2.0
            and v3[rk]["freeze_delay_median"] == 25.0,
            {
                "var_step": {k: vs[rk][k] for k in
                             ("freeze_pct", "mean_freeze_len", "unfreezes_per_episode",
                              "promotions_per_episode")},
                "detect": [vs[rk]["detect_200_pct"], g7[rk]["detect2_200_pct"],
                           v3[rk]["detect_200_pct"]],
            },
        ),
        (
            "재척도 누적과 개선량 — S100RK 재척도 "
            "2.33 / 2.83 / 2.45회 · 스트림 100.0 % · "
            "끝 배수 2.209 / 2.228 / 2.219 (RKH 4.23 "
            "/ 4.90 / 4.33 · RKT 1.40 / 1.87 / 1.48) · "
            "알람 4.5554 → 1.4862(−3.0692 %p · −67.4 "
            "%) · 4.2790 → 1.9225(−2.3565 · −55.1 %) · "
            "11.0192 → 5.2366(−5.7826 · −52.5 %) · "
            "late2 6.3111 → 2.3056(−4.0055 · −63.5 %) · "
            "동결 중 알람 16.4924 → 5.0335(−69.5 %) · 9.7551 → 4.2547(−56.4 %) · "
            "39.5347 → 18.2514(−53.8 %)",
            vs[rk]["freeze_rescaled_stream_pct"] == 100.0
            and g7[rk]["freeze_rescaled_stream_pct"] == 100.0
            and v3[rk]["freeze_rescaled_stream_pct"] == 100.0
            and vs[rk]["s_trace_ratio_end"] == 2.209
            and g7[rk]["s_trace_ratio_end"] == 2.228
            and v3[rk]["s_trace_ratio_end"] == 2.219
            and vs["S100RKH_F1200"]["freeze_rescales_per_episode"] == 4.23
            and g7["S100RKH_F1200"]["freeze_rescales_per_episode"] == 4.9
            and v3["S100RKH_F1200"]["freeze_rescales_per_episode"] == 4.33
            and vs["S100RKT_F1200"]["freeze_rescales_per_episode"] == 1.4
            and g7["S100RKT_F1200"]["freeze_rescales_per_episode"] == 1.87
            and v3["S100RKT_F1200"]["freeze_rescales_per_episode"] == 1.48
            and round(vs[s100]["alarm_pct"] - vs[rk]["alarm_pct"], 4) == 3.0692
            and round(g7[s100]["alarm_pct"] - g7[rk]["alarm_pct"], 4) == 2.3565
            and round(v3[s100]["alarm_pct"] - v3[rk]["alarm_pct"], 4) == 5.7826
            and round(
                g7[s100]["late2_alarm_pct"] - g7[rk]["late2_alarm_pct"], 4
            )
            == 4.0055
            and round(
                (vs[s100]["alarm_pct"] - vs[rk]["alarm_pct"])
                / vs[s100]["alarm_pct"]
                * 100,
                1,
            )
            == 67.4
            and round(
                (g7[s100]["alarm_pct"] - g7[rk]["alarm_pct"])
                / g7[s100]["alarm_pct"]
                * 100,
                1,
            )
            == 55.1
            and round(
                (v3[s100]["alarm_pct"] - v3[rk]["alarm_pct"])
                / v3[s100]["alarm_pct"]
                * 100,
                1,
            )
            == 52.5
            and round(
                (g7[s100]["late2_alarm_pct"] - g7[rk]["late2_alarm_pct"])
                / g7[s100]["late2_alarm_pct"]
                * 100,
                1,
            )
            == 63.5
            and round(
                (vs[s100]["freeze_alarm_pct"] - vs[rk]["freeze_alarm_pct"])
                / vs[s100]["freeze_alarm_pct"]
                * 100,
                1,
            )
            == 69.5
            and round(
                (g7[s100]["freeze_alarm_pct"] - g7[rk]["freeze_alarm_pct"])
                / g7[s100]["freeze_alarm_pct"]
                * 100,
                1,
            )
            == 56.4
            and round(
                (v3[s100]["freeze_alarm_pct"] - v3[rk]["freeze_alarm_pct"])
                / v3[s100]["freeze_alarm_pct"]
                * 100,
                1,
            )
            == 53.8,
            {
                "drop": [3.0692, 2.3565, 5.7826],
                "late2_drop": round(
                    g7[s100]["late2_alarm_pct"] - g7[rk]["late2_alarm_pct"], 4
                ),
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — 49체크 반복 점검 · 재척도 모드별 누수 · 진입률", calib_gate),
    ("boundary", "경계 — gap 300~1,500틱 × 9정책", boundary_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0/1.5/2.0/3.0σ × 9정책", strength_gate),
    ("loop", "폐루프 — 9정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 9정책", varfreeze_gate),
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
        "--json", required=True, help="midfreeze_rescale.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("34편 게이트 — 동결 중 분산 재척도")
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
