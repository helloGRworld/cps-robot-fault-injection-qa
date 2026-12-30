"""무선 FW QA #35 — 중앙값 로버스트 배경 산포 + 이른 열람 앵커(Pocock).

무선 FW QA #34 는 배경 비율 앵커 경계표로 `EB_X_ACDGLRS_AR_RA` 를 내어 시리즈 첫
**7/8** 을 지났다(G1 0.22 · G0 0.23 · G2 2.44 · G3 1.12 · B1 98.51 · B4 94.93 ·
B3w 0.29 · savings 10.20 ✗). 남은 과제는 셋이다.

  1. **B5 (3개 지표 급성 5 % 회귀) — 검출 4.17 %.** 수준 돌출 인정의 배경 교차 산포
     `yc`(#22 `cross_dispersion_excl`)는 후보를 뺀 11열의 z² 을 양끝 1개씩 빼고 평균한다
     (trim=1 → 9열 평균). 후보가 회귀 열일 때 나머지 11열에는 회귀 열이 **둘** 남아 있어
     하나만 잘려 나가고 하나가 평균을 부풀린다 — 열람 5 에서 `yc` 조건 통과율 20.6 %,
     열람 6 에서 0.6 % 로 떨어진다(같은 열람 `yt` 98.7 % · `own` 93.2 % · `bg` 84.2 %).
     #35 는 후보를 뺀 11열의 **중앙값**으로 시간 산포(`yt_med`)와 교차 산포(`yc_med`)를
     다시 재고, 같은 비율 격자 i.i.d. 앙상블에서 문턱을 다시 보정한다.
  2. **savings 10.20 % (기준 ≥ 20 %).** 평균 런이 B4 696.8 · B5 741.3 · B3 748.1 로
     열람 6~7 에 몰려 있다. #34 앵커 경계표(`_HI_OBF_RATE[0.5 %]` = ρ=0 행
     `[8, 9, 11, 13, 13, 12, 11, 11]`)는 OBF 소비 곡선이라 이른 열람 2~4 의 경계가
     지나치게 높다 — 0.5 % 배경에서 열람 2 경계 11 은 소비가 사실상 0 이다.
     #35 는 **이른 열람 앵커**로 배경 비율 0.5 % 격자에서 소비 곡선만 앞당김(Pocock)
     으로 바꾼 경계표를 만들어 열람 2..4 에만 겹쳐(최솟값) 쓴다.
  3. **G2 여유 0.06 %p (2.44 vs 2.5 %).** 두 변경이 드리프트 스트림에서 앵커 작동을
     늘리지 않는지 G2 · G3 · 드리프트 스윕으로 확인한다.

  A. **EB_X_ACDGLRS_AR_RA_RM** — #34 RA + 중앙값 로버스트 배경 산포(앵커는 #34 그대로).
  B. **EB_X_ACDGLRS_AR_RA_RM_EA (추천 후보)** — RM + 이른 열람 앵커(Pocock, 열람 2..4).
  C. **진단·스윕** — 시나리오별 수준 돌출 인정·앵커·조기 앵커 작동률, 남은 열람 분포,
     이른 곡선(Pocock · Kim–DeMets 1.5 · 2.0) · 적용 열람 한계(3·4·5) · 로버스트 문턱
     분위수(q90~q995) · 로버스트 범위(끔 · 교차만 · 시간+교차) · 앵커 게이트.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회,
#18~#34 와 같은 시드 20261223+)의 몬테카를로 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day35/robust_early.py \\
        --json reports/wireless-day35/run.json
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
from experiments.wireless.day30 import conditional_guard as D30
from experiments.wireless.day31 import level_standout as D31
from experiments.wireless.day32 import self_dispersion as D32
from experiments.wireless.day33 import bg_rate_adaptive as D33
from experiments.wireless.day34 import rate_anchored as D34

# ── #17~#34 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = D34.RUN_S
THETA = D34.THETA
THETA_OK = D34.THETA_OK
ALPHA_SIDE = D34.ALPHA_SIDE
LOOKS = D34.LOOKS
N_MAX = D34.N_MAX
M_FULL = D34.M_FULL
INTERVALS = D34.INTERVALS
LEVEL = D34.LEVEL
REPS_DEFAULT = D34.REPS_DEFAULT
SEED_BASE = D34.SEED_BASE
RHO_CAP = D34.RHO_CAP
BURST_LEN = D34.BURST_LEN
BURST_P = D34.BURST_P
BURST_BASE = D34.BURST_BASE
SCENARIOS = D34.SCENARIOS
SCENARIO_ORDER = D34.SCENARIO_ORDER
GOOD_SCENARIOS = D34.GOOD_SCENARIOS
BAD_SCENARIOS = D34.BAD_SCENARIOS
DRIFT_SIGMAS = D34.DRIFT_SIGMAS
DRIFT_PHI = D34.DRIFT_PHI
BURST_RATES = D34.BURST_RATES
RAMP_ENDS = D34.RAMP_ENDS
_HI_OBF = D34._HI_OBF
_HI_FIXED = D34._HI_FIXED
DRIFT_MARGIN = D34.DRIFT_MARGIN
MIN_LOOK = D34.MIN_LOOK
MIN_LOO_INFO = D34.MIN_LOO_INFO
MAP_TOP = D34.MAP_TOP
ADAPT_K = D34.ADAPT_K
QLABEL = D34.QLABEL
RATE_GRID = D34.RATE_GRID
RATE_REPS = D34.RATE_REPS
RATE_SEED = D34.RATE_SEED
RATE_SCHEME = D34.RATE_SCHEME
AR_QUIET_Q = D34.AR_QUIET_Q
OWN_Q = D34.OWN_Q
BG_LEVEL = D34.BG_LEVEL
CROSS_FLOOR = float(SP22.CROSS_FLOOR)

# ── #35 설정 — 중앙값 로버스트 배경 산포 + 이른 열람 앵커 ────────────────────
RM_QUIET_Q = "q99"  # 로버스트 배경 산포 문턱 — 격자 q0.99 (#34 quiet_q 와 같은 분위수)
RM_SCOPE = "both"  # 운영점 — 시간 산포(yt_med)와 교차 산포(yc_med) 둘 다 중앙값
RM_SCOPES = ("off", "trim2", "yc", "both")  # 끔 · 절사(2) · 교차 중앙값 · 시간+교차
RM_Q_GRID = ("q90", "q95", "q99", "q995")  # 로버스트 문턱 분위수 후보
RM_BG_LEVEL = 0.0075  # 운영점 — 수준 돌출 인정의 배경 수준 문턱(#34 1.0 % → 0.75 %)
RM_BG_GRID = (0.005, 0.0075, 0.010)  # 배경 수준 문턱 후보 (0.010 = #34 값)
EARLY_RATE = 0.005  # 이른 열람 앵커 격자 — 배경 비율 0.5 % 한 벌
EARLY_CURVE = "poc"  # 운영점 — Lan–DeMets Pocock 소비 곡선
EARLY_CURVES = ("poc", "kd1.5", "kd2")  # 이른 곡선 후보
EARLY_UNTIL = 6  # 운영점 — 열람 2..6 에 이른 앵커를 겹친다
EARLY_UNTIL_GRID = (3, 4, 5, 6)  # 적용 마지막 열람 후보
EARLY_NEED_PREV = True  # 운영점 — 직전 열람에서도 같은 열이 수준 돌출 인정일 때만

# ── 규칙 표 — 12규칙(주) + 참고 행 ───────────────────────────────────────────
NEW_METHODS = ("EB_X_ACDGLRS_AR_RA_RM", "EB_X_ACDGLRS_AR_RA_RM_EA")
METHODS = D34.METHODS + NEW_METHODS
EXTRA_METHODS = (
    "EB_X_ACDGLRS_AR_RA_RM_YC",
    "EB_X_ACDGLRS_AR_RA_RM_TRIM2",
    "EB_X_ACDGLRS_AR_RA_RM_BG100",
    "EB_X_ACDGLRS_AR_RA_RM_Q95",
    "EB_X_ACDGLRS_AR_RA_RM_Q995",
    "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST",
    "EB_X_ACDGLRS_AR_RA_RM_EA_U4",
    "EB_X_ACDGLRS_AR_RA_RM_EA_KD15",
    "EB_X_ACDGLRS_AR_RA_RM_EA_KD2",
)
ALL_METHODS = METHODS + EXTRA_METHODS
DELEGATED = tuple(m for m in ALL_METHODS if m in D34.ALL_METHODS)


def _spec(
    *,
    robust_scope: str = RM_SCOPE,
    robust_q: str = RM_QUIET_Q,
    early_curve: str | None = None,
    early_until: int = EARLY_UNTIL,
    early_need_prev: bool = False,
    early_rho_max: float | None = None,
    early_z_q: str | None = None,
    anchor: bool = True,
    anchor_bg_max: float = D34.RA_BG_MAX,
    lv_q: str = D34.RA_LV_Q,
    own_q: str | None = OWN_Q,
    quiet_q: str | None = AR_QUIET_Q,
    bg_level: float = RM_BG_LEVEL,
) -> dict[str, object]:
    """#34 RA 골격에 로버스트 배경 산포 · 이른 열람 앵커 스위치를 더한 spec."""
    spec = D34._spec(
        lv_q=lv_q,
        own_q=own_q,
        quiet_q=quiet_q,
        bg_level=bg_level,
        anchor=anchor,
        anchor_bg_max=anchor_bg_max,
    )
    spec.update(
        robust_scope=robust_scope,
        robust_q=robust_q,
        early_curve=early_curve,
        early_until=int(early_until),
        early_need_prev=bool(early_need_prev),
        early_rho_max=early_rho_max,
        early_z_q=early_z_q,
    )
    return spec


