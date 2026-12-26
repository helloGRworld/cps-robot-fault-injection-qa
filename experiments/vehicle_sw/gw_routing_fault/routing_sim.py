"""차량 SW QA #14 — 게이트웨이 라우팅 표·필터·우선순위 결함 주입 시뮬레이션.

경로: 프로듀서 3대(PT·CH·BD) → 중앙 게이트웨이(라우팅 표 조회 · 필터[발신
포트 허용 목록 → DLC → 신호 범위] · 우선순위 큐 8단(각 8칸) 공유 이그레스
링크 · 표 무결성 주기 검사) → 컨슈머 3대(ADAS·BODY·DIAG, 각자 수신 검사).

  · 정상 3갈래 × 200회 — 위상이 엇갈린 정상 흐름, 같은 위상 충돌(큐잉 6장),
    메시지별 단일 프레임 누락(델타 2 허용) + 카운터 랩 + 표 재적재 → 오탐 0
  · 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회
     1. route_poison_steer_to_body — 0x121 조향각 행의 다음 홉 ADAS→BODY 오염
     2. route_poison_brake_mirror_duplicate — 0x120 미러(중복) 행 추가 → BODY 누출
     3. route_poison_swap_brake_door — 0x120·0x220 다음 홉 맞바꿈
     4. route_poison_source_field — 0x120 행의 발신 포트 필드 PT→BD 오염
     5. route_poison_diag_hb_to_adas — 0x320 진단 하트비트 다음 홉 DIAG→ADAS
     6. filter_omit_range_brake_pct — 범위 필터 누락 + brake_pct 250
     7. filter_omit_dlc_check — DLC 필터 누락 + DLC 6
     8. filter_omit_source_allowlist — 발신 포트 필터 누락 + BD 가 0x120 위장
     9. filter_omit_range_climate_temp — 범위 필터 누락 + temp_raw 900
    10. priority_inversion_with_body_burst — 스케줄러 역전 + 바디 0x220 폭주
    11. priority_inversion_phase_collision — 스케줄러 역전 + 위상 충돌
    12. priority_poison_safety_demoted_with_burst — 표의 안전 우선순위 1→7 + 폭주
    13. priority_inversion_staggered_no_burst — 역전 단독(폭주 없음, 의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·중앙 게이트웨이 ECU·AUTOSAR COM 스택이 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/gw_routing_fault/routing_sim.py \\
        --json reports/vehicle-sw-gwrouting14/run.json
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.gw_routing_fault.gw_routing import (
    AUDIT_PERIOD_MS,
    AUDIT_PHASE_MS,
    BASE_SEED,
    CONSUMER_NAMES,
    COUNTER_MOD,
    DEFAULT_TRIALS,
    EGRESS_SLOT_MS,
    EXPECTED_BY_CONSUMER,
    FAULT_LABELS,
    GOLDEN_BY_MSG,
    GOLDEN_DIGEST,
    GOLDEN_ROWS,
    GOLDEN_TABLE,
    GW_ANOMALY_CLEAR_MS,
    LATENCY_BUDGET_MS,
    MAX_TOLERATED_GAP,
    MESSAGE_IDS,
    MESSAGE_PERIOD_MS,
    MESSAGE_TIMEOUT_MS,
    MSG_BRAKE_REQ,
    MSG_CLIMATE,
    MSG_DIAG_HEARTBEAT,
    MSG_DOOR_STATUS,
    MSG_SEAT_STATUS,
    MSG_STEER_ANGLE,
    PAYLOAD_LEN,
    PDU_LEN,
    PRIORITY_LEVELS,
    QUEUE_CAPACITY_PER_PRIORITY,
    SAFE_ERROR_THRESHOLD,
    SAFETY_FLAG,
    SOURCE_PORTS,
    ConsumerState,
    EgressConsumer,
    EgressScheduler,
    GatewaySupervisor,
    QueuedFrame,
    RouteTable,
    crc16_ccitt_false,
    crc32_iso_hdlc,
    decode_pdu,
    decode_signals,
    encode_payload,
    encode_pdu,
    fault_code_hex,
    signals_in_range,
)

SCHEMA_VERSION = 1
TITLE = (
    "차량 SW QA #14: 게이트웨이 라우팅 표 오염·필터링 누락·우선순위 역전 결함 주입"
)
EXPERIMENT = "vehicle_sw/gw_routing_fault"

#: 시나리오 공통 결함 창 [300, 600) ms, 시뮬레이션 종료 1200 ms.
FAULT_START_MS = 300
FAULT_END_MS = 600
SIM_END_MS = 1200
#: 폭주 시나리오의 결함 창 끝(0x220 이 1 ms 간격 30장, 300~330 ms).
BURST_END_MS = 330

#: 정상 위상 오프셋(ms) — 여섯 메시지가 매 10 ms 안에서 겹치지 않게 엇갈린다.
STAGGER_OFFSETS: dict[int, int] = {
    MSG_BRAKE_REQ: 0,
    MSG_STEER_ANGLE: 2,
    MSG_DOOR_STATUS: 4,
    MSG_CLIMATE: 6,
    MSG_SEAT_STATUS: 8,
    MSG_DIAG_HEARTBEAT: 5,
}
#: 위장(스푸핑) 0x120 의 발행 오프셋(정상 여섯 오프셋과 겹치지 않는 7 ms).
SPOOF_OFFSET_MS = 7
#: 시나리오 8 위장 프레임의 정상 범위 신호(20 %, 120 = 1.20 m/s², 0 %).
SPOOF_SIGNALS: tuple[int, int, int] = (20, 120, 0)
#: 시나리오 7 짧은 DLC.
SHORT_DLC = 6
#: 정상 갈래 3 단일 누락 프레임 인덱스(메시지별로 다르게).
SINGLE_MISS_FRAME: dict[int, int] = {
    MSG_BRAKE_REQ: 20,
    MSG_STEER_ANGLE: 33,
    MSG_DOOR_STATUS: 47,
    MSG_CLIMATE: 58,
    MSG_SEAT_STATUS: 71,
    MSG_DIAG_HEARTBEAT: 80,
}
#: 정상 갈래 3 라우팅 표 재적재 시각.
TABLE_RELOAD_AT_MS = 400

MASK64 = 0xFFFFFFFFFFFFFFFF

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_staggered_flow",
    "normal_phase_collision_queueing",
    "normal_single_gap_wrap_and_reload",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_staggered_flow": "위상이 엇갈린 정상 흐름(1프레임/ms 링크)",
    "normal_phase_collision_queueing": "여섯 메시지 위상 충돌 → 큐 6장 대기",
    "normal_single_gap_wrap_and_reload": (
        "메시지별 단일 누락(델타 2) + 카운터 랩 + 표 재적재(400 ms)"
    ),
}


def reason_label(key: str) -> str:
    """'ADAS:route_loss' · 'gw:priority_inversion' 를 한글 라벨로."""
    scope, _, kind = key.partition(":")
    base = FAULT_LABELS.get(kind, kind)
    if scope == "gw":
        return f"게이트웨이: {base}"
    return f"{scope}: {base}"


@dataclass(frozen=True)
class ScenarioSpec:
    """라우팅 시나리오 한 종의 계약 메타데이터."""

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


ALL_CONSUMERS: tuple[str, ...] = CONSUMER_NAMES

SCENARIO_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="route_poison_steer_to_body",
        label="0x121 조향각 다음 홉 ADAS→BODY 오염 → ADAS 유실·BODY 누출",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "ADAS:route_loss",
            "BODY:route_leak",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("ADAS", "BODY"),
        description=(
            "300~600 ms 라우팅 표의 0x121(STEER_ANGLE) 행 다음 홉이 ADAS 에서 "
            "BODY 로 바뀐다. ADAS 는 0x121 을 30 ms 넘게 못 받아 유실을 선언하고, "
            "BODY 는 0x121 을 예상 밖 메시지(누출)로 거부한다. 표 무결성 주기 "
            "검사는 첫 검사 시점에서 불일치를 잡는다. 0x120·0x220 등은 정상."
        ),
    ),
    ScenarioSpec(
        key="route_poison_brake_mirror_duplicate",
        label="0x120 미러(중복) 행 추가 → ADAS 정상·BODY 누출만",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "BODY:route_leak",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("BODY",),
        description=(
            "300~600 ms 0x120(BRAKE_REQ) 행의 사본이 목적지 BODY 로 하나 더 "
            "들어간다. 라우팅 표 조회가 같은 msg_id 의 행을 모두 돌려주는 미러 "
            "경로가 생겨 ADAS 는 정상 수신을 유지하고 BODY 만 0x120 을 누출로 "
            "거부한다. 영향 컨슈머는 BODY 하나다."
        ),
    ),
    ScenarioSpec(
        key="route_poison_swap_brake_door",
        label="0x120·0x220 다음 홉 맞바꿈 → ADAS·BODY 교차 누출·유실",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "ADAS:route_leak",
            "ADAS:route_loss",
            "BODY:route_leak",
            "BODY:route_loss",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("ADAS", "BODY"),
        description=(
            "300~600 ms 0x120 행의 목적지가 BODY 로, 0x220 행의 목적지가 ADAS 로 "
            "맞바뀐다. 두 컨슈머가 서로의 메시지를 예상 밖 메시지로 거부하면서 "
            "기대 메시지는 30 ms 타임아웃으로 잃는다 — 누출과 유실이 동시에 난다."
        ),
    ),
    ScenarioSpec(
        key="route_poison_source_field",
        label="0x120 행 발신 포트 필드 PT→BD 오염 → 발신 필터가 정상 프레임 차단",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "ADAS:route_loss",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("ADAS",),
        description=(
            "300~600 ms 0x120 행의 발신 포트 허용 필드가 PT 에서 BD 로 바뀐다. "
            "정상 PT 프레임은 게이트웨이 발신 포트 필터에서 걸려 버려지고(누출 "
            "없음), ADAS 만 0x120 유실을 선언한다. 표 무결성 검사가 함께 잡는다."
        ),
    ),
    ScenarioSpec(
        key="route_poison_diag_hb_to_adas",
        label="0x320 진단 하트비트 다음 홉 DIAG→ADAS → ADAS 누출·DIAG 유실",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "ADAS:route_leak",
            "DIAG:route_loss",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("ADAS", "DIAG"),
        description=(
            "300~600 ms 0x320(DIAG_HEARTBEAT) 행 다음 홉이 DIAG 에서 ADAS 로 "
            "오염된다. ADAS 는 0x320 을 누출로 거부하고 DIAG 는 기대 메시지를 "
            "잃는다. 진단 경로가 조용히 안전 컨슈머로 새는 경우다."
        ),
    ),
    ScenarioSpec(
        key="filter_omit_range_brake_pct",
        label="범위 필터 누락 + brake_pct 250 → ADAS 플라우지빌리티 거부",
        family="filter_omit",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("ADAS:plausibility_range_error",),
        expected_affected=("ADAS",),
        description=(
            "300~600 ms 게이트웨이 0x120 행의 범위 필터가 꺼진(소프트웨어 결함) "
            "가운데 PT 가 brake_pct 250(상한 100 초과)을 정상 CRC 로 보낸다. 표는 "
            "그대로라 무결성 검사는 조용하고, 프레임이 ADAS 까지 가서 컨슈머 "
            "플라우지빌리티가 거부한다."
        ),
    ),
    ScenarioSpec(
        key="filter_omit_dlc_check",
        label="DLC 필터 누락 + DLC 6 → ADAS 길이 불일치",
        family="filter_omit",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("ADAS:pdu_length_error",),
        expected_affected=("ADAS",),
        description=(
            "300~600 ms 게이트웨이 0x120 행의 DLC 필터가 꺼진 가운데 PT 가 DLC "
            "6(기대 8)으로 보낸다. 표는 그대로라 무결성 검사는 조용하고 ADAS 가 "
            "길이 불일치로 거부한다. 창이 끝나면 시퀀스 점프 1건이 더 남는다."
        ),
    ),
    ScenarioSpec(
        key="filter_omit_source_allowlist",
        label="발신 포트 필터 누락 + BD 가 0x120 위장 → ADAS 발신자 불일치",
        family="filter_omit",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("ADAS:source_mismatch",),
        expected_affected=("ADAS",),
        description=(
            "300~600 ms 게이트웨이 0x120 행의 발신 포트 허용 목록 필터가 꺼진 "
            "가운데 BD 가 정상 범위 값의 0x120 을 10 ms 마다 위장 발행한다. 정상 "
            "PT 프레임과 섞여 들어오고 ADAS 는 발신 포트가 BD 인 프레임만 거부한다."
        ),
    ),
    ScenarioSpec(
        key="filter_omit_range_climate_temp",
        label="범위 필터 누락 + temp_raw 900 → BODY 플라우지빌리티 거부",
        family="filter_omit",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("BODY:plausibility_range_error",),
        expected_affected=("BODY",),
        description=(
            "300~600 ms 게이트웨이 0x221(CLIMATE) 행의 범위 필터가 꺼진 가운데 "
            "BD 가 temp_raw 900(상한 800)을 보낸다. 안전 경로가 아닌 편의 경로의 "
            "필터 누락도 BODY 플라우지빌리티가 잡는다."
        ),
    ),
    ScenarioSpec(
        key="priority_inversion_with_body_burst",
        label="스케줄러 역전 + 0x220 폭주(1 ms×30) → ADAS 지연·유실, BODY 큐 오버플로",
        family="priority_inversion",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=BURST_END_MS,
        expected_reasons=(
            "ADAS:route_loss",
            "gw:latency_budget_exceeded",
            "gw:priority_inversion",
            "gw:queue_overflow",
        ),
        expected_affected=("ADAS", "BODY", "DIAG"),
        description=(
            "300~330 ms 스케줄러가 번호가 큰 우선순위부터 꺼내는 역전 상태가 되고 "
            "BD 가 0x220 을 1 ms 간격 30장 폭주시킨다. 우선순위 1 인 안전 프레임이 "
            "우선순위 5·6 뒤에 밀려 20 ms 예산을 넘고 30 ms 타임아웃이 난다. 폭주한 "
            "바디(5)도 진단(6)이 끼어드는 틈에 큐 8칸이 차 떨어지며(오버플로) 시행에 "
            "따라 시퀀스 오류(152/200)나 유실(70/200)을 남기고, 진단도 51/200 시행에서 "
            "유실을 선언한다. 영향 컨슈머는 시행에 따라 2~3대다."
        ),
    ),
    ScenarioSpec(
        key="priority_inversion_phase_collision",
        label="스케줄러 역전 + 위상 충돌 → 역전 사건만, 예산 위반 없음",
        family="priority_inversion",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("gw:priority_inversion",),
        expected_affected=("ADAS",),
        description=(
            "여섯 메시지가 같은 위상으로 매 10 ms 함께 도착하는 상태에서 300~600 "
            "ms 스케줄러가 역전된다. 매 주기 안전 프레임이 비안전 프레임 뒤로 "
            "밀리지만 지연은 6~7 ms 로 예산 20 ms 안이라 게이트웨이 역전 감독만 "
            "울린다(컨슈머 상태는 NOMINAL 유지)."
        ),
    ),
    ScenarioSpec(
        key="priority_poison_safety_demoted_with_burst",
        label="표의 안전 우선순위 1→7 + 0x220 폭주(1 ms×30) → 표 무결성·역전·지연",
        family="table_poison",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=BURST_END_MS,
        expected_reasons=(
            "ADAS:route_loss",
            "DIAG:route_loss",
            "gw:latency_budget_exceeded",
            "gw:priority_inversion",
            "gw:route_table_integrity_error",
        ),
        expected_affected=("ADAS", "DIAG"),
        description=(
            "300~330 ms 라우팅 표의 안전 두 행(0x120·0x121) 우선순위가 1 에서 7 로 "
            "오염되고 BD 가 0x220 을 1 ms 간격 30장 폭주시킨다. 스케줄러는 정상인데 "
            "표가 우선순위를 뒤집어 안전(7)이 폭주(5) 뒤에 밀리고, 정상 우선순위"
            "에서도 진단(6)이 폭주(5) 뒤에 밀려 함께 유실을 선언한다 — 표 무결성 "
            "검사(325 ms)와 행동 감독(역전·지연 위반)이 함께 잡는다."
        ),
    ),
    ScenarioSpec(
        key="priority_inversion_staggered_no_burst",
        label="스케줄러 역전 단독(위상 엇갈림·폭주 없음) → 탐지 없음(의도된 한계)",
        family="limitation",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "gw:priority_inversion",
            "gw:latency_budget_exceeded",
        ),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
        description=(
            "300~600 ms 스케줄러 역전 상태가 되지만 트래픽이 위상 엇갈림으로 초당 "
            "60 % 부하라 한 틱에 1프레임만 도착한다. 큐에 두 프레임이 동시에 서는 "
            "일이 없어 역전도 지연 위반도 일어나지 않는다 — 탐지 0/200."
        ),
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIO_SPECS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIO_SPECS)

# ── 시나리오별 주입 정의 ─────────────────────────────────────────────────────

#: 표 오염(행 대체/추가) — (msg_id, 바꿀 필드) 목록 또는 ("duplicate", msg_id, dst).
_TABLE_POISON: dict[str, tuple[tuple[int, dict[str, Any]], ...]] = {
    "route_poison_steer_to_body": ((MSG_STEER_ANGLE, {"dst": "BODY"}),),
    "route_poison_swap_brake_door": (
        (MSG_BRAKE_REQ, {"dst": "BODY"}),
        (MSG_DOOR_STATUS, {"dst": "ADAS"}),
    ),
    "route_poison_source_field": ((MSG_BRAKE_REQ, {"src_port": "BD"}),),
    "route_poison_diag_hb_to_adas": ((MSG_DIAG_HEARTBEAT, {"dst": "ADAS"}),),
    "priority_poison_safety_demoted_with_burst": (
        (MSG_BRAKE_REQ, {"priority": 7}),
        (MSG_STEER_ANGLE, {"priority": 7}),
    ),
}
_MIRROR_POISON: dict[str, tuple[int, str]] = {
    "route_poison_brake_mirror_duplicate": (MSG_BRAKE_REQ, "BODY"),
}
#: 필터 누락(소프트웨어 결함) — (필터 종류, msg_id).
_FILTER_BYPASS: dict[str, tuple[str, int]] = {
    "filter_omit_range_brake_pct": ("range", MSG_BRAKE_REQ),
    "filter_omit_dlc_check": ("dlc", MSG_BRAKE_REQ),
    "filter_omit_source_allowlist": ("source", MSG_BRAKE_REQ),
    "filter_omit_range_climate_temp": ("range", MSG_CLIMATE),
}
#: 결함 창 동안 프로듀서가 보내는 범위 밖 신호 — (msg_id, 신호 인덱스, 값).
_VALUE_OVERRIDES: dict[str, tuple[int, int, int]] = {
    "filter_omit_range_brake_pct": (MSG_BRAKE_REQ, 0, 250),
    "filter_omit_range_climate_temp": (MSG_CLIMATE, 0, 900),
}
#: 폭주 메시지(1 ms 간격) — 시나리오 키 → msg_id.
_BURST_MSG: dict[str, int] = {
    "priority_inversion_with_body_burst": MSG_DOOR_STATUS,
    "priority_poison_safety_demoted_with_burst": MSG_DOOR_STATUS,
}
#: 스케줄러 역전(번호 큰 우선순위 먼저 꺼냄) 시나리오.
_INVERTED_SCHED: frozenset[str] = frozenset(
    {
        "priority_inversion_with_body_burst",
        "priority_inversion_phase_collision",
        "priority_inversion_staggered_no_burst",
    }
)
#: 여섯 메시지가 같은 위상으로 함께 도착하는 시나리오.
_COLLISION_PROFILE: frozenset[str] = frozenset(
    {"priority_inversion_phase_collision"}
)

#: 메시지별 정상 범위에서 뽑는 기본 신호 범위(lo, hi) 세 쌍.
_BASE_SIGNAL_BOUNDS: dict[int, tuple[tuple[int, int], ...]] = {
    MSG_BRAKE_REQ: ((10, 40), (50, 300), (0, 10)),
    MSG_STEER_ANGLE: ((-3000, 3000), (0, 200), (200, 1500)),
    MSG_DOOR_STATUS: ((0, 3), (0, 1), (0, 80)),
    MSG_CLIMATE: ((150, 650), (0, 5), (0, 4)),
    MSG_SEAT_STATUS: ((10, 80), (0, 2), (10, 80)),
    MSG_DIAG_HEARTBEAT: ((0, 20), (0, 65000), (0, 3)),
}


def _poisoned_table(key: str | None) -> RouteTable | None:
    """시나리오 키에 해당하는 오염 라우팅 표를 만든다(없으면 None)."""
    if key is None:
        return None
    if key in _MIRROR_POISON:
        msg_id, dst = _MIRROR_POISON[key]
        mirror = replace(GOLDEN_BY_MSG[msg_id], dst=dst)
        return RouteTable(GOLDEN_ROWS + (mirror,))
    changes = _TABLE_POISON.get(key)
    if changes is None:
        return None
    rows = list(GOLDEN_ROWS)
    for msg_id, fields in changes:
        for idx, row in enumerate(rows):
            if row.msg_id == msg_id:
                rows[idx] = replace(row, **fields)
    return RouteTable(rows)


class SplitMix64:
    """결정론 64비트 PRNG(플랫폼 독립)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def randrange(self, a: int, b: int | None = None) -> int:
        if b is None:
            return self.next_u64() % a
        return a + self.next_u64() % (b - a)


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


