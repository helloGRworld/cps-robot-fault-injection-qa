"""차량 SW QA #13 — SOME/IP 페이로드 위 E2E 보호·팬아웃 결함 주입 시뮬레이션.

경로: 프로바이더(SOME/IP 이벤트 통지 + E2E DataID·16비트 카운터·CRC-32) → 팬아웃
라우터(포트별 큐 8칸·지연·백프레셔) → 컨슈머 A·B·C(각자 E2E 수신기 + 플라우지빌리티)
+ 팬아웃 감독관(분열 판정·값 불일치·포트 유실·큐 오버플로).

  · 정상 3갈래 × 200회 — 정상 팬아웃, 포트별 지터 + 단일 드롭 + 카운터 랩,
    컨슈머 C 중도 구독·해지 → 오탐 0 확인
  · 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회
     1. port_a_payload_bitflip_crc — 포트 A 사본의 속도 비트 1개 반전(CRC-32)
     2. all_ports_payload_bitflip_crc — 세 포트 모두 속도 비트 반전
     3. port_b_router_loss_sequence — 포트 B 3프레임 중 2프레임 드롭(팬아웃 유실)
     4. ports_a_c_reorder_sequence — 포트 A·C 프레임 쌍 순서 뒤바뀜
     5. port_a_duplicate_repeated_counter — 포트 A 모든 프레임 중복 배달
     6. port_c_cross_event_data_id_mismatch — 포트 C 에 다른 이벤트(DataID) 페이로드
     7. consumer_b_stale_counter_restore — 컨슈머 B 카운터 NVM 복원 오류
     8. provider_restart_counter_reset — 프로바이더 E2E 재초기화(카운터 0)
     9. provider_truncated_payload_length — 페이로드 4바이트 잘림
    10. port_c_slow_consumer_queue_overflow — 컨슈머 C 130 ms 정지 → 포트 큐 오버플로
    11. port_c_e2e_disabled_bitflip_divergence — C E2E 검사 꺼짐 + 비트 반전 → 값 불일치
    12. all_ports_e2e_valid_range_violation — E2E 는 유효하나 400 km/h 범위 이탈
    13. provider_scale_bias_valid_e2e — 프로바이더 +2.5 % 배율 오차(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/someip_e2e_fanout/fanout_sim.py \\
        --json reports/vehicle-sw-fanout13/run.json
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

from experiments.vehicle_sw.someip_e2e_fanout.e2e_fanout import (
    ACCEL_MAX_G,
    ACCEL_MIN_G,
    BASE_SEED,
    BRAKE_MAX_PCT,
    BRAKE_MIN_PCT,
    COUNTER_MOD,
    DATA_ID_DYNAMICS,
    DATA_ID_OTHER,
    DATA_LEN,
    DEFAULT_TRIALS,
    E2E_HEADER_LEN,
    E2E_PAYLOAD_LEN,
    EVENT_PERIOD_MS,
    EVENT_TIMEOUT_MS,
    FAULT_LABELS,
    GEAR_MAX,
    GEAR_MIN,
    HEAL_VALID_FRAMES,
    MAX_DELTA_COUNTER,
    NOTIFICATION_LEN,
    PORT_LOSS_EXPECTED,
    PORT_LOSS_MIN_COUNT,
    PORT_LOSS_MIN_RATIO_PCT,
    PORT_LOSS_WINDOW_MS,
    PORT_NAMES,
    RESYNC_AFTER_ERRORS,
    ROUTER_BASE_DELAY_MS,
    ROUTER_DRAIN_PER_TICK,
    ROUTER_PORT_CAPACITY,
    SAFE_ERROR_THRESHOLD,
    SOMEIP_HEADER_LEN,
    SOMEIP_MESSAGE_ID_OTHER,
    SPEED_MAX_KMH,
    SPEED_MIN_KMH,
    SUPERVISOR_SESSION_SETTLE_MS,
    YAW_RATE_MAX_DPS,
    YAW_RATE_MIN_DPS,
    ConsumerState,
    DynamicsData,
    E2eReceiver,
    FanoutRouter,
    FanoutSupervisor,
    crc32_iso_hdlc,
    decode_dynamics,
    decode_e2e_payload,
    decode_notification,
    dynamics_in_range,
    encode_dynamics,
    encode_e2e_payload,
    encode_notification,
    fault_code_hex,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #13: SOME/IP E2E 보호·다중 컨슈머 팬아웃 결함 주입"
EXPERIMENT = "vehicle_sw/someip_e2e_fanout"

#: 시나리오 공통 결함 창 [300, 600) ms, 시뮬레이션 종료 1200 ms.
FAULT_START_MS = 300
FAULT_END_MS = 600
SIM_END_MS = 1200
#: 느린 컨슈머 시나리오의 결함 창 끝(정지 300~430 ms).
SLOW_CONSUMER_END_MS = 430

#: 프로바이더 배율 오차(의도된 한계, +2.5 %).
BIAS_PCT = 2.5
#: E2E 는 유효하지만 범위를 벗어나는 차속(의도된 시나리오 12).
RANGE_VIOLATION_SPEED_KMH = 400.0
#: 포트 A·C·B 비트 반전 마스크(속도 raw 1024 = 10.24 km/h).
SPEED_BIT_MASK = 0x0400
#: 잘린 페이로드의 데이터 길이(12 → 8바이트).
TRUNCATED_DATA_LEN = 8
#: 컨슈머 B 카운터 NVM 복원 오차(8칸 뒤).
STALE_COUNTER_BACKSTEP = 8
STALE_RESTORE_AT_MS = 400
#: 프로바이더 E2E 재초기화 시각(시나리오 8).
RESTART_AT_MS = 400

#: 정상 3갈래 — 컨슈머 C 중도 구독·해지 시각.
LATE_JOIN_MS = 300
LATE_LEAVE_MS = 800
#: 정상 갈래 2 — 포트별 단일 드롭 프레임 인덱스(서로 다른 시각).
SINGLE_DROP_FRAME: dict[str, int] = {"A": 17, "B": 44, "C": 73}

MASK64 = 0xFFFFFFFFFFFFFFFF

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_nominal_fanout",
    "normal_jitter_single_drop_and_wrap",
    "normal_late_join_and_leave",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_nominal_fanout": "정상 팬아웃(3컨슈머·지연 1~2 ms)",
    "normal_jitter_single_drop_and_wrap": (
        "지연 1~6 ms + 포트별 단일 드롭 + 카운터 랩"
    ),
    "normal_late_join_and_leave": "컨슈머 C 중도 구독(300 ms)·해지(800 ms)",
}


def reason_label(key: str) -> str:
    """'A:e2e_crc_error' · 'supervisor:fanout_port_loss' 를 한글 라벨로."""
    scope, _, kind = key.partition(":")
    base = FAULT_LABELS.get(kind, kind)
    if scope == "supervisor":
        return f"감독관: {base}"
    return f"{scope}: {base}"


@dataclass(frozen=True)
class ScenarioSpec:
    """팬아웃 시나리오 한 종의 계약 메타데이터."""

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


ALL_PORTS: tuple[str, ...] = PORT_NAMES

SCENARIO_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="port_a_payload_bitflip_crc",
        label="포트 A 사본 속도 비트 반전 → A 만 CRC-32 오류",
        family="crc",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("A:e2e_crc_error",),
        expected_affected=("A",),
        description=(
            "300~600 ms 포트 A 사본의 speed_raw 비트 하나(0x0400)를 반전한다. "
            "A 는 매 프레임 CRC-32 불일치로 거부·SAFE, B·C 는 정상 수용. "
            "복구 창에서 카운터 점프(30칸)를 3연속 시퀀스 오류 뒤 재동기로 흡수한다."
        ),
    ),
    ScenarioSpec(
        key="all_ports_payload_bitflip_crc",
        label="세 포트 모두 속도 비트 반전 → 전 컨슈머 CRC-32 오류",
        family="crc",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("A:e2e_crc_error", "B:e2e_crc_error", "C:e2e_crc_error"),
        expected_affected=ALL_PORTS,
        description=(
            "300~600 ms 프로바이더 사본 전체에서 speed_raw 비트가 반전된다. 세 "
            "컨슈머가 같은 시각에 CRC-32 불일치로 거부·SAFE — 오염 값 적용 0회."
        ),
    ),
    ScenarioSpec(
        key="port_b_router_loss_sequence",
        label="포트 B 3프레임 중 2프레임 드롭 → 시퀀스 오류·포트 유실",
        family="fanout",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "B:e2e_sequence_error",
            "supervisor:fanout_port_loss",
        ),
        expected_affected=("B",),
        description=(
            "300~600 ms 라우터가 포트 B 에서 3프레임 중 2프레임을 버린다. B 는 "
            "카운터 델타 3·6·9 로 연속 시퀀스 오류·SAFE, 감독관은 B 유실(100 ms 창 "
            "50 % 미만)을 잡는다. A·C 는 정상."
        ),
    ),
    ScenarioSpec(
        key="ports_a_c_reorder_sequence",
        label="포트 A·C 프레임 쌍 순서 반전 → 카운터 역행 시퀀스 오류",
        family="fanout",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("A:e2e_sequence_error", "C:e2e_sequence_error"),
        expected_affected=("A", "C"),
        description=(
            "300~600 ms 포트 A·C 에서 프레임 쌍을 맞바꿔 배달한다(30,31 → 31,30). "
            "짝수 칸이 먼저 와 델타 2 로 허용되고 뒤따른 칸이 역행(델타 65535)으로 "
            "거부된다. B 는 정상."
        ),
    ),
    ScenarioSpec(
        key="port_a_duplicate_repeated_counter",
        label="포트 A 모든 프레임 중복 배달 → 카운터 반복(델타 0)",
        family="fanout",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("A:e2e_repeated_counter",),
        expected_affected=("A",),
        description=(
            "300~600 ms 라우터가 포트 A 에 같은 프레임을 두 번 배달한다. 두 번째 "
            "사본은 카운터 델타 0 으로 거부, 다음 프레임 델타 1 은 수용되어 B·C 는 "
            "영향 없다."
        ),
    ),
    ScenarioSpec(
        key="port_c_cross_event_data_id_mismatch",
        label="포트 C 에 다른 이벤트(DataID 0x1A14) 페이로드 → DataID 불일치",
        family="fanout",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("C:e2e_data_id_mismatch",),
        expected_affected=("C",),
        description=(
            "300~600 ms 라우팅 표 오염으로 포트 C 의 사본에 다른 이벤트(DataID "
            "0x1A14, CRC 는 그 이벤트 기준 유효) 페이로드가 실린다. C 는 DataID "
            "불일치로 거부·SAFE, A·B 는 정상. 감독관은 분열 판정을 남긴다."
        ),
    ),
    ScenarioSpec(
        key="consumer_b_stale_counter_restore",
        label="컨슈머 B 카운터 NVM 복원 오차(8칸 뒤) → 시퀀스 오류·재동기",
        family="consumer",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=STALE_RESTORE_AT_MS,
        expected_reasons=("B:e2e_sequence_error",),
        expected_affected=("B",),
        description=(
            "t=400 컨슈머 B 가 NVM 에서 8칸 뒤진 카운터 상태를 복원한다. 다음 "
            "프레임부터 델타 9·10·11 로 3연속 시퀀스 오류 뒤 카운터를 재동기하고 "
            "정상 프레임 3연속에 SAFE 를 해제한다."
        ),
    ),
    ScenarioSpec(
        key="provider_restart_counter_reset",
        label="프로바이더 E2E 재초기화(카운터 0) → 세 컨슈머 시퀀스 오류",
        family="provider",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=RESTART_AT_MS,
        expected_reasons=(
            "A:e2e_sequence_error",
            "B:e2e_sequence_error",
            "C:e2e_sequence_error",
        ),
        expected_affected=ALL_PORTS,
        description=(
            "t=400 프로바이더가 E2E 상태를 재초기화해 카운터가 0 부터 다시 오른다. "
            "세 컨슈머 모두 역행(델타 6만대)을 시퀀스 오류로 잡고 3연속 뒤 재동기로 "
            "회복한다."
        ),
    ),
    ScenarioSpec(
        key="provider_truncated_payload_length",
        label="페이로드 4바이트 잘림 → 길이 불일치(세 컨슈머)",
        family="provider",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "A:e2e_length_error",
            "B:e2e_length_error",
            "C:e2e_length_error",
        ),
        expected_affected=ALL_PORTS,
        description=(
            "300~600 ms 프로바이더가 E2E 페이로드를 20 → 16바이트로 잘라 보낸다. "
            "SOME/IP 길이 필드는 24 로 일관되지만 E2E 길이 검사(20)에서 세 컨슈머가 "
            " 모두 거부한다."
        ),
    ),
    ScenarioSpec(
        key="port_c_slow_consumer_queue_overflow",
        label="컨슈머 C 130 ms 정지 → 포트 큐 오버플로·유실·타임아웃",
        family="fanout",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=SLOW_CONSUMER_END_MS,
        expected_reasons=(
            "C:e2e_sequence_error",
            "supervisor:fanout_port_queue_overflow",
        ),
        expected_affected=("C",),
        description=(
            "300~430 ms 컨슈머 C 가 처리 정지(백프레셔)로 포트 C 큐 8칸이 차고 "
            "남은 프레임이 버려진다. C 는 60 ms 타임아웃·SAFE 뒤 큐를 따라잡고, "
            "재개 후 첫 생중계 프레임의 카운터 점프를 시퀀스 오류로 잡는다."
        ),
    ),
    ScenarioSpec(
        key="port_c_e2e_disabled_bitflip_divergence",
        label="컨슈머 C E2E 검사 꺼짐 + 비트 반전 → 값 불일치 감독관",
        family="config",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=("supervisor:fanout_value_divergence",),
        expected_affected=("C",),
        description=(
            "컨슈머 C 의 E2E 검사가 설정 표류로 꺼져 있고, 300~600 ms 포트 C 사본의 "
            "속도 비트가 반전된다. C 는 오염 값(10.24 km/h 낮은 속도)을 그대로 "
            "적용하고 A·B 와 값이 갈린다 — 팬아웃 값 불일치 감독관이 잡는다."
        ),
    ),
    ScenarioSpec(
        key="all_ports_e2e_valid_range_violation",
        label="E2E 는 유효·값은 400 km/h 범위 이탈 → 플라우지빌리티 거부",
        family="plausibility",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "A:plausibility_range_error",
            "B:plausibility_range_error",
            "C:plausibility_range_error",
        ),
        expected_affected=ALL_PORTS,
        description=(
            "300~600 ms 프로바이더가 400 km/h(상한 300)를 정상 E2E 로 보낸다. CRC·"
            "DataID·카운터는 모두 통과하지만 세 컨슈머의 범위 검사가 거부한다 — "
            "E2E 는 무결성, 범위 검사는 타당성이다."
        ),
    ),
    ScenarioSpec(
        key="provider_scale_bias_valid_e2e",
        label="프로바이더 +2.5 % 배율 오차 → 탐지 없음(의도된 한계)",
        family="limitation",
        fault_start_ms=FAULT_START_MS,
        fault_end_ms=FAULT_END_MS,
        expected_reasons=(
            "A:plausibility_range_error",
            "B:plausibility_range_error",
            "C:plausibility_range_error",
            "supervisor:fanout_value_divergence",
        ),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
        description=(
            "300~600 ms 프로바이더가 값을 1.025 배로 부풀려 E2E 를 정상 계산해 보낸다. "
            "세 컨슈머는 같은 값을 수용하고 범위·CRC·카운터 어느 검사에도 걸리지 "
            "않는다 — 탐지 0/200, 최대 값 이탈 2.5 %."
        ),
    ),
)
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIO_SPECS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIO_SPECS)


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


# ── 프레임 조립 도우미 ───────────────────────────────────────────────────────


def _dynamics_point(
    speed_kmh: float,
    yaw_raw: int,
    accel_raw: int,
    brake_pct: int,
    gear: int,
    tick: int,
) -> DynamicsData:
    return DynamicsData(
        speed_raw=int(round(speed_kmh * 100)),
        yaw_raw=yaw_raw,
        accel_raw=accel_raw,
        brake_pct=brake_pct,
        gear=gear,
        flags=0,
        sample_tick=tick & 0xFFFF,
    )


def flip_speed_bit(frame: bytes) -> bytes:
    """SOME/IP 이벤트 사본의 speed_raw 비트 하나(0x0400)를 반전한다."""
    if len(frame) != NOTIFICATION_LEN:
        raise ValueError(f"notification must be {NOTIFICATION_LEN} bytes")
    buf = bytearray(frame)
    buf[SOMEIP_HEADER_LEN + E2E_HEADER_LEN] ^= (SPEED_BIT_MASK >> 8) & 0xFF
    return bytes(buf)


def truncate_payload(frame: bytes) -> bytes:
    """E2E 페이로드에서 데이터 뒤 4바이트를 잘라 SOME/IP 길이만 다시 맞춘다."""
    if len(frame) != NOTIFICATION_LEN:
        raise ValueError(f"notification must be {NOTIFICATION_LEN} bytes")
    note = decode_notification(frame)
    cut = note.payload[: E2E_HEADER_LEN + TRUNCATED_DATA_LEN]
    return encode_notification(note.session_id, cut)


# ── 시나리오 1회 시뮬레이션 ──────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """1회 시뮬레이션 — 틱 0..end_ms, 1 ms 단위."""
    k = spec.key if inject else None
    rng = SplitMix64(seed)
    phase = rng.randrange(0, EVENT_PERIOD_MS)
    counter0 = rng.randrange(0, COUNTER_MOD)
    base_speed = 55 + rng.randrange(0, 11)
    yaw_raw = -2000 + rng.randrange(0, 4001)
    accel_raw = -200 + rng.randrange(0, 401)
    brake_pct = rng.randrange(0, 21)
    f_start = spec.fault_start_ms
    f_end = spec.fault_end_ms
    end_ms = SIM_END_MS

    router = FanoutRouter()
    consumers: dict[str, E2eReceiver] = {
        p: E2eReceiver(p) for p in PORT_NAMES
    }
    supervisor = FanoutSupervisor()
    for port in PORT_NAMES:
        consumers[port].subscribe(0)
        supervisor.set_subscription(port, True, 0)
    if k == "port_c_e2e_disabled_bitflip_divergence":
        consumers["C"].e2e_enabled = False
    if k == "port_c_slow_consumer_queue_overflow":
        router.set_pause("C", f_start, f_end)

    held_swap: dict[str, tuple[int, bytes] | None] = {"A": None, "C": None}
    counter = counter0
    session = 0
    frame_idx = 0
    next_emit = phase
    stale_done = False
    restart_done = False
    trace: list[dict[str, Any]] = []
    health: list[bool] = []
    max_deviation_pct = 0.0
    max_latency_ms = 0

    def _publish_frame(t: int, speed_kmh: float) -> bytes:
        data = _dynamics_point(
            speed_kmh, yaw_raw, accel_raw, brake_pct, 3, t
        )
        e2e = encode_e2e_payload(DATA_ID_DYNAMICS, counter, encode_dynamics(data))
        return encode_notification(session, e2e)

    def _push(port: str, payload: bytes, sid: int, delay: int | None) -> bool:
        ok = router.enqueue(port, t, sid, payload, delay_ms=delay)
        if not ok:
            supervisor.note_queue_overflow(port, t)
            if collect_trace:
                trace.append({"t": t, "kind": "overflow", "port": port})
        return ok

    for t in range(0, end_ms):
        # 1) 프로바이더 발행 → 포트별 사본 → 라우터 큐
        if t == next_emit:
            session += 1
            in_window = inject and f_start <= t < f_end
            speed_kmh = float(base_speed)
            if in_window and k == "provider_scale_bias_valid_e2e":
                speed_kmh = round(base_speed * (1.0 + BIAS_PCT / 100.0), 4)
            if in_window and k == "all_ports_e2e_valid_range_violation":
                speed_kmh = RANGE_VIOLATION_SPEED_KMH
            if (
                inject
                and k == "provider_restart_counter_reset"
                and not restart_done
                and t >= RESTART_AT_MS
            ):
                counter = 0
                restart_done = True
            frame = _publish_frame(t, speed_kmh)
            if in_window and k == "provider_truncated_payload_length":
                frame = truncate_payload(frame)

            for port in PORT_NAMES:
                payload = frame
                if in_window:
                    if k == "port_a_payload_bitflip_crc" and port == "A":
                        payload = flip_speed_bit(frame)
                    elif k == "all_ports_payload_bitflip_crc":
                        payload = flip_speed_bit(frame)
                    elif (
                        k == "port_c_e2e_disabled_bitflip_divergence"
                        and port == "C"
                    ):
                        payload = flip_speed_bit(frame)
                    elif (
                        k == "port_b_router_loss_sequence"
                        and port == "B"
                        and frame_idx % 3 != 0
                    ):
                        continue
                    elif (
                        k == "port_c_cross_event_data_id_mismatch"
                        and port == "C"
                    ):
                        other = _dynamics_point(
                            0.0, 0, 0, 0, 0, t
                        )
                        other_e2e = encode_e2e_payload(
                            DATA_ID_OTHER, counter, encode_dynamics(other)
                        )
                        payload = (
                            frame[:SOMEIP_HEADER_LEN] + other_e2e
                        )
                if (
                    in_window
                    and k == "ports_a_c_reorder_sequence"
                    and port in held_swap
                ):
                    held = held_swap[port]
                    if held is None:
                        held_swap[port] = (session, payload)
                        continue
                    held_swap[port] = None
                    _push(port, payload, session, ROUTER_BASE_DELAY_MS)
                    _push(port, held[1], held[0], ROUTER_BASE_DELAY_MS + 1)
                    continue
                _push(port, payload, session, None)
                if (
                    in_window
                    and k == "port_a_duplicate_repeated_counter"
                    and port == "A"
                ):
                    _push(port, payload, session, ROUTER_BASE_DELAY_MS + 1)

            frame_idx += 1
            counter = (counter + 1) % COUNTER_MOD
            next_emit = t + EVENT_PERIOD_MS

        # 2) 컨슈머 B 카운터 NVM 복원 오차(결함 주입)
        if (
            inject
            and k == "consumer_b_stale_counter_restore"
            and not stale_done
            and t == max(STALE_RESTORE_AT_MS, f_start)
        ):
            last = consumers["B"].last_counter
            if last is not None:
                consumers["B"].load_counter_snapshot(
                    last - STALE_COUNTER_BACKSTEP
                )
            stale_done = True

        # 3) 라우터 배달 → 컨슈머 판정 → 감독관 기록
        for port in PORT_NAMES:
            con = consumers[port]
            if not con.subscribed or router.is_paused(port, t):
                continue
            for item in router.pop_due(port, t):
                if t - item.published_at > max_latency_ms:
                    max_latency_ms = t - item.published_at
                supervisor.record_delivery(port, t)
                before = con.state
                resyncs_before = con.resyncs
                outcome = con.receive(t, item.payload)
                supervisor.record_verdict(item.session_id, port, outcome, t)
                if collect_trace:
                    if con.resyncs > resyncs_before:
                        trace.append(
                            {
                                "t": t,
                                "kind": "resync",
                                "port": port,
                                "detail": str(con.last_counter),
                            }
                        )
                    if con.state is not before:
                        trace.append(
                            {
                                "t": t,
                                "kind": "state",
                                "port": port,
                                "detail": str(con.state),
                            }
                        )
                    if outcome.reason is not None:
                        trace.append(
                            {
                                "t": t,
                                "kind": "fault",
                                "port": port,
                                "detail": outcome.reason,
                            }
                        )
                if outcome.accepted and outcome.speed_raw is not None:
                    applied = outcome.speed_raw * 0.01
                    dev = abs(applied - base_speed) / base_speed * 100.0
                    if dev > max_deviation_pct:
                        max_deviation_pct = dev

        # 4) 1 ms 틱 — 타임아웃 · 유실 창 · 세션 마감
        for con in consumers.values():
            con.step(t)
        supervisor.step(t)
        healthy = (
            all(c.state is ConsumerState.NOMINAL for c in consumers.values())
            and not supervisor.any_loss_active()
        )
        health.append(healthy)

    # 5) 남은 세션 마감
    supervisor.step(end_ms, final=True)
    if collect_trace:
        for when, kind in supervisor.fault_log:
            trace.append(
                {"t": when, "kind": "sup_fault", "port": "-", "detail": kind}
            )
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

    # 6) 집계
    merged_times: dict[str, int] = {}
    reason_trial_counts: dict[str, int] = {}
    for port in PORT_NAMES:
        for kind, when in consumers[port].fault_times.items():
            merged_times[f"{port}:{kind}"] = when
    for kind, when in supervisor.fault_times.items():
        merged_times[f"supervisor:{kind}"] = when
    for port in PORT_NAMES:
        for kind in consumers[port].fault_counts:
            key = f"{port}:{kind}"
            reason_trial_counts[key] = 1
    for kind in supervisor.fault_counts:
        reason_trial_counts[f"supervisor:{kind}"] = 1
    seen_reasons = tuple(sorted(merged_times))

    detected = all(r in merged_times for r in spec.expected_reasons)
    affected = sorted(
        p
        for p in PORT_NAMES
        if consumers[p].fault_counts or supervisor.divergent_applied[p] > 0
    )
    isolated = set(affected) <= set(spec.expected_affected)

    first_lat = (
        min(merged_times.values()) - f_start if merged_times else None
    )
    consumer_times = [
        when
        for port in PORT_NAMES
        for when in consumers[port].fault_times.values()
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
    recovery_time = last_unhealthy + 1 if (last_unhealthy >= 0 and recovered) else None
    recovery_lat = (
        recovery_time - f_end if recovery_time is not None else None
    )

    raw: dict[str, Any] = {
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
        "recovery_latency_ms": recovery_lat,
        "resyncs": sum(c.resyncs for c in consumers.values()),
        "tolerated_gaps": sum(c.tolerated_gaps for c in consumers.values()),
        "accepted_counts": {
            p: consumers[p].accepted_count for p in PORT_NAMES
        },
        "rejected_counts": {
            p: consumers[p].rejected_count for p in PORT_NAMES
        },
        "final_states": {p: str(consumers[p].state) for p in PORT_NAMES},
        "divergent_applied": dict(supervisor.divergent_applied),
        "unsafe_value_applied": sum(supervisor.divergent_applied.values()),
        "split_sessions": len(supervisor.split_sessions),
        "divergence_sessions": len(supervisor.divergence_sessions),
        "late_verdicts": supervisor.late_verdicts,
        "closed_sessions": supervisor.closed_sessions,
        "queue_overflows": {
            p: router.overflow_counts[p] for p in PORT_NAMES
        },
        "max_queue_depth": max(router.max_depth.values()),
        "loss_events": dict(supervisor.loss_events),
        "max_value_deviation_pct": round(max_deviation_pct, 4),
        "max_latency_ms": max_latency_ms,
        "frames_published": frame_idx,
        "base_speed_kmh": base_speed,
        "phase_ms": phase,
        "counter0": counter0,
        "healthy_end": recovered,
    }
    if collect_trace:
        raw["trace"] = trace
    return raw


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
        "divergent_applied": raw["divergent_applied"],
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
        or raw["unsafe_value_applied"]
        or raw["resyncs"]
        or raw["split_sessions"]
        or raw["divergence_sessions"]
        or any(raw["queue_overflows"].values())
        or raw["max_value_deviation_pct"] > 0.0
        or not raw["healthy_end"]
        or len(set(raw["accepted_counts"].values())) != 1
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
        return _stats(
            [r[key] for r in results if r[key] is not None]
        )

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
        "unsafe_value_applied": sum(r["unsafe_value_applied"] for r in results),
        "divergent_applied": dict(
            {
                p: sum(r["divergent_applied"][p] for r in results)
                for p in PORT_NAMES
            }
        ),
        "split_sessions": _stats([r["split_sessions"] for r in results]),
        "divergence_sessions": _stats(
            [r["divergence_sessions"] for r in results]
        ),
        "late_verdicts": _stats([r["late_verdicts"] for r in results]),
        "queue_overflows": dict(
            {
                p: sum(r["queue_overflows"][p] for r in results)
                for p in PORT_NAMES
            }
        ),
        "queue_overflow_per_trial": _stats(
            [sum(r["queue_overflows"].values()) for r in results]
        ),
        "max_queue_depth": _stats([r["max_queue_depth"] for r in results]),
        "loss_events": dict(
            {
                p: sum(r["loss_events"][p] for r in results)
                for p in PORT_NAMES
            }
        ),
        "max_value_deviation_pct": round(
            max(r["max_value_deviation_pct"] for r in results), 4
        )
        if results
        else 0.0,
        "final_states": {
            p: sorted({r["final_states"][p] for r in results})
            for p in PORT_NAMES
        },
        "accepted_counts": {
            p: _stats([r["accepted_counts"][p] for r in results])
            for p in PORT_NAMES
        },
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    rng = SplitMix64(seed)
    phase = rng.randrange(0, EVENT_PERIOD_MS)
    if family == "normal_jitter_single_drop_and_wrap":
        counter0 = 65530 + rng.randrange(0, 4)
    else:
        counter0 = rng.randrange(0, COUNTER_MOD)
    base_speed = 55 + rng.randrange(0, 11)
    yaw_raw = -2000 + rng.randrange(0, 4001)
    accel_raw = -200 + rng.randrange(0, 401)
    brake_pct = rng.randrange(0, 21)
    end_ms = SIM_END_MS

    router = FanoutRouter()
    consumers: dict[str, E2eReceiver] = {p: E2eReceiver(p) for p in PORT_NAMES}
    supervisor = FanoutSupervisor()
    subscribed = {p: True for p in PORT_NAMES}
    for port in PORT_NAMES:
        consumers[port].subscribe(0)
        supervisor.set_subscription(port, True, 0)
    if family == "normal_late_join_and_leave":
        subscribed["C"] = False
        consumers["C"].unsubscribe()
        supervisor.set_subscription("C", False, 0)

    counter = counter0
    session = 0
    frame_idx = 0
    next_emit = phase
    counter_wraps = 0
    drops_injected = 0
    other_published = 0
    max_latency_ms = 0
    health: list[bool] = []

    for t in range(0, end_ms):
        if family == "normal_late_join_and_leave":
            if t == LATE_JOIN_MS:
                subscribed["C"] = True
                consumers["C"].subscribe(t)
                supervisor.set_subscription("C", True, t)
            elif t == LATE_LEAVE_MS:
                subscribed["C"] = False
                consumers["C"].unsubscribe()
                supervisor.set_subscription("C", False, t)
            if t % 20 == 5:
                other_published += 1
        if t == next_emit:
            session += 1
            data = _dynamics_point(
                float(base_speed), yaw_raw, accel_raw, brake_pct, 3, t
            )
            e2e = encode_e2e_payload(
                DATA_ID_DYNAMICS, counter, encode_dynamics(data)
            )
            frame = encode_notification(session, e2e)
            for port in PORT_NAMES:
                if not subscribed[port]:
                    continue
                if (
                    family == "normal_jitter_single_drop_and_wrap"
                    and frame_idx == SINGLE_DROP_FRAME[port]
                ):
                    drops_injected += 1
                    continue
                if family == "normal_jitter_single_drop_and_wrap":
                    delay = 1 + rng.randrange(0, 6)
                else:
                    delay = 1 + rng.randrange(0, 2)
                router.enqueue(port, t, session, frame, delay_ms=delay)
            frame_idx += 1
            counter = (counter + 1) % COUNTER_MOD
            if counter == 0:
                counter_wraps += 1
            next_emit = t + EVENT_PERIOD_MS

        for port in PORT_NAMES:
            con = consumers[port]
            if not con.subscribed or router.is_paused(port, t):
                continue
            for item in router.pop_due(port, t):
                if t - item.published_at > max_latency_ms:
                    max_latency_ms = t - item.published_at
                supervisor.record_delivery(port, t)
                outcome = con.receive(t, item.payload)
                supervisor.record_verdict(item.session_id, port, outcome, t)

        for con in consumers.values():
            con.step(t)
        supervisor.step(t)
        health.append(
            all(c.state is ConsumerState.NOMINAL for c in consumers.values())
            and not supervisor.any_loss_active()
        )

    supervisor.step(end_ms, final=True)
    reasons = sorted(
        {f"{p}:{k}" for p in PORT_NAMES for k in consumers[p].fault_counts}
        | {f"supervisor:{k}" for k in supervisor.fault_counts}
    )
    false_alarm = bool(
        reasons
        or any(c.rejected_count for c in consumers.values())
        or any(c.state is not ConsumerState.NOMINAL for c in consumers.values())
        or any(supervisor.divergent_applied.values())
        or supervisor.split_sessions
        or supervisor.divergence_sessions
        or any(router.overflow_counts.values())
        or any(c.resyncs for c in consumers.values())
        or not health[-1]
        or supervisor.late_verdicts
        or any(c.ignored_count for c in consumers.values())
    )
    return {
        "family": family,
        "false_alarm": false_alarm,
        "frames_published": frame_idx,
        "accepted_counts": {p: consumers[p].accepted_count for p in PORT_NAMES},
        "rejected_counts": {p: consumers[p].rejected_count for p in PORT_NAMES},
        "ignored_counts": {p: consumers[p].ignored_count for p in PORT_NAMES},
        "tolerated_gaps": sum(c.tolerated_gaps for c in consumers.values()),
        "resyncs": sum(c.resyncs for c in consumers.values()),
        "counter_wraps": counter_wraps,
        "drops_injected": drops_injected,
        "other_event_published": other_published,
        "loss_events": dict(supervisor.loss_events),
        "late_verdicts": supervisor.late_verdicts,
        "split_sessions": len(supervisor.split_sessions),
        "divergence_sessions": len(supervisor.divergence_sessions),
        "divergent_applied": sum(supervisor.divergent_applied.values()),
        "max_queue_depth": max(router.max_depth.values()),
        "max_latency_ms": max_latency_ms,
        "final_states": {p: str(consumers[p].state) for p in PORT_NAMES},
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
        "accepted_total": sum(sum(r["accepted_counts"].values()) for r in runs),
        "accepted_by_port": {
            p: _stats([r["accepted_counts"][p] for r in runs])
            for p in PORT_NAMES
        },
        "frames_per_trial": _stats([r["frames_published"] for r in runs]),
        "rejected_total": sum(sum(r["rejected_counts"].values()) for r in runs),
        "ignored_total": sum(sum(r["ignored_counts"].values()) for r in runs),
        "tolerated_gaps_total": sum(r["tolerated_gaps"] for r in runs),
        "resyncs_total": sum(r["resyncs"] for r in runs),
        "counter_wraps_total": sum(r["counter_wraps"] for r in runs),
        "drops_injected_total": sum(r["drops_injected"] for r in runs),
        "other_event_published_total": sum(
            r["other_event_published"] for r in runs
        ),
        "loss_events_total": sum(sum(r["loss_events"].values()) for r in runs),
        "late_verdicts_total": sum(r["late_verdicts"] for r in runs),
        "split_sessions_total": sum(r["split_sessions"] for r in runs),
        "divergence_sessions_total": sum(r["divergence_sessions"] for r in runs),
        "divergent_applied_total": sum(r["divergent_applied"] for r in runs),
        "max_queue_depth": max(r["max_queue_depth"] for r in runs),
        "max_latency_ms": max(r["max_latency_ms"] for r in runs),
        "final_states": {
            p: sorted({r["final_states"][p] for r in runs}) for p in PORT_NAMES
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
        "ignored_total": sum(
            sum(r["ignored_counts"].values()) for r in all_runs
        ),
        "tolerated_drops": sum(r["tolerated_gaps"] for r in all_runs),
        "resyncs": sum(r["resyncs"] for r in all_runs),
        "counter_wraps": sum(r["counter_wraps"] for r in all_runs),
        "drops_injected": sum(r["drops_injected"] for r in all_runs),
        "other_event_published": sum(
            r["other_event_published"] for r in all_runs
        ),
        "loss_events": sum(
            sum(r["loss_events"].values()) for r in all_runs
        ),
        "max_queue_depth": max(r["max_queue_depth"] for r in all_runs),
        "max_latency_ms": max(r["max_latency_ms"] for r in all_runs),
        "reasons": sorted({r for run in all_runs for r in run["reasons"]}),
    }


# ── 고정 벡터 · 재현 ─────────────────────────────────────────────────────────


def _receiver_script() -> list[dict[str, Any]]:
    """E2eReceiver 경계 벡터 — 프레임 열을 넣고 판정 열을 돌려준다."""
    data = _dynamics_point(60.0, 0, 0, 0, 3, 1000)
    trace: list[dict[str, Any]] = []

    def _frame(
        counter: int,
        *,
        data_id: int = DATA_ID_DYNAMICS,
        data_obj: DynamicsData | None = None,
        flip: bool = False,
    ) -> bytes:
        payload = encode_e2e_payload(
            data_id, counter, encode_dynamics(data_obj or data)
        )
        frame = encode_notification(7, payload)
        return flip_speed_bit(frame) if flip else frame

    rx = E2eReceiver("T")
    rx.subscribe(0)
    steps = [
        ("good_5", _frame(5), 10),
        ("good_6", _frame(6), 20),
        ("delta2_8", _frame(8), 30),
        ("repeat_8", _frame(8), 40),
        ("good_9", _frame(9), 50),
        ("jump_20", _frame(20), 60),
        ("jump_21", _frame(21), 70),
        ("jump_22_resync", _frame(22), 80),
        ("heal_23", _frame(23), 90),
        ("heal_24", _frame(24), 100),
        ("heal_25", _frame(25), 110),
        ("data_id_other", _frame(26, data_id=DATA_ID_OTHER), 120),
        ("crc_flip", _frame(27, flip=True), 130),
        ("truncated", truncate_payload(_frame(28)), 140),
        (
            "range_400",
            _frame(26, data_obj=_dynamics_point(400.0, 0, 0, 0, 3, 1)),
            150,
        ),
        ("good_27", _frame(27), 160),
    ]
    for name, frame, t in steps:
        out = rx.receive(t, frame)
        trace.append(
            {
                "step": name,
                "t": t,
                "accepted": out.accepted,
                "reason": out.reason,
                "state": str(rx.state),
                "last_counter": rx.last_counter,
            }
        )

    # 카운터 랩: 65535 → 0
    wrap_rx = E2eReceiver("W")
    wrap_rx.subscribe(0)
    wrap_a = wrap_rx.receive(1, _frame(65535))
    wrap_b = wrap_rx.receive(2, _frame(0))

    # E2E 검사 꺼짐: 비트 반전 프레임을 그대로 수용
    off_rx = E2eReceiver("O", e2e_enabled=False)
    off_rx.subscribe(0)
    off_out = off_rx.receive(1, _frame(5, flip=True))

    # 다른 메시지 ID 는 무시(구독 대상 아님)
    ign_rx = E2eReceiver("I")
    ign_rx.subscribe(0)
    other_note = encode_notification(
        9, encode_e2e_payload(DATA_ID_OTHER, 1, encode_dynamics(data)),
        message_id=SOMEIP_MESSAGE_ID_OTHER,
    )
    ign_out = ign_rx.receive(1, other_note)

    # 타임아웃 경계: 마지막 수신 60 ms 뒤
    to_rx = E2eReceiver("T")
    to_rx.subscribe(0)
    to_rx.receive(10, _frame(1))
    to_rx.step(69)
    state_69 = str(to_rx.state)
    to_rx.step(70)
    state_70 = str(to_rx.state)

    return [
        {"trace": trace, "wrap": [wrap_a.accepted, wrap_b.accepted]},
        {"off_accepted": off_out.accepted, "off_speed_raw": off_out.speed_raw},
        {"ignored": ign_out.ignored, "ignored_count": ign_rx.ignored_count},
        {"state_69": state_69, "state_70": state_70,
         "timeout_count": to_rx.fault_counts.get("e2e_timeout", 0)},
    ]


def build_vectors() -> dict[str, Any]:
    data = DynamicsData(
        speed_raw=6000,
        yaw_raw=-1200,
        accel_raw=250,
        brake_pct=12,
        gear=3,
        flags=0,
        sample_tick=1000,
        reserved=0,
    )
    data_bytes = encode_dynamics(data)
    roundtrip = decode_dynamics(data_bytes)
    e2e = encode_e2e_payload(DATA_ID_DYNAMICS, 5, data_bytes)
    e2e_dec = decode_e2e_payload(e2e)
    flipped_e2e = bytearray(e2e)
    flipped_e2e[E2E_HEADER_LEN] ^= (SPEED_BIT_MASK >> 8) & 0xFF
    e2e_flipped_dec = decode_e2e_payload(bytes(flipped_e2e))
    note = encode_notification(7, e2e)
    note_dec = decode_notification(note)
    flipped_note = flip_speed_bit(note)
    flipped_dec = decode_e2e_payload(
        decode_notification(flipped_note).payload
    )
    truncated = truncate_payload(note)

    lo0, hi0 = wilson_interval_pct(0, 600)
    lo200, hi200 = wilson_interval_pct(0, 200)
    lof, hif = wilson_interval_pct(200, 200)
    lo180, hi180 = wilson_interval_pct(180, 200)

    replay_spec = SCENARIO_BY_KEY["port_a_payload_bitflip_crc"]
    replay_seed = _trial_seed(BASE_SEED, 0, 0)
    raw_a = _simulate(replay_spec, replay_seed, inject=True)
    raw_b = _simulate(replay_spec, replay_seed, inject=True)
    digest_a = _digest_of(raw_a)
    digest_b = _digest_of(raw_b)
    trace_raw = _simulate(
        replay_spec, replay_seed, inject=True, collect_trace=True
    )
    trace = trace_raw["trace"]
    first_fault = next(
        (ev for ev in trace if ev["kind"] == "fault"), None
    )
    first_sup = next(
        (ev for ev in trace if ev["kind"] == "sup_fault"), None
    )
    script = _receiver_script()

    return {
        "crc": {
            "crc32_iso_hdlc_123456789": f"{crc32_iso_hdlc(b'123456789'):08X}",
            "crc32_empty": f"{crc32_iso_hdlc(b''):08X}",
            "crc32_a": f"{crc32_iso_hdlc(b'a'):08X}",
        },
        "dynamics": {
            "hex": data_bytes.hex().upper(),
            "len": len(data_bytes),
            "roundtrip_equal": roundtrip == data,
            "speed_kmh": data.speed_kmh,
            "yaw_rate_dps": data.yaw_rate_dps,
            "accel_g": data.accel_g,
            "in_range": dynamics_in_range(data),
            "out_of_range_400": dynamics_in_range(
                _dynamics_point(400.0, 0, 0, 0, 3, 1)
            ),
            "out_of_range_gear_9": dynamics_in_range(
                DynamicsData(6000, 0, 0, 0, 9, 0, 0, 0)
            ),
        },
        "e2e": {
            "hex": e2e.hex().upper(),
            "header_hex": e2e[:E2E_HEADER_LEN].hex().upper(),
            "data_id": e2e_dec.data_id,
            "counter": e2e_dec.counter,
            "crc": e2e_dec.crc,
            "crc_ok": e2e_dec.crc_ok,
            "len": len(e2e),
            "flipped_crc_ok": e2e_flipped_dec.crc_ok,
            "flipped_speed_raw": decode_dynamics(e2e_flipped_dec.data).speed_raw,
        },
        "someip": {
            "hex": note.hex().upper(),
            "header_hex": note[:SOMEIP_HEADER_LEN].hex().upper(),
            "payload_hex": note[SOMEIP_HEADER_LEN:].hex().upper(),
            "total_len": len(note),
            "length_field": note_dec.length,
            "message_id": f"{note_dec.message_id:08X}",
            "session_id": note_dec.session_id,
            "client_id": note_dec.client_id,
            "roundtrip_equal": note_dec.payload == e2e,
            "flipped_crc_ok": flipped_dec.crc_ok,
            "truncated_len": len(truncated),
            "truncated_payload_len": len(
                decode_notification(truncated).payload
            ),
        },
        "receiver": {
            "script": script[0],
            "e2e_disabled": script[1],
            "ignored": script[2],
            "timeout": script[3],
        },
        "fault_codes": {
            "e2e_crc_error": fault_code_hex("e2e_crc_error"),
            "e2e_sequence_error": fault_code_hex("e2e_sequence_error"),
            "fanout_value_divergence": fault_code_hex(
                "fanout_value_divergence"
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
            "first_sup_fault": first_sup,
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
    totals = {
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
        "divergent_applied": sum(
            scenarios[k]["unsafe_value_applied"] for k in scenarios
        ),
        "resyncs": 0,
    }
    totals["resyncs"] = sum(
        r["resyncs"] for k in scenarios for r in results_by_key[k]
    )
    totals["tolerated_gaps"] = sum(
        r["tolerated_gaps"] for k in scenarios for r in results_by_key[k]
    )
    totals["queue_overflows"] = sum(
        sum(r["queue_overflows"].values())
        for k in scenarios
        for r in results_by_key[k]
    )

    elapsed = round(time.perf_counter() - started, 3)
    thresholds = {
        "event_period_ms": EVENT_PERIOD_MS,
        "event_timeout_ms": EVENT_TIMEOUT_MS,
        "max_delta_counter": MAX_DELTA_COUNTER,
        "safe_error_threshold": SAFE_ERROR_THRESHOLD,
        "heal_valid_frames": HEAL_VALID_FRAMES,
        "resync_after_errors": RESYNC_AFTER_ERRORS,
        "supervisor_session_settle_ms": SUPERVISOR_SESSION_SETTLE_MS,
        "port_loss_window_ms": PORT_LOSS_WINDOW_MS,
        "port_loss_expected": PORT_LOSS_EXPECTED,
        "port_loss_min_ratio_pct": PORT_LOSS_MIN_RATIO_PCT,
        "port_loss_min_count": PORT_LOSS_MIN_COUNT,
        "router_port_capacity": ROUTER_PORT_CAPACITY,
        "router_base_delay_ms": ROUTER_BASE_DELAY_MS,
        "router_drain_per_tick": ROUTER_DRAIN_PER_TICK,
        "speed_min_kmh": SPEED_MIN_KMH,
        "speed_max_kmh": SPEED_MAX_KMH,
        "yaw_rate_min_dps": YAW_RATE_MIN_DPS,
        "yaw_rate_max_dps": YAW_RATE_MAX_DPS,
        "accel_min_g": ACCEL_MIN_G,
        "accel_max_g": ACCEL_MAX_G,
        "brake_min_pct": BRAKE_MIN_PCT,
        "brake_max_pct": BRAKE_MAX_PCT,
        "gear_min": GEAR_MIN,
        "gear_max": GEAR_MAX,
        "bias_pct": BIAS_PCT,
        "fault_start_ms": FAULT_START_MS,
        "fault_end_ms": FAULT_END_MS,
        "slow_consumer_end_ms": SLOW_CONSUMER_END_MS,
        "stale_restore_at_ms": STALE_RESTORE_AT_MS,
        "restart_at_ms": RESTART_AT_MS,
        "sim_end_ms": SIM_END_MS,
        "data_len": DATA_LEN,
        "e2e_payload_len": E2E_PAYLOAD_LEN,
        "notification_len": NOTIFICATION_LEN,
        "counter_mod": COUNTER_MOD,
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
        description="차량 SW QA #13 SOME/IP E2E·팬아웃 결함 주입 시뮬레이션"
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
            f"recovery_lat {s['recovery_latency_ms']} "
            f"control_fa {s['control_false_alarms']}/{s['control_trials']}"
        )
    print("totals", json.dumps(run["totals"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
