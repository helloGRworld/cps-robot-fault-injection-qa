"""창 앞 변화점 가드 — 넓힌 창의 계단 증거로 [cp−W, cp) 재동결 (로봇 QA #31).

30편은 재동결 전 최소 가시 시간(M=600틱)으로 창 앞 경계(gap 1,000틱)의 계단 흡수를
되살렸지만(late2 0.1667 → 64.65 %) 그 가시 창 동안 기준선이 계단 앞(0)에 머물러
두 계단이 기준선 위 +4σ 로 보이는 65 %/틱 알람을 643틱 내왔다(전체 알람 4.4757 →
10.3554 %). 겹침 경계(gap 1,100/1,200틱)는 분할 가드가 재동결 창을 변화점 앞
([cp−W, cp))으로 밀어 같은 계단을 약 4.5 %/틱(기준선 +2σ · 계단 +4σ)에 보여 준다
— 흡수하지 않고 계단 전 수준으로 재동결하면 계단은 보이고 가격은 약 1/14 이 된다.

이번 편의 질문: 창 앞 계단도 그렇게 조용히(약 4.5 %/틱) 보이게 할 수 있는가?

  **창 앞 변화점 가드** — 재동결 수명이 다한 체크에서 분할 검정 창을 [t−W, t) 에서
  [t−W−M, t) = [t−800, t) 으로 넓혀(10틱 블록 80개, 후보 c 4..76) 창 앞 계단을
  찾는다. 변화점 cp = t − (80 − c*)·10 이 나오면 창을 [cp−W, cp) 로 밀어
  재동결한다(계단 전 수준 기준선 · 수명 다시 1,200틱). 넓힌 창에는 드리프트가
  들어오므로 단순 블록 분할 검정은 드리프트에 켜진다(실험 A) — 대신 평행선 회귀
  U_b = α + β·x_b + γ·1[b≥c] 의 절편 이동 증거 T_pre = jumpᵀR⁻¹jump 를 쓴다.
  드리프트는 β 가 먹고 계단만 γ 로 남는다(정상 2,000창 최댓값 1.501 · 드리프트
  최댓값 1.38 → 문턱 TH_PRE 2.0). 재동결 창 분할 가드(TH_SPLIT 31.0)는 그대로 앞에
  둔다 — 겹침(gap 1,100/1,200틱)은 분할 가드가 먼저 잡고, 가드가 못 잡은 '창 앞'
  계단만 넓힌 창이 잡는다.

실험은 30편 모듈(`min_visible_track`)과 29편(`freeze_drift_est`)의 분포 도우미·AR(1)
생성기·진단기·폐루프를 그대로 확장해 쓰고, 고정 시드(기본 291001 — 30편과 같은
루프·경계 스트림) 6성분 표준화 잔차 AR(1) φ=0.3 합성 스트림만 쓴다(실기 측정 없음).

실행:
    python3 experiments/physical_ai/day31/prewindow_change_guard.py \\
        --json reports/physical-ai-day31/run.json
    python3 experiments/physical_ai/day31/gate31.py \\
        --json reports/physical-ai-day31/run.json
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

_ROOT = Path(__file__).resolve().parents[3]
try:  # 저장소 안에서 패키지로 불릴 때
    import numpy as np

    from experiments.physical_ai import calib_budget_attribution as D25
    from experiments.physical_ai import cause_lead_time as C27
    from experiments.physical_ai import compound_refreeze as C28
    from experiments.physical_ai import freeze_drift_est as F29
    from experiments.physical_ai import min_visible_track as M30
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
    from experiments.physical_ai import min_visible_track as M30  # type: ignore

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = M30.W0  # 200 — 기준선 창
V0 = M30.V0  # 100 — 홀드아웃 검증
L0 = M30.L0  # 300 — 표준 리드 타임
THR = M30.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = M30.A_MIN
A_MAX = M30.A_MAX
A_STAR_CONST = M30.A_STAR_CONST

BLK_L = M30.BLK_L  # 10 — 블록 길이(틱)
BLK_B = M30.BLK_B  # 80 — 800틱 창의 블록 수
BLK_SPAN = M30.BLK_SPAN  # 800
G_BLK = M30.G_BLK  # 블록 평균을 R-공분산 단위로 되돌리는 배율
TH_STEP = M30.TH_STEP  # 20.0
TH_DRIFT = M30.TH_DRIFT  # 20.0
TH_KINK = M30.TH_KINK  # 30.0
TH_SLOPE = M30.TH_SLOPE  # 20.0
TH_VAR = M30.TH_VAR  # 1.30
CHECK_C = M30.CHECK_C  # 25
CLEAR_Q = M30.CLEAR_Q  # 50
CLEAR_HOLD = M30.CLEAR_HOLD  # 2
H_ALLOW = M30.H_ALLOW  # 1
C_FRESH = M30.C_FRESH  # 68
COMP_CONFIRM = M30.COMP_CONFIRM  # 2
CLEAR_THR = M30.CLEAR_THR
TH_TRACK = M30.TH_TRACK  # 32.0 — 29편 800틱 창 기울기 게이트
TH_JUMP = M30.TH_JUMP  # 1.5
TH_SPLIT = M30.TH_SPLIT  # 31.0 — 29편 재동결 창(200틱) 분할 검정 문턱
SPLIT_BLOCKS = M30.SPLIT_BLOCKS  # 20
SPLIT_GRID = M30.SPLIT_GRID  # 4..16
SPAN_W = M30.SPAN_W  # 1600 — 30편 긴 창 길이(틱)
TH_TRACK_W = M30.TH_TRACK_W  # 30.0 — 30편 1,600틱 창 기울기 게이트
M_VIS = M30.M_VIS  # 600 — 30편 재동결 전 최소 가시 시간
C_FRESH_W = 68  # 단위 검사용 참조(5분류 최근성 기준은 그대로)
QUIET_MIN = M30.QUIET_MIN  # 2
CONFIRM_EV = M30.CONFIRM_EV  # 2

# ── 31편: 창 앞 변화점 가드 ─────────────────────────────────────────────────
PRE_SPAN = W0 + M_VIS  # 800 — 넓힌 분할 검정 창 [t−W0−M_VIS, t)
PRE_BLOCKS = PRE_SPAN // BLK_L  # 80 — 10틱 블록
PRE_GRID = F29.C_GRID  # 변화점 후보 블록 c 4..76 (양쪽 40틱 이상, 73개)
TH_PRE = 2.0  # T_pre = jump_ev 문턱 (정상 2,000창 최댓값 1.501 · 드리프트 max 1.38)
PRE_GAPS = (600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500)
PRE_AMP = (1.0, 1.5, 2.0, 3.0)  # 두 번째 계단 세기(σ) 스윕 — 첫 계단은 2σ
PRE_POS = (4, 10, 20, 30, 40, 50, 60, 70, 76)  # 교정용 계단 위치(블록)
PRE_MVIS_M = (0, 150, 300, 450, 600, 750)  # 가드 + 최소 가시 폴백 M 스윕
CAL_T = 1800
CAL_T_OBS = 1600  # 창 [800, 1600)
N_CAL = 2000  # 정상·드리프트 창 표본
N_CAL_STEP = 300  # 위치·세기별 표본
CAL_BATCH = 250  # rolling_sums 메모리(250 × 1801 × 21 × 8 B ≈ 72 MB)

FLAGS31: dict[str, dict[str, Any]] = {
    # 28편 기준선 — 추적 없음 · 분할 가드 없음
    "CAUSE_K_F1200": dict(track=None, split=False, wide=False, mvis=None, pre=False),
    # 29편 최선 — 800틱 평행선 회귀 + 게이트 32 + 분할 재동결 가드
    "TRACK_SPLIT_F1200": dict(
        track="seg", split=True, wide=False, mvis=None, pre=False
    ),
    # 30편 A — 게이트 판정은 그대로, 기울기·절편만 1,600틱 창에서
    "SMOOTH_SPLIT_F1200": dict(
        track="seg", split=True, wide=True, mvis=None, pre=False
    ),
    # 30편 제안 — 긴 창 + 최소 가시 시간 600틱
    "SMOOTH_MV600_F1200": dict(
        track="seg", split=True, wide=True, mvis=M_VIS, pre=False
    ),
    # 31편 제안 — 긴 창 + 창 앞 변화점 가드(넓힌 창 [t−800, t) · TH_PRE 2.0)
    "PRE_F1200": dict(track="seg", split=True, wide=True, mvis=None, pre=True),
    # 31편 + 최소 가시 폴백 — 가드가 못 잡은 계단은 30편 가드가 맡는다
    "PRE_MV600_F1200": dict(track="seg", split=True, wide=True, mvis=M_VIS, pre=True),
}
for _m in PRE_MVIS_M:
    if _m in (0, M_VIS):
        continue
    FLAGS31[f"PRE_MV{_m}_F1200"] = dict(
        track="seg", split=True, wide=True, mvis=_m, pre=True
    )
del _m

LOOP_POL = (
    "CAUSE_K_F1200",
    "TRACK_SPLIT_F1200",
    "SMOOTH_SPLIT_F1200",
    "SMOOTH_MV600_F1200",
    "PRE_F1200",
    "PRE_MV600_F1200",
)
BOUNDARY_POL = LOOP_POL
STRENGTH_POL = ("SMOOTH_MV600_F1200", "PRE_F1200", "PRE_MV600_F1200")
LOOP_SCEN = M30.LOOP_SCEN
T_C = M30.T_C  # 4800
N_C = M30.N_C  # 60
WARM = M30.WARM  # 800
DRIFT_STEP_D = M30.DRIFT_STEP_D  # 0.002
STEP_TWO_T = C28.STEP_TWO_T  # (1800, 2200)
STRENGTH_GAP = 1000
seg_slope_wide = M30.seg_slope_wide  # 30편 1,600틱 평행선 회귀(wide 정책용)


# ═══════════════════════════════════════════════════════════════════════════
# 1. 창 앞 변화점 가드 — 넓힌 창 평행선 회귀의 절편 이동 증거
# ═══════════════════════════════════════════════════════════════════════════


def pre_change_test(cs1: np.ndarray, ts) -> dict[str, np.ndarray]:
    """[t−800, t) 창의 창 앞 계단 증거 — 평행선 회귀의 절편 이동.

    29편 `seg_slope` 가 마지막 800틱(= W0 200 + M_VIS 600) 블록 80개에
    U_b = α + β·x_b + γ·1[b ≥ c] (c 4..76) 를 적는다. 계단이 있으면 γ 가 절편
    이동으로 흡수되고 공통 기울기 β 는 드리프트만 담는다. T_pre = jumpᵀR⁻¹jump 는
    절편 이동의 마할라노비스 크기다 — 선형 드리프트에는 0, 계단에만 큰다.

    반환: tstat(T_pre) · cstar(블록) · cp(변화점 틱 = t − (80 − c*)·10) · jump · beta
    """
    r = F29.seg_slope(cs1, ts)
    m = cs1.shape[0]
    ts_b = np.broadcast_to(np.asarray(ts, dtype=int), (m,))
    cp = ts_b - (BLK_B - r["cstar"]) * BLK_L
    return {
        "tstat": r["jump_ev"],
        "cstar": r["cstar"],
        "cp": cp,
        "jump": r["jump"],
        "beta": r["beta"],
    }


def wide_blocked_split(cs1: np.ndarray, ts) -> tuple[np.ndarray, np.ndarray]:
    """넓힌 창 [t−800, t) 의 '단순' 블록 분할 검정 — 드리프트에 켜지는지 비교용.

    10틱 블록 80개에서 경계 c 4..76 마다 두 토막 평균 차 d 의
    T_c = (dᵀR⁻¹d)/(1/c + 1/(80−c)). 29편 split_stat 의 20블록 창을 80블록으로
    넓힌 것과 같은 식이다 — 기울기(드리프트)를 먹을 항이 없어 드리프트에서도 큰다.
    반환: T_max(m,) · 경계 c*(m,).
    """
    ts_b = np.broadcast_to(np.asarray(ts, dtype=int), (cs1.shape[0],))
    U = C28._blocks(cs1, ts_b)
    V = U[:, BLK_B - PRE_BLOCKS :, :]
    m = V.shape[0]
    Tmax = np.zeros(m)
    cbest = np.zeros(m, dtype=int)
    for c in PRE_GRID:
        d = V[:, c:, :].mean(axis=1) - V[:, :c, :].mean(axis=1)
        q = np.einsum("mi,ij,mj->m", d, R_INV, d)
        T = q / (1.0 / c + 1.0 / (PRE_BLOCKS - c))
        upd = T > Tmax
        Tmax[upd] = T[upd]
        cbest[upd] = c
    return Tmax, cbest


def gap_stream(
    gap: int, rng: np.random.Generator, n: int, amp2: float = 2.0
):
    """29편 loop_stream29 의 step_two_g<gap> 과 같은 스트림(amp2 로 2차 계단 세기).

    t1 ∈ [1800, 2200) 에 +2σ 계단, t2 = t1 + gap 에 +amp2 계단.
    """
    z = D25.gen_ar1(rng, n, T_C, PHI)
    t1 = rng.integers(STEP_TWO_T[0], STEP_TWO_T[1], size=n)
    t2 = t1 + gap
    for i in range(n):
        z[i, t1[i] :, 0] += 2.0
        if t2[i] < T_C:
            z[i, t2[i] :, 0] += amp2
    return z, t1, None, t2


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실험 B — 폐루프: 창 앞 변화점 가드 (run_policy31)
# ═══════════════════════════════════════════════════════════════════════════


def run_policy31(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """30편 run_policy30 의 확장 — 창 앞 변화점 가드(pre).

    pre=False 이면 30편과 같은 경로(같은 수치)를 돈다.
    pre=True  → 재동결 수명이 다한 체크에서 분할 가드(200틱 창 · TH_SPLIT)가 못 잡은
                스트림에 [t−800, t) 평행선 회귀의 절편 이동 증거 T_pre ≥ TH_PRE
                (2.0)를 본다. 켜지면 변화점 cp 로 [cp−W, cp) 재동결(phase 3 · 수명
                다시 1,200 · anchor_next) — 계단은 계단 전 기준선 위에 남는다.
                최소 가시 폴백(mvis)은 가드가 못 잡은 나머지 스트림에만 걸린다.
    """
    N, T, _ = z.shape
    fl = FLAGS31[policy]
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
                # 31편 창 앞 변화점 가드 — 넓힌 창 [t−800, t) 의 절편 이동 증거.
                # 분할 가드가 못 잡은 '창 앞' 계단을 찾아 [cp−W, cp) 로 재동결한다.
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

# ═══════════════════════════════════════════════════════════════════════════
# 3. 실험 A — 창 앞 계단 증거 T_pre 교정 · 드리프트/분산 오탐 · 위치·세기 검출력
# ═══════════════════════════════════════════════════════════════════════════


def _cal_pack(v: np.ndarray, thr: float) -> dict[str, Any]:
    return {
        "n": int(len(v)),
        "q50": round(float(np.quantile(v, 0.50)), 3),
        "q90": round(float(np.quantile(v, 0.90)), 3),
        "q99": round(float(np.quantile(v, 0.99)), 3),
        "q995": round(float(np.quantile(v, 0.995)), 3),
        "q999": round(float(np.quantile(v, 0.999)), 3),
        "max": round(float(v.max()), 3),
        "threshold": thr,
        "fp_pct": round(float((v >= thr).mean() * 100), 2),
    }


def _cal_windows(make, n: int, batch: int = CAL_BATCH) -> dict[str, np.ndarray]:
    """배치로 나눠 [800, 1600) 창 통계(T_pre · 단순 블록 분할)를 모은다."""
    out_t, out_c, out_s = [], [], []
    left = n
    while left > 0:
        b = min(batch, left)
        z = make(b)
        cs1, _ = D25.rolling_sums(z)
        ts = np.full(b, CAL_T_OBS)
        r = pre_change_test(cs1, ts)
        s_, _ = wide_blocked_split(cs1, ts)
        out_t.append(r["tstat"])
        out_c.append(r["cstar"])
        out_s.append(s_)
        left -= b
    return {
        "tstat": np.concatenate(out_t),
        "cstar": np.concatenate(out_c),
        "split": np.concatenate(out_s),
    }


def calibration_experiment(seed: int) -> dict[str, Any]:
    """T_pre(절편 이동 증거) 문턱 교정과 적용 범위.

    정상 · 선형 드리프트(δ 0.002/0.004) · 분산 드리프트(1→1.5 배) 창 [800, 1600) 에서
    T_pre 분포와 단순 블록 분할 검정(80블록) 분포를 나란히 잰다. 계단 +2σ 를 위치
    4..76 블록, 세기 1.0~3.0σ 로 옮겨 검출률과 변화점 추정(c* 적중률)을 본다.
    """
    out: dict[str, Any] = {"windows": {}, "position": {}, "amplitude": {}, "mixed": {}}
    rng = np.random.default_rng(seed)
    T = CAL_T
    tt = np.arange(T, dtype=float) / (T - 1)
    var_scale = 1.0 + 0.5 * tt

    def mk_null(b: int) -> np.ndarray:
        return D25.gen_ar1(rng, b, T, PHI)

    def mk_drift(d: float):
        def f(b: int) -> np.ndarray:
            z = D25.gen_ar1(rng, b, T, PHI)
            z[:, :, 0] += d * np.arange(T, dtype=float)[None, :]
            return z

        return f

    def mk_var(b: int) -> np.ndarray:
        return D25.gen_ar1(rng, b, T, PHI) * var_scale[None, :, None]

    packs: dict[str, dict[str, np.ndarray]] = {}
    for name, mk in (
        ("null", mk_null),
        ("drift_002", mk_drift(0.002)),
        ("drift_004", mk_drift(0.004)),
        ("var_drift", mk_var),
    ):
        packs[name] = _cal_windows(mk, N_CAL)
    # 단순 블록 분할 검정의 문턱은 정상 창 q999 로 잡아 가장 관대하게 준다
    split_thr = round(float(np.quantile(packs["null"]["split"], 0.999)), 1)
    for name, pk in packs.items():
        out["windows"][name] = {
            "n": int(len(pk["tstat"])),
            "step": _cal_pack(pk["tstat"], TH_PRE),
            "split": _cal_pack(pk["split"], split_thr),
        }
    out["split_threshold"] = split_thr

    for c in PRE_POS:
        tstep = CAL_T_OBS - (BLK_B - c) * BLK_L  # = 800 + 10·c

        def mk_step(b: int, tstep: int = tstep, amp: float = 2.0) -> np.ndarray:
            z = D25.gen_ar1(rng, b, T, PHI)
            z[:, tstep:, 0] += amp
            return z

        pk = _cal_windows(mk_step, N_CAL_STEP)
        out["position"][str(c)] = {
            "cstar_median": int(np.median(pk["cstar"])),
            "cstar_exact_pct": round(float((pk["cstar"] == c).mean() * 100), 1),
            "step": _cal_pack(pk["tstat"], TH_PRE),
        }

    c_mid = 40
    tstep_mid = CAL_T_OBS - (BLK_B - c_mid) * BLK_L
    for amp in PRE_AMP:
        def mk_amp(b: int, amp: float = amp) -> np.ndarray:
            z = D25.gen_ar1(rng, b, T, PHI)
            z[:, tstep_mid:, 0] += amp
            return z

        pk = _cal_windows(mk_amp, N_CAL_STEP)
        out["amplitude"][f"{amp:.1f}"] = {
            "cstar_median": int(np.median(pk["cstar"])),
            "cstar_exact_pct": round(float((pk["cstar"] == c_mid).mean() * 100), 1),
            "step": _cal_pack(pk["tstat"], TH_PRE),
        }

    def mk_dmix(b: int) -> np.ndarray:
        z = D25.gen_ar1(rng, b, T, PHI)
        z[:, :, 0] += 0.002 * np.arange(T, dtype=float)[None, :]
        z[:, tstep_mid:, 0] += 2.0
        return z

    def mk_vmix(b: int) -> np.ndarray:
        z = D25.gen_ar1(rng, b, T, PHI) * var_scale[None, :, None]
        z[:, tstep_mid:, 0] += 2.0
        return z

    for name, mk in (("drift_002_step_2", mk_dmix), ("var_drift_step_2", mk_vmix)):
        pk = _cal_windows(mk, N_CAL_STEP)
        out["mixed"][name] = {
            "cstar_median": int(np.median(pk["cstar"])),
            "step": _cal_pack(pk["tstat"], TH_PRE),
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실험 B — 경계 gap 스윕 · 세기 스윕 · M 스윕 · 폐루프 8시나리오
# ═══════════════════════════════════════════════════════════════════════════


def boundary_experiment(
    seed: int, gaps: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """gap 600~1,500틱 × 6정책 — 두 번째 계단이 재동결 시점과 어디에 겹치는가.

    gaps 를 주면 그 gap 만 돌린다(긴 실행을 조각내 돌릴 때 쓴다).
    """
    gaps_use = PRE_GAPS if gaps is None else gaps
    rows: list[dict[str, Any]] = []
    for gap in gaps_use:
        rng = np.random.default_rng(seed + 500 + (gap - 1000))
        z, step_t, clear_t, step2_t = gap_stream(gap, rng, N_C)
        for policy in BOUNDARY_POL:
            r = run_policy31(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{gap}"
            r["gap"] = gap
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(gaps_use),
        "policies": list(BOUNDARY_POL),
        "T": T_C,
        "N": N_C,
    }


def strength_experiment(seed: int) -> dict[str, Any]:
    """gap 1,000틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ × 3정책(같은 스트림)."""
    rows: list[dict[str, Any]] = []
    for amp in PRE_AMP:
        rng = np.random.default_rng(seed + 500)  # gap 1,000 경계와 같은 씨드
        z, step_t, clear_t, step2_t = gap_stream(STRENGTH_GAP, rng, N_C, amp2=amp)
        for policy in STRENGTH_POL:
            r = run_policy31(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{STRENGTH_GAP}_amp{amp:.1f}"
            r["gap"] = STRENGTH_GAP
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": list(PRE_AMP),
        "policies": list(STRENGTH_POL),
        "T": T_C,
        "N": N_C,
    }


def mvis_sweep(seed: int) -> dict[str, Any]:
    """PRE 가드 + 최소 가시 폴백 M 스윕 — gap 1,000틱 × M 0/150/300/450/600/750."""
    rows: list[dict[str, Any]] = []
    rng = np.random.default_rng(seed + 500)
    z, step_t, clear_t, step2_t = gap_stream(STRENGTH_GAP, rng, N_C)
    for m in PRE_MVIS_M:
        policy = (
            "PRE_F1200"
            if m == 0
            else ("PRE_MV600_F1200" if m == M_VIS else f"PRE_MV{m}_F1200")
        )
        r = run_policy31(z, step_t, policy, None, step2_t)
        r["scenario"] = f"step_two_g{STRENGTH_GAP}"
        r["gap"] = STRENGTH_GAP
        r["mvis"] = m
        rows.append(r)
    return {
        "rows": rows,
        "mvis": list(PRE_MVIS_M),
        "gap": STRENGTH_GAP,
        "T": T_C,
        "N": N_C,
    }


def loop_experiment(
    seed: int, indices: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """8시나리오 × 6정책 — 30편과 같은 씨드·같은 스트림(조각내면 시나리오 번호)."""
    rows: list[dict[str, Any]] = []
    use = range(len(LOOP_SCEN)) if indices is None else indices
    for si in use:
        scen = LOOP_SCEN[si]
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL:
            r = run_policy31(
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
            "calibration": seed + 600,
            "boundary": seed + 400,
            "strength": seed + 400,
            "sweep": seed + 400,
            "loop": seed + 300,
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
            "pre_grid": [int(PRE_GRID[0]), int(PRE_GRID[-1])],
            "n_pre_grid": int(len(PRE_GRID)),
            "th_pre": TH_PRE,
            "th_track": TH_TRACK,
            "th_track_w": TH_TRACK_W,
            "th_jump": TH_JUMP,
            "th_split": TH_SPLIT,
            "split_blocks": SPLIT_BLOCKS,
            "check_c": CHECK_C,
            "clear_thr": round(CLEAR_THR, 2),
            "h_allow": H_ALLOW,
            "c_fresh": C_FRESH_W,
            "m_vis": M_VIS,
            "quiet_min": QUIET_MIN,
            "confirm_ev": CONFIRM_EV,
            "lifetime_f": 1200,
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "drift_step_d": DRIFT_STEP_D,
            "pre_gaps": list(PRE_GAPS),
            "pre_amp": list(PRE_AMP),
            "pre_pos": list(PRE_POS),
            "pre_mvis_m": list(PRE_MVIS_M),
            "cal_t": CAL_T,
            "cal_t_obs": CAL_T_OBS,
            "n_cal": N_CAL,
            "n_cal_step": N_CAL_STEP,
            "strength_gap": STRENGTH_GAP,
            "loop_pol": list(LOOP_POL),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "n_cal": N_CAL,
                "n_cal_step": N_CAL_STEP,
                "n_position": len(PRE_POS),
                "n_amplitude": len(PRE_AMP),
                "n_mixed": 2,
                "n_boundary_gaps": len(PRE_GAPS),
                "n_boundary_policies": len(BOUNDARY_POL),
                "n_strength_amps": len(PRE_AMP),
                "n_strength_policies": len(STRENGTH_POL),
                "n_sweep_m": len(PRE_MVIS_M),
                "n_loop_policies": len(LOOP_POL),
                "n_loop_scenarios": len(LOOP_SCEN),
                "N_C": N_C,
                "T_C": T_C,
            },
        },
        "samples": {
            "calibration_windows": 4 * N_CAL
            + N_CAL_STEP * (len(PRE_POS) + len(PRE_AMP) + 2),
            "calibration_streams": 4 * N_CAL
            + N_CAL_STEP * (len(PRE_POS) + len(PRE_AMP) + 2),
            "boundary_ticks": len(PRE_GAPS)
            * len(BOUNDARY_POL)
            * N_C
            * (T_C - W0),
            "strength_ticks": len(PRE_AMP) * len(STRENGTH_POL) * N_C * (T_C - W0),
            "sweep_ticks": len(PRE_MVIS_M) * N_C * (T_C - W0),
            "loop_ticks": len(LOOP_POL) * len(LOOP_SCEN) * N_C * (T_C - W0),
        },
        "determinism": fp,
    }


def run_all(seed: int = 291001, only: list[str] | None = None) -> dict[str, Any]:
    """전체 실험을 돌린다. only 로 조각을 고를 수 있다(긴 실행을 나눌 때).

    only 토큰: "cal" · "strength" · "sweep" · "bnd:600,700" · "loop:0,1,2,3".
    """
    t0 = time.perf_counter()
    res = _skeleton(seed)
    done: list[str] = []
    default_parts = ["cal", "bnd", "strength", "sweep", "loop"]
    for tok in only if only is not None else default_parts:
        if tok == "cal":
            res["calibration"] = calibration_experiment(seed + 600)
            done.append(tok)
        elif tok == "strength":
            res["strength"] = strength_experiment(seed + 400)
            done.append(tok)
        elif tok == "sweep":
            res["sweep"] = mvis_sweep(seed + 400)
            done.append(tok)
        elif tok.startswith("bnd"):
            gaps: tuple[int, ...] = PRE_GAPS
            if ":" in tok:
                gaps = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["boundary"] = boundary_experiment(seed + 400, gaps)
            done.append(tok)
        elif tok.startswith("loop"):
            idxs = None
            if ":" in tok:
                idxs = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["loop"] = loop_experiment(seed + 300, idxs)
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
    ap.add_argument("--only", default=None, help="예: cal / bnd:600,700 / loop:0,1")
    args = ap.parse_args()
    only = None if not args.only else args.only.split(";")
    res = run_all(args.seed, only)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out} parts {res['parts']}")
    if "calibration" in res:
        for name, w in res["calibration"]["windows"].items():
            s = w["step"]
            sp = w["split"]
            print(
                f"cal {name:<10} step q995 {s['q995']:.3f} max {s['max']:.3f} "
                f"fp {s['fp_pct']:.2f}% | split thr {sp['threshold']} "
                f"q995 {sp['q995']} max {sp['max']} fp {sp['fp_pct']:.1f}%"
            )
    for r in res.get("boundary", {}).get("rows", []):
        print(
            f"bnd g{r['gap']} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late2 {r.get('late2_alarm_pct')} vis {r.get('step2_visible_median')} "
            f"pre {r.get('pre_refreezes_per_episode')} "
            f"split {r.get('split_refreezes_per_episode')} "
            f"det2 {r.get('detect2_200_pct')} def {r['defer_checks_per_episode']}"
        )
    for r in res.get("loop", {}).get("rows", []):
        print(
            f"loop {r['scenario']:<11} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late {r.get('late_alarm_pct')} det {r.get('detect_200_pct')} "
            f"pre {r.get('pre_refreezes_per_episode')} "
            f"def {r['defer_checks_per_episode']} gate {r.get('gate_on_checks_pct')}"
        )


if __name__ == "__main__":
    main()
