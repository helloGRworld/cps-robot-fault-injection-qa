"""27편 게이트 — 알람 원인별 적응 리드 타임 · 보류 재시도 정책을 한 화면에.

  · setup      — 환경 · 상수(W 200 · V 100 · L 300 · 블록 10×80 = 800 · 진단 주기 25 ·
                 임계값 T_step 20 · var 1.30 · T_lin 20 · CLEAR_THR 12.59) · 표본 · 결정론
  · diagnose   — 정상 교정(q99 T_lin 18.7 · T_step 18.1 · var 1.226 < 임계값) · 정상 99.2 % ·
                 드리프트 96.2~100 % · 분산 80.7~100 % · 계단 +25틱 94.8 %
  · allocation — 드리프트: STD 300틱 4.03 % → SHRINK·V0 200틱 0.497 % · 분산: STD 1.94 % →
                 재척도(리드 0) 0.714 % · 계단: STD 는 승격 뒤 0.074 % 로 흡수, 동결은 4.755 % 유지
  · retry      — 계단이 홀드아웃에서 시작: RESTART 100 % · SLIDE 100 % · EXTEND 49.7 % ·
                 CAUSE 13.0 % · 창 안 계단은 100 % 통과 · 드리프트 δ=0.012 EXTEND 85 % vs CAUSE 100 %
  · loop       — 6정책 × 6시나리오: 정상 CAUSE 0.1199 %(승격 3회·부하 19.5 %) ·
                 드리프트 0.002 0.2337 % vs ADAPT 0.588 % · 0.004 0.9804 % vs 4.2054 % ·
                 분산 0.2645 % vs 0.3859 % · 계단 유지 4.3889 % vs 0.85 % · 회복 뒤 재장전 381.5틱

    python3 experiments/physical_ai/gate27.py --json reports/physical-ai-day27/run.json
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
    from experiments.physical_ai import cause_lead_time as C27
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import cause_lead_time as C27  # type: ignore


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


def _rt(res: dict[str, Any], scen: str, pol: str) -> dict[str, Any]:
    return res["retry"]["rows"][scen][pol]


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

    z = C27.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, C27.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(C27.D25.d2_with_true_cov(z).mean()), 6),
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
            "상수 — W 200 · V 100 · 리드 타임 L 300 · 임계값 24.1625 · 진단 블록 10틱×80 = 800 · 분산비 창 100 · 진단 주기 25틱",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["h_var"] == 100
            and c["check_c"] == 25,
            f"thr {c['thr_w200']} · block {c['blk_l']}×{c['blk_b']} · h_var {c['h_var']} · check {c['check_c']}",
        ),
        (
            "분류 임계값 — T_step 20 · 분산비 1.30 · T_lin 20 · 동결 기준 CLEAR_Q 50틱 · CLEAR_THR 12.59(χ²₆ 95 %) · 연속 2회 · 홀드아웃 h=1",
            abs(c["th_step"] - 20.0) < 1e-9
            and abs(c["th_var"] - 1.30) < 1e-9
            and abs(c["th_drift"] - 20.0) < 1e-9
            and c["clear_q"] == 50
            and abs(c["clear_thr"] - 12.59) < 0.01
            and c["clear_hold"] == 2
            and c["h_allow"] == 1
            and c["a_min"] == 500,
            f"th_step {c['th_step']} · th_var {c['th_var']} · th_drift {c['th_drift']} · clear_thr {c['clear_thr']}",
        ),
        (
            "R 상관행렬 양정치(고유값 0.27~1.88) · (R⁻¹)₀₀ = 1.3836 · AR(1) φ=0.6 검증 lag1 0.600 · v_블록 1.7347 · v_W 1.851",
            s["r_eig"][0] > 0.25
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and abs(c["rinv00"] - 1.3836) < 1e-3
            and abs(s["ar1_check"]["lag1"] - 0.6) < 0.02
            and abs(c["v_blk"] - 1.7347) < 1e-3,
            f"eig {s['r_eig'][0]}~{s['r_eig'][-1]} · rinv00 {c['rinv00']} · lag1 {s['ar1_check']['lag1']} · v_blk {c['v_blk']}",
        ),
        (
            "표본 — 진단 7,500(10시나리오×600 + 교정 1,500) · 배분 1,440,000 틱 · 재시도 1,500 에피소드 · 폐루프 9,936,000 틱(6정책×6시나리오×60×4,600)",
            smp["diagnose"] == 7500
            and smp["allocation"] == 1440000
            and smp["retry"] == 1500
            and smp["loop_ticks"] == 9936000
            and s["sizes"]["n_policies"] == 6
            and s["sizes"]["n_scenarios"] == 6,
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
# B. 원인 진단기
# ═══════════════════════════════════════════════════════════════════════════
def diagnose_gate(res: dict[str, Any]) -> dict[str, Any]:
    dg = res["diagnose"]
    cal, sc = dg["calibration"], dg["scenarios"]
    checks = [
        (
            "정상 교정 — 1,500표본 99 % 분위 T_lin 18.72 · T_step 18.05 · var 1.226 이 모두 임계값(20·20·1.30) 아래 · 정상 오분류 0.47 / 0.73 / 0.33 %",
            cal["tlin"]["q99"] < 20.0
            and cal["tstep"]["q99"] < 20.0
            and cal["var"]["q99"] < 1.30
            and cal["tlin"]["fp_pct"] < 1.0
            and cal["tstep"]["fp_pct"] < 1.0
            and cal["var"]["fp_pct"] < 1.0,
            {k: (v["q99"], v["threshold"], v["fp_pct"]) for k, v in cal.items()},
        ),
        (
            "정상 스트림은 NONE 99.2 % (DRIFT 0.5 · VARIANCE 0.2 · STEP 0.2) — 정확도 99.2 %",
            sc["null"]["accuracy"] >= 98.0 and sc["null"]["pred"]["NONE"] >= 98.0,
            sc["null"]["pred"],
        ),
        (
            "드리프트 — δ=0.001 96.2 % · 0.002 100 % · 0.004 99.8 % DRIFT (T_lin 중앙값 38.9 → 141.8 → 550.2)",
            sc["drift_0.001"]["accuracy"] >= 95.0
            and sc["drift_0.002"]["accuracy"] >= 99.0
            and sc["drift_0.004"]["accuracy"] >= 99.0
            and sc["drift_0.004"]["tlin_median"] >= 400.0,
            {
                k: (sc[k]["accuracy"], sc[k]["tlin_median"])
                for k in ("drift_0.001", "drift_0.002", "drift_0.004")
            },
        ),
        (
            "분산 드리프트 — κ=0.0002 80.7 % · 0.0004 99.2 % · 0.0008 100.0 % VARIANCE (var 중앙값 1.44 → 1.93 → 3.29) · STEP 오분류 0 %",
            sc["var_0.0002"]["accuracy"] >= 75.0
            and sc["var_0.0004"]["accuracy"] >= 99.0
            and sc["var_0.0008"]["accuracy"] >= 99.5
            and sc["var_0.0008"]["pred"]["STEP"] <= 1.0
            and sc["var_0.0004"]["var_median"] >= 1.8,
            {
                k: (sc[k]["accuracy"], sc[k]["var_median"])
                for k in ("var_0.0002", "var_0.0004", "var_0.0008")
            },
        ),
        (
            "계단 — 시작 +10틱 76.5 % · +25틱 94.8 % · +50틱 90.0 % STEP (T_step 중앙값 28.8 → 58.1 → 122.0)",
            sc["step_10"]["accuracy"] >= 75.0
            and sc["step_25"]["accuracy"] >= 92.0
            and sc["step_50"]["accuracy"] >= 88.0
            and sc["step_25"]["tstep_median"] >= 50.0,
            {
                k: (sc[k]["accuracy"], sc[k]["tstep_median"])
                for k in ("step_10", "step_25", "step_50")
            },
        ),
        (
            "계단 +50틱의 10.0 % 는 VARIANCE 로 읽힌다 — 계단이 100틱 분산 창 한가운데 걸치면 분산이 부푼다(한계로 기록)",
            sc["step_50"]["pred"]["VARIANCE"] >= 8.0
            and sc["step_50"]["pred"]["STEP"] >= 85.0,
            sc["step_50"]["pred"],
        ),
        (
            "분류 경계 — var 우선(VARIANCE) · 계단 우선(STEP) · 그다음 드리프트 · 어느 것도 아니면 NONE, 분산비로 나눈 스케일 보정",
            _classify_probe(),
            "classify() 프로브 4건",
        ),
    ]
    return _pack(checks)


def _classify_probe() -> bool:
    import numpy as np

    tl = np.array([0.0, 0.0, 30.0, 60.0, 0.0])
    ts = np.array([0.0, 30.0, 0.0, 60.0, 0.0])
    va = np.array([1.0, 1.0, 1.0, 3.0, 1.4])
    pr = C27.classify(tl, ts, va)
    return bool(
        pr[0] == C27.PRED_NONE
        and pr[1] == C27.PRED_STEP
        and pr[2] == C27.PRED_DRIFT
        and pr[3] == C27.PRED_VAR
        and pr[4] == C27.PRED_VAR
    )


# ═══════════════════════════════════════════════════════════════════════════
# C. 예산 배분 해부
# ═══════════════════════════════════════════════════════════════════════════
def allocation_gate(res: dict[str, Any]) -> dict[str, Any]:
    rows = res["allocation"]["rows"]
    nl, dr, vr, st = rows["null"], rows["drift"], rows["var"], rows["step"]
    checks = [
        (
            "정상 — STD 리드 300틱에 0.117 % · 승격 뒤 300틱 0.125 % (NONE 원인은 STD 그대로)",
            abs(nl["std"]["lead_alarm_pct"] - 0.1167) < 0.02
            and 0.05 <= nl["std"]["post_alarm_pct"] <= 0.2
            and nl["cause"]["plan"] == "NONE_STD"
            and nl["cause"]["lead_ticks"] == 300,
            (nl["std"]["lead_alarm_pct"], nl["std"]["post_alarm_pct"]),
        ),
        (
            "드리프트 δ=0.005 — STD HOLD 300틱 4.03 % → DRIFT 계획(SHRINK·V0) 200틱 0.497 %, 리드 타임 300→200틱",
            dr["std"]["lead_alarm_pct"] >= 3.5
            and dr["cause"]["lead_alarm_pct"] <= 0.7
            and dr["cause"]["lead_ticks"] == 200
            and dr["cause"]["plan"].startswith("DRIFT_SHRINK"),
            (dr["std"]["lead_alarm_pct"], dr["cause"]["lead_alarm_pct"]),
        ),
        (
            "드리프트 승격 뒤 300틱 — STD 2.828 % vs DRIFT 계획 0.986 % (새 기준선이 절반 이상 일찍 선다)",
            dr["std"]["post_alarm_pct"] >= 2.0 and dr["cause"]["post_alarm_pct"] <= 1.2,
            (dr["std"]["post_alarm_pct"], dr["cause"]["post_alarm_pct"]),
        ),
        (
            "분산 드리프트 κ=0.0006 — STD 300틱 1.942 % → 재척도(리드 0틱) 뒤 300틱 0.714 % (분산비 평균 1.198 로 공분산만 다시 맞춤)",
            vr["std"]["lead_alarm_pct"] >= 1.5
            and vr["cause"]["post_alarm_pct"] <= 0.9
            and vr["cause"]["lead_ticks"] == 0
            and vr["cause"]["plan"].startswith("VAR_RESCALE")
            and 1.1 <= vr["cause"]["var_stat_mean"] <= 1.3,
            (
                vr["std"]["lead_alarm_pct"],
                vr["cause"]["post_alarm_pct"],
                vr["cause"]["var_stat_mean"],
            ),
        ),
        (
            "계단 +2σ(트리거+50틱) — STD 는 리드 중 3.983 % 를 본 뒤 승격하고 고장을 흡수(승격 뒤 0.074 %) · 동결은 4.755 % 를 그대로 보인다",
            st["std"]["post_alarm_pct"] <= 0.15
            and st["cause"]["after_step_alarm_pct"] >= 4.0
            and st["cause"]["plan"].startswith("STEP_FREEZE")
            and st["cause"]["lead_ticks"] == 0,
            (st["std"]["post_alarm_pct"], st["cause"]["after_step_alarm_pct"]),
        ),
        (
            "같은 계단 알람 4.755 % — STD 의 리드 중 알람과 동결의 알람이 같다(같은 옛 기준선을 그대로 쓰므로) · STD 리드 300틱 vs 동결 0틱",
            st["std"]["after_step_alarm_pct"] == st["cause"]["after_step_alarm_pct"]
            and st["std"]["lead_ticks"] == 300
            and st["cause"]["lead_ticks"] == 0,
            (st["std"]["after_step_alarm_pct"], st["cause"]["after_step_alarm_pct"]),
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 보류 재시도
# ═══════════════════════════════════════════════════════════════════════════
def retry_gate(res: dict[str, Any]) -> dict[str, Any]:
    r = res["retry"]["rows"]
    nu, sv, sw, d8, d12 = (
        r["null"],
        r["step_verify"],
        r["step_window"],
        r["drift_008"],
        r["drift_012"],
    )
    checks = [
        (
            "정상에서는 거절이 드물다 — 네 정책 모두 100 % 승격 · 중앙값 300틱(첫 검증 통과), 평균 시도 1.01회 이하",
            all(
                nu[p]["promoted_pct"] == 100.0 and nu[p]["median_ticks"] == 300.0
                for p in nu
            )
            and nu["RESTART"]["mean_attempts"] <= 1.02,
            {p: nu[p]["promoted_pct"] for p in nu},
        ),
        (
            "계단이 홀드아웃 첫 틱에 시작되면 재시도 3종은 결국 계단을 흡수한다 — RESTART 100 %(600틱) · SLIDE 100 %(400틱) · EXTEND 49.7 %(500틱)",
            sv["RESTART"]["promoted_pct"] == 100.0
            and sv["RESTART"]["median_ticks"] == 600.0
            and sv["SLIDE"]["promoted_pct"] == 100.0
            and sv["SLIDE"]["median_ticks"] == 400.0
            and 40.0 <= sv["EXTEND"]["promoted_pct"] <= 60.0,
            {
                p: (sv[p]["promoted_pct"], sv[p]["median_ticks"])
                for p in ("RESTART", "SLIDE", "EXTEND")
            },
        ),
        (
            "거절 시점에 원인을 다시 보는 CAUSE — STEP 이면 동결해 13.0 % 만 승격(첫 검증을 우연히 통과한 몫) · 87 % 는 계단을 안고 가지 않는다",
            sv["CAUSE"]["promoted_pct"] <= 20.0
            and sv["CAUSE"]["median_ticks"] == 300.0
            and sv["CAUSE"]["promoted_pct"] < sv["EXTEND"]["promoted_pct"] - 20.0,
            (sv["CAUSE"]["promoted_pct"], sv["EXTEND"]["promoted_pct"]),
        ),
        (
            "후보 창 안에서 시작된 계단은 후보 창 자체가 오염돼 검증을 통과한다 — 네 정책 모두 100 %(CAUSE 99.7 %) 300틱 (26편과 같은 한계)",
            all(
                sw[p]["promoted_pct"] >= 99.5 and sw[p]["median_ticks"] == 300.0
                for p in sw
            ),
            {p: sw[p]["promoted_pct"] for p in sw},
        ),
        (
            "드리프트에서 EXTEND 는 조용한 블록을 기다리며 승격을 잃는다 — δ=0.012 EXTEND 85.0 % vs CAUSE 100 % · δ=0.008 EXTEND 95.0 % vs 100 %",
            d12["EXTEND"]["promoted_pct"] <= 88.0
            and d12["CAUSE"]["promoted_pct"] == 100.0
            and d8["EXTEND"]["promoted_pct"] <= 96.0
            and d8["CAUSE"]["promoted_pct"] == 100.0,
            {
                "d012": (d12["EXTEND"]["promoted_pct"], d12["CAUSE"]["promoted_pct"]),
                "d008": (d8["EXTEND"]["promoted_pct"], d8["CAUSE"]["promoted_pct"]),
            },
        ),
        (
            "거절 뒤 승격까지 — RESTART 600틱 · SLIDE 400틱 · 평균 시도 1.88회(같은 거절이라도 창을 밀면 200틱 빠르다)",
            sv["RESTART"]["median_ticks"] - sv["SLIDE"]["median_ticks"] == 200.0
            and abs(sv["RESTART"]["mean_attempts"] - 1.88) < 0.05,
            (
                sv["RESTART"]["mean_attempts"],
                sv["RESTART"]["median_ticks"],
                sv["SLIDE"]["median_ticks"],
            ),
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 폐루프
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen, pol):
        return _loop(res, scen, pol)

    checks = [
        (
            "정상 — CAUSE 알람 0.1199 % · 승격 3.0회 · 수집 부하 19.5 % vs FIXED 0.1203 % · 12.88회 · 86.7 % (같은 오탐을 1/10 의 수집 예산으로)",
            L("null", "CAUSE")["alarm_pct"] <= 0.13
            and L("null", "FIXED_PROACTIVE")["alarm_pct"] <= 0.13
            and abs(L("null", "CAUSE")["promotions_per_episode"] - 3.0) < 0.1
            and L("null", "FIXED_PROACTIVE")["promotions_per_episode"] >= 12.0
            and L("null", "CAUSE")["duty_pct"] <= 25.0
            and L("null", "FIXED_PROACTIVE")["duty_pct"] >= 80.0,
            {
                "CAUSE": (
                    L("null", "CAUSE")["alarm_pct"],
                    L("null", "CAUSE")["promotions_per_episode"],
                    L("null", "CAUSE")["duty_pct"],
                ),
                "FIXED": (
                    L("null", "FIXED_PROACTIVE")["alarm_pct"],
                    L("null", "FIXED_PROACTIVE")["promotions_per_episode"],
                    L("null", "FIXED_PROACTIVE")["duty_pct"],
                ),
            },
        ),
        (
            "드리프트 δ=0.002 — NEVER 62.78 % · ADAPT 0.588 % · CAUSE 0.2337 % (SHRINK·V0 로 리드 타임을 줄여 2.5배 ↓)",
            L("drift_002", "NEVER")["alarm_pct"] >= 55.0
            and L("drift_002", "CAUSE")["alarm_pct"] <= 0.30
            and L("drift_002", "CAUSE")["alarm_pct"]
            <= 0.5 * L("drift_002", "ADAPT_PROACTIVE")["alarm_pct"],
            {
                p: L("drift_002", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE")
            },
        ),
        (
            "드리프트 δ=0.004 — ADAPT(=FIXED) 4.2054 % → CAUSE 0.9804 % (4.3배 ↓), NEVER 81.87 %",
            L("drift_004", "ADAPT_PROACTIVE")["alarm_pct"] >= 3.5
            and L("drift_004", "CAUSE")["alarm_pct"] <= 1.2
            and L("drift_004", "NEVER")["alarm_pct"] >= 75.0,
            {
                p: L("drift_004", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE")
            },
        ),
        (
            "분산 드리프트 — NEVER 3.4775 % · ADAPT 0.3859 % → CAUSE 0.2645 % (재척도 1.73회) · FIXED 0.2228 %(수집 86.7 % 로 산 것)",
            L("var_drift", "CAUSE")["alarm_pct"] <= 0.30
            and L("var_drift", "CAUSE")["alarm_pct"]
            < L("var_drift", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("var_drift", "CAUSE")["rescales_per_episode"] >= 1.0
            and L("var_drift", "NEVER")["alarm_pct"] >= 3.0,
            {
                p: L("var_drift", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE", "FIXED_PROACTIVE")
            },
        ),
        (
            "계단 — 검출 100 %(지연 중앙값 13.5틱) · 고장 뒤 300~600틱 알람 CAUSE 4.3889 % vs ADAPT 0.85 % · FIXED 0.4167 % (동결은 고장을 안고 가지 않는다)",
            L("step", "CAUSE")["detect_200_pct"] == 100.0
            and L("step", "CAUSE")["late_alarm_pct"] >= 3.5
            and L("step", "ADAPT_PROACTIVE")["late_alarm_pct"] <= 1.0
            and L("step", "FIXED_PROACTIVE")["late_alarm_pct"] <= 0.6
            and L("step", "CAUSE")["freeze_pct"] >= 40.0,
            {
                p: L("step", p)["late_alarm_pct"]
                for p in ("NEVER", "FIXED_PROACTIVE", "ADAPT_PROACTIVE", "CAUSE")
            },
        ),
        (
            "절제(동결만 끔) — CAUSE_NO_FREEZE 는 계단 뒤 0.7278 % 로 떨어진다: 계단을 남기는 것은 동결의 몫 · CAUSE_NO_PLAN 계단 뒤 4.8833 %(계획은 계단과 무관)",
            L("step", "CAUSE_NO_FREEZE")["late_alarm_pct"] <= 1.0
            and L("step", "CAUSE_NO_FREEZE")["freeze_pct"] == 0.0
            and L("step", "CAUSE_NO_PLAN")["late_alarm_pct"] >= 4.0,
            {
                "CAUSE_NO_FREEZE": L("step", "CAUSE_NO_FREEZE")["late_alarm_pct"],
                "CAUSE_NO_PLAN": L("step", "CAUSE_NO_PLAN")["late_alarm_pct"],
            },
        ),
        (
            "계단이 끝나고 회복하면 — CAUSE 동결 18.83 % · 계단 뒤 알람 4.2667 % · 회복 뒤 재장전 381.5틱 · 회복 뒤 알람 0.1181 % (ADAPT 395.0틱·0.1615 %)",
            L("step_clear", "CAUSE")["rearm_ticks_median"] is not None
            and L("step_clear", "CAUSE")["rearm_ticks_median"] <= 450.0
            and L("step_clear", "CAUSE")["post_clear_alarm_pct"] <= 0.2
            and L("step_clear", "CAUSE")["late_alarm_pct"] >= 3.5,
            (
                L("step_clear", "CAUSE")["rearm_ticks_median"],
                L("step_clear", "CAUSE")["post_clear_alarm_pct"],
                L("step_clear", "CAUSE")["late_alarm_pct"],
            ),
        ),
        (
            "절제(계획만 끔) — CAUSE_NO_PLAN 드리프트 0.004 4.2054 % vs CAUSE 0.9804 %, 0.002 0.588 % vs 0.2337 %, 분산 0.3841 % vs 0.2645 % — 리드 타임 배분의 몫",
            L("drift_004", "CAUSE_NO_PLAN")["alarm_pct"] >= 3.5
            and L("drift_004", "CAUSE")["alarm_pct"] <= 1.2
            and L("drift_002", "CAUSE_NO_PLAN")["alarm_pct"] >= 0.5
            and L("var_drift", "CAUSE_NO_PLAN")["alarm_pct"] >= 0.35,
            {
                "drift004": (
                    L("drift_004", "CAUSE_NO_PLAN")["alarm_pct"],
                    L("drift_004", "CAUSE")["alarm_pct"],
                ),
                "drift002": (
                    L("drift_002", "CAUSE_NO_PLAN")["alarm_pct"],
                    L("drift_002", "CAUSE")["alarm_pct"],
                ),
                "var": (
                    L("var_drift", "CAUSE_NO_PLAN")["alarm_pct"],
                    L("var_drift", "CAUSE")["alarm_pct"],
                ),
            },
        ),
        (
            "기준선 참고 — NEVER 는 드리프트 0.002 62.78 % · 0.004 81.87 % · 분산 3.4775 % · 계단 뒤 4.7833 % 를 그대로 보지만 승격이 없다",
            L("null", "NEVER")["promotions_per_episode"] == 0.0
            and L("drift_004", "NEVER")["alarm_pct"] >= 75.0
            and L("step", "NEVER")["late_alarm_pct"] >= 4.0,
            {
                s: L(s, "NEVER")["alarm_pct"]
                for s in ("null", "drift_002", "drift_004", "var_drift")
            },
        ),
        (
            "CAUSE 는 어느 시나리오에서도 ADAPT 보다 나빠지지 않는다 — 정상 0.1199 vs 0.1210 · 드리프트 0.2337 vs 0.5880 / 0.9804 vs 4.2054 · 분산 0.2645 vs 0.3859 · 계단 유지 4.3889 vs 0.85(더 높은 게 목표)",
            L("null", "CAUSE")["alarm_pct"]
            <= L("null", "ADAPT_PROACTIVE")["alarm_pct"] + 0.005
            and L("drift_002", "CAUSE")["alarm_pct"]
            <= L("drift_002", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("drift_004", "CAUSE")["alarm_pct"]
            <= L("drift_004", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("var_drift", "CAUSE")["alarm_pct"]
            <= L("var_drift", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("step", "CAUSE")["late_alarm_pct"]
            >= L("step", "ADAPT_PROACTIVE")["late_alarm_pct"],
            {
                "null": (
                    L("null", "CAUSE")["alarm_pct"],
                    L("null", "ADAPT_PROACTIVE")["alarm_pct"],
                ),
                "drift002": (
                    L("drift_002", "CAUSE")["alarm_pct"],
                    L("drift_002", "ADAPT_PROACTIVE")["alarm_pct"],
                ),
                "drift004": (
                    L("drift_004", "CAUSE")["alarm_pct"],
                    L("drift_004", "ADAPT_PROACTIVE")["alarm_pct"],
                ),
                "var": (
                    L("var_drift", "CAUSE")["alarm_pct"],
                    L("var_drift", "ADAPT_PROACTIVE")["alarm_pct"],
                ),
                "step_late": (
                    L("step", "CAUSE")["late_alarm_pct"],
                    L("step", "ADAPT_PROACTIVE")["late_alarm_pct"],
                ),
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("diagnose", "원인 진단기 — T_lin · T_step · 분산비", diagnose_gate),
    ("allocation", "예산 배분 해부 — STD vs 원인별 계획", allocation_gate),
    ("retry", "홀드아웃 보류 뒤 재시도 정책", retry_gate),
    ("loop", "폐루프 — 6정책 × 6시나리오", loop_gate),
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
    ap.add_argument("--json", required=True, help="cause_lead_time.py --json 결과 경로")
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("27편 게이트 — 알람 원인별 적응 리드 타임 · 보류 재시도 정책")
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
