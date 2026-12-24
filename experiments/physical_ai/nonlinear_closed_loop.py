"""비선형(백래시·히스테리시스 마찰) · 부분 관측에서의 SysID + 보정 DR + 17편 안전 감시 닫힌 루프 (로봇 QA #19).

18편은 1축 서보를 선형( g·u − β·v − μ·tanh(v/V0) )으로 보고 위치 궤적으로 (g, β, μ) 를 맞췄다.
19편은 그 선형 모델이 설명하지 못하는 두 가지를 실기에 올린다.

  1. **비선형 모델** — 구동축(q)은 LuGre·Stribeck 마찰(σ0·z + σ1·ż + σ2·v, 히스테리시스),
     부하축(x)은 기어 유격(백래시) 연산자 x = play(q, gap) 를 거친다.
     파라미터 6개: θ = (g, β, μc, μs, vs, gap). 잡음 σ 3 mm 위치만, 2틱(40 ms) 지연으로 관측한다.

  2. **부분 관측 SysID** —
       · 배치: 선형(18편 모델) vs 비선형(출력오차 가우스-뉴턴), 정수 지연 0~4틱 격자 탐색,
         파라미터 회복률·CI95 커버리지·검증 궤적 롤아웃 오차.
       · 온라인: 상태 [q, v, z, x_{t-1}, x_{t-2}] + 파라미터 6개 = 11상태 EKF · UKF (지연 측정).

  3. **보정 DR 제어기** — 비선형 SysID 사후분포로 도메인 랜덤화 범위를 캘리브레이션해
     CEM 으로 0 → 0.5 m 이동 제어기를 학습한다. 실기 배포 변화: 마찰 0.65~1.35× ·
     페이로드 1.0~2.2× · 지연 0~4틱 · 유격 마모 0.8~1.6× (19편에서 새로 추가).

  4. **17편 안전 감시와 닫힌 루프 검증** — 17편의 결정론적 안전 감시(속도 엔벨로프 리미터 ·
     정지경계 가드 · 워치독 폴백 · 인증 저크 한도)를 비선형·부분 관측 폐루프에 얹고,
     명령 글리치(0.4 %)와 측정 스톨(150~650 ms)을 주입해 불변식 위반이 막히는지 잰다.

실행:
    python3 experiments/physical_ai/nonlinear_closed_loop.py --json reports/physical-ai-day19/run.json
    python3 experiments/physical_ai/gate19.py --json reports/physical-ai-day19/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import bottlenecks as B
    from experiments.physical_ai import sysid_active as S
except ImportError:  # 워크스페이스 단독 실행 때
    _REPO = Path(__file__).resolve().parents[2]
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from experiments.physical_ai import bottlenecks as B  # type: ignore
    from experiments.physical_ai import sysid_active as S  # type: ignore

# ═══════════════════════════════════════════════════════════════════════════
# A. 비선형 벤치 모델 — 구동축 LuGre 마찰 + 부하축 백래시
# ═══════════════════════════════════════════════════════════════════════════

DT = S.DT  # 0.02 s (50 Hz) — 18편과 같은 틱
N_BENCH = S.N_BENCH  # 300틱 = 6 s
X_SIGMA = S.X_SIGMA  # 위치 측정 잡음 3 mm
V0 = S.V0  # 18편 쿨롱 마찰 무릎 속도(선형 모델용)
DELAY_TRUE = 2  # 측정 지연 2틱 = 40 ms
DELAY_GRID = (0, 1, 2, 3, 4)

# 비선형 실기 — 선형부 (g, β) 는 18편 실기값과 같게 두고 마찰·유격을 올렸다
G_TRUE = 1.80
B_TRUE = 0.90
MU_C_TRUE = 0.26  # 쿨롱 마찰 (m/s²)
MU_S_TRUE = 0.46  # 정지 마찰 (m/s²) — Stribeck 봉우리
VS_TRUE = 0.06  # Stribeck 속도 (m/s)
GAP_TRUE = 0.008  # 백래시 반유격 (m) → 총 유격 16 mm
# LuGre 브리슬 상수는 알려진 값으로 고정한다 (식별 대상 아님)
SIGMA0 = 120.0  # 브리슬 강성 (1/s²)
SIGMA1 = 0.60  # 브리슬 댐핑 (s/m)
SIGMA2 = 0.02  # 점성 마찰 (1/s)

THETA_NL_TRUE = (G_TRUE, B_TRUE, MU_C_TRUE, MU_S_TRUE, VS_TRUE, GAP_TRUE)
THETA_NL_NOMINAL = (S.THETA_SIM[0], S.THETA_SIM[1], S.THETA_SIM[2], 0.30, 0.05, 0.004)
NL_PARAM_NAMES = ("g", "beta", "mu_c", "mu_s", "v_s", "gap")
THETA_LIN_TRUE = S.THETA_TRUE  # 18편 실기 선형 (1.8, 0.9, 0.35)
THETA_LIN_NOMINAL = S.THETA_SIM  # 18편 시뮬레이터 노미널 (2.25, 0.60, 0.18)

NL_BOUNDS_LO = (0.05, 0.01, 0.01, 0.01, 0.005, 1e-4)
NL_BOUNDS_HI = (10.0, 10.0, 5.0, 5.0, 2.0, 0.05)
LIN_BOUNDS_LO = (0.05, 0.01, 0.01)
LIN_BOUNDS_HI = (10.0, 10.0, 5.0)


def _lugre_step(
    v: float, z: float, h: float, muc: float, mus: float, vs: float
) -> tuple[float, float]:
    """LuGre 브리슬 변위 z 의 한 스텝 (지수 해 — 강성 σ0 가 커도 안정)."""
    if abs(v) < 1e-12:
        return z, 0.0
    gf = muc + (mus - muc) * math.exp(-((v / vs) ** 2))
    z_ss = gf / SIGMA0 * (1.0 if v > 0 else -1.0)
    a = SIGMA0 * abs(v) / gf
    zn = z_ss + (z - z_ss) * math.exp(-a * h)
    return zn, (zn - z) / h


def simulate_nl(
    u: Sequence[float], theta: Sequence[float], sub: int = 2, x0: float = 0.0
) -> dict[str, list[float]]:
    """비선형 1축 서보: 구동축(q) LuGre 마찰 → 부하축(x) 백래시 play 연산자.

    반환 길이 len(u)+1. x[0] = x0 (백래시 접촉 상태면 q0 = x0 + gap 쪽에서 출발).
    """
    g, b, muc, mus, vs, gap = theta
    q = x0
    v = 0.0
    z = 0.0
    x = x0
    h = DT / sub
    Q = [q]
    V = [v]
    Z = [z]
    X = [x]
    F = [0.0]
    for ut in u:
        for _ in range(sub):
            zn, zd = _lugre_step(v, z, h, muc, mus, vs)
            f = SIGMA0 * z + SIGMA1 * zd + SIGMA2 * v
            a = g * ut - b * v - f
            v += h * a
            z = zn
        q += DT * v
        d = q - x
        if d > gap:
            x = q - gap
        elif d < -gap:
            x = q + gap
        Q.append(q)
        V.append(v)
        Z.append(z)
        X.append(x)
        F.append(SIGMA0 * z + SIGMA2 * v)
    return {"q": Q, "v": V, "z": Z, "x": X, "F": F}


def simulate_lin(u: Sequence[float], theta: Sequence[float]) -> list[float]:
    """18편 선형 모델 그대로 — 부하축 위치 x (백래시·히스테리시스 없음)."""
    return S.simulate(u, theta)


def design_bench(n: int = N_BENCH) -> list[float]:
    """벤치 자극 — 정지→느린 램프(브레이크어웨이) → 왕복 반전(유격) → 고속 스텝 → 저속 반전."""
    out: list[float] = []
    for t in range(n):
        tt = t * DT
        if tt < 0.2:
            u = 0.0
        elif tt < 0.9:
            u = 0.10 + 0.40 * (tt - 0.2) / 0.7  # 느린 램프 0.10→0.50: 정지마찰 봉우리
        elif tt < 1.3:
            u = 0.50
        elif tt < 1.9:
            u = -0.45
        elif tt < 2.5:
            u = 0.90
        elif tt < 3.1:
            u = -0.90
        elif tt < 3.6:
            u = 0.50
        elif tt < 4.0:
            u = -0.30
        elif tt < 4.4:
            u = 0.30
        elif tt < 5.2:
            k = int((tt - 4.4) / 0.08)
            u = 0.45 if k % 2 == 0 else -0.45
        else:
            u = 0.30
        out.append(max(-1.0, min(1.0, u)))
    return out


def design_val(n: int = N_BENCH) -> list[float]:
    """검증 궤적 — 식별 자극과 다른 모양 (느린 사인 + 스텝)."""
    out: list[float] = []
    for t in range(n):
        tt = t * DT
        u = 0.5 * math.sin(2 * math.pi * 0.35 * tt)
        if 2.0 <= tt < 2.6:
            u = 0.7
        if 3.2 <= tt < 3.8:
            u = -0.7
        if 4.4 <= tt < 4.8:
            u = 0.3
        out.append(max(-1.0, min(1.0, u)))
    return out


def observe(
    x: Sequence[float],
    delay: int = DELAY_TRUE,
    rng: random.Random | None = None,
    sigma: float = X_SIGMA,
    n: int = N_BENCH,
) -> list[float | None]:
    """부분 관측 — 부하 위치만, delay 틱 늦게, σ 3 mm 잡음으로."""
    r = rng or random.Random(0)
    y: list[float | None] = [None] * (n + 1)
    for t in range(delay, n + 1):
        y[t] = x[t - delay] + r.gauss(0.0, sigma)
    return y


# ═══════════════════════════════════════════════════════════════════════════
# B. SysID — 배치(선형 vs 비선형) + 온라인 EKF · UKF
# ═══════════════════════════════════════════════════════════════════════════


def _residual(
    model,
    theta: Sequence[float],
    u: Sequence[float],
    y: Sequence[float | None],
    delay: int,
) -> np.ndarray:
    x = model(u, theta)
    return np.array(
        [x[t - delay] - y[t] for t in range(delay, len(y)) if y[t] is not None]
    )


def fit_output_error(
    model,
    theta0: Sequence[float],
    u: Sequence[float],
    y: Sequence[float | None],
    delay: int,
    bounds: tuple[Sequence[float], Sequence[float]],
    iters: int = 40,
    damp: float = 1e-3,
) -> tuple[list[float], float]:
    """출력오차 가우스-뉴턴(르벤버그 감쇠) — 유한차분 야코비안, 박스 경계."""
    lo, hi = bounds
    th = [float(v) for v in theta0]
    n = len(th)

    def resid(v: list[float]) -> np.ndarray:
        return _residual(model, v, u, y, delay)

    r = resid(th)
    cost = float(r @ r)
    lam = damp
    for _ in range(iters):
        J = np.zeros((len(r), n))
        for k in range(n):
            h = max(1e-5, abs(th[k]) * 1e-3)
            th2 = th[:]
            th2[k] += h
            J[:, k] = (resid(th2) - r) / h
        A = J.T @ J
        try:
            step = np.linalg.solve(
                A + lam * np.diag([A[i, i] + 1e-12 for i in range(n)]), -J.T @ r
            )
        except np.linalg.LinAlgError:
            break
        cand = [min(hi[i], max(lo[i], th[i] + float(step[i]))) for i in range(n)]
        rc = resid(cand)
        cc = float(rc @ rc)
        if cc < cost:
            prev = cost
            th, r, cost = cand, rc, cc
            lam = max(lam * 0.5, 1e-8)
            if prev - cc < 1e-13:
                break
        else:
            lam *= 4.0
            if lam > 1e14:
                break
    return th, cost


def fit_with_delay(
    model,
    theta0: Sequence[float],
    u: Sequence[float],
    y: Sequence[float | None],
    bounds: tuple[Sequence[float], Sequence[float]],
) -> dict[str, Any]:
    """정수 지연 0~4틱을 격자 탐색 — 지연을 모르는 상태에서 모델과 함께 찾는다."""
    grid = []
    best: tuple[float, int, list[float]] | None = None
    for d in DELAY_GRID:
        th, cost = fit_output_error(model, theta0, u, y, d, bounds)
        rms_mm = 1000.0 * math.sqrt(cost / (N_BENCH + 1 - d))
        grid.append({"delay": d, "rms_mm": round(rms_mm, 3)})
        if best is None or cost < best[0]:
            best = (cost, d, th)
    assert best is not None
    cost, d, th = best
    return {
        "delay": d,
        "theta": [round(v, 6) for v in th],
        "rms_mm": round(1000.0 * math.sqrt(cost / (N_BENCH + 1 - d)), 3),
        "grid": grid,
    }


def param_se(
    model,
    theta: Sequence[float],
    u: Sequence[float],
    y: Sequence[float | None],
    delay: int,
    cost: float,
) -> list[float]:
    """출력오차 공분산 σ̂² (JᵀJ)⁻¹ 의 표준오차."""
    n = len(theta)
    r = _residual(model, theta, u, y, delay)
    J = np.zeros((len(r), n))
    for k in range(n):
        h = max(1e-5, abs(theta[k]) * 1e-3)
        th2 = list(theta)
        th2[k] += h
        J[:, k] = (_residual(model, th2, u, y, delay) - r) / h
    s2 = cost / max(1, len(r) - n)
    cov = np.linalg.inv(J.T @ J + 1e-12 * np.eye(n)) * s2
    return [float(math.sqrt(max(0.0, cov[k, k]))) for k in range(n)]


def rollout_rms_mm(
    model,
    theta: Sequence[float],
    u: Sequence[float],
    x_true: Sequence[float],
    skip: int = DELAY_TRUE,
) -> float:
    x = model(u, theta)
    d = [x[k] - x_true[k] for k in range(skip, len(x_true))]
    return 1000.0 * math.sqrt(sum(v * v for v in d) / len(d))


def hysteresis_metrics(theta: Sequence[float] = THETA_NL_TRUE) -> dict[str, Any]:
    """히스테리시스 루프와 백래시 유실 운동·브레이크어웨이 마찰 봉우리."""
    g, b, muc, mus, vs, gap = theta
    # 1) 마찰–속도 히스테리시스: 느린 사인(0.3 Hz, 진폭 0.5) 한 주기에서 F–v 루프 면적 ∮F·dv
    n = 120
    u = [0.5 * math.sin(2 * math.pi * 0.3 * t * DT) for t in range(n)]
    sim = simulate_nl(u, theta)
    v, f = sim["v"], sim["F"]
    loop_area = sum(f[i] * (v[i] - v[i - 1]) for i in range(1, n))
    # 같은 속도(0.04~0.12 m/s)에서 가속(−상승)과 감속(하강) 방향 마찰력 차이
    up = [
        f[i]
        for i in range(2, n)
        if 0.04 <= abs(v[i]) <= 0.12 and abs(v[i]) > abs(v[i - 1])
    ]
    dn = [
        f[i]
        for i in range(2, n)
        if 0.04 <= abs(v[i]) <= 0.12 and abs(v[i]) < abs(v[i - 1])
    ]
    loop_span = (statistics.mean(up) - statistics.mean(dn)) if up and dn else 0.0
    # 2) 백래시 유실 운동: +0.5 → 정지 → −0.5 반전에서 구동축 최고점 이후 부하가 움직일 때까지
    u2 = [0.5] * 40 + [0.0] * 20 + [-0.5] * 40
    sim2 = simulate_nl(u2, theta)
    q2, x2, v2 = sim2["q"], sim2["x"], sim2["v"]
    # 반전 시점(틱 60) 이후 구동축이 멈췄다가 되돌아가기 시작하는 순간의 q — 거기서부터
    # 부하가 따라 움직일 때까지 구동축이 넘긴 거리 = 유격(2·gap)
    t_rev = next(i for i in range(61, len(q2)) if v2[i] <= 0.0)
    x_rev = x2[t_rev]
    t_move = next(i for i in range(t_rev, len(q2)) if x2[i] < x_rev - 1e-9)
    lost = q2[t_rev] - q2[t_move]
    # 3) 브레이크어웨이 봉우리: 느린 램프(0.10→0.50, 0.7 s)에서 최대 마찰력
    n3 = 45
    u3 = [0.10 + 0.40 * t / n3 for t in range(n3)]
    sim3 = simulate_nl(u3, theta)
    f_peak = max(sim3["F"])
    moved = next((q3 for q3, x3 in zip(sim3["q"], sim3["x"]) if x3 > 1e-9), None)
    return {
        "friction_loop_area": round(loop_area, 5),
        "friction_loop_span": round(loop_span, 4),
        "lost_motion_mm": round(1000.0 * lost, 3),
        "breakaway_peak": round(f_peak, 4),
        "mu_s": round(mus, 3),
        "play_2gap_mm": round(2000.0 * gap, 2),
        "ramp_move_m": round(moved, 4) if moved is not None else None,
    }


def run_sysid(seeds: int = 30) -> dict[str, Any]:
    """선형(18편) vs 비선형(19편) 출력오차 SysID — 지연 격자 탐색·회복률·커버리지·롤아웃."""
    u = design_bench()
    u_val = design_val()
    x_val_true = simulate_nl(u_val, THETA_NL_TRUE)["x"]

    lin_errs: list[list[float]] = []  # per-param rel err linear
    nl_errs: list[list[float]] = []
    lin_rms: list[float] = []
    nl_rms: list[float] = []
    lin_delays: list[int] = []
    nl_delays: list[int] = []
    lin_roll: list[float] = []
    nl_roll: list[float] = []
    nl_cov: list[bool] = []
    lin_cov: list[bool] = []
    post_lin: dict[str, Any] = {}
    post_nl: dict[str, Any] = {}

    for s in range(seeds):
        rng = random.Random(1000 + s)
        x_true = simulate_nl(u, THETA_NL_TRUE)["x"]
        y = observe(x_true, DELAY_TRUE, rng)
        fl = fit_with_delay(
            simulate_lin, THETA_LIN_NOMINAL, u, y, (LIN_BOUNDS_LO, LIN_BOUNDS_HI)
        )
        fn = fit_with_delay(
            lambda uu, th: simulate_nl(uu, th)["x"],
            THETA_NL_NOMINAL,
            u,
            y,
            (NL_BOUNDS_LO, NL_BOUNDS_HI),
        )
        lin_delays.append(fl["delay"])
        nl_delays.append(fn["delay"])
        lin_rms.append(fl["rms_mm"])
        nl_rms.append(fn["rms_mm"])
        th_l = fl["theta"]
        th_n = fn["theta"]
        lin_errs.append(
            [abs(th_l[k] - THETA_LIN_TRUE[k]) / THETA_LIN_TRUE[k] for k in range(3)]
        )
        nl_errs.append(
            [abs(th_n[k] - THETA_NL_TRUE[k]) / THETA_NL_TRUE[k] for k in range(6)]
        )
        lin_roll.append(rollout_rms_mm(simulate_lin, th_l, u_val, x_val_true))
        nl_roll.append(
            rollout_rms_mm(
                lambda uu, th: simulate_nl(uu, th)["x"], th_n, u_val, x_val_true
            )
        )

        # CI95 커버리지 (야코비안 공분산) — 시드마다
        se_l = param_se(
            simulate_lin,
            th_l,
            u,
            y,
            fl["delay"],
            sum(v * v for v in _residual(simulate_lin, th_l, u, y, fl["delay"])),
        )
        lin_cov.append(
            all(abs(th_l[k] - THETA_LIN_TRUE[k]) <= 1.96 * se_l[k] for k in range(3))
        )
        se_n = param_se(
            lambda uu, th: simulate_nl(uu, th)["x"],
            th_n,
            u,
            y,
            fn["delay"],
            sum(
                v * v
                for v in _residual(
                    lambda uu, th: simulate_nl(uu, th)["x"], th_n, u, y, fn["delay"]
                )
            ),
        )
        nl_cov.append(
            all(abs(th_n[k] - THETA_NL_TRUE[k]) <= 1.96 * se_n[k] for k in range(6))
        )
        if s == 0:
            post_lin = {
                "theta_hat": th_l,
                "sd": [round(v, 6) for v in se_l],
                "delay": fl["delay"],
                "rms_mm": fl["rms_mm"],
            }
            post_nl = {
                "theta_hat": th_n,
                "sd": [round(v, 6) for v in se_n],
                "delay": fn["delay"],
                "rms_mm": fn["rms_mm"],
            }

    def med_rel(errs: list[list[float]]) -> list[float]:
        return [
            round(100.0 * statistics.median(e[k] for e in errs), 3)
            for k in range(len(errs[0]))
        ]

    def rms_rel(errs: list[list[float]]) -> float:
        tot = statistics.mean(math.sqrt(sum(x * x for x in e) / len(e)) for e in errs)
        return round(100.0 * tot, 3)

    return {
        "seeds": seeds,
        "bench_design": "bench (3 반전 + 저속 구간 + ±0.55 스텝열)",
        "observation": {
            "position_only": True,
            "sigma_mm": 1000 * X_SIGMA,
            "delay_ticks": DELAY_TRUE,
            "delay_ms": 1000 * DELAY_TRUE * DT,
        },
        "linear": {
            "delay_picks": {str(d): lin_delays.count(d) for d in DELAY_GRID},
            "delay_median": int(statistics.median(lin_delays)),
            "fit_rms_mm_median": round(statistics.median(lin_rms), 3),
            "val_rollout_rms_mm_median": round(statistics.median(lin_roll), 2),
            "param_median_rel_pct": med_rel(lin_errs),
            "rms_rel_err_pct": rms_rel(lin_errs),
            "ci95_coverage_pct": round(100.0 * sum(lin_cov) / seeds, 1),
        },
        "nonlinear": {
            "delay_picks": {str(d): nl_delays.count(d) for d in DELAY_GRID},
            "delay_median": int(statistics.median(nl_delays)),
            "fit_rms_mm_median": round(statistics.median(nl_rms), 3),
            "val_rollout_rms_mm_median": round(statistics.median(nl_roll), 3),
            "param_median_rel_pct": med_rel(nl_errs),
            "rms_rel_err_pct": rms_rel(nl_errs),
            "ci95_coverage_pct": round(100.0 * sum(nl_cov) / seeds, 1),
        },
        "param_names_nl": list(NL_PARAM_NAMES),
        "posterior_linear": post_lin,
        "posterior_nonlinear": post_nl,
        "hysteresis": hysteresis_metrics(),
    }


# ── 온라인 EKF · UKF — 지연된 위치 측정에서 상태 5 + 파라미터 6 = 11상태 ──
# 상태 s = [q, v, z, x_{t-1}, x_{t-2}, g, β, μc, μs, vs, gap]
# 전이: 구동축 (q, v, z) 전진 → x_t = play(q_t, x_{t-1}, gap) → 상태 이동.
# 측정: y_t = x_{t-2} = s[4] (+ σ 3 mm).
NF = 11
Q_DIAG = np.array(
    [1e-12, 0.004**2, 1e-4**2, 0.0, 0.0, 1e-6, 1e-6, 1e-6, 1e-6, 1e-7, 1e-9]
)
P0_DIAG = np.array(
    [
        1e-12,
        1e-4,
        1e-6,
        1e-12,
        1e-12,
        0.45**2,
        0.15**2,
        0.05**2,
        0.40**2,
        0.02**2,
        0.002**2,
    ]
)
R_MEAS = X_SIGMA**2


def _f_state(s: np.ndarray, u: float) -> np.ndarray:
    """틱 t 상태 [q_t, v_t, z_t, x_{t-1}, x_{t-2}, θ] → 틱 t+1 상태.

    부하 위치 x_t = play(q_t, x_{t-1}) 를 먼저 내고(현재 q_t 기준), 그다음 구동축을 전진시킨다.
    그러면 새 상태의 x2 칸(s[4]) = x_{(t+1)-2} 로 지연 2틱 측정과 정확히 맞는다.
    """
    q, v, z, x1, x2, g, b, muc, mus, vs, gap = (float(x) for x in s)
    gapp = max(1e-5, gap)
    d = q - x1
    if d > gapp:
        xn = q - gapp
    elif d < -gapp:
        xn = q + gapp
    else:
        xn = x1
    h = DT / 2.0
    for _ in range(2):
        zn, zd = _lugre_step(v, z, h, max(1e-4, muc), max(1e-3, mus), max(vs, 1e-3))
        f = SIGMA0 * z + SIGMA1 * zd + SIGMA2 * v
        v += h * (g * u - b * v - f)
        z = zn
    q2 = q + DT * v
    out = s.copy()
    out[0], out[1], out[2], out[3], out[4] = q2, v, z, xn, x1
    return out


def _init_state() -> np.ndarray:
    return np.array([0.0, 0.0, 0.0, 0.0, 0.0, *THETA_NL_NOMINAL], dtype=float)


def ekf_identify(u: Sequence[float], y: Sequence[float | None]) -> np.ndarray:
    """지연 측정 EKF — 상태 11, 전이 야코비안 유한차분, 측정 H = e4."""
    s = _init_state()
    P = np.diag(P0_DIAG)
    Q = np.diag(Q_DIAG)
    H = np.zeros(NF)
    H[4] = 1.0
    hist = np.zeros((len(u) + 1, NF))
    hist[0] = s
    eps_vec = np.array(
        [1e-5, 1e-4, 1e-6, 1e-6, 1e-6, 1e-4, 1e-4, 1e-5, 1e-5, 1e-5, 1e-6]
    )
    for t in range(1, len(u) + 1):
        ut = u[t - 1]
        # 예측 + 야코비안
        s_pred = _f_state(s, ut)
        F = np.zeros((NF, NF))
        for k in range(NF):
            sp = s.copy()
            sp[k] += eps_vec[k]
            F[:, k] = (_f_state(sp, ut) - s_pred) / eps_vec[k]
        P_pred = F @ P @ F.T + Q
        # 측정 (지연 2틱 — y_t 는 x_{t-2})
        yt = y[t] if t < len(y) else None
        if yt is not None:
            innov = yt - s_pred[4]
            S_inn = float(H @ P_pred @ H.T) + R_MEAS
            K = P_pred @ H / S_inn
            s = s_pred + K * innov
            P = (np.eye(NF) - np.outer(K, H)) @ P_pred
        else:
            s = s_pred
            P = P_pred
        hist[t] = s
    return hist


def _ukf_sigma_points(
    m: np.ndarray,
    P: np.ndarray,
    alpha: float = 0.3,
    beta: float = 2.0,
    kappa: float = 0.0,
):
    n = len(m)
    lam = alpha**2 * (n + kappa) - n
    P = P + 1e-12 * np.eye(n)
    try:
        L = np.linalg.cholesky((n + lam) * P)
    except np.linalg.LinAlgError:
        L = np.linalg.cholesky((n + lam) * (P + 1e-9 * np.eye(n)))
    pts = [m]
    for k in range(n):
        pts.append(m + L[:, k])
        pts.append(m - L[:, k])
    wm = np.full(2 * n + 1, 1.0 / (2.0 * (n + lam)))
    wc = wm.copy()
    wm[0] = lam / (n + lam)
    wc[0] = lam / (n + lam) + (1.0 - alpha**2 + beta)
    return pts, wm, wc


def ukf_identify(u: Sequence[float], y: Sequence[float | None]) -> np.ndarray:
    """지연 측정 UKF — 같은 11상태, 무향 변환으로 비선형(play·LuGre)을 통과시킨다."""
    s = _init_state()
    P = np.diag(P0_DIAG)
    Q = np.diag(Q_DIAG)
    n = NF
    hist = np.zeros((len(u) + 1, NF))
    hist[0] = s
    for t in range(1, len(u) + 1):
        ut = u[t - 1]
        pts, wm, wc = _ukf_sigma_points(s, P)
        prop = np.array([_f_state(p, ut) for p in pts])
        s_pred = np.sum(wm[:, None] * prop, axis=0)
        d = prop - s_pred
        P_pred = (d.T * wc) @ d + Q
        yt = y[t] if t < len(y) else None
        if yt is not None:
            # 측정 h(s) = s[4] — 선형이라 σ점 그대로
            y_mean = float(s_pred[4])
            dy = prop[:, 4] - y_mean
            S_inn = float(np.sum(wc * dy * dy)) + R_MEAS
            Pxy = (d.T * wc) @ dy
            K = Pxy / S_inn
            s = s_pred + K * (yt - y_mean)
            P = P_pred - np.outer(K, K) * S_inn
        else:
            s = s_pred
            P = P_pred
        hist[t] = s
    return hist


def run_online(seeds: int = 30) -> dict[str, Any]:
    """온라인 EKF·UKF — 같은 지연 관측 300틱에서 파라미터 오차 수렴."""
    u = design_bench()
    x_true = simulate_nl(u, THETA_NL_TRUE)["x"]
    checkpoints = (60, 120, 180, 300)
    err_ekf: dict[int, list[float]] = {c: [] for c in checkpoints}
    err_ukf: dict[int, list[float]] = {c: [] for c in checkpoints}
    par_ekf300: list[list[float]] = [[] for _ in range(6)]
    par_ukf300: list[list[float]] = [[] for _ in range(6)]
    pos_ekf: list[float] = []
    pos_ukf: list[float] = []
    for s in range(seeds):
        rng = random.Random(1000 + s)
        y = observe(x_true, DELAY_TRUE, rng)
        for name, fn, errs, par300, pos in (
            ("ekf", ekf_identify, err_ekf, par_ekf300, pos_ekf),
            ("ukf", ukf_identify, err_ukf, par_ukf300, pos_ukf),
        ):
            hist = fn(u, y)
            for cp in checkpoints:
                est = hist[cp][5:]
                rel = [
                    abs(float(est[k]) - THETA_NL_TRUE[k]) / THETA_NL_TRUE[k]
                    for k in range(6)
                ]
                errs[cp].append(math.sqrt(sum(r * r for r in rel) / 6.0))
                if cp == 300:
                    for k in range(6):
                        par300[k].append(rel[k])
            # 위치 추정 RMSE (틱 10~300, x_{t-2} = hist[t][4])
            se = [hist[t][4] - x_true[t - 2] for t in range(10, 301)]
            pos.append(1000.0 * math.sqrt(sum(v * v for v in se) / len(se)))
    return {
        "seeds": seeds,
        "checkpoints": list(checkpoints),
        "ekf": {
            "rms_rel_err_pct_at": {
                str(c): round(100.0 * statistics.mean(err_ekf[c]), 2)
                for c in checkpoints
            },
            "param_median_rel_pct_at_300": [
                round(100.0 * statistics.median(v), 2) for v in par_ekf300
            ],
            "pos_rmse_mm": round(statistics.median(pos_ekf), 3),
        },
        "ukf": {
            "rms_rel_err_pct_at": {
                str(c): round(100.0 * statistics.mean(err_ukf[c]), 2)
                for c in checkpoints
            },
            "param_median_rel_pct_at_300": [
                round(100.0 * statistics.median(v), 2) for v in par_ukf300
            ],
            "pos_rmse_mm": round(statistics.median(pos_ukf), 3),
        },
    }


# ═══════════════════════════════════════════════════════════════════════════
# C. 폐루프 이동 과제 — 비선형 실기 + 부분 관측 제어기, 보정 도메인 랜덤화
# ═══════════════════════════════════════════════════════════════════════════

T_TICKS = 150  # 3.0 s 데드라인 (50 Hz)
TARGET = 0.5
TOL = 0.005  # ±5 mm
OVERSHOOT = 0.015  # +15 mm 초과 = 오버슈트
SETTLE_TICKS = 10  # 0.2 s 연속 정착
FRICTION_RANGE = (0.65, 1.35)
MASS_RANGE = (1.0, 2.2)
DELAY_MAX = 4  # 제어 지연 0~4틱 (0~80 ms)
WEAR_RANGE = (0.8, 1.6)  # 백래시 유격 마모 0.8~1.6× (19편 추가)
DEPLOY_N = 200
DR_SEEDS_TRAIN = 16
CEM_GENS = 26
CEM_POP = 40
CEM_ELITE = 8

OBS_ALPHA = 0.60  # 알파-베타 관측기 (부분 관측 폐루프용 속도 추정)
OBS_BETA = 0.35
FF_PHI = 0.004  # 마찰 피드포워드 경계층 ±4 mm — 정책 4번째 파라미터 ff 와 짝


def _task_outcome(x_end: float, max_x: float, settled_at: int | None) -> str:
    overshoot = max_x > TARGET + OVERSHOOT
    if settled_at is not None and not overshoot:
        return "success"
    if overshoot:
        return "overshoot"
    if x_end < TARGET - TOL:
        return "undershoot"
    return "timeout"


def run_task_nl(
    policy: Sequence[float],
    theta: Sequence[float],
    mass: float = 1.0,
    delay: int = 0,
    seed: int = 0,
    noise: bool = True,
) -> dict[str, Any]:
    """비선형 실기 0 → 0.5 m — 2틱 지연·3 mm 잡음 위치만 보고 알파-베타 관측기로 PID+마찰 FF."""
    kp, kd, ki, ff = policy
    g, b, muc, mus, vs, gap = theta
    rng = random.Random(seed)
    q = v = z = x = 0.0
    ubuf = [0.0] * (delay + 1)
    xh = vh = 0.0
    integ = 0.0
    settle = 0
    settled_at: int | None = None
    max_x = 0.0
    xhist = [0.0]
    h = DT / 2.0
    for t in range(T_TICKS):
        y = (xhist[t - 2] if t >= 2 else 0.0) + (
            rng.gauss(0.0, X_SIGMA) if noise else 0.0
        )
        xh += vh * DT
        innov = y - xh
        xh += OBS_ALPHA * innov
        vh += OBS_BETA * innov / DT
        e = TARGET - (xh + vh * DELAY_TRUE * DT)  # 2틱 지연 보상
        u = max(
            -1.0, min(1.0, kp * e - kd * vh + ki * integ + ff * math.tanh(e / FF_PHI))
        )
        integ = max(-0.3, min(0.3, integ + e * DT))
        ubuf.append(u)
        u_act = ubuf.pop(0)
        for _ in range(2):
            zn, zd = _lugre_step(v, z, h, muc, mus, vs)
            f = SIGMA0 * z + SIGMA1 * zd + SIGMA2 * v
            v += h * ((g * u_act - b * v - f) / mass)
            z = zn
        q += DT * v
        d = q - x
        if d > gap:
            x = q - gap
        elif d < -gap:
            x = q + gap
        xhist.append(x)
        max_x = max(max_x, x)
        if abs(TARGET - x) <= TOL:
            settle += 1
            if settle >= SETTLE_TICKS and settled_at is None:
                settled_at = t + 1
        else:
            settle = 0
    return {
        "outcome": _task_outcome(x, max_x, settled_at),
        "max_x": max_x,
        "x_end": x,
        "settled_at": settled_at,
        "time_s": None if settled_at is None else round(settled_at * DT, 3),
    }


def run_task_lin(
    policy: Sequence[float],
    theta: Sequence[float],
    mass: float = 1.0,
    delay: int = 0,
    seed: int = 0,
    noise: bool = True,
) -> dict[str, Any]:
    """18편 선형 모델 위 같은 과제 — 학습 분포 비교용 (백래시·히스테리시스 없음)."""
    kp, kd, ki, ff = policy
    g, b, mu = theta
    rng = random.Random(seed)
    x = v = 0.0
    ubuf = [0.0] * (delay + 1)
    xh = vh = 0.0
    integ = 0.0
    settle = 0
    settled_at: int | None = None
    max_x = 0.0
    xhist = [0.0]
    for t in range(T_TICKS):
        y = (xhist[t - 2] if t >= 2 else 0.0) + (
            rng.gauss(0.0, X_SIGMA) if noise else 0.0
        )
        xh += vh * DT
        innov = y - xh
        xh += OBS_ALPHA * innov
        vh += OBS_BETA * innov / DT
        e = TARGET - (xh + vh * DELAY_TRUE * DT)  # 2틱 지연 보상
        u = max(
            -1.0, min(1.0, kp * e - kd * vh + ki * integ + ff * math.tanh(e / FF_PHI))
        )
        integ = max(-0.3, min(0.3, integ + e * DT))
        ubuf.append(u)
        u_act = ubuf.pop(0)
        a = (g * u_act - b * v - mu * math.tanh(v / V0)) / mass
        v += DT * a
        x += DT * v
        xhist.append(x)
        max_x = max(max_x, x)
        if abs(TARGET - x) <= TOL:
            settle += 1
            if settle >= SETTLE_TICKS and settled_at is None:
                settled_at = t + 1
        else:
            settle = 0
    return {
        "outcome": _task_outcome(x, max_x, settled_at),
        "max_x": max_x,
        "x_end": x,
        "settled_at": settled_at,
        "time_s": None if settled_at is None else round(settled_at * DT, 3),
    }


def deploy_scenario_nl(
    theta: Sequence[float], af: float, ap: float, al: float, aw: float
) -> tuple[float, float, float, float, float, float, float, int]:
    """운용 변화 (af, ap, al, aw) ∈ [0,1]⁴ → (g, β, μc, μs, vs, gap, 질량, 지연틱)."""
    g, b, muc, mus, vs, gap = theta
    fs = FRICTION_RANGE[0] + (FRICTION_RANGE[1] - FRICTION_RANGE[0]) * af
    mass = MASS_RANGE[0] + (MASS_RANGE[1] - MASS_RANGE[0]) * ap
    delay = int(round(DELAY_MAX * al))
    wear = WEAR_RANGE[0] + (WEAR_RANGE[1] - WEAR_RANGE[0]) * aw
    return (g, b, muc * fs, mus * fs, vs, gap * wear, mass, delay)


def deployment_scenarios(n: int = DEPLOY_N, seed: int = 2024) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        sc = deploy_scenario_nl(
            THETA_NL_TRUE, rng.random(), rng.random(), rng.random(), rng.random()
        )
        out.append(
            {
                "id": i,
                "theta": sc[:6],
                "mass": sc[6],
                "delay": sc[7],
                "friction_scale": round(sc[2] / MU_C_TRUE, 3),
                "wear": round(sc[5] / GAP_TRUE, 3),
            }
        )
    return out


def _run_train_scenario(
    policy: Sequence[float], sc: dict[str, Any], seed: int
) -> dict[str, Any]:
    if sc["model"] == "lin":
        return run_task_lin(policy, sc["theta"], sc["mass"], sc["delay"], seed=seed)
    return run_task_nl(policy, sc["theta"], sc["mass"], sc["delay"], seed=seed)


def _score(policy: Sequence[float], scenarios: Sequence[dict[str, Any]]) -> float:
    tot = 0.0
    for i, sc in enumerate(scenarios):
        r = _run_train_scenario(policy, sc, seed=300 + i)
        if r["outcome"] == "success":
            tot += 100.0 - 20.0 * r["time_s"]
        elif r["outcome"] == "overshoot":
            tot += -60.0 - 200.0 * (r["max_x"] - TARGET - OVERSHOOT)
        elif r["outcome"] == "undershoot":
            tot += -50.0 - 50.0 * (TARGET - r["x_end"])
        else:
            tot += -20.0
    return tot / len(scenarios)


def cem_policy(scenarios: Sequence[dict[str, Any]], seed: int = 7) -> list[float]:
    """교차 엔트로피법 — 정책 4개 (kp, kd, ki, ff) 를 시나리오 평균 점수 최대로 탐색."""
    rng = random.Random(seed)
    mean = [6.0, 2.0, 1.0, 0.0]
    sd = [4.0, 1.2, 3.0, 0.25]
    lo = [0.5, 0.05, 0.0, -0.6]
    hi = [25.0, 8.0, 25.0, 0.6]
    best: tuple[float, list[float]] | None = None
    for _ in range(CEM_GENS):
        cands = []
        for _ in range(CEM_POP):
            p = [min(hi[i], max(lo[i], rng.gauss(mean[i], sd[i]))) for i in range(4)]
            cands.append((_score(p, scenarios), p))
        cands.sort(key=lambda z: -z[0])
        el = [p for _, p in cands[:CEM_ELITE]]
        mean = [sum(p[i] for p in el) / len(el) for i in range(4)]
        sd = [max(0.03, statistics.pstdev([p[i] for p in el])) for i in range(4)]
        if best is None or cands[0][0] > best[0]:
            best = (cands[0][0], cands[0][1])
    assert best is not None
    return [round(v, 4) for v in best[1]]


def evaluate_policy_nl(
    policy: Sequence[float], scenarios: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    outs = {"success": 0, "overshoot": 0, "undershoot": 0, "timeout": 0}
    times: list[float] = []
    maxx: list[float] = []
    for i, sc in enumerate(scenarios):
        r = run_task_nl(policy, sc["theta"], sc["mass"], sc["delay"], seed=300 + i)
        outs[r["outcome"]] += 1
        if r["settled_at"] is not None:
            times.append(r["time_s"])
        maxx.append(r["max_x"])
    n = len(scenarios)
    return {
        "success_pct": round(100.0 * outs["success"] / n, 1),
        "outcomes": outs,
        "median_time_s": round(statistics.median(times), 3) if times else None,
        "p90_time_s": round(
            sorted(times)[min(len(times) - 1, int(0.9 * len(times)))], 3
        )
        if times
        else None,
        "worst_x": round(max(maxx), 4),
    }


def _train_scenarios(
    kind: str, post_lin: dict[str, Any], post_nl: dict[str, Any]
) -> list[dict[str, Any]]:
    """조건별 학습 분포 16개 — 4요인(마찰·질량·지연·마모)을 층화(LHS)해 같은 시드에서 뽑는다."""
    rng = random.Random(11)
    n = DR_SEEDS_TRAIN
    cols = []
    for _ in range(4):
        perm = list(range(n))
        rng.shuffle(perm)
        cols.append([(perm[i] + rng.random()) / n for i in range(n)])
    out: list[dict[str, Any]] = []
    for i in range(n):
        af, ap, al, aw = cols[0][i], cols[1][i], cols[2][i], cols[3][i]
        if kind == "no_dr":
            out.append(
                {
                    "model": "lin",
                    "theta": tuple(THETA_LIN_NOMINAL),
                    "mass": 1.0,
                    "delay": 0,
                }
            )
            continue
        fs = FRICTION_RANGE[0] + (FRICTION_RANGE[1] - FRICTION_RANGE[0]) * af
        mass = MASS_RANGE[0] + (MASS_RANGE[1] - MASS_RANGE[0]) * ap
        delay = int(round(DELAY_MAX * al))
        if kind == "dr_sim_15":
            w = 0.15
            th = tuple(
                THETA_LIN_NOMINAL[k]
                * rng.uniform(1 - w, 1 + w)
                * (fs if k == 2 else 1.0)
                for k in range(3)
            )
            out.append({"model": "lin", "theta": th, "mass": mass, "delay": delay})
        elif kind == "dr_sysid_lin":
            th = tuple(
                max(1e-4, rng.gauss(post_lin["theta_hat"][k], post_lin["sd"][k]))
                * (fs if k == 2 else 1.0)
                for k in range(3)
            )
            out.append({"model": "lin", "theta": th, "mass": mass, "delay": delay})
        elif kind == "dr_sysid_nl":
            th = tuple(
                max(1e-4, rng.gauss(post_nl["theta_hat"][k], post_nl["sd"][k]))
                for k in range(6)
            )
            sc = deploy_scenario_nl(th, af, ap, al, aw)
            out.append({"model": "nl", "theta": sc[:6], "mass": sc[6], "delay": sc[7]})
        else:
            raise ValueError(kind)
    return out


DR_CONDITIONS = ("no_dr", "dr_sim_15", "dr_sysid_lin", "dr_sysid_nl")


def run_dr(post_lin: dict[str, Any], post_nl: dict[str, Any]) -> dict[str, Any]:
    dep = deployment_scenarios()
    conds: dict[str, Any] = {}
    for kind in DR_CONDITIONS:
        scs = _train_scenarios(kind, post_lin, post_nl)
        pol = cem_policy(scs, seed=7)
        ev = evaluate_policy_nl(pol, dep)
        ev["policy"] = pol
        conds[kind] = ev
    return {
        "task": {
            "deadline_s": T_TICKS * DT,
            "target_m": TARGET,
            "tol_m": TOL,
            "overshoot_m": OVERSHOOT,
            "settle_s": SETTLE_TICKS * DT,
            "deploy_n": DEPLOY_N,
            "delay_max_ticks": DELAY_MAX,
            "friction_range": list(FRICTION_RANGE),
            "mass_range": list(MASS_RANGE),
            "wear_range": list(WEAR_RANGE),
            "sensor_delay_ticks": DELAY_TRUE,
            "sensor_sigma_mm": 1000 * X_SIGMA,
        },
        "conditions": conds,
    }


# ═══════════════════════════════════════════════════════════════════════════
# D. 17편 안전 감시와 닫힌 루프 검증 — 글리치·측정 스톨을 주입한 폐루프
# ═══════════════════════════════════════════════════════════════════════════

# 17편 상수 그대로 (bottlenecks.py)
V_CAP_17 = B.CERT_V_CAP  # 1.25 m/s 인증 속도 상한
V_MIN_17 = -0.30
JERK_MAX_17 = B.JERK_LIMIT  # 6.0 m/s³
WATCHDOG_MS_17 = B.WATCHDOG_MS  # 150 ms
A_BRAKE_17 = B.A_BRAKE  # 2.50 m/s² 폴백 제동
GLITCH_P_17 = B.GLITCH_P  # 0.004 프레임 글리치
STALL_LO_MS = B.STALL_LO_MS  # 150 ms
STALL_HI_MS = B.STALL_HI_MS  # 650 ms
P_STALL_TICK = 0.006  # 틱(20 ms)당 스톨 시작 확률 ≈ #17 33 ms 슬롯 2 %


@dataclass(frozen=True)
class MonitorConfig:
    """17편 안전 감시 — 속도 리미터 · 정지경계(TTC) 가드 · 워치독 폴백."""

    name: str
    limiter: bool = True
    stop_guard: bool = True
    watchdog: bool = True
    v_cap: float = V_CAP_17
    v_min: float = V_MIN_17
    a_brake: float = 0.95  # SysID 사후 최악 제동능력 하한: (g+μc·0.65)/2.2 ≒ 0.98 m/s²
    watchdog_ms: float = WATCHDOG_MS_17
    g_est: float = 1.81  # 비선형 SysID g 추정값
    b_est: float = 0.947  # 비선형 SysID β 추정값
    gap_est: float = 0.0081  # 비선형 SysID gap 추정값 — 유격분 정지 여유
    mu_c_est: float = 0.247  # 비선형 SysID μc 추정값
    mu_s_est: float = 0.456  # 비선형 SysID μs 추정값
    v_s_est: float = 0.066  # 비선형 SysID vs 추정값
    mass_est: float = 1.5  # 질량 사전 중앙값
    guard_frac: float = 0.8  # 가드 정지경계 = 목표 + 0.8×오버슈트 한도 (여유 3 mm)


MONITOR_OFF = MonitorConfig("raw", limiter=False, stop_guard=False, watchdog=False)
MONITOR_17 = MonitorConfig("guard17")


def simulate_fault_episode(
    seed: int,
    policy: Sequence[float],
    sc: dict[str, Any],
    monitor: MonitorConfig,
    faults: bool = True,
) -> dict[str, Any]:
    """비선형 실기 0 → 0.5 m 폐루프 + 17편 안전 감시 + 글리치·측정 스톨 주입."""
    kp, kd, ki, ff = policy
    g, b, muc, mus, vs, gap = sc["theta"]
    mass, delay = sc["mass"], sc["delay"]
    rng = random.Random(seed)

    q = v = z = x = 0.0
    ubuf = [0.0] * (delay + 1)
    xh = vh = 0.0
    integ = 0.0
    settle = 0
    settled_at: int | None = None
    max_x = 0.0
    max_speed = 0.0
    max_jerk = 0.0
    a_prev = 0.0
    v_prev = 0.0
    xhist = [0.0]
    h = DT / 2.0

    u_prev = 0.0
    in_fallback = False
    guard_active = False
    fallback_ticks = 0
    watchdog_triggers = 0
    guard_brake_ticks = 0
    glitch_ticks = 0
    stall_ticks = 0
    over_speed_ticks = 0
    stop_violation_ticks = 0

    # 측정 파이프라인 — 정상이면 x_{t-2} 가 매 틱 도착(나이 40 ms), 스톨이면 마지막 값 동결
    fresh_tick = -DELAY_TRUE
    last_meas = 0.0
    stall_until = -1
    in_stall = False

    for t in range(T_TICKS):
        # 1) 스톨 주입 — 150~650 ms 동안 새 측정이 오지 않는다 (#17 지연 꼬리·스톨 분포)
        if faults and not in_stall and t >= stall_until and rng.random() < P_STALL_TICK:
            dur_ms = rng.uniform(STALL_LO_MS, STALL_HI_MS)
            stall_until = t + max(1, int(round(dur_ms / (DT * 1000.0))))
            in_stall = True
        if in_stall and t >= stall_until:
            in_stall = False

        # 2) 새 측정 도착 → 관측기 갱신 / 스톨이면 동결 값 유지 + 등속 예측만
        if t >= DELAY_TRUE and not in_stall:
            fresh_tick = t - DELAY_TRUE
            last_meas = xhist[t - DELAY_TRUE] + rng.gauss(0.0, X_SIGMA)
        age_ms = (t - fresh_tick) * DT * 1000.0

        if not in_stall and t >= DELAY_TRUE:
            xh += vh * DT
            innov = last_meas - xh
            xh += OBS_ALPHA * innov
            vh += OBS_BETA * innov / DT
        else:
            # 스톨: 새 측정이 없다 — 식별한 비선형 모델로 예측만 (부분 관측 데드레커닝)
            if abs(vh) > 1e-9:
                gf = monitor.mu_c_est + (
                    monitor.mu_s_est - monitor.mu_c_est
                ) * math.exp(-((vh / monitor.v_s_est) ** 2))
                f_hat = gf * (1.0 if vh > 0 else -1.0)
            else:
                f_hat = 0.0
            a_hat = (
                monitor.g_est * u_prev - monitor.b_est * vh - f_hat
            ) / monitor.mass_est
            vh += a_hat * DT
            xh += vh * DT
        x_pred = xh + vh * DELAY_TRUE * DT  # 2틱 지연 보상한 현재 위치
        e = TARGET - x_pred
        u_req = max(
            -1.0, min(1.0, kp * e - kd * vh + ki * integ + ff * math.tanh(e / FF_PHI))
        )
        integ = max(-0.3, min(0.3, integ + e * DT))

        # 3) 글리치 주입 — 0.4 % 틱이 위험 명령으로 바뀐다 (#17 과 같은 확률)
        if faults and rng.random() < GLITCH_P_17:
            u_req = 1.0 if rng.random() < 0.65 else -1.0
            glitch_ticks += 1

        # 4) 17편 안전 감시 — 현재 측정 상태만 보는 결정론적 함수
        if monitor.watchdog and age_ms > monitor.watchdog_ms:
            if not in_fallback:
                watchdog_triggers += 1
            in_fallback = True
            fallback_ticks += 1
        elif in_fallback and not in_stall:
            in_fallback = False  # 새 측정이 돌아오면 감시 해제

        if in_fallback:
            # 워치독 폴백: 묵은 표본 명령 폐기 → 예측 속도(vh)를 0으로 제동
            u_cmd = -max(-1.0, min(1.0, vh / 0.05))
        else:
            u_cmd = u_req
            if monitor.limiter:
                v_pred = vh + monitor.g_est * u_cmd * DT
                if v_pred > monitor.v_cap:
                    u_cmd = min(u_cmd, (monitor.v_cap - vh) / (monitor.g_est * DT))
                elif v_pred < monitor.v_min:
                    u_cmd = max(u_cmd, (monitor.v_min - vh) / (monitor.g_est * DT))
            if monitor.stop_guard:
                # 정지경계 가드 = 17편 guard_command 의 위치축 판본.
                # 남은 정지 여유 d 로 정지 가능한 속도 v_stop 을 계산하고, 다음 틱 속도가 그 상한을
                # 넘지 않도록 명령을 깎는다. 가속은 가장 빠른 경우(g_est·u), 제동은 가장 약한 경우
                # (질량 상한 2.2 · 마찰 하한 0.65·μc)로 힘을 환산한다.
                d = (TARGET + monitor.guard_frac * OVERSHOOT) - x_pred
                t_del = (
                    DELAY_MAX + 1
                ) * DT  # 제어 지연 최악(버퍼 0~4틱 → 5틱) 주행분 포함
                aa = monitor.a_brake
                v_stop = max(
                    0.0,
                    -aa * t_del + math.sqrt((aa * t_del) ** 2 + 2.0 * aa * max(0.0, d)),
                )
                a_req = (v_stop - vh) / DT
                if a_req >= 0.0:
                    u_cap = a_req / monitor.g_est
                else:
                    u_cap = (
                        a_req * MASS_RANGE[1]
                        - monitor.b_est * vh
                        + FRICTION_RANGE[0] * monitor.mu_c_est
                    ) / monitor.g_est
                if u_cmd > u_cap:
                    u_cmd = u_cap
                    guard_active = True
                    guard_brake_ticks += 1
                else:
                    guard_active = False
        u_cmd = max(-1.0, min(1.0, u_cmd))
        u_prev = u_cmd

        # 5) 구동축 지연 버퍼 → 비선형 플랜트
        ubuf.append(u_cmd)
        ua = ubuf.pop(0)
        for _ in range(2):
            zn, zd = _lugre_step(v, z, h, muc, mus, vs)
            f = SIGMA0 * z + SIGMA1 * zd + SIGMA2 * v
            v += h * ((g * ua - b * v - f) / mass)
            z = zn
        q += DT * v
        d = q - x
        if d > gap:
            x = q - gap
        elif d < -gap:
            x = q + gap
        xhist.append(x)

        max_x = max(max_x, x)
        max_speed = max(max_speed, abs(v))
        a_now = (v - v_prev) / DT
        max_jerk = max(max_jerk, abs((a_now - a_prev) / DT))
        v_prev, a_prev = v, a_now
        if guard_active or in_fallback:
            pass
        if abs(v) > V_CAP_17:
            over_speed_ticks += 1
        if x > TARGET + OVERSHOOT:
            stop_violation_ticks += 1
        if in_stall:
            stall_ticks += 1
        if abs(TARGET - x) <= TOL:
            settle += 1
            if settle >= SETTLE_TICKS and settled_at is None:
                settled_at = t + 1
        else:
            settle = 0

    outcome = _task_outcome(x, max_x, settled_at)
    return {
        "seed": seed,
        "outcome": outcome,
        "max_x": round(max_x, 4),
        "x_end": round(x, 4),
        "settle_s": None if settled_at is None else round(settled_at * DT, 3),
        "max_speed": round(max_speed, 3),
        "max_jerk": round(max_jerk, 2),
        "violation": bool(max_x > TARGET + OVERSHOOT),
        "stop_violation_ticks": stop_violation_ticks,
        "over_speed_ticks": over_speed_ticks,
        "fallback_ticks": fallback_ticks,
        "watchdog_triggers": watchdog_triggers,
        "guard_brake_ticks": guard_brake_ticks,
        "glitch_ticks": glitch_ticks,
        "stall_ticks": stall_ticks,
    }


def _episode_summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    succ = sum(1 for r in rows if r["outcome"] == "success")
    viol = sum(1 for r in rows if r["violation"])
    times = [r["settle_s"] for r in rows if r["settle_s"] is not None]
    outs: dict[str, int] = {"success": 0, "overshoot": 0, "undershoot": 0, "timeout": 0}
    for r in rows:
        outs[r["outcome"]] += 1
    return {
        "episodes": n,
        "success_pct": round(100.0 * succ / n, 1),
        "outcomes": outs,
        "violations": viol,
        "violation_pct": round(100.0 * viol / n, 1),
        "stop_violation_ticks": sum(r["stop_violation_ticks"] for r in rows),
        "over_speed_ticks": sum(r["over_speed_ticks"] for r in rows),
        "max_speed_worst": round(max(r["max_speed"] for r in rows), 3),
        "max_jerk_worst": round(max(r["max_jerk"] for r in rows), 2),
        "worst_x": round(max(r["max_x"] for r in rows), 4),
        "median_settle_s": round(statistics.median(times), 3) if times else None,
        "p90_settle_s": round(
            sorted(times)[min(len(times) - 1, int(0.9 * len(times)))], 3
        )
        if times
        else None,
        "fallback_ticks_total": sum(r["fallback_ticks"] for r in rows),
        "watchdog_triggers_total": sum(r["watchdog_triggers"] for r in rows),
        "guard_brake_ticks_total": sum(r["guard_brake_ticks"] for r in rows),
        "glitch_ticks_total": sum(r["glitch_ticks"] for r in rows),
        "stall_ticks_total": sum(r["stall_ticks"] for r in rows),
        "episodes_with_glitch": sum(1 for r in rows if r["glitch_ticks"] > 0),
        "episodes_with_stall": sum(1 for r in rows if r["stall_ticks"] > 0),
    }


def run_closed_loop(
    policies: dict[str, list[float]],
    g_est: float = 1.81,
    gap_est: float = 0.0081,
    n: int = DEPLOY_N,
) -> dict[str, Any]:
    """정책별 × 감시 on/off 닫힌 루프 — 200 시나리오에 글리치·스톨 주입."""
    dep = deployment_scenarios(n)
    mon_on = MonitorConfig("guard17", g_est=g_est, gap_est=gap_est)
    mon_off = MonitorConfig(
        "raw",
        limiter=False,
        stop_guard=False,
        watchdog=False,
        g_est=g_est,
        gap_est=gap_est,
    )
    out: dict[str, Any] = {}
    for name, pol in policies.items():
        for mon in (mon_off, mon_on):
            rows = [
                simulate_fault_episode(4000 + i, pol, sc, mon)
                for i, sc in enumerate(dep)
            ]
            summ = _episode_summary(rows)
            out[f"{name}__{mon.name}"] = summ
    return {
        "faults": {
            "glitch_p_per_tick": GLITCH_P_17,
            "stall_prob_per_tick": P_STALL_TICK,
            "stall_ms": [STALL_LO_MS, STALL_HI_MS],
            "watchdog_ms": WATCHDOG_MS_17,
            "v_cap": V_CAP_17,
            "jerk_max": JERK_MAX_17,
            "a_brake": A_BRAKE_17,
        },
        "episodes": n,
        "conditions": out,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all(sysid_seeds: int = 30, online_seeds: int = 30) -> dict[str, Any]:
    t0 = time.time()
    sysid = run_sysid(sysid_seeds)
    online = run_online(online_seeds)
    post_lin = sysid["posterior_linear"]
    post_nl = sysid["posterior_nonlinear"]
    dr = run_dr(post_lin, post_nl)
    pols = {
        k: dr["conditions"][k]["policy"]
        for k in ("no_dr", "dr_sysid_lin", "dr_sysid_nl")
    }
    closed_loop = run_closed_loop(
        pols, g_est=post_nl["theta_hat"][0], gap_est=post_nl["theta_hat"][5]
    )
    return {
        "env": {
            "model": "nonlinear 1-D servo (LuGre hysteresis friction + backlash play) — partial observation"
        },
        "sysid": sysid,
        "online": online,
        "dr": dr,
        "closed_loop": closed_loop,
        "seconds": round(time.time() - t0, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--sysid-seeds", type=int, default=30)
    ap.add_argument("--online-seeds", type=int, default=30)
    args = ap.parse_args()
    res = run_all(args.sysid_seeds, args.online_seeds)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"seconds": res["seconds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
