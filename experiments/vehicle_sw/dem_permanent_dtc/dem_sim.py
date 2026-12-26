"""차량 SW QA #21 — DEM 영구 DTC·에이징 주기 백업·리셋 내구성 결함 주입.

경로: 시나리오별 타임라인(승격 → 0x14 경계 → 워밍업 자격 → 커밋·리셋 내구성
→ CRC 복구 → 오래된 뱅크 → 승격 누락 → 보류 에이징 → 레코드 정합성 → 재발
→ 슬롯 포화 → 조회 목록 → 리셋 유실 → 중복 증가) → 기준 ECU 와 결함 ECU 를
같은 이벤트 스트림으로 나란히 돌리는 락스텝 비교 → 감독관(8개 도메인).

  · 정상 3갈래 × 200회 — 전체 수명주기 · 소거·리셋 경계 · 워밍업·백업·에이징
  · 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회
     1. clear_removes_permanent_dtc — 0x14 소거가 영구 DTC 삭제
     2. warmup_insufficient_clears_permanent — 미달 워밍업 사이클 계산
     3. warmup_counter_double_increment — 한 사이클에 에이징 2회 증가
     4. nvm_commit_lost_on_reset — 커밋 전 리셋으로 에이징 유실
     5. backup_crc_recovery_failed — 손상 뱅크 CRC 무시
     6. aging_backup_stale_restored — 부팅 때 가장 오래된 뱅크 선택
     7. confirmed_permanent_promotion_missing — 확정→영구 승격 누락
     8. pending_early_aging — 보류 DTC 조기 에이징
     9. snapshot_status_bit_mismatch — 레코드 응답 상태 비트 불일치
    10. aging_not_reset_on_recurrence — 재발 때 에이징 미초기화
    11. permanent_slot_eviction — 슬롯 포화 시 최고참 영구 DTC 퇴거
    12. permanent_lost_after_reset — 영구 비트 NVM 미커밋으로 리셋 유실
    13. permanent_read_list_missing — 0x19 0x15 목록 첫 항목 누락
    14. nvm_write_wear_unobservable — NVM 쓰기 마모 4배(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·DEM·NVM 플래시·상용 진단기가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/dem_permanent_dtc/dem_sim.py \\
        --json reports/vehicle-sw-dem21/run.json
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

from experiments.vehicle_sw.dem_permanent_dtc.dem_model import (
    AGING_THRESHOLD,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    DTC_DEFS,
    DTC_ORDER,
    DTC_P0101,
    DTC_P0171,
    DTC_P0300,
    DTC_P0420,
    DTC_P0562,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_REASONS,
    NVM_WEAR_MULTIPLIER,
    NVM_WRITE_BUDGET,
    PERM_SLOTS,
    REQ_GAP_MS,
    SESSION_NAMES,
    SID_NAMES,
    STATUS_AVAILABILITY_MASK,
    STATUS_BIT_NAMES,
    STATUS_CONFIRMED,
    STATUS_PERMANENT,
    SUB_NAMES,
    UNCLASSIFIED_REASON,
    WARMUP_MIN_DISTANCE_M,
    WARMUP_MIN_RISE_C,
    WARMUP_MIN_RUNTIME_MS,
    ControlMonitor,
    DemEcu,
    Event,
    SplitMix64,
    WarmStats,
    bank_crc,
    crc16,
    dtc_bytes,
    dtc_name,
    fault_code_hex,
    req_clear,
    req_read_count,
    req_read_did,
    req_read_ext,
    req_read_mask,
    req_read_permanent,
    req_read_severity,
    req_read_snapshot,
    req_read_supported,
    req_reset,
    req_session,
    req_tester_present,
    request_ctx,
    seed_for,
    snapshot_for,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #21: DEM 영구 DTC·에이징 백업·리셋 내구성"
EXPERIMENT = "vehicle_sw/dem_permanent_dtc"


# ── 시나리오 정의 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 1종 — 결함 스위치 · 기대 사유 · 창 마커."""

    key: str
    family: str
    label: str
    switch: str
    expected_reasons: tuple[str, ...]
    expected_domains: tuple[str, ...]
    first_mark: str
    last_mark: str
    limitation: bool = False


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "clear_removes_permanent_dtc",
        "clear",
        "0x14 소거가 영구 DTC 삭제",
        "clear_clears_permanent",
        ("clear_removes_permanent_dtc",),
        ("CLEAR",),
        "clear_req",
        "clear_req",
    ),
    ScenarioSpec(
        "warmup_insufficient_clears_permanent",
        "warmup",
        "워밍업 조건 미달 사이클을 에이징으로 계산",
        "warmup_ignores_qualification",
        ("warmup_insufficient_clears_permanent",),
        ("CYCLE",),
        "warmup_ng_first",
        "warmup_ng_last",
    ),
    ScenarioSpec(
        "warmup_counter_double_increment",
        "warmup",
        "한 워밍업 사이클에 에이징 2회 증가",
        "warm_double_increment",
        ("warmup_counter_double_increment",),
        ("CYCLE",),
        "double_warm_first",
        "double_warm_last",
    ),
    ScenarioSpec(
        "nvm_commit_lost_on_reset",
        "nvm",
        "NVM 커밋 전 리셋으로 에이징 유실",
        "deferred_commit_no_nvm",
        ("nvm_commit_lost_on_reset",),
        ("NVM",),
        "commit_warm",
        "commit_reset",
    ),
    ScenarioSpec(
        "backup_crc_recovery_failed",
        "nvm",
        "CRC 손상 뱅크를 걸러내지 못함",
        "boot_ignores_crc",
        ("backup_crc_recovery_failed",),
        ("NVM",),
        "crc_reset",
        "crc_reset",
    ),
    ScenarioSpec(
        "aging_backup_stale_restored",
        "nvm",
        "부팅 때 가장 오래된 뱅크 선택",
        "boot_picks_oldest_bank",
        ("aging_backup_stale_restored",),
        ("NVM",),
        "stale_reset",
        "stale_reset",
    ),
    ScenarioSpec(
        "confirmed_permanent_promotion_missing",
        "promotion",
        "확정 DTC 의 영구 승격 누락",
        "promotion_skipped",
        ("confirmed_permanent_promotion_missing",),
        ("PROMOTION",),
        "promote_off",
        "promote_off",
    ),
    ScenarioSpec(
        "pending_early_aging",
        "aging",
        "보류 DTC 의 조기 에이징 시작",
        "pending_aging",
        ("pending_early_aging",),
        ("AGING",),
        "pending_warm_first",
        "pending_warm_last",
    ),
    ScenarioSpec(
        "snapshot_status_bit_mismatch",
        "record",
        "스냅샷·확장 데이터 상태 바이트에서 영구 비트 누락",
        "ext_status_drops_permanent",
        ("snapshot_status_bit_mismatch",),
        ("RECORD",),
        "ext_read_first",
        "ext_read_last",
    ),
    ScenarioSpec(
        "aging_not_reset_on_recurrence",
        "aging",
        "재발 때 에이징 카운터 미초기화",
        "fail_keeps_aging",
        ("aging_not_reset_on_recurrence",),
        ("AGING",),
        "recur_fail",
        "recur_fail",
    ),
    ScenarioSpec(
        "permanent_slot_eviction",
        "slot",
        "영구 슬롯 포화 시 가장 오래된 DTC 퇴거",
        "slot_evict_oldest",
        ("permanent_slot_eviction",),
        ("SLOT",),
        "slot_promote_off",
        "slot_promote_off",
    ),
    ScenarioSpec(
        "permanent_lost_after_reset",
        "nvm",
        "영구 비트를 NVM 에 커밋하지 않음",
        "reset_drops_permanent",
        ("permanent_lost_after_reset",),
        ("NVM",),
        "reset_promote_off",
        "reset_reset",
    ),
    ScenarioSpec(
        "permanent_read_list_missing",
        "read",
        "0x19 0x15 영구 목록에서 첫 항목 누락",
        "perm_list_omits_first",
        ("permanent_read_list_missing",),
        ("READ",),
        "perm_list_read",
        "perm_list_read",
    ),
    ScenarioSpec(
        "nvm_write_wear_unobservable",
        "nvm",
        "NVM 쓰기 마모 4배(관측 불가 한계)",
        "nvm_wear_x4",
        (),
        (),
        "",
        "",
        limitation=True,
    ),
)

SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIOS)
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

ALL_PHASES: tuple[str, ...] = (
    "nominal_promotion",
    "clear_boundary",
    "warmup_qualification",
    "reset_commit_durability",
    "backup_crc_recovery",
    "stale_backup",
    "promotion_missing",
    "pending_early_aging",
    "snapshot_status_mismatch",
    "recurrence",
    "slot_eviction",
    "read_list_missing",
    "reset_durability",
    "warm_counter_double",
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_lifecycle",
    "normal_clear_reset_boundary",
    "normal_warmup_backup_aging",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_lifecycle": "전체 수명주기(14구간)",
    "normal_clear_reset_boundary": "승격·소거·리셋 경계(2구간)",
    "normal_warmup_backup_aging": "워밍업·백업·에이징(6구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_lifecycle": ALL_PHASES,
    "normal_clear_reset_boundary": (
        "nominal_promotion",
        "clear_boundary",
    ),
    "normal_warmup_backup_aging": (
        "warmup_qualification",
        "reset_commit_durability",
        "backup_crc_recovery",
        "stale_backup",
        "recurrence",
        "warm_counter_double",
    ),
}


# ── 스케줄 자료형 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """스케줄 1스텝 — 시각 · 구간 · 이벤트."""

    t: int
    phase: str
    kind: str
    name: str
    dtc: int | None = None
    result: str | None = None
    warm: WarmStats | None = None
    data: bytes = b""

    def to_event(self) -> Event:
        return Event(
            t=self.t,
            kind=self.kind,
            name=self.name,
            dtc=self.dtc,
            result=self.result,
            warm=self.warm,
            data=self.data,
        )


@dataclass(frozen=True)
class Schedule:
    """고정 타임라인 — 스텝 · 마커 · 구간 경계."""

    steps: tuple[Step, ...]
    marks: dict[str, int]
    phases: dict[str, tuple[int, int]]
    end_ms: int


class _Builder:
    """80 ms 간격 스텝 기록기 — 구간 · 마커 · 사이클 계수."""

    def __init__(self, seed: int) -> None:
        self.rng = SplitMix64(seed ^ 0x5EED)
        self.t = -REQ_GAP_MS
        self.steps: list[Step] = []
        self.marks: dict[str, int] = {}
        self.phases: dict[str, tuple[int, int]] = {}
        self.phase = ""
        self.phase_start = 0
        self.cycle = 0

    def begin(self, name: str) -> None:
        self.phase = name
        self.phase_start = self.t + REQ_GAP_MS

    def end(self) -> None:
        self.phases[self.phase] = (self.phase_start, self.t + REQ_GAP_MS)

    def _push(
        self,
        kind: str,
        name: str,
        *,
        dtc: int | None = None,
        result: str | None = None,
        warm: WarmStats | None = None,
        data: bytes = b"",
    ) -> int:
        self.t += REQ_GAP_MS
        self.steps.append(
            Step(
                t=self.t,
                phase=self.phase,
                kind=kind,
                name=name,
                dtc=dtc,
                result=result,
                warm=warm,
                data=data,
            )
        )
        return self.t

    def mark(self, key: str) -> int:
        self.marks[key] = self.t
        return self.t

    def req(self, name: str, data: bytes) -> int:
        return self._push("request", name, data=data)

    def power_on(self) -> int:
        self.cycle += 1
        return self._push("power_on", f"power_on_c{self.cycle}")

    def power_off(self) -> int:
        return self._push("power_off", f"power_off_c{self.cycle}")

    def monitor(self, dtc: int, result: str) -> int:
        return self._push(
            "monitor",
            f"mon_{result}_{dtc_name(dtc)}",
            dtc=dtc,
            result=result,
        )

    def warm(self, stats: WarmStats) -> int:
        return self._push("warm", stats.label(), warm=stats)

    def corrupt(self, dtc: int) -> int:
        return self._push("nvm_corrupt", f"corrupt_{dtc_name(dtc)}", dtc=dtc)


