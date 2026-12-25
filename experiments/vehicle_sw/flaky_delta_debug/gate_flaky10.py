"""차량 SW QA #10 게이트 — 플레이키 진단·시드 재현·ddmin 축소의 수치 계약.

`flaky_sim.run_experiment()` 결과(run.json)를 입력으로 모델 상수·벡터(SplitMix64·Wilson
95 % 구간·ddmin 합성 벡터·트레이스), 오라클 경계(패턴 12종 + 한계 1종의 양성·음성),
ddmin 성질(1-최소·부분집합 보존·빈 실패), 정상 스위트 3갈래, 패턴 12종 +
한계 1종의 재현율·Wilson 구간·ddmin 축소율·분류·안정 재현·대조 오탐, 합계·설정 계약,
같은 시드 재실행을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/flaky_delta_debug/gate_flaky10.py \\
        --json reports/vehicle-sw-flaky10/run.json \\
        --gate-json reports/vehicle-sw-flaky10/gate.json \\
        --txt reports/vehicle-sw-flaky10/gate-run.txt
    python3 experiments/vehicle_sw/flaky_delta_debug/gate_flaky10.py \\
        --from-json reports/vehicle-sw-flaky10/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.flaky_delta_debug import flaky_sim as M
from experiments.vehicle_sw.flaky_delta_debug.flaky_model import (
    BASE_SEED,
    BENIGN_JITTER_MS,
    BITFLIP_RATE,
    CLOCK_BOUNDARY_MS,
    CLOCK_EDGE_MS,
    DEADLINE_MS,
    JITTER_LIMIT_MS,
    JITTER_SPIKE_MS,
    LIMITATION_KEY,
    MAX_RETRIES,
    NORMAL_FAMILIES,
    PATTERN_BY_KEY,
    PATTERNS,
    RARE_BRANCH_RATE,
    SUITE_SIZE,
    SUITE_TESTS,
    TARGET_KEYS,
    THRESHOLD_STEP_MS,
    TIMEOUT_MS,
    TRACE_BASE_LEN,
    TRACE_SPREAD,
    EventKind,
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

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-flaky10" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-flaky10" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-flaky10" / "gate-run.txt"

#: 시나리오별 계약(고정 시드 20261234 · 200회).
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {'timing_jitter_race': {'reproduced': 29,
                        'repro_rate_pct': 14.5,
                        'wilson95_lower_pct': 10.2893,
                        'wilson95_upper_pct': 20.0488,
                        'suite_visible_fail': 29,
                        'first_failure_trial': 2,
                        'seed_replay_identical': 200,
                        'ddmin_runs': 29,
                        'orig_len': {'median': 43.0, 'min': 40.0, 'max': 47.0},
                        'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                        'reduction_pct': {'median': 95.349,
                                          'min': 95.0,
                                          'max': 95.745},
                        'orig_len_mean': 43.276,
                        'min_len_mean': 2.0,
                        'reduction_pct_mean': 95.366,
                        'calls': {'median': 72.0, 'min': 25.0, 'max': 81.0},
                        'calls_mean': 63.483,
                        'calls_total': 1841,
                        'one_minimal_ok': 29,
                        'signature_ok': 29,
                        'diagnosis_ok': 29,
                        'stabilized_checks': 5800,
                        'stabilized_fails': 5800,
                        'control_trials': 200,
                        'control_false_alarms': 0},
 'order_dependent_state_leak': {'reproduced': 22,
                                'repro_rate_pct': 11.0,
                                'wilson95_lower_pct': 7.3772,
                                'wilson95_upper_pct': 16.0928,
                                'suite_visible_fail': 22,
                                'first_failure_trial': 10,
                                'seed_replay_identical': 200,
                                'ddmin_runs': 22,
                                'orig_len': {'median': 45.0,
                                             'min': 42.0,
                                             'max': 49.0},
                                'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                                'reduction_pct': {'median': 95.556,
                                                  'min': 95.238,
                                                  'max': 95.918},
                                'orig_len_mean': 45.273,
                                'min_len_mean': 2.0,
                                'reduction_pct_mean': 95.572,
                                'calls': {'median': 60.0, 'min': 12.0, 'max': 82.0},
                                'calls_mean': 59.727,
                                'calls_total': 1314,
                                'one_minimal_ok': 22,
                                'signature_ok': 22,
                                'diagnosis_ok': 22,
                                'stabilized_checks': 4400,
                                'stabilized_fails': 4400,
                                'control_trials': 200,
                                'control_false_alarms': 0},
 'async_callback_reorder': {'reproduced': 33,
                            'repro_rate_pct': 16.5,
                            'wilson95_lower_pct': 11.9968,
                            'wilson95_upper_pct': 22.2659,
                            'suite_visible_fail': 33,
                            'first_failure_trial': 2,
                            'seed_replay_identical': 200,
                            'ddmin_runs': 33,
                            'orig_len': {'median': 47.0, 'min': 44.0, 'max': 51.0},
                            'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                            'reduction_pct': {'median': 95.745,
                                              'min': 95.455,
                                              'max': 96.078},
                            'orig_len_mean': 47.576,
                            'min_len_mean': 2.0,
                            'reduction_pct_mean': 95.786,
                            'calls': {'median': 62.0, 'min': 25.0, 'max': 83.0},
                            'calls_mean': 61.758,
                            'calls_total': 2038,
                            'one_minimal_ok': 33,
                            'signature_ok': 33,
                            'diagnosis_ok': 33,
                            'stabilized_checks': 6600,
                            'stabilized_fails': 6600,
                            'control_trials': 200,
                            'control_false_alarms': 0},
 'uninitialized_buffer_flake': {'reproduced': 17,
                                'repro_rate_pct': 8.5,
                                'wilson95_lower_pct': 5.3745,
                                'wilson95_upper_pct': 13.1897,
                                'suite_visible_fail': 17,
                                'first_failure_trial': 2,
                                'seed_replay_identical': 200,
                                'ddmin_runs': 17,
                                'orig_len': {'median': 42.0,
                                             'min': 38.0,
                                             'max': 45.0},
                                'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                                'reduction_pct': {'median': 95.238,
                                                  'min': 94.737,
                                                  'max': 95.556},
                                'orig_len_mean': 41.941,
                                'min_len_mean': 2.0,
                                'reduction_pct_mean': 95.218,
                                'calls': {'median': 61.0, 'min': 13.0, 'max': 75.0},
                                'calls_mean': 57.412,
                                'calls_total': 976,
                                'one_minimal_ok': 17,
                                'signature_ok': 17,
                                'diagnosis_ok': 17,
                                'stabilized_checks': 3400,
                                'stabilized_fails': 3400,
                                'control_trials': 200,
                                'control_false_alarms': 0},
 'shared_temp_resource_contention': {'reproduced': 22,
                                     'repro_rate_pct': 11.0,
                                     'wilson95_lower_pct': 7.3772,
                                     'wilson95_upper_pct': 16.0928,
                                     'suite_visible_fail': 22,
                                     'first_failure_trial': 10,
                                     'seed_replay_identical': 200,
                                     'ddmin_runs': 22,
                                     'orig_len': {'median': 42.0,
                                                  'min': 41.0,
                                                  'max': 48.0},
                                     'min_len': {'median': 2.0,
                                                 'min': 2.0,
                                                 'max': 2.0},
                                     'reduction_pct': {'median': 95.238,
                                                       'min': 95.122,
                                                       'max': 95.833},
                                     'orig_len_mean': 43.455,
                                     'min_len_mean': 2.0,
                                     'reduction_pct_mean': 95.383,
                                     'calls': {'median': 62.0,
                                               'min': 19.0,
                                               'max': 75.0},
                                     'calls_mean': 59.682,
                                     'calls_total': 1313,
                                     'one_minimal_ok': 22,
                                     'signature_ok': 22,
                                     'diagnosis_ok': 22,
                                     'stabilized_checks': 4400,
                                     'stabilized_fails': 4400,
                                     'control_trials': 200,
                                     'control_false_alarms': 0},
 'clock_boundary_rounding': {'reproduced': 21,
                             'repro_rate_pct': 10.5,
                             'wilson95_lower_pct': 6.9707,
                             'wilson95_upper_pct': 15.5181,
                             'suite_visible_fail': 21,
                             'first_failure_trial': 7,
                             'seed_replay_identical': 200,
                             'ddmin_runs': 21,
                             'orig_len': {'median': 46.0, 'min': 43.0, 'max': 50.0},
                             'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                             'reduction_pct': {'median': 95.652,
                                               'min': 95.349,
                                               'max': 96.0},
                             'orig_len_mean': 46.095,
                             'min_len_mean': 2.0,
                             'reduction_pct_mean': 95.649,
                             'calls': {'median': 63.0, 'min': 12.0, 'max': 81.0},
                             'calls_mean': 58.762,
                             'calls_total': 1234,
                             'one_minimal_ok': 21,
                             'signature_ok': 21,
                             'diagnosis_ok': 21,
                             'stabilized_checks': 4200,
                             'stabilized_fails': 4200,
                             'control_trials': 200,
                             'control_false_alarms': 0},
 'seed_dependent_rare_fault': {'reproduced': 16,
                               'repro_rate_pct': 8.0,
                               'wilson95_lower_pct': 4.984,
                               'wilson95_upper_pct': 12.599,
                               'suite_visible_fail': 16,
                               'first_failure_trial': 9,
                               'seed_replay_identical': 200,
                               'ddmin_runs': 16,
                               'orig_len': {'median': 42.5, 'min': 40.0, 'max': 47.0},
                               'min_len': {'median': 1.0, 'min': 1.0, 'max': 1.0},
                               'reduction_pct': {'median': 97.647,
                                                 'min': 97.5,
                                                 'max': 97.872},
                               'orig_len_mean': 43.0,
                               'min_len_mean': 1.0,
                               'reduction_pct_mean': 97.668,
                               'calls': {'median': 9.0, 'min': 7.0, 'max': 10.0},
                               'calls_mean': 9.0,
                               'calls_total': 144,
                               'one_minimal_ok': 16,
                               'signature_ok': 16,
                               'diagnosis_ok': 16,
                               'stabilized_checks': 3200,
                               'stabilized_fails': 3200,
                               'control_trials': 200,
                               'control_false_alarms': 0},
 'retry_masks_real_bug': {'reproduced': 37,
                          'repro_rate_pct': 18.5,
                          'wilson95_lower_pct': 13.7301,
                          'wilson95_upper_pct': 24.4572,
                          'suite_visible_fail': 0,
                          'first_failure_trial': 10,
                          'seed_replay_identical': 200,
                          'ddmin_runs': 37,
                          'orig_len': {'median': 47.0, 'min': 45.0, 'max': 52.0},
                          'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                          'reduction_pct': {'median': 95.745,
                                            'min': 95.556,
                                            'max': 96.154},
                          'orig_len_mean': 47.919,
                          'min_len_mean': 2.0,
                          'reduction_pct_mean': 95.815,
                          'calls': {'median': 70.0, 'min': 11.0, 'max': 84.0},
                          'calls_mean': 63.162,
                          'calls_total': 2337,
                          'one_minimal_ok': 37,
                          'signature_ok': 37,
                          'diagnosis_ok': 37,
                          'stabilized_checks': 7400,
                          'stabilized_fails': 7400,
                          'control_trials': 200,
                          'control_false_alarms': 0},
 'intermittent_bus_drop': {'reproduced': 13,
                           'repro_rate_pct': 6.5,
                           'wilson95_lower_pct': 3.8376,
                           'wilson95_upper_pct': 10.802,
                           'suite_visible_fail': 13,
                           'first_failure_trial': 4,
                           'seed_replay_identical': 200,
                           'ddmin_runs': 13,
                           'orig_len': {'median': 46.0, 'min': 43.0, 'max': 49.0},
                           'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                           'reduction_pct': {'median': 95.652,
                                             'min': 95.349,
                                             'max': 95.918},
                           'orig_len_mean': 46.308,
                           'min_len_mean': 2.0,
                           'reduction_pct_mean': 95.668,
                           'calls': {'median': 61.0, 'min': 20.0, 'max': 82.0},
                           'calls_mean': 58.615,
                           'calls_total': 762,
                           'one_minimal_ok': 13,
                           'signature_ok': 13,
                           'diagnosis_ok': 13,
                           'stabilized_checks': 2600,
                           'stabilized_fails': 2600,
                           'control_trials': 200,
                           'control_false_alarms': 0},
 'timeout_threshold_border': {'reproduced': 24,
                              'repro_rate_pct': 12.0,
                              'wilson95_lower_pct': 8.1979,
                              'wilson95_upper_pct': 17.2344,
                              'suite_visible_fail': 24,
                              'first_failure_trial': 1,
                              'seed_replay_identical': 200,
                              'ddmin_runs': 24,
                              'orig_len': {'median': 42.0, 'min': 39.0, 'max': 45.0},
                              'min_len': {'median': 1.0, 'min': 1.0, 'max': 1.0},
                              'reduction_pct': {'median': 97.619,
                                                'min': 97.436,
                                                'max': 97.778},
                              'orig_len_mean': 41.875,
                              'min_len_mean': 1.0,
                              'reduction_pct_mean': 97.607,
                              'calls': {'median': 9.0, 'min': 7.0, 'max': 11.0},
                              'calls_mean': 8.875,
                              'calls_total': 213,
                              'one_minimal_ok': 24,
                              'signature_ok': 24,
                              'diagnosis_ok': 24,
                              'stabilized_checks': 4800,
                              'stabilized_fails': 4800,
                              'control_trials': 200,
                              'control_false_alarms': 0},
 'two_event_interaction_bug': {'reproduced': 16,
                               'repro_rate_pct': 8.0,
                               'wilson95_lower_pct': 4.984,
                               'wilson95_upper_pct': 12.599,
                               'suite_visible_fail': 16,
                               'first_failure_trial': 13,
                               'seed_replay_identical': 200,
                               'ddmin_runs': 16,
                               'orig_len': {'median': 47.5, 'min': 44.0, 'max': 51.0},
                               'min_len': {'median': 2.0, 'min': 2.0, 'max': 2.0},
                               'reduction_pct': {'median': 95.785,
                                                 'min': 95.455,
                                                 'max': 96.078},
                               'orig_len_mean': 47.625,
                               'min_len_mean': 2.0,
                               'reduction_pct_mean': 95.787,
                               'calls': {'median': 61.5, 'min': 19.0, 'max': 80.0},
                               'calls_mean': 56.312,
                               'calls_total': 901,
                               'one_minimal_ok': 16,
                               'signature_ok': 16,
                               'diagnosis_ok': 16,
                               'stabilized_checks': 3200,
                               'stabilized_fails': 3200,
                               'control_trials': 200,
                               'control_false_alarms': 0},
 'three_event_min_repro': {'reproduced': 11,
                           'repro_rate_pct': 5.5,
                           'wilson95_lower_pct': 3.0985,
                           'wilson95_upper_pct': 9.5788,
                           'suite_visible_fail': 11,
                           'first_failure_trial': 35,
                           'seed_replay_identical': 200,
                           'ddmin_runs': 11,
                           'orig_len': {'median': 50.0, 'min': 46.0, 'max': 53.0},
                           'min_len': {'median': 3.0, 'min': 3.0, 'max': 3.0},
                           'reduction_pct': {'median': 94.0,
                                             'min': 93.478,
                                             'max': 94.34},
                           'orig_len_mean': 50.182,
                           'min_len_mean': 3.0,
                           'reduction_pct_mean': 94.004,
                           'calls': {'median': 121.0, 'min': 55.0, 'max': 124.0},
                           'calls_mean': 110.364,
                           'calls_total': 1214,
                           'one_minimal_ok': 11,
                           'signature_ok': 11,
                           'diagnosis_ok': 11,
                           'stabilized_checks': 2200,
                           'stabilized_fails': 2200,
                           'control_trials': 200,
                           'control_false_alarms': 0},
 'background_bitflip_rare_unseen': {'reproduced': 0,
                                    'repro_rate_pct': 0.0,
                                    'wilson95_lower_pct': 0.0,
                                    'wilson95_upper_pct': 1.8846,
                                    'suite_visible_fail': 0,
                                    'first_failure_trial': None,
                                    'seed_replay_identical': 200,
                                    'ddmin_runs': 0,
                                    'orig_len': None,
                                    'min_len': None,
                                    'reduction_pct': None,
                                    'orig_len_mean': None,
                                    'min_len_mean': None,
                                    'reduction_pct_mean': None,
                                    'calls': None,
                                    'calls_mean': None,
                                    'calls_total': 0,
                                    'one_minimal_ok': 0,
                                    'signature_ok': 0,
                                    'diagnosis_ok': 0,
                                    'stabilized_checks': 0,
                                    'stabilized_fails': 0,
                                    'control_trials': 200,
                                    'control_false_alarms': 0}}

#: 합계 계약.
TOTALS_CONTRACT: dict[str, Any] = {'target_scenarios': 12,
 'fault_trials': 200,
 'target_trials': 2400,
 'reproduced': 261,
 'repro_rate_pct': 10.875,
 'suite_visible_fail': 224,
 'ddmin_runs': 261,
 'one_minimal_ok': 261,
 'signature_ok': 261,
 'diagnosis_ok': 261,
 'stabilized_checks': 52200,
 'stabilized_fails': 52200,
 'seed_replay_identical': 2600,
 'seed_replay_total': 2600,
 'limitation_scenarios': 1,
 'limitation_keys': ['background_bitflip_rare_unseen'],
 'limitation_trials': 200,
 'limitation_reproduced': 0,
 'control_trials': 2600,
 'control_false_alarms': 0,
 'normal_trials': 600,
 'normal_false_alarms': 0,
 'normal_tests_executed': 14400,
 'reduction_pct_mean': 95.845,
 'orig_len_mean': 45.364,
 'min_len_mean': 1.889,
 'total_ddmin_calls': 14287,
 'calls_mean': 54.739,
 'scenario_reduction_median_of_medians': 95.652,
 'scenario_min_len_median': 2.0,
 'scenario_orig_len_median': 45.5,
 'scenario_calls_median_of_medians': 61.75}

NORMAL_FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    "normal_stable_suite": {
        "trials": 200,
        "failures": 0,
        "false_positive_rate_pct": 0.0,
        "tests_executed": 4800,
        "trace_len": {"median": 43.0, "min": 40.0, "max": 47.0},
    },
    "normal_benign_jitter": {
        "trials": 200,
        "failures": 0,
        "false_positive_rate_pct": 0.0,
        "tests_executed": 4800,
        "trace_len": {"median": 43.0, "min": 40.0, "max": 47.0},
    },
    "normal_ordered_callback": {
        "trials": 200,
        "failures": 0,
        "false_positive_rate_pct": 0.0,
        "tests_executed": 4800,
        "trace_len": {"median": 43.0, "min": 40.0, "max": 47.0},
    },
}

THRESHOLD_CONTRACT: dict[str, float] = {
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
    "trace_base_len": float(TRACE_BASE_LEN),
    "trace_spread": float(TRACE_SPREAD),
}


def _ev(kind: str, idx: int = 0) -> TraceEvent:
    return TraceEvent(
        idx=idx,
        code=f"E{idx + 1:02d}",
        kind=kind,
        target="gate",
        detail=f"gate {kind}",
    )


def _noise(n: int = 3) -> list[TraceEvent]:
    return [
        TraceEvent(
            idx=i,
            code=f"N{i + 1:02d}",
            kind="nominal",
            target="suite_harness",
            detail="power_on",
        )
        for i in range(n)
    ]


def _add(
    checks: list[dict[str, Any]],
    group: str,
    cid: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool | None = None,
) -> None:
    if ok is None:
        ok = expected == actual
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def _cmp_tree(
    checks: list[dict[str, Any]],
    group: str,
    expected: Any,
    actual: Any,
    prefix: str = "",
) -> None:
    """dict/list/스칼라 계약을 재귀 비교해 잎마다 검사 1개를 남긴다."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            _add(checks, group, prefix, f"계약 {prefix}", expected, actual)
            return
        for k, v in expected.items():
            _cmp_tree(checks, group, v, actual.get(k), f"{prefix}.{k}")
        return
    _add(checks, group, prefix, f"계약 {prefix}", expected, actual)


