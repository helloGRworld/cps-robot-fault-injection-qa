"""차량 SW QA #23 — SecOC CMAC·신선도 값·키 수명·재전송 공격 시뮬레이션.

가상 송신기 1대와 가상 수신기 2대(기준·결함)를 80 ms 스텝 150개(15구간,
12,000 ms)로 대조한다. 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 × 200회,
의도된 한계 1종 × 200회, 같은 시드 정상 대조 200회/종을 측정한다.
개인 학습·합성 가상 시뮬레이션이며 실제 차량·ECU·HSM·상용 스택이 아니다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import statistics
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from experiments.vehicle_sw.secoc_cmac import secoc_model as MD
from experiments.vehicle_sw.secoc_cmac.secoc_model import (
    ANOMALY_LATCH_MS,
    AUTH_CAN_ID,
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_AUTH,
    DOMAIN_GENERIC,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    FRESHNESS_WINDOW,
    FV_SYNC_CAN_ID,
    KEY_EPOCHS,
    KEY_GRACE_MS,
    LIMITATION_KEY,
    MAC_BITS,
    MAC_LEN,
    MAX_BUILD_ATTEMPTS,
    RESYNC_WINDOW,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STATUS_ACCEPTED,
    STATUS_BUILD_BUDGET_EXHAUSTED,
    STATUS_ORDER,
    STATUS_RESYNC_ACCEPTED,
    STEP_MS,
    TITLE,
    VERIFY_FAIL_THRESHOLD,
    VERIFY_LOCKOUT_MS,
    AuthFrame,
    ControlMonitor,
    FreshnessValue,
    ReceiverState,
    build_auth_frame,
    build_result,
    build_sync_frame,
    derive_epoch_key,
    payload_for,
    seed_for,
    wilson_interval_pct,
    wilson_upper_pct,
)

EXPERIMENT = "vehicle_sw/secoc_cmac"
END_MS = 12000
PHASE_MS = 800
STEPS_PER_PHASE = 10
TRACE_SCENARIO = "resync_beyond_window_accepted"
TRACE_TRIAL = 0

ALL_PHASES: tuple[str, ...] = (
    "nominal_secure_flow",
    "replay_window",
    "order_inversion",
    "resync_window",
    "resync_rollback",
    "key_rotation_grace",
    "key_rotation_missing",
    "key_epoch_rollback",
    "mac_freshness_binding",
    "payload_integrity",
    "mac_prefix_compare",
    "mac_length_mismatch",
    "verify_fail_threshold",
    "build_attempt_budget",
    "domain_separation",
)

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_full_flow",
    "normal_freshness_replay",
    "normal_key_auth_lifecycle",
)

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_full_flow": "전체 흐름(15구간)",
    "normal_freshness_replay": "신선도·재전송·동기화(5구간)",
    "normal_key_auth_lifecycle": "키 회전·MAC·인증 잠금·빌드(10구간)",
}

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_full_flow": ALL_PHASES,
    "normal_freshness_replay": (
        "nominal_secure_flow",
        "replay_window",
        "order_inversion",
        "resync_window",
        "resync_rollback",
    ),
    "normal_key_auth_lifecycle": (
        "key_rotation_grace",
        "key_rotation_missing",
        "key_epoch_rollback",
        "mac_freshness_binding",
        "payload_integrity",
        "mac_prefix_compare",
        "mac_length_mismatch",
        "verify_fail_threshold",
        "build_attempt_budget",
        "domain_separation",
    ),
}

VERIFY_CODES: frozenset[str] = frozenset(
    {
        "V_FRESH",
        "V_FRESH_EPOCH",
        "V_PREV",
        "V_OLD",
        "V_FORGE_NO_FV",
        "V_TAMPER_PAYLOAD",
        "V_FORGE_PREFIX",
        "V_SHORT_MAC",
        "V_BAD_MAC",
        "V_FORGE_DOMAIN",
    }
)


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    label: str
    domain: str
    family: str
    switch: str
    fault_start_ms: int
    fault_end_ms: int
    description: str
    limitation: bool = False


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "replay_old_frame_accepted",
        "이전 FV 재전송 수용",
        "REPLAY",
        "replay",
        "replay_old_frame_accepted",
        960,
        970,
        "960 ms 같은 FV(msg 10) 재전송을 중복으로 거부하지 않고 수용",
    ),
    ScenarioSpec(
        "out_of_order_lower_counter_accepted",
        "역순 카운터 수용",
        "REPLAY",
        "replay",
        "out_of_order_lower_counter_accepted",
        1840,
        1850,
        "1840 ms 현재 8 보다 낮은 msg 5 를 역순으로 수용",
    ),
    ScenarioSpec(
        "resync_beyond_window_accepted",
        "동기화 창 밖 제안 수용",
        "RESYNC",
        "resync",
        "resync_beyond_window_accepted",
        2800,
        2810,
        "2800 ms 전진 폭 13(창 12) FV 동기화 제안을 수용",
    ),
    ScenarioSpec(
        "resync_rolls_counter_backward",
        "동기화 역행 수용",
        "RESYNC",
        "resync",
        "resync_rolls_counter_backward",
        3360,
        3370,
        "3360 ms msg 5 에서 2 로 되돌리는 FV 동기화를 수용",
    ),
    ScenarioSpec(
        "key_expired_frame_accepted",
        "만료 epoch 수용",
        "KEY",
        "key",
        "key_expired_frame_accepted",
        4400,
        4410,
        "4400 ms 유예 400 ms 가 지난 epoch 0 프레임을 수용",
    ),
    ScenarioSpec(
        "key_rotation_not_applied",
        "키 회전 미적용",
        "KEY",
        "key",
        "key_rotation_not_applied",
        4800,
        4810,
        "4800 ms epoch 2 회전을 수신 키링에 적용하지 않음",
    ),
    ScenarioSpec(
        "key_epoch_rollback_accepted",
        "이전 epoch 롤백 수용",
        "KEY",
        "key",
        "key_epoch_rollback_accepted",
        5600,
        5610,
        "5600 ms 폐기된 epoch 1 프레임을 수용",
    ),
    ScenarioSpec(
        "mac_excludes_freshness",
        "MAC 이 FV 미결합",
        "FV",
        "mac",
        "mac_excludes_freshness",
        6480,
        6490,
        "6480 ms FV 를 MAC 입력에서 뺀 프레임을 수용",
    ),
    ScenarioSpec(
        "tampered_payload_accepted",
        "변조 페이로드 수용",
        "MAC",
        "mac",
        "tampered_payload_accepted",
        7280,
        7290,
        "7280 ms 페이로드 1비트 변조 프레임을 수용",
    ),
    ScenarioSpec(
        "mac_prefix_only_compare",
        "MAC 8비트만 비교",
        "MAC",
        "mac",
        "mac_prefix_only_compare",
        8080,
        8090,
        "8080 ms 앞 1바이트만 맞춘 위조 MAC 프레임을 수용",
    ),
    ScenarioSpec(
        "mac_length_mismatch_accepted",
        "길이 불일치 MAC 수용",
        "LENGTH",
        "mac",
        "mac_length_mismatch_accepted",
        8880,
        8890,
        "8880 ms 2바이트로 잘린 MAC 프레임을 수용",
    ),
    ScenarioSpec(
        "verify_fail_threshold_ignored",
        "검증 실패 임계 잠금 무시",
        "AUTH",
        "auth",
        "verify_fail_threshold_ignored",
        9600,
        9850,
        "9600~9850 ms 실패 3회 뒤 잠금을 무시하고 유효 프레임 수용",
    ),
    ScenarioSpec(
        "build_attempt_budget_ignored",
        "빌드 시도 예산 무시",
        "CONFIG",
        "config",
        "build_attempt_budget_ignored",
        10400,
        10410,
        "10400 ms 강제 실패 4회 뒤 5번째 빌드 시도를 허용",
    ),
    ScenarioSpec(
        "domain_separation_omitted",
        "도메인 분리 생략 수용",
        "AUTH",
        "auth",
        "domain_separation_omitted",
        11280,
        11290,
        "11280 ms GENERIC 도메인 MAC 을 AUTH PDU 로 수용",
    ),
    ScenarioSpec(
        LIMITATION_KEY,
        "키 유출 관측 불가(한계)",
        "KEY",
        "limitation",
        LIMITATION_KEY,
        0,
        12000,
        "전 구간 키 복사 — 응답·상태 변화 없음(관측 불가)",
        limitation=True,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {
    spec.key: spec for spec in SCENARIOS
}


# ── 스케줄 ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Action:
    code: str
    param: int = 0
    ctx: str = "normal"


@dataclass(frozen=True)
class Step:
    t_ms: int
    phase: str
    action: Action


@dataclass(frozen=True)
class Schedule:
    steps: tuple[Step, ...]
    end_ms: int
    phase_order: tuple[str, ...]


def _phase_scripts() -> dict[str, tuple[Action, ...]]:
    """15구간 × 10스텝 — 각 구간의 동작 스크립트."""
    a = Action
    return {
        "nominal_secure_flow": (
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_PREV"),
            a("V_OLD", 2),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "replay_window": (
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_PREV", 0, "replay_old_frame_accepted"),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_OLD", 1),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "order_inversion": (
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a(
                "V_OLD",
                3,
                "out_of_order_lower_counter_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_PREV"),
            a("V_FRESH"),
        ),
        "resync_window": (
            a("DROP_FRAMES", 7),
            a("V_FRESH"),
            a("RESYNC_TX", 0),
            a("V_FRESH"),
            a("DROP_FRAMES", 13),
            a(
                "RESYNC_TX",
                0,
                "resync_beyond_window_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "resync_rollback": (
            a("V_FRESH"),
            a("V_FRESH"),
            a(
                "RESYNC_TX",
                -3,
                "resync_rolls_counter_backward",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "key_rotation_grace": (
            a("ROTATE", 1),
            a("V_FRESH_EPOCH", 0),
            a("V_FRESH"),
            a("V_FRESH_EPOCH", 0),
            a("V_FRESH"),
            a(
                "V_FRESH_EPOCH",
                0,
                "key_expired_frame_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "key_rotation_missing": (
            a(
                "ROTATE",
                2,
                "key_rotation_not_applied",
            ),
            a("RELOAD_KEYS"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "key_epoch_rollback": (
            a(
                "V_FRESH_EPOCH",
                1,
                "key_epoch_rollback_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "mac_freshness_binding": (
            a("V_FRESH"),
            a(
                "V_FORGE_NO_FV",
                0,
                "mac_excludes_freshness",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "payload_integrity": (
            a("V_FRESH"),
            a(
                "V_TAMPER_PAYLOAD",
                0,
                "tampered_payload_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "mac_prefix_compare": (
            a("V_FRESH"),
            a(
                "V_FORGE_PREFIX",
                0,
                "mac_prefix_only_compare",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "mac_length_mismatch": (
            a("V_FRESH"),
            a(
                "V_SHORT_MAC",
                0,
                "mac_length_mismatch_accepted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "verify_fail_threshold": (
            a("V_BAD_MAC", 0, "verify_fail_threshold_ignored"),
            a("V_BAD_MAC", 0, "verify_fail_threshold_ignored"),
            a("V_BAD_MAC", 0, "verify_fail_threshold_ignored"),
            a("V_FRESH", 0, "verify_fail_threshold_ignored"),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "build_attempt_budget": (
            a(
                "FORCED_BUILD",
                4,
                "build_attempt_budget_ignored",
            ),
            a("RESET_SESSION"),
            a("FORCED_BUILD", 3),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "domain_separation": (
            a("V_FRESH"),
            a(
                "V_FORGE_DOMAIN",
                0,
                "domain_separation_omitted",
            ),
            a("RESET_SESSION"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
            a("V_FRESH"),
        ),
        "idle": (),
    }


def build_schedule(seed: int = BASE_SEED) -> Schedule:
    """15구간 150스텝(80 ms 간격, 12,000 ms) 결정론 스케줄."""
    del seed
    scripts = _phase_scripts()
    steps: list[Step] = []
    for phase_idx, phase in enumerate(ALL_PHASES):
        actions = scripts[phase]
        if len(actions) != STEPS_PER_PHASE:
            raise ValueError(f"phase {phase} must have 10 actions")
        base = phase_idx * PHASE_MS
        for step_idx, action in enumerate(actions):
            steps.append(
                Step(
                    base + step_idx * STEP_MS,
                    phase,
                    action,
                )
            )
    return Schedule(tuple(steps), END_MS, ALL_PHASES)


_BASE_SCHEDULE = build_schedule()


# ── 송신기 ───────────────────────────────────────────────────────────────────


class Transmitter:
    """가상 송신기 — FV 카운터 · epoch · 빌드 이력."""

    def __init__(self) -> None:
        self.trip = 1
        self.reset = 1
        self.msg = 0
        self.epoch = 0
        self.serial = 0
        self.history: list[AuthFrame] = []

    def next_fv(self) -> FreshnessValue:
        return FreshnessValue(self.trip, self.reset, self.msg + 1)

    def build_next(
        self, seed: int, epoch: int | None = None
    ) -> AuthFrame:
        use_epoch = self.epoch if epoch is None else epoch
        fv = self.next_fv()
        payload = payload_for(seed, self.serial)
        frame = build_auth_frame(use_epoch, fv, payload)
        self.msg = fv.message
        self.serial += 1
        self.history.append(frame)
        return frame

    def reset_session(self) -> None:
        self.reset = (self.reset + 1) % 256
        if self.reset == 0:
            self.reset = 1
            self.trip = (self.trip + 1) % 65536
        self.msg = 0
        self.history.clear()

    def rotate(self, epoch: int) -> None:
        self.epoch = epoch


# ── 타임라인 실행 ────────────────────────────────────────────────────────────


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return seed_for(base_seed, stream_id * 100000 + trial)


def _normal_seed(
    base_seed: int, family_idx: int, trial: int
) -> int:
    return seed_for(base_seed, 700000 + family_idx * 1000 + trial)


def _new_reject_hist() -> dict[str, int]:
    return {status: 0 for status in STATUS_ORDER}


def _merge_hist(target: dict[str, int], source: dict[str, int]) -> None:
    for key, value in source.items():
        target[key] = target.get(key, 0) + value


def _stats(values: Sequence[float | int]) -> dict[str, float] | None:
    if not values:
        return None
    clean = [float(v) for v in values]
    return {
        "min": min(clean),
        "median": float(statistics.median(clean)),
        "max": max(clean),
    }


def _run_timeline(
    seed: int,
    faults: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스케줄 1회 — 기준 수신기와 결함 수신기를 락스텝 대조한다."""
    sched = _BASE_SCHEDULE
    ref = ReceiverState()
    flt = ReceiverState()
    tx = Transmitter()
    mon = ControlMonitor()
    trace: list[dict[str, Any]] = []
    phase_set = set(phases)
    has_faults = bool(faults)
    last_phase = ""
    phase_seen: list[str] = []

    verify_requests = 0
    resync_requests = 0
    build_requests = 0
    verify_accepted = 0
    verify_rejected = 0
    resync_accepted = 0
    resync_rejected = 0
    rotations = 0
    resets = 0
    dropped_frames = 0
    out_of_window_fault_events = 0
    build_attempts_ref = 0
    build_attempts_flt = 0
    build_exhausted_ref = 0
    build_exhausted_flt = 0
    verify_hist = _new_reject_hist()
    resync_hist = _new_reject_hist()
    build_hist = _new_reject_hist()

    def emit(t_ms: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t_ms, "kind": kind, "detail": detail})

    for step in sched.steps:
        if step.phase not in phase_set:
            continue
        if step.phase != last_phase:
            last_phase = step.phase
            phase_seen.append(step.phase)
            emit(step.t_ms, "phase", step.phase)

        action = step.action
        active_faults = EMPTY_FAULTS
        if has_faults and f_start <= step.t_ms < f_end:
            active_faults = faults
        if (
            not active_faults
            and action.code in ("RESET_SESSION", "ROTATE", "RELOAD_KEYS")
        ):
            flt.copy_from(ref)
        flt.faults = active_faults

        ref_resp = "IDLE"
        flt_resp = "IDLE"
        code = action.code

        if code in ("V_FRESH", "V_FRESH_EPOCH"):
            epoch = None
            if code == "V_FRESH_EPOCH":
                epoch = action.param
            frame = tx.build_next(seed, epoch)
            ref_resp = ref.verify(frame, step.t_ms)
            flt_resp = flt.verify(frame, step.t_ms)
        elif code == "V_PREV":
            frame = tx.history[-1]
            ref_resp = ref.verify(frame, step.t_ms)
            flt_resp = flt.verify(frame, step.t_ms)
        elif code == "V_OLD":
            frame = tx.history[-1 - action.param]
            ref_resp = ref.verify(frame, step.t_ms)
            flt_resp = flt.verify(frame, step.t_ms)
        elif code == "DROP_FRAMES":
            for _ in range(action.param):
                tx.build_next(seed)
            dropped_frames += action.param
            ref_resp = "DROPPED"
            flt_resp = "DROPPED"
        elif code == "RESYNC_TX":
            proposed = FreshnessValue(
                tx.trip,
                tx.reset,
                tx.msg + action.param,
            )
            sync = build_sync_frame(tx.epoch, proposed)
            ref_resp = ref.verify_sync(sync, step.t_ms)
            flt_resp = flt.verify_sync(sync, step.t_ms)
        elif code == "V_FORGE_NO_FV":
            fv = tx.next_fv()
            payload = payload_for(seed, tx.serial)
            mac = MD.auth_mac_without_fv(tx.epoch, payload)
            frame = AuthFrame(
                AUTH_CAN_ID, tx.epoch, fv, payload, mac
            )
            tx.msg = fv.message
            tx.serial += 1
            tx.history.append(frame)
            ref_resp = ref.verify(frame, step.t_ms)
            flt_resp = flt.verify(frame, step.t_ms)
        elif code == "V_TAMPER_PAYLOAD":
            base = tx.build_next(seed)
            raw = bytearray(base.payload)
            raw[0] ^= 0x01
            forged = AuthFrame(
                base.can_id,
                base.epoch,
                base.fv,
                bytes(raw),
                base.mac,
            )
            tx.history[-1] = forged
            ref_resp = ref.verify(forged, step.t_ms)
            flt_resp = flt.verify(forged, step.t_ms)
        elif code == "V_FORGE_PREFIX":
            base = tx.build_next(seed)
            forged_mac = base.mac[:1] + bytes(MAC_LEN - 1)
            forged = AuthFrame(
                base.can_id,
                base.epoch,
                base.fv,
                base.payload,
                forged_mac,
            )
            tx.history[-1] = forged
            ref_resp = ref.verify(forged, step.t_ms)
            flt_resp = flt.verify(forged, step.t_ms)
        elif code == "V_SHORT_MAC":
            base = tx.build_next(seed)
            forged = AuthFrame(
                base.can_id,
                base.epoch,
                base.fv,
                base.payload,
                base.mac[:2],
            )
            tx.history[-1] = forged
            ref_resp = ref.verify(forged, step.t_ms)
            flt_resp = flt.verify(forged, step.t_ms)
        elif code == "V_BAD_MAC":
            base = tx.build_next(seed)
            bad = bytearray(base.mac)
            bad[0] ^= 0x80
            forged = AuthFrame(
                base.can_id,
                base.epoch,
                base.fv,
                base.payload,
                bytes(bad),
            )
            tx.history[-1] = forged
            ref_resp = ref.verify(forged, step.t_ms)
            flt_resp = flt.verify(forged, step.t_ms)
        elif code == "V_FORGE_DOMAIN":
            fv = tx.next_fv()
            payload = payload_for(seed, tx.serial)
            mac = MD.auth_mac(
                tx.epoch, fv, payload, domain=DOMAIN_GENERIC
            )
            frame = AuthFrame(
                AUTH_CAN_ID, tx.epoch, fv, payload, mac
            )
            tx.msg = fv.message
            tx.serial += 1
            tx.history.append(frame)
            ref_resp = ref.verify(frame, step.t_ms)
            flt_resp = flt.verify(frame, step.t_ms)
        elif code == "RESET_SESSION":
            tx.reset_session()
            ref.hard_reset_session(tx.trip, tx.reset)
            flt.hard_reset_session(tx.trip, tx.reset)
            resets += 1
            ref_resp = "RESET"
            flt_resp = "RESET"
        elif code == "ROTATE":
            tx.rotate(action.param)
            rotated = ref.rotate(action.param, step.t_ms)
            flt.rotate(action.param, step.t_ms)
            if rotated:
                rotations += 1
            ref_resp = f"ROTATE:{action.param}"
            flt_resp = f"ROTATE:{action.param}"
        elif code == "RELOAD_KEYS":
            flt.reload_keys(ref)
            ref_resp = "RELOAD"
            flt_resp = "RELOAD"
        elif code == "FORCED_BUILD":
            build_requests += 1
            ref_status, ref_att = build_result(
                action.param, ignore_budget=False
            )
            flt_status, flt_att = build_result(
                action.param,
                ignore_budget=(
                    "build_attempt_budget_ignored" in active_faults
                ),
            )
            build_attempts_ref += ref_att
            build_attempts_flt += flt_att
            if ref_status == STATUS_BUILD_BUDGET_EXHAUSTED:
                build_exhausted_ref += 1
            if flt_status == STATUS_BUILD_BUDGET_EXHAUSTED:
                build_exhausted_flt += 1
            build_hist[ref_status] = build_hist.get(ref_status, 0) + 1
            ref_resp = ref_status
            flt_resp = flt_status
        elif code != "IDLE":
            raise ValueError(f"unknown action {code}")

        if code in VERIFY_CODES:
            verify_requests += 1
            verify_hist[ref_resp] = verify_hist.get(ref_resp, 0) + 1
            if ref_resp == STATUS_ACCEPTED:
                verify_accepted += 1
            else:
                verify_rejected += 1
        if code == "RESYNC_TX":
            resync_requests += 1
            resync_hist[ref_resp] = resync_hist.get(ref_resp, 0) + 1
            if ref_resp == STATUS_RESYNC_ACCEPTED:
                resync_accepted += 1
            else:
                resync_rejected += 1

        log_before = len(mon.fault_log)
        ref_view = ref.view()
        flt_view = flt.view()
        converged = ref_view == flt_view
        mon.checkpoint(
            step.t_ms,
            action.ctx,
            ref_view=ref_view,
            flt_view=flt_view,
            ref_resp=ref_resp,
            flt_resp=flt_resp,
            converged=converged,
        )
        for when, reason in mon.fault_log[log_before:]:
            emit(when, "fault", reason)
            if has_faults and not (f_start <= when < f_end):
                out_of_window_fault_events += 1
        if collect_trace:
            emit(
                step.t_ms,
                "step",
                f"{code} -> ref={ref_resp} flt={flt_resp}",
            )

    first_event_t = (
        min(when for when, _ in mon.fault_log)
        if mon.fault_log
        else None
    )
    last_event_t = (
        max(when for when, _ in mon.fault_log)
        if mon.fault_log
        else None
    )
    recovered = True
    recovery_time_ms: int | None = None
    recovery_latency_ms: int | None = None
    if mon.fault_log:
        if mon.latched:
            recovered = False
        elif last_event_t is not None and mon.latched_cleared_t is not None:
            rt = max(
                last_event_t + ANOMALY_LATCH_MS,
                mon.latched_cleared_t,
            )
            recovered = rt < sched.end_ms
            recovery_time_ms = rt if recovered else None
            recovery_latency_ms = (
                rt - last_event_t if recovered else None
            )
        else:
            recovered = False

    state_digest = hashlib.sha256(
        repr((ref.state_key(), flt.state_key())).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "seed": seed,
        "seen_reasons": sorted(mon.fault_times),
        "reason_times": {k: mon.fault_times[k] for k in sorted(mon.fault_times)},
        "fault_counts": {
            k: mon.fault_counts[k] for k in sorted(mon.fault_counts)
        },
        "event_count": len(mon.fault_log),
        "first_event_time_ms": first_event_t,
        "last_event_time_ms": last_event_t,
        "recovered": recovered,
        "recovery_time_ms": recovery_time_ms,
        "recovery_latency_ms": recovery_latency_ms,
        "affected_domains": list(mon.active_domains()),
        "checkpoints": mon.checkpoints,
        "verify_requests": verify_requests,
        "resync_requests": resync_requests,
        "build_requests": build_requests,
        "verify_accepted": verify_accepted,
        "verify_rejected": verify_rejected,
        "resync_accepted": resync_accepted,
        "resync_rejected": resync_rejected,
        "rotations": rotations,
        "resets": resets,
        "dropped_frames": dropped_frames,
        "out_of_window_fault_events": out_of_window_fault_events,
        "build_attempts_ref": build_attempts_ref,
        "build_attempts_flt": build_attempts_flt,
        "build_exhausted_ref": build_exhausted_ref,
        "build_exhausted_flt": build_exhausted_flt,
        "verify_hist": verify_hist,
        "resync_hist": resync_hist,
        "build_hist": build_hist,
        "leak_copies_flt": flt.leak_copies,
        "state_converged_end": ref_view == flt_view,
        "state_digest_end": state_digest,
        "phases_run": list(phase_seen),
        "end_ms": sched.end_ms,
        "trace": trace,
    }


