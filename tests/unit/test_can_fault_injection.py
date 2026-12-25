"""차량 SW QA #1 — 가상 CAN 결함 주입 · Fail-safe 검증 단위 테스트.

표준 라이브러리 코덱(엔디안·부호·오프셋·CRC-8·Alive Counter)과 가상 CAN 버스,
7종 결함 시나리오의 Fail-safe 검출 계약을 확인한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.vehicle_sw.can_fault_injection import dbc
from experiments.vehicle_sw.can_fault_injection import fault_injection as FI
from experiments.vehicle_sw.can_fault_injection import gate_can01 as G


def _defaults(message: dbc.MessageDef) -> dict[str, float]:
    out: dict[str, float] = {}
    for sig in message.payload_signals:
        out[sig.name] = sig.maximum if sig.length <= 1 else (
            0.5 * (sig.minimum + sig.maximum)
        )
    return out


# ── 1. CRC-8 / DBC 코덱 ─────────────────────────────────────────────────────
def test_crc8_sae_j1850_check_vector() -> None:
    assert dbc.crc8_sae_j1850(b"123456789") == 0x4B
    assert dbc.CRC8_CHECK_VALUE == 0x4B


def test_crc8_detects_every_single_bit_flip() -> None:
    frame = dbc.encode_frame(dbc.VEH_DYN, _defaults(dbc.VEH_DYN), alive=0)
    assert dbc.frame_crc_ok(dbc.VEH_DYN, frame)
    detected = 0
    for byte_index in range(dbc.VEH_DYN.dlc):
        for bit_index in range(8):
            data = bytearray(frame.data)
            data[byte_index] ^= 1 << bit_index
            bad = dbc.CanFrame(0.0, frame.frame_id, bytes(data))
            if not dbc.frame_crc_ok(dbc.VEH_DYN, bad):
                detected += 1
    assert detected == 64


def test_dbc_layout_has_no_overlap_and_stays_in_frame() -> None:
    for msg in dbc.MESSAGES:
        assert dbc.layout_issues(msg) == []
    assert len(dbc.MESSAGES) == 3
    total_signals = sum(len(m.signals) for m in dbc.MESSAGES)
    assert total_signals == 13


def test_little_endian_speed_vector() -> None:
    values = _defaults(dbc.VEH_DYN)
    values["VEH_SPEED"] = 123.45
    frame = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    assert (frame.data[0], frame.data[1]) == (0x39, 0x30)
    assert dbc.decode_frame(dbc.VEH_DYN, frame)["VEH_SPEED"] == pytest.approx(123.45)


def test_little_endian_offset_steer_angle() -> None:
    values = _defaults(dbc.VEH_DYN)
    values["STEER_ANGLE"] = 780.0
    hi = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    assert (hi.data[2], hi.data[3]) == (0xF0, 0x3C)
    assert dbc.decode_frame(dbc.VEH_DYN, hi)["STEER_ANGLE"] == pytest.approx(780.0)
    values["STEER_ANGLE"] = -780.0
    lo = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    assert (lo.data[2], lo.data[3]) == (0x00, 0x00)
    assert dbc.decode_frame(dbc.VEH_DYN, lo)["STEER_ANGLE"] == pytest.approx(-780.0)


def test_big_endian_signed_torque_request() -> None:
    values = _defaults(dbc.VEH_TQ)
    values["TQ_REQ"] = -25.0
    neg = dbc.encode_frame(dbc.VEH_TQ, values, alive=0)
    assert neg.data[0] == 0xF0
    assert (neg.data[1] & 0xF0) == 0x60
    assert dbc.decode_frame(dbc.VEH_TQ, neg)["TQ_REQ"] == pytest.approx(-25.0)
    values["TQ_REQ"] = 25.0
    pos = dbc.encode_frame(dbc.VEH_TQ, values, alive=0)
    assert pos.data[0] == 0x0F
    assert (pos.data[1] & 0xF0) == 0xA0
    assert dbc.decode_frame(dbc.VEH_TQ, pos)["TQ_REQ"] == pytest.approx(25.0)


def test_big_endian_unsigned_brake_pressure() -> None:
    values = _defaults(dbc.VEH_BRK)
    values["BRK_PRESSURE"] = 250.0
    frame = dbc.encode_frame(dbc.VEH_BRK, values, alive=0)
    assert (frame.data[1], frame.data[2]) == (0x61, 0xA8)
    assert dbc.decode_frame(dbc.VEH_BRK, frame)["BRK_PRESSURE"] == pytest.approx(
        250.0
    )


def test_alive_counter_wraps_mod_16() -> None:
    values = _defaults(dbc.VEH_DYN)
    top = dbc.encode_frame(dbc.VEH_DYN, values, alive=15)
    wrap = dbc.encode_frame(dbc.VEH_DYN, values, alive=16)
    assert dbc.alive_value(dbc.VEH_DYN, top) == 15
    assert dbc.alive_value(dbc.VEH_DYN, wrap) == 0


def test_payload_roundtrip_within_half_lsb() -> None:
    for msg in dbc.MESSAGES:
        for sig in msg.payload_signals:
            mid = 0.5 * (sig.minimum + sig.maximum)
            for physical in (sig.minimum, mid, sig.maximum):
                values = _defaults(msg)
                values[sig.name] = physical
                frame = dbc.encode_frame(msg, values, alive=3)
                decoded = dbc.decode_frame(msg, frame)[sig.name]
                assert abs(decoded - physical) <= sig.scale / 2.0 + 1e-9


def test_encode_rejects_out_of_range_unless_allowed() -> None:
    values = _defaults(dbc.VEH_BRK)
    values["BRK_PRESSURE"] = 300.0
    with pytest.raises(ValueError):
        dbc.encode_frame(dbc.VEH_BRK, values, alive=0)
    frame = dbc.encode_frame(
        dbc.VEH_BRK, values, alive=0, allow_out_of_range=True
    )
    assert dbc.decode_frame(dbc.VEH_BRK, frame)["BRK_PRESSURE"] == pytest.approx(
        300.0
    )


def test_corrupt_crc_breaks_only_crc_byte() -> None:
    frame = dbc.encode_frame(dbc.VEH_DYN, _defaults(dbc.VEH_DYN), alive=0)
    bad = dbc.corrupt_crc(frame, 0x5A)
    assert bad.data[:-1] == frame.data[:-1]
    assert bad.data[-1] == frame.data[-1] ^ 0x5A
    assert not dbc.frame_crc_ok(dbc.VEH_DYN, bad)


# ── 2. 가상 버스 · 어댑터 ────────────────────────────────────────────────────
def test_virtual_bus_delivers_to_other_nodes_only() -> None:
    bus = dbc.VirtualCanBus()
    sender = dbc.VirtualBusAdapter(bus, "ecu_tx")
    receiver = dbc.VirtualBusAdapter(bus, "ecu_rx")
    frame = dbc.encode_frame(dbc.VEH_DYN, _defaults(dbc.VEH_DYN), alive=1)
    sender.send(frame)
    assert sender.recv() is None
    assert receiver.recv() == frame
    assert receiver.recv() is None
    assert sender.node.sent == 1
    assert receiver.node.received == 1
    assert bus.trace == [frame]


class _FakeMessage:
    def __init__(
        self,
        arbitration_id: int,
        data: bytes,
        is_extended_id: bool = False,
        timestamp: float = 0.0,
        channel: str | None = None,
    ) -> None:
        self.arbitration_id = arbitration_id
        self.data = data
        self.is_extended_id = is_extended_id
        self.timestamp = timestamp
        self.channel = channel


class _FakeBus:
    def __init__(self) -> None:
        self.sent: list[Any] = []
        self.incoming: list[Any] = []

    def send(self, message: Any) -> None:
        self.sent.append(message)

    def recv(self, timeout: float | None = None) -> Any:
        return self.incoming.pop(0) if self.incoming else None


def test_python_can_adapter_converts_frames() -> None:
    fake = _FakeBus()
    adapter = dbc.PythonCanAdapter(fake, _FakeMessage)
    frame = dbc.encode_frame(dbc.VEH_TQ, _defaults(dbc.VEH_TQ), alive=5)
    adapter.send(frame)
    assert len(fake.sent) == 1
    assert fake.sent[0].arbitration_id == frame.frame_id
    assert fake.sent[0].data == frame.data
    assert fake.sent[0].is_extended_id is False
    assert adapter.recv(timeout_s=0.1) is None
    fake.incoming.append(
        _FakeMessage(
            arbitration_id=0x120,
            data=frame.data,
            timestamp=2.5,
            channel="vcan0",
        )
    )
    back = adapter.recv(timeout_s=0.1)
    assert back is not None
    assert back.frame_id == 0x120
    assert back.data == frame.data
    assert back.timestamp_ms == pytest.approx(2500.0)
    assert back.channel == "vcan0"


@pytest.mark.skipif(
    dbc.python_can_available(),
    reason="python-can 이 설치되어 있으면 미설치 경로를 못 본다",
)
def test_open_socketcan_raises_clear_error_without_python_can() -> None:
    with pytest.raises(RuntimeError, match="python-can"):
        dbc.open_socketcan("vcan0")


# ── 3. Fail-safe 모니터 · 결함 시나리오 ──────────────────────────────────────
def test_normal_traffic_has_no_failsafe_short() -> None:
    result = FI.run_trial(FI.BASE_SEED, 2000.0, None)
    assert result.detected is False
    assert result.reason is None
    assert result.frames_valid == result.frames_seen
    assert result.frames_seen > 300


@pytest.mark.parametrize("spec", FI.SCENARIOS, ids=[s.key for s in FI.SCENARIOS])
def test_each_fault_scenario_detects_with_expected_reason(
    spec: FI.ScenarioSpec,
) -> None:
    result = FI.run_trial(FI.BASE_SEED + 7, 1000.0, spec)
    assert result.detected is True
    assert result.reason == spec.expected_reason
    assert result.message == spec.message
    assert result.frames_from_onset == spec.expected_frames_from_onset
    assert result.action == "SAFE_STATE"
    assert result.command == {"TQ_REQ": 0.0, "TQ_EN": 0.0}
    assert result.latency_ms is not None
    assert (
        spec.nominal_latency_ms - 1.0
        <= result.latency_ms
        <= spec.nominal_latency_ms + 2.0
    )


def test_fault_scenarios_cover_at_least_five_kinds() -> None:
    kinds = {spec.fault_kind for spec in FI.SCENARIOS}
    assert len(FI.SCENARIOS) == 7
    assert len(kinds) == 7
    assert {"drop", "jitter", "alive_stuck", "alive_skip", "crc_corrupt",
            "range", "stuck_at"} == kinds


def test_run_trial_is_deterministic_for_same_seed() -> None:
    spec = FI.SCENARIO_BY_KEY["jitter_stretch"]
    first = FI.run_trial(424242, 1000.0, spec)
    second = FI.run_trial(424242, 1000.0, spec)
    assert first == second


def test_monitor_jitter_fault_can_preempt_timeout() -> None:
    spec = FI.SCENARIO_BY_KEY["jitter_stretch"]
    result = FI.run_trial(FI.BASE_SEED, 1000.0, spec)
    assert result.reason == "JITTER"
    assert result.frames_from_onset == 2


def test_percentile_and_wilson_helpers() -> None:
    assert FI.percentile([1.0, 2.0, 3.0, 4.0], 0.5) == pytest.approx(2.5)
    assert FI.percentile([5.0], 0.95) == pytest.approx(5.0)
    low, high = FI.wilson_interval(0, 200)
    assert low == 0.0
    assert high == pytest.approx(1.8846, abs=1e-3)
    assert FI.wilson_interval(0, 0) == (0.0, 100.0)


# ── 4. 게이트 계약(축소 실험으로 빠르게) ─────────────────────────────────────
@pytest.fixture(scope="module")
def small_run() -> dict[str, Any]:
    return FI.run_experiment(
        base_seed=FI.BASE_SEED,
        normal_trials=200,
        normal_duration_ms=200.0,
        fault_trials=20,
        fault_duration_ms=1000.0,
    )


def test_small_experiment_passes_all_gate_checks(small_run: dict[str, Any]) -> None:
    checks = G.evaluate(small_run)
    assert len(checks) == 38
    failed = [c["id"] for c in checks if not c["ok"]]
    assert failed == []
    assert small_run["normal"]["detections"] == 0
    assert small_run["normal"]["frames_checked"] == 200 * 40


def test_gate_main_from_json_writes_artifacts(
    tmp_path: Path, small_run: dict[str, Any]
) -> None:
    run_path = tmp_path / "run.json"
    run_path.write_text(json.dumps(small_run, ensure_ascii=False), encoding="utf-8")
    gate_path = tmp_path / "gate.json"
    txt_path = tmp_path / "gate.txt"
    code = G.main(
        [
            "--from-json",
            str(run_path),
            "--gate-json",
            str(gate_path),
            "--txt",
            str(txt_path),
        ]
    )
    assert code == 0
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    assert gate["summary"]["verdict"] == "PASS"
    assert gate["summary"]["passed"] == gate["summary"]["total"] == 38
    assert "PASS (38/38)" in txt_path.read_text(encoding="utf-8")


def test_gate_fails_when_scenario_misses_detection() -> None:
    run = FI.run_experiment(
        normal_trials=200,
        normal_duration_ms=200.0,
        fault_trials=5,
        fault_duration_ms=1000.0,
    )
    run["scenarios"]["crc_corrupt"]["detected"] = 4
    run["scenarios"]["crc_corrupt"]["missed"] = 1
    checks = G.evaluate(run)
    bad = {c["id"] for c in checks if not c["ok"]}
    assert "crc_corrupt_detection" in bad