METHOD_SPEC: dict[str, dict[str, object]] = {
    "EB_X_ACDGLRS_AR_RA_RM": _spec(robust_scope=RM_SCOPE),
    "EB_X_ACDGLRS_AR_RA_RM_EA": _spec(
        robust_scope=RM_SCOPE,
        early_curve=EARLY_CURVE,
        early_until=EARLY_UNTIL,
        early_need_prev=EARLY_NEED_PREV,
    ),
    "EB_X_ACDGLRS_AR_RA_RM_YC": _spec(robust_scope="yc"),
    "EB_X_ACDGLRS_AR_RA_RM_TRIM2": _spec(robust_scope="trim2"),
    "EB_X_ACDGLRS_AR_RA_RM_BG100": _spec(robust_scope=RM_SCOPE, bg_level=0.010),
    "EB_X_ACDGLRS_AR_RA_RM_Q95": _spec(robust_scope=RM_SCOPE, robust_q="q95"),
    "EB_X_ACDGLRS_AR_RA_RM_Q995": _spec(robust_scope=RM_SCOPE, robust_q="q995"),
    "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST": _spec(
        robust_scope=RM_SCOPE, early_curve=EARLY_CURVE, early_need_prev=False
    ),
    "EB_X_ACDGLRS_AR_RA_RM_EA_U4": _spec(
        robust_scope=RM_SCOPE,
        early_curve=EARLY_CURVE,
        early_until=4,
        early_need_prev=True,
    ),
    "EB_X_ACDGLRS_AR_RA_RM_EA_KD15": _spec(
        robust_scope=RM_SCOPE,
        early_curve="kd1.5",
        early_until=6,
        early_need_prev=True,
    ),
    "EB_X_ACDGLRS_AR_RA_RM_EA_KD2": _spec(
        robust_scope=RM_SCOPE,
        early_curve="kd2",
        early_until=6,
        early_need_prev=True,
    ),
}

