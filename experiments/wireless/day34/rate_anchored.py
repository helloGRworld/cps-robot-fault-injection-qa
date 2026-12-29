"""무선 FW QA #34 — 배경 비율에 맞춘 경계표(rate-anchored boundary)로
수준 돌출 열의 경계를 다시 앉힌다.

무선 FW QA #33 은 배경 비율 격자 {0.5, 1.0, 1.5, 2.0} % 에서 조용 조건 문턱을 골라
`EB_X_ACDGLRS_AR` 로 B1 95.15 % · B4 79.78 % · G2 2.39 % · G3 0.94 % 를 얻고 시리즈
첫 6/8 을 지났다. 남은 빨간 칸은 miss 점진(B4 20.22 %) · savings(3.54 %), 그리고
G2 여유 0.11 %p 였다.

#33 의 README 가 가리킨 다음 질문은 **경계 자체의 앵커**였다. #18~#33 의 경계표
`_HI_OBF[ρ, 열람]` 는 모두 합격 기준 θ = 2.0 % 이항 분포 위에서 소비 곡선 OBF 로
만든 것이다. 그런데 B1·B2·B4 의 배경 11열은 0.5 % 에 머문다 — 배경 비율이 0.5 %
인 스트림에서 경계가 2.0 % 기준으로 잡혀 있으면, 수준 돌출로 인정된 열의 경계를
되돌릴 때 쓰는 고정 OBF 경계 `_HI_FIXED`(열람 2..7 = 16·20·21·20·22·28)가 5 % 회귀와
점진 회귀에 너무 높다. B4 는 고정 OBF 경계만으로도 검출 81.71 % 가 상한이었다.

#34 는 같은 β-이항 구적 DP 에서 **비율 r 마다 경계표를 따로** 만든다.
비율 격자 r ∈ {0.5, 1.0, 1.5, 2.0} % × ρ 격자 45 칸 × 열람 8 개의 경계표 네 벌
(`_HI_OBF_RATE[r]`)이고, r = 2.0 % 벌은 기존 `_HI_OBF` 와 정확히 같다(검산 대상).
규칙은 #33 의 AR 골격 그대로에 수준 돌출 인정을 관측 배경 비율의 격자 문턱으로
판정하고(수준 z 문턱도 격자에서), 인정된 열의 경계를 **그 스트림의 관측 배경 비율이
속한 격자 비율의 경계표**에서 다시 읽는다 — 단, 관측 배경 비율이 0.6 % 이하일 때만이다.
배경이 그보다 높은 드리프트·버스트 스트림은 이 경계 되돌리기를 받지 않는다(관측 배경
비율 1.0 % 까지 열어 두면 G2 가 3.09 % 로 실패하고, 0.75 % 에서는 2.50 % 로 한계선에
닿는다 — 게이트는 0.6 % 에서 G2 2.44 % · B4 94.93 % 다).

  A. **EB_X_ACDGLRS_AR_RA (추천)** — #33 AR + 비율 앵커 경계.
     · 수준 돌출 인정: 원시 z > 격자 lv q99, 배경 시간 산포 yt·yc ≤ 격자 q99,
       배경 수준 ≤ 1.0 %, 자기 시간 산포 ≤ 격자 q0.95
       (모두 #33 AR 그대로, lv z 만 격자).
     · 인정 열의 경계 = min(_HI_FIXED, _HI_OBF_RATE[bucket][snap_ρ(ρ_x), 열람])
       단 관측 배경 비율 ≤ 0.6 % 일 때. 그 밖은 #33 처럼 _HI_FIXED.
     · ρ 는 규칙의 EB-X 조정 ρ_x 를 그대로 쓴다(과대산포가 보이면 경계가 함께 넓어진다).

  B. **문턱·설정 스윕** — 앵커 게이트(배경 비율 상한 0.5·0.6·0.75·1.0 % · 없음),
     격자 수준 z 문턱(q90~q995), 앵커 격자 선택(최근접·올림·내림), 앵커 시작 열람(2~6),
     앵커 ρ(ρ_x · 0 고정 · ρ_x + 여유), 자기 문턱(q90~q99 · 없음).

  C. **진단** — 시나리오별 열람별 앵커 작동 스트림 비율과 판정 열람 분포, 경계표 네 벌.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#33 과 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day34/rate_anchored.py \\
        --json reports/wireless-day34/run.json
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

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day21 import spending_gate as SP21
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day26 import drift_prior_gate as SP26
from experiments.wireless.day28 import loo_drift_map as SP28
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day32 import self_dispersion as D32
from experiments.wireless.day33 import bg_rate_adaptive as D33

# ── #17~#33 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D33.RUN_S
THETA = D33.THETA
THETA_OK = D33.THETA_OK
ALPHA_SIDE = D33.ALPHA_SIDE
LOOKS = D33.LOOKS
N_MAX = D33.N_MAX
M_FULL = D33.M_FULL
INTERVALS = D33.INTERVALS
LEVEL = D33.LEVEL
REPS_DEFAULT = D33.REPS_DEFAULT
SEED_BASE = D33.SEED_BASE
RHO_CAP = D33.RHO_CAP
CROSS_TRIM = D33.CROSS_TRIM
BURST_LEN = D33.BURST_LEN
BURST_P = D33.BURST_P
BURST_BASE = D33.BURST_BASE
SCENARIOS = D33.SCENARIOS
SCENARIO_ORDER = D33.SCENARIO_ORDER
GOOD_SCENARIOS = D33.GOOD_SCENARIOS
BAD_SCENARIOS = D33.BAD_SCENARIOS
DRIFT_SIGMAS = D33.DRIFT_SIGMAS
DRIFT_PHI = D33.DRIFT_PHI
BURST_RATES = D33.BURST_RATES
RAMP_ENDS = D33.RAMP_ENDS
_HI_OBF = D33._HI_OBF
_HI_FIXED = D33._HI_FIXED
DRIFT_MARGIN = D33.DRIFT_MARGIN
BASELINES = D33.BASELINES
BASELINE_REPS = D33.BASELINE_REPS
BASELINE_SEED = D33.BASELINE_SEED
CAL_REPS = D33.CAL_REPS
CAL_MIX = D33.CAL_MIX
N_CAL_DRIFT = D33.N_CAL_DRIFT
PRIOR_DRIFT = D33.PRIOR_DRIFT
MIN_LOOK = D33.MIN_LOOK
MIN_INFO = D33.MIN_INFO
MIN_LOO_INFO = D33.MIN_LOO_INFO
MAP_TOP = D33.MAP_TOP
ADAPT_K = D33.ADAPT_K
LV_SMOOTH = D33.LV_SMOOTH
QLABEL = D33.QLABEL
LEVEL_QLABELS = D33.LEVEL_QLABELS
LEVEL_Q = D33.LEVEL_Q
OWN_QLABELS = D33.OWN_QLABELS
OWN_Q = D33.OWN_Q
BG_QUIET_QLABELS = D33.BG_QUIET_QLABELS
BG_QUIET_Q = D33.BG_QUIET_Q
BG_LEVEL = D33.BG_LEVEL
BG_LEVELS = D33.BG_LEVELS
LEVEL_MODES = D33.LEVEL_MODES
RATE_GRID = D33.RATE_GRID
RATE_LABELS = D33.RATE_LABELS
RATE_REPS = D33.RATE_REPS
RATE_SEED = D33.RATE_SEED
RATE_SCHEMES = D33.RATE_SCHEMES
RATE_SCHEME = D33.RATE_SCHEME
AR_QUIET_Q = D33.AR_QUIET_Q
AR_OWN_Q = D33.AR_OWN_Q
RHO_FINE = SG20.RHO_FINE

# ── #34 설정 — 비율 앵커 경계표 ──────────────────────────────────────────────
ANCHOR_RATES: tuple[float, ...] = RATE_GRID  # 경계표를 따로 만드는 비율 네 벌
ANCHOR_CURVE = "obf"  # 소비 곡선은 #18~#33 과 같은 OBF
ANCHOR_LEVEL = LEVEL  # 지표당 Bonferroni 레벨 L = α/M — 그대로
RA_BG_MAX = 0.006  # 앵커 게이트 — 관측 배경 비율이 이하일 때만 앵커 경계를 쓴다
RA_LV_Q = "q99"  # 수준 돌출 z 문턱 — 격자 비율의 lv q0.99
RA_SCHEME = RATE_SCHEME  # 앵커 격자 선택 — 로그 눈금 최근접
RA_LOOK_FROM = MIN_LOOK  # 앵커 시작 열람 — 열람 2 부터
RA_RHO = "x"  # 앵커 ρ — 규칙의 EB-X 조정 ρ_x 그대로
RA_RHO_MODES = ("x", "none", "margin")  # ρ_x · 0 고정 · ρ_x + DRIFT_MARGIN
RA_BG_GRID = (0.005, 0.006, 0.0075, 0.010)  # 앵커 게이트 후보 (0.010 = #33 bg_level)
RA_LV_GRID = ("q90", "q95", "q99", "q995")  # 격자 수준 z 문턱 후보
RA_LOOK_GRID = (2, 3, 4, 5, 6)  # 앵커 시작 열람 후보
RA_OWN_GRID: tuple[str | None, ...] = ("q90", "q95", "q99", None)

# ── 규칙 표 — 10규칙(주) + 참고 13행 ─────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_X",
    "EB_X_DS",
    "EB_X_AC",
    "EB_X_ACDGC",
    "EB_X_ACDGLR",
    "EB_X_ACDGLRS",
    "EB_X_ACDGLRS_AR",
    "EB_X_ACDGLRS_AR_RA",
)
EXTRA_METHODS = (
    "EB_X_ACDGLRS_AR_RA_BG50",
    "EB_X_ACDGLRS_AR_RA_BG75",
    "EB_X_ACDGLRS_AR_RA_BG100",
    "EB_X_ACDGLRS_AR_RA_NOBG",
    "EB_X_ACDGLRS_AR_RA_CEIL",
    "EB_X_ACDGLRS_AR_RA_FLOOR",
    "EB_X_ACDGLRS_AR_RA_LVQ95",
    "EB_X_ACDGLRS_AR_RA_LVQ995",
    "EB_X_ACDGLRS_AR_RA_FROM4",
    "EB_X_ACDGLRS_AR_RA_FROM5",
    "EB_X_ACDGLRS_AR_RA_NORHO",
    "EB_X_ACDGLRS_AR_RA_MARGIN",
    "EB_X_ACDGLRS_AR_RA_OWNQ90",
    "EB_X_ACDGLRS_AR_RA_NOOWN",
)
ALL_METHODS = METHODS + EXTRA_METHODS

# #18~#33 규칙은 #33 모듈(그 안에서 #18~#32 로 위임)에 그대로 맡긴다.
DELEGATED = tuple(m for m in ALL_METHODS if m in D33.METHOD_SPEC or m in D33.METHODS)


def _spec(
    lv_q: str = RA_LV_Q,
    own_q: str | None = OWN_Q,
    quiet_q: str | None = AR_QUIET_Q,
    bg_level: float = BG_LEVEL,
    anchor_bg_max: float = RA_BG_MAX,
    anchor_scheme: str = RA_SCHEME,
    anchor_look_from: int = RA_LOOK_FROM,
    anchor_rho: str = RA_RHO,
    anchor: bool = True,
) -> dict[str, object]:
    return dict(
        level_mode="reset",
        adapt_level=True,  # 수준 z 문턱도 배경 비율 격자에서 (#33 은 고정)
        level_q=lv_q,
        own_q=own_q,
        quiet_q=quiet_q,
        bg_level=bg_level,
        adapt_bg=True,  # yt·yc 문턱 격자 적응 (#33)
        adapt_own=True,  # own 문턱 격자 적응 (#33)
        scheme=RATE_SCHEME,
        anchor=anchor,
        anchor_bg_max=anchor_bg_max,
        anchor_scheme=anchor_scheme,
        anchor_look_from=anchor_look_from,
        anchor_rho=anchor_rho,
    )


METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACDGLRS_AR_RA": _spec(),
    "EB_X_ACDGLRS_AR_RA_BG50": _spec(anchor_bg_max=0.005),
    "EB_X_ACDGLRS_AR_RA_BG75": _spec(anchor_bg_max=0.0075),
    "EB_X_ACDGLRS_AR_RA_BG100": _spec(anchor_bg_max=0.010),
    "EB_X_ACDGLRS_AR_RA_NOBG": _spec(anchor_bg_max=1.0),
    "EB_X_ACDGLRS_AR_RA_CEIL": _spec(anchor_scheme="ceil"),
    "EB_X_ACDGLRS_AR_RA_FLOOR": _spec(anchor_scheme="floor"),
    "EB_X_ACDGLRS_AR_RA_LVQ95": _spec(lv_q="q95"),
    "EB_X_ACDGLRS_AR_RA_LVQ995": _spec(lv_q="q995"),
    "EB_X_ACDGLRS_AR_RA_FROM4": _spec(anchor_look_from=4),
    "EB_X_ACDGLRS_AR_RA_FROM5": _spec(anchor_look_from=5),
    "EB_X_ACDGLRS_AR_RA_NORHO": _spec(anchor_rho="none"),
    "EB_X_ACDGLRS_AR_RA_MARGIN": _spec(anchor_rho="margin"),
    "EB_X_ACDGLRS_AR_RA_OWNQ90": _spec(own_q="q90"),
    "EB_X_ACDGLRS_AR_RA_NOOWN": _spec(own_q=None),
}

METHOD_LABELS = dict(D33.METHOD_LABELS)
METHOD_LABELS.update(
    {
        "EB_X_ACDGLRS_AR_RA": (
            "#34 추천 — #33 AR + 배경 비율 앵커 경계(_HI_OBF_RATE[bucket], "
            "관측 배경 비율 ≤ 0.6 % 일 때)"
        ),
        "EB_X_ACDGLRS_AR_RA_BG50": "#34 참고 — 앵커 게이트 0.5 %",
        "EB_X_ACDGLRS_AR_RA_BG75": "#34 참고 — 앵커 게이트 0.75 % (G2 2.50 % 한계선)",
        "EB_X_ACDGLRS_AR_RA_BG100": "#34 참고 — 앵커 게이트 1.0 % (= #33 bg_level)",
        "EB_X_ACDGLRS_AR_RA_NOBG": "#34 참고 — 앵커 게이트 없음 (G2 3.09 % 실패)",
        "EB_X_ACDGLRS_AR_RA_CEIL": "#34 참고 — 앵커 격자 올림",
        "EB_X_ACDGLRS_AR_RA_FLOOR": "#34 참고 — 앵커 격자 내림",
        "EB_X_ACDGLRS_AR_RA_LVQ95": "#34 참고 — 격자 수준 z 문턱 q95",
        "EB_X_ACDGLRS_AR_RA_LVQ995": "#34 참고 — 격자 수준 z 문턱 q995",
        "EB_X_ACDGLRS_AR_RA_FROM4": "#34 참고 — 앵커 시작 열람 4",
        "EB_X_ACDGLRS_AR_RA_FROM5": "#34 참고 — 앵커 시작 열람 5",
        "EB_X_ACDGLRS_AR_RA_NORHO": "#34 참고 — 앵커 ρ 0 고정 (과대산포 무시)",
        "EB_X_ACDGLRS_AR_RA_MARGIN": "#34 참고 — 앵커 ρ_x + DRIFT_MARGIN",
        "EB_X_ACDGLRS_AR_RA_OWNQ90": "#34 참고 — 자기 문턱 q90",
        "EB_X_ACDGLRS_AR_RA_NOOWN": "#34 참고 — 자기 시간 산포 조건 없음",
    }
)
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 비율별 β-이항 구적 DP 경계표 ─────────────────────────────────────────
_FIXED_CACHE: dict = {}
_BB_CACHE: dict = {}
_ANCHOR_CACHE: dict = {}


def fixed_hi_at(
    curve: str, level: float, theta: float
) -> tuple[int, ...]:
    """고정 이항 정확 DP 경계 hi_i — H0: p = theta 에서 누적 기각 확률 ≤ level·F(t_i).

    `day21.spending_gate.fixed_hi` 와 같은 DP 이되 기준 비율 theta 를 인자로 받는다.
    theta = THETA(0.02) 이면 `_HI_FIXED` 와 같아야 한다(계약 검산).
    """
    key = (curve, round(float(level), 12), round(float(theta), 8))
    if key in _FIXED_CACHE:
        return _FIXED_CACHE[key]
    dist = np.array([1.0])
    n_prev = 0
    cum = 0.0
    his: list[int] = []
    for n in LOOKS:
        tgt = SP21.spend_target(curve, n / N_MAX, level)
        dist = np.convolve(dist, SG.binom_pmf(n - n_prev, theta))
        tail = np.cumsum(dist[::-1])[::-1]
        cand = np.where(cum + tail <= tgt + 1e-15)[0]
        hi = int(cand[0]) if len(cand) else n + 1
        if hi <= n:
            cum += float(tail[hi])
            dist = dist.copy()
            dist[hi:] = 0.0
        his.append(hi)
        n_prev = n
    _FIXED_CACHE[key] = tuple(his)
    return _FIXED_CACHE[key]


def bb_hi_at(
    curve: str, rho: float, level: float, theta: float
) -> tuple[int, ...]:
    """베타-이항 구적 DP 경계 hi_i(curve, ρ, theta) — #19 방식 + 기준 비율 theta.

    잠재 실패율 p ~ Beta(평균 theta, 상관 ρ) 구적 노드 위에서 이항 DP 를 굴리고
    누적 소비 목표 level·F(t_i) 를 넘지 않는 가장 낮은 정수 경계를 고른다.
    """
    rho = float(rho)
    if rho <= 1e-12:
        return fixed_hi_at(curve, level, theta)
    key = (curve, round(float(level), 12), round(rho, 10), round(float(theta), 8))
    if key in _BB_CACHE:
        return _BB_CACHE[key]
    p, w = OG._beta_quadrature(rho, theta=theta)
    q_n = len(p)
    dist = [np.array([1.0]) for _ in range(q_n)]
    cum = np.zeros(q_n)
    n_prev = 0
    his: list[int] = []
    for n in LOOKS:
        tgt = SP21.spend_target(curve, n / N_MAX, level)
        d = n - n_prev
        tails = []
        wt = np.zeros(n + 1)
        for q in range(q_n):
            dist[q] = np.convolve(dist[q], SG.binom_pmf(d, float(p[q])))
            tl = np.cumsum(dist[q][::-1])[::-1]
            tails.append(tl)
            wt += w[q] * tl
        base = float(w @ cum)
        cand = np.where(base + wt <= tgt + 1e-15)[0]
        hi = int(cand[0]) if len(cand) else n + 1
        if hi <= n:
            for q in range(q_n):
                cum[q] += float(tails[q][hi])
                dist[q][hi:] = 0.0
        his.append(hi)
        n_prev = n
    _BB_CACHE[key] = tuple(his)
    return _BB_CACHE[key]


def anchor_table(
    theta: float, curve: str = ANCHOR_CURVE, level: float = ANCHOR_LEVEL
) -> np.ndarray:
    """비율 theta 의 ρ 격자 경계표 (45 × 8) int32."""
    key = (curve, round(float(level), 12), round(float(theta), 8))
    if key not in _ANCHOR_CACHE:
        _ANCHOR_CACHE[key] = np.array(
            [bb_hi_at(curve, float(r), level, theta) for r in RHO_FINE],
            dtype=np.int32,
        )
    return _ANCHOR_CACHE[key]


def build_anchor_tables(
    rates: tuple[float, ...] = ANCHOR_RATES,
    curve: str = ANCHOR_CURVE,
    level: float = ANCHOR_LEVEL,
) -> list[np.ndarray]:
    """비율 격자 네 벌의 경계표 — [k] = (45 × 8) int32."""
    return [anchor_table(r, curve, level) for r in rates]


def anchor_tables_json(tables: list[np.ndarray]) -> dict[str, list[list[int]]]:
    """경계표 네 벌 → JSON 저장용 {rate(str): [[8 int] × 45]}."""
    return {
        f"{rate:.3f}": [[int(x) for x in row] for row in tb.tolist()]
        for rate, tb in zip(ANCHOR_RATES, tables, strict=True)
    }


def anchor_index(bg_rate: np.ndarray, scheme: str = RA_SCHEME) -> np.ndarray:
    """관측 배경 비율 → 앵커 경계표 비율 인덱스 (reps, M) — day33.bucket_index 위임."""
    return D33.bucket_index(bg_rate, scheme)


def anchor_boundary_arrays(
    tables: list[np.ndarray],
    i: int,
    b_idx: np.ndarray,
    rho_idx: np.ndarray,
) -> np.ndarray:
    """열람 i 의 앵커 경계 (reps, M) — 비율 인덱스와 ρ 인덱스로 경계표에서 고른다."""
    stacked = np.stack([tb[:, i] for tb in tables])  # (4, 45)
    return stacked[b_idx, rho_idx].astype(np.int32)


def anchor_rho_index(
    rho_x: np.ndarray, mode: str = RA_RHO
) -> np.ndarray:
    """앵커 ρ 인덱스 — x: 규칙의 ρ_x · none: 0 고정 · margin: ρ_x + DRIFT_MARGIN."""
    if mode == "none":
        return np.zeros_like(rho_x, dtype=np.int32)
    if mode == "margin":
        return SP22.snap_rho(np.clip(rho_x + DRIFT_MARGIN, 0.0, RHO_CAP))
    return SP22.snap_rho(rho_x)


# ── B. 수준 돌출 인정 — 격자 적응 문턱 (#33 AR 골격 · lv z 도 격자) ───────────
def level_accept_arrays(
    hist,
    i: int,
    spec: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    cache: dict,
) -> tuple[np.ndarray, np.ndarray]:
    """열람 i 의 (원시 수준 돌출, 인정) — (reps, M).

    #33 AR 과 같은 네 조건(원시 z > 수준 문턱 · 배경 시간 산포 yt·yc ≤ quiet_q ·
    배경 수준 ≤ bg_level · 자기 시간 산포 ≤ own_q)인데, 적응 플래그가 켜진 통계는
    스트림의 관측 배경 비율이 속한 격자 비율의 문턱을 쓴다. `adapt_level` 이 켜지면
    수준 z 문턱도 격자에서 고른다(#33 에서 inert 였던 것을 이번 편은 켠다).
    """
    lq = str(spec.get("level_q", RA_LV_Q))
    qq = spec.get("quiet_q", AR_QUIET_Q)
    oq = spec.get("own_q", OWN_Q)
    bg = float(spec.get("bg_level", BG_LEVEL))
    scheme = str(spec.get("scheme", RATE_SCHEME))
    al = bool(spec.get("adapt_level", False))
    ab = bool(spec.get("adapt_bg", False))
    ao = bool(spec.get("adapt_own", False))
    key = ("lvacc34", lq, str(qq), str(oq), round(bg, 6), al, ab, ao, scheme, i)
    if key not in cache:
        st = D31.level_stat_arrays(hist, i, cache)
        bucket = D33.bucket_index(st["bg_rate"], scheme)
        if al:
            lthr: object = D33.rate_threshold_arrays(rate_cal, i, "lv", lq, bucket)
        else:
            lthr = float(level_thr[i][lq])
        raw = st["z"] > lthr
        acc = raw
        if qq is not None:
            if ab:
                yt_t: object = D33.rate_threshold_arrays(
                    rate_cal, i, "yt", str(qq), bucket
                )
                yc_t: object = D33.rate_threshold_arrays(
                    rate_cal, i, "yc", str(qq), bucket
                )
            else:
                tb = bg_thr[i]
                yt_t = float(tb[f"yt_{qq}"])
                yc_t = float(tb[f"yc_{qq}"])
            acc = acc & (st["log_yt_excl"] <= yt_t) & (st["log_yc_excl"] <= yc_t)
        if bg > 0.0:
            acc = acc & (st["bg_rate"] <= bg)
        if oq is not None:
            if ao:
                own_t: object = D33.rate_threshold_arrays(
                    rate_cal, i, "own", str(oq), bucket
                )
            else:
                own_t = float(own_thr[i][str(oq)])
            acc = acc & (D32.own_log_arrays(hist, i, cache) <= own_t)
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
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if method in DELEGATED:
        return D33.evaluate_method(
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
            cache,
        )
    if cache is None:
        cache = {}
    return _evaluate_anchor(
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
        anchor_tables,
        cache,
    )


def _evaluate_anchor(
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
    anchor_tables: list[np.ndarray],
    cache: dict,
) -> dict:
    """#33 AR 골격 + 수준 돌출 인정 열의 비율 앵커 경계 되돌리기."""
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
    anchor_stream = np.zeros(reps, bool)
    lv_cells = 0
    anc_cells = 0
    n_cells = 0
    lv_look_calls = 0.0
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    anc_on = bool(spec.get("anchor", True))
    anc_bg = float(spec.get("anchor_bg_max", RA_BG_MAX))
    anc_scheme = str(spec.get("anchor_scheme", RA_SCHEME))
    anc_from = int(spec.get("anchor_look_from", RA_LOOK_FROM))
    anc_rho = str(spec.get("anchor_rho", RA_RHO))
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
            hi = _HI_OBF[SP22.snap_rho(rho_x), i].astype(np.int32)
            hi_full = _HI_OBF[SP22.snap_rho(r_eb), i][:, None] + np.zeros_like(
                ka, dtype=np.int32
            )
            lv_hot = np.zeros(ka.shape, bool)
            if i >= MIN_LOOK:
                raw, acc = level_accept_arrays(
                    hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, cache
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
                    b_idx = anchor_index(st["bg_rate"][alive], anc_scheme)
                    r_idx = anchor_rho_index(rho_x, anc_rho)
                    ahi = anchor_boundary_arrays(anchor_tables, i, b_idx, r_idx)
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    use = lv_hot & bg_ok
                    hi = np.where(use, ahi, hi)
                    anc_cells += int(use.sum())
                    anchor_stream[alive_idx] |= use.any(axis=1)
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
        anchor_stream_pct=100.0 * float(anchor_stream.mean()),
        anchor_cell_pct=100.0 * anc_cells / max(n_cells, 1),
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
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#33 과 같은 식."""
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
    """#18~#33 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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


# ── 진단: 앵커 작동 · 판정 열람 ───────────────────────────────────────────────
PROFILE_SCENARIOS = (
    "G0",
    "G1",
    "G2",
    "G3",
    "B1",
    "B2",
    "B3",
    "B4",
    "B5",
)


def anchor_profile(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
) -> dict:
    """시나리오별 열람별 앵커 작동 · 판정 열람 · 배경 비율 중앙값."""
    spec = dict(METHOD_SPEC["EB_X_ACDGLRS_AR_RA"])
    eb20, ebx, burst_table, _to, _tm, _ts, loo_thr, _dp, _pd = tables
    out = {}
    for scn in PROFILE_SCENARIOS:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        stopped = np.zeros(reps, bool)
        runs = np.full(reps, float(N_MAX))
        screen_sticky = np.zeros(reps, bool)
        lv_seen = np.zeros(reps, bool)
        anc_seen = np.zeros(reps, bool)
        w_acc = np.zeros((reps, M_FULL))
        stat_acc = np.zeros(reps)
        anc_by_look: dict[str, float] = {}
        lv_by_look: dict[str, float] = {}
        stop_by_look: dict[str, float] = {}
        bg_med: dict[str, float] = {}
        for i, n in enumerate(LOOKS):
            alive = ~stopped
            if not alive.any():
                break
            ka = hist[i][alive]
            alive_idx = np.flatnonzero(alive)
            st = D31.level_stat_arrays(hist, i, cache)
            bg_med[str(i)] = 100.0 * float(np.median(st["bg_rate"]))
            if i == 0:
                hi = np.full(ka.shape, _HI_FIXED[0], dtype=np.int32)
            else:
                rho_x = SP26.ebx_arrays(hist, i, ebx, cache)["rho"][alive]
                rho20, _ = SP26.eb20_arrays(hist, i, eb20, cache)
                r_eb = rho20[alive]
                if i >= MIN_LOOK:
                    w = SP28.loo_weight_arrays(
                        hist, i, loo_thr, cache, MAP_TOP
                    )[alive]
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
                use = np.zeros(ka.shape, bool)
                if i >= MIN_LOOK:
                    _raw, acc = level_accept_arrays(
                        hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, cache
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
                    bg_ok = st["bg_rate"][alive] <= RA_BG_MAX
                    use = lv_hot & bg_ok
                    b_idx = anchor_index(st["bg_rate"][alive], RA_SCHEME)
                    r_idx = anchor_rho_index(rho_x, RA_RHO)
                    ahi = anchor_boundary_arrays(anchor_tables, i, b_idx, r_idx)
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    hi = np.where(use, ahi, hi)
                    anc_seen[alive_idx] |= use.any(axis=1)
                    anc_by_look[str(i)] = 100.0 * float(use.any(axis=1).mean())
            rej = ka >= hi
            anyr = rej.any(axis=1)
            stop_by_look[str(i)] = 100.0 * float(anyr.mean())
            if anyr.any():
                sel = alive_idx[anyr]
                stopped[sel] = True
                runs[sel] = n
        out[scn] = dict(
            stop_pct=100.0 * float(stopped.mean()),
            mean_runs=float(runs.mean()),
            lv_stream_pct=100.0 * float(lv_seen.mean()),
            anchor_stream_pct=100.0 * float(anc_seen.mean()),
            anchor_by_look=anc_by_look,
            lv_by_look=lv_by_look,
            stop_by_look=stop_by_look,
            bg_median_pct=bg_med,
        )
        print(f"  anchor profile {scn} done", flush=True)
    return out


# ── 스윕: 드리프트 · 버스트 · 점진 회귀 (주 규칙 10개) ───────────────────────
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
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#33 과 같은 시드)."""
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
                rate_cal,
                anchor_tables,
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
                        anchor_pct=rec[m].get("anchor_stream_pct", 0.0),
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
                rate_cal,
                anchor_tables,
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
                        anchor_pct=rec[m].get("anchor_stream_pct", 0.0),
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
                rate_cal,
                anchor_tables,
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
SWEEP_SCNS = ("G1", "G2", "G3", "B1", "B4")
SWEEP_SIGMAS = (0.30, 0.45)

SWEEP_GROUPS = ("bg_max", "lv_q", "scheme", "look_from", "rho", "own_q")
SWEEP_PART_A = ("bg_max", "lv_q")
SWEEP_PART_B = ("scheme", "look_from")
SWEEP_PART_C = ("rho", "own_q")


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #33 과 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_specs(groups: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """스윕 (그룹, 라벨, spec) 목록 — 그룹 순서와 행 순서를 고정한다."""
    specs: list[tuple[str, str, dict]] = []
    for bg in RA_BG_GRID:
        lab = f"bg_{int(round(bg * 10000)):03d}"
        specs.append(("bg_max", lab, _spec(anchor_bg_max=bg)))
    specs.append(("bg_max", "bg_none", _spec(anchor_bg_max=1.0)))
    for lq in RA_LV_GRID:
        specs.append(("lv_q", f"lv_{lq}", _spec(lv_q=lq)))
    for sc in RATE_SCHEMES:
        specs.append(("scheme", f"scheme_{sc}", _spec(anchor_scheme=sc)))
    for lf in RA_LOOK_GRID:
        specs.append(("look_from", f"from_{lf}", _spec(anchor_look_from=lf)))
    for rm in RA_RHO_MODES:
        specs.append(("rho", f"rho_{rm}", _spec(anchor_rho=rm)))
    for oq in RA_OWN_GRID:
        lab = "own_none" if oq is None else f"own_{oq}"
        specs.append(("own_q", lab, _spec(own_q=oq)))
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
    cache: dict,
) -> dict:
    return _evaluate_anchor(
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
        anchor_tables,
        cache,
    )


def run_anchor_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    hists: dict | None = None,
    groups: tuple[str, ...] = SWEEP_GROUPS,
) -> dict:
    """운용점 스윕 — 앵커 게이트 · 격자 수준 z · 격자 선택 · 시작 열람 · ρ · 자기."""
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
                hs[scn],
                spec,
                nm,
                bm,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                own_thr,
                rate_cal,
                anchor_tables,
                cache,
            )
            rows[label][scn] = float(r["p_block"] if good else r["power_any"])
            rows[label][f"{scn}_lv"] = float(r["level_stream_pct"])
            rows[label][f"{scn}_anc"] = float(r["anchor_stream_pct"])
            for k in [k for k in cache if k[0] == "lvacc34"]:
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
                hist,
                spec,
                nm,
                bm,
                tables,
                gate_thr,
                screen_thr,
                level_thr,
                bg_thr,
                own_thr,
                rate_cal,
                anchor_tables,
                cache,
            )
            rows[label][tag] = float(r["p_block"])
            for k in [k for k in cache if k[0] == "lvacc34"]:
                del cache[k]
        del cache, hist
        print(f"  sweep drift sigma={sigma} done", flush=True)
    out: dict = {"scenarios": list(SWEEP_SCNS), "sigmas": list(SWEEP_SIGMAS)}
    for g in groups:
        out[g] = [rows[label] for gg, label, _ in specs if gg == g]
    return out


