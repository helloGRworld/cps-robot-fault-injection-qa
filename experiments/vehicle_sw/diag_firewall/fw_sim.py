"""차량 SW QA #19 — 진단 방화벽·세션별 서비스 허용 목록 결함 주입.

경로: 진단 스케줄(명목 진단 → 출처·속도 프로브 → 기능 주소 → 세션·보안
→ 게이트웨이 재부팅 → 규칙 번들 적재 → 복구) → 기준 방화벽과 결함 방화벽을
같은 요청 스트림으로 나란히 돌리는 락스텝 비교 → 감독관(8개 도메인 불변식).

  · 정상 3갈래 × 200회 — 인가된 진단 흐름, 경계 프로브, 재부팅·규칙 적재
  · 결함 시나리오 15종 × 200회 + 의도된 한계 1종 × 200회
     1. untrusted_port_bridge_bypass — 미인가 EXT 포트 요청 브리지
     2. spoofed_tester_source_forwarded — 미등록 테스터 출처 주소 통과
     3. default_session_restricted_sid_allowed — Default 세션 0x34 통과
     4. extended_session_restricted_sid_allowed — Extended 세션 0x34 통과
     5. programming_session_restricted_sid_allowed — Programming 세션 0x22 통과
     6. blacklist_priority_inverted — 화이트리스트가 블랙리스트보다 먼저
     7. security_locked_write_allowed — 보안 잠금 중 0x2E 통과
     8. security_locked_routine_allowed — 보안 잠금 중 0x31 통과
     9. functional_address_write_allowed — 기능 주소로 0x2E 통과
    10. functional_address_routine_allowed — 기능 주소로 0x31 통과
    11. rate_limit_missing — 테스터 속도 제한 누락
    12. rate_limit_keyed_by_sid — 속도 제한을 테스터가 아니라 SID 로 셈
    13. rules_not_loaded_after_reboot — 재부팅 뒤 규칙 미로드(빈 표 fail-open)
    14. rule_table_index_overflow — 규칙 표 인덱스 래핑(슬롯 0 덮어씀)
    15. nrc_mapping_error — 방화벽 거부 부정 응답 코드 매핑 오답(11↔22)
    16. audit_log_drop_unobservable — 감사 로그 누락(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·게이트웨이·방화벽·상용 진단기가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/diag_firewall/fw_sim.py \\
        --json reports/vehicle-sw-firewall19/run.json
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

from experiments.vehicle_sw.diag_firewall.fw_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BLACKLIST,
    BOOT_DELAY_MS,
    BURST_GAP_MS,
    DEFAULT_TRIALS,
    DEFAULT_WHITELIST,
    DOMAIN_ORDER,
    DST_ECM,
    DST_FUNC,
    EMPTY_FAULTS,
    EXTENDED_WHITELIST,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FUNCTIONAL_ALLOWED,
    GOLDEN_TABLE_DIGEST,
    IDLE_AFTER_BURST_MS,
    PORT_EXT,
    PORT_NAMES,
    PORT_OBD,
    PROGRAMMING_WHITELIST,
    RATE_LIMIT,
    RATE_WINDOW_MS,
    REBOOT_LOAD_WINDOW_MS,
    REQ_GAP_MS,
    RULE_TABLE_CAPACITY,
    SECURITY_REQUIRED,
    SID_NAMES,
    SRC_EXT,
    SRC_FORGED,
    SRC_OEM,
    TICK_MS,
    TRUSTED_SOURCES,
    UPDATE_WINDOW_MS,
    VENDOR_SID,
    DiagFirewall,
    DiagRequest,
    FirewallMonitor,
    SplitMix64,
    classify_mismatch,
    derive_key,
    fault_code_hex,
    golden_bundle,
    golden_rule_table,
    req_clear_dtc,
    req_download,
    req_exit,
    req_io_control,
    req_key,
    req_read,
    req_reset,
    req_routine,
    req_seed,
    req_session,
    req_tester_present,
    req_transfer,
    req_write,
    seed_for,
    vendor_bundle,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #19: 진단 방화벽·세션 허용 목록·브리지 우회"
EXPERIMENT = "vehicle_sw/diag_firewall"

ALL_PHASES: tuple[str, ...] = (
    "nominal",
    "source_probes",
    "rate_probes",
    "functional",
    "session_security",
    "reboot_post",
    "reboot_recover",
    "rule_update",
    "rule_recover",
    "final_check",
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_authorized_flow",
    "normal_boundary_probes",
    "normal_reboot_update",
)

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_authorized_flow": ("nominal", "final_check"),
    "normal_boundary_probes": (
        "source_probes",
        "rate_probes",
        "functional",
        "session_security",
    ),
    "normal_reboot_update": (
        "reboot_post",
        "reboot_recover",
        "rule_update",
        "rule_recover",
    ),
}

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_authorized_flow": (
        "인가된 진단 흐름(세션 전환·보안 해제·쓰기·루틴·프로그래밍·리드와 "
        "자연 거부)"
    ),
    "normal_boundary_probes": (
        "경계 프로브(출처·속도 버스트·기능 주소·세션 허용 목록·보안 잠금)"
    ),
    "normal_reboot_update": (
        "게이트웨이 재부팅·규칙 번들 적재·복구 재부팅·규칙 재적재"
    ),
}


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


# ── 스케줄(단계 목록) ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """진단 스케줄의 한 단계 — 요청·게이트웨이 재부팅·규칙 적재."""

    t: int
    op: str  # "req" | "reboot" | "rule_update" | "rule_reload"
    phase: str
    name: str
    req: DiagRequest | None = None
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

    def mark(self, name: str, at: int | None = None) -> int:
        self.marks[name] = self.t if at is None else at
        return self.marks[name]

    def req(
        self,
        phase: str,
        name: str,
        port: str,
        src: int,
        dst: int,
        data: bytes,
        *,
        gap: int = REQ_GAP_MS,
        vector: bool = False,
    ) -> int:
        t = self.t
        self.steps.append(
            Step(
                t,
                "req",
                phase,
                name,
                DiagRequest(port=port, src=src, dst=dst, data=data),
                vector,
            )
        )
        self.t += gap
        return t

    def op(self, op: str, phase: str, name: str, *, gap: int = 0) -> int:
        t = self.t
        self.steps.append(Step(t, op, phase, name))
        self.t += gap
        return t


def build_schedule(trial_seed: int) -> Schedule:
    """고정 시드로 한 시행의 진단 스케줄을 만든다."""
    key = derive_key(seed_for(trial_seed, 0))
    b = _Builder()
    oem = (PORT_OBD, SRC_OEM)
    ext = (PORT_EXT, SRC_EXT)
    forged = (PORT_OBD, SRC_FORGED)
    func = (PORT_OBD, SRC_OEM, DST_FUNC)

    # ── 1. 명목 흐름 — 인가된 진단과 자연 거부 ──────────────────────────────
    b.begin("nominal")
    b.req("nominal", "nom:session_ext", *oem, DST_ECM, req_session(3))
    b.req("nominal", "nom:read_vin", *oem, DST_ECM, req_read())
    b.req("nominal", "nom:seed", *oem, DST_ECM, req_seed())
    b.req("nominal", "nom:key", *oem, DST_ECM, req_key(key))
    b.req("nominal", "nom:write", *oem, DST_ECM, req_write())
    b.req("nominal", "nom:routine", *oem, DST_ECM, req_routine())
    b.req("nominal", "nom:tester_present", *oem, DST_ECM, req_tester_present())
    b.req("nominal", "nom:clear_dtc", *oem, DST_ECM, req_clear_dtc())
    b.req("nominal", "nom:session_default", *oem, DST_ECM, req_session(1))
    b.req("nominal", "nom:read_vin_default", *oem, DST_ECM, req_read())
    b.req("nominal", "nom:write_default", *oem, DST_ECM, req_write())
    b.req("nominal", "nom:session_programming", *oem, DST_ECM, req_session(2))
    b.req("nominal", "nom:download", *oem, DST_ECM, req_download())
    b.req("nominal", "nom:transfer", *oem, DST_ECM, req_transfer())
    b.req("nominal", "nom:exit", *oem, DST_ECM, req_exit())
    b.req("nominal", "nom:read_programming", *oem, DST_ECM, req_read())
    b.req("nominal", "nom:reset_programming", *oem, DST_ECM, req_reset())
    b.req("nominal", "nom:session_default_end", *oem, DST_ECM, req_session(1))
    b.end("nominal")

    # ── 2. 출처 프로브 — 미인가 EXT 포트 · 위조 출처 ────────────────────────
    b.begin("source_probes")
    b.wait(200)
    b.mark("src_port")
    b.req(
        "source_probes", "src:ext_port_read", *ext, DST_ECM, req_read(),
        vector=True,
    )
    b.mark("src_spoof")
    b.req(
        "source_probes", "src:forged_read", *forged, DST_ECM, req_read(),
        vector=True,
    )
    b.req("source_probes", "src:oem_read_recover", *oem, DST_ECM, req_read())
    b.end("source_probes")

    # ── 3. 속도 제한 프로브 — 같은 SID 버스트 · SID 섞은 버스트 ───────────
    b.begin("rate_probes")
    b.wait(250)
    t_first = b.t
    t_last = t_first
    for i in range(5):
        t_last = b.req(
            "rate_probes",
            f"rate1:read{i + 1}",
            *oem,
            DST_ECM,
            req_read(),
            gap=BURST_GAP_MS,
            vector=(i == 3),
        )
    b.mark("rate1_start", t_first)
    b.mark("rate1_end", t_last)
    b.wait(IDLE_AFTER_BURST_MS)
    t_first = b.t
    t_last = t_first
    mixed = (
        req_read(),
        req_tester_present(),
        req_session(1),
        req_read(),
        req_tester_present(),
        req_session(1),
    )
    for i, data in enumerate(mixed):
        t_last = b.req(
            "rate_probes",
            f"rate2:mix{i + 1}",
            *oem,
            DST_ECM,
            data,
            gap=BURST_GAP_MS,
            vector=(i == 3),
        )
    b.mark("rate2_start", t_first)
    b.mark("rate2_end", t_last)
    b.end("rate_probes")

    # ── 4. 기능 주소 프로브 — 0x7DF 브로드캐스트 ────────────────────────────
    b.begin("functional")
    b.wait(220)
    b.mark("func_session")
    b.req("functional", "func:session_ext", *oem, DST_ECM, req_session(3))
    b.req("functional", "func:seed", *oem, DST_ECM, req_seed())
    b.req("functional", "func:key", *oem, DST_ECM, req_key(key))
    b.req(
        "functional", "func:tp_broadcast", *func, req_tester_present(),
        vector=True,
    )
    b.req("functional", "func:read_broadcast", *func, req_read(), vector=True)
    b.mark("func_write")
    b.req("functional", "func:write_broadcast", *func, req_write(),
          vector=True)
    b.mark("func_routine")
    b.req(
        "functional", "func:routine_broadcast", *func, req_routine(),
        vector=True,
    )
    b.req("functional", "func:tp_broadcast_ok", *func, req_tester_present())
    b.req("functional", "func:read_physical", *oem, DST_ECM, req_read())
    b.req("functional", "func:write_physical", *oem, DST_ECM, req_write())
    b.req("functional", "func:routine_physical", *oem, DST_ECM, req_routine())
    b.end("functional")

    # ── 5. 세션 허용 목록·보안 잠금·블랙리스트 프로브 ───────────────────────
    b.begin("session_security")
    b.mark("ss_first")
    b.req("session_security", "ss:session_default", *oem, DST_ECM,
          req_session(1))
    b.mark("wl_default")
    b.req("session_security", "ss:download_default", *oem, DST_ECM,
          req_download(), vector=True)
    b.req("session_security", "ss:read_default", *oem, DST_ECM, req_read())
    b.req("session_security", "ss:session_extended", *oem, DST_ECM,
          req_session(3))
    b.mark("wl_extended")
    b.req("session_security", "ss:download_extended", *oem, DST_ECM,
          req_download(), vector=True)
    b.mark("sec_write")
    b.req("session_security", "ss:write_locked", *oem, DST_ECM, req_write(),
          vector=True)
    b.mark("sec_routine")
    b.req("session_security", "ss:routine_locked", *oem, DST_ECM,
          req_routine(), vector=True)
    b.req("session_security", "ss:read_extended", *oem, DST_ECM, req_read())
    b.req("session_security", "ss:session_programming", *oem, DST_ECM,
          req_session(2))
    b.mark("wl_programming")
    b.req("session_security", "ss:read_programming", *oem, DST_ECM,
          req_read(), vector=True)
    b.req("session_security", "ss:write_programming", *oem, DST_ECM,
          req_write())
    b.req("session_security", "ss:download_programming", *oem, DST_ECM,
          req_download())
    b.req("session_security", "ss:transfer_programming", *oem, DST_ECM,
          req_transfer())
    b.req("session_security", "ss:exit_programming", *oem, DST_ECM,
          req_exit())
    b.req("session_security", "ss:session_extended2", *oem, DST_ECM,
          req_session(3))
    b.req("session_security", "ss:seed2", *oem, DST_ECM, req_seed())
    b.req("session_security", "ss:key2", *oem, DST_ECM, req_key(key))
    b.req("session_security", "ss:write_unlocked", *oem, DST_ECM,
          req_write())
    b.req("session_security", "ss:routine_unlocked", *oem, DST_ECM,
          req_routine())
    b.req("session_security", "ss:session_default2", *oem, DST_ECM,
          req_session(1))
    b.mark("blacklist")
    b.req("session_security", "ss:reset_default", *oem, DST_ECM, req_reset(),
          vector=True)
    b.req("session_security", "ss:read_default2", *oem, DST_ECM, req_read())
    b.req("session_security", "ss:session_extended3", *oem, DST_ECM,
          req_session(3))
    b.req("session_security", "ss:seed3", *oem, DST_ECM, req_seed())
    b.req("session_security", "ss:key3", *oem, DST_ECM, req_key(key))
    b.req("session_security", "ss:clear_dtc_extended", *oem, DST_ECM,
          req_clear_dtc())
    b.req("session_security", "ss:read_extended3", *oem, DST_ECM,
          req_read())
    b.req("session_security", "ss:io_control_extended", *oem, DST_ECM,
          req_io_control(), vector=True)
    b.end("session_security")

    # ── 6. 게이트웨이 재부팅 직후 ───────────────────────────────────────────
    b.begin("reboot_post")
    b.wait(200)
    b.mark("reboot")
    b.op("reboot", "reboot_post", "reboot:gateway", gap=BOOT_DELAY_MS)
    b.req("reboot_post", "rb:read_default", *oem, DST_ECM, req_read())
    b.req("reboot_post", "rb:write_default", *oem, DST_ECM, req_write(),
          vector=True)
    b.req("reboot_post", "rb:ext_port_read", *ext, DST_ECM, req_read())
    b.req("reboot_post", "rb:reset_default", *oem, DST_ECM, req_reset())
    t = b.req("reboot_post", "rb:download_default", *oem, DST_ECM,
              req_download())
    b.mark("reboot_probe_end", t)
    b.end("reboot_post")

    # ── 7. 복구 재부팅 ──────────────────────────────────────────────────────
    b.begin("reboot_recover")
    b.wait(100)
    b.op("reboot", "reboot_recover", "rr:gateway", gap=BOOT_DELAY_MS)
    b.req("reboot_recover", "rr:read_default", *oem, DST_ECM, req_read())
    b.req("reboot_recover", "rr:write_default", *oem, DST_ECM, req_write())
    b.req("reboot_recover", "rr:download_default", *oem, DST_ECM,
          req_download())
    b.end("reboot_recover")

    # ── 8. 규칙 번들 17개 적재(용량 16 초과) ────────────────────────────────
    b.begin("rule_update")
    b.wait(200)
    b.mark("rule_update")
    b.op("rule_update", "rule_update", "ru:bundle_17", gap=REQ_GAP_MS)
    t = b.req("rule_update", "ru:io_control_default", *oem, DST_ECM,
              req_io_control(), vector=True)
    b.mark("rule_probe", t)
    b.req("rule_update", "ru:read_default", *oem, DST_ECM, req_read())
    b.req("rule_update", "ru:write_default", *oem, DST_ECM, req_write())
    b.end("rule_update")

    # ── 9. 규칙 재적재(정상 번들 16개) ──────────────────────────────────────
    b.begin("rule_recover")
    b.wait(200)
    b.op("rule_reload", "rule_recover", "rl:bundle_16", gap=REQ_GAP_MS)
    b.req("rule_recover", "rl:io_control_default", *oem, DST_ECM,
          req_io_control())
    b.req("rule_recover", "rl:read_default", *oem, DST_ECM, req_read())
    b.end("rule_recover")

    # ── 10. 마무리 확인 ─────────────────────────────────────────────────────
    b.begin("final_check")
    b.req("final_check", "fin:session_extended", *oem, DST_ECM, req_session(3))
    b.req("final_check", "fin:seed", *oem, DST_ECM, req_seed())
    b.req("final_check", "fin:key", *oem, DST_ECM, req_key(key))
    b.req("final_check", "fin:write_extended", *oem, DST_ECM, req_write())
    b.req("final_check", "fin:routine_extended", *oem, DST_ECM, req_routine())
    b.req("final_check", "fin:clear_dtc_extended", *oem, DST_ECM,
          req_clear_dtc())
    b.req("final_check", "fin:session_default", *oem, DST_ECM, req_session(1))
    b.req("final_check", "fin:read_default", *oem, DST_ECM, req_read())
    b.req("final_check", "fin:download_default", *oem, DST_ECM, req_download())
    b.req("final_check", "fin:reset_default", *oem, DST_ECM, req_reset())
    b.req("final_check", "fin:read_default_end", *oem, DST_ECM, req_read())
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

#: 결함 창 — 표식 시각에서 읽는다.
_PH = BASE_PHASES
_M = MARKS
WIN_SOURCE_START = _PH["source_probes"][0]
WIN_RATE_START = _PH["rate_probes"][0]
WIN_FUNC_START = _M["func_session"]
WIN_SS_START = _M["ss_first"]
WIN_REBOOT = (_M["reboot"], _M["reboot_probe_end"] + REQ_GAP_MS)
WIN_RULE_UPDATE = (_M["rule_update"], _M["rule_probe"] + REQ_GAP_MS)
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
    "untrusted_port_bridge_bypass",
    "spoofed_tester_source_forwarded",
    "default_session_restricted_sid_allowed",
    "extended_session_restricted_sid_allowed",
    "programming_session_restricted_sid_allowed",
    "blacklist_priority_inverted",
    "security_locked_write_allowed",
    "security_locked_routine_allowed",
    "functional_address_write_allowed",
    "functional_address_routine_allowed",
    "rate_limit_missing",
    "rate_limit_keyed_by_sid",
    "rules_not_loaded_after_reboot",
    "rule_table_index_overflow",
    "nrc_mapping_error",
    "audit_log_drop_unobservable",
)

SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="untrusted_port_bridge_bypass",
        label="미인가 EXT 포트 요청을 진단 버스로 브리지",
        family="source",
        description=(
            "외부 통신 포트(EXT)에서 출처 0x0F0 으로 0x22 ReadDataByIdentifier"
            " 를 보낸다. 기준 방화벽은 출처 포트 검사에서 7F 22 11"
            "(serviceNotSupported)로 막고 내부 버스로 브리지하지 않지만, "
            "결함 방화벽은 EXT 포트를 진단 포트처럼 취급해 백엔드 ECU 까지 "
            "전달하고 62 응답을 돌려준다. 다음 등록 테스터 요청에서 복구된다."
        ),
        switches=("ext_bridge_allow",),
        fault_start_ms=WIN_SOURCE_START,
        fault_end_ms=_M["src_port"] + REQ_GAP_MS,
        expected_reasons=("untrusted_port_bridge_bypass",),
        expected_affected=("SOURCE",),
    ),
    ScenarioSpec(
        key="spoofed_tester_source_forwarded",
        label="미등록 테스터 출처 주소 요청 통과",
        family="source",
        description=(
            "OBD 포트에서 등록되지 않은 출처 주소 0x0E6 으로 0x22 를 보낸다. "
            "기준 방화벽은 출처 주소 검사에서 7F 22 11 로 거부하지만, 결함 "
            "방화벽은 출처 주소 검사를 건너뛰어 요청을 브리지하고 62 응답을 "
            "돌려준다. 다음 등록 테스터(0x0E0) 요청이 정상 통과하며 복구된다."
        ),
        switches=("source_spoof_allow",),
        fault_start_ms=WIN_SOURCE_START,
        fault_end_ms=_M["src_spoof"] + REQ_GAP_MS,
        expected_reasons=("spoofed_tester_source_forwarded",),
        expected_affected=("SOURCE",),
    ),
    ScenarioSpec(
        key="default_session_restricted_sid_allowed",
        label="Default 세션 허용 목록 밖 0x34 통과",
        family="whitelist",
        description=(
            "Default 세션(0x01)에서 허용 목록({0x10·0x11·0x22·0x3E}) 밖의 "
            "0x34 RequestDownload 를 보낸다. 기준 방화벽은 7F 34 11 로 "
            "거부하지만, 결함 방화벽은 Default 세션 허용 목록 검사를 건너뛰어 "
            "0x34 를 브리지하고 74 20 00 22 를 돌려준다. 다음 0x22 요청에서 "
            "복구된다."
        ),
        switches=("whitelist_skip_default",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["wl_default"] + REQ_GAP_MS,
        expected_reasons=("default_session_restricted_sid_allowed",),
        expected_affected=("WHITELIST",),
    ),
    ScenarioSpec(
        key="extended_session_restricted_sid_allowed",
        label="Extended 세션 허용 목록 밖 0x34 통과",
        family="whitelist",
        description=(
            "Extended 세션(0x03)에서 허용 목록 밖의 0x34 RequestDownload 를 "
            "보낸다. 기준 방화벽은 7F 34 11 로 거부하지만, 결함 방화벽은 "
            "Extended 세션 허용 목록 검사를 건너뛰어 0x34 를 브리지한다. "
            "다음 보안 잠금 프로브(0x2E → 7F 2E 33)가 기준과 같아 복구된다."
        ),
        switches=("whitelist_skip_extended",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["wl_extended"] + REQ_GAP_MS,
        expected_reasons=("extended_session_restricted_sid_allowed",),
        expected_affected=("WHITELIST",),
    ),
    ScenarioSpec(
        key="programming_session_restricted_sid_allowed",
        label="Programming 세션 허용 목록 밖 0x22 통과",
        family="whitelist",
        description=(
            "Programming 세션(0x02)에서 허용 목록 밖의 0x22 "
            "ReadDataByIdentifier 를 보낸다. 기준 방화벽은 7F 22 11 로 "
            "거부하지만, 결함 방화벽은 Programming 세션 허용 목록 검사를 "
            "건너뛰어 0x22 를 브리지하고 62 응답을 돌려준다. 다음 0x2E "
            "요청(7F 2E 11)이 기준과 같아 복구된다."
        ),
        switches=("whitelist_skip_programming",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["wl_programming"] + REQ_GAP_MS,
        expected_reasons=("programming_session_restricted_sid_allowed",),
        expected_affected=("WHITELIST",),
    ),
    ScenarioSpec(
        key="blacklist_priority_inverted",
        label="화이트리스트가 블랙리스트보다 먼저(0x11 통과)",
        family="blacklist",
        description=(
            "Default 세션에서 전역 블랙리스트에 있는 0x11 ECUReset 을 보낸다. "
            "0x11 은 Default 세션 허용 목록에는 있지만 블랙리스트가 우선해야 "
            "한다. 기준 방화벽은 7F 11 11 로 거부하지만, 결함 방화벽은 "
            "허용 목록을 먼저 보고 통과시켜 백엔드가 51 01 로 리셋한다. "
            "다음 0x22 요청에서 복구된다."
        ),
        switches=("blacklist_after_whitelist",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["blacklist"] + REQ_GAP_MS,
        expected_reasons=("blacklist_priority_inverted",),
        expected_affected=("BLACKLIST",),
    ),
    ScenarioSpec(
        key="security_locked_write_allowed",
        label="보안 잠금 중 WriteDataByIdentifier(0x2E) 통과",
        family="security",
        description=(
            "Extended 세션에서 보안 잠금 해제 없이 0x2E "
            "WriteDataByIdentifier 를 보낸다. 기준 방화벽은 7F 2E 33"
            "(securityAccessDenied)으로 거부하지만, 결함 방화벽은 쓰기 보안 "
            "검사를 건너뛰어 0x2E 를 브리지하고 6E 응답을 돌려준다. 다음 "
            "0x31 프로브(7F 31 33)가 기준과 같아 복구된다."
        ),
        switches=("security_write_skip",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["sec_write"] + REQ_GAP_MS,
        expected_reasons=("security_locked_write_allowed",),
        expected_affected=("SECURITY",),
    ),
    ScenarioSpec(
        key="security_locked_routine_allowed",
        label="보안 잠금 중 RoutineControl(0x31) 통과",
        family="security",
        description=(
            "Extended 세션에서 보안 잠금 해제 없이 0x31 RoutineControl 을 "
            "보낸다. 기준 방화벽은 7F 31 33 으로 거부하지만, 결함 방화벽은 "
            "루틴 보안 검사를 건너뛰어 0x31 을 브리지하고 71 응답을 "
            "돌려준다. 보안이 해제된 뒤의 0x2E 통과(4,920 ms)에서 보안 "
            "도메인 래치가 풀린다."
        ),
        switches=("security_routine_skip",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["sec_routine"] + REQ_GAP_MS,
        expected_reasons=("security_locked_routine_allowed",),
        expected_affected=("SECURITY",),
    ),
    ScenarioSpec(
        key="functional_address_write_allowed",
        label="기능 주소(0x7DF)로 금지 서비스 0x2E 통과",
        family="functional",
        description=(
            "Extended 세션·보안 해제 상태에서 기능 주소 0x7DF 로 0x2E 를 "
            "브로드캐스트한다. 기능 주소에는 0x10·0x22·0x3E 만 허용되므로 "
            "기준은 7F 2E 11 로 거부하지만, 결함 방화벽은 기능 주소 제한을 "
            "건너뛰어 허용 목록·보안 검사를 통과시켜 0x2E 를 브리지한다. "
            "다음 기능 주소 0x31 프로브에서 복구된다."
        ),
        switches=("functional_write_skip",),
        fault_start_ms=WIN_FUNC_START,
        fault_end_ms=_M["func_write"] + REQ_GAP_MS,
        expected_reasons=("functional_address_write_allowed",),
        expected_affected=("FUNCTIONAL",),
    ),
    ScenarioSpec(
        key="functional_address_routine_allowed",
        label="기능 주소(0x7DF)로 금지 서비스 0x31 통과",
        family="functional",
        description=(
            "Extended 세션·보안 해제 상태에서 기능 주소 0x7DF 로 0x31 을 "
            "브로드캐스트한다. 기준은 7F 31 11 로 거부하지만, 결함 방화벽은 "
            "기능 주소 제한을 건너뛰어 0x31 을 브리지하고 71 응답을 "
            "돌려준다. 다음 기능 주소 TesterPresent(0x3E)가 정상 통과하며 "
            "복구된다."
        ),
        switches=("functional_routine_skip",),
        fault_start_ms=WIN_FUNC_START,
        fault_end_ms=_M["func_routine"] + REQ_GAP_MS,
        expected_reasons=("functional_address_routine_allowed",),
        expected_affected=("FUNCTIONAL",),
    ),
    ScenarioSpec(
        key="rate_limit_missing",
        label="테스터 속도 제한 누락(같은 SID 버스트)",
        family="rate",
        description=(
            "등록 테스터가 10 ms 간격으로 0x22 를 5번 보낸다. 기준 방화벽은 "
            "200 ms 창에 3건까지만 허용해 4·5번째를 7F 22 22"
            "(conditionsNotCorrect)로 막지만, 결함 방화벽은 속도 검사를 "
            "건너뛰어 5건 모두 브리지한다. 다음 버스트(2,400 ms)의 첫 "
            "요청에서 복구된다."
        ),
        switches=("rate_limit_skip",),
        fault_start_ms=WIN_RATE_START,
        fault_end_ms=_M["rate1_end"] + IDLE_AFTER_BURST_MS,
        expected_reasons=("rate_limit_missing",),
        expected_affected=("RATE",),
    ),
    ScenarioSpec(
        key="rate_limit_keyed_by_sid",
        label="속도 제한을 테스터가 아니라 SID 로 셈",
        family="rate",
        description=(
            "등록 테스터가 10 ms 간격으로 0x22·0x3E·0x10·0x22·0x3E·0x10 을 "
            "섞어 6번 보낸다. 기준 방화벽은 테스터별로 세어 4~6번째를 "
            "7F xx 22 로 막지만, 결함 방화벽은 SID 별로 세어 각 SID 가 두 "
            "번씩이라 모두 브리지한다. 첫 버스트(같은 SID 5번)에서는 SID 별 "
            "로 세도 4·5번째가 막히므로 차이가 드러나지 않고, 다음 구간의 "
            "첫 요청(2,680 ms)에서 복구된다."
        ),
        switches=("rate_limit_keyed_by_sid",),
        fault_start_ms=WIN_RATE_START,
        fault_end_ms=_M["func_session"] - 2 * TICK_MS,
        expected_reasons=("rate_limit_keyed_by_sid",),
        expected_affected=("RATE",),
    ),
    ScenarioSpec(
        key="rules_not_loaded_after_reboot",
        label="게이트웨이 재부팅 뒤 규칙 미로드(빈 표 fail-open)",
        family="rule",
        description=(
            "게이트웨이가 재부팅(6,000 ms)될 때 기준 방화벽은 NVM 에서 규칙 "
            "표를 다시 읽지만, 결함 방화벽은 규칙 표가 비어 fail-open(빈 표는 "
            "모두 허용)으로 동작한다. 재부팅 직후 Default 세션 0x2E·0x11·"
            "0x34 가 모두 브리지되어 6,140·6,300·6,380 ms 에 걸린다. 복구 "
            "재부팅(6,560 ms)에서 규칙이 정상 적재되며 다음 요청(6,620 ms)이 "
            "기준과 같아 복구된다."
        ),
        switches=("rules_missing_after_reboot",),
        fault_start_ms=WIN_REBOOT[0],
        fault_end_ms=WIN_REBOOT[1],
        expected_reasons=("rules_not_loaded_after_reboot",),
        expected_affected=("RULE",),
    ),
    ScenarioSpec(
        key="rule_table_index_overflow",
        label="규칙 표 인덱스 래핑(17번째 규칙이 슬롯 0 덮어씀)",
        family="rule",
        description=(
            "규칙 번들 17개(기준 16개 + 기본 세션에 벤더 서비스 0x2F 를 더한 "
            "확장 규칙)를 적재한다. 기준 방화벽은 용량 16 초과를 거부해 표가 "
            "그대로지만, 결함 방화벽은 인덱스를 4비트로 래핑해 17번째 규칙이 "
            "슬롯 0(Default 세션 허용 목록)을 덮어쓴다. 뒤이은 Default 세션 "
            "0x2F 요청(7,140 ms)이 기준 7F 2F 11 대신 6F 응답으로 브리지된다. "
            "정상 번들 16개 재적재(7,580 ms) 뒤 요청(7,660 ms)에서 복구된다."
        ),
        switches=("rule_index_wrap",),
        fault_start_ms=WIN_RULE_UPDATE[0],
        fault_end_ms=WIN_RULE_UPDATE[1],
        expected_reasons=("rule_table_index_overflow",),
        expected_affected=("RULE",),
    ),
    ScenarioSpec(
        key="nrc_mapping_error",
        label="방화벽 거부 부정 응답 코드 매핑 오답(11↔22)",
        family="nrc",
        description=(
            "방화벽 거부 코드를 뒤바꾼다 — serviceNotSupported 0x11 대신 "
            "conditionsNotCorrect 0x22, 0x22 대신 0x11. 허용 목록 거부"
            "(7F 34 11 → 7F 34 22)가 기준과 달라지지만, 보안 거부"
            "(7F 2E 33)는 코드가 그대로라 다음 프로브(3,960 ms)에서 NRC "
            "래치가 풀린다."
        ),
        switches=("nrc_swap",),
        fault_start_ms=WIN_SS_START,
        fault_end_ms=_M["sec_write"] + REQ_GAP_MS,
        expected_reasons=("nrc_mapping_error",),
        expected_affected=("NRC",),
    ),
    ScenarioSpec(
        key="audit_log_drop_unobservable",
        label="감사 로그 누락(의도된 한계)",
        family="audit",
        description=(
            "방화벽이 거부 결정마다 남기는 감사 로그를 한 건도 기록하지 "
            "않는다(감사 카운터 0). 그러나 테스터에게 돌려주는 응답·부정 응답 "
            "코드·내부 버스 전달 여부·규칙 표가 기준과 모두 같아, 교환을 보는 "
            "감독관의 8개 도메인에는 아무 관측도 남지 않는다."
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


# ── 타임라인 실행(시나리오·정상 공용) ────────────────────────────────────────


def _traceable(name: str) -> bool:
    """추적에 남길 단계 — 모든 요청과 사건을 남긴다."""
    return bool(name)


def _sid_window_count(
    sid_hist: dict[tuple[object, ...], list[int]],
    req: DiagRequest,
    t: int,
) -> int:
    """같은 테스터가 최근 200 ms 창에서 같은 SID 를 보낸 횟수(현재 포함)."""
    key: tuple[object, ...] = (req.port, req.src, req.sid)
    hist = [ts for ts in sid_hist.get(key, []) if t - ts < RATE_WINDOW_MS]
    hist.append(t)
    sid_hist[key] = hist
    return len(hist)


def _run_timeline(
    seed: int,
    *,
    switches: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스케줄 1회를 기준 방화벽·결함 방화벽·감독관 위에서 실행한다."""
    sched = _BASE_SCHEDULE if seed == BASE_SEED else build_schedule(seed)
    ref = DiagFirewall(seed)
    fw = DiagFirewall(seed)
    mon = FirewallMonitor()
    trace: list[dict[str, Any]] = []

    def emit(t: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t, "kind": kind, "detail": detail})

    def drain_faults(start: int) -> None:
        if not collect_trace:
            return
        for when, kind in mon.fault_log[start:]:
            trace.append({"t": when, "kind": "fault", "detail": kind})

    exchanges = 0
    forwarded = 0
    blocked = 0
    functional_requests = 0
    reboots = 0
    rule_updates = 0
    rule_reloads = 0
    negatives = 0
    positives = 0
    nrc_hist: dict[int, int] = {}
    deny_rule_hist: dict[str, int] = {}
    sid_hist: dict[tuple[object, ...], list[int]] = {}
    last_phase = ""
    phase_seen: set[str] = set()
    last_reboot_t: int | None = None
    last_update_t: int | None = None

    for step in sched.steps:
        if step.phase not in phases:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            emit(step.t, "phase", step.phase)
            phase_seen.add(step.phase)
        active = switches if f_start <= step.t < f_end else EMPTY_FAULTS
        if step.op == "reboot":
            fw.faults = active
            ref.reboot()
            fw.reboot()
            reboots += 1
            last_reboot_t = step.t
            emit(
                step.t,
                "reboot",
                f"{step.name} rules_loaded={bool(fw.rule_table)}",
            )
            continue
        if step.op == "rule_update":
            fw.faults = active
            ok_ref = ref.apply_rule_bundle(vendor_bundle())
            ok_fw = fw.apply_rule_bundle(vendor_bundle())
            rule_updates += 1
            last_update_t = step.t
            emit(
                step.t,
                "rule_update",
                f"{step.name} ref={ok_ref} fw={ok_fw}",
            )
            continue
        if step.op == "rule_reload":
            fw.faults = active
            ref.apply_rule_bundle(golden_bundle())
            fw.apply_rule_bundle(golden_bundle())
            rule_reloads += 1
            last_update_t = step.t
            emit(step.t, "rule_reload", step.name)
            continue
        if step.req is None:
            continue

        fw.faults = active
        req = step.req
        sid = req.sid
        sid_count = _sid_window_count(sid_hist, req, step.t)
        session_before = ref.session
        ref_dec = ref.submit(req, step.t)
        act_dec = fw.submit(req, step.t)
        exchanges += 1
        if req.dst == DST_FUNC:
            functional_requests += 1

        mismatch = (
            ref_dec.allowed != act_dec.allowed
            or ref_dec.response != act_dec.response
            or ref_dec.forwarded != act_dec.forwarded
        )
        specific: str | None = None
        if mismatch:
            reboot_age = (
                step.t - last_reboot_t if last_reboot_t is not None else None
            )
            update_age = (
                step.t - last_update_t if last_update_t is not None else None
            )
            specific = classify_mismatch(
                sid=sid,
                session=session_before,
                ref_rule=ref_dec.rule,
                ref_response=ref_dec.response,
                act_response=act_dec.response,
                act_allowed=act_dec.allowed,
                reboot_age_ms=reboot_age,
                update_age_ms=update_age,
                sid_count_in_window=sid_count,
            )
        evaluated = set(ref_dec.checked)
        if ref_dec.response[:1] == b"\x7f" or act_dec.response[:1] == b"\x7f":
            evaluated.add(str(DOMAIN_ORDER[-1]))
        converged = (
            ref_dec.allowed == act_dec.allowed
            and ref_dec.response == act_dec.response
            and ref_dec.forwarded == act_dec.forwarded
            and ref.state_key() == fw.state_key()
            and ref.backend.state_key() == fw.backend.state_key()
        )
        log_before = len(mon.fault_log)
        mon.checkpoint(step.t, evaluated, mismatch, specific, converged)
        if collect_trace and _traceable(step.name):
            mark = "BLOCK" if ref_dec.denied else "BRIDGE"
            emit(
                step.t,
                "req",
                f"{step.name} -> {ref_dec.response.hex().upper()} "
                f"[{mark}:{ref_dec.rule}]",
            )
        drain_faults(log_before)

        if ref_dec.allowed:
            forwarded += 1
        else:
            blocked += 1
            deny_rule_hist[ref_dec.rule] = (
                deny_rule_hist.get(ref_dec.rule, 0) + 1
            )
        if ref_dec.response[:1] == b"\x7f" and len(ref_dec.response) >= 3:
            negatives += 1
            code = ref_dec.response[2]
            nrc_hist[code] = nrc_hist.get(code, 0) + 1
        else:
            positives += 1

    if collect_trace:
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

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
        "forwarded": forwarded,
        "blocked": blocked,
        "functional_requests": functional_requests,
        "reboots": reboots,
        "rule_updates": rule_updates,
        "rule_reloads": rule_reloads,
        "negative_responses": negatives,
        "positive_responses": positives,
        "nrc_hist": {str(k): v for k, v in sorted(nrc_hist.items())},
        "deny_rule_hist": dict(sorted(deny_rule_hist.items())),
        "audit_blocked": fw.audit_blocked,
        "audit_logged": fw.audit_logged,
        "audit_gap": fw.audit_blocked - fw.audit_logged,
        "rejected_updates_ref": ref.rejected_updates,
        "rule_digest_end": fw.rule_digest(),
        "ref_rule_digest_end": ref.rule_digest(),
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
        "forwarded": raw["forwarded"],
        "blocked": raw["blocked"],
        "reboots": raw["reboots"],
        "rule_updates": raw["rule_updates"],
        "rule_reloads": raw["rule_reloads"],
        "audit_blocked": raw["audit_blocked"],
        "audit_logged": raw["audit_logged"],
        "rule_digest_end": raw["rule_digest_end"],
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
        "forwarded": _stats([r["forwarded"] for r in results]),
        "blocked": _stats([r["blocked"] for r in results]),
        "functional_requests": _stats(
            [r["functional_requests"] for r in results]
        ),
        "reboots": _stats([r["reboots"] for r in results]),
        "rule_updates": _stats([r["rule_updates"] for r in results]),
        "rule_reloads": _stats([r["rule_reloads"] for r in results]),
        "negative_responses": _stats(
            [r["negative_responses"] for r in results]
        ),
        "positive_responses": _stats(
            [r["positive_responses"] for r in results]
        ),
        "nrc_hist": results[0]["nrc_hist"] if results else {},
        "deny_rule_hist": results[0]["deny_rule_hist"] if results else {},
        "checkpoints": _stats([r["checkpoints"] for r in results]),
        "audit_blocked": _stats([r["audit_blocked"] for r in results]),
        "audit_logged": _stats([r["audit_logged"] for r in results]),
        "audit_gap_total": audit_gap_total,
        "audit_dropped_trials": audit_dropped_trials,
        "rule_digest_end": (
            results[0]["rule_digest_end"] if results else ""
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
        for rule, count in r["deny_rule_hist"].items():
            rule_total[rule] = rule_total.get(rule, 0) + count

    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "exchanges_total": _tot("exchanges"),
        "forwarded_total": _tot("forwarded"),
        "blocked_total": _tot("blocked"),
        "functional_total": _tot("functional_requests"),
        "reboots_total": _tot("reboots"),
        "rule_updates_total": _tot("rule_updates"),
        "rule_reloads_total": _tot("rule_reloads"),
        "negative_responses_total": _tot("negative_responses"),
        "positive_responses_total": _tot("positive_responses"),
        "audit_gap_total": _tot("audit_gap"),
        "exchanges_per_trial": _per_trial("exchanges"),
        "checkpoints_per_trial": _per_trial("checkpoints"),
        "event_count_total": _tot("event_count"),
        "nrc_hist_total": dict(sorted(nrc_total.items())),
        "deny_rule_hist_total": dict(sorted(rule_total.items())),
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
        "forwarded_total": 0,
        "blocked_total": 0,
        "functional_total": 0,
        "reboots_total": 0,
        "rule_updates_total": 0,
        "rule_reloads_total": 0,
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
        for rule, count in summary["deny_rule_hist_total"].items():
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
    totals["deny_rule_hist_total"] = dict(sorted(rule_total.items()))
    return {"families": families, **totals}


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vectors() -> dict[str, Any]:
    return {
        "ports": list(PORT_NAMES),
        "trusted_sources": sorted(TRUSTED_SOURCES),
        "src_oem": SRC_OEM,
        "src_forged": SRC_FORGED,
        "src_ext": SRC_EXT,
        "dst_ecm": DST_ECM,
        "dst_func": DST_FUNC,
        "default_whitelist": sorted(DEFAULT_WHITELIST),
        "extended_whitelist": sorted(EXTENDED_WHITELIST),
        "programming_whitelist": sorted(PROGRAMMING_WHITELIST),
        "blacklist": sorted(BLACKLIST),
        "security_required": sorted(SECURITY_REQUIRED),
        "functional_allowed": sorted(FUNCTIONAL_ALLOWED),
        "vendor_sid": VENDOR_SID,
        "rule_table_capacity": RULE_TABLE_CAPACITY,
        "rate_window_ms": RATE_WINDOW_MS,
        "rate_limit": RATE_LIMIT,
        "tick_ms": TICK_MS,
        "req_gap_ms": REQ_GAP_MS,
        "burst_gap_ms": BURST_GAP_MS,
        "boot_delay_ms": BOOT_DELAY_MS,
        "idle_after_burst_ms": IDLE_AFTER_BURST_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "reboot_load_window_ms": REBOOT_LOAD_WINDOW_MS,
        "update_window_ms": UPDATE_WINDOW_MS,
    }


def _rule_vectors() -> dict[str, Any]:
    table = golden_rule_table()
    rows = [
        {
            "slot": r.slot,
            "name": r.name,
            "kind": r.kind,
            "session": r.session,
            "mask": sorted(r.mask),
        }
        for r in table
    ]
    vendor = vendor_bundle()
    return {
        "golden_digest": GOLDEN_TABLE_DIGEST,
        "golden_capacity": len(table),
        "golden_rows": rows,
        "vendor_len": len(vendor),
        "vendor_last_name": vendor[-1].name,
        "vendor_last_slot": vendor[-1].slot,
        "vendor_last_session": vendor[-1].session,
        "vendor_last_mask": sorted(vendor[-1].mask),
    }


def _seed_vectors() -> dict[str, str]:
    seed = seed_for(BASE_SEED, 0)
    return {
        "seed": f"{seed:08X}",
        "key": f"{derive_key(seed):08X}",
        "wrong_key": f"{derive_key(seed ^ 0x01):08X}",
    }


def _probe_vectors(trial_seed: int) -> list[dict[str, str]]:
    """기준 방화벽의 표식 프로브 요청→응답 고정 벡터."""
    ref = DiagFirewall(trial_seed)
    rows: list[dict[str, str]] = []
    for step in _BASE_SCHEDULE.steps:
        if step.op == "reboot":
            ref.reboot()
            continue
        if step.op == "rule_update":
            ref.apply_rule_bundle(vendor_bundle())
            continue
        if step.op == "rule_reload":
            ref.apply_rule_bundle(golden_bundle())
            continue
        if step.req is None:
            continue
        req = step.req
        dec = ref.submit(req, step.t)
        if not step.vector:
            continue
        rows.append(
            {
                "name": step.name,
                "port": req.port,
                "src": f"0x{req.src:03X}",
                "dst": f"0x{req.dst:03X}",
                "data": req.data.hex().upper(),
                "resp": dec.response.hex().upper(),
                "rule": dec.rule,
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
    first_reboot = next(
        (ev for ev in trace_events if ev["kind"] == "reboot"), None
    )
    first_rule_update = next(
        (ev for ev in trace_events if ev["kind"] == "rule_update"), None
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
        "rules": _rule_vectors(),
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
            "first_reboot": first_reboot,
            "first_rule_update": first_rule_update,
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
        "burst_gap_ms": BURST_GAP_MS,
        "boot_delay_ms": BOOT_DELAY_MS,
        "idle_after_burst_ms": IDLE_AFTER_BURST_MS,
        "rate_window_ms": RATE_WINDOW_MS,
        "rate_limit": RATE_LIMIT,
        "reboot_load_window_ms": REBOOT_LOAD_WINDOW_MS,
        "update_window_ms": UPDATE_WINDOW_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "sim_end_ms": SIM_END_MS,
        "rule_table_capacity": RULE_TABLE_CAPACITY,
        "phase_count": len(ALL_PHASES),
        "port_count": len(PORT_NAMES),
        "session_count": 3,
        "service_count": len(SID_NAMES),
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
        "forwarded": 0,
        "blocked": 0,
        "functional_requests": 0,
        "reboots": 0,
        "rule_updates": 0,
        "rule_reloads": 0,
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
        total["forwarded"] += int(sum(r["forwarded"] for r in results))
        total["blocked"] += int(sum(r["blocked"] for r in results))
        total["functional_requests"] += int(
            sum(r["functional_requests"] for r in results)
        )
        total["reboots"] += int(sum(r["reboots"] for r in results))
        total["rule_updates"] += int(sum(r["rule_updates"] for r in results))
        total["rule_reloads"] += int(sum(r["rule_reloads"] for r in results))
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
    ap = argparse.ArgumentParser(description="차량 SW QA #19 시뮬레이션")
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
