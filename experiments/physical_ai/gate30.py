"""30편 게이트 — 재동결 전 최소 가시 시간 · 긴 창 기울기 추정을 한 화면에.

· setup    — 환경 · 상수(1,600틱 창 160블록 · 후보 c 4..156 · Z_PER_X_W 1108.94 ·
             T_CENTER_FROM_END_W 800.5 · TH_TRACK 32.0 vs TH_TRACK_W 30.0 · M 600 ·
             QUIET_MIN 2 · CONFIRM_EV 2 · 수명 F 1200) · 표본 · 결정론
· smooth   — 같은 스트림·같은 시점에서 800 vs 1,600틱: 문턱 재교정(32.0→30.0) ·
             잡음 3.1~3.3배 감소(1,200틱 누적 0.31~0.38σ → 0.10~0.13σ) ·
             계단 오염 없음 · 드리프트 회복 · 두 계단 창에서 1,600틱 tstat 혼자
             36.24 % 켜짐(gate probe)
· boundary — gap 900~1,500 경계: 창 앞(gap 900/1,000)의 흡수를 최소 가시 시간 M 600 이
             되살린다(late2 0.17 → 64.65 %, 보인 시간 234 → 643틱) · 겹침(1,100/1,200)은
             분할 가드 몫 · 창 뒤(1,300~1,500) 불변
· sweep    — M 0/300/450/600/750: 600 에서 가시 창 300~600틱을 다 덮어 포화
· loop     — 5정책 × 8시나리오: 경계 밖에서는 사실상 잠잠 · 1,600틱 창이 29편의 늦은
             동결 치우침을 없앤다(freeze alarm 3.82 → 4.34 %)

  python3 experiments/physical_ai/gate30.py --json reports/physical-ai-day30/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[2]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import min_visible_track as M30
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import min_visible_track as M30  # type: ignore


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


def _swp(res: dict[str, Any], gap: int, mvis: int) -> dict[str, Any]:
    for x in res["sweep"]["rows"]:
        if x["gap"] == gap and x["mvis"] == mvis:
            return x
    raise KeyError((gap, mvis))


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

    z = M30.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, M30.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(M30.D25.d2_with_true_cov(z).mean()), 6),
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
            "환경 — Linux x86_64 · CPython 3.12.x · numpy",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"],
            f"{env['platform']} · CPython {env['python']} · "
            f"numpy {env['numpy']} · {env['cpu']} vCPU",
        ),
        (
            "29편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · 블록 "
            "10틱×80 = "
            "800 · 진단 주기 25 · CLEAR_THR 12.59 · h=1 · TH_JUMP 1.5 · TH_SPLIT 31.0",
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
            and c["th_split"] == 31.0,
            f"thr {c['thr_w200']} · check {c['check_c']} · clear {c['clear_thr']}",
        ),
        (
            "새 상수 — 1,600틱 창 160블록 · 후보 c 4..156(153) · Z_PER_X_W 1108.94 · "
            "T_CENTER_FROM_END_W 800.5 · TH_TRACK 32.0 vs TH_TRACK_W 30.0 · M 600 · "
            "QUIET_MIN 2 · CONFIRM_EV 2 · 스윕 300/450/600/750 · F 1200 · N 60",
            c["blk_n"] == 160
            and c["span_w"] == 1600
            and c["c_grid"] == [4, 156]
            and c["n_c_grid"] == 153
            and abs(c["z_per_x_w"] - 1108.94) < 0.05
            and abs(c["t_center_from_end_w"] - 800.5) < 1e-9
            and c["th_track"] == 32.0
            and c["th_track_w"] == 30.0
            and c["m_vis"] == 600
            and c["quiet_min"] == 2
            and c["confirm_ev"] == 2
            and c["mvis_sweep"] == [300, 450, 600, 750]
            and c["sweep_gaps"] == [900, 1000, 1100, 1200]
            and c["boundary_gaps"] == [900, 1000, 1100, 1200, 1300, 1400, 1500]
            and c["lifetime_f"] == 1200
            and c["t_c"] == 4800
            and c["n_c"] == 60,
            f"n_c {c['n_c_grid']} · z_per_x_w {c['z_per_x_w']} · "
            f"th_track_w {c['th_track_w']} · m_vis {c['m_vis']}",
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
            "표본 — 기울기 추정 13,600(6,800스트림×2창: 8시나리오×600 + 정상 "
            "2×1,000) · "
            "폐루프 11,040,000틱(5정책×8시나리오) · 경계 7,728,000틱(4정책×7gap) · "
            "스윕 5,520,000틱(5M×4gap)",
            smp["slope"] == 13600
            and smp["slope_streams"] == 6800
            and smp["loop_ticks"] == 11040000
            and smp["boundary_ticks"] == 7728000
            and smp["sweep_ticks"] == 5520000
            and s["sizes"]["n_policies"] == 5
            and s["sizes"]["n_scenarios"] == 8
            and s["sizes"]["n_boundary_gaps"] == 7
            and s["sizes"]["n_boundary_policies"] == 4
            and s["sizes"]["n_sweep_gaps"] == 4
            and s["sizes"]["n_sweep_m"] == 5,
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
# B. 긴 창 기울기 추정 — 문턱 재교정 · 잡음 · 오염
# ═══════════════════════════════════════════════════════════════════════════
def smooth_gate(res: dict[str, Any]) -> dict[str, Any]:
    cal = res["slope"]["calibration"]
    sc = res["slope"]["scenarios"]
    gp = res["gate_probe"]
    se_s = {k: v["short"]["se_median"] for k, v in sc.items()}
    se_w = {k: v["wide"]["se_median"] for k, v in sc.items()}
    acc_s = {k: v["short"]["accum_1200"] for k, v in sc.items()}
    acc_w = {k: v["wide"]["accum_1200"] for k, v in sc.items()}
    ratio = {k: se_s[k] / se_w[k] for k in sc}
    rm_ok = all(
        v["wide"]["beta0_rmse"] <= v["short"]["beta0_rmse"] / 2.5 for v in sc.values()
    )
    checks = [
        (
            "문턱 재교정(정상 2,000표본) — 800틱 q995 31.83 → 문턱 32.0 오탐 0.5 % · "
            "1,600틱 q995 29.26 → 문턱 30.0 오탐 0.4 % (후보 c 가 73→153개로 늘어도 "
            "분위수는 오히려 낮다 — q99 29.07→27.10)",
            cal["short"]["n"] == 2000
            and cal["wide"]["n"] == 2000
            and abs(cal["short"]["q995"] - 31.83) < 0.05
            and cal["short"]["threshold"] == 32.0
            and cal["short"]["fp_pct"] <= 0.6
            and abs(cal["wide"]["q995"] - 29.26) < 0.05
            and cal["wide"]["threshold"] == 30.0
            and cal["wide"]["fp_pct"] <= 0.5,
            {"short": cal["short"], "wide": cal["wide"]},
        ),
        (
            "잡음 3.1~3.3배 감소 — 8시나리오 모두 기울기 표준오차 0.00026~0.00032 → "
            "0.00008~0.00011 z/틱, 1,200틱 누적 0.309~0.381σ → 0.096~0.131σ "
            "(비 2.82~3.25배 ≥ 2.8)",
            all(ratio[k] >= 2.8 for k in sc)
            and min(se_s.values()) == 0.00026
            and max(se_s.values()) == 0.00032
            and min(se_w.values()) == 0.00008
            and max(se_w.values()) == 0.00011
            and min(acc_s.values()) == 0.309
            and max(acc_s.values()) == 0.381
            and min(acc_w.values()) == 0.096
            and max(acc_w.values()) == 0.131,
            {
                "se_short": [min(se_s.values()), max(se_s.values())],
                "se_wide": [min(se_w.values()), max(se_w.values())],
                "ratio": [round(min(ratio.values()), 2), round(max(ratio.values()), 2)],
            },
        ),
        (
            "기울기 오차(RMSE)도 절반 이하 — drift_002 0.00046→0.00016 · "
            "drift_004 0.00045→0.00017 · d002_step2 0.00027→0.00008 · null "
            "0.00046→0.00016",
            rm_ok
            and sc["drift_002"]["short"]["beta0_rmse"] == 0.00046
            and sc["drift_002"]["wide"]["beta0_rmse"] == 0.00016
            and sc["drift_004"]["wide"]["beta0_rmse"] == 0.00017
            and sc["d002_step2"]["wide"]["beta0_rmse"] == 0.00008
            and sc["null"]["wide"]["beta0_rmse"] == 0.00016,
            {
                k: (sc[k]["short"]["beta0_rmse"], sc[k]["wide"]["beta0_rmse"])
                for k in sc
            },
        ),
        (
            "계단은 기울기를 오염시키지 않는다(두 창 모두) — step_2 β₀ +0.00003 / "
            "+0.00001 · jump 1.96 / 1.97 · gate 0.0 / 0.2 % · step_3 jump 2.95 / 2.97 "
            "· "
            "gate 0.0 / 0.0 %",
            abs(sc["step_2"]["short"]["beta0_median"]) <= 0.00015
            and abs(sc["step_2"]["wide"]["beta0_median"]) <= 0.00015
            and abs(sc["step_3"]["wide"]["beta0_median"]) <= 0.00015
            and abs(sc["step_2"]["short"]["jump0_median"] - 1.96) < 0.05
            and abs(sc["step_2"]["wide"]["jump0_median"] - 1.97) < 0.05
            and abs(sc["step_3"]["short"]["jump0_median"] - 2.95) < 0.05
            and abs(sc["step_3"]["wide"]["jump0_median"] - 2.97) < 0.05
            and sc["step_2"]["short"]["gate_on_pct"] <= 0.5
            and sc["step_2"]["wide"]["gate_on_pct"] <= 0.5
            and sc["step_3"]["short"]["gate_on_pct"] <= 0.5
            and sc["step_3"]["wide"]["gate_on_pct"] <= 0.5,
            {
                k: (
                    sc[k]["short"]["beta0_median"],
                    sc[k]["wide"]["beta0_median"],
                    sc[k]["wide"]["jump0_median"],
                    sc[k]["wide"]["gate_on_pct"],
                )
                for k in ("step_2", "step_3")
            },
        ),
        (
            "드리프트 회복 — wide β₀ drift_001 0.00101 · drift_002 0.00200 · "
            "drift_004 0.00400 · T_slope 140.6 / 557.6 / 1944.1 · gate 100.0 % "
            "(800틱 gate 37.7 / 94.7 / 100.0 %) · T_slope 가 5.1~8.0배",
            abs(sc["drift_001"]["wide"]["beta0_median"] - 0.00101) <= 0.00003
            and abs(sc["drift_002"]["wide"]["beta0_median"] - 0.002) <= 0.00003
            and abs(sc["drift_004"]["wide"]["beta0_median"] - 0.004) <= 0.00005
            and sc["drift_001"]["wide"]["gate_on_pct"] == 100.0
            and sc["drift_002"]["wide"]["gate_on_pct"] == 100.0
            and sc["drift_004"]["wide"]["gate_on_pct"] == 100.0
            and sc["drift_001"]["short"]["gate_on_pct"] == 37.7
            and sc["drift_002"]["short"]["gate_on_pct"] == 94.7
            and abs(sc["drift_001"]["wide"]["tstat_median"] - 140.6) < 0.1
            and abs(sc["drift_002"]["wide"]["tstat_median"] - 557.6) < 0.1
            and abs(sc["drift_004"]["wide"]["tstat_median"] - 1944.1) < 0.1
            and all(
                sc[k]["wide"]["tstat_median"] >= 4 * sc[k]["short"]["tstat_median"]
                for k in ("drift_001", "drift_002", "drift_004")
            ),
            {
                k: (sc[k]["short"]["gate_on_pct"], sc[k]["wide"]["gate_on_pct"])
                for k in sc
            },
        ),
        (
            "드리프트 위 계단 회복 — d002_step2 β₀ 0.00201(참 0.002) · jump 1.98 · "
            "gate 99.8→100.0 % · d004_step2 β₀ 0.00401(참 0.004) · jump 1.97 · "
            "gate 100 "
            "%",
            abs(sc["d002_step2"]["wide"]["beta0_median"] - 0.00201) <= 0.00003
            and abs(sc["d004_step2"]["wide"]["beta0_median"] - 0.00401) <= 0.00004
            and abs(sc["d002_step2"]["wide"]["jump0_median"] - 1.98) < 0.05
            and abs(sc["d004_step2"]["wide"]["jump0_median"] - 1.97) < 0.05
            and sc["d002_step2"]["short"]["gate_on_pct"] == 99.8
            and sc["d002_step2"]["wide"]["gate_on_pct"] == 100.0
            and sc["d004_step2"]["wide"]["gate_on_pct"] == 100.0,
            {
                k: (
                    sc[k]["short"]["beta0_median"],
                    sc[k]["wide"]["beta0_median"],
                    sc[k]["wide"]["jump0_median"],
                    sc[k]["wide"]["gate_on_pct"],
                )
                for k in ("d002_step2", "d004_step2")
            },
        ),
        (
            "게이트 탐침 — gap 1,000 스트림의 두 번째 계단 뒤 47체크×60=2,820표본: "
            "800틱 tstat gate 0.32 %(q99 26.5) vs 1,600틱 tstat 혼자면 36.24 %"
            "(q99 334.2 · both 0.0 %) — 폐루프 게이트는 800틱 tstat 유지",
            gp["n"] == 2820
            and gp["short_gate_pct"] == 0.32
            and gp["wide_gate_pct"] == 36.24
            and gp["wide_only_pct"] == 36.24
            and gp["both_pct"] == 0.0
            and abs(gp["short_q99"] - 26.5) < 0.1
            and abs(gp["wide_q99"] - 334.2) < 0.1,
            gp,
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 경계 — 재동결 창과 두 번째 계단
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    def B(gap: int, pol: str) -> dict[str, Any]:
        return _bnd(res, gap, pol)

    t29 = "TRACK_SPLIT_F1200"
    sm = "SMOOTH_SPLIT_F1200"
    mv = "SMOOTH_MV600_F1200"
    checks = [
        (
            "gap 1,000틱(창 앞 100 %) — 29편 late2 0.1667 % · 보인 시간 234틱(흡수) → "
            "30편(M 600) late2 64.65 % · 보인 시간 643틱 · 유예 16.18체크(404.6틱) · "
            "전체 알람 4.4757 → 10.3554 % · 검출2 100.0 %",
            B(1000, t29)["before_window_pct"] == 100.0
            and B(1000, t29)["late2_alarm_pct"] <= 0.25
            and B(1000, t29)["step2_visible_median"] == 234.0
            and B(1000, mv)["late2_alarm_pct"] >= 60.0
            and B(1000, mv)["step2_visible_median"] >= 600.0
            and B(1000, mv)["defer_ticks_per_episode"] >= 400.0
            and abs(B(1000, mv)["alarm_pct"] - 10.3554) < 0.02
            and B(1000, mv)["detect2_200_pct"] == 100.0,
            {
                p: (
                    B(1000, p)["late2_alarm_pct"],
                    B(1000, p)["step2_visible_median"],
                    B(1000, p)["alarm_pct"],
                )
                for p in (t29, sm, mv)
            },
        ),
        (
            "gap 900틱(창 앞 98.3 %) — 29편 late2 6.4889 % · 보인 시간 327틱 → 30편 "
            "late2 66.45 % · 644.5틱 · 유예 13.13체크(328.3틱) · 알람 6.0141 → "
            "10.9859 %",
            B(900, sm)["before_window_pct"] == 98.3
            and B(900, t29)["late2_alarm_pct"] <= 6.6
            and B(900, mv)["late2_alarm_pct"] >= 60.0
            and B(900, mv)["step2_visible_median"] >= 600.0
            and abs(B(900, mv)["alarm_pct"] - 10.9859) < 0.02
            and B(900, mv)["defer_ticks_per_episode"] >= 300.0,
            {
                p: (
                    B(900, p)["late2_alarm_pct"],
                    B(900, p)["step2_visible_median"],
                    B(900, p)["alarm_pct"],
                )
                for p in (t29, sm, mv)
            },
        ),
        (
            "gap 1,100틱(겹침 100 %) — 분할 가드가 1.0회 재동결 · late2 4.2556 "
            "% 그대로 · "
            "최소 가시 가드는 0.47체크만 유예(알람 4.2159 → 4.2239 %) — 겹침은 "
            "분할 가드 몫",
            B(1100, sm)["overlap_pct"] == 100.0
            and B(1100, sm)["split_refreezes_per_episode"] == 1.0
            and B(1100, mv)["split_refreezes_per_episode"] == 1.0
            and B(1100, sm)["late2_alarm_pct"] == 4.2556
            and B(1100, mv)["late2_alarm_pct"] == 4.2556
            and B(1100, mv)["defer_checks_per_episode"] <= 0.6
            and abs(B(1100, mv)["alarm_pct"] - B(1100, sm)["alarm_pct"]) <= 0.02,
            {
                p: (
                    B(1100, p)["late2_alarm_pct"],
                    B(1100, p)["split_refreezes_per_episode"],
                    B(1100, p)["alarm_pct"],
                    B(1100, p)["defer_checks_per_episode"],
                )
                for p in (t29, sm, mv)
            },
        ),
        (
            "gap 1,200틱(겹침 100 %) — 분할 0.83회 · late2 4.4889(29편)/4.5(30편) % · "
            "유예 0.22체크 · 알람 2.8873 → 2.8880 % 그대로",
            B(1200, sm)["split_refreezes_per_episode"] == 0.83
            and B(1200, t29)["late2_alarm_pct"] == 4.4889
            and B(1200, mv)["late2_alarm_pct"] == 4.5
            and B(1200, mv)["defer_checks_per_episode"] <= 0.3
            and abs(B(1200, mv)["alarm_pct"] - B(1200, sm)["alarm_pct"]) <= 0.01,
            {
                p: (
                    B(1200, p)["late2_alarm_pct"],
                    B(1200, p)["split_refreezes_per_episode"],
                    B(1200, p)["alarm_pct"],
                )
                for p in (t29, sm, mv)
            },
        ),
        (
            "gap 1,300~1,500틱(창 뒤 100 %) — 분할 0회 · late2 5.0444 / 4.8889 / "
            "4.7167 % · "
            "검출2 100 / 98.33 / 100 % · 30편은 29편·SMOOTH 와 같다(유예 ≤ 0.13체크)",
            all(
                B(g, sm)["after_refreeze_pct"] == 100.0
                and B(g, sm)["split_refreezes_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
            )
            and all(B(g, mv)["late2_alarm_pct"] >= 4.7 for g in (1300, 1400, 1500))
            and all(
                B(g, mv)["defer_checks_per_episode"] <= 0.13 for g in (1300, 1400, 1500)
            )
            and all(
                abs(B(g, mv)["alarm_pct"] - B(g, sm)["alarm_pct"]) <= 0.01
                for g in (1300, 1400, 1500)
            )
            and B(1400, sm)["detect2_200_pct"] == 98.33,
            {
                g: (
                    B(g, sm)["late2_alarm_pct"],
                    B(g, mv)["late2_alarm_pct"],
                    B(g, mv)["alarm_pct"],
                )
                for g in (1300, 1400, 1500)
            },
        ),
        (
            "가시성의 가격 — gap 1,000 전체 알람 4.4757 → 10.3554 %(+5.88 %p) "
            "· 동결 몫 "
            "26.36 → 35.35 % · 평균 동결 길이 1102.3 → 1532.9틱 · 동결 중 알람 "
            "16.4509 → 28.9268 % · 1차 계단 late 4.7222 → 4.7611 % 는 그대로",
            B(1000, mv)["alarm_pct"] > B(1000, t29)["alarm_pct"] + 5.0
            and abs(B(1000, mv)["freeze_pct"] - 35.35) < 0.01
            and abs(B(1000, mv)["mean_freeze_len"] - 1532.9) < 0.1
            and abs(B(1000, mv)["late_alarm_pct"] - 4.7611) < 0.01,
            {
                "alarm": (B(1000, t29)["alarm_pct"], B(1000, mv)["alarm_pct"]),
                "freeze_pct": (B(1000, t29)["freeze_pct"], B(1000, mv)["freeze_pct"]),
                "mean_freeze_len": (
                    B(1000, t29)["mean_freeze_len"],
                    B(1000, mv)["mean_freeze_len"],
                ),
            },
        ),
        (
            "28편 기준선(CAUSE_K)도 같은 흡수 — gap 1,000 late2 0.1667 %(보인 234틱) · "
            "gap 1,100 0.0889 %(분할 없음) — 29편 분할 가드가 4.2556 % 로 "
            "되살린 자리를 "
            "30편 최소 가시 가드는 gap 1,000 에서 64.65 % 로 되살린다",
            B(1000, "CAUSE_K_F1200")["late2_alarm_pct"] == 0.1667
            and B(1000, "CAUSE_K_F1200")["step2_visible_median"] == 234.0
            and B(1100, "CAUSE_K_F1200")["late2_alarm_pct"] == 0.0889
            and B(1100, "CAUSE_K_F1200")["split_refreezes_per_episode"] == 0.0,
            {
                "g1000": B(1000, "CAUSE_K_F1200")["late2_alarm_pct"],
                "g1100": B(1100, "CAUSE_K_F1200")["late2_alarm_pct"],
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 최소 가시 시간 M 스윕
# ═══════════════════════════════════════════════════════════════════════════
def sweep_gate(res: dict[str, Any]) -> dict[str, Any]:
    def S(gap: int, m: int) -> dict[str, Any]:
        return _swp(res, gap, m)

    ms = (0, 300, 450, 600, 750)
    checks = [
        (
            "gap 1,000 — M 0→300→450→600: late2 0.1667 → 10.0722 → 42.5889 → 64.65 % · "
            "보인 시간 234 → 343 → 493 → 643틱 · 알람 4.5565 → 6.1554 → 8.2801 → "
            "10.3554 % · 유예 0 → 4.4 → 10.28 → 16.18체크 (모두 단조 증가)",
            all(
                S(1000, a)["late2_alarm_pct"] < S(1000, b)["late2_alarm_pct"]
                and S(1000, a)["step2_visible_median"]
                < S(1000, b)["step2_visible_median"]
                and S(1000, a)["alarm_pct"] < S(1000, b)["alarm_pct"]
                for a, b in zip(ms[:4], ms[1:], strict=True)
            )
            and S(1000, 0)["late2_alarm_pct"] == 0.1667
            and S(1000, 300)["late2_alarm_pct"] == 10.0722
            and S(1000, 450)["late2_alarm_pct"] == 42.5889
            and S(1000, 600)["late2_alarm_pct"] == 64.65
            and S(1000, 600)["step2_visible_median"] == 643.0
            and S(1000, 600)["defer_checks_per_episode"] == 16.18,
            {
                m: (
                    S(1000, m)["late2_alarm_pct"],
                    S(1000, m)["step2_visible_median"],
                    S(1000, m)["alarm_pct"],
                    S(1000, m)["defer_checks_per_episode"],
                )
                for m in ms
            },
        ),
        (
            "M 600 포화 — gap 1,000 M 750 은 late2 64.9444 %(600 과 같음)인데 알람은 "
            "12.4043 %(+2.05 %p) · 보인 시간 793틱 — 측정 창 300~600틱을 다 "
            "덮는 600 이 "
            "한계 이득이 멈추는 곳",
            abs(S(1000, 750)["late2_alarm_pct"] - S(1000, 600)["late2_alarm_pct"]) < 0.5
            and S(1000, 750)["alarm_pct"] - S(1000, 600)["alarm_pct"] > 1.5
            and abs(S(1000, 750)["alarm_pct"] - 12.4043) < 0.02
            and S(1000, 750)["step2_visible_median"] == 793.0,
            {
                m: (S(1000, m)["late2_alarm_pct"], S(1000, m)["alarm_pct"])
                for m in (600, 750)
            },
        ),
        (
            "gap 900 같은 꼴 — M 0 6.4889 % → M 600 66.45 %(알람 6.012 → 10.9859 %) · "
            "M 750 late2 66.4722 %(포화) 알람 13.3178 %",
            S(900, 0)["late2_alarm_pct"] == 6.4889
            and S(900, 600)["late2_alarm_pct"] == 66.45
            and abs(S(900, 750)["late2_alarm_pct"] - 66.4722) < 0.01
            and abs(S(900, 750)["alarm_pct"] - 13.3178) < 0.02
            and S(900, 600)["step2_visible_median"] == 644.5,
            {
                m: (S(900, m)["late2_alarm_pct"], S(900, m)["alarm_pct"])
                for m in (0, 600, 750)
            },
        ),
        (
            "겹침 gap 1,100/1,200 은 M 에 평평 — 알람 4.2159~4.2279 / "
            "2.8873~2.8880 % · "
            "late2 4.2556 / 4.5 % 그대로 · 유예 ≤ 0.57체크 — 분할 가드가 이미 잡는다",
            all(
                abs(S(1100, m)["alarm_pct"] - S(1100, 0)["alarm_pct"]) <= 0.02
                and S(1100, m)["late2_alarm_pct"] == 4.2556
                for m in ms
            )
            and all(
                abs(S(1200, m)["alarm_pct"] - S(1200, 0)["alarm_pct"]) <= 0.01
                and S(1200, m)["late2_alarm_pct"] == 4.5
                for m in ms
            )
            and S(1100, 750)["defer_checks_per_episode"] <= 0.6
            and S(1200, 750)["defer_checks_per_episode"] <= 0.4,
            {g: [S(g, m)["alarm_pct"] for m in ms] for g in (1100, 1200)},
        ),
        (
            "정합성 — 스윕 M 0 은 경계 SMOOTH_SPLIT, M 600 은 경계 SMOOTH_MV600 과 "
            "같은 스트림·같은 정책이라 값이 같다(gap 900~1,200 의 "
            "알람·late2·보인 시간)",
            all(
                S(g, 0)["alarm_pct"] == _bnd(res, g, "SMOOTH_SPLIT_F1200")["alarm_pct"]
                and S(g, 600)["alarm_pct"]
                == _bnd(res, g, "SMOOTH_MV600_F1200")["alarm_pct"]
                and S(g, 600)["late2_alarm_pct"]
                == _bnd(res, g, "SMOOTH_MV600_F1200")["late2_alarm_pct"]
                and S(g, 600)["step2_visible_median"]
                == _bnd(res, g, "SMOOTH_MV600_F1200")["step2_visible_median"]
                for g in (900, 1000, 1100, 1200)
            ),
            {
                g: (
                    S(g, 600)["alarm_pct"],
                    _bnd(res, g, "SMOOTH_MV600_F1200")["alarm_pct"],
                )
                for g in (900, 1000, 1100, 1200)
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 폐루프 — 5정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen: str, pol: str) -> dict[str, Any]:
        return _loop(res, scen, pol)

    ca, tr, sm = "CAUSE_K_F1200", "TRACK_SPLIT_F1200", "SMOOTH_SPLIT_F1200"
    mv, smv = "MV600_F1200", "SMOOTH_MV600_F1200"
    checks = [
        (
            "정상(null) — 5정책 모두 0.1355 % · 동결 0.23 % · 유예 0.0 (29편 수치 "
            "그대로) — "
            "추적도 가드도 켜지지 않는다",
            all(L("null", p)["alarm_pct"] == 0.1355 for p in (ca, tr, sm, mv, smv))
            and all(L("null", p)["defer_checks_per_episode"] == 0.0 for p in (mv, smv))
            and L("null", ca)["freeze_pct"] == 0.23,
            {p: L("null", p)["alarm_pct"] for p in (ca, tr, sm, mv, smv)},
        ),
        (
            "드리프트 δ=0.002 — CAUSE 0.2685 %(거짓 동결 0.43 %) → TRACK 0.2391 · "
            "SMOOTH 0.2395 · SMOOTH_MV600 0.2395 % (동결 0.03~0.04 %) — 추적이 거짓 "
            "동결을 정리",
            L("drift_002", ca)["alarm_pct"] == 0.2685
            and L("drift_002", tr)["alarm_pct"] == 0.2391
            and L("drift_002", sm)["alarm_pct"] == 0.2395
            and L("drift_002", smv)["alarm_pct"] == 0.2395
            and L("drift_002", smv)["freeze_pct"] <= 0.05,
            {p: L("drift_002", p)["alarm_pct"] for p in (ca, tr, sm, smv)},
        ),
        (
            "드리프트 δ=0.004 · 분산 드리프트 — 5정책 모두 0.9442 / 0.2801 % 그대로 "
            "(동결 0 / 0.56 %) — 추적할 동결이 없다",
            all(L("drift_004", p)["alarm_pct"] == 0.9442 for p in (ca, tr, sm, mv, smv))
            and all(
                L("var_drift", p)["alarm_pct"] == 0.2801 for p in (ca, tr, sm, mv, smv)
            ),
            {
                "drift_004": L("drift_004", ca)["alarm_pct"],
                "var_drift": L("var_drift", ca)["alarm_pct"],
            },
        ),
        (
            "순수 계단 +2σ — CAUSE 1.3333 · TRACK 1.3373 · SMOOTH 1.3264 · MV600 "
            "1.3373 · "
            "SMOOTH_MV600 1.3264 % (late 4.5556 / 4.5333 / 4.5667) · 검출 100 "
            "· 최소 가시 "
            "가드는 단일 계단에서 0.0체크(아무것도 안 바꾼다)",
            L("step", ca)["alarm_pct"] == 1.3333
            and L("step", tr)["alarm_pct"] == 1.3373
            and L("step", sm)["alarm_pct"] == 1.3264
            and L("step", mv)["alarm_pct"] == 1.3373
            and L("step", smv)["alarm_pct"] == L("step", sm)["alarm_pct"]
            and L("step", smv)["defer_checks_per_episode"] == 0.0
            and L("step", smv)["late_alarm_pct"] == 4.5667
            and L("step", ca)["late_alarm_pct"] == 4.5556
            and L("step", ca)["detect_200_pct"] == 100.0,
            {p: L("step", p)["alarm_pct"] for p in (ca, tr, sm, mv, smv)},
        ),
        (
            "step_clear — CAUSE 1.0475 · TRACK 1.0971 · SMOOTH 1.0685 · MV600 1.1428 · "
            "SMOOTH_MV600 1.0826 % (유예 0.32체크) — 1,600틱 창이 29편 잡음(+0.050)을 "
            "거의 걷어 내고(+0.021) 남은 가드 비용은 +0.014 %p",
            L("step_clear", ca)["alarm_pct"] == 1.0475
            and L("step_clear", tr)["alarm_pct"] == 1.0971
            and L("step_clear", sm)["alarm_pct"] == 1.0685
            and L("step_clear", smv)["alarm_pct"] == 1.0826
            and L("step_clear", smv)["defer_checks_per_episode"] == 0.32
            and L("step_clear", smv)["late_alarm_pct"] == 5.4056,
            {p: L("step_clear", p)["alarm_pct"] for p in (ca, tr, sm, mv, smv)},
        ),
        (
            "드리프트 위 계단 — CAUSE 13.7565 %(late 37.6833) → TRACK 1.2457 %(late "
            "4.5) → "
            "SMOOTH 1.3822 %(late 4.1333) · 동결 중 알람 3.8167 → 4.3403 % — "
            "1,600틱 창이 "
            "29편의 늦은 동결 치우침을 없애 동결 내내 4.34 % 로 고르게 보인다",
            L("drift_step", ca)["alarm_pct"] == 13.7565
            and L("drift_step", ca)["late_alarm_pct"] == 37.6833
            and L("drift_step", tr)["alarm_pct"] == 1.2457
            and L("drift_step", tr)["late_alarm_pct"] == 4.5
            and L("drift_step", sm)["alarm_pct"] == 1.3822
            and L("drift_step", sm)["late_alarm_pct"] == 4.1333
            and L("drift_step", tr)["freeze_alarm_pct"] == 3.8167
            and L("drift_step", sm)["freeze_alarm_pct"] == 4.3403
            and L("drift_step", smv)["alarm_pct"] == L("drift_step", sm)["alarm_pct"],
            {
                p: (
                    L("drift_step", p)["alarm_pct"],
                    L("drift_step", p)["freeze_alarm_pct"],
                )
                for p in (ca, tr, sm)
            },
        ),
        (
            "드리프트 위 계단의 나머지 — 검출 200틱 96.67 % · 재동결 1.0 · "
            "재동결 뒤 알람 "
            "0.1671 % · 동결 몫 26.09 % · 추적 몫 100 % 가 세 정책에서 같다",
            all(
                L("drift_step", p)["detect_200_pct"] == 96.67
                and L("drift_step", p)["refreezes_per_episode"] == 1.0
                and L("drift_step", p)["post_refreeze_alarm_pct"] == 0.1671
                and L("drift_step", p)["freeze_pct"] == 26.09
                and L("drift_step", p)["track_share_pct"] == 100.0
                for p in (tr, sm, smv)
            ),
            {p: L("drift_step", p)["detect_200_pct"] for p in (tr, sm, smv)},
        ),
        (
            "step_two(gap 1,600틱) — CAUSE = TRACK 2.5609 · SMOOTH 2.5699 · "
            "SMOOTH_MV600 2.6065 %(late2 4.4222 → 4.4722 · 유예 0.65체크 · 분할 "
            "0.03회) — "
            "1,600틱 간격의 두 계단은 거의 그대로",
            L("step_two", ca)["alarm_pct"] == 2.5609
            and L("step_two", tr)["alarm_pct"] == 2.5609
            and L("step_two", sm)["alarm_pct"] == 2.5699
            and L("step_two", smv)["alarm_pct"] == 2.6065
            and L("step_two", smv)["late2_alarm_pct"] == 4.4722
            and L("step_two", mv)["alarm_pct"] == 2.5609
            and L("step_two", smv)["defer_checks_per_episode"] == 0.65,
            {p: L("step_two", p)["alarm_pct"] for p in (ca, tr, sm, mv, smv)},
        ),
        (
            "가드는 경계 밖에서 잠잠하다 — SMOOTH_MV600 과 SMOOTH 의 알람이 null · "
            "drift_002 · drift_004 · var_drift · step · drift_step 여섯 시나리오에서 "
            "같다(step_clear · step_two 만 0.014~0.037 %p 차)",
            all(
                L(s, smv)["alarm_pct"] == L(s, sm)["alarm_pct"]
                for s in (
                    "null",
                    "drift_002",
                    "drift_004",
                    "var_drift",
                    "step",
                    "drift_step",
                )
            )
            and all(
                L(s, smv)["defer_checks_per_episode"] == 0.0
                for s in ("null", "drift_002", "step", "drift_step")
            ),
            {
                s: (
                    L(s, smv)["alarm_pct"] - L(s, sm)["alarm_pct"],
                    L(s, smv)["defer_checks_per_episode"],
                )
                for s in ("step_clear", "step_two")
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    (
        "smooth",
        "긴 창 기울기 추정 — 문턱 재교정 · 잡음 · 오염 · 게이트 탐침",
        smooth_gate,
    ),
    ("boundary", "경계 — 재동결 창과 두 번째 계단", boundary_gate),
    ("sweep", "최소 가시 시간 M 스윕", sweep_gate),
    ("loop", "폐루프 — 5정책 × 8시나리오", loop_gate),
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
        "--json", required=True, help="min_visible_track.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("30편 게이트 — 재동결 전 최소 가시 시간 · 긴 창 기울기 추정")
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
