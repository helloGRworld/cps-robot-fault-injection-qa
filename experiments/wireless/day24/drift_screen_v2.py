"""무선 FW QA #24 — 기저율 조건부 드리프트 스크린과 적응 소비 전환 게이트.

무선 FW QA #23 은 드리프트 스크린(지표별 Cochran–Armitage 기울기 z → S_slope = median_m z²)을
EB-X 경계의 하한(hi ← max(hi, hi(ρ_eb + ρ_d)))과 적응 소비 금지에 쓰고, EB_X_DS 로 5/8 이었다.
그런데 #23 의 스크린은 **기저율에 따라 오탐률이 크게 달라졌다** — 기울기 z 는 정규근사
p̂(1−p̂) 위에서 계산되는데, 기저율이 낮으면(희박한 실패 수 K) 조건부 영가설 분포가 이산적이고
치우쳐 있어 정규 문턱이 맞지 않는다. 안정 θ=2 % 스트림에서 sticky 의심 61.8 % 인데, 정상
θ=0.5 % 스트림에서는 13 %, θ=4 % 에서는 86 % 로 흔들렸다(같은 문턱인데도).

이 모듈은 그 보정 문제를 **기저율(총 실패 수 K)에 조건부로 표준화**해서 고친다.

  ① 조건부 다항 영가설 표 — 열람 i(구간 d_0..d_i, n=LOOKS[i])에서 지표 하나의 구간 실패 수
     k = (k_0..k_i), 총합 K 를 조건으로 고정하면 상수 기저율 영가설 아래 k ~ Multinomial(K; d/n).
     선형 대비 T = Σ c_j k_j (c_j = 구간 중점 − 길이 가중 평균)의 **조건부 영가설 분포**를
     (열람 i, K) 칸마다 몬테카를로 표로 만들어 둔다(#22 버스트 선행 필터와 같은 방식).
  ② 조건부 mid-p — p_m = P(T > T_obs | K_m) + ½ P(T = T_obs | K_m). K>표 상한은 조건부
     정확 분산 K·Σ q_j c_j² 의 정규 꼬리. K=0 인 지표는 정보가 없으므로 중앙값에서 뺀다
     (K≥1 지표가 MIN_INFO 개 미만이면 '의심 아님').
  ③ 표준화 통계 — z_m = Φ⁻¹(1 − p_m) (정규점수), S_cond = median_{m: K_m≥1} z_m².
     각 지표의 z_m² 는 영가설 아래 어느 기저율에서도 ≈ χ²₁ 이므로 S_cond 의 영가설 분포가
     기저율과 거의 무관해진다(진단 표 baseline_sweep).
  ④ 문턱 — 안정(θ=2 %) 캘리브레이션 앙상블에서 열람별 경험적 분위수 (1−q). #23 은 q=0.80
     (열람당 20 %)이었고, 이 편은 q=0.05(열람당 5 %)를 기준 운영점으로 둔다 — 오탐을 3~4 배
     줄이는 대신 G2 드리프트 커버리지가 달라지므로, q 격자(0.05~0.25)의 맞바꿈을 함께 잰다.
  ⑤ 스크린을 어디에 쓰나 —
       · EB_X_DS_CK   : 조건부 스크린을 하한 가드(hi ← max(hi, hi(ρ_eb + ρ_d)))로만 (적응 소비 없음)
       · EB_X_BA_GATE : **전환 게이트** — 스크린이 의심(sticky)한 스트림은 하한을 걸고 적응 소비
         (KD1.5 전환)를 금지, 맑은 스트림만 버스트 선행 적응 소비를 허용한다
       · EB_X_BA_GATE0: 전환 게이트만 — 의심이면 전환만 막고 하한은 걸지 않음(게이트만의 몫 분리)
       · EB_X_BA_DS   : #23 의 구 스크린(q=0.80) 가드 + 전환 금지(비교 기준)
       · EB_X_DS      : #23 의 추천 규칙(구 스크린 가드, 적응 소비 없음, 비교 기준)

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회, #18~#23 과
같은 시드)과 (열람, K) 조건부 다항 표의 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day24/drift_screen_v2.py \\
        --json reports/wireless-day24/run.json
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

# ── #17~#23 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP22.RUN_S
THETA_OK = SP22.THETA_OK
THETA = SP22.THETA
ALPHA_SIDE = SP22.ALPHA_SIDE
LOOKS = SP22.LOOKS  # 10·20·40·80·120·189·380·765
N_MAX = SP22.N_MAX
M_FULL = SP22.M_FULL  # 지표 12개
INTERVALS = SP22.INTERVALS  # (10,10,20,40,40,69,191,385)
LEVEL = SP22.LEVEL
REPS_DEFAULT = SP22.REPS_DEFAULT  # 30,000
SEED_BASE = SP22.SEED_BASE  # 20261223 (#18~#23 과 같은 9개 시나리오 스트림)
RHO_FINE = SP22.RHO_FINE  # 45칸
RHO_CAP = SP22.RHO_CAP
CROSS_TRIM = SP22.CROSS_TRIM
CROSS_FLOOR = SP22.CROSS_FLOOR
ADAPT_START = SP22.ADAPT_START  # 열람 5(n=189)
ADAPT_START_LATE = SP22.ADAPT_START_LATE
ADAPT_EARLY_CURVE = SP22.ADAPT_EARLY_CURVE
ADAPT_CP_LO = SP22.ADAPT_CP_LO
ADAPT_P1_LO = SP22.ADAPT_P1_LO
BURST_ALPHA = SP22.BURST_ALPHA
BURST_ROUNDS = SP22.BURST_ROUNDS
BURST_SEED = SP22.BURST_SEED

SCENARIOS = SP22.SCENARIOS
SCENARIO_ORDER = SP22.SCENARIO_ORDER
GOOD_SCENARIOS = SP22.GOOD_SCENARIOS
BAD_SCENARIOS = SP22.BAD_SCENARIOS
DRIFT_SIGMAS = SP22.DRIFT_SIGMAS
DRIFT_PHI = SP22.DRIFT_PHI
BURST_RATES = SP22.BURST_RATES
BURST_LEN = SP22.BURST_LEN
BURST_P = SP22.BURST_P
BURST_BASE = SP22.BURST_BASE
RAMP_ENDS = SP22.RAMP_ENDS

_HI_OBF = SP22._HI_OBF
_HI_FIXED = SP22._HI_FIXED
_HI_KD15 = SP22._HI_KD15

# ── #24 조건부 스크린 설정 ──────────────────────────────────────────────────
SCREEN_MIN_LOOK = 2  # n=40(열람 2)부터 — 구간이 3개 이상
COND_ROUNDS = 4000  # (열람, K) 칸마다 조건부 다항 표본 수
COND_K_MAX = 60  # 이 위의 K 는 조건부 정확 분산의 정규 꼬리
COND_SEED = 20261224
MIN_INFO = 6  # K≥1 지표가 이만큼은 있어야 중앙값을 본다
SCREEN_Q2 = 0.05  # #24 기준 운영점 — 열람당 영가설 의심률 5 %
OLD_SCREEN_Q = D23.SCREEN_Q  # 0.80 (#23)
Q_SWEEP = (0.05, 0.10, 0.15, 0.18, 0.20, 0.25)
Q_SWEEP_ALT = 0.18  # 참고 행 EB_X_DS_CK_Q18 의 운영점
BASELINES = (0.005, 0.010, 0.015, 0.020, 0.040)
BASELINE_REPS = 6000
BASELINE_SEED = 202612240
DRIFT_MARGIN = 0.001  # 드리프트 여유 ρ_d — #23 과 같은 값
STICKY = True

# ── 규칙 표 — 8규칙(주) + 참고 4행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_BA",
    "EB_X_DS",
    "EB_X_DS_CK",
    "EB_X_BA_GATE",
)
EXTRA_METHODS = ("EB_X_BA_DS", "EB_X_BA_GATE0", "EB_X_DS_CK_Q18", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_BA": "eb_x_ba",
    "EB_X_DS": "eb_x_ds",
    "EB_X_DS_CK": "eb_x_ds_ck",
    "EB_X_BA_GATE": "eb_x_ba_gate",
    "EB_X_BA_DS": "eb_x_ba_ds",
    "EB_X_BA_GATE0": "eb_x_ba_gate0",
    "EB_X_DS_CK_Q18": "eb_x_ds_ck18",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#23 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_BA": "#22 후보 — EB-X + 버스트 선행 적응 소비 (열람 5부터)",
    "EB_X_DS": "#23 추천 — EB-X + 구 스크린(q=0.80) 가드(하한 ρ_d=0.001), 적응 소비 없음",
    "EB_X_DS_CK": "#24 — EB-X + 기저율 조건부 스크린(q=0.05) 가드(하한 ρ_d=0.001)",
    "EB_X_BA_GATE": "#24 후보 — 조건부 스크린 전환 게이트: 의심이면 하한+전환 금지, 맑으면 적응 소비",
    "EB_X_BA_DS": "#23 — EB-X + 구 스크린 가드 + 전환 금지 (적응 소비 허용, 비교 기준)",
    "EB_X_BA_GATE0": "#24 참고 — 전환 게이트만 (의심이면 전환 만 금지, 하한 없음)",
    "EB_X_DS_CK_Q18": "#24 참고 — 조건부 스크린 가드, 운영점 q=0.18",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── 정규분포 도우미 (scipy 없이) ─────────────────────────────────────────────
def norm_cdf(x):
    """표준정규 CDF — Abramowitz–Stegun 7.1.26 (오차 < 1.5e-7), 벡터 입력."""
    x = np.asarray(x, dtype=float)
    z = x / math.sqrt(2.0)
    t = 1.0 / (1.0 + 0.3275911 * np.abs(z))
    y = 1.0 - (
        ((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
        + 0.254829592
    ) * t * np.exp(-z * z)
    return 0.5 * (1.0 + np.sign(z) * y)


def norm_ppf(p):
    """표준정규 분위수 — Acklam 근사(최대 오차 ~1e-9), 벡터 입력."""
    p = np.asarray(p, dtype=float)
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow, phigh = 0.02425, 1.0 - 0.02425
    out = np.zeros_like(p)
    lo = p < plow
    hi = p > phigh
    mid = ~(lo | hi)
    if lo.any():
        q = np.sqrt(-2.0 * np.log(np.maximum(p[lo], 1e-300)))
        out[lo] = (
            ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
        ) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if hi.any():
        q = np.sqrt(-2.0 * np.log(np.maximum(1.0 - p[hi], 1e-300)))
        out[hi] = -(
            ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
        ) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if mid.any():
        q = p[mid] - 0.5
        r = q * q
        out[mid] = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    return out


# ── 조건부 다항 영가설 표 ────────────────────────────────────────────────────
def look_geometry(i: int) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    """열람 i 의 (n, d, q, c) — 구간 길이, 구간 비중 d/n, 선형 대비 c_j(길이 가중 평균 중심)."""
    n = int(LOOKS[i])
    d = np.array(INTERVALS[: i + 1], dtype=float)
    q = d / n
    a = np.concatenate(([0], LOOKS[:i]))
    t = 0.5 * (np.asarray(a, dtype=float) + np.asarray(LOOKS[: i + 1], dtype=float))
    c = t - float((d * t).sum() / n)
    return n, d, q, c


def cond_null_table(
    rounds: int = COND_ROUNDS, seed: int = COND_SEED, k_max: int = COND_K_MAX
) -> dict:
    """(열람 i, K) 조건부 다항 영가설 아래 T=Σ c_j k_j 의 정렬된 표본 표.

    상수 기저율 영가설에서 K 를 고정하면 구간 분할은 Multinomial(K; d_j/n) 이다.
    """
    rng = np.random.default_rng(seed)
    table: dict = {}
    for i in range(SCREEN_MIN_LOOK, len(LOOKS)):
        n, d, q, c = look_geometry(i)
        tab: dict = {0: np.zeros(1)}
        for K in range(1, k_max + 1):
            draws = rng.multinomial(K, q, size=rounds).astype(float)
            tab[K] = np.sort(draws @ c)
        table[i] = dict(
            tab=tab,
            V=float((q * c**2).sum()),
            n=n,
            rounds=int(rounds),
            k_max=int(k_max),
        )
    return table


_TABLE_CACHE: dict = {}


def get_cond_table() -> dict:
    if "table" not in _TABLE_CACHE:
        _TABLE_CACHE["table"] = cond_null_table()
    return _TABLE_CACHE["table"]


def interval_contrast(hist, i: int) -> tuple[np.ndarray, np.ndarray]:
    """(T, K) — 지표별 선형 대비 T = Σ_j c_j k_{m,j} 와 총 실패 수 K (모두 (reps, M))."""
    K = hist[i].astype(int)
    _, _, _, c = look_geometry(i)
    incs = OG.interval_counts(hist, i)
    k = np.stack([x.astype(float) for x in incs], axis=-1)
    T = (k * c[None, None, :]).sum(axis=-1)
    return T, K


def cond_midp(hist, i: int, table: dict | None = None) -> np.ndarray:
    """기저율 K 조건부 mid-p — (reps, M). K=0 인 지표는 1.0(정보 없음)."""
    table = table if table is not None else get_cond_table()
    if i < SCREEN_MIN_LOOK:
        return np.ones(hist[0].shape, dtype=float)
    T, K = interval_contrast(hist, i)
    P = np.ones_like(T, dtype=float)
    tab = table[i]["tab"]
    V = table[i]["V"]
    for kk in np.unique(K):
        if kk <= 0:
            continue
        m = K == kk
        if int(kk) in tab:
            arr = tab[int(kk)]
            L = len(arr)
            il = np.searchsorted(arr, T[m] - 1e-9, side="left")
            ir = np.searchsorted(arr, T[m] + 1e-9, side="right")
            gt = L - ir
            eq = ir - il
            P[m] = (gt + 0.5 * eq + 0.5) / (L + 1.0)
        else:
            sd = math.sqrt(kk * V)
            P[m] = 1.0 - norm_cdf(T[m] / sd)
    return P


def cond_z(hist, i: int, table: dict | None = None) -> np.ndarray:
    """정규점수 z_m = Φ⁻¹(1 − p_m) — (reps, M), p 는 [1e-4, 1−1e-9] 로 자른다."""
    P = cond_midp(hist, i, table)
    return norm_ppf(1.0 - np.clip(P, 1e-4, 1.0 - 1e-9))


def cond_screen_stat(hist, i: int, table: dict | None = None) -> np.ndarray:
    """S_cond = median_{m: K_m≥1} z_m² — (reps,). 정보 지표가 MIN_INFO 미만이면 NaN(맑음)."""
    z = cond_z(hist, i, table)
    K = hist[i]
    info = K > 0
    cnt = info.sum(axis=1)
    out = np.full(K.shape[0], np.nan)
    ok = cnt >= MIN_INFO
    if ok.any():
        zz = np.where(info[ok], z[ok] ** 2, np.nan)
        out[ok] = np.nanmedian(zz, axis=1)
    return out


def calibrate_cond_screen(
    cal: list, n_stable: int, q: float = SCREEN_Q2, table: dict | None = None
) -> dict:
    """안정(θ=2 %) 구간에서 열람별 문턱 = 경험적 분위수 (1−q) (유한 S 만)."""
    table = table if table is not None else get_cond_table()
    thr: dict = {}
    for i in range(SCREEN_MIN_LOOK, len(LOOKS)):
        s = cond_screen_stat(cal, i, table)[:n_stable]
        f = s[np.isfinite(s)]
        thr[i] = dict(
            thr=float(np.quantile(f, 1.0 - q)),
            q50=float(np.median(f)),
            q90=float(np.quantile(f, 0.90)),
            q95=float(np.quantile(f, 0.95)),
            n_finite=int(len(f)),
            n_stable=int(n_stable),
            q=float(q),
        )
    return thr


def cond_screen_flags(
    hist, i: int, thr: dict, q: float = SCREEN_Q2, table: dict | None = None
) -> np.ndarray:
    """열람 i 의 스트림별 드리프트 의심 (reps,). NaN(정보 부족)은 의심 아님."""
    if i < SCREEN_MIN_LOOK:
        return np.zeros(hist[0].shape[0], dtype=bool)
    s = cond_screen_stat(hist, i, table)
    t = thr[i]["thr"] if isinstance(thr[i], dict) else float(thr[i])
    return np.where(np.isfinite(s), s > t, False)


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
    if cache is None:
        cache = {}
    return _evaluate(
        hist, kind, null_mask, bad_mask, eb20, ebx, table, thr_old, thr_cond, cache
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
    old_kinds = ("eb_x_ds", "eb_x_ba_ds")
    cond_kinds = ("eb_x_ds_ck", "eb_x_ba_gate", "eb_x_ba_gate0", "eb_x_ds_ck18")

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
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            if kind == "eb_x":
                pass
            else:
                rho20, _ = eb20_arrays(hist, i, eb20, cache)
                r_eb = rho20[alive]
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
                        raw = cond_flag_arrays(hist, i, Q_SWEEP_ALT, thr_cond, cache)[
                            alive
                        ]
                    else:
                        raw = cond_flag_arrays(hist, i, SCREEN_Q2, thr_cond, cache)[
                            alive
                        ]
                    if STICKY:
                        sticky[alive_idx] |= raw
                        ds = sticky[alive_idx]
                    else:
                        ds = raw
                    if kind != "eb_x_ba_gate0":
                        r_floor = np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)
                        hi_floor = _HI_OBF[SP22.snap_rho(r_floor), i][
                            :, None
                        ] + np.zeros_like(Ka, dtype=np.int32)
                        hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
                if kind in ("eb_x_ba", "eb_x_ba_ds", "eb_x_ba_gate", "eb_x_ba_gate0"):
                    if i >= ADAPT_START:
                        cp = np.take(SP21.cp_table(n), np.clip(Ka, 0, n))
                        ok = (
                            (P1_x < ADAPT_P1_LO)
                            & (cp >= ADAPT_CP_LO)
                            & (~bf)
                            & (~stream_flag)[:, None]
                        )
                        if kind != "eb_x_ba":
                            ok = ok & (~ds)[:, None]
                        hi = np.where(ok, _HI_KD15[i], hi)
                        switched[alive_idx[ok.any(axis=1)]] = True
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


def cond_stat_arrays(
    hist, i: int, cache: dict, table: dict | None = None
) -> np.ndarray:
    key = ("condstat", i)
    if key not in cache:
        cache[key] = cond_screen_stat(hist, i, table)
    return cache[key]


def cond_flag_arrays(hist, i: int, q: float, thr_cond: dict, cache: dict) -> np.ndarray:
    key = ("condflag", q, i)
    if key not in cache:
        if i < SCREEN_MIN_LOOK:
            cache[key] = np.zeros(hist[0].shape[0], dtype=bool)
        else:
            s = cond_stat_arrays(hist, i, cache)
            t = thr_cond[i]
            if isinstance(t, dict):
                t = thr_cond[i]["thr"] if q == SCREEN_Q2 else t["thr_{}".format(q)]
            cache[key] = np.where(np.isfinite(s), s > float(t), False)
    return cache[key]


_THR_CACHE: dict = {}


def get_old_thresholds(cal: list | None = None) -> dict:
    if "old" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["old"] = D23.calibrate_drift_screen(cal, n_stable, OLD_SCREEN_Q)
    return _THR_CACHE["old"]


def get_cond_thresholds(cal: list | None = None) -> dict:
    """{Q_SWEEP_ALT: thr_alt, SCREEN_Q2: cal_fit} 모양으로 둔다.

    * SCREEN_Q2(0.05) 문턱은 dict[i] = {thr,...} 그대로
    * 다른 q 문턱은 dict[i]["thr_<q>"] 에 담기도록 calibrate_q_grid 가 채운다.
    """
    if "cond" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["cond"] = calibrate_q_grid(cal, n_stable, Q_SWEEP)
    return _THR_CACHE["cond"]


def calibrate_q_grid(
    cal: list, n_stable: int, qs=Q_SWEEP, table: dict | None = None
) -> dict:
    """운영점 격자 q 마다 열람별 문턱을 한 번의 통계 계산으로 채운다."""
    table = table if table is not None else get_cond_table()
    base: dict = {i: {} for i in range(SCREEN_MIN_LOOK, len(LOOKS))}
    for i in range(SCREEN_MIN_LOOK, len(LOOKS)):
        s = cond_screen_stat(cal, i, table)[:n_stable]
        f = s[np.isfinite(s)]
        base[i] = dict(
            q50=float(np.median(f)),
            q90=float(np.quantile(f, 0.90)),
            q95=float(np.quantile(f, 0.95)),
            n_finite=int(len(f)),
            n_stable=int(n_stable),
        )
        for q in qs:
            base[i]["thr_{}".format(q)] = float(np.quantile(f, 1.0 - q))
        if SCREEN_Q2 in qs:
            base[i]["thr"] = base[i]["thr_{}".format(SCREEN_Q2)]
            base[i]["q"] = float(SCREEN_Q2)
    return base


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#23 과 같은 식."""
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
    """#18~#23 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
):
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb20, ebx, table, thr_old, thr_cond, cache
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


def screen_profile(hists: dict, thr_old: dict, thr_cond: dict, table: dict) -> dict:
    """시나리오별 구·신 스크린 진단 — 열람 2..6 (n=40..189): 중앙값·문턱·의심률·sticky."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        rec = {}
        acc_new = np.zeros(hist[0].shape[0], bool)
        acc_old = np.zeros(hist[0].shape[0], bool)
        for i in range(SCREEN_MIN_LOOK, 7):
            s = cond_screen_stat(hist, i, table)
            f_new = np.where(np.isfinite(s), s > thr_cond[i]["thr"], False)
            f_old = D23.drift_screen_flags(hist, i, thr_old, "slope")
            acc_new |= f_new
            acc_old |= f_old
            ff = s[np.isfinite(s)]
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                cond_q50=float(np.median(ff)) if len(ff) else None,
                cond_q90=float(np.quantile(ff, 0.90)) if len(ff) else None,
                thr_cond=float(thr_cond[i]["thr"]),
                thr_old=float(thr_old[i]["thr_slope"]),
                cond_finite_pct=100.0 * float(np.isfinite(s).mean()),
                cond_flag_pct=100.0 * float(f_new.mean()),
                cond_sticky_pct=100.0 * float(acc_new.mean()),
                old_flag_pct=100.0 * float(f_old.mean()),
                old_sticky_pct=100.0 * float(acc_old.mean()),
            )
        out[scn] = rec
    return out


