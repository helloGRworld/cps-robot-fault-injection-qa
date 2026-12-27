"""차량 SW QA #24 — UDS S3 세션 타임아웃 · TesterPresent 시뮬레이션.

가상 UDS 서버 2대(기준·결함)를 16구간 82스텝(100 ms 격자, 62,000 ms)으로
락스텝 대조한다. 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 × 200회,
의도된 한계 1종 × 200회, 같은 시드 정상 대조 200회/종을 측정한다.
개인 학습·합성 가상 시뮬레이션이며 실제 차량·ECU·UDS 스택이 아니다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.s3_testerpresent import s3_model as MD
from experiments.vehicle_sw.s3_testerpresent.s3_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    COMM_DISABLE_RX_TX,
    COMM_NORMAL,
    COMM_ORDER,
    DEFAULT_TRIALS,
    DID_ACTIVE_SESSION,
    DID_ORDER,
    DID_SESSION_SETTING,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FOREIGN_ADDRESS,
    LIMITATION_KEY,
    NRC_INVALID_KEY,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_SECURITY_ACCESS_DENIED,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SERVICE_NOT_SUPPORTED_IN_SESSION,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    RECOGNIZED_SIDS,
    RESP_IDLE,
    RESP_IGNORED,
    RESP_SUPPRESSED,
    RESPONSE_KINDS,
    RX_ADDRESS,
    S3_TIMEOUT_MS,
    S3_TIMEOUT_SHORT_MS,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    SESSION_EXTENDED,
    SESSION_ORDER,
    SESSION_PROGRAMMING,
    STEP_MS,
    TITLE,
    TP_SUB_POSITIVE,
    TP_SUB_SUPPRESS,
    ControlMonitor,
    Request,
    ServerState,
    access_seed,
    did_value_for,
    expected_key,
    response_kind,
    seed_for,
    wilson_interval_pct,
    wilson_upper_pct,
)

EXPERIMENT = "vehicle_sw/s3_testerpresent"
END_MS = 62000
TRACE_SCENARIO = "tester_present_not_refreshing"
TRACE_TRIAL = 0

# ── 16구간 타임라인 (100 ms 격자 · 스텝 사이 빈칸은 무요청 대기) ────────────


@dataclass(frozen=True)
class Action:
    code: str
    param: int = 0
    ctx: str = "normal"


@dataclass(frozen=True)
class Step:
    t_ms: int
    phase: str
    action: Action


@dataclass(frozen=True)
class Schedule:
    steps: tuple[Step, ...]
    end_ms: int
    phase_order: tuple[str, ...]


def _phase_plan() -> tuple[tuple[str, tuple[tuple[int, Action], ...]], ...]:
    """16구간 타임라인 — (시각 ms, 동작) 목록."""
    a = Action
    return (
        (
            "enter_extended",
            (
                (0, a("SES", SESSION_EXTENDED)),
                (100, a("READ", DID_ACTIVE_SESSION)),
                (200, a("TP", TP_SUB_POSITIVE)),
                (300, a("SEC_SEED")),
                (400, a("SEC_KEY", 0)),
                (500, a("COMM", COMM_DISABLE_RX_TX)),
                (600, a("WRITE_DID", 0)),
                (700, a("READ", DID_SESSION_SETTING)),
                (800, a("TP", TP_SUB_SUPPRESS)),
                (900, a("READ", DID_ACTIVE_SESSION)),
            ),
        ),
        (
            "timeout_revert",
            (
                (1000, a("TP", TP_SUB_POSITIVE)),
                (
                    6000,
                    a("IDLE", 0, "timeout_does_not_revert_session"),
                ),
                (6100, a("READ", DID_ACTIVE_SESSION)),
                (6200, a("ECU_RESET")),
            ),
        ),
        (
            "tp_refresh_cycle",
            (
                (6300, a("SES", SESSION_EXTENDED)),
                (
                    6400,
                    a("TP", TP_SUB_POSITIVE, "tester_present_not_refreshing"),
                ),
                (
                    11300,
                    a("IDLE", 0, "tester_present_not_refreshing"),
                ),
                (
                    11400,
                    a("IDLE", 0, "tester_present_not_refreshing"),
                ),
            ),
        ),
        (
            "suppress_response",
            (
                (11500, a("SES", SESSION_EXTENDED)),
                (
                    11600,
                    a("TP", TP_SUB_SUPPRESS, "suppress_bit_sends_response"),
                ),
                (11700, a("READ", DID_ACTIVE_SESSION)),
                (11800, a("ECU_RESET")),
            ),
        ),
        (
            "suppress_refresh_cycle",
            (
                (11900, a("SES", SESSION_EXTENDED)),
                (
                    12000,
                    a("TP", TP_SUB_SUPPRESS, "suppress_bit_not_refreshing"),
                ),
                (
                    16900,
                    a("IDLE", 0, "suppress_bit_not_refreshing"),
                ),
                (
                    17000,
                    a("IDLE", 0, "suppress_bit_not_refreshing"),
                ),
            ),
        ),
        (
            "invalid_tp_subfunction",
            (
                (17100, a("SES", SESSION_EXTENDED)),
                (
                    17200,
                    a("TP", 0x01, "invalid_tp_subfunction_accepted"),
                ),
                (17300, a("READ", DID_ACTIVE_SESSION)),
                (17400, a("ECU_RESET")),
            ),
        ),
        (
            "foreign_address_tp",
            (
                (17500, a("SES", SESSION_EXTENDED)),
                (
                    17600,
                    a("TP_FOREIGN", TP_SUB_POSITIVE,
                      "foreign_address_tp_refreshes"),
                ),
                (
                    22500,
                    a("IDLE", 0, "foreign_address_tp_refreshes"),
                ),
                (
                    22600,
                    a("IDLE", 0, "foreign_address_tp_refreshes"),
                ),
            ),
        ),
        (
            "unknown_service_id",
            (
                (22700, a("ECU_RESET")),
                (22800, a("SES", SESSION_EXTENDED)),
                (
                    22900,
                    a("BAD_SID", 0x99, "unknown_service_refreshes_s3"),
                ),
                (
                    27800,
                    a("IDLE", 0, "unknown_service_refreshes_s3"),
                ),
                (
                    27900,
                    a("IDLE", 0, "unknown_service_refreshes_s3"),
                ),
            ),
        ),
        (
            "nrc_then_idle",
            (
                (28000, a("ECU_RESET")),
                (28100, a("SES", SESSION_EXTENDED)),
                (
                    28200,
                    a("SEC_KEY", 1, "nrc_does_not_refresh_s3"),
                ),
                (
                    33100,
                    a("IDLE", 0, "nrc_does_not_refresh_s3"),
                ),
                (
                    33200,
                    a("IDLE", 0, "nrc_does_not_refresh_s3"),
                ),
            ),
        ),
        (
            "session_change_reset_s3",
            (
                (33300, a("ECU_RESET")),
                (33400, a("SES", SESSION_EXTENDED)),
                (33500, a("SEC_SEED")),
                (33600, a("SEC_KEY", 0)),
                (33700, a("TP", TP_SUB_POSITIVE)),
                (
                    33800,
                    a("SES", SESSION_PROGRAMMING,
                      "session_change_not_restarting_s3"),
                ),
                (
                    38700,
                    a("IDLE", 0, "session_change_not_restarting_s3"),
                ),
                (
                    38800,
                    a("IDLE", 0, "session_change_not_restarting_s3"),
                ),
            ),
        ),
        (
            "programming_without_security",
            (
                (38900, a("ECU_RESET")),
                (39000, a("SES", SESSION_EXTENDED)),
                (
                    39100,
                    a("SES", SESSION_PROGRAMMING,
                      "programming_without_security_allowed"),
                ),
                (39200, a("READ", DID_ACTIVE_SESSION)),
                (39300, a("ECU_RESET")),
            ),
        ),
        (
            "security_on_revert",
            (
                (39400, a("SES", SESSION_EXTENDED)),
                (39500, a("SEC_SEED")),
                (39600, a("SEC_KEY", 0)),
                (
                    44600,
                    a("IDLE", 0, "security_not_locked_on_timeout"),
                ),
                (44700, a("SES", SESSION_PROGRAMMING)),
                (44800, a("ECU_RESET")),
            ),
        ),
        (
            "comm_control_on_revert",
            (
                (44900, a("SES", SESSION_EXTENDED)),
                (45000, a("COMM", COMM_DISABLE_RX_TX)),
                (
                    50000,
                    a("IDLE", 0,
                      "comm_control_not_restored_on_timeout"),
                ),
                (50100, a("READ", DID_ACTIVE_SESSION)),
                (50200, a("ECU_RESET")),
            ),
        ),
        (
            "did_on_revert",
            (
                (50300, a("SES", SESSION_EXTENDED)),
                (50400, a("WRITE_DID", 1)),
                (
                    55400,
                    a("IDLE", 0,
                      "session_did_not_restored_on_timeout"),
                ),
                (55500, a("READ", DID_SESSION_SETTING)),
                (55600, a("ECU_RESET")),
            ),
        ),
        (
            "short_timeout_config",
            (
                (55700, a("SES", SESSION_EXTENDED)),
                (59700, a("IDLE", 0, "s3_timeout_short_config")),
                (60700, a("IDLE", 0, "s3_timeout_short_config")),
            ),
        ),
        (
            "timer_jitter_tail",
            (
                (60800, a("ECU_RESET")),
                (60900, a("SES", SESSION_EXTENDED)),
                (61000, a("TP", TP_SUB_POSITIVE)),
                (61100, a("READ", DID_ACTIVE_SESSION)),
                (61500, a("READ", DID_SESSION_SETTING)),
                (61600, a("ECU_RESET")),
            ),
        ),
    )


def build_schedule() -> Schedule:
    """16구간 82스텝(100 ms 격자, 62,000 ms) 결정론 타임라인."""
    plan = _phase_plan()
    steps: list[Step] = []
    phase_order: list[str] = []
    last_t = -1
    for phase, rows in plan:
        phase_order.append(phase)
        for t_ms, action in rows:
            if t_ms <= last_t:
                raise ValueError(f"non-increasing time {t_ms} in {phase}")
            last_t = t_ms
            steps.append(Step(t_ms, phase, action))
    return Schedule(tuple(steps), END_MS, tuple(phase_order))


_BASE_SCHEDULE = build_schedule()
ALL_PHASES: tuple[str, ...] = _BASE_SCHEDULE.phase_order

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_flow",
    "normal_session_lifecycle",
    "normal_state_restore",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(16구간)",
    "normal_session_lifecycle": "세션 진입·유지·만료 복귀(3구간)",
    "normal_state_restore": "보안·통신 제어·DID 상태 복귀(5구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_session_lifecycle": ALL_PHASES[:3],
    "normal_state_restore": ALL_PHASES[11:16],
}


# ── 시나리오 정의 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    label: str
    domain: str
    family: str
    switch: str
    fault_start_ms: int
    fault_end_ms: int
    description: str
    limitation: bool = False


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "timeout_does_not_revert_session",
        "S3 만료 복귀 누락",
        "S3",
        "s3",
        "timeout_does_not_revert_session",
        6000,
        6200,
        "6000 ms S3 만료 시 타이머만 정리하고 세션을 기본으로 되돌리지 않음",
    ),
    ScenarioSpec(
        "tester_present_not_refreshing",
        "TesterPresent 타이머 재시작 누락",
        "TP",
        "tp",
        "tester_present_not_refreshing",
        6400,
        11400,
        "6400 ms TesterPresent(0x3E 0x00) 가 S3 타이머를 재시작하지 않음",
    ),
    ScenarioSpec(
        "suppress_bit_sends_response",
        "억제 비트 응답 송출",
        "SUPP",
        "tp",
        "suppress_bit_sends_response",
        11600,
        11700,
        "11600 ms TesterPresent(0x3E 0x80) 억제 비트에도 정상 응답 송출",
    ),
    ScenarioSpec(
        "suppress_bit_not_refreshing",
        "억제 비트 타이머 재시작 누락",
        "SUPP",
        "tp",
        "suppress_bit_not_refreshing",
        12000,
        17000,
        "12000 ms TesterPresent(0x3E 0x80) 가 S3 타이머를 재시작하지 않음",
    ),
    ScenarioSpec(
        "invalid_tp_subfunction_accepted",
        "잘못된 TesterPresent 하위 기능 수용",
        "TP",
        "tp",
        "invalid_tp_subfunction_accepted",
        17200,
        17300,
        "17200 ms TesterPresent(0x3E 0x01) 를 NRC 0x12 대신 수용",
    ),
    ScenarioSpec(
        "foreign_address_tp_refreshes",
        "외부 주소 TesterPresent 로 연장",
        "ADDR",
        "addr",
        "foreign_address_tp_refreshes",
        17600,
        22600,
        "17600 ms 다른 주소(0x7E8) 의 TesterPresent 가 S3 를 재시작",
    ),
    ScenarioSpec(
        "unknown_service_refreshes_s3",
        "미지 서비스 ID 가 타이머 연장",
        "S3",
        "s3",
        "unknown_service_refreshes_s3",
        22900,
        27900,
        "22900 ms 미지 서비스 0x99(NRC 0x11) 가 S3 타이머를 재시작",
    ),
    ScenarioSpec(
        "nrc_does_not_refresh_s3",
        "부정 응답이 타이머 재시작 누락",
        "S3",
        "s3",
        "nrc_does_not_refresh_s3",
        28200,
        33200,
        "28200 ms NRC 0x35 응답을 받은 요청이 S3 타이머를 재시작하지 않음",
    ),
    ScenarioSpec(
        "session_change_not_restarting_s3",
        "세션 전환이 타이머 재시작 누락",
        "SESSION",
        "session",
        "session_change_not_restarting_s3",
        33800,
        38800,
        "33800 ms 확장에서 프로그래밍 세션 전환이 S3 를 재시작하지 않음",
    ),
    ScenarioSpec(
        "programming_without_security_allowed",
        "보안 해제 없이 프로그래밍 진입",
        "SESSION",
        "session",
        "programming_without_security_allowed",
        39100,
        39300,
        "39100 ms 보안 잠금 상태에서 0x10 0x02 를 NRC 0x33 대신 수용",
    ),
    ScenarioSpec(
        "security_not_locked_on_timeout",
        "S3 만료 후 보안 잠금 누락",
        "SEC",
        "restore",
        "security_not_locked_on_timeout",
        44600,
        44800,
        "44600 ms S3 만료 시 세션만 기본으로 되돌리고 보안 레벨을 유지",
    ),
    ScenarioSpec(
        "comm_control_not_restored_on_timeout",
        "S3 만료 후 통신 제어 복원 누락",
        "STATE",
        "restore",
        "comm_control_not_restored_on_timeout",
        50000,
        50200,
        "50000 ms S3 만료 시 통신 제어를 NORMAL 로 복원하지 않음",
    ),
    ScenarioSpec(
        "session_did_not_restored_on_timeout",
        "S3 만료 후 세션 DID 복원 누락",
        "STATE",
        "restore",
        "session_did_not_restored_on_timeout",
        55400,
        55600,
        "55400 ms S3 만료 시 세션 DID(F199) 를 기본값 0000 으로 되돌리지 않음",
    ),
    ScenarioSpec(
        "s3_timeout_short_config",
        "S3 타임아웃 4,000 ms 단축 설정",
        "CFG",
        "config",
        "s3_timeout_short_config",
        55700,
        59800,
        "55700 ms 에 시작한 S3 타이머가 4,000 ms 로 단축돼 먼저 만료",
    ),
    ScenarioSpec(
        LIMITATION_KEY,
        "타이머 지터 보정 관측 불가(한계)",
        "S3",
        "limitation",
        LIMITATION_KEY,
        0,
        62000,
        "전 구간 타이머 지터 보정 샘플 적재 — 관측 상태·응답 변화 없음",
        limitation=True,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {
    spec.key: spec for spec in SCENARIOS
}


# ── 요청 만들기 · 타임라인 실행 ──────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _make_request(action: Action, seed: int) -> Request:
    """타임라인 동작 1건 → 서버 요청(시드 의존 키·DID 값 포함)."""
    code = action.code
    if code == "IDLE":
        return Request(MD.REQ_IDLE)
    if code == "SES":
        return Request(MD.REQ_SESSION, sub=action.param)
    if code == "TP":
        return Request(MD.REQ_TP, sub=action.param)
    if code == "TP_FOREIGN":
        return Request(MD.REQ_TP_FOREIGN, address=FOREIGN_ADDRESS)
    if code == "READ":
        return Request(MD.REQ_READ, data=action.param)
    if code == "SEC_SEED":
        return Request(MD.REQ_SEC_SEED)
    if code == "SEC_KEY":
        key = expected_key(access_seed(seed))
        if action.param:
            key ^= 0x0001
        return Request(MD.REQ_SEC_KEY, data=key)
    if code == "COMM":
        return Request(MD.REQ_COMM, sub=action.param)
    if code == "WRITE_DID":
        value = did_value_for(seed, action.param)
        return Request(MD.REQ_WRITE_DID, data=value)
    if code == "ECU_RESET":
        return Request(MD.REQ_ECU_RESET)
    if code == "BAD_SID":
        return Request(MD.REQ_BAD_SID, data=action.param)
    raise ValueError(f"unknown action {code}")


def resp_code(resp: str) -> str:
    """히스토그램용 정규화 응답 코드 — 시드 의존 페이로드 바이트를 뺀다."""
    if resp in (RESP_IDLE, RESP_SUPPRESSED, RESP_IGNORED):
        return resp
    parts = resp.split(" ")
    if parts[0] == "7F":
        return resp
    if parts[0] == "67" and len(parts) >= 2 and parts[1] == "01":
        return "67 01"
    if parts[0] == "62" and len(parts) >= 4 and parts[2] == "99":
        return "62 F1 99"
    return resp


def _stats(values: Sequence[float | int]) -> dict[str, float] | None:
    if not values:
        return None
    clean = [float(v) for v in values]
    return {
        "min": min(clean),
        "median": float(statistics.median(clean)),
        "max": max(clean),
    }


def _merge_hist(target: dict[str, int], source: dict[str, int]) -> None:
    for key, value in source.items():
        target[key] = target.get(key, 0) + value


def _run_timeline(
    seed: int,
    faults: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """타임라인 1회 — 기준 서버와 결함 서버를 락스텝 대조한다."""
    sched = _BASE_SCHEDULE
    ref = ServerState()
    flt = ServerState()
    mon = ControlMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []
    seed_value = access_seed(seed)

    requests = 0
    positive_n = 0
    negative_n = 0
    suppressed_n = 0
    ignored_n = 0
    resets = 0
    session_changes = 0
    tester_present = 0
    out_of_window_fault_events = 0
    response_hist: dict[str, int] = {}

    def emit(t_ms: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t_ms, "kind": kind, "detail": detail})

    for step in sched.steps:
        if step.phase not in phase_set:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            phase_seen.append(step.phase)
            emit(step.t_ms, "phase", step.phase)

        action = step.action
        active_faults = EMPTY_FAULTS
        if has_faults and f_start <= step.t_ms < f_end:
            active_faults = faults
        if not active_faults and action.code == "ECU_RESET":
            flt.copy_from(ref)
        flt.faults = active_faults

        req = _make_request(action, seed)
        ref_resp = ref.process(req, step.t_ms, seed_value)
        flt_resp = flt.process(req, step.t_ms, seed_value)

        if action.code != "IDLE":
            requests += 1
            kind = response_kind(ref_resp)
            if kind == "POSITIVE":
                positive_n += 1
            elif kind == "NEGATIVE":
                negative_n += 1
            elif kind == RESP_SUPPRESSED:
                suppressed_n += 1
            elif kind == RESP_IGNORED:
                ignored_n += 1
            code = resp_code(ref_resp)
            response_hist[code] = response_hist.get(code, 0) + 1
        if action.code == "ECU_RESET":
            resets += 1
        if action.code == "SES" and response_kind(ref_resp) == "POSITIVE":
            session_changes += 1
        if action.code == "TP":
            tester_present += 1

        log_before = len(mon.fault_log)
        ref_view = ref.view()
        flt_view = flt.view()
        mon.checkpoint(
            step.t_ms,
            action.ctx,
            ref_view=ref_view,
            flt_view=flt_view,
            ref_resp=ref_resp,
            flt_resp=flt_resp,
            converged=ref_view == flt_view,
        )
        for when, reason in mon.fault_log[log_before:]:
            emit(when, "fault", reason)
            if has_faults and not (f_start <= when < f_end):
                out_of_window_fault_events += 1
        if collect_trace:
            emit(
                step.t_ms,
                "step",
                f"{action.code} -> ref={ref_resp} flt={flt_resp}",
            )

    first_event_t = (
        min(when for when, _ in mon.fault_log) if mon.fault_log else None
    )
    last_event_t = (
        max(when for when, _ in mon.fault_log) if mon.fault_log else None
    )
    recovered = True
    recovery_time_ms: int | None = None
    recovery_latency_ms: int | None = None
    if mon.fault_log:
        if mon.latched:
            recovered = False
        elif last_event_t is not None and mon.latched_cleared_t is not None:
            rt = max(last_event_t + ANOMALY_LATCH_MS, mon.latched_cleared_t)
            recovered = rt < sched.end_ms
            recovery_time_ms = rt if recovered else None
            recovery_latency_ms = (
                rt - last_event_t if recovered else None
            )
        else:
            recovered = False

    digest_payload = repr(
        (
            ref.state_key(),
            flt.state_key(),
            ref.revert_count,
            flt.revert_count,
            flt.jitter_samples,
            requests,
            len(mon.fault_log),
        )
    )
    state_digest = hashlib.sha256(
        digest_payload.encode("utf-8")
    ).hexdigest()[:16]

    return {
        "seed": seed,
        "seen_reasons": sorted(mon.fault_times),
        "reason_times": {
            k: mon.fault_times[k] for k in sorted(mon.fault_times)
        },
        "fault_counts": {
            k: mon.fault_counts[k] for k in sorted(mon.fault_counts)
        },
        "event_count": len(mon.fault_log),
        "first_event_time_ms": first_event_t,
        "last_event_time_ms": last_event_t,
        "recovered": recovered,
        "recovery_time_ms": recovery_time_ms,
        "recovery_latency_ms": recovery_latency_ms,
        "affected_domains": list(mon.active_domains()),
        "checkpoints": mon.checkpoints,
        "requests": requests,
        "positive": positive_n,
        "negative": negative_n,
        "suppressed": suppressed_n,
        "ignored": ignored_n,
        "response_hist": {
            k: response_hist[k] for k in sorted(response_hist)
        },
        "timeouts_ref": ref.revert_count,
        "timeouts_flt": flt.revert_count,
        "resets": resets,
        "session_changes": session_changes,
        "tester_present": tester_present,
        "jitter_samples_flt": flt.jitter_samples,
        "out_of_window_fault_events": out_of_window_fault_events,
        "state_converged_end": ref.view() == flt.view(),
        "state_digest_end": state_digest,
        "phases_run": list(phase_seen),
        "end_ms": sched.end_ms,
        "trace": trace,
    }


# ── 시나리오 · 정상 · 대조 ───────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    *,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    faults = frozenset({spec.switch}) if inject else EMPTY_FAULTS
    raw = _run_timeline(
        seed,
        faults=faults,
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=ALL_PHASES,
        collect_trace=collect_trace,
    )
    raw["fault_start_ms"] = spec.fault_start_ms
    raw["fault_end_ms"] = spec.fault_end_ms
    raw["injected"] = inject
    return raw


def run_trial(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    raw = _simulate(spec, seed, inject=True)
    raw["trial"] = trial
    return raw


def run_control(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    raw = _simulate(spec, seed, inject=False)
    raw["trial"] = trial
    return raw


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    raw = _run_timeline(
        seed,
        faults=EMPTY_FAULTS,
        f_start=0,
        f_end=0,
        phases=NORMAL_PHASES[family],
    )
    raw["family"] = family
    raw["seed"] = seed
    return raw


def _sum_metric(results: Sequence[dict[str, Any]], name: str) -> int:
    return sum(int(row[name]) for row in results)


def _sum_hist(
    results: Sequence[dict[str, Any]], name: str
) -> dict[str, int]:
    total: dict[str, int] = {}
    for row in results:
        hist: dict[str, int] = row[name]
        _merge_hist(total, hist)
    return {k: total[k] for k in sorted(total)}


def _summarize_normal(
    family: str, results: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    trials = len(results)
    false_alarms = sum(
        1 for r in results if int(r["event_count"]) > 0
    )
    per_trial = _stats([int(r["requests"]) for r in results])
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "requests_total": _sum_metric(results, "requests"),
        "positive_total": _sum_metric(results, "positive"),
        "negative_total": _sum_metric(results, "negative"),
        "suppressed_total": _sum_metric(results, "suppressed"),
        "ignored_total": _sum_metric(results, "ignored"),
        "timeouts_ref_total": _sum_metric(results, "timeouts_ref"),
        "timeouts_flt_total": _sum_metric(results, "timeouts_flt"),
        "resets_total": _sum_metric(results, "resets"),
        "session_changes_total": _sum_metric(
            results, "session_changes"
        ),
        "tester_present_total": _sum_metric(results, "tester_present"),
        "jitter_samples_flt_total": _sum_metric(
            results, "jitter_samples_flt"
        ),
        "checkpoints_total": _sum_metric(results, "checkpoints"),
        "response_hist_total": _sum_hist(results, "response_hist"),
        "requests_per_trial": per_trial,
        "event_count_total": _sum_metric(results, "event_count"),
        "phases": list(NORMAL_PHASES[family]),
    }


def run_normal_suite(
    normal_trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
) -> dict[str, Any]:
    families: dict[str, Any] = {}
    totals_rows: list[dict[str, Any]] = []
    for idx, family in enumerate(NORMAL_FAMILIES):
        results = [
            _simulate_normal(
                family, _normal_seed(base_seed, idx, trial)
            )
            for trial in range(normal_trials)
        ]
        summary = _summarize_normal(family, results)
        families[family] = summary
        totals_rows.append(summary)

    trials = sum(int(r["trials"]) for r in totals_rows)
    false_alarms = sum(int(r["false_alarms"]) for r in totals_rows)
    response_hist: dict[str, int] = {}
    for row in totals_rows:
        _merge_hist(response_hist, row["response_hist_total"])

    def total(name: str) -> int:
        return sum(int(row[name]) for row in totals_rows)

    return {
        "trials_per_family": normal_trials,
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": (
            round(100.0 * false_alarms / trials, 4) if trials else 0.0
        ),
        "wilson95_upper_pct": wilson_upper_pct(false_alarms, trials),
        "requests_total": total("requests_total"),
        "positive_total": total("positive_total"),
        "negative_total": total("negative_total"),
        "suppressed_total": total("suppressed_total"),
        "ignored_total": total("ignored_total"),
        "timeouts_ref_total": total("timeouts_ref_total"),
        "timeouts_flt_total": total("timeouts_flt_total"),
        "resets_total": total("resets_total"),
        "session_changes_total": total("session_changes_total"),
        "tester_present_total": total("tester_present_total"),
        "jitter_samples_flt_total": total("jitter_samples_flt_total"),
        "checkpoints_total": total("checkpoints_total"),
        "response_hist_total": {
            k: response_hist[k] for k in sorted(response_hist)
        },
        "event_count_total": total("event_count_total"),
        "families": families,
    }


def _expected_reasons(spec: ScenarioSpec) -> list[str]:
    if spec.limitation:
        return []
    return [spec.key]


def _expected_domains(spec: ScenarioSpec) -> list[str]:
    if spec.limitation:
        return []
    return [spec.domain]


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[dict[str, Any]],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    expected_reasons = _expected_reasons(spec)
    detected = 0
    isolated = 0
    recovered = 0
    extra_seen: set[str] = set()
    reason_totals: Counter[str] = Counter()
    first_times: list[int] = []
    last_times: list[int] = []
    recovery_times: list[int] = []
    recovery_latencies: list[int] = []
    event_counts: list[int] = []
    checkpoints_list: list[int] = []
    out_of_window = 0
    converged_end = 0

    for row in results:
        seen = list(row["seen_reasons"])
        for reason in seen:
            reason_totals[reason] += int(row["fault_counts"][reason])
        extras = sorted(set(seen) - set(expected_reasons))
        extra_seen.update(extras)
        has_event = int(row["event_count"]) > 0
        reason_hit = all(r in seen for r in expected_reasons)
        is_detected = has_event and reason_hit and not extras
        if is_detected:
            detected += 1
        if not extras:
            isolated += 1
        if row["recovered"]:
            recovered += 1
        if row["state_converged_end"]:
            converged_end += 1
        if int(row["out_of_window_fault_events"]) > 0:
            out_of_window += 1
        if row["first_event_time_ms"] is not None:
            first_times.append(int(row["first_event_time_ms"]))
        if row["last_event_time_ms"] is not None:
            last_times.append(int(row["last_event_time_ms"]))
        if row["recovery_time_ms"] is not None:
            recovery_times.append(int(row["recovery_time_ms"]))
        if row["recovery_latency_ms"] is not None:
            recovery_latencies.append(int(row["recovery_latency_ms"]))
        event_counts.append(int(row["event_count"]))
        checkpoints_list.append(int(row["checkpoints"]))

    control_trials = len(controls)
    control_false_alarms = sum(
        1
        for row in controls
        if int(row["event_count"]) > 0
        or not bool(row["state_converged_end"])
    )

    def total(name: str) -> int:
        return _sum_metric(results, name)

    first_stats = _stats(first_times)
    first_detection = (
        int(round(first_stats["median"])) if first_stats else None
    )
    last_stats = _stats(last_times)
    last_event = (
        int(round(last_stats["median"])) if last_stats else None
    )
    detection_latency = None
    if first_detection is not None and not spec.limitation:
        detection_latency = first_detection - spec.fault_start_ms

    affected_domains = sorted(
        {
            FAULT_DOMAINS[reason]
            for reason in reason_totals
            if reason in FAULT_DOMAINS
        }
    )
    return {
        "label": spec.label,
        "domain": spec.domain,
        "family": spec.family,
        "switch": spec.switch,
        "description": spec.description,
        "limitation": spec.limitation,
        "expected_reasons": expected_reasons,
        "expected_domains": _expected_domains(spec),
        "fault_start_ms": spec.fault_start_ms,
        "fault_end_ms": spec.fault_end_ms,
        "trials": trials,
        "detected": detected,
        "isolated": isolated,
        "recovered": recovered,
        "control_trials": control_trials,
        "control_false_alarms": control_false_alarms,
        "affected_domains": affected_domains,
        "extra_reasons": sorted(extra_seen),
        "fault_counts_total": {
            k: int(reason_totals[k]) for k in sorted(reason_totals)
        },
        "event_count_total": sum(event_counts),
        "event_count_per_trial": _stats(event_counts),
        "first_detection_time_ms": first_detection,
        "detection_latency_ms": detection_latency,
        "last_event_time_ms": last_event,
        "recovery_time_ms": _stats(recovery_times),
        "recovery_latency_ms": _stats(recovery_latencies),
        "blast_radius": len(affected_domains),
        "requests": total("requests"),
        "positive": total("positive"),
        "negative": total("negative"),
        "suppressed": total("suppressed"),
        "ignored": total("ignored"),
        "response_hist": _sum_hist(results, "response_hist"),
        "timeouts_ref": total("timeouts_ref"),
        "timeouts_flt": total("timeouts_flt"),
        "resets": total("resets"),
        "session_changes": total("session_changes"),
        "tester_present": total("tester_present"),
        "jitter_samples_flt": total("jitter_samples_flt"),
        "checkpoints_total": sum(checkpoints_list),
        "checkpoints_per_trial": _stats(checkpoints_list),
        "out_of_window_false_alarm_trials": out_of_window,
        "state_converged_end": converged_end == trials,
        "state_digest_end": results[0]["state_digest_end"],
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vector() -> dict[str, Any]:
    return {
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "s3_timeout_short_ms": S3_TIMEOUT_SHORT_MS,
        "step_ms": STEP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "sessions": list(SESSION_ORDER),
        "recognized_sids": [f"0x{sid:02X}" for sid in RECOGNIZED_SIDS],
        "comm_states": list(COMM_ORDER),
        "tp_positive_sub": f"0x{TP_SUB_POSITIVE:02X}",
        "tp_suppress_sub": f"0x{TP_SUB_SUPPRESS:02X}",
        "did_active_session": f"0x{DID_ACTIVE_SESSION:04X}",
        "did_session_setting": f"0x{DID_SESSION_SETTING:04X}",
        "dids": [f"0x{did:04X}" for did in DID_ORDER],
        "rx_address": f"0x{RX_ADDRESS:03X}",
        "foreign_address": f"0x{FOREIGN_ADDRESS:03X}",
        "nrcs": {
            "service_not_supported": f"0x{NRC_SERVICE_NOT_SUPPORTED:02X}",
            "subfunction_not_supported": (
                f"0x{NRC_SUBFUNCTION_NOT_SUPPORTED:02X}"
            ),
            "request_out_of_range": f"0x{NRC_REQUEST_OUT_OF_RANGE:02X}",
            "security_access_denied": (
                f"0x{NRC_SECURITY_ACCESS_DENIED:02X}"
            ),
            "invalid_key": f"0x{NRC_INVALID_KEY:02X}",
            "service_not_supported_in_session": (
                f"0x{NRC_SERVICE_NOT_SUPPORTED_IN_SESSION:02X}"
            ),
        },
        "response_kinds": list(RESPONSE_KINDS),
        "domains": list(DOMAIN_ORDER),
    }


def _seed_vector() -> dict[str, str]:
    sample_seed = seed_for(BASE_SEED, 0)
    sample_access = access_seed(sample_seed)
    return {
        "base_seed": str(BASE_SEED),
        "seed_for_0": f"{seed_for(BASE_SEED, 0):016X}",
        "seed_for_1": f"{seed_for(BASE_SEED, 1):016X}",
        "trial_seed_0_0": f"{_trial_seed(BASE_SEED, 0, 0):016X}",
        "access_seed_sample": f"{sample_access:04X}",
        "expected_key_sample": f"{expected_key(sample_access):04X}",
        "did_sample_0": f"{did_value_for(sample_seed, 0):04X}",
        "did_sample_1": f"{did_value_for(sample_seed, 1):04X}",
    }


def build_probe_vectors() -> list[dict[str, str]]:
    """고정 프로브 요청 → 응답(합성 서버 1대씩)."""
    rows: list[dict[str, str]] = []

    def add(name: str, req: str, resp: str) -> None:
        rows.append({"name": name, "req": req, "resp": resp})

    sample_seed = seed_for(BASE_SEED, 0)
    sv = access_seed(sample_seed)
    key = expected_key(sv)
    seed_hi = (sv >> 8) & 0xFF
    seed_lo = sv & 0xFF

    srv = ServerState()

    def ask(
        name: str,
        req: str,
        request: Request,
        t_ms: int = 0,
        server: ServerState | None = None,
    ) -> None:
        target = srv if server is None else server
        add(name, req, target.process(request, t_ms, sv))

    ask(
        "default_read_session",
        "0x22 F186 @default",
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION),
    )
    ask(
        "enter_extended",
        "0x10 0x03",
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED),
    )
    ask(
        "extended_read_session",
        "0x22 F186 @extended",
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION),
    )
    ask(
        "tp_positive",
        "0x3E 0x00",
        Request(MD.REQ_TP, sub=TP_SUB_POSITIVE),
    )
    ask(
        "tp_suppressed",
        "0x3E 0x80",
        Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS),
    )
    ask(
        "tp_invalid_sub",
        "0x3E 0x01",
        Request(MD.REQ_TP, sub=0x01),
    )
    ask(
        "tp_foreign_ignored",
        "0x3E 0x00 @0x7E8",
        Request(MD.REQ_TP_FOREIGN, address=FOREIGN_ADDRESS),
    )
    ask(
        "unknown_sid_rejected",
        "0x99",
        Request(MD.REQ_BAD_SID, data=0x99),
    )
    ask(
        "session_invalid_sub",
        "0x10 0x04",
        Request(MD.REQ_SESSION, sub=0x04),
    )
    ask(
        "programming_without_security",
        "0x10 0x02 @locked",
        Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING),
    )
    ask(
        "sec_seed_sample",
        "0x27 0x01",
        Request(MD.REQ_SEC_SEED),
    )
    ask(
        "sec_key_wrong",
        "0x27 0x02 key^1",
        Request(MD.REQ_SEC_KEY, data=key ^ 0x0001),
    )
    ask(
        "sec_key_ok",
        "0x27 0x02 key",
        Request(MD.REQ_SEC_KEY, data=key),
    )
    ask(
        "programming_with_key",
        "0x10 0x02 @unlocked",
        Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING),
    )
    ask(
        "write_did_in_programming",
        "0x2E F199 0x1234",
        Request(MD.REQ_WRITE_DID, data=0x1234),
    )
    ask(
        "back_to_extended",
        "0x10 0x03",
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED),
    )
    ask(
        "comm_disable",
        "0x28 0x03",
        Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX),
    )
    ask(
        "comm_invalid_sub",
        "0x28 0x09",
        Request(MD.REQ_COMM, sub=0x09),
    )
    ask(
        "write_did_extended",
        "0x2E F199 0x1234",
        Request(MD.REQ_WRITE_DID, data=0x1234),
    )
    ask(
        "read_did_setting",
        "0x22 F199",
        Request(MD.REQ_READ, data=DID_SESSION_SETTING),
    )
    ask(
        "read_unknown_did",
        "0x22 0x1234",
        Request(MD.REQ_READ, data=0x1234),
    )
    ask(
        "ecu_reset",
        "0x11 0x01",
        Request(MD.REQ_ECU_RESET),
    )
    ask(
        "after_reset_read_session",
        "0x22 F186 @after reset",
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION),
    )
    ask(
        "sec_seed_in_default",
        "0x27 0x01 @default",
        Request(MD.REQ_SEC_SEED),
    )
    ask(
        "comm_in_default",
        "0x28 0x00 @default",
        Request(MD.REQ_COMM, sub=COMM_NORMAL),
    )
    ask(
        "write_did_in_default",
        "0x2E F199 @default",
        Request(MD.REQ_WRITE_DID, data=0x1234),
    )

    add(
        "sec_seed_sample_hex",
        "0x27 0x01 seed bytes",
        f"{seed_hi:02X} {seed_lo:02X}",
    )

    t_notyet = ServerState()
    t_notyet.process(
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv
    )
    add(
        "timeout_not_yet_4900",
        "0x22 F186 @4900",
        t_notyet.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 4900, sv
        ),
    )
    t_expire = ServerState()
    t_expire.process(
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv
    )
    add(
        "timeout_at_5000_reverts",
        "0x22 F186 @5000",
        t_expire.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 5000, sv
        ),
    )
    t_keep = ServerState()
    t_keep.process(
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv
    )
    t_keep.process(Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 4900, sv)
    add(
        "keepalive_tp_alive_9800",
        "0x22 F186 @9800",
        t_keep.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 9800, sv
        ),
    )
    add(
        "keepalive_tp_timeout_14800",
        "0x22 F186 @14800",
        t_keep.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 14800, sv
        ),
    )
    t_supp = ServerState()
    t_supp.process(
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv
    )
    t_supp.process(Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS), 4900, sv)
    add(
        "suppressed_tp_alive_9800",
        "0x22 F186 @9800",
        t_supp.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 9800, sv
        ),
    )
    t_sec = ServerState()
    t_sec.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    t_sec.process(Request(MD.REQ_SEC_KEY, data=key), 100, sv)
    add(
        "timeout_clears_security",
        "0x10 0x02 @5100",
        t_sec.process(
            Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 5100, sv
        ),
    )
    t_did = ServerState()
    t_did.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    t_did.process(Request(MD.REQ_WRITE_DID, data=0x1234), 100, sv)
    add(
        "timeout_clears_did",
        "0x22 F199 @5100",
        t_did.process(
            Request(MD.REQ_READ, data=DID_SESSION_SETTING), 5100, sv
        ),
    )
    t_change = ServerState()
    t_change.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    t_change.process(Request(MD.REQ_SEC_KEY, data=key), 100, sv)
    t_change.process(Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 200, sv)
    t_change.process(
        Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 300, sv
    )
    add(
        "session_change_restarts_s3",
        "0x22 F186 @5200",
        t_change.process(
            Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 5200, sv
        ),
    )
    return rows


def _trace_summary(
    spec: ScenarioSpec, seed: int, raw: dict[str, Any]
) -> dict[str, Any]:
    events: list[dict[str, Any]] = raw["trace"]
    kinds = Counter(str(ev["kind"]) for ev in events)
    step_events = [ev for ev in events if ev["kind"] == "step"]
    fault_events = [ev for ev in events if ev["kind"] == "fault"]
    return {
        "scenario": spec.key,
        "seed": seed,
        "first_phase": (events[0]["detail"] if events else ""),
        "first_req": (step_events[0]["detail"] if step_events else ""),
        "first_fault": (fault_events[0]["detail"] if fault_events else ""),
        "event_count": len(events),
        "kinds": {k: kinds[k] for k in sorted(kinds)},
        "events": events,
        "fault_events": len(fault_events),
        "first_event_time_ms": raw["first_event_time_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "recovery_latency_ms": raw["recovery_latency_ms"],
        "state_digest_end": raw["state_digest_end"],
    }


def _thresholds() -> dict[str, Any]:
    probes = build_probe_vectors()
    return {
        "trials_per_scenario": DEFAULT_TRIALS,
        "normal_trials_per_family": DEFAULT_TRIALS,
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "s3_timeout_short_ms": S3_TIMEOUT_SHORT_MS,
        "step_ms": STEP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "schedule_end_ms": END_MS,
        "schedule_steps": len(_BASE_SCHEDULE.steps),
        "schedule_phases": len(ALL_PHASES),
        "expected_scenarios": 14,
        "limitation_scenarios": 1,
        "scenario_count": len(SCENARIOS),
        "probe_vector_count": len(probes),
    }


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_TRIALS,
) -> dict[str, Any]:
    started = time.time()
    scenarios_out: dict[str, Any] = {}
    total: dict[str, Any] = {
        "target_scenarios": 0,
        "limitation_scenarios": 0,
        "target_trials": 0,
        "detected": 0,
        "isolated": 0,
        "recovered": 0,
        "limitation_trials": 0,
        "limitation_detected": 0,
        "control_trials": 0,
        "control_false_alarms": 0,
        "requests": 0,
        "positive": 0,
        "negative": 0,
        "suppressed": 0,
        "ignored": 0,
        "fault_events": 0,
        "timeouts_ref": 0,
        "timeouts_flt": 0,
        "resets": 0,
        "session_changes": 0,
        "tester_present": 0,
        "jitter_samples_flt": 0,
    }
    scenario_results: dict[str, list[dict[str, Any]]] = {}
    for stream_id, spec in enumerate(SCENARIOS):
        results = [
            run_trial(
                spec, _trial_seed(base_seed, stream_id, trial), trial
            )
            for trial in range(trials)
        ]
        controls = [
            run_control(
                spec, _trial_seed(base_seed, stream_id, trial), trial
            )
            for trial in range(trials)
        ]
        scenario_results[spec.key] = results
        summary = summarize_scenario(spec, results, controls)
        scenarios_out[spec.key] = summary
        if spec.limitation:
            total["limitation_scenarios"] += 1
            total["limitation_trials"] += int(summary["trials"])
            total["limitation_detected"] += int(summary["detected"])
        else:
            total["target_scenarios"] += 1
            total["target_trials"] += int(summary["trials"])
            total["detected"] += int(summary["detected"])
        total["isolated"] += int(summary["isolated"])
        total["recovered"] += int(summary["recovered"])
        total["control_trials"] += int(summary["control_trials"])
        total["control_false_alarms"] += int(
            summary["control_false_alarms"]
        )
        total["requests"] += int(summary["requests"])
        total["positive"] += int(summary["positive"])
        total["negative"] += int(summary["negative"])
        total["suppressed"] += int(summary["suppressed"])
        total["ignored"] += int(summary["ignored"])
        total["fault_events"] += int(summary["event_count_total"])
        total["timeouts_ref"] += int(summary["timeouts_ref"])
        total["timeouts_flt"] += int(summary["timeouts_flt"])
        total["resets"] += int(summary["resets"])
        total["session_changes"] += int(summary["session_changes"])
        total["tester_present"] += int(summary["tester_present"])
        total["jitter_samples_flt"] += int(
            summary["jitter_samples_flt"]
        )

    normal = run_normal_suite(normal_trials, base_seed)

    totals_out: dict[str, Any] = dict(total)
    lo, hi = wilson_interval_pct(
        int(total["detected"]), int(total["target_trials"])
    )
    totals_out["detection_rate_pct"] = (
        round(100.0 * total["detected"] / total["target_trials"], 4)
        if total["target_trials"]
        else 0.0
    )
    totals_out["wilson95_lower_pct"] = lo
    totals_out["wilson95_upper_pct"] = hi
    totals_out["limitation_wilson95_upper_pct"] = wilson_upper_pct(
        int(total["limitation_detected"]),
        int(total["limitation_trials"]),
    )
    totals_out["control_wilson95_upper_pct"] = wilson_upper_pct(
        int(total["control_false_alarms"]),
        int(total["control_trials"]),
    )
    totals_out["normal_trials"] = normal["trials"]
    totals_out["normal_false_alarms"] = normal["false_alarms"]
    totals_out["normal_wilson95_upper_pct"] = normal[
        "wilson95_upper_pct"
    ]

    runtime = round(time.time() - started, 3)
    vectors = build_vectors(
        totals_out, base_seed, scenario_results, trials
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "base_seed": base_seed,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(
            timespec="seconds"
        ),
        "runtime_sec": runtime,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "thresholds": _thresholds(),
        "normal": normal,
        "scenario_order": list(SCENARIO_ORDER),
        "scenarios": scenarios_out,
        "totals": totals_out,
        "vectors": vectors,
    }


def build_vectors(
    totals: dict[str, Any],
    base_seed: int,
    scenario_results: dict[str, list[dict[str, Any]]],
    trials: int,
) -> dict[str, Any]:
    del scenario_results, trials
    trace_spec = SCENARIO_BY_KEY[TRACE_SCENARIO]
    trace_stream = SCENARIO_ORDER.index(TRACE_SCENARIO)
    trace_seed = _trial_seed(base_seed, trace_stream, TRACE_TRIAL)
    trace_raw = _simulate(
        trace_spec, trace_seed, inject=True, collect_trace=True
    )
    trace = _trace_summary(trace_spec, trace_seed, trace_raw)
    replay_raw = _simulate(
        trace_spec, trace_seed, inject=True, collect_trace=False
    )
    probes = build_probe_vectors()
    wilson = {
        "zero_n600": list(wilson_interval_pct(0, 600)),
        "zero_n200": list(wilson_interval_pct(0, 200)),
        "full_n200": list(wilson_interval_pct(200, 200)),
        "n180_n200": list(wilson_interval_pct(180, 200)),
        "zero_n3800": list(wilson_interval_pct(0, 3800)),
        "full_target": list(
            wilson_interval_pct(
                int(totals["detected"]), int(totals["target_trials"])
            )
        ),
        "zero_n3000": list(wilson_interval_pct(0, 3000)),
        "zero_n2800": list(wilson_interval_pct(0, 2800)),
        "zero_n200_limit": list(wilson_interval_pct(0, 200)),
    }
    return {
        "policy": _policy_vector(),
        "seeds": _seed_vector(),
        "probe_vectors": probes,
        "trace": trace,
        "replay": {
            "scenario": trace_spec.key,
            "seed": trace_seed,
            "digest_a": trace_raw["state_digest_end"],
            "digest_b": replay_raw["state_digest_end"],
            "match": (
                trace_raw["state_digest_end"]
                == replay_raw["state_digest_end"]
            ),
        },
        "wilson": wilson,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #24 UDS S3 세션 타임아웃 시뮬레이션"
    )
    parser.add_argument("--json", help="결과 JSON 경로")
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_TRIALS
    )
    parser.add_argument("--seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    started = time.time()
    run = run_experiment(
        trials=args.trials,
        base_seed=args.seed,
        normal_trials=args.normal_trials,
    )
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {out}")
    t = run["totals"]
    n = run["normal"]
    print(
        f"normal {n['false_alarms']}/{n['trials']} "
        f"detected {t['detected']}/{t['target_trials']} "
        f"isolated {t['isolated']} recovered {t['recovered']} "
        f"limitation {t['limitation_detected']}/{t['limitation_trials']} "
        f"control {t['control_false_alarms']}/{t['control_trials']} "
        f"runtime {time.time() - started:.3f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
