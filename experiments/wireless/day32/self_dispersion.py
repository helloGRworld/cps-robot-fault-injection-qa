"""무선 FW QA #32 — 수준 돌출 인정에 후보 열 '자기 시간 산포 조용' 조건을 더한다.

무선 FW QA #31 은 수준 돌출 통계(한 열의 누적 실패율이 나머지 11열 중앙값보다
얼마나 높은가)를 둘째 축으로 더해 `EB_X_ACDGLR`(배경 조용 수준 돌출 열의 경계를
고정 OBF 경계로 되돌리기)로 B1 88.55 % · B4 71.15 % 를 얻었다. 남은 누수는
**버스트**(G3 2.12 % > α=2.5 %? 아니 통과, 그러나 이른 열람 24.6~37.9 % 가
인정)였다. 버스트는 한 열에만 시간적으로 몰려 발생하므로, 배경 11열은 조용한데
후보 열 하나만 수준이 튀어 급성 회귀(B1: 한 지표가 처음부터 고르게 5 %)와
같은 모양이 된다. #31 의 '배경 조용' 조건은 후보 열 **자신**의 시간 산포를
보지 않았기 때문에 둘을 가르지 못했다.

#32 는 후보 열 자신의 시간 방향 분산비

    φ_time^(m) = X²_m / i          (#22 per_metric_x2 를 구간 수 i 로 나눈 값)

가 안정(θ = 2 %) 앙상블의 지표 셀 분포 q0.95 이하일 때만 수준 돌출을 인정한다.
급성 회귀는 구간에 고르게 흩어져 φ_time^(m) ≈ 1 이지만, 버스트는 실패가 버스트
구간에 몰려 φ_time^(m) 이 크게 오른다(인정 셀의 log φ 중앙값 G3 1.3~1.4 대
B1 −0.3~0.0, B4 −0.4~0.3).

  A. **EB_X_ACDGLRS (자기 시간 산포 조용 + 배경 조용 · 추천)** — #31 의 수준
     돌출 인정에 자기 열 조건(log φ_time^(m) ≤ 안정 셀 q0.95)을 더하고, 자기
     조건이 버스트를 걸러 주는 만큼 배경 시간 산포 문턱을 q0.90 → q0.95 로
     올려 급성·점진 검출을 조금 되찾는다.

  B. **문턱 감도** — 자기 산포 문턱(q0.50~q0.99 · 끔), 배경 시간 산포 문턱
     (q0.50~q0.99 · 끔), 배경 수준 문턱(0.75~1.50 % · 끔), 수준 돌출 문턱
     (q0.90~q0.999), 모드(가드 면제 · 경계 되돌리기)를 스윕해 맞바꿈 곡선을 낸다.

  C. **진단** — 시나리오별 원시 수준 돌출 · 배경만 통과 · 자기 조건까지 통과
     스트림 비율을 열람별로 보여 자기 조건이 어디서 걸러 내는지 확인한다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#31 과 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day32/self_dispersion.py \\
        --json reports/wireless-day32/run.json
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
from experiments.wireless.day31 import level_standout as D31

# ── #17~#31 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D31.RUN_S
THETA = D31.THETA
THETA_OK = D31.THETA_OK
ALPHA_SIDE = D31.ALPHA_SIDE
LOOKS = D31.LOOKS
N_MAX = D31.N_MAX
M_FULL = D31.M_FULL
INTERVALS = D31.INTERVALS
LEVEL = D31.LEVEL
REPS_DEFAULT = D31.REPS_DEFAULT
SEED_BASE = D31.SEED_BASE
RHO_CAP = D31.RHO_CAP
CROSS_TRIM = D31.CROSS_TRIM
BURST_LEN = D31.BURST_LEN
BURST_P = D31.BURST_P
BURST_BASE = D31.BURST_BASE
SCENARIOS = D31.SCENARIOS
SCENARIO_ORDER = D31.SCENARIO_ORDER
GOOD_SCENARIOS = D31.GOOD_SCENARIOS
BAD_SCENARIOS = D31.BAD_SCENARIOS
DRIFT_SIGMAS = D31.DRIFT_SIGMAS
DRIFT_PHI = D31.DRIFT_PHI
BURST_RATES = D31.BURST_RATES
RAMP_ENDS = D31.RAMP_ENDS
_HI_OBF = D31._HI_OBF
_HI_FIXED = D31._HI_FIXED
DRIFT_MARGIN = D31.DRIFT_MARGIN
BASELINES = D31.BASELINES
BASELINE_REPS = D31.BASELINE_REPS
BASELINE_SEED = D31.BASELINE_SEED
CAL_REPS = D31.CAL_REPS
CAL_MIX = D31.CAL_MIX
N_CAL_DRIFT = D31.N_CAL_DRIFT
PRIOR_DRIFT = D31.PRIOR_DRIFT
MIN_LOOK = D31.MIN_LOOK
MIN_INFO = D31.MIN_INFO
MIN_LOO_INFO = D31.MIN_LOO_INFO
MAP_TOP = D31.MAP_TOP
ADAPT_K = D31.ADAPT_K
LV_SMOOTH = D31.LV_SMOOTH

# ── #32 설정 ────────────────────────────────────────────────────────────────
QLABEL = D31.QLABEL
LEVEL_QLABELS = D31.LEVEL_QLABELS  # ("q90","q95","q99","q995","q999")
LEVEL_Q = D31.LEVEL_Q  # "q99" — 운영점 유지
OWN_QLABELS = ("q50", "q75", "q90", "q95", "q99")  # 자기 산포 문턱 후보
OWN_Q = "q95"  # 운영점 — 자기 시간 산포 ≤ 안정 셀 q0.95
BG_QUIET_QLABELS = ("q50", "q75", "q90", "q95", "q99")  # 배경 시간 산포 문턱 후보
BG_QUIET_Q = "q95"  # 운영점 — #31 q0.90 → q0.95 (자기 조건이 버스트를 맡는다)
BG_LEVEL = D31.BG_LEVEL  # 0.010 — 합격 기준 θ=2.0 % 의 절반
BG_LEVELS = D31.BG_LEVELS  # (0.0075, 0.010, 0.0125, 0.015)
LEVEL_MODES = D31.LEVEL_MODES  # ("guard", "reset")

# ── 규칙 표 — 8규칙(주) + 참고 15행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_X",
    "EB_X_DS",
    "EB_X_AC",
    "EB_X_ACDGC",
    "EB_X_ACDGLR",
    "EB_X_ACDGLRS",
)
EXTRA_METHODS = (
    "EB_X_ACG",
    "EB_X_ACGR",
    "EB_X_ACDGL",
    "EB_X_ACDGLRS_Q75",
    "EB_X_ACDGLRS_Q90",
    "EB_X_ACDGLRS_Q99",
    "EB_X_ACDGLRS_NOOWN",
    "EB_X_ACDGLRS_BQ90",
    "EB_X_ACDGLRS_BQ99",
    "EB_X_ACDGLRS_NQ",
    "EB_X_ACDGLRS_NG",
    "EB_X_ACDGLRS_B75",
    "EB_X_ACDGLRS_B125",
    "EB_X_ACDGLRS_L90",
    "EB_X_ACDGLRS_GUARD",
)
ALL_METHODS = METHODS + EXTRA_METHODS

# #18~#29 규칙은 #29 모듈, #30 규칙은 #30 모듈, #31 규칙은 #31 모듈에 위임한다.
DELEGATED_29 = tuple(m for m in ALL_METHODS if m in D30.DELEGATED)
DELEGATED_30 = tuple(m for m in ALL_METHODS if m in D30.METHOD_SPEC)
DELEGATED_31 = tuple(m for m in ALL_METHODS if m in D31.METHOD_SPEC)
DELEGATED = DELEGATED_29 + DELEGATED_30 + DELEGATED_31


def _spec(
    mode: str,
    own_q: str | None = OWN_Q,
    quiet_q: str | None = BG_QUIET_Q,
    bg_level: float = BG_LEVEL,
    level_q: str = LEVEL_Q,
) -> dict[str, object]:
    return dict(
        level_mode=mode,
        level_q=level_q,
        own_q=own_q,
        quiet_q=quiet_q,
        bg_level=bg_level,
    )


METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACDGLRS": _spec("reset"),
    "EB_X_ACDGLRS_Q75": _spec("reset", own_q="q75"),
    "EB_X_ACDGLRS_Q90": _spec("reset", own_q="q90"),
    "EB_X_ACDGLRS_Q99": _spec("reset", own_q="q99"),
    "EB_X_ACDGLRS_NOOWN": _spec("reset", own_q=None),
    "EB_X_ACDGLRS_BQ90": _spec("reset", quiet_q="q90"),
    "EB_X_ACDGLRS_BQ99": _spec("reset", quiet_q="q99"),
    "EB_X_ACDGLRS_NQ": _spec("reset", quiet_q=None),
    "EB_X_ACDGLRS_NG": _spec("reset", quiet_q=None, bg_level=0.0),
    "EB_X_ACDGLRS_B75": _spec("reset", bg_level=0.0075),
    "EB_X_ACDGLRS_B125": _spec("reset", bg_level=0.0125),
    "EB_X_ACDGLRS_L90": _spec("reset", level_q="q90"),
    "EB_X_ACDGLRS_GUARD": _spec("guard"),
}

METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#31 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_AC": "#29 추천 — w_min 적응 배수 1 + 2·w_min (스트림 max 스위치)",
    "EB_X_ACDGC": (
        "#30 추천 — 전용 스크린(열 제외 평균 q75) + 열별 조건부 가드(z² q95)"
    ),
    "EB_X_ACDGLR": (
        "#31 추천 — 수준 돌출 열 경계 되돌리기 (배경 조용: 나머지 중앙값 ≤ 1.0 % · "
        "시간 산포 q0.90)"
    ),
    "EB_X_ACDGLRS": (
        "#32 추천 — 수준 돌출 인정에 후보 열 자기 시간 산포 조용(log φ_time^(m) ≤ "
        "q0.95) 추가 · 배경 시간 산포 문턱 q0.95"
    ),
    "EB_X_ACG": "#29 참고 — EB_X_AC + 구 기울기 가드 무조건 결합",
    "EB_X_ACGR": "#30 참고 — 램프 서명(zmax q95)이 보이면 구 가드를 끄는 조건부 가드",
    "EB_X_ACDGL": "#31 참고 — 수준 돌출 열을 열별 가드 면제에 더한다(경계는 그대로)",
    "EB_X_ACDGLRS_Q75": "#32 참고 — 자기 시간 산포 문턱 q0.75",
    "EB_X_ACDGLRS_Q90": "#32 참고 — 자기 시간 산포 문턱 q0.90",
    "EB_X_ACDGLRS_Q99": "#32 참고 — 자기 시간 산포 문턱 q0.99",
    "EB_X_ACDGLRS_NOOWN": "#32 참고 — 자기 조건 없음 (배경 q0.95 만)",
    "EB_X_ACDGLRS_BQ90": "#32 참고 — 배경 시간 산포 문턱 q0.90 (#31 운영점 유지)",
    "EB_X_ACDGLRS_BQ99": "#32 참고 — 배경 시간 산포 문턱 q0.99",
    "EB_X_ACDGLRS_NQ": "#32 참고 — 배경 시간 산포 조건 없음 (자기 산포만)",
    "EB_X_ACDGLRS_NG": "#32 참고 — 배경 조건 없음 (자기 산포만 · 배경 수준도 끔)",
    "EB_X_ACDGLRS_B75": "#32 참고 — 배경 수준 문턱 0.75 %",
    "EB_X_ACDGLRS_B125": "#32 참고 — 배경 수준 문턱 1.25 %",
    "EB_X_ACDGLRS_L90": "#32 참고 — 수준 돌출 문턱 q0.90 (열람당 10 %)",
    "EB_X_ACDGLRS_GUARD": "#32 참고 — 경계 되돌리기 대신 가드 면제만",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 후보 열의 자기 시간 산포 ───────────────────────────────────────────────
def own_phi_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """후보 열 자신의 시간 방향 분산비 φ_time^(m) = X²_m / i — (reps, M)."""
    key = ("ownphi", i)
    if key not in cache:
        X2 = SP22.per_metric_x2(hist, i)
        cache[key] = np.maximum(X2 / max(i, 1), 1e-12)
    return cache[key]


def own_log_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """log φ_time^(m) — 자기 시간 산포 통계 (reps, M)."""
    key = ("ownlog", i)
    if key not in cache:
        cache[key] = np.log(own_phi_arrays(hist, i, cache))
    return cache[key]


def calibrate_own(
    cal: list, n_stable: int, labels: tuple[str, ...] = OWN_QLABELS
) -> dict[int, dict[str, float]]:
    """안정(θ=2 %) 앙상블에서 열람별 자기 시간 산포 문턱 — 지표 셀 분포의 분위수."""
    out: dict[int, dict[str, float]] = {}
    cache: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        lp = own_log_arrays(cal, i, cache)[:n_stable].ravel()
        rec: dict[str, float] = {
            "n": float(LOOKS[i]),
            "n_stable": float(n_stable),
            "q50": float(np.median(lp)),
        }
        for lb in labels:
            rec[lb] = float(np.quantile(lp, QLABEL[lb]))
        out[i] = rec
    return out


# ── B. 수준 돌출 인정 — 배경 조용 + 자기 산포 조용 ─────────────────────────────
def level_accept_arrays(
    hist, i: int, spec: dict, level_thr: dict, bg_thr: dict, own_thr: dict, cache: dict
) -> tuple[np.ndarray, np.ndarray]:
    """열람 i 의 (원시 수준 돌출, 인정) — (reps, M).

    인정 = 원시 수준 돌출 ∧ 배경 시간 산포(yt·yc ≤ quiet_q) ∧ 배경 수준
    (나머지 11열 중앙값 비율 ≤ bg_level) ∧ **후보 열 자기 시간 산포**
    (log φ_time^(m) ≤ own_q). own_q 가 None 이면 #31 의 배경 조용과 같다.
    """
    lq = str(spec.get("level_q", LEVEL_Q))
    qq = spec.get("quiet_q", BG_QUIET_Q)
    oq = spec.get("own_q", OWN_Q)
    bg = float(spec.get("bg_level", BG_LEVEL))
    key = ("lvacc32", lq, str(qq), str(oq), round(bg, 6), i)
    if key not in cache:
        st = D31.level_stat_arrays(hist, i, cache)
        raw = st["z"] > float(level_thr[i][lq])
        acc = raw
        if qq is not None:
            tb = bg_thr[i]
            acc = acc & (st["log_yt_excl"] <= float(tb[f"yt_{qq}"]))
            acc = acc & (st["log_yc_excl"] <= float(tb[f"yc_{qq}"]))
        if bg > 0.0:
            acc = acc & (st["bg_rate"] <= bg)
        if oq is not None:
            acc = acc & (own_log_arrays(hist, i, cache) <= float(own_thr[i][str(oq)]))
        cache[key] = (raw, acc)
    return cache[key]


# ── C. 규칙 평가 ────────────────────────────────────────────────────────────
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
    if method in DELEGATED_31:
        return D31.evaluate_method(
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
    spec = dict(METHOD_SPEC[method])
    return _evaluate_self(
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
        own_thr,
        cache,
    )


def _evaluate_self(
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
    cache: dict,
) -> dict:
    """EB_X_ACDGLR 골격 + 자기 시간 산포 조용 인정(self) — 경계 되돌리기/가드 면제."""
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    screen_sticky = np.zeros(reps, bool)
    lv_stream = np.zeros(reps, bool)
    raw_stream = np.zeros(reps, bool)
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
                    hist, i, spec, level_thr, bg_thr, own_thr, cache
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
        raw_stream_pct=100.0 * float(raw_stream.mean()),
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
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#31 과 같은 식."""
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
    """#18~#31 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
        cache,
    )


def run_scenarios(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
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


# ── 진단: 원시 · 배경만 · 자기 산포까지 통과 ───────────────────────────────────
def own_profile(
    hists: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    spec: dict | None = None,
) -> dict:
    """시나리오별 원시 수준 돌출 · 배경만 통과 · 자기 산포까지 통과 스트림 비율."""
    sp = dict(METHOD_SPEC["EB_X_ACDGLRS"]) if spec is None else dict(spec)
    sp_bg = dict(sp)
    sp_bg["own_q"] = None
    out = {}
    for scn, hist in hists.items():
        cache: dict = {}
        reps = hist[0].shape[0]
        raw_seen = np.zeros(reps, bool)
        bg_seen = np.zeros(reps, bool)
        acc_seen = np.zeros(reps, bool)
        raw_by_look: dict[int, float] = {}
        bg_by_look: dict[int, float] = {}
        acc_by_look: dict[int, float] = {}
        acc_cells = 0
        cells = 0
        for i in range(MIN_LOOK, len(LOOKS)):
            raw, bg_only = level_accept_arrays(
                hist, i, sp_bg, level_thr, bg_thr, own_thr, cache
            )
            _, acc = level_accept_arrays(
                hist, i, sp, level_thr, bg_thr, own_thr, cache
            )
            raw_seen |= raw.any(axis=1)
            bg_seen |= bg_only.any(axis=1)
            acc_seen |= acc.any(axis=1)
            raw_by_look[i] = 100.0 * float(raw.any(axis=1).mean())
            bg_by_look[i] = 100.0 * float(bg_only.any(axis=1).mean())
            acc_by_look[i] = 100.0 * float(acc.any(axis=1).mean())
            acc_cells += int(acc.sum())
            cells += int(acc.size)
        out[scn] = dict(
            raw_stream_pct=100.0 * float(raw_seen.mean()),
            bg_stream_pct=100.0 * float(bg_seen.mean()),
            acc_stream_pct=100.0 * float(acc_seen.mean()),
            acc_cell_pct=100.0 * acc_cells / max(cells, 1),
            raw_by_look=raw_by_look,
            bg_by_look=bg_by_look,
            acc_by_look=acc_by_look,
        )
        print(f"  own profile {scn} done", flush=True)
    return out


# ── 스윕: 드리프트 · 버스트 · 점진 회귀 (주 규칙 8개) ────────────────────────
def run_drift_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#31 과 같은 시드)."""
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
                own_thr,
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
    own_thr: dict,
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
                own_thr,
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
    own_thr: dict,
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
                own_thr,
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
SWEEP_SCNS = ("G1", "G2", "G3", "B1", "B4")  # #32: 버스트 G3 를 스윕에 더한다
SWEEP_SIGMAS = (0.30, 0.45)


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #31 run_drift_sweep 과 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