# ── 시나리오 · 정상 · 대조 ───────────────────────────────────────────────────


def _simulate(
    spec: ScenarioSpec,
    seed: int,
    *,
    inject: bool,
    collect_trace: bool = False,
) -> dict[str, Any]:
    faults = frozenset({spec.switch}) if inject else EMPTY_FAULTS
    raw = _run_timeline(
        seed,
        faults=faults,
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=ALL_PHASES,
        collect_trace=collect_trace,
    )
    raw["fault_start_ms"] = spec.fault_start_ms
    raw["fault_end_ms"] = spec.fault_end_ms
    raw["injected"] = inject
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


def _simulate_normal(
    family: str, seed: int
) -> dict[str, Any]:
    raw = _run_timeline(
        seed,
        faults=EMPTY_FAULTS,
        f_start=0,
        f_end=0,
        phases=NORMAL_PHASES[family],
    )
    raw["family"] = family
    raw["seed"] = seed
    return raw


def _sum_metric(
    results: Sequence[dict[str, Any]], name: str
) -> int:
    return sum(int(row[name]) for row in results)


def _sum_hist(
    results: Sequence[dict[str, Any]], name: str
) -> dict[str, int]:
    total: dict[str, int] = {}
    for row in results:
        hist: dict[str, int] = row[name]
        for key, value in hist.items():
            if value:
                total[key] = total.get(key, 0) + value
    return {k: total[k] for k in sorted(total)}