METHOD_LABELS = dict(D34.METHOD_LABELS)
METHOD_LABELS.update(
    {
        "EB_X_ACDGLRS_AR_RA_RM": (
            "#35 추천 — #34 RA + 중앙값 로버스트 배경 산포(시간·교차 모두 "
            "후보 제외 11열 중앙값) + 배경 수준 문턱 0.75 %"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_EA": (
            "#35 이른 앵커 후보 — RM + 0.5 % Pocock 경계표를 열람 2..6 에 겹침"
            "(직전 열람도 수준 돌출 인정일 때만)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_YC": (
            "#35 참고 — 중앙값 교차 산포만(시간 산포는 #34 풀링)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_TRIM2": "#35 참고 — 교차 산포를 절사 평균(trim=2)으로",
        "EB_X_ACDGLRS_AR_RA_RM_BG100": (
            "#35 참고 — 배경 수준 문턱 1.0 %(#34 값, G2 실패)"
        ),
        "EB_X_ACDGLRS_AR_RA_RM_Q95": "#35 참고 — 로버스트 문턱 q95",
        "EB_X_ACDGLRS_AR_RA_RM_Q995": "#35 참고 — 로버스트 문턱 q995",
        "EB_X_ACDGLRS_AR_RA_RM_EA_NOPERSIST": "#35 참고 — 이른 앵커 지속 조건 없음",
        "EB_X_ACDGLRS_AR_RA_RM_EA_U4": "#35 참고 — 이른 앵커 열람 2..4",
        "EB_X_ACDGLRS_AR_RA_RM_EA_KD15": "#35 참고 — 이른 곡선 Kim–DeMets 1.5",
        "EB_X_ACDGLRS_AR_RA_RM_EA_KD2": "#35 참고 — 이른 곡선 Kim–DeMets 2.0",
    }
)
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {m: "참고(합산 제외)" for m in EXTRA_METHODS}


# ── A. 중앙값 로버스트 배경 산포 ─────────────────────────────────────────────
def median_excluding(vals: np.ndarray) -> np.ndarray:
    """(reps, M) 열 값 → 후보 열을 뺀 나머지 M−1 열의 중앙값 (reps, M).

    M=12 이면 후보를 뺀 11열의 6번째 값이다. 후보 순위가 0..5(작은 쪽 6개)면
    전체 정렬의 7번째(인덱스 6), 아니면 6번째(인덱스 5)가 나머지 11열의 중앙값이다.
    """
    reps, m = vals.shape
    if m % 2 != 0:
        raise ValueError("짝수 열이어야 한다")
    srt = np.sort(vals, axis=1)
    order = np.argsort(vals, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(
        rank, order, np.broadcast_to(np.arange(m), (reps, m)).copy(), axis=1
    )
    lo = srt[:, m // 2]  # 후보가 작은 쪽에 있을 때: 나머지의 중앙값은 한 칸 위
    hi = srt[:, m // 2 - 1]  # 후보가 큰 쪽에 있을 때: 나머지의 중앙값은 한 칸 아래
    return np.where(rank <= m // 2 - 1, lo[:, None], hi[:, None])


def robust_dispersion_arrays(hist, i: int, cache: dict) -> dict[str, np.ndarray]:
    """열람 i 의 중앙값 기반 배경 산포 2종 — (reps, M) 로그 배열.

    · yt_med: 후보를 뺀 11열의 지표별 시간 산포 φ_j = X²_j / i 의 중앙값의 로그.
      #22 `phi_time_excl` 은 후보를 뺀 11열의 합을 평균(풀링)하는데, 회귀 열이 둘
      남으면 둘 다 그 평균을 올린다. 중앙값은 둘을 무시한다.
    · yc_med: 후보를 뺀 11열의 교차 z²_j = (K_j − n p_med)² / (n p_med(1−p_med))
      (p_med = 나머지 11열의 중앙값 비율)의 중앙값의 로그. #22
      `cross_dispersion_excl` 의 trim=1 평균(9열)은 회귀 열 하나가 남는다.
    """
    key = ("robdisp35", i)
    if key not in cache:
        reps = hist[0].shape[0]
        x2 = SP22.per_metric_x2(hist, i)
        phi_med = median_excluding(x2 / float(i))
        k = hist[i].astype(float)
        n = float(LOOKS[i])
        srt = np.sort(k, axis=1)
        order = np.argsort(k, axis=1, kind="stable")
        rank = np.empty_like(order)
        np.put_along_axis(
            rank,
            order,
            np.broadcast_to(np.arange(M_FULL), (reps, M_FULL)).copy(),
            axis=1,
        )
        med = np.where(
            rank <= M_FULL // 2 - 1,
            srt[:, M_FULL // 2][:, None],
            srt[:, M_FULL // 2 - 1][:, None],
        )
        p = med / n
        ok = (p > 0.0) & (p < 1.0)
        pp = np.where(ok, p, 0.01)
        z2 = (k - n * pp) ** 2 / (n * pp * (1.0 - pp))
        z2 = np.where(ok, z2, 0.0)
        yc_med = median_excluding(z2)
        yc_t2 = SP22.cross_dispersion_excl(hist, i, 2)
        cache[key] = dict(
            yt_med=np.log(np.maximum(phi_med, CROSS_FLOOR)),
            yc_med=np.log(np.maximum(yc_med, CROSS_FLOOR)),
            yc_t2=np.log(np.maximum(yc_t2, CROSS_FLOOR)),
        )
    return cache[key]


def build_robust_calibration(
    rate_reps: int = RATE_REPS, seed: int = RATE_SEED
) -> dict[str, dict[str, dict[str, object]]]:
    """격자 비율마다 안정 i.i.d. 앙상블 → 열람별 로버스트 산포 문턱표.

    #33 `build_rate_calibration` 과 같은 격자 비율·같은 시드(RATE_SEED+k)의 앙상블이라
    수준 z · own 문턱(`rate_cal`)과 같은 스트림에서 잰다. 반환은
    {rate(str): {look(str): {"n", "streams", "yt_med": {q}, "yc_med": {q}}}}.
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
            rd = robust_dispersion_arrays(hist, i, cache)
            yt = rd["yt_med"].ravel()
            yc = rd["yc_med"].ravel()
            t2 = rd["yc_t2"].ravel()
            rows[str(i)] = dict(
                n=float(LOOKS[i]),
                streams=float(rate_reps),
                yt_med={lb: float(np.quantile(yt, QLABEL[lb])) for lb in QLABEL},
                yc_med={lb: float(np.quantile(yc, QLABEL[lb])) for lb in QLABEL},
                yc_t2={lb: float(np.quantile(t2, QLABEL[lb])) for lb in QLABEL},
            )
        out[f"{rate:.4f}"] = {k2: dict(v) for k2, v in rows.items()}
        print(f"  robust calibration rate={rate} done", flush=True)
    return out


def robust_threshold_arrays(
    rob_cal: dict, i: int, stat: str, label: str, bucket: np.ndarray
) -> np.ndarray:
    """격자 문턱 (4,) → 버킷 배열 (reps, M) 모양의 문턱 배열."""
    vals = np.array(
        [
            float(rob_cal[f"{rate:.4f}"][str(i)][stat][label])
            for rate in RATE_GRID
        ],
        dtype=float,
    )
    return vals[bucket]


def robust_threshold_scalar(
    rob_cal: dict, i: int, stat: str, label: str, rate: float
) -> float:
    """격자 비율 하나의 로버스트 문턱 (진단·계약용)."""
    return float(rob_cal[f"{rate:.4f}"][str(i)][stat][label])


# ── B. 이른 열람 앵커 경계표 ─────────────────────────────────────────────────
def early_table(curve: str = EARLY_CURVE, theta: float = EARLY_RATE) -> np.ndarray:
    """배경 비율 0.5 % 격자의 이른 소비 곡선 경계표 (45 × 8) int32.

    #34 `anchor_table` 과 같은 β-이항 구적 DP 이고 소비 곡선만 바꾼다(Pocock 등).
    """
    return D34.anchor_table(theta, curve, LEVEL)


def build_early_tables(
    curves: tuple[str, ...] = EARLY_CURVES, theta: float = EARLY_RATE
) -> dict[str, np.ndarray]:
    """이른 곡선별 경계표 묶음 — {curve: (45 × 8) int32}."""
    return {c: early_table(c, theta) for c in curves}


def early_tables_json(tables: dict[str, np.ndarray]) -> dict[str, list[list[int]]]:
    """경계표 묶음 → JSON 저장용 {curve: [[8 int] × 45]}."""
    return {
        c: [[int(x) for x in row] for row in tb.tolist()] for c, tb in tables.items()
    }


def early_boundary_arrays(
    table: np.ndarray, i: int, b_idx: np.ndarray, rho_idx: np.ndarray
) -> np.ndarray:
    """열람 i 의 이른 앵커 경계 (reps, M) — ρ 인덱스 행의 i 열."""
    del b_idx  # 이른 앵커는 0.5 % 격자 한 벌이라 비율 인덱스를 쓰지 않는다
    return table[rho_idx, i].astype(np.int32)


# ── C. 수준 돌출 인정 — #34 AR 골격 + 로버스트 교체 ─────────────────────────
def level_accept_arrays(
    hist,
    i: int,
    spec: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    rob_cal: dict,
    cache: dict,
) -> tuple[np.ndarray, np.ndarray]:
    """열람 i 의 (원시 수준 돌출, 인정) — (reps, M)."""
    scope = str(spec.get("robust_scope", "off"))
    if scope == "off":
        return D34.level_accept_arrays(
            hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, cache
        )
    lq = str(spec.get("level_q", D34.RA_LV_Q))
    qq = spec.get("quiet_q", AR_QUIET_Q)
    oq = spec.get("own_q", OWN_Q)
    bg = float(spec.get("bg_level", BG_LEVEL))
    scheme = str(spec.get("scheme", RATE_SCHEME))
    rq = str(spec.get("robust_q", RM_QUIET_Q))
    key = ("lvacc35", lq, str(qq), str(oq), round(bg, 6), scope, rq, scheme, i)
    if key not in cache:
        st = D31.level_stat_arrays(hist, i, cache)
        bucket = D33.bucket_index(st["bg_rate"], scheme)
        lthr = D33.rate_threshold_arrays(rate_cal, i, "lv", lq, bucket)
        raw = st["z"] > lthr
        acc = raw
        rd: dict | None = None
        if scope in ("both", "yc", "trim2"):
            rd = robust_dispersion_arrays(hist, i, cache)
        if qq is not None:
            if scope == "both":
                yt_t = robust_threshold_arrays(rob_cal, i, "yt_med", rq, bucket)
                acc = acc & (rd["yt_med"] <= yt_t)  # type: ignore[index]
            else:
                yt_t0 = D33.rate_threshold_arrays(rate_cal, i, "yt", str(qq), bucket)
                acc = acc & (st["log_yt_excl"] <= yt_t0)
            if scope in ("both", "yc"):
                yc_t = robust_threshold_arrays(rob_cal, i, "yc_med", rq, bucket)
                acc = acc & (rd["yc_med"] <= yc_t)  # type: ignore[index]
            elif scope == "trim2":
                yc_t2 = robust_threshold_arrays(rob_cal, i, "yc_t2", rq, bucket)
                acc = acc & (rd["yc_t2"] <= yc_t2)  # type: ignore[index]
            else:
                yc_t0 = D33.rate_threshold_arrays(rate_cal, i, "yc", str(qq), bucket)
                acc = acc & (st["log_yc_excl"] <= yc_t0)
        if bg > 0.0:
            acc = acc & (st["bg_rate"] <= bg)
        if oq is not None:
            own_t = D33.rate_threshold_arrays(rate_cal, i, "own", str(oq), bucket)
            acc = acc & (D32.own_log_arrays(hist, i, cache) <= own_t)
        cache[key] = (raw, acc)
    return cache[key]


# ── D. 규칙 평가 ─────────────────────────────────────────────────────────────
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
    rob_cal: dict | None = None,
    early_tables: dict[str, np.ndarray] | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if method in DELEGATED:
        return D34.evaluate_method(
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
    if cache is None:
        cache = {}
    if rob_cal is None or early_tables is None:
        raise ValueError("새 규칙은 rob_cal 과 early_tables 가 필요하다")
    return _evaluate_robust(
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
        rob_cal,
        anchor_tables,
        early_tables,
        cache,
    )


def _evaluate_robust(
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
    rob_cal: dict,
    anchor_tables: list[np.ndarray],
    early_tables: dict[str, np.ndarray],
    cache: dict,
) -> dict:
    """#34 RA 골격 + 중앙값 로버스트 배경 산포 + 이른 열람 앵커."""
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
    early_stream = np.zeros(reps, bool)
    acc_prev = np.zeros((reps, M_FULL), bool)
    lv_cells = 0
    anc_cells = 0
    early_cells = 0
    n_cells = 0
    lv_look_calls = 0.0
    w_acc = np.zeros((reps, M_FULL))
    stat_acc = np.zeros(reps)
    anc_on = bool(spec.get("anchor", True))
    anc_bg = float(spec.get("anchor_bg_max", D34.RA_BG_MAX))
    anc_scheme = str(spec.get("anchor_scheme", D34.RA_SCHEME))
    anc_from = int(spec.get("anchor_look_from", D34.RA_LOOK_FROM))
    anc_rho = str(spec.get("anchor_rho", D34.RA_RHO))
    ecurve = spec.get("early_curve")
    euntil = int(str(spec.get("early_until", EARLY_UNTIL)))
    epersist = bool(spec.get("early_need_prev", False))
    ermax = spec.get("early_rho_max")
    ezq = spec.get("early_z_q")
    etable = early_tables[str(ecurve)] if ecurve else None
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
                    hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, rob_cal, cache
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
                    b_idx = D34.anchor_index(st["bg_rate"][alive], anc_scheme)
                    r_idx = D34.anchor_rho_index(rho_x, anc_rho)
                    ahi = D34.anchor_boundary_arrays(anchor_tables, i, b_idx, r_idx)
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    early_use = np.zeros(ka.shape, bool)
                    if etable is not None and i <= euntil:
                        ehi = early_boundary_arrays(etable, i, b_idx, r_idx)
                        early_use = lv_hot & bg_ok
                        if epersist:
                            early_use = early_use & acc_prev[alive_idx]
                        if ermax is not None:
                            early_use = early_use & (rho_x <= float(ermax))
                        if ezq is not None:
                            zthr = D33.rate_threshold_arrays(
                                rate_cal, i, "lv", str(ezq), b_idx
                            )
                            early_use = early_use & (st["z"][alive] > zthr)
                        ahi = np.where(early_use, np.minimum(ahi, ehi), ahi)
                    acc_prev[alive_idx] = lv_hot
                    use = lv_hot & bg_ok
                    hi = np.where(use, ahi, hi)
                    anc_cells += int(use.sum())
                    anchor_stream[alive_idx] |= use.any(axis=1)
                    if etable is not None and i <= euntil:
                        early_cells += int(early_use.sum())
                        early_stream[alive_idx] |= early_use.any(axis=1)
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
        early_stream_pct=100.0 * float(early_stream.mean()),
        anchor_cell_pct=100.0 * anc_cells / max(n_cells, 1),
        early_cell_pct=100.0 * early_cells / max(n_cells, 1),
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


# ── E. 신뢰도 · 시나리오 ─────────────────────────────────────────────────────
def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#34 와 같은 식."""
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
    """#18~#34 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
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
        rob_cal,
        early_tables,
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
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
                rob_cal,
                early_tables,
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


# ── F. 진단: 수준 돌출 인정 · 앵커 · 이른 앵커 작동 ──────────────────────────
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


def robust_profile(
    hists: dict,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> dict:
    """추천 후보 기준 시나리오별 열람별 수준 돌출 인정 · 앵커 · 이른 앵커 · 판정."""
    spec = dict(METHOD_SPEC["EB_X_ACDGLRS_AR_RA_RM_EA"])
    eb20, ebx, burst_table, _to, _tm, _ts, loo_thr, _dp, _pd = tables
    ecurve = str(spec.get("early_curve"))
    euntil = int(str(spec.get("early_until", EARLY_UNTIL)))
    etable = early_tables[ecurve]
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
        early_seen = np.zeros(reps, bool)
        raw_seen = np.zeros(reps, bool)
        acc_prev = np.zeros((reps, M_FULL), bool)
        w_acc = np.zeros((reps, M_FULL))
        stat_acc = np.zeros(reps)
        anc_by_look: dict[str, float] = {}
        early_by_look: dict[str, float] = {}
        lv_by_look: dict[str, float] = {}
        raw_by_look: dict[str, float] = {}
        stop_by_look: dict[str, float] = {}
        bg_med: dict[str, float] = {}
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
                    w = SP28.loo_weight_arrays(hist, i, loo_thr, cache, MAP_TOP)[
                        alive
                    ]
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
                early_use = np.zeros(ka.shape, bool)
                if i >= MIN_LOOK:
                    st = D31.level_stat_arrays(hist, i, cache)
                    bg_med[str(i)] = 100.0 * float(np.median(st["bg_rate"]))
                    raw, acc = level_accept_arrays(
                        hist, i, spec, level_thr, bg_thr, own_thr, rate_cal, rob_cal,
                        cache,
                    )
                    lv_hot = acc[alive]
                    raw_seen[alive_idx] |= raw[alive].any(axis=1)
                    lv_seen[alive_idx] |= lv_hot.any(axis=1)
                    raw_by_look[str(i)] = 100.0 * float(raw[alive].any(axis=1).mean())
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
                    bg_ok = st["bg_rate"][alive] <= D34.RA_BG_MAX
                    b_idx = D34.anchor_index(st["bg_rate"][alive], D34.RA_SCHEME)
                    r_idx = D34.anchor_rho_index(rho_x, D34.RA_RHO)
                    ahi = D34.anchor_boundary_arrays(anchor_tables, i, b_idx, r_idx)
                    ahi = np.minimum(ahi, _HI_FIXED[i])
                    if i <= euntil:
                        ehi = early_boundary_arrays(etable, i, b_idx, r_idx)
                        early_use = lv_hot & bg_ok
                        if bool(spec.get("early_need_prev", False)):
                            early_use = early_use & acc_prev[alive_idx]
                        ahi = np.where(early_use, np.minimum(ahi, ehi), ahi)
                    acc_prev[alive_idx] = lv_hot
                    use = lv_hot & bg_ok
                    hi = np.where(use, ahi, hi)
                    anc_seen[alive_idx] |= use.any(axis=1)
                    early_seen[alive_idx] |= early_use.any(axis=1)
                    anc_by_look[str(i)] = 100.0 * float(use.any(axis=1).mean())
                    early_by_look[str(i)] = 100.0 * float(
                        early_use.any(axis=1).mean()
                    )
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
            raw_stream_pct=100.0 * float(raw_seen.mean()),
            lv_stream_pct=100.0 * float(lv_seen.mean()),
            anchor_stream_pct=100.0 * float(anc_seen.mean()),
            early_stream_pct=100.0 * float(early_seen.mean()),
            anchor_by_look=anc_by_look,
            early_by_look=early_by_look,
            lv_by_look=lv_by_look,
            raw_by_look=raw_by_look,
            stop_by_look=stop_by_look,
            bg_median_pct=bg_med,
        )
        print(f"  robust profile {scn} done", flush=True)
    return out


# ── G. 스윕: 드리프트 · 버스트 · 점진 회귀 (주 규칙 12개) ────────────────────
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER % (#34 와 같은 시드)."""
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
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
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
                        early_pct=rec[m].get("early_stream_pct", 0.0),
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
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
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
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
                        early_pct=rec[m].get("early_stream_pct", 0.0),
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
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
                hist, m, null_mask, bad_mask, tables, gate_thr, screen_thr,
                level_thr, bg_thr, own_thr, rate_cal, anchor_tables, rob_cal,
                early_tables, cache,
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


# ── H. 운용점 스윕 ───────────────────────────────────────────────────────────
SWEEP_SCNS = ("G1", "G2", "G3", "B1", "B4", "B5")
SWEEP_SIGMAS = (0.30, 0.45)
SWEEP_GROUPS = (
    "early_curve",
    "early_until",
    "robust_q",
    "robust_scope",
    "gate",
    "early_gate",
)
SWEEP_PART_A = ("early_curve", "early_until")
SWEEP_PART_B = ("robust_q", "robust_scope")
SWEEP_PART_C = ("gate", "early_gate")


def drift_hist_at(sigma: float, reps: int):
    """드리프트 스윕 σ 하나 — #34 와 같은 시드 규칙."""
    idx = list(DRIFT_SIGMAS).index(sigma) + 1
    groups = [(tuple(range(M_FULL)), THETA)]
    hist, _ = OG.simulate_drift(
        groups, sigma, DRIFT_PHI, reps, np.random.default_rng(SEED_BASE + 1000 + idx)
    )
    return hist


def _sweep_specs(groups: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """스윕 (그룹, 라벨, spec) 목록 — 그룹 순서와 행 순서를 고정한다."""
    specs: list[tuple[str, str, dict]] = []
    for c in EARLY_CURVES:
        specs.append(
            (
                "early_curve",
                f"curve_{c}",
                _spec(early_curve=c, early_need_prev=True),
            )
        )
    for u in EARLY_UNTIL_GRID:
        specs.append(
            (
                "early_until",
                f"until_{u}",
                _spec(early_curve=EARLY_CURVE, early_until=u, early_need_prev=True),
            )
        )
    for q in RM_Q_GRID:
        specs.append(("robust_q", f"rq_{q}", _spec(robust_q=q)))
    for sc in RM_SCOPES:
        specs.append(("robust_scope", f"scope_{sc}", _spec(robust_scope=sc)))
    for bg in RM_BG_GRID:
        specs.append(
            (
                "gate",
                f"bg_{int(round(bg * 10000)):03d}",
                _spec(bg_level=bg),
            )
        )
    specs.append(
        (
            "early_gate",
            "persist_on",
            _spec(early_curve=EARLY_CURVE, early_need_prev=True),
        )
    )
    specs.append(
        (
            "early_gate",
            "persist_off",
            _spec(early_curve=EARLY_CURVE, early_need_prev=False),
        )
    )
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
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
    cache: dict,
) -> dict:
    return _evaluate_robust(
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
        rob_cal,
        anchor_tables,
        early_tables,
        cache,
    )


def run_robust_sweeps(
    reps: int,
    tables: tuple,
    gate_thr: dict,
    screen_thr: dict,
    level_thr: dict,
    bg_thr: dict,
    own_thr: dict,
    rate_cal: dict,
    anchor_tables: list[np.ndarray],
    rob_cal: dict,
    early_tables: dict[str, np.ndarray],
    hists: dict | None = None,
    groups: tuple[str, ...] = SWEEP_GROUPS,
) -> dict:
    """운용점 스윕 — 이른 곡선 · 적용 열람 · 로버스트 문턱 · 범위 · 앵커 게이트."""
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
                hs[scn], spec, nm, bm, tables, gate_thr, screen_thr, level_thr,
                bg_thr, own_thr, rate_cal, anchor_tables, rob_cal, early_tables,
                cache,
            )
            rows[label][scn] = float(r["p_block"] if good else r["power_any"])
            rows[label][f"{scn}_lv"] = float(r["level_stream_pct"])
            rows[label][f"{scn}_anc"] = float(r["anchor_stream_pct"])
            rows[label][f"{scn}_ear"] = float(r["early_stream_pct"])
            for k in list(cache):
                if k[0] in ("lvacc34", "lvacc35"):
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
                hist, spec, nm, bm, tables, gate_thr, screen_thr, level_thr,
                bg_thr, own_thr, rate_cal, anchor_tables, rob_cal, early_tables,
                cache,
            )
            rows[label][tag] = float(r["p_block"])
            rows[label][f"{tag}_ear"] = float(r["early_stream_pct"])
            for k in list(cache):
                if k[0] in ("lvacc34", "lvacc35"):
                    del cache[k]
        del cache, hist
        print(f"  sweep drift sigma={sigma} done", flush=True)
    out: dict = {"scenarios": list(SWEEP_SCNS), "sigmas": list(SWEEP_SIGMAS)}
    for g in groups:
        out[g] = [rows[label] for gg, label, _ in specs if gg == g]
    return out


# ── I. 표 · 실행 ─────────────────────────────────────────────────────────────
def _tables(
    reps: int, rate_reps: int = RATE_REPS, rob_reps: int | None = None
) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    meta = D34._tables(reps, rate_reps)
    rr = int(rate_reps if rob_reps is None else rob_reps)
    meta["rob_cal"] = build_robust_calibration(rr, RATE_SEED)
    meta["early_tables"] = build_early_tables(EARLY_CURVES, EARLY_RATE)
    print(
        f"  robust median calibration grid {list(RATE_GRID)} × {rr} streams ready",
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
    rob_cal = meta["rob_cal"]
    anchor_tables = meta["anchor_tables"]
    early_tables = meta["early_tables"]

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
        n_cal_drift=int(D34.N_CAL_DRIFT),
        drift_margin=DRIFT_MARGIN,
        screen_min_look=MIN_LOOK,
        min_loo_info=MIN_LOO_INFO,
        map_top=MAP_TOP,
        adapt_k=ADAPT_K,
        lv_smooth=D34.LV_SMOOTH,
        level_q=D34.LEVEL_Q,
        own_q=OWN_Q,
        quiet_q=AR_QUIET_Q,
        bg_level=BG_LEVEL,
        rate_grid=list(RATE_GRID),
        rate_reps=int(rate_reps),
        rate_seed=RATE_SEED,
        rate_scheme=RATE_SCHEME,
        ar_quiet_q=AR_QUIET_Q,
        ar_own_q=D34.AR_OWN_Q,
        anchor_rates=list(D34.ANCHOR_RATES),
        anchor_curve=D34.ANCHOR_CURVE,
        anchor_level=D34.ANCHOR_LEVEL,
        ra_bg_max=D34.RA_BG_MAX,
        ra_lv_q=D34.RA_LV_Q,
        ra_scheme=D34.RA_SCHEME,
        ra_look_from=D34.RA_LOOK_FROM,
        ra_rho=D34.RA_RHO,
        anchor_tables=D34.anchor_tables_json(anchor_tables),
        rm_quiet_q=RM_QUIET_Q,
        rm_scope=RM_SCOPE,
        rm_scopes=list(RM_SCOPES),
        rm_q_grid=list(RM_Q_GRID),
        rm_bg_level=RM_BG_LEVEL,
        rm_bg_grid=list(RM_BG_GRID),
        early_need_prev=EARLY_NEED_PREV,
        early_rate=EARLY_RATE,
        early_curve=EARLY_CURVE,
        early_curves=list(EARLY_CURVES),
        early_until=EARLY_UNTIL,
        early_until_grid=list(EARLY_UNTIL_GRID),
        early_tables=early_tables_json(early_tables),
        rob_cal=rob_cal,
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
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
        rep["grid"] = grid
        rep["reliability"] = reliability
    if want("prof"):
        if hists is None:
            hists = simulate_scenarios(reps)
        rep["robust_profile"] = robust_profile(
            hists, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("drift"):
        rep["drift_sweep"] = run_drift_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("burst"):
        rep["burst_sweep"] = run_burst_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
        )
    if want("ramp"):
        rep["ramp_sweep"] = run_ramp_sweep(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables,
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
        sw = run_robust_sweeps(
            reps, tables, gate_thr, screen_thr, level_thr, bg_thr, own_thr,
            rate_cal, anchor_tables, rob_cal, early_tables, hists, groups,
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
    print("\n== 12개 주 규칙 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[-14:]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<26} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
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
