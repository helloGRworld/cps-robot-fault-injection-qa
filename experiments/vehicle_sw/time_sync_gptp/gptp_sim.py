"""차량 SW QA #7 — 가상 차량 시간 동기화(gPTP) 결함 주입 시뮬레이션.

표준 라이브러리만으로 Grandmaster 1대 → 브리지(스위치) 1대 → ECU 4대
(ECU1_GATEWAY · ECU2_ADAS · ECU3_TELEMATICS · ECU4_BODY)를 이벤트 힙 위에서
돌린다. 각 ECU 는 로컬 오실레이터 오프셋·드리프트, Pdelay 경로 지연 측정,
gPTP 수신 포트(`GptpPort`)의 시간 동기화 감독·servo 를 가진다.

    · 정상 동기화 3갈래 × 200회 — 초기 잠금·정상 유지, Pdelay 주기 갱신,
      빠른 GM 페일오버(백업 GM 100 ms 뒤 인수) → 오탐 0 확인
    · 결함 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종
      1. sync_timeout                      대상 ECU Sync/Follow_Up 10주기 유실
      2. followup_missing                  two-step Sync 1개 뒤 Follow_Up 유실
      3. pdelay_timeout                    첫 Pdelay 응답 유실 → 150 ms 타임아웃
      4. clock_drift_excess                로컬 오실레이터 +230 ppm 드리프트
      5. asymmetric_path_delay             Sync 경로 4주기 +4 µs 비대칭 지연
      6. step_jump_forward                 잠금 뒤 로컬 시계 +5 ms 스텝
      7. step_jump_backward                잠금 뒤 로컬 시계 -3 ms 스텝
      8. timestamp_inversion               Follow_Up 원점 시각을 2 ms 뒤로
      9. domain_id_mismatch                대상 ECU 에 도메인 1 메시지 1쌍
     10. gm_failover_slow                  GM 상실 뒤 백업 GM 1.8 s 지연 인수
     11. sequence_id_dup_or_skip           같은 시퀀스 중복(100) 또는 +1 건너뜀(100)
     12. correction_field_overflow         Follow_Up 보정 필드 64비트 랩
     13. standing_asymmetry_600ns_unseen   지속 전방 +600 ns 비대칭(의도된 한계)

실제 차량·이더넷 스택·하드웨어 PTP 타임스탬핑 NIC·IEEE 802.1AS/TSN 적합성
인증 실측이 아니며, 가상 시계 상수(ms·ns·ppm)와 환경 지연은 합성 값이다.

    python3 experiments/vehicle_sw/time_sync_gptp/gptp_sim.py \\
        --json reports/vehicle-sw-gptp07/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import heapq
import json
import math
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.time_sync_gptp import gptp as F
from experiments.vehicle_sw.time_sync_gptp.gptp import (
    ANNOUNCE_DELAY_MS,
    ANNOUNCE_FIRST_MS,
    ANNOUNCE_INTERVAL_MS,
    BODY_LEN,
    BRIDGE_RESIDENCE_JITTER_NS,
    BRIDGE_RESIDENCE_NS,
    DRIFT_LIMIT_PPM,
    FAILOVER_LIMIT_MS,
    FAILOVER_MARGIN_MS,
    FLAG_TWO_STEP,
    FOLLOW_UP_DELAY_MS,
    FOLLOW_UP_TIMEOUT_MS,
    GM_BRIDGE_DELAY_NS,
    GM_EPOCH_NS,
    GM_TIMEOUT_MS,
    HEADER_LEN,
    LINK_DELAY_NS,
    LOCK_BAND_NS,
    MAX_CORRECTION_NS,
    OFFSET_ALARM_NS,
    PDELAY_INTERVAL_MS,
    PDELAY_RETRY_MS,
    PDELAY_TIMEOUT_MS,
    PDELAY_TURNAROUND_NS,
    STEP_THRESHOLD_NS,
    SYNC_INTERVAL_MS,
    SYNC_TIMEOUT_MS,
    ActionKind,
    GptpMessage,
    GptpPort,
    MessageType,
    PortStatus,
    SplitMix64,
    build_announce,
    build_follow_up,
    build_pdelay_req,
    build_pdelay_resp,
    build_pdelay_resp_follow_up,
    build_sync,
    correction_overflowed,
    correction_raw_to_ns,
    decode_message,
    encode_message,
    median,
    ns_to_correction_raw,
    wilson_upper_pct,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261231
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200
NUM_ECUS = 4
ECU_NAMES: tuple[str, ...] = (
    "ECU1_GATEWAY",
    "ECU2_ADAS",
    "ECU3_TELEMATICS",
    "ECU4_BODY",
)
ECU_CLOCK_IDS: tuple[int, ...] = tuple(
    0x00EC000100000001 + i for i in range(NUM_ECUS)
)
FAULT_TARGET = 1  # ECU2_ADAS
PRIMARY_GM_ID = 0x001B19FFFE000001
BACKUP_GM_ID = 0x001B19FFFE000002
BRIDGE_CLOCK_ID = 0x0080C2FFFE000010

FAULT_START_MS = 1_500.0
SYNC_FAULT_CYCLE_MS = 1_500.0
PDELAY_FOLLOWUP_DELAY_MS = 0.05

#: 환경 매개변수(합성 값)
INITIAL_OFFSET_LIMIT_NS = 5_000_000
NORMAL_DRIFT_LIMIT_PPM = 20.0
DRIFT_EXTRA_PPM = 230.0
STEP_FORWARD_NS = 5_000_000
STEP_BACKWARD_NS = -3_000_000
ASYM_BURST_NS = 4_000
STANDING_ASYM_NS = 600
INVERSION_BACKWARD_NS = -2_000_000
SLOW_FAILOVER_MS = 1_800.0
FAST_FAILOVER_MS = 100.0
SYNC_DROP_LAST_MS = 2_625.0
ASYM_BURST_LAST_MS = 1_875.0

NORMAL_SUITES: tuple[str, ...] = (
    "normal_initial_lock_steady",
    "normal_pdelay_refresh",
    "normal_fast_gm_failover",
)


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 하나의 계약."""

    key: str
    fault_kind: str
    description: str
    detection: str  # "detected" | "limitation"
    expected_reason: str | None


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "sync_timeout",
        "sync_timeout",
        (
            "대상 ECU 에 Sync/Follow_Up 을 10주기(1,500~2,625 ms) 유실 → "
            "1,000 ms 타임아웃·홀드오버 뒤 재잠금"
        ),
        "detected",
        "sync_timeout",
    ),
    ScenarioSpec(
        "followup_missing",
        "followup_missing",
        "two-step Sync 1개 뒤 Follow_Up 유실 → 50 ms 타임아웃에 표본 폐기",
        "detected",
        "followup_missing",
    ),
    ScenarioSpec(
        "pdelay_timeout",
        "pdelay_timeout",
        "첫 Pdelay 응답 유실 → 150 ms 타임아웃·100 ms 뒤 재시도 성공",
        "detected",
        "pdelay_timeout",
    ),
    ScenarioSpec(
        "clock_drift_excess",
        "clock_drift_excess",
        "로컬 오실레이터에 +230 ppm 추가 드리프트 주입 → 100 ppm 초과 탐지·주파수 보상",
        "detected",
        "clock_drift_excess",
    ),
    ScenarioSpec(
        "asymmetric_path_delay",
        "asymmetric_path_delay",
        "Sync 경로에 4주기 +4 µs 전방 비대칭 지연 → 오프셋 1.5 µs 초과 표본 거부",
        "detected",
        "asymmetric_path_delay",
    ),
    ScenarioSpec(
        "step_jump_forward",
        "step_jump_forward",
        "잠금 뒤 로컬 시계 +5 ms 스텝 → 100 µs 스텝 임계 탐지·시계 되돌림",
        "detected",
        "step_jump_forward",
    ),
    ScenarioSpec(
        "step_jump_backward",
        "step_jump_backward",
        "잠금 뒤 로컬 시계 -3 ms 스텝 → 100 µs 스텝 임계 탐지·시계 되돌림",
        "detected",
        "step_jump_backward",
    ),
    ScenarioSpec(
        "timestamp_inversion",
        "timestamp_inversion",
        "Follow_Up 원점 타임스탬프를 직전보다 2 ms 뒤로 → 시간 역전 표본 거부",
        "detected",
        "timestamp_inversion",
    ),
    ScenarioSpec(
        "domain_id_mismatch",
        "domain_id_mismatch",
        "대상 ECU 에 도메인 1 Sync/Follow_Up 1쌍 → 기대 도메인 0 밖 메시지 폐기",
        "detected",
        "domain_id_mismatch",
    ),
    ScenarioSpec(
        "gm_failover_slow",
        "gm_failover_slow",
        "GM 상실 뒤 백업 GM 이 1.8 s 지연 인수 → 1,000 ms 페일오버 한계 경보·복구",
        "detected",
        "gm_failover_slow",
    ),
    ScenarioSpec(
        "sequence_id_dup_or_skip",
        "sequence_id_dup_or_skip",
        (
            "대상 ECU 에 같은 시퀀스 중복(짝수 시행) 또는 +1 건너뜀(홀수 시행) "
            "→ 폐기·재동기"
        ),
        "detected",
        "sequence_id_dup_or_skip",
    ),
    ScenarioSpec(
        "correction_field_overflow",
        "correction_field_overflow",
        "Follow_Up 보정 필드를 64비트 랩 → 해석값 1 ms 초과 표본 거부",
        "detected",
        "correction_field_overflow",
    ),
    ScenarioSpec(
        "standing_asymmetry_600ns_unseen",
        "path_asymmetry_subthreshold",
        (
            "지속 전방 +600 ns 비대칭(경보 밴드 1.5 µs 이내) → 경보 없이 "
            "약 -600 ns 정상 편향(의도된 한계)"
        ),
        "limitation",
        None,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {spec.key: spec for spec in SCENARIOS}


# ── 가상 네트워크 + ECU 4대 ─────────────────────────────────────────────────
class _Sim:
    """이벤트 힙(가상 GM 시계) + 브리지 + ECU 포트 4대."""

    def __init__(
        self,
        *,
        seed: int,
        key: str,
        inject: bool,
        subtype: str = "dup",
    ) -> None:
        self.seed = seed
        self.key = key
        self.inject = inject
        self.subtype = subtype
        self.rng = SplitMix64(seed)
        ports: list[GptpPort] = []
        for i in range(NUM_ECUS):
            initial_offset = self.rng.randint(
                -INITIAL_OFFSET_LIMIT_NS, INITIAL_OFFSET_LIMIT_NS
            )
            drift = self.rng.uniform(
                -NORMAL_DRIFT_LIMIT_PPM, NORMAL_DRIFT_LIMIT_PPM
            )
            ports.append(
                GptpPort(
                    clock_id=ECU_CLOCK_IDS[i],
                    initial_offset_ns=initial_offset,
                    drift_ppm=drift,
                )
            )
        self.ports = ports
        self.heap: list[tuple[float, int, Callable[[], None]]] = []
        self._seq = 0
        self.now = 0.0
        self.end_ms = 0.0
        self._action_cursors = [0] * NUM_ECUS
        self.pdelay_dropped = False

    # 이벤트 힙
    def at(self, t_ms: float, fn: Callable[[], None]) -> None:
        if t_ms > self.end_ms + 1e-9:
            return
        self._seq += 1
        heapq.heappush(self.heap, (t_ms, self._seq, fn))

    def _deliver(self, idx: int, msg: GptpMessage, t_ms: float) -> None:
        self.now = max(self.now, t_ms)
        self.ports[idx].deliver(msg, t_ms)
        self._pump_port(idx)

    def _pump_port(self, idx: int) -> None:
        port = self.ports[idx]
        while self._action_cursors[idx] < len(port.actions):
            act = port.actions[self._action_cursors[idx]]
            self._action_cursors[idx] += 1
            if act.kind is ActionKind.SEND_PDELAY_REQ:
                self._handle_pdelay_req(idx, act.t_ms, act.sequence_id)

    def _handle_pdelay_req(self, idx: int, req_t_ms: float, seq: int) -> None:
        port = self.ports[idx]
        if (
            self.inject
            and self.key == "pdelay_timeout"
            and idx == FAULT_TARGET
            and req_t_ms >= FAULT_START_MS
            and not self.pdelay_dropped
        ):
            self.pdelay_dropped = True
            return
        req_true_ns = GM_EPOCH_NS + round(req_t_ms * 1_000_000.0)
        t2_ns = req_true_ns + LINK_DELAY_NS
        t3_ns = t2_ns + PDELAY_TURNAROUND_NS
        arrival_ms = req_t_ms + (
            (2 * LINK_DELAY_NS + PDELAY_TURNAROUND_NS) / 1_000_000.0
        )
        follow_ms = arrival_ms + PDELAY_FOLLOWUP_DELAY_MS
        resp = build_pdelay_resp(
            sequence_id=seq,
            source_clock_id=BRIDGE_CLOCK_ID,
            request_receipt_ns=t2_ns,
            requesting_clock_id=port.clock_id,
            requesting_port=port.port_number,
        )
        follow = build_pdelay_resp_follow_up(
            sequence_id=seq,
            source_clock_id=BRIDGE_CLOCK_ID,
            response_origin_ns=t3_ns,
            requesting_clock_id=port.clock_id,
            requesting_port=port.port_number,
        )
        self.at(arrival_ms, partial(self._deliver, idx, resp, arrival_ms))
        self.at(follow_ms, partial(self._deliver, idx, follow, follow_ms))

    # 메시지 예약
    def _schedule_announce(
        self, t_ann: float, gm_id: int, seq: int, priority1: int
    ) -> None:
        origin = GM_EPOCH_NS + round(t_ann * 1_000_000.0)
        msg = build_announce(
            sequence_id=seq,
            source_clock_id=gm_id,
            grandmaster_clock_id=gm_id,
            priority1=priority1,
            origin_ns=origin,
        )
        deliver_ms = t_ann + ANNOUNCE_DELAY_MS
        for idx in range(NUM_ECUS):
            self.at(deliver_ms, partial(self._deliver, idx, msg, deliver_ms))

    def _schedule_sync_cycle(
        self, t_sync: float, seq: int, *, backup: bool = False
    ) -> None:
        gm_id = BACKUP_GM_ID if backup else PRIMARY_GM_ID
        residence = BRIDGE_RESIDENCE_NS + self.rng.randint(
            -BRIDGE_RESIDENCE_JITTER_NS, BRIDGE_RESIDENCE_JITTER_NS
        )
        corr_raw = ns_to_correction_raw(GM_BRIDGE_DELAY_NS + residence)
        origin = GM_EPOCH_NS + round(t_sync * 1_000_000.0)
        path_ms = (
            GM_BRIDGE_DELAY_NS + residence + LINK_DELAY_NS
        ) / 1_000_000.0

        for idx in range(NUM_ECUS):
            domain = F.DEFAULT_DOMAIN
            seq_i = seq
            corr_sync = corr_raw
            corr_fu = corr_raw
            origin_i = origin
            extra_ns = 0
            drop_cycle = False
            drop_follow = False
            is_target_fault = (
                self.inject and not backup and idx == FAULT_TARGET
            )
            if is_target_fault:
                if (
                    self.key == "sync_timeout"
                    and FAULT_START_MS <= t_sync <= SYNC_DROP_LAST_MS
                ):
                    drop_cycle = True
                if (
                    self.key == "followup_missing"
                    and abs(t_sync - SYNC_FAULT_CYCLE_MS) < 1e-6
                ):
                    drop_follow = True
                if (
                    self.key == "timestamp_inversion"
                    and abs(t_sync - SYNC_FAULT_CYCLE_MS) < 1e-6
                ):
                    origin_i = (
                        origin - round(SYNC_INTERVAL_MS * 1_000_000.0)
                        - 2_000_000
                    )
                if (
                    self.key == "correction_field_overflow"
                    and abs(t_sync - SYNC_FAULT_CYCLE_MS) < 1e-6
                ):
                    corr_fu = self._wrapped_correction(corr_raw)
                if (
                    self.key == "asymmetric_path_delay"
                    and FAULT_START_MS <= t_sync <= ASYM_BURST_LAST_MS
                ):
                    extra_ns = ASYM_BURST_NS
                if (
                    self.key == "standing_asymmetry_600ns_unseen"
                    and t_sync >= FAULT_START_MS
                ):
                    extra_ns = STANDING_ASYM_NS
                if (
                    self.key == "sequence_id_dup_or_skip"
                    and self.subtype == "skip"
                    and t_sync >= FAULT_START_MS
                ):
                    seq_i = (seq + 1) & 0xFFFF
            if drop_cycle:
                continue
            self._emit_sync_pair(
                idx=idx,
                t_sync=t_sync,
                seq=seq_i,
                gm_id=gm_id,
                domain=domain,
                corr_sync=corr_sync,
                corr_fu=corr_fu,
                origin_ns=origin_i,
                path_ms=path_ms,
                extra_ns=extra_ns,
                drop_follow=drop_follow,
            )
            at_fault_cycle = abs(t_sync - SYNC_FAULT_CYCLE_MS) < 1e-6
            if (
                is_target_fault
                and self.key == "sequence_id_dup_or_skip"
                and self.subtype == "dup"
                and at_fault_cycle
            ):
                # 같은 시퀀스 복사본을 1 ms 뒤에 한 번 더 보낸다
                self._emit_sync_pair(
                    idx=idx,
                    t_sync=t_sync + 1.0,
                    seq=seq_i,
                    gm_id=gm_id,
                    domain=domain,
                    corr_sync=corr_sync,
                    corr_fu=corr_fu,
                    origin_ns=origin_i,
                    path_ms=path_ms,
                    extra_ns=extra_ns,
                    drop_follow=False,
                )
            if (
                is_target_fault
                and self.key == "domain_id_mismatch"
                and at_fault_cycle
            ):
                # 정상 쌍 뒤 1 ms 에 도메인 1 복사본을 한 번 더 보낸다
                self._emit_sync_pair(
                    idx=idx,
                    t_sync=t_sync + 1.0,
                    seq=seq_i,
                    gm_id=gm_id,
                    domain=1,
                    corr_sync=corr_sync,
                    corr_fu=corr_fu,
                    origin_ns=origin_i,
                    path_ms=path_ms,
                    extra_ns=extra_ns,
                    drop_follow=False,
                )

    @staticmethod
    def _wrapped_correction(corr_raw: int) -> int:
        near_max = (1 << 63) - 1 - 100_000
        wrapped = (near_max + corr_raw) & ((1 << 64) - 1)
        return wrapped - (1 << 64) if wrapped >= (1 << 63) else wrapped

    def _emit_sync_pair(
        self,
        *,
        idx: int,
        t_sync: float,
        seq: int,
        gm_id: int,
        domain: int,
        corr_sync: int,
        corr_fu: int,
        origin_ns: int,
        path_ms: float,
        extra_ns: int,
        drop_follow: bool,
    ) -> None:
        extra_ms = extra_ns / 1_000_000.0
        sync_msg = build_sync(
            sequence_id=seq,
            source_clock_id=gm_id,
            domain_number=domain,
            correction_raw=corr_sync,
        )
        sync_t = t_sync + path_ms + extra_ms
        self.at(sync_t, partial(self._deliver, idx, sync_msg, sync_t))
        if drop_follow:
            return
        follow_msg = build_follow_up(
            sequence_id=seq,
            source_clock_id=gm_id,
            origin_ns=origin_ns,
            correction_raw=corr_fu,
            domain_number=domain,
        )
        follow_t = t_sync + FOLLOW_UP_DELAY_MS + path_ms + extra_ms
        self.at(follow_t, partial(self._deliver, idx, follow_msg, follow_t))

    def plan_network(
        self,
        *,
        end_ms: float,
        stop_ms: float | None = None,
        backup_start_ms: float | None = None,
    ) -> None:
        """기본 GM 스트림(Announce·Sync)과 필요 시 백업 GM 스트림을 예약한다."""
        self.end_ms = end_ms
        t_ann = ANNOUNCE_FIRST_MS
        seq_ann = 0
        while t_ann <= end_ms:
            if stop_ms is None or t_ann < stop_ms - 1e-9:
                self._schedule_announce(t_ann, PRIMARY_GM_ID, seq_ann, 128)
            t_ann += ANNOUNCE_INTERVAL_MS
            seq_ann += 1
        t_sync = SYNC_INTERVAL_MS
        seq_sync = 0
        while t_sync <= end_ms:
            if stop_ms is None or t_sync < stop_ms - 1e-9:
                self._schedule_sync_cycle(t_sync, seq_sync)
            t_sync += SYNC_INTERVAL_MS
            seq_sync += 1
        if backup_start_ms is not None:
            t_ann = backup_start_ms
            seq_ann = 1_000
            while t_ann <= end_ms:
                self._schedule_announce(t_ann, BACKUP_GM_ID, seq_ann, 140)
                t_ann += ANNOUNCE_INTERVAL_MS
                seq_ann += 1
            t_sync = backup_start_ms + SYNC_INTERVAL_MS
            seq_sync = 1_000
            while t_sync <= end_ms:
                self._schedule_sync_cycle(t_sync, seq_sync, backup=True)
                t_sync += SYNC_INTERVAL_MS
                seq_sync += 1

    def run_until(self, t_end: float) -> None:
        """시각 t_end 까지 포트 타이머와 환경 이벤트를 시간 순으로 처리한다."""
        while True:
            te = self.heap[0][0] if self.heap else math.inf
            tp = math.inf
            pidx = -1
            for idx, port in enumerate(self.ports):
                nt = port.next_timer()
                if nt < tp:
                    tp = nt
                    pidx = idx
            nxt = tp if tp <= te else te
            if nxt > t_end + 1e-9:
                break
            if tp <= te:
                self.now = max(self.now, tp)
                self.ports[pidx].advance(tp)
                self._pump_port(pidx)
            else:
                self.now = max(self.now, te)
                _, _, fn = heapq.heappop(self.heap)
                fn()
        for idx, port in enumerate(self.ports):
            port.advance(t_end)
            self._pump_port(idx)
        self.now = max(self.now, t_end)


# ── 정상·결함 타임라인 ──────────────────────────────────────────────────────
def _script(sim: _Sim, key: str, inject: bool) -> float:
    """시나리오별 네트워크 스케줄·결함 주입을 예약하고 종료 시각(ms)을 돌려준다."""
    if key == "normal_initial_lock_steady":
        end_ms = 3_000.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "normal_pdelay_refresh":
        end_ms = 2_600.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "normal_fast_gm_failover":
        end_ms = 3_000.0
        sim.plan_network(
            end_ms=end_ms, stop_ms=1_500.0, backup_start_ms=1_600.0
        )
        return end_ms
    if key == "sync_timeout":
        end_ms = 3_200.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "followup_missing":
        end_ms = 2_000.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "pdelay_timeout":
        end_ms = 2_400.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "clock_drift_excess":
        end_ms = 2_600.0
        sim.plan_network(end_ms=end_ms)
        if inject:
            sim.at(
                1_501.0,
                partial(
                    sim.ports[FAULT_TARGET].inject_drift_extra_ppm,
                    DRIFT_EXTRA_PPM,
                ),
            )
        return end_ms
    if key == "asymmetric_path_delay":
        end_ms = 2_500.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "step_jump_forward":
        end_ms = 2_200.0
        sim.plan_network(end_ms=end_ms)
        if inject:
            sim.at(
                1_501.0,
                partial(
                    sim.ports[FAULT_TARGET].inject_step_ns, STEP_FORWARD_NS
                ),
            )
        return end_ms
    if key == "step_jump_backward":
        end_ms = 2_200.0
        sim.plan_network(end_ms=end_ms)
        if inject:
            sim.at(
                1_501.0,
                partial(
                    sim.ports[FAULT_TARGET].inject_step_ns, STEP_BACKWARD_NS
                ),
            )
        return end_ms
    if key in (
        "timestamp_inversion",
        "domain_id_mismatch",
        "sequence_id_dup_or_skip",
        "correction_field_overflow",
    ):
        end_ms = 2_000.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    if key == "gm_failover_slow":
        end_ms = 3_950.0
        backup_start = 1_500.0 + (
            SLOW_FAILOVER_MS if inject else FAST_FAILOVER_MS
        )
        sim.plan_network(
            end_ms=end_ms, stop_ms=1_500.0, backup_start_ms=backup_start
        )
        return end_ms
    if key == "standing_asymmetry_600ns_unseen":
        end_ms = 2_600.0
        sim.plan_network(end_ms=end_ms)
        return end_ms
    raise KeyError(key)


# ── 시험 결과 판정 ──────────────────────────────────────────────────────────
@dataclass
class TrialOutcome:
    """시행 하나의 결과(대상 ECU2_ADAS 기준)."""

    key: str
    seed: int
    inject: bool
    detected: bool
    recovered: bool
    latency_ms: float | None
    reason: str | None
    reason_counts: dict[str, int]
    final_status: str
    final_offset_ns: int
    other_ecus_clean: bool
    other_detections: int
    checks: dict[str, bool]


def _recovery_checks(sim: _Sim, key: str, inject: bool) -> dict[str, bool]:
    """시나리오별 복구 판정 술어(대상 ECU)."""
    p = sim.ports[FAULT_TARGET]
    checks: dict[str, bool] = {
        "final_locked": p.status is PortStatus.LOCKED,
        "final_offset_within_band": abs(p.local_offset_ns) <= LOCK_BAND_NS,
    }
    if inject:
        if key == "sync_timeout":
            checks["one_timeout"] = p.sync_timeouts == 1
            checks["accepted_after_resume"] = p.accepted_syncs >= 5
        elif key == "followup_missing":
            checks["one_followup_missing"] = p.followup_missing_count == 1
            checks["no_sync_timeout"] = p.sync_timeouts == 0
        elif key == "pdelay_timeout":
            checks["one_pdelay_timeout"] = p.pdelay_timeouts == 1
            checks["retry_success"] = p.pdelay_retry_successes >= 1
            checks["pdelay_valid"] = p.pdelay_valid
        elif key == "clock_drift_excess":
            checks["drift_alarm"] = p.drift_excess_count >= 1
            checks["freq_compensated"] = abs(
                p.servo_freq_ppm + p.drift_ppm
            ) < 25.0
        elif key == "asymmetric_path_delay":
            checks["asym_rejected"] = p.asym_rejections >= 1
        elif key == "step_jump_forward":
            checks["one_forward"] = p.step_forward_count == 1
            checks["no_backward"] = p.step_backward_count == 0
            checks["rolled_back"] = p.step_rollbacks == 1
        elif key == "step_jump_backward":
            checks["one_backward"] = p.step_backward_count == 1
            checks["no_forward"] = p.step_forward_count == 0
            checks["rolled_back"] = p.step_rollbacks == 1
        elif key == "timestamp_inversion":
            checks["one_inversion"] = p.inversion_count == 1
        elif key == "domain_id_mismatch":
            checks["domain_rejected"] = p.domain_mismatch_count >= 1
        elif key == "gm_failover_slow":
            checks["failover_alarm"] = p.gm_failover_slow_count == 1
            checks["backup_adopted"] = p.gm_clock_id == BACKUP_GM_ID
            checks["gm_changed"] = p.gm_changes >= 1
        elif key == "sequence_id_dup_or_skip":
            if sim.subtype == "dup":
                checks["one_dup"] = p.seq_dup_count == 1
                checks["no_skip"] = p.seq_skip_count == 0
            else:
                checks["one_skip"] = p.seq_skip_count == 1
                checks["no_dup"] = p.seq_dup_count == 0
        elif key == "correction_field_overflow":
            checks["one_overflow"] = p.correction_overflow_count == 1
        elif key == "standing_asymmetry_600ns_unseen":
            # 의도된 한계: 편향 -600 ns 가 꾸준히 남는다
            checks["standing_bias_600"] = -700 <= p.local_offset_ns <= -500
    if key != "gm_failover_slow":
        others = [
            port
            for i, port in enumerate(sim.ports)
            if i != FAULT_TARGET
        ]
        checks["other_ecus_clean"] = all(not port.detections for port in others)
    return checks


def _anchor_ms(key: str) -> float:
    """탐지 지연 기준 시각(결함 시작) — ms."""
    return FAULT_START_MS


def run_trial(
    key: str,
    seed: int,
    *,
    inject: bool = True,
    subtype: str = "dup",
) -> TrialOutcome:
    """시나리오 하나를 한 번 돌린다. `inject=False` 는 같은 시드 정상 대조."""
    spec = SCENARIO_BY_KEY[key]
    sim = _Sim(seed=seed, key=key, inject=inject, subtype=subtype)
    end_ms = _script(sim, key, inject)
    sim.run_until(end_ms)
    target = sim.ports[FAULT_TARGET]
    codes = [d.code for d in target.detections]
    counts = dict(Counter(codes))
    checks = _recovery_checks(sim, key, inject)
    others_det = sum(
        len(p.detections)
        for i, p in enumerate(sim.ports)
        if i != FAULT_TARGET
    )
    other_clean = bool(checks.get("other_ecus_clean", True))
    recovered = False
    detected = False
    reason: str | None = None
    latency: float | None = None
    if spec.detection == "detected":
        expected = spec.expected_reason
        detected = expected is not None and expected in counts
        recovered = detected and all(checks.values())
        if detected and expected is not None:
            reason = expected
            first_t = next(
                d.t_ms for d in target.detections if d.code == expected
            )
            latency = round(first_t - _anchor_ms(key), 3)
        elif codes:
            reason = codes[0]
    else:
        detected = len(codes) > 0
        recovered = False
        if codes:
            reason = codes[0]
    return TrialOutcome(
        key=key,
        seed=seed,
        inject=inject,
        detected=detected,
        recovered=recovered,
        latency_ms=latency,
        reason=reason,
        reason_counts=counts,
        final_status=target.status.value,
        final_offset_ns=target.local_offset_ns,
        other_ecus_clean=other_clean,
        other_detections=others_det,
        checks=checks,
    )


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & 0xFFFFFFFFFFFFFFFF


def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(median(list(values)), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


# ── 정상 동기화 블록 ────────────────────────────────────────────────────────
def _run_normal_once(suite: str, seed: int) -> dict[str, Any]:
    sim = _Sim(seed=seed, key=suite, inject=False)
    end_ms = _script(sim, suite, False)
    sim.run_until(end_ms)
    detections = sum(len(p.detections) for p in sim.ports)
    locked = sum(1 for p in sim.ports if p.status is PortStatus.LOCKED)
    final_offsets = [abs(p.local_offset_ns) for p in sim.ports]
    lock_times = [
        p.lock_time_ms for p in sim.ports if p.lock_time_ms is not None
    ]
    pdelay_ok = sum(p.pdelay_successes for p in sim.ports)
    pdelay_to = sum(p.pdelay_timeouts for p in sim.ports)
    accepted = sum(p.accepted_syncs for p in sim.ports)
    backup_adopted = sum(
        1 for p in sim.ports if p.gm_clock_id == BACKUP_GM_ID
    )
    return {
        "detections": detections,
        "locked": locked,
        "max_abs_final_offset_ns": max(final_offsets),
        "lock_time_max_ms": max(lock_times) if lock_times else None,
        "pdelay_ok": pdelay_ok,
        "pdelay_timeouts": pdelay_to,
        "accepted_syncs": accepted,
        "backup_adopted": backup_adopted,
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    total_fa = 0
    total = 0
    locked_total = 0
    max_offset = 0
    pdelay_ok_total = 0
    accepted_total = 0
    lock_times: list[float] = []
    for sidx, suite in enumerate(NORMAL_SUITES):
        fa = 0
        locked = 0
        suite_max_offset = 0
        suite_pdelay = 0
        suite_accepted = 0
        suite_lock_times: list[float] = []
        backup_ok = 0
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, 60 + sidx, trial)
            row = _run_normal_once(suite, seed)
            fa += int(row["detections"] > 0)
            locked += int(row["locked"])
            suite_max_offset = max(
                suite_max_offset, int(row["max_abs_final_offset_ns"])
            )
            suite_pdelay += int(row["pdelay_ok"])
            suite_accepted += int(row["accepted_syncs"])
            if row["lock_time_max_ms"] is not None:
                suite_lock_times.append(float(row["lock_time_max_ms"]))
                lock_times.append(float(row["lock_time_max_ms"]))
            if suite == "normal_fast_gm_failover":
                backup_ok += int(row["backup_adopted"] == NUM_ECUS)
            total += 1
        total_fa += fa
        locked_total += locked
        max_offset = max(max_offset, suite_max_offset)
        pdelay_ok_total += suite_pdelay
        accepted_total += suite_accepted
        suites[suite] = {
            "trials": normal_trials,
            "false_alarms": fa,
            "ecus_locked": locked,
            "ecus_total": normal_trials * NUM_ECUS,
            "max_abs_final_offset_ns": suite_max_offset,
            "lock_time_max_ms": max(suite_lock_times)
            if suite_lock_times
            else None,
            "pdelay_successes": suite_pdelay,
            "accepted_syncs": suite_accepted,
            "backup_adopted_all": backup_ok
            if suite == "normal_fast_gm_failover"
            else None,
        }
    return {
        "trials": total,
        "false_alarms": total_fa,
        "false_positive_rate_pct": round(100.0 * total_fa / max(1, total), 4),
        "wilson95_upper_pct": round(wilson_upper_pct(total_fa, total), 4),
        "ecus_locked": locked_total,
        "ecus_total": total * NUM_ECUS,
        "max_abs_final_offset_ns": max_offset,
        "pdelay_successes": pdelay_ok_total,
        "accepted_syncs": accepted_total,
        "lock_time_max_ms": max(lock_times) if lock_times else None,
        "suites": suites,
    }


# ── 결함 시나리오 블록 ──────────────────────────────────────────────────────
def _scenario_block(
    spec: ScenarioSpec,
    index: int,
    trials: int,
    base_seed: int,
) -> dict[str, Any]:
    detected_n = 0
    recovered_n = 0
    control_fa = 0
    latencies: list[float] = []
    reason_counts: Counter[str] = Counter()
    final_statuses: Counter[str] = Counter()
    final_offsets: list[int] = []
    control_finals: Counter[str] = Counter()
    other_clean_n = 0
    dup_ok = 0
    skip_ok = 0
    for trial in range(trials):
        seed = _trial_seed(base_seed, index + 2, trial)
        subtype = "dup" if trial % 2 == 0 else "skip"
        out = run_trial(spec.key, seed, inject=True, subtype=subtype)
        final_statuses[out.final_status] += 1
        final_offsets.append(out.final_offset_ns)
        reason_counts.update(out.reason_counts)
        if out.detected:
            detected_n += 1
        if out.recovered:
            recovered_n += 1
        if out.latency_ms is not None:
            latencies.append(out.latency_ms)
        if out.other_ecus_clean:
            other_clean_n += 1
        if spec.key == "sequence_id_dup_or_skip":
            if subtype == "dup" and out.checks.get("one_dup"):
                dup_ok += 1
            if subtype == "skip" and out.checks.get("one_skip"):
                skip_ok += 1
        ctrl = run_trial(spec.key, seed, inject=False, subtype=subtype)
        control_finals[ctrl.final_status] += 1
        ctrl_any = len(ctrl.reason_counts) > 0 or ctrl.other_detections > 0
        if ctrl_any:
            control_fa += 1
    offsets = sorted(final_offsets)
    return {
        "key": spec.key,
        "fault_kind": spec.fault_kind,
        "description": spec.description,
        "detection": spec.detection,
        "expected_reason": spec.expected_reason,
        "trials": trials,
        "detected": detected_n,
        "recovered": recovered_n,
        "latency_ms": _latency_stats(latencies),
        "reason_counts": dict(sorted(reason_counts.items())),
        "final_status_counts": dict(final_statuses),
        "final_offset_ns": {
            "min": offsets[0],
            "median": median([float(x) for x in offsets]),
            "max": offsets[-1],
        },
        "other_ecus_clean": other_clean_n,
        "dup_ok": dup_ok if spec.key == "sequence_id_dup_or_skip" else None,
        "skip_ok": skip_ok if spec.key == "sequence_id_dup_or_skip" else None,
        "control_trials": trials,
        "control_false_alarms": control_fa,
        "control_final_state_counts": dict(control_finals),
    }


# ── 계약·벡터 ──────────────────────────────────────────────────────────────
def _sample_messages() -> dict[str, GptpMessage]:
    corr = ns_to_correction_raw(1_800)
    origin = GM_EPOCH_NS + 125_000_000
    return {
        "sync": build_sync(
            sequence_id=0x0042,
            source_clock_id=PRIMARY_GM_ID,
            correction_raw=corr,
        ),
        "follow_up": build_follow_up(
            sequence_id=0x0042,
            source_clock_id=PRIMARY_GM_ID,
            origin_ns=origin,
            correction_raw=corr,
        ),
        "pdelay_req": build_pdelay_req(
            sequence_id=0x0007, source_clock_id=ECU_CLOCK_IDS[0]
        ),
        "pdelay_resp": build_pdelay_resp(
            sequence_id=0x0007,
            source_clock_id=BRIDGE_CLOCK_ID,
            request_receipt_ns=origin + 500,
            requesting_clock_id=ECU_CLOCK_IDS[0],
        ),
        "pdelay_resp_follow_up": build_pdelay_resp_follow_up(
            sequence_id=0x0007,
            source_clock_id=BRIDGE_CLOCK_ID,
            response_origin_ns=origin + 700,
            requesting_clock_id=ECU_CLOCK_IDS[0],
        ),
        "announce": build_announce(
            sequence_id=0x0001,
            source_clock_id=PRIMARY_GM_ID,
            grandmaster_clock_id=PRIMARY_GM_ID,
            origin_ns=origin,
        ),
    }


def _vectors() -> dict[str, Any]:
    msgs = _sample_messages()
    hexes: dict[str, str] = {}
    sizes: dict[str, int] = {}
    roundtrip: dict[str, bool] = {}
    for name, msg in msgs.items():
        raw = encode_message(msg)
        sizes[name] = len(raw)
        hexes[name] = raw.hex().upper()
        roundtrip[name] = decode_message(raw) == msg
    overflow_raw = _Sim._wrapped_correction(
        ns_to_correction_raw(GM_BRIDGE_DELAY_NS + BRIDGE_RESIDENCE_NS)
    )
    return {
        "header_len": HEADER_LEN,
        "body_len": {str(k): v for k, v in BODY_LEN.items()},
        "message_types": {
            "sync": int(MessageType.SYNC),
            "pdelay_req": int(MessageType.PDELAY_REQ),
            "pdelay_resp": int(MessageType.PDELAY_RESP),
            "follow_up": int(MessageType.FOLLOW_UP),
            "pdelay_resp_follow_up": int(MessageType.PDELAY_RESP_FOLLOW_UP),
            "announce": int(MessageType.ANNOUNCE),
        },
        "two_step_flag": FLAG_TWO_STEP,
        "message_sizes": sizes,
        "hex": hexes,
        "roundtrip": roundtrip,
        "overflow_raw": overflow_raw,
        "overflow_decoded_ns": correction_raw_to_ns(overflow_raw),
        "overflow_detected": correction_overflowed(overflow_raw),
        "thresholds": {
            "sync_interval_ms": SYNC_INTERVAL_MS,
            "announce_interval_ms": ANNOUNCE_INTERVAL_MS,
            "pdelay_interval_ms": PDELAY_INTERVAL_MS,
            "sync_timeout_ms": SYNC_TIMEOUT_MS,
            "follow_up_timeout_ms": FOLLOW_UP_TIMEOUT_MS,
            "pdelay_timeout_ms": PDELAY_TIMEOUT_MS,
            "pdelay_retry_ms": PDELAY_RETRY_MS,
            "gm_timeout_ms": GM_TIMEOUT_MS,
            "failover_limit_ms": FAILOVER_LIMIT_MS,
            "failover_margin_ms": FAILOVER_MARGIN_MS,
            "drift_limit_ppm": DRIFT_LIMIT_PPM,
            "offset_alarm_ns": OFFSET_ALARM_NS,
            "lock_band_ns": LOCK_BAND_NS,
            "step_threshold_ns": STEP_THRESHOLD_NS,
            "max_correction_ns": MAX_CORRECTION_NS,
        },
        "environment": {
            "gm_bridge_delay_ns": GM_BRIDGE_DELAY_NS,
            "bridge_residence_ns": BRIDGE_RESIDENCE_NS,
            "bridge_residence_jitter_ns": BRIDGE_RESIDENCE_JITTER_NS,
            "link_delay_ns": LINK_DELAY_NS,
            "pdelay_turnaround_ns": PDELAY_TURNAROUND_NS,
            "follow_up_delay_ms": FOLLOW_UP_DELAY_MS,
            "announce_delay_ms": ANNOUNCE_DELAY_MS,
            "initial_offset_limit_ns": INITIAL_OFFSET_LIMIT_NS,
            "normal_drift_limit_ppm": NORMAL_DRIFT_LIMIT_PPM,
            "drift_extra_ppm": DRIFT_EXTRA_PPM,
            "step_forward_ns": STEP_FORWARD_NS,
            "step_backward_ns": STEP_BACKWARD_NS,
            "asym_burst_ns": ASYM_BURST_NS,
            "standing_asym_ns": STANDING_ASYM_NS,
            "inversion_backward_ns": INVERSION_BACKWARD_NS,
            "slow_failover_ms": SLOW_FAILOVER_MS,
            "fast_failover_ms": FAST_FAILOVER_MS,
            "fault_start_ms": FAULT_START_MS,
            "sync_drop_last_ms": SYNC_DROP_LAST_MS,
            "asym_burst_last_ms": ASYM_BURST_LAST_MS,
        },
        "ports": list(ECU_NAMES),
        "fault_target": ECU_NAMES[FAULT_TARGET],
        "primary_gm_id": f"{PRIMARY_GM_ID:016X}",
        "backup_gm_id": f"{BACKUP_GM_ID:016X}",
        "bridge_clock_id": f"{BRIDGE_CLOCK_ID:016X}",
    }


def _signal_catalog() -> list[dict[str, str]]:
    return [
        {"reason": code, "meaning": F.REASON_MEANINGS.get(code, "")}
        for code in F.FAULT_REASONS
    ]


def _config(
    normal_trials: int,
    fault_trials: int,
    base_seed: int,
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "normal_suites": list(NORMAL_SUITES),
        "scenarios": [spec.key for spec in SCENARIOS],
        "fault_reason_count": len(F.FAULT_REASONS),
        "num_ecus": NUM_ECUS,
        "ecu_names": list(ECU_NAMES),
        "fault_target": ECU_NAMES[FAULT_TARGET],
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 3갈래·결함 12종 + 한계 1종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(
            spec, index, fault_trials, base_seed
        )
    elapsed = time.perf_counter() - started

    target_specs = [s for s in SCENARIOS if s.detection == "detected"]
    limitation_specs = [s for s in SCENARIOS if s.detection == "limitation"]
    target_trials = len(target_specs) * fault_trials
    detected = sum(int(scenarios[s.key]["detected"]) for s in target_specs)
    recovered = sum(int(scenarios[s.key]["recovered"]) for s in target_specs)
    limitation_detected = sum(
        int(scenarios[s.key]["detected"]) for s in limitation_specs
    )
    total_control = sum(
        int(s["control_false_alarms"]) for s in scenarios.values()
    )
    total_fault_trials = len(SCENARIOS) * fault_trials
    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/time_sync_gptp",
        "title": "차량 SW QA #7: 가상 차량 gPTP 시간 동기화 결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(normal_trials, fault_trials, base_seed),
        "vectors": _vectors(),
        "signal_catalog": _signal_catalog(),
        "normal": normal,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_fault_trials,
            "detected_scenarios": len(target_specs),
            "target_trials": target_trials,
            "detected": detected,
            "detection_rate_pct": round(
                100.0 * detected / max(1, target_trials), 4
            ),
            "recovered": recovered,
            "recovery_rate_pct": round(
                100.0 * recovered / max(1, target_trials), 4
            ),
            "limitation_scenarios": len(limitation_specs),
            "limitation_keys": [s.key for s in limitation_specs],
            "limitation_trials": len(limitation_specs) * fault_trials,
            "limitation_detected": limitation_detected,
            "control_trials": total_fault_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_false_alarms": int(normal["false_alarms"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="가상 차량 gPTP 시간 동기화 결함 주입")
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 잠금 "
        f"{normal['ecus_locked']}/{normal['ecus_total']} · 최대 |offset| "
        f"{normal['max_abs_final_offset_ns']} ns"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        print(
            f"{key:32s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"대조 오탐 {scn['control_false_alarms']} "
            f"최종offset {scn['final_offset_ns']['min']}~"
            f"{scn['final_offset_ns']['max']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['detected_scenarios']}종 × {args.fault_trials}회 = "
        f"탐지 {totals['detected']}/{totals['target_trials']} · 복구 "
        f"{totals['recovered']}/{totals['target_trials']} · 한계 "
        f"{totals['limitation_scenarios']}종 탐지 {totals['limitation_detected']}/"
        f"{totals['limitation_trials']} · 대조 오탐 "
        f"{totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
