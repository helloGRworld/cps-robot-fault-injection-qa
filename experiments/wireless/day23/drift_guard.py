"""무선 FW QA #23 — 드리프트 인식 가드: 시간 방향 기울기·자기상관 스크린과 EB-X 경계의 하한.

무선 FW QA #22 는 후보 지표를 과대산포 증거에서 빼고 재는 EB-X 와 버스트 선행 적응 소비
(EB_X_BA)로 급성 검출을 살렸지만(83.1 → 92.2 %) 비정상 α 를 키웠다 — 특히 드리프트
α drift 10.6 %(EB_OBF 2.9 %), 버스트 α burst 4.4 %. 남은 병목은 **드리프트**다.

이 모듈은 그 누수를 겨냥해 **드리프트 스크린**과 **EB-X 경계의 하한**을 넣는다.

  ① 드리프트 스크린(시간 방향 기울기·자기상관) — 열람 i 의 구간 잔차에서 스트림 단위로 잰다.
       · 기울기: 지표별 Cochran–Armitage 선형 대비 z_m = Σ_j (t_j − t̄) k_{m,j} /
         sqrt(p̂_m(1−p̂_m) Σ_j d_j (t_j − t̄)²), t_j = 구간 중점. 기저가 희박한 지표의 잡음을
         피하려고 12지표 위에서 **중앙값**을 쓴다 — 지표 하나만 오르는 램프(B4)·급성 회귀(B1)는
         중앙값을 못 움직이고, 12지표가 각자 흔들리는 드리프트(G2)만 움직인다.
         통계는 S_slope = median_m z_m².
       · 자기상관: 지표별 구간 잔차 r_{m,j} 의 1차 자기상관 acf1_m(양의 자기상관 = 드리프트).
         기저가 희박하면(K<3) 잔차가 전부 음수로 몰려 acf1 이 +1 로 튀는 이산 인공물이 있어
         K≥3 지표만 쓴다. 통계는 S_acf = median_m acf1_m.
       · 문턱은 EB 사전분포와 같은 캘리브레이션 앙상블의 안정 구간(θ=2 %, n_stable)에서
         열람마다 경험적 분위수 q=0.80 으로 정한다(안정 스트림 20 %/열람 — 운영점).
         한 번 의심되면 그 스트림은 **끝까지**(sticky) 가드한다.

  ② EB-X 경계의 하한 — 드리프트가 의심되는 스트림은
       · 경계를 스트림 EB 경계 hi(ρ_eb) 에 **드리프트 여유** ρ_d=0.001 을 더한 값 밑으로 내리지
         않는다: hi ← max(hi, hi(ρ_eb + ρ_d)) — 후보를 뺀 EB-X 경계는 드리프트 아래에서 EB 경계보다
         훨씬 낮게 내려가는데(열람 6 중앙값 25 vs 33), 그 낙폭을 제한하는 하한이다.
       · 적응 소비(KD1.5 전환)를 금지한다(전환은 드리프트 α 의 가장 큰 누수 통로다).

  ③ 변형(절제):
       · EB_X_BA_DS  — #22 후보 EB_X_BA 에 같은 가드(하한 ρ_d=0.001 + 전환 금지)
       · EB_X_BA_DS0 — 여유 ρ_d=0 (하한 = EB 경계 그대로)
       · EB_X_DS     — 적응 소비 없이 EB-X + 드리프트 가드만 (후보·추천)
       · 참고: EB_X_BA_DSA(스크린에 자기상관 채널 추가) · EB_2S (#20 최선)

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회, #18~#22 와
같은 시드)과 몬테카를로 표의 모의 결과다(실장비 측정 아님).

    python3 experiments/wireless/day23/drift_guard.py \
        --json reports/wireless-day23/run.json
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

# ── #17~#22 에서 그대로 이어받는 기준 ────────────────────────────────────────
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
SEED_BASE = SP22.SEED_BASE  # 20261223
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

# ── 드리프트 스크린 설정 ─────────────────────────────────────────────────────
SCREEN_Q = 0.80  # 안정(θ=2 %) 스트림에서 열람당 의심률 20 % → 경험적 분위수
SCREEN_MIN_LOOK = 2  # n=40(열람 2)부터 — 구간이 3개 이상
ACF_MIN_FAIL = 3  # 자기상관 채널: K≥3 인 지표만(희박 이산 인공물 배제)
ACF_MIN_METRICS = 4  # 이만큼의 지표가 K≥3 이어야 자기상관 채널을 켠다
DRIFT_MARGIN = 0.001  # 드리프트 여유 ρ_d — 하한 hi(ρ_eb + ρ_d)
STICKY = True  # 한 번 의심되면 스트림 끝까지 가드

# ── 규칙 표 — 8규칙(주) + 참고 2행 ──────────────────────────────────────────
METHODS = (
    "OBF",
    "KD15",
    "EB_OBF",
    "EB_X",
    "EB_X_BA",
    "EB_X_BA_DS",
    "EB_X_BA_DS0",
    "EB_X_DS",
)
EXTRA_METHODS = ("EB_X_BA_DSA", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_KIND = {
    "OBF": "fixed_obf",
    "KD15": "fixed_kd15",
    "EB_OBF": "eb_obf",
    "EB_X": "eb_x",
    "EB_X_BA": "eb_x_ba",
    "EB_X_BA_DS": "eb_x_ba_ds",
    "EB_X_BA_DS0": "eb_x_ba_ds0",
    "EB_X_BA_DSA": "eb_x_ba_dsa",
    "EB_X_DS": "eb_x_ds",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "고정 OBF 경계 (α/M 이항 DP, #18~#22 기준선)",
    "KD15": "고정 Kim–DeMets ρ=1.5 경계 (기준선)",
    "EB_OBF": "#20 EB 수축 ρ̂ + OBF (스트림 단위 ρ, 기준선)",
    "EB_X": "EB-X — 후보 지표를 과대산포 증거에서 빼고 잔 경계 (#22)",
    "EB_X_BA": "#22 후보 — EB-X + 버스트 선행 적응 소비 (열람 5부터)",
    "EB_X_BA_DS": "EB-X + 버스트 선행 적응 소비 + 드리프트 스크린 가드 (하한 ρ_d=0.001)",
    "EB_X_BA_DS0": "위와 같되 드리프트 여유 0 (하한 = EB 경계) — 여유의 몫",
    "EB_X_BA_DSA": "위와 같되 스크린에 자기상관 채널 추가 (기울기 OR 자기상관)",
    "EB_X_DS": "EB-X + 드리프트 가드(하한 ρ_d=0.001), 적응 소비 없음 (후보·추천)",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
EXTRA_NOTE = {"EB_X_BA_DSA": "참고(합산 제외)", "EB_2S": "참고(합산 제외)"}


# ── 드리프트 스크린: 시간 방향 기울기·자기상관 ──────────────────────────────
def _interval_matrix(
    hist, i: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(k, d, t, p̂) — 구간별 실패 수 (reps, M, i+1), 구간 길이, 구간 중점, 지표별 풀링 비율."""
    n = LOOKS[i]
    K = hist[i].astype(float)
    p_hat = (K + 0.5) / (n + 1.0)
    incs = OG.interval_counts(hist, i)
    k = np.stack([x.astype(float) for x in incs], axis=-1)
    d = np.array(INTERVALS[: i + 1], dtype=float)
    a = np.concatenate(([0], LOOKS[:i]))
    t = 0.5 * (np.asarray(a, dtype=float) + LOOKS[: i + 1])
    return k, d, t, p_hat


