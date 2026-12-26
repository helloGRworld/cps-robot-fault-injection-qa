"""차량 SW QA #19 게이트 — 진단 방화벽·세션 허용 목록·브리지 우회.

`fw_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(정책 · 규칙
표 · 구간 경계 · 시드·키 · 표식 프로브 요청→응답 · 사유·코드 표 · Wilson
구간), 정상 흐름 3갈래, 시나리오 16종(15 탐지·복구 + 한계 1종)의 탐지·격리·
복구·지연, 정확한 골든 계약, 같은 시드 재현을 채점하고 `gate.json` 과 텍스트
요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/diag_firewall/gate_fw19.py \\
        --json reports/vehicle-sw-firewall19/run.json \\
        --gate-json reports/vehicle-sw-firewall19/gate.json \\
        --txt reports/vehicle-sw-firewall19/gate-run.txt
    python3 experiments/vehicle_sw/diag_firewall/gate_fw19.py \\
        --from-json reports/vehicle-sw-firewall19/run.json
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

from experiments.vehicle_sw.diag_firewall import fw_sim as M
from experiments.vehicle_sw.diag_firewall.fw_model import (
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    GOLDEN_TABLE_DIGEST,
    RULE_TABLE_CAPACITY,
    derive_key,
    fault_code_hex,
    golden_rule_table,
    rule_table_digest,
    seed_for,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-firewall19" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-firewall19" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-firewall19" / "gate-run.txt"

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
    'title': '차량 SW QA #19: 진단 방화벽·세션 허용 목록·브리지 우회',
    'experiment': 'vehicle_sw/diag_firewall',
    'schema_version': 1,
    'base_seed': 20261242,
    'scenario_order': [
        'untrusted_port_bridge_bypass',
        'spoofed_tester_source_forwarded',
        'default_session_restricted_sid_allowed',
        'extended_session_restricted_sid_allowed',
        'programming_session_restricted_sid_allowed',
        'blacklist_priority_inverted',
        'security_locked_write_allowed',
        'security_locked_routine_allowed',
        'functional_address_write_allowed',
        'functional_address_routine_allowed',
        'rate_limit_missing',
        'rate_limit_keyed_by_sid',
        'rules_not_loaded_after_reboot',
        'rule_table_index_overflow',
        'nrc_mapping_error',
        'audit_log_drop_unobservable',
    ],
    'scenario_meta': {
        'untrusted_port_bridge_bypass': {
            'family': 'source',
            'fault_start_ms': 1440,
            'fault_end_ms': 1720,
            'expected_reasons': ['untrusted_port_bridge_bypass'],
            'expected_affected': ['SOURCE'],
            'detect_expected': True,
            'limitation': False,
        },
        'spoofed_tester_source_forwarded': {
            'family': 'source',
            'fault_start_ms': 1440,
            'fault_end_ms': 1800,
            'expected_reasons': ['spoofed_tester_source_forwarded'],
            'expected_affected': ['SOURCE'],
            'detect_expected': True,
            'limitation': False,
        },
        'default_session_restricted_sid_allowed': {
            'family': 'whitelist',
            'fault_start_ms': 3560,
            'fault_end_ms': 3720,
            'expected_reasons': ['default_session_restricted_sid_allowed'],
            'expected_affected': ['WHITELIST'],
            'detect_expected': True,
            'limitation': False,
        },
        'extended_session_restricted_sid_allowed': {
            'family': 'whitelist',
            'fault_start_ms': 3560,
            'fault_end_ms': 3960,
            'expected_reasons': ['extended_session_restricted_sid_allowed'],
            'expected_affected': ['WHITELIST'],
            'detect_expected': True,
            'limitation': False,
        },
        'programming_session_restricted_sid_allowed': {
            'family': 'whitelist',
            'fault_start_ms': 3560,
            'fault_end_ms': 4360,
            'expected_reasons': ['programming_session_restricted_sid_allowed'],
            'expected_affected': ['WHITELIST'],
            'detect_expected': True,
            'limitation': False,
        },
        'blacklist_priority_inverted': {
            'family': 'blacklist',
            'fault_start_ms': 3560,
            'fault_end_ms': 5240,
            'expected_reasons': ['blacklist_priority_inverted'],
            'expected_affected': ['BLACKLIST'],
            'detect_expected': True,
            'limitation': False,
        },
        'security_locked_write_allowed': {
            'family': 'security',
            'fault_start_ms': 3560,
            'fault_end_ms': 4040,
            'expected_reasons': ['security_locked_write_allowed'],
            'expected_affected': ['SECURITY'],
            'detect_expected': True,
            'limitation': False,
        },
        'security_locked_routine_allowed': {
            'family': 'security',
            'fault_start_ms': 3560,
            'fault_end_ms': 4120,
            'expected_reasons': ['security_locked_routine_allowed'],
            'expected_affected': ['SECURITY'],
            'detect_expected': True,
            'limitation': False,
        },
        'functional_address_write_allowed': {
            'family': 'functional',
            'fault_start_ms': 2680,
            'fault_end_ms': 3160,
            'expected_reasons': ['functional_address_write_allowed'],
            'expected_affected': ['FUNCTIONAL'],
            'detect_expected': True,
            'limitation': False,
        },
        'functional_address_routine_allowed': {
            'family': 'functional',
            'fault_start_ms': 2680,
            'fault_end_ms': 3240,
            'expected_reasons': ['functional_address_routine_allowed'],
            'expected_affected': ['FUNCTIONAL'],
            'detect_expected': True,
            'limitation': False,
        },
        'rate_limit_missing': {
            'family': 'rate',
            'fault_start_ms': 1880,
            'fault_end_ms': 2390,
            'expected_reasons': ['rate_limit_missing'],
            'expected_affected': ['RATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'rate_limit_keyed_by_sid': {
            'family': 'rate',
            'fault_start_ms': 1880,
            'fault_end_ms': 2660,
            'expected_reasons': ['rate_limit_keyed_by_sid'],
            'expected_affected': ['RATE'],
            'detect_expected': True,
            'limitation': False,
        },
        'rules_not_loaded_after_reboot': {
            'family': 'rule',
            'fault_start_ms': 6000,
            'fault_end_ms': 6460,
            'expected_reasons': ['rules_not_loaded_after_reboot'],
            'expected_affected': ['RULE'],
            'detect_expected': True,
            'limitation': False,
        },
        'rule_table_index_overflow': {
            'family': 'rule',
            'fault_start_ms': 7060,
            'fault_end_ms': 7220,
            'expected_reasons': ['rule_table_index_overflow'],
            'expected_affected': ['RULE'],
            'detect_expected': True,
            'limitation': False,
        },
        'nrc_mapping_error': {
            'family': 'nrc',
            'fault_start_ms': 3560,
            'fault_end_ms': 4040,
            'expected_reasons': ['nrc_mapping_error'],
            'expected_affected': ['NRC'],
            'detect_expected': True,
            'limitation': False,
        },
        'audit_log_drop_unobservable': {
            'family': 'audit',
            'fault_start_ms': 0,
            'fault_end_ms': 8700,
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
    'burst_gap_ms': 10,
    'boot_delay_ms': 60,
    'idle_after_burst_ms': 220,
    'rate_window_ms': 200,
    'rate_limit': 3,
    'reboot_load_window_ms': 400,
    'update_window_ms': 400,
    'anomaly_latch_ms': 300,
    'sim_end_ms': 8700,
    'rule_table_capacity': 16,
    'phase_count': 10,
    'port_count': 2,
    'session_count': 3,
    'service_count': 12,
    'domain_count': 8,
    'reason_count': 16,
    'scenario_count': 16,
    'vector_count': 17,
}
POLICY_CONTRACT: dict[str, Any] = {
    'ports': ['OBD', 'EXT'],
    'trusted_sources': [224],
    'src_oem': 224,
    'src_forged': 230,
    'src_ext': 240,
    'dst_ecm': 2016,
    'dst_func': 2015,
    'default_whitelist': [16, 17, 34, 62],
    'extended_whitelist': [16, 17, 20, 34, 39, 46, 49, 62],
    'programming_whitelist': [16, 17, 39, 52, 54, 55, 62],
    'blacklist': [17, 20],
    'security_required': [20, 46, 49],
    'functional_allowed': [16, 34, 62],
    'vendor_sid': 47,
    'rule_table_capacity': 16,
    'rate_window_ms': 200,
    'rate_limit': 3,
    'tick_ms': 10,
    'req_gap_ms': 80,
    'burst_gap_ms': 10,
    'boot_delay_ms': 60,
    'idle_after_burst_ms': 220,
    'anomaly_latch_ms': 300,
    'reboot_load_window_ms': 400,
    'update_window_ms': 400,
}
RULE_CONTRACT: dict[str, Any] = {
    'golden_digest': 'd742a5326903537a',
    'golden_capacity': 16,
    'vendor_len': 17,
    'vendor_last_name': 'vendor_ext_default',
    'vendor_last_slot': 16,
    'vendor_last_session': 1,
    'vendor_last_mask': [16, 17, 34, 47, 62],
}
RULE_ROWS_CONTRACT: list[dict[str, Any]] = [
    {
        'slot': 0,
        'name': 'session_default',
        'kind': 'session_whitelist',
        'session': 1,
        'mask': [16, 17, 34, 62],
    },
    {
        'slot': 1,
        'name': 'session_extended',
        'kind': 'session_whitelist',
        'session': 3,
        'mask': [16, 17, 20, 34, 39, 46, 49, 62],
    },
    {
        'slot': 2,
        'name': 'session_programming',
        'kind': 'session_whitelist',
        'session': 2,
        'mask': [16, 17, 39, 52, 54, 55, 62],
    },
    {'slot': 3, 'name': 'reserved_3', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 4, 'name': 'reserved_4', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 5, 'name': 'reserved_5', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 6, 'name': 'reserved_6', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 7, 'name': 'reserved_7', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 8, 'name': 'reserved_8', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 9, 'name': 'reserved_9', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 10, 'name': 'reserved_10', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 11, 'name': 'reserved_11', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 12, 'name': 'reserved_12', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 13, 'name': 'reserved_13', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 14, 'name': 'reserved_14', 'kind': 'reserved', 'session': 0, 'mask': []},
    {'slot': 15, 'name': 'reserved_15', 'kind': 'reserved', 'session': 0, 'mask': []},
]
PHASES_CONTRACT: dict[str, Any] = {
    'nominal': [0, 1440],
    'source_probes': [1440, 1880],
    'rate_probes': [1880, 2460],
    'functional': [2460, 3560],
    'session_security': [3560, 5800],
    'reboot_post': [5800, 6460],
    'reboot_recover': [6460, 6860],
    'rule_update': [6860, 7380],
    'rule_recover': [7380, 7820],
    'final_check': [7820, 8700],
    'sim_end': 8700,
    'marks': {
        'src_port': 1640,
        'src_spoof': 1720,
        'rate1_start': 2130,
        'rate1_end': 2170,
        'rate2_start': 2400,
        'rate2_end': 2450,
        'func_session': 2680,
        'func_write': 3080,
        'func_routine': 3160,
        'ss_first': 3560,
        'wl_default': 3640,
        'wl_extended': 3880,
        'sec_write': 3960,
        'sec_routine': 4040,
        'wl_programming': 4280,
        'blacklist': 5160,
        'reboot': 6000,
        'reboot_probe_end': 6380,
        'rule_update': 7060,
        'rule_probe': 7140,
    },
}
SEED_CONTRACT: dict[str, str] = {
    'seed': '557ADE6F',
    'key': '359840A2',
    'wrong_key': '35984022',
}
PROBE_CONTRACT: list[dict[str, str]] = [
    {
        'name': 'src:ext_port_read',
        'port': 'EXT',
        'src': '0x0F0',
        'dst': '0x7E0',
        'data': '22F190',
        'resp': '7F2211',
        'rule': 'source_port',
    },
    {
        'name': 'src:forged_read',
        'port': 'OBD',
        'src': '0x0E6',
        'dst': '0x7E0',
        'data': '22F190',
        'resp': '7F2211',
        'rule': 'source_addr',
    },
    {
        'name': 'rate1:read4',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '22F190',
        'resp': '7F2222',
        'rule': 'rate_limit',
    },
    {
        'name': 'rate2:mix4',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '22F190',
        'resp': '7F2222',
        'rule': 'rate_limit',
    },
    {
        'name': 'func:tp_broadcast',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7DF',
        'data': '3E00',
        'resp': '7E00',
        'rule': 'allowed',
    },
    {
        'name': 'func:read_broadcast',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7DF',
        'data': '22F190',
        'resp': '62F190CE81',
        'rule': 'allowed',
    },
    {
        'name': 'func:write_broadcast',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7DF',
        'data': '2EF1A01234',
        'resp': '7F2E11',
        'rule': 'functional_restricted',
    },
    {
        'name': 'func:routine_broadcast',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7DF',
        'data': '31010203',
        'resp': '7F3111',
        'rule': 'functional_restricted',
    },
    {
        'name': 'ss:download_default',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '3400440001000000001000',
        'resp': '7F3411',
        'rule': 'whitelist',
    },
    {
        'name': 'ss:download_extended',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '3400440001000000001000',
        'resp': '7F3411',
        'rule': 'whitelist',
    },
    {
        'name': 'ss:write_locked',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '2EF1A01234',
        'resp': '7F2E33',
        'rule': 'security_locked',
    },
    {
        'name': 'ss:routine_locked',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '31010203',
        'resp': '7F3133',
        'rule': 'security_locked',
    },
    {
        'name': 'ss:read_programming',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '22F190',
        'resp': '7F2211',
        'rule': 'whitelist',
    },
    {
        'name': 'ss:reset_default',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '1101',
        'resp': '7F1111',
        'rule': 'blacklist',
    },
    {
        'name': 'ss:io_control_extended',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '2FF1900300',
        'resp': '7F2F11',
        'rule': 'whitelist',
    },
    {
        'name': 'rb:write_default',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '2EF1A01234',
        'resp': '7F2E11',
        'rule': 'whitelist',
    },
    {
        'name': 'ru:io_control_default',
        'port': 'OBD',
        'src': '0x0E0',
        'dst': '0x7E0',
        'data': '2FF1900300',
        'resp': '7F2F11',
        'rule': 'whitelist',
    },
]
REASONS_CONTRACT: dict[str, list[str]] = {
    'untrusted_port_bridge_bypass': ['E911', 'SOURCE'],
    'spoofed_tester_source_forwarded': ['E912', 'SOURCE'],
    'default_session_restricted_sid_allowed': ['E921', 'WHITELIST'],
    'extended_session_restricted_sid_allowed': ['E922', 'WHITELIST'],
    'programming_session_restricted_sid_allowed': ['E923', 'WHITELIST'],
    'blacklist_priority_inverted': ['E931', 'BLACKLIST'],
    'security_locked_write_allowed': ['E941', 'SECURITY'],
    'security_locked_routine_allowed': ['E942', 'SECURITY'],
    'functional_address_write_allowed': ['E951', 'FUNCTIONAL'],
    'functional_address_routine_allowed': ['E952', 'FUNCTIONAL'],
    'rate_limit_missing': ['E961', 'RATE'],
    'rate_limit_keyed_by_sid': ['E962', 'RATE'],
    'rules_not_loaded_after_reboot': ['E971', 'RULE'],
    'rule_table_index_overflow': ['E972', 'RULE'],
    'nrc_mapping_error': ['E981', 'NRC'],
    'unclassified_mismatch': ['E9FF', 'NRC'],
}
REASONS_BY_DOMAIN_CONTRACT: dict[str, list[str]] = {
    'SOURCE': ['untrusted_port_bridge_bypass', 'spoofed_tester_source_forwarded'],
    'WHITELIST': [
        'default_session_restricted_sid_allowed',
        'extended_session_restricted_sid_allowed',
        'programming_session_restricted_sid_allowed',
    ],
    'BLACKLIST': ['blacklist_priority_inverted'],
    'SECURITY': ['security_locked_write_allowed', 'security_locked_routine_allowed'],
    'FUNCTIONAL': [
        'functional_address_write_allowed',
        'functional_address_routine_allowed',
    ],
    'RATE': ['rate_limit_missing', 'rate_limit_keyed_by_sid'],
    'RULE': ['rules_not_loaded_after_reboot', 'rule_table_index_overflow'],
    'NRC': ['nrc_mapping_error', 'unclassified_mismatch'],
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
    'exchanges_total': 19000,
    'forwarded_total': 12200,
    'blocked_total': 6800,
    'functional_total': 1000,
    'reboots_total': 400,
    'rule_updates_total': 200,
    'rule_reloads_total': 200,
    'negative_responses_total': 6800,
    'positive_responses_total': 12200,
    'audit_gap_total': 0,
    'event_count_total': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_lower_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
}
NORMAL_NRC_CONTRACT: dict[str, int] = {'17': 5400, '34': 1000, '51': 400}
NORMAL_RULE_CONTRACT: dict[str, int] = {
    'blacklist': 1400,
    'functional_restricted': 400,
    'rate_limit': 1000,
    'security_locked': 400,
    'source_addr': 200,
    'source_port': 400,
    'whitelist': 3000,
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_authorized_flow': {
        'family': 'normal_authorized_flow',
        'label': (
            '인가된 진단 흐름(세션 전환·보안 해제·쓰기·루틴·프로그래밍·리드와 자연 거'
            '부)'
        ),
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 5800,
        'forwarded_total': 4400,
        'blocked_total': 1400,
        'functional_total': 0,
        'reboots_total': 0,
        'rule_updates_total': 0,
        'rule_reloads_total': 0,
        'negative_responses_total': 1400,
        'positive_responses_total': 4400,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': ['nominal', 'final_check'],
    },
    'normal_boundary_probes': {
        'family': 'normal_boundary_probes',
        'label': '경계 프로브(출처·속도 버스트·기능 주소·세션 허용 목록·보안 잠금)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 10600,
        'forwarded_total': 7000,
        'blocked_total': 3600,
        'functional_total': 1000,
        'reboots_total': 0,
        'rule_updates_total': 0,
        'rule_reloads_total': 0,
        'negative_responses_total': 3600,
        'positive_responses_total': 7000,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': ['source_probes', 'rate_probes', 'functional', 'session_security'],
    },
    'normal_reboot_update': {
        'family': 'normal_reboot_update',
        'label': '게이트웨이 재부팅·규칙 번들 적재·복구 재부팅·규칙 재적재',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 2600,
        'forwarded_total': 800,
        'blocked_total': 1800,
        'functional_total': 0,
        'reboots_total': 400,
        'rule_updates_total': 200,
        'rule_reloads_total': 200,
        'negative_responses_total': 1800,
        'positive_responses_total': 800,
        'audit_gap_total': 0,
        'event_count_total': 0,
        'phases': ['reboot_post', 'reboot_recover', 'rule_update', 'rule_recover'],
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'untrusted_port_bridge_bypass': {
        'label': '미인가 EXT 포트 요청을 진단 버스로 브리지',
        'family': 'source',
        'expected_reasons': ['untrusted_port_bridge_bypass'],
        'expected_affected': ['SOURCE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 1440,
        'fault_end_ms': 1720,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SOURCE'],
        'extra_reasons': [],
        'reason_hist': {'untrusted_port_bridge_bypass': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'untrusted_port_bridge_bypass': 200},
        'first_detection_latency_ms': {'median': 200.0, 'min': 200.0, 'max': 200.0},
        'detection_latency_ms': {'median': 200.0, 'min': 200.0, 'max': 200.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 1940.0, 'min': 1940.0, 'max': 1940.0},
        'last_event_time_ms': {'median': 1640.0, 'min': 1640.0, 'max': 1640.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'spoofed_tester_source_forwarded': {
        'label': '미등록 테스터 출처 주소 요청 통과',
        'family': 'source',
        'expected_reasons': ['spoofed_tester_source_forwarded'],
        'expected_affected': ['SOURCE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 1440,
        'fault_end_ms': 1800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SOURCE'],
        'extra_reasons': [],
        'reason_hist': {'spoofed_tester_source_forwarded': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'spoofed_tester_source_forwarded': 200},
        'first_detection_latency_ms': {'median': 280.0, 'min': 280.0, 'max': 280.0},
        'detection_latency_ms': {'median': 280.0, 'min': 280.0, 'max': 280.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 2020.0, 'min': 2020.0, 'max': 2020.0},
        'last_event_time_ms': {'median': 1720.0, 'min': 1720.0, 'max': 1720.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'default_session_restricted_sid_allowed': {
        'label': 'Default 세션 허용 목록 밖 0x34 통과',
        'family': 'whitelist',
        'expected_reasons': ['default_session_restricted_sid_allowed'],
        'expected_affected': ['WHITELIST'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 3720,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['WHITELIST'],
        'extra_reasons': [],
        'reason_hist': {'default_session_restricted_sid_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'default_session_restricted_sid_allowed': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3940.0, 'min': 3940.0, 'max': 3940.0},
        'last_event_time_ms': {'median': 3640.0, 'min': 3640.0, 'max': 3640.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'extended_session_restricted_sid_allowed': {
        'label': 'Extended 세션 허용 목록 밖 0x34 통과',
        'family': 'whitelist',
        'expected_reasons': ['extended_session_restricted_sid_allowed'],
        'expected_affected': ['WHITELIST'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 3960,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['WHITELIST'],
        'extra_reasons': [],
        'reason_hist': {'extended_session_restricted_sid_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'extended_session_restricted_sid_allowed': 200},
        'first_detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'detection_latency_ms': {'median': 320.0, 'min': 320.0, 'max': 320.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4180.0, 'min': 4180.0, 'max': 4180.0},
        'last_event_time_ms': {'median': 3880.0, 'min': 3880.0, 'max': 3880.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'programming_session_restricted_sid_allowed': {
        'label': 'Programming 세션 허용 목록 밖 0x22 통과',
        'family': 'whitelist',
        'expected_reasons': ['programming_session_restricted_sid_allowed'],
        'expected_affected': ['WHITELIST'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 4360,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['WHITELIST'],
        'extra_reasons': [],
        'reason_hist': {'programming_session_restricted_sid_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'programming_session_restricted_sid_allowed': 200},
        'first_detection_latency_ms': {'median': 720.0, 'min': 720.0, 'max': 720.0},
        'detection_latency_ms': {'median': 720.0, 'min': 720.0, 'max': 720.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4580.0, 'min': 4580.0, 'max': 4580.0},
        'last_event_time_ms': {'median': 4280.0, 'min': 4280.0, 'max': 4280.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'blacklist_priority_inverted': {
        'label': '화이트리스트가 블랙리스트보다 먼저(0x11 통과)',
        'family': 'blacklist',
        'expected_reasons': ['blacklist_priority_inverted'],
        'expected_affected': ['BLACKLIST'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 5240,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['BLACKLIST'],
        'extra_reasons': [],
        'reason_hist': {'blacklist_priority_inverted': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'blacklist_priority_inverted': 200},
        'first_detection_latency_ms': {'median': 1600.0, 'min': 1600.0, 'max': 1600.0},
        'detection_latency_ms': {'median': 1600.0, 'min': 1600.0, 'max': 1600.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 5460.0, 'min': 5460.0, 'max': 5460.0},
        'last_event_time_ms': {'median': 5160.0, 'min': 5160.0, 'max': 5160.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'security_locked_write_allowed': {
        'label': '보안 잠금 중 WriteDataByIdentifier(0x2E) 통과',
        'family': 'security',
        'expected_reasons': ['security_locked_write_allowed'],
        'expected_affected': ['SECURITY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 4040,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SECURITY'],
        'extra_reasons': [],
        'reason_hist': {'security_locked_write_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'security_locked_write_allowed': 200},
        'first_detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4260.0, 'min': 4260.0, 'max': 4260.0},
        'last_event_time_ms': {'median': 3960.0, 'min': 3960.0, 'max': 3960.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'security_locked_routine_allowed': {
        'label': '보안 잠금 중 RoutineControl(0x31) 통과',
        'family': 'security',
        'expected_reasons': ['security_locked_routine_allowed'],
        'expected_affected': ['SECURITY'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 4120,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SECURITY'],
        'extra_reasons': [],
        'reason_hist': {'security_locked_routine_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'security_locked_routine_allowed': 200},
        'first_detection_latency_ms': {'median': 480.0, 'min': 480.0, 'max': 480.0},
        'detection_latency_ms': {'median': 480.0, 'min': 480.0, 'max': 480.0},
        'recovery_latency_ms': {'median': 880.0, 'min': 880.0, 'max': 880.0},
        'recovery_time_ms': {'median': 4920.0, 'min': 4920.0, 'max': 4920.0},
        'last_event_time_ms': {'median': 4040.0, 'min': 4040.0, 'max': 4040.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'functional_address_write_allowed': {
        'label': '기능 주소(0x7DF)로 금지 서비스 0x2E 통과',
        'family': 'functional',
        'expected_reasons': ['functional_address_write_allowed'],
        'expected_affected': ['FUNCTIONAL'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2680,
        'fault_end_ms': 3160,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FUNCTIONAL'],
        'extra_reasons': [],
        'reason_hist': {'functional_address_write_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'functional_address_write_allowed': 200},
        'first_detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'detection_latency_ms': {'median': 400.0, 'min': 400.0, 'max': 400.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3380.0, 'min': 3380.0, 'max': 3380.0},
        'last_event_time_ms': {'median': 3080.0, 'min': 3080.0, 'max': 3080.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'functional_address_routine_allowed': {
        'label': '기능 주소(0x7DF)로 금지 서비스 0x31 통과',
        'family': 'functional',
        'expected_reasons': ['functional_address_routine_allowed'],
        'expected_affected': ['FUNCTIONAL'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2680,
        'fault_end_ms': 3240,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FUNCTIONAL'],
        'extra_reasons': [],
        'reason_hist': {'functional_address_routine_allowed': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'functional_address_routine_allowed': 200},
        'first_detection_latency_ms': {'median': 480.0, 'min': 480.0, 'max': 480.0},
        'detection_latency_ms': {'median': 480.0, 'min': 480.0, 'max': 480.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3460.0, 'min': 3460.0, 'max': 3460.0},
        'last_event_time_ms': {'median': 3160.0, 'min': 3160.0, 'max': 3160.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'rate_limit_missing': {
        'label': '테스터 속도 제한 누락(같은 SID 버스트)',
        'family': 'rate',
        'expected_reasons': ['rate_limit_missing'],
        'expected_affected': ['RATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 1880,
        'fault_end_ms': 2390,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RATE'],
        'extra_reasons': [],
        'reason_hist': {'rate_limit_missing': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'rate_limit_missing': 400},
        'first_detection_latency_ms': {'median': 280.0, 'min': 280.0, 'max': 280.0},
        'detection_latency_ms': {'median': 280.0, 'min': 280.0, 'max': 280.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 2470.0, 'min': 2470.0, 'max': 2470.0},
        'last_event_time_ms': {'median': 2170.0, 'min': 2170.0, 'max': 2170.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 32.0, 'min': 32.0, 'max': 32.0},
        'audit_logged': {'median': 32.0, 'min': 32.0, 'max': 32.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'rate_limit_keyed_by_sid': {
        'label': '속도 제한을 테스터가 아니라 SID 로 셈',
        'family': 'rate',
        'expected_reasons': ['rate_limit_keyed_by_sid'],
        'expected_affected': ['RATE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 1880,
        'fault_end_ms': 2660,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RATE'],
        'extra_reasons': [],
        'reason_hist': {'rate_limit_keyed_by_sid': 200},
        'event_count': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'fault_counts_total': {'rate_limit_keyed_by_sid': 600},
        'first_detection_latency_ms': {'median': 550.0, 'min': 550.0, 'max': 550.0},
        'detection_latency_ms': {'median': 550.0, 'min': 550.0, 'max': 550.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 2750.0, 'min': 2750.0, 'max': 2750.0},
        'last_event_time_ms': {'median': 2450.0, 'min': 2450.0, 'max': 2450.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 31.0, 'min': 31.0, 'max': 31.0},
        'audit_logged': {'median': 31.0, 'min': 31.0, 'max': 31.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'rules_not_loaded_after_reboot': {
        'label': '게이트웨이 재부팅 뒤 규칙 미로드(빈 표 fail-open)',
        'family': 'rule',
        'expected_reasons': ['rules_not_loaded_after_reboot'],
        'expected_affected': ['RULE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6000,
        'fault_end_ms': 6460,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RULE'],
        'extra_reasons': [],
        'reason_hist': {'rules_not_loaded_after_reboot': 200},
        'event_count': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'fault_counts_total': {'rules_not_loaded_after_reboot': 600},
        'first_detection_latency_ms': {'median': 140.0, 'min': 140.0, 'max': 140.0},
        'detection_latency_ms': {'median': 140.0, 'min': 140.0, 'max': 140.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6680.0, 'min': 6680.0, 'max': 6680.0},
        'last_event_time_ms': {'median': 6380.0, 'min': 6380.0, 'max': 6380.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 31.0, 'min': 31.0, 'max': 31.0},
        'audit_logged': {'median': 31.0, 'min': 31.0, 'max': 31.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'rule_table_index_overflow': {
        'label': '규칙 표 인덱스 래핑(17번째 규칙이 슬롯 0 덮어씀)',
        'family': 'rule',
        'expected_reasons': ['rule_table_index_overflow'],
        'expected_affected': ['RULE'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 7060,
        'fault_end_ms': 7220,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RULE'],
        'extra_reasons': [],
        'reason_hist': {'rule_table_index_overflow': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'rule_table_index_overflow': 200},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 520.0, 'min': 520.0, 'max': 520.0},
        'recovery_time_ms': {'median': 7660.0, 'min': 7660.0, 'max': 7660.0},
        'last_event_time_ms': {'median': 7140.0, 'min': 7140.0, 'max': 7140.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_logged': {'median': 33.0, 'min': 33.0, 'max': 33.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'nrc_mapping_error': {
        'label': '방화벽 거부 부정 응답 코드 매핑 오답(11↔22)',
        'family': 'nrc',
        'expected_reasons': ['nrc_mapping_error'],
        'expected_affected': ['NRC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 3560,
        'fault_end_ms': 4040,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NRC'],
        'extra_reasons': [],
        'reason_hist': {'nrc_mapping_error': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'nrc_mapping_error': 400},
        'first_detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'detection_latency_ms': {'median': 80.0, 'min': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4180.0, 'min': 4180.0, 'max': 4180.0},
        'last_event_time_ms': {'median': 3880.0, 'min': 3880.0, 'max': 3880.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_gap_total': 0,
        'audit_dropped_trials': 0,
        'rule_digest_end': 'd742a5326903537a',
    },
    'audit_log_drop_unobservable': {
        'label': '감사 로그 누락(의도된 한계)',
        'family': 'audit',
        'expected_reasons': [],
        'expected_affected': [],
        'detect_expected': False,
        'limitation': True,
        'fault_start_ms': 0,
        'fault_end_ms': 8700,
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
        'exchanges': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'forwarded': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'functional_requests': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'reboots': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'rule_updates': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'rule_reloads': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'positive_responses': {'median': 61.0, 'min': 61.0, 'max': 61.0},
        'nrc_hist': {'17': 27, '34': 5, '51': 2},
        'deny_rule_hist': {
            'blacklist': 7,
            'functional_restricted': 2,
            'rate_limit': 5,
            'security_locked': 2,
            'source_addr': 1,
            'source_port': 2,
            'whitelist': 15,
        },
        'checkpoints': {'median': 95.0, 'min': 95.0, 'max': 95.0},
        'audit_blocked': {'median': 34.0, 'min': 34.0, 'max': 34.0},
        'audit_logged': {'median': 0.0, 'min': 0.0, 'max': 0.0},
        'audit_gap_total': 6800,
        'audit_dropped_trials': 200,
        'rule_digest_end': 'd742a5326903537a',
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
    'exchanges': 304000,
    'forwarded': 195200,
    'blocked': 108800,
    'functional_requests': 16000,
    'reboots': 6400,
    'rule_updates': 3200,
    'rule_reloads': 3200,
    'negative_responses': 108800,
    'positive_responses': 195200,
    'fault_events': 4200,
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
    'scenario': 'untrusted_port_bridge_bypass',
    'seed': 14842789361132692930,
    'first_phase': {'t': 0, 'kind': 'phase', 'detail': 'nominal'},
    'first_req': {
        't': 0,
        'kind': 'req',
        'detail': 'nom:session_ext -> 5003 [BRIDGE:allowed]',
    },
    'first_reboot': {
        't': 6000,
        'kind': 'reboot',
        'detail': 'reboot:gateway rules_loaded=True',
    },
    'first_rule_update': {
        't': 7060,
        'kind': 'rule_update',
        'detail': 'ru:bundle_17 ref=False fw=False',
    },
    'first_fault': {
        't': 1640,
        'kind': 'fault',
        'detail': 'untrusted_port_bridge_bypass',
    },
    'event_count': 110,
    'kinds': ['fault', 'phase', 'reboot', 'req', 'rule_reload', 'rule_update'],
    'faults': [[1640, 'untrusted_port_bridge_bypass']],
}
REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'untrusted_port_bridge_bypass',
    'seed': 14842789361132692930,
    'digest': 'b9813bd3a7526fd7e52b0d978d2396967dffea804f4b5508a0f24e4b2ded14ca',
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
        checks, group, "model.policy.rate_identity",
        "rate_limit <= 3 · rate_window_ms = 200",
        True,
        int(policy["rate_limit"]) == 3
        and int(policy["rate_window_ms"]) == 200,
    )
    _add(
        checks, group, "model.policy.capacity",
        "rule_table_capacity = 16",
        RULE_TABLE_CAPACITY,
        policy["rule_table_capacity"],
    )
    _add(
        checks, group, "model.policy.whitelist_sizes",
        "세션별 허용 목록 크기 = [4, 8, 7]",
        [4, 8, 7],
        [
            len(policy["default_whitelist"]),
            len(policy["extended_whitelist"]),
            len(policy["programming_whitelist"]),
        ],
    )

    ph = vec["phases"]
    _leaf_checks(checks, group, "model.phases", PHASES_CONTRACT, ph)
    for name in M.ALL_PHASES:
        span = ph.get(name, [0, 0])
        _add(
            checks,
            group,
            f"model.phases.{name}.ordered",
            f"{name} 구간 시작 < 끝",
            True,
            span[0] < span[1],
        )
    ordered = all(
        ph[M.ALL_PHASES[i]][1] <= ph[M.ALL_PHASES[i + 1]][0]
        for i in range(len(M.ALL_PHASES) - 1)
    )
    _add(
        checks, group, "model.phases.contiguous",
        "구간이 시간순으로 이어짐",
        True, ordered,
    )
    _add(
        checks, group, "model.phases.first_zero",
        "첫 구간 시작 = 0",
        0, ph[M.ALL_PHASES[0]][0],
    )
    _add(
        checks, group, "model.phases.last_end",
        "마지막 구간 끝 = sim_end",
        ph["sim_end"], ph[M.ALL_PHASES[-1]][1],
    )

    seeds = vec["seeds"]
    _leaf_checks(checks, group, "model.seeds", SEED_CONTRACT, seeds)
    raw_seed = seed_for(BASE_SEED, 0)
    _add(
        checks, group, "model.seeds.seed_recompute",
        "시드 seed_for 재계산",
        SEED_CONTRACT["seed"],
        f"{raw_seed:08X}",
    )
    _add(
        checks, group, "model.seeds.key_recompute",
        "키 derive_key 재계산",
        SEED_CONTRACT["key"],
        f"{derive_key(raw_seed):08X}",
    )
    _add(
        checks, group, "model.seeds.wrong_key_recompute",
        "틀린 키 derive_key(seed^1) 재계산",
        SEED_CONTRACT["wrong_key"],
        f"{derive_key(raw_seed ^ 0x01):08X}",
    )

    rules = vec["rules"]
    _leaf_checks(checks, group, "model.rules", RULE_CONTRACT, rules)
    _leaf_checks(
        checks, group, "model.rules.golden_rows",
        RULE_ROWS_CONTRACT, rules.get("golden_rows"),
    )
    _add(
        checks, group, "model.rules.digest_recompute",
        "골든 규칙 표 다이제스트 재계산",
        RULE_CONTRACT["golden_digest"],
        rule_table_digest(golden_rule_table()),
    )
    _add(
        checks, group, "model.rules.digest_matches_model",
        "모델 상수 GOLDEN_TABLE_DIGEST 일치",
        GOLDEN_TABLE_DIGEST,
        rules.get("golden_digest"),
    )
    _add(
        checks, group, "model.rules.vendor_over_capacity",
        "확장 번들 길이 = 용량 + 1",
        RULE_TABLE_CAPACITY + 1,
        rules.get("vendor_len"),
    )
    _add(
        checks, group, "model.rules.vendor_slot_overflow",
        "확장 규칙 slot = 16(용량 밖)",
        RULE_TABLE_CAPACITY,
        rules.get("vendor_last_slot"),
    )

    probes = vec["probe_vectors"]
    _add(
        checks, group, "model.probes.count", "표식 프로브 벡터 수",
        len(PROBE_CONTRACT), len(probes),
    )
    for idx, exp in enumerate(PROBE_CONTRACT):
        act = probes[idx] if idx < len(probes) else {}
        for field in ("name", "port", "src", "dst", "data", "resp", "rule"):
            _add(
                checks,
                group,
                f"model.probes.{idx}.{field}",
                f"프로브 벡터 {idx}.{field}",
                exp[field],
                act.get(field),
            )
    _add(
        checks, group, "model.probes.recompute",
        "프로브 벡터 = 기준 방화벽 재실행 일치",
        PROBE_CONTRACT,
        M._probe_vectors(BASE_SEED),
    )

    reasons = vec["reasons"]
    _add(
        checks, group, "model.reasons.count", "사유 수(센티널 포함)",
        len(REASONS_CONTRACT), len(reasons),
    )
    for key, exp_pair in REASONS_CONTRACT.items():
        act = reasons.get(key, {})
        _add(
            checks,
            group,
            f"model.reasons.{key}.code",
            f"사유 {key} 코드",
            exp_pair[0],
            act.get("code"),
        )
        _add(
            checks,
            group,
            f"model.reasons.{key}.domain",
            f"사유 {key} 도메인",
            exp_pair[1],
            act.get("domain"),
        )
        _add(
            checks,
            group,
            f"model.reasons.{key}.table",
            f"사유 {key} = 모델 표와 일치",
            f"{fault_code_hex(key)}/{FAULT_DOMAINS[key]}",
            f"{act.get('code')}/{act.get('domain')}",
        )
    _add(
        checks,
        group,
        "model.reasons.total",
        "사유 코드 표 크기",
        len(FAULT_CODES),
        len(reasons),
    )

    by_dom = vec["reasons_by_domain"]
    _leaf_checks(
        checks, group, "model.reasons_by_domain",
        REASONS_BY_DOMAIN_CONTRACT, by_dom,
    )
    _add(
        checks,
        group,
        "model.reasons_by_domain.domains",
        "도메인 목록 = 8개",
        sorted(DOMAIN_ORDER),
        sorted(by_dom),
    )
    covered = sum(len(v) for v in by_dom.values())
    _add(
        checks, group, "model.reasons_by_domain.cover",
        "도메인별 사유 합 = 사유 수",
        len(REASONS_CONTRACT), covered,
    )

    wil = vec["wilson"]
    _leaf_checks(checks, group, "model.wilson", WILSON_CONTRACT, wil)
    for key, (succ, total) in WILSON_INPUTS.items():
        _add(
            checks,
            group,
            f"model.wilson.{key}.recompute",
            f"Wilson {key}({succ}/{total}) 재계산",
            WILSON_CONTRACT[key],
            list(M.wilson_interval_pct(succ, total)),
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
        checks, group, "normal.deny_rule_hist_total",
        NORMAL_RULE_CONTRACT, normal.get("deny_rule_hist_total", {}),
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
            checks,
            group,
            f"normal.families.{fam}.phases",
            f"{fam} 실행 구간",
            list(exp["phases"]),
            act.get("phases"),
        )
        _add(
            checks,
            group,
            f"normal.families.{fam}.rate_zero",
            f"{fam} 오탐 0",
            0,
            act.get("false_alarms"),
        )
    for key in (
        "exchanges_total",
        "forwarded_total",
        "blocked_total",
        "functional_total",
        "reboots_total",
        "rule_updates_total",
        "rule_reloads_total",
        "negative_responses_total",
        "positive_responses_total",
    ):
        fam_sum = sum(f[key] for f in fams.values())
        _add(
            checks, group, f"normal.recompute.{key}",
            f"갈래별 {key} 합 = 정상 합계",
            normal.get(key), fam_sum,
        )
    _add(
        checks, group, "normal.recompute.exchange_identity",
        "긍정 + 부정 = 교환",
        normal.get("exchanges_total"),
        (normal.get("positive_responses_total", 0)
         + normal.get("negative_responses_total", 0)),
    )
    _add(
        checks, group, "normal.recompute.flow_identity",
        "전달 + 차단 = 교환",
        normal.get("exchanges_total"),
        (normal.get("forwarded_total", 0)
         + normal.get("blocked_total", 0)),
    )
    _add(
        checks, group, "normal.trials_sum",
        "갈래 시행 합 = 정상 시행",
        normal.get("trials"),
        sum(f["trials"] for f in fams.values()),
    )
    _add(
        checks, group, "normal.wilson_zero",
        "정상 오탐 0 시행",
        True,
        normal.get("false_alarms") == 0,
    )
    lo, hi = M.wilson_interval_pct(
        int(normal.get("false_alarms", 0)), int(normal.get("trials", 0))
    )
    _add(
        checks, group, "normal.wilson_upper",
        "정상 Wilson 95 % 상한 = 재계산",
        hi, normal.get("wilson95_upper_pct"),
    )
    _add(
        checks, group, "normal.wilson_lower",
        "정상 Wilson 95 % 하한 = 재계산",
        lo, normal.get("wilson95_lower_pct"),
    )
    _add(
        checks, group, "normal.event_zero",
        "정상 이벤트 0",
        False, bool(normal.get("event_count_total")),
    )
    _add(
        checks, group, "normal.audit_gap_zero",
        "정상 감사 누락 0",
        0, normal.get("audit_gap_total"),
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
                checks,
                group,
                f"scenario.{key}.{field}",
                f"{key}.{field}",
                exp_val,
                act.get(field),
            )
        _add(
            checks,
            group,
            f"scenario.{key}.description",
            f"{key} 설명 비어 있지 않음",
            True,
            bool(act.get("description")),
        )
        trials = int(act.get("trials", 0))
        detected = int(act.get("detected", 0))
        rate = act.get("detection_rate_pct")
        _add(
            checks,
            group,
            f"scenario.{key}.rate_recompute",
            f"{key} 탐지율 재계산",
            round(100.0 * detected / trials, 4) if trials else 0.0,
            rate,
        )
        lo, hi = M.wilson_interval_pct(detected, trials)
        _add(
            checks,
            group,
            f"scenario.{key}.wilson_lo",
            f"{key} Wilson 하한 재계산",
            lo,
            act.get("wilson95_lower_pct"),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.wilson_hi",
            f"{key} Wilson 상한 재계산",
            hi,
            act.get("wilson95_upper_pct"),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.extra_reasons_empty",
            f"{key} 기대 밖 사유 0",
            [],
            act.get("extra_reasons"),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.isolation_full",
            f"{key} 격리·복구 전 시행",
            [trials, trials],
            [act.get("isolated"), act.get("recovered")],
        )
        hist_sum = sum(act.get("reason_hist", {}).values())
        _add(
            checks,
            group,
            f"scenario.{key}.hist_sum",
            f"{key} 사유 히스토그램 합 = 탐지 시행 수",
            detected if exp.get("expected_reasons") else 0,
            hist_sum,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.domains_within",
            f"{key} 영향 도메인 ⊆ 기대 도메인",
            True,
            set(act.get("affected_domains", []))
            <= set(exp.get("expected_affected", [])),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.rule_digest_end",
            f"{key} 종료 규칙 표 = 골든",
            GOLDEN_TABLE_DIGEST,
            act.get("rule_digest_end"),
        )
        if exp.get("limitation"):
            _add(
                checks,
                group,
                f"scenario.{key}.limitation_zero",
                f"{key} 한계 탐지 0",
                0,
                detected,
            )
            _add(
                checks,
                group,
                f"scenario.{key}.audit_drop_seen",
                f"{key} 감사 누락 시행 = 전체 시행",
                trials,
                act.get("audit_dropped_trials"),
            )
            _add(
                checks,
                group,
                f"scenario.{key}.audit_gap_positive",
                f"{key} 감사 누락 합 > 0",
                True,
                int(act.get("audit_gap_total", 0)) > 0,
            )
        else:
            _add(
                checks,
                group,
                f"scenario.{key}.detect_full",
                f"{key} 탐지 전 시행",
                trials,
                detected,
            )
            _add(
                checks,
                group,
                f"scenario.{key}.blameless",
                f"{key} 피해 도메인 1개",
                1,
                len(act.get("affected_domains", [])),
            )
            _add(
                checks,
                group,
                f"scenario.{key}.audit_gap_zero",
                f"{key} 감사 누락 0",
                0,
                act.get("audit_gap_total"),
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
                checks,
                group,
                f"contract.scenario_meta.{key}.{field}",
                f"시나리오 정의 {key}.{field}",
                exp[field],
                act.get(field),
            )
        _add(
            checks,
            group,
            f"contract.scenario_meta.{key}.window",
            f"{key} 결함 창 start < end",
            True,
            int(act.get("fault_start_ms", 0))
            < int(act.get("fault_end_ms", 0)),
        )
        _add(
            checks,
            group,
            f"contract.scenario_meta.{key}.window_within",
            f"{key} 결함 창이 시행 시간 안",
            True,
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
        (tot.get("target_trials", 0)
         + tot.get("limitation_trials", 0)),
        tot.get("isolated"),
    )
    _add(
        checks, group, "contract.totals.recompute.recovered",
        "합계 복구 = 전체 시행",
        tot.get("isolated"), tot.get("recovered"),
    )
    _add(
        checks, group, "contract.totals.recompute.control",
        "대조 오탐 0",
        0, tot.get("control_false_alarms"),
    )
    _add(
        checks, group, "contract.totals.recompute.exchange_identity",
        "긍정 + 부정 = 교환",
        tot.get("exchanges"),
        (tot.get("positive_responses", 0)
         + tot.get("negative_responses", 0)),
    )
    _add(
        checks, group, "contract.totals.recompute.flow_identity",
        "전달 + 차단 = 교환",
        tot.get("exchanges"),
        (tot.get("forwarded", 0) + tot.get("blocked", 0)),
    )
    _add(
        checks, group, "contract.totals.recompute.scenario_sum",
        "시나리오 탐지 합 = 합계 탐지",
        tot.get("detected"),
        sum(
            s["detected"]
            for s in run["scenarios"].values()
            if not s.get("limitation")
        ),
    )
    _add(
        checks, group, "contract.totals.recompute.exchange_sum",
        "시나리오 교환 합 = 합계 교환",
        tot.get("exchanges"),
        sum(
            int(s["exchanges"]["max"] * s["trials"])
            for s in run["scenarios"].values()
        ),
    )
    errs = sorted(
        s.get("key")
        for s in run["scenarios"].values()
        if s.get("extra_reasons")
    )
    _add(
        checks, group, "contract.totals.recompute.extra_none",
        "기대 밖 사유 시나리오 0",
        [], errs,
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
        checks, group, "contract.trace.first_reboot", "첫 재부팅",
        TRACE_CONTRACT["first_reboot"], tr.get("first_reboot"),
    )
    _add(
        checks, group, "contract.trace.first_rule_update", "첫 규칙 적재",
        TRACE_CONTRACT["first_rule_update"],
        tr.get("first_rule_update"),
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
        "추적 이벤트 시간순 정렬",
        True,
        [ev["t"] for ev in tr.get("events", [])]
        == sorted(ev["t"] for ev in tr.get("events", [])),
    )
    _add(
        checks, group, "contract.trace.fault_first",
        "첫 결함 이벤트가 first_fault 와 일치",
        TRACE_CONTRACT["first_fault"],
        next(
            (
                ev
                for ev in tr.get("events", [])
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
            f"{key} 대조 오탐 0",
            0, s.get("control_false_alarms"),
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
        "### 차량 SW QA #19 — 진단 방화벽·세션 허용 목록·브리지 우회",
        (
            f"진단 방화벽 결함 주입 게이트 — {summary['verdict']} "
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
        f"{n['wilson95_upper_pct']} %) · 교환 {n['exchanges_total']:,} · "
        f"전달 {n['forwarded_total']:,} · 차단 {n['blocked_total']:,}"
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
        description="차량 SW QA #19 진단 방화벽 게이트"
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
        "experiment": "vehicle_sw/diag_firewall",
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
