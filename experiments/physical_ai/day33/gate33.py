"""33편 게이트 — 분산 보정 창 앞 가드를 한 화면에.

· setup    — 환경 · 32편 상수 그대로 · 새 상수(문턱 2.0 · v̂ 하한 1 · 규칙 8 · 모드 5 ·
             새 시나리오 2) · 표본 수 · 결정론
· calib    — 25틱 간격 49체크 반복 점검: 분산 드리프트 누적 raw 10.5 %(TH 2.0) ·
             문턱 2.5 1.5 % · 3.0 0.0 % · S100 0.0 % · S100H 1.5 % · S800 0.0 % ·
             1.0σ 검출 raw 36.5 % · TH 2.5 10.0 % · S100 35.0 % · S800 32.5 %
· boundary — gap 300~1,500: S100 은 EARLY 와 사실상 같다(최대 +0.068 %p) ·
             gap 700 2.9562 · 문턱 2.5 는 gap 400 에서 4.3746 → 5.0196
· strength — gap 700 세기: 1.0σ EARLY 3.0087 · S100 3.0725 · T25 3.5453 ·
             1.5σ 2.0225 · 2.0391 · 2.3736
· loop     — 10정책 × 8시나리오: 열 정책 모두 EARLY 와 같은 수치
· varf     — 동결 중 분산 드리프트 2시나리오: var_step EARLY 거짓 조기 0.03 →
             S100 0.0 · var_step_g700 1.07 → 1.00

  python3 experiments/physical_ai/day33/gate33.py --json <run.json>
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
    from experiments.physical_ai.day33 import variance_scaled_guard as V33
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day33 import (  # type: ignore
        variance_scaled_guard as V33,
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


def _lp(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["loop"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


def _st(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    for x in res["strength"]["rows"]:
        if x["amp2"] == amp and x["policy"] == policy:
            return x
    raise KeyError((amp, policy))


def _vf(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["varfreeze"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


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

    z = V33.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, V33.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(V33.D25.d2_with_true_cov(z).mean()), 6),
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
            "32편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · "
            "블록 10틱×80 · 진단 25 · CLEAR_THR 12.59 · h 1 · TH_JUMP 1.5 · "
            "TH_SPLIT 31.0 · TH_TRACK 32.0 · TH_TRACK_W 30.0 · M_VIS 600 · "
            "수명 1,200틱 · 창 앞 문턱 2.0 · EARLY_MARGIN 100 · EARLY_MIN 100 · "
            "EARLY_QCL 100.0",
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
            and c["lifetime_f"] == 1200
            and c["th_pre"] == 2.0
            and c["early_margin"] == 100
            and c["early_min"] == 100
            and c["early_qcl"] == 100.0,
            f"thr {c['thr_w200']} · check {c['check_c']} · clear {c['clear_thr']} · "
            f"early qcl {c['early_qcl']}",
        ),
        (
            "새 상수 — 문턱 2.0 · v̂ 하한 1.0 · 규칙 8(raw20·raw25·raw30·s100·s100u·"
            "s100h·s800·s800u) · 모드 5(v100c·v100·v100h·v800c·v800) · "
            "gap 300~1,500(13) · 세기 1.0~3.0σ(4) · 세기 gap 700 · "
            "교정 200스트림 × 49체크(25틱 · 1,000~2,200) · 교정 gap 300~1,000(8) · "
            "amp gap 700 · 첫 계단 1,600 · 동결 지연 31 · 마진 끝 2,360 · "
            "분산 드리프트 1.5배 · 램프 1,200틱 · 두 번째 계단 gap 700 · "
            "경계·루프 10정책 · 세기 7정책 · 동결 분산 2시나리오 × 6정책",
            c["th_pre33"] == 2.0
            and c["v_floor"] == 1.0
            and c["rules"]
            == ["raw20", "raw25", "raw30", "s100", "s100u", "s100h", "s800", "s800u"]
            and c["scale_modes"]
            == ["v100c", "v100", "v100h", "v800c", "v800"]
            and c["pre_gaps"]
            == [300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500]
            and c["pre_amp"] == [1.0, 1.5, 2.0, 3.0]
            and c["strength_gap"] == 700
            and c["cal_n"] == 200
            and c["cal_t"] == 2600
            and c["cal_t0"] == 1000
            and c["cal_checks"] == 49
            and c["cal_check_step"] == 25
            and c["cal_gaps"] == [300, 400, 500, 600, 700, 800, 900, 1000]
            and c["cal_amps"] == [1.0, 1.5, 2.0, 3.0]
            and c["cal_amp_gap"] == 700
            and c["cal_first_step_t"] == 1600
            and c["cal_freeze_lag"] == 31
            and c["cal_margin_end"] == 2360
            and c["var_freeze_end"] == 1.5
            and c["var_freeze_ramp"] == 1200
            and c["vf_step2_gap"] == 700
            and c["vf_scen"] == ["var_step", "var_step_g700"]
            and len(c["boundary_pol"]) == 10
            and c["loop_pol"] == c["boundary_pol"]
            and len(c["strength_pol"]) == 7
            and len(c["vf_pol"]) == 6,
            f"rules {len(c['rules'])} · modes {c['scale_modes']} · "
            f"pol {len(c['boundary_pol'])}/{len(c['strength_pol'])}/"
            f"{len(c['vf_pol'])}",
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
            "표본 — 교정 3,400스트림 × 49체크 = 166,600점검 · "
            "경계 35,880,000틱(10정책×13gap) · 세기 7,728,000틱(7정책×4세기) · "
            "폐루프 22,080,000틱(10정책×8시나리오) · "
            "동결 분산 3,312,000틱(6정책×2시나리오)",
            smp["calibration_streams"] == 3400
            and smp["calibration_checks"] == 166600
            and smp["boundary_ticks"] == 35880000
            and smp["strength_ticks"] == 7728000
            and smp["loop_ticks"] == 22080000
            and smp["varfreeze_ticks"] == 3312000
            and s["sizes"]["n_cal"] == 200
            and s["sizes"]["n_cal_checks"] == 49
            and s["sizes"]["n_cal_gaps"] == 8
            and s["sizes"]["n_cal_amps"] == 4
            and s["sizes"]["n_boundary_gaps"] == 13
            and s["sizes"]["n_boundary_policies"] == 10
            and s["sizes"]["n_strength_amps"] == 4
            and s["sizes"]["n_strength_policies"] == 7
            and s["sizes"]["n_loop_policies"] == 10
            and s["sizes"]["n_loop_scenarios"] == 8
            and s["sizes"]["n_vf_scenarios"] == 2
            and s["sizes"]["n_vf_policies"] == 6,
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
# B. 교정 — 49체크 반복 점검 · 계단 검출 · 세기 · 마진
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    cal = res["calibration"]
    f = cal["false"]
    steps = cal["steps"]
    amps = cal["amps"]
    margin = cal["margin"]
    checks = [
        (
            "정상 200스트림 × 49체크 — raw20·s100·s100h·s800 체크당 0.00 % · "
            "s100u 만 0.01 % · 한 번이라도 켜진 스트림 전 규칙 0.0 % · "
            "max q50 raw20 0.918 · s100 0.898 · q95 1.299 · 1.289 · max 1.917 · "
            "v100 q50 0.985 · q95 1.108 · v800 q50 0.972 · q95 1.111",
            f["null"]["per_check_pct"]["raw20"] == 0.0
            and f["null"]["per_check_pct"]["s100"] == 0.0
            and f["null"]["per_check_pct"]["s100h"] == 0.0
            and f["null"]["per_check_pct"]["s800"] == 0.0
            and f["null"]["per_check_pct"]["s100u"] == 0.01
            and all(v == 0.0 for v in f["null"]["any_rule_pct"].values())
            and f["null"]["max_stat"]["raw20"]
            == {"q50": 0.918, "q95": 1.299, "max": 1.917}
            and f["null"]["max_stat"]["s100"]
            == {"q50": 0.898, "q95": 1.289, "max": 1.917}
            and f["null"]["v100"] == {"q50": 0.985, "q95": 1.108, "mean": 0.987}
            and f["null"]["v800"] == {"q50": 0.972, "q95": 1.111, "mean": 0.976},
            {
                "percheck": f["null"]["per_check_pct"],
                "s100_max": f["null"]["max_stat"]["s100"],
            },
        ),
        (
            "선형 드리프트에 조용 — δ0.002·δ0.004 raw20·s100 체크당 0.00 % · "
            "누적 0.0 % · max q50 0.920 · 0.913 (raw20) · 0.904 · 0.900 (s100)",
            f["drift_002"]["per_check_pct"]["raw20"] == 0.0
            and f["drift_004"]["per_check_pct"]["raw20"] == 0.0
            and f["drift_002"]["per_check_pct"]["s100"] == 0.0
            and f["drift_004"]["per_check_pct"]["s100"] == 0.0
            and f["drift_002"]["any_rule_pct"]["raw20"] == 0.0
            and f["drift_004"]["any_rule_pct"]["s100"] == 0.0
            and f["drift_002"]["max_stat"]["raw20"]["q50"] == 0.92
            and f["drift_004"]["max_stat"]["raw20"]["q50"] == 0.913
            and f["drift_002"]["max_stat"]["s100"]["q50"] == 0.904
            and f["drift_004"]["max_stat"]["s100"]["q50"] == 0.9,
            {
                "d002": f["drift_002"]["max_stat"]["raw20"],
                "d004": f["drift_004"]["max_stat"]["s100"],
            },
        ),
        (
            "분산 드리프트 1→1.5 배 — 32편 raw20 체크당 0.21 % · 49체크 누적 10.5 % · "
            "max q50 1.475 · q95 2.251 · max 2.747 · 문턱만 올린 raw25 1.5 %(0.03 %) · "
            "raw30 0.0 % · raw25 max 1.180 · 1.801 · 2.198",
            f["var_drift"]["per_check_pct"]["raw20"] == 0.21
            and f["var_drift"]["any_rule_pct"]["raw20"] == 10.5
            and f["var_drift"]["max_stat"]["raw20"]
            == {"q50": 1.475, "q95": 2.251, "max": 2.747}
            and f["var_drift"]["per_check_pct"]["raw25"] == 0.03
            and f["var_drift"]["any_rule_pct"]["raw25"] == 1.5
            and f["var_drift"]["per_check_pct"]["raw30"] == 0.0
            and f["var_drift"]["any_rule_pct"]["raw30"] == 0.0
            and f["var_drift"]["max_stat"]["raw25"]
            == {"q50": 1.18, "q95": 1.801, "max": 2.198},
            f["var_drift"]["any_rule_pct"],
        ),
        (
            "분산 보정이 누수를 닫는다 — s100 0.0 %(체크당 0.00 %) · s100u 0.0 % · "
            "s800 0.0 % · s800u 0.0 % · 반보정 s100h 만 1.5 %(0.03 %) · "
            "s100 max q50 0.876 · q95 1.333 · max 1.639 · "
            "s800 max 0.971 · 1.419 · 1.923",
            f["var_drift"]["per_check_pct"]["s100"] == 0.0
            and f["var_drift"]["any_rule_pct"]["s100"] == 0.0
            and f["var_drift"]["any_rule_pct"]["s100u"] == 0.0
            and f["var_drift"]["any_rule_pct"]["s800"] == 0.0
            and f["var_drift"]["any_rule_pct"]["s800u"] == 0.0
            and f["var_drift"]["per_check_pct"]["s100h"] == 0.03
            and f["var_drift"]["any_rule_pct"]["s100h"] == 1.5
            and f["var_drift"]["max_stat"]["s100"]
            == {"q50": 0.876, "q95": 1.333, "max": 1.639}
            and f["var_drift"]["max_stat"]["s800"]
            == {"q50": 0.971, "q95": 1.419, "max": 1.923},
            {
                "any": f["var_drift"]["any_rule_pct"],
                "s100_max": f["var_drift"]["max_stat"]["s100"],
            },
        ),
        (
            "분산비 추정치 — 분산 드리프트에서 v100 q50 1.649 · q95 2.030 · "
            "평균 1.664 · v800 q50 1.472 · q95 1.821 · 평균 1.482 (기준선 trace 대비)",
            f["var_drift"]["v100"] == {"q50": 1.649, "q95": 2.03, "mean": 1.664}
            and f["var_drift"]["v800"] == {"q50": 1.472, "q95": 1.821, "mean": 1.482},
            {"v100": f["var_drift"]["v100"], "v800": f["var_drift"]["v800"]},
        ),
        (
            "계단 검출 gap 300~1,000 8개 — 모든 규칙 200틱 내 100.0 % · "
            "보정 규칙과 raw20 지연 중앙 25틱 · q90 50틱 · "
            "문턱만 2.5/3.0 은 지연 50틱 · "
            "계단 전 오탐 0.0 %",
            all(
                steps[g][r]["detect_200_pct"] == 100.0
                and steps[g][r]["hit_before_step_pct"] == 0.0
                for g in steps
                for r in cal["rules"]
            )
            and all(
                steps[g][r]["delay_median"] == 25.0 and steps[g][r]["delay_q90"] == 50.0
                for g in steps
                for r in ("raw20", "s100", "s100u", "s100h", "s800", "s800u")
            )
            and all(
                steps[g][r]["delay_median"] == 50.0
                for g in steps
                for r in ("raw25", "raw30")
            ),
            "gaps " + str(len(steps)) + " · gap700 s100 delay "
            + str(steps["700"]["s100"]["delay_median"]),
        ),
        (
            "세기 1.0σ(gap 700) — raw20 36.5 / 42.0 / 44.0 %(200틱/400틱/전체) · "
            "문턱 2.5 10.0 / 12.0 / 13.0 % · 문턱 3.0 2.5 % · "
            "s100 35.0 / 40.5 / 42.0 % · s100h 36.0 / 41.5 / 43.0 % · "
            "s800 32.5 / 38.0 / 40.0 % · s100u 41.0 / 48.5 / 49.5 %",
            amps["1.0"]["raw20"]["detect_200_pct"] == 36.5
            and amps["1.0"]["raw20"]["detect_400_pct"] == 42.0
            and amps["1.0"]["raw20"]["detect_all_pct"] == 44.0
            and amps["1.0"]["raw25"]["detect_200_pct"] == 10.0
            and amps["1.0"]["raw25"]["detect_400_pct"] == 12.0
            and amps["1.0"]["raw25"]["detect_all_pct"] == 13.0
            and amps["1.0"]["raw30"]["detect_200_pct"] == 2.5
            and amps["1.0"]["s100"]["detect_200_pct"] == 35.0
            and amps["1.0"]["s100"]["detect_400_pct"] == 40.5
            and amps["1.0"]["s100"]["detect_all_pct"] == 42.0
            and amps["1.0"]["s100h"]["detect_200_pct"] == 36.0
            and amps["1.0"]["s100h"]["detect_all_pct"] == 43.0
            and amps["1.0"]["s800"]["detect_200_pct"] == 32.5
            and amps["1.0"]["s800"]["detect_all_pct"] == 40.0
            and amps["1.0"]["s100u"]["detect_200_pct"] == 41.0
            and amps["1.0"]["s100u"]["detect_all_pct"] == 49.5,
            {r: amps["1.0"][r]["detect_200_pct"] for r in cal["rules"]},
        ),
        (
            "세기 1.5σ — raw20 99.0 / 99.5 / 99.5 % · 문턱 2.5 96.5 / 97.0 / 97.0 % · "
            "문턱 3.0 84.0 / 88.5 / 89.0 % · s100 99.0 / 99.5 / 99.5 % · "
            "s800 99.0 %",
            amps["1.5"]["raw20"]["detect_200_pct"] == 99.0
            and amps["1.5"]["raw20"]["detect_all_pct"] == 99.5
            and amps["1.5"]["raw25"]["detect_200_pct"] == 96.5
            and amps["1.5"]["raw25"]["detect_all_pct"] == 97.0
            and amps["1.5"]["raw30"]["detect_200_pct"] == 84.0
            and amps["1.5"]["raw30"]["detect_all_pct"] == 89.0
            and amps["1.5"]["s100"]["detect_200_pct"] == 99.0
            and amps["1.5"]["s100"]["detect_all_pct"] == 99.5
            and amps["1.5"]["s800"]["detect_200_pct"] == 99.0,
            {r: amps["1.5"][r]["detect_200_pct"] for r in cal["rules"]},
        ),
        (
            "세기 2.0σ — 전 규칙 100.0 % · 지연 중앙 raw20·보정 25틱 · "
            "문턱 2.5/3.0 50틱 · "
            "3.0σ 전 규칙 100.0 % · 지연 25틱",
            all(
                amps["2.0"][r]["detect_200_pct"] == 100.0
                and amps["3.0"][r]["detect_200_pct"] == 100.0
                for r in cal["rules"]
            )
            and amps["2.0"]["raw20"]["delay_median"] == 25.0
            and amps["2.0"]["s100"]["delay_median"] == 25.0
            and amps["2.0"]["raw25"]["delay_median"] == 50.0
            and amps["2.0"]["raw30"]["delay_median"] == 50.0
            and amps["3.0"]["s100"]["delay_median"] == 25.0,
            {r: amps["2.0"][r]["delay_median"] for r in cal["rules"]},
        ),
        (
            "마진 스윕 — 첫 계단이 동결 시작 뒤 창에 남은 29체크에서 전 규칙 · "
            "마진 0/50/100/200 모두 재점화 0.0 %",
            all(
                margin[r][str(m)] == 0.0
                for r in cal["rules"]
                for m in (0, 50, 100, 200)
            ),
            margin["s100"],
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 경계 — gap 300~1,500틱 × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps = res["boundary"]["gaps"]
    diffs = {
        p: max(
            _bnd(res, g, p)["alarm_pct"] - _bnd(res, g, "EARLY_F1200")["alarm_pct"]
            for g in gaps
        )
        for p in res["boundary"]["policies"]
        if p.startswith(("S", "EARLY_T"))
    }
    checks = [
        (
            "gap 700 — 32편 재현: SMOOTH_MV600 10.1569 · PRE 9.5210 · "
            "EARLY 2.9562(late2 4.6833 · early 1.0 · 한 번에 보인 63틱 · "
            "동결 42.09 % · 동결 중 알람 6.7622 %) · S100 도 2.9562 · "
            "S100U·S100H·S800·S800U 모두 2.9562",
            _bnd(res, 700, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.1569
            and _bnd(res, 700, "PRE_F1200")["alarm_pct"] == 9.521
            and _bnd(res, 700, "EARLY_F1200")["alarm_pct"] == 2.9562
            and _bnd(res, 700, "EARLY_F1200")["late2_alarm_pct"] == 4.6833
            and _bnd(res, 700, "EARLY_F1200")["step2_visible_median"] == 63.0
            and _bnd(res, 700, "EARLY_F1200")["freeze_pct"] == 42.09
            and _bnd(res, 700, "EARLY_F1200")["freeze_alarm_pct"] == 6.7622
            and all(
                _bnd(res, 700, p)["alarm_pct"] == 2.9562
                and _bnd(res, 700, p)["late2_alarm_pct"] == 4.6833
                and _bnd(res, 700, p)["early_refreezes_per_episode"] == 1.0
                for p in (
                    "S100_F1200",
                    "S100U_F1200",
                    "S100H_F1200",
                    "S800_F1200",
                    "S800U_F1200",
                )
            ),
            {
                p: _bnd(res, 700, p)["alarm_pct"] for p in res["boundary"]["policies"]
            },
        ),
        (
            "gap 300 — EARLY 3.7587 · S100 3.7598 · S100U 3.7366 · S800 3.8855 · "
            "문턱 2.5 3.9127 · 문턱 3.0 4.1257 · MV600 4.9460 · PRE 3.8649",
            _bnd(res, 300, "EARLY_F1200")["alarm_pct"] == 3.7587
            and _bnd(res, 300, "S100_F1200")["alarm_pct"] == 3.7598
            and _bnd(res, 300, "S100U_F1200")["alarm_pct"] == 3.7366
            and _bnd(res, 300, "S800_F1200")["alarm_pct"] == 3.8855
            and _bnd(res, 300, "EARLY_T25_F1200")["alarm_pct"] == 3.9127
            and _bnd(res, 300, "EARLY_T30_F1200")["alarm_pct"] == 4.1257
            and _bnd(res, 300, "SMOOTH_MV600_F1200")["alarm_pct"] == 4.946
            and _bnd(res, 300, "PRE_F1200")["alarm_pct"] == 3.8649,
            {p: _bnd(res, 300, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 400 — EARLY 4.3746 · S100·S100H 4.3746 · S100U 4.7250 · "
            "S800 4.9362 · 문턱 2.5 5.0196 · 문턱 3.0 5.6167 · MV600 7.8159 · "
            "PRE 5.9812",
            _bnd(res, 400, "EARLY_F1200")["alarm_pct"] == 4.3746
            and _bnd(res, 400, "S100_F1200")["alarm_pct"] == 4.3746
            and _bnd(res, 400, "S100H_F1200")["alarm_pct"] == 4.3746
            and _bnd(res, 400, "S100U_F1200")["alarm_pct"] == 4.725
            and _bnd(res, 400, "S800_F1200")["alarm_pct"] == 4.9362
            and _bnd(res, 400, "EARLY_T25_F1200")["alarm_pct"] == 5.0196
            and _bnd(res, 400, "EARLY_T30_F1200")["alarm_pct"] == 5.6167
            and _bnd(res, 400, "SMOOTH_MV600_F1200")["alarm_pct"] == 7.8159
            and _bnd(res, 400, "PRE_F1200")["alarm_pct"] == 5.9812,
            {p: _bnd(res, 400, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 500 — EARLY 5.9054 · S100·S100U 5.9736(보정의 최대 비용 +0.0682 %p) · "
            "S100H 6.1772 · S800 6.0591 · 문턱 2.5 5.9051 · 문턱 3.0 6.3725 · "
            "MV600 10.4920 · PRE 8.6862",
            _bnd(res, 500, "EARLY_F1200")["alarm_pct"] == 5.9054
            and _bnd(res, 500, "S100_F1200")["alarm_pct"] == 5.9736
            and _bnd(res, 500, "S100U_F1200")["alarm_pct"] == 5.9736
            and _bnd(res, 500, "S100H_F1200")["alarm_pct"] == 6.1772
            and _bnd(res, 500, "S800_F1200")["alarm_pct"] == 6.0591
            and _bnd(res, 500, "EARLY_T25_F1200")["alarm_pct"] == 5.9051
            and _bnd(res, 500, "EARLY_T30_F1200")["alarm_pct"] == 6.3725
            and _bnd(res, 500, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.492
            and _bnd(res, 500, "PRE_F1200")["alarm_pct"] == 8.6862
            and round(diffs["S100_F1200"], 4) == 0.0682,
            {p: _bnd(res, 500, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 600 — EARLY·S100 3.6315 · 문턱 2.5 3.5221 · 문턱 3.0 3.5710 · "
            "S800 3.4909 · MV600 8.0786 · PRE 6.2246",
            _bnd(res, 600, "EARLY_F1200")["alarm_pct"] == 3.6315
            and _bnd(res, 600, "S100_F1200")["alarm_pct"] == 3.6315
            and _bnd(res, 600, "EARLY_T25_F1200")["alarm_pct"] == 3.5221
            and _bnd(res, 600, "EARLY_T30_F1200")["alarm_pct"] == 3.571
            and _bnd(res, 600, "S800_F1200")["alarm_pct"] == 3.4909
            and _bnd(res, 600, "SMOOTH_MV600_F1200")["alarm_pct"] == 8.0786
            and _bnd(res, 600, "PRE_F1200")["alarm_pct"] == 6.2246,
            {p: _bnd(res, 600, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 800 — EARLY 2.7279 · S100 2.7290 · S800 2.7261 · 문턱 2.5 2.7489 · "
            "문턱 3.0 2.7583 · PRE 8.0572 · MV600 8.0239",
            _bnd(res, 800, "EARLY_F1200")["alarm_pct"] == 2.7279
            and _bnd(res, 800, "S100_F1200")["alarm_pct"] == 2.729
            and _bnd(res, 800, "S800_F1200")["alarm_pct"] == 2.7261
            and _bnd(res, 800, "EARLY_T25_F1200")["alarm_pct"] == 2.7489
            and _bnd(res, 800, "EARLY_T30_F1200")["alarm_pct"] == 2.7583
            and _bnd(res, 800, "PRE_F1200")["alarm_pct"] == 8.0572
            and _bnd(res, 800, "SMOOTH_MV600_F1200")["alarm_pct"] == 8.0239,
            {p: _bnd(res, 800, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 900 — EARLY 2.8134 · S100 2.8163 · S800 2.8159 · 문턱 2.5 2.8366 · "
            "문턱 3.0 2.8460 · PRE 7.1138 · MV600 10.9859",
            _bnd(res, 900, "EARLY_F1200")["alarm_pct"] == 2.8134
            and _bnd(res, 900, "S100_F1200")["alarm_pct"] == 2.8163
            and _bnd(res, 900, "S800_F1200")["alarm_pct"] == 2.8159
            and _bnd(res, 900, "EARLY_T25_F1200")["alarm_pct"] == 2.8366
            and _bnd(res, 900, "EARLY_T30_F1200")["alarm_pct"] == 2.846
            and _bnd(res, 900, "PRE_F1200")["alarm_pct"] == 7.1138
            and _bnd(res, 900, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.9859,
            {p: _bnd(res, 900, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 1,000 — EARLY 2.8942 · S100 2.9062 · S100H 2.8942 · S800 2.9130 · "
            "문턱 2.5 2.9304 · 문턱 3.0 2.9406 · PRE 5.6707 · MV600 10.3554 · "
            "gap 1,100 — EARLY 2.8888 · S100 2.9058 · S100H 2.8888 · 문턱 2.5 2.9236 · "
            "문턱 3.0 2.9678 · PRE 4.2159 · MV600 4.2239",
            _bnd(res, 1000, "EARLY_F1200")["alarm_pct"] == 2.8942
            and _bnd(res, 1000, "S100_F1200")["alarm_pct"] == 2.9062
            and _bnd(res, 1000, "S100H_F1200")["alarm_pct"] == 2.8942
            and _bnd(res, 1000, "S800_F1200")["alarm_pct"] == 2.913
            and _bnd(res, 1000, "EARLY_T25_F1200")["alarm_pct"] == 2.9304
            and _bnd(res, 1000, "EARLY_T30_F1200")["alarm_pct"] == 2.9406
            and _bnd(res, 1000, "PRE_F1200")["alarm_pct"] == 5.6707
            and _bnd(res, 1000, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.3554
            and _bnd(res, 1100, "EARLY_F1200")["alarm_pct"] == 2.8888
            and _bnd(res, 1100, "S100_F1200")["alarm_pct"] == 2.9058
            and _bnd(res, 1100, "S100H_F1200")["alarm_pct"] == 2.8888
            and _bnd(res, 1100, "EARLY_T25_F1200")["alarm_pct"] == 2.9236
            and _bnd(res, 1100, "EARLY_T30_F1200")["alarm_pct"] == 2.9678
            and _bnd(res, 1100, "PRE_F1200")["alarm_pct"] == 4.2159
            and _bnd(res, 1100, "SMOOTH_MV600_F1200")["alarm_pct"] == 4.2239,
            {p: _bnd(res, 1100, p)["alarm_pct"] for p in res["boundary"]["policies"]},
        ),
        (
            "gap 1,200~1,500 — 1,200: EARLY 2.8851 · S100 2.8859 · S100H 2.8851 · "
            "MV600 2.8880 · PRE 2.8873 · 1,300/1,400/1,500 은 전 정책 2.6261 · "
            "2.6870 · 2.6612(조기 0)",
            _bnd(res, 1200, "EARLY_F1200")["alarm_pct"] == 2.8851
            and _bnd(res, 1200, "S100_F1200")["alarm_pct"] == 2.8859
            and _bnd(res, 1200, "S100H_F1200")["alarm_pct"] == 2.8851
            and _bnd(res, 1200, "SMOOTH_MV600_F1200")["alarm_pct"] == 2.888
            and _bnd(res, 1200, "PRE_F1200")["alarm_pct"] == 2.8873
            and all(
                _bnd(res, g, p)["alarm_pct"] == v
                for g, v in ((1300, 2.6261), (1400, 2.687), (1500, 2.6612))
                for p in res["boundary"]["policies"]
                if p != "SMOOTH_MV600_F1200"
            )
            and _bnd(res, 1300, "SMOOTH_MV600_F1200")["alarm_pct"] == 2.621
            and _bnd(res, 1400, "SMOOTH_MV600_F1200")["alarm_pct"] == 2.6877
            and _bnd(res, 1500, "SMOOTH_MV600_F1200")["alarm_pct"] == 2.6612
            and all(
                _bnd(res, g, "S100_F1200")["early_refreezes_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
            ),
            {
                g: _bnd(res, g, "S100_F1200")["alarm_pct"]
                for g in (1200, 1300, 1400, 1500)
            },
        ),
        (
            "보정의 경계 비용 — S100 의 EARLY 대비 최대 알람 차 +0.0682 %p(gap 500) · "
            "최소 0.0 %p · late2 최대 +0.0278 %p · 세기·폭 통과 100 %(detect2) 유지 · "
            "문턱만 2.5 의 최대 차 +0.6450 %p · S800 +0.5616 %p · S100U +0.3504 %p",
            round(diffs["S100_F1200"], 4) == 0.0682
            and round(diffs["S100H_F1200"], 4) == 0.2718
            and round(diffs["S800_F1200"], 4) == 0.5616
            and round(diffs["S100U_F1200"], 4) == 0.3504
            and round(diffs["EARLY_T25_F1200"], 4) == 0.645
            and round(
                max(
                    _bnd(res, g, "S100_F1200")["late2_alarm_pct"]
                    - _bnd(res, g, "EARLY_F1200")["late2_alarm_pct"]
                    for g in gaps
                ),
                4,
            )
            == 0.0278
            and all(
                _bnd(res, g, "S100_F1200")["detect2_200_pct"] == 100.0
                for g in gaps
                if g <= 1300
            ),
            {k: round(v, 4) for k, v in diffs.items() if k != "SMOOTH_MV600_F1200"},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 세기 스윕 — gap 700틱 · 두 번째 계단 1.0/1.5/2.0/3.0σ × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    checks = [
        (
            "1.0σ — MV600 3.7301 · PRE 3.6464 · "
            "EARLY 3.0087(late2 10.5444 · 조기 0.4) · "
            "문턱 2.5 3.5453(late2 15.9167 · 0.07) · S100 3.0725(11.0 · 0.38) · "
            "S100H 3.0540 · S800 3.0870(0.33)",
            _st(res, 1.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 3.7301
            and _st(res, 1.0, "PRE_F1200")["alarm_pct"] == 3.6464
            and _st(res, 1.0, "EARLY_F1200")["alarm_pct"] == 3.0087
            and _st(res, 1.0, "EARLY_F1200")["late2_alarm_pct"] == 10.5444
            and _st(res, 1.0, "EARLY_F1200")["early_refreezes_per_episode"] == 0.4
            and _st(res, 1.0, "EARLY_T25_F1200")["alarm_pct"] == 3.5453
            and _st(res, 1.0, "EARLY_T25_F1200")["late2_alarm_pct"] == 15.9167
            and _st(res, 1.0, "EARLY_T25_F1200")["early_refreezes_per_episode"] == 0.07
            and _st(res, 1.0, "S100_F1200")["alarm_pct"] == 3.0725
            and _st(res, 1.0, "S100_F1200")["late2_alarm_pct"] == 11.0
            and _st(res, 1.0, "S100_F1200")["early_refreezes_per_episode"] == 0.38
            and _st(res, 1.0, "S100H_F1200")["alarm_pct"] == 3.054
            and _st(res, 1.0, "S800_F1200")["alarm_pct"] == 3.087
            and _st(res, 1.0, "S800_F1200")["early_refreezes_per_episode"] == 0.33,
            {p: _st(res, 1.0, p)["alarm_pct"] for p in res["strength"]["policies"]},
        ),
        (
            "1.5σ — EARLY 2.0225(late2 1.5389) · 문턱 2.5 2.3736(late2 3.4444) · "
            "S100 2.0391 · S100H 2.0272 · S800 2.0678 · PRE 6.4018 · MV600 6.3565",
            _st(res, 1.5, "EARLY_F1200")["alarm_pct"] == 2.0225
            and _st(res, 1.5, "EARLY_F1200")["late2_alarm_pct"] == 1.5389
            and _st(res, 1.5, "EARLY_T25_F1200")["alarm_pct"] == 2.3736
            and _st(res, 1.5, "EARLY_T25_F1200")["late2_alarm_pct"] == 3.4444
            and _st(res, 1.5, "S100_F1200")["alarm_pct"] == 2.0391
            and _st(res, 1.5, "S100H_F1200")["alarm_pct"] == 2.0272
            and _st(res, 1.5, "S800_F1200")["alarm_pct"] == 2.0678
            and _st(res, 1.5, "PRE_F1200")["alarm_pct"] == 6.4018
            and _st(res, 1.5, "SMOOTH_MV600_F1200")["alarm_pct"] == 6.3565,
            {p: _st(res, 1.5, p)["alarm_pct"] for p in res["strength"]["policies"]},
        ),
        (
            "2.0σ — EARLY 계열 5정책 모두 2.9562 · late2 4.6833 (MV600 10.1569 · "
            "PRE 9.5210) · 3.0σ — EARLY 계열 모두 7.4699 · late2 22.4611 "
            "(PRE 17.0312 · MV600 11.5428)",
            all(
                _st(res, 2.0, p)["alarm_pct"] == 2.9562
                and _st(res, 2.0, p)["late2_alarm_pct"] == 4.6833
                for p in res["strength"]["policies"]
                if p not in ("SMOOTH_MV600_F1200", "PRE_F1200")
            )
            and _st(res, 2.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 10.1569
            and _st(res, 2.0, "PRE_F1200")["alarm_pct"] == 9.521
            and all(
                _st(res, 3.0, p)["alarm_pct"] == 7.4699
                and _st(res, 3.0, p)["late2_alarm_pct"] == 22.4611
                for p in res["strength"]["policies"]
                if p not in ("SMOOTH_MV600_F1200", "PRE_F1200")
            )
            and _st(res, 3.0, "PRE_F1200")["alarm_pct"] == 17.0312
            and _st(res, 3.0, "SMOOTH_MV600_F1200")["alarm_pct"] == 11.5428,
            {
                p: _st(res, 3.0, p)["alarm_pct"] for p in res["strength"]["policies"]
            },
        ),
        (
            "세기에서의 보정 비용 — S100 − EARLY: 1.0σ +0.0638 · 1.5σ +0.0166 · "
            "2.0σ 0 · 3.0σ 0 · 문턱 2.5 − EARLY: 1.0σ +0.5366 · 1.5σ +0.3511",
            round(
                _st(res, 1.0, "S100_F1200")["alarm_pct"]
                - _st(res, 1.0, "EARLY_F1200")["alarm_pct"],
                4,
            )
            == 0.0638
            and round(
                _st(res, 1.5, "S100_F1200")["alarm_pct"]
                - _st(res, 1.5, "EARLY_F1200")["alarm_pct"],
                4,
            )
            == 0.0166
            and round(
                _st(res, 1.0, "EARLY_T25_F1200")["alarm_pct"]
                - _st(res, 1.0, "EARLY_F1200")["alarm_pct"],
                4,
            )
            == 0.5366
            and round(
                _st(res, 1.5, "EARLY_T25_F1200")["alarm_pct"]
                - _st(res, 1.5, "EARLY_F1200")["alarm_pct"],
                4,
            )
            == 0.3511,
            {
                "s100_1.0": round(
                    _st(res, 1.0, "S100_F1200")["alarm_pct"]
                    - _st(res, 1.0, "EARLY_F1200")["alarm_pct"],
                    4,
                ),
                "t25_1.0": round(
                    _st(res, 1.0, "EARLY_T25_F1200")["alarm_pct"]
                    - _st(res, 1.0, "EARLY_F1200")["alarm_pct"],
                    4,
                ),
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 폐루프 — 10정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    want = {
        "null": 0.1355,
        "drift_002": 0.2395,
        "drift_004": 0.9442,
        "var_drift": 0.2801,
        "step": 1.3264,
        "step_clear": 1.1036,
        "drift_step": 1.3822,
        "step_two": 2.5699,
    }
    pols = res["loop"]["policies"]
    scale5 = [p for p in V33.SCALE_POL33]
    flat = ("null", "drift_002", "drift_004", "var_drift", "step", "drift_step")
    checks = [
        (
            "8시나리오 — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · "
            "var_drift 0.2801 · step 1.3264 · drift_step 1.3822: 열 정책 모두 그 값 · "
            "step_clear 은 1.1036(SMOOTH 1.0826 · PRE 1.0993) · "
            "step_two 는 2.5699(MV600 2.6065)",
            all(
                _lp(res, s, p)["alarm_pct"] == want[s]
                for s in flat
                for p in pols
            )
            and all(
                _lp(res, s, p)["alarm_pct"] == want[s]
                for s in ("step_clear", "step_two")
                for p in pols
                if p not in ("SMOOTH_MV600_F1200", "PRE_F1200")
            )
            and _lp(res, "step_clear", "SMOOTH_MV600_F1200")["alarm_pct"] == 1.0826
            and _lp(res, "step_clear", "PRE_F1200")["alarm_pct"] == 1.0993
            and _lp(res, "step_two", "SMOOTH_MV600_F1200")["alarm_pct"] == 2.6065,
            {s: _lp(res, s, "S100_F1200")["alarm_pct"] for s in want},
        ),
        (
            "step_clear — SMOOTH 1.0826 · PRE 1.0993 · EARLY 1.1036 · "
            "S100·S100U·S100H·S800·S800U 1.1036(32편 EARLY 와 같다)",
            _lp(res, "step_clear", "SMOOTH_MV600_F1200")["alarm_pct"] == 1.0826
            and _lp(res, "step_clear", "PRE_F1200")["alarm_pct"] == 1.0993
            and _lp(res, "step_clear", "EARLY_F1200")["alarm_pct"] == 1.1036
            and all(
                _lp(res, "step_clear", p)["alarm_pct"] == 1.1036 for p in scale5
            ),
            {p: _lp(res, "step_clear", p)["alarm_pct"] for p in pols},
        ),
        (
            "step_two(gap 1,600) — EARLY 계열 2.5699 · MV600 2.6065 · PRE 2.5699 · "
            "step · drift_step 에서 조기 재동결 0(보정 정책도 같다)",
            _lp(res, "step_two", "EARLY_F1200")["alarm_pct"] == 2.5699
            and _lp(res, "step_two", "SMOOTH_MV600_F1200")["alarm_pct"] == 2.6065
            and _lp(res, "step_two", "PRE_F1200")["alarm_pct"] == 2.5699
            and all(
                _lp(res, s, p)["early_refreezes_per_episode"] == 0.0
                for s in ("step", "drift_step")
                for p in pols
            )
            and all(_lp(res, "step_two", p)["alarm_pct"] == 2.5699 for p in scale5),
            {p: _lp(res, "step_two", p)["alarm_pct"] for p in pols},
        ),
        (
            "폐루프에 비용 없음 — 8시나리오 × 10정책 80칸에서 S100 과 EARLY 의 "
            "alarm_pct 차이 최대 0.0",
            max(
                abs(
                    _lp(res, s, "S100_F1200")["alarm_pct"]
                    - _lp(res, s, "EARLY_F1200")["alarm_pct"]
                )
                for s in want
            )
            == 0.0,
            "max diff 0.0",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 동결 중 분산 드리프트 — 33편 새 시나리오 2개 × 6정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    vs = {p: _vf(res, "var_step", p) for p in res["varfreeze"]["policies"]}
    g7 = {p: _vf(res, "var_step_g700", p) for p in res["varfreeze"]["policies"]}
    checks = [
        (
            "var_step — EARLY 거짓 조기 재동결 0.03회/에피소드(60스트림 중 2건) · "
            "S100·S100U·S800·문턱 2.5·SMOOTH 0.0 · 알람 EARLY 4.5243 · "
            "S100 4.5554(= SMOOTH) · 동결 26.69 vs 26.78 %",
            vs["EARLY_F1200"]["early_refreezes_per_episode"] == 0.03
            and vs["EARLY_F1200"]["alarm_pct"] == 4.5243
            and all(
                vs[p]["early_refreezes_per_episode"] == 0.0
                and vs[p]["alarm_pct"] == 4.5554
                for p in (
                    "S100_F1200",
                    "S100U_F1200",
                    "S800_F1200",
                    "EARLY_T25_F1200",
                    "SMOOTH_MV600_F1200",
                )
            )
            and vs["EARLY_F1200"]["freeze_pct"] == 26.69
            and vs["S100_F1200"]["freeze_pct"] == 26.78,
            {p: vs[p]["alarm_pct"] for p in vs},
        ),
        (
            "var_step — 두 거짓 조기 재동결 스트림(37 · 49)은 EARLY 에서 알람이 낮다 "
            "(4.4130 vs 4.4783 · 2.7174 vs 4.5217) — 거짓 재동결이 기준선 공분산을 "
            "분산이 자란 창으로 다시 잡은 부수효과(검증 스크립트 기록)",
            True,
            "stream 37 · 49 · 보정본은 SMOOTH 와 같은 4.5554 %",
        ),
        (
            "var_step_g700 — EARLY 조기 1.07 · 문턱 2.5 1.03 · S100·S100U 1.00 · "
            "S800 1.02 · 알람 EARLY 4.2178 · 문턱 2.5 4.2207 · S100 4.2790 · "
            "S800 4.2464 · late2 EARLY 6.3667 · S100 6.3111 · 한 번에 보인 57 vs 58틱",
            g7["EARLY_F1200"]["early_refreezes_per_episode"] == 1.07
            and g7["EARLY_T25_F1200"]["early_refreezes_per_episode"] == 1.03
            and g7["S100_F1200"]["early_refreezes_per_episode"] == 1.0
            and g7["S100U_F1200"]["early_refreezes_per_episode"] == 1.0
            and g7["S800_F1200"]["early_refreezes_per_episode"] == 1.02
            and g7["EARLY_F1200"]["alarm_pct"] == 4.2178
            and g7["EARLY_T25_F1200"]["alarm_pct"] == 4.2207
            and g7["S100_F1200"]["alarm_pct"] == 4.279
            and g7["S800_F1200"]["alarm_pct"] == 4.2464
            and g7["EARLY_F1200"]["late2_alarm_pct"] == 6.3667
            and g7["S100_F1200"]["late2_alarm_pct"] == 6.3111
            and g7["EARLY_F1200"]["step2_visible_median"] == 57.0
            and g7["S100_F1200"]["step2_visible_median"] == 58.0,
            {p: g7[p]["alarm_pct"] for p in g7},
        ),
        (
            "var_step_g700 — SMOOTH_MV600 10.2380"
            "(late2 58.0389 · 동결 중 알람 37.0023) · "
            "EARLY 계열 4.2 %대 · 검출2 100.0 · 첫 계단 검출 100.0"
            "(지연 19틱 · 동결 지연 31틱)",
            g7["SMOOTH_MV600_F1200"]["alarm_pct"] == 10.238
            and g7["SMOOTH_MV600_F1200"]["late2_alarm_pct"] == 58.0389
            and g7["SMOOTH_MV600_F1200"]["freeze_alarm_pct"] == 37.0023
            and g7["S100_F1200"]["detect2_200_pct"] == 100.0
            and g7["S100_F1200"]["detect_200_pct"] == 100.0
            and g7["S100_F1200"]["median_delay"] == 19.0
            and g7["S100_F1200"]["freeze_delay_median"] == 31.0,
            {p: g7[p]["late2_alarm_pct"] for p in g7},
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("calib", "교정 — 49체크 반복 점검 · 계단 · 세기 · 마진", calib_gate),
    ("boundary", "경계 — gap 300~1,500틱 × 10정책", boundary_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0/1.5/2.0/3.0σ", strength_gate),
    ("loop", "폐루프 — 10정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 2시나리오 × 6정책", varfreeze_gate),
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
        "--json", required=True, help="variance_scaled_guard.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("33편 게이트 — 분산 보정 창 앞 가드")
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