# ── 표 · 실행 ────────────────────────────────────────────────────────────────
def _tables(reps: int, rate_reps: int = RATE_REPS) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = D33._tables(reps, rate_reps)
    meta["anchor_tables"] = build_anchor_tables()
    print(
        "  rate-anchored boundary tables "
        f"{list(ANCHOR_RATES)} ready (45 rho x 8 looks each)",
        flush=True,
    )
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
    anchor_tables = meta["anchor_tables"]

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
        rate_grid=list(RATE_GRID),
        rate_labels=list(RATE_LABELS),
        rate_reps=int(rate_reps),
        rate_seed=RATE_SEED,
        rate_scheme=RATE_SCHEME,
        rate_schemes=list(RATE_SCHEMES),
        ar_quiet_q=AR_QUIET_Q,
        ar_own_q=AR_OWN_Q,
        anchor_rates=list(ANCHOR_RATES),
        anchor_curve=ANCHOR_CURVE,
        anchor_level=ANCHOR_LEVEL,
        ra_bg_max=RA_BG_MAX,
        ra_lv_q=RA_LV_Q,
        ra_scheme=RA_SCHEME,
        ra_look_from=RA_LOOK_FROM,
        ra_rho=RA_RHO,
        ra_rho_modes=list(RA_RHO_MODES),
        ra_bg_grid=list(RA_BG_GRID),
        ra_lv_grid=list(RA_LV_GRID),
        ra_look_grid=list(RA_LOOK_GRID),
        ra_own_grid=[str(x) for x in RA_OWN_GRID],
        anchor_tables=anchor_tables_json(anchor_tables),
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
            hists,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["anchor_profile"] = anchor_profile(
            hists,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
        )
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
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
        sw = run_anchor_sweeps(
            reps,
            tables,
            gate_thr,
            screen_thr,
            level_thr,
            bg_thr,
            own_thr,
            rate_cal,
            anchor_tables,
            hists,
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
    print("\n== 10개 주 규칙 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:18]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<18} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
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