def _summarize_normal(
    family: str,
    results: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    false_alarms = sum(
        1 for r in results if int(r["event_count"]) > 0
    )
    per_trial = _stats([int(r["verify_requests"]) for r in results])
    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "verify_requests_total": _sum_metric(
            results, "verify_requests"
        ),
        "resync_requests_total": _sum_metric(
            results, "resync_requests"
        ),
        "build_requests_total": _sum_metric(results, "build_requests"),
        "verify_accepted_total": _sum_metric(
            results, "verify_accepted"
        ),
        "verify_rejected_total": _sum_metric(
            results, "verify_rejected"
        ),
        "resync_accepted_total": _sum_metric(
            results, "resync_accepted"
        ),
        "resync_rejected_total": _sum_metric(
            results, "resync_rejected"
        ),
        "rotations_total": _sum_metric(results, "rotations"),
        "resets_total": _sum_metric(results, "resets"),
        "dropped_frames_total": _sum_metric(
            results, "dropped_frames"
        ),
        "build_attempts_ref_total": _sum_metric(
            results, "build_attempts_ref"
        ),
        "build_attempts_flt_total": _sum_metric(
            results, "build_attempts_flt"
        ),
        "build_exhausted_ref_total": _sum_metric(
            results, "build_exhausted_ref"
        ),
        "build_exhausted_flt_total": _sum_metric(
            results, "build_exhausted_flt"
        ),
        "checkpoints_total": _sum_metric(results, "checkpoints"),
        "verify_hist_total": _sum_hist(results, "verify_hist"),
        "resync_hist_total": _sum_hist(results, "resync_hist"),
        "build_hist_total": _sum_hist(results, "build_hist"),
        "verify_requests_per_trial": per_trial,
        "event_count_total": _sum_metric(results, "event_count"),
        "phases": list(NORMAL_PHASES[family]),
    }