SWEEP_GROUPS = ("own_q", "bg_q", "bg_level", "level_q", "mode")
SWEEP_PART_A = ("own_q", "bg_q")
SWEEP_PART_B = ("bg_level", "level_q", "mode")


def _sweep_specs(groups: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """스윕 (그룹, 라벨, spec) 목록 — 그룹 순서와 행 순서를 고정한다."""
    specs: list[tuple[str, str, dict]] = []
    for oq in OWN_QLABELS:
        specs.append(("own_q", f"own_{oq}", _spec("reset", own_q=oq)))
    specs.append(("own_q", "no_own", _spec("reset", own_q=None)))
    for bq in BG_QUIET_QLABELS:
        specs.append(("bg_q", f"bgq_{bq}", _spec("reset", quiet_q=bq)))
    specs.append(("bg_q", "no_bg_time", _spec("reset", quiet_q=None)))
    for bg in BG_LEVELS:
        specs.append(("bg_level", f"bg_{100.0 * bg:.2f}", _spec("reset", bg_level=bg)))
    specs.append(("bg_level", "no_bg", _spec("reset", bg_level=0.0)))
    for lq in LEVEL_QLABELS:
        specs.append(("level_q", f"level_{lq}", _spec("reset", level_q=lq)))
    specs.append(("mode", "guard", _spec("guard")))
    specs.append(("mode", "reset", _spec("reset")))
    specs.append(
        (
            "mode",
            "reset_no_gate",
            _spec("reset", quiet_q=None, bg_level=0.0, own_q="q95"),
        )
    )
    return [s for s in specs if s[0] in groups]


def run_own_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    hists: dict | None = None,
    groups: tuple[str, ...] = SWEEP_GROUPS,
) -> dict:
    """운용점 스윕 — 자기 산포 · 배경 시간 산포 · 배경 수준 · 수준 · 모드 문턱.

    시나리오를 바깥 루프로 두어 한 번에 한 스트림 묶음의 캐시만 들고 있는다(메모리).
    """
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
            r = _evaluate_self(
                hs[scn], spec, nm, bm, tables[0], tables[1], tables[2], tables[6],
                gate_thr, screen_thr, level_thr, bg_thr, own_thr, cache,
            )
            rows[label][scn] = float(r["p_block"] if good else r["power_any"])
            rows[label][f"{scn}_lv"] = float(r["level_stream_pct"])
            for k in [k for k in cache if k[0] == "lvacc32"]:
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
            r = _evaluate_self(
                hist, spec, nm, bm, tables[0], tables[1], tables[2], tables[6],
                gate_thr, screen_thr, level_thr, bg_thr, own_thr, cache,
            )
            rows[label][tag] = float(r["p_block"])
            for k in [k for k in cache if k[0] == "lvacc32"]:
                del cache[k]
        del cache, hist
        print(f"  sweep drift sigma={sigma} done", flush=True)
    out: dict = {"scenarios": list(SWEEP_SCNS), "sigmas": list(SWEEP_SIGMAS)}
    for g in groups:
        out[g] = [rows[label] for gg, label, _ in specs if gg == g]
    return out


