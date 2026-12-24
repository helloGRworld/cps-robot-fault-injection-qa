"""리드 타임 예산 · 기준선 수명 · 오래된 기준선 폐기 규칙(로봇 QA #26).

25편은 창 길이 W 와 재적합 주기 K 를 쟀고, 같은 편에서 "긴 창·드문 갱신은 기준선이 낡아
드리프트가 오탐으로 샌다", "창이 드리프트를 품으면 분산이 부풀어 마스킹된다"까지 확인했다.
이번 편의 질문은 하나다 — **새 기준선을 잡는 데 걸리는 시간(리드 타임)을 예산으로 치면,
오래된 기준선을 언제 폐기해야 하는가.**

  A. 리드 타임 해부 — 기준선을 교체하려면 창을 W틱 채우고, 후보 기준선을 V틱 홀드아웃으로
     검증해야 한다. 그 리드 타임 L = W + V 동안 옛 기준선을 (a) 유지(HOLD)하면 드리프트에서
     오탐이 터지고, (b) 폐기(EVICT)하면 그동안 눈을 감고(blind), (c) 점진 혼합(SHRINK)하면
     그 중간이다. 같은 리드 타임에서 세 정책의 오탐·검출을 나란히 잰다.

  B. 기준선 수명 — 기존 기준선의 나이 a(틱)에서 보는 마할라노비스 d² 는 평균 드리프트 δ 가
     있으면 비중심 χ²₆(λ = (δa)²·(R⁻¹)에 유효 표본이 만드는 꼬리 λ₀ 를 더한 값)을 따른다.
     틱당 오탐이 예산의 10배(1 %)에 닿는 나이 a*(δ) = sqrt((λ₁ − λ₀)/(δ²·(R⁻¹)₀₀)) 를
     정의하고, 시뮬레이션과 대조한다. 분산 드리프트(스케일 1→1+κa)도 같은 방식으로 본다.

  C. 폐기 규칙 폐루프 — 만료 나이 A 를 넘기면 기준선을 폐기하고 다시 잡는 감시를 4,800틱
     에피소드로 돌린다. 규칙: NEVER(안 갱신) · FIXED_EVICT/HOLD · FIXED_PROACTIVE ·
     ADAPT_EVICT/HOLD/PROACTIVE (드리프트 추정 δ̂ 로 A_t = a*(δ̂) 를 계산, 하한 A_min =
     W/2 + V + L, 상한 A_max). PROACTIVE 는 만료 L틱 전에 미리 창을 채우기 시작해 리드 타임을
     예산 안에 넣는다. 드리프트·분산 드리프트·계단 고장 시나리오에서 틱당 알람, 블라인드
     비율, 승격 횟수, 계단 검출, 지연 후 알람(흡수)을 잰다.

  D. 홀드아웃 검증 V — 후보 창 [t, t+W) 으로 기준선을 잡고 다음 V틱을 홀드아웃으로 남겨
     알람이 h건 이하면 승격한다. 정상(오거절) · 드리프트(오거절 곡선) · 홀드아웃에서 시작한
     계단 고장(거절력) · 창을 채우는 동안 이미 들어와 있던 고장(검증을 통과 → 한계)을 잰다.

모든 스트림은 25편과 같은 6성분 표준화 잔차 [위치 x·y · 속도 x·y · 토크 · 접촉] 의
AR(1) φ=0.3 합성 스트림이고(실기 로봇·GPU 월드모델 측정값 없음), 상관행렬 R·분포 도우미·
AR(1) 생성기는 25편 모듈(calib_budget_attribution)을 그대로 재사용한다.

실행:
    python3 experiments/physical_ai/lead_time_budget.py --json reports/physical-ai-day26/run.json
    python3 experiments/physical_ai/gate26.py --json reports/physical-ai-day26/run.json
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

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.physical_ai import (  # noqa: E402 - sys.dont_write_bytecode 설정 뒤 부트스트랩 임포트
    calib_budget_attribution as D25,
)

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
RINV00 = float(R_INV[0, 0])  # 1.3836 — 위치 x 이동의 마할라노비스 가중
IU = D25.IU

# ═══════════════════════════════════════════════════════════════════════════
# 0. 상수 — 창 W · 검증 V · 리드 타임 L · 만료 나이
# ═══════════════════════════════════════════════════════════════════════════

W0 = 200  # 기준선 창 길이(틱)
V0 = 100  # 홀드아웃 검증 길이(틱)
L0 = W0 + V0  # 리드 타임 = 창 채우기 + 검증 = 300틱

# W=200 창의 Hotelling T² → F(6, W−6) 99.9 % 임계값 (25편 f_theory_q999 ≈ 24.16)
THR = float(D * (W0 - 1) / (W0 - D) * D25.f_quantile(0.999, D, W0 - D))

ALPHA_BUDGET = 0.001  # 틱당 오탐 예산 0.1 %
LAM0 = None  # 유효 영가설 비중심도 — THR 에서 χ²₆(λ₀) 꼬리 = 0.1 %
LAM1 = None  # 틱당 1 %(예산의 10배)에 닿는 비중심도
LAM10 = None  # 틱당 10 %


def nc_chi2_sf(x: float, df: int, lam: float) -> float:
    """비중심 χ²_df(λ) 생존함수 — Poisson 혼합 Σ_k Pois(k; λ/2)·S_{χ²_{df+2k}}(x).

    짝수 자유도 생존함수의 점화식 S_{df+2}(x) = S_{df}(x) + e^{−x/2}(x/2)^{df/2}/(df/2)! 을 써서
    한 번의 루프로 계산한다(df 는 짝수).
    """
    if lam <= 0.0:
        return D25.chi2_even_sf(x, df)
    h = x / 2.0
    half = lam / 2.0
    k0 = df // 2
    p = math.exp(-half)
    t = math.exp(-h)  # e^{−h} h^{j} / j!, j = 0
    s = 0.0
    for j in range(0, k0):
        if j > 0:
            t *= h / j
        s += t
    # j = k0−1 용어는 다음 칸(df+2k0)에서 더한다
    tot = p * s
    kmax = int(half + 12.0 * math.sqrt(half + 1.0) + k0 + 60)
    for k in range(1, kmax):
        p *= half / k
        t *= h / (k0 + k - 1)
        s += t
        tot += p * s
    return tot


def solve_lambda(x: float, df: int, target_sf: float, hi: float = 400.0) -> float:
    """nc_chi2_sf(x, df, λ) = target_sf 인 λ — 생존함수는 λ 에 단조 증가."""
    lo = 0.0
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if nc_chi2_sf(x, df, mid) < target_sf:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


LAM0 = solve_lambda(THR, D, ALPHA_BUDGET)
LAM1 = solve_lambda(THR, D, 0.01)
LAM10 = solve_lambda(THR, D, 0.10)

LAM_SPAN = LAM1 - LAM0  # 1 % 오탐까지 남은 비중심도 여유 ≈ 2.67
C_HOTELLING = 1.25  # 창 추정 공분산(W=200) 보정 — 비중심도 = λ0 + c·(δd)²(R⁻¹)₀₀ (δ 0.002~0.010 적합)
DELTA_COEF = math.sqrt(LAM_SPAN / RINV00)  # a*(δ) = W/2 + (DELTA_COEF/√c)/δ
A_STAR_CONST = DELTA_COEF / math.sqrt(C_HOTELLING)  # 1.241 — 보정한 수명 상수

# 만료 나이 하한 — 승격 직후 기준선 나이는 V + W/2 = 200, 거기에 리드 타임 L 을 더하면
# "다음 교체를 미리 시작할 수 있는" 최소 만료 나이 A_min = W/2 + V + L = 1.5W + 2V = 500
AGE_AT_PROMOTION = V0 + W0 / 2  # 200
A_MIN = int(W0 / 2 + V0 + L0)  # 500
A_MAX = 1500
# A_min 안에 수명이 안 들어오는 드리프트 = DELTA_CRIT — 이보다 빠른 드리프트는 A_min 만으로는 못 버틴다
DELTA_CRIT = A_STAR_CONST / (A_MIN - W0 / 2)  # ≈ 0.0031 σ/틱

# A. 리드 타임 해부
T_RIG = 400  # 트리거 틱 (기준선은 [0, W0) 에서 잡음)
T_A = 1200
N_A = 600
DELTA_A = 0.005  # 리드 타임 해부용 평균 드리프트 (σ/틱)
STEP_OFFSET_A = 50  # 계단 고장을 트리거 + 50 틱(리드 타임 한가운데)에 주입
STEP_AMP = 2.0
W_PRIOR = W0  # SHRINK 혼합의 사전 표본 수

# B. 기준선 수명
DELTAS_B = (0.001, 0.002, 0.003, 0.004, 0.006, 0.008, 0.010)
AGES_B = (100, 150, 200, 300, 400, 500, 600, 800, 1000, 1200, 1400)
AGES_FINE = tuple(range(100, 1451, 25))  # 수명 교차점 보간용 - 나이 25틱 격자
T_B = 1600
N_B = 600
KAPPAS_B = (0.0001, 0.0002, 0.0004)  # 분산 스케일 1 → 1 + κ(t−W) 선형 드리프트

# C. 폐기 규칙 폐루프
T_C = 4800
N_C = 100
STEP_T_C = (2000, 2600)  # 계단 고장 주입 시각 — 에피소드마다 이 구간에서 균일 난수
DRIFT_SCEN_C = (0.002, 0.004)
SCEN_C = ("null", "drift_002", "drift_004", "var_drift", "step", "drift_step")
DELTA_DRIFT_STEP = 0.003
VAR_DRIFT_END = 1.5
POLICIES_C = (
    "NEVER",
    "FIXED_EVICT",
    "FIXED_HOLD",
    "FIXED_PROACTIVE",
    "ADAPT_EVICT",
    "ADAPT_HOLD",
    "ADAPT_PROACTIVE",
)
A_FIXED = 500  # 고정 만료 나이 (A_min 과 같은 값)
DETECT_WIN_C = 200  # 계단 주입 뒤 검출 창(틱)
LATE_WIN_C = (300, 600)  # 계단 주입 뒤 300~600틱 = 승격·흡수 뒤 알람률

# D. 홀드아웃 검증
V_GRID = (25, 50, 100, 200)
H_ALLOW = 1  # 홀드아웃에서 허용하는 알람 수
DELTAS_D = (0.0, 0.002, 0.004, 0.006, 0.008, 0.010)
N_D = 400
T_D = 2 * W0 + max(V_GRID)  # 600


# ═══════════════════════════════════════════════════════════════════════════
# 1. 창 통계 도우미
# ═══════════════════════════════════════════════════════════════════════════


def win_stats(
    cs1: np.ndarray, cs2: np.ndarray, t_end, W: int, idx: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """[t_end−W, t_end) 창의 표본 평균·표본 공분산(ddof=1)의 역행렬 — idx 로 에피소드 부분선택.

    t_end 는 스칼라(전체 에피소드 공통) 또는 idx 와 같은 길이의 배열(에피소드별 끝 틱).
    """
    if idx is None:
        s1 = cs1[:, t_end] - cs1[:, t_end - W]
        q = (cs2[:, t_end] - cs2[:, t_end - W]) / (W - 1)
    else:
        s1 = cs1[idx, t_end] - cs1[idx, t_end - W]
        q = (cs2[idx, t_end] - cs2[idx, t_end - W]) / (W - 1)
    n = s1.shape[0]
    m = s1 / W
    S = np.empty((n, D, D))
    for k, (i, j) in enumerate(zip(*IU)):
        val = q[:, k] - s1[:, i] * s1[:, j] / ((W - 1) * W)
        S[:, i, j] = val
        S[:, j, i] = val
    return m, np.linalg.inv(S)


def mahal(x: np.ndarray, inv: np.ndarray) -> np.ndarray:
    """x (N, D) · inv (N, D, D) → d² (N,)."""
    return np.einsum("ni,nij,nj->n", x, inv, x)


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 A — 리드 타임 해부 (HOLD · EVICT · SHRINK)
# ═══════════════════════════════════════════════════════════════════════════


def _lead_streams(
    scenario: str, rng: np.random.Generator, n: int, T: int
) -> np.ndarray:
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if scenario == "drift":
        dz = np.clip(tt - W0 + 1.0, 0.0, None)
        z[:, :, 0] += DELTA_A * dz[None, :]
    elif scenario == "step":
        z[:, T_RIG + STEP_OFFSET_A :, 0] += STEP_AMP
    elif scenario != "null":
        raise ValueError(scenario)
    return z


def lead_time_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for scen in ("null", "drift", "step"):
        rng = np.random.default_rng(seed + {"null": 0, "drift": 100, "step": 200}[scen])
        z = _lead_streams(scen, rng, N_A, T_A)
        cs1, cs2 = D25.rolling_sums(z)
        m_old, inv_old = win_stats(cs1, cs2, W0, W0)  # 창 [0, W0)
        x_old = z - m_old[:, None, :]
        d2_hold = np.einsum("nti,nij,ntj->nt", x_old, inv_old, x_old)
        al_hold = d2_hold > THR

        lead = slice(T_RIG, T_RIG + L0)
        pre = slice(W0, T_RIG)
        post = slice(T_RIG + L0, T_A)

        rec: dict[str, Any] = {}
        # HOLD — 옛 기준선을 리드 타임 내내 유지
        rec["HOLD"] = {
            "lead_alarm_pct": round(float(al_hold[:, lead].mean() * 100), 4),
            "lead_d2_mean": round(float(d2_hold[:, lead].mean()), 3),
            "pre_alarm_pct": round(float(al_hold[:, pre].mean() * 100), 4),
            "post_alarm_pct": round(float(al_hold[:, post].mean() * 100), 4),
        }

        # EVICT — 트리거에서 옛 기준선 폐기: 리드 타임 동안 기준선 없음(blind)
        blank = np.zeros_like(al_hold)
        rec["EVICT"] = {
            "lead_alarm_pct": 0.0,
            "lead_d2_mean": None,
            "pre_alarm_pct": round(float(al_hold[:, pre].mean() * 100), 4),
            "post_alarm_pct": round(float(al_hold[:, post].mean() * 100), 4),
            "blind_ticks": L0,
        }

        # 승격 뒤 기준선은 세 정책 모두 후보 창 [T_RIG, T_RIG+W0) 에서 잡은 기준선
        m_full, inv_full = win_stats(
            cs1, cs2, T_RIG + W0, W0
        )  # 후보 창 [T_RIG, T_RIG+W0)
        x_new = z[:, T_RIG + L0 :] - m_full[:, None, :]
        d2_post = np.einsum("nti,nij,ntj->nt", x_new, inv_full, x_new)
        al_post = d2_post > THR
        post_alarm = round(float(al_post.mean() * 100), 4)

        # SHRINK — 창이 차오르는 만큼 w = n/(n+W) 로 옛 기준선과 혼합(창이 다 차면 w=0.5)
        al_sh = np.zeros((N_A, T_A), dtype=bool)
        d2_sh = np.zeros((N_A, T_A), dtype=float)
        al_sh[:, :T_RIG] = al_hold[:, :T_RIG]
        # 옛 공분산과 옛 평균은 창 통계에서 되살린다
        s1_old = cs1[:, W0] - cs1[:, 0]
        q_old = (cs2[:, W0] - cs2[:, 0]) / (W0 - 1)
        S_old = np.empty((N_A, D, D))
        for k, (i, j) in enumerate(zip(*IU)):
            val = q_old[:, k] - s1_old[:, i] * s1_old[:, j] / ((W0 - 1) * W0)
            S_old[:, i, j] = val
            S_old[:, j, i] = val
        for s in range(T_RIG, T_RIG + W0):
            n = s - T_RIG
            if n == 0:
                d2_sh[:, s] = d2_hold[:, s]
                al_sh[:, s] = al_hold[:, s]
                continue
            w = n / (n + W_PRIOR)
            m_n = (cs1[:, s] - cs1[:, T_RIG]) / n
            q_n = (cs2[:, s] - cs2[:, T_RIG]) / (n - 1) if n > 1 else None
            if n == 1:
                S_n = S_old.copy()
            else:
                S_n = np.empty((N_A, D, D))
                for k, (i, j) in enumerate(zip(*IU)):
                    val = q_n[:, k] - (cs1[:, s, i] - cs1[:, T_RIG, i]) * (
                        cs1[:, s, j] - cs1[:, T_RIG, j]
                    ) / ((n - 1) * n)
                    S_n[:, i, j] = val
                    S_n[:, j, i] = val
            m_bl = (1 - w) * m_old + w * m_n
            S_bl = (1 - w) * S_old + w * S_n
            inv_bl = np.linalg.inv(S_bl)
            d2t = mahal(z[:, s] - m_bl, inv_bl)
            d2_sh[:, s] = d2t
            al_sh[:, s] = d2t > THR
        for s in range(T_RIG + W0, T_RIG + L0):
            w = W0 / (W0 + W_PRIOR)
            m_bl = (1 - w) * m_old + w * m_full
            S_bl = (1 - w) * S_old + w * _inv_to_cov(inv_full)
            inv_bl = np.linalg.inv(S_bl)
            d2t = mahal(z[:, s] - m_bl, inv_bl)
            d2_sh[:, s] = d2t
            al_sh[:, s] = d2t > THR
        al_sh[:, T_RIG + L0 :] = al_post
        rec["HOLD"]["post_alarm_pct"] = post_alarm
        rec["EVICT"]["post_alarm_pct"] = post_alarm
        rec["SHRINK"] = {
            "lead_alarm_pct": round(float(al_sh[:, lead].mean() * 100), 4),
            "lead_d2_mean": round(float(d2_sh[:, lead].mean()), 3),
            "pre_alarm_pct": round(float(al_sh[:, pre].mean() * 100), 4),
            "post_alarm_pct": round(float(al_sh[:, post].mean() * 100), 4),
        }

        if scen == "step":
            step_t = T_RIG + STEP_OFFSET_A
            win = slice(step_t, T_RIG + L0)
            for pol, al in (("HOLD", al_hold), ("EVICT", blank), ("SHRINK", al_sh)):
                post_step = al[:, win]
                det = post_step.any(axis=1)
                pct = round(float(det.mean() * 100), 2)
                if det.any():
                    delay = np.argmax(post_step[det], axis=1)
                    med = round(float(np.median(delay)), 1)
                else:
                    med = None
                rec[pol]["lead_step_detect_pct"] = pct
                rec[pol]["lead_step_median_delay"] = med
                # 승격 뒤(검증 끝, 후보 기준선 단독) 300틱 알람 = 흡수 여부
                rec[pol]["promoted_alarm_pct"] = round(
                    float(al_post[:, :300].mean() * 100), 4
                )
        out[scen] = rec
    return out


def _inv_to_cov(inv: np.ndarray) -> np.ndarray:
    return np.linalg.inv(inv)


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 B — 기준선 수명 (나이 a 에서의 오탐 · a*(δ))
# ═══════════════════════════════════════════════════════════════════════════


def _cross_age_cummax(fpr: list[float], ages: tuple[int, ...], level: float = 1.0):
    """누적 최댓값(단조 포락선)이 처음 level 을 넘는 나이 — 잡음 급등을 무시한다."""
    env = []
    cur = 0.0
    for v in fpr:
        cur = max(cur, v)
        env.append(cur)
    for i in range(1, len(ages)):
        if env[i - 1] < level <= env[i]:
            f0, f1 = env[i - 1], env[i]
            lo = ages[i - 1] + (level - f0) / max(f1 - f0, 1e-12) * (
                ages[i] - ages[i - 1]
            )
            return round(float(lo), 1)
    return None


def _lifetime_counts(
    kind: str, param: float, sd: int, n_total: int, chunk: int = 500
) -> tuple[np.ndarray, np.ndarray, int]:
    """나이 격자별 알람 건수와 d² 합 — 청크로 생성해 메모리를 잡는다."""
    t_list = np.array([int(a + W0 / 2) for a in AGES_FINE])
    hits = np.zeros(len(AGES_FINE), dtype=int)
    d2sum = np.zeros(len(AGES_FINE), dtype=float)
    n_done = 0
    for ci in range(0, n_total, chunk):
        n = min(chunk, n_total - ci)
        rng = np.random.default_rng(sd + ci * 7)
        z = D25.gen_ar1(rng, n, T_B, PHI)
        dz = np.clip(np.arange(T_B, dtype=float) - W0 + 1.0, 0.0, None)
        if kind == "mean":
            z[:, :, 0] += param * dz[None, :]
        elif kind == "var":
            z = z * (1.0 + param * dz)[None, :, None]
        win = z[:, :W0, :]
        m = win.mean(axis=1)
        c = win - m[:, None, :]
        S = np.einsum("nwi,nwj->nij", c, c) / (W0 - 1)
        inv = np.linalg.inv(S)
        x = z[:, t_list, :] - m[:, None, :]  # (n, na, D)
        d2 = np.einsum("nai,nij,naj->na", x, inv, x)  # (n, na)
        hits += (d2 > THR).sum(axis=0)
        d2sum += d2.sum(axis=0)
        n_done += n
    return hits, d2sum, n_done


def lifetime_experiment(seed: int) -> dict[str, Any]:
    out_mean: dict[str, Any] = {}
    n_total = 6 * N_B  # 청크 6개 × 600 = 3,000 에피소드
    for di, delta in enumerate(DELTAS_B):
        hits, d2sum, nd = _lifetime_counts("mean", delta, seed + di * 100, n_total)
        fpr_sim = [round(float(h / nd * 100), 4) for h in hits]
        fpr_theo = []
        for a in AGES_FINE:
            dd = max(a - W0 / 2, 0)
            lam = LAM0 + C_HOTELLING * (delta * dd) ** 2 * RINV00
            fpr_theo.append(round(float(nc_chi2_sf(THR, D, lam) * 100), 4))
        a1_sim = _cross_age_cummax(fpr_sim, AGES_FINE)
        a1_theo = round(W0 / 2 + A_STAR_CONST / delta, 1)
        sel = [AGES_FINE.index(a) for a in AGES_B]
        out_mean[str(delta)] = {
            "delta": delta,
            "ages_fine": list(AGES_FINE),
            "fpr_sim_fine_pct": fpr_sim,
            "ages": list(AGES_B),
            "fpr_sim_pct": [fpr_sim[i] for i in sel],
            "fpr_theo_pct": [fpr_theo[i] for i in sel],
            "d2_mean_600": round(float(d2sum[AGES_FINE.index(600)] / nd), 3),
            "a_star_theory": a1_theo,
            "a_1pct_sim": a1_sim,
        }
    # 분산 드리프트 — 스케일 1 → 1 + κ(t − W); d² ≈ s²·Q, Q 는 Hotelling T² (k_F·F(6,W−6))
    out_var: dict[str, Any] = {}
    k_f = D * (W0 - 1) / (W0 - D)
    f_hi = D25.f_quantile(0.999, D, W0 - D)
    f_99 = D25.f_quantile(0.99, D, W0 - D)
    s_star = math.sqrt(f_hi / f_99)
    for ki, kappa in enumerate(KAPPAS_B):
        hits, d2sum, nd = _lifetime_counts("var", kappa, seed + 500 + ki * 100, n_total)
        fpr = [round(float(h / nd * 100), 4) for h in hits]
        fpr_theo = []
        for a in AGES_FINE:
            s_a = 1.0 + kappa * max(a - W0 / 2, 0)
            fpr_theo.append(
                round(
                    float((1.0 - D25.f_cdf(THR / (k_f * s_a * s_a), D, W0 - D)) * 100),
                    4,
                )
            )
        a_star_var = round(W0 / 2 + (s_star - 1.0) / kappa, 1)
        a1_sim = _cross_age_cummax(fpr, AGES_FINE)
        sel = [AGES_FINE.index(a) for a in AGES_B]
        out_var[str(kappa)] = {
            "kappa": kappa,
            "ages": list(AGES_B),
            "fpr_sim_pct": [fpr[i] for i in sel],
            "fpr_theo_pct": [fpr_theo[i] for i in sel],
            "s_star": round(s_star, 4),
            "a_star_theory": a_star_var,
            "a_1pct_sim": a1_sim,
        }
    return {
        "mean_drift": out_mean,
        "var_drift": out_var,
        "n_episodes_per_delta": n_total,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 C — 폐기 규칙 폐루프
# ═══════════════════════════════════════════════════════════════════════════


def _closed_stream(
    scen: str, rng: np.random.Generator, n: int, T: int
) -> tuple[np.ndarray, np.ndarray]:
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    step_t = np.full(n, -1, dtype=int)
    if scen in ("drift_002", "drift_004"):
        delta = 0.002 if scen == "drift_002" else 0.004
        z[:, :, 0] += delta * tt[None, :]
    elif scen == "var_drift":
        s = 1.0 + (VAR_DRIFT_END - 1.0) * tt / (T - 1)
        z = z * s[None, :, None]
    elif scen == "step":
        step_t = rng.integers(STEP_T_C[0], STEP_T_C[1], size=n)
        for i in range(n):
            z[i, step_t[i] :, 0] += STEP_AMP
    elif scen == "drift_step":
        z[:, :, 0] += DELTA_DRIFT_STEP * tt[None, :]
        step_t = rng.integers(STEP_T_C[0], STEP_T_C[1], size=n)
        for i in range(n):
            z[i, step_t[i] :, 0] += STEP_AMP
    elif scen != "null":
        raise ValueError(scen)
    return z, step_t


def run_closed_loop(
    z: np.ndarray,
    step_t: np.ndarray,
    policy: str,
    W: int = W0,
    V: int = V0,
    thr: float = THR,
) -> dict[str, Any]:
    """만료 나이 규칙 하나로 창 W·검증 V 감시를 에피소드 배치에 실행한다."""
    N, T, _ = z.shape
    cs1, cs2 = D25.rolling_sums(z)
    L = W + V
    adaptive = policy.startswith("ADAPT")
    never = policy == "NEVER"
    mode = "NEVER" if never else policy.split("_", 1)[1]  # EVICT/HOLD/PROACTIVE

    m_act = np.zeros((N, D))
    inv_act = np.zeros((N, D, D))
    t_est = np.zeros(N, dtype=int)  # 기준선 창의 끝 틱
    active = np.zeros(N, dtype=bool)
    phase = np.zeros(N, dtype=int)  # 0 ACTIVE, 1 COLLECT, 2 VERIFY
    collect_start = np.zeros(N, dtype=int)
    verify_cnt = np.zeros(N, dtype=int)
    cand_m = np.zeros((N, D))
    cand_inv = np.zeros((N, D, D))
    cand_t_est = np.zeros(N, dtype=int)

    # 초기 기준선: 창 [0, W)
    m0, inv0 = win_stats(cs1, cs2, W, W)
    m_act[:] = m0
    inv_act[:] = inv0
    t_est[:] = W
    active[:] = True
    # NEVER 도 기준선을 처음엔 쓴다 (초기 기준선 하나를 영원히)
    phase[:] = 0

    alarms = np.zeros((N, T), dtype=bool)
    active_cnt = 0
    alarm_cnt = 0
    duty_cnt = 0
    age_sum = 0.0
    age_n = 0
    promotions = np.zeros(N, dtype=int)
    evictions = np.zeros(N, dtype=int)
    overstay = 0
    duty_cnt = 0

    for t in range(W, T):
        # ── 1) 현재 기준선으로 d² · 알람
        if active.any():
            x = z[:, t] - m_act
            d2 = np.einsum("ni,nij,nj->n", x, inv_act, x)
            al = active & (d2 > thr)
            alarms[:, t] = al
            active_cnt += int(active.sum())
            alarm_cnt += int(al.sum())
            ages = t - (t_est - W / 2.0)
            age_sum += float(ages[active].sum())
            age_n += int(active.sum())

        # ── 2) 상태 전이
        if never or t < 4 * W:
            continue
        # 적응 만료 나이 A_t (드리프트 추정 δ̂)
        if adaptive:
            m1 = (cs1[:, t] - cs1[:, t - W]) / W
            m2 = (cs1[:, t - 3 * W] - cs1[:, t - 4 * W]) / W
            dm = m1 - m2
            q = np.einsum("ni,ij,nj->n", dm, R_INV, dm)
            dhat = np.sqrt(np.maximum(q, 0.0)) / (3 * W)
            with np.errstate(divide="ignore"):
                a_t = np.where(dhat > 1e-12, W / 2 + A_STAR_CONST / dhat, A_MAX)
            a_t = np.clip(a_t, A_MIN, A_MAX)
        else:
            a_t = np.full(N, float(A_FIXED))

        # ACTIVE → 트리거
        act_mask = phase == 0
        if act_mask.any():
            ages = t - (t_est - W / 2.0)
            if mode == "PROACTIVE":
                trig = act_mask & (ages >= a_t - L)
            else:
                trig = act_mask & (ages >= a_t)
            if trig.any():
                idx = np.where(trig)[0]
                phase[idx] = 1
                collect_start[idx] = t
                if mode == "EVICT":
                    active[idx] = False
                    evictions[idx] += 1
                if mode == "PROACTIVE":
                    evictions[idx] += 1
        # COLLECT → 창이 다 차면 후보 기준선 추정
        col = (phase == 1) & (t >= collect_start + W)
        if col.any():
            idx = np.where(col)[0]
            # 창 [collect_start, collect_start+W) → 끝 틱은 collect_start + W (에피소드별)
            cm, cinv = win_stats(cs1, cs2, collect_start[idx] + W, W, idx)
            cand_m[idx] = cm
            cand_inv[idx] = cinv
            cand_t_est[idx] = collect_start[idx] + W
            phase[idx] = 2
            verify_cnt[idx] = 0
        # VERIFY → V틱 뒤 승격
        ver = phase == 2
        if ver.any():
            verify_cnt[ver] += 1
            prom = ver & (verify_cnt >= V)
            if prom.any():
                idx = np.where(prom)[0]
                m_act[idx] = cand_m[idx]
                inv_act[idx] = cand_inv[idx]
                t_est[idx] = cand_t_est[idx]
                active[idx] = True
                phase[idx] = 0
                promotions[idx] += 1

        # 오버스테이: 활성 기준선 나이가 목표 만료(고정 A 또는 적응 A_t)보다 큰 틱
        if active.any():
            ages = t - (t_est - W / 2.0)
            overstay += int(np.sum(active & (ages > a_t)))

        duty_cnt += int(np.sum((phase == 1) | (phase == 2)))

    # ── 3) 집계
    total = T - W
    res: dict[str, Any] = {
        "policy": policy,
        "alarm_pct": round(alarm_cnt / (N * total) * 100, 4),
        "active_pct": round(active_cnt / (N * total) * 100, 2),
        "active_alarm_pct": round(alarm_cnt / max(active_cnt, 1) * 100, 4),
        "blind_pct": round(100.0 - active_cnt / (N * total) * 100, 2),
        "mean_age": round(age_sum / max(age_n, 1), 1),
        "promotions_per_episode": round(float(promotions.mean()), 2),
        "evictions_per_episode": round(float(evictions.mean()), 2),
        "overstay_pct": round(overstay / max(active_cnt, 1) * 100, 2),
        "duty_pct": round(duty_cnt / (N * total) * 100, 1),
    }
    if step_t[0] >= 0:
        det, delays = 0, []
        late_alarm, late_ticks = 0, 0
        for i in range(N):
            ts = int(step_t[i])
            w0, w1 = ts, min(ts + DETECT_WIN_C, T)
            hit = np.where(alarms[i, w0:w1])[0]
            if hit.size:
                det += 1
                delays.append(int(hit[0]))
            l0, l1 = ts + LATE_WIN_C[0], min(ts + LATE_WIN_C[1], T)
            late_alarm += int(alarms[i, l0:l1].sum())
            late_ticks += l1 - l0
        res["detect_200_pct"] = round(det / N * 100, 2)
        res["median_delay"] = round(float(np.median(delays)), 1) if delays else None
        res["late_alarm_pct"] = round(late_alarm / max(late_ticks, 1) * 100, 4)
    return res


def eviction_experiment(seed: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(SCEN_C):
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t = _closed_stream(scen, rng, N_C, T_C)
        for policy in POLICIES_C:
            r = run_closed_loop(z, step_t, policy)
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(SCEN_C),
        "policies": list(POLICIES_C),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 5. 실험 D — 홀드아웃 검증 V
# ═══════════════════════════════════════════════════════════════════════════


def holdout_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def run_case(kind: str, delta: float, sd: int) -> dict[str, Any]:
        rng = np.random.default_rng(sd)
        z = D25.gen_ar1(rng, N_D, T_D, PHI)
        tt = np.arange(T_D, dtype=float)
        if kind == "drift":
            z[:, :, 0] += delta * tt[None, :]
        elif kind == "step_holdout":
            z[:, 2 * W0 :, 0] += STEP_AMP  # 홀드아웃 첫 틱(2W)부터 계단
        elif kind == "step_window":
            z[:, W0:, 0] += STEP_AMP  # 후보 창 첫 틱(W)부터 계단 → 창 자체 오염
        cs1, cs2 = D25.rolling_sums(z)
        m, inv = win_stats(cs1, cs2, 2 * W0, W0)  # 후보 창 [W0, 2W0)
        d2 = np.empty((N_D, T_D - 2 * W0))
        for j, t in enumerate(range(2 * W0, T_D)):
            d2[:, j] = mahal(z[:, t] - m, inv)
        al = (d2 > THR).astype(int)
        cum = np.cumsum(al, axis=1)
        rec: dict[str, Any] = {}
        for V in V_GRID:
            c = cum[:, V - 1]
            rec[str(V)] = {
                "refuse_h1_pct": round(float((c > H_ALLOW).mean() * 100), 2),
                "refuse_h0_pct": round(float((c > 0).mean() * 100), 2),
                "mean_alarms": round(float(c.mean()), 2),
            }
        return rec

    sd0 = seed
    out["null"] = run_case("null", 0.0, sd0)
    out["step_holdout"] = run_case("step_holdout", 0.0, sd0 + 1)
    out["step_window"] = run_case("step_window", 0.0, sd0 + 2)
    drift: dict[str, Any] = {}
    for i, delta in enumerate(DELTAS_D):
        if delta == 0.0:
            continue
        drift[str(delta)] = run_case("drift", delta, sd0 + 10 + i)
    out["drift"] = drift
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 6. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 261001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(D25.R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())

    lt = lead_time_experiment(seed + 100)
    lf = lifetime_experiment(seed + 200)
    ev = eviction_experiment(seed + 300)
    ho = holdout_experiment(seed + 400)

    rng_d = np.random.default_rng(seed + 13)
    zd = D25.gen_ar1(rng_d, 16, 120, PHI)
    fp = {
        "d2_mean_16x120": round(float(D25.d2_with_true_cov(zd).mean()), 6),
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
            "lead_time": seed + 100,
            "lifetime": seed + 200,
            "eviction": seed + 300,
            "holdout": seed + 400,
        },
        "constants": {
            "D": D,
            "phi": PHI,
            "W": W0,
            "V": V0,
            "L": L0,
            "thr_w200": round(THR, 4),
            "lam0": round(LAM0, 4),  # type: ignore[arg-type]
            "lam1": round(LAM1, 4),  # type: ignore[arg-type]
            "lam10": round(LAM10, 4),  # type: ignore[arg-type]
            "delta_coef": round(DELTA_COEF, 4),
            "a_star_const": round(A_STAR_CONST, 4),
            "c_hotelling": C_HOTELLING,
            "age_at_promotion": AGE_AT_PROMOTION,
            "a_min": A_MIN,
            "a_max": A_MAX,
            "a_fixed": A_FIXED,
            "delta_crit": round(DELTA_CRIT, 5),
            "rinv00": round(RINV00, 4),
            "alpha_budget": ALPHA_BUDGET,
            "h_allow": H_ALLOW,
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "N_A": N_A,
                "T_A": T_A,
                "N_B": N_B,
                "T_B": T_B,
                "N_C": N_C,
                "T_C": T_C,
                "N_D": N_D,
                "T_D": T_D,
                "n_policies": len(POLICIES_C),
                "n_scenarios": len(SCEN_C),
            },
        },
        "samples": {
            "lead_time": 3 * N_A * (T_A - W0),
            "lifetime": (len(DELTAS_B) + len(KAPPAS_B)) * 6 * N_B * len(AGES_FINE),
            "eviction_ticks": len(POLICIES_C) * len(SCEN_C) * N_C * (T_C - W0),
            "holdout": (3 + len(DELTAS_D) - 1) * N_D * max(V_GRID),
        },
        "determinism": fp,
        "lead_time": lt,
        "lifetime": lf,
        "eviction": ev,
        "holdout": ho,
        "runtime_s": round(runtime, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=261001)
    args = ap.parse_args()
    res = run_all(args.seed)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    c = res["constants"]
    print(f"runtime {res['runtime_s']} s -> {out}")
    print(
        f"thr(W=200) {c['thr_w200']} · lam0 {c['lam0']} · lam1 {c['lam1']} · delta_coef {c['delta_coef']} · a_min {c['a_min']} · delta_crit {c['delta_crit']}"
    )
    for scen, rec in res["lead_time"].items():
        print(
            scen,
            {
                k: (
                    v.get("lead_alarm_pct"),
                    v.get("lead_d2_mean"),
                    v.get("lead_step_detect_pct"),
                )
                for k, v in rec.items()
            },
        )
    for d, v in res["lifetime"]["mean_drift"].items():
        print(
            "delta",
            d,
            "a*_theo",
            v["a_star_theory"],
            "sim1%",
            v["a_1pct_sim"],
            "fpr600",
            v["fpr_sim_pct"][AGES_B.index(600)],
            "theo600",
            v["fpr_theo_pct"][AGES_B.index(600)],
        )
    for k, v in res["lifetime"]["var_drift"].items():
        print("kappa", k, "a*_theo", v["a_star_theory"], "sim1%", v["a_1pct_sim"])
    print(
        "holdout null/step",
        {
            k: {
                kk: res["holdout"][k][kk]["refuse_h1_pct"]
                for kk in ("25", "50", "100", "200")
            }
            for k in ("null", "step_holdout", "step_window")
        },
    )
    print(
        "holdout drift V=100",
        {k: v["100"]["refuse_h1_pct"] for k, v in res["holdout"]["drift"].items()},
    )
    for r in res["eviction"]["rows"]:
        print(
            f"{r['scenario']:<11} {r['policy']:<17} alarm {r['alarm_pct']:6.3f} act {r['active_pct']:5.1f} blind {r['blind_pct']:5.1f} prom {r['promotions_per_episode']:4.1f} age {r['mean_age']:6.1f} det {r.get('detect_200_pct', '-')} late {r.get('late_alarm_pct', '-')}"
        )


if __name__ == "__main__":
    main()