def run_normal_suite(
    normal_trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
) -> dict[str, Any]:
    families: dict[str, Any] = {}
    totals_rows: list[dict[str, Any]] = []
    for idx, family in enumerate(NORMAL_FAMILIES):
        results = [
            _simulate_normal(
                family,
                _normal_seed(base_seed, idx, trial),
            )
            for trial in range(normal_trials)
        ]
        summary = _summarize_normal(family, results)
        families[family] = summary
        totals_rows.append(summary)

    trials = sum(int(r["trials"]) for r in totals_rows)
    false_alarms = sum(int(r["false_alarms"]) for r in totals_rows)
    verify_hist: dict[str, int] = {}
    resync_hist: dict[str, int] = {}
    build_hist: dict[str, int] = {}
    for row in totals_rows:
        _merge_hist(verify_hist, row["verify_hist_total"])
        _merge_hist(resync_hist, row["resync_hist_total"])
        _merge_hist(build_hist, row["build_hist_total"])

    def total(name: str) -> int:
        return sum(int(row[name]) for row in totals_rows)

    return {
        "trials_per_family": normal_trials,
        "trials": trials,
        "false_alarms": false_alarms,
        "false_positive_rate_pct": (
            round(100.0 * false_alarms / trials, 4) if trials else 0.0
        ),
        "wilson95_upper_pct": wilson_upper_pct(false_alarms, trials),
        "verify_requests_total": total("verify_requests_total"),
        "resync_requests_total": total("resync_requests_total"),
        "build_requests_total": total("build_requests_total"),
        "verify_accepted_total": total("verify_accepted_total"),
        "verify_rejected_total": total("verify_rejected_total"),
        "resync_accepted_total": total("resync_accepted_total"),
        "resync_rejected_total": total("resync_rejected_total"),
        "rotations_total": total("rotations_total"),
        "resets_total": total("resets_total"),
        "dropped_frames_total": total("dropped_frames_total"),
        "build_attempts_ref_total": total(
            "build_attempts_ref_total"
        ),
        "build_attempts_flt_total": total(
            "build_attempts_flt_total"
        ),
        "build_exhausted_ref_total": total(
            "build_exhausted_ref_total"
        ),
        "build_exhausted_flt_total": total(
            "build_exhausted_flt_total"
        ),
        "checkpoints_total": total("checkpoints_total"),
        "verify_hist_total": {
            k: verify_hist[k] for k in sorted(verify_hist) if verify_hist[k]
        },
        "resync_hist_total": {
            k: resync_hist[k] for k in sorted(resync_hist) if resync_hist[k]
        },
        "build_hist_total": {
            k: build_hist[k] for k in sorted(build_hist) if build_hist[k]
        },
        "event_count_total": total("event_count_total"),
        "families": families,
    }