def _warm_qualified(b: _Builder) -> WarmStats:
    rng = b.rng
    return WarmStats(
        cycle=b.cycle,
        coolant_start_c=20 + rng.randrange(0, 8),
        coolant_rise_c=WARMUP_MIN_RISE_C + rng.randrange(0, 5),
        runtime_ms=WARMUP_MIN_RUNTIME_MS + rng.randrange(0, 400),
        distance_m=WARMUP_MIN_DISTANCE_M + rng.randrange(0, 500),
    )


def _warm_unqualified(b: _Builder, which: int) -> WarmStats:
    """미달 워밍업 — 0: 상승만 미달 · 1: 가동만 미달 · 2: 셋 다 미달."""
    rng = b.rng
    if which == 0:
        rise = 12 + rng.randrange(0, 8)
        runtime = 2100 + rng.randrange(0, 300)
        dist = 1000 + rng.randrange(0, 300)
    elif which == 1:
        rise = 24 + rng.randrange(0, 4)
        runtime = 900 + rng.randrange(0, 400)
        dist = 1000 + rng.randrange(0, 250)
    else:
        rise = 15 + rng.randrange(0, 4)
        runtime = 1000 + rng.randrange(0, 400)
        dist = 400 + rng.randrange(0, 300)
    return WarmStats(
        cycle=b.cycle,
        coolant_start_c=20 + rng.randrange(0, 8),
        coolant_rise_c=rise,
        runtime_ms=runtime,
        distance_m=dist,
    )


def build_schedule(seed: int) -> Schedule:
    """고정 타임라인 — 14구간 · 236스텝."""
    b = _Builder(seed)

    # ── 1. nominal_promotion ────────────────────────────────────────────
    b.begin("nominal_promotion")
    b.power_on()
    b.req("read_supported", req_read_supported())
    b.monitor(DTC_P0101, "fail")
    b.req("read_severity_p0101", req_read_severity(DTC_P0101))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.monitor(DTC_P0101, "pass")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "fail")
    b.req("read_supported", req_read_supported())
    b.req("read_snapshot_p0101", req_read_snapshot(DTC_P0101))
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_severity_p0101", req_read_severity(DTC_P0101))
    b.req("clear", req_clear())
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.req("read_snapshot_p0101", req_read_snapshot(DTC_P0101))
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_unqualified(b, 0))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.power_off()
    b.end()

    # ── 2. clear_boundary ───────────────────────────────────────────────
    b.begin("clear_boundary")
    b.power_on()
    b.monitor(DTC_P0101, "fail")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "fail")
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("clear", req_clear())
    b.mark("clear_req")
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.req("read_by_mask", req_read_mask(0x08))
    b.req("ecu_reset", req_reset())
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.end()

    # ── 3. warmup_qualification ─────────────────────────────────────────
    b.begin("warmup_qualification")
    b.power_on()
    b.monitor(DTC_P0300, "fail")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "fail")
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_unqualified(b, 0))
    b.mark("warmup_ng_first")
    b.req("read_ext_p0300", req_read_ext(DTC_P0300))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_unqualified(b, 1))
    b.req("read_ext_p0300", req_read_ext(DTC_P0300))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_unqualified(b, 2))
    b.mark("warmup_ng_last")
    b.req("read_ext_p0300", req_read_ext(DTC_P0300))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0300", req_read_ext(DTC_P0300))
    b.power_off()
    b.end()

    # ── 4. reset_commit_durability ──────────────────────────────────────
    b.begin("reset_commit_durability")
    b.power_on()
    b.monitor(DTC_P0420, "fail")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0420, "fail")
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.monitor(DTC_P0420, "pass")
    b.warm(_warm_qualified(b))
    b.mark("commit_warm")
    b.req("read_ext_p0420", req_read_ext(DTC_P0420))
    b.req("ecu_reset", req_reset())
    b.mark("commit_reset")
    b.power_on()
    b.req("read_ext_p0420", req_read_ext(DTC_P0420))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0420, "pass")
    b.req("read_ext_p0420", req_read_ext(DTC_P0420))
    b.power_off()
    b.end()

    # ── 5. backup_crc_recovery ──────────────────────────────────────────
    b.begin("backup_crc_recovery")
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.corrupt(DTC_P0101)
    b.req("ecu_reset", req_reset())
    b.mark("crc_reset")
    b.power_on()
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.req("read_permanent", req_read_permanent())
    b.power_off()
    b.power_on()
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.end()

    # ── 6. stale_backup ─────────────────────────────────────────────────
    b.begin("stale_backup")
    b.power_on()
    b.monitor(DTC_P0420, "pass")
    b.warm(_warm_qualified(b))
    b.req("ecu_reset", req_reset())
    b.mark("stale_reset")
    b.power_on()
    b.req("read_ext_p0420", req_read_ext(DTC_P0420))
    b.power_off()
    b.power_on()
    b.req("read_ext_p0420", req_read_ext(DTC_P0420))
    b.power_off()
    b.end()

    # ── 7. promotion_missing ────────────────────────────────────────────
    b.begin("promotion_missing")
    b.power_on()
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_qualified(b))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "pass")
    b.warm(_warm_qualified(b))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0171, "fail")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0171, "fail")
    b.power_off()
    b.mark("promote_off")
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_ext_p0171", req_read_ext(DTC_P0171))
    b.power_off()
    b.end()

    # ── 8. pending_early_aging ──────────────────────────────────────────
    b.begin("pending_early_aging")
    b.power_on()
    b.monitor(DTC_P0562, "fail")
    b.monitor(DTC_P0562, "pass")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0562, "pass")
    b.warm(_warm_qualified(b))
    b.mark("pending_warm_first")
    b.req("read_ext_p0562", req_read_ext(DTC_P0562))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0562, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0562", req_read_ext(DTC_P0562))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0562, "pass")
    b.warm(_warm_qualified(b))
    b.mark("pending_warm_last")
    b.req("read_ext_p0562", req_read_ext(DTC_P0562))
    b.req("read_permanent", req_read_permanent())
    b.power_off()
    b.power_on()
    b.req("read_ext_p0562", req_read_ext(DTC_P0562))
    b.power_off()
    b.end()

    # ── 9. snapshot_status_mismatch ─────────────────────────────────────
    b.begin("snapshot_status_mismatch")
    b.power_on()
    b.monitor(DTC_P0171, "pass")
    b.req("read_ext_p0171", req_read_ext(DTC_P0171))
    b.mark("ext_read_first")
    b.req("read_snapshot_p0171", req_read_snapshot(DTC_P0171))
    b.mark("ext_read_last")
    b.req("read_severity_p0171", req_read_severity(DTC_P0171))
    b.req("read_permanent", req_read_permanent())
    b.power_off()
    b.end()

    # ── 10. recurrence ──────────────────────────────────────────────────
    b.begin("recurrence")
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.monitor(DTC_P0101, "fail")
    b.mark("recur_fail")
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.req("read_severity_p0101", req_read_severity(DTC_P0101))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.end()

    # ── 11. slot_eviction ───────────────────────────────────────────────
    b.begin("slot_eviction")
    b.power_on()
    b.monitor(DTC_P0300, "fail")
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0300, "fail")
    b.power_off()
    b.mark("slot_promote_off")
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.power_off()
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.power_off()
    b.end()

    # ── 12. read_list_missing ───────────────────────────────────────────
    b.begin("read_list_missing")
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.mark("perm_list_read")
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.power_off()
    b.end()

    # ── 13. reset_durability ────────────────────────────────────────────
    b.begin("reset_durability")
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0101, "pass")
    b.warm(_warm_qualified(b))
    b.req("read_ext_p0101", req_read_ext(DTC_P0101))
    b.power_off()
    b.mark("reset_promote_off")
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_supported", req_read_supported())
    b.req("ecu_reset", req_reset())
    b.mark("reset_reset")
    b.power_on()
    b.req("read_permanent", req_read_permanent())
    b.req("read_ext_p0300", req_read_ext(DTC_P0300))
    b.power_off()
    b.end()

    # ── 14. warm_counter_double ─────────────────────────────────────────
    b.begin("warm_counter_double")
    b.power_on()
    b.monitor(DTC_P0171, "pass")
    b.warm(_warm_qualified(b))
    b.mark("double_warm_first")
    b.req("read_ext_p0171", req_read_ext(DTC_P0171))
    b.power_off()
    b.power_on()
    b.monitor(DTC_P0171, "pass")
    b.warm(_warm_qualified(b))
    b.mark("double_warm_last")
    b.req("read_ext_p0171", req_read_ext(DTC_P0171))
    b.req("read_permanent", req_read_permanent())
    b.power_off()
    b.power_on()
    b.req("read_ext_p0171", req_read_ext(DTC_P0171))
    b.power_off()
    b.end()

    return Schedule(
        steps=tuple(b.steps),
        marks=dict(b.marks),
        phases=dict(b.phases),
        end_ms=b.t + REQ_GAP_MS,
    )


