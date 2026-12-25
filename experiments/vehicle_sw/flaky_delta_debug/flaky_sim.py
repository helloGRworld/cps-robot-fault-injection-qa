"""차량 SW QA #10 — 가상 회귀 스위트 플레이키 진단·시드 재현·ddmin 축소 시뮬레이션.

표준 라이브러리만으로 가상 회귀 스위트(테스트 24개)의 플레이키 패턴 12종과 의도된 한계
1종을 돌린다.

  · 정상 스위트 3갈래 × 200회 — 결함 없는 결정론 스위트, 한계 안 지터(양성), 정상 콜백
    순서 → 스위트 오탐 0 확인
  · 플레이키 패턴 12종 × 200회 + 의도된 한계 1종 × 200회
    1. timing_jitter_race            지터 9 ms > 한계 5 ms → 데드라인 10 ms 경과
    2. order_dependent_state_leak    앞 테스트가 남긴 cal_cache 를 다음 테스트가 읽음
    3. async_callback_reorder        콜백 B(ack) 가 A(offer) 보다 먼저 도착
    4. uninitialized_buffer_flake    잔류 0xA5 바이트를 초기화 없이 읽음
    5. shared_temp_resource_contention  두 셰어드가 같은 temp 경로 점유
    6. clock_boundary_rounding       999.6 ms 틱이 1000 ms 로 반올림
    7. seed_dependent_rare_fault     시드 의존 1/32 희귀 분기
    8. retry_masks_real_bug          재시도 3회가 첫 실패를 덮음, 재시도 끄면 노출
    9. intermittent_bus_drop         0x7E8 프레임 드롭 → 응답 타임아웃
   10. timeout_threshold_border      101.2 ms 스텝 > 타임아웃 100 ms
   11. two_event_interaction_bug     ACC 가장자리 + 같은 틱 웨이크 핑
   12. three_event_min_repro         게이트웨이 리셋 + 잔류 프레임 + 웨이크 래치
   13. background_bitflip_rare_unseen 초희귀 1/5000 비트플립 → 200회 안 재현 0(한계)
  · 실패한 실행마다 ddmin 으로 최소 반례를 찾고 1-최소 검증 · 서명 분류 · 새 환경
    시드 200개로 안정 재현(200/200) 확인
  · 같은 시드 재실행 동일성 · 같은 시드 정상 대조(결함 끔) 200회/종

실제 차량·실제 CI 인프라·상용 테스트 프레임워크가 아니라 합성 시뮬레이션이다.

    python3 experiments/vehicle_sw/flaky_delta_debug/flaky_sim.py \\
        --json reports/vehicle-sw-flaky10/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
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

from experiments.vehicle_sw.flaky_delta_debug.flaky_model import (
    BASE_SEED,
    BENIGN_JITTER_MS,
    BITFLIP_RATE,
    CLOCK_BOUNDARY_MS,
    CLOCK_EDGE_MS,
    DEADLINE_MS,
    DEFAULT_TRIALS,
    JITTER_LIMIT_MS,
    JITTER_SPIKE_MS,
    LIMITATION_KEY,
    MAX_RETRIES,
    NOMINAL_OPS,
    NORMAL_FAMILIES,
    NORMAL_FAMILY_LABELS,
    PATTERN_BY_KEY,
    PATTERNS,
    RARE_BRANCH_RATE,
    STABILIZE_TRIALS,
    SUITE_SIZE,
    SUITE_TESTS,
    TARGET_KEYS,
    THRESHOLD_STEP_MS,
    TIMEOUT_MS,
    TRACE_BASE_LEN,
    TRACE_SPREAD,
    EventKind,
    PatternSpec,
    SplitMix64,
    TraceEvent,
    classify_signature,
    ddmin,
    median,
    oracle_fails,
    reduction_pct,
    signature,
    verify_one_minimal,
    wilson_interval_pct,
    wilson_upper_pct,
)

SCHEMA_VERSION = 1
TITLE = "차량 SW QA #10: 회귀 스위트 플레이키 진단·시드 재현·최소 반례 축소"
EXPERIMENT = "vehicle_sw/flaky_delta_debug"

CONTROL_STREAM_OFFSET = 100
NORMAL_STREAM_OFFSET = 200
STABILIZE_STREAM_OFFSET = 300


@dataclass(frozen=True)
class TrialOutcome:
    """한 번의 스위트 실행 결과 — 재현 여부와 실패 트레이스."""

    key: str
    seed: int
    trial: int
    failed: bool
    suite_visible_fail: bool
    trace: tuple[TraceEvent, ...] = ()

    @property
    def trace_len(self) -> int:
        return len(self.trace)

    @property
    def essential(self) -> tuple[str, ...]:
        return tuple(
            str(e.kind) for e in self.trace if str(e.kind) != str(EventKind.NOMINAL)
        )


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    return (
        base_seed * 1_000_003 + stream_id * 97_409 + trial * 7_919 + 0x9E37
    ) & 0xFFFFFFFFFFFFFFFF


def _stabilize_seed(trial_seed: int, env: int) -> int:
    return (trial_seed * 31_337 + STABILIZE_STREAM_OFFSET * 97_409 + env * 7_919) & (
        0xFFFFFFFFFFFFFFFF
    )


def _sample_positions(rng: SplitMix64, n: int, k: int) -> list[int]:
    picked: set[int] = set()
    while len(picked) < k:
        picked.add(rng.randrange(n))
    return sorted(picked)


def _compose(
    n: int,
    essential: Sequence[tuple[str, str, str]],
    positions: Sequence[int],
) -> list[TraceEvent]:
    by_pos = dict(zip(positions, essential, strict=True))
    events: list[TraceEvent] = []
    ess_no = 0
    for i in range(n):
        if i in by_pos:
            kind, target, detail = by_pos[i]
            ess_no += 1
            events.append(
                TraceEvent(
                    idx=i,
                    code=f"E{ess_no:02d}",
                    kind=kind,
                    target=target,
                    detail=detail,
                )
            )
        else:
            events.append(
                TraceEvent(
                    idx=i,
                    code=f"N{i + 1:02d}",
                    kind=str(EventKind.NOMINAL),
                    target="suite_harness",
                    detail=NOMINAL_OPS[i % len(NOMINAL_OPS)],
                )
            )
    return events


def build_trace(spec: PatternSpec, rng: SplitMix64) -> list[TraceEvent]:
    """패턴 하나의 실패 트레이스 — 핵심 이벤트 + 노이즈(길이 40~46 변동)."""
    n = spec.base_len + rng.randrange(spec.spread + 1)
    positions = _sample_positions(rng, n, len(spec.essential))
    return _compose(n, spec.essential, positions)


def build_stabilized_trace(
    spec: PatternSpec,
    minimal: Sequence[TraceEvent],
    rng: SplitMix64,
) -> list[TraceEvent]:
    """최소 반례 이벤트만 새 노이즈 트레이스(새 환경 시드)에 끼워 다시 만든다."""
    n = spec.base_len + rng.randrange(spec.spread + 1)
    positions = _sample_positions(rng, n, len(minimal))
    ordered = sorted(minimal, key=lambda e: e.idx)
    essential = [(str(e.kind), e.target, e.detail) for e in ordered]
    return _compose(n, essential, positions)


def run_trial(key: str, seed: int, trial: int = 0, inject: bool = True) -> TrialOutcome:
    """가상 회귀 스위트 1회 실행 — 플레이키 전제가 걸리면 실패 트레이스를 남긴다."""
    spec = PATTERN_BY_KEY[key]
    rng = SplitMix64(seed)
    u = rng.uniform()
    triggered = inject and u < spec.prior_p
    if not triggered:
        return TrialOutcome(
            key=key,
            seed=seed,
            trial=trial,
            failed=False,
            suite_visible_fail=False,
        )
    trace = build_trace(spec, rng)
    failed = oracle_fails(key, trace)
    visible = failed and key != "retry_masks_real_bug"
    return TrialOutcome(
        key=key,
        seed=seed,
        trial=trial,
        failed=failed,
        suite_visible_fail=visible,
        trace=tuple(trace),
    )


def _normal_trace(family: str, rng: SplitMix64) -> list[TraceEvent]:
    n = TRACE_BASE_LEN + rng.randrange(TRACE_SPREAD + 1)
    extra: list[tuple[str, str, str]] = []
    if family == "normal_benign_jitter":
        extra = [
            (
                str(EventKind.BENIGN_JITTER),
                "steering_task",
                f"late {BENIGN_JITTER_MS:.0f} ms <= limit {JITTER_LIMIT_MS:.0f} ms",
            ),
            (
                str(EventKind.BENIGN_JITTER),
                "steering_task",
                f"late {BENIGN_JITTER_MS:.0f} ms <= limit {JITTER_LIMIT_MS:.0f} ms",
            ),
        ]
    elif family == "normal_ordered_callback":
        extra = [
            (str(EventKind.CB_A), "someip_rx_cb", "offer arrives first"),
            (str(EventKind.CB_B), "someip_rx_cb", "ack after offer"),
        ]
    if not extra:
        return _compose(n, (), ())
    positions = _sample_positions(rng, n, len(extra))
    return _compose(n, extra, positions)


def _run_normal_once(family: str, seed: int) -> dict[str, int]:
    rng = SplitMix64(seed)
    trace = _normal_trace(family, rng)
    failures = 0
    if any(oracle_fails(k, trace) for k in TARGET_KEYS):
        failures = 1
    if family == "normal_benign_jitter":
        held = [e for e in trace if str(e.kind) == str(EventKind.BENIGN_JITTER)]
        if len(held) != 2:
            failures = 1
    if family == "normal_ordered_callback":
        kinds = [str(e.kind) for e in trace]
        if kinds.index(str(EventKind.CB_A)) > kinds.index(str(EventKind.CB_B)):
            failures = 1
    return {
        "failures": failures,
        "tests_executed": SUITE_SIZE,
        "trace_len": len(trace),
    }


def _stat(values: Sequence[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "median": round(median(list(values)), 3),
        "min": round(float(ordered[0]), 3),
        "max": round(float(ordered[-1]), 3),
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    families: dict[str, Any] = {}
    total_trials = 0
    total_failures = 0
    total_tests = 0
    lengths: list[float] = []
    for f_idx, fam in enumerate(NORMAL_FAMILIES):
        failures = 0
        tests = 0
        fl: list[float] = []
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, NORMAL_STREAM_OFFSET + f_idx, trial)
            res = _run_normal_once(fam, seed)
            failures += res["failures"]
            tests += res["tests_executed"]
            fl.append(float(res["trace_len"]))
        families[fam] = {
            "label": NORMAL_FAMILY_LABELS[fam],
            "trials": normal_trials,
            "failures": failures,
            "false_positive_rate_pct": round(
                100.0 * failures / max(1, normal_trials), 4
            ),
            "tests_executed": tests,
            "trace_len": _stat(fl),
        }
        total_trials += normal_trials
        total_failures += failures
        total_tests += tests
        lengths.extend(fl)
    return {
        "families": families,
        "trials": total_trials,
        "false_alarms": total_failures,
        "false_positive_rate_pct": round(
            100.0 * total_failures / max(1, total_trials), 4
        ),
        "wilson95_upper_pct": round(wilson_upper_pct(total_failures, total_trials), 4),
        "tests_executed": total_tests,
        "tests_per_run": SUITE_SIZE,
        "trace_len": _stat(lengths),
    }


def _scenario_block(
    spec: PatternSpec,
    stream_id: int,
    fault_trials: int,
    stabilize_trials: int,
    base_seed: int,
) -> dict[str, Any]:
    key = spec.key
    reproduced = 0
    visible_fails = 0
    first_failure: int | None = None
    seed_replay_identical = 0
    orig_lens: list[float] = []
    min_lens: list[float] = []
    reductions: list[float] = []
    calls_list: list[float] = []
    one_minimal_ok = 0
    signature_ok = 0
    diagnosis_ok = 0
    stabilized_checks = 0
    stabilized_fails = 0
    classified_keys: dict[str, int] = {}
    ddmin_runs = 0
    control_false_alarms = 0

    for trial in range(fault_trials):
        seed = _trial_seed(base_seed, stream_id, trial)
        out = run_trial(key, seed, trial=trial, inject=True)
        again = run_trial(key, seed, trial=trial, inject=True)
        if (
            out.failed == again.failed
            and out.trace_len == again.trace_len
            and out.essential == again.essential
        ):
            seed_replay_identical += 1
        if not out.failed:
            continue
        reproduced += 1
        if out.suite_visible_fail:
            visible_fails += 1
        if first_failure is None:
            first_failure = trial

        # ddmin — 실패 트레이스에서 최소 반례를 찾는다.
        trace_list = list(out.trace)

        def test_sub(sub: Sequence[TraceEvent]) -> bool:
            return oracle_fails(key, sub)

        minimal, calls = ddmin(trace_list, test_sub)
        one_ok, _one_calls = verify_one_minimal(minimal, test_sub)
        orig_len = len(trace_list)
        min_len = len(minimal)
        ddmin_runs += 1
        orig_lens.append(float(orig_len))
        min_lens.append(float(min_len))
        reductions.append(reduction_pct(orig_len, min_len))
        calls_list.append(float(calls))
        if one_ok:
            one_minimal_ok += 1
        sig = signature(minimal)
        if sig == spec.minimal_kinds:
            signature_ok += 1
        cls = classify_signature(sig)
        labelled = "-" if cls is None else cls
        classified_keys[labelled] = classified_keys.get(labelled, 0) + 1
        if cls == key:
            diagnosis_ok += 1

        # 최소 반례 안정 재현 — 새 환경 시드 200개로 다시 돌려도 200/200 실패.
        for env in range(stabilize_trials):
            env_rng = SplitMix64(_stabilize_seed(seed, env))
            fresh = build_stabilized_trace(spec, minimal, env_rng)
            stabilized_checks += 1
            if oracle_fails(key, fresh):
                stabilized_fails += 1

    # 같은 시드 정상 대조 — 결함을 끄면 같은 시드에서도 실패하지 않는다.
    control_trials = fault_trials
    for trial in range(fault_trials):
        cseed = _trial_seed(base_seed, CONTROL_STREAM_OFFSET + stream_id, trial)
        cout = run_trial(key, cseed, trial=trial, inject=False)
        if cout.failed or cout.suite_visible_fail:
            control_false_alarms += 1

    block: dict[str, Any] = {
        "key": key,
        "label": spec.label,
        "family": spec.family,
        "test": spec.test,
        "prior_p": spec.prior_p,
        "trials": fault_trials,
        "reproduced": reproduced,
        "repro_rate_pct": round(100.0 * reproduced / max(1, fault_trials), 4),
        "wilson95_lower_pct": round(
            wilson_interval_pct(reproduced, fault_trials)[0], 4
        ),
        "wilson95_upper_pct": round(
            wilson_interval_pct(reproduced, fault_trials)[1], 4
        ),
        "suite_visible_fail": visible_fails,
        "first_failure_trial": first_failure,
        "seed_replay_identical": seed_replay_identical,
        "ddmin_runs": ddmin_runs,
        "orig_len": _stat(orig_lens) if orig_lens else None,
        "min_len": _stat(min_lens) if min_lens else None,
        "reduction_pct": _stat(reductions) if reductions else None,
        "orig_len_mean": round(_mean(orig_lens), 3) if orig_lens else None,
        "min_len_mean": round(_mean(min_lens), 3) if min_lens else None,
        "reduction_pct_mean": round(_mean(reductions), 3) if reductions else None,
        "calls": _stat(calls_list) if calls_list else None,
        "calls_mean": round(_mean(calls_list), 3) if calls_list else None,
        "calls_total": int(sum(calls_list)),
        "orig_len_sum": sum(orig_lens),
        "min_len_sum": sum(min_lens),
        "reduction_sum": sum(reductions),
        "one_minimal_ok": one_minimal_ok,
        "signature_ok": signature_ok,
        "diagnosis_ok": diagnosis_ok,
        "diagnosed": classified_keys,
        "stabilized_checks": stabilized_checks,
        "stabilized_fails": stabilized_fails,
        "control_trials": control_trials,
        "control_false_alarms": control_false_alarms,
    }
    return block


def _ddmin_vector(kinds: Sequence[str], key: str) -> dict[str, Any]:
    events = [
        TraceEvent(
            idx=i,
            code=f"E{i + 1:02d}",
            kind=k,
            target="synthetic",
            detail=f"synthetic {k}",
        )
        for i, k in enumerate(kinds)
    ]
    minimal, calls = ddmin(events, lambda sub: oracle_fails(key, sub))
    one_ok, _ = verify_one_minimal(minimal, lambda sub: oracle_fails(key, sub))
    return {
        "original_len": len(events),
        "minimal_len": len(minimal),
        "reduction_pct": round(reduction_pct(len(events), len(minimal)), 3),
        "calls": calls,
        "one_minimal": one_ok,
        "signature": list(signature(minimal)),
    }


def _vectors(base_seed: int) -> dict[str, Any]:
    rng = SplitMix64(base_seed)
    first3 = [rng.next_u64(), rng.next_u64(), rng.next_u64()]

    w0_600 = round(wilson_upper_pct(0, 600), 4)
    w0_200 = round(wilson_upper_pct(0, 200), 4)
    lo30, hi30 = wilson_interval_pct(30, 200)
    lo8, hi8 = wilson_interval_pct(8, 200)

    # ddmin 합성 벡터 — 40칸 안에 핵심 이벤트 1·2·3개.
    single = ["nominal"] * 40
    single[17] = "slow_step"
    pair = ["nominal"] * 40
    pair[9] = "jitter_spike"
    pair[31] = "deadline_check"
    triple = ["nominal"] * 46
    triple[5] = "event_p"
    triple[21] = "event_q"
    triple[39] = "event_r"

    spec = PATTERN_BY_KEY["timing_jitter_race"]
    trace_seed = _trial_seed(base_seed, 0, 0)
    trace = build_trace(spec, SplitMix64(trace_seed))

    return {
        "seed": {
            "base_seed": base_seed,
            "splitmix_first3": first3,
            "trial_seed_stream0_trial0": _trial_seed(base_seed, 0, 0),
            "stabilize_seed_sample": _stabilize_seed(trace_seed, 0),
        },
        "wilson": {
            "zero_n600_upper_pct": w0_600,
            "zero_n200_upper_pct": w0_200,
            "k30_n200_lower_pct": round(lo30, 4),
            "k30_n200_upper_pct": round(hi30, 4),
            "k8_n200_lower_pct": round(lo8, 4),
            "k8_n200_upper_pct": round(hi8, 4),
        },
        "ddmin": {
            "single": _ddmin_vector(single, "timeout_threshold_border"),
            "pair": _ddmin_vector(pair, "timing_jitter_race"),
            "triple": _ddmin_vector(triple, "three_event_min_repro"),
        },
        "trace": {
            "key": "timing_jitter_race",
            "seed": trace_seed,
            "len": len(trace),
            "essential_codes": [e.code for e in trace if e.code.startswith("E")],
            "essential_kinds": [e.kind for e in trace if e.code.startswith("E")],
            "nominal_count": sum(1 for e in trace if e.code.startswith("N")),
            "first_event": trace[0].to_dict(),
        },
    }


def _config(
    base_seed: int,
    normal_trials: int,
    fault_trials: int,
    stabilize_trials: int,
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "stabilize_trials": stabilize_trials,
        "suite_size": SUITE_SIZE,
        "suite_tests": list(SUITE_TESTS),
        "max_retries": MAX_RETRIES,
        "pattern_count": len(TARGET_KEYS),
        "limitation_count": len(PATTERNS) - len(TARGET_KEYS),
        "thresholds": {
            "jitter_limit_ms": JITTER_LIMIT_MS,
            "benign_jitter_ms": BENIGN_JITTER_MS,
            "jitter_spike_ms": JITTER_SPIKE_MS,
            "deadline_ms": DEADLINE_MS,
            "timeout_ms": TIMEOUT_MS,
            "threshold_step_ms": THRESHOLD_STEP_MS,
            "clock_boundary_ms": CLOCK_BOUNDARY_MS,
            "clock_edge_ms": CLOCK_EDGE_MS,
            "rare_branch_rate": RARE_BRANCH_RATE,
            "bitflip_rate": BITFLIP_RATE,
            "trace_base_len": TRACE_BASE_LEN,
            "trace_spread": TRACE_SPREAD,
        },
    }


def _mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def run_experiment(
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_TRIALS,
    fault_trials: int = DEFAULT_TRIALS,
    stabilize_trials: int = STABILIZE_TRIALS,
) -> dict[str, Any]:
    """실험 전체 — 정상 3갈래, 시나리오 12종 + 한계 1종, 대조, 합계, 벡터."""
    t0 = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)

    scenarios: dict[str, Any] = {}
    all_orig: list[float] = []
    all_min: list[float] = []
    all_red: list[float] = []
    all_calls: list[float] = []
    totals_ddmin = 0
    totals_one_ok = 0
    totals_sig_ok = 0
    totals_diag_ok = 0
    totals_stab_checks = 0
    totals_stab_fails = 0
    totals_seed_replay = 0
    totals_reproduced = 0
    totals_visible_fails = 0
    totals_control_fa = 0
    limitation_reproduced = 0

    for s_idx, spec in enumerate(PATTERNS):
        block = _scenario_block(
            spec, s_idx, fault_trials, stabilize_trials, base_seed
        )
        scenarios[spec.key] = block
        totals_reproduced += block["reproduced"]
        totals_visible_fails += block["suite_visible_fail"]
        totals_control_fa += block["control_false_alarms"]
        totals_seed_replay += block["seed_replay_identical"]
        if spec.key == LIMITATION_KEY:
            limitation_reproduced = block["reproduced"]
            continue
        totals_ddmin += block["ddmin_runs"]
        totals_one_ok += block["one_minimal_ok"]
        totals_sig_ok += block["signature_ok"]
        totals_diag_ok += block["diagnosis_ok"]
        totals_stab_checks += block["stabilized_checks"]
        totals_stab_fails += block["stabilized_fails"]
        # 시나리오별 통계는 블록에서 뽑는다(중앙값 기준 합산).
        if block["reduction_pct"] is not None:
            all_red.append(block["reduction_pct"]["median"])
        if block["min_len"] is not None:
            all_min.append(block["min_len"]["median"])
        if block["orig_len"] is not None:
            all_orig.append(block["orig_len"]["median"])
        if block["calls"] is not None:
            all_calls.append(block["calls"]["median"])

    elapsed = time.perf_counter() - t0
    target_trials = len(TARGET_KEYS) * fault_trials
    control_trials = len(PATTERNS) * fault_trials
    limitation_trials = fault_trials

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "title": TITLE,
        "experiment": EXPERIMENT,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpus": os.cpu_count(),
        },
        "config": _config(
            base_seed, normal_trials, fault_trials, stabilize_trials
        ),
        "normal": normal,
        "scenario_order": [p.key for p in PATTERNS],
        "scenarios": scenarios,
        "totals": {
            "target_scenarios": len(TARGET_KEYS),
            "fault_trials": fault_trials,
            "target_trials": target_trials,
            "reproduced": totals_reproduced,
            "repro_rate_pct": round(
                100.0 * totals_reproduced / max(1, target_trials), 4
            ),
            "suite_visible_fail": totals_visible_fails,
            "ddmin_runs": totals_ddmin,
            "one_minimal_ok": totals_one_ok,
            "signature_ok": totals_sig_ok,
            "diagnosis_ok": totals_diag_ok,
            "stabilized_checks": totals_stab_checks,
            "stabilized_fails": totals_stab_fails,
            "seed_replay_identical": totals_seed_replay,
            "seed_replay_total": len(PATTERNS) * fault_trials,
            "limitation_scenarios": len(PATTERNS) - len(TARGET_KEYS),
            "limitation_keys": [LIMITATION_KEY],
            "limitation_trials": limitation_trials,
            "limitation_reproduced": limitation_reproduced,
            "control_trials": control_trials,
            "control_false_alarms": totals_control_fa,
            "normal_trials": normal["trials"],
            "normal_false_alarms": normal["false_alarms"],
            "normal_tests_executed": normal["tests_executed"],
            "reduction_pct_mean": round(
                sum(scenarios[k]["reduction_sum"] for k in TARGET_KEYS)
                / max(1, totals_ddmin),
                3,
            ),
            "orig_len_mean": round(
                sum(scenarios[k]["orig_len_sum"] for k in TARGET_KEYS)
                / max(1, totals_ddmin),
                3,
            ),
            "min_len_mean": round(
                sum(scenarios[k]["min_len_sum"] for k in TARGET_KEYS)
                / max(1, totals_ddmin),
                3,
            ),
            "total_ddmin_calls": int(
                sum(scenarios[k]["calls_total"] for k in TARGET_KEYS)
            ),
            "calls_mean": round(
                sum(scenarios[k]["calls_total"] for k in TARGET_KEYS)
                / max(1, totals_ddmin),
                3,
            ),
            "scenario_reduction_median_of_medians": round(median(all_red), 3),
            "scenario_min_len_median": round(median(all_min), 3),
            "scenario_orig_len_median": round(median(all_orig), 3),
            "scenario_calls_median_of_medians": round(median(all_calls), 3),
        },
        "vectors": _vectors(base_seed),
        "runtime_sec": round(elapsed, 2),
    }
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="가상 차량 SW 회귀 스위트 플레이키 진단·시드 재현·최소 반례 축소"
    )
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--stabilize-trials", type=int, default=STABILIZE_TRIALS)
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
        stabilize_trials=args.stabilize_trials,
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
        f"{normal['wilson95_upper_pct']} %) · 테스트 실행 "
        f"{normal['tests_executed']}"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        red = scn["reduction_pct"]
        mn = scn["min_len"]
        dd_text = (
            f"최소 {mn['median']} (축소 {red['median']} %)"
            if mn is not None and red is not None
            else "재현 없음(한계)"
        )
        print(
            f"{key:34s} 재현 {scn['reproduced']:>3}/{scn['trials']} "
            f"({scn['repro_rate_pct']} %, CI {scn['wilson95_lower_pct']}~"
            f"{scn['wilson95_upper_pct']}) 스위트표시 실패 "
            f"{scn['suite_visible_fail']:>3} ddmin {dd_text} "
            f"진단 {scn['diagnosis_ok']}/{scn['ddmin_runs']} "
            f"안정 {scn['stabilized_fails']}/{scn['stabilized_checks']} "
            f"대조 오탐 {scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 재현 {totals['reproduced']}/{totals['target_trials']} · "
        f"ddmin {totals['ddmin_runs']}회 1-최소 {totals['one_minimal_ok']} · "
        f"서명 {totals['signature_ok']} · 진단 {totals['diagnosis_ok']} · "
        f"안정 {totals['stabilized_fails']}/{totals['stabilized_checks']} · "
        f"시드재실행 {totals['seed_replay_identical']}/{totals['seed_replay_total']} · "
        f"한계 {totals['limitation_reproduced']}/{totals['limitation_trials']} · "
        f"대조 오탐 {totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
