"""무선 FW QA #31 — 수준 기반 돌출 통계를 열별 조건부 가드에 결합한다.

무선 FW QA #30 은 램프 서명(조건부 시간 몰림 z²)을 열별로 보고 그 열만 가드의
하한에서 빼 `EB_X_ACDGC` 로 5/8 을 얻었다(B1 81.79 % · B4 61.16 % · σ=0.30 2.06 %).
남은 빨간 칸 중 **급성 회귀**(B1: 한 지표가 처음부터 5 %)는 시간 몰림 z² 를 올리지
않는다 — 실패가 시간에 몰리지 않고 고르게 5 % 이기 때문이다. 그래서 #30 의 열별
면제는 램프는 잡아도 급성 회귀 열은 잡지 못하고, 가드가 켜진 스트림(22.7 %)의
그 열은 하한 ρ_eb + 0.001 에 그대로 막힌다.

#31 은 **수준 돌출 통계**(한 열의 누적 실패율이 나머지 11열 중앙값보다 얼마나
높은가)를 둘째 축으로 더한다.

  A. **EB_X_ACDGL (가드 면제에 수준 축 추가)** — 열별 돌출 플래그를
     `z² > q95`(시간 몰림) **또는** `L_m > q99`(수준 돌출)로 넓혀, 급성 회귀 열도
     가드의 하한을 면제받게 한다. 다만 드리프트에서는 열마다 독립으로 흔들려
     한 열이 수준으로 튀는 일이 흔하다(G2 72.1 %) — 그대로 두면 σ=0.30 보호가
     새므로 **배경 조용** 조건 둘을 함께 건다.

  B. **EB_X_ACDQLR (수준 돌출 열 경계 되돌리기 · 추천)** — 수준 돌출은 두 조건
     (① 나머지 11열 중앙값 비율 ≤ 1.0 % = 합격 기준 θ=2.0 % 의 절반, ② 나머지
     11열의 시간 산포 log φ_time^(−m) 가 안정 앙상블 q0.90 이하)을 통과할 때만
     인정한다. 인정된 열은 그 열람의 경계를 **고정 OBF 경계**(ρ = 0 —
     `_HI_FIXED[i]`)로 되돌린다. EB-X 의 과대산포 인플레이션·적응 배수·가드
     하한을 그 열 하나에 대해서만 모두 되돌리는 것이다.

  C. **문턱 감도** — 배경 조용 조건의 시간 산포 문턱(안정 분위수 q0.50·0.75·0.90·
     0.95), 배경 수준 문턱(0.75·1.00·1.25·1.50 %), 수준 돌출 문턱(q0.90~q0.999)을
     스윕해 오탐과 급성 검출의 맞바꿈 곡선을 낸다.

수준 돌출 통계 (열람 i, n ≥ 40, 지표 m):

    m̃_m  = median_{m'≠m} K_{m'}                  (나머지 11열의 중앙값)
    p̃_m  = (m̃_m + 0.5) / (n + 1)                  (평탄화 비율)
    L_m   = (K_m − n·p̃_m) / sqrt(n·p̃_m·(1 − p̃_m))

문턱은 안정(θ = 2 %) 앙상블에서 열람마다 스트림 최댓값 max_m L_m 의 경험적
분위수(q0.99 → 열람당 아무 열이나 돌출할 확률 1 %)로 정한다. 배경 조용 조건의
시간 산포는 후보 열을 뺀 나머지 11지표의 풀링 시간 분산비

    φ_time^(−m) = (Σ_k X²_k − X²_m) / ((M − 1)·i)

의 로그이고, 문턱은 같은 앙상블의 지표 셀 분포 q0.90 이다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#30 과 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day31/level_standout.py \\
        --json reports/wireless-day31/run.json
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
from experiments.wireless.day29 import adaptive_floor as SP29
from experiments.wireless.day30 import conditional_guard as D30

# ── #17~#30 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D30.RUN_S
THETA = D30.THETA
THETA_OK = D30.THETA_OK
ALPHA_SIDE = D30.ALPHA_SIDE
LOOKS = D30.LOOKS
N_MAX = D30.N_MAX
M_FULL = D30.M_FULL
INTERVALS = D30.INTERVALS
LEVEL = D30.LEVEL
REPS_DEFAULT = D30.REPS_DEFAULT
SEED_BASE = D30.SEED_BASE
RHO_CAP = D30.RHO_CAP
CROSS_TRIM = D30.CROSS_TRIM
BURST_LEN = D30.BURST_LEN
BURST_P = D30.BURST_P
BURST_BASE = D30.BURST_BASE
SCENARIOS = D30.SCENARIOS
SCENARIO_ORDER = D30.SCENARIO_ORDER
GOOD_SCENARIOS = D30.GOOD_SCENARIOS
BAD_SCENARIOS = D30.BAD_SCENARIOS
DRIFT_SIGMAS = D30.DRIFT_SIGMAS
DRIFT_PHI = D30.DRIFT_PHI
BURST_RATES = D30.BURST_RATES
RAMP_ENDS = D30.RAMP_ENDS
_HI_OBF = D30._HI_OBF
_HI_FIXED = D30._HI_FIXED
DRIFT_MARGIN = D30.DRIFT_MARGIN
BASELINES = D30.BASELINES
BASELINE_REPS = D30.BASELINE_REPS
BASELINE_SEED = D30.BASELINE_SEED
CAL_REPS = D30.CAL_REPS
CAL_MIX = D30.CAL_MIX
N_CAL_DRIFT = D30.N_CAL_DRIFT
PRIOR_DRIFT = D30.PRIOR_DRIFT
MIN_LOOK = D30.MIN_LOOK
MIN_INFO = D30.MIN_INFO
MIN_LOO_INFO = D30.MIN_LOO_INFO
MAP_TOP = D30.MAP_TOP
ADAPT_K = D30.ADAPT_K
SWEEP_SCENARIOS = D30.SWEEP_SCENARIOS

# ── #31 설정 ────────────────────────────────────────────────────────────────
LV_SMOOTH = 0.5  # 평탄화 의사계수 — p̃ = (m̃ + 0.5)/(n + 1)
QLABEL = {
    "q50": 0.50,
    "q75": 0.75,
    "q90": 0.90,
    "q95": 0.95,
    "q99": 0.99,
    "q995": 0.995,
    "q999": 0.999,
}
LEVEL_QLABELS = ("q90", "q95", "q99", "q995", "q999")  # 스트림 최댓값 분위수
LEVEL_Q = "q99"  # 운영점 — 열람당 아무 열이나 수준 돌출할 확률 1 %
QUIET_QLABELS = ("q50", "q75", "q90", "q95", "q99")  # 배경 시간 산포 분위수
QUIET_Q = "q90"  # 운영점 — 나머지 11열 시간 산포 ≤ 안정 q0.90
BG_LEVELS = (0.0075, 0.010, 0.0125, 0.015)  # 배경 수준 문턱 후보
BG_LEVEL = 0.010  # 운영점 — 합격 기준 θ=2.0 % 의 절반
LEVEL_MODES = ("guard", "reset")

# ── 규칙 표 — 8규칙(주) + 참고 14행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_X",
    "EB_X_DS",
    "EB_X_AC",
    "EB_X_ACG",
    "EB_X_ACDGC",
    "EB_X_ACDGLR",
)
EXTRA_METHODS = (
    "EB_X_ACGR",
    "EB_X_ACDGL",
    "EB_X_ACDGLR_Q50",
    "EB_X_ACDGLR_Q75",
    "EB_X_ACDGLR_Q95",
    "EB_X_ACDGLR_B75",
    "EB_X_ACDGLR_B125",
    "EB_X_ACDGLR_B15",
    "EB_X_ACDGLR_NQ",
    "EB_X_ACDGLR_NB",
    "EB_X_ACDGLR_NG",
    "EB_X_ACDGLR_L90",
    "EB_X_ACDGLR_L995",
    "EB_X_ACDGLR_L999",
)
ALL_METHODS = METHODS + EXTRA_METHODS

# #18~#29 규칙은 #29 모듈에, #30 규칙(EB_X_ACDGC · EB_X_ACGR)은 #30 모듈에 위임한다.
DELEGATED_29 = tuple(m for m in METHODS + EXTRA_METHODS if m in D30.DELEGATED)
DELEGATED_30 = tuple(
    m for m in METHODS + EXTRA_METHODS if m in D30.METHOD_SPEC
)
DELEGATED = DELEGATED_29 + DELEGATED_30


def _spec(
    mode: str,
    level_q: str = LEVEL_Q,
    quiet_q: str | None = QUIET_Q,
    bg_level: float = BG_LEVEL,
) -> dict[str, object]:
    return dict(
        level_mode=mode, level_q=level_q, quiet_q=quiet_q, bg_level=bg_level
    )


METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACDGLR": _spec("reset"),
    "EB_X_ACDGL": _spec("guard"),
    "EB_X_ACDGLR_Q50": _spec("reset", quiet_q="q50"),
    "EB_X_ACDGLR_Q75": _spec("reset", quiet_q="q75"),
    "EB_X_ACDGLR_Q95": _spec("reset", quiet_q="q95"),
    "EB_X_ACDGLR_B75": _spec("reset", bg_level=0.0075),
    "EB_X_ACDGLR_B125": _spec("reset", bg_level=0.0125),
    "EB_X_ACDGLR_B15": _spec("reset", bg_level=0.015),
    "EB_X_ACDGLR_NQ": _spec("reset", quiet_q=None),
    "EB_X_ACDGLR_NB": _spec("reset", bg_level=0.0),
    "EB_X_ACDGLR_NG": _spec("reset", quiet_q=None, bg_level=0.0),
    "EB_X_ACDGLR_L90": _spec("reset", level_q="q90"),
    "EB_X_ACDGLR_L995": _spec("reset", level_q="q995"),
    "EB_X_ACDGLR_L999": _spec("reset", level_q="q999"),
}

METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#30 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_AC": "#29 추천 — w_min 적응 배수 1 + 2·w_min (스트림 max 스위치)",
    "EB_X_ACG": "#29 참고 — EB_X_AC + 구 기울기 가드 무조건 결합",
    "EB_X_ACDGC": (
        "#30 추천 — 전용 스크린(열 제외 평균 q75) + 열별 조건부 가드(z² q95)"
    ),
    "EB_X_ACDGLR": (
        "#31 추천 — 수준 돌출 열 경계 되돌리기 (배경 조용: 나머지 중앙값 ≤ 1.0 % · "
        "시간 산포 q0.90)"
    ),
    "EB_X_ACGR": "#30 참고 — 램프 서명(zmax q95)이 보이면 구 가드를 끄는 조건부 가드",
    "EB_X_ACDGL": "#31 참고 — 수준 돌출 열을 열별 가드 면제에 더한다(경계는 그대로)",
    "EB_X_ACDGLR_Q50": "#31 참고 — 배경 시간 산포 문턱 q0.50",
    "EB_X_ACDGLR_Q75": "#31 참고 — 배경 시간 산포 문턱 q0.75",
    "EB_X_ACDGLR_Q95": "#31 참고 — 배경 시간 산포 문턱 q0.95",
    "EB_X_ACDGLR_B75": "#31 참고 — 배경 수준 문턱 0.75 %",
    "EB_X_ACDGLR_B125": "#31 참고 — 배경 수준 문턱 1.25 %",
    "EB_X_ACDGLR_B15": "#31 참고 — 배경 수준 문턱 1.50 %",
    "EB_X_ACDGLR_NQ": "#31 참고 — 배경 시간 산포 조건 없음 (배경 수준만)",
    "EB_X_ACDGLR_NB": "#31 참고 — 배경 수준 조건 없음 (시간 산포만)",
    "EB_X_ACDGLR_NG": "#31 참고 — 배경 조건 없음 (수준 돌출만으로 경계 되돌리기)",
    "EB_X_ACDGLR_L90": "#31 참고 — 수준 돌출 문턱 q0.90 (열람당 10 %)",
    "EB_X_ACDGLR_L995": "#31 참고 — 수준 돌출 문턱 q0.995",
    "EB_X_ACDGLR_L999": "#31 참고 — 수준 돌출 문턱 q0.999",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 수준 돌출 통계 ───────────────────────────────────────────────────────
def other_median(K: np.ndarray) -> np.ndarray:
    """열별로 자기 자신을 뺀 나머지 11열의 중앙값 (reps, M)."""
    reps, m = K.shape
    srt = np.sort(K, axis=1)
    order = np.argsort(K, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(
        rank, order, np.broadcast_to(np.arange(m), (reps, m)).copy(), axis=1
    )
    med_lo = srt[:, (m - 1) // 2]  # 12개 중 6번째 (0-index 5)
    med_hi = srt[:, m // 2]  # 12개 중 7번째 (0-index 6)
    med = np.where(rank <= m // 2 - 1, med_hi[:, None], med_lo[:, None])
    return med


def level_stat_arrays(hist, i: int, cache: dict) -> dict[str, np.ndarray]:
    """열람 i 의 수준 돌출 3종 — L_m · 배경 비율 · 배경 시간 산포 로그."""
    key = ("levelstat", i)
    if key not in cache:
        K = hist[i].astype(float)
        n = float(LOOKS[i])
        med = other_median(K)
        p_ref = (med + LV_SMOOTH) / (n + 1.0)
        sd = np.sqrt(np.maximum(n * p_ref * (1.0 - p_ref), 1e-12))
        z = (K - n * p_ref) / sd
        yt_ex = SP22.phi_time_excl(hist, i)
        _yt, yc = SP22.raw_log_stats_excl(hist, i)
        cache[key] = dict(
            z=z,
            bg_rate=med / n,
            log_yt_excl=np.log(np.maximum(yt_ex, 1e-12)),
            log_yc_excl=np.log(np.maximum(yc, 1e-12)),
        )
    return cache[key]


def calibrate_level(
    cal: list, n_stable: int, labels: tuple[str, ...] = LEVEL_QLABELS
) -> dict[int, dict[str, float]]:
    """안정(θ=2 %) 앙상블에서 열람별 수준 돌출 문턱 — 스트림 최댓값의 분위수."""
    out: dict[int, dict[str, float]] = {}
    cache: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        z = level_stat_arrays(cal, i, cache)["z"][:n_stable]
        mx = z.max(axis=1)
        rec = {
            "n": int(LOOKS[i]),
            "n_stable": int(n_stable),
            "q50": float(np.median(mx)),
        }
        for lb in labels:
            rec[lb] = float(np.quantile(mx, QLABEL[lb]))
        out[i] = rec
    return out


def calibrate_bg(
    cal: list, n_stable: int, labels: tuple[str, ...] = QUIET_QLABELS
) -> dict[int, dict[str, float]]:
    """안정 앙상블에서 열람별 배경 시간 산포 문턱 — 지표 셀 분포의 분위수."""
    out: dict[int, dict[str, float]] = {}
    cache: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        st = level_stat_arrays(cal, i, cache)
        yt = st["log_yt_excl"][:n_stable].ravel()
        yc = st["log_yc_excl"][:n_stable].ravel()
        rec: dict[str, float] = {
            "n": float(LOOKS[i]),
            "n_stable": float(n_stable),
        }
        for lb in labels:
            rec[f"yt_{lb}"] = float(np.quantile(yt, QLABEL[lb]))
            rec[f"yc_{lb}"] = float(np.quantile(yc, QLABEL[lb]))
        out[i] = rec
    return out


def level_accept_arrays(
    hist, i: int, spec: dict, level_thr: dict, bg_thr: dict, cache: dict
) -> tuple[np.ndarray, np.ndarray]:
    """열람 i 의 (원시 수준 돌출, 배경 조용까지 통과한 수준 돌출) — (reps, M)."""
    lq = str(spec.get("level_q", LEVEL_Q))
    qq = spec.get("quiet_q", QUIET_Q)
    bg = float(spec.get("bg_level", BG_LEVEL))
    key = ("lvacc", lq, str(qq), round(bg, 6), i)
    if key not in cache:
        st = level_stat_arrays(hist, i, cache)
        raw = st["z"] > float(level_thr[i][lq])
        acc = raw
        if qq is not None:
            tb = bg_thr[i]
            acc = acc & (st["log_yt_excl"] <= float(tb[f"yt_{qq}"]))
            acc = acc & (st["log_yc_excl"] <= float(tb[f"yc_{qq}"]))
        if bg > 0.0:
            acc = acc & (st["bg_rate"] <= bg)
        cache[key] = (raw, acc)
    return cache[key]


# ── B. 규칙 평가 ────────────────────────────────────────────────────────────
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
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if method in DELEGATED_29:
        return SP29.evaluate_method(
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
            cache,
        )
    if cache is None:
        cache = {}
    if method in DELEGATED_30:
        return D30._evaluate_guard(
            hist,
            dict(D30.METHOD_SPEC[method]),
            null_mask,
            bad_mask,
            eb20,
            ebx,
            burst_table,
            loo_thr,
            gate_thr,
            screen_thr,
            cache,
        )
    spec = dict(METHOD_SPEC[method])
    return _evaluate_level(
        hist,
        spec,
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
        cache,
    )


def _evaluate_level(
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
    cache: dict,
) -> dict:
    """EB_X_ACDGC 골격 + 수준 돌출 열의 가드 면제(guard) 또는 경계 되돌리기(reset)."""
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    screen_sticky = np.zeros(reps, bool)
    lv_stream = np.zeros(reps, bool)
    lv_cells = 0
    n_cells = 0
    lv_look_calls = 0.0
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    mode = str(spec.get("level_mode", "reset"))
    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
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
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            lv_hot = np.zeros(ka.shape, bool)
            if i >= MIN_LOOK:
                raw, acc = level_accept_arrays(
                    hist, i, spec, level_thr, bg_thr, cache
                )
                lv_hot = acc[alive]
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
                hot = (hot_z | lv_hot) if mode == "guard" else hot_z
                apply = screen_sticky[alive_idx][:, None] & ~hot
                hi = np.where(apply, np.maximum(hi, hi_floor), hi)
                guarded[alive_idx[screen_sticky[alive_idx]]] = True
            bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
            hi = np.where(bf.any(axis=1)[:, None], np.maximum(hi, hi_full), hi)
            if i >= MIN_LOOK and mode == "reset":
                hi = np.where(lv_hot, _HI_FIXED[i], hi)
        rej = ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = alive_idx[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            runs[sel] = n
            rc[sel] = rj.sum(axis=1)
            vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)

    fdp = np.where(rc > 0, vc / np.maximum(rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    n_looks = len(LOOKS) - MIN_LOOK
    out: dict = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(guarded.mean()),
        drift_post_stream_pct=100.0 * float(lv_stream.mean()),
        screen_any_pct=100.0 * float(guarded.mean()),
        level_stream_pct=100.0 * float(lv_stream.mean()),
        level_cell_pct=100.0 * lv_cells / max(n_cells, 1),
        level_look_pct=100.0 * lv_look_calls / max(n_looks, 1),
        fwer=100.0 * float((vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
        power_any=float("nan"),
        miss_pct=float("nan"),
        wrong_reason=float("nan"),
        false_disc_rate=float("nan"),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((bc > 0).mean())
        out["miss_pct"] = 100.0 - float(out["power_any"])
        out["wrong_reason"] = 100.0 * float((stopped & (bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((vc > 0).mean())
    return out


# ── 신뢰도 · 시나리오 ────────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#30 과 같은 식."""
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
    """#18~#30 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
        cache,
    )


def run_scenarios(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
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


# ── 진단: 수준 돌출 · 배경 조건 발동률 ────────────────────────────────────────
def level_profile(
    hists: dict,
    level_thr: dict,
    bg_thr: dict,
    spec: dict | None = None,
) -> dict:
    """시나리오별 원시 수준 돌출 · 배경 조용 통과율 (열람별 포함)."""
    sp = dict(METHOD_SPEC["EB_X_ACDGLR"]) if spec is None else dict(spec)
    out = {}
    for scn, hist in hists.items():
        cache: dict = {}
        reps = hist[0].shape[0]
        raw_seen = np.zeros(reps, bool)
        acc_seen = np.zeros(reps, bool)
        raw_by_look: dict[int, float] = {}
        acc_by_look: dict[int, float] = {}
        acc_cells = 0
        cells = 0
        for i in range(MIN_LOOK, len(LOOKS)):
            raw, acc = level_accept_arrays(
                hist, i, sp, level_thr, bg_thr, cache
            )
            raw_seen |= raw.any(axis=1)
            acc_seen |= acc.any(axis=1)
            raw_by_look[i] = 100.0 * float(raw.any(axis=1).mean())
            acc_by_look[i] = 100.0 * float(acc.any(axis=1).mean())
            acc_cells += int(acc.sum())
            cells += int(acc.size)
        out[scn] = dict(
            raw_stream_pct=100.0 * float(raw_seen.mean()),
            acc_stream_pct=100.0 * float(acc_seen.mean()),
            acc_cell_pct=100.0 * acc_cells / max(cells, 1),
            raw_by_look=raw_by_look,
            acc_by_look=acc_by_look,
        )
        print(f"  level profile {scn} done", flush=True)
    return out


# ── 스윕 ─────────────────────────────────────────────────────────────────────
def run_drift_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#30 과 같은 시드)."""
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
                hist,
                m,
                null_mask,
                bad_mask,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                cache,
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
                hist,
                m,
                null_mask,
                bad_mask,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                cache,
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
                hist,
                m,
                null_mask,
                bad_mask,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                cache,
            )
            for m in METHODS
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"], mean_runs=rec[m]["mean_runs"]
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