# ── 모델·벡터 검사 ──────────────────────────────────────────────────────────
def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    del run
    g = "model"
    vec_seed = SplitMix64(BASE_SEED)
    got3 = [vec_seed.next_u64(), vec_seed.next_u64(), vec_seed.next_u64()]
    _add(checks, g, "model.seed.splitmix_first3", "SplitMix64(20261234) 첫 3값",
         [17045974672623189491, 6548209977744377522, 2579461086850455227], got3)
    _add(checks, g, "model.seed.base_seed", "기본 시드 20261234", 20261234, BASE_SEED)
    _add(checks, g, "model.seed.suite_size", "가상 스위트 24개", 24, SUITE_SIZE)
    _add(checks, g, "model.seed.suite_unique", "스위트 테스트 이름 24개 고유",
         SUITE_SIZE, len(set(SUITE_TESTS)))
    _add(checks, g, "model.seed.max_retries", "최대 재시도 3", 3, MAX_RETRIES)
    _add(checks, g, "model.seed.patterns", "패턴 13종(대상 12 + 한계 1)",
         13, len(PATTERNS))
    _add(checks, g, "model.seed.targets", "대상 패턴 12종", 12, len(TARGET_KEYS))
    _add(checks, g, "model.seed.limitation", "한계 키 1종",
         "background_bitflip_rare_unseen", LIMITATION_KEY)
    tests_target = [PATTERN_BY_KEY[k].test for k in TARGET_KEYS]
    _add(checks, g, "model.seed.target_tests_unique", "대상 테스트 12개 서로 다름",
         len(TARGET_KEYS), len(set(tests_target)))
    _add(checks, g, "model.seed.targets_in_suite", "모든 대상 테스트가 스위트 안",
         True, all(t in SUITE_TESTS for t in tests_target))

    # Wilson 구간 — 0/600·0/200·30/200·8/200
    _add(checks, g, "model.wilson.zero600", "Wilson 상한 0/600 0.6362 %",
         0.6362, round(wilson_upper_pct(0, 600), 4))
    _add(checks, g, "model.wilson.zero200", "Wilson 상한 0/200 1.8846 %",
         1.8846, round(wilson_upper_pct(0, 200), 4))
    lo30, hi30 = wilson_interval_pct(30, 200)
    _add(checks, g, "model.wilson.k30_lo", "Wilson 30/200 하한 10.7135 %",
         10.7135, round(lo30, 4))
    _add(checks, g, "model.wilson.k30_hi", "Wilson 30/200 상한 20.6057 %",
         20.6057, round(hi30, 4))
    lo8, hi8 = wilson_interval_pct(8, 200)
    _add(checks, g, "model.wilson.k8_lo", "Wilson 8/200 하한 2.0405 %",
         2.0405, round(lo8, 4))
    _add(checks, g, "model.wilson.k8_hi", "Wilson 8/200 상한 7.6933 %",
         7.6933, round(hi8, 4))
    _add(checks, g, "model.wilson.n0", "Wilson n=0 상한 100 %", 100.0,
         wilson_upper_pct(0, 0))
    _add(checks, g, "model.wilson.full", "Wilson 200/200 상한 100 %", 100.0,
         round(wilson_upper_pct(200, 200), 4))
    _add(checks, g, "model.wilson.lo_zero", "Wilson 하한 ≥ 0", True,
         wilson_interval_pct(0, 10)[0] >= 0.0)

    # 임계 상수
    _add(checks, g, "model.thr.jitter_limit", "지터 한계 5 ms",
         5.0, JITTER_LIMIT_MS)
    _add(checks, g, "model.thr.benign_jitter", "양성 지터 2 ms",
         2.0, BENIGN_JITTER_MS)
    _add(checks, g, "model.thr.jitter_spike", "지터 스파이크 9 ms",
         9.0, JITTER_SPIKE_MS)
    _add(checks, g, "model.thr.deadline", "데드라인 10 ms", 10.0, DEADLINE_MS)
    _add(checks, g, "model.thr.timeout", "타임아웃 100 ms", 100.0, TIMEOUT_MS)
    _add(checks, g, "model.thr.step", "스텝 101.2 ms", 101.2, THRESHOLD_STEP_MS)
    _add(checks, g, "model.thr.clock_boundary", "클록 경계 1000 ms",
         1000.0, CLOCK_BOUNDARY_MS)
    _add(checks, g, "model.thr.clock_edge", "클록 가장자리 999.6 ms",
         999.6, CLOCK_EDGE_MS)
    _add(checks, g, "model.thr.rare", "희귀 분기 1/32", 0.03125, RARE_BRANCH_RATE)
    _add(checks, g, "model.thr.bitflip", "배경 비트플립 1/5000",
         0.0002, BITFLIP_RATE)
    _add(checks, g, "model.thr.trace_base", "트레이스 기본 40",
         40, TRACE_BASE_LEN)
    _add(checks, g, "model.thr.trace_spread", "트레이스 변동 7",
         7, TRACE_SPREAD)
    _add(checks, g, "model.thr.txt_step_gt_timeout", "스텝 > 타임아웃",
         True, THRESHOLD_STEP_MS > TIMEOUT_MS)
    _add(checks, g, "model.thr.edge_lt_boundary", "가장자리 < 경계",
         True, CLOCK_EDGE_MS < CLOCK_BOUNDARY_MS)
    _add(checks, g, "model.thr.spike_gt_limit", "스파이크 > 한계",
         True, JITTER_SPIKE_MS > JITTER_LIMIT_MS)
    _add(checks, g, "model.thr.benign_le_limit", "양성 ≤ 한계",
         True, BENIGN_JITTER_MS <= JITTER_LIMIT_MS)

    # prior p
    priors = {p.key: p.prior_p for p in PATTERNS}
    _add(checks, g, "model.prior.timing", "timing prior 0.15",
         0.15, priors["timing_jitter_race"])
    _add(checks, g, "model.prior.order", "order prior 0.10",
         0.10, priors["order_dependent_state_leak"])
    _add(checks, g, "model.prior.cb", "cb reorder prior 0.20",
         0.20, priors["async_callback_reorder"])
    _add(checks, g, "model.prior.buffer", "buffer prior 0.06",
         0.06, priors["uninitialized_buffer_flake"])
    _add(checks, g, "model.prior.temp", "temp prior 0.12",
         0.12, priors["shared_temp_resource_contention"])
    _add(checks, g, "model.prior.clock", "clock prior 0.09",
         0.09, priors["clock_boundary_rounding"])
    _add(checks, g, "model.prior.seed", "seed prior 0.05",
         0.05, priors["seed_dependent_rare_fault"])
    _add(checks, g, "model.prior.retry", "retry prior 0.25",
         0.25, priors["retry_masks_real_bug"])
    _add(checks, g, "model.prior.bus", "bus prior 0.07",
         0.07, priors["intermittent_bus_drop"])
    _add(checks, g, "model.prior.timeout", "timeout prior 0.11",
         0.11, priors["timeout_threshold_border"])
    _add(checks, g, "model.prior.two", "two-event prior 0.08",
         0.08, priors["two_event_interaction_bug"])
    _add(checks, g, "model.prior.three", "three-event prior 0.04",
         0.04, priors["three_event_min_repro"])
    _add(checks, g, "model.prior.limitation", "한계 prior 1/5000",
         BITFLIP_RATE, priors[LIMITATION_KEY])

    # 오라클 경계 — 패턴마다 양성·단일 음성·노이즈·순서 반전.
    for spec in PATTERNS:
        key = spec.key
        evs = [
            _ev(kind, i)
            for i, (kind, _t, _d) in enumerate(spec.essential)
        ]
        _add(checks, g, f"model.oracle.{key}.positive",
             f"{key} 핵심 이벤트만 → 실패", True, oracle_fails(key, evs))
        _add(checks, g, f"model.oracle.{key}.noise_only",
             f"{key} 노이즈만 → 정상", False, oracle_fails(key, _noise(4)))
        _add(checks, g, f"model.oracle.{key}.empty",
             f"{key} 빈 부분집합 → 정상", False, oracle_fails(key, []))
        _add(checks, g, f"model.oracle.{key}.with_noise",
             f"{key} 노이즈 섞여도 실패",
             True, oracle_fails(key, _noise(2) + evs + _noise(2)))
        if len(evs) >= 2:
            # 하나씩 빼면 정상 — 각 핵심 이벤트가 필요하다.
            for i in range(len(evs)):
                sub = evs[:i] + evs[i + 1 :]
                _add(checks, g, f"model.oracle.{key}.drop_{i + 1}",
                     f"{key} E{i + 1} 빠지면 정상",
                     False, oracle_fails(key, sub))
    # 순서 반전 음성 — 선행 관계 규칙.
    rev = [_ev("deadline_check", 0), _ev("jitter_spike", 1)]
    _add(checks, g, "model.oracle.timing.reversed",
         "deadline → jitter 역순은 정상", False,
         oracle_fails("timing_jitter_race", rev))
    rev_leak = [_ev("leak_read", 0), _ev("leak_write", 1)]
    _add(checks, g, "model.oracle.leak.reversed",
         "read → write 역순은 정상", False,
         oracle_fails("order_dependent_state_leak", rev_leak))
    ordered_cb = [_ev("cb_a", 0), _ev("cb_b", 1)]
    _add(checks, g, "model.oracle.cb.ordered",
         "콜백 A → B 정상 순서", False,
         oracle_fails("async_callback_reorder", ordered_cb))
    benign = [_ev("benign_jitter", 0), _ev("deadline_check", 1)]
    _add(checks, g, "model.oracle.timing.benign",
         "양성 지터는 실패 아님", False,
         oracle_fails("timing_jitter_race", benign))
    _add(checks, g, "model.oracle.timing.benign_not_spike",
         "benign_jitter 와 jitter_spike 는 다른 종류",
         True, str(EventKind.BENIGN_JITTER) != str(EventKind.JITTER_SPIKE))

    # 서명·분류
    for spec in PATTERNS:
        _add(checks, g, f"model.classify.{spec.key}",
             f"{spec.key} 서명 분류", spec.key,
             classify_signature(spec.minimal_kinds))
        _add(checks, g, f"model.sig.{spec.key}",
             f"{spec.key} 최소 서명 = 이벤트 종류", spec.minimal_kinds,
             signature([
                 _ev(k, i) for i, (k, _t, _d) in enumerate(spec.essential)
             ]))
    _add(checks, g, "model.classify.none", "노이즈만 서명 → 미분류",
         None, classify_signature(("nominal",)))
    _add(checks, g, "model.classify.unknown", "모르는 서명 → 미분류",
         None, classify_signature(("jitter_spike",)))
    _add(checks, g, "model.sig.nominal_ignored", "서명은 nominal 무시",
         ("jitter_spike",), signature([_ev("nominal"), _ev("jitter_spike")]))
    _add(checks, g, "model.oracle.unknown_key", "모르는 패턴 키 → KeyError", True,
         _raises_key_error())

    # reduction_pct·median
    _add(checks, g, "model.reduction.40_2", "축소율 40→2 = 95 %", 95.0,
         reduction_pct(40, 2))
    _add(checks, g, "model.reduction.46_3", "축소율 46→3 = 93.478 %",
         93.478, round(reduction_pct(46, 3), 3))
    _add(checks, g, "model.reduction.40_40", "축소 없음 0 %",
         0.0, reduction_pct(40, 40))
    _add(checks, g, "model.reduction.zero", "원본 0 → 0 %",
         0.0, reduction_pct(0, 0))
    _add(checks, g, "model.median.odd", "median([1,2,3]) = 2",
         2.0, median([1.0, 2.0, 3.0]))
    _add(checks, g, "model.median.even", "median([1,2,3,4]) = 2.5",
         2.5, median([1.0, 2.0, 3.0, 4.0]))
    _add(checks, g, "model.splitmix.randrange", "randrange(7) ∈ [0,6]",
         True, 0 <= SplitMix64(1).randrange(7) <= 6)
    _add(checks, g, "model.splitmix.uniform", "uniform ∈ [0,1)",
         True, 0.0 <= SplitMix64(1).uniform() < 1.0)


