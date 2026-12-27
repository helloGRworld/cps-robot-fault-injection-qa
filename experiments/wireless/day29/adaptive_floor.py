"""무선 FW QA #29 — 적응 배수(w_min · P_D)와 버스트 스위치 지표별 전환.

무선 FW QA #28 은 후보 제외 드리프트 지도(지표 j 의 가중치 w_j 를 다른 11지표의
증거로 만든 지도)에 고정 배수 2 를 얹은 EB_X_LG2 로 α drift 2.18 % · B1 85.00 % ·
B4 63.07 % — 5/8 을 얻었다. 남은 두 갈래는 ① 배수를 스트림 적응으로 정하기
(드리프트 사후 P_D 또는 S^(−j) 열별 산포), ② 버스트 스위치를 지표별로 전환하기
(#28 참고 행 EB_X_LG2R 의 정식 채택) 였다. #29 는 둘 다 다룬다.

  A. **EB_X_AC (열별 최소 가중치 적응 배수)** — 한 열람 i 에서 12지표의 sticky
     가중치 w_j 중 **가장 작은 열** w_min = min_j w_j 를 스트림마다 누적(열람 2..7
     최댓값)하고 배수를 mul_s = 1 + k·w_min 으로 정한다(운영점 k = 2 → 1~3배).
     단일 지표 회귀에서는 회귀 지표 자신의 열이 낮아 w_min ≈ 0 → 배수 ≈ 1(좁은
     하한 유지), 여러 지표가 함께 들린 드리프트에서는 모든 열이 높아 w_min ≈ 1 →
     배수 3. 결과: G2 2.18 → 2.03 % · G3 0.84 → 0.73 % · B1 85.00 → 86.70 % ·
     B4 63.07 → 64.18 % · 통합 오탐 0.95 → 0.89 % · 통합 검출 38.11 → 38.59 %.

  B. **EB_X_AM (드리프트 사후 P_D 적응 배수)** — #27 의 교차 산포 전용 드리프트
     사후 P_D(스트림마다 0~1)를 열람 2..7 최댓값으로 누적해 mul_s = 1 + k·P_D
     (k = 2). 드리프트 스트림에 더 큰 배수를 걸어 G2 · G3 를 더 깎지만(1.73 % ·
     0.72 %) 영가설 스트림에도 P_D 의 사전 비중(0.15)만큼 배수가 걸려 B1 83.47 % ·
     B4 62.00 % · 통합 검출 36.78 % 로 검출을 내준다.

  C. **EB_X_ACM (적응 배수 + 버스트 스위치 지표별 교체)** — 버스트 선행 필터가
     지표 j 에서 켜지면 그 열만 스트림 단위 ρ20 경계로 갈아 끼운다(hi_j ← hi_full).
     #28 의 버스트 스위치(스트림 전체 max)는 G3 를 0.87 % 로 누르는 대가로 B3(회귀
     +버스트) 검출을 2.15 % 로 팔았다. 지표별 교체는 B3 를 3.13 % 로 되살리고
     G3 1.68 % · 통합 검출 39.06 % 를 지킨다. 5/8 유지.

  D. **중간 드리프트(σ = 0.30)의 벽** — 적응 배수만으로는 σ = 0.30 에서 EB_X_DS
     (2.60 %)보다 여전히 샌다(EB_X_AC 4.50 % · EB_X_AM 4.03 %). 이유는 그 세기의
     드리프트에서는 지도 가중치 w_j 자체가 낮아 배수가 켜지지 않기 때문이다. #23
     의 구 기울기 가드(q = 0.80, sticky)를 결합한 EB_X_ACG 는 σ = 0.30 을 1.82 %
     로 눌러 이기지만, 가드가 램프 B4 에서도 켜져 B4 가 64.18 → 52.18 % 로 무너진다
     — 가드는 중간 드리프트를 램프 검출과 맞바꾼다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#28 과 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day29/adaptive_floor.py \\
        --json reports/wireless-day29/run.json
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
from experiments.wireless.day24 import drift_screen_v2 as SP24
from experiments.wireless.day26 import drift_prior_gate as SP26
from experiments.wireless.day27 import two_stage_key as SP27
from experiments.wireless.day28 import loo_drift_map as SP28

# ── #17~#28 에서 그대로 이어받는 기준 ────────────────────────────────────────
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
MIN_LOOK = SP26.MIN_LOOK  # n=40(열람 2)부터 — 구간 3개 이상
MIN_INFO = SP26.MIN_INFO  # 정보 지표 6개 이상
MIN_LOO_INFO = SP28.MIN_LOO_INFO  # 후보 1개를 뺀 나머지 11지표 중 5개 이상
MAP_TOP = SP28.MAP_TOP  # q95 — 지도 상단 문턱 (w=1)
MAP_TOPS = SP28.MAP_TOPS
STICKY = True
SWEEP_SCENARIOS = ("G0", "G1", "G2", "G3", "B1", "B2", "B4")

# ── #29 설정 ────────────────────────────────────────────────────────────────
ADAPT_K = 2.0  # 운영점 — mul_s = 1 + k·stat (1~3배)
ADAPT_KS = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)  # k 스윕
ADAPT_STATS = ("wmin", "pd")  # 열별 최소 가중치 · 교차 전용 드리프트 사후 P_D
BURST_MODE = "stream_max"  # #28 의 버스트 스위치 (스트림 전체 max)
BURST_MODES = ("stream_max", "stream_rep", "metric_max", "metric_rep")
SWEEP_EXTRA = ("EB_X_ACG",)  # 드리프트 스윕에 함께 넣는 구 가드 결합 규칙

# ── 규칙 표 — 8규칙(주) + 참고 22행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_AM",
    "EB_X_AC",
    "EB_X_ACM",
)
EXTRA_METHODS = (
    "EB_X_AM1",
    "EB_X_AM3",
    "EB_X_AMR",
    "EB_X_AC1",
    "EB_X_AC3",
    "EB_X_ACR",
    "EB_X_LG2",
    "EB_X_LG2R",
    "EB_X_LG2M",
    "EB_X_ACG",
    "EB_X_LG2G",
    "EB_X_AMG",
    "EB_X_LG",
    "EB_X_LU",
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

# 새 규칙은 모두 kind "eb_x_adapt" — spec 이 stat · k · mul · burst · guard 를 정한다.
# 나머지 규칙(#18~#28)은 #28 모듈 evaluate_method 에 그대로 위임한다.
NEW_KIND = "eb_x_adapt"
NEW_RULES = (
    "EB_X_AM",
    "EB_X_AM1",
    "EB_X_AM3",
    "EB_X_AMR",
    "EB_X_AC",
    "EB_X_AC1",
    "EB_X_AC3",
    "EB_X_ACM",
    "EB_X_ACR",
    "EB_X_LG2M",
    "EB_X_LG2R",
    "EB_X_ACG",
    "EB_X_LG2G",
    "EB_X_AMG",
)
METHOD_SPEC: dict[str, dict[str, float | str | bool]] = {
    "EB_X_AM": {
        "stat": "pd",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_AM1": {
        "stat": "pd",
        "k": 1.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_AM3": {
        "stat": "pd",
        "k": 3.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_AMR": {
        "stat": "pd",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_rep",
        "guard": False,
    },
    "EB_X_AC": {
        "stat": "wmin",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_AC1": {
        "stat": "wmin",
        "k": 1.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_AC3": {
        "stat": "wmin",
        "k": 3.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": False,
    },
    "EB_X_ACM": {
        "stat": "wmin",
        "k": 2.0,
        "mul": 0.0,
        "burst": "metric_rep",
        "guard": False,
    },
    "EB_X_ACR": {
        "stat": "wmin",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_rep",
        "guard": False,
    },
    "EB_X_LG2M": {
        "stat": "",
        "k": 0.0,
        "mul": 2.0,
        "burst": "metric_rep",
        "guard": False,
    },
    "EB_X_LG2R": {
        "stat": "",
        "k": 0.0,
        "mul": 2.0,
        "burst": "stream_rep",
        "guard": False,
    },
    "EB_X_ACG": {
        "stat": "wmin",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": True,
    },
    "EB_X_LG2G": {
        "stat": "",
        "k": 0.0,
        "mul": 2.0,
        "burst": "stream_max",
        "guard": True,
    },
    "EB_X_AMG": {
        "stat": "pd",
        "k": 2.0,
        "mul": 0.0,
        "burst": "stream_max",
        "guard": True,
    },
}
METHOD_KIND = {m: NEW_KIND for m in NEW_RULES}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#28 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_AM": "#29 — 드리프트 사후 P_D 적응 배수 1 + 2·P_D (스트림 max 스위치)",
    "EB_X_AC": "#29 — 열별 최소 가중치 w_min 적응 배수 1 + 2·w_min (스트림 max)",
    "EB_X_ACM": "#29 — w_min 적응 배수 + 버스트 스위치 지표별 교체 (추천 후보)",
    "EB_X_AM1": "#29 참고 — P_D 적응 배수 k = 1",
    "EB_X_AM3": "#29 참고 — P_D 적응 배수 k = 3",
    "EB_X_AMR": "#29 참고 — P_D 적응 배수 + 버스트 스트림 교체",
    "EB_X_AC1": "#29 참고 — w_min 적응 배수 k = 1",
    "EB_X_AC3": "#29 참고 — w_min 적응 배수 k = 3",
    "EB_X_ACR": "#29 참고 — w_min 적응 배수 + 버스트 스트림 교체",
    "EB_X_LG2": "#28 추천 — 고정 배수 2 하한 (비교 기준선)",
    "EB_X_LG2R": "#28 참고 — 고정 배수 2 + 버스트 스트림 교체",
    "EB_X_LG2M": "#29 참고 — 고정 배수 2 + 버스트 지표별 교체",
    "EB_X_ACG": "#29 참고 — w_min 적응 배수 + DS 구 기울기 가드 결합",
    "EB_X_LG2G": "#29 참고 — 고정 배수 2 + DS 구 기울기 가드 결합",
    "EB_X_AMG": "#29 참고 — P_D 적응 배수 + DS 구 기울기 가드 결합",
    "EB_X_LG": "#28 — 후보 제외 드리프트 지도 하한 ρ20·w_j (배수 1)",
    "EB_X_LU": "#28 — 후보 제외 상한 절반 ρ̃_j ← min(ρ̃_j, 0.5·ρ^{yc}_j)",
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


# ── A. 적응 배수 통계 ───────────────────────────────────────────────────────
def adaptive_stat(hist, i: int, stat: str, p_d: np.ndarray | None) -> np.ndarray | None:
    """열람 i 의 적응 통계 — P_D 배열은 그대로, w_min 은 sticky w 에서 따로 만든다."""
    if stat == "pd":
        return p_d
    return None


def wmin_from_sticky(w_acc: np.ndarray) -> np.ndarray:
    """sticky 가중치 (reps, M) 의 열별 최솟값 — 가장 약한 열(지표)의 가중치."""
    return w_acc.min(axis=1)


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
    if method not in METHOD_KIND:
        return SP28.evaluate_method(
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
            override,
        )
    spec: dict = {
        "stat": "",
        "k": 0.0,
        "mul": 0.0,
        "burst": BURST_MODE,
        "guard": False,
    }
    spec.update(METHOD_SPEC.get(method, {}))
    if override:
        spec.update(override)
    if cache is None:
        cache = {}
    return _evaluate_adapt(
        hist,
        spec,
        null_mask,
        bad_mask,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        loo_thr,
        pd_pars,
        cache,
    )


def _evaluate_adapt(
    hist,
    spec: dict,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    loo_thr: dict,
    pd_pars: dict,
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
    post_flag = np.zeros(reps, bool)
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    old_sticky = np.zeros(reps, bool)
    mul_final = np.ones(reps)
    stat = str(spec.get("stat", ""))
    k = float(spec.get("k", 0.0))
    mul = float(spec.get("mul", 0.0))
    burst_mode = str(spec.get("burst", BURST_MODE))
    use_guard = bool(spec.get("guard", False))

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
            if i >= MIN_LOOK and (mul > 0.0 or stat):
                w = SP28.loo_weight_arrays(hist, i, loo_thr, cache, MAP_TOP)[alive]
                w_acc[alive_idx] = np.maximum(w_acc[alive_idx], w)
                ww = w_acc[alive_idx]
                if stat == "pd":
                    # P_D 는 열람마다 그 값 그대로 (sticky 아님) — 초기 열람의
                    # 높은 P_D 는 w_j ≈ 0 이라 하한에 거의 실리지 않고,
                    # 늦은 열람의 P_D 가 스트림을 가른다.
                    p = SP27.pd_arrays(hist, i, pd_pars, ebx, cache)["P_D"][alive]
                    stat_acc[alive_idx] = p
                    post_flag[alive_idx] = np.maximum(post_flag[alive_idx], p >= 0.5)
                    mul_s = 1.0 + k * p
                elif stat == "wmin":
                    wmin = wmin_from_sticky(ww)
                    stat_acc[alive_idx] = np.maximum(stat_acc[alive_idx], wmin)
                    mul_s = 1.0 + k * stat_acc[alive_idx]
                else:
                    mul_s = np.full(len(alive_idx), mul)
                mul_final[alive_idx] = mul_s
                base = np.clip(mul_s * r_eb, 0.0, RHO_CAP)
                rho_x = np.maximum(rho_x, base[:, None] * ww)
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            if use_guard:
                raw = SP26.guard_flag_arrays(
                    hist, i, "eb_x_ds", thr_old, thr_mean, cache
                )[alive]
                old_sticky[alive_idx] |= raw
                hi_floor = _HI_OBF[
                    SP22.snap_rho(np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)), i
                ][:, None] + np.zeros_like(ka, dtype=np.int32)
                hi = np.where(
                    old_sticky[alive_idx][:, None], np.maximum(hi, hi_floor), hi
                )
            bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
            if burst_mode == "stream_max":
                hi = np.where(bf.any(axis=1)[:, None], np.maximum(hi, hi_full), hi)
            elif burst_mode == "stream_rep":
                hi = np.where(bf.any(axis=1)[:, None], hi_full, hi)
            elif burst_mode == "metric_max":
                hi = np.where(bf, np.maximum(hi, hi_full), hi)
            elif burst_mode == "metric_rep":
                hi = np.where(bf, hi_full, hi)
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

    guarded |= (w_acc > 0.0).any(axis=1)
    drift_guarded |= (w_acc >= 1.0).any(axis=1) | old_sticky
    fdp = np.where(rc > 0, vc / np.maximum(rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out: dict = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(drift_guarded.mean()),
        drift_post_stream_pct=100.0 * float(post_flag.mean()),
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
        mean_mul=float(mul_final.mean()),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((bc > 0).mean())
        out["miss_pct"] = 100.0 - float(out["power_any"])
        out["wrong_reason"] = 100.0 * float((stopped & (bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((vc > 0).mean())
    return out


# ── 신뢰도 · 시나리오 ────────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#28 과 같은 식."""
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
    """#18~#28 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
    cache: dict | None = None,
    override: dict | None = None,
) -> dict:
    """tables(9개) 를 풀어 evaluate_method 를 부른다."""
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
        cache,
        override,
    )


def _args(
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    loo_thr: dict,
    drift_pars: dict,
    pd_pars: dict,
) -> tuple:
    return (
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


def run_scenarios(hists: dict, tables: tuple) -> tuple[dict, dict]:
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: _call(hist, m, null_mask, bad_mask, tables, cache)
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


# ── 진단: 적응 통계 분포 · 구 가드 결합 ──────────────────────────────────────
def adapt_profile(
    hists: dict, loo_thr: dict, pd_pars: dict, ebx: dict, thr_old: dict, thr_mean: dict
) -> dict:
    """시나리오별 w_min · P_D · 적응 배수 · 구 가드 sticky 비율."""
    out = {}
    for scn in hists:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        w_acc = np.zeros((reps, M_FULL))
        wmin_acc = np.zeros(reps)
        pd_last = np.zeros(reps)
        pd_sum = np.zeros(reps)
        pd_hi = np.zeros(reps, bool)
        old_acc = np.zeros(reps, bool)
        bad_w_l5 = float("nan")
        ot_w_l5 = float("nan")
        for i in range(MIN_LOOK, len(LOOKS)):
            w = SP28.loo_weight_arrays(hist, i, loo_thr, cache, MAP_TOP)
            w_acc = np.maximum(w_acc, w)
            wmin_acc = np.maximum(wmin_acc, wmin_from_sticky(w_acc))
            p = SP27.pd_arrays(hist, i, pd_pars, ebx, cache)["P_D"]
            pd_last = p
            pd_sum += p
            pd_hi |= p >= 0.5
            raw = SP26.guard_flag_arrays(hist, i, "eb_x_ds", thr_old, thr_mean, cache)
            old_acc |= raw
            if i == 5:
                bad = OG._masks(scn)[1]
                null = OG._masks(scn)[0]
                if bad.any():
                    bad_w_l5 = float(w_acc[:, bad].mean())
                    ot_w_l5 = float(w_acc[:, null].mean())
        rec: dict = dict(
            mean_wmin=float(wmin_acc.mean()),
            wmin_half_pct=100.0 * float((wmin_acc >= 0.5).mean()),
            wmin_full_pct=100.0 * float((wmin_acc >= 1.0).mean()),
            mean_pd=float(pd_sum.mean() / 6.0),
            pd_last_mean=float(pd_last.mean()),
            pd_half_pct=100.0 * float(pd_hi.mean()),
            mean_mul_ac=float((1.0 + ADAPT_K * wmin_acc).mean()),
            mean_mul_am=float((1.0 + ADAPT_K * pd_last).mean()),
            old_guard_pct=100.0 * float(old_acc.mean()),
        )
        if bad_w_l5 == bad_w_l5:  # not NaN
            rec["bad_w_l5"] = bad_w_l5
            rec["other_w_l5"] = ot_w_l5
        out[scn] = rec
        print(f"  adapt profile {scn} done", flush=True)
    return out


# ── 스윕 ─────────────────────────────────────────────────────────────────────
def run_drift_sweep(reps: int, tables: tuple) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#28 과 같은 시드)."""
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
            m: _call(hist, m, null_mask, bad_mask, tables, cache)
            for m in METHODS + SWEEP_EXTRA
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
                    for m in METHODS + SWEEP_EXTRA
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(reps: int, tables: tuple) -> list[dict]:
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
            m: _call(hist, m, null_mask, bad_mask, tables, cache)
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