def baseline_sweep(
    thr_old: dict,
    thr_cond: dict,
    table: dict,
    reps: int = BASELINE_REPS,
    seed: int = BASELINE_SEED,
) -> list[dict]:
    """기저율 무관성 진단 — i.i.d. θ ∈ BASELINES 에서 구·신 스크린 의심률 (열람 2..7)."""
    out = []
    groups_theta = [(tuple(range(M_FULL)), float(th)) for th in BASELINES]
    for k, th in enumerate(BASELINES):
        hist, _ = OG.simulate_iid(
            [(tuple(range(M_FULL)), th)], reps, np.random.default_rng(seed + k)
        )
        new_f, new_s, old_f, old_s = [], [], [], []
        acc_n = np.zeros(reps, bool)
        acc_o = np.zeros(reps, bool)
        for i in range(SCREEN_MIN_LOOK, len(LOOKS)):
            s = cond_screen_stat(hist, i, table)
            fn = np.where(np.isfinite(s), s > thr_cond[i]["thr"], False)
            fo = D23.drift_screen_flags(hist, i, thr_old, "slope")
            acc_n |= fn
            acc_o |= fo
            new_f.append(100.0 * float(fn.mean()))
            old_f.append(100.0 * float(fo.mean()))
            new_s.append(100.0 * float(acc_n.mean()))
            old_s.append(100.0 * float(acc_o.mean()))
        out.append(
            dict(
                theta_pct=100.0 * th,
                new_flag=new_f,
                new_sticky=new_s,
                old_flag=old_f,
                old_sticky=old_s,
            )
        )
        print(f"  baseline theta={100.0 * th:.1f}% done", flush=True)
    return out


