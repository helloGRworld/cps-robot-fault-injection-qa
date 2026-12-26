"""차량 SW QA #21 게이트 — DEM 영구 DTC·에이징 주기 백업·리셋 내구성.

`dem_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(정책 · 상태
비트 · 시드·CRC · 스냅샷 · 프로브 요청→응답 · 사유·코드 표 · Wilson 구간),
정상 흐름 3갈래, 시나리오 14종(13 탐지·복구 + 한계 1종)의 탐지·격리·복구·
지연, 정확한 골든 계약, 같은 시드 재현을 채점하고 `gate.json` 과 텍스트
요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/dem_permanent_dtc/gate_dem21.py \\
        --json reports/vehicle-sw-dem21/run.json \\
        --gate-json reports/vehicle-sw-dem21/gate.json \\
        --txt reports/vehicle-sw-dem21/gate-run.txt
    python3 experiments/vehicle_sw/dem_permanent_dtc/gate_dem21.py \\
        --from-json reports/vehicle-sw-dem21/run.json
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

from experiments.vehicle_sw.dem_permanent_dtc import dem_sim as M
from experiments.vehicle_sw.dem_permanent_dtc.dem_model import (
    AGING_THRESHOLD,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    DTC_ORDER,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_REASONS,
    FAULT_SWITCHES,
    NVM_WRITE_BUDGET,
    PERM_SLOTS,
    WARMUP_MIN_DISTANCE_M,
    WARMUP_MIN_RISE_C,
    WARMUP_MIN_RUNTIME_MS,
    fault_code_hex,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-dem21" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-dem21" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-dem21" / "gate-run.txt"

WILSON_INPUTS: dict[str, tuple[int, int]] = {
    "zero_n600": (0, 600),
    "zero_n200": (0, 200),
    "full_n200": (200, 200),
    "n180_n200": (180, 200),
    "zero_n2800": (0, 2800),
    "full_target": (2600, 2600),
    "zero_n2600": (0, 2600),
}

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #21: DEM 영구 DTC·에이징 백업·리셋 내구성',
    'experiment': 'vehicle_sw/dem_permanent_dtc',
    'schema_version': 1,
    'base_seed': 20261244,
    'scenario_order': [
        'clear_removes_permanent_dtc',
        'warmup_insufficient_clears_permanent',
        'warmup_counter_double_increment',
        'nvm_commit_lost_on_reset',
        'backup_crc_recovery_failed',
        'aging_backup_stale_restored',
        'confirmed_permanent_promotion_missing',
        'pending_early_aging',
        'snapshot_status_bit_mismatch',
        'aging_not_reset_on_recurrence',
        'permanent_slot_eviction',
        'permanent_lost_after_reset',
        'permanent_read_list_missing',
        'nvm_write_wear_unobservable',
    ],
    'scenario_meta': {
        'clear_removes_permanent_dtc': {
            'family': 'clear',
            'switch': 'clear_clears_permanent',
            'fault_start_ms': 3760,
            'fault_end_ms': 3850,
            'expected_reasons': ['clear_removes_permanent_dtc'],
            'expected_domains': ['CLEAR'],
            'limitation': False,
        },
        'warmup_insufficient_clears_permanent': {
            'family': 'warmup',
            'switch': 'warmup_ignores_qualification',
            'fault_start_ms': 5280,
            'fault_end_ms': 6170,
            'expected_reasons': ['warmup_insufficient_clears_permanent'],
            'expected_domains': ['CYCLE'],
            'limitation': False,
        },
        'warmup_counter_double_increment': {
            'family': 'warmup',
            'switch': 'warm_double_increment',
            'fault_start_ms': 18400,
            'fault_end_ms': 18890,
            'expected_reasons': ['warmup_counter_double_increment'],
            'expected_domains': ['CYCLE'],
            'limitation': False,
        },
        'nvm_commit_lost_on_reset': {
            'family': 'nvm',
            'switch': 'deferred_commit_no_nvm',
            'fault_start_ms': 7440,
            'fault_end_ms': 7690,
            'expected_reasons': ['nvm_commit_lost_on_reset'],
            'expected_domains': ['NVM'],
            'limitation': False,
        },
        'backup_crc_recovery_failed': {
            'family': 'nvm',
            'switch': 'boot_ignores_crc',
            'fault_start_ms': 8880,
            'fault_end_ms': 8970,
            'expected_reasons': ['backup_crc_recovery_failed'],
            'expected_domains': ['NVM'],
            'limitation': False,
        },
        'aging_backup_stale_restored': {
            'family': 'nvm',
            'switch': 'boot_picks_oldest_bank',
            'fault_start_ms': 9760,
            'fault_end_ms': 9850,
            'expected_reasons': ['aging_backup_stale_restored'],
            'expected_domains': ['NVM'],
            'limitation': False,
        },
        'confirmed_permanent_promotion_missing': {
            'family': 'promotion',
            'switch': 'promotion_skipped',
            'fault_start_ms': 11360,
            'fault_end_ms': 11450,
            'expected_reasons': ['confirmed_permanent_promotion_missing'],
            'expected_domains': ['PROMOTION'],
            'limitation': False,
        },
        'pending_early_aging': {
            'family': 'aging',
            'switch': 'pending_aging',
            'fault_start_ms': 12560,
            'fault_end_ms': 13450,
            'expected_reasons': ['pending_early_aging'],
            'expected_domains': ['AGING'],
            'limitation': False,
        },
        'snapshot_status_bit_mismatch': {
            'family': 'record',
            'switch': 'ext_status_drops_permanent',
            'fault_start_ms': 14080,
            'fault_end_ms': 14250,
            'expected_reasons': ['snapshot_status_bit_mismatch'],
            'expected_domains': ['RECORD'],
            'limitation': False,
        },
        'aging_not_reset_on_recurrence': {
            'family': 'aging',
            'switch': 'fail_keeps_aging',
            'fault_start_ms': 14720,
            'fault_end_ms': 14810,
            'expected_reasons': ['aging_not_reset_on_recurrence'],
            'expected_domains': ['AGING'],
            'limitation': False,
        },
        'permanent_slot_eviction': {
            'family': 'slot',
            'switch': 'slot_evict_oldest',
            'fault_start_ms': 15840,
            'fault_end_ms': 15930,
            'expected_reasons': ['permanent_slot_eviction'],
            'expected_domains': ['SLOT'],
            'limitation': False,
        },
        'permanent_lost_after_reset': {
            'family': 'nvm',
            'switch': 'reset_drops_permanent',
            'fault_start_ms': 17520,
            'fault_end_ms': 17930,
            'expected_reasons': ['permanent_lost_after_reset'],
            'expected_domains': ['NVM'],
            'limitation': False,
        },
        'permanent_read_list_missing': {
            'family': 'read',
            'switch': 'perm_list_omits_first',
            'fault_start_ms': 16560,
            'fault_end_ms': 16650,
            'expected_reasons': ['permanent_read_list_missing'],
            'expected_domains': ['READ'],
            'limitation': False,
        },
        'nvm_write_wear_unobservable': {
            'family': 'nvm',
            'switch': 'nvm_wear_x4',
            'fault_start_ms': 0,
            'fault_end_ms': 19441,
            'expected_reasons': [],
            'expected_domains': [],
            'limitation': True,
        },
    },
}
THRESHOLD_CONTRACT: dict[str, Any] = {
    'trials_per_scenario': 200,
    'normal_trials_per_family': 200,
    'aging_threshold': 3,
    'perm_slots': 3,
    'warmup_min_rise_c': 22,
    'warmup_min_runtime_ms': 1800,
    'warmup_min_distance_m': 800,
    'nvm_write_budget': 160,
    'nvm_wear_multiplier': 4,
    'anomaly_latch_ms': 300,
    'req_gap_ms': 80,
    'expected_scenarios': 13,
    'limitation_scenarios': 1,
    'probe_vector_count': 41,
    'scenario_count': 14,
}
POLICY_CONTRACT: dict[str, Any] = {
    'services': [16, 17, 20, 25, 34, 62],
    'service_names': {
        '16': '0x10',
        '17': '0x11',
        '20': '0x14',
        '25': '0x19',
        '34': '0x22',
        '62': '0x3E',
    },
    'read_subfunctions': [1, 2, 4, 6, 9, 10, 21],
    'read_subfunction_names': {
        '1': '0x01',
        '2': '0x02',
        '4': '0x04',
        '6': '0x06',
        '9': '0x09',
        '10': '0x0A',
        '21': '0x15',
    },
    'sessions': [1, 3],
    'dtcs': [
        {
            'dtc': '010100',
            'name': 'P0101',
            'bytes': '010100',
            'severity': '20',
            'functional_unit': '1A',
        },
        {
            'dtc': '030000',
            'name': 'P0300',
            'bytes': '030000',
            'severity': '40',
            'functional_unit': '1B',
        },
        {
            'dtc': '042000',
            'name': 'P0420',
            'bytes': '042000',
            'severity': '20',
            'functional_unit': '21',
        },
        {
            'dtc': '056200',
            'name': 'P0562',
            'bytes': '056200',
            'severity': '20',
            'functional_unit': '28',
        },
        {
            'dtc': '017100',
            'name': 'P0171',
            'bytes': '017100',
            'severity': '20',
            'functional_unit': '1A',
        },
    ],
    'status_bits': {
        'TF': '01',
        'TFTOC': '02',
        'PD': '04',
        'CD': '08',
        'TNCSLC': '10',
        'TFSLC': '20',
        'TNCTOC': '40',
        'PERM': '80',
    },
    'status_initial': '50',
    'availability_mask': 'FF',
    'aging_threshold': 3,
    'perm_slots': 3,
    'warmup_min_rise_c': 22,
    'warmup_min_runtime_ms': 1800,
    'warmup_min_distance_m': 800,
    'nvm_write_budget': 160,
    'nvm_wear_multiplier': 4,
    'req_gap_ms': 80,
    'anomaly_latch_ms': 300,
    'note': '합성 값 — ISO·SAE 규격 인증 아님',
}
RESULTS_CONTRACT: dict[str, str] = {
    'snapshot_p0101': '5709F63923',
    'initial_status': '50',
    'wilson_zero_n600': '0.6362',
}
SEED_CONTRACT: dict[str, str] = {
    'base_seed': '20261244',
    'seed_for_0': 'AD195A348D30BF8B',
    'seed_for_1': 'D0E5E6FA49AF09E2',
    'crc16_empty': 'FFFF',
    'crc16_p0101_0000': 'CDE9',
    'crc16_p0101_0101': 'EEF9',
    'crc16_p0101_025A': '5034',
    'snap_p0101': '5709F63923',
    'snap_p0300': '5D0B2C382B',
    'snap_p0420': '56099D3729',
    'snap_p0562': '5D0B752E2A',
    'snap_p0171': '5B09D12F21',
}
PHASES_CONTRACT: dict[str, Any] = {
    'order': [
        'nominal_promotion',
        'clear_boundary',
        'warmup_qualification',
        'reset_commit_durability',
        'backup_crc_recovery',
        'stale_backup',
        'promotion_missing',
        'pending_early_aging',
        'snapshot_status_mismatch',
        'recurrence',
        'slot_eviction',
        'read_list_missing',
        'reset_durability',
        'warm_counter_double',
    ],
    'spans': {
        'nominal_promotion': [0, 3200],
        'clear_boundary': [3200, 4640],
        'warmup_qualification': [4640, 6800],
        'reset_commit_durability': [6800, 8320],
        'backup_crc_recovery': [8320, 9600],
        'stale_backup': [9600, 10400],
        'promotion_missing': [10400, 12160],
        'pending_early_aging': [12160, 14000],
        'snapshot_status_mismatch': [14000, 14560],
        'recurrence': [14560, 15520],
        'slot_eviction': [15520, 16560],
        'read_list_missing': [16560, 16960],
        'reset_durability': [16960, 18320],
        'warm_counter_double': [18320, 19440],
    },
    'marks': {
        'clear_req': 3840,
        'warmup_ng_first': 5360,
        'warmup_ng_last': 6160,
        'commit_warm': 7520,
        'commit_reset': 7680,
        'crc_reset': 8960,
        'stale_reset': 9840,
        'promote_off': 11440,
        'pending_warm_first': 12640,
        'pending_warm_last': 13440,
        'ext_read_first': 14160,
        'ext_read_last': 14240,
        'recur_fail': 14800,
        'slot_promote_off': 15920,
        'perm_list_read': 16640,
        'reset_promote_off': 17600,
        'reset_reset': 17920,
        'double_warm_first': 18480,
        'double_warm_last': 18880,
    },
    'end_ms': 19440,
    'step_count': 243,
    'windows': {
        'clear_removes_permanent_dtc': [3760, 3850],
        'warmup_insufficient_clears_permanent': [5280, 6170],
        'warmup_counter_double_increment': [18400, 18890],
        'nvm_commit_lost_on_reset': [7440, 7690],
        'backup_crc_recovery_failed': [8880, 8970],
        'aging_backup_stale_restored': [9760, 9850],
        'confirmed_permanent_promotion_missing': [11360, 11450],
        'pending_early_aging': [12560, 13450],
        'snapshot_status_bit_mismatch': [14080, 14250],
        'aging_not_reset_on_recurrence': [14720, 14810],
        'permanent_slot_eviction': [15840, 15930],
        'permanent_lost_after_reset': [17520, 17930],
        'permanent_read_list_missing': [16560, 16650],
        'nvm_write_wear_unobservable': [0, 19441],
    },
}
PROBE_CONTRACT: list[dict[str, str]] = [
    {
        'name': 'init_read_supported',
        'req': '190A',
        'resp': '590AFF0101005003000050042000500562005001710050',
    },
    {'name': 'init_read_permanent', 'req': '1915', 'resp': '5915FF'},
    {'name': 'init_read_count_cd', 'req': '190108', 'resp': '5901FF0000'},
    {'name': 'init_read_count_pd', 'req': '190104', 'resp': '5901FF0000'},
    {'name': 'init_read_mask_pd', 'req': '190204', 'resp': '5902FF'},
    {
        'name': 'init_read_severity_p0101',
        'req': '1909010100',
        'resp': '5909201A01010050',
    },
    {
        'name': 'init_read_ext_p0101',
        'req': '190601010001',
        'resp': '5906010100500100000000',
    },
    {'name': 'init_read_snapshot_p0101', 'req': '190401010001', 'resp': '7F1931'},
    {'name': 'init_read_did', 'req': '22F1F2', 'resp': '62F1F200030000'},
    {'name': 'init_tester_present', 'req': '3E00', 'resp': '7E00'},
    {'name': 'init_session_extended', 'req': '1003', 'resp': '5003'},
    {'name': 'nrc_bad_subfunction', 'req': '1907', 'resp': '7F1912'},
    {'name': 'nrc_short_ext', 'req': '1906010100', 'resp': '7F1913'},
    {'name': 'nrc_unknown_dtc', 'req': '1909090909', 'resp': '7F1931'},
    {'name': 'nrc_unknown_did', 'req': '22F190', 'resp': '7F2231'},
    {'name': 'nrc_unknown_service', 'req': '2EF19000', 'resp': '7F2E11'},
    {'name': 'nrc_bad_clear_group', 'req': '14000000', 'resp': '7F1431'},
    {'name': 'nrc_bad_reset_sub', 'req': '1102', 'resp': '7F1112'},
    {'name': 'nrc_bad_record_number', 'req': '190601010002', 'resp': '7F1931'},
    {'name': 'nrc_bad_session_sub', 'req': '1002', 'resp': '7F1012'},
    {'name': 'nrc_bad_tester_sub', 'req': '3E01', 'resp': '7F3E12'},
    {'name': 'nrc_short_clear', 'req': '14FFFF', 'resp': '7F1413'},
    {
        'name': 'lc_fail_pending',
        'req': '190A',
        'resp': '590AFF0101002703000050042000500562005001710050',
    },
    {'name': 'lc_fail_ext', 'req': '190601010001', 'resp': '5906010100270101000001'},
    {
        'name': 'lc_fail_snapshot',
        'req': '190401010001',
        'resp': '590401010027015709F63923',
    },
    {
        'name': 'lc_next_cycle_start',
        'req': '190A',
        'resp': '590AFF0101006403000050042000500562005001710050',
    },
    {
        'name': 'lc_confirmed',
        'req': '190A',
        'resp': '590AFF0101002F03000050042000500562005001710050',
    },
    {'name': 'lc_promoted_permanent', 'req': '1915', 'resp': '5915FF010100AF'},
    {'name': 'lc_promoted_did', 'req': '22F1F2', 'resp': '62F1F201020200'},
    {'name': 'lc_cycle_start_permanent', 'req': '1915', 'resp': '5915FF010100EC'},
    {
        'name': 'lc_cycle_start_severity',
        'req': '1909010100',
        'resp': '5909201A010100EC',
    },
    {'name': 'lc_clear', 'req': '14FFFFFF', 'resp': '54'},
    {'name': 'lc_after_clear_permanent', 'req': '1915', 'resp': '5915FF01010080'},
    {
        'name': 'lc_after_clear_supported',
        'req': '190A',
        'resp': '590AFF0101008003000050042000500562005001710050',
    },
    {'name': 'lc_after_clear_snapshot', 'req': '190401010001', 'resp': '7F1931'},
    {
        'name': 'lc_after_clear_ext',
        'req': '190601010001',
        'resp': '5906010100800100000002',
    },
    {'name': 'lc_warm1_ext', 'req': '190601010001', 'resp': '5906010100800100010103'},
    {
        'name': 'lc_unqualified_ext',
        'req': '190601010001',
        'resp': '5906010100800100010103',
    },
    {'name': 'lc_warm2_ext', 'req': '190601010001', 'resp': '5906010100800100020204'},
    {'name': 'lc_healed_permanent', 'req': '1915', 'resp': '5915FF'},
    {
        'name': 'lc_healed_supported',
        'req': '190A',
        'resp': '590AFF0101005003000050042000500562005001710050',
    },
]
REASONS_CONTRACT: dict[str, list[str]] = {
    'clear_removes_permanent_dtc': ['EB11', 'CLEAR'],
    'warmup_insufficient_clears_permanent': ['EB12', 'CYCLE'],
    'warmup_counter_double_increment': ['EB13', 'CYCLE'],
    'nvm_commit_lost_on_reset': ['EB14', 'NVM'],
    'backup_crc_recovery_failed': ['EB15', 'NVM'],
    'aging_backup_stale_restored': ['EB16', 'NVM'],
    'confirmed_permanent_promotion_missing': ['EB17', 'PROMOTION'],
    'pending_early_aging': ['EB18', 'AGING'],
    'snapshot_status_bit_mismatch': ['EB19', 'RECORD'],
    'aging_not_reset_on_recurrence': ['EB1A', 'AGING'],
    'permanent_slot_eviction': ['EB1B', 'SLOT'],
    'permanent_lost_after_reset': ['EB1C', 'NVM'],
    'permanent_read_list_missing': ['EB1D', 'READ'],
    'unclassified_mismatch': ['EBFF', 'UNCLASSIFIED'],
}
REASONS_BY_DOMAIN_CONTRACT: dict[str, list[str]] = {
    'PROMOTION': ['confirmed_permanent_promotion_missing'],
    'CLEAR': ['clear_removes_permanent_dtc'],
    'AGING': ['pending_early_aging', 'aging_not_reset_on_recurrence'],
    'CYCLE': [
        'warmup_insufficient_clears_permanent',
        'warmup_counter_double_increment',
    ],
    'NVM': [
        'nvm_commit_lost_on_reset',
        'backup_crc_recovery_failed',
        'aging_backup_stale_restored',
        'permanent_lost_after_reset',
    ],
    'RECORD': ['snapshot_status_bit_mismatch'],
    'SLOT': ['permanent_slot_eviction'],
    'READ': ['permanent_read_list_missing'],
}
WILSON_CONTRACT: dict[str, list[float]] = {
    'zero_n600': [0.0, 0.6362],
    'zero_n200': [0.0, 1.8845],
    'full_n200': [98.1155, 100.0],
    'n180_n200': [85.0594, 93.433],
    'zero_n2800': [0.0, 0.137],
    'full_target': [99.8525, 100.0],
    'zero_n2600': [0.0, 0.1475],
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'exchanges_total': 25000,
    'read_requests_total': 22400,
    'positive_responses_total': 24600,
    'negative_responses_total': 400,
    'heals_total': 800,
    'promotions_total': 2000,
    'deferred_promotions_total': 1000,
    'resets_total': 1800,
    'clears_total': 800,
    'commits_total': 36600,
    'wear_total': 36600,
    'event_count_total': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_lower_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
}
NORMAL_NRC_CONTRACT: dict[str, int] = {'49': 400}
NORMAL_READ_CONTRACT: dict[str, int] = {
    'read_ext': 10800,
    'read_mask': 400,
    'read_permanent': 6000,
    'read_severity': 1400,
    'read_snapshot': 1000,
    'read_supported': 2800,
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_full_lifecycle': {
        'family': 'normal_full_lifecycle',
        'label': '전체 수명주기(14구간)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 15000,
        'read_requests_total': 13600,
        'positive_responses_total': 14800,
        'negative_responses_total': 200,
        'heals_total': 600,
        'promotions_total': 1200,
        'deferred_promotions_total': 1000,
        'resets_total': 1000,
        'clears_total': 400,
        'commits_total': 22400,
        'wear_total': 22400,
        'event_count_total': 0,
        'phases': [
            'nominal_promotion',
            'clear_boundary',
            'warmup_qualification',
            'reset_commit_durability',
            'backup_crc_recovery',
            'stale_backup',
            'promotion_missing',
            'pending_early_aging',
            'snapshot_status_mismatch',
            'recurrence',
            'slot_eviction',
            'read_list_missing',
            'reset_durability',
            'warm_counter_double',
        ],
    },
    'normal_clear_reset_boundary': {
        'family': 'normal_clear_reset_boundary',
        'label': '승격·소거·리셋 경계(2구간)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 5200,
        'read_requests_total': 4600,
        'positive_responses_total': 5000,
        'negative_responses_total': 200,
        'heals_total': 200,
        'promotions_total': 400,
        'deferred_promotions_total': 0,
        'resets_total': 200,
        'clears_total': 400,
        'commits_total': 7800,
        'wear_total': 7800,
        'event_count_total': 0,
        'phases': ['nominal_promotion', 'clear_boundary'],
    },
    'normal_warmup_backup_aging': {
        'family': 'normal_warmup_backup_aging',
        'label': '워밍업·백업·에이징(6구간)',
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 4800,
        'read_requests_total': 4200,
        'positive_responses_total': 4800,
        'negative_responses_total': 0,
        'heals_total': 0,
        'promotions_total': 400,
        'deferred_promotions_total': 0,
        'resets_total': 600,
        'clears_total': 0,
        'commits_total': 6400,
        'wear_total': 6400,
        'event_count_total': 0,
        'phases': [
            'warmup_qualification',
            'reset_commit_durability',
            'backup_crc_recovery',
            'stale_backup',
            'recurrence',
            'warm_counter_double',
        ],
    },
}
SCENARIO_ORDER_CONTRACT: list[str] = [
    'clear_removes_permanent_dtc',
    'warmup_insufficient_clears_permanent',
    'warmup_counter_double_increment',
    'nvm_commit_lost_on_reset',
    'backup_crc_recovery_failed',
    'aging_backup_stale_restored',
    'confirmed_permanent_promotion_missing',
    'pending_early_aging',
    'snapshot_status_bit_mismatch',
    'aging_not_reset_on_recurrence',
    'permanent_slot_eviction',
    'permanent_lost_after_reset',
    'permanent_read_list_missing',
    'nvm_write_wear_unobservable',
]
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'clear_removes_permanent_dtc': {
        'label': '0x14 소거가 영구 DTC 삭제',
        'family': 'clear',
        'switch': 'clear_clears_permanent',
        'limitation': False,
        'expected_reasons': ['clear_removes_permanent_dtc'],
        'expected_domains': ['CLEAR'],
        'fault_start_ms': 3760,
        'fault_end_ms': 3850,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CLEAR'],
        'extra_reasons': [],
        'reason_hist': {'clear_removes_permanent_dtc': 5},
        'event_count': 5,
        'fault_counts_total': 1000,
        'first_detection_time_ms': 3840,
        'last_event_time_ms': 4160,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 4460.0, 'median': 4460.0, 'max': 4460.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22600,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '69df55fc9e2faa55',
    },
    'warmup_insufficient_clears_permanent': {
        'label': '워밍업 조건 미달 사이클을 에이징으로 계산',
        'family': 'warmup',
        'switch': 'warmup_ignores_qualification',
        'limitation': False,
        'expected_reasons': ['warmup_insufficient_clears_permanent'],
        'expected_domains': ['CYCLE'],
        'fault_start_ms': 5280,
        'fault_end_ms': 6170,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CYCLE'],
        'extra_reasons': [],
        'reason_hist': {'warmup_insufficient_clears_permanent': 13},
        'event_count': 13,
        'fault_counts_total': 2600,
        'first_detection_time_ms': 5360,
        'last_event_time_ms': 6320,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 6620.0, 'median': 6620.0, 'max': 6620.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 23600,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': 'e94b93a7096849c0',
    },
    'warmup_counter_double_increment': {
        'label': '한 워밍업 사이클에 에이징 2회 증가',
        'family': 'warmup',
        'switch': 'warm_double_increment',
        'limitation': False,
        'expected_reasons': ['warmup_counter_double_increment'],
        'expected_domains': ['CYCLE'],
        'fault_start_ms': 18400,
        'fault_end_ms': 18890,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CYCLE'],
        'extra_reasons': [],
        'reason_hist': {'warmup_counter_double_increment': 9},
        'event_count': 9,
        'fault_counts_total': 1800,
        'first_detection_time_ms': 18480,
        'last_event_time_ms': 19120,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 19420.0, 'median': 19420.0, 'max': 19420.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '622efcf080c09404',
    },
    'nvm_commit_lost_on_reset': {
        'label': 'NVM 커밋 전 리셋으로 에이징 유실',
        'family': 'nvm',
        'switch': 'deferred_commit_no_nvm',
        'limitation': False,
        'expected_reasons': ['nvm_commit_lost_on_reset'],
        'expected_domains': ['NVM'],
        'fault_start_ms': 7440,
        'fault_end_ms': 7690,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NVM'],
        'extra_reasons': [],
        'reason_hist': {'nvm_commit_lost_on_reset': 2},
        'event_count': 2,
        'fault_counts_total': 400,
        'first_detection_time_ms': 7600,
        'last_event_time_ms': 7680,
        'detection_latency_ms': {'min': 160.0, 'median': 160.0, 'max': 160.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 7980.0, 'median': 7980.0, 'max': 7980.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22000,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '5725c2c5f3fdf29e',
    },
    'backup_crc_recovery_failed': {
        'label': 'CRC 손상 뱅크를 걸러내지 못함',
        'family': 'nvm',
        'switch': 'boot_ignores_crc',
        'limitation': False,
        'expected_reasons': ['backup_crc_recovery_failed'],
        'expected_domains': ['NVM'],
        'fault_start_ms': 8880,
        'fault_end_ms': 8970,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NVM'],
        'extra_reasons': [],
        'reason_hist': {'backup_crc_recovery_failed': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 8960,
        'last_event_time_ms': 8960,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 9260.0, 'median': 9260.0, 'max': 9260.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': 'b547fd9401932b74',
    },
    'aging_backup_stale_restored': {
        'label': '부팅 때 가장 오래된 뱅크 선택',
        'family': 'nvm',
        'switch': 'boot_picks_oldest_bank',
        'limitation': False,
        'expected_reasons': ['aging_backup_stale_restored'],
        'expected_domains': ['NVM'],
        'fault_start_ms': 9760,
        'fault_end_ms': 9850,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NVM'],
        'extra_reasons': [],
        'reason_hist': {'aging_backup_stale_restored': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 9840,
        'last_event_time_ms': 9840,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 10140.0, 'median': 10140.0, 'max': 10140.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '8a010244f0186c1b',
    },
    'confirmed_permanent_promotion_missing': {
        'label': '확정 DTC 의 영구 승격 누락',
        'family': 'promotion',
        'switch': 'promotion_skipped',
        'limitation': False,
        'expected_reasons': ['confirmed_permanent_promotion_missing'],
        'expected_domains': ['PROMOTION'],
        'fault_start_ms': 11360,
        'fault_end_ms': 11450,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['PROMOTION'],
        'extra_reasons': [],
        'reason_hist': {'confirmed_permanent_promotion_missing': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 11440,
        'last_event_time_ms': 11440,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 11740.0, 'median': 11740.0, 'max': 11740.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22200,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '50505859d570f437',
    },
    'pending_early_aging': {
        'label': '보류 DTC 의 조기 에이징 시작',
        'family': 'aging',
        'switch': 'pending_aging',
        'limitation': False,
        'expected_reasons': ['pending_early_aging'],
        'expected_domains': ['AGING'],
        'fault_start_ms': 12560,
        'fault_end_ms': 13450,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AGING'],
        'extra_reasons': [],
        'reason_hist': {'pending_early_aging': 14},
        'event_count': 14,
        'fault_counts_total': 2800,
        'first_detection_time_ms': 12640,
        'last_event_time_ms': 13680,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 13980.0, 'median': 13980.0, 'max': 13980.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 23400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': 'cbdb6d05b56b8760',
    },
    'snapshot_status_bit_mismatch': {
        'label': '스냅샷·확장 데이터 상태 바이트에서 영구 비트 누락',
        'family': 'record',
        'switch': 'ext_status_drops_permanent',
        'limitation': False,
        'expected_reasons': ['snapshot_status_bit_mismatch'],
        'expected_domains': ['RECORD'],
        'fault_start_ms': 14080,
        'fault_end_ms': 14250,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RECORD'],
        'extra_reasons': [],
        'reason_hist': {'snapshot_status_bit_mismatch': 2},
        'event_count': 2,
        'fault_counts_total': 400,
        'first_detection_time_ms': 14160,
        'last_event_time_ms': 14240,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 14540.0, 'median': 14540.0, 'max': 14540.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '5101364d7da4f28f',
    },
    'aging_not_reset_on_recurrence': {
        'label': '재발 때 에이징 카운터 미초기화',
        'family': 'aging',
        'switch': 'fail_keeps_aging',
        'limitation': False,
        'expected_reasons': ['aging_not_reset_on_recurrence'],
        'expected_domains': ['AGING'],
        'fault_start_ms': 14720,
        'fault_end_ms': 14810,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AGING'],
        'extra_reasons': [],
        'reason_hist': {'aging_not_reset_on_recurrence': 4},
        'event_count': 4,
        'fault_counts_total': 800,
        'first_detection_time_ms': 14800,
        'last_event_time_ms': 15040,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 15340.0, 'median': 15340.0, 'max': 15340.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22200,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': 'a1345c1653ee4251',
    },
    'permanent_slot_eviction': {
        'label': '영구 슬롯 포화 시 가장 오래된 DTC 퇴거',
        'family': 'slot',
        'switch': 'slot_evict_oldest',
        'limitation': False,
        'expected_reasons': ['permanent_slot_eviction'],
        'expected_domains': ['SLOT'],
        'fault_start_ms': 15840,
        'fault_end_ms': 15930,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SLOT'],
        'extra_reasons': [],
        'reason_hist': {'permanent_slot_eviction': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 15920,
        'last_event_time_ms': 15920,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 16220.0, 'median': 16220.0, 'max': 16220.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22800,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 200,
        'state_converged_end': True,
        'state_digest_end': '95c69102dc98f487',
    },
    'permanent_lost_after_reset': {
        'label': '영구 비트를 NVM 에 커밋하지 않음',
        'family': 'nvm',
        'switch': 'reset_drops_permanent',
        'limitation': False,
        'expected_reasons': ['permanent_lost_after_reset'],
        'expected_domains': ['NVM'],
        'fault_start_ms': 17520,
        'fault_end_ms': 17930,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['NVM'],
        'extra_reasons': [],
        'reason_hist': {'permanent_lost_after_reset': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 17920,
        'last_event_time_ms': 17920,
        'detection_latency_ms': {'min': 400.0, 'median': 400.0, 'max': 400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 18220.0, 'median': 18220.0, 'max': 18220.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22200,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': 'b3ab6d7ae020a1b5',
    },
    'permanent_read_list_missing': {
        'label': '0x19 0x15 영구 목록에서 첫 항목 누락',
        'family': 'read',
        'switch': 'perm_list_omits_first',
        'limitation': False,
        'expected_reasons': ['permanent_read_list_missing'],
        'expected_domains': ['READ'],
        'fault_start_ms': 16560,
        'fault_end_ms': 16650,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['READ'],
        'extra_reasons': [],
        'reason_hist': {'permanent_read_list_missing': 1},
        'event_count': 1,
        'fault_counts_total': 200,
        'first_detection_time_ms': 16640,
        'last_event_time_ms': 16640,
        'detection_latency_ms': {'min': 80.0, 'median': 80.0, 'max': 80.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_ms': {'min': 16940.0, 'median': 16940.0, 'max': 16940.0},
        'blast_radius': 1,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 22400,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 0,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '16e4bc12b34d095a',
    },
    'nvm_write_wear_unobservable': {
        'label': 'NVM 쓰기 마모 4배(관측 불가 한계)',
        'family': 'nvm',
        'switch': 'nvm_wear_x4',
        'limitation': True,
        'expected_reasons': [],
        'expected_domains': [],
        'fault_start_ms': 0,
        'fault_end_ms': 19441,
        'trials': 200,
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': [],
        'extra_reasons': [],
        'reason_hist': {},
        'event_count': 0,
        'fault_counts_total': 0,
        'first_detection_time_ms': None,
        'last_event_time_ms': None,
        'detection_latency_ms': None,
        'recovery_latency_ms': None,
        'recovery_time_ms': None,
        'blast_radius': 0,
        'exchanges': 15000,
        'read_requests': 13600,
        'read_hist': {
            'read_ext': 31,
            'read_mask': 1,
            'read_permanent': 20,
            'read_severity': 4,
            'read_snapshot': 3,
            'read_supported': 9,
        },
        'positive_responses': 14800,
        'negative_responses': 200,
        'nrc_hist': {'49': 1},
        'checkpoints': 243,
        'heals_ref': 600,
        'promotions_ref': 1200,
        'commits_ref': 22400,
        'wear_ref': 22400,
        'wear_flt': 89600,
        'wear_over_budget_ref': 0,
        'wear_over_budget_flt': 200,
        'evictions_flt': 0,
        'state_converged_end': True,
        'state_digest_end': '1b33cced85679f7f',
    },
}
TOTALS_CONTRACT: dict[str, Any] = {
    'target_scenarios': 13,
    'limitation_scenarios': 1,
    'target_trials': 2600,
    'detected': 2600,
    'isolated': 2800,
    'recovered': 2800,
    'limitation_trials': 200,
    'limitation_detected': 0,
    'control_trials': 2800,
    'control_false_alarms': 0,
    'exchanges': 210000,
    'read_requests': 190400,
    'positive_responses': 207200,
    'negative_responses': 2800,
    'fault_events': 11000,
    'heals': 8400,
    'promotions': 16800,
    'wear_ref': 313600,
    'wear_flt': 382600,
    'wear_over_budget_flt': 200,
    'detection_rate_pct': 100.0,
    'wilson95_lower_pct': 99.8525,
    'wilson95_upper_pct': 100.0,
    'limitation_wilson95_upper_pct': 1.8845,
    'control_wilson95_upper_pct': 0.137,
    'normal_trials': 600,
    'normal_false_alarms': 0,
    'normal_wilson95_upper_pct': 0.6362,
}
TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'clear_removes_permanent_dtc',
    'seed': 12473099824732880779,
    'first_phase': 'nominal_promotion',
    'first_req': (
        'read_supported 190A -> 590AFF0101005003000050042000500562005001710050 [POS]'
    ),
    'first_fault': 'clear_removes_permanent_dtc',
    'event_count': 94,
    'kinds': {'fault': 5, 'phase': 14, 'req': 75},
    'fault_events': 5,
    'first_event_time_ms': 3840,
    'recovery_time_ms': 4460,
    'recovery_latency_ms': 300,
    'state_digest_end': '69df55fc9e2faa55',
}
REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'clear_removes_permanent_dtc',
    'seed': 12473099824732880779,
    'digest_a': '69df55fc9e2faa55',
    'digest_b': '69df55fc9e2faa55',
    'match': True,
}
TRACE_EVENT_COUNT: int = 94
TRACE_SEED: int = 12473099824732880779
SCENARIO_DIGESTS: dict[str, str] = {
    'clear_removes_permanent_dtc': '69df55fc9e2faa55',
    'warmup_insufficient_clears_permanent': 'e94b93a7096849c0',
    'warmup_counter_double_increment': '622efcf080c09404',
    'nvm_commit_lost_on_reset': '5725c2c5f3fdf29e',
    'backup_crc_recovery_failed': 'b547fd9401932b74',
    'aging_backup_stale_restored': '8a010244f0186c1b',
    'confirmed_permanent_promotion_missing': '50505859d570f437',
    'pending_early_aging': 'cbdb6d05b56b8760',
    'snapshot_status_bit_mismatch': '5101364d7da4f28f',
    'aging_not_reset_on_recurrence': 'a1345c1653ee4251',
    'permanent_slot_eviction': '95c69102dc98f487',
    'permanent_lost_after_reset': 'b3ab6d7ae020a1b5',
    'permanent_read_list_missing': '16e4bc12b34d095a',
    'nvm_write_wear_unobservable': '1b33cced85679f7f',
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
        "서비스 6종", 6, len(policy["services"]),
    )
    _add(
        checks, group, "model.policy.read_subfunction_count",
        "0x19 서브펑션 7종", 7, len(policy["read_subfunctions"]),
    )
    _add(
        checks, group, "model.policy.dtc_count",
        "지원 DTC 5종", 5, len(policy["dtcs"]),
    )
    _add(
        checks, group, "model.policy.dtc_names",
        "DTC 순서 [P0101, P0300, P0420, P0562, P0171]",
        ["P0101", "P0300", "P0420", "P0562", "P0171"],
        [d["name"] for d in policy["dtcs"]],
    )
    _add(
        checks, group, "model.policy.dtc_ids",
        "DTC 코드 순서 0x010100…0x017100",
        [f"{d:06X}" for d in DTC_ORDER],
        [d["dtc"] for d in policy["dtcs"]],
    )
    _add(
        checks, group, "model.policy.aging_threshold",
        f"에이징 임계 {AGING_THRESHOLD}",
        AGING_THRESHOLD, policy["aging_threshold"],
    )
    _add(
        checks, group, "model.policy.perm_slots",
        f"영구 슬롯 {PERM_SLOTS}", PERM_SLOTS, policy["perm_slots"],
    )
    _add(
        checks, group, "model.policy.warmup_rise",
        f"워밍업 최소 상승 {WARMUP_MIN_RISE_C} °C",
        WARMUP_MIN_RISE_C, policy["warmup_min_rise_c"],
    )
    _add(
        checks, group, "model.policy.warmup_runtime",
        f"워밍업 최소 가동 {WARMUP_MIN_RUNTIME_MS} ms",
        WARMUP_MIN_RUNTIME_MS, policy["warmup_min_runtime_ms"],
    )
    _add(
        checks, group, "model.policy.warmup_distance",
        f"워밍업 최소 주행 {WARMUP_MIN_DISTANCE_M} m",
        WARMUP_MIN_DISTANCE_M, policy["warmup_min_distance_m"],
    )
    _add(
        checks, group, "model.policy.nvm_write_budget",
        f"NVM 쓰기 예산 {NVM_WRITE_BUDGET}",
        NVM_WRITE_BUDGET, policy["nvm_write_budget"],
    )
    _add(
        checks, group, "model.policy.status_bit_count",
        "상태 비트 8종", 8, len(policy["status_bits"]),
    )

    _leaf_checks(
        checks, group, "model.results", RESULTS_CONTRACT, vec["results"]
    )
    _leaf_checks(checks, group, "model.seeds", SEED_CONTRACT, vec["seeds"])
    _leaf_checks(
        checks, group, "model.phases", PHASES_CONTRACT, vec["phases"]
    )
    _add(
        checks, group, "model.phases.step_count",
        "스케줄 스텝 수 = 243", 243, vec["phases"]["step_count"],
    )
    _add(
        checks, group, "model.phases.order_count",
        "구간 14개", 14, len(vec["phases"]["order"]),
    )

    probes = vec["probe_vectors"]
    _add(
        checks, group, "model.probes.count",
        "표식 프로브 행 수", len(PROBE_CONTRACT), len(probes),
    )
    _add(
        checks, group, "model.probes.vector_count",
        "표식 프로브 수 = threshold probe_vector_count",
        run["thresholds"]["probe_vector_count"], len(probes),
    )
    for idx, exp in enumerate(PROBE_CONTRACT):
        act = probes[idx] if idx < len(probes) else {}
        _leaf_checks(checks, group, f"model.probes[{idx}]", exp, act)

    reasons = vec["reasons"]
    _add(
        checks, group, "model.reasons.count",
        "사유 키 수(센티널 포함)", len(REASONS_CONTRACT), len(reasons),
    )
    for key, triple in REASONS_CONTRACT.items():
        act = reasons.get(key, {})
        _add(
            checks, group, f"model.reasons.{key}.code",
            f"{key} 합성 결함 코드", triple[0], act.get("code"),
        )
        _add(
            checks, group, f"model.reasons.{key}.domain",
            f"{key} 영향 도메인", triple[1], act.get("domain"),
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
        "합성 결함 코드 14개 서로 다름",
        len(FAULT_CODES),
        len({fault_code_hex(k) for k in FAULT_CODES}),
    )
    _add(
        checks, group, "model.reasons.code_prefix",
        "모든 사유 코드가 EBxx",
        True,
        all(fault_code_hex(k).startswith("EB") for k in FAULT_CODES),
    )
    _add(
        checks, group, "model.reasons.expected_13",
        "도메인 사유 13종", 13, len(FAULT_REASONS),
    )
    _add(
        checks, group, "model.reasons.switch_count",
        "결함 스위치 14종", 14, len(FAULT_SWITCHES),
    )
    used_switches = {s["switch"] for s in run["scenarios"].values()}
    _add(
        checks, group, "model.reasons.switches_used",
        "시나리오가 결함 스위치 14종 전부 사용",
        sorted(FAULT_SWITCHES), sorted(used_switches),
    )

    wilson = vec["wilson"]
    _leaf_checks(checks, group, "model.wilson", WILSON_CONTRACT, wilson)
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
        checks, group, "normal.read_hist_total",
        NORMAL_READ_CONTRACT, normal.get("read_hist_total", {}),
    )
    _add(
        checks, group, "normal.false_alarms_zero",
        "정상 600회 오탐 0", 0, normal["false_alarms"],
    )
    _add(
        checks, group, "normal.trials_600",
        "정상 시행 600", 600, normal["trials"],
    )
    _add(
        checks, group, "normal.families_3",
        "정상 갈래 3개", 3, len(normal["families"]),
    )
    lo, hi = M.wilson_interval_pct(
        normal["false_alarms"], normal["trials"]
    )
    _add(
        checks, group, "normal.wilson_recompute",
        "정상 오탐 Wilson 재계산", [lo, hi],
        [normal["wilson95_lower_pct"], normal["wilson95_upper_pct"]],
    )
    for fam, exp in FAMILY_CONTRACT.items():
        act = normal["families"].get(fam, {})
        _leaf_checks(checks, group, f"normal.families.{fam}", exp, act)


# ── 시나리오 ─────────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    scn = run["scenarios"]
    _add(
        checks, group, "scenario.order",
        "시나리오 14종 순서", list(SCENARIO_ORDER_CONTRACT),
        run["scenario_order"],
    )
    for spec in M.SCENARIOS:
        key = spec.key
        s = scn[key]
        pre = f"scenario.{key}"
        _add(
            checks, group, f"{pre}.trials",
            f"{key} 시행 200", DEFAULT_TRIALS, s["trials"],
        )
        if spec.limitation:
            _add(
                checks, group, f"{pre}.detected_zero",
                f"{key} 한계 탐지 0", 0, s["detected"],
            )
            _add(
                checks, group, f"{pre}.event_count_zero",
                f"{key} 결함 이벤트 0", 0, s["event_count"],
            )
            _add(
                checks, group, f"{pre}.wear_over_budget",
                f"{key} 결함 마모 예산 초과 200회",
                DEFAULT_TRIALS, s["wear_over_budget_flt"],
            )
            _add(
                checks, group, f"{pre}.ref_under_budget",
                f"{key} 기준 마모 예산 이하",
                0, s["wear_over_budget_ref"],
            )
        else:
            _add(
                checks, group, f"{pre}.detected_full",
                f"{key} 탐지 200/200", DEFAULT_TRIALS, s["detected"],
            )
            _add(
                checks, group, f"{pre}.event_positive",
                f"{key} 결함 이벤트 > 0", True, s["event_count"] > 0,
            )
            _add(
                checks, group, f"{pre}.wear_under_budget",
                f"{key} 결함 마모 예산 이하(한계 외)",
                0, s["wear_over_budget_flt"],
            )
            _add(
                checks, group, f"{pre}.reasons_exact",
                f"{key} 사유 = 기대 1종",
                spec.expected_reasons, tuple(s["reason_hist"]),
            )
            _add(
                checks, group, f"{pre}.extra_reasons_none",
                f"{key} 기대 밖 사유 0", [], s["extra_reasons"],
            )
            _add(
                checks, group, f"{pre}.blast_radius_1",
                f"{key} 영향 도메인 1개", 1, s["blast_radius"],
            )
            _add(
                checks, group, f"{pre}.domain_exact",
                f"{key} 도메인 = 기대",
                list(spec.expected_domains), s["affected_domains"],
            )
            _add(
                checks, group, f"{pre}.first_detection_set",
                f"{key} 첫 탐지 시각 존재",
                True, s["first_detection_time_ms"] is not None,
            )
        _add(
            checks, group, f"{pre}.isolated_full",
            f"{key} 격리(기대 밖 사유 없음) 200",
            DEFAULT_TRIALS, s["isolated"],
        )
        _add(
            checks, group, f"{pre}.recovered_full",
            f"{key} 복구 200", DEFAULT_TRIALS, s["recovered"],
        )
        _add(
            checks, group, f"{pre}.control_zero",
            f"{key} 같은 시드 대조 오탐 0/200",
            0, s["control_false_alarms"],
        )
        _add(
            checks, group, f"{pre}.converged_end",
            f"{key} 종료 시 상태 수렴", True, s["state_converged_end"],
        )
    tot = run["totals"]
    _add(
        checks, group, "scenario.totals.target_scenarios",
        "목표 시나리오 13종", 13, tot["target_scenarios"],
    )
    _add(
        checks, group, "scenario.totals.target_trials",
        "목표 시행 2,600", 2600, tot["target_trials"],
    )
    _add(
        checks, group, "scenario.totals.detected",
        "탐지 2,600/2,600", 2600, tot["detected"],
    )
    _add(
        checks, group, "scenario.totals.isolated",
        "격리 2,800", 2800, tot["isolated"],
    )
    _add(
        checks, group, "scenario.totals.recovered",
        "복구 2,800", 2800, tot["recovered"],
    )
    _add(
        checks, group, "scenario.totals.limitation",
        "한계 탐지 0/200", 0, tot["limitation_detected"],
    )
    _add(
        checks, group, "scenario.totals.control",
        "대조 오탐 0/2,800", 0, tot["control_false_alarms"],
    )
    lo, hi = M.wilson_interval_pct(tot["detected"], tot["target_trials"])
    _add(
        checks, group, "scenario.totals.wilson_lower",
        "탐지 Wilson 하한 재계산", lo, tot["wilson95_lower_pct"],
    )
    ulo, uhi = M.wilson_interval_pct(
        tot["limitation_detected"], tot["limitation_trials"]
    )
    _add(
        checks, group, "scenario.totals.limitation_wilson_upper",
        "한계 Wilson 상한 재계산", uhi,
        tot["limitation_wilson95_upper_pct"],
    )
    clo, chi = M.wilson_interval_pct(
        tot["control_false_alarms"], tot["control_trials"]
    )
    _add(
        checks, group, "scenario.totals.control_wilson_upper",
        "대조 Wilson 상한 재계산", chi,
        tot["control_wilson95_upper_pct"],
    )
    _add(
        checks, group, "scenario.totals.domain_count",
        "영향 도메인 8종 모두 관측",
        sorted(DOMAIN_ORDER),
        sorted(
            {
                d
                for key in run["scenario_order"]
                for d in scn[key]["affected_domains"]
            }
        ),
    )


# ── 골든 계약 ────────────────────────────────────────────────────────────────


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "contract"
    _leaf_checks(
        checks, group, "contract.meta", META_CONTRACT,
        {
            "title": run["title"],
            "experiment": run["experiment"],
            "schema_version": run["schema_version"],
            "base_seed": run["base_seed"],
            "scenario_order": run["scenario_order"],
            "scenario_meta": {
                k: {
                    "family": run["scenarios"][k]["family"],
                    "switch": run["scenarios"][k]["switch"],
                    "fault_start_ms": run["scenarios"][k]["fault_start_ms"],
                    "fault_end_ms": run["scenarios"][k]["fault_end_ms"],
                    "expected_reasons": run["scenarios"][k][
                        "expected_reasons"
                    ],
                    "expected_domains": run["scenarios"][k][
                        "expected_domains"
                    ],
                    "limitation": run["scenarios"][k]["limitation"],
                }
                for k in run["scenario_order"]
            },
        },
    )
    _leaf_checks(
        checks, group, "contract.thresholds", THRESHOLD_CONTRACT,
        run["thresholds"],
    )
    for key in run["scenario_order"]:
        s = run["scenarios"][key]
        exp = SCENARIO_CONTRACT[key]
        act = {f: s.get(f) for f in exp}
        _leaf_checks(checks, group, f"contract.scenarios.{key}", exp, act)
    _leaf_checks(
        checks, group, "contract.totals", TOTALS_CONTRACT, run["totals"]
    )
    _leaf_checks(
        checks, group, "contract.trace", TRACE_CONTRACT,
        {k: run["vectors"]["trace"].get(k) for k in TRACE_CONTRACT},
    )
    _leaf_checks(
        checks, group, "contract.replay", REPLAY_CONTRACT,
        run["vectors"]["replay"],
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "replay"
    rep = run["vectors"]["replay"]
    _add(
        checks, group, "replay.digest_match",
        "같은 시드 두 번의 종료 상태 다이제스트 일치",
        True, rep["match"],
    )
    _add(
        checks, group, "replay.digest_a_eq_b",
        "다이제스트 A == B", rep["digest_a"], rep["digest_b"],
    )
    _add(
        checks, group, "replay.digest_len",
        "다이제스트 16자", 16, len(str(rep["digest_a"])),
    )
    tr = run["vectors"]["trace"]
    _add(
        checks, group, "replay.trace.scenario",
        "대표 추적 시나리오", "clear_removes_permanent_dtc",
        tr["scenario"],
    )
    _add(
        checks, group, "replay.trace.event_positive",
        "대표 추적 이벤트 > 0", True, tr["event_count"] > 0,
    )
    _add(
        checks, group, "replay.trace.event_count",
        "대표 추적 이벤트 수 = 계약", TRACE_EVENT_COUNT,
        tr["event_count"],
    )
    _add(
        checks, group, "replay.trace.seed",
        "대표 추적 시드 = 계약", TRACE_SEED, tr["seed"],
    )
    for key in run["scenario_order"]:
        s = run["scenarios"][key]
        _add(
            checks, group, f"replay.scenario.{key}.digest",
            f"{key} 종료 다이제스트 고정",
            SCENARIO_DIGESTS[key], s["state_digest_end"],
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
        "### 차량 SW QA #21 — DEM 영구 DTC·에이징 주기 백업·리셋 내구성",
        (
            f"영구 DTC 승격·에이징·이중 뱅크 NVM 결함 주입 게이트 — "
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
        rt = s["recovery_time_ms"]
        fd_text = "—" if fd is None else f"{fd}"
        rt_text = "—" if rt is None else f"{rt['median']:.0f}"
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
        f"{n['wilson95_upper_pct']} %) · 교환 {n['exchanges_total']:,} · "
        f"조회 {n['read_requests_total']:,}"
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
        description="차량 SW QA #21 DEM 영구 DTC 게이트"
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
        "experiment": "vehicle_sw/dem_permanent_dtc",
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
