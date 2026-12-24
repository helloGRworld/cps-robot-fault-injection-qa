"""무선 FW QA #22 — EB-X(후보 지표를 과대산포 증거에서 빼고 잰다) + 버스트 선행 적응 소비.

무선 FW QA #21 은 경계 소비 곡선(OBF · Pocock · Kim–DeMets · HSD)과 적응 소비를
다뤘고, 최선 규칙 EB_2S 5/8 · 후보 EB_ADAPT 4/8 로 끝났다. 빨간 칸은 여전히 셋이었다.

  · miss 급성(B1) 13.4~16.9 %  — #20 EB 수축이 단일 회귀 지표를 과대산포로 읽는다.
  · miss 점진(B4) 35.9~39.4 %  — 같은 이유로 램프의 뜨거운 지표 경계가 넓어진다.
  · savings 4.0 %              — 적응 전환은 열람 6(380런)부터, 그것도 드물게.

#20~#21 의 EB 수축은 두 증거원을 쓴다 — 시간 방향 풀링 피어슨 분산비 φ_time(12지표 합산)과
지표 방향 교차 산포 φ_cross(중앙값 주변 z² 의 절사 평균). 그런데 지표 하나만 5 % 로 튀면
그 지표가 교차 산포의 중앙값과 절사 평균을 밀어 올려, 정작 튀는 **후보 지표 자신**의
경계까지 넓어지는 자기 오염이 생긴다. 이 모듈은 두 가지를 새로 넣는다.

  ① EB-X — 후보 지표를 과대산포 증거에서 빼고 잰다(leave-one-candidate-out).
       · 시간 방향 yt 는 #20 그대로 전체 12지표 풀링(안정적 · 표본 손실 없음).
       · 지표 방향 yc^(−j) 는 후보 j 를 뺀 나머지 M−1=11지표의 중앙값 주변 z² 절사 평균
         (양끝 1개씩 빼고 9지표 평균). 후보 j 가 혼자 튀면 yc^(−j) 는 귀무 수준으로 돌아온다.
       · 두 집단 EB 사전분포(영가설 점질량 + 과대산포 슬랩)를 LOO 캘리브레이션 앙상블
         (같은 8,000스트림: 안정 θ 70 % · 드리프트 σ=0.6 15 % · 버스트 λ=0.30 15 %,
         시드 20261239)에서 EM 으로 다시 적합하고, 지표마다 다른 ρ̃_j 로 경계를 고른다.
       · 대가: 시스템 전체가 과대산포(드리프트·버스트)일 때 "후보를 뺀 나머지"의 증거는
         1/12 만큼 약하고 더 흔들린다 → 비정상 α 가 커진다. 이걸 버스트 선행 필터로 막는다.

  ② 버스트 선행 필터(burst-first screen) — 구간 몫이 한 칸에 몰렸는지 먼저 본다.
       · 지표 j 의 구간 잔차 r_{m,j}² = (k_{m,j} − d_j p̂_m)² / (d_j p̂_m(1−p̂_m)) 의 최댓값
         T1 = max_j r²_{m,j}. 버스트는 한 구간을 몰아서 실패 수를 올리므로 T1 이 커진다.
       · 영가설(상수 실패율)에서 K 가 주어지면 구간 분할은 정확히 다항분포
         Multinomial(K; d_j/n) 이다 — 이산 꼬리를 그대로 쓰기 위해 (look i, K) 격자마다
         4,000회 몬테카를로로 p값 P(T1_null ≥ T1_obs) 을 만들어 0.01 이하면 버스트 의심.
         희박 기저(p=0.5 %)에서도 위양성이 ≤1 % 로 유지된다(카이제곱 분위수 근사는 안 된다).
       · 버스트 의심 지표는 EB-X 의 관대한 경계를 쓰지 않고 전체 EB(과대산포) 경계로 돌아간다.
         스트림 단위로 하나라도 의심이면 그 열람의 스트림 전체가 전체 EB 경계를 쓴다.

  ③ 버스트 선행 적응 소비(EB_X_BA) — #21 의 적응 소비를 열람 6 이전까지 당긴다.
       · 열람 5(n=189)부터, 버스트 의심이 없는 스트림·지표에 한해
         EB-X 사후확률 P1_x < 0.5(안정) 이고 조건부검정력 CP ≥ 0.5(유망) 이면
         KD1.5 고정 경계로 시험한다 — 전환 전에 버스트를 먼저 거르는 순서다.
       · 부록(참고 행): EB_X_BA_NF 는 필터를 끈 같은 규칙(필터의 몫 분리), EB_2S 는 #20 최선.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#21 과 같은 시드)과 몬테카를로 표의 모의 결과다(실장비 측정 아님).

    python3 experiments/wireless/day22/ebx_spending.py \
        --json reports/wireless-day22/run.json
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

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day21 import spending_gate as SP21

# ── #17~#21 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP21.RUN_S  # 1런 6.4447초 (#13 HIL 벤치)
THETA_OK = SP21.THETA_OK  # 합격 기준 θ = 2.0 %
THETA = SP21.THETA  # 0.02
ALPHA_SIDE = SP21.ALPHA_SIDE  # 한쪽 꼬리 α = 2.5 %
LOOKS = SP21.LOOKS  # 10·20·40·80·120·189·380·765
N_MAX = SP21.N_MAX  # 765런 = 82.2분
M_FULL = SP21.M_FULL  # 지표 12개
INTERVALS = OG.INTERVALS  # (10,10,20,40,40,69,191,385)
LEVEL = SP21.LEVEL  # 지표당 Bonferroni 레벨 L = α/M = 0.0020833
REPS_DEFAULT = SP21.REPS_DEFAULT  # 30,000
SEED_BASE = SP21.SEED_BASE  # 20261223 (#18~#21 과 같은 9개 시나리오 스트림)

RHO_FINE = SP21.RHO_FINE  # 45칸(0 + 기하 44, 1e-5~0.016)
RHO_CAP = SP21.RHO_CAP
CROSS_TRIM = 1  # LOO 교차 산포: 11지표 중 양끝 1개씩 빼고 9지표 평균
CROSS_FLOOR = SG20.CROSS_FLOOR

SCENARIOS = SP21.SCENARIOS
SCENARIO_ORDER = SP21.SCENARIO_ORDER
GOOD_SCENARIOS = SP21.GOOD_SCENARIOS
BAD_SCENARIOS = SP21.BAD_SCENARIOS
DRIFT_SIGMAS = SP21.DRIFT_SIGMAS
DRIFT_PHI = SP21.DRIFT_PHI
BURST_RATES = SP21.BURST_RATES
BURST_LEN = SP21.BURST_LEN
BURST_P = SP21.BURST_P
BURST_BASE = SP21.BURST_BASE
RAMP_ENDS = SP21.RAMP_ENDS

# ── 적응 소비 설정 (#21 과 같은 곡선·문턱, 전환 시작만 앞당김) ──────────────
ADAPT_START = 5  # 열람 5(n=189)부터 — #21 은 6(n=380)
ADAPT_START_LATE = 6
ADAPT_EARLY_CURVE = SP21.ADAPT_EARLY_CURVE  # "kd1.5"
ADAPT_CP_LO = SP21.ADAPT_CP_LO  # 유망 판정: 조건부검정력 ≥ 0.5
ADAPT_P1_LO = SP21.ADAPT_P1_LO  # 안정 판정: 후보 지표 EB-X 사후확률 P1_x < 0.5

# ── 버스트 선행 필터 설정 ────────────────────────────────────────────────────
BURST_ALPHA = 0.01  # 몬테카를로 p값 임계
BURST_ROUNDS = 4000  # (look i, K) 칸마다 표본 수
BURST_SEED = 31415
_BURST_K_GRID = list(range(0, 81)) + [100, 130, 170, 220, 300, 400, 550, 700]

# ── 규칙 표 — 8규칙(주) + 참고 2행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_ADAPT",
    "EB_X",
    "EB_X_BG",
    "EB_X_BA",
    "EB_X_BA6",
)
EXTRA_METHODS = ("EB_X_BA_NF", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_ADAPT": "eb_adapt",
    "EB_X": "eb_x",
    "EB_X_BG": "eb_x_bg",
    "EB_X_BA": "eb_x_ba",
    "EB_X_BA6": "eb_x_ba6",
    "EB_X_BA_NF": "eb_x_ba_nf",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#21 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (앞선 곡선 기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_ADAPT": "#21 EB + 적응 소비 (열람 6부터, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잰 경계",
    "EB_X_BG": "EB-X + 버스트 선행 가드 (버스트 의심이면 전체 EB 경계)",
    "EB_X_BA": "EB-X + 버스트 선행 적응 소비 (열람 5부터, 후보 — 추천)",
    "EB_X_BA6": "EB-X + 버스트 선행 적응 소비 (전환 시작만 열람 6)",
    "EB_X_BA_NF": "EB-X + 적응 소비, 버스트 필터 없음 (참고 — 필터의 몫 분리)",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {"EB_X_BA_NF": "참고(합산 제외)", "EB_2S": "참고(합산 제외)"}

_HI_OBF = SP21.curve_table("obf")  # (45, 8) OBF 곡선의 ρ 격자 경계표
_HI_FIXED = SP21.fixed_hi("obf")
_HI_KD15 = SP21.fixed_hi("kd1.5")


# ── EB-X 증거: 후보 지표를 빼고 재는 과대산포 ───────────────────────────────
def per_metric_x2(hist, i: int) -> np.ndarray:
    """열람 i 의 지표별 구간 피어슨 X² (reps, M) — #19 dispersion_phi 를 지표별로 쪼갠 것."""
    K = hist[i].astype(float)
    n = LOOKS[i]
    p_hat = (K + 0.5) / (n + 1.0)
    incs = OG.interval_counts(hist, i)
    X2 = np.zeros_like(K)
    for j in range(i + 1):
        d = INTERVALS[j]
        k = incs[j].astype(float)
        X2 += (k - d * p_hat) ** 2 / (d * p_hat * (1.0 - p_hat))
    return X2