def _base_signals(msg_id: int, rng: SplitMix64) -> tuple[int, int, int]:
    bounds = _BASE_SIGNAL_BOUNDS[msg_id]
    s0 = rng.randrange(bounds[0][0], bounds[0][1] + 1)
    s1 = rng.randrange(bounds[1][0], bounds[1][1] + 1)
    s2 = rng.randrange(bounds[2][0], bounds[2][1] + 1)
    return (s0, s1, s2)


#: 인그레스 PDU 의 priority 필드 — 게이트웨이가 라우팅 표 값으로 다시 채운다.
INGRESS_PRIORITY_FIELD = 0


# ── 시나리오 1회 시뮬레이션 ──────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """1회 시뮬레이션 — 틱 0..SIM_END_MS-1, 1 ms 단위."""
    k = spec.key if inject else None
    rng = SplitMix64(seed)
    base_phase = rng.randrange(0, MESSAGE_PERIOD_MS)
    seqs: dict[int, int] = {
        msg: rng.randrange(0, COUNTER_MOD) for msg in MESSAGE_IDS
    }
    base_values: dict[int, tuple[int, int, int]] = {
        msg: _base_signals(msg, rng) for msg in MESSAGE_IDS
    }
    f_start = spec.fault_start_ms
    f_end = spec.fault_end_ms
    end_ms = SIM_END_MS

    golden_table = GOLDEN_TABLE
    poisoned = _poisoned_table(k)
    table: RouteTable = golden_table
    bypass = _FILTER_BYPASS.get(k) if k is not None else None
    override = _VALUE_OVERRIDES.get(k) if k is not None else None
    burst_msg = _BURST_MSG.get(k) if k is not None else None
    inverted_enabled = k in _INVERTED_SCHED

    scheduler = EgressScheduler()
    supervisor = GatewaySupervisor()
    consumers: dict[str, EgressConsumer] = {
        name: EgressConsumer(name, EXPECTED_BY_CONSUMER[name])
        for name in CONSUMER_NAMES
    }
    offsets = (
        {msg: 0 for msg in MESSAGE_IDS}
        if k in _COLLISION_PROFILE
        else dict(STAGGER_OFFSETS)
    )
    next_emit: dict[int, int] = {
        msg: (base_phase + offsets[msg]) % MESSAGE_PERIOD_MS
        for msg in MESSAGE_IDS
    }
    pending: dict[int, list[QueuedFrame]] = {}
    spoof_seq = (seqs[MSG_BRAKE_REQ] + 1000) % COUNTER_MOD
    spoof_phase = (base_phase + SPOOF_OFFSET_MS) % MESSAGE_PERIOD_MS

    trace: list[dict[str, Any]] = []
    health: list[bool] = []
    frames_emitted = 0
    unrouted = 0
    filter_rejects: dict[str, int] = {"crc": 0, "source": 0, "dlc": 0, "range": 0}
    last_state: dict[str, str] = {c: str(ConsumerState.NOMINAL) for c in
                                  CONSUMER_NAMES}

    def _ingress(t_ms: int, raw: bytes) -> None:
        nonlocal unrouted
        pdu = decode_pdu(raw)
        if not pdu.crc_ok:
            filter_rejects["crc"] += 1
            return
        routes = table.lookup(pdu.msg_id)
        if not routes:
            unrouted += 1
            return
        signals = decode_signals(pdu.msg_id, pdu.payload)
        for row in routes:
            if bypass != ("source", row.msg_id) and pdu.src_port != row.src_port:
                filter_rejects["source"] += 1
                continue
            if bypass != ("dlc", row.msg_id) and pdu.dlc != row.dlc:
                filter_rejects["dlc"] += 1
                continue
            if bypass != ("range", row.msg_id) and not signals_in_range(
                row.signals, signals
            ):
                filter_rejects["range"] += 1
                continue
            qf = QueuedFrame(
                emit_t=t_ms,
                dst=row.dst,
                msg_id=row.msg_id,
                name=row.name,
                src_port=pdu.src_port,
                seq=pdu.seq,
                priority=row.priority,
                dlc=pdu.dlc,
                flags=pdu.flags,
                signals=signals,
                safety=row.safety,
            )
            if not scheduler.enqueue(qf):
                supervisor.note_overflow(t_ms, row.priority)
                if collect_trace:
                    trace.append(
                        {
                            "t": t_ms,
                            "kind": "overflow",
                            "port": "-",
                            "detail": f"level {row.priority}",
                        }
                    )

    for t in range(0, end_ms):
        # 0) 결함 창 경계 — 라우팅 표 교체/복원, 폭주 뒤 발행 위상 복귀
        if inject and poisoned is not None:
            if t == f_start:
                table = poisoned
            elif t == f_end:
                table = golden_table
        if inject and burst_msg is not None and t == f_end:
            base_offset = (
                base_phase + STAGGER_OFFSETS[burst_msg]
            ) % MESSAGE_PERIOD_MS
            nxt = base_offset
            while nxt < f_end:
                nxt += MESSAGE_PERIOD_MS
            next_emit[burst_msg] = nxt

        # 1) 전달 예정 프레임 → 컨슈머 수신
        due_frames = pending.pop(t, None)
        if due_frames:
            for frame in due_frames:
                con = consumers[frame.dst]
                outcome = con.receive(t, frame)
                if collect_trace:
                    if outcome.reason is not None:
                        trace.append(
                            {
                                "t": t,
                                "kind": "fault",
                                "port": frame.dst,
                                "detail": outcome.reason,
                            }
                        )
                    state_now = str(con.state)
                    if state_now != last_state[frame.dst]:
                        last_state[frame.dst] = state_now
                        trace.append(
                            {
                                "t": t,
                                "kind": "state",
                                "port": frame.dst,
                                "detail": state_now,
                            }
                        )

        # 2) 프로듀서 발행 → 게이트웨이 인그레스
        in_window = inject and f_start <= t < f_end
        for msg in MESSAGE_IDS:
            in_burst = in_window and burst_msg == msg
            due = t == next_emit[msg] or in_burst
            if not due:
                continue
            row0 = GOLDEN_BY_MSG[msg]
            sig = base_values[msg]
            if in_window and override is not None and override[0] == msg:
                tmp = list(sig)
                tmp[override[1]] = override[2]
                sig = (tmp[0], tmp[1], tmp[2])
            dlc = PAYLOAD_LEN
            if in_window and k == "filter_omit_dlc_check" and msg == MSG_BRAKE_REQ:
                dlc = SHORT_DLC
            flags = SAFETY_FLAG if row0.safety else 0
            raw = encode_pdu(
                row0.src_port,
                msg,
                seqs[msg],
                INGRESS_PRIORITY_FIELD,
                dlc,
                flags,
                encode_payload(sig),
            )
            seqs[msg] = (seqs[msg] + 1) % COUNTER_MOD
            frames_emitted += 1
            if not in_burst:
                next_emit[msg] = t + MESSAGE_PERIOD_MS
            _ingress(t, raw)

        # 2b) 시나리오 8 — BD 가 0x120 위장 발행
        if (
            in_window
            and k == "filter_omit_source_allowlist"
            and t % MESSAGE_PERIOD_MS == spoof_phase
        ):
            raw = encode_pdu(
                "BD",
                MSG_BRAKE_REQ,
                spoof_seq,
                INGRESS_PRIORITY_FIELD,
                PAYLOAD_LEN,
                SAFETY_FLAG,
                encode_payload(SPOOF_SIGNALS),
            )
            spoof_seq = (spoof_seq + 1) % COUNTER_MOD
            frames_emitted += 1
            _ingress(t, raw)

        # 3) 스케줄러 — 한 틱에 1프레임 전송
        inverted = in_window and inverted_enabled
        tx_frame = scheduler.dequeue(inverted=inverted)
        if tx_frame is not None:
            if not tx_frame.safety and scheduler.waiting_safety > 0:
                supervisor.note_priority_inversion(
                    t, scheduler.waiting_safety_dsts()
                )
                if collect_trace:
                    trace.append(
                        {
                            "t": t,
                            "kind": "inversion",
                            "port": "-",
                            "detail": tx_frame.name,
                        }
                    )
            latency = t + EGRESS_SLOT_MS - tx_frame.emit_t
            viol_before = supervisor.total_latency_violations()
            supervisor.note_latency(t, tx_frame, latency)
            if (
                collect_trace
                and supervisor.total_latency_violations() > viol_before
            ):
                trace.append(
                    {
                        "t": t,
                        "kind": "latency",
                        "port": tx_frame.dst,
                        "detail": str(latency),
                    }
                )
            pending.setdefault(t + EGRESS_SLOT_MS, []).append(tx_frame)

        # 4) 컨슈머 타임아웃
        for con in consumers.values():
            con.step(t)
            if collect_trace:
                state_now = str(con.state)
                if state_now != last_state[con.name]:
                    last_state[con.name] = state_now
                    trace.append(
                        {
                            "t": t,
                            "kind": "state",
                            "port": con.name,
                            "detail": state_now,
                        }
                    )

        # 5) 라우팅 표 무결성 주기 검사
        if supervisor.audit_due(t):
            before_fail = supervisor.audit_failures
            supervisor.check_table(t, table, GOLDEN_DIGEST)
            if collect_trace and supervisor.audit_failures > before_fail:
                trace.append(
                    {"t": t, "kind": "audit", "port": "-", "detail": "MISMATCH"}
                )

        # 6) 건강 상태
        healthy = (
            all(c.state is ConsumerState.NOMINAL for c in consumers.values())
            and not any(c.loss_latched for c in consumers.values())
            and not supervisor.audit_mismatch
            and not supervisor.anomaly_active(t)
        )
        health.append(healthy)

    if collect_trace:
        for when, kind in supervisor.fault_log:
            trace.append(
                {"t": when, "kind": "gw_fault", "port": "-", "detail": kind}
            )
        for cname in CONSUMER_NAMES:
            for when, kind in consumers[cname].fault_log:
                if kind == "route_loss":
                    trace.append(
                        {"t": when, "kind": "timeout", "port": cname,
                         "detail": kind}
                    )
            # resync 추적: fault_log 에 없는 재동기는 별도 기록하지 않는다
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

    # ── 집계 ──
    merged_times: dict[str, int] = {}
    for cname in CONSUMER_NAMES:
        for kind, when in consumers[cname].fault_times.items():
            merged_times[f"{cname}:{kind}"] = when
    for kind, when in supervisor.fault_times.items():
        merged_times[f"gw:{kind}"] = when
    seen_reasons = tuple(sorted(merged_times))

    detected = all(r in merged_times for r in spec.expected_reasons)
    affected = sorted(
        c
        for c in CONSUMER_NAMES
        if consumers[c].fault_counts
        or supervisor.inversion_affected[c] > 0
        or supervisor.latency_violations[c] > 0
    )
    isolated = set(affected) <= set(spec.expected_affected)

    first_lat = min(merged_times.values()) - f_start if merged_times else None
    consumer_times = [
        when
        for c in CONSUMER_NAMES
        for when in consumers[c].fault_times.values()
    ]
    consumer_first_lat = (
        min(consumer_times) - f_start if consumer_times else None
    )
    detection_lat = (
        max(merged_times[r] for r in spec.expected_reasons) - f_start
        if detected
        else None
    )
    last_unhealthy = -1
    for idx, ok in enumerate(health):
        if not ok:
            last_unhealthy = idx
    recovered = bool(health[-1])
    recovery_time = (
        last_unhealthy + 1 if (last_unhealthy >= 0 and recovered) else None
    )
    last_event_times = [
        when
        for c in CONSUMER_NAMES
        for when, _kind in consumers[c].fault_log
    ]
    last_event_times += [when for when, _kind in supervisor.fault_log]
    last_event_time = max(last_event_times) if last_event_times else None
    recovery_latency = (
        recovery_time - last_event_time
        if recovery_time is not None and last_event_time is not None
        else None
    )

    raw_out: dict[str, Any] = {
        "key": spec.key,
        "detected": detected,
        "seen_reasons": list(seen_reasons),
        "reason_times": merged_times,
        "extra_reasons": sorted(set(seen_reasons) - set(spec.expected_reasons)),
        "first_detection_latency_ms": first_lat,
        "consumer_first_latency_ms": consumer_first_lat,
        "detection_latency_ms": detection_lat,
        "affected_consumers": affected,
        "blast_radius": len(affected),
        "isolated": isolated,
        "recovered": recovered,
        "recovery_time_ms": recovery_time,
        "recovery_latency_ms": recovery_latency,
        "last_event_time_ms": last_event_time,
        "resyncs": sum(c.resyncs for c in consumers.values()),
        "tolerated_gaps": sum(c.tolerated_gaps for c in consumers.values()),
        "accepted_counts": {
            c: consumers[c].accepted_count for c in CONSUMER_NAMES
        },
        "rejected_counts": {
            c: consumers[c].rejected_count for c in CONSUMER_NAMES
        },
        "final_states": {
            c: str(consumers[c].state) for c in CONSUMER_NAMES
        },
        "inversion_events": supervisor.inversion_events,
        "inversion_affected": dict(supervisor.inversion_affected),
        "latency_violations": dict(supervisor.latency_violations),
        "max_latency_ms": supervisor.max_latency_ms,
        "max_latency_by_consumer": dict(supervisor.max_latency_by_consumer),
        "queue_overflows": {
            str(level): count
            for level, count in sorted(
                supervisor.queue_overflow_by_level.items()
            )
        },
        "queue_overflow_total": supervisor.queue_overflow_total,
        "max_queue_depth": scheduler.max_queue_depth(),
        "max_level_depth": scheduler.max_level_depth(),
        "audit_checks": supervisor.audit_checks,
        "audit_failures": supervisor.audit_failures,
        "filter_rejects": dict(filter_rejects),
        "unrouted": unrouted,
        "frames_emitted": frames_emitted,
        "phase_ms": base_phase,
        "healthy_end": recovered,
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
        "affected_consumers": raw["affected_consumers"],
        "accepted_counts": raw["accepted_counts"],
        "final_states": raw["final_states"],
        "inversion_events": raw["inversion_events"],
        "latency_violations": raw["latency_violations"],
        "queue_overflows": raw["queue_overflows"],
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
    false_alarm = bool(
        raw["seen_reasons"]
        or any(raw["rejected_counts"].values())
        or any(s != "NOMINAL" for s in raw["final_states"].values())
        or raw["resyncs"]
        or raw["inversion_events"]
        or sum(raw["latency_violations"].values())
        or raw["queue_overflow_total"]
        or raw["audit_failures"]
        or not raw["healthy_end"]
    )
    return {
        "key": spec.key,
        "trial": trial,
        "seed": seed,
        "false_alarm": false_alarm,
        "seen_reasons": raw["seen_reasons"],
        "final_states": raw["final_states"],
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
        "affected_consumers": sorted(
            {p for r in results for p in r["affected_consumers"]}
        ),
        "first_detection_latency_ms": _lat("first_detection_latency_ms"),
        "consumer_first_latency_ms": _lat("consumer_first_latency_ms"),
        "detection_latency_ms": _lat("detection_latency_ms"),
        "recovery_latency_ms": _lat("recovery_latency_ms"),
        "control_trials": len(controls),
        "control_false_alarms": sum(1 for c in controls if c["false_alarm"]),
        "resyncs": _stats([r["resyncs"] for r in results]),
        "tolerated_gaps": _stats([r["tolerated_gaps"] for r in results]),
        "inversion_events": _stats([r["inversion_events"] for r in results]),
        "inversion_affected": {
            c: sum(r["inversion_affected"][c] for r in results)
            for c in CONSUMER_NAMES
        },
        "latency_violations": {
            c: sum(r["latency_violations"][c] for r in results)
            for c in CONSUMER_NAMES
        },
        "latency_violation_total": sum(
            sum(r["latency_violations"].values()) for r in results
        ),
        "max_latency_ms": _stats([r["max_latency_ms"] for r in results]),
        "max_latency_by_consumer": {
            c: max(r["max_latency_by_consumer"][c] for r in results)
            if results
            else 0
            for c in CONSUMER_NAMES
        },
        "queue_overflows": {
            str(level): sum(int(r["queue_overflows"].get(str(level), 0))
                            for r in results)
            for level in range(PRIORITY_LEVELS)
        },
        "queue_overflow_per_trial": _stats(
            [r["queue_overflow_total"] for r in results]
        ),
        "max_queue_depth": _stats([r["max_queue_depth"] for r in results]),
        "max_level_depth": _stats([r["max_level_depth"] for r in results]),
        "audit_failures": _stats([r["audit_failures"] for r in results]),
        "final_states": {
            c: sorted({r["final_states"][c] for r in results})
            for c in CONSUMER_NAMES
        },
        "accepted_counts": {
            c: _stats([r["accepted_counts"][c] for r in results])
            for c in CONSUMER_NAMES
        },
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    rng = SplitMix64(seed)
    base_phase = rng.randrange(0, MESSAGE_PERIOD_MS)
    if family == "normal_single_gap_wrap_and_reload":
        seqs: dict[int, int] = {
            msg: rng.randrange(0, COUNTER_MOD) for msg in MESSAGE_IDS
        }
        seqs[MSG_BRAKE_REQ] = 65530 + rng.randrange(0, 4)
    else:
        seqs = {msg: rng.randrange(0, COUNTER_MOD) for msg in MESSAGE_IDS}
    base_values: dict[int, tuple[int, int, int]] = {
        msg: _base_signals(msg, rng) for msg in MESSAGE_IDS
    }
    end_ms = SIM_END_MS

    scheduler = EgressScheduler()
    supervisor = GatewaySupervisor()
    consumers: dict[str, EgressConsumer] = {
        name: EgressConsumer(name, EXPECTED_BY_CONSUMER[name])
        for name in CONSUMER_NAMES
    }
    table = GOLDEN_TABLE
    offsets = (
        {msg: 0 for msg in MESSAGE_IDS}
        if family == "normal_phase_collision_queueing"
        else dict(STAGGER_OFFSETS)
    )
    next_emit: dict[int, int] = {
        msg: (base_phase + offsets[msg]) % MESSAGE_PERIOD_MS
        for msg in MESSAGE_IDS
    }
    pending: dict[int, list[QueuedFrame]] = {}
    frame_index: dict[int, int] = {msg: 0 for msg in MESSAGE_IDS}
    health: list[bool] = []
    frames_emitted = 0
    drops_injected = 0
    table_reloads = 0
    counter_wraps = 0

    for t in range(0, end_ms):
        if family == "normal_single_gap_wrap_and_reload" and t == TABLE_RELOAD_AT_MS:
            table = RouteTable(GOLDEN_ROWS)
            table_reloads += 1
        due_frames = pending.pop(t, None)
        if due_frames:
            for frame in due_frames:
                consumers[frame.dst].receive(t, frame)
        for msg in MESSAGE_IDS:
            if t != next_emit[msg]:
                continue
            if (
                family == "normal_single_gap_wrap_and_reload"
                and frame_index[msg] == SINGLE_MISS_FRAME[msg]
            ):
                drops_injected += 1
                next_emit[msg] = t + MESSAGE_PERIOD_MS
                frame_index[msg] += 1
                seqs[msg] = (seqs[msg] + 1) % COUNTER_MOD
                if seqs[msg] == 0:
                    counter_wraps += 1
                continue
            row = GOLDEN_BY_MSG[msg]
            frame_index[msg] += 1
            flags = SAFETY_FLAG if row.safety else 0
            raw = encode_pdu(
                row.src_port,
                msg,
                seqs[msg],
                INGRESS_PRIORITY_FIELD,
                PAYLOAD_LEN,
                flags,
                encode_payload(base_values[msg]),
            )
            pdu = decode_pdu(raw)
            routes = table.lookup(pdu.msg_id)
            for route in routes:
                if pdu.src_port != route.src_port or pdu.dlc != route.dlc:
                    continue
                signals = decode_signals(pdu.msg_id, pdu.payload)
                if not signals_in_range(route.signals, signals):
                    continue
                qf = QueuedFrame(
                    emit_t=t,
                    dst=route.dst,
                    msg_id=route.msg_id,
                    name=route.name,
                    src_port=pdu.src_port,
                    seq=pdu.seq,
                    priority=route.priority,
                    dlc=pdu.dlc,
                    flags=pdu.flags,
                    signals=signals,
                    safety=route.safety,
                )
                if not scheduler.enqueue(qf):
                    supervisor.note_overflow(t, route.priority)
            frames_emitted += 1
            seqs[msg] = (seqs[msg] + 1) % COUNTER_MOD
            if seqs[msg] == 0:
                counter_wraps += 1
            next_emit[msg] = t + MESSAGE_PERIOD_MS
        tx_frame = scheduler.dequeue()
        if tx_frame is not None:
            if not tx_frame.safety and scheduler.waiting_safety > 0:
                supervisor.note_priority_inversion(
                    t, scheduler.waiting_safety_dsts()
                )
            latency = t + EGRESS_SLOT_MS - tx_frame.emit_t
            supervisor.note_latency(t, tx_frame, latency)
            pending.setdefault(t + EGRESS_SLOT_MS, []).append(tx_frame)
        for con in consumers.values():
            con.step(t)
        if supervisor.audit_due(t):
            supervisor.check_table(t, table, GOLDEN_DIGEST)
        healthy = (
            all(c.state is ConsumerState.NOMINAL for c in consumers.values())
            and not any(c.loss_latched for c in consumers.values())
            and not supervisor.audit_mismatch
            and not supervisor.anomaly_active(t)
        )
        health.append(healthy)

    reasons = sorted(
        {f"{c}:{k}" for c in CONSUMER_NAMES for k in consumers[c].fault_counts}
        | {f"gw:{k}" for k in supervisor.fault_counts}
    )
    false_alarm = bool(
        reasons
        or any(c.rejected_count for c in consumers.values())
        or any(
            c.state is not ConsumerState.NOMINAL for c in consumers.values()
        )
        or sum(supervisor.latency_violations.values())
        or supervisor.inversion_events
        or supervisor.queue_overflow_total
        or supervisor.audit_failures
        or not health[-1]
        or supervisor.audit_mismatch
    )
    return {
        "family": family,
        "false_alarm": false_alarm,
        "frames_published": frames_emitted,
        "accepted_counts": {
            c: consumers[c].accepted_count for c in CONSUMER_NAMES
        },
        "rejected_counts": {
            c: consumers[c].rejected_count for c in CONSUMER_NAMES
        },
        "tolerated_gaps": sum(c.tolerated_gaps for c in consumers.values()),
        "resyncs": sum(c.resyncs for c in consumers.values()),
        "counter_wraps": counter_wraps,
        "drops_injected": drops_injected,
        "table_reloads": table_reloads,
        "inversion_events": supervisor.inversion_events,
        "latency_violation_total": sum(supervisor.latency_violations.values()),
        "queue_overflow_total": supervisor.queue_overflow_total,
        "audit_failures": supervisor.audit_failures,
        "max_queue_depth": scheduler.max_queue_depth(),
        "max_level_depth": scheduler.max_level_depth(),
        "max_latency_ms": supervisor.max_latency_ms,
        "final_states": {
            c: str(consumers[c].state) for c in CONSUMER_NAMES
        },
        "health_end": health[-1],
        "reasons": reasons,
    }


def _summarize_normal(
    family: str, runs: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    trials = len(runs)
    false_alarms = sum(1 for r in runs if r["false_alarm"])
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "frames_published_total": sum(r["frames_published"] for r in runs),
        "accepted_total": sum(
            sum(r["accepted_counts"].values()) for r in runs
        ),
        "accepted_by_consumer": {
            c: _stats([r["accepted_counts"][c] for r in runs])
            for c in CONSUMER_NAMES
        },
        "frames_per_trial": _stats([r["frames_published"] for r in runs]),
        "rejected_total": sum(
            sum(r["rejected_counts"].values()) for r in runs
        ),
        "tolerated_gaps_total": sum(r["tolerated_gaps"] for r in runs),
        "resyncs_total": sum(r["resyncs"] for r in runs),
        "counter_wraps_total": sum(r["counter_wraps"] for r in runs),
        "drops_injected_total": sum(r["drops_injected"] for r in runs),
        "table_reloads_total": sum(r["table_reloads"] for r in runs),
        "inversion_events_total": sum(r["inversion_events"] for r in runs),
        "latency_violation_total": sum(
            r["latency_violation_total"] for r in runs
        ),
        "queue_overflow_total": sum(r["queue_overflow_total"] for r in runs),
        "audit_failures_total": sum(r["audit_failures"] for r in runs),
        "max_queue_depth": max(r["max_queue_depth"] for r in runs),
        "max_level_depth": max(r["max_level_depth"] for r in runs),
        "max_latency_ms": max(r["max_latency_ms"] for r in runs),
        "final_states": {
            c: sorted({r["final_states"][c] for r in runs})
            for c in CONSUMER_NAMES
        },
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
        "frames_published": sum(r["frames_published"] for r in all_runs),
        "accepted_total": sum(
            sum(r["accepted_counts"].values()) for r in all_runs
        ),
        "rejected_total": sum(
            sum(r["rejected_counts"].values()) for r in all_runs
        ),
        "tolerated_drops": sum(r["tolerated_gaps"] for r in all_runs),
        "resyncs": sum(r["resyncs"] for r in all_runs),
        "counter_wraps": sum(r["counter_wraps"] for r in all_runs),
        "drops_injected": sum(r["drops_injected"] for r in all_runs),
        "table_reloads": sum(r["table_reloads"] for r in all_runs),
        "inversion_events": sum(r["inversion_events"] for r in all_runs),
        "latency_violation_total": sum(
            r["latency_violation_total"] for r in all_runs
        ),
        "queue_overflow_total": sum(
            r["queue_overflow_total"] for r in all_runs
        ),
        "audit_failures": sum(r["audit_failures"] for r in all_runs),
        "max_queue_depth": max(r["max_queue_depth"] for r in all_runs),
        "max_level_depth": max(r["max_level_depth"] for r in all_runs),
        "max_latency_ms": max(r["max_latency_ms"] for r in all_runs),
        "reasons": sorted({r for run in all_runs for r in run["reasons"]}),
    }


# ── 고정 벡터 · 재현 ─────────────────────────────────────────────────────────


def _frame_for(
    msg_id: int,
    seq: int,
    *,
    src_port: str | None = None,
    priority: int | None = None,
    dlc: int | None = None,
    flags: int | None = None,
    signals: tuple[int, int, int] | None = None,
    emit_t: int = 0,
) -> QueuedFrame:
    """벡터·테스트용 QueuedFrame(골든 행 값 기본)."""
    row = GOLDEN_BY_MSG[msg_id]
    return QueuedFrame(
        emit_t=emit_t,
        dst=row.dst,
        msg_id=row.msg_id,
        name=row.name,
        src_port=row.src_port if src_port is None else src_port,
        seq=seq,
        priority=row.priority if priority is None else priority,
        dlc=row.dlc if dlc is None else dlc,
        flags=(SAFETY_FLAG if row.safety else 0) if flags is None else flags,
        signals=signals if signals is not None else (0, 0, 0),
        safety=row.safety,
    )


def _consumer_script() -> dict[str, Any]:
    """ADAS 컨슈머 경계 벡터 — 프레임 열을 넣고 판정 열을 돌려준다."""
    rx = EgressConsumer("ADAS", EXPECTED_BY_CONSUMER["ADAS"])
    steps: list[tuple[str, QueuedFrame, int]] = [
        ("good_0", _frame_for(MSG_BRAKE_REQ, 0), 10),
        ("good_1", _frame_for(MSG_BRAKE_REQ, 1), 20),
        ("gap_3_delta2", _frame_for(MSG_BRAKE_REQ, 3), 30),
        ("dup_3", _frame_for(MSG_BRAKE_REQ, 3), 40),
        ("good_4", _frame_for(MSG_BRAKE_REQ, 4), 50),
        ("jump_10", _frame_for(MSG_BRAKE_REQ, 10), 60),
        ("good_11", _frame_for(MSG_BRAKE_REQ, 11), 70),
        ("leak_door", _frame_for(MSG_DOOR_STATUS, 1), 80),
        ("leak_door_again", _frame_for(MSG_DOOR_STATUS, 2), 90),
        ("heal_12", _frame_for(MSG_BRAKE_REQ, 12), 100),
        ("heal_13", _frame_for(MSG_BRAKE_REQ, 13), 110),
        ("heal_14", _frame_for(MSG_BRAKE_REQ, 14), 120),
        ("spoof_15", _frame_for(MSG_BRAKE_REQ, 15, src_port="BD"), 130),
        ("short_15", _frame_for(MSG_BRAKE_REQ, 15, dlc=SHORT_DLC), 140),
        ("good_15", _frame_for(MSG_BRAKE_REQ, 15), 150),
        (
            "range_16",
            _frame_for(MSG_BRAKE_REQ, 16, signals=(250, 100, 0)),
            160,
        ),
        ("good_17", _frame_for(MSG_BRAKE_REQ, 17), 170),
        ("steer_good_0", _frame_for(MSG_STEER_ANGLE, 0), 180),
    ]
    trace: list[dict[str, Any]] = []
    for name, frame, t in steps:
        out = rx.receive(t, frame)
        trace.append(
            {
                "step": name,
                "t": t,
                "accepted": out.accepted,
                "reason": out.reason,
                "state": out.state,
                "last_seq": rx.last_seq.get(frame.msg_id),
            }
        )

    # 타임아웃 경계: 마지막 수신 100 ms → 129 ms NOMINAL · 130 ms SAFE
    to_rx = EgressConsumer("ADAS", EXPECTED_BY_CONSUMER["ADAS"])
    to_rx.receive(100, _frame_for(MSG_BRAKE_REQ, 1))
    to_rx.receive(100, _frame_for(MSG_STEER_ANGLE, 1))
    to_rx.step(129)
    state_129 = str(to_rx.state)
    to_rx.step(130)
    state_130 = str(to_rx.state)
    timeout_counts = dict(to_rx.fault_counts)
    # 타임아웃 뒤 첫 프레임은 재동기로 받는다(시퀀스 점프 오류 없음)
    after = to_rx.receive(140, _frame_for(MSG_BRAKE_REQ, 50))
    resync_after_timeout = {
        "accepted": after.accepted,
        "reason": after.reason,
        "resyncs": to_rx.resyncs,
        "state": after.state,
    }

    return {
        "trace": trace,
        "timeout": {
            "state_129": state_129,
            "state_130": state_130,
            "fault_counts": timeout_counts,
            "after": resync_after_timeout,
        },
    }


def _scheduler_vectors() -> dict[str, Any]:
    """스케줄러 경계 벡터 — 정상/역전 순서 · 오버플로 · 안전 대기 수."""
    frames = [
        _frame_for(MSG_BRAKE_REQ, 1, emit_t=10),
        _frame_for(MSG_DOOR_STATUS, 1, emit_t=10),
        _frame_for(MSG_DIAG_HEARTBEAT, 1, emit_t=10),
    ]
    normal = EgressScheduler()
    inverted = EgressScheduler()
    for item in frames:
        normal.enqueue(item)
        inverted.enqueue(item)
    normal_order: list[str] = []
    inv_order: list[str] = []
    for _ in range(3):
        nf = normal.dequeue()
        inf = inverted.dequeue(inverted=True)
        if nf is None or inf is None:
            raise RuntimeError("scheduler vector dequeue returned None")
        normal_order.append(nf.name)
        inv_order.append(inf.name)

    # 안전 대기 수 추적
    probe = EgressScheduler()
    probe.enqueue(frames[0])
    waiting_after_safety = probe.waiting_safety
    probe.dequeue()
    waiting_after_dequeue = probe.waiting_safety

    # 큐 용량 8칸 — 9번째는 오버플로
    overflow = EgressScheduler()
    results = [
        overflow.enqueue(_frame_for(MSG_DOOR_STATUS, seq)) for seq in range(9)
    ]
    return {
        "normal_order": normal_order,
        "inverted_order": inv_order,
        "waiting_after_safety": waiting_after_safety,
        "waiting_after_dequeue": waiting_after_dequeue,
        "overflow_results": results,
        "overflow_counts": overflow.overflow_counts[5],
        "max_depth": overflow.max_depth[5],
        "max_total_depth": overflow.max_queue_depth(),
    }


def build_vectors() -> dict[str, Any]:
    raw_pdu = encode_pdu(
        "PT", MSG_BRAKE_REQ, 5, 1, 8, SAFETY_FLAG, encode_payload((24, 180, 3))
    )
    pdu = decode_pdu(raw_pdu)
    flipped = bytearray(raw_pdu)
    flipped[PDU_LEN - 1] ^= 0x01
    flipped_pdu = decode_pdu(bytes(flipped))
    steer_raw = encode_pdu(
        "CH", MSG_STEER_ANGLE, 7, 1, 8, SAFETY_FLAG, encode_payload((-1234, 50, 300))
    )
    steer_pdu = decode_pdu(steer_raw)

    table = GOLDEN_TABLE
    mirror = RouteTable(GOLDEN_ROWS + (replace(GOLDEN_BY_MSG[MSG_BRAKE_REQ],
                                               dst="BODY"),))

    lo0, hi0 = wilson_interval_pct(0, 600)
    lo200, hi200 = wilson_interval_pct(0, 200)
    lof, hif = wilson_interval_pct(200, 200)
    lo180, hi180 = wilson_interval_pct(180, 200)

    replay_spec = SCENARIO_BY_KEY["route_poison_steer_to_body"]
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
    first_gw = next((ev for ev in trace if ev["kind"] == "gw_fault"), None)
    first_audit = next((ev for ev in trace if ev["kind"] == "audit"), None)

    return {
        "crc": {
            "crc16_ccitt_false_123456789": f"{crc16_ccitt_false(b'123456789'):04X}",
            "crc16_empty": f"{crc16_ccitt_false(b''):04X}",
            "crc32_iso_hdlc_123456789": f"{crc32_iso_hdlc(b'123456789'):08X}",
            "crc32_empty": f"{crc32_iso_hdlc(b''):08X}",
        },
        "pdu": {
            "hex": raw_pdu.hex().upper(),
            "len": len(raw_pdu),
            "body_hex": raw_pdu[:16].hex().upper(),
            "crc_hex": f"{pdu.crc:04X}",
            "src_port": pdu.src_port,
            "msg_id": pdu.msg_id,
            "seq": pdu.seq,
            "priority": pdu.priority,
            "dlc": pdu.dlc,
            "flags": pdu.flags,
            "safety": pdu.safety,
            "crc_ok": pdu.crc_ok,
            "signals": list(decode_signals(pdu.msg_id, pdu.payload)),
            "flipped_crc_ok": flipped_pdu.crc_ok,
        },
        "pdu_steer": {
            "hex": steer_raw.hex().upper(),
            "src_port": steer_pdu.src_port,
            "signals": list(decode_signals(steer_pdu.msg_id, steer_pdu.payload)),
        },
        "table": {
            "rows": len(table.rows),
            "digest": table.digest(),
            "msg_ids": [row.msg_id for row in table.rows],
            "priorities": {
                f"{row.msg_id:03X}": row.priority for row in table.rows
            },
            "dsts": {f"{row.msg_id:03X}": row.dst for row in table.rows},
            "mirror_digest_differs": mirror.digest() != table.digest(),
            "mirror_rows": len(mirror.rows),
            "canonical_len": len(table.canonical()),
        },
        "consumer": _consumer_script(),
        "scheduler": _scheduler_vectors(),
        "fault_codes": {
            "route_leak": fault_code_hex("route_leak"),
            "route_loss": fault_code_hex("route_loss"),
            "priority_inversion": fault_code_hex("priority_inversion"),
            "route_table_integrity_error": fault_code_hex(
                "route_table_integrity_error"
            ),
        },
        "wilson": {
            "zero_n600": [lo0, hi0],
            "zero_n200": [lo200, hi200],
            "full_n200": [lof, hif],
            "n180_n200": [lo180, hi180],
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
            "first_gw_fault": first_gw,
            "first_audit": first_audit,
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
        "normal_trials": normal["trials"],
        "normal_false_alarms": normal["false_alarms"],
        "normal_wilson95_upper_pct": normal["wilson95_upper_pct"],
    }
    totals["inversion_events"] = sum(
        r["inversion_events"] for k in scenarios for r in results_by_key[k]
    )
    totals["latency_violations"] = sum(
        sum(r["latency_violations"].values())
        for k in scenarios
        for r in results_by_key[k]
    )
    totals["queue_overflows"] = sum(
        r["queue_overflow_total"] for k in scenarios for r in results_by_key[k]
    )
    totals["audit_failures"] = sum(
        r["audit_failures"] for k in scenarios for r in results_by_key[k]
    )
    totals["resyncs"] = sum(
        r["resyncs"] for k in scenarios for r in results_by_key[k]
    )
    totals["tolerated_gaps"] = sum(
        r["tolerated_gaps"] for k in scenarios for r in results_by_key[k]
    )

    elapsed = round(time.perf_counter() - started, 3)
    thresholds = {
        "message_period_ms": MESSAGE_PERIOD_MS,
        "egress_slot_ms": EGRESS_SLOT_MS,
        "priority_levels": PRIORITY_LEVELS,
        "queue_capacity_per_priority": QUEUE_CAPACITY_PER_PRIORITY,
        "message_timeout_ms": MESSAGE_TIMEOUT_MS,
        "safe_error_threshold": SAFE_ERROR_THRESHOLD,
        "heal_valid_frames": 3,
        "max_tolerated_gap": MAX_TOLERATED_GAP,
        "counter_mod": COUNTER_MOD,
        "audit_period_ms": AUDIT_PERIOD_MS,
        "audit_phase_ms": AUDIT_PHASE_MS,
        "gw_anomaly_clear_ms": GW_ANOMALY_CLEAR_MS,
        "latency_budget_adas_ms": LATENCY_BUDGET_MS["ADAS"],
        "latency_budget_body_ms": LATENCY_BUDGET_MS["BODY"],
        "latency_budget_diag_ms": LATENCY_BUDGET_MS["DIAG"],
        "fault_start_ms": FAULT_START_MS,
        "fault_end_ms": FAULT_END_MS,
        "burst_end_ms": BURST_END_MS,
        "sim_end_ms": SIM_END_MS,
        "short_dlc": SHORT_DLC,
        "spoof_offset_ms": SPOOF_OFFSET_MS,
        "table_reload_at_ms": TABLE_RELOAD_AT_MS,
        "pdu_len": PDU_LEN,
        "payload_len": PAYLOAD_LEN,
        "source_port_count": len(SOURCE_PORTS),
        "consumer_count": len(CONSUMER_NAMES),
        "message_count": len(MESSAGE_IDS),
        "golden_table_digest": GOLDEN_DIGEST,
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
        description="차량 SW QA #14 게이트웨이 라우팅 결함 주입 시뮬레이션"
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
