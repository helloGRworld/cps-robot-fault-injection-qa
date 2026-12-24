"""시스템 식별(SysID) · 도메인 랜덤화(DR) · 능동 탐색 — Real-to-Sim 간극을 줄이고 실패 경계를 효율적으로 찾는다 (로봇 QA #18).

17편은 시뮬레이터와 실기의 간극(0.12, 0.05, 0.10)을 **실패 로그**로 사후에 되찾고, 경계 씨앗을
이분법으로 찍어 경계 밴드 데이터를 증식했다(M3: 1,200회에 79.6 %). 18편은 그 앞단을 바꾼다.

  1. **시스템 식별(SysID)** — 간극을 로그 통계로 추정하는 대신, 실기 벤치 자극(6 s, 50 Hz)의
     위치 궤적으로 1축 서보의 물리 파라미터 (g, β, μ)를 맞춘다.
       · 무자극(시뮬레이터 그대로) vs 정상상태 1점 vs 느린 사인 vs ±1 스텝 vs 랜덤 PRBS vs 실험계획법(A-최적)
       · 배치 가우스-뉴턴(출력오차) vs 온라인 확장 칼만 필터(EKF, 상태·파라미터 5상태 동시 추정)
     지표: 파라미터 상대 오차(%), 95 % 신뢰구간 커버리지(%), 피셔 정보 조건수.

  2. **도메인 랜덤화(DR)** — 식별한 파라미터 사후분포로 시뮬레이터 파라미터 범위를 캘리브레이션해
     제어기 게인을 CEM 으로 학습하고, **진짜 기기**의 운용 변화(마찰 0.65~1.35×, 페이로드 1.0~2.2×,
     지연 0~4틱) 200개 시나리오에서 성공률·정착 시간을 잰다.
       · DR 없음(노미널 시뮬레이터만) vs 시뮬레이터 ±15/±30/±50 % DR vs SysID 보정 DR

  3. **능동 탐색(Active Exploration)** — 17편의 실패 경계 공간 (f, p, l) 과 108칸 앵커를 그대로 두고,
     같은 300회 예산에서 경계를 양쪽에서 덮는 효율을 비교한다.
       · 균등 무작위 · LHS · 실패 씨앗 이분법(능동) · 보정 안 된 시뮬레이터 가이드 · SysID 보정 시뮬레이터 가이드
       · SysID 잔차(간극 추정 오차) 0~0.02 스윕

실행:
    python3 experiments/physical_ai/sysid_active.py --json reports/physical-ai-day18/run.json
    python3 experiments/physical_ai/gate18.py --json reports/physical-ai-day18/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import bottlenecks as B
except ImportError:  # 워크스페이스 단독 실행 때
    _REPO = Path(__file__).resolve().parents[2]
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from experiments.physical_ai import bottlenecks as B  # type: ignore

# ═══════════════════════════════════════════════════════════════════════════
# A. 벤치 모델 — 1축 서보 (g·u − β·v − μ·tanh(v/V0))
# ═══════════════════════════════════════════════════════════════════════════

DT = 0.02  # 50 Hz
N_BENCH = 300  # 6 s 벤치 자극
X_SIGMA = 0.003  # 위치 측정 잡음 3 mm
V0 = 0.05  # 쿨롱 마찰 무릎 속도
THETA_TRUE = (1.8, 0.9, 0.35)  # 실기 (g m/s², β 1/s, μ m/s²)
THETA_SIM = (2.25, 0.60, 0.18)  # 시뮬레이터 노미널 — 낙관적(g↑, β↓, μ↓)
SCALE = (1.0, 1.0, 0.5)  # 파라미터 스케일(조건수 계산용)
SYSID_SEEDS = 30


def simulate(u: Sequence[float], theta: Sequence[float]) -> list[float]:
    """명령 시퀀스 u 에 대한 위치 궤적(길이 len(u)+1). 초기 x=v=0."""
    g, b, mu = theta
    x = 0.0
    v = 0.0
    xs = [x]
    for ut in u:
        a = g * ut - b * v - mu * math.tanh(v / V0)
        v += DT * a
        x += DT * v
        xs.append(x)
    return xs


def observe(
    theta: Sequence[float], u: Sequence[float], rng: random.Random
) -> list[float]:
    return [x + rng.gauss(0.0, X_SIGMA) for x in simulate(u, theta)]


def jacobian(
    theta: Sequence[float], u: Sequence[float], eps: float = 1e-4
) -> list[list[float]]:
    """출력오차 민감도 ∂x̂/∂θ — 3개 열, 각 길이 len(u)+1."""
    base = simulate(u, theta)
    cols = []
    for k in range(3):
        th = list(theta)
        th[k] += eps
        up = simulate(u, th)
        cols.append([(a - b) / eps for a, b in zip(up, base)])
    return cols


def scaled_fisher(theta: Sequence[float], u: Sequence[float]) -> np.ndarray:
    J = np.array(jacobian(theta, u)).T  # (n+1) × 3
    for k in range(3):
        J[:, k] *= SCALE[k]
    return J.T @ J


def fit_gauss_newton(
    theta0: Sequence[float],
    u: Sequence[float],
    y: Sequence[float],
    iters: int = 15,
    damp: float = 1e-3,
) -> tuple[list[float], np.ndarray, float]:
    """출력오차를 가우스-뉴턴(르벤버그 감쇠)으로 최소화해 (θ̂, 스케일 피셔 정보, 잔차 제곱합)."""
    th = list(theta0)
    lam = damp
    prev = None
    for _ in range(iters):
        model = simulate(u, th)
        r = np.array([a - b for a, b in zip(model, y)])
        cost = float(r @ r)
        J = np.array(jacobian(th, u)).T
        F = J.T @ J
        step = np.linalg.solve(
            F + lam * np.diag([F[i, i] + 1e-9 for i in range(3)]), -J.T @ r
        )
        cand = [th[i] + step[i] for i in range(3)]
        cm = simulate(u, cand)
        ccost = float(np.sum((np.array(cm) - np.array(y)) ** 2))
        if ccost < cost:
            th = cand
            lam = max(lam * 0.5, 1e-7)
            if prev is not None and abs(prev - ccost) < 1e-12:
                break
            prev = ccost
        else:
            lam *= 4.0
    r = np.array(simulate(u, th)) - np.array(y)
    Fn = scaled_fisher(th, u)
    return th, Fn, float(r @ r)


# ── 자극 설계 6종 ────────────────────────────────────────────────────────────
def design_const(n: int = N_BENCH) -> list[float]:
    """정상상태 한 점 — 같은 방향 최대 명령."""
    return [1.0] * n


def design_slow(n: int = N_BENCH) -> list[float]:
    """느린 사인(0.3 Hz, 진폭 0.6) — 부드러운 자극."""
    return [0.6 * math.sin(2 * math.pi * 0.3 * t * DT) for t in range(n)]


def design_step(n: int = N_BENCH) -> list[float]:
    """±1 스텝 1회 — 전반 +1, 후반 −1."""
    return [1.0 if t < n // 2 else -1.0 for t in range(n)]


def design_prbs(seed: int = 1, n: int = N_BENCH, hold: int = 10) -> list[float]:
    """랜덤 PRBS — 0.2 s 마다 ±1 무작위."""
    rng = random.Random(seed)
    out: list[float] = []
    while len(out) < n:
        v = 1.0 if rng.random() < 0.5 else -1.0
        out.extend([v] * hold)
    return out[:n]


def _block_library(L: int = 15) -> dict[str, list[float]]:
    lib: dict[str, list[float]] = {"pos": [1.0] * L, "neg": [-1.0] * L}
    for f in (0.5, 1.0, 2.0, 3.0, 5.0):
        lib[f"sin{f}"] = [math.sin(2 * math.pi * f * t * DT) for t in range(L)]
    lib["sq2"] = [1.0 if (t // 1) % 2 == 0 else -1.0 for t in range(L)]
    lib["sq4"] = [1.0 if (t // 2) % 2 == 0 else -1.0 for t in range(L)]
    lib["sq8"] = [1.0 if (t // 4) % 2 == 0 else -1.0 for t in range(L)]
    lib["chirp"] = [math.sin(2 * math.pi * (1 + 5 * t / L) * t * DT) for t in range(L)]
    return lib


def design_a_optimal(
    theta_ref: Sequence[float] = THETA_SIM, n: int = N_BENCH, L: int = 15
) -> tuple[list[float], list[str]]:
    """실험계획법 — 15틱 블록 20개의 조합을 국소 탐색으로 바꿔가며 tr(F⁻¹)(스케일)를 최소화(A-최적)."""
    lib = _block_library(L)
    names = list(lib)
    nb = n // L

    def score(blocks: list[str]) -> float:
        u = [x for b in blocks for x in lib[b]]
        F = scaled_fisher(theta_ref, u)
        return -float(np.trace(np.linalg.inv(F + 1e-9 * np.eye(3))))

    cur = ["pos"] * (nb // 2) + ["neg"] * (nb - nb // 2)
    best = score(cur)
    improved = True
    while improved:
        improved = False
        for i in range(nb):
            for nm in names:
                if cur[i] == nm:
                    continue
                cand = cur[:]
                cand[i] = nm
                s = score(cand)
                if s > best + 1e-9:
                    best = s
                    cur = cand
                    improved = True
    return [x for b in cur for x in lib[b]], cur


def phi(
    *,
    rms_rel: float,
    rel_list: Sequence[float],
    cov_pct: float,
    cond: float,
    resid_mm: float,
    median_rel: float = 0.0,
) -> dict[str, Any]:
    return {
        "rms_rel_err_pct": round(100 * rms_rel, 3),
        "median_rel_err_pct": round(100 * median_rel, 3),
        "per_param_median_pct": [round(100 * r, 3) for r in rel_list],
        "ci95_coverage_pct": round(cov_pct, 1),
        "cond_median": round(cond, 1),
        "resid_rms_mm": round(resid_mm, 3),
    }


def run_sysid(seeds: int = SYSID_SEEDS) -> dict[str, Any]:
    """자극 설계 6종 × 잡음 시드 seeds 개로 파라미터 식별 정확도·신뢰구간·조건수를 잰다."""
    u_step = design_step()
    u_aopt, aopt_blocks = design_a_optimal(THETA_SIM)
    designs: dict[str, list[float] | None] = {
        "none": None,  # 자극 없음 — 시뮬레이터 노미널 그대로
        "const": design_const(),
        "slow": design_slow(),
        "step": u_step,
        "prbs": None,  # 시드마다 따로
        "aopt": u_aopt,
    }
    out: dict[str, Any] = {"designs": {}, "aopt_blocks": aopt_blocks}
    rel_sim = [abs(THETA_SIM[k] - THETA_TRUE[k]) / THETA_TRUE[k] for k in range(3)]
    out["designs"]["none"] = phi(
        rms_rel=math.sqrt(sum(r * r for r in rel_sim) / 3),
        rel_list=rel_sim,
        cov_pct=0.0,
        cond=float("inf"),
        resid_mm=float("nan"),
        median_rel=0.0,
    )
    out["designs"]["none"]["cond_median"] = None
    out["designs"]["none"]["resid_rms_mm"] = None
    out["designs"]["none"]["ci95_coverage_pct"] = None

    # posterior := seed 0 의 추정(θ̂, sd) — DR 캘리브레이션에 넘긴다
    for name in ("const", "slow", "step", "prbs", "aopt"):
        errs: list[float] = []
        med_errs: list[float] = []
        par_sd_err: list[list[float]] = [[], [], []]
        covs: list[bool] = []
        conds: list[float] = []
        costs: list[float] = []
        for s in range(seeds):
            rng = random.Random(1000 + s)
            u = designs[name] if designs[name] is not None else design_prbs(seed=s + 1)
            y = observe(THETA_TRUE, u, rng)
            th, F, cost = fit_gauss_newton(THETA_SIM, u, y)
            Fn = F.copy()
            for k in range(3):
                Fn[k, :] *= SCALE[k]
                Fn[:, k] *= SCALE[k]
            cov = np.linalg.inv(Fn + 1e-9 * np.eye(3)) * X_SIGMA**2
            se = np.sqrt(np.diag(cov))
            covs.append(
                all(abs(th[k] - THETA_TRUE[k]) <= 1.96 * se[k] for k in range(3))
            )
            conds.append(float(np.linalg.cond(Fn)))
            rel = [abs(th[k] - THETA_TRUE[k]) / THETA_TRUE[k] for k in range(3)]
            errs.append(math.sqrt(sum(r * r for r in rel) / 3))
            med_errs.append(statistics.median(rel))
            for k in range(3):
                par_sd_err[k].append(rel[k])
            costs.append(cost)
            if s == 0:
                out.setdefault("posterior", {})[name] = {
                    "theta_hat": [round(float(v), 5) for v in th],
                    "rel_err_pct": [round(100 * r, 3) for r in rel],
                    "se_rel_pct": [
                        round(100 * float(se[k] / THETA_TRUE[k]), 3) for k in range(3)
                    ],
                    "sd_hat": [round(float(se[k]), 5) for k in range(3)],
                }
        out["designs"][name] = phi(
            rms_rel=statistics.mean(errs),
            rel_list=[statistics.median(x) for x in par_sd_err],
            cov_pct=100 * sum(covs) / seeds,
            cond=statistics.median(conds),
            resid_mm=1000 * math.sqrt(statistics.mean(costs) / (N_BENCH + 1)),
            median_rel=statistics.median(med_errs),
        )
    out["seeds"] = seeds
    return out


# ── 온라인 확장 칼만 필터(EKF) — 상태 (x, v) + 파라미터 (g, β, μ) 5상태 동시 추정 ──
def ekf_identify(
    u: Sequence[float],
    y: Sequence[float],
    theta0: Sequence[float] = THETA_SIM,
    q_v: float = 0.02,
) -> list[np.ndarray]:
    """위치만 재는 축에서 5상태 EKF 로 (x, v, g, β, μ) 를 틱마다 갱신한다."""
    dt = DT
    s = np.array([0.0, 0.0, float(theta0[0]), float(theta0[1]), float(theta0[2])])
    P = np.diag([X_SIGMA**2, 0.01, 1.0, 1.0, 0.5])
    Q = np.diag([1e-10, q_v**2 * dt, 1e-10, 1e-10, 1e-10])
    R = X_SIGMA**2
    H = np.array([1.0, 0.0, 0.0, 0.0, 0.0])
    hist: list[np.ndarray] = []
    for t in range(len(u)):
        x, v, g, b, mu = s
        th = math.tanh(v / V0)
        sech2 = 1.0 - th * th
        s_pred = np.array([x + dt * v, v + dt * (g * u[t] - b * v - mu * th), g, b, mu])
        A = np.array(
            [
                [1.0, dt, 0.0, 0.0, 0.0],
                [0.0, 1.0 - dt * (b + mu / V0 * sech2), dt * u[t], -dt * v, -dt * th],
                [0.0, 0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 0.0, 1.0],
            ]
        )
        P_pred = A @ P @ A.T + Q
        S = float(H @ P_pred @ H.T) + R
        K = P_pred @ H.T / S
        s = s_pred + K * (y[t] - s_pred[0])
        P = (np.eye(5) - np.outer(K, H)) @ P_pred
        hist.append(s.copy())
    return hist


def run_ekf(seeds: int = SYSID_SEEDS) -> dict[str, Any]:
    """A-최적 자극 위에서 EKF 오차 수렴 — 60/120/180/300틱."""
    u, _ = design_a_optimal(THETA_SIM)
    checkpoints = (60, 120, 180, 300)
    errs: dict[int, list[float]] = {cp: [] for cp in checkpoints}
    par: dict[int, list[list[float]]] = {cp: [[], [], []] for cp in checkpoints}
    for s in range(seeds):
        rng = random.Random(1000 + s)
        y = observe(THETA_TRUE, u, rng)
        hist = ekf_identify(u, y, THETA_SIM)
        for cp in checkpoints:
            est = hist[cp - 1][2:]
            rel = [abs(float(est[k]) - THETA_TRUE[k]) / THETA_TRUE[k] for k in range(3)]
            errs[cp].append(math.sqrt(sum(r * r for r in rel) / 3))
            for k in range(3):
                par[cp][k].append(rel[k])
    return {
        "seeds": seeds,
        "rms_rel_err_pct_at": {
            str(cp): round(100 * statistics.mean(errs[cp]), 2) for cp in checkpoints
        },
        "per_param_median_pct_at_300": [
            round(100 * statistics.median(x), 2) for x in par[300]
        ],
    }


# ═══════════════════════════════════════════════════════════════════════════
# B. 폐루프 과제 — 0.5 m 이동·정착 + 도메인 랜덤화
# ═══════════════════════════════════════════════════════════════════════════

T_TICKS = 150  # 3.0 s 데드라인
TARGET = 0.5
TOL = 0.005  # ±5 mm
OVERSHOOT = 0.015  # +15 mm 초과 = 오버슈트
SETTLE_TICKS = 10  # 0.2 s 연속 정착
FRICTION_RANGE = (0.65, 1.35)
MASS_RANGE = (1.0, 2.2)
DELAY_MAX = 4  # 0~4틱 = 0~80 ms
DEPLOY_N = 200
DR_SEEDS_TRAIN = 12
CEM_GENS = 20
CEM_POP = 36
CEM_ELITE = 8


def run_task(
    policy: Sequence[float], g: float, b: float, mu: float, delay: int, mass: float
) -> dict[str, Any]:
    """제어기 (kp, kd, ki) 로 0 → TARGET 이동. 결과: success / overshoot / undershoot / timeout."""
    kp, kd, ki = policy
    x = 0.0
    v = 0.0
    integ = 0.0
    buf = [0.0] * (delay + 1)
    settle = 0
    settled_at = None
    max_x = 0.0
    for t in range(T_TICKS):
        e = TARGET - x
        u = max(-1.0, min(1.0, kp * e - kd * v + ki * integ))
        buf.append(u)
        u_act = buf.pop(0)
        integ = max(-0.3, min(0.3, integ + e * DT))
        a = (g * u_act - b * v - mu * math.tanh(v / V0)) / mass
        v += DT * a
        x += DT * v
        max_x = max(max_x, x)
        if abs(TARGET - x) <= TOL:
            settle += 1
            if settle >= SETTLE_TICKS and settled_at is None:
                settled_at = t + 1
        else:
            settle = 0
    overshoot = max_x > TARGET + OVERSHOOT
    if settled_at is not None and not overshoot:
        outcome = "success"
    elif overshoot:
        outcome = "overshoot"
    elif x < TARGET - TOL:
        outcome = "undershoot"
    else:
        outcome = "timeout"
    return {
        "outcome": outcome,
        "max_x": max_x,
        "x_end": x,
        "settled_at": settled_at,
        "time_s": None if settled_at is None else round(settled_at * DT, 3),
    }


def deploy_scenario(
    theta: Sequence[float], a_f: float, a_p: float, a_l: float
) -> tuple[float, float, float, int, float]:
    """운용 변화 (a_f, a_p, a_l) ∈ [0,1]³ → (g, β, μ_eff, 지연 틱, 질량)."""
    g, b, mu = theta
    mu_eff = mu * (FRICTION_RANGE[0] + (FRICTION_RANGE[1] - FRICTION_RANGE[0]) * a_f)
    mass = MASS_RANGE[0] + (MASS_RANGE[1] - MASS_RANGE[0]) * a_p
    delay = int(round(DELAY_MAX * a_l))
    return g, b, mu_eff, delay, mass


def deployment_scenarios(
    n: int = DEPLOY_N, seed: int = 2024
) -> list[tuple[float, float, float, int, float]]:
    rng = random.Random(seed)
    return [
        deploy_scenario(THETA_TRUE, rng.random(), rng.random(), rng.random())
        for _ in range(n)
    ]


def score_policy(
    policy: Sequence[float], scenarios: Sequence[tuple[float, float, float, int, float]]
) -> float:
    tot = 0.0
    for sc in scenarios:
        r = run_task(policy, *sc)
        if r["outcome"] == "success":
            tot += 100.0 - 20.0 * r["time_s"]
        elif r["outcome"] == "overshoot":
            tot += -60.0 - 200.0 * (r["max_x"] - TARGET - OVERSHOOT)
        elif r["outcome"] == "undershoot":
            tot += -50.0 - 50.0 * (TARGET - r["x_end"])
        else:
            tot += -20.0
    return tot / len(scenarios)


def cem_policy(
    scenarios: Sequence[tuple[float, float, float, int, float]], seed: int = 7
) -> list[float]:
    """교차 엔트로피법 — 제어기 (kp, kd, ki) 를 시나리오 평균 점수 최대로 탐색."""
    rng = random.Random(seed)
    mean = [6.0, 2.0, 1.0]
    sd = [4.0, 1.2, 3.0]
    lo = [0.5, 0.05, 0.0]
    hi = [25.0, 8.0, 25.0]
    best: tuple[float, list[float]] | None = None
    for _ in range(CEM_GENS):
        cands = []
        for _ in range(CEM_POP):
            p = [min(hi[i], max(lo[i], rng.gauss(mean[i], sd[i]))) for i in range(3)]
            cands.append((score_policy(p, scenarios), p))
        cands.sort(key=lambda z: -z[0])
        el = [p for _, p in cands[:CEM_ELITE]]
        mean = [sum(p[i] for p in el) / len(el) for i in range(3)]
        sd = [max(0.03, statistics.pstdev([p[i] for p in el])) for i in range(3)]
        if best is None or cands[0][0] > best[0]:
            best = (cands[0][0], cands[0][1])
    assert best is not None
    return [round(v, 4) for v in best[1]]


def evaluate_policy(
    policy: Sequence[float], scenarios: Sequence[tuple[float, float, float, int, float]]
) -> dict[str, Any]:
    outs = {"success": 0, "overshoot": 0, "undershoot": 0, "timeout": 0}
    times: list[float] = []
    maxx = []
    for sc in scenarios:
        r = run_task(policy, *sc)
        outs[r["outcome"]] += 1
        if r["settled_at"] is not None:
            times.append(r["time_s"])
        maxx.append(r["max_x"])
    n = len(scenarios)
    return {
        "success_pct": round(100 * outs["success"] / n, 1),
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
    kind: str, posterior: dict[str, Any] | None, seed: int = 11
) -> list[tuple[float, float, float, int, float]]:
    """조건별 학습 분포 — 같은 시드에서 DR_SEEDS_TRAIN 개 시나리오를 뽑는다."""
    rng = random.Random(seed)
    out = []
    for _ in range(DR_SEEDS_TRAIN):
        af, ap, al = rng.random(), rng.random(), rng.random()
        if kind == "no_dr":
            out.append((THETA_SIM[0], THETA_SIM[1], THETA_SIM[2], 0, 1.0))
        elif kind.startswith("dr_sim_"):
            w = float(kind.split("_")[-1]) / 100.0
            th = (
                THETA_SIM[0] * rng.uniform(1 - w, 1 + w),
                THETA_SIM[1] * rng.uniform(1 - w, 1 + w),
                THETA_SIM[2] * rng.uniform(1 - w, 1 + w),
            )
            out.append(deploy_scenario(th, af, ap, al))
        elif kind.startswith("dr_sysid_"):
            name = kind.split("_")[-1]
            post = posterior[name]
            th = (
                rng.gauss(post["theta_hat"][0], post["sd_hat"][0]),
                rng.gauss(post["theta_hat"][1], post["sd_hat"][1]),
                rng.gauss(post["theta_hat"][2], post["sd_hat"][2]),
            )
            out.append(deploy_scenario(th, af, ap, al))
    return out


DR_CONDITIONS = (
    "no_dr",
    "dr_sim_15",
    "dr_sim_30",
    "dr_sim_50",
    "dr_sysid_prbs",
    "dr_sysid_aopt",
)


def run_dr(posterior: dict[str, Any]) -> dict[str, Any]:
    dep = deployment_scenarios()
    sim_nominal = (THETA_SIM[0], THETA_SIM[1], THETA_SIM[2], 0, 1.0)
    conds: dict[str, Any] = {}
    for kind in DR_CONDITIONS:
        scs = _train_scenarios(kind, posterior)
        pol = cem_policy(scs, seed=7)
        ev = evaluate_policy(pol, dep)
        sim_r = run_task(pol, *sim_nominal)
        ev["policy"] = pol
        ev["sim_nominal_outcome"] = sim_r["outcome"]
        ev["sim_nominal_time_s"] = sim_r["time_s"]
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
        },
        "conditions": conds,
    }


# ═══════════════════════════════════════════════════════════════════════════
# C. 능동 탐색 — 17편의 실패 경계 (f, p, l) · 108칸 앵커
# ═══════════════════════════════════════════════════════════════════════════

EXPLORE_BUDGET = 300
EXPLORE_CHECKPOINTS = (30, 60, 120, 180, 240, 300)
SIM_DELTA = 0.015  # 보정 시뮬레이터 예측 경계 양쪽으로 비켜 찍는 거리
GRID_FREE = [
    B.ANCHOR_LO + (B.ANCHOR_HI - B.ANCHOR_LO) * (i + 0.5) / B.GRID_N
    for i in range(B.GRID_N)
]


def real_outcome(s: Sequence[float]) -> bool:
    """실기 과제 성공(True)/실패(False). 17편 real_margins 와 같은 경계."""
    return not B.failed(B.real_margins(*s))


def explore_uniform(
    budget: int = EXPLORE_BUDGET, seed: int = 1
) -> list[tuple[float, float, float]]:
    rng = random.Random(seed)
    return [(rng.random(), rng.random(), rng.random()) for _ in range(budget)]


def explore_lhs(
    budget: int = EXPLORE_BUDGET, seed: int = 2
) -> list[tuple[float, float, float]]:
    """LHS — 축마다 구간을 층화해 고르게 뿌린다."""
    rng = random.Random(seed)
    cols = []
    for _ in range(3):
        perm = list(range(budget))
        rng.shuffle(perm)
        cols.append([(p + rng.random()) / budget for p in perm])
    return [(cols[0][i], cols[1][i], cols[2][i]) for i in range(budget)]


def explore_bisect(
    budget: int = EXPLORE_BUDGET, seed: int = 7, steps: int = 5
) -> list[tuple[float, float, float]]:
    """능동(모델 없음) — LHS 씨앗 중 실패면 가장 가까운 성공과의 선분을 이분법으로 좁혀 경계를 찍는다."""
    rng = random.Random(seed)
    samples: list[tuple[float, float, float]] = []
    labels: list[bool] = []

    def ask(p: tuple[float, float, float]) -> bool:
        samples.append(p)
        labels.append(real_outcome(p))
        return labels[-1]

    ask((0.5, 0.5, 0.5))
    for p in explore_lhs(budget, seed + 100):
        if len(samples) + steps + 1 > budget:
            break
        if ask(p):
            continue
        succ = [q for q, y in zip(samples, labels) if y]
        q = min(succ, key=lambda c: math.dist(p, c))
        lo, hi = list(q), list(p)
        for _ in range(steps):
            if len(samples) >= budget:
                break
            mid = tuple((a + b) / 2 for a, b in zip(lo, hi))
            if ask(mid):
                lo = list(mid)
            else:
                hi = list(mid)
    while len(samples) < budget:  # 남은 예산은 무작위로 채워 정확히 300회를 맞춘다
        ask((rng.random(), rng.random(), rng.random()))
    return samples


def _sim_boundary_anchors(
    gap: Sequence[float],
) -> list[tuple[str, float, float, float]]:
    """보정 시뮬레이터(sim_margins) 가 예측한 경계 위의 앵커 108개 — 실패 경계면과 같은 자유좌표 격자."""
    d0, d1, d2 = gap
    pts: list[tuple[str, float, float, float]] = []
    for p in GRID_FREE:
        for l in GRID_FREE:
            pts.append(("slip", 0.165 - 0.10 * p + d0 - 0.10 * d1, p, l))
    for f in GRID_FREE:
        for l in GRID_FREE:
            pts.append(("overload", f, 0.9028 - 0.06 * f + 0.06 * d0 - d1, l))
    for f in GRID_FREE:
        for p in GRID_FREE:
            pts.append(("latency", f, p, 0.926 - 0.12 * p - 0.12 * d1 - d2))
    return pts


def explore_sim_guided(
    gap: Sequence[float],
    budget: int = EXPLORE_BUDGET,
    seed: int = 5,
    delta: float = SIM_DELTA,
) -> list[tuple[float, float, float]]:
    """시뮬레이터 예측 경계 앵커마다 임계축 ±delta 를 찍는다(성공·실패 양쪽)."""
    rng = random.Random(seed)
    pts = _sim_boundary_anchors(gap)
    rng.shuffle(pts)
    samples: list[tuple[float, float, float]] = []
    for mode, a, b, c in pts:
        if len(samples) + 2 > budget:
            break
        if mode == "slip":
            cand = [(a + delta, b, c), (a - delta, b, c)]
        elif mode == "overload":
            cand = [(a, b + delta, c), (a, b - delta, c)]
        else:
            cand = [(a, b, c + delta), (a, b, c - delta)]
        cand = [tuple(min(1.0, max(0.0, v)) for v in s) for s in cand]
        rng.shuffle(cand)
        samples.extend(cand)  # type: ignore[arg-type]
    while len(samples) < budget:
        samples.append((rng.random(), rng.random(), rng.random()))
    return samples


def _first_failure(samples: Sequence[tuple[float, float, float]]) -> int | None:
    for i, s in enumerate(samples, start=1):
        if B.failed(B.real_margins(*s)):
            return i
    return None


def summarize_exploration(
    samples: Sequence[tuple[float, float, float]],
) -> dict[str, Any]:
    return {
        "coverage_pct": B.coverage_pct(B.covered_anchors(samples)),
        "curve": B.coverage_curve(samples, EXPLORE_CHECKPOINTS),
        "band_samples": B.boundary_band_count(samples),
        "first_failure_query": _first_failure(samples),
    }


def run_exploration() -> dict[str, Any]:
    methods: dict[str, Any] = {}
    methods["uniform"] = summarize_exploration(explore_uniform())
    methods["lhs"] = summarize_exploration(explore_lhs())
    methods["bisect_active"] = summarize_exploration(explore_bisect())
    methods["sim_raw"] = summarize_exploration(explore_sim_guided((0.0, 0.0, 0.0)))
    methods["sim_calibrated"] = summarize_exploration(explore_sim_guided(B.SIM_GAP))
    sweep = []
    for e in (0.0, 0.005, 0.01, 0.015, 0.02):
        for sign in (1.0, -1.0):
            if e == 0.0 and sign < 0:
                continue
            gap = tuple(B.SIM_GAP[k] + sign * e for k in range(3))
            cov = B.coverage_pct(B.covered_anchors(explore_sim_guided(gap)))
            sweep.append({"residual": sign * e, "coverage_pct": cov})
    return {
        "budget": EXPLORE_BUDGET,
        "checkpoints": list(EXPLORE_CHECKPOINTS),
        "anchors": len(B.boundary_anchors()),
        "methods": methods,
        "residual_sweep": sweep,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all() -> dict[str, Any]:
    t0 = time.time()
    sysid = run_sysid()
    sysid["ekf"] = run_ekf()
    dr = run_dr(sysid["posterior"])
    exploration = run_exploration()
    return {
        "env": {"model": "1-D servo bench + closed-loop move + #17 boundary space"},
        "sysid": sysid,
        "dr": dr,
        "exploration": exploration,
        "seconds": round(time.time() - t0, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    res = run_all()
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"seconds": res["seconds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