# ── 표 · 실행 ────────────────────────────────────────────────────────────────
def _tables(reps: int) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = SP29._tables(reps)
    meta["gate_thr"] = D30.calibrate_gate(meta["cal"], meta["n_stable"])
    meta["screen_thr"] = D30.calibrate_screens(meta["cal"], meta["n_stable"])
    meta["screen_thr"].update(D30.calibrate_col_gate(meta["cal"], meta["n_stable"]))
    meta["level_thr"] = D31.calibrate_level(meta["cal"], meta["n_stable"])
    meta["bg_thr"] = D31.calibrate_bg(meta["cal"], meta["n_stable"])
    meta["own_thr"] = calibrate_own(meta["cal"], meta["n_stable"])
    print("  gate + screen + level + background + own thresholds fitted", flush=True)
    return meta


def run(reps: int = REPS_DEFAULT, only: set[str] | None = None) -> dict:
    meta = _tables(reps)
    tables = meta["tables"]
    gate_thr = meta["gate_thr"]
    screen_thr = meta["screen_thr"]
    level_thr = meta["level_thr"]
    bg_thr = meta["bg_thr"]
    own_thr = meta["own_thr"]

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
        own_q=OWN_Q,
        quiet_q=BG_QUIET_Q,
        bg_level=BG_LEVEL,
        level_qlabels=list(LEVEL_QLABELS),
        own_qlabels=list(OWN_QLABELS),
        bg_quiet_qlabels=list(BG_QUIET_QLABELS),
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
        sweep_scns=list(SWEEP_SCNS),
        sweep_sigmas=list(SWEEP_SIGMAS),
        parts=sorted(only) if only is not None else ["all"],
    )
    hists: dict | None = None
    if want("scn"):
        hists = simulate_scenarios(reps)
        print("  scenarios simulated", flush=True)
        grid, reliability = run_scenarios(
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["own_profile"] = own_profile(hists, level_thr, bg_thr, own_thr)
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr
        )
    if want("sw_a") or want("sw_b") or want("sweep"):
        groups: tuple[str, ...] = SWEEP_GROUPS
        if only is not None and "sweep" not in only:
            groups = tuple(
                g
                for g in SWEEP_GROUPS
                if (want("sw_a") and g in SWEEP_PART_A)
                or (want("sw_b") and g in SWEEP_PART_B)
            )
        sw = run_own_sweeps(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, hists,
            groups,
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
        help="부분 실행: 쉼표 구분 scn,prof,drift,burst,ramp,sw_a,sw_b,sweep",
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
