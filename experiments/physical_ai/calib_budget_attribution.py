"""온라인 캘리브레이션 예산 · 재적합 주기 · 잔차 이상의 성분별 귀인(로봇 QA #25).

24편은 라벨 없는 정상 구간에서 공분산을 EWMA 로 다시 추정하고 중앙값 비율로 임계값을
재적합했다. 이번 편의 질문은 두 가지다.

  A. **캘리브레이션 예산과 재적합 주기** — 창 길이 W 와 갱신 주기 K 를 얼마로 잡아야
     명목 FPR(틱당 0.1 %)을 지키면서 느린 드리프트를 놓치지(blindness) 않는가.
     - 창이 짧으면 표본 공분산 추정 잡음 때문에 d² 꼬리가 두꺼워져 χ²₆ 임계값이 오탐을
       부풀린다(Hotelling T² → F 분포). 꼬리를 F 보정(또는 경험적 분위수)으로 막으면
       이번엔 임계값이 커져 약한 고장 검출력이 줄어든다.
     - AR(1) 자기상관 φ=0.3 이 있으면 창을 다 채워도 유효 표본은 W(1−φ)/(1+φ) 로 줄어
       F 보정만으로는 부족하고 n_eff 를 넣어야 맞는다.
     - 드리프트(분산 스케일 1→1.45, 평균 0→6σ)가 느리면 짧은 창은 그대로 따라가
       흡수(blindness)하고, 긴 창·드문 갱신은 늦게 따라가면서 알람을 낸다.
     - 급성 고장(틱 1200 에 +2σ 계단)은 재적합이 계속 돌면 창 길이 W 틱쯤 뒤 기준선에
       흡수된다. **알람 시 재적합 동결** 정책이 이 흡수를 막는다. 주기 K 는 동결 단위와
       기준선 추적 지연을 정한다.

  B. **잔차 이상의 성분별 귀인(Fault Attribution)** — 6성분 잔차
     [위치 x, 위치 y, 속도 x, 속도 y, 토크, 접촉] 의 마할라노비스 d² 를 MYT
     (Mason–Young–Tracy) 조건부 기여로 분해해 4가지 고장 유형(위치·속도·토크·접촉)을
     구분한다. 순진한 주변(marginal) z_j² / 그룹 마할라노비스와 비교해 정귀인률과
     오귀인률(false attribution)을 잰다. 조건부 기여 T²_{j|−j} 는 귀무에서 χ²₁ 이고
     그룹 조건부 T²_{G|−G} = d² − T²_{−G} 는 χ²_{|G|} 이다.

모든 스트림은 고정 시드의 결정론적 합성 AR(1) 스트림이다(실기 로봇·GPU 월드모델 측정 아님).
표준화 잔차 z = D^{-1/2} r 의 상관행렬 R 은 위치·속도 운동학 상관과 토크–접촉 상관(-0.60)
을 담은 6×6 양정치 행렬이고, 단위는 위치 0.7 mm · 속도 7 mm/s · 토크 0.12 N·m · 접촉 1.5 N
이다.

실행:
    python3 experiments/physical_ai/calib_budget_attribution.py --json reports/physical-ai-day25/run.json
    python3 experiments/physical_ai/gate25.py --json reports/physical-ai-day25/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

import numpy as np

# ═══════════════════════════════════════════════════════════════════════════
# 0. 상수
# ═══════════════════════════════════════════════════════════════════════════

D = 6
COMPONENTS = ("pos_x", "pos_y", "vel_x", "vel_y", "torque", "contact")
GROUP_IDS = ("POS", "VEL", "TOR", "CON")
GROUP_LABELS = {"POS": "위치", "VEL": "속도", "TOR": "토크", "CON": "접촉"}
GROUPS: dict[str, tuple[int, ...]] = {
    "POS": (0, 1),
    "VEL": (2, 3),
    "TOR": (4,),
    "CON": (5,),
}
COMP_GROUP = ("POS", "POS", "VEL", "VEL", "TOR", "CON")

# 표준화 잔차 상관행렬 — 운동학(위치-속도 0.5)과 토크-접촉(-0.60) 결합
R_CORR = np.array(
    [
        [1.00, 0.20, 0.50, 0.10, 0.08, 0.05],
        [0.20, 1.00, 0.10, 0.50, 0.05, 0.30],
        [0.50, 0.10, 1.00, 0.15, 0.12, 0.08],
        [0.10, 0.50, 0.15, 1.00, 0.25, 0.15],
        [0.08, 0.05, 0.12, 0.25, 1.00, -0.60],
        [0.05, 0.30, 0.08, 0.15, -0.60, 1.00],
    ]
)
R_INV = np.linalg.inv(R_CORR)
LAB_SD = {"pos_mm": 0.7, "vel_mm_s": 7.0, "torque_Nm": 0.12, "contact_N": 1.5}

ALPHA_TICK = 0.001  # 틱당 오탐 예산 0.1 %
PHI = 0.3  # AR(1) 자기상관 계수 (전 계열 공통)

# A. 창 길이 꼬리
W_VALUES = (25, 50, 100, 200, 400, 800, 1600)
T_A = 3000
N_A = 500
EVAL_TARGET_A = 50000
STRIDE_A = 10

# B. 드리프트·재적합
T_B = 2400
N_B = 200
W_B = (50, 200, 400, 800, 1600)
K_B = (25, 100, 200)
SCALE_DRIFT_END = 1.45  # 분산 스케일 1.0 → 1.45 (선형)
MEAN_DRIFT_END = 6.0  # px 평균 0 → 6σ (선형)
STEP_T = 1800  # 급성 고장 주입 틱 (계단 시나리오 T=3600)
T_STEP = 3600
STEP_AMP = 2.0  # px +2σ 계단
DRIFT_TAIL = 200  # 끝 구간 평균 d² 창

# D. 귀인
T_D = 300
WARM_D = 100
N_D = 2000
ATT_AMPS = (3.0, 2.0)
FAMILIES = ("POS", "VEL", "TOR", "CON")
COND_ALPHA = ALPHA_TICK / D  # Bonferroni — 성분 6개


# ═══════════════════════════════════════════════════════════════════════════
# 1. 분포 도우미 — χ²_even 분위수 · F 분위수(불완전 베타)
# ═══════════════════════════════════════════════════════════════════════════


def _betacf(a: float, b: float, x: float) -> float:
    maxit, eps, fpmin = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, maxit + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < eps:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbeta) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbeta) * _betacf(b, a, 1.0 - x) / b


def chi2_even_sf(x: float, df: int) -> float:
    """짝수 df χ² 생존함수 S(x) = e^{-x/2} Σ_{j=0}^{df/2-1} (x/2)^j/j!."""
    k = df // 2
    h = x / 2.0
    term, s = 1.0, 1.0
    for j in range(1, k):
        term *= h / j
        s += term
    return math.exp(-h) * s


def chi2_even_quantile(p: float, df: int) -> float:
    """χ²_df 상위(1−p) 분위수 — 이분법."""
    lo, hi = 0.0, 500.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if chi2_even_sf(mid, df) > 1.0 - p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def f_cdf(x: float, d1: float, d2: float) -> float:
    if x <= 0.0:
        return 0.0
    return _betainc(d1 / 2.0, d2 / 2.0, d1 * x / (d1 * x + d2))


def f_quantile(p: float, d1: float, d2: float) -> float:
    lo, hi = 0.0, 1.0
    while f_cdf(hi, d1, d2) < p and hi < 1e9:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f_cdf(mid, d1, d2) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    lo, hi = -10.0, 10.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def chi1_quantile(p: float) -> float:
    """χ²₁ 분위수 — P(Z² > x) = 2(1−Φ(√x)) 이므로 x = Φ^{-1}(1 − (1−p)/2)²."""
    return norm_ppf(0.5 + 0.5 * p) ** 2


CHI2_Q999 = chi2_even_quantile(0.999, D)  # d=6 상위 0.1 % ≈ 22.458
CHI2_MEDIAN = chi2_even_quantile(0.5, D)  # ≈ 5.348
CHI2_MEAN = float(D)
CHI2_SD = math.sqrt(2.0 * D)
CHI1_BONF = chi1_quantile(1.0 - COND_ALPHA)  # Bonferroni 조건부 기각 임계값 ≈ 14.17


# ═══════════════════════════════════════════════════════════════════════════
# 2. 합성 스트림 · 통계량 · 귀인
# ═══════════════════════════════════════════════════════════════════════════


def gen_ar1(
    rng: np.random.Generator,
    n: int,
    T: int,
    phi: float = PHI,
    R: np.ndarray | None = None,
) -> np.ndarray:
    """한계 공분산 R 인 단위 AR(1): z_t = φ z_{t−1} + √(1−φ²) ε_t."""
    R = R_CORR if R is None else R
    L = np.linalg.cholesky(R)
    eps = rng.standard_normal((n, T, D)) @ L.T
    z = np.empty((n, T, D))
    z[:, 0] = eps[:, 0]
    a = math.sqrt(1.0 - phi * phi)
    for t in range(1, T):
        z[:, t] = phi * z[:, t - 1] + a * eps[:, t]
    return z


def d2_with_true_cov(z: np.ndarray) -> np.ndarray:
    """알려진 R 로 계산한 마할라노비스 d² — z (..., D)."""
    return np.einsum("...i,ij,...j->...", z, R_INV, z)


IU = np.triu_indices(D)


def rolling_sums(r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """창 통계를 빠르게 뽑기 위한 누적합 — cs1 (N,T+1,D), cs2 (N,T+1,D(D+1)/2)."""
    N, T, _ = r.shape
    cs1 = np.zeros((N, T + 1, D))
    cs1[:, 1:] = np.cumsum(r, axis=1)
    cs2 = np.zeros((N, T + 1, len(IU[0])))
    for k, (i, j) in enumerate(zip(*IU)):
        cs2[:, 1:, k] = np.cumsum(r[:, :, i] * r[:, :, j], axis=1)
    return cs1, cs2


def window_estimate(
    cs1: np.ndarray, cs2: np.ndarray, t_end: int, W: int
) -> tuple[np.ndarray, np.ndarray]:
    """[t_end−W, t_end) 창의 표본 평균과 표본 공분산(ddof=1)의 역행렬."""
    s1 = cs1[:, t_end] - cs1[:, t_end - W]
    m = s1 / W
    q = (cs2[:, t_end] - cs2[:, t_end - W]) / (W - 1)
    N = cs1.shape[0]
    S = np.empty((N, D, D))
    for k, (i, j) in enumerate(zip(*IU)):
        val = q[:, k] - s1[:, i] * s1[:, j] / ((W - 1) * W)
        S[:, i, j] = val
        S[:, j, i] = val
    return m, np.linalg.inv(S)


def myt_conditional_terms(z: np.ndarray, R: np.ndarray = R_CORR) -> np.ndarray:
    """MYT 조건부 기여 T²_{j|−j} = (z_j − β_jᵀ z_{−j})² / (1 − r_jᵀ β_j), β_j = R_{−j,−j}^{-1} r_j.

    귀무에서 각 열은 χ²₁ 을 따른다(z: (N,D)).
    """
    out = np.empty_like(z)
    for j in range(D):
        idx = [k for k in range(D) if k != j]
        Rjj = R[np.ix_(idx, idx)]
        rj = R[j, idx]
        b = np.linalg.solve(Rjj, rj)
        s2 = 1.0 - float(rj @ b)
        pred = z[:, idx] @ b
        out[:, j] = (z[:, j] - pred) ** 2 / s2
    return out


def myt_ordered_terms(z: np.ndarray, R: np.ndarray = R_CORR) -> np.ndarray:
    """MYT 직교 분해(자연 순서 pos_x→pos_y→vel_x→vel_y→torque→contact).

    T² = Σ_j T²_{j|1..j−1}, 각 항은 귀무에서 독립 χ²₁ 이고 합이 정확히 d² 다.
    """
    out = np.empty_like(z)
    out[:, 0] = z[:, 0] ** 2
    for j in range(1, D):
        prev = list(range(j))
        Rpp = R[np.ix_(prev, prev)]
        rpj = R[prev, j]
        b = np.linalg.solve(Rpp, rpj)
        var = 1.0 - float(rpj @ b)
        pred = z[:, prev] @ b
        out[:, j] = (z[:, j] - pred) ** 2 / var
    return out


def group_marginal_scores(
    z: np.ndarray, R: np.ndarray = R_CORR
) -> dict[str, np.ndarray]:
    """그룹별 주변 T²_G = z_Gᵀ R_GG^{-1} z_G — 귀무에서 χ²_{|G|}."""
    out: dict[str, np.ndarray] = {}
    for g, idx in GROUPS.items():
        idx = list(idx)
        sub = R[np.ix_(idx, idx)]
        inv = np.linalg.inv(sub)
        zg = z[:, idx]
        out[g] = np.einsum("ni,ij,nj->n", zg, inv, zg)
    return out


def group_conditional_scores(
    z: np.ndarray, R: np.ndarray = R_CORR
) -> dict[str, np.ndarray]:
    """그룹 조건부 T²_{G|−G} = d²_all − T²_{−G} — 귀무에서 χ²_{|G|}."""
    dall = np.einsum("ni,ij,nj->n", z, np.linalg.inv(R), z)
    out: dict[str, np.ndarray] = {}
    for g in GROUP_IDS:
        rest = [k for k in range(D) if k not in GROUPS[g]]
        sub = R[np.ix_(rest, rest)]
        zr = z[:, rest]
        dr = np.einsum("ni,ij,nj->n", zr, np.linalg.inv(sub), zr)
        out[g] = dall - dr
    return out


def attribute(z_row: np.ndarray) -> dict[str, str]:
    """한 잔차 벡터(알람 시점)를 4가지 방법으로 귀인 → 그룹 ID."""
    z = z_row[None, :]
    marg_var = int(np.argmax(z_row**2))
    gm = group_marginal_scores(z)
    mg = max(GROUP_IDS, key=lambda g: float(gm[g][0]))
    cond = myt_conditional_terms(z)[0]
    cv = int(np.argmax(cond))
    ordt = myt_ordered_terms(z)[0]
    ov = int(np.argmax(ordt))
    gc = group_conditional_scores(z)
    cg = max(GROUP_IDS, key=lambda g: float(gc[g][0]))
    total = float(np.sum(ordt))
    return {
        "marginal_var": COMP_GROUP[marg_var],
        "marginal_group": mg,
        "myt_cond_var": COMP_GROUP[cv],
        "myt_cond_group": cg,
        "myt_ordered": COMP_GROUP[ov],
        "top_cond_var": COMPONENTS[cv],
        "top_cond_value": round(float(cond[cv]), 3),
        "top_ord_var": COMPONENTS[ov],
        "ord_share": round(float(ordt[ov] / max(total, 1e-12)), 4),
    }


def fault_vector(family: str, amp: float) -> np.ndarray:
    """고장 유형별 표준화 평균 이동 벡터."""
    v = np.zeros(D)
    if family == "POS":
        v[0] = amp
    elif family == "VEL":
        v[2] = amp
    elif family == "TOR":
        v[4] = amp
    elif family == "CON":
        v[5] = amp
    else:
        raise ValueError(family)
    return v


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 A — 창 길이 꼬리
# ═══════════════════════════════════════════════════════════════════════════


def window_tail_experiment(seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    r = gen_ar1(rng, N_A, T_A, PHI)
    out: dict[str, Any] = {}
    for W in W_VALUES:
        stride = max(1, ((T_A - W) * N_A) // EVAL_TARGET_A)
        ticks = np.arange(W, T_A, stride)
        d2_list = []
        d2_true_list = []
        for t in ticks:
            win = r[:, t - W : t, :]
            m = win.mean(axis=1)
            c = win - m[:, None, :]
            S = np.einsum("nwi,nwj->nij", c, c) / (W - 1)
            x = r[:, t, :] - m
            sol = np.linalg.solve(S, x[..., None])[..., 0]
            d2_list.append((x * sol).sum(axis=1))
            d2_true_list.append(d2_with_true_cov(r[:, t, :]))
        d2 = np.concatenate(d2_list)
        d2_true = np.concatenate(d2_true_list)
        q999 = float(np.quantile(d2, 0.999))
        n_eval = int(d2.size)
        neff = W * (1.0 - PHI) / (1.0 + PHI)
        c_f = float(D * (W - 1) / (W - D) * f_quantile(0.999, D, W - D))
        c_f_neff = float(D * (neff - 1) / (neff - D) * f_quantile(0.999, D, neff - D))
        out[str(W)] = {
            "W": W,
            "n_eval": n_eval,
            "stride": int(stride),
            "d2_mean": round(float(d2.mean()), 4),
            "d2_true_mean": round(float(d2_true.mean()), 4),
            "fpr_chi2_pct": round(float((d2 > CHI2_Q999).mean() * 100), 4),
            "fpr_true_cov_pct": round(float((d2_true > CHI2_Q999).mean() * 100), 4),
            "q999_emp": round(q999, 4),
            "q999_ratio": round(q999 / CHI2_Q999, 4),
            "f_theory_q999": round(c_f, 4),
            "f_theory_ratio": round(c_f / CHI2_Q999, 4),
            "fpr_theory_f_pct": round(
                float(
                    100.0 * (1.0 - f_cdf(CHI2_Q999 * (W - D) / (D * (W - 1)), D, W - D))
                ),
                4,
            ),
            "n_eff": round(neff, 2),
            "f_neff_q999": round(c_f_neff, 4),
            "f_neff_ratio": round(c_f_neff / CHI2_Q999, 4),
            "fpr_cal_pct": round(float((d2 > q999).mean() * 100), 4),
            "fpr_neff_theory_pct": round(float(np.mean(d2 > c_f_neff) * 100), 4),
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 B — 드리프트 · 재적합 주기
# ═══════════════════════════════════════════════════════════════════════════


def run_episodes(
    stream: np.ndarray, W: int, K: int, thr: float, guard: bool = True
) -> dict[str, np.ndarray]:
    """창 W · 주기 K · 가드(알람 시 재적합 동결) 재적합 감시를 스트림 배치에 실행.

    반환: alarms (N,T), d2 (N,T) — 워밍업 t<W 는 False/0.
    """
    N, T, _ = stream.shape
    cs1, cs2 = rolling_sums(stream)
    mean, inv = window_estimate(cs1, cs2, W, W)
    alarms = np.zeros((N, T), dtype=bool)
    d2 = np.zeros((N, T), dtype=float)
    since_refit = np.zeros(N, dtype=bool)  # 마지막 재적합 뒤 알람이 있었나
    for t in range(W, T):
        x = stream[:, t] - mean
        d2t = np.einsum("ni,nij,nj->n", x, inv, x)
        d2[:, t] = d2t
        al = d2t > thr
        alarms[:, t] = al
        since_refit |= al
        # t = W, W+K, ... : 창 [t−W, t) 은 이미 본 t−1 까지의 표본으로 재적합
        if (t - W) % K == 0 and t > W:
            do = np.ones(N, dtype=bool) if not guard else ~since_refit
            if do.any():
                m_new, inv_new = window_estimate(cs1, cs2, t, W)
                mean = np.where(do[:, None], m_new, mean)
                inv = np.where(do[:, None, None], inv_new, inv)
            since_refit[:] = (
                False  # 다음 재적합 기회에는 다시 시도한다 (동결은 한 주기)
            )
    return {"alarms": alarms, "d2": d2}


def make_stream(scenario: str, rng: np.random.Generator, T: int, N: int) -> np.ndarray:
    z = gen_ar1(rng, N, T, PHI)
    t = np.arange(T, dtype=float)
    if scenario == "scale_drift":
        s = 1.0 + (SCALE_DRIFT_END - 1.0) * t / (T - 1)
        z = z * s[None, :, None]
    elif scenario == "mean_drift":
        z[:, :, 0] += MEAN_DRIFT_END * t[None, :] / (T - 1)
    elif scenario == "step_fault":
        z[:, STEP_T:, 0] += STEP_AMP
    elif scenario != "null":
        raise ValueError(scenario)
    return z


def drift_experiment(seed: int, thresholds: dict[str, float]) -> dict[str, Any]:
    rows = []
    for scen_idx, scenario in enumerate(
        ("null", "scale_drift", "mean_drift", "step_fault")
    ):
        for W in W_B:
            thr = thresholds[str(W)]
            for K in K_B:
                for guard in (True, False) if scenario == "step_fault" else (True,):
                    rng = np.random.default_rng(
                        seed + 1000 * scen_idx + 10 * W + K + (0 if guard else 77777)
                    )
                    T_s = T_STEP if scenario == "step_fault" else T_B
                    stream = make_stream(scenario, rng, T_s, N_B)
                    res = run_episodes(stream, W, K, thr, guard=guard)
                    al, d2 = res["alarms"], res["d2"]
                    ev = slice(W, T_s)
                    n_alarm = al[:, ev].sum(axis=1)
                    detected = n_alarm > 0
                    row: dict[str, Any] = {
                        "scenario": scenario,
                        "W": W,
                        "K": K,
                        "guard": bool(guard),
                        "T": T_s,
                        "thr": round(float(thr), 4),
                        "cost_W_over_K": round(W / K, 2),
                        "refits_per_1000": round(1000 / K, 1),
                        "alarm_ticks_pct": round(float(al[:, ev].mean() * 100), 4),
                        "detect_pct": round(float(detected.mean() * 100), 2),
                        "mean_d2_end": round(float(d2[:, -DRIFT_TAIL:].mean()), 3),
                    }
                    if scenario == "step_fault":
                        post = al[:, STEP_T : STEP_T + 200]
                        post_alarms = np.argmax(post, axis=1)
                        det200 = np.any(post, axis=1)
                        row["acute_alarm_pct"] = round(float(post.mean() * 100), 4)
                        row["late_alarm_pct"] = round(
                            float(al[:, -DRIFT_TAIL:].mean() * 100), 4
                        )
                        row["pre_alarm_pct"] = round(
                            float(al[:, W:STEP_T].mean() * 100), 4
                        )
                        row["detect_within_200_pct"] = round(
                            float(det200.mean() * 100), 2
                        )
                        if det200.any():
                            delay = post_alarms[det200]
                            row["median_delay_ticks"] = round(
                                float(np.median(delay)), 1
                            )
                            row["p90_delay_ticks"] = round(
                                float(np.percentile(delay, 90)), 1
                            )
                        else:
                            row["median_delay_ticks"] = None
                            row["p90_delay_ticks"] = None
                    rows.append(row)
    return {"rows": rows}


# ═══════════════════════════════════════════════════════════════════════════
# 5. 실험 D — 성분별 귀인
# ═══════════════════════════════════════════════════════════════════════════


def attribution_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {"amps": {}}
    for amp in ATT_AMPS:
        fam_res: dict[str, Any] = {}
        for fam_idx, fam in enumerate(FAMILIES):
            rng = np.random.default_rng(seed + int(amp * 100) * 31 + fam_idx * 7)
            z = gen_ar1(rng, N_D, T_D, PHI)
            mu = fault_vector(fam, amp)
            z[:, WARM_D:, :] += mu[None, None, :]
            d2 = d2_with_true_cov(z[:, WARM_D:, :])
            alarms = d2 > CHI2_Q999
            detected = np.any(alarms, axis=1)
            first_idx = np.argmax(alarms, axis=1)
            counts = {
                m: 0
                for m in (
                    "marginal_var",
                    "marginal_group",
                    "myt_cond_var",
                    "myt_cond_group",
                    "myt_ordered",
                )
            }
            top_cond: dict[str, int] = {}
            ord_shares: list[float] = []
            cond_flags = 0
            n_det = int(detected.sum())
            for i in np.where(detected)[0]:
                t_al = first_idx[i]
                zrow = z[i, WARM_D + t_al, :]
                a = attribute(zrow)
                for m in counts:
                    if a[m] == fam:
                        counts[m] += 1
                top_cond[a["top_cond_var"]] = top_cond.get(a["top_cond_var"], 0) + 1
                ord_shares.append(a["ord_share"])
                if a["top_cond_value"] > CHI1_BONF:
                    cond_flags += 1
            # 검출 지연
            if n_det:
                delays = first_idx[detected]
                med_delay = float(np.median(delays))
                p90_delay = float(np.percentile(delays, 90))
            else:
                med_delay = p90_delay = None
            fam_res[fam] = {
                "detect_pct": round(n_det / N_D * 100, 2),
                "median_delay_ticks": None
                if med_delay is None
                else round(med_delay, 1),
                "p90_delay_ticks": None if p90_delay is None else round(p90_delay, 1),
                "accuracy_pct": {
                    m: round(counts[m] / max(n_det, 1) * 100, 2) for m in counts
                },
                "misattribution_pct": {
                    m: round(100.0 - counts[m] / max(n_det, 1) * 100, 2) for m in counts
                },
                "top_cond_var": top_cond,
                "cond_flag_pct": round(cond_flags / max(n_det, 1) * 100, 2),
                "median_ord_share_pct": round(float(np.median(ord_shares) * 100), 1)
                if ord_shares
                else None,
            }
        # 전체 평균
        avg = {}
        for m in (
            "marginal_var",
            "marginal_group",
            "myt_cond_var",
            "myt_cond_group",
            "myt_ordered",
        ):
            avg[m] = round(
                float(np.mean([fam_res[f]["accuracy_pct"][m] for f in FAMILIES])), 2
            )
        out["amps"][str(amp)] = {"families": fam_res, "overall_accuracy_pct": avg}
        if amp == ATT_AMPS[0]:
            # 귀무(고장 없음)에서의 알람·귀인 — 오귀인(false attribution) 기준선
            rng = np.random.default_rng(seed + 909)
            z = gen_ar1(rng, N_D, T_D, PHI)
            d2 = d2_with_true_cov(z[:, WARM_D:, :])
            alarms = d2 > CHI2_Q999
            idx = np.argwhere(alarms)
            n_al = int(idx.shape[0])
            labels = {
                m: {g: 0 for g in GROUP_IDS}
                for m in (
                    "marginal_var",
                    "marginal_group",
                    "myt_cond_var",
                    "myt_cond_group",
                    "myt_ordered",
                )
            }
            flag_cnt = 0
            for i, t in idx:
                a = attribute(z[i, WARM_D + t, :])
                for m in labels:
                    labels[m][a[m]] += 1
                if a["top_cond_value"] > CHI1_BONF:
                    flag_cnt += 1
            out["null"] = {
                "alarm_ticks": n_al,
                "alarm_rate_pct": round(n_al / (N_D * (T_D - WARM_D)) * 100, 4),
                "cond_flag_pct_of_alarms": round(flag_cnt / max(n_al, 1) * 100, 2),
                "label_share_pct": {
                    m: {
                        g: round(labels[m][g] / max(n_al, 1) * 100, 1)
                        for g in GROUP_IDS
                    }
                    for m in labels
                },
            }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 6. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 251001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    # AR(1) 검증 (φ=0.6 별도 스트림)
    zc = gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())
    lag2 = float((zc[:, 2:] * zc[:, :-2]).sum() / (zc[:, :-2] ** 2).sum())

    wt = window_tail_experiment(seed + 100)
    thresholds = {k: v["q999_emp"] for k, v in wt.items()}
    dr = drift_experiment(seed + 200, thresholds)
    at = attribution_experiment(seed + 500)

    # 결정론 지문 — 같은 씨드로 다시 굴린 16스트림의 d² 평균
    rng_d = np.random.default_rng(seed + 13)
    zd = gen_ar1(rng_d, 16, 120, PHI)
    fp = {
        "d2_mean_16x120": round(float(d2_with_true_cov(zd).mean()), 6),
        "lag1_mean": round(
            float(
                np.mean(
                    (zd[:, 1:] * zd[:, :-1]).sum(axis=(1, 2))
                    / (zd[:, :-1] ** 2).sum(axis=(1, 2))
                )
            ),
            6,
        ),
    }

    runtime = time.perf_counter() - t0
    return {
        "env": {
            "machine": platform.machine(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "cpu": os.cpu_count(),
        },
        "seeds": {
            "base": seed,
            "window_tail": seed + 100,
            "drift": seed + 200,
            "attribution": seed + 500,
        },
        "constants": {
            "D": D,
            "components": list(COMPONENTS),
            "groups": GROUP_IDS,
            "alpha_tick": ALPHA_TICK,
            "phi": PHI,
            "chi2_q999": round(CHI2_Q999, 4),
            "chi2_median": round(CHI2_MEDIAN, 4),
            "chi2_mean": CHI2_MEAN,
            "chi2_sd": round(CHI2_SD, 4),
            "chi1_bonf": round(CHI1_BONF, 4),
            "cond_alpha": COND_ALPHA,
        },
        "setup": {
            "lab_sd": LAB_SD,
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4), "lag2": round(lag2, 4)},
            "steps": {
                "T_A": T_A,
                "N_A": N_A,
                "T_B": T_B,
                "N_B": N_B,
                "W_B": list(W_B),
                "K_B": list(K_B),
                "T_D": T_D,
                "N_D": N_D,
                "warm_d": WARM_D,
                "step_t": STEP_T,
                "step_amp": STEP_AMP,
                "scale_drift_end": SCALE_DRIFT_END,
                "mean_drift_end": MEAN_DRIFT_END,
            },
        },
        "samples": {
            "window_tail": sum(v["n_eval"] for v in wt.values()),
            "drift_episodes": len(dr["rows"]) * N_B,
            "attribution_episodes": len(ATT_AMPS) * (len(FAMILIES) + 1) * N_D,
        },
        "determinism": fp,
        "window_tail": wt,
        "drift": dr,
        "attribution": at,
        "runtime_s": round(runtime, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=251001)
    args = ap.parse_args()
    res = run_all(args.seed)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out}")
    for W, v in res["window_tail"].items():
        print(
            f"W={W:>4}  q999={v['q999_emp']:7.3f} ({v['q999_ratio']:5.2f}x chi2)  "
            f"FPR_chi2={v['fpr_chi2_pct']:6.3f}%  F{n_eff_str(v)}={v['f_neff_q999']:7.3f}  "
            f"FPR@neff={v['fpr_neff_theory_pct']:6.3f}%"
        )


def n_eff_str(v: dict[str, Any]) -> str:
    return f"({v['n_eff']:.0f})"


if __name__ == "__main__":
    main()