# ── 운용점 스윕 ──────────────────────────────────────────────────────────────
SWEEP_SCNS = ("G1", "G2", "B1", "B4")
SWEEP_SIGMAS = (0.30, 0.45)


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #30 run_drift_sweep 과 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_row(
    spec: dict,
    hs: dict,
    dh: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    caches: dict,
) -> dict:
    row: dict = {}
    for scn in SWEEP_SCNS:
        nm, bm = OG._masks(scn)
        r = _evaluate_level(
            hs[scn],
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
            caches[scn],
        )
        row[scn] = float(r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"])
    nm = np.ones(M_FULL, dtype=bool)
    bm = np.zeros(M_FULL, dtype=bool)
    for sigma in SWEEP_SIGMAS:
        r = _evaluate_level(
            dh[sigma],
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
            caches[sigma],
        )
        row[f"S{int(round(sigma * 100)):02d}"] = float(r["p_block"])
    return row


def run_level_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    hists: dict | None = None,
) -> dict:
    """운용점 스윕 — 배경 시간 산포 문턱 · 배경 수준 문턱 · 수준 돌출 문턱 · 모드."""
    if hists is None:
        all_h = simulate_scenarios(reps)
        hs = {scn: all_h[scn] for scn in SWEEP_SCNS}
        del all_h
    else:
        hs = {scn: hists[scn] for scn in SWEEP_SCNS}
    dh = {sigma: drift_hist_at(sigma, reps) for sigma in SWEEP_SIGMAS}
    caches: dict = {scn: {} for scn in SWEEP_SCNS}
    for sigma in SWEEP_SIGMAS:
        caches[sigma] = {}
    out: dict = {
        "scenarios": list(SWEEP_SCNS),
        "sigmas": list(SWEEP_SIGMAS),
        "quiet_q": [],
        "bg_level": [],
        "level_q": [],
        "mode": [],
    }

    def add(group: str, label: str, spec: dict) -> None:
        row = _sweep_row(
            spec, hs, dh, tables, gate_thr, screen_thr, level_thr, bg_thr, caches
        )
        for c in caches.values():
            for k in [k for k in c if k[0] == "lvacc"]:
                del c[k]
        out[group].append(dict(label=label, spec=spec, **row))
        print(f"  sweep {group} {label} done", flush=True)

    for qq in QUIET_QLABELS:
        add("quiet_q", f"quiet_{qq}", _spec("reset", quiet_q=qq))
    add("quiet_q", "no_quiet", _spec("reset", quiet_q=None))
    for bg in BG_LEVELS:
        add("bg_level", f"bg_{100.0 * bg:.2f}", _spec("reset", bg_level=bg))
    add("bg_level", "no_bg", _spec("reset", bg_level=0.0))
    for lq in LEVEL_QLABELS:
        add("level_q", f"level_{lq}", _spec("reset", level_q=lq))
    add(
        "mode",
        "guard",
        _spec("guard"),
    )
    add("mode", "reset", _spec("reset"))
    add(
        "mode",
        "reset_no_gate",
        _spec("reset", quiet_q=None, bg_level=0.0),
    )
    return out


