"""차량 SW QA #8 — 가상 차량 HIL 센서/액추에이터 플라우지빌리티 단위 테스트.

프레임 코덱(4종·체크섬), 12비트 ADC·휠 펄스·조향각 변환, 글리치/히스테리시스/
디바운서 필터, `HilSensorMonitor` 규칙 경계·우선순위·복구, 정상 3갈래와 결함 14종
+ 의도된 한계 1종의 탐지·복구, 게이트 채점(502검사)을 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.hil_sensor_plausibility import gate_hil08 as G
from experiments.vehicle_sw.hil_sensor_plausibility import hil_sim as M
from experiments.vehicle_sw.hil_sensor_plausibility import sensors as F
from experiments.vehicle_sw.hil_sensor_plausibility.sensors import (
    ACTUATOR_LAG_TICKS,
    ACTUATOR_STUCK_TICKS,
    CHATTER_TRANSITIONS,
    DUAL_CHANNEL_TOL_PCT,
    FROZEN_CHANNEL_TICKS,
    GLITCH_DEV_RAW,
    OVERLAP_DEBOUNCE_TICKS,
    RATE_LIMIT_PCT_PER_TICK,
    STALE_ADC_AGE_MS,
    STEER_TOL_KMH,
    TICK_MS,
    WHEEL_AXLE_TOL_KMH,
    WHEEL_FREEZE_FRAMES,
    Debouncer,
    FaultAction,
    FaultState,
    FrameError,
    GlitchFilter,
    HilSample,
    HilSensorMonitor,
    HysteresisSwitch,
    SplitMix64,
    adc_to_mv,
    aps1_mv,
    aps1_pct,
    aps2_mv,
    aps2_pct,
    bpp_mv,
    bpp_pct,
    median,
    median3,
    mv_to_adc,
    steering_expected_lr_delta_kmh,
    tps_mv,
    tps_pct,
    wheel_count_to_kmh,
    wilson_upper_pct,
)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 60초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _jit(t: int) -> int:
    return ((t // TICK_MS) * 7 % 5) - 2


def _s(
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
        bpp_raw=mv_to_adc(bpp_mv(bpp)) + j,
        tps_raw=rawt if rawt is not None else mv_to_adc(tps_mv(tps)) + j,
        adc_ts_ms=t if ts is None else ts,
        adc_seq=t,
        brake_switch=switch,
        wheel_counts=counts,
        wheel_frame_new=frame_new,
        sas_x10=sas_x10,
        tps_cmd_pct=app,
    )


def _base(n: int = 60, app: float = 30.0) -> list[HilSample]:
    return [_s(i * TICK_MS, app) for i in range(n)]


def _mon(samples: list[HilSample]) -> HilSensorMonitor:
    mon = HilSensorMonitor()
    for s in samples:
        mon.step(s)
    return mon


# ── 프레임 코덱 ─────────────────────────────────────────────────────────────
def test_pedal_frame_hex() -> None:
    frame = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    assert frame.frame_id == 0x310
    assert frame.dlc == 8
    assert frame.data.hex().upper() == "094704A404292A4F"


def test_pedal_roundtrip() -> None:
    p = F.unpack_pedal_frame(F.pack_pedal_frame(2375, 1188, 1065, 0x2A))
    assert (p.aps1_raw, p.aps2_raw, p.bpp_raw, p.rolling) == (2375, 1188, 1065, 0x2A)


def test_pedal_bad_checksum() -> None:
    frame = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    bad = F.SensorFrame(frame.frame_id, frame.data[:-1] + bytes([0x00]))
    with pytest.raises(FrameError, match="checksum"):
        F.unpack_pedal_frame(bad)


def test_pedal_wrong_id() -> None:
    frame = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    wrong = F.SensorFrame(F.FRAME_ID_THROTTLE_STEER, frame.data)
    with pytest.raises(FrameError, match="frame_id"):
        F.unpack_pedal_frame(wrong)


def test_pedal_short_dlc() -> None:
    frame = F.pack_pedal_frame(2375, 1188, 1065, 0x2A)
    with pytest.raises(FrameError, match="dlc"):
        F.unpack_pedal_frame(F.SensorFrame(frame.frame_id, frame.data[:6]))


def test_pedal_pack_12bit_range() -> None:
    with pytest.raises(FrameError, match="12-bit"):
        F.pack_pedal_frame(4096, 0, 0, 0)


def test_pedal_unpack_12bit_range() -> None:
    payload = (4096).to_bytes(2, "big") + bytes(5)
    frame = F.SensorFrame(
        F.FRAME_ID_PEDAL, payload + bytes([F.frame_checksum(payload)])
    )
    with pytest.raises(FrameError, match="12-bit"):
        F.unpack_pedal_frame(frame)


def test_throttle_frame_hex() -> None:
    frame = F.pack_throttle_steer_frame(2048, 500, 123, 0x11)
    assert frame.frame_id == 0x311
    assert frame.dlc == 8
    assert frame.data.hex().upper() == "080001F4007B1189"


def test_throttle_roundtrip() -> None:
    t = F.unpack_throttle_steer_frame(F.pack_throttle_steer_frame(2048, 500, 123, 0x11))
    assert (t.tps_raw, t.tps_cmd_x10, t.sas_x10, t.rolling) == (2048, 500, 123, 0x11)


def test_throttle_negative_sas() -> None:
    t = F.unpack_throttle_steer_frame(F.pack_throttle_steer_frame(1000, 0, -123, 7))
    assert t.sas_x10 == -123


@pytest.mark.parametrize(
    "args",
    [
        (4096, 0, 0, 0),
        (0, 1001, 0, 0),
        (0, 0, 5401, 0),
        (0, 0, -5401, 0),
    ],
)
def test_throttle_pack_ranges(args: tuple[int, int, int, int]) -> None:
    with pytest.raises(FrameError):
        F.pack_throttle_steer_frame(*args)


def test_wheel_frame_hex() -> None:
    frame = F.pack_wheel_frame(45, 46, 44, 45, 100, 7)
    assert frame.data.hex().upper() == "2D2E2C2D6407001F"
    w = F.unpack_wheel_frame(frame)
    assert (w.fl, w.fr, w.rl, w.rr, w.window_ms, w.seq) == (45, 46, 44, 45, 100, 7)


def test_wheel_pack_range() -> None:
    with pytest.raises(FrameError, match="8-bit"):
        F.pack_wheel_frame(256, 0, 0, 0, 100, 0)
    with pytest.raises(FrameError, match="window_ms"):
        F.pack_wheel_frame(0, 0, 0, 0, 256, 0)


def test_status_frame_hex() -> None:
    frame = F.pack_adc_status_frame(1000, 4000)
    assert frame.dlc == 7
    assert frame.data.hex().upper() == "03E800000FA09A"
    s = F.unpack_adc_status_frame(frame)
    assert (s.seq, s.ts_ms) == (1000, 4000)


def test_status_pack_ranges() -> None:
    with pytest.raises(FrameError):
        F.pack_adc_status_frame(65536, 0)
    with pytest.raises(FrameError):
        F.pack_adc_status_frame(0, -1)


def test_checksum_function() -> None:
    payload = bytes.fromhex("094704A404292A")
    assert F.frame_checksum(payload) == 0x4F


# ── 변환 ────────────────────────────────────────────────────────────────────
def test_adc_lsb() -> None:
    assert round(F.ADC_LSB_MV, 6) == 1.221001


def test_adc_to_mv() -> None:
    assert round(adc_to_mv(2375), 4) == 2899.8779
    assert adc_to_mv(0) == 0.0
    assert adc_to_mv(4095) == 5000.0


def test_mv_to_adc() -> None:
    assert mv_to_adc(2900.0) == 2375
    assert mv_to_adc(1450.0) == 1188
    assert mv_to_adc(1300.0) == 1065
    assert mv_to_adc(2500.0) == 2048


def test_mv_to_adc_clamps() -> None:
    assert mv_to_adc(-100.0) == 0
    assert mv_to_adc(9999.0) == 4095


@pytest.mark.parametrize(
    "fn_mv, fn_pct, pct",
    [
        (aps1_mv, aps1_pct, 60.0),
        (aps2_mv, aps2_pct, 60.0),
        (bpp_mv, bpp_pct, 20.0),
        (tps_mv, tps_pct, 50.0),
    ],
)
def test_channel_transfer_roundtrip(
    fn_mv: Any, fn_pct: Any, pct: float
) -> None:
    assert fn_pct(fn_mv(pct)) == pytest.approx(pct)
    assert fn_pct(fn_mv(0.0)) == pytest.approx(0.0)


def test_channel_zero_voltage() -> None:
    assert aps1_mv(0.0) == 500.0
    assert aps2_mv(0.0) == 250.0
    assert bpp_mv(0.0) == 500.0
    assert tps_mv(0.0) == 500.0


def test_wheel_kmh_per_count() -> None:
    assert wheel_count_to_kmh(1) == pytest.approx(0.75)
    assert wheel_count_to_kmh(45) == pytest.approx(33.75)
    assert F.kmh_to_wheel_count(33.75) == pytest.approx(45.0)


def test_steering_delta_values() -> None:
    assert steering_expected_lr_delta_kmh(0.0, 25.0) == 0.0
    assert round(steering_expected_lr_delta_kmh(33.75, 10.0), 6) == 3.462421
    assert round(steering_expected_lr_delta_kmh(33.75, 35.0), 6) == 13.74953


def test_steering_delta_antisymmetric() -> None:
    assert steering_expected_lr_delta_kmh(33.75, 10.0) == pytest.approx(
        -steering_expected_lr_delta_kmh(33.75, -10.0)
    )


def test_steering_delta_grows_with_speed() -> None:
    assert steering_expected_lr_delta_kmh(40.0, 10.0) > steering_expected_lr_delta_kmh(
        20.0, 10.0
    )


# ── 필터 ────────────────────────────────────────────────────────────────────
def test_glitch_warmup_passthrough() -> None:
    gf = GlitchFilter()
    outs = [gf.update(v, i * TICK_MS)[0] for i, v in enumerate([2000, 2001, 2000])]
    assert outs == [2000, 2001, 2000]


def test_glitch_single_spike_rejected() -> None:
    gf = GlitchFilter()
    for i, v in enumerate([2000, 2001, 2000]):
        gf.update(v, i * TICK_MS)
    f1, gl1 = gf.update(3500, 30)
    assert (f1, gl1) == (2000, False)
    f2, gl2 = gf.update(2000, 40)
    assert gl2 is True
    assert f2 == 2000
    assert gf.glitch_count == 1


def test_glitch_sustained_step_accepted() -> None:
    gf = GlitchFilter()
    for i, v in enumerate([2000, 2000, 2000]):
        gf.update(v, i * TICK_MS)
    _, g1 = gf.update(3500, 30)
    f2, g2 = gf.update(3500, 40)
    assert (f2, g1 or g2) == (3500, False)


def test_glitch_dev_threshold() -> None:
    assert GLITCH_DEV_RAW == 1433
    assert F.GLITCH_DEVIATION_PCT == 35.0


def test_glitch_two_different_spikes_hold_pending() -> None:
    gf = GlitchFilter()
    for i, v in enumerate([2000, 2000, 2000]):
        gf.update(v, i * TICK_MS)
    f1, g1 = gf.update(3500, 30)
    assert (f1, g1) == (2000, False)
    f2, g2 = gf.update(1000, 40)
    assert (f2, g2) == (2000, True)
    assert gf.glitch_count == 1


def test_hysteresis_sequence() -> None:
    hs = HysteresisSwitch(12.0, 5.0)
    states = [hs.feed(v) for v in (8.0, 11.9, 12.0, 8.0, 5.1, 4.9, 11.0)]
    assert states == [False, False, True, True, True, False, False]


def test_hysteresis_invalid_order() -> None:
    with pytest.raises(ValueError, match="off_pct"):
        HysteresisSwitch(5.0, 12.0)


def test_debouncer_sequence() -> None:
    db = Debouncer(2)
    assert [db.feed(v) for v in (True, False, True, True, False, False)] == [
        False, False, False, True, True, False
    ]


def test_debouncer_invalid_ticks() -> None:
    with pytest.raises(ValueError, match="ticks"):
        Debouncer(0)


def test_median_helpers() -> None:
    assert median3(3, 1, 2) == 2
    assert median3(9, 4, 7) == 7
    assert median([1.0, 3.0, 2.0]) == 2.0
    assert median([1.0, 4.0]) == 2.5


def test_wilson_upper() -> None:
    assert round(wilson_upper_pct(0, 600), 4) == 0.6362
    assert wilson_upper_pct(0, 0) == 100.0
    assert 50.0 < wilson_upper_pct(50, 100) < 60.0


def test_splitmix_deterministic() -> None:
    a = SplitMix64(42)
    b = SplitMix64(42)
    assert [a.next_u64() for _ in range(3)] == [b.next_u64() for _ in range(3)]


def test_splitmix_noise_range() -> None:
    rng = SplitMix64(7)
    vals = [rng.noise(2.0) for _ in range(500)]
    assert max(vals) < 8.0
    assert min(vals) > -8.0
    assert abs(sum(vals) / len(vals)) < 0.4


# ── 모니터 규칙 ─────────────────────────────────────────────────────────────
def test_monitor_baseline_clean() -> None:
    mon = _mon(_base())
    assert mon.detections == []
    assert mon.state is FaultState.NORMAL
    assert mon.torque_allow_pct == 100.0


def test_monitor_stale_boundary() -> None:
    mon = _mon(_base(20) + [_s(200, 30.0, ts=200 - STALE_ADC_AGE_MS)])
    assert mon.detections == []


def test_monitor_stale_trigger() -> None:
    mon = _mon(_base(20) + [_s(200, 30.0, ts=200 - STALE_ADC_AGE_MS - 10)])
    assert mon.active_reason == "stale_adc_sample_age"
    assert mon.safe_action is FaultAction.SENSOR_TIMEOUT_HOLD
    assert mon.torque_allow_pct == 20.0


def test_monitor_short_to_ground() -> None:
    mon = _mon(_base() + [_s(600, 30.0, raw1=0), _s(610, 30.0, raw1=0)])
    assert mon.active_reason == "adc_short_to_ground"
    assert mon.torque_allow_pct == 0.0


def test_monitor_short_to_battery() -> None:
    mon = _mon(_base() + [_s(600, 30.0, raw2=4095), _s(610, 30.0, raw2=4095)])
    assert mon.active_reason == "adc_short_to_battery"


def test_monitor_out_of_range() -> None:
    raw = mv_to_adc(150.0)
    mon = _mon(_base() + [_s(600, 30.0, raw1=raw), _s(610, 30.0, raw1=raw)])
    assert mon.active_reason == "adc_out_of_range"


def test_monitor_rail_beats_rate_on_single_tick() -> None:
    mon = _mon(_base() + [_s(600, 30.0, raw1=0), _s(610, 30.0, raw1=0)])
    assert [d.reason for d in mon.detections] == ["adc_short_to_ground"]


def test_monitor_rate_boundary() -> None:
    mon = _mon(_base() + [_s(600, 30.0 + RATE_LIMIT_PCT_PER_TICK - 1.0)])
    assert mon.detections == []


def test_monitor_rate_trigger() -> None:
    app = 30.0 + RATE_LIMIT_PCT_PER_TICK + 2.0
    mon = _mon(_base() + [_s(600, app), _s(610, app)])
    assert mon.active_reason == "rate_of_change_limit_exceed"


def test_monitor_dual_channel_boundary() -> None:
    samples = _base() + [
        _s(
            600 + i * TICK_MS,
            30.0,
            raw2=mv_to_adc(aps2_mv(30.0 + DUAL_CHANNEL_TOL_PCT - 0.5))
            + _jit(600 + i * TICK_MS),
        )
        for i in range(10)
    ]
    assert _mon(samples).detections == []


def test_monitor_dual_channel_trigger() -> None:
    samples = _base() + [
        _s(
            600 + i * TICK_MS,
            30.0,
            raw2=mv_to_adc(aps2_mv(30.0 + DUAL_CHANNEL_TOL_PCT + 0.7))
            + _jit(600 + i * TICK_MS),
        )
        for i in range(4)
    ]
    assert _mon(samples).active_reason == "dual_channel_drift_mismatch"


def test_monitor_frozen_channel_boundary() -> None:
    frozen_raw = mv_to_adc(aps1_mv(30.0)) + 2
    samples = _base() + [
        _s(
            600 + i * TICK_MS,
            30.0,
            raw1=frozen_raw,
            raw2=mv_to_adc(aps2_mv(30.0 + 0.5 * i)),
        )
        for i in range(FROZEN_CHANNEL_TICKS - 1)
    ]
    assert _mon(samples).detections == []


def test_monitor_frozen_channel_trigger() -> None:
    frozen_raw = mv_to_adc(aps1_mv(30.0)) + 2
    samples = _base() + [
        _s(
            600 + i * TICK_MS,
            30.0,
            raw1=frozen_raw,
            raw2=mv_to_adc(aps2_mv(30.0 + 0.5 * i)),
        )
        for i in range(FROZEN_CHANNEL_TICKS + 2)
    ]
    assert _mon(samples).active_reason == "sensor_frozen_open_circuit"


def test_monitor_frozen_beats_dual_mismatch() -> None:
    frozen_raw = mv_to_adc(aps1_mv(30.0)) + 2
    samples = _base() + [
        _s(
            600 + i * TICK_MS,
            30.0,
            raw1=frozen_raw,
            raw2=mv_to_adc(aps2_mv(30.0 + 1.2 * i)),
        )
        for i in range(FROZEN_CHANNEL_TICKS + 4)
    ]
    mon = _mon(samples)
    assert mon.active_reason == "sensor_frozen_open_circuit"
    assert len(mon.detections) == 1


def test_monitor_overlap_boundary() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 40.0, bpp=40.0)
        for i in range(OVERLAP_DEBOUNCE_TICKS)
    ]
    assert _mon(samples).detections == []


def test_monitor_overlap_trigger() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 40.0, bpp=40.0)
        for i in range(OVERLAP_DEBOUNCE_TICKS + 1)
    ]
    mon = _mon(samples)
    assert mon.active_reason == "implausible_brake_accel_overlap"
    assert mon.torque_allow_pct == 0.0


def test_monitor_chatter_boundary() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0))
        for i in range(CHATTER_TRANSITIONS - 1)
    ]
    assert _mon(samples).detections == []


def test_monitor_chatter_trigger() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0))
        for i in range(CHATTER_TRANSITIONS)
    ]
    mon = _mon(samples)
    assert mon.active_reason == "hysteresis_chatter_fault"
    assert mon.torque_allow_pct == 7.0


def test_monitor_actuator_stuck_boundary() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 45.0, tps=30.0) for i in range(ACTUATOR_STUCK_TICKS - 1)
    ]
    assert _mon(samples).detections == []


def test_monitor_actuator_stuck_trigger() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 45.0, tps=30.0) for i in range(ACTUATOR_STUCK_TICKS)
    ]
    mon = _mon(samples)
    assert mon.active_reason == "actuator_stuck_command"
    assert mon.safe_action is FaultAction.LIMP_HOME


def test_monitor_actuator_lag_boundary() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 45.0, tps=30.0 + 0.2 * i)
        for i in range(ACTUATOR_LAG_TICKS - 1)
    ]
    assert _mon(samples).detections == []


def test_monitor_actuator_lag_trigger() -> None:
    samples = _base() + [
        _s(600 + i * TICK_MS, 45.0, tps=30.0 + 0.2 * i)
        for i in range(ACTUATOR_LAG_TICKS)
    ]
    mon = _mon(samples)
    assert mon.active_reason == "actuator_feedback_lag"
    assert mon.torque_allow_pct == 7.0


def test_monitor_recovery_holdoff() -> None:
    seq = _base() + [
        _s(600 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0))
        for i in range(CHATTER_TRANSITIONS)
    ]
    tail = [_s(640 + i * TICK_MS, 30.0, switch=False) for i in range(37)]
    mon = _mon(seq + tail)
    assert mon.state is FaultState.NORMAL
    assert mon.cleared_at_ms == 1000
    mon_prev = _mon(seq + tail[:-1])
    assert mon_prev.state is FaultState.ACTIVE
    assert mon.torque_allow_pct == 100.0


def test_monitor_retriggers_after_recovery() -> None:
    seq = _base() + [
        _s(600 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0))
        for i in range(CHATTER_TRANSITIONS)
    ]
    seq += [_s(640 + i * TICK_MS, 30.0, switch=False) for i in range(40)]
    t2 = 1040
    seq += [
        _s(t2 + i * TICK_MS, 30.0, switch=bool(i % 2 == 0))
        for i in range(CHATTER_TRANSITIONS)
    ]
    mon = _mon(seq)
    assert len(mon.detections) == 2
    assert mon.clear_count == 1
    assert mon.state is FaultState.ACTIVE


def test_monitor_wheel_freeze_boundary() -> None:
    samples = list(_base())
    for k in range(WHEEL_FREEZE_FRAMES - 2):
        samples.append(
            _s(600 + k * 50, 30.0, counts=(40, 40, 40 + k, 40 + k), frame_new=True)
        )
    assert _mon(samples).detections == []


def test_monitor_wheel_freeze_trigger() -> None:
    samples = list(_base())
    for k in range(WHEEL_FREEZE_FRAMES + 1):
        samples.append(
            _s(600 + k * 50, 30.0, counts=(40, 40, 40 + k, 40 + k), frame_new=True)
        )
    mon = _mon(samples)
    assert mon.active_reason == "sensor_freeze_while_moving"
    assert mon.safe_action is FaultAction.DEGRADE_SPEED_LIMIT
    assert mon.torque_allow_pct == 100.0
    assert mon.speed_limit_kmh == 80.0


def test_monitor_axle_mismatch() -> None:
    samples = list(_base())
    for k in range(3):
        samples.append(
            _s(600 + k * 50, 30.0, counts=(50, 50, 58, 58), frame_new=True)
        )
    mon = _mon(samples)
    assert mon.active_reason == "wheel_speed_axle_mismatch"
    assert abs(wheel_count_to_kmh(58) - wheel_count_to_kmh(50)) > WHEEL_AXLE_TOL_KMH


def test_monitor_steering_mismatch() -> None:
    good = list(_base())
    for k in range(3):
        good.append(
            _s(600 + k * 50, 30.0, counts=(41, 49, 41, 49), sas_x10=100, frame_new=True)
        )
    assert _mon(good).detections == []
    bad = list(_base())
    for k in range(3):
        bad.append(
            _s(600 + k * 50, 30.0, counts=(41, 49, 41, 49), sas_x10=350, frame_new=True)
        )
    mon = _mon(bad)
    assert mon.active_reason == "steering_angle_mismatch"
    assert abs(
        steering_expected_lr_delta_kmh(wheel_count_to_kmh(45), 35.0)
        - steering_expected_lr_delta_kmh(wheel_count_to_kmh(45), 10.0)
    ) > STEER_TOL_KMH


def test_monitor_glitch_no_latch() -> None:
    base70 = _base(60, app=70.0)
    mon = _mon(base70 + [_s(600, 70.0, raw1=0), _s(610, 70.0)])
    assert [d.reason for d in mon.detections] == ["spike_glitch_rejected"]
    assert mon.detections[0].action is FaultAction.FILTERED_NO_ACTION
    assert mon.state is FaultState.NORMAL
    assert not mon.torque_dropped


def test_monitor_actuator_grace_after_recovery() -> None:
    # 겹침 고장(토크 컷) → 복구 뒤 600 ms 유예 동안 사후 액추에이터 오차 무시
    seq = _base() + [
        _s(600 + i * TICK_MS, 40.0, bpp=40.0)
        for i in range(OVERLAP_DEBOUNCE_TICKS + 1)
    ]
    seq += [_s(700 + i * TICK_MS, 30.0, bpp=0.0) for i in range(40)]
    mon = _mon(seq)
    assert mon.state is FaultState.NORMAL
    assert mon.clear_count == 1
    assert len(mon.detections) == 1


@pytest.mark.parametrize(
    "reason, action, allow",
    [
        (r, a, allow) for r, (a, allow) in G.REASON_ACTION_CONTRACT.items()
    ],
)
def test_reason_action_contract(reason: str, action: str, allow: float) -> None:
    act = F.REASON_ACTION[reason]
    assert act.value == action
    assert F.TORQUE_ALLOW_BY_ACTION[act] == allow


def test_reason_order_and_catalog() -> None:
    assert len(F.REASON_ORDER) == 14
    assert F.REASON_ORDER[0] == "stale_adc_sample_age"
    assert F.REASON_ORDER.index("adc_short_to_ground") < F.REASON_ORDER.index(
        "rate_of_change_limit_exceed"
    )
    catalog = M._signal_catalog()
    assert len(catalog) == 15
    assert {row["reason"] for row in catalog} == set(F.REASON_ORDER) | {
        "spike_glitch_rejected"
    }


def test_speed_limit_by_action() -> None:
    assert F.SPEED_LIMIT_BY_ACTION[FaultAction.DEGRADE_SPEED_LIMIT] == 80.0
    assert F.SPEED_LIMIT_BY_ACTION[FaultAction.TORQUE_CUT] is None


# ── 시뮬레이션 ──────────────────────────────────────────────────────────────
def test_interp_endpoints_and_mid() -> None:
    kf = M.FAULT_DRIVE
    assert M._interp(kf, 0) == (0.0, 0.0, 0.0)
    assert M._interp(kf, 10_000)[0] == 20.0
    a, b, _ = M._interp(kf, 3600)
    assert a == 70.0
    assert b == 0.0


def test_trial_seed_unique() -> None:
    s = {M._trial_seed(M.BASE_SEED, 2, t) for t in range(50)}
    assert len(s) == 50
    assert M._trial_seed(M.BASE_SEED, 2, 0) == M._trial_seed(M.BASE_SEED, 2, 0)


def test_scripts_have_ascending_times() -> None:
    for kf in list(M.NORMAL_SCRIPTS.values()) + [M.FAULT_DRIVE, M.FAULT_DRIVE_STEER]:
        times = [row[0] for row in kf]
        assert times == sorted(times)
        assert times[0] == 0
    assert len(M.NORMAL_SCRIPTS) == 3
    assert all(k in M.NORMAL_SCRIPTS for k in M.NORMAL_SUITES)


@pytest.mark.parametrize("suite", list(M.NORMAL_SUITES))
def test_single_normal_trial_clean(suite: str) -> None:
    row = M._run_normal_once(suite, 12345)
    assert row["detections"] == 0
    assert row["final_state"] == "normal"
    assert row["max_speed_kmh"] > 5.0
    assert row["min_margin"] > 0.0


def test_single_normal_trial_city_has_stop_and_switch() -> None:
    row = M._run_normal_once("normal_city_drive", 777)
    assert row["stop_events"] == 1
    assert row["switch_rise"] == 2
    assert row["overlap"] == 0


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIOS if s.detection == "detected"]
)
def test_single_scenario_trial_detects_and_recovers(key: str) -> None:
    out = M.run_trial(key, 777, inject=True)
    spec = M.SCENARIO_BY_KEY[key]
    assert out.detected is True
    assert out.reason == spec.expected_reason
    assert spec.expected_action is not None
    assert out.action == spec.expected_action.value
    assert out.checks and all(out.checks.values())


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIOS if s.detection == "detected"]
)
def test_single_scenario_control_clean(key: str) -> None:
    out = M.run_trial(key, 777, inject=False)
    assert out.detected is False
    assert out.final_state == "normal"


def test_limitation_trial_unseen_with_bias() -> None:
    out = M.run_trial(G.LIMITATION_KEY, 777, inject=True)
    assert out.detected is False
    assert out.checks == {"no_detection": True, "final_normal": True}
    assert out.bias_pct == pytest.approx(4.5)


def test_scenario_windows_inside_run() -> None:
    for spec in M.SCENARIOS:
        assert M.FAULT_START_MS < spec.window_end_ms <= M.SCENARIO_END_MS
    assert M.FAULT_START_MS % TICK_MS == 0
    assert M.SCENARIO_END_MS % TICK_MS == 0


def test_run_trial_short_to_ground_latency() -> None:
    out = M.run_trial("short_to_ground", 31337, inject=True)
    assert out.latency_ms == 10.0
    assert out.cleared is True
    assert out.recovery_ms is not None and out.recovery_ms > 0


def test_vectors_frames() -> None:
    vec = M._vectors()
    assert vec["frames"] == {
        "pedal": "094704A404292A4F",
        "throttle_steer": "080001F4007B1189",
        "wheel": "2D2E2C2D6407001F",
        "adc_status": "03E800000FA09A",
    }
    assert vec["wheel"]["kmh_per_count"] == 0.75
    assert vec["glitch"]["dev_raw"] == 1433


def test_config_contract() -> None:
    cfg = M._config(200, 200, M.BASE_SEED)
    assert cfg["tick_ms"] == TICK_MS
    assert cfg["thresholds"]["dual_channel_tol_pct"] == DUAL_CHANNEL_TOL_PCT
    assert cfg["thresholds"]["wheel_freeze_partner_delta_kmh"] == 2.25
    assert cfg["fault_start_ms"] == M.FAULT_START_MS
    assert len(cfg["thresholds"]) == 32
    assert len(cfg["environment"]) == 8


# ── 전체 실험·게이트 ────────────────────────────────────────────────────────
def test_run_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ticks"] == 600_000
    assert n["distance_km"] == 23.413
    assert n["suites"]["normal_cornering_steer"]["max_speed_kmh"] == 45.113


def test_run_normal_margins_below_thresholds(run: dict[str, Any]) -> None:
    mg = run["normal"]["margins"]
    assert mg["peak_dual_diff_pct"] < DUAL_CHANNEL_TOL_PCT
    assert mg["peak_rate_pct_per_tick"] < RATE_LIMIT_PCT_PER_TICK
    assert mg["peak_steer_delta_err_kmh"] < STEER_TOL_KMH
    assert mg["peak_axle_diff_kmh"] < WHEEL_AXLE_TOL_KMH
    assert mg["peak_adc_age_ms"] <= STALE_ADC_AGE_MS


def test_run_scenarios_all_detected_and_recovered(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["fault_scenarios"] == 15
    assert t["detected_scenarios"] == 14
    assert t["detected"] == 2800
    assert t["detection_rate_pct"] == 100.0
    assert t["recovered"] == 2800
    assert t["recovery_rate_pct"] == 100.0
    assert t["limitation_detected"] == 0
    assert t["control_false_alarms"] == 0
    assert t["normal_false_alarms"] == 0


def test_run_scenario_order_and_reasons(run: dict[str, Any]) -> None:
    assert run["scenario_order"] == list(G.SCENARIO_CONTRACT) + [G.LIMITATION_KEY]
    for key, exp in G.SCENARIO_CONTRACT.items():
        scn = run["scenarios"][key]
        assert scn["reason_counts"] == {exp["reason"]: 200}
        assert scn["action_counts"] == {exp["action"]: 200}
        assert scn["final_status_counts"] == {"normal": 200}
        assert scn["control_false_alarms"] == 0


def test_run_limitation_unseen(run: dict[str, Any]) -> None:
    lim = run["scenarios"][G.LIMITATION_KEY]
    assert lim["detected"] == 0
    assert lim["latency_ms"] is None
    assert lim["bias_pct"]["median"] == 4.5


def test_gate_all_checks_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 502


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["codec"] == {"passed": 74, "total": 74}
    assert groups["monitor"] == {"passed": 55, "total": 55}
    assert groups["normal"] == {"passed": 50, "total": 50}
    assert groups["scenario"] == {"passed": 247, "total": 247}
    assert groups["contract"] == {"passed": 72, "total": 72}
    assert groups["replay"] == {"passed": 4, "total": 4}


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))
