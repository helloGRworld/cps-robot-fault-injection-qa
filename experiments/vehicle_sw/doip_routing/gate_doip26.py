"""차량 SW QA #26 — DoIP 라우팅 활성화·논리 주소·KeepAlive 결함 주입 게이트.

run.json(또는 --from-json)을 다섯 그룹(모델·벡터, 정상 3갈래, 시나리오 15종,
골든 계약, 재현)으로 채점한다. 하나라도 어긋나면 종료 코드 1이다.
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

from experiments.vehicle_sw.doip_routing import doip_model as MD
from experiments.vehicle_sw.doip_routing import doip_sim as M
from experiments.vehicle_sw.doip_routing.doip_model import (
    ALIVE_TIMEOUT_MS,
    ALLOWED_ACTIVATOR_TYPES,
    ANOMALY_LATCH_MS,
    BROADCAST_ADDRESS,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    GENERAL_IDLE_MS,
    IDLE_ALIVE_MS,
    LIMITATION_KEY,
    MAX_REGISTRATIONS,
    MAX_SOCKETS,
    NUM_PHASES,
    PHASE_STEPS,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    Gateway,
    RoutingMonitor,
    classify_mismatch,
    format_probe,
    is_tester_address,
    pick_message_id,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-doip26/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-doip26/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-doip26/gate-run.txt")

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #26: DoIP 라우팅 활성화·논리 주소·KeepAlive 결함 주입',
    'experiment': 'vehicle_sw/doip_routing',
    'schema_version': 1,
    'base_seed': 20261249,
    'scenario_order': [
        'unknown_sa_activation_accepted',
        'unsupported_activator_type_accepted',
        'sa_change_on_active_socket_accepted',
        'duplicate_sa_other_socket_accepted',
        'fifth_registration_accepted',
        'unactivated_socket_diag_forwarded',
        'source_sa_mismatch_forwarded',
        'unknown_target_forwarded',
        'broadcast_not_fanned_out',
        'positive_ack_missing',
        'alive_check_not_sent',
        'alive_check_timeout_ignored',
        'alive_check_wrong_sa_accepted',
        'closed_socket_registration_leaked',
        'tcp_retransmit_timer_unobservable',
    ],
    'scenario_meta': {
        'unknown_sa_activation_accepted': {
            'label': '출처 주소 범위 밖 활성화 수용',
            'domain': 'ACTIVATE',
            'family': 'activate',
            'switch': 'unknown_sa_activation_accepted',
            'fault_start_ms': 800,
            'fault_end_ms': 1500,
            'expected_reasons': ['unknown_sa_activation_accepted'],
            'expected_domains': ['ACTIVATE'],
            'limitation': False,
        },
        'unsupported_activator_type_accepted': {
            'label': '미지원 활성화 타입 수용',
            'domain': 'ACTIVATE',
            'family': 'activate',
            'switch': 'unsupported_activator_type_accepted',
            'fault_start_ms': 2800,
            'fault_end_ms': 3500,
            'expected_reasons': ['unsupported_activator_type_accepted'],
            'expected_domains': ['ACTIVATE'],
            'limitation': False,
        },
        'sa_change_on_active_socket_accepted': {
            'label': '활성 소켓의 출처 주소 교체 수용',
            'domain': 'ADDRESS',
            'family': 'address',
            'switch': 'sa_change_on_active_socket_accepted',
            'fault_start_ms': 4800,
            'fault_end_ms': 5500,
            'expected_reasons': ['sa_change_on_active_socket_accepted'],
            'expected_domains': ['ADDRESS'],
            'limitation': False,
        },
        'duplicate_sa_other_socket_accepted': {
            'label': '다른 소켓 중복 출처 주소 수용',
            'domain': 'ADDRESS',
            'family': 'address',
            'switch': 'duplicate_sa_other_socket_accepted',
            'fault_start_ms': 6800,
            'fault_end_ms': 7500,
            'expected_reasons': ['duplicate_sa_other_socket_accepted'],
            'expected_domains': ['ADDRESS'],
            'limitation': False,
        },
        'fifth_registration_accepted': {
            'label': '등록 정원 초과 5번째 수용',
            'domain': 'CAP',
            'family': 'cap',
            'switch': 'fifth_registration_accepted',
            'fault_start_ms': 8800,
            'fault_end_ms': 9500,
            'expected_reasons': ['fifth_registration_accepted'],
            'expected_domains': ['CAP'],
            'limitation': False,
        },
        'unactivated_socket_diag_forwarded': {
            'label': '비활성 소켓 진단 메시지 전달',
            'domain': 'ROUTING',
            'family': 'routing',
            'switch': 'unactivated_socket_diag_forwarded',
            'fault_start_ms': 10800,
            'fault_end_ms': 11500,
            'expected_reasons': ['unactivated_socket_diag_forwarded'],
            'expected_domains': ['ROUTING'],
            'limitation': False,
        },
        'source_sa_mismatch_forwarded': {
            'label': '출처 주소 불일치 진단 메시지 전달',
            'domain': 'ADDRESS',
            'family': 'address',
            'switch': 'source_sa_mismatch_forwarded',
            'fault_start_ms': 12800,
            'fault_end_ms': 13500,
            'expected_reasons': ['source_sa_mismatch_forwarded'],
            'expected_domains': ['ADDRESS'],
            'limitation': False,
        },
        'unknown_target_forwarded': {
            'label': '모르는 대상 주소로의 전달',
            'domain': 'ROUTING',
            'family': 'routing',
            'switch': 'unknown_target_forwarded',
            'fault_start_ms': 14800,
            'fault_end_ms': 15500,
            'expected_reasons': ['unknown_target_forwarded'],
            'expected_domains': ['ROUTING'],
            'limitation': False,
        },
        'broadcast_not_fanned_out': {
            'label': '방송 주소 팬아웃 누락',
            'domain': 'ROUTING',
            'family': 'routing',
            'switch': 'broadcast_not_fanned_out',
            'fault_start_ms': 16800,
            'fault_end_ms': 17500,
            'expected_reasons': ['broadcast_not_fanned_out'],
            'expected_domains': ['ROUTING'],
            'limitation': False,
        },
        'positive_ack_missing': {
            'label': '긍정 응답(0x8002) 누락',
            'domain': 'ACK',
            'family': 'ack',
            'switch': 'positive_ack_missing',
            'fault_start_ms': 18800,
            'fault_end_ms': 19500,
            'expected_reasons': ['positive_ack_missing'],
            'expected_domains': ['ACK'],
            'limitation': False,
        },
        'alive_check_not_sent': {
            'label': '무활동 소켓 Alive Check 미송신',
            'domain': 'KEEPALIVE',
            'family': 'keepalive',
            'switch': 'alive_check_not_sent',
            'fault_start_ms': 20800,
            'fault_end_ms': 21500,
            'expected_reasons': ['alive_check_not_sent'],
            'expected_domains': ['KEEPALIVE'],
            'limitation': False,
        },
        'alive_check_timeout_ignored': {
            'label': 'Alive Check 응답 없음 무시',
            'domain': 'KEEPALIVE',
            'family': 'keepalive',
            'switch': 'alive_check_timeout_ignored',
            'fault_start_ms': 22800,
            'fault_end_ms': 23500,
            'expected_reasons': ['alive_check_timeout_ignored'],
            'expected_domains': ['KEEPALIVE'],
            'limitation': False,
        },
        'alive_check_wrong_sa_accepted': {
            'label': 'Alive Check 잘못된 출처 주소 수용',
            'domain': 'KEEPALIVE',
            'family': 'keepalive',
            'switch': 'alive_check_wrong_sa_accepted',
            'fault_start_ms': 24800,
            'fault_end_ms': 25500,
            'expected_reasons': ['alive_check_wrong_sa_accepted'],
            'expected_domains': ['KEEPALIVE'],
            'limitation': False,
        },
        'closed_socket_registration_leaked': {
            'label': '닫힌 소켓의 등록 표 누수',
            'domain': 'CAP',
            'family': 'cap',
            'switch': 'closed_socket_registration_leaked',
            'fault_start_ms': 26800,
            'fault_end_ms': 27500,
            'expected_reasons': ['closed_socket_registration_leaked'],
            'expected_domains': ['CAP'],
            'limitation': False,
        },
        'tcp_retransmit_timer_unobservable': {
            'label': 'TCP 재전송 타이머 표본(관측 불가)',
            'domain': '—',
            'family': '—',
            'switch': 'tcp_retransmit_timer_unobservable',
            'fault_start_ms': 28800,
            'fault_end_ms': 29500,
            'expected_reasons': ['tcp_retransmit_timer_unobservable'],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'max_sockets': 5,
    'max_registrations': 4,
    'idle_alive_ms': 900,
    'alive_timeout_ms': 300,
    'general_idle_ms': 1500,
    'anomaly_latch_ms': 300,
    'step_ms': 100,
    'phase_steps': 20,
    'num_phases': 15,
    'total_steps': 300,
    'total_ms': 30000,
    'target_scenarios': 14,
    'limitation_scenarios': 1,
    'normal_families': 3,
    'trials_per_scenario': 200,
    'detection_floor_pct': 100.0,
    'false_alarm_ceiling_pct': 0.0,
}

POLICY_CONTRACT: dict[str, Any] = {
    'module_number': 26,
    'title': '차량 SW QA #26: DoIP 라우팅 활성화·논리 주소·KeepAlive 결함 주입',
    'experiment': 'vehicle_sw/doip_routing',
    'schema_version': 1,
    'max_sockets': 5,
    'max_registrations': 4,
    'idle_alive_ms': 900,
    'alive_timeout_ms': 300,
    'general_idle_ms': 1500,
    'anomaly_latch_ms': 300,
    'step_ms': 100,
    'phase_steps': 20,
    'num_phases': 15,
    'total_steps': 300,
    'total_ms': 30000,
    'window_start_step': 8,
    'window_end_step': 15,
    'window_ms': 700,
    'schedule': {'op_steps': 82, 'idle_steps': 218, 'ops_per_phase': 6},
    'gateway_address': 'E000',
    'broadcast_address': 'E400',
    'tester_min': '0E00',
    'tester_max': '0EFF',
    'tester_addresses': ['0E00', '0E01', '0E02', '0E03', '0E04'],
    'unknown_source_address': '0F00',
    'allowed_activator_types': ['00', 'E0'],
    'unsupported_activator': '55',
    'ecu_targets': ['0001', '0002', '0003'],
    'unknown_target': '0042',
    'message_pool_size': 32,
    'retransmit_samples_per_frame': 4,
    'response_codes': {
        'success': '10',
        'unknown_source': '06',
        'all_sockets_busy': '07',
        'sa_different': '08',
        'sa_already_active': '09',
        'unsupported_type': '0C',
    },
    'nack_codes': {'invalid_source': '02', 'unknown_target': '03'},
    'domain_order': ['ACTIVATE', 'ADDRESS', 'CAP', 'ROUTING', 'ACK', 'KEEPALIVE'],
    'scenario_order': [
        'unknown_sa_activation_accepted',
        'unsupported_activator_type_accepted',
        'sa_change_on_active_socket_accepted',
        'duplicate_sa_other_socket_accepted',
        'fifth_registration_accepted',
        'unactivated_socket_diag_forwarded',
        'source_sa_mismatch_forwarded',
        'unknown_target_forwarded',
        'broadcast_not_fanned_out',
        'positive_ack_missing',
        'alive_check_not_sent',
        'alive_check_timeout_ignored',
        'alive_check_wrong_sa_accepted',
        'closed_socket_registration_leaked',
        'tcp_retransmit_timer_unobservable',
    ],
    'normal_families': [
        'normal_full_flow',
        'normal_activation_flow',
        'normal_routing_keepalive_flow',
    ],
}

SEED_CONTRACT: dict[str, Any] = {
    'base_seed': '20261249',
    'seed_for_0': 'EDAB50F45277347B',
    'seed_for_1': '36EE35FA1DF8F7E5',
    'trace_seed': '14536280425132876083',
    'message_ids': [27, 22, 6],
    'message_ids_base': [28, 6, 5],
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {'name': 'empty_view', 'detail': '- | reg -'},
    {'name': 'act_success', 'detail': 'ACT_RSP s1 rc=10 | reg 0E00>1'},
    {'name': 'reactivate_same_sa', 'detail': 'ACT_RSP s1 rc=10 | reg 0E00>1'},
    {'name': 'act_unknown_sa_denied', 'detail': 'ACT_RSP s1 rc=06 | reg -'},
    {'name': 'act_low_edge_denied', 'detail': 'ACT_RSP s1 rc=06 | reg -'},
    {'name': 'act_high_edge_denied', 'detail': 'ACT_RSP s1 rc=06 | reg -'},
    {'name': 'act_min_ok', 'detail': 'ACT_RSP s1 rc=10 | reg 0E00>1'},
    {'name': 'act_max_ok', 'detail': 'ACT_RSP s1 rc=10 | reg 0EFF>1'},
    {'name': 'act_unsupported_type_denied', 'detail': 'ACT_RSP s1 rc=0C | reg -'},
    {'name': 'act_central_type_ok', 'detail': 'ACT_RSP s1 rc=10 | reg 0E00>1'},
    {'name': 'sa_change_denied', 'detail': 'ACT_RSP s1 rc=08 | reg 0E00>1'},
    {'name': 'fault_sa_change_accepted', 'detail': 'ACT_RSP s1 rc=10 | reg 0E01>1'},
    {'name': 'duplicate_sa_denied', 'detail': 'ACT_RSP s2 rc=09 | reg 0E00>1'},
    {
        'name': 'fault_duplicate_sa_accepted',
        'detail': 'ACT_RSP s2 rc=10 | reg 0E00>2',
    },
    {
        'name': 'fifth_registration_denied',
        'detail': 'ACT_RSP s5 rc=07 | reg 0E00>1,0E01>2,0E02>3,0E03>4',
    },
    {
        'name': 'fault_fifth_registration_accepted',
        'detail': 'ACT_RSP s5 rc=10 | reg 0E00>1,0E01>2,0E02>3,0E03>4,0E04>5',
    },
    {'name': 'activation_on_closed_socket', 'detail': '- | reg -'},
    {'name': 'diag_ok', 'detail': 'ACK 00+FWD 0001:1A | reg 0E00>1'},
    {
        'name': 'diag_broadcast',
        'detail': 'ACK 00+FWD 0001:1A+FWD 0002:1A+FWD 0003:1A | reg 0E00>1',
    },
    {'name': 'diag_unknown_target_nack', 'detail': 'NACK 03 | reg 0E00>1'},
    {'name': 'diag_unactivated_socket_nack', 'detail': 'NACK 02 | reg -'},
    {'name': 'diag_source_mismatch_nack', 'detail': 'NACK 02 | reg 0E00>1'},
    {'name': 'fault_unactivated_forwarded', 'detail': 'ACK 00+FWD 0001:1A | reg -'},
    {
        'name': 'fault_source_mismatch_forwarded',
        'detail': 'ACK 00+FWD 0001:1A | reg 0E00>1',
    },
    {
        'name': 'fault_unknown_target_forwarded',
        'detail': 'ACK 00+FWD 0001:1A | reg 0E00>1',
    },
    {
        'name': 'fault_broadcast_single_fanout',
        'detail': 'ACK 00+FWD 0003:1A | reg 0E00>1',
    },
    {'name': 'fault_positive_ack_missing', 'detail': 'FWD 0002:1A | reg 0E00>1'},
    {'name': 'alive_check_sent', 'detail': 'ALIVE_REQ s1 | reg 0E00>1'},
    {'name': 'alive_check_answered_refresh', 'detail': '- | reg 0E00>1'},
    {'name': 'alive_check_timeout_closes', 'detail': 'CLOSE s1 | reg -'},
    {'name': 'alive_check_wrong_sa_closes', 'detail': 'CLOSE s1 | reg -'},
    {'name': 'fault_alive_not_sent', 'detail': '- | reg 0E00>1'},
    {'name': 'fault_alive_timeout_ignored', 'detail': '- | reg 0E00>1'},
    {'name': 'fault_alive_wrong_sa_accepted', 'detail': '- | reg 0E00>1'},
    {'name': 'tester_close_releases', 'detail': '- | reg -'},
    {'name': 're_activate_after_close', 'detail': 'ACT_RSP s3 rc=10 | reg 0E00>3'},
    {'name': 'fault_close_leaks_registration', 'detail': '- | reg 0E00>1'},
    {
        'name': 'leaked_registration_blocks_sa',
        'detail': 'ACT_RSP s3 rc=09 | reg 0E00>1',
    },
    {'name': 'connected_idle_closes', 'detail': 'CLOSE s1 | reg -'},
    {
        'name': 'limitation_samples_same_view',
        'detail': 'ACK 00+FWD 0001:1A | reg 0E00>1',
    },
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
    'ops_total': 32800,
    'op_counts_total': {
        'ACT': 8400,
        'ALIVE': 800,
        'CLOSE': 400,
        'CONNECT': 8800,
        'DIAG': 2400,
        'IDLE': 87200,
        'RESET': 12000,
    },
    'checkpoints_total': 120000,
    'counters_ref_total': {
        'act_denied': 2000,
        'act_ok': 6400,
        'alive_bad_sa': 400,
        'alive_ok': 400,
        'alive_req': 2400,
        'alive_suppressed': 0,
        'alive_timeout_ignored': 0,
        'closed_alive_timeout': 800,
        'closed_bad_sa': 400,
        'closed_idle': 0,
        'closed_tester': 400,
        'connects': 8800,
        'diag_nack': 1200,
        'diag_ok': 1200,
        'fwd': 2000,
        'leak_kept': 0,
        'resets': 12000,
        'retransmit_samples': 0,
    },
    'event_count_total': 0,
    'families': {
        'normal_full_flow': {
            'family': 'normal_full_flow',
            'label': '전체 흐름(15구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 16400,
            'op_counts_total': {
                'ACT': 4200,
                'ALIVE': 400,
                'CLOSE': 200,
                'CONNECT': 4400,
                'DIAG': 1200,
                'IDLE': 43600,
                'RESET': 6000,
            },
            'checkpoints_total': 60000,
            'counters_ref_total': {
                'act_denied': 1000,
                'act_ok': 3200,
                'alive_bad_sa': 200,
                'alive_ok': 200,
                'alive_req': 1200,
                'alive_suppressed': 0,
                'alive_timeout_ignored': 0,
                'closed_alive_timeout': 400,
                'closed_bad_sa': 200,
                'closed_idle': 0,
                'closed_tester': 200,
                'connects': 4400,
                'diag_nack': 600,
                'diag_ok': 600,
                'fwd': 1000,
                'leak_kept': 0,
                'resets': 6000,
                'retransmit_samples': 0,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
            'phases': [
                'unknown_sa_activation_accepted',
                'unsupported_activator_type_accepted',
                'sa_change_on_active_socket_accepted',
                'duplicate_sa_other_socket_accepted',
                'fifth_registration_accepted',
                'unactivated_socket_diag_forwarded',
                'source_sa_mismatch_forwarded',
                'unknown_target_forwarded',
                'broadcast_not_fanned_out',
                'positive_ack_missing',
                'alive_check_not_sent',
                'alive_check_timeout_ignored',
                'alive_check_wrong_sa_accepted',
                'closed_socket_registration_leaked',
                'tcp_retransmit_timer_unobservable',
            ],
        },
        'normal_activation_flow': {
            'family': 'normal_activation_flow',
            'label': '활성화·주소·정원(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 6400,
            'op_counts_total': {
                'ACT': 2200,
                'ALIVE': 200,
                'CLOSE': 0,
                'CONNECT': 2000,
                'DIAG': 0,
                'IDLE': 13600,
                'RESET': 2000,
            },
            'checkpoints_total': 20000,
            'counters_ref_total': {
                'act_denied': 1000,
                'act_ok': 1200,
                'alive_bad_sa': 0,
                'alive_ok': 200,
                'alive_req': 600,
                'alive_suppressed': 0,
                'alive_timeout_ignored': 0,
                'closed_alive_timeout': 0,
                'closed_bad_sa': 0,
                'closed_idle': 0,
                'closed_tester': 0,
                'connects': 2000,
                'diag_nack': 0,
                'diag_ok': 0,
                'fwd': 0,
                'leak_kept': 0,
                'resets': 2000,
                'retransmit_samples': 0,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 32.0, 'median': 32.0, 'max': 32.0},
            'phases': [
                'unknown_sa_activation_accepted',
                'unsupported_activator_type_accepted',
                'sa_change_on_active_socket_accepted',
                'duplicate_sa_other_socket_accepted',
                'fifth_registration_accepted',
            ],
        },
        'normal_routing_keepalive_flow': {
            'family': 'normal_routing_keepalive_flow',
            'label': '라우팅·응답·KeepAlive(10구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 10000,
            'op_counts_total': {
                'ACT': 2000,
                'ALIVE': 200,
                'CLOSE': 200,
                'CONNECT': 2400,
                'DIAG': 1200,
                'IDLE': 30000,
                'RESET': 4000,
            },
            'checkpoints_total': 40000,
            'counters_ref_total': {
                'act_denied': 0,
                'act_ok': 2000,
                'alive_bad_sa': 200,
                'alive_ok': 0,
                'alive_req': 600,
                'alive_suppressed': 0,
                'alive_timeout_ignored': 0,
                'closed_alive_timeout': 400,
                'closed_bad_sa': 200,
                'closed_idle': 0,
                'closed_tester': 200,
                'connects': 2400,
                'diag_nack': 600,
                'diag_ok': 600,
                'fwd': 1000,
                'leak_kept': 0,
                'resets': 4000,
                'retransmit_samples': 0,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 50.0, 'median': 50.0, 'max': 50.0},
            'phases': [
                'unactivated_socket_diag_forwarded',
                'source_sa_mismatch_forwarded',
                'unknown_target_forwarded',
                'broadcast_not_fanned_out',
                'positive_ack_missing',
                'alive_check_not_sent',
                'alive_check_timeout_ignored',
                'alive_check_wrong_sa_accepted',
                'closed_socket_registration_leaked',
                'tcp_retransmit_timer_unobservable',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'unknown_sa_activation_accepted': {
        'label': '출처 주소 범위 밖 활성화 수용',
        'domain': 'ACTIVATE',
        'family': 'activate',
        'switch': 'unknown_sa_activation_accepted',
        'description': '0x0F00 활성화 요청을 0x06 이 아닌 0x10 으로 수용',
        'limitation': False,
        'expected_reasons': ['unknown_sa_activation_accepted'],
        'expected_domains': ['ACTIVATE'],
        'fault_start_ms': 800,
        'fault_end_ms': 1500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ACTIVATE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'unknown_sa_activation_accepted': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 1400,
        'recovery_time_ms': {'min': 1700.0, 'median': 1700.0, 'max': 1700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 1700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 800,
            'act_ok': 3400,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '046df1473c13e984',
    },
    'unsupported_activator_type_accepted': {
        'label': '미지원 활성화 타입 수용',
        'domain': 'ACTIVATE',
        'family': 'activate',
        'switch': 'unsupported_activator_type_accepted',
        'description': '활성화 타입 0x55 를 0x0C 가 아닌 0x10 으로 수용',
        'limitation': False,
        'expected_reasons': ['unsupported_activator_type_accepted'],
        'expected_domains': ['ACTIVATE'],
        'fault_start_ms': 2800,
        'fault_end_ms': 3500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ACTIVATE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'unsupported_activator_type_accepted': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 2800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 3400,
        'recovery_time_ms': {'min': 3700.0, 'median': 3700.0, 'max': 3700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 3700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 800,
            'act_ok': 3400,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '03cdcc7c47eff691',
    },
    'sa_change_on_active_socket_accepted': {
        'label': '활성 소켓의 출처 주소 교체 수용',
        'domain': 'ADDRESS',
        'family': 'address',
        'switch': 'sa_change_on_active_socket_accepted',
        'description': '활성 소켓 1 의 출처 주소를 0x0E01 로 덮어쓰고 0x10 응답',
        'limitation': False,
        'expected_reasons': ['sa_change_on_active_socket_accepted'],
        'expected_domains': ['ADDRESS'],
        'fault_start_ms': 4800,
        'fault_end_ms': 5500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'sa_change_on_active_socket_accepted': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 4800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 5400,
        'recovery_time_ms': {'min': 5700.0, 'median': 5700.0, 'max': 5700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 5700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 800,
            'act_ok': 3400,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0196a7d6bb4e6061',
    },
    'duplicate_sa_other_socket_accepted': {
        'label': '다른 소켓 중복 출처 주소 수용',
        'domain': 'ADDRESS',
        'family': 'address',
        'switch': 'duplicate_sa_other_socket_accepted',
        'description': (
            '소켓 1 에 활성화된 0x0E00 을 소켓 2 에서 0x09 대신 0x10 으로 수용'
        ),
        'limitation': False,
        'expected_reasons': ['duplicate_sa_other_socket_accepted'],
        'expected_domains': ['ADDRESS'],
        'fault_start_ms': 6800,
        'fault_end_ms': 7500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'duplicate_sa_other_socket_accepted': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 6800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 7400,
        'recovery_time_ms': {'min': 7700.0, 'median': 7700.0, 'max': 7700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 7700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 800,
            'act_ok': 3400,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00b2a1635cc634e9',
    },
    'fifth_registration_accepted': {
        'label': '등록 정원 초과 5번째 수용',
        'domain': 'CAP',
        'family': 'cap',
        'switch': 'fifth_registration_accepted',
        'description': (
            '등록 정원 4칸이 찬 상태에서 5번째 0x0E04 를 0x07 대신 0x10 으로 수용'
        ),
        'limitation': False,
        'expected_reasons': ['fifth_registration_accepted'],
        'expected_domains': ['CAP'],
        'fault_start_ms': 8800,
        'fault_end_ms': 9500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CAP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'fifth_registration_accepted': 1000},
        'event_count_total': 1000,
        'event_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
        'first_detection_time_ms': 9000,
        'detection_latency_ms': 200,
        'last_event_time_ms': 9400,
        'recovery_time_ms': {'min': 9700.0, 'median': 9700.0, 'max': 9700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 9700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 800,
            'act_ok': 3400,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '003ac946b527cf4c',
    },
    'unactivated_socket_diag_forwarded': {
        'label': '비활성 소켓 진단 메시지 전달',
        'domain': 'ROUTING',
        'family': 'routing',
        'switch': 'unactivated_socket_diag_forwarded',
        'description': 'TCP 연결만 된 소켓의 진단 메시지를 0x8003(0x02) 대신 전달',
        'limitation': False,
        'expected_reasons': ['unactivated_socket_diag_forwarded'],
        'expected_domains': ['ROUTING'],
        'fault_start_ms': 10800,
        'fault_end_ms': 11500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ROUTING'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'unactivated_socket_diag_forwarded': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 10800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 10800,
        'recovery_time_ms': {'min': 11100.0, 'median': 11100.0, 'max': 11100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 11100,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 400,
            'diag_ok': 800,
            'fwd': 1200,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0035e46b4b571405',
    },
    'source_sa_mismatch_forwarded': {
        'label': '출처 주소 불일치 진단 메시지 전달',
        'domain': 'ADDRESS',
        'family': 'address',
        'switch': 'source_sa_mismatch_forwarded',
        'description': '등록 출처 주소 0x0E00 과 다른 0x0E01 진단 메시지를 전달',
        'limitation': False,
        'expected_reasons': ['source_sa_mismatch_forwarded'],
        'expected_domains': ['ADDRESS'],
        'fault_start_ms': 12800,
        'fault_end_ms': 13500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'source_sa_mismatch_forwarded': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 12800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 12800,
        'recovery_time_ms': {'min': 13100.0, 'median': 13100.0, 'max': 13100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 13100,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 400,
            'diag_ok': 800,
            'fwd': 1200,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00224bcee9265b83',
    },
    'unknown_target_forwarded': {
        'label': '모르는 대상 주소로의 전달',
        'domain': 'ROUTING',
        'family': 'routing',
        'switch': 'unknown_target_forwarded',
        'description': (
            '모르는 대상 0x0042 를 0x8003(0x03) 대신 기본 채널 0x0001 로 전달'
        ),
        'limitation': False,
        'expected_reasons': ['unknown_target_forwarded'],
        'expected_domains': ['ROUTING'],
        'fault_start_ms': 14800,
        'fault_end_ms': 15500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ROUTING'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'unknown_target_forwarded': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 14800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 14800,
        'recovery_time_ms': {'min': 15100.0, 'median': 15100.0, 'max': 15100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 15100,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 400,
            'diag_ok': 800,
            'fwd': 1200,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00379952bc21e8ca',
    },
    'broadcast_not_fanned_out': {
        'label': '방송 주소 팬아웃 누락',
        'domain': 'ROUTING',
        'family': 'routing',
        'switch': 'broadcast_not_fanned_out',
        'description': '방송 0xE400 을 ECU 3개가 아닌 0x0003 하나로만 전달',
        'limitation': False,
        'expected_reasons': ['broadcast_not_fanned_out'],
        'expected_domains': ['ROUTING'],
        'fault_start_ms': 16800,
        'fault_end_ms': 17500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ROUTING'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'broadcast_not_fanned_out': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 16800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 16800,
        'recovery_time_ms': {'min': 17100.0, 'median': 17100.0, 'max': 17100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 17100,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 600,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0077163f453aa8b9',
    },
    'positive_ack_missing': {
        'label': '긍정 응답(0x8002) 누락',
        'domain': 'ACK',
        'family': 'ack',
        'switch': 'positive_ack_missing',
        'description': '정상 진단 메시지의 긍정 응답 0x8002(0x00) 를 보내지 않음',
        'limitation': False,
        'expected_reasons': ['positive_ack_missing'],
        'expected_domains': ['ACK'],
        'fault_start_ms': 18800,
        'fault_end_ms': 19500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ACK'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'positive_ack_missing': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 18800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 18800,
        'recovery_time_ms': {'min': 19100.0, 'median': 19100.0, 'max': 19100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 19100,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00cc06c00267e708',
    },
    'alive_check_not_sent': {
        'label': '무활동 소켓 Alive Check 미송신',
        'domain': 'KEEPALIVE',
        'family': 'keepalive',
        'switch': 'alive_check_not_sent',
        'description': '900 ms 무활동 소켓에 Alive Check 요청 0x0007 을 보내지 않음',
        'limitation': False,
        'expected_reasons': ['alive_check_not_sent'],
        'expected_domains': ['KEEPALIVE'],
        'fault_start_ms': 20800,
        'fault_end_ms': 21500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEEPALIVE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'alive_check_not_sent': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 21100,
        'detection_latency_ms': 300,
        'last_event_time_ms': 21400,
        'recovery_time_ms': {'min': 21700.0, 'median': 21700.0, 'max': 21700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 21700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1000,
            'alive_suppressed': 800,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 200,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00246eba9fa10da6',
    },
    'alive_check_timeout_ignored': {
        'label': 'Alive Check 응답 없음 무시',
        'domain': 'KEEPALIVE',
        'family': 'keepalive',
        'switch': 'alive_check_timeout_ignored',
        'description': 'Alive Check 무응답 300 ms 뒤 소켓을 닫지 않고 등록 유지',
        'limitation': False,
        'expected_reasons': ['alive_check_timeout_ignored'],
        'expected_domains': ['KEEPALIVE'],
        'fault_start_ms': 22800,
        'fault_end_ms': 23500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEEPALIVE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'alive_check_timeout_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 23400,
        'detection_latency_ms': 600,
        'last_event_time_ms': 23400,
        'recovery_time_ms': {'min': 23700.0, 'median': 23700.0, 'max': 23700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 23700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 200,
            'closed_alive_timeout': 200,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0054f0fade66c327',
    },
    'alive_check_wrong_sa_accepted': {
        'label': 'Alive Check 잘못된 출처 주소 수용',
        'domain': 'KEEPALIVE',
        'family': 'keepalive',
        'switch': 'alive_check_wrong_sa_accepted',
        'description': '다른 출처 주소 0x0E01 응답을 수용해 소켓을 닫지 않음',
        'limitation': False,
        'expected_reasons': ['alive_check_wrong_sa_accepted'],
        'expected_domains': ['KEEPALIVE'],
        'fault_start_ms': 24800,
        'fault_end_ms': 25500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEEPALIVE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'alive_check_wrong_sa_accepted': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 25200,
        'detection_latency_ms': 400,
        'last_event_time_ms': 25400,
        'recovery_time_ms': {'min': 25700.0, 'median': 25700.0, 'max': 25700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 25700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 0,
            'alive_ok': 400,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 0,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '015e1618cdc6973a',
    },
    'closed_socket_registration_leaked': {
        'label': '닫힌 소켓의 등록 표 누수',
        'domain': 'CAP',
        'family': 'cap',
        'switch': 'closed_socket_registration_leaked',
        'description': (
            '테스터가 닫은 소켓 1 의 출처 주소 등록을 표에 남겨 재활성화 차단'
        ),
        'limitation': False,
        'expected_reasons': ['closed_socket_registration_leaked'],
        'expected_domains': ['CAP'],
        'fault_start_ms': 26800,
        'fault_end_ms': 27500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CAP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'closed_socket_registration_leaked': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 26800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 27400,
        'recovery_time_ms': {'min': 27700.0, 'median': 27700.0, 'max': 27700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 27700,
        'recovery_latency_median_ms': 300,
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1200,
            'act_ok': 3000,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 200,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'retransmit_samples_flt': 0,
        'leak_kept_flt': 200,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01e8966b03dfad78',
    },
    'tcp_retransmit_timer_unobservable': {
        'label': 'TCP 재전송 타이머 표본(관측 불가)',
        'domain': '—',
        'family': '—',
        'switch': 'tcp_retransmit_timer_unobservable',
        'description': '전달 프레임마다 TCP 재전송 표본 4개 적재(관측 변화 없음)',
        'limitation': True,
        'expected_reasons': ['tcp_retransmit_timer_unobservable'],
        'expected_domains': [],
        'fault_start_ms': 28800,
        'fault_end_ms': 29500,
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
        'ops': 16400,
        'op_counts': {
            'ACT': 4200,
            'ALIVE': 400,
            'CLOSE': 200,
            'CONNECT': 4400,
            'DIAG': 1200,
            'IDLE': 43600,
            'RESET': 6000,
        },
        'checkpoints_total': 60000,
        'checkpoints_per_trial': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'counters_ref': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 0,
        },
        'counters_flt': {
            'act_denied': 1000,
            'act_ok': 3200,
            'alive_bad_sa': 200,
            'alive_ok': 200,
            'alive_req': 1200,
            'alive_suppressed': 0,
            'alive_timeout_ignored': 0,
            'closed_alive_timeout': 400,
            'closed_bad_sa': 200,
            'closed_idle': 0,
            'closed_tester': 200,
            'connects': 4400,
            'diag_nack': 600,
            'diag_ok': 600,
            'fwd': 1000,
            'leak_kept': 0,
            'resets': 6000,
            'retransmit_samples': 1600,
        },
        'retransmit_samples_flt': 1600,
        'leak_kept_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '020321671923f6eb',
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
    'fault_events': 10600,
    'ops': 246000,
    'op_counts': {
        'ACT': 63000,
        'ALIVE': 6000,
        'CLOSE': 3000,
        'CONNECT': 66000,
        'DIAG': 18000,
        'IDLE': 654000,
        'RESET': 90000,
    },
    'checkpoints': 900000,
    'counters_ref': {
        'act_denied': 15000,
        'act_ok': 48000,
        'alive_bad_sa': 3000,
        'alive_ok': 3000,
        'alive_req': 18000,
        'alive_suppressed': 0,
        'alive_timeout_ignored': 0,
        'closed_alive_timeout': 6000,
        'closed_bad_sa': 3000,
        'closed_idle': 0,
        'closed_tester': 3000,
        'connects': 66000,
        'diag_nack': 9000,
        'diag_ok': 9000,
        'fwd': 15000,
        'leak_kept': 0,
        'resets': 90000,
        'retransmit_samples': 0,
    },
    'counters_flt': {
        'act_denied': 14200,
        'act_ok': 48800,
        'alive_bad_sa': 2800,
        'alive_ok': 3200,
        'alive_req': 17800,
        'alive_suppressed': 800,
        'alive_timeout_ignored': 200,
        'closed_alive_timeout': 5600,
        'closed_bad_sa': 2800,
        'closed_idle': 0,
        'closed_tester': 3000,
        'connects': 66000,
        'diag_nack': 8400,
        'diag_ok': 9600,
        'fwd': 15200,
        'leak_kept': 200,
        'resets': 90000,
        'retransmit_samples': 1600,
    },
    'retransmit_samples_flt': 1600,
    'leak_kept_flt': 200,
}

TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'sa_change_on_active_socket_accepted',
    'seed': 14536280425132876083,
    'first_phase': 'unknown_sa_activation_accepted',
    'steps': 300,
    'event_count': 7,
    'fault_events': {'sa_change_on_active_socket_accepted': 7},
    'kinds': {'fault': 7, 'phase': 15, 'step': 300},
    'first_event_time_ms': 4800,
    'last_event_time_ms': 5400,
    'recovery_time_ms': 5700,
    'recovery_latency_ms': 300,
    'state_digest_end': 'aa933a99b0acd640',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'sa_change_on_active_socket_accepted',
    'seed': 14536280425132876083,
    'digest_a': 'aa933a99b0acd640',
    'digest_b': 'aa933a99b0acd640',
    'match': True,
}

TRACE_EVENT_COUNT: int = 7

TRACE_SEED: int = 14536280425132876083

SCENARIO_DIGESTS: dict[str, str] = {
    'unknown_sa_activation_accepted': '046df1473c13e984',
    'unsupported_activator_type_accepted': '03cdcc7c47eff691',
    'sa_change_on_active_socket_accepted': '0196a7d6bb4e6061',
    'duplicate_sa_other_socket_accepted': '00b2a1635cc634e9',
    'fifth_registration_accepted': '003ac946b527cf4c',
    'unactivated_socket_diag_forwarded': '0035e46b4b571405',
    'source_sa_mismatch_forwarded': '00224bcee9265b83',
    'unknown_target_forwarded': '00379952bc21e8ca',
    'broadcast_not_fanned_out': '0077163f453aa8b9',
    'positive_ack_missing': '00cc06c00267e708',
    'alive_check_not_sent': '00246eba9fa10da6',
    'alive_check_timeout_ignored': '0054f0fade66c327',
    'alive_check_wrong_sa_accepted': '015e1618cdc6973a',
    'closed_socket_registration_leaked': '01e8966b03dfad78',
    'tcp_retransmit_timer_unobservable': '020321671923f6eb',
}

SCENARIO_DISTINCT_DIGESTS: dict[str, int] = {
    'unknown_sa_activation_accepted': 200,
    'unsupported_activator_type_accepted': 200,
    'sa_change_on_active_socket_accepted': 200,
    'duplicate_sa_other_socket_accepted': 200,
    'fifth_registration_accepted': 200,
    'unactivated_socket_diag_forwarded': 200,
    'source_sa_mismatch_forwarded': 200,
    'unknown_target_forwarded': 200,
    'broadcast_not_fanned_out': 200,
    'positive_ack_missing': 200,
    'alive_check_not_sent': 200,
    'alive_check_timeout_ignored': 200,
    'alive_check_wrong_sa_accepted': 200,
    'closed_socket_registration_leaked': 200,
    'tcp_retransmit_timer_unobservable': 200,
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
        _add(
            checks,
            group,
            f"{prefix}.__keys__",
            f"{prefix} 키 집합",
            sorted(expected.keys()),
            sorted(actual_dict.keys()),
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


# ── 모델 벡터 ────────────────────────────────────────────────────────────────


def _model_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "model"
    vec = run["vectors"]
    _leaf_checks(checks, group, "thresholds", THRESHOLD_CONTRACT, run["thresholds"])
    _leaf_checks(checks, group, "policy", POLICY_CONTRACT, vec["policy"])
    _leaf_checks(checks, group, "seeds", SEED_CONTRACT, vec["seeds"])
    _leaf_checks(checks, group, "wilson", WILSON_CONTRACT, vec["wilson"])

    base = int(SEED_CONTRACT["base_seed"])
    _add(
        checks,
        group,
        "seed.seed_for_0",
        "seed_for(기준 시드, 0) 재계산",
        SEED_CONTRACT["seed_for_0"],
        f"{seed_for(base, 0):016X}",
    )
    _add(
        checks,
        group,
        "seed.seed_for_1",
        "seed_for(기준 시드, 1) 재계산",
        SEED_CONTRACT["seed_for_1"],
        f"{seed_for(base, 1):016X}",
    )
    trace_seed = int(SEED_CONTRACT["trace_seed"])
    _add(
        checks,
        group,
        "seed.trace_seed",
        "대표 추적 시드 재계산",
        trace_seed,
        M._trial_seed(base, SCENARIO_ORDER.index(M.TRACE_SCENARIO) + 1, 0),
    )
    for idx, slot in enumerate((0, 8, 68)):
        _add(
            checks,
            group,
            f"seed.message_id_trace_{slot}",
            f"추적 시드 진단 메시지 ID slot {slot}",
            SEED_CONTRACT["message_ids"][idx],
            pick_message_id(trace_seed, slot),
        )
    for idx, slot in enumerate((0, 1, 2)):
        _add(
            checks,
            group,
            f"seed.message_id_base_{slot}",
            f"기준 시드 진단 메시지 ID slot {slot}",
            SEED_CONTRACT["message_ids_base"][idx],
            pick_message_id(base, slot),
        )
    for ratio, expected in WILSON_CONTRACT.items():
        hits, _, total = ratio.partition("/")
        actual = list(wilson_interval_pct(int(hits), int(total)))
        _add(
            checks,
            group,
            f"wilson.{ratio}",
            f"Wilson 95 % 구간 재계산 {ratio}",
            expected,
            actual,
        )

    probes = M.build_probe_vectors()
    _add(
        checks,
        group,
        "probes.stored",
        "저장된 프로브 == 골든 계약",
        PROBE_CONTRACT,
        vec["probe_vectors"],
    )
    _add(
        checks,
        group,
        "probes.len",
        "고정 프로브 행 수",
        len(PROBE_CONTRACT),
        len(probes),
    )
    _add(
        checks,
        group,
        "probes.regenerated",
        "프로브 40행 재생성 일치",
        PROBE_CONTRACT,
        probes,
    )
    for idx, row in enumerate(PROBE_CONTRACT):
        actual_detail = (
            probes[idx]["detail"] if idx < len(probes) else None
        )
        _add(
            checks,
            group,
            f"probes.detail.{row['name']}",
            f"프로브 {row['name']} 관측 재생성",
            row["detail"],
            actual_detail,
        )

    # 모델 직접 실행 — 라우팅 활성화 경계와 Alive Check 타이머
    _add(
        checks,
        group,
        "model.tester_range",
        "테스터 주소 범위 0x0E00~0x0EFF",
        (True, True, True, False, False),
        (
            is_tester_address(0x0E00),
            is_tester_address(0x0EFF),
            is_tester_address(0x0E80),
            is_tester_address(0x0DFF),
            is_tester_address(0x0F00),
        ),
    )
    gw = Gateway()
    gw.step(M._conn(1), 0)
    gw.step(M._act(1, 0x0E00), 100)
    _add(
        checks,
        group,
        "model.act_registers",
        "정상 활성화 → 등록 표 0E00→소켓 1",
        {0x0E00: 1},
        dict(gw.registrations),
    )
    _add(
        checks,
        group,
        "model.view_probe_format",
        "관측 문자열 형식",
        "ACT_RSP s1 rc=10 | reg 0E00>1",
        format_probe(gw.view()),
    )
    _add(
        checks,
        group,
        "model.constants",
        "합성 상수 묶음",
        (5, 4, 900, 300, 1500, 300, 100, 20, 15, 300, 30000),
        (
            MAX_SOCKETS,
            MAX_REGISTRATIONS,
            IDLE_ALIVE_MS,
            ALIVE_TIMEOUT_MS,
            GENERAL_IDLE_MS,
            ANOMALY_LATCH_MS,
            STEP_MS,
            PHASE_STEPS,
            NUM_PHASES,
            TOTAL_STEPS,
            TOTAL_MS,
        ),
    )
    _add(
        checks,
        group,
        "model.addresses",
        "합성 주소 묶음",
        ("E000", "E400", "0E00", "0EFF", "0F00"),
        (
            f"{MD.GATEWAY_ADDRESS:04X}",
            f"{BROADCAST_ADDRESS:04X}",
            f"{MD.TESTER_ADDR_MIN:04X}",
            f"{MD.TESTER_ADDR_MAX:04X}",
            f"{MD.UNKNOWN_SOURCE_ADDRESS:04X}",
        ),
    )
    _add(
        checks,
        group,
        "model.activators",
        "허용 활성화 타입",
        ["00", "E0"],
        [f"{a:02X}" for a in ALLOWED_ACTIVATOR_TYPES],
    )
    _add(
        checks,
        group,
        "model.scenario_order",
        "시나리오 순서 15종",
        list(SCENARIO_ORDER),
        list(run["scenario_order"]),
    )
    _add(
        checks,
        group,
        "model.domain_order",
        "도메인 6종",
        list(DOMAIN_ORDER),
        list(POLICY_CONTRACT["domain_order"]),
    )
    _add(
        checks,
        group,
        "model.fault_switches",
        "결함 스위치 15종(14 + 한계 1)",
        len(SCENARIO_ORDER),
        len(MD.FAULT_SWITCHES),
    )
    _add(
        checks,
        group,
        "model.fault_domains",
        "탐지 대상 14종 모두 도메인 배정",
        14,
        len(FAULT_DOMAINS),
    )
    _add(
        checks,
        group,
        "model.limitation_has_no_domain",
        "한계 시나리오는 도메인 없음",
        False,
        LIMITATION_KEY in FAULT_DOMAINS,
    )
    _add(
        checks,
        group,
        "model.unclassified",
        "사유 분류 기본값",
        MD.UNCLASSIFIED_REASON,
        classify_mismatch(
            "IDLE", ((), (), ()), ((), (), ("X",))
        ),
    )
    monitor = RoutingMonitor()
    monitor.checkpoint(
        100, "IDLE", ref_view=((), (), ()), flt_view=((), (), ("X",))
    )
    monitor.checkpoint(
        200, "IDLE", ref_view=((), (), ()), flt_view=((), (), ())
    )
    _add(
        checks,
        group,
        "model.monitor_latch",
        "감독관 래치 해제 시각",
        (1, 200),
        (len(monitor.fault_log), monitor.latched_cleared_t),
    )
    _add(
        checks,
        group,
        "model.empty_faults",
        "빈 결함 집합",
        0,
        len(EMPTY_FAULTS),
    )
    _add(
        checks,
        group,
        "model.timeline_steps",
        "타임라인 스텝 수",
        TOTAL_STEPS,
        len(M.STEPS),
    )
    _add(
        checks,
        group,
        "model.timeline_phases",
        "타임라인 구간 수",
        NUM_PHASES,
        len({s.phase for s in M.STEPS}),
    )


# ── 정상 3갈래 ───────────────────────────────────────────────────────────────


def _normal_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "normal"
    n = run["normal"]
    _add(
        checks,
        group,
        "normal.trials",
        "정상 시행 합계(3갈래 × 200)",
        600,
        n["trials"],
    )
    _add(
        checks,
        group,
        "normal.false_alarms",
        "정상 오탐 0",
        0,
        n["false_alarms"],
    )
    _add(
        checks,
        group,
        "normal.rate",
        "오탐률 0.0 %",
        0.0,
        n["false_positive_rate_pct"],
    )
    _add(
        checks,
        group,
        "normal.wilson_upper",
        "Wilson 95 % 상한",
        0.6362,
        n["wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "normal.event_count",
        "정상 감독 이벤트 0",
        0,
        n["event_count_total"],
    )
    _add(
        checks,
        group,
        "normal.ops_sum",
        "갈래별 조작 합 == 전체",
        n["ops_total"],
        sum(int(f["ops_total"]) for f in n["families"].values()),
    )
    _add(
        checks,
        group,
        "normal.checkpoints_sum",
        "갈래별 체크포인트 합 == 전체",
        n["checkpoints_total"],
        sum(
            int(f["checkpoints_total"]) for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.op_counts_sum",
        "조작 종류 합(IDLE 제외) == 조작 합계",
        n["ops_total"],
        sum(
            int(v)
            for k, v in n["op_counts_total"].items()
            if k != "IDLE"
        ),
    )
    _add(
        checks,
        group,
        "normal.ops_per_trial_sum",
        "2 x 갈래별 시행당 조작 합 == 조작 합계",
        n["ops_total"],
        sum(
            int(f["ops_per_trial"]["median"]) * int(f["trials"])
            for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.checkpoints_per_trial",
        "전체 체크포인트 == (300 + 100 + 200)스텝 × 200 시행",
        n["checkpoints_total"],
        200 * (TOTAL_STEPS + 5 * PHASE_STEPS + 10 * PHASE_STEPS),
    )
    for family, f in n["families"].items():
        _add(
            checks,
            group,
            f"normal.{family}.trials",
            f"{family} 시행 200",
            200,
            f["trials"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.false",
            f"{family} 오탐 0",
            0,
            f["false_alarms"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.ops",
            f"{family} 조작 합(IDLE 제외)",
            f["ops_total"],
            sum(
                int(v)
                for k, v in f["op_counts_total"].items()
                if k != "IDLE"
            ),
        )
        _add(
            checks,
            group,
            f"normal.{family}.checkpoints",
            f"{family} 체크포인트 = 조작 + IDLE",
            f["checkpoints_total"],
            int(f["ops_total"]) + int(f["op_counts_total"]["IDLE"]),
        )
        _add(
            checks,
            group,
            f"normal.{family}.event_count",
            f"{family} 이벤트 0",
            0,
            f["event_count_total"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.phases",
            f"{family} 구간 수",
            len(f["phases"]),
            len(M.NORMAL_PHASES[family]),
        )
        _add(
            checks,
            group,
            f"normal.{family}.wilson",
            f"{family} Wilson 상한",
            1.8845,
            f["wilson95_upper_pct"],
        )
    counters = n["counters_ref_total"]
    _add(
        checks,
        group,
        "normal.act_ok",
        "정상 활성화 성공 합계",
        counters["act_ok"],
        sum(
            int(f["counters_ref_total"]["act_ok"])
            for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.alive_req",
        "정상 Alive Check 요청 합계",
        counters["alive_req"],
        sum(
            int(f["counters_ref_total"]["alive_req"])
            for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.retransmit_zero",
        "정상 재전송 표본 0",
        0,
        counters.get("retransmit_samples", 0),
    )
    _add(
        checks,
        group,
        "normal.leak_zero",
        "정상 등록 표 누수 0",
        0,
        counters.get("leak_kept", 0),
    )
    _add(
        checks,
        group,
        "normal.suppressed_zero",
        "정상 Alive Check 억제 0",
        0,
        counters.get("alive_suppressed", 0),
    )
    _add(
        checks,
        group,
        "normal.ignored_zero",
        "정상 시간초과 무시 0",
        0,
        counters.get("alive_timeout_ignored", 0),
    )


# ── 시나리오 15종 ────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    scn = run["scenarios"]
    total_ms = run["thresholds"]["total_ms"]
    for key in run["scenario_order"]:
        s = scn[key]
        lim = bool(s["limitation"])
        _add(
            checks,
            group,
            f"scenario.{key}.trials",
            f"{key} 시행 200",
            DEFAULT_TRIALS,
            s["trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.control_trials",
            f"{key} 대조 시행 200",
            DEFAULT_TRIALS,
            s["control_trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.control_false",
            f"{key} 대조 오탐 0",
            0,
            s["control_false_alarms"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.extra_reasons",
            f"{key} 기대 밖 사유 0",
            [],
            s["extra_reasons"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.out_of_window",
            f"{key} 창 밖 결함 이벤트 0",
            0,
            s["out_of_window_false_alarm_trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.converged_end",
            f"{key} 종료 상태 수렴 200",
            DEFAULT_TRIALS,
            s["state_converged_end"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.ops",
            f"{key} 조작 합 == 조작 종류 합(IDLE 제외)",
            s["ops"],
            sum(
                int(v)
                for k, v in s["op_counts"].items()
                if k != "IDLE"
            ),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.checkpoints",
            f"{key} 체크포인트 == 조작 + IDLE",
            s["checkpoints_total"],
            int(s["ops"]) + int(s["op_counts"]["IDLE"]),
        )
        if lim:
            _add(
                checks,
                group,
                f"scenario.{key}.limitation_zero",
                f"{key} 한계 0/200",
                (0, 0, None, 200),
                (
                    s["detected"],
                    s["event_count_total"],
                    s["first_detection_time_ms"],
                    s["recovered"],
                ),
            )
            _add(
                checks,
                group,
                f"scenario.{key}.retransmit_samples",
                f"{key} 재전송 표본 1,600",
                1600,
                s["retransmit_samples_flt"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.domains_empty",
                f"{key} 영향 도메인 없음",
                (0, []),
                (s["blast_radius"], s["affected_domains"]),
            )
            continue
        _add(
            checks,
            group,
            f"scenario.{key}.detected",
            f"{key} 탐지 200/200",
            DEFAULT_TRIALS,
            s["detected"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.isolated",
            f"{key} 격리 200",
            DEFAULT_TRIALS,
            s["isolated"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovered",
            f"{key} 복구 200",
            DEFAULT_TRIALS,
            s["recovered"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.domains",
            f"{key} 격리 도메인 == 기대 도메인",
            s["expected_domains"],
            s["affected_domains"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.blast_radius",
            f"{key} 영향 도메인 1개",
            1,
            s["blast_radius"],
        )
        first = s["first_detection_time_ms"]
        _add(
            checks,
            group,
            f"scenario.{key}.latency",
            f"{key} 탐지 지연 == 첫 탐지 - 창 시작",
            s["detection_latency_ms"],
            (
                None
                if first is None
                else int(first) - int(s["fault_start_ms"])
            ),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.first_in_window",
            f"{key} 첫 탐지가 결함 창 안",
            True,
            first is not None
            and int(s["fault_start_ms"])
            <= int(first)
            <= int(s["fault_end_ms"]),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovery_before_end",
            f"{key} 복구 시각 < 전체 길이",
            True,
            s["recovery_time_median_ms"] is not None
            and 0 < int(s["recovery_time_median_ms"]) < total_ms,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.event_per_trial",
            f"{key} 시행당 결함 이벤트 ≥ 1",
            True,
            s["event_count_per_trial"] is not None
            and float(s["event_count_per_trial"]["min"]) >= 1.0,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.fault_counts",
            f"{key} 사유별 합 == 전체 이벤트",
            s["event_count_total"],
            sum(int(v) for v in s["fault_counts_total"].values()),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.distinct_digests",
            f"{key} 시행 다이제스트 200개 모두 다름",
            DEFAULT_TRIALS,
            s["distinct_digests"],
        )


# ── 골든 계약 ────────────────────────────────────────────────────────────────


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
    digests_actual = {
        k: run["scenarios"][k]["state_digest_end"]
        for k in run["scenario_order"]
    }
    _leaf_checks(
        checks, group, "contract.digests", SCENARIO_DIGESTS, digests_actual
    )
    distinct_actual = {
        k: run["scenarios"][k]["distinct_digests"]
        for k in run["scenario_order"]
    }
    _leaf_checks(
        checks,
        group,
        "contract.distinct_digests",
        SCENARIO_DISTINCT_DIGESTS,
        distinct_actual,
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "replay"
    scn = run["scenarios"]
    rep = run["vectors"]["replay"]
    trace = run["vectors"]["trace"]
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
        "replay.digest_eq_trace",
        "재현 다이제스트 == 대표 추적 다이제스트",
        trace["state_digest_end"],
        rep["digest_a"],
    )
    _add(
        checks,
        group,
        "replay.seed_eq_trace",
        "재현 시드 == 대표 추적 시드",
        trace["seed"],
        rep["seed"],
    )
    _add(
        checks,
        group,
        "replay.seed_const",
        "대표 추적 시드 == 고정 계약",
        TRACE_SEED,
        rep["seed"],
    )
    _add(
        checks,
        group,
        "replay.scenario",
        "대표 추적 시나리오",
        M.TRACE_SCENARIO,
        rep["scenario"],
    )
    _add(
        checks,
        group,
        "trace.event_count",
        "대표 추적 결함 이벤트 수 == 계약",
        TRACE_EVENT_COUNT,
        trace["event_count"],
    )
    _add(
        checks,
        group,
        "trace.steps",
        "대표 추적 스텝 300",
        TOTAL_STEPS,
        trace["steps"],
    )
    _add(
        checks,
        group,
        "trace.phases",
        "대표 추적 구간 15",
        NUM_PHASES,
        int(trace["kinds"].get("phase", 0)),
    )
    _add(
        checks,
        group,
        "trace.fault_kinds",
        "대표 추적 결함 이벤트 kind 수 == 이벤트 수",
        trace["event_count"],
        int(trace["kinds"].get("fault", 0)),
    )
    _add(
        checks,
        group,
        "trace.first_phase",
        "대표 추적 첫 구간",
        run["scenario_order"][0],
        trace["first_phase"],
    )
    _add(
        checks,
        group,
        "trace.fault_events_sum",
        "대표 추적 사유별 합 == 이벤트 수",
        trace["event_count"],
        sum(int(v) for v in trace["fault_events"].values()),
    )
    spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    replayed = M._run_timeline(
        int(rep["seed"]),
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
    )
    _add(
        checks,
        group,
        "replay.recomputed_digest",
        "지금 다시 돌린 다이제스트 일치",
        rep["digest_a"],
        replayed["state_digest_end"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_events",
        "지금 다시 돌린 이벤트 수 일치",
        trace["event_count"],
        replayed["event_count"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_first",
        "지금 다시 돌린 첫 탐지 시각 일치",
        trace["first_event_time_ms"],
        replayed["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_recovery",
        "지금 다시 돌린 복구 시각 일치",
        trace["recovery_time_ms"],
        replayed["recovery_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_ops",
        "지금 다시 돌린 조작 수 일치",
        scn[M.TRACE_SCENARIO]["ops"] // DEFAULT_TRIALS,
        replayed["ops"],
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
        "### 차량 SW QA #26 — DoIP 라우팅 활성화·논리 주소·KeepAlive",
        (
            "가상 DoIP 게이트웨이 결함 주입 게이트 — "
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
    lines.append("- 그룹:")
    for name, row in summary["groups"].items():
        lines.append(
            f"  {name}: {row['passed']}/{row['total']}"
        )
    failed = [c for c in gate["checks"] if not c["ok"]]
    if failed:
        lines.append("- 실패:")
        for check in failed[:80]:
            lines.append(
                f"  [FAIL] {check['id']} — {check['label']} "
                f"(기대 {check['expected']} · 실측 {check['actual']})"
            )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #26 DoIP 라우팅 활성화 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument(
        "--gate-json", type=Path, default=DEFAULT_GATE_JSON
    )
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument(
        "--from-json", type=Path, help="저장된 run.json 으로 재채점"
    )
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_TRIALS
    )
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
        "experiment": MD.EXPERIMENT,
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
