"""무선 FW QA #36 — 늦은 열람 무이득 정지(늦은 열람 정지 규칙)로 평균 런 줄이기.

무선 FW QA #35 는 중앙값 로버스트 배경 산포(`yt_med`·`yc_med`)와 배경 수준 문턱 0.75 %
로 **B5 4.17 → 89.50 %**, **G2 2.44 → 1.75 %** 를 얻어 7/8 을 지났다
(`EB_X_ACDGLRS_AR_RA_RM`: G1 0.22 · G0 0.23 · G2 1.75 · G3 1.17 · B1 98.63 ·
B4 95.28 · B3w 0.33 · **savings 12.34 ✗**). 빨간 칸은 savings 하나(≥ 20 %)다.

#35 의 이른 앵커(`RM_EA`)는 절감을 18.23 % 로 올렸지만 Pocock 곡선이 열람 3·4 에서
알파를 먼저 쓰면서 G2 2.53(한계선) · G3 2.22 로 올라갔다 — 절감을 얻는 대가로
이른 알파를 지불하는 맞바꿈이었다. #36 은 **이른 알파를 한 푼도 쓰지 않는 절감 장치**를
찾는다.

  · **늦은 열람 무이득 정지(futility stop, FS)** — 열람 i(운영점: 열람 6, n=380)에서
    아직 살아 있는 스트림의 12개 지표가 모두 "지금 속도(K × 765/n)로는 마지막 열람
    경계에도 못 닿는다"면 회귀 없음으로 보고 그 열람에서 검사를 끝낸다. 거절(reject)이
    아니라 "무회귀 종료"이므로 **FWER 를 절대 올리지 못한다**(거절하지 않고 멈출 뿐).
    후보 지표의 마지막 열람 경계는 #34 비율 앵커 경계표의 열람 7 값(배경 비율 버킷 ×
    ρ_x 행)을 그대로 쓴다. 속도 계수 γ 는 "예상 최종 계수 ≥ γ × 경계" 로 후보 생존 판정.
  · **KD2 곡선 · 열람 3 적용** — #35 스윕이 남긴 안전 쪽 끝(KD2: G2 2.23 · G3 1.68 ·
    절감 17.28 / Pocock 열람 ≤3: G2 2.12 · G3 1.27)을 같은 표에 세워 비교한다.

  A. **EB_X_ACDGLRS_AR_RA_RM_FS** (추천 후보) — RM + 열람 6 무이득 정지(γ = 1.0).
  B. **EB_X_ACDGLRS_AR_RA_RM_FS_L56** — 열람 5(γ = 0.5) + 열람 6(γ = 1.0).
  C. **EB_X_ACDGLRS_AR_RA_RM_KD2** · **..._KD2_U3** — 이른 알파 안전 쪽 끝(KD2 곡선,
     열람 ≤6 / ≤3) 단독.
  D. 조합 참고 행 — FS + Pocock / FS + KD2 / FS + KD2 열람 ≤3 등.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#35 와 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day36/futility_stop.py \\
        --json reports/wireless-day36/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
from pathlib import Path

import numpy as np

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day26 import drift_prior_gate as SP26
from experiments.wireless.day28 import loo_drift_map as SP28
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day33 import bg_rate_adaptive as D33
from experiments.wireless.day34 import rate_anchored as D34
from experiments.wireless.day35 import robust_early as D35

# ── #34·#35 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D35.RUN_S
THETA = D35.THETA
THETA_OK = D35.THETA_OK
ALPHA_SIDE = D35.ALPHA_SIDE
LOOKS = D35.LOOKS
N_MAX = D35.N_MAX
M_FULL = D35.M_FULL
INTERVALS = D35.INTERVALS
LEVEL = D35.LEVEL
REPS_DEFAULT = D35.REPS_DEFAULT
SEED_BASE = D35.SEED_BASE
RHO_CAP = D35.RHO_CAP
BURST_LEN = D35.BURST_LEN
BURST_P = D35.BURST_P
BURST_BASE = D35.BURST_BASE
SCENARIOS = D35.SCENARIOS
SCENARIO_ORDER = D35.SCENARIO_ORDER
GOOD_SCENARIOS = D35.GOOD_SCENARIOS
BAD_SCENARIOS = D35.BAD_SCENARIOS
DRIFT_SIGMAS = D35.DRIFT_SIGMAS
DRIFT_PHI = D35.DRIFT_PHI
BURST_RATES = D35.BURST_RATES
RAMP_ENDS = D35.RAMP_ENDS
_HI_OBF = D35._HI_OBF
_HI_FIXED = D35._HI_FIXED
DRIFT_MARGIN = D35.DRIFT_MARGIN
MIN_LOOK = D35.MIN_LOOK
MIN_LOO_INFO = D35.MIN_LOO_INFO
MAP_TOP = D35.MAP_TOP
ADAPT_K = D35.ADAPT_K
QLABEL = D35.QLABEL
RATE_GRID = D35.RATE_GRID
RATE_REPS = D35.RATE_REPS
RATE_SEED = D35.RATE_SEED
RATE_SCHEME = D35.RATE_SCHEME
AR_QUIET_Q = D35.AR_QUIET_Q
OWN_Q = D35.OWN_Q
BG_LEVEL = D35.BG_LEVEL
RM_QUIET_Q = D35.RM_QUIET_Q
RM_SCOPE = D35.RM_SCOPE
RM_BG_LEVEL = D35.RM_BG_LEVEL
EARLY_RATE = D35.EARLY_RATE
EARLY_CURVE = D35.EARLY_CURVE
EARLY_CURVES = D35.EARLY_CURVES
EARLY_UNTIL = D35.EARLY_UNTIL
EARLY_NEED_PREV = D35.EARLY_NEED_PREV

# ── #36 설정 — 늦은 열람 무이득 정지(futility stop) ──────────────────────────
FUT_LAST = 6  # 무이득 정지를 판단하는 마지막 열람 (열람 7 = n=765 는 마지막이라 제외)
FUT_LOOK = 6  # 운영점 — 열람 6 (n=380) 한 번만 판단
FUT_GAMMA = 1.0  # 운영점 — 예상 최종 계수(K × 765/n) ≥ γ × 마지막 열람 경계
FUT_GAMMA5 = 0.5  # 열람 5 부터 판단할 때의 γ (보수: 경계의 절반도 못 미치면 종료)
FUT_GAMMA_GRID = (1.0, 0.75, 0.50, 0.30)  # 열람 6 γ 후보
FUT_EARLY_GRID = (0.50, 0.35, 0.25)  # 열람 5 γ 후보
FUT_LOOKS = (5, 6)
FUT_SLOPE = 1.0  # 운영점 — 최근 구간 비율의 상승 기울기까지 한 번 더 외삽(λ)
FUT_SLOPE_GRID = (0.0, 0.5, 1.0, 1.5)  # λ 후보 (0 = 최근 구간 비율만 이어 붙임)

# 이른 앵커 안전 쪽 끝 후보 — (곡선, 적용 마지막 열람)
EARLY_SAFE = (
    ("poc", 6),
    ("poc", 3),
    ("kd1.5", 6),
    ("kd1.5", 3),
    ("kd2", 6),
    ("kd2", 3),
)

# ── 규칙 표 — #35 12규칙 위임 + #36 새 주 규칙 4개 + 참고 행 ─────────────────
NEW_MAIN = (
    "EB_X_ACDGLRS_AR_RA_RM_FS",
    "EB_X_ACDGLRS_AR_RA_RM_FS_L56",
    "EB_X_ACDGLRS_AR_RA_RM_FS_KD2",
    "EB_X_ACDGLRS_AR_RA_RM_KD2",
    "EB_X_ACDGLRS_AR_RA_RM_KD2_U3",
)
METHODS = D35.METHODS + NEW_MAIN
NEW_EXTRA = (
    "EB_X_ACDGLRS_AR_RA_RM_FS_SL000",
    "EB_X_ACDGLRS_AR_RA_RM_FS_SL050",
    "EB_X_ACDGLRS_AR_RA_RM_FS_AVG",
    "EB_X_ACDGLRS_AR_RA_RM_FS_G080",
    "EB_X_ACDGLRS_AR_RA_RM_FS_POC",
    "EB_X_ACDGLRS_AR_RA_RM_FS_KD2_U3",
    "EB_X_ACDGLRS_AR_RA_RM_POC_U3",
)
EXTRA_METHODS = D35.EXTRA_METHODS + NEW_EXTRA
ALL_METHODS = METHODS + EXTRA_METHODS
DELEGATED = tuple(m for m in ALL_METHODS if m in D35.ALL_METHODS)


def _spec(
    *,
    futil_look: int | None = None,
    futil_gamma: float = FUT_GAMMA,
    futil_gamma5: float = FUT_GAMMA5,
    futil_slope: float = FUT_SLOPE,
    early_curve: str | None = None,
    early_until: int = EARLY_UNTIL,
    early_need_prev: bool = True,
) -> dict[str, object]:
    """#35 RM 골격에 무이득 정지 스위치를 더한 spec."""
    spec = D35._spec(
        robust_scope=RM_SCOPE,
        robust_q=RM_QUIET_Q,
        early_curve=early_curve,
        early_until=early_until,
        early_need_prev=early_need_prev,
        bg_level=RM_BG_LEVEL,
    )
    spec.update(
        futil_look=None if futil_look is None else int(futil_look),
        futil_gamma=float(futil_gamma),
        futil_gamma5=float(futil_gamma5),
        futil_slope=float(futil_slope),
    )
    return spec


