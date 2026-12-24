"""26편 게이트 — 리드 타임 예산 · 기준선 수명 · 오래된 기준선 폐기 규칙을 한 화면에.

  · setup      — 환경 · 상수(W 200 · V 100 · L 300 · THR 24.1625 · λ₀ .4856 · λ₁ 3.1518 · c 1.25) ·
                 리드 타임 예산 A_min 500 · δ_crit 0.0031 · 표본 · 결정론
  · lead_time  — 리드 타임 300틱 동안 HOLD(드리프트에서 4.05 % 오탐, 계단 검출 100 %) ·
                 EVICT(오탐 0 %, 계단 검출 0 %) · SHRINK(오탐 0.72 %, 계단 검출 68.5 %) ·
                 승격 뒤에는 고장이 흡수(0.077 %)
  · lifetime   — 나이 a 에서 오탐 = 비중심 χ²₆(λ₀ + c(δ(a−W/2))²(R⁻¹)₀₀) · 수명 a*(δ) 이론과
                 실측이 8 % 안 (δ=0.002→721/738 · 0.004→410/398 · 0.010→224/227) ·
                 분산 드리프트 κ=0.0004 → 511/510
  · eviction   — 폐루프 7규칙×6시나리오: NEVER 드리프트 82 % · FIXED_HOLD 8.6 % · FIXED_EVICT
                 1.04 %(블라인드 45.5 %·계단 검출 68 %) · FIXED_PROACTIVE 3.89 % · ADAPT_PROACTIVE
                 정상 승격 13→3회 · ADAPT_EVICT 계단 검출 99 % · 적응은 평균 드리프트만 본다
  · promotion  — 홀드아웃 검증 V: 정상 오거절 h=1 V=100 1.25 % · 홀드아웃에서 시작한 계단
                 거절 88.75 %(V=200 98.5 %) · 창을 채우는 동안 이미 있던 고장은 통과(0.75 %) ·
                 드리프트 오거절 δ=0.010 14.25 %

    python3 experiments/physical_ai/gate26.py --json reports/physical-ai-day26/run.json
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
    from experiments.physical_ai import lead_time_budget as W
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import lead_time_budget as W  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def _ev(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    for x in res["eviction"]["rows"]:
        if x["scenario"] == scen and x["policy"] == policy:
            return x
    raise KeyError((scen, policy))


def _rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-12)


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

    z = W.D25.gen_ar1(np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, W.PHI)
    fp = {
        "d2_mean_16x120": round(float(W.D25.d2_with_true_cov(z).mean()), 6),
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
            "상수 — W 200 · V 100 · 리드 타임 L 300 · 창 임계값(F 보정 99.9 %) 24.1625 · λ₀ 0.4856 · λ₁ 3.1518 · λ₁₀ 8.9015",
            c["W"] == 200
            and c["V"] == 100
            and c["L"] == 300
            and abs(c["thr_w200"] - 24.1625) < 1e-3
            and abs(c["lam0"] - 0.4856) < 1e-3
            and abs(c["lam1"] - 3.1518) < 1e-3
            and abs(c["lam10"] - 8.9015) < 1e-3,
            f"thr {c['thr_w200']} · lam0 {c['lam0']} · lam1 {c['lam1']} · lam10 {c['lam10']}",
        ),
        (
            "리드 타임 예산 — 승격 직후 나이 200 · A_min = W/2 + V + L = 500 · A_max 1500 · δ_crit 0.0031 (a* 상수 1.2416 · c 1.25)",
            abs(c["age_at_promotion"] - 200.0) < 1e-9
            and c["a_min"] == 500
            and c["a_max"] == 1500
            and abs(c["delta_crit"] - 0.0031) < 2e-4
            and abs(c["a_star_const"] - 1.2416) < 1e-3
            and abs(c["c_hotelling"] - 1.25) < 1e-9,
            f"A_min {c['a_min']} · delta_crit {c['delta_crit']} · a* const {c['a_star_const']}",
        ),
        (
            "R 상관행렬 양정치(고유값 0.27~1.88) · (R⁻¹)₀₀ = 1.3836 · AR(1) φ=0.6 검증 lag1 0.600",
            s["r_eig"][0] > 0.25
            and abs(s["r_eig"][-1] - 1.8806) < 1e-3
            and abs(c["rinv00"] - 1.3836) < 1e-3
            and abs(s["ar1_check"]["lag1"] - 0.6) < 0.02,
            f"eig {s['r_eig'][0]}~{s['r_eig'][-1]} · rinv00 {c['rinv00']} · lag1 {s['ar1_check']['lag1']}",
        ),
        (
            "표본 — 리드 타임 1,800,000 · 수명 1,980,000(10조건×3,000×55나이) · 폐루프 19,320,000 틱(7규칙×6시나리오×100×4,600) · 검증 640,000",
            smp["lead_time"] == 1800000
            and smp["lifetime"] == 1980000
            and smp["eviction_ticks"] == 19320000
            and smp["holdout"] == 640000,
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
# B. 리드 타임 해부
# ═══════════════════════════════════════════════════════════════════════════
def lead_time_gate(res: dict[str, Any]) -> dict[str, Any]:
    lt = res["lead_time"]
    n, d, st = lt["null"], lt["drift"], lt["step"]
    checks = [
        (
            "기준선(무드리프트·무고장)에서 리드 타임 300틱 오탐 — HOLD 0.1289 % · SHRINK 0.0878 % · EVICT 0 % (전 구간 0.115 %)",
            abs(n["HOLD"]["lead_alarm_pct"] - 0.1289) < 1e-3
            and abs(n["SHRINK"]["lead_alarm_pct"] - 0.0878) < 1e-3
            and n["EVICT"]["lead_alarm_pct"] == 0.0
            and n["EVICT"]["pre_alarm_pct"] >= 0.08,
            {
                "HOLD": n["HOLD"]["lead_alarm_pct"],
                "SHRINK": n["SHRINK"]["lead_alarm_pct"],
                "EVICT": n["EVICT"]["lead_alarm_pct"],
            },
        ),
        (
            "드리프트 δ=0.005 에서 옛 기준선을 유지(HOLD)하면 리드 타임 오탐이 4.05 %(기준선의 31배) · d² 평균 11.10 (명목 6.36)",
            d["HOLD"]["lead_alarm_pct"] >= 3.5
            and d["HOLD"]["lead_alarm_pct"] <= 4.6
            and d["HOLD"]["lead_d2_mean"] >= 10.5,
            f"alarm {d['HOLD']['lead_alarm_pct']} % · d2 {d['HOLD']['lead_d2_mean']}",
        ),
        (
            "같은 리드 타임에서 점진 혼합(SHRINK)은 오탐 0.72 % — HOLD 4.05 % 와 EVICT 0 % 사이를 잡는다",
            d["HOLD"]["lead_alarm_pct"]
            > d["SHRINK"]["lead_alarm_pct"]
            > d["EVICT"]["lead_alarm_pct"]
            == 0.0
            and 0.4 <= d["SHRINK"]["lead_alarm_pct"] <= 1.2,
            f"HOLD {d['HOLD']['lead_alarm_pct']} > SHRINK {d['SHRINK']['lead_alarm_pct']} > EVICT {d['EVICT']['lead_alarm_pct']}",
        ),
        (
            "계단(+2σ, 트리거+50틱=리드 타임 한가운데) 검출 — HOLD 100 % · SHRINK 68.5 % · EVICT 0 %(기준선을 이미 버려 블라인드)",
            st["HOLD"]["lead_step_detect_pct"] == 100.0
            and abs(st["SHRINK"]["lead_step_detect_pct"] - 68.5) < 0.1
            and st["EVICT"]["lead_step_detect_pct"] == 0.0,
            {
                "HOLD": st["HOLD"]["lead_step_detect_pct"],
                "SHRINK": st["SHRINK"]["lead_step_detect_pct"],
                "EVICT": st["EVICT"]["lead_step_detect_pct"],
            },
        ),
        (
            "HOLD 의 계단 검출 지연 중앙값 16틱 · SHRINK 18틱 — 리드 타임 안에서 잡으면 200틱 안에 충분",
            st["HOLD"]["lead_step_median_delay"] == 16.0
            and st["SHRINK"]["lead_step_median_delay"] == 18.0,
            f"HOLD {st['HOLD']['lead_step_median_delay']} · SHRINK {st['SHRINK']['lead_step_median_delay']}",
        ),
        (
            "리드 타임이 끝나 후보 창(고장 50틱 포함)이 승격되면 고장은 흡수 — 승격 뒤 300틱 알람 세 정책 모두 0.077 %(기준선 수준)",
            abs(st["HOLD"]["promoted_alarm_pct"] - 0.0772) < 1e-3
            and st["HOLD"]["promoted_alarm_pct"]
            == st["EVICT"]["promoted_alarm_pct"]
            == st["SHRINK"]["promoted_alarm_pct"]
            and st["HOLD"]["promoted_alarm_pct"] <= 0.2,
            st["HOLD"]["promoted_alarm_pct"],
        ),
        (
            "드리프트는 승격 뒤에도 계속된다 — 승격 기준선도 700~1200틱 동안 다시 낡아 오탐 9.97 %(세 정책 공통)",
            d["HOLD"]["post_alarm_pct"] >= 8.0
            and d["HOLD"]["post_alarm_pct"] == d["SHRINK"]["post_alarm_pct"],
            d["HOLD"]["post_alarm_pct"],
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 기준선 수명
# ═══════════════════════════════════════════════════════════════════════════
def lifetime_gate(res: dict[str, Any]) -> dict[str, Any]:
    md, vd = res["lifetime"]["mean_drift"], res["lifetime"]["var_drift"]
    keys = ("0.002", "0.003", "0.004", "0.006", "0.008", "0.01")
    errs = {k: _rel(md[k]["a_star_theory"], md[k]["a_1pct_sim"]) for k in keys}
    ast = [
        md[k]["a_star_theory"]
        for k in ("0.001", "0.002", "0.003", "0.004", "0.006", "0.008", "0.01")
    ]
    sims = [
        md[k]["a_1pct_sim"]
        for k in ("0.001", "0.002", "0.003", "0.004", "0.006", "0.008", "0.01")
    ]
    fpr600 = {
        k: (md[k]["fpr_sim_pct"][6], md[k]["fpr_theo_pct"][6])
        for k in ("0.002", "0.004", "0.006", "0.008")
    }
    checks = [
        (
            "수명 이론 — a*(δ) = W/2 + 1.2416/δ (틱당 오탐 1 % = 예산의 10배가 되는 나이): δ 0.002→720.8 · 0.004→410.4 · 0.010→224.2",
            abs(md["0.002"]["a_star_theory"] - 720.8) < 0.2
            and abs(md["0.004"]["a_star_theory"] - 410.4) < 0.2
            and abs(md["0.01"]["a_star_theory"] - 224.2) < 0.2,
            {
                k: md[k]["a_star_theory"]
                for k in ("0.001", "0.002", "0.004", "0.006", "0.01")
            },
        ),
        (
            "이론과 시뮬레이션(3,000 에피소드·55 나이)의 수명이 δ 0.002~0.010 전부 8 % 안 — 721/738 · 514/538 · 410/398 · 307/300 · 255/261 · 224/227",
            all(md[k]["a_1pct_sim"] is not None and errs[k] <= 0.08 for k in keys),
            {
                k: f"{md[k]['a_star_theory']}/{md[k]['a_1pct_sim']} ({errs[k] * 100:.1f} %)"
                for k in keys
            },
        ),
        (
            "수명은 δ 에 단조 감소 — 1342 → 721 → 514 → 410 → 307 → 255 → 224 (이론) · 1250 → 738 → 538 → 398 → 300 → 261 → 227 (실측)",
            all(ast[i] > ast[i + 1] for i in range(len(ast) - 1))
            and all(sims[i] > sims[i + 1] for i in range(len(sims) - 1)),
            [
                md[k]["a_star_theory"]
                for k in ("0.001", "0.002", "0.003", "0.004", "0.006", "0.008", "0.01")
            ],
        ),
        (
            "나이 600틱의 오탐 이론/실측 — δ=0.002 0.53/0.53 % · 0.004 6.47/4.64 % · 0.006 36.6/27.8 % · 0.008 81.1/65.9 % (40 % 안)",
            all(_rel(fpr600[k][1], fpr600[k][0]) <= 0.45 for k in fpr600),
            {k: f"{v[1]}/{v[0]} %" for k, v in fpr600.items()},
        ),
        (
            "리드 타임 예산 경계 — a*(0.003)=513.9 는 A_min 500 위, a*(0.004)=410.4 는 아래 → δ_crit 0.0031 보다 빠른 드리프트는 A_min=500 안에 수명이 안 들어온다",
            md["0.003"]["a_star_theory"] >= 500.0
            and md["0.004"]["a_star_theory"] < 500.0
            and res["constants"]["a_min"] == 500
            and abs(res["constants"]["delta_crit"] - 0.0031) < 2e-4,
            f"a*(0.003) {md['0.003']['a_star_theory']} · a*(0.004) {md['0.004']['a_star_theory']} · A_min 500 · δ_crit {res['constants']['delta_crit']}",
        ),
        (
            "분산 드리프트(스케일 1→1+κ(t−W)) — κ=0.0004/틱: 이론 510.7 vs 실측 510.0 (1 % 안) · s* = 1.164 (F(6,194) 99 % 분위로 1 % 오탐)",
            abs(vd["0.0004"]["a_star_theory"] - 510.7) < 0.2
            and vd["0.0004"]["a_1pct_sim"] is not None
            and _rel(vd["0.0004"]["a_1pct_sim"], vd["0.0004"]["a_star_theory"]) <= 0.02
            and abs(vd["0.0004"]["s_star"] - 1.1643) < 1e-3,
            f"κ=0.0004 {vd['0.0004']['a_star_theory']}/{vd['0.0004']['a_1pct_sim']} · s* {vd['0.0004']['s_star']}",
        ),
        (
            "분산 드리프트 κ=0.0002 → 수명 이론 921.4 vs 실측 815.6 (11 % 안, AR(1)·유한 창으로 실측이 조금 이르다) · κ=0.0001 은 격자 밖(이론 1743)",
            _rel(vd["0.0002"]["a_1pct_sim"], vd["0.0002"]["a_star_theory"]) <= 0.15
            and vd["0.0001"]["a_star_theory"] > 1450.0,
            {k: (v["a_star_theory"], v["a_1pct_sim"]) for k, v in vd.items()},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 폐기 규칙 폐루프
# ═══════════════════════════════════════════════════════════════════════════
def eviction_gate(res: dict[str, Any]) -> dict[str, Any]:
    def e(scen, pol):
        return _ev(res, scen, pol)

    checks = [
        (
            "갱신하지 않는 기준선(NEVER)은 드리프트에서 무너진다 — δ=0.002 62.4 % · δ=0.004 81.7 % 알람(기준선 0.13 %) · 분산 드리프트 3.6 %",
            e("drift_002", "NEVER")["alarm_pct"] >= 55.0
            and e("drift_004", "NEVER")["alarm_pct"] >= 75.0
            and 2.5 <= e("var_drift", "NEVER")["alarm_pct"] <= 5.0
            and e("null", "NEVER")["alarm_pct"] <= 0.2,
            {
                "null": e("null", "NEVER")["alarm_pct"],
                "drift_002": e("drift_002", "NEVER")["alarm_pct"],
                "drift_004": e("drift_004", "NEVER")["alarm_pct"],
                "var_drift": e("var_drift", "NEVER")["alarm_pct"],
            },
        ),
        (
            "갱신하는 규칙은 계단 고장을 흡수한다 — 고장 뒤 300~600틱 알람: NEVER 5.08 % (계속 보임) vs FIXED_PROACTIVE 0.48 % · ADAPT_HOLD 1.82 %",
            e("step", "NEVER")["late_alarm_pct"] >= 4.0
            and e("step", "FIXED_PROACTIVE")["late_alarm_pct"] <= 0.7
            and e("step", "ADAPT_HOLD")["late_alarm_pct"] <= 2.5,
            {
                p: e("step", p)["late_alarm_pct"]
                for p in (
                    "NEVER",
                    "FIXED_HOLD",
                    "FIXED_PROACTIVE",
                    "ADAPT_HOLD",
                    "ADAPT_PROACTIVE",
                )
            },
        ),
        (
            "정상(무드리프트)에서는 적응 만료가 승격을 줄인다 — FIXED_PROACTIVE 13.0회 vs ADAPT_PROACTIVE 3.0회 · 알람은 0.126 vs 0.130 % 로 같다",
            e("null", "FIXED_PROACTIVE")["promotions_per_episode"] >= 12.0
            and e("null", "ADAPT_PROACTIVE")["promotions_per_episode"] <= 4.0
            and 0.08 <= e("null", "ADAPT_PROACTIVE")["alarm_pct"] <= 0.2
            and 0.08 <= e("null", "FIXED_PROACTIVE")["alarm_pct"] <= 0.2,
            {
                "FIXED": (
                    e("null", "FIXED_PROACTIVE")["promotions_per_episode"],
                    e("null", "FIXED_PROACTIVE")["alarm_pct"],
                ),
                "ADAPT": (
                    e("null", "ADAPT_PROACTIVE")["promotions_per_episode"],
                    e("null", "ADAPT_PROACTIVE")["alarm_pct"],
                ),
            },
        ),
        (
            "드리프트 δ=0.002 에서 세 선택지 — HOLD 0.778 %(리드 타임 동안 낡은 기준선 유지) · PROACTIVE 0.475 % · EVICT 0.177 % 지만 블라인드 45.5 %",
            e("drift_002", "FIXED_HOLD")["alarm_pct"]
            > e("drift_002", "FIXED_PROACTIVE")["alarm_pct"]
            > e("drift_002", "FIXED_EVICT")["alarm_pct"]
            and abs(e("drift_002", "FIXED_EVICT")["blind_pct"] - 45.5) < 0.1
            and abs(e("drift_002", "FIXED_PROACTIVE")["blind_pct"] - 0.0) < 1e-9,
            {
                p: (e("drift_002", p)["alarm_pct"], e("drift_002", p)["blind_pct"])
                for p in ("FIXED_HOLD", "FIXED_PROACTIVE", "FIXED_EVICT")
            },
        ),
        (
            "δ=0.004 ≥ δ_crit(0.0031) — 리드 타임 L=300 이 만료 예산 400 을 넘어선다: FIXED_HOLD 8.61 % · FIXED_PROACTIVE 3.89 % · FIXED_EVICT 1.04 %(블라인드 45.5 %)",
            e("drift_004", "FIXED_HOLD")["alarm_pct"] >= 7.5
            and e("drift_004", "FIXED_PROACTIVE")["alarm_pct"] >= 3.0
            and e("drift_004", "FIXED_EVICT")["active_alarm_pct"] >= 1.5,
            {
                p: (
                    e("drift_004", p)["alarm_pct"],
                    e("drift_004", p)["active_alarm_pct"],
                )
                for p in ("FIXED_HOLD", "FIXED_PROACTIVE", "FIXED_EVICT")
            },
        ),
        (
            "폐기(EVICT)는 리드 타임이 블라인드가 된다 — 계단 200틱 검출 FIXED_EVICT 68.0 %(블라인드 45.5 %) vs FIXED_HOLD 100 % · FIXED_PROACTIVE 100 %",
            abs(e("step", "FIXED_EVICT")["detect_200_pct"] - 68.0) < 0.1
            and e("step", "FIXED_HOLD")["detect_200_pct"] == 100.0
            and e("step", "FIXED_PROACTIVE")["detect_200_pct"] == 100.0,
            {
                p: (e("step", p)["detect_200_pct"], e("step", p)["blind_pct"])
                for p in ("FIXED_EVICT", "FIXED_HOLD", "FIXED_PROACTIVE")
            },
        ),
        (
            "적응 만료는 승격을 줄여 블라인드도 줄인다 — ADAPT_EVICT 블라인드 19.5 %·승격 3.0회·계단 검출 99.0 % (FIXED_EVICT 45.5 %·7회·68.0 %)",
            e("step", "ADAPT_EVICT")["detect_200_pct"] >= 98.0
            and e("step", "ADAPT_EVICT")["blind_pct"] <= 22.0
            and e("step", "ADAPT_EVICT")["promotions_per_episode"] <= 4.0,
            {
                "ADAPT_EVICT": (
                    e("step", "ADAPT_EVICT")["detect_200_pct"],
                    e("step", "ADAPT_EVICT")["blind_pct"],
                    e("step", "ADAPT_EVICT")["promotions_per_episode"],
                ),
                "FIXED_EVICT": (
                    e("step", "FIXED_EVICT")["detect_200_pct"],
                    e("step", "FIXED_EVICT")["blind_pct"],
                    e("step", "FIXED_EVICT")["promotions_per_episode"],
                ),
            },
        ),
        (
            "적응 만료는 평균 이동만 본다 — 분산 드리프트에서 ADAPT_PROACTIVE 0.420 % vs FIXED_PROACTIVE 0.221 % (창 분산 추세는 추정기에 없다)",
            e("var_drift", "ADAPT_PROACTIVE")["alarm_pct"]
            > e("var_drift", "FIXED_PROACTIVE")["alarm_pct"] * 1.5
            and e("var_drift", "FIXED_PROACTIVE")["alarm_pct"] <= 0.3,
            {
                "ADAPT": e("var_drift", "ADAPT_PROACTIVE")["alarm_pct"],
                "FIXED": e("var_drift", "FIXED_PROACTIVE")["alarm_pct"],
            },
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 홀드아웃 검증 V
# ═══════════════════════════════════════════════════════════════════════════
def promotion_gate(res: dict[str, Any]) -> dict[str, Any]:
    ho = res["holdout"]
    nu, sh, sw, dr = ho["null"], ho["step_holdout"], ho["step_window"], ho["drift"]
    checks = [
        (
            "정상 스트림에서 홀드아웃 오거절 — V=100틱: 알람 0건 허용(h=0)이면 12.25 %, 1건 허용(h=1)이면 1.25 % · V=200 이면 2.50 % (홀드아웃 알람 평균 0.14건)",
            abs(nu["100"]["refuse_h0_pct"] - 12.25) < 0.1
            and abs(nu["100"]["refuse_h1_pct"] - 1.25) < 0.1
            and abs(nu["200"]["refuse_h1_pct"] - 2.5) < 0.1
            and abs(nu["100"]["mean_alarms"] - 0.14) < 0.02,
            {
                "V=100": (
                    nu["100"]["refuse_h0_pct"],
                    nu["100"]["refuse_h1_pct"],
                    nu["100"]["mean_alarms"],
                ),
                "V=200": (nu["200"]["refuse_h1_pct"], nu["200"]["mean_alarms"]),
            },
        ),
        (
            "홀드아웃에서 시작한 +2σ 계단 고장은 거절된다 — h=1 거절률 V=25 33.0 % → 50 65.5 % → 100 88.75 % → 200 98.5 % (단조 증가)",
            abs(sh["25"]["refuse_h1_pct"] - 33.0) < 0.1
            and abs(sh["50"]["refuse_h1_pct"] - 65.5) < 0.1
            and abs(sh["100"]["refuse_h1_pct"] - 88.75) < 0.1
            and abs(sh["200"]["refuse_h1_pct"] - 98.5) < 0.1,
            {k: sh[k]["refuse_h1_pct"] for k in ("25", "50", "100", "200")},
        ),
        (
            "창을 채우는 동안 이미 들어와 있던 고장은 후보 창 자체가 오염돼 검증을 통과한다 — h=1 거절 V=100 0.75 %(정상 1.25 % 와 같은 수준)",
            sw["100"]["refuse_h1_pct"] <= nu["100"]["refuse_h1_pct"] + 0.01
            and sw["100"]["refuse_h1_pct"] <= 1.0,
            {
                "step_window V=100": sw["100"]["refuse_h1_pct"],
                "null V=100": nu["100"]["refuse_h1_pct"],
            },
        ),
        (
            "홀드아웃 알람 수가 신호를 드러낸다 — V=100틱에서 정상 0.14건 vs 계단 4.96건(35배)",
            sh["100"]["mean_alarms"] >= 4.0
            and sh["100"]["mean_alarms"] >= 25.0 * nu["100"]["mean_alarms"],
            {
                "null": nu["100"]["mean_alarms"],
                "step_holdout": sh["100"]["mean_alarms"],
            },
        ),
        (
            "드리프트 오거절은 δ 에 단조 증가 — V=100틱 h=1: δ=0.002 1.25 % · 0.004 2.0 % · 0.006 4.0 % · 0.008 8.0 % · 0.010 14.25 %",
            all(
                dr[a]["100"]["refuse_h1_pct"] < dr[b]["100"]["refuse_h1_pct"]
                for a, b in (
                    ("0.002", "0.004"),
                    ("0.004", "0.006"),
                    ("0.006", "0.008"),
                    ("0.008", "0.01"),
                )
            )
            and abs(dr["0.01"]["100"]["refuse_h1_pct"] - 14.25) < 0.1,
            {k: v["100"]["refuse_h1_pct"] for k, v in dr.items()},
        ),
        (
            "검증 길이 V 의 가격 — V=25→100: 정상 오거절 0→1.25 % · 계단 거절 33.0→88.75 % (긴 홀드아웃은 조용한 정상을 조금 버리고 고장을 잡는다)",
            nu["25"]["refuse_h1_pct"] == 0.0
            and nu["100"]["refuse_h1_pct"] >= 1.0
            and sh["100"]["refuse_h1_pct"] - sh["25"]["refuse_h1_pct"] >= 50.0,
            {
                "null V25/V100": (
                    nu["25"]["refuse_h1_pct"],
                    nu["100"]["refuse_h1_pct"],
                ),
                "step V25/V100": (
                    sh["25"]["refuse_h1_pct"],
                    sh["100"]["refuse_h1_pct"],
                ),
            },
        ),
        (
            "V=200 은 빠른 드리프트에서 승격이 85.75 % 보류된다 — δ=0.010·V=200 거절 85.75 %(V=100 14.25 %) · δ=0.008·V=200 69.75 %",
            abs(dr["0.01"]["200"]["refuse_h1_pct"] - 85.75) < 0.1
            and abs(dr["0.008"]["200"]["refuse_h1_pct"] - 69.75) < 0.1,
            {
                "δ=0.010": (
                    dr["0.01"]["100"]["refuse_h1_pct"],
                    dr["0.01"]["200"]["refuse_h1_pct"],
                ),
                "δ=0.008": (
                    dr["0.008"]["100"]["refuse_h1_pct"],
                    dr["0.008"]["200"]["refuse_h1_pct"],
                ),
            },
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·결정론", setup_gate),
    ("lead_time", "리드 타임 해부 — HOLD·EVICT·SHRINK", lead_time_gate),
    ("lifetime", "기준선 수명 a*(δ)", lifetime_gate),
    ("eviction", "폐기 규칙 폐루프", eviction_gate),
    ("promotion", "홀드아웃 검증 V", promotion_gate),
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
        "--json", required=True, help="lead_time_budget.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("26편 게이트 — 리드 타임 예산 · 기준선 수명 · 오래된 기준선 폐기 규칙")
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