def _raises_key_error() -> bool:
    try:
        oracle_fails("no_such_pattern", [])
    except KeyError:
        return True
    return False


# ── ddmin 검사 ──────────────────────────────────────────────────────────────
def _ddmin_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "ddmin"
    dv = run["vectors"]["ddmin"]
    _cmp_tree(checks, g, {
        "original_len": 40, "minimal_len": 1, "reduction_pct": 97.5, "calls": 9,
        "one_minimal": True, "signature": ["slow_step"],
    }, dv["single"], "ddmin.vector.single")
    _cmp_tree(checks, g, {
        "original_len": 40, "minimal_len": 2, "reduction_pct": 95.0,
        "calls": 74, "one_minimal": True,
        "signature": ["deadline_check", "jitter_spike"],
    }, dv["pair"], "ddmin.vector.pair")
    _cmp_tree(checks, g, {
        "original_len": 46, "minimal_len": 3, "reduction_pct": 93.478,
        "calls": 110, "one_minimal": True,
        "signature": ["event_p", "event_q", "event_r"],
    }, dv["triple"], "ddmin.vector.triple")

    # 알고리즘 성질 — 직접 호출
    events = [_ev("nominal") for _ in range(12)]
    events[3] = _ev("jitter_spike", 3)
    events[9] = _ev("deadline_check", 9)
    minimal, calls = ddmin(events, lambda s: oracle_fails("timing_jitter_race", s))
    _add(checks, g, "ddmin.prop.minimal_len", "12칸 지터 레이스 → 2",
         2, len(minimal))
    _add(checks, g, "ddmin.prop.subsequence", "최소 반례는 원본의 부분수열",
         True, all(e in events for e in minimal))
    _add(checks, g, "ddmin.prop.order_kept", "최소 반례 순서 보존",
         ["jitter_spike", "deadline_check"], [e.kind for e in minimal])
    one_ok, one_calls = verify_one_minimal(
        minimal, lambda s: oracle_fails("timing_jitter_race", s)
    )
    _add(checks, g, "ddmin.prop.one_minimal", "1-최소 검증 통과",
         True, one_ok)
    _add(checks, g, "ddmin.prop.one_minimal_calls", "1-최소 검증 호출 2",
         2, one_calls)
    _add(checks, g, "ddmin.prop.calls_positive", "오라클 호출 > 0",
         True, calls > 0)
    _add(checks, g, "ddmin.prop.minimal_fails", "최소 반례는 실패 재현",
         True, oracle_fails("timing_jitter_race", minimal))

    # 비실패 입력 — 축소할 실패가 없다.
    none_min, none_calls = ddmin(
        [_ev("nominal"), _ev("nominal")],
        lambda s: oracle_fails("timing_jitter_race", s),
    )
    _add(checks, g, "ddmin.nonfail.empty", "실패 없는 입력 → 빈 목록",
         [], [e.kind for e in none_min])
    _add(checks, g, "ddmin.nonfail.calls", "실패 없는 입력 → 호출 1",
         1, none_calls)
    empty_seq: list[TraceEvent] = []
    empty_min, empty_calls = ddmin(
        empty_seq, lambda s: oracle_fails("timing_jitter_race", s)
    )
    _add(checks, g, "ddmin.empty.empty", "빈 입력 → 빈 목록", 0, len(empty_min))
    _add(checks, g, "ddmin.empty.calls", "빈 입력 → 호출 1", 1, empty_calls)

    # 한 원소 — 그대로 반환.
    one_min, one_call = ddmin(
        [_ev("slow_step")], lambda s: oracle_fails("timeout_threshold_border", s)
    )
    _add(checks, g, "ddmin.single.kept", "1원소 실패 → 그대로",
         ["slow_step"], [e.kind for e in one_min])
    _add(checks, g, "ddmin.single.calls", "1원소 실패 → 호출 1", 1, one_call)

    # 1-최소 검증의 음성 — 노이즈가 끼면 1-최소가 아니다.
    noisy = [_ev("jitter_spike"), _ev("nominal"), _ev("deadline_check")]
    neg_ok, _ = verify_one_minimal(
        noisy, lambda s: oracle_fails("timing_jitter_race", s)
    )
    _add(checks, g, "ddmin.verify.negative", "노이즈 끼면 1-최소 아님",
         False, neg_ok)

    # AND 규칙 — 세 이벤트 모두 필요, 순서 무관.
    trio = [_ev("event_r", 0), _ev("event_p", 1), _ev("event_q", 2)]
    tri_min, _ = ddmin(trio, lambda s: oracle_fails("three_event_min_repro", s))
    _add(checks, g, "ddmin.and.order_free", "세 이벤트 순서 무관 → 3개 유지",
         3, len(tri_min))
    pair_any = [_ev("temp_hold_b", 0), _ev("temp_hold_a", 1)]
    pair_min, _ = ddmin(
        pair_any, lambda s: oracle_fails("shared_temp_resource_contention", s)
    )
    _add(checks, g, "ddmin.and.pair", "temp 두 셰어드 동시 → 2개",
         2, len(pair_min))

    # 하나뿐인 핵심 이벤트 — ANY 규칙, 노이즈만 걷어낸다.
    rare_trace = [_ev("nominal") for _ in range(9)]
    rare_trace[4] = _ev("rare_branch", 4)
    rare_min, _ = ddmin(
        rare_trace, lambda s: oracle_fails("seed_dependent_rare_fault", s)
    )
    _add(checks, g, "ddmin.any.single", "희귀 분기 하나 → 1개",
         ["rare_branch"], [e.kind for e in rare_min])