METHOD_SPEC: dict[str, dict[str, object]] = {}
for _m in D35.ALL_METHODS:
    if _m in D35.METHOD_SPEC:
        METHOD_SPEC[_m] = dict(D35.METHOD_SPEC[_m])
METHOD_SPEC.update(
    {
        "EB_X_ACDGLRS_AR_RA_RM_FS": _spec(
            futil_look=FUT_LOOK, futil_gamma=FUT_GAMMA
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_L56": _spec(
            futil_look=5, futil_gamma=FUT_GAMMA, futil_gamma5=FUT_GAMMA5
        ),
        "EB_X_ACDGLRS_AR_RA_RM_KD2": _spec(early_curve="kd2", early_until=6),
        "EB_X_ACDGLRS_AR_RA_RM_KD2_U3": _spec(early_curve="kd2", early_until=3),
        "EB_X_ACDGLRS_AR_RA_RM_FS_SL000": _spec(
            futil_look=FUT_LOOK, futil_slope=0.0
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_SL050": _spec(
            futil_look=FUT_LOOK, futil_slope=0.5
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_AVG": _spec(
            futil_look=FUT_LOOK, futil_slope=-1.0
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_G080": _spec(
            futil_look=FUT_LOOK, futil_gamma=0.80
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_POC": _spec(
            futil_look=FUT_LOOK, early_curve="poc", early_until=6
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_KD2": _spec(
            futil_look=FUT_LOOK, early_curve="kd2", early_until=6
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_KD2_U3": _spec(
            futil_look=FUT_LOOK, early_curve="kd2", early_until=3
        ),
        "EB_X_ACDGLRS_AR_RA_RM_POC_U3": _spec(early_curve="poc", early_until=3),
    }
)

