"""안전 감시 포함 DR 재학습 + 파라미터 드리프트 온라인 감지·자동 재보정 (로봇 QA #20).

19편은 비선형(백래시·LuGre 마찰) 1축 서보를 부분 관측(위치만·2틱 지연·3 mm 잡음)으로
식별하고 보정 DR 제어기를 만들었지만, 17편 안전 감시를 켜면 성공률이 73.0 % → 65.0 %로
떨어졌고(위반 9.0 % → 1.5 %), 유격 마모·마찰 증가 같은 운용 중 드리프트는 다루지 않았다.
20편은 그 두 가지를 잇는다.

  A. 감시 포함 DR — 학습 루프 안에 17편 안전 감시(속도 리미터·정지경계 가드·워치독)와
     글리치 0.4 %·측정 스톨 150~650 ms 고장 주입을 그대로 넣고 CEM 으로 정책을 다시
     학습한다. 감시 없이 학습한 19편 정책(기존 DR)과 비교한다.
  B. 파라미터 드리프트 — 유격 마모(×1.0→1.6), 마찰 증가(×1.0→1.5), 제어 지연 +1틱,
     그리고 마모+마찰 합계. 배포 시나리오 200개에 드리프트를 얹어 성공률·위반율·최악
     위치가 어떻게 무너지는지 잰다.
  C. 온라인 감지 — 커미셔닝 모델(θ̂0)로 명령 열을 재생한 예측과 측정의 잔차(패리티
     잔차)에 EWMA·CUSUM, 그리고 커미셔닝 사후분포에서 출발한 11상태 EKF 의 파라미터
     변화를 감시한다. 정상 60 에피소드(36,000틱)에서 오탐 0을 확인하고, 드리프트 시작
     0.02 s 틱 기준의 감지 지연을 잰다. 지연 +d틱 드리프트는 잔차 재생의 지연 가정을
     0/1/2틱으로 훑어 argmin 으로 찾는다.
  D. 자동 재보정 — 감지가 울리면 (1) 벤치 자극으로 SysID 를 다시 돌려(3회 평균) 새 사후
     분포를 얻고, (2) 잔차 재생으로 제어 지연 오프셋을 추정하고, (3) 새 사후분포에서
     뽑은 학습 시나리오로 감시 포함 DR(CEM)을 다시 학습하고, (4) 감시의 정지경계·추정
     파라미터·지연 여유(5+d틱)를 갱신해 재배포한다. 재보정 전/후를 같은 드리프트 배포
     200 시나리오에서 비교한다.

실행:
    python3 experiments/physical_ai/guard_aware_drift.py --json reports/physical-ai-day20/run.json
    python3 experiments/physical_ai/gate20.py --json reports/physical-ai-day20/run.json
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
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True  # 저장소를 읽기 전용으로만 쓴다 (__pycache__ 생성 금지)

import numpy as np

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import nonlinear_closed_loop as N
except ImportError:  # 저장소 밖에서 단독 실행할 때
    _REPO = Path(__file__).resolve().parents[2]
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from experiments.physical_ai import nonlinear_closed_loop as N  # type: ignore

# ═══════════════════════════════════════════════════════════════════════════
# 0. 19편·17편에서 그대로 가져온 상수
# ═══════════════════════════════════════════════════════════════════════════

DT = N.DT  # 0.02 s (50 Hz)
T_TICKS = N.T_TICKS  # 150틱 = 3.0 s
TARGET = N.TARGET  # 0.5 m
TOL = N.TOL  # ±5 mm
OVERSHOOT = N.OVERSHOOT  # +15 mm 초과 = 오버슈트(불변식 위반)
SETTLE_TICKS = N.SETTLE_TICKS  # 0.2 s 연속 정착
X_SIGMA = N.X_SIGMA  # 3 mm
DELAY_TRUE = N.DELAY_TRUE  # 센서 지연 2틱
OBS_ALPHA = N.OBS_ALPHA
OBS_BETA = N.OBS_BETA
FF_PHI = N.FF_PHI
GLITCH_P = N.GLITCH_P_17  # 0.004 / 틱
P_STALL_TICK = N.P_STALL_TICK  # 0.006 / 틱
STALL_LO_MS = N.STALL_LO_MS
STALL_HI_MS = N.STALL_HI_MS
FRICTION_RANGE = N.FRICTION_RANGE
MASS_RANGE = N.MASS_RANGE
WEAR_RANGE = N.WEAR_RANGE
DELAY_MAX = N.DELAY_MAX  # 배포 제어 지연 0~4틱
SIGMA0, SIGMA1, SIGMA2 = N.SIGMA0, N.SIGMA1, N.SIGMA2
DEPLOY_N = N.DEPLOY_N  # 200
_lugre_step = N._lugre_step
_task_outcome = N._task_outcome

GUARD_FRAC = 0.8  # 가드 정지경계 = 0.5 + 0.8×오버슈트 = 0.512 m (19편 그대로)
T_DEL_BASE = DELAY_MAX + 1  # 5틱 — 19편 감시의 최악 제어 지연 가정

# 감시 포함 DR 학습 설정 (19편 CEM 예산에서 출발해 넓혔다)
TRAIN_N = 32  # LHS 4요인 × 32 시나리오
TRAIN_SEEDS = (600, 1600)  # 고장(글리치·스톨) 스트림 2벌
CEM_GENS, CEM_POP, CEM_ELITE = 30, 44, 9
MARGIN_PEN = 40000.0  # 가드 정지경계(0.512 m) 초과 1 m 당 페널티
MARGIN_PEN_LEGACY = 12000.0  # 19편식 마진 페널티 (참고 비교용 아님 — 학습 표준)

# 드리프트 조건 4가지 (wear=유격 배수, friction=μc·μs 배수, extra_delay=제어 지연 가산 틱)
DRIFT_CONDS = (
    ("wear1.6", {"wear": 1.6, "friction": 1.0, "extra_delay": 0}),
    ("fric1.5", {"wear": 1.0, "friction": 1.5, "extra_delay": 0}),
    ("delay+1", {"wear": 1.0, "friction": 1.0, "extra_delay": 1}),
    ("wear1.6+fric1.5", {"wear": 1.6, "friction": 1.5, "extra_delay": 0}),
)

# 감지기 설정
MON_CYCLES = 4  # 4 × 150틱 = 600틱 = 12 s
MON_ONSET_CYCLE = 1  # 1번째 주기까지 정상, 2번째 주기(틱 150)부터 드리프트
DET_SEEDS = tuple(range(9000, 9060))  # 60 에피소드
EWMA_LAMBDA = 0.1
EWMA_THRESHOLD = 1.9  # |잔차|/σ EWMA (정상 최대 1.60 아래에 둔 문턱)
CUSUM_K = 1.0
CUSUM_THRESHOLD = 30.0  # 정상 최대 18.4 아래에 둔 문턱
EKF_PARAM_THRESHOLD_PCT = 10.0  # 커미셔닝 값 대비 상대변화 (정상 최대 7.3 %)

# 재보정 설정
SYSID_SEEDS = (7721, 7722, 7723)  # 벤치 자극 3회 평균
RECAL_SCENARIOS = TRAIN_N
RECAL_GENS, RECAL_POP, RECAL_ELITE = 30, 44, 9
WARM_SD = (0.7, 0.4, 0.2, 0.05)  # 직전 정책 주변의 CEM 탐색 폭


# ═══════════════════════════════════════════════════════════════════════════
# 1. 커미셔닝 사후분포 — 19편 run.json 의 posterior_nonlinear (시드 0) 재현
# ═══════════════════════════════════════════════════════════════════════════


def commissioning_posterior() -> dict[str, Any]:
    """19편 배치 SysID 의 시드 0 사후분포를 같은 시드(1000)로 다시 계산한다."""
    u = N.design_bench()
    x = N.simulate_nl(u, N.THETA_NL_TRUE)["x"]
    y = N.observe(x, N.DELAY_TRUE, random.Random(1000))

    def fn(uu, th):
        return N.simulate_nl(uu, th)["x"]

    fit = N.fit_with_delay(
        fn, N.THETA_NL_NOMINAL, u, y, (N.NL_BOUNDS_LO, N.NL_BOUNDS_HI)
    )
    th = fit["theta"]
    r = N._residual(fn, th, u, y, fit["delay"])
    cost = float(r @ r)
    se = N.param_se(fn, th, u, y, fit["delay"], cost)
    return {
        "theta_hat": [round(float(v), 6) for v in th],
        "sd": [round(float(v), 6) for v in se],
        "delay": int(fit["delay"]),
        "rms_mm": float(fit["rms_mm"]),
    }


# ═══════════════════════════════════════════════════════════════════════════
# 2. 시뮬레이터 — 19편 simulate_fault_episode 를 다중 주기·드리프트·추적용으로 확장
# ═══════════════════════════════════════════════════════════════════════════


def make_monitor(
    theta: Sequence[float], name: str = "guard17", **over: Any
) -> N.MonitorConfig:
    """SysID 사후분포 값으로 17편 안전 감시를 무장한다 (19편 MonitorConfig 그대로)."""
    kw: dict[str, Any] = dict(
        g_est=float(theta[0]),
        b_est=float(theta[1]),
        mu_c_est=float(theta[2]),
        mu_s_est=float(theta[3]),
        v_s_est=float(theta[4]),
        gap_est=float(theta[5]),
    )
    kw.update(over)
    return N.MonitorConfig(name, **kw)


def raw_monitor(theta: Sequence[float]) -> N.MonitorConfig:
    return N.MonitorConfig(
        "raw",
        limiter=False,
        stop_guard=False,
        watchdog=False,
        g_est=float(theta[0]),
        gap_est=float(theta[5]),
    )


def simulate_episode(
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
    t_del_ticks: float = float(T_DEL_BASE),
) -> dict[str, Any]:
    """다중 주기 폐루프 에피소드 — 0 → 0.5 m 과제를 cycles 번 반복하며 흔적을 남긴다.

    cycles=1, onset_cycle>=1 이면 19편 simulate_fault_episode 와 시드 소비 순서가 같다
    (검증: legacy 정책 × 200 배포 시나리오에서 19편 숫자 65.0 % · 1.5 % 재현).
    drift = {"wear":×, "friction":×, "extra_delay":틱} 은 cycle >= onset_cycle 부터 적용.
    """
    kp, kd, ki, ff = policy
    rng = random.Random(seed)
    drift = drift or {}
    wear = float(drift.get("wear", 1.0))
    fmult = float(drift.get("friction", 1.0))
    xdelay = int(drift.get("extra_delay", 0))
    d0 = delay + 1
    traces: dict[str, list[Any]] = {
        k: []
        for k in (
            "t",
            "cycle",
            "k",
            "x",
            "y",
            "fresh",
            "u_cmd",
            "u_app",
            "u_asm",
            "age_ms",
        )
    }
    cyc_out: list[dict[str, Any]] = []
    glitch_ticks = stall_ticks = watchdog_triggers = fallback_ticks = (
        guard_brake_ticks
    ) = 0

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
        guard_active = False
        fresh_tick = -DELAY_TRUE
        last_meas = 0.0
        stall_until = -1
        in_stall = False
        xhist = [0.0]
        ucmds: list[float] = []

        for k in range(T_TICKS):
            t = cyc * T_TICKS + k
            # 1) 측정 스톨 주입 (17편과 같은 확률·길이)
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
            x_pred = xh + vh * DELAY_TRUE * DT
            e = TARGET - x_pred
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
                    d = (TARGET + monitor.guard_frac * OVERSHOOT) - x_pred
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
                        guard_active = True
                        guard_brake_ticks += 1
                    else:
                        guard_active = False
            u_cmd = max(-1.0, min(1.0, u_cmd))
            u_prev = u_cmd
            ucmds.append(u_cmd)
            # 5) 적용 명령 — 커미셔닝 파이프라인(delay+1틱) + 드리프트 지연 xd틱
            idx = k - (delay + 1 + xd)
            ua = ucmds[idx] if idx >= 0 else 0.0
            idx0 = k - d0
            u_asm = ucmds[idx0] if idx0 >= 0 else 0.0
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
            traces["t"].append(t)
            traces["cycle"].append(cyc)
            traces["k"].append(k)
            traces["x"].append(x)
            traces["y"].append(last_meas if k >= DELAY_TRUE else None)
            traces["fresh"].append(bool(fresh_now))
            traces["u_cmd"].append(u_cmd)
            traces["u_app"].append(ua)
            traces["u_asm"].append(u_asm)
            traces["age_ms"].append(age_ms)
            max_x = max(max_x, x)
            if abs(TARGET - x) <= TOL:
                settle += 1
                if settle >= SETTLE_TICKS and settled_at is None:
                    settled_at = k + 1
            else:
                settle = 0
            if in_stall:
                stall_ticks += 1
        cyc_out.append(
            {
                "cycle": cyc,
                "outcome": _task_outcome(x, max_x, settled_at),
                "max_x": max_x,
                "x_end": x,
                "settle_s": None if settled_at is None else settled_at * DT,
            }
        )
    return {
        "cycles": cyc_out,
        "traces": traces,
        "glitch_ticks": glitch_ticks,
        "stall_ticks": stall_ticks,
        "watchdog_triggers": watchdog_triggers,
        "fallback_ticks": fallback_ticks,
        "guard_brake_ticks": guard_brake_ticks,
    }


def run_episodes(
    policy: Sequence[float],
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float = float(T_DEL_BASE),
    base_seed: int = 4000,
) -> list[dict[str, Any]]:
    """배포 시나리오마다 1주기 과제(글리치·스톨 포함)를 돌려 에피소드 요약을 모은다."""
    rows: list[dict[str, Any]] = []
    for i, sc in enumerate(scenarios):
        m = simulate_episode(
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
        )
        c = m["cycles"][0]
        rows.append(
            {
                "outcome": c["outcome"],
                "max_x": c["max_x"],
                "x_end": c["x_end"],
                "settle_s": c["settle_s"],
                "violation": c["max_x"] > TARGET + OVERSHOOT,
                "glitch_ticks": m["glitch_ticks"],
                "stall_ticks": m["stall_ticks"],
                "watchdog_triggers": m["watchdog_triggers"],
                "fallback_ticks": m["fallback_ticks"],
                "guard_brake_ticks": m["guard_brake_ticks"],
            }
        )
    return rows


def summarize(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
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


# ═══════════════════════════════════════════════════════════════════════════
# 3. 드리프트 시나리오 헬퍼
# ═══════════════════════════════════════════════════════════════════════════


def drifted_theta(
    wear: float = 1.0, friction: float = 1.0, theta: Sequence[float] = N.THETA_NL_TRUE
) -> tuple[float, ...]:
    g, b, muc, mus, vs, gap = theta
    return (g, b, muc * friction, mus * friction, vs, gap * wear)


def drift_scenario(
    sc: dict[str, Any], wear: float = 1.0, friction: float = 1.0, extra_delay: int = 0
) -> dict[str, Any]:
    g, b, muc, mus, vs, gap = sc["theta"]
    return {
        "theta": (g, b, muc * friction, mus * friction, vs, gap * wear),
        "mass": sc["mass"],
        "delay": int(sc["delay"]) + int(extra_delay),
    }


def drifted_deployment(
    dep: Sequence[dict[str, Any]], drift: dict[str, Any]
) -> list[dict[str, Any]]:
    return [
        drift_scenario(
            sc,
            drift.get("wear", 1.0),
            drift.get("friction", 1.0),
            drift.get("extra_delay", 0),
        )
        for sc in dep
    ]


# ═══════════════════════════════════════════════════════════════════════════
# 4. 감시 포함 DR — 학습 루프에 17편 감시·고장 주입을 넣은 CEM
# ═══════════════════════════════════════════════════════════════════════════


def train_scenarios(
    theta: Sequence[float],
    sd: Sequence[float],
    n: int = TRAIN_N,
    seed: int = 11,
    delay_offset: int = 0,
) -> list[dict[str, Any]]:
    """SysID 사후분포 N(θ̂, sd) × 배포 4요인 LHS — 19편 _train_scenarios('dr_sysid_nl') 와 같은 분포."""
    rng = random.Random(seed)
    cols: list[list[float]] = []
    for _ in range(4):
        perm = list(range(n))
        rng.shuffle(perm)
        cols.append([(perm[i] + rng.random()) / n for i in range(n)])
    out: list[dict[str, Any]] = []
    for i in range(n):
        af, ap, al, aw = cols[0][i], cols[1][i], cols[2][i], cols[3][i]
        th = tuple(
            max(1e-4, rng.gauss(float(theta[k]), float(sd[k]))) for k in range(6)
        )
        sc = N.deploy_scenario_nl(th, af, ap, al, aw)
        out.append(
            {
                "theta": tuple(sc[:6]),
                "mass": float(sc[6]),
                "delay": int(sc[7]) + int(delay_offset),
            }
        )
    return out


def _guard_score(
    policy: Sequence[float],
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float,
    seed_bases: Sequence[int] = TRAIN_SEEDS,
    margin_pen: float = MARGIN_PEN,
) -> float:
    """감시 포함 폐루프 점수 — 성공은 빠를수록, 오버슈트·언더슈트·타임아웃은 감점,
    가드 정지경계(0.512 m) 초과분에는 1 m 당 margin_pen 페널티."""
    tot = 0.0
    n = 0
    for sb in seed_bases:
        for i, sc in enumerate(scenarios):
            m = simulate_episode(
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
            if c["outcome"] == "success":
                tot += 100.0 - 20.0 * c["settle_s"]
            elif c["outcome"] == "overshoot":
                tot += -400.0 - 3000.0 * (c["max_x"] - TARGET - OVERSHOOT)
            elif c["outcome"] == "undershoot":
                tot += -50.0 - 50.0 * (TARGET - c["x_end"])
            else:
                tot += -30.0
            tot -= margin_pen * max(0.0, c["max_x"] - (TARGET + GUARD_FRAC * OVERSHOOT))
            n += 1
    return tot / n


def cem_guard_aware(
    scenarios: Sequence[dict[str, Any]],
    monitor: N.MonitorConfig,
    t_del_ticks: float,
    init_mean: Sequence[float],
    init_sd: Sequence[float],
    seed: int = 7,
    gens: int = CEM_GENS,
    pop: int = CEM_POP,
    elite: int = CEM_ELITE,
    seed_bases: Sequence[int] = TRAIN_SEEDS,
    margin_pen: float = MARGIN_PEN,
) -> tuple[list[float], float]:
    """교차 엔트로피법 — 감시·고장이 들어간 점수로 정책 4개 (kp, kd, ki, ff) 를 탐색한다."""
    rng = random.Random(seed)
    mean = [float(v) for v in init_mean]
    sd = [float(v) for v in init_sd]
    lo = [0.5, 0.05, 0.0, -0.6]
    hi = [25.0, 8.0, 25.0, 0.6]
    best = (
        _guard_score(mean, scenarios, monitor, t_del_ticks, seed_bases, margin_pen),
        list(mean),
    )
    for _ in range(gens):
        cands = []
        for _ in range(pop):
            p = [min(hi[i], max(lo[i], rng.gauss(mean[i], sd[i]))) for i in range(4)]
            cands.append(
                (
                    _guard_score(
                        p, scenarios, monitor, t_del_ticks, seed_bases, margin_pen
                    ),
                    p,
                )
            )
        cands.sort(key=lambda z: -z[0])
        el = [p for _, p in cands[:elite]]
        mean = [sum(p[i] for p in el) / len(el) for i in range(4)]
        sd = [max(0.03, statistics.pstdev([p[i] for p in el])) for i in range(4)]
        if cands[0][0] > best[0]:
            best = (cands[0][0], cands[0][1])
    return [round(float(v), 4) for v in best[1]], round(float(best[0]), 2)


# ═══════════════════════════════════════════════════════════════════════════
# 5. 온라인 드리프트 감지 — 패리티 잔차 EWMA·CUSUM + EKF 파라미터 변화
# ═══════════════════════════════════════════════════════════════════════════


def residual_series(
    traces: dict[str, list[Any]],
    theta_ref: Sequence[float],
    cycles: int,
    delay: int = 0,
    delay_offset: int = 0,
) -> list[tuple[int, float]]:
    """패리티 잔차 — 커미셔닝 모델(θ_ref)에 가정한 명령 열 u_asm 을 넣어 재생한 위치와
    측정 y 를 비교한다. 반환: (전역 틱, |r|/σ) — 신선한 측정이 있는 틱만."""
    out: list[tuple[int, float]] = []
    shift = delay + 1 + delay_offset
    for cyc in range(cycles):
        idx = [i for i, t in enumerate(traces["t"]) if traces["cycle"][i] == cyc]
        uc = [traces["u_cmd"][i] for i in idx]
        us = [uc[k - shift] if k - shift >= 0 else 0.0 for k in range(len(idx))]
        sim = N.simulate_nl(us, theta_ref)["x"]  # sim[j] = x_j
        for k, i in enumerate(idx):
            if traces["fresh"][i] and k >= 2:
                r_mm = (traces["y"][i] - sim[k - 2]) * 1000.0
                out.append((int(traces["t"][i]), abs(r_mm) / (X_SIGMA * 1000.0)))
    return out


def ewma_cusum(
    series: Sequence[tuple[int, float]], lam: float = EWMA_LAMBDA, kc: float = CUSUM_K
) -> list[tuple[int, float, float]]:
    e = 0.0
    s = 0.0
    out: list[tuple[int, float, float]] = []
    for t, z in series:
        e = lam * z + (1.0 - lam) * e
        s = max(0.0, s + z - kc)
        out.append((t, e, s))
    return out


# 11상태 EKF 상수 (19편 run_online 과 같은 값)
_NF = 11
_EPS = np.array([1e-5, 1e-4, 1e-6, 1e-6, 1e-6, 1e-4, 1e-4, 1e-5, 1e-5, 1e-5, 1e-6])
_Q_DIAG = np.array(
    [1e-12, 0.004**2, 1e-4**2, 0.0, 0.0, 1e-6, 1e-6, 1e-6, 1e-6, 1e-7, 1e-9]
)
_P0_STATE = np.array([1e-12, 1e-4, 1e-6, 1e-12, 1e-12])
_R_MEAS = X_SIGMA**2
_H = np.zeros(_NF)
_H[4] = 1.0


def ekf_param_series(
    traces: dict[str, list[Any]],
    theta0: Sequence[float],
    sd0: Sequence[float],
    cycles: int,
) -> list[tuple[int, list[float]]]:
    """커미셔닝 사후분포(θ̂0, P0=sd0²)에서 출발한 11상태 EKF.

    주기가 바뀔 때 상태(q,v,z,x_{t-1},x_{t-2})만 0 으로 되돌리고 공분산 P 는 이어 간다.
    반환: (전역 틱, 파라미터 6개의 커미셔닝 대비 상대변화 %)."""
    th0 = np.array(theta0, dtype=float)
    P = np.diag(np.concatenate([_P0_STATE, np.array(sd0, dtype=float) ** 2]))
    Q = np.diag(_Q_DIAG)
    out: list[tuple[int, list[float]]] = []
    for cyc in range(cycles):
        idx = [i for i, t in enumerate(traces["t"]) if traces["cycle"][i] == cyc]
        s = np.concatenate([np.zeros(5), th0]).astype(float)
        for k in range(1, len(idx)):
            i = idx[k]
            ut = traces["u_asm"][idx[k - 1]]
            sp = N._f_state(s, ut)
            F = np.zeros((_NF, _NF))
            for j in range(_NF):
                sx = s.copy()
                sx[j] += _EPS[j]
                F[:, j] = (N._f_state(sx, ut) - sp) / _EPS[j]
            Pp = F @ P @ F.T + Q
            yk = traces["y"][i] if traces["fresh"][i] else None
            if yk is not None:
                inn = yk - sp[4]
                S = float(_H @ Pp @ _H.T) + _R_MEAS
                K = Pp @ _H / S
                s = sp + K * inn
                P = (np.eye(_NF) - np.outer(K, _H)) @ Pp
            else:
                s = sp
                P = Pp
            rel = [float((s[5 + j] - th0[j]) / th0[j] * 100.0) for j in range(6)]
            out.append((int(traces["t"][i]), rel))
    return out


def estimate_delay_offset(
    traces: dict[str, list[Any]],
    cycles_sel: Sequence[int],
    theta: Sequence[float],
    delay: int = 0,
    cands: Sequence[int] = (0, 1, 2),
) -> tuple[int, dict[str, float]]:
    """잔차 재생 RMS 가 최소가 되는 제어 지연 오프셋(틱)을 고른다."""
    out: dict[str, float] = {}
    for e in cands:
        sq: list[float] = []
        for cyc in cycles_sel:
            idx = [i for i, t in enumerate(traces["t"]) if traces["cycle"][i] == cyc]
            uc = [traces["u_cmd"][i] for i in idx]
            shift = delay + 1 + int(e)
            us = [uc[k - shift] if k - shift >= 0 else 0.0 for k in range(len(idx))]
            sim = N.simulate_nl(us, theta)["x"]
            for k, i in enumerate(idx):
                if traces["fresh"][i] and k >= 2:
                    sq.append((traces["y"][i] - sim[k - 2]) ** 2)
        out[str(int(e))] = round(
            1000.0 * math.sqrt(sum(sq) / len(sq)) if sq else 0.0, 3
        )
    best = min(out, key=lambda k: out[k])
    return int(best), out


# ═══════════════════════════════════════════════════════════════════════════
# 6. 자동 재보정 — SysID 리트리거 + 지연 오프셋 + 감시 포함 DR 재학습
# ═══════════════════════════════════════════════════════════════════════════


def sysid_retrigger(
    theta_true: Sequence[float],
    theta_prev: Sequence[float],
    seeds: Sequence[int] = SYSID_SEEDS,
    iters: int = 40,
) -> dict[str, Any]:
    """벤치 자극 3회 평균으로 비선형 SysID 재실행 — 직전 사후분포 평균에서 따뜻하게 출발."""
    u = N.design_bench()
    ys = [
        N.observe(N.simulate_nl(u, theta_true)["x"], DELAY_TRUE, random.Random(s))
        for s in seeds
    ]

    def fn(uu, th):
        return N.simulate_nl(uu, th)["x"]

    def resid(th: Sequence[float]) -> np.ndarray:
        return np.concatenate([N._residual(fn, th, u, y, DELAY_TRUE) for y in ys])

    th = [float(v) for v in theta_prev]
    lo, hi = N.NL_BOUNDS_LO, N.NL_BOUNDS_HI
    r = resid(th)
    cost = float(r @ r)
    lam = 1e-3
    for _ in range(iters):
        J = np.zeros((len(r), 6))
        for k in range(6):
            h = max(1e-5, abs(th[k]) * 1e-3)
            t2 = th[:]
            t2[k] += h
            J[:, k] = (resid(t2) - r) / h
        A = J.T @ J
        try:
            step = np.linalg.solve(
                A + lam * np.diag([A[i, i] + 1e-12 for i in range(6)]), -J.T @ r
            )
        except np.linalg.LinAlgError:
            break
        cand = [min(hi[i], max(lo[i], th[i] + float(step[i]))) for i in range(6)]
        rc = resid(cand)
        cc = float(rc @ rc)
        if cc < cost:
            if cost - cc < 1e-12:
                th, r, cost = cand, rc, cc
                break
            th, r, cost = cand, rc, cc
            lam = max(lam * 0.5, 1e-8)
        else:
            lam *= 4.0
            if lam > 1e12:
                break
    # 3회 평균 데이터의 표준오차
    J = np.zeros((len(r), 6))
    for k in range(6):
        h = max(1e-5, abs(th[k]) * 1e-3)
        t2 = th[:]
        t2[k] += h
        J[:, k] = (resid(t2) - r) / h
    s2 = cost / max(1, len(r) - 6)
    cov = np.linalg.inv(J.T @ J + 1e-12 * np.eye(6)) * s2
    se = [float(math.sqrt(max(0.0, cov[k, k]))) for k in range(6)]
    # 센서 지연 격자 확인 — 첫 번째 시도에서 지연 선택이 2틱 그대로인지
    fit1 = N.fit_with_delay(fn, theta_prev, u, ys[0], (N.NL_BOUNDS_LO, N.NL_BOUNDS_HI))
    return {
        "theta_hat": [round(float(v), 6) for v in th],
        "sd": [round(float(v), 6) for v in se],
        "rms_mm_noise_floor": round(1000.0 * X_SIGMA, 3),
        "fit_rms_mm": round(1000.0 * math.sqrt(cost / len(r)), 3),
        "sensor_delay_pick": int(fit1["delay"]),
        "trials": len(seeds),
    }


def recalibrate(
    name: str,
    drift: dict[str, Any],
    theta_hat0: Sequence[float],
    sd0: Sequence[float],
    mon0: N.MonitorConfig,
    policy_base: Sequence[float],
    dep_drifted: Sequence[dict[str, Any]],
    before: dict[str, Any],
    detect_trace: dict[str, Any],
    delay0: int = 0,
) -> dict[str, Any]:
    """감지가 울린 드리프트 조건 하나를 SysID 리트리거 → 지연 오프셋 → 감시 포함 DR 재학습으로 재보정."""
    t0 = time.time()
    theta_drift = drifted_theta(drift.get("wear", 1.0), drift.get("friction", 1.0))
    sysid = sysid_retrigger(theta_drift, theta_hat0)
    th_new = sysid["theta_hat"]
    sd_new = sysid["sd"]
    # 지연 오프셋 — 감지 뒤의 주기(1~3) 잔차 재생으로 0/1/2틱 중 고른다
    e_hat, rmses = estimate_delay_offset(detect_trace, [1, 2, 3], th_new, delay0)
    mon_new = make_monitor(th_new)
    t_del_new = float(T_DEL_BASE + e_hat)
    is_delay_only = (
        abs(drift.get("wear", 1.0) - 1.0) < 1e-9
        and abs(drift.get("friction", 1.0) - 1.0) < 1e-9
        and drift.get("extra_delay", 0) > 0
    )
    out: dict[str, Any] = {
        "name": name,
        "drift": dict(drift),
        "before": before,
        "sysid_retrigger": sysid,
        "delay_offset": e_hat,
        "delay_rms_mm": rmses,
        "monitor_new": {
            "g_est": th_new[0],
            "b_est": th_new[1],
            "mu_c_est": th_new[2],
            "mu_s_est": th_new[3],
            "v_s_est": th_new[4],
            "gap_est": th_new[5],
            "t_del_ticks": t_del_new,
            "guard_frac": GUARD_FRAC,
        },
        "retrained": not is_delay_only,
    }
    if is_delay_only:
        # 플랜트 파라미터가 변하지 않았다(θ̂_new ≈ θ̂0) — DR 재학습 없이 감시 지연 여유만 늘린다
        pol_new = list(policy_base)
        out["policy"] = pol_new
        out["train_score"] = None
    else:
        scs = train_scenarios(th_new, sd_new, RECAL_SCENARIOS, 11, delay_offset=e_hat)
        pol_new, score = cem_guard_aware(
            scs,
            mon_new,
            t_del_new,
            init_mean=policy_base,
            init_sd=WARM_SD,
            seed=7,
            gens=RECAL_GENS,
            pop=RECAL_POP,
            elite=RECAL_ELITE,
            seed_bases=TRAIN_SEEDS,
            margin_pen=MARGIN_PEN,
        )
        out["policy"] = pol_new
        out["train_score"] = score
    rows = run_episodes(pol_new, dep_drifted, mon_new, t_del_ticks=t_del_new)
    out["after"] = summarize(rows)
    out["seconds"] = round(time.time() - t0, 2)
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 7. 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all() -> dict[str, Any]:
    t_all = time.time()
    timings: dict[str, float] = {}

    # ── 커미셔닝 사후분포 (19편 시드 0 재현) ────────────────────────────────
    t0 = time.time()
    comm = commissioning_posterior()
    theta_hat0, sd0 = comm["theta_hat"], comm["sd"]
    mon0 = make_monitor(theta_hat0)
    raw0 = raw_monitor(theta_hat0)
    dep = N.deployment_scenarios(DEPLOY_N)
    timings["commissioning"] = round(time.time() - t0, 2)

    # ── A. 기존 DR(19편 정책) 재현 + 감시 포함 DR 학습 ─────────────────────
    t0 = time.time()
    train16 = N._train_scenarios(
        "dr_sysid_nl", {}, {"theta_hat": theta_hat0, "sd": sd0}
    )
    legacy_policy = N.cem_policy(train16, seed=7)
    train32 = train_scenarios(theta_hat0, sd0, TRAIN_N, 11, delay_offset=0)
    guard_policy, guard_score = cem_guard_aware(
        train32,
        mon0,
        float(T_DEL_BASE),
        init_mean=[6.0, 2.0, 1.0, 0.0],
        init_sd=[4.0, 1.2, 3.0, 0.25],
        seed=7,
        gens=CEM_GENS,
        pop=CEM_POP,
        elite=CEM_ELITE,
        seed_bases=TRAIN_SEEDS,
        margin_pen=MARGIN_PEN,
    )
    timings["training"] = round(time.time() - t0, 2)

    t0 = time.time()
    cl = {}
    for pname, pol in (("legacy", legacy_policy), ("guard_aware", guard_policy)):
        for mname, mon in (("raw", raw0), ("guard17", mon0)):
            cl[f"{pname}__{mname}"] = summarize(run_episodes(pol, dep, mon))
    timings["closed_loop_eval"] = round(time.time() - t0, 2)

    # ── B. 드리프트 스윕 (감시 포함 DR + 17편 감시) ─────────────────────────
    t0 = time.time()
    sweep_levels = [
        ("nominal", {"wear": 1.0, "friction": 1.0, "extra_delay": 0}),
        ("wear1.2", {"wear": 1.2, "friction": 1.0, "extra_delay": 0}),
        ("wear1.4", {"wear": 1.4, "friction": 1.0, "extra_delay": 0}),
        ("wear1.6", {"wear": 1.6, "friction": 1.0, "extra_delay": 0}),
        ("fric1.25", {"wear": 1.0, "friction": 1.25, "extra_delay": 0}),
        ("fric1.5", {"wear": 1.0, "friction": 1.5, "extra_delay": 0}),
        ("delay+1", {"wear": 1.0, "friction": 1.0, "extra_delay": 1}),
        ("delay+2", {"wear": 1.0, "friction": 1.0, "extra_delay": 2}),
        ("wear1.6+fric1.5", {"wear": 1.6, "friction": 1.5, "extra_delay": 0}),
        ("all(w1.6,f1.5,d+1)", {"wear": 1.6, "friction": 1.5, "extra_delay": 1}),
    ]
    sweep = []
    for sname, dr in sweep_levels:
        rows = run_episodes(guard_policy, drifted_deployment(dep, dr), mon0)
        s = summarize(rows)
        s["name"] = sname
        s["drift"] = dr
        sweep.append(s)
    timings["drift_sweep"] = round(time.time() - t0, 2)

    # ── C. 온라인 감지 (정상 + 드리프트 4조건 × 60 에피소드) ────────────────
    t0 = time.time()
    det_conds = [("nominal", {"wear": 1.0, "friction": 1.0, "extra_delay": 0})] + list(
        DRIFT_CONDS
    )
    det_episodes: dict[str, list[dict[str, Any]]] = {}
    det_traces0: dict[str, dict[str, Any]] = {}
    for cname, dr in det_conds:
        eps = []
        for sd in DET_SEEDS:
            m = simulate_episode(
                sd,
                guard_policy,
                N.THETA_NL_TRUE,
                1.0,
                0,
                mon0,
                drift=dr,
                cycles=MON_CYCLES,
                onset_cycle=MON_ONSET_CYCLE,
                faults=True,
                t_del_ticks=float(T_DEL_BASE),
            )
            tr = m["traces"]
            # 잔차 EWMA/CUSUM
            ser = residual_series(tr, theta_hat0, MON_CYCLES, delay=0, delay_offset=0)
            ec = ewma_cusum(ser)
            max_e = max((e for _, e, _ in ec), default=0.0)
            max_s = max((s for _, _, s in ec), default=0.0)
            onset = MON_ONSET_CYCLE * T_TICKS
            first_e = next(
                (t - onset for t, e, _ in ec if t >= onset and e >= EWMA_THRESHOLD),
                None,
            )
            first_s = next(
                (t - onset for t, _, s in ec if t >= onset and s >= CUSUM_THRESHOLD),
                None,
            )
            # EKF 파라미터 변화 (틱 >= onset 구간의 파라미터별 최대 상대변화 %)
            ek = ekf_param_series(tr, theta_hat0, sd0, MON_CYCLES)
            sub = [r for t, r in ek if t >= onset]
            per_param = [max(abs(r[j]) for r in sub) for j in range(6)]
            first_p = next(
                (
                    t - onset
                    for t, r in ek
                    if t >= onset and max(abs(v) for v in r) >= EKF_PARAM_THRESHOLD_PCT
                ),
                None,
            )
            eps.append(
                {
                    "seed": sd,
                    "max_ewma": round(max_e, 3),
                    "max_cusum": round(max_s, 2),
                    "ewma_delay": first_e,
                    "cusum_delay": first_s,
                    "ekf_param_max_rel_pct": [round(v, 2) for v in per_param],
                    "ekf_max_rel_pct": round(max(per_param), 2),
                    "ekf_delay": first_p,
                }
            )
            if sd == DET_SEEDS[0]:
                det_traces0[cname] = tr
        det_episodes[cname] = eps
    timings["detection"] = round(time.time() - t0, 2)

    def _det_summary(eps: Sequence[dict[str, Any]], is_nominal: bool) -> dict[str, Any]:
        n = len(eps)
        ew = [e["ewma_delay"] for e in eps if e["ewma_delay"] is not None]
        cu = [e["cusum_delay"] for e in eps if e["cusum_delay"] is not None]
        ek = [e["ekf_delay"] for e in eps if e["ekf_delay"] is not None]
        rels = [e["ekf_max_rel_pct"] for e in eps]
        out = {
            "episodes": n,
            "ticks": MON_CYCLES * T_TICKS,
            "max_ewma_median": round(statistics.median(e["max_ewma"] for e in eps), 3),
            "max_ewma_max": round(max(e["max_ewma"] for e in eps), 3),
            "max_cusum_median": round(
                statistics.median(e["max_cusum"] for e in eps), 2
            ),
            "max_cusum_max": round(max(e["max_cusum"] for e in eps), 2),
            "ewma_false_alarms": int(sum(1 for e in eps if e["ewma_delay"] is not None))
            if is_nominal
            else None,
            "cusum_false_alarms": int(
                sum(1 for e in eps if e["cusum_delay"] is not None)
            )
            if is_nominal
            else None,
            "ewma_detect_pct": round(100.0 * len(ew) / n, 1),
            "ewma_delay_median_ticks": statistics.median(ew) if ew else None,
            "ewma_delay_p90_ticks": sorted(ew)[int(0.9 * len(ew)) - 1] if ew else None,
            "cusum_detect_pct": round(100.0 * len(cu) / n, 1),
            "cusum_delay_median_ticks": statistics.median(cu) if cu else None,
            "cusum_delay_p90_ticks": sorted(cu)[int(0.9 * len(cu)) - 1] if cu else None,
            "ekf_param_max_rel_pct_median": round(statistics.median(rels), 2),
            "ekf_param_max_rel_pct_p90": round(sorted(rels)[int(0.9 * n) - 1], 2),
            "ekf_param_max_rel_pct_max": round(max(rels), 2),
            "ekf_param_detect_pct": round(100.0 * len(ek) / n, 1),
            "ekf_param_delay_median_ticks": statistics.median(ek) if ek else None,
        }
        names = ("g", "beta", "mu_c", "mu_s", "v_s", "gap")
        out["ekf_param_median_rel_pct"] = {
            nm: round(statistics.median(e["ekf_param_max_rel_pct"][j] for e in eps), 2)
            for j, nm in enumerate(names)
        }
        return out

    detection = {
        "episodes": len(DET_SEEDS),
        "cycles": MON_CYCLES,
        "ticks_per_episode": MON_CYCLES * T_TICKS,
        "onset_tick": MON_ONSET_CYCLE * T_TICKS,
        "tick_s": DT,
        "faults": {
            "glitch_p_per_tick": GLITCH_P,
            "stall_prob_per_tick": P_STALL_TICK,
            "stall_ms": [STALL_LO_MS, STALL_HI_MS],
        },
        "thresholds": {
            "ewma_lambda": EWMA_LAMBDA,
            "ewma_threshold": EWMA_THRESHOLD,
            "cusum_k": CUSUM_K,
            "cusum_threshold": CUSUM_THRESHOLD,
            "ekf_param_threshold_pct": EKF_PARAM_THRESHOLD_PCT,
        },
        "conditions": {
            cname: _det_summary(det_episodes[cname], cname == "nominal")
            for cname, _ in det_conds
        },
    }

    # ── D. 지연 오프셋 추정 정확도 (조건별 10 에피소드) + 자동 재보정 ────────
    # 드리프트 조건마다 SysID 재식별(3회) → 지연 오프셋 → (플랜트 변화 시) 감시 포함 DR 재학습
    recal: dict[str, Any] = {}
    delay_search: dict[str, Any] = {}
    # 지연 탐색용 θ̂_new: 조건별 SysID 재식별 결과를 먼저 모은다 (감지 지연 10 에피소드 재사용)
    theta_new_by_cond: dict[str, list[float]] = {}
    for cname, dr in DRIFT_CONDS:
        theta_new_by_cond[cname] = sysid_retrigger(
            drifted_theta(dr["wear"], dr["friction"]), theta_hat0
        )["theta_hat"]
    for cname, dr in DRIFT_CONDS:
        picks = {str(e): 0 for e in (0, 1, 2)}
        for sd in DET_SEEDS[:10]:
            m = simulate_episode(
                sd,
                guard_policy,
                N.THETA_NL_TRUE,
                1.0,
                0,
                mon0,
                drift=dr,
                cycles=MON_CYCLES,
                onset_cycle=MON_ONSET_CYCLE,
                faults=True,
                t_del_ticks=float(T_DEL_BASE),
            )
            e_hat, _ = estimate_delay_offset(
                m["traces"], [1, 2, 3], theta_new_by_cond[cname], delay=0
            )
            picks[str(e_hat)] += 1
        delay_search[cname] = {"picks": picks, "expected": int(dr["extra_delay"])}

    for cname, dr in DRIFT_CONDS:
        dep_drifted = drifted_deployment(dep, dr)
        before = summarize(run_episodes(guard_policy, dep_drifted, mon0))
        trace0 = det_traces0[cname]
        recal[cname] = recalibrate(
            cname,
            dr,
            theta_hat0,
            sd0,
            mon0,
            guard_policy,
            dep_drifted,
            before,
            trace0,
            delay0=0,
        )
    timings["recalibration"] = round(time.time() - t_all - sum(timings.values()), 2)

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
                "jerk_limit": N.JERK_MAX_17,
                "watchdog_ms": N.WATCHDOG_MS_17,
                "a_brake": N.A_BRAKE_17,
                "glitch_p": GLITCH_P,
                "stall_prob_per_tick": P_STALL_TICK,
                "stall_ms": [STALL_LO_MS, STALL_HI_MS],
                "guard_frac": GUARD_FRAC,
                "t_del_base_ticks": T_DEL_BASE,
            },
            "training": {
                "scenarios": TRAIN_N,
                "fault_seed_replicates": list(TRAIN_SEEDS),
                "gens": CEM_GENS,
                "pop": CEM_POP,
                "elite": CEM_ELITE,
                "margin_pen": MARGIN_PEN,
            },
            "detection": {
                "cycles": MON_CYCLES,
                "onset_cycle": MON_ONSET_CYCLE,
                "episodes": len(DET_SEEDS),
                "ewma_lambda": EWMA_LAMBDA,
                "ewma_threshold": EWMA_THRESHOLD,
                "cusum_k": CUSUM_K,
                "cusum_threshold": CUSUM_THRESHOLD,
                "ekf_param_threshold_pct": EKF_PARAM_THRESHOLD_PCT,
                "delay_candidates": [0, 1, 2],
            },
        },
        "commissioning": comm,
        "guard_aware_dr": {
            "legacy_policy": legacy_policy,
            "guard_aware_policy": guard_policy,
            "guard_aware_train_score": guard_score,
            "train_scenarios": TRAIN_N,
            "conditions": cl,
        },
        "drift_sweep": {"policy": guard_policy, "levels": sweep},
        "detection": detection,
        "delay_search": delay_search,
        "recalibration": recal,
        "timings": timings,
        "seconds": round(time.time() - t_all, 2),
    }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    res = run_all()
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