def _tables(reps: int) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = SP29._tables(reps)
    meta["gate_thr"] = D30.calibrate_gate(meta["cal"], meta["n_stable"])
    meta["screen_thr"] = D30.calibrate_screens(meta["cal"], meta["n_stable"])
    meta["screen_thr"].update(D30.calibrate_col_gate(meta["cal"], meta["n_stable"]))
    meta["level_thr"] = calibrate_level(meta["cal"], meta["n_stable"])
    meta["bg_thr"] = calibrate_bg(meta["cal"], meta["n_stable"])
    print("  gate + screen + level + background thresholds fitted", flush=True)
    return meta


def run(reps: int = REPS_DEFAULT, only: set[str] | None = None) -> dict:
    meta = _tables(reps)
    tables = meta["tables"]
    gate_thr = meta["gate_thr"]
    screen_thr = meta["screen_thr"]
    level_thr = meta["level_thr"]
    bg_thr = meta["bg_thr"]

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
        cross_trim=CROSS_TRIM,
        n_cal_drift=int(N_CAL_DRIFT),
        drift_margin=DRIFT_MARGIN,
        screen_min_look=MIN_LOOK,
        min_info=MIN_INFO,
        min_loo_info=MIN_LOO_INFO,
        map_top=MAP_TOP,
        adapt_k=ADAPT_K,
        lv_smooth=LV_SMOOTH,
        level_q=LEVEL_Q,
        quiet_q=QUIET_Q,
        bg_level=BG_LEVEL,
        level_qlabels=list(LEVEL_QLABELS),
        quiet_qlabels=list(QUIET_QLABELS),
        bg_levels=list(BG_LEVELS),
        level_modes=list(LEVEL_MODES),
        level_thr={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in level_thr.items()
        },
        bg_thr={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in bg_thr.items()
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
        prior_drift=PRIOR_DRIFT,
        cal_reps=int(CAL_REPS),
        cal_mix=[float(x) for x in CAL_MIX],
        baselines=list(BASELINES),
        baseline_reps=BASELINE_REPS,
        baseline_seed=BASELINE_SEED,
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
        parts=sorted(only) if only is not None else ["all"],
    )
    hists: dict | None = None
    if want("scn"):
        hists = simulate_scenarios(reps)
        print("  scenarios simulated", flush=True)
        grid, reliability = run_scenarios(
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["level_profile"] = level_profile(hists, level_thr, bg_thr)
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr
        )
    if want("sweep"):
        rep["level_sweeps"] = run_level_sweeps(
            reps,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            hists,
        )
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
    print("\n== 8개 주 규칙 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:12]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확 {r['accuracy']:4.1f}% · PPV {r['ppv']:4.1f}% · "
            f"절감 {r['savings']:4.1f}%"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    ap.add_argument(
        "--only",
        default=None,
        help="부분 실행: 쉼표 구분 scn,prof,drift,burst,ramp,sweep",
    )
    args = ap.parse_args()
    only = set(x.strip() for x in args.only.split(",")) if args.only else None
    rep = run(args.reps, only)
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
