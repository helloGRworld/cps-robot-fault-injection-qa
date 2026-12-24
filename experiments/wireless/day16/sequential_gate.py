"""무선 FW QA #16 — 윌슨 게이트의 다중 열람 보정: 순차 검정(SPRT·mSPRT)과
그룹 순차(alpha spending) 릴리스 게이트.

무선 FW QA #14의 윌슨 게이트는 고정 표본(189런)에서 95 % 윌슨 구간이 기준 θ=2.0 %
아래면 PROVEN, 위면 REFUTED로 판정했다. 현업 CI는 결과를 중간에 들여다보며 조기
종료(Peeking / Optional Stopping)하고 싶어진다. 같은 고정 표본 윌슨 구간을 배치마다
다시 보면(무보정 Peeking) 제1종 오류 α가 폭발한다. 이 모듈은 같은 8개 배치 열람
(10·20·40·80·120·189·380·765)에서

  ① FIXED   고정 n=189 윌슨, 단일 열람 — #14의 증명선(20.3분)
  ② NAIVE   무보정 중간 열람 — 배치마다 같은 95 % 윌슨 CI
  ③ OBF     Lan-DeMets O'Brien-Fleming alpha spending 그룹 순차(정확 이항 경계)
  ④ POCOCK  Lan-DeMets Pocock alpha spending 그룹 순차(정확 이항 경계)
  ⑤ SPRT    Wald SPRT (H0 p=0.5 % vs H1 p=2.0 %, α=β=1 %)
  ⑥ ALWAYS  Beta-mixture e-value (mSPRT) — Beta(1/2,1/2)를 θ 양쪽으로 자른 대안 위의
             E-value. Ville 부등식으로 "언제 열람해도" α 이하.

를 정확 이항 DP(몬테카를로 아님)로 평가해 제1종 오류(오탐)·검출력·미결률·평균 런 수를
비교한다. 기계 한 번은 #13 벤치 런 6.4447초다(릴레이 1.5 + 부팅 0.8947 + 사전확인 0.05
+ 검사 4.0초). 765런 = 82.2분.

    python3 experiments/wireless/day16/sequential_gate.py \
        --json reports/wireless-day16/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
from pathlib import Path
from statistics import NormalDist

import numpy as np
from numpy.polynomial.legendre import leggauss

# ── #13 벤치 런과 이번 편의 기준 ─────────────────────────────────────────────
RUN_S = 6.4447  # 1.5 relay + 0.8947 boot + 0.05 precheck + 4.0 test
THETA_OK = 2.0  # 합격 기준: 런당 실패율 ≤ 2.0 %
Z95 = 1.96  # #14 윌슨 95 % 구간
ALPHA_SIDE = 0.025  # 95 % 양쪽 구간 = 한쪽 꼬리 2.5 %
Z_ALPHA = NormalDist().inv_cdf(1.0 - ALPHA_SIDE)  # 1.95996…

# 배치 열람 시점 — 브리프의 10·20·40·80·120·189에 #14 계단의 765를 잇는 380을 더해 8개
LOOKS = (10, 20, 40, 80, 120, 189, 380, 765)
BATCH6 = (10, 20, 40, 80, 120, 189)  # 브리프가 든 189런 창의 6개 배치
N_MAX = LOOKS[-1]  # 765런 = 82.2분
FIXED_N = 189  # #14의 "θ=2 %를 0실패로 증명" 표본 수 = 20.3분
FIXED765 = (765,)  # 같은 765런 예산의 고정 표본 단일 열람(절감 비교 기준)

# SPRT 설계: H0 건강(p=0.5 %) vs H1 불량 경계(p=2.0 %)
SPRT_P_GOOD = 0.005
SPRT_P_BAD = 0.020
SPRT_ALPHA = 0.01  # P(REFUTED | p=0.5 %) — 오탐 예산
SPRT_BETA = 0.01  # P(PROVEN | p=2.0 %) — 미탐 예산

# Always-valid(Beta-mixture e-value): H0 p=θ 대비, 대안 Beta(1/2,1/2)를
#   θ 아래(증명 쪽)와 θ 위(반박 쪽)로 자른 두 E-process.  Ville: P(∃n 열람: e_n ≥ 1/α) ≤ α.
AV_THRESHOLD = 1.0 / ALPHA_SIDE  # 40
AV_NODES = 256  # Gauss-Legendre 노드 수 (p=θ·sin²t 치환)

PROVEN = "PROVEN"
REFUTED = "REFUTED"
UNDECIDED = "UNDECIDED"

# ── 일곱 빌드 시나리오 ───────────────────────────────────────────────────────
SCENARIOS = {
    "S0": dict(label="정상 p 0.1 %", p=0.001, expected="healthy"),
    "S1": dict(label="정상 p 0.5 %", p=0.005, expected="healthy"),
    "S2": dict(label="경계 p 2.0 %", p=0.020, expected="boundary"),
    "S3": dict(label="간헐 버그 p 5 %", p=0.050, expected="bad"),
    "S4": dict(label="간헐 버그 p 10 %", p=0.100, expected="bad"),
    "S5": dict(label="확실 불량 p 70 %", p=0.700, expected="bad"),
    "S6": dict(label="확실 불량 p 100 %", p=1.000, expected="bad"),
}
SCENARIO_ORDER = list(SCENARIOS)

METHODS = ("FIXED", "NAIVE", "OBF", "POCOCK", "SPRT", "ALWAYS")
METHOD_LABELS = {
    "FIXED": "고정 n=189 윌슨 (단일 열람)",
    "NAIVE": "무보정 중간 열람 (배치 8회)",
    "OBF": "O'Brien-Fleming alpha spending",
    "POCOCK": "Pocock alpha spending",
    "SPRT": "Wald SPRT (0.5 % vs 2.0 %)",
    "ALWAYS": "Beta-mixture e-value (always-valid)",
}

# ── 이항 pmf (lgamma 표) ─────────────────────────────────────────────────────
_MAXN = max(max(LOOKS), FIXED_N, 2000)
_LOGFACT = np.array([math.lgamma(i + 1.0) for i in range(_MAXN + 1)], dtype=float)


def binom_pmf(n: int, p: float) -> np.ndarray:
    """이항 pmf, 길이 n+1.  p=0/1도 정확히 처리."""
    if p <= 0.0:
        out = np.zeros(n + 1)
        out[0] = 1.0
        return out
    if p >= 1.0:
        out = np.zeros(n + 1)
        out[n] = 1.0
        return out
    k = np.arange(n + 1, dtype=float)
    lf = _LOGFACT
    logpmf = lf[n] - lf[: n + 1] - lf[n - np.arange(n + 1)]
    logpmf = logpmf + k * math.log(p) + (n - k) * math.log1p(-p)
    pmf = np.exp(logpmf)
    return pmf / pmf.sum()


# ── 윌슨 95 % 구간 (#14 그대로) ──────────────────────────────────────────────
def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (100.0 * max(0.0, centre - half), 100.0 * min(1.0, centre + half))


def wilson_vec(k, n, z: float = Z95):
    k = np.asarray(k, dtype=float)
    n = np.asarray(n, dtype=float)
    p = np.where(n > 0, k / np.maximum(n, 1.0), 0.0)
    denom = 1.0 + z * z / np.maximum(n, 1.0)
    centre = (p + z * z / (2.0 * np.maximum(n, 1.0))) / denom
    half = (
        z
        * np.sqrt(
            p * (1.0 - p) / np.maximum(n, 1.0) + z * z / (4.0 * np.maximum(n, 1.0) ** 2)
        )
    ) / denom
    lo = 100.0 * np.maximum(0.0, centre - half)
    hi = 100.0 * np.minimum(1.0, centre + half)
    both_zero = n <= 0
    return np.where(both_zero, 0.0, lo), np.where(both_zero, 100.0, hi)


# ── 정확 이항 DP 엔진 ────────────────────────────────────────────────────────
def run_dp(looks, decide, p: float) -> dict:
    """``decide(i, n, ks) -> (proven_mask, refuted_mask)`` 를 정확 이항 DP로 평가.

    반환: proven·refuted·undecided(%), mean_runs, mean_min, stops(n→%).
    """
    dist = np.array([1.0])  # 아직 결정되지 않은 궤적의 k 분포
    n_prev = 0
    proven = refuted = 0.0
    runs = 0.0
    stops: dict[int, float] = {}
    for i, n in enumerate(looks):
        d = n - n_prev
        dist = np.convolve(dist, binom_pmf(d, p))
        ks = np.arange(n + 1)
        pv, rf = decide(i, n, ks)
        mp = float(dist[pv].sum())
        mr = float(dist[rf].sum())
        proven += mp
        refuted += mr
        runs += n * (mp + mr)
        stops[int(n)] = stops.get(int(n), 0.0) + mp + mr
        dist = dist * (~(pv | rf))
        n_prev = n
    und = float(dist.sum())
    runs += looks[-1] * und
    return dict(
        proven=100.0 * proven,
        refuted=100.0 * refuted,
        undecided=100.0 * und,
        mean_runs=float(runs),
        mean_min=float(runs) * RUN_S / 60.0,
        stops={k: 100.0 * v for k, v in stops.items()},
    )


# ── ① 고정 n=189 윌슨 단일 열람 ─────────────────────────────────────────────
def decide_fixed_wilson(theta: float = THETA_OK, z: float = Z95):
    def decide(i, n, ks):
        lo, hi = wilson_vec(ks, n, z)
        pv = hi <= theta
        rf = (lo > theta) & (~pv)
        return pv, rf

    return decide


# ── ② 무보정 중간 열람 (같은 고정 표본 95 % 윌슨 CI) ────────────────────────
def decide_naive(theta: float = THETA_OK, z: float = Z95):
    def decide(i, n, ks):
        lo, hi = wilson_vec(ks, n, z)
        pv = hi <= theta
        rf = (lo > theta) & (~pv)
        return pv, rf

    return decide


# ── ③ 그룹 순차: Lan-DeMets alpha spending, 정확 이항 경계 ──────────────────
def spending_cum(spend: str, t: float, alpha: float = ALPHA_SIDE) -> float:
    """한쪽 꼬리 누적 alpha 소비량 (t = 정보 비율 n/N)."""
    if t <= 0.0:
        return 0.0
    t = min(t, 1.0)
    if spend == "obf":  # Lan-DeMets O'Brien-Fleming-like (one-sided)
        return 1.0 - NormalDist().cdf(Z_ALPHA / math.sqrt(t))
    if spend == "pocock":  # Lan-DeMets Pocock-like
        return alpha * math.log(1.0 + (math.e - 1.0) * t)
    raise ValueError(spend)


def group_sequential_boundaries(
    looks, spend: str, theta: float = THETA_OK, alpha: float = ALPHA_SIDE
):
    """H0: p=θ 에서 누적 소비량(≤)을 지키는 정확 이항 카운트 경계.

    반환: (los, his, spent) — look i 에서 k ≤ los[i] → PROVEN, k ≥ his[i] → REFUTED.
    look 마다 누적 소비량이 α*(t_i)를 넘지 않도록 하는 가장 공격적인 정수 경계를
    고른다(이산 경계 때문에 실제 소비량은 명목보다 작거나 같다).
    """
    th = theta / 100.0
    dist = np.array([1.0])
    n_prev = 0
    los, his, spent = [], [], []
    cum_hi = cum_lo = 0.0
    for i, n in enumerate(looks):
        t = n / looks[-1]
        target = spending_cum(spend, t, alpha)
        dist = np.convolve(dist, binom_pmf(n - n_prev, th))
        tail = np.cumsum(dist[::-1])[::-1]  # P(K_n ≥ k, 생존)
        pref = np.cumsum(dist)  # P(K_n ≤ k, 생존)
        cand_hi = np.where(cum_hi + tail <= target + 1e-15)[0]
        hi = int(cand_hi[0]) if len(cand_hi) else n + 1
        cand_lo = np.where(cum_lo + pref <= target + 1e-15)[0]
        lo = int(cand_lo[-1]) if len(cand_lo) else -1
        los.append(lo)
        his.append(hi)
        if hi <= n:
            cum_hi += float(tail[hi])
        if lo >= 0:
            cum_lo += float(pref[lo])
        spent.append((100.0 * cum_lo, 100.0 * cum_hi, 100.0 * target))
        mask = np.ones(n + 1, dtype=bool)
        if lo >= 0:
            mask[: lo + 1] = False
        if hi <= n:
            mask[hi:] = False
        dist = dist * mask
        n_prev = n
    return los, his, spent


def decide_bounds(los, his):
    def decide(i, n, ks):
        pv = ks <= los[i]
        rf = ks >= his[i]
        return pv, rf

    return decide


# ── ④ Wald SPRT ──────────────────────────────────────────────────────────────
def sprt_logs(
    p_good: float = SPRT_P_GOOD,
    p_bad: float = SPRT_P_BAD,
    alpha: float = SPRT_ALPHA,
    beta: float = SPRT_BETA,
):
    """(log A, log B, log(p_bad/p_good), log((1-p_bad)/(1-p_good)))."""
    log_a = math.log((1.0 - beta) / alpha)  # LLR ≥ log A → REFUTED
    log_b = math.log(beta / (1.0 - alpha))  # LLR ≤ log B → PROVEN
    return (
        log_a,
        log_b,
        math.log(p_bad / p_good),
        math.log((1.0 - p_bad) / (1.0 - p_good)),
    )


def decide_sprt(
    p_good: float = SPRT_P_GOOD,
    p_bad: float = SPRT_P_BAD,
    alpha: float = SPRT_ALPHA,
    beta: float = SPRT_BETA,
):
    log_a, log_b, ln_r, ln_1r = sprt_logs(p_good, p_bad, alpha, beta)

    def decide(i, n, ks):
        llr = ks * ln_r + (n - ks) * ln_1r
        pv = llr <= log_b
        rf = (llr >= log_a) & (~pv)
        return pv, rf

    return decide


# ── ⑤ Always-valid: Beta-mixture e-value (mSPRT) ─────────────────────────────
# 대안 Beta(1/2,1/2) 밀도 [p(1-p)]^-1/2 를 p=θ·sin²t (증명 쪽) 와
# p=1-(1-θ)sin²t (반박 쪽) 로 치환하면 끝점 특이점이 사라져 GL 구적이 정확하다.
_GL_X, _GL_W = leggauss(AV_NODES)
_GL_T = (math.pi / 2.0) * (_GL_X + 1.0) / 2.0  # [0, π/2] 노드
_GL_WT = _GL_W * (math.pi / 4.0)


def _av_z(theta: float, side: str) -> float:
    th = theta / 100.0
    if side == "good":
        integ = (
            2.0 * math.sqrt(th) * np.cos(_GL_T) / np.sqrt(1.0 - th * np.sin(_GL_T) ** 2)
        )
    else:
        integ = (
            2.0
            * math.sqrt(1.0 - th)
            * np.cos(_GL_T)
            / np.sqrt(1.0 - (1.0 - th) * np.sin(_GL_T) ** 2)
        )
    return float(np.sum(_GL_WT * integ))


def _av_log_marginal(n: int, ks: np.ndarray, theta: float, side: str) -> np.ndarray:
    """log ∫ p^k (1-p)^{n-k} · Beta(1/2,1/2) 제한 밀도 dp  (side: good/bad)."""
    th = theta / 100.0
    ks_row = np.asarray(ks, dtype=float)[None, :]
    s2 = (np.sin(_GL_T) ** 2)[:, None]
    if side == "good":
        p = th * s2
        base = 2.0 * math.sqrt(th) * np.cos(_GL_T)[:, None] / np.sqrt(1.0 - p)
    else:
        u = (1.0 - th) * s2
        p = 1.0 - u
        base = 2.0 * math.sqrt(1.0 - th) * np.cos(_GL_T)[:, None] / np.sqrt(1.0 - u)
    lg = ks_row * np.log(p) + (n - ks_row - 0.5) * np.log(1.0 - p)
    mx = lg.max(axis=0)
    val = mx + np.log(np.sum(_GL_WT[:, None] * base * np.exp(lg - mx), axis=0))
    return val - math.log(_av_z(theta, side))


def beta_mixture_log_e(looks, theta: float = THETA_OK, side: str = "good") -> list:
    """H0: p=θ 대비 Beta(1/2,1/2)-mixture 대안의 로그 E-value. look i, k=0..n_i."""
    th = theta / 100.0
    out = []
    for n in looks:
        ks = np.arange(n + 1, dtype=float)
        lm = _av_log_marginal(n, ks, theta, side)
        null = ks * math.log(th) + (n - ks) * math.log1p(-th)
        out.append(lm - null)
    return out


def decide_always(looks=LOOKS, theta: float = THETA_OK, alpha: float = ALPHA_SIDE):
    log_e_good = beta_mixture_log_e(looks, theta, "good")
    log_e_bad = beta_mixture_log_e(looks, theta, "bad")
    thr = math.log(1.0 / alpha)

    def decide(i, n, ks):
        pv = log_e_good[i] >= thr
        rf = (log_e_bad[i] >= thr) & (~pv)
        return pv, rf

    return decide


# ── 정책 묶음 ────────────────────────────────────────────────────────────────
def build_policies(looks=LOOKS):
    pol = {}
    pol["FIXED"] = dict(
        looks=(FIXED_N,),
        decide=decide_fixed_wilson(),
        meta=dict(kind="fixed", n=FIXED_N, z=Z95, theta=THETA_OK),
    )
    pol["NAIVE"] = dict(
        looks=looks,
        decide=decide_naive(),
        meta=dict(kind="naive", looks=list(looks), z=Z95, theta=THETA_OK),
    )
    for name, spend in (("OBF", "obf"), ("POCOCK", "pocock")):
        los, his, spent = group_sequential_boundaries(looks, spend)
        pol[name] = dict(
            looks=looks,
            decide=decide_bounds(los, his),
            meta=dict(
                kind="group_sequential",
                spend=spend,
                alpha_side=ALPHA_SIDE,
                looks=list(looks),
                lo=los,
                hi=his,
                spent=[[round(a, 4), round(b, 4), round(c, 4)] for a, b, c in spent],
            ),
        )
    pol["SPRT"] = dict(
        looks=looks,
        decide=decide_sprt(),
        meta=dict(
            kind="sprt",
            p_good=SPRT_P_GOOD,
            p_bad=SPRT_P_BAD,
            alpha=SPRT_ALPHA,
            beta=SPRT_BETA,
            looks=list(looks),
            logs=[round(x, 4) for x in sprt_logs()],
        ),
    )
    pol["ALWAYS"] = dict(
        looks=looks,
        decide=decide_always(looks),
        meta=dict(
            kind="always_valid",
            alpha_side=ALPHA_SIDE,
            threshold=AV_THRESHOLD,
            prior="Beta(1/2,1/2) on [0,θ] / [θ,1]",
            nodes=AV_NODES,
            looks=list(looks),
        ),
    )
    return pol


def evaluate_scenario(policies, scn: str) -> dict:
    p = SCENARIOS[scn]["p"]
    out = dict(
        scn=scn,
        label=SCENARIOS[scn]["label"],
        p=p,
        p_pct=100.0 * p,
        expected=SCENARIOS[scn]["expected"],
        methods={},
    )
    for m in METHODS:
        pol = policies[m]
        out["methods"][m] = run_dp(pol["looks"], pol["decide"], p)
    return out


def run(extra_sweeps: bool = True) -> dict:
    policies = build_policies()
    scn = {s: evaluate_scenario(policies, s) for s in SCENARIO_ORDER}
    fixed765 = {
        s: run_dp(FIXED765, decide_fixed_wilson(), SCENARIOS[s]["p"])
        for s in SCENARIO_ORDER
    }
    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    rep = dict(
        run_s=RUN_S,
        theta_ok=THETA_OK,
        z95=Z95,
        alpha_side=ALPHA_SIDE,
        looks=list(LOOKS),
        batch6=list(BATCH6),
        n_max=N_MAX,
        fixed_n=FIXED_N,
        scenarios=scn,
        fixed765=fixed765,
        policies={m: policies[m]["meta"] for m in METHODS},
        env=env,
    )
    if extra_sweeps:
        rep["sweeps"] = dict(
            peeking_cumulative=peeking_cumulative(),
            peeking_dense=peeking_dense(),
            window189=window189(policies),
            dense189=dense189(),
            p=p_sweep(policies),
        )
    return rep


# ── 스윕 1: 열람 횟수에 따른 α 폭발 (무보정 윌슨 CI, 최대 189런) ───────────
def peeking_cumulative(ps=(0.02, 0.005, 0.001)) -> dict:
    """브리프의 배치(10·20·40·80·120·189)를 하나씩 더하며 오탐률이 어떻게 오르나."""
    scheds = [
        ("1회 (189)", (189,)),
        ("+10", (10, 189)),
        ("+20", (10, 20, 189)),
        ("+40", (10, 20, 40, 189)),
        ("+80", (10, 20, 40, 80, 189)),
        ("+120 (배치 6)", BATCH6),
        ("+380 (배치 7)", (10, 20, 40, 80, 120, 189, 380)),
        ("+765 (배치 8)", LOOKS),
    ]
    out = {}
    for p in ps:
        rows = []
        for tag, looks in scheds:
            r = run_dp(looks, decide_naive(), p)
            rows.append(
                dict(
                    tag=tag,
                    n_looks=len(looks),
                    looks=list(looks),
                    proven=r["proven"],
                    refuted=r["refuted"],
                    undecided=r["undecided"],
                    mean_runs=r["mean_runs"],
                    mean_min=r["mean_min"],
                )
            )
        out[f"{100 * p:g}"] = rows
    return out


def peeking_dense(ps=(0.02, 0.005, 0.001)) -> dict:
    """189런 안에서 더 촘촘히 열람하면(매 8·4·2·1런) α는 어디까지 가나."""
    n_max = 189
    scheds = [
        ("1회", (189,)),
        ("2회 (95·189)", (95, 189)),
        ("6회 (배치 6)", BATCH6),
        ("12회 (약 16런)", tuple(sorted(set(list(range(16, 189, 16)) + [189])))),
        ("24회 (약 8런)", tuple(sorted(set(list(range(8, 189, 8)) + [189])))),
        ("48회 (약 4런)", tuple(sorted(set(list(range(4, 189, 4)) + [189])))),
        ("95회 (매 2런)", tuple(sorted(set(list(range(2, 189, 2)) + [189])))),
        ("189회 (매 런)", tuple(range(1, 190))),
    ]
    out = {}
    for p in ps:
        rows = []
        for tag, looks in scheds:
            r = run_dp(looks, decide_naive(), p)
            rows.append(
                dict(
                    tag=tag,
                    n_looks=len(looks),
                    looks=list(looks),
                    proven=r["proven"],
                    refuted=r["refuted"],
                    undecided=r["undecided"],
                    mean_runs=r["mean_runs"],
                    mean_min=r["mean_min"],
                )
            )
        out[f"{100 * p:g}"] = rows
    return out


def _by_method(policies):
    """방법 × 시나리오 결과 묶음."""
    out = {}
    for m in METHODS:
        pol = policies[m]
        out[m] = {
            s: run_dp(pol["looks"], pol["decide"], SCENARIOS[s]["p"])
            for s in SCENARIO_ORDER
        }
    return out


def window189(policies) -> dict:
    """브리프의 189런 창(배치 6개)에서 모든 방법을 다시 채점 — 20.3분 예산."""
    pol189 = build_policies(BATCH6)
    out = _by_method(pol189)
    out["meta"] = {
        m: pol189[m]["meta"]
        for m in METHODS
        if pol189[m]["meta"]["kind"] == "group_sequential"
    }
    return out


def dense189() -> dict:
    """같은 189런을 매 런 열람(189회)할 때 모든 방법 — α 통제의 극한 비교."""
    looks = tuple(range(1, 190))
    pol = build_policies(looks)
    out = _by_method(pol)
    out["meta"] = {
        m: pol[m]["meta"]
        for m in METHODS
        if pol[m]["meta"]["kind"] == "group_sequential"
    }
    return out


# ── 스윕 2: 실제 p 를 쓸어 가며 각 정책의 세 확률과 평균 런 ─────────────────
def p_sweep(
    policies,
    ps=(
        0.05,
        0.1,
        0.2,
        0.5,
        1.0,
        2.0,
        3.0,
        5.0,
        8.0,
        10.0,
        20.0,
        35.0,
        50.0,
        70.0,
        85.0,
        100.0,
    ),
) -> list:
    out = []
    for pp in ps:
        p = pp / 100.0
        row = dict(p_pct=pp, methods={})
        for m in METHODS:
            r = run_dp(policies[m]["looks"], policies[m]["decide"], p)
            row["methods"][m] = dict(
                proven=r["proven"],
                refuted=r["refuted"],
                undecided=r["undecided"],
                mean_runs=r["mean_runs"],
                mean_min=r["mean_min"],
            )
        out.append(row)
    return out


def _summary(rep: dict) -> None:
    print("scn   p%   " + "".join(f"{m:>29}" for m in METHODS))
    for s in SCENARIO_ORDER:
        m = rep["scenarios"][s]
        cells = []
        for name in METHODS:
            r = m["methods"][name]
            cells.append(
                f"P{r['proven']:5.1f} R{r['refuted']:5.1f} U{r['undecided']:5.1f} "
                f"{r['mean_runs']:6.1f}r"
            )
        print(f"{s:<4} {m['p_pct']:>5.1f} " + " ".join(cells))
    print("\nFIXED765 (single look at 765):")
    for s in SCENARIO_ORDER:
        r = rep["fixed765"][s]
        print(
            f"  {s} P{r['proven']:5.1f} R{r['refuted']:5.1f} U{r['undecided']:5.1f} {r['mean_runs']:6.1f}r"
        )
    print("\npeeking cumulative @ p=2%:")
    for row in rep["sweeps"]["peeking_cumulative"]["2"]:
        print(
            f"  {row['tag']:<14} looks={row['n_looks']:>2}  P {row['proven']:5.1f}  R {row['refuted']:5.1f}"
            f"  U {row['undecided']:5.1f}  mean {row['mean_runs']:6.1f}r"
        )
    print("\npeeking dense @ p=2%:")
    for row in rep["sweeps"]["peeking_dense"]["2"]:
        print(
            f"  {row['tag']:<14} looks={row['n_looks']:>3}  P {row['proven']:5.1f}  R {row['refuted']:5.1f}"
            f"  U {row['undecided']:5.1f}  mean {row['mean_runs']:6.1f}r"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--no-sweeps", action="store_true")
    args = ap.parse_args()
    rep = run(extra_sweeps=not args.no_sweeps)
    _summary(rep)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
