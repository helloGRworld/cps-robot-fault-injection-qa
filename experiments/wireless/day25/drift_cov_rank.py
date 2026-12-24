"""무선 FW QA #25 — EB-X 경계의 드리프트 공분산 보완과 조건부 순위·런 통계 드리프트 스크린.

무선 FW QA #24 는 기울기 대비(Cochran–Armitage)를 기저율 K 에 조건부로 표준화한 스크린
(S_cond = median_m z_m²)을 만들어 기저율에 따른 오탐률 흔들림을 고쳤지만, ① q=0.05 에서 G2
드리프트 커버리지가 48 % 로 떨어져 α drift 4.17 % 였고(구 스크린 EB_X_DS 는 2.5 % 로 5/8),
② EB-X 경계 자체가 드리프트에서 1/12 얇아지는 몫은 그대로 남았다. 이 편은 그 두 숙제를
직접 잰다.

  A. **EB-X 경계의 드리프트 공분산 보완**
     #22 의 EB-X 는 후보 지표 j 를 시점 간 분산(φ_time)과 교차 산포(φ_cross^(−j))에서 빼고
     ρ̃_j 를 만든다. 드리프트가 들어오면 12지표의 ρ̃_j 가 흩어지고, 경계는 그중 **가장
     얇은 지표(약한 고리)**에서 먼저 뚫린다 — 그래서 같은 스트림·같은 look 에서도 EB_OBF
     보다 α drift 가 크다(7.2 vs 2.9 %). 이 모듈은 두 가지 보완을 구현하고 잰다.
       · **시점 공분산(AR(1)) 적분 보정** — 구간 잔차의 인접 곱(lag-1 자기공분산)을 11지표
         평균으로 추정해 누적 분산 팽창으로 적분한다. 실측: Pearson 잔차의 수준 공분산은
         p̂ 가 스트림 합계 K 를 먹는 탓에 기대보다 10분의 1 수준이라, 이 보완만으로는 경계가
         거의 안 움직인다(lag_cov_diag).
       · **스트림 풀링 하한(EB_X_PF)** — 후보 하나의 ρ̃_j 가 스트림 전체 EB 증거 ρ20 보다
         낮아지지 않게 한다: ρ̃_j ← max(ρ̃_j, ρ20). 남겨 둔 11/12 대신 12지표 전체의
         증거(EB_OBF 의 스트림 단위 ρ20)를 하한으로 되돌리는 셈이다. G2 look 7 차단률
         6.05 → 2.52 %, G3 5.05 → 2.13 %(6,000회 파일럿)로 α 가 잡히지만, B1 검출 90.5 →
         82.6 %·B4 69.8 → 60.6 % 로 #22 가 EB-X 로 얻은 단일 지표 이득을 일부 되돌려 준다.

  B. **조건부 순위·런 통계 드리프트 스크린**
     기울기 대비 대신 두 통계를 기저율 K 조건부 다항 표로 표준화한다((look, K) 표
     4,000회, seed 20261225, K≤90, K>90 은 정규 근사).
       · **순위** — 구간 순서 j 와 다항 표준화 잔차 r_j 의 Spearman 상관(중간순위), 상측 mid-p.
       · **런** — 잔차 부호열(≥0 / <0)의 연속 런 수 R, 하측 mid-p.
       · S_rank = median_{K≥1} z², S_run = median z², S_rr = max(S_rank, S_run).
     기저율 무관성(baseline_sweep_rr)은 기울기 조건부 스크린과 같은 수준으로 평평하고,
     버스트(G3)를 드리프트로 잘못 읽지 않는다(기울기 73.8 % → 순위 16.4 %·런 25.4 %).
     그러나 **G2/G1 판별력은 기울기 대비가 더 낫다** — 같은 문턱 q=0.05 에서 G2 sticky
     31 %(기울기) vs 20 %(런) vs 18 %(순위)·18 %(max), G1 20 % 기준 승수 1.55 vs 1.20·1.08.
     AR(1) 드리프트는 완만한 선형 추세라 선형 대비가 국소 최강 검정이기 때문이다.

  C. **규칙 (8규칙 × 8기준)**
     OBF · KD15 · EB_OBF · EB_X · EB_X_DS(#23 추천) · EB_X_DS_CK(#24) · **EB_X_PF**(풀링
     하한, 공분산 보완) · **EB_X_DC_RR**(순위·런 스크린이 의심하는 스트림에만 풀링 하한 —
     두 갈래의 결합). 참고 행: EB_X_PF_CK(풀링 하한 + #24 조건부 기울기 가드), EB_X_DC_SL
     (기울기 스크린 게이트 풀링 하한), EB_X_DS_CK_Q18, EB_2S.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회, #18~#24 와
같은 시드 20261223+)과 조건부 다항 표의 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day25/drift_cov_rank.py \\\\
        --json reports/wireless-day25/run.json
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
from experiments.wireless.day21 import spending_gate as SP21
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day23 import drift_guard as D23
from experiments.wireless.day24 import drift_screen_v2 as SP24

# ── #17~#24 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP24.RUN_S
THETA_OK = SP24.THETA_OK
THETA = SP24.THETA
ALPHA_SIDE = SP24.ALPHA_SIDE
LOOKS = SP24.LOOKS  # 10·20·40·80·120·189·380·765
N_MAX = SP24.N_MAX
M_FULL = SP24.M_FULL  # 지표 12개
INTERVALS = SP24.INTERVALS  # (10,10,20,40,40,69,191,385)
LEVEL = SP24.LEVEL
REPS_DEFAULT = SP24.REPS_DEFAULT  # 30,000
SEED_BASE = SP24.SEED_BASE  # 20261223
RHO_FINE = SP24.RHO_FINE
RHO_CAP = SP24.RHO_CAP
CROSS_TRIM = SP24.CROSS_TRIM
CROSS_FLOOR = SP24.CROSS_FLOOR
ADAPT_START = SP24.ADAPT_START
ADAPT_START_LATE = SP24.ADAPT_START_LATE
ADAPT_EARLY_CURVE = SP24.ADAPT_EARLY_CURVE
ADAPT_CP_LO = SP24.ADAPT_CP_LO
ADAPT_P1_LO = SP24.ADAPT_P1_LO
BURST_ALPHA = SP24.BURST_ALPHA
BURST_ROUNDS = SP24.BURST_ROUNDS
BURST_SEED = SP24.BURST_SEED
SCENARIOS = SP24.SCENARIOS
SCENARIO_ORDER = SP24.SCENARIO_ORDER
GOOD_SCENARIOS = SP24.GOOD_SCENARIOS
BAD_SCENARIOS = SP24.BAD_SCENARIOS
DRIFT_SIGMAS = SP24.DRIFT_SIGMAS
DRIFT_PHI = SP24.DRIFT_PHI
BURST_RATES = SP24.BURST_RATES
BURST_LEN = SP24.BURST_LEN
BURST_P = SP24.BURST_P
BURST_BASE = SP24.BURST_BASE
RAMP_ENDS = SP24.RAMP_ENDS
_HI_OBF = SP24._HI_OBF
_HI_FIXED = SP24._HI_FIXED
_HI_KD15 = SP24._HI_KD15

# ── #25 설정 ────────────────────────────────────────────────────────────────
MIN_LOOK = 2  # n=40(열람 2)부터 — 구간 3개 이상
MIN_INFO = 6  # K≥1 지표가 이만큼은 있어야 중앙값
RR_K_MAX = 90  # (열람, K) 순위·런 표 상한
RR_ROUNDS = 4000
RR_SEED = 20261225
Q_SLOPE = SP24.SCREEN_Q2  # 0.05 — #24 조건부 기울기 스크린 운영점
Q_RR = 0.05  # 순위·런 스크린 운영점
Q_GRID = (0.05, 0.10, 0.20)
Q_ALT = 0.18  # 참고 행 EB_X_DS_CK_Q18
DRIFT_MARGIN = SP24.DRIFT_MARGIN  # 0.001
FAST_K = 60  # 정규 근사로 넘기는 K (표 상한)
STICKY = True
BASELINES = SP24.BASELINES
BASELINE_REPS = SP24.BASELINE_REPS
BASELINE_SEED = SP24.BASELINE_SEED

# ── 규칙 표 — 8규칙(주) + 참고 4행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_DS_CK",
    "EB_X_PF",
    "EB_X_DC_RR",
)
EXTRA_METHODS = ("EB_X_PF_CK", "EB_X_DC_SL", "EB_X_DS_CK_Q18", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_DS": "eb_x_ds",
    "EB_X_DS_CK": "eb_x_ds_ck",
    "EB_X_PF": "eb_x_pf",
    "EB_X_DC_RR": "eb_x_dc_rr",
    "EB_X_PF_CK": "eb_x_pf_ck",
    "EB_X_DC_SL": "eb_x_dc_sl",
    "EB_X_DS_CK_Q18": "eb_x_ds_ck18",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#24 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (기준선 5/8)",
    "EB_X_DS_CK": "#24 — EB-X + 조건부 기울기 스크린(q=0.05) 가드",
    "EB_X_PF": "#25 — EB-X + 스트림 풀링 하한 ρ̃_j ← max(ρ̃_j, ρ20) (드리프트 공분산 보완)",
    "EB_X_DC_RR": "#25 후보 — 순위·런 스크린이 의심하는 스트림에만 풀링 하한",
    "EB_X_PF_CK": "#25 참고 — 풀링 하한 + #24 조건부 기울기 가드",
    "EB_X_DC_SL": "#25 참고 — 조건부 기울기 스크린 게이트 풀링 하한",
    "EB_X_DS_CK_Q18": "#24 참고 — 조건부 기울기 가드, 운영점 q=0.18",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── 조건부 순위(Spearman)·런 통계 ──────────────────────────────────────────
def residuals_mult(hist, i: int) -> np.ndarray:
    """(reps, M, nint) 다항 표준화 잔차 r_j = (k_j − K q_j) / sqrt(K q_j (1−q_j))."""
    n = LOOKS[i]
    K = hist[i].astype(float)
    q = np.array(INTERVALS[: i + 1], dtype=float) / n
    incs = OG.interval_counts(hist, i)
    k = np.stack([x.astype(float) for x in incs], axis=-1)
    den = np.sqrt(K[:, :, None] * q[None, None, :] * (1.0 - q[None, None, :]))
    return (k - K[:, :, None] * q[None, None, :]) / np.maximum(den, 1e-12)


def _ranks_rows(R: np.ndarray) -> np.ndarray:
    """(N, nint) 행별 중간순위(1..nint) — 열별 비교 루프(3차원 배열 회피)."""
    N, nint = R.shape
    lt = np.zeros((N, nint), dtype=float)
    eq = np.zeros((N, nint), dtype=float)
    for l in range(nint):
        col = R[:, l : l + 1]
        lt += col < R
        eq += col == R
    return lt + 0.5 * (eq - 1.0) + 1.0


def _spearman_rows(R: np.ndarray) -> np.ndarray:
    """행별 구간 순서(0..nint−1)와 잔차의 Spearman 상관 (중간순위, ties 보정)."""
    N, nint = R.shape
    rk = _ranks_rows(R)
    x = np.arange(nint, dtype=float)
    xc = x - x.mean()
    rkc = rk - rk.mean(axis=1, keepdims=True)
    num = (rkc * xc[None, :]).sum(axis=1)
    den = np.sqrt((rkc**2).sum(axis=1) * (xc**2).sum())
    return np.where(den > 0, num / np.maximum(den, 1e-12), 0.0)


def _runs_rows(R: np.ndarray) -> np.ndarray:
    """행별 잔차 부호열(≥0 / <0)의 연속 런 수 R (1..nint)."""
    s = R >= 0
    return 1 + (s[:, 1:] != s[:, :-1]).sum(axis=1)


def rr_null_table(
    rounds: int = RR_ROUNDS, seed: int = RR_SEED, k_max: int = RR_K_MAX
) -> dict:
    """(열람 i, K) 조건부 다항 영가설 아래 Spearman 상관·런 수의 정렬된 표.

    상수 기저율 영가설에서 K 를 고정하면 구간 분할은 Multinomial(K; d_j/n) 이다.
    """
    rng = np.random.default_rng(seed)
    table: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        n = LOOKS[i]
        q = np.array(INTERVALS[: i + 1], dtype=float) / n
        nint = i + 1
        tab: dict = {}
        for K in range(1, k_max + 1):
            draws = rng.multinomial(K, q, size=rounds).astype(float)
            den = np.sqrt(K * q[None, :] * (1.0 - q[None, :]))
            R = (draws - K * q[None, :]) / den
            tab[K] = dict(
                rank=np.sort(_spearman_rows(R)),
                runs=np.sort(_runs_rows(R).astype(float)),
            )
        table[i] = dict(
            tab=tab, n=int(n), nint=int(nint), rounds=int(rounds), k_max=int(k_max)
        )
    return table


_RR_CACHE: dict = {}


def get_rr_table() -> dict:
    if "table" not in _RR_CACHE:
        _RR_CACHE["table"] = rr_null_table()
    return _RR_CACHE["table"]


def rr_screen_stats(
    hist, i: int, table: dict | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """(S_rank, S_run) — median_{K≥1} z², 정보 지표 MIN_INFO 미만이면 NaN."""
    table = table if table is not None else get_rr_table()
    reps = hist[0].shape[0]
    if i < MIN_LOOK:
        z = np.full(reps, np.nan)
        return z, z.copy()
    K = hist[i]
    R = residuals_mult(hist, i)
    rho_s = _spearman_rows(R.reshape(-1, R.shape[-1])).reshape(reps, M_FULL)
    runs = _runs_rows(R.reshape(-1, R.shape[-1])).astype(float).reshape(reps, M_FULL)
    tab = table[i]["tab"]
    z_rank = np.zeros((reps, M_FULL))
    z_run = np.zeros((reps, M_FULL))
    for kk in np.unique(K):
        if kk <= 0:
            continue
        m = K == kk
        ki = int(kk)
        if ki in tab:
            arr = tab[ki]["rank"]
            L = len(arr)
            rr = rho_s[m]
            il = np.searchsorted(arr, rr - 1e-12, "left")
            ir = np.searchsorted(arr, rr + 1e-12, "right")
            p = ((L - ir) + 0.5 * (ir - il) + 0.5) / (L + 1.0)  # 상측 mid-p
            z_rank[m] = SP24.norm_ppf(1.0 - np.clip(p, 1e-4, 1.0 - 1e-9))
            arr = tab[ki]["runs"]
            L = len(arr)
            ro = runs[m]
            il = np.searchsorted(arr, ro - 1e-12, "left")
            ir = np.searchsorted(arr, ro + 1e-12, "right")
            p = (il + 0.5 * (ir - il) + 0.5) / (L + 1.0)  # 하측 mid-p
            z_run[m] = SP24.norm_ppf(1.0 - np.clip(p, 1e-4, 1.0 - 1e-9))
        else:  # K > 표 상한 — 정규 근사
            z_rank[m] = rho_s[m] * math.sqrt(i)
            z_run[m] = np.zeros(int(m.sum()))
    info = K > 0
    cnt = info.sum(axis=1)
    s_rank = np.full(reps, np.nan)
    s_run = np.full(reps, np.nan)
    ok = cnt >= MIN_INFO
    if ok.any():
        s_rank[ok] = np.nanmedian(np.where(info[ok], z_rank[ok] ** 2, np.nan), axis=1)
        s_run[ok] = np.nanmedian(np.where(info[ok], z_run[ok] ** 2, np.nan), axis=1)
    return s_rank, s_run


def calibrate_rr(
    cal: list, n_stable: int, qs=Q_GRID, table: dict | None = None
) -> dict:
    """안정(θ=2 %) 앙상블에서 열람별 경험적 분위수 (1−q) — 순위·런·max 세 통계."""
    table = table if table is not None else get_rr_table()
    out: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        sr, su = rr_screen_stats(cal, i, table)
        fr = sr[:n_stable]
        fu = su[:n_stable]
        fm = np.maximum(fr, fu)
        out[i] = dict(n=int(LOOKS[i]), n_stable=int(n_stable))
        for q in qs:
            out[i]["rank_{}".format(q)] = float(np.nanquantile(fr, 1.0 - q))
            out[i]["run_{}".format(q)] = float(np.nanquantile(fu, 1.0 - q))
            out[i]["max_{}".format(q)] = float(np.nanquantile(fm, 1.0 - q))
        out[i]["rank_q50"] = float(np.nanmedian(fr))
        out[i]["run_q50"] = float(np.nanmedian(fu))
        out[i]["max_q50"] = float(np.nanmedian(fm))
    return out


def rr_flags(
    hist,
    i: int,
    thr_rr: dict,
    channel: str = "max",
    q: float = Q_RR,
    table: dict | None = None,
) -> np.ndarray:
    """열람 i 의 스트림별 의심 (reps,) — NaN 은 의심 아님."""
    if i < MIN_LOOK:
        return np.zeros(hist[0].shape[0], dtype=bool)
    sr, su = rr_screen_stats(hist, i, table)
    if channel == "rank":
        val, key = sr, "rank_{}".format(q)
    elif channel == "run":
        val, key = su, "run_{}".format(q)
    else:
        val, key = np.maximum(sr, su), "max_{}".format(q)
    t = float(thr_rr[i][key])
    return np.where(np.isfinite(val), val > t, False)


# ── 드리프트 공분산 진단 ─────────────────────────────────────────────────────
def lag_cov_diag(hist, i: int) -> dict:
    """구간 Pearson 잔차의 lag-1 자기공분산과 AR(1) 누적 팽창 적분.

    측정값: ê_m = mean_j r² − 1, ĉ_m = mean_j r_j r_{j+1} (지표별 → 12지표 평균),
    r̂ = clip(ĉ/ê, 0, 0.95), K_acf = (2/n) Σ_{a<b} sqrt(d_a d_b) r̂^{b−a}.
    반환: 중앙값·평균과 'EB-X 초과분 대비 적분 배율'(1+K_acf)의 분포.
    """
    reps = hist[0].shape[0]
    n = LOOKS[i]
    K = hist[i].astype(float)
    p = (K + 0.5) / (n + 1.0)
    incs = OG.interval_counts(hist, i)
    k = np.stack([x.astype(float) for x in incs], axis=-1)
    d = np.array(INTERVALS[: i + 1], dtype=float)
    nint = i + 1
    den = np.sqrt(d[None, None, :] * p[:, :, None] * (1.0 - p[:, :, None]))
    r = (k - d[None, None, :] * p[:, :, None]) / den
    ex = (r**2).mean(axis=-1) - 1.0
    lag = (r[..., :-1] * r[..., 1:]).mean(axis=-1) if nint > 1 else np.zeros_like(ex)
    e_mean = ex.mean(axis=1)
    c_mean = lag.mean(axis=1)
    e_plus = np.maximum(e_mean, 0.0)
    ratio = np.where(
        e_plus > 1e-4, np.clip(c_mean / np.maximum(e_plus, 1e-4), 0.0, 0.95), 0.0
    )
    sq = np.sqrt(np.outer(d, d))
    dist = np.abs(np.arange(nint)[:, None] - np.arange(nint)[None, :])
    k_acf = np.zeros(reps)
    for kk in range(1, nint):
        w = float((sq * (dist == kk)).sum())
        k_acf += w * (ratio**kk)
    k_acf = 2.0 * k_acf * e_plus / n
    return dict(
        e_mean=float(np.mean(e_mean)),
        c_mean=float(np.mean(c_mean)),
        e_med=float(np.median(e_mean)),
        c_med=float(np.median(c_mean)),
        k_acf_med=float(np.median(k_acf)),
        k_acf_q90=float(np.quantile(k_acf, 0.90)),
        corr_ratio_med=float(np.median(ratio)),
    )


def weak_link_diag(hist, i: int, ebx: dict) -> dict:
    """EB-X 경계가 뚫리는 자리 — 차단 스트림의 '뚫은 지표' ρ̃ 와 스트림 최대 ρ̃."""
    K = hist[i]
    post = SP22.eb_posterior_x(hist, i, ebx)
    rho = post["rho"]
    hi = _HI_OBF[SP22.snap_rho(rho), i]
    rej = K >= hi
    anyr = rej.any(axis=1)
    out = dict(block_pct=100.0 * float(anyr.mean()), n_block=int(anyr.sum()))
    if anyr.any():
        row = np.arange(int(anyr.sum()))
        jcross = np.argmax(rej[anyr], axis=1)
        r_cross = rho[anyr][row, jcross]
        hi_cross = hi[anyr][row, jcross]
        out.update(
            rho_cross_med=float(np.median(r_cross)),
            rho_cross_q75=float(np.quantile(r_cross, 0.75)),
            hi_cross_med=float(np.median(hi_cross)),
            rho_max_med=float(np.median(rho.max(axis=1))),
            rho_stream_med=float(np.median(rho)),
        )
    return out


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    table: dict | None = None,
    thr_old: dict | None = None,
    thr_cond: dict | None = None,
    thr_rr: dict | None = None,
    rr_table: dict | None = None,
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    kind = METHOD_KIND[method]
    if kind == "day20_2s":
        out = SG20.evaluate_method(hist, "EB_2S", null_mask, bad_mask, eb20, eb20, {})
        out.setdefault("switch_stream_pct", 0.0)
        out.setdefault("guard_stream_pct", 0.0)
        out.setdefault("drift_guard_stream_pct", 0.0)
        return out
    if table is None:
        table = SP22.get_burst_table()
    if thr_old is None:
        thr_old = get_old_thresholds()
    if thr_cond is None:
        thr_cond = get_cond_thresholds()
    if thr_rr is None:
        thr_rr = get_rr_thresholds()
    if rr_table is None:
        rr_table = get_rr_table()
    if cache is None:
        cache = {}
    return _evaluate(
        hist,
        kind,
        null_mask,
        bad_mask,
        eb20,
        ebx,
        table,
        thr_old,
        thr_cond,
        thr_rr,
        rr_table,
        cache,
    )


def _evaluate(
    hist,
    kind: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict | None,
    ebx: dict | None,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    cache: dict,
) -> dict:
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, np.int32)
    Vc = np.zeros(reps, np.int32)
    Bc = np.zeros(reps, np.int32)
    switched = np.zeros(reps, bool)
    guarded = np.zeros(reps, bool)
    drift_guarded = np.zeros(reps, bool)
    sticky = np.zeros(reps, bool)
    rr_sticky = np.zeros(reps, bool)
    old_kinds = ("eb_x_ds",)
    cond_kinds = ("eb_x_ds_ck", "eb_x_ds_ck18", "eb_x_pf_ck")
    rr_kinds = ("eb_x_dc_rr",)
    pf_kinds = ("eb_x_pf", "eb_x_pf_ck")

    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        Ka = hist[i][alive]
        alive_idx = np.flatnonzero(alive)
        ds = np.zeros(len(alive_idx), dtype=bool)
        if kind == "fixed_obf":
            hi = np.full(Ka.shape, _HI_FIXED[i], dtype=np.int32)
        elif kind == "fixed_kd15":
            hi = np.full(Ka.shape, _HI_KD15[i], dtype=np.int32)
        elif i == 0:
            hi = np.full(Ka.shape, _HI_FIXED[0], dtype=np.int32)
        elif kind == "eb_obf":
            rho20, _ = eb20_arrays(hist, i, eb20, cache)
            hi = _HI_OBF[SP22.snap_rho(rho20[alive]), i][:, None] + np.zeros_like(
                Ka, dtype=np.int32
            )
        else:
            post = ebx_arrays(hist, i, ebx, cache)
            rho_x = post["rho"][alive]
            P1_x = post["P1"][alive]
            rho20, _ = eb20_arrays(hist, i, eb20, cache)
            r_eb = rho20[alive]
            if kind in pf_kinds:
                # 드리프트 공분산 보완 — 스트림 풀링 하한
                rho_x = np.maximum(rho_x, r_eb[:, None])
            if kind in rr_kinds and i >= MIN_LOOK:
                raw = rr_flag_arrays(hist, i, "max", Q_RR, thr_rr, rr_table, cache)[
                    alive
                ]
                if STICKY:
                    rr_sticky[alive_idx] |= raw
                    ds = rr_sticky[alive_idx]
                else:
                    ds = raw
                rho_x = np.where(ds[:, None], np.maximum(rho_x, r_eb[:, None]), rho_x)
                guarded[alive_idx[ds]] = True
                drift_guarded[alive_idx[ds]] = True
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            if kind == "eb_x":
                pass
            else:
                hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                    Ka, dtype=np.int32
                )
                bf = burst_arrays(hist, i, table, cache)[alive]
                stream_flag = bf.any(axis=1)
                hi = np.where(stream_flag[:, None], hi_full, hi)
                guarded[alive_idx[stream_flag]] = True
                if kind in old_kinds or kind in cond_kinds:
                    if kind in old_kinds:
                        raw = old_flag_arrays(hist, i, thr_old, cache)[alive]
                    elif kind == "eb_x_ds_ck18":
                        raw = cond_flag_arrays(hist, i, Q_ALT, thr_cond, cache)[alive]
                    else:
                        raw = cond_flag_arrays(hist, i, Q_SLOPE, thr_cond, cache)[alive]
                    if STICKY:
                        sticky[alive_idx] |= raw
                        ds = sticky[alive_idx]
                    else:
                        ds = raw
                    r_floor = np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)
                    hi_floor = _HI_OBF[SP22.snap_rho(r_floor), i][
                        :, None
                    ] + np.zeros_like(Ka, dtype=np.int32)
                    hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
                if kind == "eb_x_dc_sl" and i >= MIN_LOOK:
                    raw = cond_flag_arrays(hist, i, Q_SLOPE, thr_cond, cache)[alive]
                    if STICKY:
                        sticky[alive_idx] |= raw
                        ds = sticky[alive_idx]
                    else:
                        ds = raw
                    hi_floor = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                        Ka, dtype=np.int32
                    )
                    hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
        rej = Ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = alive_idx[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            runs[sel] = n
            Rc[sel] = rj.sum(axis=1)
            Vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)

    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_block=100.0 * float(stopped.mean()),
        switch_stream_pct=100.0 * float(switched.mean()),
        guard_stream_pct=100.0 * float(guarded.mean()),
        drift_guard_stream_pct=100.0 * float(drift_guarded.mean()),
        fwer=100.0 * float((Vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((Bc > 0).mean())
        out["miss_pct"] = 100.0 - out["power_any"]
        out["wrong_reason"] = 100.0 * float((stopped & (Bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((Vc > 0).mean())
    else:
        out["power_any"] = None
        out["miss_pct"] = None
        out["wrong_reason"] = None
        out["false_disc_rate"] = None
    return out


def eb20_arrays(hist, i: int, eb20: dict, cache: dict) -> tuple[np.ndarray, np.ndarray]:
    key = ("eb20", i)
    if key not in cache:
        post = SG20.eb_posterior(hist, i, eb20)
        cache[key] = (post["rho"], post["P1"])
    return cache[key]


def ebx_arrays(hist, i: int, ebx: dict, cache: dict) -> dict:
    key = ("ebx", i)
    if key not in cache:
        cache[key] = SP22.eb_posterior_x(hist, i, ebx)
    return cache[key]


def burst_arrays(hist, i: int, table: dict, cache: dict) -> np.ndarray:
    key = ("burst", i)
    if key not in cache:
        cache[key] = SP22.burst_flags(hist, i, table)[0]
    return cache[key]


def old_flag_arrays(hist, i: int, thr_old: dict, cache: dict) -> np.ndarray:
    key = ("oldflag", i)
    if key not in cache:
        cache[key] = D23.drift_screen_flags(hist, i, thr_old, "slope")
    return cache[key]


def cond_flag_arrays(hist, i: int, q: float, thr_cond: dict, cache: dict) -> np.ndarray:
    key = ("condflag", q, i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = SP24.cond_screen_stat(hist, i)
            t = thr_cond[i]
            if isinstance(t, dict):
                t = t["thr"] if q == Q_SLOPE else t["thr_{}".format(q)]
            cache[key] = np.where(np.isfinite(s), s > float(t), False)
    return cache[key]


def rr_flag_arrays(
    hist, i: int, channel: str, q: float, thr_rr: dict, rr_table: dict, cache: dict
) -> np.ndarray:
    key = ("rrflag", channel, q, i)
    if key not in cache:
        if i < MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            sr, su = rr_stat_arrays(hist, i, rr_table, cache)
            if channel == "rank":
                val, kkey = sr, "rank_{}".format(q)
            elif channel == "run":
                val, kkey = su, "run_{}".format(q)
            else:
                val, kkey = np.maximum(sr, su), "max_{}".format(q)
            t = float(thr_rr[i][kkey])
            cache[key] = np.where(np.isfinite(val), val > t, False)
    return cache[key]


def rr_stat_arrays(hist, i: int, rr_table: dict, cache: dict):
    key = ("rrstat", i)
    if key not in cache:
        cache[key] = rr_screen_stats(hist, i, rr_table)
    return cache[key]


_THR_CACHE: dict = {}


def get_old_thresholds(cal: list | None = None) -> dict:
    if "old" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["old"] = D23.calibrate_drift_screen(cal, n_stable, SP24.OLD_SCREEN_Q)
    return _THR_CACHE["old"]


def get_cond_thresholds(cal: list | None = None) -> dict:
    if "cond" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["cond"] = SP24.calibrate_q_grid(cal, n_stable, SP24.Q_SWEEP)
    return _THR_CACHE["cond"]


def get_rr_thresholds(cal: list | None = None) -> dict:
    if "rr" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["rr"] = calibrate_rr(cal, n_stable, Q_GRID, get_rr_table())
    return _THR_CACHE["rr"]


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#24 와 같은 식."""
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


