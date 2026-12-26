"""차량 SW QA #15 게이트 — UDS 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머.

`security_sim.run_experiment()` 결과(run.json)를 입력으로 프로토콜 벡터(합성 시드·키
파생 5쌍 · 시드-키 교환 스크립트 26단계 · 잠금 타이머 경계 9990/10000 ms · S3 경계
4990/5000 ms · 세션 전환 8행 · NRC 매핑 14항목 · 결함 코드 5종 · Wilson 구간), 정상
흐름 3갈래, 시나리오 14종(13 탐지·복구 + 한계 1종)의 탐지·격리·복구·지연, 정확한
골든 계약, 같은 시드 재현을 채점하고 `gate.json` 과 텍스트 요약을 남긴다. 하나라도
깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/uds_security_access/gate_udssecurity15.py \\
        --json reports/vehicle-sw-udssecurity15/run.json \\
        --gate-json reports/vehicle-sw-udssecurity15/gate.json \\
        --txt reports/vehicle-sw-udssecurity15/gate-run.txt
    python3 experiments/vehicle_sw/uds_security_access/gate_udssecurity15.py \\
        --from-json reports/vehicle-sw-udssecurity15/run.json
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

from experiments.vehicle_sw.uds_security_access import security_sim as M
from experiments.vehicle_sw.uds_security_access.uds_security import (
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    Session,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-udssecurity15" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-udssecurity15" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-udssecurity15" / "gate-run.txt"

# @@GOLDEN_BLOCK_BEGIN@@
VECTOR_CONTRACT: dict[str, Any] = {
    'keys': {
        'seed_12345678_L1': 'E4A81F17',
        'seed_12345678_L2': 'B50BE853',
        'seed_00000001_L1': 'FE83239E',
        'seed_FFFFFFFF_L2': 'C03B15EA',
        'wrong_key_of_seed_12345678_L1': '1B57E0E8',
    },
    'script': {
        'trace': [
            {
                'step': 'req_seed_default',
                'tuple': [False, 127, 1, [], 0, False],
            },
            {
                'step': 'session_extended',
                'tuple': [True, None, 3, [], 0, False],
            },
            {
                'step': 'seed_l1',
                'tuple': [True, None, 3, [], 0, False],
            },
            {
                'step': 'key_l1_ok',
                'tuple': [True, None, 3, [1], 0, False],
            },
            {
                'step': 'write_l1_ok',
                'tuple': [True, None, 3, [1], 0, False],
            },
            {
                'step': 'seed_l1_already_unlocked',
                'tuple': [True, None, 3, [1], 0, False],
            },
            {
                'step': 'session_programming',
                'tuple': [True, None, 2, [], 0, False],
            },
            {
                'step': 'write_programming_locked',
                'tuple': [False, 51, 2, [], 0, False],
            },
            {
                'step': 'seed_l2_in_programming',
                'tuple': [True, None, 2, [], 0, False],
            },
            {
                'step': 'key_l2_ok',
                'tuple': [True, None, 2, [2], 0, False],
            },
            {
                'step': 'write_l2_ok',
                'tuple': [True, None, 2, [2], 0, False],
            },
            {
                'step': 'session_extended_reset',
                'tuple': [True, None, 3, [], 0, False],
            },
            {
                'step': 'session_programming_denied',
                'tuple': [False, 34, 3, [], 0, False],
            },
            {
                'step': 'send_key_no_seed',
                'tuple': [False, 36, 3, [], 0, False],
            },
            {
                'step': 'bad_subfunction',
                'tuple': [False, 18, 3, [], 0, False],
            },
            {
                'step': 'bad_length_seed',
                'tuple': [False, 19, 3, [], 0, False],
            },
            {
                'step': 'bad_length_key',
                'tuple': [False, 19, 3, [], 0, False],
            },
            {
                'step': 'seed_l2_in_extended',
                'tuple': [False, 126, 3, [], 0, False],
            },
            {
                'step': 'seed_l1_3',
                'tuple': [True, None, 3, [], 0, False],
            },
            {
                'step': 'key_wrong_1',
                'tuple': [False, 53, 3, [], 1, False],
            },
            {
                'step': 'seed_l1_4',
                'tuple': [True, None, 3, [], 1, False],
            },
            {
                'step': 'key_l1_ok_again',
                'tuple': [True, None, 3, [1], 0, False],
            },
            {
                'step': 'tester_present',
                'tuple': [True, None, 3, [1], 0, False],
            },
            {
                'step': 'unknown_service',
                'tuple': [False, 17, 3, [1], 0, False],
            },
            {
                'step': 'session_default',
                'tuple': [True, None, 1, [], 0, False],
            },
            {
                'step': 'write_default',
                'tuple': [False, 127, 1, [], 0, False],
            },
        ],
        'seeds': ['E3888852', 'B9554C78', '0E403BB1', '6CD6549A'],
        'final': {
            'seed_default_nrc': 127,
            'last_request_default_nrc': 127,
            'unlocked': [],
            'writes': 2,
            'seed_issues': 4,
            'unlock_count': 3,
        },
    },
    'delay': {
        'wrong_nrcs': [53, 53, 54],
        'exceed_at_ms': 600,
        'expiry': 10600,
        'expiry_minus_exceed': 10000,
        'before_expiry_nrc': 55,
        'counter_before_expiry': 3,
        'delay_active_before_expiry': True,
        'expiry_event_fired': True,
        'after_expiry_positive': True,
        'after_expiry_counter': 0,
        'after_expiry_seed_nonzero': True,
        'boot_reset_positive': True,
        'boot_event_fired': True,
        'boot_exceed_at_ms': 600,
        'boot_after_nrc': 55,
        'boot_delay_expiry': 10600,
    },
    's3': {
        'state_5190': {
            'session': 3,
            'unlocked': [1],
        },
        'state_5200': {
            'session': 1,
            'unlocked': [],
            'pending': [],
        },
        's3_timeout_ms': 5000,
        'keepalive_7990_session': 3,
        'keepalive_8000_session': 1,
        'default_session_after_9000': 1,
    },
    'session_table': [
        {
            'from': 1,
            'unlocked': [],
            'sub': 3,
            'positive': True,
            'nrc': None,
            'session_after': 3,
            'unlocked_after': [],
            'pending_after': [],
        },
        {
            'from': 1,
            'unlocked': [],
            'sub': 2,
            'positive': False,
            'nrc': 34,
            'session_after': 1,
            'unlocked_after': [],
            'pending_after': [1],
        },
        {
            'from': 1,
            'unlocked': [],
            'sub': 1,
            'positive': True,
            'nrc': None,
            'session_after': 1,
            'unlocked_after': [],
            'pending_after': [],
        },
        {
            'from': 3,
            'unlocked': [1],
            'sub': 2,
            'positive': True,
            'nrc': None,
            'session_after': 2,
            'unlocked_after': [],
            'pending_after': [],
        },
        {
            'from': 3,
            'unlocked': [],
            'sub': 2,
            'positive': False,
            'nrc': 34,
            'session_after': 3,
            'unlocked_after': [],
            'pending_after': [1],
        },
        {
            'from': 2,
            'unlocked': [],
            'sub': 3,
            'positive': True,
            'nrc': None,
            'session_after': 3,
            'unlocked_after': [],
            'pending_after': [],
        },
        {
            'from': 3,
            'unlocked': [1, 2],
            'sub': 1,
            'positive': True,
            'nrc': None,
            'session_after': 1,
            'unlocked_after': [],
            'pending_after': [],
        },
        {
            'from': 2,
            'unlocked': [2],
            'sub': 2,
            'positive': False,
            'nrc': 34,
            'session_after': 2,
            'unlocked_after': [2],
            'pending_after': [1],
        },
    ],
    'nrc': {
        'service_not_supported': 17,
        'service_not_supported_in_session': 127,
        'subfunction_not_supported': 18,
        'incorrect_length_seed': 19,
        'incorrect_length_key': 19,
        'conditions_not_correct': 34,
        'request_sequence_error': 36,
        'subfunction_not_supported_in_session': 126,
        'security_access_denied': 51,
        'invalid_key': 53,
        'request_out_of_range': 49,
        'exceed_number_of_attempts': 54,
        'attempt_nrc_sequence': [53, 53, 54],
        'required_time_delay_not_expired': 55,
    },
    'fault_codes': {
        'unauthorized_session': 'E511',
        'key_verify_bypass': 'E523',
        'delay_timer_early_release': 'E533',
        's3_timeout_not_reverted': 'E541',
        'nrc_mapping_error': 'E551',
    },
    'wilson': {
        'zero_n600': [0.0, 0.6362],
        'zero_n200': [0.0, 1.8845],
        'full_n200': [98.1155, 100.0],
        'n180_n200': [85.0594, 93.433],
        'zero_n2800': [0.0, 0.137],
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'tick_ms': 10,
    'sim_end_ms': 19000,
    's3_timeout_ms': 5000,
    'delay_timer_ms': 10000,
    'early_release_ms': 1000,
    'boot_ms': 100,
    'max_attempts': 3,
    'anomaly_latch_ms': 300,
    'fault_start_ms': 0,
    'did_calibration': 4660,
    'write_data_len': 8,
    'fixed_seed': '5A5A5A5A',
    'dummy_key': 'DEADBEEF',
    'domain_count': 5,
    'scenario_count': 14,
    'subfunctions': [1, 2, 3, 4],
    'nrc_codes': [17, 18, 19, 34, 36, 49, 51, 53, 54, 55, 126, 127],
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'exchanges_total': 21600,
    'positives_total': 13800,
    'writes_accepted_total': 2000,
    'unlocks_total': 2000,
    'seed_issues_total': 3400,
    'resets_total': 400,
    'boots_total': 400,
    's3_reverts_total': 600,
    'reasons': [],
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_full_diagnostic_flow': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 9600,
        'exchanges_per_trial': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'positives_total': 6600,
        'nrc_hist_total': {
            '22': 200,
            '24': 400,
            '33': 600,
            '35': 400,
            '36': 200,
            '37': 600,
            '7F': 600,
        },
        'writes_accepted_total': 1000,
        'unlocks_total': 1000,
        'seed_issues_total': 1600,
        'resets_total': 200,
        'boots_total': 200,
        's3_reverts_total': 200,
        'final_sessions': [1],
        'final_unlocked': [[]],
        'final_delay_active': [False],
        'final_attempt_counter': [0],
        'final_did_hex': ['0102030405060708'],
    },
    'normal_nrc_edge_cases': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 7000,
        'exchanges_per_trial': {
            'median': 35.0,
            'min': 35.0,
            'max': 35.0,
        },
        'positives_total': 3400,
        'nrc_hist_total': {
            '11': 200,
            '12': 800,
            '13': 800,
            '22': 200,
            '24': 200,
            '31': 200,
            '33': 400,
            '35': 200,
            '7E': 200,
            '7F': 400,
        },
        'writes_accepted_total': 600,
        'unlocks_total': 600,
        'seed_issues_total': 800,
        'resets_total': 0,
        'boots_total': 0,
        's3_reverts_total': 200,
        'final_sessions': [1],
        'final_unlocked': [[]],
        'final_delay_active': [False],
        'final_attempt_counter': [0],
        'final_did_hex': ['0102030405060708'],
    },
    'normal_keepalive_and_nvm_cycle': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 5000,
        'exchanges_per_trial': {
            'median': 25.0,
            'min': 25.0,
            'max': 25.0,
        },
        'positives_total': 3800,
        'nrc_hist_total': {
            '35': 400,
            '36': 200,
            '37': 600,
        },
        'writes_accepted_total': 400,
        'unlocks_total': 400,
        'seed_issues_total': 1000,
        'resets_total': 200,
        'boots_total': 200,
        's3_reverts_total': 200,
        'final_sessions': [1],
        'final_unlocked': [[]],
        'final_delay_active': [False],
        'final_attempt_counter': [0],
        'final_did_hex': ['0102030405060708'],
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'unauthorized_programming_session': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['ACCESS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1000.0,
            'min': 1000.0,
            'max': 1000.0,
        },
        'detection_latency_ms': {
            'median': 1000.0,
            'min': 1000.0,
            'max': 1000.0,
        },
        'recovery_latency_ms': {
            'median': 1600.0,
            'min': 1600.0,
            'max': 1600.0,
        },
        'recovery_time_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'last_event_time_ms': {
            'median': 1000.0,
            'min': 1000.0,
            'max': 1000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'unauthorized_session': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'unauthorized_session': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'protected_write_without_unlock': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['ACCESS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1100.0,
            'min': 1100.0,
            'max': 1100.0,
        },
        'detection_latency_ms': {
            'median': 1100.0,
            'min': 1100.0,
            'max': 1100.0,
        },
        'recovery_latency_ms': {
            'median': 1500.0,
            'min': 1500.0,
            'max': 1500.0,
        },
        'recovery_time_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'last_event_time_ms': {
            'median': 1100.0,
            'min': 1100.0,
            'max': 1100.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'unauthorized_service': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'unauthorized_service': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'seed_fixed_constant': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AUTH'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1200.0,
            'min': 1200.0,
            'max': 1200.0,
        },
        'detection_latency_ms': {
            'median': 1200.0,
            'min': 1200.0,
            'max': 1200.0,
        },
        'recovery_latency_ms': {
            'median': 1000.0,
            'min': 1000.0,
            'max': 1000.0,
        },
        'recovery_time_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'last_event_time_ms': {
            'median': 1600.0,
            'min': 1600.0,
            'max': 1600.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'seed_reuse': 200,
        },
        'event_count': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'fault_counts_total': {
            'seed_reuse': 600,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'seed_replay_accepted': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AUTH'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1050.0,
            'min': 1050.0,
            'max': 1050.0,
        },
        'detection_latency_ms': {
            'median': 1050.0,
            'min': 1050.0,
            'max': 1050.0,
        },
        'recovery_latency_ms': {
            'median': 450.0,
            'min': 450.0,
            'max': 450.0,
        },
        'recovery_time_ms': {
            'median': 18800.0,
            'min': 18800.0,
            'max': 18800.0,
        },
        'last_event_time_ms': {
            'median': 18350.0,
            'min': 18350.0,
            'max': 18350.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'seed_replay_accepted': 200,
        },
        'event_count': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'fault_counts_total': {
            'seed_replay_accepted': 400,
        },
        'exchanges': {
            'median': 46.0,
            'min': 46.0,
            'max': 46.0,
        },
        'writes_accepted': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'unlocks': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'seed_issues': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'key_verify_bypass': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AUTH'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 200.0,
            'min': 200.0,
            'max': 200.0,
        },
        'detection_latency_ms': {
            'median': 200.0,
            'min': 200.0,
            'max': 200.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 500.0,
            'min': 500.0,
            'max': 500.0,
        },
        'last_event_time_ms': {
            'median': 200.0,
            'min': 200.0,
            'max': 200.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'key_verify_bypass': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'key_verify_bypass': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'attempt_counter_not_incremented': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['LOCKOUT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1300.0,
            'min': 1300.0,
            'max': 1300.0,
        },
        'detection_latency_ms': {
            'median': 1300.0,
            'min': 1300.0,
            'max': 1300.0,
        },
        'recovery_latency_ms': {
            'median': 10400.0,
            'min': 10400.0,
            'max': 10400.0,
        },
        'recovery_time_ms': {
            'median': 12100.0,
            'min': 12100.0,
            'max': 12100.0,
        },
        'last_event_time_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'attempt_counter_not_incremented': 200,
        },
        'event_count': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'fault_counts_total': {
            'attempt_counter_not_incremented': 600,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 11.0,
            'min': 11.0,
            'max': 11.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'attempt_counter_reset_on_request': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['LOCKOUT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1400.0,
            'min': 1400.0,
            'max': 1400.0,
        },
        'detection_latency_ms': {
            'median': 1400.0,
            'min': 1400.0,
            'max': 1400.0,
        },
        'recovery_latency_ms': {
            'median': 10500.0,
            'min': 10500.0,
            'max': 10500.0,
        },
        'recovery_time_ms': {
            'median': 12100.0,
            'min': 12100.0,
            'max': 12100.0,
        },
        'last_event_time_ms': {
            'median': 1600.0,
            'min': 1600.0,
            'max': 1600.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'attempt_counter_reset_early': 200,
        },
        'event_count': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'fault_counts_total': {
            'attempt_counter_reset_early': 400,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 11.0,
            'min': 11.0,
            'max': 11.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'delay_timer_early_release': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['LOCKOUT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 2800.0,
            'min': 2800.0,
            'max': 2800.0,
        },
        'detection_latency_ms': {
            'median': 2800.0,
            'min': 2800.0,
            'max': 2800.0,
        },
        'recovery_latency_ms': {
            'median': 1100.0,
            'min': 1100.0,
            'max': 1100.0,
        },
        'recovery_time_ms': {
            'median': 12100.0,
            'min': 12100.0,
            'max': 12100.0,
        },
        'last_event_time_ms': {
            'median': 11000.0,
            'min': 11000.0,
            'max': 11000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'delay_timer_early_release': 200,
        },
        'event_count': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'fault_counts_total': {
            'delay_timer_early_release': 400,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 10.0,
            'min': 10.0,
            'max': 10.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'delay_timer_not_started': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['LOCKOUT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'detection_latency_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'recovery_latency_ms': {
            'median': 10400.0,
            'min': 10400.0,
            'max': 10400.0,
        },
        'recovery_time_ms': {
            'median': 12100.0,
            'min': 12100.0,
            'max': 12100.0,
        },
        'last_event_time_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'delay_timer_missing': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'delay_timer_missing': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 11.0,
            'min': 11.0,
            'max': 11.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'boot_delay_missing': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['LOCKOUT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'detection_latency_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'recovery_latency_ms': {
            'median': 9500.0,
            'min': 9500.0,
            'max': 9500.0,
        },
        'recovery_time_ms': {
            'median': 12100.0,
            'min': 12100.0,
            'max': 12100.0,
        },
        'last_event_time_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'boot_delay_missing': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'boot_delay_missing': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 10.0,
            'min': 10.0,
            'max': 10.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    's3_timeout_not_reverted': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['SESSION'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 17200.0,
            'min': 17200.0,
            'max': 17200.0,
        },
        'detection_latency_ms': {
            'median': 17200.0,
            'min': 17200.0,
            'max': 17200.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 17500.0,
            'min': 17500.0,
            'max': 17500.0,
        },
        'last_event_time_ms': {
            'median': 17200.0,
            'min': 17200.0,
            'max': 17200.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            's3_timeout_not_reverted': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            's3_timeout_not_reverted': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'security_not_reset_on_session_change': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['ACCESS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 500.0,
            'min': 500.0,
            'max': 500.0,
        },
        'detection_latency_ms': {
            'median': 500.0,
            'min': 500.0,
            'max': 500.0,
        },
        'recovery_latency_ms': {
            'median': 400.0,
            'min': 400.0,
            'max': 400.0,
        },
        'recovery_time_ms': {
            'median': 900.0,
            'min': 900.0,
            'max': 900.0,
        },
        'last_event_time_ms': {
            'median': 500.0,
            'min': 500.0,
            'max': 500.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'security_not_reset_on_session_change': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'security_not_reset_on_session_change': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'nrc_mapping_error': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['NRC'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'detection_latency_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'recovery_latency_ms': {
            'median': 900.0,
            'min': 900.0,
            'max': 900.0,
        },
        'recovery_time_ms': {
            'median': 2600.0,
            'min': 2600.0,
            'max': 2600.0,
        },
        'last_event_time_ms': {
            'median': 1700.0,
            'min': 1700.0,
            'max': 1700.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'nrc_mapping_error': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'nrc_mapping_error': 200,
        },
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
    'seed_low_entropy_weak_prng': {
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': [],
        'blast_radius': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'first_detection_latency_ms': None,
        'detection_latency_ms': None,
        'recovery_latency_ms': None,
        'recovery_time_ms': None,
        'last_event_time_ms': None,
        'extra_reasons': [],
        'reason_hist': {},
        'event_count': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'fault_counts_total': {},
        'exchanges': {
            'median': 48.0,
            'min': 48.0,
            'max': 48.0,
        },
        'writes_accepted': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'unlocks': {
            'median': 5.0,
            'min': 5.0,
            'max': 5.0,
        },
        'seed_issues': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'resets': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'boots': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        's3_reverts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'delay_expiries': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_sessions': [1],
        'final_unlocked': [[]],
    },
}
TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 13,
    'limitation_scenarios': 1,
    'target_trials': 2600,
    'detected': 2600,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.8525,
    'isolated': 2600,
    'recovered': 2600,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_trials': 2800,
    'control_false_alarms': 0,
    'control_wilson95_upper_pct': 0.137,
    'normal_trials': 600,
    'normal_false_alarms': 0,
    'normal_wilson95_upper_pct': 0.6362,
    'fault_events': 4000,
    'writes_accepted': 14400,
    'unlocks': 14200,
    's3_reverts': 2800,
    'boots': 2800,
}
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #15: UDS SecurityAccess 세션·잠금 타이머',
    'experiment': 'vehicle_sw/uds_security_access',
    'schema_version': 1,
    'base_seed': 20261238,
    'scenario_order': [
        'unauthorized_programming_session',
        'protected_write_without_unlock',
        'seed_fixed_constant',
        'seed_replay_accepted',
        'key_verify_bypass',
        'attempt_counter_not_incremented',
        'attempt_counter_reset_on_request',
        'delay_timer_early_release',
        'delay_timer_not_started',
        'boot_delay_missing',
        's3_timeout_not_reverted',
        'security_not_reset_on_session_change',
        'nrc_mapping_error',
        'seed_low_entropy_weak_prng',
    ],
    'scenario_meta': {
        'unauthorized_programming_session': {
            'family': 'access_control',
            'fault_start_ms': 0,
            'fault_end_ms': 1100,
            'expected_reasons': ['unauthorized_session'],
            'expected_affected': ['ACCESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'protected_write_without_unlock': {
            'family': 'access_control',
            'fault_start_ms': 0,
            'fault_end_ms': 1200,
            'expected_reasons': ['unauthorized_service'],
            'expected_affected': ['ACCESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'seed_fixed_constant': {
            'family': 'seed_key',
            'fault_start_ms': 0,
            'fault_end_ms': 11700,
            'expected_reasons': ['seed_reuse'],
            'expected_affected': ['AUTH'],
            'detect_expected': True,
            'limitation': False,
        },
        'seed_replay_accepted': {
            'family': 'seed_key',
            'fault_start_ms': 0,
            'fault_end_ms': 18400,
            'expected_reasons': ['seed_replay_accepted'],
            'expected_affected': ['AUTH'],
            'detect_expected': True,
            'limitation': False,
        },
        'key_verify_bypass': {
            'family': 'seed_key',
            'fault_start_ms': 0,
            'fault_end_ms': 250,
            'expected_reasons': ['key_verify_bypass'],
            'expected_affected': ['AUTH'],
            'detect_expected': True,
            'limitation': False,
        },
        'attempt_counter_not_incremented': {
            'family': 'lockout_timer',
            'fault_start_ms': 0,
            'fault_end_ms': 1800,
            'expected_reasons': ['attempt_counter_not_incremented'],
            'expected_affected': ['LOCKOUT'],
            'detect_expected': True,
            'limitation': False,
        },
        'attempt_counter_reset_on_request': {
            'family': 'lockout_timer',
            'fault_start_ms': 0,
            'fault_end_ms': 1800,
            'expected_reasons': ['attempt_counter_reset_early'],
            'expected_affected': ['LOCKOUT'],
            'detect_expected': True,
            'limitation': False,
        },
        'delay_timer_early_release': {
            'family': 'lockout_timer',
            'fault_start_ms': 0,
            'fault_end_ms': 2800,
            'expected_reasons': ['delay_timer_early_release'],
            'expected_affected': ['LOCKOUT'],
            'detect_expected': True,
            'limitation': False,
        },
        'delay_timer_not_started': {
            'family': 'lockout_timer',
            'fault_start_ms': 0,
            'fault_end_ms': 1750,
            'expected_reasons': ['delay_timer_missing'],
            'expected_affected': ['LOCKOUT'],
            'detect_expected': True,
            'limitation': False,
        },
        'boot_delay_missing': {
            'family': 'lockout_timer',
            'fault_start_ms': 0,
            'fault_end_ms': 2700,
            'expected_reasons': ['boot_delay_missing'],
            'expected_affected': ['LOCKOUT'],
            'detect_expected': True,
            'limitation': False,
        },
        's3_timeout_not_reverted': {
            'family': 'session_state',
            'fault_start_ms': 0,
            'fault_end_ms': 17300,
            'expected_reasons': ['s3_timeout_not_reverted'],
            'expected_affected': ['SESSION'],
            'detect_expected': True,
            'limitation': False,
        },
        'security_not_reset_on_session_change': {
            'family': 'session_state',
            'fault_start_ms': 0,
            'fault_end_ms': 550,
            'expected_reasons': ['security_not_reset_on_session_change'],
            'expected_affected': ['ACCESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'nrc_mapping_error': {
            'family': 'nrc_mapping',
            'fault_start_ms': 0,
            'fault_end_ms': 1750,
            'expected_reasons': ['nrc_mapping_error'],
            'expected_affected': ['NRC'],
            'detect_expected': True,
            'limitation': False,
        },
        'seed_low_entropy_weak_prng': {
            'family': 'limitation',
            'fault_start_ms': 0,
            'fault_end_ms': 19000,
            'expected_reasons': ['seed_reuse'],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'unauthorized_programming_session',
    'seed': 20261298824217,
    'first_fault': {
        't': 1000,
        'kind': 'fault',
        'detail': 'unauthorized_session',
    },
    'first_boot': {
        't': 2600,
        'kind': 'boot',
        'detail': 'reboot',
    },
    'event_count': 52,
    'kinds': ['boot', 'exchange', 'fault', 'transition'],
    'exchange_count': 48,
    'faults': [[1000, 'unauthorized_session']],
    'transitions': [[2600, 'reboot'], [11700, 'delay_expired'], [17200, 's3_revert']],
    'first_exchange': '10 03 -> 50 03',
    'last_exchange': '27 01 -> 7F 27 7F',
}
REPLAY_CONTRACT: dict[str, Any] = {
    'digest': '4c49e4acb437956eea097db67b7c5c8749ab980f0b27afc4892b1cd39c86323a',
    'scenario': 'unauthorized_programming_session',
    'seed': 20261298824217,
    'target_trials': 2600,
    'detected': 2600,
    'limitation_detected': 0,
    'detection_rate_pct': 100.0,
    'isolated': 2600,
    'recovered': 2600,
    'target_reason_count': 13,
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
            _leaf_checks(checks, group, f"{prefix}.{key}", expected[key], child)
        return
    _add(checks, group, prefix, f"{prefix} = {expected}", expected, actual)


def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    thresholds = run["thresholds"]
    for key, value in THRESHOLD_CONTRACT.items():
        _add(
            checks,
            "model",
            f"threshold.{key}",
            f"임계 {key} = {value}",
            value,
            thresholds.get(key),
        )

    vec = run["vectors"]
    for section in ("keys", "delay", "s3", "nrc", "fault_codes", "wilson"):
        _leaf_checks(
            checks, "model", section, VECTOR_CONTRACT[section], vec[section]
        )

    script_expected = VECTOR_CONTRACT["script"]
    script_actual = vec["script"]
    for key in ("seeds", "final"):
        _leaf_checks(
            checks, "model", f"script.{key}", script_expected[key],
            script_actual[key],
        )
    steps = script_actual["trace"]
    for expected in script_expected["trace"]:
        step_name = expected["step"]
        found = next((s for s in steps if s["step"] == step_name), None)
        actual_tuple = found["tuple"] if found is not None else None
        _add(
            checks,
            "model",
            f"script.trace.{step_name}",
            f"스크립트 단계 {step_name} (긍정·NRC·세션·해제·카운터·잠금)",
            expected["tuple"],
            actual_tuple,
        )
    _add(
        checks,
        "model",
        "script.trace_steps",
        "스크립트 단계 수",
        len(script_expected["trace"]),
        len(steps),
    )

    table_expected = VECTOR_CONTRACT["session_table"]
    table_actual = vec["session_table"]
    _add(
        checks,
        "model",
        "session_table.len",
        "세션 전환 표 행 수",
        len(table_expected),
        len(table_actual),
    )
    for idx, expected in enumerate(table_expected):
        actual = table_actual[idx] if idx < len(table_actual) else None
        _add(
            checks,
            "model",
            f"session_table.{idx}",
            f"세션 전환 {expected['from']}→{expected['sub']} "
            f"(해제 {expected['unlocked']})",
            expected,
            actual,
        )


def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run["normal"]
    for key, expected in NORMAL_CONTRACT.items():
        _add(
            checks,
            "normal",
            f"normal.{key}",
            f"정상 3갈래 {key} = {expected}",
            expected,
            normal.get(key),
        )
    families = normal["families"]
    for family, fields in FAMILY_CONTRACT.items():
        fam = families.get(family)
        for key, expected in fields.items():
            actual = fam.get(key) if isinstance(fam, dict) else None
            _add(
                checks,
                "normal",
                f"family.{family}.{key}",
                f"{family} {key} = {expected}",
                expected,
                actual,
            )
    for family in M.NORMAL_FAMILIES:
        fam = families.get(family)
        if not isinstance(fam, dict):
            _add(
                checks,
                "normal",
                f"family.{family}.present",
                f"{family} 존재",
                True,
                False,
            )
            continue
        _add(
            checks,
            "normal",
            f"family.{family}.zero_false_alarms",
            f"{family} 오탐 0",
            0,
            fam.get("false_alarms"),
        )
        _add(
            checks,
            "normal",
            f"family.{family}.ends_default_locked",
            f"{family} 종료 세션 Default·잠금",
            {
                "final_sessions": [int(Session.DEFAULT)],
                "final_unlocked": [[]],
                "final_delay_active": [False],
                "final_attempt_counter": [0],
            },
            {
                "final_sessions": fam.get("final_sessions"),
                "final_unlocked": fam.get("final_unlocked"),
                "final_delay_active": fam.get("final_delay_active"),
                "final_attempt_counter": fam.get("final_attempt_counter"),
            },
        )
    _add(
        checks,
        "normal",
        "normal.sum_false_alarms_matches",
        "갈래별 오탐 합 = 전체 오탐",
        normal["false_alarms"],
        sum(families[f]["false_alarms"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.trials_sum_matches",
        "갈래별 시행 합 = 600",
        600,
        sum(families[f]["trials"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.exchanges_sum_matches",
        "갈래별 교환 합 = 전체 교환",
        normal["exchanges_total"],
        sum(families[f]["exchanges_total"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.writes_sum_matches",
        "갈래별 수용 쓰기 합 = 전체",
        normal["writes_accepted_total"],
        sum(families[f]["writes_accepted_total"] for f in families),
    )


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scenarios = run["scenarios"]
    for key, golden in SCENARIO_CONTRACT.items():
        s = scenarios.get(key)
        if not isinstance(s, dict):
            _add(
                checks,
                "scenario",
                f"scenario.{key}.present",
                f"{key} 존재",
                True,
                False,
            )
            continue
        for field, expected in golden.items():
            _add(
                checks,
                "scenario",
                f"scenario.{key}.{field}",
                f"{key} {field} = {expected}",
                expected,
                s.get(field),
            )
        spec = M.SCENARIO_BY_KEY[key]
        hist = s["reason_hist"]
        if spec.detect_expected:
            all_seen = all(
                hist.get(reason) == s["trials"]
                for reason in spec.expected_reasons
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.expected_reasons_all_trials",
                f"{key} 기대 사유 전부 200/200 시행에서 관측",
                True,
                all_seen,
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.no_extra_reasons",
                f"{key} 기대 밖 사유 0",
                [],
                s["extra_reasons"],
            )
        else:
            _add(
                checks,
                "scenario",
                f"scenario.{key}.limitation_no_reason",
                f"{key} 한계 시나리오는 사유 0건",
                {},
                hist,
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.limitation_no_events",
                f"{key} 한계 시나리오는 결함 이벤트 0",
                {"median": 0.0, "min": 0.0, "max": 0.0},
                s["event_count"],
            )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.domains_valid",
            f"{key} 영향 도메인 ⊆ 기대 도메인",
            True,
            set(s["affected_domains"]) <= set(spec.expected_affected),
        )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    _add(checks, "contract", "meta.title", "제목", META_CONTRACT["title"],
         run["title"])
    _add(checks, "contract", "meta.experiment", "실험 경로",
         META_CONTRACT["experiment"], run["experiment"])
    _add(checks, "contract", "meta.schema_version", "스키마 버전",
         META_CONTRACT["schema_version"], run["schema_version"])
    _add(checks, "contract", "meta.base_seed", "고정 시드 20261238",
         META_CONTRACT["base_seed"], run["base_seed"])
    _add(checks, "contract", "meta.scenario_order", "시나리오 순서 14종",
         META_CONTRACT["scenario_order"], run["scenario_order"])
    _add(checks, "contract", "meta.thresholds_equal", "임계 블록이 계약과 같음",
         THRESHOLD_CONTRACT, run["thresholds"])
    for key, meta in META_CONTRACT["scenario_meta"].items():
        spec = M.SCENARIO_BY_KEY.get(key)
        actual: dict[str, Any] | None = None
        if spec is not None:
            actual = {
                "family": spec.family,
                "fault_start_ms": spec.fault_start_ms,
                "fault_end_ms": spec.fault_end_ms,
                "expected_reasons": list(spec.expected_reasons),
                "expected_affected": list(spec.expected_affected),
                "detect_expected": spec.detect_expected,
                "limitation": spec.limitation,
            }
        for field, expected in meta.items():
            _add(
                checks,
                "contract",
                f"scenario_meta.{key}.{field}",
                f"{key} 시나리오 정의 {field}",
                expected,
                actual.get(field) if actual else None,
            )
    totals = run["totals"]
    for key, expected in TOTALS_CONTRACT.items():
        _add(
            checks,
            "contract",
            f"totals.{key}",
            f"합계 {key} = {expected}",
            expected,
            totals.get(key),
        )
    trace = run["vectors"]["trace"]
    _add(checks, "contract", "trace.scenario", "대표 시행 시나리오",
         TRACE_CONTRACT["scenario"], trace["scenario"])
    _add(checks, "contract", "trace.seed", "대표 시행 시드",
         TRACE_CONTRACT["seed"], trace["seed"])
    _add(checks, "contract", "trace.first_fault", "대표 시행 첫 결함 이벤트",
         TRACE_CONTRACT["first_fault"], trace["first_fault"])
    _add(checks, "contract", "trace.first_boot", "대표 시행 첫 재기동 이벤트",
         TRACE_CONTRACT["first_boot"], trace["first_boot"])
    _add(checks, "contract", "trace.event_count", "대표 시행 추적 이벤트 수",
         TRACE_CONTRACT["event_count"], len(trace["events"]))
    kinds = sorted({ev["kind"] for ev in trace["events"]})
    _add(checks, "contract", "trace.kinds", "추적 이벤트 종류",
         TRACE_CONTRACT["kinds"], kinds)
    _add(
        checks,
        "contract",
        "trace.exchange_count",
        "대표 시행 교환 이벤트 수",
        TRACE_CONTRACT["exchange_count"],
        sum(1 for ev in trace["events"] if ev["kind"] == "exchange"),
    )
    _add(
        checks,
        "contract",
        "trace.faults",
        "대표 시행 결함 이벤트 [시각, 사유]",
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
        "trace.transitions",
        "대표 시행 시간 전이 [시각, 종류]",
        TRACE_CONTRACT["transitions"],
        [
            [ev["t"], ev["detail"]]
            for ev in trace["events"]
            if ev["kind"] in ("boot", "transition")
        ],
    )
    _add(
        checks,
        "contract",
        "trace.first_exchange",
        "대표 시행 첫 교환(세션 Extended)",
        TRACE_CONTRACT["first_exchange"],
        [ev["detail"] for ev in trace["events"] if ev["kind"] == "exchange"][0],
    )
    _add(
        checks,
        "contract",
        "trace.last_exchange",
        "대표 시행 마지막 교환(Default 0x7F)",
        TRACE_CONTRACT["last_exchange"],
        [ev["detail"] for ev in trace["events"] if ev["kind"] == "exchange"][-1],
    )


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]
    rp = vec["replay"]
    _add(checks, "replay", "replay.equal", "같은 시드 두 번 실행 결과 동일",
         True, rp["equal"])
    _add(checks, "replay", "replay.digest_matches",
         "재현 다이제스트가 골든과 같음", REPLAY_CONTRACT["digest"],
         rp["digest_a"])
    _add(checks, "replay", "replay.digest_b_matches",
         "두 번째 실행 다이제스트도 같음", REPLAY_CONTRACT["digest"],
         rp["digest_b"])
    _add(checks, "replay", "replay.scenario", "재현 대상 시나리오",
         REPLAY_CONTRACT["scenario"], rp["scenario"])
    _add(checks, "replay", "replay.seed", "재현 시드",
         REPLAY_CONTRACT["seed"], rp["seed"])

    scenarios = run["scenarios"]
    order = run["scenario_order"]
    target_keys = [k for k in order if scenarios[k]["detect_expected"]]
    limit_keys = [k for k in order if scenarios[k]["limitation"]]
    totals = run["totals"]
    _add(checks, "replay", "replay.recompute_target_trials",
         "탐지 대상 시행 합 재계산 = 골든", REPLAY_CONTRACT["target_trials"],
         sum(scenarios[k]["trials"] for k in target_keys))
    _add(checks, "replay", "replay.recompute_detected",
         "탐지 합 재계산 = 골든", REPLAY_CONTRACT["detected"],
         sum(scenarios[k]["detected"] for k in target_keys))
    _add(checks, "replay", "replay.recompute_limitation",
         "한계 탐지 합 재계산 = 0", REPLAY_CONTRACT["limitation_detected"],
         sum(scenarios[k]["detected"] for k in limit_keys))
    _add(checks, "replay", "replay.recompute_control_trials",
         "대조 시행 합 재계산 = 합계와 일치", totals["control_trials"],
         sum(scenarios[k]["control_trials"] for k in order))
    _add(checks, "replay", "replay.recompute_control_fa",
         "대조 오탐 합 재계산 = 0", totals["control_false_alarms"],
         sum(scenarios[k]["control_false_alarms"] for k in order))
    _add(checks, "replay", "replay.recompute_isolated",
         "격리 합 재계산 = 골든", REPLAY_CONTRACT["isolated"],
         sum(scenarios[k]["isolated"] for k in target_keys))
    _add(checks, "replay", "replay.recompute_recovered",
         "복구 합 재계산 = 골든", REPLAY_CONTRACT["recovered"],
         sum(scenarios[k]["recovered"] for k in target_keys))
    _add(checks, "replay", "replay.recompute_detection_rate",
         "탐지율 재계산 = 골든", REPLAY_CONTRACT["detection_rate_pct"],
         round(100.0 * sum(scenarios[k]["detected"] for k in target_keys)
               / sum(scenarios[k]["trials"] for k in target_keys), 4))
    _add(checks, "replay", "replay.expected_reason_count",
         "탐지 대상 기대 사유 총수", REPLAY_CONTRACT["target_reason_count"],
         sum(len(scenarios[k]["expected_reasons"]) for k in target_keys))
    _add(checks, "replay", "replay.normal_false_alarms_from_families",
         "정상 오탐 합 재계산 = 0", 0,
         sum(f["false_alarms"]
             for f in run["normal"]["families"].values()))
    _add(checks, "replay", "replay.fault_events_sum",
         "결함 이벤트 합 재계산 = 합계와 일치", totals["fault_events"],
         sum(int(scenarios[k]["event_count"]["median"]) * scenarios[k]["trials"]
             for k in order))
    _add(checks, "replay", "replay.writes_accepted_sum",
         "수용 쓰기 합 재계산 = 합계와 일치", totals["writes_accepted"],
         sum(int(scenarios[k]["writes_accepted"]["median"])
             * scenarios[k]["trials"] for k in order))
    _add(checks, "replay", "replay.unlocks_sum",
         "잠금 해제 합 재계산 = 합계와 일치", totals["unlocks"],
         sum(int(scenarios[k]["unlocks"]["median"]) * scenarios[k]["trials"]
             for k in order))
    _add(checks, "replay", "replay.s3_reverts_sum",
         "S3 복귀 합 재계산 = 합계와 일치", totals["s3_reverts"],
         sum(int(scenarios[k]["s3_reverts"]["median"])
             * scenarios[k]["trials"] for k in order))
    _add(checks, "replay", "replay.boots_sum",
         "재기동 합 재계산 = 합계와 일치", totals["boots"],
         sum(int(scenarios[k]["boots"]["median"]) * scenarios[k]["trials"]
             for k in order))
    _add(checks, "replay", "replay.first_fault_before_boot",
         "첫 결함이 첫 재기동보다 먼저", True,
         vec["trace"]["first_fault"]["t"] < vec["trace"]["first_boot"]["t"])
    domains_seen = sorted(
        {d for k in order for d in scenarios[k]["affected_domains"]}
    )
    _add(checks, "replay", "replay.domains_covered",
         "탐지 대상 13종이 5개 도메인을 모두 덮음", sorted(DOMAIN_ORDER),
         domains_seen)


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _model_checks(checks, run)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_checks(checks, run)
    return checks


def _group_summary(checks: Sequence[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"total": 0, "passed": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #15 — UDS 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머",
        f"SecurityAccess 결함 주입 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms | 복구 ms "
        "| 대조 |",
        "|---|---|---|---:|---|---:|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_latency_ms"]
        rl = s["recovery_latency_ms"]
        fd_text = "—" if fd is None else f"{fd['median']}"
        rl_text = "—" if rl is None else f"{rl['median']}"
        blast = s["blast_radius"]
        blast_text = "—" if blast is None else f"{int(blast['median'])}"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {blast_text} | {fd_text} | "
            f"{rl_text} | {s['control_false_alarms']}/{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, Wilson 상한 "
        f"{n['wilson95_upper_pct']} %) · 교환 {n['exchanges_total']:,} · "
        f"수용 쓰기 {n['writes_accepted_total']:,} · 잠금 해제 "
        f"{n['unlocks_total']:,}"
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
        description="차량 SW QA #15 UDS SecurityAccess 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials, fault_trials=args.fault_trials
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
        "experiment": "vehicle_sw/uds_security_access",
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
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
