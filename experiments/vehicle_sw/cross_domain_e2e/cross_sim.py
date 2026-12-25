"""차량 SW QA #11 — 가상 크로스 도메인 파이프라인 결함 전파·복구 시뮬레이션.

경로: CAN 센서 → 게이트웨이(E2E 보호) → SOME/IP → 컨슈머/UDS·DTC.
표준 라이브러리만으로 이 파이프라인의 결함 전파·복구를 돌린다.

  · 정상 흐름 3갈래 × 200회 — 정속 순항, 20→120 km/h 램프 + 양성 지터
    (간격 8~12 ms · 지연 2~40 ms), E2E 카운터 랩(15→0) + 간헐 단일 프레임
    드롭(델타 2 허용) → 오탐 0 확인
  · 도메인 간 결함 전파 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회
      1. can_drop_propagates_to_dtc
         CAN 프레임 30장 유실 → 게이트웨이 35 ms 타임아웃 → SOME/IP STALE
         → 컨슈머 DTC·SAFE
      2. can_crc_error_blocked_at_gw
         CAN CRC-16 오류 3연속 → 게이트웨이에서 차단·DTC
      3. e2e_counter_stuck_to_someip_degrade
         E2E 카운터 고착 2연속 → 게이트웨이 거부·SOME/IP DEGRADED 통지
      4. gw_queue_overflow_latency_spike
         송신 큐 8칸 포화(120 ms 정체) → 오버플로·지연 120 ms
      5. gw_mapping_scale_bug
         매핑 배율 ×10(0.01→0.1) → 600 km/h → 게이트웨이·컨슈머 범위 DTC
      6. someip_timeout_triggers_safe_state
         SOME/IP 이벤트 60 ms 무수신 → 컨슈머 SAFE
      7. uds_read_dtc_during_active_fault
         활성 고장 중 `19 02 FF` → `5902FFC100012F`
      8. uds_clear_rejected_until_healed
         활성 중 `14 FF FF FF` → NRC 0x22, 치유 뒤 `54`
      9. compound_can_jitter_plus_someip_drop
         CAN 주기 10→28 ms + SOME/IP 격프레임 유실
     10. clock_skew_breaks_correlation_id
         게이트웨이 시계 +150 ms → 컨슈머 상관 시각 음수
     11. partial_recovery_stale_flag
         CAN 복구 뒤에도 STALE 품질 플래그 고착 → 복구 감시 DTC
     12. reboot_clears_transient_keeps_confirmed_dtc
         재부팅이 미확정 DTC 는 지우고 확정은 남김
     13. mapping_bias_within_tolerance_unseen
         매핑 +1 % 이득 편향 → 탐지 없음(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR 스택이 아니라 합성
시뮬레이션이다.

    python3 experiments/vehicle_sw/cross_domain_e2e/cross_sim.py \\
        --json reports/vehicle-sw-cross11/run.json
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

from experiments.vehicle_sw.cross_domain_e2e.pipeline import (
    BASE_SEED,
    CAN_CRC_ERROR_THRESHOLD,
    CAN_LATENCY_BUDGET_MS,
    CAN_PERIOD_MS,
    DEFAULT_TRIALS,
    DTC_CONFIRM_HOLD_MS,
    DTC_DEFS,
    DTC_PENDING_AGING_MS,
    E2E_DATA_ID,
    E2E_ERROR_THRESHOLD,
    E2E_MAX_DELTA_COUNTER,
    E2E_TIMEOUT_MS,
    EVENT_FLAG_HEARTBEAT,
    EVENT_FLAG_LATCH,
    EVENT_FLAG_RANGE_ERROR,
    GW_QUEUE_CAPACITY,
    GW_TX_DELAY_MS,
    HEAL_VALID_FRAMES,
    NORMAL_FAMILIES,
    NORMAL_FAMILY_LABELS,
    QUALITY_LABELS,
    SOMEIP_AGE_MAX_MS,
    SOMEIP_DROP_MIN_ADVANCES,
    SOMEIP_DROP_RATIO_PCT,
    SOMEIP_DROP_WINDOW_MS,
    SOMEIP_HEARTBEAT_PERIOD_MS,
    SOMEIP_LATENCY_BUDGET_MS,
    SOMEIP_TIMEOUT_MS,
    SPEED_MAX_KMH,
    SPEED_MIN_KMH,
    SPEED_RAW_LSB_KMH,
    STALE_FLAG_WATCHDOG_MS,
    STALE_LATCH_VALID_FRAMES,
    ConsumerEcu,
    GatewayEcu,
    Quality,
    SomeIpEvent,
    crc8_sae_j1850,
    crc16_ccitt_false,
    decode_someip_event,
    decode_speed_frame,
    encode_someip_event,
    encode_speed_frame,
    make_correlation_id,
    uds_clear_dtc_request,
    uds_clear_positive,
    uds_negative,
    uds_read_dtc_request,
    uds_read_dtc_response,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #11: CAN·게이트웨이·SOME/IP·UDS 크로스 도메인 결함 전파"
EXPERIMENT = "vehicle_sw/cross_domain_e2e"

#: 시나리오 공통 시각(ms) — 결함 주입 창 [300, 600), 정상 종료 1200.
FAULT_START_MS = 300
FAULT_END_MS = 600
SIM_END_MS = 1200

MASK64 = 0xFFFFFFFFFFFFFFFF

#: 프레임을 아예 보내지 않는(drop) 시나리오.
_DROP_CAN_KEYS: frozenset[str] = frozenset(
    {
        "can_drop_propagates_to_dtc",
        "uds_read_dtc_during_active_fault",
        "uds_clear_rejected_until_healed",
        "partial_recovery_stale_flag",
    }
)

REASON_LABELS: dict[str, str] = {
    "gateway:can_signal_timeout": "게이트웨이 CAN 신호 타임아웃(0xC10001)",
    "gateway:can_crc_error": "게이트웨이 CAN CRC-16 3연속 오류(0xC10002)",
    "gateway:e2e_protection_error": "게이트웨이 E2E 카운터/보호 2연속 실패(0xC10003)",
    "gateway:gw_queue_overflow": "게이트웨이 송신 큐 오버플로(0xC10004)",
    "gateway:gw_mapping_out_of_range": "게이트웨이 매핑 차속 범위 이탈(0xC10005)",
    "gateway:can_latency_spike": "게이트웨이 CAN 도착 간격 예산 초과(0xC10006)",
    "gateway:stale_quality_after_partial_recovery": "STALE 품질 플래그 고착(0xC10007)",
    "consumer:someip_event_timeout": "컨슈머 SOME/IP 이벤트 60 ms 무수신(0xC20001)",
    "consumer:someip_correlation_error": "컨슈머 SOME/IP 상관 시각 오류(0xC20002)",
    "consumer:someip_signal_range_error": "컨슈머 SOME/IP 차속 범위 이탈(0xC20003)",
    "consumer:someip_quality_degraded": "컨슈머 SOME/IP DEGRADED 품질 통지(0xC20004)",
    "consumer:someip_drop_rate_high": "컨슈머 SOME/IP 유실률 10 % 초과(0xC20005)",
    "consumer:someip_stale_quality": "컨슈머 SOME/IP STALE 품질 통지(0xC20006)",
    "uds:active_dtc_reported": "UDS 19 02 응답이 활성 DTC 0xC10001·상태 0x2F 를 반환",
    "uds:clear_rejected_while_active": "UDS 14 가 활성 고장 중 NRC 0x22 로 거부",
    "uds:clear_accepted_after_heal": "UDS 14 가 치유 뒤 양성 54 로 수용",
    "uds:reboot_cleared_transient": "재부팅이 미확정 DTC 를 지움(19 02 빈 응답)",
    "uds:reboot_kept_confirmed": "재부팅이 확정 DTC 를 유지(5902FFC1000208)",
}

#: 시나리오 UDS 계획 — (시각 ms, 요청, 기대 응답 hex, 기대 시 기록할 이유 키).
_UDS_PLANS: dict[str, tuple[tuple[int, bytes, str, str | None], ...]] = {
    "uds_read_dtc_during_active_fault": (
        (400, uds_read_dtc_request(0xFF), "5902FFC100012F", "uds:active_dtc_reported"),
    ),
    "uds_clear_rejected_until_healed": (
        (450, uds_clear_dtc_request(), "7F1422", "uds:clear_rejected_while_active"),
        (750, uds_clear_dtc_request(), "54", "uds:clear_accepted_after_heal"),
        (800, uds_read_dtc_request(0xFF), "5902FF", None),
    ),
    "reboot_clears_transient_keeps_confirmed_dtc": (
        (410, uds_read_dtc_request(0xFF), "5902FF", "uds:reboot_cleared_transient"),
        (
            710,
            uds_read_dtc_request(0xFF),
            "5902FFC1000208",
            "uds:reboot_kept_confirmed",
        ),
        (750, uds_clear_dtc_request(), "54", "uds:clear_accepted_after_heal"),
        (800, uds_read_dtc_request(0xFF), "5902FF", None),
    ),
}


class SplitMix64:
    """결정론 64비트 PRNG(표준 라이브러리 random 대신 — 플랫폼 독립)."""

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


@dataclass(frozen=True)
class ScenarioSpec:
    """크로스 도메인 시나리오 한 종의 계약 메타데이터."""

    key: str
    label: str
    family: str
    anchor_ms: int
    fault_start_ms: int
    fault_end_ms: int
    recovery_anchor_ms: int
    expected_reasons: tuple[str, ...]
    detect_expected: bool
    end_ms: int = SIM_END_MS
    limitation: bool = False
    description: str = ""


SCENARIO_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="can_drop_propagates_to_dtc",
        label="CAN 유실 → 게이트웨이 타임아웃 → SOME/IP STALE → 컨슈머 DTC",
        family="can-to-someip",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=(
            "gateway:can_signal_timeout",
            "consumer:someip_stale_quality",
        ),
        detect_expected=True,
        description=(
            "300~600 ms CAN 송신 중단(프레임 30장 유실). 게이트웨이 35 ms "
            "타임아웃·0xC10001 → 50 ms 유지로 확정 → SOME/IP STALE 하트비트 → 컨슈머 "
            "0xC20006 + SAFE."
        ),
    ),
    ScenarioSpec(
        key="can_crc_error_blocked_at_gw",
        label="CAN CRC-16 3연속 오류 → 게이트웨이에서 차단",
        family="can-to-gateway",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=("gateway:can_crc_error",),
        detect_expected=True,
        description=(
            "300~600 ms CAN 프레임 CRC-16 1비트 반전. 게이트웨이가 3연속 오류에서 "
            "0xC10002, 오염 프레임은 이더넷으로 0장 전달(격리). 이어 35 ms 타임아웃 "
            "0xC10001·컨슈머 STALE."
        ),
    ),
    ScenarioSpec(
        key="e2e_counter_stuck_to_someip_degrade",
        label="E2E 카운터 고착 → 게이트웨이 거부·SOME/IP DEGRADED",
        family="e2e-to-someip",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=(
            "gateway:e2e_protection_error",
            "consumer:someip_quality_degraded",
        ),
        detect_expected=True,
        description=(
            "300~600 ms E2E 4비트 카운터 고착(델타 0). 2연속 실패에서 0xC10003, "
            "SOME/IP DEGRADED 하트비트 → 컨슈머 0xC20004 + DEGRADED 상태(안전 정지 "
            "대신 성능 저하)."
        ),
    ),
    ScenarioSpec(
        key="gw_queue_overflow_latency_spike",
        label="게이트웨이 송신 큐 8칸 포화 → 오버플로·지연 120 ms",
        family="gateway",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=420,
        recovery_anchor_ms=420,
        expected_reasons=("gateway:gw_queue_overflow",),
        detect_expected=True,
        description=(
            "300~420 ms 이더넷 송신 정체(120 ms). 9번째 프레임에서 큐 8칸 초과 → "
            "0xC10004·오버플로 4장, 최대 종단 지연 120 ms, 컨슈머 60 ms 타임아웃 "
            "0xC20001 → SAFE."
        ),
    ),
    ScenarioSpec(
        key="gw_mapping_scale_bug",
        label="게이트웨이 매핑 배율 ×10 → 600 km/h → 범위 DTC",
        family="gateway",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=(
            "gateway:gw_mapping_out_of_range",
            "consumer:someip_signal_range_error",
        ),
        detect_expected=True,
        description=(
            "300~600 ms 매핑 배율 0.01→0.1(×10) → 60 km/h 가 600 km/h 로 매핑. "
            "게이트웨이 0xC10005, SAFE·0 km/h 로 클램프해 발행 → 컨슈머 0xC20003, 범위 "
            "밖 값은 제어에 적용 0회."
        ),
    ),
    ScenarioSpec(
        key="someip_timeout_triggers_safe_state",
        label="SOME/IP 60 ms 무수신 → 컨슈머 SAFE",
        family="someip",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=("consumer:someip_event_timeout",),
        detect_expected=True,
        description=(
            "300~600 ms 이더넷 이벤트 전량 유실(CAN·게이트웨이는 정상). 컨슈머가 60 ms "
            "무수신에서 0xC20001 + SAFE — 게이트웨이 DTC 0건, 발신 도메인은 이상 없음."
        ),
    ),
    ScenarioSpec(
        key="uds_read_dtc_during_active_fault",
        label="활성 고장 중 UDS 19 02 → 5902FFC100012F",
        family="uds",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=("uds:active_dtc_reported",),
        detect_expected=True,
        description=(
            "CAN 유실 300~600 ms 중 t=400 에 `19 02 FF`. 응답 `59 02 FF` + DTC C10001 "
            "+ 상태 0x2F(testFailed|thisCycle|pending|confirmed|failedSinceClear)."
        ),
    ),
    ScenarioSpec(
        key="uds_clear_rejected_until_healed",
        label="활성 중 UDS 14 → NRC 0x22, 치유 뒤 54",
        family="uds",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=("uds:clear_rejected_while_active",),
        detect_expected=True,
        description=(
            "CAN 유실 중 t=450 `14 FF FF FF` → `7F 14 22`(conditionsNotCorrect). 치유 "
            "뒤 t=750 다시 `14 FF FF FF` → `54`, t=800 `19 02 FF` → `5902FF`(빈 목록)."
        ),
    ),
    ScenarioSpec(
        key="compound_can_jitter_plus_someip_drop",
        label="CAN 주기 10→28 ms + SOME/IP 격프레임 유실",
        family="compound",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=(
            "gateway:can_latency_spike",
            "consumer:someip_drop_rate_high",
        ),
        detect_expected=True,
        description=(
            "300~600 ms CAN 주기 10→28 ms(예산 20 ms 초과·타임아웃 35 ms 안) + 이더넷 "
            "격프레임 유실(50 %). 게이트웨이 0xC10006, 컨슈머 100 ms 창 유실률 감시가 "
            "0xC20005."
        ),
    ),
    ScenarioSpec(
        key="clock_skew_breaks_correlation_id",
        label="게이트웨이 시계 +150 ms → 상관 시각 음수 → DTC",
        family="someip",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=("consumer:someip_correlation_error",),
        detect_expected=True,
        description=(
            "300~600 ms 게이트웨이 시계 +150 ms 이탈. 컨슈머 상관 나이 = 현재 − "
            "게이트웨이 수신 시각 = −150 ms → 0xC20002, 수용 거부. 이어 60 ms 무수신 "
            "0xC20001."
        ),
    ),
    ScenarioSpec(
        key="partial_recovery_stale_flag",
        label="CAN 복구 뒤 STALE 품질 플래그 고착 → 복구 감시 DTC",
        family="recovery",
        anchor_ms=600,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=900,
        expected_reasons=("gateway:stale_quality_after_partial_recovery",),
        detect_expected=True,
        description=(
            "300~600 ms CAN 유실 뒤 600 ms 부터 프레임 정상. 그러나 게이트웨이 품질 "
            "래치가 고장나 STALE 하트비트를 계속 발행 → 100 ms 감시가 0xC10007. t=900 "
            "래치 해제 뒤 정상 복구."
        ),
    ),
    ScenarioSpec(
        key="reboot_clears_transient_keeps_confirmed_dtc",
        label="재부팅 — 미확정 DTC 삭제·확정 DTC 유지·치유 뒤 삭제",
        family="lifecycle",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=570,
        recovery_anchor_ms=570,
        expected_reasons=(
            "uds:reboot_cleared_transient",
            "uds:reboot_kept_confirmed",
            "uds:clear_accepted_after_heal",
        ),
        detect_expected=True,
        description=(
            "300~330 ms CRC 오류 3장(30 ms < 확정 50 ms) → 미확정 → t=400 재부팅이 "
            "삭제(410 읽기 빈 목록). 500~570 ms CRC 오류 7장 → 확정 → t=700 재부팅에도 "
            "유지(710 읽기 0x08) → t=750 삭제 54."
        ),
    ),
    ScenarioSpec(
        key="mapping_bias_within_tolerance_unseen",
        label="매핑 +1 % 이득 편향 → 탐지 없음(의도된 한계)",
        family="limitation",
        anchor_ms=300,
        fault_start_ms=300,
        fault_end_ms=600,
        recovery_anchor_ms=600,
        expected_reasons=(
            "gateway:gw_mapping_out_of_range",
            "consumer:someip_signal_range_error",
        ),
        detect_expected=False,
        limitation=True,
        description=(
            "300~600 ms 매핑 배율 0.01→0.0101(+1 %). 60 km/h 가 60.6 km/h 로 들어와 "
            "범위·상관·타임아웃 어느 감독에도 걸리지 않는다 — 탐지 0/200, 최대 편향 "
            "1.0 %."
        ),
    ),
)
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIO_SPECS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIO_SPECS)

_LIMIT_SPEED = 0.1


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


@dataclass(frozen=True)
class TrialResult:
    """한 번의 결함 주입 시행 결과."""

    key: str
    trial: int
    seed: int
    detected: bool
    expected_reasons: tuple[str, ...]
    seen_reasons: tuple[str, ...]
    reason_times: dict[str, int]
    first_detection_latency_ms: int | None
    detection_latency_ms: int | None
    propagation_latency_ms: int | None
    isolated: bool
    recovered: bool
    recovery_time_ms: int | None
    recovery_latency_ms: int | None
    uds_checks_ok: bool
    uds_log: tuple[dict[str, Any], ...]
    dtc_log: tuple[dict[str, Any], ...]
    gateway_dtc_final: dict[str, int]
    consumer_dtc_final: dict[str, int]
    max_latency_ms: int
    overflow_events: int
    rejected_range: int
    rejected_corr: int
    unsafe_value_applied: int
    max_bias_pct: float
    final_state: str
    digest: str


def _healthy(gw: GatewayEcu, con: ConsumerEcu) -> bool:
    return (
        not gw.active
        and not con.active
        and con.state == "NOMINAL"
        and (gw.last_quality is None or gw.last_quality == int(Quality.NORMAL))
    )


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """1회 시뮬레이션 — 틱 0..end_ms, 1 ms 단위."""
    k = spec.key if inject else None
    rng = SplitMix64(seed)
    phase = rng.randrange(0, CAN_PERIOD_MS)
    start_speed = 50 + rng.randrange(0, 21)
    tx_delay = 1 + rng.randrange(0, 2)
    end_ms = spec.end_ms

    gw = GatewayEcu(tx_delay_ms=tx_delay)
    con = ConsumerEcu()
    trace: list[dict[str, Any]] = []
    frames_trace: list[dict[str, Any]] = []
    uds_reasons: dict[str, int] = {}
    uds_log_all: list[dict[str, Any]] = []
    uds_checks_ok = True
    plan_by_t: dict[int, list[tuple[bytes, str, str | None]]] = {}
    if k is not None:
        for plan_t, req, exp, reason in _UDS_PLANS.get(k, ()):
            plan_by_t.setdefault(plan_t, []).append((req, exp, reason))

    filtered_idx = 0
    dropped_network = 0

    def deliver(deliver_t: int, event: SomeIpEvent, can_rx_t: int) -> None:
        nonlocal filtered_idx, dropped_network
        if k == "someip_timeout_triggers_safe_state" and 300 <= deliver_t < 600:
            dropped_network += 1
            con.mark_dropped()
            return
        if k == "compound_can_jitter_plus_someip_drop" and 300 <= deliver_t < 600:
            filtered_idx += 1
            if filtered_idx % 2 == 0:
                dropped_network += 1
                con.mark_dropped()
                return
        con.receive(deliver_t, event, can_rx_t)
        if collect_trace:
            trace.append(
                {
                    "t": deliver_t,
                    "who": "deliver",
                    "kind": "someip",
                    "quality": QUALITY_LABELS.get(
                        int(event.quality), str(event.quality)
                    ),
                    "speed_x100": event.speed_x100,
                    "flags": event.flags,
                }
            )

    gw.deliver = deliver

    speed_kmh = float(start_speed)
    seq = 0
    counter = 0
    last_emitted_counter = 0
    stuck_counter = 0
    next_emit = phase
    max_bias_pct = 0.0
    last_unhealthy: int | None = None

    for t in range(0, end_ms + 1):
        slow_can = k == "compound_can_jitter_plus_someip_drop" and 300 <= t < 600
        drop_can = k in _DROP_CAN_KEYS and 300 <= t < 600
        crc_corrupt = (k == "can_crc_error_blocked_at_gw" and 300 <= t < 600) or (
            k == "reboot_clears_transient_keeps_confirmed_dtc"
            and (300 <= t < 330 or 500 <= t < 570)
        )
        counter_stuck = k == "e2e_counter_stuck_to_someip_degrade" and 300 <= t < 600
        gw.tx_stall = k == "gw_queue_overflow_latency_spike" and 300 <= t < 420
        gw.clock_skew_ms = (
            150 if (k == "clock_skew_breaks_correlation_id" and 300 <= t < 600) else 0
        )
        if k == "gw_mapping_scale_bug" and 300 <= t < 600:
            gw.mapping_scale = _LIMIT_SPEED
        elif k == "mapping_bias_within_tolerance_unseen" and 300 <= t < 600:
            gw.mapping_scale = 0.0101
        else:
            gw.mapping_scale = SPEED_RAW_LSB_KMH
        gw.latch_injected = bool(k == "partial_recovery_stale_flag" and 600 <= t < 900)

        if k == "e2e_counter_stuck_to_someip_degrade" and t == 300:
            stuck_counter = last_emitted_counter

        if (
            k == "reboot_clears_transient_keeps_confirmed_dtc"
            and t in (400, 700)
            and inject
        ):
            gw.reboot(t)

        if t == next_emit:
            if not drop_can:
                emit_counter = stuck_counter if counter_stuck else counter
                raw = int(round(speed_kmh * 100))
                data = encode_speed_frame(
                    seq, raw, emit_counter, corrupt_can_crc=crc_corrupt
                )
                if collect_trace:
                    frames_trace.append(
                        {
                            "t": t,
                            "who": "can",
                            "kind": "frame",
                            "hex": data.hex().upper(),
                            "seq": seq,
                            "counter": emit_counter,
                            "raw": raw,
                            "corrupt_crc": crc_corrupt,
                        }
                    )
                if not counter_stuck:
                    last_emitted_counter = emit_counter
                    counter = (counter + 1) & 0x0F
                seq += 1
                gw.receive_can(t, data)
            next_emit = t + (28 if slow_can else CAN_PERIOD_MS)

        gw.step(t)
        con.step(t)

        for req, exp, reason in plan_by_t.get(t, ()):
            response = gw.uds_request(t, req)
            resp_hex = response.hex().upper()
            ok = resp_hex == exp
            if not ok:
                uds_checks_ok = False
            if ok and reason is not None:
                uds_reasons.setdefault(reason, t)
            uds_log_all.append(
                {
                    "t": t,
                    "request": req.hex().upper(),
                    "response": resp_hex,
                    "expected": exp,
                    "ok": ok,
                    "reason": reason,
                }
            )

        if con.last_speed_kmh is not None and speed_kmh > 0:
            bias = abs(con.last_speed_kmh - speed_kmh) / speed_kmh * 100.0
            if bias > max_bias_pct:
                max_bias_pct = bias

        if not _healthy(gw, con):
            last_unhealthy = t

    healthy_end = _healthy(gw, con)
    recovered = healthy_end and uds_checks_ok
    recovery_time = (
        last_unhealthy + 1 if (last_unhealthy is not None and healthy_end) else None
    )
    recovery_latency = (
        recovery_time - spec.recovery_anchor_ms
        if recovery_time is not None and inject
        else None
    )

    reason_times: dict[str, int] = {}
    reason_times.update(gw.reason_t)
    reason_times.update(con.reason_t)
    reason_times.update(uds_reasons)

    expected = spec.expected_reasons if inject else ()
    exp_times = {r: reason_times[r] for r in expected if r in reason_times}
    detected = all(r in reason_times for r in expected) if inject else False
    first_det = min(exp_times.values()) - spec.anchor_ms if exp_times else None
    full_det = max(exp_times.values()) - spec.anchor_ms if exp_times else None
    con_times = list(con.reason_t.values())
    propagation = (
        min(con_times) - spec.fault_start_ms if (inject and con_times) else None
    )

    isolated = (
        con.unsafe_value_applied == 0
        and gw.forwarded_dirty == 0
        and gw.forwarded_from_corrupt == 0
        and gw.forwarded_from_e2e_invalid == 0
    )

    dtc_log: list[dict[str, Any]] = []
    dtc_log.extend(gw.dtc.events)
    dtc_log.extend(con.dtc.events)

    if collect_trace:
        trace.extend(frames_trace)
        trace.extend(gw.events)
        trace.extend(con.events)
        for rec in uds_log_all:
            trace.append(
                {
                    "t": rec["t"],
                    "who": "uds",
                    "kind": "uds",
                    "request": rec["request"],
                    "response": rec["response"],
                }
            )
        trace.sort(key=lambda e: (int(e["t"]), str(e["who"]), str(e["kind"])))

    return {
        "spec_key": spec.key,
        "seed": seed,
        "inject": inject,
        "detected": detected,
        "seen_reasons": tuple(sorted(reason_times)),
        "reason_times": reason_times,
        "first_detection_latency_ms": first_det,
        "detection_latency_ms": full_det,
        "propagation_latency_ms": propagation,
        "isolated": isolated,
        "recovered": recovered,
        "healthy_end": healthy_end,
        "recovery_time_ms": recovery_time,
        "recovery_latency_ms": recovery_latency,
        "uds_checks_ok": uds_checks_ok,
        "uds_log": tuple(uds_log_all),
        "dtc_log": tuple(dtc_log),
        "gateway_dtc_final": gw.dtc.final_status(),
        "consumer_dtc_final": con.dtc.final_status(),
        "max_latency_ms": gw.max_latency_ms,
        "overflow_events": gw.overflow_events,
        "rejected_range": con.rejected_range,
        "rejected_corr": con.rejected_corr,
        "unsafe_value_applied": con.unsafe_value_applied,
        "max_bias_pct": round(max_bias_pct, 4),
        "final_state": con.state,
        "frames_received": gw.frames_received,
        "events_delivered": con.received,
        "events_accepted_normal": con.accepted_normal,
        "dropped_network": dropped_network,
        "rejected_quality_safe": con.rejected_quality_safe,
        "latency_budget_exceeded": gw.latency_budget_exceeded,
        "trace": trace,
    }


def _digest_of(raw: dict[str, Any]) -> str:
    payload = {
        "detected": raw["detected"],
        "reason_times": raw["reason_times"],
        "first_detection_latency_ms": raw["first_detection_latency_ms"],
        "detection_latency_ms": raw["detection_latency_ms"],
        "propagation_latency_ms": raw["propagation_latency_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "recovery_latency_ms": raw["recovery_latency_ms"],
        "uds": [rec["response"] for rec in raw["uds_log"]],
        "gateway_dtc_final": raw["gateway_dtc_final"],
        "consumer_dtc_final": raw["consumer_dtc_final"],
        "max_latency_ms": raw["max_latency_ms"],
        "max_bias_pct": raw["max_bias_pct"],
        "final_state": raw["final_state"],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def run_trial(spec: ScenarioSpec, seed: int, trial: int) -> TrialResult:
    """결함 주입 1회 시행."""
    raw = _simulate(spec, seed, inject=True)
    return TrialResult(
        key=spec.key,
        trial=trial,
        seed=seed,
        detected=bool(raw["detected"]),
        expected_reasons=spec.expected_reasons,
        seen_reasons=tuple(raw["seen_reasons"]),
        reason_times=dict(raw["reason_times"]),
        first_detection_latency_ms=raw["first_detection_latency_ms"],
        detection_latency_ms=raw["detection_latency_ms"],
        propagation_latency_ms=raw["propagation_latency_ms"],
        isolated=bool(raw["isolated"]),
        recovered=bool(raw["recovered"]),
        recovery_time_ms=raw["recovery_time_ms"],
        recovery_latency_ms=raw["recovery_latency_ms"],
        uds_checks_ok=bool(raw["uds_checks_ok"]),
        uds_log=raw["uds_log"],
        dtc_log=raw["dtc_log"],
        gateway_dtc_final=dict(raw["gateway_dtc_final"]),
        consumer_dtc_final=dict(raw["consumer_dtc_final"]),
        max_latency_ms=int(raw["max_latency_ms"]),
        overflow_events=int(raw["overflow_events"]),
        rejected_range=int(raw["rejected_range"]),
        rejected_corr=int(raw["rejected_corr"]),
        unsafe_value_applied=int(raw["unsafe_value_applied"]),
        max_bias_pct=float(raw["max_bias_pct"]),
        final_state=str(raw["final_state"]),
        digest=_digest_of(raw),
    )


def run_control(spec: ScenarioSpec, seed: int, trial: int) -> dict[str, Any]:
    """같은 시드 정상 대조(결함 끔) — 오탐 여부."""
    raw = _simulate(spec, seed, inject=False)
    false_alarm = bool(
        raw["seen_reasons"]
        or raw["gateway_dtc_final"]
        or raw["consumer_dtc_final"]
        or raw["final_state"] != "NOMINAL"
        or not raw["healthy_end"]
    )
    return {
        "key": spec.key,
        "trial": trial,
        "seed": seed,
        "false_alarm": false_alarm,
        "seen_reasons": list(raw["seen_reasons"]),
        "max_latency_ms": raw["max_latency_ms"],
        "max_bias_pct": raw["max_bias_pct"],
        "final_state": raw["final_state"],
    }


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[TrialResult],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    detected = sum(1 for r in results if r.detected)
    isolated = sum(1 for r in results if r.isolated)
    recovered = sum(1 for r in results if r.recovered)
    lo, hi = wilson_interval_pct(detected, trials)

    first_lat = [
        r.first_detection_latency_ms
        for r in results
        if r.first_detection_latency_ms is not None
    ]
    full_lat = [
        r.detection_latency_ms for r in results if r.detection_latency_ms is not None
    ]
    prop_lat = [
        r.propagation_latency_ms
        for r in results
        if r.propagation_latency_ms is not None
    ]
    rec_lat = [
        r.recovery_latency_ms for r in results if r.recovery_latency_ms is not None
    ]

    reason_hist: dict[str, int] = {}
    for r in results:
        for reason in r.seen_reasons:
            reason_hist[reason] = reason_hist.get(reason, 0) + 1
    extra_reasons = sorted(set(reason_hist) - set(spec.expected_reasons))

    uds_responses: dict[str, str] = {}
    for r in results:
        for rec in r.uds_log:
            uds_responses[str(rec["t"])] = rec["response"]
    uds_all_ok = sum(1 for r in results if r.uds_checks_ok)

    return {
        "key": spec.key,
        "label": spec.label,
        "family": spec.family,
        "description": spec.description,
        "expected_reasons": list(spec.expected_reasons),
        "extra_reasons": extra_reasons,
        "reason_hist": dict(sorted(reason_hist.items())),
        "detect_expected": spec.detect_expected,
        "limitation": spec.limitation,
        "anchor_ms": spec.anchor_ms,
        "fault_start_ms": spec.fault_start_ms,
        "fault_end_ms": spec.fault_end_ms,
        "recovery_anchor_ms": spec.recovery_anchor_ms,
        "trials": trials,
        "detected": detected,
        "detection_rate_pct": round(100.0 * detected / trials, 4) if trials else 0.0,
        "wilson95_lower_pct": lo,
        "wilson95_upper_pct": hi,
        "isolated": isolated,
        "recovered": recovered,
        "first_detection_latency_ms": _stats(first_lat),
        "detection_latency_ms": _stats(full_lat),
        "propagation_latency_ms": _stats(prop_lat),
        "recovery_latency_ms": _stats(rec_lat),
        "control_trials": len(controls),
        "control_false_alarms": sum(1 for c in controls if c["false_alarm"]),
        "uds_responses": uds_responses,
        "uds_checks_ok": uds_all_ok,
        "max_latency_ms": _stats([r.max_latency_ms for r in results]),
        "overflow_events": _stats([r.overflow_events for r in results]),
        "rejected_range": _stats([r.rejected_range for r in results]),
        "rejected_corr": _stats([r.rejected_corr for r in results]),
        "max_bias_pct": round(max(r.max_bias_pct for r in results), 4)
        if results
        else 0.0,
        "unsafe_value_applied": sum(r.unsafe_value_applied for r in results),
        "final_states": sorted({r.final_state for r in results}),
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────
def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    rng = SplitMix64(seed)
    phase = rng.randrange(0, CAN_PERIOD_MS)
    start_speed = 50 + rng.randrange(0, 21)
    end_ms = SIM_END_MS

    if family == "normal_steady_cruise":
        tx_delay = 1 + rng.randrange(0, 2)
    elif family == "normal_speed_ramp_with_benign_jitter":
        tx_delay = 2 + rng.randrange(0, 39)
    elif family == "normal_counter_wrap_and_single_drop":
        tx_delay = 1 + rng.randrange(0, 2)
    else:
        raise ValueError(f"unknown normal family: {family}")

    gw = GatewayEcu(tx_delay_ms=tx_delay)
    con = ConsumerEcu()
    gw.deliver = con.receive

    seq = 0
    counter = 0
    next_emit = phase
    frame_idx = 0
    frames_emitted = 0
    last_arrival: int | None = None
    max_gap = 0
    counter_wraps = 0
    tolerated_drops = 0
    uds_reads = 0
    uds_ok = True

    for t in range(0, end_ms + 1):
        if t == next_emit:
            if family == "normal_speed_ramp_with_benign_jitter":
                ramp = min(t, 1000) / 1000.0
                speed_kmh = 20.0 + 100.0 * ramp
            else:
                speed_kmh = float(start_speed)

            dropped = False
            if (
                family == "normal_counter_wrap_and_single_drop"
                and frame_idx > 0
                and frame_idx % 29 == 25
            ):
                dropped = True
                tolerated_drops += 1
            if not dropped:
                raw = int(round(speed_kmh * 100))
                data = encode_speed_frame(seq, raw, counter)
                if last_arrival is not None:
                    gap = t - last_arrival
                    if gap > max_gap:
                        max_gap = gap
                last_arrival = t
                if counter == 0 and seq >= 15:
                    counter_wraps += 1
                counter = (counter + 1) & 0x0F
                seq += 1
                frames_emitted += 1
                gw.receive_can(t, data)
            frame_idx += 1
            if family == "normal_speed_ramp_with_benign_jitter":
                next_emit = t + (8 + rng.randrange(0, 5))
            else:
                next_emit = t + CAN_PERIOD_MS

        gw.step(t)
        con.step(t)

        if t % 100 == 50:
            response = gw.uds_request(t, uds_read_dtc_request(0xFF))
            uds_reads += 1
            if response.hex().upper() != "5902FF":
                uds_ok = False

    false_alarm = bool(
        gw.reason_t
        or con.reason_t
        or gw.dtc.entries
        or con.dtc.entries
        or con.state != "NOMINAL"
        or not _healthy(gw, con)
        or not uds_ok
    )
    return {
        "family": family,
        "false_alarm": false_alarm,
        "frames_emitted": frames_emitted,
        "events_delivered": con.received,
        "uds_reads": uds_reads,
        "uds_ok": uds_ok,
        "max_gap_ms": max_gap,
        "max_latency_ms": gw.max_latency_ms,
        "max_queue_depth": gw.max_queue_depth,
        "max_age_ms": con.max_abs_age_ms,
        "counter_wraps": counter_wraps,
        "tolerated_drops": tolerated_drops,
        "max_bias_pct": round(con.max_bias_pct, 4),
        "final_state": con.state,
        "reasons": sorted({**gw.reason_t, **con.reason_t}),
    }


def _summarize_normal(family: str, runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    trials = len(runs)
    false_alarms = sum(1 for r in runs if r["false_alarm"])
    max_gap = max(r["max_gap_ms"] for r in runs)
    max_lat = max(r["max_latency_ms"] for r in runs)
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "frames_emitted_total": sum(r["frames_emitted"] for r in runs),
        "events_delivered_total": sum(r["events_delivered"] for r in runs),
        "evs_per_trial": _stats([r["events_delivered"] for r in runs]),
        "frames_per_trial": _stats([r["frames_emitted"] for r in runs]),
        "uds_reads_total": sum(r["uds_reads"] for r in runs),
        "uds_all_ok": sum(1 for r in runs if r["uds_ok"]),
        "max_gap_ms": max_gap,
        "max_latency_ms": max_lat,
        "min_gap_margin_ms": CAN_LATENCY_BUDGET_MS - max_gap,
        "min_latency_margin_ms": SOMEIP_LATENCY_BUDGET_MS - max_lat,
        "max_queue_depth": max(r["max_queue_depth"] for r in runs),
        "max_age_ms": max(r["max_age_ms"] for r in runs),
        "counter_wraps_total": sum(r["counter_wraps"] for r in runs),
        "tolerated_drops_total": sum(r["tolerated_drops"] for r in runs),
        "max_bias_pct": max(r["max_bias_pct"] for r in runs),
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
    all_reasons = sorted({reason for r in all_runs for reason in r["reasons"]})
    return {
        "families": families,
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": round(100.0 * false_alarms / trials, 4)
        if trials
        else 0.0,
        "wilson95_upper_pct": wilson_upper_pct(false_alarms, trials),
        "frames_emitted": sum(r["frames_emitted"] for r in all_runs),
        "events_delivered": sum(r["events_delivered"] for r in all_runs),
        "uds_reads": sum(r["uds_reads"] for r in all_runs),
        "max_gap_ms": max(r["max_gap_ms"] for r in all_runs),
        "max_latency_ms": max(r["max_latency_ms"] for r in all_runs),
        "min_gap_margin_ms": CAN_LATENCY_BUDGET_MS
        - max(r["max_gap_ms"] for r in all_runs),
        "min_latency_margin_ms": SOMEIP_LATENCY_BUDGET_MS
        - max(r["max_latency_ms"] for r in all_runs),
        "max_queue_depth": max(r["max_queue_depth"] for r in all_runs),
        "max_age_ms": max(r["max_age_ms"] for r in all_runs),
        "counter_wraps": sum(r["counter_wraps"] for r in all_runs),
        "tolerated_drops": sum(r["tolerated_drops"] for r in all_runs),
        "reasons": all_reasons,
    }


# ── 벡터 ─────────────────────────────────────────────────────────────────────
def build_vectors() -> dict[str, Any]:
    sample_frame = encode_speed_frame(0x1234, 6000, 5)
    decoded = decode_speed_frame(sample_frame)
    corrupt = decode_speed_frame(
        encode_speed_frame(0x1234, 6000, 5, corrupt_can_crc=True)
    )
    corrupt_e2e = decode_speed_frame(
        encode_speed_frame(0x1234, 6000, 5, corrupt_e2e_crc=True)
    )

    ev = SomeIpEvent(
        client_id=0x0011,
        session_id=7,
        can_seq=0x1234,
        gateway_rx_time_ms=1000,
        speed_x100=6000,
        quality=int(Quality.NORMAL),
        e2e_counter=5,
        flags=0,
        correlation_id=make_correlation_id(0x1234, 5),
    )
    ev_bytes = encode_someip_event(ev)
    ev_dec = decode_someip_event(ev_bytes)

    active_hex = uds_read_dtc_response([(0xC10001, 0x2F)]).hex().upper()
    confirmed_hex = uds_read_dtc_response([(0xC10002, 0x08)]).hex().upper()
    empty_hex = uds_read_dtc_response([]).hex().upper()
    clear_reject_hex = uds_negative(0x14, 0x22).hex().upper()
    clear_ok_hex = uds_clear_positive().hex().upper()

    lo0, hi0 = wilson_interval_pct(0, 600)
    lo200, hi200 = wilson_interval_pct(0, 200)
    lof, hif = wilson_interval_pct(200, 200)
    lo180, hi180 = wilson_interval_pct(180, 200)

    replay_spec = SCENARIO_BY_KEY["can_drop_propagates_to_dtc"]
    replay_seed = _trial_seed(BASE_SEED, 0, 0)
    raw_a = _simulate(replay_spec, replay_seed, inject=True)
    raw_b = _simulate(replay_spec, replay_seed, inject=True)
    digest_a = _digest_of(raw_a)
    digest_b = _digest_of(raw_b)

    trace_spec = replay_spec
    trace_raw = _simulate(trace_spec, replay_seed, inject=True, collect_trace=True)
    trace = trace_raw["trace"]

    return {
        "crc": {
            "crc16_ccitt_false_123456789": f"{crc16_ccitt_false(b'123456789'):04X}",
            "crc8_sae_j1850_123456789": f"{crc8_sae_j1850(b'123456789'):02X}",
            "crc16_empty": f"{crc16_ccitt_false(b''):04X}",
            "crc8_empty": f"{crc8_sae_j1850(b''):02X}",
            "data_id": f"{E2E_DATA_ID:04X}",
        },
        "can_frame": {
            "seq": 0x1234,
            "raw_speed": 6000,
            "counter": 5,
            "hex": sample_frame.hex().upper(),
            "decoded_seq": decoded.seq,
            "decoded_raw": decoded.raw_speed,
            "decoded_counter": decoded.e2e_counter,
            "decoded_can_crc_ok": decoded.can_crc_ok,
            "decoded_e2e_crc_ok": decoded.e2e_crc_ok,
            "corrupt_can_crc_ok": corrupt.can_crc_ok,
            "corrupt_e2e_crc_ok": corrupt_e2e.e2e_crc_ok,
        },
        "someip_event": {
            "hex": ev_bytes.hex().upper(),
            "header_hex": ev_bytes[:16].hex().upper(),
            "payload_hex": ev_bytes[16:].hex().upper(),
            "total_len": len(ev_bytes),
            "roundtrip_equal": ev_dec == ev,
            "speed_kmh": ev_dec.speed_kmh,
        },
        "uds": {
            "read_active_hex": active_hex,
            "read_confirmed_hex": confirmed_hex,
            "read_empty_hex": empty_hex,
            "clear_rejected_hex": clear_reject_hex,
            "clear_ok_hex": clear_ok_hex,
            "request_read_hex": uds_read_dtc_request(0xFF).hex().upper(),
            "request_clear_hex": uds_clear_dtc_request().hex().upper(),
        },
        "dtc": {
            f"{d.code:06X}": {"key": d.key, "source": d.source, "label": d.label}
            for d in DTC_DEFS
        },
        "wilson": {
            "zero_n600": [lo0, hi0],
            "zero_n200": [lo200, hi200],
            "full_n200": [lof, hif],
            "k180_n200": [lo180, hi180],
        },
        "replay": {
            "scenario": replay_spec.key,
            "seed": replay_seed,
            "digest_a": digest_a,
            "digest_b": digest_b,
            "equal": digest_a == digest_b,
        },
        "trace": trace,
        "sample_reasons": sorted(raw_a["reason_times"]),
    }


def run_experiment(
    normal_trials: int = DEFAULT_TRIALS,
    fault_trials: int = DEFAULT_TRIALS,
) -> dict[str, Any]:
    """전체 실험 — 정상 3갈래 · 시나리오 13종 · 대조 · 벡터."""
    t0 = time.perf_counter()
    normal = run_normal_suite(normal_trials)

    scenarios: dict[str, Any] = {}
    for idx, spec in enumerate(SCENARIO_SPECS):
        results: list[TrialResult] = []
        controls: list[dict[str, Any]] = []
        for trial in range(fault_trials):
            seed = _trial_seed(BASE_SEED, idx, trial)
            results.append(run_trial(spec, seed, trial))
            controls.append(run_control(spec, seed, trial))
        scenarios[spec.key] = summarize_scenario(spec, results, controls)

    target_keys = [s.key for s in SCENARIO_SPECS if not s.limitation]
    limit_keys = [s.key for s in SCENARIO_SPECS if s.limitation]
    target_trials = sum(scenarios[k]["trials"] for k in target_keys)
    target_detected = sum(scenarios[k]["detected"] for k in target_keys)
    limit_trials = sum(scenarios[k]["trials"] for k in limit_keys)
    limit_detected = sum(scenarios[k]["detected"] for k in limit_keys)
    control_trials = sum(scenarios[k]["control_trials"] for k in SCENARIO_ORDER)
    control_false = sum(scenarios[k]["control_false_alarms"] for k in SCENARIO_ORDER)

    first_medians = [
        scenarios[k]["first_detection_latency_ms"]["median"]
        for k in target_keys
        if scenarios[k]["first_detection_latency_ms"] is not None
    ]
    prop_medians = [
        scenarios[k]["propagation_latency_ms"]["median"]
        for k in target_keys
        if scenarios[k]["propagation_latency_ms"] is not None
    ]
    rec_medians = [
        scenarios[k]["recovery_latency_ms"]["median"]
        for k in target_keys
        if scenarios[k]["recovery_latency_ms"] is not None
    ]
    all_first: list[float] = []
    for k in target_keys:
        st = scenarios[k]["first_detection_latency_ms"]
        if st is not None:
            all_first.extend([st["min"], st["max"]])

    totals = {
        "target_scenarios": len(target_keys),
        "limitation_scenarios": len(limit_keys),
        "limitation_keys": limit_keys,
        "fault_trials": fault_trials,
        "target_trials": target_trials,
        "detected": target_detected,
        "detection_rate_pct": round(100.0 * target_detected / target_trials, 4)
        if target_trials
        else 0.0,
        "isolated": sum(scenarios[k]["isolated"] for k in target_keys),
        "recovered": sum(scenarios[k]["recovered"] for k in target_keys),
        "limitation_trials": limit_trials,
        "limitation_detected": limit_detected,
        "control_trials": control_trials,
        "control_false_alarms": control_false,
        "normal_trials": normal["trials"],
        "normal_false_alarms": normal["false_alarms"],
        "normal_frames": normal["frames_emitted"],
        "normal_events": normal["events_delivered"],
        "normal_uds_reads": normal["uds_reads"],
        "first_detection_median_of_medians": round(median(first_medians), 1)
        if first_medians
        else None,
        "first_detection_min": min(all_first) if all_first else None,
        "first_detection_max": max(all_first) if all_first else None,
        "propagation_median_of_medians": round(median(prop_medians), 1)
        if prop_medians
        else None,
        "recovery_median_of_medians": round(median(rec_medians), 1)
        if rec_medians
        else None,
        "unsafe_value_applied": sum(
            scenarios[k]["unsafe_value_applied"] for k in SCENARIO_ORDER
        ),
    }

    vectors = build_vectors()

    config = {
        "base_seed": BASE_SEED,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "fault_start_ms": FAULT_START_MS,
        "fault_end_ms": FAULT_END_MS,
        "sim_end_ms": SIM_END_MS,
        "scenario_count": len(target_keys),
        "limitation_count": len(limit_keys),
        "normal_families": list(NORMAL_FAMILIES),
        "thresholds": {
            "can_period_ms": CAN_PERIOD_MS,
            "can_latency_budget_ms": CAN_LATENCY_BUDGET_MS,
            "e2e_timeout_ms": E2E_TIMEOUT_MS,
            "e2e_max_delta_counter": E2E_MAX_DELTA_COUNTER,
            "e2e_error_threshold": E2E_ERROR_THRESHOLD,
            "can_crc_error_threshold": CAN_CRC_ERROR_THRESHOLD,
            "heal_valid_frames": HEAL_VALID_FRAMES,
            "someip_latency_budget_ms": SOMEIP_LATENCY_BUDGET_MS,
            "someip_timeout_ms": SOMEIP_TIMEOUT_MS,
            "someip_age_max_ms": SOMEIP_AGE_MAX_MS,
            "someip_heartbeat_period_ms": SOMEIP_HEARTBEAT_PERIOD_MS,
            "someip_drop_window_ms": SOMEIP_DROP_WINDOW_MS,
            "someip_drop_ratio_pct": SOMEIP_DROP_RATIO_PCT,
            "someip_drop_min_advances": SOMEIP_DROP_MIN_ADVANCES,
            "gw_queue_capacity": GW_QUEUE_CAPACITY,
            "gw_tx_delay_ms": GW_TX_DELAY_MS,
            "dtc_confirm_hold_ms": DTC_CONFIRM_HOLD_MS,
            "dtc_pending_aging_ms": DTC_PENDING_AGING_MS,
            "stale_flag_watchdog_ms": STALE_FLAG_WATCHDOG_MS,
            "stale_latch_valid_frames": STALE_LATCH_VALID_FRAMES,
            "speed_raw_lsb_kmh": SPEED_RAW_LSB_KMH,
            "speed_min_kmh": SPEED_MIN_KMH,
            "speed_max_kmh": SPEED_MAX_KMH,
            "mapping_scale_bug": _LIMIT_SPEED,
            "mapping_bias_unseen": 0.0101,
            "clock_skew_ms": 150,
            "queue_stall_ms": 120,
            "slow_can_period_ms": 28,
        },
        "flags": {
            "event_flag_range_error": EVENT_FLAG_RANGE_ERROR,
            "event_flag_heartbeat": EVENT_FLAG_HEARTBEAT,
            "event_flag_latch": EVENT_FLAG_LATCH,
        },
    }

    runtime = round(time.perf_counter() - t0, 2)
    return {
        "schema_version": SCHEMA_VERSION,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpus": os.cpu_count() or 0,
        },
        "config": config,
        "normal": normal,
        "scenario_order": list(SCENARIO_ORDER),
        "scenarios": scenarios,
        "totals": totals,
        "vectors": vectors,
        "runtime_sec": runtime,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #11 크로스 도메인 파이프라인 결함 전파·복구 시뮬레이션"
    )
    parser.add_argument(
        "--json", type=Path, default=Path("reports/vehicle-sw-cross11/run.json")
    )
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)
    run = run_experiment(
        normal_trials=args.normal_trials, fault_trials=args.fault_trials
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.json} ({run['runtime_sec']} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