# ── 시나리오·스윕 ────────────────────────────────────────────────────────────
def simulate_scenarios(reps: int) -> dict:
    """#18~#24 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(
    reps: int,
    hists: dict,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    rr_cache: dict | None = None,
):
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        if rr_cache is not None:
            for i, st in rr_cache[scn].items():
                cache[("rrstat", i)] = st
        res = {
            m: evaluate_method(
                hist,
                m,
                null_mask,
                bad_mask,
                eb20,
                ebx,
                table,
                thr_old,
                thr_cond,
                thr_rr,
                rr_table,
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


def screen_profile(
    hists: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    rr_cache: dict | None = None,
) -> dict:
    """시나리오별 스크린 진단 — 열람 2..7: 기울기 조건부·순위·런·max 의 의심률과 sticky."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        rec = {}
        acc_sl = np.zeros(hist[0].shape[0], bool)
        acc_rk = np.zeros(hist[0].shape[0], bool)
        acc_rn = np.zeros(hist[0].shape[0], bool)
        acc_mx = np.zeros(hist[0].shape[0], bool)
        for i in range(MIN_LOOK, len(LOOKS)):
            ss = SP24.cond_screen_stat(hist, i)
            f_sl = np.where(np.isfinite(ss), ss > thr_cond[i]["thr"], False)
            if rr_cache is not None and scn in rr_cache and i in rr_cache[scn]:
                sr, su = rr_cache[scn][i]
            else:
                sr, su = rr_screen_stats(hist, i, rr_table)
            f_rk = np.where(
                np.isfinite(sr), sr > thr_rr[i]["rank_{}".format(Q_RR)], False
            )
            f_rn = np.where(
                np.isfinite(su), su > thr_rr[i]["run_{}".format(Q_RR)], False
            )
            f_mx = np.where(
                np.isfinite(np.maximum(sr, su)),
                np.maximum(sr, su) > thr_rr[i]["max_{}".format(Q_RR)],
                False,
            )
            acc_sl |= f_sl
            acc_rk |= f_rk
            acc_rn |= f_rn
            acc_mx |= f_mx
            fs = ss[np.isfinite(ss)]
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                slope_q50=float(np.median(fs)) if len(fs) else None,
                slope_finite_pct=100.0 * float(np.isfinite(ss).mean()),
                slope_flag_pct=100.0 * float(f_sl.mean()),
                slope_sticky_pct=100.0 * float(acc_sl.mean()),
                rank_flag_pct=100.0 * float(f_rk.mean()),
                rank_sticky_pct=100.0 * float(acc_rk.mean()),
                run_flag_pct=100.0 * float(f_rn.mean()),
                run_sticky_pct=100.0 * float(acc_rn.mean()),
                max_flag_pct=100.0 * float(f_mx.mean()),
                max_sticky_pct=100.0 * float(acc_mx.mean()),
                thr_slope=float(thr_cond[i]["thr"]),
                thr_rank=float(thr_rr[i]["rank_{}".format(Q_RR)]),
                thr_run=float(thr_rr[i]["run_{}".format(Q_RR)]),
                thr_max=float(thr_rr[i]["max_{}".format(Q_RR)]),
            )
        out[scn] = rec
    return out