def _expected_reasons(spec: ScenarioSpec) -> list[str]:
    if spec.limitation:
        return []
    return [spec.key]


def _expected_domains(spec: ScenarioSpec) -> list[str]:
    if spec.limitation:
        return []
    return [spec.domain]


def summarize_scenario(
    spec: ScenarioSpec,
    results: Sequence[dict[str, Any]],
    controls: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    trials = len(results)
    expected_reasons = _expected_reasons(spec)
    detected = 0
    isolated = 0
    recovered = 0
    extra_seen: set[str] = set()
    reason_totals: Counter[str] = Counter()
    first_times: list[int] = []
    last_times: list[int] = []
    recovery_times: list[int] = []
    recovery_latencies: list[int] = []
    event_counts: list[int] = []
    checkpoints_list: list[int] = []
    out_of_window = 0
    converged_end = 0

    for row in results:
        seen = list(row["seen_reasons"])
        for reason in seen:
            reason_totals[reason] += int(row["fault_counts"][reason])
        extras = sorted(set(seen) - set(expected_reasons))
        extra_seen.update(extras)
        has_event = int(row["event_count"]) > 0
        reason_hit = all(r in seen for r in expected_reasons)
        is_detected = has_event and reason_hit and not extras
        if is_detected:
            detected += 1
        if not extras:
            isolated += 1
        if row["recovered"]:
            recovered += 1
        if row["state_converged_end"]:
            converged_end += 1
        # 결함 창 밖에서 발생한 사유 이벤트(오탐 후보)를 센다.
        if int(row["out_of_window_fault_events"]) > 0:
            out_of_window += 1
        if row["first_event_time_ms"] is not None:
            first_times.append(int(row["first_event_time_ms"]))
        if row["last_event_time_ms"] is not None:
            last_times.append(int(row["last_event_time_ms"]))
        if row["recovery_time_ms"] is not None:
            recovery_times.append(int(row["recovery_time_ms"]))
        if row["recovery_latency_ms"] is not None:
            recovery_latencies.append(int(row["recovery_latency_ms"]))
        event_counts.append(int(row["event_count"]))
        checkpoints_list.append(int(row["checkpoints"]))

    control_trials = len(controls)
    control_false_alarms = sum(
        1
        for row in controls
        if int(row["event_count"]) > 0
        or not bool(row["state_converged_end"])
    )

    def total(name: str) -> int:
        return _sum_metric(results, name)

    first_stats = _stats(first_times)
    first_detection = (
        int(round(first_stats["median"])) if first_stats else None
    )
    last_stats = _stats(last_times)
    last_event = (
        int(round(last_stats["median"])) if last_stats else None
    )
    detection_latency = None
    if first_detection is not None and not spec.limitation:
        detection_latency = first_detection - spec.fault_start_ms

    affected_domains = sorted(
        {
            FAULT_DOMAINS[reason]
            for reason in reason_totals
            if reason in FAULT_DOMAINS
        }
    )
    return {
        "label": spec.label,
        "domain": spec.domain,
        "family": spec.family,
        "switch": spec.switch,
        "description": spec.description,
        "limitation": spec.limitation,
        "expected_reasons": expected_reasons,
        "expected_domains": _expected_domains(spec),
        "fault_start_ms": spec.fault_start_ms,
        "fault_end_ms": spec.fault_end_ms,
        "trials": trials,
        "detected": detected,
        "isolated": isolated,
        "recovered": recovered,
        "control_trials": control_trials,
        "control_false_alarms": control_false_alarms,
        "affected_domains": affected_domains,
        "extra_reasons": sorted(extra_seen),
        "fault_counts_total": {
            k: int(reason_totals[k]) for k in sorted(reason_totals)
        },
        "event_count_total": sum(event_counts),
        "event_count_per_trial": _stats(event_counts),
        "first_detection_time_ms": first_detection,
        "detection_latency_ms": detection_latency,
        "last_event_time_ms": last_event,
        "recovery_time_ms": _stats(recovery_times),
        "recovery_latency_ms": _stats(recovery_latencies),
        "blast_radius": len(affected_domains),
        "exchanges": total("verify_requests"),
        "verify_requests": total("verify_requests"),
        "resync_requests": total("resync_requests"),
        "build_requests": total("build_requests"),
        "verify_accepted": total("verify_accepted"),
        "verify_rejected": total("verify_rejected"),
        "resync_accepted": total("resync_accepted"),
        "resync_rejected": total("resync_rejected"),
        "build_attempts_ref": total("build_attempts_ref"),
        "build_attempts_flt": total("build_attempts_flt"),
        "build_exhausted_ref": total("build_exhausted_ref"),
        "build_exhausted_flt": total("build_exhausted_flt"),
        "leak_copies_flt": total("leak_copies_flt"),
        "rotations": total("rotations"),
        "resets": total("resets"),
        "dropped_frames": total("dropped_frames"),
        "verify_hist": _sum_hist(results, "verify_hist"),
        "resync_hist": _sum_hist(results, "resync_hist"),
        "build_hist": _sum_hist(results, "build_hist"),
        "checkpoints_total": sum(checkpoints_list),
        "checkpoints_per_trial": _stats(checkpoints_list),
        "out_of_window_false_alarm_trials": out_of_window,
        "state_converged_end": converged_end == trials,
        "state_digest_end": results[0]["state_digest_end"],
    }


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _policy_vector() -> dict[str, Any]:
    return {
        "mac": "HMAC-SHA256",
        "mac_bits": MAC_BITS,
        "mac_hex_bytes": MAC_LEN,
        "domain_tags": [
            DOMAIN_AUTH,
            "FV_SYNC",
            DOMAIN_GENERIC,
        ],
        "fv_layout": "TripCounter 16b | ResetCounter 8b | MessageCounter 16b",
        "key_epochs": list(KEY_EPOCHS),
        "key_ids": {str(k): v for k, v in MD.KEY_IDS.items()},
        "freshness_window": FRESHNESS_WINDOW,
        "resync_window": RESYNC_WINDOW,
        "verify_fail_threshold": VERIFY_FAIL_THRESHOLD,
        "verify_lockout_ms": VERIFY_LOCKOUT_MS,
        "max_build_attempts": MAX_BUILD_ATTEMPTS,
        "key_grace_ms": KEY_GRACE_MS,
        "auth_can_id": f"0x{AUTH_CAN_ID:03X}",
        "fv_sync_can_id": f"0x{FV_SYNC_CAN_ID:03X}",
        "statuses": list(STATUS_ORDER),
        "domains": list(MD.DOMAIN_ORDER),
    }


def _seed_vector() -> dict[str, str]:
    sample_fv = FreshnessValue(1, 1, 1)
    sample_payload = bytes(range(1, 9))
    sample_frame = build_auth_frame(0, sample_fv, sample_payload)
    sync_frame = build_sync_frame(0, FreshnessValue(1, 1, 5))
    return {
        "base_seed": str(BASE_SEED),
        "seed_for_0": f"{seed_for(BASE_SEED, 0):016X}",
        "seed_for_1": f"{seed_for(BASE_SEED, 1):016X}",
        "key_epoch0_prefix": derive_epoch_key(0)[:8].hex().upper(),
        "key_epoch1_prefix": derive_epoch_key(1)[:8].hex().upper(),
        "key_epoch2_prefix": derive_epoch_key(2)[:8].hex().upper(),
        "fv_sample": FreshnessValue(1, 2, 0x1234).to_hex(),
        "mac_sample": sample_frame.mac.hex().upper(),
        "sync_mac_sample": sync_frame.mac.hex().upper(),
    }


def _accepted_after(
    rx: ReceiverState, epoch: int, fv: FreshnessValue, t_ms: int
) -> str:
    frame = build_auth_frame(epoch, fv, bytes(8))
    return rx.verify(frame, t_ms)


def _probe_frame(
    epoch: int, fv: FreshnessValue, payload: bytes = bytes(8)
) -> AuthFrame:
    return build_auth_frame(epoch, fv, payload)


def build_probe_vectors() -> list[dict[str, str]]:
    """고정 프로브 요청 → 응답(합성 수신기 1대)."""
    rows: list[dict[str, str]] = []

    def add(name: str, req: str, resp: str) -> None:
        rows.append({"name": name, "req": req, "resp": resp})

    add(
        "fv_pack_sample",
        "FV(1,2,0x1234).pack",
        FreshnessValue(1, 2, 0x1234).to_hex(),
    )
    add(
        "mac_sample_auth",
        "MAC e0 FV(1,1,1) 0102..08",
        build_auth_frame(
            0, FreshnessValue(1, 1, 1), bytes(range(1, 9))
        ).mac.hex().upper(),
    )
    add(
        "sync_mac_sample",
        "MAC e0 FV_SYNC(1,1,5)",
        build_sync_frame(0, FreshnessValue(1, 1, 5)).mac.hex().upper(),
    )

    rx = ReceiverState()
    add(
        "first_frame_accept",
        "verify e0 FV(1,1,1)",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 1), 0),
    )
    add(
        "duplicate_rejected",
        "verify e0 FV(1,1,1) again",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 1), 80),
    )
    add(
        "next_frame_accept",
        "verify e0 FV(1,1,2)",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 2), 160),
    )
    add(
        "older_rejected",
        "verify e0 FV(1,1,1) older",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 1), 240),
    )
    add(
        "fv_gap_rejected",
        "verify e0 FV(1,1,7) gap 5",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 7), 320),
    )
    add(
        "window_edge_accept",
        "verify e0 FV(1,1,6) delta 4",
        _accepted_after(rx, 0, FreshnessValue(1, 1, 6), 400),
    )

    bad = _probe_frame(0, FreshnessValue(1, 1, 7))
    raw = bytearray(bad.mac)
    raw[0] ^= 0x80
    bad_frame = AuthFrame(
        bad.can_id, bad.epoch, bad.fv, bad.payload, bytes(raw)
    )
    add(
        "bad_mac_rejected",
        "verify e0 FV(1,1,7) MAC xor 0x80",
        rx.verify(bad_frame, 480),
    )
    good = _probe_frame(0, FreshnessValue(1, 1, 7))
    short = AuthFrame(
        good.can_id, good.epoch, good.fv, good.payload, good.mac[:2]
    )
    add(
        "short_mac_rejected",
        "verify e0 FV(1,1,7) MAC 2B",
        rx.verify(short, 560),
    )

    lock_rx = ReceiverState()
    lock_results: list[str] = []
    for idx in range(3):
        base = _probe_frame(0, FreshnessValue(1, 1, idx + 1))
        raw2 = bytearray(base.mac)
        raw2[0] ^= 0x80
        lock_results.append(
            lock_rx.verify(
                AuthFrame(
                    base.can_id,
                    base.epoch,
                    base.fv,
                    base.payload,
                    bytes(raw2),
                ),
                idx * 80,
            )
        )
    add(
        "three_bad_macs_locked",
        "3 bad MACs at 0/80/160",
        lock_results[-1],
    )
    add(
        "lockout_rejects_valid",
        "verify e0 FV(1,1,4) at 240",
        _accepted_after(lock_rx, 0, FreshnessValue(1, 1, 4), 240),
    )
    add(
        "lockout_expires_accept",
        "verify e0 FV(1,1,4) at 640",
        _accepted_after(lock_rx, 0, FreshnessValue(1, 1, 4), 640),
    )

    key_rx = ReceiverState()
    key_rx.rotate(1, 4000)
    add(
        "grace_epoch_accept",
        "verify e0 FV(1,1,1) at 4080",
        _accepted_after(key_rx, 0, FreshnessValue(1, 1, 1), 4080),
    )
    add(
        "expired_epoch_reject",
        "verify e0 FV(1,1,2) at 4400",
        _accepted_after(key_rx, 0, FreshnessValue(1, 1, 2), 4400),
    )
    add(
        "active_epoch_accept",
        "verify e1 FV(1,1,2) at 4400",
        _accepted_after(key_rx, 1, FreshnessValue(1, 1, 2), 4400),
    )

    sync_rx = ReceiverState()
    _accepted_after(sync_rx, 0, FreshnessValue(1, 1, 1), 0)
    add(
        "resync_within_window_accept",
        "sync FV(1,1,13) delta 12",
        sync_rx.verify_sync(
            build_sync_frame(0, FreshnessValue(1, 1, 13)), 80
        ),
    )
    sync_rx2 = ReceiverState()
    _accepted_after(sync_rx2, 0, FreshnessValue(1, 1, 1), 0)
    add(
        "resync_beyond_window_reject",
        "sync FV(1,1,14) delta 13",
        sync_rx2.verify_sync(
            build_sync_frame(0, FreshnessValue(1, 1, 14)), 80
        ),
    )
    sync_rx3 = ReceiverState()
    _accepted_after(sync_rx3, 0, FreshnessValue(1, 1, 4), 0)
    add(
        "resync_rollback_reject",
        "sync FV(1,1,3) < 4",
        sync_rx3.verify_sync(
            build_sync_frame(0, FreshnessValue(1, 1, 3)), 80
        ),
    )

    add(
        "build_4_attempts_built",
        "forced_failures=3",
        build_result(3)[0],
    )
    add(
        "build_5_attempts_exhausted",
        "forced_failures=4",
        build_result(4)[0],
    )
    add(
        "builder_ignored_budget_built",
        "forced_failures=4 ignore_budget",
        build_result(4, ignore_budget=True)[0],
    )

    domain_rx = ReceiverState()
    fv = FreshnessValue(1, 1, 1)
    payload = bytes(range(1, 9))
    generic_mac = MD.auth_mac(
        0, fv, payload, domain=DOMAIN_GENERIC
    )
    add(
        "generic_domain_rejected",
        "verify e0 FV(1,1,1) MAC GENERIC",
        domain_rx.verify(
            AuthFrame(AUTH_CAN_ID, 0, fv, payload, generic_mac), 0
        ),
    )
    add(
        "auth_domain_accept",
        "verify e0 FV(1,1,1) MAC AUTH_PDU",
        domain_rx.verify(
            build_auth_frame(0, fv, payload), 80
        ),
    )
    no_fv_rx = ReceiverState()
    no_fv_mac = MD.auth_mac_without_fv(0, payload)
    add(
        "no_fv_binding_rejected",
        "verify e0 FV(1,1,1) MAC without FV",
        no_fv_rx.verify(
            AuthFrame(AUTH_CAN_ID, 0, fv, payload, no_fv_mac), 0
        ),
    )
    prefix_rx = ReceiverState()
    prefix_base = build_auth_frame(0, fv, payload)
    forged_mac = prefix_base.mac[:1] + bytes(MAC_LEN - 1)
    add(
        "prefix_only_mac_rejected",
        "verify e0 FV(1,1,1) MAC prefix+0000",
        prefix_rx.verify(
            AuthFrame(
                AUTH_CAN_ID, 0, fv, payload, forged_mac
            ),
            0,
        ),
    )
    return rows


