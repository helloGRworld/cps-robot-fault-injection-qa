"""차량 SW QA #17 — 테스트 순서 셔플링·격리(polluter/victim) 결함 주입.

경로: 시험 스케줄(셔플 세션 3회 → 쌍 행렬 90쌍 → 진단기 자체 시험 →
재시도 자체 시험 → 단독 기준선) → 가상 테스트 하네스(캐리어 4종·RNG·클리너)
→ 감독관(7개 도메인 불변식 감시).

  · 정상 3갈래 × 200회 — 셔플 세션, 쌍 행렬 인증, 진단기·재시도 자체 시험
  · 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회
     1. singleton_state_residue — 정리(singleton)가 cfg.mode 를 되돌리지 않음
     2. tmpdir_leftover — 정리가 export.bin 을 지우지 않음
     3. env_var_pollution — 정리가 QA_MODE 를 되돌리지 않음
     4. timer_cache_not_reset — 정리가 캐시·타이머를 비우지 않음
     5. rng_seed_leak — 테스트별 RNG 재시드 누수
     6. polluter_victim_sequential — polluter 바로 뒤 victim 판정이 뒤집힘
     7. pair_backtrace_wrong_polluter — 쌍 역추적이 틀린 polluter 지목
     8. pair_backtrace_missing — 쌍 역추적이 polluter 미지목
     9. prefix_backtrace_not_minimal — prefix 역추적이 최소 집합이 아님
    10. prefix_backtrace_failed — prefix 역추적 실패(빈 집합)
    11. teardown_cleaner_omitted — 클리너(teardown) 실행 누락
    12. retry_masks_order_dependent — 재시도 통과가 순서 의존 실패를 가림
    13. shuffle_seed_not_applied — 셔플 시드 무시(정규 순서 고정)
    14. shuffle_permutation_incomplete — 셔플 순열 누락·중복
    15. latency_pollution_no_outcome_change — 지연 오염(의도된 한계)
  · 같은 시드 정상 대조 200회/종(결함 끔) → 오탐 0 확인

실제 pytest·CI 러너·차량 ECU 가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/order_isolation_shuffle/isolation_sim.py \\
        --json reports/vehicle-sw-orderiso17/run.json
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

from experiments.vehicle_sw.order_isolation_shuffle.isolation_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    BASELINE_STATE,
    BODY_OFFSET_MS,
    CANARY_PAIR_PROBES,
    CANARY_PREFIX_PROBES,
    CANARY_VICTIM,
    CHECK_OFFSET_MS,
    DEFAULT_TRIALS,
    DIAG_START_MS,
    DIAG_STEP_MS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    PAIR_DECISION_MS,
    PAIR_FIRST_BODY_MS,
    PAIR_FIRST_CHECK_MS,
    PAIR_FIRST_TEARDOWN_MS,
    PAIR_SECOND_BODY_MS,
    PAIR_SECOND_CHECK_MS,
    PAIR_SECOND_TEARDOWN_MS,
    PAIR_SLOT_MS,
    PAIR_START_MS,
    PREFIX_DECISION_MS,
    RETRY_CHECK_MS,
    RETRY_VERIFY_MS,
    SESSION_COUNT,
    SESSION_MS,
    SIM_END_MS,
    SOLO_START_MS,
    SUITE,
    SUITE_SPECS,
    TEARDOWN_OFFSET_MS,
    TEST_SLOT_MS,
    TICK_MS,
    TRACE_VERIFY_MS,
    CheckRecord,
    Harness,
    IsolationMonitor,
    SplitMix64,
    StateView,
    diagnose_pair,
    diagnose_prefix,
    fault_code_hex,
    reference_draw,
    reference_order,
    rng_seed_for,
    session_seed_for,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #17: 테스트 순서 셔플·격리"
EXPERIMENT = "vehicle_sw/order_isolation_shuffle"

ALL_PHASES: tuple[str, ...] = ("sessions", "pairs", "canary", "retry", "solo")

NORMAL_FAMILIES: tuple[str, ...] = (
    "normal_shuffle_sessions",
    "normal_pair_certificate",
    "normal_diagnoser_selftest",
)

NORMAL_PHASES: dict[str, tuple[str, ...]] = {
    "normal_shuffle_sessions": ("sessions",),
    "normal_pair_certificate": ("pairs",),
    "normal_diagnoser_selftest": ("canary", "retry", "solo"),
}

NORMAL_FAMILY_LABELS: dict[str, str] = {
    "normal_shuffle_sessions": (
        "셔플 세션 3회(세션마다 10테스트 · 30테스트 실행)"
    ),
    "normal_pair_certificate": "쌍 행렬 인증(순서 쌍 90 · 180테스트 실행)",
    "normal_diagnoser_selftest": (
        "진단기 자체 시험 · 재시도 자체 시험 · 단독 기준선 10테스트"
    ),
}


def reason_label(key: str) -> str:
    """감독관 사유 키를 한글 라벨로."""
    return FAULT_LABELS.get(key, key)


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


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="singleton_state_residue",
        label="전역 싱글턴 상태 잔류(cfg.mode)",
        family="state",
        description=(
            "0~1000 ms(세션 1) test_config_override(A)의 정리가 끝나도 "
            "전역 싱글턴 cfg.mode 가 sport 그대로 남는다. 정리 직후 점검에서 "
            "잔류를 기록하고, 같은 세션 뒤에 test_config_default(B)가 오면 "
            "판정이 뒤집히지만 잔류 cascade 로 묶는다. 세션 2(새 하네스)의 "
            "첫 점검에서 베이스라인이 확인되며 복구된다."
        ),
        switches=("singleton_clean_skip",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("singleton_residue",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="tmpdir_leftover",
        label="임시 파일(export.bin) 잔해",
        family="state",
        description=(
            "0~1000 ms test_export_artifact(E)의 정리가 export.bin 을 지우지 "
            "않아 임시 디렉터리에 잔해가 남는다. 정리 직후 점검에서 "
            "tmpdir_residue 를 기록하고, 뒤에 test_workspace_clean(F)이 오면 "
            "판정이 뒤집히지만 잔류 cascade 로 묶는다."
        ),
        switches=("tmp_clean_skip",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("tmpdir_residue",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="env_var_pollution",
        label="환경변수(QA_MODE) 오염 잔류",
        family="state",
        description=(
            "0~1000 ms test_env_override(C)의 정리가 QA_MODE=hil 을 지우지 "
            "않아 환경변수가 오염된 채 남는다. 정리 직후 점검에서 "
            "env_residue 를 기록하고, 뒤에 test_env_default(D)가 오면 "
            "판정이 뒤집히지만 잔류 cascade 로 묶는다."
        ),
        switches=("env_clean_skip",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("env_residue",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="timer_cache_not_reset",
        label="타이머·캐시 미초기화 잔류",
        family="state",
        description=(
            "0~1000 ms test_cache_warmup(G)의 정리가 캐시 speed=42 와 타이머 "
            "refresh 를 비우지 않는다. 정리 직후 점검에서 cache_residue 를 "
            "기록하고, 뒤에 test_cache_cold(H)가 오면 판정이 뒤집히지만 "
            "잔류 cascade 로 묶는다."
        ),
        switches=("cache_clean_skip",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("cache_residue",),
        expected_affected=("STATE",),
    ),
    ScenarioSpec(
        key="rng_seed_leak",
        label="테스트별 RNG 시드 비고정 누수",
        family="rng",
        description=(
            "0~1000 ms 테스트 본문 직전의 RNG 재시드를 건너뛴다. RNG 소비 "
            "테스트(I·J)는 고정 상수 시드에서 이어지는 스트림으로 난수를 "
            "뽑아 테스트 시드 기준값과 달라진다. 두 RNG 테스트 모두 이유를 "
            "기록하고, 세션 2의 첫 RNG 테스트가 정상 재시드로 기준값과 "
            "일치하며 복구된다."
        ),
        switches=("rng_reseed_skip",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("rng_seed_mismatch",),
        expected_affected=("RNG",),
    ),
    ScenarioSpec(
        key="polluter_victim_sequential",
        label="polluter→victim 순차 오염(순서 의존 판정)",
        family="order",
        description=(
            "3000~6600 ms(쌍 행렬 구간) polluter 바로 뒤에 victim 이 실행되면 "
            "상태 캐리어 스냅샷은 깨끗한데도 victim 판정만 FAIL 로 뒤집힌다. "
            "쌍 행렬의 (A→B)·(C→D)·(E→F)·(G→H) 네 쌍이 걸리고, 감독관은 "
            "잔류가 없으므로 ORDER 도메인의 order_dependent_verdict 로 "
            "기록한다."
        ),
        switches=("sequential_leak",),
        fault_start_ms=3000,
        fault_end_ms=6600,
        expected_reasons=("order_dependent_verdict",),
        expected_affected=("ORDER",),
    ),
    ScenarioSpec(
        key="pair_backtrace_wrong_polluter",
        label="쌍 역추적이 틀린 polluter 지목",
        family="trace",
        description=(
            "6600~7100 ms 진단기 자체 시험(카나리아)에서 쌍 역추적 결정이 "
            "실제 polluter A 대신 E 를 지목한다. 7000 ms 결정에서 "
            "pair_polluter_wrong 을 기록하고, 7500 ms prefix 결정이 정상 "
            "답을 내며 TRACE 래치가 풀린다."
        ),
        switches=("diag_pair_wrong",),
        fault_start_ms=6600,
        fault_end_ms=7100,
        expected_reasons=("pair_polluter_wrong",),
        expected_affected=("TRACE",),
    ),
    ScenarioSpec(
        key="pair_backtrace_missing",
        label="쌍 역추적이 polluter 미지목",
        family="trace",
        description=(
            "6600~7100 ms 진단기 자체 시험에서 쌍 역추적 결정이 polluter 를 "
            "지목하지 못한다(없음). 7000 ms 결정에서 pair_polluter_missing "
            "을 기록하고, 7500 ms prefix 결정이 정상 답을 내며 복구된다."
        ),
        switches=("diag_pair_missing",),
        fault_start_ms=6600,
        fault_end_ms=7100,
        expected_reasons=("pair_polluter_missing",),
        expected_affected=("TRACE",),
    ),
    ScenarioSpec(
        key="prefix_backtrace_not_minimal",
        label="prefix 역추적이 최소 집합이 아님",
        family="trace",
        description=(
            "6600~7600 ms 진단기 자체 시험에서 prefix 축소 결정이 최소 집합 "
            "{A} 대신 여분 E 를 포함한 {A, E} 를 낸다. 7500 ms 결정에서 "
            "prefix_not_minimal 을 기록하고, 7600 ms 진단 재확인이 정상 "
            "답을 내며 복구된다."
        ),
        switches=("diag_prefix_superset",),
        fault_start_ms=6600,
        fault_end_ms=7600,
        expected_reasons=("prefix_not_minimal",),
        expected_affected=("TRACE",),
    ),
    ScenarioSpec(
        key="prefix_backtrace_failed",
        label="prefix 역추적 실패(빈 집합)",
        family="trace",
        description=(
            "6600~7600 ms 진단기 자체 시험에서 prefix 축소 결정이 실패해 "
            "빈 집합을 낸다. 7500 ms 결정에서 prefix_backtrace_failed 를 "
            "기록하고, 7600 ms 진단 재확인이 정상 답을 내며 복구된다."
        ),
        switches=("diag_prefix_empty",),
        fault_start_ms=6600,
        fault_end_ms=7600,
        expected_reasons=("prefix_backtrace_failed",),
        expected_affected=("TRACE",),
    ),
    ScenarioSpec(
        key="teardown_cleaner_omitted",
        label="클리너(teardown) 실행 누락",
        family="teardown",
        description=(
            "0~1000 ms test_config_override(A)의 클리너(teardown) 자체가 "
            "실행되지 않는다. 정리 기록 누락을 teardown_missing 으로 "
            "기록하고, 그 정리가 지워야 했던 캐리어의 잔류와 victim 판정 "
            "뒤집힘은 누락 cascade 로 묶어 다른 사유로 세지 않는다."
        ),
        switches=("teardown_omit_A",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("teardown_missing",),
        expected_affected=("TEARDOWN",),
    ),
    ScenarioSpec(
        key="retry_masks_order_dependent",
        label="재시도 통과로 순서 의존 실패 마스킹",
        family="retry",
        description=(
            "7700~7900 ms 재시도 자체 시험에서 첫 시도 FAIL 뒤의 재시도를 "
            "깨끗한 문맥에서 다시 돌려 PASS 로 만들고 '깜빡임(flaky)'으로 "
            "기록한다. 7800 ms 점검에서 retry_masked_failure 를 기록하고, "
            "7900 ms 재확인(다시 FAIL·persistent)에서 복구된다."
        ),
        switches=("retry_clean_context",),
        fault_start_ms=7700,
        fault_end_ms=7900,
        expected_reasons=("retry_masked_failure",),
        expected_affected=("RETRY",),
    ),
    ScenarioSpec(
        key="shuffle_seed_not_applied",
        label="셔플 시드 무시(정규 순서 고정)",
        family="shuffle",
        description=(
            "0~1000 ms(세션 1) 셔플이 세션 시드를 무시해 정규 순서(A~J)로 "
            "돈다. 세션 시작의 순서 점검에서 기준 순열과 다르므로 "
            "shuffle_order_mismatch 를 기록하고, 세션 2의 정상 셔플에서 "
            "복구된다."
        ),
        switches=("shuffle_ignore_seed",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("shuffle_order_mismatch",),
        expected_affected=("SHUFFLE",),
    ),
    ScenarioSpec(
        key="shuffle_permutation_incomplete",
        label="셔플 순열 누락·중복(커버리지 구멍)",
        family="shuffle",
        description=(
            "0~1000 ms(세션 1) 셔플 결과의 마지막 테스트를 첫 테스트의 "
            "복사본으로 바꿔 한 테스트는 빠지고 다른 테스트는 두 번 돈다. "
            "세션 시작의 순서 점검에서 순열 완전성이 깨진 것을 "
            "shuffle_permutation_incomplete 로 기록하고, 세션 2의 정상 "
            "셔플에서 복구된다."
        ),
        switches=("shuffle_drop_last",),
        fault_start_ms=0,
        fault_end_ms=1000,
        expected_reasons=("shuffle_permutation_incomplete",),
        expected_affected=("SHUFFLE",),
    ),
    ScenarioSpec(
        key="latency_pollution_no_outcome_change",
        label="지연 오염(판정·캐리어 무변화 · 의도된 한계)",
        family="limitation",
        description=(
            "0~9000 ms polluter 가 같은 하네스의 다음 테스트를 빠르게 만든다"
            "(본문 10 ms → 4 ms). 판정·캐리어·순서·진단 답은 모두 정상 "
            "규칙과 같아 감독관은 아무 사유도 기록하지 못한다(의도된 한계)."
        ),
        switches=("latency_pollution",),
        fault_start_ms=0,
        fault_end_ms=9000,
        expected_reasons=(),
        expected_affected=(),
        detect_expected=False,
        limitation=True,
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}
SCENARIO_ORDER: tuple[str, ...] = tuple(s.key for s in SCENARIOS)
SCENARIO_FAULTS: dict[str, frozenset[str]] = {
    s.key: frozenset(s.switches) for s in SCENARIOS
}

#: victim 키 → polluter 키(쌍 행렬 순차 오염 판정용).
POLLUTER_OF_VICTIM: dict[str, str] = {
    spec.key: spec.polluter
    for spec in SUITE_SPECS
    if spec.polluter is not None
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


def _active_at(
    switches: frozenset[str], f_start: int, f_end: int, t: int
) -> frozenset[str]:
    if f_start <= t < f_end:
        return switches
    return EMPTY_FAULTS


# ── 타임라인 실행(시나리오·정상 공용) ────────────────────────────────────────


def _run_timeline(
    seed: int,
    *,
    switches: frozenset[str] = EMPTY_FAULTS,
    f_start: int = 0,
    f_end: int = 0,
    phases: Sequence[str] = ALL_PHASES,
    collect_trace: bool = False,
) -> dict[str, Any]:
    """스케줄 1회를 하네스·감독관 위에서 실행하고 관측 집계를 돌려준다."""
    monitor = IsolationMonitor()
    trace: list[dict[str, Any]] = []

    def emit(t: int, kind: str, detail: str) -> None:
        if collect_trace:
            trace.append({"t": t, "kind": kind, "detail": detail})

    def drain_faults(start: int) -> None:
        if not collect_trace:
            return
        for when, kind in monitor.fault_log[start:]:
            trace.append({"t": when, "kind": "fault", "detail": kind})

    runs = 0
    session_runs = 0
    pair_runs = 0
    solo_runs = 0
    teardown_clean = 0
    teardown_missing = 0
    order_checks = 0
    pairs = 0
    pair_failures = 0
    canary_steps = 0
    retries = 0
    fast_runs = 0
    body_ms_total = 0
    failed_verdicts = 0

    # ── 셔플 세션 3회 ───────────────────────────────────────────────────────
    if "sessions" in phases:
        for s in range(SESSION_COUNT):
            session_seed = session_seed_for(seed, s)
            t_session = s * SESSION_MS
            order = list(reference_order(session_seed))
            at_start = _active_at(switches, f_start, f_end, t_session)
            if "shuffle_ignore_seed" in at_start:
                order = list(SUITE)
            if "shuffle_drop_last" in at_start:
                order = order[:-1] + [order[0]]
            log_before = len(monitor.fault_log)
            monitor.observe_order(t_session, order, session_seed)
            order_checks += 1
            emit(t_session, "order", f"session_{s}:" + ",".join(order))
            drain_faults(log_before)
            harness = Harness()
            for pos, key in enumerate(order):
                t0 = t_session + pos * TEST_SLOT_MS
                faults_body = _active_at(
                    switches, f_start, f_end, t0 + BODY_OFFSET_MS
                )
                verdict, draws, body_ms = harness.run_body(
                    key, session_seed, faults_body
                )
                fast_runs += 1 if body_ms < 10 else 0
                body_ms_total += body_ms
                td = harness.run_teardown(
                    key,
                    _active_at(
                        switches, f_start, f_end, t0 + TEARDOWN_OFFSET_MS
                    ),
                )
                if td == "missing":
                    teardown_missing += 1
                elif td == "clean":
                    teardown_clean += 1
                log_before = len(monitor.fault_log)
                monitor.observe_check(
                    t0 + CHECK_OFFSET_MS,
                    CheckRecord(
                        t=t0 + CHECK_OFFSET_MS,
                        test=key,
                        verdict=verdict,
                        draws=draws,
                        state=harness.state_view(),
                        teardown=td,
                    ),
                    session_seed,
                )
                runs += 1
                session_runs += 1
                emit(t0 + BODY_OFFSET_MS, "run", f"{key}:{verdict}")
                if td != "not_applicable":
                    emit(t0 + TEARDOWN_OFFSET_MS, "teardown", f"{key}:{td}")
                drain_faults(log_before)

    # ── 쌍 행렬 90쌍 ────────────────────────────────────────────────────────
    if "pairs" in phases:
        k = 0
        for first in SUITE:
            for second in SUITE:
                if first == second:
                    continue
                p0 = PAIR_START_MS + k * PAIR_SLOT_MS
                session_seed = session_seed_for(seed, 1000 + k)
                k += 1
                pairs += 1
                harness = Harness()
                for part, key in enumerate((first, second)):
                    if part == 0:
                        t_body = p0 + PAIR_FIRST_BODY_MS
                        t_td = p0 + PAIR_FIRST_TEARDOWN_MS
                        t_check = p0 + PAIR_FIRST_CHECK_MS
                    else:
                        t_body = p0 + PAIR_SECOND_BODY_MS
                        t_td = p0 + PAIR_SECOND_TEARDOWN_MS
                        t_check = p0 + PAIR_SECOND_CHECK_MS
                    faults_body = _active_at(
                        switches, f_start, f_end, t_body
                    )
                    verdict, draws, body_ms = harness.run_body(
                        key, session_seed, faults_body
                    )
                    fast_runs += 1 if body_ms < 10 else 0
                    body_ms_total += body_ms
                    if part == 1 and "sequential_leak" in faults_body:
                        if POLLUTER_OF_VICTIM.get(key) == first:
                            verdict = "FAIL"
                    td = harness.run_teardown(
                        key,
                        _active_at(switches, f_start, f_end, t_td),
                    )
                    if td == "missing":
                        teardown_missing += 1
                    elif td == "clean":
                        teardown_clean += 1
                    log_before = len(monitor.fault_log)
                    monitor.observe_check(
                        t_check,
                        CheckRecord(
                            t=t_check,
                            test=key,
                            verdict=verdict,
                            draws=draws,
                            state=harness.state_view(),
                            teardown=td,
                        ),
                        session_seed,
                    )
                    runs += 1
                    pair_runs += 1
                    if part == 1 and verdict == "FAIL":
                        pair_failures += 1
                        emit(t_check, "pair", f"{first}->{second}:FAIL")
                    drain_faults(log_before)
        emit(PAIR_START_MS + 90 * PAIR_SLOT_MS, "pairs", f"pairs={pairs}")

    # ── 진단기 자체 시험(카나리아) ──────────────────────────────────────────
    if "canary" in phases:
        step_t = DIAG_START_MS
        for _first, _victim, _verdict in CANARY_PAIR_PROBES:
            canary_steps += 1
            step_t += DIAG_STEP_MS
        for _seq, _verdict in CANARY_PREFIX_PROBES:
            canary_steps += 1
            step_t += DIAG_STEP_MS
        pair_answer = diagnose_pair(CANARY_PAIR_PROBES)
        at_pair = _active_at(switches, f_start, f_end, PAIR_DECISION_MS)
        if "diag_pair_wrong" in at_pair:
            pair_answer = "E"
        if "diag_pair_missing" in at_pair:
            pair_answer = None
        log_before = len(monitor.fault_log)
        monitor.observe_pair_decision(PAIR_DECISION_MS, pair_answer)
        emit(PAIR_DECISION_MS, "diagnose", f"pair={pair_answer or '-'}")
        drain_faults(log_before)
        prefix_answer = diagnose_prefix(CANARY_PREFIX_PROBES, CANARY_VICTIM)
        at_prefix = _active_at(switches, f_start, f_end, PREFIX_DECISION_MS)
        if "diag_prefix_superset" in at_prefix:
            prefix_answer = ("A", "E")
        if "diag_prefix_empty" in at_prefix:
            prefix_answer = ()
        log_before = len(monitor.fault_log)
        monitor.observe_prefix_decision(PREFIX_DECISION_MS, prefix_answer)
        emit(
            PREFIX_DECISION_MS,
            "diagnose",
            "prefix=" + (",".join(prefix_answer) or "-"),
        )
        drain_faults(log_before)
        at_verify = _active_at(switches, f_start, f_end, TRACE_VERIFY_MS)
        v_pair = diagnose_pair(CANARY_PAIR_PROBES)
        v_prefix = diagnose_prefix(CANARY_PREFIX_PROBES, CANARY_VICTIM)
        if "diag_pair_wrong" in at_verify:
            v_pair = "E"
        if "diag_pair_missing" in at_verify:
            v_pair = None
        if "diag_prefix_superset" in at_verify:
            v_prefix = ("A", "E")
        if "diag_prefix_empty" in at_verify:
            v_prefix = ()
        log_before = len(monitor.fault_log)
        monitor.observe_trace_verify(TRACE_VERIFY_MS, v_pair, v_prefix)
        emit(
            TRACE_VERIFY_MS,
            "diagnose",
            f"verify pair={v_pair or '-'} "
            "prefix=" + (",".join(v_prefix) or "-"),
        )
        drain_faults(log_before)

    # ── 재시도 자체 시험 ────────────────────────────────────────────────────
    if "retry" in phases:
        retries += 1
        masked = "retry_clean_context" in _active_at(
            switches, f_start, f_end, RETRY_CHECK_MS
        )
        retry_verdict = "PASS" if masked else "FAIL"
        record = "masked" if masked else "persistent"
        log_before = len(monitor.fault_log)
        monitor.observe_retry(
            RETRY_CHECK_MS, "FAIL", retry_verdict, record
        )
        emit(
            RETRY_CHECK_MS,
            "retry",
            f"attempt1=FAIL,retry={retry_verdict},{record}",
        )
        drain_faults(log_before)
        masked_v = "retry_clean_context" in _active_at(
            switches, f_start, f_end, RETRY_VERIFY_MS
        )
        v_verdict = "PASS" if masked_v else "FAIL"
        v_record = "masked" if masked_v else "persistent"
        log_before = len(monitor.fault_log)
        monitor.observe_retry(
            RETRY_VERIFY_MS, "FAIL", v_verdict, v_record
        )
        emit(
            RETRY_VERIFY_MS,
            "retry",
            f"verify retry={v_verdict},{v_record}",
        )
        drain_faults(log_before)

    # ── 단독(격리) 기준선 ───────────────────────────────────────────────────
    if "solo" in phases:
        for idx, key in enumerate(SUITE):
            t0 = SOLO_START_MS + idx * TEST_SLOT_MS
            session_seed = session_seed_for(seed, 2000 + idx)
            harness = Harness()
            verdict, draws, body_ms = harness.run_body(
                key,
                session_seed,
                _active_at(switches, f_start, f_end, t0 + BODY_OFFSET_MS),
            )
            fast_runs += 1 if body_ms < 10 else 0
            body_ms_total += body_ms
            td = harness.run_teardown(
                key,
                _active_at(
                    switches, f_start, f_end, t0 + TEARDOWN_OFFSET_MS
                ),
            )
            if td == "missing":
                teardown_missing += 1
            elif td == "clean":
                teardown_clean += 1
            log_before = len(monitor.fault_log)
            monitor.observe_check(
                t0 + CHECK_OFFSET_MS,
                CheckRecord(
                    t=t0 + CHECK_OFFSET_MS,
                    test=key,
                    verdict=verdict,
                    draws=draws,
                    state=harness.state_view(),
                    teardown=td,
                ),
                session_seed,
            )
            runs += 1
            solo_runs += 1
            emit(t0 + BODY_OFFSET_MS, "solo", f"{key}:{verdict}")
            drain_faults(log_before)

    if collect_trace:
        trace.sort(key=lambda ev: (int(ev["t"]), str(ev["kind"])))

    failed_verdicts = monitor.failed_verdicts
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
        "observed_checks": monitor.observed_checks,
        "observed_orders": monitor.observed_orders,
        "observed_pair_decisions": monitor.observed_pair_decisions,
        "observed_prefix_decisions": monitor.observed_prefix_decisions,
        "observed_retries": monitor.observed_retries,
        "runs": runs,
        "session_runs": session_runs,
        "pair_runs": pair_runs,
        "solo_runs": solo_runs,
        "teardown_clean": teardown_clean,
        "teardown_missing": teardown_missing,
        "order_checks": order_checks,
        "pairs": pairs,
        "pair_failures": pair_failures,
        "canary_steps": canary_steps,
        "retries": retries,
        "fast_runs": fast_runs,
        "body_ms_total": body_ms_total,
        "failed_verdicts": failed_verdicts,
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
        "runs": raw["runs"],
        "pair_failures": raw["pair_failures"],
        "failed_verdicts": raw["failed_verdicts"],
        "fast_runs": raw["fast_runs"],
        "body_ms_total": raw["body_ms_total"],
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
        "runs": _stats([r["runs"] for r in results]),
        "session_runs": _stats([r["session_runs"] for r in results]),
        "pair_runs": _stats([r["pair_runs"] for r in results]),
        "solo_runs": _stats([r["solo_runs"] for r in results]),
        "order_checks": _stats([r["order_checks"] for r in results]),
        "pairs": _stats([r["pairs"] for r in results]),
        "pair_failures": _stats([r["pair_failures"] for r in results]),
        "canary_steps": _stats([r["canary_steps"] for r in results]),
        "retries": _stats([r["retries"] for r in results]),
        "teardown_clean": _stats([r["teardown_clean"] for r in results]),
        "teardown_missing": _stats([r["teardown_missing"] for r in results]),
        "fast_runs": _stats([r["fast_runs"] for r in results]),
        "body_ms_total": _stats([r["body_ms_total"] for r in results]),
        "failed_verdicts": _stats([r["failed_verdicts"] for r in results]),
        "control_trials": len(controls),
        "control_false_alarms": sum(1 for c in controls if c["false_alarm"]),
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

    return {
        "family": family,
        "label": NORMAL_FAMILY_LABELS[family],
        "trials": trials,
        "false_alarms": false_alarms,
        "runs_total": _tot("runs"),
        "session_runs_total": _tot("session_runs"),
        "pair_runs_total": _tot("pair_runs"),
        "solo_runs_total": _tot("solo_runs"),
        "order_checks_total": _tot("order_checks"),
        "pairs_total": _tot("pairs"),
        "canary_steps_total": _tot("canary_steps"),
        "retries_total": _tot("retries"),
        "teardown_clean_total": _tot("teardown_clean"),
        "failed_verdicts_total": _tot("failed_verdicts"),
        "pair_failures_total": _tot("pair_failures"),
        "fast_runs_total": _tot("fast_runs"),
        "runs_per_trial": _per_trial("runs"),
        "checkpoints_per_trial": _per_trial("checkpoints"),
        "event_count_total": _tot("event_count"),
    }


def run_normal_suite(
    normal_trials: int = DEFAULT_TRIALS, base_seed: int = BASE_SEED
) -> dict[str, Any]:
    families: dict[str, Any] = {}
    totals: dict[str, Any] = {
        "trials": 0,
        "false_alarms": 0,
        "runs_total": 0,
        "session_runs_total": 0,
        "pair_runs_total": 0,
        "solo_runs_total": 0,
        "order_checks_total": 0,
        "pairs_total": 0,
        "canary_steps_total": 0,
        "retries_total": 0,
        "teardown_clean_total": 0,
        "failed_verdicts_total": 0,
        "pair_failures_total": 0,
        "fast_runs_total": 0,
        "event_count_total": 0,
    }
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
    lo, hi = wilson_interval_pct(totals["false_alarms"], totals["trials"])
    totals["false_positive_rate_pct"] = round(
        100.0 * totals["false_alarms"] / totals["trials"], 4
    ) if totals["trials"] else 0.0
    totals["wilson95_lower_pct"] = lo
    totals["wilson95_upper_pct"] = hi
    return {"families": families, **totals}


# ── 고정 벡터 ────────────────────────────────────────────────────────────────


def _digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _state_vectors() -> dict[str, Any]:
    """캐리어 정규 직렬화 벡터 — 베이스라인 / polluter 하나 / 4종 전부."""
    #: A 하나만 실행한 상태.
    after_a = StateView(
        singleton_mode="sport",
        env_qa=None,
        tmp_entries=(),
        cache_entries=(),
        timers=(),
    )
    #: A·C·E·G 를 모두 실행한 상태(정리 전).
    after_all = StateView(
        singleton_mode="sport",
        env_qa="hil",
        tmp_entries=("export.bin",),
        cache_entries=(("speed", 42),),
        timers=("refresh",),
    )
    baseline = BASELINE_STATE
    return {
        "baseline": baseline.canonical(),
        "baseline_digest": _digest_text(baseline.canonical()),
        "after_a": after_a.canonical(),
        "after_a_digest": _digest_text(after_a.canonical()),
        "after_all": after_all.canonical(),
        "after_all_digest": _digest_text(after_all.canonical()),
        "after_all_polluted": list(after_all.polluted_carriers()),
    }


def build_vectors(replay_seed: int | None = None) -> dict[str, Any]:
    shuffle_seeds = (BASE_SEED, BASE_SEED + 1, BASE_SEED + 2)
    shuffle_vectors = [
        {
            "session_seed": seed,
            "order": ",".join(reference_order(seed)),
        }
        for seed in shuffle_seeds
    ]
    draw_vectors = [
        {
            "session_seed": BASE_SEED,
            "key": "I",
            "seed": rng_seed_for(BASE_SEED, "I"),
            "draw": list(reference_draw(BASE_SEED, "I")),
        },
        {
            "session_seed": BASE_SEED,
            "key": "J",
            "seed": rng_seed_for(BASE_SEED, "J"),
            "draw": list(reference_draw(BASE_SEED, "J")),
        },
        {
            "session_seed": BASE_SEED + 1,
            "key": "I",
            "seed": rng_seed_for(BASE_SEED + 1, "I"),
            "draw": list(reference_draw(BASE_SEED + 1, "I")),
        },
    ]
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
    trace_raw = _simulate(trace_spec, replay_seed, inject=True,
                          collect_trace=True)
    trace_events = trace_raw["trace"]
    first_fault = next(
        (ev for ev in trace_events if ev["kind"] == "fault"), None
    )
    first_order = next(
        (ev for ev in trace_events if ev["kind"] == "order"), None
    )
    first_run = next(
        (ev for ev in trace_events if ev["kind"] == "run"), None
    )
    first_retry = next(
        (ev for ev in trace_events if ev["kind"] == "retry"), None
    )
    first_diagnose = next(
        (ev for ev in trace_events if ev["kind"] == "diagnose"), None
    )
    replay_raw = _simulate(trace_spec, replay_seed, inject=True)
    digest_a = _digest_of(trace_raw)
    digest_b = _digest_of(replay_raw)

    return {
        "suite": [spec.as_dict() for spec in SUITE_SPECS],
        "state": _state_vectors(),
        "shuffle_vectors": shuffle_vectors,
        "draw_vectors": draw_vectors,
        "canary": {
            "victim": CANARY_VICTIM,
            "pair_probes": [list(p) for p in CANARY_PAIR_PROBES],
            "prefix_probes": [
                [",".join(seq), verdict]
                for seq, verdict in CANARY_PREFIX_PROBES
            ],
            "pair_answer": diagnose_pair(CANARY_PAIR_PROBES),
            "prefix_answer": list(
                diagnose_prefix(CANARY_PREFIX_PROBES, CANARY_VICTIM)
            ),
            "retry": ["FAIL", "FAIL", "persistent"],
        },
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
            "first_fault": first_fault,
            "first_order": first_order,
            "first_run": first_run,
            "first_diagnose": first_diagnose,
            "first_retry": first_retry,
            "event_count": len(trace_events),
            "kinds": sorted({ev["kind"] for ev in trace_events}),
            "events": trace_events,
        },
    }


# ── 실험 전체 ────────────────────────────────────────────────────────────────


def _thresholds() -> dict[str, Any]:
    return {
        "tick_ms": TICK_MS,
        "test_slot_ms": TEST_SLOT_MS,
        "session_ms": SESSION_MS,
        "session_count": SESSION_COUNT,
        "pair_start_ms": PAIR_START_MS,
        "pair_slot_ms": PAIR_SLOT_MS,
        "pair_count": 90,
        "diag_start_ms": DIAG_START_MS,
        "diag_step_ms": DIAG_STEP_MS,
        "retry_check_ms": RETRY_CHECK_MS,
        "solo_start_ms": SOLO_START_MS,
        "sim_end_ms": SIM_END_MS,
        "anomaly_latch_ms": ANOMALY_LATCH_MS,
        "suite_size": len(SUITE),
        "polluter_count": 4,
        "victim_count": 4,
        "rng_test_count": 2,
        "carrier_count": 4,
        "domain_count": len(DOMAIN_ORDER),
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
        "runs": 0,
        "pair_failures": 0,
        "failed_verdicts": 0,
        "fast_runs": 0,
        "fault_events": 0,
        "teardown_missing": 0,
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
        total["runs"] += int(sum(r["runs"] for r in results))
        total["pair_failures"] += int(
            sum(r["pair_failures"] for r in results)
        )
        total["failed_verdicts"] += int(
            sum(r["failed_verdicts"] for r in results)
        )
        total["fast_runs"] += int(sum(r["fast_runs"] for r in results))
        total["fault_events"] += int(sum(r["event_count"] for r in results))
        total["teardown_missing"] += int(
            sum(r["teardown_missing"] for r in results)
        )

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
    ap = argparse.ArgumentParser(description="차량 SW QA #17 시뮬레이션")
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
