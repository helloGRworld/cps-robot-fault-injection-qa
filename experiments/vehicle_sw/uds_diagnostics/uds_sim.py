"""차량 SW QA #2 — 가상 UDS 진단·DTC 디바운싱·NRC 결함 주입 실험.

표준 라이브러리만으로 가상 진단 채널(ISO-TP SF/FF/CF + 흐름 제어)과 UDS
진단 서버를 만들고, 고정 시드로 결함을 주입해 테스터가 얼마나 정확히
검출하는지 잰다. 실제 차량·ECU·CANoe/vTESTstudio·OEM Seed/Key 알고리즘·
ISO 14229 전 규격 인증과는 무관한 합성 시뮬레이션이다.

    · 정상 진단 시퀀스 200회(요청 12개/회) + 정상 DTC 수명주기 200회
    · 결함 시나리오 17종 × 200회 — 각 시나리오마다 같은 시드의 정상 대조 200회
      1. s3_timeout_bypass         S3 5,000 ms 뒤 Default 복귀·보안 잠금 누락
      2. nrc_misclassify           NRC 오분류(0x13↔0x12, 0x7E·0x7F→0x11) 12종 탐침
      3. protected_did_bypass      비인증 보호 DID 노출(NRC 0x33 누락)
      4. security_lockout_missing  잘못된 키 3회 뒤 지연 잠금(NRC 0x37) 누락
      5. dtc_debounce_chatter      채터링(실패 2·정상 1 반복)에서 오확정
      6. dtc_confirm_early         Confirmed 5표본 조기 진입
      7. dtc_confirm_late          Confirmed 6표본 미진입(7표본 늦은 진입)
      8. dtc_heal_stuck            정상 3표본에도 Healed 안 됨
      9. dtc_heal_early            1표본 만에 Healed
     10. dtc_clear_while_driving   주행 중(30 km/h) ClearDTC 허용
     11. dtc_clear_active_fault    고장 지속 중 ClearDTC 허용
     12. dtc_clear_healed_refused  조건 충족(정지·정상)인데 ClearDTC 거부
     13. p2_response_delay         응답 지연(P2 초과·0x78 없음)
     14. p2_pending_missing        0x78 누락 후 P2 초과
     15. p2star_timeout            0x78 뒤 P2* 초과
     16. isotp_cf_loss             연속 프레임 손실 → N_Cr 타임아웃
     17. response_lost             응답 전체 손실 → P2 타임아웃

    python3 experiments/vehicle_sw/uds_diagnostics/uds_sim.py \\
        --json reports/vehicle-sw-uds02/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import heapq
import json
import math
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.uds_diagnostics import isotp
from experiments.vehicle_sw.uds_diagnostics import uds_server as S
from experiments.vehicle_sw.uds_diagnostics.isotp import (
    IsoTpReassembler,
    IsotpSequenceError,
)
from experiments.vehicle_sw.uds_diagnostics.uds_server import (
    PUBLIC_DIDS,
    SID_NEGATIVE_RESPONSE,
    SplitMix64,
    UdsServer,
    mock_key_from_seed,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261226
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200

REQUEST_ID = 0x7E0
RESPONSE_ID = 0x7E8
FRAME_LATENCY_MS = 0.1
FC_DELAY_MS = 0.2
ST_MIN_MS = 5.0
INTER_REQUEST_GAP_MS = 10.0
DTC_SAMPLE_PERIOD_MS = S.SAMPLE_PERIOD_MS
CHATTER_CYCLES = 30
S3_IDLE_JITTER_MIN_MS = 50.0
S3_IDLE_JITTER_MAX_MS = 500.0


# ── 결함 시나리오 정의 ────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 한 개의 계약."""

    key: str
    title: str
    fault_kind: str
    fault_description: str
    expected_reason: str
    latency_window_ms: tuple[float, float]
    detail: str


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="s3_timeout_bypass",
        title="S3 타임아웃 복귀 누락",
        fault_kind="s3_timeout_ignored",
        fault_description="Extended 세션에서 5,000 ms 넘게 idle 해도 "
        "Default 복귀·보안 잠금을 하지 않는다",
        expected_reason="s3_timeout_ignored",
        latency_window_ms=(50.0, 520.0),
        detail="Extended+보안 해제 → S3 5,000 ms + 50~500 ms idle → 보호 DID·Seed 탐침",
    ),
    ScenarioSpec(
        key="nrc_misclassify",
        title="NRC 오분류",
        fault_kind="nrc_misclassification",
        fault_description="0x13↔0x12 를 바꾸고 0x7E·0x7F 를 0x11 로 답한다",
        expected_reason="nrc_mismatch",
        latency_window_ms=(14.0, 45.0),
        detail="Default 10종 + Extended 2종 = NRC 탐침 12종"
        "(0x11·0x12·0x13·0x31·0x7E·0x7F)",
    ),
    ScenarioSpec(
        key="protected_did_bypass",
        title="보호 DID 무인증 노출",
        fault_kind="security_check_skipped",
        fault_description="보안 잠금 상태에서도 보호 DID 0xF1A0 를 그대로 읽어 준다",
        expected_reason="protected_did_served",
        latency_window_ms=(2.0, 25.0),
        detail="Default 세션에서 ReadDataByIdentifier(0xF1A0) → 기대 NRC 0x33",
    ),
    ScenarioSpec(
        key="security_lockout_missing",
        title="보안 실패 잠금 누락",
        fault_kind="security_lockout_absent",
        fault_description="잘못된 키 3회 뒤 10,000 ms 지연 잠금(0x37)을 걸지 않는다",
        expected_reason="lockout_absent",
        latency_window_ms=(70.0, 130.0),
        detail="Extended 에서 틀린 키 3회(0x35) → requestSeed → 기대 NRC 0x37",
    ),
    ScenarioSpec(
        key="dtc_debounce_chatter",
        title="DTC 디바운스 채터링 오확정",
        fault_kind="debounce_chatter_confirm",
        fault_description="정상 표본에서 실패 카운터를 리셋하지 않아 "
        "채터링이 누적돼 Confirmed 된다",
        expected_reason="confirmed_on_chatter",
        latency_window_ms=(895.0, 950.0),
        detail="실패 2·정상 1 × 30주기(90표본, 900 ms) 뒤 "
        "0x19 0x01 0x08 조회 → 기대 0건",
    ),
    ScenarioSpec(
        key="dtc_confirm_early",
        title="Confirmed 조기 진입(5표본)",
        fault_kind="confirm_threshold_early",
        fault_description="연속 실패 5표본에서 Confirmed 비트를 세운다(정상 6표본)",
        expected_reason="confirmed_early",
        latency_window_ms=(50.0, 80.0),
        detail="연속 실패 5표본(50 ms)에서 0x19 0x01 0x08 조회 → 기대 0건",
    ),
    ScenarioSpec(
        key="dtc_confirm_late",
        title="Confirmed 미진입(6표본)",
        fault_kind="confirm_threshold_late",
        fault_description="연속 실패 6표본(정상 Confirmed 시점)에 Confirmed 가 없다",
        expected_reason="confirmed_late",
        latency_window_ms=(75.0, 105.0),
        detail="연속 실패 6표본(60 ms)에서 0x19 0x01 0x08 조회 → 기대 1건",
    ),
    ScenarioSpec(
        key="dtc_heal_stuck",
        title="Healed 정지",
        fault_kind="heal_missing",
        fault_description="정상 3표본이 연속돼도 testFailed 비트를 지우지 않는다",
        expected_reason="heal_stuck",
        latency_window_ms=(110.0, 160.0),
        detail="실패 6표본(Confirmed) → 정상 3표본(30 ms) → "
        "0x19 0x01 0x01 조회 → 기대 0건",
    ),
    ScenarioSpec(
        key="dtc_heal_early",
        title="Healed 조기 진입(1표본)",
        fault_kind="heal_threshold_early",
        fault_description="정상 1표본 만에 testFailed 비트를 지운다(정상 3표본)",
        expected_reason="healed_early",
        latency_window_ms=(65.0, 100.0),
        detail="실패 6표본 → 정상 1표본(10 ms) → 0x19 0x01 0x01 조회 → 기대 1건",
    ),
    ScenarioSpec(
        key="dtc_clear_while_driving",
        title="주행 중 ClearDTC 허용",
        fault_kind="clear_conditions_ignored",
        fault_description="차속 30 km/h 에서도 ClearDTC 0x14 를 받아 준다",
        expected_reason="clear_while_driving_allowed",
        latency_window_ms=(1.0, 20.0),
        detail="정지·정상 DTC → 차속 30 km/h → 0x14 0xFFFFFF → 기대 NRC 0x22",
    ),
    ScenarioSpec(
        key="dtc_clear_active_fault",
        title="고장 지속 중 ClearDTC 허용",
        fault_kind="clear_conditions_ignored",
        fault_description="testFailed 가 켜진 채로 ClearDTC 0x14 를 받아 준다",
        expected_reason="clear_active_fault_allowed",
        latency_window_ms=(1.0, 20.0),
        detail="연속 실패 6표본(고장 지속·정지) → 0x14 0xFFFFFF → 기대 NRC 0x22",
    ),
    ScenarioSpec(
        key="dtc_clear_healed_refused",
        title="조건 충족 ClearDTC 거부",
        fault_kind="clear_valid_refused",
        fault_description="정지·정상(조건 충족)인데 ClearDTC 를 NRC 0x22 로 거부한다",
        expected_reason="clear_refused_when_valid",
        latency_window_ms=(1.0, 20.0),
        detail="실패 6표본 → 정상 3표본(Healed) → 정지 → "
        "0x14 0xFFFFFF → 기대 0x54·기록 0건",
    ),
    ScenarioSpec(
        key="p2_response_delay",
        title="P2 응답 지연",
        fault_kind="response_delay_p2",
        fault_description="0x78 없이 최종 응답이 60~100 ms 늦게 도착한다"
        "(P2 50 ms 초과)",
        expected_reason="p2_timeout",
        latency_window_ms=(49.9, 50.1),
        detail="ReadDataByIdentifier(0xF187) 응답에 +60~100 ms 지연 → 기대 P2 타임아웃",
    ),
    ScenarioSpec(
        key="p2_pending_missing",
        title="0x78 누락 후 P2 초과",
        fault_kind="pending_frame_dropped",
        fault_description="느린 서비스에서 0x78(ResponsePending)을 보내지 않고 "
        "60~95 ms 뒤에 응답한다",
        expected_reason="p2_timeout",
        latency_window_ms=(49.9, 50.1),
        detail="0x19 0x02 0xFF(느린 서비스)에서 0x78 유실 → 기대 P2 타임아웃",
    ),
    ScenarioSpec(
        key="p2star_timeout",
        title="P2* 초과",
        fault_kind="response_delay_p2star",
        fault_description="0x78 뒤 최종 응답이 P2* 5,000 ms 를 넘겨 도착한다",
        expected_reason="p2star_timeout",
        latency_window_ms=(5000.0, 5100.0),
        detail="0x19 0x02 0xFF 응답을 0x78 뒤 +5,100~5,300 ms 지연 → 기대 P2* 타임아웃",
    ),
    ScenarioSpec(
        key="isotp_cf_loss",
        title="ISO-TP 연속 프레임 손실",
        fault_kind="isotp_cf_dropped",
        fault_description="20바이트 응답의 마지막 연속 프레임(CF 2)이 유실된다",
        expected_reason="isotp_ncr_timeout",
        latency_window_ms=(1000.0, 1030.0),
        detail="ReadDataByIdentifier(0xF190, 20바이트) CF 2 유실 → "
        "기대 N_Cr 1,000 ms 타임아웃",
    ),
    ScenarioSpec(
        key="response_lost",
        title="응답 전체 손실",
        fault_kind="response_lost",
        fault_description="응답 프레임이 하나도 도착하지 않는다",
        expected_reason="p2_timeout",
        latency_window_ms=(49.9, 50.1),
        detail="ReadDataByIdentifier(0xF187) 응답 전체 유실 → 기대 P2 타임아웃",
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

# NRC 탐침 12종 — (탐침 이름, 요청 바이트, 기대 NRC)
DEFAULT_NRC_PROBES: tuple[tuple[str, bytes, int], ...] = (
    ("service_not_supported", bytes([0x2E, 0xF1, 0x90, 0x00]), 0x11),
    ("session_len_error", bytes([0x10]), 0x13),
    ("did_truncated", bytes([0x22, 0xF1]), 0x13),
    ("security_in_default", bytes([0x27, 0x01]), 0x7E),
    ("clear_in_default", bytes([0x14, 0xFF, 0xFF, 0xFF]), 0x7F),
    ("session_sub_unsupported", bytes([0x10, 0x05]), 0x12),
    ("dtc_sub_unsupported", bytes([0x19, 0x0A]), 0x12),
    ("tp_sub_unsupported", bytes([0x3E, 0x05]), 0x12),
    ("tp_len_error", bytes([0x3E]), 0x13),
    ("did_out_of_range", bytes([0x22, 0x12, 0x34]), 0x31),
)
EXTENDED_NRC_PROBES: tuple[tuple[str, bytes, int], ...] = (
    ("key_len_error", bytes([0x27, 0x02, 0x11, 0x22, 0x33]), 0x13),
    ("security_sub_unsupported", bytes([0x27, 0x04]), 0x12),
)


# ── 요청 빌더 ────────────────────────────────────────────────────────────────
def req_session(sub: int) -> bytes:
    return bytes([S.SID_DIAGNOSTIC_SESSION_CONTROL, sub])


def req_read_did(did: int) -> bytes:
    return bytes([S.SID_READ_DATA_BY_IDENTIFIER, (did >> 8) & 0xFF, did & 0xFF])


def req_read_dtc(mask: int) -> bytes:
    return bytes([S.SID_READ_DTC_INFORMATION, 0x02, mask])


def req_dtc_count(mask: int) -> bytes:
    return bytes([S.SID_READ_DTC_INFORMATION, 0x01, mask])


def req_clear_dtc() -> bytes:
    return bytes([S.SID_CLEAR_DIAGNOSTIC_INFORMATION, 0xFF, 0xFF, 0xFF])


def req_security_seed() -> bytes:
    return bytes([S.SID_SECURITY_ACCESS, 0x01])


def req_security_key(key: int) -> bytes:
    return bytes([S.SID_SECURITY_ACCESS, 0x02]) + key.to_bytes(4, "big")


def req_tester_present(suppress: bool = False) -> bytes:
    return bytes([S.SID_TESTER_PRESENT, 0x80 if suppress else 0x00])


def response_nrc(response: bytes | None) -> int | None:
    """부정 응답이면 NRC, 아니면 None."""
    if response is None or len(response) < 3:
        return None
    if response[0] != SID_NEGATIVE_RESPONSE:
        return None
    return response[2]


def dtc_count(response: bytes | None) -> int:
    """0x19 0x01 응답의 DTC 개수 — 형식이 어긋나면 -1."""
    if response is None or len(response) < 6:
        return -1
    if response[0] != 0x59 or response[1] != 0x01:
        return -1
    return (response[4] << 8) | response[5]


# ── 가상 채널·테스터 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ChannelFault:
    """채널 결함 주입 — 지연·유실·연속 프레임 손실."""

    extra_final_delay_ms: float = 0.0
    drop_final: bool = False
    drop_pending: bool = False
    drop_cf_number: int = 0


@dataclass
class TesterOutcome:
    """요청 한 건의 결과 — 응답·타임아웃·측정값."""

    payload: bytes | None
    timeout: str | None
    elapsed_ms: float
    frames_rx: int
    pending_seen: bool
    fc_sent: int
    sequence_errors: int


def transact(
    server: UdsServer,
    payload: bytes,
    t_start: float,
    fault: ChannelFault | None = None,
) -> TesterOutcome:
    """요청을 보내고 응답(또는 P2/P2*/N_Cr 타임아웃)까지 시뮬레이션한다."""
    channel_fault = fault or ChannelFault()
    request_frames = isotp.encode_isotp(payload)
    if len(request_frames) != 1:
        raise ValueError("transact supports single-frame requests only")
    request_frame = request_frames[0]

    reasm = IsoTpReassembler()
    seq_counter = 0
    queue: list[tuple[float, int, str, bytes]] = []

    def push(t: float, kind: str, data: bytes = b"") -> None:
        nonlocal seq_counter
        seq_counter += 1
        heapq.heappush(queue, (t, seq_counter, kind, data))

    deadline = t_start + S.P2_MS
    deadline_kind = "P2"
    pending_seen = False
    frames_rx = 0
    fc_sent = 0
    seq_errors = 0
    final_payload: bytes | None = None
    completion_t = 0.0
    cf_frames: list[bytes] = []

    def on_event(t: float, kind: str, data: bytes) -> None:
        nonlocal deadline, deadline_kind, pending_seen, frames_rx
        nonlocal fc_sent, seq_errors, final_payload, completion_t, cf_frames
        if kind == "srv_rx_request":
            request = isotp.parse_frame(data)
            plan = server.handle(request.payload, t)
            if plan.pending is not None and not channel_fault.drop_pending:
                push(t + plan.pending_delay_ms, "srv_send_pending", plan.pending)
            if plan.final is not None and not channel_fault.drop_final:
                push(
                    t + plan.final_delay_ms + channel_fault.extra_final_delay_ms,
                    "srv_send_final",
                    plan.final,
                )
        elif kind == "srv_send_pending":
            push(t + FRAME_LATENCY_MS, "cli_rx", isotp.encode_isotp(data)[0])
        elif kind == "srv_send_final":
            frames = isotp.encode_isotp(data)
            if len(frames) == 1:
                push(t + FRAME_LATENCY_MS, "cli_rx", frames[0])
            else:
                cf_frames = frames[1:]
                push(t + FRAME_LATENCY_MS, "cli_rx", frames[0])
        elif kind == "cli_rx":
            frames_rx += 1
            parsed = isotp.parse_frame(data)
            if parsed.kind == "SF":
                if parsed.payload == bytes(
                    [SID_NEGATIVE_RESPONSE, payload[0], S.NRC_RESPONSE_PENDING]
                ):
                    pending_seen = True
                    deadline = t + S.P2_STAR_MS
                    deadline_kind = "P2*"
                else:
                    final_payload = parsed.payload
                    completion_t = t
            elif parsed.kind == "FF":
                reasm.feed(data)
                deadline = t + S.N_CR_MS
                deadline_kind = "N_CR"
                push(t + FC_DELAY_MS, "cli_fc")
            elif parsed.kind == "CF":
                accepted = True
                message: bytes | None = None
                try:
                    message = reasm.feed(data)
                except IsotpSequenceError:
                    accepted = False
                    seq_errors += 1
                if message is not None:
                    final_payload = message
                    completion_t = t
                elif accepted:
                    deadline = t + S.N_CR_MS
                    deadline_kind = "N_CR"
        elif kind == "cli_fc":
            fc_sent += 1
            push(
                t + FRAME_LATENCY_MS,
                "srv_rx_fc",
                isotp.flow_control(isotp.FLOW_STATUS_CTS, 0, int(ST_MIN_MS)),
            )
        elif kind == "srv_rx_fc":
            for index, cf in enumerate(cf_frames):
                if channel_fault.drop_cf_number == index + 1:
                    continue
                push(t + index * ST_MIN_MS, "cli_rx", cf)

    push(t_start + FRAME_LATENCY_MS, "srv_rx_request", request_frame)
    while queue:
        event_t, _, kind, data = heapq.heappop(queue)
        if final_payload is not None or event_t > deadline:
            break
        on_event(event_t, kind, data)

    if final_payload is None:
        return TesterOutcome(
            payload=None,
            timeout=deadline_kind,
            elapsed_ms=deadline - t_start,
            frames_rx=frames_rx,
            pending_seen=pending_seen,
            fc_sent=fc_sent,
            sequence_errors=seq_errors,
        )
    return TesterOutcome(
        payload=final_payload,
        timeout=None,
        elapsed_ms=completion_t - t_start,
        frames_rx=frames_rx,
        pending_seen=pending_seen,
        fc_sent=fc_sent,
        sequence_errors=seq_errors,
    )


@dataclass
class TrialOutcome:
    """시나리오 시행 한 번의 판정."""

    detected: bool
    reason: str
    latency_ms: float | None
    detail: dict[str, Any]


# ── 시나리오별 시행 함수 ──────────────────────────────────────────────────────
def _enter_extended(server: UdsServer, t: float) -> tuple[float, bool]:
    """Extended 세션 진입 — (다음 시각, 성공 여부)."""
    out = transact(server, req_session(S.SESSION_EXTENDED), t)
    expected = bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    ok = out.timeout is None and out.payload == expected
    return t + out.elapsed_ms + INTER_REQUEST_GAP_MS, ok


def _trial_s3_timeout(seed: int, faults_on: bool) -> TrialOutcome:
    faults = S.ServerFaults(ignore_s3_timeout=True) if faults_on else S.ServerFaults()
    server = UdsServer(seed, faults)
    rng = SplitMix64(seed ^ 0x5353)
    t = 0.0
    t, _ = _enter_extended(server, t)
    out = transact(server, req_security_seed(), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    if out.payload is not None and out.payload[:2] == bytes([0x67, 0x01]):
        seed_value = int.from_bytes(out.payload[2:6], "big")
        out = transact(server, req_security_key(mock_key_from_seed(seed_value)), t)
        t_key = t
        t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    else:
        t_key = t
    deadline = t_key + FRAME_LATENCY_MS + S.S3_MS
    jitter = rng.uniform(S3_IDLE_JITTER_MIN_MS, S3_IDLE_JITTER_MAX_MS)
    probe_t = deadline + jitter
    out = transact(server, req_read_did(0xF1A0), probe_t)
    resp_t = probe_t + out.elapsed_ms
    nrc = response_nrc(out.payload)
    dev1 = nrc != S.NRC_SECURITY_ACCESS_DENIED
    probe2_ran = False
    if not dev1:
        probe2_ran = True
        out2 = transact(server, req_security_seed(), resp_t + INTER_REQUEST_GAP_MS)
        nrc2 = response_nrc(out2.payload)
        dev2 = nrc2 != S.NRC_SUBFUNCTION_NOT_IN_SESSION
    else:
        nrc2 = None
        dev2 = False

    def _probe_label(value: int | None) -> str:
        if value is not None:
            return f"0x{value:02X}"
        return "positive" if probe2_ran else "skipped"
    detected = dev1 or dev2
    latency = resp_t - deadline if dev1 else None
    return TrialOutcome(
        detected=detected,
        reason="s3_timeout_ignored" if detected else "",
        latency_ms=latency,
        detail={
            "did_probe_nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "seed_probe_nrc": _probe_label(nrc2),
        },
    )


def _trial_nrc_misclassify(seed: int, faults_on: bool) -> TrialOutcome:
    faults = S.ServerFaults(nrc_misclassify=True) if faults_on else S.ServerFaults()
    server = UdsServer(seed, faults)
    t = 0.0
    checked = 0
    for probe_name, payload, expected_nrc in DEFAULT_NRC_PROBES:
        out = transact(server, payload, t)
        resp_t = t + out.elapsed_ms
        t = resp_t + INTER_REQUEST_GAP_MS
        checked += 1
        got = response_nrc(out.payload)
        if got != expected_nrc:
            return TrialOutcome(
                detected=True,
                reason="nrc_mismatch",
                latency_ms=resp_t,
                detail={
                    "probe": probe_name,
                    "expected_nrc": f"0x{expected_nrc:02X}",
                    "actual_nrc": f"0x{got:02X}" if got is not None else "none",
                    "probes_checked": checked,
                },
            )
    t, _ = _enter_extended(server, t)
    for probe_name, payload, expected_nrc in EXTENDED_NRC_PROBES:
        out = transact(server, payload, t)
        resp_t = t + out.elapsed_ms
        t = resp_t + INTER_REQUEST_GAP_MS
        checked += 1
        got = response_nrc(out.payload)
        if got != expected_nrc:
            return TrialOutcome(
                detected=True,
                reason="nrc_mismatch",
                latency_ms=resp_t,
                detail={
                    "probe": probe_name,
                    "expected_nrc": f"0x{expected_nrc:02X}",
                    "actual_nrc": f"0x{got:02X}" if got is not None else "none",
                    "probes_checked": checked,
                },
            )
    return TrialOutcome(
        detected=False,
        reason="",
        latency_ms=None,
        detail={"probe": "all", "probes_checked": checked},
    )


def _trial_protected_did(seed: int, faults_on: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(skip_security_check=True) if faults_on else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    out = transact(server, req_read_did(0xF1A0), 0.0)
    nrc = response_nrc(out.payload)
    detected = nrc != S.NRC_SECURITY_ACCESS_DENIED
    return TrialOutcome(
        detected=detected,
        reason="protected_did_served" if detected else "",
        latency_ms=out.elapsed_ms if detected else None,
        detail={
            "nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "frames_rx": out.frames_rx,
        },
    )


def _trial_security_lockout(seed: int, faults_on: bool) -> TrialOutcome:
    faults = S.ServerFaults(no_lockout=True) if faults_on else S.ServerFaults()
    server = UdsServer(seed, faults)
    rng = SplitMix64(seed ^ 0x4C4F)
    t = 0.0
    t, _ = _enter_extended(server, t)
    last_wrong_key_resp_t = 0.0
    for _attempt in range(S.SECURITY_FAIL_ATTEMPTS):
        out = transact(server, req_security_seed(), t)
        t += out.elapsed_ms + INTER_REQUEST_GAP_MS
        if out.payload is None or out.payload[:2] != bytes([0x67, 0x01]):
            return TrialOutcome(
                detected=False,
                reason="",
                latency_ms=None,
                detail={"stage": "seed", "nrc": response_nrc(out.payload)},
            )
        seed_value = int.from_bytes(out.payload[2:6], "big")
        wrong_key = mock_key_from_seed(seed_value) ^ (1 + (rng.next_u64() % 7))
        out = transact(server, req_security_key(wrong_key), t)
        last_wrong_key_resp_t = t + out.elapsed_ms
        t = last_wrong_key_resp_t + INTER_REQUEST_GAP_MS
    probe_t = t
    out = transact(server, req_security_seed(), probe_t)
    resp_t = probe_t + out.elapsed_ms
    nrc = response_nrc(out.payload)
    detected = nrc != S.NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED
    return TrialOutcome(
        detected=detected,
        reason="lockout_absent" if detected else "",
        latency_ms=(resp_t - last_wrong_key_resp_t) if detected else None,
        detail={
            "probe_nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "lock_events": server.security_lock_events,
        },
    )


def _trial_dtc_chatter(seed: int, faults_on: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(confirm_on_chatter=True) if faults_on else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    base = t
    for _cycle in range(CHATTER_CYCLES):
        for failed in (True, True, False):
            server.sample_dtc(0, failed, t)
            t += DTC_SAMPLE_PERIOD_MS
    out = transact(server, req_dtc_count(S.DTC_CONFIRMED), t)
    resp_t = t + out.elapsed_ms
    count = dtc_count(out.payload)
    detected = count > 0
    return TrialOutcome(
        detected=detected,
        reason="confirmed_on_chatter" if detected else "",
        latency_ms=(resp_t - base) if detected else None,
        detail={
            "confirmed_count": count,
            "samples": CHATTER_CYCLES * 3,
            "confirms_after_samples": server.dtcs[0].confirmed_at_sample,
        },
    )


def _trial_dtc_confirm(seed: int, faults_on: bool, offset: int) -> TrialOutcome:
    faults = S.ServerFaults(confirm_offset=offset) if faults_on else S.ServerFaults()
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    base = t
    first_confirmed: int | None = None
    latency: float | None = None
    reason = ""
    stopped_at = 0
    for sample in range(1, 9):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
        if sample in (5, 6, 7, 8):
            out = transact(server, req_dtc_count(S.DTC_CONFIRMED), t)
            resp_t = t + out.elapsed_ms
            t = resp_t + INTER_REQUEST_GAP_MS
            count = dtc_count(out.payload)
            if count > 0 and first_confirmed is None:
                first_confirmed = sample
            if sample < 6 and count > 0 and not reason:
                reason = "confirmed_early"
                latency = resp_t - base
                stopped_at = sample
                break
            if sample == 6 and count == 0 and not reason:
                reason = "confirmed_late"
                latency = resp_t - base
                stopped_at = sample
                break
            if sample == 6 and count > 0:
                stopped_at = sample
                break
    return TrialOutcome(
        detected=bool(reason),
        reason=reason,
        latency_ms=latency,
        detail={
            "first_confirmed_sample": first_confirmed,
            "confirmed_at_sample": server.dtcs[0].confirmed_at_sample,
            "stopped_at_sample": stopped_at,
        },
    )


def _trial_dtc_heal(seed: int, faults_on: bool, heal_stuck: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(heal_stuck=True)
        if faults_on and heal_stuck
        else S.ServerFaults(heal_early=True)
        if faults_on
        else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    base = t
    for _ in range(S.CONFIRM_THRESHOLD):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
    failed_counts: list[int] = []
    latency: float | None = None
    reason = ""
    for pass_index in range(1, S.HEAL_THRESHOLD + 1):
        server.sample_dtc(0, False, t)
        t += DTC_SAMPLE_PERIOD_MS
        out = transact(server, req_dtc_count(S.DTC_TEST_FAILED), t)
        resp_t = t + out.elapsed_ms
        t = resp_t + INTER_REQUEST_GAP_MS
        count = dtc_count(out.payload)
        failed_counts.append(count)
        if pass_index < S.HEAL_THRESHOLD and count == 0 and not reason:
            reason = "healed_early"
            latency = resp_t - base
            break
        if pass_index == S.HEAL_THRESHOLD and count > 0 and not reason:
            reason = "heal_stuck"
            latency = resp_t - base
    return TrialOutcome(
        detected=bool(reason),
        reason=reason,
        latency_ms=latency,
        detail={
            "failed_counts_after_passes": failed_counts,
            "healed_at_sample": server.dtcs[0].healed_at_sample,
        },
    )


def _trial_dtc_clear_while_driving(seed: int, faults_on: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(clear_ignores_conditions=True)
        if faults_on
        else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    for _ in range(S.CONFIRM_THRESHOLD):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
    for _ in range(S.HEAL_THRESHOLD):
        server.sample_dtc(0, False, t)
        t += DTC_SAMPLE_PERIOD_MS
    server.vehicle_speed_kph = 30.0
    out = transact(server, req_clear_dtc(), t)
    nrc = response_nrc(out.payload)
    if nrc == S.NRC_CONDITIONS_NOT_CORRECT:
        remaining = server.dtcs[0].status & S.DTC_CONFIRMED
        detected = not remaining
    else:
        detected = True
    return TrialOutcome(
        detected=detected,
        reason="clear_while_driving_allowed" if detected else "",
        latency_ms=out.elapsed_ms if detected else None,
        detail={
            "clear_nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "clear_count": server.clear_count,
        },
    )


def _trial_dtc_clear_active_fault(seed: int, faults_on: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(clear_ignores_conditions=True)
        if faults_on
        else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    for _ in range(S.CONFIRM_THRESHOLD):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
    out = transact(server, req_clear_dtc(), t)
    nrc = response_nrc(out.payload)
    if nrc == S.NRC_CONDITIONS_NOT_CORRECT:
        detected = not (server.dtcs[0].status & S.DTC_TEST_FAILED)
    else:
        detected = True
    return TrialOutcome(
        detected=detected,
        reason="clear_active_fault_allowed" if detected else "",
        latency_ms=out.elapsed_ms if detected else None,
        detail={
            "clear_nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "clear_count": server.clear_count,
        },
    )


def _trial_dtc_clear_healed_refused(seed: int, faults_on: bool) -> TrialOutcome:
    faults = (
        S.ServerFaults(clear_refuses_valid=True)
        if faults_on
        else S.ServerFaults()
    )
    server = UdsServer(seed, faults)
    t = 0.0
    t, _ = _enter_extended(server, t)
    for _ in range(S.CONFIRM_THRESHOLD):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
    for _ in range(S.HEAL_THRESHOLD):
        server.sample_dtc(0, False, t)
        t += DTC_SAMPLE_PERIOD_MS
    out = transact(server, req_clear_dtc(), t)
    nrc = response_nrc(out.payload)
    positive = out.payload == bytes([0x54])
    cleared = server.dtcs[0].status == 0
    detected = not (positive and cleared)
    return TrialOutcome(
        detected=detected,
        reason="clear_refused_when_valid" if detected else "",
        latency_ms=out.elapsed_ms if detected else None,
        detail={
            "clear_nrc": f"0x{nrc:02X}" if nrc is not None else "positive",
            "clear_count": server.clear_count,
        },
    )


def _trial_timing(seed: int, faults_on: bool, key: str) -> TrialOutcome:
    rng = SplitMix64(seed ^ 0x5449)
    server = UdsServer(seed)
    t = 0.0
    expected_timeout: str
    expected_reason: str
    if key == "p2_response_delay":
        channel = (
            ChannelFault(extra_final_delay_ms=rng.uniform(60.0, 100.0))
            if faults_on
            else None
        )
        out = transact(server, req_read_did(0xF187), t, channel)
        expected_timeout, expected_reason = "P2", "p2_timeout"
    elif key == "p2_pending_missing":
        t, _ = _enter_extended(server, t)
        channel = ChannelFault(drop_pending=True) if faults_on else None
        out = transact(server, req_read_dtc(0xFF), t, channel)
        expected_timeout, expected_reason = "P2", "p2_timeout"
    elif key == "p2star_timeout":
        t, _ = _enter_extended(server, t)
        channel = (
            ChannelFault(extra_final_delay_ms=rng.uniform(5100.0, 5300.0))
            if faults_on
            else None
        )
        out = transact(server, req_read_dtc(0xFF), t, channel)
        expected_timeout, expected_reason = "P2*", "p2star_timeout"
    elif key == "isotp_cf_loss":
        channel = ChannelFault(drop_cf_number=2) if faults_on else None
        out = transact(server, req_read_did(0xF190), t, channel)
        expected_timeout, expected_reason = "N_CR", "isotp_ncr_timeout"
    else:  # response_lost
        channel = ChannelFault(drop_final=True) if faults_on else None
        out = transact(server, req_read_did(0xF187), t, channel)
        expected_timeout, expected_reason = "P2", "p2_timeout"
    detected = out.timeout == expected_timeout
    response_ok = out.payload is not None and out.timeout is None
    return TrialOutcome(
        detected=detected,
        reason=expected_reason if detected else "",
        latency_ms=out.elapsed_ms if detected else None,
        detail={
            "timeout": out.timeout if out.timeout is not None else "none",
            "frames_rx": out.frames_rx,
            "pending_seen": out.pending_seen,
            "response_ok": response_ok,
        },
    )


def run_trial(key: str, seed: int, faults_on: bool) -> TrialOutcome:
    """시나리오 키 하나를 시행한다(faults_on=False 면 정상 대조)."""
    if key == "s3_timeout_bypass":
        return _trial_s3_timeout(seed, faults_on)
    if key == "nrc_misclassify":
        return _trial_nrc_misclassify(seed, faults_on)
    if key == "protected_did_bypass":
        return _trial_protected_did(seed, faults_on)
    if key == "security_lockout_missing":
        return _trial_security_lockout(seed, faults_on)
    if key == "dtc_debounce_chatter":
        return _trial_dtc_chatter(seed, faults_on)
    if key == "dtc_confirm_early":
        return _trial_dtc_confirm(seed, faults_on, offset=-1)
    if key == "dtc_confirm_late":
        return _trial_dtc_confirm(seed, faults_on, offset=1)
    if key == "dtc_heal_stuck":
        return _trial_dtc_heal(seed, faults_on, heal_stuck=True)
    if key == "dtc_heal_early":
        return _trial_dtc_heal(seed, faults_on, heal_stuck=False)
    if key == "dtc_clear_while_driving":
        return _trial_dtc_clear_while_driving(seed, faults_on)
    if key == "dtc_clear_active_fault":
        return _trial_dtc_clear_active_fault(seed, faults_on)
    if key == "dtc_clear_healed_refused":
        return _trial_dtc_clear_healed_refused(seed, faults_on)
    return _trial_timing(seed, faults_on, key)


# ── 정상 대조 시퀀스 ──────────────────────────────────────────────────────────
NORMAL_STEP_COUNT = 12


def _normal_diagnostic_trial(seed: int) -> tuple[bool, dict[str, Any]]:
    """정상 진단 시퀀스 12요청 — (이상 여부, 관측값)."""
    server = UdsServer(seed)
    t = 0.0
    anomaly = False
    timings: dict[str, float] = {}
    pending_steps = 0
    multiframe_steps = 0
    timeouts = 0
    seed_value = 0

    def step(
        label: str,
        payload: bytes,
        expected: bytes | None,
        *,
        slow: bool = False,
        nrc: int | None = None,
    ) -> TesterOutcome:
        nonlocal t, anomaly, pending_steps, multiframe_steps, timeouts
        out = transact(server, payload, t)
        timings[label] = round(out.elapsed_ms, 3)
        t += out.elapsed_ms + INTER_REQUEST_GAP_MS
        if out.timeout is not None:
            timeouts += 1
            anomaly = True
        elif nrc is not None:
            if response_nrc(out.payload) != nrc:
                anomaly = True
        elif expected is not None and out.payload != expected:
            anomaly = True
        if slow:
            if not out.pending_seen:
                anomaly = True
            if out.elapsed_ms > S.P2_STAR_MS:
                anomaly = True
        elif out.elapsed_ms > S.P2_MS:
            anomaly = True
        if out.pending_seen:
            pending_steps += 1
        if out.fc_sent > 0:
            multiframe_steps += 1
        return out

    step("read_protected_locked", req_read_did(0xF1A0), None, nrc=0x33)
    step(
        "enter_extended",
        req_session(S.SESSION_EXTENDED),
        bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4]),
    )
    step(
        "read_vin",
        req_read_did(0xF190),
        bytes([0x62, 0xF1, 0x90]) + PUBLIC_DIDS[0xF190],
    )
    step(
        "read_part",
        req_read_did(0xF187),
        bytes([0x62, 0xF1, 0x87]) + PUBLIC_DIDS[0xF187],
    )
    step("read_protected_locked_ext", req_read_did(0xF1A0), None, nrc=0x33)
    out = step("request_seed", req_security_seed(), None, slow=True)
    if out.payload is not None and out.payload[:2] == bytes([0x67, 0x01]):
        seed_value = int.from_bytes(out.payload[2:6], "big")
    else:
        anomaly = True
    step(
        "send_key",
        req_security_key(mock_key_from_seed(seed_value)),
        bytes([0x67, 0x02]),
    )
    step(
        "read_protected_unlocked",
        req_read_did(0xF1A0),
        bytes([0x62, 0xF1, 0xA0]) + S.PROTECTED_DIDS[0xF1A0],
    )
    step("read_dtc_all", req_read_dtc(0xFF), bytes([0x59, 0x02, 0xFF]), slow=True)
    step("tester_present", req_tester_present(), bytes([0x7E, 0x00]))
    step("back_to_default", req_session(S.SESSION_DEFAULT), bytes([0x50, 0x01]))
    step("clear_in_default", req_clear_dtc(), None, nrc=0x7F)
    detail = {
        "timings": timings,
        "pending_steps": pending_steps,
        "multiframe_steps": multiframe_steps,
        "timeouts": timeouts,
    }
    return anomaly, detail


def _normal_dtc_trial(seed: int) -> tuple[bool, dict[str, Any]]:
    """정상 DTC 수명주기 — 실패 6 → 확인 → 정상 3 → 소거."""
    server = UdsServer(seed)
    t = 0.0
    anomaly = False
    t, ok = _enter_extended(server, t)
    anomaly = anomaly or not ok
    for _ in range(S.CONFIRM_THRESHOLD):
        server.sample_dtc(0, True, t)
        t += DTC_SAMPLE_PERIOD_MS
    out = transact(server, req_dtc_count(S.DTC_TEST_FAILED), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    failed_after_confirm = dtc_count(out.payload)
    out = transact(server, req_read_dtc(S.DTC_CONFIRMED), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    status_after_confirm = (
        out.payload[-1]
        if out.payload is not None and len(out.payload) >= 7
        else None
    )
    for _ in range(S.HEAL_THRESHOLD):
        server.sample_dtc(0, False, t)
        t += DTC_SAMPLE_PERIOD_MS
    out = transact(server, req_dtc_count(S.DTC_TEST_FAILED), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    failed_after_heal = dtc_count(out.payload)
    out = transact(server, req_read_dtc(S.DTC_CONFIRMED), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    status_after_heal = (
        out.payload[-1]
        if out.payload is not None and len(out.payload) >= 7
        else None
    )
    failed_at_sample = server.dtcs[0].failed_at_sample
    confirmed_at_sample = server.dtcs[0].confirmed_at_sample
    healed_at_sample = server.dtcs[0].healed_at_sample
    out = transact(server, req_clear_dtc(), t)
    t += out.elapsed_ms + INTER_REQUEST_GAP_MS
    clear_ok = out.payload == bytes([0x54])
    out = transact(server, req_dtc_count(0xFF), t)
    cleared_records = dtc_count(out.payload)
    if failed_after_confirm != 1:
        anomaly = True
    if status_after_confirm != 0xAF:
        anomaly = True
    if failed_after_heal != 0:
        anomaly = True
    if status_after_heal != 0x28:
        anomaly = True
    if not clear_ok or cleared_records != 0:
        anomaly = True
    detail = {
        "failed_after_confirm": failed_after_confirm,
        "status_after_confirm": (
            f"0x{status_after_confirm:02X}" if status_after_confirm is not None else "-"
        ),
        "failed_after_heal": failed_after_heal,
        "status_after_heal": (
            f"0x{status_after_heal:02X}" if status_after_heal is not None else "-"
        ),
        "clear_ok": clear_ok,
        "cleared_records": cleared_records,
        "failed_at_sample": failed_at_sample,
        "confirmed_at_sample": confirmed_at_sample,
        "healed_at_sample": healed_at_sample,
    }
    return anomaly, detail


# ── 통계 도우미 ──────────────────────────────────────────────────────────────
def percentile(values: Sequence[float], q: float) -> float:
    """선형 보간 분위수(0 ≤ q ≤ 1)."""
    if not values:
        raise ValueError("빈 목록의 분위수는 없다")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac


def _round(value: float, digits: int = 4) -> float:
    return round(value, digits)


def latency_stats(values: Sequence[float]) -> dict[str, float]:
    """지연 통계 — min · median · mean · p95 · max."""
    return {
        "min": _round(min(values), 3),
        "median": _round(percentile(values, 0.5), 3),
        "mean": _round(sum(values) / len(values), 3),
        "p95": _round(percentile(values, 0.95), 3),
        "max": _round(max(values), 3),
    }


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95 % 구간(백분율) — 0/n 에서도 상한을 준다."""
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (
        max(0.0, center - half) * 100.0,
        min(1.0, center + half) * 100.0,
    )


# ── 실험 전체 ────────────────────────────────────────────────────────────────
def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    anomalies = 0
    per_label: dict[str, list[float]] = {}
    pending_total = 0
    multiframe_total = 0
    timeouts_total = 0
    for trial in range(normal_trials):
        seed = base_seed + 700_000 + trial
        bad, detail = _normal_diagnostic_trial(seed)
        if bad:
            anomalies += 1
        pending_total += int(detail["pending_steps"])
        multiframe_total += int(detail["multiframe_steps"])
        timeouts_total += int(detail["timeouts"])
        timings: dict[str, float] = detail["timings"]
        for label, value in timings.items():
            per_label.setdefault(label, []).append(float(value))
    timing_block: dict[str, dict[str, float]] = {}
    fast_max = 0.0
    slow_max = 0.0
    slow_labels = {"request_seed", "read_dtc_all"}
    for label, values in per_label.items():
        timing_block[label] = latency_stats(values)
        if label in slow_labels:
            slow_max = max(slow_max, max(values))
        else:
            fast_max = max(fast_max, max(values))
    _, upper = wilson_interval(anomalies, normal_trials)
    return {
        "trials": normal_trials,
        "anomalies": anomalies,
        "false_positive_rate_pct": _round(100.0 * anomalies / normal_trials, 4),
        "wilson95_upper_pct": _round(upper, 4),
        "requests_per_trial": NORMAL_STEP_COUNT,
        "requests_total": normal_trials * NORMAL_STEP_COUNT,
        "timeouts": timeouts_total,
        "pending_seen": pending_total,
        "multiframe_responses": multiframe_total,
        "fast_max_ms": _round(fast_max, 3),
        "slow_max_ms": _round(slow_max, 3),
        "timing_ms": timing_block,
    }


def _normal_dtc_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    anomalies = 0
    first_detail: dict[str, Any] = {}
    for trial in range(normal_trials):
        seed = base_seed + 800_000 + trial
        bad, detail = _normal_dtc_trial(seed)
        if bad:
            anomalies += 1
        if trial == 0:
            first_detail = detail
    _, upper = wilson_interval(anomalies, normal_trials)
    return {
        "trials": normal_trials,
        "anomalies": anomalies,
        "false_positive_rate_pct": _round(100.0 * anomalies / normal_trials, 4),
        "wilson95_upper_pct": _round(upper, 4),
        "detail": first_detail,
    }


def _scenario_block(
    spec: ScenarioSpec, index: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    latencies: list[float] = []
    reasons: Counter[str] = Counter()
    control_reasons: Counter[str] = Counter()
    control_false_alarms = 0
    first_detail: dict[str, Any] = {}
    control_detail: dict[str, Any] = {}
    base = base_seed + (index + 1) * 1_000_000
    for trial in range(fault_trials):
        seed = base + trial
        outcome = run_trial(spec.key, seed, faults_on=True)
        if trial == 0:
            first_detail = outcome.detail
        if outcome.detected:
            reasons[outcome.reason or "detected"] += 1
            if outcome.latency_ms is not None:
                latencies.append(outcome.latency_ms)
        control = run_trial(spec.key, seed + 500_000, faults_on=False)
        if trial == 0:
            control_detail = control.detail
        if control.detected:
            control_false_alarms += 1
            control_reasons[control.reason or "detected"] += 1
    detected = sum(reasons.values())
    _, upper = wilson_interval(control_false_alarms, fault_trials)
    return {
        "key": spec.key,
        "title": spec.title,
        "fault_kind": spec.fault_kind,
        "fault_description": spec.fault_description,
        "expected_reason": spec.expected_reason,
        "detail_text": spec.detail,
        "latency_window_ms": list(spec.latency_window_ms),
        "trials": fault_trials,
        "detected": detected,
        "missed": fault_trials - detected,
        "detection_rate_pct": _round(100.0 * detected / fault_trials, 4),
        "latency_ms": latency_stats(latencies) if latencies else None,
        "reason_counts": dict(sorted(reasons.items())),
        "control_trials": fault_trials,
        "control_false_alarms": control_false_alarms,
        "control_false_positive_rate_pct": _round(
            100.0 * control_false_alarms / fault_trials, 4
        ),
        "control_wilson95_upper_pct": _round(upper, 4),
        "control_reason_counts": dict(sorted(control_reasons.items())),
        "detail": first_detail,
        "control_detail": control_detail,
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 대조와 결함 시나리오 17종을 모두 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    normal_dtc = _normal_dtc_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(
            spec, index, fault_trials, base_seed
        )
    elapsed = time.perf_counter() - started
    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    total_detected = sum(int(scn["detected"]) for scn in scenarios.values())
    total_control = sum(int(scn["control_false_alarms"]) for scn in scenarios.values())
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/uds_diagnostics",
        "title": "차량 SW QA #2: 가상 UDS 진단 세션·DTC 디바운싱·NRC 결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": {
            "base_seed": base_seed,
            "normal_trials": normal_trials,
            "fault_trials": fault_trials,
            "p2_ms": S.P2_MS,
            "p2_star_ms": S.P2_STAR_MS,
            "s3_ms": S.S3_MS,
            "n_cr_ms": S.N_CR_MS,
            "security_lockout_ms": S.SECURITY_LOCKOUT_MS,
            "security_fail_attempts": S.SECURITY_FAIL_ATTEMPTS,
            "debounce": {
                "fail_threshold": S.FAIL_THRESHOLD,
                "confirm_threshold": S.CONFIRM_THRESHOLD,
                "heal_threshold": S.HEAL_THRESHOLD,
            },
            "sample_period_ms": DTC_SAMPLE_PERIOD_MS,
            "inter_request_gap_ms": INTER_REQUEST_GAP_MS,
            "frame_latency_ms": FRAME_LATENCY_MS,
            "fc_delay_ms": FC_DELAY_MS,
            "st_min_ms": ST_MIN_MS,
            "channel": {
                "request_id": f"0x{REQUEST_ID:03X}",
                "response_id": f"0x{RESPONSE_ID:03X}",
                "frame_bytes": isotp.CAN_FRAME_BYTES,
                "sf_max_payload": isotp.SF_MAX_PAYLOAD,
                "ff_max_payload": isotp.FF_MAX_PAYLOAD,
                "padding": f"0x{isotp.PAD_BYTE:02X}",
            },
            "seed_key_mock": {
                "rotate_bits": S.SEED_KEY_ROTATE_BITS,
                "xor": f"0x{S.SEED_KEY_XOR:08X}",
                "oem_algorithm": False,
            },
            "chatter_cycles": CHATTER_CYCLES,
            "dtc_catalog": [
                {"code": f"0x{d.code:06X}", "key": d.key, "title": d.title}
                for d in S.DTC_SPECS
            ],
            "did_catalog": {
                "public": [f"0x{k:04X}" for k in sorted(S.PUBLIC_DIDS)],
                "protected": [f"0x{k:04X}" for k in sorted(S.PROTECTED_DIDS)],
            },
        },
        "normal": normal,
        "normal_dtc": normal_dtc,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": len(SCENARIOS) * fault_trials,
            "detected": total_detected,
            "control_trials": len(SCENARIOS) * fault_trials,
            "control_false_alarms": total_control,
            "normal_trials": normal_trials,
            "normal_anomalies": int(normal["anomalies"]),
            "normal_dtc_trials": normal_trials,
            "normal_dtc_anomalies": int(normal_dtc["anomalies"]),
        },
        "runtime_sec": _round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 UDS 진단 결함 주입 실험")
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
        f"normal: 이상 {normal['anomalies']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) 요청 {normal['requests_total']:,} "
        f"pending {normal['pending_seen']} multiframe {normal['multiframe_responses']}"
    )
    normal_dtc = payload["normal_dtc"]
    print(
        f"normal_dtc: 이상 {normal_dtc['anomalies']}/{normal_dtc['trials']} "
        f"({normal_dtc['false_positive_rate_pct']} %)"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음"
        )
        print(
            f"{key:26s} 검출 {scn['detected']}/{scn['trials']} "
            f"지연 {lat_text} 대조 오탐 {scn['control_false_alarms']}"
        )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