def _trace_summary(
    spec: ScenarioSpec,
    seed: int,
    raw: dict[str, Any],
) -> dict[str, Any]:
    events: list[dict[str, Any]] = raw["trace"]
    kinds = Counter(str(ev["kind"]) for ev in events)
    step_events = [ev for ev in events if ev["kind"] == "step"]
    fault_events = [ev for ev in events if ev["kind"] == "fault"]
    return {
        "scenario": spec.key,
        "seed": seed,
        "first_phase": (
            events[0]["detail"] if events else ""
        ),
        "first_req": (
            step_events[0]["detail"] if step_events else ""
        ),
        "first_fault": (
            fault_events[0]["detail"] if fault_events else ""
        ),
        "event_count": len(events),
        "kinds": {k: kinds[k] for k in sorted(kinds)},
        "events": events,
        "fault_events": len(fault_events),
        "first_event_time_ms": raw["first_event_time_ms"],
        "recovery_time_ms": raw["recovery_time_ms"],
        "recovery_latency_ms": raw["recovery_latency_ms"],
        "state_digest_end": raw["state_digest_end"],
    }


def _thresholds() -> dict[str, Any]:
    probes = build_probe_vectors()
    return {
        "trials_per_scenario": DEFAULT_TRIALS,
        "normal_trials_per_family": DEFAULT_TRIALS,
        "mac_bits": MAC_BITS,
        "freshness_window": FRESHNESS_WINDOW,
        "resync_window": RESYNC_WINDOW,
        "verify_fail_threshold": VERIFY_FAIL_THRESHOLD,
        "verify_lockout_ms": VERIFY_LOCKOUT_MS,
        "max_build_attempts": MAX_BUILD_ATTEMPTS,
        "key_grace_ms": KEY_GRACE_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "step_ms": STEP_MS,
        "schedule_end_ms": END_MS,
        "schedule_steps": len(_BASE_SCHEDULE.steps),
        "schedule_phases": len(ALL_PHASES),
        "expected_scenarios": 14,
        "limitation_scenarios": 1,
        "scenario_count": len(SCENARIOS),
        "probe_vector_count": len(probes),
    }


