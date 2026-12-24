"""알람 원인별 적응 리드 타임 · 보류 재시도 정책(로봇 QA #27).

26편은 기준선 교체의 리드 타임 L = W + V(창 200틱 채우기 + 홀드아웃 100틱 검증)을
예산으로 치고, 오래된 기준선의 만료 나이 A 와 그동안의 HOLD·EVICT·SHRINK 를 쟀다.
그 결과 남은 질문은 "리드 타임을 언제나 똑같이 써야 하나" 였다 — 계단(갑작스러운
수준 이동)이 의심될 때는 기준선을 갈아 끼우면 고장을 오히려 흡수하고, 드리프트일
때는 검증 V 가 의미 없이 거절하며, 분산이 커질 때는 창을 다시 채울 필요 없이
공분산만 다시 맞추면 된다. 이번 편은 **트리거 시점에 알람 원인을 진단해 리드 타임
예산(창 W·검증 V)을 원인별로 다르게 쓰는** 규칙을 만든다.

  A. 원인 진단기 — 마지막 800틱을 10틱 블록 80개로 나눠 세 통계를 만든다.
     (1) 모양 통계: 블록 평균에 선형 추세를 적합했을 때의 개선 T_lin 과, 한 번의
         변화점(계단)을 허용했을 때 선형 대비 개선 T_step (둘 다 R⁻¹ 계량, 분산비로
         스케일 보정). (2) 분산비 var: 최근 100틱 중심 공분산의 대각합 ÷ 기준선
         공분산 대각합. 규칙: var ≥ 1.30 → VARIANCE, T_step ≥ 20 → STEP,
         T_lin ≥ 20 → DRIFT, 나머지 → NONE. 임계값은 정상 스트림 몬테카를로로 교정.

  B. 예산 배분 해부 — 트리거 하나(T_RIG=400)에서 원인별 계획을 나란히 잰다.
     표준(STD): 창 200 유지(HOLD) + 검증 100 = 리드 타임 300틱.
     DRIFT: 점진 혼합(SHRINK) 창 200, 검증 0 = 200틱.
     VARIANCE: 공분산 재척도(rescale, S ← S·var), 리드 타임 0틱.
     STEP: 동결(FREEZE) — 기준선을 갈아 끼우지 않는다(리드 타임 0, 고장 계속 보임).

  C. 보류 재시도 — 홀드아웃 검증이 거절(알람 > 1건)했을 때의 다음 수.
     RESTART(새 창) · SLIDE(창을 V만큼 밀기) · EXTEND(같은 후보로 조용한 블록
     기다리기) · CAUSE(거절 시점에 원인 재진단 — STEP 이면 동결, DRIFT 면 승격).

  D. 폐루프 — 6개 정책(NEVER · FIXED_PROACTIVE · ADAPT_PROACTIVE · CAUSE_NO_FREEZE ·
     CAUSE_NO_PLAN · CAUSE) × 6개 시나리오(정상 · δ=0.002 · δ=0.004 · 분산 드리프트 ·
     계단 · 계단 뒤 회복)를 4,800틱 에피소드로 돌린다. 27편 폐루프는 홀드아웃 검증
     (h=1 허용)과 거절 시 재시도를 포함한다(26편 폐루프는 검증 없이 승격했다).

모든 스트림은 26편과 같은 6성분 표준화 잔차 [위치 x·y · 속도 x·y · 토크 · 접촉] 의
AR(1) φ=0.3 합성 스트림이고(실기 로봇·GPU 월드모델 측정값 없음), 상관행렬 R·분포
도우미·AR(1) 생성기·창 통계는 25·26편 모듈을 그대로 재사용한다.

실행:
    python3 experiments/physical_ai/cause_lead_time.py --json reports/physical-ai-day27/run.json
    python3 experiments/physical_ai/gate27.py --json reports/physical-ai-day27/run.json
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
    lead_time_budget as D26,
)

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR
IU = D25.IU

W0 = D26.W0  # 200 — 기준선 창
V0 = D26.V0  # 100 — 홀드아웃 검증
L0 = D26.L0  # 300 — 표준 리드 타임
THR = D26.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = D26.A_MIN  # 500
A_MAX = D26.A_MAX  # 1500
A_STAR_CONST = D26.A_STAR_CONST  # 1.2416
AGE_AT_PROMOTION = D26.AGE_AT_PROMOTION  # 200
RINV00 = D26.RINV00

# ═══════════════════════════════════════════════════════════════════════════
# 0. 진단기 상수
# ═══════════════════════════════════════════════════════════════════════════

BLK_L = 10  # 블록 길이(틱)
BLK_B = 80  # 블록 수 → 진단 창 800틱 (= 4W)
BLK_SPAN = BLK_L * BLK_B  # 800
H_VAR = 100  # 분산비 창
TH_STEP = 20.0  # T_step 임계값 (정상 99.5 % 분위 근처)
TH_VAR = 1.30  # 분산비 임계값
TH_DRIFT = 20.0  # T_lin 임계값
CHECK_C = 25  # 진단 주기(틱)
CLEAR_Q = 50  # 동결 해제 판정에 쓰는 최근 평균 창
CLEAR_HOLD = 2  # 연속으로 통과해야 하는 진단 횟수
H_ALLOW = 1  # 홀드아웃 V=100 에서 허용하는 알람 수 (26편과 같음)

PRED_NONE, PRED_DRIFT, PRED_VAR, PRED_STEP = 0, 1, 2, 3
PRED_NAMES = ("NONE", "DRIFT", "VARIANCE", "STEP")


def v_mean(n: int, phi: float = PHI) -> float:
    """AR(1) φ 에서 n개 연속 표본의 평균 분산이 iid 대비 커지는 배수 v_n."""
    return 1.0 + 2.0 * (phi / (1 - phi) - phi * (1 - phi**n) / (n * (1 - phi) ** 2))


V_BLK = v_mean(BLK_L)
V_W = v_mean(W0)
V_Q = v_mean(CLEAR_Q)
G_BLK = math.sqrt(BLK_L / V_BLK)  # 블록 평균 표준화 상수

_b = np.arange(BLK_B, dtype=float)
X_BLK = (_b - _b.mean()) / np.sqrt(((_b - _b.mean()) ** 2).mean())

# 동결 해제 기준 — CLEAR_Q 틱 평균이 기준선에 대해 χ²₆ 95 % 안
CLEAR_THR = float(D25.chi2_even_quantile(0.95, D))


# ═══════════════════════════════════════════════════════════════════════════
# 1. 진단 통계 — 블록 모양(T_lin · T_step)과 분산비 var
# ═══════════════════════════════════════════════════════════════════════════


def diag_batch(
    cs1: np.ndarray,
    cs2: np.ndarray,
    ts,
    S_old: np.ndarray,
    idx: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """시각 ts(에피소드별 배열 또는 스칼라)에서 세 진단 통계를 계산한다.

    cs1 (N, T+1, D) · cs2 (N, T+1, D(D+1)/2) · S_old (m, D, D) 현재 기준선 공분산.
    반환: (T_lin, T_step, var) — 각 (m,).
      var    = 최근 100틱 중심 공분산 대각합 / 기준선 대각합
      T_lin  = 블록 평균에 대한 선형 추세가 상수 모형보다 줄인 R⁻¹ 잔차 (χ²₆ 근사)
      T_step = 변화점 하나를 허용한 계단 모형이 선형 모형보다 줄인 잔차
    """
    if idx is not None:
        cs1 = cs1[idx]
        cs2 = cs2[idx]
        S_old = S_old[idx]
    m = cs1.shape[0]
    ts = np.broadcast_to(np.asarray(ts, dtype=int), (m,))
    if int(ts.min()) < BLK_SPAN:
        raise ValueError(
            "진단 창 800틱을 채우지 못한 시각 — ts >= BLK_SPAN 이어야 한다"
        )
    rows = np.arange(m)

    # 분산비 — 최근 H_VAR 틱, 창 평균 중심의 공분산 대각합
    s1 = cs1[rows, ts] - cs1[rows, ts - H_VAR]
    q = (cs2[rows, ts] - cs2[rows, ts - H_VAR]) / (H_VAR - 1)
    tr = np.zeros(m)
    for k, (a, b) in enumerate(zip(*IU)):
        if a == b:
            tr += q[:, k] - s1[:, a] * s1[:, b] / ((H_VAR - 1) * H_VAR)
    var = tr / np.trace(S_old, axis1=1, axis2=2)

    # 블록 평균 80개 (길이 10틱 → 800틱)
    U = np.empty((m, BLK_B, D))
    for b in range(BLK_B):
        e = ts - (BLK_B - 1 - b) * BLK_L
        U[:, b, :] = (cs1[rows, e] - cs1[rows, e - BLK_L]) / BLK_L * G_BLK

    dev = U - U.mean(axis=1, keepdims=True)
    SSEc = np.einsum("mbi,ij,mbj->m", dev, R_INV, dev)
    beta = np.einsum("b,mbi->mi", X_BLK, U) / BLK_B
    Tlin = BLK_B * np.einsum("mi,ij,mj->m", beta, R_INV, beta)
    SSEl = SSEc - Tlin

    quad = np.einsum("mbi,ij,mbj->mb", U, R_INV, U)
    cq = np.cumsum(quad, axis=1)
    cs = np.cumsum(U, axis=1)
    cc = np.arange(1, BLK_B, dtype=float)
    Spre = cs[:, :-1]
    M1 = Spre / cc[None, :, None]
    M2 = (cs[:, -1:] - Spre) / (BLK_B - cc)[None, :, None]
    q1 = np.einsum("mci,ij,mcj->mc", M1, R_INV, M1)
    q2 = np.einsum("mci,ij,mcj->mc", M2, R_INV, M2)
    SSE_c = (cq[:, :-1] - cc[None, :] * q1) + (
        (cq[:, -1:] - cq[:, :-1]) - (BLK_B - cc)[None, :] * q2
    )
    SSEs = SSE_c.min(axis=1)
    return Tlin, SSEl - SSEs, var


def classify(tlin: np.ndarray, tstep: np.ndarray, var: np.ndarray) -> np.ndarray:
    """원인 분류 — 분산이 커지면 모양 통계도 같이 부풀므로 var 로 나눠 스케일 보정."""
    v = np.maximum(var, 1e-6)
    pred = np.zeros(len(tlin), dtype=int)
    pred[tlin / v >= TH_DRIFT] = PRED_DRIFT
    pred[tstep / v >= TH_STEP] = PRED_STEP
    pred[var >= TH_VAR] = PRED_VAR
    return pred


def diag_null_quantiles(z: np.ndarray, times: np.ndarray) -> dict[str, Any]:
    """정상 스트림에서의 세 통계 분위수 — 임계값 교정 기록."""
    win = z[:, :W0, :]
    m0 = win.mean(axis=1)
    c = win - m0[:, None, :]
    S0 = np.einsum("nwi,nwj->nij", c, c) / (W0 - 1)
    cs1, cs2 = D25.rolling_sums(z)
    tl, ts_, va = diag_batch(cs1, cs2, times, S0)
    out = {}
    for name, arr, th in (
        ("tlin", tl, TH_DRIFT),
        ("tstep", ts_, TH_STEP),
        ("var", va, TH_VAR),
    ):
        out[name] = {
            "q50": round(float(np.quantile(arr, 0.50)), 4),
            "q90": round(float(np.quantile(arr, 0.90)), 4),
            "q99": round(float(np.quantile(arr, 0.99)), 4),
            "threshold": th,
            "fp_pct": round(float((arr >= th).mean() * 100), 3),
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 A — 진단기 교정과 정확도
# ═══════════════════════════════════════════════════════════════════════════

N_DIAG = 600  # 시나리오당 에피소드 수
T_DIAG = 1700
N_CAL = 1500  # 정상 교정 표본 수
DELTAS_DIAG = (0.001, 0.002, 0.004)
KAPPAS_DIAG = (0.0002, 0.0004, 0.0008)
STEP_DELAYS = (10, 25, 50)


def _diag_scenarios() -> list[tuple[str, str, dict[str, Any]]]:
    sc: list[tuple[str, str, dict[str, Any]]] = [("null", "NONE", {})]
    for d in DELTAS_DIAG:
        sc.append((f"drift_{d}", "DRIFT", {"delta": d}))
    for k in KAPPAS_DIAG:
        sc.append((f"var_{k}", "VARIANCE", {"kappa": k}))
    for dly in STEP_DELAYS:
        sc.append((f"step_{dly}", "STEP", {"delay": dly}))
    return sc


def diagnose_experiment(seed: int) -> dict[str, Any]:
    # 정상 교정 — 정상 스트림에서 임의 시각들의 통계 분위수
    rng_cal = np.random.default_rng(seed)
    zc = D25.gen_ar1(rng_cal, N_CAL, T_DIAG, PHI)
    tcal = rng_cal.integers(BLK_SPAN, T_DIAG, size=N_CAL)
    calib = diag_null_quantiles(zc, tcal)

    scen_out: dict[str, Any] = {}
    for si, (name, target, kw) in enumerate(_diag_scenarios()):
        rng = np.random.default_rng(seed + 17 * (si + 1))
        z = D25.gen_ar1(rng, N_DIAG, T_DIAG, PHI)
        tt = np.arange(T_DIAG, dtype=float)
        if "delta" in kw:
            z[:, :, 0] += kw["delta"] * tt[None, :]
            times = rng.integers(BLK_SPAN, T_DIAG, size=N_DIAG)
        elif "kappa" in kw:
            s = 1.0 + kw["kappa"] * np.clip(tt - W0, 0.0, None)
            z = z * s[None, :, None]
            times = rng.integers(BLK_SPAN, T_DIAG, size=N_DIAG)
        elif "delay" in kw:
            ts = rng.integers(900, 1400, size=N_DIAG)
            for i in range(N_DIAG):
                z[i, ts[i] :, 0] += 2.0
            times = ts + kw["delay"]
        else:
            times = rng.integers(BLK_SPAN, T_DIAG, size=N_DIAG)

        win = z[:, :W0, :]
        m0 = win.mean(axis=1)
        c = win - m0[:, None, :]
        S0 = np.einsum("nwi,nwj->nij", c, c) / (W0 - 1)
        cs1, cs2 = D25.rolling_sums(z)
        tl, ts_, va = diag_batch(cs1, cs2, times, S0)
        pr = classify(tl, ts_, va)
        dist = {
            PRED_NAMES[k]: round(float((pr == k).mean() * 100), 1) for k in range(4)
        }
        tgt = ["NONE", "DRIFT", "VARIANCE", "STEP"].index(target)
        scen_out[name] = {
            "target": target,
            "pred": dist,
            "accuracy": round(float((pr == tgt).mean() * 100), 1),
            "tlin_median": round(float(np.median(tl)), 2),
            "tstep_median": round(float(np.median(ts_)), 2),
            "var_median": round(float(np.median(va)), 3),
            "n": N_DIAG,
        }
    return {"calibration": calib, "scenarios": scen_out, "n_cal": N_CAL}


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 B — 예산 배분 해부 (트리거 하나에서 STD vs 원인별 계획)
# ═══════════════════════════════════════════════════════════════════════════

N_A = 400
T_A = 1100
T_RIG = 400  # 트리거 시각 (기준선은 창 [0, W0))
DELTA_A = 0.005  # 드리프트 시나리오
KAPPA_A = 0.0006  # 분산 드리프트 시나리오 (스케일 1 + κ(t−W))
STEP_OFF_A = 50  # 트리거 + 50틱에 계단 주입
AMP_A = 2.0
W_PRIOR = W0  # SHRINK 혼합의 사전 표본 수 (26편과 같음)


def _alloc_stream(scen: str, rng: np.random.Generator, n: int, T: int) -> np.ndarray:
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if scen == "drift":
        z[:, :, 0] += DELTA_A * np.clip(tt - W0 + 1.0, 0.0, None)[None, :]
    elif scen == "var":
        s = 1.0 + KAPPA_A * np.clip(tt - W0 + 1.0, 0.0, None)
        z = z * s[None, :, None]
    elif scen == "step":
        z[:, T_RIG + STEP_OFF_A :, 0] += AMP_A
    elif scen != "null":
        raise ValueError(scen)
    return z


def allocation_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for si, scen in enumerate(("null", "drift", "var", "step")):
        rng = np.random.default_rng(seed + 50 * si)
        z = _alloc_stream(scen, rng, N_A, T_A)
        cs1, cs2 = D25.rolling_sums(z)
        m0, inv0 = D26.win_stats(cs1, cs2, W0, W0)  # 기준선 [0, W0)
        S0 = np.linalg.inv(inv0)

        # ── 표준(STD) 계획: HOLD 로 300틱(창 200 + 검증 100) → 후보 창 [T_RIG, T_RIG+W0) 승격
        x = z[:, T_RIG : T_RIG + L0] - m0[:, None, :]
        d2 = np.einsum("nti,nij,ntj->nt", x, inv0, x)
        al_std = d2 > THR
        m_new, inv_new = D26.win_stats(cs1, cs2, T_RIG + W0, W0)
        xp = z[:, T_RIG + L0 : T_RIG + L0 + 300] - m_new[:, None, :]
        al_post_std = np.einsum("nti,nij,ntj->nt", xp, inv_new, xp) > THR
        std = {
            "plan": "STD_HOLD_W200_V100",
            "lead_ticks": L0,
            "lead_alarm_pct": round(float(al_std.mean() * 100), 4),
            "post_alarm_pct": round(float(al_post_std.mean() * 100), 4),
        }
        if scen == "step":
            std["after_step_alarm_pct"] = round(
                float(al_std[:, STEP_OFF_A:].mean() * 100), 4
            )

        # ── 원인별 계획
        if scen == "drift":
            # DRIFT: SHRINK 혼합 w = n/(n+W) 로 200틱 채워 승격, V=0
            al = np.zeros((N_A, W0), dtype=bool)
            for n in range(1, W0 + 1):
                w = n / (n + W_PRIOR)
                s1n = cs1[:, T_RIG + n] - cs1[:, T_RIG]
                mn = s1n / n
                if n == 1:
                    Sn = S0
                else:
                    qn = (cs2[:, T_RIG + n] - cs2[:, T_RIG]) / (n - 1)
                    Sn = np.empty((N_A, D, D))
                    for k, (i, j) in enumerate(zip(*IU)):
                        val = qn[:, k] - s1n[:, i] * s1n[:, j] / ((n - 1) * n)
                        Sn[:, i, j] = val
                        Sn[:, j, i] = val
                mbl = (1 - w) * m0 + w * mn
                Sbl = (1 - w) * S0 + w * Sn
                invbl = np.linalg.inv(Sbl)
                xb = z[:, T_RIG + n] - mbl
                al[:, n - 1] = np.einsum("ni,nij,nj->n", xb, invbl, xb) > THR
            xp2 = z[:, T_RIG + W0 : T_RIG + W0 + 300] - m_new[:, None, :]
            post2 = np.einsum("nti,nij,ntj->nt", xp2, inv_new, xp2) > THR
            cause = {
                "plan": "DRIFT_SHRINK_W200_V0",
                "lead_ticks": W0,
                "lead_alarm_pct": round(float(al.mean() * 100), 4),
                "post_alarm_pct": round(float(post2.mean() * 100), 4),
            }
        elif scen == "var":
            # VARIANCE: 재척도 — 최근 100틱 분산비로 공분산만 곱한다 (리드 타임 0)
            xr = z[:, T_RIG - H_VAR : T_RIG]
            xc = xr - xr.mean(axis=1, keepdims=True)
            tr = np.einsum("nti,nti->n", xc, xc) / (H_VAR - 1)
            varstat = tr / np.trace(S0, axis1=1, axis2=2)
            inv_s = inv0 / varstat[:, None, None]
            xs = z[:, T_RIG : T_RIG + 300] - m0[:, None, :]
            al_var = np.einsum("nti,nij,ntj->nt", xs, inv_s, xs) > THR
            cause = {
                "plan": "VAR_RESCALE_LEAD0",
                "lead_ticks": 0,
                "lead_alarm_pct": 0.0,
                "post_alarm_pct": round(float(al_var.mean() * 100), 4),
                "var_stat_mean": round(float(varstat.mean()), 3),
            }
        elif scen == "step":
            # STEP: 동결 — 기준선을 갈아 끼우지 않는다. 계단 뒤 알람이 그대로 남는다
            cause = {
                "plan": "STEP_FREEZE_LEAD0",
                "lead_ticks": 0,
                "lead_alarm_pct": 0.0,
                "after_step_alarm_pct": round(
                    float(al_std[:, STEP_OFF_A:].mean() * 100), 4
                ),
                "post_alarm_pct": round(
                    float(al_std[:, STEP_OFF_A : STEP_OFF_A + 300].mean() * 100), 4
                ),
            }
        else:  # null → NONE: STD 그대로
            cause = dict(std)
            cause["plan"] = "NONE_STD"
        out[scen] = {"std": std, "cause": cause}
    return {"rows": out, "N": N_A, "T": T_A, "trigger": T_RIG}


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 C — 홀드아웃 보류 뒤 재시도 정책
# ═══════════════════════════════════════════════════════════════════════════

N_R = 300
T_R = 2000
T0_R = 500  # 첫 시도 시작 → 거절 시각 800 = 4W (진단 창 확보)
RETRY_SCEN = ("null", "step_verify", "step_window", "drift_008", "drift_012")
RETRY_POL = ("RESTART", "SLIDE", "EXTEND", "CAUSE")


def _retry_stream(scen: str, rng: np.random.Generator, n: int, T: int) -> np.ndarray:
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if scen == "step_verify":
        z[:, T0_R + W0 :, 0] += 2.0  # 홀드아웃 첫 틱부터 계단
    elif scen == "step_window":
        z[:, T0_R + 20 :, 0] += 2.0  # 후보 창 안에서 계단
    elif scen == "drift_008":
        z[:, :, 0] += 0.008 * tt[None, :]
    elif scen == "drift_012":
        z[:, :, 0] += 0.012 * tt[None, :]
    elif scen != "null":
        raise ValueError(scen)
    return z


def retry_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for si, scen in enumerate(RETRY_SCEN):
        rng = np.random.default_rng(seed + 31 * si)
        z = _retry_stream(scen, rng, N_R, T_R)
        cs1, cs2 = D25.rolling_sums(z)
        grid = list(range(T0_R, T_R - W0 - V0 + 1, V0))
        K = len(grid)
        counts = np.zeros((N_R, K))
        for k, t0 in enumerate(grid):
            m, inv = D26.win_stats(cs1, cs2, t0 + W0, W0)
            x = z[:, t0 + W0 : t0 + W0 + V0] - m[:, None, :]
            counts[:, k] = (np.einsum("nti,nij,ntj->nt", x, inv, x) > THR).sum(axis=1)

        res: dict[str, Any] = {}
        for pol in RETRY_POL:
            promoted = np.zeros(N_R, dtype=bool)
            pt = np.full(N_R, -1, dtype=int)
            attempts = np.zeros(N_R, dtype=int)
            for i in range(N_R):
                k = 0
                n_att = 0
                while k < K:
                    n_att += 1
                    if counts[i, k] <= H_ALLOW:
                        promoted[i] = True
                        pt[i] = grid[k] + W0 + V0
                        break
                    if pol == "RESTART":
                        k = k + 3  # 300틱 뒤 새 창
                    elif pol == "SLIDE":
                        k = k + 1  # 창을 V=100 만큼 밀기
                    elif pol == "EXTEND":
                        # 같은 후보로 다음 V 블록을 본다(조용한 블록이 나오면 승격)
                        t0 = grid[k]
                        b = 1
                        ok = False
                        while b <= 10:
                            s0 = t0 + W0 + b * V0
                            if s0 + V0 > T_R:
                                break
                            m, inv = D26.win_stats(cs1, cs2, t0 + W0, W0, np.array([i]))
                            xb = z[i : i + 1, s0 : s0 + V0] - m[:, None, :]
                            cnt = int(
                                (np.einsum("nti,nij,ntj->nt", xb, inv, xb) > THR).sum()
                            )
                            if cnt <= H_ALLOW:
                                promoted[i] = True
                                pt[i] = s0 + V0
                                ok = True
                                break
                            b += 1
                        break
                    else:  # CAUSE — 거절 시점에 원인 재진단
                        t_ref = grid[k] + W0 + V0
                        m, inv = D26.win_stats(
                            cs1, cs2, grid[k] + W0, W0, np.array([i])
                        )
                        S = np.linalg.inv(inv)
                        tl, tst, va = diag_batch(
                            cs1[i : i + 1], cs2[i : i + 1], t_ref, S
                        )
                        pred = int(classify(tl, tst, va)[0])
                        if pred == PRED_STEP:  # 계단 — 동결
                            promoted[i] = False
                            break
                        if pred == PRED_DRIFT:  # 드리프트 — 보류를 무시하고 승격
                            promoted[i] = True
                            pt[i] = t_ref
                            break
                        k = k + 3  # 그 밖 — 새 창
                attempts[i] = n_att
            res[pol] = {
                "promoted_pct": round(float(promoted.mean() * 100), 1),
                "median_ticks": round(float(np.median(pt[promoted])) - T0_R, 1)
                if promoted.any()
                else None,
                "mean_attempts": round(float(attempts.mean()), 2),
            }
        out[scen] = res
    return {"rows": out, "N": N_R, "T": T_R, "t0": T0_R, "grid": [grid[0], grid[-1]]}


# ═══════════════════════════════════════════════════════════════════════════
# 5. 실험 D — 폐루프: 정책 × 시나리오
# ═══════════════════════════════════════════════════════════════════════════

T_C = 4800
N_C = 60
VAR_DRIFT_END = 1.5  # 스케일 1 → 1.5 (26편과 같음)
STEP_T_C = (2000, 2600)
STEP_CLEAR_T = (1800, 2400)
STEP_CLEAR_LEN = 800
LOOP_SCEN = ("null", "drift_002", "drift_004", "var_drift", "step", "step_clear")
LOOP_POL = (
    "NEVER",
    "FIXED_PROACTIVE",
    "ADAPT_PROACTIVE",
    "CAUSE_NO_FREEZE",
    "CAUSE_NO_PLAN",
    "CAUSE",
)
FLAGS = {
    "NEVER": dict(never=True, adapt=False, cause=False, freeze=False, plan=False),
    "FIXED_PROACTIVE": dict(
        never=False, adapt=False, cause=False, freeze=False, plan=False
    ),
    "ADAPT_PROACTIVE": dict(
        never=False, adapt=True, cause=False, freeze=False, plan=False
    ),
    "CAUSE_NO_FREEZE": dict(
        never=False, adapt=True, cause=True, freeze=False, plan=True
    ),
    "CAUSE_NO_PLAN": dict(never=False, adapt=True, cause=True, freeze=True, plan=False),
    "CAUSE": dict(never=False, adapt=True, cause=True, freeze=True, plan=True),
}
WARM = 4 * W0  # 진단·드리프트 추정기 준비 구간
PLAN_STD, PLAN_SHRINK = 0, 1


def loop_stream(
    scen: str, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    z = D25.gen_ar1(rng, n, T_C, PHI)
    tt = np.arange(T_C, dtype=float)
    step_t = np.full(n, -1, dtype=int)
    clear_t = None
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
    elif scen != "null":
        raise ValueError(scen)
    return z, step_t, clear_t


def run_policy(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """정책 하나를 폐루프로 실행한다.

    상태: ACTIVE(0) · COLLECT(1) · VERIFY(2) · FROZEN(3).
    모든 정책에서 기준선은 항상 켜져 있다(폐기 EVICT 없음 — 26편의 선택지).
    STD 계획은 창 W0=200 + 홀드아웃 V0=100(h=1 허용), 거절 시 RESTART.
    CAUSE 계열은 CHECK_C=25틱마다 진단해 STEP→동결, DRIFT→SHRINK·V0, VARIANCE→재척도.
    """
    N, T, _ = z.shape
    fl = FLAGS[policy]
    cs1, cs2 = D25.rolling_sums(z)
    m0, inv0 = D26.win_stats(cs1, cs2, W0, W0)
    S0 = np.linalg.inv(inv0)

    m_act = m0.copy()
    S_act = S0.copy()
    inv_act = inv0.copy()
    t_est = np.full(N, W0)
    phase = np.zeros(N, dtype=int)
    plan = np.zeros(N, dtype=int)  # 0 STD, 1 DRIFT(SHRINK·V0)
    last_pred = np.zeros(N, dtype=int)
    collect_start = np.zeros(N, dtype=int)
    verify_cnt = np.zeros(N, dtype=int)
    verify_alarms = np.zeros(N, dtype=int)
    clear_cnt = np.zeros(N, dtype=int)
    cand_m = np.zeros((N, D))
    cand_inv = np.zeros((N, D, D))
    cand_t_est = np.zeros(N, dtype=int)
    promotions = np.zeros(N, dtype=int)
    refusals = np.zeros(N, dtype=int)
    rescales = np.zeros(N, dtype=int)
    first_prom_after_clear = np.full(N, -1, dtype=int)
    alarms = np.zeros((N, T), dtype=bool)
    alarm_cnt = 0
    freeze_ticks = 0
    duty_ticks = 0
    age_sum = 0.0
    age_n = 0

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
            tl, tst, va = diag_batch(cs1, cs2, t, S_act)
            pred = classify(tl, tst, va)
            # 최근 50틱 평균이 기준선 밖인가 (분산비로 보정한 χ²₆)
            xbar = (cs1[:, t] - cs1[:, t - CLEAR_Q]) / CLEAR_Q
            dd = xbar - m_act
            qcl = (CLEAR_Q / V_Q) * np.einsum("ni,nij,nj->n", dd, inv_act, dd)
            qcl = qcl / np.maximum(va, 1.0)
            last_pred = pred
            if fl["freeze"]:
                fz = (pred == PRED_STEP) & (phase != 3) & (qcl >= THR)
                if fz.any():
                    phase[fz] = 3
                    clear_cnt[fz] = 0
            if fl["plan"]:
                vr = (pred == PRED_VAR) & (phase == 0)
                if vr.any():
                    idx = np.where(vr)[0]
                    # 분산 재척도 — 공분산만 현 스케일로 곱한다(리드 타임 0)
                    S_act[idx] = S_act[idx] * va[idx][:, None, None]
                    inv_act[idx] = inv_act[idx] / va[idx][:, None, None]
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

        # 5) 일정 트리거 — 나이가 a_t − L0 에 닿으면 창을 채우기 시작
        ages = t - (t_est - W0 / 2.0)
        trig = (phase == 0) & (ages >= a_t - L0)
        if trig.any():
            idx = np.where(trig)[0]
            phase[idx] = 1
            collect_start[idx] = t
            if fl["plan"]:
                plan[idx] = np.where(
                    last_pred[idx] == PRED_DRIFT, PLAN_SHRINK, PLAN_STD
                )
            else:
                plan[idx] = PLAN_STD

        # 6) COLLECT 완료 → STD 는 VERIFY, SHRINK(V=0) 는 바로 승격
        col = (phase == 1) & ((t - collect_start) >= W0)
        if col.any():
            idx = np.where(col)[0]
            cm, cinv = D26.win_stats(cs1, cs2, t, W0, idx)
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

        # 7) VERIFY 완료 → 승격 / 거절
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
                step_rf = (
                    rf[last_pred[rf] == PRED_STEP]
                    if fl["freeze"]
                    else np.array([], dtype=int)
                )
                if len(step_rf):
                    phase[step_rf] = 3
                    clear_cnt[step_rf] = 0
                rest = np.setdiff1d(rf, step_rf, assume_unique=False)
                drift_rf = (
                    rest[last_pred[rest] == PRED_DRIFT]
                    if fl["plan"]
                    else np.array([], dtype=int)
                )
                if len(drift_rf):
                    # 드리프트 때문에 난 거절 — 후보를 그대로 승격
                    m_act[drift_rf] = cand_m[drift_rf]
                    inv_act[drift_rf] = cand_inv[drift_rf]
                    S_act[drift_rf] = np.linalg.inv(cand_inv[drift_rf])
                    t_est[drift_rf] = cand_t_est[drift_rf]
                    promotions[drift_rf] += 1
                restart = np.setdiff1d(rest, drift_rf, assume_unique=False)
                phase[restart] = 0

    total = N * (T - W0)
    res: dict[str, Any] = {
        "policy": policy,
        "alarm_pct": round(alarm_cnt / total * 100, 4),
        "promotions_per_episode": round(float(promotions.mean()), 2),
        "refusals_per_episode": round(float(refusals.mean()), 2),
        "rescales_per_episode": round(float(rescales.mean()), 2),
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
    return res


def loop_experiment(seed: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(LOOP_SCEN):
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t = loop_stream(scen, rng, N_C)
        for policy in LOOP_POL:
            r = run_policy(z, step_t if step_t[0] >= 0 else None, policy, clear_t)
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
# 6. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 271001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())

    dg = diagnose_experiment(seed + 100)
    al = allocation_experiment(seed + 200)
    rt = retry_experiment(seed + 300)
    lp = loop_experiment(seed + 400)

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
            "allocation": seed + 200,
            "retry": seed + 300,
            "loop": seed + 400,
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
            "age_at_promotion": AGE_AT_PROMOTION,
            "blk_l": BLK_L,
            "blk_b": BLK_B,
            "h_var": H_VAR,
            "check_c": CHECK_C,
            "th_step": TH_STEP,
            "th_var": TH_VAR,
            "th_drift": TH_DRIFT,
            "clear_q": CLEAR_Q,
            "clear_thr": round(CLEAR_THR, 2),
            "clear_hold": CLEAR_HOLD,
            "h_allow": H_ALLOW,
            "v_blk": round(V_BLK, 4),
            "v_w": round(V_W, 4),
            "rinv00": round(RINV00, 4),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "N_DIAG": N_DIAG,
                "T_DIAG": T_DIAG,
                "N_CAL": N_CAL,
                "N_A": N_A,
                "T_A": T_A,
                "N_R": N_R,
                "T_R": T_R,
                "N_C": N_C,
                "T_C": T_C,
                "n_policies": len(LOOP_POL),
                "n_scenarios": len(LOOP_SCEN),
            },
        },
        "samples": {
            "diagnose": len(_diag_scenarios()) * N_DIAG + N_CAL,
            "allocation": N_A * (T_A - W0) * 4,
            "retry": N_R * 5,
            "loop_ticks": len(LOOP_POL) * len(LOOP_SCEN) * N_C * (T_C - W0),
        },
        "determinism": fp,
        "diagnose": dg,
        "allocation": al,
        "retry": rt,
        "loop": lp,
        "runtime_s": round(runtime, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=271001)
    args = ap.parse_args()
    res = run_all(args.seed)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out}")
    print(
        "calibration",
        {
            k: (v["q99"], v["threshold"], v["fp_pct"])
            for k, v in res["diagnose"]["calibration"].items()
        },
    )
    for name, s in res["diagnose"]["scenarios"].items():
        print(f"diag {name:<16} acc {s['accuracy']:5.1f} {s['pred']}")
    for scen, r in res["allocation"]["rows"].items():
        print(
            f"alloc {scen:<6} std lead {r['std']['lead_ticks']} {r['std']['lead_alarm_pct']:7.3f} post {r['std']['post_alarm_pct']:7.3f} | cause {r['cause']['plan']:<22} lead {r['cause']['lead_ticks']} {r['cause']['lead_alarm_pct']:7.3f} post {r['cause']['post_alarm_pct']:7.3f}"
        )
    for scen, r in res["retry"]["rows"].items():
        print(
            "retry",
            scen,
            {p: (v["promoted_pct"], v["median_ticks"]) for p, v in r.items()},
        )
    for r in res["loop"]["rows"]:
        print(
            f"{r['scenario']:<11} {r['policy']:<17} alarm {r['alarm_pct']:7.4f} prom {r['promotions_per_episode']:5.2f} ref {r['refusals_per_episode']:4.2f} duty {r['duty_pct']:5.1f} frz {r['freeze_pct']:5.2f} det {r.get('detect_200_pct')} late {r.get('late_alarm_pct')} rearm {r.get('rearm_ticks_median')} post {r.get('post_clear_alarm_pct')}"
        )


if __name__ == "__main__":
    main()