def metric_slope_z(hist, i: int) -> np.ndarray:
    """지표별 시간 방향 기울기 z (Cochran–Armitage 대비) — (reps, M).

    z_m = Σ_j (t_j − t̄) k_{m,j} / sqrt(p̂_m(1−p̂_m) Σ_j d_j (t_j − t̄)²),
    t̄ 는 구간 길이로 가중한 평균(Σ d_j (t_j − t̄) = 0). 귀무(i.i.d.)면 ≈ N(0,1).
    분모가 0 이면(K=0 등) z=0.
    """
    k, d, t, p_hat = _interval_matrix(hist, i)
    tc = t - float((d * t).sum() / d.sum())
    var = p_hat * (1.0 - p_hat) * float((d * tc**2).sum())
    num = (k * tc[None, None, :]).sum(axis=-1)
    return num / np.sqrt(np.maximum(var, 1e-12))


def metric_acf1(hist, i: int) -> np.ndarray:
    """지표별 구간 잔차의 1차 자기상관 acf1 — (reps, M). 드리프트(AR(1))면 양수."""
    if i < 1:
        return np.zeros(hist[0].shape, dtype=float)
    k, d, _, p_hat = _interval_matrix(hist, i)
    var = d[None, None, :] * p_hat[:, :, None] * (1.0 - p_hat[:, :, None])
    r = (k - d[None, None, :] * p_hat[:, :, None]) / np.sqrt(np.maximum(var, 1e-12))
    num = (r[..., 1:] * r[..., :-1]).sum(axis=-1)
    den = (r**2).sum(axis=-1)
    return np.where(den > 0, num / np.maximum(den, 1e-12), 0.0)


