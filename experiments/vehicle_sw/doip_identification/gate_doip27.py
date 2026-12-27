"""차량 SW QA #27 — DoIP 차량 식별·엔티티 상태 질의 결함 주입 게이트.

run.json(또는 --from-json)을 다섯 그룹(모델·벡터, 정상 3갈래, 시나리오 17종,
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

from experiments.vehicle_sw.doip_identification import doip_id_model as MD
from experiments.vehicle_sw.doip_identification import doip_id_sim as M
from experiments.vehicle_sw.doip_identification.doip_id_model import (
    ANNOUNCE_COUNT,
    ANNOUNCE_INTERVAL_MS,
    ANOMALY_LATCH_MS,
    BODY_LA,
    CHASSIS_LA,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    GATEWAY_LA,
    LIMITATION_KEY,
    NODE_ORDER,
    NUM_PHASES,
    OP_IDLE,
    OP_KINDS,
    PHASE_STEPS,
    POWER_NOT_READY,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    UDP_SAMPLES_PER_FRAME,
    UNCLASSIFIED_REASON,
    VIN_LENGTH,
    DiscoveryMonitor,
    Segment,
    classify_mismatch,
    format_probe,
    format_view,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-doip27/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-doip27/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-doip27/gate-run.txt")

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #27: DoIP 차량 식별·엔티티 상태 질의 결함 주입',
    'experiment': 'vehicle_sw/doip_identification',
    'schema_version': 1,
    'base_seed': 20261250,
    'scenario_order': [
        'announcement_missing',
        'announcement_duplicate',
        'announcement_wrong_vin',
        'announcement_wrong_la',
        'announcement_wrong_eid',
        'announcement_wrong_far',
        'vid_req_node_silent',
        'duplicate_vid_response',
        'vid_response_wrong_gid',
        'eid_filter_ignored',
        'eid_unknown_answered',
        'vin_filter_ignored',
        'entity_status_ignored',
        'entity_status_overreports_sockets',
        'power_mode_always_ready',
        'power_mode_request_ignored',
        'udp_multicast_rx_drop_unobservable',
    ],
    'scenario_meta': {
        'announcement_missing': {
            'label': '차량 안내 미송신(게이트웨이)',
            'domain': 'ANNOUNCE',
            'family': 'announce',
            'switch': 'announcement_missing',
            'fault_start_ms': 700,
            'fault_end_ms': 1500,
            'expected_reasons': ['announcement_missing'],
            'expected_domains': ['ANNOUNCE'],
            'limitation': False,
        },
        'announcement_duplicate': {
            'label': '차량 안내 중복 송신(게이트웨이)',
            'domain': 'ANNOUNCE',
            'family': 'announce',
            'switch': 'announcement_duplicate',
            'fault_start_ms': 2700,
            'fault_end_ms': 3500,
            'expected_reasons': ['announcement_duplicate'],
            'expected_domains': ['ANNOUNCE'],
            'limitation': False,
        },
        'announcement_wrong_vin': {
            'label': '차량 안내 VIN 불일치',
            'domain': 'IDENTITY',
            'family': 'identity',
            'switch': 'announcement_wrong_vin',
            'fault_start_ms': 4700,
            'fault_end_ms': 5500,
            'expected_reasons': ['announcement_wrong_vin'],
            'expected_domains': ['IDENTITY'],
            'limitation': False,
        },
        'announcement_wrong_la': {
            'label': '차량 안내 논리 주소 오류',
            'domain': 'IDENTITY',
            'family': 'identity',
            'switch': 'announcement_wrong_la',
            'fault_start_ms': 6700,
            'fault_end_ms': 7500,
            'expected_reasons': ['announcement_wrong_la'],
            'expected_domains': ['IDENTITY'],
            'limitation': False,
        },
        'announcement_wrong_eid': {
            'label': '차량 안내 EID 오류',
            'domain': 'IDENTITY',
            'family': 'identity',
            'switch': 'announcement_wrong_eid',
            'fault_start_ms': 8700,
            'fault_end_ms': 9500,
            'expected_reasons': ['announcement_wrong_eid'],
            'expected_domains': ['IDENTITY'],
            'limitation': False,
        },
        'announcement_wrong_far': {
            'label': '차량 안내 FAR 0x00 오류',
            'domain': 'IDENTITY',
            'family': 'identity',
            'switch': 'announcement_wrong_far',
            'fault_start_ms': 10700,
            'fault_end_ms': 11500,
            'expected_reasons': ['announcement_wrong_far'],
            'expected_domains': ['IDENTITY'],
            'limitation': False,
        },
        'vid_req_node_silent': {
            'label': '방송 식별 요청에 노드 무응답',
            'domain': 'RESPONSE',
            'family': 'response',
            'switch': 'vid_req_node_silent',
            'fault_start_ms': 12700,
            'fault_end_ms': 13500,
            'expected_reasons': ['vid_req_node_silent'],
            'expected_domains': ['RESPONSE'],
            'limitation': False,
        },
        'duplicate_vid_response': {
            'label': '방송 식별 응답 중복',
            'domain': 'RESPONSE',
            'family': 'response',
            'switch': 'duplicate_vid_response',
            'fault_start_ms': 14700,
            'fault_end_ms': 15500,
            'expected_reasons': ['duplicate_vid_response'],
            'expected_domains': ['RESPONSE'],
            'limitation': False,
        },
        'vid_response_wrong_gid': {
            'label': '식별 응답 GID 불일치',
            'domain': 'IDENTITY',
            'family': 'identity',
            'switch': 'vid_response_wrong_gid',
            'fault_start_ms': 16700,
            'fault_end_ms': 17500,
            'expected_reasons': ['vid_response_wrong_gid'],
            'expected_domains': ['IDENTITY'],
            'limitation': False,
        },
        'eid_filter_ignored': {
            'label': 'EID 지정 요청 필터 무시',
            'domain': 'FILTER',
            'family': 'filter',
            'switch': 'eid_filter_ignored',
            'fault_start_ms': 18700,
            'fault_end_ms': 19500,
            'expected_reasons': ['eid_filter_ignored'],
            'expected_domains': ['FILTER'],
            'limitation': False,
        },
        'eid_unknown_answered': {
            'label': '모르는 EID 에 응답',
            'domain': 'FILTER',
            'family': 'filter',
            'switch': 'eid_unknown_answered',
            'fault_start_ms': 20700,
            'fault_end_ms': 21500,
            'expected_reasons': ['eid_unknown_answered'],
            'expected_domains': ['FILTER'],
            'limitation': False,
        },
        'vin_filter_ignored': {
            'label': 'VIN 지정 요청 필터 무시',
            'domain': 'FILTER',
            'family': 'filter',
            'switch': 'vin_filter_ignored',
            'fault_start_ms': 22700,
            'fault_end_ms': 23500,
            'expected_reasons': ['vin_filter_ignored'],
            'expected_domains': ['FILTER'],
            'limitation': False,
        },
        'entity_status_ignored': {
            'label': '엔티티 상태 요청 무응답',
            'domain': 'ENTITY',
            'family': 'entity',
            'switch': 'entity_status_ignored',
            'fault_start_ms': 24700,
            'fault_end_ms': 25500,
            'expected_reasons': ['entity_status_ignored'],
            'expected_domains': ['ENTITY'],
            'limitation': False,
        },
        'entity_status_overreports_sockets': {
            'label': '엔티티 상태 소켓 수 과대 보고',
            'domain': 'ENTITY',
            'family': 'entity',
            'switch': 'entity_status_overreports_sockets',
            'fault_start_ms': 26700,
            'fault_end_ms': 27500,
            'expected_reasons': ['entity_status_overreports_sockets'],
            'expected_domains': ['ENTITY'],
            'limitation': False,
        },
        'power_mode_always_ready': {
            'label': '전원 모드 항상 READY 응답',
            'domain': 'POWERMODE',
            'family': 'powermode',
            'switch': 'power_mode_always_ready',
            'fault_start_ms': 28700,
            'fault_end_ms': 29500,
            'expected_reasons': ['power_mode_always_ready'],
            'expected_domains': ['POWERMODE'],
            'limitation': False,
        },
        'power_mode_request_ignored': {
            'label': '전원 모드 질의 무응답',
            'domain': 'POWERMODE',
            'family': 'powermode',
            'switch': 'power_mode_request_ignored',
            'fault_start_ms': 30700,
            'fault_end_ms': 31500,
            'expected_reasons': ['power_mode_request_ignored'],
            'expected_domains': ['POWERMODE'],
            'limitation': False,
        },
        'udp_multicast_rx_drop_unobservable': {
            'label': 'UDP 수신 버퍼 드롭 표본(관측 불가)',
            'domain': '—',
            'family': '—',
            'switch': 'udp_multicast_rx_drop_unobservable',
            'fault_start_ms': 32700,
            'fault_end_ms': 33500,
            'expected_reasons': ['udp_multicast_rx_drop_unobservable'],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'step_ms': 100,
    'phase_steps': 20,
    'num_phases': 17,
    'total_steps': 340,
    'total_ms': 34000,
    'window_start_step': 7,
    'window_end_step': 15,
    'window_ms': 800,
    'anomaly_latch_ms': 300,
    'announce_count': 3,
    'announce_interval_ms': 100,
    'udp_samples_per_frame': 4,
    'target_scenarios': 16,
    'limitation_scenarios': 1,
    'normal_families': 3,
    'trials_per_scenario': 200,
    'detection_floor_pct': 100.0,
    'false_alarm_ceiling_pct': 0.0,
}

POLICY_CONTRACT: dict[str, Any] = {
    'module_number': 27,
    'title': '차량 SW QA #27: DoIP 차량 식별·엔티티 상태 질의 결함 주입',
    'experiment': 'vehicle_sw/doip_identification',
    'schema_version': 1,
    'step_ms': 100,
    'phase_steps': 20,
    'num_phases': 17,
    'total_steps': 340,
    'total_ms': 34000,
    'window_start_step': 7,
    'window_end_step': 15,
    'window_ms': 800,
    'anomaly_latch_ms': 300,
    'announce_count': 3,
    'announce_interval_ms': 100,
    'duplicate_multiplier': 2,
    'udp_samples_per_frame': 4,
    'vin_length': 17,
    'vin_prefix': 'KNASY26A0',
    'node_order': ['G', 'C', 'B'],
    'logical_addresses': {'gateway': 'E000', 'chassis': '0001', 'body': '0002'},
    'node_types': {'gateway': '00', 'node': '01'},
    'max_sockets': {'gateway': 4, 'chassis': 1, 'body': 1},
    'overreport_sockets': 8,
    'max_data_size': 4096,
    'far': {'no_action': '00', 'routing_activation': '10'},
    'sync_ok': '00',
    'power_modes': {'not_ready': '00', 'ready': '01'},
    'payload_types': {
        'vid_req': '0001',
        'vid_req_eid': '0002',
        'vid_req_vin': '0003',
        'vid_rsp': '0004',
        'entity_status_req': '4001',
        'entity_status_rsp': '4002',
        'powermode_req': '4003',
        'powermode_rsp': '4004',
    },
    'schedule': {'op_steps': 65, 'idle_steps': 275},
    'domain_order': [
        'ANNOUNCE',
        'IDENTITY',
        'RESPONSE',
        'FILTER',
        'ENTITY',
        'POWERMODE',
    ],
    'scenario_order': [
        'announcement_missing',
        'announcement_duplicate',
        'announcement_wrong_vin',
        'announcement_wrong_la',
        'announcement_wrong_eid',
        'announcement_wrong_far',
        'vid_req_node_silent',
        'duplicate_vid_response',
        'vid_response_wrong_gid',
        'eid_filter_ignored',
        'eid_unknown_answered',
        'vin_filter_ignored',
        'entity_status_ignored',
        'entity_status_overreports_sockets',
        'power_mode_always_ready',
        'power_mode_request_ignored',
        'udp_multicast_rx_drop_unobservable',
    ],
    'normal_families': [
        'normal_full_flow',
        'normal_discovery_flow',
        'normal_entity_power_flow',
    ],
}

SEED_CONTRACT: dict[str, Any] = {
    'base_seed': '20261250',
    'seed_for_0': '1460E03BEA56201E',
    'seed_for_1': 'C4A671E10AEDA3CA',
    'trace_seed': '4465773071225764700',
    'base_identity': {
        'vin': 'KNASY26A057526311',
        'other_vin': 'KNASY26A057526312',
        'gid': '010203040589',
        'other_gid': '01020304058A',
        'eid_gateway': 'A1B2C3D4E557',
        'eid_chassis': 'A1B2C3D4E558',
        'eid_body': 'A1B2C3D4E559',
        'eid_unknown': 'A1B2C3D4E5D7',
    },
    'trace_identity': {
        'vin': 'KNASY26A070471506',
        'other_vin': 'KNASY26A070471507',
        'gid': '0102030405A6',
        'other_gid': '0102030405A7',
        'eid_gateway': 'A1B2C3D4E509',
        'eid_chassis': 'A1B2C3D4E50A',
        'eid_body': 'A1B2C3D4E50B',
        'eid_unknown': 'A1B2C3D4E589',
    },
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {'name': 'empty_view', 'detail': '-'},
    {
        'name': 'announce_all_nodes',
        'detail': (
            'ANN G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'announce_second_slot',
        'detail': (
            'ANN G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {'name': 'announce_finished_silent', 'detail': '-'},
    {'name': 'announce_after_reset_silent', 'detail': '-'},
    {
        'name': 'fault_announcement_missing',
        'detail': (
            'ANN C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B '
            'la=0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_announcement_duplicate',
        'detail': (
            'ANN G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + ANN G '
            'la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + ANN C la=000'
            '1 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=0002 eid='
            '..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_announcement_wrong_vin',
        'detail': (
            'ANN G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6312 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_announcement_wrong_la',
        'detail': (
            'ANN G la=0001 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_announcement_wrong_eid',
        'detail': (
            'ANN G la=E000 eid=..E558 gid=..0589 far=10 sync=00 vin=..6311 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_announcement_wrong_far',
        'detail': (
            'ANN G la=E000 eid=..E557 gid=..0589 far=00 sync=00 vin=..6311 + ANN C '
            'la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + ANN B la=000'
            '2 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'vid_broadcast_all',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'vid_eid_gateway_only',
        'detail': 'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311',
    },
    {'name': 'vid_eid_unknown_silent', 'detail': '-'},
    {
        'name': 'vid_vin_match_all',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {'name': 'vid_vin_other_silent', 'detail': '-'},
    {'name': 'vid_before_power_on_silent', 'detail': '-'},
    {
        'name': 'fault_vid_req_node_silent',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'B la=0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_duplicate_vid_response',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la=0002 '
            'eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_vid_response_wrong_gid',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..058A far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_eid_filter_ignored',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
    {
        'name': 'fault_eid_unknown_answered',
        'detail': 'VRSP C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311',
    },
    {
        'name': 'fault_vin_filter_ignored',
        'detail': 'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311',
    },
    {'name': 'status_gateway', 'detail': 'STAT G nt=00 sock=4 data=4096'},
    {'name': 'status_chassis', 'detail': 'STAT C nt=01 sock=1 data=4096'},
    {'name': 'status_body', 'detail': 'STAT B nt=01 sock=1 data=4096'},
    {'name': 'fault_entity_status_ignored', 'detail': '-'},
    {
        'name': 'fault_entity_status_overreports_sockets',
        'detail': 'STAT G nt=00 sock=8 data=4096',
    },
    {'name': 'powermode_ready', 'detail': 'PM C mode=01'},
    {'name': 'powermode_not_ready_after_set', 'detail': 'PM C mode=00'},
    {'name': 'powermode_before_power_on', 'detail': 'PM C mode=00'},
    {'name': 'fault_power_mode_always_ready', 'detail': 'PM C mode=01'},
    {'name': 'fault_power_mode_request_ignored', 'detail': '-'},
    {
        'name': 'limitation_samples_same_view',
        'detail': (
            'VRSP G la=E000 eid=..E557 gid=..0589 far=10 sync=00 vin=..6311 + VRSP '
            'C la=0001 eid=..E558 gid=..0589 far=00 sync=00 vin=..6311 + VRSP B la='
            '0002 eid=..E559 gid=..0589 far=00 sync=00 vin=..6311'
        ),
    },
]

WILSON_CONTRACT: dict[str, list[float]] = {
    '0/600': [0.0, 0.6362],
    '0/200': [0.0, 1.8845],
    '200/200': [98.1155, 100.0],
    '0/3200': [0.0, 0.1199],
    '3200/3200': [99.8801, 100.0],
    '0/3400': [0.0, 0.1129],
    '0/4200': [0.0, 0.0914],
}

NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'ops_total': 26000,
    'op_counts_total': {
        'IDLE': 110000,
        'POWERMODE_REQ': 800,
        'POWER_ON': 6800,
        'REQ_VID': 1600,
        'REQ_VID_EID': 800,
        'REQ_VID_VIN': 800,
        'RESET': 13600,
        'SET_POWER': 800,
        'STATUS_REQ': 800,
    },
    'checkpoints_total': 136000,
    'counters_ref_total': {
        'announcements': 61200,
        'pm_responses': 800,
        'power_off_sets': 800,
        'power_ons': 20400,
        'resets': 13600,
        'status_responses': 800,
        'udp_rx_samples': 0,
        'vid_eid_responses': 400,
        'vid_responses': 4800,
        'vid_vin_responses': 1200,
    },
    'event_count_total': 0,
    'families': {
        'normal_full_flow': {
            'family': 'normal_full_flow',
            'label': '전체 흐름(17구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 13000,
            'op_counts_total': {
                'IDLE': 55000,
                'POWERMODE_REQ': 400,
                'POWER_ON': 3400,
                'REQ_VID': 800,
                'REQ_VID_EID': 400,
                'REQ_VID_VIN': 400,
                'RESET': 6800,
                'SET_POWER': 400,
                'STATUS_REQ': 400,
            },
            'checkpoints_total': 68000,
            'counters_ref_total': {
                'announcements': 30600,
                'pm_responses': 400,
                'power_off_sets': 400,
                'power_ons': 10200,
                'resets': 6800,
                'status_responses': 400,
                'udp_rx_samples': 0,
                'vid_eid_responses': 200,
                'vid_responses': 2400,
                'vid_vin_responses': 600,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 65.0, 'median': 65.0, 'max': 65.0},
            'phases': [
                'announcement_missing',
                'announcement_duplicate',
                'announcement_wrong_vin',
                'announcement_wrong_la',
                'announcement_wrong_eid',
                'announcement_wrong_far',
                'vid_req_node_silent',
                'duplicate_vid_response',
                'vid_response_wrong_gid',
                'eid_filter_ignored',
                'eid_unknown_answered',
                'vin_filter_ignored',
                'entity_status_ignored',
                'entity_status_overreports_sockets',
                'power_mode_always_ready',
                'power_mode_request_ignored',
                'udp_multicast_rx_drop_unobservable',
            ],
        },
        'normal_discovery_flow': {
            'family': 'normal_discovery_flow',
            'label': '차량 안내·식별(12구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 8600,
            'op_counts_total': {
                'IDLE': 39400,
                'POWERMODE_REQ': 0,
                'POWER_ON': 2400,
                'REQ_VID': 600,
                'REQ_VID_EID': 400,
                'REQ_VID_VIN': 400,
                'RESET': 4800,
                'SET_POWER': 0,
                'STATUS_REQ': 0,
            },
            'checkpoints_total': 48000,
            'counters_ref_total': {
                'announcements': 21600,
                'pm_responses': 0,
                'power_off_sets': 0,
                'power_ons': 7200,
                'resets': 4800,
                'status_responses': 0,
                'udp_rx_samples': 0,
                'vid_eid_responses': 200,
                'vid_responses': 1800,
                'vid_vin_responses': 600,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 43.0, 'median': 43.0, 'max': 43.0},
            'phases': [
                'announcement_missing',
                'announcement_duplicate',
                'announcement_wrong_vin',
                'announcement_wrong_la',
                'announcement_wrong_eid',
                'announcement_wrong_far',
                'vid_req_node_silent',
                'duplicate_vid_response',
                'vid_response_wrong_gid',
                'eid_filter_ignored',
                'eid_unknown_answered',
                'vin_filter_ignored',
            ],
        },
        'normal_entity_power_flow': {
            'family': 'normal_entity_power_flow',
            'label': '엔티티 상태·전원 모드(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 4400,
            'op_counts_total': {
                'IDLE': 15600,
                'POWERMODE_REQ': 400,
                'POWER_ON': 1000,
                'REQ_VID': 200,
                'REQ_VID_EID': 0,
                'REQ_VID_VIN': 0,
                'RESET': 2000,
                'SET_POWER': 400,
                'STATUS_REQ': 400,
            },
            'checkpoints_total': 20000,
            'counters_ref_total': {
                'announcements': 9000,
                'pm_responses': 400,
                'power_off_sets': 400,
                'power_ons': 3000,
                'resets': 2000,
                'status_responses': 400,
                'udp_rx_samples': 0,
                'vid_eid_responses': 0,
                'vid_responses': 600,
                'vid_vin_responses': 0,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 22.0, 'median': 22.0, 'max': 22.0},
            'phases': [
                'entity_status_ignored',
                'entity_status_overreports_sockets',
                'power_mode_always_ready',
                'power_mode_request_ignored',
                'udp_multicast_rx_drop_unobservable',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'announcement_missing': {
        'label': '차량 안내 미송신(게이트웨이)',
        'domain': 'ANNOUNCE',
        'family': 'announce',
        'switch': 'announcement_missing',
        'description': '전원 인가 뒤 게이트웨이 차량 안내 3회를 보내지 않음',
        'limitation': False,
        'expected_reasons': ['announcement_missing'],
        'expected_domains': ['ANNOUNCE'],
        'fault_start_ms': 700,
        'fault_end_ms': 1500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ANNOUNCE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_missing': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 1000,
        'recovery_time_ms': {'min': 1300.0, 'median': 1300.0, 'max': 1300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 1300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30000,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0115524f3294f2af',
    },
    'announcement_duplicate': {
        'label': '차량 안내 중복 송신(게이트웨이)',
        'domain': 'ANNOUNCE',
        'family': 'announce',
        'switch': 'announcement_duplicate',
        'description': '게이트웨이 차량 안내를 매 회차 두 번씩(6회) 보냄',
        'limitation': False,
        'expected_reasons': ['announcement_duplicate'],
        'expected_domains': ['ANNOUNCE'],
        'fault_start_ms': 2700,
        'fault_end_ms': 3500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ANNOUNCE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_duplicate': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 2800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 3000,
        'recovery_time_ms': {'min': 3300.0, 'median': 3300.0, 'max': 3300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 3300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 31200,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '001e1ca46971bcbe',
    },
    'announcement_wrong_vin': {
        'label': '차량 안내 VIN 불일치',
        'domain': 'IDENTITY',
        'family': 'identity',
        'switch': 'announcement_wrong_vin',
        'description': '게이트웨이 안내의 VIN 마지막 자리를 +1 로 바꿔 보냄',
        'limitation': False,
        'expected_reasons': ['announcement_wrong_vin'],
        'expected_domains': ['IDENTITY'],
        'fault_start_ms': 4700,
        'fault_end_ms': 5500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['IDENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_wrong_vin': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 4800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 5000,
        'recovery_time_ms': {'min': 5300.0, 'median': 5300.0, 'max': 5300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 5300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0044ba7422830c1d',
    },
    'announcement_wrong_la': {
        'label': '차량 안내 논리 주소 오류',
        'domain': 'IDENTITY',
        'family': 'identity',
        'switch': 'announcement_wrong_la',
        'description': '게이트웨이 안내의 논리 주소를 0xE000 대신 0x0001 로 보냄',
        'limitation': False,
        'expected_reasons': ['announcement_wrong_la'],
        'expected_domains': ['IDENTITY'],
        'fault_start_ms': 6700,
        'fault_end_ms': 7500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['IDENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_wrong_la': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 6800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 7000,
        'recovery_time_ms': {'min': 7300.0, 'median': 7300.0, 'max': 7300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 7300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '000567dff481dda5',
    },
    'announcement_wrong_eid': {
        'label': '차량 안내 EID 오류',
        'domain': 'IDENTITY',
        'family': 'identity',
        'switch': 'announcement_wrong_eid',
        'description': '게이트웨이 안내의 EID 를 샤시 EID 로 보냄',
        'limitation': False,
        'expected_reasons': ['announcement_wrong_eid'],
        'expected_domains': ['IDENTITY'],
        'fault_start_ms': 8700,
        'fault_end_ms': 9500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['IDENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_wrong_eid': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 8800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 9000,
        'recovery_time_ms': {'min': 9300.0, 'median': 9300.0, 'max': 9300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 9300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '001564a719ef5cdd',
    },
    'announcement_wrong_far': {
        'label': '차량 안내 FAR 0x00 오류',
        'domain': 'IDENTITY',
        'family': 'identity',
        'switch': 'announcement_wrong_far',
        'description': '게이트웨이 안내의 Further Action Required 를 0x00 으로 보냄',
        'limitation': False,
        'expected_reasons': ['announcement_wrong_far'],
        'expected_domains': ['IDENTITY'],
        'fault_start_ms': 10700,
        'fault_end_ms': 11500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['IDENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'announcement_wrong_far': 600},
        'event_count_total': 600,
        'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
        'first_detection_time_ms': 10800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 11000,
        'recovery_time_ms': {'min': 11300.0, 'median': 11300.0, 'max': 11300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 11300,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0081366e4532edba',
    },
    'vid_req_node_silent': {
        'label': '방송 식별 요청에 노드 무응답',
        'domain': 'RESPONSE',
        'family': 'response',
        'switch': 'vid_req_node_silent',
        'description': '0x0001 방송 요청에 샤시 C 가 응답하지 않음',
        'limitation': False,
        'expected_reasons': ['vid_req_node_silent'],
        'expected_domains': ['RESPONSE'],
        'fault_start_ms': 12700,
        'fault_end_ms': 13500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RESPONSE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'vid_req_node_silent': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 12800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 12800,
        'recovery_time_ms': {'min': 13100.0, 'median': 13100.0, 'max': 13100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 13100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2200,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '001b2230efceca9c',
    },
    'duplicate_vid_response': {
        'label': '방송 식별 응답 중복',
        'domain': 'RESPONSE',
        'family': 'response',
        'switch': 'duplicate_vid_response',
        'description': '0x0001 방송 요청에 바디 B 가 응답을 두 번 보냄',
        'limitation': False,
        'expected_reasons': ['duplicate_vid_response'],
        'expected_domains': ['RESPONSE'],
        'fault_start_ms': 14700,
        'fault_end_ms': 15500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RESPONSE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'duplicate_vid_response': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 14800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 14800,
        'recovery_time_ms': {'min': 15100.0, 'median': 15100.0, 'max': 15100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 15100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2600,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '013086311b4a4595',
    },
    'vid_response_wrong_gid': {
        'label': '식별 응답 GID 불일치',
        'domain': 'IDENTITY',
        'family': 'identity',
        'switch': 'vid_response_wrong_gid',
        'description': '0x0001 응답에서 샤시 C 의 GID 를 다른 값(+1)으로 보냄',
        'limitation': False,
        'expected_reasons': ['vid_response_wrong_gid'],
        'expected_domains': ['IDENTITY'],
        'fault_start_ms': 16700,
        'fault_end_ms': 17500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['IDENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'vid_response_wrong_gid': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 16800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 16800,
        'recovery_time_ms': {'min': 17100.0, 'median': 17100.0, 'max': 17100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 17100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0011b786151696a5',
    },
    'eid_filter_ignored': {
        'label': 'EID 지정 요청 필터 무시',
        'domain': 'FILTER',
        'family': 'filter',
        'switch': 'eid_filter_ignored',
        'description': '0x0002 게이트웨이 EID 지정 요청에 C·B 도 응답',
        'limitation': False,
        'expected_reasons': ['eid_filter_ignored'],
        'expected_domains': ['FILTER'],
        'fault_start_ms': 18700,
        'fault_end_ms': 19500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FILTER'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'eid_filter_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 18800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 18800,
        'recovery_time_ms': {'min': 19100.0, 'median': 19100.0, 'max': 19100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 19100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 600,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01e221e69dfb3119',
    },
    'eid_unknown_answered': {
        'label': '모르는 EID 에 응답',
        'domain': 'FILTER',
        'family': 'filter',
        'switch': 'eid_unknown_answered',
        'description': '0x0002 모르는 EID 지정 요청에 샤시 C 가 응답',
        'limitation': False,
        'expected_reasons': ['eid_unknown_answered'],
        'expected_domains': ['FILTER'],
        'fault_start_ms': 20700,
        'fault_end_ms': 21500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FILTER'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'eid_unknown_answered': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 20800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 20800,
        'recovery_time_ms': {'min': 21100.0, 'median': 21100.0, 'max': 21100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 21100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 400,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '034d72149a0fa174',
    },
    'vin_filter_ignored': {
        'label': 'VIN 지정 요청 필터 무시',
        'domain': 'FILTER',
        'family': 'filter',
        'switch': 'vin_filter_ignored',
        'description': (
            '0x0003 은 맞는 VIN 에 응답, 다른 VIN 요청에도 게이트웨이가 응답'
        ),
        'limitation': False,
        'expected_reasons': ['vin_filter_ignored'],
        'expected_domains': ['FILTER'],
        'fault_start_ms': 22700,
        'fault_end_ms': 23500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FILTER'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'vin_filter_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 22900,
        'detection_latency_ms': 200,
        'last_event_time_ms': 22900,
        'recovery_time_ms': {'min': 23200.0, 'median': 23200.0, 'max': 23200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 23200,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 800,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01a0086ba1521a06',
    },
    'entity_status_ignored': {
        'label': '엔티티 상태 요청 무응답',
        'domain': 'ENTITY',
        'family': 'entity',
        'switch': 'entity_status_ignored',
        'description': '0x4001 게이트웨이 엔티티 상태 요청에 응답 없음',
        'limitation': False,
        'expected_reasons': ['entity_status_ignored'],
        'expected_domains': ['ENTITY'],
        'fault_start_ms': 24700,
        'fault_end_ms': 25500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'entity_status_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 24800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 24800,
        'recovery_time_ms': {'min': 25100.0, 'median': 25100.0, 'max': 25100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 25100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 200,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '012ff8a8386b8c92',
    },
    'entity_status_overreports_sockets': {
        'label': '엔티티 상태 소켓 수 과대 보고',
        'domain': 'ENTITY',
        'family': 'entity',
        'switch': 'entity_status_overreports_sockets',
        'description': '0x4002 최대 동시 TCP 소켓을 4 대신 8 로 보고',
        'limitation': False,
        'expected_reasons': ['entity_status_overreports_sockets'],
        'expected_domains': ['ENTITY'],
        'fault_start_ms': 26700,
        'fault_end_ms': 27500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ENTITY'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'entity_status_overreports_sockets': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 26800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 26800,
        'recovery_time_ms': {'min': 27100.0, 'median': 27100.0, 'max': 27100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 27100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '014298d7529d0c4e',
    },
    'power_mode_always_ready': {
        'label': '전원 모드 항상 READY 응답',
        'domain': 'POWERMODE',
        'family': 'powermode',
        'switch': 'power_mode_always_ready',
        'description': '전원 모드 0x00(NOT_READY)인데 0x4004 가 0x01 로 응답',
        'limitation': False,
        'expected_reasons': ['power_mode_always_ready'],
        'expected_domains': ['POWERMODE'],
        'fault_start_ms': 28700,
        'fault_end_ms': 29500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['POWERMODE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'power_mode_always_ready': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 28800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 28800,
        'recovery_time_ms': {'min': 29100.0, 'median': 29100.0, 'max': 29100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 29100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '002be224738e142e',
    },
    'power_mode_request_ignored': {
        'label': '전원 모드 질의 무응답',
        'domain': 'POWERMODE',
        'family': 'powermode',
        'switch': 'power_mode_request_ignored',
        'description': '0x4003 전원 모드 질의에 응답 없음',
        'limitation': False,
        'expected_reasons': ['power_mode_request_ignored'],
        'expected_domains': ['POWERMODE'],
        'fault_start_ms': 30700,
        'fault_end_ms': 31500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['POWERMODE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'power_mode_request_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 30800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 30800,
        'recovery_time_ms': {'min': 31100.0, 'median': 31100.0, 'max': 31100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 31100,
        'recovery_latency_median_ms': 300,
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 200,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '012a62bf589eb59a',
    },
    'udp_multicast_rx_drop_unobservable': {
        'label': 'UDP 수신 버퍼 드롭 표본(관측 불가)',
        'domain': '—',
        'family': '—',
        'switch': 'udp_multicast_rx_drop_unobservable',
        'description': 'UDP 수신 프레임마다 버퍼 드롭 표본 4개 적재(관측 변화 없음)',
        'limitation': True,
        'expected_reasons': ['udp_multicast_rx_drop_unobservable'],
        'expected_domains': [],
        'fault_start_ms': 32700,
        'fault_end_ms': 33500,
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
        'ops': 13000,
        'op_counts': {
            'IDLE': 55000,
            'POWERMODE_REQ': 400,
            'POWER_ON': 3400,
            'REQ_VID': 800,
            'REQ_VID_EID': 400,
            'REQ_VID_VIN': 400,
            'RESET': 6800,
            'SET_POWER': 400,
            'STATUS_REQ': 400,
        },
        'checkpoints_total': 68000,
        'checkpoints_per_trial': {'min': 340.0, 'median': 340.0, 'max': 340.0},
        'counters_ref': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 0,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'counters_flt': {
            'announcements': 30600,
            'pm_responses': 400,
            'power_off_sets': 400,
            'power_ons': 10200,
            'resets': 6800,
            'status_responses': 400,
            'udp_rx_samples': 2400,
            'vid_eid_responses': 200,
            'vid_responses': 2400,
            'vid_vin_responses': 600,
        },
        'udp_samples_flt': 2400,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01bf20a74321098b',
    },
}

TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 16,
    'target_trials': 3200,
    'detected': 3200,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.8801,
    'isolated': 3200,
    'recovered': 3200,
    'limitation_scenarios': 1,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_trials': 3400,
    'control_false_alarms': 0,
    'control_false_rate_pct': 0.0,
    'control_wilson95_upper_pct': 0.1129,
    'fault_events': 5600,
    'ops': 221000,
    'op_counts': {
        'IDLE': 935000,
        'POWERMODE_REQ': 6800,
        'POWER_ON': 57800,
        'REQ_VID': 13600,
        'REQ_VID_EID': 6800,
        'REQ_VID_VIN': 6800,
        'RESET': 115600,
        'SET_POWER': 6800,
        'STATUS_REQ': 6800,
    },
    'checkpoints': 1156000,
    'counters_ref': {
        'announcements': 520200,
        'pm_responses': 6800,
        'power_off_sets': 6800,
        'power_ons': 173400,
        'resets': 115600,
        'status_responses': 6800,
        'udp_rx_samples': 0,
        'vid_eid_responses': 3400,
        'vid_responses': 40800,
        'vid_vin_responses': 10200,
    },
    'counters_flt': {
        'announcements': 520200,
        'pm_responses': 6600,
        'power_off_sets': 6800,
        'power_ons': 173400,
        'resets': 115600,
        'status_responses': 6600,
        'udp_rx_samples': 2400,
        'vid_eid_responses': 4000,
        'vid_responses': 40800,
        'vid_vin_responses': 10400,
    },
    'udp_samples_flt': 2400,
}

TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'announcement_wrong_vin',
    'seed': 4465773071225764700,
    'first_phase': 'announcement_missing',
    'steps': 340,
    'event_count': 3,
    'fault_events': {'announcement_wrong_vin': 3},
    'kinds': {'fault': 3, 'phase': 17, 'step': 340},
    'first_event_time_ms': 4800,
    'last_event_time_ms': 5000,
    'recovery_time_ms': 5300,
    'recovery_latency_ms': 300,
    'state_digest_end': '861a58ec279ff71b',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'announcement_wrong_vin',
    'seed': 4465773071225764700,
    'digest_a': '861a58ec279ff71b',
    'digest_b': '861a58ec279ff71b',
    'match': True,
}

TRACE_EVENT_COUNT: int = 3

TRACE_SEED: int = 4465773071225764700

SCENARIO_DIGESTS: dict[str, str] = {
    'announcement_missing': '0115524f3294f2af',
    'announcement_duplicate': '001e1ca46971bcbe',
    'announcement_wrong_vin': '0044ba7422830c1d',
    'announcement_wrong_la': '000567dff481dda5',
    'announcement_wrong_eid': '001564a719ef5cdd',
    'announcement_wrong_far': '0081366e4532edba',
    'vid_req_node_silent': '001b2230efceca9c',
    'duplicate_vid_response': '013086311b4a4595',
    'vid_response_wrong_gid': '0011b786151696a5',
    'eid_filter_ignored': '01e221e69dfb3119',
    'eid_unknown_answered': '034d72149a0fa174',
    'vin_filter_ignored': '01a0086ba1521a06',
    'entity_status_ignored': '012ff8a8386b8c92',
    'entity_status_overreports_sockets': '014298d7529d0c4e',
    'power_mode_always_ready': '002be224738e142e',
    'power_mode_request_ignored': '012a62bf589eb59a',
    'udp_multicast_rx_drop_unobservable': '01bf20a74321098b',
}

SCENARIO_DISTINCT_DIGESTS: dict[str, int] = {
    'announcement_missing': 200,
    'announcement_duplicate': 200,
    'announcement_wrong_vin': 200,
    'announcement_wrong_la': 200,
    'announcement_wrong_eid': 200,
    'announcement_wrong_far': 200,
    'vid_req_node_silent': 200,
    'duplicate_vid_response': 200,
    'vid_response_wrong_gid': 200,
    'eid_filter_ignored': 200,
    'eid_unknown_answered': 200,
    'vin_filter_ignored': 200,
    'entity_status_ignored': 200,
    'entity_status_overreports_sockets': 200,
    'power_mode_always_ready': 200,
    'power_mode_request_ignored': 200,
    'udp_multicast_rx_drop_unobservable': 200,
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


def _probe_segment(
    steps: Sequence[tuple[int, tuple[str, int, int]]],
    faults: Sequence[str] = (),
    fault_from: int | None = None,
) -> Segment:
    seg = Segment(M.PROBE_IDENTITY)
    for t_ms, op in steps:
        if faults and fault_from is None:
            seg.faults = frozenset(faults)
        elif faults and fault_from is not None:
            seg.faults = (
                frozenset(faults) if t_ms >= fault_from else EMPTY_FAULTS
            )
        seg.step(M._resolve_op(op, M.PROBE_IDENTITY), t_ms)
    return seg


def _model_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "model"
    vec = run["vectors"]
    _leaf_checks(
        checks, group, "thresholds", THRESHOLD_CONTRACT, run["thresholds"]
    )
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
    _add(
        checks,
        group,
        "seed.base_identity",
        "기준 시드 차량 식별자 재계산",
        SEED_CONTRACT["base_identity"],
        pick_identity(base).as_dict(),
    )
    _add(
        checks,
        group,
        "seed.trace_identity",
        "대표 추적 시드 차량 식별자 재계산",
        SEED_CONTRACT["trace_identity"],
        pick_identity(trace_seed).as_dict(),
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
        "프로브 34행 재생성 일치",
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

    # 모델 직접 실행 — 엔티티 3대 · 안내 · 식별 필터 · 엔티티 상태 · 전원 모드
    ident = M.PROBE_IDENTITY
    _add(
        checks,
        group,
        "model.vin_shape",
        "합성 VIN 17자 · 접두어 9자",
        (True, True, True),
        (
            len(ident.vin) == VIN_LENGTH,
            ident.vin.startswith(MD.VIN_PREFIX),
            ident.other_vin != ident.vin,
        ),
    )
    eids = (
        ident.eid_gateway,
        ident.eid_chassis,
        ident.eid_body,
        ident.eid_unknown,
    )
    _add(
        checks,
        group,
        "model.identity_distinct",
        "EID 4개 서로 다름 · other_gid = gid + 1",
        (4, True),
        (len(set(eids)), ident.other_gid == ident.gid + 1),
    )
    _add(
        checks,
        group,
        "model.constants",
        "합성 상수 묶음",
        (100, 20, 17, 340, 34000, 7, 15, 3, 100, 4, 300),
        (
            STEP_MS,
            PHASE_STEPS,
            NUM_PHASES,
            TOTAL_STEPS,
            TOTAL_MS,
            MD.WINDOW_START_STEP,
            MD.WINDOW_END_STEP,
            ANNOUNCE_COUNT,
            ANNOUNCE_INTERVAL_MS,
            UDP_SAMPLES_PER_FRAME,
            ANOMALY_LATCH_MS,
        ),
    )
    _add(
        checks,
        group,
        "model.addresses",
        "합성 논리 주소 묶음",
        ("E000", "0001", "0002"),
        (f"{GATEWAY_LA:04X}", f"{CHASSIS_LA:04X}", f"{BODY_LA:04X}"),
    )
    _add(
        checks,
        group,
        "model.node_order",
        "노드 순서 G·C·B",
        ["G", "C", "B"],
        list(NODE_ORDER),
    )
    _add(
        checks,
        group,
        "model.scenario_order",
        "시나리오 순서 17종",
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
        "결함 스위치 17종(16 + 한계 1)",
        len(SCENARIO_ORDER),
        len(MD.FAULT_SWITCHES),
    )
    _add(
        checks,
        group,
        "model.fault_domains",
        "탐지 대상 16종 모두 도메인 배정",
        16,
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
        UNCLASSIFIED_REASON,
        classify_mismatch("IDLE", ((), ()), ((), ("X",))),
    )

    # 세그먼트 직접 실행
    seg = Segment(ident)
    seg.step(M._power_on(), 0)
    _add(
        checks,
        group,
        "model.power_on_state",
        "POWER_ON → 전원 모드 (1,1,1) · 출력 없음",
        ((1, 1, 1), ()),
        (seg.view()[0], seg.view()[1]),
    )
    seg.step(M._IDLE, 100)
    _add(
        checks,
        group,
        "model.announce_first_slot",
        "전원 인가 +100 ms 첫 안내 3줄(G·C·B)",
        (3, 3),
        (len(seg.view()[1]), seg.counters["announcements"]),
    )
    _add(
        checks,
        group,
        "model.announce_order",
        "안내 줄 순서 G·C·B",
        ["ANN G", "ANN C", "ANN B"],
        [line.split()[0] + " " + line.split()[1] for line in seg.view()[1]],
    )
    seg.step(M._IDLE, 200)
    seg.step(M._IDLE, 300)
    _add(
        checks,
        group,
        "model.announce_three_slots",
        "3회 안내 뒤 카운터 9",
        9,
        seg.counters["announcements"],
    )
    seg.step(M._IDLE, 400)
    _add(
        checks,
        group,
        "model.announce_finished",
        "4번째 슬롯(400 ms)에는 안내 없음",
        "-",
        format_probe(seg.view()),
    )
    seg.step(M._req_vid(), 500)
    _add(
        checks,
        group,
        "model.vid_broadcast_three",
        "0x0001 방송 요청 → 3대 응답",
        3,
        len(seg.view()[1]),
    )
    seg.step(M._resolve_op(M._req_vid_eid(M.EID_SEL_GATEWAY), ident), 600)
    _add(
        checks,
        group,
        "model.vid_eid_only_gateway",
        "0x0002 게이트웨이 EID → G 한 대만",
        ["G"],
        [line.split()[1] for line in seg.view()[1]],
    )
    seg.step(M._resolve_op(M._req_vid_eid(M.EID_SEL_UNKNOWN), ident), 700)
    _add(
        checks,
        group,
        "model.vid_eid_unknown_silent",
        "0x0002 모르는 EID → 응답 0",
        0,
        len(seg.view()[1]),
    )
    seg.step(M._req_vid_vin(M.VIN_SEL_VEHICLE), 800)
    _add(
        checks,
        group,
        "model.vid_vin_match_three",
        "0x0003 맞는 VIN → 3대 응답",
        3,
        len(seg.view()[1]),
    )
    seg.step(M._req_vid_vin(M.VIN_SEL_OTHER), 900)
    _add(
        checks,
        group,
        "model.vid_vin_other_silent",
        "0x0003 다른 VIN → 응답 0",
        0,
        len(seg.view()[1]),
    )
    seg.step(M._status_req(GATEWAY_LA), 1000)
    _add(
        checks,
        group,
        "model.status_gateway",
        "0x4001 게이트웨이 → STAT G nt=00 sock=4 data=4096",
        "STAT G nt=00 sock=4 data=4096",
        format_probe(seg.view()),
    )
    seg.step(M._status_req(CHASSIS_LA), 1100)
    _add(
        checks,
        group,
        "model.status_chassis",
        "0x4001 샤시 → STAT C nt=01 sock=1 data=4096",
        "STAT C nt=01 sock=1 data=4096",
        format_probe(seg.view()),
    )
    seg.step(M._powermode_req(CHASSIS_LA), 1200)
    _add(
        checks,
        group,
        "model.powermode_ready",
        "0x4003 전원 모드 → PM C mode=01",
        "PM C mode=01",
        format_probe(seg.view()),
    )
    seg.step(M._set_power(CHASSIS_LA, POWER_NOT_READY), 1300)
    seg.step(M._powermode_req(CHASSIS_LA), 1400)
    _add(
        checks,
        group,
        "model.powermode_not_ready",
        "NOT_READY 설정 뒤 0x4003 → PM C mode=00",
        "PM C mode=00",
        format_probe(seg.view()),
    )
    seg.step(M._req_vid(), 1500)
    _add(
        checks,
        group,
        "model.not_ready_silent",
        "NOT_READY 뒤 0x0001 방송 → G·B 만 응답(C 침묵)",
        ["G", "B"],
        [line.split()[1] for line in seg.view()[1]],
    )
    seg.step(M._RESET, 1600)
    _add(
        checks,
        group,
        "model.reset_state",
        "RESET → 전원 모드 (0,0,0)",
        (0, 0, 0),
        seg.view()[0],
    )

    # 결함 스위치 직접 실행
    dup = _probe_segment(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=["announcement_duplicate"],
    )
    _add(
        checks,
        group,
        "model.fault_duplicate_six",
        "announcement_duplicate → 첫 슬롯 4줄(G 2 + C + B)",
        (4, 4),
        (len(dup.view()[1]), dup.counters["announcements"]),
    )
    miss = _probe_segment(
        [(0, M._power_on()), (100, M._IDLE)],
        faults=["announcement_missing"],
    )
    _add(
        checks,
        group,
        "model.fault_missing_two",
        "announcement_missing → 첫 슬롯 2줄(C·B)",
        (2, ["C", "B"]),
        (
            len(miss.view()[1]),
            [line.split()[1] for line in miss.view()[1]],
        ),
    )
    lim = _probe_segment(
        [*M._settled(), (400, M._req_vid())],
        faults=[LIMITATION_KEY],
        fault_from=400,
    )
    plain = _probe_segment([*M._settled(), (400, M._req_vid())])
    _add(
        checks,
        group,
        "model.limitation_samples",
        "한계 프로브: 응답 3프레임 × 4표본 = 12 · 관측은 같음",
        (12, True),
        (lim.counters["udp_rx_samples"], lim.view() == plain.view()),
    )

    monitor = DiscoveryMonitor()
    monitor.checkpoint(
        100, "IDLE", ref_view=((1, 1, 1), ()), flt_view=((1, 1, 1), ("X",))
    )
    monitor.checkpoint(200, "IDLE", ref_view=((1, 1, 1), ()), flt_view=((1, 1, 1), ()))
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
        "model.op_kinds",
        "조작 종류 9개",
        9,
        len(OP_KINDS),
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
    fmt_seg = Segment(ident)
    fmt_seg.step(M._power_on(), 0)
    _add(
        checks,
        group,
        "model.view_format",
        "관측 문자열 형식",
        "out[-] power[1,1,1]",
        format_view(fmt_seg.view()),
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
            if k != OP_IDLE
        ),
    )
    _add(
        checks,
        group,
        "normal.ops_per_trial_sum",
        "갈래별 시행당 조작 × 시행 == 조작 합계",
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
        "전체 체크포인트 == (340 + 240 + 100)스텝 × 200 시행",
        n["checkpoints_total"],
        200 * (TOTAL_STEPS + 12 * PHASE_STEPS + 5 * PHASE_STEPS),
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
                if k != OP_IDLE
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
        "normal.announcements",
        "정상 차량 안내 합계 == 갈래별 합",
        counters["announcements"],
        sum(
            int(f["counters_ref_total"]["announcements"])
            for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.vid_responses",
        "정상 0x0004 응답 합계 == 갈래별 합",
        counters["vid_responses"],
        sum(
            int(f["counters_ref_total"]["vid_responses"])
            for f in n["families"].values()
        ),
    )
    _add(
        checks,
        group,
        "normal.udp_samples_zero",
        "정상 UDP 표본 0",
        0,
        counters.get("udp_rx_samples", 0),
    )
    _add(
        checks,
        group,
        "normal.power_off_sets",
        "정상 NOT_READY 설정 800(전원 모드 구간 2 × 200)",
        800,
        counters.get("power_off_sets", 0),
    )


# ── 시나리오 17종 ────────────────────────────────────────────────────────────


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
                if k != OP_IDLE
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
                f"scenario.{key}.udp_samples",
                f"{key} UDP 표본 2,400",
                2400,
                s["udp_samples_flt"],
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
        "대표 추적 스텝 340",
        TOTAL_STEPS,
        trace["steps"],
    )
    _add(
        checks,
        group,
        "trace.phases",
        "대표 추적 구간 17",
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
        "### 차량 SW QA #27 — DoIP 차량 식별·엔티티 상태 질의",
        (
            "가상 DoIP 세그먼트 결함 주입 게이트 — "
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
        lines.append(f"  {name}: {row['passed']}/{row['total']}")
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
        description="차량 SW QA #27 DoIP 차량 식별·엔티티 상태 질의 게이트"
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
