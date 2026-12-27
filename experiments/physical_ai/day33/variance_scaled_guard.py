"""분산 보정 창 앞 가드 — T_pre 를 국소 분산비 v̂ 로 나눠 누수를 닫는다 (로봇 QA #33).

32편의 조기 창 앞 가드(EARLY_F1200)는 동결 중 25틱마다 넓힌 창 [t−800, t) 의 절편
이동 증거 T_pre 를 봤다. 정상·δ0.002·δ0.004 에서는 49체크를 반복해도 한 번이라도 켜진
스트림이 0.0 % 였지만, **분산 드리프트(표준편차 1→1.5 배)** 에서는 체크당 0.21 % 가
49체크에 누적해 **10.5 %(문턱 2.0)** 의 스트림에서 한 번은 켜졌다 — 문턱 2.5 면 1.5 %,
3.0 이면 0.0 % 다. 원인은 T_pre 가 잔차 분산에 비례해 커진다는 점이다. 49체크 구간의
분산비는 1.42~2.03 배인데 기준선 공분산 R 은 분산 1 일 때 값이라, 귀무에서도 T_pre 가
그만큼 부푼다.

33편의 질문: **문턱을 올리지 않고, 같은 T_pre 를 그 시점의 분산비 추정치 v̂ 로 나누면
반복 점검의 누수가 어떻게 되는가?** 답은 세 갈래 v̂ 로 잰다.

  · v100  — 최근 100틱의 분할 분산비(변화점 c* 가 그 안이면 c* 에서 나눠 각자 중심화)
            = 32편 진단기의 `var` 와 같은 식(`compound_refreeze.var_segment`).
  · v100c — 같은 값의 하한 1(`max(1, v̂)`) — 분산이 크다고 추정될 때만 문턱을 올리고,
            결코 문턱을 낮추지 않는다.
  · v100h — `sqrt(max(1, v̂))` — 반보정(누수와 검출력의 중간).
  · v800  — 넓힌 창 800틱 평행선 회귀 잔차의 분산비(80블록 잔차 trace ÷ 기준선 trace).
  · v800c — 같은 값의 하한 1.

검증은 네 갈래다. ① **반복 점검 교정** — 32편과 같은 200스트림 × 49체크(25틱 간격)에서
정상·δ0.002·δ0.004·분산 드리프트의 체크당·49체크 누적 오탐, 계단 검출(gap 300~1,000)과
세기(1.0~3.0σ) 검출 지연, 첫 계단이 창에 남은 동안의 마진 스윕(0/50/100/200틱).
② **경계** — gap 300~1,500틱 13개 × 10정책 × 60스트림(32편과 같은 씨드·같은 스트림).
③ **세기 스윕** — gap 700틱에서 두 번째 계단 1.0/1.5/2.0/3.0σ × 7정책.
④ **폐루프** — 32편과 같은 8시나리오 × 10정책 × 60스트림, 그리고 33편이 새로 만든
**동결 중 분산 드리프트** 두 시나리오(var_step · var_step_g700): 계단 뒤 1,200틱에
걸쳐 표준편차가 1→1.5 배로 자라는 스트림에서 32편 EARLY 의 조기 재동결이 거짓으로
켜지는지 잰다.

고정 시드(기본 291001 — 30~32편과 같은 루프·경계 스트림)의 6성분 표준화 잔차
AR(1) φ=0.3 합성 스트림만 쓴다(실기 로봇·GPU 월드모델 측정값이 아니다).

실행:
    python3 experiments/physical_ai/day33/variance_scaled_guard.py \\
        --json reports/physical-ai-day33/run.json
    python3 experiments/physical_ai/day33/gate33.py \\
        --json reports/physical-ai-day33/run.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

_ROOT = Path(__file__).resolve().parents[3]
try:  # 저장소 안에서 패키지로 불릴 때
    import numpy as np

    from experiments.physical_ai import calib_budget_attribution as D25
    from experiments.physical_ai import cause_lead_time as C27
    from experiments.physical_ai import compound_refreeze as C28
    from experiments.physical_ai import freeze_drift_est as F29
    from experiments.physical_ai.day32 import early_prewindow_guard as E32
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 먼저 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    import numpy as np  # type: ignore

    from experiments.physical_ai import (  # type: ignore
        calib_budget_attribution as D25,
    )
    from experiments.physical_ai import cause_lead_time as C27  # type: ignore
    from experiments.physical_ai import compound_refreeze as C28  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore
    from experiments.physical_ai.day32 import (  # type: ignore
        early_prewindow_guard as E32,
    )

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = E32.W0  # 200 — 기준선 창
V0 = E32.V0  # 100 — 홀드아웃 검증
L0 = E32.L0  # 300 — 표준 리드 타임
THR = E32.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = E32.A_MIN
A_MAX = E32.A_MAX
A_STAR_CONST = E32.A_STAR_CONST

BLK_L = E32.BLK_L  # 10 — 블록 길이(틱)
BLK_B = E32.BLK_B  # 80 — 800틱 창의 블록 수
BLK_SPAN = E32.BLK_SPAN  # 800
G_BLK = E32.G_BLK
TH_STEP = E32.TH_STEP  # 20.0
TH_DRIFT = E32.TH_DRIFT  # 20.0
TH_KINK = E32.TH_KINK  # 30.0
TH_SLOPE = E32.TH_SLOPE  # 20.0
TH_VAR = E32.TH_VAR  # 1.30
CHECK_C = E32.CHECK_C  # 25
CLEAR_Q = E32.CLEAR_Q  # 50
CLEAR_HOLD = E32.CLEAR_HOLD  # 2
H_ALLOW = E32.H_ALLOW  # 1
C_FRESH = E32.C_FRESH  # 68
COMP_CONFIRM = E32.COMP_CONFIRM  # 2
CLEAR_THR = E32.CLEAR_THR
TH_TRACK = E32.TH_TRACK  # 32.0
TH_JUMP = E32.TH_JUMP  # 1.5
TH_SPLIT = E32.TH_SPLIT  # 31.0
SPLIT_BLOCKS = E32.SPLIT_BLOCKS  # 20
SPAN_W = E32.SPAN_W  # 1600
TH_TRACK_W = E32.TH_TRACK_W  # 30.0
M_VIS = E32.M_VIS  # 600
QUIET_MIN = E32.QUIET_MIN  # 2
CONFIRM_EV = E32.CONFIRM_EV  # 2
PRE_SPAN = E32.PRE_SPAN  # 800
PRE_BLOCKS = E32.PRE_BLOCKS  # 80
TH_PRE = E32.TH_PRE  # 2.0 — 31편 창 앞 계단 증거 문턱
EARLY_MARGIN = E32.EARLY_MARGIN  # 100
EARLY_MIN = E32.EARLY_MIN  # 100
EARLY_QCL = E32.EARLY_QCL  # 100.0
EARLY_THS = E32.EARLY_THS
EARLY_MARGINS = E32.EARLY_MARGINS
GAPS32 = E32.GAPS32
AMP32 = E32.AMP32
STRENGTH_GAP32 = E32.STRENGTH_GAP32  # 700
N_C = E32.N_C  # 60
T_C = E32.T_C  # 4800
WARM = E32.WARM  # 800
DRIFT_STEP_D = E32.DRIFT_STEP_D
STEP_TWO_T = E32.STEP_TWO_T
LOOP_SCEN = E32.LOOP_SCEN
EARLY_CAL_N = E32.EARLY_CAL_N  # 200
EARLY_CAL_T = E32.EARLY_CAL_T  # 2600
EARLY_CAL_T0 = E32.EARLY_CAL_T0  # 1000
EARLY_CAL_CHECK0 = E32.EARLY_CAL_CHECK0  # 1000
EARLY_CAL_CHECK1 = E32.EARLY_CAL_CHECK1  # 2200
EARLY_CAL_CHECK_STEP = E32.EARLY_CAL_CHECK_STEP  # 25
EARLY_CAL_GAPS = E32.EARLY_CAL_GAPS
EARLY_CAL_AMPS = E32.EARLY_CAL_AMPS
EARLY_CAL_AMP_GAP = E32.EARLY_CAL_AMP_GAP  # 700
EARLY_CAL_FIRST_STEP_T = E32.EARLY_CAL_FIRST_STEP_T  # 1600
EARLY_CAL_FREEZE_LAG = E32.EARLY_CAL_FREEZE_LAG  # 31
EARLY_CAL_MARGIN_END = E32.EARLY_CAL_MARGIN_END  # 2360

pre_change_test = E32.pre_change_test
wide_blocked_split = E32.wide_blocked_split
gap_stream = E32.gap_stream
seg_slope_wide = E32.seg_slope_wide

# ── 33편: 분산 보정 창 앞 가드 ────────────────────────────────────────────────
V_FLOOR = 1.0  # v̂ 하한 — 이 아래로는 문턱을 낮추지 않는다(clamp 계열)
TH_PRE33 = 2.0  # 모든 규칙을 같은 문턱 2.0 에서 비교한다
RULES33 = ("raw20", "raw25", "raw30", "s100", "s100u", "s100h", "s800", "s800u")
SCALE_MODES33 = ("v100c", "v100", "v100h", "v800c", "v800")
CHECKS33 = tuple(
    range(EARLY_CAL_CHECK0, EARLY_CAL_CHECK1 + 1, EARLY_CAL_CHECK_STEP)
)  # 49체크

# 33편 새 시나리오 — 계단 뒤 동결 중 분산이 표준편차 1→1.5 배로 자란다
VAR_FREEZE_END = 1.5
VAR_FREEZE_RAMP = 1200
VF_STEP2_GAP = 700
VF_SCEN = ("var_step", "var_step_g700")


def _scaled(mode: str, th: float = TH_PRE) -> dict[str, Any]:
    """분산 보정 조기 가드 정책 — 32편 EARLY 골격 + scale 모드."""
    return dict(
        track="seg",
        split=True,
        wide=True,
        mvis=None,
        pre=True,
        early=True,
        th_early=th,
        margin=EARLY_MARGIN,
        scale=mode,
    )


FLAGS33: dict[str, dict[str, Any]] = {}
for _k, _fl in E32.FLAGS32.items():
    FLAGS33[_k] = dict(_fl, scale=None)
del _k, _fl
FLAGS33.update(
    {
        "S100_F1200": _scaled("v100c"),  # 최근 100틱 분산비 · 하한 1 (추천)
        "S100U_F1200": _scaled("v100"),  # 하한 없음
        "S100H_F1200": _scaled("v100h"),  # sqrt 하한 1 — 반보정
        "S800_F1200": _scaled("v800c"),  # 800틱 회귀 잔차 분산비 · 하한 1
        "S800U_F1200": _scaled("v800"),  # 800틱 · 하한 없음
    }
)

BASE_POL33 = ("SMOOTH_MV600_F1200", "PRE_F1200")
FIX_POL33 = ("EARLY_F1200", "EARLY_T25_F1200", "EARLY_T30_F1200")
SCALE_POL33 = (
    "S100_F1200",
    "S100U_F1200",
    "S100H_F1200",
    "S800_F1200",
    "S800U_F1200",
)
BOUNDARY_POL33 = BASE_POL33 + FIX_POL33 + SCALE_POL33  # 10정책
LOOP_POL33 = BOUNDARY_POL33
STRENGTH_POL33 = (
    "SMOOTH_MV600_F1200",
    "PRE_F1200",
    "EARLY_F1200",
    "EARLY_T25_F1200",
    "S100_F1200",
    "S100H_F1200",
    "S800_F1200",
)
VF_POL33 = (
    "SMOOTH_MV600_F1200",
    "EARLY_F1200",
    "EARLY_T25_F1200",
    "S100_F1200",
    "S100U_F1200",
    "S800_F1200",
)

StreamMaker = Callable[[np.random.Generator, int], np.ndarray]


# ═══════════════════════════════════════════════════════════════════════════
# 0. 분산비 추정치 v̂ 와 규칙별 통계
# ═══════════════════════════════════════════════════════════════════════════


def local_vratio(
    cs1: np.ndarray,
    cs2: np.ndarray,
    ts,
    cstar: np.ndarray,
    S_ref: np.ndarray,
) -> np.ndarray:
    """최근 100틱 분할 분산비 — 32편 진단기 diag28 의 `var` 와 같은 식.

    `compound_refreeze.var_segment` 그대로다: 최근 H_VAR(100)틱을 변화점 c* 에서
    두 토막 내 각자 중심화한 합동 잔차 분산을 기준선 공분산 trace 로 나눈다.
    S_ref 는 (m, 6, 6) 기준선 공분산 — 교정에서는 참 R_CORR, 폐루프에서는 S_act.
    """
    return C28.var_segment(cs1, cs2, ts, cstar, S_ref)


def wide_vratio(
    cs1: np.ndarray,
    ts,
    S_ref: np.ndarray,
    rp: dict[str, np.ndarray],
) -> np.ndarray:
    """[t−800, t) 평행선 회귀 잔차의 분산비 — 80블록 잔차 trace ÷ 기준선 trace.

    `seg_slope` 의 블록 평균 U(80, 6) 는 G_BLK 로 표준화돼 귀무에서 공분산이
    기준선 R 과 같다. 그 회귀(절편 이동 + 공통 기울기)의 잔차 제곱합 SSE 에서
    trace(Σ) = SSE/(80−3) 을 뽑아 기준선 trace 로 나눈다. 몇 블록에 걸친 계단과
    선형 드리프트는 회귀가 먹으므로 잔차는 순수한 분산 성분만 본다.
    """
    U = C28._blocks(cs1, ts)
    U0 = U - U.mean(axis=1, keepdims=True)
    tot = (U0**2).sum(axis=(1, 2))
    j = rp["cstar"] - F29.C_GRID[0]
    bet_s = rp["beta"] * F29.Z_PER_X
    gam_s = F29.G_BLK * rp["jump"] + F29._BCO[j][:, None] * bet_s
    sse = (
        tot
        - F29._NS0[j] * (gam_s**2).sum(axis=1)
        - F29._NXC[j] * (bet_s**2).sum(axis=1)
    )
    tr_sig = sse / (F29.BLK_B - 3)
    return tr_sig / np.trace(S_ref, axis1=1, axis2=2)


def variance_scale(
    cs1: np.ndarray,
    cs2: np.ndarray,
    idx: np.ndarray,
    t: int,
    rp: dict[str, np.ndarray],
    S_ref: np.ndarray,
    mode: str,
) -> np.ndarray:
    """정책의 scale 모드에 대한 v̂(m,) — T_pre 를 이 값으로 나눈다."""
    if mode in ("v100", "v100c", "v100h"):
        v = local_vratio(cs1[idx], cs2[idx], t, rp["cstar"], S_ref)
        if mode == "v100":
            return v
        if mode == "v100c":
            return np.maximum(V_FLOOR, v)
        return np.sqrt(np.maximum(V_FLOOR, v))
    if mode in ("v800", "v800c"):
        v8 = wide_vratio(cs1[idx], t, S_ref, rp)
        if mode == "v800":
            return v8
        return np.maximum(V_FLOOR, v8)
    raise ValueError(mode)


def rule_stat(
    tt: np.ndarray, v1: np.ndarray, v8: np.ndarray, rule: str
) -> np.ndarray:
    """규칙별 보정 통계 — 모두 문턱 2.0(`TH_PRE33`)과 비교한다.

    raw25 · raw30 은 문턱만 올린 대조군이라 T_pre 를 2.0/2.5 · 2.0/3.0 배로 줄여
    같은 문턱에서 비교한다.
    """
    if rule == "raw20":
        return tt
    if rule == "raw25":
        return tt * (TH_PRE33 / 2.5)
    if rule == "raw30":
        return tt * (TH_PRE33 / 3.0)
    if rule == "s100":
        return tt / np.maximum(V_FLOOR, v1)
    if rule == "s100u":
        return tt / v1
    if rule == "s100h":
        return tt / np.sqrt(np.maximum(V_FLOOR, v1))
    if rule == "s800":
        return tt / np.maximum(V_FLOOR, v8)
    if rule == "s800u":
        return tt / v8
    raise ValueError(rule)


# ═══════════════════════════════════════════════════════════════════════════
# 1. 폐루프 — 분산 보정 조기 창 앞 가드 (run_policy33)
# ═══════════════════════════════════════════════════════════════════════════


def run_policy33(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """32편 run_policy32 의 확장 — 동결 중 T_pre 를 분산비 v̂ 로 나눈 분산 보정 가드.

    scale=None 정책은 32편 `run_policy32` 에 그대로 위임한다(같은 수치 보장).
    scale 이 있으면 → phase 3(동결) 중 체크(25틱마다)에서 동결 시작 뒤
                  EARLY_MIN(100)틱이 지난 스트림의 넓힌 창 [t−800, t) 절편 이동 증거
                  T_pre 를 국소 분산비 v̂ 로 나눈 T_pre / v̂ ≥ th_early 로 판정한다.
                  v̂ 는
                  · "v100"  최근 100틱 분할 분산비(c* 가 그 안이면 c* 에서 나눠 중심화)
                  · "v100c" 같은 값의 하한 1 (분산이 크다고 추정될 때만 문턱을 올린다)
                  · "v100h" sqrt(max(1, v̂)) — 반보정(누수와 검출력의 중간)
                  · "v800"  넓힌 창 800틱 평행선 회귀 잔차의 분산비
                  · "v800c" 같은 값의 하한 1
                  이다. 나머지 문(cp ≥ freeze_start + margin · qcl ≥ EARLY_QCL)과
                  재동결 동작은 32편과 같다.
    """
    fl = FLAGS33[policy]
    if fl["scale"] is None:
        return E32.run_policy32(z, step_t, policy, clear_t, step2_t)

    N, T, _ = z.shape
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
    pre_refreezes = np.zeros(N, dtype=int)
    early_refreezes = np.zeros(N, dtype=int)
    first_early = np.full(N, -1, dtype=int)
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
    pre = bool(fl["pre"])
    th_early = float(fl["th_early"])
    margin = int(fl["margin"])
    need_qcl = bool(fl.get("need_qcl", True))
    scale = fl["scale"]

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
            early_age = n < 2
            if early_age.any():
                S_n[early_age] = S_act[idx[early_age]]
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

        # 5) 체크(25틱마다) — 조기 창 앞 가드 → 동결 수명 만료(분할 · 창 앞 · 최소 가시)
        if (t - WARM) % CHECK_C == 0:
            # 5a) 33편 분산 보정 조기 가드 — 수명이 남아도 창 앞 계단이 보이면 재동결
            age = t - freeze_start
            cand = (phase == 3) & (freeze_start >= 0) & (age >= EARLY_MIN)
            if cand.any():
                idx = np.where(cand)[0]
                rp = pre_change_test(cs1[idx], t)
                cpv = rp["cp"]
                # 해제로 가는 아래쪽 계단은 새 계단이 아니다 — 50틱 평균이 아직 알람
                # 문턱(THR 24.1625)만큼 기준선에서 멀어진 스트림만 조기 재동결한다
                q_ok = (
                    qcl[idx] >= EARLY_QCL
                    if need_qcl
                    else np.ones(len(idx), dtype=bool)
                )
                tstat_eff = rp["tstat"]
                if scale is not None:
                    vsc = variance_scale(cs1, cs2, idx, t, rp, S_act[idx], scale)
                    tstat_eff = tstat_eff / vsc
                hitp = (
                    (tstat_eff >= th_early)
                    & (cpv - freeze_start[idx] >= margin)
                    & q_ok
                )
                if hitp.any():
                    pidx = idx[hitp]
                    cp = cpv[hitp]
                    cm, cinv = C27.D26.win_stats(cs1, cs2, cp, W0, pidx)
                    m_act[pidx] = cm
                    inv_act[pidx] = cinv
                    S_act[pidx] = np.linalg.inv(cinv)
                    t_est[pidx] = cp
                    phase[pidx] = 3
                    clear_cnt[pidx] = 0
                    freeze_start[pidx] = t
                    tr_on[pidx] = False
                    anchor_next[pidx] = True
                    pre_refreezes[pidx] += 1
                    early_refreezes[pidx] += 1
                    fe = first_early[pidx] < 0
                    first_early[pidx[fe]] = t
                    fr0 = first_refreeze[pidx] < 0
                    first_refreeze[pidx[fr0]] = t

            # 5b) 동결 수명 — F 틱이 지나면 재동결(+ 분할 가드 · 최소 가시 시간)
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
                # 31편 창 앞 변화점 가드 — 넓힌 창 [t−800, t) 의 절편 이동 증거.
                if pre and len(normal):
                    rp = pre_change_test(cs1[normal], t)
                    hitp = rp["tstat"] >= TH_PRE
                    if hitp.any():
                        pidx = normal[hitp]
                        cp = t - (BLK_B - rp["cstar"][hitp]) * BLK_L
                        cm, cinv = C27.D26.win_stats(cs1, cs2, cp, W0, pidx)
                        m_act[pidx] = cm
                        inv_act[pidx] = cinv
                        S_act[pidx] = np.linalg.inv(cinv)
                        t_est[pidx] = cp
                        phase[pidx] = 3
                        clear_cnt[pidx] = 0
                        freeze_start[pidx] = t
                        tr_on[pidx] = False
                        anchor_next[pidx] = True
                        pre_refreezes[pidx] += 1
                        frp = first_refreeze[pidx] < 0
                        first_refreeze[pidx[frp]] = t
                    normal = normal[~hitp]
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
        "pre_refreezes_per_episode": round(float(pre_refreezes.mean()), 2),
        "early_refreezes_per_episode": round(float(early_refreezes.mean()), 2),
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
        ed = [
            int(first_early[i]) - int(step2_t[i])
            for i in range(N)
            if first_early[i] >= 0
        ]
        res["early_after_steps_pct"] = round(len(ed) / N * 100, 1)
        res["early_delay2_median"] = round(float(np.median(ed)), 1) if ed else None
    return res



# ═══════════════════════════════════════════════════════════════════════════
# 2. 반복 점검 교정 — 49체크 누수 예산 · 계단 검출 · 마진 (32편 교정 + 분산 보정)
# ═══════════════════════════════════════════════════════════════════════════


def _grid33(
    cs1: np.ndarray, cs2: np.ndarray, checks: tuple[int, ...]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """체크 시각마다 T_pre · cp · v100 · v800 을 모은다 — (n, 체크 수) 행렬 넷."""
    n = cs1.shape[0]
    tt = np.zeros((n, len(checks)))
    cc = np.zeros((n, len(checks)), dtype=int)
    v1 = np.zeros((n, len(checks)))
    v8 = np.zeros((n, len(checks)))
    R_ref = np.broadcast_to(R_CORR, (n, D, D))
    for k, t in enumerate(checks):
        r = pre_change_test(cs1, t)
        tt[:, k] = r["tstat"]
        cc[:, k] = r["cp"]
        v1[:, k] = local_vratio(cs1, cs2, t, r["cstar"], R_ref)
        v8[:, k] = wide_vratio(cs1, t, R_ref, r)
    return tt, cc, v1, v8


def _rule_any(
    st: np.ndarray, cc: np.ndarray, freeze0: int, margin: int
) -> float:
    """스트림별로 한 번이라도 보정 통계 ≥ 2.0 이고 cp ≥ freeze0 + margin 인 비율(%)."""
    hit = (st >= TH_PRE33) & (cc >= freeze0 + margin)
    return round(float(hit.any(axis=1).mean() * 100), 2)


def _vq(v: np.ndarray) -> dict[str, float]:
    return {
        "q50": round(float(np.quantile(v, 0.50)), 3),
        "q95": round(float(np.quantile(v, 0.95)), 3),
        "mean": round(float(v.mean()), 3),
    }


def calibration33(seed: int) -> dict[str, Any]:
    """32편 교정과 같은 200스트림 × 49체크 반복 점검에 분산 보정 규칙을 나란히 잰다."""
    rng = np.random.default_rng(seed)
    T = EARLY_CAL_T
    checks = CHECKS33
    t0 = EARLY_CAL_T0
    tt_axis = np.arange(T, dtype=float) / (T - 1)
    var_scale = 1.0 + 0.5 * tt_axis

    out: dict[str, Any] = {
        "n": EARLY_CAL_N,
        "T": T,
        "freeze0": t0,
        "checks": len(checks),
        "check_step": EARLY_CAL_CHECK_STEP,
        "rules": list(RULES33),
        "false": {},
        "steps": {},
        "amps": {},
        "margin": {},
    }

    def mk_null(rg: np.random.Generator, n: int) -> np.ndarray:
        return D25.gen_ar1(rg, n, T, PHI)

    def mk_drift(d: float) -> StreamMaker:
        def f(rg: np.random.Generator, n: int) -> np.ndarray:
            z = D25.gen_ar1(rg, n, T, PHI)
            z[:, :, 0] += d * np.arange(T, dtype=float)[None, :]
            return z

        return f

    def mk_var(rg: np.random.Generator, n: int) -> np.ndarray:
        return D25.gen_ar1(rg, n, T, PHI) * var_scale[None, :, None]

    # ① 반복 점검 오탐 예산 — 정상 · 선형 드리프트 둘 · 분산 드리프트
    for name, mk in (
        ("null", mk_null),
        ("drift_002", mk_drift(0.002)),
        ("drift_004", mk_drift(0.004)),
        ("var_drift", mk_var),
    ):
        z = mk(rng, EARLY_CAL_N)
        cs1, cs2 = D25.rolling_sums(z)
        tt, cc, v1, v8 = _grid33(cs1, cs2, checks)
        fam: dict[str, Any] = {
            "per_check_pct": {},
            "any_rule_pct": {},
            "max_stat": {},
            "v100": _vq(v1),
            "v800": _vq(v8),
        }
        for rule in RULES33:
            st = rule_stat(tt, v1, v8, rule)
            fam["per_check_pct"][rule] = round(float((st >= TH_PRE33).mean() * 100), 2)
            fam["any_rule_pct"][rule] = _rule_any(st, cc, t0, EARLY_MARGIN)
            mx = st.max(axis=1)
            fam["max_stat"][rule] = {
                "q50": round(float(np.quantile(mx, 0.50)), 3),
                "q95": round(float(np.quantile(mx, 0.95)), 3),
                "max": round(float(mx.max()), 3),
            }
        out["false"][name] = fam

    # ② 계단 검출 — 동결 시작 t0 뒤 gap 틱에 +2σ 계단(gap 300..1000)
    chk = np.asarray(checks)
    for gap in EARLY_CAL_GAPS:
        t_step = t0 + gap

        def mk_step(rg: np.random.Generator, n: int, ts: int = t_step) -> np.ndarray:
            z = D25.gen_ar1(rg, n, T, PHI)
            z[:, ts:, 0] += 2.0
            return z

        z = mk_step(rng, EARLY_CAL_N)
        cs1, cs2 = D25.rolling_sums(z)
        tt, cc, v1, v8 = _grid33(cs1, cs2, checks)
        after = chk >= t_step
        before = chk < t_step
        by_rule: dict[str, Any] = {}
        for rule in RULES33:
            st = rule_stat(tt, v1, v8, rule)
            hit = (st >= TH_PRE33) & (cc >= t0 + EARLY_MARGIN)
            det = hit[:, after].any(axis=1)
            first_idx = np.where(det, hit[:, after].argmax(axis=1), -1)
            delays = chk[after][first_idx[det]] - t_step
            by_rule[rule] = {
                "detect_200_pct": round(
                    float(
                        (
                            hit[:, after]
                            & (chk[after][None, :] <= t_step + 200)
                        )
                        .any(axis=1)
                        .mean()
                        * 100
                    ),
                    2,
                ),
                "detect_all_pct": round(float(det.mean() * 100), 2),
                "delay_median": round(float(np.median(delays)), 1)
                if len(delays)
                else None,
                "delay_q90": round(float(np.quantile(delays, 0.90)), 1)
                if len(delays)
                else None,
                "hit_before_step_pct": round(
                    float(hit[:, before].any(axis=1).mean() * 100), 2
                ),
            }
        out["steps"][str(gap)] = by_rule

    # ③ 세기 스윕 — gap 700틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ
    t_amp = t0 + EARLY_CAL_AMP_GAP
    for amp in EARLY_CAL_AMPS:

        def mk_amp(rg: np.random.Generator, n: int, a: float = amp) -> np.ndarray:
            z = D25.gen_ar1(rg, n, T, PHI)
            z[:, t_amp:, 0] += a
            return z

        z = mk_amp(rng, EARLY_CAL_N)
        cs1, cs2 = D25.rolling_sums(z)
        tt, cc, v1, v8 = _grid33(cs1, cs2, checks)
        after = chk >= t_amp
        by_rule = {}
        for rule in RULES33:
            st = rule_stat(tt, v1, v8, rule)
            hit = (st >= TH_PRE33) & (cc >= t0 + EARLY_MARGIN)
            det = hit[:, after].any(axis=1)
            first_idx = np.where(det, hit[:, after].argmax(axis=1), -1)
            delays = chk[after][first_idx[det]] - t_amp
            by_rule[rule] = {
                "detect_200_pct": round(
                    float(
                        (hit[:, after] & (chk[after][None, :] <= t_amp + 200))
                        .any(axis=1)
                        .mean()
                        * 100
                    ),
                    2,
                ),
                "detect_400_pct": round(
                    float(
                        (hit[:, after] & (chk[after][None, :] <= t_amp + 400))
                        .any(axis=1)
                        .mean()
                        * 100
                    ),
                    2,
                ),
                "detect_all_pct": round(float(det.mean() * 100), 2),
                "delay_median": round(float(np.median(delays)), 1)
                if len(delays)
                else None,
            }
        out["amps"][f"{amp:.1f}"] = by_rule

    # ④ 마진 스윕 — 첫 계단(+2σ, 1600틱)이 동결 시작(1631틱) 뒤에도 창에 남아 있을 때
    def mk_first(rg: np.random.Generator, n: int) -> np.ndarray:
        z = D25.gen_ar1(rg, n, T, PHI)
        z[:, EARLY_CAL_FIRST_STEP_T :, 0] += 2.0
        return z

    z = mk_first(rng, EARLY_CAL_N)
    cs1, cs2 = D25.rolling_sums(z)
    f0 = EARLY_CAL_FIRST_STEP_T + EARLY_CAL_FREEZE_LAG
    mchecks = tuple(range(f0 + 19, EARLY_CAL_MARGIN_END + 1, EARLY_CAL_CHECK_STEP))
    tt, cc, v1, v8 = _grid33(cs1, cs2, mchecks)
    for rule in RULES33:
        st = rule_stat(tt, v1, v8, rule)
        out["margin"][rule] = {
            str(m): _rule_any(st, cc, f0, m) for m in EARLY_MARGINS
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 경계 gap 스윕(300~1,500틱) · 세기 스윕(gap 700) · 폐루프 8시나리오 ·
#    새 시나리오(동결 중 분산 드리프트)
# ═══════════════════════════════════════════════════════════════════════════


def _gap_seed(seed: int, gap: int) -> int:
    """32편과 같은 gap 스트림 씨드 — gap 1,000 이면 seed + 500."""
    return seed + 500 + (gap - 1000)


def boundary33(
    seed: int, gaps: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """gap 300~1,500틱 × 10정책 — 32편과 같은 스트림, 분산 보정 정책을 나란히."""
    gaps_use = GAPS32 if gaps is None else gaps
    rows: list[dict[str, Any]] = []
    for gap in gaps_use:
        rng = np.random.default_rng(_gap_seed(seed, gap))
        z, step_t, _clear_t, step2_t = gap_stream(gap, rng, N_C)
        for policy in BOUNDARY_POL33:
            r = run_policy33(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{gap}"
            r["gap"] = gap
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(gaps_use),
        "policies": list(BOUNDARY_POL33),
        "T": T_C,
        "N": N_C,
    }


def strength33(seed: int) -> dict[str, Any]:
    """gap 700틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ × 7정책(같은 스트림)."""
    rows: list[dict[str, Any]] = []
    for amp in AMP32:
        rng = np.random.default_rng(_gap_seed(seed, STRENGTH_GAP32))
        z, step_t, _clear_t, step2_t = gap_stream(
            STRENGTH_GAP32, rng, N_C, amp2=amp
        )
        for policy in STRENGTH_POL33:
            r = run_policy33(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{STRENGTH_GAP32}_amp{amp:.1f}"
            r["gap"] = STRENGTH_GAP32
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": list(AMP32),
        "policies": list(STRENGTH_POL33),
        "T": T_C,
        "N": N_C,
    }


def loop33(seed: int, indices: tuple[int, ...] | None = None) -> dict[str, Any]:
    """8시나리오 × 10정책 — 30~32편과 같은 씨드·같은 스트림(조각내면 시나리오 번호)."""
    rows: list[dict[str, Any]] = []
    use = range(len(LOOP_SCEN)) if indices is None else indices
    for si in use:
        scen = LOOP_SCEN[si]
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL33:
            r = run_policy33(
                z, step_t if step_t[0] >= 0 else None, policy, clear_t, step2_t
            )
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(LOOP_SCEN),
        "policies": list(LOOP_POL33),
        "T": T_C,
        "N": N_C,
    }


def varfreeze_stream(
    scen: str, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray, None, np.ndarray | None]:
    """동결 중 분산이 자라는 스트림 (33편 새 시나리오).

    t1 ∈ [2000, 2600) 에 +2σ 계단을 주고, 그 시점부터 1,200틱에 걸쳐 표준편차가
    1→1.5 배로 자란다(분산 1→2.25 배). 계단은 자란 잡음 뒤에 더한다 — 계단 크기는
    2σ 그대로다. var_step_g700 은 t1 + 700 에 두 번째 +2σ 계단이 하나 더 있다.
    """
    z = D25.gen_ar1(rng, n, T_C, PHI)
    t1 = rng.integers(C28.STEP_T_C[0], C28.STEP_T_C[1], size=n)
    tt = np.arange(T_C, dtype=float)
    for i in range(n):
        s = 1.0 + (VAR_FREEZE_END - 1.0) * np.clip(
            (tt - t1[i]) / VAR_FREEZE_RAMP, 0.0, 1.0
        )
        z[i] *= s[:, None]
        z[i, t1[i] :, 0] += 2.0
    step2_t: np.ndarray | None = None
    if scen == "var_step_g700":
        step2_t = t1 + VF_STEP2_GAP
        for i in range(n):
            if step2_t[i] < T_C:
                z[i, step2_t[i] :, 0] += 2.0
    elif scen != "var_step":
        raise ValueError(scen)
    return z, t1, None, step2_t


def varfreeze33(
    seed: int, names: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """동결 중 분산 드리프트 2시나리오 × 6정책 — 거짓 조기 재동결을 센다."""
    use = VF_SCEN if names is None else names
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(VF_SCEN):
        if scen not in use:
            continue
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, _clear_t, step2_t = varfreeze_stream(scen, rng, N_C)
        for policy in VF_POL33:
            r = run_policy33(z, step_t, policy, None, step2_t)
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(VF_SCEN),
        "policies": list(VF_POL33),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실행
# ═══════════════════════════════════════════════════════════════════════════


def _skeleton(seed: int) -> dict[str, Any]:
    """환경 · 씨드 · 상수 · 표본 수 · 결정론 지문 — 모든 조각에 같은 꼴로 붙는다."""
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())
    zd = D25.gen_ar1(np.random.default_rng(seed + 13), 16, 120, PHI)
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
    n_checks = len(CHECKS33)
    cal_streams = EARLY_CAL_N * (4 + len(EARLY_CAL_GAPS) + len(EARLY_CAL_AMPS) + 1)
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
            "calibration": seed + 700,
            "boundary": seed + 400,
            "strength": seed + 400,
            "loop": seed + 300,
            "varfreeze": seed + 600,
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
            "pre_span": PRE_SPAN,
            "pre_blocks": PRE_BLOCKS,
            "th_pre": TH_PRE,
            "th_pre33": TH_PRE33,
            "v_floor": V_FLOOR,
            "rules": list(RULES33),
            "scale_modes": list(SCALE_MODES33),
            "th_track": TH_TRACK,
            "th_track_w": TH_TRACK_W,
            "th_jump": TH_JUMP,
            "th_split": TH_SPLIT,
            "split_blocks": SPLIT_BLOCKS,
            "check_c": CHECK_C,
            "clear_thr": round(CLEAR_THR, 2),
            "h_allow": H_ALLOW,
            "c_fresh": C_FRESH,
            "m_vis": M_VIS,
            "quiet_min": QUIET_MIN,
            "confirm_ev": CONFIRM_EV,
            "lifetime_f": 1200,
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "drift_step_d": DRIFT_STEP_D,
            "early_margin": EARLY_MARGIN,
            "early_min": EARLY_MIN,
            "early_qcl": EARLY_QCL,
            "pre_gaps": list(GAPS32),
            "pre_amp": list(AMP32),
            "strength_gap": STRENGTH_GAP32,
            "cal_n": EARLY_CAL_N,
            "cal_t": EARLY_CAL_T,
            "cal_t0": EARLY_CAL_T0,
            "cal_checks": n_checks,
            "cal_check_step": EARLY_CAL_CHECK_STEP,
            "cal_gaps": list(EARLY_CAL_GAPS),
            "cal_amps": list(EARLY_CAL_AMPS),
            "cal_amp_gap": EARLY_CAL_AMP_GAP,
            "cal_first_step_t": EARLY_CAL_FIRST_STEP_T,
            "cal_freeze_lag": EARLY_CAL_FREEZE_LAG,
            "cal_margin_end": EARLY_CAL_MARGIN_END,
            "var_freeze_end": VAR_FREEZE_END,
            "var_freeze_ramp": VAR_FREEZE_RAMP,
            "vf_step2_gap": VF_STEP2_GAP,
            "vf_scen": list(VF_SCEN),
            "boundary_pol": list(BOUNDARY_POL33),
            "loop_pol": list(LOOP_POL33),
            "strength_pol": list(STRENGTH_POL33),
            "vf_pol": list(VF_POL33),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "n_cal": EARLY_CAL_N,
                "n_cal_checks": n_checks,
                "n_cal_gaps": len(EARLY_CAL_GAPS),
                "n_cal_amps": len(EARLY_CAL_AMPS),
                "n_boundary_gaps": len(GAPS32),
                "n_boundary_policies": len(BOUNDARY_POL33),
                "n_strength_amps": len(AMP32),
                "n_strength_policies": len(STRENGTH_POL33),
                "n_loop_policies": len(LOOP_POL33),
                "n_loop_scenarios": len(LOOP_SCEN),
                "n_vf_scenarios": len(VF_SCEN),
                "n_vf_policies": len(VF_POL33),
                "N_C": N_C,
                "T_C": T_C,
            },
        },
        "samples": {
            "calibration_streams": cal_streams,
            "calibration_checks": cal_streams * n_checks,
            "boundary_ticks": len(GAPS32) * len(BOUNDARY_POL33) * N_C * (T_C - W0),
            "strength_ticks": len(AMP32) * len(STRENGTH_POL33) * N_C * (T_C - W0),
            "loop_ticks": len(LOOP_POL33) * len(LOOP_SCEN) * N_C * (T_C - W0),
            "varfreeze_ticks": len(VF_POL33) * len(VF_SCEN) * N_C * (T_C - W0),
        },
        "determinism": fp,
    }


def run_all(seed: int = 291001, only: list[str] | None = None) -> dict[str, Any]:
    """전체 실험을 돌린다. only 로 조각을 고를 수 있다(긴 실행을 나눌 때).

    only 토큰: "cal" · "strength" · "bnd:300,400" · "loop:0,1,2,3" · "varf:var_step".
    """
    t0 = time.perf_counter()
    res = _skeleton(seed)
    done: list[str] = []
    default_parts = ["cal", "bnd", "strength", "loop", "varf"]
    for tok in only if only is not None else default_parts:
        if tok == "cal":
            res["calibration"] = calibration33(seed + 700)
            done.append(tok)
        elif tok == "strength":
            res["strength"] = strength33(seed + 400)
            done.append(tok)
        elif tok.startswith("bnd"):
            gaps: tuple[int, ...] = GAPS32
            if ":" in tok:
                gaps = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["boundary"] = boundary33(seed + 400, gaps)
            done.append(tok)
        elif tok.startswith("loop"):
            idxs = None
            if ":" in tok:
                idxs = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["loop"] = loop33(seed + 300, idxs)
            done.append(tok)
        elif tok.startswith("varf"):
            names: tuple[str, ...] | None = VF_SCEN
            if ":" in tok:
                names = tuple(tok.split(":", 1)[1].split(","))
            res["varfreeze"] = varfreeze33(seed + 600, names)
            done.append(tok)
        else:
            raise ValueError(tok)
    res["parts"] = done
    res["runtime_s"] = round(time.perf_counter() - t0, 2)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=291001)
    ap.add_argument(
        "--only", default=None, help="예: cal / bnd:300,400 / loop:0,1 / varf"
    )
    args = ap.parse_args()
    only = None if not args.only else args.only.split(";")
    res = run_all(args.seed, only)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out} parts {res['parts']}")
    for r in res.get("boundary", {}).get("rows", []):
        print(
            f"bnd g{r['gap']} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late2 {r.get('late2_alarm_pct')} "
            f"early {r['early_refreezes_per_episode']} "
            f"det2 {r.get('detect2_200_pct')}"
        )
    for r in res.get("varfreeze", {}).get("rows", []):
        print(
            f"vf {r['scenario']:<14} {r['policy']:<19} "
            f"alarm {r['alarm_pct']:7.4f} freeze {r['freeze_pct']} "
            f"early {r['early_refreezes_per_episode']}"
        )


if __name__ == "__main__":
    main()
