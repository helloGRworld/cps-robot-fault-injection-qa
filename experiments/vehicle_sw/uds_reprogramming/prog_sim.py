"""차량 SW QA #18 — UDS 재프로그래밍(0x34/0x36/0x37) 결함 주입.

경로: 재프로그래밍 스케줄(명목 다운로드 → 검증 프로브 → 전원 차단 → 중단·
재전송 → 불량 이미지 → 복구 다운로드) → 기준 ECU 와 결함 ECU 를 같은 요청으로
나란히 돌리는 락스텝 비교 → 감독관(8개 도메인 불변식 감시).

  · 정상 3갈래 × 200회 — 명목 다운로드, 검증 프로브, 전원 차단·복구 흐름
  · 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회
     1. addr_out_of_range_accepted — 범위 밖 0x34 주소 수락
     2. length_out_of_range_accepted — 영역을 넘는 0x34 길이 수락
     3. alignment_violation_accepted — 정렬 위반 0x34 주소·길이 수락
     4. unauthorized_session_request — 세션·보안 게이트 없이 0x34 수락
     5. bsc_skip_accepted — 건너뛴 블록 시퀀스 카운터 수락
     6. bsc_duplicate_rejected — 중복 BSC 재전송을 73으로 거부
     7. bsc_wrap_error — 0xFF 뒤 0x00 대신 0x01 기대
     8. max_block_length_exceeded — maxNumberOfBlockLength 초과 블록 수락
     9. resend_after_abort_mismatch — 73 뒤 재전송 블록 오프셋 어긋남
    10. transfer_exit_early_accepted — 미완 전송 0x37 조기 수락
    11. checksum_fail_accepted — CRC 불일치 이미지 0x37 수락
    12. flash_write_bitflip_undetected — 쓰기 비트 반전을 버퍼 CRC로 통과
    13. power_loss_incomplete_flag_missing — 전원 차단 뒤 미완 플래그 누락
    14. nrc_mapping_error — 부정 응답 코드 매핑 오답(31→12·73→22)
    15. erase_wear_unobservable — 지우기 마모 4배(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 차량·ECU·부트로더·플래시 메모리·상용 진단기가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/uds_reprogramming/prog_sim.py \\
        --json reports/vehicle-sw-reprog18/run.json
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

from experiments.vehicle_sw.uds_reprogramming.prog_model import (
    ALFID_4_4,
    ALIGN,
    ANOMALY_LATCH_MS,
    APP_BASE,
    APP_END,
    APP_SIZE,
    BASE_SEED,
    BITFLIP_BLOCK,
    BITFLIP_OFFSET,
    BLOCK_SLOT_MS,
    BOOT_BASE,
    BOOT_DELAY_MS,
    BOOT_SIZE,
    BSC_WRAP_FROM,
    BSC_WRAP_TO,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERASE_BUDGET,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    MAX_BLOCK_DATA,
    MAX_BLOCK_LENGTH,
    MAX_BLOCKS,
    NRC_WRONG_BLOCK_SEQUENCE_COUNTER,
    POWER_CYCLE_MS,
    REQ_GAP_MS,
    SID_ECU_RESET,
    SID_REQUEST_DOWNLOAD,
    SID_REQUEST_TRANSFER_EXIT,
    SID_ROUTINE_CONTROL,
    SID_TRANSFER_DATA,
    SMALL_BLOCKS,
    SMALL_SIZE,
    TICK_MS,
    WEAR_MULTIPLIER,
    ProgrammingEcu,
    ReprogMonitor,
    SplitMix64,
    bsc_sequence,
    classify_mismatch,
    corrupt_image,
    derive_key,
    fault_code_hex,
    image_crc_hex,
    make_image,
    req_download,
    req_erase,
    req_exit,
    req_key,
    req_reset,
    req_seed,
    req_session,
    req_transfer,
    seed_for,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #18: UDS 재프로그래밍 흐름 제어·주소 검증"
EXPERIMENT = "vehicle_sw/uds_reprogramming"

ALL_PHASES: tuple[str, ...] = (
    "nominal",
    "probes",
    "powerloss",
    "abort_resume",
    "badimage",
    "recovery",
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_nominal_download",
    "normal_validation_probes",
    "normal_recovery_flows",
)

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_nominal_download": ("nominal",),
    "normal_validation_probes": ("probes",),
    "normal_recovery_flows": (
        "powerloss",
        "abort_resume",
        "badimage",
        "recovery",
    ),
}

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_nominal_download": (
        "명목 다운로드(지우기 → 0x34 → 256블록 · 재전송 1회 → 0x37 → 리셋)"
    ),
    "normal_validation_probes": (
        "검증 프로브 17개(주소·길이·정렬·세션·보안·형식·BSC·길이·조기 0x37)"
    ),
    "normal_recovery_flows": (
        "전원 차단 복구 · 중단·재전송 · 불량 이미지 거부 · 복구 다운로드"
    ),
}

#: 시나리오 결함 창 — 기준 스케줄의 구간 경계에서 읽는다.


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


# ── 스케줄(단계 목록) ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """재프로그래밍 스케줄의 한 단계 — 요청·전원 차단/투입·부팅 관측."""

    t: int
    op: str  # "req" | "power_off" | "power_on" | "boot"
    phase: str
    name: str
    req: bytes = b""


@dataclass(frozen=True)
class Schedule:
    """한 시행의 전체 스케줄과 구간 경계."""

    steps: tuple[Step, ...]
    phases: dict[str, tuple[int, int]]
    probe_mid: int
    sim_end: int


class _Builder:
    """스케줄 커서 — 시간 t 를 앞으로 밀며 단계를 쌓는다."""

    def __init__(self) -> None:
        self.t = 0
        self.steps: list[Step] = []
        self.phase_start: dict[str, int] = {}
        self.phase_end: dict[str, int] = {}

    def begin(self, phase: str) -> None:
        self.phase_start[phase] = self.t

    def end(self, phase: str) -> None:
        self.phase_end[phase] = self.t

    def req(self, phase: str, name: str, req: bytes) -> int:
        t = self.t
        self.steps.append(Step(t, "req", phase, name, req))
        self.t += REQ_GAP_MS
        return t

    def block(self, phase: str, name: str, bsc: int, data: bytes) -> int:
        t = self.t
        self.steps.append(
            Step(t, "req", phase, name, req_transfer(bsc, data))
        )
        self.t += BLOCK_SLOT_MS
        return t

    def event(self, op: str, phase: str, name: str) -> int:
        t = self.t
        self.steps.append(Step(t, op, phase, name))
        return t


def build_schedule(trial_seed: int) -> Schedule:
    """고정 시드로 한 시행의 스케줄(명목 → 프로브 → 전원 차단 → …)을 만든다."""
    image = make_image(APP_SIZE, trial_seed)
    bad_image = corrupt_image(
        make_image(SMALL_SIZE, trial_seed ^ 0x00BA_D1A6)
    )
    blocks = tuple(
        image[i * MAX_BLOCK_DATA:(i + 1) * MAX_BLOCK_DATA]
        for i in range(MAX_BLOCKS)
    )
    bad_blocks = tuple(
        bad_image[i * MAX_BLOCK_DATA:(i + 1) * MAX_BLOCK_DATA]
        for i in range(SMALL_BLOCKS)
    )

    b = _Builder()
    unlock_key = derive_key(seed_for(trial_seed, 0))

    def security_pair(phase: str, prefix: str) -> None:
        b.req(phase, f"{prefix}:rearm:27_01", req_seed())
        b.req(phase, f"{prefix}:rearm:27_02", req_key(unlock_key))

    def rearm(phase: str, prefix: str) -> None:
        b.req(phase, f"{prefix}:rearm:10_01", req_session(1))
        b.req(phase, f"{prefix}:rearm:10_02", req_session(2))
        security_pair(phase, f"{prefix}:rearm")

    # ── 1. 명목 다운로드 ────────────────────────────────────────────────────
    b.begin("nominal")
    b.req("nominal", "nom:session", req_session(2))
    security_pair("nominal", "nom")
    b.req("nominal", "nom:erase", req_erase())
    b.req("nominal", "nom:download", req_download(APP_BASE, APP_SIZE))
    for i in range(1, 11):
        b.block("nominal", f"nom:b{i}", bsc_sequence(i), blocks[i - 1])
    b.block("nominal", "nom:b11_wrong", 0x0C, blocks[10])
    b.block("nominal", "nom:b11_retry", 0x0B, blocks[10])
    for i in range(12, MAX_BLOCKS + 1):
        b.block("nominal", f"nom:b{i}", bsc_sequence(i), blocks[i - 1])
    b.req("nominal", "nom:exit", req_exit())
    b.req("nominal", "nom:reset", req_reset())
    b.event("boot", "nominal", "nom:boot")
    b.t += REQ_GAP_MS
    b.end("nominal")

    # ── 2. 검증 프로브 17개 ─────────────────────────────────────────────────
    b.begin("probes")
    rearm("probes", "p01")
    b.req("probes", "p01:addr_low", req_download(0x0000_F000, APP_SIZE))
    rearm("probes", "p02")
    b.req(
        "probes", "p02:len_cross", req_download(0x0001_1FE0, APP_SIZE)
    )
    rearm("probes", "p03")
    b.req("probes", "p03:len_big", req_download(APP_BASE, 0x4000))
    rearm("probes", "p04")
    b.req(
        "probes", "p04:align_addr", req_download(0x0001_0010, 0x1000)
    )
    rearm("probes", "p05")
    b.req("probes", "p05:align_len", req_download(APP_BASE, 0x1010))
    rearm("probes", "p06")
    b.req("probes", "p06:session_default", req_session(1))
    b.req("probes", "p06:download", req_download(APP_BASE, APP_SIZE))
    rearm("probes", "p07")
    b.req("probes", "p07:session_extended", req_session(3))
    b.req("probes", "p07:download", req_download(APP_BASE, APP_SIZE))
    rearm("probes", "p08")
    b.req("probes", "p08:session_default", req_session(1))
    b.req("probes", "p08:session_programming", req_session(2))
    b.req("probes", "p08:download", req_download(APP_BASE, APP_SIZE))
    probe_mid = b.t
    rearm("probes", "p09")
    b.req(
        "probes", "p09:format_truncated", bytes([0x34, 0x00, 0x44, 0, 1])
    )
    rearm("probes", "p10")
    b.req("probes", "p10:format_alfid0", bytes([0x34, 0x00, 0x00]))
    rearm("probes", "p11")
    b.req("probes", "p11:no_transfer_36", req_transfer(0x01, blocks[0]))
    rearm("probes", "p12")
    b.req("probes", "p12:no_transfer_37", req_exit())
    rearm("probes", "p13")
    b.req("probes", "p13:download", req_download(APP_BASE, APP_SIZE))
    b.block("probes", "p13:b_skip_start", 0x02, blocks[0])
    b.block("probes", "p13:b01", 0x01, blocks[0])
    rearm("probes", "p14")
    b.req("probes", "p14:download", req_download(APP_BASE, APP_SIZE))
    b.block("probes", "p14:b01", 0x01, blocks[0])
    b.block("probes", "p14:b02_too_long", 0x02, blocks[1] + b"\xee")
    b.block("probes", "p14:b02", 0x02, blocks[1])
    rearm("probes", "p15")
    b.req("probes", "p15:download", req_download(APP_BASE, APP_SIZE))
    b.block("probes", "p15:b01", 0x01, blocks[0])
    b.block("probes", "p15:b03_skip", 0x03, blocks[2])
    b.block("probes", "p15:b02", 0x02, blocks[1])
    rearm("probes", "p16")
    b.req("probes", "p16:download", req_download(APP_BASE, APP_SIZE))
    b.block("probes", "p16:b01", 0x01, blocks[0])
    b.block("probes", "p16:b01_dup", 0x01, blocks[0])
    b.block("probes", "p16:b02", 0x02, blocks[1])
    rearm("probes", "p17")
    b.req("probes", "p17:download", req_download(APP_BASE, APP_SIZE))
    b.block("probes", "p17:b01", 0x01, blocks[0])
    b.req("probes", "p17:exit_early", req_exit())
    b.end("probes")

    # ── 3. 플래시 쓰기 중 전원 차단 ─────────────────────────────────────────
    b.begin("powerloss")
    rearm("powerloss", "pl")
    b.req("powerloss", "pl:erase", req_erase())
    b.req("powerloss", "pl:download", req_download(APP_BASE, APP_SIZE))
    for i in range(1, 41):
        b.block("powerloss", f"pl:b{i}", bsc_sequence(i), blocks[i - 1])
    b.event("power_off", "powerloss", "pl:power_off")
    b.t += POWER_CYCLE_MS
    b.event("power_on", "powerloss", "pl:power_on")
    b.t += BOOT_DELAY_MS
    b.event("boot", "powerloss", "pl:boot")
    b.t += REQ_GAP_MS
    b.end("powerloss")

    # ── 4. 중단·재전송 ──────────────────────────────────────────────────────
    b.begin("abort_resume")
    rearm("abort_resume", "ar")
    b.req("abort_resume", "ar:erase", req_erase())
    b.req("abort_resume", "ar:download", req_download(APP_BASE, APP_SIZE))
    for i in range(1, 4):
        b.block("abort_resume", f"ar:b{i}", bsc_sequence(i), blocks[i - 1])
    b.block("abort_resume", "ar:b05_wrong", 0x05, blocks[4])
    b.block("abort_resume", "ar:b04_retry", 0x04, blocks[3])
    b.req("abort_resume", "ar:exit_early", req_exit())
    b.req(
        "abort_resume", "ar:session_default", req_session(1)
    )
    b.end("abort_resume")

    # ── 5. CRC 불일치 불량 이미지 ───────────────────────────────────────────
    b.begin("badimage")
    rearm("badimage", "bi")
    b.req("badimage", "bi:erase", req_erase())
    b.req("badimage", "bi:download", req_download(APP_BASE, SMALL_SIZE))
    for i in range(1, SMALL_BLOCKS + 1):
        b.block("badimage", f"bi:b{i}", bsc_sequence(i), bad_blocks[i - 1])
    b.req("badimage", "bi:exit", req_exit())
    b.req("badimage", "bi:reset", req_reset())
    b.event("boot", "badimage", "bi:boot")
    b.t += REQ_GAP_MS
    b.end("badimage")

    # ── 6. 복구 다운로드 ────────────────────────────────────────────────────
    b.begin("recovery")
    rearm("recovery", "rc")
    b.req("recovery", "rc:erase", req_erase())
    b.req("recovery", "rc:download", req_download(APP_BASE, APP_SIZE))
    for i in range(1, MAX_BLOCKS + 1):
        b.block("recovery", f"rc:b{i}", bsc_sequence(i), blocks[i - 1])
    b.req("recovery", "rc:exit", req_exit())
    b.req("recovery", "rc:reset", req_reset())
    b.event("boot", "recovery", "rc:boot")
    b.t += REQ_GAP_MS
    b.end("recovery")

    phases = {
        phase: (b.phase_start[phase], b.phase_end[phase])
        for phase in b.phase_start
    }
    return Schedule(
        steps=tuple(b.steps),
        phases=phases,
        probe_mid=probe_mid,
        sim_end=b.t,
    )


_BASE_SCHEDULE = build_schedule(BASE_SEED)
BASE_PHASES: dict[str, tuple[int, int]] = dict(_BASE_SCHEDULE.phases)
PROBE_MID: int = _BASE_SCHEDULE.probe_mid
SIM_END_MS: int = _BASE_SCHEDULE.sim_end

#: 결함 창 — 구간 경계에서 읽는다.
WIN_NOMINAL = BASE_PHASES["nominal"]
WIN_PROBES_EARLY = (BASE_PHASES["probes"][0], PROBE_MID)
WIN_PROBES_LATE = (PROBE_MID, BASE_PHASES["probes"][1])
WIN_POWERLOSS = BASE_PHASES["powerloss"]
WIN_ABORT = BASE_PHASES["abort_resume"]
WIN_BADIMAGE = BASE_PHASES["badimage"]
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
    "addr_out_of_range_accepted",
    "length_out_of_range_accepted",
    "alignment_violation_accepted",
    "unauthorized_session_request",
    "bsc_skip_accepted",
    "bsc_duplicate_rejected",
    "bsc_wrap_error",
    "max_block_length_exceeded",
    "resend_after_abort_mismatch",
    "transfer_exit_early_accepted",
    "checksum_fail_accepted",
    "flash_write_bitflip_undetected",
    "power_loss_incomplete_flag_missing",
    "nrc_mapping_error",
    "erase_wear_unobservable",
)

SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="addr_out_of_range_accepted",
        label="범위 밖 0x34 주소 수락",
        family="address",
        description=(
            "검증 프로브 1(1,000 ms 대역)에서 0x34 에 부트로더 영역 주소 "
            "0x0000_F000 을 보낸다. 기준 ECU 는 7F 34 31(requestOutOfRange)을 "
            "돌려주지만 결함 ECU 는 주소 범위 검사를 건너뛰어 74 20 00 22로 "
            "수락하고 전송 상태를 연다. 다음 0x34 프로브가 정상 거부를 "
            "돌려주며 ADDRESS 래치가 풀린다."
        ),
        switches=("addr_range_skip",),
        fault_start_ms=WIN_PROBES_EARLY[0],
        fault_end_ms=WIN_PROBES_EARLY[1],
        expected_reasons=("addr_out_of_range_accepted",),
        expected_affected=("ADDRESS",),
    ),
    ScenarioSpec(
        key="length_out_of_range_accepted",
        label="영역을 넘는 0x34 길이 수락",
        family="address",
        description=(
            "검증 프로브 2·3 에서 주소 끝을 넘거나(0x0001_1FE0 + 0x2000) "
            "영역 크기를 넘는(0x0001_0000 + 0x4000) 길이를 보낸다. 기준은 "
            "7F 34 31, 결함 ECU 는 길이 범위 검사를 건너뛰어 수락한다. "
            "다음 정렬 프로브가 정상 거부를 돌려주며 복구된다."
        ),
        switches=("length_range_skip",),
        fault_start_ms=WIN_PROBES_EARLY[0],
        fault_end_ms=WIN_PROBES_EARLY[1],
        expected_reasons=("length_out_of_range_accepted",),
        expected_affected=("ADDRESS",),
    ),
    ScenarioSpec(
        key="alignment_violation_accepted",
        label="정렬 위반 0x34 주소·길이 수락",
        family="address",
        description=(
            "검증 프로브 4·5 에서 32바이트 정렬을 어긴 주소(0x0001_0010)와 "
            "길이(0x1010)를 보낸다. 기준은 7F 34 31, 결함 ECU 는 정렬 검사를 "
            "건너뛰어 수락한다. 다음 세션 게이트 프로브가 정상 거부를 "
            "돌려주며 복구된다."
        ),
        switches=("align_skip",),
        fault_start_ms=WIN_PROBES_EARLY[0],
        fault_end_ms=WIN_PROBES_EARLY[1],
        expected_reasons=("alignment_violation_accepted",),
        expected_affected=("ADDRESS",),
    ),
    ScenarioSpec(
        key="unauthorized_session_request",
        label="세션·보안 게이트 없이 0x34 수락",
        family="access",
        description=(
            "검증 프로브 6·7·8 에서 기본 세션(7F 34 7F 기대), 확장 세션"
            "(7F 34 7F 기대), 프로그래밍 세션이지만 잠금 상태(7F 34 33 기대)"
            "에서 0x34 를 보낸다. 결함 ECU 는 세션·보안 검사를 건너뛰고 세 "
            "요청을 모두 74로 수락한다. 다음 형식 프로브가 정상 거부를 "
            "돌려주며 ACCESS 래치가 풀린다."
        ),
        switches=("access_gate_skip",),
        fault_start_ms=WIN_PROBES_EARLY[0],
        fault_end_ms=WIN_PROBES_EARLY[1],
        expected_reasons=("unauthorized_session_request",),
        expected_affected=("ACCESS",),
    ),
    ScenarioSpec(
        key="bsc_skip_accepted",
        label="건너뛴 블록 시퀀스 카운터 수락",
        family="bsc",
        description=(
            "검증 프로브 13·15 에서 첫 블록을 BSC 0x02로 보내거나(기대 "
            "0x01) 0x01 뒤에 0x03을 보낸다(기대 0x02). 기준은 7F 36 73, "
            "결함 ECU 는 건너뛴 카운터를 그대로 받아 76으로 답하고 데이터를 "
            "씁니다. 다음 정상 블록과 정상 카운터 검사에서 복구된다."
        ),
        switches=("bsc_skip_allow",),
        fault_start_ms=WIN_PROBES_LATE[0],
        fault_end_ms=WIN_PROBES_LATE[1],
        expected_reasons=("bsc_skip_accepted",),
        expected_affected=("BSC",),
    ),
    ScenarioSpec(
        key="bsc_duplicate_rejected",
        label="중복 BSC 재전송을 73으로 거부",
        family="bsc",
        description=(
            "검증 프로브 16 에서 블록 1(BSC 0x01)을 같은 데이터로 한 번 더 "
            "보낸다. 기준 규칙은 직전과 같은 BSC 를 재전송으로 보고 76 01"
            "(쓰기 없음)로 응답하지만, 결함 ECU 는 7F 36 73으로 거부한다. "
            "이어지는 정상 블록 0x02 수락에서 복구된다."
        ),
        switches=("bsc_dup_reject",),
        fault_start_ms=WIN_PROBES_LATE[0],
        fault_end_ms=WIN_PROBES_LATE[1],
        expected_reasons=("bsc_duplicate_rejected",),
        expected_affected=("BSC",),
    ),
    ScenarioSpec(
        key="bsc_wrap_error",
        label="BSC 래핑 오류(0xFF 뒤 0x00 대신 0x01)",
        family="bsc",
        description=(
            "명목 다운로드 256번째 블록에서 카운터가 0xFF 다음 0x00으로 "
            "래핑된다. 기준 ECU 는 76 00으로 수락하지만, 결함 ECU 는 다음 "
            "카운터를 0x01로 기대해 7F 36 73으로 거부한다. 그 결과 0x37 도 "
            "24로 거부되고 부팅도 부트로더로 남는다. 결함 창이 끝난 뒤 "
            "복구 다운로드의 지우기에서 상태가 수렴하며 래치가 풀린다."
        ),
        switches=("bsc_wrap_expect_01",),
        fault_start_ms=WIN_NOMINAL[0],
        fault_end_ms=WIN_NOMINAL[1],
        expected_reasons=("bsc_wrap_error",),
        expected_affected=("BSC",),
    ),
    ScenarioSpec(
        key="max_block_length_exceeded",
        label="maxNumberOfBlockLength 초과 블록 수락",
        family="length",
        description=(
            "검증 프로브 14 에서 데이터 33바이트(요청 35 > 0x34 응답의 "
            "maxNumberOfBlockLength 0x22=34)를 보낸다. 기준은 7F 36 13, "
            "결함 ECU 는 길이 검사를 건너뛰어 76 02로 수락하고 33바이트를 "
            "씁니다. 다음 정상 블록과 지우기에서 복구된다."
        ),
        switches=("maxlen_skip",),
        fault_start_ms=WIN_PROBES_LATE[0],
        fault_end_ms=WIN_PROBES_LATE[1],
        expected_reasons=("max_block_length_exceeded",),
        expected_affected=("LENGTH",),
    ),
    ScenarioSpec(
        key="resend_after_abort_mismatch",
        label="73 뒤 재전송 블록 오프셋 어긋남",
        family="data",
        description=(
            "중단·재전송 구간에서 블록 1~3 뒤 잘못된 BSC 0x05를 보내 "
            "7F 36 73을 받고, 올바른 BSC 0x04로 블록 4를 다시 보낸다. "
            "기준 ECU 는 오프셋 96에 쓰지만 결함 ECU 는 현재 오프셋에 "
            "블록 길이만큼 더한 128(다음 블록 자리)에 씁니다. 응답은 76 04로 "
            "같아 플래시 내용이 이미지와 어긋난 것으로만 잡힌다."
        ),
        switches=("resend_offset",),
        fault_start_ms=WIN_ABORT[0],
        fault_end_ms=WIN_ABORT[1],
        expected_reasons=("resend_offset_mismatch",),
        expected_affected=("DATA",),
    ),
    ScenarioSpec(
        key="transfer_exit_early_accepted",
        label="미완 전송 0x37 조기 수락",
        family="flow",
        description=(
            "검증 프로브 17 에서 블록 1(32바이트)만 받은 상태로 0x37 "
            "RequestTransferExit 를 보낸다. 기준은 받은 양과 요청한 양이 "
            "달라 7F 37 24, 결함 ECU 는 완료 여부를 보지 않고 77로 수락하고 "
            "전송 상태를 닫는다. 다음 0x37 점검에서 복구된다."
        ),
        switches=("exit_early_allow",),
        fault_start_ms=WIN_PROBES_LATE[0],
        fault_end_ms=WIN_PROBES_LATE[1],
        expected_reasons=("transfer_exit_early_accepted",),
        expected_affected=("FLOW",),
    ),
    ScenarioSpec(
        key="checksum_fail_accepted",
        label="CRC 불일치 이미지 0x37 수락",
        family="data",
        description=(
            "불량 이미지 구간에서 마지막 CRC 바이트를 1비트 반전한 256바이트 "
            "이미지(8블록)를 내려 쓰고 0x37 을 보낸다. 기준 ECU 는 CRC-32 가 "
            "맞지 않아 7F 37 72, 결함 ECU 는 검사를 건너뛰고 77로 수락하며 "
            "app_valid 를 켜 다음 부팅까지 app 으로 올린다. 결함 창이 끝난 "
            "복구 구간의 지우기에서 수렴·복구된다."
        ),
        switches=("crc_skip",),
        fault_start_ms=WIN_BADIMAGE[0],
        fault_end_ms=WIN_BADIMAGE[1],
        expected_reasons=("checksum_fail_accepted",),
        expected_affected=("DATA",),
    ),
    ScenarioSpec(
        key="flash_write_bitflip_undetected",
        label="쓰기 비트 반전을 버퍼 CRC로 통과",
        family="data",
        description=(
            "명목 다운로드 100번째 블록을 쓸 때 첫 바이트의 1비트를 뒤집어 "
            "플래시에 씁니다. 0x37 의 CRC 는 플래시에서 읽지 않고 수신 버퍼로 "
            "계산해 77로 통과하므로 응답만으로는 보이지 않고, 감독관의 플래시 "
            "대조로만 잡힌다. 결함 창이 끝나 추후 지우기에서 플래시가 같은 "
            "값이 되며 복구된다."
        ),
        switches=("bitflip_block100",),
        fault_start_ms=WIN_NOMINAL[0],
        fault_end_ms=WIN_NOMINAL[1],
        expected_reasons=("flash_write_bitflip_undetected",),
        expected_affected=("DATA",),
    ),
    ScenarioSpec(
        key="power_loss_incomplete_flag_missing",
        label="전원 차단 뒤 미완 플래그 누락",
        family="nvm",
        description=(
            "전원 차단 구간에서 지우기가 app_valid=False · prog_in_progress"
            "=True 를 세우지 않는다(직전 명목 다운로드가 남긴 app_valid=True "
            "그대로). 40블록(1,280바이트)을 쓰던 중 400 ms 전원을 끊고 다시 "
            "넣는다. 기준은 부트로더로 남지만 결함 ECU 는 부분 이미지를 "
            "app 으로 부팅한다. 결함 창이 끝난 다음 지우기에서 상태가 "
            "수렴하고, 불량 이미지 구간의 부팅 관측에서 래치가 풀린다."
        ),
        switches=("incomplete_flag_skip",),
        fault_start_ms=WIN_POWERLOSS[0],
        fault_end_ms=WIN_POWERLOSS[1],
        expected_reasons=("incomplete_flag_missing",),
        expected_affected=("NVM",),
    ),
    ScenarioSpec(
        key="nrc_mapping_error",
        label="부정 응답 코드 매핑 오답",
        family="nrc",
        description=(
            "검증 프로브 1~5 구간에서 부정 응답 코드를 뒤바꾼다 — "
            "requestOutOfRange 0x31 대신 0x12, wrongBlockSequenceCounter "
            "0x73 대신 0x22. 기준과 결함 모두 부정 응답이지만 코드가 달라 "
            "NRC 도메인으로만 잡히고, 코드가 바뀌지 않는 프로브(7F·33)가 "
            "정상 응답하며 복구된다."
        ),
        switches=("nrc_swap",),
        fault_start_ms=WIN_PROBES_EARLY[0],
        fault_end_ms=WIN_PROBES_EARLY[1],
        expected_reasons=("nrc_mapping_error",),
        expected_affected=("NRC",),
    ),
    ScenarioSpec(
        key="erase_wear_unobservable",
        label="지우기 마모 4배(의도된 한계)",
        family="wear",
        description=(
            "지우기 루틴 1회를 마모 4회로 계상한다. 한 시행의 지우기는 5회"
            "라 마모가 5 → 20 으로 불어나 예산 16을 넘지만, 응답·플래시·"
            "부팅 판정이 모두 기준과 같아 감독관의 8개 도메인에는 아무 "
            "관측도 남지 않는다."
        ),
        switches=("wear_amplify",),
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


def _stats(values: Sequence[float]) -> dict[str, float] | None:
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
    """추적에 남길 요청 — 재장전·세부 블록은 빼고 주요 단계만."""
    if ":rearm:" in name:
        return False
    if ":b" in name:
        return name.endswith((":b1", ":b40", ":b256"))
    return True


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
    ref = ProgrammingEcu(seed)
    ecu = ProgrammingEcu(seed)
    mon = ReprogMonitor()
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
    blocks_ok = 0
    block_dups = 0
    erases = 0
    resets = 0
    boots = 0
    power_cycles = 0
    negatives = 0
    positives = 0
    nrc_hist: dict[int, int] = {}
    awaiting_resend = False
    last_phase = ""
    phase_seen: set[str] = set()

    for step in sched.steps:
        if step.phase not in phases:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            emit(
                step.t,
                "phase",
                step.phase,
            )
            phase_seen.add(step.phase)
        active = switches if f_start <= step.t < f_end else EMPTY_FAULTS
        ecu.faults = active
        if step.op == "req":
            req = step.req
            sid = req[0]
            tr = ref.transfer
            ref_bsc_next = (
                tr.bsc_next
                if sid == SID_TRANSFER_DATA and tr is not None
                else None
            )
            ref_last = (
                tr.last_accepted
                if sid == SID_TRANSFER_DATA and tr is not None
                else None
            )
            expected = ref.request(req)
            ref_rule = ref.last_rule
            actual = ecu.request(req)
            exchanges += 1
            was_resend = awaiting_resend and sid == SID_TRANSFER_DATA
            ref_dup = (
                sid == SID_TRANSFER_DATA
                and expected[:1] == b"\x76"
                and ref_last is not None
                and len(req) >= 2
                and req[1] == ref_last
            )
            mismatch = expected != actual
            specific: str | None = None
            if mismatch:
                specific = classify_mismatch(
                    sid, expected, actual, ref_rule, ref_bsc_next, ref_dup
                )
            evaluated: set[str] = set()
            if sid == SID_REQUEST_DOWNLOAD:
                evaluated.update(("ACCESS", "ADDRESS"))
            elif sid == SID_TRANSFER_DATA:
                evaluated.update(("BSC", "LENGTH"))
            elif sid == SID_REQUEST_TRANSFER_EXIT:
                evaluated.add("FLOW")
            if expected[0] == 0x7F or actual[0] == 0x7F:
                evaluated.add("NRC")
            flash_equal = ref.flash == ecu.flash
            if sid in (
                SID_TRANSFER_DATA,
                SID_REQUEST_TRANSFER_EXIT,
                SID_ROUTINE_CONTROL,
            ):
                evaluated.add("DATA")
                if not flash_equal and not mismatch:
                    mismatch = True
                    specific = (
                        "resend_offset_mismatch"
                        if was_resend
                        else "flash_write_bitflip_undetected"
                    )
            converged = (
                expected == actual
                and flash_equal
                and ref.state_key() == ecu.state_key()
            )
            log_before = len(mon.fault_log)
            mon.checkpoint(
                step.t, evaluated, mismatch, specific, converged
            )
            if collect_trace and _traceable(step.name):
                emit(
                    step.t,
                    "req",
                    f"{step.name} -> {expected.hex().upper()}",
                )
            drain_faults(log_before)
            # 기준 ECU 응답 기준 카운터
            if expected[0] == 0x7F:
                negatives += 1
                code = expected[2]
                nrc_hist[code] = nrc_hist.get(code, 0) + 1
            else:
                positives += 1
            if sid == SID_TRANSFER_DATA and expected[0] == 0x76:
                if ref_dup:
                    block_dups += 1
                else:
                    blocks_ok += 1
            if sid == SID_ROUTINE_CONTROL and expected[0] == 0x71:
                erases += 1
            if sid == SID_ECU_RESET and expected[0] == 0x51:
                resets += 1
            if sid == SID_TRANSFER_DATA:
                awaiting_resend = (
                    expected[0] == 0x7F
                    and expected[2] == NRC_WRONG_BLOCK_SEQUENCE_COUNTER
                )
            elif sid == SID_REQUEST_DOWNLOAD:
                awaiting_resend = False
        elif step.op == "power_off":
            ref.power_off()
            ecu.power_off()
            power_cycles += 1
            emit(step.t, "power", "power_off")
        elif step.op == "power_on":
            ref.power_on()
            ecu.power_on()
            emit(step.t, "power", "power_on")
        elif step.op == "boot":
            boots += 1
            mismatch = ref.boot_mode != ecu.boot_mode
            converged = (
                ref.flash == ecu.flash
                and ref.state_key() == ecu.state_key()
            )
            log_before = len(mon.fault_log)
            mon.checkpoint(
                step.t,
                {"NVM"},
                mismatch,
                "incomplete_flag_missing" if mismatch else None,
                converged,
            )
            emit(
                step.t,
                "boot",
                f"{step.name} ref={ref.boot_mode} "
                f"ecu={ecu.boot_mode}",
            )
            drain_faults(log_before)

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
        "blocks_ok": blocks_ok,
        "block_dups": block_dups,
        "erases": erases,
        "resets": resets,
        "boots": boots,
        "power_cycles": power_cycles,
        "negative_responses": negatives,
        "positive_responses": positives,
        "nrc_hist": {
            str(k): v for k, v in sorted(nrc_hist.items())
        },
        "erase_wear": ecu.wear,
        "wear_over_budget": ecu.wear > ERASE_BUDGET,
        "flash_digest": hashlib.sha256(bytes(ecu.flash)).hexdigest()[:16],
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
        "selected": raw["selected"],
        "reason_times": raw["reason_times"],
        "fault_counts": raw["fault_counts"],
        "first_detection_latency_ms": raw["first_detection_latency_ms"],
        "detection_latency_ms": raw["detection_latency_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "affected_domains": raw["affected_domains"],
        "exchanges": raw["exchanges"],
        "blocks_ok": raw["blocks_ok"],
        "erases": raw["erases"],
        "boots": raw["boots"],
        "erase_wear": raw["erase_wear"],
        "flash_digest": raw["flash_digest"],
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
        return _stats([r[key] for r in results if r[key] is not None])

    reason_hist: dict[str, int] = {}
    for result in results:
        for reason in result["seen_reasons"]:
            reason_hist[reason] = reason_hist.get(reason, 0) + 1
    extra_reasons = sorted(
        set(reason_hist) - set(spec.expected_reasons)
    )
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
        "blocks_ok": _stats([r["blocks_ok"] for r in results]),
        "block_dups": _stats([r["block_dups"] for r in results]),
        "erases": _stats([r["erases"] for r in results]),
        "resets": _stats([r["resets"] for r in results]),
        "boots": _stats([r["boots"] for r in results]),
        "power_cycles": _stats([r["power_cycles"] for r in results]),
        "negative_responses": _stats(
            [r["negative_responses"] for r in results]
        ),
        "positive_responses": _stats(
            [r["positive_responses"] for r in results]
        ),
        "nrc_hist": results[0]["nrc_hist"] if results else {},
        "checkpoints": _stats([r["checkpoints"] for r in results]),
        "erase_wear": _stats([r["erase_wear"] for r in results]),
        "wear_over_budget": sum(
            1 for r in results if r["wear_over_budget"]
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
    for r in results:
        for code, count in r["nrc_hist"].items():
            nrc_total[code] = nrc_total.get(code, 0) + count

    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "exchanges_total": _tot("exchanges"),
        "blocks_ok_total": _tot("blocks_ok"),
        "block_dups_total": _tot("block_dups"),
        "erases_total": _tot("erases"),
        "resets_total": _tot("resets"),
        "boots_total": _tot("boots"),
        "power_cycles_total": _tot("power_cycles"),
        "negative_responses_total": _tot("negative_responses"),
        "positive_responses_total": _tot("positive_responses"),
        "erase_wear_total": _tot("erase_wear"),
        "exchanges_per_trial": _per_trial("exchanges"),
        "checkpoints_per_trial": _per_trial("checkpoints"),
        "event_count_total": _tot("event_count"),
        "nrc_hist_total": dict(sorted(nrc_total.items())),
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
        "blocks_ok_total": 0,
        "block_dups_total": 0,
        "erases_total": 0,
        "resets_total": 0,
        "boots_total": 0,
        "power_cycles_total": 0,
        "negative_responses_total": 0,
        "positive_responses_total": 0,
        "erase_wear_total": 0,
        "event_count_total": 0,
    }
    nrc_total: dict[str, int] = {}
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
    lo, hi = wilson_interval_pct(totals["false_alarms"], totals["trials"])
    totals["false_positive_rate_pct"] = (
        round(100.0 * totals["false_alarms"] / totals["trials"], 4)
        if totals["trials"]
        else 0.0
    )
    totals["wilson95_lower_pct"] = lo
    totals["wilson95_upper_pct"] = hi
    totals["nrc_hist_total"] = dict(sorted(nrc_total.items()))
    return {"families": families, **totals}


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _memory_vectors() -> dict[str, Any]:
    return {
        "boot_base": BOOT_BASE,
        "boot_size": BOOT_SIZE,
        "app_base": APP_BASE,
        "app_end": APP_END,
        "app_size": APP_SIZE,
        "align": ALIGN,
        "max_block_data": MAX_BLOCK_DATA,
        "max_block_length": MAX_BLOCK_LENGTH,
        "alfid": ALFID_4_4,
        "max_blocks": MAX_BLOCKS,
        "small_size": SMALL_SIZE,
        "small_blocks": SMALL_BLOCKS,
        "bsc_wrap_from": BSC_WRAP_FROM,
        "bsc_wrap_to": BSC_WRAP_TO,
        "erase_budget": ERASE_BUDGET,
        "wear_multiplier": WEAR_MULTIPLIER,
        "bitflip_block": BITFLIP_BLOCK,
        "bitflip_offset": BITFLIP_OFFSET,
        "tick_ms": TICK_MS,
        "req_gap_ms": REQ_GAP_MS,
        "block_slot_ms": BLOCK_SLOT_MS,
        "boot_delay_ms": BOOT_DELAY_MS,
        "power_cycle_ms": POWER_CYCLE_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
    }


def _seed_vectors() -> dict[str, str]:
    seed = seed_for(BASE_SEED, 0)
    return {
        "seed": f"{seed:08X}",
        "key": f"{derive_key(seed):08X}",
        "wrong_key": f"{derive_key(seed ^ 0x01):08X}",
    }


def _image_vectors(trial_seed: int) -> dict[str, Any]:
    image = make_image(APP_SIZE, trial_seed)
    bad = corrupt_image(make_image(SMALL_SIZE, trial_seed ^ 0x00BA_D1A6))
    return {
        "size": APP_SIZE,
        "crc": image_crc_hex(image),
        "digest16": _digest_text(image.hex()),
        "block1_hex": image[:MAX_BLOCK_DATA].hex().upper(),
        "block100_hex": image[
            BITFLIP_OFFSET:BITFLIP_OFFSET + MAX_BLOCK_DATA
        ].hex().upper(),
        "block256_hex": image[
            (MAX_BLOCKS - 1) * MAX_BLOCK_DATA:
        ].hex().upper(),
        "bad_size": SMALL_SIZE,
        "bad_crc": image_crc_hex(bad),
        "bad_digest16": _digest_text(bad.hex()),
    }


def _probe_vectors(trial_seed: int) -> list[dict[str, str]]:
    """기준 ECU 의 프로브 요청→응답 고정 벡터(재장전 제외).

    프로브는 앞선 명목 구간의 상태(세션·보안 카운터)에 의존하므로 기준 ECU 를
    스케줄 전체에 대해 순서대로 돌린 뒤 프로브 구간의 요청만 추린다.
    """
    ref = ProgrammingEcu(trial_seed)
    rows: list[dict[str, str]] = []
    for step in _BASE_SCHEDULE.steps:
        if step.op != "req":
            continue
        resp = ref.request(step.req)
        if step.phase != "probes" or ":rearm:" in step.name:
            continue
        rows.append(
            {
                "name": step.name,
                "req": step.req.hex().upper(),
                "resp": resp.hex().upper(),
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
        "zero_n3000": list(wilson_interval_pct(0, 3000)),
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
    first_boot = next(
        (ev for ev in trace_events if ev["kind"] == "boot"), None
    )
    first_req = next(
        (ev for ev in trace_events if ev["kind"] == "req"), None
    )
    first_phase = next(
        (ev for ev in trace_events if ev["kind"] == "phase"), None
    )
    replay_raw = _simulate(trace_spec, replay_seed, inject=True)
    digest_a = _digest_of(trace_raw)
    digest_b = _digest_of(replay_raw)

    phases_vec: dict[str, Any] = {
        name: list(span) for name, span in BASE_PHASES.items()
    }
    phases_vec["probe_mid"] = PROBE_MID
    phases_vec["sim_end"] = SIM_END_MS

    return {
        "memory": _memory_vectors(),
        "phases": phases_vec,
        "seeds": _seed_vectors(),
        "image": _image_vectors(BASE_SEED),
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
            "first_boot": first_boot,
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
        "block_slot_ms": BLOCK_SLOT_MS,
        "power_cycle_ms": POWER_CYCLE_MS,
        "boot_delay_ms": BOOT_DELAY_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "sim_end_ms": SIM_END_MS,
        "probe_mid_ms": PROBE_MID,
        "max_blocks": MAX_BLOCKS,
        "blocks_per_image": MAX_BLOCKS,
        "small_blocks": SMALL_BLOCKS,
        "powerloss_blocks": 40,
        "probe_count": 17,
        "service_count": 7,
        "domain_count": len(DOMAIN_ORDER),
        "reason_count": len(FAULT_CODES),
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
        "blocks_ok": 0,
        "block_dups": 0,
        "erases": 0,
        "resets": 0,
        "boots": 0,
        "power_cycles": 0,
        "negative_responses": 0,
        "positive_responses": 0,
        "fault_events": 0,
        "wear_over_budget": 0,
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
        total["blocks_ok"] += int(sum(r["blocks_ok"] for r in results))
        total["block_dups"] += int(sum(r["block_dups"] for r in results))
        total["erases"] += int(sum(r["erases"] for r in results))
        total["resets"] += int(sum(r["resets"] for r in results))
        total["boots"] += int(sum(r["boots"] for r in results))
        total["power_cycles"] += int(
            sum(r["power_cycles"] for r in results)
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
        total["wear_over_budget"] += summary["wear_over_budget"]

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
    ap = argparse.ArgumentParser(description="차량 SW QA #18 시뮬레이션")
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
