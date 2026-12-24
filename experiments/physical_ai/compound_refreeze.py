"""드리프트 위 계단(복합 원인) · 재동결 · 동결 수명(로봇 QA #28).

27편은 알람 트리거 시점의 원인을 네 가지(NONE · DRIFT · VARIANCE · STEP)로 진단해
리드 타임 예산을 원인별로 나눴다 — 드리프트는 점진 혼합(SHRINK)·검증 0, 분산은
공분산 재척도, 계단은 동결(FREEZE). 그런데 27편의 한계 절에 적어 둔 두 구멍이
그대로 남았다.

  ① 한 가지 원인만 가정했다. 드리프트가 도는 중에 계단이 겹치면 800틱 블록 창에서는
     선형 추세가 계단을 삼켜 T_step 이 음수가 되고(δ=0.002 + 2σ, 시작 +25틱: T_step
     중앙값 −20.6) 93.5 % 가 DRIFT 로 읽힌다. CAUSE 는 DRIFT 를 받으면 다음 트리거에서
     SHRINK 로 갈아 끼우고 검증 거절도 승격으로 넘겨 — 계단을 그대로 흡수한다.
     또 +3σ 계단은 최근 100틱 분산 창 한가운데 걸치면 분산비가 1.3 을 넘어 43.8 % 가
     VARIANCE 로 읽히고, VARIANCE 계획(재척도)은 공분산을 1.4배 부풀려 계단을 부드럽게
     만든다.

  ② 동결에 수명이 없다. 27편 동결은 최근 50틱 평균이 기준선 안으로 돌아와야만 풀린다.
     영구적인 계단이나 드리프트 위 계단에서는 영원히 동결 상태로 남아 알람 4.4 % 를
     끝까지 보인다 — 운영자는 그 줄을 무시하게 되고, 감시는 멈춘 것과 같다.

이번 편은 두 가지를 고친다.

  A. 복합 원인 진단기(5분류). 800틱 블록 창에 ① 선형 추세 모형을 적합한 뒤 그 잔차에
     변화점 하나를 더했을 때의 개선 T_kink(추세 위 계단), ② 계단 모형에 기울기를
     더했을 때의 개선 T_slope = T_kink − T_step(계단 위 드리프트) 을 추가하고,
     ③ 분산비는 최근 100틱을 변화점에서 두 토막 내 각자 중심화해 합동 분산으로 잰다
     (분할 분산비 var_seg). 분류: var_seg ≥ 1.30 → VARIANCE · 계단(T_step 또는 T_kink)
     있음 → T_slope ≥ 20 이면 DRIFT_STEP, 아니면 STEP · 계단 없이 T_lin ≥ 20 → DRIFT ·
     나머지 NONE.

  B. 동결 수명 F 와 재동결(refreeze). 동결은 영구 상태가 아니라 수명 F 틱을 갖는다.
     수명이 다하면 검증 없이 최근 W=200틱 창으로 기준선을 새로 동결한다(재동결) —
     계단은 F틱 동안 그대로 경보로 보인 뒤, 새 수준이 기준선으로 확정되고 감시가 이어진다.
     회복(최근 50틱 평균이 기준선 안)은 수명과 무관하게 종전처럼 동결을 푼다.

실험은 27편 모듈(`cause_lead_time`)의 분포 도우미·AR(1) 생성기·창 통계·진단기(`diag_batch`)를
그대로 재사용하고, 고정 시드 6성분 표준화 잔차(위치 x·y · 속도 x·y · 토크 · 접촉) AR(1) φ=0.3
합성 스트림만 쓴다(실기 로봇·GPU 월드모델 측정값 없음).

실행:
    python3 experiments/physical_ai/compound_refreeze.py --json reports/physical-ai-day28/run.json
    python3 experiments/physical_ai/gate28.py --json reports/physical-ai-day28/run.json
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
from experiments.physical_ai import (  # noqa: E402 - sys.dont_write_bytecode 설정 뒤 부트스트랩 임포트
    cause_lead_time as C27,
)

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR
IU = D25.IU

W0 = C27.W0  # 200 — 기준선 창
V0 = C27.V0  # 100 — 홀드아웃 검증
L0 = C27.L0  # 300 — 표준 리드 타임
THR = C27.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = C27.A_MIN  # 500
A_MAX = C27.A_MAX  # 1500
A_STAR_CONST = C27.A_STAR_CONST
RINV00 = C27.RINV00

BLK_L = C27.BLK_L  # 10
BLK_B = C27.BLK_B  # 80
BLK_SPAN = C27.BLK_SPAN  # 800
H_VAR = C27.H_VAR  # 100
TH_STEP = C27.TH_STEP  # 20.0
TH_VAR = C27.TH_VAR  # 1.30
TH_DRIFT = C27.TH_DRIFT  # 20.0
CHECK_C = C27.CHECK_C  # 25
CLEAR_Q = C27.CLEAR_Q  # 50
CLEAR_HOLD = C27.CLEAR_HOLD  # 2
H_ALLOW = C27.H_ALLOW  # 1
G_BLK = C27.G_BLK
V_BLK = C27.V_BLK
V_Q = C27.V_Q
CLEAR_THR = C27.CLEAR_THR
X_BLK = C27.X_BLK

TH_KINK = 30.0  # T_kink 임계값 (정상 99.5 % 분위 29.4)
TH_SLOPE = 20.0  # T_slope = T_kink − T_step 임계값 (정상 99.5 % 분위 18.9)
C_FRESH = 68  # 변화점 최근성 — c* ≥ 68 (최근 120틱 안에서 시작한 계단만 새 계단)
COMP_CONFIRM = 2  # 복합(추세 위 계단) 동결은 25틱 간격 두 번 연속 확인

# ── 5분류 ────────────────────────────────────────────────────────────────
PRED_NONE, PRED_DRIFT, PRED_VAR, PRED_STEP, PRED_CSTEP = 0, 1, 2, 3, 4
PRED_NAMES = ("NONE", "DRIFT", "VARIANCE", "STEP", "DRIFT_STEP")

# ── 변화점 후보: 27편 T_step 과 같은 1..79 블록 ─────────────────────────
C_RANGE = np.arange(1, BLK_B, dtype=int)  # 79개
_HM = np.zeros((len(C_RANGE), BLK_B))
for _j, _c in enumerate(C_RANGE):
    _h = (np.arange(BLK_B) >= _c).astype(float)
    _h = _h - _h.mean() - X_BLK * (_h @ X_BLK) / BLK_B
    _HM[_j] = _h / np.sqrt(_h @ _h)
del _j, _c, _h


# ═══════════════════════════════════════════════════════════════════════════
# 1. 진단 통계 — T_kink · T_slope · 분할 분산비 var_seg
# ═══════════════════════════════════════════════════════════════════════════


def _blocks(cs1: np.ndarray, ts) -> np.ndarray:
    """[ts−800, ts) 를 10틱 블록 80개의 표준화 평균 U(m, 80, 6) 로."""
    m = cs1.shape[0]
    rows = np.arange(m)
    ts = np.broadcast_to(np.asarray(ts, dtype=int), (m,))
    U = np.empty((m, BLK_B, D))
    for k in range(BLK_B):
        e = ts - (BLK_B - 1 - k) * BLK_L
        U[:, k, :] = (cs1[rows, e] - cs1[rows, e - BLK_L]) / BLK_L * G_BLK
    return U


def kink_batch(cs1: np.ndarray, ts) -> tuple[np.ndarray, np.ndarray]:
    """추세 위 계단 T_kink 와 최적 변화점 블록 c* (1..79).

    선형 추세 U_b = a + β x_b 의 잔차 r_b 에 변화점 하나 h̃_c(1[b≥c] 를 [1, x] 에
    직교화)를 더했을 때 SSE 감소:
        T_kink(c) = δ_cᵀ R⁻¹ δ_c,  δ_c = h̃_cᵀ r  (‖h̃_c‖=1)
    T_kink = max_c. DRIFT 단독에서는 선형 추세가 다 설명해 잔차가 정상과 같고
    (중앙값 15.2 ≈ 정상 15.4), STEP 단독 · DRIFT+STEP 에서만 큰다.
    T_step(27편) = SSE_lin − SSE_step 이므로 T_slope = T_kink − T_step ≥ 0 이
    '계단 모형 위에 기울기를 더한 개선' 이 된다.
    """
    U = _blocks(cs1, ts)
    beta = np.einsum("b,mbi->mi", X_BLK, U) / BLK_B
    res = U - U.mean(axis=1, keepdims=True) - np.einsum("b,mi->mbi", X_BLK, beta)
    delta = np.einsum("cb,mbj->mcj", _HM, res)
    w = np.einsum("mbj,ij->mbi", res, R_INV)
    aw = np.einsum("cb,mbi->mci", _HM, w)
    Tk = (delta * aw).sum(axis=2)
    j = Tk.argmax(axis=1)
    return Tk.max(axis=1), C_RANGE[j]


def _diag_trace(
    cs1: np.ndarray, cs2: np.ndarray, s: np.ndarray, e: np.ndarray
) -> np.ndarray:
    """구간 [s, e) 각자 중심 공분산의 대각합(합산, ddof 없음)."""
    rows = np.arange(cs1.shape[0])
    n = (e - s).astype(float)
    s1 = cs1[rows, e] - cs1[rows, s]
    s2 = cs2[rows, e] - cs2[rows, s]
    tr = np.zeros(cs1.shape[0])
    for k, (i, j) in enumerate(zip(*IU)):
        if i == j:
            tr += s2[:, k] - s1[:, i] * s1[:, i] / n
    return tr


def var_segment(
    cs1: np.ndarray, cs2: np.ndarray, ts, cstar: np.ndarray, S_old: np.ndarray
) -> np.ndarray:
    """분할 분산비 — 최근 H_VAR=100틱을 변화점 c* 에서 두 토막 내 각자 중심화.

    최적 변화점의 틱 경계 cp = ts − (80 − c*)·10 이 최근 100틱 안에 있으면
    [ts−100, cp) 와 [cp, ts) 를 따로 중심화해 합동 분산((trL+trR)/(nL+nR−2))을
    기준선 대각합으로 나눈다. 계단이 분산 창 한가운데 걸쳤을 때 생기는 부푼 분산
    (+3σ·+50틱: 74.7 % 가 var ≥ 1.30)을 걷어 내고, 진짜 분산 드리프트는 그대로 남긴다.
    """
    m = cs1.shape[0]
    ts = np.broadcast_to(np.asarray(ts, dtype=int), (m,))
    cp = ts - (BLK_B - cstar) * BLK_L
    inside = (cp > ts - H_VAR) & (cp < ts)
    out = _diag_trace(cs1, cs2, ts - H_VAR, ts) / (H_VAR - 1)
    if inside.any():
        idx = np.where(inside)[0]
        rows = idx
        cpi = cp[idx]
        tsi = ts[idx]
        nL = (cpi - (tsi - H_VAR)).astype(float)
        s1L = cs1[rows, cpi] - cs1[rows, tsi - H_VAR]
        s2L = cs2[rows, cpi] - cs2[rows, tsi - H_VAR]
        trL = np.zeros(len(idx))
        nR = (tsi - cpi).astype(float)
        s1R = cs1[rows, tsi] - cs1[rows, cpi]
        s2R = cs2[rows, tsi] - cs2[rows, cpi]
        trR = np.zeros(len(idx))
        for k, (i, j) in enumerate(zip(*IU)):
            if i == j:
                trL += s2L[:, k] - s1L[:, i] * s1L[:, i] / nL
                trR += s2R[:, k] - s1R[:, i] * s1R[:, i] / nR
        out[idx] = (trL + trR) / (nL + nR - 2.0)
    return out / np.trace(S_old, axis1=1, axis2=2)


def diag28(
    cs1: np.ndarray, cs2: np.ndarray, ts, S_old: np.ndarray
) -> dict[str, np.ndarray]:
    """5분류용 진단 통계 한 묶음. ts >= BLK_SPAN 이어야 한다."""
    ts_arr = np.broadcast_to(np.asarray(ts, dtype=int), (cs1.shape[0],))
    if int(ts_arr.min()) < BLK_SPAN:
        raise ValueError(
            "진단 창 800틱을 채우지 못한 시각 — ts >= BLK_SPAN 이어야 한다"
        )
    tl, tst, va_raw = C27.diag_batch(cs1, cs2, ts, S_old)
    tk, cstar = kink_batch(cs1, ts)
    vr = var_segment(cs1, cs2, ts, cstar, S_old)
    return {
        "tlin": tl,
        "tstep": tst,
        "var_raw": va_raw,
        "var": vr,
        "tkink": tk,
        "tslope": np.maximum(tk - tst, 0.0),
        "cstar": cstar,
    }


def classify5(
    tlin: np.ndarray,
    tstep: np.ndarray,
    var: np.ndarray,
    tkink: np.ndarray,
    cstar: np.ndarray | None = None,
) -> np.ndarray:
    """5분류 — VARIANCE 우선, 계단 계열(STEP · DRIFT_STEP), 그다음 DRIFT, NONE.

    분산비·모양 통계 모두 var(분할 분산비)로 나눠 스케일 보정한다.
    계단 판정: T_step ≥ 20 또는 T_kink ≥ 30. 다만 드리프트 단독 스트림에서는
    선형 추세가 잔차를 다 설명해 T_kink 가 정상과 같은 분포가 되고 99.5 % 분위가
    30 을 넘어 드리프트에서 0.5 %/검사 꼴로 '추세 위 계단' 오분류가 난다. 새 계단은
    변화점이 창 끝(최근 120틱, c* ≥ 68)에 있으므로 kink 경로에는 그 조건을 붙인다
    (드리프트 오분류 0.68 → 0.11 %/검사). T_slope = T_kink − T_step ≥ 20 이면
    계단 위에 기울기도 있으니 DRIFT_STEP, 아니면 순수 STEP.
    """
    v = np.maximum(var, 1e-6)
    tl, ts_, tk = tlin / v, tstep / v, tkink / v
    tsl = np.maximum(tk - ts_, 0.0)
    drift = tl >= TH_DRIFT
    step = ts_ >= TH_STEP
    slope = tsl >= TH_SLOPE
    fresh = np.ones(len(tlin), dtype=bool) if cstar is None else (cstar >= C_FRESH)
    kink = (tk >= TH_KINK) & fresh
    pred = np.zeros(len(tlin), dtype=int)
    pred[drift] = PRED_DRIFT
    pred[drift & kink] = PRED_CSTEP
    pred[step] = PRED_STEP
    pred[step & slope] = PRED_CSTEP
    pred[var >= TH_VAR] = PRED_VAR
    return pred


def is_step_class(pred: np.ndarray | int) -> np.ndarray:
    p = np.asarray(pred)
    return (p == PRED_STEP) | (p == PRED_CSTEP)


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 A — 복합 원인 진단기 교정과 정확도
# ═══════════════════════════════════════════════════════════════════════════

N_DIAG = 600
T_DIAG = 1700
N_CAL = 1500

# (이름, 목표 5분류, 파라미터)
DIAG_SCEN: list[tuple[str, str, dict[str, Any]]] = [
    ("null", "NONE", {}),
    ("drift_001", "DRIFT", {"delta": 0.001}),
    ("drift_002", "DRIFT", {"delta": 0.002}),
    ("drift_004", "DRIFT", {"delta": 0.004}),
    ("var_0004", "VARIANCE", {"kappa": 0.0004}),
    ("var_0008", "VARIANCE", {"kappa": 0.0008}),
    ("step_10", "STEP", {"amp": 2.0, "delay": 10}),
    ("step_25", "STEP", {"amp": 2.0, "delay": 25}),
    ("step_50", "STEP", {"amp": 2.0, "delay": 50}),
    ("step3_25", "STEP", {"amp": 3.0, "delay": 25}),
    ("d001_s2_25", "DRIFT_STEP", {"delta": 0.001, "amp": 2.0, "delay": 25}),
    ("d001_s2_50", "DRIFT_STEP", {"delta": 0.001, "amp": 2.0, "delay": 50}),
    ("d002_s2_25", "DRIFT_STEP", {"delta": 0.002, "amp": 2.0, "delay": 25}),
    ("d002_s2_50", "DRIFT_STEP", {"delta": 0.002, "amp": 2.0, "delay": 50}),
    ("d002_s2_100", "DRIFT_STEP", {"delta": 0.002, "amp": 2.0, "delay": 100}),
    ("d004_s2_25", "DRIFT_STEP", {"delta": 0.004, "amp": 2.0, "delay": 25}),
    ("d004_s2_50", "DRIFT_STEP", {"delta": 0.004, "amp": 2.0, "delay": 50}),
    ("d002_s3_25", "DRIFT_STEP", {"delta": 0.002, "amp": 3.0, "delay": 25}),
]


def _diag_stream(name: str, kw: dict[str, Any], seed: int, n: int, T: int):
    rng = np.random.default_rng(seed)
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if "delta" in kw:
        z[:, :, 0] += kw["delta"] * tt[None, :]
    if "kappa" in kw:
        s = 1.0 + kw["kappa"] * np.clip(tt - W0, 0.0, None)
        z = z * s[None, :, None]
    if "amp" in kw:
        tstep = rng.integers(1000, 1300, size=n)
        for i in range(n):
            z[i, tstep[i] :, 0] += kw["amp"]
        times = tstep + kw["delay"]
    else:
        times = rng.integers(BLK_SPAN, T, size=n)
    return z, times


def diagnose_experiment(seed: int) -> dict[str, Any]:
    # 정상 교정 — 정상 스트림 임의 시각에서 다섯 통계 분위수
    rng_cal = np.random.default_rng(seed)
    zc = D25.gen_ar1(rng_cal, N_CAL, T_DIAG, PHI)
    tcal = rng_cal.integers(BLK_SPAN, T_DIAG, size=N_CAL)
    win = zc[:, :W0, :]
    m0 = win.mean(axis=1)
    c0 = win - m0[:, None, :]
    S0 = np.einsum("nwi,nwj->nij", c0, c0) / (W0 - 1)
    cs1, cs2 = D25.rolling_sums(zc)
    d = diag28(cs1, cs2, tcal, S0)
    calib = {}
    for key, th in (
        ("tlin", TH_DRIFT),
        ("tstep", TH_STEP),
        ("var", TH_VAR),
        ("tkink", TH_KINK),
        ("tslope", TH_SLOPE),
        ("var_raw", TH_VAR),
    ):
        arr = d[key]
        up = arr >= th
        calib[key] = {
            "q50": round(float(np.quantile(arr, 0.50)), 3),
            "q90": round(float(np.quantile(arr, 0.90)), 3),
            "q99": round(float(np.quantile(arr, 0.99)), 3),
            "q995": round(float(np.quantile(arr, 0.995)), 3),
            "threshold": th,
            "fp_pct": round(float(up.mean() * 100), 2),
        }

    scen_out: dict[str, Any] = {}
    for si, (name, target, kw) in enumerate(DIAG_SCEN):
        z, times = _diag_stream(name, kw, seed + 17 * (si + 1), N_DIAG, T_DIAG)
        win = z[:, :W0, :]
        m0 = win.mean(axis=1)
        c0 = win - m0[:, None, :]
        S0 = np.einsum("nwi,nwj->nij", c0, c0) / (W0 - 1)
        cs1, cs2 = D25.rolling_sums(z)
        d = diag28(cs1, cs2, times, S0)
        p5 = classify5(d["tlin"], d["tstep"], d["var"], d["tkink"], d["cstar"])
        p4 = C27.classify(d["tlin"], d["tstep"], d["var_raw"])  # 27편 4분류(옛 분산비)
        tgt = list(PRED_NAMES).index(target)
        scen_out[name] = {
            "target": target,
            "pred": {
                PRED_NAMES[k]: round(float((p5 == k).mean() * 100), 1) for k in range(5)
            },
            "pred27": {
                C27.PRED_NAMES[k]: round(float((p4 == k).mean() * 100), 1)
                for k in range(4)
            },
            "accuracy": round(float((p5 == tgt).mean() * 100), 1),
            "acc27": round(
                float(
                    (
                        p4
                        == C27.PRED_NAMES.index(
                            {
                                "NONE": "NONE",
                                "DRIFT": "DRIFT",
                                "VARIANCE": "VARIANCE",
                                "STEP": "STEP",
                                "DRIFT_STEP": "DRIFT",
                            }[target]
                        )
                    ).mean()
                    * 100
                ),
                1,
            ),
            "tlin_median": round(float(np.median(d["tlin"])), 2),
            "tstep_median": round(float(np.median(d["tstep"])), 2),
            "tkink_median": round(float(np.median(d["tkink"])), 2),
            "tslope_median": round(float(np.median(d["tslope"])), 2),
            "var_raw_median": round(float(np.median(d["var_raw"])), 3),
            "var_median": round(float(np.median(d["var"])), 3),
            "n": N_DIAG,
        }
    return {"calibration": calib, "scenarios": scen_out, "n_cal": N_CAL}


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 B — 홀드아웃 거절 뒤 재진단: 드리프트 위 계단이면 승격인가 동결인가
# ═══════════════════════════════════════════════════════════════════════════

N_R = 300
T_R = 1600
T_WIN = 500  # 후보 창 [500,700)
T_VER = 700  # 검증 [700,800) — 계단은 검증 첫 틱에 시작
REF_SCEN: list[tuple[str, dict[str, Any]]] = [
    ("null", {}),
    ("step_only", {"amp": 2.0}),
    ("drift_002_only", {"delta": 0.002}),
    ("drift_001_step", {"delta": 0.001, "amp": 2.0}),
    ("drift_002_step", {"delta": 0.002, "amp": 2.0}),
    ("drift_004_step", {"delta": 0.004, "amp": 2.0}),
]


def refusal_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for si, (name, kw) in enumerate(REF_SCEN):
        rng = np.random.default_rng(seed + 19 * si)
        z = D25.gen_ar1(rng, N_R, T_R, PHI)
        tt = np.arange(T_R, dtype=float)
        if "delta" in kw:
            z[:, :, 0] += kw["delta"] * tt[None, :]
        if "amp" in kw:
            z[:, T_VER:, 0] += kw["amp"]
        cs1, cs2 = D25.rolling_sums(z)
        m, inv = C27.D26.win_stats(cs1, cs2, T_VER, W0)  # 후보 창 [500,700)
        x = z[:, T_VER : T_VER + V0] - m[:, None, :]
        vcnt = (np.einsum("nti,nij,ntj->nt", x, inv, x) > THR).sum(axis=1)
        refused = vcnt > H_ALLOW
        S_win = np.linalg.inv(inv)
        d = diag28(cs1, cs2, T_VER + V0, S_win)  # 거절 시점 재진단 t=800
        p5 = classify5(d["tlin"], d["tstep"], d["var"], d["tkink"], d["cstar"])
        p4 = C27.classify(d["tlin"], d["tstep"], d["var_raw"])
        # 27편 CAUSE 행동: STEP→동결 · DRIFT→승격(보류 무시) · 그 밖→새 창
        act4 = np.full(N_R, "RESTART", dtype=object)
        act4[p4 == C27.PRED_STEP] = "FREEZE"
        act4[p4 == C27.PRED_DRIFT] = "PROMOTE"
        # 28편 5분류 행동: STEP · DRIFT_STEP→동결 · DRIFT→승격 · 그 밖→새 창
        act5 = np.full(N_R, "RESTART", dtype=object)
        act5[(p5 == PRED_STEP) | (p5 == PRED_CSTEP)] = "FREEZE"
        act5[p5 == PRED_DRIFT] = "PROMOTE"

        def dist(act):
            r = refused
            return {
                a: round(float((act[r] == a).mean() * 100), 1)
                for a in ("FREEZE", "PROMOTE", "RESTART")
            }

        out[name] = {
            "refused_pct": round(float(refused.mean() * 100), 1),
            "verify_alarms_mean": round(float(vcnt.mean()), 2),
            "pred5": {
                PRED_NAMES[k]: round(float((p5 == k).mean() * 100), 1) for k in range(5)
            },
            "pred27": {
                C27.PRED_NAMES[k]: round(float((p4 == k).mean() * 100), 1)
                for k in range(4)
            },
            "action27_on_refusal": dist(act4),
            "action28_on_refusal": dist(act5),
            "promoted_absorbed_pct": {
                "cause27": round(float((act4[refused] == "PROMOTE").mean() * 100), 1),
                "cause28": round(float((act5[refused] == "PROMOTE").mean() * 100), 1),
            },
        }
    return {
        "rows": out,
        "N": N_R,
        "T": T_R,
        "window": [T_WIN, T_VER],
        "verify": [T_VER, T_VER + V0],
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 C — 폐루프: 정책 × 시나리오 (동결 수명 F 포함)
# ═══════════════════════════════════════════════════════════════════════════

T_C = 4800
N_C = 60
VAR_DRIFT_END = 1.5
STEP_T_C = (2000, 2600)
STEP_CLEAR_T = (1800, 2400)
STEP_CLEAR_LEN = 800
DRIFT_STEP_D = 0.002
DRIFT_STEP_T = (2200, 2800)
STEP_TWO_T = (1800, 2200)
STEP_TWO_GAP = 1600
LOOP_SCEN = (
    "null",
    "drift_002",
    "drift_004",
    "var_drift",
    "step",
    "step_clear",
    "drift_step",
    "step_two",
)
LOOP_POL = (
    "NEVER",
    "ADAPT_PROACTIVE",
    "CAUSE",
    "CAUSE_K",
    "CAUSE_K_F2400",
    "CAUSE_K_F1200",
    "CAUSE_K_F600",
    "CAUSE_K_F300",
)
FLAGS = {
    "NEVER": dict(never=True, adapt=False, cause=False, cause_k=False, lifetime=None),
    "ADAPT_PROACTIVE": dict(
        never=False, adapt=True, cause=False, cause_k=False, lifetime=None
    ),
    "CAUSE": dict(never=False, adapt=True, cause=True, cause_k=False, lifetime=None),
    "CAUSE_K": dict(never=False, adapt=True, cause=True, cause_k=True, lifetime=None),
    "CAUSE_K_F2400": dict(
        never=False, adapt=True, cause=True, cause_k=True, lifetime=2400
    ),
    "CAUSE_K_F1200": dict(
        never=False, adapt=True, cause=True, cause_k=True, lifetime=1200
    ),
    "CAUSE_K_F600": dict(
        never=False, adapt=True, cause=True, cause_k=True, lifetime=600
    ),
    "CAUSE_K_F300": dict(
        never=False, adapt=True, cause=True, cause_k=True, lifetime=300
    ),
}
WARM = 4 * W0  # 800 — 진단기 준비 구간
PLAN_STD, PLAN_SHRINK = 0, 1


def loop_stream(scen: str, rng: np.random.Generator, n: int):
    z = D25.gen_ar1(rng, n, T_C, PHI)
    tt = np.arange(T_C, dtype=float)
    step_t = np.full(n, -1, dtype=int)
    clear_t = None
    step2_t = None
    if scen == "drift_002":
        z[:, :, 0] += 0.002 * tt[None, :]
    elif scen == "drift_004":
        z[:, :, 0] += 0.004 * tt[None, :]
    elif scen == "var_drift":
        s = 1.0 + (VAR_DRIFT_END - 1.0) * tt / (T_C - 1)
        z = z * s[None, :, None]
    elif scen == "step":
        step_t = rng.integers(STEP_T_C[0], STEP_T_C[1], size=n)
        for i in range(n):
            z[i, step_t[i] :, 0] += 2.0
    elif scen == "step_clear":
        step_t = rng.integers(STEP_CLEAR_T[0], STEP_CLEAR_T[1], size=n)
        clear_t = step_t + STEP_CLEAR_LEN
        for i in range(n):
            z[i, step_t[i] : clear_t[i], 0] += 2.0
    elif scen == "drift_step":
        z[:, :, 0] += DRIFT_STEP_D * tt[None, :]
        step_t = rng.integers(DRIFT_STEP_T[0], DRIFT_STEP_T[1], size=n)
        for i in range(n):
            z[i, step_t[i] :, 0] += 2.0
    elif scen == "step_two":
        t1 = rng.integers(STEP_TWO_T[0], STEP_TWO_T[1], size=n)
        step_t = t1
        step2_t = t1 + STEP_TWO_GAP
        for i in range(n):
            z[i, t1[i] :, 0] += 2.0
            z[i, step2_t[i] :, 0] += 2.0
    elif scen != "null":
        raise ValueError(scen)
    return z, step_t, clear_t, step2_t


def run_policy28(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """정책 하나를 폐루프로 실행한다(27편 run_policy 의 확장).

    상태: ACTIVE(0) · COLLECT(1) · VERIFY(2) · FROZEN(3).
    CAUSE_K 계열은 CHECK_C=25틱마다 5분류로 진단한다 — STEP · DRIFT_STEP 이면 동결,
    DRIFT 면 SHRINK·V0, VARIANCE 면 공분산 재척도. 동결 수명 F 가 있으면 F 틱 뒤
    검증 없이 최근 W0 창으로 기준선을 새로 동결한다(재동결).
    """
    N, T, _ = z.shape
    fl = FLAGS[policy]
    cs1, cs2 = D25.rolling_sums(z)
    m0, inv0 = C27.D26.win_stats(cs1, cs2, W0, W0)
    S0 = np.linalg.inv(inv0)

    m_act = m0.copy()
    S_act = S0.copy()
    inv_act = inv0.copy()
    t_est = np.full(N, W0)
    phase = np.zeros(N, dtype=int)
    plan = np.zeros(N, dtype=int)
    last_pred = np.zeros(N, dtype=int)
    collect_start = np.zeros(N, dtype=int)
    verify_cnt = np.zeros(N, dtype=int)
    verify_alarms = np.zeros(N, dtype=int)
    clear_cnt = np.zeros(N, dtype=int)
    comp_cnt = np.zeros(N, dtype=int)
    freeze_start = np.full(N, -1, dtype=int)
    cand_m = np.zeros((N, D))
    cand_inv = np.zeros((N, D, D))
    cand_t_est = np.zeros(N, dtype=int)
    promotions = np.zeros(N, dtype=int)
    refusals = np.zeros(N, dtype=int)
    rescales = np.zeros(N, dtype=int)
    refreezes = np.zeros(N, dtype=int)
    unfreezes = np.zeros(N, dtype=int)
    first_refreeze = np.full(N, -1, dtype=int)
    first_freeze = np.full(N, -1, dtype=int)
    first_prom_after_clear = np.full(N, -1, dtype=int)
    alarms = np.zeros((N, T), dtype=bool)
    alarm_cnt = 0
    freeze_ticks = 0
    duty_ticks = 0
    age_sum = 0.0
    age_n = 0
    freeze_len_sum = 0
    freeze_len_n = 0

    life = fl["lifetime"]

    for t in range(W0, T):
        # 1) 현재 기준선으로 알람
        x = z[:, t] - m_act
        d2 = np.einsum("ni,nij,nj->n", x, inv_act, x)
        al = d2 > THR
        sh = (phase == 1) & (plan == PLAN_SHRINK)
        if sh.any():
            idx = np.where(sh)[0]
            n = (t - collect_start[idx]).astype(float)
            w = n / (n + W0)
            s1 = cs1[idx, t] - cs1[idx, collect_start[idx]]
            m_n = s1 / n[:, None]
            nd = np.maximum(n - 1, 1.0)
            q = (cs2[idx, t] - cs2[idx, collect_start[idx]]) / nd[:, None]
            S_n = np.empty((len(idx), D, D))
            for k, (i, j) in enumerate(zip(*IU)):
                val = q[:, k] - s1[:, i] * s1[:, j] / (nd * n)
                S_n[:, i, j] = val
                S_n[:, j, i] = val
            early = n < 2
            if early.any():
                S_n[early] = S_act[idx[early]]
            m_bl = (1 - w)[:, None] * m_act[idx] + w[:, None] * m_n
            S_bl = (1 - w)[:, None, None] * S_act[idx] + w[:, None, None] * S_n
            inv_bl = np.linalg.inv(S_bl)
            xb = z[idx, t] - m_bl
            al[idx] = np.einsum("ni,nij,nj->n", xb, inv_bl, xb) > THR
        alarms[:, t] = al
        alarm_cnt += int(al.sum())
        freeze_ticks += int(np.sum(phase == 3))
        duty_ticks += int(np.sum((phase == 1) | (phase == 2)))
        act = phase != 3
        if act.any():
            age_sum += float((t - (t_est[act] - W0 / 2.0)).sum())
            age_n += int(act.sum())
        if fl["never"] or t < WARM:
            continue

        # 2) VERIFY 카운트 — 후보 기준선으로의 알람
        v = phase == 2
        if v.any():
            idx = np.where(v)[0]
            xc = z[idx, t] - cand_m[idx]
            d2c = np.einsum("ni,nij,nj->n", xc, cand_inv[idx], xc)
            verify_alarms[idx] += (d2c > THR).astype(int)
            verify_cnt[idx] += 1

        # 3) 적응 만료 나이 A_t (26편의 평균 드리프트 추정 δ̂)
        if fl["adapt"]:
            m1 = (cs1[:, t] - cs1[:, t - W0]) / W0
            m2 = (cs1[:, t - 3 * W0] - cs1[:, t - 4 * W0]) / W0
            dm = m1 - m2
            qq = np.einsum("ni,ij,nj->n", dm, R_INV, dm)
            dhat = np.sqrt(np.maximum(qq, 0.0)) / (3 * W0)
            with np.errstate(divide="ignore"):
                a_t = np.where(dhat > 1e-12, W0 / 2 + A_STAR_CONST / dhat, A_MAX)
            a_t = np.clip(a_t, A_MIN, A_MAX)
        else:
            a_t = np.full(N, 500.0)

        # 4) 진단 체크(25틱마다) — 원인 분류와 분기
        if fl["cause"] and ((t - WARM) % CHECK_C == 0):
            if fl["cause_k"]:
                d = diag28(cs1, cs2, t, S_act)
                pred = classify5(
                    d["tlin"], d["tstep"], d["var"], d["tkink"], d["cstar"]
                )
                va_scaled = np.maximum(d["var"], 1e-6)
                drift_pred = pred == PRED_DRIFT
                var_pred = pred == PRED_VAR
                comp_now = pred == PRED_CSTEP
                comp_cnt = np.where(comp_now, comp_cnt + 1, 0)
                tstep_scaled = d["tstep"] / va_scaled
                # 계단 직접 경로(T_step ≥ 20)는 즉시, kink 경로(추세 위 계단)는 두 번 연속 확인
                step_pred = is_step_class(pred) & (
                    ~comp_now | (tstep_scaled >= TH_STEP) | (comp_cnt >= COMP_CONFIRM)
                )
            else:
                tl, tst, va = C27.diag_batch(cs1, cs2, t, S_act)
                pred = C27.classify(tl, tst, va)
                va_scaled = np.maximum(va, 1.0)
                step_pred = pred == C27.PRED_STEP
                drift_pred = pred == C27.PRED_DRIFT
                var_pred = pred == C27.PRED_VAR
            xbar = (cs1[:, t] - cs1[:, t - CLEAR_Q]) / CLEAR_Q
            dd = xbar - m_act
            qcl = (CLEAR_Q / V_Q) * np.einsum("ni,nij,nj->n", dd, inv_act, dd)
            qcl = qcl / va_scaled
            last_pred = pred
            fz = step_pred & (phase != 3) & (qcl >= THR)
            if fz.any():
                phase[fz] = 3
                freeze_start[fz] = t
                clear_cnt[fz] = 0
                ff = fz & (first_freeze < 0)
                first_freeze[ff] = t
            vr = var_pred & (phase == 0)
            if vr.any():
                idx = np.where(vr)[0]
                amt = va_scaled[idx]
                S_act[idx] = S_act[idx] * amt[:, None, None]
                inv_act[idx] = inv_act[idx] / amt[:, None, None]
                rescales[idx] += 1
            fz2 = phase == 3
            if fz2.any():
                idx = np.where(fz2)[0]
                ok = qcl[idx] < CLEAR_THR
                clear_cnt[idx] = np.where(ok, clear_cnt[idx] + 1, 0)
                out = idx[clear_cnt[idx] >= CLEAR_HOLD]
                if len(out):
                    phase[out] = 0
                    clear_cnt[out] = 0
                    freeze_len_sum += int((t - freeze_start[out]).sum())
                    freeze_len_n += len(out)
                    freeze_start[out] = -1
                    unfreezes[out] += 1

        # 5) 동결 수명 — F 틱이 지나면 재동결(검증 없이 최근 W0 창으로 새 기준선)
        if fl["cause_k"] and (life is not None) and ((t - WARM) % CHECK_C == 0):
            exp = (phase == 3) & (freeze_start >= 0) & ((t - freeze_start) >= life)
            if exp.any():
                idx = np.where(exp)[0]
                cm, cinv = C27.D26.win_stats(cs1, cs2, t, W0, idx)
                m_act[idx] = cm
                inv_act[idx] = cinv
                S_act[idx] = np.linalg.inv(cinv)
                t_est[idx] = t
                phase[idx] = 0
                clear_cnt[idx] = 0
                freeze_len_sum += int((t - freeze_start[idx]).sum())
                freeze_len_n += len(idx)
                freeze_start[idx] = -1
                refreezes[idx] += 1
                fr = first_refreeze[idx] < 0
                first_refreeze[idx[fr]] = t

        # 6) 일정 트리거 — 나이가 a_t − L0 에 닿으면 창을 채우기 시작
        ages = t - (t_est - W0 / 2.0)
        trig = (phase == 0) & (ages >= a_t - L0)
        if trig.any():
            idx = np.where(trig)[0]
            phase[idx] = 1
            collect_start[idx] = t
            if fl["cause"]:
                plan[idx] = np.where(drift_pred[idx], PLAN_SHRINK, PLAN_STD)
            else:
                plan[idx] = PLAN_STD

        # 7) COLLECT 완료 → STD 는 VERIFY, SHRINK(V=0) 는 바로 승격
        col = (phase == 1) & ((t - collect_start) >= W0)
        if col.any():
            idx = np.where(col)[0]
            cm, cinv = C27.D26.win_stats(cs1, cs2, t, W0, idx)
            cand_m[idx] = cm
            cand_inv[idx] = cinv
            cand_t_est[idx] = t
            nv = idx[plan[idx] != 0]
            if len(nv):
                m_act[nv] = cand_m[nv]
                inv_act[nv] = cand_inv[nv]
                S_act[nv] = np.linalg.inv(cand_inv[nv])
                t_est[nv] = cand_t_est[nv]
                phase[nv] = 0
                promotions[nv] += 1
                if clear_t is not None:
                    fc = (first_prom_after_clear[nv] < 0) & (t >= clear_t[nv])
                    first_prom_after_clear[nv[fc]] = t
            vv = idx[plan[idx] == 0]
            if len(vv):
                phase[vv] = 2
                verify_cnt[vv] = 0
                verify_alarms[vv] = 0

        # 8) VERIFY 완료 → 승격 / 거절
        done = (phase == 2) & (verify_cnt >= V0)
        if done.any():
            idx = np.where(done)[0]
            ok = verify_alarms[idx] <= H_ALLOW
            pr = idx[ok]
            if len(pr):
                m_act[pr] = cand_m[pr]
                inv_act[pr] = cand_inv[pr]
                S_act[pr] = np.linalg.inv(cand_inv[pr])
                t_est[pr] = cand_t_est[pr]
                phase[pr] = 0
                promotions[pr] += 1
                if clear_t is not None:
                    fc = (first_prom_after_clear[pr] < 0) & (t >= clear_t[pr])
                    first_prom_after_clear[pr[fc]] = t
            rf = idx[~ok]
            if len(rf):
                refusals[rf] += 1
                lp = last_pred[rf]
                if fl["cause_k"]:
                    step_rf = rf[is_step_class(lp)]
                    drift_rf = rf[lp == PRED_DRIFT]
                else:
                    step_rf = (
                        rf[lp == C27.PRED_STEP]
                        if fl["cause"]
                        else np.array([], dtype=int)
                    )
                    drift_rf = (
                        rf[lp == C27.PRED_DRIFT]
                        if fl["cause"]
                        else np.array([], dtype=int)
                    )
                if len(step_rf):
                    phase[step_rf] = 3
                    freeze_start[step_rf] = t
                    clear_cnt[step_rf] = 0
                    ff = step_rf[first_freeze[step_rf] < 0]
                    first_freeze[ff] = t
                if len(drift_rf):
                    m_act[drift_rf] = cand_m[drift_rf]
                    inv_act[drift_rf] = cand_inv[drift_rf]
                    S_act[drift_rf] = np.linalg.inv(cand_inv[drift_rf])
                    t_est[drift_rf] = cand_t_est[drift_rf]
                    promotions[drift_rf] += 1
                rest = np.setdiff1d(
                    rf, np.union1d(step_rf, drift_rf), assume_unique=False
                )
                phase[rest] = 0

    total = N * (T - W0)
    res: dict[str, Any] = {
        "policy": policy,
        "alarm_pct": round(alarm_cnt / total * 100, 4),
        "promotions_per_episode": round(float(promotions.mean()), 2),
        "refusals_per_episode": round(float(refusals.mean()), 2),
        "rescales_per_episode": round(float(rescales.mean()), 2),
        "refreezes_per_episode": round(float(refreezes.mean()), 2),
        "unfreezes_per_episode": round(float(unfreezes.mean()), 2),
        "mean_freeze_len": (
            round(freeze_len_sum / freeze_len_n, 1) if freeze_len_n else None
        ),
        "duty_pct": round(duty_ticks / total * 100, 1),
        "freeze_pct": round(freeze_ticks / total * 100, 2),
        "mean_age": round(age_sum / max(age_n, 1), 1),
    }
    if step_t is not None and step_t[0] >= 0:
        det, delays = 0, []
        late_alarm, late_ticks = 0, 0
        for i in range(N):
            ts = int(step_t[i])
            hit = np.where(alarms[i, ts : min(ts + 200, T)])[0]
            if hit.size:
                det += 1
                delays.append(int(hit[0]))
            l0, l1 = ts + 300, min(ts + 600, T)
            late_alarm += int(alarms[i, l0:l1].sum())
            late_ticks += max(l1 - l0, 0)
        res["detect_200_pct"] = round(det / N * 100, 2)
        res["median_delay"] = round(float(np.median(delays)), 1) if delays else None
        res["late_alarm_pct"] = round(late_alarm / max(late_ticks, 1) * 100, 4)
        fd = [
            (int(first_freeze[i]) - int(step_t[i]))
            for i in range(N)
            if first_freeze[i] >= 0
        ]
        res["freeze_delay_median"] = round(float(np.median(fd)), 1) if fd else None
        res["frozen_pct"] = round(len(fd) / N * 100, 1)
        # 재동결 뒤 알람(첫 재동결 +100틱 이후)
        pa, pn = 0, 0
        for i in range(N):
            fr = int(first_refreeze[i])
            if fr >= 0 and fr + 100 < T:
                pa += int(alarms[i, fr + 100 :].sum())
                pn += T - (fr + 100)
        if pn:
            res["post_refreeze_alarm_pct"] = round(pa / pn * 100, 4)
    if clear_t is not None:
        rp = (first_prom_after_clear >= 0) & (first_prom_after_clear < T)
        res["rearm_ticks_median"] = (
            round(float(np.median(first_prom_after_clear[rp] - clear_t[rp])), 1)
            if rp.any()
            else None
        )
        res["rearm_pct"] = round(float(rp.mean() * 100), 1)
        pc, pn = 0, 0
        for i in range(N):
            a0 = int(clear_t[i]) + 400
            if a0 < T:
                pc += int(alarms[i, a0:].sum())
                pn += T - a0
        res["post_clear_alarm_pct"] = round(pc / max(pn, 1) * 100, 4)
    if step2_t is not None:
        det2, delays2 = 0, []
        late2, late2n = 0, 0
        gap, gapn = 0, 0
        for i in range(N):
            t1 = int(step_t[i])
            t2 = int(step2_t[i])
            hit = np.where(alarms[i, t2 : min(t2 + 200, T)])[0]
            if hit.size:
                det2 += 1
                delays2.append(int(hit[0]))
            l0, l1 = t2 + 300, min(t2 + 600, T)
            late2 += int(alarms[i, l0:l1].sum())
            late2n += max(l1 - l0, 0)
            g0, g1 = t1 + 800, min(t2, T)
            gap += int(alarms[i, g0:g1].sum())
            gapn += max(g1 - g0, 0)
        res["detect2_200_pct"] = round(det2 / N * 100, 2)
        res["delay2_median"] = round(float(np.median(delays2)), 1) if delays2 else None
        res["late2_alarm_pct"] = round(late2 / max(late2n, 1) * 100, 4)
        res["gap_alarm_pct"] = round(gap / max(gapn, 1) * 100, 4)
    return res


def loop_experiment(seed: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(LOOP_SCEN):
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = loop_stream(scen, rng, N_C)
        for policy in LOOP_POL:
            r = run_policy28(
                z, step_t if step_t[0] >= 0 else None, policy, clear_t, step2_t
            )
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(LOOP_SCEN),
        "policies": list(LOOP_POL),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 5. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 281001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())

    dg = diagnose_experiment(seed + 100)
    rf = refusal_experiment(seed + 200)
    lp = loop_experiment(seed + 300)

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
            "diagnose": seed + 100,
            "refusal": seed + 200,
            "loop": seed + 300,
        },
        "constants": {
            "D": D,
            "phi": PHI,
            "W": W0,
            "V": V0,
            "L": L0,
            "thr_w200": round(THR, 4),
            "a_min": A_MIN,
            "a_max": A_MAX,
            "a_star_const": round(A_STAR_CONST, 4),
            "blk_l": BLK_L,
            "blk_b": BLK_B,
            "h_var": H_VAR,
            "check_c": CHECK_C,
            "th_step": TH_STEP,
            "th_var": TH_VAR,
            "th_drift": TH_DRIFT,
            "th_kink": TH_KINK,
            "th_slope": TH_SLOPE,
            "clear_q": CLEAR_Q,
            "clear_thr": round(CLEAR_THR, 2),
            "clear_hold": CLEAR_HOLD,
            "h_allow": H_ALLOW,
            "v_blk": round(V_BLK, 4),
            "v_w": round(C27.V_W, 4),
            "rinv00": round(RINV00, 4),
            "lifetimes": {
                "CAUSE_K_F2400": 2400,
                "CAUSE_K_F1200": 1200,
                "CAUSE_K_F600": 600,
                "CAUSE_K_F300": 300,
                "CAUSE_K": None,
            },
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "step_two_gap": STEP_TWO_GAP,
            "drift_step_d": DRIFT_STEP_D,
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "N_DIAG": N_DIAG,
                "T_DIAG": T_DIAG,
                "N_CAL": N_CAL,
                "N_R": N_R,
                "T_R": T_R,
                "N_C": N_C,
                "T_C": T_C,
                "n_policies": len(LOOP_POL),
                "n_scenarios": len(LOOP_SCEN),
            },
        },
        "samples": {
            "diagnose": len(DIAG_SCEN) * N_DIAG + N_CAL,
            "refusal": 6 * N_R,
            "loop_ticks": len(LOOP_POL) * len(LOOP_SCEN) * N_C * (T_C - W0),
        },
        "determinism": fp,
        "diagnose": dg,
        "refusal": rf,
        "loop": lp,
        "runtime_s": round(runtime, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=281001)
    args = ap.parse_args()
    res = run_all(args.seed)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out}")
    print(
        "calibration",
        {
            k: (v["q99"], v["q995"], v["threshold"], v["fp_pct"])
            for k, v in res["diagnose"]["calibration"].items()
        },
    )
    for name, s in res["diagnose"]["scenarios"].items():
        print(
            f"diag {name:<12} acc {s['accuracy']:5.1f} (27 {s['acc27']:5.1f}) {s['pred']}"
        )
    for scen, r in res["refusal"]["rows"].items():
        print(
            f"refuse {scen:<16} refused {r['refused_pct']:5.1f} 27 {r['action27_on_refusal']} 28 {r['action28_on_refusal']}"
        )
    for r in res["loop"]["rows"]:
        print(
            f"{r['scenario']:<11} {r['policy']:<15} alarm {r['alarm_pct']:7.4f} prom {r['promotions_per_episode']:5.2f} "
            f"ref {r['refusals_per_episode']:4.2f} frz {r['freeze_pct']:6.2f} rfreeze {r['refreezes_per_episode']:4.2f} "
            f"flen {r.get('mean_freeze_len')} det {r.get('detect_200_pct')} late {r.get('late_alarm_pct')} "
            f"postrf {r.get('post_refreeze_alarm_pct')} rearm {r.get('rearm_ticks_median')} postclr {r.get('post_clear_alarm_pct')} "
            f"det2 {r.get('detect2_200_pct')} gap {r.get('gap_alarm_pct')} late2 {r.get('late2_alarm_pct')}"
        )


if __name__ == "__main__":
    main()
