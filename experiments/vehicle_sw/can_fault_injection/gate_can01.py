"""차량 SW QA #1 게이트 — 가상 CAN 결함 주입 Fail-safe 검증의 수치 계약.

`fault_injection.run_experiment()` 결과(run.json)를 입력으로 코덱·정상 트래픽·
결함 7종의 탐지율 · 지연 · Fail-safe 진입 시점을 38개 검사로 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/can_fault_injection/gate_can01.py \\
        --json reports/vehicle-sw-can01/run.json \\
        --gate-json reports/vehicle-sw-can01/gate.json \\
        --txt reports/vehicle-sw-can01/gate-run.txt
    python3 experiments/vehicle_sw/can_fault_injection/gate_can01.py \\
        --from-json reports/vehicle-sw-can01/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.can_fault_injection import dbc
from experiments.vehicle_sw.can_fault_injection import fault_injection as FI
from experiments.vehicle_sw.can_fault_injection.dbc import (
    CanFrame,
    MessageDef,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-can01" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-can01" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-can01" / "gate-run.txt"


@dataclass
class _FakeCanMessage:
    """python-can Message 와 같은 속성을 가진 가짜 메시지(CI에 can 미설치)."""

    arbitration_id: int
    data: bytes
    is_extended_id: bool = False
    timestamp: float = 0.0
    channel: str | None = None


class _FakeCanBus:
    """python-can Bus 의 send/recv 만 흉내 내는 가짜 버스."""

    def __init__(self) -> None:
        self.sent: list[_FakeCanMessage] = []
        self.incoming: list[_FakeCanMessage] = []

    def send(self, message: _FakeCanMessage) -> None:
        self.sent.append(message)

    def recv(self, timeout: float | None = None) -> _FakeCanMessage | None:
        if not self.incoming:
            return None
        return self.incoming.pop(0)


def _payload_defaults(message: MessageDef) -> dict[str, float]:
    """모든 물리 신호를 범위 중앙값(1비트 플래그는 최대값)으로 채운 사전."""
    values: dict[str, float] = {}
    for sig in message.payload_signals:
        if sig.length <= 1:
            values[sig.name] = sig.maximum
        else:
            values[sig.name] = 0.5 * (sig.minimum + sig.maximum)
    return values


def _add(
    checks: list[dict[str, Any]],
    cid: str,
    group: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool,
) -> None:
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


def _codec_checks(checks: list[dict[str, Any]]) -> None:
    """코덱 계약 — CRC-8 검산값 · 단일 비트 플립 · 엔디안 · 부호 · Alive · 왕복."""
    actual_crc = dbc.crc8_sae_j1850(dbc.CRC8_CHECK_VECTOR)
    _add(
        checks,
        "crc8_check_vector",
        "codec",
        "CRC-8/SAE-J1850 '123456789' 검산값",
        f"0x{dbc.CRC8_CHECK_VALUE:02X}",
        f"0x{actual_crc:02X}",
        actual_crc == dbc.CRC8_CHECK_VALUE,
    )

    frame = dbc.encode_frame(dbc.VEH_DYN, _payload_defaults(dbc.VEH_DYN), alive=0)
    flips_ok = 0
    total_bits = dbc.VEH_DYN.dlc * 8
    for byte_index in range(dbc.VEH_DYN.dlc):
        for bit_index in range(8):
            data = bytearray(frame.data)
            data[byte_index] ^= 1 << bit_index
            flipped = CanFrame(0.0, frame.frame_id, bytes(data))
            if not dbc.frame_crc_ok(dbc.VEH_DYN, flipped):
                flips_ok += 1
    _add(
        checks,
        "crc8_bit_flip",
        "codec",
        "CRC-8 단일 비트 플립 64비트 전부 검출",
        f"{total_bits}/{total_bits}",
        f"{flips_ok}/{total_bits}",
        flips_ok == total_bits,
    )

    issues: list[str] = []
    for msg in dbc.MESSAGES:
        issues.extend(dbc.layout_issues(msg))
    _add(
        checks,
        "dbc_layout_disjoint",
        "codec",
        "가상 DBC 13신호 비트 겹침 · 경계 이탈 0",
        "0 issues",
        f"{len(issues)} issues",
        not issues,
    )

    values = _payload_defaults(dbc.VEH_DYN)
    values["VEH_SPEED"] = 123.45
    speed_frame = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    speed_bytes = f"{speed_frame.data[0]:02X} {speed_frame.data[1]:02X}"
    _add(
        checks,
        "le_speed_vector",
        "codec",
        "리틀 엔디안 VEH_SPEED 123.45 km/h → 39 30",
        "39 30",
        speed_bytes,
        speed_frame.data[0] == 0x39 and speed_frame.data[1] == 0x30,
    )

    values = _payload_defaults(dbc.VEH_TQ)
    values["TQ_REQ"] = -25.0
    neg = dbc.encode_frame(dbc.VEH_TQ, values, alive=0)
    values["TQ_REQ"] = 25.0
    pos = dbc.encode_frame(dbc.VEH_TQ, values, alive=0)
    neg_ok = neg.data[0] == 0xF0 and (neg.data[1] & 0xF0) == 0x60
    pos_ok = pos.data[0] == 0x0F and (pos.data[1] & 0xF0) == 0xA0
    _add(
        checks,
        "be_signed_tqreq_vector",
        "codec",
        "빅 엔디안 12비트 부호 TQ_REQ -25.0 / +25.0 % → F0 60 / 0F A0",
        "F0 60 / 0F A0",
        f"{neg.data[0]:02X} {neg.data[1] & 0xF0:02X} / "
        f"{pos.data[0]:02X} {pos.data[1] & 0xF0:02X}",
        neg_ok and pos_ok,
    )

    values = _payload_defaults(dbc.VEH_BRK)
    values["BRK_PRESSURE"] = 250.0
    brake = dbc.encode_frame(dbc.VEH_BRK, values, alive=0)
    brake_ok = brake.data[1] == 0x61 and brake.data[2] == 0xA8
    _add(
        checks,
        "be_unsigned_brkpressure_vector",
        "codec",
        "빅 엔디안 16비트 BRK_PRESSURE 250.00 bar → 61 A8",
        "61 A8",
        f"{brake.data[1]:02X} {brake.data[2]:02X}",
        brake_ok,
    )

    values = _payload_defaults(dbc.VEH_DYN)
    values["STEER_ANGLE"] = 780.0
    hi = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    values["STEER_ANGLE"] = -780.0
    lo = dbc.encode_frame(dbc.VEH_DYN, values, alive=0)
    steer_ok = (
        hi.data[2] == 0xF0
        and hi.data[3] == 0x3C
        and lo.data[2] == 0x00
        and lo.data[3] == 0x00
    )
    _add(
        checks,
        "le_offset_steer_vector",
        "codec",
        "리틀 엔디안 오프셋 STEER_ANGLE ±780.0 deg → F0 3C / 00 00",
        "F0 3C / 00 00",
        f"{hi.data[2]:02X} {hi.data[3]:02X} / {lo.data[2]:02X} {lo.data[3]:02X}",
        steer_ok,
    )

    defs = _payload_defaults(dbc.VEH_DYN)
    wrap = dbc.encode_frame(dbc.VEH_DYN, defs, alive=16)
    top = dbc.encode_frame(dbc.VEH_DYN, defs, alive=15)
    wrap_ok = (
        dbc.alive_value(dbc.VEH_DYN, wrap) == 0
        and dbc.alive_value(dbc.VEH_DYN, top) == 15
    )
    _add(
        checks,
        "alive_counter_wrap",
        "codec",
        "Alive Counter mod 16 랩(15→15 · 16→0)",
        "16→0 · 15→15",
        f"16→{dbc.alive_value(dbc.VEH_DYN, wrap)} · "
        f"15→{dbc.alive_value(dbc.VEH_DYN, top)}",
        wrap_ok,
    )

    total = 0
    passed = 0
    for msg in dbc.MESSAGES:
        for sig in msg.payload_signals:
            if sig.length <= 1:
                samples = [sig.minimum, sig.maximum]
            else:
                span = sig.maximum - sig.minimum
                samples = [
                    sig.minimum,
                    sig.minimum + 0.25 * span,
                    0.5 * (sig.minimum + sig.maximum),
                    sig.minimum + 0.75 * span,
                    sig.maximum,
                ]
            for sample in samples:
                values = _payload_defaults(msg)
                values[sig.name] = sample
                encoded = dbc.encode_frame(msg, values, alive=3)
                decoded = dbc.decode_frame(msg, encoded)[sig.name]
                total += 1
                if abs(decoded - sample) <= sig.scale / 2.0 + 1e-9:
                    passed += 1
    _add(
        checks,
        "payload_roundtrip",
        "codec",
        "물리 신호 7개 인코드→디코드 왕복(오차 ≤ ½ LSB)",
        f"{total}/{total}",
        f"{passed}/{total}",
        passed == total,
    )

    rejected = False
    try:
        bad_values = _payload_defaults(dbc.VEH_BRK)
        bad_values["BRK_PRESSURE"] = 300.0
        dbc.encode_frame(dbc.VEH_BRK, bad_values, alive=0)
    except ValueError:
        rejected = True
    allowed = dbc.encode_frame(
        dbc.VEH_BRK, bad_values, alive=0, allow_out_of_range=True
    )
    allowed_value = dbc.decode_frame(dbc.VEH_BRK, allowed)["BRK_PRESSURE"]
    _add(
        checks,
        "range_guard",
        "codec",
        "범위 이탈 300 bar 는 기본 거부 · 결함 주입 시만 허용",
        "거부 / 300.0",
        f"{'거부' if rejected else '통과'} / {allowed_value:.1f}",
        rejected and abs(allowed_value - 300.0) < 1e-9,
    )


def _adapter_checks(checks: list[dict[str, Any]]) -> None:
    """가상 버스 왕복 · python-can 어댑터(가짜 메시지) 변환 계약."""
    bus = dbc.VirtualCanBus()
    sender = dbc.VirtualBusAdapter(bus, "ecu_tx")
    receiver = dbc.VirtualBusAdapter(bus, "ecu_rx")
    frame = dbc.encode_frame(dbc.VEH_DYN, _payload_defaults(dbc.VEH_DYN), alive=7)
    sender.send(frame)
    got = receiver.recv()
    empty = receiver.recv()
    loop_ok = (
        got is not None
        and got.frame_id == frame.frame_id
        and got.data == frame.data
        and empty is None
        and len(bus.trace) == 1
    )
    _add(
        checks,
        "virtual_bus_loopback",
        "adapter",
        "가상 버스 2노드 왕복(프레임 동일 · 수신 큐 소진 시 None)",
        "동일 프레임 1건",
        "일치" if loop_ok else "불일치",
        loop_ok,
    )

    fake_bus = _FakeCanBus()
    adapter = dbc.PythonCanAdapter(fake_bus, _FakeCanMessage)
    adapter.send(frame)
    sent = fake_bus.sent[0] if fake_bus.sent else None
    send_ok = (
        sent is not None
        and sent.arbitration_id == frame.frame_id
        and sent.data == frame.data
        and sent.is_extended_id is False
    )
    fake_bus.incoming.append(
        _FakeCanMessage(
            arbitration_id=0x121,
            data=frame.data,
            timestamp=1.25,
            channel="vcan0",
        )
    )
    back = adapter.recv(timeout_s=0.1)
    none_back = adapter.recv(timeout_s=0.1)
    recv_ok = (
        back is not None
        and back.frame_id == 0x121
        and back.data == frame.data
        and abs(back.timestamp_ms - 1250.0) < 1e-9
        and back.channel == "vcan0"
        and none_back is None
    )
    _add(
        checks,
        "python_can_adapter_roundtrip",
        "adapter",
        "python-can 어댑터 변환(가짜 Bus · Message) 송신 속성 · 수신 ms 변환",
        "id 0x120 → 0x121 · t 1250.0 ms · None",
        f"send {'ok' if send_ok else 'x'} · recv {'ok' if recv_ok else 'x'}",
        send_ok and recv_ok,
    )


def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    """정상 트래픽 오탐률 계약."""
    normal = run["normal"]
    detections = int(normal["detections"])
    _add(
        checks,
        "normal_fp_zero",
        "normal",
        "정상 트래픽 Fail-safe 오탐 0회",
        "0",
        str(detections),
        detections == 0,
    )
    upper = float(normal["wilson95_upper_pct"])
    _add(
        checks,
        "normal_fp_wilson_upper",
        "normal",
        "오탐률 Wilson 95 % 상한 ≤ 2.0 %",
        "<= 2.0 %",
        f"{upper} %",
        upper <= 2.0,
    )
    trials = int(normal["trials"])
    duration = float(normal["duration_ms"])
    per_trial = sum(math.ceil(duration / msg.cycle_ms) for msg in dbc.MESSAGES)
    expected_frames = trials * per_trial
    frames = int(normal["frames_checked"])
    _add(
        checks,
        "normal_frames_checked",
        "normal",
        "정상 트래픽 검사 프레임 수(시행 × 3메시지 주기 합)",
        str(expected_frames),
        str(frames),
        frames == expected_frames,
    )
    valid = int(normal["frames_valid"])
    _add(
        checks,
        "normal_frames_valid",
        "normal",
        "정상 프레임 100 % CRC · Alive · 범위 통과",
        str(frames),
        str(valid),
        valid == frames,
    )


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    """결함 7종 — 탐지율 · 사유 · 지연 · Fail-safe 진입 시점 계약."""
    for key in run["scenario_order"]:
        scn = run["scenarios"][key]
        trials = int(scn["trials"])
        detected = int(scn["detected"])
        reason = str(scn["expected_reason"])
        message = str(scn["message"])
        entry = scn["fail_safe_entry"]
        reasons = entry["reason_counts"]
        messages = entry["message_counts"]
        det_ok = (
            detected == trials
            and int(scn["missed"]) == 0
            and reasons == {reason: trials}
            and messages == {message: trials}
        )
        _add(
            checks,
            f"{key}_detection",
            "scenario",
            f"{key}: 탐지율 100 % · 사유 {reason} · 메시지 {message}",
            f"{trials}/{trials} {reason}",
            f"{detected}/{trials} {reasons}",
            det_ok,
        )
        latency = scn["latency_ms"]
        nominal = float(scn["nominal_latency_ms"])
        if latency is None:
            _add(
                checks,
                f"{key}_latency",
                "scenario",
                f"{key}: 탐지 지연 중앙 {nominal} ms ± 1.5 ms",
                f"{nominal} ms",
                "검출 없음",
                False,
            )
        else:
            lat_ok = (
                abs(float(latency["median"]) - nominal) <= 1.5
                and float(latency["min"]) >= nominal - 1.0
                and float(latency["max"]) <= nominal + 2.0
            )
            _add(
                checks,
                f"{key}_latency",
                "scenario",
                f"{key}: 탐지 지연 중앙 {nominal} ms (±1.0~+2.0 ms)",
                f"중앙 {nominal} ms",
                f"중앙 {latency['median']} · {latency['min']}~{latency['max']} ms",
                lat_ok,
            )
        frames = scn["frames_from_onset"]
        exp_frames = int(scn["expected_frames_from_onset"])
        action_ok = entry["action_counts"] == {"SAFE_STATE": trials}
        command_ok = entry["command_counts"] == {"TQ_EN=0,TQ_REQ=0": trials}
        frames_ok = (
            int(frames["min"]) == exp_frames
            and int(frames["median"]) == exp_frames
            and int(frames["max"]) == exp_frames
        )
        entered = entry["entered_at_ms"]
        entered_ok = False
        if entered is not None and latency is not None:
            expected_entered = float(scn["onset_ms"]) + float(latency["median"])
            entered_ok = abs(float(entered["median"]) - expected_entered) <= 1e-6
        _add(
            checks,
            f"{key}_entry",
            "scenario",
            f"{key}: Fail-safe {exp_frames}프레임째 진입 · SAFE_STATE"
            "(TQ_REQ=0, TQ_EN=0)",
            f"{exp_frames} frames · SAFE_STATE",
            f"{frames['min']}/{frames['median']}/{frames['max']} frames · "
            f"{entry['action_counts']} · cmd {entry['command_counts']}",
            frames_ok and action_ok and command_ok and entered_ok,
        )


def _replay_check(checks: list[dict[str, Any]], base_seed: int) -> None:
    """같은 시드 두 번 → 같은 검출 시각·사유·프레임(결정론)."""
    spec = FI.SCENARIO_BY_KEY["crc_corrupt"]
    seed = base_seed + 500_000
    first = FI.run_trial(seed, 1000.0, spec, FI.FAULT_ONSET_MS)
    second = FI.run_trial(seed, 1000.0, spec, FI.FAULT_ONSET_MS)
    signature = (
        first.detected,
        first.reason,
        first.entered_at_ms,
        first.frames_from_onset,
        first.latency_ms,
        first.command,
    )
    same = signature == (
        second.detected,
        second.reason,
        second.entered_at_ms,
        second.frames_from_onset,
        second.latency_ms,
        second.command,
    )
    _add(
        checks,
        "deterministic_replay",
        "replay",
        "같은 시드 재실행 → 같은 Fail-safe 진입 시각 · 사유",
        "동일",
        "동일" if same else f"{signature} != {second}",
        same,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 38개 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks)
    _adapter_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    base_seed = int(run.get("config", {}).get("base_seed", FI.BASE_SEED))
    _replay_check(checks, base_seed)
    return checks


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #1 — 가상 CAN 결함 주입 Fail-safe 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 메시지 | 탐지 | 지연 중앙 ms (min~max) | 진입 프레임 | 사유 |",
        "|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        reason = ",".join(scn["fail_safe_entry"]["reason_counts"])
        lines.append(
            f"| {key} | {scn['message']} {scn['frame_id']} ({scn['cycle_ms']:g} ms) "
            f"| {scn['detected']}/{scn['trials']} "
            f"| {lat['median']} ({lat['min']}~{lat['max']}) "
            f"| {scn['frames_from_onset']['median']} | {reason} |"
        )
    lines.append("")
    lines.append(
        f"- 정상 트래픽: 오탐 {gate['normal']['detections']}"
        f"/{gate['normal']['trials']} "
        f"({gate['normal']['false_positive_rate_pct']} %, Wilson 상한 "
        f"{gate['normal']['wilson95_upper_pct']} %) · 프레임 "
        f"{gate['normal']['frames_checked']:,}"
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
    parser = argparse.ArgumentParser(description="차량 SW QA #1 Fail-safe 게이트")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument(
        "--normal-trials", type=int, default=FI.DEFAULT_NORMAL_TRIALS
    )
    parser.add_argument("--fault-trials", type=int, default=FI.DEFAULT_FAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = FI.run_experiment(
            normal_trials=args.normal_trials, fault_trials=args.fault_trials
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/can_fault_injection",
        "title": "차량 SW QA #1: 가상 CAN 신호 결함 주입과 Fail-safe 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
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
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


if __name__ == "__main__":
    raise SystemExit(main())
