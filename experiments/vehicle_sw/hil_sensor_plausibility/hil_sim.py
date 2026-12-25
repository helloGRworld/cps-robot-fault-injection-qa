"""차량 SW QA #8 — 가상 차량 HIL 센서/액추에이터 결함 주입 시뮬레이션.

표준 라이브러리만으로 10 ms 틱의 가상 차량(가속 페달→스로틀 플레이트→차속)을
돌리고, 12비트 ADC 잡음 · 4륜 펄스 카운트 · 조향각 · ADC 표본 시각을 센서
프레임으로 만들어 `HilSensorMonitor` 에 넣는다.

  · 정상 주행 3갈래 × 200회 — 도심 가감속·정차, 정차/출발 반복과 브레이크
    히스테리시스 경계 왕복, 코너링과 조향-요 래이트 정합 → 오탐 0 확인
  · 결함 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종
     1. short_to_ground                     APS1 0 V(접지 단락)
     2. short_to_battery                    APS2 5 V(전원 단락)
     3. open_circuit_stuck                  APS1 값 고착(개방 회로)
     4. dual_channel_drift_mismatch         APS1 +6 % 이탈
     5. sensor_freeze_while_moving          앞왼 바퀴 펄스 카운트 고착
     6. spike_noise_glitch                  APS1 단일 표본 -45 % 스파이크
     7. rate_of_change_limit_exceed         APS1·APS2 한 틱 60→90 % 계단
     8. actuator_feedback_lag               스로틀 피드백 굼뜬 추종(0.2 %/틱)
     9. actuator_stuck_command              스로틀 플레이트 물리 고착
    10. hysteresis_chatter_fault            브레이크 페달·스위치 3↔14 % 채터
    11. implausible_brake_accel_overlap     가속 40 %·브레이크 40 % 동시
    12. stale_adc_sample_age                ADC 표본 시각 고정(>50 ms)
    13. steering_angle_mismatch             조향각 +25° 옵셋
    14. wheel_speed_axle_mismatch           뒤축 휠 스피드 ×1.15 이득 오차
    15. dual_channel_equal_drift_unseen     두 채널 공통 +5 % 이득 오차(의도된 한계)

실제 차량·ADC·HIL 장비·ISO 26262 인증 실측이 아니며 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/hil_sensor_plausibility/hil_sim.py \\
        --json reports/vehicle-sw-hil08/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import sys
import time
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.hil_sensor_plausibility import sensors as F
from experiments.vehicle_sw.hil_sensor_plausibility.sensors import (
    ACTUATOR_ERROR_PCT,
    ACTUATOR_GRACE_MS,
    ACTUATOR_LAG_TICKS,
    ACTUATOR_STATIC_PCT,
    ACTUATOR_STATIC_WINDOW_TICKS,
    ACTUATOR_STUCK_TICKS,
    BRAKE_SWITCH_DEBOUNCE_TICKS,
    BRAKE_SWITCH_OFF_PCT,
    BRAKE_SWITCH_ON_PCT,
    CHATTER_TRANSITIONS,
    CHATTER_WINDOW_MS,
    DUAL_CHANNEL_DEBOUNCE_TICKS,
    DUAL_CHANNEL_TOL_PCT,
    FROZEN_CHANNEL_OTHER_DELTA_PCT,
    FROZEN_CHANNEL_TICKS,
    GLITCH_DEVIATION_PCT,
    OVERLAP_APP_PCT,
    OVERLAP_BPP_PCT,
    OVERLAP_DEBOUNCE_TICKS,
    RATE_LIMIT_PCT_PER_TICK,
    RECOVERY_HOLD_MS,
    STALE_ADC_AGE_MS,
    STEER_MIN_SPEED_KMH,
    STEER_TOL_KMH,
    TICK_MS,
    WHEEL_AXLE_TOL_KMH,
    WHEEL_CHECK_DEBOUNCE_FRAMES,
    WHEEL_FRAME_MS,
    WHEEL_FREEZE_FRAMES,
    WHEEL_FREEZE_PARTNER_DELTA_KMH,
    WHEEL_WINDOW_MS,
    FaultAction,
    FaultState,
    HilSample,
    HilSensorMonitor,
    HysteresisSwitch,
    SplitMix64,
    aps1_mv,
    aps2_mv,
    bpp_mv,
    median,
    mv_to_adc,
    tps_mv,
    wheel_count_to_kmh,
    wilson_upper_pct,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #8: 가상 차량 HIL 센서·액추에이터 플라우지빌리티 결함 주입"
BASE_SEED = 20261232
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200
NORMAL_END_MS = 10_000
SCENARIO_END_MS = 5_500
FAULT_START_MS = 3_600

#: 가상 차량 상수(합성 값)
A_DRIVE_MPS2 = 6.0
BRAKE_DECEL_MPS2 = 8.0
DRAG_K = 0.0008
ROLL_RESIST_MPS2 = 0.15
TPS_TAU_FACTOR = 0.5
TPS_SLEW_PCT_PER_TICK = 4.0
ADC_NOISE_SIGMA_MV = 2.0
SAS_NOISE_SIGMA_DEG = 0.15

#: 결함 주입 크기·창(합성 값)
DUAL_DRIFT_PCT = 6.0
SPIKE_DROP_PCT = 45.0
RATE_JUMP_TARGET_PCT = 90.0
CHATTER_HIGH_PCT = 14.0
CHATTER_LOW_PCT = 3.0
OVERLAP_READING_PCT = 50.0
STEER_OFFSET_DEG = 25.0
REAR_GAIN = 1.15
EQUAL_DRIFT_GAIN = 1.05
LAG_FOLLOW_SLEW_PCT_PER_TICK = 0.2

NORMAL_SUITES: tuple[str, ...] = (
    "normal_city_drive",
    "normal_stop_and_go_hysteresis",
    "normal_cornering_steer",
)

Keyframes = tuple[tuple[int, float, float, float], ...]

#: t_ms, 가속 페달 %, 브레이크 페달 %, 조향각(도)
NORMAL_SCRIPTS: dict[str, Keyframes] = {
    "normal_city_drive": (
        (0, 0.0, 0.0, 0.0),
        (300, 0.0, 0.0, 0.0),
        (800, 45.0, 0.0, 0.0),
        (2400, 45.0, 0.0, 0.0),
        (2900, 0.0, 0.0, 0.0),
        (3600, 0.0, 0.0, 0.0),
        (3900, 0.0, 40.0, 0.0),
        (5400, 0.0, 40.0, 0.0),
        (5800, 0.0, 0.0, 0.0),
        (5900, 0.0, 0.0, 0.0),
        (6300, 55.0, 0.0, 0.0),
        (7500, 55.0, 0.0, 0.0),
        (7900, 25.0, 0.0, 0.0),
        (8200, 25.0, 0.0, 0.0),
        (8500, 0.0, 35.0, 0.0),
        (9100, 0.0, 35.0, 0.0),
        (9500, 0.0, 0.0, 0.0),
        (10000, 0.0, 0.0, 0.0),
    ),
    "normal_stop_and_go_hysteresis": (
        (0, 0.0, 0.0, 0.0),
        (200, 0.0, 0.0, 0.0),
        (500, 32.0, 0.0, 0.0),
        (1200, 32.0, 0.0, 0.0),
        (1600, 0.0, 0.0, 0.0),
        (1800, 0.0, 0.0, 0.0),
        (2100, 0.0, 8.0, 0.0),
        (2400, 0.0, 10.0, 0.0),
        (2700, 0.0, 6.0, 0.0),
        (3000, 0.0, 10.0, 0.0),
        (3300, 0.0, 6.0, 0.0),
        (3600, 0.0, 10.0, 0.0),
        (3950, 0.0, 10.0, 0.0),
        (4200, 0.0, 0.0, 0.0),
        (4500, 0.0, 0.0, 0.0),
        (4700, 30.0, 0.0, 0.0),
        (5300, 30.0, 0.0, 0.0),
        (5600, 0.0, 0.0, 0.0),
        (5900, 0.0, 0.0, 0.0),
        (6200, 0.0, 25.0, 0.0),
        (6900, 0.0, 25.0, 0.0),
        (7100, 0.0, 0.0, 0.0),
        (7400, 0.0, 0.0, 0.0),
        (7700, 0.0, 22.0, 0.0),
        (7850, 0.0, 22.0, 0.0),
        (8050, 0.0, 0.0, 0.0),
        (8300, 0.0, 0.0, 0.0),
        (8600, 28.0, 0.0, 0.0),
        (9200, 28.0, 0.0, 0.0),
        (9500, 0.0, 0.0, 0.0),
        (10000, 0.0, 0.0, 0.0),
    ),
    "normal_cornering_steer": (
        (0, 0.0, 0.0, 0.0),
        (300, 0.0, 0.0, 0.0),
        (800, 55.0, 0.0, 0.0),
        (2300, 55.0, 0.0, 0.0),
        (2700, 30.0, 0.0, 0.0),
        (2800, 30.0, 0.0, 0.0),
        (3800, 30.0, 0.0, 10.0),
        (4600, 30.0, 0.0, 10.0),
        (5000, 15.0, 0.0, 6.0),
        (5400, 15.0, 0.0, 0.0),
        (5700, 15.0, 14.0, 0.0),
        (6000, 15.0, 14.0, 0.0),
        (6300, 15.0, 0.0, 0.0),
        (6400, 15.0, 0.0, 0.0),
        (7300, 15.0, 0.0, -9.0),
        (8600, 15.0, 0.0, -9.0),
        (9000, 22.0, 0.0, -4.0),
        (9400, 22.0, 0.0, 0.0),
        (9800, 0.0, 0.0, 0.0),
        (10000, 0.0, 0.0, 0.0),
    ),
}

FAULT_DRIVE: Keyframes = (
    (0, 0.0, 0.0, 0.0),
    (300, 0.0, 0.0, 0.0),
    (650, 70.0, 0.0, 0.0),
    (3600, 70.0, 0.0, 0.0),
    (3750, 90.0, 0.0, 0.0),
    (4800, 90.0, 0.0, 0.0),
    (5400, 20.0, 0.0, 0.0),
    (5500, 20.0, 0.0, 0.0),
)

FAULT_DRIVE_STEER: Keyframes = (
    (0, 0.0, 0.0, 0.0),
    (300, 0.0, 0.0, 0.0),
    (650, 70.0, 0.0, 0.0),
    (3000, 70.0, 0.0, 0.0),
    (3600, 70.0, 0.0, 8.0),
    (3750, 90.0, 0.0, 8.0),
    (4800, 90.0, 0.0, 8.0),
    (5400, 20.0, 0.0, 0.0),
    (5500, 20.0, 0.0, 0.0),
)

#: 변화율 결함 전용 — t0 에서 실제 60 % 위에 90 % 가 떠오르는 계단(30 %)
FAULT_DRIVE_RATE: Keyframes = (
    (0, 0.0, 0.0, 0.0),
    (300, 0.0, 0.0, 0.0),
    (650, 70.0, 0.0, 0.0),
    (3300, 70.0, 0.0, 0.0),
    (3600, 60.0, 0.0, 0.0),
    (4200, 90.0, 0.0, 0.0),
    (4800, 90.0, 0.0, 0.0),
    (5400, 20.0, 0.0, 0.0),
    (5500, 20.0, 0.0, 0.0),
)


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    fault_kind: str
    description: str
    detection: str  # "detected" | "limitation"
    expected_reason: str | None
    expected_action: FaultAction | None
    window_end_ms: int


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "short_to_ground",
        "short_to_ground",
        "APS1 신호선 0 V(접지 단락) 600 ms → 레일 하한 100 mV 이하 탐지",
        "detected",
        "adc_short_to_ground",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "short_to_battery",
        "short_to_battery",
        "APS2 신호선 5 V(전원 단락) 600 ms → 레일 상한 4.9 V 이상 탐지",
        "detected",
        "adc_short_to_battery",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "open_circuit_stuck",
        "open_circuit_stuck",
        "APS1 값이 60 %에 고착(개방 회로)되고 APS2는 상승 → 단일 채널 고착 탐지",
        "detected",
        "sensor_frozen_open_circuit",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "dual_channel_drift_mismatch",
        "dual_channel_drift_mismatch",
        "APS1 에 +6 % 옵셋 이탈 → 이중 채널 차 3 % 초과 3표본 디바운스",
        "detected",
        "dual_channel_drift_mismatch",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "sensor_freeze_while_moving",
        "sensor_freeze_while_moving",
        "가속 중 앞왼 바퀴 펄스 카운트 고착 → 다른 바퀴 변화와 교차검사",
        "detected",
        "sensor_freeze_while_moving",
        FaultAction.DEGRADE_SPEED_LIMIT,
        4800,
    ),
    ScenarioSpec(
        "spike_noise_glitch",
        "spike_noise_glitch",
        "APS1 단일 표본 -45 % 스파이크 1틱(70→25 %) → 3표본 중앙값 필터가 거부",
        "detected",
        "spike_glitch_rejected",
        FaultAction.FILTERED_NO_ACTION,
        3610,
    ),
    ScenarioSpec(
        "rate_of_change_limit_exceed",
        "rate_of_change_limit_exceed",
        "APS1·APS2 한 틱 60→90 % 계단 → 변화율 25 %/틱 초과 탐지",
        "detected",
        "rate_of_change_limit_exceed",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "actuator_feedback_lag",
        "actuator_feedback_lag",
        "스로틀 피드백 굼뜬 추종(0.2 %/틱) → 오차 >10 % 250 ms 지속(이동 중) 탐지",
        "detected",
        "actuator_feedback_lag",
        FaultAction.LIMP_HOME,
        4400,
    ),
    ScenarioSpec(
        "actuator_stuck_command",
        "actuator_stuck_command",
        "스로틀 플레이트 물리 고착 → 오차 >10 % 100 ms 지속(정지) 탐지",
        "detected",
        "actuator_stuck_command",
        FaultAction.LIMP_HOME,
        4400,
    ),
    ScenarioSpec(
        "hysteresis_chatter_fault",
        "hysteresis_chatter_fault",
        "브레이크 페달·스위치 3↔14 % 채터 300 ms → 100 ms 창 전이 4회 탐지",
        "detected",
        "hysteresis_chatter_fault",
        FaultAction.LIMP_HOME,
        3900,
    ),
    ScenarioSpec(
        "implausible_brake_accel_overlap",
        "implausible_brake_accel_overlap",
        "가속 페달 40 %·브레이크 페달 40 % 동시 5표본 → 겹침 탐지",
        "detected",
        "implausible_brake_accel_overlap",
        FaultAction.TORQUE_CUT,
        4200,
    ),
    ScenarioSpec(
        "stale_adc_sample_age",
        "stale_adc_sample_age",
        "ADC 표본 시각 고정 → 표본 나이 50 ms 초과 탐지",
        "detected",
        "stale_adc_sample_age",
        FaultAction.SENSOR_TIMEOUT_HOLD,
        4200,
    ),
    ScenarioSpec(
        "steering_angle_mismatch",
        "steering_angle_mismatch",
        "조향각에 +25° 옵셋(실제 8°) → 좌우 휠 차-요 래이트 불일치 탐지",
        "detected",
        "steering_angle_mismatch",
        FaultAction.DEGRADE_SPEED_LIMIT,
        4800,
    ),
    ScenarioSpec(
        "wheel_speed_axle_mismatch",
        "wheel_speed_axle_mismatch",
        "뒤축 휠 스피드 ×1.15 이득 오차 → 앞뒤 축 차 4 km/h 초과 탐지",
        "detected",
        "wheel_speed_axle_mismatch",
        FaultAction.DEGRADE_SPEED_LIMIT,
        4800,
    ),
    ScenarioSpec(
        "dual_channel_equal_drift_unseen",
        "dual_channel_equal_drift_unseen",
        (
            "두 채널 공통 +5 % 이득 오차 1.2 s → 서로 정합·범위 안이라 탐지 없이 "
            "최대 4.5 % 편향(의도된 한계)"
        ),
        "limitation",
        None,
        None,
        4800,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {spec.key: spec for spec in SCENARIOS}


def _interp(kf: Keyframes, t_ms: int) -> tuple[float, float, float]:
    if t_ms <= kf[0][0]:
        return kf[0][1], kf[0][2], kf[0][3]
    for i in range(1, len(kf)):
        if t_ms <= kf[i][0]:
            t0, a0, b0, s0 = kf[i - 1]
            t1, a1, b1, s1 = kf[i]
            if t1 <= t0:
                return a1, b1, s1
            f = (t_ms - t0) / float(t1 - t0)
            return a0 + (a1 - a0) * f, b0 + (b1 - b0) * f, s0 + (s1 - s0) * f
    return kf[-1][1], kf[-1][2], kf[-1][3]


@dataclass
class TrialOutcome:
    key: str
    inject: bool
    detected: bool
    latency_ms: float | None
    reason: str | None
    action: str | None
    detections: int
    cleared: bool
    cleared_at_ms: int | None
    final_state: str
    final_torque_allow: float
    recovery_ms: int | None
    checks: dict[str, bool] = field(default_factory=dict)
    bias_pct: float | None = None
    max_latency_detection_ms: int | None = None


class _Rig:
    """10 ms 틱 가상 차량 + 센서 프레임 생성 + 모니터."""

    def __init__(self, seed: int, key: str, inject: bool) -> None:
        self.rng = SplitMix64(seed)
        self.key = key
        self.inject = inject
        self.mon = HilSensorMonitor()
        spec = SCENARIO_BY_KEY.get(key)
        self.spec = spec
        if spec is None:
            self.script = NORMAL_SCRIPTS[key]
            self.end_ms = NORMAL_END_MS
        else:
            if key == "steering_angle_mismatch":
                self.script = FAULT_DRIVE_STEER
            elif key == "rate_of_change_limit_exceed":
                self.script = FAULT_DRIVE_RATE
            else:
                self.script = FAULT_DRIVE
            self.end_ms = SCENARIO_END_MS
        self.t0 = FAULT_START_MS
        self.t1 = spec.window_end_ms if spec is not None else -1
        self.kind = spec.fault_kind if spec is not None else ""
        # 식물(plant)
        self.v = 0.0
        self.tps = 0.0
        self.tps_cmd = 0.0
        self.pos = [0.0, 0.0, 0.0, 0.0]
        self.pos_hist: list[deque[float]] = [deque(maxlen=11) for _ in range(4)]
        self.last_counts = (0, 0, 0, 0)
        self.plant_switch = HysteresisSwitch(
            BRAKE_SWITCH_ON_PCT, BRAKE_SWITCH_OFF_PCT
        )
        self.dist_m = 0.0
        self.max_speed_kmh = 0.0
        self.stop_events = 0
        self._was_moving = False
        # 센서 이력·고정값
        self.lag_fb: float | None = None
        self.adc_seq = 0
        self.frozen_aps1_raw: int | None = None
        self.frozen_wheel: int | None = None
        self.seq_at_t0 = 0
        self.observed_bias_pct = 0.0
        # 안전 명령 추적
        self.safe_cmd_ok = False
        self.cmd_limited_at: int | None = None

    def tick(self, t: int) -> None:
        app, bpp, steer = _interp(self.script, t)
        dt_s = TICK_MS / 1000.0
        tps_cmd = min(app, self.mon.torque_allow_pct)
        self.tps_cmd = tps_cmd
        stuck_now = (
            self.inject
            and self.kind == "actuator_stuck_command"
            and self.t0 <= t < self.t1
        )
        if not stuck_now:
            step = (tps_cmd - self.tps) * TPS_TAU_FACTOR
            if step > TPS_SLEW_PCT_PER_TICK:
                step = TPS_SLEW_PCT_PER_TICK
            elif step < -TPS_SLEW_PCT_PER_TICK:
                step = -TPS_SLEW_PCT_PER_TICK
            self.tps += step
        # 차량 종운동
        a = A_DRIVE_MPS2 * self.tps / 100.0
        if self.v > 0.0:
            a -= (
                BRAKE_DECEL_MPS2 * (bpp / 100.0)
                + DRAG_K * self.v * self.v
                + ROLL_RESIST_MPS2
            )
        v_new = self.v + a * dt_s
        if v_new < 0.0:
            v_new = 0.0
        self.v = v_new
        kmh = self.v * 3.6
        if kmh > self.max_speed_kmh:
            self.max_speed_kmh = kmh
        if kmh > 1.0:
            self._was_moving = True
        elif self._was_moving:
            self.stop_events += 1
            self._was_moving = False
        self.dist_m += self.v * dt_s
        # 바퀴 속도(자전거 모델) 와 펄스 위치
        omega = self.v * math.tan(math.radians(steer)) / F.WHEELBASE_M
        vl = max(0.0, self.v - omega * F.TRACK_M / 2.0)
        vr = max(0.0, self.v + omega * F.TRACK_M / 2.0)
        for wi, vw in enumerate((vl, vr, vl, vr)):
            self.pos[wi] += vw * dt_s / (F.TIRE_CIRCUMFERENCE_M / F.WHEEL_TEETH)
            self.pos_hist[wi].append(self.pos[wi])
        frame_new = t % WHEEL_FRAME_MS == 0 and t >= WHEEL_WINDOW_MS
        if frame_new:
            c = []
            for wi in range(4):
                h = self.pos_hist[wi]
                c.append(int(h[-1]) - int(h[0]))
            self.last_counts = (c[0], c[1], c[2], c[3])
        # 센서 프레임
        noise = self.rng.noise(ADC_NOISE_SIGMA_MV)
        raw1 = mv_to_adc(aps1_mv(app) + noise)
        raw2 = mv_to_adc(aps2_mv(app) + self.rng.noise(ADC_NOISE_SIGMA_MV))
        rawb = mv_to_adc(bpp_mv(bpp) + self.rng.noise(ADC_NOISE_SIGMA_MV))
        rawt = mv_to_adc(tps_mv(self.tps) + self.rng.noise(ADC_NOISE_SIGMA_MV))
        switch = self.plant_switch.feed(bpp)
        sas_x10 = int(round((steer + self.rng.noise(SAS_NOISE_SIGMA_DEG)) * 10.0))
        if sas_x10 > 5400:
            sas_x10 = 5400
        elif sas_x10 < -5400:
            sas_x10 = -5400
        self.adc_seq += 1
        ts = t
        seq = self.adc_seq
        counts = self.last_counts
        # 결함 주입
        inj = self.inject and self.t0 <= t < self.t1
        if inj:
            if t == self.t0:
                self.frozen_aps1_raw = raw1
                self.frozen_wheel = counts[0]
                self.seq_at_t0 = seq
            raw1, raw2, rawb, rawt, switch, sas_x10, ts, seq, counts = (
                self._inject_reading(
                    t, app, steer, raw1, raw2, rawb, rawt,
                    switch, sas_x10, ts, seq, counts,
                )
            )
            if self.kind == "dual_channel_equal_drift_unseen":
                bias = abs(app * EQUAL_DRIFT_GAIN - app)
                if bias > self.observed_bias_pct:
                    self.observed_bias_pct = bias
        sample = HilSample(
            t_ms=t,
            aps1_raw=raw1,
            aps2_raw=raw2,
            bpp_raw=rawb,
            tps_raw=rawt,
            adc_ts_ms=ts,
            adc_seq=seq,
            brake_switch=switch,
            wheel_counts=counts,
            wheel_frame_new=frame_new,
            sas_x10=sas_x10,
            tps_cmd_pct=tps_cmd,
        )
        self.mon.step(sample)
        # 안전 명령 적용 확인(첫 탐지 50 ms 뒤)
        dets = self.mon.detections
        if dets and not self.safe_cmd_ok and t >= dets[0].t_ms + 50:
            allow = dets[0].torque_allow_pct
            if allow >= 100.0:
                self.safe_cmd_ok = abs(tps_cmd - app) <= 0.01
            else:
                self.safe_cmd_ok = tps_cmd <= allow + 0.01 and tps_cmd < app
            self.cmd_limited_at = t

    def _inject_reading(
        self,
        t: int,
        app: float,
        steer: float,
        raw1: int,
        raw2: int,
        rawb: int,
        rawt: int,
        switch: bool,
        sas_x10: int,
        ts: int,
        seq: int,
        counts: tuple[int, int, int, int],
    ) -> tuple[
        int, int, int, int, bool, int, int, int, tuple[int, int, int, int]
    ]:
        k = self.kind
        if k == "short_to_ground":
            raw1 = 0
        elif k == "short_to_battery":
            raw2 = 4095
        elif k == "open_circuit_stuck":
            raw1 = self.frozen_aps1_raw or 0
        elif k == "dual_channel_drift_mismatch":
            raw1 = mv_to_adc(aps1_mv(app + DUAL_DRIFT_PCT))
        elif k == "spike_noise_glitch":
            raw1 = mv_to_adc(aps1_mv(app - SPIKE_DROP_PCT))
        elif k == "rate_of_change_limit_exceed":
            raw1 = mv_to_adc(aps1_mv(RATE_JUMP_TARGET_PCT))
            raw2 = mv_to_adc(aps2_mv(RATE_JUMP_TARGET_PCT))
        elif k == "actuator_feedback_lag":
            # 굼뜬 액추에이터: 피드백이 초당 20 %(0.2 %/틱) 속도로만 따라온다
            if self.lag_fb is None:
                self.lag_fb = self.tps
            delta = self.tps_cmd - self.lag_fb
            if delta > LAG_FOLLOW_SLEW_PCT_PER_TICK:
                delta = LAG_FOLLOW_SLEW_PCT_PER_TICK
            elif delta < -LAG_FOLLOW_SLEW_PCT_PER_TICK:
                delta = -LAG_FOLLOW_SLEW_PCT_PER_TICK
            self.lag_fb += delta
            rawt = mv_to_adc(tps_mv(self.lag_fb) + self.rng.noise(ADC_NOISE_SIGMA_MV))
        elif k == "hysteresis_chatter_fault":
            phase = ((t - self.t0) // TICK_MS) % 2
            p = CHATTER_HIGH_PCT if phase == 0 else CHATTER_LOW_PCT
            rawb = mv_to_adc(bpp_mv(p))
            switch = p >= 10.0
        elif k == "implausible_brake_accel_overlap":
            raw1 = mv_to_adc(aps1_mv(OVERLAP_READING_PCT))
            raw2 = mv_to_adc(aps2_mv(OVERLAP_READING_PCT))
            rawb = mv_to_adc(bpp_mv(OVERLAP_READING_PCT))
        elif k == "stale_adc_sample_age":
            ts = self.t0
            seq = self.seq_at_t0
        elif k == "steering_angle_mismatch":
            sas_x10 = int(round((steer + STEER_OFFSET_DEG) * 10.0))
        elif k == "wheel_speed_axle_mismatch":
            fl, fr, rl, rr = counts
            counts = (
                fl,
                fr,
                int(round(rl * REAR_GAIN)),
                int(round(rr * REAR_GAIN)),
            )
        elif k == "sensor_freeze_while_moving":
            fl, fr, rl, rr = counts
            counts = (self.frozen_wheel or 0, fr, rl, rr)
        elif k == "dual_channel_equal_drift_unseen":
            p = app * EQUAL_DRIFT_GAIN
            raw1 = mv_to_adc(aps1_mv(p))
            raw2 = mv_to_adc(aps2_mv(p))
        return raw1, raw2, rawb, rawt, switch, sas_x10, ts, seq, counts


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & 0xFFFFFFFFFFFFFFFF


def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(median(list(values)), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


def run_trial(key: str, seed: int, inject: bool = True) -> TrialOutcome:
    rig = _Rig(seed=seed, key=key, inject=inject)
    for t in range(0, rig.end_ms, TICK_MS):
        rig.tick(t)
    mon = rig.mon
    dets = mon.detections
    first = dets[0] if dets else None
    spec = SCENARIO_BY_KEY.get(key)
    checks: dict[str, bool] = {}
    if inject and spec is not None and spec.detection == "detected":
        latent_ok = first is not None and first.reason == spec.expected_reason
        pre_act_ok = (
            first is not None
            and first.action == spec.expected_action
            and abs(
                first.torque_allow_pct
                - F.TORQUE_ALLOW_BY_ACTION[spec.expected_action]
            )
            < 1e-9
        )
        if spec.expected_action is FaultAction.FILTERED_NO_ACTION:
            end_app = _interp(rig.script, rig.end_ms - TICK_MS)[0]
            checks = {
                "detected": latent_ok,
                "action_ok": pre_act_ok,
                "no_torque_change": not mon.torque_dropped,
                "filtered_value_ok": abs(mon.last_adc_pct[0] - end_app) <= 1.0,
                "final_normal": (
                    mon.state is FaultState.NORMAL
                    and abs(mon.torque_allow_pct - 100.0) < 1e-9
                ),
            }
        else:
            checks = {
                "detected": latent_ok,
                "action_ok": pre_act_ok,
                "safe_cmd_applied": rig.safe_cmd_ok,
                "single_episode": len(dets) == 1 and mon.clear_count == 1,
                "cleared": mon.cleared_at_ms is not None,
                "final_normal": (
                    mon.state is FaultState.NORMAL
                    and abs(mon.torque_allow_pct - 100.0) < 1e-9
                ),
            }
    elif inject and spec is not None:
        checks = {
            "no_detection": not dets,
            "final_normal": (
                mon.state is FaultState.NORMAL
                and abs(mon.torque_allow_pct - 100.0) < 1e-9
            ),
        }
    else:
        checks = {
            "control_clean": not dets and mon.state is FaultState.NORMAL,
        }
    latency = float(first.t_ms - FAULT_START_MS) if first is not None else None
    recovery_ms = (
        int(mon.cleared_at_ms - first.t_ms)
        if first is not None and mon.cleared_at_ms is not None
        else None
    )
    return TrialOutcome(
        key=key,
        inject=inject,
        detected=first is not None,
        latency_ms=latency,
        reason=first.reason if first is not None else None,
        action=first.action.value if first is not None else None,
        detections=len(dets),
        cleared=mon.cleared_at_ms is not None,
        cleared_at_ms=mon.cleared_at_ms,
        final_state=mon.state.value,
        final_torque_allow=mon.torque_allow_pct,
        recovery_ms=recovery_ms,
        checks=checks,
        bias_pct=round(rig.observed_bias_pct, 4)
        if spec is not None and spec.detection == "limitation"
        else None,
        max_latency_detection_ms=first.t_ms if first is not None else None,
    )


# ── 정상 주행 블록 ──────────────────────────────────────────────────────────
def _run_normal_once(suite: str, seed: int) -> dict[str, Any]:
    rig = _Rig(seed=seed, key=suite, inject=False)
    for t in range(0, rig.end_ms, TICK_MS):
        rig.tick(t)
    m = rig.mon
    return {
        "detections": len(m.detections),
        "ticks": rig.end_ms // TICK_MS,
        "distance_m": rig.dist_m,
        "max_speed_kmh": rig.max_speed_kmh,
        "stop_events": rig.stop_events,
        "switch_rise": m.switch_rise_count,
        "dual": m.peak_dual_diff_pct,
        "rate": m.peak_rate_pct_per_tick,
        "act": m.peak_actuator_err_pct,
        "steer": m.peak_steer_delta_err_kmh,
        "axle": m.peak_axle_diff_kmh,
        "chatter": m.peak_chatter_transitions,
        "overlap": m.peak_overlap_ticks,
        "age": float(m.peak_adc_age_ms),
        "min_margin": m.min_operating_margin_mv,
        "final_state": m.state.value,
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    totals = {
        "trials": 0,
        "false_alarms": 0,
        "ticks": 0,
        "distance_m": 0.0,
        "stop_events": 0,
        "switch_rise": 0,
    }
    peaks: dict[str, float] = {
        "peak_dual_diff_pct": 0.0,
        "peak_rate_pct_per_tick": 0.0,
        "peak_actuator_err_pct": 0.0,
        "peak_steer_delta_err_kmh": 0.0,
        "peak_axle_diff_kmh": 0.0,
        "peak_chatter_transitions": 0.0,
        "peak_overlap_ticks": 0.0,
        "peak_adc_age_ms": 0.0,
    }
    min_margin = 9999.0
    max_speed = 0.0
    for sidx, suite in enumerate(NORMAL_SUITES):
        fa = 0
        s_dist = 0.0
        s_stops = 0
        s_switch = 0
        s_max_speed = 0.0
        s_peaks = {
            "dual": 0.0,
            "rate": 0.0,
            "act": 0.0,
            "steer": 0.0,
            "axle": 0.0,
            "chatter": 0.0,
            "overlap": 0.0,
            "age": 0.0,
        }
        s_min_margin = 9999.0
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, 60 + sidx, trial)
            row = _run_normal_once(suite, seed)
            fa += int(row["detections"] > 0)
            s_dist += float(row["distance_m"])
            s_stops += int(row["stop_events"])
            s_switch += int(row["switch_rise"])
            s_max_speed = max(s_max_speed, float(row["max_speed_kmh"]))
            for k in s_peaks:
                s_peaks[k] = max(s_peaks[k], float(row[k]))
            s_min_margin = min(s_min_margin, float(row["min_margin"]))
        totals["trials"] += normal_trials
        totals["false_alarms"] += fa
        totals["ticks"] += normal_trials * (NORMAL_END_MS // TICK_MS)
        totals["distance_m"] += s_dist
        totals["stop_events"] += s_stops
        totals["switch_rise"] += s_switch
        max_speed = max(max_speed, s_max_speed)
        min_margin = min(min_margin, s_min_margin)
        peaks["peak_dual_diff_pct"] = max(peaks["peak_dual_diff_pct"], s_peaks["dual"])
        peaks["peak_rate_pct_per_tick"] = max(
            peaks["peak_rate_pct_per_tick"], s_peaks["rate"]
        )
        peaks["peak_actuator_err_pct"] = max(
            peaks["peak_actuator_err_pct"], s_peaks["act"]
        )
        peaks["peak_steer_delta_err_kmh"] = max(
            peaks["peak_steer_delta_err_kmh"], s_peaks["steer"]
        )
        peaks["peak_axle_diff_kmh"] = max(peaks["peak_axle_diff_kmh"], s_peaks["axle"])
        peaks["peak_chatter_transitions"] = max(
            peaks["peak_chatter_transitions"], s_peaks["chatter"]
        )
        peaks["peak_overlap_ticks"] = max(
            peaks["peak_overlap_ticks"], s_peaks["overlap"]
        )
        peaks["peak_adc_age_ms"] = max(peaks["peak_adc_age_ms"], s_peaks["age"])
        suites[suite] = {
            "trials": normal_trials,
            "false_alarms": fa,
            "ticks": normal_trials * (NORMAL_END_MS // TICK_MS),
            "distance_km": round(s_dist / 1000.0, 3),
            "max_speed_kmh": round(s_max_speed, 3),
            "stop_events": s_stops,
            "brake_switch_rise": s_switch,
            "peak_dual_diff_pct": round(s_peaks["dual"], 4),
            "peak_rate_pct_per_tick": round(s_peaks["rate"], 4),
            "peak_actuator_err_pct": round(s_peaks["act"], 4),
            "peak_steer_delta_err_kmh": round(s_peaks["steer"], 4),
            "peak_axle_diff_kmh": round(s_peaks["axle"], 4),
            "peak_chatter_transitions": int(s_peaks["chatter"]),
            "peak_overlap_ticks": int(s_peaks["overlap"]),
            "peak_adc_age_ms": round(s_peaks["age"], 3),
            "min_operating_margin_mv": round(s_min_margin, 3),
        }
    return {
        "trials": totals["trials"],
        "false_alarms": totals["false_alarms"],
        "false_positive_rate_pct": round(
            100.0 * totals["false_alarms"] / max(1, totals["trials"]), 4
        ),
        "wilson95_upper_pct": round(
            wilson_upper_pct(int(totals["false_alarms"]), int(totals["trials"])), 4
        ),
        "ticks": totals["ticks"],
        "distance_km": round(totals["distance_m"] / 1000.0, 3),
        "max_speed_kmh": round(max_speed, 3),
        "stop_events": totals["stop_events"],
        "brake_switch_rise": totals["switch_rise"],
        "margins": {
            "peak_dual_diff_pct": round(peaks["peak_dual_diff_pct"], 4),
            "peak_rate_pct_per_tick": round(peaks["peak_rate_pct_per_tick"], 4),
            "peak_actuator_err_pct": round(peaks["peak_actuator_err_pct"], 4),
            "peak_steer_delta_err_kmh": round(peaks["peak_steer_delta_err_kmh"], 4),
            "peak_axle_diff_kmh": round(peaks["peak_axle_diff_kmh"], 4),
            "peak_chatter_transitions": int(peaks["peak_chatter_transitions"]),
            "peak_overlap_ticks": int(peaks["peak_overlap_ticks"]),
            "peak_adc_age_ms": round(peaks["peak_adc_age_ms"], 3),
            "min_operating_margin_mv": round(min_margin, 3),
        },
        "suites": suites,
    }


# ── 결함 시나리오 블록 ──────────────────────────────────────────────────────
def _scenario_block(
    spec: ScenarioSpec,
    index: int,
    trials: int,
    base_seed: int,
) -> dict[str, Any]:
    detected_n = 0
    recovered_n = 0
    control_fa = 0
    latencies: list[float] = []
    recovery_ms_list: list[float] = []
    reason_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    final_statuses: Counter[str] = Counter()
    check_counts: Counter[str] = Counter()
    check_names: list[str] = []
    biases: list[float] = []
    for trial in range(trials):
        seed = _trial_seed(base_seed, index + 2, trial)
        out = run_trial(spec.key, seed, inject=True)
        final_statuses[out.final_state] += 1
        if out.reason is not None:
            reason_counts[out.reason] += 1
        if out.action is not None:
            action_counts[out.action] += 1
        if out.detected:
            detected_n += 1
        if spec.detection == "detected" and out.checks and all(out.checks.values()):
            recovered_n += 1
        if out.latency_ms is not None:
            latencies.append(out.latency_ms)
        if out.recovery_ms is not None:
            recovery_ms_list.append(float(out.recovery_ms))
        for name, ok in out.checks.items():
            if name not in check_names:
                check_names.append(name)
            if ok:
                check_counts[name] += 1
        if out.bias_pct is not None:
            biases.append(out.bias_pct)
        ctrl = run_trial(spec.key, seed, inject=False)
        if ctrl.detected or ctrl.final_state != "normal":
            control_fa += 1
    return {
        "key": spec.key,
        "fault_kind": spec.fault_kind,
        "description": spec.description,
        "detection": spec.detection,
        "expected_reason": spec.expected_reason,
        "expected_action": spec.expected_action.value if spec.expected_action else None,
        "window_end_ms": spec.window_end_ms,
        "trials": trials,
        "detected": detected_n,
        "recovered": recovered_n,
        "latency_ms": _latency_stats(latencies),
        "recovery_ms": _latency_stats(recovery_ms_list),
        "reason_counts": dict(sorted(reason_counts.items())),
        "action_counts": dict(sorted(action_counts.items())),
        "final_status_counts": dict(final_statuses),
        "check_counts": {k: check_counts[k] for k in check_names},
        "control_trials": trials,
        "control_false_alarms": control_fa,
        "bias_pct": _latency_stats(biases) if biases else None,
    }


# ── 계약·벡터 ───────────────────────────────────────────────────────────────
def _vectors() -> dict[str, Any]:
    pedal = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    throttle = F.pack_throttle_steer_frame(2048, 500, 123, 0x11)
    wheel = F.pack_wheel_frame(45, 46, 44, 45, 100, 7)
    status = F.pack_adc_status_frame(1000, 4000)
    return {
        "frames": {
            "pedal": pedal.data.hex().upper(),
            "throttle_steer": throttle.data.hex().upper(),
            "wheel": wheel.data.hex().upper(),
            "adc_status": status.data.hex().upper(),
        },
        "frame_ids": {
            "pedal": pedal.frame_id,
            "throttle_steer": throttle.frame_id,
            "wheel": wheel.frame_id,
            "adc_status": status.frame_id,
        },
        "frame_dlc": {
            "pedal": pedal.dlc,
            "throttle_steer": throttle.dlc,
            "wheel": wheel.dlc,
            "adc_status": status.dlc,
        },
        "adc": {
            "lsb_mv": round(F.ADC_LSB_MV, 6),
            "raw_2375_mv": round(F.adc_to_mv(2375), 4),
            "mv_2900_raw": F.mv_to_adc(2900.0),
            "aps1_60pct_raw": F.mv_to_adc(aps1_mv(60.0)),
            "aps2_60pct_raw": F.mv_to_adc(aps2_mv(60.0)),
            "bpp_20pct_raw": F.mv_to_adc(bpp_mv(20.0)),
            "tps_50pct_raw": F.mv_to_adc(tps_mv(50.0)),
            "aps1_60pct_mv": aps1_mv(60.0),
            "aps2_60pct_mv": aps2_mv(60.0),
            "ground_raw": F.mv_to_adc(0.0),
            "battery_raw": F.mv_to_adc(5000.0),
        },
        "wheel": {
            "kmh_per_count": round(F.WHEEL_KMH_PER_COUNT, 6),
            "count45_kmh": wheel_count_to_kmh(45.0),
            "kmh33_75_count": F.kmh_to_wheel_count(33.75),
            "teeth": F.WHEEL_TEETH,
            "circumference_m": F.TIRE_CIRCUMFERENCE_M,
            "window_ms": F.WHEEL_WINDOW_MS,
        },
        "steer": {
            "expected_lr_delta_kmh_33_75_10deg": round(
                F.steering_expected_lr_delta_kmh(33.75, 10.0), 6
            ),
            "expected_lr_delta_kmh_33_75_35deg": round(
                F.steering_expected_lr_delta_kmh(33.75, 35.0), 6
            ),
            "expected_lr_delta_kmh_zero_speed": 0.0,
        },
        "glitch": {
            "deviation_pct": GLITCH_DEVIATION_PCT,
            "dev_raw": F.GLITCH_DEV_RAW,
            "spike_raw_delta_45pct": F.mv_to_adc(aps1_mv(70.0))
            - F.mv_to_adc(aps1_mv(70.0 - SPIKE_DROP_PCT)),
        },
        "injection": {
            "dual_drift_pct": DUAL_DRIFT_PCT,
            "spike_drop_pct": SPIKE_DROP_PCT,
            "rate_jump_target_pct": RATE_JUMP_TARGET_PCT,
            "lag_follow_slew_pct_per_tick": LAG_FOLLOW_SLEW_PCT_PER_TICK,
            "chatter_high_pct": CHATTER_HIGH_PCT,
            "chatter_low_pct": CHATTER_LOW_PCT,
            "overlap_reading_pct": OVERLAP_READING_PCT,
            "steer_offset_deg": STEER_OFFSET_DEG,
            "rear_gain": REAR_GAIN,
            "equal_drift_gain": EQUAL_DRIFT_GAIN,
        },
    }


def _signal_catalog() -> list[dict[str, str]]:
    out = []
    for reason in F.REASON_ORDER:
        action = F.REASON_ACTION[reason]
        out.append(
            {
                "reason": reason,
                "action": action.value,
                "torque_allow_pct": str(F.TORQUE_ALLOW_BY_ACTION[action]),
            }
        )
    out.append(
        {
            "reason": "spike_glitch_rejected",
            "action": FaultAction.FILTERED_NO_ACTION.value,
            "torque_allow_pct": "100.0",
        }
    )
    return out


def _config(
    normal_trials: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "tick_ms": TICK_MS,
        "normal_end_ms": NORMAL_END_MS,
        "scenario_end_ms": SCENARIO_END_MS,
        "fault_start_ms": FAULT_START_MS,
        "normal_suites": list(NORMAL_SUITES),
        "thresholds": {
            "operating_min_mv": F.OPERATING_MIN_MV,
            "operating_max_mv": F.OPERATING_MAX_MV,
            "rail_low_mv": F.RAIL_LOW_MV,
            "rail_high_mv": F.RAIL_HIGH_MV,
            "dual_channel_tol_pct": DUAL_CHANNEL_TOL_PCT,
            "dual_channel_debounce_ticks": DUAL_CHANNEL_DEBOUNCE_TICKS,
            "frozen_channel_ticks": FROZEN_CHANNEL_TICKS,
            "frozen_channel_other_delta_pct": FROZEN_CHANNEL_OTHER_DELTA_PCT,
            "rate_limit_pct_per_tick": RATE_LIMIT_PCT_PER_TICK,
            "glitch_deviation_pct": GLITCH_DEVIATION_PCT,
            "brake_switch_on_pct": BRAKE_SWITCH_ON_PCT,
            "brake_switch_off_pct": BRAKE_SWITCH_OFF_PCT,
            "brake_switch_debounce_ticks": BRAKE_SWITCH_DEBOUNCE_TICKS,
            "chatter_window_ms": CHATTER_WINDOW_MS,
            "chatter_transitions": CHATTER_TRANSITIONS,
            "overlap_app_pct": OVERLAP_APP_PCT,
            "overlap_bpp_pct": OVERLAP_BPP_PCT,
            "overlap_debounce_ticks": OVERLAP_DEBOUNCE_TICKS,
            "actuator_error_pct": ACTUATOR_ERROR_PCT,
            "actuator_stuck_ticks": ACTUATOR_STUCK_TICKS,
            "actuator_lag_ticks": ACTUATOR_LAG_TICKS,
            "actuator_static_window_ticks": ACTUATOR_STATIC_WINDOW_TICKS,
            "actuator_static_pct": ACTUATOR_STATIC_PCT,
            "actuator_grace_ms": ACTUATOR_GRACE_MS,
            "stale_adc_age_ms": STALE_ADC_AGE_MS,
            "wheel_freeze_frames": WHEEL_FREEZE_FRAMES,
            "wheel_freeze_partner_delta_kmh": WHEEL_FREEZE_PARTNER_DELTA_KMH,
            "wheel_axle_tol_kmh": WHEEL_AXLE_TOL_KMH,
            "wheel_check_debounce_frames": WHEEL_CHECK_DEBOUNCE_FRAMES,
            "steer_tol_kmh": STEER_TOL_KMH,
            "steer_min_speed_kmh": STEER_MIN_SPEED_KMH,
            "recovery_hold_ms": RECOVERY_HOLD_MS,
        },
        "environment": {
            "a_drive_mps2": A_DRIVE_MPS2,
            "brake_decel_mps2": BRAKE_DECEL_MPS2,
            "drag_k": DRAG_K,
            "roll_resist_mps2": ROLL_RESIST_MPS2,
            "tps_tau_factor": TPS_TAU_FACTOR,
            "tps_slew_pct_per_tick": TPS_SLEW_PCT_PER_TICK,
            "adc_noise_sigma_mv": ADC_NOISE_SIGMA_MV,
            "sas_noise_sigma_deg": SAS_NOISE_SIGMA_DEG,
        },
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 3갈래·결함 14종 + 한계 1종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(spec, index, fault_trials, base_seed)
    elapsed = time.perf_counter() - started

    target_specs = [s for s in SCENARIOS if s.detection == "detected"]
    limitation_specs = [s for s in SCENARIOS if s.detection == "limitation"]
    target_trials = len(target_specs) * fault_trials
    detected = sum(int(scenarios[s.key]["detected"]) for s in target_specs)
    recovered = sum(int(scenarios[s.key]["recovered"]) for s in target_specs)
    limitation_detected = sum(
        int(scenarios[s.key]["detected"]) for s in limitation_specs
    )
    total_control = sum(int(s["control_false_alarms"]) for s in scenarios.values())
    total_fault_trials = len(SCENARIOS) * fault_trials
    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/hil_sensor_plausibility",
        "title": TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(normal_trials, fault_trials, base_seed),
        "vectors": _vectors(),
        "signal_catalog": _signal_catalog(),
        "normal": normal,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_fault_trials,
            "detected_scenarios": len(target_specs),
            "target_trials": target_trials,
            "detected": detected,
            "detection_rate_pct": round(100.0 * detected / max(1, target_trials), 4),
            "recovered": recovered,
            "recovery_rate_pct": round(100.0 * recovered / max(1, target_trials), 4),
            "limitation_scenarios": len(limitation_specs),
            "limitation_keys": [s.key for s in limitation_specs],
            "limitation_trials": len(limitation_specs) * fault_trials,
            "limitation_detected": limitation_detected,
            "control_trials": total_fault_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_false_alarms": int(normal["false_alarms"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="가상 차량 HIL 센서/액추에이터 결함 주입"
    )
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 틱 {normal['ticks']} · "
        f"주행 {normal['distance_km']} km"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        print(
            f"{key:32s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"사유 {dict(scn['reason_counts'])} 대조 오탐 "
            f"{scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['detected_scenarios']}종 × {args.fault_trials}회 = "
        f"탐지 {totals['detected']}/{totals['target_trials']} · 복구 "
        f"{totals['recovered']}/{totals['target_trials']} · 한계 "
        f"{totals['limitation_scenarios']}종 탐지 {totals['limitation_detected']}/"
        f"{totals['limitation_trials']} · 대조 오탐 "
        f"{totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