METHOD_LABELS = dict(D35.METHOD_LABELS)
METHOD_LABELS.update(
    {
        "EB_X_ACDGLRS_AR_RA_RM_FS": (
            "#36 무이득 정지 단독 — #35 RM + 늦은 열람 무이득 정지(열람 6, "
            "γ=1.0, λ=1.0: 예상 최종 계수 < 마지막 열람 경계면 무회귀 종료)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_L56": (
            "#36 후보 — RM + 무이득 정지 열람 5(γ=0.5) ~ 6(γ=1.0)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_KD2": (
            "#36 이른 앵커 안전 끝 — RM + KD2 곡선 이른 앵커(열람 ≤6)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_KD2_U3": (
            "#36 이른 앵커 안전 끝 — RM + KD2 곡선 이른 앵커(열람 ≤3)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_SL000": (
            "#36 참고 — 무이득 정지 최근 구간 비율만(λ=0)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_SL050": "#36 참고 — 무이득 정지 기울기 λ=0.5",
        "EB_X_ACDGLRS_AR_RA_RM_FS_AVG": "#36 참고 — 무이득 정지 평균 속도 투영(λ=−1)",
        "EB_X_ACDGLRS_AR_RA_RM_FS_G080": "#36 참고 — 무이득 정지 열람 6, γ=0.80",
        "EB_X_ACDGLRS_AR_RA_RM_FS_POC": (
            "#36 참고 — 무이득 정지 + Pocock 이른 앵커(열람 ≤6)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_KD2": (
            "#36 추천 — 무이득 정지(열람 6) + KD2 이른 앵커(열람 ≤6) — "
            "이른 알파 안전 끝 조합"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_FS_KD2_U3": (
            "#36 참고 — 무이득 정지 + KD2 이른 앵커(열람 ≤3)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_POC_U3": (
            "#36 참고 — Pocock 이른 앵커 열람 ≤3 단독(#35 스윕 until_3)"
        ),
    }
)
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 무이득 정지 경계 — 마지막 열람(7)의 비율 앵커 경계 ────────────────────
def futility_boundary_at(
    anchor_tables: list[np.ndarray],
    bg_rate: np.ndarray,
    scheme: str = D34.RA_SCHEME,
    look: int = FUT_LAST + 1,
) -> np.ndarray:
    """열람 look(기본 7)의 비율 앵커 경계 (reps, M) — 후보가 마지막에 받는 경계.

    ρ 는 과대분산이 없을 때의 가장 좁은 행(ρ=0)을 쓴다 — ρ_x 를 쓰면 지표 하나가
    이미 올라가 과대분산 추정이 커진 스트림에서 경계가 넓어져 오히려 일찍 멈춘다.
    """
    b_idx = D34.anchor_index(bg_rate, scheme)
    r_idx = np.zeros_like(b_idx, dtype=np.int32)
    hi = D34.anchor_boundary_arrays(anchor_tables, look, b_idx, r_idx)
    return np.minimum(hi, _HI_FIXED[look])


def futility_gamma_for(spec: dict, i: int) -> float:
    """열람 i 의 무이득 속도 계수 γ — 열람 5 는 gamma5, 열람 6 은 gamma."""
    if i >= FUT_LAST:
        return float(spec.get("futil_gamma", FUT_GAMMA))
    return float(spec.get("futil_gamma5", FUT_GAMMA5))


def futility_projection(
    hist, i: int, alive: np.ndarray, ka: np.ndarray, spec: dict
) -> np.ndarray:
    """마지막 열람(765)까지 이어 붙인 지표별 예상 최종 계수 (reps_alive, M).

    최근 구간(직전 열람 n_{i−1} → n_i) 비율 p_int 와 지금까지 평균 비율 p_avg 의
    차이(상승 기울기)를 λ 배 만큼 더해 남은 표본(N_MAX − n_i)에 이어 붙인다:

        p_future = p_int + λ · (p_int − p_avg)      (0 아래로는 자르지 않고 그대로)

    λ = 0 이면 최근 구간 비율만 이어 붙이고, λ = 1 이면 최근 두 구간의 상승분을
    한 번 더 외삽한다(점진 회귀처럼 비율이 오르는 스트림이 마지막 열람에 닿을 수
    있는지 보려는 것). λ = −1 이면 p_future = p_avg — 지금까지의 평균 속도.
    """
    n = float(LOOKS[i])
    dk = ka - hist[i - 1][alive]
    dn = float(LOOKS[i] - LOOKS[i - 1])
    p_int = dk.astype(float) / dn
    p_avg = ka.astype(float) / n
    lam = float(spec.get("futil_slope", FUT_SLOPE))
    p_fut = np.maximum(p_int + lam * (p_int - p_avg), 0.0)
    return ka.astype(float) + (float(N_MAX) - n) * p_fut


# ── B. 규칙 평가 ─────────────────────────────────────────────────────────────
def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    cache: dict | None = None,
    rob_cal: dict | None = None,
    early_tables: dict[str, np.ndarray] | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if method in DELEGATED:
        return D35.evaluate_method(
            hist,
            method,
            null_mask,
            bad_mask,
            eb20,
            ebx,
            burst_table,
            thr_old,
            thr_mean,
            thr_scatter,
            loo_thr,
            drift_pars,
            pd_pars,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
            cache,
            rob_cal,
            early_tables,
        )
    if cache is None:
        cache = {}
    if rob_cal is None or early_tables is None:
        raise ValueError("새 규칙은 rob_cal 과 early_tables 가 필요하다")
    return _evaluate_futility(
        hist,
        dict(METHOD_SPEC[method]),
        null_mask,
        bad_mask,
        eb20,
        ebx,
        burst_table,
        loo_thr,
        gate_thr,
        screen_thr,
        level_thr,
        bg_thr,
        own_thr,
        rate_cal,
        rob_cal,
        anchor_tables,
        early_tables,
        cache,
    )


def _evaluate_futility(
    hist,
    spec: dict,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    loo_thr: dict,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    rob_cal: dict,
    anchor_tables: list[np.ndarray],
    early_tables: dict[str, np.ndarray],
    cache: dict,
) -> dict:
    """#35 RM 골격 + 늦은 열람 무이득 정지(futility stop)."""
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)  # 거절이든 무이득 종료든 검사가 끝난 스트림
    rejected = np.zeros(reps, bool)  # 실제로 경계를 넘어 거절한 스트림
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    screen_sticky = np.zeros(reps, bool)
    lv_stream = np.zeros(reps, bool)
    raw_stream = np.zeros(reps, bool)
    anchor_stream = np.zeros(reps, bool)
    early_stream = np.zeros(reps, bool)
    fut_stream = np.zeros(reps, bool)
    fut_by_look = {str(i): 0.0 for i in range(MIN_LOOK, len(LOOKS))}
    acc_prev = np.zeros((reps, M_FULL), bool)
    lv_cells = 0
    anc_cells = 0
    early_cells = 0
    n_cells = 0
    lv_look_calls = 0.0
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    anc_on = bool(spec.get("anchor", True))
    anc_bg = float(spec.get("anchor_bg_max", D34.RA_BG_MAX))
    anc_scheme = str(spec.get("anchor_scheme", D34.RA_SCHEME))
    anc_from = int(spec.get("anchor_look_from", D34.RA_LOOK_FROM))
    anc_rho = str(spec.get("anchor_rho", D34.RA_RHO))
    ecurve = spec.get("early_curve")
    euntil = int(str(spec.get("early_until", EARLY_UNTIL)))
    epersist = bool(spec.get("early_need_prev", False))
    ermax = spec.get("early_rho_max")
    ezq = spec.get("early_z_q")
    etable = early_tables[str(ecurve)] if ecurve else None
    flook = spec.get("futil_look")
    flook = None if flook is None else int(flook)
    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
        fut = np.zeros(ka.shape[0], bool)
        if i == 0:
            hi = np.full(ka.shape, _HI_FIXED[0], dtype=np.int32)
        else:
            rho_x = SP26.ebx_arrays(hist, i, ebx, cache)["rho"][alive]
            rho20, _ = SP26.eb20_arrays(hist, i, eb20, cache)
            r_eb = rho20[alive]
            if i >= MIN_LOOK:
                w = SP28.loo_weight_arrays(hist, i, loo_thr, cache, MAP_TOP)[alive]
                w_acc[alive_idx] = np.maximum(w_acc[alive_idx], w)
                ww = w_acc[alive_idx]
                wmin = ww.min(axis=1)
                stat_acc[alive_idx] = np.maximum(stat_acc[alive_idx], wmin)
                mul_s = 1.0 + ADAPT_K * stat_acc[alive_idx]
                base = np.clip(mul_s * r_eb, 0.0, RHO_CAP)
                rho_x = np.maximum(rho_x, base[:, None] * ww)
            hi = _HI_OBF[SP22.snap_rho(rho_x), i].astype(np.int32)
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            lv_hot = np.zeros(ka.shape, bool)
            if i >= MIN_LOOK:
                raw, acc = D35.level_accept_arrays(
                    hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, rob_cal,
                    cache,
                )
                lv_hot = acc[alive]
                raw_stream[alive_idx] |= raw[alive].any(axis=1)
                lv_stream[alive_idx] |= lv_hot.any(axis=1)
                lv_cells += int(lv_hot.sum())
                n_cells += int(lv_hot.size)
                lv_look_calls += float(lv_hot.any(axis=1).mean())
                screen_raw = D30.screen_flag_arrays(
                    hist, i, "excl", 0.75, screen_thr, cache
                )[alive]
                screen_sticky[alive_idx] |= screen_raw
                hi_floor = _HI_OBF[
                    SP22.snap_rho(np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)), i
                ][:, None] + np.zeros_like(ka, dtype=np.int32)
                hot_z = D30.col_gate_arrays(
                    hist, i, "z2", 0.95, screen_thr, cache
                )[alive]
                apply = screen_sticky[alive_idx][:, None] & ~hot_z
                hi = np.where(apply, np.maximum(hi, hi_floor), hi)
                guarded[alive_idx[screen_sticky[alive_idx]]] = True
            bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
            hi = np.where(bf.any(axis=1)[:, None], np.maximum(hi, hi_full), hi)
            if i >= MIN_LOOK:
                hi = np.where(lv_hot, _HI_FIXED[i], hi)
                if anc_on and i >= anc_from:
                    st = D31.level_stat_arrays(hist, i, cache)
                    bg_ok = st["bg_rate"][alive] <= anc_bg
                    if anc_bg >= 1.0:
                        bg_ok = np.ones(ka.shape, bool)
                    if anc_bg <= 0.0:
                        bg_ok = np.zeros(ka.shape, bool)
                    b_idx = D34.anchor_index(st["bg_rate"][alive], anc_scheme)
                    r_idx = D34.anchor_rho_index(rho_x, anc_rho)
                    ahi = D34.anchor_boundary_arrays(anchor_tables, i, b_idx, r_idx)
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    early_use = np.zeros(ka.shape, bool)
                    if etable is not None and i <= euntil:
                        ehi = D35.early_boundary_arrays(etable, i, b_idx, r_idx)
                        early_use = lv_hot & bg_ok
                        if epersist:
                            early_use = early_use & acc_prev[alive_idx]
                        if ermax is not None:
                            early_use = early_use & (rho_x <= float(ermax))
                        if ezq is not None:
                            zthr = D33.rate_threshold_arrays(
                                rate_cal, i, "lv", str(ezq), b_idx
                            )
                            early_use = early_use & (st["z"][alive] > zthr)
                        ahi = np.where(early_use, np.minimum(ahi, ehi), ahi)
                    acc_prev[alive_idx] = lv_hot
                    use = lv_hot & bg_ok
                    hi = np.where(use, ahi, hi)
                    anc_cells += int(use.sum())
                    anchor_stream[alive_idx] |= use.any(axis=1)
                    if etable is not None and i <= euntil:
                        early_cells += int(early_use.sum())
                        early_stream[alive_idx] |= early_use.any(axis=1)
                # 늦은 열람 무이득 정지 — 거절하지 않고 무회귀로 끝낸다
                if flook is not None and flook <= i <= FUT_LAST:
                    b7 = futility_boundary_at(anchor_tables, st["bg_rate"][alive])
                    gamma = futility_gamma_for(spec, i)
                    proj = futility_projection(hist, i, alive, ka, spec)
                    live = (proj >= gamma * b7).any(axis=1) | lv_hot.any(axis=1)
                    fut = ~live
                    fut_stream[alive_idx] |= fut
                    fut_by_look[str(i)] = 100.0 * float(fut.mean())
        rej = ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = alive_idx[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            rejected[sel] = True
            runs[sel] = n
            rc[sel] = rj.sum(axis=1)
            vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)
        fut_only = fut & ~anyr
        if fut_only.any():
            fsel = alive_idx[fut_only]
            stopped[fsel] = True
            runs[fsel] = n

    fdp = np.where(rc > 0, vc / np.maximum(rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    n_looks = len(LOOKS) - MIN_LOOK
    out: dict = dict(
        p_block=100.0 * float(rejected.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(guarded.mean()),
        drift_post_stream_pct=100.0 * float(lv_stream.mean()),
        screen_any_pct=100.0 * float(guarded.mean()),
        level_stream_pct=100.0 * float(lv_stream.mean()),
        raw_stream_pct=100.0 * float(raw_stream.mean()),
        anchor_stream_pct=100.0 * float(anchor_stream.mean()),
        early_stream_pct=100.0 * float(early_stream.mean()),
        futility_stream_pct=100.0 * float(fut_stream.mean()),
        futility_by_look=fut_by_look,
        stopped_stream_pct=100.0 * float(stopped.mean()),
        anchor_cell_pct=100.0 * anc_cells / max(n_cells, 1),
        early_cell_pct=100.0 * early_cells / max(n_cells, 1),
        level_cell_pct=100.0 * lv_cells / max(n_cells, 1),
        level_look_pct=100.0 * lv_look_calls / max(n_looks, 1),
        fwer=100.0 * float((vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(rejected.mean()) * (1.0 - float(rejected.mean())) / reps),
        power_any=float("nan"),
        miss_pct=float("nan"),
        wrong_reason=float("nan"),
        false_disc_rate=float("nan"),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((bc > 0).mean())
        out["miss_pct"] = 100.0 - float(out["power_any"])
        out["wrong_reason"] = 100.0 * float(((rc > 0) & (bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((vc > 0).mean())
    return out


# ── C. 신뢰도 · 시나리오 ─────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#35 와 같은 식."""
    fa = float(np.mean([grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS]))
    det = float(np.mean([grid[s]["methods"][m]["power_any"] for s in BAD_SCENARIOS]))
    miss = 100.0 - det
    acc = 0.5 * ((100.0 - fa) + det)
    ppv = 100.0 * det / (det + fa) if (det + fa) > 0 else 0.0
    wrong = float(
        np.mean([grid[s]["methods"][m]["wrong_reason"] for s in BAD_SCENARIOS])
    )
    all_runs = float(
        np.mean([grid[s]["methods"][m]["mean_runs"] for s in SCENARIO_ORDER])
    )
    return dict(
        false_alarm=fa,
        detection=det,
        miss=miss,
        accuracy=acc,
        ppv=ppv,
        wrong_reason=wrong,
        savings=100.0 * (1.0 - all_runs / N_MAX),
    )


def simulate_scenarios(reps: int) -> dict:
    """#18~#35 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def _call(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
    cache: dict | None = None,
) -> dict:
    (
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
    ) = tables
    return evaluate_method(
        hist,
        method,
        null_mask,
        bad_mask,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
        gate_thr,
        screen_thr,
        level_thr,
        bg_thr,
        own_thr,
        rate_cal,
        anchor_tables,
        cache,
        rob_cal,
        early_tables,
    )


def run_scenarios(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> tuple[dict, dict]:
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: _call(
                hist,
                m,
                null_mask,
                bad_mask,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                own_thr,
                rate_cal,
                anchor_tables,
                rob_cal,
                early_tables,
                cache,
            )
            for m in ALL_METHODS
        }
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=res,
        )
        print(f"  scenario {scn} done", flush=True)
    reliability = {m: pooled_reliability(grid, m) for m in ALL_METHODS}
    return grid, reliability


# ── D. 진단: 무이득 정지 · 앵커 · 이른 앵커 작동 ─────────────────────────────
PROFILE_SCENARIOS = D35.PROFILE_SCENARIOS
PROFILE_RULE = "EB_X_ACDGLRS_AR_RA_RM_FS"


def futility_profile(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> dict:
    """추천 후보(RM_FS) 기준 시나리오별 열람별 정지 · 무이득 종료 · 앵커 비율."""
    spec = dict(METHOD_SPEC[PROFILE_RULE])
    eb20, ebx, burst_table, _to, _tm, _ts, loo_thr, _dp, _pd = tables
    flook = int(str(spec["futil_look"]))
    gamma = float(str(spec.get("futil_gamma", FUT_GAMMA)))
    out = {}
    for scn in PROFILE_SCENARIOS:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        stopped = np.zeros(reps, bool)
        rejected = np.zeros(reps, bool)
        runs = np.full(reps, float(N_MAX))
        screen_sticky = np.zeros(reps, bool)
        lv_seen = np.zeros(reps, bool)
        anc_seen = np.zeros(reps, bool)
        fut_seen = np.zeros(reps, bool)
        acc_prev = np.zeros((reps, M_FULL), bool)
        w_acc = np.zeros((reps, M_FULL))
        stat_acc = np.zeros(reps)
        lv_by_look: dict[str, float] = {}
        fut_by_look: dict[str, float] = {}
        rej_by_look: dict[str, float] = {}
        alive_by_look: dict[str, float] = {}
        for i, n in enumerate(LOOKS):
            alive = ~stopped
            if not alive.any():
                break
            ka = hist[i][alive]
            alive_idx = np.flatnonzero(alive)
            alive_by_look[str(i)] = 100.0 * float(alive.mean())
            fut = np.zeros(ka.shape[0], bool)
            if i == 0:
                hi = np.full(ka.shape, _HI_FIXED[0], dtype=np.int32)
            else:
                rho_x = SP26.ebx_arrays(hist, i, ebx, cache)["rho"][alive]
                rho20, _ = SP26.eb20_arrays(hist, i, eb20, cache)
                r_eb = rho20[alive]
                if i >= MIN_LOOK:
                    w = SP28.loo_weight_arrays(hist, i, loo_thr, cache, MAP_TOP)[
                        alive
                    ]
                    w_acc[alive_idx] = np.maximum(w_acc[alive_idx], w)
                    ww = w_acc[alive_idx]
                    wmin = ww.min(axis=1)
                    stat_acc[alive_idx] = np.maximum(stat_acc[alive_idx], wmin)
                    mul_s = 1.0 + ADAPT_K * stat_acc[alive_idx]
                    base = np.clip(mul_s * r_eb, 0.0, RHO_CAP)
                    rho_x = np.maximum(rho_x, base[:, None] * ww)
                hi = _HI_OBF[SP22.snap_rho(rho_x), i].astype(np.int32)
                hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                    ka, dtype=np.int32
                )
                lv_hot = np.zeros(ka.shape, bool)
                if i >= MIN_LOOK:
                    st = D31.level_stat_arrays(hist, i, cache)
                    _raw, acc = D35.level_accept_arrays(
                        hist, i, spec, level_thr, bg_thr, own_thr, rate_cal,
                        rob_cal, cache,
                    )
                    lv_hot = acc[alive]
                    lv_seen[alive_idx] |= lv_hot.any(axis=1)
                    lv_by_look[str(i)] = 100.0 * float(lv_hot.any(axis=1).mean())
                    screen_raw = D30.screen_flag_arrays(
                        hist, i, "excl", 0.75, screen_thr, cache
                    )[alive]
                    screen_sticky[alive_idx] |= screen_raw
                    hi_floor = _HI_OBF[
                        SP22.snap_rho(np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)), i
                    ][:, None] + np.zeros_like(ka, dtype=np.int32)
                    hot_z = D30.col_gate_arrays(
                        hist, i, "z2", 0.95, screen_thr, cache
                    )[alive]
                    apply = screen_sticky[alive_idx][:, None] & ~hot_z
                    hi = np.where(apply, np.maximum(hi, hi_floor), hi)
                bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
                hi = np.where(bf.any(axis=1)[:, None], np.maximum(hi, hi_full), hi)
                if i >= MIN_LOOK:
                    hi = np.where(lv_hot, _HI_FIXED[i], hi)
                    bg_ok = st["bg_rate"][alive] <= D34.RA_BG_MAX
                    b_idx = D34.anchor_index(st["bg_rate"][alive], D34.RA_SCHEME)
                    r_idx = D34.anchor_rho_index(rho_x, D34.RA_RHO)
                    ahi = D34.anchor_boundary_arrays(
                        anchor_tables, i, b_idx, r_idx
                    )
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    acc_prev[alive_idx] = lv_hot
                    use = lv_hot & bg_ok
                    hi = np.where(use, ahi, hi)
                    anc_seen[alive_idx] |= use.any(axis=1)
                    if flook <= i <= FUT_LAST:
                        b7 = futility_boundary_at(
                            anchor_tables, st["bg_rate"][alive]
                        )
                        proj = futility_projection(hist, i, alive, ka, spec)
                        live = (proj >= gamma * b7).any(axis=1) | lv_hot.any(
                            axis=1
                        )
                        fut = ~live
                        fut_seen[alive_idx] |= fut
                        fut_by_look[str(i)] = 100.0 * float(fut.mean())
            rej = ka >= hi
            anyr = rej.any(axis=1)
            rej_by_look[str(i)] = 100.0 * float(anyr.mean())
            if anyr.any():
                sel = alive_idx[anyr]
                stopped[sel] = True
                rejected[sel] = True
                runs[sel] = n
            fut_only = fut & ~anyr
            if fut_only.any():
                fsel = alive_idx[fut_only]
                stopped[fsel] = True
                runs[fsel] = n
        out[scn] = dict(
            stop_pct=100.0 * float(rejected.mean()),
            stopped_any_pct=100.0 * float(stopped.mean()),
            mean_runs=float(runs.mean()),
            lv_stream_pct=100.0 * float(lv_seen.mean()),
            anchor_stream_pct=100.0 * float(anc_seen.mean()),
            futility_stream_pct=100.0 * float(fut_seen.mean()),
            futility_by_look=fut_by_look,
            lv_by_look=lv_by_look,
            rej_by_look=rej_by_look,
            alive_by_look=alive_by_look,
        )
        print(f"  futility profile {scn} done", flush=True)
    return out


# ── E. 스윕: 드리프트 · 버스트 · 점진 회귀 (주 규칙 16개) ────────────────────
def run_drift_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#34·#35 와 같은 시드)."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist, _ = OG.simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: _call(
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                sigma=sigma,
                phi=DRIFT_PHI,
                methods={
                    m: dict(
                        fwer=rec[m]["p_block"],
                        mean_runs=rec[m]["mean_runs"],
                        guard_pct=rec[m]["guard_stream_pct"],
                        level_pct=rec[m].get("level_stream_pct", 0.0),
                        anchor_pct=rec[m].get("anchor_stream_pct", 0.0),
                        early_pct=rec[m].get("early_stream_pct", 0.0),
                        futility_pct=rec[m].get("futility_stream_pct", 0.0),
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> list[dict]:
    """기준 1.5 % 빌드에 버스트 λ — FWER %."""
    out = []
    seed = SEED_BASE + 2000
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for lam in BURST_RATES:
        seed += 1
        groups = [(tuple(range(M_FULL)), BURST_BASE)]
        hist, _ = OG.simulate_burst(
            groups, lam, BURST_LEN, BURST_P, reps, np.random.default_rng(seed)
        )
        f = 1.0 - math.exp(-lam * BURST_LEN / 100.0)
        p_avg = BURST_BASE * (1.0 - f) + BURST_P * f
        cache: dict = {}
        rec = {
            m: _call(
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                rate=lam,
                burst_len=BURST_LEN,
                p_burst=BURST_P,
                base=BURST_BASE,
                burst_frac_pct=100.0 * f,
                p_avg_pct=100.0 * p_avg,
                methods={
                    m: dict(
                        fwer=rec[m]["p_block"],
                        mean_runs=rec[m]["mean_runs"],
                        guard_pct=rec[m]["guard_stream_pct"],
                        level_pct=rec[m].get("level_stream_pct", 0.0),
                        anchor_pct=rec[m].get("anchor_stream_pct", 0.0),
                        early_pct=rec[m].get("early_stream_pct", 0.0),
                        futility_pct=rec[m].get("futility_stream_pct", 0.0),
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 %."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = OG.SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, _ = OG.simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: _call(
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"],
                        mean_runs=rec[m]["mean_runs"],
                        futility_pct=rec[m].get("futility_stream_pct", 0.0),
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


# ── F. 운용점 스윕 ───────────────────────────────────────────────────────────
SWEEP_SCNS = ("G1", "G2", "G3", "B1", "B4", "B5")
SWEEP_SIGMAS = (0.30, 0.45)
SWEEP_GROUPS = ("futil_gamma", "futil_slope", "futil_look", "futil_early", "early_safe")
SWEEP_PART_A = ("futil_gamma", "futil_look")
SWEEP_PART_B = ("futil_early", "early_safe")
SWEEP_PART_C = ("futil_slope",)


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #34·#35 와 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_specs(groups: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """스윕 (그룹, 라벨, spec) 목록 — 그룹 순서와 행 순서를 고정한다."""
    specs: list[tuple[str, str, dict]] = []
    for g in FUT_GAMMA_GRID:
        specs.append(
            (
                "futil_gamma",
                f"g_{int(round(g * 100)):03d}",
                _spec(futil_look=FUT_LOOK, futil_gamma=g),
            )
        )
    for lam in FUT_SLOPE_GRID:
        specs.append(
            (
                "futil_slope",
                f"lam_{int(round(lam * 100)):03d}",
                _spec(futil_look=FUT_LOOK, futil_slope=lam),
            )
        )
    specs.append(
        (
            "futil_slope",
            "avg",
            _spec(futil_look=FUT_LOOK, futil_slope=-1.0),
        )
    )
    specs.append(
        (
            "futil_look",
            "l6_g100",
            _spec(futil_look=6, futil_gamma=1.0),
        )
    )
    for g5 in FUT_EARLY_GRID:
        specs.append(
            (
                "futil_look",
                f"l56_g{int(round(g5 * 100)):03d}",
                _spec(futil_look=5, futil_gamma=1.0, futil_gamma5=g5),
            )
        )
    specs.append(
        (
            "futil_early",
            "fs_none",
            _spec(futil_look=FUT_LOOK, early_curve=None),
        )
    )
    for curve, until in EARLY_SAFE:
        tag = f"fs_{curve.replace('.', '')}_u{until}"
        specs.append(
            (
                "futil_early",
                tag,
                _spec(futil_look=FUT_LOOK, early_curve=curve, early_until=until),
            )
        )
    for curve, until in EARLY_SAFE:
        tag = f"{curve.replace('.', '')}_u{until}"
        specs.append(
            (
                "early_safe",
                tag,
                _spec(futil_look=None, early_curve=curve, early_until=until),
            )
        )
    return [s for s in specs if s[0] in groups]


def _evaluate_spec(
    hist,
    spec: dict,
    nm: np.ndarray,
    bm: np.ndarray,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
    cache: dict,
) -> dict:
    return _evaluate_futility(
        hist,
        spec,
        nm,
        bm,
        tables[0],
        tables[1],
        tables[2],
        tables[6],
        gate_thr,
        screen_thr,
        level_thr,
        bg_thr,
        own_thr,
        rate_cal,
        rob_cal,
        anchor_tables,
        early_tables,
        cache,
    )


def run_futility_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
    hists: dict | None = None,
    groups: tuple[str, ...] = SWEEP_GROUPS,
) -> dict:
    """운용점 스윕 — 무이득 γ · 열람 · 이른 앵커 조합 · 안전 끝."""
    if hists is None:
        all_h = simulate_scenarios(reps)
        hs = {scn: all_h[scn] for scn in SWEEP_SCNS}
        del all_h
    else:
        hs = {scn: hists[scn] for scn in SWEEP_SCNS}
    specs = _sweep_specs(groups)
    rows: dict[str, dict] = {
        label: dict(label=label, spec=spec) for _, label, spec in specs
    }
    for scn in SWEEP_SCNS:
        nm, bm = OG._masks(scn)
        cache: dict = {}
        good = bool(SCENARIOS[scn]["good"])
        for _, label, spec in specs:
            r = _evaluate_spec(
                hs[scn], spec, nm, bm, tables, gate_thr, screen_thr, level_thr,
                bg_thr, own_thr, rate_cal, anchor_tables, rob_cal, early_tables,
                cache,
            )
            rows[label][scn] = float(r["p_block"] if good else r["power_any"])
            rows[label][f"{scn}_lv"] = float(r["level_stream_pct"])
            rows[label][f"{scn}_anc"] = float(r["anchor_stream_pct"])
            rows[label][f"{scn}_ear"] = float(r["early_stream_pct"])
            rows[label][f"{scn}_fut"] = float(r["futility_stream_pct"])
            rows[label][f"{scn}_run"] = float(r["mean_runs"])
            for k in list(cache):
                if k[0] in ("lvacc34", "lvacc35"):
                    del cache[k]
        del cache
        print(f"  sweep scenario {scn} done ({len(specs)} rows)", flush=True)
    nm = np.ones(M_FULL, dtype=bool)
    bm = np.zeros(M_FULL, dtype=bool)
    for sigma in SWEEP_SIGMAS:
        hist = drift_hist_at(sigma, reps)
        cache = {}
        tag = f"S{int(round(sigma * 100)):02d}"
        for _, label, spec in specs:
            r = _evaluate_spec(
                hist, spec, nm, bm, tables, gate_thr, screen_thr, level_thr,
                bg_thr, own_thr, rate_cal, anchor_tables, rob_cal, early_tables,
                cache,
            )
            rows[label][tag] = float(r["p_block"])
            rows[label][f"{tag}_ear"] = float(r["early_stream_pct"])
            rows[label][f"{tag}_fut"] = float(r["futility_stream_pct"])
            for k in list(cache):
                if k[0] in ("lvacc34", "lvacc35"):
                    del cache[k]
        del cache, hist
        print(f"  sweep drift sigma={sigma} done", flush=True)
    out: dict = {"scenarios": list(SWEEP_SCNS), "sigmas": list(SWEEP_SIGMAS)}
    for g in groups:
        out[g] = [rows[label] for gg, label, _ in specs if gg == g]
    return out


# ── G. 표 · 실행 ─────────────────────────────────────────────────────────────
def _tables(
    reps: int, rate_reps: int = RATE_REPS, rob_reps: int | None = None
) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = D35._tables(reps, rate_reps, rob_reps)
    print("  futility stop uses anchor_tables look 7 (already fitted)", flush=True)
    return meta


def run(
    reps: int = REPS_DEFAULT,
    only: set[str] | None = None,
    rate_reps: int = RATE_REPS,
) -> dict:
    meta = _tables(reps, rate_reps)
    tables = meta["tables"]
    gate_thr = meta["gate_thr"]
    screen_thr = meta["screen_thr"]
    level_thr = meta["level_thr"]
    bg_thr = meta["bg_thr"]
    own_thr = meta["own_thr"]
    rate_cal = meta["rate_cal"]
    rob_cal = meta["rob_cal"]
    anchor_tables = meta["anchor_tables"]
    early_tables = meta["early_tables"]

    def want(t: str) -> bool:
        return only is None or t in only

    rep: dict = dict(
        run_s=RUN_S,
        theta_ok=THETA_OK,
        alpha_side=ALPHA_SIDE,
        level=LEVEL,
        looks=list(LOOKS),
        intervals=list(INTERVALS),
        n_max=N_MAX,
        m_full=M_FULL,
        reps=reps,
        seed_base=SEED_BASE,
        rho_cap=RHO_CAP,
        n_cal_drift=int(D34.N_CAL_DRIFT),
        drift_margin=DRIFT_MARGIN,
        screen_min_look=MIN_LOOK,
        min_loo_info=MIN_LOO_INFO,
        map_top=MAP_TOP,
        adapt_k=ADAPT_K,
        lv_smooth=D34.LV_SMOOTH,
        level_q=D34.LEVEL_Q,
        own_q=OWN_Q,
        quiet_q=AR_QUIET_Q,
        bg_level=BG_LEVEL,
        rate_grid=list(RATE_GRID),
        rate_reps=int(rate_reps),
        rate_seed=RATE_SEED,
        rate_scheme=RATE_SCHEME,
        ar_quiet_q=AR_QUIET_Q,
        ar_own_q=D34.AR_OWN_Q,
        anchor_rates=list(D34.ANCHOR_RATES),
        anchor_curve=D34.ANCHOR_CURVE,
        anchor_level=D34.ANCHOR_LEVEL,
        ra_bg_max=D34.RA_BG_MAX,
        ra_lv_q=D34.RA_LV_Q,
        ra_scheme=D34.RA_SCHEME,
        ra_look_from=D34.RA_LOOK_FROM,
        ra_rho=D34.RA_RHO,
        anchor_tables=D34.anchor_tables_json(anchor_tables),
        rm_quiet_q=RM_QUIET_Q,
        rm_scope=RM_SCOPE,
        rm_scopes=list(D35.RM_SCOPES),
        rm_q_grid=list(D35.RM_Q_GRID),
        rm_bg_level=RM_BG_LEVEL,
        rm_bg_grid=list(D35.RM_BG_GRID),
        early_need_prev=EARLY_NEED_PREV,
        early_rate=EARLY_RATE,
        early_curve=EARLY_CURVE,
        early_curves=list(EARLY_CURVES),
        early_until=EARLY_UNTIL,
        early_until_grid=list(D35.EARLY_UNTIL_GRID),
        early_tables=D35.early_tables_json(early_tables),
        fut_last=FUT_LAST,
        fut_look=FUT_LOOK,
        fut_gamma=FUT_GAMMA,
        fut_gamma5=FUT_GAMMA5,
        fut_gamma_grid=list(FUT_GAMMA_GRID),
        fut_slope=FUT_SLOPE,
        fut_slope_grid=list(FUT_SLOPE_GRID),
        fut_early_grid=list(FUT_EARLY_GRID),
        fut_looks=list(FUT_LOOKS),
        early_safe=[[c, u] for c, u in EARLY_SAFE],
        rob_cal=rob_cal,
        rate_cal=rate_cal,
        level_thr={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in level_thr.items()
        },
        bg_thr={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in bg_thr.items()
        },
        own_thr={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in own_thr.items()
        },
        gate_thr={
            g: {str(k): dict(v) for k, v in d.items()} for g, d in gate_thr.items()
        },
        screen_thr={
            g: {
                str(q): {str(k): float(v) for k, v in d.items()}
                for q, d in qd.items()
            }
            for g, qd in screen_thr.items()
        },
        hi_fixed=list(_HI_FIXED),
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(METHODS),
        extra_methods=list(EXTRA_METHODS),
        all_methods=list(ALL_METHODS),
        method_labels=METHOD_LABELS,
        method_spec=METHOD_SPEC,
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        sweep_scns=list(SWEEP_SCNS),
        sweep_sigmas=list(SWEEP_SIGMAS),
        parts=sorted(only) if only is not None else ["all"],
    )
    hists: dict | None = None
    if want("scn"):
        hists = simulate_scenarios(reps)
        print("  scenarios simulated", flush=True)
        grid, reliability = run_scenarios(
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["futility_profile"] = futility_profile(
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("sw_a") or want("sw_b") or want("sw_c") or want("sweep"):
        groups: tuple[str, ...] = SWEEP_GROUPS
        if only is not None and "sweep" not in only:
            groups = tuple(
                g
                for g in SWEEP_GROUPS
                if (want("sw_a") and g in SWEEP_PART_A)
                or (want("sw_b") and g in SWEEP_PART_B)
                or (want("sw_c") and g in SWEEP_PART_C)
            )
        sw = run_futility_sweeps(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables, hists, groups,
        )
        for g in SWEEP_GROUPS:
            if g in sw:
                rep[f"sweeps_{g}"] = sw[g]
        rep["sweep_scns"] = sw["scenarios"]
        rep["sweep_sigmas"] = sw["sigmas"]
    rep["env"] = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return rep


def _summary(rep: dict) -> None:
    if "grid" not in rep:
        return
    print("\n== 16개 주 규칙 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in NEW_MAIN:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[-16:]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 (새 규칙) ==")
    for m in NEW_MAIN:
        r = rep["reliability"][m]
        print(
            f"  {m:<30} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확 {r['accuracy']:4.1f}% · PPV {r['ppv']:4.1f}% · "
            f"절감 {r['savings']:4.1f}%"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    ap.add_argument("--rate-reps", type=int, default=RATE_REPS)
    ap.add_argument(
        "--only",
        default=None,
        help="부분 실행: 쉼표 구분 scn,prof,drift,burst,ramp,sw_a,sw_b,sw_c,sweep",
    )
    args = ap.parse_args()
    only = set(x.strip() for x in args.only.split(",")) if args.only else None
    rep = run(args.reps, only, args.rate_reps)
    _summary(rep)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(rep, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
