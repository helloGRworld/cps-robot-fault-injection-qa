"""28편 게이트 — 드리프트 위 계단(복합 원인) · 재동결 · 동결 수명을 한 화면에.

  · setup    — 환경 · 상수(W 200 · V 100 · L 300 · T_kink 30 · T_slope 20 · 최근성 c* 68 · 연속 2회) ·
               표본 · 결정론
  · diagnose — 정상 교정(q99 T_kink 27.1 · T_slope 17.1 < 임계값) · 정상 98.5 % · 드리프트 위 계단
               99.3~100 % DRIFT_STEP(27편 5.3~94.0 %) · +3σ 계단 99.5 % STEP(27편 56.7 %) ·
               T_slope 분리(순수 계단 5.8 vs 복합 108.7~354.4)
  · refusal  — 홀드아웃 거절 뒤 재진단: δ=0.004 + 계단에서 27편은 PROMOTE 100 %(흡수), 28편은 동결 100 %
  · loop     — 8정책 × 8시나리오: 동결 수명 F 300/600/1200/2400/∞, 재동결, 회복 뒤 재장전,
               두 번째 계단 검출

    python3 experiments/physical_ai/gate28.py --json reports/physical-ai-day28/run.json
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
    from experiments.physical_ai import compound_refreeze as C28
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import compound_refreeze as C28  # type: ignore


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

    z = C28.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, C28.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(C28.D25.d2_with_true_cov(z).mean()), 6),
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
            "27편 상수 그대로 — W 200 · V 100 · L 300 · 임계값 24.1625 · 블록 10틱×80 = 800 · 분산 창 100 · 진단 주기 25 · CLEAR_Q 50 · CLEAR_THR 12.59 · 연속 2회 · h=1",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and c["blk_l"] == 10
            and c["blk_b"] == 80
            and c["h_var"] == 100
            and c["check_c"] == 25
            and c["clear_q"] == 50
            and abs(c["clear_thr"] - 12.59) < 0.01
            and c["clear_hold"] == 2
            and c["h_allow"] == 1
            and c["a_min"] == 500,
            f"thr {c['thr_w200']} · check {c['check_c']} · clear_thr {c['clear_thr']}",
        ),
        (
            "새 상수 — T_kink 30 · T_slope 20 · 최근성 c* ≥ 68(최근 120틱) · 복합 확인 연속 2회 · 동결 수명 300/600/1200/2400/∞ · 폐루프 T 4,800 · N 60 · 두 번째 계단 1,600틱 뒤",
            c["th_kink"] == 30.0
            and c["th_slope"] == 20.0
            and C28.C_FRESH == 68
            and C28.COMP_CONFIRM == 2
            and c["lifetimes"]
            == {
                "CAUSE_K_F2400": 2400,
                "CAUSE_K_F1200": 1200,
                "CAUSE_K_F600": 600,
                "CAUSE_K_F300": 300,
                "CAUSE_K": None,
            }
            and c["t_c"] == 4800
            and c["n_c"] == 60
            and c["step_two_gap"] == 1600
            and c["warm"] == 800,
            f"th_kink {c['th_kink']} · th_slope {c['th_slope']} · fresh {C28.C_FRESH} · lifetimes {c['lifetimes']}",
        ),
        (
            "R 상관행렬 양정치(고유값 0.27~1.88) · (R⁻¹)₀₀ 1.3836 · AR(1) φ=0.6 검증 lag1 0.600 · v_블록 1.7347",
            s["r_eig"][0] > 0.25
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and abs(c["rinv00"] - 1.3836) < 1e-3
            and abs(s["ar1_check"]["lag1"] - 0.6) < 0.02
            and abs(c["v_blk"] - 1.7347) < 1e-3,
            f"eig {s['r_eig'][0]}~{s['r_eig'][-1]} · rinv00 {c['rinv00']} · lag1 {s['ar1_check']['lag1']}",
        ),
        (
            "표본 — 진단 12,300(18시나리오×600 + 교정 1,500) · 거절 1,800(6×300) · 폐루프 17,664,000 틱(8정책×8시나리오×60×4,600)",
            smp["diagnose"] == 12300
            and smp["refusal"] == 1800
            and smp["loop_ticks"] == 17664000
            and s["sizes"]["n_policies"] == 8
            and s["sizes"]["n_scenarios"] == 8,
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
# B. 복합 원인 진단기
# ═══════════════════════════════════════════════════════════════════════════
def _classify_probe() -> bool:
    import numpy as np

    tl = np.array([0.0, 0.0, 30.0, 60.0, 0.0, 60.0, 60.0, 0.0])
    ts = np.array([0.0, 30.0, 0.0, 60.0, 0.0, 0.0, 0.0, 30.0])
    va = np.array([1.0, 1.0, 1.0, 3.0, 1.4, 1.0, 1.0, 1.0])
    tk = np.array([0.0, 10.0, 10.0, 10.0, 10.0, 40.0, 40.0, 40.0])
    cs = np.array([70, 70, 70, 70, 70, 70, 10, 70])
    pr = C28.classify5(tl, ts, va, tk, cs)
    # 0 NONE · 1 STEP · 2 DRIFT · 3 VARIANCE(var 우선) · 4 VARIANCE(var 1.4) ·
    # 5 DRIFT_STEP(최근 변화점) · 6 DRIFT(오래된 변화점 c*=10 은 새 계단 아님) · 7 STEP(T_step, T_slope=40−30=10<20 → 순수 계단)
    return bool(
        pr[0] == C28.PRED_NONE
        and pr[1] == C28.PRED_STEP
        and pr[2] == C28.PRED_DRIFT
        and pr[3] == C28.PRED_VAR
        and pr[4] == C28.PRED_VAR
        and pr[5] == C28.PRED_CSTEP
        and pr[6] == C28.PRED_DRIFT
        and pr[7] == C28.PRED_STEP
    )


def diagnose_gate(res: dict[str, Any]) -> dict[str, Any]:
    dg = res["diagnose"]
    cal, sc = dg["calibration"], dg["scenarios"]
    checks = [
        (
            "정상 교정(1,500표본) 99.5 % 분위가 모두 임계값 아래 — T_lin 17.73/20 · T_step 19.50/20 · var 1.247/1.30 · T_kink 29.40/30 · T_slope 18.90/20 (검사당 오분류 0.13~0.47 %)",
            cal["tlin"]["q995"] < 20.0
            and cal["tstep"]["q995"] < 20.0
            and cal["var"]["q995"] < 1.30
            and cal["tkink"]["q995"] < 30.0
            and cal["tslope"]["q995"] < 20.0
            and max(
                cal[k]["fp_pct"] for k in ("tlin", "tstep", "var", "tkink", "tslope")
            )
            <= 0.5,
            {
                k: (v["q99"], v["q995"], v["threshold"], v["fp_pct"])
                for k, v in cal.items()
            },
        ),
        (
            "정상 — NONE 98.5 % (DRIFT 0.7 · STEP 0.8 · VARIANCE 0.0 · DRIFT_STEP 0.0), 27편 98.7 % 와 같다",
            sc["null"]["accuracy"] >= 98.0
            and sc["null"]["pred"]["NONE"] >= 98.0
            and sc["null"]["pred"]["DRIFT_STEP"] == 0.0
            and sc["null"]["pred"]["VARIANCE"] == 0.0,
            sc["null"]["pred"],
        ),
        (
            "드리프트 단독 — δ 0.001 95.3 % · 0.002 100.0 % · 0.004 99.8 % DRIFT · DRIFT_STEP 오분류 0.0~0.2 % (최근성 조건이 kink 우연을 걸러 낸다)",
            sc["drift_001"]["pred"]["DRIFT"] >= 95.0
            and sc["drift_002"]["pred"]["DRIFT"] >= 99.0
            and sc["drift_004"]["pred"]["DRIFT"] >= 99.0
            and sc["drift_004"]["pred"]["DRIFT_STEP"] <= 0.5
            and sc["drift_002"]["pred"]["DRIFT_STEP"] == 0.0,
            {k: sc[k]["pred"] for k in ("drift_001", "drift_002", "drift_004")},
        ),
        (
            "분산 드리프트 — κ 0.0004 99.0 % · 0.0008 100.0 % VARIANCE (var 중앙값 1.922 · 3.146) — 분할 분산비가 진짜 분산을 그대로 잡는다",
            sc["var_0004"]["pred"]["VARIANCE"] >= 98.5
            and sc["var_0008"]["pred"]["VARIANCE"] >= 99.5
            and sc["var_0004"]["var_median"] >= 1.85
            and sc["var_0008"]["var_median"] >= 3.0,
            {
                k: (sc[k]["pred"]["VARIANCE"], sc[k]["var_median"])
                for k in ("var_0004", "var_0008")
            },
        ),
        (
            "순수 계단 +2σ — 시작 +10틱 81.3 % · +25틱 99.2 % · +50틱 99.2 % STEP (27편 78.3/94.0/88.0 %) · VARIANCE 오분류 0.0~0.3 % (27편 5.3~11.8 %)",
            sc["step_10"]["accuracy"] >= 80.0
            and sc["step_25"]["accuracy"] >= 99.0
            and sc["step_50"]["accuracy"] >= 99.0
            and sc["step_50"]["pred"]["VARIANCE"] <= 0.5
            and sc["step_25"]["acc27"] <= 95.0
            and sc["step_50"]["acc27"] <= 90.0,
            {
                k: (sc[k]["accuracy"], sc[k]["acc27"], sc[k]["pred"]["VARIANCE"])
                for k in ("step_10", "step_25", "step_50")
            },
        ),
        (
            "+3σ 계단 — 27편은 56.7 % 만 STEP(43.3 % 가 VARIANCE), 28편은 99.5 % STEP — 분할 분산비 중앙값 1.041 (옛 분산비 1.272)",
            sc["step3_25"]["accuracy"] >= 99.0
            and sc["step3_25"]["acc27"] <= 60.0
            and sc["step3_25"]["var_raw_median"] >= 1.25
            and abs(sc["step3_25"]["var_median"] - 1.04) < 0.03
            and sc["step3_25"]["pred"]["VARIANCE"] <= 0.5,
            (
                sc["step3_25"]["accuracy"],
                sc["step3_25"]["acc27"],
                sc["step3_25"]["var_median"],
                sc["step3_25"]["var_raw_median"],
            ),
        ),
        (
            "드리프트 δ=0.002 위 +2σ 계단 — 27편은 DRIFT 94.0 / 58.5 % · 5.3 % 만 STEP(시작 +25/+50/+100틱), 28편은 DRIFT_STEP 99.3 / 100.0 / 99.7 %",
            sc["d002_s2_25"]["pred"]["DRIFT_STEP"] >= 99.0
            and sc["d002_s2_50"]["pred"]["DRIFT_STEP"] >= 99.5
            and sc["d002_s2_100"]["pred"]["DRIFT_STEP"] >= 99.5
            and sc["d002_s2_25"]["acc27"] <= 95.0
            and sc["d002_s2_50"]["acc27"] <= 60.0
            and sc["d002_s2_100"]["acc27"] <= 6.0,
            {
                k: (sc[k]["pred"]["DRIFT_STEP"], sc[k]["acc27"])
                for k in ("d002_s2_25", "d002_s2_50", "d002_s2_100")
            },
        ),
        (
            "드리프트 δ=0.004 위 +2σ 계단 — DRIFT_STEP 99.8 / 100.0 % (27편 91.2 / 85.5 % 가 DRIFT) · T_step 중앙값 −177.4 (선형 추세가 계단을 삼킨다)",
            sc["d004_s2_25"]["pred"]["DRIFT_STEP"] >= 99.5
            and sc["d004_s2_50"]["pred"]["DRIFT_STEP"] >= 99.5
            and sc["d004_s2_25"]["acc27"] <= 92.0
            and sc["d004_s2_25"]["tstep_median"] <= -100.0,
            {
                k: (sc[k]["pred"]["DRIFT_STEP"], sc[k]["acc27"], sc[k]["tstep_median"])
                for k in ("d004_s2_25", "d004_s2_50")
            },
        ),
        (
            "드리프트 δ=0.001 위 +2σ 계단 — DRIFT_STEP 94.5 / 91.8 % + STEP 4.3 / 8.2 % = 계단 계열 98.8 / 100 % (27편 38.0 / 0.8 %)",
            sc["d001_s2_25"]["pred"]["DRIFT_STEP"] + sc["d001_s2_25"]["pred"]["STEP"]
            >= 98.0
            and sc["d001_s2_50"]["pred"]["DRIFT_STEP"]
            + sc["d001_s2_50"]["pred"]["STEP"]
            >= 99.5
            and sc["d001_s2_50"]["acc27"] <= 2.0,
            {
                k: (sc[k]["pred"]["DRIFT_STEP"], sc[k]["pred"]["STEP"], sc[k]["acc27"])
                for k in ("d001_s2_25", "d001_s2_50")
            },
        ),
        (
            "δ=0.002 위 +3σ 계단 — DRIFT_STEP 99.3 % (27편 40.0 %, 나머지 47.5 % DRIFT · 12.3 % VARIANCE)",
            sc["d002_s3_25"]["pred"]["DRIFT_STEP"] >= 99.0
            and sc["d002_s3_25"]["acc27"] <= 45.0,
            (sc["d002_s3_25"]["pred"]["DRIFT_STEP"], sc["d002_s3_25"]["acc27"]),
        ),
        (
            "T_slope = T_kink − T_step 이 계단 위 드리프트를 가른다 — 순수 계단 세 시나리오 중앙값 5.84 · 5.81 · 5.87 (임계 20 아래) vs 복합 108.7 · 117.7 · 242.8 · 354.4",
            max(sc[k]["tslope_median"] for k in ("step_25", "step_50", "step3_25"))
            < 12.0
            and min(
                sc[k]["tslope_median"]
                for k in ("d002_s2_25", "d002_s2_50", "d004_s2_25", "d004_s2_50")
            )
            >= 100.0,
            {
                k: sc[k]["tslope_median"]
                for k in (
                    "step_25",
                    "step_50",
                    "step3_25",
                    "d002_s2_25",
                    "d002_s2_50",
                    "d004_s2_25",
                    "d004_s2_50",
                )
            },
        ),
        (
            "분류 경계 — var 우선 · 최근 변화점(c* ≥ 68)에서만 kink → DRIFT_STEP · T_step 위 T_slope ≥ 20 → DRIFT_STEP · 오래된 변화점은 새 계단이 아니다",
            _classify_probe(),
            "classify5 프로브 8건",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 홀드아웃 거절 뒤 재진단
# ═══════════════════════════════════════════════════════════════════════════
def refusal_gate(res: dict[str, Any]) -> dict[str, Any]:
    r = res["refusal"]["rows"]
    so, d1, d2, d4, d0, nu = (
        r["step_only"],
        r["drift_001_step"],
        r["drift_002_step"],
        r["drift_004_step"],
        r["drift_002_only"],
        r["null"],
    )
    checks = [
        (
            "검증 첫 틱에 계단이 시작되면 거절 — 순수 계단 91.0 % · δ=0.001 95.3 % · 0.002 97.3 % · 0.004 100.0 % (검증 알람 평균은 각 시나리오 기록)",
            so["refused_pct"] >= 90.0
            and d1["refused_pct"] >= 94.0
            and d2["refused_pct"] >= 96.0
            and d4["refused_pct"] >= 99.0,
            {
                k: r[k]["refused_pct"]
                for k in (
                    "step_only",
                    "drift_001_step",
                    "drift_002_step",
                    "drift_004_step",
                )
            },
        ),
        (
            "δ=0.004 위 계단에서 27편 CAUSE 는 거절을 무시하고 승격 100 % — 계단을 기준선에 흡수한다. 28편은 동결 100 %",
            d4["action27_on_refusal"]["PROMOTE"] >= 99.0
            and d4["action27_on_refusal"]["FREEZE"] == 0.0
            and d4["action28_on_refusal"]["FREEZE"] >= 99.0
            and d4["action28_on_refusal"]["PROMOTE"] == 0.0,
            {"27": d4["action27_on_refusal"], "28": d4["action28_on_refusal"]},
        ),
        (
            "δ=0.002 위 계단 — 27편 승격 3.8 % / 동결 95.9 % → 28편 승격 0.0 % / 동결 99.7 % (DRIFT_STEP 99.7 %로 읽힌다)",
            d2["action27_on_refusal"]["PROMOTE"] >= 3.0
            and d2["action28_on_refusal"]["PROMOTE"] == 0.0
            and d2["action28_on_refusal"]["FREEZE"] >= 99.0
            and d2["pred5"]["DRIFT_STEP"] >= 99.0,
            {"27": d2["action27_on_refusal"], "28": d2["action28_on_refusal"]},
        ),
        (
            "순수 계단과 δ=0.001 위 계단은 27편도 이미 동결 99.7 % — 28편도 그대로 99.7 % (회귀 없음)",
            so["action27_on_refusal"]["FREEZE"] == 100.0
            and so["action28_on_refusal"]["FREEZE"] == 100.0
            and d1["action28_on_refusal"]["FREEZE"] >= 99.0,
            {
                "step_only": d1["action27_on_refusal"],
                "d1_28": d1["action28_on_refusal"],
            },
        ),
        (
            "계단 없는 드리프트(δ=0.002)는 거절이 0.3 % 뿐이고 그때는 두 쪽 다 승격 100 % · 정상 거절 1.0 % 는 새 창(RESTART) 100 % — 계단 없는 거절에서 승격·동결 없음",
            d0["refused_pct"] <= 1.0
            and d0["action28_on_refusal"]["PROMOTE"] == 100.0
            and d0["action28_on_refusal"]["FREEZE"] == 0.0
            and nu["refused_pct"] <= 2.0
            and nu["action28_on_refusal"]["RESTART"] == 100.0,
            {
                "drift_only": (d0["refused_pct"], d0["action28_on_refusal"]),
                "null": (nu["refused_pct"], nu["action28_on_refusal"]),
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 폐루프 — 8정책 × 8시나리오 (동결 수명 F · 재동결)
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    def L(scen, pol):
        return _loop(res, scen, pol)

    checks = [
        (
            "정상 — CAUSE_K 알람 0.1283 % ≤ CAUSE 0.1290 % · 승격 3.0회 · 수집 부하 20.1 % (ADAPT 0.1337 %) · 동결 0.11 %",
            L("null", "CAUSE_K")["alarm_pct"] <= L("null", "CAUSE")["alarm_pct"] + 1e-4
            and abs(L("null", "CAUSE_K")["promotions_per_episode"] - 3.0) < 0.1
            and L("null", "CAUSE_K")["duty_pct"] <= 25.0
            and L("null", "CAUSE_K")["alarm_pct"]
            < L("null", "ADAPT_PROACTIVE")["alarm_pct"],
            {
                p: L("null", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE", "CAUSE_K")
            },
        ),
        (
            "드리프트 δ=0.002 — CAUSE 0.2362 % · F1200 0.2514 % · F600 0.2384 % · ADAPT 0.5942 % · CAUSE_K(∞) 은 0.7862 % (수명 없는 거짓 동결이 남는다)",
            abs(L("drift_002", "CAUSE")["alarm_pct"] - 0.2362) < 0.002
            and L("drift_002", "CAUSE_K_F1200")["alarm_pct"] <= 0.27
            and L("drift_002", "CAUSE_K_F1200")["alarm_pct"]
            <= 0.5 * L("drift_002", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("drift_002", "CAUSE_K")["alarm_pct"] >= 0.7,
            {
                p: L("drift_002", p)["alarm_pct"]
                for p in (
                    "ADAPT_PROACTIVE",
                    "CAUSE",
                    "CAUSE_K",
                    "CAUSE_K_F1200",
                    "CAUSE_K_F600",
                )
            },
        ),
        (
            "드리프트 δ=0.004 — CAUSE 1.0062 % · CAUSE_K·F1200 1.0076 % · ADAPT 4.5888 % · NEVER 81.98 % (분할 분산비·kink 로 바뀐 게 없다)",
            abs(
                L("drift_004", "CAUSE_K")["alarm_pct"]
                - L("drift_004", "CAUSE")["alarm_pct"]
            )
            < 0.005
            and L("drift_004", "ADAPT_PROACTIVE")["alarm_pct"] >= 4.0
            and L("drift_004", "NEVER")["alarm_pct"] >= 80.0,
            {
                p: L("drift_004", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE", "CAUSE_K")
            },
        ),
        (
            "분산 드리프트 — CAUSE 0.2511 % · CAUSE_K 0.2591 % · ADAPT 0.4178 % · NEVER 3.66 % · 재척도 1.77회 (CAUSE 1.88회)",
            L("var_drift", "CAUSE_K")["alarm_pct"] <= 0.27
            and L("var_drift", "CAUSE_K")["alarm_pct"]
            <= L("var_drift", "ADAPT_PROACTIVE")["alarm_pct"]
            and L("var_drift", "CAUSE_K")["rescales_per_episode"] >= 1.0,
            {
                p: L("var_drift", p)["alarm_pct"]
                for p in ("NEVER", "ADAPT_PROACTIVE", "CAUSE", "CAUSE_K")
            },
        ),
        (
            "계단 — CAUSE_K_F1200 검출 100 %(지연 9틱) · 300~600틱 알람 4.5278 %(CAUSE_K 와 같다) · 재동결 1.0회 · 재동결 뒤 0.1416 % · 전체 알람 1.3319 % vs CAUSE 2.2768 %(영구 동결)",
            L("step", "CAUSE_K_F1200")["detect_200_pct"] == 100.0
            and abs(
                L("step", "CAUSE_K_F1200")["late_alarm_pct"]
                - L("step", "CAUSE_K")["late_alarm_pct"]
            )
            < 1e-3
            and L("step", "CAUSE_K_F1200")["late_alarm_pct"] >= 4.0
            and L("step", "CAUSE_K_F1200")["refreezes_per_episode"] == 1.0
            and L("step", "CAUSE_K_F1200")["post_refreeze_alarm_pct"] <= 0.2
            and L("step", "CAUSE_K_F1200")["alarm_pct"]
            < L("step", "CAUSE")["alarm_pct"],
            {
                p: (L("step", p)["alarm_pct"], L("step", p).get("late_alarm_pct"))
                for p in ("ADAPT_PROACTIVE", "CAUSE", "CAUSE_K", "CAUSE_K_F1200")
            },
        ),
        (
            "동결 수명 스윕(계단) — 전체 알람 CAUSE_K(∞) 2.5822 % > F2400 2.4714 % > F1200 1.3319 % > F600 0.7395 % > F300 0.4623 % · 가시성(300~600틱)은 F300 0.7056 % 로 무너지고 F600 이상은 4.5278 % 유지",
            L("step", "CAUSE_K")["alarm_pct"]
            > L("step", "CAUSE_K_F2400")["alarm_pct"]
            > L("step", "CAUSE_K_F1200")["alarm_pct"]
            > L("step", "CAUSE_K_F600")["alarm_pct"]
            > L("step", "CAUSE_K_F300")["alarm_pct"]
            and L("step", "CAUSE_K_F300")["late_alarm_pct"] <= 1.0
            and abs(L("step", "CAUSE_K_F600")["late_alarm_pct"] - 4.5278) < 1e-3,
            {
                p: (L("step", p)["alarm_pct"], L("step", p).get("late_alarm_pct"))
                for p in (
                    "CAUSE_K_F300",
                    "CAUSE_K_F600",
                    "CAUSE_K_F1200",
                    "CAUSE_K_F2400",
                    "CAUSE_K",
                )
            },
        ),
        (
            "드리프트 위 계단 — 동결까지 걸린 틱 중앙값 CAUSE 78.0 → CAUSE_K 44.0 (복합 진단이 먼저 동결한다) · 검출 98.33 % · 60/60 동결",
            L("drift_step", "CAUSE")["freeze_delay_median"] >= 70.0
            and L("drift_step", "CAUSE_K")["freeze_delay_median"] <= 50.0
            and L("drift_step", "CAUSE_K")["frozen_pct"] == 100.0
            and L("drift_step", "CAUSE_K")["detect_200_pct"] >= 98.0,
            {
                "CAUSE": L("drift_step", "CAUSE")["freeze_delay_median"],
                "CAUSE_K": L("drift_step", "CAUSE_K")["freeze_delay_median"],
            },
        ),
        (
            "드리프트 위 계단의 영구 동결 — CAUSE 32.4449 % · CAUSE_K(∞) 34.7681 % 가 드리프트를 계속 안고 알람 · F1200 13.8601 % · F600 4.4623 % · F300 1.7246 % · 재동결 뒤(F1200) 0.1698 %",
            L("drift_step", "CAUSE")["alarm_pct"] >= 30.0
            and L("drift_step", "CAUSE_K")["alarm_pct"] >= 30.0
            and L("drift_step", "CAUSE_K_F1200")["alarm_pct"] <= 15.0
            and L("drift_step", "CAUSE_K_F1200")["alarm_pct"]
            < 0.5 * L("drift_step", "CAUSE")["alarm_pct"]
            and L("drift_step", "CAUSE_K_F600")["alarm_pct"] <= 5.0
            and L("drift_step", "CAUSE_K_F1200")["post_refreeze_alarm_pct"] <= 0.25,
            {
                p: L("drift_step", p)["alarm_pct"]
                for p in (
                    "NEVER",
                    "ADAPT_PROACTIVE",
                    "CAUSE",
                    "CAUSE_K",
                    "CAUSE_K_F1200",
                    "CAUSE_K_F600",
                    "CAUSE_K_F300",
                )
            },
        ),
        (
            "드리프트 위 계단 가시성 — 300~600틱 알람 CAUSE_K 39.1611 % = F1200 39.1611 % (유지) · F300 은 4.7056 % 로 잃는다 · ADAPT 5.2556 %",
            abs(L("drift_step", "CAUSE_K_F1200")["late_alarm_pct"] - 39.1611) < 1e-3
            and L("drift_step", "CAUSE_K_F300")["late_alarm_pct"] <= 5.0
            and L("drift_step", "ADAPT_PROACTIVE")["late_alarm_pct"] <= 6.0,
            {
                p: L("drift_step", p).get("late_alarm_pct")
                for p in (
                    "ADAPT_PROACTIVE",
                    "CAUSE_K",
                    "CAUSE_K_F1200",
                    "CAUSE_K_F600",
                    "CAUSE_K_F300",
                )
            },
        ),
        (
            "계단 뒤 회복(800틱) — F1200 은 수명이 회복보다 길어 CAUSE_K 와 똑같이 풀린다: 알람 0.9373 % · 재장전 380.0틱 · 회복 뒤 0.1212 % · 300~600틱 4.8333 % (CAUSE 0.7928 % · 376.5틱)",
            abs(L("step_clear", "CAUSE_K_F1200")["rearm_ticks_median"] - 380.0) < 1.0
            and L("step_clear", "CAUSE_K_F1200")["post_clear_alarm_pct"] <= 0.13
            and abs(
                L("step_clear", "CAUSE_K_F1200")["alarm_pct"]
                - L("step_clear", "CAUSE_K")["alarm_pct"]
            )
            < 1e-3
            and L("step_clear", "CAUSE_K_F1200")["late_alarm_pct"] >= 4.5,
            {
                p: (
                    L("step_clear", p)["alarm_pct"],
                    L("step_clear", p).get("rearm_ticks_median"),
                    L("step_clear", p).get("post_clear_alarm_pct"),
                )
                for p in ("CAUSE", "CAUSE_K", "CAUSE_K_F1200")
            },
        ),
        (
            "수명이 회복보다 짧으면(F600 < 800) 계단 도중에 재동결이 걸려 돌아올 때 기준선이 계단 위에 있다 — 재동결 2.0회 · 재장전 2029.0틱 vs 380.0틱 · 회복 뒤 알람 0.9289 % vs 0.1212 % · 알람 1.4736 %",
            L("step_clear", "CAUSE_K_F600")["refreezes_per_episode"] == 2.0
            and L("step_clear", "CAUSE_K_F600")["rearm_ticks_median"] >= 1500.0
            and L("step_clear", "CAUSE_K_F600")["post_clear_alarm_pct"] >= 0.5
            and L("step_clear", "CAUSE_K_F600")["alarm_pct"] >= 1.4,
            {
                k: L("step_clear", "CAUSE_K_F600").get(k)
                for k in (
                    "alarm_pct",
                    "refreezes_per_episode",
                    "rearm_ticks_median",
                    "post_clear_alarm_pct",
                )
            },
        ),
        (
            "두 번째 계단(1,600틱 뒤) — CAUSE/K(∞) 는 첫 동결을 안고 두 번째까지 맞아 17.04/17.70 % · gap 3.90/4.16 % · 뒤 알람 61.2/63.3 %. F1200 은 알람 2.4739 % · 두 번째 검출 98.33 %(지연 16틱) · gap 2.3792 % · 뒤 알람 5.2278 %",
            L("step_two", "CAUSE")["alarm_pct"] >= 16.0
            and L("step_two", "CAUSE_K")["alarm_pct"] >= 16.0
            and L("step_two", "CAUSE_K")["late2_alarm_pct"] >= 60.0
            and L("step_two", "CAUSE_K_F1200")["alarm_pct"] <= 2.6
            and L("step_two", "CAUSE_K_F1200")["detect2_200_pct"] >= 98.0
            and L("step_two", "CAUSE_K_F1200")["delay2_median"] <= 20.0
            and L("step_two", "CAUSE_K_F1200")["late2_alarm_pct"] <= 6.0
            and L("step_two", "CAUSE_K_F1200")["gap_alarm_pct"] <= 3.0,
            {
                p: (
                    L("step_two", p)["alarm_pct"],
                    L("step_two", p).get("detect2_200_pct"),
                    L("step_two", p).get("late2_alarm_pct"),
                )
                for p in (
                    "ADAPT_PROACTIVE",
                    "CAUSE",
                    "CAUSE_K",
                    "CAUSE_K_F1200",
                    "CAUSE_K_F600",
                )
            },
        ),
        (
            "참고 기준선 — ADAPT·NEVER 는 그대로: ADAPT 정상 0.1337 · 드리프트 0.5942/4.5888 · 분산 0.4178 · 계단 300~600틱 0.9944 % · NEVER 정상 0.1409 · 드리프트 위 계단 300~600틱 99.9889 % (승격 0)",
            abs(L("null", "ADAPT_PROACTIVE")["alarm_pct"] - 0.1337) < 0.001
            and L("step", "ADAPT_PROACTIVE")["late_alarm_pct"] <= 1.0
            and L("drift_step", "NEVER")["late_alarm_pct"] >= 99.0
            and L("null", "NEVER")["promotions_per_episode"] == 0.0,
            {p: L("null", p)["alarm_pct"] for p in ("NEVER", "ADAPT_PROACTIVE")},
        ),
        (
            "F1200 은 정상·드리프트·분산에서 CAUSE 와 0.025 %p 안 — 정상 0.1283 vs 0.1290 · 0.002 0.2514 vs 0.2362 · 0.004 1.0076 vs 1.0062 · 분산 0.2591 vs 0.2511",
            L("null", "CAUSE_K_F1200")["alarm_pct"]
            <= L("null", "CAUSE")["alarm_pct"] + 0.001
            and L("drift_002", "CAUSE_K_F1200")["alarm_pct"]
            <= L("drift_002", "CAUSE")["alarm_pct"] + 0.025
            and L("drift_004", "CAUSE_K_F1200")["alarm_pct"]
            <= L("drift_004", "CAUSE")["alarm_pct"] + 0.025
            and L("var_drift", "CAUSE_K_F1200")["alarm_pct"]
            <= L("var_drift", "CAUSE")["alarm_pct"] + 0.025,
            {
                s: (L(s, "CAUSE")["alarm_pct"], L(s, "CAUSE_K_F1200")["alarm_pct"])
                for s in ("null", "drift_002", "drift_004", "var_drift")
            },
        ),
        (
            "CAUSE_K_F600 은 정상·드리프트·분산에서 CAUSE 와 0.005 %p 안 (0.1283·0.2384·1.0076·0.2591 vs 0.1290·0.2362·1.0062·0.2511) — 수명 600 이 거짓 동결을 잘라 낸다",
            L("null", "CAUSE_K_F600")["alarm_pct"]
            <= L("null", "CAUSE")["alarm_pct"] + 0.001
            and L("drift_002", "CAUSE_K_F600")["alarm_pct"]
            <= L("drift_002", "CAUSE")["alarm_pct"] + 0.005
            and L("drift_004", "CAUSE_K_F600")["alarm_pct"]
            <= L("drift_004", "CAUSE")["alarm_pct"] + 0.005
            and L("var_drift", "CAUSE_K_F600")["alarm_pct"]
            <= L("var_drift", "CAUSE")["alarm_pct"] + 0.01,
            {
                s: (L(s, "CAUSE")["alarm_pct"], L(s, "CAUSE_K_F600")["alarm_pct"])
                for s in ("null", "drift_002", "drift_004", "var_drift")
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("diagnose", "복합 원인 진단기 — T_kink · T_slope · 분할 분산비", diagnose_gate),
    ("refusal", "홀드아웃 거절 뒤 재진단 — 승격(흡수) vs 동결", refusal_gate),
    ("loop", "폐루프 — 8정책 × 8시나리오 (동결 수명 F · 재동결)", loop_gate),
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
        "--json", required=True, help="compound_refreeze.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("28편 게이트 — 드리프트 위 계단(복합 원인) · 재동결 · 동결 수명")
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
