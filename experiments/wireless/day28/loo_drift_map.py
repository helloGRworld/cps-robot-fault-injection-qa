"""무선 FW QA #28 — 후보 제외 드리프트 지도(지표별 ρ̃ 하한) · 후보 제외 상한.

무선 FW QA #27 은 지도 가중치 w(S_mean) 를 스트림마다 하나로 정해 12지표에
같은 하한을 걸었고, 하한 위에 여유(margin)를 얹은 EB_X_CM_M 이 α drift
2.13 % 로 문턱을 넘는 대가로 점진 회귀 B4 검출을 41.5 % 로 무너뜨렸다.
#27 이 남긴 갈래는 "지표별 ρ̃ 상한·하한 비대칭"과 "버스트 스위치·드리프트
스크린의 역할 분리" 였다. #28 은 하한과 상한을 모두 **후보 지표를 뺀
나머지 11지표의 증거**로 지표마다 따로 정한다.

  A. **EB_X_LG (후보 제외 드리프트 지도, 배수 1)** — 지표 j 의 가중치
     w_j = clip((S^(−j) − q50_i)/(q95_i − q50_i), 0, 1),
     S^(−j) = mean_{m≠j, K_m≥1} z_m² (K 조건부 정규점수 제곱, 정보 지표
     5개 이상). sticky(열람 2..7 최대) 하한 ρ̃_j <- max(ρ̃_j, ρ20·w_j).
     1위(회귀 후보) 지표는 자신을 뺀 나머지가 영가설 수준이면 w_j≈0 으로
     하한을 받지 않고, 여러 지표가 함께 들리면 w_j≈1 로 ρ20 하한을 받는다.
     결과: G2 3.66 %(EB_X 7.24) · B1 88.07 % · B4 66.19 % · 4/8 — 배수 1
     만으로는 α drift 2.5 % 문턱에 닿지 못한다.

  B. **EB_X_LG2 (후보 제외 드리프트 지도, 배수 2)** — 같은 지도에 여유
     margin 대신 배수 2: ρ̃_j <- max(ρ̃_j, 2·ρ20·w_j). 고정 여유 +0.001 대신
     스트림의 ρ20 에 비례해 하한을 올린다. 결과: G2 2.18 % · G3 0.84 % ·
     G1 0.77 % · B1 85.00 % · B4 63.07 % · 통합 오탐 0.95 % · 검출 38.11 %
     — 5/8 로 스탠딩 EB_X_DS(2.49 / B1 82.65 / B4 53.18 / 검출 37.56)와 같은
     칸 수에 검출을 올리고 오탐을 낮췄다. 배수 스윕 1.0~3.0 에서 G2 는
     3.66 → 1.69 % 로 단조 감소, B1 88.07 → 82.78 % · B4 66.19 → 60.98 %.

  C. **EB_X_LU (후보 제외 상한, 절반)** — ρ̃_j <- min(ρ̃_j, 0.5·ρ^{yc}_j).
     ρ^{yc}_j 는 후보 j 를 뺀 교차 산포 yc_j 만으로 만든 EB-X 사후(ρ̃ 의
     상한). 결과: B1 92.87 % · B4 72.34 % 로 검출은 EB_X(90.47 / 69.34)보다
     높지만 α drift 9.83 %(EB_X 7.24) · G3 3.37 % 로 3/8. 상한을 그대로
     거는 EB_X_LU1 은 G2 6.65 % · B1 90.30 % 로 EB_X 와 거의 같다(3/8) —
     단단히 조인 상한은 검출을 올리지만 α drift 를 함께 키운다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 ×
30,000회, #18~#27 과 같은 시드 20261223+)의 몬테카를로 모의 결과다
(실장비 측정값 아님).

    python3 experiments/wireless/day28/loo_drift_map.py \\
        --json reports/wireless-day28/run.json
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
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day26 import drift_prior_gate as SP26
from experiments.wireless.day27 import two_stage_key as SP27

# ── #17~#27 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP26.RUN_S
THETA = SP26.THETA
THETA_OK = SP26.THETA_OK
ALPHA_SIDE = SP26.ALPHA_SIDE
LOOKS = SP26.LOOKS
N_MAX = SP26.N_MAX
M_FULL = SP26.M_FULL
INTERVALS = SP26.INTERVALS
LEVEL = SP26.LEVEL
REPS_DEFAULT = SP26.REPS_DEFAULT
SEED_BASE = SP26.SEED_BASE
RHO_FINE = SP26.RHO_FINE
RHO_CAP = SP26.RHO_CAP
CROSS_TRIM = SP26.CROSS_TRIM
BURST_ALPHA = SP26.BURST_ALPHA
BURST_ROUNDS = SP26.BURST_ROUNDS
BURST_SEED = SP26.BURST_SEED
SCENARIOS = SP26.SCENARIOS
SCENARIO_ORDER = SP26.SCENARIO_ORDER
GOOD_SCENARIOS = SP26.GOOD_SCENARIOS
BAD_SCENARIOS = SP26.BAD_SCENARIOS
DRIFT_SIGMAS = SP26.DRIFT_SIGMAS
DRIFT_PHI = SP26.DRIFT_PHI
BURST_RATES = SP26.BURST_RATES
BURST_LEN = SP26.BURST_LEN
BURST_P = SP26.BURST_P
BURST_BASE = SP26.BURST_BASE
RAMP_ENDS = SP26.RAMP_ENDS
_HI_OBF = SP26._HI_OBF
_HI_FIXED = SP26._HI_FIXED
_HI_KD15 = SP26._HI_KD15
DRIFT_MARGIN = SP26.DRIFT_MARGIN
BASELINES = SP26.BASELINES
BASELINE_REPS = SP26.BASELINE_REPS
BASELINE_SEED = SP26.BASELINE_SEED
CAL_REPS = SP26.CAL_REPS
CAL_MIX = SP26.CAL_MIX
N_CAL_DRIFT = SP26.N_CAL_DRIFT
PRIOR_DRIFT = SP26.PRIOR_DRIFT

# ── #28 설정 ────────────────────────────────────────────────────────────────
MIN_LOOK = SP26.MIN_LOOK  # n=40(열람 2)부터 — 구간 3개 이상
MIN_INFO = SP26.MIN_INFO  # 정보 지표 6개 이상
MIN_LOO_INFO = MIN_INFO - 1  # 후보 1개를 뺀 나머지 11지표 중 5개 이상
MAP_TOP = "q95"  # 지도 상단 문턱 — 안정 앙상블 q95 (w=1)
MAP_TOPS = ("q90", "q95", "q99")
MAP_MUL = 2.0  # EB_X_LG2 하한 배수 — 2·ρ20·w_j
MULS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)  # 배수 스윕 (EB_X_LG)
CAP_FRAC = 0.5  # EB_X_LU 상한 배수 — 0.5·ρ^{yc}_j (절반 상한)
CAP_FULL = 1.0  # 상한을 그대로 거는 참고 규칙 EB_X_LU1
STICKY = True
SWEEP_SCENARIOS = ("G0", "G1", "G2", "G3", "B1", "B2", "B4")

# ── 규칙 표 — 8규칙(주) + 참고 11행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_LG",
    "EB_X_LG2",
    "EB_X_LU",
)
EXTRA_METHODS = (
    "EB_X_LG15",
    "EB_X_LG2R",
    "EB_X_LU1",
    "EB_X_LU_LG2",
    "EB_X_CF",
    "EB_X_CM",
    "EB_X_CM_M",
    "EB_X_DS_CK",
    "EB_X_PF",
    "EB_X_2K",
    "EB_X_PD",
    "EB_2S",
)
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_DS": "eb_x_ds",
    "EB_X_LG": "eb_x_lg",
    "EB_X_LG2": "eb_x_lg2",
    "EB_X_LU": "eb_x_lu",
    "EB_X_LG15": "eb_x_lg",
    "EB_X_LG2R": "eb_x_lg2r",
    "EB_X_LU1": "eb_x_lu",
    "EB_X_LU_LG2": "eb_x_lu_lg2",
    "EB_X_CF": "eb_x_cf",
    "EB_X_CM": "eb_x_cm",
    "EB_X_CM_M": "eb_x_cm",
    "EB_X_DS_CK": "eb_x_ds_ck",
    "EB_X_PF": "eb_x_pf",
    "EB_X_2K": "eb_x_2k",
    "EB_X_PD": "eb_x_pd",
    "EB_2S": "day20_2s",
}
NEW_KINDS = ("eb_x_lg", "eb_x_lg2", "eb_x_lu", "eb_x_lg2r", "eb_x_lu_lg2")
METHOD_SPEC: dict[str, dict[str, float | str]] = {
    "EB_X_LG": {"mul": 1.0, "top": MAP_TOP, "cap": 0.0, "burst": "stream_max"},
    "EB_X_LG15": {"mul": 1.5, "top": MAP_TOP, "cap": 0.0, "burst": "stream_max"},
    "EB_X_LG2": {"mul": MAP_MUL, "top": MAP_TOP, "cap": 0.0, "burst": "stream_max"},
    "EB_X_LG2R": {"mul": MAP_MUL, "top": MAP_TOP, "cap": 0.0, "burst": "stream_rep"},
    "EB_X_LU": {"mul": 0.0, "top": MAP_TOP, "cap": CAP_FRAC, "burst": "stream_max"},
    "EB_X_LU1": {"mul": 0.0, "top": MAP_TOP, "cap": CAP_FULL, "burst": "stream_max"},
    "EB_X_LU_LG2": {
        "mul": MAP_MUL,
        "top": MAP_TOP,
        "cap": CAP_FRAC,
        "burst": "stream_max",
    },
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#27 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_LG": "#28 — 후보 제외 드리프트 지도 하한 ρ20·w_j (배수 1)",
    "EB_X_LG2": "#28 추천 — 후보 제외 드리프트 지도 하한 2·ρ20·w_j (배수 2)",
    "EB_X_LU": "#28 — 후보 제외 상한 절반 ρ̃_j ← min(ρ̃_j, 0.5·ρ^{yc}_j)",
    "EB_X_LU1": "#28 참고 — 후보 제외 상한 그대로 ρ̃_j ← min(ρ̃_j, ρ^{yc}_j)",
    "EB_X_LG15": "#28 참고 — 후보 제외 지도 하한 1.5·ρ20·w_j",
    "EB_X_LG2R": "#28 참고 — EB_X_LG2 + 버스트 스트림 교체(기존 방식)",
    "EB_X_LU_LG2": "#28 참고 — 후보 제외 상한 + 배수 2 하한",
    "EB_X_CF": "#26 — EB-X + 지표 산포 트리거(q=0.05)에서만 풀링 하한",
    "EB_X_CM": "#27 — 조건부 평균 z² 경계 지도 (스트림 단위 w)",
    "EB_X_CM_M": "#27 참고 — 경계 지도 + 상단 하한 ρ20+0.001",
    "EB_X_DS_CK": "#24 — EB-X + 중앙값(z²) 조건부 기울기 스크린 가드",
    "EB_X_PF": "#25 — EB-X + 무조건 스트림 풀링 하한",
    "EB_X_2K": "#27 — 2단 열쇠: 산포 트리거 q=0.10 ∧ 평균(z²) 스크린 q=0.05",
    "EB_X_PD": "#27 — 풀링 yt 를 뺀 교차 전용 드리프트 사후 (P_D 혼합)",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 후보 제외 드리프트 지도 ──────────────────────────────────────────────
def loo_mean_z2(hist, i: int, table: dict) -> np.ndarray:
    """S^(−j) = mean_{m≠j, K_m≥1} z_m² — (reps, M), 정보 지표가 5개 미만이면 NaN.

    각 지표 j 의 가중치를 "자기 자신을 뺀 나머지 11지표"의 K 조건부 정규점수
    제곱 평균으로 정한다. 단일 지표 회귀에서는 1위 지표의 S^(−j) 가 영가설
    수준이고, 여러 지표가 함께 들린 환경 드리프트에서는 모든 열이 올라간다.
    """
    reps = hist[0].shape[0]
    if i < MIN_LOOK:
        return np.full((reps, M_FULL), np.nan)
    z2 = SP26._cond_z2(hist, i, table)  # (reps, M) NaN where K=0
    info = np.isfinite(z2)
    zz = np.where(info, z2, 0.0)
    cnt = info.sum(axis=1)[:, None] - info.astype(np.int32)
    tot = zz.sum(axis=1)[:, None] - zz
    return np.where(cnt >= MIN_LOO_INFO, tot / np.maximum(cnt, 1), np.nan)


def calibrate_loo_map(
    cal: list, n_stable: int, qs: tuple[str, ...] = MAP_TOPS, table: dict | None = None
) -> dict:
    """안정(θ=2 %) 앙상블에서 열람별 후보 제외 지도 문턱 — 경험적 분위수."""
    table = table if table is not None else SP26.SP24.get_cond_table()
    out: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        s = loo_mean_z2(cal, i, table)[:n_stable].ravel()
        f = s[np.isfinite(s)]
        rec: dict = {
            "n": int(LOOKS[i]),
            "n_stable": int(n_stable),
            "n_finite": int(len(f)),
            "q50": float(np.quantile(f, 0.50)),
        }
        for q in qs:
            rec[q] = float(np.quantile(f, int(q[1:]) / 100.0))
        out[i] = rec
    return out


def loo_weight_arrays(
    hist, i: int, loo_thr: dict, cache: dict, top: str = MAP_TOP
) -> np.ndarray:
    """지표별 지도 가중치 w_j = clip((S^(−j) − q50_i)/(thr_top,i − q50_i), 0, 1)."""
    key = ("loow", top, i)
    if key not in cache:
        reps = hist[0].shape[0]
        if i < MIN_LOOK:
            cache[key] = np.zeros((reps, M_FULL))
        else:
            s = loo_mean_z2(hist, i, SP26.SP24.get_cond_table())
            lo = float(loo_thr[i]["q50"])
            hi = float(loo_thr[i][top])
            cache[key] = np.where(
                np.isfinite(s), np.clip((s - lo) / max(hi - lo, 1e-9), 0.0, 1.0), 0.0
            )
    return cache[key]


# ── C. 후보 제외 상한 (교차 산포 전용 EB-X 사후) ───────────────────────────
def cross_only_rho(hist, i: int, ebx: dict) -> np.ndarray:
    """ρ^{yc}_j — 후보를 뺀 교차 산포 yc_j 만으로 만든 EB-X 사후 (reps, M).

    안정 사전(mu0, vu0, pi1, mu1, tau2)은 EB-X 와 그대로 두고 증거만
    u = log yc_j − mc 로 바꾼다. 풀링 시간 산포 yt 가 빠지므로 후보 지표의
    ρ̃ 에 대한 "다른 지표 증거만의 상한" 으로 쓴다.
    """
    p = ebx[i]
    yc = np.log(SP22.cross_dispersion_excl(hist, i))
    u = yc - float(p["mc"])
    mu0, vu0 = float(p["mu0"]), float(p["vu0"])
    pi1, mu1, tau2 = float(p["pi1"]), float(p["mu1"]), float(p["tau2"])
    lf0 = -0.5 * (u - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
    lf1 = -0.5 * (u - mu1) ** 2 / (tau2 + vu0) - 0.5 * math.log(tau2 + vu0)
    a = math.log(max(1.0 - pi1, 1e-9)) + lf0
    b = math.log(max(pi1, 1e-9)) + lf1
    p1 = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
    w = tau2 / (tau2 + vu0)
    m = mu1 + w * (u - mu1)
    s2 = tau2 * vu0 / (tau2 + vu0)
    excess = p1 * np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0)
    return np.clip(excess / (LOOKS[i] - 1.0), 0.0, RHO_CAP)


def cap_rho_arrays(hist, i: int, ebx: dict, cache: dict, frac: float) -> np.ndarray:
    key = ("caprho", float(frac), i)
    if key not in cache:
        cache[key] = np.clip(cross_only_rho(hist, i, ebx) * float(frac), 0.0, RHO_CAP)
    return cache[key]


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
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
    cache: dict | None = None,
    override: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    kind = METHOD_KIND[method]
    if kind not in NEW_KINDS:
        return SP27.evaluate_method(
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
            drift_pars,
            pd_pars,
            cache,
            override,
        )
    spec = dict(METHOD_SPEC.get(method, {}))
    if override:
        spec.update(override)
    if cache is None:
        cache = {}
    return _evaluate_new(
        hist, kind, spec, null_mask, bad_mask, eb20, ebx, burst_table, loo_thr, cache
    )


def _evaluate_new(
    hist,
    kind: str,
    spec: dict,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    loo_thr: dict,
    cache: dict,
) -> dict:
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    drift_guarded = np.zeros(reps, bool)
    w_acc = np.zeros((reps, M_FULL))
    cap_bite = np.zeros(reps, bool)
    mul = float(spec.get("mul", 0.0))
    frac = float(spec.get("cap", 0.0))
    top = str(spec.get("top", MAP_TOP))
    burst_rep = str(spec.get("burst", "stream_max")) == "stream_rep"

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
            if frac > 0.0:
                cap = cap_rho_arrays(hist, i, ebx, cache, frac)[alive]
                bite = cap < rho_x
                cap_bite[alive_idx] |= bite.any(axis=1)
                rho_x = np.minimum(rho_x, cap)
            if mul > 0.0 and i >= MIN_LOOK:
                w = loo_weight_arrays(hist, i, loo_thr, cache, top)[alive]
                w_acc[alive_idx] = np.maximum(w_acc[alive_idx], w)
                ww = w_acc[alive_idx]
                base = np.clip(mul * r_eb, 0.0, RHO_CAP)
                rho_x = np.maximum(rho_x, base[:, None] * ww)
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
            stream_flag = bf.any(axis=1)
            if burst_rep:
                hi = np.where(stream_flag[:, None], hi_full, hi)
                guarded[alive_idx[stream_flag]] = True
            else:
                hi = np.where(stream_flag[:, None], np.maximum(hi, hi_full), hi)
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

    if mul > 0.0:
        guarded |= (w_acc > 0.0).any(axis=1)
        drift_guarded |= (w_acc >= 1.0).any(axis=1)
    if frac > 0.0:
        guarded |= cap_bite
        drift_guarded |= cap_bite

    fdp = np.where(rc > 0, vc / np.maximum(rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out: dict = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(drift_guarded.mean()),
        drift_post_stream_pct=0.0,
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
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#27 과 같은 식."""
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
    """#18~#27 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
) -> tuple[dict, dict]:
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist,
                m,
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


# ── 진단 ─────────────────────────────────────────────────────────────────────
def loo_profile(hists: dict, loo_thr: dict) -> dict:
    """후보 제외 지도 sticky 가중치(열람 2..7 최대) 분포 + 1위 지표 예외율."""
    out = {}
    for scn in hists:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        w_acc = np.zeros((reps, M_FULL))
        top_exempt = np.zeros((reps, len(LOOKS)), dtype=bool)
        for i in range(MIN_LOOK, len(LOOKS)):
            w = loo_weight_arrays(hist, i, loo_thr, cache)
            w_acc = np.maximum(w_acc, w)
            z2 = SP26._cond_z2(hist, i, SP26.SP24.get_cond_table())
            leader = np.where(np.isfinite(z2), z2, -1.0).argmax(axis=1)
            leader_w = w[np.arange(reps), leader]
            top_exempt[:, i] = leader_w < 0.25
        bad = OG._masks(scn)[1]
        null = OG._masks(scn)[0]
        rec: dict = dict(
            mean_w=float(w_acc.mean()),
            w_gt0_pct=100.0 * float((w_acc > 0.0).any(axis=1).mean()),
            w_half_pct=100.0 * float((w_acc >= 0.5).any(axis=1).mean()),
            w_full_pct=100.0 * float((w_acc >= 1.0).any(axis=1).mean()),
            leader_exempt_l5_pct=100.0 * float(top_exempt[:, 5].mean()),
        )
        if bad.any():
            rec["bad_metric_w_l5"] = float(
                loo_weight_arrays(hist, 5, loo_thr, cache)[:, bad].mean()
            )
            rec["other_metric_w_l5"] = float(
                loo_weight_arrays(hist, 5, loo_thr, cache)[:, null].mean()
            )
        out[scn] = rec
        print(f"  loo profile {scn} done", flush=True)
    return out


def cap_diag(hists: dict, ebx: dict) -> dict:
    """후보 제외 상한 ρ^{yc}_j 가 EB-X ρ̃ 를 깎는 비율과 깎인 양 (열람 5·7)."""
    out: dict = {}
    for scn in hists:
        hist = hists[scn]
        cache: dict = {}
        rec: dict = {}
        for i in (5, 7):
            rho_x = SP26.ebx_arrays(hist, i, ebx, cache)["rho"]
            cap = cap_rho_arrays(hist, i, ebx, cache, CAP_FRAC)
            bite = cap < rho_x
            rec[str(i)] = dict(
                bite_any_pct=100.0 * float(bite.any(axis=1).mean()),
                bite_cell_pct=100.0 * float(bite.mean()),
                rho_x_mean=float(rho_x.mean()),
                rho_capped_mean=float(np.minimum(rho_x, cap).mean()),
            )
        out[scn] = rec
        print(f"  cap diag {scn} done", flush=True)
    return out


def mul_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    loo_thr: dict,
    mul_values: tuple[float, ...] = MULS,
) -> list[dict]:
    """하한 배수 별 EB_X_LG — 정상 차단률 · 불량 검출력 %."""
    out = []
    for mul in mul_values:
        rec: dict = dict(mul=float(mul), scenarios={})
        for scn in SWEEP_SCENARIOS:
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            r = evaluate_method(
                hist,
                "EB_X_LG",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                {},
                {},
                {},
                loo_thr,
                {},
                {},
                {},
                override={"mul": float(mul)},
            )
            v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
            rec["scenarios"][scn] = float(v)
        out.append(rec)
        print(f"  mul sweep {mul} done", flush=True)
    return out


def top_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    loo_thr: dict,
    tops: tuple[str, ...] = MAP_TOPS,
) -> list[dict]:
    """지도 상단 문턱 별 EB_X_LG2 — 정상 차단률 · 불량 검출력 %."""
    out = []
    for top in tops:
        rec: dict = dict(top=str(top), scenarios={})
        for scn in SWEEP_SCENARIOS:
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            r = evaluate_method(
                hist,
                "EB_X_LG2",
                null_mask,
                bad_mask,
                eb20,
                ebx,
                burst_table,
                {},
                {},
                {},
                loo_thr,
                {},
                {},
                {},
                override={"top": str(top)},
            )
            v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
            rec["scenarios"][scn] = float(v)
        out.append(rec)
        print(f"  top sweep {top} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER %."""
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
            m: evaluate_method(
                hist,
                m,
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
                        drift_guard_pct=rec[m]["drift_guard_stream_pct"],
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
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
            m: evaluate_method(
                hist,
                m,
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
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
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
            m: evaluate_method(
                hist,
                m,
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


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    burst_table = SP22.get_burst_table()
    cond_table = SP26.SP24.get_cond_table()
    print("  burst + conditional slope null tables ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    drift_pars = SP26.fit_drift_prior(cal, n_stable, N_CAL_DRIFT, ebx)
    pd_pars = SP27.fit_cross_pd(cal, n_stable, N_CAL_DRIFT)
    thr_old = SP26.SP25.get_old_thresholds(cal)
    thr_mean = SP26.calibrate_mean(cal, n_stable, SP26.Q_GRID, cond_table)
    thr_med = SP26.calibrate_median_with_mean(cal, n_stable, SP26.Q_GRID, cond_table)
    for i in range(MIN_LOOK, len(LOOKS)):
        thr_mean[i].update(thr_med[i])
    thr_scatter = SP26.calibrate_scatter(cal, n_stable, SP26.SCATTER_QS, cond_table)
    loo_thr = calibrate_loo_map(cal, n_stable, MAP_TOPS, cond_table)
    print("  EB priors + thresholds + LOO map fitted", flush=True)

    grid, reliability = run_scenarios(
        hists,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
    )
    drift = run_drift_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
    )
    burst = run_burst_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
    )
    ramp = run_ramp_sweep(
        reps,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        loo_thr,
        drift_pars,
        pd_pars,
    )
    prof = loo_profile(hists, loo_thr)
    cdiag = cap_diag(hists, ebx)
    msweep = mul_sweep(hists, eb20, ebx, burst_table, loo_thr)
    tsweep = top_sweep(hists, eb20, ebx, burst_table, loo_thr)

    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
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
        rho_fine=[float(x) for x in RHO_FINE],
        rho_cap=RHO_CAP,
        cross_trim=CROSS_TRIM,
        burst_alpha=BURST_ALPHA,
        burst_rounds=BURST_ROUNDS,
        burst_seed=BURST_SEED,
        screen_min_look=MIN_LOOK,
        min_info=MIN_INFO,
        min_loo_info=MIN_LOO_INFO,
        map_top=MAP_TOP,
        map_tops=list(MAP_TOPS),
        map_mul=MAP_MUL,
        muls=list(MULS),
        cap_frac=CAP_FRAC,
        cap_full=CAP_FULL,
        prior_drift=PRIOR_DRIFT,
        cal_reps=int(CAL_REPS),
        cal_mix=[float(x) for x in CAL_MIX],
        n_cal_drift=int(N_CAL_DRIFT),
        drift_margin=DRIFT_MARGIN,
        sticky=STICKY,
        baselines=list(BASELINES),
        baseline_reps=BASELINE_REPS,
        baseline_seed=BASELINE_SEED,
        hi_fixed=list(_HI_FIXED),
        hi_kd15=list(_HI_KD15),
        thr_old={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in thr_old.items()
        },
        thr_mean={str(k): dict(v) for k, v in thr_mean.items()},
        thr_scatter={str(k): dict(v) for k, v in thr_scatter.items()},
        loo_thr={str(k): dict(v) for k, v in loo_thr.items()},
        ebx_prior={str(k): dict(v) for k, v in ebx.items()},
        eb20_prior={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in eb20.items()
        },
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(METHODS),
        extra_methods=list(EXTRA_METHODS),
        all_methods=list(ALL_METHODS),
        method_labels=METHOD_LABELS,
        method_kind=METHOD_KIND,
        method_spec=METHOD_SPEC,
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        grid=grid,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        loo_profile=prof,
        cap_diag=cdiag,
        mul_sweep=msweep,
        top_sweep=tsweep,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 9개 시나리오 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:10]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확 {r['accuracy']:4.1f}% · PPV {r['ppv']:4.1f}% · "
            f"절감 {r['savings']:4.1f}%"
        )
    print("\n== 후보 제외 지도 sticky 가중치 ==")
    for s in SCENARIO_ORDER:
        p = rep["loo_profile"][s]
        extra = (
            f" · bad w {p['bad_metric_w_l5']:.2f} "
            f"vs others {p['other_metric_w_l5']:.2f}"
            if "bad_metric_w_l5" in p
            else ""
        )
        print(
            f"  {s}: 평균 w {p['mean_w']:.2f} · w>0 {p['w_gt0_pct']:5.1f}% · "
            f"w=1 {p['w_full_pct']:5.1f}% · 1위 예외(l5) "
            f"{p['leader_exempt_l5_pct']:5.1f}%" + extra
        )
    print("\n== 후보 제외 상한 bite ==")
    for s in SCENARIO_ORDER:
        d = rep["cap_diag"][s]["5"]
        print(
            f"  {s}: bite {d['bite_any_pct']:5.1f}% · rho_x {d['rho_x_mean']:.5f} → "
            f"capped {d['rho_capped_mean']:.5f}"
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    args = ap.parse_args()
    rep = run(args.reps)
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