# ── 정상 스위트 검사 ────────────────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "normal"
    normal = run["normal"]
    _add(checks, g, "normal.trials", "정상 3갈래 × 200 = 600회",
         600, normal["trials"])
    _add(checks, g, "normal.false_alarms", "정상 오탐 0/600",
         0, normal["false_alarms"])
    _add(checks, g, "normal.rate", "정상 오탐률 0.0 %",
         0.0, normal["false_positive_rate_pct"])
    _add(checks, g, "normal.wilson", "정상 Wilson 95 % 상한 0.6362 %",
         0.6362, normal["wilson95_upper_pct"])
    _add(checks, g, "normal.tests", "정상 테스트 실행 14,400",
         14400, normal["tests_executed"])
    _add(checks, g, "normal.tests_per_run", "스위트 1회 24개 테스트",
         SUITE_SIZE, normal["tests_per_run"])
    _add(checks, g, "normal.families_order", "정상 갈래 순서",
         list(NORMAL_FAMILIES), list(normal["families"].keys()))
    for fam in NORMAL_FAMILIES:
        got = normal["families"][fam]
        _cmp_tree(checks, g, NORMAL_FAMILY_CONTRACT[fam], got, f"normal.{fam}")
    _add(checks, g, "normal.family_count", "정상 갈래 3",
         len(NORMAL_FAMILY_CONTRACT), len(normal["families"]))
    _add(checks, g, "normal.trace_len_runs", "정상 트레이스 길이 40~47 변동",
         True, normal["trace_len"]["min"] >= 40.0
         and normal["trace_len"]["max"] <= 47.0)