def baseline_sweep_rr(
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    reps: int = BASELINE_REPS,
    seed: int = BASELINE_SEED,
) -> list[dict]:
    """기저율 무관성 — i.i.d. θ 별 기울기·순위·런·max 스크린 의심률 (열람 2..7)."""
    out = []
    for k, th in enumerate(BASELINES):
        hist, _ = OG.simulate_iid(
            [(tuple(range(M_FULL)), th)], reps, np.random.default_rng(seed + k)
        )
        acc = {c: np.zeros(reps, bool) for c in ("slope", "rank", "run", "max")}
        rec = dict(
            theta_pct=100.0 * th,
            slope=[],
            rank=[],
            run=[],
            max=[],
            slope_st=[],
            rank_st=[],
            run_st=[],
            max_st=[],
        )
        for i in range(MIN_LOOK, len(LOOKS)):
            ss = SP24.cond_screen_stat(hist, i)
            sr, su = rr_screen_stats(hist, i, rr_table)
            fs = np.where(np.isfinite(ss), ss > thr_cond[i]["thr"], False)
            fr = np.where(
                np.isfinite(sr), sr > thr_rr[i]["rank_{}".format(Q_RR)], False
            )
            fu = np.where(np.isfinite(su), su > thr_rr[i]["run_{}".format(Q_RR)], False)
            fm_ = np.maximum(sr, su)
            fm = np.where(
                np.isfinite(fm_), fm_ > thr_rr[i]["max_{}".format(Q_RR)], False
            )
            acc["slope"] |= fs
            acc["rank"] |= fr
            acc["run"] |= fu
            acc["max"] |= fm
            rec["slope"].append(100.0 * float(fs.mean()))
            rec["rank"].append(100.0 * float(fr.mean()))
            rec["run"].append(100.0 * float(fu.mean()))
            rec["max"].append(100.0 * float(fm.mean()))
            rec["slope_st"].append(100.0 * float(acc["slope"].mean()))
            rec["rank_st"].append(100.0 * float(acc["rank"].mean()))
            rec["run_st"].append(100.0 * float(acc["run"].mean()))
            rec["max_st"].append(100.0 * float(acc["max"].mean()))
        out.append(rec)
        print(f"  baseline theta={100.0 * th:.1f}% done", flush=True)
    return out