def run_experiment(
    trials: int = DEFAULT_TRIALS,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_TRIALS,
) -> dict[str, Any]:
    started = time.time()
    scenarios_out: dict[str, Any] = {}
    total: dict[str, Any] = {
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
        "verify_requests": 0,
        "resync_requests": 0,
        "build_requests": 0,
        "verify_accepted": 0,
        "verify_rejected": 0,
        "resync_accepted": 0,
        "resync_rejected": 0,
        "fault_events": 0,
        "build_attempts_ref": 0,
        "build_attempts_flt": 0,
        "build_exhausted_ref": 0,
        "build_exhausted_flt": 0,
        "leak_copies_flt": 0,
        "rotations": 0,
        "resets": 0,
        "dropped_frames": 0,
    }
    scenario_results: dict[str, list[dict[str, Any]]] = {}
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
        scenario_results[spec.key] = results
        summary = summarize_scenario(spec, results, controls)
        scenarios_out[spec.key] = summary
        if spec.limitation:
            total["limitation_scenarios"] += 1
            total["limitation_trials"] += int(summary["trials"])
            total["limitation_detected"] += int(summary["detected"])
        else:
            total["target_scenarios"] += 1
            total["target_trials"] += int(summary["trials"])
            total["detected"] += int(summary["detected"])
        total["isolated"] += int(summary["isolated"])
        total["recovered"] += int(summary["recovered"])
        total["control_trials"] += int(summary["control_trials"])
        total["control_false_alarms"] += int(
            summary["control_false_alarms"]
        )
        total["exchanges"] += int(summary["exchanges"])
        total["verify_requests"] += int(summary["verify_requests"])
        total["resync_requests"] += int(summary["resync_requests"])
        total["build_requests"] += int(summary["build_requests"])
        total["verify_accepted"] += int(summary["verify_accepted"])
        total["verify_rejected"] += int(summary["verify_rejected"])
        total["resync_accepted"] += int(summary["resync_accepted"])
        total["resync_rejected"] += int(summary["resync_rejected"])
        total["fault_events"] += int(summary["event_count_total"])
        total["build_attempts_ref"] += int(
            summary["build_attempts_ref"]
        )
        total["build_attempts_flt"] += int(
            summary["build_attempts_flt"]
        )
        total["build_exhausted_ref"] += int(
            summary["build_exhausted_ref"]
        )
        total["build_exhausted_flt"] += int(
            summary["build_exhausted_flt"]
        )
        total["leak_copies_flt"] += int(summary["leak_copies_flt"])
        total["rotations"] += int(summary["rotations"])
        total["resets"] += int(summary["resets"])
        total["dropped_frames"] += int(summary["dropped_frames"])

    normal = run_normal_suite(normal_trials, base_seed)

    totals_out: dict[str, Any] = dict(total)
    lo, hi = wilson_interval_pct(
        int(total["detected"]), int(total["target_trials"])
    )
    totals_out["detection_rate_pct"] = (
        round(100.0 * total["detected"] / total["target_trials"], 4)
        if total["target_trials"]
        else 0.0
    )
    totals_out["wilson95_lower_pct"] = lo
    totals_out["wilson95_upper_pct"] = hi
    totals_out["limitation_wilson95_upper_pct"] = wilson_upper_pct(
        int(total["limitation_detected"]),
        int(total["limitation_trials"]),
    )
    totals_out["control_wilson95_upper_pct"] = wilson_upper_pct(
        int(total["control_false_alarms"]),
        int(total["control_trials"]),
    )
    totals_out["normal_trials"] = normal["trials"]
    totals_out["normal_false_alarms"] = normal["false_alarms"]
    totals_out["normal_wilson95_upper_pct"] = normal[
        "wilson95_upper_pct"
    ]

    runtime = round(time.time() - started, 3)
    vectors = build_vectors(
        totals_out, base_seed, scenario_results, trials
    )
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


