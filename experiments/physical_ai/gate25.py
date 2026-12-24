"""25편 게이트 — 캘리브레이션 예산(W·K) 과 잔차 성분별 귀인(MYT)을 한 화면에.

  · setup          — 환경 · 상수(χ²₆ 22.4577 · 중앙값 5.3481 · χ²₁ Bonferroni 14.1739) · R 양정치 · AR(1) · 표본 · 결정론
  · window_tail    — 창 W 가 짧으면 χ²₆ 임계값 오탐 폭발(4.43→1.03→0.37→0.17 %), F 보정 이론값이 W≥100 에서 실측과
                     1~4 % 안에 맞는다 · n_eff(=W·0.54)를 F 에 넣으면 W=25 에서 141.6 으로 과보정
  · drift          — 느린 분산 드리프트(1→1.45): W=50·K=25 는 0.17 % 로 흡수(blind) · K=200 은 0.99~1.46 % 로 샌다 ·
                     느린 평균 드리프트(0→6σ): K=25 는 전부 0.14~0.18 %(blind), W=200·K=200 은 18.96 % ·
                     W=1600·K=200 은 창이 드리프트를 품어 분산이 부푸는데(2.3×) 0.28 % 로 마스킹
  · step_guard     — +2σ 계단(틱 1800): 가드(알람 시 재적합 동결) 없으면 W 틱 뒤 모두 흡수(말기 0.07~0.22 %) ·
                     가드는 K=100·200 에서 말기 3.4~5.5 % 로 붙잡고 K=25 에서는 0.05~0.49 %
  · budget         — 같은 예산 W/K=8: (200,25) vs (800,100) vs (1600,200) — 짧은 창·잦은 갱신은 드리프트 오탐 최소
                     (0.17/0.14 %) 이지만 급성 검출이 약하고(78.5 % vs 99.5 %), 긴 창·드문 갱신은 반대
  · attribution    — MYT 조건부 기여가 주변 귀인을 이긴다(3σ 96.97 % vs 94.26 % · 2σ 90.21 % vs 84.21 %) ·
                     토크·접촉 오귀인 9.35→3.25 % · 귀무 알람 400건 중 조건부 기각은 25.75 % (오귀인 기준선)

    python3 experiments/physical_ai/gate25.py --json reports/physical-ai-day25/run.json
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
    from experiments.physical_ai import calib_budget_attribution as W
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import calib_budget_attribution as W  # type: ignore

W_KEYS = ("25", "50", "100", "200", "400", "800", "1600")
SORTED_W = (25, 50, 100, 200, 400, 800, 1600)


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def _row(
    res: dict[str, Any], scen: str, Wv: int, K: int, guard: int = 1
) -> dict[str, Any]:
    for x in res["drift"]["rows"]:
        if (
            x["scenario"] == scen
            and x["W"] == Wv
            and x["K"] == K
            and int(x["guard"]) == guard
        ):
            return x
    raise KeyError((scen, Wv, K, guard))


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 결정론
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

    z = W.gen_ar1(np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, W.PHI)
    fp = {
        "d2_mean_16x120": round(float(W.d2_with_true_cov(z).mean()), 6),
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
            "상수 — 6성분 [위치 2·속도 2·토크·접촉] · χ²₆ 99.9 % 22.4577 · 중앙값 5.3481 · χ²₁ Bonferroni 14.1739",
            c["D"] == 6
            and abs(c["chi2_q999"] - 22.4577) < 1e-3
            and abs(c["chi2_median"] - 5.3481) < 1e-3
            and abs(c["chi1_bonf"] - 14.1739) < 1e-2
            and c["phi"] == 0.3,
            f"q999 {c['chi2_q999']} · median {c['chi2_median']} · chi1_bonf {c['chi1_bonf']}",
        ),
        (
            "R 상관행렬 양정치 — 고유값 0.27·0.41·0.57·1.23·1.64·1.88 (토크–접촉 −0.60 · 위치–속도 0.50)",
            s["r_eig"][0] > 0.25
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and s["lab_sd"]["pos_mm"] == 0.7,
            s["r_eig"],
        ),
        (
            "AR(1) 생성기 — φ=0.6 검증 lag1 0.602 · lag2 0.366 (이론 0.60·0.36)",
            abs(s["ar1_check"]["lag1"] - 0.6) < 0.01
            and abs(s["ar1_check"]["lag2"] - 0.36) < 0.01,
            s["ar1_check"],
        ),
        (
            "표본 — 창 꼬리 352,500 평가(7창) · 드리프트 15,000 에피소드(15칸×4시나리오×200) · 귀인 20,000 에피소드(2진폭×4고장×2000+귀무 2000)",
            smp["window_tail"] == 352500
            and smp["drift_episodes"] == 15000
            and smp["attribution_episodes"] == 20000,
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
# B. 창 길이 꼬리
# ═══════════════════════════════════════════════════════════════════════════
def window_tail_gate(res: dict[str, Any]) -> dict[str, Any]:
    wt = res["window_tail"]

    def g(k, f):
        return wt[k][f]

    fpr_chi = [g(k, "fpr_chi2_pct") for k in W_KEYS]
    qr = [g(k, "q999_ratio") for k in W_KEYS]
    fpr_true = [g(k, "fpr_true_cov_pct") for k in W_KEYS]
    checks = [
        (
            "χ²₆ 임계값을 그대로 쓰면 짧은 창에서 오탐 폭발 — W=25 4.43 % · 50 1.03 % · 100 0.37 % · 200 0.17 % · 800 0.10 %",
            g("25", "fpr_chi2_pct") >= 3.0
            and 0.8 <= g("50", "fpr_chi2_pct") <= 1.3
            and 0.30 <= g("100", "fpr_chi2_pct") <= 0.50
            and 0.10 <= g("800", "fpr_chi2_pct") <= 0.16,
            [round(v, 3) for v in fpr_chi],
        ),
        (
            "오탐 폭발은 W 에 대해 단조 감소(25→800) — 4.43 > 1.03 > 0.37 > 0.17 > 0.11 > 0.10",
            all(fpr_chi[i] > fpr_chi[i + 1] for i in range(5)),
            [round(v, 3) for v in fpr_chi[:6]],
        ),
        (
            "참 R 로 계산한 d² 는 모든 W 에서 명목 0.1 % 유지 — 0.08~0.13 % (문제는 통계량이 아니라 창 공분산 추정)",
            all(0.06 <= v <= 0.15 for v in fpr_true),
            [round(v, 3) for v in fpr_true],
        ),
        (
            "꼬리 계수 q999/χ²₆ — 2.34 → 1.45 → 1.18 → 1.07 → 1.02 → 1.01 → 1.04 (W 800 문턱에서 χ²₆ 로 수렴)",
            g("25", "q999_ratio") >= 2.0
            and g("50", "q999_ratio") >= 1.3
            and g("800", "q999_ratio") <= 1.03
            and all(qr[i] > qr[i + 1] for i in range(5)),
            [round(v, 3) for v in qr],
        ),
        (
            "Hotelling T² → F(6, W−6) 이론 99.9 % 분위수가 W≥100 에서 실측과 4 % 안에 — 26.11/26.44 · 24.16/23.96 · 23.28/22.92 · 22.86/22.71",
            all(
                abs(wt[k]["f_theory_q999"] - wt[k]["q999_emp"]) / wt[k]["q999_emp"]
                <= 0.04
                for k in ("100", "200", "400", "800")
            )
            and abs(wt["1600"]["f_theory_q999"] - wt["1600"]["q999_emp"])
            / wt["1600"]["q999_emp"]
            <= 0.05,
            {
                k: (wt[k]["f_theory_q999"], wt[k]["q999_emp"])
                for k in ("100", "400", "800")
            },
        ),
        (
            "유효표본 n_eff=W(1−φ)/(1+φ)=0.54W 를 F 보정에 그대로 넣으면 과보정 — W=25 에서 141.65(실측 52.49 의 2.7배) · W=50 43.79(32.45)",
            wt["25"]["f_neff_q999"] >= 2.0 * wt["25"]["q999_emp"]
            and wt["50"]["f_neff_q999"] > wt["50"]["q999_emp"]
            and abs(wt["25"]["n_eff"] - 13.46) < 0.1,
            f"n_eff(25) {wt['25']['n_eff']} · F_neff {wt['25']['f_neff_q999']} vs emp {wt['25']['q999_emp']}",
        ),
        (
            "경험적 q999 를 임계값으로 쓰면 7창 모두 틱당 오탐 0.10 % (정의상) · d² 평균 9.27→6.02",
            all(0.09 <= g(k, "fpr_cal_pct") <= 0.11 for k in W_KEYS)
            and g("25", "d2_mean") > g("50", "d2_mean") > g("400", "d2_mean") > 6.0,
            f"d2_mean 25→800: {wt['25']['d2_mean']}→{wt['800']['d2_mean']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 드리프트 · 재적합 주기
# ═══════════════════════════════════════════════════════════════════════════
def drift_gate(res: dict[str, Any]) -> dict[str, Any]:
    def a(scen, Wv, K):
        return _row(res, scen, Wv, K)["alarm_ticks_pct"]

    null_all = [
        a("null", w, k) for w in (50, 200, 400, 800, 1600) for k in (25, 100, 200)
    ]
    sd_w1600 = [a("scale_drift", 1600, k) for k in (25, 100, 200)]
    md_w200 = [a("mean_drift", 200, k) for k in (25, 100, 200)]
    k_mono_sd = all(
        a("scale_drift", w, 25) < a("scale_drift", w, 100) < a("scale_drift", w, 200)
        for w in (50, 200, 400, 800, 1600)
    )
    checks = [
        (
            "독립 스트림에서 창별 경험적 임계값의 정상(무드리프트) 오탐 — 15칸 전부 0.07~0.23 % (예산 0.10 %, 분위수 추정 잡음 ±)",
            all(0.05 <= v <= 0.25 for v in null_all),
            f"min {min(null_all)} · max {max(null_all)} %",
        ),
        (
            "느린 분산 드리프트(1→1.45 over 2,400틱) — W=50·K=25 는 0.17 % 로 흡수(blind: 기준선 0.14 % 와 구분 안 됨)",
            0.10 <= a("scale_drift", 50, 25) <= 0.22
            and a("scale_drift", 50, 25) <= 2.0 * 0.10,
            a("scale_drift", 50, 25),
        ),
        (
            "같은 드리프트를 W=1600·K=200 은 1.13 % 로 샌다(기준선의 10배) — 긴 창·드문 갱신은 드리프트를 늦게 따라가 알람을 낸다",
            a("scale_drift", 1600, 200) >= 0.9 and a("scale_drift", 1600, 200) <= 1.5,
            f"W=1600 K=25/100/200 {sd_w1600}",
        ),
        (
            "분산 드리프트에서 알람률은 K 에 대해 단조 증가 — 5개 W 전부 K=25 < 100 < 200 (기준선 정체 지연 ∝ K)",
            k_mono_sd,
            {
                w: [a("scale_drift", w, k) for k in (25, 100, 200)]
                for w in (50, 200, 400, 800, 1600)
            },
        ),
        (
            "느린 평균 드리프트(0→6σ)는 K=25 면 모든 창에서 흡수 — W=50/200/400/800/1600 = 0.16/0.14/0.18/0.18/0.14 % (blind)",
            all(
                0.10 <= a("mean_drift", w, 25) <= 0.22
                for w in (50, 200, 400, 800, 1600)
            ),
            [a("mean_drift", w, 25) for w in (50, 200, 400, 800, 1600)],
        ),
        (
            "같은 평균 드리프트가 W=200 에서 K=25→100→200 이면 0.14→2.34→18.96 % (K 가 길면 기준선이 낡아 드리프트가 오탐이 된다)",
            md_w200[0] < 0.25 and 1.5 <= md_w200[1] <= 3.5 and md_w200[2] >= 15.0,
            md_w200,
        ),
        (
            "긴 창의 분산 뭉개기 — W=1600·K=200 평균 드리프트는 0.28 % 로 오히려 W=400·K=200(21.33 %)보다 작다(창이 6σ 드리프트를 품어 공분산이 2.3배 부풀고 d² 가 깎인다)",
            a("mean_drift", 1600, 200) <= 0.5 and a("mean_drift", 400, 200) >= 15.0,
            f"W=1600 K=200 {a('mean_drift', 1600, 200)} · W=400 K=200 {a('mean_drift', 400, 200)} · "
            f"d2end {_row(res, 'mean_drift', 1600, 200)['mean_d2_end']} vs {_row(res, 'mean_drift', 400, 200)['mean_d2_end']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 급성 계단 고장 · 동결 가드
# ═══════════════════════════════════════════════════════════════════════════
def step_guard_gate(res: dict[str, Any]) -> dict[str, Any]:
    def r(w, k, g=1):
        return _row(res, "step_fault", w, k, g)

    naive_late = [
        r(w, k, 0)["late_alarm_pct"]
        for w in (50, 200, 400, 800, 1600)
        for k in (25, 100, 200)
    ]
    guard_late = [
        r(w, k, 1)["late_alarm_pct"]
        for w in (50, 200, 400, 800, 1600)
        for k in (25, 100, 200)
    ]
    pre = [
        r(w, k, 1)["pre_alarm_pct"]
        for w in (50, 200, 400, 800, 1600)
        for k in (25, 100, 200)
    ]
    checks = [
        (
            "고장 전 구간(틱 < 1800) 오탐 — 15칸 전부 0.07~0.22 % (예산 0.10 %)",
            all(0.05 <= v <= 0.25 for v in pre),
            f"min {min(pre)} · max {max(pre)} %",
        ),
        (
            "가드 없이 계속 재적합하면 +2σ 계단은 W 틱 뒤 모두 흡수된다 — 말기(마지막 200틱) 알람 15칸 전부 0.07~0.22 % (기준선 수준)",
            all(v <= 0.30 for v in naive_late),
            f"max {max(naive_late)} %",
        ),
        (
            "알람 시 재적합 동결 가드 — W=200·K=100 말기 4.16 %(가드 없음 0.13 %) · W=400·K=200 5.54 %(0.10 %) · d² 끝값 11.0 / 11.9 vs 6.2",
            r(200, 100, 1)["late_alarm_pct"] >= 3.0
            and r(200, 100, 0)["late_alarm_pct"] <= 0.25
            and r(400, 200, 1)["late_alarm_pct"] >= 4.0
            and r(400, 200, 0)["late_alarm_pct"] <= 0.20
            and r(400, 200, 1)["mean_d2_end"] >= 10.0
            and r(400, 200, 0)["mean_d2_end"] <= 6.5,
            f"W200K100 guard {r(200, 100, 1)['late_alarm_pct']} vs naive {r(200, 100, 0)['late_alarm_pct']}",
        ),
        (
            "동결은 한 주기만 유효 — K=25 에서는 다음 재적합에서 풀려 말기 알람이 다시 0.05~0.49 % 로 내려간다(가드 없음 0.07~0.14 %)",
            all(r(w, 25, 1)["late_alarm_pct"] <= 0.6 for w in (50, 200, 400, 800, 1600))
            and min(r(w, 25, 1)["late_alarm_pct"] for w in (800, 1600)) <= 0.15,
            {
                w: (r(w, 25, 1)["late_alarm_pct"], r(w, 25, 0)["late_alarm_pct"])
                for w in (200, 800, 1600)
            },
        ),
        (
            "급성 검출(200틱 안)은 창·주기가 클수록 강하다 — W=200: K=25/100/200 = 77.0/99.0/99.5 %(가드 없음) · W=50·K=25 는 62.0 % · W=800·K=200 은 100 %",
            r(200, 25, 0)["detect_within_200_pct"] <= 80.0
            and r(200, 100, 0)["detect_within_200_pct"] >= 95.0
            and r(800, 200, 0)["detect_within_200_pct"] >= 99.0,
            {
                f"W{w}K{k}": r(w, k, 0)["detect_within_200_pct"]
                for w in (50, 200, 800)
                for k in (25, 100, 200)
            },
        ),
        (
            "검출 지연 중앙값 — 검출된 모든 칸에서 8~18틱 (지연 p90 최대 69.8틱)",
            all(
                0 < r(w, k, 1)["median_delay_ticks"] <= 25
                for w in (50, 200, 400, 800, 1600)
                for k in (25, 100, 200)
            )
            and max(
                r(w, k, 1)["p90_delay_ticks"]
                for w in (50, 200, 400, 800, 1600)
                for k in (25, 100, 200)
            )
            <= 80.0,
            f"median {min(r(w, k, 1)['median_delay_ticks'] for w in (50, 200, 400, 800, 1600) for k in (25, 100, 200))}~"
            f"{max(r(w, k, 1)['median_delay_ticks'] for w in (50, 200, 400, 800, 1600) for k in (25, 100, 200))}틱",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 같은 예산 W/K 비교
# ═══════════════════════════════════════════════════════════════════════════
def budget_gate(res: dict[str, Any]) -> dict[str, Any]:
    def r(scen, w, k, g=1):
        return _row(res, scen, w, k, g)

    pairs = ((200, 25), (800, 100), (1600, 200))
    costs = [r("null", w, k)["cost_W_over_K"] for w, k in pairs]
    checks = [
        (
            "같은 예산 W/K=8 — (W,K) = (200,25)·(800,100)·(1600,200) (1000틱당 재적합 40·10·5회 × 창 200·800·1600 = 8,000 표본)",
            costs == [8.0, 8.0, 8.0],
            costs,
        ),
        (
            "같은 예산에서 분산 드리프트 오탐은 짧은 창·잦은 갱신이 최소 — 0.17 / 0.42 / 1.13 %",
            r("scale_drift", 200, 25)["alarm_ticks_pct"]
            < r("scale_drift", 800, 100)["alarm_ticks_pct"]
            < r("scale_drift", 1600, 200)["alarm_ticks_pct"],
            [r("scale_drift", w, k)["alarm_ticks_pct"] for w, k in pairs],
        ),
        (
            "평균 드리프트도 짧은 창·잦은 갱신이 흡수(blind) — 0.14 / 1.62 / 0.28 % (긴 창은 오히려 창이 드리프트를 품는다)",
            r("mean_drift", 200, 25)["alarm_ticks_pct"] <= 0.25,
            [r("mean_drift", w, k)["alarm_ticks_pct"] for w, k in pairs],
        ),
        (
            "그 대가로 급성 검출은 긴 창·드문 갱신이 강하다 — 200틱 검출 78.5 / 99.5 / 99.5 % · 말기 알람 0.22 / 4.13 / 4.08 %",
            r("step_fault", 200, 25)["detect_within_200_pct"] <= 85.0
            and r("step_fault", 800, 100)["detect_within_200_pct"] >= 98.0
            and r("step_fault", 200, 25)["late_alarm_pct"] <= 0.5
            and r("step_fault", 800, 100)["late_alarm_pct"] >= 3.5,
            {
                f"{w}/{k}": (
                    r("step_fault", w, k)["detect_within_200_pct"],
                    r("step_fault", w, k)["late_alarm_pct"],
                )
                for w, k in pairs
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 성분별 귀인(MYT)
# ═══════════════════════════════════════════════════════════════════════════
def attribution_gate(res: dict[str, Any]) -> dict[str, Any]:
    at = res["attribution"]
    a3, a2, null = at["amps"]["3.0"], at["amps"]["2.0"], at["null"]
    g3, g2 = a3["overall_accuracy_pct"], a2["overall_accuracy_pct"]
    f3, f2 = a3["families"], a2["families"]

    def mis(amp: dict[str, Any], fam: str, method: str) -> float:
        return amp["families"][fam]["misattribution_pct"][method]

    o3 = a3["families"]
    checks = [
        (
            "3σ 고장에서 MYT 조건부 기여가 주변 귀인을 이긴다 — 전체 정귀인률 cond_var 96.97 % · cond_group 96.60 % vs marginal_var 94.26 % · marginal_group 93.60 %",
            g3["myt_cond_var"] > g3["marginal_var"] > 90.0
            and g3["myt_cond_var"] >= 96.5
            and g3["myt_cond_group"] > g3["marginal_group"],
            g3,
        ),
        (
            "순서 의존 MYT 직교 분해는 순서에 흔들린다 — 전체 85.05 % (속도 98.55·접촉 99.60 % vs 위치 84.00·토크 58.05 %) · "
            "기여 합 = d² 이고 1등 기여 몫은 중앙값 55~83 %",
            g3["myt_ordered"] <= 88.0
            and g3["myt_ordered"] <= g3["myt_cond_var"] - 8.0
            and o3["TOR"]["accuracy_pct"]["myt_ordered"] <= 65.0
            and o3["CON"]["accuracy_pct"]["myt_ordered"] >= 98.0
            and 50.0 <= o3["TOR"]["median_ord_share_pct"] <= 60.0
            and o3["CON"]["median_ord_share_pct"] >= 80.0,
            f"ordered {g3['myt_ordered']} · TOR {o3['TOR']['accuracy_pct']['myt_ordered']} (share {o3['TOR']['median_ord_share_pct']} %) · "
            f"CON {o3['CON']['accuracy_pct']['myt_ordered']} (share {o3['CON']['median_ord_share_pct']} %)",
        ),
        (
            "3σ 유형별 정귀인(cond_var) — 위치 97.45 · 속도 97.25 · 토크 96.75 · 접촉 96.45 % (전부 96 % 이상)",
            all(
                f3[f]["accuracy_pct"]["myt_cond_var"] >= 96.0
                for f in ("POS", "VEL", "TOR", "CON")
            ),
            {
                f: f3[f]["accuracy_pct"]["myt_cond_var"]
                for f in ("POS", "VEL", "TOR", "CON")
            },
        ),
        (
            "상관으로 번지는 토크–접촉 오귀인 — marginal_group 9.35 / 9.05 % → MYT cond_var 3.25 / 3.55 % (약 2.7배 감소)",
            mis(a3, "TOR", "marginal_group") >= 8.0
            and mis(a3, "CON", "marginal_group") >= 8.0
            and mis(a3, "TOR", "myt_cond_var") <= 4.5
            and mis(a3, "CON", "myt_cond_var") <= 4.5
            and mis(a3, "TOR", "marginal_var") >= 6.0
            and mis(a3, "CON", "marginal_var") >= 6.0,
            {
                "TOR": (
                    mis(a3, "TOR", "marginal_var"),
                    mis(a3, "TOR", "marginal_group"),
                    mis(a3, "TOR", "myt_cond_var"),
                ),
                "CON": (
                    mis(a3, "CON", "marginal_var"),
                    mis(a3, "CON", "marginal_group"),
                    mis(a3, "CON", "myt_cond_var"),
                ),
            },
        ),
        (
            "2σ 약한 고장에서 격차가 더 벌어진다 — cond_var 90.21 % vs marginal_var 84.21 % · cond_group 89.01 % vs marginal_group 83.31 %",
            g2["myt_cond_var"] >= 88.0
            and g2["myt_cond_var"] - g2["marginal_var"] >= 4.0
            and g2["myt_cond_group"] > g2["marginal_group"],
            g2,
        ),
        (
            "2σ 토크·접촉 — marginal_var 81.45 / 79.75 % → MYT cond_var 88.85 / 89.00 % (+7~9 pp) · 상위 조건부 성분도 토크 1,777 / 접촉 1,780 건 정확",
            f2["TOR"]["accuracy_pct"]["myt_cond_var"] >= 88.0
            and f2["CON"]["accuracy_pct"]["myt_cond_var"] >= 88.0
            and f2["TOR"]["top_cond_var"].get("torque", 0) >= 1700
            and f2["CON"]["top_cond_var"].get("contact", 0) >= 1700,
            {
                "TOR": (
                    f2["TOR"]["accuracy_pct"]["marginal_var"],
                    f2["TOR"]["accuracy_pct"]["myt_cond_var"],
                ),
                "CON": (
                    f2["CON"]["accuracy_pct"]["marginal_var"],
                    f2["CON"]["accuracy_pct"]["myt_cond_var"],
                ),
            },
        ),
        (
            "고장 검출(200틱 안) — 3σ·2σ 모두 100 % (위치 지연 2틱·토크 0틱 / 2σ 지연 15·14·6·6틱)",
            all(
                f3[f]["detect_pct"] == 100.0 and f2[f]["detect_pct"] == 100.0
                for f in ("POS", "VEL", "TOR", "CON")
            ),
            {
                f: (f3[f]["median_delay_ticks"], f2[f]["median_delay_ticks"])
                for f in ("POS", "VEL", "TOR", "CON")
            },
        ),
        (
            "귀무(고장 없음) 기준선 — 알람 400건(틱당 0.100 %) · 조건부 Bonferroni(χ²₁ > 14.17) 기각은 알람의 25.75 % (이것이 조건부 귀인의 오귀인 하한)",
            null["alarm_ticks"] == 400
            and abs(null["alarm_rate_pct"] - 0.1) < 0.01
            and 20.0 <= null["cond_flag_pct_of_alarms"] <= 32.0,
            f"alarms {null['alarm_ticks']} · rate {null['alarm_rate_pct']} % · cond_flag {null['cond_flag_pct_of_alarms']} %",
        ),
        (
            "귀무 알람의 귀인 분포는 균등이 아니다 — POS 32~38 % · VEL 32~34 % · TOR 17~21 % · CON 13~16 % (주변 분산이 큰 그룹이 과대 표시)",
            null["label_share_pct"]["marginal_group"]["POS"] >= 33.0
            and null["label_share_pct"]["marginal_group"]["CON"] <= 18.0
            and null["label_share_pct"]["myt_cond_var"]["POS"] >= 28.0,
            null["label_share_pct"]["marginal_group"],
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·결정론", setup_gate),
    ("window_tail", "창 길이 꼬리(F 보정)", window_tail_gate),
    ("drift", "드리프트 · 재적합 주기", drift_gate),
    ("step_guard", "급성 계단 · 동결 가드", step_guard_gate),
    ("budget", "같은 예산 W/K", budget_gate),
    ("attribution", "MYT 조건부 귀인", attribution_gate),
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
        "--json", required=True, help="calib_budget_attribution.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append(
        "25편 게이트 — 온라인 캘리브레이션 예산 · 재적합 주기 · MYT 성분별 귀인"
    )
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
