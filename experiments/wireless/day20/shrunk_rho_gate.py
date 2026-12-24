"""무선 FW QA #20 — 수축 ρ̂(계층적 Empirical Bayes)와 조건부 2단 확인.

무선 FW QA #19 는 과대산포를 베타-이항 경계에 넣어 #18 의 기준 여덟 개를 다시
채점했고, 가장 좋은 규칙 BB_PLUGIN_2S 가 8칸 중 4칸(i.i.d. 2 + 비정상 2)을
통과했다. 빨간 칸은 셋이었다.

  · miss 급성(B1) 36.0 %  — 플러그인 ρ̂ 의 작은 표본 잡음이 격자 위로 올림
    스냅되며 경계를 넓혀, i.i.d. 5 % 회귀의 검출력이 64 % 로 떨어졌다.
  · miss 점진(B4) 98.4 %  — 무조건 2단 확인(LOO)이 램프의 가장 뜨거운 구간을
    빼 버리면 나머지가 유의하지 않아 알람이 철회됐다.
  · α drift(G2) 3.1 %    — 경계보다 조금 높다.

이 모듈은 두 층을 얹어 그 셋을 다시 노린다.

  ① 계층적 EB 수축 ρ̂ (Layer A)
     스트림의 과대산포를 두 증거원의 계층으로 본다.
       (a) 시간 방향  φ̂_time  — 12지표 × i구간 Pearson 분산비 (df = 12i)
       (b) 지표 방향  φ̂_cross — 같은 열람의 지표 12개가 중앙값 주변에서
                                  흩어진 정도(양끝 1개씩 뺀 절사평균 z²)
     두 로그 분산비를 각자 안정 스트림의 귀무분포로 표준화한 뒤 최댓값
     u = max(y_time − m_time, y_cross − m_cross) 하나로 합친다.
     u 의 사전분포는 운영 이력 캘리브레이션 앙상블(8,000 스트림: 안정 70 %,
     드리프트 15 %, 버스트 15 %)에서 EM 으로 적합한 두 집단(영가설 점질량 +
     과대산포 슬랩) 혼합이다. 보고된 ρ̃ 는 사후평균 E[φ − 1 | u] / (n − 1):
       · u 가 귀무 잡음 안이면 사후 질량이 점질량에 쏠려 ρ̃ → 0
         → 경계가 #17/#18 의 고정 이항 경계로 돌아가 급성 검출력이 회복된다.
       · 과대산포가 잡음보다 크면 슬랩 사후평균이 그대로 살아남는다.
     경계표는 ρ 격자를 45칸(0 + 기하 44칸, 1e-5~0.016)으로 촘촘히 만들어
     올림 스냅 손실을 1/100 수준으로 줄였다.

  ② 조건부 2단 확인 (Layer B)
     1차 경계를 넘은 지표마다 그 열람의 구간 초과분을 본다.
       · 가장 뜨거운 구간(z² 최대)이 전체 양의 초과분의 절반 이상을 만들고
         (H ≥ 0.5),
       · 그 구간을 뺀 나머지 구간의 실패율이 아직 기준 θ 이하(≤ 1.0·θ)이면
     "버스트 의심 구간"으로 보고, 그 구간만 빼고 잔여 데이터로 한 번 더
     확인한다(LOO, 한쪽 α₂ = 0.01, 후보 수로 Bonferroni).
     나머지가 이미 θ 위(점진 회귀·지속 드리프트)면 2단 확인 없이 1차
     알람을 그대로 인정한다. 이 조건이 #19 에서 램프를 죽인 LOO 를 되살린다.

모든 수치는 고정 시드 결정론적 합성 스트림에서 나온 모의 결과다(실장비 측정 아님).

    python3 experiments/wireless/day20/shrunk_rho_gate.py \\
        --json reports/wireless-day20/run.json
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

# ── #19 에서 그대로 이어받는 설정 ────────────────────────────────────────────
RUN_S = OG.RUN_S
THETA_OK = OG.THETA_OK
ALPHA_SIDE = OG.ALPHA_SIDE
LOOKS = OG.LOOKS
N_MAX = OG.N_MAX
M_FULL = OG.M_FULL
INTERVALS = OG.INTERVALS
REPS_DEFAULT = 30000
SEED_BASE = OG.SEED_BASE
RHO_CAP = OG.RHO_CAP
ALPHA2 = OG.ALPHA2
SCENARIOS = OG.SCENARIOS
SCENARIO_ORDER = OG.SCENARIO_ORDER
GOOD_SCENARIOS = OG.GOOD_SCENARIOS
BAD_SCENARIOS = OG.BAD_SCENARIOS
DRIFT_SIGMAS = OG.DRIFT_SIGMAS
DRIFT_PHI = OG.DRIFT_PHI
BURST_RATES = OG.BURST_RATES
BURST_LEN = OG.BURST_LEN
BURST_P = OG.BURST_P
BURST_BASE = OG.BURST_BASE
RAMP_ENDS = OG.RAMP_ENDS
FIXED_HI = tuple(OG.FIXED_HI)

# ── #20 이 새로 정하는 설정 ──────────────────────────────────────────────────
# 촘촘한 ρ 격자(올림 스냅 = 보수적) — 최대 0.016
RHO_FINE = np.concatenate(([0.0], np.geomspace(1e-5, RHO_CAP, 44)))
HI_FINE = np.array([OG.bb_boundary_table(float(r)) for r in RHO_FINE], dtype=np.int32)

# EB 사전분포 캘리브레이션 앙상블(운영 이력 가정): 안정 70 % · 드리프트 15 % · 버스트 15 %
CAL_REPS = 8000
CAL_SEED = 20261239
CAL_MIX = (0.70, 0.15, 0.15)
CAL_DRIFT_SIGMA = 0.6
CAL_BURST_RATE = 0.30

# 교차(지표 방향) 통계량 절사: 양끝 k개씩 제거
CROSS_TRIM_DEFAULT = 1  # EB: 양끝 1개 (11개 지표 평균)
CROSS_TRIM_ROBUST = 3  # EB_ROB: 양끝 3개 (동시 다중 회귀에 강건)
CROSS_FLOOR = 1e-3

# 조건부 2단 확인의 버스트 의심 판정
COND_H_THRESH = 0.5  # 가장 뜨거운 구간의 z² 몫 ≥ 1/2
COND_REST_THRESH = 1.0  # 나머지 구간 평균 실패율 ≤ 1.0·θ  (버스트 의심)

METHODS = (
    "FIXED",
    "BB_PLUGIN",
    "BB_PLUGIN_2S",
    "BB_PLUGIN_COND",
    "EB",
    "EB_2S",
    "EB_COND",
    "EB_ROB_COND",
)
METHOD_LABELS = {
    "FIXED": "고정 이항 경계 (BONF×OBF, #18 기준선)",
    "BB_PLUGIN": "#19 베타-이항 경계 (플러그인 ρ̂, 격자 올림)",
    "BB_PLUGIN_2S": "#19 BB 플러그인 + 무조건 LOO 2단",
    "BB_PLUGIN_COND": "#19 BB 플러그인 + 조건부 2단",
    "EB": "계층 EB 수축 ρ̂ (Layer A 만)",
    "EB_2S": "EB 수축 + 무조건 LOO 2단",
    "EB_COND": "EB 수축 + 조건부 2단 (후보)",
    "EB_ROB_COND": "EB 수축(절사 3 교차) + 조건부 2단 (B5 강건 변형)",
}
METHOD_EST = {
    "FIXED": "none",
    "BB_PLUGIN": "plugin",
    "BB_PLUGIN_2S": "plugin",
    "BB_PLUGIN_COND": "plugin",
    "EB": "eb",
    "EB_2S": "eb",
    "EB_COND": "eb",
    "EB_ROB_COND": "eb_rob",
}
METHOD_CONFIRM = {
    "FIXED": "none",
    "BB_PLUGIN": "none",
    "BB_PLUGIN_2S": "loo",
    "BB_PLUGIN_COND": "cond",
    "EB": "none",
    "EB_2S": "loo",
    "EB_COND": "cond",
    "EB_ROB_COND": "cond",
}
METHOD_ERROR = {m: "FWER" for m in METHODS}


def snap_rho(rho: np.ndarray) -> np.ndarray:
    """ρ̃ 를 촘촘한 격자 위로 올림 스냅(보수적) → 인덱스."""
    r = np.clip(np.asarray(rho, dtype=float), 0.0, RHO_CAP)
    return np.clip(np.searchsorted(RHO_FINE, r, side="left"), 0, len(RHO_FINE) - 1)


# ── 두 증거원: 시간 방향(X²) · 지표 방향(교차) ──────────────────────────────
def cross_dispersion_trimmed(
    hist, i: int, trim: int = CROSS_TRIM_DEFAULT
) -> np.ndarray:
    """같은 열람 i 에서 12지표가 중앙값 주변에 흩어진 정도(절사 평균 z²).

        z²_m = (K_m − n·p_med)² / (n·p_med(1 − p_med)),  p_med = median(K)/n

    상·하위 trim 개씩 빼고 나머지의 평균을 돌려준다(양끝 1개: 10지표 평균).
    귀무면 ≈ 1, 과대산포(드리프트·버스트)면 커진다. 단일 지표 회귀(B1/B4)는
    절사로 빠져 영향이 작다.
    """
    K = hist[i].astype(float)
    n = LOOKS[i]
    kmed = np.median(K, axis=1)
    p = kmed / n
    ok = (p > 0.0) & (p < 1.0)
    pp = np.where(ok, p, 0.01)
    z2 = (K - n * pp[:, None]) ** 2 / (n * pp[:, None] * (1.0 - pp[:, None]))
    srt = np.sort(z2, axis=1)
    k = int(trim)
    return np.maximum(srt[:, k : srt.shape[1] - k].mean(axis=1), CROSS_FLOOR)


def raw_log_stats(hist, i: int, trim: int = CROSS_TRIM_DEFAULT):
    """(log φ_time, log φ_cross) — 두 증거원의 로그 분산비."""
    yt = np.log(np.maximum(OG.dispersion_phi(hist, i), CROSS_FLOOR))
    yc = np.log(cross_dispersion_trimmed(hist, i, trim))
    return yt, yc


# ── EB 사전분포 캘리브레이션 · EM 적합 ──────────────────────────────────────
def build_calibration(
    n: int = CAL_REPS, seed: int = CAL_SEED, mix: tuple[float, float, float] = CAL_MIX
):
    """운영 이력 가정 앙상블 — 안정(θ) / 드리프트 σ=0.6 / 버스트 λ=0.30."""
    rng = np.random.default_rng(seed)
    groups = [(tuple(range(M_FULL)), THETA_OK / 100.0)]
    n_stable = int(n * mix[0])
    n_drift = int(n * mix[1])
    n_burst = n - n_stable - n_drift
    h1, _ = OG.simulate_iid(groups, n_stable, rng)
    h2, _ = OG.simulate_drift(groups, CAL_DRIFT_SIGMA, DRIFT_PHI, n_drift, rng)
    h3, _ = OG.simulate_burst(groups, CAL_BURST_RATE, BURST_LEN, BURST_P, n_burst, rng)
    return [np.concatenate([h1[i], h2[i], h3[i]]) for i in range(len(LOOKS))], n_stable


def fit_eb_prior(
    cal: list, n_stable: int, trim: int = CROSS_TRIM_DEFAULT, max_iter: int = 400
) -> dict:
    """열람 i 마다 두 집단 EB 사전분포를 EM 으로 적합.

    영가설(점질량)  u ~ N(mu0, vu0)  — 캘리브레이션 안정 스트림의 경험적 분포
    과대산포(슬랩)  u ~ N(mu1, tau2 + vu0)  — EM 으로 (π1, mu1, tau2)

    돌려주는 dict[i] = {mt, st, mc, sc, mu0, vu0, pi1, mu1, tau2, trim}.
    """
    pars: dict = {}
    for i in range(1, len(LOOKS)):
        yt, yc = raw_log_stats(cal, i, trim)
        mt, st = float(yt[:n_stable].mean()), float(yt[:n_stable].std())
        mc, sc = float(yc[:n_stable].mean()), float(yc[:n_stable].std())
        u = np.maximum(yt - mt, yc - mc)
        u0 = u[:n_stable]
        mu0, vu0 = float(u0.mean()), float(u0.var())
        pi1 = 0.3
        mu1 = float(np.percentile(u, 80))
        tau2 = 0.5
        for _ in range(max_iter):
            lf0 = -0.5 * (u - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
            lf1 = -0.5 * (u - mu1) ** 2 / (tau2 + vu0) - 0.5 * math.log(tau2 + vu0)
            a = math.log(max(1.0 - pi1, 1e-9)) + lf0
            b = math.log(max(pi1, 1e-9)) + lf1
            r = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
            pi1 = float(r.mean())
            mu1 = float((r * u).sum() / max(float(r.sum()), 1e-9))
            tau2 = float(
                max(
                    1e-4, (r * ((u - mu1) ** 2 - vu0)).sum() / max(float(r.sum()), 1e-9)
                )
            )
        pars[i] = dict(
            mt=mt,
            st=st,
            mc=mc,
            sc=sc,
            mu0=mu0,
            vu0=vu0,
            pi1=pi1,
            mu1=mu1,
            tau2=tau2,
            trim=int(trim),
        )
    return pars


def eb_posterior(hist, i: int, pars: dict, u: np.ndarray | None = None) -> dict:
    """열람 i 의 사후량 — P1(과대산포 집단 사후확률) · E[φ−1 | u] · ρ̃."""
    p = pars[i]
    if u is None:
        yt, yc = raw_log_stats(hist, i, p["trim"])
        u = np.maximum(yt - p["mt"], yc - p["mc"])
    mu0, vu0, pi1, mu1, tau2 = p["mu0"], p["vu0"], p["pi1"], p["mu1"], p["tau2"]
    lf0 = -0.5 * (u - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
    lf1 = -0.5 * (u - mu1) ** 2 / (tau2 + vu0) - 0.5 * math.log(tau2 + vu0)
    a = math.log(max(1.0 - pi1, 1e-9)) + lf0
    b = math.log(max(pi1, 1e-9)) + lf1
    P1 = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
    w = tau2 / (tau2 + vu0)
    m = mu1 + w * (u - mu1)
    s2 = tau2 * vu0 / (tau2 + vu0)
    ephi = np.exp(m + 0.5 * s2)  # E[φ | u, 슬랩]
    excess = P1 * np.maximum(ephi - 1.0, 0.0)  # E[φ − 1 | u]
    rho = np.clip(excess / (LOOKS[i] - 1.0), 0.0, RHO_CAP)
    return dict(u=u, P1=P1, excess=excess, rho=rho)


def eb_rho(hist, i: int, pars: dict) -> np.ndarray:
    """계층적 EB 수축 ρ̃ (사후평균)."""
    return eb_posterior(hist, i, pars)["rho"]


def shrinkage_curve(pars_look: dict, u_grid: np.ndarray) -> dict:
    """수축 곡선 — u(표준화 초과산포) → P1 · E[φ−1] · ρ̃ · 경계 hi(한 열람)."""
    p = pars_look
    mu0, vu0, pi1, mu1, tau2 = p["mu0"], p["vu0"], p["pi1"], p["mu1"], p["tau2"]
    u = np.asarray(u_grid, dtype=float)
    lf0 = -0.5 * (u - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
    lf1 = -0.5 * (u - mu1) ** 2 / (tau2 + vu0) - 0.5 * math.log(tau2 + vu0)
    a = math.log(max(1.0 - pi1, 1e-9)) + lf0
    b = math.log(max(pi1, 1e-9)) + lf1
    P1 = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
    w = tau2 / (tau2 + vu0)
    m = mu1 + w * (u - mu1)
    s2 = tau2 * vu0 / (tau2 + vu0)
    excess = P1 * np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0)
    return dict(
        u=[float(x) for x in u],
        P1=[float(x) for x in P1],
        excess=[float(x) for x in excess],
    )


# ── 조건부 2단 확인 ──────────────────────────────────────────────────────────
def confirm_two_stage(
    hist,
    i: int,
    n: int,
    K: np.ndarray,
    cand: np.ndarray,
    rows: np.ndarray,
    mode: str,
    h_thresh: float = COND_H_THRESH,
    rest_thresh: float = COND_REST_THRESH,
) -> tuple[np.ndarray, np.ndarray]:
    """1차 기각 cand (c × M) 를 2단 확인 — mode='loo' 는 무조건, 'cond' 는 버스트 의심만.

    버스트 의심(suspect) = (a) 가장 뜨거운 구간(z² 최대)이 열람 i 의 전체 양의
    초과분을 절반 이상 만들고(H ≥ h_thresh), (b) 그 구간을 뺀 나머지 구간의
    평균 실패율이 θ 이하(rest_thresh=1.0)인 후보. 의심 후보만 hottest 구간을
    빼고 한쪽 이항 꼬리 P(Bin(n−d*, θ) ≥ K−k*) ≤ α₂ / c 로 다시 확인한다.
    """
    incs_all = OG.interval_counts(hist, i)
    d = np.array(INTERVALS[: i + 1], dtype=float)
    ks = np.stack([incs_all[j][rows] for j in range(i + 1)], axis=-1).astype(
        float
    )  # (c, M, i+1)
    exc = ks - d[None, None, :] * (THETA_OK / 100.0)
    z2 = exc**2 / np.maximum(
        d[None, None, :] * (THETA_OK / 100.0) * (1 - THETA_OK / 100.0), 1e-12
    )
    jstar = z2.argmax(axis=-1)  # (c, M)
    kk = ks.sum(axis=-1)
    kstar = np.take_along_axis(ks, jstar[..., None], axis=-1)[..., 0]
    dstar = d[jstar]
    if mode == "loo":
        suspect = np.ones_like(cand, dtype=bool)
    elif mode == "cond":
        heat = z2.max(axis=-1) / np.maximum(z2.sum(axis=-1), 1e-12)
        rest_rate = (kk - kstar) / np.maximum(n - dstar, 1.0)
        suspect = (heat >= h_thresh) & (rest_rate <= rest_thresh * (THETA_OK / 100.0))
    elif mode == "none":
        return cand.copy(), np.zeros_like(cand, dtype=bool)
    else:
        raise ValueError(mode)
    n_loo = (n - dstar).astype(int)
    K_loo = (kk - kstar).astype(int)
    p2 = np.ones_like(kk)
    for nl in np.unique(n_loo):
        m = n_loo == nl
        tail = OG.binom_tail_table(int(nl))
        p2[m] = tail[np.clip(K_loo[m], 0, int(nl))]
    cnt = cand.sum(axis=1, keepdims=True)
    loo_ok = cand & (p2 <= (ALPHA2 / np.maximum(cnt, 1)))
    return np.where(suspect, loo_ok, cand), suspect


# ── 한 규칙 적용 — 차단이면 정지, 아니면 765런 ──────────────────────────────
def _thresholds(
    method: str,
    i: int,
    n: int,
    hist,
    alive: np.ndarray,
    eb_pars: dict,
    eb_rob_pars: dict,
    cache: dict,
) -> np.ndarray:
    mode = METHOD_EST[method]
    if mode == "none" or i == 0:
        return np.full(int(alive.sum()), FIXED_HI[i], dtype=np.int32)
    if mode == "plugin":
        key = ("plugin", i)
        if key not in cache:
            rho_p = OG._rho_hat(OG.phi_combined(hist, i), LOOKS[i])
            cache[key] = OG.rho_to_grid_index(rho_p)
        gi = cache[key][alive]
        return OG.HI_GRID[gi, i].astype(np.int32)
    pars = eb_rob_pars if mode == "eb_rob" else eb_pars
    key = (mode, i)
    if key not in cache:
        cache[key] = eb_rho(hist, i, pars)
    return HI_FINE[snap_rho(cache[key][alive]), i].astype(np.int32)


def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb_pars: dict,
    eb_rob_pars: dict,
    cache: dict | None = None,
) -> dict:
    """한 규칙을 스트림 묶음에 적용 — 결과 요약 dict."""
    reps = hist[0].shape[0]
    if cache is None:
        cache = {}
    confirm = METHOD_CONFIRM[method]
    stopped = np.zeros(reps, dtype=bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, dtype=np.int32)
    Vc = np.zeros(reps, dtype=np.int32)
    Bc = np.zeros(reps, dtype=np.int32)
    n_suspect = 0
    n_alarms = 0
    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        Ka = hist[i][alive]
        hi = _thresholds(method, i, n, hist, alive, eb_pars, eb_rob_pars, cache)
        rej = Ka >= hi[:, None]
        anyr = rej.any(axis=1)
        if not anyr.any():
            continue
        sel = np.flatnonzero(alive)[anyr]
        cand = rej[anyr]
        n_alarms += int(anyr.sum())
        if confirm == "none":
            conf = cand
        else:
            conf, susp = confirm_two_stage(hist, i, n, Ka[anyr], cand, sel, confirm)
            n_suspect += int((susp & cand).any(axis=1).sum())
        stop_local = conf.any(axis=1)
        rj = conf[stop_local]
        s2 = sel[stop_local]
        if len(s2):
            stopped[s2] = True
            runs[s2] = n
            Rc[s2] = rj.sum(axis=1)
            Vc[s2] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[s2] = (rj & bad_mask[None, :]).sum(axis=1)
    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_block=100.0 * float(stopped.mean()),
        fwer=100.0 * float((Vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_rejected=float(Rc[stopped].mean()) if stopped.any() else 0.0,
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
        n_alarms=n_alarms,
        n_suspect=n_suspect,
    )
    if n_bad:
        out["power_any"] = 100.0 * float((Bc > 0).mean())
        out["miss_pct"] = 100.0 - out["power_any"]
        out["wrong_reason"] = 100.0 * float((stopped & (Bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((Vc > 0).mean())
    else:
        out["power_any"] = None
        out["miss_pct"] = None
        out["wrong_reason"] = None
        out["false_disc_rate"] = None
    return out


def _masks(scn: str) -> tuple[np.ndarray, np.ndarray]:
    return OG._masks(scn)


def rho_profile(hist, i: int, eb_pars: dict) -> dict:
    """열람 i 의 ρ̂ 분포 요약(차트·본문용) — 플러그인 vs EB."""
    n = LOOKS[i]
    gi = OG.rho_to_grid_index(OG._rho_hat(OG.phi_combined(hist, i), n))
    rho_plug = np.asarray(OG.RHO_GRID, dtype=float)[gi]
    post = eb_posterior(hist, i, eb_pars)
    rho_eb = post["rho"]
    hi_plug = OG.HI_GRID[gi, i]
    hi_eb = HI_FINE[snap_rho(rho_eb), i]
    return dict(
        n=int(n),
        rho_plug_med=float(np.median(rho_plug)),
        rho_plug_p90=float(np.percentile(rho_plug, 90)),
        rho_eb_med=float(np.median(rho_eb)),
        rho_eb_p90=float(np.percentile(rho_eb, 90)),
        eb_zero_pct=100.0 * float(np.mean(rho_eb <= 0.0)),
        hi_plug_med=float(np.median(hi_plug)),
        hi_plug_p90=float(np.percentile(hi_plug, 90)),
        hi_eb_med=float(np.median(hi_eb)),
        hi_eb_p90=float(np.percentile(hi_eb, 90)),
        hi_fixed=int(FIXED_HI[i]),
        P1_med=float(np.median(post["P1"])),
    )


# ── 시나리오 · 스윕 ──────────────────────────────────────────────────────────
def run_scenarios(reps: int, eb_pars: dict, eb_rob_pars: dict):
    grid, prof, eb_sum = {}, {}, {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hist, _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
        null_mask, bad_mask = _masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb_pars, eb_rob_pars, cache
            )
            for m in METHODS
        }
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=res,
        )
        prof[scn] = {str(i): rho_profile(hist, i, eb_pars) for i in (4, 6, 7)}
        eb_sum[scn] = {
            str(i): eb_posterior(hist, i, eb_pars)["P1"].mean() for i in (4, 6, 7)
        }
        print(f"  scenario {scn} done (seed {seed})", flush=True)
    return grid, prof, eb_sum


def run_drift_sweep(reps: int, eb_pars: dict, eb_rob_pars: dict) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER · 수축 ρ̂."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA_OK / 100.0)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist, _ = OG.simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        methods = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb_pars, eb_rob_pars, cache
            )
            for m in METHODS
        }
        out.append(
            dict(
                sigma=sigma,
                phi=DRIFT_PHI,
                methods=methods,
                profile={str(i): rho_profile(hist, i, eb_pars) for i in (4, 7)},
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(reps: int, eb_pars: dict, eb_rob_pars: dict) -> list[dict]:
    """기준 1.5 % 빌드에 버스트 λ — FWER · 같은 평균 i.i.d. 참조."""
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
        methods = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb_pars, eb_rob_pars, cache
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
                profile={str(i): rho_profile(hist, i, eb_pars) for i in (7,)},
                methods=methods,
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(reps: int, eb_pars: dict, eb_rob_pars: dict) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 · 미탐."""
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
        methods = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb_pars, eb_rob_pars, cache
            )
            for m in METHODS
        }
        out.append(dict(p_end_pct=100.0 * p_end, p_start_pct=0.5, methods=methods))
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중)의 회귀 판정 신뢰도."""
    fa = float(np.mean([grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS]))
    det = float(np.mean([grid[s]["methods"][m]["p_block"] for s in BAD_SCENARIOS]))
    miss = 100.0 - det
    acc = 0.5 * ((100.0 - fa) + det)
    ppv = 100.0 * det / (det + fa) if (det + fa) > 0 else 0.0
    f1 = 2.0 * det / (2.0 * det + fa + miss) if (2.0 * det + fa + miss) > 0 else 0.0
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
        f1=f1,
        wrong_reason=wrong,
        savings=100.0 * (1.0 - all_runs / N_MAX),
    )


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  cal_seed={CAL_SEED}", flush=True)
    cal, n_stable = build_calibration()
    eb_pars = fit_eb_prior(cal, n_stable, CROSS_TRIM_DEFAULT)
    eb_rob_pars = fit_eb_prior(cal, n_stable, CROSS_TRIM_ROBUST)
    print("  calibration fitted", flush=True)
    grid, prof, eb_p1 = run_scenarios(reps, eb_pars, eb_rob_pars)
    drift = run_drift_sweep(reps, eb_pars, eb_rob_pars)
    burst = run_burst_sweep(reps, eb_pars, eb_rob_pars)
    ramp = run_ramp_sweep(reps, eb_pars, eb_rob_pars)
    reliability = {m: pooled_reliability(grid, m) for m in METHODS}
    u_grid = np.round(np.arange(-1.0, 4.01, 0.1), 2)
    curves = {str(i): shrinkage_curve(eb_pars[i], u_grid) for i in (4, 6, 7)}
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
        looks=list(LOOKS),
        n_max=N_MAX,
        reps=reps,
        seed_base=SEED_BASE,
        rho_fine=[float(x) for x in RHO_FINE],
        hi_fine=[[int(v) for v in row] for row in HI_FINE],
        cal=dict(
            reps=CAL_REPS,
            seed=CAL_SEED,
            mix=list(CAL_MIX),
            drift_sigma=CAL_DRIFT_SIGMA,
            burst_rate=CAL_BURST_RATE,
            n_stable=n_stable,
        ),
        cross_trim_default=CROSS_TRIM_DEFAULT,
        cross_trim_robust=CROSS_TRIM_ROBUST,
        cond_h_thresh=COND_H_THRESH,
        cond_rest_thresh=COND_REST_THRESH,
        alpha2=ALPHA2,
        rho_cap=RHO_CAP,
        eb_pars={str(k): v for k, v in eb_pars.items()},
        eb_pars_robust={str(k): v for k, v in eb_rob_pars.items()},
        drift_sweep_sigmas=list(DRIFT_SIGMAS),
        drift_phi=DRIFT_PHI,
        burst_len=BURST_LEN,
        burst_p_burst=BURST_P,
        burst_base=BURST_BASE,
        ramp_ends_pct=[100.0 * x for x in RAMP_ENDS],
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(METHODS),
        method_labels=METHOD_LABELS,
        method_est=METHOD_EST,
        method_confirm=METHOD_CONFIRM,
        method_error=METHOD_ERROR,
        fixed_hi=list(FIXED_HI),
        grid=grid,
        profile=prof,
        eb_p1=eb_p1,
        shrink_curves=curves,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 시나리오별 차단률/검출력 (%) ==")
    for s in SCENARIO_ORDER:
        cells = []
        for m in METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if SCENARIOS[s]["good"] else r["power_any"]
            cells.append(f"{m[:12]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 (정상 4 · 불량 5 동일 가중) ==")
    for m in METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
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
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