def slope_screen_stat(hist, i: int) -> np.ndarray:
    """S_slope = median_m z_m² — 스트림 단위 강건 기울기 통계 (reps,)."""
    return np.median(metric_slope_z(hist, i) ** 2, axis=1)


def acf_screen_stat(hist, i: int) -> np.ndarray:
    """S_acf = median_m acf1_m (K≥ACF_MIN_FAIL 지표만) — 해당 지표가 부족하면 NaN."""
    acf = metric_acf1(hist, i)
    K = hist[i]
    mask = K >= ACF_MIN_FAIL
    out = np.full(hist[0].shape[0], np.nan)
    cnt = mask.sum(axis=1)
    ok = cnt >= ACF_MIN_METRICS
    if ok.any():
        am = np.where(mask[ok], acf[ok], np.nan)
        out[ok] = np.nanmedian(am, axis=1)
    return out


def calibrate_drift_screen(cal: list, n_stable: int, q: float = SCREEN_Q) -> dict:
    """캘리브레이션 앙상블의 안정(θ=2 %) 구간에서 열람별 문턱을 경험적 분위수로 정한다.

    돌려주는 dict[i] = {thr_slope, thr_acf, slope_q50, acf_q50, n_stable}.
    """
    thr: dict = {}
    for i in range(SCREEN_MIN_LOOK, len(LOOKS)):
        s = slope_screen_stat(cal, i)[:n_stable]
        a = acf_screen_stat(cal, i)[:n_stable]
        a = a[np.isfinite(a)]
        thr[i] = dict(
            thr_slope=float(np.quantile(s, q)),
            thr_acf=float(np.quantile(a, q)) if len(a) else float("inf"),
            slope_q50=float(np.median(s)),
            acf_q50=float(np.median(a)) if len(a) else float("nan"),
            n_stable=int(n_stable),
        )
    return thr


def drift_screen_flags(hist, i: int, thr: dict, channel: str = "slope") -> np.ndarray:
    """열람 i 의 스트림별 드리프트 의심 여부 (reps,).

    channel: "slope" (기본) · "slope_acf" (기울기 OR 자기상관) · "acf".
    """
    if i < SCREEN_MIN_LOOK:
        return np.zeros(hist[0].shape[0], dtype=bool)
    flag = np.zeros(hist[0].shape[0], dtype=bool)
    if channel in ("slope", "slope_acf"):
        flag |= slope_screen_stat(hist, i) > thr[i]["thr_slope"]
    if channel in ("acf", "slope_acf"):
        a = acf_screen_stat(hist, i)
        flag |= np.where(np.isfinite(a), a, -np.inf) > thr[i]["thr_acf"]
    return flag


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict,
    ebx: dict,
    table: dict | None = None,
    thr: dict | None = None,
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if METHOD_KIND[method] == "day20_2s":
        out = SG20.evaluate_method(hist, "EB_2S", null_mask, bad_mask, eb20, eb20, {})
        out.setdefault("switch_stream_pct", 0.0)
        out.setdefault("guard_stream_pct", 0.0)
        out.setdefault("drift_guard_stream_pct", 0.0)
        return out
    if table is None:
        table = SP22.get_burst_table()
    return _evaluate(
        hist, METHOD_KIND[method], null_mask, bad_mask, eb20, ebx, table, thr, cache
    )