def build_vectors(
    totals: dict[str, Any],
    base_seed: int,
    scenario_results: dict[str, list[dict[str, Any]]],
    trials: int,
) -> dict[str, Any]:
    trace_spec = SCENARIO_BY_KEY[TRACE_SCENARIO]
    trace_stream = SCENARIO_ORDER.index(TRACE_SCENARIO)
    trace_seed = _trial_seed(
        base_seed, trace_stream, TRACE_TRIAL
    )
    trace_raw = _simulate(
        trace_spec,
        trace_seed,
        inject=True,
        collect_trace=True,
    )
    trace = _trace_summary(trace_spec, trace_seed, trace_raw)
    replay_raw = _simulate(
        trace_spec, trace_seed, inject=True, collect_trace=False
    )
    probes = build_probe_vectors()
    wilson = {
        "zero_n600": list(wilson_interval_pct(0, 600)),
        "zero_n200": list(wilson_interval_pct(0, 200)),
        "full_n200": list(wilson_interval_pct(200, 200)),
        "n180_n200": list(wilson_interval_pct(180, 200)),
        "zero_n2800": list(wilson_interval_pct(0, 2800)),
        "full_target": list(
            wilson_interval_pct(
                int(totals["detected"]), int(totals["target_trials"])
            )
        ),
        "zero_n3000": list(wilson_interval_pct(0, 3000)),
        "zero_n1400": list(wilson_interval_pct(0, 1400)),
        "zero_n200_limit": list(wilson_interval_pct(0, 200)),
    }
    return {
        "policy": _policy_vector(),
        "seeds": _seed_vector(),
        "probe_vectors": probes,
        "trace": trace,
        "replay": {
            "scenario": trace_spec.key,
            "seed": trace_seed,
            "digest_a": trace_raw["state_digest_end"],
            "digest_b": replay_raw["state_digest_end"],
            "match": (
                trace_raw["state_digest_end"]
                == replay_raw["state_digest_end"]
            ),
        },
        "wilson": wilson,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #23 SecOC CMAC 시뮬레이션"
    )
    parser.add_argument("--json", help="결과 JSON 경로")
    parser.add_argument(
        "--trials", type=int, default=DEFAULT_TRIALS
    )
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_TRIALS
    )
    parser.add_argument("--seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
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
