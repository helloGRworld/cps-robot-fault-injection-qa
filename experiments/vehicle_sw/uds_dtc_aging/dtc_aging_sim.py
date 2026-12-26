"""차량 SW QA #16 — UDS DTC 스냅샷·확장 데이터·에이징 카운터 무결성 결함 주입.

경로: 진단 테스터(동작 사이클 스크립트) → 가상 DTC ECU(시험 결과 반영 · 0x19
ReadDTCInformation 4종 서브펑션 · 0x14 소거 · NVM 커밋) → 감독관(상태·스냅샷·
확장 데이터·에이징·소거·NVM 불변식 감시).

  · 정상 3갈래 × 200회 — 전체 수명주기, 소거·재무장 주기, 조회 전용·NRC 경계
  · 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회
     1. pending_to_confirmed_promotion_missing — 두 번째 고장 사이클인데 확정 미승격
     2. status_bitmask_filter_error — 0x19 0x02 마스크에서 확정 비트 무시
     3. status_byte_reported_wrong — 응답 상태 바이트에서 확정 비트 누락
     4. snapshot_overwrite — 두 번째 고장에서 Freeze Frame 덮어쓰기
     5. snapshot_missing — 첫 고장 스냅샷 미저장(0x19 0x04 → 0x31)
     6. snapshot_record_number_error — 0x19 0x04 레코드 번호 0x02 오답
     7. extdata_occurrence_counter_mismatch — 확장 데이터 발생 횟수 고정
     8. extdata_aging_counter_stale — 확장 데이터 에이징 값 0 고정
     9. aging_counter_not_incremented — 고장 없던 사이클에 에이징 미증가
    10. aging_counter_early_delete — 임계 2회에서 조기 삭제
    11. aging_reset_missing_on_refailure — 재고장 뒤 에이징 미초기화
    12. clear_residual_data — 0x14 소거 뒤 스냅샷·확장 데이터 잔존
    13. power_cycle_nvm_loss — 재기동 때 NVM 저장분(확정 DTC) 유실
    14. nvm_erase_wear_unobservable — NVM 소거 4배 마모(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·진단 스택이 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/uds_dtc_aging/dtc_aging_sim.py \
        --json reports/vehicle-sw-dtcaging16/run.json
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

from experiments.vehicle_sw.uds_dtc_aging.dtc_aging import (
    AGING_THRESHOLD,
    ANOMALY_LATCH_MS,
    AVAILABILITY_MASK,
    BASE_SEED,
    CYCLE_COUNT,
    CYCLE_MS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    DTC_ORDER,
    DTC_P0101,
    DTC_P0300,
    EARLY_DELETE_THRESHOLD,
    EMPTY_FAULTS,
    EXT_DATA_LEN,
    EXT_DATA_RECORD_NUMBER,
    FAULT_LABELS,
    FDC_MAX,
    FDC_STEP,
    GROUP_ALL_DTCS,
    NRC_INCORRECT_LENGTH,
    NRC_LABELS,
    NRC_REQUEST_OUT_OF_RANGE,
    NRC_SERVICE_NOT_SUPPORTED,
    NRC_SUBFUNCTION_NOT_SUPPORTED,
    NVM_ENDURANCE,
    OCCURRENCE_MAX,
    SID_CLEAR_DIAGNOSTIC_INFORMATION,
    SID_READ_DTC_INFORMATION,
    SIM_END_MS,
    SNAPSHOT_LEN,
    SNAPSHOT_RECORD_NUMBER,
    SUB_REPORT_DTC_BY_STATUS_MASK,
    SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER,
    SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER,
    SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK,
    TICK_MS,
    WEAR_MULTIPLIER,
    DtcAgingEcu,
    DtcAgingMonitor,
    Exchange,
    Snapshot,
    SplitMix64,
    dtc_name,
    dtc_to_bytes,
    fault_code_hex,
    hex_bytes,
    status_byte_of,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #16: UDS DTC 스냅샷·에이징 카운터"
EXPERIMENT = "vehicle_sw/uds_dtc_aging"

MASK64 = 0xFFFFFFFFFFFFFFFF

#: 스크립트 오프셋(ms) — 사이클 시작 기준.
BOOT_OFFSET_MS = 0
TEST_OFFSET_MS = 100
READ_OFFSET_MS = 300
READ_STEP_MS = 10
CLEAR_OFFSET_MS = 600
POST_CLEAR_OFFSET_MS = 700
OFF_OFFSET_MS = 900

CLEAR_ALL_REQUEST = bytes(
    [SID_CLEAR_DIAGNOSTIC_INFORMATION]
    + list(GROUP_ALL_DTCS.to_bytes(3, "big"))
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_dtc_lifecycle",
    "normal_clear_and_rearm_cycle",
    "normal_read_only_nrc_edges",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_dtc_lifecycle": (
        "전체 수명주기(보류→확정→에이징 아웃→소거→재무장→NVM)"
    ),
    "normal_clear_and_rearm_cycle": "0x14 소거·재무장·재확정·에이징 주기",
    "normal_read_only_nrc_edges": "조회 전용·빈 저장소·NRC 경계 프로브",
}


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


# ── 스크립트 단계 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScriptStep:
    """테스터 타임라인 단계 1건."""

    t: int
    kind: str
    cycle: int = 0
    dtc: int = 0
    result: str = ""
    ctx: int = -1
    raw: bytes = b""


def _read_dtc_requests(
    focus: int, with_count: bool
) -> tuple[bytes, ...]:
    """조회 묶음 — 02 FF · 02 08 · 04 · 06 (+ 01 08)."""
    body = bytes([SID_READ_DTC_INFORMATION])
    out = [
        body + bytes([SUB_REPORT_DTC_BY_STATUS_MASK, 0xFF]),
        body + bytes([SUB_REPORT_DTC_BY_STATUS_MASK, 0x08]),
        body
        + bytes([SUB_REPORT_DTC_SNAPSHOT_RECORD_BY_DTC_NUMBER])
        + dtc_to_bytes(focus)
        + bytes([SNAPSHOT_RECORD_NUMBER]),
        body
        + bytes([SUB_REPORT_DTC_EXT_DATA_RECORD_BY_DTC_NUMBER])
        + dtc_to_bytes(focus)
        + bytes([EXT_DATA_RECORD_NUMBER]),
    ]
    if with_count:
        out.append(
            body + bytes([SUB_REPORT_NUMBER_OF_DTC_BY_STATUS_MASK, 0x08])
        )
    return tuple(out)


def _clear_request(group: int = GROUP_ALL_DTCS, length: int = 3) -> bytes:
    raw = bytes([SID_CLEAR_DIAGNOSTIC_INFORMATION])
    raw += group.to_bytes(3, "big")[:length]
    return raw


def _append_bundle(
    steps: list[ScriptStep],
    base_t: int,
    cycle: int,
    focus: int,
    with_count: bool,
) -> None:
    for idx, raw in enumerate(_read_dtc_requests(focus, with_count)):
        steps.append(
            ScriptStep(
                t=base_t + idx * READ_STEP_MS,
                kind="read",
                cycle=cycle,
                raw=raw,
            )
        )


#: 전체 수명주기 시험 일정 — 사이클 → (DTC, 결과, 문맥 번호).
MAIN_TESTS: dict[int, tuple[tuple[int, str, int], ...]] = {
    0: ((DTC_P0101, "fail", 0),),
    1: ((DTC_P0101, "fail", 1),),
    2: ((DTC_P0101, "pass", -1),),
    3: ((DTC_P0101, "pass", -1),),
    4: ((DTC_P0101, "pass", -1),),
    5: ((DTC_P0101, "fail", 2),),
    6: ((DTC_P0101, "fail", 3),),
    7: ((DTC_P0101, "pass", -1),),
    8: ((DTC_P0101, "pass", -1),),
    9: ((DTC_P0101, "pass", -1),),
    10: ((DTC_P0101, "pass", -1),),
    11: ((DTC_P0101, "pass", -1),),
    12: ((DTC_P0101, "pass", -1),),
    14: ((DTC_P0300, "fail", 4),),
    15: ((DTC_P0300, "fail", 5),),
    17: ((DTC_P0300, "fail", 6),),
    18: ((DTC_P0300, "fail", 7),),
}
MAIN_CLEAR_CYCLES: tuple[int, ...] = (16, 19, 20)
MAIN_COUNT_READ_CYCLES: tuple[int, ...] = (1, 5, 13, 15, 16, 17, 19, 20)
MAIN_LAST_DTC_P0101_CYCLE = 12


def _main_steps() -> tuple[ScriptStep, ...]:
    """전체 수명주기 스크립트(21 사이클 · 21 s)."""
    steps: list[ScriptStep] = []
    for cycle in range(CYCLE_COUNT):
        base = cycle * CYCLE_MS
        focus = DTC_P0101 if cycle <= MAIN_LAST_DTC_P0101_CYCLE else DTC_P0300
        steps.append(ScriptStep(t=base + BOOT_OFFSET_MS, kind="boot",
                                cycle=cycle))
        for idx, (dtc, result, ctx) in enumerate(MAIN_TESTS.get(cycle, ())):
            steps.append(
                ScriptStep(
                    t=base + TEST_OFFSET_MS + idx * READ_STEP_MS,
                    kind="test",
                    cycle=cycle,
                    dtc=dtc,
                    result=result,
                    ctx=ctx,
                )
            )
        _append_bundle(
            steps,
            base + READ_OFFSET_MS,
            cycle,
            focus,
            cycle in MAIN_COUNT_READ_CYCLES,
        )
        if cycle in MAIN_CLEAR_CYCLES:
            steps.append(
                ScriptStep(
                    t=base + CLEAR_OFFSET_MS,
                    kind="clear",
                    cycle=cycle,
                    raw=CLEAR_ALL_REQUEST,
                )
            )
            _append_bundle(
                steps,
                base + POST_CLEAR_OFFSET_MS,
                cycle,
                focus,
                cycle in MAIN_COUNT_READ_CYCLES,
            )
        steps.append(
            ScriptStep(t=base + OFF_OFFSET_MS, kind="off", cycle=cycle)
        )
    return tuple(steps)


#: 정상 갈래 2 — 소거·재무장 주기(10 사이클).
CLEAR_REARM_TESTS: dict[int, tuple[tuple[int, str, int], ...]] = {
    0: ((DTC_P0101, "fail", 0),),
    1: ((DTC_P0101, "fail", 1),),
    3: ((DTC_P0101, "fail", 2),),
    4: ((DTC_P0101, "fail", 3),),
    5: ((DTC_P0101, "pass", -1),),
    6: ((DTC_P0101, "pass", -1),),
    8: ((DTC_P0300, "fail", 4),),
    9: ((DTC_P0300, "pass", -1),),
}
CLEAR_REARM_CLEAR_CYCLES: tuple[int, ...] = (2, 7)
CLEAR_REARM_COUNT_CYCLES: tuple[int, ...] = (1, 4, 7, 9)
CLEAR_REARM_CYCLES = 10
CLEAR_REARM_LAST_P0101_CYCLE = 7


def _clear_rearm_steps() -> tuple[ScriptStep, ...]:
    steps: list[ScriptStep] = []
    for cycle in range(CLEAR_REARM_CYCLES):
        base = cycle * CYCLE_MS
        focus = (
            DTC_P0101
            if cycle <= CLEAR_REARM_LAST_P0101_CYCLE
            else DTC_P0300
        )
        steps.append(ScriptStep(t=base, kind="boot", cycle=cycle))
        for idx, (dtc, result, ctx) in enumerate(
            CLEAR_REARM_TESTS.get(cycle, ())
        ):
            steps.append(
                ScriptStep(
                    t=base + TEST_OFFSET_MS + idx * READ_STEP_MS,
                    kind="test",
                    cycle=cycle,
                    dtc=dtc,
                    result=result,
                    ctx=ctx,
                )
            )
        _append_bundle(
            steps,
            base + READ_OFFSET_MS,
            cycle,
            focus,
            cycle in CLEAR_REARM_COUNT_CYCLES,
        )
        if cycle in CLEAR_REARM_CLEAR_CYCLES:
            steps.append(
                ScriptStep(
                    t=base + CLEAR_OFFSET_MS,
                    kind="clear",
                    cycle=cycle,
                    raw=CLEAR_ALL_REQUEST,
                )
            )
            _append_bundle(
                steps,
                base + POST_CLEAR_OFFSET_MS,
                cycle,
                focus,
                cycle in CLEAR_REARM_COUNT_CYCLES,
            )
        steps.append(ScriptStep(t=base + OFF_OFFSET_MS, kind="off",
                                cycle=cycle))
    return tuple(steps)


#: 정상 갈래 3 — 조회 전용·NRC 경계 프로브(6 사이클).
READ_ONLY_CYCLES = 6


def _read_only_steps() -> tuple[ScriptStep, ...]:
    steps: list[ScriptStep] = []
    for cycle in range(READ_ONLY_CYCLES):
        base = cycle * CYCLE_MS
        steps.append(ScriptStep(t=base, kind="boot", cycle=cycle))
        steps.append(ScriptStep(t=base + OFF_OFFSET_MS, kind="off",
                                cycle=cycle))
    probes: tuple[tuple[int, bytes], ...] = (
        (300, bytes([SID_READ_DTC_INFORMATION, 0x02, 0xFF])),
        (310, bytes([SID_READ_DTC_INFORMATION, 0x01, 0x08])),
        (
            320,
            bytes([SID_READ_DTC_INFORMATION, 0x04])
            + dtc_to_bytes(DTC_P0101)
            + bytes([0x01]),
        ),
        (
            330,
            bytes([SID_READ_DTC_INFORMATION, 0x06])
            + dtc_to_bytes(DTC_P0300)
            + bytes([0x01]),
        ),
        (
            340,
            bytes([SID_READ_DTC_INFORMATION, 0x04])
            + dtc_to_bytes(DTC_P0101)
            + bytes([0x02]),
        ),
        (350, bytes([SID_READ_DTC_INFORMATION, 0x07])),
        (
            360,
            bytes([SID_READ_DTC_INFORMATION, 0x04])
            + dtc_to_bytes(DTC_P0101),
        ),
        (370, bytes([SID_READ_DTC_INFORMATION, 0x01])),
        (380, bytes([0x22, 0xF1, 0x90])),
        (390, _clear_request(0x123456)),
        (400, _clear_request(GROUP_ALL_DTCS, length=2)),
        (410, CLEAR_ALL_REQUEST),
        (420, bytes([SID_READ_DTC_INFORMATION, 0x02, 0xFF])),
        (430, bytes([SID_READ_DTC_INFORMATION, 0x01, 0x08])),
    )
    for t, raw in probes:
        steps.append(ScriptStep(t=t, kind="read", cycle=0, raw=raw))
    for cycle in range(1, READ_ONLY_CYCLES):
        base = cycle * CYCLE_MS
        _append_bundle(
            steps,
            base + READ_OFFSET_MS,
            cycle,
            DTC_P0101 if cycle % 2 == 1 else DTC_P0300,
            cycle == READ_ONLY_CYCLES - 1,
        )
    steps.sort(key=lambda s: s.t)
    return tuple(steps)


# ── 시나리오 명세 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioSpec:
    """DTC 무결성 시나리오 한 종의 계약 메타데이터."""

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
        key="pending_to_confirmed_promotion_missing",
        label="두 번째 고장 사이클 확정 미승격 → 보류(Pending)로 남음",
        family="status_promotion",
        fault_start_ms=0,
        fault_end_ms=1200,
        expected_reasons=("pending_not_promoted_to_confirmed",),
        expected_affected=("STATUS",),
        description=(
            "0~1200 ms 직전부터 보류인 DTC 가 다시 고장 나도 확정으로 승격하지 "
            "않는다. 1100 ms 두 번째 P0101 고장에서 확정 비트가 서지 않아 감독관이 "
            "미승격을 기록한다. 5100·6100 ms 재고장 때 정상 승격이 이뤄져 확정이 "
            "서며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="status_bitmask_filter_error",
        label="0x19 0x02 마스크에서 확정 비트 무시 → 확정 조회가 빈 목록",
        family="status_reply",
        fault_start_ms=0,
        fault_end_ms=2400,
        expected_reasons=("status_bitmask_error",),
        expected_affected=("STATUS",),
        description=(
            "0~2400 ms 0x19 0x01·0x02 의 상태 마스크에서 확정 비트(0x08)를 무시한다. "
            "1310 ms 확정 DTC 가 있는데도 마스크 0x08 조회가 빈 목록(0x19 0x01 은 "
            "개수 0)을 돌려줘 감독관이 마스크 필터 오답을 기록한다. 3000 ms 점검에서 "
            "정상 선택이 확인되며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="status_byte_reported_wrong",
        label="응답 상태 바이트에서 확정 비트 누락 → 0x04 로 보고",
        family="status_reply",
        fault_start_ms=0,
        fault_end_ms=2400,
        expected_reasons=("status_byte_mismatch",),
        expected_affected=("STATUS",),
        description=(
            "0~2400 ms 0x19 0x02 응답의 상태 바이트에서 확정 비트(0x08)를 지워 "
            "보고한다. 1300 ms 확정 P0101 이 0xAF 대신 0xA7 로 보고돼 감독관이 상태 "
            "바이트 불일치를 기록한다. 3000 ms 점검에서 정상 상태 바이트가 확인되며 "
            "복구된다."
        ),
    ),
    ScenarioSpec(
        key="snapshot_overwrite",
        label="두 번째 고장에서 Freeze Frame 덮어쓰기 → 첫 고장 문맥 소실",
        family="snapshot",
        fault_start_ms=0,
        fault_end_ms=1200,
        expected_reasons=("snapshot_overwrite",),
        expected_affected=("SNAPSHOT",),
        description=(
            "0~1200 ms 고장이 다시 나면 Freeze Frame 스냅샷을 새 운전 문맥으로 "
            "덮어쓴다. 1100 ms 두 번째 P0101 고장에서 스냅샷이 첫 고장(문맥 A) 대신 "
            "문맥 B 로 바뀌어 감독관이 덮어쓰기를 기록한다. 16600 ms 0x14 소거가 "
            "스냅샷을 비워 기준과 같아지며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="snapshot_missing",
        label="첫 고장 스냅샷 미저장 → 0x19 0x04 가 0x31",
        family="snapshot",
        fault_start_ms=0,
        fault_end_ms=6200,
        expected_reasons=("snapshot_missing",),
        expected_affected=("SNAPSHOT",),
        description=(
            "0~6200 ms 첫 고장 때 Freeze Frame 스냅샷을 저장하지 않는다. 100 ms 첫 "
            "P0101 고장부터 ECU 스냅샷이 비어 있고 300 ms 0x19 0x04 조회가 0x31 을 "
            "돌려줘 감독관이 스냅샷 누락을 기록한다. 16600 ms 0x14 소거로 스냅샷 "
            "기준이 비워지며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="snapshot_record_number_error",
        label="0x19 0x04 레코드 번호 0x02 오답 → 레코드 1 요청에 2 응답",
        family="snapshot",
        fault_start_ms=0,
        fault_end_ms=2400,
        expected_reasons=("snapshot_wrong_record",),
        expected_affected=("SNAPSHOT",),
        description=(
            "0~2400 ms 0x19 0x04 응답의 스냅샷 레코드 번호를 0x01 대신 0x02 로 "
            "보낸다. 300·1300·2300 ms 조회가 모두 레코드 2 로 응답해 감독관이 레코드 "
            "번호 오답을 기록한다. 3300 ms 조회에서 정상 레코드 1 이 확인되며 "
            "복구된다."
        ),
    ),
    ScenarioSpec(
        key="extdata_occurrence_counter_mismatch",
        label="확장 데이터 발생 횟수 고정 → 두 번째 고장 뒤에도 1",
        family="extdata",
        fault_start_ms=0,
        fault_end_ms=2400,
        expected_reasons=("occurrence_counter_mismatch",),
        expected_affected=("EXTDATA",),
        description=(
            "0~2400 ms 0x19 0x06 확장 데이터의 발생 횟수를 1 로 고정한다. 1300 ms "
            "두 번째 고장 뒤 조회에서 발생 횟수가 2 대신 1 로 나와 감독관이 불일치를 "
            "기록한다. 3300 ms 조회에서 정상 발생 횟수 2 가 확인되며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="extdata_aging_counter_stale",
        label="확장 데이터 에이징 값 0 고정 → 내부 에이징과 불일치",
        family="extdata",
        fault_start_ms=0,
        fault_end_ms=3400,
        expected_reasons=("extdata_aging_mismatch",),
        expected_affected=("EXTDATA",),
        description=(
            "0~3400 ms 0x19 0x06 확장 데이터의 에이징 값을 0 으로 고정한다. 내부 "
            "에이징 카운터는 정상 증가해 3300 ms 조회에서 에이징 1 이 기대되지만 "
            "응답은 0 이라 감독관이 에이징 값 불일치를 기록한다. 4000 ms 점검에서 "
            "정상 값이 확인되며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="aging_counter_not_incremented",
        label="고장 없던 사이클에 에이징 미증가 → 카운터 0 고정",
        family="aging",
        fault_start_ms=2500,
        fault_end_ms=4500,
        expected_reasons=("aging_counter_not_incremented",),
        expected_affected=("AGING",),
        description=(
            "2500~4500 ms 고장 없이 끝난 사이클의 에이징 카운터를 올리지 않는다. "
            "3000 ms 세 번째 사이클 시작에서 기준 에이징 1 대신 0 이라 감독관이 "
            "미증가를 기록한다. 5100 ms 재고장이 에이징을 0 으로 되돌려 기준과 "
            "같아지며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="aging_counter_early_delete",
        label="에이징 임계 2회에서 조기 삭제 → 확정 DTC 소실",
        family="aging",
        fault_start_ms=0,
        fault_end_ms=10000,
        expected_reasons=("aging_early_delete",),
        expected_affected=("AGING",),
        description=(
            "0~10000 ms 에이징 임계를 6 대신 2 로 적용한다. 4000 ms 네 번째 사이클 "
            "시작에서 에이징 2 를 채워 P0101 이 삭제되지만 기준은 아직 확정 DTC 를 "
            "유지하므로 감독관이 조기 삭제를 기록한다. 13000 ms 기준도 임계 6 에 "
            "닿아 DTC 를 삭제하며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="aging_reset_missing_on_refailure",
        label="재고장 뒤 에이징 미초기화 → 3 이 남은 채 계속",
        family="aging",
        fault_start_ms=5050,
        fault_end_ms=5150,
        expected_reasons=("aging_reset_missing",),
        expected_affected=("AGING",),
        description=(
            "5050~5150 ms 고장이 다시 나도 에이징 카운터를 0 으로 되돌리지 않는다. "
            "5100 ms 세 번째 P0101 고장 뒤 에이징이 3 으로 남아 감독관이 미초기화를 "
            "기록한다. 6100 ms 네 번째 고장이 정상 규칙으로 에이징을 0 으로 되돌려 "
            "복구된다."
        ),
    ),
    ScenarioSpec(
        key="clear_residual_data",
        label="0x14 소거 뒤 스냅샷·확장 데이터 잔존 → 잔여 오염",
        family="clear",
        fault_start_ms=19550,
        fault_end_ms=19700,
        expected_reasons=("clear_residual_data",),
        expected_affected=("CLEAR",),
        description=(
            "19550~19700 ms 0x14 소거가 상태·카운터는 비우지만 Freeze Frame 스냅샷과 "
            "확장 데이터 레코드를 지우지 않는다. 19600 ms 소거 직후 P0300 스냅샷·"
            "확장 데이터가 남아 감독관이 잔여 오염을 기록한다. 20600 ms 정상 소거가 "
            "레코드를 완전히 지우며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="power_cycle_nvm_loss",
        label="재기동 때 NVM 저장분 유실 → 확정 DTC·스냅샷 소실",
        family="nvm",
        fault_start_ms=18950,
        fault_end_ms=19100,
        expected_reasons=("power_cycle_nvm_loss",),
        expected_affected=("NVM",),
        description=(
            "18950~19100 ms 점화 켜짐(재기동)이 비휘발성 메모리에서 DTC 저장분을 "
            "복원하지 않는다. 19000 ms 재기동 직후 확정 P0300 과 스냅샷이 사라져 "
            "감독관이 NVM 유실을 기록하고 기준을 재기동 상태로 맞춘다. 20000 ms 다음 "
            "재기동에서 저장분이 정상 복원되며 복구된다."
        ),
    ),
    ScenarioSpec(
        key="nvm_erase_wear_unobservable",
        label="NVM 소거 4배 마모(예산 60 초과) → 탐지 없음(의도된 한계)",
        family="limitation",
        fault_start_ms=0,
        fault_end_ms=SIM_END_MS,
        expected_reasons=("nvm_wear_budget_exceeded",),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
        description=(
            "0~21000 ms NVM 커밋마다 소거를 4회 수행한다. 24회 커밋에 소거 96회로 "
            "합성 예산 60 을 넘지만 조회 응답·상태·스냅샷·에이징은 모두 정상 규칙과 "
            "같아 상태 불변식 감독관이 마모를 볼 수 없다(탐지 0/200)."
        ),
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIO_SPECS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIO_SPECS)

#: 시나리오 키 → 결함 스위치 집합.
SCENARIO_FAULTS: dict[str, frozenset[str]] = {
    "pending_to_confirmed_promotion_missing": frozenset({"no_promotion"}),
    "status_bitmask_filter_error": frozenset({"mask_ignore_confirmed"}),
    "status_byte_reported_wrong": frozenset({"status_reply_drop_confirmed"}),
    "snapshot_overwrite": frozenset({"snapshot_overwrite"}),
    "snapshot_missing": frozenset({"snapshot_not_stored"}),
    "snapshot_record_number_error": frozenset({"snapshot_record_wrong"}),
    "extdata_occurrence_counter_mismatch": frozenset(
        {"extdata_occurrence_frozen"}
    ),
    "extdata_aging_counter_stale": frozenset({"extdata_aging_zero"}),
    "aging_counter_not_incremented": frozenset({"aging_no_increment"}),
    "aging_counter_early_delete": frozenset({"aging_early_threshold"}),
    "aging_reset_missing_on_refailure": frozenset(
        {"aging_no_reset_on_fail"}
    ),
    "clear_residual_data": frozenset({"clear_keeps_snapshot"}),
    "power_cycle_nvm_loss": frozenset({"boot_drops_nvm"}),
    "nvm_erase_wear_unobservable": frozenset({"nvm_wear_amplified"}),
}


# ── 공통 도구 ────────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & MASK64


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return (
        base_seed * 2_000_003 + (900 + family_idx) * 97_409 + trial * 7_919
        + 0x5EED
    ) & MASK64


def _contexts(seed: int) -> tuple[Snapshot, ...]:
    """시드로 흔드는 8개 운전 문맥(주행거리·속도·냉각수·전압)."""
    rng = SplitMix64((seed ^ 0x0D7C0DE) & MASK64)
    base_odo = 10000 + rng.randrange(0, 4000)
    out: list[Snapshot] = []
    for idx in range(8):
        out.append(
            Snapshot(
                odometer_km=base_odo + idx * 137 + rng.randrange(0, 50),
                speed_kph=25 + idx * 11 + rng.randrange(0, 5),
                coolant_c=78 + idx * 3 + rng.randrange(0, 3),
                voltage_mv=12800 + idx * 97 + rng.randrange(0, 80),
            )
        )
    return tuple(out)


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
    half = (
        z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total) / denom
    )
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


# ── 타임라인 실행(시나리오·정상 공용) ────────────────────────────────────────


def _run_steps(
    steps: Sequence[ScriptStep],
    contexts: Sequence[Snapshot],
    fault_set: frozenset[str],
    f_start: int,
    f_end: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스크립트를 ECU·감독관 위에서 실행하고 관측 집계를 돌려준다."""
    ecu = DtcAgingEcu()
    monitor = DtcAgingMonitor()
    exchanges = 0
    positives = 0
    nrc_hist: dict[str, int] = {}
    trace: list[dict[str, Any]] = []

    for step in steps:
        t = step.t
        faults = (
            fault_set if (inject and f_start <= t < f_end) else EMPTY_FAULTS
        )
        if step.kind == "boot":
            ecu.ignition_on(step.cycle, faults)
            flags_before = len(monitor.fault_log)
            monitor.on_cycle_start(t, step.cycle, ecu.snapshot())
            if collect_trace:
                trace.append(
                    {"t": t, "kind": "boot", "detail": f"cycle_{step.cycle}"}
                )
                for detail in ecu.last_events:
                    trace.append(
                        {"t": t, "kind": "transition", "detail": detail}
                    )
                for when, kind in monitor.fault_log[flags_before:]:
                    trace.append(
                        {"t": when, "kind": "fault", "detail": kind}
                    )
        elif step.kind == "test":
            ctx = contexts[step.ctx] if step.ctx >= 0 else None
            ecu.apply_test_result(step.dtc, step.result, ctx, faults)
            flags_before = len(monitor.fault_log)
            monitor.on_test_result(
                t, step.dtc, step.result, ctx, ecu.snapshot()
            )
            if collect_trace:
                trace.append(
                    {
                        "t": t,
                        "kind": "test",
                        "detail": f"{step.result} {dtc_name(step.dtc)}",
                    }
                )
                for when, kind in monitor.fault_log[flags_before:]:
                    trace.append(
                        {"t": when, "kind": "fault", "detail": kind}
                    )
        elif step.kind in ("read", "clear"):
            raw = step.raw
            before = ecu.snapshot()
            response = ecu.handle(raw, faults)
            after = ecu.snapshot()
            ex = Exchange(
                t=t, request=raw, response=response, before=before,
                after=after,
            )
            exchanges += 1
            if response.positive:
                positives += 1
            elif response.nrc is not None:
                code = f"{response.nrc:02X}"
                nrc_hist[code] = nrc_hist.get(code, 0) + 1
            flags_before = len(monitor.fault_log)
            if step.kind == "clear":
                monitor.on_clear(t, ex)
            else:
                monitor.observe(ex)
            if collect_trace:
                trace.append(
                    {
                        "t": t,
                        "kind": "exchange",
                        "detail": (
                            f"{hex_bytes(raw)} -> {response.hex_text()}"
                        ),
                    }
                )
                if step.kind == "clear":
                    trace.append(
                        {"t": t, "kind": "transition", "detail": "clear_all"}
                    )
                for when, kind in monitor.fault_log[flags_before:]:
                    trace.append(
                        {"t": when, "kind": "fault", "detail": kind}
                    )
        elif step.kind == "off":
            ecu.ignition_off(faults)
        else:
            raise ValueError(f"unknown script step kind: {step.kind}")

    if collect_trace:
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

    seen_reasons = tuple(sorted(monitor.fault_times))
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
    if monitor.fault_log:
        if monitor.latched:
            recovered = False
            recovery_time: int | None = None
            recovery_latency: int | None = None
        elif (
            last_event_t is not None
            and monitor.latched_cleared_t is not None
        ):
            rt = max(
                last_event_t + ANOMALY_LATCH_MS,
                monitor.latched_cleared_t,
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

    final_state = [
        [view.dtc, view.status, view.occurrence, view.aging]
        for view in ecu.snapshot().records
    ]
    out: dict[str, Any] = {
        "seen_reasons": list(seen_reasons),
        "reason_times": dict(monitor.fault_times),
        "fault_counts": dict(sorted(monitor.fault_counts.items())),
        "event_count": len(monitor.fault_log),
        "first_event_time_ms": first_event_t,
        "last_event_time_ms": last_event_t,
        "recovered": recovered,
        "recovery_time_ms": recovery_time,
        "recovery_latency_ms": recovery_latency,
        "affected_domains": list(monitor.active_domains()),
        "checkpoints": monitor.checkpoints,
        "observed": monitor.observed,
        "exchanges": exchanges,
        "positives": positives,
        "nrc_hist": dict(sorted(nrc_hist.items())),
        "boots": ecu.boots,
        "clears": ecu.clears,
        "promotions": ecu.promotions,
        "ageouts": ecu.ageouts,
        "snapshot_captures": ecu.snapshot_captures,
        "failures": ecu.failures,
        "passes": ecu.passes,
        "nvm_commits": ecu.nvm_commits,
        "nvm_erases": ecu.nvm_erases,
        "final_state": final_state,
        "contexts_hex": [ctx.hex_text() for ctx in contexts],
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
    """1회 시뮬레이션 — 시나리오 스크립트를 고정 시드 문맥으로 실행한다."""
    key = spec.key if inject else None
    fault_set = SCENARIO_FAULTS[key] if key is not None else EMPTY_FAULTS
    raw = _run_steps(
        _main_steps(),
        _contexts(seed),
        fault_set,
        spec.fault_start_ms,
        spec.fault_end_ms,
        inject=inject,
        collect_trace=collect_trace,
    )
    if inject:
        detected = all(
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
            "extra_reasons": sorted(
                set(raw["seen_reasons"]) - set(spec.expected_reasons)
            ),
            "first_detection_latency_ms": (
                first_t - spec.fault_start_ms
                if first_t is not None
                else None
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
        "detected": raw["detected"],
        "reason_times": raw["reason_times"],
        "first_detection_latency_ms": raw["first_detection_latency_ms"],
        "detection_latency_ms": raw["detection_latency_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "affected_domains": raw["affected_domains"],
        "exchanges": raw["exchanges"],
        "promotions": raw["promotions"],
        "ageouts": raw["ageouts"],
        "clears": raw["clears"],
        "final_state": raw["final_state"],
        "contexts": raw["contexts_hex"],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode(
        "utf-8"
    )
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
        "final_state": raw["final_state"],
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
    for domain in DOMAIN_ORDER:
        if any(domain in r["affected_domains"] for r in results):
            domains_union.append(domain)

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
        "positives": _stats([r["positives"] for r in results]),
        "boots": _stats([r["boots"] for r in results]),
        "clears": _stats([r["clears"] for r in results]),
        "promotions": _stats([r["promotions"] for r in results]),
        "ageouts": _stats([r["ageouts"] for r in results]),
        "snapshot_captures": _stats([r["snapshot_captures"] for r in results]),
        "nvm_erases": _stats([r["nvm_erases"] for r in results]),
        "final_states": [
            list(v)
            for v in sorted({tuple(s) for r in results for s in r["final_state"]})
        ],
        "control_trials": len(controls),
        "control_false_alarms": sum(1 for c in controls if c["false_alarm"]),
    }


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _normal_steps(family: str) -> tuple[ScriptStep, ...]:
    if family == "normal_clear_and_rearm_cycle":
        return _clear_rearm_steps()
    if family == "normal_read_only_nrc_edges":
        return _read_only_steps()
    return _main_steps()


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    raw = _run_steps(
        _normal_steps(family),
        _contexts(seed),
        EMPTY_FAULTS,
        0,
        0,
        inject=False,
    )
    reasons = raw["seen_reasons"]
    return {
        "family": family,
        "false_alarm": bool(reasons) or bool(raw["fault_counts"]),
        "checkpoints": raw["checkpoints"],
        "exchanges": raw["exchanges"],
        "positives": raw["positives"],
        "nrc_hist": raw["nrc_hist"],
        "boots": raw["boots"],
        "clears": raw["clears"],
        "promotions": raw["promotions"],
        "ageouts": raw["ageouts"],
        "snapshot_captures": raw["snapshot_captures"],
        "failures": raw["failures"],
        "passes": raw["passes"],
        "nvm_commits": raw["nvm_commits"],
        "nvm_erases": raw["nvm_erases"],
        "final_state": raw["final_state"],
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
        "boots_total": sum(r["boots"] for r in runs),
        "clears_total": sum(r["clears"] for r in runs),
        "promotions_total": sum(r["promotions"] for r in runs),
        "ageouts_total": sum(r["ageouts"] for r in runs),
        "snapshot_captures_total": sum(
            r["snapshot_captures"] for r in runs
        ),
        "failures_total": sum(r["failures"] for r in runs),
        "passes_total": sum(r["passes"] for r in runs),
        "nvm_commits_total": sum(r["nvm_commits"] for r in runs),
        "nvm_erases_total": sum(r["nvm_erases"] for r in runs),
        "final_states": [
            [list(row) for row in state]
            for state in sorted(
                {tuple(tuple(row) for row in r["final_state"])
                 for r in runs}
            )
        ],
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
        "false_positive_rate_pct": (
            round(100.0 * false_alarms / trials, 4) if trials else 0.0
        ),
        "wilson95_upper_pct": wilson_upper_pct(false_alarms, trials),
        "exchanges_total": sum(r["exchanges"] for r in all_runs),
        "positives_total": sum(r["positives"] for r in all_runs),
        "boots_total": sum(r["boots"] for r in all_runs),
        "clears_total": sum(r["clears"] for r in all_runs),
        "promotions_total": sum(r["promotions"] for r in all_runs),
        "ageouts_total": sum(r["ageouts"] for r in all_runs),
        "snapshot_captures_total": sum(
            r["snapshot_captures"] for r in all_runs
        ),
        "failures_total": sum(r["failures"] for r in all_runs),
        "passes_total": sum(r["passes"] for r in all_runs),
        "nvm_erases_total": sum(r["nvm_erases"] for r in all_runs),
        "reasons": sorted(
            {r for run in all_runs for r in run["reasons"]}
        ),
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────

FIXED_CTX_A = Snapshot(12000, 62, 88, 14200)
FIXED_CTX_B = Snapshot(12050, 95, 101, 13100)
FIXED_CTX_C = Snapshot(12300, 40, 92, 13900)
FIXED_CTX_D = Snapshot(12310, 55, 90, 14100)


def _status_table() -> dict[str, int]:
    return {
        "new_fail_pending": status_byte_of(
            pending=True,
            confirmed=False,
            failed_this_cycle=True,
            completed_this_cycle=True,
            failed_since_clear=True,
        ),
        "pending_cycle_start": status_byte_of(
            pending=True,
            confirmed=False,
            failed_this_cycle=False,
            completed_this_cycle=False,
            failed_since_clear=True,
        ),
        "pending_passed": status_byte_of(
            pending=True,
            confirmed=False,
            failed_this_cycle=False,
            completed_this_cycle=True,
            failed_since_clear=True,
        ),
        "confirmed_fail": status_byte_of(
            pending=True,
            confirmed=True,
            failed_this_cycle=True,
            completed_this_cycle=True,
            failed_since_clear=True,
        ),
        "confirmed_cycle_start": status_byte_of(
            pending=True,
            confirmed=True,
            failed_this_cycle=False,
            completed_this_cycle=False,
            failed_since_clear=True,
        ),
        "confirmed_passed": status_byte_of(
            pending=True,
            confirmed=True,
            failed_this_cycle=False,
            completed_this_cycle=True,
            failed_since_clear=True,
        ),
    }


def _lifecycle_vector() -> dict[str, Any]:
    """고정 문맥 위의 정상 수명주기 단계별 상태 벡터."""
    ecu = DtcAgingEcu()
    ctxs = {
        0: FIXED_CTX_A,
        1: FIXED_CTX_B,
        2: FIXED_CTX_C,
        3: FIXED_CTX_D,
    }
    trace: list[dict[str, Any]] = []

    def capture(name: str) -> None:
        view = ecu.snapshot().view(DTC_P0101)
        if view is None:
            trace.append(
                {"step": name, "tuple": ["00", 0, 0, 0, ""]}
            )
            return
        snap_hex = (
            view.snapshot.hex_text() if view.snapshot is not None else ""
        )
        trace.append(
            {
                "step": name,
                "tuple": [
                    f"{view.status:02X}",
                    view.occurrence,
                    view.aging,
                    view.fdc,
                    snap_hex,
                ],
            }
        )

    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.apply_test_result(
        DTC_P0101, "fail", ctxs[0], EMPTY_FAULTS
    )
    capture("c0_fail_A")
    ecu.ignition_on(1, EMPTY_FAULTS)
    capture("c1_boot_pending")
    ecu.apply_test_result(
        DTC_P0101, "fail", ctxs[1], EMPTY_FAULTS
    )
    capture("c1_fail_B_promote")
    ecu.ignition_on(2, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    capture("c2_pass")
    ecu.ignition_on(3, EMPTY_FAULTS)
    capture("c3_boot_aging1")
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    ecu.ignition_on(4, EMPTY_FAULTS)
    capture("c4_boot_aging2")
    ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)
    ecu.ignition_on(5, EMPTY_FAULTS)
    capture("c5_boot_aging3")
    ecu.apply_test_result(
        DTC_P0101, "fail", ctxs[2], EMPTY_FAULTS
    )
    capture("c5_fail_C_reset")
    ecu.ignition_on(6, EMPTY_FAULTS)
    capture("c6_boot_after_fail")
    ecu.apply_test_result(
        DTC_P0101, "fail", ctxs[3], EMPTY_FAULTS
    )
    capture("c6_fail_D")

    aging_caps: dict[str, Any] = {}
    for cycle in range(7, 14):
        ecu.ignition_on(cycle, EMPTY_FAULTS)
        if cycle == 12:
            aging_caps["aging_5_kept"] = ecu.snapshot().view(DTC_P0101)
        capture(f"c{cycle}_boot")
        if cycle == 13:
            aging_caps["aging_6_deleted"] = ecu.snapshot().view(DTC_P0101)
            break
        ecu.apply_test_result(DTC_P0101, "pass", None, EMPTY_FAULTS)

    kept = aging_caps.get("aging_5_kept")
    deleted = aging_caps.get("aging_6_deleted")
    boundary = {
        "threshold": AGING_THRESHOLD,
        "aging_5_kept": (
            {
                "status": f"{kept.status:02X}",
                "aging": kept.aging,
                "occurrence": kept.occurrence,
            }
            if kept is not None
            else None
        ),
        "aging_6_deleted": deleted is None,
    }
    return {"trace": trace, "boundary": boundary}


def _response_table() -> list[dict[str, str]]:
    """확정 P0101 상태에서 요청-응답 고정 표."""
    ecu = DtcAgingEcu()
    ecu.ignition_on(0, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", FIXED_CTX_A, EMPTY_FAULTS)
    ecu.ignition_on(1, EMPTY_FAULTS)
    ecu.apply_test_result(DTC_P0101, "fail", FIXED_CTX_B, EMPTY_FAULTS)
    p = dtc_to_bytes(DTC_P0101)
    p300 = dtc_to_bytes(DTC_P0300)
    reads: tuple[tuple[str, bytes], ...] = (
        ("number_confirmed", bytes([0x19, 0x01, 0x08])),
        ("number_pending", bytes([0x19, 0x01, 0x04])),
        ("number_all", bytes([0x19, 0x01, 0xFF])),
        ("by_mask_confirmed", bytes([0x19, 0x02, 0x08])),
        ("by_mask_pending", bytes([0x19, 0x02, 0x04])),
        ("by_mask_all", bytes([0x19, 0x02, 0xFF])),
        ("snapshot_p0101", bytes([0x19, 0x04]) + p + bytes([0x01])),
        ("snapshot_all_records", bytes([0x19, 0x04]) + p + bytes([0xFF])),
        ("snapshot_record_2", bytes([0x19, 0x04]) + p + bytes([0x02])),
        ("snapshot_unknown_dtc", bytes([0x19, 0x04]) + p300 + bytes([0x01])),
        ("extdata_p0101", bytes([0x19, 0x06]) + p + bytes([0x01])),
        ("extdata_unknown_dtc", bytes([0x19, 0x06]) + p300 + bytes([0x01])),
        ("bad_subfunction", bytes([0x19, 0x07])),
        ("short_read", bytes([0x19, 0x04]) + p),
        ("short_number", bytes([0x19, 0x01])),
        ("unsupported_service", bytes([0x22, 0xF1, 0x90])),
        ("clear_wrong_group", _clear_request(0x123456)),
        ("clear_short", _clear_request(GROUP_ALL_DTCS, length=2)),
        ("clear_all", CLEAR_ALL_REQUEST),
        ("after_clear_by_mask", bytes([0x19, 0x02, 0xFF])),
        ("after_clear_snapshot", bytes([0x19, 0x04]) + p + bytes([0x01])),
    )
    out: list[dict[str, str]] = []
    for name, raw in reads:
        resp = ecu.handle(raw, EMPTY_FAULTS)
        out.append(
            {
                "step": name,
                "request": hex_bytes(raw),
                "response": resp.hex_text(),
            }
        )
    return out


def _fault_code_vectors() -> dict[str, str]:
    return {
        "pending_not_promoted_to_confirmed": fault_code_hex(
            "pending_not_promoted_to_confirmed"
        ),
        "status_bitmask_error": fault_code_hex("status_bitmask_error"),
        "status_byte_mismatch": fault_code_hex("status_byte_mismatch"),
        "snapshot_overwrite": fault_code_hex("snapshot_overwrite"),
        "snapshot_missing": fault_code_hex("snapshot_missing"),
        "snapshot_wrong_record": fault_code_hex("snapshot_wrong_record"),
        "occurrence_counter_mismatch": fault_code_hex(
            "occurrence_counter_mismatch"
        ),
        "extdata_aging_mismatch": fault_code_hex("extdata_aging_mismatch"),
        "aging_counter_not_incremented": fault_code_hex(
            "aging_counter_not_incremented"
        ),
        "aging_early_delete": fault_code_hex("aging_early_delete"),
        "aging_reset_missing": fault_code_hex("aging_reset_missing"),
        "clear_residual_data": fault_code_hex("clear_residual_data"),
        "power_cycle_nvm_loss": fault_code_hex("power_cycle_nvm_loss"),
    }


def build_vectors() -> dict[str, Any]:
    snapshot_codec = {
        "A_hex": FIXED_CTX_A.hex_text(),
        "B_hex": FIXED_CTX_B.hex_text(),
        "C_hex": FIXED_CTX_C.hex_text(),
        "A_roundtrip": list(FIXED_CTX_A.encode()),
        "decode_A": Snapshot.decode(FIXED_CTX_A.encode()).hex_text(),
    }
    lifecycle = _lifecycle_vector()
    response_table = _response_table()

    lo0, hi0 = wilson_interval_pct(0, 600)
    lo200, hi200 = wilson_interval_pct(0, 200)
    lof, hif = wilson_interval_pct(200, 200)
    lo180, hi180 = wilson_interval_pct(180, 200)
    lo_ctrl, hi_ctrl = wilson_interval_pct(0, 2800)

    wear_spec = SCENARIO_BY_KEY["nvm_erase_wear_unobservable"]
    wear_seed = _trial_seed(BASE_SEED, 13, 0)
    wear_raw = _simulate(wear_spec, wear_seed, inject=True)
    normal_raw = _simulate(wear_spec, wear_seed, inject=False)

    replay_spec = SCENARIO_BY_KEY["pending_to_confirmed_promotion_missing"]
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
        "snapshot_codec": snapshot_codec,
        "status_table": _status_table(),
        "lifecycle": lifecycle["trace"],
        "aging_boundary": lifecycle["boundary"],
        "response_table": response_table,
        "nrc": {
            "service_not_supported": NRC_SERVICE_NOT_SUPPORTED,
            "subfunction_not_supported": NRC_SUBFUNCTION_NOT_SUPPORTED,
            "incorrect_length": NRC_INCORRECT_LENGTH,
            "request_out_of_range": NRC_REQUEST_OUT_OF_RANGE,
            "labels": {
                f"{k:02X}": v for k, v in sorted(NRC_LABELS.items())
            },
        },
        "fault_codes": _fault_code_vectors(),
        "nvm_wear": {
            "normal_commits": normal_raw["nvm_commits"],
            "normal_erases": normal_raw["nvm_erases"],
            "wear_commits": wear_raw["nvm_commits"],
            "wear_erases": wear_raw["nvm_erases"],
            "endurance": NVM_ENDURANCE,
            "multiplier": WEAR_MULTIPLIER,
            "wear_exceeded": wear_raw["nvm_erases"] > NVM_ENDURANCE,
            "detected": wear_raw["detected"],
        },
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
        "detection_rate_pct": (
            round(100.0 * detected / target_trials, 4)
            if target_trials
            else 0.0
        ),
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
    for key in (
        "exchanges",
        "promotions",
        "ageouts",
        "snapshot_captures",
        "clears",
        "boots",
        "nvm_erases",
    ):
        totals[key] = sum(
            r[key] for k in scenarios for r in results_by_key[k]
        )
    totals["fault_events"] = sum(
        r["event_count"] for k in scenarios for r in results_by_key[k]
    )
    totals["limit_nvm_erases"] = sum(
        r["nvm_erases"] for k in limit_keys for r in results_by_key[k]
    )

    elapsed = round(time.perf_counter() - started, 3)
    thresholds = {
        "tick_ms": TICK_MS,
        "cycle_ms": CYCLE_MS,
        "cycle_count": CYCLE_COUNT,
        "sim_end_ms": SIM_END_MS,
        "aging_threshold": AGING_THRESHOLD,
        "early_delete_threshold": EARLY_DELETE_THRESHOLD,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "fdc_step": FDC_STEP,
        "fdc_max": FDC_MAX,
        "nvm_endurance": NVM_ENDURANCE,
        "wear_multiplier": WEAR_MULTIPLIER,
        "occurrence_max": OCCURRENCE_MAX,
        "snapshot_len": SNAPSHOT_LEN,
        "ext_data_len": EXT_DATA_LEN,
        "availability_mask": AVAILABILITY_MASK,
        "domain_count": len(DOMAIN_ORDER),
        "scenario_count": len(SCENARIO_SPECS),
        "dtc_count": len(DTC_ORDER),
        "dtcs": [f"{d:06X}" for d in DTC_ORDER],
        "nrc_codes": sorted(NRC_LABELS),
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
        description="차량 SW QA #16 UDS DTC 스냅샷·에이징 무결성 시뮬레이션"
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
