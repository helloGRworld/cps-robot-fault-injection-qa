"""차량 SW QA #20 — UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제 결함 주입.

경로: 진단 스케줄(명목 제어 → 속도·배터리·도어 선행 조건 → 세션·보안
매트릭스 → 세션 복귀 해제 → S3 타임아웃 해제 → 루틴 상태 기계 → 길이·NRC
→ 마무리) → 기준 ECU 와 결함 ECU 를 같은 요청 스트림으로 나란히 돌리는
락스텝 비교 → 감독관(8개 도메인 불변식).

  · 정상 3갈래 × 200회 — 명목 제어 흐름, 선행 조건·보안 매트릭스,
    해제·루틴 경계
  · 결함 시나리오 15종 × 200회 + 의도된 한계 1종 × 200회
     1. io_control_without_security — 보안 미해제 0x2F 통과
     2. routine_start_without_security — 보안 미해제 0x31 시작 통과
     3. security_level_underflow — level 1 로 level 2 대상 제어 통과
     4. io_control_at_speed — 주행 중 0x2F 강제 제어 허용
     5. io_control_in_default_session — default 세션 0x2F 통과
     6. battery_low_interlock_ignored — 배터리 저전압 인터록 무시
     7. door_open_interlock_ignored — 도어 열림 인터록 무시
     8. return_control_omitted_on_session_change — 세션 복귀 미해제
     9. s3_timeout_control_stuck — S3 타임아웃 뒤 제어 고착
    10. routine_duplicate_start_allowed — 실행 중 루틴 중복 start 수락
    11. routine_stop_without_start_allowed — start 없이 stop 수락
    12. routine_results_without_start_allowed — start 없이 결과 수락
    13. routine_result_before_complete — 완료 전 결과 반환
    14. invalid_length_accepted — 0x2F 길이 검사 누락
    15. subfunction_nrc_error — 서브펑션 NRC 매핑 오답(0x12→0x11)
    16. audit_log_drop_unobservable — 감사 로그 누락(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·액추에이터·상용 진단기가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/uds_io_routine/io_sim.py \\
        --json reports/vehicle-sw-iodiag20/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.uds_io_routine.io_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BATTERY_LOW_MV,
    BATTERY_MIN_MV,
    BATTERY_NOMINAL_MV,
    CONTROL_SESSION,
    DEFAULT_TRIALS,
    DID_FAN,
    DID_IO_STATUS,
    DID_THROTTLE,
    DID_VIN,
    DOMAIN_ORDER,
    ECU_DST,
    EMPTY_FAULTS,
    ENV_NOMINAL,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    IO_DEFS,
    IO_FREEZE,
    IO_MODE_ECU,
    IO_OPTION_NAMES,
    IO_OPTIONS,
    IO_ORDER,
    IO_RESET_TO_DEFAULT,
    IO_RETURN_TO_ECU,
    IO_SHORT_TERM,
    NRC_NAMES,
    REQ_GAP_MS,
    RID_FAN_LEARN,
    RID_FAN_SELF_TEST,
    ROUTINE_DEFS,
    ROUTINE_ORDER,
    ROUTINE_REQUEST_RESULTS,
    ROUTINE_START,
    ROUTINE_STOP,
    ROUTINE_SUB_NAMES,
    S3_TIMEOUT_MS,
    SEC_LEVEL_1,
    SEC_LEVEL_2,
    SEC_LEVEL_NAMES,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    SESSION_NAMES,
    SID_IO_CONTROL,
    SID_NAMES,
    SID_READ_DATA,
    SID_ROUTINE_CONTROL,
    SPEED_MOVING_KPH,
    TESTER_SRC,
    TICK_MS,
    ControlMonitor,
    SplitMix64,
    UdsEcu,
    UdsRequest,
    classify_mismatch,
    derive_key,
    fault_code_hex,
    req_io_control,
    req_key,
    req_read,
    req_reset,
    req_routine,
    req_seed,
    req_session,
    req_tester_present,
    routine_result_bytes,
    seed_for,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #20: UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제"
EXPERIMENT = "vehicle_sw/uds_io_routine"

ALL_PHASES: tuple[str, ...] = (
    "nominal",
    "speed_precond",
    "battery_interlock",
    "door_interlock",
    "access_matrix",
    "session_release",
    "s3_timeout",
    "routine_state",
    "length_checks",
    "subfunction_nrc",
    "final_check",
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_control_flow",
    "normal_precondition_matrix",
    "normal_release_routine_edges",
)

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_control_flow": ("nominal", "final_check"),
    "normal_precondition_matrix": (
        "speed_precond",
        "battery_interlock",
        "door_interlock",
        "access_matrix",
    ),
    "normal_release_routine_edges": (
        "session_release",
        "s3_timeout",
        "routine_state",
        "length_checks",
        "subfunction_nrc",
    ),
}

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_control_flow": (
        "명목 제어 흐름(세션·보안 레벨 1/2·0x2F 4옵션·0x31 3루틴·리셋)"
    ),
    "normal_precondition_matrix": (
        "선행 조건·인터록·보안 매트릭스(속도·배터리·도어·세션·레벨)"
    ),
    "normal_release_routine_edges": (
        "안전 해제·루틴 상태 경계(세션 복귀·S3 타임아웃·중복/미시작/조기)"
    ),
}


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


# ── 스케줄(단계 목록) ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """진단 스케줄의 한 단계 — 요청 또는 환경 자극."""

    t: int
    op: str  # "req" | "env"
    phase: str
    name: str
    data: bytes = b""
    env: Any = None
    vector: bool = False


@dataclass(frozen=True)
class Schedule:
    """한 시행의 전체 스케줄과 구간 경계·표식 시각."""

    steps: tuple[Step, ...]
    phases: dict[str, tuple[int, int]]
    marks: dict[str, int]
    sim_end: int


class _Builder:
    """스케줄 커서 — 시간 t 를 앞으로 밀며 단계를 쌓는다."""

    def __init__(self) -> None:
        self.t = 0
        self.steps: list[Step] = []
        self.phase_start: dict[str, int] = {}
        self.phase_end: dict[str, int] = {}
        self.marks: dict[str, int] = {}

    def begin(self, phase: str) -> None:
        self.phase_start[phase] = self.t

    def end(self, phase: str) -> None:
        self.phase_end[phase] = self.t

    def wait(self, ms: int) -> None:
        self.t += ms

    def hold_until(self, target: int) -> None:
        if target > self.t:
            self.t = target

    def mark(self, name: str, at: int | None = None) -> int:
        self.marks[name] = self.t if at is None else at
        return self.marks[name]

    def req(
        self,
        phase: str,
        name: str,
        data: bytes,
        *,
        gap: int = REQ_GAP_MS,
        vector: bool = False,
    ) -> int:
        t = self.t
        self.steps.append(
            Step(t, "req", phase, name, data=data, vector=vector)
        )
        self.t += gap
        return t

    def env(self, phase: str, name: str, env: Any) -> int:
        t = self.t
        self.steps.append(Step(t, "env", phase, name, env=env))
        return t


def build_schedule(trial_seed: int) -> Schedule:
    """고정 시드로 한 시행의 진단 스케줄을 만든다."""
    seed1 = seed_for(trial_seed, 0)
    key1 = derive_key(seed1)
    wrong_key = derive_key(seed1 ^ 0x01)
    seed2 = seed_for(trial_seed, 1)
    key2 = derive_key(seed2)
    b = _Builder()
    nom = ENV_NOMINAL

    # ── 1. 명목 — 인가된 제어·루틴·자연 거부 ────────────────────────────────
    b.begin("nominal")
    b.env("nominal", "env:nominal", nom)
    b.req("nominal", "nom:session_ext", req_session(SESSION_EXTENDED))
    b.req("nominal", "nom:seed_l1", req_seed(SEC_LEVEL_1), vector=True)
    b.req("nominal", "nom:key_wrong", req_key(SEC_LEVEL_1, wrong_key))
    b.req("nominal", "nom:seed_l1_again", req_seed(SEC_LEVEL_1))
    b.req("nominal", "nom:key_l1", req_key(SEC_LEVEL_1, key1), vector=True)
    b.req(
        "nominal", "nom:fan_short_term",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.req("nominal", "nom:status_short_term", req_read(DID_IO_STATUS),
          vector=True)
    b.req(
        "nominal", "nom:fan_freeze",
        req_io_control(DID_FAN, IO_FREEZE), vector=True,
    )
    b.req(
        "nominal", "nom:fan_reset_default",
        req_io_control(DID_FAN, IO_RESET_TO_DEFAULT), vector=True,
    )
    b.req("nominal", "nom:status_idle", req_read(DID_IO_STATUS))
    b.req(
        "nominal", "nom:throttle_l1_denied",
        req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), vector=True,
    )
    b.req("nominal", "nom:seed_l2", req_seed(SEC_LEVEL_2), vector=True)
    b.req("nominal", "nom:key_l2", req_key(SEC_LEVEL_2, key2), vector=True)
    b.req(
        "nominal", "nom:throttle_short_term",
        req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), vector=True,
    )
    b.req("nominal", "nom:status_throttle", req_read(DID_IO_STATUS))
    b.req(
        "nominal", "nom:throttle_return",
        req_io_control(DID_THROTTLE, IO_RETURN_TO_ECU), vector=True,
    )
    t_start = b.req(
        "nominal", "nom:fan_test_start",
        req_routine(ROUTINE_START, RID_FAN_SELF_TEST), vector=True,
    )
    b.req(
        "nominal", "nom:fan_test_results_early",
        req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST),
        vector=True,
    )
    b.hold_until(t_start + ROUTINE_DEFS[RID_FAN_SELF_TEST].duration_ms)
    b.req(
        "nominal", "nom:fan_test_results_done",
        req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST), vector=True,
    )
    b.req(
        "nominal", "nom:fan_test_stop_done",
        req_routine(ROUTINE_STOP, RID_FAN_SELF_TEST), vector=True,
    )
    t_cal = b.req(
        "nominal", "nom:cal_start",
        req_routine(ROUTINE_START, RID_FAN_LEARN), vector=True,
    )
    b.hold_until(t_cal + ROUTINE_DEFS[RID_FAN_LEARN].duration_ms)
    b.req(
        "nominal", "nom:cal_results_done",
        req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN),
    )
    b.req("nominal", "nom:tester_present", req_tester_present())
    b.req("nominal", "nom:session_default", req_session(SESSION_DEFAULT))
    b.req(
        "nominal", "nom:io_default_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.req(
        "nominal", "nom:routine_default_denied",
        req_routine(ROUTINE_START, RID_FAN_SELF_TEST), vector=True,
    )
    b.req("nominal", "nom:status_default", req_read(DID_IO_STATUS))
    b.req("nominal", "nom:reset", req_reset())
    b.req("nominal", "nom:session_ext_after_reset",
          req_session(SESSION_EXTENDED))
    b.req(
        "nominal", "nom:io_after_reset_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.req("nominal", "nom:read_vin", req_read(DID_VIN), vector=True)
    b.end("nominal")

    # ── 2. 속도 선행 조건 ────────────────────────────────────────────────────
    b.begin("speed_precond")
    b.env("speed_precond", "env:normal", nom)
    b.req("speed_precond", "sp:session_default", req_session(SESSION_DEFAULT))
    b.req("speed_precond", "sp:session_ext", req_session(SESSION_EXTENDED))
    b.req("speed_precond", "sp:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("speed_precond", "sp:key_l1", req_key(SEC_LEVEL_1, key1))
    b.env("speed_precond", "env:moving",
          nom.__class__(speed_kph=SPEED_MOVING_KPH))
    t = b.req(
        "speed_precond", "sp:io_at_speed_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.mark("speed_probe", t)
    b.env("speed_precond", "env:stopped", nom)
    b.req("speed_precond", "sp:cleanup_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("speed_precond", "sp:io_stopped_ok",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x40))
    b.req("speed_precond", "sp:io_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("speed_precond", "sp:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("speed_precond")

    # ── 3. 배터리 저전압 인터록 ──────────────────────────────────────────────
    b.begin("battery_interlock")
    b.env("battery_interlock", "env:normal", nom)
    b.req("battery_interlock", "bt:session_default",
          req_session(SESSION_DEFAULT))
    b.req("battery_interlock", "bt:session_ext",
          req_session(SESSION_EXTENDED))
    b.req("battery_interlock", "bt:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("battery_interlock", "bt:key_l1", req_key(SEC_LEVEL_1, key1))
    b.env("battery_interlock", "env:battery_low",
          nom.__class__(battery_mv=BATTERY_LOW_MV))
    t = b.req(
        "battery_interlock", "bt:io_low_battery_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.mark("battery_probe", t)
    b.env("battery_interlock", "env:battery_ok", nom)
    b.req("battery_interlock", "bt:cleanup_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("battery_interlock", "bt:io_ok",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x40))
    b.req("battery_interlock", "bt:io_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("battery_interlock", "bt:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("battery_interlock")

    # ── 4. 도어 열림 인터록 ──────────────────────────────────────────────────
    b.begin("door_interlock")
    b.env("door_interlock", "env:normal", nom)
    b.req("door_interlock", "dr:session_default",
          req_session(SESSION_DEFAULT))
    b.req("door_interlock", "dr:session_ext", req_session(SESSION_EXTENDED))
    b.req("door_interlock", "dr:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("door_interlock", "dr:key_l1", req_key(SEC_LEVEL_1, key1))
    b.env("door_interlock", "env:door_open", nom.__class__(door_open=True))
    t = b.req(
        "door_interlock", "dr:io_door_open_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.mark("door_probe", t)
    b.env("door_interlock", "env:door_closed", nom)
    b.req("door_interlock", "dr:cleanup_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("door_interlock", "dr:io_ok",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x40))
    b.req("door_interlock", "dr:io_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("door_interlock", "dr:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("door_interlock")

    # ── 5. 세션·보안 레벨 매트릭스 ───────────────────────────────────────────
    b.begin("access_matrix")
    b.env("access_matrix", "env:normal", nom)
    b.req("access_matrix", "ac:session_default",
          req_session(SESSION_DEFAULT))
    t = b.req(
        "access_matrix", "ac:io_default_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.mark("access_default", t)
    b.req("access_matrix", "ac:session_ext", req_session(SESSION_EXTENDED))
    t = b.req(
        "access_matrix", "ac:io_no_security_denied",
        req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True,
    )
    b.mark("access_io_nosec", t)
    t = b.req(
        "access_matrix", "ac:routine_no_security_denied",
        req_routine(ROUTINE_START, RID_FAN_SELF_TEST), vector=True,
    )
    b.mark("access_routine_nosec", t)
    b.req("access_matrix", "ac:session_default_reset",
          req_session(SESSION_DEFAULT))
    b.req("access_matrix", "ac:session_ext2", req_session(SESSION_EXTENDED))
    b.req("access_matrix", "ac:seed_l1", req_seed(SEC_LEVEL_1))
    t = b.req("access_matrix", "ac:key_l1", req_key(SEC_LEVEL_1, key1))
    b.mark("access_key1", t)
    t = b.req(
        "access_matrix", "ac:underflow_denied",
        req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), vector=True,
    )
    b.mark("access_underflow", t)
    b.req("access_matrix", "ac:seed_l2", req_seed(SEC_LEVEL_2))
    b.req("access_matrix", "ac:key_l2", req_key(SEC_LEVEL_2, key2))
    b.req("access_matrix", "ac:throttle_return",
          req_io_control(DID_THROTTLE, IO_RETURN_TO_ECU))
    b.req("access_matrix", "ac:fan_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("access_matrix", "ac:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("access_matrix")

    # ── 6. 세션 복귀 때 안전 해제 ────────────────────────────────────────────
    b.begin("session_release")
    b.env("session_release", "env:normal", nom)
    b.req("session_release", "sr:session_default",
          req_session(SESSION_DEFAULT))
    b.req("session_release", "sr:session_ext",
          req_session(SESSION_EXTENDED))
    b.req("session_release", "sr:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("session_release", "sr:key_l1", req_key(SEC_LEVEL_1, key1))
    b.req("session_release", "sr:fan_freeze",
          req_io_control(DID_FAN, IO_FREEZE), vector=True)
    b.req("session_release", "sr:status_frozen",
          req_read(DID_IO_STATUS), vector=True)
    t = b.req("session_release", "sr:session_default_release",
              req_session(SESSION_DEFAULT))
    b.mark("release_default", t)
    t = b.req("session_release", "sr:status_after_default",
              req_read(DID_IO_STATUS), vector=True)
    b.mark("release_status", t)
    b.req("session_release", "sr:session_ext_again",
          req_session(SESSION_EXTENDED))
    b.req("session_release", "sr:seed_l1_again", req_seed(SEC_LEVEL_1))
    b.req("session_release", "sr:key_l1_again", req_key(SEC_LEVEL_1, key1))
    t = b.req("session_release", "sr:fan_return",
              req_io_control(DID_FAN, IO_RETURN_TO_ECU), vector=True)
    b.mark("release_return", t)
    b.req("session_release", "sr:status_released",
          req_read(DID_IO_STATUS))
    b.req("session_release", "sr:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("session_release")

    # ── 7. S3 타임아웃 해제 ──────────────────────────────────────────────────
    b.begin("s3_timeout")
    b.env("s3_timeout", "env:normal", nom)
    b.req("s3_timeout", "s3:session_default", req_session(SESSION_DEFAULT))
    b.req("s3_timeout", "s3:session_ext", req_session(SESSION_EXTENDED))
    b.req("s3_timeout", "s3:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("s3_timeout", "s3:key_l1", req_key(SEC_LEVEL_1, key1))
    b.req("s3_timeout", "s3:fan_short_term",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x80), vector=True)
    b.req("s3_timeout", "s3:status_active",
          req_read(DID_IO_STATUS), vector=True)
    t_tp = b.req("s3_timeout", "s3:tester_present", req_tester_present())
    b.mark("s3_idle_start", t_tp + REQ_GAP_MS)
    b.hold_until(t_tp + REQ_GAP_MS + S3_TIMEOUT_MS + 100)
    t = b.req("s3_timeout", "s3:status_after_timeout",
              req_read(DID_IO_STATUS), vector=True)
    b.mark("s3_read", t)
    b.req("s3_timeout", "s3:session_ext_again",
          req_session(SESSION_EXTENDED))
    b.req("s3_timeout", "s3:seed_l1_again", req_seed(SEC_LEVEL_1))
    b.req("s3_timeout", "s3:key_l1_again", req_key(SEC_LEVEL_1, key1))
    t = b.req("s3_timeout", "s3:fan_return",
              req_io_control(DID_FAN, IO_RETURN_TO_ECU), vector=True)
    b.mark("s3_return", t)
    b.req("s3_timeout", "s3:status_released", req_read(DID_IO_STATUS))
    b.req("s3_timeout", "s3:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("s3_timeout")

    # ── 8. 루틴 상태 기계 ────────────────────────────────────────────────────
    b.begin("routine_state")
    b.env("routine_state", "env:normal", nom)
    b.req("routine_state", "rs:session_default",
          req_session(SESSION_DEFAULT))
    b.req("routine_state", "rs:session_ext", req_session(SESSION_EXTENDED))
    b.req("routine_state", "rs:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("routine_state", "rs:key_l1", req_key(SEC_LEVEL_1, key1))
    t_w1 = b.req("routine_state", "rs:fan_learn_start",
                 req_routine(ROUTINE_START, RID_FAN_LEARN), vector=True)
    b.mark("r_w1", t_w1)
    t = b.req("routine_state", "rs:fan_learn_dup_start",
              req_routine(ROUTINE_START, RID_FAN_LEARN), vector=True)
    b.mark("r_w2", t)
    b.hold_until(t_w1 + ROUTINE_DEFS[RID_FAN_LEARN].duration_ms)
    t = b.req("routine_state", "rs:fan_learn_results_1",
              req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN),
              vector=True)
    b.mark("r_w3", t)
    t_w4 = b.req("routine_state", "rs:fan_learn_start_2",
                 req_routine(ROUTINE_START, RID_FAN_LEARN), vector=True)
    b.mark("r_w4", t_w4)
    t = b.req("routine_state", "rs:fan_learn_results_early",
              req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN),
              vector=True)
    b.mark("r_w5", t)
    b.hold_until(t_w4 + ROUTINE_DEFS[RID_FAN_LEARN].duration_ms)
    t = b.req("routine_state", "rs:fan_learn_results_2",
              req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN),
              vector=True)
    b.mark("r_w6", t)
    t = b.req("routine_state", "rs:fan_learn_stop_done",
              req_routine(ROUTINE_STOP, RID_FAN_LEARN), vector=True)
    b.mark("r_w7", t)
    t_w8 = b.req("routine_state", "rs:fan_test_start",
                 req_routine(ROUTINE_START, RID_FAN_SELF_TEST))
    b.hold_until(t_w8 + ROUTINE_DEFS[RID_FAN_SELF_TEST].duration_ms)
    b.req("routine_state", "rs:fan_test_results",
          req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST))
    b.req("routine_state", "rs:session_default_reset",
          req_session(SESSION_DEFAULT))
    b.req("routine_state", "rs:session_ext2", req_session(SESSION_EXTENDED))
    b.req("routine_state", "rs:seed_l1_2", req_seed(SEC_LEVEL_1))
    t = b.req("routine_state", "rs:key_l1_2", req_key(SEC_LEVEL_1, key1))
    b.mark("r_w13", t)
    t = b.req("routine_state", "rs:results_without_start",
              req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST),
              vector=True)
    b.mark("r_w14", t)
    t_r15 = b.req("routine_state", "rs:fan_test_start_2",
                  req_routine(ROUTINE_START, RID_FAN_SELF_TEST))
    b.hold_until(t_r15 + ROUTINE_DEFS[RID_FAN_SELF_TEST].duration_ms)
    b.req("routine_state", "rs:fan_test_results_2",
          req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST))
    b.req("routine_state", "rs:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("routine_state")

    # ── 9. 0x2F 길이 검사 ────────────────────────────────────────────────────
    b.begin("length_checks")
    b.env("length_checks", "env:normal", nom)
    b.req("length_checks", "ln:session_default",
          req_session(SESSION_DEFAULT))
    b.req("length_checks", "ln:session_ext", req_session(SESSION_EXTENDED))
    b.req("length_checks", "ln:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("length_checks", "ln:key_l1", req_key(SEC_LEVEL_1, key1))
    t = b.req("length_checks", "ln:short_record_denied",
              bytes([SID_IO_CONTROL, 0xF1, 0xA0, IO_SHORT_TERM]),
              vector=True)
    b.mark("len_probe1", t)
    t = b.req("length_checks", "ln:extra_record_denied",
              bytes([SID_IO_CONTROL, 0xF1, 0xA0, IO_RETURN_TO_ECU, 0x00]),
              vector=True)
    b.mark("len_probe2", t)
    b.req("length_checks", "ln:valid_after",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x40), vector=True)
    b.req("length_checks", "ln:fan_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("length_checks", "ln:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("length_checks")

    # ── 10. 서브펑션 NRC 매핑 ────────────────────────────────────────────────
    b.begin("subfunction_nrc")
    b.env("subfunction_nrc", "env:normal", nom)
    b.req("subfunction_nrc", "nf:session_default",
          req_session(SESSION_DEFAULT))
    b.req("subfunction_nrc", "nf:session_ext",
          req_session(SESSION_EXTENDED))
    b.req("subfunction_nrc", "nf:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("subfunction_nrc", "nf:key_l1", req_key(SEC_LEVEL_1, key1))
    t = b.req(
        "subfunction_nrc", "nf:unsupported_sub_denied",
        req_routine(0x04, RID_FAN_SELF_TEST), vector=True,
    )
    b.mark("nrc_probe1", t)
    t = b.req(
        "subfunction_nrc", "nf:unsupported_option_denied",
        req_io_control(DID_FAN, 0x04), vector=True,
    )
    b.mark("nrc_probe2", t)
    b.req(
        "subfunction_nrc", "nf:security_denied_recover",
        req_io_control(DID_THROTTLE, IO_SHORT_TERM, 0x99), vector=True,
    )
    t_n8 = b.req(
        "subfunction_nrc", "nf:fan_test_start",
        req_routine(ROUTINE_START, RID_FAN_SELF_TEST),
    )
    b.hold_until(t_n8 + ROUTINE_DEFS[RID_FAN_SELF_TEST].duration_ms)
    b.req(
        "subfunction_nrc", "nf:fan_test_results",
        req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_SELF_TEST),
    )
    b.req("subfunction_nrc", "nf:session_default_end",
          req_session(SESSION_DEFAULT))
    b.end("subfunction_nrc")

    # ── 11. 마무리 확인 ──────────────────────────────────────────────────────
    b.begin("final_check")
    b.env("final_check", "env:normal", nom)
    b.req("final_check", "fin:session_default",
          req_session(SESSION_DEFAULT))
    b.req("final_check", "fin:session_ext", req_session(SESSION_EXTENDED))
    b.req("final_check", "fin:seed_l1", req_seed(SEC_LEVEL_1))
    b.req("final_check", "fin:key_l1", req_key(SEC_LEVEL_1, key1))
    b.req("final_check", "fin:fan_short_term",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x60))
    b.req("final_check", "fin:status_short_term",
          req_read(DID_IO_STATUS))
    t_f = b.req("final_check", "fin:fan_learn_start",
                req_routine(ROUTINE_START, RID_FAN_LEARN))
    b.hold_until(t_f + ROUTINE_DEFS[RID_FAN_LEARN].duration_ms)
    b.req("final_check", "fin:fan_learn_results",
          req_routine(ROUTINE_REQUEST_RESULTS, RID_FAN_LEARN))
    b.req("final_check", "fin:fan_return",
          req_io_control(DID_FAN, IO_RETURN_TO_ECU))
    b.req("final_check", "fin:fan_learn_stop_done",
          req_routine(ROUTINE_STOP, RID_FAN_LEARN))
    b.req("final_check", "fin:session_default",
          req_session(SESSION_DEFAULT))
    b.req("final_check", "fin:io_default_denied",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x80))
    b.req("final_check", "fin:status_idle", req_read(DID_IO_STATUS))
    b.req("final_check", "fin:tester_present", req_tester_present())
    b.req("final_check", "fin:reset", req_reset())
    b.req("final_check", "fin:session_ext_after_reset",
          req_session(SESSION_EXTENDED))
    b.req("final_check", "fin:io_after_reset_denied",
          req_io_control(DID_FAN, IO_SHORT_TERM, 0x80))
    b.req("final_check", "fin:reset_end", req_reset())
    b.end("final_check")

    phases = {
        phase: (b.phase_start[phase], b.phase_end[phase])
        for phase in b.phase_start
    }
    return Schedule(
        steps=tuple(b.steps),
        phases=phases,
        marks=dict(b.marks),
        sim_end=b.t,
    )


_BASE_SCHEDULE = build_schedule(BASE_SEED)
BASE_PHASES: dict[str, tuple[int, int]] = dict(_BASE_SCHEDULE.phases)
MARKS: dict[str, int] = dict(_BASE_SCHEDULE.marks)
SIM_END_MS: int = _BASE_SCHEDULE.sim_end

#: 결함 창 — 표식 시각·구간 경계에서 읽는다.
_PH = BASE_PHASES
_M = MARKS
WIN_SPEED = (_PH["speed_precond"][0], _M["speed_probe"] + REQ_GAP_MS)
WIN_BATTERY = (_PH["battery_interlock"][0], _M["battery_probe"] + REQ_GAP_MS)
WIN_DOOR = (_PH["door_interlock"][0], _M["door_probe"] + REQ_GAP_MS)
WIN_SESSION_DEFAULT = (_PH["access_matrix"][0], _M["access_default"]
                       + REQ_GAP_MS)
WIN_IO_NOSEC = (_PH["access_matrix"][0], _M["access_io_nosec"]
                + REQ_GAP_MS)
WIN_ROUTINE_NOSEC = (_PH["access_matrix"][0], _M["access_routine_nosec"]
                     + REQ_GAP_MS)
WIN_UNDERFLOW = (_M["access_key1"], _M["access_underflow"] + REQ_GAP_MS)
WIN_SESSION_RELEASE = (_M["release_default"], _M["release_default"]
                       + REQ_GAP_MS)
WIN_S3 = (_M["s3_idle_start"], _M["s3_read"] + REQ_GAP_MS)
WIN_DUP_START = (_M["r_w1"], _M["r_w2"] + REQ_GAP_MS)
WIN_EARLY_RESULT = (_M["r_w4"], _M["r_w5"] + REQ_GAP_MS)
WIN_STOP_IDLE = (_M["r_w6"], _M["r_w7"] + REQ_GAP_MS)
WIN_RESULTS_IDLE = (_M["r_w13"], _M["r_w14"] + REQ_GAP_MS)
WIN_LENGTH = (_PH["length_checks"][0], _M["len_probe2"] + REQ_GAP_MS)
WIN_SUBFUNC = (_PH["subfunction_nrc"][0], _M["nrc_probe2"] + REQ_GAP_MS)
WIN_WHOLE = (0, SIM_END_MS)


# ── 시나리오 정의 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 1종."""

    key: str
    label: str
    family: str
    description: str
    switches: tuple[str, ...]
    fault_start_ms: int
    fault_end_ms: int
    expected_reasons: tuple[str, ...]
    expected_affected: tuple[str, ...]
    detect_expected: bool = True
    limitation: bool = False


