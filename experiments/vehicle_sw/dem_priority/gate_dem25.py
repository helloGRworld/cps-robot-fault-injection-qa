"""차량 SW QA #25 — DEM 이벤트 메모리 우선순위·포화 퇴출 게이트.

run.json(또는 --from-json)을 채점한다. 다섯 그룹(모델·벡터, 정상 3갈래,
시나리오 15종, 골든 계약, 재현)이고 하나라도 어긋나면 종료 코드 1이다.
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

from experiments.vehicle_sw.dem_priority import dem_model as MD
from experiments.vehicle_sw.dem_priority import dem_sim as M
from experiments.vehicle_sw.dem_priority.dem_model import (
    AGING_LIMIT,
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CONFIRM_MIN_CYCLES,
    CRITICAL_EVENTS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    EVENT_COUNT,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    HIGH_EVENTS,
    LIMITATION_KEY,
    LOW_EVENTS,
    MEDIUM_EVENTS,
    MEMORY_CAPACITY,
    OP_AGE,
    OP_CYCLE,
    OP_FAIL,
    OP_IDLE,
    OP_OK,
    PRIORITY_SCALE,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    ST_CDTC,
    ST_PDTC,
    ST_TF,
    ST_TFSLC,
    ST_TFTOC,
    STEP_MS,
    UNCLASSIFIED_REASON,
    ControlMonitor,
    DemMemory,
    SplitMix64,
    classify_mismatch,
    dtc_hex,
    event_dtc,
    event_priority,
    format_view,
    pick_pool_event,
    pool_offset,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-dem25/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-dem25/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-dem25/gate-run.txt")

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #25: DEM 이벤트 메모리 우선순위·포화 퇴출 결함 주입',
    'experiment': 'vehicle_sw/dem_priority',
    'schema_version': 1,
    'base_seed': 20261248,
    'scenario_order': [
        'no_displacement_on_full',
        'displace_higher_priority',
        'displace_when_lower_priority',
        'displace_confirmed_allowed',
        'displace_pending_allowed',
        'tie_ignores_occurrence',
        'duplicate_entry_created',
        'occurrence_not_incremented',
        'aging_ages_pending',
        'confirmed_never_ages',
        'clear_keeps_confirmed',
        'pending_not_set',
        'confirmed_too_early',
        'capacity_over_accepts',
        'displacement_wear_unobservable',
    ],
    'scenario_meta': {
        'no_displacement_on_full': {
            'label': '정원 포화 시 퇴출 누락',
            'domain': 'PRIO',
            'family': 'prio',
            'switch': 'no_displacement_on_full',
            'fault_start_ms': 1400,
            'fault_end_ms': 1800,
            'expected_reasons': ['no_displacement_on_full'],
            'expected_domains': ['PRIO'],
            'limitation': False,
        },
        'displace_higher_priority': {
            'label': '퇴출 대상을 최고 우선순위로 선택',
            'domain': 'PRIO',
            'family': 'prio',
            'switch': 'displace_higher_priority',
            'fault_start_ms': 3300,
            'fault_end_ms': 3700,
            'expected_reasons': ['displace_higher_priority'],
            'expected_domains': ['PRIO'],
            'limitation': False,
        },
        'displace_when_lower_priority': {
            'label': '더 낮은 우선순위가 정원을 밀어냄',
            'domain': 'PRIO',
            'family': 'prio',
            'switch': 'displace_when_lower_priority',
            'fault_start_ms': 5200,
            'fault_end_ms': 5600,
            'expected_reasons': ['displace_when_lower_priority'],
            'expected_domains': ['PRIO'],
            'limitation': False,
        },
        'displace_confirmed_allowed': {
            'label': '확인(Confirmed) DTC 보호 무시',
            'domain': 'PROTECT',
            'family': 'protect',
            'switch': 'displace_confirmed_allowed',
            'fault_start_ms': 7600,
            'fault_end_ms': 8000,
            'expected_reasons': ['displace_confirmed_allowed'],
            'expected_domains': ['PROTECT'],
            'limitation': False,
        },
        'displace_pending_allowed': {
            'label': '보류(Pending) DTC 보호 무시',
            'domain': 'PROTECT',
            'family': 'protect',
            'switch': 'displace_pending_allowed',
            'fault_start_ms': 9500,
            'fault_end_ms': 9900,
            'expected_reasons': ['displace_pending_allowed'],
            'expected_domains': ['PROTECT'],
            'limitation': False,
        },
        'tie_ignores_occurrence': {
            'label': '동일 우선순위 퇴출에서 발생 횟수 무시',
            'domain': 'TIE',
            'family': 'tie',
            'switch': 'tie_ignores_occurrence',
            'fault_start_ms': 12400,
            'fault_end_ms': 12800,
            'expected_reasons': ['tie_ignores_occurrence'],
            'expected_domains': ['TIE'],
            'limitation': False,
        },
        'duplicate_entry_created': {
            'label': '재실패 시 중복 슬롯 생성',
            'domain': 'DUP',
            'family': 'dup',
            'switch': 'duplicate_entry_created',
            'fault_start_ms': 13500,
            'fault_end_ms': 13900,
            'expected_reasons': ['duplicate_entry_created'],
            'expected_domains': ['DUP'],
            'limitation': False,
        },
        'occurrence_not_incremented': {
            'label': '발생 횟수 증가 누락',
            'domain': 'COUNT',
            'family': 'count',
            'switch': 'occurrence_not_incremented',
            'fault_start_ms': 14400,
            'fault_end_ms': 14800,
            'expected_reasons': ['occurrence_not_incremented'],
            'expected_domains': ['COUNT'],
            'limitation': False,
        },
        'aging_ages_pending': {
            'label': '보류 항목에 에이징 적용',
            'domain': 'AGING',
            'family': 'aging',
            'switch': 'aging_ages_pending',
            'fault_start_ms': 15600,
            'fault_end_ms': 16200,
            'expected_reasons': ['aging_ages_pending'],
            'expected_domains': ['AGING'],
            'limitation': False,
        },
        'confirmed_never_ages': {
            'label': '확인 항목이 에이징되지 않음',
            'domain': 'AGING',
            'family': 'aging',
            'switch': 'confirmed_never_ages',
            'fault_start_ms': 17000,
            'fault_end_ms': 17700,
            'expected_reasons': ['confirmed_never_ages'],
            'expected_domains': ['AGING'],
            'limitation': False,
        },
        'clear_keeps_confirmed': {
            'label': 'ClearDTC 뒤 확인 항목 잔존',
            'domain': 'CLEAR',
            'family': 'clear',
            'switch': 'clear_keeps_confirmed',
            'fault_start_ms': 18900,
            'fault_end_ms': 19300,
            'expected_reasons': ['clear_keeps_confirmed'],
            'expected_domains': ['CLEAR'],
            'limitation': False,
        },
        'pending_not_set': {
            'label': '실패 시 보류(Pending) 비트 미설정',
            'domain': 'STATUS',
            'family': 'status',
            'switch': 'pending_not_set',
            'fault_start_ms': 19400,
            'fault_end_ms': 19800,
            'expected_reasons': ['pending_not_set'],
            'expected_domains': ['STATUS'],
            'limitation': False,
        },
        'confirmed_too_early': {
            'label': '첫 실패에 확인(Confirmed) 조기 설정',
            'domain': 'STATUS',
            'family': 'status',
            'switch': 'confirmed_too_early',
            'fault_start_ms': 19900,
            'fault_end_ms': 20300,
            'expected_reasons': ['confirmed_too_early'],
            'expected_domains': ['STATUS'],
            'limitation': False,
        },
        'capacity_over_accepts': {
            'label': '정원 12칸 초과 수용',
            'domain': 'CAP',
            'family': 'cap',
            'switch': 'capacity_over_accepts',
            'fault_start_ms': 21800,
            'fault_end_ms': 22200,
            'expected_reasons': ['capacity_over_accepts'],
            'expected_domains': ['CAP'],
            'limitation': False,
        },
        'displacement_wear_unobservable': {
            'label': '퇴출·저장 NVM 쓰기 마모 관측 불가(한계)',
            'domain': 'PRIO',
            'family': 'prio',
            'switch': 'displacement_wear_unobservable',
            'fault_start_ms': 0,
            'fault_end_ms': 24600,
            'expected_reasons': ['displacement_wear_unobservable'],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'memory_capacity': 12,
    'aging_limit': 4,
    'confirm_min_cycles': 2,
    'anomaly_latch_ms': 300,
    'step_ms': 100,
    'target_scenarios': 14,
    'limitation_scenarios': 1,
    'normal_families': 3,
    'trials_per_scenario': 200,
    'detection_floor_pct': 100.0,
    'false_alarm_ceiling_pct': 0.0,
}

POLICY_CONTRACT: dict[str, Any] = {
    'module_number': 25,
    'title': '차량 SW QA #25: DEM 이벤트 메모리 우선순위·포화 퇴출 결함 주입',
    'experiment': 'vehicle_sw/dem_priority',
    'schema_version': 1,
    'memory_capacity': 12,
    'aging_limit': 4,
    'confirm_min_cycles': 2,
    'step_ms': 100,
    'anomaly_latch_ms': 300,
    'event_count': 48,
    'priorities': {'CRITICAL': 1, 'HIGH': 5, 'MEDIUM': 20, 'LOW': 50},
    'pool_sizes': {'CRIT': 6, 'HIGH': 10, 'MED': 12, 'LOW': 20},
    'status_bits': {'TF': 1, 'TFTOC': 2, 'PDTC': 4, 'CDTC': 8, 'TFSLC': 32},
    'domain_order': [
        'PRIO',
        'PROTECT',
        'TIE',
        'DUP',
        'COUNT',
        'AGING',
        'CLEAR',
        'STATUS',
        'CAP',
    ],
    'op_kinds': ['FAIL', 'OK', 'CYCLE', 'AGE', 'CLEAR', 'IDLE'],
    'fault_switches': 15,
    'scenario_order': [
        'no_displacement_on_full',
        'displace_higher_priority',
        'displace_when_lower_priority',
        'displace_confirmed_allowed',
        'displace_pending_allowed',
        'tie_ignores_occurrence',
        'duplicate_entry_created',
        'occurrence_not_incremented',
        'aging_ages_pending',
        'confirmed_never_ages',
        'clear_keeps_confirmed',
        'pending_not_set',
        'confirmed_too_early',
        'capacity_over_accepts',
        'displacement_wear_unobservable',
    ],
    'schedule': {
        'end_ms': 24600,
        'steps': 246,
        'phases': 15,
        'idle_steps': 45,
        'op_steps': 201,
    },
}

SEED_CONTRACT: dict[str, str] = {
    'base_seed': '20261248',
    'seed_for_0': '295E9A9246CEE269',
    'seed_for_1': 'AFA149F96133B8E9',
    'low_offset': '14',
    'med_offset': '2',
    'high_offset': '4',
    'crit_offset': '2',
    'low_pick_0': '40',
    'low_pick_1': '41',
    'low_pick_12': '32',
    'med_pick_0': '20',
    'high_pick_0': '8',
    'crit_pick_0': '4',
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {'name': 'empty_view', 'detail': '(empty)'},
    {'name': 'fail_low_28', 'detail': '28:27:1:4'},
    {'name': 'pass_clears_tf', 'detail': '28:26:1:4'},
    {'name': 'cycle_1_clears_tftoc', 'detail': '28:24:1:4'},
    {'name': 'cycle_2_clears_pending', 'detail': '28:20:1:4'},
    {'name': 'second_cycle_fail_confirms', 'detail': '28:2F:2:4'},
    {'name': 'pass_after_confirm', 'detail': '28:2E:2:4'},
    {'name': 'cycle_after_confirm', 'detail': '28:2C:2:4'},
    {'name': 'cycle_2_after_confirm', 'detail': '28:28:2:4'},
    {'name': 'age_decrements', 'detail': '28:28:2:3'},
    {'name': 'age_three_more_removes', 'detail': '(empty)'},
    {'name': 'aging_down_to_1', 'detail': '28:20:1:1'},
    {'name': 'pending_blocks_aging', 'detail': '28:2E:2:1'},
    {'name': 'fault_aging_ages_pending', 'detail': '(empty)'},
    {'name': 'fault_confirmed_never_ages', 'detail': '28:28:2:4'},
    {
        'name': 'displace_oldest_lowest_priority',
        'detail': (
            '6:27:1:4 29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 33:21:1:4 34:21:1:4 3'
            '5:21:1:4 36:21:1:4 37:21:1:4 38:21:1:4 39:21:1:4'
        ),
    },
    {
        'name': 'fault_no_displacement_on_full',
        'detail': (
            '28:21:1:4 29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 33:21:1:4 34:21:1:4 '
            '35:21:1:4 36:21:1:4 37:21:1:4 38:21:1:4 39:21:1:4'
        ),
    },
    {
        'name': 'displace_mixed_priority',
        'detail': (
            '0:21:1:4 6:21:1:4 7:27:1:4 16:21:1:4 17:21:1:4 29:21:1:4 30:21:1:4 31:'
            '21:1:4 32:21:1:4 33:21:1:4 34:21:1:4 35:21:1:4'
        ),
    },
    {
        'name': 'fault_displace_higher_priority',
        'detail': (
            '6:21:1:4 7:27:1:4 16:21:1:4 17:21:1:4 28:21:1:4 29:21:1:4 30:21:1:4 31'
            ':21:1:4 32:21:1:4 33:21:1:4 34:21:1:4 35:21:1:4'
        ),
    },
    {
        'name': 'lower_priority_rejected',
        'detail': (
            '16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 22:21:1:4 '
            '23:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4 27:21:1:4'
        ),
    },
    {
        'name': 'fault_displace_when_lower_priority',
        'detail': (
            '17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 22:21:1:4 23:21:1:4 '
            '24:21:1:4 25:21:1:4 26:21:1:4 27:21:1:4 28:27:1:4'
        ),
    },
    {
        'name': 'confirmed_protected',
        'detail': (
            '6:27:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 22:21:1:4 2'
            '3:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4 28:28:2:4'
        ),
    },
    {
        'name': 'fault_displace_confirmed_allowed',
        'detail': (
            '6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 2'
            '2:21:1:4 23:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4'
        ),
    },
    {
        'name': 'pending_protected',
        'detail': (
            '6:27:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 22:21:1:4 2'
            '3:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4 28:27:1:4'
        ),
    },
    {
        'name': 'fault_displace_pending_allowed',
        'detail': (
            '6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 2'
            '2:21:1:4 23:21:1:4 24:21:1:4 25:21:1:4 26:21:1:4'
        ),
    },
    {
        'name': 'tie_lowest_occurrence_evicted',
        'detail': (
            '6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 2'
            '2:21:1:4 23:21:1:4 24:21:1:4 25:21:1:4 29:20:3:4'
        ),
    },
    {
        'name': 'fault_tie_ignores_occurrence',
        'detail': (
            '6:27:1:4 16:21:1:4 17:21:1:4 18:21:1:4 19:21:1:4 20:21:1:4 21:21:1:4 2'
            '2:21:1:4 23:21:1:4 24:21:1:4 25:21:1:4 30:20:1:4'
        ),
    },
    {'name': 'refail_updates_in_place', 'detail': '28:2F:2:4 29:27:1:4 30:27:1:4'},
    {
        'name': 'fault_duplicate_entry_created',
        'detail': '28:20:1:4 28:27:1:4 29:27:1:4 30:27:1:4',
    },
    {'name': 'fault_occurrence_not_incremented', 'detail': '28:2F:1:4'},
    {'name': 'clear_removes_all', 'detail': '(empty)'},
    {'name': 'fault_clear_keeps_confirmed', 'detail': '28:28:2:4'},
    {'name': 'fault_pending_not_set', 'detail': '28:23:1:4'},
    {'name': 'fault_confirmed_too_early', 'detail': '28:2F:1:4'},
    {
        'name': 'fault_capacity_over_accepts',
        'detail': (
            '28:21:1:4 29:21:1:4 30:21:1:4 31:21:1:4 32:21:1:4 33:21:1:4 34:21:1:4 '
            '35:21:1:4 36:21:1:4 37:21:1:4 38:21:1:4 39:21:1:4 40:27:1:4'
        ),
    },
    {
        'name': 'limitation_wear_view_equal',
        'detail': (
            'view=6:27:1:4 7:27:1:4 30:21:1:4 31:21:1:4 32:21:1:4 33:21:1:4 34:21:1'
            ':4 35:21:1:4 36:21:1:4 37:21:1:4 38:21:1:4 39:21:1:4 wear=16'
        ),
    },
    {'name': 'dtc_low_28', 'detail': 'C1 00 1C'},
    {'name': 'dtc_high_6', 'detail': 'C1 00 06'},
    {'name': 'priority_low_28', 'detail': '50'},
    {'name': 'priority_high_6', 'detail': '5'},
]

WILSON_CONTRACT: dict[str, list[float]] = {
    '0/600': [0.0, 0.6362],
    '0/200': [0.0, 1.8845],
    '200/200': [98.1155, 100.0],
    '180/200': [85.0594, 93.433],
    '0/3000': [0.0, 0.1279],
    '0/2800': [0.0, 0.137],
    '2800/2800': [99.863, 100.0],
    '0/3800': [0.0, 0.101],
}

NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'ops_total': 65200,
    'op_counts_total': {
        'AGE': 3200,
        'CLEAR': 5400,
        'CYCLE': 12000,
        'FAIL': 40200,
        'IDLE': 15000,
        'OK': 4400,
    },
    'checkpoints_total': 80200,
    'stores_ref_total': 37400,
    'displacements_ref_total': 3000,
    'rejections_ref_total': 400,
    'aged_out_ref_total': 400,
    'clears_ref_total': 5400,
    'updates_ref_total': 2400,
    'event_count_total': 0,
    'families': {
        'normal_full_flow': {
            'family': 'normal_full_flow',
            'label': '전체 흐름(15구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 40200,
            'op_counts_total': {
                'AGE': 1600,
                'CLEAR': 3200,
                'CYCLE': 7400,
                'FAIL': 25200,
                'IDLE': 9000,
                'OK': 2800,
            },
            'checkpoints_total': 49200,
            'stores_ref_total': 23400,
            'displacements_ref_total': 2200,
            'rejections_ref_total': 200,
            'aged_out_ref_total': 200,
            'clears_ref_total': 3200,
            'updates_ref_total': 1600,
            'event_count_total': 0,
            'ops_per_trial': {'min': 201.0, 'median': 201.0, 'max': 201.0},
            'phases': [
                'no_displacement_on_full',
                'displace_higher_priority',
                'displace_when_lower_priority',
                'displace_confirmed_allowed',
                'displace_pending_allowed',
                'tie_ignores_occurrence',
                'duplicate_entry_created',
                'occurrence_not_incremented',
                'aging_ages_pending',
                'confirmed_never_ages',
                'clear_keeps_confirmed',
                'pending_not_set',
                'confirmed_too_early',
                'capacity_over_accepts',
                'displacement_wear_unobservable',
            ],
        },
        'normal_displace_flow': {
            'family': 'normal_displace_flow',
            'label': '정원 채움·우선순위 퇴출·보호(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 17000,
            'op_counts_total': {
                'AGE': 0,
                'CLEAR': 1000,
                'CYCLE': 2600,
                'FAIL': 13200,
                'IDLE': 3000,
                'OK': 200,
            },
            'checkpoints_total': 20000,
            'stores_ref_total': 12800,
            'displacements_ref_total': 800,
            'rejections_ref_total': 200,
            'aged_out_ref_total': 0,
            'clears_ref_total': 1000,
            'updates_ref_total': 200,
            'event_count_total': 0,
            'ops_per_trial': {'min': 85.0, 'median': 85.0, 'max': 85.0},
            'phases': [
                'no_displacement_on_full',
                'displace_higher_priority',
                'displace_when_lower_priority',
                'displace_confirmed_allowed',
                'displace_pending_allowed',
            ],
        },
        'normal_aging_flow': {
            'family': 'normal_aging_flow',
            'label': '에이징·초기화·상태 비트(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 8000,
            'op_counts_total': {
                'AGE': 1600,
                'CLEAR': 1200,
                'CYCLE': 2000,
                'FAIL': 1800,
                'IDLE': 3000,
                'OK': 1400,
            },
            'checkpoints_total': 11000,
            'stores_ref_total': 1200,
            'displacements_ref_total': 0,
            'rejections_ref_total': 0,
            'aged_out_ref_total': 200,
            'clears_ref_total': 1200,
            'updates_ref_total': 600,
            'event_count_total': 0,
            'ops_per_trial': {'min': 40.0, 'median': 40.0, 'max': 40.0},
            'phases': [
                'aging_ages_pending',
                'confirmed_never_ages',
                'clear_keeps_confirmed',
                'pending_not_set',
                'confirmed_too_early',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'no_displacement_on_full': {
        'label': '정원 포화 시 퇴출 누락',
        'domain': 'PRIO',
        'family': 'prio',
        'switch': 'no_displacement_on_full',
        'description': (
            '정원 12칸이 찬 상태에서 더 높은 우선순위 HIGH 가 와도 퇴출 없이 거부함'
        ),
        'limitation': False,
        'expected_reasons': ['no_displacement_on_full'],
        'expected_domains': ['PRIO'],
        'fault_start_ms': 1400,
        'fault_end_ms': 1800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PRIO'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'no_displacement_on_full': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 1400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 1700,
        'recovery_time_ms': {'min': 2000.0, 'median': 2000.0, 'max': 2000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 2000,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 400,
            'replaced': 2000,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23200,
        'displacements_flt': 2000,
        'rejections_flt': 400,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '4a334152f3073e78',
    },
    'displace_higher_priority': {
        'label': '퇴출 대상을 최고 우선순위로 선택',
        'domain': 'PRIO',
        'family': 'prio',
        'switch': 'displace_higher_priority',
        'description': (
            '퇴출 후보를 우선순위 최하(LOW) 대신 최고(CRITICAL)로 뽑아 핵심 이벤트'
            '를 지움'
        ),
        'limitation': False,
        'expected_reasons': ['displace_higher_priority'],
        'expected_domains': ['PRIO'],
        'fault_start_ms': 3300,
        'fault_end_ms': 3700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PRIO'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'displace_higher_priority': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 3300,
        'detection_latency_ms': 0,
        'last_event_time_ms': 3600,
        'recovery_time_ms': {'min': 3900.0, 'median': 3900.0, 'max': 3900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 3900,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '0f5310daddfeeedc',
    },
    'displace_when_lower_priority': {
        'label': '더 낮은 우선순위가 정원을 밀어냄',
        'domain': 'PRIO',
        'family': 'prio',
        'switch': 'displace_when_lower_priority',
        'description': (
            '새 이벤트 우선순위(LOW 50)가 최약 후보(MEDIUM 20)보다 낮은데도 퇴출함'
        ),
        'limitation': False,
        'expected_reasons': ['displace_when_lower_priority'],
        'expected_domains': ['PRIO'],
        'fault_start_ms': 5200,
        'fault_end_ms': 5600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PRIO'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'displace_when_lower_priority': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 5200,
        'detection_latency_ms': 0,
        'last_event_time_ms': 5500,
        'recovery_time_ms': {'min': 5800.0, 'median': 5800.0, 'max': 5800.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 5800,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'replaced': 2400,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23600,
        'displacements_flt': 2400,
        'rejections_flt': 0,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '9e81174ddb9627de',
    },
    'displace_confirmed_allowed': {
        'label': '확인(Confirmed) DTC 보호 무시',
        'domain': 'PROTECT',
        'family': 'protect',
        'switch': 'displace_confirmed_allowed',
        'description': (
            '확인된 LOW 항목을 보호하지 않고 더 높은 우선순위 이벤트로 퇴출함'
        ),
        'limitation': False,
        'expected_reasons': ['displace_confirmed_allowed'],
        'expected_domains': ['PROTECT'],
        'fault_start_ms': 7600,
        'fault_end_ms': 8000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PROTECT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'displace_confirmed_allowed': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 7600,
        'detection_latency_ms': 0,
        'last_event_time_ms': 7900,
        'recovery_time_ms': {'min': 8200.0, 'median': 8200.0, 'max': 8200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 8200,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'c4b55ccb40fa13bd',
    },
    'displace_pending_allowed': {
        'label': '보류(Pending) DTC 보호 무시',
        'domain': 'PROTECT',
        'family': 'protect',
        'switch': 'displace_pending_allowed',
        'description': (
            '보류 상태 LOW 항목을 보호하지 않고 더 높은 우선순위 이벤트로 퇴출함'
        ),
        'limitation': False,
        'expected_reasons': ['displace_pending_allowed'],
        'expected_domains': ['PROTECT'],
        'fault_start_ms': 9500,
        'fault_end_ms': 9900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PROTECT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'displace_pending_allowed': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 9500,
        'detection_latency_ms': 0,
        'last_event_time_ms': 9800,
        'recovery_time_ms': {'min': 10100.0, 'median': 10100.0, 'max': 10100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 10100,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'b6b1dc1c6f130eb9',
    },
    'tie_ignores_occurrence': {
        'label': '동일 우선순위 퇴출에서 발생 횟수 무시',
        'domain': 'TIE',
        'family': 'tie',
        'switch': 'tie_ignores_occurrence',
        'description': (
            '같은 LOW 우선순위에서 발생 횟수 1 인 항목 대신 먼저 저장된 발생 3 항목'
            '을 퇴출함'
        ),
        'limitation': False,
        'expected_reasons': ['tie_ignores_occurrence'],
        'expected_domains': ['TIE'],
        'fault_start_ms': 12400,
        'fault_end_ms': 12800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TIE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'tie_ignores_occurrence': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 12400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 12700,
        'recovery_time_ms': {'min': 13000.0, 'median': 13000.0, 'max': 13000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 13000,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '93ba46a0ae239bf3',
    },
    'duplicate_entry_created': {
        'label': '재실패 시 중복 슬롯 생성',
        'domain': 'DUP',
        'family': 'dup',
        'switch': 'duplicate_entry_created',
        'description': (
            '이미 저장된 이벤트의 재실패를 갱신 대신 새 슬롯 추가로 처리해 같은 이'
            '벤트가 두 칸을 차지함'
        ),
        'limitation': False,
        'expected_reasons': ['duplicate_entry_created'],
        'expected_domains': ['DUP'],
        'fault_start_ms': 13500,
        'fault_end_ms': 13900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['DUP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'duplicate_entry_created': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 13500,
        'detection_latency_ms': 0,
        'last_event_time_ms': 13800,
        'recovery_time_ms': {'min': 14100.0, 'median': 14100.0, 'max': 14100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 14100,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'duplicated': 200,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1400,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23600,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 200,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'e39e2509172d9961',
    },
    'occurrence_not_incremented': {
        'label': '발생 횟수 증가 누락',
        'domain': 'COUNT',
        'family': 'count',
        'switch': 'occurrence_not_incremented',
        'description': '같은 이벤트가 다시 실패해도 occurrence 가 1 에 머묾',
        'limitation': False,
        'expected_reasons': ['occurrence_not_incremented'],
        'expected_domains': ['COUNT'],
        'fault_start_ms': 14400,
        'fault_end_ms': 14800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['COUNT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'occurrence_not_incremented': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 14400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 14700,
        'recovery_time_ms': {'min': 15000.0, 'median': 15000.0, 'max': 15000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 15000,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '46114f96ee53d3a2',
    },
    'aging_ages_pending': {
        'label': '보류 항목에 에이징 적용',
        'domain': 'AGING',
        'family': 'aging',
        'switch': 'aging_ages_pending',
        'description': (
            '보류(Pending) 상태 항목의 에이징 카운터를 줄여 카운터 1 에서 삭제함'
        ),
        'limitation': False,
        'expected_reasons': ['aging_ages_pending'],
        'expected_domains': ['AGING'],
        'fault_start_ms': 15600,
        'fault_end_ms': 16200,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AGING'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'aging_ages_pending': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 15800,
        'detection_latency_ms': 200,
        'last_event_time_ms': 16100,
        'recovery_time_ms': {'min': 16400.0, 'median': 16400.0, 'max': 16400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 16400,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1200,
            'aged:1': 400,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 400,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '647e133df1ee4c9e',
    },
    'confirmed_never_ages': {
        'label': '확인 항목이 에이징되지 않음',
        'domain': 'AGING',
        'family': 'aging',
        'switch': 'confirmed_never_ages',
        'description': (
            '확인(Confirmed) 항목의 에이징 카운터가 줄지 않아 정상 회복(heal)이 되'
            '지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['confirmed_never_ages'],
        'expected_domains': ['AGING'],
        'fault_start_ms': 17000,
        'fault_end_ms': 17700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AGING'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'confirmed_never_ages': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 17000,
        'detection_latency_ms': 0,
        'last_event_time_ms': 17600,
        'recovery_time_ms': {'min': 17900.0, 'median': 17900.0, 'max': 17900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 17900,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1600,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 0,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '7112258de3247e34',
    },
    'clear_keeps_confirmed': {
        'label': 'ClearDTC 뒤 확인 항목 잔존',
        'domain': 'CLEAR',
        'family': 'clear',
        'switch': 'clear_keeps_confirmed',
        'description': 'ClearAllDTCInformation 이 확인 항목을 지우지 않고 남김',
        'limitation': False,
        'expected_reasons': ['clear_keeps_confirmed'],
        'expected_domains': ['CLEAR'],
        'fault_start_ms': 18900,
        'fault_end_ms': 19300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CLEAR'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'clear_keeps_confirmed': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 18900,
        'detection_latency_ms': 0,
        'last_event_time_ms': 19200,
        'recovery_time_ms': {'min': 19500.0, 'median': 19500.0, 'max': 19500.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 19500,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3000,
            'cleared_kept:1': 200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'd4a7dba01752d8ae',
    },
    'pending_not_set': {
        'label': '실패 시 보류(Pending) 비트 미설정',
        'domain': 'STATUS',
        'family': 'status',
        'switch': 'pending_not_set',
        'description': '첫 실패에서 pendingDTC 비트(0x04)를 세우지 않음',
        'limitation': False,
        'expected_reasons': ['pending_not_set'],
        'expected_domains': ['STATUS'],
        'fault_start_ms': 19400,
        'fault_end_ms': 19800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATUS'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'pending_not_set': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 19400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 19700,
        'recovery_time_ms': {'min': 20000.0, 'median': 20000.0, 'max': 20000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 20000,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '81d2ac1360dd9d26',
    },
    'confirmed_too_early': {
        'label': '첫 실패에 확인(Confirmed) 조기 설정',
        'domain': 'STATUS',
        'family': 'status',
        'switch': 'confirmed_too_early',
        'description': (
            '확인 임계 2개 운영 사이클 전인 첫 실패에서 confirmedDTC 비트(0x08)를 '
            '세움'
        ),
        'limitation': False,
        'expected_reasons': ['confirmed_too_early'],
        'expected_domains': ['STATUS'],
        'fault_start_ms': 19900,
        'fault_end_ms': 20300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATUS'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'confirmed_too_early': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 19900,
        'detection_latency_ms': 0,
        'last_event_time_ms': 20200,
        'recovery_time_ms': {'min': 20500.0, 'median': 20500.0, 'max': 20500.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 20500,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'a28310f6f8750599',
    },
    'capacity_over_accepts': {
        'label': '정원 12칸 초과 수용',
        'domain': 'CAP',
        'family': 'cap',
        'switch': 'capacity_over_accepts',
        'description': '정원 검사 오프바이원으로 13번째 슬롯을 퇴출 없이 저장함',
        'limitation': False,
        'expected_reasons': ['capacity_over_accepts'],
        'expected_domains': ['CAP'],
        'fault_start_ms': 21800,
        'fault_end_ms': 22200,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CAP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'capacity_over_accepts': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 21800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 22100,
        'recovery_time_ms': {'min': 22400.0, 'median': 22400.0, 'max': 22400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 22400,
        'recovery_latency_median_ms': 300,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2000,
            'stored': 21400,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2000,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 0,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': 'c34800c1aa8137b2',
    },
    'displacement_wear_unobservable': {
        'label': '퇴출·저장 NVM 쓰기 마모 관측 불가(한계)',
        'domain': 'PRIO',
        'family': 'prio',
        'switch': 'displacement_wear_unobservable',
        'description': (
            '저장·퇴출마다 NVM 쓰기 표본을 세지만 관측 상태는 기준과 같음'
        ),
        'limitation': True,
        'expected_reasons': ['displacement_wear_unobservable'],
        'expected_domains': [],
        'fault_start_ms': 0,
        'fault_end_ms': 24600,
        'trials': 200,
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': [],
        'blast_radius': 0,
        'extra_reasons': [],
        'fault_counts_total': {},
        'event_count_total': 0,
        'event_count_per_trial': {'min': 0.0, 'median': 0.0, 'max': 0.0},
        'first_detection_time_ms': None,
        'detection_latency_ms': None,
        'last_event_time_ms': None,
        'recovery_time_ms': None,
        'recovery_latency_ms': None,
        'recovery_time_median_ms': None,
        'recovery_latency_median_ms': None,
        'ops': 40200,
        'op_counts': {
            'AGE': 1600,
            'CLEAR': 3200,
            'CYCLE': 7400,
            'FAIL': 25200,
            'IDLE': 9000,
            'OK': 2800,
        },
        'outcome_ref': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'outcome_flt': {
            'aged': 1400,
            'aged:1': 200,
            'cleared': 3200,
            'cycle': 7400,
            'idle': 9000,
            'passed': 2800,
            'rejected': 200,
            'replaced': 2200,
            'stored': 21200,
            'updated': 1600,
        },
        'stores_ref': 23400,
        'displacements_ref': 2200,
        'rejections_ref': 200,
        'aged_out_ref': 200,
        'clears_ref': 3200,
        'updates_ref': 1600,
        'stores_flt': 23400,
        'displacements_flt': 2200,
        'rejections_flt': 200,
        'aged_out_flt': 200,
        'clears_flt': 3200,
        'duplicates_flt': 0,
        'wear_samples_flt': 25600,
        'checkpoints_total': 49200,
        'checkpoints_per_trial': {'min': 246.0, 'median': 246.0, 'max': 246.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'state_digest_end': '3e1372aca07cb323',
    },
}

TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 14,
    'target_trials': 2800,
    'detected': 2800,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.863,
    'isolated': 2800,
    'recovered': 2800,
    'limitation_scenarios': 1,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_trials': 3000,
    'control_false_alarms': 0,
    'control_false_rate_pct': 0.0,
    'control_wilson95_upper_pct': 0.1279,
    'fault_events': 11800,
    'ops': 603000,
    'op_counts': {
        'AGE': 24000,
        'CLEAR': 48000,
        'CYCLE': 111000,
        'FAIL': 378000,
        'IDLE': 135000,
        'OK': 42000,
    },
    'outcome_ref': {
        'aged': 21000,
        'aged:1': 3000,
        'cleared': 48000,
        'cycle': 111000,
        'idle': 135000,
        'passed': 42000,
        'rejected': 3000,
        'replaced': 33000,
        'stored': 318000,
        'updated': 24000,
    },
    'outcome_flt': {
        'aged': 21000,
        'aged:1': 3000,
        'cleared': 47800,
        'cleared_kept:1': 200,
        'cycle': 111000,
        'duplicated': 200,
        'idle': 135000,
        'passed': 42000,
        'rejected': 3000,
        'replaced': 32800,
        'stored': 318200,
        'updated': 23800,
    },
    'stores_ref': 351000,
    'displacements_ref': 33000,
    'rejections_ref': 3000,
    'aged_out_ref': 3000,
    'clears_ref': 48000,
    'updates_ref': 24000,
    'duplicates_flt': 200,
    'wear_samples_flt': 25600,
    'checkpoints': 738000,
}

TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'tie_ignores_occurrence',
    'seed': 1049534663361116460,
    'first_phase': 'no_displacement_on_full',
    'steps': 246,
    'fail_ops': 126,
    'ok_ops': 14,
    'event_count': 4,
    'fault_events': {'tie_ignores_occurrence': 4},
    'kinds': {'fault': 4, 'phase': 15, 'step': 246},
    'first_event_time_ms': 12400,
    'last_event_time_ms': 12700,
    'recovery_time_ms': 13000,
    'recovery_latency_ms': 300,
    'state_digest_end': '93ba46a0ae239bf3',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'tie_ignores_occurrence',
    'seed': 1049534663361116460,
    'digest_a': '93ba46a0ae239bf3',
    'digest_b': '93ba46a0ae239bf3',
    'match': True,
}

TRACE_EVENT_COUNT: int = 4

TRACE_SEED: int = 1049534663361116460

SCENARIO_DIGESTS: dict[str, str] = {
    'no_displacement_on_full': '4a334152f3073e78',
    'displace_higher_priority': '0f5310daddfeeedc',
    'displace_when_lower_priority': '9e81174ddb9627de',
    'displace_confirmed_allowed': 'c4b55ccb40fa13bd',
    'displace_pending_allowed': 'b6b1dc1c6f130eb9',
    'tie_ignores_occurrence': '93ba46a0ae239bf3',
    'duplicate_entry_created': 'e39e2509172d9961',
    'occurrence_not_incremented': '46114f96ee53d3a2',
    'aging_ages_pending': '647e133df1ee4c9e',
    'confirmed_never_ages': '7112258de3247e34',
    'clear_keeps_confirmed': 'd4a7dba01752d8ae',
    'pending_not_set': '81d2ac1360dd9d26',
    'confirmed_too_early': 'a28310f6f8750599',
    'capacity_over_accepts': 'c34800c1aa8137b2',
    'displacement_wear_unobservable': '3e1372aca07cb323',
}
# @@GOLDEN_BLOCK_END@@


# ── 검사 도우미 ──────────────────────────────────────────────────────────────


def _add(
    checks: list[dict[str, Any]],
    group: str,
    cid: str,
    label: str,
    expected: Any,
    actual: Any,
) -> None:
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": expected == actual,
        }
    )


def _leaf_checks(
    checks: list[dict[str, Any]],
    group: str,
    prefix: str,
    expected: Any,
    actual: Any,
) -> None:
    """기대 계약의 모든 잎(스칼라)을 하나씩 검사한다."""
    if isinstance(expected, dict):
        actual_dict: dict[str, Any] = (
            actual if isinstance(actual, dict) else {}
        )
        for key, value in expected.items():
            _leaf_checks(
                checks,
                group,
                f"{prefix}.{key}",
                value,
                actual_dict.get(key),
            )
        return
    if (
        isinstance(expected, list)
        and expected
        and all(isinstance(row, dict) for row in expected)
    ):
        actual_list: list[Any] = (
            actual if isinstance(actual, list) else []
        )
        _add(
            checks,
            group,
            f"{prefix}.__len__",
            f"{prefix} 행 수",
            len(expected),
            len(actual_list),
        )
        for idx, row in enumerate(expected):
            actual_row = (
                actual_list[idx] if idx < len(actual_list) else None
            )
            _leaf_checks(
                checks,
                group,
                f"{prefix}[{idx}]",
                row,
                actual_row,
            )
        return
    _add(checks, group, prefix, f"{prefix} 계약", expected, actual)


def _probe_run(
    ops: Sequence[tuple[str, int]],
    faults: frozenset[str] = EMPTY_FAULTS,
) -> str:
    mem = DemMemory()
    mem.faults = faults
    for kind, event_id in ops:
        mem.apply(kind, event_id)
    return format_view(mem.view())


# ── 모델 벡터 ────────────────────────────────────────────────────────────────


def _model_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "model"
    vec = run["vectors"]
    _leaf_checks(checks, group, "policy", POLICY_CONTRACT, vec["policy"])
    _leaf_checks(checks, group, "seeds", SEED_CONTRACT, vec["seeds"])
    _leaf_checks(
        checks, group, "probes", PROBE_CONTRACT, vec["probe_vectors"]
    )
    _leaf_checks(checks, group, "wilson", WILSON_CONTRACT, vec["wilson"])

    # 카탈로그 · 우선순위 경계
    _add(
        checks,
        group,
        "model.event_count",
        "이벤트 카탈로그 48개",
        EVENT_COUNT,
        len(CRITICAL_EVENTS)
        + len(HIGH_EVENTS)
        + len(MEDIUM_EVENTS)
        + len(LOW_EVENTS),
    )
    for event_id, expected in (
        (0, 1),
        (5, 1),
        (6, 5),
        (15, 5),
        (16, 20),
        (27, 20),
        (28, 50),
        (47, 50),
    ):
        _add(
            checks,
            group,
            f"model.priority_{event_id}",
            f"이벤트 {event_id} 우선순위",
            expected,
            event_priority(event_id),
        )
    raised = []
    for bad in (-1, 48):
        try:
            event_priority(bad)
        except ValueError:
            raised.append(True)
        else:
            raised.append(False)
    _add(
        checks,
        group,
        "model.priority_range_guard",
        "카탈로그 밖 이벤트 ID 는 ValueError",
        [True, True],
        raised,
    )
    _add(
        checks,
        group,
        "model.dtc_low_28",
        "DTC 28 = C1 00 1C",
        "C1 00 1C",
        dtc_hex(28),
    )
    _add(
        checks,
        group,
        "model.dtc_high_6",
        "DTC 6 = C1 00 06",
        "C1 00 06",
        dtc_hex(6),
    )
    _add(
        checks,
        group,
        "model.dtc_value",
        "DTC 값 = 0xC10000 + ID",
        0xC10000 + 28,
        event_dtc(28),
    )
    _add(
        checks,
        group,
        "model.status_bits",
        "상태 비트 값",
        [1, 2, 4, 8, 32],
        [ST_TF, ST_TFTOC, ST_PDTC, ST_CDTC, ST_TFSLC],
    )
    _add(
        checks,
        group,
        "model.priority_scale",
        "우선순위 4단계",
        {
            "CRITICAL": 1,
            "HIGH": 5,
            "MEDIUM": 20,
            "LOW": 50,
        },
        dict(PRIORITY_SCALE),
    )
    _add(
        checks,
        group,
        "model.domains",
        "도메인 9개",
        9,
        len(DOMAIN_ORDER),
    )
    _add(
        checks,
        group,
        "model.fault_switches",
        "결함 스위치 15개(결함 14 + 한계 1)",
        [14, 1],
        [len(FAULT_DOMAINS), len(FAULT_SWITCHES) - len(FAULT_DOMAINS)],
    )

    # PRNG · 시드 파생
    _add(
        checks,
        group,
        "model.splitmix_first",
        "SplitMix64(0) 첫 출력",
        0xE220A8397B1DCDAF,
        SplitMix64(0).next_u64(),
    )
    _add(
        checks,
        group,
        "model.splitmix_repeat",
        "SplitMix64 결정론",
        SplitMix64(BASE_SEED).next_u64(),
        SplitMix64(BASE_SEED).next_u64(),
    )
    _add(
        checks,
        group,
        "model.seed_for_deterministic",
        "seed_for 결정론",
        seed_for(BASE_SEED, 0),
        seed_for(BASE_SEED, 0),
    )
    _add(
        checks,
        group,
        "model.seed_for_differs",
        "salt 가 다르면 시드가 다름",
        True,
        seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1),
    )
    lowest = [
        pick_pool_event(BASE_SEED, LOW_EVENTS, i) for i in range(12)
    ]
    _add(
        checks,
        group,
        "model.pool_pick_distinct",
        "LOW 풀 12회 연속 선택은 모두 다름",
        12,
        len(set(lowest)),
    )
    _add(
        checks,
        group,
        "model.pool_pick_in_pool",
        "선택은 풀 안의 이벤트",
        True,
        all(e in LOW_EVENTS for e in lowest),
    )
    _add(
        checks,
        group,
        "model.pool_offset_range",
        "회전 오프셋 범위",
        True,
        all(
            0 <= pool_offset(BASE_SEED, n) < n
            for n in (
                len(CRITICAL_EVENTS),
                len(HIGH_EVENTS),
                len(MEDIUM_EVENTS),
                len(LOW_EVENTS),
            )
        ),
    )

    # Wilson 재계산
    for key, (s, t) in (
        ("w_0_600", (0, 600)),
        ("w_0_200", (0, 200)),
        ("w_2800", (2800, 2800)),
        ("w_0_3000", (0, 3000)),
    ):
        _add(
            checks,
            group,
            f"model.{key}",
            f"Wilson {key} 재계산",
            list(wilson_interval_pct(s, t)),
            vec["wilson"][f"{s}/{t}"],
        )

    # 분류 · 표기
    _add(
        checks,
        group,
        "model.classify_fault",
        "결함 문맥은 사유 그대로",
        "tie_ignores_occurrence",
        classify_mismatch("tie_ignores_occurrence", "a", "b"),
    )
    _add(
        checks,
        group,
        "model.classify_limitation",
        "한계 문맥 분류",
        LIMITATION_KEY,
        classify_mismatch(LIMITATION_KEY, "a", "b"),
    )
    _add(
        checks,
        group,
        "model.classify_normal",
        "정상 문맥의 불일치는 미분류",
        UNCLASSIFIED_REASON,
        classify_mismatch("normal", "a", "b"),
    )
    _add(
        checks,
        group,
        "model.format_empty",
        "빈 메모리 표기",
        "(empty)",
        format_view(()),
    )

    # 모델 직접 실행 — 정원 · 보호 · 퇴출 · 에이징 · 초기화
    mem = DemMemory()
    for i in range(MEMORY_CAPACITY):
        mem.apply(OP_FAIL, 28 + i)
    _add(
        checks,
        group,
        "model.capacity_fill",
        "정원 12칸까지 저장",
        MEMORY_CAPACITY,
        mem.occupied(),
    )
    _add(
        checks,
        group,
        "model.capacity_all_pending",
        "전부 보류면 13번째는 거부",
        "rejected",
        mem.apply(OP_FAIL, 40),
    )
    for _ in range(MEMORY_CAPACITY):
        mem.apply(OP_CYCLE)
    _add(
        checks,
        group,
        "model.capacity_settle_pending",
        "깨끗한 사이클 뒤 보류 해제",
        0,
        mem.entries[0].status & ST_PDTC,
    )
    _add(
        checks,
        group,
        "model.capacity_replace",
        "보호 없는 정원에서 더 높은 우선순위는 퇴출",
        "replaced",
        mem.apply(OP_FAIL, 6),
    )
    _add(
        checks,
        group,
        "model.capacity_replace_keeps_size",
        "퇴출 뒤에도 정원 유지",
        MEMORY_CAPACITY,
        mem.occupied(),
    )
    _add(
        checks,
        group,
        "model.capacity_replace_victim",
        "퇴출 대상은 가장 먼저 저장된 최하 우선순위",
        None,
        mem.find(28),
    )
    _add(
        checks,
        group,
        "model.capacity_replace_new_in",
        "새 이벤트가 저장됨",
        True,
        mem.find(6) is not None,
    )
    entry29 = mem.find(29)
    _add(
        checks,
        group,
        "model.protect_confirmed",
        "확인 항목은 퇴출 후보에서 빠짐",
        True,
        entry29 is not None
        and mem._protected(entry29) is False
        and mem._protected(_entry_with_status(ST_CDTC)),
    )
    _add(
        checks,
        group,
        "model.aging_limit",
        "에이징 한도 4",
        AGING_LIMIT,
        None if entry29 is None else entry29.aging,
    )
    _add(
        checks,
        group,
        "model.confirm_min",
        "확인 임계 2 사이클",
        CONFIRM_MIN_CYCLES,
        2,
    )

    # 보호·퇴출 순서 프로브 재실행(계약과 별개로 자기 계산)
    _add(
        checks,
        group,
        "model.probe_recompute_count",
        "프로브 행 수 재계산 일치",
        len(PROBE_CONTRACT),
        len(M.build_probe_vectors()),
    )
    _add(
        checks,
        group,
        "model.probe_recompute_equal",
        "프로브 재생성이 계약과 동일",
        PROBE_CONTRACT,
        M.build_probe_vectors(),
    )
    _add(
        checks,
        group,
        "model.probe_pending_blocks",
        "보류 항목은 에이징되지 않음",
        "28:2E:2:1",
        _probe_run(
            [
                (OP_FAIL, 28),
                (OP_OK, 28),
                (OP_CYCLE, 0),
                (OP_CYCLE, 0),
                (OP_AGE, 0),
                (OP_AGE, 0),
                (OP_AGE, 0),
                (OP_FAIL, 28),
                (OP_OK, 28),
                (OP_AGE, 0),
            ]
        ),
    )
    _add(
        checks,
        group,
        "model.probe_confirm_two_cycles",
        "두 번째 운영 사이클 실패에서 확인 비트",
        "28:2F:2:4",
        _probe_run(
            [
                (OP_FAIL, 28),
                (OP_OK, 28),
                (OP_CYCLE, 0),
                (OP_CYCLE, 0),
                (OP_FAIL, 28),
            ]
        ),
    )

    # 감독관
    mon = ControlMonitor()
    _add(
        checks,
        group,
        "model.monitor_equal",
        "같은 관측은 이벤트 0",
        0,
        len(
            mon.checkpoint(
                0, "normal", ref_view=((28, 0x20, 1, 4),), flt_view=((28, 0x20, 1, 4),)
            )
        ),
    )
    flagged = mon.checkpoint(
        100,
        "pending_not_set",
        ref_view=((28, 0x27, 1, 4),),
        flt_view=((28, 0x23, 1, 4),),
    )
    _add(
        checks,
        group,
        "model.monitor_flag",
        "다른 관측은 시나리오 사유로 래치",
        ["pending_not_set"],
        flagged,
    )
    _add(
        checks,
        group,
        "model.monitor_latch",
        "래치가 남아 있음",
        True,
        "pending_not_set" in mon.latched,
    )
    mon.checkpoint(
        200,
        "normal",
        ref_view=((28, 0x27, 1, 4),),
        flt_view=((28, 0x27, 1, 4),),
    )
    _add(
        checks,
        group,
        "model.monitor_clear",
        "같아진 관측에서 래치 해제",
        200,
        mon.latched_cleared_t,
    )
    _add(
        checks,
        group,
        "model.monitor_domains",
        "활성 도메인은 STATUS",
        ("STATUS",),
        mon.active_domains(),
    )
    _add(
        checks,
        group,
        "model.schedule_step_ms",
        "스텝 격자 100 ms",
        STEP_MS,
        M._BASE_SCHEDULE.steps[1].t_ms - M._BASE_SCHEDULE.steps[0].t_ms,
    )
    _add(
        checks,
        group,
        "model.schedule_increasing",
        "스텝 시각이 단조 증가",
        True,
        all(
            M._BASE_SCHEDULE.steps[i].t_ms
            < M._BASE_SCHEDULE.steps[i + 1].t_ms
            for i in range(len(M._BASE_SCHEDULE.steps) - 1)
        ),
    )
    _add(
        checks,
        group,
        "model.schedule_end",
        "스케줄 끝 = 마지막 스텝 + 100 ms",
        M._BASE_SCHEDULE.end_ms,
        M._BASE_SCHEDULE.steps[-1].t_ms + STEP_MS,
    )


def _entry_with_status(status: int) -> MD.DemEntry:
    return MD.DemEntry(
        event_id=29,
        priority=50,
        occurrence=1,
        aging=4,
        status=status,
        store_seq=0,
    )


# ── 정상 흐름 ────────────────────────────────────────────────────────────────


def _normal_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "normal"
    normal = run["normal"]
    families = normal["families"]
    _add(
        checks,
        group,
        "normal.trials_total",
        "정상 3갈래 × 200회 = 600",
        3 * DEFAULT_TRIALS,
        normal["trials"],
    )
    _add(
        checks,
        group,
        "normal.false_alarms_zero",
        "정상 오탐 0/600",
        [0, 0],
        [normal["false_alarms"], normal["event_count_total"]],
    )
    _add(
        checks,
        group,
        "normal.rate_zero",
        "정상 오탐률 0.0 %",
        0.0,
        normal["false_positive_rate_pct"],
    )
    _add(
        checks,
        group,
        "normal.wilson_recompute",
        "Wilson 상한 재계산",
        wilson_interval_pct(0, normal["trials"])[1],
        normal["wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "normal.ops_sum",
        "갈래별 ops 합 = 전체",
        normal["ops_total"],
        sum(int(f["ops_total"]) for f in families.values()),
    )
    _add(
        checks,
        group,
        "normal.ops_excludes_idle",
        "ops = 조작 합 − IDLE",
        normal["ops_total"],
        sum(
            int(v)
            for k, v in normal["op_counts_total"].items()
            if k != OP_IDLE
        ),
    )
    _add(
        checks,
        group,
        "normal.checkpoints",
        "체크포인트 = 전체 스텝 수",
        normal["ops_total"] + normal["op_counts_total"][OP_IDLE],
        normal["checkpoints_total"],
    )
    _add(
        checks,
        group,
        "normal.op_kinds",
        "조작 종류 6개 합 = 전체 스텝",
        normal["checkpoints_total"],
        sum(int(v) for v in normal["op_counts_total"].values()),
    )
    for family in M.NORMAL_FAMILIES:
        f = families[family]
        _add(
            checks,
            group,
            f"normal.{family}.trials",
            f"{family} 200회",
            DEFAULT_TRIALS,
            f["trials"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.false_alarms",
            f"{family} 오탐 0",
            0,
            f["false_alarms"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.phases",
            f"{family} 구간 목록",
            list(M.NORMAL_PHASES[family]),
            f["phases"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.ops_positive",
            f"{family} ops > 0",
            True,
            int(f["ops_total"]) > 0,
        )
        _add(
            checks,
            group,
            f"normal.{family}.ops_per_trial",
            f"{family} 시행당 ops 중앙값",
            int(round(f["ops_per_trial"]["median"])),
            int(f["ops_total"]) // int(f["trials"]),
        )
        _add(
            checks,
            group,
            f"normal.{family}.wilson",
            f"{family} Wilson 상한 재계산",
            wilson_interval_pct(0, int(f["trials"]))[1],
            f["wilson95_upper_pct"],
        )


# ── 시나리오 ─────────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    scenarios = run["scenarios"]
    end_ms = int(
        run["vectors"]["policy"]["schedule"]["end_ms"]
    )
    _add(
        checks,
        group,
        "scenario.order",
        "시나리오 15종 순서",
        list(SCENARIO_ORDER),
        run["scenario_order"],
    )
    for key in run["scenario_order"]:
        s = scenarios[key]
        prefix = f"scenario.{key}"
        expected_reasons = [s["switch"]]
        _add(
            checks,
            group,
            f"{prefix}.switch",
            f"{key} 스위치 = 키",
            key,
            s["switch"],
        )
        _add(
            checks,
            group,
            f"{prefix}.expected_reasons",
            f"{key} 기대 사유",
            expected_reasons,
            s["expected_reasons"],
        )
        _add(
            checks,
            group,
            f"{prefix}.trials",
            f"{key} 시행 200",
            DEFAULT_TRIALS,
            s["trials"],
        )
        _add(
            checks,
            group,
            f"{prefix}.control_trials",
            f"{key} 대조 200",
            DEFAULT_TRIALS,
            s["control_trials"],
        )
        _add(
            checks,
            group,
            f"{prefix}.control_false_alarms_zero",
            f"{key} 같은 시드 대조 오탐 0",
            0,
            s["control_false_alarms"],
        )
        _add(
            checks,
            group,
            f"{prefix}.extra_reasons_empty",
            f"{key} 기대 밖 사유 0",
            [],
            s["extra_reasons"],
        )
        _add(
            checks,
            group,
            f"{prefix}.window_bounds",
            f"{key} 결함 창이 타임라인 안",
            True,
            0 <= s["fault_start_ms"] < s["fault_end_ms"] <= end_ms,
        )
        _add(
            checks,
            group,
            f"{prefix}.out_of_window_zero",
            f"{key} 창 밖 결함 이벤트 0",
            0,
            s["out_of_window_false_alarm_trials"],
        )
        _add(
            checks,
            group,
            f"{prefix}.converged_end",
            f"{key} 종료 상태 수렴 200",
            DEFAULT_TRIALS,
            s["state_converged_end"],
        )
        if s["limitation"]:
            _add(
                checks,
                group,
                f"{prefix}.limitation_detected_zero",
                f"{key} 한계 탐지 0/200",
                [0, 0],
                [s["detected"], s["event_count_total"]],
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_no_domain",
                f"{key} 한계는 도메인 없음",
                [],
                s["affected_domains"],
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_window_whole",
                f"{key} 한계 창은 타임라인 전체",
                [0, end_ms],
                [s["fault_start_ms"], s["fault_end_ms"]],
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_wear_samples",
                f"{key} NVM 쓰기 표본 > 0",
                True,
                int(s["wear_samples_flt"]) > 0,
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_first_none",
                f"{key} 한계는 첫 탐지 없음",
                None,
                s["first_detection_time_ms"],
            )
            continue
        _add(
            checks,
            group,
            f"{prefix}.detected_all",
            f"{key} 탐지 200/200",
            DEFAULT_TRIALS,
            s["detected"],
        )
        _add(
            checks,
            group,
            f"{prefix}.isolated_all",
            f"{key} 격리 200/200",
            DEFAULT_TRIALS,
            s["isolated"],
        )
        _add(
            checks,
            group,
            f"{prefix}.recovered_all",
            f"{key} 복구 200/200",
            DEFAULT_TRIALS,
            s["recovered"],
        )
        _add(
            checks,
            group,
            f"{prefix}.dominant_reason_only",
            f"{key} 사유는 그 결함 하나",
            {key: s["event_count_total"]},
            s["fault_counts_total"],
        )
        _add(
            checks,
            group,
            f"{prefix}.domain_one",
            f"{key} 도메인 1개",
            [FAULT_DOMAINS[key]],
            s["affected_domains"],
        )
        _add(
            checks,
            group,
            f"{prefix}.blast_radius",
            f"{key} 영향 도메인 수 1",
            1,
            s["blast_radius"],
        )
        _add(
            checks,
            group,
            f"{prefix}.detection_within_window",
            f"{key} 첫 탐지가 창 안",
            True,
            s["first_detection_time_ms"] is not None
            and s["fault_start_ms"]
            <= int(s["first_detection_time_ms"])
            < s["fault_end_ms"],
        )
        _add(
            checks,
            group,
            f"{prefix}.latency_matches",
            f"{key} 지연 = 첫 탐지 − 창 시작",
            int(s["first_detection_time_ms"]) - s["fault_start_ms"],
            s["detection_latency_ms"],
        )
        _add(
            checks,
            group,
            f"{prefix}.first_fixed",
            f"{key} 200회 첫 탐지 동일",
            1,
            len(
                {
                    s["first_detection_time_ms"],
                }
            ),
        )
        rec = s["recovery_time_ms"]
        _add(
            checks,
            group,
            f"{prefix}.recovery_present",
            f"{key} 복구 시각 200회 기록",
            True,
            rec is not None and rec["min"] == rec["max"],
        )
        _add(
            checks,
            group,
            f"{prefix}.recovery_after_latch",
            f"{key} 복구 ≥ 마지막 이벤트 + 300",
            True,
            rec is not None
            and s["recovery_latency_median_ms"] >= ANOMALY_LATCH_MS,
        )
        _add(
            checks,
            group,
            f"{prefix}.event_per_trial",
            f"{key} 시행당 이벤트 200회 동일",
            True,
            s["event_count_per_trial"] is not None
            and s["event_count_per_trial"]["min"]
            == s["event_count_per_trial"]["max"],
        )
        _add(
            checks,
            group,
            f"{prefix}.stores_ge_ref_copy",
            f"{key} 기준 저장 횟수 > 0",
            True,
            int(s["stores_ref"]) > 0,
        )
        _add(
            checks,
            group,
            f"{prefix}.digest_len",
            f"{key} 다이제스트 16자",
            16,
            len(str(s["state_digest_end"])),
        )

    # 시나리오별 탐지 지연 분포: 0 ms 13종 + 200 ms 1종
    latencies = {
        key: scenarios[key]["detection_latency_ms"]
        for key in run["scenario_order"]
        if not scenarios[key]["limitation"]
    }
    _add(
        checks,
        group,
        "scenario.latency_zero_count",
        "창 시작에서 바로 갈리는 13종의 지연 0 ms",
        13,
        sum(1 for v in latencies.values() if v == 0),
    )
    _add(
        checks,
        group,
        "scenario.latency_aging_pending",
        "보류 에이징 결함은 AGE 스텝에서 200 ms 지연",
        200,
        latencies["aging_ages_pending"],
    )
    _add(
        checks,
        group,
        "scenario.latency_sample_matches",
        "confirmation_never_ages 는 창 시작에서 갈림",
        0,
        latencies["confirmed_never_ages"],
    )
    _add(
        checks,
        group,
        "scenario.first_range",
        "첫 탐지 범위 1,400~21,800 ms",
        [1400, 21800],
        [
            min(
                int(scenarios[k]["first_detection_time_ms"])
                for k in latencies
            ),
            max(
                int(scenarios[k]["first_detection_time_ms"])
                for k in latencies
            ),
        ],
    )
    _add(
        checks,
        group,
        "scenario.recovery_range",
        "복구 시각 범위 2,000~22,400 ms",
        [2000, 22400],
        [
            min(
                int(scenarios[k]["recovery_time_median_ms"])
                for k in latencies
            ),
            max(
                int(scenarios[k]["recovery_time_median_ms"])
                for k in latencies
            ),
        ],
    )
    _add(
        checks,
        group,
        "scenario.recovery_latency_steps",
        "복구 지연은 모든 탐지 시나리오에서 300 ms 래치",
        [300, 300],
        [
            min(
                int(scenarios[k]["recovery_latency_median_ms"])
                for k in latencies
            ),
            max(
                int(scenarios[k]["recovery_latency_median_ms"])
                for k in latencies
            ),
        ],
    )
    _add(
        checks,
        group,
        "scenario.confirmed_never_ages_recovery",
        "확인 항목 에이징 결함은 복구가 900 ms 긴 17,900 ms",
        17900,
        scenarios["confirmed_never_ages"]["recovery_time_median_ms"],
    )
    _add(
        checks,
        group,
        "scenario.event_counts",
        "시행당 결함 이벤트는 4건 · 확인 에이징만 7건",
        [4, 7],
        [
            int(scenarios["tie_ignores_occurrence"]["event_count_total"])
            // DEFAULT_TRIALS,
            int(
                scenarios["confirmed_never_ages"]["event_count_total"]
            )
            // DEFAULT_TRIALS,
        ],
    )
    totals = run["totals"]
    _add(
        checks,
        group,
        "scenario.totals_detected",
        "탐지 합 2,800/2,800",
        [2800, 2800],
        [totals["detected"], totals["target_trials"]],
    )
    _add(
        checks,
        group,
        "scenario.totals_isolated_recovered",
        "격리·복구 2,800 · 2,800",
        [2800, 2800],
        [totals["isolated"], totals["recovered"]],
    )
    _add(
        checks,
        group,
        "scenario.totals_limitation",
        "한계 0/200",
        [0, 200],
        [totals["limitation_detected"], totals["limitation_trials"]],
    )
    _add(
        checks,
        group,
        "scenario.totals_control",
        "대조 오탐 0/3,000",
        [0, 3000],
        [totals["control_false_alarms"], totals["control_trials"]],
    )
    _add(
        checks,
        group,
        "scenario.totals_wilson_recompute",
        "탐지 Wilson 하한 · 한계/대조 상한 재계산",
        [
            wilson_interval_pct(
                int(totals["detected"]), int(totals["target_trials"])
            )[0],
            wilson_interval_pct(
                int(totals["limitation_detected"]),
                int(totals["limitation_trials"]),
            )[1],
            wilson_interval_pct(
                int(totals["control_false_alarms"]),
                int(totals["control_trials"]),
            )[1],
        ],
        [
            totals["wilson95_lower_pct"],
            totals["limitation_wilson95_upper_pct"],
            totals["control_wilson95_upper_pct"],
        ],
    )
    _add(
        checks,
        group,
        "scenario.totals_fault_events",
        "결함 이벤트 합 = 13종 × 800 + 1종 × 1,400",
        11800,
        totals["fault_events"],
    )
    _add(
        checks,
        group,
        "scenario.totals_ops",
        "조작 합 = 15종 × 200회 × 시행당 201조작",
        15 * 200 * 201,
        totals["ops"],
    )
    _add(
        checks,
        group,
        "scenario.totals_stores_shape",
        "기준 저장 = stored + replaced",
        totals["stores_ref"],
        int(totals["outcome_ref"]["stored"])
        + int(totals["outcome_ref"]["replaced"]),
    )
    _add(
        checks,
        group,
        "scenario.duplicates_flt",
        "중복 슬롯 결함만 200건 생성",
        200,
        totals["duplicates_flt"],
    )
    _add(
        checks,
        group,
        "scenario.aged_out_ref",
        "기준 에이징 삭제 15종 × 200",
        3000,
        totals["aged_out_ref"],
    )


# ── 계약 ─────────────────────────────────────────────────────────────────────


def _scenario_meta_actual(
    run: dict[str, Any], key: str
) -> dict[str, Any]:
    s = run["scenarios"][key]
    return {
        "label": s["label"],
        "domain": s["domain"],
        "family": s["family"],
        "switch": s["switch"],
        "fault_start_ms": s["fault_start_ms"],
        "fault_end_ms": s["fault_end_ms"],
        "expected_reasons": s["expected_reasons"],
        "expected_domains": s["expected_domains"],
        "limitation": s["limitation"],
    }


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "contract"
    meta_actual = {
        "title": run["title"],
        "experiment": run["experiment"],
        "schema_version": run["schema_version"],
        "base_seed": run["base_seed"],
        "scenario_order": run["scenario_order"],
        "scenario_meta": {
            key: _scenario_meta_actual(run, key)
            for key in run["scenario_order"]
        },
    }
    _leaf_checks(checks, group, "contract.meta", META_CONTRACT, meta_actual)
    _leaf_checks(
        checks,
        group,
        "contract.thresholds",
        THRESHOLD_CONTRACT,
        run["thresholds"],
    )
    for key in run["scenario_order"]:
        expected = SCENARIO_CONTRACT[key]
        actual = {
            field: run["scenarios"][key].get(field)
            for field in expected
        }
        _leaf_checks(
            checks,
            group,
            f"contract.scenario.{key}",
            expected,
            actual,
        )
    _leaf_checks(
        checks, group, "contract.totals", TOTALS_CONTRACT, run["totals"]
    )
    trace = run["vectors"]["trace"]
    trace_actual = {field: trace.get(field) for field in TRACE_CONTRACT}
    _leaf_checks(
        checks, group, "contract.trace", TRACE_CONTRACT, trace_actual
    )
    _leaf_checks(
        checks,
        group,
        "contract.replay",
        REPLAY_CONTRACT,
        run["vectors"]["replay"],
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "replay"
    vec = run["vectors"]
    rep = vec["replay"]
    _add(
        checks,
        group,
        "replay.digest_match",
        "같은 시드 두 번의 종료 상태 다이제스트 일치",
        True,
        rep["match"],
    )
    _add(
        checks,
        group,
        "replay.digest_a_eq_b",
        "다이제스트 A == B",
        rep["digest_a"],
        rep["digest_b"],
    )
    _add(
        checks,
        group,
        "replay.digest_len",
        "다이제스트 16자",
        16,
        len(str(rep["digest_a"])),
    )
    tr = vec["trace"]
    _add(
        checks,
        group,
        "replay.trace.scenario",
        "대표 추적 시나리오",
        "tie_ignores_occurrence",
        tr["scenario"],
    )
    _add(
        checks,
        group,
        "replay.trace.event_positive",
        "대표 추적 이벤트 > 0",
        True,
        int(tr["event_count"]) > 0,
    )
    _add(
        checks,
        group,
        "replay.trace.event_count",
        "대표 추적 이벤트 수 = 계약",
        TRACE_EVENT_COUNT,
        tr["event_count"],
    )
    _add(
        checks,
        group,
        "replay.trace.seed",
        "대표 추적 시드 = 계약",
        TRACE_SEED,
        tr["seed"],
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_sum",
        "추적 kinds 합 = 스텝 + 구간 + 결함",
        TRACE_EVENT_COUNT + len(run["scenario_order"]) + tr["steps"],
        sum(int(v) for v in tr["kinds"].values()),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_step",
        "추적 스텝 수 = 스케줄 스텝 수",
        int(vec["policy"]["schedule"]["steps"]),
        tr["kinds"].get("step"),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_phase",
        "추적 구간 수 = 15",
        15,
        tr["kinds"].get("phase"),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_fault",
        "추적 결함 이벤트 = event_count",
        tr["event_count"],
        tr["kinds"].get("fault"),
    )
    _add(
        checks,
        group,
        "replay.trace.trace_len",
        "추적 항목 수 = kinds 합",
        sum(int(v) for v in tr["kinds"].values()),
        len(tr["trace"]),
    )
    _add(
        checks,
        group,
        "replay.trace.first_event",
        "첫 이벤트 시각 = 그 시나리오의 첫 탐지",
        SCENARIO_CONTRACT["tie_ignores_occurrence"][
            "first_detection_time_ms"
        ],
        tr["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.trace.recovery_after_last",
        "복구 시각 ≥ 마지막 이벤트 + 300",
        True,
        int(tr["recovery_time_ms"])
        >= int(tr["last_event_time_ms"]) + ANOMALY_LATCH_MS,
    )
    digest_mismatch = [
        key
        for key in run["scenario_order"]
        if run["scenarios"][key]["state_digest_end"]
        != SCENARIO_DIGESTS[key]
    ]
    _add(
        checks,
        group,
        "replay.scenario_digests",
        "시나리오별 종료 다이제스트 15개 고정",
        [],
        digest_mismatch,
    )
    _add(
        checks,
        group,
        "replay.digest_distinct",
        "15종 다이제스트 서로 다름",
        15,
        len(
            {
                run["scenarios"][k]["state_digest_end"]
                for k in run["scenario_order"]
            }
        ),
    )
    replayed = M._run_timeline(
        rep["seed"],
        faults=frozenset({"tie_ignores_occurrence"}),
        f_start=SCENARIO_CONTRACT["tie_ignores_occurrence"][
            "fault_start_ms"
        ],
        f_end=SCENARIO_CONTRACT["tie_ignores_occurrence"][
            "fault_end_ms"
        ],
    )
    _add(
        checks,
        group,
        "replay.live_recompute",
        "지금 다시 돌린 종료 다이제스트 일치",
        rep["digest_a"],
        replayed["state_digest_end"],
    )
    _add(
        checks,
        group,
        "replay.live_first_event",
        "지금 다시 돌린 첫 이벤트 시각 일치",
        tr["first_event_time_ms"],
        replayed["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.live_event_count",
        "지금 다시 돌린 결함 이벤트 수 일치",
        tr["event_count"],
        replayed["event_count"],
    )
    _add(
        checks,
        group,
        "replay.live_trace_digest",
        "지금 다시 돌린 추적 다이제스트 일치",
        tr["state_digest_end"],
        replayed["state_digest_end"],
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
    checks: Sequence[dict[str, Any]],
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
        "### 차량 SW QA #25 — DEM 이벤트 메모리 우선순위·포화 퇴출",
        (
            "가상 DEM 이벤트 메모리 결함 주입 게이트 — "
            f"{summary['verdict']} ({summary['passed']}/{summary['total']})"
        ),
        "",
        (
            "| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms "
            "| 복구 시각 ms | 대조 |"
        ),
        "|---|---|---|---|---:|---:|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_time_ms"]
        rt = s["recovery_time_median_ms"]
        fd_text = "—" if fd is None else f"{fd}"
        rt_text = "—" if rt is None else f"{rt}"
        dom = ",".join(s["affected_domains"]) or "—"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {dom} | {fd_text} | "
            f"{rt_text} | {s['control_false_alarms']}/"
            f"{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, Wilson 상한 "
        f"{n['wilson95_upper_pct']} %) · 조작 "
        f"{n['ops_total']:,} · 체크포인트 "
        f"{n['checkpoints_total']:,}"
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
        description="차량 SW QA #25 DEM 이벤트 메모리 우선순위 게이트"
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
        "experiment": "vehicle_sw/dem_priority",
        "title": MD.TITLE,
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
