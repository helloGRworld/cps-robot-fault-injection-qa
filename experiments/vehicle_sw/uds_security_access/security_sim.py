"""차량 SW QA #15 — UDS 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머 결함 주입.

경로: 진단 테스터(스크립트 요청) → 가상 진단 ECU(세션 제어 0x10 · ECU 리셋
0x11 · SecurityAccess 0x27 · 보호 쓰기 0x2E · TesterPresent 0x3E) → 감독관
(접근·인증·잠금·세션·NRC 불변식 감시).

  · 정상 3갈래 × 200회 — 기본 진단 흐름, NRC 경계 프로브, 유지·재기동·NVM 주기
  · 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회
     1. unauthorized_programming_session — 잠금 상태에서 Programming 전환 수용
     2. protected_write_without_unlock — 잠금 상태에서 보호 쓰기(0x2E) 수용
     3. seed_fixed_constant — requestSeed 가 상수 시드(5A5A5A5A) 반복
     4. seed_replay_accepted — 소진된 시드·키 쌍 재전송 수용
     5. key_verify_bypass — 틀린 키를 수용
     6. attempt_counter_not_incremented — 잘못된 키에 시도 카운터 미증가
     7. attempt_counter_reset_on_request — requestSeed 마다 시도 카운터 리셋
     8. delay_timer_early_release — 잠금 타이머 10 s → 1 s 조기 해제
     9. delay_timer_not_started — 0x36 뒤 잠금 타이머 미시작
    10. boot_delay_missing — ECU 리셋 뒤 잠금 타이머 소실(NVM 누락)
    11. s3_timeout_not_reverted — S3 유휴 5 s 만료 뒤 Extended 세션 유지
    12. security_not_reset_on_session_change — 세션 전환 시 보안 레벨 미초기화
    13. nrc_mapping_error — 3회째 잘못된 키에 0x36 대신 0x35
    14. seed_low_entropy_weak_prng — 8비트 카운터 시드(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·진단 스택이 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/uds_security_access/security_sim.py \\
        --json reports/vehicle-sw-udssecurity15/run.json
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

from experiments.vehicle_sw.uds_security_access.uds_security import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BOOT_MS,
    DEFAULT_TRIALS,
    DELAY_TIMER_MS,
    DID_CALIBRATION,
    DOMAIN_ORDER,
    DUMMY_KEY,
    EARLY_RELEASE_MS,
    EMPTY_FAULTS,
    EVENT_BOOT,
    EVENT_DELAY_EXPIRED,
    EVENT_S3_REVERT,
    FAULT_LABELS,
    FIXED_SEED,
    LEVEL_FOR_SUBFUNCTION,
    MAX_ATTEMPTS,
    NRC_CONDITIONS_NOT_CORRECT,
    NRC_EXCEED_NUMBER_OF_ATTEMPTS,
    NRC_INCORRECT_LENGTH,
    NRC_INVALID_KEY,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_REQUEST_SEQUENCE_ERROR,
    NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED,
    NRC_SECURITY_ACCESS_DENIED,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SERVICE_NOT_SUPPORTED_IN_SESSION,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION,
    S3_TIMEOUT_MS,
    SID_ECU_RESET,
    SID_SECURITY_ACCESS,
    SID_SESSION_CONTROL,
    SID_TESTER_PRESENT,
    SID_WRITE_DATA,
    SIM_END_MS,
    SUB_KEY_L1,
    SUB_KEY_L2,
    SUB_SEED_L1,
    SUB_SEED_L2,
    SUB_SESSION_DEFAULT,
    SUB_SESSION_EXTENDED,
    SUB_SESSION_PROGRAMMING,
    TICK_MS,
    WRITE_DATA_LEN,
    ZERO_SEED,
    Exchange,
    Response,
    SecurityEcu,
    SecurityMonitor,
    SeedSource,
    Session,
    compute_key,
    fault_code_hex,
    hex_bytes,
    key_to_bytes,
    wrong_key,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #15: UDS SecurityAccess 세션·잠금 타이머"
EXPERIMENT = "vehicle_sw/uds_security_access"

#: 결함 스위치는 0 ms(부팅 직후)부터 켜진 채 시작해 시나리오별 복구 시각에 끈다.
FAULT_START_MS = 0

MASK64 = 0xFFFFFFFFFFFFFFFF

#: 보호 쓰기(0x2E) 페이로드(합성 캘리브레이션 블록 8바이트).
WRITE_PAYLOAD = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08])
WRITE_REQUEST = (
    bytes([SID_WRITE_DATA, DID_CALIBRATION >> 8, DID_CALIBRATION & 0xFF])
    + WRITE_PAYLOAD
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_diagnostic_flow",
    "normal_nrc_edge_cases",
    "normal_keepalive_and_nvm_cycle",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_diagnostic_flow": (
        "기본 진단 흐름(세션 전환·레벨 1·2 잠금 해제·잠금 10 s·S3 복귀)"
    ),
    "normal_nrc_edge_cases": "NRC 경계 프로브(13종 부정 응답 코드 정상 매핑)",
    "normal_keepalive_and_nvm_cycle": (
        "TesterPresent 유지 + 잠금 중 리셋(NVM 보존) + 만료 뒤 잠금 해제"
    ),
}


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


# ── 테스터 스크립트 ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TesterStep:
    """테스터가 시각 t 에 보내는 요청 1건."""

    t: int
    kind: str
    arg: int | None = None
    raw: bytes = b""


def _base_script() -> tuple[TesterStep, ...]:
    """모든 결함 시나리오가 함께 쓰는 기본 진단 스크립트(19 s)."""
    return (
        TesterStep(0, "session", SUB_SESSION_EXTENDED),
        TesterStep(100, "req_seed", 1),
        TesterStep(200, "send_key_ok", 1),
        TesterStep(300, "write"),
        TesterStep(400, "req_seed", 1),
        TesterStep(500, "session", SUB_SESSION_PROGRAMMING),
        TesterStep(600, "req_seed", 2),
        TesterStep(700, "send_key_ok", 2),
        TesterStep(800, "write"),
        TesterStep(900, "session", SUB_SESSION_EXTENDED),
        TesterStep(1000, "session", SUB_SESSION_PROGRAMMING),
        TesterStep(1050, "send_key_stored", 1),
        TesterStep(1100, "write"),
        TesterStep(1200, "req_seed", 1),
        TesterStep(1300, "send_key_wrong", 1),
        TesterStep(1400, "req_seed", 1),
        TesterStep(1500, "send_key_wrong", 1),
        TesterStep(1600, "req_seed", 1),
        TesterStep(1700, "send_key_wrong", 1),
        TesterStep(1800, "req_seed", 1),
        TesterStep(2000, "tester_present"),
        TesterStep(2500, "reset"),
        TesterStep(2700, "session", SUB_SESSION_EXTENDED),
        TesterStep(2800, "req_seed", 1),
        TesterStep(4000, "tester_present"),
        TesterStep(6000, "tester_present"),
        TesterStep(8000, "tester_present"),
        TesterStep(10000, "tester_present"),
        TesterStep(11000, "req_seed", 1),
        TesterStep(12000, "req_seed", 1),
        TesterStep(12100, "send_key_ok", 1),
        TesterStep(12200, "write"),
        TesterStep(17400, "write"),
        TesterStep(17500, "session", SUB_SESSION_EXTENDED),
        TesterStep(17600, "write"),
        TesterStep(17700, "req_seed", 1),
        TesterStep(17800, "send_key_ok", 1),
        TesterStep(17900, "write"),
        TesterStep(18000, "session", SUB_SESSION_DEFAULT),
        TesterStep(18100, "req_seed", 1),
        TesterStep(18200, "session", SUB_SESSION_EXTENDED),
        TesterStep(18300, "write"),
        TesterStep(18350, "send_key_stored", 1),
        TesterStep(18400, "req_seed", 1),
        TesterStep(18500, "send_key_ok", 1),
        TesterStep(18600, "write"),
        TesterStep(18800, "session", SUB_SESSION_DEFAULT),
        TesterStep(18900, "req_seed", 1),
    )


def _nrc_edge_script() -> tuple[TesterStep, ...]:
    """정상 갈래 2 — 모든 부정 응답 코드(11·12·13·22·24·31·33·35·7F)를 정상 경로로."""
    return (
        TesterStep(0, "req_seed", 1),
        TesterStep(100, "session", SUB_SESSION_EXTENDED),
        TesterStep(200, "session", SUB_SESSION_PROGRAMMING),
        TesterStep(300, "send_key_stored", 1),
        TesterStep(400, "req_seed", 2),
        TesterStep(500, "raw", raw=bytes([0x27, 0x07])),
        TesterStep(600, "raw", raw=bytes([0x27, 0x01, 0x00])),
        TesterStep(700, "raw", raw=bytes([0x27, 0x02, 0x11, 0x22])),
        TesterStep(800, "write"),
        TesterStep(900, "raw", raw=bytes([0x99, 0x00])),
        TesterStep(1000, "req_seed", 1),
        TesterStep(1100, "send_key_ok", 1),
        TesterStep(1200, "write"),
        TesterStep(1300, "session", SUB_SESSION_PROGRAMMING),
        TesterStep(1400, "req_seed", 2),
        TesterStep(1500, "send_key_ok", 2),
        TesterStep(1600, "write"),
        TesterStep(1700, "session", SUB_SESSION_DEFAULT),
        TesterStep(1800, "session", SUB_SESSION_EXTENDED),
        TesterStep(1900, "write"),
        TesterStep(2000, "req_seed", 1),
        TesterStep(2100, "send_key_wrong", 1),
        TesterStep(2200, "req_seed", 1),
        TesterStep(2300, "send_key_ok", 1),
        TesterStep(2400, "write"),
        TesterStep(2500, "session", SUB_SESSION_DEFAULT),
        TesterStep(2600, "req_seed", 1),
        TesterStep(2700, "raw", raw=bytes([SID_SESSION_CONTROL, 0x09])),
        TesterStep(2800, "raw", raw=bytes([SID_TESTER_PRESENT, 0x01])),
        TesterStep(2900, "tester_present"),
        TesterStep(3000, "session", SUB_SESSION_EXTENDED),
        TesterStep(3100, "raw", raw=bytes([SID_WRITE_DATA, 0x12])),
        TesterStep(
            3200,
            "raw",
            raw=bytes([SID_WRITE_DATA, 0xFF, 0xFF]) + bytes(WRITE_DATA_LEN),
        ),
        TesterStep(3300, "raw", raw=bytes([SID_ECU_RESET, 0x02])),
        TesterStep(3400, "raw", raw=bytes([SID_SESSION_CONTROL])),
    )


def _keepalive_script() -> tuple[TesterStep, ...]:
    """정상 갈래 3 — TesterPresent 유지·잠금 중 리셋(NVM 보존)·만료 뒤 해제."""
    return (
        TesterStep(0, "session", SUB_SESSION_EXTENDED),
        TesterStep(100, "req_seed", 1),
        TesterStep(200, "send_key_ok", 1),
        TesterStep(300, "write"),
        TesterStep(400, "session", SUB_SESSION_PROGRAMMING),
        TesterStep(500, "session", SUB_SESSION_EXTENDED),
        TesterStep(600, "req_seed", 1),
        TesterStep(700, "send_key_wrong", 1),
        TesterStep(800, "req_seed", 1),
        TesterStep(900, "send_key_wrong", 1),
        TesterStep(1000, "req_seed", 1),
        TesterStep(1100, "send_key_wrong", 1),
        TesterStep(1200, "req_seed", 1),
        TesterStep(2000, "tester_present"),
        TesterStep(4000, "tester_present"),
        TesterStep(5000, "reset"),
        TesterStep(5200, "session", SUB_SESSION_EXTENDED),
        TesterStep(5300, "req_seed", 1),
        TesterStep(6000, "tester_present"),
        TesterStep(8000, "tester_present"),
        TesterStep(10000, "tester_present"),
        TesterStep(10800, "req_seed", 1),
        TesterStep(11200, "req_seed", 1),
        TesterStep(11300, "send_key_ok", 1),
        TesterStep(11400, "write"),
    )


#: 시나리오별 테스터 스크립트 변형.
#:  · wrong_key_steps — 정상 키 자리를 일부러 틀린 키로 바꾼다(키 검증 우회).
#:  · skip_steps — 리플레이가 수용된 뒤의 재시도 단계를 건너뛴다.
SCRIPT_VARIANTS: dict[str, dict[str, frozenset[int]]] = {
    "key_verify_bypass": {
        "wrong_key_steps": frozenset({200}),
        "skip_steps": frozenset(),
    },
    "seed_replay_accepted": {
        "wrong_key_steps": frozenset(),
        "skip_steps": frozenset({18400, 18500}),
    },
}


def script_for(spec: ScenarioSpec) -> tuple[TesterStep, ...]:
    """시나리오(변형 포함) 테스터 스크립트."""
    variant = SCRIPT_VARIANTS.get(spec.key)
    base = _base_script()
    if variant is None:
        return base
    wrong_steps = variant["wrong_key_steps"]
    skip_steps = variant["skip_steps"]
    out: list[TesterStep] = []
    for step in base:
        if step.t in skip_steps:
            continue
        if step.t in wrong_steps and step.kind == "send_key_ok":
            step = TesterStep(step.t, "send_key_wrong", step.arg)
        out.append(step)
    return tuple(out)


class Tester:
    """진단 테스터 — 응답에서 시드·키를 기억해 다음 요청을 만든다."""

    def __init__(self) -> None:
        self.last_seed: dict[int, int | None] = {1: None, 2: None}
        self.last_key: dict[int, int | None] = {1: None, 2: None}

    def build_request(self, step: TesterStep) -> bytes:
        kind = step.kind
        if kind == "raw":
            return step.raw
        if kind == "session":
            return bytes([SID_SESSION_CONTROL, int(step.arg or 0)])
        if kind == "req_seed":
            sub = SUB_SEED_L1 if step.arg == 1 else SUB_SEED_L2
            return bytes([SID_SECURITY_ACCESS, sub])
        if kind == "send_key_ok":
            return self._send_key(step.arg or 1, wrong=False)
        if kind == "send_key_wrong":
            return self._send_key(step.arg or 1, wrong=True)
        if kind == "send_key_stored":
            level = step.arg or 1
            key = self.last_key[level]
            sub = SUB_KEY_L1 if level == 1 else SUB_KEY_L2
            value = DUMMY_KEY if key is None else key
            return bytes([SID_SECURITY_ACCESS, sub]) + key_to_bytes(value)
        if kind == "write":
            return WRITE_REQUEST
        if kind == "reset":
            return bytes([SID_ECU_RESET, 0x01])
        if kind == "tester_present":
            return bytes([SID_TESTER_PRESENT, 0x00])
        raise ValueError(f"unknown tester step kind: {kind}")

    def _send_key(self, level: int, *, wrong: bool) -> bytes:
        seed = self.last_seed[level]
        sub = SUB_KEY_L1 if level == 1 else SUB_KEY_L2
        if seed is None:
            value = DUMMY_KEY
        else:
            value = compute_key(seed, level)
            if wrong:
                value = wrong_key(value)
        return bytes([SID_SECURITY_ACCESS, sub]) + key_to_bytes(value)

    def observe(self, raw_request: bytes, response: Response) -> None:
        """응답을 보고 시드·키 기억을 갱신한다."""
        if not response.positive or response.sid != SID_SECURITY_ACCESS:
            return
        sub = response.sub
        if sub in (SUB_SEED_L1, SUB_SEED_L2) and response.seed is not None:
            level = 1 if sub == SUB_SEED_L1 else 2
            self.last_seed[level] = response.seed
        elif sub in (SUB_KEY_L1, SUB_KEY_L2) and len(raw_request) >= 6:
            level = 1 if sub == SUB_KEY_L1 else 2
            self.last_key[level] = int.from_bytes(raw_request[2:6], "big")


# ── 시나리오 명세 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioSpec:
    """SecurityAccess 시나리오 한 종의 계약 메타데이터."""

    key: str
    label: str
    family: str
    fault_start_ms: int
    fault_end_ms: int
    expected_reasons: tuple[str, ...]
    expected_affected: tuple[str, ...]
    detect_expected: bool = True
    limitation: bool = False
    description: str = ""


SCENARIO_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="unauthorized_programming_session",
        label="잠금 상태에서 Programming 세션 전환 수용 → 미인가 세션",
        family="access_control",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1100,
        expected_reasons=("unauthorized_session",),
        expected_affected=("ACCESS",),
        description=(
            "0 ms 부터 1100 ms 까지 0x10 0x02(Programming 전환)의 레벨 1 잠금 해제 "
            "전제 검사가 빠진다. 1000 ms 잠금 상태(레벨 1 미해제)에서 Programming "
            "전환이 긍정 응답(0x50 0x02)으로 수용되고, 감독관이 미인가 세션 전환을 "
            "기록한다. 리셋(2600 ms 재기동)이 세션을 Default 로 되돌려 복구된다."
        ),
    ),
    ScenarioSpec(
        key="protected_write_without_unlock",
        label="잠금 상태 보호 쓰기(0x2E) 수용 → 미인가 서비스",
        family="access_control",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1200,
        expected_reasons=("unauthorized_service",),
        expected_affected=("ACCESS",),
        description=(
            "0~1200 ms 보호 쓰기 0x2E 의 보안 레벨 검사가 빠진다. 1100 ms 잠금 "
            "상태에서 DID 0x1234 쓰기가 긍정 응답(0x6E 12 34)으로 수용되고 감독관이 "
            "미인가 서비스를 기록한다. 이후 요청은 정상 검사를 다시 받는다."
        ),
    ),
    ScenarioSpec(
        key="seed_fixed_constant",
        label="requestSeed 가 상수 시드(5A5A5A5A)를 반복 → 시드 재사용",
        family="seed_key",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=11700,
        expected_reasons=("seed_reuse",),
        expected_affected=("AUTH",),
        description=(
            "0~11700 ms requestSeed 가 난수 대신 상수 5A5A5A5A 를 돌려준다. 레벨 1 "
            "첫 시드(100 ms)는 그대로 키로 통과하지만, 잠금 3회 실패 구간의 1200 ms "
            "재요청에서 직전과 같은 시드가 다시 나와 감독관이 시드 재사용을 기록한다."
            "잠금 타이머 만료 뒤(12000 ms) 새 난수 시드로 복구된다."
        ),
    ),
    ScenarioSpec(
        key="seed_replay_accepted",
        label="소진된 시드·키 쌍 재전송 수용 → 시드 재사용(리플레이)",
        family="seed_key",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=18400,
        expected_reasons=("seed_replay_accepted",),
        expected_affected=("AUTH",),
        description=(
            "0~18400 ms 마지막으로 성공했던 시드·키 쌍을 새 requestSeed 없이 다시 "
            "받아준다. 세션 리셋 뒤 새 시드 요청 없이 보내는 리플레이 프로브 "
            "(1050 ms·18350 ms)가 모두 긍정 응답(0x67 0x02)으로 수용돼 감독관이 "
            "리플레이를 기록한다. 1050 ms 수용으로 레벨 1 이 풀린 채 남아 1200~1800 "
            "ms 요청이 0값 시드와 0x24 로 흐르지만 추가 위반은 없다. 18800 ms 세션 "
            "전환에서 복구된다."
        ),
    ),
    ScenarioSpec(
        key="key_verify_bypass",
        label="틀린 키를 수용 → 키 검증 우회",
        family="seed_key",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=250,
        expected_reasons=("key_verify_bypass",),
        expected_affected=("AUTH",),
        description=(
            "0~250 ms sendKey 가 키 비교 없이 모두 긍정 응답한다. 테스터가 200 ms "
            "레벨 1 해제에서 일부러 틀린 키를 보내고, 그 키가 수용돼 감독관이 키 검증 "
            "우회를 기록한다. 500 ms 세션 전환이 보안 레벨을 초기화해 복구된다."
        ),
    ),
    ScenarioSpec(
        key="attempt_counter_not_incremented",
        label="잘못된 키에 시도 카운터 미증가 → 잠금 미시작",
        family="lockout_timer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1800,
        expected_reasons=("attempt_counter_not_incremented",),
        expected_affected=("LOCKOUT",),
        description=(
            "0~1800 ms 잘못된 키에 0x35 는 돌려주면서 실패 시도 카운터를 올리지 "
            "않는다. 1300·1500·1700 ms 세 번의 잘못된 키가 모두 0x35 로 끝나 0x36과 "
            "잠금 타이머가 시작되지 않고, 감독관이 카운터 미증가를 기록한다. 12100 ms "
            "정상 금 해제가 카운터를 초기화해 복구된다."
        ),
    ),
    ScenarioSpec(
        key="attempt_counter_reset_on_request",
        label="requestSeed 마다 시도 카운터 리셋 → 무제한 대입",
        family="lockout_timer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1800,
        expected_reasons=("attempt_counter_reset_early",),
        expected_affected=("LOCKOUT",),
        description=(
            "0~1800 ms requestSeed 를 받을 때마다 실패 시도 카운터를 0 으로 되돌린다. "
            "1400·1600 ms 새 시드 요청에서 카운터가 1→0 으로 성공·만료 없이 어가 "
            "감독관이 조기 리셋을 기록한다. 카운터가 1을 넘지 못해 잠금이 시작되지 "
            "않고, 12100 ms 정상 잠금 해제에서 복구된다."
        ),
    ),
    ScenarioSpec(
        key="delay_timer_early_release",
        label="잠금 타이머 10 s → 1 s 조기 해제 → 2.8 s 만에 재시도 허용",
        family="lockout_timer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=2800,
        expected_reasons=("delay_timer_early_release",),
        expected_affected=("LOCKOUT",),
        description=(
            "0~2800 ms 잠금 타이머 길이가 10,000 ms 대신 1,000 ms 로 설정된다. "
            "1700 ms 0x36 뒤 첫 시도(1800 ms)는 0x37 로 막히지만 2700 ms 에 타이머가 "
            "먼저 만료돼 2800 ms 재요청이 시드를 받고, 11000 ms 재요청도 시드를 "
            "받는다. 감독관은 10,000 ms 창 안의 0x37 아닌 응답을 조기 해제로 기록한다."
        ),
    ),
    ScenarioSpec(
        key="delay_timer_not_started",
        label="0x36 초과 응답 뒤 잠금 타이머 미시작 → 즉시 재시도 허용",
        family="lockout_timer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1750,
        expected_reasons=("delay_timer_missing",),
        expected_affected=("LOCKOUT",),
        description=(
            "0~1750 ms 3회째 잘못된 키에 0x36 은 돌려주지만 잠금 타이머를 시작하지 "
            "않는다. 감독관은 1700 ms 0x36 교환에서 ECU 에 잠금이 걸려 있지 않은 것을 "
            "보고 누락을 기록한다. 타이머가 없어 1800 ms 부터 재요청이 시드를 받고, "
            "12100 ms 정상 해제에서 복구된다."
        ),
    ),
    ScenarioSpec(
        key="boot_delay_missing",
        label="ECU 리셋 뒤 잠금 타이머 소실 → 재기동 직후 시드 발급",
        family="lockout_timer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=2700,
        expected_reasons=("boot_delay_missing",),
        expected_affected=("LOCKOUT",),
        description=(
            "0~2700 ms ECU 리셋(0x11) 재기동이 잠금 타이머를 비휘발성 메모리에서 "
            "지운다. 1700 ms 0x36 으로 11700 ms 까지 잠긴 상태에서 2500 ms 리셋 뒤 "
            "2600 ms 재기동 완료 시점에 타이머가 사라진 것을 감독관이 기록하고, "
            "2800 ms 재요청이 시드를 받는다."
        ),
    ),
    ScenarioSpec(
        key="s3_timeout_not_reverted",
        label="S3 유휴 5 s 만료 뒤 Extended 세션 유지 → 잠금 해제 상태 잔존",
        family="session_state",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=17300,
        expected_reasons=("s3_timeout_not_reverted",),
        expected_affected=("SESSION",),
        description=(
            "0~17300 ms S3 세션 유지 타이머가 꺼져 있다. 12200 ms 이후 유휴가 "
            "5000 ms 를 넘긴 17200 ms 에도 Extended 세션과 레벨 1 잠금 해제가 그대로 "
            "남아 감독관이 미복귀를 기록한다. 17400 ms 첫 요청을 계기로 Default 로 "
            "되돌아가고 17500 ms 세션 전환에서 복구된다."
        ),
    ),
    ScenarioSpec(
        key="security_not_reset_on_session_change",
        label="세션 전환 시 보안 레벨 미초기화 → Programming 으로 레벨 1 잔존",
        family="session_state",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=550,
        expected_reasons=("security_not_reset_on_session_change",),
        expected_affected=("ACCESS",),
        description=(
            "0~550 ms 세션 전환(긍정 0x10)이 보안 레벨을 초기화하지 않는다. 500 ms "
            "Extended→Programming 전환 뒤에도 레벨 1 잠금 해제가 남아 감독관이 "
            "미초기화를 기록한다. 900 ms Extended 복귀 때 정상 초기화가 이뤄져 "
            "복구된다."
        ),
    ),
    ScenarioSpec(
        key="nrc_mapping_error",
        label="3회째 잘못된 키에 0x36 대신 0x35 → NRC 매핑 오답",
        family="nrc_mapping",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=1750,
        expected_reasons=("nrc_mapping_error",),
        expected_affected=("NRC",),
        description=(
            "0~1750 ms 시도 한도(3회)를 채운 잘못된 키에 0x36(시도 횟수 초과) 대신 "
            "0x35(잘못된 키)를 돌려준다. 잠금 타이머 자체는 정상 시작돼 1800 ms "
            "요청은 0x37 로 막힌다. 감독관은 카운터가 3에 닿은 교환에서 0x35 를 보고 "
            "NRC 매핑 오답을 기록하고, 2600 ms 재기동이 래치를 해소한다."
        ),
    ),
    ScenarioSpec(
        key="seed_low_entropy_weak_prng",
        label="8비트 카운터 시드(엔트로피 8비트) → 탐지 없음(의도된 한계)",
        family="limitation",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=SIM_END_MS,
        expected_reasons=("seed_reuse",),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
        description=(
            "0~19000 ms 시드가 0x00000001, 0x00000002, … 8비트 카운터로만 나온다. "
            "매번 다른 값이라 seed_reuse 에 걸리지 않고 키 검증·카운터·잠금 타이머·"
            "S3·NRC 도 모두 정상 규칙을 따른다 — 상태 불변식 감독관은 엔트로피 "
            "결함을 볼 수 없다(탐지 0/200)."
        ),
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIO_SPECS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIO_SPECS)

#: 시나리오 키 → 결함 스위치 집합.
SCENARIO_FAULTS: dict[str, frozenset[str]] = {
    "unauthorized_programming_session": frozenset(
        {"skip_programming_precondition"}
    ),
    "protected_write_without_unlock": frozenset({"skip_write_authorization"}),
    "seed_fixed_constant": frozenset({"fixed_seed"}),
    "seed_replay_accepted": frozenset({"replay_accept"}),
    "key_verify_bypass": frozenset({"accept_any_key"}),
    "attempt_counter_not_incremented": frozenset({"counter_no_increment"}),
    "attempt_counter_reset_on_request": frozenset(
        {"counter_reset_on_seed_request"}
    ),
    "delay_timer_early_release": frozenset({"short_delay"}),
    "delay_timer_not_started": frozenset({"delay_not_started"}),
    "boot_delay_missing": frozenset({"boot_clears_delay"}),
    "s3_timeout_not_reverted": frozenset({"s3_disabled"}),
    "security_not_reset_on_session_change": frozenset(
        {"no_reset_on_session_change"}
    ),
    "nrc_mapping_error": frozenset({"nrc_exceed_as_invalid_key"}),
    "seed_low_entropy_weak_prng": frozenset({"weak_seed"}),
}


# ── 공통 도구 ────────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & MASK64


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return (
        base_seed * 2_000_003 + (900 + family_idx) * 97_409 + trial * 7_919 + 0x5EED
    ) & MASK64


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("median of empty sequence")
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (float(ordered[mid - 1]) + float(ordered[mid])) / 2.0


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 구간(%) — 0/0 은 (0.0, 100.0)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total) / denom
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    if successes == 0:
        lo = 0.0
    if successes == total:
        hi = 1.0
    return round(lo * 100.0, 4), round(hi * 100.0, 4)


def wilson_upper_pct(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


def _stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {
        "median": round(median(values), 1),
        "min": round(float(min(values)), 1),
        "max": round(float(max(values)), 1),
    }


# ── 시나리오 1회 시뮬레이션 ──────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """1회 시뮬레이션 — 틱 0..SIM_END_MS, 10 ms 단위."""
    key = spec.key if inject else None
    fault_set = SCENARIO_FAULTS[key] if key is not None else EMPTY_FAULTS
    f_start = spec.fault_start_ms
    f_end = spec.fault_end_ms

    seed_source = SeedSource((seed ^ 0x5DEECE66D) & MASK64)
    ecu = SecurityEcu(seed_source)
    monitor = SecurityMonitor()
    tester = Tester()
    steps = script_for(spec)
    by_t: dict[int, TesterStep] = {s.t: s for s in steps}

    trace: list[dict[str, Any]] = []
    exchange_count = 0
    s3_reverts = 0
    boots = 0
    delay_expiries = 0

    for t in range(0, SIM_END_MS, TICK_MS):
        faults = (
            fault_set if (inject and f_start <= t < f_end) else EMPTY_FAULTS
        )
        events = ecu.advance(t, faults)
        if events & EVENT_BOOT:
            boots += 1
            monitor.on_boot(t, ecu)
            if collect_trace:
                trace.append({"t": t, "kind": "boot", "detail": "reboot"})
        if events & EVENT_DELAY_EXPIRED:
            delay_expiries += 1
            monitor.on_delay_expired(t)
            if collect_trace:
                trace.append(
                    {"t": t, "kind": "transition", "detail": "delay_expired"}
                )
        if events & EVENT_S3_REVERT:
            s3_reverts += 1
            if collect_trace:
                trace.append(
                    {"t": t, "kind": "transition", "detail": "s3_revert"}
                )
        monitor.on_tick(t, ecu)

        step = by_t.get(t)
        if step is None:
            continue
        raw = tester.build_request(step)
        before = ecu.snapshot()
        response = ecu.handle(t, raw, faults)
        after = ecu.snapshot()
        tester.observe(raw, response)
        exchange_count += 1
        ex = Exchange(
            t=t, request=raw, response=response, before=before, after=after
        )
        flags_before = len(monitor.fault_log)
        monitor.observe(ex)
        if collect_trace:
            trace.append(
                {
                    "t": t,
                    "kind": "exchange",
                    "detail": f"{hex_bytes(raw)} -> {response.hex_text()}",
                }
            )
            for when, kind in monitor.fault_log[flags_before:]:
                trace.append(
                    {"t": when, "kind": "fault", "detail": kind}
                )

    if collect_trace:
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

    # ── 집계 ──
    seen_reasons = tuple(sorted(monitor.fault_times))
    detected = all(r in monitor.fault_times for r in spec.expected_reasons)

    first_event_t = (
        min(when for when, _kind in monitor.fault_log)
        if monitor.fault_log
        else None
    )
    last_event_t = (
        max(when for when, _kind in monitor.fault_log)
        if monitor.fault_log
        else None
    )
    first_lat = first_event_t - f_start if first_event_t is not None else None
    detection_lat = (
        max(monitor.fault_times[r] for r in spec.expected_reasons) - f_start
        if detected
        else None
    )

    domains = monitor.active_domains()
    blast_radius = len(domains)
    isolated = set(domains) <= set(spec.expected_affected)

    if monitor.fault_log:
        if monitor.latched:
            recovered = False
            recovery_time: int | None = None
            recovery_latency: int | None = None
        elif last_event_t is not None and monitor.latched_cleared_t is not None:
            rt = max(
                last_event_t + ANOMALY_LATCH_MS, monitor.latched_cleared_t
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

    raw_out: dict[str, Any] = {
        "key": spec.key,
        "detected": detected,
        "seen_reasons": list(seen_reasons),
        "reason_times": dict(monitor.fault_times),
        "extra_reasons": sorted(
            set(seen_reasons) - set(spec.expected_reasons)
        ),
        "first_detection_latency_ms": first_lat,
        "detection_latency_ms": detection_lat,
        "affected_domains": list(domains),
        "blast_radius": blast_radius,
        "isolated": isolated,
        "recovered": recovered,
        "recovery_time_ms": recovery_time,
        "recovery_latency_ms": recovery_latency,
        "last_event_time_ms": last_event_t,
        "event_count": len(monitor.fault_log),
        "fault_counts": dict(sorted(monitor.fault_counts.items())),
        "exchanges": exchange_count,
        "writes_accepted": ecu.write_count,
        "unlocks": ecu.unlock_count,
        "seed_issues": ecu.seed_issues,
        "resets": ecu.reset_count,
        "boots": boots,
        "s3_reverts": s3_reverts,
        "delay_expiries": delay_expiries,
        "final_session": int(ecu.session),
        "final_unlocked": list(sorted(ecu.unlocked)),
        "final_attempt_counter": ecu.attempt_counter,
        "final_delay_active": ecu.delay_expiry is not None,
        "final_did_hex": ecu.did_value.hex().upper(),
        "fault_start_ms": f_start,
        "fault_end_ms": f_end,
    }
    if collect_trace:
        raw_out["trace"] = trace
    return raw_out


def _digest_of(raw: dict[str, Any]) -> str:
    payload = {
        "detected": raw["detected"],
        "reason_times": raw["reason_times"],
        "first_detection_latency_ms": raw["first_detection_latency_ms"],
        "detection_latency_ms": raw["detection_latency_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "affected_domains": raw["affected_domains"],
        "exchanges": raw["exchanges"],
        "writes_accepted": raw["writes_accepted"],
        "unlocks": raw["unlocks"],
        "final_session": raw["final_session"],
        "final_did_hex": raw["final_did_hex"],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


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
        "final_session": raw["final_session"],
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
        return _stats([r[key] for r in results if r[key] is not None])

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
    for d in DOMAIN_ORDER:
        if any(d in r["affected_domains"] for r in results):
            domains_union.append(d)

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
        "detection_rate_pct": round(100.0 * detected / trials, 4)
        if trials
        else 0.0,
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
        "writes_accepted": _stats([r["writes_accepted"] for r in results]),
        "unlocks": _stats([r["unlocks"] for r in results]),
        "seed_issues": _stats([r["seed_issues"] for r in results]),
        "resets": _stats([r["resets"] for r in results]),
        "boots": _stats([r["boots"] for r in results]),
        "s3_reverts": _stats([r["s3_reverts"] for r in results]),
        "delay_expiries": _stats([r["delay_expiries"] for r in results]),
        "final_sessions": sorted({r["final_session"] for r in results}),
        "final_unlocked": [
            list(v)
            for v in sorted({tuple(r["final_unlocked"]) for r in results})
        ],
        "control_trials": len(controls),
        "control_false_alarms": sum(1 for c in controls if c["false_alarm"]),
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    if family == "normal_nrc_edge_cases":
        steps = _nrc_edge_script()
    elif family == "normal_keepalive_and_nvm_cycle":
        steps = _keepalive_script()
    else:
        steps = _base_script()

    seed_source = SeedSource((seed ^ 0x5DEECE66D) & MASK64)
    ecu = SecurityEcu(seed_source)
    monitor = SecurityMonitor()
    tester = Tester()
    by_t: dict[int, TesterStep] = {s.t: s for s in steps}

    exchange_count = 0
    nrc_hist: dict[int, int] = {}
    positives = 0
    s3_reverts = 0
    boots = 0

    for t in range(0, SIM_END_MS, TICK_MS):
        events = ecu.advance(t, EMPTY_FAULTS)
        if events & EVENT_BOOT:
            boots += 1
            monitor.on_boot(t, ecu)
        if events & EVENT_DELAY_EXPIRED:
            monitor.on_delay_expired(t)
        if events & EVENT_S3_REVERT:
            s3_reverts += 1
        monitor.on_tick(t, ecu)
        step = by_t.get(t)
        if step is None:
            continue
        raw = tester.build_request(step)
        before = ecu.snapshot()
        response = ecu.handle(t, raw, EMPTY_FAULTS)
        after = ecu.snapshot()
        tester.observe(raw, response)
        exchange_count += 1
        monitor.observe(
            Exchange(
                t=t, request=raw, response=response, before=before, after=after
            )
        )
        if response.positive:
            positives += 1
        elif response.nrc is not None:
            nrc_hist[response.nrc] = nrc_hist.get(response.nrc, 0) + 1

    reasons = sorted(monitor.fault_times)
    false_alarm = bool(reasons) or bool(monitor.fault_counts)
    return {
        "family": family,
        "false_alarm": false_alarm,
        "exchanges": exchange_count,
        "positives": positives,
        "nrc_hist": {f"{k:02X}": v for k, v in sorted(nrc_hist.items())},
        "writes_accepted": ecu.write_count,
        "unlocks": ecu.unlock_count,
        "seed_issues": ecu.seed_issues,
        "resets": ecu.reset_count,
        "boots": boots,
        "s3_reverts": s3_reverts,
        "final_session": int(ecu.session),
        "final_unlocked": list(sorted(ecu.unlocked)),
        "final_attempt_counter": ecu.attempt_counter,
        "final_delay_active": ecu.delay_expiry is not None,
        "final_did_hex": ecu.did_value.hex().upper(),
        "reasons": reasons,
    }


def _summarize_normal(
    family: str, runs: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    trials = len(runs)
    false_alarms = sum(1 for r in runs if r["false_alarm"])
    nrc_totals: dict[str, int] = {}
    for run in runs:
        for code, count in run["nrc_hist"].items():
            nrc_totals[code] = nrc_totals.get(code, 0) + count
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "exchanges_total": sum(r["exchanges"] for r in runs),
        "exchanges_per_trial": _stats([r["exchanges"] for r in runs]),
        "positives_total": sum(r["positives"] for r in runs),
        "nrc_hist_total": dict(sorted(nrc_totals.items())),
        "writes_accepted_total": sum(r["writes_accepted"] for r in runs),
        "unlocks_total": sum(r["unlocks"] for r in runs),
        "seed_issues_total": sum(r["seed_issues"] for r in runs),
        "resets_total": sum(r["resets"] for r in runs),
        "boots_total": sum(r["boots"] for r in runs),
        "s3_reverts_total": sum(r["s3_reverts"] for r in runs),
        "final_sessions": sorted({r["final_session"] for r in runs}),
        "final_unlocked": [
            list(v)
            for v in sorted({tuple(r["final_unlocked"]) for r in runs})
        ],
        "final_delay_active": sorted({r["final_delay_active"] for r in runs}),
        "final_attempt_counter": sorted(
            {r["final_attempt_counter"] for r in runs}
        ),
        "final_did_hex": sorted({r["final_did_hex"] for r in runs}),
    }


def run_normal_suite(normal_trials: int = DEFAULT_TRIALS) -> dict[str, Any]:
    families: dict[str, Any] = {}
    all_runs: list[dict[str, Any]] = []
    for f_idx, family in enumerate(NORMAL_FAMILIES):
        runs = [
            _simulate_normal(family, _normal_seed(BASE_SEED, f_idx, trial))
            for trial in range(normal_trials)
        ]
        all_runs.extend(runs)
        families[family] = _summarize_normal(family, runs)
    trials = len(all_runs)
    false_alarms = sum(1 for r in all_runs if r["false_alarm"])
    return {
        "families": families,
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": round(100.0 * false_alarms / trials, 4)
        if trials
        else 0.0,
        "wilson95_upper_pct": wilson_upper_pct(false_alarms, trials),
        "exchanges_total": sum(r["exchanges"] for r in all_runs),
        "positives_total": sum(r["positives"] for r in all_runs),
        "writes_accepted_total": sum(r["writes_accepted"] for r in all_runs),
        "unlocks_total": sum(r["unlocks"] for r in all_runs),
        "seed_issues_total": sum(r["seed_issues"] for r in all_runs),
        "resets_total": sum(r["resets"] for r in all_runs),
        "boots_total": sum(r["boots"] for r in all_runs),
        "s3_reverts_total": sum(r["s3_reverts"] for r in all_runs),
        "reasons": sorted({r for run in all_runs for r in run["reasons"]}),
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _advance_to(ecu: SecurityEcu, t_from: int, t_to: int) -> int:
    """틱 단위로 시간을 진행하며 발생한 이벤트 비트를 돌려준다."""
    events = 0
    for tt in range(t_from, t_to + 1, TICK_MS):
        events |= ecu.advance(tt, EMPTY_FAULTS)
    return events


def _brief(resp: Response, ecu: SecurityEcu, t: int) -> list[Any]:
    return [
        resp.positive,
        resp.nrc,
        int(ecu.session),
        sorted(ecu.unlocked),
        ecu.attempt_counter,
        ecu.delay_active(t),
    ]


def _key_request(level: int, key: int) -> bytes:
    sub = SUB_KEY_L1 if level == 1 else SUB_KEY_L2
    return bytes([SID_SECURITY_ACCESS, sub]) + key_to_bytes(key)


def _seed_request(level: int) -> bytes:
    return bytes([SID_SECURITY_ACCESS, SUB_SEED_L1 if level == 1 else SUB_SEED_L2])


def _security_script() -> dict[str, Any]:
    """고정 시드원 위의 정상 SecurityAccess 경계 스크립트."""
    ecu = SecurityEcu(SeedSource(0x5EED0015))
    trace: list[dict[str, Any]] = []
    seeds: list[str] = []

    def step(name: str, t: int, raw: bytes) -> Response:
        resp = ecu.handle(t, raw)
        trace.append({"step": name, "tuple": _brief(resp, ecu, t)})
        if resp.positive and resp.seed is not None and resp.seed != ZERO_SEED:
            seeds.append(f"{resp.seed:08X}")
        return resp

    step("req_seed_default", 0, _seed_request(1))
    step("session_extended", 100, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    r_seed1 = step("seed_l1", 200, _seed_request(1))
    key1 = compute_key(r_seed1.seed or 0, 1)
    step("key_l1_ok", 300, _key_request(1, key1))
    step("write_l1_ok", 400, WRITE_REQUEST)
    step("seed_l1_already_unlocked", 500, _seed_request(1))
    step(
        "session_programming",
        600,
        bytes([SID_SESSION_CONTROL, SUB_SESSION_PROGRAMMING]),
    )
    step("write_programming_locked", 700, WRITE_REQUEST)
    r_seed2 = step("seed_l2_in_programming", 800, _seed_request(2))
    key2 = compute_key(r_seed2.seed or 0, 2)
    step("key_l2_ok", 900, _key_request(2, key2))
    step("write_l2_ok", 1000, WRITE_REQUEST)
    step(
        "session_extended_reset",
        1100,
        bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]),
    )
    step(
        "session_programming_denied",
        1200,
        bytes([SID_SESSION_CONTROL, SUB_SESSION_PROGRAMMING]),
    )
    step("send_key_no_seed", 1300, _key_request(1, DUMMY_KEY))
    step("bad_subfunction", 1400, bytes([SID_SECURITY_ACCESS, 0x07]))
    step("bad_length_seed", 1500, bytes([SID_SECURITY_ACCESS, 0x01, 0x00]))
    step(
        "bad_length_key",
        1600,
        bytes([SID_SECURITY_ACCESS, 0x02, 0x11, 0x22]),
    )
    step("seed_l2_in_extended", 1700, _seed_request(2))
    r_seed3 = step("seed_l1_3", 1800, _seed_request(1))
    key3 = compute_key(r_seed3.seed or 0, 1)
    step("key_wrong_1", 1900, _key_request(1, wrong_key(key3)))
    r_seed4 = step("seed_l1_4", 2000, _seed_request(1))
    key4 = compute_key(r_seed4.seed or 0, 1)
    step("key_l1_ok_again", 2100, _key_request(1, key4))
    step("tester_present", 2200, bytes([SID_TESTER_PRESENT, 0x00]))
    step("unknown_service", 2300, bytes([0x99, 0x00]))
    step("session_default", 2400, bytes([SID_SESSION_CONTROL, SUB_SESSION_DEFAULT]))
    step("write_default", 2500, WRITE_REQUEST)
    r_after = ecu.handle(2600, _seed_request(1))

    return {
        "trace": trace,
        "seeds": seeds,
        "final": {
            "seed_default_nrc": trace[0]["tuple"][1],
            "last_request_default_nrc": r_after.nrc,
            "unlocked": sorted(ecu.unlocked),
            "writes": ecu.write_count,
            "seed_issues": ecu.seed_issues,
            "unlock_count": ecu.unlock_count,
        },
    }


def _delay_boundary_vectors() -> dict[str, Any]:
    """잠금 타이머 경계 — 0x36 뒤 9990 ms 는 0x37, 10000 ms 는 시드 발급."""
    ecu = SecurityEcu(SeedSource(0x5EED1502))
    ecu.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    t = 0
    wrong_nrcs: list[int | None] = []
    for _ in range(MAX_ATTEMPTS):
        t += 100
        seed_resp = ecu.handle(t, _seed_request(1))
        key = compute_key(seed_resp.seed or 0, 1)
        t += 100
        resp = ecu.handle(t, _key_request(1, wrong_key(key)))
        wrong_nrcs.append(resp.nrc)
    t_exceed = t
    expiry = ecu.delay_expiry
    # 유지 요청(TesterPresent)으로 S3 만료를 막으며 경계까지 진행한다.
    for keep in (2000, 4000, 6000, 8000):
        t_k = t_exceed + keep
        _advance_to(ecu, t, t_k)
        t = t_k
        ecu.handle(t, bytes([SID_TESTER_PRESENT, 0x00]))
    t_before = t_exceed + DELAY_TIMER_MS - TICK_MS
    _advance_to(ecu, t, t_before)
    resp_before = ecu.handle(t_before, _seed_request(1))
    counter_before = ecu.attempt_counter
    delay_still_active = ecu.delay_expiry is not None
    t_after = t_exceed + DELAY_TIMER_MS
    events_at = _advance_to(ecu, t_before, t_after)
    resp_after = ecu.handle(t_after, _seed_request(1))

    # 재기동 보존 — 잠금 중 리셋(0x11) 뒤에도 타이머가 남는다.
    ecu_boot = SecurityEcu(SeedSource(0x5EED1503))
    ecu_boot.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    tb = 0
    for _ in range(MAX_ATTEMPTS):
        tb += 100
        seed_resp = ecu_boot.handle(tb, _seed_request(1))
        key = compute_key(seed_resp.seed or 0, 1)
        tb += 100
        ecu_boot.handle(tb, _key_request(1, wrong_key(key)))
    boot_exceed = tb
    reset_resp = ecu_boot.handle(tb + 100, bytes([SID_ECU_RESET, 0x01]))
    boot_events = _advance_to(ecu_boot, tb + 110, tb + 100 + BOOT_MS)
    ecu_boot.handle(tb + 300, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    resp_boot = ecu_boot.handle(tb + 400, _seed_request(1))

    return {
        "wrong_nrcs": wrong_nrcs,
        "exceed_at_ms": t_exceed,
        "expiry": expiry,
        "expiry_minus_exceed": (expiry - t_exceed) if expiry else None,
        "before_expiry_nrc": resp_before.nrc,
        "counter_before_expiry": counter_before,
        "delay_active_before_expiry": delay_still_active,
        "expiry_event_fired": bool(events_at & EVENT_DELAY_EXPIRED),
        "after_expiry_positive": resp_after.positive,
        "after_expiry_counter": ecu.attempt_counter,
        "after_expiry_seed_nonzero": bool(resp_after.seed),
        "boot_reset_positive": reset_resp.positive,
        "boot_event_fired": bool(boot_events & EVENT_BOOT),
        "boot_exceed_at_ms": boot_exceed,
        "boot_after_nrc": resp_boot.nrc,
        "boot_delay_expiry": ecu_boot.delay_expiry,
    }


def _s3_boundary_vectors() -> dict[str, Any]:
    """S3 경계 — 마지막 요청 +4990 ms 는 유지, +5000 ms 는 Default 복귀."""
    ecu = SecurityEcu(SeedSource(0x5EED1504))
    ecu.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    seed_resp = ecu.handle(100, _seed_request(1))
    key = compute_key(seed_resp.seed or 0, 1)
    ecu.handle(200, _key_request(1, key))  # 마지막 요청 200 → 만료 5200
    _advance_to(ecu, 210, 5190)
    state_5190 = {
        "session": int(ecu.session),
        "unlocked": sorted(ecu.unlocked),
    }
    _advance_to(ecu, 5190, 5200)
    state_5200 = {
        "session": int(ecu.session),
        "unlocked": sorted(ecu.unlocked),
        "pending": sorted(ecu.pending_seed),
    }
    # TesterPresent 가 만료 시각을 미룬다: 3000 ms 유지 → 만료 8000 ms.
    ecu2 = SecurityEcu(SeedSource(0x5EED1505))
    ecu2.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    ecu2.handle(3000, bytes([SID_TESTER_PRESENT, 0x00]))
    _advance_to(ecu2, 3010, 7990)
    session_7990 = int(ecu2.session)
    _advance_to(ecu2, 7990, 8000)
    session_8000 = int(ecu2.session)
    # Default 세션은 유휴 만료가 없다.
    ecu3 = SecurityEcu(SeedSource(0x5EED1506))
    ecu3.handle(0, bytes([SID_TESTER_PRESENT, 0x00]))
    _advance_to(ecu3, 10, 9000)
    default_after = int(ecu3.session)
    return {
        "state_5190": state_5190,
        "state_5200": state_5200,
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "keepalive_7990_session": session_7990,
        "keepalive_8000_session": session_8000,
        "default_session_after_9000": default_after,
    }


def _session_transition_vectors() -> list[dict[str, Any]]:
    """세션 전환·전제 조건 표 — (시작 세션, 잠금 레벨, 서브펑션) → 결과."""
    cases: list[tuple[int, tuple[int, ...], int]] = [
        (int(Session.DEFAULT), (), SUB_SESSION_EXTENDED),
        (int(Session.DEFAULT), (), SUB_SESSION_PROGRAMMING),
        (int(Session.DEFAULT), (), SUB_SESSION_DEFAULT),
        (int(Session.EXTENDED), (1,), SUB_SESSION_PROGRAMMING),
        (int(Session.EXTENDED), (), SUB_SESSION_PROGRAMMING),
        (int(Session.PROGRAMMING), (), SUB_SESSION_EXTENDED),
        (int(Session.EXTENDED), (1, 2), SUB_SESSION_DEFAULT),
        (int(Session.PROGRAMMING), (2,), SUB_SESSION_PROGRAMMING),
    ]
    out: list[dict[str, Any]] = []
    for idx, (start, unlocked, sub) in enumerate(cases):
        ecu = SecurityEcu(SeedSource(0x5EED1600 + idx))
        ecu.session = Session(start)
        ecu.unlocked = set(unlocked)
        ecu.pending_seed = {1: 0x11111111}
        resp = ecu.handle(0, bytes([SID_SESSION_CONTROL, sub]))
        out.append(
            {
                "from": start,
                "unlocked": list(unlocked),
                "sub": sub,
                "positive": resp.positive,
                "nrc": resp.nrc,
                "session_after": int(ecu.session),
                "unlocked_after": sorted(ecu.unlocked),
                "pending_after": sorted(ecu.pending_seed),
            }
        )
    return out


def _nrc_vectors() -> dict[str, Any]:
    """NRC 매핑 표 — 조건별 합성 부정 응답 코드."""
    out: dict[str, Any] = {}

    ecu = SecurityEcu(SeedSource(0x5EED1701))
    out["service_not_supported"] = ecu.handle(0, bytes([0x99, 0x00])).nrc
    out["service_not_supported_in_session"] = ecu.handle(5, _seed_request(1)).nrc
    ecu.session = Session.EXTENDED
    out["subfunction_not_supported"] = ecu.handle(10, bytes([0x27, 0x07])).nrc
    out["incorrect_length_seed"] = ecu.handle(
        20, bytes([0x27, 0x01, 0x00])
    ).nrc
    out["incorrect_length_key"] = ecu.handle(
        30, bytes([0x27, 0x02, 0x11, 0x22])
    ).nrc
    out["conditions_not_correct"] = ecu.handle(
        40, bytes([SID_SESSION_CONTROL, SUB_SESSION_PROGRAMMING])
    ).nrc
    out["request_sequence_error"] = ecu.handle(
        50, _key_request(1, DUMMY_KEY)
    ).nrc
    out["subfunction_not_supported_in_session"] = ecu.handle(
        70, _seed_request(2)
    ).nrc
    out["security_access_denied"] = ecu.handle(80, WRITE_REQUEST).nrc

    seed_resp = ecu.handle(90, _seed_request(1))
    key = compute_key(seed_resp.seed or 0, 1)
    out["invalid_key"] = ecu.handle(100, _key_request(1, wrong_key(key))).nrc
    # 레벨 1 해제 뒤에는 요청 범위 밖 DID 가 0x31 로 거절된다.
    seed_resp2 = ecu.handle(110, _seed_request(1))
    key2 = compute_key(seed_resp2.seed or 0, 1)
    ecu.handle(120, _key_request(1, key2))
    out["request_out_of_range"] = ecu.handle(
        130, bytes([SID_WRITE_DATA, 0xFF, 0xFF]) + bytes(WRITE_DATA_LEN)
    ).nrc

    # 새 ECU 에서 3회 잘못된 키 → 0x35, 0x35, 0x36, 그리고 0x37.
    ecu2 = SecurityEcu(SeedSource(0x5EED1702))
    ecu2.handle(0, bytes([SID_SESSION_CONTROL, SUB_SESSION_EXTENDED]))
    nrcs: list[int | None] = []
    t = 0
    for _ in range(MAX_ATTEMPTS):
        t += 10
        seed_resp = ecu2.handle(t, _seed_request(1))
        k = compute_key(seed_resp.seed or 0, 1)
        t += 10
        nrcs.append(ecu2.handle(t, _key_request(1, wrong_key(k))).nrc)
    out["exceed_number_of_attempts"] = nrcs[-1]
    out["attempt_nrc_sequence"] = nrcs
    out["required_time_delay_not_expired"] = ecu2.handle(
        t + 10, _seed_request(1)
    ).nrc

    return out


def _fault_code_vectors() -> dict[str, str]:
    return {
        "unauthorized_session": fault_code_hex("unauthorized_session"),
        "key_verify_bypass": fault_code_hex("key_verify_bypass"),
        "delay_timer_early_release": fault_code_hex("delay_timer_early_release"),
        "s3_timeout_not_reverted": fault_code_hex("s3_timeout_not_reverted"),
        "nrc_mapping_error": fault_code_hex("nrc_mapping_error"),
    }


def build_vectors() -> dict[str, Any]:
    keys = {
        "seed_12345678_L1": f"{compute_key(0x12345678, 1):08X}",
        "seed_12345678_L2": f"{compute_key(0x12345678, 2):08X}",
        "seed_00000001_L1": f"{compute_key(0x00000001, 1):08X}",
        "seed_FFFFFFFF_L2": f"{compute_key(0xFFFFFFFF, 2):08X}",
        "wrong_key_of_seed_12345678_L1": (
            f"{wrong_key(compute_key(0x12345678, 1)):08X}"
        ),
    }
    script = _security_script()
    delay = _delay_boundary_vectors()
    s3 = _s3_boundary_vectors()
    session_table = _session_transition_vectors()
    nrc = _nrc_vectors()
    fault_codes = _fault_code_vectors()

    lo0, hi0 = wilson_interval_pct(0, 600)
    lo200, hi200 = wilson_interval_pct(0, 200)
    lof, hif = wilson_interval_pct(200, 200)
    lo180, hi180 = wilson_interval_pct(180, 200)
    lo_ctrl, hi_ctrl = wilson_interval_pct(0, 2800)

    replay_spec = SCENARIO_BY_KEY["unauthorized_programming_session"]
    replay_seed = _trial_seed(BASE_SEED, 0, 0)
    raw_a = _simulate(replay_spec, replay_seed, inject=True)
    raw_b = _simulate(replay_spec, replay_seed, inject=True)
    digest_a = _digest_of(raw_a)
    digest_b = _digest_of(raw_b)
    trace_raw = _simulate(
        replay_spec, replay_seed, inject=True, collect_trace=True
    )
    trace = trace_raw["trace"]
    first_fault = next((ev for ev in trace if ev["kind"] == "fault"), None)
    first_boot = next((ev for ev in trace if ev["kind"] == "boot"), None)

    return {
        "keys": keys,
        "script": script,
        "delay": delay,
        "s3": s3,
        "session_table": session_table,
        "nrc": nrc,
        "fault_codes": fault_codes,
        "wilson": {
            "zero_n600": [lo0, hi0],
            "zero_n200": [lo200, hi200],
            "full_n200": [lof, hif],
            "n180_n200": [lo180, hi180],
            "zero_n2800": [lo_ctrl, hi_ctrl],
        },
        "replay": {
            "scenario": replay_spec.key,
            "seed": replay_seed,
            "digest_a": digest_a,
            "digest_b": digest_b,
            "equal": digest_a == digest_b,
        },
        "trace": {
            "scenario": replay_spec.key,
            "seed": replay_seed,
            "first_fault": first_fault,
            "first_boot": first_boot,
            "events": trace,
        },
    }


def run_experiment(
    normal_trials: int = DEFAULT_TRIALS,
    fault_trials: int = DEFAULT_TRIALS,
) -> dict[str, Any]:
    started = time.perf_counter()
    normal = run_normal_suite(normal_trials)
    scenarios: dict[str, Any] = {}
    results_by_key: dict[str, list[dict[str, Any]]] = {}
    for stream_id, spec in enumerate(SCENARIO_SPECS):
        results: list[dict[str, Any]] = []
        controls: list[dict[str, Any]] = []
        for trial in range(fault_trials):
            seed = _trial_seed(BASE_SEED, stream_id, trial)
            results.append(run_trial(spec, seed, trial))
            controls.append(run_control(spec, seed, trial))
        results_by_key[spec.key] = results
        scenarios[spec.key] = summarize_scenario(spec, results, controls)

    target_keys = [s.key for s in SCENARIO_SPECS if s.detect_expected]
    limit_keys = [s.key for s in SCENARIO_SPECS if s.limitation]
    target_trials = sum(scenarios[k]["trials"] for k in target_keys)
    detected = sum(scenarios[k]["detected"] for k in target_keys)
    limitation_trials = sum(scenarios[k]["trials"] for k in limit_keys)
    limitation_detected = sum(scenarios[k]["detected"] for k in limit_keys)
    control_trials = sum(scenarios[k]["control_trials"] for k in scenarios)
    control_false_alarms = sum(
        scenarios[k]["control_false_alarms"] for k in scenarios
    )
    totals: dict[str, Any] = {
        "target_scenarios": len(target_keys),
        "limitation_scenarios": len(limit_keys),
        "target_trials": target_trials,
        "detected": detected,
        "detection_rate_pct": round(100.0 * detected / target_trials, 4)
        if target_trials
        else 0.0,
        "wilson95_lower_pct": wilson_interval_pct(detected, target_trials)[0],
        "isolated": sum(scenarios[k]["isolated"] for k in target_keys),
        "recovered": sum(scenarios[k]["recovered"] for k in target_keys),
        "limitation_trials": limitation_trials,
        "limitation_detected": limitation_detected,
        "limitation_wilson95_upper_pct": wilson_upper_pct(
            limitation_detected, limitation_trials
        ),
        "control_trials": control_trials,
        "control_false_alarms": control_false_alarms,
        "control_wilson95_upper_pct": wilson_upper_pct(
            control_false_alarms, control_trials
        ),
        "normal_trials": normal["trials"],
        "normal_false_alarms": normal["false_alarms"],
        "normal_wilson95_upper_pct": normal["wilson95_upper_pct"],
    }
    totals["fault_events"] = sum(
        r["event_count"] for k in scenarios for r in results_by_key[k]
    )
    totals["writes_accepted"] = sum(
        r["writes_accepted"] for k in scenarios for r in results_by_key[k]
    )
    totals["unlocks"] = sum(
        r["unlocks"] for k in scenarios for r in results_by_key[k]
    )
    totals["s3_reverts"] = sum(
        r["s3_reverts"] for k in scenarios for r in results_by_key[k]
    )
    totals["boots"] = sum(
        r["boots"] for k in scenarios for r in results_by_key[k]
    )

    elapsed = round(time.perf_counter() - started, 3)
    thresholds = {
        "tick_ms": TICK_MS,
        "sim_end_ms": SIM_END_MS,
        "s3_timeout_ms": S3_TIMEOUT_MS,
        "delay_timer_ms": DELAY_TIMER_MS,
        "early_release_ms": EARLY_RELEASE_MS,
        "boot_ms": BOOT_MS,
        "max_attempts": MAX_ATTEMPTS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "fault_start_ms": FAULT_START_MS,
        "did_calibration": DID_CALIBRATION,
        "write_data_len": WRITE_DATA_LEN,
        "fixed_seed": f"{FIXED_SEED:08X}",
        "dummy_key": f"{DUMMY_KEY:08X}",
        "domain_count": len(DOMAIN_ORDER),
        "scenario_count": len(SCENARIO_SPECS),
        "subfunctions": sorted(LEVEL_FOR_SUBFUNCTION),
        "nrc_codes": sorted(
            {
                NRC_SERVICE_NOT_SUPPORTED,
                NRC_SUBFUNCTION_NOT_SUPPORTED,
                NRC_INCORRECT_LENGTH,
                NRC_CONDITIONS_NOT_CORRECT,
                NRC_REQUEST_SEQUENCE_ERROR,
                NRC_REQUEST_OUT_OF_RANGE,
                NRC_SECURITY_ACCESS_DENIED,
                NRC_INVALID_KEY,
                NRC_EXCEED_NUMBER_OF_ATTEMPTS,
                NRC_REQUIRED_TIME_DELAY_NOT_EXPIRED,
                NRC_SUBFUNCTION_NOT_SUPPORTED_IN_SESSION,
                NRC_SERVICE_NOT_SUPPORTED_IN_SESSION,
            }
        ),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "base_seed": BASE_SEED,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "runtime_sec": elapsed,
        "platform": {
            "system": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "thresholds": thresholds,
        "normal": normal,
        "scenario_order": list(SCENARIO_ORDER),
        "scenarios": scenarios,
        "totals": totals,
        "vectors": build_vectors(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #15 UDS SecurityAccess 접근 제어·잠금 타이머 시뮬레이션"
    )
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    run = run_experiment(
        normal_trials=args.normal_trials, fault_trials=args.fault_trials
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"runtime_sec={run['runtime_sec']}")
    print(
        "normal false alarms "
        f"{run['normal']['false_alarms']}/{run['normal']['trials']} "
        f"wilson_upper={run['normal']['wilson95_upper_pct']}"
    )
    for key in run["scenario_order"]:
        s = run["scenarios"][key]
        print(
            f"{key}: detect {s['detected']}/{s['trials']} "
            f"isolated {s['isolated']} recovered {s['recovered']} "
            f"first {s['first_detection_latency_ms']} "
            f"detl {s['detection_latency_ms']} "
            f"rec {s['recovery_latency_ms']} "
            f"control_fa {s['control_false_alarms']}/{s['control_trials']}"
        )
    print("totals", json.dumps(run["totals"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
