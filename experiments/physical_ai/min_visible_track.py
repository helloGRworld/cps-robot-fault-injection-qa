"""재동결 전 최소 가시 시간 · 긴 창 기울기 추정 (로봇 QA #30).

29편은 동결 중 드리프트 성분만 따로 적는 평행선 회귀(800틱 = 10틱 블록 80개, 변화점
하나 + 공통 기울기)와 재동결 창 분할 가드를 넣어, 드리프트 위 계단의 알람 부풂
(13.7565 → 1.2457 %)과 겹침 경계(gap 1,100/1,200틱)의 계단 흡수를 걷어 냈다. 한계 절에
두 구멍을 남겼다.

  ① **창 앞 경계(gap 1,000틱)** — 두 번째 계단이 재동결 창 [t_ref−200, t_ref] 보다
     먼저(창 앞) 들어오면 분할 가드는 켜지지 않는다(창 안에 변화가 없다). 재동결은
     계단 뒤 수준으로 기준선을 다시 잡아 두 번째 계단을 통째로 흡수했다(late2 0.1667 %,
     보인 시간 234틱뿐).

  ② **추적 잡음** — 기울기 표준오차 0.00026~0.00032 z/틱이 1,200틱 수명 동안 쌓이면
     0.31~0.38σ 다. 게이트가 켜진 드리프트 동결에서 기준선이 이만큼 흔들린다.

이번 편은 두 구멍을 고친다.

  A. **긴 창 기울기 추정** — 평행선 회귀의 창을 800 → 1,600틱(10틱 블록 160개, 변화점
     후보 c 4..156)으로 두 배로 늘린다. 직선 기울기 표준오차는 창 길이의 3/2 제곱에
     반비례하므로(∝ N^−3/2) 두 배 창이면 약 2.8배 줄어든다. 실험 A 는 같은 스트림·같은
     시점에서 두 창을 나란히 재고, 각 창의 정상 2,000표본 분위수로 문턱을 따로 교정한다
     (800틱 32.0 · 1,600틱 30.0). 폐루프의 게이트 판정은 29편 그대로 800틱 tstat(32.0)
     으로 두고, 게이트가 켜졌을 때 기울기·절편을 적는 회귀만 1,600틱 창으로 넓힌다 —
     두 계단이 1,600틱 창에 함께 들어오면 단일 변화점 모형이 가짜 기울기를 읽어
     1,600틱 tstat 혼자서는 gap 1,000틱 체크의 36 %에서 켜진다(gate_probe).
     창을 채우지 못하는 초반(t < 1,600)은 29편 800틱 추정기로 내려 쓴다.

  B. **재동결 전 최소 가시 시간(min-visible, M=600틱)** — 동결 중 '새 계단' 증거가
     나타난 시각(last_ev)을 기억한다. 새 계단은 (i) 5분류 진단이 계단 계열이고
     (ii) 평행선 회귀의 절편 이동 증거 jump_ev ≥ TH_JUMP 이며 (iii) 그 증거가 연속
     CONFIRM_EV=2 체크 서고, 그 전에 연속 QUIET_MIN=2 체크(50틱) 이상 증거가 비어
     있던 자리일 때만 센다. 재동결 수명이 다한 체크에서 t − last_ev < M 이면 재동결을
     미루고 다음 체크(25틱 뒤)에 다시 본다 — 분할 가드가 잡지 못하는 창 앞 경계에서도
     두 번째 계단은 최소 M틱 동안 기준선 위에 남아 보인다. 분할 가드가 켜진 재동결
     (창을 변화점 앞으로 미는 것)은 흡수가 아니라서 그대로 둔다.

실험은 29편 모듈(`freeze_drift_est`)의 분포 도우미·AR(1) 생성기·진단기·폐루프를 그대로
확장해 쓰고, 고정 시드(기본 291001 — 29편과 같은 루프·경계 스트림) 6성분 표준화 잔차
[위치 x·y · 속도 x·y · 토크 · 접촉] AR(1) φ=0.3 합성 스트림만 쓴다(실기 로봇·GPU
월드모델 측정값 없음).

실행:
    python3 experiments/physical_ai/min_visible_track.py \\
        --json reports/physical-ai-day30/run.json
    python3 experiments/physical_ai/gate30.py --json reports/physical-ai-day30/run.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

try:  # 저장소 안에서 패키지로 불릴 때
    import numpy as np

    from experiments.physical_ai import calib_budget_attribution as D25
    from experiments.physical_ai import cause_lead_time as C27
    from experiments.physical_ai import compound_refreeze as C28
    from experiments.physical_ai import freeze_drift_est as F29
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 먼저 넣는다
    if str(Path(__file__).resolve().parents[2]) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import numpy as np  # type: ignore

    from experiments.physical_ai import (  # type: ignore
        calib_budget_attribution as D25,
    )
    from experiments.physical_ai import cause_lead_time as C27  # type: ignore
    from experiments.physical_ai import compound_refreeze as C28  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = F29.W0  # 200 — 기준선 창
V0 = F29.V0  # 100 — 홀드아웃 검증
L0 = F29.L0  # 300 — 표준 리드 타임
THR = F29.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = F29.A_MIN
A_MAX = F29.A_MAX
A_STAR_CONST = F29.A_STAR_CONST

BLK_L = F29.BLK_L  # 10 — 블록 길이(틱)
BLK_B = F29.BLK_B  # 80 — 29편 창의 블록 수
BLK_SPAN = F29.BLK_SPAN  # 800 — 29편 창 길이(틱)
G_BLK = F29.G_BLK  # 블록 평균을 R-공분산 단위로 되돌리는 배율
TH_STEP = F29.TH_STEP  # 20.0
TH_DRIFT = F29.TH_DRIFT  # 20.0
TH_KINK = F29.TH_KINK  # 30.0
TH_SLOPE = F29.TH_SLOPE  # 20.0
TH_VAR = F29.TH_VAR  # 1.30
CHECK_C = F29.CHECK_C  # 25
CLEAR_Q = F29.CLEAR_Q  # 50
CLEAR_HOLD = F29.CLEAR_HOLD  # 2
H_ALLOW = F29.H_ALLOW  # 1
C_FRESH = F29.C_FRESH  # 68
COMP_CONFIRM = F29.COMP_CONFIRM  # 2
CLEAR_THR = F29.CLEAR_THR
TH_TRACK = F29.TH_TRACK  # 32.0 — 29편 800틱 창 기울기 게이트
TH_JUMP = F29.TH_JUMP  # 1.5
TH_SPLIT = F29.TH_SPLIT  # 31.0
SPLIT_BLOCKS = F29.SPLIT_BLOCKS  # 20
SPLIT_GRID = F29.SPLIT_GRID  # 4..16
C_FRESH_W = 68  # 단위 검사용 참조(5분류 최근성 기준은 그대로)

# ── A. 긴 창 1,600틱 평행선 회귀 ─────────────────────────────────────────────
BLK_N = 160  # 1,600틱 / 10틱
SPAN_W = BLK_N * BLK_L  # 1,600 — 넓힌 창 길이(틱)
C_GRID_W = np.arange(4, BLK_N - 3)  # 변화점 후보 블록 c 4..156 (153개, 양쪽 40틱 이상)
_BW = np.arange(BLK_N, dtype=float)
_SXW = float(np.sqrt(((_BW - _BW.mean()) ** 2).mean()))  # 46.1877 — 블록 환산 폭
_X_BW = (_BW - _BW.mean()) / _SXW
_S0W = np.zeros((len(C_GRID_W), BLK_N))
_XCW = np.zeros((len(C_GRID_W), BLK_N))
_BCOW = np.zeros(len(C_GRID_W))
_NS0W = np.zeros(len(C_GRID_W))
_NXCW = np.zeros(len(C_GRID_W))
for _jw, _cw in enumerate(C_GRID_W):
    _sw = (_BW >= _cw).astype(float)
    _sw -= _sw.mean()  # 중심화된 계단 지시자
    _bcow = float((_X_BW @ _sw) / (_sw @ _sw))
    _xcw = _X_BW - _bcow * _sw  # x 를 [1, s 계단] 에 직교화한 잔차 — 기울기 방향
    _S0W[_jw] = _sw
    _XCW[_jw] = _xcw
    _BCOW[_jw] = _bcow
    _NS0W[_jw] = float(_sw @ _sw)
    _NXCW[_jw] = float(_xcw @ _xcw)
del _jw, _cw, _sw, _bcow, _xcw

Z_PER_X_W = _SXW * BLK_L * G_BLK  # 1,108.50 — x-기울기 → z/틱
# x=0 은 블록 79.5 중심(창 시작 + 799.5틱) = 창 끝 − 800.5틱
T_CENTER_FROM_END_W = SPAN_W - ((BLK_N - 1) / 2.0 * BLK_L + BLK_L / 2.0 - 0.5)

# 기울기 게이트 문턱 — 정상 2,000표본 T_slope 분위수로 교정(아래 slope_experiment).
# 1,600틱 창의 정상 q995 29.60 (2,000표본) → 30.0. 창이 길어도 후보 c 가 73 → 153개로
# 늘었는데 분위수는 오히려 31.98 → 29.60 으로 낮아졌다(아래 calibration 참고).
TH_TRACK_W = 30.0

# ── B. 재동결 전 최소 가시 시간 ─────────────────────────────────────────────
M_VIS = 600  # 최소 가시 시간(틱) — 측정 창 300~600틱을 덮는 값
QUIET_MIN = 2  # '새 계단'으로 세려면 계단 증거가 비어 있던 연속 체크 수(×25틱)
CONFIRM_EV = (
    2  # '새 계단' 증거가 연속으로 서야 하는 체크 수 — 한 체크짜리 우연한 분류를 거른다
)
MVIS_SWEEP = (300, 450, 600, 750)

FLAGS30: dict[str, dict[str, Any]] = {
    # 28편 기준선 — 추적 없음 · 분할 가드 없음
    "CAUSE_K_F1200": dict(track=None, split=False, wide=False, mvis=None),
    # 29편 최선 — 800틱 평행선 회귀 + 게이트 32 + 분할 재동결 가드
    "TRACK_SPLIT_F1200": dict(track="seg", split=True, wide=False, mvis=None),
    # 30편 A — 게이트 판정은 그대로, 기울기·절편만 1,600틱 창에서
    "SMOOTH_SPLIT_F1200": dict(track="seg", split=True, wide=True, mvis=None),
    # 30편 B — 29편 그대로 + 최소 가시 시간 600틱만
    "MV600_F1200": dict(track="seg", split=True, wide=False, mvis=M_VIS),
    # 30편 제안 — 긴 창 + 최소 가시 시간 600틱
    "SMOOTH_MV600_F1200": dict(track="seg", split=True, wide=True, mvis=M_VIS),
}
for _m in MVIS_SWEEP:
    FLAGS30[f"SMOOTH_MV{_m}_F1200"] = dict(track="seg", split=True, wide=True, mvis=_m)
del _m

# 28편과 같은 시나리오 순서 — 같은 씨드에서 29편과 같은 스트림이 나오는 순서
LOOP_SCEN = F29.LOOP_SCEN
LOOP_POL = (
    "CAUSE_K_F1200",
    "TRACK_SPLIT_F1200",
    "SMOOTH_SPLIT_F1200",
    "MV600_F1200",
    "SMOOTH_MV600_F1200",
)
T_C = C28.T_C  # 4800
N_C = C28.N_C  # 60
WARM = C28.WARM  # 800
DRIFT_STEP_D = C28.DRIFT_STEP_D  # 0.002

BOUNDARY_GAPS = (900, 1000, 1100, 1200, 1300, 1400, 1500)
BOUNDARY_POL = (
    "CAUSE_K_F1200",
    "TRACK_SPLIT_F1200",
    "SMOOTH_SPLIT_F1200",
    "SMOOTH_MV600_F1200",
)
SWEEP_GAPS = (900, 1000, 1100, 1200)
SWEEP_M = (0, 300, 450, 600, 750)  # 0 은 SMOOTH_SPLIT_F1200(가드 없음) 참조


# ═══════════════════════════════════════════════════════════════════════════
# 1. 긴 창 추정기 — 1,600틱 평행선 회귀
# ═══════════════════════════════════════════════════════════════════════════


def blocks_wide(cs1: np.ndarray, ts) -> np.ndarray:
    """[ts−1600, ts) 를 10틱 블록 160개의 표준화 평균 U(m, 160, 6) 로."""
    m = cs1.shape[0]
    ts_b = np.broadcast_to(np.asarray(ts, dtype=int), (m,))
    U = np.empty((m, BLK_N, D))
    rows = np.arange(m)
    for k in range(BLK_N):
        e = ts_b - (BLK_N - 1 - k) * BLK_L
        U[:, k, :] = (cs1[rows, e] - cs1[rows, e - BLK_L]) / BLK_L * G_BLK
    return U


def seg_slope_wide(cs1: np.ndarray, ts) -> dict[str, np.ndarray]:
    """마지막 1,600틱 블록 평균 U(m, 160, 6) 에 U_b = α + β·x_b + γ·1[b ≥ c] 를 적는다.

    29편 `seg_slope` 와 같은 수식이되 창만 두 배(80 → 160블록, 후보 c 4..156)다.
    기울기 표준오차는 창 길이의 3/2 제곱에 반비례하므로 같은 잡음에서 약 2.8배
    줄어든다. 반환 키는 `seg_slope` 와 같고, 시각 환산 상수만 긴 창 값
    (Z_PER_X_W · T_CENTER_FROM_END_W)을 쓴다.
    """
    U = blocks_wide(cs1, ts)
    m = U.shape[0]
    mean = U.mean(axis=1, keepdims=True)
    U0 = U - mean
    tot = (U0**2).sum(axis=(1, 2))
    gam = np.einsum("cb,mbk->mck", _S0W, U0) / _NS0W[None, :, None]
    bet = np.einsum("cb,mbk->mck", _XCW, U0) / _NXCW[None, :, None]
    sse = (
        tot[:, None]
        - _NS0W[None, :] * (gam**2).sum(axis=2)
        - _NXCW[None, :] * (bet**2).sum(axis=2)
    )
    j = sse.argmin(axis=1)
    ar = np.arange(m)
    c_star = C_GRID_W[j]
    gam_s = gam[ar, j]
    bet_s = bet[ar, j]
    s0_s = _S0W[j]
    xc_s = _XCW[j]
    res = (
        U0 - s0_s[:, :, None] * gam_s[:, None, :] - xc_s[:, :, None] * bet_s[:, None, :]
    )
    Sig = np.einsum("mbi,mbj->mij", res, res) / (BLK_N - 3)
    sol = np.linalg.solve(Sig, bet_s[:, :, None])[:, :, 0]
    tstat = _NXCW[j] * (bet_s * sol).sum(axis=1)
    beta = bet_s / Z_PER_X_W
    shift = gam_s - _BCOW[j][:, None] * bet_s
    alpha_pre = (mean[:, 0, :] - shift * ((BLK_N - c_star)[:, None] / BLK_N)) / G_BLK
    jump = shift / G_BLK
    se = (
        np.sqrt(np.maximum(np.diagonal(Sig, axis1=1, axis2=2), 1e-12))
        / np.sqrt(_NXCW[j])[:, None]
        / Z_PER_X_W
    )
    line_t = alpha_pre + beta * T_CENTER_FROM_END_W
    beta_plain = np.einsum("b,mbk->mk", _X_BW, U0) / BLK_N / Z_PER_X_W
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


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 A — 800 vs 1,600틱 같은 스트림 비교 (문턱 재교정 · 잡음 · 오염)
# ═══════════════════════════════════════════════════════════════════════════

N_SLOPE = 600
N_SLOPE_NULL = 1000  # × 2 씨드 = 정상 2,000표본
T_SLOPE_W = 2500
T_OBS_W = 2400  # 창 [800, 2400) — 1,600틱 · 800틱 창은 [1600, 2400)
STEP_W_RANGE = (
    2200,
    2350,
)  # 창 끝 50~200틱 전 — 29편(1100~1250 vs 1300)과 같은 상대 위치

SLOPE_SCEN: list[tuple[str, dict[str, Any]]] = list(F29.SLOPE_SCEN)


def _slope_stream_wide(kw: dict[str, Any], seed: int, n: int, T: int):
    rng = np.random.default_rng(seed)
    z = D25.gen_ar1(rng, n, T, PHI)
    tt = np.arange(T, dtype=float)
    if "delta" in kw:
        z[:, :, 0] += kw["delta"] * tt[None, :]
    if "amp" in kw:
        tstep = rng.integers(STEP_W_RANGE[0], STEP_W_RANGE[1], size=n)
        for i in range(n):
            z[i, tstep[i] :, 0] += kw["amp"]
    return z


def _calib_pack(nt: np.ndarray, thr: float) -> dict[str, Any]:
    return {
        "n": int(len(nt)),
        "q50": round(float(np.quantile(nt, 0.50)), 2),
        "q90": round(float(np.quantile(nt, 0.90)), 2),
        "q99": round(float(np.quantile(nt, 0.99)), 2),
        "q995": round(float(np.quantile(nt, 0.995)), 2),
        "q999": round(float(np.quantile(nt, 0.999)), 2),
        "threshold": thr,
        "fp_pct": round(float((nt >= thr).mean() * 100), 2),
    }


def _slope_metrics(r: dict[str, np.ndarray], true: float, thr: float) -> dict[str, Any]:
    b0 = r["beta"][:, 0]
    se0 = float(np.median(r["se"][:, 0]))
    return {
        "beta0_median": round(float(np.median(b0)), 5),
        "beta0_rmse": round(float(np.sqrt(np.mean((b0 - true) ** 2))), 5),
        "se_median": round(se0, 5),
        "accum_1200": round(se0 * 1200, 3),
        "tstat_median": round(float(np.median(r["tstat"])), 1),
        "tstat_q90": round(float(np.quantile(r["tstat"], 0.90)), 1),
        "gate_on_pct": round(float((r["tstat"] >= thr).mean() * 100), 1),
        "jump0_median": round(float(np.median(r["jump"][:, 0])), 2),
        "cstar_median": int(np.median(r["cstar"])),
    }


def slope_experiment(seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {"scenarios": {}, "calibration": {}}
    null_short: list[np.ndarray] = []
    null_wide: list[np.ndarray] = []
    for k in range(2):
        z = D25.gen_ar1(
            np.random.default_rng(seed + 900 + k), N_SLOPE_NULL, T_SLOPE_W, PHI
        )
        cs1, _ = D25.rolling_sums(z)
        null_short.append(F29.seg_slope(cs1, T_OBS_W)["tstat"])
        null_wide.append(seg_slope_wide(cs1, T_OBS_W)["tstat"])
    out["calibration"] = {
        "short": _calib_pack(np.concatenate(null_short), TH_TRACK),
        "wide": _calib_pack(np.concatenate(null_wide), TH_TRACK_W),
    }
    for si, (name, kw) in enumerate(SLOPE_SCEN):
        z = _slope_stream_wide(kw, seed + 31 * (si + 1), N_SLOPE, T_SLOPE_W)
        cs1, _ = D25.rolling_sums(z)
        rs = F29.seg_slope(cs1, T_OBS_W)
        rw = seg_slope_wide(cs1, T_OBS_W)
        true = kw.get("delta", 0.0)
        out["scenarios"][name] = {
            "short": _slope_metrics(rs, true, TH_TRACK),
            "wide": _slope_metrics(rw, true, TH_TRACK_W),
            "n": N_SLOPE,
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 B — 폐루프: 최소 가시 시간 가드 · 긴 창 추적
# ═══════════════════════════════════════════════════════════════════════════


def run_policy30(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """29편 run_policy29 의 확장 — 긴 창(wide)과 최소 가시 시간(mvis).

    wide=False · mvis=None 이면 29편과 같은 경로(같은 수치)를 돈다.
    wide=True  → 동결 중 추적(기울기·변화점 앞 직선)을 1,600틱 추정기로 적고, 게이트
                 문턱은 재교정한 TH_TRACK_W. t < 1,600 이면 800틱 추정기로 내려 쓴다.
    mvis=M     → 동결 중 계단 증거가 새로 나타난 시각(last_ev)에서 M틱이 지나지 않았으면
                 '흡수하는' 재동결을 미룬다(다음 체크에 다시 본다). 분할 가드가 켜진
                 재동결은 흡수가 아니라서 그대로 둔다.
    """
    N, T, _ = z.shape
    fl = FLAGS30[policy]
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
    defers = np.zeros(N, dtype=int)
    # 추적 상태
    tr_on = np.zeros(N, dtype=bool)
    tr_level = np.zeros((N, D))
    tr_slope = np.zeros((N, D))
    tr_ck = np.zeros(N, dtype=int)
    anchor_next = np.zeros(N, dtype=bool)
    # 최소 가시 시간 — 마지막 계단 증거 시각과 빈 체크 수
    last_ev = np.full(N, -(10**6), dtype=int)
    ev_run = np.zeros(N, dtype=int)
    quiet = np.full(N, 10**3, dtype=int)
    quiet_store = np.zeros(N, dtype=int)

    alarms = np.zeros((N, T), dtype=bool)
    alarm_cnt = 0
    freeze_ticks = 0
    freeze_alarm_cnt = 0
    track_ticks = 0
    duty_ticks = 0
    age_sum = 0.0
    age_n = 0
    freeze_len_sum = 0
    freeze_len_n = 0
    gate_checks = 0
    gate_on_checks = 0

    life = 1200
    trk = fl["track"]
    wide = bool(fl["wide"])
    mvis = fl["mvis"]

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
            for k, (i, j) in enumerate(zip(*D25.IU, strict=True)):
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
        freeze_alarm_cnt += int((al & (phase == 3)).sum())
        if trk is not None:
            track_ticks += int(np.sum((phase == 3) & tr_on))
        duty_ticks += int(np.sum((phase == 1) | (phase == 2)))
        act = phase != 3
        if act.any():
            age_sum += float((t - (t_est[act] - W0 / 2.0)).sum())
            age_n += int(act.sum())
        if t < WARM:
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
        m1 = (cs1[:, t] - cs1[:, t - W0]) / W0
        m2 = (cs1[:, t - 3 * W0] - cs1[:, t - 4 * W0]) / W0
        dm = m1 - m2
        qq = np.einsum("ni,ij,nj->n", dm, R_INV, dm)
        dhat = np.sqrt(np.maximum(qq, 0.0)) / (3 * W0)
        with np.errstate(divide="ignore"):
            a_t = np.where(dhat > 1e-12, W0 / 2 + A_STAR_CONST / dhat, A_MAX)
        a_t = np.clip(a_t, A_MIN, A_MAX)

        # 4) 진단 체크(25틱마다)
        if (t - WARM) % CHECK_C == 0:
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

            # 4) 동결 중 드리프트 성분 추적 — 체크마다 다시 적는다
            if trk is not None:
                fr = np.where(phase == 3)[0]
                if len(fr):
                    gate_checks += len(fr)
                    r_s = F29.seg_slope(cs1[fr], t)
                    gate = r_s["tstat"] >= TH_TRACK
                    gate_on_checks += int(gate.sum())
                    # 게이트 판정은 29편 그대로(800틱 tstat) — 값만 1,600틱 창에서
                    r = seg_slope_wide(cs1[fr], t) if (wide and t >= SPAN_W) else r_s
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
                    # 닻(수준)을 다시 잡을 수 있는 조건: 동결에 막 들어갔거나,
                    # 창 안에 계단 증거가 보일 때
                    can_anchor = gate & (newly | (r["jump_ev"] >= TH_JUMP))
                    anchor = can_anchor
                    if anchor.any():
                        ai = fr[anchor]
                        tr_level[ai] = r["line_t"][anchor]
                        tr_slope[ai] = r["beta"][anchor]
                        tr_ck[ai] = t
                        tr_on[ai] = True
                    # 이미 추적 중이고 계단이 창 밖으로 나갔으면 계단 없는 기울기로만
                    upd = gate & (~anchor) & (tr_on[fr] | was_on)
                    if upd.any():
                        ui = fr[upd]
                        tr_slope[ui] = r["beta_plain"][upd]
                        tr_on[ui] = True
                    # 게이트가 꺼진 추적 중 스트림은 이전 기울기를 유지(수준만 앞으로)

                    # 4a) 최소 가시 시간 — 동결 중 '새 계단' 증거의 시작 시각을 센다.
                    #     계단 증거(5분류 step_pred)와 절편 이동(jump_ev ≥ TH_JUMP)이
                    #     함께 서고, 그 증거가 연속 QUIET_MIN 체크(50틱) 이상 비었다가
                    #     다시 나타날 때만 새 계단으로 센다.
                    jev = np.zeros(N)
                    jev[fr] = r["jump_ev"]
                    ev_strong = step_pred & (phase == 3) & (jev >= TH_JUMP)
                    first = ev_strong & (ev_run == 0)
                    quiet_store[first] = quiet[first]
                    ev_run = np.where(ev_strong, ev_run + 1, 0)
                    new_ev = (
                        ev_strong & (ev_run == CONFIRM_EV) & (quiet_store >= QUIET_MIN)
                    )
                    last_ev[new_ev] = t
                    quiet = np.where(ev_strong, 0, np.minimum(quiet + 1, 10**3))

        # 5) 동결 수명 — F 틱이 지나면 재동결(+ 분할 가드 · 최소 가시 시간)
        if (t - WARM) % CHECK_C == 0:
            exp = (phase == 3) & (freeze_start >= 0) & ((t - freeze_start) >= life)
            if exp.any():
                idx = np.where(exp)[0]
                normal = idx
                if fl["split"]:
                    Tm, cb = F29.split_stat(cs1[idx], t)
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
                if mvis is not None and len(normal):
                    young = (t - last_ev[normal]) < mvis
                    if young.any():
                        defers[normal[young]] += 1
                    normal = normal[~young]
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
            plan[idx] = np.where(drift_pred[idx], C28.PLAN_SHRINK, C28.PLAN_STD)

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
        "defer_checks_per_episode": round(float(defers.mean()), 2),
        "defer_ticks_per_episode": round(float(defers.mean() * CHECK_C), 1),
        "mean_freeze_len": (
            round(freeze_len_sum / freeze_len_n, 1) if freeze_len_n else None
        ),
        "duty_pct": round(duty_ticks / total * 100, 1),
        "freeze_pct": round(freeze_ticks / total * 100, 2),
        "freeze_alarm_pct": round(freeze_alarm_cnt / max(freeze_ticks, 1) * 100, 4),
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
    if step2_t is not None and step_t is not None:
        det2, delays2 = 0, []
        late2, late2n = 0, 0
        gap, gapn = 0, 0
        ov = bef = aft = 0
        vis = []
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
                vis.append(fr - t2)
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
        res["step2_visible_median"] = round(float(np.median(vis)), 1) if vis else None
    return res


def loop_experiment(seed: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(LOOP_SCEN):
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL:
            r = run_policy30(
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
    """재동결 창과 두 번째 계단의 경계 — gap 스윕(900~1,500) × 4정책."""
    rows: list[dict[str, Any]] = []
    for gap in BOUNDARY_GAPS:
        scen = f"step_two_g{gap}"
        # 29편과 같은 gap 스트림 — 29편은 gap 1,000 을 기준으로 100틱씩 씨드를 옮겼다
        rng = np.random.default_rng(seed + 500 + (gap - 1000))
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in BOUNDARY_POL:
            r = run_policy30(z, step_t, policy, None, step2_t)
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


def mvis_sweep(seed: int) -> dict[str, Any]:
    """최소 가시 시간 M 스윕 — gap 900~1,200 × M 0/300/450/600/750."""
    rows: list[dict[str, Any]] = []
    for gap in SWEEP_GAPS:
        scen = f"step_two_g{gap}"
        rng = np.random.default_rng(seed + 500 + (gap - 1000))
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for m in SWEEP_M:
            policy = "SMOOTH_SPLIT_F1200" if m == 0 else f"SMOOTH_MV{m}_F1200"
            r = run_policy30(z, step_t, policy, None, step2_t)
            r["scenario"] = scen
            r["gap"] = gap
            r["mvis"] = m
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(SWEEP_GAPS),
        "mvis": list(SWEEP_M),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 3b. 게이트 탐침 — 두 계단이 1,600틱 창에 함께 들면 1,600틱 tstat 이 혼자 켜진다
# ═══════════════════════════════════════════════════════════════════════════

GATE_PROBE_AGE = tuple(range(25, 1200, 25))  # 두 번째 계단 뒤 25~1,175틱(체크 47개)


def gate_probe(seed: int) -> dict[str, Any]:
    """gap 1,000틱(step_two_g1000) 스트림에서 두 추정기의 T_slope 게이트를 비교한다.

    두 번째 계단이 800틱 창 안에만 있을 때는 800틱 tstat 이 조용하고(계단은 기울기가
    아니다), 1,600틱 창에는 두 계단이 함께 들어와 단일 변화점 + 공통 기울기 모형의
    가짜 기울기가 된다 — 폐루프 게이트를 800틱 tstat 으로 두는 이유.
    """
    z, st, _cl, s2 = F29.loop_stream29(
        "step_two_g1000", np.random.default_rng(seed + 500), N_C
    )
    cs1, _ = D25.rolling_sums(z)
    t_short, t_wide, on_short, on_wide = [], [], [], []
    for age in GATE_PROBE_AGE:
        ts = s2 + age
        rs = F29.seg_slope(cs1, ts)
        rw = seg_slope_wide(cs1, ts)
        t_short.append(rs["tstat"])
        t_wide.append(rw["tstat"])
        on_short.append(rs["tstat"] >= TH_TRACK)
        on_wide.append(rw["tstat"] >= TH_TRACK_W)
    ts_a = np.concatenate(t_short)
    tw_a = np.concatenate(t_wide)
    os_a = np.concatenate(on_short)
    ow_a = np.concatenate(on_wide)
    n = int(ts_a.size)
    return {
        "scenario": "step_two_g1000",
        "n_streams": N_C,
        "n_checks": len(GATE_PROBE_AGE),
        "n": n,
        "short_gate_pct": round(float(os_a.mean() * 100), 2),
        "wide_gate_pct": round(float(ow_a.mean() * 100), 2),
        "wide_only_pct": round(float((ow_a & ~os_a).mean() * 100), 2),
        "both_pct": round(float((ow_a & os_a).mean() * 100), 2),
        "short_q50": round(float(np.median(ts_a)), 1),
        "wide_q50": round(float(np.median(tw_a)), 1),
        "short_q99": round(float(np.quantile(ts_a, 0.99)), 1),
        "wide_q99": round(float(np.quantile(tw_a, 0.99)), 1),
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(seed: int = 291001) -> dict[str, Any]:
    t0 = time.perf_counter()
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())

    sl = slope_experiment(seed + 100)
    lp = loop_experiment(seed + 300)
    bd = boundary_experiment(seed + 400)
    sw = mvis_sweep(seed + 400)  # 경계 실험과 같은 gap 스트림
    gp = gate_probe(seed + 400)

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
            "loop": seed + 300,
            "boundary": seed + 400,
            "sweep": seed + 400,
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
            "blk_span": BLK_SPAN,
            "blk_n": BLK_N,
            "span_w": SPAN_W,
            "c_grid": [int(C_GRID_W[0]), int(C_GRID_W[-1])],
            "n_c_grid": int(len(C_GRID_W)),
            "z_per_x_w": round(Z_PER_X_W, 2),
            "t_center_from_end_w": T_CENTER_FROM_END_W,
            "th_track": TH_TRACK,
            "th_track_w": TH_TRACK_W,
            "th_jump": TH_JUMP,
            "th_split": TH_SPLIT,
            "check_c": CHECK_C,
            "clear_thr": round(CLEAR_THR, 2),
            "h_allow": H_ALLOW,
            "c_fresh": C_FRESH_W,
            "m_vis": M_VIS,
            "quiet_min": QUIET_MIN,
            "confirm_ev": CONFIRM_EV,
            "mvis_sweep": list(MVIS_SWEEP),
            "lifetime_f": 1200,
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "drift_step_d": DRIFT_STEP_D,
            "boundary_gaps": list(BOUNDARY_GAPS),
            "sweep_gaps": list(SWEEP_GAPS),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "N_SLOPE": N_SLOPE,
                "N_SLOPE_NULL": N_SLOPE_NULL,
                "N_C": N_C,
                "T_C": T_C,
                "n_policies": len(LOOP_POL),
                "n_scenarios": len(LOOP_SCEN),
                "n_boundary_gaps": len(BOUNDARY_GAPS),
                "n_boundary_policies": len(BOUNDARY_POL),
                "n_sweep_gaps": len(SWEEP_GAPS),
                "n_sweep_m": len(SWEEP_M),
            },
        },
        "samples": {
            "slope": (len(SLOPE_SCEN) * N_SLOPE + 2 * N_SLOPE_NULL) * 2,
            "slope_streams": len(SLOPE_SCEN) * N_SLOPE + 2 * N_SLOPE_NULL,
            "loop_ticks": len(LOOP_POL) * len(LOOP_SCEN) * N_C * (T_C - W0),
            "boundary_ticks": len(BOUNDARY_POL) * len(BOUNDARY_GAPS) * N_C * (T_C - W0),
            "sweep_ticks": len(SWEEP_M) * len(SWEEP_GAPS) * N_C * (T_C - W0),
        },
        "determinism": fp,
        "slope": sl,
        "loop": lp,
        "boundary": bd,
        "sweep": sw,
        "gate_probe": gp,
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
        a, b = s["short"], s["wide"]
        print(
            f"slope {name:<11} short se {a['se_median']:.5f} acc {a['accum_1200']:.3f} "
            f"gate {a['gate_on_pct']:5.1f}% | wide se {b['se_median']:.5f} "
            f"acc {b['accum_1200']:.3f} gate {b['gate_on_pct']:5.1f}% "
            f"beta0 {b['beta0_median']:+.5f}"
        )
    for r in res["loop"]["rows"]:
        print(
            f"loop {r['scenario']:<11} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late {r.get('late_alarm_pct')} det {r.get('detect_200_pct')} "
            f"frz {r['freeze_pct']:6.2f} rfr {r['refreezes_per_episode']:4.2f} "
            f"def {r['defer_checks_per_episode']} gate {r.get('gate_on_checks_pct')} "
            f"late2 {r.get('late2_alarm_pct')}"
        )
    for r in res["boundary"]["rows"]:
        print(
            f"bnd g{r['gap']} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"det2 {r.get('detect2_200_pct')} late2 {r.get('late2_alarm_pct')} "
            f"vis {r.get('step2_visible_median')} "
            f"split {r.get('split_refreezes_per_episode')} "
            f"def {r['defer_checks_per_episode']} gap {r.get('gap_alarm_pct')}"
        )
    print("gate probe", res.get("gate_probe"))
    for r in res["sweep"]["rows"]:
        print(
            f"swp g{r['gap']} M{r['mvis']:>3} alarm {r['alarm_pct']:7.4f} "
            f"late2 {r.get('late2_alarm_pct')} vis {r.get('step2_visible_median')} "
            f"def {r['defer_checks_per_episode']} det2 {r.get('detect2_200_pct')}"
        )


if __name__ == "__main__":
    main()
