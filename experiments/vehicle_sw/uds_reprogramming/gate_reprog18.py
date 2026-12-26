"""차량 SW QA #18 게이트 — UDS 재프로그래밍(0x34/0x36/0x37).

`prog_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(메모리 맵 ·
구간 경계 · 시드·키 · 이미지 · 프로브 요청→응답 · 사유·코드 표 · Wilson 구간),
정상 흐름 3갈래, 시나리오 15종(14 탐지·복구 + 한계 1종)의 탐지·격리·복구·지연,
정확한 골든 계약, 같은 시드 재현을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/uds_reprogramming/gate_reprog18.py \\
        --json reports/vehicle-sw-reprog18/run.json \\
        --gate-json reports/vehicle-sw-reprog18/gate.json \\
        --txt reports/vehicle-sw-reprog18/gate-run.txt
    python3 experiments/vehicle_sw/uds_reprogramming/gate_reprog18.py \\
        --from-json reports/vehicle-sw-reprog18/run.json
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

from experiments.vehicle_sw.uds_reprogramming import prog_sim as M
from experiments.vehicle_sw.uds_reprogramming.prog_model import (
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    derive_key,
    fault_code_hex,
    seed_for,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-reprog18" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-reprog18" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-reprog18" / "gate-run.txt"

WILSON_INPUTS: dict[str, tuple[int, int]] = {
    "zero_n600": (0, 600),
    "zero_n200": (0, 200),
    "full_n200": (200, 200),
    "n180_n200": (180, 200),
    "zero_n3000": (0, 3000),
}

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #18: UDS 재프로그래밍 흐름 제어·주소 검증',
    'experiment': 'vehicle_sw/uds_reprogramming',
    'schema_version': 1,
    'base_seed': 20261241,
    'scenario_order': [
        'addr_out_of_range_accepted',
        'length_out_of_range_accepted',
        'alignment_violation_accepted',
        'unauthorized_session_request',
        'bsc_skip_accepted',
        'bsc_duplicate_rejected',
        'bsc_wrap_error',
        'max_block_length_exceeded',
        'resend_after_abort_mismatch',
        'transfer_exit_early_accepted',
        'checksum_fail_accepted',
        'flash_write_bitflip_undetected',
        'power_loss_incomplete_flag_missing',
        'nrc_mapping_error',
        'erase_wear_unobservable',
    ],
    'scenario_meta': {
        'addr_out_of_range_accepted': {
            'family': 'address',
            'fault_start_ms': 2376,
            'fault_end_ms': 4136,
            'expected_reasons': ['addr_out_of_range_accepted'],
            'expected_affected': ['ADDRESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'length_out_of_range_accepted': {
            'family': 'address',
            'fault_start_ms': 2376,
            'fault_end_ms': 4136,
            'expected_reasons': ['length_out_of_range_accepted'],
            'expected_affected': ['ADDRESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'alignment_violation_accepted': {
            'family': 'address',
            'fault_start_ms': 2376,
            'fault_end_ms': 4136,
            'expected_reasons': ['alignment_violation_accepted'],
            'expected_affected': ['ADDRESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'unauthorized_session_request': {
            'family': 'access',
            'fault_start_ms': 2376,
            'fault_end_ms': 4136,
            'expected_reasons': ['unauthorized_session_request'],
            'expected_affected': ['ACCESS'],
            'detect_expected': True,
            'limitation': False,
        },
        'bsc_skip_accepted': {
            'family': 'bsc',
            'fault_start_ms': 4136,
            'fault_end_ms': 6072,
            'expected_reasons': ['bsc_skip_accepted'],
            'expected_affected': ['BSC'],
            'detect_expected': True,
            'limitation': False,
        },
        'bsc_duplicate_rejected': {
            'family': 'bsc',
            'fault_start_ms': 4136,
            'fault_end_ms': 6072,
            'expected_reasons': ['bsc_duplicate_rejected'],
            'expected_affected': ['BSC'],
            'detect_expected': True,
            'limitation': False,
        },
        'bsc_wrap_error': {
            'family': 'bsc',
            'fault_start_ms': 0,
            'fault_end_ms': 2376,
            'expected_reasons': ['bsc_wrap_error'],
            'expected_affected': ['BSC'],
            'detect_expected': True,
            'limitation': False,
        },
        'max_block_length_exceeded': {
            'family': 'length',
            'fault_start_ms': 4136,
            'fault_end_ms': 6072,
            'expected_reasons': ['max_block_length_exceeded'],
            'expected_affected': ['LENGTH'],
            'detect_expected': True,
            'limitation': False,
        },
        'resend_after_abort_mismatch': {
            'family': 'data',
            'fault_start_ms': 7112,
            'fault_end_ms': 7472,
            'expected_reasons': ['resend_offset_mismatch'],
            'expected_affected': ['DATA'],
            'detect_expected': True,
            'limitation': False,
        },
        'transfer_exit_early_accepted': {
            'family': 'flow',
            'fault_start_ms': 4136,
            'fault_end_ms': 6072,
            'expected_reasons': ['transfer_exit_early_accepted'],
            'expected_affected': ['FLOW'],
            'detect_expected': True,
            'limitation': False,
        },
        'checksum_fail_accepted': {
            'family': 'data',
            'fault_start_ms': 7472,
            'fault_end_ms': 7896,
            'expected_reasons': ['checksum_fail_accepted'],
            'expected_affected': ['DATA'],
            'detect_expected': True,
            'limitation': False,
        },
        'flash_write_bitflip_undetected': {
            'family': 'data',
            'fault_start_ms': 0,
            'fault_end_ms': 2376,
            'expected_reasons': ['flash_write_bitflip_undetected'],
            'expected_affected': ['DATA'],
            'detect_expected': True,
            'limitation': False,
        },
        'power_loss_incomplete_flag_missing': {
            'family': 'nvm',
            'fault_start_ms': 6072,
            'fault_end_ms': 7112,
            'expected_reasons': ['incomplete_flag_missing'],
            'expected_affected': ['NVM'],
            'detect_expected': True,
            'limitation': False,
        },
        'nrc_mapping_error': {
            'family': 'nrc',
            'fault_start_ms': 2376,
            'fault_end_ms': 4136,
            'expected_reasons': ['nrc_mapping_error'],
            'expected_affected': ['NRC'],
            'detect_expected': True,
            'limitation': False,
        },
        'erase_wear_unobservable': {
            'family': 'wear',
            'fault_start_ms': 0,
            'fault_end_ms': 10304,
            'expected_reasons': [],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'tick_ms': 10,
    'req_gap_ms': 40,
    'block_slot_ms': 8,
    'power_cycle_ms': 400,
    'boot_delay_ms': 40,
    'anomaly_latch_ms': 300,
    'sim_end_ms': 10304,
    'probe_mid_ms': 4136,
    'max_blocks': 256,
    'blocks_per_image': 256,
    'small_blocks': 8,
    'powerloss_blocks': 40,
    'probe_count': 17,
    'service_count': 7,
    'domain_count': 8,
    'reason_count': 15,
    'scenario_count': 15,
}
MEMORY_CONTRACT: dict[str, Any] = {
    'boot_base': 0,
    'boot_size': 65536,
    'app_base': 65536,
    'app_end': 73728,
    'app_size': 8192,
    'align': 32,
    'max_block_data': 32,
    'max_block_length': 34,
    'alfid': 68,
    'max_blocks': 256,
    'small_size': 256,
    'small_blocks': 8,
    'bsc_wrap_from': 255,
    'bsc_wrap_to': 0,
    'erase_budget': 16,
    'wear_multiplier': 4,
    'bitflip_block': 100,
    'bitflip_offset': 3168,
    'tick_ms': 10,
    'req_gap_ms': 40,
    'block_slot_ms': 8,
    'boot_delay_ms': 40,
    'power_cycle_ms': 400,
    'anomaly_latch_ms': 300,
}
PHASES_CONTRACT: dict[str, Any] = {
    'nominal': [0, 2376],
    'probes': [2376, 6072],
    'powerloss': [6072, 7112],
    'abort_resume': [7112, 7472],
    'badimage': [7472, 7896],
    'recovery': [7896, 10304],
    'probe_mid': 4136,
    'sim_end': 10304,
}
SEED_CONTRACT: dict[str, Any] = {
    'seed': 'AFC1DEE7',
    'key': '681804DF',
    'wrong_key': '6818045F',
}
IMAGE_CONTRACT: dict[str, Any] = {
    'size': 8192,
    'crc': 'FE4AA4E0',
    'digest16': 'ab1c7a5f852bf7c2',
    'block1_hex': '7295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
    'block100_hex': '3880B0000CD7214BB5AD031E68EDE9762C32459DE81FBB262C8C6C2FEE0F0875',
    'block256_hex': '513CB7D5E6A5C8013B4DEE342B24DD09BDD88711AE708E3DFD27C100FE4AA4E0',
    'bad_size': 256,
    'bad_crc': '19009515',
    'bad_digest16': 'c6f237672d1b6f90',
}
PROBE_CONTRACT: list[dict[str, str]] = [
    {'name': 'p01:addr_low', 'req': '3400440000F00000002000', 'resp': '7F3431'},
    {'name': 'p02:len_cross', 'req': '34004400011FE000002000', 'resp': '7F3431'},
    {'name': 'p03:len_big', 'req': '3400440001000000004000', 'resp': '7F3431'},
    {'name': 'p04:align_addr', 'req': '3400440001001000001000', 'resp': '7F3431'},
    {'name': 'p05:align_len', 'req': '3400440001000000001010', 'resp': '7F3431'},
    {'name': 'p06:session_default', 'req': '1001', 'resp': '5001'},
    {'name': 'p06:download', 'req': '3400440001000000002000', 'resp': '7F347F'},
    {'name': 'p07:session_extended', 'req': '1003', 'resp': '5003'},
    {'name': 'p07:download', 'req': '3400440001000000002000', 'resp': '7F347F'},
    {'name': 'p08:session_default', 'req': '1001', 'resp': '5001'},
    {'name': 'p08:session_programming', 'req': '1002', 'resp': '5002'},
    {'name': 'p08:download', 'req': '3400440001000000002000', 'resp': '7F3433'},
    {'name': 'p09:format_truncated', 'req': '3400440001', 'resp': '7F3413'},
    {'name': 'p10:format_alfid0', 'req': '340000', 'resp': '7F3413'},
    {
        'name': 'p11:no_transfer_36',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7F3624',
    },
    {'name': 'p12:no_transfer_37', 'req': '37', 'resp': '7F3724'},
    {'name': 'p13:download', 'req': '3400440001000000002000', 'resp': '74200022'},
    {
        'name': 'p13:b_skip_start',
        'req': '36027295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7F3673',
    },
    {
        'name': 'p13:b01',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {'name': 'p14:download', 'req': '3400440001000000002000', 'resp': '74200022'},
    {
        'name': 'p14:b01',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {
        'name': 'p14:b02_too_long',
        'req': (
            '36027F796931677D5F73499CEA2AC9B3E4ABDCF08321DA8F050A5E21EFF4072E9B21EE'
        ),
        'resp': '7F3613',
    },
    {
        'name': 'p14:b02',
        'req': '36027F796931677D5F73499CEA2AC9B3E4ABDCF08321DA8F050A5E21EFF4072E9B21',
        'resp': '7602',
    },
    {'name': 'p15:download', 'req': '3400440001000000002000', 'resp': '74200022'},
    {
        'name': 'p15:b01',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {
        'name': 'p15:b03_skip',
        'req': '3603794B12843C127F52292DFF68138765BE0CA219893A80A99A801386C76B387755',
        'resp': '7F3673',
    },
    {
        'name': 'p15:b02',
        'req': '36027F796931677D5F73499CEA2AC9B3E4ABDCF08321DA8F050A5E21EFF4072E9B21',
        'resp': '7602',
    },
    {'name': 'p16:download', 'req': '3400440001000000002000', 'resp': '74200022'},
    {
        'name': 'p16:b01',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {
        'name': 'p16:b01_dup',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {
        'name': 'p16:b02',
        'req': '36027F796931677D5F73499CEA2AC9B3E4ABDCF08321DA8F050A5E21EFF4072E9B21',
        'resp': '7602',
    },
    {'name': 'p17:download', 'req': '3400440001000000002000', 'resp': '74200022'},
    {
        'name': 'p17:b01',
        'req': '36017295EEE38EF1434988043404546B9482E64F1721209586AD55545FC3B603B997',
        'resp': '7601',
    },
    {'name': 'p17:exit_early', 'req': '37', 'resp': '7F3724'},
]
REASONS_CONTRACT: dict[str, list[str]] = {
    'unauthorized_session_request': ['E811', 'ACCESS'],
    'addr_out_of_range_accepted': ['E821', 'ADDRESS'],
    'length_out_of_range_accepted': ['E822', 'ADDRESS'],
    'alignment_violation_accepted': ['E823', 'ADDRESS'],
    'bsc_skip_accepted': ['E831', 'BSC'],
    'bsc_duplicate_rejected': ['E832', 'BSC'],
    'bsc_wrap_error': ['E833', 'BSC'],
    'max_block_length_exceeded': ['E841', 'LENGTH'],
    'transfer_exit_early_accepted': ['E851', 'FLOW'],
    'resend_offset_mismatch': ['E861', 'DATA'],
    'checksum_fail_accepted': ['E862', 'DATA'],
    'flash_write_bitflip_undetected': ['E863', 'DATA'],
    'incomplete_flag_missing': ['E871', 'NVM'],
    'nrc_mapping_error': ['E881', 'NRC'],
    'unclassified_mismatch': ['E8FF', 'NRC'],
}
REASONS_BY_DOMAIN_CONTRACT: dict[str, list[str]] = {
    'ACCESS': ['unauthorized_session_request'],
    'ADDRESS': [
        'addr_out_of_range_accepted',
        'length_out_of_range_accepted',
        'alignment_violation_accepted',
    ],
    'BSC': ['bsc_skip_accepted', 'bsc_duplicate_rejected', 'bsc_wrap_error'],
    'LENGTH': ['max_block_length_exceeded'],
    'FLOW': ['transfer_exit_early_accepted'],
    'DATA': [
        'resend_offset_mismatch',
        'checksum_fail_accepted',
        'flash_write_bitflip_undetected',
    ],
    'NVM': ['incomplete_flag_missing'],
    'NRC': ['nrc_mapping_error', 'unclassified_mismatch'],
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
    'exchanges_total': 141000,
    'blocks_ok_total': 114400,
    'block_dups_total': 200,
    'erases_total': 1000,
    'resets_total': 600,
    'boots_total': 800,
    'power_cycles_total': 200,
    'negative_responses_total': 4000,
    'positive_responses_total': 137000,
    'erase_wear_total': 1000,
    'event_count_total': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_lower_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
}
NORMAL_NRC_CONTRACT: dict[str, int] = {
    '114': 200,
    '115': 800,
    '127': 400,
    '19': 600,
    '36': 800,
    '49': 1000,
    '51': 200,
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_nominal_download': {
        'family': 'normal_nominal_download',
        'label': '명목 다운로드(지우기 → 0x34 → 256블록 · 재전송 1회 → 0x37 → 리셋)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 52800,
        'blocks_ok_total': 51200,
        'block_dups_total': 0,
        'erases_total': 200,
        'resets_total': 200,
        'boots_total': 200,
        'power_cycles_total': 0,
        'negative_responses_total': 200,
        'positive_responses_total': 52600,
        'erase_wear_total': 200,
        'event_count_total': 0,
        'phases': ['nominal'],
    },
    'normal_validation_probes': {
        'family': 'normal_validation_probes',
        'label': '검증 프로브 17개(주소·길이·정렬·세션·보안·형식·BSC·길이·조기 0x37)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 20400,
        'blocks_ok_total': 1600,
        'block_dups_total': 200,
        'erases_total': 0,
        'resets_total': 0,
        'boots_total': 0,
        'power_cycles_total': 0,
        'negative_responses_total': 3200,
        'positive_responses_total': 17200,
        'erase_wear_total': 0,
        'event_count_total': 0,
        'phases': ['probes'],
    },
    'normal_recovery_flows': {
        'family': 'normal_recovery_flows',
        'label': '전원 차단 복구 · 중단·재전송 · 불량 이미지 거부 · 복구 다운로드',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 67800,
        'blocks_ok_total': 61600,
        'block_dups_total': 0,
        'erases_total': 800,
        'resets_total': 400,
        'boots_total': 600,
        'power_cycles_total': 200,
        'negative_responses_total': 600,
        'positive_responses_total': 67200,
        'erase_wear_total': 800,
        'event_count_total': 0,
        'phases': ['powerloss', 'abort_resume', 'badimage', 'recovery'],
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'addr_out_of_range_accepted': {
        'label': '범위 밖 0x34 주소 수락',
        'family': 'address',
        'expected_reasons': ['addr_out_of_range_accepted'],
        'expected_affected': ['ADDRESS'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2376,
        'fault_end_ms': 4136,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'extra_reasons': [],
        'reason_hist': {'addr_out_of_range_accepted': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'addr_out_of_range_accepted': 200},
        'first_detection_latency_ms': {'median': 160.0, 'min': 160.0, 'max': 160.0},
        'detection_latency_ms': {'median': 160.0, 'min': 160.0, 'max': 160.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 2836.0, 'min': 2836.0, 'max': 2836.0},
        'last_event_time_ms': {'median': 2536.0, 'min': 2536.0, 'max': 2536.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'length_out_of_range_accepted': {
        'label': '영역을 넘는 0x34 길이 수락',
        'family': 'address',
        'expected_reasons': ['length_out_of_range_accepted'],
        'expected_affected': ['ADDRESS'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2376,
        'fault_end_ms': 4136,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'extra_reasons': [],
        'reason_hist': {'length_out_of_range_accepted': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'length_out_of_range_accepted': 400},
        'first_detection_latency_ms': {'median': 360.0, 'min': 360.0, 'max': 360.0},
        'detection_latency_ms': {'median': 360.0, 'min': 360.0, 'max': 360.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3236.0, 'min': 3236.0, 'max': 3236.0},
        'last_event_time_ms': {'median': 2936.0, 'min': 2936.0, 'max': 2936.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'alignment_violation_accepted': {
        'label': '정렬 위반 0x34 주소·길이 수락',
        'family': 'address',
        'expected_reasons': ['alignment_violation_accepted'],
        'expected_affected': ['ADDRESS'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2376,
        'fault_end_ms': 4136,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDRESS'],
        'extra_reasons': [],
        'reason_hist': {'alignment_violation_accepted': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'alignment_violation_accepted': 400},
        'first_detection_latency_ms': {'median': 760.0, 'min': 760.0, 'max': 760.0},
        'detection_latency_ms': {'median': 760.0, 'min': 760.0, 'max': 760.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3636.0, 'min': 3636.0, 'max': 3636.0},
        'last_event_time_ms': {'median': 3336.0, 'min': 3336.0, 'max': 3336.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'unauthorized_session_request': {
        'label': '세션·보안 게이트 없이 0x34 수락',
        'family': 'access',
        'expected_reasons': ['unauthorized_session_request'],
        'expected_affected': ['ACCESS'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2376,
        'fault_end_ms': 4136,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ACCESS'],
        'extra_reasons': [],
        'reason_hist': {'unauthorized_session_request': 200},
        'event_count': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'fault_counts_total': {'unauthorized_session_request': 600},
        'first_detection_latency_ms': {'median': 1200.0, 'min': 1200.0, 'max': 1200.0},
        'detection_latency_ms': {'median': 1200.0, 'min': 1200.0, 'max': 1200.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 4396.0, 'min': 4396.0, 'max': 4396.0},
        'last_event_time_ms': {'median': 4096.0, 'min': 4096.0, 'max': 4096.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'bsc_skip_accepted': {
        'label': '건너뛴 블록 시퀀스 카운터 수락',
        'family': 'bsc',
        'expected_reasons': ['bsc_skip_accepted'],
        'expected_affected': ['BSC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 4136,
        'fault_end_ms': 6072,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['BSC'],
        'extra_reasons': [],
        'reason_hist': {'bsc_skip_accepted': 200},
        'event_count': {'median': 11.0, 'min': 11.0, 'max': 11.0},
        'fault_counts_total': {'bsc_skip_accepted': 2200},
        'first_detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6332.0, 'min': 6332.0, 'max': 6332.0},
        'last_event_time_ms': {'median': 6032.0, 'min': 6032.0, 'max': 6032.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'bsc_duplicate_rejected': {
        'label': '중복 BSC 재전송을 73으로 거부',
        'family': 'bsc',
        'expected_reasons': ['bsc_duplicate_rejected'],
        'expected_affected': ['BSC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 4136,
        'fault_end_ms': 6072,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['BSC'],
        'extra_reasons': [],
        'reason_hist': {'bsc_duplicate_rejected': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'bsc_duplicate_rejected': 200},
        'first_detection_latency_ms': {'median': 1672.0, 'min': 1672.0, 'max': 1672.0},
        'detection_latency_ms': {'median': 1672.0, 'min': 1672.0, 'max': 1672.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6108.0, 'min': 6108.0, 'max': 6108.0},
        'last_event_time_ms': {'median': 5808.0, 'min': 5808.0, 'max': 5808.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'bsc_wrap_error': {
        'label': 'BSC 래핑 오류(0xFF 뒤 0x00 대신 0x01)',
        'family': 'bsc',
        'expected_reasons': ['bsc_wrap_error'],
        'expected_affected': ['BSC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 2376,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['BSC'],
        'extra_reasons': [],
        'reason_hist': {'bsc_wrap_error': 200},
        'event_count': {'median': 18.0, 'min': 18.0, 'max': 18.0},
        'fault_counts_total': {'bsc_wrap_error': 3600},
        'first_detection_latency_ms': {'median': 2248.0, 'min': 2248.0, 'max': 2248.0},
        'detection_latency_ms': {'median': 2248.0, 'min': 2248.0, 'max': 2248.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6332.0, 'min': 6332.0, 'max': 6332.0},
        'last_event_time_ms': {'median': 6032.0, 'min': 6032.0, 'max': 6032.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'max_block_length_exceeded': {
        'label': 'maxNumberOfBlockLength 초과 블록 수락',
        'family': 'length',
        'expected_reasons': ['max_block_length_exceeded'],
        'expected_affected': ['LENGTH'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 4136,
        'fault_end_ms': 6072,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['LENGTH'],
        'extra_reasons': [],
        'reason_hist': {'max_block_length_exceeded': 200},
        'event_count': {'median': 10.0, 'min': 10.0, 'max': 10.0},
        'fault_counts_total': {'max_block_length_exceeded': 2000},
        'first_detection_latency_ms': {'median': 1224.0, 'min': 1224.0, 'max': 1224.0},
        'detection_latency_ms': {'median': 1224.0, 'min': 1224.0, 'max': 1224.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6332.0, 'min': 6332.0, 'max': 6332.0},
        'last_event_time_ms': {'median': 6032.0, 'min': 6032.0, 'max': 6032.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'resend_after_abort_mismatch': {
        'label': '73 뒤 재전송 블록 오프셋 어긋남',
        'family': 'data',
        'expected_reasons': ['resend_offset_mismatch'],
        'expected_affected': ['DATA'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 7112,
        'fault_end_ms': 7472,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['DATA'],
        'extra_reasons': [],
        'reason_hist': {'resend_offset_mismatch': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'resend_offset_mismatch': 400},
        'first_detection_latency_ms': {'median': 272.0, 'min': 272.0, 'max': 272.0},
        'detection_latency_ms': {'median': 272.0, 'min': 272.0, 'max': 272.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 7692.0, 'min': 7692.0, 'max': 7692.0},
        'last_event_time_ms': {'median': 7392.0, 'min': 7392.0, 'max': 7392.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'transfer_exit_early_accepted': {
        'label': '미완 전송 0x37 조기 수락',
        'family': 'flow',
        'expected_reasons': ['transfer_exit_early_accepted'],
        'expected_affected': ['FLOW'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 4136,
        'fault_end_ms': 6072,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FLOW'],
        'extra_reasons': [],
        'reason_hist': {'transfer_exit_early_accepted': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'transfer_exit_early_accepted': 200},
        'first_detection_latency_ms': {'median': 1896.0, 'min': 1896.0, 'max': 1896.0},
        'detection_latency_ms': {'median': 1896.0, 'min': 1896.0, 'max': 1896.0},
        'recovery_latency_ms': {'median': 1360.0, 'min': 1360.0, 'max': 1360.0},
        'recovery_time_ms': {'median': 7392.0, 'min': 7392.0, 'max': 7392.0},
        'last_event_time_ms': {'median': 6032.0, 'min': 6032.0, 'max': 6032.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'checksum_fail_accepted': {
        'label': 'CRC 불일치 이미지 0x37 수락',
        'family': 'data',
        'expected_reasons': ['checksum_fail_accepted'],
        'expected_affected': ['DATA'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 7472,
        'fault_end_ms': 7896,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['DATA'],
        'extra_reasons': [],
        'reason_hist': {'checksum_fail_accepted': 200},
        'event_count': {'median': 2.0, 'min': 2.0, 'max': 2.0},
        'fault_counts_total': {'checksum_fail_accepted': 400},
        'first_detection_latency_ms': {'median': 304.0, 'min': 304.0, 'max': 304.0},
        'detection_latency_ms': {'median': 304.0, 'min': 304.0, 'max': 304.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 8156.0, 'min': 8156.0, 'max': 8156.0},
        'last_event_time_ms': {'median': 7856.0, 'min': 7856.0, 'max': 7856.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'flash_write_bitflip_undetected': {
        'label': '쓰기 비트 반전을 버퍼 CRC로 통과',
        'family': 'data',
        'expected_reasons': ['flash_write_bitflip_undetected'],
        'expected_affected': ['DATA'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 0,
        'fault_end_ms': 2376,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['DATA'],
        'extra_reasons': [],
        'reason_hist': {'flash_write_bitflip_undetected': 200},
        'event_count': {'median': 173.0, 'min': 173.0, 'max': 173.0},
        'fault_counts_total': {'flash_write_bitflip_undetected': 34600},
        'first_detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 6332.0, 'min': 6332.0, 'max': 6332.0},
        'last_event_time_ms': {'median': 6032.0, 'min': 6032.0, 'max': 6032.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'power_loss_incomplete_flag_missing': {
        'label': '전원 차단 뒤 미완 플래그 누락',
        'family': 'nvm',
        'expected_reasons': ['incomplete_flag_missing'],
        'expected_affected': ['NVM'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 6072,
        'fault_end_ms': 7112,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NVM'],
        'extra_reasons': [],
        'reason_hist': {'incomplete_flag_missing': 200},
        'event_count': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'fault_counts_total': {'incomplete_flag_missing': 200},
        'first_detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'detection_latency_ms': {'median': 1000.0, 'min': 1000.0, 'max': 1000.0},
        'recovery_latency_ms': {'median': 784.0, 'min': 784.0, 'max': 784.0},
        'recovery_time_ms': {'median': 7856.0, 'min': 7856.0, 'max': 7856.0},
        'last_event_time_ms': {'median': 7072.0, 'min': 7072.0, 'max': 7072.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'nrc_mapping_error': {
        'label': '부정 응답 코드 매핑 오답',
        'family': 'nrc',
        'expected_reasons': ['nrc_mapping_error'],
        'expected_affected': ['NRC'],
        'detect_expected': True,
        'limitation': False,
        'fault_start_ms': 2376,
        'fault_end_ms': 4136,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NRC'],
        'extra_reasons': [],
        'reason_hist': {'nrc_mapping_error': 200},
        'event_count': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'fault_counts_total': {'nrc_mapping_error': 1000},
        'first_detection_latency_ms': {'median': 160.0, 'min': 160.0, 'max': 160.0},
        'detection_latency_ms': {'median': 160.0, 'min': 160.0, 'max': 160.0},
        'recovery_latency_ms': {'median': 300.0, 'min': 300.0, 'max': 300.0},
        'recovery_time_ms': {'median': 3636.0, 'min': 3636.0, 'max': 3636.0},
        'last_event_time_ms': {'median': 3336.0, 'min': 3336.0, 'max': 3336.0},
        'blast_radius': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'wear_over_budget': 0,
    },
    'erase_wear_unobservable': {
        'label': '지우기 마모 4배(의도된 한계)',
        'family': 'wear',
        'expected_reasons': [],
        'expected_affected': [],
        'detect_expected': False,
        'limitation': True,
        'fault_start_ms': 0,
        'fault_end_ms': 10304,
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
        'exchanges': {'median': 705.0, 'min': 705.0, 'max': 705.0},
        'blocks_ok': {'median': 572.0, 'min': 572.0, 'max': 572.0},
        'block_dups': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'erases': {'median': 5.0, 'min': 5.0, 'max': 5.0},
        'resets': {'median': 3.0, 'min': 3.0, 'max': 3.0},
        'boots': {'median': 4.0, 'min': 4.0, 'max': 4.0},
        'power_cycles': {'median': 1.0, 'min': 1.0, 'max': 1.0},
        'negative_responses': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'positive_responses': {'median': 685.0, 'min': 685.0, 'max': 685.0},
        'nrc_hist': {'19': 3, '36': 4, '49': 5, '51': 1, '114': 1, '115': 4, '127': 2},
        'checkpoints': {'median': 709.0, 'min': 709.0, 'max': 709.0},
        'erase_wear': {'median': 20.0, 'min': 20.0, 'max': 20.0},
        'wear_over_budget': 200,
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
    'exchanges': 2115000,
    'blocks_ok': 1716000,
    'block_dups': 3000,
    'erases': 15000,
    'resets': 9000,
    'boots': 12000,
    'power_cycles': 3000,
    'negative_responses': 60000,
    'positive_responses': 2055000,
    'fault_events': 46400,
    'wear_over_budget': 200,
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
    'scenario': 'addr_out_of_range_accepted',
    'seed': 14600694199676489689,
    'first_phase': {'t': 0, 'kind': 'phase', 'detail': 'nominal'},
    'first_req': {'t': 0, 'kind': 'req', 'detail': 'nom:session -> 5002'},
    'first_boot': {'t': 2336, 'kind': 'boot', 'detail': 'nom:boot ref=app ecu=app'},
    'first_fault': {
        't': 2536,
        'kind': 'fault',
        'detail': 'addr_out_of_range_accepted',
    },
    'event_count': 64,
    'kinds': ['boot', 'fault', 'phase', 'power', 'req'],
    'faults': [[2536, 'addr_out_of_range_accepted']],
}
REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'addr_out_of_range_accepted',
    'seed': 14600694199676489689,
    'digest': '3da82cc3867fedb1d68348c5d66c4d1a4f36ae079bdffcf69530f2a672054741',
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

    mem = vec["memory"]
    _leaf_checks(checks, group, "model.memory", MEMORY_CONTRACT, mem)
    _add(
        checks,
        group,
        "model.memory.app_end_recompute",
        "app_end = app_base + app_size",
        MEMORY_CONTRACT["app_end"],
        mem["app_base"] + mem["app_size"],
    )
    _add(
        checks,
        group,
        "model.memory.max_block_length_recompute",
        "max_block_length = 1 + 1 + max_block_data",
        MEMORY_CONTRACT["max_block_length"],
        2 + mem["max_block_data"],
    )
    _add(
        checks,
        group,
        "model.memory.max_blocks_recompute",
        "max_blocks = app_size // max_block_data",
        MEMORY_CONTRACT["max_blocks"],
        mem["app_size"] // mem["max_block_data"],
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
        checks, group, "model.phases.contiguous", "구간이 시간순으로 이어짐",
        True, ordered,
    )

    seeds = vec["seeds"]
    _leaf_checks(checks, group, "model.seeds", SEED_CONTRACT, seeds)
    raw_seed = seed_for(M.BASE_SEED, 0)
    _add(
        checks,
        group,
        "model.seeds.seed_recompute",
        "시드 seed_for 재계산",
        SEED_CONTRACT["seed"],
        f"{raw_seed:08X}",
    )
    _add(
        checks,
        group,
        "model.seeds.key_recompute",
        "키 derive_key 재계산",
        SEED_CONTRACT["key"],
        f"{derive_key(raw_seed):08X}",
    )
    _add(
        checks,
        group,
        "model.seeds.wrong_key_recompute",
        "틀린 키 derive_key(seed^1) 재계산",
        SEED_CONTRACT["wrong_key"],
        f"{derive_key(raw_seed ^ 0x01):08X}",
    )

    img = vec["image"]
    _leaf_checks(checks, group, "model.image", IMAGE_CONTRACT, img)
    fresh = M.make_image(M.APP_SIZE, M.BASE_SEED)
    _add(
        checks,
        group,
        "model.image.crc_recompute",
        "이미지 CRC 재계산",
        IMAGE_CONTRACT["crc"],
        M.image_crc_hex(fresh),
    )
    _add(
        checks,
        group,
        "model.image.digest_recompute",
        "이미지 다이제스트 재계산",
        IMAGE_CONTRACT["digest16"],
        M._digest_text(fresh.hex()),
    )

    probes = vec["probe_vectors"]
    _add(
        checks, group, "model.probes.count", "프로브 벡터 수",
        len(PROBE_CONTRACT), len(probes),
    )
    for idx, exp in enumerate(PROBE_CONTRACT):
        act = probes[idx] if idx < len(probes) else {}
        for field in ("name", "req", "resp"):
            _add(
                checks,
                group,
                f"model.probes.{idx}.{field}",
                f"프로브 벡터 {idx}.{field}",
                exp[field],
                act.get(field),
            )
    _add(
        checks,
        group,
        "model.probes.recompute",
        "프로브 벡터 = 기준 ECU 재실행 일치",
        PROBE_CONTRACT,
        M._probe_vectors(M.BASE_SEED),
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
    fam_exch = sum(f["exchanges_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.exchanges",
        "갈래별 교환 합 = 정상 합계",
        normal.get("exchanges_total"), fam_exch,
    )
    fam_blocks = sum(f["blocks_ok_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.blocks_ok",
        "갈래별 수락 블록 합 = 정상 합계",
        normal.get("blocks_ok_total"), fam_blocks,
    )
    fam_erases = sum(f["erases_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.erases",
        "갈래별 지우기 합 = 정상 합계",
        normal.get("erases_total"), fam_erases,
    )
    fam_boots = sum(f["boots_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.boots",
        "갈래별 부팅 합 = 정상 합계",
        normal.get("boots_total"), fam_boots,
    )
    fam_neg = sum(f["negative_responses_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.negatives",
        "갈래별 부정 응답 합 = 정상 합계",
        normal.get("negative_responses_total"), fam_neg,
    )
    fam_pos = sum(f["positive_responses_total"] for f in fams.values())
    _add(
        checks, group, "normal.recompute.positives",
        "갈래별 긍정 응답 합 = 정상 합계",
        normal.get("positive_responses_total"), fam_pos,
    )
    _add(
        checks, group, "normal.recompute.exchange_identity",
        "긍정 + 부정 = 교환",
        normal.get("exchanges_total"),
        (normal.get("positive_responses_total", 0)
         + normal.get("negative_responses_total", 0)),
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
        wear = act.get("wear_over_budget")
        _add(
            checks,
            group,
            f"scenario.{key}.wear_budget",
            f"{key} 예산 초과 시행 수",
            trials if exp.get("limitation") else 0,
            wear,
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
        checks, group, "contract.totals.recompute.scenario_sum",
        "시나리오 탐지 합 = 합계 탐지",
        tot.get("detected"),
        sum(
            s["detected"]
            for s in run["scenarios"].values()
            if not s.get("limitation")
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
        checks, group, "contract.trace.first_boot", "첫 부팅 관측",
        TRACE_CONTRACT["first_boot"], tr.get("first_boot"),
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
        M._trial_seed(M.BASE_SEED, 0, 0), rp.get("seed"),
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
        "### 차량 SW QA #18 — UDS 재프로그래밍(0x34/0x36/0x37)",
        (
            f"재프로그래밍 결함 주입 게이트 — {summary['verdict']} "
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
        f"블록 {n['blocks_ok_total']:,} · 지우기 {n['erases_total']:,}"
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
        description="차량 SW QA #18 재프로그래밍 게이트"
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
        "experiment": "vehicle_sw/uds_reprogramming",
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
