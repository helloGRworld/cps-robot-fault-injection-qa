"""온라인 잔차 공분산 재추정 · 자기상관(AR(1)) 보정 게이트 (로봇 QA #24).

23편은 실험실에서 잡은 명목 캘리브레이션(평균·공분산·임계값)을 그대로 현장에 들고 가
잔차의 마할라노비스 d² 를 CHI2·EWMA·CUSUM 으로 감시했다. 하지만 실제 현장에서는
(1) **라벨 없는 정상 구간**의 잔차 공분산이 실험실과 다르고(스케일·상관 구조 변화),
(2) 잔차 시계열이 시간 방향으로 **자기상관**을 가진 경우가 많다. 이 둘은 게이트를
조용히 망가뜨린다 — ① 오탐률이 예산(0.1 %/틱)을 크게 넘고, ② 라벨 없는 구간을 그대로
학습에 쓰면 섞여 있는 이상 샘플이 공분산을 부풀려 **마스킹**(탐지력 상실)을 만든다.

이 모듈은 4성분 잔차(위치 2 · 속도 2)의 합성 스트림으로 다음을 잰다.

  A. 온라인 공분산 재추정 (계열 S: 스케일 1.0→2.0 · 계열 C: 상관 시어 0→1.5)
     - 실험실 고정 Σ_lab(I) + 고정 임계값 χ²₄ 상위 0.1 % (18.4668) → 오탐률 폭발
     - EWMA 공분산 S_t = (1−β)S_{t−1} + β r_t r_tᵀ (β=0.02, 역행렬은 Sherman-Morrison)
       → 수렴 후 d² 는 다시 χ²₄ 가 된다
     - 임계값 재적합: 최근 W=200틱 d² 중앙값 / χ²₄ 중앙값(3.3567) 비율로 임계값을 스케일
       → 추정기 잡음까지 흡수해 0.1 %/틱으로 복귀
     - 행렬식 추정 없이 W=200 롤링 중앙값(체크포인트 5틱 간격)으로만 재적합한다.

  B. 오염 민감도 — 라벨 없는 학습 구간(600틱)에 이상 버스트(4σ, 길이 5틱)가 섞일 때
     - ε = 0·1·2·5·10 % 오염 → EWMA 는 공분산을 부풀려 임계값이 커지고 이후 고장을 놓친다
     - **게이트 업데이트**: 현재 d² ≤ χ²₄ 상위 0.1 % 인 샘플만 공분산에 반영(자기 게이트)
     - 학습 종료 시점(틱 600)의 S 를 얼려 이후 200틱에서 오탐·분산 고장(×1.6)·
       평균 이동(2σ) 탐지를 비교한다.

  C. 자기상관 AR(1) φ = 0 → 0.9 의 명목 오탐
     - z_t = φ z_{t−1} + sqrt(1−φ²) ε_t (한계 공분산은 모든 φ 에서 I — 분포는 그대로)
     - φ=0 캘리브레이션 임계값(에피소드당 최대 통계량 99 % 분위)을 φ>0 스트림에 그대로 쓴다
     - CHI2(순간)·EWMA(λ 0.2)·CUSUM(k = μ+0.5σ) 의 에피소드 오탐률과 틱 초과율
     - **프리화이트닝**: 접두 200틱에서 φ̂ 를 추정해 e_t = (z_t − φ̂ z_{t−1})/sqrt(1−φ̂²) 로
       필터링하면 i.i.d. 로 돌아온다 — 같은 임계값으로 오탐률이 명목으로 복귀하는지 확인

  D. 자기상관 φ 에서의 탐지 지연 — 프리화이트닝의 대가
     - 고장 3종(틱 300 주입): 평균 이동(px +2σ) · 분산 확대(×1.6) · 점진 확대(×1→×1.6/150틱)
     - RAW(φ=0 임계값) · WHITE(접두 φ̂ 프리화이트닝) · RAW_CAL(같은 φ 의 정상 스트림으로
       임계값을 다시 잡은 최선의 원신호) 세 처리 × 3검출기 × 4 φ

모든 잔차는 고정 시드의 결정론적 AR(1) 합성 스트림이고(실기 로봇·GPU 월드모델 측정값 없음),
4성분은 실험실 백색화 좌표(z = Σ_lab^{-1/2} r)다. 물리 단위 기준 실험실 잔차 표준편차는
위치 0.7 mm · 속도 7 mm/s, 성분 간 상관(위치x-속도x 0.5 등)은 C_lab 에 담겨 있다.

실행:
    python3 experiments/physical_ai/online_residual_calib.py --json reports/physical-ai-day24/run.json
    python3 experiments/physical_ai/gate24.py --json reports/physical-ai-day24/run.json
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

D = 4  # 잔차 성분: 위치 x·y · 속도 x·y (실험실 백색화 좌표)
SIG_P = 0.0007  # m  — 실험실 위치 잔차 표준편차 (0.7 mm)
SIG_V = 0.0070  # m/s — 실험실 속도 잔차 표준편차 (7 mm/s)
C_LAB = np.array(
    [  # 실험실 잔차 상관행렬 (고유값 0.35·0.65·1.05·1.95 — 양정치)
        [1.00, 0.30, 0.50, 0.15],
        [0.30, 1.00, 0.15, 0.50],
        [0.50, 0.15, 1.00, 0.30],
        [0.15, 0.50, 0.30, 1.00],
    ]
)
D_LAB = np.diag([SIG_P, SIG_P, SIG_V, SIG_V])
SIGMA_LAB = D_LAB @ C_LAB @ D_LAB

CHI2_Q999 = 18.46683  # χ²₄ 상위 0.1 % 분위 (0.1 %/틱 오탐 예산)
CHI2_MEDIAN = 3.356694  # χ²₄ 중앙값
CHI2_MEAN = 4.0
CHI2_SD = math.sqrt(8.0)

ALPHA_TICK = 0.001  # 틱당 오탐 예산 (임계값 18.4668)
EPISODE_BUDGET = 0.01  # 에피소드당 오탐 예산 1 % (분위수 임계값)
EWMA_LAMBDA = 0.2  # d² EWMA 가중치 (23편과 동일)
CUSUM_K_SIGMA = 0.5  # CUSUM k = μ + 0.5σ = 5.4142
CUSUM_K = CHI2_MEAN + CUSUM_K_SIGMA * CHI2_SD

# A. 온라인 공분산
BETA = 0.02  # EWMA 공분산 새 샘플 가중치 (기억 ≈ 50틱)
T_A = 800  # 에피소드 길이(틱)
BURN_A = 300  # 평가 시작(틱) — 추정기 워밍업 300틱
N_A = 2000  # 설정당 스트림 수
PHI_A = 0.3  # A·B 계열의 자기상관
REFIT_W = 200  # 임계값 재적합 창(틱)
REFIT_STEP = 5  # 재적합 체크포인트 간격(틱)
SCALE_PARAMS = (1.0, 1.25, 1.5, 2.0)
SHEAR_PARAMS = (0.5, 1.0, 1.5)
CONFIGS: tuple[tuple[str, str, float], ...] = (
    ("S0", "scale", 1.0),
    ("S1", "scale", 1.25),
    ("S2", "scale", 1.5),
    ("S3", "scale", 2.0),
    ("C1", "shear", 0.5),
    ("C2", "shear", 1.0),
    ("C3", "shear", 1.5),
)

# B. 오염
CONTAM_LEARN = 600  # 학습 구간(틱)
CONTAM_EVAL = 200  # 얼린 뒤 평가 구간(틱)
CONTAM_BURST_LEN = 5  # 버스트 길이(틱)
CONTAM_AMP = 4.0  # 버스트 진폭 (잔차 ×4)
CONTAM_LEVELS = (0.0, 0.01, 0.02, 0.05, 0.10)
CONTAM_CONFIG = ("S2", "scale", 1.5)
N_B = 2000
FAULT_VAR_SCALE = 1.6  # 평가 구간 분산 고장 (잔차 ×1.6)
FAULT_MEAN_STEP = 2.0  # 평가 구간 평균 이동 (px +2σ)

# C. 자기상관 명목 오탐
T_C = 600
N_C_CAL = 3000  # φ=0 캘리브레이션 스트림 (임계값)
N_C = 2000  # φ 별 평가 스트림
PHI_SWEEP = (0.0, 0.2, 0.4, 0.6, 0.75, 0.9)
PREFIX = 200  # φ̂ 추정 접두 길이(틱)
PHI_CLIP = 0.95
PREFIX_LENS = (100, 200, 400, 600)  # φ̂ 추정 접두 길이 스윕 (φ=0.6·0.9)
PHI_PREFIX_SWEEP = (0.6, 0.9)

# D. 자기상관 탐지 지연
T_ON = 300  # 고장 주입 틱 (T_C 의 절반)
N_D = 1500  # φ·고장당 스트림 수
N_D_NULL = 2000  # RAW_CAL 임계값용 정상 스트림
N_D_NULL_TEST = 1000  # RAW_CAL 오탐 확인용 정상 스트림
PHI_D = (0.0, 0.3, 0.6, 0.9)
FAULTS_D = ("mean_step", "var_scale", "var_drift")
DRIFT_TICKS = 150

SEED_A = 241001
SEED_B = 242001
SEED_C = 243001
SEED_D = 244001
SEED_D_NULL = 244501

DETECTORS = ("CHI2", "EWMA", "CUSUM")


# ═══════════════════════════════════════════════════════════════════════════
# 1. 스트림 생성·불일치 행렬·검출기
# ═══════════════════════════════════════════════════════════════════════════


def gen_ar1(rng: np.random.Generator, n: int, T: int, phi: float) -> np.ndarray:
    """(N,T,4) 단위 AR(1) 스트림 — 성분별 한계 분산 1, 시간 상관 φ^k."""
    if phi == 0.0:
        return rng.standard_normal((n, T, D))
    z = np.empty((n, T, D), dtype=float)
    z[:, 0, :] = rng.standard_normal((n, D))
    s = math.sqrt(max(1.0 - phi * phi, 0.0))
    eps = rng.standard_normal((n, T - 1, D))
    for t in range(1, T):
        z[:, t, :] = phi * z[:, t - 1, :] + s * eps[:, t - 1, :]
    return z


def mismatch_matrix(family: str, param: float) -> np.ndarray:
    """실험실 백색화 좌표의 현장 불일치 행렬 A — 현장 Cov(z) = A Aᵀ.

    scale: z = g·z' (모든 성분 스케일 g).
    shear: z_vx = c·z'_px + z'_vx, z_vy = c·z'_py + z'_vy (위치-속도 상관이 실제로는 더 강함).
    """
    if family == "scale":
        return float(param) * np.eye(D)
    if family == "shear":
        c = float(param)
        A = np.eye(D)
        A[2, 0] = c
        A[3, 1] = c
        return A
    raise ValueError(family)


def apply_mismatch(z: np.ndarray, A: np.ndarray) -> np.ndarray:
    """(N,T,4) → z @ Aᵀ."""
    return np.einsum("ij,ntj->nti", A, z)


def online_ewma_cov(
    z: np.ndarray,
    beta: float = BETA,
    gate_thr: float | None = None,
) -> dict[str, np.ndarray]:
    """EWMA 공분산 온라인 추정 + 인과적 마할라노비스 d².

    S_0 = I (실험실 공분산). 틱마다
      1) 현재 S_{t−1} 의 역행렬로 d²_t = z_tᵀ S_{t−1}^{-1} z_t  (자기 자신은 아직 안 봄)
      2) S_t = (1−β) S_{t−1} + β z_t z_tᵀ  — Sherman-Morrison 으로 역행렬만 갱신
         gate_thr 가 주어지면 d²_t ≤ gate_thr 인 샘플만 반영한다(자기 게이트).
    """
    N, T, d = z.shape
    a = 1.0 - beta
    S_inv = np.broadcast_to(np.eye(d), (N, d, d)).copy()
    d2 = np.empty((N, T), dtype=float)
    tr = np.empty((N, T), dtype=float)
    tr_now = np.full(N, float(d), dtype=float)
    for t in range(T):
        r = z[:, t, :]
        Sr = np.einsum("nij,nj->ni", S_inv, r)
        q = (r * Sr).sum(axis=1)
        d2[:, t] = q
        if gate_thr is None:
            upd = np.ones(N, dtype=bool)
        else:
            upd = q <= gate_thr
        coef = np.where(upd, beta / a, 0.0)
        denom = 1.0 + coef * q
        outer = Sr[:, :, None] * Sr[:, None, :]
        S_inv = (S_inv - (coef / denom)[:, None, None] * outer) / np.where(upd, a, 1.0)[
            :, None, None
        ]
        r2 = (r * r).sum(axis=1)
        tr_now = np.where(upd, a * tr_now + beta * r2, tr_now)
        tr[:, t] = tr_now
    return {"d2": d2, "tr": tr, "S_inv": S_inv}


def series_from_d2(d2: np.ndarray) -> dict[str, np.ndarray]:
    """(N,T) d² → 검출기 3종 통계량 (N,T)."""
    out: dict[str, np.ndarray] = {"CHI2": d2}
    e = np.empty_like(d2)
    state = np.full(d2.shape[0], CHI2_MEAN, dtype=float)
    for t in range(d2.shape[1]):
        state = EWMA_LAMBDA * d2[:, t] + (1.0 - EWMA_LAMBDA) * state
        e[:, t] = state
    out["EWMA"] = e
    c = np.empty_like(d2)
    state = np.zeros(d2.shape[0], dtype=float)
    for t in range(d2.shape[1]):
        state = np.maximum(0.0, state + d2[:, t] - CUSUM_K)
        c[:, t] = state
    out["CUSUM"] = c
    return out


def episode_thresholds(
    d2_cal: np.ndarray, budget: float = EPISODE_BUDGET
) -> dict[str, float]:
    """φ=0 캘리브레이션 스트림의 에피소드 최대 통계량 (1−budget) 분위수."""
    ser = series_from_d2(d2_cal)
    return {
        k: float(np.quantile(v.max(axis=1), 1.0 - budget, method="linear"))
        for k, v in ser.items()
    }


def first_alarm(series: np.ndarray, thr: float) -> np.ndarray:
    """(N,T) → 각 스트림 첫 초과 인덱스 (없으면 −1)."""
    hit = series > thr
    any_hit = hit.any(axis=1)
    idx = hit.argmax(axis=1).astype(float)
    idx[~any_hit] = -1.0
    return idx


def estimate_phi(z: np.ndarray, prefix: int = PREFIX) -> np.ndarray:
    """접두 prefix 틱에서 스트림별 AR(1) 계수 φ̂ (성분 풀링 lag-1 자기상관)."""
    p = z[:, :prefix, :]
    num = (p[:, 1:, :] * p[:, :-1, :]).sum(axis=(1, 2))
    den = (p[:, :-1, :] ** 2).sum(axis=(1, 2))
    rho = num / np.maximum(den, 1e-12)
    return np.clip(rho, -PHI_CLIP, PHI_CLIP)


def prewhiten(z: np.ndarray, phi_hat: np.ndarray) -> np.ndarray:
    """e_t = (z_t − φ̂ z_{t−1})/sqrt(1−φ̂²) — i.i.d. 단위 정규로 되돌린다."""
    e = np.empty_like(z)
    e[:, 0, :] = z[:, 0, :]
    scale = np.sqrt(np.maximum(1.0 - phi_hat**2, 1e-12))
    e[:, 1:, :] = (z[:, 1:, :] - phi_hat[:, None, None] * z[:, :-1, :]) / scale[
        :, None, None
    ]
    return e


def d2_of(z: np.ndarray) -> np.ndarray:
    return (z**2).sum(axis=2)


def _f(v: float, nd: int = 3) -> float:
    return float(round(float(v), nd))


# ═══════════════════════════════════════════════════════════════════════════
# 2. A. 온라인 공분산 재추정 — 불일치 계열별 오탐률
# ═══════════════════════════════════════════════════════════════════════════


def _refit_thresholds(
    d2: np.ndarray, start: int, step: int, w: int
) -> tuple[np.ndarray, int]:
    """체크포인트별 재적합 임계값과 초과 카운트 — thr = χ²₄상위0.1% × median(창)/median(χ²₄)."""
    hits = 0
    total = 0
    thr_last = np.full(d2.shape[0], CHI2_Q999, dtype=float)
    for t in range(start, d2.shape[1], step):
        med = np.median(d2[:, t - w : t], axis=1)
        thr = CHI2_Q999 * med / CHI2_MEDIAN
        hits += int((d2[:, t] > thr).sum())
        total += d2.shape[0]
        thr_last = thr
    return thr_last, hits, total


def run_online_cov(seed: int = SEED_A) -> dict[str, Any]:
    rng_common = SEED_A
    out: dict[str, Any] = {}
    for ci, (cid, family, param) in enumerate(CONFIGS):
        A = mismatch_matrix(family, param)
        cov_field = A @ A.T
        trace_field = float(np.trace(cov_field))
        rng = np.random.default_rng(seed + ci * 13)
        z = apply_mismatch(gen_ar1(rng, N_A, T_A, PHI_A), A)
        d2_fixed = d2_of(z)
        fixed_fpr = float((d2_fixed[:, BURN_A:] > CHI2_Q999).mean() * 100.0)
        fixed_mean = float(d2_fixed[:, BURN_A:].mean())

        oc = online_ewma_cov(z, BETA)
        d2_on = oc["d2"]
        tr = oc["tr"]
        ewma_fpr = float((d2_on[:, BURN_A:] > CHI2_Q999).mean() * 100.0)
        ewma_mean = float(d2_on[:, BURN_A:].mean())
        thr_last, hits, total = _refit_thresholds(d2_on, BURN_A, REFIT_STEP, REFIT_W)
        refit_fpr = float(hits / total * 100.0)
        trace_ratio = {
            str(t): _f(float(tr[:, t - 1].mean()) / trace_field, 3)
            for t in (100, 300, 600, 800)
        }
        out[cid] = {
            "label": f"{'스케일' if family == 'scale' else '상관'} {param:g}",
            "family": family,
            "param": float(param),
            "trace_field": _f(trace_field, 2),
            "eig_field": [_f(x, 3) for x in np.linalg.eigvalsh(cov_field)],
            "fixed_fpr_pct": _f(fixed_fpr, 3),
            "fixed_d2_mean": _f(fixed_mean, 2),
            "ewma_fpr_pct": _f(ewma_fpr, 3),
            "ewma_d2_mean": _f(ewma_mean, 2),
            "refit_fpr_pct": _f(refit_fpr, 3),
            "refit_thr_ratio": _f(float(thr_last.mean()) / CHI2_Q999, 3),
            "trace_ratio": trace_ratio,
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. B. 오염 민감도 — 라벨 없는 학습 구간에 이상 버스트가 섞일 때
# ═══════════════════════════════════════════════════════════════════════════


def _detect_frozen(
    z_eval: np.ndarray, S_inv: np.ndarray, thr: np.ndarray
) -> dict[str, float]:
    """얼린 S_inv·thr 로 평가 구간 (N,200) 을 채점."""
    d2 = np.einsum("nti,nij,ntj->nt", z_eval, S_inv, z_eval)
    hit = d2 > thr[:, None]
    any_hit = hit.any(axis=1)
    first = hit.argmax(axis=1).astype(float)
    delay = np.where(any_hit, first, float(z_eval.shape[1]))
    return {
        "fpr_pct": float(hit.mean() * 100.0),
        "d2_mean": float(d2.mean()),
        "det_pct": float(any_hit.mean() * 100.0),
        "delay": float(delay.mean()),
    }


def run_contamination(seed: int = SEED_B) -> dict[str, Any]:
    cid, family, param = CONTAM_CONFIG
    A = mismatch_matrix(family, param)
    trace_field = float(np.trace(A @ A.T))
    out: dict[str, Any] = {
        "config": cid,
        "label": f"스케일 {param:g}",
        "trace_field": _f(trace_field, 2),
        "learn_ticks": CONTAM_LEARN,
        "eval_ticks": CONTAM_EVAL,
        "burst_len": CONTAM_BURST_LEN,
        "burst_amp": CONTAM_AMP,
        "beta": BETA,
        "var_scale": FAULT_VAR_SCALE,
        "mean_step": FAULT_MEAN_STEP,
    }
    levels: dict[str, Any] = {}
    for ei, eps in enumerate(CONTAM_LEVELS):
        rng = np.random.default_rng(seed + ei * 31)
        z = apply_mismatch(gen_ar1(rng, N_B, CONTAM_LEARN + CONTAM_EVAL, PHI_A), A)

        # 버스트 오염 — 학습 구간에만. 시작 확률 = eps / 길이 (기대 점유율 ≈ eps)
        p_start = eps / CONTAM_BURST_LEN
        starts = rng.random((N_B, CONTAM_LEARN + CONTAM_EVAL)) < p_start
        mask = starts.copy()
        for k in range(1, CONTAM_BURST_LEN):
            mask[:, k:] |= starts[:, :-k]
        mask[:, CONTAM_LEARN:] = False
        z = z.copy()
        z[mask] *= CONTAM_AMP
        realized = float(mask[:, :CONTAM_LEARN].mean() * 100.0)

        z_learn = z[:, :CONTAM_LEARN]
        z_eval = z[:, CONTAM_LEARN:]
        z_eval_var = z_eval * FAULT_VAR_SCALE
        z_eval_mean = z_eval.copy()
        z_eval_mean[:, :, 0] += FAULT_MEAN_STEP

        row: dict[str, Any] = {"realized_pct": _f(realized, 2)}
        for variant, gate in (("RAW", None), ("GATED", CHI2_Q999)):
            oc = online_ewma_cov(z_learn, BETA, gate_thr=gate)
            d2_learn = oc["d2"]
            S_inv = oc["S_inv"]
            tr_end = float(oc["tr"][:, -1].mean())
            med = np.median(d2_learn[:, -REFIT_W:], axis=1)
            thr = CHI2_Q999 * med / CHI2_MEDIAN
            base = _detect_frozen(z_eval, S_inv, thr)
            rv = _detect_frozen(z_eval_var, S_inv, thr)
            rm = _detect_frozen(z_eval_mean, S_inv, thr)
            row[variant] = {
                "trace_ratio": _f(tr_end / trace_field, 3),
                "thr_ratio": _f(float(thr.mean()) / CHI2_Q999, 3),
                "post_fpr_pct": _f(base["fpr_pct"], 2),
                "post_d2_mean": _f(base["d2_mean"], 2),
                "var_det_pct": _f(rv["det_pct"], 1),
                "var_delay": _f(rv["delay"], 1),
                "mean_det_pct": _f(rm["det_pct"], 1),
                "mean_delay": _f(rm["delay"], 1),
            }
        levels[f"{eps:.3f}"] = row
    out["levels"] = levels
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 4. C. 자기상관 φ 의 명목 오탐 — RAW vs 프리화이트닝
# ═══════════════════════════════════════════════════════════════════════════


def run_autocorr_fpr(seed: int = SEED_C) -> dict[str, Any]:
    # φ=0 캘리브레이션 (i.i.d.) — 3검출기 에피소드 최대 통계량의 99 % 분위
    rng_cal = np.random.default_rng(seed)
    d2_cal = d2_of(gen_ar1(rng_cal, N_C_CAL, T_C, 0.0))
    thr = episode_thresholds(d2_cal)
    rows: dict[str, Any] = {}
    for pi, phi in enumerate(PHI_SWEEP):
        rng = np.random.default_rng(seed + 100 + pi * 17)
        z = gen_ar1(rng, N_C, T_C, phi)
        d2_raw = d2_of(z)
        ser_raw = series_from_d2(d2_raw)
        phi_hat = estimate_phi(z, PREFIX)
        e = prewhiten(z, phi_hat)
        d2_white = d2_of(e)
        ser_white = series_from_d2(d2_white)
        row: dict[str, Any] = {
            "phi_hat_mean": _f(float(phi_hat.mean()), 3),
            "phi_hat_sd": _f(float(phi_hat.std()), 3),
        }
        for treatment, ser, d2 in (
            ("RAW", ser_raw, d2_raw),
            ("WHITE", ser_white, d2_white),
        ):
            tr: dict[str, Any] = {}
            for det in DETECTORS:
                idx = first_alarm(ser[det], thr[det])
                tr[det] = {
                    "episode_fpr_pct": _f(float((idx >= 0).mean() * 100.0), 2),
                    # 틱당 α=0.1 % 임계(18.4668) 초과율 — 한계분포가 φ 와 무관함을 본다
                    "tick_q999_pct": _f(float((d2 > CHI2_Q999).mean() * 100.0), 4),
                }
            row[treatment] = tr
        # 프리화이트닝 후 잔여 자기상관 (접두 밖 전체 틱, 성분 풀링 lag-1)
        num = (e[:, 1:, :] * e[:, :-1, :]).sum(axis=(1, 2))
        den = (e[:, :-1, :] ** 2).sum(axis=(1, 2))
        row["white_lag1"] = _f(float((num / np.maximum(den, 1e-12)).mean()), 3)
        row["raw_lag1"] = _f(
            float(
                (
                    (z[:, 1:, :] * z[:, :-1, :]).sum(axis=(1, 2))
                    / np.maximum((z[:, :-1, :] ** 2).sum(axis=(1, 2)), 1e-12)
                ).mean()
            ),
            3,
        )
        rows[f"{phi:.2f}"] = row

    # 접두 길이 스윕 — φ̂ 추정오차가 남기고 가는 오탐 꼬리
    pref_sweep: dict[str, Any] = {}
    for pi, phi in enumerate(PHI_PREFIX_SWEEP):
        rng = np.random.default_rng(seed + 300 + pi * 19)
        z = gen_ar1(rng, N_C, T_C, phi)
        per_len: dict[str, Any] = {}
        for pl in PREFIX_LENS:
            ph = estimate_phi(z, pl)
            e = prewhiten(z, ph)
            d2e = d2_of(e)
            ser = series_from_d2(d2e)
            per_len[str(pl)] = {
                "phi_hat_sd": _f(float(ph.std()), 4),
                "episode_fpr_pct": {
                    det: _f(
                        float((first_alarm(ser[det], thr[det]) >= 0).mean() * 100.0), 2
                    )
                    for det in DETECTORS
                },
            }
        pref_sweep[f"{phi:.1f}"] = per_len

    return {
        "T": T_C,
        "n_cal": N_C_CAL,
        "n": N_C,
        "prefix": PREFIX,
        "ewma_lambda": EWMA_LAMBDA,
        "cusum_k": _f(CUSUM_K, 4),
        "thresholds": {k: _f(v, 3) for k, v in thr.items()},
        "rows": rows,
        "prefix_sweep": pref_sweep,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 5. D. 자기상관 φ 의 탐지 지연 — RAW · WHITE · RAW_CAL
# ═══════════════════════════════════════════════════════════════════════════


def apply_fault(z: np.ndarray, fault: str) -> np.ndarray:
    """틱 T_ON 부터 고장을 주입한 스트림 사본."""
    zf = z.copy()
    if fault == "mean_step":
        zf[:, T_ON:, 0] += FAULT_MEAN_STEP
    elif fault == "var_scale":
        zf[:, T_ON:, :] *= FAULT_VAR_SCALE
    elif fault == "var_drift":
        tt = np.arange(z.shape[1], dtype=float) - T_ON
        w = np.clip(tt / DRIFT_TICKS, 0.0, 1.0)
        mult = 1.0 + (FAULT_VAR_SCALE - 1.0) * w
        zf = zf * mult[None, :, None]
    else:
        raise ValueError(fault)
    return zf


def _delay_table(ser: dict[str, np.ndarray], thr: dict[str, float]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for det in DETECTORS:
        idx = first_alarm(ser[det], thr[det])
        post = idx >= T_ON
        pre = (idx >= 0) & (idx < T_ON)
        delay = np.where(post, idx - T_ON, float(T_C - T_ON))
        out[det] = {
            "det_pct": _f(float(post.mean() * 100.0), 1),
            "delay": _f(float(delay.mean()), 1),
            "pre_alarm_pct": _f(float(pre.mean() * 100.0), 1),
            "alarm_any_pct": _f(float((idx >= 0).mean() * 100.0), 1),
        }
    return out


def run_autocorr_delay(
    seed: int = SEED_D, thr_cal: dict[str, float] | None = None
) -> dict[str, Any]:
    if thr_cal is None:
        rng_cal = np.random.default_rng(SEED_C)
        d2_cal = d2_of(gen_ar1(rng_cal, N_C_CAL, T_C, 0.0))
        thr_cal = episode_thresholds(d2_cal)

    out: dict[str, Any] = {
        "T": T_C,
        "t_on": T_ON,
        "n": N_D,
        "mean_step": FAULT_MEAN_STEP,
        "var_scale": FAULT_VAR_SCALE,
        "drift_ticks": DRIFT_TICKS,
        "thresholds_cal": {k: _f(v, 3) for k, v in thr_cal.items()},
        "raw_cal_thresholds": {},
        "raw_cal_fpr": {},
        "rows": {},
    }
    for pi, phi in enumerate(PHI_D):
        # RAW_CAL — 같은 φ 의 정상 스트림으로 임계값을 다시 잡는다(φ 를 안다고 가정한 최선)
        rng_null = np.random.default_rng(seed + 900 + pi * 7)
        d2_null = d2_of(gen_ar1(rng_null, N_D_NULL, T_C, phi))
        thr_rc = episode_thresholds(d2_null)
        out["raw_cal_thresholds"][f"{phi:.1f}"] = {
            k: _f(v, 3) for k, v in thr_rc.items()
        }
        # RAW_CAL 오탐 확인 (독립 정상 스트림)
        rng_nt = np.random.default_rng(seed + 950 + pi * 7)
        ser_nt = series_from_d2(d2_of(gen_ar1(rng_nt, N_D_NULL_TEST, T_C, phi)))
        out["raw_cal_fpr"][f"{phi:.1f}"] = {
            det: _f(
                float((first_alarm(ser_nt[det], thr_rc[det]) >= 0).mean() * 100.0), 2
            )
            for det in DETECTORS
        }

        rng = np.random.default_rng(seed + 100 + pi * 23)
        z0 = gen_ar1(rng, N_D, T_C, phi)
        row: dict[str, Any] = {}
        for fault in FAULTS_D:
            zf = apply_fault(z0, fault)
            phi_hat = estimate_phi(
                z0, PREFIX
            )  # 접두 200틱은 고장 전(틱 300 전) — 인과적
            ser_raw = series_from_d2(d2_of(zf))
            ser_white = series_from_d2(d2_of(prewhiten(zf, phi_hat)))
            row[fault] = {
                "RAW": _delay_table(ser_raw, thr_cal),
                "WHITE": _delay_table(ser_white, thr_cal),
                "RAW_CAL": _delay_table(ser_raw, thr_rc),
            }
        out["rows"][f"{phi:.1f}"] = row
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 6. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run(
    seed_a: int = SEED_A,
    seed_b: int = SEED_B,
    seed_c: int = SEED_C,
    seed_d: int = SEED_D,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    env = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "cpu": os.cpu_count(),
    }

    # ── 설정 자체 점검 (기록용) ─────────────────────────────────────────────
    rng = np.random.default_rng(seed_a + 7)
    z0 = gen_ar1(rng, 4000, 600, 0.6)
    lag1 = float(((z0[:, 1:, :] * z0[:, :-1, :]).sum() / (z0[:, :-1, :] ** 2).sum()))
    lag2 = float(((z0[:, 2:, :] * z0[:, :-2, :]).sum() / (z0[:, :-2, :] ** 2).sum()))
    setup = {
        "lab_sd_mm": [SIG_P * 1000.0, SIG_P * 1000.0, SIG_V * 1000.0, SIG_V * 1000.0],
        "c_lab_eig": [_f(x, 3) for x in np.linalg.eigvalsh(C_LAB)],
        "ar1_check": {
            "phi": 0.6,
            "n": 4000,
            "T": 600,
            "lag1": _f(lag1, 3),
            "lag2": _f(lag2, 3),
            "theory_lag1": 0.6,
            "theory_lag2": 0.36,
        },
        "chi2_q999": CHI2_Q999,
        "chi2_median": CHI2_MEDIAN,
        "cusum_k": _f(CUSUM_K, 4),
    }

    t1 = time.perf_counter()
    online_cov = run_online_cov(seed_a)
    t2 = time.perf_counter()
    contamination = run_contamination(seed_b)
    t3 = time.perf_counter()
    ac_fpr = run_autocorr_fpr(seed_c)
    t4 = time.perf_counter()
    ac_delay = run_autocorr_delay(seed_d, thr_cal=ac_fpr["thresholds"])
    t5 = time.perf_counter()

    # 결정론 확인용 지문 — 같은 씨드로 같은 불일치 스트림의 첫 체크포인트를 다시 계산
    rng_d = np.random.default_rng(seed_a + 13)
    A1 = mismatch_matrix("scale", 1.25)
    z_d = apply_mismatch(gen_ar1(rng_d, 64, T_A, PHI_A), A1)
    oc_d = online_ewma_cov(z_d, BETA)
    det_fp = {
        "S1_first_d2_mean": _f(float(oc_d["d2"][:, 0].mean()), 4),
        "S1_tr_100": _f(float(oc_d["tr"][:, 99].mean()), 4),
    }

    timings = {
        "online_cov_s": round(t2 - t1, 3),
        "contamination_s": round(t3 - t2, 3),
        "autocorr_fpr_s": round(t4 - t3, 3),
        "autocorr_delay_s": round(t5 - t4, 3),
        "total_s": round(time.perf_counter() - t0, 3),
    }

    return {
        "env": env,
        "constants": {
            "D": D,
            "sig_p_m": SIG_P,
            "sig_v_m_s": SIG_V,
            "alpha_tick": ALPHA_TICK,
            "chi2_q999": CHI2_Q999,
            "chi2_median": CHI2_MEDIAN,
            "episode_budget": EPISODE_BUDGET,
            "ewma_lambda": EWMA_LAMBDA,
            "cusum_k": _f(CUSUM_K, 4),
            "beta": BETA,
            "T_A": T_A,
            "burn_A": BURN_A,
            "n_A": N_A,
            "phi_A": PHI_A,
            "refit_w": REFIT_W,
            "refit_step": REFIT_STEP,
            "scale_params": list(SCALE_PARAMS),
            "shear_params": list(SHEAR_PARAMS),
            "contam_learn": CONTAM_LEARN,
            "contam_eval": CONTAM_EVAL,
            "contam_burst_len": CONTAM_BURST_LEN,
            "contam_amp": CONTAM_AMP,
            "contam_levels": list(CONTAM_LEVELS),
            "T_C": T_C,
            "n_C_cal": N_C_CAL,
            "n_C": N_C,
            "phi_sweep": list(PHI_SWEEP),
            "prefix": PREFIX,
            "T_ON": T_ON,
            "n_D": N_D,
            "n_D_null": N_D_NULL,
            "phi_D": list(PHI_D),
            "faults_D": list(FAULTS_D),
            "drift_ticks": DRIFT_TICKS,
        },
        "samples": {
            "online_cov": len(CONFIGS) * N_A,
            "contamination": len(CONTAM_LEVELS) * N_B,
            "autocorr_fpr": N_C_CAL + len(PHI_SWEEP) * N_C,
            "autocorr_delay": len(PHI_D) * (N_D_NULL + N_D_NULL_TEST + N_D),
        },
        "seeds": {"a": seed_a, "b": seed_b, "c": seed_c, "d": seed_d},
        "setup": setup,
        "online_cov": online_cov,
        "contamination": contamination,
        "autocorr_fpr": ac_fpr,
        "autocorr_delay": ac_delay,
        "determinism": det_fp,
        "timings": timings,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument(
        "--quick", action="store_true", help="표본을 줄여 빠르게 (기록용 아님)"
    )
    args = ap.parse_args()
    res = run()

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    e = res["env"]
    print(f"[env] {e['platform']} · CPython {e['python']} · numpy {e['numpy']}")
    print(f"[setup] {res['setup']}")
    print(f"[determinism] {res['determinism']}")

    print("\n[A. online cov — per-tick FPR @alpha 0.1% (fixed → ewma → refit)]")
    for cid, _, _ in CONFIGS:
        r = res["online_cov"][cid]
        print(
            f"  {cid} {r['label']:8s} fixed {r['fixed_fpr_pct']:6.2f}% (d2 {r['fixed_d2_mean']:5.2f})"
            f" → ewma {r['ewma_fpr_pct']:5.2f}% (d2 {r['ewma_d2_mean']:5.2f})"
            f" → refit {r['refit_fpr_pct']:5.2f}% (thr×{r['refit_thr_ratio']:.2f})"
            f" tr_ratio {r['trace_ratio']}"
        )

    print("\n[B. contamination — trace/thr inflation, post FPR, var det, mean det]")
    for eps, row in res["contamination"]["levels"].items():
        for v in ("RAW", "GATED"):
            x = row[v]
            print(
                f"  eps {eps} ({row['realized_pct']:.2f}%) {v:5s}: tr×{x['trace_ratio']:.2f}"
                f" thr×{x['thr_ratio']:.2f} postFPR {x['post_fpr_pct']:5.2f}%"
                f" var {x['var_det_pct']:5.1f}%/{x['var_delay']:5.1f} mean {x['mean_det_pct']:5.1f}%/{x['mean_delay']:5.1f}"
            )

    print("\n[C. autocorr nominal episode FPR (thr from phi=0) RAW / WHITE]")
    print(f"  thresholds {res['autocorr_fpr']['thresholds']}")
    for phi, row in res["autocorr_fpr"]["rows"].items():
        s = f"  phi {phi} (hat {row['phi_hat_mean']:.2f}±{row['phi_hat_sd']:.2f}, raw lag1 {row['raw_lag1']:.2f}, white {row['white_lag1']:.2f}): "
        s += " ".join(
            f"{d} {row['RAW'][d]['episode_fpr_pct']:.1f}/{row['WHITE'][d]['episode_fpr_pct']:.1f}"
            for d in DETECTORS
        )
        s += f" | CHI2 tick(q999) {row['RAW']['CHI2']['tick_q999_pct']:.3f}/{row['WHITE']['CHI2']['tick_q999_pct']:.3f}"
        print(s)
    for phi, pls in res["autocorr_fpr"]["prefix_sweep"].items():
        print(
            f"    phi {phi}: "
            + " · ".join(
                f"{pl}틱 "
                + "/".join(f"{r['episode_fpr_pct'][d]:.1f}" for d in DETECTORS)
                for pl, r in pls.items()
            )
        )

    print("\n[D. autocorr delay — det%/delay (RAW | WHITE | RAW_CAL)]")
    for phi, row in res["autocorr_delay"]["rows"].items():
        print(f"  phi {phi}")
        for fault in FAULTS_D:
            parts = []
            for treat in ("RAW", "WHITE", "RAW_CAL"):
                parts.append(
                    treat
                    + " "
                    + " ".join(
                        f"{d} {row[fault][treat][d]['det_pct']:.0f}/{row[fault][treat][d]['delay']:.0f}"
                        f"(pre {row[fault][treat][d]['pre_alarm_pct']:.0f})"
                        for d in DETECTORS
                    )
                )
            print(f"    {fault:10s}: " + " | ".join(parts))
    print(f"\n[timings] {res['timings']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
