"""무선 FW QA #26 — 드리프트 인식 EB-X 사전분포 · 조건부 하한 · 평균(z²) 스크린.

무선 FW QA #25 는 EB-X 경계의 드리프트 누수(약한 고리)를 스트림 풀링
하한(EB_X_PF)으로 막았지만 단일 지표 회귀(B1) 검출을 90.5 → 82.5 % 로
되돌려 줬고, 순위·런 스크린은 기울기 대비보다 G2/G1 판별력이 낮았다.
이 편은 #25 README 가 남긴 세 갈래를 잰다.

  A. 드리프트 인식 EB-X 사전분포 (EB_X_DR)
     영가설(mu0, vu0)과 중심(mt, mc)은 안정 스트림 그대로 두고, 과대산포
     슬랩을 운영 이력의 드리프트 블록(캘리브레이션 8,000 중 1,200 스트림)
     만으로 따로 적합한다. 스트림 수준 드리프트 사후확률 P_D 를 12지표
     증거 u 의 결합 우도비(안정 EB-X 혼합 사전 대 드리프트 슬랩, 사전확률
     15 %)로 구하고, 지표별 rho_tilde 를 (1 − P_D) rho_S + P_D rho_D 로
     섞는다. 실측: G2 차단 7.24 → 4.3 % 로 내려가지만 B1 검출도
     90.5 → 86.3 % 로 함께 빠진다(P_D≥0.5 가 G2 80.7 % · B1 16.1 %).

  B. 스트림 지표 산포가 비정상일 때만 거는 조건부 하한 (EB_X_CF)
     #24 조건부 기울기 스크린의 K 조건부 정규점수 z_m 을 지표 방향으로
     모아, 최댓값 지표 하나를 뺀 나머지의 평균 z² 을 지표 산포 통계
     S_scatter 로 쓴다(K 조건부라 기저율에 평평하다). 안정 캘리브레이션의
     열람별 (1−q) 분위수를 넘는 스트림(sticky)에만 하한
     rho_tilde_j <- max(rho_tilde_j, rho20) 을 건다. 트리거(q=0.05, sticky)
     G2 54.5 % · G3 99.0 % · G1 22.8 % · B1 9.2 %(30,000회) — 단일 지표
     회귀는 거의 건드리지 않는다.

  C. 평균(z²) 풀링 조건부 기울기 스크린 (S_cond_mean)
     #24 스크린의 지표 풀링을 중앙값에서 평균으로 바꾼다:
     S_mean = mean_{K≥1} z_m² (정보 지표 6개 이상). 안정 앙상블에서 열람별
     문턱을 다시 교정한다(q=0.05). sticky(2..6) G2/G1 이 31.9/20.0 →
     35.9/17.7 %(승수 1.59 → 2.02)로 오르고 G0 8.7 → 5.5 % 도 내려간다.
     대가는 버스트 민감도 — G3 의심률이 73.1 → 97.0 % 로 뛴다(버스트
     스위치가 따로 받는다). 가드 규칙 EB_X_DS_CM 은 #24 EB_X_DS_CK 의
     가드 스크린만 이 평균 스크린으로 바꾼 것이다(평균 통계 [1] 을 평균
     문턱과 비교 — 초기 구현은 중앙값 통계 [0] 을 비교하던 버그라 정정).

  D. 규칙 (8규칙 × 8기준)
     OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천 5/8) · EB_X_DR ·
     EB_X_CF · EB_X_DS_CM. 참고 행: EB_X_DS_CK(#24) · EB_X_PF(#25 풀링
     하한) · EB_X_DR_CF · EB_X_CF_CM · EB_2S.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 ×
30,000회, #18~#25 와 같은 시드 20261223+)의 몬테카를로 모의 결과다
(실장비 측정값 아님).

    python3 experiments/wireless/day26/drift_prior_gate.py \
        --json reports/wireless-day26/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
from pathlib import Path

import numpy as np

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day24 import drift_screen_v2 as SP24
from experiments.wireless.day25 import drift_cov_rank as SP25

# ── #17~#25 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP25.RUN_S
THETA_OK = SP25.THETA_OK
THETA = SP25.THETA
ALPHA_SIDE = SP25.ALPHA_SIDE
LOOKS = SP25.LOOKS
N_MAX = SP25.N_MAX
M_FULL = SP25.M_FULL
INTERVALS = SP25.INTERVALS
LEVEL = SP25.LEVEL
REPS_DEFAULT = SP25.REPS_DEFAULT
SEED_BASE = SP25.SEED_BASE
RHO_FINE = SP25.RHO_FINE
RHO_CAP = SP25.RHO_CAP
CROSS_TRIM = SP25.CROSS_TRIM
ADAPT_START = SP25.ADAPT_START
BURST_ALPHA = SP25.BURST_ALPHA
BURST_ROUNDS = SP25.BURST_ROUNDS
BURST_SEED = SP25.BURST_SEED
SCENARIOS = SP25.SCENARIOS
SCENARIO_ORDER = SP25.SCENARIO_ORDER
GOOD_SCENARIOS = SP25.GOOD_SCENARIOS
BAD_SCENARIOS = SP25.BAD_SCENARIOS
DRIFT_SIGMAS = SP25.DRIFT_SIGMAS
DRIFT_PHI = SP25.DRIFT_PHI
BURST_RATES = SP25.BURST_RATES
BURST_LEN = SP25.BURST_LEN
BURST_P = SP25.BURST_P
BURST_BASE = SP25.BURST_BASE
RAMP_ENDS = SP25.RAMP_ENDS
_HI_OBF = SP25._HI_OBF
_HI_FIXED = SP25._HI_FIXED
_HI_KD15 = SP25._HI_KD15
DRIFT_MARGIN = SP25.DRIFT_MARGIN
BASELINES = SP25.BASELINES
BASELINE_REPS = SP25.BASELINE_REPS
BASELINE_SEED = SP25.BASELINE_SEED

# ── #26 설정 ────────────────────────────────────────────────────────────────
MIN_LOOK = 2  # n=40(열람 2)부터 — 구간 3개 이상
MIN_INFO = 6  # K≥1 지표가 이만큼은 있어야 평균을 본다
Q_SLOPE = SP24.SCREEN_Q2  # 0.05 — #24 조건부 기울기 스크린 운영점
Q_GRID = (0.05, 0.10, 0.20)
SCATTER_Q = 0.05  # 지표 산포 트리거 운영점 — 열람당 영가설 5 %, sticky
SCATTER_QS = (0.01, 0.02, 0.05, 0.10)
PRIOR_DRIFT = 0.15  # 운영 이력의 드리프트 비중 — SHRUNK #20 캘리브레이션 혼합과 같은 값
CAL_REPS = SG20.CAL_REPS
CAL_MIX = SG20.CAL_MIX
N_CAL_DRIFT = int(round(CAL_REPS * CAL_MIX[1]))  # 1,200 — 드리프트 슬랩 적합 블록
DRIFT_ITERS = 300
STICKY = True

# ── 규칙 표 — 8규칙(주) + 참고 4행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_DR",
    "EB_X_CF",
    "EB_X_DS_CM",
)
EXTRA_METHODS = ("EB_X_DS_CK", "EB_X_PF", "EB_X_DR_CF", "EB_X_CF_CM", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_DS": "eb_x_ds",
    "EB_X_DR": "eb_x_dr",
    "EB_X_CF": "eb_x_cf",
    "EB_X_DS_CM": "eb_x_ds_cm",
    "EB_X_DS_CK": "eb_x_ds_ck",
    "EB_X_PF": "eb_x_pf",
    "EB_X_DR_CF": "eb_x_dr_cf",
    "EB_X_CF_CM": "eb_x_cf_cm",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#25 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_DR": "#26 — 드리프트 인식 EB-X 사전분포 (드리프트 블록만 적합)",
    "EB_X_CF": "#26 — EB-X + 조건부 지표 산포 트리거에서만 풀링 하한",
    "EB_X_DS_CM": "#26 — EB-X + 평균(z²) 풀링 조건부 기울기 스크린 가드",
    "EB_X_DS_CK": "#24 — EB-X + 중앙값(z²) 조건부 기울기 스크린 가드",
    "EB_X_PF": "#25 — EB-X + 무조건 스트림 풀링 하한",
    "EB_X_DR_CF": "#26 참고 — 드리프트 인식 사전 + 조건부 하한",
    "EB_X_CF_CM": "#26 참고 — 조건부 하한 + 평균(z²) 풀링 조건부 기울기 스크린 가드",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 평균(z²) 풀링 조건부 기울기 스크린 ────────────────────────────────────
def _cond_z2(hist, i: int, table: dict) -> np.ndarray:
    """(reps, M) K 조건부 정규점수 z_m 의 제곱, K_m=0 은 NaN."""
    z = SP24.cond_z(hist, i, table)
    return np.where(hist[i] > 0, z**2, np.nan)


def cond_stat_mean(hist, i: int, table: dict | None = None) -> np.ndarray:
    """S_mean = mean_{m: K≥1} z_m² — 정보 지표 MIN_INFO 미만이면 NaN(맑음)."""
    table = table if table is not None else SP24.get_cond_table()
    reps = hist[0].shape[0]
    out = np.full(reps, np.nan)
    if i < MIN_LOOK:
        return out
    z2 = _cond_z2(hist, i, table)
    ok = (hist[i] > 0).sum(axis=1) >= MIN_INFO
    if ok.any():
        out[ok] = np.nanmean(z2[ok], axis=1)
    return out


def calibrate_mean(
    cal: list, n_stable: int, qs=Q_GRID, table: dict | None = None
) -> dict:
    """안정(θ=2 %) 앙상블에서 열람별 평균 스크린 문턱 = 경험적 분위수 (1−q)."""
    table = table if table is not None else SP24.get_cond_table()
    out: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        s = cond_stat_mean(cal, i, table)[:n_stable]
        f = s[np.isfinite(s)]
        rec: dict = {
            "n": int(LOOKS[i]),
            "n_stable": int(n_stable),
            "n_finite": int(len(f)),
            "q50": float(np.quantile(f, 0.50)),
            "q90": float(np.quantile(f, 0.90)),
            "q95": float(np.quantile(f, 0.95)),
            "q99": float(np.quantile(f, 0.99)),
        }
        for q in qs:
            rec[f"thr_{q}"] = float(np.quantile(f, 1.0 - q))
        rec["thr"] = rec[f"thr_{Q_SLOPE}"]
        out[i] = rec
    return out


def mean_flag_arrays(hist, i: int, q: float, thr_mean: dict, cache: dict) -> np.ndarray:
    """열람 i 의 평균 스크린 의심 (reps,) — NaN(정보 부족)은 의심 아님.

    평균(z²) 통계 S_mean(cond_stat_arrays 의 [1])을 평균 문턱 thr_mean 과 비교한다.
    ([0] 은 중앙값 통계 S_median 이라 #24 중앙값 스크린 전용이다.)
    """
    key = ("meanflag", q, i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = cond_stat_arrays(hist, i, cache)[1]
            t = float(thr_mean[i][f"thr_{q}"])
            cache[key] = np.where(np.isfinite(s), s > t, False)
    return cache[key]


def cond_stat_arrays(hist, i: int, cache: dict) -> tuple[np.ndarray, np.ndarray]:
    """(S_median, S_mean) — 한 열람에서 두 통계를 한 번만 계산해 공유한다."""
    key = ("condstat", i)
    if key not in cache:
        table = SP24.get_cond_table()
        cache[key] = (
            SP24.cond_screen_stat(hist, i, table),
            cond_stat_mean(hist, i, table),
        )
    return cache[key]


# ── B. 조건부 지표 산포 트리거 + 하한 ───────────────────────────────────────
def metric_scatter_stat(hist, i: int, table: dict | None = None) -> np.ndarray:
    """S_scatter = 최댓값 지표 1개를 뺀 나머지 정보 지표의 평균 z² (K 조건부).

    드리프트는 12지표가 함께 들려 K 조건부 z_m 이 여러 지표에서 크고, 단일 지표
    회귀(B1/B4)는 한 지표만 크다 — 최댓값 하나를 빼면 나머지는 영가설 수준이다.
    """
    table = table if table is not None else SP24.get_cond_table()
    reps = hist[0].shape[0]
    out = np.full(reps, np.nan)
    if i < MIN_LOOK:
        return out
    z2 = _cond_z2(hist, i, table)
    ok = (hist[i] > 0).sum(axis=1) >= MIN_INFO
    if ok.any():
        vals = np.where(np.isfinite(z2[ok]), z2[ok], -1.0)
        srt = np.sort(vals, axis=1)[:, :-1]
        out[ok] = np.nanmean(np.where(srt < 0.0, np.nan, srt), axis=1)
    return out


def calibrate_scatter(
    cal: list, n_stable: int, qs=SCATTER_QS, table: dict | None = None
) -> dict:
    """안정 앙상블에서 열람별 지표 산포 문턱 = 경험적 분위수 (1−q)."""
    table = table if table is not None else SP24.get_cond_table()
    out: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        s = metric_scatter_stat(cal, i, table)[:n_stable]
        f = s[np.isfinite(s)]
        rec: dict = {
            "n": int(LOOKS[i]),
            "n_stable": int(n_stable),
            "q50": float(np.quantile(f, 0.50)),
            "q90": float(np.quantile(f, 0.90)),
            "q95": float(np.quantile(f, 0.95)),
            "q99": float(np.quantile(f, 0.99)),
        }
        for q in qs:
            rec[f"thr_{q}"] = float(np.quantile(f, 1.0 - q))
        out[i] = rec
    return out


def scatter_flag_arrays(
    hist, i: int, q: float, thr_scatter: dict, cache: dict
) -> np.ndarray:
    """열람 i 의 지표 산포 이상 플래그 (reps,)."""
    key = ("scflag", q, i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = scatter_stat_arrays(hist, i, cache)
            t = float(thr_scatter[i][f"thr_{q}"])
            cache[key] = np.where(np.isfinite(s), s > t, False)
    return cache[key]


def scatter_stat_arrays(hist, i: int, cache: dict) -> np.ndarray:
    key = ("scstat", i)
    if key not in cache:
        cache[key] = metric_scatter_stat(hist, i, SP24.get_cond_table())
    return cache[key]


# ── A(사전분포). 드리프트 인식 EB-X 사전분포 ────────────────────────────────
def fit_drift_prior(
    cal: list,
    n_stable: int,
    n_drift: int = N_CAL_DRIFT,
    ebx: dict | None = None,
    max_iter: int = DRIFT_ITERS,
) -> dict:
    """드리프트 블록(cal[n_stable : n_stable+n_drift])만으로 EB-X 슬랩을 따로 적합.

    중심 (mt, mc) 와 영가설 (mu0, vu0) 은 안정 EB-X 사전을 그대로 두고,
    u = max(log φ_time − mt, log φ_cross − mc) 의 드리프트 스트림 표본에
    (1 − pi_d) N(mu0, vu0) + pi_d N(mu_d, tau_d² + vu0) 를 EM 으로 맞춘다.
    """
    if ebx is None:
        ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    out: dict = {}
    lo = n_stable
    hi = n_stable + n_drift
    for i in range(1, len(LOOKS)):
        p = ebx[i]
        yt, yc = SP22.raw_log_stats_excl(cal, i)
        u = np.maximum(yt - p["mt"], yc - p["mc"])
        ud = u[lo:hi].ravel()
        mu0 = float(p["mu0"])
        vu0 = float(p["vu0"])
        pi_d = 0.7
        mu_d = float(np.median(ud))
        tau_d2 = 0.25
        for _ in range(max_iter):
            lf0 = -0.5 * (ud - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
            lf1 = -0.5 * (ud - mu_d) ** 2 / (tau_d2 + vu0) - 0.5 * math.log(
                tau_d2 + vu0
            )
            a = math.log(max(1.0 - pi_d, 1e-9)) + lf0
            b = math.log(max(pi_d, 1e-9)) + lf1
            r = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
            pi_d = float(r.mean())
            mu_d = float((r * ud).sum() / max(float(r.sum()), 1e-9))
            tau_d2 = float(
                max(
                    1e-4,
                    (r * ((ud - mu_d) ** 2 - vu0)).sum() / max(float(r.sum()), 1e-9),
                )
            )
        out[i] = {
            "mu_d": mu_d,
            "tau_d2": tau_d2,
            "pi_d": pi_d,
            "n_drift": int(n_drift),
            "n_samples": int(ud.size),
        }
    return out


def drift_posterior(
    hist, i: int, ebx: dict, drift_pars: dict, prior_d: float = PRIOR_DRIFT
) -> dict:
    """스트림 수준 드리프트 사후 P_D 로 지표별 ρ̃ 를 혼합한 드리프트 인식 EB-X 사후량."""
    p = ebx[i]
    yt, yc = SP22.raw_log_stats_excl(hist, i)
    u = np.maximum(yt - p["mt"], yc - p["mc"])
    mu0, vu0 = float(p["mu0"]), float(p["vu0"])
    pi1, mu1, tau2 = float(p["pi1"]), float(p["mu1"]), float(p["tau2"])
    # 안정 EB-X 혼합 사전의 지표별 밀도
    f0 = np.exp(-0.5 * (u - mu0) ** 2 / vu0) / math.sqrt(vu0)
    f1 = np.exp(-0.5 * (u - mu1) ** 2 / (tau2 + vu0)) / math.sqrt(tau2 + vu0)
    f_s = (1.0 - pi1) * f0 + pi1 * f1
    # 드리프트 블록으로 따로 적합한 슬랩의 지표별 밀도
    d = drift_pars[i]
    mu_d, tau_d2 = float(d["mu_d"]), float(d["tau_d2"])
    f_d = np.exp(-0.5 * (u - mu_d) ** 2 / (tau_d2 + vu0)) / math.sqrt(tau_d2 + vu0)
    llr = np.log(np.maximum(f_d, 1e-300)).sum(axis=1) - np.log(
        np.maximum(f_s, 1e-300)
    ).sum(axis=1)
    lo = math.log(prior_d / (1.0 - prior_d)) + llr
    p_d = 1.0 / (1.0 + np.exp(-np.clip(lo, -50.0, 50.0)))
    # 안정 사후 ρ̃ 와 드리프트 슬랩 사후 ρ̃
    post = SP22.eb_posterior_x(hist, i, ebx)
    rho_s = post["rho"]
    w = tau_d2 / (tau_d2 + vu0)
    m = mu_d + w * (u - mu_d)
    s2 = tau_d2 * vu0 / (tau_d2 + vu0)
    ex_d = np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0)
    rho_d = np.clip(ex_d / (LOOKS[i] - 1.0), 0.0, RHO_CAP)
    rho = (1.0 - p_d[:, None]) * rho_s + p_d[:, None] * rho_d
    return {"u": u, "P_D": p_d, "rho": rho, "rho_s": rho_s, "rho_d": rho_d}


def dr_arrays(hist, i: int, ebx: dict, drift_pars: dict, cache: dict) -> dict:
    key = ("dr", i)
    if key not in cache:
        cache[key] = drift_posterior(hist, i, ebx, drift_pars)
    return cache[key]


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    kind = METHOD_KIND[method]
    if kind == "day20_2s":
        out = SG20.evaluate_method(hist, "EB_2S", null_mask, bad_mask, eb20, eb20, {})
        out.setdefault("switch_stream_pct", 0.0)
        out.setdefault("guard_stream_pct", 0.0)
        out.setdefault("drift_guard_stream_pct", 0.0)
        return out
    if cache is None:
        cache = {}
    return _evaluate(
        hist,
        kind,
        null_mask,
        bad_mask,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
        cache,
    )


def _evaluate(
    hist,
    kind: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
    cache: dict,
) -> dict:
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    drift_guarded = np.zeros(reps, bool)
    sticky = np.zeros(reps, bool)
    sc_sticky = np.zeros(reps, bool)
    dr_flag = np.zeros(reps, bool)
    old_kinds = ("eb_x_ds",)
    ck_kinds = ("eb_x_ds_ck",)
    cm_kinds = ("eb_x_ds_cm", "eb_x_cf_cm")
    cf_kinds = ("eb_x_cf", "eb_x_dr_cf", "eb_x_cf_cm")
    dr_kinds = ("eb_x_dr", "eb_x_dr_cf")

    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
        ds = np.zeros(len(alive_idx), dtype=bool)
        if kind == "fixed_obf":
            hi = np.full(ka.shape, _HI_FIXED[i], dtype=np.int32)
        elif kind == "fixed_kd15":
            hi = np.full(ka.shape, _HI_KD15[i], dtype=np.int32)
        elif i == 0:
            hi = np.full(ka.shape, _HI_FIXED[0], dtype=np.int32)
        elif kind == "eb_obf":
            rho20, _ = eb20_arrays(hist, i, eb20, cache)
            hi = _HI_OBF[SP22.snap_rho(rho20[alive]), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
        else:
            post = ebx_arrays(hist, i, ebx, cache)
            rho_x = post["rho"][alive]
            rho20, _ = eb20_arrays(hist, i, eb20, cache)
            r_eb = rho20[alive]
            if kind in dr_kinds:
                drp = dr_arrays(hist, i, ebx, drift_pars, cache)
                rho_x = drp["rho"][alive]
                dr_flag[alive_idx] = np.maximum(
                    dr_flag[alive_idx], drp["P_D"][alive] >= 0.5
                )
            if kind == "eb_x_pf":
                rho_x = np.maximum(rho_x, r_eb[:, None])
            if kind in cf_kinds and i >= MIN_LOOK:
                raw = scatter_flag_arrays(hist, i, SCATTER_Q, thr_scatter, cache)[alive]
                if STICKY:
                    sc_sticky[alive_idx] |= raw
                    ds = sc_sticky[alive_idx]
                else:
                    ds = raw
                rho_x = np.where(ds[:, None], np.maximum(rho_x, r_eb[:, None]), rho_x)
                guarded[alive_idx[ds]] = True
                drift_guarded[alive_idx[ds]] = True
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            if kind == "eb_x":
                pass
            else:
                hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                    ka, dtype=np.int32
                )
                bf = burst_arrays(hist, i, burst_table, cache)[alive]
                stream_flag = bf.any(axis=1)
                hi = np.where(stream_flag[:, None], hi_full, hi)
                guarded[alive_idx[stream_flag]] = True
                if kind in old_kinds or kind in ck_kinds or kind in cm_kinds:
                    raw = guard_flag_arrays(hist, i, kind, thr_old, thr_mean, cache)[
                        alive
                    ]
                    if STICKY:
                        sticky[alive_idx] |= raw
                        ds = sticky[alive_idx]
                    else:
                        ds = raw
                    r_floor = np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)
                    hi_floor = _HI_OBF[SP22.snap_rho(r_floor), i][
                        :, None
                    ] + np.zeros_like(ka, dtype=np.int32)
                    hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
        rej = ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = alive_idx[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            runs[sel] = n
            rc[sel] = rj.sum(axis=1)
            vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)

    fdp = np.where(rc > 0, vc / np.maximum(rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out: dict = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(drift_guarded.mean()),
        drift_post_stream_pct=100.0 * float(dr_flag.mean()),
        fwer=100.0 * float((vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
        power_any=float("nan"),
        miss_pct=float("nan"),
        wrong_reason=float("nan"),
        false_disc_rate=float("nan"),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((bc > 0).mean())
        out["miss_pct"] = 100.0 - float(out["power_any"])
        out["wrong_reason"] = 100.0 * float((stopped & (bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((vc > 0).mean())
    return out


def eb20_arrays(hist, i: int, eb20: dict, cache: dict) -> tuple[np.ndarray, np.ndarray]:
    key = ("eb20", i)
    if key not in cache:
        post = SG20.eb_posterior(hist, i, eb20)
        cache[key] = (post["rho"], post["P1"])
    return cache[key]


def ebx_arrays(hist, i: int, ebx: dict, cache: dict) -> dict:
    key = ("ebx", i)
    if key not in cache:
        cache[key] = SP22.eb_posterior_x(hist, i, ebx)
    return cache[key]


def burst_arrays(hist, i: int, table: dict, cache: dict) -> np.ndarray:
    key = ("burst", i)
    if key not in cache:
        cache[key] = SP22.burst_flags(hist, i, table)[0]
    return cache[key]


def guard_flag_arrays(
    hist, i: int, kind: str, thr_old: dict, thr_mean: dict, cache: dict
) -> np.ndarray:
    """가드 스크린 플래그 — 구 q=0.80(#23) · 중앙값(#24) · 평균(#26)."""
    if kind == "eb_x_ds":
        key = ("oldflag", i)
        if key not in cache:
            cache[key] = SP25.old_flag_arrays(hist, i, thr_old, cache)
        return cache[key]
    if kind == "eb_x_ds_ck":
        key = ("ckflag", i)
        if key not in cache:
            if i < MIN_LOOK:
                cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
            else:
                s = cond_stat_arrays(hist, i, cache)[0]
                t = float(thr_mean[i]["thr_med"])
                cache[key] = np.where(np.isfinite(s), s > t, False)
        return cache[key]
    return mean_flag_arrays(hist, i, Q_SLOPE, thr_mean, cache)


def calibrate_median_with_mean(
    cal: list, n_stable: int, qs=Q_GRID, table: dict | None = None
) -> dict:
    """열람별 중앙값 스크린 문턱을 평균 문턱 표에 함께 담는다(가드 비교용)."""
    table = table if table is not None else SP24.get_cond_table()
    out: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        s = SP24.cond_screen_stat(cal, i, table)[:n_stable]
        f = s[np.isfinite(s)]
        rec: dict = {
            "q50_med": float(np.median(f)),
            "thr_med": float(np.quantile(f, 1.0 - Q_SLOPE)),
        }
        for q in qs:
            rec[f"thr_med_{q}"] = float(np.quantile(f, 1.0 - q))
        out[i] = rec
    return out


# ── 신뢰도 · 시나리오 ────────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#25 와 같은 식."""
    fa = float(np.mean([grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS]))
    det = float(np.mean([grid[s]["methods"][m]["power_any"] for s in BAD_SCENARIOS]))
    miss = 100.0 - det
    acc = 0.5 * ((100.0 - fa) + det)
    ppv = 100.0 * det / (det + fa) if (det + fa) > 0 else 0.0
    wrong = float(
        np.mean([grid[s]["methods"][m]["wrong_reason"] for s in BAD_SCENARIOS])
    )
    all_runs = float(
        np.mean([grid[s]["methods"][m]["mean_runs"] for s in SCENARIO_ORDER])
    )
    return dict(
        false_alarm=fa,
        detection=det,
        miss=miss,
        accuracy=acc,
        ppv=ppv,
        wrong_reason=wrong,
        savings=100.0 * (1.0 - all_runs / N_MAX),
    )


def simulate_scenarios(reps: int) -> dict:
    """#18~#25 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
) -> tuple[dict, dict]:
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist,
                m,
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                thr_old,
                thr_mean,
                thr_scatter,
                drift_pars,
                cache,
            )
            for m in ALL_METHODS
        }
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=res,
        )
        print(f"  scenario {scn} done", flush=True)
    reliability = {m: pooled_reliability(grid, m) for m in ALL_METHODS}
    return grid, reliability


def screen_profile(hists: dict, thr_mean: dict, thr_scatter: dict) -> dict:
    """시나리오별 스크린 진단 — 중앙값·평균 스크린과 지표 산포 트리거."""
    out = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        cache: dict = {}
        acc_med = np.zeros(hist[0].shape[0], bool)
        acc_mean = np.zeros(hist[0].shape[0], bool)
        acc_sc = np.zeros(hist[0].shape[0], bool)
        acc_sc99 = np.zeros(hist[0].shape[0], bool)
        rec: dict = {}
        for i in range(MIN_LOOK, len(LOOKS)):
            s_med, s_mean = cond_stat_arrays(hist, i, cache)
            f_med = np.where(
                np.isfinite(s_med), s_med > float(thr_mean[i]["thr_med"]), False
            )
            f_mean = np.where(
                np.isfinite(s_mean), s_mean > float(thr_mean[i]["thr"]), False
            )
            sc = scatter_stat_arrays(hist, i, cache)
            f_sc = np.where(
                np.isfinite(sc), sc > float(thr_scatter[i]["thr_0.05"]), False
            )
            f_sc99 = np.where(
                np.isfinite(sc), sc > float(thr_scatter[i]["thr_0.01"]), False
            )
            acc_med |= f_med
            acc_mean |= f_mean
            acc_sc |= f_sc
            acc_sc99 |= f_sc99
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                med_flag_pct=100.0 * float(f_med.mean()),
                med_sticky_pct=100.0 * float(acc_med.mean()),
                mean_flag_pct=100.0 * float(f_mean.mean()),
                mean_sticky_pct=100.0 * float(acc_mean.mean()),
                scatter_flag_pct=100.0 * float(f_sc.mean()),
                scatter_sticky_pct=100.0 * float(acc_sc.mean()),
                scatter_sticky99_pct=100.0 * float(acc_sc99.mean()),
                med_q50=float(np.nanmedian(s_med)),
                mean_q50=float(np.nanmedian(s_mean)),
                scatter_q50=float(np.nanmedian(sc)),
            )
        # sticky 2..6 (열람 2..6 누적) — #24/#25 와 비교하는 자리
        rec["sticky_2_6"] = _sticky_2_6(hist, thr_mean, cache)
        out[scn] = rec
        print(f"  screen profile {scn} done", flush=True)
    return out


def _sticky_2_6(hist, thr_mean: dict, cache: dict) -> dict:
    """sticky(2..6) — #25 표와 같은 창(열람 2..6 누적 의심률)의 중앙값·평균 스크린."""
    acc_med = np.zeros(hist[0].shape[0], bool)
    acc_mean = np.zeros(hist[0].shape[0], bool)
    for i in range(MIN_LOOK, 7):
        s_med, s_mean = cond_stat_arrays(hist, i, cache)
        acc_med |= np.where(
            np.isfinite(s_med), s_med > float(thr_mean[i]["thr_med"]), False
        )
        acc_mean |= np.where(
            np.isfinite(s_mean), s_mean > float(thr_mean[i]["thr"]), False
        )
    return dict(
        med=100.0 * float(acc_med.mean()),
        mean=100.0 * float(acc_mean.mean()),
    )


def q_sweep_mean(hists: dict, thr_mean: dict, qs=Q_GRID) -> list[dict]:
    """운영점 q 별 평균·중앙값 스크린 sticky(2..6) — G2/G1 승수."""
    out = []
    for q in qs:
        rec: dict = dict(q=float(q), scenarios={})
        for scn in ("G0", "G1", "G2", "G3", "B1", "B4"):
            hist = hists[scn]
            cache: dict = {}
            acc_med = np.zeros(hist[0].shape[0], bool)
            acc_mean = np.zeros(hist[0].shape[0], bool)
            for i in range(MIN_LOOK, 7):
                s_med, s_mean = cond_stat_arrays(hist, i, cache)
                acc_med |= np.where(
                    np.isfinite(s_med),
                    s_med > float(thr_mean[i][f"thr_med_{q}"]),
                    False,
                )
                acc_mean |= np.where(
                    np.isfinite(s_mean),
                    s_mean > float(thr_mean[i][f"thr_{q}"]),
                    False,
                )
            rec["scenarios"][scn] = dict(
                med=100.0 * float(acc_med.mean()),
                mean=100.0 * float(acc_mean.mean()),
            )
        g1 = rec["scenarios"]["G1"]
        g2 = rec["scenarios"]["G2"]
        rec["lift_med"] = g2["med"] / max(g1["med"], 1e-9)
        rec["lift_mean"] = g2["mean"] / max(g1["mean"], 1e-9)
        out.append(rec)
        print(f"  q sweep {q} done", flush=True)
    return out


def baseline_sweep(
    thr_mean: dict, reps: int = BASELINE_REPS, seed: int = BASELINE_SEED
) -> list[dict]:
    """기저율 무관성 — i.i.d. θ 별 중앙값·평균 스크린 sticky 의심률 (열람 2..7)."""
    out = []
    for k, th in enumerate(BASELINES):
        hist, _ = OG.simulate_iid(
            [(tuple(range(M_FULL)), th)], reps, np.random.default_rng(seed + k)
        )
        cache: dict = {}
        acc_med = np.zeros(reps, bool)
        acc_mean = np.zeros(reps, bool)
        rec: dict = dict(theta_pct=100.0 * th, med_st=[], mean_st=[])
        for i in range(MIN_LOOK, len(LOOKS)):
            s_med, s_mean = cond_stat_arrays(hist, i, cache)
            acc_med |= np.where(
                np.isfinite(s_med), s_med > float(thr_mean[i]["thr_med"]), False
            )
            acc_mean |= np.where(
                np.isfinite(s_mean), s_mean > float(thr_mean[i]["thr"]), False
            )
            rec["med_st"].append(100.0 * float(acc_med.mean()))
            rec["mean_st"].append(100.0 * float(acc_mean.mean()))
        out.append(rec)
        print(f"  baseline theta={100.0 * th:.1f}% done", flush=True)
    return out


def drift_prior_diag(hists: dict, ebx: dict, drift_pars: dict) -> dict:
    """드리프트 사후 P_D 분포 — 시나리오별 (열람 5·6·7)."""
    out: dict = {}
    for scn in ("G0", "G1", "G2", "G3", "B1", "B2", "B3", "B4", "B5"):
        hist = hists[scn]
        rec: dict = {}
        for i in (5, 6, 7):
            drp = drift_posterior(hist, i, ebx, drift_pars)
            p_d = drp["P_D"]
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                p_d_mean=float(p_d.mean()),
                p_d_med=float(np.median(p_d)),
                p_d_ge50_pct=100.0 * float((p_d >= 0.5).mean()),
                p_d_ge90_pct=100.0 * float((p_d >= 0.9).mean()),
                rho_s_med=float(np.median(drp["rho_s"])),
                rho_dr_med=float(np.median(drp["rho"])),
            )
        out[scn] = rec
        print(f"  drift prior diag {scn} done", flush=True)
    return out


def scatter_q_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
    qs=SCATTER_QS,
) -> list[dict]:
    """지표 산포 트리거 운영점 q 별 EB_X_CF — 정상 차단률 · 불량 검출력 %."""
    out = []
    for q in qs:
        alt = {
            i: {"thr_0.05": float(thr_scatter[i][f"thr_{q}"])}
            for i in range(MIN_LOOK, len(LOOKS))
        }
        rec: dict = dict(q=float(q), scenarios={})
        for scn in ("G0", "G1", "G2", "G3", "B1", "B2", "B4"):
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            r = evaluate_method(
                hist,
                "EB_X_CF",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                thr_old,
                thr_mean,
                alt,
                drift_pars,
                {},
            )
            v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
            rec["scenarios"][scn] = float(v)
        out.append(rec)
        print(f"  scatter q={q} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER %."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist, _ = OG.simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: evaluate_method(
                hist,
                m,
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                thr_old,
                thr_mean,
                thr_scatter,
                drift_pars,
                cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                sigma=sigma,
                phi=DRIFT_PHI,
                methods={
                    m: dict(
                        fwer=rec[m]["p_block"],
                        mean_runs=rec[m]["mean_runs"],
                        guard_pct=rec[m]["guard_stream_pct"],
                        drift_guard_pct=rec[m]["drift_guard_stream_pct"],
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
) -> list[dict]:
    """기준 1.5 % 빌드에 버스트 λ — FWER %."""
    out = []
    seed = SEED_BASE + 2000
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for lam in BURST_RATES:
        seed += 1
        groups = [(tuple(range(M_FULL)), BURST_BASE)]
        hist, _ = OG.simulate_burst(
            groups, lam, BURST_LEN, BURST_P, reps, np.random.default_rng(seed)
        )
        f = 1.0 - math.exp(-lam * BURST_LEN / 100.0)
        p_avg = BURST_BASE * (1.0 - f) + BURST_P * f
        cache: dict = {}
        rec = {
            m: evaluate_method(
                hist,
                m,
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                thr_old,
                thr_mean,
                thr_scatter,
                drift_pars,
                cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                rate=lam,
                burst_len=BURST_LEN,
                p_burst=BURST_P,
                base=BURST_BASE,
                burst_frac_pct=100.0 * f,
                p_avg_pct=100.0 * p_avg,
                methods={
                    m: dict(
                        fwer=rec[m]["p_block"],
                        mean_runs=rec[m]["mean_runs"],
                        guard_pct=rec[m]["guard_stream_pct"],
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 %."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = OG.SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, _ = OG.simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: evaluate_method(
                hist,
                m,
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                thr_old,
                thr_mean,
                thr_scatter,
                drift_pars,
                cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"], mean_runs=rec[m]["mean_runs"]
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    burst_table = SP22.get_burst_table()
    cond_table = SP24.get_cond_table()
    print("  burst + conditional slope null tables ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    drift_pars = fit_drift_prior(cal, n_stable, N_CAL_DRIFT, ebx)
    thr_old = SP25.get_old_thresholds(cal)
    thr_mean = calibrate_mean(cal, n_stable, Q_GRID, cond_table)
    thr_med = calibrate_median_with_mean(cal, n_stable, Q_GRID, cond_table)
    for i in range(MIN_LOOK, len(LOOKS)):
        thr_mean[i].update(thr_med[i])
    thr_scatter = calibrate_scatter(cal, n_stable, SCATTER_QS, cond_table)
    print("  EB priors + drift slab + old/mean/scatter thresholds fitted", flush=True)

    grid, reliability = run_scenarios(
        hists,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
    )
    drift = run_drift_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
    )
    burst = run_burst_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
    )
    ramp = run_ramp_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
    )
    prof = screen_profile(hists, thr_mean, thr_scatter)
    qsw = q_sweep_mean(hists, thr_mean)
    base = baseline_sweep(thr_mean)
    diag = drift_prior_diag(hists, ebx, drift_pars)
    scq = scatter_q_sweep(
        hists,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
    )

    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
        run_s=RUN_S,
        theta_ok=THETA_OK,
        alpha_side=ALPHA_SIDE,
        level=LEVEL,
        looks=list(LOOKS),
        intervals=list(INTERVALS),
        n_max=N_MAX,
        m_full=M_FULL,
        reps=reps,
        seed_base=SEED_BASE,
        rho_fine=[float(x) for x in RHO_FINE],
        rho_cap=RHO_CAP,
        cross_trim=CROSS_TRIM,
        burst_alpha=BURST_ALPHA,
        burst_rounds=BURST_ROUNDS,
        burst_seed=BURST_SEED,
        screen_min_look=MIN_LOOK,
        min_info=MIN_INFO,
        screen_q2=Q_SLOPE,
        q_grid=list(Q_GRID),
        scatter_q=SCATTER_Q,
        scatter_qs=list(SCATTER_QS),
        prior_drift=PRIOR_DRIFT,
        cal_reps=int(CAL_REPS),
        cal_mix=[float(x) for x in CAL_MIX],
        n_cal_drift=int(N_CAL_DRIFT),
        drift_margin=DRIFT_MARGIN,
        sticky=STICKY,
        baselines=list(BASELINES),
        baseline_reps=BASELINE_REPS,
        baseline_seed=BASELINE_SEED,
        hi_fixed=list(_HI_FIXED),
        hi_kd15=list(_HI_KD15),
        thr_old={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in thr_old.items()
        },
        thr_mean={str(k): dict(v) for k, v in thr_mean.items()},
        thr_scatter={str(k): dict(v) for k, v in thr_scatter.items()},
        drift_prior={str(k): dict(v) for k, v in drift_pars.items()},
        ebx_prior={str(k): dict(v) for k, v in ebx.items()},
        eb20_prior={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in eb20.items()
        },
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(METHODS),
        extra_methods=list(EXTRA_METHODS),
        all_methods=list(ALL_METHODS),
        method_labels=METHOD_LABELS,
        method_kind=METHOD_KIND,
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        grid=grid,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        screen_profile=prof,
        q_sweep=qsw,
        baseline_sweep=base,
        drift_diag=diag,
        scatter_q_sweep=scq,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 9개 시나리오 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:12]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확 {r['accuracy']:4.1f}% · PPV {r['ppv']:4.1f}% · "
            f"절감 {r['savings']:4.1f}%"
        )
    print("\n== 스크린 sticky(2..6): 중앙값 → 평균 ==")
    for s in SCENARIO_ORDER:
        st = rep["screen_profile"][s]["sticky_2_6"]
        print(f"  {s}: median {st['med']:5.1f} mean {st['mean']:5.1f}")
    print("\n== 드리프트 인식 사전분포 — 스트림 P_D ==")
    for s in ("G1", "G2", "G3", "B1", "B4"):
        d = rep["drift_diag"][s]["7"]
        print(
            f"  {s} look 7: P_D mean {d['p_d_mean']:.3f} med {d['p_d_med']:.3f} "
            f"≥0.5 {d['p_d_ge50_pct']:5.1f}% · rho_s {d['rho_s_med']:.4f} "
            f"→ dr {d['rho_dr_med']:.4f}"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    args = ap.parse_args()
    rep = run(args.reps)
    _summary(rep)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(rep, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
