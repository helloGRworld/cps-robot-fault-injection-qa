"""무선 FW QA #27 — 2단 열쇠 · 조건부 평균 z² 경계 지도 · 풀링 yt 를 뺀 드리프트 사후.

무선 FW QA #26 은 지표 산포 트리거(q=0.05, sticky)에서만 풀링 하한을 거는
EB_X_CF 로 α drift 7.24 → 4.65 % 를 만들었지만, 트리거가 G2 의 54.5 % 만 덮어
2.5 % 문턱에는 닿지 못했다. #26 README 가 #27 에 남긴 갈래가 셋이다.

  A. **2단 열쇠 (EB_X_2K)** — 1단은 지표 산포 트리거를 q=0.10 으로 넓히고,
     2단은 평균(z²) 풀링 조건부 기울기 스크린(q=0.05)을 두 번째 열쇠로 건다.
     두 열쇠가 모두 켜진 스트림(열람별 sticky)에만 하한
     ρ̃_j <- max(ρ̃_j, ρ20) 을 건다. 1단이 G2 의 71.9 % 를 덮지만 2단이 다시
     좁혀 55.0 % — 결국 평균 스크린 하나(57.9 %)와 비슷하다. 결과 G2 4.64 % ·
     G1 0.98 % · G3 2.26 % · B1 89.6 % · B4 66.9 % 로 EB_X_CF(4.65 / 89.5 /
     67.4)와 0.5 %p 이내 동률(4/8). 하한을 ρ20+0.001 로 올린 EB_X_2K_M 은
     G2 3.97 % · B1 88.2 % · B4 60.2 %.

  B. **조건부 평균 z² 경계 지도 (EB_X_CM)** — 켜짐/꺼짐 대신, 열람별 안정
     앙상블의 S_mean 중앙값(q50)에서 가중치 0, q95 문턱에서 1 이 되는
     선형 사상 w(S_mean) 으로 하한의 세기를 정한다: ρ̃_j <- max(ρ̃_j, ρ20·w).
     G2 3.37 % · G1 0.87 % · G3 2.14 % · B1 88.0 % · B4 62.5 % — EB_X_CF
     보다 α drift 를 1.3 %p 더 깎으면서 B1 을 88 % 지킨다(4/8). 상단을
     ρ20+0.001 로 올린 EB_X_CM_M 은 G2 2.13 % 로 문턱을 넘지만(5/8) B4 가
     41.5 % 로 무너진다.

  C. **풀링 yt 를 뺀 드리프트 사후 (EB_X_PD)** — #26 EB_X_DR 의 스트림 우도
     u_j = max(log φ_time^(−j) − mt, log φ_cross^(−j) − mc) 에서 12지표
     풀링 시간 분산 yt 를 뺀다. 지표 j 자신의 교차 산포 yc_j(다른 11지표의
     중앙값 주변 z²)만으로 u_j = log yc_j − mc 를 만들고, 안정 정규
     N(mu0, vu0) 대 드리프트 슬랩(드리프트 블록 1,200 스트림 적합)의 결합
     우도비 Σ_j log f_d/f_s 로 스트림 사후 P_D 를 구한 뒤
     ρ̃ = (1 − P_D)ρ_S + P_D ρ_D 로 섞는다. G2 의 P_D≥0.5 가 83.5 %, G1
     4.8 % 로 EB_X_DR(80.7 / 3.3 %)보다 민감해 G2 는 3.08 % 로 내려가지만
     (EB_X_DR 4.30 %), B1 검출이 77.8 %(86.3 %) · B4 59.1 %(64.5 %)로
     함께 빠진다(4/8).

  D. **규칙 (8규칙 × 8기준)**
     OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천 5/8 스탠딩) ·
     EB_X_2K · EB_X_CM · EB_X_PD. 참고 행: EB_X_CF(#26) · EB_X_DR(#26) ·
     EB_X_2K_M · EB_X_CM_M · EB_X_PF(#25) · EB_X_DS_CK(#24) · EB_2S(#20).
     게이트 31/64칸 · 0/8 GREEN (i.i.d. 18/24 · 비정상 13/40). 스탠딩
     EB_X_DS 5/8 유지, 새 규칙 셋은 4/8(참고 EB_X_CM_M 5/8).

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 ×
30,000회, #18~#26 과 같은 시드 20261223+)의 몬테카를로 모의 결과다
(실장비 측정값 아님).

    python3 experiments/wireless/day27/two_stage_key.py \\
        --json reports/wireless-day27/run.json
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

# ── #17~#26 에서 그대로 이어받는 기준 ────────────────────────────────────────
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
CROSS_FLOOR = SP26.SP25.CROSS_FLOOR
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

# ── #27 설정 ────────────────────────────────────────────────────────────────
MIN_LOOK = SP26.MIN_LOOK  # n=40(열람 2)부터 — 구간 3개 이상
MIN_INFO = SP26.MIN_INFO  # 정보 지표 6개 이상
Q_SLOPE = SP26.Q_SLOPE  # 0.05 — #24/#26 평균(z²) 스크린 운영점
Q_GRID = SP26.Q_GRID  # (0.05, 0.10, 0.20)
TRIG_Q = 0.10  # 2단 열쇠 1단 — 산포 트리거 운영점(넓힘)
SCREEN_Q = 0.05  # 2단 열쇠 2단 — 평균(z²) 스크린 운영점
SCREEN_QS = (0.05, 0.10, 0.20)
MAP_TOP_Q = "0.05"  # 경계 지도: w=1 이 되는 상위 문턱(q95)
MAP_TOP_QS = ("0.05", "0.1", "0.2")
SCATTER_Q = SP26.SCATTER_Q  # 0.05 — #26 EB_X_CF 트리거 운영점
SCATTER_QS = SP26.SCATTER_QS
STICKY = True
SWEEP_SCENARIOS = ("G0", "G1", "G2", "G3", "B1", "B2", "B4")

# ── 규칙 표 — 8규칙(주) + 참고 7행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_2K",
    "EB_X_CM",
    "EB_X_PD",
)
EXTRA_METHODS = (
    "EB_X_CF",
    "EB_X_DR",
    "EB_X_2K_M",
    "EB_X_CM_M",
    "EB_X_PF",
    "EB_X_DS_CK",
    "EB_2S",
)
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_DS": "eb_x_ds",
    "EB_X_2K": "eb_x_2k",
    "EB_X_CM": "eb_x_cm",
    "EB_X_PD": "eb_x_pd",
    "EB_X_CF": "eb_x_cf",
    "EB_X_DR": "eb_x_dr",
    "EB_X_2K_M": "eb_x_2k",
    "EB_X_CM_M": "eb_x_cm",
    "EB_X_PF": "eb_x_pf",
    "EB_X_DS_CK": "eb_x_ds_ck",
    "EB_2S": "day20_2s",
}
METHOD_SPEC: dict[str, dict[str, float | str]] = {
    "EB_X_2K": {"trig_q": TRIG_Q, "screen_q": SCREEN_Q, "margin": 0.0},
    "EB_X_2K_M": {"trig_q": TRIG_Q, "screen_q": SCREEN_Q, "margin": DRIFT_MARGIN},
    "EB_X_CM": {"top_q": MAP_TOP_Q, "margin": 0.0},
    "EB_X_CM_M": {"top_q": MAP_TOP_Q, "margin": DRIFT_MARGIN},
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#26 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_2K": "#27 — 2단 열쇠: 산포 트리거 q=0.10 ∧ 평균(z²) 스크린 q=0.05",
    "EB_X_CM": "#27 — 조건부 평균 z² 경계 지도 (q50→q95 선형 가중 × ρ20)",
    "EB_X_PD": "#27 — 풀링 yt 를 뺀 교차 전용 드리프트 사후 (P_D 혼합)",
    "EB_X_CF": "#26 — EB-X + 지표 산포 트리거(q=0.05)에서만 풀링 하한",
    "EB_X_DR": "#26 — 드리프트 인식 EB-X 사전분포 (드리프트 블록만 적합)",
    "EB_X_2K_M": "#27 참고 — 2단 열쇠 + 하한 ρ20+0.001",
    "EB_X_CM_M": "#27 참고 — 경계 지도 + 상단 하한 ρ20+0.001",
    "EB_X_PF": "#25 — EB-X + 무조건 스트림 풀링 하한",
    "EB_X_DS_CK": "#24 — EB-X + 중앙값(z²) 조건부 기울기 스크린 가드",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 평균(z²) 스크린 · 2단 열쇠 ────────────────────────────────────────────
def mean_screen_stat(hist, i: int, cache: dict) -> np.ndarray:
    """S_mean = mean_{m: K≥1} z_m² — cond_stat_arrays 캐시의 [1] (평균)."""
    return SP26.cond_stat_arrays(hist, i, cache)[1]


def mean_screen_flags(
    hist, i: int, q: float, thr_mean: dict, cache: dict
) -> np.ndarray:
    """열람 i 의 평균(z²) 스크린 의심 (reps,) — S_mean > 안정 분위수(1−q).

    #26 `mean_flag_arrays` 와 같은 평균 통계 [1] 을 평균 문턱과 바로 비교한다
    (#26 쪽도 중앙값 [0] 오사용을 정정해 같은 플래그를 낸다).
    """
    key = ("mflag", float(q), i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = mean_screen_stat(hist, i, cache)
            t = float(thr_mean[i][f"thr_{q:g}"])
            cache[key] = np.where(np.isfinite(s), s > t, False)
    return cache[key]


def twostage_flag_arrays(
    hist, i: int, spec: dict, thr_mean: dict, thr_scatter: dict, cache: dict
) -> tuple[np.ndarray, np.ndarray]:
    """2단 열쇠의 두 열쇠(1단 산포 트리거 · 2단 평균 스크린) 플래그 — 열람 i."""
    trig = SP26.scatter_flag_arrays(
        hist, i, float(spec["trig_q"]), thr_scatter, cache
    )
    scr = mean_screen_flags(hist, i, float(spec["screen_q"]), thr_mean, cache)
    return trig, scr


# ── B. 조건부 평균 z² 경계 지도 ──────────────────────────────────────────────
def map_weight_arrays(
    hist, i: int, thr_mean: dict, cache: dict, top_q: str = MAP_TOP_Q
) -> np.ndarray:
    """w_i(S_mean) = clip((S − q50_i)/(thr_{top_q,i} − q50_i), 0, 1)."""
    key = ("mapw", top_q, i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0])
        else:
            s = mean_screen_stat(hist, i, cache)
            lo = float(thr_mean[i]["q50"])
            hi = float(thr_mean[i][f"thr_{top_q}"])
            w = np.where(
                np.isfinite(s), np.clip((s - lo) / max(hi - lo, 1e-9), 0.0, 1.0), 0.0
            )
            cache[key] = w
    return cache[key]


# ── C. 풀링 yt 를 뺀 교차 전용 드리프트 사후 ─────────────────────────────────
def cross_log_excl(hist, i: int) -> np.ndarray:
    """log φ_cross^(−j) — day22 cross_dispersion_excl 과 같은 값(합−최대−최소)."""
    reps = hist[0].shape[0]
    K = hist[i].astype(float)
    n = LOOKS[i]
    srt = np.sort(K, axis=1)
    order = np.argsort(K, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(
        rank, order, np.broadcast_to(np.arange(M_FULL), (reps, M_FULL)).copy(), axis=1
    )
    med_lo = srt[:, (M_FULL - 1) // 2]
    med_hi = srt[:, M_FULL // 2]
    out = np.zeros((reps, M_FULL))
    cols = np.arange(M_FULL)
    for j in range(M_FULL):
        med = np.where(rank[:, j] <= M_FULL // 2 - 1, med_hi, med_lo)
        p = med / n
        ok = (p > 0.0) & (p < 1.0)
        pp = np.where(ok, p, 0.01)
        z2 = (K - n * pp[:, None]) ** 2 / (n * pp[:, None] * (1.0 - pp[:, None]))
        zo = z2[:, cols != j]
        val = (zo.sum(axis=1) - zo.max(axis=1) - zo.min(axis=1)) / (zo.shape[1] - 2)
        out[:, j] = np.maximum(np.where(ok, val, 0.0), CROSS_FLOOR)
    return np.log(out)


def fit_cross_pd(
    cal: list,
    n_stable: int,
    n_drift: int = N_CAL_DRIFT,
    max_iter: int = 300,
) -> dict:
    """교차 전용 드리프트 사후 파라미터 — 열람 i 마다.

    u_c^(−j) = log φ_cross^(−j) − mc (안정 블록 평균 mc).
    안정 분포는 N(mu0, vu0) 정규로 두고, 드리프트 블록(1,200 스트림)에
    (1−π_d)N(mu0,vu0) + π_d N(mu_d, τ_d²+vu0) 를 EM 으로 맞춘다.
    """
    lo = n_stable
    hi = n_stable + n_drift
    pars: dict = {}
    for i in range(1, len(LOOKS)):
        u = cross_log_excl(cal, i)
        mc = float(u[:n_stable].mean())
        v = u - mc
        vs = v[:n_stable].ravel()
        mu0 = float(vs.mean())
        vu0 = float(vs.var())
        vd = v[lo:hi].ravel()
        pi_d = 0.7
        mu_d = float(np.percentile(vd, 80))
        tau_d2 = 0.25
        for _ in range(max_iter):
            lf0 = -0.5 * (vd - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
            lf1 = -0.5 * (vd - mu_d) ** 2 / (tau_d2 + vu0) - 0.5 * math.log(
                tau_d2 + vu0
            )
            a = math.log(max(1.0 - pi_d, 1e-9)) + lf0
            b = math.log(max(pi_d, 1e-9)) + lf1
            r = 1.0 / (1.0 + np.exp(np.clip(a - b, -50.0, 50.0)))
            pi_d = float(r.mean())
            mu_d = float((r * vd).sum() / max(float(r.sum()), 1e-9))
            tau_d2 = float(
                max(
                    1e-4,
                    (r * ((vd - mu_d) ** 2 - vu0)).sum() / max(float(r.sum()), 1e-9),
                )
            )
        pars[i] = dict(
            mc=mc,
            mu0=mu0,
            vu0=vu0,
            pi_d=pi_d,
            mu_d=mu_d,
            tau_d2=tau_d2,
            n_drift=int(n_drift),
            n_samples=int(vd.size),
        )
    return pars


def cross_pd_posterior(
    hist, i: int, pd_pars: dict, rho_s: np.ndarray, prior_d: float = PRIOR_DRIFT
) -> dict:
    """교차 전용 스트림 우도비 → 사후 P_D → 지표별 ρ̃ 혼합."""
    p = pd_pars[i]
    u = cross_log_excl(hist, i) - p["mc"]
    mu0, vu0 = float(p["mu0"]), float(p["vu0"])
    mu_d, tau_d2 = float(p["mu_d"]), float(p["tau_d2"])
    lf0 = -0.5 * (u - mu0) ** 2 / vu0 - 0.5 * math.log(vu0)
    lf1 = -0.5 * (u - mu_d) ** 2 / (tau_d2 + vu0) - 0.5 * math.log(tau_d2 + vu0)
    llr = lf1 - lf0
    lo = math.log(prior_d / (1.0 - prior_d)) + llr.sum(axis=1)
    p_d = 1.0 / (1.0 + np.exp(-np.clip(lo, -50.0, 50.0)))
    w = tau_d2 / (tau_d2 + vu0)
    m = mu_d + w * (u - mu_d)
    s2 = tau_d2 * vu0 / (tau_d2 + vu0)
    ex_d = np.maximum(np.exp(m + 0.5 * s2) - 1.0, 0.0)
    rho_d = np.clip(ex_d / (LOOKS[i] - 1.0), 0.0, RHO_CAP)
    rho = (1.0 - p_d[:, None]) * rho_s + p_d[:, None] * rho_d
    return {"u": u, "P_D": p_d, "rho": rho, "rho_s": rho_s, "rho_d": rho_d}


def pd_arrays(hist, i: int, pd_pars: dict, ebx: dict, cache: dict) -> dict:
    key = ("pdpost", i)
    if key not in cache:
        rho_s = SP26.ebx_arrays(hist, i, ebx, cache)["rho"]
        cache[key] = cross_pd_posterior(hist, i, pd_pars, rho_s)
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
    drift_pars: dict,
    pd_pars: dict,
    cache: dict | None = None,
    override: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    kind = METHOD_KIND[method]
    if kind == "day20_2s":
        out = SG20.evaluate_method(hist, "EB_2S", null_mask, bad_mask, eb20, eb20, {})
        out.setdefault("switch_stream_pct", 0.0)
        out.setdefault("guard_stream_pct", 0.0)
        out.setdefault("drift_guard_stream_pct", 0.0)
        out.setdefault("drift_post_stream_pct", 0.0)
        return out
    spec = dict(METHOD_SPEC.get(method, {}))
    if override:
        spec.update(override)
    if cache is None:
        cache = {}
    return _evaluate(
        hist,
        kind,
        spec,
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
    )


def _evaluate(
    hist,
    kind: str,
    spec: dict,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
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
    sticky = np.zeros(reps, bool)
    tr_sticky = np.zeros(reps, bool)
    sc_sticky = np.zeros(reps, bool)
    w_acc = np.zeros(reps)
    flag_post = np.zeros(reps, bool)
    guard_kinds = ("eb_x_ds", "eb_x_ds_ck")
    map_kinds = ("eb_x_cm",)

    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
        ds = np.zeros(len(alive_idx), dtype=bool)
        if kind == "fixed_obf":
            hi = np.full(ka.shape, _HI_FIXED[i], dtype=np.int32)
        elif kind == "fixed_kd15":
            hi = np.full(ka.shape, _HI_KD15[i], dtype=np.int32)
        elif i == 0:
            hi = np.full(ka.shape, _HI_FIXED[0], dtype=np.int32)
        elif kind == "eb_obf":
            rho20, _ = SP26.eb20_arrays(hist, i, eb20, cache)
            hi = _HI_OBF[SP22.snap_rho(rho20[alive]), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
        else:
            post = SP26.ebx_arrays(hist, i, ebx, cache)
            rho_x = post["rho"][alive]
            rho20, _ = SP26.eb20_arrays(hist, i, eb20, cache)
            r_eb = rho20[alive]
            r_floor = np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)
            if kind == "eb_x_pf":
                rho_x = np.maximum(rho_x, r_eb[:, None])
            elif kind == "eb_x_dr":
                drp = SP26.dr_arrays(hist, i, ebx, drift_pars, cache)
                rho_x = drp["rho"][alive]
                flag_post[alive_idx] = np.maximum(
                    flag_post[alive_idx], drp["P_D"][alive] >= 0.5
                )
            elif kind == "eb_x_pd":
                pp = pd_arrays(hist, i, pd_pars, ebx, cache)
                rho_x = pp["rho"][alive]
                flag_post[alive_idx] = np.maximum(
                    flag_post[alive_idx], pp["P_D"][alive] >= 0.5
                )
            if kind == "eb_x_cf" and i >= MIN_LOOK:
                trig = SP26.scatter_flag_arrays(hist, i, SCATTER_Q, thr_scatter, cache)
                tr_sticky[alive_idx] |= trig[alive]
                ds = tr_sticky[alive_idx]
                rho_x = np.where(ds[:, None], np.maximum(rho_x, r_eb[:, None]), rho_x)
                guarded[alive_idx[ds]] = True
                drift_guarded[alive_idx[ds]] = True
            elif kind == "eb_x_2k" and i >= MIN_LOOK:
                trig, scr = twostage_flag_arrays(
                    hist, i, spec, thr_mean, thr_scatter, cache
                )
                tr_sticky[alive_idx] |= trig[alive]
                sc_sticky[alive_idx] |= scr[alive]
                ds = tr_sticky[alive_idx] & sc_sticky[alive_idx]
                base = r_floor if float(spec.get("margin", 0.0)) > 0.0 else r_eb
                rho_x = np.where(ds[:, None], np.maximum(rho_x, base[:, None]), rho_x)
                guarded[alive_idx[ds]] = True
                drift_guarded[alive_idx[ds]] = True
            if kind in map_kinds and i >= MIN_LOOK:
                w = map_weight_arrays(
                    hist, i, thr_mean, cache, str(spec.get("top_q", MAP_TOP_Q))
                )[alive]
                w_acc[alive_idx] = np.maximum(w_acc[alive_idx], w)
                ww = w_acc[alive_idx]
                base = r_floor if float(spec.get("margin", 0.0)) > 0.0 else r_eb
                rho_x = np.maximum(rho_x, (base * ww)[:, None])
                guarded[alive_idx[ww > 0.0]] = True
                drift_guarded[alive_idx[ww >= 1.0]] = True
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            if kind == "eb_x":
                pass
            else:
                hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                    ka, dtype=np.int32
                )
                bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
                stream_flag = bf.any(axis=1)
                hi = np.where(stream_flag[:, None], hi_full, hi)
                guarded[alive_idx[stream_flag]] = True
                if kind in guard_kinds:
                    raw = guard_flag_arrays(hist, i, kind, thr_old, thr_mean, cache)[
                        alive
                    ]
                    sticky[alive_idx] |= raw
                    ds = sticky[alive_idx]
                    hi_floor = _HI_OBF[SP22.snap_rho(r_floor), i][:, None] + (
                        np.zeros_like(ka, dtype=np.int32)
                    )
                    hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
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
    out: dict = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=0.0,
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(drift_guarded.mean()),
        drift_post_stream_pct=100.0 * float(flag_post.mean()),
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


def guard_flag_arrays(
    hist, i: int, kind: str, thr_old: dict, thr_mean: dict, cache: dict
) -> np.ndarray:
    """가드 스크린 플래그 — 구 q=0.80(#23 EB_X_DS) · 중앙값 조건부(#24 EB_X_DS_CK)."""
    if kind == "eb_x_ds":
        key = ("oldflag", i)
        if key not in cache:
            cache[key] = SP26.SP25.old_flag_arrays(hist, i, thr_old, cache)
        return cache[key]
    key = ("ckflag", i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = SP26.cond_stat_arrays(hist, i, cache)[0]
            t = float(thr_mean[i]["thr_med"])
            cache[key] = np.where(np.isfinite(s), s > t, False)
    return cache[key]


# ── 신뢰도 · 시나리오 ────────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#26 과 같은 식."""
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
    """#18~#26 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
def twostage_profile(hists: dict, thr_mean: dict, thr_scatter: dict) -> dict:
    """2단 열쇠 · 스크린 sticky 커버리지 진단 (열람 2..7 누적)."""
    out = {}
    for scn in hists:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        acc = {k: np.zeros(reps, bool) for k in ("sc05", "sc10", "m05", "m10", "m20")}
        for i in range(MIN_LOOK, len(LOOKS)):
            acc["sc05"] |= SP26.scatter_flag_arrays(hist, i, 0.05, thr_scatter, cache)
            acc["sc10"] |= SP26.scatter_flag_arrays(hist, i, 0.10, thr_scatter, cache)
            for k, q in (("m05", 0.05), ("m10", 0.10), ("m20", 0.20)):
                acc[k] |= mean_screen_flags(hist, i, q, thr_mean, cache)
        rec = {k: 100.0 * float(v.mean()) for k, v in acc.items()}
        rec["k2_1005"] = 100.0 * float((acc["sc10"] & acc["m05"]).mean())
        rec["k2_1010"] = 100.0 * float((acc["sc10"] & acc["m10"]).mean())
        rec["k2_1020"] = 100.0 * float((acc["sc10"] & acc["m20"]).mean())
        out[scn] = rec
        print(f"  two-stage profile {scn} done", flush=True)
    return out


def map_diag(hists: dict, thr_mean: dict) -> dict:
    """조건부 평균 z² 사상 진단 — 최종 가중치 w 의 분포와 S_mean 분위."""
    out = {}
    for scn in hists:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        w_acc = np.zeros(reps)
        s7 = None
        for i in range(MIN_LOOK, len(LOOKS)):
            w = map_weight_arrays(hist, i, thr_mean, cache)
            w_acc = np.maximum(w_acc, w)
            if i == len(LOOKS) - 1:
                s7 = mean_screen_stat(hist, i, cache)
        q = (
            [float(x) for x in np.nanquantile(s7, [0.1, 0.25, 0.5, 0.75, 0.9, 0.95])]
            if s7 is not None
            else []
        )
        out[scn] = dict(
            mean_w=float(w_acc.mean()),
            w_gt0_pct=100.0 * float((w_acc > 0.0).mean()),
            w_full_pct=100.0 * float((w_acc >= 1.0).mean()),
            w_half_pct=100.0 * float((w_acc >= 0.5).mean()),
            s_mean_l7_q=q,
        )
        print(f"  map diag {scn} done", flush=True)
    return out


def pd_diag(hists: dict, pd_pars: dict, ebx: dict, drift_pars: dict) -> dict:
    """교차 전용 사후 P_D 분포 · EB_X_DR 참고값 (열람 5·6·7)."""
    out: dict = {}
    for scn in hists:
        hist = hists[scn]
        rec: dict = {}
        for i in (5, 6, 7):
            rho_s = SP26.ebx_arrays(hist, i, ebx, {})["rho"]
            pp = cross_pd_posterior(hist, i, pd_pars, rho_s)
            p_d = pp["P_D"]
            drp = SP26.drift_posterior(hist, i, ebx, drift_pars)
            p_dr = drp["P_D"]
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                p_d_mean=float(p_d.mean()),
                p_d_med=float(np.median(p_d)),
                p_d_ge50_pct=100.0 * float((p_d >= 0.5).mean()),
                p_d_ge90_pct=100.0 * float((p_d >= 0.9).mean()),
                rho_s_med=float(np.median(pp["rho_s"])),
                rho_d_med=float(np.median(pp["rho_d"])),
                rho_pd_med=float(np.median(pp["rho"])),
                dr_p_d_ge50_pct=100.0 * float((p_dr >= 0.5).mean()),
                dr_p_d_mean=float(p_dr.mean()),
            )
        out[scn] = rec
        print(f"  pd diag {scn} done", flush=True)
    return out


def twostage_q_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
    pd_pars: dict,
) -> list[dict]:
    """2단 열쇠 2단 스크린 문턱 q 별 EB_X_2K — 정상 차단률 · 불량 검출력 %."""
    out = []
    for q in SCREEN_QS:
        rec: dict = dict(q=float(q), scenarios={})
        for scn in SWEEP_SCENARIOS:
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            r = evaluate_method(
                hist,
                "EB_X_2K",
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
                {},
                override={"screen_q": float(q)},
            )
            v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
            rec["scenarios"][scn] = float(v)
        out.append(rec)
        print(f"  two-stage q sweep {q} done", flush=True)
    return out


def map_q_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
    drift_pars: dict,
    pd_pars: dict,
) -> list[dict]:
    """경계 지도 상단 문턱 q_top 별 EB_X_CM — 정상 차단률 · 불량 검출력 %."""
    out = []
    for q in MAP_TOP_QS:
        rec: dict = dict(top_q=str(q), scenarios={})
        for scn in SWEEP_SCENARIOS:
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            r = evaluate_method(
                hist,
                "EB_X_CM",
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
                {},
                override={"top_q": str(q)},
            )
            v = r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"]
            rec["scenarios"][scn] = float(v)
        out.append(rec)
        print(f"  map q sweep {q} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    burst_table: dict,
    thr_old: dict,
    thr_mean: dict,
    thr_scatter: dict,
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
                        post_pct=rec[m]["drift_post_stream_pct"],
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
    cond_table = SP24_get_cond_table()
    print("  burst + conditional slope null tables ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    drift_pars = SP26.fit_drift_prior(cal, n_stable, N_CAL_DRIFT, ebx)
    pd_pars = fit_cross_pd(cal, n_stable, N_CAL_DRIFT)
    thr_old = SP26.SP25.get_old_thresholds(cal)
    thr_mean = SP26.calibrate_mean(cal, n_stable, Q_GRID, cond_table)
    thr_med = SP26.calibrate_median_with_mean(cal, n_stable, Q_GRID, cond_table)
    for i in range(MIN_LOOK, len(LOOKS)):
        thr_mean[i].update(thr_med[i])
    thr_scatter = SP26.calibrate_scatter(cal, n_stable, SCATTER_QS, cond_table)
    print("  EB priors + drift slabs + thresholds fitted", flush=True)

    grid, reliability = run_scenarios(
        hists,
        eb20,
        ebx,
        burst_table,
        thr_old,
        thr_mean,
        thr_scatter,
        drift_pars,
        pd_pars,
    )
    drift = run_drift_sweep(
        reps, eb20, ebx, burst_table, thr_old, thr_mean, thr_scatter,
        drift_pars, pd_pars,
    )
    burst = run_burst_sweep(
        reps, eb20, ebx, burst_table, thr_old, thr_mean, thr_scatter,
        drift_pars, pd_pars,
    )
    ramp = run_ramp_sweep(
        reps, eb20, ebx, burst_table, thr_old, thr_mean, thr_scatter,
        drift_pars, pd_pars,
    )
    prof = twostage_profile(hists, thr_mean, thr_scatter)
    mdiag = map_diag(hists, thr_mean)
    pdiag = pd_diag(hists, pd_pars, ebx, drift_pars)
    tsq = twostage_q_sweep(
        hists, eb20, ebx, burst_table, thr_old, thr_mean, thr_scatter,
        drift_pars, pd_pars,
    )
    mq = map_q_sweep(
        hists, eb20, ebx, burst_table, thr_old, thr_mean, thr_scatter,
        drift_pars, pd_pars,
    )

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
        screen_q2=Q_SLOPE,
        q_grid=list(Q_GRID),
        trig_q=TRIG_Q,
        screen_q=SCREEN_Q,
        screen_qs=list(SCREEN_QS),
        map_top_q=MAP_TOP_Q,
        map_top_qs=list(MAP_TOP_QS),
        scatter_q=SCATTER_Q,
        scatter_qs=list(SCATTER_QS),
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
        drift_prior={str(k): dict(v) for k, v in drift_pars.items()},
        pd_prior={str(k): dict(v) for k, v in pd_pars.items()},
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
        twostage_profile=prof,
        map_diag=mdiag,
        pd_diag=pdiag,
        twostage_q_sweep=tsq,
        map_q_sweep=mq,
        env=env,
    )


def SP24_get_cond_table() -> dict:
    """#24 조건부 다항 표 (캐시 공유)."""
    return SP26.SP24.get_cond_table()


def _summary(rep: dict) -> None:
    print("\n== 9개 시나리오 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:12]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확 {r['accuracy']:4.1f}% · PPV {r['ppv']:4.1f}% · "
            f"절감 {r['savings']:4.1f}%"
        )
    print("\n== 2단 열쇠 · 스크린 sticky (열람 2..7) ==")
    for s in SCENARIO_ORDER:
        p = rep["twostage_profile"][s]
        print(
            f"  {s}: scatter q=0.10 {p['sc10']:5.1f} · mean q=0.05 {p['m05']:5.1f} · "
            f"두 열쇠 {p['k2_1005']:5.1f} · mean q=0.20 {p['m20']:5.1f}"
        )
    print("\n== 경계 지도 w 분포 ==")
    for s in SCENARIO_ORDER:
        d = rep["map_diag"][s]
        print(
            f"  {s}: 평균 w {d['mean_w']:.2f} · w>0 {d['w_gt0_pct']:5.1f}% · "
            f"w=1 {d['w_full_pct']:5.1f}%"
        )
    print("\n== 교차 전용 사후 P_D (열람 7) ==")
    for s in ("G0", "G1", "G2", "G3", "B1", "B4"):
        d = rep["pd_diag"][s]["7"]
        print(
            f"  {s} look 7: P_D≥0.5 {d['p_d_ge50_pct']:5.1f}% (EB_X_DR "
            f"{d['dr_p_d_ge50_pct']:5.1f}%) · rho_s {d['rho_s_med']:.4f} → "
            f"rho_pd {d['rho_pd_med']:.4f}"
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