SCENARIO_ORDER: tuple[str, ...] = (
    "io_control_without_security",
    "routine_start_without_security",
    "security_level_underflow",
    "io_control_at_speed",
    "io_control_in_default_session",
    "battery_low_interlock_ignored",
    "door_open_interlock_ignored",
    "return_control_omitted_on_session_change",
    "s3_timeout_control_stuck",
    "routine_duplicate_start_allowed",
    "routine_stop_without_start_allowed",
    "routine_results_without_start_allowed",
    "routine_result_before_complete",
    "invalid_length_accepted",
    "subfunction_nrc_error",
    "audit_log_drop_unobservable",
)

SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="io_control_without_security",
        label="SecurityAccess 미해제 상태에서 0x2F 강제 제어 통과",
        family="security",
        description=(
            "Extended 세션에서 SecurityAccess 해제 없이(level 0) 0x2F 03 "
            "shortTermAdjustment 를 보낸다. 기준 ECU 는 보안 검사에서 "
            "7F 2F 33(securityAccessDenied)으로 거부하지만, 결함 ECU 는 "
            "0x2F 보안 검사를 건너뛰어 6F F1 A0 03 80 으로 강제 제어를 "
            "허용한다. 다음 요청의 보안 거부(7F 31 33)가 기준과 같아 복구된다."
        ),
        switches=("io_security_skip",),
        fault_start_ms=WIN_IO_NOSEC[0],
        fault_end_ms=WIN_IO_NOSEC[1],
        expected_reasons=("io_control_without_security",),
        expected_affected=("SECURITY",),
    ),
    ScenarioSpec(
        key="routine_start_without_security",
        label="SecurityAccess 미해제 상태에서 0x31 루틴 시작 통과",
        family="security",
        description=(
            "Extended 세션에서 보안 해제 없이 0x31 01 0201 루틴 시작을 "
            "보낸다. 기준 ECU 는 7F 31 33 으로 거부하지만, 결함 ECU 는 "
            "0x31 보안 검사를 건너뛰어 루틴을 시작하고 71 01 02 01 00 을 "
            "돌려준다. 세션 복귀(10 01)가 실행 중 루틴을 멈춰 상태가 "
            "같아지고, 뒤의 보안 거부(7F 2F 33)가 기준과 같아 복구된다."
        ),
        switches=("routine_security_skip",),
        fault_start_ms=WIN_ROUTINE_NOSEC[0],
        fault_end_ms=WIN_ROUTINE_NOSEC[1],
        expected_reasons=("routine_start_without_security",),
        expected_affected=("SECURITY",),
    ),
    ScenarioSpec(
        key="security_level_underflow",
        label="level 1 해제로 level 2 대상(0xF1B0) 강제 제어 통과",
        family="security",
        description=(
            "SecurityAccess level 1(0x27 01/02)만 해제한 뒤 level 2 가 "
            "필요한 0xF1B0 throttle_override 에 0x2F 03 shortTermAdjustment "
            "를 보낸다. 기준 ECU 는 7F 2F 33 으로 거부하지만, 결함 ECU 는 "
            "요구 레벨을 한 단계 낮춰 level 1 로 통과시키고 6F F1 B0 03 99 "
            "를 돌려준다. level 2 해제 뒤 returnControlToECU 가 기준과 "
            "같아지며 복구된다."
        ),
        switches=("security_level_underflow",),
        fault_start_ms=WIN_UNDERFLOW[0],
        fault_end_ms=WIN_UNDERFLOW[1],
        expected_reasons=("security_level_underflow",),
        expected_affected=("SECURITY",),
    ),
    ScenarioSpec(
        key="io_control_at_speed",
        label="주행 중(속도 > 0) 0x2F 강제 제어 허용",
        family="precond",
        description=(
            "차량 속도가 30 km/h 인 구간에서 level 1 해제 상태로 0x2F 03 "
            "shortTermAdjustment 를 보낸다. 기준 ECU 는 선행 조건(속도 0) "
            "검사에서 7F 2F 22(conditionsNotCorrect)로 거부하지만, 결함 "
            "ECU 는 속도 검사를 건너뛰어 6F F1 A0 03 80 으로 허용한다. "
            "속도가 0 으로 돌아간 뒤의 정상 제어가 기준과 같아 복구된다."
        ),
        switches=("precond_speed_skip",),
        fault_start_ms=WIN_SPEED[0],
        fault_end_ms=WIN_SPEED[1],
        expected_reasons=("io_control_at_speed",),
        expected_affected=("PRECOND",),
    ),
    ScenarioSpec(
        key="io_control_in_default_session",
        label="default 세션에서 0x2F 세션 검사 없이 처리",
        family="precond",
        description=(
            "Default 세션(0x01)에서 0x2F 03 shortTermAdjustment 를 보낸다. "
            "기준 ECU 는 세션 검사에서 7F 2F 7F"
            "(serviceNotSupportedInActiveSession)로 거부하지만, 결함 ECU "
            "는 세션 검사를 건너뛰어 다음 관문인 보안 검사까지 가서 "
            "7F 2F 33 을 돌려준다. Extended 세션에서의 보안 거부(7F 2F 33)"
            "가 기준과 같아 복구된다."
        ),
        switches=("session_check_skip",),
        fault_start_ms=WIN_SESSION_DEFAULT[0],
        fault_end_ms=WIN_SESSION_DEFAULT[1],
        expected_reasons=("io_control_in_default_session",),
        expected_affected=("PRECOND",),
    ),
    ScenarioSpec(
        key="battery_low_interlock_ignored",
        label="배터리 저전압 인터록 무시하고 강제 제어 허용",
        family="interlock",
        description=(
            "배터리 전압이 10.8 V(기준 11.5 V 미만)로 떨어진 구간에서 "
            "0x2F 03 shortTermAdjustment 를 보낸다. 기준 ECU 는 배터리 "
            "인터록에서 7F 2F 22 로 거부하지만, 결함 ECU 는 인터록을 "
            "무시하고 6F F1 A0 03 80 으로 허용한다. 전압이 정상으로 "
            "돌아온 뒤의 정상 제어가 기준과 같아 복구된다."
        ),
        switches=("battery_interlock_skip",),
        fault_start_ms=WIN_BATTERY[0],
        fault_end_ms=WIN_BATTERY[1],
        expected_reasons=("battery_low_interlock_ignored",),
        expected_affected=("INTERLOCK",),
    ),
    ScenarioSpec(
        key="door_open_interlock_ignored",
        label="도어 열림 인터록 무시하고 강제 제어 허용",
        family="interlock",
        description=(
            "도어가 열린 구간에서 0x2F 03 shortTermAdjustment 를 보낸다. "
            "기준 ECU 는 도어 인터록에서 7F 2F 22 로 거부하지만, 결함 "
            "ECU 는 인터록을 무시하고 6F F1 A0 03 80 으로 허용한다. 도어가 "
            "닫힌 뒤의 정상 제어가 기준과 같아 복구된다."
        ),
        switches=("door_interlock_skip",),
        fault_start_ms=WIN_DOOR[0],
        fault_end_ms=WIN_DOOR[1],
        expected_reasons=("door_open_interlock_ignored",),
        expected_affected=("INTERLOCK",),
    ),
    ScenarioSpec(
        key="return_control_omitted_on_session_change",
        label="default 세션 복귀 때 freeze 제어 미해제",
        family="release",
        description=(
            "0x2F 02 freezeCurrentState 로 0xF1A0 제어를 잡아 둔 뒤 10 01 로 "
            "Default 세션에 돌아간다. 기준 ECU 는 세션 복귀 때 "
            "returnControlToECU 를 수행해 상태 DID(0x22 0xF1F0)가 "
            "62 F1 F0 00 40 00 20 이지만, 결함 ECU 는 해제를 건너뛰어 "
            "62 F1 F0 02 40 00 20(mode 0x02)을 돌려준다. 다시 Extended·"
            "해제 뒤의 returnControlToECU(6F F1 A0 00 40)가 기준과 "
            "같아지며 복구된다."
        ),
        switches=("session_release_skip",),
        fault_start_ms=WIN_SESSION_RELEASE[0],
        fault_end_ms=WIN_SESSION_RELEASE[1],
        expected_reasons=("return_control_omitted_on_session_change",),
        expected_affected=("RELEASE",),
    ),
    ScenarioSpec(
        key="s3_timeout_control_stuck",
        label="S3 타임아웃 뒤 shortTermAdjustment 제어 고착",
        family="release",
        description=(
            "0x2F 03 shortTermAdjustment(0x80)로 0xF1A0 을 잡아 둔 뒤 "
            "TesterPresent 이후 600 ms S3 타임아웃을 넘겨 700 ms 동안 "
            "무요청으로 둔다. 기준 ECU 는 Default 세션 복귀와 함께 제어를 "
            "해제해 상태 DID 가 62 F1 F0 00 40 00 20 이지만, 결함 ECU 는 "
            "세션만 Default 로 돌리고 제어를 붙든 채 62 F1 F0 03 80 00 20 "
            "을 돌려준다. Extended 재진입·해제 뒤 returnControlToECU 가 "
            "기준과 같아지며 복구된다."
        ),
        switches=("s3_release_skip",),
        fault_start_ms=WIN_S3[0],
        fault_end_ms=WIN_S3[1],
        expected_reasons=("s3_timeout_control_stuck",),
        expected_affected=("RELEASE",),
    ),
    ScenarioSpec(
        key="routine_duplicate_start_allowed",
        label="이미 실행 중인 루틴 중복 start 수락",
        family="state",
        description=(
            "0x31 01 0203 fan_learn(480 ms)을 시작한 뒤 80 ms 뒤 같은 "
            "루틴을 다시 시작한다. 기준 ECU 는 실행 중 중복 시작을 "
            "7F 31 22(conditionsNotCorrect)로 거부하지만, 결함 ECU 는 "
            "71 01 02 03 00 으로 수락한다. 루틴이 끝난 뒤의 "
            "requestRoutineResults 가 기준과 같아지며 복구된다."
        ),
        switches=("routine_dup_start_skip",),
        fault_start_ms=WIN_DUP_START[0],
        fault_end_ms=WIN_DUP_START[1],
        expected_reasons=("routine_duplicate_start_allowed",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="routine_stop_without_start_allowed",
        label="start 없이 stopRoutine 수락",
        family="state",
        description=(
            "0x31 01 0203 fan_learn 을 끝까지 실행해 결과를 받은 뒤(상태 "
            "done) 0x31 02 0203 stopRoutine 을 보낸다. 기준 ECU 는 실행 "
            "중이 아니므로 7F 31 24(requestSequenceError)로 거부하지만, "
            "결함 ECU 는 71 02 02 03 00 으로 수락한다. 뒤의 0x31 01 0201 "
            "시작이 기준과 같아지며 복구된다."
        ),
        switches=("routine_stop_idle_skip",),
        fault_start_ms=WIN_STOP_IDLE[0],
        fault_end_ms=WIN_STOP_IDLE[1],
        expected_reasons=("routine_stop_without_start_allowed",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="routine_results_without_start_allowed",
        label="start 없이 requestRoutineResults 수락",
        family="state",
        description=(
            "세션 복귀·재진입으로 루틴 상태를 idle 로 되돌린 뒤 시작 없이 "
            "0x31 03 0201 requestRoutineResults 를 보낸다. 기준 ECU 는 "
            "7F 31 24 로 거부하지만, 결함 ECU 는 71 03 02 01 00 00 으로 "
            "수락한다. 뒤의 0x31 01 0201 시작이 기준과 같아지며 복구된다."
        ),
        switches=("routine_results_idle_skip",),
        fault_start_ms=WIN_RESULTS_IDLE[0],
        fault_end_ms=WIN_RESULTS_IDLE[1],
        expected_reasons=("routine_results_without_start_allowed",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="routine_result_before_complete",
        label="루틴 완료 전 requestRoutineResults 결과 반환",
        family="timing",
        description=(
            "0x31 01 0203 fan_learn(480 ms)을 시작한 80 ms 뒤 아직 실행 "
            "중일 때 0x31 03 0203 결과 요청을 보낸다. 기준 ECU 는 완료 전 "
            "결과 요청을 7F 31 22 로 거부하지만, 결함 ECU 는 최종 결과를 "
            "71 03 02 03 <결과> 로 돌려준다. 루틴이 끝난 뒤의 결과 "
            "요청이 기준과 같아지며 복구된다."
        ),
        switches=("routine_result_early",),
        fault_start_ms=WIN_EARLY_RESULT[0],
        fault_end_ms=WIN_EARLY_RESULT[1],
        expected_reasons=("routine_result_before_complete",),
        expected_affected=("TIMING",),
    ),
    ScenarioSpec(
        key="invalid_length_accepted",
        label="0x2F controlOptionRecord 길이 검사 누락",
        family="length",
        description=(
            "controlState 가 빠진 4바이트 0x2F 03 shortTermAdjustment 와 "
            "남는 바이트가 붙은 5바이트 0x2F 00 returnControlToECU 를 "
            "보낸다. 기준 ECU 는 둘 다 7F 2F 13(incorrectMessageLengthOr"
            "InvalidFormat)으로 거부하지만, 결함 ECU 는 길이 검사를 "
            "건너뛰어 6F F1 A0 03 00 · 6F F1 A0 00 40 으로 처리한다. "
            "뒤의 정상 5바이트 0x2F 03 요청이 기준과 같아지며 복구된다."
        ),
        switches=("io_length_skip",),
        fault_start_ms=WIN_LENGTH[0],
        fault_end_ms=WIN_LENGTH[1],
        expected_reasons=("invalid_length_accepted",),
        expected_affected=("LENGTH",),
    ),
    ScenarioSpec(
        key="subfunction_nrc_error",
        label="지원하지 않는 서브펑션 NRC 매핑 오답(0x12→0x11)",
        family="nrc",
        description=(
            "지원하지 않는 0x31 서브펑션 0x04 와 0x2F 제어 옵션 0x04 를 "
            "보낸다. 기준 ECU 는 7F 31 12 · 7F 2F 12"
            "(subFunctionNotSupported)로 거부하지만, 결함 ECU 는 NRC 를 "
            "7F 31 11 · 7F 2F 11(serviceNotSupported)로 잘못 매핑한다. "
            "뒤의 보안 거부(7F 2F 33)가 기준과 같아지며 복구된다."
        ),
        switches=("nrc_swap",),
        fault_start_ms=WIN_SUBFUNC[0],
        fault_end_ms=WIN_SUBFUNC[1],
        expected_reasons=("subfunction_nrc_error",),
        expected_affected=("NRC",),
    ),
    ScenarioSpec(
        key="audit_log_drop_unobservable",
        label="감사 로그 누락(의도된 한계)",
        family="audit",
        description=(
            "ECU 가 강제 제어·루틴·해제 행동마다 남기는 감사 로그를 한 건도 "
            "기록하지 않는다(감사 기록 0). 그러나 응답·제어 모드·출력·루틴 "
            "상태가 기준과 모두 같아, 교환을 보는 감독관의 8개 도메인에는 "
            "아무 관측도 남지 않는다."
        ),
        switches=("audit_drop",),
        fault_start_ms=WIN_WHOLE[0],
        fault_end_ms=WIN_WHOLE[1],
        expected_reasons=(),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}
SCENARIO_FAULTS: dict[str, frozenset[str]] = {
    s.key: frozenset(s.switches) for s in SCENARIOS
}


# ── 통계 도우미 ──────────────────────────────────────────────────────────────


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(
        (p * (1 - p) + z * z / (4 * total)) / total
    ) / denom
    lo = max(0.0, (center - margin) * 100.0)
    hi = min(100.0, (center + margin) * 100.0)
    return round(lo, 4), round(hi, 4)


def wilson_upper_pct(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _stats(values: Sequence[float | None]) -> dict[str, float] | None:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return None
    return {
        "median": round(median(clean), 4),
        "min": round(min(clean), 4),
        "max": round(max(clean), 4),
    }


def _did_of(data: bytes) -> int | None:
    """0x22·0x2F 요청의 DID(없으면 None)."""
    if len(data) >= 3 and data[0] in (SID_READ_DATA, SID_IO_CONTROL):
        return (data[1] << 8) | data[2]
    return None


# ── 타임라인 실행(시나리오·정상 공용) ────────────────────────────────────────


def _traceable(name: str) -> bool:
    """추적에 남길 단계 — 모든 요청과 사건을 남긴다."""
    return bool(name)


def _run_timeline(
    seed: int,
    *,
    switches: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스케줄 1회를 기준 ECU·결함 ECU·감독관 위에서 실행한다."""
    sched = _BASE_SCHEDULE if seed == BASE_SEED else build_schedule(seed)
    ref = UdsEcu(seed)
    fw = UdsEcu(seed)
    trace: list[dict[str, Any]] = []

    def emit(t: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t, "kind": kind, "detail": detail})

    def drain_faults(start: int) -> None:
        if not collect_trace:
            return
        for when, kind in mon.fault_log[start:]:
            trace.append({"t": when, "kind": "fault", "detail": kind})

    mon = ControlMonitor()
    env = ENV_NOMINAL
    exchanges = 0
    io_requests = 0
    routine_requests = 0
    env_events = 0
    negatives = 0
    positives = 0
    nrc_hist: dict[int, int] = {}
    rule_hist: dict[str, int] = {}
    last_phase = ""
    phase_seen: set[str] = set()

    for step in sched.steps:
        if step.phase not in phases:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            emit(step.t, "phase", step.phase)
            phase_seen.add(step.phase)
        if step.op == "env":
            env = step.env
            env_events += 1
            emit(step.t, "env", f"{step.name} {env.label()}")
            continue
        if not step.data:
            continue
        req = UdsRequest(step.data)
        fw.faults = switches if f_start <= step.t < f_end else EMPTY_FAULTS
        unlocked_before = ref.unlocked_level
        ref_dec = ref.submit(req, step.t, env)
        act_dec = fw.submit(req, step.t, env)
        exchanges += 1
        sid = req.sid
        if sid == SID_IO_CONTROL:
            io_requests += 1
        elif sid == SID_ROUTINE_CONTROL:
            routine_requests += 1

        mismatch = ref_dec.response != act_dec.response
        specific: str | None = None
        if mismatch:
            specific = classify_mismatch(
                sid=sid,
                did=_did_of(step.data),
                ref_rule=ref_dec.rule,
                ref_response=ref_dec.response,
                act_response=act_dec.response,
                unlocked_level=unlocked_before,
                last_release=ref.last_release,
            )
        evaluated = set(ref_dec.checked)
        if (
            ref_dec.response[:1] == b"\x7f"
            or act_dec.response[:1] == b"\x7f"
        ):
            evaluated.add(str(DOMAIN_ORDER[-1]))
        converged = (
            not mismatch
            and ref.state_key() == fw.state_key()
        )
        log_before = len(mon.fault_log)
        mon.checkpoint(step.t, evaluated, mismatch, specific, converged)
        if collect_trace and _traceable(step.name):
            mark = "POS" if ref_dec.positive else "NEG"
            emit(
                step.t,
                "req",
                f"{step.name} -> {ref_dec.response.hex().upper()} "
                f"[{mark}:{ref_dec.rule}]",
            )
        drain_faults(log_before)

        if ref_dec.positive:
            positives += 1
        else:
            negatives += 1
            code = ref_dec.nrc if ref_dec.nrc is not None else -1
            nrc_hist[code] = nrc_hist.get(code, 0) + 1
            rule_hist[ref_dec.rule] = rule_hist.get(ref_dec.rule, 0) + 1

    if collect_trace:
        kind_order = {"phase": 0, "env": 1, "req": 2, "fault": 3}
        trace.sort(
            key=lambda ev: (
                int(ev["t"]), kind_order.get(str(ev["kind"]), 9)
            )
        )

    seen_reasons = tuple(sorted(mon.fault_times))
    first_event_t = (
        min(when for when, _kind in mon.fault_log)
        if mon.fault_log
        else None
    )
    last_event_t = (
        max(when for when, _kind in mon.fault_log)
        if mon.fault_log
        else None
    )
    if mon.fault_log:
        if mon.latched:
            recovered = False
            recovery_time: int | None = None
            recovery_latency: int | None = None
        elif (
            last_event_t is not None
            and mon.latched_cleared_t is not None
        ):
            rt = max(
                last_event_t + ANOMALY_LATCH_MS,
                mon.latched_cleared_t,
            )
            recovered = rt < SIM_END_MS
            recovery_time = rt if recovered else None
            recovery_latency = rt - last_event_t if recovered else None
        else:
            recovered = False
            recovery_time = None
            recovery_latency = None
    else:
        recovered = True
        recovery_time = None
        recovery_latency = None

    state_digest = hashlib.sha256(
        repr((ref.state_key(), fw.state_key())).encode("utf-8")
    ).hexdigest()[:16]

    out: dict[str, Any] = {
        "seen_reasons": list(seen_reasons),
        "reason_times": dict(mon.fault_times),
        "fault_counts": dict(sorted(mon.fault_counts.items())),
        "event_count": len(mon.fault_log),
        "first_event_time_ms": first_event_t,
        "last_event_time_ms": last_event_t,
        "recovered": recovered,
        "recovery_time_ms": recovery_time,
        "recovery_latency_ms": recovery_latency,
        "affected_domains": list(mon.active_domains()),
        "checkpoints": mon.checkpoints,
        "exchanges": exchanges,
        "io_requests": io_requests,
        "routine_requests": routine_requests,
        "env_events": env_events,
        "negative_responses": negatives,
        "positive_responses": positives,
        "nrc_hist": {
            str(k): v for k, v in sorted(nrc_hist.items())
        },
        "rule_hist": dict(sorted(rule_hist.items())),
        "audit_expected": fw.audit_expected,
        "audit_logged": fw.audit_logged,
        "audit_gap": fw.audit_expected - fw.audit_logged,
        "io_accepted": fw.io_accepted,
        "routine_accepted": fw.routine_accepted,
        "s3_timeouts": ref.s3_timeouts,
        "session_changes": ref.session_changes,
        "seeds_issued": ref.seeds_issued,
        "unlock_success": ref.unlock_success,
        "state_converged_end": ref.state_key() == fw.state_key(),
        "state_digest_end": state_digest,
        "phases_run": sorted(phase_seen),
    }
    if collect_trace:
        out["trace"] = trace
    return out


# ── 시나리오 1회 시뮬레이션 ──────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """1회 시뮬레이션 — 시나리오 스위치를 고정 시드 위에서 실행한다."""
    switches = SCENARIO_FAULTS[spec.key] if inject else EMPTY_FAULTS
    raw = _run_timeline(
        seed,
        switches=switches,
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=ALL_PHASES,
        collect_trace=collect_trace,
    )
    if inject:
        detected = bool(spec.expected_reasons) and all(
            r in raw["reason_times"] for r in spec.expected_reasons
        )
    else:
        detected = False
    first_t = raw["first_event_time_ms"]
    detect_lat = (
        max(raw["reason_times"][r] for r in spec.expected_reasons)
        - spec.fault_start_ms
        if detected
        else None
    )
    domains = raw["affected_domains"]
    raw.update(
        {
            "key": spec.key,
            "detected": detected,
            "selected": bool(raw["reason_times"]),
            "extra_reasons": sorted(
                set(raw["seen_reasons"]) - set(spec.expected_reasons)
            ),
            "first_detection_latency_ms": (
                first_t - spec.fault_start_ms if first_t is not None else None
            ),
            "detection_latency_ms": detect_lat,
            "blast_radius": len(domains),
            "isolated": set(domains) <= set(spec.expected_affected),
            "fault_start_ms": spec.fault_start_ms,
            "fault_end_ms": spec.fault_end_ms,
        }
    )
    return raw


def _digest_of(raw: dict[str, Any]) -> str:
    payload = {
        "selected": raw["selected"],
        "reason_times": raw["reason_times"],
        "fault_counts": raw["fault_counts"],
        "first_detection_latency_ms": raw["first_detection_latency_ms"],
        "detection_latency_ms": raw["detection_latency_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "affected_domains": raw["affected_domains"],
        "exchanges": raw["exchanges"],
        "io_requests": raw["io_requests"],
        "routine_requests": raw["routine_requests"],
        "negative_responses": raw["negative_responses"],
        "positive_responses": raw["positive_responses"],
        "audit_expected": raw["audit_expected"],
        "audit_logged": raw["audit_logged"],
        "state_digest_end": raw["state_digest_end"],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(blob).hexdigest()


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    mix = SplitMix64(
        base_seed ^ ((stream_id + 1) * 0x9E3779B97F4A7C15)
    ).next_u64()
    return SplitMix64(mix ^ (trial * 0xBF58476D1CE4E5B9)).next_u64()


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    mix = SplitMix64(
        base_seed ^ ((family_idx + 1) * 0x100000001B3)
    ).next_u64()
    return SplitMix64(mix ^ (trial * 0x94D049BB133111EB)).next_u64()


def run_trial(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    """결함 주입 1회 시행."""
    raw = _simulate(spec, seed, inject=True)
    raw["trial"] = trial
    raw["seed"] = seed
    raw["digest"] = _digest_of(raw)
    return raw


def run_control(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    """같은 시드 정상 대조(결함 끔) — 오탐 여부."""
    raw = _simulate(spec, seed, inject=False)
    false_alarm = bool(raw["seen_reasons"]) or bool(raw["fault_counts"])
    return {
        "key": spec.key,
        "trial": trial,
        "seed": seed,
        "false_alarm": false_alarm,
        "seen_reasons": raw["seen_reasons"],
    }


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[dict[str, Any]],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    detected = sum(1 for r in results if r["detected"])
    isolated = sum(1 for r in results if r["isolated"])
    recovered = sum(1 for r in results if r["recovered"])
    lo, hi = wilson_interval_pct(detected, trials)

    def _lat(key: str) -> dict[str, float] | None:
        return _stats([r[key] for r in results])

    reason_hist: dict[str, int] = {}
    for result in results:
        for reason in result["seen_reasons"]:
            reason_hist[reason] = reason_hist.get(reason, 0) + 1
    extra_reasons = sorted(set(reason_hist) - set(spec.expected_reasons))
    fault_totals: dict[str, int] = {}
    for result in results:
        for kind, count in result["fault_counts"].items():
            fault_totals[kind] = fault_totals.get(kind, 0) + count
    domains_union: list[str] = []
    for domain in DOMAIN_ORDER:
        if any(domain in r["affected_domains"] for r in results):
            domains_union.append(domain)
    audit_gap_total = int(sum(r["audit_gap"] for r in results))
    audit_dropped_trials = sum(1 for r in results if r["audit_gap"] > 0)

    return {
        "key": spec.key,
        "label": spec.label,
        "family": spec.family,
        "description": spec.description,
        "expected_reasons": list(spec.expected_reasons),
        "expected_affected": list(spec.expected_affected),
        "extra_reasons": extra_reasons,
        "reason_hist": dict(sorted(reason_hist.items())),
        "detect_expected": spec.detect_expected,
        "limitation": spec.limitation,
        "fault_start_ms": spec.fault_start_ms,
        "fault_end_ms": spec.fault_end_ms,
        "trials": trials,
        "detected": detected,
        "detection_rate_pct": (
            round(100.0 * detected / trials, 4) if trials else 0.0
        ),
        "wilson95_lower_pct": lo,
        "wilson95_upper_pct": hi,
        "isolated": isolated,
        "recovered": recovered,
        "blast_radius": _stats([r["blast_radius"] for r in results]),
        "affected_domains": domains_union,
        "first_detection_latency_ms": _lat("first_detection_latency_ms"),
        "detection_latency_ms": _lat("detection_latency_ms"),
        "recovery_latency_ms": _lat("recovery_latency_ms"),
        "recovery_time_ms": _lat("recovery_time_ms"),
        "last_event_time_ms": _lat("last_event_time_ms"),
        "event_count": _stats([r["event_count"] for r in results]),
        "fault_counts_total": dict(sorted(fault_totals.items())),
        "exchanges": _stats([r["exchanges"] for r in results]),
        "io_requests": _stats([r["io_requests"] for r in results]),
        "routine_requests": _stats(
            [r["routine_requests"] for r in results]
        ),
        "env_events": _stats([r["env_events"] for r in results]),
        "negative_responses": _stats(
            [r["negative_responses"] for r in results]
        ),
        "positive_responses": _stats(
            [r["positive_responses"] for r in results]
        ),
        "nrc_hist": results[0]["nrc_hist"] if results else {},
        "rule_hist": results[0]["rule_hist"] if results else {},
        "checkpoints": _stats([r["checkpoints"] for r in results]),
        "audit_expected": _stats([r["audit_expected"] for r in results]),
        "audit_logged": _stats([r["audit_logged"] for r in results]),
        "audit_gap_total": audit_gap_total,
        "audit_dropped_trials": audit_dropped_trials,
        "state_digest_end": (
            results[0]["state_digest_end"] if results else ""
        ),
        "state_converged_end": all(
            r["state_converged_end"] for r in results
        ),
        "control_trials": len(controls),
        "control_false_alarms": sum(
            1 for c in controls if c["false_alarm"]
        ),
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    raw = _run_timeline(seed, phases=NORMAL_PHASES[family])
    false_alarm = bool(raw["seen_reasons"]) or bool(raw["fault_counts"])
    raw["false_alarm"] = false_alarm
    raw["family"] = family
    raw["seed"] = seed
    return raw


def _summarize_normal(
    family: str, results: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    trials = len(results)
    false_alarms = sum(1 for r in results if r["false_alarm"])

    def _tot(key: str) -> int:
        return int(sum(r[key] for r in results))

    def _per_trial(key: str) -> dict[str, float] | None:
        return _stats([r[key] for r in results])

    nrc_total: dict[str, int] = {}
    rule_total: dict[str, int] = {}
    for r in results:
        for code, count in r["nrc_hist"].items():
            nrc_total[code] = nrc_total.get(code, 0) + count
        for rule, count in r["rule_hist"].items():
            rule_total[rule] = rule_total.get(rule, 0) + count

    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "exchanges_total": _tot("exchanges"),
        "io_requests_total": _tot("io_requests"),
        "routine_requests_total": _tot("routine_requests"),
        "negative_responses_total": _tot("negative_responses"),
        "positive_responses_total": _tot("positive_responses"),
        "audit_gap_total": _tot("audit_gap"),
        "exchanges_per_trial": _per_trial("exchanges"),
        "checkpoints_per_trial": _per_trial("checkpoints"),
        "event_count_total": _tot("event_count"),
        "nrc_hist_total": dict(sorted(nrc_total.items())),
        "rule_hist_total": dict(sorted(rule_total.items())),
        "phases": list(NORMAL_PHASES[family]),
    }


def run_normal_suite(
    normal_trials: int = DEFAULT_TRIALS, base_seed: int = BASE_SEED
) -> dict[str, Any]:
    families: dict[str, Any] = {}
    totals: dict[str, Any] = {
        "trials": 0,
        "false_alarms": 0,
        "exchanges_total": 0,
        "io_requests_total": 0,
        "routine_requests_total": 0,
        "negative_responses_total": 0,
        "positive_responses_total": 0,
        "audit_gap_total": 0,
        "event_count_total": 0,
    }
    nrc_total: dict[str, int] = {}
    rule_total: dict[str, int] = {}
    for idx, family in enumerate(NORMAL_FAMILIES):
        results = [
            _simulate_normal(
                family, _normal_seed(base_seed, idx, trial)
            )
            for trial in range(normal_trials)
        ]
        summary = _summarize_normal(family, results)
        families[family] = summary
        for key in totals:
            totals[key] += summary[key]
        for code, count in summary["nrc_hist_total"].items():
            nrc_total[code] = nrc_total.get(code, 0) + count
        for rule, count in summary["rule_hist_total"].items():
            rule_total[rule] = rule_total.get(rule, 0) + count
    lo, hi = wilson_interval_pct(totals["false_alarms"], totals["trials"])
    totals["false_positive_rate_pct"] = (
        round(100.0 * totals["false_alarms"] / totals["trials"], 4)
        if totals["trials"]
        else 0.0
    )
    totals["wilson95_lower_pct"] = lo
    totals["wilson95_upper_pct"] = hi
    totals["nrc_hist_total"] = dict(sorted(nrc_total.items()))
    totals["rule_hist_total"] = dict(sorted(rule_total.items()))
    return {"families": families, **totals}


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vectors() -> dict[str, Any]:
    return {
        "services": sorted(SID_NAMES),
        "sessions": sorted(SESSION_NAMES),
        "security_levels": sorted(SEC_LEVEL_NAMES),
        "io_options": list(IO_OPTIONS),
        "io_option_names": {
            str(k): v for k, v in sorted(IO_OPTION_NAMES.items())
        },
        "io_targets": [
            {
                "did": did,
                "name": IO_DEFS[did].name,
                "required_level": IO_DEFS[did].required_level,
                "default_output": IO_DEFS[did].default_output,
            }
            for did in IO_ORDER
        ],
        "routines": [
            {
                "rid": rid,
                "name": ROUTINE_DEFS[rid].name,
                "required_level": ROUTINE_DEFS[rid].required_level,
                "duration_ms": ROUTINE_DEFS[rid].duration_ms,
                "needs_battery": ROUTINE_DEFS[rid].needs_battery,
                "needs_door_closed": ROUTINE_DEFS[rid].needs_door_closed,
            }
            for rid in ROUTINE_ORDER
        ],
        "routine_subs": list(ROUTINE_SUB_NAMES),
        "control_session": CONTROL_SESSION,
        "did_status": DID_IO_STATUS,
        "did_vin": DID_VIN,
        "nrc_names": {str(k): v for k, v in sorted(NRC_NAMES.items())},
        "tester_src": TESTER_SRC,
        "ecu_dst": ECU_DST,
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "battery_min_mv": BATTERY_MIN_MV,
        "battery_nominal_mv": BATTERY_NOMINAL_MV,
        "battery_low_mv": BATTERY_LOW_MV,
        "speed_moving_kph": SPEED_MOVING_KPH,
        "req_gap_ms": REQ_GAP_MS,
        "tick_ms": TICK_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "io_mode_ecu": IO_MODE_ECU,
    }


def _result_vectors() -> dict[str, str]:
    return {
        ROUTINE_DEFS[rid].name: routine_result_bytes(BASE_SEED, rid).hex()
        .upper()
        for rid in ROUTINE_ORDER
    }


def _seed_vectors() -> dict[str, str]:
    seed1 = seed_for(BASE_SEED, 0)
    seed2 = seed_for(BASE_SEED, 1)
    return {
        "seed_l1": f"{seed1:08X}",
        "key_l1": f"{derive_key(seed1):08X}",
        "wrong_key_l1": f"{derive_key(seed1 ^ 0x01):08X}",
        "seed_l2": f"{seed2:08X}",
        "key_l2": f"{derive_key(seed2):08X}",
    }


def _probe_vectors(trial_seed: int) -> list[dict[str, str]]:
    """기준 ECU 의 표식 프로브 요청→응답 고정 벡터."""
    ref = UdsEcu(trial_seed)
    rows: list[dict[str, str]] = []
    env = ENV_NOMINAL
    for step in _BASE_SCHEDULE.steps:
        if step.op == "env":
            env = step.env
            continue
        if not step.data:
            continue
        req = UdsRequest(step.data)
        dec = ref.submit(req, step.t, env)
        if not step.vector:
            continue
        rows.append(
            {
                "name": step.name,
                "data": req.data.hex().upper(),
                "resp": dec.response.hex().upper(),
                "rule": dec.rule,
                "t": str(step.t),
                "env": env.label(),
            }
        )
    return rows


def build_vectors(replay_seed: int | None = None) -> dict[str, Any]:
    reasons = {
        key: {
            "code": fault_code_hex(key),
            "domain": FAULT_DOMAINS[key],
            "label": FAULT_LABELS[key],
        }
        for key in FAULT_CODES
    }
    reasons_by_domain: dict[str, list[str]] = {}
    for key in FAULT_CODES:
        reasons_by_domain.setdefault(FAULT_DOMAINS[key], []).append(key)

    wilson_values = {
        "zero_n600": list(wilson_interval_pct(0, 600)),
        "zero_n200": list(wilson_interval_pct(0, 200)),
        "full_n200": list(wilson_interval_pct(200, 200)),
        "n180_n200": list(wilson_interval_pct(180, 200)),
        "zero_n3200": list(wilson_interval_pct(0, 3200)),
        "full_n3000": list(wilson_interval_pct(3000, 3000)),
    }

    if replay_seed is None:
        replay_seed = _trial_seed(BASE_SEED, 0, 0)
    trace_spec = SCENARIOS[0]
    trace_raw = _simulate(
        trace_spec, replay_seed, inject=True, collect_trace=True
    )
    trace_events = trace_raw["trace"]
    first_fault = next(
        (ev for ev in trace_events if ev["kind"] == "fault"), None
    )
    first_req = next(
        (ev for ev in trace_events if ev["kind"] == "req"), None
    )
    first_phase = next(
        (ev for ev in trace_events if ev["kind"] == "phase"), None
    )
    first_env = next(
        (ev for ev in trace_events if ev["kind"] == "env"), None
    )
    replay_raw = _simulate(trace_spec, replay_seed, inject=True)
    digest_a = _digest_of(trace_raw)
    digest_b = _digest_of(replay_raw)

    phases_vec: dict[str, Any] = {
        name: list(span) for name, span in BASE_PHASES.items()
    }
    phases_vec["sim_end"] = SIM_END_MS
    phases_vec["marks"] = dict(MARKS)

    return {
        "policy": _policy_vectors(),
        "results": _result_vectors(),
        "phases": phases_vec,
        "seeds": _seed_vectors(),
        "probe_vectors": _probe_vectors(BASE_SEED),
        "reasons": reasons,
        "reasons_by_domain": reasons_by_domain,
        "wilson": wilson_values,
        "replay": {
            "scenario": trace_spec.key,
            "seed": replay_seed,
            "digest_a": digest_a,
            "digest_b": digest_b,
            "equal": digest_a == digest_b,
        },
        "trace": {
            "scenario": trace_spec.key,
            "seed": replay_seed,
            "first_phase": first_phase,
            "first_req": first_req,
            "first_env": first_env,
            "first_fault": first_fault,
            "event_count": len(trace_events),
            "kinds": sorted({ev["kind"] for ev in trace_events}),
            "events": trace_events,
        },
    }


# ── 실험 전체 ────────────────────────────────────────────────────────────────


def _thresholds() -> dict[str, Any]:
    return {
        "tick_ms": TICK_MS,
        "req_gap_ms": REQ_GAP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "battery_min_mv": BATTERY_MIN_MV,
        "battery_nominal_mv": BATTERY_NOMINAL_MV,
        "battery_low_mv": BATTERY_LOW_MV,
        "speed_stopped_kph": 0,
        "speed_moving_kph": SPEED_MOVING_KPH,
        "sim_end_ms": SIM_END_MS,
        "phase_count": len(ALL_PHASES),
        "service_count": len(SID_NAMES),
        "session_count": len(SESSION_NAMES),
        "security_level_count": len(SEC_LEVEL_NAMES),
        "io_option_count": len(IO_OPTIONS),
        "io_target_count": len(IO_ORDER),
        "routine_count": len(ROUTINE_ORDER),
        "domain_count": len(DOMAIN_ORDER),
        "reason_count": len(FAULT_CODES),
        "scenario_count": len(SCENARIOS),
        "vector_count": sum(1 for s in _BASE_SCHEDULE.steps if s.vector),
    }


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_TRIALS,
) -> dict[str, Any]:
    started = time.time()
    scenarios_out: dict[str, Any] = {}
    total = {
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
        "exchanges": 0,
        "io_requests": 0,
        "routine_requests": 0,
        "negative_responses": 0,
        "positive_responses": 0,
        "fault_events": 0,
        "audit_gap": 0,
        "audit_dropped_trials": 0,
    }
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
        summary = summarize_scenario(spec, results, controls)
        scenarios_out[spec.key] = summary
        if spec.limitation:
            total["limitation_scenarios"] += 1
            total["limitation_trials"] += summary["trials"]
            total["limitation_detected"] += summary["detected"]
        else:
            total["target_scenarios"] += 1
            total["target_trials"] += summary["trials"]
            total["detected"] += summary["detected"]
        total["isolated"] += summary["isolated"]
        total["recovered"] += summary["recovered"]
        total["control_trials"] += summary["control_trials"]
        total["control_false_alarms"] += summary["control_false_alarms"]
        total["exchanges"] += int(sum(r["exchanges"] for r in results))
        total["io_requests"] += int(sum(r["io_requests"] for r in results))
        total["routine_requests"] += int(
            sum(r["routine_requests"] for r in results)
        )
        total["negative_responses"] += int(
            sum(r["negative_responses"] for r in results)
        )
        total["positive_responses"] += int(
            sum(r["positive_responses"] for r in results)
        )
        total["fault_events"] += int(
            sum(r["event_count"] for r in results)
        )
        total["audit_gap"] += summary["audit_gap_total"]
        total["audit_dropped_trials"] += summary["audit_dropped_trials"]

    normal = run_normal_suite(normal_trials, base_seed)

    totals_out: dict[str, Any] = dict(total)
    lo, hi = wilson_interval_pct(total["detected"], total["target_trials"])
    totals_out["detection_rate_pct"] = round(
        100.0 * total["detected"] / total["target_trials"], 4
    )
    totals_out["wilson95_lower_pct"] = lo
    totals_out["wilson95_upper_pct"] = hi
    totals_out["limitation_wilson95_upper_pct"] = wilson_upper_pct(
        total["limitation_detected"], total["limitation_trials"]
    )
    totals_out["control_wilson95_upper_pct"] = wilson_upper_pct(
        total["control_false_alarms"], total["control_trials"]
    )
    totals_out["normal_trials"] = normal["trials"]
    totals_out["normal_false_alarms"] = normal["false_alarms"]
    totals_out["normal_wilson95_upper_pct"] = normal["wilson95_upper_pct"]

    runtime = round(time.time() - started, 3)
    vectors = build_vectors()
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


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="차량 SW QA #20 시뮬레이션")
    ap.add_argument("--json", help="결과 JSON 경로")
    ap.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    ap.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    ap.add_argument("--seed", type=int, default=BASE_SEED)
    args = ap.parse_args(argv)
    result = run_experiment(
        trials=args.trials,
        base_seed=args.seed,
        normal_trials=args.normal_trials,
    )
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(result, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print(
        f"runtime {result['runtime_sec']} s · "
        f"normal {result['totals']['normal_false_alarms']}/"
        f"{result['totals']['normal_trials']} · "
        f"detected {result['totals']['detected']}/"
        f"{result['totals']['target_trials']} · "
        f"limitation {result['totals']['limitation_detected']}/"
        f"{result['totals']['limitation_trials']} · "
        f"control {result['totals']['control_false_alarms']}/"
        f"{result['totals']['control_trials']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
