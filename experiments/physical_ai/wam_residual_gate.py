"""World Action Model(WAM) 예측 잔차 감시 게이트 (로봇 QA #23).

22편은 "박스 안착 + 손 뗌"을 상위 판단기와 결정론적 제약 오라클로 교차 검증했다.
이번 편은 그 앞단 — **행동을 주면 다음 상태를 예측하는 월드 액션 모델(WAM)** — 을
작은 결정론적 시뮬레이터로 모사하고, 예측 모델이 말한 다음 상태와 실제 시뮬레이션
결과의 **잔차(residual)** 를 감시해 이상을 조기에 잡는 QA 게이트를 세운다.

  A. 2차원 박스 이송 시뮬레이터 (결정론적, 고정 시드)
     - 1.7 s(170틱 · 10 ms) 에피소드: 0.2 s 파지 → L 자 경로 이송(x 0.30 m → y 0.15 m)
       → 1.5 s 방출. PD 추종 제어(명령 가속도 상한 6 m/s²).
     - **실제**(actual): 질량 m_rel · 점성 마찰 c_d · 파지 가속도 한계 a_grip 모델.
       |a_des| 가 a_grip 을 넘으면 미끄러짐(가속도는 a_grip 으로 잘리고 접촉 플래그 0).
     - **명목 동역학 예측기**(WAM 모사): 모든 파라미터를 명목값으로 알고, 미끄러짐·
       가림을 모른다. 관측 o_t 와 명령 u_t 로 f_nom(o_t, u_t) 를 한 스텝 굴리고,
       지평 H 면 o_t 에서 H 스텝을 자유 롤아웃해 o_{t+H} 와 비교한다.
     - **관측**: 위치 σ 0.5 mm · 속도 σ 5 mm/s · 접촉 플래그 글리치 0.4 %/틱.

  B. 고장·외란 5종 (틱 60 = 0.60 s, 가속 피크 구간에서 주입)
     - F1 friction : 점성 마찰 c_d 0.8 → 2.4 (표면·관절 마찰 증가)
     - F2 load     : 질량 1.00 → 1.35 (하중 35 % 증가)
     - F3 occlusion: 40틱(0.4 s) 동안 관측 정지(마지막 관측값 고정 — 카메라 가림)
     - F4 slip     : 파지 가속도 한계 6.0 → 2.0 m/s² (파지력 저하 → 미끄러짐)
     - F5 wear     : 점성 마찰 0.8 → 2.4 로 70틱(0.7 s)에 걸쳐 선형 악화(점진 마모)
     - F0 nominal  : 외란 없음 (오탐률 검증용)

  C. 잔차 벡터와 통계량 (지평 H ∈ {1, 2, 4, 8})
     - r_t = [e_px, e_py, e_vx, e_vy, e_c] — 관측 − 예측 (위치 m · 속도 m/s · 접촉 플래그).
     - 명목 캘리브레이션 에피소드에서 μ_H, Σ_H 를 추정해 **마할라노비스 d²** 로 백색화.
       대각 표준화(상관 무시) d²_diag 와 비교한다.
     - 검출기 4종: CHI2(순간 d² 임계) · EWMA(λ 0.2) · CUSUM(k = μ + 0.5σ) ·
       DIAG(대각 표준화 순간 임계). 임계값은 명목 캘리브레이션의 **에피소드당 최대
       통계량 분위수**로 잡아 에피소드당 오탐률(FPR) 예산을 지킨다.
     - 지평을 여러 개 동시에 감시하면 다중 비교가 된다 — 4개 지평 임계값을 각각
       1 % 로 잡은 NAIVE_UNION 과 α/4 보정 BONF_UNION 의 실제 합집합 FPR 을 잰다.

  D. 결과 지표
     - 시나리오별 d² 평균·꼬리 비율(χ²₅ 99.9 % 분위 초과 틱 비율)·성분별 |z| —
       어떤 성분이 어떤 고장에 반응하는가.
     - 고정 FPR 예산(에피소드당 1 %)에서 시나리오 × 지평 × 검출기의 탐지율 ·
       평균 탐지 지연(틱, 관측 가능 시점 t+H 기준) · 미탐률.
     - FPR 예산 스윕(0.5·1·2·5·10 %) — 지연 vs 오탐 트레이드오프.
     - 지평 트레이드오프 — 신호(H 배 증폭) vs 지연(+H 틱).

실행:
    python3 experiments/physical_ai/wam_residual_gate.py --json reports/physical-ai-day23/run.json
    python3 experiments/physical_ai/gate23.py --json reports/physical-ai-day23/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

import numpy as np

# ═══════════════════════════════════════════════════════════════════════════
# 0. 과제·동역학·관측 상수
# ═══════════════════════════════════════════════════════════════════════════

DT = 0.01  # s — 10 ms 제어 주기
TICKS = 190  # 1.9 s 에피소드
CARRY_START = 20  # 0.20 s 파지 완료
CARRY_END = 160  # 1.60 s 방출
X_START, X_END, X_AMP = 20, 105, 0.30  # x: 20→105틱에 0.30 m
Y_START, Y_END, Y_AMP = 95, 150, 0.15  # y: 95→150틱에 0.15 m

KP = 120.0  # 1/s² — PD 위치 이득
KD = 20.0  # 1/s  — PD 속도 이득 (기준 궤적 피드포워드 포함)
A_MAX = 6.0  # m/s² — 명령 가속도 상한

C_D_NOM = 0.8  # 1/s — 명목 점성 마찰
M_NOM = 1.0  # kg
A_GRIP_NOM = 8.0  # m/s² — 명목 파지 가속도 한계 (명령 상한 6.0·마찰 항보다 커서 명목에서는 절대 안 미끄러진다)

SIG_P = 0.0005  # m — 위치 관측 잡음
SIG_V = 0.005  # m/s — 속도 관측 잡음
P_GLITCH = 0.004  # /틱 — 접촉 플래그 관측 글리치 확률 (3틱 다수결 디바운스)
CONTACT_VAR_FLOOR = 0.02**2  # 접촉 성분 분산 하한 (수치 안정 — z ≈ 50/틱 불일치)

T_ON = 60  # 고장 주입 틱 (가속 피크)
OCC_LEN = 40  # 가림 지속 틱

# 고장 시나리오: (설명, 파라미터)
SCENARIO_IDS = (
    "F0_nominal",
    "F1_friction",
    "F2_load",
    "F3_occlusion",
    "F4_slip",
    "F5_wear",
)
FAULTS: dict[str, dict[str, float]] = {
    "F0_nominal": {},
    "F1_friction": {"c_d_to": 2.4},
    "F2_load": {"m_rel": 1.5},
    "F3_occlusion": {"occlusion": 1.0},
    "F4_slip": {"a_grip": 1.3},
    "F5_wear": {"c_d_to": 2.4, "ramp_ticks": 70.0},
}

HORIZONS = (1, 2, 4, 8)  # 예측 지평(틱)
DETECTORS = ("CHI2", "EWMA", "CUSUM", "DIAG")
EWMA_LAMBDA = 0.2
CUSUM_K_SIGMA = 0.5  # k = μ_d² + 0.5·σ_d²
FPR_BUDGET = 0.01  # 에피소드당 오탐률 예산
FPR_SWEEP = (0.005, 0.01, 0.02, 0.05, 0.10)

N_CAL = 8000  # 명목 캘리브레이션 에피소드 (임계값)
N_TEST = 2000  # 명목 시험 에피소드 (오탐 검증)
N_FAULT = 500  # 고장 시나리오당 에피소드

SEED_CAL = 232001
SEED_TEST = 232002
SEED_FAULT = 232100

CHI2_5_MEAN = 5.0
CHI2_5_SD = math.sqrt(2.0 * 5.0)
# 꼬리 비율 기준 (명목 d² 4자유도 활성 · 이 값을 넘는 틱 비율)
D2_TAIL_Q = 20.515


# ═══════════════════════════════════════════════════════════════════════════
# 1. 기준 궤적 · 명목 예측기 · 실제 플랜트
# ═══════════════════════════════════════════════════════════════════════════


def reference_path() -> np.ndarray:
    """(TICKS, 2) 기준 위치 — 코사인 이징의 L 자 경로."""
    t = np.arange(TICKS, dtype=float)
    ref = np.zeros((TICKS, 2), dtype=float)
    ux = np.clip((t - X_START) / (X_END - X_START), 0.0, 1.0)
    ref[:, 0] = X_AMP * 0.5 * (1.0 - np.cos(np.pi * ux))
    uy = np.clip((t - Y_START) / (Y_END - Y_START), 0.0, 1.0)
    ref[:, 1] = Y_AMP * 0.5 * (1.0 - np.cos(np.pi * uy))
    return ref


REF = reference_path()
REF_V = np.gradient(REF, DT, axis=0)
REF_A = np.gradient(REF_V, DT, axis=0)


def in_carry(tick: int) -> bool:
    return CARRY_START <= tick < CARRY_END


def command(p: np.ndarray, v: np.ndarray, tick: int) -> np.ndarray:
    """기준 궤적 피드포워드 + PD 피드백 명령 가속도 — 상한 A_MAX 로 자른다."""
    u = REF_A[tick] + KP * (REF[tick] - p) + KD * (REF_V[tick] - v)
    return np.clip(u, -A_MAX, A_MAX)


def obs_noise(
    rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """에피소드×틱 관측 잡음 — (위치, 속도, 접촉 글리치)."""
    np_noise = rng.normal(0.0, SIG_P, size=(n, TICKS, 2))
    nv_noise = rng.normal(0.0, SIG_V, size=(n, TICKS, 2))
    glitch = (rng.random((n, TICKS)) < P_GLITCH).astype(float)
    return np_noise, nv_noise, glitch


def simulate_actual(
    n: int,
    rng: np.random.Generator,
    fault: dict[str, float],
    collect_trace: bool = False,
) -> dict[str, Any]:
    """실제 플랜트 + 관측. 반환: p_obs, v_obs, c_obs (+ 선택적 궤적·슬립 수)."""
    m_rel_to = float(fault.get("m_rel", M_NOM))
    a_grip = float(fault.get("a_grip", A_GRIP_NOM))
    c_d_to = float(fault.get("c_d_to", C_D_NOM))
    ramp = float(fault.get("ramp_ticks", 0.0))
    occl = bool(fault.get("occlusion", 0.0))

    n_p, n_v, glitch = obs_noise(rng, n)

    p = np.zeros((n, 2), dtype=float)
    v = np.zeros((n, 2), dtype=float)
    c_true = np.zeros((n,), dtype=float)

    p_obs = np.zeros((n, TICKS, 2), dtype=float)
    v_obs = np.zeros((n, TICKS, 2), dtype=float)
    c_obs = np.zeros((n, TICKS), dtype=float)

    slip_ticks = np.zeros((n,), dtype=float)
    slip_first = np.full((n,), float(TICKS))
    trace_p = np.zeros((n, TICKS, 2)) if collect_trace else None
    trace_v = np.zeros((n, TICKS, 2)) if collect_trace else None
    trace_a = np.zeros((n, TICKS)) if collect_trace else None
    trace_c = np.zeros((n, TICKS)) if collect_trace else None

    # 관측(노이즈 포함) — 가림 창은 이전 관측값을 그대로 쓴다
    last_p = np.zeros((n, 2))
    last_v = np.zeros((n, 2))
    last_c = np.zeros((n,))

    for t in range(TICKS):
        # 마찰 계수 (점진 마모는 선형 램프)
        if t >= T_ON and c_d_to != C_D_NOM:
            if ramp > 0:
                w = min(1.0, (t - T_ON) / ramp)
                c_d = C_D_NOM + (c_d_to - C_D_NOM) * w
            else:
                c_d = c_d_to
        else:
            c_d = C_D_NOM
        m_rel = m_rel_to if t >= T_ON else M_NOM
        a_grip_t = a_grip if t >= T_ON else A_GRIP_NOM

        # 이번 틱 관측 확정 (가림이면 직전 관측 고정)
        occl_now = occl and T_ON <= t < T_ON + OCC_LEN and t > 0
        if occl_now:
            op, ov = last_p.copy(), last_v.copy()
        else:
            op, ov = p + n_p[:, t], v + n_v[:, t]

        # 명령 → 실제 가속도 (파지 중 한계 초과면 미끄러짐)
        u = command(op, ov, t)
        a_des = u / m_rel - c_d * v
        norm = np.sqrt((a_des**2).sum(axis=1))
        if in_carry(t):
            slip = norm > a_grip_t
            cap = a_grip_t / np.maximum(norm, 1e-12)
            a = np.where(slip[:, None], a_des * cap[:, None], a_des)
            c_now = np.where(slip, 0.0, 1.0)
            slip_ticks += slip.astype(float)
            slip_first = np.where(slip & (slip_first >= TICKS), float(t), slip_first)
        else:
            a = a_des
            c_now = np.zeros((n,))
        c_true = c_now

        if occl_now:
            oc = last_c.copy()
        else:
            oc = c_now * (1.0 - glitch[:, t]) + (1.0 - c_now) * glitch[:, t]
        last_p, last_v, last_c = op, ov, oc
        p_obs[:, t], v_obs[:, t], c_obs[:, t] = op, ov, oc
        if collect_trace:
            trace_p[:, t], trace_v[:, t] = p.copy(), v.copy()
            trace_a[:, t] = norm
            trace_c[:, t] = c_true.copy()

        p = p + DT * v + 0.5 * DT * DT * a
        v = v + DT * a

    out: dict[str, Any] = {
        "p_obs": p_obs,
        "v_obs": v_obs,
        "c_obs": c_obs,
        "slip_ticks": slip_ticks,
        "slip_first": slip_first,
    }
    if collect_trace:
        out["trace_p"], out["trace_v"], out["trace_a"], out["trace_c"] = (
            trace_p,
            trace_v,
            trace_a,
            trace_c,
        )
    return out


def rollout_residuals(ep: dict[str, Any], horizon: int) -> np.ndarray:
    """지평 H 예측 잔차 (N, TICKS−H, 5) — 관측 − 명목 롤아웃 예측."""
    p_obs, v_obs, c_obs = ep["p_obs"], ep["v_obs"], ep["c_obs"]
    n = p_obs.shape[0]
    L = TICKS - horizon
    out = np.zeros((n, L, 5), dtype=float)
    for t in range(L):
        p = p_obs[:, t].copy()
        v = v_obs[:, t].copy()
        for k in range(horizon):
            u = command(p, v, t + k)
            a = u - C_D_NOM * v
            p = p + DT * v + 0.5 * DT * DT * a
            v = v + DT * a
        c_pred = 1.0 if in_carry(t + horizon) else 0.0
        out[:, t, 0:2] = p_obs[:, t + horizon] - p
        out[:, t, 2:4] = v_obs[:, t + horizon] - v
        out[:, t, 4] = c_obs[:, t + horizon] - c_pred
    # 접촉 성분만 지속 불일치 마스크 — 3틱 연속 같은 부호의 불일치만 남긴다(단발·2틱 글리치 무시)
    raw_c = out[:, :, 4].copy()
    kept = np.zeros_like(raw_c, dtype=bool)
    kept[:, 2:] = (
        (raw_c[:, 2:] != 0.0)
        & (raw_c[:, 2:] == raw_c[:, 1:-1])
        & (raw_c[:, 1:-1] == raw_c[:, :-2])
    )
    out[:, :, 4] = np.where(kept, raw_c, 0.0)
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 2. 백색화 · 통계량 · 검출기
# ═══════════════════════════════════════════════════════════════════════════


def fit_whitener(res_cal: np.ndarray) -> dict[str, Any]:
    """명목 잔차에서 평균·공분산·백색화 행렬(마할라노비스)·대각 표준편차."""
    flat = res_cal.reshape(-1, 5)
    mu = flat.mean(axis=0)
    xc = flat - mu
    cov = (xc.T @ xc) / len(xc)
    # 대칭화 + 대각 요동 보정
    cov = np.triu(cov) + np.triu(cov, 1).T + np.eye(5) * 1e-15
    # 접촉 플래그 성분은 디바운스 뒤 명목 잔차가 사실상 0 — 수치 안정용 분산 하한 σ_c ≥ 0.02
    cov[4, 4] = max(cov[4, 4], CONTACT_VAR_FLOOR)
    w, vec = np.linalg.eigh(cov)
    w = np.maximum(w, 1e-15)
    inv_sqrt = vec @ np.diag(1.0 / np.sqrt(w)) @ vec.T
    sd = np.sqrt(np.diag(cov))
    return {
        "mu": mu,
        "cov": cov,
        "eig": w,
        "inv_sqrt": inv_sqrt,
        "sd": sd,
        "cond": float(w.max() / w.min()),
    }


def residual_stats(res: np.ndarray, wh: dict[str, Any]) -> dict[str, np.ndarray]:
    """잔차 (N,L,5) → 마할라노비스 d² · 대각 표준화 d²_diag · 백색화 z."""
    z = (res - wh["mu"]) @ wh["inv_sqrt"]
    d2 = (z**2).sum(axis=2)
    zdiag = (res - wh["mu"]) / wh["sd"]
    d2_diag = (zdiag**2).sum(axis=2)
    return {"z": z, "d2": d2, "d2_diag": d2_diag}


def detector_series(stat: np.ndarray, kind: str, cusum_k: float) -> np.ndarray:
    """(N,L) 통계량 → 검출기 통계량 (N,L)."""
    if kind in ("CHI2", "DIAG"):
        return stat
    if kind == "EWMA":
        out = np.zeros_like(stat)
        z = np.full(stat.shape[0], CHI2_5_MEAN)
        for t in range(stat.shape[1]):
            z = EWMA_LAMBDA * stat[:, t] + (1.0 - EWMA_LAMBDA) * z
            out[:, t] = z
        return out
    if kind == "CUSUM":
        out = np.zeros_like(stat)
        c = np.zeros(stat.shape[0])
        for t in range(stat.shape[1]):
            c = np.maximum(0.0, c + stat[:, t] - cusum_k)
            out[:, t] = c
        return out
    raise ValueError(kind)


def thresholds_from_cal(
    cal_stats: dict[str, np.ndarray],
    wh: dict[str, Any],
    horizons: tuple[int, ...],
    kind_h: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """명목 캘리브레이션 에피소드의 **에피소드당 최대 통계량** 분위수로 임계값을 잡는다.

    cal_stats: {H: {"d2": (N_cal,L), "d2_diag": (N_cal,L)}} — H 별 시리즈 길이가 다르므로
    horizons 별로 따로 처리한다.
    """
    out: dict[str, Any] = {}
    for H in horizons:
        s = cal_stats["H"][H] if "H" in cal_stats else cal_stats[H]
        d2_mean = float(s["d2"].mean())
        d2_sd = float(s["d2"].std())
        cusum_k = d2_mean + CUSUM_K_SIGMA * d2_sd
        maxima: dict[str, np.ndarray] = {}
        series = {
            "CHI2": detector_series(s["d2"], "CHI2", cusum_k),
            "EWMA": detector_series(s["d2"], "EWMA", cusum_k),
            "CUSUM": detector_series(s["d2"], "CUSUM", cusum_k),
            "DIAG": detector_series(s["d2_diag"], "DIAG", cusum_k),
        }
        for kind, arr in series.items():
            maxima[kind] = arr.max(axis=1)
        out[H] = {
            "cusum_k": cusum_k,
            "d2_mean": d2_mean,
            "d2_sd": d2_sd,
            "maxima": maxima,
        }
    return out


def quantile_threshold(maxima: np.ndarray, fpr: float) -> float:
    """에피소드당 FPR = fpr 이 되는 임계값 (경험적 분위수, 선형 보간)."""
    return float(np.quantile(maxima, 1.0 - fpr, method="linear"))


def first_alarm(series: np.ndarray, thr: float) -> np.ndarray:
    """(N,L) → 각 에피소드 첫 초과 인덱스 (없으면 −1)."""
    hit = series > thr
    any_hit = hit.any(axis=1)
    idx = hit.argmax(axis=1).astype(float)
    idx[~any_hit] = -1.0
    return idx


# ═══════════════════════════════════════════════════════════════════════════
# 3. 실행 — 잔차 통계 · 검출률 · 트레이드오프
# ═══════════════════════════════════════════════════════════════════════════


def _f(v: float, nd: int = 4) -> float:
    return float(round(float(v), nd))


def residual_res_table(
    ep: dict[str, Any], st: dict[str, np.ndarray], wh: dict[str, Any]
) -> dict[str, float]:
    """시나리오 하나의 잔차 분포 요약 (H 별)."""
    out: dict[str, float] = {}
    return out


def run(
    seed_cal: int = SEED_CAL,
    seed_test: int = SEED_TEST,
    seed_fault: int = SEED_FAULT,
    n_cal: int = N_CAL,
    n_test: int = N_TEST,
    n_fault: int = N_FAULT,
) -> dict[str, Any]:
    timings: dict[str, float] = {}
    env = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "cpu": os.cpu_count(),
    }
    t0 = time.perf_counter()

    # ── 3.1 명목 캘리브레이션 잔차 (지평별) ──────────────────────────────
    rng = np.random.default_rng(seed_cal)
    cal_ep = simulate_actual(n_cal, rng, FAULTS["F0_nominal"])
    t_sim = time.perf_counter()
    cal_res = {H: rollout_residuals(cal_ep, H) for H in HORIZONS}
    t_roll = time.perf_counter()
    whiteners = {H: fit_whitener(cal_res[H]) for H in HORIZONS}
    cal_stats = {H: residual_stats(cal_res[H], whiteners[H]) for H in HORIZONS}

    # 명목 참조 분포 (d² 기대값 5)
    nominal_ref = {
        H: {
            "d2_mean": float(cal_stats[H]["d2"].mean()),
            "d2_sd": float(cal_stats[H]["d2"].std()),
            "d2_tail_frac": float((cal_stats[H]["d2"] > D2_TAIL_Q).mean() * 100.0),
            "diag_mean": float(cal_stats[H]["d2_diag"].mean()),
        }
        for H in HORIZONS
    }
    thresholds = thresholds_from_cal(cal_stats, whiteners, HORIZONS)

    # ── 3.2 명목 시험 에피소드 (오탐률 검증) ─────────────────────────────
    rng = np.random.default_rng(seed_test)
    test_ep = simulate_actual(n_test, rng, FAULTS["F0_nominal"])
    test_res = {H: rollout_residuals(test_ep, H) for H in HORIZONS}
    test_stats = {H: residual_stats(test_res[H], whiteners[H]) for H in HORIZONS}

    nominal_fpr: dict[str, dict[str, dict[str, float]]] = {}
    test_alarm_series: dict[str, dict[str, dict[str, np.ndarray]]] = {}
    for H in HORIZONS:
        nominal_fpr[str(H)] = {}
        test_alarm_series[str(H)] = {}
        s = test_stats[H]
        tk = thresholds[H]
        series = {
            "CHI2": detector_series(s["d2"], "CHI2", tk["cusum_k"]),
            "EWMA": detector_series(s["d2"], "EWMA", tk["cusum_k"]),
            "CUSUM": detector_series(s["d2"], "CUSUM", tk["cusum_k"]),
            "DIAG": detector_series(s["d2_diag"], "DIAG", tk["cusum_k"]),
        }
        test_alarm_series[str(H)] = series
        for kind in DETECTORS:
            thr = quantile_threshold(tk["maxima"][kind], FPR_BUDGET)
            idx = first_alarm(series[kind], thr)
            hit = idx >= 0
            nominal_fpr[str(H)][kind] = {
                "threshold": _f(thr, 4),
                "fpr_pct": _f(hit.mean() * 100.0, 3),
                "mean_alarm_tick": _f(
                    float(np.mean(idx[hit] + H)) if hit.any() else -1.0, 2
                ),
            }
            tk.setdefault("thr_budget", {}).setdefault(kind, {})[str(FPR_BUDGET)] = thr

    # ── 3.3 고장 시나리오 에피소드 ──────────────────────────────────────
    fault_eps: dict[str, dict[str, Any]] = {}
    fault_res: dict[str, dict[int, np.ndarray]] = {}
    fault_stats: dict[str, dict[int, dict[str, np.ndarray]]] = {}
    for i, sid in enumerate(SCENARIO_IDS):
        if sid == "F0_nominal":
            continue
        rng = np.random.default_rng(seed_fault + i * 17)
        ep = simulate_actual(n_fault, rng, FAULTS[sid])
        fault_eps[sid] = ep
        fault_res[sid] = {H: rollout_residuals(ep, H) for H in HORIZONS}
        fault_stats[sid] = {
            H: residual_stats(fault_res[sid][H], whiteners[H]) for H in HORIZONS
        }
    t_fault = time.perf_counter()

    # ── 3.4 잔차 분포 요약 (H=1·8 성분별 |z| · d² 평균 · 꼬리 비율) ──────
    def _dist_summary(stats_by_h: dict[int, dict[str, np.ndarray]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for H in (1, 2, 4, 8):
            s = stats_by_h[H]
            z = s["z"]
            out[str(H)] = {
                "d2_mean": _f(s["d2"].mean(), 3),
                "d2_p95": _f(np.quantile(s["d2"], 0.95), 3),
                "d2_tail_pct": _f((s["d2"] > D2_TAIL_Q).mean() * 100.0, 3),
                "diag_mean": _f(s["d2_diag"].mean(), 3),
                "abs_z_mean": [
                    _f(float(np.abs(z[:, :, k]).mean()), 3) for k in range(5)
                ],
                "z_mean": [_f(float(z[:, :, k].mean()), 3) for k in range(5)],
            }
        return out

    dist_summary = {"F0_nominal": _dist_summary(test_stats)}
    for sid in fault_eps:
        dist_summary[sid] = _dist_summary(fault_stats[sid])

    # ── 3.5 고정 FPR 1 % 에서 탐지율·지연 ────────────────────────────────
    win = TICKS - 1 - T_ON  # 고장 후 관측 가능 창 (109틱)

    onset_ref = {
        sid: (
            fault_eps[sid]["slip_first"].copy()
            if sid == "F4_slip"
            else np.full(n_fault, float(T_ON))
        )
        for sid in fault_eps
    }

    def detection_table(sid: str) -> dict[str, Any]:
        per_h: dict[str, Any] = {}
        tref = onset_ref[sid]
        for H in HORIZONS:
            tk = thresholds[H]
            s = fault_stats[sid][H]
            series = {
                "CHI2": detector_series(s["d2"], "CHI2", tk["cusum_k"]),
                "EWMA": detector_series(s["d2"], "EWMA", tk["cusum_k"]),
                "CUSUM": detector_series(s["d2"], "CUSUM", tk["cusum_k"]),
                "DIAG": detector_series(s["d2_diag"], "DIAG", tk["cusum_k"]),
            }
            per_h[str(H)] = {}
            for kind in DETECTORS:
                thr = tk["thr_budget"][kind][str(FPR_BUDGET)]
                idx = first_alarm(series[kind], thr)
                alarm_tick = idx + H  # 관측 가능 시점
                pre = (idx >= 0) & (alarm_tick < tref)  # 고장 전 알람 = 오탐
                post = (idx >= 0) & (alarm_tick >= tref)
                delay = np.where(post, alarm_tick - tref, TICKS - tref)
                per_h[str(H)][kind] = {
                    "threshold": _f(thr, 3),
                    "det_rate_pct": _f(post.mean() * 100.0, 2),
                    "miss_rate_pct": _f((~post).mean() * 100.0, 2),
                    "pre_alarm_pct": _f(pre.mean() * 100.0, 3),
                    "delay_mean_ticks": _f(float(delay.mean()), 2),
                    "delay_mean_detected_ticks": _f(
                        float((alarm_tick[post] - tref[post]).mean())
                        if post.any()
                        else -1.0,
                        2,
                    ),
                    "delay_p90_ticks": _f(float(np.quantile(delay, 0.90)), 1),
                }
        return per_h

    detection = {sid: detection_table(sid) for sid in fault_eps}

    # ── 3.6 FPR 예산 스윕 (CHI2 · EWMA · CUSUM, 지평 1·4·8) ──────────────
    sweep: dict[str, Any] = {}
    for H in (1, 4, 8):
        tk = thresholds[H]
        s = test_stats[H]
        series_nom = {
            "CHI2": detector_series(s["d2"], "CHI2", tk["cusum_k"]),
            "EWMA": detector_series(s["d2"], "EWMA", tk["cusum_k"]),
            "CUSUM": detector_series(s["d2"], "CUSUM", tk["cusum_k"]),
        }
        per_h: dict[str, Any] = {}
        for kind in ("CHI2", "EWMA", "CUSUM"):
            per_budget: dict[str, Any] = {}
            for budget in FPR_SWEEP:
                thr = quantile_threshold(tk["maxima"][kind], budget)
                nom_hit = (first_alarm(series_nom[kind], thr) >= 0).mean() * 100.0
                per_sid: dict[str, Any] = {}
                for sid in fault_eps:
                    fs = fault_stats[sid][H]
                    ser = detector_series(fs["d2"], kind, tk["cusum_k"])
                    idx = first_alarm(ser, thr)
                    alarm_tick = idx + H
                    tref = onset_ref[sid]
                    post = (idx >= 0) & (alarm_tick >= tref)
                    delay = np.where(post, alarm_tick - tref, TICKS - tref)
                    per_sid[sid] = {
                        "det_pct": _f(post.mean() * 100.0, 2),
                        "delay_ticks": _f(float(delay.mean()), 2),
                    }
                per_budget[f"{budget:.3f}"] = {
                    "threshold": _f(thr, 3),
                    "nom_fpr_pct": _f(nom_hit, 3),
                    "scenarios": per_sid,
                }
            per_h[kind] = per_budget
        sweep[str(H)] = per_h

    # ── 3.7 다중 지평 결합 (NAIVE_UNION vs BONF_UNION) ───────────────────
    def union_table(fpr_each: float, label: str, hs: tuple[int, ...]) -> dict[str, Any]:
        # 지정 지평들의 CHI2 임계값을 fpr_each 로 잡아 OR 결합
        alarms_nom = np.zeros(n_test, dtype=bool)
        thrs: dict[str, float] = {}
        for H in hs:
            tk = thresholds[H]
            thr = quantile_threshold(tk["maxima"]["CHI2"], fpr_each)
            thrs[str(H)] = _f(thr, 3)
            ser = detector_series(test_stats[H]["d2"], "CHI2", tk["cusum_k"])
            alarms_nom |= (ser > thr).any(axis=1)
        per_sid: dict[str, Any] = {}
        for sid in fault_eps:
            tref = onset_ref[sid]
            first = np.full(n_fault, np.inf)
            for H in hs:
                tk = thresholds[H]
                thr = quantile_threshold(tk["maxima"]["CHI2"], fpr_each)
                ser = detector_series(fault_stats[sid][H]["d2"], "CHI2", tk["cusum_k"])
                idx = first_alarm(ser, thr)
                tick = idx + H
                ok = (idx >= 0) & (tick >= tref)
                first = np.where(ok & (tick < first), tick, first)
            hits = np.isfinite(first)
            delays = np.where(hits, first - tref, TICKS - tref)
            per_sid[sid] = {
                "det_pct": _f(hits.mean() * 100.0, 2),
                "delay_ticks": _f(float(delays.mean()), 2),
            }
        return {
            "label": label,
            "fpr_each": fpr_each,
            "thresholds": thrs,
            "nominal_union_fpr_pct": _f(alarms_nom.mean() * 100.0, 3),
            "scenarios": per_sid,
        }

    union = {
        "NAIVE_UNION": union_table(FPR_BUDGET, "각 지평 1 % → OR 결합", HORIZONS),
        "BONF_UNION": union_table(
            FPR_BUDGET / len(HORIZONS), "각 지평 0.25 % → OR 결합 (α/4)", HORIZONS
        ),
        "SINGLE_H1": union_table(FPR_BUDGET, "H=1 단독", (1,)),
        "SINGLE_H8": union_table(FPR_BUDGET, "H=8 단독", (8,)),
    }

    # ── 3.8 신호대잡음: 지평별 d² 평균 (고장 후 창만) ────────────────────
    snr: dict[str, Any] = {}
    for H in HORIZONS:
        t_from = max(0, T_ON - H)  # 잔차 창 인덱스: 관측 시점 t+H ≥ T_ON
        row: dict[str, float] = {
            "F0_nominal": _f(float(test_stats[H]["d2"][:, T_ON:].mean()), 2)
        }
        for sid in fault_eps:
            row[sid] = _f(float(fault_stats[sid][H]["d2"][:, T_ON:].mean()), 2)
        snr[str(H)] = row

    t_end = time.perf_counter()
    timings = {
        "sim_cal_s": round(t_sim - t0, 3),
        "rollout_s": round(t_roll - t_sim, 3),
        "fault_s": round(t_fault - t_roll, 3),
        "total_s": round(t_end - t0, 3),
        "numpy": np.__version__,
    }

    # ── 3.9 결정론 검증용 요약 지문 ─────────────────────────────────────
    rng_d = np.random.default_rng(seed_fault)
    det_ep = simulate_actual(8, rng_d, FAULTS["F4_slip"], collect_trace=True)
    det_summary = {
        "slip_ticks_mean": _f(float(det_ep["slip_ticks"].mean()), 3),
        "slip_ticks_nonzero_pct": _f(
            float((det_ep["slip_ticks"] > 0).mean() * 100.0), 2
        ),
        "last_p_mean": _f(float(det_ep["p_obs"][:, -1, 0].mean()), 4),
    }

    # 명목 궤적 추적 요약 (엔지니어링 sanity)
    rng_t = np.random.default_rng(SEED_TEST)
    nom_tr = simulate_actual(64, rng_t, FAULTS["F0_nominal"], collect_trace=True)
    final_err_x = float(np.abs(nom_tr["p_obs"][:, CARRY_END - 1, 0] - X_AMP).mean())
    final_err_y = float(np.abs(nom_tr["p_obs"][:, CARRY_END - 1, 1] - Y_AMP).mean())
    peak_cmd = float(nom_tr["trace_a"].max())
    nominal_tracking = {
        "slip_ticks_mean": _f(float(nom_tr["slip_ticks"].mean()), 4),
        "final_err_x_mm": _f(final_err_x * 1000.0, 2),
        "final_err_y_mm": _f(final_err_y * 1000.0, 2),
        "peak_a_des": _f(peak_cmd, 2),
    }

    res: dict[str, Any] = {
        "env": env,
        "constants": {
            "dt": DT,
            "ticks": TICKS,
            "carry": [CARRY_START, CARRY_END],
            "path": {"x": [X_START, X_END, X_AMP], "y": [Y_START, Y_END, Y_AMP]},
            "pd": {"kp": KP, "kd": KD, "a_max": A_MAX},
            "plant": {"c_d_nom": C_D_NOM, "m_nom": M_NOM, "a_grip_nom": A_GRIP_NOM},
            "obs": {"sig_p": SIG_P, "sig_v": SIG_V, "p_glitch": P_GLITCH},
            "t_on": T_ON,
            "occ_len": OCC_LEN,
            "horizons": list(HORIZONS),
            "detectors": list(DETECTORS),
            "ewma_lambda": EWMA_LAMBDA,
            "cusum_k_sigma": CUSUM_K_SIGMA,
            "fpr_budget": FPR_BUDGET,
            "fpr_sweep": list(FPR_SWEEP),
        },
        "samples": {
            "n_cal": n_cal,
            "n_test": n_test,
            "n_fault": n_fault,
            "episodes_total": n_cal + n_test + n_fault * (len(SCENARIO_IDS) - 1),
        },
        "seeds": {"cal": seed_cal, "test": seed_test, "fault": seed_fault},
        "whiteners": {
            str(H): {
                "mu": [float(x) for x in whiteners[H]["mu"]],
                "sd": [float(x) for x in whiteners[H]["sd"]],
                "cond": float(whiteners[H]["cond"]),
                "eig_max": float(whiteners[H]["eig"].max()),
                "eig_min": float(whiteners[H]["eig"].min()),
            }
            for H in HORIZONS
        },
        "nominal_ref": {str(H): nominal_ref[H] for H in HORIZONS},
        "nominal_fpr": nominal_fpr,
        "thresholds": {
            str(H): {
                "cusum_k": _f(thresholds[H]["cusum_k"], 4),
                "maxima_median": {
                    k: _f(float(np.median(v)), 3)
                    for k, v in thresholds[H]["maxima"].items()
                },
            }
            for H in HORIZONS
        },
        "dist_summary": dist_summary,
        "snr_mean_d2": snr,
        "detection": detection,
        "sweep": sweep,
        "union": union,
        "onset_ref_mean": {
            sid: _f(float(onset_ref[sid].mean()), 2) for sid in onset_ref
        },
        "nominal_tracking": nominal_tracking,
        "determinism": det_summary,
        "timings": timings,
    }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--n-cal", type=int, default=N_CAL)
    ap.add_argument("--n-test", type=int, default=N_TEST)
    ap.add_argument("--n-fault", type=int, default=N_FAULT)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    wait = None
    seeds = {}
    sc = args.seed if args.seed is not None else SEED_CAL
    seeds = {"seed_cal": sc, "seed_test": sc + 1, "seed_fault": sc + 100}
    res = run(n_cal=args.n_cal, n_test=args.n_test, n_fault=args.n_fault, **seeds)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    print(
        f"[env] {res['env']['platform']} · CPython {res['env']['python']} · numpy {res['env']['numpy']}"
    )
    print(
        f"[samples] cal {res['samples']['n_cal']} · test {res['samples']['n_test']} · fault {res['samples']['n_fault']}/시나리오 · total {res['samples']['episodes_total']}"
    )
    print(f"[tracking] {res['nominal_tracking']}")
    print(f"[determinism] {res['determinism']}")
    print("\n[whiteners]")
    for H in HORIZONS:
        w = res["whiteners"][str(H)]
        print(
            f"  H={H}: sd={[round(x, 5) for x in w['sd']]} cond={w['cond']:.1f} eig=[{w['eig_min']:.2e}, {w['eig_max']:.2e}]"
        )
    print("\n[nominal ref d²]")
    for H in HORIZONS:
        n = res["nominal_ref"][str(H)]
        print(
            f"  H={H}: mean={n['d2_mean']:.3f} sd={n['d2_sd']:.3f} tail={n['d2_tail_frac']:.3f}% diag_mean={n['diag_mean']:.1f}"
        )
    print("\n[nominal test FPR @budget 1%]")
    for H in HORIZONS:
        row = res["nominal_fpr"][str(H)]
        print(
            f"  H={H}: "
            + " · ".join(
                f"{k} {row[k]['fpr_pct']:.2f}% (thr {row[k]['threshold']:.1f})"
                for k in DETECTORS
            )
        )
    print("\n[dist summary: d2_mean / tail% / |z| per component (px,py,vx,vy,c)]")
    for sid in SCENARIO_IDS:
        d = res["dist_summary"][sid]
        for H in ("1", "8"):
            print(
                f"  {sid:13s} H={H}: d2={d[H]['d2_mean']:8.2f} tail={d[H]['d2_tail_pct']:6.2f}% diag={d[H]['diag_mean']:8.1f} abs_z={d[H]['abs_z_mean']}"
            )
    print("\n[snr mean d2 after onset]")
    for H in HORIZONS:
        print(
            f"  H={H}: "
            + " ".join(
                f"{k.split('_')[0]}={v:.1f}"
                for k, v in res["snr_mean_d2"][str(H)].items()
            )
        )
    print("\n[detection @FPR 1% — det% / delay ticks (censored) / pre-alarm%]")
    for sid in res["detection"]:
        print(f"  {sid}:")
        for H in HORIZONS:
            row = res["detection"][sid][str(H)]
            print(
                f"    H={H}: "
                + " · ".join(
                    f"{k} {row[k]['det_rate_pct']:5.1f}%/{row[k]['delay_mean_ticks']:5.1f}/{row[k]['pre_alarm_pct']:.2f}"
                    for k in DETECTORS
                )
            )
    print("\n[sweep CHI2 det% / delay]")
    for H in ("1", "4", "8"):
        for budget in ("0.005", "0.010", "0.020", "0.050", "0.100"):
            row = res["sweep"][H]["CHI2"][budget]
            print(
                f"  H={H} budget={budget}: nomFPR={row['nom_fpr_pct']:.2f}% "
                + " · ".join(
                    f"{k.split('_')[0]} {v['det_pct']:.0f}%/{v['delay_ticks']:.1f}"
                    for k, v in row["scenarios"].items()
                )
            )
    print("\n[union]")
    for k, u in res["union"].items():
        print(
            f"  {k}: nominal union FPR={u['nominal_union_fpr_pct']:.2f}% · "
            + " · ".join(
                f"{s.split('_')[0]} {v['det_pct']:.0f}%/{v['delay_ticks']:.1f}"
                for s, v in u["scenarios"].items()
            )
        )
    print(f"\n[timings] {res['timings']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
