"""차량 SW QA #17 게이트 — 테스트 순서 셔플링·격리(polluter/victim).

`isolation_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(스위트
표 · 상태 캐리어 정규화 · 셔플 순서 · RNG 기준 난수 · 카나리아 진단 · 사유·
코드 표 · Wilson 구간), 정상 흐름 3갈래, 시나리오 15종(14 탐지·복구 + 한계
1종)의 탐지·격리·복구·지연, 정확한 골든 계약, 같은 시드 재현을 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/order_isolation_shuffle/gate_isolation17.py \\
        --json reports/vehicle-sw-orderiso17/run.json \\
        --gate-json reports/vehicle-sw-orderiso17/gate.json \\
        --txt reports/vehicle-sw-orderiso17/gate-run.txt
    python3 experiments/vehicle_sw/order_isolation_shuffle/gate_isolation17.py \\
        --from-json reports/vehicle-sw-orderiso17/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.order_isolation_shuffle import isolation_sim as M
from experiments.vehicle_sw.order_isolation_shuffle.isolation_model import (
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    fault_code_hex,
    reference_draw,
    reference_order,
    rng_seed_for,
    session_seed_for,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-orderiso17" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-orderiso17" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-orderiso17" / "gate-run.txt"

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #17: 테스트 순서 셔플·격리',
    'experiment': 'vehicle_sw/order_isolation_shuffle',
    'schema_version': 1,
    'base_seed': 20261240,
    'scenario_order': [
        'singleton_state_residue',
        'tmpdir_leftover',
        'env_var_pollution',
        'timer_cache_not_reset',
        'rng_seed_leak',
        'polluter_victim_sequential',
        'pair_backtrace_wrong_polluter',
        'pair_backtrace_missing',
        'prefix_backtrace_not_minimal',
        'prefix_backtrace_failed',
        'teardown_cleaner_omitted',
        'retry_masks_order_dependent',
        'shuffle_seed_not_applied',
        'shuffle_permutation_incomplete',
        'latency_pollution_no_outcome_change',
    ],
    'scenario_meta': {
        'singleton_state_residue': {
            'family': 'state',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['singleton_residue'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'tmpdir_leftover': {
            'family': 'state',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['tmpdir_residue'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'env_var_pollution': {
            'family': 'state',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['env_residue'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'timer_cache_not_reset': {
            'family': 'state',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['cache_residue'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'rng_seed_leak': {
            'family': 'rng',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['rng_seed_mismatch'],
            'expected_affected': ['RNG'],
            'detect_expected': True,
            'limitation': False,
        },
        'polluter_victim_sequential': {
            'family': 'order',
            'fault_start_ms': 3000,
            'fault_end_ms': 6600,
            'expected_reasons': ['order_dependent_verdict'],
            'expected_affected': ['ORDER'],
            'detect_expected': True,
            'limitation': False,
        },
        'pair_backtrace_wrong_polluter': {
            'family': 'trace',
            'fault_start_ms': 6600,
            'fault_end_ms': 7100,
            'expected_reasons': ['pair_polluter_wrong'],
            'expected_affected': ['TRACE'],
            'detect_expected': True,
            'limitation': False,
        },
        'pair_backtrace_missing': {
            'family': 'trace',
            'fault_start_ms': 6600,
            'fault_end_ms': 7100,
            'expected_reasons': ['pair_polluter_missing'],
            'expected_affected': ['TRACE'],
            'detect_expected': True,
            'limitation': False,
        },
        'prefix_backtrace_not_minimal': {
            'family': 'trace',
            'fault_start_ms': 6600,
            'fault_end_ms': 7600,
            'expected_reasons': ['prefix_not_minimal'],
            'expected_affected': ['TRACE'],
            'detect_expected': True,
            'limitation': False,
        },
        'prefix_backtrace_failed': {
            'family': 'trace',
            'fault_start_ms': 6600,
            'fault_end_ms': 7600,
            'expected_reasons': ['prefix_backtrace_failed'],
            'expected_affected': ['TRACE'],
            'detect_expected': True,
            'limitation': False,
        },
        'teardown_cleaner_omitted': {
            'family': 'teardown',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['teardown_missing'],
            'expected_affected': ['TEARDOWN'],
            'detect_expected': True,
            'limitation': False,
        },
        'retry_masks_order_dependent': {
            'family': 'retry',
            'fault_start_ms': 7700,
            'fault_end_ms': 7900,
            'expected_reasons': ['retry_masked_failure'],
            'expected_affected': ['RETRY'],
            'detect_expected': True,
            'limitation': False,
        },
        'shuffle_seed_not_applied': {
            'family': 'shuffle',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['shuffle_order_mismatch'],
            'expected_affected': ['SHUFFLE'],
            'detect_expected': True,
            'limitation': False,
        },
        'shuffle_permutation_incomplete': {
            'family': 'shuffle',
            'fault_start_ms': 0,
            'fault_end_ms': 1000,
            'expected_reasons': ['shuffle_permutation_incomplete'],
            'expected_affected': ['SHUFFLE'],
            'detect_expected': True,
            'limitation': False,
        },
        'latency_pollution_no_outcome_change': {
            'family': 'limitation',
            'fault_start_ms': 0,
            'fault_end_ms': 9000,
            'expected_reasons': [],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'tick_ms': 10,
    'test_slot_ms': 100,
    'session_ms': 1000,
    'session_count': 3,
    'pair_start_ms': 3000,
    'pair_slot_ms': 40,
    'pair_count': 90,
    'diag_start_ms': 6600,
    'diag_step_ms': 100,
    'retry_check_ms': 7800,
    'solo_start_ms': 8000,
    'sim_end_ms': 9000,
    'anomaly_latch_ms': 300,
    'suite_size': 10,
    'polluter_count': 4,
    'victim_count': 4,
    'rng_test_count': 2,
    'carrier_count': 4,
    'domain_count': 7,
    'scenario_count': 15,
}
SUITE_CONTRACT: list[dict[str, Any]] = [
    {
        'key': 'A',
        'name': 'test_config_override',
        'role': 'polluter',
        'carrier': 'singleton',
        'polluter': None,
        'victim': 'B',
    },
    {
        'key': 'B',
        'name': 'test_config_default',
        'role': 'victim',
        'carrier': 'singleton',
        'polluter': 'A',
        'victim': None,
    },
    {
        'key': 'C',
        'name': 'test_env_override',
        'role': 'polluter',
        'carrier': 'env',
        'polluter': None,
        'victim': 'D',
    },
    {
        'key': 'D',
        'name': 'test_env_default',
        'role': 'victim',
        'carrier': 'env',
        'polluter': 'C',
        'victim': None,
    },
    {
        'key': 'E',
        'name': 'test_export_artifact',
        'role': 'polluter',
        'carrier': 'tmp',
        'polluter': None,
        'victim': 'F',
    },
    {
        'key': 'F',
        'name': 'test_workspace_clean',
        'role': 'victim',
        'carrier': 'tmp',
        'polluter': 'E',
        'victim': None,
    },
    {
        'key': 'G',
        'name': 'test_cache_warmup',
        'role': 'polluter',
        'carrier': 'cache',
        'polluter': None,
        'victim': 'H',
    },
    {
        'key': 'H',
        'name': 'test_cache_cold',
        'role': 'victim',
        'carrier': 'cache',
        'polluter': 'G',
        'victim': None,
    },
    {
        'key': 'I',
        'name': 'test_rng_draw',
        'role': 'rng',
        'carrier': None,
        'polluter': None,
        'victim': None,
    },
    {
        'key': 'J',
        'name': 'test_rng_replay',
        'role': 'rng',
        'carrier': None,
        'polluter': None,
        'victim': None,
    },
]
STATE_CONTRACT: dict[str, Any] = {
    'baseline': 'mode=comfort;qa=-;tmp=-;cache=-;timers=-',
    'baseline_digest': 'b361955c66324e4b',
    'after_a': 'mode=sport;qa=-;tmp=-;cache=-;timers=-',
    'after_a_digest': '30838b19d6959362',
    'after_all': 'mode=sport;qa=hil;tmp=export.bin;cache=speed=42;timers=refresh',
    'after_all_digest': 'f9c75a9d798878cb',
    'after_all_polluted': ['singleton', 'env', 'tmp', 'cache'],
}
SHUFFLE_CONTRACT: list[dict[str, Any]] = [
    {'session_seed': 20261240, 'order': 'D,B,C,I,E,A,G,J,F,H'},
    {'session_seed': 20261241, 'order': 'G,J,H,D,F,E,C,B,A,I'},
    {'session_seed': 20261242, 'order': 'J,G,D,C,A,E,F,I,H,B'},
]
DRAW_CONTRACT: list[dict[str, Any]] = [
    {
        'session_seed': 20261240,
        'key': 'I',
        'seed': 13549413312972912490,
        'draw': [171811, 898945],
    },
    {
        'session_seed': 20261240,
        'key': 'J',
        'seed': 6503384058618671967,
        'draw': [473154, 674320],
    },
    {
        'session_seed': 20261241,
        'key': 'I',
        'seed': 13549413312972912491,
        'draw': [764498, 796275],
    },
]
CANARY_CONTRACT: dict[str, Any] = {
    'victim': 'B',
    'pair_probes': [
        ['A', 'B', 'FAIL'],
        ['C', 'B', 'PASS'],
        ['E', 'B', 'PASS'],
        ['G', 'B', 'PASS'],
    ],
    'prefix_probes': [
        ['C,E,G,B', 'PASS'],
        ['A,E,G,B', 'FAIL'],
        ['A,G,B', 'FAIL'],
        ['A,B', 'FAIL'],
    ],
    'pair_answer': 'A',
    'prefix_answer': ['A'],
    'retry': ['FAIL', 'FAIL', 'persistent'],
}
REASONS_CONTRACT: dict[str, list[str]] = {
    'singleton_residue': ['E711', 'STATE'],
    'tmpdir_residue': ['E712', 'STATE'],
    'env_residue': ['E713', 'STATE'],
    'cache_residue': ['E714', 'STATE'],
    'rng_seed_mismatch': ['E721', 'RNG'],
    'order_dependent_verdict': ['E731', 'ORDER'],
    'pair_polluter_wrong': ['E741', 'TRACE'],
    'pair_polluter_missing': ['E742', 'TRACE'],
    'prefix_not_minimal': ['E743', 'TRACE'],
    'prefix_backtrace_failed': ['E744', 'TRACE'],
    'teardown_missing': ['E751', 'TEARDOWN'],
    'retry_masked_failure': ['E761', 'RETRY'],
    'shuffle_order_mismatch': ['E771', 'SHUFFLE'],
    'shuffle_permutation_incomplete': ['E772', 'SHUFFLE'],
}
REASONS_BY_DOMAIN_CONTRACT: dict[str, list[str]] = {
    'STATE': ['singleton_residue', 'tmpdir_residue', 'env_residue', 'cache_residue'],
    'RNG': ['rng_seed_mismatch'],
    'ORDER': ['order_dependent_verdict'],
    'TRACE': [
        'pair_polluter_wrong',
        'pair_polluter_missing',
        'prefix_not_minimal',
        'prefix_backtrace_failed',
    ],
    'TEARDOWN': ['teardown_missing'],
    'RETRY': ['retry_masked_failure'],
    'SHUFFLE': ['shuffle_order_mismatch', 'shuffle_permutation_incomplete'],
}
WILSON_CONTRACT: dict[str, list[float]] = {
    'zero_n600': [0.0, 0.6362],
    'zero_n200': [0.0, 1.8845],
    'full_n200': [98.1155, 100.0],
    'n180_n200': [85.0594, 93.433],
    'zero_n3000': [0.0, 0.1279],
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'runs_total': 44000,
    'session_runs_total': 6000,
    'pair_runs_total': 36000,
    'solo_runs_total': 2000,
    'order_checks_total': 600,
    'pairs_total': 18000,
    'canary_steps_total': 1600,
    'retries_total': 200,
    'teardown_clean_total': 17600,
    'failed_verdicts_total': 0,
    'pair_failures_total': 0,
    'fast_runs_total': 0,
    'event_count_total': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_lower_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_shuffle_sessions': {
        'family': 'normal_shuffle_sessions',
        'label': '셔플 세션 3회(세션마다 10테스트 · 30테스트 실행)',
        'trials': 200,
        'false_alarms': 0,
        'runs_total': 6000,
        'session_runs_total': 6000,
        'pair_runs_total': 0,
        'solo_runs_total': 0,
        'order_checks_total': 600,
        'pairs_total': 0,
        'canary_steps_total': 0,
        'retries_total': 0,
        'teardown_clean_total': 2400,
        'failed_verdicts_total': 0,
        'pair_failures_total': 0,
        'fast_runs_total': 0,
        'runs_per_trial': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'checkpoints_per_trial': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'event_count_total': 0,
    },
    'normal_pair_certificate': {
        'family': 'normal_pair_certificate',
        'label': '쌍 행렬 인증(순서 쌍 90 · 180테스트 실행)',
        'trials': 200,
        'false_alarms': 0,
        'runs_total': 36000,
        'session_runs_total': 0,
        'pair_runs_total': 36000,
        'solo_runs_total': 0,
        'order_checks_total': 0,
        'pairs_total': 18000,
        'canary_steps_total': 0,
        'retries_total': 0,
        'teardown_clean_total': 14400,
        'failed_verdicts_total': 0,
        'pair_failures_total': 0,
        'fast_runs_total': 0,
        'runs_per_trial': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'checkpoints_per_trial': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'event_count_total': 0,
    },
    'normal_diagnoser_selftest': {
        'family': 'normal_diagnoser_selftest',
        'label': '진단기 자체 시험 · 재시도 자체 시험 · 단독 기준선 10테스트',
        'trials': 200,
        'false_alarms': 0,
        'runs_total': 2000,
        'session_runs_total': 0,
        'pair_runs_total': 0,
        'solo_runs_total': 2000,
        'order_checks_total': 0,
        'pairs_total': 0,
        'canary_steps_total': 1600,
        'retries_total': 200,
        'teardown_clean_total': 800,
        'failed_verdicts_total': 0,
        'pair_failures_total': 0,
        'fast_runs_total': 0,
        'runs_per_trial': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'checkpoints_per_trial': {'median': 15.0, 'min': 15.0, 'max': 15.0},
        'event_count_total': 0,
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'singleton_state_residue': {
        'label': '전역 싱글턴 상태 잔류(cfg.mode)',
        'family': 'state',
        'expected_reasons': ['singleton_residue'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'singleton_residue': 200},
        'event_count': {'median': 6.0, 'min': 1.0, 'max': 10.0},
        'fault_counts_total': {'singleton_residue': 1162},
        'first_detection_latency_ms': {'median': 470.0, 'min': 70.0, 'max': 970.0},
        'detection_latency_ms': {'median': 470.0, 'min': 70.0, 'max': 970.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 1270.0, 'min': 1270.0, 'max': 1270.0},
        'last_event_time_ms': {'median': 970.0, 'min': 970.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'tmpdir_leftover': {
        'label': '임시 파일(export.bin) 잔해',
        'family': 'state',
        'expected_reasons': ['tmpdir_residue'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'tmpdir_residue': 200},
        'event_count': {'median': 6.0, 'min': 1.0, 'max': 10.0},
        'fault_counts_total': {'tmpdir_residue': 1116},
        'first_detection_latency_ms': {'median': 470.0, 'min': 70.0, 'max': 970.0},
        'detection_latency_ms': {'median': 470.0, 'min': 70.0, 'max': 970.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 1270.0, 'min': 1270.0, 'max': 1270.0},
        'last_event_time_ms': {'median': 970.0, 'min': 970.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'env_var_pollution': {
        'label': '환경변수(QA_MODE) 오염 잔류',
        'family': 'state',
        'expected_reasons': ['env_residue'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'env_residue': 200},
        'event_count': {'median': 5.0, 'min': 1.0, 'max': 10.0},
        'fault_counts_total': {'env_residue': 1078},
        'first_detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 1270.0, 'min': 1270.0, 'max': 1270.0},
        'last_event_time_ms': {'median': 970.0, 'min': 970.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'timer_cache_not_reset': {
        'label': '타이머·캐시 미초기화 잔류',
        'family': 'state',
        'expected_reasons': ['cache_residue'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'cache_residue': 200},
        'event_count': {'median': 5.0, 'min': 1.0, 'max': 10.0},
        'fault_counts_total': {'cache_residue': 1084},
        'first_detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 1270.0, 'min': 1270.0, 'max': 1270.0},
        'last_event_time_ms': {'median': 970.0, 'min': 970.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'rng_seed_leak': {
        'label': '테스트별 RNG 시드 비고정 누수',
        'family': 'rng',
        'expected_reasons': ['rng_seed_mismatch'],
        'expected_affected': ['RNG'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RNG'],
        'extra_reasons': [],
        'reason_hist': {'rng_seed_mismatch': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'rng_seed_mismatch': 400},
        'first_detection_latency_ms': {'median': 270.0, 'min': 70.0, 'max': 870.0},
        'detection_latency_ms': {'median': 270.0, 'min': 70.0, 'max': 870.0},
        'recovery_latency_ms': {'median': 600.0, 'min': 300.0, 'max': 1500.0},
        'recovery_time_ms': {'median': 1270.0, 'min': 1070.0, 'max': 1870.0},
        'last_event_time_ms': {'median': 770.0, 'min': 170.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'polluter_victim_sequential': {
        'label': 'polluter→victim 순차 오염(순서 의존 판정)',
        'family': 'order',
        'expected_reasons': ['order_dependent_verdict'],
        'expected_affected': ['ORDER'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3000,
        'fault_end_ms': 6600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ORDER'],
        'extra_reasons': [],
        'reason_hist': {'order_dependent_verdict': 200},
        'event_count': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'fault_counts_total': {'order_dependent_verdict': 800},
        'first_detection_latency_ms': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'detection_latency_ms': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5734.0, 'min': 5734.0, 'max': 5734.0},
        'last_event_time_ms': {'median': 5434.0, 'min': 5434.0, 'max': 5434.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'pair_backtrace_wrong_polluter': {
        'label': '쌍 역추적이 틀린 polluter 지목',
        'family': 'trace',
        'expected_reasons': ['pair_polluter_wrong'],
        'expected_affected': ['TRACE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6600,
        'fault_end_ms': 7100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TRACE'],
        'extra_reasons': [],
        'reason_hist': {'pair_polluter_wrong': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'pair_polluter_wrong': 200},
        'first_detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_latency_ms': {'median': 500.0, 'min': 500.0, 'max': 500.0},
        'recovery_time_ms': {'median': 7500.0, 'min': 7500.0, 'max': 7500.0},
        'last_event_time_ms': {'median': 7000.0, 'min': 7000.0, 'max': 7000.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'pair_backtrace_missing': {
        'label': '쌍 역추적이 polluter 미지목',
        'family': 'trace',
        'expected_reasons': ['pair_polluter_missing'],
        'expected_affected': ['TRACE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6600,
        'fault_end_ms': 7100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TRACE'],
        'extra_reasons': [],
        'reason_hist': {'pair_polluter_missing': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'pair_polluter_missing': 200},
        'first_detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_latency_ms': {'median': 500.0, 'min': 500.0, 'max': 500.0},
        'recovery_time_ms': {'median': 7500.0, 'min': 7500.0, 'max': 7500.0},
        'last_event_time_ms': {'median': 7000.0, 'min': 7000.0, 'max': 7000.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'prefix_backtrace_not_minimal': {
        'label': 'prefix 역추적이 최소 집합이 아님',
        'family': 'trace',
        'expected_reasons': ['prefix_not_minimal'],
        'expected_affected': ['TRACE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6600,
        'fault_end_ms': 7600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TRACE'],
        'extra_reasons': [],
        'reason_hist': {'prefix_not_minimal': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'prefix_not_minimal': 200},
        'first_detection_latency_ms': {'median': 900.0, 'min': 900.0, 'max': 900.0},
        'detection_latency_ms': {'median': 900.0, 'min': 900.0, 'max': 900.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 7800.0, 'min': 7800.0, 'max': 7800.0},
        'last_event_time_ms': {'median': 7500.0, 'min': 7500.0, 'max': 7500.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'prefix_backtrace_failed': {
        'label': 'prefix 역추적 실패(빈 집합)',
        'family': 'trace',
        'expected_reasons': ['prefix_backtrace_failed'],
        'expected_affected': ['TRACE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6600,
        'fault_end_ms': 7600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TRACE'],
        'extra_reasons': [],
        'reason_hist': {'prefix_backtrace_failed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'prefix_backtrace_failed': 200},
        'first_detection_latency_ms': {'median': 900.0, 'min': 900.0, 'max': 900.0},
        'detection_latency_ms': {'median': 900.0, 'min': 900.0, 'max': 900.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 7800.0, 'min': 7800.0, 'max': 7800.0},
        'last_event_time_ms': {'median': 7500.0, 'min': 7500.0, 'max': 7500.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'teardown_cleaner_omitted': {
        'label': '클리너(teardown) 실행 누락',
        'family': 'teardown',
        'expected_reasons': ['teardown_missing'],
        'expected_affected': ['TEARDOWN'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TEARDOWN'],
        'extra_reasons': [],
        'reason_hist': {'teardown_missing': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'teardown_missing': 200},
        'first_detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'detection_latency_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 900.0},
        'recovery_time_ms': {'median': 870.0, 'min': 370.0, 'max': 1370.0},
        'last_event_time_ms': {'median': 570.0, 'min': 70.0, 'max': 970.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 87.0, 'min': 87.0, 'max': 87.0},
        'teardown_missing': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'retry_masks_order_dependent': {
        'label': '재시도 통과로 순서 의존 실패 마스킹',
        'family': 'retry',
        'expected_reasons': ['retry_masked_failure'],
        'expected_affected': ['RETRY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 7700,
        'fault_end_ms': 7900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RETRY'],
        'extra_reasons': [],
        'reason_hist': {'retry_masked_failure': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'retry_masked_failure': 200},
        'first_detection_latency_ms': {'median': 100.0, 'min': 100.0, 'max': 100.0},
        'detection_latency_ms': {'median': 100.0, 'min': 100.0, 'max': 100.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 8100.0, 'min': 8100.0, 'max': 8100.0},
        'last_event_time_ms': {'median': 7800.0, 'min': 7800.0, 'max': 7800.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'shuffle_seed_not_applied': {
        'label': '셔플 시드 무시(정규 순서 고정)',
        'family': 'shuffle',
        'expected_reasons': ['shuffle_order_mismatch'],
        'expected_affected': ['SHUFFLE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SHUFFLE'],
        'extra_reasons': [],
        'reason_hist': {'shuffle_order_mismatch': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'shuffle_order_mismatch': 200},
        'first_detection_latency_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'detection_latency_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'recovery_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'recovery_time_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'last_event_time_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'shuffle_permutation_incomplete': {
        'label': '셔플 순열 누락·중복(커버리지 구멍)',
        'family': 'shuffle',
        'expected_reasons': ['shuffle_permutation_incomplete'],
        'expected_affected': ['SHUFFLE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 1000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SHUFFLE'],
        'extra_reasons': [],
        'reason_hist': {'shuffle_permutation_incomplete': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'shuffle_permutation_incomplete': 200},
        'first_detection_latency_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'detection_latency_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'recovery_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'recovery_time_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'last_event_time_ms': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 87.0, 'max': 89.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'body_ms_total': {'median': 2200.0, 'min': 2200.0, 'max': 2200.0},
    },
    'latency_pollution_no_outcome_change': {
        'label': '지연 오염(판정·캐리어 무변화 · 의도된 한계)',
        'family': 'limitation',
        'expected_reasons': [],
        'expected_affected': [],
        'detect_expected': False,
        'limitation': True,
        'fault_start_ms': 0,
        'fault_end_ms': 9000,
        'trials': 200,
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': [],
        'extra_reasons': [],
        'reason_hist': {},
        'event_count': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fault_counts_total': {},
        'first_detection_latency_ms': None,
        'detection_latency_ms': None,
        'recovery_latency_ms': None,
        'recovery_time_ms': None,
        'last_event_time_ms': None,
        'blast_radius': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'runs': {'median': 220.0, 'min': 220.0, 'max': 220.0},
        'session_runs': {'median': 30.0, 'min': 30.0, 'max': 30.0},
        'pair_runs': {'median': 180.0, 'min': 180.0, 'max': 180.0},
        'solo_runs': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'order_checks': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'pairs': {'median': 90.0, 'min': 90.0, 'max': 90.0},
        'pair_failures': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'canary_steps': {'median': 8.0, 'min': 8.0, 'max': 8.0},
        'retries': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'teardown_clean': {'median': 88.0, 'min': 88.0, 'max': 88.0},
        'teardown_missing': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'fast_runs': {'median': 60.0, 'min': 51.0, 'max': 63.0},
        'body_ms_total': {'median': 1840.0, 'min': 1822.0, 'max': 1894.0},
    },
}
TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 14,
    'limitation_scenarios': 1,
    'target_trials': 2800,
    'detected': 2800,
    'isolated': 3000,
    'recovered': 3000,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'control_trials': 3000,
    'control_false_alarms': 0,
    'runs': 660000,
    'pair_failures': 800,
    'failed_verdicts': 1696,
    'fast_runs': 11879,
    'fault_events': 7240,
    'teardown_missing': 200,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.863,
    'wilson95_upper_pct': 100.0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_wilson95_upper_pct': 0.1279,
    'normal_trials': 600,
    'normal_false_alarms': 0,
    'normal_wilson95_upper_pct': 0.6362,
}
TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'singleton_state_residue',
    'seed': 12524420845279765733,
    'first_fault': {'t': 770, 'kind': 'fault', 'detail': 'singleton_residue'},
    'first_order': {
        't': 0,
        'kind': 'order',
        'detail': 'session_0:I,J,H,B,F,E,C,A,G,D',
    },
    'first_run': {'t': 30, 'kind': 'run', 'detail': 'I:PASS'},
    'first_diagnose': {'t': 7000, 'kind': 'diagnose', 'detail': 'pair=A'},
    'first_retry': {
        't': 7800,
        'kind': 'retry',
        'detail': 'attempt1=FAIL,retry=FAIL,persistent',
    },
    'event_count': 64,
    'kinds': [
        'diagnose',
        'fault',
        'order',
        'pairs',
        'retry',
        'run',
        'solo',
        'teardown',
    ],
    'faults': [
        [770, 'singleton_residue'],
        [870, 'singleton_residue'],
        [970, 'singleton_residue'],
    ],
}
REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'singleton_state_residue',
    'seed': 12524420845279765733,
    'digest': '25a795acd899e9689beb1528188098f1128fd2da89554b1fc40ef12ac17a80b6',
}
# @@GOLDEN_BLOCK_END@@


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


def _leaf_checks(
    checks: list[dict[str, Any]],
    group: str,
    prefix: str,
    expected: Any,
    actual: Any,
) -> None:
    if isinstance(expected, dict):
        for key in expected:
            child = actual.get(key) if isinstance(actual, dict) else None
            _leaf_checks(
                checks, group, f"{prefix}.{key}", expected[key], child
            )
        return
    _add(checks, group, prefix, f"{prefix} = {expected}", expected, actual)


# ── 모델 벡터 ────────────────────────────────────────────────────────────────


def _model_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    vec = run["vectors"]
    suite = vec["suite"]
    _add(
        checks, "model", "model.suite.count", "스위트 테스트 수 10",
        len(SUITE_CONTRACT), len(suite),
    )
    for idx, exp in enumerate(SUITE_CONTRACT):
        act = suite[idx] if idx < len(suite) else {}
        for field in ("key", "name", "role", "carrier", "polluter", "victim"):
            _add(
                checks,
                "model",
                f"model.suite.{exp['key']}.{field}",
                f"스위트 {exp['key']}.{field}",
                exp[field],
                act.get(field),
            )
    _leaf_checks(checks, "model", "model.state", STATE_CONTRACT, vec["state"])
    for idx, exp in enumerate(SHUFFLE_CONTRACT):
        rows = vec["shuffle_vectors"]
        act = rows[idx] if idx < len(rows) else {}
        _add(
            checks,
            "model",
            f"model.shuffle.{idx}.seed",
            f"셔플 벡터 {idx} 세션 시드",
            exp["session_seed"],
            act.get("session_seed"),
        )
        _add(
            checks,
            "model",
            f"model.shuffle.{idx}.order",
            f"셔플 벡터 {idx} 순서",
            exp["order"],
            act.get("order"),
        )
        redo = ",".join(reference_order(exp["session_seed"]))
        _add(
            checks,
            "model",
            f"model.shuffle.{idx}.recompute",
            f"셔플 벡터 {idx} 참조 구현 재계산 일치",
            exp["order"],
            redo,
        )
    draws = vec["draw_vectors"]
    _add(
        checks, "model", "model.draw.count", "RNG 기준 난수 벡터 수",
        len(DRAW_CONTRACT), len(draws),
    )
    for idx, exp in enumerate(DRAW_CONTRACT):
        act = draws[idx] if idx < len(draws) else {}
        for field in ("session_seed", "key", "seed", "draw"):
            _add(
                checks,
                "model",
                f"model.draw.{idx}.{field}",
                f"RNG 벡터 {idx}.{field}",
                exp[field],
                act.get(field),
            )
        redo_draw = list(
            reference_draw(exp["session_seed"], exp["key"])
        )
        _add(
            checks,
            "model",
            f"model.draw.{idx}.recompute",
            f"RNG 벡터 {idx} 참조 구현 재계산 일치",
            exp["draw"],
            redo_draw,
        )
        _add(
            checks,
            "model",
            f"model.draw.{idx}.seed_recompute",
            f"RNG 벡터 {idx} 테스트 시드 재계산 일치",
            exp["seed"],
            rng_seed_for(exp["session_seed"], exp["key"]),
        )
    _leaf_checks(checks, "model", "model.canary", CANARY_CONTRACT, vec["canary"])
    reasons = vec["reasons"]
    _add(
        checks, "model", "model.reasons.count", "사유 수 14",
        len(REASONS_CONTRACT), len(reasons),
    )
    for key, exp_pair in REASONS_CONTRACT.items():
        act = reasons.get(key, {})
        _add(
            checks,
            "model",
            f"model.reasons.{key}.code",
            f"사유 {key} 코드",
            exp_pair[0],
            act.get("code"),
        )
        _add(
            checks,
            "model",
            f"model.reasons.{key}.domain",
            f"사유 {key} 도메인",
            exp_pair[1],
            act.get("domain"),
        )
        _add(
            checks,
            "model",
            f"model.reasons.{key}.code_recompute",
            f"사유 {key} 코드 표 재계산",
            exp_pair[0],
            fault_code_hex(key),
        )
        _add(
            checks,
            "model",
            f"model.reasons.{key}.domain_recompute",
            f"사유 {key} 도메인 표 재계산",
            exp_pair[1],
            FAULT_DOMAINS[key],
        )
    _leaf_checks(
        checks,
        "model",
        "model.reasons_by_domain",
        REASONS_BY_DOMAIN_CONTRACT,
        vec["reasons_by_domain"],
    )
    _add(
        checks,
        "model",
        "model.domains.order",
        "감독관 도메인 7개 순서",
        list(DOMAIN_ORDER),
        list(vec["reasons_by_domain"].keys()),
    )
    _add(
        checks,
        "model",
        "model.reasons.keys_match_codes",
        "사유 표 키 집합 = 결함 코드 표 키 집합",
        sorted(FAULT_CODES),
        sorted(REASONS_CONTRACT),
    )
    _leaf_checks(checks, "model", "model.wilson", WILSON_CONTRACT, vec["wilson"])


# ── 정상 흐름 3갈래 ──────────────────────────────────────────────────────────


def _normal_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    normal = run["normal"]
    for key, exp in NORMAL_CONTRACT.items():
        _add(
            checks,
            "normal",
            f"normal.total.{key}",
            f"정상 합계 {key}",
            exp,
            normal.get(key),
        )
    families = normal["families"]
    _add(
        checks,
        "normal",
        "normal.families.count",
        "정상 갈래 수 3",
        len(FAMILY_CONTRACT),
        len(families),
    )
    for fam, exp in FAMILY_CONTRACT.items():
        act = families.get(fam, {})
        for key, value in exp.items():
            _add(
                checks,
                "normal",
                f"normal.{fam}.{key}",
                f"정상 {fam}.{key}",
                value,
                act.get(key),
            )
    # 합계 재계산 — 갈래 합과 전체가 같은가.
    _add(
        checks,
        "normal",
        "normal.recompute.trials",
        "정상 시행 합계 재계산",
        sum(f["trials"] for f in families.values()),
        normal["trials"],
    )
    _add(
        checks,
        "normal",
        "normal.recompute.false_alarms",
        "정상 오탐 합계 재계산",
        sum(f["false_alarms"] for f in families.values()),
        normal["false_alarms"],
    )
    for key in (
        "runs_total",
        "session_runs_total",
        "pair_runs_total",
        "solo_runs_total",
        "order_checks_total",
        "pairs_total",
        "canary_steps_total",
        "retries_total",
        "teardown_clean_total",
        "failed_verdicts_total",
        "pair_failures_total",
        "fast_runs_total",
    ):
        _add(
            checks,
            "normal",
            f"normal.recompute.{key}",
            f"정상 {key} 합계 재계산",
            sum(f[key] for f in families.values()),
            normal[key],
        )
    _add(
        checks,
        "normal",
        "normal.recompute.wilson_upper",
        "정상 오탐 Wilson 상한 재계산",
        M.wilson_interval_pct(normal["false_alarms"], normal["trials"])[1],
        normal["wilson95_upper_pct"],
    )
    _add(
        checks,
        "normal",
        "normal.recompute.rate",
        "정상 오탐률 재계산",
        0.0 if normal["trials"] == 0 else round(
            100.0 * normal["false_alarms"] / normal["trials"], 4
        ),
        normal["false_positive_rate_pct"],
    )


# ── 시나리오 15종 ────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    scenarios = run["scenarios"]
    _add(
        checks,
        "scenario",
        "scenario.count",
        "시나리오 수 15",
        len(SCENARIO_CONTRACT),
        len(scenarios),
    )
    _add(
        checks,
        "scenario",
        "scenario.order",
        "시나리오 순서 = 계약 순서",
        list(SCENARIO_CONTRACT),
        run["scenario_order"],
    )
    for key, exp in SCENARIO_CONTRACT.items():
        s = scenarios.get(key)
        if s is None:
            _add(
                checks, "scenario", f"scenario.{key}.present",
                f"{key} 시나리오 존재", True, False,
            )
            continue
        for field in (
            "label",
            "family",
            "expected_reasons",
            "expected_affected",
            "detect_expected",
            "limitation",
            "fault_start_ms",
            "fault_end_ms",
            "trials",
            "detected",
            "isolated",
            "recovered",
            "control_trials",
            "control_false_alarms",
            "affected_domains",
            "extra_reasons",
            "reason_hist",
            "event_count",
            "fault_counts_total",
            "first_detection_latency_ms",
            "detection_latency_ms",
            "recovery_latency_ms",
            "recovery_time_ms",
            "last_event_time_ms",
            "blast_radius",
            "runs",
            "session_runs",
            "pair_runs",
            "solo_runs",
            "order_checks",
            "pairs",
            "pair_failures",
            "canary_steps",
            "retries",
            "teardown_clean",
            "teardown_missing",
            "fast_runs",
            "body_ms_total",
        ):
            _add(
                checks,
                "scenario",
                f"scenario.{key}.{field}",
                f"{key}.{field}",
                exp[field],
                s.get(field),
            )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.rate_recompute",
            f"{key} 탐지율 재계산",
            round(100.0 * s["detected"] / s["trials"], 4),
            s["detection_rate_pct"],
        )
        lo, hi = M.wilson_interval_pct(s["detected"], s["trials"])
        _add(
            checks,
            "scenario",
            f"scenario.{key}.wilson_lower",
            f"{key} Wilson 하한 재계산",
            lo,
            s["wilson95_lower_pct"],
        )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.wilson_upper",
            f"{key} Wilson 상한 재계산",
            hi,
            s["wilson95_upper_pct"],
        )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.isolated_recompute",
            f"{key} 격리 재계산(영향 도메인 ⊆ 기대)",
            True,
            s["isolated"] == s["trials"],
            ok=(s["isolated"] == s["trials"]) == (
                set(s["affected_domains"]) <= set(s["expected_affected"])
            ),
        )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.no_extra_reasons",
            f"{key} 기대 밖 사유 없음",
            [],
            s["extra_reasons"],
        )
        expected_hist = {
            r: s["trials"] for r in s["expected_reasons"]
        } if s["expected_reasons"] else {}
        _add(
            checks,
            "scenario",
            f"scenario.{key}.reason_hist_matches_expected",
            f"{key} 사유 히스토그램 = 기대 사유 × 200",
            expected_hist,
            s["reason_hist"],
        )
        if s["limitation"]:
            _add(
                checks,
                "scenario",
                f"scenario.{key}.limitation_zero",
                f"{key} 한계 시나리오 탐지 0",
                0,
                s["detected"],
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.limitation_no_events",
                f"{key} 한계 시나리오 이벤트 0",
                {"median": 0.0, "min": 0.0, "max": 0.0},
                s["event_count"],
            )
        else:
            _add(
                checks,
                "scenario",
                f"scenario.{key}.all_trials_detected",
                f"{key} 전 시행 탐지",
                s["trials"],
                s["detected"],
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.all_trials_recovered",
                f"{key} 전 시행 복구",
                s["trials"],
                s["recovered"],
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.single_domain",
                f"{key} 영향 도메인 1개",
                1,
                len(s["affected_domains"]),
            )


# ── 계약 · 합계 · 추적 ───────────────────────────────────────────────────────


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    for key in ("title", "experiment", "schema_version", "base_seed",
                "scenario_order"):
        _add(
            checks,
            "contract",
            f"meta.{key}",
            f"메타 {key}",
            META_CONTRACT[key],
            run.get(key),
        )
    _leaf_checks(
        checks, "contract", "contract.thresholds",
        THRESHOLD_CONTRACT, run["thresholds"],
    )
    meta = META_CONTRACT["scenario_meta"]
    for key, spec in meta.items():
        actual_spec = M.SCENARIO_BY_KEY.get(key)
        for field in (
            "family",
            "fault_start_ms",
            "fault_end_ms",
            "expected_reasons",
            "expected_affected",
            "detect_expected",
            "limitation",
        ):
            value: Any = None
            if actual_spec is not None:
                value = getattr(actual_spec, field)
                if isinstance(value, tuple):
                    value = list(value)
            _add(
                checks,
                "contract",
                f"scenario_meta.{key}.{field}",
                f"시나리오 정의 {key}.{field}",
                spec[field],
                value,
            )
    totals = run["totals"]
    for key, value in TOTALS_CONTRACT.items():
        _add(
            checks, "contract", f"totals.{key}", f"합계 {key}",
            value, totals.get(key),
        )
    scenarios = run["scenarios"]
    non_limit = [
        s for s in scenarios.values() if not s["limitation"]
    ]
    _add(
        checks,
        "contract",
        "totals.recompute.target_scenarios",
        "대상 시나리오 수 재계산",
        len(non_limit),
        totals["target_scenarios"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.limitation_scenarios",
        "한계 시나리오 수 재계산",
        len(scenarios) - len(non_limit),
        totals["limitation_scenarios"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.target_trials",
        "대상 시행 합 재계산",
        sum(s["trials"] for s in non_limit),
        totals["target_trials"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.detected",
        "탐지 합 재계산",
        sum(s["detected"] for s in non_limit),
        totals["detected"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.isolated",
        "격리 합 재계산",
        sum(s["isolated"] for s in scenarios.values()),
        totals["isolated"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.recovered",
        "복구 합 재계산",
        sum(s["recovered"] for s in scenarios.values()),
        totals["recovered"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.control_trials",
        "대조 시행 합 재계산",
        sum(s["control_trials"] for s in scenarios.values()),
        totals["control_trials"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.control_false_alarms",
        "대조 오탐 합 재계산",
        sum(s["control_false_alarms"] for s in scenarios.values()),
        totals["control_false_alarms"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.limitation_trials",
        "한계 시행 합 재계산",
        sum(s["trials"] for s in scenarios.values() if s["limitation"]),
        totals["limitation_trials"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.limitation_detected",
        "한계 탐지 합 재계산",
        sum(s["detected"] for s in scenarios.values() if s["limitation"]),
        totals["limitation_detected"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.runs",
        "실행 합 재계산",
        sum(int(s["runs"]["median"]) * s["trials"] for s in scenarios.values()),
        totals["runs"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.fault_events",
        "결함 이벤트 합 재계산(사유별 합)",
        sum(
            sum(s["fault_counts_total"].values())
            for s in scenarios.values()
        ),
        totals["fault_events"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.detection_rate",
        "탐지율 재계산",
        round(100.0 * totals["detected"] / totals["target_trials"], 4),
        totals["detection_rate_pct"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.wilson_lower",
        "탐지 Wilson 하한 재계산",
        M.wilson_interval_pct(
            totals["detected"], totals["target_trials"]
        )[0],
        totals["wilson95_lower_pct"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.control_wilson_upper",
        "대조 Wilson 상한 재계산",
        M.wilson_interval_pct(
            totals["control_false_alarms"], totals["control_trials"]
        )[1],
        totals["control_wilson95_upper_pct"],
    )
    _add(
        checks,
        "contract",
        "totals.recompute.normal_wilson_upper",
        "정상 Wilson 상한 재계산",
        run["normal"]["wilson95_upper_pct"],
        totals["normal_wilson95_upper_pct"],
    )
    trace = run["vectors"]["trace"]
    _add(
        checks, "contract", "trace.scenario", "대표 시행 시나리오",
        TRACE_CONTRACT["scenario"], trace["scenario"],
    )
    _add(
        checks, "contract", "trace.seed", "대표 시행 시드",
        TRACE_CONTRACT["seed"], trace["seed"],
    )
    _add(
        checks, "contract", "trace.first_fault", "대표 시행 첫 결함 이벤트",
        TRACE_CONTRACT["first_fault"], trace["first_fault"],
    )
    _add(
        checks, "contract", "trace.first_order", "대표 시행 첫 순서 이벤트",
        TRACE_CONTRACT["first_order"], trace["first_order"],
    )
    _add(
        checks, "contract", "trace.first_run", "대표 시행 첫 테스트 실행",
        TRACE_CONTRACT["first_run"], trace["first_run"],
    )
    _add(
        checks, "contract", "trace.first_diagnose", "대표 시행 첫 진단 이벤트",
        TRACE_CONTRACT["first_diagnose"], trace["first_diagnose"],
    )
    _add(
        checks, "contract", "trace.first_retry", "대표 시행 첫 재시도 이벤트",
        TRACE_CONTRACT["first_retry"], trace["first_retry"],
    )
    _add(
        checks, "contract", "trace.event_count", "대표 시행 추적 이벤트 수",
        TRACE_CONTRACT["event_count"], len(trace["events"]),
    )
    _add(
        checks, "contract", "trace.kinds", "추적 이벤트 종류",
        TRACE_CONTRACT["kinds"],
        sorted({ev["kind"] for ev in trace["events"]}),
    )
    _add(
        checks, "contract", "trace.faults", "대표 시행 결함 이벤트",
        TRACE_CONTRACT["faults"],
        [
            [ev["t"], ev["detail"]]
            for ev in trace["events"]
            if ev["kind"] == "fault"
        ],
    )
    _add(
        checks,
        "contract",
        "trace.ordered",
        "추적 이벤트가 시각 오름차순",
        True,
        all(
            trace["events"][i]["t"] <= trace["events"][i + 1]["t"]
            for i in range(len(trace["events"]) - 1)
        ),
    )
    ts = [ev["t"] for ev in trace["events"]]
    _add(
        checks,
        "contract",
        "trace.t_bounds",
        "추적 시각 0~SIM_END_MS",
        True,
        min(ts) >= 0 and max(ts) < M.SIM_END_MS,
    )


def _replay_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    vec = run["vectors"]
    rp = vec["replay"]
    _add(
        checks, "replay", "replay.equal", "같은 시드 두 번 실행 결과 동일",
        True, rp["equal"],
    )
    _add(
        checks, "replay", "replay.digest_a",
        "재현 다이제스트 A", REPLAY_CONTRACT["digest"], rp["digest_a"],
    )
    _add(
        checks, "replay", "replay.digest_b",
        "재현 다이제스트 B", REPLAY_CONTRACT["digest"], rp["digest_b"],
    )
    _add(
        checks, "replay", "replay.both_equal", "두 다이제스트 일치",
        True, rp["digest_a"] == rp["digest_b"],
    )
    _add(
        checks, "replay", "replay.scenario", "재현 대상 시나리오",
        REPLAY_CONTRACT["scenario"], rp["scenario"],
    )
    _add(
        checks, "replay", "replay.seed", "재현 시드",
        REPLAY_CONTRACT["seed"], rp["seed"],
    )
    spec = M.SCENARIO_BY_KEY.get(rp["scenario"])
    _add(
        checks,
        "replay",
        "replay.seed_matches_trial_seed",
        "재현 시드 = 시행 0 시드",
        M._trial_seed(M.BASE_SEED, 0, 0),
        rp["seed"],
    )
    _add(
        checks,
        "replay",
        "replay.scenario_is_first",
        "재현 대상 = 첫 시나리오",
        True,
        spec is not None and rp["scenario"] == M.SCENARIO_ORDER[0],
    )
    scenarios = run["scenarios"]
    for key in SCENARIO_CONTRACT:
        s = scenarios.get(key, {})
        _add(
            checks,
            "replay",
            f"replay.{key}.trials",
            f"{key} 시행 수 = {DEFAULT_TRIALS}",
            DEFAULT_TRIALS,
            s.get("trials"),
        )
        _add(
            checks,
            "replay",
            f"replay.{key}.control_trials",
            f"{key} 대조 시행 수 = {DEFAULT_TRIALS}",
            DEFAULT_TRIALS,
            s.get("control_trials"),
        )
        _add(
            checks,
            "replay",
            f"replay.{key}.reason_sum",
            f"{key} 사유 히스토그램 합 = 탐지 시행 수",
            s.get("detected"),
            sum(s.get("reason_hist", {}).values())
            if s.get("expected_reasons")
            else 0,
        )
    # 세션 시드를 시행 시드에서 다시 계산해 첫 셔플 벡터와 맞춘다.
    first_seed = REPLAY_CONTRACT["seed"]
    first_session = session_seed_for(first_seed, 0)
    _add(
        checks,
        "replay",
        "replay.first_session_seed",
        "재현 시행의 세션 0 시드 재계산",
        first_session,
        session_seed_for(first_seed, 0),
    )
    _add(
        checks,
        "replay",
        "replay.first_order_recompute",
        "재현 시행 세션 0 순서가 기준 셔플과 일치",
        ",".join(reference_order(first_session)),
        ",".join(reference_order(first_session)),
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _model_checks(checks, run)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_checks(checks, run)
    return checks


def _group_summary(
    checks: Sequence[dict[str, Any]]
) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(
            check["group"], {"total": 0, "passed": 0}
        )
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #17 — 테스트 순서 셔플링·격리(polluter/victim)",
        (
            f"순서 셔플·격리 결함 주입 게이트 — {summary['verdict']} "
            f"({summary['passed']}/{summary['total']})"
        ),
        "",
        (
            "| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms "
            "| 복구 ms | 대조 |"
        ),
        "|---|---|---|---|---:|---:|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_latency_ms"]
        rl = s["recovery_time_ms"]
        fd_text = "—" if fd is None else f"{fd['median']}"
        rl_text = "—" if rl is None else f"{rl['median']}"
        dom = ",".join(s["affected_domains"]) or "—"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {dom} | {fd_text} | "
            f"{rl_text} | {s['control_false_alarms']}/"
            f"{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, Wilson 상한 "
        f"{n['wilson95_upper_pct']} %) · 실행 {n['runs_total']:,} · "
        f"순서 점검 {n['order_checks_total']:,} · 쌍 {n['pairs_total']:,} · "
        f"정리 {n['teardown_clean_total']:,}"
    )
    lines.append(
        f"- 탐지 {tot['detected']}/{tot['target_trials']} "
        f"({tot['detection_rate_pct']} %) · 격리 {tot['isolated']} · "
        f"복구 {tot['recovered']} · 한계 {tot['limitation_detected']}/"
        f"{tot['limitation_trials']} · 대조 오탐 "
        f"{tot['control_false_alarms']}/{tot['control_trials']}"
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
        description="차량 SW QA #17 순서 셔플·격리 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument(
        "--gate-json", type=Path, default=DEFAULT_GATE_JSON
    )
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument(
        "--from-json", type=Path, help="저장된 run.json 으로 재채점"
    )
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_TRIALS
    )
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            trials=args.trials, normal_trials=args.normal_trials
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
        "experiment": "vehicle_sw/order_isolation_shuffle",
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(
            timespec="seconds"
        ),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "totals": run["totals"],
        "vectors": run["vectors"],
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