# ── 시나리오 검사 ───────────────────────────────────────────────────────────
def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "scenario"
    scenarios = run["scenarios"]
    _add(checks, g, "scenario.order", "시나리오 13종 순서",
         [p.key for p in PATTERNS], run["scenario_order"])
    for key, contract in SCENARIO_CONTRACT.items():
        got = scenarios[key]
        _cmp_tree(checks, g, contract, got, f"scenario.{key}")
    for key in TARGET_KEYS:
        got = scenarios[key]
        _add(checks, g, f"scenario.{key}.diagnosed_key",
             f"{key} 분류 결과가 자기 자신",
             {key: got["ddmin_runs"]}, got["diagnosed"])
    lim = scenarios[LIMITATION_KEY]
    _add(checks, g, "scenario.limitation.no_ddmin",
         "한계 시나리오는 ddmin 0회", 0, lim["ddmin_runs"])
    _add(checks, g, "scenario.limitation.nulls",
         "한계 시나리오 통계 null",
         [None, None, None, None],
         [lim["orig_len"], lim["min_len"], lim["reduction_pct"],
          lim["calls"]])
    _add(checks, g, "scenario.retry.visible_zero",
         "retry 시나리오는 스위트 표시 실패 0",
         0, scenarios["retry_masks_real_bug"]["suite_visible_fail"])
    _add(checks, g, "scenario.retry.reproduced",
         "retry 시나리오 재현 37/200",
         37, scenarios["retry_masks_real_bug"]["reproduced"])


