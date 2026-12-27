"""동결 중 분산 재척도 — 동결(phase 3) 중 분산비 진단이 서면 S_act 를 그만큼 키운다.

로봇 QA #34. 33편은 동결 중 체크에서 창 앞 계단 증거 T_pre 를 국소 분산비 v̂ 로 나눠
조기 재동결의 누수를 닫았다(S100_F1200: 분산 드리프트 1→1.5 배 49체크 누적 10.5 % →
0.0 %, 1.0σ 검출 35.0 %). 다만 기준선 공분산의 분산 재척도(S_act *= 분산비 var)는
phase 0(평상)에서만 돌았다 — 동결 중에는 분산이 자라도 기준선 공분산이 그대로라, 계단
뒤 분산이 자라는 var_step 에서 동결 중 알람이 잡음 성장 탓에 부풀었다(S100 4.5554 % vs
null 0.1355 %).

34편의 질문: **동결 중에도 같은 재척도 규칙(var_pred 일 때 S_act *= var)을 돌리면
어떻게 되는가?** 답은 다섯 모드다.

  · R    — phase 3 에서 var_pred 면 S_act *= var(1.30 이상) — naive 조합, v̂ 는
           재척도된 S_act 기준(S100R_F1200).
  · K    — 같은 재척도 + v̂ 기준선을 동결 진입 때 공분산 S_vref 로 고정(S100RK_F1200).
           재척도가 S_act 를 키우면 33편 v100c 의 분모도 같이 커져 보호가 풀리므로,
           고정해야 33편의 보호가 그대로 남는다.
  · H    — 반재척도 sqrt(var) + 기준선 고정(S100RKH_F1200).
  · T    — 재척도 진입 문턱을 1.50 으로 올림 + 기준선 고정(S100RKT_F1200).
  · E    — 32편 EARLY + 재척도만(v̂ 보정 없음, EARLYR_F1200).

검증은 네 갈래다. ① **반복 점검 교정** — 33편과 같은 200스트림 × 49체크(25틱 ·
1,000~2,200)에서 재척도 모드별 조기 가드 누수(동결 진입 기준선 R 고정)와 var_pred
진입률 · 재척도 배수. ② **경계** — gap 300~1,500틱 13개 × 9정책 × 60스트림(같은 씨드).
③ **세기 스윕** — gap 700틱 × 1.0/1.5/2.0/3.0σ × 9정책.
④ **폐루프** — 8시나리오 × 9정책,
그리고 동결 중 분산 드리프트 3시나리오(var_step · var_step_g700 · 새 var_step_3).

고정 시드(기본 291001 — 30~33편과 같은 루프·경계·동결 분산 스트림)의 6성분 표준화
잔차 AR(1) φ=0.3 합성 스트림만 쓴다(실기 로봇·GPU 월드모델 측정값이 아니다).

실행:
    python3 experiments/physical_ai/day34/midfreeze_rescale.py \\
        --json reports/physical-ai-day34/run.json
    python3 experiments/physical_ai/day34/gate34.py \\
        --json reports/physical-ai-day34/run.json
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
    from experiments.physical_ai.day33 import variance_scaled_guard as V33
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
    from experiments.physical_ai.day33 import (  # type: ignore
        variance_scaled_guard as V33,
    )

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = V33.W0  # 200 — 기준선 창
V0 = V33.V0  # 100 — 홀드아웃 검증
L0 = V33.L0  # 300 — 표준 리드 타임
THR = V33.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = V33.A_MIN
A_MAX = V33.A_MAX
A_STAR_CONST = V33.A_STAR_CONST

BLK_L = V33.BLK_L  # 10 — 블록 길이(틱)
BLK_B = V33.BLK_B  # 80 — 800틱 창의 블록 수
BLK_SPAN = V33.BLK_SPAN  # 800
G_BLK = V33.G_BLK
TH_STEP = V33.TH_STEP  # 20.0
TH_DRIFT = V33.TH_DRIFT  # 20.0
TH_KINK = V33.TH_KINK  # 30.0
TH_SLOPE = V33.TH_SLOPE  # 20.0
TH_VAR = V33.TH_VAR  # 1.30 — 분산비 진단 문턱(var_pred)
CHECK_C = V33.CHECK_C  # 25
CLEAR_Q = V33.CLEAR_Q  # 50
CLEAR_HOLD = V33.CLEAR_HOLD  # 2
H_ALLOW = V33.H_ALLOW  # 1
C_FRESH = V33.C_FRESH  # 68
COMP_CONFIRM = V33.COMP_CONFIRM  # 2
CLEAR_THR = V33.CLEAR_THR
TH_TRACK = V33.TH_TRACK  # 32.0
TH_JUMP = V33.TH_JUMP  # 1.5
TH_SPLIT = V33.TH_SPLIT  # 31.0
SPLIT_BLOCKS = V33.SPLIT_BLOCKS  # 20
SPAN_W = V33.SPAN_W  # 1600
TH_TRACK_W = V33.TH_TRACK_W  # 30.0
M_VIS = V33.M_VIS  # 600
QUIET_MIN = V33.QUIET_MIN  # 2
CONFIRM_EV = V33.CONFIRM_EV  # 2
PRE_SPAN = V33.PRE_SPAN  # 800
PRE_BLOCKS = V33.PRE_BLOCKS  # 80
TH_PRE = V33.TH_PRE  # 2.0 — 31편 창 앞 계단 증거 문턱
EARLY_MARGIN = V33.EARLY_MARGIN  # 100
EARLY_MIN = V33.EARLY_MIN  # 100
EARLY_QCL = V33.EARLY_QCL  # 100.0
EARLY_THS = V33.EARLY_THS
EARLY_MARGINS = V33.EARLY_MARGINS
GAPS32 = V33.GAPS32
AMP32 = V33.AMP32
STRENGTH_GAP32 = V33.STRENGTH_GAP32  # 700
N_C = V33.N_C  # 60
T_C = V33.T_C  # 4800
WARM = V33.WARM  # 800
DRIFT_STEP_D = V33.DRIFT_STEP_D
STEP_TWO_T = V33.STEP_TWO_T
LOOP_SCEN = V33.LOOP_SCEN
EARLY_CAL_N = V33.EARLY_CAL_N  # 200
EARLY_CAL_T = V33.EARLY_CAL_T  # 2600
EARLY_CAL_T0 = V33.EARLY_CAL_T0  # 1000
EARLY_CAL_CHECK0 = V33.EARLY_CAL_CHECK0  # 1000
EARLY_CAL_CHECK1 = V33.EARLY_CAL_CHECK1  # 2200
EARLY_CAL_CHECK_STEP = V33.EARLY_CAL_CHECK_STEP  # 25
EARLY_CAL_GAPS = V33.EARLY_CAL_GAPS
EARLY_CAL_AMPS = V33.EARLY_CAL_AMPS
EARLY_CAL_AMP_GAP = V33.EARLY_CAL_AMP_GAP  # 700
EARLY_CAL_FIRST_STEP_T = V33.EARLY_CAL_FIRST_STEP_T  # 1600
EARLY_CAL_FREEZE_LAG = V33.EARLY_CAL_FREEZE_LAG  # 31
EARLY_CAL_MARGIN_END = V33.EARLY_CAL_MARGIN_END  # 2360

pre_change_test = V33.pre_change_test
seg_slope_wide = V33.seg_slope_wide
gap_stream = V33.gap_stream

# ── 34편: 동결 중 분산 재척도 ──────────────────────────────────────────────────
TH_PRE33 = V33.TH_PRE33  # 2.0 — 33편과 같은 문턱
V_FLOOR = V33.V_FLOOR  # 1.0 — v̂ 하한
CHECKS33 = V33.CHECKS33  # 49체크(1,000~2,200 · 25틱)
VAR_FREEZE_END = V33.VAR_FREEZE_END  # 1.5 — 분산 램프 끝 표준편차 배수
VAR_FREEZE_RAMP = V33.VAR_FREEZE_RAMP  # 1200틱
VF_STEP2_GAP = V33.VF_STEP2_GAP  # 700
FR_MODES = ("full", "sqrt", "th15")  # 동결 중 재척도 배수 모드
FR_TH15 = 1.5  # th15 — 재척도 진입 문턱(분산비 1.30 대신 1.50)
VAR_STEP3_AMP = 3.0  # 새 시나리오 var_step_3 의 계단 세기
VF_SCEN = ("var_step", "var_step_g700", "var_step_3")
CAL_FAMS = ("null", "drift_002", "drift_004", "var_drift")
CAL_MODES = ("raw20", "s100", "s100R", "s100RK", "s100RH", "s100RT")


def _fr(name: str, fr: str | None, fref: bool) -> dict[str, Any]:
    """33편 정책 골격 + 동결 중 재척도 모드(fr) · v̂ 기준선 고정(fref)."""
    fl = dict(V33.FLAGS33[name])
    fl["fr"] = fr
    fl["fref"] = fref
    return fl


FLAGS34: dict[str, dict[str, Any]] = {
    k: dict(fl, fr=None, fref=False) for k, fl in V33.FLAGS33.items()
}
FLAGS34.update(
    {
        "S100R_F1200": _fr("S100_F1200", "full", False),  # naive · v̂ 가 S_act 기준
        "S100RK_F1200": _fr("S100_F1200", "full", True),  # 추천 — 재척도 + v̂ 고정
        "S100RKH_F1200": _fr("S100_F1200", "sqrt", True),  # 반재척도 + 고정
        "S100RKT_F1200": _fr("S100_F1200", "th15", True),  # 재척도 문턱 1.50 + 고정
        "EARLYR_F1200": _fr("EARLY_F1200", "full", False),  # 32편 EARLY + 재척도만
    }
)

BASE_POL34 = ("SMOOTH_MV600_F1200", "PRE_F1200")
E32_POL34 = ("EARLY_F1200",)
S100_POL34 = ("S100_F1200",)
FR_POL34 = (
    "S100R_F1200",
    "S100RK_F1200",
    "S100RKH_F1200",
    "S100RKT_F1200",
    "EARLYR_F1200",
)
BOUNDARY_POL34 = BASE_POL34 + E32_POL34 + S100_POL34 + FR_POL34  # 9정책
LOOP_POL34 = BOUNDARY_POL34
STRENGTH_POL34 = BOUNDARY_POL34
VF_POL34 = BOUNDARY_POL34

StreamMaker = Callable[[np.random.Generator, int], np.ndarray]


def _var_segment(
    cs1: np.ndarray, cs2: np.ndarray, t: int, cstar: np.ndarray, S_ref: np.ndarray
) -> np.ndarray:
    """33편과 같은 분할 분산비(var_segment) — 34편 교정에서 이름만 보이게 감싼다."""
    return C28.var_segment(cs1, cs2, t, cstar, S_ref)


# ═══════════════════════════════════════════════════════════════════════════
# 1. 폐루프 — 동결 중 분산 재척도 (run_policy34)
# ═══════════════════════════════════════════════════════════════════════════

def run_policy34(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """33편 run_policy33 의 확장 — 동결(phase 3) 중에도 분산 재척도를 돌린다.

    fr=None · fref=False 정책은 33편 `run_policy33` 에 그대로 위임한다(같은 수치 보장).
    fr 이 있으면 → phase 3(동결) 중 체크(25틱마다)에서 5분류가 VARIANCE(var ≥ 1.30,
    var_pred)일 때 S_act 와 inv_act 를 그만큼 키운다.
                    · "full"  amt = var            (phase 0 재척도와 같은 규칙)
                    · "sqrt"  amt = sqrt(var)      — 반재척도
                    · "th15"  var ≥ 1.50 일 때만    — 문턱을 올린 재척도
                  나머지 문(qcl · unfreeze · 재동결)은 33편과 같다.
    fref=True  → 조기 가드의 v̂ 는 동결 진입 때 공분산 S_vref 를 기준으로 잰다
                  (재척도로 S_act 가 커져도 v̂ 보호가 풀리지 않는다).
    """
    fl = FLAGS34[policy]
    if fl["fr"] is None and not fl["fref"]:
        r = V33.run_policy33(z, step_t, policy, clear_t, step2_t)
        r["freeze_rescales_per_episode"] = 0.0
        r["freeze_rescaled_stream_pct"] = 0.0
        r["s_trace_ratio_end"] = None
        return r

    N, T, _ = z.shape
    cs1, cs2 = D25.rolling_sums(z)
    m0, inv0 = C27.D26.win_stats(cs1, cs2, W0, W0)
    S0 = np.linalg.inv(inv0)

    m_act = m0.copy()
    S_act = S0.copy()
    S_vref = S0.copy()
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
    freeze_rescales = np.zeros(N, dtype=int)
    freeze_rescaled = np.zeros(N, dtype=bool)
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
    fr_mode = fl["fr"]
    fref = bool(fl["fref"])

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
                S_vref[fz] = S_act[fz]
                ff = fz & (first_freeze < 0)
                first_freeze[ff] = t
            vr = var_pred & (phase == 0)
            if vr.any():
                idx = np.where(vr)[0]
                amt = va_scaled[idx]
                S_act[idx] = S_act[idx] * amt[:, None, None]
                inv_act[idx] = inv_act[idx] / amt[:, None, None]
                rescales[idx] += 1
            if fr_mode is not None:
                frz = var_pred & (phase == 3)
                if fr_mode == "th15":
                    frz = frz & (va_scaled >= FR_TH15)
                if frz.any():
                    fidx = np.where(frz)[0]
                    famt = va_scaled[fidx].copy()
                    if fr_mode == "sqrt":
                        famt = np.sqrt(famt)
                    S_act[fidx] = S_act[fidx] * famt[:, None, None]
                    inv_act[fidx] = inv_act[fidx] / famt[:, None, None]
                    freeze_rescales[fidx] += 1
                    freeze_rescaled[fidx] = True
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
                    s_ref = S_vref[idx] if fref else S_act[idx]
                    vsc = V33.variance_scale(cs1, cs2, idx, t, rp, s_ref, scale)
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
                    S_vref[pidx] = S_act[pidx]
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
                        S_vref[hidx] = S_act[hidx]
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
                        S_vref[pidx] = S_act[pidx]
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
                    S_vref[normal] = S_act[normal]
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
                S_vref[nv] = S_act[nv]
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
                S_vref[pr] = S_act[pr]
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
                    S_vref[step_rf] = S_act[step_rf]
                    ff = step_rf[first_freeze[step_rf] < 0]
                    first_freeze[ff] = t
                if len(drift_rf):
                    m_act[drift_rf] = cand_m[drift_rf]
                    inv_act[drift_rf] = cand_inv[drift_rf]
                    S_act[drift_rf] = np.linalg.inv(cand_inv[drift_rf])
                    S_vref[drift_rf] = S_act[drift_rf]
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
        "freeze_rescales_per_episode": round(float(freeze_rescales.mean()), 2),
        "freeze_rescaled_stream_pct": round(
            float(freeze_rescaled.mean() * 100), 1
        ),
        "s_trace_ratio_end": round(
            float(np.trace(S_act, axis1=1, axis2=2).mean() / np.trace(R_CORR)), 3
        ),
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
# 2. 반복 점검 교정 — 동결 중 재척도 모드별 조기 가드 누수 · var_pred 진입률
# ═══════════════════════════════════════════════════════════════════════════


def _vq(v: np.ndarray) -> dict[str, float]:
    return {
        "q50": round(float(np.quantile(v, 0.50)), 3),
        "q95": round(float(np.quantile(v, 0.95)), 3),
        "max": round(float(v.max()), 3),
    }


def calibration34(seed: int) -> dict[str, Any]:
    """33편과 같은 200스트림 × 49체크(25틱 · 1,000~2,200)에서 재척도 모드별 누수.

    동결 진입 기준선을 R(분산 1)로 두고 49체크를 시간 순으로 밟으며 재척도를
    시뮬레이션한다. raw20 · s100 은 33편 교정과 같은 스트림·같은 수치여야 한다.
    · raw20   — T_pre 그대로(32편 EARLY 문턱 2.0)
    · s100    — T_pre / max(1, v) (33편 추천 · 재척도 없음)
    · s100R   — 동결 중 var≥1.30 이면 S *= var · v̂ 는 재척도된 S 기준(naive)
    · s100RK  — 같은 재척도 · v̂ 는 동결 진입 기준선 R 에 고정
    · s100RH  — 반재척도 sqrt(var) · v̂ 고정
    · s100RT  — var ≥ 1.50 일 때만 재척도 · v̂ 고정
    """
    rng = np.random.default_rng(seed)
    T = EARLY_CAL_T
    checks = CHECKS33
    t0 = EARLY_CAL_T0
    tt_axis = np.arange(T, dtype=float) / (T - 1)
    var_scale = 1.0 + 0.5 * tt_axis
    n = EARLY_CAL_N

    out: dict[str, Any] = {
        "n": n,
        "T": T,
        "freeze0": t0,
        "checks": len(checks),
        "check_step": EARLY_CAL_CHECK_STEP,
        "modes": list(CAL_MODES),
        "th_var": TH_VAR,
        "th15": FR_TH15,
        "families": {},
    }

    def mk_null(rg: np.random.Generator, k: int) -> np.ndarray:
        return D25.gen_ar1(rg, k, T, PHI)

    def mk_drift(d: float) -> StreamMaker:
        def f(rg: np.random.Generator, k: int) -> np.ndarray:
            z = D25.gen_ar1(rg, k, T, PHI)
            z[:, :, 0] += d * np.arange(T, dtype=float)[None, :]
            return z

        return f

    def mk_var(rg: np.random.Generator, k: int) -> np.ndarray:
        return D25.gen_ar1(rg, k, T, PHI) * var_scale[None, :, None]

    makers: dict[str, StreamMaker] = {
        "null": mk_null,
        "drift_002": mk_drift(0.002),
        "drift_004": mk_drift(0.004),
        "var_drift": mk_var,
    }
    for fam_name in CAL_FAMS:
        z = makers[fam_name](rng, n)
        cs1, cs2 = D25.rolling_sums(z)
        nk = len(checks)
        tt = np.zeros((n, nk))
        cc = np.zeros((n, nk), dtype=int)
        cs = np.zeros((n, nk), dtype=int)
        for k, t in enumerate(checks):
            r = pre_change_test(cs1, t)
            tt[:, k] = r["tstat"]
            cc[:, k] = r["cp"]
            cs[:, k] = r["cstar"]
        S_fix = np.broadcast_to(R_CORR, (n, D, D))
        fam: dict[str, Any] = {"modes": {}}
        for mode in CAL_MODES:
            S = np.array(S_fix, dtype=float, copy=True)
            hit_chk = np.zeros((n, nk), dtype=bool)
            gated = np.zeros((n, nk), dtype=bool)
            st_mat = np.zeros((n, nk))
            trig = np.zeros((n, nk), dtype=bool)
            for k, t in enumerate(checks):
                v = _var_segment(cs1, cs2, t, cs[:, k], S)
                if mode == "raw20":
                    st = tt[:, k]
                elif mode in ("s100", "s100R"):
                    st = tt[:, k] / np.maximum(V_FLOOR, v)
                else:
                    v0 = _var_segment(cs1, cs2, t, cs[:, k], S_fix)
                    st = tt[:, k] / np.maximum(V_FLOOR, v0)
                st_mat[:, k] = st
                hit_chk[:, k] = st >= TH_PRE33
                gated[:, k] = hit_chk[:, k] & (cc[:, k] >= t0 + EARLY_MARGIN)
                thr = FR_TH15 if mode == "s100RT" else TH_VAR
                trig[:, k] = v >= thr
                if mode in ("s100R", "s100RK", "s100RH", "s100RT"):
                    if mode == "s100RH":
                        amt = np.where(v >= TH_VAR, np.sqrt(np.maximum(v, 0.0)), 1.0)
                    elif mode == "s100RT":
                        amt = np.where(v >= FR_TH15, v, 1.0)
                    else:
                        amt = np.where(v >= TH_VAR, v, 1.0)
                    S = S * amt[:, None, None]
            mx = st_mat.max(axis=1)
            fam["modes"][mode] = {
                "per_check_pct": round(float(hit_chk.mean() * 100), 2),
                "any_pct": round(float(gated.any(axis=1).mean() * 100), 2),
                "max_stat": _vq(mx),
                "trigger_check_pct": round(float(trig.mean() * 100), 2),
                "trigger_stream_pct": round(float(trig.any(axis=1).mean() * 100), 1),
                "mean_scale_end": round(
                    float(np.trace(S, axis1=1, axis2=2).mean() / np.trace(R_CORR)),
                    3,
                ),
            }
        out["families"][fam_name] = fam
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 경계 gap 스윕(300~1,500틱) · 세기 스윕(gap 700) · 폐루프 8시나리오 ·
#    동결 중 분산 드리프트 3시나리오
# ═══════════════════════════════════════════════════════════════════════════


def _gap_seed(seed: int, gap: int) -> int:
    """32~33편과 같은 gap 스트림 씨드 — gap 1,000 이면 seed + 500."""
    return seed + 500 + (gap - 1000)


def boundary34(
    seed: int, gaps: tuple[int, ...] | None = None
) -> dict[str, Any]:
    """gap 300~1,500틱 × 9정책 — 33편과 같은 스트림, 동결 중 재척도 정책을 나란히."""
    gaps_use = GAPS32 if gaps is None else gaps
    rows: list[dict[str, Any]] = []
    for gap in gaps_use:
        rng = np.random.default_rng(_gap_seed(seed, gap))
        z, step_t, _clear_t, step2_t = gap_stream(gap, rng, N_C)
        for policy in BOUNDARY_POL34:
            r = run_policy34(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{gap}"
            r["gap"] = gap
            rows.append(r)
    return {
        "rows": rows,
        "gaps": list(gaps_use),
        "policies": list(BOUNDARY_POL34),
        "T": T_C,
        "N": N_C,
    }


def strength34(seed: int) -> dict[str, Any]:
    """gap 700틱에서 두 번째 계단 세기 1.0/1.5/2.0/3.0σ × 9정책(같은 스트림)."""
    rows: list[dict[str, Any]] = []
    for amp in AMP32:
        rng = np.random.default_rng(_gap_seed(seed, STRENGTH_GAP32))
        z, step_t, _clear_t, step2_t = gap_stream(
            STRENGTH_GAP32, rng, N_C, amp2=amp
        )
        for policy in STRENGTH_POL34:
            r = run_policy34(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{STRENGTH_GAP32}_amp{amp:.1f}"
            r["gap"] = STRENGTH_GAP32
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": list(AMP32),
        "policies": list(STRENGTH_POL34),
        "T": T_C,
        "N": N_C,
    }


def loop34(seed: int, indices: tuple[int, ...] | None = None) -> dict[str, Any]:
    """8시나리오 × 9정책 — 30~33편과 같은 씨드·같은 스트림(조각내면 시나리오 번호)."""
    rows: list[dict[str, Any]] = []
    use = range(len(LOOP_SCEN)) if indices is None else indices
    for si in use:
        scen = LOOP_SCEN[si]
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in LOOP_POL34:
            r = run_policy34(
                z, step_t if step_t[0] >= 0 else None, policy, clear_t, step2_t
            )
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(LOOP_SCEN),
        "policies": list(LOOP_POL34),
        "T": T_C,
        "N": N_C,
    }


def varfreeze_stream34(
    scen: str, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray, None, np.ndarray | None]:
    """동결 중 분산이 자라는 스트림 — 33편 두 시나리오 + 34편 var_step_3.

    var_step · var_step_g700 은 33편 `varfreeze_stream` 에 그대로 위임한다(같은 스트림).
    var_step_3 은 같은 램프에서 첫 계단만 +3σ 로 세게 준 대조 시나리오다 —
    3.0σ 급 계단을 분산으로 오분류해 재척도하면 알람을 약하게 만드는지 본다.
    """
    if scen in ("var_step", "var_step_g700"):
        return V33.varfreeze_stream(scen, rng, n)
    if scen != "var_step_3":
        raise ValueError(scen)
    z = D25.gen_ar1(rng, n, T_C, PHI)
    t1 = rng.integers(C28.STEP_T_C[0], C28.STEP_T_C[1], size=n)
    tt = np.arange(T_C, dtype=float)
    for i in range(n):
        s = 1.0 + (VAR_FREEZE_END - 1.0) * np.clip(
            (tt - t1[i]) / VAR_FREEZE_RAMP, 0.0, 1.0
        )
        z[i] *= s[:, None]
        z[i, t1[i] :, 0] += VAR_STEP3_AMP
    return z, t1, None, None


def varfreeze34(
    seed: int, names: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """동결 중 분산 드리프트 3시나리오 × 9정책 — 동결 중 알람·조기 재동결·재척도."""
    use = VF_SCEN if names is None else names
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(VF_SCEN):
        if scen not in use:
            continue
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, _clear_t, step2_t = varfreeze_stream34(scen, rng, N_C)
        for policy in VF_POL34:
            r = run_policy34(z, step_t, policy, None, step2_t)
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(VF_SCEN),
        "policies": list(VF_POL34),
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
    cal_streams = EARLY_CAL_N * len(CAL_FAMS)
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
            "pre_span": PRE_SPAN,
            "pre_blocks": PRE_BLOCKS,
            "th_pre": TH_PRE,
            "th_pre33": TH_PRE33,
            "v_floor": V_FLOOR,
            "th_var": TH_VAR,
            "fr_modes": list(FR_MODES),
            "fr_th15": FR_TH15,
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
            "pre_gaps": list(GAPS32),
            "pre_amp": list(AMP32),
            "strength_gap": STRENGTH_GAP32,
            "early_margin": EARLY_MARGIN,
            "early_min": EARLY_MIN,
            "early_qcl": EARLY_QCL,
            "cal_n": EARLY_CAL_N,
            "cal_t": EARLY_CAL_T,
            "cal_t0": EARLY_CAL_T0,
            "cal_checks": n_checks,
            "cal_check_step": EARLY_CAL_CHECK_STEP,
            "cal_fams": list(CAL_FAMS),
            "cal_modes": list(CAL_MODES),
            "var_freeze_end": VAR_FREEZE_END,
            "var_freeze_ramp": VAR_FREEZE_RAMP,
            "vf_step2_gap": VF_STEP2_GAP,
            "var_step3_amp": VAR_STEP3_AMP,
            "vf_scen": list(VF_SCEN),
            "boundary_pol": list(BOUNDARY_POL34),
            "loop_pol": list(LOOP_POL34),
            "strength_pol": list(STRENGTH_POL34),
            "vf_pol": list(VF_POL34),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "n_cal": EARLY_CAL_N,
                "n_cal_checks": n_checks,
                "n_cal_fams": len(CAL_FAMS),
                "n_cal_modes": len(CAL_MODES),
                "n_boundary_gaps": len(GAPS32),
                "n_boundary_policies": len(BOUNDARY_POL34),
                "n_strength_amps": len(AMP32),
                "n_strength_policies": len(STRENGTH_POL34),
                "n_loop_policies": len(LOOP_POL34),
                "n_loop_scenarios": len(LOOP_SCEN),
                "n_vf_scenarios": len(VF_SCEN),
                "n_vf_policies": len(VF_POL34),
                "N_C": N_C,
                "T_C": T_C,
            },
        },
        "samples": {
            "calibration_streams": cal_streams,
            "calibration_checks": cal_streams * n_checks,
            "boundary_ticks": len(GAPS32) * len(BOUNDARY_POL34) * N_C * (T_C - W0),
            "strength_ticks": len(AMP32) * len(STRENGTH_POL34) * N_C * (T_C - W0),
            "loop_ticks": len(LOOP_POL34) * len(LOOP_SCEN) * N_C * (T_C - W0),
            "varfreeze_ticks": len(VF_POL34) * len(VF_SCEN) * N_C * (T_C - W0),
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
            res["calibration"] = calibration34(seed + 700)
            done.append(tok)
        elif tok == "strength":
            res["strength"] = strength34(seed + 400)
            done.append(tok)
        elif tok.startswith("bnd"):
            gaps: tuple[int, ...] = GAPS32
            if ":" in tok:
                gaps = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["boundary"] = boundary34(seed + 400, gaps)
            done.append(tok)
        elif tok.startswith("loop"):
            idxs = None
            if ":" in tok:
                idxs = tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            res["loop"] = loop34(seed + 300, idxs)
            done.append(tok)
        elif tok.startswith("varf"):
            names: tuple[str, ...] | None = VF_SCEN
            if ":" in tok:
                names = tuple(tok.split(":", 1)[1].split(","))
            res["varfreeze"] = varfreeze34(seed + 600, names)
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
            f"frez {r.get('freeze_rescales_per_episode')}"
        )
    for r in res.get("varfreeze", {}).get("rows", []):
        print(
            f"vf {r['scenario']:<14} {r['policy']:<19} "
            f"alarm {r['alarm_pct']:7.4f} freeze {r['freeze_pct']} "
            f"fza {r['freeze_alarm_pct']} "
            f"early {r['early_refreezes_per_episode']} "
            f"frez {r.get('freeze_rescales_per_episode')}"
        )


if __name__ == "__main__":
    main()