def q_sweep_rr(
    hists: dict, thr_rr: dict, rr_table: dict, qs=Q_GRID, rr_cache: dict | None = None
) -> list[dict]:
    """운영점 q 별 순위·런·max 스크린 sticky(2..6)와 G2/G1 승수.

    통계는 시나리오·열람마다 한 번만 계산해 q 들이 나눠 쓴다.
    """
    cache: dict = {}
    for scn in ("G0", "G1", "G2", "G3", "B1", "B4"):
        hist = hists[scn]
        if rr_cache is not None and scn in rr_cache:
            cache[scn] = rr_cache[scn]
        else:
            cache[scn] = {
                i: rr_screen_stats(hist, i, rr_table) for i in range(MIN_LOOK, 7)
            }
    out = []
    for q in qs:
        rec = dict(q=float(q), scenarios={})
        for scn in ("G0", "G1", "G2", "G3", "B1", "B4"):
            acc = {
                c: np.zeros(len(cache[scn][MIN_LOOK][0]), bool)
                for c in ("rank", "run", "max")
            }
            for i in range(MIN_LOOK, 7):
                sr, su = cache[scn][i]
                acc["rank"] |= np.where(
                    np.isfinite(sr), sr > thr_rr[i]["rank_{}".format(q)], False
                )
                acc["run"] |= np.where(
                    np.isfinite(su), su > thr_rr[i]["run_{}".format(q)], False
                )
                fm_ = np.maximum(sr, su)
                acc["max"] |= np.where(
                    np.isfinite(fm_), fm_ > thr_rr[i]["max_{}".format(q)], False
                )
            rec["scenarios"][scn] = {c: 100.0 * float(acc[c].mean()) for c in acc}
        g1 = rec["scenarios"]["G1"]
        g2 = rec["scenarios"]["G2"]
        rec["lift_rank"] = g2["rank"] / max(g1["rank"], 1e-9)
        rec["lift_run"] = g2["run"] / max(g1["run"], 1e-9)
        rec["lift_max"] = g2["max"] / max(g1["max"], 1e-9)
        out.append(rec)
        print(f"  rr q={q} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_DC_RR",
    ),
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
                table,
                thr_old,
                thr_cond,
                thr_rr,
                rr_table,
                cache,
            )
            for m in methods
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
                    for m in methods
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_DC_RR",
    ),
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
                table,
                thr_old,
                thr_cond,
                thr_rr,
                rr_table,
                cache,
            )
            for m in methods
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
                    for m in methods
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    thr_rr: dict,
    rr_table: dict,
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_DC_RR",
    ),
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
                table,
                thr_old,
                thr_cond,
                thr_rr,
                rr_table,
                cache,
            )
            for m in methods
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"], mean_runs=rec[m]["mean_runs"]
                    )
                    for m in methods
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    table_burst = SP22.get_burst_table()
    print("  burst null table ready", flush=True)
    cond_table = SP24.get_cond_table()
    print("  conditional slope null table ready", flush=True)
    rr_table = get_rr_table()
    print("  rank/run null table ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    thr_old = D23.calibrate_drift_screen(cal, n_stable, SP24.OLD_SCREEN_Q)
    thr_cond = SP24.calibrate_q_grid(cal, n_stable, SP24.Q_SWEEP, cond_table)
    thr_rr = calibrate_rr(cal, n_stable, Q_GRID, rr_table)
    print(
        "  EB prior (#20) + EB-X prior + old/slope/rank-run screen thresholds fitted",
        flush=True,
    )
    rr_cache = {
        scn: {
            i: rr_screen_stats(hists[scn], i, rr_table)
            for i in range(MIN_LOOK, len(LOOKS))
        }
        for scn in SCENARIO_ORDER
    }
    print("  rank/run stats for 9 scenarios cached", flush=True)

    grid, reliability = run_scenarios(
        reps,
        hists,
        eb20,
        ebx,
        table_burst,
        thr_old,
        thr_cond,
        thr_rr,
        rr_table,
        rr_cache,
    )
    drift = run_drift_sweep(
        reps, eb20, ebx, table_burst, thr_old, thr_cond, thr_rr, rr_table
    )
    burst = run_burst_sweep(
        reps, eb20, ebx, table_burst, thr_old, thr_cond, thr_rr, rr_table
    )
    ramp = run_ramp_sweep(
        reps, eb20, ebx, table_burst, thr_old, thr_cond, thr_rr, rr_table
    )
    prof = screen_profile(hists, thr_old, thr_cond, thr_rr, rr_table, rr_cache)
    base = baseline_sweep_rr(thr_cond, thr_rr, rr_table)
    qsw = q_sweep_rr(hists, thr_rr, rr_table, rr_cache=rr_cache)

    # 진단: lag 공분산 적분과 약한 고리 (G0·G1·G2·G3·B1·B4, look 5·6·7)
    diag = {}
    for scn in ("G0", "G1", "G2", "G3", "B1", "B4"):
        hist = hists[scn]
        rec = {}
        for i in (5, 6, 7):
            d = lag_cov_diag(hist, i)
            wl = weak_link_diag(hist, i, ebx)
            rec[str(i)] = dict(n=int(LOOKS[i]), lag=d, weak_link=wl)
        diag[scn] = rec
        print(f"  diag {scn} done", flush=True)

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
        adapt_start=ADAPT_START,
        burst_alpha=BURST_ALPHA,
        burst_rounds=BURST_ROUNDS,
        burst_seed=BURST_SEED,
        screen_min_look=MIN_LOOK,
        min_info=MIN_INFO,
        rr_k_max=RR_K_MAX,
        rr_rounds=RR_ROUNDS,
        rr_seed=RR_SEED,
        screen_q2=Q_SLOPE,
        q_rr=Q_RR,
        q_grid=list(Q_GRID),
        q_alt=Q_ALT,
        old_screen_q=SP24.OLD_SCREEN_Q,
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
        thr_cond={
            str(k): {
                kk: (float(vv) if isinstance(vv, (int, float)) else vv)
                for kk, vv in v.items()
            }
            for k, v in thr_cond.items()
        },
        thr_rr={str(k): dict(v) for k, v in thr_rr.items()},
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
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        grid=grid,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        screen_profile=prof,
        baseline_sweep=base,
        q_sweep=qsw,
        diag=diag,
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
            cells.append(f"{m[:12]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
        )
    print("\n== 스크린 sticky(2..6) 비교: 기울기 / 순위 / 런 / max ==")
    for s in SCENARIO_ORDER:
        p = rep["screen_profile"][s]["6"]
        print(
            f"  {s}: slope {p['slope_sticky_pct']:5.1f} rank {p['rank_sticky_pct']:5.1f} "
            f"run {p['run_sticky_pct']:5.1f} max {p['max_sticky_pct']:5.1f}"
        )
    print("\n== lag 공분산 적분 & 약한 고리 ==")
    for s in ("G1", "G2", "G3", "B1", "B4"):
        d = rep["diag"][s]["7"]
        print(
            f"  {s} i=7: e_mean {d['lag']['e_mean']:+.3f} c_mean {d['lag']['c_mean']:+.3f} "
            f"K_acf med {d['lag']['k_acf_med']:.3f} | block {d['weak_link']['block_pct']:.2f}% "
            f"rho_cross_med {d['weak_link'].get('rho_cross_med', float('nan')):.4f} "
            f"rho_max_med {d['weak_link'].get('rho_max_med', float('nan')):.4f}"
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
            json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