def _evaluate(
    hist,
    kind: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb20: dict | None,
    ebx: dict | None,
    table: dict,
    thr: dict | None,
    cache: dict | None = None,
) -> dict:
    reps = hist[0].shape[0]
    if thr is None:
        thr = get_screen_thresholds()
    if cache is None:
        cache = {}
    stopped = np.zeros(reps, bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, np.int32)
    Vc = np.zeros(reps, np.int32)
    Bc = np.zeros(reps, np.int32)
    switched = np.zeros(reps, bool)
    guarded = np.zeros(reps, bool)
    drift_guarded = np.zeros(reps, bool)
    sticky = np.zeros(reps, bool)
    drift_kind = kind in ("eb_x_ba_ds", "eb_x_ba_ds0", "eb_x_ba_dsa", "eb_x_ds")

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
                if drift_kind:
                    channel = "slope_acf" if kind == "eb_x_ba_dsa" else "slope"
                    raw = drift_flag_arrays(hist, i, thr, channel, cache)[alive]
                    if STICKY:
                        sticky[alive_idx] |= raw
                        ds = sticky[alive_idx]
                    else:
                        ds = raw
                    margin = 0.0 if kind == "eb_x_ba_ds0" else DRIFT_MARGIN
                    r_floor = np.clip(r_eb + margin, 0.0, RHO_CAP)
                    hi_floor = _HI_OBF[SP22.snap_rho(r_floor), i][
                        :, None
                    ] + np.zeros_like(Ka, dtype=np.int32)
                    hi = np.where(ds[:, None], np.maximum(hi, hi_floor), hi)
                    guarded[alive_idx[ds]] = True
                    drift_guarded[alive_idx[ds]] = True
                if kind != "eb_x_ds":
                    if i >= ADAPT_START:
                        cp = np.take(SP21.cp_table(n), np.clip(Ka, 0, n))
                        ok = (
                            (P1_x < ADAPT_P1_LO)
                            & (cp >= ADAPT_CP_LO)
                            & (~bf)
                            & (~stream_flag)[:, None]
                        )
                        if drift_kind:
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


def drift_flag_arrays(hist, i: int, thr: dict, channel: str, cache: dict) -> np.ndarray:
    key = ("drift", channel, i)
    if key not in cache:
        cache[key] = drift_screen_flags(hist, i, thr, channel)
    return cache[key]


_THR_CACHE: dict = {}


def get_screen_thresholds(cal: list | None = None) -> dict:
    """캘리브레이션 앙상블에서 문턱을 한 번만 계산해 캐시한다."""
    if "thr" not in _THR_CACHE:
        if cal is None:
            cal, n_stable = SG20.build_calibration()
        else:
            n_stable = int(0.70 * len(cal[0]))
        _THR_CACHE["thr"] = calibrate_drift_screen(cal, n_stable, SCREEN_Q)
    return _THR_CACHE["thr"]


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20~#22 와 같은 식."""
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
    """#18~#22 와 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(
    reps: int, hists: dict, eb20: dict, ebx: dict, table: dict, thr: dict
):
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = OG._masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb20, ebx, table, thr, cache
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


def run_drift_sweep(
    reps: int,
    hists_free: tuple,
    eb20: dict,
    ebx: dict,
    table: dict,
    thr: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BA", "EB_X_BA_DS", "EB_X_DS"),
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
            m: _evaluate(
                hist, METHOD_KIND[m], null_mask, bad_mask, eb20, ebx, table, thr, cache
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
    thr: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BA", "EB_X_BA_DS", "EB_X_DS"),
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
            m: _evaluate(
                hist, METHOD_KIND[m], null_mask, bad_mask, eb20, ebx, table, thr, cache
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
    thr: dict,
    methods=("OBF", "KD15", "EB_OBF", "EB_X", "EB_X_BA", "EB_X_BA_DS", "EB_X_DS"),
) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 %."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, _ = OG.simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: _evaluate(
                hist, METHOD_KIND[m], null_mask, bad_mask, eb20, ebx, table, thr, cache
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


def screen_profile(hists: dict, thr: dict) -> dict:
    """시나리오별 드리프트 스크린 진단 — 열람 2·3·4·5·6."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        reps = hist[0].shape[0]
        rec = {}
        for i in (2, 3, 4, 5, 6):
            s = slope_screen_stat(hist, i)
            a = acf_screen_stat(hist, i)
            fs = drift_screen_flags(hist, i, thr, "slope")
            fa = drift_screen_flags(hist, i, thr, "acf")
            rec[str(i)] = dict(
                n=int(LOOKS[i]),
                thr_slope=float(thr[i]["thr_slope"]),
                thr_acf=float(thr[i]["thr_acf"]),
                slope_q50=float(np.median(s)),
                slope_q90=float(np.percentile(s, 90)),
                acf_q50=float(np.nanmedian(a)) if np.isfinite(a).any() else None,
                acf_q90=float(np.nanpercentile(a, 90))
                if np.isfinite(a).any()
                else None,
                acf_valid_pct=100.0 * float(np.isfinite(a).mean()),
                flag_slope_pct=100.0 * float(fs.mean()),
                flag_acf_pct=100.0 * float(fa.mean()),
                # sticky: 열람 2..i 중 한 번이라도 의심
                sticky_slope_pct=100.0
                * float(
                    np.logical_or.accumulate(
                        np.stack(
                            [
                                drift_screen_flags(hist, j, thr, "slope")
                                for j in range(2, i + 1)
                            ]
                        ),
                        axis=0,
                    )
                    .any(axis=0)
                    .mean()
                ),
            )
        out[scn] = rec
    return out