def phi_time_excl(hist, i: int) -> np.ndarray:
    """후보 j 를 뺀 시간 방향 분산비 φ_time^(−j) = (Σ_m X²_m − X²_j)/((M−1)·i)."""
    X2 = per_metric_x2(hist, i)
    tot = X2.sum(axis=1)
    return (tot[:, None] - X2) / ((M_FULL - 1) * i)


def cross_dispersion_excl(hist, i: int, trim: int = CROSS_TRIM) -> np.ndarray:
    """후보 j 를 뺀 지표 방향 교차 산포 (reps, M).

    후보 j 를 빼면 11지표가 남는다. 그 11지표의 중앙값(6번째 값) 주변 z² 를 구해
    양끝 trim 개씩 빼고 평균한다(trim=1 → 9지표 평균). 12지표 중간값 대신
    "나머지 11지표의 중간값"을 쓰므로, 후보가 혼자 튀어도 그 자신의 증거에는 안 들어간다.
    """
    reps = hist[0].shape[0]
    K = hist[i].astype(float)
    n = LOOKS[i]
    srtK = np.sort(K, axis=1)
    order = np.argsort(K, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(
        rank, order, np.broadcast_to(np.arange(M_FULL), (reps, M_FULL)).copy(), axis=1
    )
    med_lo = srtK[:, (M_FULL - 1) // 2]  # 12개 중 6번째(0-index 5)
    med_hi = srtK[:, M_FULL // 2]  # 12개 중 7번째(0-index 6)
    out = np.zeros((reps, M_FULL))
    cols = np.arange(M_FULL)
    for j in range(M_FULL):
        # j 가 작은 쪽 6개에 들면, 나머지 11개의 중앙값(6번째)은 원래 7번째 값이다
        med = np.where(rank[:, j] <= M_FULL // 2 - 1, med_hi, med_lo)
        p = med / n
        ok = (p > 0.0) & (p < 1.0)
        pp = np.where(ok, p, 0.01)
        z2 = (K - n * pp[:, None]) ** 2 / (n * pp[:, None] * (1.0 - pp[:, None]))
        zo = z2[:, cols != j]
        so = np.sort(zo, axis=1)
        val = so[:, trim : so.shape[1] - trim].mean(axis=1)
        out[:, j] = np.maximum(np.where(ok, val, 0.0), CROSS_FLOOR)
    return out


def raw_log_stats_excl(hist, i: int) -> tuple[np.ndarray, np.ndarray]:
    """(log yt_full, log yc_excl) — yt 는 전체 12지표 풀링(같은 값 12열), yc 는 후보 제외."""
    yt = np.log(np.maximum(OG.dispersion_phi(hist, i), CROSS_FLOOR))
    yt_full = np.repeat(yt[:, None], M_FULL, axis=1)
    yc = np.log(cross_dispersion_excl(hist, i))
    return yt_full, yc


def fit_eb_prior_x(
    cal: list, n_stable: int, trim: int = CROSS_TRIM, max_iter: int = 400
) -> dict:
    """EB-X 두 집단 사전분포를 LOO 캘리브레이션에서 EM 으로 적합.

    u^(−j) = max(log φ_time − mt, log φ_cross^(−j) − mc), (스트림 × 지표) 표본 전체로
    영가설(mu0, vu0)과 슬랩(π1, mu1, τ²)을 맞춘다. 돌려주는 dict[i] = {mt, st, mc, sc,
    mu0, vu0, pi1, mu1, tau2, trim}.
    """
    pars: dict = {}
    for i in range(1, len(LOOKS)):
        yt, yc = raw_log_stats_excl(cal, i)
        mt = float(yt[:n_stable].mean())
        st = float(yt[:n_stable].std())
        mc = float(yc[:n_stable].mean())
        sc = float(yc[:n_stable].std())
        u = np.maximum(yt - mt, yc - mc)
        u0 = u[:n_stable].ravel()
        mu0 = float(u0.mean())
        vu0 = float(u0.var())
        uu = u.ravel()
        pi1 = 0.3
        mu1 = float(np.percentile(uu, 80))
        tau2 = 0.5
        for _ in range(max_iter):
            lf0 = -0.5 * (uu - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
            lf1 = -0.5 * (uu - mu1) ** 2 / (tau2 + vu0) - 0.5 * math.log(tau2 + vu0)
            a = math.log(max(1.0 - pi1, 1e-9)) + lf0
            b = math.log(max(pi1, 1e-9)) + lf1
            r = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
            pi1 = float(r.mean())
            mu1 = float((r * uu).sum() / max(float(r.sum()), 1e-9))
            tau2 = float(
                max(
                    1e-4,
                    (r * ((uu - mu1) ** 2 - vu0)).sum() / max(float(r.sum()), 1e-9),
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


def eb_posterior_x(hist, i: int, pars: dict) -> dict:
    """열람 i 의 지표별 EB-X 사후량 — P1_x, E[φ−1|u], ρ̃_j (모두 (reps, M))."""
    p = pars[i]
    yt, yc = raw_log_stats_excl(hist, i)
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
    excess = P1 * np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0)
    rho = np.clip(excess / (LOOKS[i] - 1.0), 0.0, RHO_CAP)
    return dict(u=u, P1=P1, excess=excess, rho=rho)


def snap_rho(rho: np.ndarray) -> np.ndarray:
    """ρ̃ 를 45칸 격자 위로 올림 스냅(보수적) — #20·#21 과 같은 격자."""
    return SP21.snap_rho(rho)


# ── 버스트 선행 필터: 구간 잔차 최댓값 T1 + K 조건부 다항 p값 ───────────────
def t1_stat(hist, i: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """지표별 구간 잔차 r² 의 최댓값 T1 · 합 X² · 누적 실패 K (모두 (reps, M))."""
    K = hist[i].astype(float)
    n = LOOKS[i]
    p_hat = (K + 0.5) / (n + 1.0)
    incs = OG.interval_counts(hist, i)
    r2 = []
    for j in range(i + 1):
        d = INTERVALS[j]
        k = incs[j].astype(float)
        r2.append((k - d * p_hat) ** 2 / (d * p_hat * (1.0 - p_hat)))
    R2 = np.stack(r2, axis=-1)  # (reps, M, i+1)
    X2 = R2.sum(axis=-1)
    T1 = R2.max(axis=-1)
    return T1, X2, K


def _k_grid(n: int) -> list[int]:
    ks = sorted(set(_BURST_K_GRID + [n]))
    return [k for k in ks if k <= n]


def burst_null_table(rounds: int = BURST_ROUNDS, seed: int = BURST_SEED) -> dict:
    """(look i, K) 마다 '상수 실패율 영가설에서 구간 분할은 Multinomial(K; d_j/n)'
    로 T1 의 영가설 분포를 정렬해 둔 표. 희박 기저에서도 정확한 이산 꼬리를 쓴다."""
    rng = np.random.default_rng(seed)
    table: dict = {}
    for i, n in enumerate(LOOKS):
        d = np.array(INTERVALS[: i + 1], dtype=float)
        probs = d / n
        tab: dict = {}
        for K in _k_grid(n):
            if K <= 0:
                tab[K] = np.zeros(1)
                continue
            draws = rng.multinomial(K, probs, size=rounds).astype(float)
            p_hat = (K + 0.5) / (n + 1.0)
            r2 = (draws - d[None, :] * p_hat) ** 2 / (
                d[None, :] * p_hat * (1.0 - p_hat)
            )
            tab[K] = np.sort(r2.max(axis=1))
        table[i] = tab
    return table


_TABLE_CACHE: dict = {}


def get_burst_table() -> dict:
    if "table" not in _TABLE_CACHE:
        _TABLE_CACHE["table"] = burst_null_table()
    return _TABLE_CACHE["table"]


def burst_pvalue(
    hist, i: int, table: dict | None = None, alpha: float = BURST_ALPHA
) -> tuple[np.ndarray, np.ndarray]:
    """지표별 버스트 몬테카를로 p값 = P(T1_null ≥ T1_obs) 와 의심 여부 (reps, M)."""
    table = table if table is not None else get_burst_table()
    T1, _, K = t1_stat(hist, i)
    K = np.clip(K, 0, LOOKS[i]).astype(int)
    p = np.ones_like(T1, dtype=float)
    tab_i = table[i]
    ks = np.array(sorted(tab_i))
    for k in np.unique(K):
        m = K == k
        if k <= 0:
            continue
        kk = int(k) if int(k) in tab_i else int(ks[ks <= k][-1])
        arr = tab_i[kk]
        L = len(arr)
        idx = np.searchsorted(arr, T1[m] - 1e-9, side="left")
        p[m] = (L - idx) / L
    return p, (p <= alpha)


def burst_flags(
    hist, i: int, table: dict | None = None, alpha: float = BURST_ALPHA
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(의심 여부, p값, T1) — 버스트 선행 필터의 한 컷."""
    table = table if table is not None else get_burst_table()
    T1, _, _ = t1_stat(hist, i)
    p, flag = burst_pvalue(hist, i, table, alpha)
    return flag, p, T1


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
def _eb20_arrays(
    hist, i: int, eb20: dict, cache: dict
) -> tuple[np.ndarray, np.ndarray]:
    key = ("eb20", i)
    if key not in cache:
        post = SG20.eb_posterior(hist, i, eb20)
        cache[key] = (post["rho"], post["P1"])
    return cache[key]


def _ebx_arrays(hist, i: int, ebx: dict, cache: dict) -> dict:
    key = ("ebx", i)
    if key not in cache:
        cache[key] = eb_posterior_x(hist, i, ebx)
    return cache[key]


def _burst_arrays(hist, i: int, table: dict, cache: dict) -> np.ndarray:
    key = ("burst", i)
    if key not in cache:
        cache[key] = burst_flags(hist, i, table)[0]
    return cache[key]


def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    table: dict | None = None,
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if METHOD_KIND[method] == "day20_2s":
        out = SG20.evaluate_method(hist, "EB_2S", null_mask, bad_mask, eb20, eb20, {})
        out.setdefault("switch_stream_pct", 0.0)
        out.setdefault("guard_stream_pct", 0.0)
        return out
    if table is None:
        table = get_burst_table()
    return _evaluate(
        hist, METHOD_KIND[method], null_mask, bad_mask, eb20, ebx, table, cache
    )


def _evaluate(
    hist,
    kind: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict | None,
    ebx: dict | None,
    table: dict,
    cache: dict | None = None,
) -> dict:
    reps = hist[0].shape[0]
    if cache is None:
        cache = {}
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, np.int32)
    Vc = np.zeros(reps, np.int32)
    Bc = np.zeros(reps, np.int32)
    switched = np.zeros(reps, bool)
    guarded = np.zeros(reps, bool)

    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        Ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
        if kind == "fixed_obf":
            hi = np.full(Ka.shape, _HI_FIXED[i], dtype=np.int32)
        elif kind == "fixed_kd15":
            hi = np.full(Ka.shape, _HI_KD15[i], dtype=np.int32)
        elif i == 0:
            hi = np.full(Ka.shape, _HI_FIXED[0], dtype=np.int32)
        elif kind in ("eb_obf", "eb_adapt"):
            rho20, P1_20 = _eb20_arrays(hist, i, eb20, cache)
            hi = _HI_OBF[snap_rho(rho20[alive]), i][:, None] + np.zeros_like(
                Ka, dtype=np.int32
            )
            if kind == "eb_adapt" and i >= ADAPT_START_LATE:
                cp = np.take(SP21.cp_table(n), np.clip(Ka, 0, n))
                ok = (P1_20[alive] < ADAPT_P1_LO)[:, None] & (cp >= ADAPT_CP_LO)
                hi = np.where(ok, _HI_KD15[i], hi)
                switched[alive_idx[ok.any(axis=1)]] = True
        else:
            post = _ebx_arrays(hist, i, ebx, cache)
            rho_x = post["rho"][alive]
            P1_x = post["P1"][alive]
            hi = _HI_OBF[snap_rho(rho_x), i]
            if kind != "eb_x":
                rho20, _ = _eb20_arrays(hist, i, eb20, cache)
                hi_full = _HI_OBF[snap_rho(rho20[alive]), i][:, None] + np.zeros_like(
                    Ka, dtype=np.int32
                )
                bf = _burst_arrays(hist, i, table, cache)[alive]
                stream_flag = bf.any(axis=1)
                if kind == "eb_x_bg":
                    hi = np.where(bf, hi_full, hi)
                    guarded[alive_idx[stream_flag]] = True
                else:
                    if kind != "eb_x_ba_nf":
                        # 버스트 선행 가드: 스트림에 버스트 의심 지표가 하나라도 있으면 전체 EB 경계
                        hi = np.where(stream_flag[:, None], hi_full, hi)
                        guarded[alive_idx[stream_flag]] = True
                    start = ADAPT_START_LATE if kind == "eb_x_ba6" else ADAPT_START
                    if i >= start:
                        cp = np.take(SP21.cp_table(n), np.clip(Ka, 0, n))
                        ok = (P1_x < ADAPT_P1_LO) & (cp >= ADAPT_CP_LO)
                        if kind != "eb_x_ba_nf":
                            ok = ok & (~bf) & (~stream_flag)[:, None]
                        hi = np.where(ok, _HI_KD15[i], hi)
                        switched[alive_idx[ok.any(axis=1)]] = True
        rej = Ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = alive_idx[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            runs[sel] = n
            Rc[sel] = rj.sum(axis=1)
            Vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)

    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=100.0 * float(switched.mean()),
        guard_stream_pct=100.0 * float(guarded.mean()),
        fwer=100.0 * float((Vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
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


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20·#21 과 같은 식."""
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


# ── 시나리오·스윕 ────────────────────────────────────────────────────────────
def simulate_scenarios(reps: int) -> dict:
    """#18~#21 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(reps: int, hists: dict, eb20: dict, ebx: dict, table: dict):
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(hist, m, null_mask, bad_mask, eb20, ebx, table, cache)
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


def run_drift_sweep(
    reps: int,
    hists_free: tuple,
    eb20: dict,
    ebx: dict,
    table: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BG", "EB_X_BA"),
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
            m: _evaluate(
                hist,
                METHOD_KIND[m] if m != "OBF" else "fixed_obf",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                table,
                cache,
            )
            for m in methods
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
                        switch_pct=rec[m]["switch_stream_pct"],
                    )
                    for m in methods
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BG", "EB_X_BA"),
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
            m: _evaluate(
                hist,
                METHOD_KIND[m] if m != "OBF" else "fixed_obf",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                table,
                cache,
            )
            for m in methods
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
                    for m in methods
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BG", "EB_X_BA"),
) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 %."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, _ = OG.simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: _evaluate(
                hist,
                METHOD_KIND[m] if m != "OBF" else "fixed_obf",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                table,
                cache,
            )
            for m in methods
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"],
                        mean_runs=rec[m]["mean_runs"],
                        switch_pct=rec[m]["switch_stream_pct"],
                    )
                    for m in methods
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


def cross_z2(hist, i: int) -> np.ndarray:
    """지표별 '중앙값 비율 주변' z² (reps, M) — 가장 뜨거운 후보 지표 고르기용."""
    K = hist[i].astype(float)
    n = LOOKS[i]
    kmed = np.median(K, axis=1)
    p = kmed / n
    ok = (p > 0.0) & (p < 1.0)
    pp = np.where(ok, p, 0.01)
    return (K - n * pp[:, None]) ** 2 / (n * pp[:, None] * (1.0 - pp[:, None]))


def evidence_profile(hists: dict, eb20: dict, ebx: dict, table: dict) -> dict:
    """시나리오별 EB-X 진단 — 경계·증거·버스트 의심률(차트·본문용)."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        reps = hist[0].shape[0]
        rows = np.arange(reps)
        rec: dict = {}
        for i in (4, 5, 6, 7):
            n = LOOKS[i]
            p20 = SG20.eb_posterior(hist, i, eb20)
            px = eb_posterior_x(hist, i, ebx)
            bf, pval, T1 = burst_flags(hist, i, table)
            z2 = cross_z2(hist, i)
            top = z2.argmax(axis=1)
            hi_eb = _HI_OBF[snap_rho(p20["rho"]), i]
            hi_x = _HI_OBF[snap_rho(px["rho"]), i]
            hi_x_top = hi_x[rows, top]
            yc_full = np.log(
                np.maximum(SG20.cross_dispersion_trimmed(hist, i, 1), CROSS_FLOOR)
            )
            yt_full, yc_x = raw_log_stats_excl(hist, i)
            rec[str(i)] = dict(
                n=int(n),
                fixed_hi=int(_HI_FIXED[i]),
                hi_eb_med=float(np.median(hi_eb)),
                hi_eb_p10=float(np.percentile(hi_eb, 10)),
                hi_x_med=float(np.median(hi_x)),
                hi_x_top_med=float(np.median(hi_x_top)),
                hi_x_top_p10=float(np.percentile(hi_x_top, 10)),
                rho20_med=float(np.median(p20["rho"])),
                rho_x_med=float(np.median(px["rho"])),
                p1_20_med=float(np.median(p20["P1"])),
                p1_x_med=float(np.median(px["P1"])),
                u_x_top_med=float(np.median(px["u"][rows, top])),
                log_yc_full_med=float(np.median(yc_full)),
                log_yc_x_top_med=float(np.median(yc_x[rows, top])),
                log_yt_med=float(np.median(yt_full[:, 0])),
                burst_flag_cell_pct=100.0 * float(bf.mean()),
                burst_flag_stream_pct=100.0 * float(bf.any(axis=1).mean()),
                t1_med=float(np.median(T1)),
                t1_p90=float(np.percentile(T1, 90)),
                burst_p_med=float(np.median(pval)),
            )
        out[scn] = rec
    return out


def adaptive_profile(hists: dict, eb20: dict, ebx: dict, table: dict) -> dict:
    """시나리오별 버스트 선행 적응 소비 진단 — 열람 5·6·7."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        rec = {}
        for i in (5, 6, 7):
            n = LOOKS[i]
            p20 = SG20.eb_posterior(hist, i, eb20)
            px = eb_posterior_x(hist, i, ebx)
            bf = burst_flags(hist, i, table)[0]
            K = hist[i]
            cp = np.take(SP21.cp_table(n), np.clip(K, 0, n))
            stable = px["P1"] < ADAPT_P1_LO
            prom = cp >= ADAPT_CP_LO
            stream_flag = bf.any(axis=1)
            stream_stable = stable.any(axis=1)
            switch = (
                stream_stable
                & prom.any(axis=1)
                & (~stream_flag)
                & (stable & prom & (~bf)).any(axis=1)
            )
            rec[str(i)] = dict(
                n=int(n),
                p1_x_med=float(np.median(px["P1"])),
                p1_20_med=float(np.median(p20["P1"])),
                stable_pct=100.0 * float(stream_stable.mean()),
                promising_pct=100.0 * float(prom.any(axis=1).mean()),
                burst_stream_pct=100.0 * float(stream_flag.mean()),
                switch_pct=100.0 * float(switch.mean()),
                rho_x_med=float(np.median(px["rho"])),
            )
        out[scn] = rec
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    table = get_burst_table()
    print("  burst null table ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    print("  EB prior (#20) + EB-X prior fitted", flush=True)

    grid, reliability = run_scenarios(reps, hists, eb20, ebx, table)
    drift = run_drift_sweep(reps, hists, eb20, ebx, table)
    burst = run_burst_sweep(reps, eb20, ebx, table)
    ramp = run_ramp_sweep(reps, eb20, ebx, table)
    evid = evidence_profile(hists, eb20, ebx, table)
    adapt = adaptive_profile(hists, eb20, ebx, table)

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
        n_max=N_MAX,
        reps=reps,
        seed_base=SEED_BASE,
        rho_fine=[float(x) for x in RHO_FINE],
        rho_cap=RHO_CAP,
        cross_trim=CROSS_TRIM,
        adapt_start=ADAPT_START,
        adapt_start_late=ADAPT_START_LATE,
        adapt_early_curve=ADAPT_EARLY_CURVE,
        adapt_cp_lo=ADAPT_CP_LO,
        adapt_p1_lo=ADAPT_P1_LO,
        burst_alpha=BURST_ALPHA,
        burst_rounds=BURST_ROUNDS,
        burst_seed=BURST_SEED,
        hi_fixed=list(_HI_FIXED),
        hi_kd15=list(_HI_KD15),
        ebx_prior={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in ebx.items()
        },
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
        evidence_profile=evid,
        adaptive_profile=adapt,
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
            cells.append(f"{m[:9]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<12} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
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
        p.write_text(
            json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
