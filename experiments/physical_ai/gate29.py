"""29편 게이트 — 동결 중 드리프트 성분 분리 추정 · 분할 재동결을 한 화면에.

  · setup    — 환경 · 상수(C_GRID 4..76 · Z_PER_X 554.44 · TH_TRACK 32 · TH_JUMP 1.5 · TH_SPLIT 31 ·
               수명 F 1200) · 표본 · 결정론
  · slope    — 평행선 회귀 기울기: 정상 문턱 교정(2,000표본 q995 31.98) · 계단에 오염되지 않음
               (step_2 β₀ +0.00004 vs naive +0.00213) · 드리프트 회복(0.00200) · 드리프트 위 계단 회복
  · split    — 재동결 창 분할 검정: 정상 최댓값(q995 25.2, 오탐 0.07 %) · 드리프트 창 오탐 0.5 % ·
               위치별 검출력(+2σ 4~16블록 100 %, 18블록 54 %)
  · loop     — 5정책 × 8시나리오: 추적이 드리프트 위 계단 알람 13.7565 → 1.2457 %(8배↓),
               순수 계단은 그대로(게이트 0.2 %), 3W 차분(NAIVE)은 계단 흡수
  · boundary — 재동결 창과 두 번째 계단의 경계: 겹침 100 % 에서 late2 0.09/0.51 % → 4.26/4.49 %,
               창 앞(g1000)은 남은 한계

    python3 experiments/physical_ai/gate29.py --json reports/physical-ai-day29/run.json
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
    from experiments.physical_ai import freeze_drift_est as F29
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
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

    z = F29.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, F29.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(F29.D25.d2_with_true_cov(z).mean()), 6),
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
            f"{env['platform']} · CPython {env['python']} · numpy {env['numpy']} · {env['cpu']} vCPU",
        ),
        (
            "28편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · 블록 10틱×80 = 800 · 진단 주기 25 · CLEAR_Q 50 · CLEAR_THR 12.59 · 연속 2회 · h=1 · T_kink 30 · T_slope 20",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["check_c"] == 25
            and c["clear_q"] == 50
            and abs(c["clear_thr"] - 12.59) < 0.01
            and c["clear_hold"] == 2
            and c["h_allow"] == 1
            and c["th_kink"] == 30.0
            and c["th_slope"] == 20.0,
            f"thr {c['thr_w200']} · check {c['check_c']} · clear_thr {c['clear_thr']}",
        ),
        (
            "새 상수 — 변화점 후보 C_GRID 4..76(73) · Z_PER_X 554.44 · T_CENTER_FROM_END 400.5 · 분할 창 20블록·경계 4..16 · TH_TRACK 32.0 · TH_JUMP 1.5 · TH_SPLIT 31.0 · 수명 F 1200 · T 4,800 · N 60 · 경계 gap 1,000~1,500",
            c["c_grid"] == [4, 76]
            and c["n_c_grid"] == 73
            and abs(c["z_per_x"] - 554.44) < 0.05
            and abs(c["t_center_from_end"] - 400.5) < 1e-9
            and c["split_blocks"] == 20
            and c["split_grid"] == [4, 16]
            and c["th_track"] == 32.0
            and c["th_jump"] == 1.5
            and c["th_split"] == 31.0
            and c["lifetime_f"] == 1200
            and c["t_c"] == 4800
            and c["n_c"] == 60
            and c["boundary_gaps"] == [1000, 1100, 1200, 1300, 1400, 1500],
            f"c_grid {c['c_grid']} · th_track {c['th_track']} · th_jump {c['th_jump']} · th_split {c['th_split']} · z_per_x {c['z_per_x']}",
        ),
        (
            "R 상관행렬 양정치(고유값 0.2712~1.8806) · AR(1) φ=0.6 검증 lag1 0.5994 · (R⁻¹)₀₀ 1.3836 · D 6 · φ 0.3 · H_ALLOW 1",
            abs(s["r_eig"][0] - 0.2712) < 1e-3
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and abs(s["ar1_check"]["lag1"] - 0.6) < 0.01
            and c["D"] == 6
            and abs(c["phi"] - 0.3) < 1e-9,
            f"eig {s['r_eig'][0]}~{s['r_eig'][-1]} · lag1 {s['ar1_check']['lag1']}",
        ),
        (
            "표본 — 기울기 6,800(8시나리오×600 + 정상 2×1,000) · 분할 8,500(정상 1,500 + 드리프트 600 + 2σ·3σ×8위치×400) · 폐루프 11,040,000틱(5정책×8시나리오×60×4,600) · 경계 4,968,000틱(3정책×6gap×60×4,600)",
            smp["slope"] == 6800
            and smp["split"] == 8500
            and smp["loop_ticks"] == 11040000
            and smp["boundary_ticks"] == 4968000
            and s["sizes"]["n_policies"] == 5
            and s["sizes"]["n_scenarios"] == 8
            and s["sizes"]["n_boundary_gaps"] == 6
            and s["sizes"]["n_boundary_policies"] == 3,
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
# B. 평행선 회귀 기울기 추정기
# ═══════════════════════════════════════════════════════════════════════════
def slope_gate(res: dict[str, Any]) -> dict[str, Any]:
    cal, sc = res["slope"]["calibration"], res["slope"]["scenarios"]
    checks = [
        (
            "정상 문턱 교정(2,000표본) — T_slope q50 11.11 · q90 19.52 · q99 29.41 · q995 31.98 · q999 34.91, 문턱 32.0 → 오탐 0.5 % (변화점 선택 때문에 정규근사 χ²₆ 99.5 % 문턱 16.81의 약 2배 — 경험 분위수로 교정)",
            cal["n"] == 2000
            and abs(cal["q50"] - 11.11) < 0.05
            and abs(cal["q995"] - 31.98) < 0.05
            and cal["threshold"] == 32.0
            and cal["fp_pct"] <= 0.6,
            cal,
        ),
        (
            "계단은 기울기를 오염시키지 않는다 — step_2 β₀ +0.00004 · step_3 +0.00008 (참 0) · 절편 이동(jump) 1.96/2.93 · gate 0.2/0.0 % · 정상(null) β₀ −0.00000 gate 0.8 %",
            abs(sc["step_2"]["beta0_median"]) <= 0.00015
            and abs(sc["step_3"]["beta0_median"]) <= 0.00015
            and abs(sc["step_2"]["jump0_median"] - 1.96) < 0.05
            and abs(sc["step_3"]["jump0_median"] - 2.93) < 0.05
            and sc["step_2"]["gate_on_pct"] <= 0.5
            and sc["step_3"]["gate_on_pct"] <= 0.5
            and sc["null"]["gate_on_pct"] <= 1.2,
            {
                k: (sc[k]["beta0_median"], sc[k]["jump0_median"], sc[k]["gate_on_pct"])
                for k in ("null", "step_2", "step_3")
            },
        ),
        (
            "28편 3W 차분(naive)은 계단을 기울기로 읽는다 — step_2 naive0 +0.00213 · step_3 +0.00319 · d002_step2 +0.00411(참 0.00200) · d004_step2 +0.00612(참 0.00400) · step_2 현재 수준 1.48(계단 2.0 중 74 % 흡수)",
            sc["step_2"]["naive0_median"] >= 0.0018
            and sc["step_3"]["naive0_median"] >= 0.0028
            and sc["d002_step2"]["naive0_median"] >= 0.0038
            and sc["d004_step2"]["naive0_median"] >= 0.0058
            and sc["step_2"]["naive_level0_median"] >= 1.2,
            {
                k: (sc[k]["naive0_median"], sc[k]["naive_level0_median"])
                for k in ("step_2", "step_3", "d002_step2", "d004_step2")
            },
        ),
        (
            "드리프트 회복 — β₀ 중앙값 0.00102 / 0.00200 / 0.00404 (δ 0.001/0.002/0.004) · RMSE 0.00045~0.00047 · T_slope 27.0 / 75.6 / 266.2 → gate 37.0 / 94.3 / 100.0 %",
            abs(sc["drift_001"]["beta0_median"] - 0.001) < 0.0001
            and abs(sc["drift_002"]["beta0_median"] - 0.002) < 0.0001
            and abs(sc["drift_004"]["beta0_median"] - 0.004) < 0.0001
            and 0.0004 <= sc["drift_001"]["beta0_rmse"] <= 0.00055
            and sc["drift_001"]["gate_on_pct"] <= 50.0
            and sc["drift_002"]["gate_on_pct"] >= 90.0
            and sc["drift_004"]["gate_on_pct"] >= 99.5,
            {
                k: (sc[k]["beta0_median"], sc[k]["tstat_median"], sc[k]["gate_on_pct"])
                for k in ("drift_001", "drift_002", "drift_004")
            },
        ),
        (
            "드리프트 위 계단에서도 기울기를 되찾는다 — d002_step2 β₀ +0.00205 · jump +1.95 · T_slope 96.0 · gate 100.0 % (RMSE 0.00027) · d004_step2 β₀ +0.00402 · jump +1.97 · T_slope 360.3 · gate 100.0 %",
            abs(sc["d002_step2"]["beta0_median"] - 0.002) < 0.00015
            and abs(sc["d004_step2"]["beta0_median"] - 0.004) < 0.00015
            and sc["d002_step2"]["beta0_rmse"] <= 0.00032
            and sc["d002_step2"]["gate_on_pct"] >= 99.0
            and abs(sc["d002_step2"]["jump0_median"] - 1.95) < 0.05
            and sc["d004_step2"]["gate_on_pct"] >= 99.5,
            {
                k: (
                    sc[k]["beta0_median"],
                    sc[k]["beta0_rmse"],
                    sc[k]["jump0_median"],
                    sc[k]["tstat_median"],
                    sc[k]["gate_on_pct"],
                )
                for k in ("d002_step2", "d004_step2")
            },
        ),
        (
            "기울기 표준오차 중앙값 0.00026~0.00032 z/틱 — 1,200틱 동결에 누적 0.31~0.38σ (추적 잡음의 크기, 한계 절)",
            all(
                0.00024 <= sc[k]["se_median"] <= 0.00034
                for k in ("null", "drift_002", "d002_step2", "d004_step2")
            ),
            {
                k: sc[k]["se_median"]
                for k in ("null", "drift_002", "d002_step2", "d004_step2")
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 재동결 창 분할 검정
# ═══════════════════════════════════════════════════════════════════════════
def split_gate(res: dict[str, Any]) -> dict[str, Any]:
    sp = res["split"]
    nu, dw, p2, p3 = (
        sp["null"],
        sp["drift_window"],
        sp["power"]["amp_2"],
        sp["power"]["amp_3"],
    )
    checks = [
        (
            "정상 창 최댓값(1,500창) — q50 10.3 · q90 16.6 · q99 23.3 · q995 25.2 · q999 27.8, 문턱 31.0 → 오탐 0.07 %",
            nu["n"] == 1500
            and abs(nu["q50"] - 10.3) < 0.05
            and abs(nu["q995"] - 25.2) < 0.05
            and nu["threshold"] == 31.0
            and nu["fp_pct"] <= 0.2,
            nu,
        ),
        (
            "드리프트 δ=0.002 창(600창) — T_split 중앙 12.3 · q99 28.7 · 문턱 31.0 오탐 0.5 % (선형 드리프트는 분할 검정을 거의 깨우지 않는다)",
            abs(dw["tstat_median"] - 12.3) < 0.05 and dw["fp_pct"] <= 1.0,
            dw,
        ),
        (
            "+2σ 계단 위치별 검출력 — 창 시작 뒤 4~16블록(뒤 160~40틱) 모두 100.0 %, 18블록(뒤 20틱) 54.0 % · 최적 경계 c* 중앙값이 실제 위치와 일치(4·6·8·10·12·14·16)",
            all(p2[str(c0)]["detect_pct"] == 100.0 for c0 in (4, 6, 8, 10, 12, 14, 16))
            and p2["18"]["detect_pct"] <= 60.0
            and all(
                p2[str(c0)]["cstar_median"] == c0 for c0 in (4, 6, 8, 10, 12, 14, 16)
            ),
            {k: (v["detect_pct"], v["cstar_median"]) for k, v in p2.items()},
        ),
        (
            "+3σ 계단 — 4~16블록 100.0 %, 18블록 99.0 % · 문턱 31.0 은 99.5 % 문턱(25.2)보다 높게 잡아 드리프트 창 오탐(0.5 %)을 눌렀다",
            all(p3[str(c0)]["detect_pct"] == 100.0 for c0 in (4, 6, 8, 10, 12, 14, 16))
            and p3["18"]["detect_pct"] >= 98.0,
            {k: v["detect_pct"] for k, v in p3.items()},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 폐루프 — 5정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen, pol):
        return _loop(res, scen, pol)

    checks = [
        (
            "정상 — CAUSE_K_F1200 0.1355 % = TRACK 0.1355 = TRACK_SPLIT 0.1355 (추적 0 %) · NAIVE 0.1359 · TRACK_NG 는 0.1348 지만 동결 1.52 % (CAUSE 0.23 %) — 게이트 없는 추적은 거짓 동결을 늘린다",
            L("null", "TRACK_F1200")["alarm_pct"]
            == L("null", "CAUSE_K_F1200")["alarm_pct"]
            and L("null", "TRACK_SPLIT_F1200")["alarm_pct"]
            == L("null", "CAUSE_K_F1200")["alarm_pct"]
            and L("null", "TRACK_NG_F1200")["freeze_pct"] >= 1.0
            and L("null", "CAUSE_K_F1200")["freeze_pct"] <= 0.3,
            {
                p: (L("null", p)["alarm_pct"], L("null", p)["freeze_pct"])
                for p in F29.LOOP_POL
            },
        ),
        (
            "드리프트 δ=0.002 — CAUSE_K_F1200 0.2685 %(거짓 동결 0.43 %) → TRACK 0.2391 %(동결 0.04 %) — 거짓 동결된 드리프트도 추적이 정리한다",
            abs(L("drift_002", "CAUSE_K_F1200")["alarm_pct"] - 0.2685) < 0.003
            and abs(L("drift_002", "TRACK_F1200")["alarm_pct"] - 0.2391) < 0.003
            and L("drift_002", "TRACK_F1200")["freeze_pct"] <= 0.05,
            {
                p: (L("drift_002", p)["alarm_pct"], L("drift_002", p)["freeze_pct"])
                for p in ("CAUSE_K_F1200", "TRACK_F1200", "NAIVE_F1200")
            },
        ),
        (
            "드리프트 δ=0.004 · 분산 드리프트 — 모두 0.9442 / 0.2801 % 그대로, 동결 0 % (추적할 동결이 없다)",
            all(
                L("drift_004", p)["alarm_pct"]
                == L("drift_004", "CAUSE_K_F1200")["alarm_pct"]
                for p in F29.LOOP_POL
            )
            and all(
                L("var_drift", p)["alarm_pct"]
                == L("var_drift", "CAUSE_K_F1200")["alarm_pct"]
                for p in ("TRACK_F1200", "TRACK_SPLIT_F1200")
            ),
            {
                p: L("drift_004", p)["alarm_pct"]
                for p in ("CAUSE_K_F1200", "TRACK_F1200")
            },
        ),
        (
            "순수 계단 +2σ — CAUSE_K_F1200 1.3333 %(late 4.5556 · 검출 100 · 재동결 1.0) vs TRACK 1.3373 %(late 4.5333 · gate 0.2 % · 추적 몫 1.7 %) — 게이트가 꺼져 28편 그대로. NAIVE 는 0.5928 %(late 0.8889 · 검출 90.0 · unfreeze 5.92) 계단을 흡수",
            abs(
                L("step", "TRACK_F1200")["alarm_pct"]
                - L("step", "CAUSE_K_F1200")["alarm_pct"]
            )
            <= 0.02
            and abs(L("step", "TRACK_F1200")["late_alarm_pct"] - 4.5333) < 0.03
            and L("step", "TRACK_F1200")["gate_on_checks_pct"] <= 1.0
            and L("step", "CAUSE_K_F1200")["late_alarm_pct"] >= 4.4
            and L("step", "NAIVE_F1200")["late_alarm_pct"] <= 1.0
            and L("step", "NAIVE_F1200")["detect_200_pct"] <= 92.0
            and L("step", "NAIVE_F1200")["unfreezes_per_episode"] >= 4.0,
            {
                p: (
                    L("step", p)["alarm_pct"],
                    L("step", p)["late_alarm_pct"],
                    L("step", p)["detect_200_pct"],
                    L("step", p)["unfreezes_per_episode"],
                )
                for p in (
                    "CAUSE_K_F1200",
                    "TRACK_F1200",
                    "TRACK_NG_F1200",
                    "NAIVE_F1200",
                )
            },
        ),
        (
            "계단 뒤 회복(800틱) — CAUSE 1.0475 %(late 5.2444) vs TRACK 1.0971 %(late 5.2278 · gate 0.5 % · 추적 몫 4.4 %) 로 +0.05 %p · NAIVE 0.3601 %(late 0.8833) · TRACK_NG 1.6054 %",
            abs(L("step_clear", "CAUSE_K_F1200")["alarm_pct"] - 1.0475) < 0.005
            and abs(L("step_clear", "TRACK_F1200")["alarm_pct"] - 1.0971) < 0.005
            and abs(L("step_clear", "TRACK_F1200")["late_alarm_pct"] - 5.2278) < 0.03
            and L("step_clear", "NAIVE_F1200")["late_alarm_pct"] <= 1.0,
            {
                p: (
                    L("step_clear", p)["alarm_pct"],
                    L("step_clear", p)["late_alarm_pct"],
                )
                for p in (
                    "CAUSE_K_F1200",
                    "TRACK_F1200",
                    "TRACK_NG_F1200",
                    "NAIVE_F1200",
                )
            },
        ),
        (
            "드리프트 위 계단의 알람 부풂이 꺼진다 — CAUSE_K_F1200 13.7565 %(300~600틱 37.6833 %) → TRACK 1.2457 %(4.5000 %) — 전체 11.0배·가시 창 8.4배 감소, 순수 계단 late 4.53 % 와 같아진다 · gate 94.0 % · 추적 몫 100 % · 재동결 1.0 · 재동결 뒤 0.1671 %(CAUSE 와 같다)",
            abs(L("drift_step", "CAUSE_K_F1200")["alarm_pct"] - 13.7565) < 0.05
            and abs(L("drift_step", "CAUSE_K_F1200")["late_alarm_pct"] - 37.6833) < 0.05
            and abs(L("drift_step", "TRACK_F1200")["alarm_pct"] - 1.2457) < 0.01
            and abs(L("drift_step", "TRACK_F1200")["late_alarm_pct"] - 4.5) < 0.05
            and L("drift_step", "TRACK_F1200")["alarm_pct"]
            <= 0.1 * L("drift_step", "CAUSE_K_F1200")["alarm_pct"]
            and L("drift_step", "TRACK_F1200")["late_alarm_pct"]
            <= 0.15 * L("drift_step", "CAUSE_K_F1200")["late_alarm_pct"]
            and L("drift_step", "TRACK_F1200")["gate_on_checks_pct"] >= 90.0
            and L("drift_step", "TRACK_F1200")["track_share_pct"] == 100.0
            and L("drift_step", "TRACK_F1200")["refreezes_per_episode"] == 1.0
            and abs(L("drift_step", "TRACK_F1200")["post_refreeze_alarm_pct"] - 0.1671)
            < 0.01,
            {
                p: (
                    L("drift_step", p)["alarm_pct"],
                    L("drift_step", p)["late_alarm_pct"],
                )
                for p in (
                    "CAUSE_K_F1200",
                    "TRACK_F1200",
                    "TRACK_NG_F1200",
                    "NAIVE_F1200",
                )
            },
        ),
        (
            "드리프트 위 계단 조기 검출(계단+200틱) 100.0 → 96.67 %(2/60) — 드리프트가 보태던 알람이 빠져 2σ 계단 단독 알람률로 돌아간 몫(대가). 300~600틱 가시성은 4.5000 % 로 남는다",
            L("drift_step", "CAUSE_K_F1200")["detect_200_pct"] == 100.0
            and abs(L("drift_step", "TRACK_F1200")["detect_200_pct"] - 96.67) < 0.05
            and L("drift_step", "TRACK_F1200")["median_delay"] <= 10.0,
            {
                p: (
                    L("drift_step", p)["detect_200_pct"],
                    L("drift_step", p)["median_delay"],
                    L("drift_step", p)["late_alarm_pct"],
                )
                for p in ("CAUSE_K_F1200", "TRACK_F1200")
            },
        ),
        (
            "3W 차분(NAIVE) 추적은 동결 자체를 무너뜨린다 — 드리프트 위 계단 3.2047 %(unfreeze 4.62회 · 재동결 0) vs TRACK 1.2457 %(unfreeze 0) · 순수 계단 late 0.8889 %(흡수)",
            L("drift_step", "NAIVE_F1200")["alarm_pct"] >= 3.0
            and L("drift_step", "NAIVE_F1200")["unfreezes_per_episode"] >= 4.0
            and L("drift_step", "TRACK_F1200")["unfreezes_per_episode"] == 0.0
            and L("step", "NAIVE_F1200")["late_alarm_pct"] <= 1.0,
            {
                p: (
                    L("drift_step", p)["alarm_pct"],
                    L("drift_step", p)["unfreezes_per_episode"],
                )
                for p in ("TRACK_F1200", "NAIVE_F1200")
            },
        ),
        (
            "두 번째 계단(1,600틱 뒤) — CAUSE/TRACK/TRACK_SPLIT 모두 2.5609 % · late2 4.4222 % · 검출2 100.0 % · 겹침 0 % · 분할 0회 (이 씨드에선 겹침 없음) · NAIVE 검출2 90.0 % · late2 0.8056 %",
            abs(L("step_two", "CAUSE_K_F1200")["alarm_pct"] - 2.5609) < 0.01
            and L("step_two", "TRACK_F1200")["alarm_pct"]
            == L("step_two", "CAUSE_K_F1200")["alarm_pct"]
            and L("step_two", "TRACK_SPLIT_F1200")["detect2_200_pct"] == 100.0
            and L("step_two", "TRACK_SPLIT_F1200")["overlap_pct"] == 0.0
            and L("step_two", "NAIVE_F1200")["detect2_200_pct"] <= 90.0
            and L("step_two", "NAIVE_F1200")["late2_alarm_pct"] <= 1.0,
            {
                p: (
                    L("step_two", p)["alarm_pct"],
                    L("step_two", p)["detect2_200_pct"],
                    L("step_two", p)["late2_alarm_pct"],
                )
                for p in (
                    "CAUSE_K_F1200",
                    "TRACK_F1200",
                    "TRACK_SPLIT_F1200",
                    "NAIVE_F1200",
                )
            },
        ),
        (
            "분할 가드는 드리프트 동결에서 오작동하지 않는다 — TRACK 과 TRACK_SPLIT 이 8시나리오 모두 소수점까지 같다(분할 재동결 0회) — 드리프트 창 오탐 0.5 % 수준",
            all(
                L(s, "TRACK_F1200")["alarm_pct"]
                == L(s, "TRACK_SPLIT_F1200")["alarm_pct"]
                for s in F29.LOOP_SCEN
            )
            and all(
                L(s, "TRACK_SPLIT_F1200")["split_refreezes_per_episode"] == 0.0
                for s in F29.LOOP_SCEN
            ),
            {
                s: (
                    L(s, "TRACK_F1200")["alarm_pct"],
                    L(s, "TRACK_SPLIT_F1200")["alarm_pct"],
                )
                for s in F29.LOOP_SCEN
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 경계 — 재동결 창과 두 번째 계단
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    def B(gap, pol):
        return _bnd(res, gap, pol)

    checks = [
        (
            "gap 1,100틱 — 재동결 창 [t_ref−200, t_ref] 에 2차 계단이 든 스트림 100 %: 28편식 재동결(TRACK) late2 0.0889 %(흡수) → 분할 가드(SPLIT) late2 4.2556 % · 분할 재동결 1.0회 · 검출2 100.0 % · 전체 알람 3.0982 → 4.2221 %",
            B(1100, "TRACK_F1200")["overlap_pct"] == 100.0
            and B(1100, "TRACK_F1200")["late2_alarm_pct"] <= 0.15
            and B(1100, "TRACK_SPLIT_F1200")["late2_alarm_pct"] >= 4.0
            and B(1100, "TRACK_SPLIT_F1200")["split_refreezes_per_episode"] == 1.0
            and B(1100, "TRACK_SPLIT_F1200")["detect2_200_pct"] == 100.0
            and abs(B(1100, "TRACK_SPLIT_F1200")["alarm_pct"] - 4.2221) < 0.02,
            {
                p: (
                    B(1100, p)["late2_alarm_pct"],
                    B(1100, p)["alarm_pct"],
                    B(1100, p)["split_refreezes_per_episode"],
                )
                for p in ("CAUSE_K_F1200", "TRACK_F1200", "TRACK_SPLIT_F1200")
            },
        ),
        (
            "gap 1,200틱 — 겹침 100 %: TRACK late2 0.5056 %(부분 흡수) → SPLIT late2 4.4889 % · 분할 재동결 0.83회 · 검출2 100.0 % · 전체 알람 1.8486 → 2.8554 %",
            B(1200, "TRACK_F1200")["overlap_pct"] == 100.0
            and B(1200, "TRACK_F1200")["late2_alarm_pct"] <= 0.7
            and B(1200, "TRACK_SPLIT_F1200")["late2_alarm_pct"] >= 4.2
            and B(1200, "TRACK_SPLIT_F1200")["split_refreezes_per_episode"] >= 0.7
            and abs(B(1200, "TRACK_SPLIT_F1200")["alarm_pct"] - 2.8554) < 0.02,
            {
                p: (
                    B(1200, p)["late2_alarm_pct"],
                    B(1200, p)["alarm_pct"],
                    B(1200, p)["split_refreezes_per_episode"],
                )
                for p in ("CAUSE_K_F1200", "TRACK_F1200", "TRACK_SPLIT_F1200")
            },
        ),
        (
            "gap 1,300~1,500틱 — 2차 계단이 창 뒤(after 100 %): 가드는 켜지지 않는다(분할 0회) · late2 5.0444 / 4.9056 / 4.7056 % · 검출2 100.0 / 98.33 / 100.0 % · 전체 알람도 추적만 쓰는 TRACK 과 같다",
            all(
                B(g, "TRACK_SPLIT_F1200")["after_refreeze_pct"] == 100.0
                for g in (1300, 1400, 1500)
            )
            and all(
                B(g, "TRACK_SPLIT_F1200")["split_refreezes_per_episode"] == 0.0
                for g in (1300, 1400, 1500)
            )
            and all(
                B(g, "TRACK_SPLIT_F1200")["alarm_pct"]
                == B(g, "TRACK_F1200")["alarm_pct"]
                for g in (1300, 1400, 1500)
            )
            and all(
                B(g, "TRACK_SPLIT_F1200")["late2_alarm_pct"] >= 4.5
                for g in (1300, 1400, 1500)
            ),
            {
                g: (
                    B(g, "TRACK_SPLIT_F1200")["late2_alarm_pct"],
                    B(g, "TRACK_SPLIT_F1200")["detect2_200_pct"],
                )
                for g in (1300, 1400, 1500)
            },
        ),
        (
            "gap 1,000틱 — 창 앞(before 100 %): 가드로 못 잡는 앞 경계. 재동결이 2차 계단을 통째로 흡수해 late2 0.1667 % · 검출2 100.0 %(지연 0틱) · gap 알람 4.84 % — 244틱만 보이고 흡수된다(한계)",
            B(1000, "TRACK_SPLIT_F1200")["before_window_pct"] == 100.0
            and B(1000, "TRACK_SPLIT_F1200")["late2_alarm_pct"] <= 0.25
            and B(1000, "TRACK_SPLIT_F1200")["split_refreezes_per_episode"] == 0.0
            and B(1000, "TRACK_SPLIT_F1200")["gap_alarm_pct"] >= 4.5,
            {
                p: (B(1000, p)["late2_alarm_pct"], B(1000, p)["gap_alarm_pct"])
                for p in ("CAUSE_K_F1200", "TRACK_SPLIT_F1200")
            },
        ),
        (
            "가시성의 대가 — 겹침에서 2차 계단이 다음 수명(F=1200) 동안 4.5 %/틱로 보이므로 전체 알람이 gap 1,100 3.0982→4.2221 % · gap 1,200 1.8486→2.8554 % 로 오른다(조용함 대신 흡수하지 않음)",
            B(1100, "TRACK_SPLIT_F1200")["alarm_pct"]
            > B(1100, "TRACK_F1200")["alarm_pct"] + 0.5
            and B(1200, "TRACK_SPLIT_F1200")["alarm_pct"]
            > B(1200, "TRACK_F1200")["alarm_pct"] + 0.5,
            {
                g: (
                    B(g, "TRACK_F1200")["alarm_pct"],
                    B(g, "TRACK_SPLIT_F1200")["alarm_pct"],
                )
                for g in (1100, 1200)
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    (
        "slope",
        "평행선 회귀 기울기 추정기 — 계단 오염 · 드리프트 회복 · 게이트",
        slope_gate,
    ),
    ("split", "재동결 창 분할 검정 — 문턱 · 위치별 검출력", split_gate),
    ("loop", "폐루프 — 5정책 × 8시나리오 (추적 · 분할 가드)", loop_gate),
    ("boundary", "경계 — 재동결 창과 두 번째 계단", boundary_gate),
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
        "--json", required=True, help="freeze_drift_est.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("29편 게이트 — 동결 중 드리프트 성분 분리 추정 · 분할 재동결")
    lines.append(
        f"종합: {ev['passed']}/{ev['total']} · {'GREEN' if ev['green'] else 'RED'}"
    )
    for key, label, _ in SECTIONS:
        s = ev["sections"][key]
        lines.append("")
        lines.append(
            f"[{key}] {label} — {s['passed']}/{s['total']} {'GREEN' if s['green'] else 'RED'}"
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