# ── 합계·설정 계약 검사 ─────────────────────────────────────────────────────
def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "contract"
    _cmp_tree(checks, g, TOTALS_CONTRACT, run["totals"], "contract.totals")

    cfg = run["config"]
    _add(checks, g, "contract.config.base_seed", "기본 시드 20261234",
         20261234, cfg["base_seed"])
    _add(checks, g, "contract.config.fault_trials", "시나리오 200회",
         200, cfg["fault_trials"])
    _add(checks, g, "contract.config.normal_trials", "정상 200회",
         200, cfg["normal_trials"])
    _add(checks, g, "contract.config.stabilize_trials", "안정 재현 200회",
         200, cfg["stabilize_trials"])
    _add(checks, g, "contract.config.suite_size", "스위트 24", 24, cfg["suite_size"])
    _add(checks, g, "contract.config.max_retries", "재시도 3", 3, cfg["max_retries"])
    _add(checks, g, "contract.config.pattern_count", "패턴 12",
         12, cfg["pattern_count"])
    _add(checks, g, "contract.config.limitation_count", "한계 1",
         1, cfg["limitation_count"])
    _add(checks, g, "contract.config.suite_tests", "스위트 목록 = SUITE_TESTS",
         list(SUITE_TESTS), cfg["suite_tests"])
    _cmp_tree(checks, g, THRESHOLD_CONTRACT, cfg["thresholds"],
              "contract.thresholds")

    # 합계 관계식
    t = run["totals"]
    _add(checks, g, "contract.rel.fault_trials",
         "12 × 200 = 2,400 시행",
         t["target_scenarios"] * t["fault_trials"], t["target_trials"])
    _add(checks, g, "contract.rel.ddmin_runs", "ddmin 실행 = 재현 수",
         t["reproduced"], t["ddmin_runs"])
    _add(checks, g, "contract.rel.one_minimal", "1-최소 전부 통과",
         t["ddmin_runs"], t["one_minimal_ok"])
    _add(checks, g, "contract.rel.signature", "서명 전부 일치",
         t["ddmin_runs"], t["signature_ok"])
    _add(checks, g, "contract.rel.diagnosis", "분류 전부 일치",
         t["ddmin_runs"], t["diagnosis_ok"])
    _add(checks, g, "contract.rel.stabilized",
         "안정 재현 실패 = 검사 수",
         t["stabilized_checks"], t["stabilized_fails"])
    _add(checks, g, "contract.rel.stabilized_per_run",
         "안정 재현 = ddmin 실행 × 200",
         t["ddmin_runs"] * 200, t["stabilized_checks"])
    _add(checks, g, "contract.rel.seed_replay",
         "시드 재실행 = 총 실행 수",
         t["seed_replay_total"], t["seed_replay_identical"])
    _add(checks, g, "contract.rel.visible",
         "표시 실패 + retry 재현 = 전체 재현",
         t["reproduced"],
         t["suite_visible_fail"] + scenarios_retry(run))
    _add(checks, g, "contract.rel.control", "대조 시행 = 13 × 200",
         13 * t["fault_trials"], t["control_trials"])
    _add(checks, g, "contract.rel.control_fa", "대조 오탐 0",
         0, t["control_false_alarms"])
    _add(checks, g, "contract.rel.normal_fa", "정상 오탐 0",
         0, t["normal_false_alarms"])
    _add(checks, g, "contract.rel.limitation", "한계 재현 0",
         0, t["limitation_reproduced"])
    _add(checks, g, "contract.rel.repro_rate", "전체 재현율 10.875 %",
         10.875, round(100.0 * t["reproduced"] / t["target_trials"], 3))
    _add(checks, g, "contract.rel.reduction_range",
         "전체 평균 축소율 90~99 %", True,
         90.0 <= t["reduction_pct_mean"] <= 99.0)
    _add(checks, g, "contract.rel.min_len_range",
         "전체 평균 최소 길이 1~3", True,
         1.0 <= t["min_len_mean"] <= 3.0)


