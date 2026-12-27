"""조기 창 앞 가드 — 동결 중 25틱마다 창 앞 변화점을 보고 바로 재동결 (로봇 QA #32).

31편의 창 앞 변화점 가드(넓힌 창 [t−800, t) 의 절편 이동 증거 T_pre, 문턱 2.0)는
재동결 수명 F=1,200틱이 다한 체크에서만 돌았다. 그래서 두 번째 계단이 수명보다 먼저
오는 창 앞 경계(gap 600~900틱)에서는 수명 만료까지 동결 기준선이 첫 계단 앞(0)에
머물러 두 계단이 기준선 위 +4σ 로 보이는 65 %/틱 알람을 그대로 냈다 — gap 700틱에서
전체 알람 9.5210 % · late2 51.3389 %(30편 MV600 10.1569 % · 53.8 %).

이번 편의 질문: **동결 중에 창 앞 계단이 보이면 수명을 기다리지 않고 바로 재동결하면
어떻게 되는가?**

  **조기 창 앞 가드** — 동결(phase 3) 중 체크(25틱마다)에서 동결 수명이 아직 남았어도
  넓힌 창 [t−800, t) 의 평행선 회귀 절편 이동 증거 T_pre 를 본다. T_pre ≥ TH_EARLY 이고
  변화점 cp = t − (80 − c*)·10 이 **동결 시작 뒤**(cp ≥ freeze_start + EARLY_MARGIN)면
  수명 만료를 기다리지 않고 창을 [cp−W, cp) 로 밀어 재동결한다(계단 전 수준 기준선 ·
  수명 다시 1,200틱). cp 마진(EARLY_MARGIN 100틱)은 동결을 부른 첫 계단이 아직 넓힌
  창에 남아 있을 때 추정 오차로 다시 켜지는 것을 막는다.

검증은 네 갈래다. ① **조기 점검 교정** — 같은 스트림을 25틱 간격 49번(1,200틱) 반복해
점검했을 때의 오탐 예산(정상 · δ0.002 · δ0.004 · 분산 드리프트)과 계단 검출 지연,
그리고 첫 계단이 창에 남은 동안의 마진 스윕(0/50/100/200틱). ② **경계** — gap
300~1,500틱 13개 × 9정책 × 60스트림. ③ **세기 스윕** — gap 700틱에서 두 번째 계단
1.0/1.5/2.0/3.0σ × 4정책. ④ **폐루프** — 30편과 같은 8시나리오 × 9정책 × 60스트림.

실험은 31편 모듈(`prewindow_change_guard`)의 `pre_change_test` · `gap_stream` · 문턱과
30편(`min_visible_track`) · 29편(`freeze_drift_est`)의 폐루프를 그대로 쓰고, 고정 시드
(기본 291001 — 30·31편과 같은 루프·경계 스트림)의 6성분 표준화 잔차 AR(1) φ=0.3 합성
스트림만 쓴다(실기 측정 없음).

실행:
    python3 experiments/physical_ai/day32/early_prewindow_guard.py \\
        --json reports/physical-ai-day32/run.json
    python3 experiments/physical_ai/day32/gate32.py \\
        --json reports/physical-ai-day32/run.json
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
    from experiments.physical_ai.day31 import prewindow_change_guard as P31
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
    from experiments.physical_ai.day31 import (  # type: ignore
        prewindow_change_guard as P31,
    )

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = P31.W0  # 200 — 기준선 창
V0 = P31.V0  # 100 — 홀드아웃 검증
L0 = P31.L0  # 300 — 표준 리드 타임
THR = P31.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = P31.A_MIN
A_MAX = P31.A_MAX
A_STAR_CONST = P31.A_STAR_CONST

BLK_L = P31.BLK_L  # 10 — 블록 길이(틱)
BLK_B = P31.BLK_B  # 80 — 800틱 창의 블록 수
BLK_SPAN = P31.BLK_SPAN  # 800
G_BLK = P31.G_BLK
TH_STEP = P31.TH_STEP  # 20.0
TH_DRIFT = P31.TH_DRIFT  # 20.0
TH_KINK = P31.TH_KINK  # 30.0
TH_SLOPE = P31.TH_SLOPE  # 20.0
TH_VAR = P31.TH_VAR  # 1.30
CHECK_C = P31.CHECK_C  # 25
CLEAR_Q = P31.CLEAR_Q  # 50
CLEAR_HOLD = P31.CLEAR_HOLD  # 2
H_ALLOW = P31.H_ALLOW  # 1
C_FRESH = P31.C_FRESH  # 68
COMP_CONFIRM = P31.COMP_CONFIRM  # 2
CLEAR_THR = P31.CLEAR_THR
TH_TRACK = P31.TH_TRACK  # 32.0 — 29편 800틱 창 기울기 게이트
TH_JUMP = P31.TH_JUMP  # 1.5
TH_SPLIT = P31.TH_SPLIT  # 31.0 — 29편 재동결 창(200틱) 분할 검정 문턱
SPLIT_BLOCKS = P31.SPLIT_BLOCKS  # 20
SPLIT_GRID = P31.SPLIT_GRID  # 4..16
SPAN_W = P31.SPAN_W  # 1600 — 30편 긴 창 길이(틱)
TH_TRACK_W = P31.TH_TRACK_W  # 30.0 — 30편 1,600틱 창 기울기 게이트
M_VIS = P31.M_VIS  # 600 — 30편 재동결 전 최소 가시 시간
QUIET_MIN = P31.QUIET_MIN  # 2
CONFIRM_EV = P31.CONFIRM_EV  # 2
PRE_SPAN = P31.PRE_SPAN  # 800 — 넓힌 분할 검정 창 [t−W0−M_VIS, t)
PRE_BLOCKS = P31.PRE_BLOCKS  # 80
PRE_GRID = P31.PRE_GRID  # 변화점 후보 블록 c 4..76
TH_PRE = P31.TH_PRE  # 2.0 — 31편 창 앞 계단 증거 문턱
PRE_GAPS = P31.PRE_GAPS
PRE_AMP = P31.PRE_AMP
PRE_POS = P31.PRE_POS
PRE_MVIS_M = P31.PRE_MVIS_M
CAL_T = P31.CAL_T
CAL_T_OBS = P31.CAL_T_OBS
N_CAL = P31.N_CAL
N_CAL_STEP = P31.N_CAL_STEP
CAL_BATCH = P31.CAL_BATCH

# ── 32편: 조기 창 앞 가드 ────────────────────────────────────────────────────
EARLY_MARGIN = 100  # cp ≥ freeze_start + 100틱 — 동결을 부른 첫 계단을 다시 잡지 않는다
EARLY_MIN = 100  # 동결 시작 뒤 최소 100틱부터 조기 점검
EARLY_QCL = 100.0  # qcl 하한 — 해제(기준선 복귀)가 아닌 새 계단만 잡는다
EARLY_THS = (2.0, 2.5, 3.0)  # T_pre 문턱 스윕
EARLY_MARGINS = (0, 50, 100, 200)  # 마진 스윕(교정)
GAPS32 = (300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500)
AMP32 = (1.0, 1.5, 2.0, 3.0)
STRENGTH_GAP32 = 700
N_C = P31.N_C  # 60
T_C = P31.T_C  # 4800
WARM = P31.WARM  # 800
DRIFT_STEP_D = P31.DRIFT_STEP_D
STEP_TWO_T = P31.STEP_TWO_T
LOOP_SCEN = P31.LOOP_SCEN
# 조기 점검 교정 — 25틱 간격 49번(1,200틱) 반복 점검
EARLY_CAL_N = 200
EARLY_CAL_T = 2600
EARLY_CAL_T0 = 1000  # 가상 동결 시작 틱
EARLY_CAL_CHECK0 = 1000
EARLY_CAL_CHECK1 = 2200
EARLY_CAL_CHECK_STEP = 25
EARLY_CAL_GAPS = (300, 400, 500, 600, 700, 800, 900, 1000)
EARLY_CAL_AMPS = (1.0, 1.5, 2.0, 3.0)
EARLY_CAL_AMP_GAP = 700
EARLY_CAL_FIRST_STEP_T = 1600  # 마진 스윕용 첫 계단
EARLY_CAL_FREEZE_LAG = 31  # 동결 시작 = 첫 계단 + 31틱(step 시나리오 중앙값)
EARLY_CAL_MARGIN_END = 2360  # 첫 계단이 창 [t−800, t) 밖으로 나가는 시각

FLAGS32: dict[str, dict[str, Any]] = {}
for _k, _fl in P31.FLAGS31.items():
    FLAGS32[_k] = dict(_fl, early=False, th_early=TH_PRE, margin=EARLY_MARGIN)
del _k, _fl
FLAGS32.update(
    {
        # 32편 대조 — 마진 0(동결 시작 직후 첫 계단이 남은 창에서도 켜질 수 있다)
        "EARLY_M0_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=None,
            pre=True,
            early=True,
            th_early=2.0,
            margin=0,
        ),
        # 32편 대조 — qcl 하한 없이(해제 계단도 조기 재동결 — 비용 측정용)
        "EARLY_NOQCL_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=None,
            pre=True,
            early=True,
            th_early=2.0,
            margin=EARLY_MARGIN,
            need_qcl=False,
        ),
        # 32편 제안 — 조기 창 앞 가드(TH 2.0 · 마진 100 · qcl ≥ EARLY_QCL)
        "EARLY_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=None,
            pre=True,
            early=True,
            th_early=2.0,
            margin=EARLY_MARGIN,
        ),
        # 문턱 스윕 — 더 보수적인 T_pre 문턱
        "EARLY_T25_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=None,
            pre=True,
            early=True,
            th_early=2.5,
            margin=EARLY_MARGIN,
        ),
        "EARLY_T30_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=None,
            pre=True,
            early=True,
            th_early=3.0,
            margin=EARLY_MARGIN,
        ),
        # 조기 가드 + 약한 계단 폴백(30편 최소 가시 M=600)
        "EARLY_MV600_F1200": dict(
            track="seg",
            split=True,
            wide=True,
            mvis=M_VIS,
            pre=True,
            early=True,
            th_early=2.0,
            margin=EARLY_MARGIN,
        ),
    }
)

BASE_POL32 = (
    "SMOOTH_SPLIT_F1200",
    "SMOOTH_MV600_F1200",
    "PRE_F1200",
    "PRE_MV600_F1200",
)
EARLY_POL32 = (
    "EARLY_M0_F1200",
    "EARLY_NOQCL_F1200",
    "EARLY_F1200",
    "EARLY_T25_F1200",
    "EARLY_T30_F1200",
    "EARLY_MV600_F1200",
)
BOUNDARY_POL32 = BASE_POL32 + EARLY_POL32
LOOP_POL32 = BOUNDARY_POL32
STRENGTH_POL32 = (
    "SMOOTH_MV600_F1200",
    "PRE_F1200",
    "EARLY_F1200",
    "EARLY_MV600_F1200",
)

# 31편 도우미를 그대로 쓴다 — 창 앞 계단 증거 · 넓힌 분할 검정 · gap 스트림
pre_change_test = P31.pre_change_test
wide_blocked_split = P31.wide_blocked_split
gap_stream = P31.gap_stream
seg_slope_wide = P31.seg_slope_wide


StreamMaker = Callable[[np.random.Generator, int], np.ndarray]


# ═══════════════════════════════════════════════════════════════════════════
# 1. 폐루프 — 조기 창 앞 가드 (run_policy32)
# ═══════════════════════════════════════════════════════════════════════════


def run_policy32(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """31편 run_policy31 의 확장 — 동결 중 조기 창 앞 가드(early).

    early=False 정책은 31편 `run_policy31` 에 그대로 위임한다(같은 수치 보장).
    early=True  → phase 3(동결) 중 체크(25틱마다)에서 동결 시작 뒤 EARLY_MIN(100)틱이
                  지난 스트림에 대해 넓힌 창 [t−800, t) 의 절편 이동 증거 T_pre 를 본다.
                  T_pre ≥ th_early · cp ≥ freeze_start + margin · qcl ≥ EARLY_QCL
                  (50틱 평균이 기준선에서 충분히 먼 — 해제가 아닌 새 계단)이면
                  수명 만료를 기다리지 않고 [cp−W, cp) 로 재동결한다
                  (phase 3 유지 · 수명 다시 1,200 · anchor_next). 수명이 다한 스트림은
                  31편의 분할 가드 → 창 앞 가드 →
                  최소 가시 폴백 → 보통 재동결 순서를 그대로 탄다.
    """
    fl = FLAGS32[policy]
    if not fl["early"]:
        base = P31.run_policy31(z, step_t, policy, clear_t, step2_t)
        base["early_refreezes_per_episode"] = 0.0
        base["early_after_steps_pct"] = None
        base["early_delay2_median"] = None
        return base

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
            # 5a) 32편 조기 창 앞 가드 — 수명이 남아도 창 앞 계단이 보이면 바로 재동결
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
                hitp = (
                    (rp["tstat"] >= th_early)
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
# 2. 조기 점검 교정 — 25틱 간격 49번 반복 점검의 오탐 예산 · 검출 지연 · 마진
# ═══════════════════════════════════════════════════════════════════════════


def _early_grid(
    cs1: np.ndarray, checks: tuple[int, ...]
) -> tuple[np.ndarray, np.ndarray]:
    """체크 시각마다 T_pre 와 cp 를 모은다 — (n, 체크 수) 행렬 두 개."""
    n = cs1.shape[0]
    tt = np.zeros((n, len(checks)))
    cc = np.zeros((n, len(checks)), dtype=int)
    for k, t in enumerate(checks):
        r = pre_change_test(cs1, t)
        tt[:, k] = r["tstat"]
        cc[:, k] = r["cp"]
    return tt, cc


def _rule_any_pct(
    tt: np.ndarray, cc: np.ndarray, th: float, freeze0: int, margin: int
) -> float:
    """스트림별로 한 번이라도 T_pre ≥ th 이고 cp ≥ freeze0 + margin 인 비율(%)."""
    hit = (tt >= th) & (cc >= freeze0 + margin)
    return round(float(hit.any(axis=1).mean() * 100), 2)


def early_calibration(seed: int) -> dict[str, Any]:
    """반복 점검의 오탐 예산 · 검출 지연 · 마진 스윕.

    같은 스트림을 25틱 간격 49번(EARLY_CAL_CHECK0..CHECK1) 점검한다 — 동결 한 번
    (수명 1,200틱)이 만드는 체크 수와 같다. 정상·드리프트 창에서 한 번이라도 규칙이
    켜지는 비율이 조기 가드의 오탐 예산이고, 계단 뒤 첫 켜짐까지의 체크 수가 검출
    지연이다.
    """
    rng = np.random.default_rng(seed)
    T = EARLY_CAL_T
    checks = tuple(range(EARLY_CAL_CHECK0, EARLY_CAL_CHECK1 + 1, EARLY_CAL_CHECK_STEP))
    t0 = EARLY_CAL_T0
    tt_axis = np.arange(T, dtype=float) / (T - 1)
    var_scale = 1.0 + 0.5 * tt_axis

    out: dict[str, Any] = {
        "n": EARLY_CAL_N,
        "T": T,
        "freeze0": t0,
        "checks": len(checks),
        "check_step": EARLY_CAL_CHECK_STEP,
        "ths": list(EARLY_THS),
        "margins": list(EARLY_MARGINS),
        "false": {},
        "steps": {},
        "amps": {},
        "margin": {},
    }

    def stream(mk: StreamMaker, n: int) -> np.ndarray:
        return mk(rng, n)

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

    # ① 반복 점검 오탐 예산
    for name, mk in (
        ("null", mk_null),
        ("drift_002", mk_drift(0.002)),
        ("drift_004", mk_drift(0.004)),
        ("var_drift", mk_var),
    ):
        z = stream(mk, EARLY_CAL_N)
        cs1, _ = D25.rolling_sums(z)
        tt, cc = _early_grid(cs1, checks)
        per_check = {
            f"{th:.1f}": round(float((tt >= th).mean() * 100), 2) for th in EARLY_THS
        }
        any_rule = {
            f"{th:.1f}": {
                str(m): _rule_any_pct(tt, cc, th, t0, m) for m in EARLY_MARGINS
            }
            for th in EARLY_THS
        }
        mx = tt.max(axis=1)
        out["false"][name] = {
            "per_check_pct": per_check,
            "any_rule_pct": any_rule,
            "max_tpre": {
                "q50": round(float(np.quantile(mx, 0.50)), 3),
                "q95": round(float(np.quantile(mx, 0.95)), 3),
                "max": round(float(mx.max()), 3),
            },
        }

    # ② 계단 검출 — 동결 시작 t0 뒤 gap 틱에 +2σ 계단(gap 300..1000)
    for gap in EARLY_CAL_GAPS:
        t_step = t0 + gap

        def mk_step(rg: np.random.Generator, n: int, ts: int = t_step) -> np.ndarray:
            z = D25.gen_ar1(rg, n, T, PHI)
            z[:, ts:, 0] += 2.0
            return z

        z = stream(mk_step, EARLY_CAL_N)
        cs1, _ = D25.rolling_sums(z)
        tt, cc = _early_grid(cs1, checks)
        chk = np.asarray(checks)
        by_th: dict[str, Any] = {}
        for th in EARLY_THS:
            hit = (tt >= th) & (cc >= t0 + EARLY_MARGIN)
            after = chk >= t_step
            det = hit[:, after].any(axis=1)
            first_idx = np.where(det, hit[:, after].argmax(axis=1), -1)
            delays = chk[after][first_idx[det]] - t_step
            before = chk < t_step
            by_th[f"{th:.1f}"] = {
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
        out["steps"][str(gap)] = by_th

    # ③ 세기 스윕 — gap 700틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ (TH 2.0 · 마진 100)
    t_amp = t0 + EARLY_CAL_AMP_GAP
    for amp in EARLY_CAL_AMPS:

        def mk_amp(rg: np.random.Generator, n: int, a: float = amp) -> np.ndarray:
            z = D25.gen_ar1(rg, n, T, PHI)
            z[:, t_amp:, 0] += a
            return z

        z = stream(mk_amp, EARLY_CAL_N)
        cs1, _ = D25.rolling_sums(z)
        tt, cc = _early_grid(cs1, checks)
        chk = np.asarray(checks)
        hit = (tt >= 2.0) & (cc >= t0 + EARLY_MARGIN)
        after = chk >= t_amp
        det = hit[:, after].any(axis=1)
        first_idx = np.where(det, hit[:, after].argmax(axis=1), -1)
        delays = chk[after][first_idx[det]] - t_amp
        out["amps"][f"{amp:.1f}"] = {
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
            "delay_median": round(float(np.median(delays)), 1) if len(delays) else None,
        }

    # ④ 마진 스윕 — 첫 계단(+2σ, 1600틱)이 동결 시작(1631틱) 뒤에도 창에 남아 있을 때
    #    조기 가드가 다시 켜지는 비율. 체크는 1650..2360틱.
    def mk_first(rg: np.random.Generator, n: int) -> np.ndarray:
        z = D25.gen_ar1(rg, n, T, PHI)
        z[:, EARLY_CAL_FIRST_STEP_T :, 0] += 2.0
        return z

    z = stream(mk_first, EARLY_CAL_N)
    cs1, _ = D25.rolling_sums(z)
    f0 = EARLY_CAL_FIRST_STEP_T + EARLY_CAL_FREEZE_LAG
    mchecks = tuple(
        range(f0 + 19, EARLY_CAL_MARGIN_END + 1, EARLY_CAL_CHECK_STEP)
    )
    tt, cc = _early_grid(cs1, mchecks)
    for th in EARLY_THS:
        out["margin"][f"{th:.1f}"] = {
            str(m): _rule_any_pct(tt, cc, th, f0, m) for m in EARLY_MARGINS
        }
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 경계 gap 스윕(300~1,500틱) · 세기 스윕(gap 700) · 폐루프 8시나리오
# ═══════════════════════════════════════════════════════════════════════════


def _gap_seed(seed: int, gap: int) -> int:
    """31편과 같은 gap 스트림 씨드 — gap 1,000 이면 seed + 500."""
    return seed + 500 + (gap - 1000)


def boundary_experiment(
    seed: int, gaps: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """gap 300~1,500틱 × 9정책 — 두 번째 계단이 동결 수명과 어디에 겹치는가."""
    gaps_use = GAPS32 if gaps is None else gaps
    rows: list[dict[str, Any]] = []
    for gap in gaps_use:
        rng = np.random.default_rng(_gap_seed(seed, gap))
        z, step_t, clear_t, step2_t = gap_stream(gap, rng, N_C)
        for policy in BOUNDARY_POL32:
            r = run_policy32(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{gap}"
            r["gap"] = gap
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(gaps_use),
        "policies": list(BOUNDARY_POL32),
        "T": T_C,
        "N": N_C,
    }


def strength_experiment(seed: int) -> dict[str, Any]:
    """gap 700틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ × 4정책(같은 스트림)."""
    rows: list[dict[str, Any]] = []
    for amp in AMP32:
        rng = np.random.default_rng(_gap_seed(seed, STRENGTH_GAP32))
        z, step_t, clear_t, step2_t = gap_stream(
            STRENGTH_GAP32, rng, N_C, amp2=amp
        )
        for policy in STRENGTH_POL32:
            r = run_policy32(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{STRENGTH_GAP32}_amp{amp:.1f}"
            r["gap"] = STRENGTH_GAP32
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": list(AMP32),
        "policies": list(STRENGTH_POL32),
        "T": T_C,
        "N": N_C,
    }


def loop_experiment(
    seed: int, indices: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """8시나리오 × 9정책 — 30·31편과 같은 씨드·같은 스트림(조각내면 시나리오 번호)."""
    rows: list[dict[str, Any]] = []
    use = range(len(LOOP_SCEN)) if indices is None else indices
    for si in use:
        scen = LOOP_SCEN[si]
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL32:
            r = run_policy32(
                z, step_t if step_t[0] >= 0 else None, policy, clear_t, step2_t
            )
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(LOOP_SCEN),
        "policies": list(LOOP_POL32),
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
    n_checks = len(
        range(EARLY_CAL_CHECK0, EARLY_CAL_CHECK1 + 1, EARLY_CAL_CHECK_STEP)
    )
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
            "early_ths": list(EARLY_THS),
            "early_margins": list(EARLY_MARGINS),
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
            "boundary_pol": list(BOUNDARY_POL32),
            "loop_pol": list(LOOP_POL32),
            "strength_pol": list(STRENGTH_POL32),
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
                "n_boundary_policies": len(BOUNDARY_POL32),
                "n_strength_amps": len(AMP32),
                "n_strength_policies": len(STRENGTH_POL32),
                "n_loop_policies": len(LOOP_POL32),
                "n_loop_scenarios": len(LOOP_SCEN),
                "N_C": N_C,
                "T_C": T_C,
            },
        },
        "samples": {
            "calibration_streams": cal_streams,
            "calibration_checks": cal_streams * n_checks,
            "boundary_ticks": len(GAPS32) * len(BOUNDARY_POL32) * N_C * (T_C - W0),
            "strength_ticks": len(AMP32) * len(STRENGTH_POL32) * N_C * (T_C - W0),
            "loop_ticks": len(LOOP_POL32) * len(LOOP_SCEN) * N_C * (T_C - W0),
        },
        "determinism": fp,
    }


def run_all(seed: int = 291001, only: list[str] | None = None) -> dict[str, Any]:
    """전체 실험을 돌린다. only 로 조각을 고를 수 있다(긴 실행을 나눌 때).

    only 토큰: "cal" · "strength" · "bnd:300,400" · "loop:0,1,2,3".
    """
    t0 = time.perf_counter()
    res = _skeleton(seed)
    done: list[str] = []
    default_parts = ["cal", "bnd", "strength", "loop"]
    for tok in only if only is not None else default_parts:
        if tok == "cal":
            res["calibration"] = early_calibration(seed + 700)
            done.append(tok)
        elif tok == "strength":
            res["strength"] = strength_experiment(seed + 400)
            done.append(tok)
        elif tok.startswith("bnd"):
            gaps: tuple[int, ...] = GAPS32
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
    ap.add_argument(
        "--only", default=None, help="예: cal / bnd:300,400 / loop:0,1"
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
            f"pre {r.get('pre_refreezes_per_episode')} "
            f"det2 {r.get('detect2_200_pct')} vis {r.get('step2_visible_median')}"
        )
    for r in res.get("loop", {}).get("rows", []):
        print(
            f"loop {r['scenario']:<11} {r['policy']:<19} "
            f"alarm {r['alarm_pct']:7.4f} "
            f"early {r['early_refreezes_per_episode']} "
            f"pre {r.get('pre_refreezes_per_episode')} "
            f"def {r['defer_checks_per_episode']}"
        )


if __name__ == "__main__":
    main()