def run_q_sweep(
    hists: dict,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    qs=Q_SWEEP,
) -> list[dict]:
    """운영점 q 별 EB_X_DS_CK(조건부 스크린 가드) — α drift vs 미탐 맞바꿈."""
    out = []
    for q in qs:
        rec = dict(
            q=float(q),
            thr={
                str(i): float(thr_cond[i]["thr_{}".format(q)])
                for i in range(SCREEN_MIN_LOOK, len(LOOKS))
            },
            methods={},
        )
        for scn in ("G0", "G1", "G2", "G3", "B1", "B3", "B4"):
            hist = hists[scn]
            null_mask, bad_mask = OG._masks(scn)
            cache: dict = {}
            # q 별 문턱으로 임시로 SCREEN_Q2 자리를 갈아 끼운다
            saved = {i: thr_cond[i]["thr"] for i in thr_cond}
            try:
                for i in thr_cond:
                    thr_cond[i]["thr"] = thr_cond[i]["thr_{}".format(q)]
                r = _evaluate(
                    hist,
                    "eb_x_ds_ck",
                    null_mask,
                    bad_mask,
                    eb20,
                    ebx,
                    table,
                    thr_old,
                    thr_cond,
                    cache,
                )
            finally:
                for i in thr_cond:
                    thr_cond[i]["thr"] = saved[i]
            rec["methods"][scn] = dict(
                p_block=r["p_block"],
                power_any=r["power_any"],
                miss_pct=r["miss_pct"],
                wrong_reason=r["wrong_reason"],
                guard_pct=r["drift_guard_stream_pct"],
                mean_runs=r["mean_runs"],
            )
        out.append(rec)
        print(f"  q={q} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr_old: dict,
    thr_cond: dict,
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X_BA",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_BA_GATE",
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
                hist, m, null_mask, bad_mask, eb20, ebx, table, thr_old, thr_cond, cache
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
                        switch_pct=rec[m]["switch_stream_pct"],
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
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X_BA",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_BA_GATE",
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
                hist, m, null_mask, bad_mask, eb20, ebx, table, thr_old, thr_cond, cache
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
    methods=(
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X_BA",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_BA_GATE",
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
                hist, m, null_mask, bad_mask, eb20, ebx, table, thr_old, thr_cond, cache
            )
            for m in methods
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"],
                        mean_runs=rec[m]["mean_runs"],
                        switch_pct=rec[m]["switch_stream_pct"],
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
    cond_table = get_cond_table()
    print("  conditional null table ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    thr_old = D23.calibrate_drift_screen(cal, n_stable, OLD_SCREEN_Q)
    thr_cond = calibrate_q_grid(cal, n_stable, Q_SWEEP, cond_table)
    print(
        "  EB prior (#20) + EB-X prior + old/conditional screen thresholds fitted",
        flush=True,
    )

    grid, reliability = run_scenarios(
        reps, hists, eb20, ebx, table_burst, thr_old, thr_cond
    )
    drift = run_drift_sweep(reps, eb20, ebx, table_burst, thr_old, thr_cond)
    burst = run_burst_sweep(reps, eb20, ebx, table_burst, thr_old, thr_cond)
    ramp = run_ramp_sweep(reps, eb20, ebx, table_burst, thr_old, thr_cond)
    prof = screen_profile(hists, thr_old, thr_cond, cond_table)
    base = baseline_sweep(thr_old, thr_cond, cond_table)
    qsw = run_q_sweep(hists, eb20, ebx, table_burst, thr_old, thr_cond)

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
        adapt_start_late=ADAPT_START_LATE,
        adapt_early_curve=ADAPT_EARLY_CURVE,
        adapt_cp_lo=ADAPT_CP_LO,
        adapt_p1_lo=ADAPT_P1_LO,
        burst_alpha=BURST_ALPHA,
        burst_rounds=BURST_ROUNDS,
        burst_seed=BURST_SEED,
        screen_min_look=SCREEN_MIN_LOOK,
        cond_rounds=COND_ROUNDS,
        cond_k_max=COND_K_MAX,
        cond_seed=COND_SEED,
        min_info=MIN_INFO,
        screen_q2=SCREEN_Q2,
        old_screen_q=OLD_SCREEN_Q,
        screen_q_grid=list(Q_SWEEP),
        q_sweep_alt=Q_SWEEP_ALT,
        baselines=list(BASELINES),
        baseline_reps=BASELINE_REPS,
        baseline_seed=BASELINE_SEED,
        drift_margin=DRIFT_MARGIN,
        sticky=STICKY,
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
    print("\n== 기저율별 스크린 의심률 (i.i.d.) ==")
    for row in rep["baseline_sweep"]:
        print(
            f"  θ={row['theta_pct']:4.1f}% NEW flag {[round(x, 1) for x in row['new_flag']]} "
            f"sticky {[round(x, 1) for x in row['new_sticky']]} | "
            f"OLD flag {[round(x, 1) for x in row['old_flag']]} sticky {[round(x, 1) for x in row['old_sticky']]}"
        )
    print("\n== 운영점 q 격자 (EB_X_DS_CK) ==")
    for row in rep["q_sweep"]:
        mm = row["methods"]
        print(
            f"  q={row['q']:.2f}  G1 {mm['G1']['p_block']:5.2f} G2 {mm['G2']['p_block']:5.2f} "
            f"G3 {mm['G3']['p_block']:5.2f} · B1 {mm['B1']['power_any']:5.1f} B4 {mm['B4']['power_any']:5.1f} "
            f"B3wrong {mm['B3']['wrong_reason']:4.1f} · dgG2 {mm['G2']['guard_pct']:5.1f}"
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