def scenarios_retry(run: dict[str, Any]) -> int:
    return int(run["scenarios"]["retry_masks_real_bug"]["reproduced"])


# ── 재현 검사 ───────────────────────────────────────────────────────────────
def _replay_check(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    del run
    g = "replay"
    base = BASE_SEED
    # timing_jitter_race 스트림 0, 첫 실패 시드(trial 2).
    seed = M._trial_seed(base, 0, 2)
    out = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    _add(checks, g, "replay.timing.failed", "timing 첫 실패 시드 재실행 → 실패",
         True, out.failed)
    _add(checks, g, "replay.timing.essential",
         "timing 실패 트레이스 핵심 이벤트",
         ("jitter_spike", "deadline_check"), out.essential)
    minimal, _calls = ddmin(
        list(out.trace),
        lambda s: oracle_fails("timing_jitter_race", s),
    )
    _add(checks, g, "replay.timing.minimal",
         "같은 시드 ddmin → 최소 2개",
         ("deadline_check", "jitter_spike"), signature(minimal))
    out_again = M.run_trial("timing_jitter_race", seed, trial=2, inject=True)
    _add(checks, g, "replay.timing.same_seed_identical",
         "같은 시드 두 번 → 같은 트레이스 길이",
         out.trace_len, out_again.trace_len)

    # retry_masks_real_bug — 스위트 표시는 통과, 진단 모드는 실패.
    rseed = M._trial_seed(base, 7, 10)
    rout = M.run_trial("retry_masks_real_bug", rseed, trial=10, inject=True)
    _add(checks, g, "replay.retry.visible", "retry 첫 시드 — 스위트 표시 실패 아님",
         False, rout.suite_visible_fail)
    _add(checks, g, "replay.retry.diagnosis_failed",
         "retry 첫 시드 — 진단 모드 실패", True, rout.failed)

    # 결함 끄면 같은 시드에서도 실패하지 않는다.
    out_off = M.run_trial("timing_jitter_race", seed, trial=2, inject=False)
    _add(checks, g, "replay.control_off", "같은 시드 결함 끔 → 정상",
         False, out_off.failed)

    # 작은 실험 두 번은 같다.
    a = M.run_experiment(
        normal_trials=2, fault_trials=2, stabilize_trials=2
    )
    b = M.run_experiment(
        normal_trials=2, fault_trials=2, stabilize_trials=2
    )
    for k in ("generated_at", "runtime_sec"):
        a.pop(k, None)
        b.pop(k, None)
    _add(checks, g, "replay.experiment_deterministic",
         "작은 실험 2회 재실행 결과 동일", True, a == b)


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _model_checks(checks, run)
    _ddmin_checks(checks, run)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_check(checks, run)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #10 — 가상 회귀 스위트 플레이키 진단·시드 재현·최소 반례 축소 "
        f"게이트 — {summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 재현 | 재현율 % (Wilson 95 %) | ddmin 최소 (축소 %·호출) "
        "| 1-최소·분류 | 안정 재현 | 대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        mn = scn["min_len"]
        red = scn["reduction_pct"]
        if mn is not None and red is not None and scn["calls"] is not None:
            dd_text = (
                f"{mn['median']} ({red['median']}·{scn['calls']['median']})"
            )
        else:
            dd_text = "—"
        lines.append(
            f"| {key} | {scn['reproduced']}/{scn['trials']} "
            f"| {scn['repro_rate_pct']} ({scn['wilson95_lower_pct']}~"
            f"{scn['wilson95_upper_pct']}) | {dd_text} "
            f"| {scn['one_minimal_ok']}·{scn['diagnosis_ok']}/{scn['ddmin_runs']} "
            f"| {scn['stabilized_fails']}/{scn['stabilized_checks']} "
            f"| {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 스위트 3갈래 × 200회: 오탐 {normal['false_alarms']}/"
        f"{normal['trials']} ({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 테스트 실행 "
        f"{normal['tests_executed']}"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #10 플레이키 진단·시드 재현·최소 반례 축소 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/flaky_delta_debug",
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
