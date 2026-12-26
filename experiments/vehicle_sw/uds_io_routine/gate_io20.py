"""차량 SW QA #20 게이트 — UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제.

`io_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(정책 · 결과
벡터 · 구간 경계 · 시드·키 · 표식 프로브 요청→응답 · 사유·코드 표 · Wilson
구간), 정상 흐름 3갈래, 시나리오 16종(15 탐지·복구 + 한계 1종)의 탐지·격리·
복구·지연, 정확한 골든 계약, 같은 시드 재현을 채점하고 `gate.json` 과 텍스트
요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/uds_io_routine/gate_io20.py \\
        --json reports/vehicle-sw-iodiag20/run.json \\
        --gate-json reports/vehicle-sw-iodiag20/gate.json \\
        --txt reports/vehicle-sw-iodiag20/gate-run.txt
    python3 experiments/vehicle_sw/uds_io_routine/gate_io20.py \\
        --from-json reports/vehicle-sw-iodiag20/run.json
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

from experiments.vehicle_sw.uds_io_routine import io_sim as M
from experiments.vehicle_sw.uds_io_routine.io_model import (
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    S3_TIMEOUT_MS,
    fault_code_hex,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-iodiag20" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-iodiag20" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-iodiag20" / "gate-run.txt"

WILSON_INPUTS: dict[str, tuple[int, int]] = {
    "zero_n600": (0, 600),
    "zero_n200": (0, 200),
    "full_n200": (200, 200),
    "n180_n200": (180, 200),
    "zero_n3200": (0, 3200),
    "full_n3000": (3000, 3000),
}

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #20: UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제',
    'experiment': 'vehicle_sw/uds_io_routine',
    'schema_version': 1,
    'base_seed': 20261243,
    'scenario_order': [
        'io_control_without_security',
        'routine_start_without_security',
        'security_level_underflow',
        'io_control_at_speed',
        'io_control_in_default_session',
        'battery_low_interlock_ignored',
        'door_open_interlock_ignored',
        'return_control_omitted_on_session_change',
        's3_timeout_control_stuck',
        'routine_duplicate_start_allowed',
        'routine_stop_without_start_allowed',
        'routine_results_without_start_allowed',
        'routine_result_before_complete',
        'invalid_length_accepted',
        'subfunction_nrc_error',
        'audit_log_drop_unobservable',
    ],
    'scenario_meta': {
        'io_control_without_security': {
            'family': 'security',
            'fault_start_ms': 5120,
            'fault_end_ms': 5440,
            'expected_reasons': ['io_control_without_security'],
            'expected_affected': ['SECURITY'],
            'detect_expected': True,
            'limitation': False,
        },
        'routine_start_without_security': {
            'family': 'security',
            'fault_start_ms': 5120,
            'fault_end_ms': 5520,
            'expected_reasons': ['routine_start_without_security'],
            'expected_affected': ['SECURITY'],
            'detect_expected': True,
            'limitation': False,
        },
        'security_level_underflow': {
            'family': 'security',
            'fault_start_ms': 5760,
            'fault_end_ms': 5920,
            'expected_reasons': ['security_level_underflow'],
            'expected_affected': ['SECURITY'],
            'detect_expected': True,
            'limitation': False,
        },
        'io_control_at_speed': {
            'family': 'precond',
            'fault_start_ms': 2960,
            'fault_end_ms': 3360,
            'expected_reasons': ['io_control_at_speed'],
            'expected_affected': ['PRECOND'],
            'detect_expected': True,
            'limitation': False,
        },
        'io_control_in_default_session': {
            'family': 'precond',
            'fault_start_ms': 5120,
            'fault_end_ms': 5280,
            'expected_reasons': ['io_control_in_default_session'],
            'expected_affected': ['PRECOND'],
            'detect_expected': True,
            'limitation': False,
        },
        'battery_low_interlock_ignored': {
            'family': 'interlock',
            'fault_start_ms': 3680,
            'fault_end_ms': 4080,
            'expected_reasons': ['battery_low_interlock_ignored'],
            'expected_affected': ['INTERLOCK'],
            'detect_expected': True,
            'limitation': False,
        },
        'door_open_interlock_ignored': {
            'family': 'interlock',
            'fault_start_ms': 4400,
            'fault_end_ms': 4800,
            'expected_reasons': ['door_open_interlock_ignored'],
            'expected_affected': ['INTERLOCK'],
            'detect_expected': True,
            'limitation': False,
        },
        'return_control_omitted_on_session_change': {
            'family': 'release',
            'fault_start_ms': 6800,
            'fault_end_ms': 6880,
            'expected_reasons': ['return_control_omitted_on_session_change'],
            'expected_affected': ['RELEASE'],
            'detect_expected': True,
            'limitation': False,
        },
        's3_timeout_control_stuck': {
            'family': 'release',
            'fault_start_ms': 8000,
            'fault_end_ms': 8780,
            'expected_reasons': ['s3_timeout_control_stuck'],
            'expected_affected': ['RELEASE'],
            'detect_expected': True,
            'limitation': False,
        },
        'routine_duplicate_start_allowed': {
            'family': 'state',
            'fault_start_ms': 9580,
            'fault_end_ms': 9740,
            'expected_reasons': ['routine_duplicate_start_allowed'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'routine_stop_without_start_allowed': {
            'family': 'state',
            'fault_start_ms': 10620,
            'fault_end_ms': 10780,
            'expected_reasons': ['routine_stop_without_start_allowed'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'routine_results_without_start_allowed': {
            'family': 'state',
            'fault_start_ms': 11340,
            'fault_end_ms': 11500,
            'expected_reasons': ['routine_results_without_start_allowed'],
            'expected_affected': ['STATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'routine_result_before_complete': {
            'family': 'timing',
            'fault_start_ms': 10140,
            'fault_end_ms': 10300,
            'expected_reasons': ['routine_result_before_complete'],
            'expected_affected': ['TIMING'],
            'detect_expected': True,
            'limitation': False,
        },
        'invalid_length_accepted': {
            'family': 'length',
            'fault_start_ms': 11900,
            'fault_end_ms': 12380,
            'expected_reasons': ['invalid_length_accepted'],
            'expected_affected': ['LENGTH'],
            'detect_expected': True,
            'limitation': False,
        },
        'subfunction_nrc_error': {
            'family': 'nrc',
            'fault_start_ms': 12620,
            'fault_end_ms': 13100,
            'expected_reasons': ['subfunction_nrc_error'],
            'expected_affected': ['NRC'],
            'detect_expected': True,
            'limitation': False,
        },
        'audit_log_drop_unobservable': {
            'family': 'audit',
            'fault_start_ms': 0,
            'fault_end_ms': 15420,
            'expected_reasons': [],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'tick_ms': 10,
    'req_gap_ms': 80,
    'anomaly_latch_ms': 300,
    's3_timeout_ms': 600,
    'battery_min_mv': 11500,
    'battery_nominal_mv': 12600,
    'battery_low_mv': 10800,
    'speed_stopped_kph': 0,
    'speed_moving_kph': 30,
    'sim_end_ms': 15420,
    'phase_count': 11,
    'service_count': 7,
    'session_count': 3,
    'security_level_count': 3,
    'io_option_count': 4,
    'io_target_count': 2,
    'routine_count': 3,
    'domain_count': 8,
    'reason_count': 16,
    'scenario_count': 16,
    'vector_count': 49,
}
POLICY_CONTRACT: dict[str, Any] = {
    'services': [16, 17, 34, 39, 47, 49, 62],
    'sessions': [1, 2, 3],
    'security_levels': [0, 1, 2],
    'io_options': [0, 1, 2, 3],
    'io_option_names': {
        '0': 'returnControlToECU',
        '1': 'resetToDefault',
        '2': 'freezeCurrentState',
        '3': 'shortTermAdjustment',
    },
    'io_targets': [
        {'did': 61856, 'name': 'fan_duty', 'required_level': 1, 'default_output': 64},
        {
            'did': 61872,
            'name': 'throttle_override',
            'required_level': 2,
            'default_output': 32,
        },
    ],
    'routines': [
        {
            'rid': 513,
            'name': 'fan_self_test',
            'required_level': 1,
            'duration_ms': 240,
            'needs_battery': False,
            'needs_door_closed': False,
        },
        {
            'rid': 515,
            'name': 'fan_learn',
            'required_level': 1,
            'duration_ms': 480,
            'needs_battery': True,
            'needs_door_closed': False,
        },
        {
            'rid': 769,
            'name': 'calibration_write',
            'required_level': 2,
            'duration_ms': 320,
            'needs_battery': True,
            'needs_door_closed': True,
        },
    ],
    'routine_subs': [1, 2, 3],
    'control_session': 3,
    'did_status': 61936,
    'did_vin': 61840,
    'nrc_names': {
        '17': 'serviceNotSupported',
        '18': 'subFunctionNotSupported',
        '19': 'incorrectMessageLengthOrInvalidFormat',
        '34': 'conditionsNotCorrect',
        '36': 'requestSequenceError',
        '49': 'requestOutOfRange',
        '51': 'securityAccessDenied',
        '53': 'invalidKey',
        '127': 'serviceNotSupportedInActiveSession',
    },
    'tester_src': 224,
    'ecu_dst': 2016,
    's3_timeout_ms': 600,
    'battery_min_mv': 11500,
    'battery_nominal_mv': 12600,
    'battery_low_mv': 10800,
    'speed_moving_kph': 30,
    'req_gap_ms': 80,
    'tick_ms': 10,
    'anomaly_latch_ms': 300,
    'io_mode_ecu': 0,
}
RESULTS_CONTRACT: dict[str, str] = {
    'fan_self_test': '30E4',
    'fan_learn': '4F6C',
    'calibration_write': '4B5A',
}
PHASES_CONTRACT: dict[str, Any] = {
    'nominal': [0, 2960],
    'speed_precond': [2960, 3680],
    'battery_interlock': [3680, 4400],
    'door_interlock': [4400, 5120],
    'access_matrix': [5120, 6320],
    'session_release': [6320, 7440],
    's3_timeout': [7440, 9260],
    'routine_state': [9260, 11900],
    'length_checks': [11900, 12620],
    'subfunction_nrc': [12620, 13580],
    'final_check': [13580, 15420],
    'sim_end': 15420,
    'marks': {
        'speed_probe': 3280,
        'battery_probe': 4000,
        'door_probe': 4720,
        'access_default': 5200,
        'access_io_nosec': 5360,
        'access_routine_nosec': 5440,
        'access_key1': 5760,
        'access_underflow': 5840,
        'release_default': 6800,
        'release_status': 6880,
        'release_return': 7200,
        's3_idle_start': 8000,
        's3_read': 8700,
        's3_return': 9020,
        'r_w1': 9580,
        'r_w2': 9660,
        'r_w3': 10060,
        'r_w4': 10140,
        'r_w5': 10220,
        'r_w6': 10620,
        'r_w7': 10700,
        'r_w13': 11340,
        'r_w14': 11420,
        'len_probe1': 12220,
        'len_probe2': 12300,
        'nrc_probe1': 12940,
        'nrc_probe2': 13020,
    },
}
SEED_CONTRACT: dict[str, str] = {
    'seed_l1': 'F9F70A2E',
    'key_l1': '73726074',
    'wrong_key_l1': '737260F4',
    'seed_l2': 'DA35D0FD',
    'key_l2': '921F09E5',
}
PROBE_CONTRACT: list[dict[str, str]] = [
    {
        'name': 'nom:seed_l1',
        'data': '2701',
        'resp': '6701F9F70A2E',
        'rule': 'accepted',
        't': '80',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:key_l1',
        'data': '270273726074',
        'resp': '6702',
        'rule': 'accepted',
        't': '320',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_short_term',
        'data': '2FF1A00380',
        'resp': '6FF1A00380',
        'rule': 'accepted',
        't': '400',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:status_short_term',
        'data': '22F1F0',
        'resp': '62F1F003800020',
        'rule': 'accepted',
        't': '480',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_freeze',
        'data': '2FF1A002',
        'resp': '6FF1A00280',
        'rule': 'accepted',
        't': '560',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_reset_default',
        'data': '2FF1A001',
        'resp': '6FF1A00140',
        'rule': 'accepted',
        't': '640',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:throttle_l1_denied',
        'data': '2FF1B00399',
        'resp': '7F2F33',
        'rule': 'security_access_denied',
        't': '800',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:seed_l2',
        'data': '2703',
        'resp': '6703DA35D0FD',
        'rule': 'accepted',
        't': '880',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:key_l2',
        'data': '2704921F09E5',
        'resp': '6704',
        'rule': 'accepted',
        't': '960',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:throttle_short_term',
        'data': '2FF1B00399',
        'resp': '6FF1B00399',
        'rule': 'accepted',
        't': '1040',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:throttle_return',
        'data': '2FF1B000',
        'resp': '6FF1B00020',
        'rule': 'accepted',
        't': '1200',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_test_start',
        'data': '31010201',
        'resp': '7101020100',
        'rule': 'accepted',
        't': '1280',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_test_results_early',
        'data': '31030201',
        'resp': '7F3122',
        'rule': 'routine_not_complete',
        't': '1360',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_test_results_done',
        'data': '31030201',
        'resp': '7103020130E4',
        'rule': 'accepted',
        't': '1520',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:fan_test_stop_done',
        'data': '31020201',
        'resp': '7F3124',
        'rule': 'routine_not_running',
        't': '1600',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:cal_start',
        'data': '31010203',
        'resp': '7101020300',
        'rule': 'accepted',
        't': '1680',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:io_default_denied',
        'data': '2FF1A00380',
        'resp': '7F2F7F',
        'rule': 'session_not_supported',
        't': '2400',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:routine_default_denied',
        'data': '31010201',
        'resp': '7F317F',
        'rule': 'session_not_supported',
        't': '2480',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:io_after_reset_denied',
        'data': '2FF1A00380',
        'resp': '7F2F33',
        'rule': 'security_access_denied',
        't': '2800',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nom:read_vin',
        'data': '22F190',
        'resp': '62F1903008',
        'rule': 'accepted',
        't': '2880',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'sp:io_at_speed_denied',
        'data': '2FF1A00380',
        'resp': '7F2F22',
        'rule': 'precondition_speed',
        't': '3280',
        'env': 'speed=30km/h, bat=12600mV, closed',
    },
    {
        'name': 'bt:io_low_battery_denied',
        'data': '2FF1A00380',
        'resp': '7F2F22',
        'rule': 'precondition_battery',
        't': '4000',
        'env': 'speed=0km/h, bat=10800mV, closed',
    },
    {
        'name': 'dr:io_door_open_denied',
        'data': '2FF1A00380',
        'resp': '7F2F22',
        'rule': 'precondition_door',
        't': '4720',
        'env': 'speed=0km/h, bat=12600mV, open',
    },
    {
        'name': 'ac:io_default_denied',
        'data': '2FF1A00380',
        'resp': '7F2F7F',
        'rule': 'session_not_supported',
        't': '5200',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ac:io_no_security_denied',
        'data': '2FF1A00380',
        'resp': '7F2F33',
        'rule': 'security_access_denied',
        't': '5360',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ac:routine_no_security_denied',
        'data': '31010201',
        'resp': '7F3133',
        'rule': 'security_access_denied',
        't': '5440',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ac:underflow_denied',
        'data': '2FF1B00399',
        'resp': '7F2F33',
        'rule': 'security_access_denied',
        't': '5840',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'sr:fan_freeze',
        'data': '2FF1A002',
        'resp': '6FF1A00240',
        'rule': 'accepted',
        't': '6640',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'sr:status_frozen',
        'data': '22F1F0',
        'resp': '62F1F002400020',
        'rule': 'accepted',
        't': '6720',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'sr:status_after_default',
        'data': '22F1F0',
        'resp': '62F1F000400020',
        'rule': 'accepted',
        't': '6880',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'sr:fan_return',
        'data': '2FF1A000',
        'resp': '6FF1A00040',
        'rule': 'accepted',
        't': '7200',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 's3:fan_short_term',
        'data': '2FF1A00380',
        'resp': '6FF1A00380',
        'rule': 'accepted',
        't': '7760',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 's3:status_active',
        'data': '22F1F0',
        'resp': '62F1F003800020',
        'rule': 'accepted',
        't': '7840',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 's3:status_after_timeout',
        'data': '22F1F0',
        'resp': '62F1F000400020',
        'rule': 'accepted',
        't': '8700',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 's3:fan_return',
        'data': '2FF1A000',
        'resp': '6FF1A00040',
        'rule': 'accepted',
        't': '9020',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_start',
        'data': '31010203',
        'resp': '7101020300',
        'rule': 'accepted',
        't': '9580',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_dup_start',
        'data': '31010203',
        'resp': '7F3122',
        'rule': 'routine_already_running',
        't': '9660',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_results_1',
        'data': '31030203',
        'resp': '710302034F6C',
        'rule': 'accepted',
        't': '10060',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_start_2',
        'data': '31010203',
        'resp': '7101020300',
        'rule': 'accepted',
        't': '10140',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_results_early',
        'data': '31030203',
        'resp': '7F3122',
        'rule': 'routine_not_complete',
        't': '10220',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_results_2',
        'data': '31030203',
        'resp': '710302034F6C',
        'rule': 'accepted',
        't': '10620',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:fan_learn_stop_done',
        'data': '31020203',
        'resp': '7F3124',
        'rule': 'routine_not_running',
        't': '10700',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'rs:results_without_start',
        'data': '31030201',
        'resp': '7F3124',
        'rule': 'routine_not_started',
        't': '11420',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ln:short_record_denied',
        'data': '2FF1A003',
        'resp': '7F2F13',
        'rule': 'invalid_length',
        't': '12220',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ln:extra_record_denied',
        'data': '2FF1A00000',
        'resp': '7F2F13',
        'rule': 'invalid_length',
        't': '12300',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'ln:valid_after',
        'data': '2FF1A00340',
        'resp': '6FF1A00340',
        'rule': 'accepted',
        't': '12380',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nf:unsupported_sub_denied',
        'data': '31040201',
        'resp': '7F3112',
        'rule': 'subfunction_not_supported',
        't': '12940',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nf:unsupported_option_denied',
        'data': '2FF1A004',
        'resp': '7F2F12',
        'rule': 'subfunction_not_supported',
        't': '13020',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
    {
        'name': 'nf:security_denied_recover',
        'data': '2FF1B00399',
        'resp': '7F2F33',
        'rule': 'security_access_denied',
        't': '13100',
        'env': 'speed=0km/h, bat=12600mV, closed',
    },
]
REASONS_CONTRACT: dict[str, list[str]] = {
    'io_control_without_security': ['EA11', 'SECURITY'],
    'routine_start_without_security': ['EA12', 'SECURITY'],
    'security_level_underflow': ['EA13', 'SECURITY'],
    'io_control_at_speed': ['EA21', 'PRECOND'],
    'io_control_in_default_session': ['EA22', 'PRECOND'],
    'battery_low_interlock_ignored': ['EA31', 'INTERLOCK'],
    'door_open_interlock_ignored': ['EA32', 'INTERLOCK'],
    'return_control_omitted_on_session_change': ['EA41', 'RELEASE'],
    's3_timeout_control_stuck': ['EA42', 'RELEASE'],
    'routine_duplicate_start_allowed': ['EA51', 'STATE'],
    'routine_stop_without_start_allowed': ['EA52', 'STATE'],
    'routine_results_without_start_allowed': ['EA53', 'STATE'],
    'routine_result_before_complete': ['EA61', 'TIMING'],
    'invalid_length_accepted': ['EA71', 'LENGTH'],
    'subfunction_nrc_error': ['EA81', 'NRC'],
    'unclassified_mismatch': ['EAFF', 'NRC'],
}
REASONS_BY_DOMAIN_CONTRACT: dict[str, list[str]] = {
    'SECURITY': [
        'io_control_without_security',
        'routine_start_without_security',
        'security_level_underflow',
    ],
    'PRECOND': ['io_control_at_speed', 'io_control_in_default_session'],
    'INTERLOCK': ['battery_low_interlock_ignored', 'door_open_interlock_ignored'],
    'RELEASE': [
        'return_control_omitted_on_session_change',
        's3_timeout_control_stuck',
    ],
    'STATE': [
        'routine_duplicate_start_allowed',
        'routine_stop_without_start_allowed',
        'routine_results_without_start_allowed',
    ],
    'TIMING': ['routine_result_before_complete'],
    'LENGTH': ['invalid_length_accepted'],
    'NRC': ['subfunction_nrc_error', 'unclassified_mismatch'],
}
WILSON_CONTRACT: dict[str, list[float]] = {
    'zero_n600': [0.0, 0.6362],
    'zero_n200': [0.0, 1.8845],
    'full_n200': [98.1155, 100.0],
    'n180_n200': [85.0594, 93.433],
    'zero_n3200': [0.0, 0.1199],
    'full_n3000': [99.8721, 100.0],
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'exchanges_total': 31800,
    'io_requests_total': 7800,
    'routine_requests_total': 5200,
    'negative_responses_total': 5200,
    'positive_responses_total': 26600,
    'audit_gap_total': 0,
    'event_count_total': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_lower_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
}
NORMAL_NRC_CONTRACT: dict[str, int] = {
    '127': 800,
    '18': 400,
    '19': 400,
    '34': 1200,
    '36': 800,
    '51': 1400,
    '53': 200,
}
NORMAL_RULE_CONTRACT: dict[str, int] = {
    'invalid_key': 200,
    'invalid_length': 400,
    'precondition_battery': 200,
    'precondition_door': 200,
    'precondition_speed': 200,
    'routine_already_running': 200,
    'routine_not_complete': 400,
    'routine_not_running': 600,
    'routine_not_started': 200,
    'security_access_denied': 1400,
    'session_not_supported': 800,
    'subfunction_not_supported': 400,
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_control_flow': {
        'family': 'normal_control_flow',
        'label': '명목 제어 흐름(세션·보안 레벨 1/2·0x2F 4옵션·0x31 3루틴·리셋)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 9800,
        'io_requests_total': 2400,
        'routine_requests_total': 2000,
        'negative_responses_total': 2000,
        'positive_responses_total': 7800,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': ['nominal', 'final_check'],
    },
    'normal_precondition_matrix': {
        'family': 'normal_precondition_matrix',
        'label': '선행 조건·인터록·보안 매트릭스(속도·배터리·도어·세션·레벨)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 8400,
        'io_requests_total': 3400,
        'routine_requests_total': 200,
        'negative_responses_total': 1400,
        'positive_responses_total': 7000,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': [
            'speed_precond',
            'battery_interlock',
            'door_interlock',
            'access_matrix',
        ],
    },
    'normal_release_routine_edges': {
        'family': 'normal_release_routine_edges',
        'label': '안전 해제·루틴 상태 경계(세션 복귀·S3 타임아웃·중복/미시작/조기)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 13600,
        'io_requests_total': 2000,
        'routine_requests_total': 3000,
        'negative_responses_total': 1800,
        'positive_responses_total': 11800,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': [
            'session_release',
            's3_timeout',
            'routine_state',
            'length_checks',
            'subfunction_nrc',
        ],
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'io_control_without_security': {
        'label': 'SecurityAccess 미해제 상태에서 0x2F 강제 제어 통과',
        'family': 'security',
        'expected_reasons': ['io_control_without_security'],
        'expected_affected': ['SECURITY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 5120,
        'fault_end_ms': 5440,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SECURITY'],
        'extra_reasons': [],
        'reason_hist': {'io_control_without_security': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'io_control_without_security': 200},
        'first_detection_latency_ms': {'median': 240.0, 'min': 240.0, 'max': 240.0},
        'detection_latency_ms': {'median': 240.0, 'min': 240.0, 'max': 240.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5660.0, 'min': 5660.0, 'max': 5660.0},
        'last_event_time_ms': {'median': 5360.0, 'min': 5360.0, 'max': 5360.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 36.0, 'min': 36.0, 'max': 36.0},
        'audit_logged': {'median': 36.0, 'min': 36.0, 'max': 36.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'routine_start_without_security': {
        'label': 'SecurityAccess 미해제 상태에서 0x31 루틴 시작 통과',
        'family': 'security',
        'expected_reasons': ['routine_start_without_security'],
        'expected_affected': ['SECURITY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 5120,
        'fault_end_ms': 5520,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SECURITY'],
        'extra_reasons': [],
        'reason_hist': {'routine_start_without_security': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'routine_start_without_security': 200},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5740.0, 'min': 5740.0, 'max': 5740.0},
        'last_event_time_ms': {'median': 5440.0, 'min': 5440.0, 'max': 5440.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'security_level_underflow': {
        'label': 'level 1 해제로 level 2 대상(0xF1B0) 강제 제어 통과',
        'family': 'security',
        'expected_reasons': ['security_level_underflow'],
        'expected_affected': ['SECURITY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 5760,
        'fault_end_ms': 5920,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SECURITY'],
        'extra_reasons': [],
        'reason_hist': {'security_level_underflow': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'security_level_underflow': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6140.0, 'min': 6140.0, 'max': 6140.0},
        'last_event_time_ms': {'median': 5840.0, 'min': 5840.0, 'max': 5840.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'io_control_at_speed': {
        'label': '주행 중(속도 > 0) 0x2F 강제 제어 허용',
        'family': 'precond',
        'expected_reasons': ['io_control_at_speed'],
        'expected_affected': ['PRECOND'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2960,
        'fault_end_ms': 3360,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PRECOND'],
        'extra_reasons': [],
        'reason_hist': {'io_control_at_speed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'io_control_at_speed': 200},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3580.0, 'min': 3580.0, 'max': 3580.0},
        'last_event_time_ms': {'median': 3280.0, 'min': 3280.0, 'max': 3280.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'io_control_in_default_session': {
        'label': 'default 세션에서 0x2F 세션 검사 없이 처리',
        'family': 'precond',
        'expected_reasons': ['io_control_in_default_session'],
        'expected_affected': ['PRECOND'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 5120,
        'fault_end_ms': 5280,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PRECOND'],
        'extra_reasons': [],
        'reason_hist': {'io_control_in_default_session': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'io_control_in_default_session': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5500.0, 'min': 5500.0, 'max': 5500.0},
        'last_event_time_ms': {'median': 5200.0, 'min': 5200.0, 'max': 5200.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'battery_low_interlock_ignored': {
        'label': '배터리 저전압 인터록 무시하고 강제 제어 허용',
        'family': 'interlock',
        'expected_reasons': ['battery_low_interlock_ignored'],
        'expected_affected': ['INTERLOCK'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3680,
        'fault_end_ms': 4080,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['INTERLOCK'],
        'extra_reasons': [],
        'reason_hist': {'battery_low_interlock_ignored': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'battery_low_interlock_ignored': 200},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4300.0, 'min': 4300.0, 'max': 4300.0},
        'last_event_time_ms': {'median': 4000.0, 'min': 4000.0, 'max': 4000.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'door_open_interlock_ignored': {
        'label': '도어 열림 인터록 무시하고 강제 제어 허용',
        'family': 'interlock',
        'expected_reasons': ['door_open_interlock_ignored'],
        'expected_affected': ['INTERLOCK'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 4400,
        'fault_end_ms': 4800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['INTERLOCK'],
        'extra_reasons': [],
        'reason_hist': {'door_open_interlock_ignored': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'door_open_interlock_ignored': 200},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5020.0, 'min': 5020.0, 'max': 5020.0},
        'last_event_time_ms': {'median': 4720.0, 'min': 4720.0, 'max': 4720.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'return_control_omitted_on_session_change': {
        'label': 'default 세션 복귀 때 freeze 제어 미해제',
        'family': 'release',
        'expected_reasons': ['return_control_omitted_on_session_change'],
        'expected_affected': ['RELEASE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6800,
        'fault_end_ms': 6880,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RELEASE'],
        'extra_reasons': [],
        'reason_hist': {'return_control_omitted_on_session_change': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'return_control_omitted_on_session_change': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_time_ms': {'median': 7200.0, 'min': 7200.0, 'max': 7200.0},
        'last_event_time_ms': {'median': 6880.0, 'min': 6880.0, 'max': 6880.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    's3_timeout_control_stuck': {
        'label': 'S3 타임아웃 뒤 shortTermAdjustment 제어 고착',
        'family': 'release',
        'expected_reasons': ['s3_timeout_control_stuck'],
        'expected_affected': ['RELEASE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 8000,
        'fault_end_ms': 8780,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RELEASE'],
        'extra_reasons': [],
        'reason_hist': {'s3_timeout_control_stuck': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'s3_timeout_control_stuck': 200},
        'first_detection_latency_ms': {'median': 700.0, 'min': 700.0, 'max': 700.0},
        'detection_latency_ms': {'median': 700.0, 'min': 700.0, 'max': 700.0},
        'recovery_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_time_ms': {'median': 9020.0, 'min': 9020.0, 'max': 9020.0},
        'last_event_time_ms': {'median': 8700.0, 'min': 8700.0, 'max': 8700.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'routine_duplicate_start_allowed': {
        'label': '이미 실행 중인 루틴 중복 start 수락',
        'family': 'state',
        'expected_reasons': ['routine_duplicate_start_allowed'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 9580,
        'fault_end_ms': 9740,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'routine_duplicate_start_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'routine_duplicate_start_allowed': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_time_ms': {'median': 10060.0, 'min': 10060.0, 'max': 10060.0},
        'last_event_time_ms': {'median': 9660.0, 'min': 9660.0, 'max': 9660.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_logged': {'median': 35.0, 'min': 35.0, 'max': 35.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'routine_stop_without_start_allowed': {
        'label': 'start 없이 stopRoutine 수락',
        'family': 'state',
        'expected_reasons': ['routine_stop_without_start_allowed'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 10620,
        'fault_end_ms': 10780,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'routine_stop_without_start_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'routine_stop_without_start_allowed': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 11000.0, 'min': 11000.0, 'max': 11000.0},
        'last_event_time_ms': {'median': 10700.0, 'min': 10700.0, 'max': 10700.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'routine_results_without_start_allowed': {
        'label': 'start 없이 requestRoutineResults 수락',
        'family': 'state',
        'expected_reasons': ['routine_results_without_start_allowed'],
        'expected_affected': ['STATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 11340,
        'fault_end_ms': 11500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'reason_hist': {'routine_results_without_start_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'routine_results_without_start_allowed': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 11720.0, 'min': 11720.0, 'max': 11720.0},
        'last_event_time_ms': {'median': 11420.0, 'min': 11420.0, 'max': 11420.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'routine_result_before_complete': {
        'label': '루틴 완료 전 requestRoutineResults 결과 반환',
        'family': 'timing',
        'expected_reasons': ['routine_result_before_complete'],
        'expected_affected': ['TIMING'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 10140,
        'fault_end_ms': 10300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TIMING'],
        'extra_reasons': [],
        'reason_hist': {'routine_result_before_complete': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'routine_result_before_complete': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_time_ms': {'median': 10620.0, 'min': 10620.0, 'max': 10620.0},
        'last_event_time_ms': {'median': 10220.0, 'min': 10220.0, 'max': 10220.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'invalid_length_accepted': {
        'label': '0x2F controlOptionRecord 길이 검사 누락',
        'family': 'length',
        'expected_reasons': ['invalid_length_accepted'],
        'expected_affected': ['LENGTH'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 11900,
        'fault_end_ms': 12380,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['LENGTH'],
        'extra_reasons': [],
        'reason_hist': {'invalid_length_accepted': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'invalid_length_accepted': 400},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 12600.0, 'min': 12600.0, 'max': 12600.0},
        'last_event_time_ms': {'median': 12300.0, 'min': 12300.0, 'max': 12300.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 36.0, 'min': 36.0, 'max': 36.0},
        'audit_logged': {'median': 36.0, 'min': 36.0, 'max': 36.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'subfunction_nrc_error': {
        'label': '지원하지 않는 서브펑션 NRC 매핑 오답(0x12→0x11)',
        'family': 'nrc',
        'expected_reasons': ['subfunction_nrc_error'],
        'expected_affected': ['NRC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 12620,
        'fault_end_ms': 13100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NRC'],
        'extra_reasons': [],
        'reason_hist': {'subfunction_nrc_error': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'subfunction_nrc_error': 400},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 13320.0, 'min': 13320.0, 'max': 13320.0},
        'last_event_time_ms': {'median': 13020.0, 'min': 13020.0, 'max': 13020.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
    'audit_log_drop_unobservable': {
        'label': '감사 로그 누락(의도된 한계)',
        'family': 'audit',
        'expected_reasons': [],
        'expected_affected': [],
        'detect_expected': False,
        'limitation': True,
        'fault_start_ms': 0,
        'fault_end_ms': 15420,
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
        'exchanges': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'io_requests': {'median': 39.0, 'min': 39.0, 'max': 39.0},
        'routine_requests': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'env_events': {'median': 17.0, 'min': 17.0, 'max': 17.0},
        'negative_responses': {'median': 26.0, 'min': 26.0, 'max': 26.0},
        'positive_responses': {'median': 133.0, 'min': 133.0, 'max': 133.0},
        'nrc_hist': {'18': 2, '19': 2, '34': 6, '36': 4, '51': 7, '53': 1, '127': 4},
        'rule_hist': {
            'invalid_key': 1,
            'invalid_length': 2,
            'precondition_battery': 1,
            'precondition_door': 1,
            'precondition_speed': 1,
            'routine_already_running': 1,
            'routine_not_complete': 2,
            'routine_not_running': 3,
            'routine_not_started': 1,
            'security_access_denied': 7,
            'session_not_supported': 4,
            'subfunction_not_supported': 2,
        },
        'checkpoints': {'median': 159.0, 'min': 159.0, 'max': 159.0},
        'audit_expected': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'audit_gap_total': 6800,
        'audit_dropped_trials': 200,
        'state_digest_end': '6d33d9de37f35cd6',
        'state_converged_end': True,
    },
}
TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 15,
    'limitation_scenarios': 1,
    'target_trials': 3000,
    'detected': 3000,
    'isolated': 3200,
    'recovered': 3200,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'control_trials': 3200,
    'control_false_alarms': 0,
    'exchanges': 508800,
    'io_requests': 124800,
    'routine_requests': 83200,
    'negative_responses': 83200,
    'positive_responses': 425600,
    'fault_events': 3400,
    'audit_gap': 6800,
    'audit_dropped_trials': 200,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.8721,
    'wilson95_upper_pct': 100.0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_wilson95_upper_pct': 0.1199,
    'normal_trials': 600,
    'normal_false_alarms': 0,
    'normal_wilson95_upper_pct': 0.6362,
}
TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'io_control_without_security',
    'seed': 14520471745613409841,
    'first_phase': {'t': 0, 'kind': 'phase', 'detail': 'nominal'},
    'first_req': {
        't': 0,
        'kind': 'req',
        'detail': 'nom:session_ext -> 5003 [POS:accepted]',
    },
    'first_env': {
        't': 0,
        'kind': 'env',
        'detail': 'env:nominal speed=0km/h, bat=12600mV, closed',
    },
    'first_fault': {
        't': 5360,
        'kind': 'fault',
        'detail': 'io_control_without_security',
    },
    'event_count': 188,
    'kinds': ['env', 'fault', 'phase', 'req'],
    'faults': [[5360, 'io_control_without_security']],
}
REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'io_control_without_security',
    'seed': 14520471745613409841,
    'digest': 'a376705e525cbc4520a4b313cf7e826b8ac191dcf6446daf8af0f203e8378fae',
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
    group = "model"

    policy = vec["policy"]
    _leaf_checks(checks, group, "model.policy", POLICY_CONTRACT, policy)
    _add(
        checks, group, "model.policy.service_count",
        "서비스 7종", 7, len(policy["services"]),
    )
    _add(
        checks, group, "model.policy.io_target_count",
        "0x2F 대상 2종", 2, len(policy["io_targets"]),
    )
    _add(
        checks, group, "model.policy.routine_count",
        "0x31 루틴 3종", 3, len(policy["routines"]),
    )
    _add(
        checks, group, "model.policy.level_order",
        "0x2F 대상 요구 레벨 [1, 2]",
        [1, 2],
        [t["required_level"] for t in policy["io_targets"]],
    )
    _add(
        checks, group, "model.policy.routine_levels",
        "루틴 요구 레벨 [1, 1, 2]",
        [1, 1, 2],
        [r["required_level"] for r in policy["routines"]],
    )
    _add(
        checks, group, "model.policy.routine_durations",
        "루틴 실행 시간 [240, 480, 320]",
        [240, 480, 320],
        [r["duration_ms"] for r in policy["routines"]],
    )
    _add(
        checks, group, "model.policy.s3_timeout",
        "S3 타임아웃 600 ms", S3_TIMEOUT_MS, policy["s3_timeout_ms"],
    )
    _add(
        checks, group, "model.policy.control_session",
        "0x2F·0x31 허용 세션 = extended", 3, policy["control_session"],
    )

    _leaf_checks(
        checks, group, "model.results", RESULTS_CONTRACT, vec["results"]
    )
    _leaf_checks(checks, group, "model.seeds", SEED_CONTRACT, vec["seeds"])
    _leaf_checks(
        checks, group, "model.phases", PHASES_CONTRACT, vec["phases"]
    )

    probes = vec["probe_vectors"]
    _add(
        checks, group, "model.probes.count",
        "표식 프로브 행 수", len(PROBE_CONTRACT), len(probes),
    )
    _add(
        checks, group, "model.probes.vector_count",
        "표식 프로브 수 = threshold vector_count",
        run["thresholds"]["vector_count"], len(probes),
    )
    for idx, exp in enumerate(PROBE_CONTRACT):
        act = probes[idx] if idx < len(probes) else {}
        _leaf_checks(checks, group, f"model.probes[{idx}]", exp, act)

    reasons = vec["reasons"]
    _add(
        checks, group, "model.reasons.count",
        "사유 키 수(센티널 포함)", len(REASONS_CONTRACT), len(reasons),
    )
    for key, pair in REASONS_CONTRACT.items():
        act = reasons.get(key, {})
        _add(
            checks, group, f"model.reasons.{key}.code",
            f"{key} 합성 결함 코드", pair[0], act.get("code"),
        )
        _add(
            checks, group, f"model.reasons.{key}.domain",
            f"{key} 영향 도메인", pair[1], act.get("domain"),
        )
        _add(
            checks, group, f"model.reasons.{key}.label_nonempty",
            f"{key} 라벨 비어 있지 않음", True,
            bool(act.get("label")),
        )
    _leaf_checks(
        checks, group, "model.reasons_by_domain",
        REASONS_BY_DOMAIN_CONTRACT, vec["reasons_by_domain"],
    )
    _add(
        checks, group, "model.reasons.domains_cover",
        "사유 도메인 ⊆ 감독관 도메인 8",
        True,
        set(FAULT_DOMAINS.values()) <= set(DOMAIN_ORDER),
    )
    _add(
        checks, group, "model.reasons.code_unique",
        "합성 결함 코드 16개 서로 다름",
        len(FAULT_CODES),
        len({fault_code_hex(k) for k in FAULT_CODES}),
    )
    _add(
        checks, group, "model.reasons.code_prefix",
        "모든 사유 코드가 EAxx",
        True,
        all(fault_code_hex(k).startswith("EA") for k in FAULT_CODES),
    )

    wilson = vec["wilson"]
    _leaf_checks(
        checks, group, "model.wilson", WILSON_CONTRACT, wilson
    )
    for key, (succ, total) in WILSON_INPUTS.items():
        lo, hi = M.wilson_interval_pct(succ, total)
        _add(
            checks, group, f"model.wilson.{key}.recompute",
            f"Wilson {key} 재계산", [lo, hi], wilson.get(key),
        )


# ── 정상 흐름 ────────────────────────────────────────────────────────────────


def _normal_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "normal"
    normal = run["normal"]
    _leaf_checks(checks, group, "normal", NORMAL_CONTRACT, normal)
    _leaf_checks(
        checks, group, "normal.nrc_hist_total",
        NORMAL_NRC_CONTRACT, normal.get("nrc_hist_total", {}),
    )
    _leaf_checks(
        checks, group, "normal.rule_hist_total",
        NORMAL_RULE_CONTRACT, normal.get("rule_hist_total", {}),
    )
    fams = normal.get("families", {})
    _add(
        checks, group, "normal.families.count", "정상 갈래 수",
        len(FAMILY_CONTRACT), len(fams),
    )
    for fam, exp in FAMILY_CONTRACT.items():
        act = fams.get(fam, {})
        _leaf_checks(checks, group, f"normal.families.{fam}", exp, act)
        _add(
            checks, group, f"normal.families.{fam}.phases",
            f"{fam} 실행 구간", list(exp["phases"]), act.get("phases"),
        )
        _add(
            checks, group, f"normal.families.{fam}.rate_zero",
            f"{fam} 오탐 0", 0, act.get("false_alarms"),
        )
    for key in (
        "exchanges_total",
        "io_requests_total",
        "routine_requests_total",
        "negative_responses_total",
        "positive_responses_total",
    ):
        fam_sum = sum(f[key] for f in fams.values())
        _add(
            checks, group, f"normal.recompute.{key}",
            f"갈래별 {key} 합 = 정상 합계", normal.get(key), fam_sum,
        )
    _add(
        checks, group, "normal.recompute.exchange_identity",
        "긍정 + 부정 = 교환",
        normal.get("exchanges_total"),
        normal.get("positive_responses_total", 0)
        + normal.get("negative_responses_total", 0),
    )
    _add(
        checks, group, "normal.trials_sum",
        "갈래 시행 합 = 정상 시행",
        normal.get("trials"), sum(f["trials"] for f in fams.values()),
    )
    _add(
        checks, group, "normal.wilson_zero",
        "정상 오탐 0 시행", True,
        normal.get("false_alarms") == 0,
    )
    lo, hi = M.wilson_interval_pct(
        int(normal.get("false_alarms", 0)), int(normal.get("trials", 0))
    )
    _add(
        checks, group, "normal.wilson_upper",
        "정상 Wilson 95 % 상한 = 재계산", hi,
        normal.get("wilson95_upper_pct"),
    )
    _add(
        checks, group, "normal.wilson_lower",
        "정상 Wilson 95 % 하한 = 재계산", lo,
        normal.get("wilson95_lower_pct"),
    )
    _add(
        checks, group, "normal.event_zero",
        "정상 이벤트 0", False, bool(normal.get("event_count_total")),
    )
    _add(
        checks, group, "normal.audit_gap_zero",
        "정상 감사 누락 0", 0, normal.get("audit_gap_total"),
    )


# ── 시나리오 ─────────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    scenarios = run["scenarios"]
    _add(
        checks, group, "scenario.order_len", "시나리오 목록 길이",
        len(SCENARIO_CONTRACT), len(run["scenario_order"]),
    )
    _add(
        checks, group, "scenario.order", "시나리오 목록 = 계약 순서",
        list(SCENARIO_CONTRACT), list(run["scenario_order"]),
    )
    for key, exp in SCENARIO_CONTRACT.items():
        act = scenarios.get(key, {})
        for field, exp_val in exp.items():
            _add(
                checks, group, f"scenario.{key}.{field}",
                f"{key}.{field}", exp_val, act.get(field),
            )
        _add(
            checks, group, f"scenario.{key}.description",
            f"{key} 설명 비어 있지 않음", True,
            bool(act.get("description")),
        )
        trials = int(act.get("trials", 0))
        detected = int(act.get("detected", 0))
        rate = act.get("detection_rate_pct")
        _add(
            checks, group, f"scenario.{key}.rate_recompute",
            f"{key} 탐지율 재계산",
            round(100.0 * detected / trials, 4) if trials else 0.0, rate,
        )
        lo, hi = M.wilson_interval_pct(detected, trials)
        _add(
            checks, group, f"scenario.{key}.wilson_lo",
            f"{key} Wilson 하한 재계산", lo, act.get("wilson95_lower_pct"),
        )
        _add(
            checks, group, f"scenario.{key}.wilson_hi",
            f"{key} Wilson 상한 재계산", hi, act.get("wilson95_upper_pct"),
        )
        _add(
            checks, group, f"scenario.{key}.extra_reasons_empty",
            f"{key} 기대 밖 사유 0", [], act.get("extra_reasons"),
        )
        _add(
            checks, group, f"scenario.{key}.isolation_full",
            f"{key} 격리·복구 전 시행",
            [trials, trials], [act.get("isolated"), act.get("recovered")],
        )
        hist_sum = sum(act.get("reason_hist", {}).values())
        _add(
            checks, group, f"scenario.{key}.hist_sum",
            f"{key} 사유 히스토그램 합 = 탐지 시행 수",
            detected if exp.get("expected_reasons") else 0, hist_sum,
        )
        _add(
            checks, group, f"scenario.{key}.domains_within",
            f"{key} 영향 도메인 ⊆ 기대 도메인", True,
            set(act.get("affected_domains", []))
            <= set(exp.get("expected_affected", [])),
        )
        _add(
            checks, group, f"scenario.{key}.state_converged",
            f"{key} 종료 상태 수렴", True,
            act.get("state_converged_end"),
        )
        if exp.get("limitation"):
            _add(
                checks, group, f"scenario.{key}.limitation_zero",
                f"{key} 한계 탐지 0", 0, detected,
            )
            _add(
                checks, group, f"scenario.{key}.audit_drop_seen",
                f"{key} 감사 누락 시행 = 전체 시행",
                trials, act.get("audit_dropped_trials"),
            )
            _add(
                checks, group, f"scenario.{key}.audit_gap_positive",
                f"{key} 감사 누락 합 > 0", True,
                int(act.get("audit_gap_total", 0)) > 0,
            )
            _add(
                checks, group, f"scenario.{key}.audit_logged_zero",
                f"{key} 감사 기록 0", 0,
                int((act.get("audit_logged") or {}).get("max", 1)),
            )
        else:
            _add(
                checks, group, f"scenario.{key}.detect_full",
                f"{key} 탐지 전 시행", trials, detected,
            )
            _add(
                checks, group, f"scenario.{key}.blameless",
                f"{key} 피해 도메인 1개", 1,
                len(act.get("affected_domains", [])),
            )
            _add(
                checks, group, f"scenario.{key}.audit_gap_zero",
                f"{key} 감사 누락 0", 0, act.get("audit_gap_total"),
            )


# ── 계약 ─────────────────────────────────────────────────────────────────────


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "contract"
    _add(
        checks, group, "contract.meta.title", "제목",
        META_CONTRACT["title"], run.get("title"),
    )
    _add(
        checks, group, "contract.meta.experiment", "실험 경로",
        META_CONTRACT["experiment"], run.get("experiment"),
    )
    _add(
        checks, group, "contract.meta.schema_version", "스키마 버전",
        META_CONTRACT["schema_version"], run.get("schema_version"),
    )
    _add(
        checks, group, "contract.meta.base_seed", "고정 시드",
        META_CONTRACT["base_seed"], run.get("base_seed"),
    )
    _add(
        checks, group, "contract.meta.scenario_order", "시나리오 순서",
        META_CONTRACT["scenario_order"], run.get("scenario_order"),
    )
    meta = META_CONTRACT["scenario_meta"]
    for key, exp in meta.items():
        act = run["scenarios"].get(key, {})
        for field in (
            "family",
            "fault_start_ms",
            "fault_end_ms",
            "expected_reasons",
            "expected_affected",
            "detect_expected",
            "limitation",
        ):
            _add(
                checks, group,
                f"contract.scenario_meta.{key}.{field}",
                f"시나리오 정의 {key}.{field}", exp[field],
                act.get(field),
            )
        _add(
            checks, group, f"contract.scenario_meta.{key}.window",
            f"{key} 결함 창 start < end", True,
            int(act.get("fault_start_ms", 0))
            < int(act.get("fault_end_ms", 0)),
        )
        _add(
            checks, group, f"contract.scenario_meta.{key}.window_within",
            f"{key} 결함 창이 시행 시간 안", True,
            0 <= int(act.get("fault_start_ms", -1))
            and int(act.get("fault_end_ms", -1)) <= M.SIM_END_MS,
        )

    _leaf_checks(
        checks, group, "contract.thresholds", THRESHOLD_CONTRACT,
        run.get("thresholds", {}),
    )
    _leaf_checks(
        checks, group, "contract.totals", TOTALS_CONTRACT,
        run.get("totals", {}),
    )
    tot = run.get("totals", {})
    _add(
        checks, group, "contract.totals.recompute.detected",
        "합계 탐지 = 목표 시나리오 시행",
        tot.get("target_trials"), tot.get("detected"),
    )
    _add(
        checks, group, "contract.totals.recompute.isolated",
        "합계 격리 = 전체 시행(탐지 + 한계)",
        tot.get("target_trials", 0) + tot.get("limitation_trials", 0),
        tot.get("isolated"),
    )
    _add(
        checks, group, "contract.totals.recompute.recovered",
        "합계 복구 = 전체 시행", tot.get("isolated"), tot.get("recovered"),
    )
    _add(
        checks, group, "contract.totals.recompute.control",
        "대조 오탐 0", 0, tot.get("control_false_alarms"),
    )
    _add(
        checks, group, "contract.totals.recompute.exchange_identity",
        "긍정 + 부정 = 교환", tot.get("exchanges"),
        tot.get("positive_responses", 0)
        + tot.get("negative_responses", 0),
    )
    _add(
        checks, group, "contract.totals.recompute.scenario_sum",
        "시나리오 탐지 합 = 합계 탐지", tot.get("detected"),
        sum(
            s["detected"] for s in run["scenarios"].values()
            if not s.get("limitation")
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.exchange_sum",
        "시나리오 교환 합 = 합계 교환", tot.get("exchanges"),
        sum(
            int(s["exchanges"]["max"] * s["trials"])
            for s in run["scenarios"].values()
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.io_request_sum",
        "시나리오 0x2F 요청 합 = 합계 0x2F 요청", tot.get("io_requests"),
        sum(
            int(s["io_requests"]["max"] * s["trials"])
            for s in run["scenarios"].values()
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.routine_request_sum",
        "시나리오 0x31 요청 합 = 합계 0x31 요청",
        tot.get("routine_requests"),
        sum(
            int(s["routine_requests"]["max"] * s["trials"])
            for s in run["scenarios"].values()
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.fault_event_sum",
        "시나리오 결함 이벤트 합 = 합계 이벤트", tot.get("fault_events"),
        sum(
            int(s["event_count"]["max"] * s["trials"])
            for s in run["scenarios"].values()
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.audit_gap_sum",
        "한계 시나리오 감사 누락 = 합계 감사 누락", tot.get("audit_gap"),
        int(
            run["scenarios"]["audit_log_drop_unobservable"]["audit_gap_total"]
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.reason_sum",
        "시나리오 사유 히스토그램 합 = 합계 탐지 + 한계 탐지 0",
        tot.get("detected") + tot.get("limitation_detected"),
        sum(
            sum(s["reason_hist"].values())
            for s in run["scenarios"].values()
        ),
    )
    errs = sorted(
        s.get("key") for s in run["scenarios"].values()
        if s.get("extra_reasons")
    )
    _add(
        checks, group, "contract.totals.recompute.extra_none",
        "기대 밖 사유 시나리오 0", [], errs,
    )

    tr = run["vectors"]["trace"]
    _add(
        checks, group, "contract.trace.scenario", "추적 시나리오",
        TRACE_CONTRACT["scenario"], tr.get("scenario"),
    )
    _add(
        checks, group, "contract.trace.seed", "추적 시드",
        TRACE_CONTRACT["seed"], tr.get("seed"),
    )
    _add(
        checks, group, "contract.trace.first_phase", "첫 이벤트(phase)",
        TRACE_CONTRACT["first_phase"], tr.get("first_phase"),
    )
    _add(
        checks, group, "contract.trace.first_req", "첫 요청",
        TRACE_CONTRACT["first_req"], tr.get("first_req"),
    )
    _add(
        checks, group, "contract.trace.first_env", "첫 환경 자극",
        TRACE_CONTRACT["first_env"], tr.get("first_env"),
    )
    _add(
        checks, group, "contract.trace.first_fault", "첫 결함 이벤트",
        TRACE_CONTRACT["first_fault"], tr.get("first_fault"),
    )
    _add(
        checks, group, "contract.trace.event_count", "추적 이벤트 수",
        TRACE_CONTRACT["event_count"], tr.get("event_count"),
    )
    _add(
        checks, group, "contract.trace.kinds", "추적 이벤트 종류",
        TRACE_CONTRACT["kinds"], tr.get("kinds"),
    )
    faults = [
        [ev["t"], ev["detail"]]
        for ev in tr.get("events", [])
        if ev.get("kind") == "fault"
    ]
    _add(
        checks, group, "contract.trace.faults", "추적 결함 이벤트 목록",
        TRACE_CONTRACT["faults"], faults,
    )
    _add(
        checks, group, "contract.trace.events_len",
        "추적 이벤트 배열 길이 = 카운트",
        TRACE_CONTRACT["event_count"], len(tr.get("events", [])),
    )
    _add(
        checks, group, "contract.trace.events_sorted",
        "추적 이벤트 시간순 정렬", True,
        [ev["t"] for ev in tr.get("events", [])]
        == sorted(ev["t"] for ev in tr.get("events", [])),
    )
    _add(
        checks, group, "contract.trace.fault_first",
        "첫 결함 이벤트가 first_fault 와 일치",
        TRACE_CONTRACT["first_fault"],
        next(
            (
                ev for ev in tr.get("events", [])
                if ev.get("kind") == "fault"
            ),
            None,
        ),
    )
    _add(
        checks, group, "contract.trace.first_fault_time",
        "첫 결함 시각 = 첫 결함 이벤트 t",
        TRACE_CONTRACT["first_fault"]["t"],
        int(faults[0][0]) if faults else -1,
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "replay"
    vec = run["vectors"]
    rp = vec["replay"]
    _add(
        checks, group, "replay.equal", "같은 시드 두 번 실행 결과 동일",
        True, rp.get("equal"),
    )
    _add(
        checks, group, "replay.digest_a", "재현 다이제스트 A",
        REPLAY_CONTRACT["digest"], rp.get("digest_a"),
    )
    _add(
        checks, group, "replay.digest_b", "재현 다이제스트 B",
        REPLAY_CONTRACT["digest"], rp.get("digest_b"),
    )
    _add(
        checks, group, "replay.both_equal", "두 다이제스트 일치",
        True, rp.get("digest_a") == rp.get("digest_b"),
    )
    _add(
        checks, group, "replay.scenario", "재현 대상 시나리오",
        REPLAY_CONTRACT["scenario"], rp.get("scenario"),
    )
    _add(
        checks, group, "replay.seed", "재현 시드",
        REPLAY_CONTRACT["seed"], rp.get("seed"),
    )
    _add(
        checks, group, "replay.seed_matches_trial_seed",
        "재현 시드 = 시행 0 시드",
        M._trial_seed(BASE_SEED, 0, 0), rp.get("seed"),
    )
    _add(
        checks, group, "replay.scenario_is_first", "재현 대상 = 첫 시나리오",
        True, rp.get("scenario") == M.SCENARIO_ORDER[0],
    )
    tr = vec["trace"]
    _add(
        checks, group, "replay.trace_seed", "추적 시드 = 재현 시드",
        rp.get("seed"), tr.get("seed"),
    )
    _add(
        checks, group, "replay.trace_event_count_pos",
        "추적 이벤트 > 0", True, int(tr.get("event_count", 0)) > 0,
    )
    scenarios = run["scenarios"]
    for key in SCENARIO_CONTRACT:
        s = scenarios.get(key, {})
        _add(
            checks, group, f"replay.{key}.trials",
            f"{key} 시행 수 = {DEFAULT_TRIALS}",
            DEFAULT_TRIALS, s.get("trials"),
        )
        _add(
            checks, group, f"replay.{key}.control_trials",
            f"{key} 대조 시행 수 = {DEFAULT_TRIALS}",
            DEFAULT_TRIALS, s.get("control_trials"),
        )
        _add(
            checks, group, f"replay.{key}.reason_sum",
            f"{key} 사유 히스토그램 합 = 탐지 시행 수",
            s.get("detected") if s.get("expected_reasons") else 0,
            sum(s.get("reason_hist", {}).values()),
        )
        _add(
            checks, group, f"replay.{key}.control_zero",
            f"{key} 대조 오탐 0", 0, s.get("control_false_alarms"),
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
        "### 차량 SW QA #20 — UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제",
        (
            f"0x2F·0x31 보안 레벨·조건 매트릭스 결함 주입 게이트 — "
            f"{summary['verdict']} ({summary['passed']}/{summary['total']})"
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
        f"{n['wilson95_upper_pct']} %) · 교환 {n['exchanges_total']:,} · "
        f"0x2F {n['io_requests_total']:,} · 0x31 "
        f"{n['routine_requests_total']:,}"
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
        description="차량 SW QA #20 0x2F·0x31 보안 레벨 게이트"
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
        "experiment": "vehicle_sw/uds_io_routine",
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
