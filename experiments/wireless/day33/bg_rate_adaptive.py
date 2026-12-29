"""무선 FW QA #33 — 배경 비율에 맞춘 적응 문턱 (background-rate-adaptive thresholds).

무선 FW QA #32 는 수준 돌출 인정에 후보 열 자기 시간 산포 조용 조건을 더해
`EB_X_ACDGLRS` 로 B1 90.32 % · B4 73.42 % · G3 0.74 % 를 얻고 5/8 에 머물렀다.
남은 빨간 칸은 miss 급성(B1 9.68 %) · miss 점진(B4 26.58 %) · savings(3.03 %)다.
#32 의 README 가 가리킨 병목은 하나였다 — 문턱 셋(수준 돌출 z · 배경 시간 산포
log yt/log yc · 자기 시간 산포 log φ_time)을 모두 **안정 θ = 2 % 앙상블**에서만
맞췄는데, 급성 회귀(B1·B2)와 점진 회귀(B4)의 **배경 11열은 0.5 %** 다. 이산
계수에서 피어슨 분산비의 영 분포는 배경 비율에 따라 달라진다(예: 열람 6
log yc q0.95 가 0.5 % 에서 −0.45, 2 % 에서 −0.96).

#33 은 배경 비율 격자 R = {0.5, 1.0, 1.5, 2.0} % (= 0.25θ … θ)마다 안정 i.i.d.
앙상블을 따로 만들어(각 8,000 스트림) 열람별 문턱표 네 벌을 만들고, 스트림마다
관측된 **배경 비율**(나머지 11열 중앙값 K/n · `bg_rate`)을 로그 눈금에서 가장
가까운 격자 비율로 반올림해 그 비율의 문턱을 쓴다.

  A. **EB_X_ACDGLRS_AR (추천)** — #32 규칙에서 배경 시간 산포(yt·yc)와 자기
     시간 산포(own) 문턱을 배경 비율 격자에서 고른다. 수준 돌출 z 문턱과 배경
     수준 1.0 % 컷은 그대로 둔다(수준 z 문턱은 격자 사이 차이가 작고, 4~5열람
     에서 오히려 높아 인정만 깎는 것을 프로토에서 확인했다).

  B. **이른 열람 완화 (early-look)** — 열람 2~3 에서만 수준 돌출 z 문턱을
     q99 → q95/q90 으로 낮춰 인정을 늘리는 변형. 고정 OBF 경계 `_HI_FIXED`
     (열람 2~4 = 16·20·21)는 5 % 회귀 열이 열람 2~4 에 닿을 수 있는 값이 아니다
     (n=40 기대 실패 2). 그래서 이른 열람 인정은 **탐지에 inert** 이고 오히려
     G2·G3 인정만 늘린다 — 채택하지 않는다.

  C. **스윕** — 격자 선택 규칙(가까운 로그 눈금 · 올림 · 내림), 적응 범위
     (없음 · 배경만 · 자기만 · 둘 다 · 셋 다), 자기 문턱(q50~q99 · 없음), 배경
     시간 산포 문턱(q50~q99 · 없음), 적응 시작 열람(2~6), 이른 열람 완화(q95·q90).

  D. **진단** — 시나리오별 배경 비율 격자 분포(어느 비율 버킷에 들어가는가),
     기준 #32 와 적응 규칙의 열람별 인정 스트림 비율.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#32 와 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day33/bg_rate_adaptive.py \\
        --json reports/wireless-day33/run.json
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
from experiments.wireless.day32 import self_dispersion as D32

# ── #17~#32 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D32.RUN_S
THETA = D32.THETA
THETA_OK = D32.THETA_OK
ALPHA_SIDE = D32.ALPHA_SIDE
LOOKS = D32.LOOKS
N_MAX = D32.N_MAX
M_FULL = D32.M_FULL
INTERVALS = D32.INTERVALS
LEVEL = D32.LEVEL
REPS_DEFAULT = D32.REPS_DEFAULT
SEED_BASE = D32.SEED_BASE
RHO_CAP = D32.RHO_CAP
CROSS_TRIM = D32.CROSS_TRIM
BURST_LEN = D32.BURST_LEN
BURST_P = D32.BURST_P
BURST_BASE = D32.BURST_BASE
SCENARIOS = D32.SCENARIOS
SCENARIO_ORDER = D32.SCENARIO_ORDER
GOOD_SCENARIOS = D32.GOOD_SCENARIOS
BAD_SCENARIOS = D32.BAD_SCENARIOS
DRIFT_SIGMAS = D32.DRIFT_SIGMAS
DRIFT_PHI = D32.DRIFT_PHI
BURST_RATES = D32.BURST_RATES
RAMP_ENDS = D32.RAMP_ENDS
_HI_OBF = D32._HI_OBF
_HI_FIXED = D32._HI_FIXED
DRIFT_MARGIN = D32.DRIFT_MARGIN
BASELINES = D32.BASELINES
BASELINE_REPS = D32.BASELINE_REPS
BASELINE_SEED = D32.BASELINE_SEED
CAL_REPS = D32.CAL_REPS
CAL_MIX = D32.CAL_MIX
N_CAL_DRIFT = D32.N_CAL_DRIFT
PRIOR_DRIFT = D32.PRIOR_DRIFT
MIN_LOOK = D32.MIN_LOOK
MIN_INFO = D32.MIN_INFO
MIN_LOO_INFO = D32.MIN_LOO_INFO
MAP_TOP = D32.MAP_TOP
ADAPT_K = D32.ADAPT_K
LV_SMOOTH = D32.LV_SMOOTH
QLABEL = D32.QLABEL
LEVEL_QLABELS = D32.LEVEL_QLABELS
LEVEL_Q = D32.LEVEL_Q
OWN_QLABELS = D32.OWN_QLABELS
OWN_Q = D32.OWN_Q
BG_QUIET_QLABELS = D32.BG_QUIET_QLABELS
BG_QUIET_Q = D32.BG_QUIET_Q
BG_LEVEL = D32.BG_LEVEL
BG_LEVELS = D32.BG_LEVELS
LEVEL_MODES = D32.LEVEL_MODES

# ── #33 설정 — 배경 비율 격자 ────────────────────────────────────────────────
RATE_GRID: tuple[float, ...] = (0.005, 0.010, 0.015, 0.020)  # 0.25θ · 0.5θ · 0.75θ · θ
RATE_LABELS: tuple[str, ...] = ("0.5 %", "1.0 %", "1.5 %", "2.0 %")
RATE_REPS = 8000  # 격자 비율 하나당 안정 i.i.d. 스트림 수
RATE_SEED = 20261290  # 격자 비율 순서대로 RATE_SEED + k
RATE_SCHEMES = ("nearest_log", "ceil", "floor")
RATE_SCHEME = "nearest_log"  # 운영점 — 로그 눈금에서 가장 가까운 격자 비율
AR_QUIET_Q = "q99"  # 운영점 — 적응 격자에서 배경 시간 산포 문턱 분위수
AR_OWN_Q = OWN_Q  # 운영점 — 자기 시간 산포 문턱 q0.95 (그대로)
EARLY_QLABELS = ("q95", "q90")  # 이른 열람 완화 후보
EARLY_UNTIL = 3  # 열람 2~3 에만 적용
ADAPT_FROM_GRID = (2, 3, 4, 5, 6)  # 적응 시작 열람 후보

# ── 규칙 표 — 9규칙(주) + 참고 16행 ─────────────────────────────────────────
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
)
EXTRA_METHODS = (
    "EB_X_ACDGLRS_AR_Q95",
    "EB_X_ACDGLRS_AR_CEIL",
    "EB_X_ACDGLRS_AR_FLOOR",
    "EB_X_ACDGLRS_AR_LV",
    "EB_X_ACDGLRS_AR_BG",
    "EB_X_ACDGLRS_AR_OWN",
    "EB_X_ACDGLRS_AR_ALL",
    "EB_X_ACDGLRS_AR_F5",
    "EB_X_ACDGLRS_AR_F6",
    "EB_X_ACDGLRS_AR_OWNQ90",
    "EB_X_ACDGLRS_AR_OWNQ99",
    "EB_X_ACDGLRS_E95",
    "EB_X_ACDGLRS_E90",
    "EB_X_ACDGLRS_AR_E95",
    "EB_X_ACDGLRS_AR_GUARD",
)
ALL_METHODS = METHODS + EXTRA_METHODS

# #18~#29 규칙은 #29 모듈, #30 규칙은 #30 모듈, #31 규칙은 #31 모듈,
# #32 규칙(EB_X_ACDGLRS 포함)은 #32 모듈에 위임한다.
DELEGATED_29 = tuple(m for m in ALL_METHODS if m in D30.DELEGATED)
DELEGATED_30 = tuple(m for m in ALL_METHODS if m in D30.METHOD_SPEC)
DELEGATED_31 = tuple(m for m in ALL_METHODS if m in D31.METHOD_SPEC)
DELEGATED_32 = tuple(m for m in ALL_METHODS if m in D32.METHOD_SPEC)
DELEGATED = DELEGATED_29 + DELEGATED_30 + DELEGATED_31 + DELEGATED_32


def _spec(
    mode: str = "reset",
    own_q: str | None = OWN_Q,
    quiet_q: str | None = BG_QUIET_Q,
    bg_level: float = BG_LEVEL,
    level_q: str = LEVEL_Q,
    adapt_level: bool = False,
    adapt_bg: bool = False,
    adapt_own: bool = False,
    scheme: str = RATE_SCHEME,
    adapt_from: int = MIN_LOOK,
    early_q: str | None = None,
    early_until: int = EARLY_UNTIL,
) -> dict[str, object]:
    return dict(
        level_mode=mode,
        own_q=own_q,
        quiet_q=quiet_q,
        bg_level=bg_level,
        level_q=level_q,
        adapt_level=adapt_level,
        adapt_bg=adapt_bg,
        adapt_own=adapt_own,
        scheme=scheme,
        adapt_from=adapt_from,
        early_q=early_q,
        early_until=early_until,
    )


METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACDGLRS_AR": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, own_q=AR_OWN_Q
    ),
    "EB_X_ACDGLRS_AR_Q95": _spec(adapt_bg=True, adapt_own=True, quiet_q="q95"),
    "EB_X_ACDGLRS_AR_CEIL": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, scheme="ceil"
    ),
    "EB_X_ACDGLRS_AR_FLOOR": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, scheme="floor"
    ),
    "EB_X_ACDGLRS_AR_LV": _spec(adapt_level=True, quiet_q=AR_QUIET_Q),
    "EB_X_ACDGLRS_AR_BG": _spec(adapt_bg=True, quiet_q=AR_QUIET_Q),
    "EB_X_ACDGLRS_AR_OWN": _spec(adapt_own=True, quiet_q=AR_QUIET_Q),
    "EB_X_ACDGLRS_AR_ALL": _spec(
        adapt_level=True, adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q
    ),
    "EB_X_ACDGLRS_AR_F5": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, adapt_from=5
    ),
    "EB_X_ACDGLRS_AR_F6": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, adapt_from=6
    ),
    "EB_X_ACDGLRS_AR_OWNQ90": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, own_q="q90"
    ),
    "EB_X_ACDGLRS_AR_OWNQ99": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, own_q="q99"
    ),
    "EB_X_ACDGLRS_E95": _spec(early_q="q95"),
    "EB_X_ACDGLRS_E90": _spec(early_q="q90"),
    "EB_X_ACDGLRS_AR_E95": _spec(
        adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, early_q="q95"
    ),
    "EB_X_ACDGLRS_AR_GUARD": _spec(
        mode="guard", adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q
    ),
}

METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#32 기준선)",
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
    "EB_X_ACDGLRS_AR": (
        "#33 추천 — #32 골격 + 배경 비율 격자(0.5·1.0·1.5·2.0 %)에서 고른 배경 "
        "시간 산포(q0.99)·자기 시간 산포(q0.95) 문턱 (관측 배경 비율 로그 최근접)"
    ),
    "EB_X_ACDGLRS_AR_Q95": (
        "#33 참고 — 적응 격자 + 배경 시간 산포 문턱 q0.95 (보수 운영점)"
    ),
    "EB_X_ACDGLRS_AR_CEIL": "#33 참고 — 격자 올림(관측 배경 비율 이상 첫 격자)",
    "EB_X_ACDGLRS_AR_FLOOR": "#33 참고 — 격자 내림(관측 배경 비율 이하 마지막 격자)",
    "EB_X_ACDGLRS_AR_LV": "#33 참고 — 수준 돌출 z 문턱만 배경 비율 적응",
    "EB_X_ACDGLRS_AR_BG": "#33 참고 — 배경 시간 산포 문턱만 배경 비율 적응",
    "EB_X_ACDGLRS_AR_OWN": "#33 참고 — 자기 시간 산포 문턱만 배경 비율 적응",
    "EB_X_ACDGLRS_AR_ALL": "#33 참고 — 세 문턱 모두 배경 비율 적응",
    "EB_X_ACDGLRS_AR_F5": "#33 참고 — 열람 5부터 적응",
    "EB_X_ACDGLRS_AR_F6": "#33 참고 — 열람 6부터 적응",
    "EB_X_ACDGLRS_AR_OWNQ90": "#33 참고 — 자기 산포 문턱 q0.90 (적응)",
    "EB_X_ACDGLRS_AR_OWNQ99": "#33 참고 — 자기 산포 문턱 q0.99 (적응)",
    "EB_X_ACDGLRS_E95": "#33 참고 — 이른 열람(2~3) 수준 돌출 문턱 q95 (적응 없음)",
    "EB_X_ACDGLRS_E90": "#33 참고 — 이른 열람(2~3) 수준 돌출 문턱 q90 (적응 없음)",
    "EB_X_ACDGLRS_AR_E95": "#33 참고 — 적응 문턱 + 이른 열람 q95",
    "EB_X_ACDGLRS_AR_GUARD": "#33 참고 — 경계 되돌리기 대신 가드 면제만 (적응 문턱)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 배경 비율 격자 캘리브레이션 ──────────────────────────────────────────
def build_rate_calibration(
    rate_reps: int = RATE_REPS, seed: int = RATE_SEED
) -> dict[str, dict[str, dict[str, object]]]:
    """격자 비율마다 안정 i.i.d. 앙상블 → 열람별 문턱표.

    반환: {rate(str): {look(str): {n, lv{q}, yt{q}, yc{q}, own{q}}}}
    lv 는 스트림 최댓값 max_m z_m 의 분위수, yt·yc·own 은 지표 셀 분포의 분위수.
    """
    out: dict[str, dict[str, dict[str, object]]] = {}
    for k, rate in enumerate(RATE_GRID):
        hist, _ = OG.simulate_iid(
            [(tuple(range(M_FULL)), rate)],
            rate_reps,
            np.random.default_rng(seed + k),
        )
        cache: dict = {}
        rows: dict[str, dict[str, object]] = {}
        for i in range(MIN_LOOK, len(LOOKS)):
            st = D31.level_stat_arrays(hist, i, cache)
            mx = st["z"].max(axis=1)
            yt = st["log_yt_excl"].ravel()
            yc = st["log_yc_excl"].ravel()
            own = D32.own_log_arrays(hist, i, cache).ravel()
            rows[str(i)] = dict(
                n=int(LOOKS[i]),
                n_streams=int(rate_reps),
                lv={
                    lb: float(np.quantile(mx, QLABEL[lb])) for lb in LEVEL_QLABELS
                },
                yt={lb: float(np.quantile(yt, QLABEL[lb])) for lb in QLABEL},
                yc={lb: float(np.quantile(yc, QLABEL[lb])) for lb in QLABEL},
                own={lb: float(np.quantile(own, QLABEL[lb])) for lb in QLABEL},
            )
        out[str(rate)] = rows
    return out


def rate_grid_values() -> np.ndarray:
    return np.asarray(RATE_GRID, dtype=float)


def bucket_index(bg_rate: np.ndarray, scheme: str = RATE_SCHEME) -> np.ndarray:
    """관측 배경 비율 (reps, M) → 격자 비율 인덱스 (reps, M) 정수 배열."""
    grid = rate_grid_values()
    if scheme == "ceil":
        idx = np.searchsorted(grid, bg_rate - 1e-12, side="left")
    elif scheme == "floor":
        idx = np.searchsorted(grid, bg_rate + 1e-12, side="right") - 1
    elif scheme == "nearest_log":
        lr = np.log(np.maximum(bg_rate, RATE_GRID[0]))
        idx = np.argmin(np.abs(lr[..., None] - np.log(grid)), axis=-1)
    else:
        raise ValueError(scheme)
    return np.clip(idx, 0, len(RATE_GRID) - 1).astype(np.int32)


def rate_threshold_arrays(
    rate_cal: dict, i: int, stat: str, label: str, bucket: np.ndarray
) -> np.ndarray:
    """격자 문턱 (4,) → 버킷 배열 (reps, M) 모양의 문턱 배열."""
    vals = np.array(
        [
            float(rate_cal[str(rate)][str(i)][stat][label])  # type: ignore[index]
            for rate in RATE_GRID
        ],
        dtype=float,
    )
    return vals[bucket]


def rate_threshold_scalar(
    rate_cal: dict, i: int, stat: str, label: str, rate: float
) -> float:
    """격자 비율 하나의 문턱 (진단·계약용)."""
    return float(rate_cal[str(rate)][str(i)][stat][label])  # type: ignore[index]


# ── B. 수준 돌출 인정 — 기준 #32 + 배경 비율 적응 문턱 ────────────────────────
def _adapt_active(spec: dict, i: int) -> bool:
    if i < int(spec.get("adapt_from", MIN_LOOK)):
        return False
    return bool(
        spec.get("adapt_level", False)
        or spec.get("adapt_bg", False)
        or spec.get("adapt_own", False)
    )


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

    #32 와 같은 네 조건(원시 z > level_q · 배경 시간 산포 yt·yc ≤ quiet_q · 배경
    수준 ≤ bg_level · 자기 시간 산포 ≤ own_q)에, 적응 플래그가 켜진 통계는
    스트림의 관측 배경 비율이 속한 격자 비율의 문턱을 쓴다.
    `early_q` 는 열람 i ≤ early_until 에서 수준 z 문턱만 바꾸는 이른 열람 완화다.
    """
    lq = str(spec.get("level_q", LEVEL_Q))
    qq = spec.get("quiet_q", BG_QUIET_Q)
    oq = spec.get("own_q", OWN_Q)
    bg = float(spec.get("bg_level", BG_LEVEL))
    scheme = str(spec.get("scheme", RATE_SCHEME))
    eq = spec.get("early_q")
    eu = int(spec.get("early_until", EARLY_UNTIL))
    al = bool(spec.get("adapt_level", False)) and _adapt_active(spec, i)
    ab = bool(spec.get("adapt_bg", False)) and _adapt_active(spec, i)
    ao = bool(spec.get("adapt_own", False)) and _adapt_active(spec, i)
    lq_i = str(eq) if (eq is not None and i <= eu) else lq
    key = (
        "lvacc33",
        lq_i,
        str(qq),
        str(oq),
        round(bg, 6),
        al,
        ab,
        ao,
        scheme,
        str(eq),
        eu,
        i,
    )
    if key not in cache:
        st = D31.level_stat_arrays(hist, i, cache)
        bucket = None
        if al or ab or ao:
            bucket = bucket_index(st["bg_rate"], scheme)
        if al and bucket is not None:
            lthr: object = rate_threshold_arrays(rate_cal, i, "lv", lq_i, bucket)
        else:
            lthr = float(level_thr[i][lq_i])
        raw = st["z"] > lthr
        acc = raw
        if qq is not None:
            tb = bg_thr[i]
            if ab and bucket is not None:
                yt_t: object = rate_threshold_arrays(
                    rate_cal, i, "yt", str(qq), bucket
                )
                yc_t: object = rate_threshold_arrays(
                    rate_cal, i, "yc", str(qq), bucket
                )
            else:
                yt_t = float(tb[f"yt_{qq}"])
                yc_t = float(tb[f"yc_{qq}"])
            acc = acc & (st["log_yt_excl"] <= yt_t) & (st["log_yc_excl"] <= yc_t)
        if bg > 0.0:
            acc = acc & (st["bg_rate"] <= bg)
        if oq is not None:
            if ao and bucket is not None:
                own_t: object = rate_threshold_arrays(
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
    if method in DELEGATED_32:
        return D32.evaluate_method(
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
    spec = dict(METHOD_SPEC[method])
    return _evaluate_rate(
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
        rate_cal,
        cache,
    )


def _evaluate_rate(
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
    cache: dict,
) -> dict:
    """#32 골격(EB_X_ACDGLRS) + 배경 비율 적응 문턱 — 경계 되돌리기/가드 면제."""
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
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#32 와 같은 식."""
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
    """#18~#32 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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


# ── 진단: 배경 비율 버킷 분포 · 적응 vs 기준 인정 ─────────────────────────────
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


def rate_profile(
    hists: dict,
    rate_cal: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
) -> dict:
    """시나리오별 배경 비율 격자 분포 · 적응(#33) vs 기준(#32) 인정 스트림 비율."""
    sp_ad = dict(METHOD_SPEC["EB_X_ACDGLRS_AR"])
    sp_base = dict(D32.METHOD_SPEC["EB_X_ACDGLRS"])
    out = {}
    for scn in PROFILE_SCENARIOS:
        hist = hists[scn]
        cache: dict = {}
        reps = hist[0].shape[0]
        raw_seen = np.zeros(reps, bool)
        base_seen = np.zeros(reps, bool)
        ad_seen = np.zeros(reps, bool)
        raw_by: dict[str, float] = {}
        base_by: dict[str, float] = {}
        ad_by: dict[str, float] = {}
        bucket_share: dict[str, dict[str, float]] = {}
        bucket_med: dict[str, dict[str, float]] = {}
        for i in range(MIN_LOOK, len(LOOKS)):
            st = D31.level_stat_arrays(hist, i, cache)
            b = bucket_index(st["bg_rate"], RATE_SCHEME)
            shares = {
                f"{rate:.3f}": 100.0 * float((b == k).mean())
                for k, rate in enumerate(RATE_GRID)
            }
            bucket_share[str(i)] = shares
            bucket_med[str(i)] = {
                "bg_rate_med_pct": 100.0 * float(np.median(st["bg_rate"]))
            }
            raw, acc_ad = level_accept_arrays(
                hist, i, sp_ad, level_thr, bg_thr, own_thr, rate_cal, cache
            )
            _, acc_base = D32.level_accept_arrays(
                hist, i, sp_base, level_thr, bg_thr, own_thr, cache
            )
            raw_seen |= raw.any(axis=1)
            base_seen |= acc_base.any(axis=1)
            ad_seen |= acc_ad.any(axis=1)
            raw_by[str(i)] = 100.0 * float(raw.any(axis=1).mean())
            base_by[str(i)] = 100.0 * float(acc_base.any(axis=1).mean())
            ad_by[str(i)] = 100.0 * float(acc_ad.any(axis=1).mean())
        out[scn] = dict(
            raw_stream_pct=100.0 * float(raw_seen.mean()),
            base_stream_pct=100.0 * float(base_seen.mean()),
            ad_stream_pct=100.0 * float(ad_seen.mean()),
            raw_by_look=raw_by,
            base_by_look=base_by,
            ad_by_look=ad_by,
            bucket_share_by_look=bucket_share,
            bucket_median_by_look=bucket_med,
        )
        print(f"  rate profile {scn} done", flush=True)
    return out


# ── 스윕: 드리프트 · 버스트 · 점진 회귀 (주 규칙 9개) ────────────────────────
def run_drift_sweep(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#32 와 같은 시드)."""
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
    rate_cal: dict,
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
    rate_cal: dict,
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

SWEEP_GROUPS = ("scheme", "scope", "own_q", "bg_q", "adapt_from", "early")
SWEEP_PART_A = ("scheme", "scope")
SWEEP_PART_B = ("own_q", "bg_q")
SWEEP_PART_C = ("adapt_from", "early")


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #32 run_drift_sweep 과 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_specs(groups: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """스윕 (그룹, 라벨, spec) 목록 — 그룹 순서와 행 순서를 고정한다."""
    specs: list[tuple[str, str, dict]] = []
    for sc in RATE_SCHEMES:
        specs.append(
            ("scheme", f"scheme_{sc}", _spec(adapt_bg=True, adapt_own=True, scheme=sc))
        )
    spec_scope: tuple[tuple[str, dict], ...] = (
        ("none", _spec()),
        ("bg", _spec(adapt_bg=True)),
        ("own", _spec(adapt_own=True)),
        ("bg+own", _spec(adapt_bg=True, adapt_own=True)),
        ("all", _spec(adapt_level=True, adapt_bg=True, adapt_own=True)),
    )
    for label, sp in spec_scope:
        specs.append(("scope", f"scope_{label}", sp))
    for oq in OWN_QLABELS:
        specs.append(
            (
                "own_q",
                f"own_{oq}",
                _spec(adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, own_q=oq),
            )
        )
    specs.append(
        (
            "own_q",
            "own_none",
            _spec(adapt_bg=True, adapt_own=True, quiet_q=AR_QUIET_Q, own_q=None),
        )
    )
    for bq in BG_QUIET_QLABELS:
        specs.append(
            (
                "bg_q",
                f"bg_{bq}",
                _spec(adapt_bg=True, adapt_own=True, quiet_q=bq),
            )
        )
    specs.append(
        ("bg_q", "bg_none", _spec(adapt_bg=True, adapt_own=True, quiet_q=None))
    )
    for f in ADAPT_FROM_GRID:
        specs.append(
            (
                "adapt_from",
                f"from_{f}",
                _spec(
                    adapt_bg=True,
                    adapt_own=True,
                    quiet_q=AR_QUIET_Q,
                    adapt_from=f,
                ),
            )
        )
    specs.append(("early", "early_none", _spec()))
    for eq in EARLY_QLABELS:
        specs.append(("early", f"early_{eq}", _spec(early_q=eq)))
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
    cache: dict,
) -> dict:
    return _evaluate_rate(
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
        cache,
    )


def run_rate_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    hists: dict | None = None,
    groups: tuple[str, ...] = SWEEP_GROUPS,
) -> dict:
    """운용점 스윕 — 격자 선택 · 적응 범위 · 자기/배경 문턱 · 시작 열람 · 이른 열람."""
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
                hs[scn], spec, nm, bm, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, cache,
            )
            rows[label][scn] = float(r["p_block"] if good else r["power_any"])
            rows[label][f"{scn}_lv"] = float(r["level_stream_pct"])
            for k in [k for k in cache if k[0] == "lvacc33"]:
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
                hist, spec, nm, bm, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, cache,
            )
            rows[label][tag] = float(r["p_block"])
            for k in [k for k in cache if k[0] == "lvacc33"]:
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
    meta = D32._tables(reps)
    meta["rate_cal"] = build_rate_calibration(rate_reps, RATE_SEED)
    print(
        f"  rate calibration grid {list(RATE_GRID)} × {rate_reps} streams ready",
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
        early_qlabels=list(EARLY_QLABELS),
        early_until=EARLY_UNTIL,
        adapt_from_grid=list(ADAPT_FROM_GRID),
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
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, rate_cal
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["rate_profile"] = rate_profile(
            hists, rate_cal, level_thr, bg_thr, own_thr
        )
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, rate_cal
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, rate_cal
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, rate_cal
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
        sw = run_rate_sweeps(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr, rate_cal,
            hists, groups,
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
    print("\n== 9개 주 규칙 — 정상 4(차단률) · 불량 5(검출력) % ==")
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