def run_ramp_sweep(reps: int, tables: tuple) -> list[dict]:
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
            m: _call(hist, m, null_mask, bad_mask, tables, cache)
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


def k_sweep(hists: dict, tables: tuple) -> list[dict]:
    """적응 배수 k 스윕 — EB_X_AC(w_min) · EB_X_AM(P_D) 차단률 · 검출력 %."""
    out = []
    for stat, base in (("wmin", "EB_X_AC"), ("pd", "EB_X_AM")):
        for k in ADAPT_KS:
            rec: dict = dict(stat=stat, method=base, k=float(k), scenarios={})
            for scn in SWEEP_SCENARIOS:
                hist = hists[scn]
                null_mask, bad_mask = OG._masks(scn)
                r = _call(
                    hist,
                    base,
                    null_mask,
                    bad_mask,
                    tables,
                    {},
                    override={"k": float(k)},
                )
                v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
                rec["scenarios"][scn] = float(v)
            out.append(rec)
            print(f"  k sweep {stat} k={k} done", flush=True)
    return out


def _tables(reps: int) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    burst_table = SP22.get_burst_table()
    cond_table = SP24.get_cond_table()
    print("  burst + conditional slope null tables ready", flush=True)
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
    loo_thr = SP28.calibrate_loo_map(cal, n_stable, MAP_TOPS, cond_table)
    print("  EB priors + thresholds + LOO map fitted", flush=True)
    tables = _args(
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
    meta = dict(
        cal=cal,
        n_stable=n_stable,
        ebx=ebx,
        eb20=eb20,
        thr_old=thr_old,
        thr_mean=thr_mean,
        thr_scatter=thr_scatter,
        loo_thr=loo_thr,
        pd_pars=pd_pars,
        tables=tables,
    )
    return meta


def run(reps: int = REPS_DEFAULT, only: set[str] | None = None) -> dict:
    meta = _tables(reps)
    tables = meta["tables"]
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
        adapt_k=ADAPT_K,
        adapt_ks=list(ADAPT_KS),
        adapt_stats=list(ADAPT_STATS),
        burst_modes=list(BURST_MODES),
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
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in meta["thr_old"].items()
        },
        thr_mean={str(k): dict(v) for k, v in meta["thr_mean"].items()},
        thr_scatter={str(k): dict(v) for k, v in meta["thr_scatter"].items()},
        loo_thr={str(k): dict(v) for k, v in meta["loo_thr"].items()},
        ebx_prior={str(k): dict(v) for k, v in meta["ebx"].items()},
        eb20_prior={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in meta["eb20"].items()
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
        parts=sorted(only) if only is not None else ["all"],
    )
    hists: dict | None = None
    if want("scn") or want("diag") or want("ksweep"):
        hists = simulate_scenarios(reps)
        print("  scenarios simulated", flush=True)
    if hists is None and (want("scn") or want("diag") or want("ksweep")):
        hists = simulate_scenarios(reps)
    if want("scn") and hists is not None:
        grid, reliability = run_scenarios(hists, tables)
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(reps, tables)
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(reps, tables)
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(reps, tables)
    if want("diag") and hists is not None:
        rep["adapt_profile"] = adapt_profile(
            hists,
            meta["loo_thr"],
            meta["pd_pars"],
            meta["ebx"],
            meta["thr_old"],
            meta["thr_mean"],
        )
    if want("ksweep") and hists is not None:
        rep["k_sweep"] = k_sweep(hists, tables)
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
    if "adapt_profile" in rep:
        print("\n== 적응 통계 (w_min · P_D · 배수 · 구 가드 sticky) ==")
        for s in SCENARIO_ORDER:
            p = rep["adapt_profile"][s]
            extra = (
                f" · 회귀 w {p['bad_w_l5']:.3f} vs 나머지 {p['other_w_l5']:.3f}"
                if "bad_w_l5" in p
                else ""
            )
            print(
                f"  {s}: wmin 평균 {p['mean_wmin']:.2f} · "
                f"wmin≥0.5 {p['wmin_half_pct']:5.1f}% · "
                f"wmin=1 {p['wmin_full_pct']:5.1f}% · P_D 평균 {p['mean_pd']:.2f} · "
                f"P_D(열람7) {p['pd_last_mean']:.2f} · "
                f"P_D≥0.5 어딘가 {p['pd_half_pct']:5.1f}% · "
                f"mul AC {p['mean_mul_ac']:.2f} · "
                f"AM {p['mean_mul_am']:.2f} · 구가드 {p['old_guard_pct']:5.1f}%" + extra
            )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    ap.add_argument(
        "--only",
        default=None,
        help="부분 실행: 쉼표 구분 scn,drift,burst,ramp,diag,ksweep",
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
