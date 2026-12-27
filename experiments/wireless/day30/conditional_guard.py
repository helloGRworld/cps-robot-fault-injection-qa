"""무선 FW QA #30 — 조건부 드리프트 가드(램프 서명 게이트) · 미세 드리프트 전용 스크린.

무선 FW QA #29 는 열별 최소 가중치 적응 배수 `EB_X_AC`(mul_s = 1 + 2·w_min)로 5/8 을
얻었지만 σ = 0.30 중간 드리프트 벽이 남았다. 그 벽을 넘는 유일한 수단은 #23 의 구
기울기 가드(중앙값 기울기 점수² q = 0.80, sticky, 하한 ρ_eb + 0.001)를 얹은
`EB_X_ACG` 였다 — σ = 0.30 을 4.92 → 1.97 % 로 눌렀지만 가드가 램프 B4 에서도
38.9 % 켜져 B4 검출을 63.08 → 50.46 % 로 판다. #30 은 그 가드를 **조건부**로 만든다.

  A. **EB_X_ACGR (램프 서명 게이트로 구 기울기 가드를 끄는 조건부 가드)** —
     한 열람에서 **한 지표가 유독 튀는 서명**(램프 서명)이 보이면 그 스트림의 구
     기울기 가드를 끈다. 서명은 조건부 정규점수(시간 몰림) 제곱의 최댓값
     Z_max = max_{m: K_m≥1} z_m² (또는 Cochran–Armitage 기울기 점수 제곱의 최댓값
     S_max)로 정하고, 안정(θ = 2 %) 앙상블의 q 분위수로 문턱을 잡는다. 한 번
     서명이 보인 스트림은 sticky 로 표시해 가드를 되돌린다(off 모드) — 구 가드는
     여러 지표가 함께 흔들리는 미세 드리프트에만 남는다.

  B. **EB_X_ACDG (미세 드리프트 전용 스크린)** — 구 가드는 12지표 기울기 점수
     제곱의 **중앙값**으로 스트림 전체에 하한을 건다(단일 지표 회귀에 강하지만
     어느 정도의 영가설 오발동을 안는다). #30 은 같은 기울기 점수에서 **한 지표
     (최댓값)를 뺀 나머지 11지표의 평균** S_excl = mean_{m≠argmax} s_m² 을
     스크린으로 쓴다. 단일 지표 회귀·램프는 최댓값 하나를 빼면 나머지가 영가설
     수준이라 스크린이 낮고, 12지표가 함께 흔들리는 미세 드리프트에서는 남은
     11지표 평균이 올라가 검출력이 커진다.

  C. **같은 스크린의 두 가지 모드** — 스크린을 sticky(열람 2..7 한 번이라도
     넘으면 하한 유지)로 쓸지, 열람마다 그때그때(look) 쓸지 비교한다. 하한은
     구 가드와 같은 ρ_eb + 0.001(DRIFT_MARGIN)이다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#29 와 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day30/conditional_guard.py \\
        --json reports/wireless-day30/run.json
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
from experiments.wireless.day23 import drift_guard as D23
from experiments.wireless.day24 import drift_screen_v2 as SP24
from experiments.wireless.day26 import drift_prior_gate as SP26
from experiments.wireless.day28 import loo_drift_map as SP28
from experiments.wireless.day29 import adaptive_floor as SP29

# ── #17~#29 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SP29.RUN_S
THETA = SP29.THETA
THETA_OK = SP29.THETA_OK
ALPHA_SIDE = SP29.ALPHA_SIDE
LOOKS = SP29.LOOKS
N_MAX = SP29.N_MAX
M_FULL = SP29.M_FULL
INTERVALS = SP29.INTERVALS
LEVEL = SP29.LEVEL
REPS_DEFAULT = SP29.REPS_DEFAULT
SEED_BASE = SP29.SEED_BASE
RHO_CAP = SP29.RHO_CAP
CROSS_TRIM = SP29.CROSS_TRIM
BURST_LEN = SP29.BURST_LEN
BURST_P = SP29.BURST_P
BURST_BASE = SP29.BURST_BASE
SCENARIOS = SP29.SCENARIOS
SCENARIO_ORDER = SP29.SCENARIO_ORDER
GOOD_SCENARIOS = SP29.GOOD_SCENARIOS
BAD_SCENARIOS = SP29.BAD_SCENARIOS
DRIFT_SIGMAS = SP29.DRIFT_SIGMAS
DRIFT_PHI = SP29.DRIFT_PHI
BURST_RATES = SP29.BURST_RATES
RAMP_ENDS = SP29.RAMP_ENDS
_HI_OBF = SP29._HI_OBF
_HI_FIXED = SP29._HI_FIXED
DRIFT_MARGIN = SP29.DRIFT_MARGIN
BASELINES = SP29.BASELINES
BASELINE_REPS = SP29.BASELINE_REPS
BASELINE_SEED = SP29.BASELINE_SEED
CAL_REPS = SP29.CAL_REPS
CAL_MIX = SP29.CAL_MIX
N_CAL_DRIFT = SP29.N_CAL_DRIFT
PRIOR_DRIFT = SP29.PRIOR_DRIFT
MIN_LOOK = SP29.MIN_LOOK
MIN_INFO = SP29.MIN_INFO
MIN_LOO_INFO = SP29.MIN_LOO_INFO
MAP_TOP = SP29.MAP_TOP
MAP_TOPS = SP29.MAP_TOPS
SWEEP_SCENARIOS = SP29.SWEEP_SCENARIOS

# ── #30 설정 ────────────────────────────────────────────────────────────────
ADAPT_K = SP29.ADAPT_K  # w_min 적응 배수 운영점 k = 2.0 (#29 추천 유지)
GATE_STATS = ("zmax", "slope_max")  # 램프 서명(단일 열 돌출) 통계
GATE_QS = (0.90, 0.95, 0.99)  # 서명 문턱 후보 — 안정 앙상블 분위수
GATE_STAT = "zmax"
GATE_Q = 0.95
GATE_MODES = ("off", "block", "col")  # off: sticky 차단 · block: 열람 차단 · col: 열별
COL_GATE_STATS = ("z2", "slope2")  # 열별 돌출 통계 — 조건부 z² · 기울기 z²
COL_GATE_QS = (0.95, 0.97, 0.98, 0.99)  # 열별 문턱 후보 — 안정 앙상블 열 분위수
COL_Q = 0.95  # 열별 조건부 가드 운영점
SCREEN_STATS = ("old", "excl", "mean")  # 구 가드(중앙값) · 한 열 제외 평균 · 전체 평균
SCREEN_QS = (0.70, 0.75, 0.80, 0.85, 0.90)  # 스크린 문턱 후보 — 안정 앙상블 분위수
SCREEN_STAT = "excl"
SCREEN_Q = 0.75
SCREEN_MODES = ("sticky", "look")  # sticky: 한 번 넘으면 하한 유지 · look: 열람별

# ── 규칙 표 — 8규칙(주) + 참고 27행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_X",
    "EB_X_DS",
    "EB_X_AC",
    "EB_X_ACG",
    "EB_X_ACGR",
    "EB_X_ACDGC",
)
EXTRA_METHODS = (
    "EB_X_ACGH",
    "EB_X_ACGR_B",
    "EB_X_ACGR_S",
    "EB_X_ACGR_Z9",
    "EB_X_ACGC",
    "EB_X_ACGC_Q95",
    "EB_X_ACG_NS",
    "EB_X_ACG_Q9",
    "EB_X_ACDG",
    "EB_X_ACDG_Q9",
    "EB_X_ACDG_L",
    "EB_X_ACDGR",
    "EB_X_ACDGC_Q97",
    "EB_X_ACDGC_Q99",
    "EB_X_AM",
    "EB_X_ACM",
    "EB_X_LG2",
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

# #18~#29 규칙은 day29 모듈에 그대로 위임한다.
DELEGATED = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_DS",
    "EB_X_AM",
    "EB_X_AC",
    "EB_X_ACM",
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

# 새 규칙 spec — AC(w_min k=2, stream_max 버스트) 골격에 스크린·게이트를 얹는다.
METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACGR": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate": "zmax",
        "gate_q": 0.95,
        "gate_mode": "off",
    },
    "EB_X_ACDGC": {
        "screen": "excl",
        "screen_q": 0.75,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.95,
    },
    "EB_X_ACGH": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate": "zmax",
        "gate_q": 0.95,
        "gate_mode": "block",
    },
    "EB_X_ACGR_B": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate": "slope_max",
        "gate_q": 0.95,
        "gate_mode": "off",
    },
    "EB_X_ACGR_S": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate": "zmax",
        "gate_q": 0.99,
        "gate_mode": "off",
    },
    "EB_X_ACGR_Z9": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate": "zmax",
        "gate_q": 0.90,
        "gate_mode": "off",
    },
    "EB_X_ACGC": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.99,
    },
    "EB_X_ACGC_Q95": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.95,
    },
    "EB_X_ACG_NS": {
        "screen": "old",
        "screen_q": 0.80,
        "screen_mode": "look",
    },
    "EB_X_ACG_Q9": {
        "screen": "old",
        "screen_q": 0.90,
        "screen_mode": "sticky",
    },
    "EB_X_ACDG": {
        "screen": "excl",
        "screen_q": 0.80,
        "screen_mode": "sticky",
    },
    "EB_X_ACDG_Q9": {
        "screen": "excl",
        "screen_q": 0.90,
        "screen_mode": "sticky",
    },
    "EB_X_ACDG_L": {
        "screen": "excl",
        "screen_q": 0.80,
        "screen_mode": "look",
    },
    "EB_X_ACDGR": {
        "screen": "mean",
        "screen_q": 0.75,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.95,
    },
    "EB_X_ACDGC_Q97": {
        "screen": "excl",
        "screen_q": 0.75,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.97,
    },
    "EB_X_ACDGC_Q99": {
        "screen": "excl",
        "screen_q": 0.75,
        "screen_mode": "sticky",
        "gate_mode": "col",
        "col_stat": "z2",
        "col_q": 0.99,
    },
}

METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#29 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_DS": "#23 추천 — EB-X + 구 기울기 스크린(q=0.80) 가드 (스탠딩 5/8)",
    "EB_X_AC": "#29 추천 — w_min 적응 배수 1 + 2·w_min (스트림 max 스위치)",
    "EB_X_ACG": "#29 참고 — EB_X_AC + 구 기울기 가드 무조건 결합",
    "EB_X_ACGR": "#30 — 램프 서명(zmax q95)이 보이면 구 가드를 끄는 조건부 가드",
    "EB_X_ACDGC": (
        "#30 추천 — 전용 스크린(열 제외 평균 q75) + 열별 조건부 가드(z² q95)"
    ),
    "EB_X_ACGH": "#30 참고 — 조건부 가드 block 모드(서명 열람에서만 래치 차단)",
    "EB_X_ACGR_B": "#30 참고 — 램프 서명을 기울기 최댓값(slope_max q95)으로",
    "EB_X_ACGR_S": "#30 참고 — 램프 서명 문턱 zmax q99",
    "EB_X_ACGR_Z9": "#30 참고 — 램프 서명 문턱 zmax q90",
    "EB_X_ACGC": "#30 참고 — 구 가드 + 열별 조건부 가드(z² q99)",
    "EB_X_ACGC_Q95": "#30 참고 — 구 가드 + 열별 조건부 가드(z² q95)",
    "EB_X_ACG_NS": "#30 참고 — 구 기울기 가드 열람별(look, 비-sticky)",
    "EB_X_ACG_Q9": "#30 참고 — 구 기울기 가드 문턱 q90",
    "EB_X_ACDG": "#30 참고 — 전용 스크린(한 열 제외 평균 q80)만, 열별 게이트 없음",
    "EB_X_ACDG_Q9": "#30 참고 — 전용 스크린 q90",
    "EB_X_ACDG_L": "#30 참고 — 전용 스크린 열람별(look)",
    "EB_X_ACDGR": "#30 참고 — 전체 평균 기울기 점수 스크린 q75 + 열별 가드",
    "EB_X_ACDGC_Q97": "#30 참고 — 열별 문턱 z² q97",
    "EB_X_ACDGC_Q99": "#30 참고 — 열별 문턱 z² q99",
    "EB_X_AM": "#29 — 드리프트 사후 P_D 적응 배수 1 + 2·P_D",
    "EB_X_ACM": "#29 — w_min 적응 배수 + 버스트 스위치 지표별 교체",
    "EB_X_LG2": "#28 추천 — 고정 배수 2 하한 (비교 기준선)",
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


# ── A. 램프 서명(단일 열 돌출) 통계 ─────────────────────────────────────────
def cond_z2_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """열람 i 의 K 조건부 정규점수 제곱 z_m² (reps, M), K_m=0 은 NaN."""
    key = ("z2", i)
    if key not in cache:
        cache[key] = SP26._cond_z2(hist, i, SP24.get_cond_table())
    return cache[key]


def zmax_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """Z_max = max_{m: K_m≥1} z_m² — 한 지표가 유독 튀는 램프 서명 후보."""
    key = ("zmax", i)
    if key not in cache:
        z2 = cond_z2_arrays(hist, i, cache)
        fin = np.isfinite(z2)
        zz = np.where(fin, z2, 0.0)
        cache[key] = np.where(fin.any(axis=1), zz.max(axis=1), 0.0)
    return cache[key]


def slope_sq_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """지표별 Cochran–Armitage 기울기 z 의 제곱 (reps, M)."""
    key = ("slope2", i)
    if key not in cache:
        cache[key] = D23.metric_slope_z(hist, i) ** 2
    return cache[key]


def slope_max_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """S_max = max_m s_m² — 한 지표 기울기의 최댓값."""
    key = ("slopemax", i)
    if key not in cache:
        cache[key] = slope_sq_arrays(hist, i, cache).max(axis=1)
    return cache[key]


def slope_excl_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """S_excl = mean_{m≠argmax} s_m² — 최댓값 한 지표를 뺀 나머지 평균."""
    key = ("slopeexcl", i)
    if key not in cache:
        s = slope_sq_arrays(hist, i, cache)
        srt = np.sort(s, axis=1)
        cache[key] = srt[:, :-1].mean(axis=1)
    return cache[key]


def slope_mean_arrays(hist, i: int, cache: dict) -> np.ndarray:
    """S_mean = mean_m s_m² — 12지표 전체 평균."""
    key = ("slopemean", i)
    if key not in cache:
        cache[key] = slope_sq_arrays(hist, i, cache).mean(axis=1)
    return cache[key]


def gate_stat_arrays(hist, i: int, gate: str, cache: dict) -> np.ndarray:
    """램프 서명 통계 — gate 이름으로 고른다."""
    if gate == "zmax":
        return zmax_arrays(hist, i, cache)
    if gate == "slope_max":
        return slope_max_arrays(hist, i, cache)
    raise ValueError(gate)


def screen_stat_arrays(hist, i: int, screen: str, cache: dict) -> np.ndarray:
    """미세 드리프트 스크린 통계 — old 는 day23 의 중앙값 기울기 점수²."""
    if screen == "old":
        key = ("screen_old", i)
        if key not in cache:
            cache[key] = D23.slope_screen_stat(hist, i)
        return cache[key]
    if screen == "excl":
        return slope_excl_arrays(hist, i, cache)
    if screen == "mean":
        return slope_mean_arrays(hist, i, cache)
    raise ValueError(screen)


# ── B. 문턱 캘리브레이션 ────────────────────────────────────────────────────
def calibrate_gate(
    cal: list,
    n_stable: int,
    stats: tuple[str, ...] = GATE_STATS,
    qs: tuple[float, ...] = GATE_QS,
) -> dict[str, dict[int, dict[str, float]]]:
    """안정(θ=2 %) 앙상블에서 열람별 램프 서명 문턱 = 경험적 분위수."""
    out: dict[str, dict[int, dict[str, float]]] = {g: {} for g in stats}
    cache: dict = {}
    for i in range(MIN_LOOK, len(LOOKS)):
        for g in stats:
            s = gate_stat_arrays(cal, i, g, cache)[:n_stable]
            f = s[np.isfinite(s)]
            rec = {
                "n": int(LOOKS[i]),
                "n_stable": int(n_stable),
                "q50": float(np.median(f)),
            }
            for q in qs:
                rec[f"q{int(round(q * 100))}"] = float(np.quantile(f, q))
            out[g][i] = rec
    return out


def col_stat_arrays(hist, i: int, cstat: str, cache: dict) -> np.ndarray:
    """열별 돌출 통계 (reps, M) — 조건부 z² 또는 기울기 z²."""
    if cstat == "z2":
        return cond_z2_arrays(hist, i, cache)
    if cstat == "slope2":
        return slope_sq_arrays(hist, i, cache)
    raise ValueError(cstat)


def calibrate_col_gate(
    cal: list,
    n_stable: int,
    stats: tuple[str, ...] = COL_GATE_STATS,
    qs: tuple[float, ...] = COL_GATE_QS,
) -> dict[str, dict[float, dict[int, float]]]:
    """안정 앙상블 열별 돌출 문턱 — 지표 하나하나의 분위수(열람별).

    키는 `col_z2` · `col_slope2` — screen_thr 와 같은 평평한 dict 에 합쳐 쓴다.
    """
    out: dict[str, dict[float, dict[int, float]]] = {}
    cache: dict = {}
    for cstat in stats:
        per_q: dict[float, dict[int, float]] = {q: {} for q in qs}
        for i in range(MIN_LOOK, len(LOOKS)):
            a = col_stat_arrays(cal, i, cstat, cache)[:n_stable].ravel()
            f = a[np.isfinite(a)]
            for q in qs:
                per_q[q][i] = float(np.quantile(f, q))
        out[f"col_{cstat}"] = per_q
    return out


def col_gate_arrays(
    hist, i: int, cstat: str, cq: float, col_thr: dict, cache: dict
) -> np.ndarray:
    """열별 돌출 플래그 (reps, M) — 그 열 지표가 튀는 램프 서명."""
    key = ("colflag", cstat, cq, i)
    if key not in cache:
        a = col_stat_arrays(hist, i, cstat, cache)
        t = float(col_thr[f"col_{cstat}"][cq][i])
        cache[key] = np.where(np.isfinite(a), a > t, False)
    return cache[key]


def calibrate_screens(
    cal: list,
    n_stable: int,
    screens: tuple[str, ...] = SCREEN_STATS,
    qs: tuple[float, ...] = SCREEN_QS,
) -> dict[str, dict[float, dict[int, float]]]:
    """안정 앙상블에서 열람별 스크린 문턱 — 화면마다 q 별 dict[i] = 문턱."""
    out: dict[str, dict[float, dict[int, float]]] = {}
    cache: dict = {}
    for sname in screens:
        per_q: dict[float, dict[int, float]] = {}
        for q in qs:
            per_q[q] = {}
        for i in range(MIN_LOOK, len(LOOKS)):
            a = screen_stat_arrays(cal, i, sname, cache)[:n_stable]
            f = a[np.isfinite(a)]
            for q in qs:
                per_q[q][i] = float(np.quantile(f, q))
        out[sname] = per_q
    return out


def gate_flag_arrays(
    hist, i: int, gate: str, gate_q: float, gate_thr: dict, cache: dict
) -> np.ndarray:
    """열람 i 의 램프 서명 플래그 (reps,)."""
    if not gate or i < MIN_LOOK:
        return np.zeros(hist[0].shape[0], dtype=bool)
    key = ("gateflag", gate, gate_q, i)
    if key not in cache:
        s = gate_stat_arrays(hist, i, gate, cache)
        t = float(gate_thr[gate][i][f"q{int(round(gate_q * 100))}"])
        cache[key] = np.where(np.isfinite(s), s > t, False)
    return cache[key]


def screen_flag_arrays(
    hist, i: int, screen: str, screen_q: float, screen_thr: dict, cache: dict
) -> np.ndarray:
    """열람 i 의 미세 드리프트 스크린 플래그 (reps,)."""
    if not screen or i < MIN_LOOK:
        return np.zeros(hist[0].shape[0], dtype=bool)
    key = ("screenflag", screen, screen_q, i)
    if key not in cache:
        s = screen_stat_arrays(hist, i, screen, cache)
        t = float(screen_thr[screen][screen_q][i])
        cache[key] = np.where(np.isfinite(s), s > t, False)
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
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if method in DELEGATED:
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
    spec = dict(METHOD_SPEC[method])
    return _evaluate_guard(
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
        cache,
    )


def _evaluate_guard(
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
    cache: dict,
) -> dict:
    """EB_X_AC 골격(w_min k=2 · stream_max 버스트) + 조건부 가드/전용 스크린."""
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    rc = np.zeros(reps, np.int32)
    vc = np.zeros(reps, np.int32)
    bc = np.zeros(reps, np.int32)
    guarded = np.zeros(reps, bool)
    drift_guarded = np.zeros(reps, bool)
    ramp_seen = np.zeros(reps, bool)
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    screen_sticky = np.zeros(reps, bool)
    screen_any = np.zeros(reps, bool)
    k = float(spec.get("k", ADAPT_K))
    screen = str(spec.get("screen", ""))
    screen_q = float(spec.get("screen_q", SCREEN_Q))
    screen_mode = str(spec.get("screen_mode", "sticky"))
    gate = str(spec.get("gate", ""))
    gate_q = float(spec.get("gate_q", GATE_Q))
    gate_mode = str(spec.get("gate_mode", "off"))
    col_stat = str(spec.get("col_stat", "z2"))
    col_q = float(spec.get("col_q", 0.99))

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
                mul_s = 1.0 + k * stat_acc[alive_idx]
                base = np.clip(mul_s * r_eb, 0.0, RHO_CAP)
                rho_x = np.maximum(rho_x, base[:, None] * ww)
            hi = _HI_OBF[SP22.snap_rho(rho_x), i]
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            # 조건부 가드 — 스크린 플래그 ∧ 램프 서명 게이트
            if screen and i >= MIN_LOOK:
                raw = screen_flag_arrays(hist, i, screen, screen_q, screen_thr, cache)[
                    alive
                ]
                screen_any[alive_idx] |= raw
                hi_floor = _HI_OBF[
                    SP22.snap_rho(np.clip(r_eb + DRIFT_MARGIN, 0.0, RHO_CAP)), i
                ][:, None] + np.zeros_like(ka, dtype=np.int32)
                if gate_mode == "col":
                    # 열별 조건부 가드 — 돌출 열(한 지표만 튀는 램프 서명)은 뺀다
                    if screen_mode == "sticky":
                        screen_sticky[alive_idx] |= raw
                        active = screen_sticky[alive_idx]
                    else:
                        active = raw
                    hot = col_gate_arrays(
                        hist, i, col_stat, col_q, screen_thr, cache
                    )[alive]
                    apply = active[:, None] & ~hot
                    hi = np.where(apply, np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[active]] = True
                    drift_guarded[alive_idx[apply.any(axis=1)]] = True
                else:
                    if gate:
                        ramp_like = gate_flag_arrays(
                            hist, i, gate, gate_q, gate_thr, cache
                        )[alive]
                        if gate_mode == "off":
                            ramp_seen[alive_idx] |= ramp_like
                            if screen_mode == "sticky":
                                screen_sticky[alive_idx] |= raw
                                active = (
                                    screen_sticky[alive_idx]
                                    & ~ramp_seen[alive_idx]
                                )
                            else:
                                active = raw & ~ramp_seen[alive_idx]
                        else:  # block — 서명 열람에서는 래치하지 않는다
                            base = raw & ~ramp_like
                            if screen_mode == "sticky":
                                screen_sticky[alive_idx] |= base
                                active = screen_sticky[alive_idx].copy()
                            else:
                                active = base.copy()
                    elif screen_mode == "sticky":
                        screen_sticky[alive_idx] |= raw
                        active = screen_sticky[alive_idx].copy()
                    else:
                        active = raw.copy()
                    hi = np.where(active[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[active]] = True
                    drift_guarded[alive_idx[active]] = True
            bf = SP26.burst_arrays(hist, i, burst_table, cache)[alive]
            hi = np.where(bf.any(axis=1)[:, None], np.maximum(hi, hi_full), hi)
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
        drift_post_stream_pct=100.0 * float(ramp_seen.mean()),
        screen_any_pct=100.0 * float(screen_any.mean()),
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
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#29 와 같은 식."""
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
    """#18~#29 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
        cache,
    )


def run_scenarios(
    hists: dict, tables: tuple, gate_thr: dict, screen_thr: dict
) -> tuple[dict, dict]:
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: _call(
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr, cache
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


# ── 진단: 서명 · 스크린 분포 ─────────────────────────────────────────────────
def guard_profile(
    hists: dict, gate_thr: dict, screen_thr: dict
) -> dict:
    """시나리오별 서명/스크린 발동률과 열람별 구 가드 sticky 비율."""
    out = {}
    for scn, hist in hists.items():
        cache: dict = {}
        reps = hist[0].shape[0]
        g_seen = np.zeros(reps, bool)
        s_sticky = np.zeros(reps, bool)
        g_pct = {}
        s_pct = {}
        hot_cells = 0.0
        n_cells = 0
        for i in range(MIN_LOOK, len(LOOKS)):
            g = gate_flag_arrays(hist, i, GATE_STAT, GATE_Q, gate_thr, cache)
            s = screen_flag_arrays(hist, i, SCREEN_STAT, SCREEN_Q, screen_thr, cache)
            g_seen |= g
            s_sticky |= s
            g_pct[i] = 100.0 * float(g.mean())
            s_pct[i] = 100.0 * float(s.mean())
            hot = col_gate_arrays(hist, i, "z2", COL_Q, screen_thr, cache)
            hot_cells += float(hot.sum())
            n_cells += hot.size
        out[scn] = dict(
            gate_seen_pct=100.0 * float(g_seen.mean()),
            screen_sticky_pct=100.0 * float(s_sticky.mean()),
            col_hot_pct=100.0 * hot_cells / max(n_cells, 1),
            gate_by_look=g_pct,
            screen_by_look=s_pct,
        )
        print(f"  guard profile {scn} done", flush=True)
    return out


# ── 스윕 ─────────────────────────────────────────────────────────────────────
def run_drift_sweep(
    reps: int, tables: tuple, gate_thr: dict, screen_thr: dict
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#29 와 같은 시드)."""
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
            m: _call(hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr, cache)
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
                        gate_pct=rec[m]["drift_post_stream_pct"],
                    )
                    for m in METHODS
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int, tables: tuple, gate_thr: dict, screen_thr: dict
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
            m: _call(hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr, cache)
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
    reps: int, tables: tuple, gate_thr: dict, screen_thr: dict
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
            m: _call(hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr, cache)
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
    """드리프트 스윕 σ 하나 — #29 run_drift_sweep 과 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_row(spec, hs: dict, dh: dict, tables: tuple, gate_thr: dict,
               screen_thr: dict, caches: dict) -> dict:
    row: dict = {}
    for scn in SWEEP_SCNS:
        nm, bm = OG._masks(scn)
        r = _evaluate_guard(hs[scn], spec, nm, bm, tables[0], tables[1], tables[2],
                            tables[6], gate_thr, screen_thr, caches[scn])
        row[scn] = float(r["p_block"] if SCENARIOS[scn]["good"] else r["power_any"])
    nm = np.ones(M_FULL, dtype=bool)
    bm = np.zeros(M_FULL, dtype=bool)
    for sigma in SWEEP_SIGMAS:
        r = _evaluate_guard(dh[sigma], spec, nm, bm, tables[0], tables[1], tables[2],
                            tables[6], gate_thr, screen_thr, caches[sigma])
        row[f"S{int(round(sigma * 100)):02d}"] = float(r["p_block"])
    return row


def run_guard_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    hists: dict | None = None,
) -> dict:
    """운용점 스윕 — 스크린 문턱 · 열별 문턱 · 스크린 통계 · 스트림 게이트."""
    if hists is None:
        hists = simulate_scenarios(reps)
    hs = {scn: hists[scn] for scn in SWEEP_SCNS}
    dh = {sigma: drift_hist_at(sigma, reps) for sigma in SWEEP_SIGMAS}
    caches: dict = {scn: {} for scn in SWEEP_SCNS}
    for sigma in SWEEP_SIGMAS:
        caches[sigma] = {}
    out: dict = {
        "scenarios": list(SWEEP_SCNS),
        "sigmas": list(SWEEP_SIGMAS),
        "col_q": [],
        "screen_q": [],
        "screen_stat": [],
        "stream_gate": [],
        "gate_mode": [],
    }

    def add(group: str, label: str, spec: dict) -> None:
        row = _sweep_row(spec, hs, dh, tables, gate_thr, screen_thr, caches)
        out[group].append(dict(label=label, spec=spec, **row))
        print(f"  sweep {group} {label} done", flush=True)

    # 1) 열별 문턱 col_q (스크린 excl q75 고정)
    for cq in COL_GATE_QS:
        add("col_q", f"col_q={cq:.2f}", dict(screen="excl", screen_q=0.75,
            screen_mode="sticky", gate_mode="col", col_stat="z2", col_q=cq))
    add("col_q", "no_col_gate", dict(screen="excl", screen_q=0.75,
        screen_mode="sticky", gate_mode="none"))
    # 2) 스크린 문턱 screen_q (excl, col_q 0.95 고정)
    for sq in SCREEN_QS:
        add("screen_q", f"screen_q={sq:.2f}", dict(screen="excl", screen_q=sq,
            screen_mode="sticky", gate_mode="col", col_stat="z2", col_q=0.95))
    # 3) 스크린 통계 (q75, col_q 0.95)
    for st in SCREEN_STATS:
        add("screen_stat", st, dict(screen=st, screen_q=0.75, screen_mode="sticky",
            gate_mode="col", col_stat="z2", col_q=0.95))
    # 4) 스트림 게이트 (구 가드 old q80 + 램프 서명)
    for gq in GATE_QS:
        add("stream_gate", f"zmax_q{gq:.2f}", dict(screen="old", screen_q=0.80,
            screen_mode="sticky", gate="zmax", gate_q=gq, gate_mode="off"))
    add("stream_gate", "slope_max_q0.95", dict(screen="old", screen_q=0.80,
        screen_mode="sticky", gate="slope_max", gate_q=0.95, gate_mode="off"))
    # 5) 게이트 모드 (old q80, zmax q95)
    add("gate_mode", "off", dict(screen="old", screen_q=0.80, screen_mode="sticky",
        gate="zmax", gate_q=0.95, gate_mode="off"))
    add("gate_mode", "block", dict(screen="old", screen_q=0.80, screen_mode="sticky",
        gate="zmax", gate_q=0.95, gate_mode="block"))
    add("gate_mode", "col_q0.95", dict(screen="old", screen_q=0.80,
        screen_mode="sticky", gate_mode="col", col_stat="z2", col_q=0.95))
    add("gate_mode", "none", dict(screen="old", screen_q=0.80, screen_mode="sticky",
        gate_mode="none"))
    return out


def _tables(reps: int) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = SP29._tables(reps)
    meta["gate_thr"] = calibrate_gate(meta["cal"], meta["n_stable"])
    meta["screen_thr"] = calibrate_screens(meta["cal"], meta["n_stable"])
    meta["screen_thr"].update(calibrate_col_gate(meta["cal"], meta["n_stable"]))
    print("  gate + screen + column thresholds fitted", flush=True)
    return meta


def run(reps: int = REPS_DEFAULT, only: set[str] | None = None) -> dict:
    meta = _tables(reps)
    tables = meta["tables"]
    gate_thr = meta["gate_thr"]
    screen_thr = meta["screen_thr"]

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
        gate_stat=GATE_STAT,
        gate_q=GATE_Q,
        gate_stats=list(GATE_STATS),
        gate_qs=list(GATE_QS),
        gate_modes=list(GATE_MODES),
        screen_stat=SCREEN_STAT,
        screen_q=SCREEN_Q,
        screen_stats=list(SCREEN_STATS),
        screen_qs=list(SCREEN_QS),
        screen_modes=list(SCREEN_MODES),
        col_gate_stats=list(COL_GATE_STATS),
        col_gate_qs=list(COL_GATE_QS),
        prior_drift=PRIOR_DRIFT,
        cal_reps=int(CAL_REPS),
        cal_mix=[float(x) for x in CAL_MIX],
        baselines=list(BASELINES),
        baseline_reps=BASELINE_REPS,
        baseline_seed=BASELINE_SEED,
        hi_fixed=list(_HI_FIXED),
        thr_old={
            str(k): {kk: float(vv) for kk, vv in v.items()}
            for k, v in meta["thr_old"].items()
        },
        thr_mean={str(k): dict(v) for k, v in meta["thr_mean"].items()},
        loo_thr={str(k): dict(v) for k, v in meta["loo_thr"].items()},
        gate_thr={
            g: {str(k): dict(v) for k, v in d.items()} for g, d in gate_thr.items()
        },
        screen_thr={
            g: {
                str(q): {str(k): float(v) for k, v in d.items()} for q, d in qd.items()
            }
            for g, qd in screen_thr.items()
        },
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
        method_spec=METHOD_SPEC,
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        parts=sorted(only) if only is not None else ["all"],
    )
    hists: dict | None = None
    if want("scn"):
        hists = simulate_scenarios(reps)
        print("  scenarios simulated", flush=True)
        grid, reliability = run_scenarios(hists, tables, gate_thr, screen_thr)
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["guard_profile"] = guard_profile(hists, gate_thr, screen_thr)
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(reps, tables, gate_thr, screen_thr)
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(reps, tables, gate_thr, screen_thr)
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(reps, tables, gate_thr, screen_thr)
    if want("sweep"):
        rep["guard_sweeps"] = run_guard_sweeps(
            reps, tables, gate_thr, screen_thr, hists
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
            cells.append(f"{m[:10]}:{v:5.1f}")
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
