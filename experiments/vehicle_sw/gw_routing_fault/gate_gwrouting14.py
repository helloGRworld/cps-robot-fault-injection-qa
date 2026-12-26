"""차량 SW QA #14 게이트 — 게이트웨이 라우팅 표 오염·필터링 누락·우선순위 역전.

`routing_sim.run_experiment()` 결과(run.json)를 입력으로 프로토콜 벡터(CRC-16
CCITT-FALSE · CRC-32/ISO-HDLC · 18바이트 PDU · 조향각 부호 · 라우팅 표 6행
다이제스트 · 컨슈머 경계 스크립트 18단계 · 스케줄러 정상/역전 순서 · Wilson
구간), 정상 흐름 3갈래, 시나리오 13종(12 탐지·복구 + 한계 1종)의 탐지·격리·
복구·지연·오버플로·표 무결성, 정확한 골든 계약, 같은 시드 재현을 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/gw_routing_fault/gate_gwrouting14.py \\
        --json reports/vehicle-sw-gwrouting14/run.json \\
        --gate-json reports/vehicle-sw-gwrouting14/gate.json \\
        --txt reports/vehicle-sw-gwrouting14/gate-run.txt
    python3 experiments/vehicle_sw/gw_routing_fault/gate_gwrouting14.py \\
        --from-json reports/vehicle-sw-gwrouting14/run.json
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

from experiments.vehicle_sw.gw_routing_fault import routing_sim as M
from experiments.vehicle_sw.gw_routing_fault.gw_routing import (
    CONSUMER_NAMES,
    DEFAULT_TRIALS,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-gwrouting14" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-gwrouting14" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-gwrouting14" / "gate-run.txt"

# @@GOLDEN_BLOCK_BEGIN@@
VECTOR_CONTRACT: dict[str, Any] = {
    'crc': {
        'crc16_ccitt_false_123456789': '29B1',
        'crc16_empty': 'FFFF',
        'crc32_iso_hdlc_123456789': 'CBF43926',
        'crc32_empty': '00000000',
    },
    'pdu': {
        'hex': '0001200005010801001800B4000300007407',
        'len': 18,
        'body_hex': '0001200005010801001800B400030000',
        'crc_hex': '7407',
        'src_port': 'PT',
        'msg_id': 288,
        'seq': 5,
        'priority': 1,
        'dlc': 8,
        'flags': 1,
        'safety': True,
        'crc_ok': True,
        'signals': [24, 180, 3],
        'flipped_crc_ok': False,
    },
    'pdu_steer': {
        'hex': '0101210007010801FB2E0032012C0000F134',
        'src_port': 'CH',
        'signals': [-1234, 50, 300],
    },
    'table': {
        'rows': 6,
        'digest': 'DA3B5F4F',
        'msg_ids': [288, 289, 544, 545, 546, 800],
        'priorities': {
            '120': 1,
            '121': 1,
            '220': 5,
            '221': 5,
            '222': 5,
            '320': 6,
        },
        'dsts': {
            '120': 'ADAS',
            '121': 'ADAS',
            '220': 'BODY',
            '221': 'BODY',
            '222': 'BODY',
            '320': 'DIAG',
        },
        'mirror_digest_differs': True,
        'mirror_rows': 7,
        'canonical_len': 405,
    },
    'consumer': {
        'trace': [
            {
                'step': 'good_0',
                'tuple': [True, None, 'NOMINAL', 0],
            },
            {
                'step': 'good_1',
                'tuple': [True, None, 'NOMINAL', 1],
            },
            {
                'step': 'gap_3_delta2',
                'tuple': [True, None, 'NOMINAL', 3],
            },
            {
                'step': 'dup_3',
                'tuple': [False, 'duplicate_delivery', 'WARN', 3],
            },
            {
                'step': 'good_4',
                'tuple': [True, None, 'NOMINAL', 4],
            },
            {
                'step': 'jump_10',
                'tuple': [False, 'sequence_error', 'WARN', 10],
            },
            {
                'step': 'good_11',
                'tuple': [True, None, 'NOMINAL', 11],
            },
            {
                'step': 'leak_door',
                'tuple': [False, 'route_leak', 'WARN', None],
            },
            {
                'step': 'leak_door_again',
                'tuple': [False, 'route_leak', 'SAFE', None],
            },
            {
                'step': 'heal_12',
                'tuple': [True, None, 'SAFE', 12],
            },
            {
                'step': 'heal_13',
                'tuple': [True, None, 'SAFE', 13],
            },
            {
                'step': 'heal_14',
                'tuple': [True, None, 'NOMINAL', 14],
            },
            {
                'step': 'spoof_15',
                'tuple': [False, 'source_mismatch', 'WARN', 14],
            },
            {
                'step': 'short_15',
                'tuple': [False, 'pdu_length_error', 'SAFE', 14],
            },
            {
                'step': 'good_15',
                'tuple': [True, None, 'SAFE', 15],
            },
            {
                'step': 'range_16',
                'tuple': [False, 'plausibility_range_error', 'WARN', 16],
            },
            {
                'step': 'good_17',
                'tuple': [True, None, 'NOMINAL', 17],
            },
            {
                'step': 'steer_good_0',
                'tuple': [True, None, 'NOMINAL', 0],
            },
        ],
        'timeout': {
            'state_129': 'NOMINAL',
            'state_130': 'SAFE',
            'fault_counts': {
                'route_loss': 2,
            },
            'after': {
                'accepted': True,
                'reason': None,
                'resyncs': 1,
                'state': 'SAFE',
            },
        },
    },
    'scheduler': {
        'normal_order': ['BRAKE_REQ', 'DOOR_STATUS', 'DIAG_HEARTBEAT'],
        'inverted_order': ['DIAG_HEARTBEAT', 'DOOR_STATUS', 'BRAKE_REQ'],
        'waiting_after_safety': 1,
        'waiting_after_dequeue': 0,
        'overflow_results': [True, True, True, True, True, True, True, True, False],
        'overflow_counts': 1,
        'max_depth': 8,
        'max_total_depth': 8,
    },
    'fault_codes': {
        'route_leak': 'E301',
        'route_loss': 'E307',
        'priority_inversion': 'E401',
        'route_table_integrity_error': 'E404',
    },
    'wilson': {
        'zero_n600': [0.0, 0.6362],
        'zero_n200': [0.0, 1.8845],
        'full_n200': [98.1155, 100.0],
        'n180_n200': [85.0594, 93.433],
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'message_period_ms': 10,
    'egress_slot_ms': 1,
    'priority_levels': 8,
    'queue_capacity_per_priority': 8,
    'message_timeout_ms': 30,
    'safe_error_threshold': 2,
    'heal_valid_frames': 3,
    'max_tolerated_gap': 2,
    'counter_mod': 65536,
    'audit_period_ms': 50,
    'audit_phase_ms': 25,
    'gw_anomaly_clear_ms': 10,
    'latency_budget_adas_ms': 20,
    'latency_budget_body_ms': 50,
    'latency_budget_diag_ms': 50,
    'fault_start_ms': 300,
    'fault_end_ms': 600,
    'burst_end_ms': 330,
    'sim_end_ms': 1200,
    'short_dlc': 6,
    'spoof_offset_ms': 7,
    'table_reload_at_ms': 400,
    'pdu_len': 18,
    'payload_len': 8,
    'source_port_count': 3,
    'consumer_count': 3,
    'message_count': 6,
    'golden_table_digest': 'DA3B5F4F',
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'frames_published': 430800,
    'accepted_total': 430133,
    'rejected_total': 0,
    'tolerated_drops': 1200,
    'resyncs': 0,
    'counter_wraps': 204,
    'drops_injected': 1200,
    'table_reloads': 200,
    'inversion_events': 0,
    'latency_violation_total': 0,
    'queue_overflow_total': 0,
    'audit_failures': 0,
    'max_queue_depth': 6,
    'max_level_depth': 3,
    'max_latency_ms': 6,
    'reasons': [],
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_staggered_flow': {
        'trials': 200,
        'false_alarms': 0,
        'frames_published_total': 144000,
        'accepted_total': 143879,
        'accepted_by_consumer': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
        'frames_per_trial': {
            'median': 720.0,
            'min': 720.0,
            'max': 720.0,
        },
        'rejected_total': 0,
        'tolerated_gaps_total': 0,
        'resyncs_total': 0,
        'counter_wraps_total': 1,
        'drops_injected_total': 0,
        'table_reloads_total': 0,
        'inversion_events_total': 0,
        'latency_violation_total': 0,
        'queue_overflow_total': 0,
        'audit_failures_total': 0,
        'max_queue_depth': 1,
        'max_level_depth': 1,
        'max_latency_ms': 1,
    },
    'normal_phase_collision_queueing': {
        'trials': 200,
        'false_alarms': 0,
        'frames_published_total': 144000,
        'accepted_total': 143575,
        'accepted_by_consumer': {
            'ADAS': {
                'median': 240.0,
                'min': 238.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 359.0,
                'min': 357.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 119.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
        'frames_per_trial': {
            'median': 720.0,
            'min': 720.0,
            'max': 720.0,
        },
        'rejected_total': 0,
        'tolerated_gaps_total': 0,
        'resyncs_total': 0,
        'counter_wraps_total': 2,
        'drops_injected_total': 0,
        'table_reloads_total': 0,
        'inversion_events_total': 0,
        'latency_violation_total': 0,
        'queue_overflow_total': 0,
        'audit_failures_total': 0,
        'max_queue_depth': 6,
        'max_level_depth': 3,
        'max_latency_ms': 6,
    },
    'normal_single_gap_wrap_and_reload': {
        'trials': 200,
        'false_alarms': 0,
        'frames_published_total': 142800,
        'accepted_total': 142679,
        'accepted_by_consumer': {
            'ADAS': {
                'median': 238.0,
                'min': 237.0,
                'max': 238.0,
            },
            'BODY': {
                'median': 357.0,
                'min': 356.0,
                'max': 357.0,
            },
            'DIAG': {
                'median': 119.0,
                'min': 118.0,
                'max': 119.0,
            },
        },
        'frames_per_trial': {
            'median': 714.0,
            'min': 714.0,
            'max': 714.0,
        },
        'rejected_total': 0,
        'tolerated_gaps_total': 1200,
        'resyncs_total': 0,
        'counter_wraps_total': 201,
        'drops_injected_total': 1200,
        'table_reloads_total': 200,
        'inversion_events_total': 0,
        'latency_violation_total': 0,
        'queue_overflow_total': 0,
        'audit_failures_total': 0,
        'max_queue_depth': 1,
        'max_level_depth': 1,
        'max_latency_ms': 1,
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'route_poison_steer_to_body': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS', 'BODY'],
        'blast_radius': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'first_detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 25.0,
            'min': 25.0,
            'max': 30.0,
        },
        'recovery_latency_ms': {
            'median': 30.0,
            'min': 25.0,
            'max': 34.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:route_loss': 200,
            'BODY:route_leak': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 210.0,
                'min': 209.0,
                'max': 210.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'route_poison_brake_mirror_duplicate': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['BODY'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 7.5,
            'min': 2.0,
            'max': 11.0,
        },
        'consumer_first_latency_ms': {
            'median': 7.5,
            'min': 2.0,
            'max': 11.0,
        },
        'detection_latency_ms': {
            'median': 25.0,
            'min': 25.0,
            'max': 25.0,
        },
        'recovery_latency_ms': {
            'median': 27.5,
            'min': 24.0,
            'max': 33.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'BODY:route_leak': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 2,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'max_level_depth': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'audit_failures': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'route_poison_swap_brake_door': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS', 'BODY'],
        'blast_radius': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'first_detection_latency_ms': {
            'median': 3.0,
            'min': 1.0,
            'max': 6.0,
        },
        'consumer_first_latency_ms': {
            'median': 3.0,
            'min': 1.0,
            'max': 6.0,
        },
        'detection_latency_ms': {
            'median': 28.0,
            'min': 25.0,
            'max': 30.0,
        },
        'recovery_latency_ms': {
            'median': 27.0,
            'min': 25.0,
            'max': 30.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:route_leak': 200,
            'ADAS:route_loss': 200,
            'BODY:route_leak': 200,
            'BODY:route_loss': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 210.0,
                'min': 209.0,
                'max': 210.0,
            },
            'BODY': {
                'median': 330.0,
                'min': 329.0,
                'max': 330.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'route_poison_source_field': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 25.0,
            'min': 21.0,
            'max': 25.0,
        },
        'consumer_first_latency_ms': {
            'median': 26.0,
            'min': 21.0,
            'max': 30.0,
        },
        'detection_latency_ms': {
            'median': 26.0,
            'min': 25.0,
            'max': 30.0,
        },
        'recovery_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:route_loss': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 210.0,
                'min': 209.0,
                'max': 210.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'route_poison_diag_hb_to_adas': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS', 'DIAG'],
        'blast_radius': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'first_detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 25.0,
            'min': 25.0,
            'max': 30.0,
        },
        'recovery_latency_ms': {
            'median': 30.0,
            'min': 30.0,
            'max': 34.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:route_leak': 200,
            'DIAG:route_loss': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 90.0,
                'min': 89.0,
                'max': 90.0,
            },
        },
    },
    'filter_omit_range_brake_pct': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 6.5,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 6.5,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 6.5,
            'min': 1.0,
            'max': 10.0,
        },
        'recovery_latency_ms': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:plausibility_range_error': 200,
        },
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 210.0,
                'min': 209.0,
                'max': 210.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'filter_omit_dlc_check': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'recovery_latency_ms': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'extra_reasons': ['ADAS:sequence_error'],
        'reason_hist': {
            'ADAS:pdu_length_error': 200,
            'ADAS:sequence_error': 200,
        },
        'resyncs': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 209.0,
                'min': 208.0,
                'max': 209.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'filter_omit_source_allowlist': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 10.0,
        },
        'recovery_latency_ms': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'ADAS:source_mismatch': 200,
        },
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'filter_omit_range_climate_temp': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['BODY'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 6.0,
            'min': 1.0,
            'max': 10.0,
        },
        'consumer_first_latency_ms': {
            'median': 6.0,
            'min': 1.0,
            'max': 10.0,
        },
        'detection_latency_ms': {
            'median': 6.0,
            'min': 1.0,
            'max': 10.0,
        },
        'recovery_latency_ms': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'BODY:plausibility_range_error': 200,
        },
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 330.0,
                'min': 329.0,
                'max': 330.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'priority_inversion_with_body_burst': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS', 'BODY', 'DIAG'],
        'blast_radius': {
            'median': 2.0,
            'min': 2.0,
            'max': 3.0,
        },
        'first_detection_latency_ms': {
            'median': 3.0,
            'min': 0.0,
            'max': 7.0,
        },
        'consumer_first_latency_ms': {
            'median': 24.0,
            'min': 21.0,
            'max': 28.0,
        },
        'detection_latency_ms': {
            'median': 30.0,
            'min': 30.0,
            'max': 30.0,
        },
        'recovery_latency_ms': {
            'median': 5.0,
            'min': 1.0,
            'max': 8.0,
        },
        'extra_reasons': ['BODY:route_loss', 'BODY:sequence_error', 'DIAG:route_loss'],
        'reason_hist': {
            'ADAS:route_loss': 200,
            'BODY:route_loss': 70,
            'BODY:sequence_error': 152,
            'DIAG:route_loss': 51,
            'gw:latency_budget_exceeded': 200,
            'gw:priority_inversion': 200,
            'gw:queue_overflow': 200,
        },
        'resyncs': {
            'median': 4.0,
            'min': 3.0,
            'max': 5.0,
        },
        'tolerated_gaps': {
            'median': 0.5,
            'min': 0.0,
            'max': 2.0,
        },
        'inversion_events': {
            'median': 27.0,
            'min': 23.0,
            'max': 30.0,
        },
        'latency_violations': {
            'ADAS': 522,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 522,
        'max_latency_ms': {
            'median': 28.0,
            'min': 24.0,
            'max': 31.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 31,
            'BODY': 19,
            'DIAG': 25,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 739,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 4.0,
            'min': 3.0,
            'max': 4.0,
        },
        'max_queue_depth': {
            'median': 14.0,
            'min': 14.0,
            'max': 15.0,
        },
        'max_level_depth': {
            'median': 8.0,
            'min': 8.0,
            'max': 8.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 382.0,
                'min': 381.0,
                'max': 383.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'priority_inversion_phase_collision': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 3.0,
            'min': 0.0,
            'max': 8.0,
        },
        'consumer_first_latency_ms': None,
        'detection_latency_ms': {
            'median': 3.0,
            'min': 0.0,
            'max': 8.0,
        },
        'recovery_latency_ms': {
            'median': 10.0,
            'min': 10.0,
            'max': 10.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'gw:priority_inversion': 200,
        },
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 120.0,
            'min': 118.0,
            'max': 121.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 6,
            'BODY': 6,
            'DIAG': 6,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 6.0,
            'min': 6.0,
            'max': 6.0,
        },
        'max_level_depth': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 238.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 357.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 119.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'priority_poison_safety_demoted_with_burst': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': ['ADAS', 'DIAG'],
        'blast_radius': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'first_detection_latency_ms': {
            'median': 2.0,
            'min': 0.0,
            'max': 7.0,
        },
        'consumer_first_latency_ms': {
            'median': 22.0,
            'min': 21.0,
            'max': 25.0,
        },
        'detection_latency_ms': {
            'median': 53.0,
            'min': 52.0,
            'max': 55.0,
        },
        'recovery_latency_ms': {
            'median': 18.0,
            'min': 8.0,
            'max': 18.0,
        },
        'extra_reasons': ['ADAS:sequence_error'],
        'reason_hist': {
            'ADAS:route_loss': 200,
            'ADAS:sequence_error': 200,
            'DIAG:route_loss': 200,
            'gw:latency_budget_exceeded': 200,
            'gw:priority_inversion': 200,
            'gw:route_table_integrity_error': 200,
        },
        'resyncs': {
            'median': 11.0,
            'min': 11.0,
            'max': 11.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 50.0,
            'min': 48.0,
            'max': 55.0,
        },
        'latency_violations': {
            'ADAS': 1200,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 1200,
        'max_latency_ms': {
            'median': 52.0,
            'min': 48.0,
            'max': 56.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 56,
            'BODY': 9,
            'DIAG': 43,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 16.0,
            'min': 16.0,
            'max': 16.0,
        },
        'max_level_depth': {
            'median': 7.0,
            'min': 7.0,
            'max': 7.0,
        },
        'audit_failures': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 232.0,
                'min': 231.0,
                'max': 232.0,
            },
            'BODY': {
                'median': 387.0,
                'min': 386.0,
                'max': 387.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
    'priority_inversion_staggered_no_burst': {
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_consumers': [],
        'blast_radius': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'first_detection_latency_ms': None,
        'consumer_first_latency_ms': None,
        'detection_latency_ms': None,
        'recovery_latency_ms': None,
        'extra_reasons': [],
        'reason_hist': {},
        'resyncs': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'tolerated_gaps': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'inversion_events': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'latency_violations': {
            'ADAS': 0,
            'BODY': 0,
            'DIAG': 0,
        },
        'latency_violation_total': 0,
        'max_latency_ms': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_latency_by_consumer': {
            'ADAS': 1,
            'BODY': 1,
            'DIAG': 1,
        },
        'queue_overflows': {
            '0': 0,
            '1': 0,
            '2': 0,
            '3': 0,
            '4': 0,
            '5': 0,
            '6': 0,
            '7': 0,
        },
        'queue_overflow_per_trial': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'max_queue_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'max_level_depth': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'audit_failures': {
            'median': 0.0,
            'min': 0.0,
            'max': 0.0,
        },
        'final_states': {
            'ADAS': ['NOMINAL'],
            'BODY': ['NOMINAL'],
            'DIAG': ['NOMINAL'],
        },
        'accepted_counts': {
            'ADAS': {
                'median': 240.0,
                'min': 239.0,
                'max': 240.0,
            },
            'BODY': {
                'median': 360.0,
                'min': 359.0,
                'max': 360.0,
            },
            'DIAG': {
                'median': 120.0,
                'min': 119.0,
                'max': 120.0,
            },
        },
    },
}
TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 12,
    'limitation_scenarios': 1,
    'target_trials': 2400,
    'detected': 2400,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.8402,
    'isolated': 2400,
    'recovered': 2400,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_trials': 2600,
    'control_false_alarms': 0,
    'normal_trials': 600,
    'normal_false_alarms': 0,
    'normal_wilson95_upper_pct': 0.6362,
    'inversion_events': 39496,
    'latency_violations': 1722,
    'queue_overflows': 739,
    'audit_failures': 6200,
    'resyncs': 4151,
    'tolerated_gaps': 139,
}
META_CONTRACT: dict[str, Any] = {
    'title': (
        '차량 SW QA #14: 게이트웨이 라우팅 표 오염·필터링 누락·우선순위 역전 '
        '결함 주입'
    ),
    'experiment': 'vehicle_sw/gw_routing_fault',
    'schema_version': 1,
    'base_seed': 20261237,
    'scenario_order': [
        'route_poison_steer_to_body',
        'route_poison_brake_mirror_duplicate',
        'route_poison_swap_brake_door',
        'route_poison_source_field',
        'route_poison_diag_hb_to_adas',
        'filter_omit_range_brake_pct',
        'filter_omit_dlc_check',
        'filter_omit_source_allowlist',
        'filter_omit_range_climate_temp',
        'priority_inversion_with_body_burst',
        'priority_inversion_phase_collision',
        'priority_poison_safety_demoted_with_burst',
        'priority_inversion_staggered_no_burst',
    ],
    'scenario_meta': {
        'route_poison_steer_to_body': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': [
                'ADAS:route_loss',
                'BODY:route_leak',
                'gw:route_table_integrity_error',
            ],
            'expected_affected': ['ADAS', 'BODY'],
            'detect_expected': True,
            'limitation': False,
        },
        'route_poison_brake_mirror_duplicate': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['BODY:route_leak', 'gw:route_table_integrity_error'],
            'expected_affected': ['BODY'],
            'detect_expected': True,
            'limitation': False,
        },
        'route_poison_swap_brake_door': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': [
                'ADAS:route_leak',
                'ADAS:route_loss',
                'BODY:route_leak',
                'BODY:route_loss',
                'gw:route_table_integrity_error',
            ],
            'expected_affected': ['ADAS', 'BODY'],
            'detect_expected': True,
            'limitation': False,
        },
        'route_poison_source_field': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['ADAS:route_loss', 'gw:route_table_integrity_error'],
            'expected_affected': ['ADAS'],
            'detect_expected': True,
            'limitation': False,
        },
        'route_poison_diag_hb_to_adas': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': [
                'ADAS:route_leak',
                'DIAG:route_loss',
                'gw:route_table_integrity_error',
            ],
            'expected_affected': ['ADAS', 'DIAG'],
            'detect_expected': True,
            'limitation': False,
        },
        'filter_omit_range_brake_pct': {
            'family': 'filter_omit',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['ADAS:plausibility_range_error'],
            'expected_affected': ['ADAS'],
            'detect_expected': True,
            'limitation': False,
        },
        'filter_omit_dlc_check': {
            'family': 'filter_omit',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['ADAS:pdu_length_error'],
            'expected_affected': ['ADAS'],
            'detect_expected': True,
            'limitation': False,
        },
        'filter_omit_source_allowlist': {
            'family': 'filter_omit',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['ADAS:source_mismatch'],
            'expected_affected': ['ADAS'],
            'detect_expected': True,
            'limitation': False,
        },
        'filter_omit_range_climate_temp': {
            'family': 'filter_omit',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['BODY:plausibility_range_error'],
            'expected_affected': ['BODY'],
            'detect_expected': True,
            'limitation': False,
        },
        'priority_inversion_with_body_burst': {
            'family': 'priority_inversion',
            'fault_start_ms': 300,
            'fault_end_ms': 330,
            'expected_reasons': [
                'ADAS:route_loss',
                'gw:latency_budget_exceeded',
                'gw:priority_inversion',
                'gw:queue_overflow',
            ],
            'expected_affected': ['ADAS', 'BODY', 'DIAG'],
            'detect_expected': True,
            'limitation': False,
        },
        'priority_inversion_phase_collision': {
            'family': 'priority_inversion',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['gw:priority_inversion'],
            'expected_affected': ['ADAS'],
            'detect_expected': True,
            'limitation': False,
        },
        'priority_poison_safety_demoted_with_burst': {
            'family': 'table_poison',
            'fault_start_ms': 300,
            'fault_end_ms': 330,
            'expected_reasons': [
                'ADAS:route_loss',
                'DIAG:route_loss',
                'gw:latency_budget_exceeded',
                'gw:priority_inversion',
                'gw:route_table_integrity_error',
            ],
            'expected_affected': ['ADAS', 'DIAG'],
            'detect_expected': True,
            'limitation': False,
        },
        'priority_inversion_staggered_no_burst': {
            'family': 'limitation',
            'fault_start_ms': 300,
            'fault_end_ms': 600,
            'expected_reasons': ['gw:priority_inversion', 'gw:latency_budget_exceeded'],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
TRACE_CONTRACT: dict[str, Any] = {
    'first_fault': {
        't': 303,
        'kind': 'fault',
        'port': 'BODY',
        'detail': 'route_leak',
    },
    'first_gw_fault': {
        't': 325,
        'kind': 'gw_fault',
        'port': '-',
        'detail': 'route_table_integrity_error',
    },
    'first_audit': {
        't': 325,
        'kind': 'audit',
        'port': '-',
        'detail': 'MISMATCH',
    },
    'event_count': 105,
    'kinds': ['audit', 'fault', 'gw_fault', 'state', 'timeout'],
    'adas_states': [[323, 'SAFE'], [351, 'NOMINAL']],
    'body_state_count': 60,
    'audit_times': [325, 375, 425, 475, 525, 575],
}
REPLAY_CONTRACT: dict[str, Any] = {
    'digest': '79364eda22a797c8a662f722f5c701a25eb58beda36a3abc97dce08ce697a08b',
    'scenario': 'route_poison_steer_to_body',
    'seed': 20261297824214,
    'target_trials': 2400,
    'detected': 2400,
    'limitation_detected': 0,
    'detection_rate_pct': 100.0,
    'isolated': 2400,
    'recovered': 2400,
    'target_reason_count': 29,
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
    for section in (
        "crc",
        "pdu",
        "pdu_steer",
        "table",
        "scheduler",
        "fault_codes",
        "wilson",
    ):
        _leaf_checks(
            checks, "model", section, VECTOR_CONTRACT[section], vec[section]
        )

    steps = vec["consumer"]["trace"]
    for expected in VECTOR_CONTRACT["consumer"]["trace"]:
        step = expected["step"]
        found = next((s for s in steps if s["step"] == step), None)
        actual_tuple = None
        if found is not None:
            actual_tuple = [
                found["accepted"],
                found["reason"],
                found["state"],
                found["last_seq"],
            ]
        _add(
            checks,
            "model",
            f"consumer.trace.{step}",
            f"컨슈머 스크립트 {step} (수용·사유·상태·마지막 시퀀스)",
            expected["tuple"],
            actual_tuple,
        )
    timeout = vec["consumer"]["timeout"]
    golden_timeout = VECTOR_CONTRACT["consumer"]["timeout"]
    _add(
        checks,
        "model",
        "consumer.timeout.state_129",
        "타임아웃 29 ms 시점 상태",
        golden_timeout["state_129"],
        timeout["state_129"],
    )
    _add(
        checks,
        "model",
        "consumer.timeout.state_130",
        "타임아웃 30 ms 시점 상태",
        golden_timeout["state_130"],
        timeout["state_130"],
    )
    _leaf_checks(
        checks,
        "model",
        "consumer.timeout.fault_counts",
        golden_timeout["fault_counts"],
        timeout["fault_counts"],
    )
    _leaf_checks(
        checks,
        "model",
        "consumer.timeout.after",
        golden_timeout["after"],
        timeout["after"],
    )
    _add(
        checks,
        "model",
        "consumer.trace_steps",
        "컨슈머 스크립트 단계 수",
        len(VECTOR_CONTRACT["consumer"]["trace"]),
        len(steps),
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
        states = fam.get("final_states") if isinstance(fam, dict) else None
        _add(
            checks,
            "normal",
            f"family.{family}.final_nominal",
            f"{family} 종료 상태 전부 NOMINAL",
            {c: ["NOMINAL"] for c in CONSUMER_NAMES},
            states,
        )
        _add(
            checks,
            "normal",
            f"family.{family}.zero_false_alarms",
            f"{family} 오탐 0",
            0,
            fam.get("false_alarms") if isinstance(fam, dict) else None,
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
                hist.get(reason) == s["trials"] for reason in spec.expected_reasons
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.expected_reasons_all_trials",
                f"{key} 기대 사유 전부 200/200 시행에서 관측",
                True,
                all_seen,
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
                f"scenario.{key}.limitation_no_inversion",
                f"{key} 한계 시나리오는 역전 사건 0",
                0,
                s["inversion_events"]["max"],
            )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    _add(
        checks,
        "contract",
        "meta.title",
        "제목",
        META_CONTRACT["title"],
        run["title"],
    )
    _add(
        checks,
        "contract",
        "meta.experiment",
        "실험 경로",
        META_CONTRACT["experiment"],
        run["experiment"],
    )
    _add(
        checks,
        "contract",
        "meta.schema_version",
        "스키마 버전",
        META_CONTRACT["schema_version"],
        run["schema_version"],
    )
    _add(
        checks,
        "contract",
        "meta.base_seed",
        "고정 시드 20261237",
        META_CONTRACT["base_seed"],
        run["base_seed"],
    )
    _add(
        checks,
        "contract",
        "meta.scenario_order",
        "시나리오 순서 13종",
        META_CONTRACT["scenario_order"],
        run["scenario_order"],
    )
    _add(
        checks,
        "contract",
        "meta.thresholds_equal",
        "임계 블록이 계약과 같음",
        THRESHOLD_CONTRACT,
        run["thresholds"],
    )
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
    _add(
        checks,
        "contract",
        "trace.first_fault",
        "대표 시행 첫 결함 이벤트",
        TRACE_CONTRACT["first_fault"],
        trace["first_fault"],
    )
    _add(
        checks,
        "contract",
        "trace.first_gw_fault",
        "대표 시행 첫 게이트웨이 결함",
        TRACE_CONTRACT["first_gw_fault"],
        trace["first_gw_fault"],
    )
    _add(
        checks,
        "contract",
        "trace.first_audit",
        "대표 시행 첫 표 무결성 불일치",
        TRACE_CONTRACT["first_audit"],
        trace["first_audit"],
    )
    _add(
        checks,
        "contract",
        "trace.event_count",
        "대표 시행 추적 이벤트 수",
        TRACE_CONTRACT["event_count"],
        len(trace["events"]),
    )
    kinds = sorted({ev["kind"] for ev in trace["events"]})
    _add(
        checks,
        "contract",
        "trace.kinds",
        "추적 이벤트 종류",
        TRACE_CONTRACT["kinds"],
        kinds,
    )
    _add(
        checks,
        "contract",
        "trace.adas_states",
        "대표 시행 ADAS 상태 전이 열",
        TRACE_CONTRACT["adas_states"],
        [
            [ev["t"], ev["detail"]]
            for ev in trace["events"]
            if ev["kind"] == "state" and ev["port"] == "ADAS"
        ],
    )
    _add(
        checks,
        "contract",
        "trace.body_state_count",
        "대표 시행 BODY 상태 전이 수",
        TRACE_CONTRACT["body_state_count"],
        sum(
            1
            for ev in trace["events"]
            if ev["kind"] == "state" and ev["port"] == "BODY"
        ),
    )
    _add(
        checks,
        "contract",
        "trace.audit_times",
        "대표 시행 표 무결성 불일치 검사 시각",
        TRACE_CONTRACT["audit_times"],
        [
            ev["t"]
            for ev in trace["events"]
            if ev["kind"] == "audit"
        ],
    )


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]
    rp = vec["replay"]
    _add(
        checks,
        "replay",
        "replay.equal",
        "같은 시드 두 번 실행 결과 동일",
        True,
        rp["equal"],
    )
    _add(
        checks,
        "replay",
        "replay.digest_matches",
        "재현 다이제스트가 골든과 같음",
        REPLAY_CONTRACT["digest"],
        rp["digest_a"],
    )
    _add(
        checks,
        "replay",
        "replay.digest_b_matches",
        "두 번째 실행 다이제스트도 같음",
        REPLAY_CONTRACT["digest"],
        rp["digest_b"],
    )
    _add(
        checks,
        "replay",
        "replay.scenario",
        "재현 대상 시나리오",
        REPLAY_CONTRACT["scenario"],
        rp["scenario"],
    )
    _add(
        checks,
        "replay",
        "replay.seed",
        "재현 시드",
        REPLAY_CONTRACT["seed"],
        rp["seed"],
    )

    scenarios = run["scenarios"]
    order = run["scenario_order"]
    target_keys = [k for k in order if scenarios[k]["detect_expected"]]
    limit_keys = [k for k in order if scenarios[k]["limitation"]]
    totals = run["totals"]
    _add(
        checks,
        "replay",
        "replay.recompute_target_trials",
        "탐지 대상 시행 합 재계산 = 골든",
        REPLAY_CONTRACT["target_trials"],
        sum(scenarios[k]["trials"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_detected",
        "탐지 합 재계산 = 골든",
        REPLAY_CONTRACT["detected"],
        sum(scenarios[k]["detected"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_limitation",
        "한계 탐지 합 재계산 = 0",
        REPLAY_CONTRACT["limitation_detected"],
        sum(scenarios[k]["detected"] for k in limit_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_control",
        "대조 시행 합 재계산 = 합계와 일치",
        totals["control_trials"],
        sum(scenarios[k]["control_trials"] for k in order),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_control_fa",
        "대조 오탐 합 재계산 = 0",
        totals["control_false_alarms"],
        sum(scenarios[k]["control_false_alarms"] for k in order),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_isolated",
        "격리 합 재계산 = 골든",
        REPLAY_CONTRACT["isolated"],
        sum(scenarios[k]["isolated"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_recovered",
        "복구 합 재계산 = 골든",
        REPLAY_CONTRACT["recovered"],
        sum(scenarios[k]["recovered"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_detection_rate",
        "탐지율 재계산 = 골든",
        REPLAY_CONTRACT["detection_rate_pct"],
        round(
            100.0
            * sum(scenarios[k]["detected"] for k in target_keys)
            / sum(scenarios[k]["trials"] for k in target_keys),
            4,
        ),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_queue_overflows",
        "큐 오버플로 합 재계산 = 합계와 일치",
        totals["queue_overflows"],
        sum(
            sum(scenarios[k]["queue_overflows"].values()) for k in order
        ),
    )
    n_reasons = sum(len(scenarios[k]["expected_reasons"]) for k in target_keys)
    _add(
        checks,
        "replay",
        "replay.expected_reason_count",
        "탐지 대상 기대 사유 총수",
        REPLAY_CONTRACT["target_reason_count"],
        n_reasons,
    )
    _add(
        checks,
        "replay",
        "replay.normal_false_alarms_from_families",
        "정상 오탐 합 재계산 = 0",
        0,
        sum(f["false_alarms"] for f in run["normal"]["families"].values()),
    )
    _add(
        checks,
        "replay",
        "replay.trace_order",
        "첫 결함이 첫 감독관 결함보다 먼저",
        True,
        vec["trace"]["first_fault"]["t"] < vec["trace"]["first_gw_fault"]["t"],
    )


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
        "### 차량 SW QA #14 — 게이트웨이 라우팅 표 오염·필터링 누락·우선순위 역전",
        f"라우팅 결함 주입 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms | 완료 ms | 복구 ms "
        "| 대조 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_latency_ms"]
        dl = s["detection_latency_ms"]
        rl = s["recovery_latency_ms"]
        fd_text = "—" if fd is None else f"{fd['min']}~{fd['median']}~{fd['max']}"
        dl_text = "—" if dl is None else f"{dl['median']}"
        rl_text = "—" if rl is None else f"{rl['median']}"
        blast = s["blast_radius"]
        blast_text = "—" if blast is None else f"{int(blast['median'])}"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {blast_text} | {fd_text} | "
            f"{dl_text} | {rl_text} | "
            f"{s['control_false_alarms']}/{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, Wilson 상한 "
        f"{n['wilson95_upper_pct']} %) · 프레임 {n['frames_published']:,} · "
        f"수용 {n['accepted_total']:,} · 허용 갭 {n['tolerated_drops']:,}"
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
        description="차량 SW QA #14 게이트웨이 라우팅 게이트"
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
        "experiment": "vehicle_sw/gw_routing_fault",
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
