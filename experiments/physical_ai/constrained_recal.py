"""제약 조건부 재보정(라그랑주 위반 예산) + 지연 드리프트 보상 (로봇 QA #21).

20편은 감시 포함 DR 재학습 · 드리프트 온라인 감지 · 자동 재보정까지 닫았지만 두 가지가 남았다.
  (1) 재보정 뒤 위반율(>0.515 m)이 0.0~2.0 % → 1.5~3.5 %로 올라갔다 — 재보정 점수에
      "위반율 ≤ 1.0 %" 제약이 없었기 때문이다.
  (2) 지연 +1틱 드리프트는 감시 지연 여유만 5→6틱 늘렸고 성공률이 66.0 % 그대로였다.

21편은 두 가지를 정면으로 다룬다.

  A. 제약 조건부 재보정 (Constrained CEM / Lagrangian 위반 예산)
     - 점수는 20편 `_guard_score` 그대로(성공은 빠를수록, 오버슈트·언더슈트·타임아웃 감점,
       가드 정지경계 0.512 m 초과 벌점)에, 후보마다 학습 에피소드의 위반율 v(p) 를 세어
       J(p; λ) = perf(p) − λ · max(0, v(p) − B),  B = 1.0 % 를 더한다.
     - 쌍대 변수 λ 는 세대마다 λ ← max(0, λ + η · (v_elite − B)) 로 갱신하고, 제약을 만족
       (v(p) ≤ B)하는 후보 중 perf 최고를 추적한다.
     - 마모 1.6× · 마찰 1.5× · 복합(마모 1.6× + 마찰 1.5×) 세 조건에 적용한다.
     - 추가 검증: 복합 드리프트에서 고장 스트림을 8벌(256 에피소드)로 늘린 제약 추정.

  B. 지연 드리프트 보상 (예측 지평 보상 + 대기 명령 열 정지경계 가드 + 가드 여유 자동 튜닝)
     - 관측 지연 예측 보상: 제어 예측 지평을 관측 지연 2틱 + 추정 지연 오프셋 e_hat 틱으로
       늘린다 — x_ctrl = x̂ + v̂·(2 + e_hat)·Δt.
     - 대기 명령 열(queue-aware) 정지경계 가드: 지금 계산하는 명령이 실제로 적용되기까지
       H = 5 + e_hat 틱 동안, 파이프라인에 이미 대기 중인 명령 열을 보수적 모델(무거운 질량·
       낮은 마찰)로 전개해 "제동 후 정지 위치 ≤ 경계"가 되는 최대 명령을 이분법으로 고른다.
       20편 가드는 지연 동안 현재 속도가 그대로 유지된다고 봤다 — 실제로는 대기 중인 양(+) 명령이
       계속 적용된다.
     - 가드 여유 자동 튜닝: 검증 표본(별도 시드 200 시나리오)에서 성공률 손실 3 %p 이내에서
       가장 조이는 guard_frac ∈ {0.8, 0.7, 0.6} 을 고른다.
     - 지연 +1틱 · +2틱 두 조건에서 before → 20편 방식(지연 여유만) → +예측 보상 → +대기명령
       가드 → +자동 튜닝 사다리로 비교한다.

실행:
    python3 experiments/physical_ai/constrained_recal.py --json reports/physical-ai-day21/run.json
    python3 experiments/physical_ai/gate21.py --json reports/physical-ai-day21/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

import numpy as np

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import nonlinear_closed_loop as N
    from experiments.physical_ai import guard_aware_drift as G
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 sys.path 에 넣는다
    _REPO = Path(__file__).resolve().parents[2]
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from experiments.physical_ai import nonlinear_closed_loop as N  # type: ignore
    from experiments.physical_ai import guard_aware_drift as G  # type: ignore  # 20편 모듈 — 읽기 전용 import

# ═══════════════════════════════════════════════════════════════════════════
# 0. 20편·19편에서 그대로 가져온 상수 + 21편 상수
# ═══════════════════════════════════════════════════════════════════════════

DT = N.DT
T_TICKS = N.T_TICKS
TARGET = N.TARGET
TOL = N.TOL
OVERSHOOT = N.OVERSHOOT
SETTLE_TICKS = N.SETTLE_TICKS
X_SIGMA = N.X_SIGMA
DELAY_TRUE = N.DELAY_TRUE
OBS_ALPHA = N.OBS_ALPHA
OBS_BETA = N.OBS_BETA
FF_PHI = N.FF_PHI
GLITCH_P = N.GLITCH_P_17
P_STALL_TICK = N.P_STALL_TICK
STALL_LO_MS = N.STALL_LO_MS
STALL_HI_MS = N.STALL_HI_MS
FRICTION_RANGE = N.FRICTION_RANGE
MASS_RANGE = N.MASS_RANGE
WEAR_RANGE = N.WEAR_RANGE
DELAY_MAX = N.DELAY_MAX
SIGMA0, SIGMA1, SIGMA2 = N.SIGMA0, N.SIGMA1, N.SIGMA2
_lugre_step = N._lugre_step
_task_outcome = N._task_outcome
DEPLOY_N = N.DEPLOY_N
T_DEL_BASE = float(G.T_DEL_BASE)  # 5틱 — 17편 감시의 최악 제어 지연 가정

VIOL_BOUND = TARGET + OVERSHOOT  # 0.515 m — 위반(오버슈트) 한도
GUARD_GROUP = 0.8  # 20편 가드 정지경계 여유 (0.5 + 0.8×0.015 = 0.512 m)

# 제약 CEM 설정 — 20편 재보정과 같은 예산(32 LHS × 고장 2벌 = 64 에피소드, 30세대 × 44개체)
TRAIN_N = G.TRAIN_N  # 32
TRAIN_STREAMS = G.TRAIN_SEEDS  # (600, 1600)
CEM_GENS, CEM_POP, CEM_ELITE = G.RECAL_GENS, G.RECAL_POP, G.RECAL_ELITE  # 30, 44, 9
WARM_SD = G.WARM_SD  # (0.7, 0.4, 0.2, 0.05)
MARGIN_PEN = G.MARGIN_PEN  # 40000 / m over guard boundary
VIOL_BUDGET = 0.01  # 1.0 % — 학습 루프에 명시한 위반율 상한
LAM0 = 5000.0
LAM_ETA = 50000.0

# 8벌 스트림 절제(복합 드리프트) — 제약 추정 표본 256 에피소드
ABL_SEEDS = (600, 1600, 2600, 3600, 4600, 5600, 6600, 7600)
ABL_GENS, ABL_POP = 20, 40

# 지연 드리프트 보상 설정
GUARD_GRID = (0.8, 0.7, 0.6)
AUTOTUNE_SUCCESS_TOL = 3.0  # 검증 성공률 손실 허용 %p
VAL_SEED = 7777  # 검증 표본 시드 (배포 2024 와 분리)
BIG_SEEDS = (2024, 7777, 31337, 5555, 8888)  # 1000 시나리오 확인 표본

CONDITIONS = {
    "wear1.6": {"wear": 1.6, "friction": 1.0, "extra_delay": 0},
    "fric1.5": {"wear": 1.0, "friction": 1.5, "extra_delay": 0},
    "wear1.6+fric1.5": {"wear": 1.6, "friction": 1.5, "extra_delay": 0},
    "delay+1": {"wear": 1.0, "friction": 1.0, "extra_delay": 1},
    "delay+2": {"wear": 1.0, "friction": 1.0, "extra_delay": 2},
}
PLANT_CONDS = ("wear1.6", "fric1.5", "wear1.6+fric1.5")
DELAY_CONDS = ("delay+1", "delay+2")


# ═══════════════════════════════════════════════════════════════════════════
# 1. 시뮬레이터 — 20편 G.simulate_episode + 예측 지평 보상 + 대기명령 가드
# ═══════════════════════════════════════════════════════════════════════════


def _fric_hat(v: float, monitor: N.MonitorConfig) -> float:
    if abs(v) > 1e-9:
        gf = monitor.mu_c_est + (monitor.mu_s_est - monitor.mu_c_est) * math.exp(
            -((v / monitor.v_s_est) ** 2)
        )
        return gf * (1.0 if v > 0 else -1.0)
    return 0.0


def _queue_rollout(
    x0: float,
    v0: float,
    useq: Sequence[float],
    monitor: N.MonitorConfig,
    mass_eff: float,
    mu_scale: float,
    a_brake: float,
) -> float:
    """대기 명령 열 useq 를 보수적 모델로 H틱 전개 → 제동 후 정지 위치 (m)."""
    x, v = x0, v0
    for u in useq:
        a = (
            monitor.g_est * u - monitor.b_est * v - mu_scale * _fric_hat(v, monitor)
        ) / mass_eff
        v += a * DT
        x += v * DT
    return x + (v * v) / (2.0 * a_brake) if v > 0 else x


def simulate_episode21(
    seed: int,
    policy: Sequence[float],
    theta: Sequence[float],
    mass: float,
    delay: int,
    monitor: N.MonitorConfig,
    drift: dict[str, float] | None = None,
    cycles: int = 1,
    onset_cycle: int = 10**6,
    faults: bool = True,
    t_del_ticks: float = T_DEL_BASE,
    lead_ticks: float = 0.0,
    qguard: bool = False,
    trace: bool = False,
) -> dict[str, Any]:
    """20편 simulate_episode 와 같은 시드 소비 순서.

    lead_ticks=0 · qguard=False 이면 20편 G.simulate_episode 와 결과가 같다.
      - lead_ticks : 관측 지연 예측 보상 — 제어 예측 지평을 DELAY_TRUE + lead_ticks 틱으로.
      - qguard     : 대기 명령 열 정지경계 가드 — H = round(t_del_ticks) 틱 대기 명령을
                     모델로 전개해 제동 후 정지 위치가 경계 이하가 되는 최대 명령을 고른다.
    """
    kp, kd, ki, ff = policy
    rng = random.Random(seed)
    drift = drift or {}
    wear = float(drift.get("wear", 1.0))
    fmult = float(drift.get("friction", 1.0))
    xdelay = int(drift.get("extra_delay", 0))
    cyc_out: list[dict[str, Any]] = []
    glitch_ticks = stall_ticks = watchdog_triggers = fallback_ticks = (
        guard_brake_ticks
    ) = 0
    tick_log: list[dict[str, Any]] = []

    for cyc in range(cycles):
        active = cyc >= onset_cycle
        w = wear if active else 1.0
        fm = fmult if active else 1.0
        xd = xdelay if active else 0
        g, b, muc, mus, vs, gap = (float(x) for x in theta)
        muc *= fm
        mus *= fm
        gap *= w

        q = v = z = x = 0.0
        xh = vh = 0.0
        integ = 0.0
        settle = 0
        settled_at: int | None = None
        max_x = 0.0
        h = DT / 2.0
        u_prev = 0.0
        in_fallback = False
        fresh_tick = -DELAY_TRUE
        last_meas = 0.0
        stall_until = -1
        in_stall = False
        xhist = [0.0]
        ucmds: list[float] = []
        H = int(round(t_del_ticks))
        boundary = TARGET + monitor.guard_frac * OVERSHOOT

        for k in range(T_TICKS):
            t = cyc * T_TICKS + k
            # 1) 측정 스톨 주입
            if (
                faults
                and not in_stall
                and t >= stall_until
                and rng.random() < P_STALL_TICK
            ):
                dur_ms = rng.uniform(STALL_LO_MS, STALL_HI_MS)
                stall_until = t + max(1, int(round(dur_ms / (DT * 1000.0))))
                in_stall = True
            if in_stall and t >= stall_until:
                in_stall = False
            # 2) 측정 — 정상이면 x_{k-2} 가 3 mm 잡음과 함께 도착, 스톨이면 마지막 값 동결
            fresh_now = False
            if k >= DELAY_TRUE and not in_stall:
                fresh_tick = k - DELAY_TRUE
                last_meas = xhist[k - DELAY_TRUE] + rng.gauss(0.0, X_SIGMA)
                fresh_now = True
            age_ms = (k - fresh_tick) * DT * 1000.0
            if not in_stall and k >= DELAY_TRUE:
                xh += vh * DT
                innov = last_meas - xh
                xh += OBS_ALPHA * innov
                vh += OBS_BETA * innov / DT
            else:
                f_hat = _fric_hat(vh, monitor)
                a_hat = (
                    monitor.g_est * u_prev - monitor.b_est * vh - f_hat
                ) / monitor.mass_est
                vh += a_hat * DT
                xh += vh * DT
            x_guard = xh + vh * DELAY_TRUE * DT  # 가드용 현재 위치 추정
            x_ctrl = xh + vh * (DELAY_TRUE + lead_ticks) * DT  # 제어용 — 지연 예측 보상
            e = TARGET - x_ctrl
            u_req = max(
                -1.0,
                min(1.0, kp * e - kd * vh + ki * integ + ff * math.tanh(e / FF_PHI)),
            )
            integ = max(-0.3, min(0.3, integ + e * DT))
            # 3) 명령 글리치 주입 (17편과 같은 0.4 % · 65 % 는 +1.0)
            if faults and rng.random() < GLITCH_P:
                u_req = 1.0 if rng.random() < 0.65 else -1.0
                glitch_ticks += 1
            # 4) 17편 안전 감시 — 리미터 · 정지경계 가드 · 워치독 폴백
            if monitor.watchdog and age_ms > monitor.watchdog_ms:
                if not in_fallback:
                    watchdog_triggers += 1
                in_fallback = True
                fallback_ticks += 1
            elif in_fallback and not in_stall:
                in_fallback = False
            if in_fallback:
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
                    if qguard:
                        prefix = []
                        for j in range(1, H):
                            idx_q = k + j - H
                            prefix.append(
                                ucmds[idx_q] if 0 <= idx_q < len(ucmds) else 0.0
                            )
                        mass_hi, mu_low = MASS_RANGE[1], FRICTION_RANGE[0]

                        def _feasible(u_try: float) -> bool:
                            return (
                                _queue_rollout(
                                    x_guard,
                                    vh,
                                    prefix + [u_try],
                                    monitor,
                                    mass_hi,
                                    mu_low,
                                    monitor.a_brake,
                                )
                                <= boundary
                            )

                        if not _feasible(u_cmd):
                            lo_u, hi_u = -1.0, u_cmd
                            if _feasible(lo_u):
                                for _ in range(7):
                                    mid = 0.5 * (lo_u + hi_u)
                                    if _feasible(mid):
                                        lo_u = mid
                                    else:
                                        hi_u = mid
                                u_cmd = lo_u
                            else:
                                u_cmd = -1.0
                            guard_brake_ticks += 1
                    else:
                        d = boundary - x_guard
                        t_del = t_del_ticks * DT
                        aa = monitor.a_brake
                        v_stop = max(
                            0.0,
                            -aa * t_del
                            + math.sqrt((aa * t_del) ** 2 + 2.0 * aa * max(0.0, d)),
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
                            guard_brake_ticks += 1
            u_cmd = max(-1.0, min(1.0, u_cmd))
            u_prev = u_cmd
            ucmds.append(u_cmd)
            # 5) 적용 명령 — 커미셔닝 파이프라인(delay+1틱) + 드리프트 지연 xd틱
            idx = k - (delay + 1 + xd)
            ua = ucmds[idx] if idx >= 0 else 0.0
            for _ in range(2):
                zn, zd = _lugre_step(v, z, h, muc, mus, vs)
                f = SIGMA0 * z + SIGMA1 * zd + SIGMA2 * v
                v += h * ((g * ua - b * v - f) / mass)
                z = zn
            q += DT * v
            dq = q - x
            if dq > gap:
                x = q - gap
            elif dq < -gap:
                x = q + gap
            xhist.append(x)
            max_x = max(max_x, x)
            if abs(TARGET - x) <= TOL:
                settle += 1
                if settle >= SETTLE_TICKS and settled_at is None:
                    settled_at = k + 1
            else:
                settle = 0
            if in_stall:
                stall_ticks += 1
            if trace and cyc == 0:
                tick_log.append(
                    {
                        "k": k,
                        "x": x,
                        "x_guard": x_guard,
                        "u_cmd": u_cmd,
                        "stall": in_stall,
                        "fallback": in_fallback,
                    }
                )
        cyc_out.append(
            {
                "cycle": cyc,
                "outcome": _task_outcome(x, max_x, settled_at),
                "max_x": max_x,
                "x_end": x,
                "settle_s": None if settled_at is None else settled_at * DT,
            }
        )
    out = {
        "cycles": cyc_out,
        "glitch_ticks": glitch_ticks,
        "stall_ticks": stall_ticks,
        "watchdog_triggers": watchdog_triggers,
        "fallback_ticks": fallback_ticks,
        "guard_brake_ticks": guard_brake_ticks,
    }
    if trace:
        out["trace"] = tick_log
    return out


def run_episodes21(
    policy: Sequence[float],
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float = T_DEL_BASE,
    lead_ticks: float = 0.0,
    qguard: bool = False,
    base_seed: int = 4000,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i, sc in enumerate(scenarios):
        m = simulate_episode21(
            base_seed + i,
            policy,
            sc["theta"],
            sc["mass"],
            sc["delay"],
            monitor,
            drift=None,
            cycles=1,
            faults=True,
            t_del_ticks=t_del_ticks,
            lead_ticks=lead_ticks,
            qguard=qguard,
        )
        c = m["cycles"][0]
        rows.append(
            {
                "outcome": c["outcome"],
                "max_x": c["max_x"],
                "x_end": c["x_end"],
                "settle_s": c["settle_s"],
                "violation": c["max_x"] > VIOL_BOUND,
                "glitch_ticks": m["glitch_ticks"],
                "stall_ticks": m["stall_ticks"],
                "watchdog_triggers": m["watchdog_triggers"],
                "fallback_ticks": m["fallback_ticks"],
                "guard_brake_ticks": m["guard_brake_ticks"],
            }
        )
    return rows


def summarize21(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    outs = {"success": 0, "overshoot": 0, "undershoot": 0, "timeout": 0}
    for r in rows:
        outs[r["outcome"]] += 1
    times = [r["settle_s"] for r in rows if r["settle_s"] is not None]
    viol = sum(1 for r in rows if r["violation"])
    return {
        "episodes": n,
        "success_pct": round(100.0 * outs["success"] / n, 1),
        "outcomes": outs,
        "violations": viol,
        "violation_pct": round(100.0 * viol / n, 1),
        "worst_x": round(max(r["max_x"] for r in rows), 4),
        "median_settle_s": round(statistics.median(times), 3) if times else None,
        "watchdog_triggers_total": sum(r["watchdog_triggers"] for r in rows),
        "fallback_ticks_total": sum(r["fallback_ticks"] for r in rows),
        "guard_brake_ticks_total": sum(r["guard_brake_ticks"] for r in rows),
        "glitch_ticks_total": sum(r["glitch_ticks"] for r in rows),
        "stall_ticks_total": sum(r["stall_ticks"] for r in rows),
        "episodes_with_glitch": sum(1 for r in rows if r["glitch_ticks"] > 0),
        "episodes_with_stall": sum(1 for r in rows if r["stall_ticks"] > 0),
    }


def evaluate(
    policy: Sequence[float],
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float = T_DEL_BASE,
    lead_ticks: float = 0.0,
    qguard: bool = False,
    base_seed: int = 4000,
) -> dict[str, Any]:
    return summarize21(
        run_episodes21(
            policy, scenarios, monitor, t_del_ticks, lead_ticks, qguard, base_seed
        )
    )


# ═══════════════════════════════════════════════════════════════════════════
# 2. 제약 CEM — 라그랑주 위반 예산을 학습 루프에 넣은 재보정
# ═══════════════════════════════════════════════════════════════════════════


def score_candidate21(
    policy: Sequence[float],
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float,
    seed_bases: Sequence[int] = TRAIN_STREAMS,
    margin_pen: float = MARGIN_PEN,
    viol_bound: float = VIOL_BOUND,
) -> tuple[float, float, int, int]:
    """20편 `_guard_score` 그대로 + 위반 건수 반환 → (perf, viol_rate, viol_count, n)."""
    tot = 0.0
    viol = 0
    n = 0
    boundary = TARGET + monitor.guard_frac * OVERSHOOT
    for sb in seed_bases:
        for i, sc in enumerate(scenarios):
            m = simulate_episode21(
                sb + i,
                policy,
                sc["theta"],
                sc["mass"],
                sc["delay"],
                monitor,
                drift=None,
                cycles=1,
                faults=True,
                t_del_ticks=t_del_ticks,
            )
            c = m["cycles"][0]
            mx = c["max_x"]
            if c["outcome"] == "success":
                tot += 100.0 - 20.0 * c["settle_s"]
            elif c["outcome"] == "overshoot":
                tot += -400.0 - 3000.0 * (mx - VIOL_BOUND)
            elif c["outcome"] == "undershoot":
                tot += -50.0 - 50.0 * (TARGET - c["x_end"])
            else:
                tot += -30.0
            tot -= margin_pen * max(0.0, mx - boundary)
            if mx > viol_bound:
                viol += 1
            n += 1
    return tot / n, viol / n, viol, n


def cem_constrained(
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float,
    init_mean: Sequence[float],
    init_sd: Sequence[float],
    seed: int = 7,
    gens: int = CEM_GENS,
    pop: int = CEM_POP,
    elite: int = CEM_ELITE,
    budget: float = VIOL_BUDGET,
    lam0: float = LAM0,
    lam_eta: float = LAM_ETA,
    seed_bases: Sequence[int] = TRAIN_STREAMS,
    verbose: bool = False,
) -> dict[str, Any]:
    """라그랑주 제약 CEM: J(p; λ) = perf(p) − λ·max(0, v(p) − B), 쌍대 상승 λ ← max(0, λ+η(v_elite−B)).

    · 제약을 만족(v ≤ B)하는 후보 중 perf 최고를 'best feasible'로 추적해 돌려준다.
    · 모든 개체가 제약을 어기면 가장 좋은 J 의 개체를 후보로 남긴다(이번 실행에서는 미발생).
    """
    rng = random.Random(seed)
    mean = [float(v) for v in init_mean]
    sd = [float(v) for v in init_sd]
    lo = [0.5, 0.05, 0.0, -0.6]
    hi = [25.0, 8.0, 25.0, 0.6]
    lam = lam0
    lam_hist: list[float] = []
    elite_v_hist: list[float] = []
    best_feas: tuple[float, float, list[float]] | None = None
    n_eps = 0

    def J_of(perf: float, v: float) -> float:
        return perf - lam * max(0.0, v - budget)

    last_cands: list[tuple[float, float, float, list[float]]] = []
    for gen in range(gens):
        cands: list[tuple[float, float, float, list[float]]] = []
        for _ in range(pop):
            p = [min(hi[i], max(lo[i], rng.gauss(mean[i], sd[i]))) for i in range(4)]
            perf, v, vc, n = score_candidate21(
                p, scenarios, monitor, t_del_ticks, seed_bases
            )
            n_eps = n
            cands.append((J_of(perf, v), perf, v, p))
        cands.sort(key=lambda z: -z[0])
        last_cands = cands
        el = [p for _, _, _, p in cands[:elite]]
        mean = [sum(p[i] for p in el) / len(el) for i in range(4)]
        sd = [max(0.03, statistics.pstdev([p[i] for p in el])) for i in range(4)]
        elite_v = [v for _, _, v, _ in cands[:elite]]
        v_el = sum(elite_v) / len(elite_v)
        elite_v_hist.append(round(v_el, 5))
        feas = [c for c in cands if c[2] <= budget]
        if feas:
            fb = max(feas, key=lambda c: c[1])
            if best_feas is None or fb[1] > best_feas[0]:
                best_feas = (fb[1], fb[2], fb[3])
        lam = max(0.0, lam + lam_eta * (v_el - budget))
        lam_hist.append(round(lam, 2))
        if verbose and (gen % 5 == 0 or gen == gens - 1):
            print(
                f"   gen {gen:2d} lam {lam:8.0f} topJ {cands[0][0]:7.1f} topPerf {cands[0][1]:6.1f} "
                f"topV {cands[0][2]:.4f} feas {len(feas):2d} pol {[round(x, 3) for x in cands[0][3]]}"
            )

    if best_feas is not None:
        perf, v, pol = best_feas
        feasible = True
    else:
        _, perf, v, pol = last_cands[0]
        feasible = False
    vc = int(round(v * n_eps))
    return {
        "policy": [round(float(x), 4) for x in pol],
        "feasible": bool(feasible),
        "train_perf": round(float(perf), 2),
        "train_viol_rate": round(float(v), 5),
        "train_viol_pct": round(100.0 * float(v), 2),
        "train_violations": vc,
        "train_episodes": int(n_eps),
        "lam_history": lam_hist,
        "elite_v_history": elite_v_hist,
        "lam_final": round(float(lam), 2),
        "lam_max": round(max(lam_hist + [lam0]), 1),
        "lam_positive_gens": int(sum(1 for x in lam_hist if x > 0)),
    }


def _cem_worker(task: dict[str, Any]) -> dict[str, Any]:
    """프로세스 풀에서 조건 하나의 제약 CEM 을 돌린다 (결정론적 — 조건별 고정 시드)."""
    sys.dont_write_bytecode = True
    t0 = time.time()
    cond = task["cond"]
    dr = CONDITIONS[cond]
    theta_new = task["theta_new"]
    sd_new = task["sd_new"]
    scs = G.train_scenarios(
        theta_new,
        sd_new,
        task["n_scen"],
        G.TRAIN_SEED if hasattr(G, "TRAIN_SEED") else 11,
        delay_offset=int(dr["extra_delay"]),
    )
    monitor = G.make_monitor(theta_new)
    out = cem_constrained(
        scs,
        monitor,
        T_DEL_BASE,
        init_mean=task["init_mean"],
        init_sd=task["init_sd"],
        seed=task["seed"],
        gens=task["gens"],
        pop=task["pop"],
        elite=CEM_ELITE,
        budget=VIOL_BUDGET,
        seed_bases=tuple(task["seed_bases"]),
        verbose=False,
    )
    out["condition"] = cond
    out["tag"] = task["tag"]
    out["config"] = {
        "n_scen": task["n_scen"],
        "seed_bases": list(task["seed_bases"]),
        "gens": task["gens"],
        "pop": task["pop"],
        "elite": CEM_ELITE,
        "seed": task["seed"],
        "budget": VIOL_BUDGET,
        "lam0": LAM0,
        "lam_eta": LAM_ETA,
        "margin_pen": MARGIN_PEN,
        "viol_bound": VIOL_BOUND,
        "init_mean": task["init_mean"],
        "init_sd": task["init_sd"],
    }
    out["seconds"] = round(time.time() - t0, 2)
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def _load_day20() -> dict[str, Any]:
    # 20편 run.json 은 gitignore 대상 reports/ 아래에 있다 — 20편 스크립트를 한 번 돌려 만든다
    repo_root = Path(__file__).resolve().parents[2]
    p = repo_root / "reports" / "physical-ai-day20" / "run.json"
    if not p.exists():
        raise FileNotFoundError(
            f"20편 run.json 없음: {p} — experiments/physical_ai/guard_aware_drift.py 를 먼저 실행할 것"
        )
    return json.loads(p.read_text(encoding="utf-8"))


def run_all(workers: int = 4) -> dict[str, Any]:
    t_all = time.time()
    timings: dict[str, float] = {}
    d20 = _load_day20()
    comm = G.commissioning_posterior()
    th0, sd0 = comm["theta_hat"], comm["sd"]
    mon0 = G.make_monitor(th0)
    raw0 = G.raw_monitor(th0)

    guard_policy = list(
        d20["guard_aware_dr"]["guard_aware_policy"]
    )  # [4.43, 2.5408, 0.7407, 0.0529]
    legacy_policy = list(d20["guard_aware_dr"]["legacy_policy"])
    dep = N.deployment_scenarios(DEPLOY_N)

    # ── A. 20편 재현 ────────────────────────────────────────────────────────
    t0 = time.time()
    repro: dict[str, Any] = {}
    for pname, pol in (("legacy", legacy_policy), ("guard_aware", guard_policy)):
        for mname, mon in (("raw", raw0), ("guard17", mon0)):
            s = evaluate(pol, dep, mon, T_DEL_BASE)
            repro[f"{pname}__{mname}"] = s
    before: dict[str, Any] = {}
    for cname, dr in CONDITIONS.items():
        dd = G.drifted_deployment(dep, dr)
        before[cname] = evaluate(guard_policy, dd, mon0, T_DEL_BASE)
    # day20 기록값 (재보정 after 4조건)
    rec20: dict[str, Any] = {}
    for cname in ("wear1.6", "fric1.5", "delay+1", "wear1.6+fric1.5"):
        r = d20["recalibration"][cname]
        rec20[cname] = {
            "policy": r["policy"],
            "delay_offset": r["delay_offset"],
            "monitor_new": r["monitor_new"],
            "retrained": r["retrained"],
            "before": {
                k: r["before"][k]
                for k in (
                    "success_pct",
                    "violation_pct",
                    "worst_x",
                    "median_settle_s",
                    "violations",
                    "outcomes",
                )
            },
            "after": {
                k: r["after"][k]
                for k in (
                    "success_pct",
                    "violation_pct",
                    "worst_x",
                    "median_settle_s",
                    "violations",
                    "outcomes",
                )
            },
        }
    timings["baseline_repro"] = round(time.time() - t0, 2)

    # ── B. 지연 오프셋 탐색 (delay+2 포함 5조건) + SysID 재식별 ─────────────
    t0 = time.time()
    theta_new_by_cond: dict[str, dict[str, Any]] = {}
    for cname, dr in CONDITIONS.items():
        theta_new_by_cond[cname] = G.sysid_retrigger(
            G.drifted_theta(dr["wear"], dr["friction"]), th0
        )
    sysid_out: dict[str, Any] = {}
    for cname, dr in CONDITIONS.items():
        sy = theta_new_by_cond[cname]
        th = sy["theta_hat"]
        twear = N.THETA_NL_TRUE[5] * dr["wear"]
        tmuc = N.THETA_NL_TRUE[2] * dr["friction"]
        tmus = N.THETA_NL_TRUE[3] * dr["friction"]
        sysid_out[cname] = {
            "theta_hat": th,
            "sd": sy["sd"],
            "sensor_delay_pick": sy["sensor_delay_pick"],
            "fit_rms_mm": sy["fit_rms_mm"],
            "gap_err_pct": round(abs(th[5] - twear) / twear * 100.0, 2),
            "muc_err_pct": round(abs(th[2] - tmuc) / tmuc * 100.0, 2),
            "mus_err_pct": round(abs(th[3] - tmus) / tmus * 100.0, 2),
        }
    delay_search: dict[str, Any] = {}
    for cname, dr in CONDITIONS.items():
        picks = {str(e): 0 for e in (0, 1, 2)}
        for sd in G.DET_SEEDS[:10]:
            m = G.simulate_episode(
                sd,
                guard_policy,
                N.THETA_NL_TRUE,
                1.0,
                0,
                mon0,
                drift=dr,
                cycles=G.MON_CYCLES,
                onset_cycle=G.MON_ONSET_CYCLE,
                faults=True,
                t_del_ticks=T_DEL_BASE,
            )
            e_hat, _ = G.estimate_delay_offset(
                m["traces"], [1, 2, 3], sysid_out[cname]["theta_hat"], delay=0
            )
            picks[str(e_hat)] += 1
        delay_search[cname] = {"picks": picks, "expected": int(dr["extra_delay"])}
    timings["sysid_delay_search"] = round(time.time() - t0, 2)

    # ── C. 제약 CEM 재보정 (마모 · 마찰 · 복합 + 8벌 절제) ─────────────────
    t0 = time.time()
    base_init_mean = guard_policy
    tasks: list[dict[str, Any]] = []
    for cname in PLANT_CONDS:
        tasks.append(
            {
                "tag": "main",
                "cond": cname,
                "theta_new": sysid_out[cname]["theta_hat"],
                "sd_new": sysid_out[cname]["sd"],
                "n_scen": TRAIN_N,
                "seed_bases": list(TRAIN_STREAMS),
                "gens": CEM_GENS,
                "pop": CEM_POP,
                "seed": 7,
                "init_mean": base_init_mean,
                "init_sd": list(WARM_SD),
            }
        )
    tasks.append(
        {
            "tag": "ablation_8stream",
            "cond": "wear1.6+fric1.5",
            "theta_new": sysid_out["wear1.6+fric1.5"]["theta_hat"],
            "sd_new": sysid_out["wear1.6+fric1.5"]["sd"],
            "n_scen": TRAIN_N,
            "seed_bases": list(ABL_SEEDS),
            "gens": ABL_GENS,
            "pop": ABL_POP,
            "seed": 7,
            "init_mean": base_init_mean,
            "init_sd": list(WARM_SD),
        }
    )
    cem_results: list[dict[str, Any]] = []
    if workers > 1:
        try:
            with ProcessPoolExecutor(max_workers=workers) as ex:
                cem_results = list(ex.map(_cem_worker, tasks))
        except Exception:  # 병렬이 막히면 순차로
            cem_results = [_cem_worker(t) for t in tasks]
    else:
        cem_results = [_cem_worker(t) for t in tasks]
    main_cem = {r["condition"]: r for r in cem_results if r["tag"] == "main"}
    abl_cem = next(r for r in cem_results if r["tag"] == "ablation_8stream")
    timings["constrained_cem"] = round(time.time() - t0, 2)

    # 큰 확인 표본 1000 시나리오
    big = []
    for sd_seed in BIG_SEEDS:
        big += N.deployment_scenarios(200, seed=sd_seed)

    def _mon_from_recorded(
        mn: dict[str, Any], gf: float = GUARD_GROUP
    ) -> N.MonitorConfig:
        return N.MonitorConfig(
            "recorded",
            g_est=mn["g_est"],
            b_est=mn["b_est"],
            mu_c_est=mn["mu_c_est"],
            mu_s_est=mn["mu_s_est"],
            v_s_est=mn["v_s_est"],
            gap_est=mn["gap_est"],
            guard_frac=gf,
        )

    constrained: dict[str, Any] = {}
    for cname in PLANT_CONDS:
        cem = main_cem[cname]
        dr = CONDITIONS[cname]
        theta_new = sysid_out[cname]["theta_hat"]
        mon_new = G.make_monitor(theta_new)
        dd = G.drifted_deployment(dep, dr)
        ddb = G.drifted_deployment(big, dr)
        after = evaluate(cem["policy"], dd, mon_new, T_DEL_BASE)
        after_big = evaluate(cem["policy"], ddb, mon_new, T_DEL_BASE)
        before_big = evaluate(guard_policy, ddb, mon0, T_DEL_BASE)
        d20_after_big = None
        if cname in rec20:
            r = rec20[cname]
            d20_after_big = evaluate(
                r["policy"],
                ddb,
                _mon_from_recorded(r["monitor_new"]),
                float(r["monitor_new"]["t_del_ticks"]),
            )
        constrained[cname] = {
            "cem": {
                k: v
                for k, v in cem.items()
                if k not in ("lam_history", "elite_v_history")
            },
            "lam_history": cem["lam_history"],
            "elite_v_history": cem["elite_v_history"],
            "policy": cem["policy"],
            "monitor_new": {
                "theta_hat": theta_new,
                "guard_frac": GUARD_GROUP,
                "t_del_ticks": T_DEL_BASE,
            },
            "before": {
                k: before[cname][k]
                for k in (
                    "success_pct",
                    "violation_pct",
                    "worst_x",
                    "median_settle_s",
                    "outcomes",
                )
            },
            "after": after,
            "before_big": {
                k: before_big[k] for k in ("success_pct", "violation_pct", "worst_x")
            },
            "after_big": {
                k: after_big[k] for k in ("success_pct", "violation_pct", "worst_x")
            },
            "day20_after": rec20[cname]["after"] if cname in rec20 else None,
            "day20_after_big": (
                {
                    k: d20_after_big[k]
                    for k in ("success_pct", "violation_pct", "worst_x")
                }
                if d20_after_big
                else None
            ),
        }
    # 8벌 절제 after
    dr_c = CONDITIONS["wear1.6+fric1.5"]
    mon_c = G.make_monitor(sysid_out["wear1.6+fric1.5"]["theta_hat"])
    abl_after = evaluate(
        abl_cem["policy"], G.drifted_deployment(dep, dr_c), mon_c, T_DEL_BASE
    )
    ablation = {
        "cem": {
            k: v
            for k, v in abl_cem.items()
            if k not in ("lam_history", "elite_v_history")
        },
        "policy": abl_cem["policy"],
        "after": abl_after,
    }

    # ── D. 지연 드리프트 보상 사다리 ───────────────────────────────────────
    t0 = time.time()
    delay_comp: dict[str, Any] = {}
    val_dep = N.deployment_scenarios(200, seed=VAL_SEED)
    for cname in DELAY_CONDS:
        dr = CONDITIONS[cname]
        e_hat = (
            int(delay_search[cname]["expected"])
            if delay_search[cname]["picks"][str(delay_search[cname]["expected"])] == 10
            else max(
                delay_search[cname]["picks"],
                key=lambda k: delay_search[cname]["picks"][k],
            )
        )
        e_hat = int(e_hat)
        theta_new = sysid_out[cname]["theta_hat"]
        mon_new = G.make_monitor(theta_new)
        dd = G.drifted_deployment(dep, dr)
        vv = G.drifted_deployment(val_dep, dr)
        tdel = T_DEL_BASE + e_hat
        lead = float(e_hat)

        def _summ(s: dict[str, Any]) -> dict[str, Any]:
            return {
                k: s[k]
                for k in (
                    "success_pct",
                    "violation_pct",
                    "worst_x",
                    "median_settle_s",
                    "violations",
                    "outcomes",
                    "guard_brake_ticks_total",
                    "watchdog_triggers_total",
                )
            }

        ladder = {
            "before": _summ(before[cname]),
            "day20_guard_margin_only": _summ(
                evaluate(guard_policy, dd, mon_new, tdel, 0.0, False)
            ),
            "plus_predictor_lead": _summ(
                evaluate(guard_policy, dd, mon_new, tdel, lead, False)
            ),
            "plus_qguard": _summ(evaluate(guard_policy, dd, mon_new, tdel, lead, True)),
        }
        # 가드 여유 자동 튜닝 — 검증 표본(seed 7777)에서 성공률 손실 3 %p 이내의 가장 조인 guard_frac
        val_grid: dict[str, Any] = {}
        for gf in GUARD_GRID:
            mon_g = N.MonitorConfig(
                "tune",
                g_est=theta_new[0],
                b_est=theta_new[1],
                mu_c_est=theta_new[2],
                mu_s_est=theta_new[3],
                v_s_est=theta_new[4],
                gap_est=theta_new[5],
                guard_frac=gf,
            )
            sv = evaluate(guard_policy, vv, mon_g, tdel, lead, True)
            val_grid[f"{gf:.1f}"] = {
                k: sv[k] for k in ("success_pct", "violation_pct", "worst_x")
            }
        best_val_succ = max(v["success_pct"] for v in val_grid.values())
        eligible = [
            float(g)
            for g, v in val_grid.items()
            if v["success_pct"] >= best_val_succ - AUTOTUNE_SUCCESS_TOL
        ]
        chosen_gf = min(eligible) if eligible else max(GUARD_GRID)
        mon_chosen = N.MonitorConfig(
            "tuned",
            g_est=theta_new[0],
            b_est=theta_new[1],
            mu_c_est=theta_new[2],
            mu_s_est=theta_new[3],
            v_s_est=theta_new[4],
            gap_est=theta_new[5],
            guard_frac=chosen_gf,
        )
        after = evaluate(guard_policy, dd, mon_chosen, tdel, lead, True)
        ladder["plus_guard_autotune"] = _summ(after)
        delay_comp[cname] = {
            "e_hat": e_hat,
            "lead_ticks": lead,
            "t_del_ticks": tdel,
            "validation": {
                "seed": VAL_SEED,
                "grid": val_grid,
                "best_success_pct": best_val_succ,
                "success_tol_pct": AUTOTUNE_SUCCESS_TOL,
                "chosen_guard_frac": chosen_gf,
            },
            "selected": {
                "guard_frac": chosen_gf,
                "t_del_ticks": tdel,
                "lead_ticks": lead,
                "qguard": True,
            },
            "ladder": ladder,
            "after": after,
        }
    timings["delay_compensation"] = round(time.time() - t0, 2)

    res = {
        "env": {
            "model": "nonlinear 1-D servo (LuGre friction + backlash play), partial observation",
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "cpu_count": os.cpu_count(),
            "machine": platform.machine(),
        },
        "constants": {
            "task": {
                "deadline_s": T_TICKS * DT,
                "target_m": TARGET,
                "tol_m": TOL,
                "overshoot_m": OVERSHOOT,
                "viol_bound_m": VIOL_BOUND,
                "settle_s": SETTLE_TICKS * DT,
                "delay_max_ticks": DELAY_MAX,
                "friction_range": list(FRICTION_RANGE),
                "mass_range": list(MASS_RANGE),
                "wear_range": list(WEAR_RANGE),
                "sensor_delay_ticks": DELAY_TRUE,
                "sensor_sigma_mm": 1000 * X_SIGMA,
            },
            "guard": {
                "v_cap": N.V_CAP_17,
                "v_min": N.V_MIN_17,
                "watchdog_ms": N.WATCHDOG_MS_17,
                "a_brake": N.A_BRAKE_17,
                "glitch_p": GLITCH_P,
                "stall_prob_per_tick": P_STALL_TICK,
                "stall_ms": [STALL_LO_MS, STALL_HI_MS],
                "guard_frac": GUARD_GROUP,
                "t_del_base_ticks": T_DEL_BASE,
            },
            "constrained_cem": {
                "scenarios": TRAIN_N,
                "fault_seeds": list(TRAIN_STREAMS),
                "episodes_per_candidate": TRAIN_N * len(TRAIN_STREAMS),
                "gens": CEM_GENS,
                "pop": CEM_POP,
                "elite": CEM_ELITE,
                "seed": 7,
                "warm_sd": list(WARM_SD),
                "margin_pen": MARGIN_PEN,
                "viol_budget": VIOL_BUDGET,
                "lam0": LAM0,
                "lam_eta": LAM_ETA,
                "score": "20편 _guard_score + λ·max(0, viol_rate − 1.0%)",
            },
            "ablation_8stream": {
                "fault_seeds": list(ABL_SEEDS),
                "episodes_per_candidate": TRAIN_N * len(ABL_SEEDS),
                "gens": ABL_GENS,
                "pop": ABL_POP,
            },
            "delay_compensation": {
                "guard_grid": list(GUARD_GRID),
                "autotune_success_tol_pct": AUTOTUNE_SUCCESS_TOL,
                "val_seed": VAL_SEED,
                "qguard_model": "rollout H=round(t_del) pending cmds, mass_eff=2.2, mu_scale=0.65, a_brake=0.95",
            },
            "big_check": {"scenario_seeds": list(BIG_SEEDS), "episodes": len(big)},
        },
        "commissioning": comm,
        "baseline20": {
            "repro": repro,
            "before": {
                k: {
                    kk: v[kk]
                    for kk in (
                        "success_pct",
                        "violation_pct",
                        "worst_x",
                        "median_settle_s",
                        "outcomes",
                    )
                }
                for k, v in before.items()
            },
            "recorded_after": rec20,
            "drift_sweep_delay2": next(
                s for s in d20["drift_sweep"]["levels"] if s["name"] == "delay+2"
            ),
        },
        "delay_search": delay_search,
        "sysid": sysid_out,
        "constrained_recal": {
            "conditions": constrained,
            "ablation_8stream_comb": ablation,
        },
        "delay_compensation": delay_comp,
        "timings": timings,
        "seconds": round(time.time() - t_all, 2),
    }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    res = run_all(workers=args.workers)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        json.dumps(
            {"seconds": res["seconds"], "timings": res["timings"]}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