_BASE_SCHEDULE = build_schedule(BASE_SEED)


def fault_window(spec: ScenarioSpec, sched: Schedule) -> tuple[int, int]:
    """시나리오 결함 창(ms) — 첫 결함 스텝 80 ms 전부터 마지막 스텝 뒤까지."""
    if spec.limitation or not spec.first_mark:
        return 0, sched.end_ms + 1
    start = sched.marks[spec.first_mark] - REQ_GAP_MS
    end = sched.marks[spec.last_mark] + 10
    return start, end


# ── 통계 유틸 ────────────────────────────────────────────────────────────────


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denom
    )
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def wilson_upper_pct(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _stats(values: Sequence[float | None]) -> dict[str, float] | None:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return None
    return {
        "min": min(clean),
        "median": median(clean),
        "max": max(clean),
    }


def _traceable(name: str) -> bool:
    return (
        name.startswith("read_")
        or name in ("clear", "ecu_reset", "corrupt")
        or name.startswith("power_")
        or name.startswith("warm(")
        or name.startswith("mon_fail")
    )


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _run_timeline(
    seed: int,
    faults: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스케줄 1회 — 기준 ECU·결함 ECU 락스텝 비교 · 감독관."""
    sched = _BASE_SCHEDULE if seed == BASE_SEED else build_schedule(seed)
    ref = DemEcu(seed)
    flt = DemEcu(seed)
    mon = ControlMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)

    def emit(t: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t, "kind": kind, "detail": detail})

    exchanges = 0
    read_requests = 0
    read_hist: dict[str, int] = {}
    positives = 0
    negatives = 0
    nrc_hist: dict[int, int] = {}
    ctx_hist: dict[str, int] = {}
    last_phase = ""
    phase_seen: set[str] = set()

    for step in sched.steps:
        if step.phase not in phase_set:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            emit(step.t, "phase", step.phase)
            phase_seen.add(step.phase)
        active = has_faults and f_start <= step.t < f_end
        is_reset = step.kind == "request" and step.data[:1] == b"\x11"
        if not active and (step.kind == "power_on" or is_reset):
            flt.copy_from(ref)
        flt.faults = faults if active else EMPTY_FAULTS
        perm_before = tuple(ref.perm_order)
        ev = step.to_event()
        ref_resp = ref.handle(ev) or b""
        flt_resp = flt.handle(ev) or b""
        ctx = (
            request_ctx(step.data)
            if step.kind == "request"
            else (
                "fail"
                if step.kind == "monitor" and step.result == "fail"
                else (
                    "pass"
                    if step.kind == "monitor"
                    else (
                        "warm"
                        if step.kind == "warm"
                        else (
                            "corrupt"
                            if step.kind == "nvm_corrupt"
                            else step.kind
                        )
                    )
                )
            )
        )
        if ctx == "power_off" and (
            tuple(ref.perm_order) != perm_before
            or any(
                (rec.status & STATUS_CONFIRMED)
                and not (rec.status & STATUS_PERMANENT)
                for rec in ref.records.values()
            )
        ):
            ctx = "promote"
        mon.note(
            ctx,
            warm_qualified=(
                step.warm.qualified
                if step.kind == "warm" and step.warm is not None
                else None
            ),
        )
        converged = ref.view().state_key() == flt.view().state_key()
        log_before = len(mon.fault_log)
        mon.checkpoint(
            step.t,
            ctx,
            ref=ref.view(),
            flt=flt.view(),
            ref_resp=ref_resp,
            flt_resp=flt_resp,
            converged=converged,
        )
        for when, kind in mon.fault_log[log_before:]:
            emit(when, "fault", kind)

        if step.kind == "request":
            exchanges += 1
            ctx_hist[ctx] = ctx_hist.get(ctx, 0) + 1
            if ctx.startswith("read_"):
                read_requests += 1
                read_hist[ctx] = read_hist.get(ctx, 0) + 1
            if ref_resp[:1] == b"\x7f":
                negatives += 1
                nrc = ref_resp[2] if len(ref_resp) > 2 else 0
                nrc_hist[nrc] = nrc_hist.get(nrc, 0) + 1
            elif ref_resp:
                positives += 1
            if collect_trace and _traceable(step.name):
                mark = "NEG" if ref_resp[:1] == b"\x7f" else "POS"
                emit(
                    step.t,
                    "req",
                    f"{step.name} {step.data.hex().upper()} -> "
                    f"{ref_resp.hex().upper()} [{mark}]",
                )

    if collect_trace:
        kind_order = {"phase": 0, "req": 1, "fault": 2}
        trace.sort(
            key=lambda ev: (
                int(ev["t"]),
                kind_order.get(str(ev["kind"]), 9),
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
            rt = max(last_event_t + ANOMALY_LATCH_MS, mon.latched_cleared_t)
            recovered = rt < sched.end_ms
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
        repr((ref.view().state_key(), flt.view().state_key())).encode(
            "utf-8"
        )
    ).hexdigest()[:16]

    return {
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
        "read_requests": read_requests,
        "read_hist": dict(sorted(read_hist.items())),
        "ctx_hist": dict(sorted(ctx_hist.items())),
        "positive_responses": positives,
        "negative_responses": negatives,
        "nrc_hist": {str(k): v for k, v in sorted(nrc_hist.items())},
        "heals_ref": ref.heals,
        "promotions_ref": ref.promotions,
        "deferred_promotions_ref": ref.deferred_promotions,
        "resets_ref": ref.resets,
        "clears_ref": ref.clears,
        "commits_ref": ref.commits,
        "commits_flt": flt.commits,
        "wear_ref": ref.wear,
        "wear_flt": flt.wear,
        "wear_over_budget_flt": flt.wear > NVM_WRITE_BUDGET,
        "wear_over_budget_ref": ref.wear > NVM_WRITE_BUDGET,
        "evictions_flt": flt.evictions,
        "state_converged_end": (
            ref.view().state_key() == flt.view().state_key()
        ),
        "state_digest_end": state_digest,
        "phases_run": sorted(phase_seen),
        "end_ms": sched.end_ms,
        "trace": trace,
    }


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(base_seed: int, family_idx: int, trial: int) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """시나리오 1회 — 주입이면 결함 창에서 스위치를 켠다."""
    sched = _BASE_SCHEDULE
    w_start, w_end = fault_window(spec, sched)
    faults = frozenset({spec.switch}) if inject else EMPTY_FAULTS
    raw = _run_timeline(
        seed,
        faults=faults,
        f_start=w_start,
        f_end=w_end,
        collect_trace=collect_trace,
    )
    raw["seed"] = seed
    raw["fault_start_ms"] = w_start
    raw["fault_end_ms"] = w_end
    return raw


def run_trial(
    spec: ScenarioSpec, seed: int, trial: int
) -> dict[str, Any]:
    raw = _simulate(spec, seed, inject=True)
    raw["trial"] = trial
    return raw


def run_control(
    spec: ScenarioSpec, seed: int, trial: int
) -> dict[str, Any]:
    raw = _simulate(spec, seed, inject=False)
    raw["trial"] = trial
    return raw


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[dict[str, Any]],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    expected = set(spec.expected_reasons)
    detected = sum(
        1 for r in results if bool(r["seen_reasons"]) and not spec.limitation
    )
    if spec.limitation:
        detected = sum(1 for r in results if bool(r["seen_reasons"]))
    isolated = sum(
        1 for r in results if set(r["seen_reasons"]) <= expected
    )
    recovered = sum(1 for r in results if r["recovered"])
    control_false_alarms = sum(
        1 for c in controls if c["seen_reasons"]
    )

    def _tot(key: str) -> int:
        return int(sum(r[key] for r in results))

    def _lat(key: str) -> dict[str, float] | None:
        return _stats([r[key] for r in results])

    detection_latency = _stats(
        [
            (
                r["first_event_time_ms"] - r["fault_start_ms"]
                if r["first_event_time_ms"] is not None
                else None
            )
            for r in results
        ]
    )

    return {
        "key": spec.key,
        "label": spec.label,
        "family": spec.family,
        "switch": spec.switch,
        "limitation": spec.limitation,
        "expected_reasons": list(spec.expected_reasons),
        "expected_domains": list(spec.expected_domains),
        "fault_start_ms": results[0]["fault_start_ms"],
        "fault_end_ms": results[0]["fault_end_ms"],
        "trials": trials,
        "detected": detected,
        "isolated": isolated,
        "recovered": recovered,
        "control_trials": len(controls),
        "control_false_alarms": control_false_alarms,
        "affected_domains": results[0]["affected_domains"],
        "extra_reasons": sorted(
            set(results[0]["seen_reasons"]) - expected
        ),
        "reason_hist": results[0]["fault_counts"],
        "event_count": results[0]["event_count"],
        "fault_counts_total": _tot("event_count"),
        "first_detection_time_ms": results[0]["first_event_time_ms"],
        "last_event_time_ms": results[0]["last_event_time_ms"],
        "detection_latency_ms": detection_latency,
        "recovery_latency_ms": _lat("recovery_latency_ms"),
        "recovery_time_ms": _lat("recovery_time_ms"),
        "blast_radius": len(results[0]["affected_domains"]),
        "exchanges": _tot("exchanges"),
        "read_requests": _tot("read_requests"),
        "read_hist": results[0]["read_hist"],
        "positive_responses": _tot("positive_responses"),
        "negative_responses": _tot("negative_responses"),
        "nrc_hist": results[0]["nrc_hist"],
        "checkpoints": results[0]["checkpoints"],
        "heals_ref": _tot("heals_ref"),
        "promotions_ref": _tot("promotions_ref"),
        "commits_ref": _tot("commits_ref"),
        "wear_ref": _tot("wear_ref"),
        "wear_flt": _tot("wear_flt"),
        "wear_over_budget_ref": sum(
            1 for r in results if r["wear_over_budget_ref"]
        ),
        "wear_over_budget_flt": sum(
            1 for r in results if r["wear_over_budget_flt"]
        ),
        "evictions_flt": _tot("evictions_flt"),
        "state_converged_end": all(
            r["state_converged_end"] for r in results
        ),
        "state_digest_end": results[0]["state_digest_end"],
    }


def _simulate_normal(family: str, seed: int) -> dict[str, Any]:
    raw = _run_timeline(
        seed, phases=NORMAL_PHASES[family]
    )
    false_alarm = bool(raw["seen_reasons"]) or bool(raw["event_count"])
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
    read_total: dict[str, int] = {}
    for r in results:
        for code, count in r["nrc_hist"].items():
            nrc_total[code] = nrc_total.get(code, 0) + count
        for ctx, count in r["read_hist"].items():
            read_total[ctx] = read_total.get(ctx, 0) + count

    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "exchanges_total": _tot("exchanges"),
        "read_requests_total": _tot("read_requests"),
        "positive_responses_total": _tot("positive_responses"),
        "negative_responses_total": _tot("negative_responses"),
        "heals_total": _tot("heals_ref"),
        "promotions_total": _tot("promotions_ref"),
        "deferred_promotions_total": _tot("deferred_promotions_ref"),
        "resets_total": _tot("resets_ref"),
        "clears_total": _tot("clears_ref"),
        "commits_total": _tot("commits_ref"),
        "wear_total": _tot("wear_ref"),
        "exchanges_per_trial": _per_trial("exchanges"),
        "checkpoints_per_trial": _per_trial("checkpoints"),
        "event_count_total": _tot("event_count"),
        "nrc_hist_total": dict(sorted(nrc_total.items())),
        "read_hist_total": dict(sorted(read_total.items())),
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
        "read_requests_total": 0,
        "positive_responses_total": 0,
        "negative_responses_total": 0,
        "heals_total": 0,
        "promotions_total": 0,
        "deferred_promotions_total": 0,
        "resets_total": 0,
        "clears_total": 0,
        "commits_total": 0,
        "wear_total": 0,
        "event_count_total": 0,
    }
    nrc_total: dict[str, int] = {}
    read_total: dict[str, int] = {}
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
        for ctx, count in summary["read_hist_total"].items():
            read_total[ctx] = read_total.get(ctx, 0) + count
    lo, hi = wilson_interval_pct(totals["false_alarms"], totals["trials"])
    totals["false_positive_rate_pct"] = (
        round(100.0 * totals["false_alarms"] / totals["trials"], 4)
        if totals["trials"]
        else 0.0
    )
    totals["wilson95_lower_pct"] = lo
    totals["wilson95_upper_pct"] = hi
    totals["nrc_hist_total"] = dict(sorted(nrc_total.items()))
    totals["read_hist_total"] = dict(sorted(read_total.items()))
    return {"families": families, **totals}


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vectors() -> dict[str, Any]:
    return {
        "services": sorted(SID_NAMES),
        "service_names": {str(k): v for k, v in sorted(SID_NAMES.items())},
        "read_subfunctions": sorted(SUB_NAMES),
        "read_subfunction_names": {
            str(k): v for k, v in sorted(SUB_NAMES.items())
        },
        "sessions": sorted(SESSION_NAMES),
        "dtcs": [
            {
                "dtc": f"{d.dtc:06X}",
                "name": d.name,
                "bytes": dtc_bytes(d.dtc).hex().upper(),
                "severity": f"{d.severity:02X}",
                "functional_unit": f"{d.functional_unit:02X}",
            }
            for d in (DTC_DEFS[x] for x in DTC_ORDER)
        ],
        "status_bits": {
            name: f"{bit:02X}" for bit, name in STATUS_BIT_NAMES.items()
        },
        "status_initial": f"{0x50:02X}",
        "availability_mask": f"{STATUS_AVAILABILITY_MASK:02X}",
        "aging_threshold": AGING_THRESHOLD,
        "perm_slots": PERM_SLOTS,
        "warmup_min_rise_c": WARMUP_MIN_RISE_C,
        "warmup_min_runtime_ms": WARMUP_MIN_RUNTIME_MS,
        "warmup_min_distance_m": WARMUP_MIN_DISTANCE_M,
        "nvm_write_budget": NVM_WRITE_BUDGET,
        "nvm_wear_multiplier": NVM_WEAR_MULTIPLIER,
        "req_gap_ms": REQ_GAP_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "note": "합성 값 — ISO·SAE 규격 인증 아님",
    }


def _seed_vectors() -> dict[str, str]:
    s0 = seed_for(BASE_SEED, 0)
    s1 = seed_for(BASE_SEED, 1)
    return {
        "base_seed": str(BASE_SEED),
        "seed_for_0": f"{s0:016X}",
        "seed_for_1": f"{s1:016X}",
        "crc16_empty": f"{crc16(b''):04X}",
        "crc16_p0101_0000": f"{bank_crc(DTC_P0101, 0, 0):04X}",
        "crc16_p0101_0101": f"{bank_crc(DTC_P0101, 1, 1):04X}",
        "crc16_p0101_025A": f"{bank_crc(DTC_P0101, 2, 0x5A):04X}",
        "snap_p0101": snapshot_for(BASE_SEED, DTC_P0101).hex().upper(),
        "snap_p0300": snapshot_for(BASE_SEED, DTC_P0300).hex().upper(),
        "snap_p0420": snapshot_for(BASE_SEED, DTC_P0420).hex().upper(),
        "snap_p0562": snapshot_for(BASE_SEED, DTC_P0562).hex().upper(),
        "snap_p0171": snapshot_for(BASE_SEED, DTC_P0171).hex().upper(),
    }


def _probe_vectors() -> list[dict[str, str]]:
    """고정 프로브 — 새 ECU 에서 요청 → 응답, 그리고 승격·에이징 경계 응답."""
    probes: list[dict[str, str]] = []

    def add(ecu: DemEcu, name: str, data: bytes) -> None:
        resp = ecu.handle(Event(t=0, kind="request", data=data)) or b""
        probes.append(
            {
                "name": name,
                "req": data.hex().upper(),
                "resp": resp.hex().upper(),
            }
        )

    ecu = DemEcu(BASE_SEED)
    add(ecu, "init_read_supported", req_read_supported())
    add(ecu, "init_read_permanent", req_read_permanent())
    add(ecu, "init_read_count_cd", req_read_count(0x08))
    add(ecu, "init_read_count_pd", req_read_count(0x04))
    add(ecu, "init_read_mask_pd", req_read_mask(0x04))
    add(ecu, "init_read_severity_p0101", req_read_severity(DTC_P0101))
    add(ecu, "init_read_ext_p0101", req_read_ext(DTC_P0101))
    add(ecu, "init_read_snapshot_p0101", req_read_snapshot(DTC_P0101))
    add(ecu, "init_read_did", req_read_did())
    add(ecu, "init_tester_present", req_tester_present())
    add(ecu, "init_session_extended", req_session(3))
    add(ecu, "nrc_bad_subfunction", b"\x19\x07")
    add(ecu, "nrc_short_ext", b"\x19\x06\x01\x01\x00")
    add(ecu, "nrc_unknown_dtc", b"\x19\x09\x09\x09\x09")
    add(ecu, "nrc_unknown_did", b"\x22\xF1\x90")
    add(ecu, "nrc_unknown_service", b"\x2E\xF1\x90\x00")
    add(ecu, "nrc_bad_clear_group", b"\x14\x00\x00\x00")
    add(ecu, "nrc_bad_reset_sub", b"\x11\x02")
    add(ecu, "nrc_bad_record_number", b"\x19\x06\x01\x01\x00\x02")
    add(ecu, "nrc_bad_session_sub", b"\x10\x02")
    add(ecu, "nrc_bad_tester_sub", b"\x3E\x01")
    add(ecu, "nrc_short_clear", b"\x14\xFF\xFF")

    # 수명주기 프로브 — 보류 → 확정 → 승격 → 0x14 → 에이징 → 해제
    lc = DemEcu(BASE_SEED)

    def stim(kind: str, dtc: int | None = None, result: str | None = None,
             warm: WarmStats | None = None) -> None:
        lc.handle(
            Event(t=0, kind=kind, dtc=dtc, result=result, warm=warm)
        )

    q = WarmStats(1, 20, 25, 2000, 1000)
    stim("power_on")
    stim("monitor", DTC_P0101, "fail")
    add(lc, "lc_fail_pending", req_read_supported())
    add(lc, "lc_fail_ext", req_read_ext(DTC_P0101))
    add(lc, "lc_fail_snapshot", req_read_snapshot(DTC_P0101))
    stim("monitor", DTC_P0101, "pass")
    stim("power_off")
    stim("power_on")
    add(lc, "lc_next_cycle_start", req_read_supported())
    stim("monitor", DTC_P0101, "fail")
    add(lc, "lc_confirmed", req_read_supported())
    stim("power_off")
    add(lc, "lc_promoted_permanent", req_read_permanent())
    add(lc, "lc_promoted_did", req_read_did())
    stim("power_on")
    add(lc, "lc_cycle_start_permanent", req_read_permanent())
    add(lc, "lc_cycle_start_severity", req_read_severity(DTC_P0101))
    add(lc, "lc_clear", req_clear())
    add(lc, "lc_after_clear_permanent", req_read_permanent())
    add(lc, "lc_after_clear_supported", req_read_supported())
    add(lc, "lc_after_clear_snapshot", req_read_snapshot(DTC_P0101))
    add(lc, "lc_after_clear_ext", req_read_ext(DTC_P0101))
    stim("monitor", DTC_P0101, "pass")
    stim("warm", warm=q)
    add(lc, "lc_warm1_ext", req_read_ext(DTC_P0101))
    stim("power_off")
    stim("power_on")
    stim("monitor", DTC_P0101, "pass")
    stim("warm", warm=WarmStats(2, 20, 10, 900, 400))
    add(lc, "lc_unqualified_ext", req_read_ext(DTC_P0101))
    stim("warm", warm=q)
    add(lc, "lc_warm2_ext", req_read_ext(DTC_P0101))
    stim("warm", warm=q)
    add(lc, "lc_healed_permanent", req_read_permanent())
    add(lc, "lc_healed_supported", req_read_supported())
    return probes


def build_vectors(replay_seed: int | None = None) -> dict[str, Any]:
    reasons = {
        key: {
            "code": fault_code_hex(key),
            "domain": FAULT_DOMAINS[key],
            "label": FAULT_LABELS[key],
        }
        for key in FAULT_REASONS
    }
    reasons[UNCLASSIFIED_REASON] = {
        "code": fault_code_hex(UNCLASSIFIED_REASON),
        "domain": "UNCLASSIFIED",
        "label": "미분류 불일치(센티널)",
    }
    reasons_by_domain: dict[str, list[str]] = {
        d: [k for k in FAULT_REASONS if FAULT_DOMAINS[k] == d]
        for d in DOMAIN_ORDER
    }
    trace_spec = SCENARIO_BY_KEY["clear_removes_permanent_dtc"]
    trace_seed = replay_seed or _trial_seed(BASE_SEED, 0, 0)
    trace_raw = _simulate(trace_spec, trace_seed, inject=True,
                          collect_trace=True)
    trace_events = trace_raw.get("trace", [])
    kinds: dict[str, int] = {}
    for ev in trace_events:
        kinds[ev["kind"]] = kinds.get(ev["kind"], 0) + 1
    first_req = next(
        (ev for ev in trace_events if ev["kind"] == "req"), None
    )
    first_fault = next(
        (ev for ev in trace_events if ev["kind"] == "fault"), None
    )
    first_phase = next(
        (ev for ev in trace_events if ev["kind"] == "phase"), None
    )
    replay_seed = trace_seed
    rep_a = _simulate(trace_spec, replay_seed, inject=True)
    rep_b = _simulate(trace_spec, replay_seed, inject=True)
    return {
        "policy": _policy_vectors(),
        "seeds": _seed_vectors(),
        "results": {
            "snapshot_p0101": snapshot_for(
                BASE_SEED, DTC_P0101
            ).hex().upper(),
            "initial_status": f"{0x50:02X}",
            "wilson_zero_n600": str(wilson_upper_pct(0, 600)),
        },
        "phases": {
            "order": list(ALL_PHASES),
            "spans": {
                k: list(v) for k, v in _BASE_SCHEDULE.phases.items()
            },
            "marks": dict(_BASE_SCHEDULE.marks),
            "end_ms": _BASE_SCHEDULE.end_ms,
            "step_count": len(_BASE_SCHEDULE.steps),
            "windows": {
                s.key: list(fault_window(s, _BASE_SCHEDULE))
                for s in SCENARIOS
            },
        },
        "probe_vectors": _probe_vectors(),
        "reasons": reasons,
        "reasons_by_domain": reasons_by_domain,
        "trace": {
            "scenario": trace_spec.key,
            "seed": trace_seed,
            "first_phase": first_phase["detail"] if first_phase else "",
            "first_req": first_req["detail"] if first_req else "",
            "first_fault": first_fault["detail"] if first_fault else "",
            "event_count": len(trace_events),
            "kinds": dict(sorted(kinds.items())),
            "events": trace_events,
            "fault_events": trace_raw["event_count"],
            "first_event_time_ms": trace_raw["first_event_time_ms"],
            "recovery_time_ms": trace_raw["recovery_time_ms"],
            "recovery_latency_ms": trace_raw["recovery_latency_ms"],
            "state_digest_end": trace_raw["state_digest_end"],
        },
        "replay": {
            "scenario": trace_spec.key,
            "seed": replay_seed,
            "digest_a": rep_a["state_digest_end"],
            "digest_b": rep_b["state_digest_end"],
            "match": rep_a["state_digest_end"] == rep_b["state_digest_end"],
        },
    }


def _thresholds() -> dict[str, Any]:
    return {
        "trials_per_scenario": DEFAULT_TRIALS,
        "normal_trials_per_family": DEFAULT_TRIALS,
        "aging_threshold": AGING_THRESHOLD,
        "perm_slots": PERM_SLOTS,
        "warmup_min_rise_c": WARMUP_MIN_RISE_C,
        "warmup_min_runtime_ms": WARMUP_MIN_RUNTIME_MS,
        "warmup_min_distance_m": WARMUP_MIN_DISTANCE_M,
        "nvm_write_budget": NVM_WRITE_BUDGET,
        "nvm_wear_multiplier": NVM_WEAR_MULTIPLIER,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "req_gap_ms": REQ_GAP_MS,
        "expected_scenarios": len(FAULT_REASONS),
        "limitation_scenarios": 1,
        "probe_vector_count": len(_probe_vectors()),
        "scenario_count": len(SCENARIOS),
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
        "read_requests": 0,
        "positive_responses": 0,
        "negative_responses": 0,
        "fault_events": 0,
        "heals": 0,
        "promotions": 0,
        "wear_ref": 0,
        "wear_flt": 0,
        "wear_over_budget_flt": 0,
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
        total["exchanges"] += summary["exchanges"]
        total["read_requests"] += summary["read_requests"]
        total["positive_responses"] += summary["positive_responses"]
        total["negative_responses"] += summary["negative_responses"]
        total["fault_events"] += int(summary["fault_counts_total"])
        total["heals"] += summary["heals_ref"]
        total["promotions"] += summary["promotions_ref"]
        total["wear_ref"] += summary["wear_ref"]
        total["wear_flt"] += summary["wear_flt"]
        total["wear_over_budget_flt"] += summary["wear_over_budget_flt"]

    normal = run_normal_suite(normal_trials, base_seed)

    totals_out: dict[str, Any] = dict(total)
    lo, hi = wilson_interval_pct(total["detected"], total["target_trials"])
    totals_out["detection_rate_pct"] = (
        round(100.0 * total["detected"] / total["target_trials"], 4)
        if total["target_trials"]
        else 0.0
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
    vectors["wilson"] = {
        "zero_n600": list(wilson_interval_pct(0, 600)),
        "zero_n200": list(wilson_interval_pct(0, 200)),
        "full_n200": list(wilson_interval_pct(200, 200)),
        "n180_n200": list(wilson_interval_pct(180, 200)),
        "zero_n2800": list(
            wilson_interval_pct(0, total["control_trials"])
        ),
        "full_target": list(
            wilson_interval_pct(
                total["detected"], total["target_trials"]
            )
        ),
        "zero_n2600": list(wilson_interval_pct(0, 2600)),
    }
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
    ap = argparse.ArgumentParser(description="차량 SW QA #21 시뮬레이션")
    ap.add_argument("--json", help="결과 JSON 경로")
    ap.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    ap.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    ap.add_argument("--seed", type=int, default=BASE_SEED)
    args = ap.parse_args(argv)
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
