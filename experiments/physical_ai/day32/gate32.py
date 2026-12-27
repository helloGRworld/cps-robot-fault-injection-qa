"""32편 게이트 — 조기 창 앞 가드를 한 화면에.

· setup    — 환경 · 31편 상수 그대로 · 새 상수(마진 100 · 최소 나이 100 · qcl 100 ·
             문턱 2.0/2.5/3.0 · gap 300~1,500 13개 · 교정 200스트림 × 49체크)
· calib    — 25틱 간격 49번 반복 점검: 정상·δ0.002·δ0.004 오탐 0 % · 분산 드리프트
             49체크 누적 10.5 %(TH 2.0) → 1.5 %(2.5) → 0.0 %(3.0) · 계단 gap 300~1000
             검출 100 % · 지연 중앙 25틱 · 세기 1.0σ 36.5 % · 1.5σ 99.0 % ·
             마진 0~200 0 %
· boundary — gap 300~1,500: gap 700 PRE 9.5210 → EARLY 2.9562 % ·
             late2 51.3389 → 4.6833 ·
             한 번에 보인 시간 532 → 63틱 · 겹침 1,100 도 4.2159 → 2.8888 ·
             창 뒤는 그대로
· strength — gap 700 세기 1.0/1.5/2.0/3.0σ: 조기 가드가 약한 계단도 조기에 보인다
· loop     — 10정책 × 8시나리오: 7시나리오에서 SMOOTH 와 같다 · step_clear qcl 문의 가격
             (NOQCL 2.1543 vs EARLY 1.1036)

  python3 experiments/physical_ai/day32/gate32.py --json <run.json>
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
    from experiments.physical_ai.day32 import early_prewindow_guard as E32
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day32 import (  # type: ignore
        early_prewindow_guard as E32,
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

    z = E32.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, E32.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(E32.D25.d2_with_true_cov(z).mean()), 6),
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
            "31편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · "
            "블록 10틱×80 · "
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
            "새 상수 — EARLY_MARGIN 100 · EARLY_MIN 100 · 문턱 2.0/2.5/3.0 · "
            "마진 0/50/100/200 · gap 300~1,500(13) · 세기 1.0/1.5/2.0/3.0σ · "
            "세기 gap 700 · 교정 200스트림 × 49체크(25틱 · 1,000~2,200) · "
            "교정 gap 300~1,000(8) · amp gap 700 · 첫 계단 1,600 · 동결 지연 31 · "
            "마진 끝 2,360 · 경계·루프 10정책 · 세기 4정책",
            c["early_margin"] == 100
            and c["early_min"] == 100
            and c["early_ths"] == [2.0, 2.5, 3.0]
            and c["early_margins"] == [0, 50, 100, 200]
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
            and len(c["boundary_pol"]) == 10
            and c["loop_pol"] == c["boundary_pol"]
            and c["strength_pol"]
            == ["SMOOTH_MV600_F1200", "PRE_F1200", "EARLY_F1200", "EARLY_MV600_F1200"],
            f"margin {c['early_margin']} · gap {c['pre_gaps'][0]}~"
            f"{c['pre_gaps'][-1]} · cal {c['cal_n']}x{c['cal_checks']}",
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
            "경계 35,880,000틱(10정책×13gap) · 세기 4,416,000틱(4정책×4세기) · "
            "폐루프 22,080,000틱(10정책×8시나리오)",
            smp["calibration_streams"] == 3400
            and smp["calibration_checks"] == 166600
            and smp["boundary_ticks"] == 35880000
            and smp["strength_ticks"] == 4416000
            and smp["loop_ticks"] == 22080000
            and s["sizes"]["n_cal"] == 200
            and s["sizes"]["n_cal_checks"] == 49
            and s["sizes"]["n_cal_gaps"] == 8
            and s["sizes"]["n_cal_amps"] == 4
            and s["sizes"]["n_boundary_gaps"] == 13
            and s["sizes"]["n_boundary_policies"] == 10
            and s["sizes"]["n_strength_amps"] == 4
            and s["sizes"]["n_strength_policies"] == 4
            and s["sizes"]["n_loop_policies"] == 10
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
# B. 교정 — 25틱 간격 49번 반복 점검의 오탐 예산 · 검출 지연 · 마진
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    cal = res["calibration"]
    f = cal["false"]
    steps = cal["steps"]
    amps = cal["amps"]
    margin = cal["margin"]
    checks = [
        (
            "정상 200스트림 × 49체크 — 체크당 오탐 0.00 %(TH 2.0/2.5/3.0) · "
            "스트림별 최대 T_pre q50 0.918 · q95 1.299 · max 1.917 · "
            "한 번이라도 켜진 스트림 0.0 %",
            f["null"]["per_check_pct"]["2.0"] == 0.0
            and f["null"]["per_check_pct"]["2.5"] == 0.0
            and f["null"]["per_check_pct"]["3.0"] == 0.0
            and f["null"]["max_tpre"]["q50"] == 0.918
            and f["null"]["max_tpre"]["q95"] == 1.299
            and f["null"]["max_tpre"]["max"] == 1.917
            and f["null"]["any_rule_pct"]["2.0"]["100"] == 0.0,
            f["null"],
        ),
        (
            "선형 드리프트에 조용 — δ0.002 체크당 0.00 % · max q50 0.920 · "
            "q95 1.269 · max 1.913 · δ0.004 q50 0.913 · q95 1.289 · max 1.677 · "
            "49체크 누적 0.0 %",
            f["drift_002"]["per_check_pct"]["2.0"] == 0.0
            and f["drift_002"]["max_tpre"]["q50"] == 0.92
            and f["drift_002"]["max_tpre"]["q95"] == 1.269
            and f["drift_002"]["max_tpre"]["max"] == 1.913
            and f["drift_004"]["max_tpre"]["q50"] == 0.913
            and f["drift_004"]["max_tpre"]["q95"] == 1.289
            and f["drift_004"]["max_tpre"]["max"] == 1.677
            and f["drift_002"]["any_rule_pct"]["2.0"]["100"] == 0.0
            and f["drift_004"]["any_rule_pct"]["2.0"]["100"] == 0.0,
            {"d002": f["drift_002"]["max_tpre"], "d004": f["drift_004"]["max_tpre"]},
        ),
        (
            "분산 드리프트 1→1.5 배 — 체크당 0.21 %(TH 2.0) · 0.03 %(2.5) · "
            "0.0 %(3.0) · "
            "max q50 1.475 · q95 2.251 · max 2.747 · 49체크 누적 10.5 %(2.0) → "
            "1.5 %(2.5) → 0.0 %(3.0) — 반복 점검이 누적하는 유일한 누수",
            f["var_drift"]["per_check_pct"]["2.0"] == 0.21
            and f["var_drift"]["per_check_pct"]["2.5"] == 0.03
            and f["var_drift"]["per_check_pct"]["3.0"] == 0.0
            and f["var_drift"]["max_tpre"]["q50"] == 1.475
            and f["var_drift"]["max_tpre"]["q95"] == 2.251
            and f["var_drift"]["max_tpre"]["max"] == 2.747
            and f["var_drift"]["any_rule_pct"]["2.0"]["100"] == 10.5
            and f["var_drift"]["any_rule_pct"]["2.5"]["100"] == 1.5
            and f["var_drift"]["any_rule_pct"]["3.0"]["100"] == 0.0,
            f["var_drift"]["any_rule_pct"],
        ),
        (
            "계단 gap 300~1,000(+2σ) — 8개 모두 200틱 내 검출 100.0 % · 전체 100.0 % · "
            "지연 중앙 25틱 · q90 50틱 · 계단 전 오탐 0.0 %(TH 2.0) · "
            "TH 2.5/3.0 지연 중앙 50틱",
            len(steps) == 8
            and all(
                v["2.0"]["detect_200_pct"] == 100.0
                and v["2.0"]["detect_all_pct"] == 100.0
                and v["2.0"]["delay_median"] == 25.0
                and v["2.0"]["delay_q90"] == 50.0
                and v["2.0"]["hit_before_step_pct"] == 0.0
                for v in steps.values()
            )
            and all(
                v["2.5"]["delay_median"] == 50.0 and v["3.0"]["delay_median"] == 50.0
                for v in steps.values()
            ),
            {
                k: (v["2.0"]["delay_median"], v["2.0"]["detect_200_pct"])
                for k, v in steps.items()
            },
        ),
        (
            "세기(gap 700) — 1.0σ 36.5 %(200틱) · 42.0 %(400틱) · "
            "44.0 %(전체, 지연 50) · "
            "1.5σ 99.0 · 99.5 · 99.5(50) · 2.0σ 100.0 · 100.0 · 100.0(25) · "
            "3.0σ 100.0 · 100.0 · 100.0(25)",
            amps["1.0"]["detect_200_pct"] == 36.5
            and amps["1.0"]["detect_400_pct"] == 42.0
            and amps["1.0"]["detect_all_pct"] == 44.0
            and amps["1.0"]["delay_median"] == 50.0
            and amps["1.5"]["detect_200_pct"] == 99.0
            and amps["1.5"]["detect_400_pct"] == 99.5
            and amps["1.5"]["detect_all_pct"] == 99.5
            and amps["1.5"]["delay_median"] == 50.0
            and amps["2.0"]["detect_200_pct"] == 100.0
            and amps["2.0"]["detect_all_pct"] == 100.0
            and amps["2.0"]["delay_median"] == 25.0
            and amps["3.0"]["detect_200_pct"] == 100.0
            and amps["3.0"]["detect_all_pct"] == 100.0
            and amps["3.0"]["delay_median"] == 25.0,
            amps,
        ),
        (
            "마진 스윕 — 첫 계단(+2σ, 1,600틱)이 동결 시작(1,631틱) 뒤 창에 남은 "
            "27체크에서 마진 0/50/100/200 모두 재점화 0.0 %(TH 2.0/2.5/3.0) — "
            "오프라인 교정만으로는 마진의 값이 안 보인다(폐루프 step_clear 가 답한다)",
            all(
                margin[th][m] == 0.0
                for th in ("2.0", "2.5", "3.0")
                for m in ("0", "50", "100", "200")
            ),
            margin,
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 경계 — gap 300~1,500틱 × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    def B(gap: int, pol: str) -> dict[str, Any]:
        return _bnd(res, gap, pol)

    sm = "SMOOTH_SPLIT_F1200"
    mv = "SMOOTH_MV600_F1200"
    pre = "PRE_F1200"
    ear = "EARLY_F1200"
    t25 = "EARLY_T25_F1200"
    t30 = "EARLY_T30_F1200"
    checks = [
        (
            "gap 700틱(창 앞 — 31편 최악) — PRE 9.5210 % → EARLY 2.9562 % · "
            "late2 51.3389 → 4.6833 % · 조기 재동결 1.0회 · 한 번에 보인 시간 63.0틱"
            "(PRE 532.0) · 동결 중 알람 18.0615 → 6.7622 %(2.67배) · 동결 몫 52.13 → "
            "42.09 % · 평균 동결 1159.3 → 1128.5틱 · 유예 0.0 · 검출2 100.0 % · "
            "SMOOTH 8.4109 · MV600 10.1569",
            B(700, pre)["alarm_pct"] == 9.521
            and B(700, ear)["alarm_pct"] == 2.9562
            and B(700, ear)["late2_alarm_pct"] == 4.6833
            and B(700, pre)["late2_alarm_pct"] == 51.3389
            and B(700, ear)["early_refreezes_per_episode"] == 1.0
            and B(700, ear)["early_after_steps_pct"] == 100.0
            and B(700, ear)["early_delay2_median"] == 63.0
            and B(700, ear)["step2_visible_median"] == 63.0
            and B(700, pre)["step2_visible_median"] == 532.0
            and B(700, pre)["freeze_alarm_pct"] == 18.0615
            and B(700, ear)["freeze_alarm_pct"] == 6.7622
            and B(700, pre)["freeze_pct"] == 52.13
            and B(700, ear)["freeze_pct"] == 42.09
            and B(700, pre)["mean_freeze_len"] == 1159.3
            and B(700, ear)["mean_freeze_len"] == 1128.5
            and B(700, ear)["defer_checks_per_episode"] == 0.0
            and B(700, ear)["detect2_200_pct"] == 100.0
            and B(700, sm)["alarm_pct"] == 8.4109
            and B(700, mv)["alarm_pct"] == 10.1569,
            {
                p: (
                    B(700, p)["alarm_pct"],
                    B(700, p)["late2_alarm_pct"],
                    B(700, p)["freeze_alarm_pct"],
                )
                for p in (sm, mv, pre, ear)
            },
        ),
        (
            "gap 700 문 — 개선 폭 MV600 대비 7.2007 %p(10.1569 → 2.9562) · "
            "PRE 대비 6.5648 %p · 동결 중 알람은 PRE 의 1/2.67 · "
            "늦게 보인 시간(late2)은 PRE 의 1/10 이하(51.3389 → 4.6833 · 10.96배)",
            round(B(700, mv)["alarm_pct"] - B(700, ear)["alarm_pct"], 4) == 7.2007
            and round(B(700, pre)["alarm_pct"] - B(700, ear)["alarm_pct"], 4) == 6.5648
            and round(
                B(700, pre)["freeze_alarm_pct"] / B(700, ear)["freeze_alarm_pct"], 2
            )
            == 2.67
            and B(700, ear)["late2_alarm_pct"] * 10 <= B(700, pre)["late2_alarm_pct"],
            {
                "mv-ear": round(B(700, mv)["alarm_pct"] - B(700, ear)["alarm_pct"], 4),
                "pre-ear": round(
                    B(700, pre)["alarm_pct"] - B(700, ear)["alarm_pct"], 4
                ),
            },
        ),
        (
            "gap 600틱 — SMOOTH 5.1779 · MV600 8.0786 · PRE 6.2246 → EARLY 3.6315 % · "
            "late2 21.3667 → 5.4333 % · 조기 1.0회 · 한 번에 보인 시간 631.5 → 108.0틱",
            B(600, sm)["alarm_pct"] == 5.1779
            and B(600, mv)["alarm_pct"] == 8.0786
            and B(600, pre)["alarm_pct"] == 6.2246
            and B(600, ear)["alarm_pct"] == 3.6315
            and B(600, pre)["late2_alarm_pct"] == 21.3667
            and B(600, ear)["late2_alarm_pct"] == 5.4333
            and B(600, ear)["early_refreezes_per_episode"] == 1.0
            and B(600, pre)["step2_visible_median"] == 631.5
            and B(600, ear)["step2_visible_median"] == 108.0,
            {
                p: (B(600, p)["alarm_pct"], B(600, p)["late2_alarm_pct"])
                for p in (sm, mv, pre, ear)
            },
        ),
        (
            "gap 800틱 — PRE 8.0572 → EARLY 2.7279 % · late2 30.6389 → 4.9611 % · "
            "조기 1.0회 · 한 번에 보인 시간 432.0 → 36.0틱 "
            "(SMOOTH 6.8721 · MV600 8.0239)",
            B(800, pre)["alarm_pct"] == 8.0572
            and B(800, ear)["alarm_pct"] == 2.7279
            and B(800, pre)["late2_alarm_pct"] == 30.6389
            and B(800, ear)["late2_alarm_pct"] == 4.9611
            and B(800, ear)["early_refreezes_per_episode"] == 1.0
            and B(800, pre)["step2_visible_median"] == 432.0
            and B(800, ear)["step2_visible_median"] == 36.0
            and B(800, sm)["alarm_pct"] == 6.8721
            and B(800, mv)["alarm_pct"] == 8.0239,
            {
                p: (B(800, p)["alarm_pct"], B(800, p)["late2_alarm_pct"])
                for p in (sm, mv, pre, ear)
            },
        ),
        (
            "gap 900틱 — PRE 7.1138 → EARLY 2.8134 % · late2 10.4833 → 4.1889 % · "
            "조기 1.02회 · 한 번에 보인 시간 327.0 → 36.0틱 "
            "(MV600 10.9859 · SMOOTH 6.0120)",
            B(900, pre)["alarm_pct"] == 7.1138
            and B(900, ear)["alarm_pct"] == 2.8134
            and B(900, pre)["late2_alarm_pct"] == 10.4833
            and B(900, ear)["late2_alarm_pct"] == 4.1889
            and B(900, ear)["early_refreezes_per_episode"] == 1.02
            and B(900, pre)["step2_visible_median"] == 327.0
            and B(900, ear)["step2_visible_median"] == 36.0
            and B(900, mv)["alarm_pct"] == 10.9859
            and B(900, sm)["alarm_pct"] == 6.012,
            {
                p: (B(900, p)["alarm_pct"], B(900, p)["late2_alarm_pct"])
                for p in (sm, mv, pre, ear)
            },
        ),
        (
            "gap 1,000틱 — PRE 5.6707 → EARLY 2.8942 % · 조기 1.0회 · "
            "한 번에 보인 시간 234.0 → 39.0틱 · "
            "late2 4.2944 → 4.4167 %(기준선이 계단 전에 서므로 조금 오른다) · "
            "SMOOTH 4.5565 · MV600 10.3554",
            B(1000, pre)["alarm_pct"] == 5.6707
            and B(1000, ear)["alarm_pct"] == 2.8942
            and B(1000, ear)["early_refreezes_per_episode"] == 1.0
            and B(1000, pre)["step2_visible_median"] == 234.0
            and B(1000, ear)["step2_visible_median"] == 39.0
            and B(1000, pre)["late2_alarm_pct"] == 4.2944
            and B(1000, ear)["late2_alarm_pct"] == 4.4167
            and B(1000, sm)["alarm_pct"] == 4.5565
            and B(1000, mv)["alarm_pct"] == 10.3554,
            {
                p: (B(1000, p)["alarm_pct"], B(1000, p)["late2_alarm_pct"])
                for p in (sm, mv, pre, ear)
            },
        ),
        (
            "gap 1,100틱(겹침) — 31편은 SMOOTH = PRE 4.2159 였다"
            "(분할 가드가 수명 만료에) · "
            "EARLY 2.8888 %(조기 1.0회 · 한 번에 보인 시간 125.0 → 39.0틱 · "
            "late2 4.2389) — 수명을 기다리지 않아 겹침에서도 1.33 %p 더 번다",
            B(1100, sm)["alarm_pct"] == 4.2159
            and B(1100, pre)["alarm_pct"] == 4.2159
            and B(1100, ear)["alarm_pct"] == 2.8888
            and B(1100, ear)["early_refreezes_per_episode"] == 1.0
            and B(1100, pre)["step2_visible_median"] == 125.0
            and B(1100, ear)["step2_visible_median"] == 39.0
            and B(1100, ear)["late2_alarm_pct"] == 4.2389,
            {
                p: (B(1100, p)["alarm_pct"], B(1100, p)["step2_visible_median"])
                for p in (sm, pre, ear)
            },
        ),
        (
            "gap 300/400/500틱(31편은 창 밖) — SMOOTH 3.8649 / 5.9812 / 7.8464 · "
            "PRE 3.8649 / 5.9812 / 8.6862 → EARLY 3.7587 / 4.3746 / 5.9054 % · "
            "조기 1.07 / 0.88 / 0.93회 · MV600 4.9460 / 7.8159 / 10.4920",
            B(300, sm)["alarm_pct"] == 3.8649
            and B(400, sm)["alarm_pct"] == 5.9812
            and B(500, sm)["alarm_pct"] == 7.8464
            and B(300, pre)["alarm_pct"] == 3.8649
            and B(400, pre)["alarm_pct"] == 5.9812
            and B(500, pre)["alarm_pct"] == 8.6862
            and B(300, ear)["alarm_pct"] == 3.7587
            and B(400, ear)["alarm_pct"] == 4.3746
            and B(500, ear)["alarm_pct"] == 5.9054
            and B(300, ear)["early_refreezes_per_episode"] == 1.07
            and B(400, ear)["early_refreezes_per_episode"] == 0.88
            and B(500, ear)["early_refreezes_per_episode"] == 0.93
            and B(300, mv)["alarm_pct"] == 4.946
            and B(400, mv)["alarm_pct"] == 7.8159
            and B(500, mv)["alarm_pct"] == 10.492,
            {g: B(g, ear)["alarm_pct"] for g in (300, 400, 500)},
        ),
        (
            "gap 1,200틱(겹침 끝) — SMOOTH = PRE 2.8873 → EARLY 2.8851 %(조기 0.75회 · "
            "분할 0.08회) — 수명 만료(1,200) 전에 계단이 오면 조기 가드가 먼저 잡는다",
            B(1200, sm)["alarm_pct"] == 2.8873
            and B(1200, pre)["alarm_pct"] == 2.8873
            and B(1200, ear)["alarm_pct"] == 2.8851
            and B(1200, ear)["early_refreezes_per_episode"] == 0.75
            and B(1200, ear)["split_refreezes_per_episode"] == 0.08,
            {
                "alarm": B(1200, ear)["alarm_pct"],
                "early": B(1200, ear)["early_refreezes_per_episode"],
                "split": B(1200, ear)["split_refreezes_per_episode"],
            },
        ),
        (
            "gap 1,300/1,400/1,500틱(창 뒤) — EARLY = SMOOTH 정확히 같다"
            "(2.6261 / 2.6870 / "
            "2.6612 · 조기 0 · 분할 0) — 두 번째 계단이 첫 수명(1,200) 뒤라 "
            "조기 가드가 한 번도 안 켜진다",
            all(
                B(g, ear)["alarm_pct"] == B(g, sm)["alarm_pct"]
                and B(g, ear)["early_refreezes_per_episode"] == 0.0
                and B(g, ear)["split_refreezes_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
            )
            and B(1300, ear)["alarm_pct"] == 2.6261
            and B(1400, ear)["alarm_pct"] == 2.687
            and B(1500, ear)["alarm_pct"] == 2.6612,
            {g: B(g, ear)["alarm_pct"] for g in (1300, 1400, 1500)},
        ),
        (
            "31편 기록 재현 — SMOOTH gap 600~1,500: 5.1779 · 8.4109 · 6.8721 · "
            "6.0120 · "
            "4.5565 · 4.2159 · 2.8873 · 2.6261 · 2.6870 · 2.6612 · MV600 gap 1,000 "
            "10.3554(late2 64.65 · 한 번에 643.0 · 동결 중 28.9268 · "
            "평균 1532.9 · 유예 16.18) · "
            "PRE gap 1,000 5.6707(late2 4.2944 · 동결 중 10.6678 · 평균 1163.3)",
            [
                B(g, sm)["alarm_pct"]
                for g in range(600, 1600, 100)
            ]
            == [
                5.1779, 8.4109, 6.8721, 6.012, 4.5565,
                4.2159, 2.8873, 2.6261, 2.687, 2.6612,
            ]
            and B(1000, mv)["alarm_pct"] == 10.3554
            and B(1000, mv)["late2_alarm_pct"] == 64.65
            and B(1000, mv)["step2_visible_median"] == 643.0
            and B(1000, mv)["freeze_alarm_pct"] == 28.9268
            and B(1000, mv)["mean_freeze_len"] == 1532.9
            and B(1000, mv)["defer_checks_per_episode"] == 16.18
            and B(1000, pre)["alarm_pct"] == 5.6707
            and B(1000, pre)["late2_alarm_pct"] == 4.2944
            and B(1000, pre)["freeze_alarm_pct"] == 10.6678
            and B(1000, pre)["mean_freeze_len"] == 1163.3,
            {
                "sm600": B(600, sm)["alarm_pct"],
                "mv1000": B(1000, mv)["alarm_pct"],
                "pre1000": B(1000, pre)["alarm_pct"],
            },
        ),
        (
            "문턱 2.5/3.0 은 경계 600~1,100 에서 2.0 과 사실상 같다"
            "(600: 3.5221 · 3.5710 · "
            "700: 2.9562 · 2.9601 · 1,000: 2.9304 · 2.9406 · 1,100: 2.9236 · 2.9678) · "
            "좁은 gap(300/400/500)에서만 손해(400: 5.0196 · 5.6167 vs 4.3746)",
            B(600, t25)["alarm_pct"] == 3.5221
            and B(600, t30)["alarm_pct"] == 3.571
            and B(700, t25)["alarm_pct"] == 2.9562
            and B(700, t30)["alarm_pct"] == 2.9601
            and B(1000, t25)["alarm_pct"] == 2.9304
            and B(1000, t30)["alarm_pct"] == 2.9406
            and B(1100, t25)["alarm_pct"] == 2.9236
            and B(1100, t30)["alarm_pct"] == 2.9678
            and B(400, t25)["alarm_pct"] == 5.0196
            and B(400, t30)["alarm_pct"] == 5.6167
            and B(300, t25)["alarm_pct"] == 3.9127
            and B(300, t30)["alarm_pct"] == 4.1257
            and B(500, t30)["alarm_pct"] == 6.3725,
            {
                g: (
                    B(g, ear)["alarm_pct"],
                    B(g, t25)["alarm_pct"],
                    B(g, t30)["alarm_pct"],
                )
                for g in (300, 400, 500, 600, 700, 1000, 1100)
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 세기 스윕 — gap 700틱 · 두 번째 계단 1.0/1.5/2.0/3.0σ
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    def S(amp: float, pol: str) -> dict[str, Any]:
        return _st(res, amp, pol)

    sm = "SMOOTH_MV600_F1200"
    pre = "PRE_F1200"
    ear = "EARLY_F1200"
    emv = "EARLY_MV600_F1200"
    b0 = _bnd(res, 700, ear)
    checks = [
        (
            "세기 2.0σ = 경계 gap 700틱 과 같은 스트림 · 같은 값 — MV600 10.1569 · "
            "PRE 9.5210 · EARLY 2.9562 · EARLY_MV600 2.9580 % · late2 4.6833 · "
            "조기 1.0회 · 지연 63.0틱",
            S(2.0, sm)["alarm_pct"] == 10.1569
            and S(2.0, pre)["alarm_pct"] == 9.521
            and S(2.0, ear)["alarm_pct"] == 2.9562 == b0["alarm_pct"]
            and S(2.0, emv)["alarm_pct"] == 2.958
            and S(2.0, ear)["late2_alarm_pct"] == 4.6833
            and S(2.0, ear)["early_refreezes_per_episode"] == 1.0
            and S(2.0, ear)["early_delay2_median"] == 63.0,
            {p: S(2.0, p)["alarm_pct"] for p in (sm, pre, ear, emv)},
        ),
        (
            "1.5σ — EARLY 2.0225 %(late2 1.5389 · 조기 1.0회 · 지연 74.0) vs "
            "PRE 6.4018(34.9278 · 수명 만료 창 앞 0.98) vs MV600 6.3565(35.0889) — "
            "PRE 는 수명을 기다리는 동안 35 %/틱을 낸다",
            S(1.5, ear)["alarm_pct"] == 2.0225
            and S(1.5, ear)["late2_alarm_pct"] == 1.5389
            and S(1.5, ear)["early_refreezes_per_episode"] == 1.0
            and S(1.5, ear)["early_delay2_median"] == 74.0
            and S(1.5, pre)["alarm_pct"] == 6.4018
            and S(1.5, pre)["late2_alarm_pct"] == 34.9278
            and S(1.5, pre)["pre_refreezes_per_episode"] == 0.98
            and S(1.5, sm)["alarm_pct"] == 6.3565
            and S(1.5, sm)["late2_alarm_pct"] == 35.0889,
            {
                p: (S(1.5, p)["alarm_pct"], S(1.5, p)["late2_alarm_pct"])
                for p in (sm, pre, ear)
            },
        ),
        (
            "1.0σ(약한 계단) — EARLY 3.0087 %(late2 10.5444 · 조기 0.4회 · "
            "40.0 % 스트림 · "
            "지연 140.5) vs PRE 3.6464(16.9889 · 0.13회) vs MV600 3.7301(17.1222 · "
            "유예 2.8) · EARLY_MV600 3.1221(유예 2.8) — 반복 점검이 약한 계단 검출을 "
            "19.33 % → 44.0 % 로 올린다",
            S(1.0, ear)["alarm_pct"] == 3.0087
            and S(1.0, ear)["late2_alarm_pct"] == 10.5444
            and S(1.0, ear)["early_refreezes_per_episode"] == 0.4
            and S(1.0, ear)["early_after_steps_pct"] == 40.0
            and S(1.0, ear)["early_delay2_median"] == 140.5
            and S(1.0, pre)["alarm_pct"] == 3.6464
            and S(1.0, pre)["late2_alarm_pct"] == 16.9889
            and S(1.0, pre)["pre_refreezes_per_episode"] == 0.13
            and S(1.0, sm)["alarm_pct"] == 3.7301
            and S(1.0, sm)["late2_alarm_pct"] == 17.1222
            and S(1.0, sm)["defer_checks_per_episode"] == 2.8
            and S(1.0, emv)["alarm_pct"] == 3.1221
            and S(1.0, emv)["defer_checks_per_episode"] == 2.8,
            {
                p: (S(1.0, p)["alarm_pct"], S(1.0, p)["late2_alarm_pct"])
                for p in (sm, pre, ear, emv)
            },
        ),
        (
            "3.0σ — EARLY 7.4699 %(late2 22.4611 · 조기 1.0회 · 지연 43.0) vs "
            "PRE 17.0312(76.0722) vs MV600 11.5428(70.9556) — PRE 는 계단 전 기준선이 "
            "3σ 아래라 76 %/틱, 조기 가드는 바로 재동결해 PRE 의 1/2.3",
            S(3.0, ear)["alarm_pct"] == 7.4699
            and S(3.0, ear)["late2_alarm_pct"] == 22.4611
            and S(3.0, ear)["early_refreezes_per_episode"] == 1.0
            and S(3.0, ear)["early_delay2_median"] == 43.0
            and S(3.0, pre)["alarm_pct"] == 17.0312
            and S(3.0, pre)["late2_alarm_pct"] == 76.0722
            and S(3.0, sm)["alarm_pct"] == 11.5428
            and S(3.0, sm)["late2_alarm_pct"] == 70.9556,
            {
                p: (S(3.0, p)["alarm_pct"], S(3.0, p)["late2_alarm_pct"])
                for p in (sm, pre, ear)
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 폐루프 — 10정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen: str, pol: str) -> dict[str, Any]:
        return _lp(res, scen, pol)

    pols = list(res["loop"]["policies"])
    sm = "SMOOTH_SPLIT_F1200"
    mv = "SMOOTH_MV600_F1200"
    pre = "PRE_F1200"
    ear = "EARLY_F1200"
    noq = "EARLY_NOQCL_F1200"
    m0 = "EARLY_M0_F1200"
    t25 = "EARLY_T25_F1200"
    t30 = "EARLY_T30_F1200"
    emv = "EARLY_MV600_F1200"
    checks = [
        (
            "정상(null) — 10정책 모두 0.1355 % · 동결 0.23 % · 조기 재동결 0 · "
            "유예 0 — 반복 점검이 정상 스트림에서 한 번도 안 켜진다",
            all(L("null", p)["alarm_pct"] == 0.1355 for p in pols)
            and all(L("null", p)["early_refreezes_per_episode"] == 0.0 for p in pols)
            and L("null", ear)["freeze_pct"] == 0.23,
            {p: L("null", p)["alarm_pct"] for p in (sm, mv, pre, ear, t25, t30)},
        ),
        (
            "드리프트 — δ0.002 0.2395 · δ0.004 0.9442 · 분산 드리프트 0.2801 이 "
            "10정책 모두 같다 · 조기 재동결 0 — 49체크 누적 누수(분산 10.5 %)가 "
            "폐루프 동결 노출(0.56 %)에서는 안 드러난다",
            all(L("drift_002", p)["alarm_pct"] == 0.2395 for p in pols)
            and all(L("drift_004", p)["alarm_pct"] == 0.9442 for p in pols)
            and all(L("var_drift", p)["alarm_pct"] == 0.2801 for p in pols)
            and all(
                L(s, p)["early_refreezes_per_episode"] == 0.0
                for s in ("drift_002", "drift_004", "var_drift")
                for p in pols
            ),
            {
                s: L(s, ear)["alarm_pct"]
                for s in ("drift_002", "drift_004", "var_drift")
            },
        ),
        (
            "순수 계단 +2σ — 10정책 모두 1.3264 % · 조기 재동결 0 · late 4.5667 · "
            "검출 100.0 · 동결 중 알람 4.6137 — 동결을 부른 첫 계단은 조기 가드가 "
            "다시 잡지 않는다(cp ≥ freeze_start + 100)",
            all(L("step", p)["alarm_pct"] == 1.3264 for p in pols)
            and all(L("step", p)["early_refreezes_per_episode"] == 0.0 for p in pols)
            and L("step", ear)["late_alarm_pct"] == 4.5667
            and L("step", ear)["detect_200_pct"] == 100.0
            and L("step", ear)["freeze_alarm_pct"] == 4.6137,
            {p: L("step", p)["alarm_pct"] for p in (sm, pre, ear, noq, m0)},
        ),
        (
            "드리프트 위 계단 — 10정책 모두 1.3822 % · 조기 재동결 0 · 동결 중 알람 "
            "4.3403 · 검출 96.67 — 넓힌 창의 절편 이동 증거는 드리프트를 먹지 않는다",
            all(L("drift_step", p)["alarm_pct"] == 1.3822 for p in pols)
            and all(
                L("drift_step", p)["early_refreezes_per_episode"] == 0.0 for p in pols
            )
            and L("drift_step", ear)["freeze_alarm_pct"] == 4.3403
            and L("drift_step", ear)["detect_200_pct"] == 96.67,
            {p: L("drift_step", p)["alarm_pct"] for p in (sm, pre, ear, noq, m0)},
        ),
        (
            "step_two(gap 1,600틱) — SMOOTH = PRE = EARLY 2.5699 %(조기 0) · "
            "EARLY_NOQCL 2.5699 · EARLY_M0 2.5732(조기 0.05회) · EARLY_MV600 2.6065"
            "(조기 0.03 · 유예 0.65) — 창 뒤 계단은 종전 그대로",
            L("step_two", sm)["alarm_pct"] == 2.5699
            and L("step_two", pre)["alarm_pct"] == 2.5699
            and L("step_two", ear)["alarm_pct"] == 2.5699
            and L("step_two", ear)["early_refreezes_per_episode"] == 0.0
            and L("step_two", noq)["alarm_pct"] == 2.5699
            and L("step_two", m0)["alarm_pct"] == 2.5732
            and L("step_two", m0)["early_refreezes_per_episode"] == 0.05
            and L("step_two", emv)["alarm_pct"] == 2.6065
            and L("step_two", emv)["early_refreezes_per_episode"] == 0.03
            and L("step_two", emv)["defer_checks_per_episode"] == 0.65,
            {p: L("step_two", p)["alarm_pct"] for p in (sm, pre, ear, noq, m0, emv)},
        ),
        (
            "step_clear — SMOOTH 1.0685 · MV600 1.0826 · PRE 1.0993 · EARLY 1.1036 %"
            "(조기 0.02회 · pre 0.05 · 동결 20.58 · 유예 0) · "
            "EARLY_M0 1.1022(조기 0.08) — "
            "해제 계단 꼬리는 31편과 같은 수준"
            "(가격 +0.0351 %p vs SMOOTH · +0.0043 vs PRE) · "
            "마진 100 이 조기 재점화를 0.08 → 0.02 로 줄인다",
            L("step_clear", sm)["alarm_pct"] == 1.0685
            and L("step_clear", mv)["alarm_pct"] == 1.0826
            and L("step_clear", pre)["alarm_pct"] == 1.0993
            and L("step_clear", ear)["alarm_pct"] == 1.1036
            and L("step_clear", ear)["early_refreezes_per_episode"] == 0.02
            and L("step_clear", ear)["pre_refreezes_per_episode"] == 0.05
            and L("step_clear", ear)["freeze_pct"] == 20.58
            and L("step_clear", ear)["defer_checks_per_episode"] == 0.0
            and L("step_clear", m0)["alarm_pct"] == 1.1022
            and L("step_clear", m0)["early_refreezes_per_episode"] == 0.08
            and round(
                L("step_clear", ear)["alarm_pct"] - L("step_clear", sm)["alarm_pct"], 4
            )
            == 0.0351
            and round(
                L("step_clear", ear)["alarm_pct"] - L("step_clear", pre)["alarm_pct"], 4
            )
            == 0.0043,
            {
                p: (
                    L("step_clear", p)["alarm_pct"],
                    L("step_clear", p)["early_refreezes_per_episode"],
                )
                for p in (sm, pre, ear, m0)
            },
        ),
        (
            "qcl 문의 가격 — qcl 하한 없이 해제 계단도 조기 재동결한 EARLY_NOQCL 은 "
            "step_clear 2.1543 %(조기 1.02회 · 동결 44.01 %) · 동결이 풀리지 않아 "
            "EARLY 보다 +1.0507 %p · SMOOTH 보다 +1.0858 %p — "
            "qcl ≥ 100 이 이 문을 닫는다",
            L("step_clear", noq)["alarm_pct"] == 2.1543
            and L("step_clear", noq)["early_refreezes_per_episode"] == 1.02
            and L("step_clear", noq)["freeze_pct"] == 44.01
            and L("step_clear", noq)["unfreezes_per_episode"] == 0.02
            and round(
                L("step_clear", noq)["alarm_pct"] - L("step_clear", ear)["alarm_pct"], 4
            )
            == 1.0507
            and round(
                L("step_clear", noq)["alarm_pct"] - L("step_clear", sm)["alarm_pct"], 4
            )
            == 1.0858,
            {
                p: (
                    L("step_clear", p)["alarm_pct"],
                    L("step_clear", p)["freeze_pct"],
                    L("step_clear", p)["unfreezes_per_episode"],
                )
                for p in (sm, ear, noq)
            },
        ),
        (
            "문턱 2.5/3.0 은 폐루프에서 EARLY 와 정확히 같다 — step_clear 1.1036 · "
            "step 1.3264 · step_two 2.5699 · null 0.1355 · drift_step 1.3822 · "
            "var_drift 0.2801 (T25·T30 = EARLY, 6시나리오 확인)",
            all(
                L(s, t25)["alarm_pct"] == L(s, ear)["alarm_pct"]
                and L(s, t30)["alarm_pct"] == L(s, ear)["alarm_pct"]
                for s in (
                    "null",
                    "drift_002",
                    "var_drift",
                    "step",
                    "step_clear",
                    "drift_step",
                    "step_two",
                )
            )
            and L("step_clear", t25)["alarm_pct"] == 1.1036
            and L("step_clear", t30)["alarm_pct"] == 1.1036,
            {
                s: (
                    L(s, ear)["alarm_pct"],
                    L(s, t25)["alarm_pct"],
                    L(s, t30)["alarm_pct"],
                )
                for s in ("step_clear", "step", "step_two")
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("calib", "교정 — 25틱 반복 점검의 오탐 예산 · 지연 · 마진", calib_gate),
    ("boundary", "경계 — gap 300~1,500틱 × 10정책", boundary_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0/1.5/2.0/3.0σ", strength_gate),
    ("loop", "폐루프 — 10정책 × 8시나리오", loop_gate),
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
        "--json", required=True, help="early_prewindow_guard.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("32편 게이트 — 조기 창 앞 가드")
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
