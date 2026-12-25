"""차량 SW QA #8 게이트 — 가상 차량 HIL 센서/액추에이터 플라우지빌리티의 수치 계약.

`hil_sim.run_experiment()` 결과(run.json)를 입력으로 프레임 코덱·ADC/휠/조향 변환,
모니터 규칙(경계·변화율·이중 채널·고착·히스테리시스/채터·액추에이터·휠·조향·stale),
정상 주행 3갈래, 결함 14종 + 의도된 한계 1종, 정상 대조, 재현·설정 계약을 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/hil_sensor_plausibility/gate_hil08.py \\
        --json reports/vehicle-sw-hil08/run.json \\
        --gate-json reports/vehicle-sw-hil08/gate.json \\
        --txt reports/vehicle-sw-hil08/gate-run.txt
    python3 experiments/vehicle_sw/hil_sensor_plausibility/gate_hil08.py \\
        --from-json reports/vehicle-sw-hil08/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.hil_sensor_plausibility import hil_sim as M
from experiments.vehicle_sw.hil_sensor_plausibility import sensors as F
from experiments.vehicle_sw.hil_sensor_plausibility.sensors import (
    ACTUATOR_ERROR_PCT,
    ACTUATOR_GRACE_MS,
    CHATTER_TRANSITIONS,
    DUAL_CHANNEL_TOL_PCT,
    GLITCH_DEV_RAW,
    OVERLAP_DEBOUNCE_TICKS,
    RATE_LIMIT_PCT_PER_TICK,
    STALE_ADC_AGE_MS,
    STEER_TOL_KMH,
    TICK_MS,
    WHEEL_AXLE_TOL_KMH,
    Debouncer,
    FaultState,
    FrameError,
    GlitchFilter,
    HilSample,
    HilSensorMonitor,
    HysteresisSwitch,
    SplitMix64,
    aps1_mv,
    aps1_pct,
    aps2_mv,
    aps2_pct,
    bpp_mv,
    bpp_pct,
    median3,
    mv_to_adc,
    tps_mv,
    tps_pct,
    wheel_count_to_kmh,
    wilson_upper_pct,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-hil08" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-hil08" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-hil08" / "gate-run.txt"

EXPECTED_FRAMES: dict[str, str] = {
    "pedal": "094704A404292A4F",
    "throttle_steer": "080001F4007B1189",
    "wheel": "2D2E2C2D6407001F",
    "adc_status": "03E800000FA09A",
}
EXPECTED_FRAME_IDS: dict[str, int] = {
    "pedal": 0x310,
    "throttle_steer": 0x311,
    "wheel": 0x312,
    "adc_status": 0x313,
}
EXPECTED_FRAME_DLC: dict[str, int] = {
    "pedal": 8,
    "throttle_steer": 8,
    "wheel": 8,
    "adc_status": 7,
}

THRESHOLD_CONTRACT: dict[str, float] = {
    "operating_min_mv": 200.0,
    "operating_max_mv": 4800.0,
    "rail_low_mv": 100.0,
    "rail_high_mv": 4900.0,
    "dual_channel_tol_pct": 3.0,
    "dual_channel_debounce_ticks": 3.0,
    "frozen_channel_ticks": 10.0,
    "frozen_channel_other_delta_pct": 3.0,
    "rate_limit_pct_per_tick": 25.0,
    "glitch_deviation_pct": 35.0,
    "brake_switch_on_pct": 12.0,
    "brake_switch_off_pct": 5.0,
    "brake_switch_debounce_ticks": 2.0,
    "chatter_window_ms": 100.0,
    "chatter_transitions": 4.0,
    "overlap_app_pct": 20.0,
    "overlap_bpp_pct": 20.0,
    "overlap_debounce_ticks": 5.0,
    "actuator_error_pct": 10.0,
    "actuator_stuck_ticks": 10.0,
    "actuator_lag_ticks": 25.0,
    "actuator_static_window_ticks": 16.0,
    "actuator_static_pct": 1.0,
    "actuator_grace_ms": 600.0,
    "stale_adc_age_ms": 50.0,
    "wheel_freeze_frames": 5.0,
    "wheel_freeze_partner_delta_kmh": 2.25,
    "wheel_axle_tol_kmh": 4.0,
    "wheel_check_debounce_frames": 2.0,
    "steer_tol_kmh": 3.0,
    "steer_min_speed_kmh": 10.0,
    "recovery_hold_ms": 300.0,
}
ENV_CONTRACT: dict[str, float] = {
    "a_drive_mps2": 6.0,
    "brake_decel_mps2": 8.0,
    "drag_k": 0.0008,
    "roll_resist_mps2": 0.15,
    "tps_tau_factor": 0.5,
    "tps_slew_pct_per_tick": 4.0,
    "adc_noise_sigma_mv": 2.0,
    "sas_noise_sigma_deg": 0.15,
}

REASON_ACTION_CONTRACT: dict[str, tuple[str, float]] = {
    "stale_adc_sample_age": ("sensor_timeout_hold", 20.0),
    "adc_short_to_ground": ("torque_cut", 0.0),
    "adc_short_to_battery": ("torque_cut", 0.0),
    "adc_out_of_range": ("torque_cut", 0.0),
    "rate_of_change_limit_exceed": ("torque_cut", 0.0),
    "sensor_frozen_open_circuit": ("torque_cut", 0.0),
    "dual_channel_drift_mismatch": ("torque_cut", 0.0),
    "implausible_brake_accel_overlap": ("torque_cut", 0.0),
    "hysteresis_chatter_fault": ("limp_home", 7.0),
    "actuator_stuck_command": ("limp_home", 7.0),
    "actuator_feedback_lag": ("limp_home", 7.0),
    "sensor_freeze_while_moving": ("degrade_speed_limit", 100.0),
    "wheel_speed_axle_mismatch": ("degrade_speed_limit", 100.0),
    "steering_angle_mismatch": ("degrade_speed_limit", 100.0),
    "spike_glitch_rejected": ("filtered_no_action", 100.0),
}

NORMAL_CHECK_NAMES: dict[str, list[str]] = {
    "short_to_ground": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "short_to_battery": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "open_circuit_stuck": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "dual_channel_drift_mismatch": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "sensor_freeze_while_moving": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "spike_noise_glitch": [
        "detected", "action_ok", "no_torque_change", "filtered_value_ok",
        "final_normal",
    ],
    "rate_of_change_limit_exceed": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "actuator_feedback_lag": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "actuator_stuck_command": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "hysteresis_chatter_fault": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "implausible_brake_accel_overlap": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "stale_adc_sample_age": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "steering_angle_mismatch": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
    "wheel_speed_axle_mismatch": [
        "detected", "action_ok", "safe_cmd_applied", "single_episode",
        "cleared", "final_normal",
    ],
}

#: 결함 시나리오별 수치 계약 — 사유·동작·지연(중앙/min/max)·복구 지연(중앙)
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "short_to_ground": {
        "reason": "adc_short_to_ground",
        "action": "torque_cut",
        "latency": (10.0, 10.0, 10.0),
        "recovery_median": 890.0,
    },
    "short_to_battery": {
        "reason": "adc_short_to_battery",
        "action": "torque_cut",
        "latency": (10.0, 10.0, 10.0),
        "recovery_median": 890.0,
    },
    "open_circuit_stuck": {
        "reason": "sensor_frozen_open_circuit",
        "action": "torque_cut",
        "latency": (100.0, 70.0, 100.0),
        "recovery_median": 790.0,
    },
    "dual_channel_drift_mismatch": {
        "reason": "dual_channel_drift_mismatch",
        "action": "torque_cut",
        "latency": (30.0, 30.0, 30.0),
        "recovery_median": 870.0,
    },
    "sensor_freeze_while_moving": {
        "reason": "sensor_freeze_while_moving",
        "action": "degrade_speed_limit",
        "latency": (250.0, 250.0, 250.0),
        "recovery_median": 1240.0,
    },
    "spike_noise_glitch": {
        "reason": "spike_glitch_rejected",
        "action": "filtered_no_action",
        "latency": (10.0, 10.0, 10.0),
        "recovery_median": None,
    },
    "rate_of_change_limit_exceed": {
        "reason": "rate_of_change_limit_exceed",
        "action": "torque_cut",
        "latency": (10.0, 10.0, 10.0),
        "recovery_median": 300.0,
    },
    "actuator_feedback_lag": {
        "reason": "actuator_feedback_lag",
        "action": "limp_home",
        "latency": (330.0, 330.0, 330.0),
        "recovery_median": 300.0,
    },
    "actuator_stuck_command": {
        "reason": "actuator_stuck_command",
        "action": "limp_home",
        "latency": (170.0, 170.0, 170.0),
        "recovery_median": 300.0,
    },
    "hysteresis_chatter_fault": {
        "reason": "hysteresis_chatter_fault",
        "action": "limp_home",
        "latency": (30.0, 30.0, 30.0),
        "recovery_median": 630.0,
    },
    "implausible_brake_accel_overlap": {
        "reason": "implausible_brake_accel_overlap",
        "action": "torque_cut",
        "latency": (50.0, 50.0, 50.0),
        "recovery_median": 850.0,
    },
    "stale_adc_sample_age": {
        "reason": "stale_adc_sample_age",
        "action": "sensor_timeout_hold",
        "latency": (60.0, 60.0, 60.0),
        "recovery_median": 830.0,
    },
    "steering_angle_mismatch": {
        "reason": "steering_angle_mismatch",
        "action": "degrade_speed_limit",
        "latency": (50.0, 50.0, 50.0),
        "recovery_median": 1440.0,
    },
    "wheel_speed_axle_mismatch": {
        "reason": "wheel_speed_axle_mismatch",
        "action": "degrade_speed_limit",
        "latency": (50.0, 50.0, 50.0),
        "recovery_median": 1440.0,
    },
}

LIMITATION_KEY = "dual_channel_equal_drift_unseen"

NORMAL_MARGIN_CONTRACT: dict[str, float] = {
    "peak_dual_diff_pct": 0.4579,
    "peak_rate_pct_per_tick": 1.7399,
    "peak_actuator_err_pct": 3.1624,
    "peak_steer_delta_err_kmh": 1.1298,
    "peak_axle_diff_kmh": 0.0,
    "peak_chatter_transitions": 1.0,
    "peak_overlap_ticks": 0.0,
    "peak_adc_age_ms": 0.0,
    "min_operating_margin_mv": 44.2,
}

SUITE_CONTRACT: dict[str, dict[str, Any]] = {
    "normal_city_drive": {
        "distance_km": 5.779,
        "max_speed_kmh": 20.581,
        "stop_events": 200,
        "brake_switch_rise": 400,
    },
    "normal_stop_and_go_hysteresis": {
        "distance_km": 1.399,
        "max_speed_kmh": 6.513,
        "stop_events": 400,
        "brake_switch_rise": 400,
    },
    "normal_cornering_steer": {
        "distance_km": 16.236,
        "max_speed_kmh": 45.113,
        "stop_events": 0,
        "brake_switch_rise": 200,
    },
}


def _add(
    checks: list[dict[str, Any]],
    group: str,
    cid: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool | None = None,
) -> None:
    if ok is None:
        ok = expected == actual
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


# ── 코덱·변환 검사 ─────────────────────────────────────────────────────────
def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]
    g = "codec"
    for name, hexv in EXPECTED_FRAMES.items():
        _add(checks, g, f"codec.frame.{name}.hex", f"{name} 프레임 고정 hex",
             hexv, vec["frames"][name])
        _add(checks, g, f"codec.frame.{name}.id", f"{name} 프레임 ID",
             EXPECTED_FRAME_IDS[name], vec["frame_ids"][name])
        _add(checks, g, f"codec.frame.{name}.dlc", f"{name} 프레임 DLC",
             EXPECTED_FRAME_DLC[name], vec["frame_dlc"][name])

    pedal = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    _add(checks, g, "codec.pedal.len", "pedal 프레임 길이 8", 8, pedal.dlc)
    up = F.unpack_pedal_frame(pedal)
    _add(checks, g, "codec.pedal.roundtrip",
         "pedal 프레임 왕복(aps1,aps2,bpp,rolling)",
         (2375, 1188, 1065, 0x2A),
         (up.aps1_raw, up.aps2_raw, up.bpp_raw, up.rolling))
    _add(checks, g, "codec.pedal.checksum_byte", "pedal 체크섬 바이트 0x4F",
         0x4F, pedal.data[-1])
    _add(checks, g, "codec.checksum_fn", "pedal payload 체크섬",
         (sum(bytes.fromhex("094704A404292A")) & 0xFF), 0x4F)

    bad_sum = F.SensorFrame(pedal.frame_id, pedal.data[:-1] + bytes([0x00]))
    try:
        F.unpack_pedal_frame(bad_sum)
        err = ""
    except FrameError as exc:
        err = str(exc)
    _add(checks, g, "codec.pedal.bad_checksum", "체크섬 오류 거부",
         "checksum mismatch", err)

    wrong_id = F.SensorFrame(F.FRAME_ID_THROTTLE_STEER, pedal.data)
    try:
        F.unpack_pedal_frame(wrong_id)
        err2 = ""
    except FrameError as exc:
        err2 = str(exc)
    _add(checks, g, "codec.pedal.wrong_id", "프레임 ID 불일치 거부",
         "frame_id 0x311 != 0x310", err2)

    short_frame = F.SensorFrame(pedal.frame_id, pedal.data[:6])
    try:
        F.unpack_pedal_frame(short_frame)
        err3 = ""
    except FrameError as exc:
        err3 = str(exc)
    _add(checks, g, "codec.pedal.short_dlc", "짧은 DLC 거부", "dlc 6 != 8", err3)

    bad_payload = (4096).to_bytes(2, "big") + pedal.data[2:7]
    bad_aps = F.SensorFrame(
        F.FRAME_ID_PEDAL, bad_payload + bytes([F.frame_checksum(bad_payload)])
    )
    try:
        F.unpack_pedal_frame(bad_aps)
        err4 = ""
    except FrameError as exc:
        err4 = str(exc)
    _add(checks, g, "codec.pedal.range_12bit", "12비트 범위 초과 거부",
         "aps1 12-bit range: 4096", err4)

    throttle = F.pack_throttle_steer_frame(2048, 500, 123, 0x11)
    tu = F.unpack_throttle_steer_frame(throttle)
    _add(checks, g, "codec.throttle.hex", "throttle_steer 고정 hex",
         "080001F4007B1189", throttle.data.hex().upper())
    _add(checks, g, "codec.throttle.roundtrip",
         "throttle_steer 왕복(tps,cmd,sas,rolling)",
         (2048, 500, 123, 0x11),
         (tu.tps_raw, tu.tps_cmd_x10, tu.sas_x10, tu.rolling))
    neg = F.unpack_throttle_steer_frame(
        F.pack_throttle_steer_frame(1000, 0, -123, 7)
    )
    _add(checks, g, "codec.throttle.sas_signed", "조향각 부호 있는 i16(-123)",
         -123, neg.sas_x10)
    for label, args in (
        ("tps 4096", (4096, 0, 0, 0)),
        ("cmd 1001", (0, 1001, 0, 0)),
        ("sas 5401", (0, 0, 5401, 0)),
    ):
        try:
            F.pack_throttle_steer_frame(*args)
            e = ""
        except FrameError as exc:
            e = str(exc)
        _add(checks, g, f"codec.throttle.range.{label.replace(' ', '_')}",
             f"throttle 범위 초과 거부({label})", True, e != "")

    wheel = F.pack_wheel_frame(45, 46, 44, 45, 100, 7)
    wu = F.unpack_wheel_frame(wheel)
    _add(checks, g, "codec.wheel.hex", "wheel 고정 hex",
         "2D2E2C2D6407001F", wheel.data.hex().upper())
    _add(checks, g, "codec.wheel.roundtrip", "wheel 왕복(fl,fr,rl,rr,window,seq)",
         (45, 46, 44, 45, 100, 7),
         (wu.fl, wu.fr, wu.rl, wu.rr, wu.window_ms, wu.seq))
    try:
        F.pack_wheel_frame(256, 0, 0, 0, 100, 0)
        e = ""
    except FrameError as exc:
        e = str(exc)
    _add(checks, g, "codec.wheel.range_8bit", "휠 카운트 8비트 초과 거부",
         "fl 8-bit count range: 256", e)

    status = F.pack_adc_status_frame(1000, 4000)
    su = F.unpack_adc_status_frame(status)
    _add(checks, g, "codec.status.hex", "adc_status 고정 hex",
         "03E800000FA09A", status.data.hex().upper())
    _add(checks, g, "codec.status.roundtrip", "adc_status 왕복(seq,ts_ms)",
         (1000, 4000), (su.seq, su.ts_ms))
    try:
        F.pack_adc_status_frame(65536, 0)
        e = ""
    except FrameError as exc:
        e = str(exc)
    _add(checks, g, "codec.status.range_seq", "seq 65535 초과 거부",
         "seq range: 65536", e)

    adc = vec["adc"]
    _add(checks, g, "codec.adc.lsb_mv", "ADC LSB(mV)", 1.221001,
         round(adc["lsb_mv"], 6))
    _add(checks, g, "codec.adc.raw2375_mv", "adc_to_mv(2375)",
         2899.8779, round(adc["raw_2375_mv"], 4))
    _add(checks, g, "codec.adc.mv2900_raw", "mv_to_adc(2900 mV)",
         2375, adc["mv_2900_raw"])
    _add(checks, g, "codec.adc.aps1_60", "APS1 60 % → raw 2375",
         2375, adc["aps1_60pct_raw"])
    _add(checks, g, "codec.adc.aps2_60", "APS2 60 % → raw 1188",
         1188, adc["aps2_60pct_raw"])
    _add(checks, g, "codec.adc.bpp_20", "BPP 20 % → raw 1065",
         1065, adc["bpp_20pct_raw"])
    _add(checks, g, "codec.adc.tps_50", "TPS 50 % → raw 2048",
         2048, adc["tps_50pct_raw"])
    _add(checks, g, "codec.adc.clamp_low", "mv_to_adc 음수 → 0", 0, mv_to_adc(-50.0))
    _add(checks, g, "codec.adc.clamp_high", "mv_to_adc >5 V → 4095",
         4095, mv_to_adc(5200.0))
    _add(checks, g, "codec.adc.aps1_mv60", "aps1_mv(60) = 2900 mV",
         2900.0, adc["aps1_60pct_mv"])
    _add(checks, g, "codec.adc.aps2_mv60", "aps2_mv(60) = 1450 mV",
         1450.0, adc["aps2_60pct_mv"])
    _add(checks, g, "codec.adc.round_aps1", "aps1_pct(2900) = 60",
         60.0, aps1_pct(aps1_mv(60.0)))
    _add(checks, g, "codec.adc.round_aps2", "aps2_pct(1450) = 60",
         60.0, aps2_pct(aps2_mv(60.0)))
    _add(checks, g, "codec.adc.round_bpp", "bpp_pct(1300) = 20",
         20.0, bpp_pct(bpp_mv(20.0)))
    _add(checks, g, "codec.adc.round_tps", "tps_pct(2500) = 50",
         50.0, tps_pct(tps_mv(50.0)))
    _add(checks, g, "codec.adc.ground_raw", "0 mV → raw 0", 0, adc["ground_raw"])
    _add(checks, g, "codec.adc.battery_raw", "5000 mV → raw 4095",
         4095, adc["battery_raw"])

    wh = vec["wheel"]
    _add(checks, g, "codec.wheel.kmh_per_count", "휠 카운트 1개 = 0.75 km/h",
         0.75, wh["kmh_per_count"])
    _add(checks, g, "codec.wheel.count45_kmh", "45 카운트 → 33.75 km/h",
         33.75, wh["count45_kmh"])
    _add(checks, g, "codec.wheel.kmh33_75_count", "33.75 km/h → 45 카운트",
         45.0, wh["kmh33_75_count"])
    _add(checks, g, "codec.wheel.teeth", "톤휠 이빨 96", 96, wh["teeth"])
    _add(checks, g, "codec.wheel.window_ms", "펄스 창 100 ms", 100, wh["window_ms"])
    _add(checks, g, "codec.wheel.conv_roundtrip", "count→kmh→count 왕복(37.5)",
         37.5, wheel_count_to_kmh(F.kmh_to_wheel_count(37.5)))

    st = vec["steer"]
    _add(checks, g, "codec.steer.delta_10deg", "33.75 km/h·10° 좌우 차(km/h)",
         3.462421, st["expected_lr_delta_kmh_33_75_10deg"])
    _add(checks, g, "codec.steer.delta_35deg", "33.75 km/h·35° 좌우 차(km/h)",
         13.74953, st["expected_lr_delta_kmh_33_75_35deg"])
    _add(checks, g, "codec.steer.zero_speed", "정지 시 좌우 차 0",
         0.0, F.steering_expected_lr_delta_kmh(0.0, 25.0))
    _add(checks, g, "codec.steer.antisymmetric",
         "조향 반대 방향은 좌우 차 부호 반대",
         True,
         _close(
             F.steering_expected_lr_delta_kmh(33.75, 10.0),
             -F.steering_expected_lr_delta_kmh(33.75, -10.0),
         ))

    gl = vec["glitch"]
    _add(checks, g, "codec.glitch.dev_pct", "글리치 편차 임계 35 %",
         35.0, gl["deviation_pct"])
    _add(checks, g, "codec.glitch.dev_raw", "글리치 편차 임계 raw 1433",
         GLITCH_DEV_RAW, gl["dev_raw"])
    _add(checks, g, "codec.glitch.spike_delta", "70→25 % 스파이크 raw 폭 1475",
         1475, gl["spike_raw_delta_45pct"])

    # 필터·변환 단위
    gf = GlitchFilter()
    out = [gf.update(v, i * TICK_MS) for i, v in enumerate([2000, 2001, 2000])]
    _add(checks, g, "codec.glitch.warmup", "글리치 필터 워밍업은 원값 통과",
         [2000, 2001, 2000], [o[0] for o in out])
    f1, gl1 = gf.update(3500, 30)
    _add(checks, g, "codec.glitch.spike_hold", "단일 스파이크 보류(출력 유지)",
         (2000, False), (f1, gl1))
    f2, gl2 = gf.update(2000, 40)
    _add(checks, g, "codec.glitch.spike_confirm", "다음 표본 정상 → 글리치 확정",
         True, gl2)
    _add(checks, g, "codec.glitch.spike_output", "글리치 표본 출력은 정상값",
         2000, f2)
    gf2 = GlitchFilter()
    for i, v in enumerate([2000, 2000, 2000]):
        gf2.update(v, i * TICK_MS)
    s1, sg1 = gf2.update(3500, 30)
    s2, sg2 = gf2.update(3500, 40)
    _add(checks, g, "codec.glitch.step_accept", "계단 변화 2표본째 수용",
         (3500, False), (s2, sg2))
    _add(checks, g, "codec.glitch.step_no_glitch", "계단 변화는 글리치 아님",
         False, sg1 or sg2)

    hs = HysteresisSwitch(12.0, 5.0)
    states = [hs.feed(v) for v in (8.0, 11.9, 12.0, 8.0, 5.1, 4.9, 11.0)]
    _add(checks, g, "codec.hyst.sequence", "히스테리시스 12/5 % 상태열",
         [False, False, True, True, True, False, False], states)
    try:
        HysteresisSwitch(5.0, 12.0)
        he = ""
    except ValueError as exc:
        he = str(exc)
    _add(checks, g, "codec.hyst.invalid", "off>on 거부",
         "off_pct must be <= on_pct", he)
    db = Debouncer(2)
    seq = [db.feed(True), db.feed(False), db.feed(True), db.feed(True)]
    _add(checks, g, "codec.debouncer.sequence", "디바운서 2표본",
         [False, False, False, True], seq)
    _add(checks, g, "codec.median3", "median3(3,1,2)=2", 2, median3(3, 1, 2))
    _add(checks, g, "codec.wilson.0_600", "Wilson 상한 0/600 = 0.6362 %",
         0.6362, round(wilson_upper_pct(0, 600), 4))
    r1 = SplitMix64(42)
    _add(checks, g, "codec.splitmix.deterministic",
         "SplitMix64 같은 시드 같은 첫 2값", True,
         SplitMix64(42).next_u64() == r1.next_u64()
         and SplitMix64(42).next_u64() == SplitMix64(42).next_u64())


# ── 모니터 규칙 단위 검사 ───────────────────────────────────────────────────
def _jit(t: int) -> int:
    """합성 ADC 잡음(±2 코드) — 채널이 살아 있음을 흉내 낸다."""
    return ((t // TICK_MS) * 7 % 5) - 2


def _mk(
    t: int,
    app: float,
    bpp: float = 0.0,
    tps: float | None = None,
    sas_x10: int = 0,
    counts: tuple[int, int, int, int] = (0, 0, 0, 0),
    frame_new: bool = False,
    switch: bool | None = None,
    raw1: int | None = None,
    raw2: int | None = None,
    rawb: int | None = None,
    rawt: int | None = None,
    ts: int | None = None,
    jitter: bool = True,
) -> HilSample:
    if tps is None:
        tps = app
    if switch is None:
        switch = bpp >= 12.0
    j = _jit(t) if jitter else 0
    return HilSample(
        t_ms=t,
        aps1_raw=raw1 if raw1 is not None else mv_to_adc(aps1_mv(app)) + j,
        aps2_raw=raw2 if raw2 is not None else mv_to_adc(aps2_mv(app)) + j,
        bpp_raw=rawb if rawb is not None else mv_to_adc(bpp_mv(bpp)) + j,
        tps_raw=rawt if rawt is not None else mv_to_adc(tps_mv(tps)) + j,
        adc_ts_ms=t if ts is None else ts,
        adc_seq=t,
        brake_switch=switch,
        wheel_counts=counts,
        wheel_frame_new=frame_new,
        sas_x10=sas_x10,
        tps_cmd_pct=app,
    )


def _run_monitor(samples: Sequence[HilSample]) -> HilSensorMonitor:
    mon = HilSensorMonitor()
    for s in samples:
        mon.step(s)
    return mon


def _baseline(n: int = 60, app: float = 30.0) -> list[HilSample]:
    return [_mk(i * TICK_MS, app) for i in range(n)]


def _monitor_checks(checks: list[dict[str, Any]]) -> None:
    g = "monitor"
    mon = _run_monitor(_baseline())
    _add(checks, g, "monitor.baseline.clean", "정상 60틱 — 탐지 0",
         0, len(mon.detections))
    _add(checks, g, "monitor.baseline.state", "정상 기준 상태 NORMAL",
         "normal", mon.state.value)
    _add(checks, g, "monitor.baseline.torque", "정상 기준 토크 허용 100 %",
         100.0, mon.torque_allow_pct)

    # stale: age 50 은 정상, 51 초과 탐지
    base = _baseline(20)
    m = _run_monitor(base + [_mk(200, 30.0, ts=150)])
    _add(checks, g, "monitor.stale.boundary_50", "표본 나이 50 ms 는 정상",
         0, len(m.detections))
    m = _run_monitor(base + [_mk(200, 30.0, ts=140)])
    _add(checks, g, "monitor.stale.trigger", "표본 나이 60 ms → stale",
         "stale_adc_sample_age", m.active_reason)
    _add(checks, g, "monitor.stale.action", "stale 동작 sensor_timeout_hold",
         ("sensor_timeout_hold", 20.0),
         (m.safe_action.value, m.torque_allow_pct))

    # 레일·범위
    m = _run_monitor(base + [_mk(200, 30.0, raw1=0), _mk(210, 30.0, raw1=0)])
    _add(checks, g, "monitor.rail.ground", "APS1 0 V → 접지 단락",
         "adc_short_to_ground", m.active_reason)
    m = _run_monitor(
        base + [_mk(200, 30.0, raw2=4095), _mk(210, 30.0, raw2=4095)]
    )
    _add(checks, g, "monitor.rail.battery", "APS2 5 V → 전원 단락",
         "adc_short_to_battery", m.active_reason)
    m = _run_monitor(
        base
        + [
            _mk(200, 30.0, raw1=mv_to_adc(150.0)),
            _mk(210, 30.0, raw1=mv_to_adc(150.0)),
        ]
    )
    _add(checks, g, "monitor.range.out", "150 mV → 동작 범위 밖",
         "adc_out_of_range", m.active_reason)
    base70 = _baseline(60, app=70.0)
    m = _run_monitor(base70 + [_mk(600, 70.0, raw1=0), _mk(610, 70.0)])
    _add(checks, g, "monitor.glitch.reject_rail",
         "70 % 에서 단일 0 V 스파이크는 글리치로 거부",
         "spike_glitch_rejected",
         m.detections[0].reason if m.detections else None)
    _add(checks, g, "monitor.glitch.reject_rail.latched", "글리치 뒤 래치 없음",
         FaultState.NORMAL, m.state)

    # 변화율: 25 % 정상, 26 % 탐지
    m = _run_monitor(base + [_mk(200, 54.0)])
    _add(checks, g, "monitor.rate.boundary_24", "한 틱 +24 % 는 정상",
         0, len(m.detections))
    m = _run_monitor(base + [_mk(200, 57.0), _mk(210, 57.0)])
    _add(checks, g, "monitor.rate.trigger", "한 틱 +27 % → 변화율 초과",
         "rate_of_change_limit_exceed", m.active_reason)

    # 이중 채널: 3 % 이내 정상, 3 % 초과 3표본 디바운스
    m = _run_monitor(
        base
        + [
            _mk(200 + i * TICK_MS, 30.0,
                raw2=mv_to_adc(aps2_mv(32.5)) + _jit(200 + i * TICK_MS))
            for i in range(10)
        ]
    )
    _add(checks, g, "monitor.dual.boundary_3", "이중 채널 차 2.5 % 는 정상",
         0, len(m.detections))
    m = _run_monitor(
        base
        + [
            _mk(200 + i * TICK_MS, 30.0,
                raw2=mv_to_adc(aps2_mv(33.7)) + _jit(200 + i * TICK_MS))
            for i in range(3)
        ]
    )
    _add(
        checks,
        g,
        "monitor.dual.debounce_3",
        "3 % 초과 2표본(중앙값 지연 포함)은 아직 정상",
        0,
        len(m.detections),
    )
    m = _run_monitor(
        base
        + [
            _mk(200 + i * TICK_MS, 30.0,
                raw2=mv_to_adc(aps2_mv(33.7)) + _jit(200 + i * TICK_MS))
            for i in range(4)
        ]
    )
    _add(checks, g, "monitor.dual.trigger", "3 % 초과 3표본 → 이중 채널 불일치",
         "dual_channel_drift_mismatch", m.active_reason)

    # 단일 채널 고착: raw 10틱 동일 + 다른 채널 변화
    frozen_raw = mv_to_adc(aps1_mv(30.0)) + 2
    m = _run_monitor(
        base
        + [
            _mk(
                200 + i * TICK_MS,
                30.0,
                raw1=frozen_raw,
                raw2=mv_to_adc(aps2_mv(30.0 + 0.5 * i)),
            )
            for i in range(10)
        ]
    )
    _add(checks, g, "monitor.frozen.boundary_9",
         "고착 9틱(다른 채널 변화)은 아직 정상", 0, len(m.detections))
    m = _run_monitor(
        base
        + [
            _mk(
                200 + i * TICK_MS,
                30.0,
                raw1=frozen_raw,
                raw2=mv_to_adc(aps2_mv(30.0 + 0.5 * i)),
            )
            for i in range(12)
        ]
    )
    _add(checks, g, "monitor.frozen.trigger", "고착 10틱 → 단일 채널 고착",
         "sensor_frozen_open_circuit", m.active_reason)

    # 브레이크/가속 겹침: 5표본
    ov = [_mk(200 + i * TICK_MS, 40.0, bpp=40.0) for i in range(5)]
    m = _run_monitor(base + ov)
    _add(checks, g, "monitor.overlap.debounce_4", "겹침 유효 4표본은 아직 정상",
         0, len(m.detections))
    ov = [_mk(200 + i * TICK_MS, 40.0, bpp=40.0) for i in range(6)]
    m = _run_monitor(base + ov)
    _add(checks, g, "monitor.overlap.trigger", "겹침 5표본 → 브레이크/가속 겹침",
         "implausible_brake_accel_overlap", m.active_reason)

    # 채터링: 100 ms 창 전이 4회
    sw = [True, False, True]
    m = _run_monitor(
        base + [_mk(200 + i * TICK_MS, 30.0, switch=sw[i % 3]) for i in range(3)]
    )
    _add(checks, g, "monitor.chatter.boundary_3", "전이 3회는 아직 정상",
         0, len(m.detections))
    m = _run_monitor(
        base + [_mk(200 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0)) for i in range(4)]
    )
    _add(checks, g, "monitor.chatter.trigger", "전이 4회(100 ms) → 채터링",
         "hysteresis_chatter_fault", m.active_reason)
    _add(checks, g, "monitor.chatter.action", "채터링 동작 limp_home",
         ("limp_home", 7.0), (m.safe_action.value, m.torque_allow_pct))

    # 액추에이터 고착: 오차 >10 % 10틱 정지
    st = [_mk(200 + i * TICK_MS, 45.0, tps=30.0) for i in range(9)]
    m = _run_monitor(base + st)
    _add(checks, g, "monitor.act_stuck.boundary_9", "고착 오차 9틱은 아직 정상",
         0, len(m.detections))
    st = [_mk(200 + i * TICK_MS, 45.0, tps=30.0) for i in range(10)]
    m = _run_monitor(base + st)
    _add(checks, g, "monitor.act_stuck.trigger", "고착 오차 10틱 → 액추에이터 고착",
         "actuator_stuck_command", m.active_reason)

    # 액추에이터 지연: 오차 >10 % 25틱 이동
    lg = [_mk(200 + i * TICK_MS, 45.0, tps=30.0 + 0.2 * i) for i in range(24)]
    m = _run_monitor(base + lg)
    _add(checks, g, "monitor.act_lag.boundary_24", "지연 오차 24틱은 아직 정상",
         0, len(m.detections))
    lg = [_mk(200 + i * TICK_MS, 45.0, tps=30.0 + 0.2 * i) for i in range(25)]
    m = _run_monitor(base + lg)
    _add(checks, g, "monitor.act_lag.trigger", "지연 오차 25틱 → 액추에이터 지연",
         "actuator_feedback_lag", m.active_reason)

    # 복구 홀드오프 300 ms(30틱) — 채터링(200~230) 뒤 정상 표본
    seq = base + [
        _mk(200 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0)) for i in range(4)
    ]
    tail = [_mk(240 + i * TICK_MS, 30.0, switch=False) for i in range(37)]
    m = _run_monitor(seq + tail)
    _add(checks, g, "monitor.recovery.hold", "채터링 뒤 정상 표본 — 결국 복구",
         FaultState.NORMAL, m.state)
    m_prev = _run_monitor(seq + tail[:36])
    _add(checks, g, "monitor.recovery.hold_prev", "복구 1틱 전(590 ms)은 아직 고장",
         FaultState.ACTIVE, m_prev.state)
    _add(checks, g, "monitor.recovery.torque_restore", "복구 뒤 토크 허용 100 %",
         100.0, m.torque_allow_pct)
    _add(checks, g, "monitor.recovery.cleared_at", "채터링 복구 시각 600 ms",
         600, m.cleared_at_ms)

    # 휠 스피드 — 동결(5프레임) · 축 불일치(2프레임) · 조향(2프레임)
    wb = base
    t = 200
    fr = 40
    seq_w = []
    for k in range(4):
        seq_w.append(
            _mk(t + k * 50, 30.0, counts=(fr, fr, fr + k, fr + k), frame_new=True)
        )
    m = _run_monitor(wb + seq_w)
    _add(checks, g, "monitor.wheel_freeze.boundary_4",
         "동결 4프레임(짝 바퀴 증가)은 아직 정상", 0, len(m.detections))
    seq_w = [
        _mk(t + k * 50, 30.0, counts=(fr, fr, fr + k, fr + k), frame_new=True)
        for k in range(6)
    ]
    m = _run_monitor(wb + seq_w)
    _add(checks, g, "monitor.wheel_freeze.trigger",
         "동결 5프레임 + 짝 바퀴 2.25 km/h → 휠 고착",
         "sensor_freeze_while_moving", m.active_reason)

    seq_a = [
        _mk(t + k * 50, 30.0, counts=(50, 50, 58, 58), frame_new=True)
        for k in range(2)
    ]
    m = _run_monitor(wb + seq_a)
    _add(checks, g, "monitor.axle.boundary_1", "축 불일치 1프레임은 아직 정상",
         0, len(m.detections))
    seq_a = [
        _mk(t + k * 50, 30.0, counts=(50, 50, 58, 58), frame_new=True)
        for k in range(3)
    ]
    m = _run_monitor(wb + seq_a)
    _add(checks, g, "monitor.axle.trigger", "축 불일치 2프레임 → 앞뒤 축 불일치",
         "wheel_speed_axle_mismatch", m.active_reason)

    # 조향각: 33.75 km/h(45 카운트) · 10° → 좌우 차 3.46 km/h → (41, 49)
    steer_good = [
        _mk(t + k * 50, 30.0, counts=(41, 49, 41, 49), sas_x10=100, frame_new=True)
        for k in range(3)
    ]
    m = _run_monitor(wb + steer_good)
    _add(checks, g, "monitor.steer.normal_10deg", "조향 10° 정합 — 정상",
         0, len(m.detections))
    steer_bad = [
        _mk(t + k * 50, 30.0, counts=(41, 49, 41, 49), sas_x10=350, frame_new=True)
        for k in range(2)
    ]
    m = _run_monitor(wb + steer_bad)
    _add(checks, g, "monitor.steer.debounce_1",
         "조향 35° 불일치 1프레임은 아직 정상", 0, len(m.detections))
    steer_bad = [
        _mk(t + k * 50, 30.0, counts=(41, 49, 41, 49), sas_x10=350, frame_new=True)
        for k in range(3)
    ]
    m = _run_monitor(wb + steer_bad)
    _add(checks, g, "monitor.steer.trigger", "조향 35° 불일치 2프레임 → 조향 불일치",
         "steering_angle_mismatch", m.active_reason)

    # 사유→동작 매핑 15종
    for reason, (act, allow) in REASON_ACTION_CONTRACT.items():
        a = F.REASON_ACTION[reason]
        _add(checks, g, f"monitor.action.{reason}", f"{reason} → {act}/{allow}",
             (act, allow), (a.value, F.TORQUE_ALLOW_BY_ACTION[a]))
    _add(checks, g, "monitor.reason.order_len", "탐지 사유 14종 순서",
         14, len(F.REASON_ORDER))
    _add(checks, g, "monitor.grace.ms", "액추에이터 유예 600 ms",
         600.0, float(ACTUATOR_GRACE_MS))


# ── 정상 주행·결함 시나리오·계약 검사 ───────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "normal"
    n = run["normal"]
    _add(checks, g, "normal.trials", "정상 시행 600회", 600, n["trials"])
    _add(checks, g, "normal.false_alarms", "정상 오탐 0/600", 0, n["false_alarms"])
    _add(checks, g, "normal.fp_rate", "정상 오탐률 0.0 %",
         0.0, n["false_positive_rate_pct"])
    _add(checks, g, "normal.wilson", "Wilson 95 % 상한 0.6362 %",
         0.6362, n["wilson95_upper_pct"])
    _add(checks, g, "normal.wilson_bound", "Wilson 상한 ≤ 0.64 %",
         True, n["wilson95_upper_pct"] <= 0.64)
    _add(checks, g, "normal.ticks", "정상 틱 600,000",
         600000, n["ticks"])
    _add(checks, g, "normal.distance_km", "정상 주행 합계 23.413 km",
         23.413, n["distance_km"])
    _add(checks, g, "normal.max_speed", "정상 최고 속도 45.113 km/h",
         45.113, n["max_speed_kmh"])
    _add(checks, g, "normal.stop_events", "정차 이벤트 600회",
         600, n["stop_events"])
    _add(checks, g, "normal.switch_rise", "브레이크 스위치 상승 에지 1,000회",
         1000, n["brake_switch_rise"])

    mg = n["margins"]
    bounds = {
        "peak_dual_diff_pct": DUAL_CHANNEL_TOL_PCT,
        "peak_rate_pct_per_tick": RATE_LIMIT_PCT_PER_TICK,
        "peak_actuator_err_pct": ACTUATOR_ERROR_PCT,
        "peak_steer_delta_err_kmh": STEER_TOL_KMH,
        "peak_axle_diff_kmh": WHEEL_AXLE_TOL_KMH,
        "peak_chatter_transitions": float(CHATTER_TRANSITIONS),
        "peak_overlap_ticks": float(OVERLAP_DEBOUNCE_TICKS),
        "peak_adc_age_ms": float(STALE_ADC_AGE_MS),
    }
    for k, expected in NORMAL_MARGIN_CONTRACT.items():
        _add(checks, g, f"normal.margin.{k}", f"정상 최대 {k}",
             expected, float(mg[k]))
    for k, bound in bounds.items():
        _add(checks, g, f"normal.margin_below.{k}", f"{k} < 임계 {bound}",
             True, float(mg[k]) < bound)
    _add(checks, g, "normal.min_margin_mv", "정상 최소 동작 여유 44.2 mV",
         44.2, mg["min_operating_margin_mv"])
    _add(checks, g, "normal.min_margin_positive", "동작 여유 > 0 mV",
         True, mg["min_operating_margin_mv"] > 0.0)

    for suite, exp in SUITE_CONTRACT.items():
        s = n["suites"][suite]
        _add(checks, g, f"normal.suite.{suite}.trials", f"{suite} 200회",
             200, s["trials"])
        _add(checks, g, f"normal.suite.{suite}.fa", f"{suite} 오탐 0",
             0, s["false_alarms"])
        _add(checks, g, f"normal.suite.{suite}.ticks", f"{suite} 틱 200,000",
             200000, s["ticks"])
        for field, value in exp.items():
            _add(checks, g, f"normal.suite.{suite}.{field}",
                 f"{suite} {field}", value, s[field])


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "scenario"
    _add(checks, g, "scenario.order_count", "시나리오 15종",
         15, len(run["scenario_order"]))
    _add(checks, g, "scenario.order_exact", "시나리오 순서",
         list(SCENARIO_CONTRACT) + [LIMITATION_KEY], run["scenario_order"])
    for key, exp in SCENARIO_CONTRACT.items():
        scn = run["scenarios"][key]
        _add(checks, g, f"scenario.{key}.trials", f"{key} 200회",
             200, scn["trials"])
        _add(checks, g, f"scenario.{key}.detected", f"{key} 탐지 200/200",
             200, scn["detected"])
        _add(checks, g, f"scenario.{key}.recovered", f"{key} 복구 200/200",
             200, scn["recovered"])
        _add(checks, g, f"scenario.{key}.reasons", f"{key} 탐지 사유 {exp['reason']}",
             {exp["reason"]: 200}, scn["reason_counts"])
        _add(checks, g, f"scenario.{key}.actions", f"{key} 안전 동작 {exp['action']}",
             {exp["action"]: 200}, scn["action_counts"])
        lat = scn["latency_ms"]
        med, lo, hi = exp["latency"]
        _add(checks, g, f"scenario.{key}.latency_median",
             f"{key} 지연 중앙 {med} ms", med, lat["median"])
        _add(checks, g, f"scenario.{key}.latency_min",
             f"{key} 지연 최소 {lo} ms", lo, lat["min"])
        _add(checks, g, f"scenario.{key}.latency_max",
             f"{key} 지연 최대 {hi} ms", hi, lat["max"])
        if exp["recovery_median"] is not None:
            _add(checks, g, f"scenario.{key}.recovery_median",
                 f"{key} 복구 지연 중앙 {exp['recovery_median']} ms",
                 exp["recovery_median"], scn["recovery_ms"]["median"])
        _add(checks, g, f"scenario.{key}.final", f"{key} 최종 상태 normal",
             {"normal": 200}, scn["final_status_counts"])
        _add(checks, g, f"scenario.{key}.control_fa",
             f"{key} 같은 시드 대조 오탐 0/200", 0, scn["control_false_alarms"])
        for name in NORMAL_CHECK_NAMES[key]:
            _add(checks, g, f"scenario.{key}.check.{name}",
                 f"{key} 검사 {name} 200/200",
                 200, scn["check_counts"].get(name))

    lim = run["scenarios"][LIMITATION_KEY]
    _add(checks, g, "limitation.detected", "의도된 한계 탐지 0/200",
         0, lim["detected"])
    _add(checks, g, "limitation.reason_empty", "한계 사유 없음",
         {}, lim["reason_counts"])
    _add(checks, g, "limitation.latency_none", "한계 지연 없음",
         None, lim["latency_ms"])
    _add(checks, g, "limitation.no_detection", "한계 무탐지 200/200",
         200, lim["check_counts"].get("no_detection"))
    _add(checks, g, "limitation.final_normal", "한계 최종 normal 200/200",
         200, lim["final_status_counts"].get("normal"))
    bias = lim["bias_pct"]
    _add(checks, g, "limitation.bias_median", "한계 편향 중앙 4.5 %",
         4.5, bias["median"])
    _add(checks, g, "limitation.bias_min", "한계 편향 최소 4.5 %",
         4.5, bias["min"])
    _add(checks, g, "limitation.bias_max", "한계 편향 최대 4.5 %",
         4.5, bias["max"])
    _add(checks, g, "limitation.control_fa", "한계 대조 오탐 0/200",
         0, lim["control_false_alarms"])


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "contract"
    cfg = run["config"]
    _add(checks, g, "contract.schema", "schema_version 1",
         SCHEMA_VERSION, run["schema_version"])
    _add(checks, g, "contract.experiment", "experiment id",
         "vehicle_sw/hil_sensor_plausibility", run["experiment"])
    _add(checks, g, "contract.title", "title",
         "차량 SW QA #8: 가상 차량 HIL 센서·액추에이터 플라우지빌리티 결함 주입",
         run["title"])
    _add(checks, g, "contract.base_seed", "고정 시드 20261232",
         20261232, cfg["base_seed"])
    _add(checks, g, "contract.normal_trials", "normal_trials 200",
         200, cfg["normal_trials"])
    _add(checks, g, "contract.fault_trials", "fault_trials 200",
         200, cfg["fault_trials"])
    _add(checks, g, "contract.tick_ms", "틱 10 ms", TICK_MS, cfg["tick_ms"])
    _add(checks, g, "contract.normal_end_ms", "정상 종료 10,000 ms",
         10000, cfg["normal_end_ms"])
    _add(checks, g, "contract.scenario_end_ms", "시나리오 종료 5,500 ms",
         5500, cfg["scenario_end_ms"])
    _add(checks, g, "contract.fault_start_ms", "결함 시작 3,600 ms",
         3600, cfg["fault_start_ms"])
    _add(checks, g, "contract.normal_suites", "정상 3갈래",
         list(M.NORMAL_SUITES), cfg["normal_suites"])
    _add(checks, g, "contract.stdlib_only", "표준 라이브러리만",
         True, run["environment"]["stdlib_only"])

    th = cfg["thresholds"]
    for k, v in THRESHOLD_CONTRACT.items():
        _add(checks, g, f"contract.threshold.{k}", f"임계 {k}",
             v, float(th[k]))
    _add(checks, g, "contract.threshold.count", "임계 32종",
         len(THRESHOLD_CONTRACT), len(th))
    env = cfg["environment"]
    for k, v in ENV_CONTRACT.items():
        _add(checks, g, f"contract.env.{k}", f"환경 {k}",
             v, float(env[k]))
    _add(checks, g, "contract.env.count", "환경 상수 8종",
         len(ENV_CONTRACT), len(env))

    _add(checks, g, "contract.fault_kinds", "결함 종류 15",
         15, run["fault_kind_count"])
    _add(checks, g, "contract.signal_catalog", "탐지 사유 카탈로그 15종",
         15, len(run["signal_catalog"]))

    t = run["totals"]
    expected_totals = {
        "fault_scenarios": 15,
        "fault_trials": 3000,
        "detected_scenarios": 14,
        "target_trials": 2800,
        "detected": 2800,
        "detection_rate_pct": 100.0,
        "recovered": 2800,
        "recovery_rate_pct": 100.0,
        "limitation_scenarios": 1,
        "limitation_trials": 200,
        "limitation_detected": 0,
        "control_trials": 3000,
        "control_false_alarms": 0,
        "normal_trials": 600,
        "normal_false_alarms": 0,
    }
    for k, v in expected_totals.items():
        _add(checks, g, f"contract.totals.{k}", f"totals.{k}", v, t[k])
    _add(checks, g, "contract.totals.limitation_keys", "한계 키 1종",
         [LIMITATION_KEY], t["limitation_keys"])


def _replay_check(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "replay"
    base = M.BASE_SEED
    idx_short = 2
    seed = M._trial_seed(base, idx_short, 0)
    out = M.run_trial("short_to_ground", seed, inject=True)
    _add(checks, g, "replay.short_to_ground",
         "같은 시드 재실행 재현(지연 10 ms·사유·복구)",
         (10.0, "adc_short_to_ground", "torque_cut"),
         (out.latency_ms, out.reason, out.action))
    seed_w = M._trial_seed(base, idx_short + 3, 5)
    outw = M.run_trial("sensor_freeze_while_moving", seed_w, inject=True)
    _add(checks, g, "replay.sensor_freeze",
         "휠 고착 같은 시드 재실행 재현",
         (250.0, "sensor_freeze_while_moving"),
         (outw.latency_ms, outw.reason))
    outn = M.run_trial("normal_cornering_steer", 12345, inject=True)
    _add(checks, g, "replay.normal_clean",
         "정상 코너링 같은 시드 재실행 — 탐지 0",
         0, outn.detections)
    a = M.run_experiment(normal_trials=2, fault_trials=1)
    b = M.run_experiment(normal_trials=2, fault_trials=1)
    for k in ("generated_at", "runtime_sec"):
        a.pop(k, None)
        b.pop(k, None)
    _add(checks, g, "replay.experiment_deterministic",
         "작은 실험 2회 재실행 결과 동일", True, a == b)


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _monitor_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_check(checks, run)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #8 — 가상 차량 HIL 센서·액추에이터 플라우지빌리티 결함 주입 "
        f"게이트 — {summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 복구 지연 중앙 ms "
        "| 탐지 사유 | 대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        rec = scn["recovery_ms"]
        rec_text = str(rec["median"]) if rec is not None else "—"
        reasons = (
            ", ".join(f"{k} {v}" for k, v in scn["reason_counts"].items())
            or "—"
        )
        lines.append(
            f"| {key} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {rec_text} "
            f"| {reasons} | {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 틱 {normal['ticks']} · 주행 "
        f"{normal['distance_km']} km"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #8 HIL 센서 플라우지빌리티 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/hil_sensor_plausibility",
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
