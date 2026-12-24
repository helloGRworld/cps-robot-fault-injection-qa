"""Embodied Reasoning 교차 검증 + 단측 상단 신뢰한도 chance constraint (로봇 QA #22).

21편은 라그랑주 위반 예산(1.0 %)을 학습 루프에 넣어 평균 위반율 2.83 → 1.83 %로 낮췄지만,
그 1.0 % 는 64 에피소드(0/64)의 **점추정**이었다. "위반율 ≤ 1.0 %" 를 **신뢰**로 말하려면
표본이 얼마나 있어야 하는가 — 이 편이 그 질문에 답한다.

그리고 Physical AI 실습에서 자주 보는 구조 — 상위 판단기(VLM/Embodied Reasoning)가
"박스 안착 + 손 뗌 완료"라고 말하면, 결정론적 센서·제약 오라클이 한 번 더 확인하는
**이중 확인** — 를 같은 통계 언어로 채점한다.

  A. 박스 안착 시뮬레이터 (결정론적, 고정 시드)
     - 1축 수평 슬롯에 박스를 내려놓고 손을 떼는 2.6 s(260틱 · 10 ms) 에피소드.
     - 결정론적 제약 5개(오라클의 규칙):
         C1 위치 오차 |x| ≤ 4 mm          C2 자세 오차 |yaw| ≤ 3.0°
         C3 안착 — 접촉력 ≥ 2.0 N 가 3틱 연속(디바운스), 이후 < 0.8 N 이면 래치 해제(히스테리시스)
         C4 손 뗌 — 그리퍼 개방 ≥ 30 mm · 손-박스 상단 여유 ≥ 30 mm 가 마지막 5틱 연속
         C5 속도 정지 — |v| ≤ 0.02 m/s · |ω| ≤ 2.0 °/s 가 마지막 5틱 연속
     - 오라클은 **측정값**(위치 σ 0.5 mm · 자세 σ 0.25° · 접촉력 σ 0.12 N + 글리치/스톨 ·
       개방·높이 σ 0.2~0.3 mm · 속도 σ 0.003 m/s)으로 판정한다 — 완벽한 센서가 아니다.
     - 고장 주입: 오조준(blunder) · 그리퍼 안 열림(stuck) · 짧은 후퇴(short) ·
       저마찰 미끄럼(slip, 쿨롱 감속) · 크리프(creep, 끝까지 움직임) · 접촉 센서 글리치/스톨.

  B. Embodied Reasoning 판단기 모사 (VLM 판정의 실패 모드를 가정한 확률 모형)
     - 카메라 가림(occlusion)이면 "안 보이니 완료"라는 낙관 편향(90 % 완료).
     - 보이면: 걸림(jam) 0.95 · 손 안 뗌 0.80 · 위치 오차는 경계 근처일수록 안 보임
       (0.70·sigmoid((|x|/tol − 1.6)·2)) · 자세 0.60·sigmoid(같은 곡선) · 미끄럼(정지 전 속도) 0.15.
     - 참 성공이면 0.97 로 완료(오경보 3 %).

  C. 세 판정 비교 — 판단기 단독 · 오라클 단독 · 교차 검증(둘 다 통과해야 완료)
     - 거짓 성공률 P(통과 | 참 위반) · 거짓 거부율 P(거부 | 참 성공) ·
       **채택 집합의 위반율 P(참 위반 | 통과)** 를 시나리오 6개(S0~S5)에서 잰다.

  D. 단측 상단 신뢰한도 — Clopper-Pearson 정확 이항 vs Wilson 점수
     - U_CP(k, n, α): P(Bin(n, p) ≤ k) = α 를 푸는 p (k=0 이면 1 − α^(1/n)).
     - U_W(k, n, α): 점수 구간의 상단.
     - 0건일 때 n_min: CP 299 (1 − 0.05^(1/299) = 0.9967 %) · Wilson 268.
     - 정확 이항 합으로 **최소 커버리지**를 잰다 — Wilson 은 n=268 에서 93.2 % 로 95 % 에 못 미친다.
     - #21 의 64 에피소드 0건 = 상단한도 4.58 % · 256 에피소드 0건 = 1.16 % (둘 다 1.0 % 초과).

  E. 감사 표본 게이트 (chance constraint)
     - 규칙: "오라클 감사 n 건에서 관측 위반 k 가 U_CP(k, n) ≤ 1.0 % 이면 통과".
     - 통과 확률 P(통과 | 진짜 위반율 p) 곡선, 예산 p=1.0 % 에서의 α(위험),
       조기 중단(위반이 나오면 즉시 멈춤) 감사 기대 건수, 판단기 위임 + 감사 표본의 기대 검거 수.

실행:
    python3 experiments/physical_ai/er_oracle_gate.py --json reports/physical-ai-day22/run.json
    python3 experiments/physical_ai/gate22.py --json reports/physical-ai-day22/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import sys
import time
from pathlib import Path
from statistics import NormalDist
from typing import Any, Sequence

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

import numpy as np

# ═══════════════════════════════════════════════════════════════════════════
# 0. 과제·센서·판단기 상수
# ═══════════════════════════════════════════════════════════════════════════

DT = 0.01  # s — 10 ms 제어 주기
TICKS = 260  # 2.6 s 에피소드
K_RELEASE = 100  # 1.0 s 에서 그리퍼 개방
SETTLE_TICKS = 5  # 마지막 5틱(50 ms) 정지 창

TOL_X = 0.004  # 4 mm — 위치 오차 허용
TOL_YAW = 3.0  # deg — 자세 오차 허용
CLEAR_X = 0.008  # 8 mm — 슬롯 유격(넘으면 얹힘 = 걸림)
CLEAR_YAW = 6.0  # deg
CONTACT_TRIP = 2.0  # N — 안착 접촉 트립
CONTACT_CLEAR = 0.8  # N — 래치 해제(히스테리시스)
DEBOUNCE = 3  # 틱 — 연속 트립 요구
APERTURE_OPEN = 0.030  # m — 그리퍼 개방 문턱
RELEASE_CLEAR = 0.030  # m — 손-박스 상단 여유
VEL_EPS = 0.02  # m/s
YAWRATE_EPS = 2.0  # deg/s

BOX_H = 0.020  # m — 박스 높이
HAND_Z_PLACE = 0.030  # m — 놓는 높이(박스 바닥)
HAND_Z_TOP = 0.120  # m — 후퇴 높이
HAND_Z_SHORT = 0.045  # m — 짧은 후퇴(여유 25 mm < 30 mm)
RIM_Z = 0.015  # m — 슬롯 턱에 걸친 높이
SEAT_Z = 0.001  # m — 참 안착 판정(박스 바닥)

# 센서 잡음
SIG_X = 0.0005  # 0.5 mm
SIG_YAW = 0.25  # deg
SIG_F = 0.12  # N
SIG_AP = 0.0002  # 0.2 mm
SIG_HZ = 0.0003  # 0.3 mm
SIG_BZ = 0.0003  # 0.3 mm
SIG_V = 0.003  # 0.003 m/s
SIG_W = 0.25  # deg/s

# 판단기 모사
JUDGE_BLIND_DONE = 0.90  # 가림이면 "안 보이니 완료" 낙관 편향
JUDGE_DONE_ON_TRUE = 0.97  # 참 성공에서 완료라고 할 확률 (오경보 3 %)
DET_JAM = 0.95
DET_NO_RELEASE = 0.80
DET_OFFSET_MAX = 0.70
DET_YAW_MAX = 0.60
DET_SLIDING = 0.15
DET_WRONG_ITEM = (
    0.85  # 다른 박스(색·모델 불일치) — 오라클 제약 5개에는 없는 '의미' 실패
)

# 표본·신뢰한도
ALPHA = 0.05  # 단측 95 %
BUDGET = 0.01  # 위반율 예산 1.0 %

EPISODES_PER_SCENARIO = 5000
SEED0 = 20261222

SCENARIOS: dict[str, dict[str, Any]] = {
    "S0_nominal": dict(
        label="S0 명목",
        sigma_x=0.0012,
        sigma_yaw=0.45,
        p_stuck=0.004,
        p_short=0.004,
        p_blunder=0.0,
        p_yaw_blunder=0.0,
        p_wrong_item=0.010,
        p_slip=0.010,
        p_creep=0.004,
        occlusion=0.00,
        p_glitch=0.0015,
        p_stall=0.0015,
    ),
    "S1_tight": dict(
        label="S1 위치 경계",
        sigma_x=0.0020,
        sigma_yaw=0.80,
        p_stuck=0.010,
        p_short=0.010,
        p_blunder=0.0,
        p_yaw_blunder=0.02,
        p_wrong_item=0.010,
        p_slip=0.015,
        p_creep=0.010,
        occlusion=0.10,
        p_glitch=0.0015,
        p_stall=0.0015,
    ),
    "S2_slip": dict(
        label="S2 저마찰 미끄럼",
        sigma_x=0.0014,
        sigma_yaw=0.50,
        p_stuck=0.005,
        p_short=0.005,
        p_blunder=0.0,
        p_yaw_blunder=0.01,
        p_wrong_item=0.010,
        p_slip=0.30,
        p_creep=0.04,
        occlusion=0.15,
        p_glitch=0.0015,
        p_stall=0.0015,
    ),
    "S3_release": dict(
        label="S3 손 뗌·안착 불량",
        sigma_x=0.0015,
        sigma_yaw=0.55,
        p_stuck=0.10,
        p_short=0.08,
        p_blunder=0.05,
        p_yaw_blunder=0.02,
        p_wrong_item=0.030,
        p_slip=0.02,
        p_creep=0.01,
        occlusion=0.15,
        p_glitch=0.0015,
        p_stall=0.0015,
    ),
    "S4_occluded": dict(
        label="S4 카메라 가림",
        sigma_x=0.0020,
        sigma_yaw=0.80,
        p_stuck=0.010,
        p_short=0.010,
        p_blunder=0.0,
        p_yaw_blunder=0.02,
        p_wrong_item=0.010,
        p_slip=0.015,
        p_creep=0.010,
        occlusion=0.55,
        p_glitch=0.0015,
        p_stall=0.0015,
    ),
    "S5_mixed": dict(
        label="S5 복합 주입",
        sigma_x=0.0018,
        sigma_yaw=0.70,
        p_stuck=0.05,
        p_short=0.04,
        p_blunder=0.02,
        p_yaw_blunder=0.03,
        p_wrong_item=0.040,
        p_slip=0.15,
        p_creep=0.02,
        occlusion=0.35,
        p_glitch=0.0020,
        p_stall=0.0020,
    ),
}
SCENARIO_IDS = tuple(SCENARIOS)

VIOLATION_MODES = ("offset", "yaw", "jam", "no_release", "still_sliding", "wrong_item")
GUARD_BAND_FACTORS = (1.00, 0.95, 0.90, 0.85, 0.80)


# ═══════════════════════════════════════════════════════════════════════════
# 1. 박스 안착 시뮬레이터 (결정론적 · 고정 시드)
# ═══════════════════════════════════════════════════════════════════════════


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def hand_height(k: int, short: bool) -> float:
    """손끝 높이(m) — 0.1 s 하강 → 0.9 s 놓기 → 후퇴(정상 0.12 m · short 0.045 m)."""
    if k < 10:
        return HAND_Z_TOP
    if k < 90:
        return HAND_Z_TOP + (HAND_Z_PLACE - HAND_Z_TOP) * (k - 10) / 80.0
    if k < K_RELEASE:
        return HAND_Z_PLACE
    if short:
        if k < 160:
            return HAND_Z_PLACE + (HAND_Z_SHORT - HAND_Z_PLACE) * (k - K_RELEASE) / 60.0
        return HAND_Z_SHORT
    if k < 200:
        return HAND_Z_PLACE + (HAND_Z_TOP - HAND_Z_PLACE) * (k - K_RELEASE) / 100.0
    return HAND_Z_TOP


def simulate_episode(scenario: str, seed: int) -> dict[str, Any]:
    """한 에피소드를 시뮬레이션하고 참 상태 · 판단기 · 오라클 판정을 돌려준다.

    시드가 같으면 결과가 같다. 판단기(rng 소비)가 시뮬레이션 뒤에 이어지므로
    같은 (scenario, seed) 는 항상 같은 판정을 낸다.
    """
    sc = SCENARIOS[scenario]
    rng = random.Random(seed)

    e0 = rng.gauss(0.0, sc["sigma_x"])
    phi0 = rng.gauss(0.0, sc["sigma_yaw"])
    if rng.random() < sc["p_blunder"]:
        e0 += (1.0 if rng.random() < 0.5 else -1.0) * rng.uniform(0.009, 0.014)
    if rng.random() < sc["p_yaw_blunder"]:
        phi0 += (1.0 if rng.random() < 0.5 else -1.0) * rng.uniform(3.5, 6.0)
    stuck = rng.random() < sc["p_stuck"]
    short = rng.random() < sc["p_short"]
    slip = rng.random() < sc["p_slip"]
    vib = rng.random() < sc["p_creep"]
    slip_v0 = rng.uniform(0.03, 0.09) if slip else 0.0
    slip_a = rng.uniform(0.10, 0.22) if slip else 0.0
    slip_sign = 1.0 if rng.random() < 0.5 else -1.0
    vib_vamp = (
        rng.uniform(0.035, 0.08) if vib else 0.0
    )  # 정지 실패 — 미세 진동의 속도 진폭
    vib_f = rng.uniform(6.0, 12.0) if vib else 0.0
    vib_a = vib_vamp / (2.0 * math.pi * vib_f) if vib else 0.0
    vib_sign = 1.0 if rng.random() < 0.5 else -1.0
    occluded = rng.random() < sc["occlusion"]
    wrong_item = rng.random() < sc["p_wrong_item"]

    seated_possible = abs(e0) <= CLEAR_X and abs(phi0) <= CLEAR_YAW

    # ── 접촉력 디바운스 상태기계 + 마지막 5틱 측정 ─────────────────────────
    latched = False
    run = 0
    stall_left = 0
    last_f = 0.0
    tail: dict[str, list[float]] = {
        k: [] for k in ("x", "yaw", "ap", "hz", "bz", "v", "w")
    }
    v_tail_true: list[float] = []

    x_end = e0
    z_end = HAND_Z_PLACE
    clear_end = 0.0

    for k in range(K_RELEASE, TICKS):
        t = (k - K_RELEASE) * DT
        drop = min(1.0, (k - K_RELEASE) / 5.0)  # 방출 후 5틱(50 ms) 낙하

        # ── 참 상태 ───────────────────────────────────────────────────────
        if not seated_possible:
            z_true = RIM_Z
            f_true = 0.9
            x_true = e0
            v_true = 0.0
        else:
            z_true = HAND_Z_PLACE * (1.0 - drop) if drop < 1.0 else 0.0
            if drop < 1.0:
                f_true = 0.0
            else:
                tb = (k - K_RELEASE - 5) * DT
                f_true = 2.6 + (
                    0.6 * math.exp(-tb / 0.03) * math.sin(2.0 * math.pi * tb / 0.04)
                    if tb < 0.15
                    else 0.0
                )
            v_slip = 0.0
            d_slip = 0.0
            if slip and t > 0:
                t_stop = slip_v0 / slip_a
                if t < t_stop:
                    d_slip = slip_v0 * t - 0.5 * slip_a * t * t
                    v_slip = slip_v0 - slip_a * t
                else:
                    d_slip = slip_v0 * slip_v0 / (2.0 * slip_a)
                    v_slip = 0.0
            d_vib = 0.0
            v_vib = 0.0
            if vib and t > 0.2:
                ph = 2.0 * math.pi * vib_f * (t - 0.2)
                d_vib = vib_sign * vib_a * math.sin(ph)
                v_vib = vib_sign * vib_vamp * math.cos(ph)
            x_true = e0 + slip_sign * d_slip + d_vib
            v_true = slip_sign * v_slip + v_vib

        # ── 접촉력 측정 (스톨 동결 · 글리치 스파이크/드롭아웃 · 잡음) ────────
        if stall_left > 0:
            stall_left -= 1
            f_meas = last_f
        elif rng.random() < sc["p_stall"]:
            stall_left = rng.randint(15, 40)  # 150~400 ms 동결
            f_meas = last_f
        else:
            f_meas = f_true + rng.gauss(0.0, SIG_F)
            if rng.random() < sc["p_glitch"]:
                if rng.random() < 0.5:
                    f_meas = rng.uniform(
                        3.0, 6.0
                    )  # 단발 스파이크 — 디바운스가 무시해야 한다
                else:
                    f_meas = 0.0  # 단발 드롭아웃 — 래치를 풀 수 있다
            last_f = f_meas

        # 디바운스 + 히스테리시스 래치
        if f_meas >= CONTACT_TRIP:
            run += 1
        else:
            run = 0
        if not latched and run >= DEBOUNCE:
            latched = True
        if latched and f_meas < CONTACT_CLEAR:
            latched = False

        # ── 마지막 5틱의 측정값 ────────────────────────────────────────────
        if k >= TICKS - SETTLE_TICKS:
            hz = hand_height(k, short)
            ap_true = 0.012 if stuck else 0.045
            tail["x"].append(x_true + rng.gauss(0.0, SIG_X))
            tail["yaw"].append(phi0 + rng.gauss(0.0, SIG_YAW))
            tail["ap"].append(ap_true + rng.gauss(0.0, SIG_AP))
            tail["hz"].append(hz + rng.gauss(0.0, SIG_HZ))
            tail["bz"].append(z_true + rng.gauss(0.0, SIG_BZ))
            tail["v"].append(v_true + rng.gauss(0.0, SIG_V))
            tail["w"].append(0.0 + rng.gauss(0.0, SIG_W))
            v_tail_true.append(v_true)

        x_end, z_end = x_true, z_true
        clear_end = hand_height(k, short) - (z_true + BOX_H)

    # ── 측정 기반 오라클 통계량 ─────────────────────────────────────────────
    m_abs_x = abs(sum(tail["x"]) / SETTLE_TICKS)
    m_abs_yaw = abs(sum(tail["yaw"]) / SETTLE_TICKS)
    m_ap_min = min(tail["ap"])
    m_clear_min = min(
        tail["hz"][i] - tail["bz"][i] - BOX_H for i in range(SETTLE_TICKS)
    )
    m_v_max = max(abs(v) for v in tail["v"])
    m_w_max = max(abs(w) for w in tail["w"])
    m_bz_mean = sum(tail["bz"]) / SETTLE_TICKS
    m_seated = bool(latched and m_bz_mean <= 0.002)

    def oracle_rule(g: float = 1.0) -> bool:
        """결정론적 제약 5개(측정값) — g<1 이면 임계값을 g 배로 조인 가드밴드."""
        return bool(
            m_abs_x <= TOL_X * g
            and m_abs_yaw <= TOL_YAW * g
            and m_seated
            and m_ap_min >= APERTURE_OPEN
            and m_clear_min >= RELEASE_CLEAR * (2.0 - g)
            and m_v_max <= VEL_EPS * g
            and m_w_max <= YAWRATE_EPS * g
        )

    # ── 참 상태(정답) ──────────────────────────────────────────────────────
    modes: list[str] = []
    if abs(x_end) > TOL_X:
        modes.append("offset")
    if abs(phi0) > TOL_YAW:
        modes.append("yaw")
    if z_end > SEAT_Z:
        modes.append("jam")
    if stuck or short:
        modes.append("no_release")
    if max(abs(v) for v in v_tail_true) > VEL_EPS:
        modes.append("still_sliding")
    if wrong_item:
        modes.append("wrong_item")
    true_success = not modes

    # ── Embodied Reasoning 판단기 모사 ─────────────────────────────────────
    if occluded:
        judge_done = rng.random() < JUDGE_BLIND_DONE
    elif true_success:
        judge_done = rng.random() < JUDGE_DONE_ON_TRUE
    else:
        p_det = 0.0
        if "jam" in modes:
            p_det = max(p_det, DET_JAM)
        if "no_release" in modes:
            p_det = max(p_det, DET_NO_RELEASE)
        if "offset" in modes:
            p_det = max(
                p_det, DET_OFFSET_MAX * _sigmoid((abs(x_end) / TOL_X - 1.6) * 2.0)
            )
        if "yaw" in modes:
            p_det = max(
                p_det, DET_YAW_MAX * _sigmoid((abs(phi0) / TOL_YAW - 1.6) * 2.0)
            )
        if "still_sliding" in modes:
            p_det = max(p_det, DET_SLIDING)
        if "wrong_item" in modes:
            p_det = max(p_det, DET_WRONG_ITEM)
        judge_done = rng.random() >= p_det

    return {
        "true_success": true_success,
        "modes": modes,
        "abs_x": abs(x_end),
        "abs_yaw": abs(phi0),
        "occluded": occluded,
        "judge_done": bool(judge_done),
        "oracle_pass": oracle_rule(1.0),
        "m": {
            "abs_x": m_abs_x,
            "abs_yaw": m_abs_yaw,
            "seated": m_seated,
            "ap_min": m_ap_min,
            "clear_min": m_clear_min,
            "v_max": m_v_max,
            "w_max": m_w_max,
        },
    }


# ═══════════════════════════════════════════════════════════════════════════
# 2. 시나리오 실행 — 세 판정의 거짓 성공 · 거짓 거부 · 채택 위반율
# ═══════════════════════════════════════════════════════════════════════════


def _gate_stats(
    accept_flags: Sequence[bool], violations: Sequence[bool]
) -> dict[str, Any]:
    n = len(accept_flags)
    n_viol = sum(1 for v in violations if v)
    n_succ = n - n_viol
    accepted = sum(1 for a in accept_flags if a)
    yes_viol = sum(1 for a, v in zip(accept_flags, violations) if a and v)
    no_succ = sum(1 for a, v in zip(accept_flags, violations) if (not a) and v is False)

    def pct(x: int, d: int) -> float:
        return round(100.0 * x / d, 2) if d else 0.0

    return {
        "accepted": accepted,
        "accept_pct": pct(accepted, n),
        "false_success_pct": pct(yes_viol, n_viol),  # P(통과 | 참 위반)
        "detection_pct": pct(n_viol - yes_viol, n_viol),  # P(거부 | 참 위반)
        "false_reject_pct": pct(no_succ, n_succ),  # P(거부 | 참 성공)
        "accepted_violation_pct": pct(yes_viol, accepted),  # P(참 위반 | 통과)
        "accepted_violations": yes_viol,
    }


def run_scenario(scenario: str, episodes: int, seed: int) -> dict[str, Any]:
    """한 시나리오를 결정론적으로 돌려 세 판정과 가드밴드 스윕을 집계한다."""
    eps = [simulate_episode(scenario, seed + i) for i in range(episodes)]
    violations = [not e["true_success"] for e in eps]

    judge = [e["judge_done"] for e in eps]
    oracle = [e["oracle_pass"] for e in eps]
    cross = [j and o for j, o in zip(judge, oracle)]

    n = episodes
    n_viol = sum(violations)
    mode_counts = {m: sum(1 for e in eps if m in e["modes"]) for m in VIOLATION_MODES}

    # 위반 모드별 — 판단기 탐지 · 오라클 거부 · 교차 거부
    by_mode: dict[str, Any] = {}
    for m in VIOLATION_MODES:
        sub = [i for i, e in enumerate(eps) if m in e["modes"]]
        c = len(sub)
        if c == 0:
            by_mode[m] = {"episodes": 0}
            continue
        by_mode[m] = {
            "episodes": c,
            "judge_detect_pct": round(
                100.0 * sum(1 for i in sub if not judge[i]) / c, 2
            ),
            "oracle_detect_pct": round(
                100.0 * sum(1 for i in sub if not oracle[i]) / c, 2
            ),
            "cross_detect_pct": round(
                100.0 * sum(1 for i in sub if not cross[i]) / c, 2
            ),
        }

    # 가드밴드 스윕 — 오라클 임계값을 g 배로 조임 (측정 통계만 있으므로 배율만 바꿔 다시 판정)
    guard_band: dict[str, Any] = {}
    for g in GUARD_BAND_FACTORS:
        pass_flags = []
        for e in eps:
            mm = e["m"]
            ok = (
                mm["abs_x"] <= TOL_X * g
                and mm["abs_yaw"] <= TOL_YAW * g
                and mm["seated"]
                and mm["ap_min"] >= APERTURE_OPEN
                and mm["clear_min"] >= RELEASE_CLEAR * (2.0 - g)
                and mm["v_max"] <= VEL_EPS * g
                and mm["w_max"] <= YAWRATE_EPS * g
            )
            pass_flags.append(bool(ok))
        if g == 1.0:
            assert all(p == e["oracle_pass"] for p, e in zip(pass_flags, eps))
        fp = sum(1 for i in range(n) if violations[i] and pass_flags[i])
        fr = sum(1 for i in range(n) if (not violations[i]) and (not pass_flags[i]))
        acc = sum(pass_flags)
        cflags = [pass_flags[i] and judge[i] for i in range(n)]
        c_fp = sum(1 for i in range(n) if violations[i] and cflags[i])
        c_acc = sum(cflags)
        guard_band[f"{g:.2f}"] = {
            "false_pass_pct": round(100.0 * fp / n_viol, 2) if n_viol else 0.0,
            "false_reject_pct": round(100.0 * fr / (n - n_viol), 2)
            if (n - n_viol)
            else 0.0,
            "accepted_violation_pct": round(100.0 * fp / acc, 2) if acc else 0.0,
            "cross_accepted_violation_pct": round(100.0 * c_fp / c_acc, 2)
            if c_acc
            else 0.0,
            "cross_accept_pct": round(100.0 * c_acc / n, 2),
            "false_pass_n": fp,
            "false_reject_n": fr,
            "cross_fp_n": c_fp,
            "cross_acc_n": c_acc,
        }

    return {
        "label": SCENARIOS[scenario]["label"],
        "episodes": n,
        "seed": seed,
        "true_violations": n_viol,
        "true_violation_pct": round(100.0 * n_viol / n, 2),
        "true_success_pct": round(100.0 * (n - n_viol) / n, 2),
        "modes": mode_counts,
        "occluded_pct": round(100.0 * sum(1 for e in eps if e["occluded"]) / n, 2),
        "judge": _gate_stats(judge, violations),
        "oracle": _gate_stats(oracle, violations),
        "cross": _gate_stats(cross, violations),
        "by_mode": by_mode,
        "guard_band": guard_band,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 3. 이항 통계 — 정확 이항 CDF · Clopper-Pearson · Wilson · 커버리지 · 표본 크기
# ═══════════════════════════════════════════════════════════════════════════


def binom_pmf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0 if k == 0 else 0.0
    if p >= 1.0:
        return 1.0 if k == n else 0.0
    log_c = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    return math.exp(log_c + k * math.log(p) + (n - k) * math.log1p(-p))


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(Bin(n, p) ≤ k) — 정확 합."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    # k 가 작을 때는 아래에서부터(0…k) 더하는 편이 안정적이다
    if k <= n // 2:
        total = 0.0
        for i in range(0, k + 1):
            total += binom_pmf(i, n, p)
        return min(1.0, total)
    # 위에서부터 제외하는 꼬리 합 (1 − P(X ≥ k+1))
    tail = 0.0
    for i in range(k + 1, n + 1):
        tail += binom_pmf(i, n, p)
    return max(0.0, 1.0 - tail)


def cp_upper(k: int, n: int, alpha: float = ALPHA) -> float:
    """단측 Clopper-Pearson 상단 신뢰한도 — P(Bin(n, p) ≤ k) = alpha 를 푸는 p."""
    if k >= n:
        return 1.0
    if k == 0:
        return 1.0 - alpha ** (1.0 / n)
    lo, hi = 0.0, 1.0
    for _ in range(90):
        mid = 0.5 * (lo + hi)
        if binom_cdf(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def wilson_upper(k: int, n: int, alpha: float = ALPHA) -> float:
    """단측 Wilson 점수 구간의 상단."""
    z = NormalDist().inv_cdf(1.0 - alpha)
    phat = k / n
    z2 = z * z
    centre = phat + z2 / (2.0 * n)
    half = z * math.sqrt(phat * (1.0 - phat) / n + z2 / (4.0 * n * n))
    return (centre + half) / (1.0 + z2 / n)


def n_min(upper_fn, k: int, budget: float, alpha: float = ALPHA) -> int:
    """U(k, n) ≤ budget 이 되는 최소 n (n > k)."""
    lo = k + 1
    if upper_fn(k, lo, alpha) <= budget:
        return lo
    hi = lo
    while upper_fn(k, hi, alpha) > budget:
        hi *= 2
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if upper_fn(k, mid, alpha) <= budget:
            hi = mid
        else:
            lo = mid
    return hi


def coverage(n: int, p: float, upper_fn, alpha: float = ALPHA) -> float:
    """P(U(K, n) ≥ p) — 정확 이항. K ~ Bin(n, p)."""
    k = 0
    while k <= n and upper_fn(k, n, alpha) < p:
        k += 1
    if k > n:
        return 0.0
    return 1.0 - (binom_cdf(k - 1, n, p) if k > 0 else 0.0)


def min_coverage(
    n: int, upper_fn, alpha: float = ALPHA, p_grid: Sequence[float] | None = None
) -> dict[str, float]:
    """p 격자에서 잰 최소 커버리지와 그 지점."""
    if p_grid is None:
        p_grid = [0.0005 + i * (0.05 - 0.0005) / 199 for i in range(200)]
    worst_p, worst = 0.0, 1.0
    for p in p_grid:
        c = coverage(n, p, upper_fn, alpha)
        if c < worst:
            worst_p, worst = p, c
    return {
        "min_coverage_pct": round(100.0 * worst, 3),
        "at_p_pct": round(100.0 * worst_p, 4),
    }


def k_max_for_budget(n: int, budget: float, upper_fn, alpha: float = ALPHA) -> int:
    k = -1
    while k + 1 <= n and upper_fn(k + 1, n, alpha) <= budget:
        k += 1
    return k


def expected_audits(n: int, k_max: int, p: float) -> float:
    """조기 중단 감사 — (k_max+1)번째 위반이 나오면 멈추거나 n 에서 멈출 때의 기대 감사 건수."""
    if p <= 0.0:
        return float(n)
    if p >= 1.0:
        return float(k_max + 1)
    total = 0.0
    for t in range(n):
        total += binom_cdf(k_max, t, p) if t > k_max else 1.0
    return total


# ═══════════════════════════════════════════════════════════════════════════
# 4. 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def bounds_block() -> dict[str, Any]:
    """상단 신뢰한도 · 최소 표본 크기 · 커버리지 (전부 결정론적 정확 이항)."""
    zero_closed = {
        str(n): round(100.0 * (1.0 - ALPHA ** (1.0 / n)), 4)
        for n in (64, 100, 189, 256, 268, 298, 299, 300, 400, 600, 765)
    }
    budgets = (0.005, 0.01, 0.02, 0.05)
    alphas = (0.10, 0.05, 0.01)
    n_min_zero: dict[str, Any] = {}
    for b in budgets:
        n_min_zero[f"{b:.3f}"] = {}
        for a in alphas:
            n_min_zero[f"{b:.3f}"][f"{int(round((1 - a) * 100))}"] = {
                "cp": n_min(cp_upper, 0, b, a),
                "wilson": n_min(wilson_upper, 0, b, a),
            }
    # 관측 위반 k 건별 최소 n — 예산 1.0 % · 95 %
    k_values = (0, 1, 2, 3, 4, 5, 6)
    n_min_by_k = {
        "cp": {str(k): n_min(cp_upper, k, BUDGET, ALPHA) for k in k_values},
        "wilson": {str(k): n_min(wilson_upper, k, BUDGET, ALPHA) for k in k_values},
    }
    # n=299 에서 k 관측별 상단한도
    upper_at_299 = {
        "cp": {str(k): round(100.0 * cp_upper(k, 299, ALPHA), 4) for k in range(0, 6)},
        "wilson": {
            str(k): round(100.0 * wilson_upper(k, 299, ALPHA), 4) for k in range(0, 6)
        },
    }
    cov = {
        "cp_299": min_coverage(299, cp_upper),
        "wilson_268": min_coverage(268, wilson_upper),
        "wilson_299": min_coverage(299, wilson_upper),
        "cp_64": min_coverage(64, cp_upper),
    }

    # 커버리지 지점 몇 개 — 예산 1.0 % 근처
    def spot(n: int, fn) -> dict[str, float]:
        return {
            f"{p:.3f}": round(100.0 * coverage(n, p, fn), 3)
            for p in (0.005, 0.008, 0.0099, 0.0101, 0.012, 0.02)
        }

    coverage_spot = {
        "cp_299": spot(299, cp_upper),
        "wilson_268": spot(268, wilson_upper),
        "wilson_299": spot(299, wilson_upper),
    }
    return {
        "alpha": ALPHA,
        "budget": BUDGET,
        "zero_upper_pct": zero_closed,
        "n_min_zero": n_min_zero,
        "n_min_by_k": n_min_by_k,
        "upper_at_299_pct": upper_at_299,
        "coverage_min": cov,
        "coverage_spot_pct": coverage_spot,
    }


def audit_block(scenarios: dict[str, Any]) -> dict[str, Any]:
    """감사 표본 게이트 — 규칙별 통과 확률 곡선 · 기대 감사 건수 · 시나리오별 검거."""
    n_cp0 = n_min(cp_upper, 0, BUDGET, ALPHA)  # 299
    n_cp1 = n_min(cp_upper, 1, BUDGET, ALPHA)  # 1건 허용
    n_w0 = n_min(wilson_upper, 0, BUDGET, ALPHA)  # 268
    rules = {
        "NAIVE_100": {
            "n": 100,
            "k_max": 0,
            "fn": "cp",
            "note": "0/100 이면 통과 (규칙 없음)",
        },
        "WILSON_268": {"n": n_w0, "k_max": 0, "fn": "wilson"},
        "CP_299": {"n": n_cp0, "k_max": 0, "fn": "cp"},
        f"CP_{n_cp1}_k1": {"n": n_cp1, "k_max": 1, "fn": "cp"},
    }
    p_grid = [
        0.0,
        0.001,
        0.002,
        0.003,
        0.005,
        0.0075,
        0.01,
        0.0125,
        0.015,
        0.02,
        0.03,
        0.04,
        0.05,
    ]
    curves: dict[str, list[float]] = {}
    at_budget: dict[str, float] = {}
    exp_audits: dict[str, list[float]] = {}
    for name, r in rules.items():
        fn = cp_upper if r["fn"] == "cp" else wilson_upper
        k_max = (
            k_max_for_budget(r["n"], BUDGET, fn, ALPHA)
            if r["k_max"] is None
            else r["k_max"]
        )
        r["k_max"] = k_max
        curves[name] = [round(100.0 * binom_cdf(k_max, r["n"], p), 3) for p in p_grid]
        at_budget[name] = round(100.0 * binom_cdf(k_max, r["n"], BUDGET), 3)
        exp_audits[name] = [round(expected_audits(r["n"], k_max, p), 1) for p in p_grid]

    # 판단기 위임 + 감사 — 시나리오별 거짓 성공률 q 를 진짜 위반율로 보고 계산
    per_scenario: dict[str, Any] = {}
    for sid in SCENARIO_IDS:
        s = scenarios[sid]
        bounds = {}
        for gate in ("judge", "oracle", "cross"):
            g = s[gate]
            ub = (
                cp_upper(g["accepted_violations"], g["accepted"], ALPHA)
                if g["accepted"]
                else 1.0
            )
            bounds[gate] = {
                "upper_pct": round(100.0 * ub, 3),
                "passes_budget": ub <= BUDGET,
            }
        # 감사 표본은 '통과 판정을 받은 에피소드'에서 뽑으므로 적중률은
        # P(위반 | 판단기 완료) = accepted_violation_pct 다
        q_judge = s["judge"]["accepted_violation_pct"] / 100.0
        q_cross = s["cross"]["accepted_violation_pct"] / 100.0
        per_scenario[sid] = {
            "judge_accepted_violation_pct": s["judge"]["accepted_violation_pct"],
            "cross_accepted_violation_pct": s["cross"]["accepted_violation_pct"],
            "judge_expected_audits_to_first": round(1.0 / q_judge, 2)
            if q_judge > 0
            else None,
            "judge_p_clean_in_299_pct": round(100.0 * (1.0 - q_judge) ** 299, 4),
            "cross_expected_audits_to_first": round(1.0 / q_cross, 2)
            if q_cross > 0
            else None,
            "cross_p_clean_in_299_pct": round(100.0 * (1.0 - q_cross) ** 299, 4),
            "full_sample_cp_bound": bounds,
        }

    return {
        "budget": BUDGET,
        "alpha": ALPHA,
        "p_grid": p_grid,
        "rules": {
            k: {"n": v["n"], "k_max": v["k_max"], "fn": v["fn"]}
            for k, v in rules.items()
        },
        "accept_prob_pct": curves,
        "accept_at_budget_pct": at_budget,
        "expected_audits_early_stop": exp_audits,
        "per_scenario": per_scenario,
    }


def run_all(
    episodes: int = EPISODES_PER_SCENARIO, seed0: int = SEED0
) -> dict[str, Any]:
    t_all = time.time()
    timings: dict[str, float] = {}

    t0 = time.time()
    scenarios: dict[str, Any] = {}
    for i, sid in enumerate(SCENARIO_IDS):
        scenarios[sid] = run_scenario(sid, episodes, seed0 + i * 100_000)
    timings["scenarios"] = round(time.time() - t0, 2)

    t0 = time.time()
    bounds = bounds_block()
    timings["bounds"] = round(time.time() - t0, 2)

    t0 = time.time()
    audit = audit_block(scenarios)
    timings["audit"] = round(time.time() - t0, 2)

    # 가드밴드 합산 — 시나리오별 건수에서 바로 다시 센다
    pooled: dict[str, Any] = {"factors": list(GUARD_BAND_FACTORS), "per_factor": {}}
    for g in GUARD_BAND_FACTORS:
        key = f"{g:.2f}"
        fp_tot = fr_tot = viol_tot = succ_tot = c_fp_tot = c_acc_tot = 0
        for sid in SCENARIO_IDS:
            s = scenarios[sid]
            gb = s["guard_band"][key]
            n = s["episodes"]
            nv = s["true_violations"]
            viol_tot += nv
            succ_tot += n - nv
            fp_tot += gb["false_pass_n"]
            fr_tot += gb["false_reject_n"]
            c_fp_tot += gb["cross_fp_n"]
            c_acc_tot += gb["cross_acc_n"]
        pooled["per_factor"][key] = {
            "false_pass_pct": round(100.0 * fp_tot / viol_tot, 2),
            "false_reject_pct": round(100.0 * fr_tot / succ_tot, 2),
            "cross_accepted_violation_pct": round(100.0 * c_fp_tot / c_acc_tot, 2)
            if c_acc_tot
            else 0.0,
        }

    # 모드별 합산 — 여섯 시나리오의 건수 가중 평균
    pooled_modes: dict[str, Any] = {}
    for m in VIOLATION_MODES:
        tot = 0
        jd = od = cd = 0.0
        for sid in SCENARIO_IDS:
            bm = scenarios[sid]["by_mode"][m]
            if bm.get("episodes"):
                tot += bm["episodes"]
                jd += bm["judge_detect_pct"] * bm["episodes"]
                od += bm["oracle_detect_pct"] * bm["episodes"]
                cd += bm["cross_detect_pct"] * bm["episodes"]
        pooled_modes[m] = {
            "episodes": tot,
            "judge_detect_pct": round(jd / tot, 2) if tot else 0.0,
            "oracle_detect_pct": round(od / tot, 2) if tot else 0.0,
            "cross_detect_pct": round(cd / tot, 2) if tot else 0.0,
        }

    res = {
        "env": {
            "model": "1-D box seating + hand release (deterministic, fixed seeds)",
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "cpu_count": os.cpu_count(),
            "machine": platform.machine(),
        },
        "constants": {
            "task": {
                "dt_s": DT,
                "ticks": TICKS,
                "episode_s": TICKS * DT,
                "release_tick": K_RELEASE,
                "settle_ticks": SETTLE_TICKS,
                "tol_x_mm": TOL_X * 1000,
                "tol_yaw_deg": TOL_YAW,
                "slot_clearance_x_mm": CLEAR_X * 1000,
                "slot_clearance_yaw_deg": CLEAR_YAW,
                "contact_trip_n": CONTACT_TRIP,
                "contact_clear_n": CONTACT_CLEAR,
                "debounce_ticks": DEBOUNCE,
                "aperture_open_mm": APERTURE_OPEN * 1000,
                "release_clear_mm": RELEASE_CLEAR * 1000,
                "vel_eps_m_s": VEL_EPS,
                "yawrate_eps_deg_s": YAWRATE_EPS,
                "box_h_mm": BOX_H * 1000,
            },
            "sensors": {
                "sigma_x_mm": SIG_X * 1000,
                "sigma_yaw_deg": SIG_YAW,
                "sigma_force_n": SIG_F,
                "sigma_aperture_mm": SIG_AP * 1000,
                "sigma_hand_z_mm": SIG_HZ * 1000,
                "sigma_box_z_mm": SIG_BZ * 1000,
                "sigma_v_m_s": SIG_V,
                "sigma_w_deg_s": SIG_W,
            },
            "judge": {
                "blind_done_when_occluded": JUDGE_BLIND_DONE,
                "done_on_true_success": JUDGE_DONE_ON_TRUE,
                "det_jam": DET_JAM,
                "det_no_release": DET_NO_RELEASE,
                "det_offset_max": DET_OFFSET_MAX,
                "det_yaw_max": DET_YAW_MAX,
                "det_sliding": DET_SLIDING,
                "det_wrong_item": DET_WRONG_ITEM,
            },
            "scenarios": SCENARIOS,
            "bounds": {
                "alpha": ALPHA,
                "budget": BUDGET,
                "episodes_per_scenario": episodes,
                "seed0": seed0,
            },
            "guard_band_factors": list(GUARD_BAND_FACTORS),
        },
        "scenarios": scenarios,
        "pooled_by_mode": pooled_modes,
        "guard_band_pooled": pooled,
        "bounds": bounds,
        "audit_gate": audit,
        "timings": timings,
        "seconds": round(time.time() - t_all, 2),
    }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--episodes", type=int, default=EPISODES_PER_SCENARIO)
    args = ap.parse_args()
    res = run_all(episodes=args.episodes)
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
