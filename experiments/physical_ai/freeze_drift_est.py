"""동결 중 드리프트 성분 분리 추정 · 분할 재동결 (로봇 QA #29).

28편은 드리프트 위 계단을 DRIFT_STEP 으로 읽어 동결하고, 동결에 수명 F(1200틱)를 붙여
재동결하도록 했다 — 계단 가시성은 유지하면서 영구 동결의 알람 부풂(32~35 %)을 13.86 % 로
줄였다. 하지만 28편의 한계 절에 남긴 두 구멍이 그대로 있었다.

  ① 동결 중 알람이 드리프트만큼 부푼다. 동결은 기준선을 계단 앞 수준에 묶어 두므로
     계단(+2σ) 위로 드리프트(δ=0.002)가 계속 쌓인다 — 300~600틱 알람이 순수 계단
     4.53 % 에서 39.16 % 로, 전체 알람이 13.86 %(드리프트 단독 0.24 % 의 58배)까지
     오른다. 동결 중 기준선을 드리프트 추정 기울기로 따라 옮기는 변형은 28편에서 이미
     거절했다 — 추정기(3W 이동평균 차분)가 계단 자체를 기울기로 읽어(순수 계단에서
     계단/600) 계단을 서서히 흡수했다.

  ② 재동결 창(최근 W=200틱)이 두 번째 계단과 겹치면 그 창이 계단 양쪽을 섞어 새 기준선이
     두 번째 계단의 일부(창 안 계단 비율만큼)를 흡수한다. 28편 step_two(gap 1,600틱)에서도
     동결이 늦게 걸린 한 스트림이 이 경계에 걸려 두 번째 계단 검출이 98.33 % 에 그쳤다.

이번 편은 두 가지를 고친다.

  A. 동결 중 드리프트 성분만 따로 추정 — 마지막 800틱을 10틱 블록 80개로 나눠 변화점 c
     하나를 허용한 **평행선 회귀** U_b = α + β·x_b + γ·1[b ≥ c] 를 적는다. 절편 이동 γ 가
     계단을 먹으므로 공통 기울기 β 는 계단에 오염되지 않은 드리프트 성분이다(변화점을
     뺀 두 토막의 기울기를 하나로 묶은 것 — 후보 c 4..76 블록 중 잔차가 최소인 곳).
     기울기 증거 T_slope = x_cᵀx_c · βᵀΣ⁻¹β 가 게이트 임계값(정상 99.5 % 분위)을 넘을
     때만 동결 기준선을 변화점 앞 직선의 연장선으로 옮긴다 — 계단은 그대로 남기고
     기울기만 따라간다. 게이트가 꺼져 있으면(순수 계단) 28편과 똑같이 기준선을 묶어 둔다.

  B. 분할 재동결 가드 — 재동결 시점에 창 [t−W, t) 를 10틱 블록 20개로 나눠 블록 경계
     c=4..16(양쪽 40틱 이상)에서 두 토막 평균 차의 마할라노비스 T_split(c) =
     (dᵀR⁻¹d)/(1/c + 1/(20−c)) 를 최대로 하는 변화점을 찾는다. 최댓값이 임계값을 넘으면
     창이 변화를 품고 있으므로 재동결 창을 그 변화점 앞으로 밀어([cp−W, cp)) 계단 전
     수준으로 재동결하고 동결 수명을 다시 센다 — 두 번째 계단이 기준선에 흡수되지 않고
     다음 수명 동안 가시성을 유지한다.

실험은 28편 모듈(`compound_refreeze`)의 분포 도우미·AR(1) 생성기·창 통계·5분류 진단기
(`diag28`)·폐루프(`run_policy28`)를 그대로 확장해 쓰고, 고정 시드 6성분 표준화 잔차
[위치 x·y · 속도 x·y · 토크 · 접촉] AR(1) φ=0.3 합성 스트림만 쓴다(실기 로봇·GPU 월드모델
측정값 없음).

실행:
    python3 experiments/physical_ai/freeze_drift_est.py --json reports/physical-ai-day29/run.json
    python3 experiments/physical_ai/gate29.py --json reports/physical-ai-day29/run.json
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
from experiments.physical_ai import (  # noqa: E402 - sys.dont_write_bytecode 설정 뒤 부트스트랩 임포트
    compound_refreeze as C28,
)

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = C28.W0  # 200 — 기준선 창
V0 = C28.V0  # 100 — 홀드아웃 검증
L0 = C28.L0  # 300 — 표준 리드 타임
THR = C28.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = C28.A_MIN
A_MAX = C28.A_MAX
A_STAR_CONST = C28.A_STAR_CONST

BLK_L = C28.BLK_L  # 10
BLK_B = C28.BLK_B  # 80
BLK_SPAN = C28.BLK_SPAN  # 800
G_BLK = C28.G_BLK  # 블록 평균을 R-공분산 단위로 되돌리는 배율 2.4007
TH_STEP = C28.TH_STEP  # 20.0
TH_DRIFT = C28.TH_DRIFT  # 20.0
TH_KINK = C28.TH_KINK  # 30.0
TH_SLOPE = C28.TH_SLOPE  # 20.0
TH_VAR = C28.TH_VAR  # 1.30
CHECK_C = C28.CHECK_C  # 25
CLEAR_Q = C28.CLEAR_Q  # 50
CLEAR_HOLD = C28.CLEAR_HOLD  # 2
H_ALLOW = C28.H_ALLOW  # 1
C_FRESH = C28.C_FRESH  # 68
COMP_CONFIRM = C28.COMP_CONFIRM  # 2
X_BLK = C28.X_BLK  # 블록 인덱스 — 평균 0, 평균 제곱 1
CLEAR_THR = C28.CLEAR_THR

# ── A. 평행선 회귀(변화점 하나 + 공통 기울기) ──────────────────────────────
C_GRID = np.arange(4, 77)  # 변화점 후보 블록 c (앞뒤 최소 4블록 = 40틱씩)
_B = np.arange(BLK_B, dtype=float)
_SX = float(np.sqrt(((_B - _B.mean()) ** 2).mean()))  # 23.0922 — x 단위의 블록 환산
_S0 = np.zeros((len(C_GRID), BLK_B))
_XC = np.zeros((len(C_GRID), BLK_B))
_BCO = np.zeros(len(C_GRID))
_NS0 = np.zeros(len(C_GRID))
_NXC = np.zeros(len(C_GRID))
for _j, _c in enumerate(C_GRID):
    _s = (_B >= _c).astype(float)
    _s -= _s.mean()  # 중심화된 계단 지시자 s0
    _bco = float((X_BLK @ _s) / (_s @ _s))
    _xc = X_BLK - _bco * _s  # x 를 [1, s0] 에 직교화한 잔차 — 기울기 방향
    _S0[_j] = _s
    _XC[_j] = _xc
    _BCO[_j] = _bco
    _NS0[_j] = float(_s @ _s)
    _NXC[_j] = float(_xc @ _xc)
del _j, _c, _s, _bco, _xc

# 통계 단위: x 한 단위가 블록 _SX 개 = _SX*BLK_L 틱, 블록 평균은 G_BLK 배로 스케일됨
Z_PER_X = _SX * BLK_L * G_BLK  # 554.2 — x-기울기 → z/틱
X_AT_WINDOW_END = (
    BLK_B - 0.5 - 0.5 - (BLK_B - 1) / 2.0
) / _SX  # 1.7348 — 창 끝의 x 좌표
T_CENTER_FROM_END = BLK_SPAN - (
    (BLK_B - 1) / 2.0 * BLK_L + BLK_L / 2.0 - 0.5
)  # 400.5 — x=0(블록 39.5 중심) 시각이 창 끝보다 앞선 틱
# (블록 k 중심 = 창 시작 + 10k + 4.5 틱, x=0 은 블록 39.5 중심 = 창 시작 + 399.5 = 창 끝 − 400.5)

# ── B. 분할 재동결 가드 — 200틱 창(10틱 블록 20개)의 블록 경계 검정 ──────────
SPLIT_BLOCKS = 20  # W0 / BLK_L
SPLIT_GRID = np.arange(4, 17)  # 창 앞에서부터의 블록 경계 c (양쪽 40틱 이상)
TH_TRACK = 32.0  # 기울기 게이트 — 정상 2,000표본 99.5 % 분위 31.98 (오탐 0.5 %)
TH_JUMP = 1.5  # 절편 이동(계단) 증거 — 정상 99.5 % 분위 1.10 (1200표본)
TH_SPLIT = 31.0  # 창 분할 검정 — 정상 최댓값 q995 26.4(4,000표본) 위. 정상 0.3 % · 드리프트 0.5 % 오탐
TRACK_MODES = (None, "seg", "naive")

# ── C. 폐루프 정책 ──────────────────────────────────────────────────────────
FLAGS29: dict[str, dict[str, Any]] = {
    # 28편 기준선 — 추적 없음 · 분할 가드 없음 (run_policy28 과 같은 경로)
    "CAUSE_K_F1200": dict(
        cause=True, cause_k=True, lifetime=1200, track=None, gate=None, split=False
    ),
    # 동결 중 드리프트 추적(게이트 있음) — 재동결은 28편과 같은 전체 창
    "TRACK_F1200": dict(
        cause=True, cause_k=True, lifetime=1200, track="seg", gate=TH_TRACK, split=False
    ),
    # 추적 + 분할 재동결 가드
    "TRACK_SPLIT_F1200": dict(
        cause=True, cause_k=True, lifetime=1200, track="seg", gate=TH_TRACK, split=True
    ),
    # 게이트 없이 항상 추적 — 잡음 기울기의 비용 확인용
    "TRACK_NG_F1200": dict(
        cause=True, cause_k=True, lifetime=1200, track="seg", gate=None, split=False
    ),
    # 28편이 거절한 3W 이동평균 차분 추적 — 계단 흡수 확인용
    "NAIVE_F1200": dict(
        cause=True, cause_k=True, lifetime=1200, track="naive", gate=None, split=False
    ),
}

# 28편과 같은 시나리오 순서(같은 씨드 → 같은 스트림) — 앞 8개가 28편 loop_stream 그대로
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
    "CAUSE_K_F1200",
    "TRACK_F1200",
    "TRACK_SPLIT_F1200",
    "TRACK_NG_F1200",
    "NAIVE_F1200",
)
T_C = C28.T_C  # 4800
N_C = C28.N_C  # 60
WARM = C28.WARM  # 800
DRIFT_STEP_D = C28.DRIFT_STEP_D  # 0.002
STEP_TWO_T = C28.STEP_TWO_T  # (1800, 2200)
STEP_TWO_GAP = C28.STEP_TWO_GAP  # 1600

BOUNDARY_GAPS = (1000, 1100, 1200, 1300, 1400, 1500)
BOUNDARY_POL = ("CAUSE_K_F1200", "TRACK_F1200", "TRACK_SPLIT_F1200")


# ═══════════════════════════════════════════════════════════════════════════
# 1. 추정기 — 변화점 하나를 허용한 평행선 회귀 기울기
# ═══════════════════════════════════════════════════════════════════════════


def seg_slope(cs1: np.ndarray, ts) -> dict[str, np.ndarray]:
    """마지막 800틱의 블록 평균 U(m, 80, 6) 에 U_b = α + β·x_b + γ·1[b ≥ c] 를 적는다.

    후보 c 4..76 중 잔차 제곱합이 최소인 곳을 고르고(c*), 공통 기울기 β 를 돌려준다.
    절편 이동 γ 가 계단을 먹으므로 β 는 계단에 오염되지 않은 드리프트 성분이다.

    반환(모두 길이 m):
      beta      (m,6)  기울기 — z 단위 / 틱 (정규화 잔차의 한계 표준편차 기준)
      alpha_pre (m,6)  변화점 앞 직선의 절편 — x=0 시각(창 끝 − 400.5틱)의 z 수준
      line_t    (m,6)  변화점 앞 직선을 창 끝 시각 t 로 연장한 수준
      jump      (m,6)  추정한 계단 크기(적합 절편 이동) z 단위
      tstat     (m,)   기울기 증거 T_slope = x_cᵀx_c · βᵀΣ⁻¹β (선택 편향 포함 — 경험 분위수로 교정)
      cstar     (m,)   고른 변화점 블록 c*
      se        (m,6)  기울기 표준오차 z/틱 — sqrt(diag(Σ))/nXC/Z_PER_X
      beta_plain (m,6) 변화점 없이 선형만 적합한 기울기 — 창에 계단이 없을 때 갱신용
      jump_ev   (m,)   절편 이동의 마할라노비스 크기 jumpᵀR⁻¹jump — 창 안 계단 증거
    """
    U = C28._blocks(cs1, ts)
    m = U.shape[0]
    mean = U.mean(axis=1, keepdims=True)
    U0 = U - mean
    tot = (U0**2).sum(axis=(1, 2))
    gam = np.einsum("cb,mbk->mck", _S0, U0) / _NS0[None, :, None]
    bet = np.einsum("cb,mbk->mck", _XC, U0) / _NXC[None, :, None]
    sse = (
        tot[:, None]
        - _NS0[None, :] * (gam**2).sum(axis=2)
        - _NXC[None, :] * (bet**2).sum(axis=2)
    )
    j = sse.argmin(axis=1)
    ar = np.arange(m)
    c_star = C_GRID[j]
    gam_s = gam[ar, j]
    bet_s = bet[ar, j]
    s0_s = _S0[j]
    xc_s = _XC[j]
    res = (
        U0 - s0_s[:, :, None] * gam_s[:, None, :] - xc_s[:, :, None] * bet_s[:, None, :]
    )
    Sig = np.einsum("mbi,mbj->mij", res, res) / (BLK_B - 3)
    sol = np.linalg.solve(Sig, bet_s[:, :, None])[:, :, 0]
    tstat = _NXC[j] * (bet_s * sol).sum(axis=1)
    beta = bet_s / Z_PER_X
    shift = gam_s - _BCO[j][:, None] * bet_s
    alpha_pre = (mean[:, 0, :] - shift * ((BLK_B - c_star)[:, None] / BLK_B)) / G_BLK
    jump = shift / G_BLK
    se = (
        np.sqrt(np.maximum(np.diagonal(Sig, axis1=1, axis2=2), 1e-12))
        / np.sqrt(_NXC[j])[:, None]
        / Z_PER_X
    )
    line_t = alpha_pre + beta * T_CENTER_FROM_END
    beta_plain = np.einsum("b,mbk->mk", X_BLK, U0) / BLK_B / Z_PER_X
    jump_ev = np.einsum("ni,ij,nj->n", jump, R_INV, jump)
    return {
        "beta": beta,
        "alpha_pre": alpha_pre,
        "line_t": line_t,
        "jump": jump,
        "tstat": tstat,
        "cstar": c_star,
        "se": se,
        "beta_plain": beta_plain,
        "jump_ev": jump_ev,
    }


def naive_track(cs1: np.ndarray, t: int, W: int = W0) -> tuple[np.ndarray, np.ndarray]:
    """28편 적응 만료의 3W 이동평균 차분(dhat)을 6성분 벡터 기울기와 현재 수준으로.

    nv = (m([t−W,t)) − m([t−4W,t−3W))) / (3W), level_t = m([t−W,t)) + nv·W/2.
    순수 계단(+2σ)이면 m1 이 계단을 먹어 nv ≈ 2σ/600, level_t ≈ 2.33σ — 계단을 흡수한다.
    """
    m1 = (cs1[:, t] - cs1[:, t - W]) / W
    m2 = (cs1[:, t - 3 * W] - cs1[:, t - 4 * W]) / W
    nv = (m1 - m2) / (3 * W)
    return nv, m1 + nv * (W / 2.0)


def split_stat(cs1: np.ndarray, ts, W: int = W0) -> tuple[np.ndarray, np.ndarray]:
    """재동결 창 [t−W, t) 의 블록 경계 변화점 검정.

    10틱 블록 20개(각자 R-공분산 단위로 스케일)에서 경계 c=4..16 마다 두 토막 평균 차
    d = mean(V[c:]) − mean(V[:c]) 의 T_c = (dᵀR⁻¹d)/(1/c + 1/(SPLIT_BLOCKS−c)).
    반환: 최댓값 T_max(m,), 최댓값 경계 c*(m,) — 창 시작부터의 블록 수.
    """
    ts_b = np.broadcast_to(np.asarray(ts, dtype=int), (cs1.shape[0],))
    U = C28._blocks(cs1, ts_b)
    V = U[:, BLK_B - SPLIT_BLOCKS :, :]
    m = V.shape[0]
    Tmax = np.zeros(m)
    cbest = np.zeros(m, dtype=int)
    for c in SPLIT_GRID:
        d = V[:, c:, :].mean(axis=1) - V[:, :c, :].mean(axis=1)
        q = np.einsum("mi,ij,mj->m", d, R_INV, d)
        T = q / (1.0 / c + 1.0 / (SPLIT_BLOCKS - c))
        upd = T > Tmax
        Tmax[upd] = T[upd]
        cbest[upd] = c
    return Tmax, cbest


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 A — 기울기 추정기 교정과 정확도 (계단 오염 · 게이트)
# ═══════════════════════════════════════════════════════════════════════════

N_SLOPE = 600
N_SLOPE_NULL = 1000  # × 2 씨드 = 정상 2,000표본
T_SLOPE = 1700
T_OBS_SLOPE = 1300  # 창 [500, 1300) — 계단은 1100~1250

SLOPE_SCEN: list[tuple[str, dict[str, Any]]] = [
    ("null", {}),
    ("step_2", {"amp": 2.0}),
    ("step_3", {"amp": 3.0}),
    ("drift_001", {"delta": 0.001}),
    ("drift_002", {"delta": 0.002}),
    ("drift_004", {"delta": 0.004}),
    ("d002_step2", {"delta": 0.002, "amp": 2.0}),
    ("d004_step2", {"delta": 0.004, "amp": 2.0}),
]


def _slope_stream(kw: dict[str, Any], seed: int, n: int, T: int):
    rng = np.random.default_rng(seed)
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if "delta" in kw:
        z[:, :, 0] += kw["delta"] * tt[None, :]
    if "amp" in kw:
        tstep = rng.integers(1100, 1250, size=n)
        for i in range(n):
            z[i, tstep[i] :, 0] += kw["amp"]
    return z


def slope_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {"scenarios": {}, "calibration": {}}
    # 정상 분포에서 게이트 문턱 교정(2000표본 — null 1,500 + 다른 씨드)
    nulls = []
    for k in range(2):
        z = D25.gen_ar1(
            np.random.default_rng(seed + 900 + k), N_SLOPE_NULL, T_SLOPE, PHI
        )
        cs1, _ = D25.rolling_sums(z)
        r = seg_slope(cs1, T_OBS_SLOPE)
        nulls.append(r["tstat"])
    nt = np.concatenate(nulls)
    out["calibration"] = {
        "n": int(len(nt)),
        "q50": round(float(np.quantile(nt, 0.50)), 2),
        "q90": round(float(np.quantile(nt, 0.90)), 2),
        "q99": round(float(np.quantile(nt, 0.99)), 2),
        "q995": round(float(np.quantile(nt, 0.995)), 2),
        "q999": round(float(np.quantile(nt, 0.999)), 2),
        "threshold": TH_TRACK,
        "fp_pct": round(float((nt >= TH_TRACK).mean() * 100), 2),
    }
    for si, (name, kw) in enumerate(SLOPE_SCEN):
        z = _slope_stream(kw, seed + 31 * (si + 1), N_SLOPE, T_SLOPE)
        cs1, _ = D25.rolling_sums(z)
        r = seg_slope(cs1, T_OBS_SLOPE)
        nv, lvl = naive_track(cs1, T_OBS_SLOPE)
        true = kw.get("delta", 0.0)
        b0 = r["beta"][:, 0]
        out["scenarios"][name] = {
            "beta0_median": round(float(np.median(b0)), 5),
            "beta0_rmse": round(float(np.sqrt(np.mean((b0 - true) ** 2))), 5),
            "se_median": round(float(np.median(r["se"][:, 0])), 5),
            "tstat_median": round(float(np.median(r["tstat"])), 1),
            "tstat_q90": round(float(np.quantile(r["tstat"], 0.90)), 1),
            "gate_on_pct": round(float((r["tstat"] >= TH_TRACK).mean() * 100), 1),
            "jump0_median": round(float(np.median(r["jump"][:, 0])), 2),
            "cstar_median": int(np.median(r["cstar"])),
            "naive0_median": round(float(np.median(nv[:, 0])), 5),
            "naive_level0_median": round(float(np.median(lvl[:, 0])), 2),
            "n": N_SLOPE,
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 B — 재동결 창 분할 검정 (문턱 교정 · 위치별 검출력)
# ═══════════════════════════════════════════════════════════════════════════

N_SPLIT_NULL = 1500
N_SPLIT_POS = 400
T_SPLIT = 1500
T_OBS_SPLIT = 1250  # 창 [1050, 1250)
SPLIT_POS = (4, 6, 8, 10, 12, 14, 16, 18)


def split_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    z = D25.gen_ar1(np.random.default_rng(seed), N_SPLIT_NULL, T_SPLIT, PHI)
    cs1, _ = D25.rolling_sums(z)
    Tm, cb = split_stat(cs1, np.full(N_SPLIT_NULL, T_OBS_SPLIT))
    out["null"] = {
        "n": N_SPLIT_NULL,
        "q50": round(float(np.quantile(Tm, 0.50)), 1),
        "q90": round(float(np.quantile(Tm, 0.90)), 1),
        "q99": round(float(np.quantile(Tm, 0.99)), 1),
        "q995": round(float(np.quantile(Tm, 0.995)), 1),
        "q999": round(float(np.quantile(Tm, 0.999)), 1),
        "threshold": TH_SPLIT,
        "fp_pct": round(float((Tm >= TH_SPLIT).mean() * 100), 2),
    }
    # 선형 드리프트만 있는 창 — 분할 검정이 드리프트에 오탐하지 않는가
    z = D25.gen_ar1(np.random.default_rng(seed + 1), 600, T_SPLIT, PHI)
    z[:, :, 0] += 0.002 * np.arange(T_SPLIT, dtype=float)[None, :]
    cs1, _ = D25.rolling_sums(z)
    Td, _ = split_stat(cs1, np.full(600, T_OBS_SPLIT))
    out["drift_window"] = {
        "n": 600,
        "tstat_median": round(float(np.median(Td)), 1),
        "tstat_q99": round(float(np.quantile(Td, 0.99)), 1),
        "fp_pct": round(float((Td >= TH_SPLIT).mean() * 100), 2),
    }
    # 위치별 검출력 — 창 시작에서 c0 블록 뒤에 계단 +amp (창 끝까지 20−c0 블록)
    power: dict[str, Any] = {}
    for amp in (2.0, 3.0):
        rows = {}
        for c0 in SPLIT_POS:
            rng = np.random.default_rng(seed + 100 + c0 + int(amp * 10))
            n = N_SPLIT_POS
            z = D25.gen_ar1(rng, n, T_SPLIT, PHI)
            for i in range(n):
                z[i, (T_OBS_SPLIT - W0) + c0 * BLK_L :, 0] += amp
            cs1, _ = D25.rolling_sums(z)
            Tp, cbp = split_stat(cs1, np.full(n, T_OBS_SPLIT))
            ok = Tp >= TH_SPLIT
            rows[str(c0)] = {
                "post_ticks": (SPLIT_BLOCKS - c0) * BLK_L,
                "tstat_median": round(float(np.median(Tp)), 1),
                "detect_pct": round(float(ok.mean() * 100), 1),
                "cstar_median": int(np.median(cbp[ok])) if ok.any() else None,
            }
        power[f"amp_{amp:.0f}"] = rows
    out["power"] = power
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 C — 폐루프: 추적 · 분할 재동결 가드
# ═══════════════════════════════════════════════════════════════════════════


def loop_stream29(scen: str, rng: np.random.Generator, n: int):
    """28편 loop_stream + gap 지정 step_two_g<gap> 시나리오."""
    if scen.startswith("step_two_g"):
        gap = int(scen.split("_g")[1])
        z = D25.gen_ar1(rng, n, T_C, PHI)
        t1 = rng.integers(STEP_TWO_T[0], STEP_TWO_T[1], size=n)
        t2 = t1 + gap
        for i in range(n):
            z[i, t1[i] :, 0] += 2.0
            if t2[i] < T_C:
                z[i, t2[i] :, 0] += 2.0
        return z, t1, None, t2
    return C28.loop_stream(scen, rng, n)


def run_policy29(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """28편 run_policy28 의 확장 — 동결 중 드리프트 추적(track)과 분할 재동결 가드(split).

    track=None · split=False 이면 28편과 같은 경로(같은 수치)를 돈다.
    track="seg"  → 체크마다 seg_slope 로 기울기·변화점 앞 수준을 적고, 게이트를 넘으면
                   동결 기준선을 그 직선의 연장선으로 옮긴다(변화점 앞 직선 연속).
    track="naive" → 3W 이동평균 차분 기울기로 m1 을 현재 시각까지 연장.
    split=True   → 재동결 수명이 다한 시점에 창 분할 검정이 걸리면 변화점 앞 창 [cp−W, cp)
                   으로 재동결하고 동결 수명을 다시 센다.
    """
    N, T, _ = z.shape
    fl = FLAGS29[policy]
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
    split_refreezes = np.zeros(N, dtype=int)
    # 추적 상태
    tr_on = np.zeros(N, dtype=bool)
    tr_level = np.zeros((N, D))
    tr_slope = np.zeros((N, D))
    tr_ck = np.zeros(N, dtype=int)
    anchor_next = np.zeros(N, dtype=bool)

    alarms = np.zeros((N, T), dtype=bool)
    alarm_cnt = 0
    freeze_ticks = 0
    track_ticks = 0
    duty_ticks = 0
    age_sum = 0.0
    age_n = 0
    freeze_len_sum = 0
    freeze_len_n = 0
    gate_checks = 0
    gate_on_checks = 0

    life = fl["lifetime"]
    trk = fl["track"]
    gate_thr = fl["gate"]

    for t in range(W0, T):
        # 1) 현재 기준선으로 알람 — 동결 중 추적이 켜진 스트림은 추적 기준선을 쓴다
        m_use = m_act
        if trk is not None and (phase == 3).any():
            on = (phase == 3) & tr_on
            if on.any():
                m_use = m_act.copy()
                m_use[on] = tr_level[on] + tr_slope[on] * (t - tr_ck[on])[:, None]
        x = z[:, t] - m_use
        d2 = np.einsum("ni,nij,nj->n", x, inv_act, x)
        al = d2 > THR
        sh = (phase == 1) & (plan == C28.PLAN_SHRINK)
        if sh.any():
            idx = np.where(sh)[0]
            n = (t - collect_start[idx]).astype(float)
            w = n / (n + W0)
            s1 = cs1[idx, t] - cs1[idx, collect_start[idx]]
            m_n = s1 / n[:, None]
            nd = np.maximum(n - 1, 1.0)
            q = (cs2[idx, t] - cs2[idx, collect_start[idx]]) / nd[:, None]
            S_n = np.empty((len(idx), D, D))
            for k, (i, j) in enumerate(zip(*D25.IU)):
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
        if trk is not None:
            track_ticks += int(np.sum((phase == 3) & tr_on))
        duty_ticks += int(np.sum((phase == 1) | (phase == 2)))
        act = phase != 3
        if act.any():
            age_sum += float((t - (t_est[act] - W0 / 2.0)).sum())
            age_n += int(act.sum())
        if fl.get("never") or t < WARM:
            continue

        # 2) VERIFY 카운트 — 후보 기준선으로의 알람
        v = phase == 2
        if v.any():
            idx = np.where(v)[0]
            xc = z[idx, t] - cand_m[idx]
            d2c = np.einsum("ni,nij,nj->n", xc, cand_inv[idx], xc)
            verify_alarms[idx] += (d2c > THR).astype(int)
            verify_cnt[idx] += 1

        # 3) 적응 만료 나이 A_t
        if fl.get("adapt", True):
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

        # 4) 진단 체크(25틱마다)
        if fl["cause"] and ((t - WARM) % CHECK_C == 0):
            d = C28.diag28(cs1, cs2, t, S_act)
            pred = C28.classify5(
                d["tlin"], d["tstep"], d["var"], d["tkink"], d["cstar"]
            )
            va_scaled = np.maximum(d["var"], 1e-6)
            drift_pred = pred == C28.PRED_DRIFT
            var_pred = pred == C28.PRED_VAR
            comp_now = pred == C28.PRED_CSTEP
            comp_cnt = np.where(comp_now, comp_cnt + 1, 0)
            tstep_scaled = d["tstep"] / va_scaled
            step_pred = C28.is_step_class(pred) & (
                ~comp_now | (tstep_scaled >= TH_STEP) | (comp_cnt >= COMP_CONFIRM)
            )
            xbar = (cs1[:, t] - cs1[:, t - CLEAR_Q]) / CLEAR_Q
            dd = xbar - m_use
            qcl = (CLEAR_Q / C27.V_Q) * np.einsum("ni,nij,nj->n", dd, inv_act, dd)
            qcl = qcl / va_scaled
            last_pred = pred
            fz = step_pred & (phase != 3) & (qcl >= THR)
            if fz.any():
                phase[fz] = 3
                freeze_start[fz] = t
                clear_cnt[fz] = 0
                tr_on[fz] = False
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
                    tr_on[out] = False
                    freeze_len_sum += int((t - freeze_start[out]).sum())
                    freeze_len_n += len(out)
                    freeze_start[out] = -1
                    unfreezes[out] += 1

            # 4b) 동결 중 드리프트 성분 추적 — 체크마다 다시 적는다
            if trk is not None:
                fr = np.where(phase == 3)[0]
                if len(fr):
                    gate_checks += len(fr)
                    if trk == "seg":
                        r = seg_slope(cs1[fr], t)
                        gate = (
                            (r["tstat"] >= gate_thr)
                            if gate_thr is not None
                            else np.ones(len(fr), dtype=bool)
                        )
                        gate_on_checks += int(gate.sum())
                        # 해제된 스트림은 먼저 이전 기울기로 지금 시각까지 수준을 옮긴다
                        was_on = tr_on[fr].copy()
                        if was_on.any():
                            oi = fr[was_on]
                            tr_level[oi] = (
                                tr_level[oi] + tr_slope[oi] * (t - tr_ck[oi])[:, None]
                            )
                            tr_ck[oi] = t
                        newly = (freeze_start[fr] == t) | anchor_next[fr]
                        anchor_next[fr] = False
                        # 닻(수준)을 다시 잡을 수 있는 조건: 동결에 막 들어갔거나, 창 안에 계단 증거가 보일 때
                        can_anchor = gate & (newly | (r["jump_ev"] >= TH_JUMP))
                        anchor = can_anchor
                        if anchor.any():
                            ai = fr[anchor]
                            tr_level[ai] = r["line_t"][anchor]
                            tr_slope[ai] = r["beta"][anchor]
                            tr_ck[ai] = t
                            tr_on[ai] = True
                        # 이미 추적 중이고 계단이 창 밖으로 나갔으면 계단 없는 선형 기울기로만 갱신
                        upd = gate & (~anchor) & (tr_on[fr] | was_on)
                        if upd.any():
                            ui = fr[upd]
                            tr_slope[ui] = r["beta_plain"][upd]
                            tr_on[ui] = True
                        # 게이트가 꺼진 이미 추적 중인 스트림은 이전 기울기를 유지(수준만 앞으로 옮김)
                    else:  # naive
                        nv, lvl = naive_track(cs1[fr], t)
                        tr_on[fr] = True
                        tr_level[fr] = lvl
                        tr_slope[fr] = nv
                        tr_ck[fr] = t
                        gate_on_checks += len(fr)

        # 5) 동결 수명 — F 틱이 지나면 재동결(+ 분할 가드)
        if fl["cause_k"] and (life is not None) and ((t - WARM) % CHECK_C == 0):
            exp = (phase == 3) & (freeze_start >= 0) & ((t - freeze_start) >= life)
            if exp.any():
                idx = np.where(exp)[0]
                normal = idx
                if fl["split"]:
                    Tm, cb = split_stat(cs1[idx], t)
                    hit = Tm >= TH_SPLIT
                    normal = idx[~hit]
                    hidx = idx[hit]
                    if len(hidx):
                        cp = t - (SPLIT_BLOCKS - cb[hit]) * BLK_L
                        cm, cinv = C27.D26.win_stats(cs1, cs2, cp, W0, hidx)
                        m_act[hidx] = cm
                        inv_act[hidx] = cinv
                        S_act[hidx] = np.linalg.inv(cinv)
                        t_est[hidx] = cp
                        phase[hidx] = 3
                        clear_cnt[hidx] = 0
                        freeze_start[hidx] = t
                        tr_on[hidx] = False
                        anchor_next[hidx] = True
                        split_refreezes[hidx] += 1
                        fr0 = first_refreeze[hidx] < 0
                        first_refreeze[hidx[fr0]] = t
                if len(normal):
                    cm, cinv = C27.D26.win_stats(cs1, cs2, t, W0, normal)
                    m_act[normal] = cm
                    inv_act[normal] = cinv
                    S_act[normal] = np.linalg.inv(cinv)
                    t_est[normal] = t
                    phase[normal] = 0
                    clear_cnt[normal] = 0
                    tr_on[normal] = False
                    freeze_len_sum += int((t - freeze_start[normal]).sum())
                    freeze_len_n += len(normal)
                    freeze_start[normal] = -1
                    refreezes[normal] += 1
                    fr = first_refreeze[normal] < 0
                    first_refreeze[normal[fr]] = t

        # 6) 일정 트리거
        ages = t - (t_est - W0 / 2.0)
        trig = (phase == 0) & (ages >= a_t - L0)
        if trig.any():
            idx = np.where(trig)[0]
            phase[idx] = 1
            collect_start[idx] = t
            if fl["cause"]:
                plan[idx] = np.where(drift_pred[idx], C28.PLAN_SHRINK, C28.PLAN_STD)
            else:
                plan[idx] = C28.PLAN_STD

        # 7) COLLECT 완료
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
                step_rf = rf[C28.is_step_class(lp)]
                drift_rf = rf[lp == C28.PRED_DRIFT]
                if len(step_rf):
                    phase[step_rf] = 3
                    freeze_start[step_rf] = t
                    clear_cnt[step_rf] = 0
                    tr_on[step_rf] = False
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
        "split_refreezes_per_episode": round(float(split_refreezes.mean()), 2),
        "unfreezes_per_episode": round(float(unfreezes.mean()), 2),
        "mean_freeze_len": (
            round(freeze_len_sum / freeze_len_n, 1) if freeze_len_n else None
        ),
        "duty_pct": round(duty_ticks / total * 100, 1),
        "freeze_pct": round(freeze_ticks / total * 100, 2),
        "mean_age": round(age_sum / max(age_n, 1), 1),
    }
    if trk is not None:
        res["track_share_pct"] = round(track_ticks / max(freeze_ticks, 1) * 100, 1)
        res["gate_on_checks_pct"] = round(gate_on_checks / max(gate_checks, 1) * 100, 1)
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
        ov = bef = aft = 0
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
            fr = int(first_refreeze[i])
            if fr >= 0:
                if fr - W0 <= t2 <= fr:
                    ov += 1
                elif t2 < fr - W0:
                    bef += 1
                else:
                    aft += 1
        res["detect2_200_pct"] = round(det2 / N * 100, 2)
        res["delay2_median"] = round(float(np.median(delays2)), 1) if delays2 else None
        res["late2_alarm_pct"] = round(late2 / max(late2n, 1) * 100, 4)
        res["gap_alarm_pct"] = round(gap / max(gapn, 1) * 100, 4)
        res["overlap_pct"] = round(ov / N * 100, 1)
        res["before_window_pct"] = round(bef / N * 100, 1)
        res["after_refreeze_pct"] = round(aft / N * 100, 1)
    return res


def loop_experiment(seed: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(LOOP_SCEN):
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL:
            r = run_policy29(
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


def boundary_experiment(seed: int) -> dict[str, Any]:
    """재동결 창과 두 번째 계단의 경계 — gap 스윕 × 3정책."""
    rows: list[dict[str, Any]] = []
    for gi, gap in enumerate(BOUNDARY_GAPS):
        scen = f"step_two_g{gap}"
        rng = np.random.default_rng(seed + 500 + 100 * gi)
        z, step_t, clear_t, step2_t = loop_stream29(scen, rng, N_C)
        for policy in BOUNDARY_POL:
            r = run_policy29(z, step_t, policy, None, step2_t)
            r["scenario"] = scen
            r["gap"] = gap
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(BOUNDARY_GAPS),
        "policies": list(BOUNDARY_POL),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 5. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 291001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())

    sl = slope_experiment(seed + 100)
    sp = split_experiment(seed + 200)
    lp = loop_experiment(seed + 300)
    bd = boundary_experiment(seed + 400)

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
            "slope": seed + 100,
            "split": seed + 200,
            "loop": seed + 300,
            "boundary": seed + 400,
        },
        "constants": {
            "D": D,
            "phi": PHI,
            "W": W0,
            "V": V0,
            "L": L0,
            "thr_w200": round(THR, 4),
            "blk_l": BLK_L,
            "blk_b": BLK_B,
            "check_c": CHECK_C,
            "th_step": TH_STEP,
            "th_drift": TH_DRIFT,
            "th_kink": TH_KINK,
            "th_slope": TH_SLOPE,
            "th_var": TH_VAR,
            "h_allow": H_ALLOW,
            "clear_q": CLEAR_Q,
            "clear_thr": round(CLEAR_THR, 2),
            "clear_hold": CLEAR_HOLD,
            "c_grid": [int(C_GRID[0]), int(C_GRID[-1])],
            "n_c_grid": int(len(C_GRID)),
            "z_per_x": round(Z_PER_X, 2),
            "t_center_from_end": T_CENTER_FROM_END,
            "split_blocks": SPLIT_BLOCKS,
            "split_grid": [int(SPLIT_GRID[0]), int(SPLIT_GRID[-1])],
            "th_track": TH_TRACK,
            "th_jump": TH_JUMP,
            "th_split": TH_SPLIT,
            "lifetime_f": 1200,
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "step_two_gap": STEP_TWO_GAP,
            "drift_step_d": DRIFT_STEP_D,
            "boundary_gaps": list(BOUNDARY_GAPS),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "N_SLOPE": N_SLOPE,
                "N_SLOPE_NULL": N_SLOPE_NULL,
                "N_SPLIT_NULL": N_SPLIT_NULL,
                "N_SPLIT_POS": N_SPLIT_POS,
                "N_C": N_C,
                "T_C": T_C,
                "n_policies": len(LOOP_POL),
                "n_scenarios": len(LOOP_SCEN),
                "n_boundary_gaps": len(BOUNDARY_GAPS),
                "n_boundary_policies": len(BOUNDARY_POL),
            },
        },
        "samples": {
            "slope": len(SLOPE_SCEN) * N_SLOPE + 2 * N_SLOPE_NULL,
            "split": N_SPLIT_NULL + 600 + 2 * len(SPLIT_POS) * N_SPLIT_POS,
            "loop_ticks": len(LOOP_POL) * len(LOOP_SCEN) * N_C * (T_C - W0),
            "boundary_ticks": len(BOUNDARY_POL) * len(BOUNDARY_GAPS) * N_C * (T_C - W0),
        },
        "determinism": fp,
        "slope": sl,
        "split": sp,
        "loop": lp,
        "boundary": bd,
        "runtime_s": round(runtime, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=291001)
    args = ap.parse_args()
    res = run_all(args.seed)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out}")
    print("slope calib", res["slope"]["calibration"])
    for name, s in res["slope"]["scenarios"].items():
        print(
            f"slope {name:<11} beta0 {s['beta0_median']:+.5f} rmse {s['beta0_rmse']:.5f} "
            f"tstat {s['tstat_median']:7.1f} gate {s['gate_on_pct']:5.1f}% "
            f"jump {s['jump0_median']:+.2f} naive0 {s['naive0_median']:+.5f}"
        )
    print("split null", res["split"]["null"])
    for amp, rows in res["split"]["power"].items():
        print(
            "split power",
            amp,
            {k: (v["tstat_median"], v["detect_pct"]) for k, v in rows.items()},
        )
    for r in res["loop"]["rows"]:
        print(
            f"loop {r['scenario']:<11} {r['policy']:<18} alarm {r['alarm_pct']:7.4f} "
            f"frz {r['freeze_pct']:6.2f} rfr {r['refreezes_per_episode']:4.2f} "
            f"spl {r.get('split_refreezes_per_episode')} trk {r.get('track_share_pct')} "
            f"late {r.get('late_alarm_pct')} det2 {r.get('detect2_200_pct')} "
            f"late2 {r.get('late2_alarm_pct')} ov {r.get('overlap_pct')}"
        )
    for r in res["boundary"]["rows"]:
        print(
            f"bnd g{r['gap']} {r['policy']:<18} alarm {r['alarm_pct']:7.4f} det2 {r.get('detect2_200_pct')} "
            f"dly2 {r.get('delay2_median')} late2 {r.get('late2_alarm_pct')} ov {r.get('overlap_pct')} "
            f"bef {r.get('before_window_pct')} split {r.get('split_refreezes_per_episode')} "
            f"late {r.get('late_alarm_pct')}"
        )


if __name__ == "__main__":
    main()