def guard_profile(hists: dict, eb20: dict, ebx: dict, thr: dict) -> dict:
    """시나리오별 가드 진단 — 열람 5·6: EB 경계 · EB-X 경계(가장 뜨거운 지표) · 하한(ρ_eb+ρ_d) · 의심률."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        reps = hist[0].shape[0]
        rec = {}
        for i in (5, 6):
            n = LOOKS[i]
            p20 = SG20.eb_posterior(hist, i, eb20)
            px = SP22.eb_posterior_x(hist, i, ebx)
            hi_eb = _HI_OBF[SP22.snap_rho(p20["rho"]), i]
            hi_x = _HI_OBF[SP22.snap_rho(px["rho"]), i]
            hi_floor = _HI_OBF[
                SP22.snap_rho(np.clip(p20["rho"] + DRIFT_MARGIN, 0.0, RHO_CAP)), i
            ]
            z2 = SP22.cross_z2(hist, i)
            top = z2.argmax(axis=1)
            rows = np.arange(reps)
            f = drift_screen_flags(hist, i, thr, "slope")
            rec[str(i)] = dict(
                n=int(n),
                hi_eb_med=float(np.median(hi_eb)),
                hi_x_hot_med=float(np.median(hi_x[rows, top])),
                hi_x_hot_p10=float(np.percentile(hi_x[rows, top], 10)),
                hi_floor_med=float(np.median(hi_floor)),
                gap_eb_x_hot=float(np.median(hi_eb - hi_x[rows, top])),
                floor_bind_pct=100.0 * float((hi_x[rows, top] < hi_floor).mean()),
                rho_eb_med=float(np.median(p20["rho"])),
                rho_x_med=float(np.median(px["rho"])),
                screen_flag_pct=100.0 * float(f.mean()),
                screen_med_slope=float(np.median(slope_screen_stat(hist, i))),
            )
        out[scn] = rec
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    table = SP22.get_burst_table()
    print("  burst null table ready", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    cal, n_stable = SG20.build_calibration()
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, CROSS_TRIM)
    thr = calibrate_drift_screen(cal, n_stable, SCREEN_Q)
    print("  EB prior (#20) + EB-X prior + drift screen thresholds fitted", flush=True)

    grid, reliability = run_scenarios(reps, hists, eb20, ebx, table, thr)
    drift = run_drift_sweep(reps, hists, eb20, ebx, table, thr)
    burst = run_burst_sweep(reps, eb20, ebx, table, thr)
    ramp = run_ramp_sweep(reps, eb20, ebx, table, thr)
    scr = screen_profile(hists, thr)
    gua = guard_profile(hists, eb20, ebx, thr)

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
        n_max=N_MAX,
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
        screen_q=SCREEN_Q,
        screen_min_look=SCREEN_MIN_LOOK,
        acf_min_fail=ACF_MIN_FAIL,
        acf_min_metrics=ACF_MIN_METRICS,
        drift_margin=DRIFT_MARGIN,
        sticky=STICKY,
        hi_fixed=list(_HI_FIXED),
        hi_kd15=list(_HI_KD15),
        screen_thresholds={
            str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in thr.items()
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
        screen_profile=scr,
        guard_profile=gua,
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
            cells.append(f"{m[:11]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<14} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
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
