"""차량 SW QA #16 게이트 — UDS DTC 스냅샷·확장 데이터·에이징 카운터 무결성.

`dtc_aging_sim.run_experiment()` 결과(run.json)를 입력으로 프로토콜 벡터(스냅샷
코덱 · 상태 바이트 표 · 수명주기 단계 · 에이징 경계 · 요청-응답 표 · NRC · 결함
코드 · NVM 마모 · Wilson 구간), 정상 흐름 3갈래, 시나리오 14종(13 탐지·복구 +
한계 1종)의 탐지·격리·복구·지연, 정확한 골든 계약, 같은 시드 재현을 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/uds_dtc_aging/gate_dtcaging16.py \\
        --json reports/vehicle-sw-dtcaging16/run.json \\
        --gate-json reports/vehicle-sw-dtcaging16/gate.json \\
        --txt reports/vehicle-sw-dtcaging16/gate-run.txt
    python3 experiments/vehicle_sw/uds_dtc_aging/gate_dtcaging16.py \\
        --from-json reports/vehicle-sw-dtcaging16/run.json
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

from experiments.vehicle_sw.uds_dtc_aging import dtc_aging_sim as M
from experiments.vehicle_sw.uds_dtc_aging.dtc_aging import (
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-dtcaging16" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-dtcaging16" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-dtcaging16" / "gate-run.txt"

# @@GOLDEN_BLOCK_BEGIN@@
VECTOR_CONTRACT: dict[str, Any] = {
    'snapshot_codec': {
        'A_hex': '00 2E E0 3E 58 37 78',
        'B_hex': '00 2F 12 5F 65 33 2C',
        'C_hex': '00 30 0C 28 5C 36 4C',
        'A_roundtrip': [0, 46, 224, 62, 88, 55, 120],
        'decode_A': '00 2E E0 3E 58 37 78',
    },
    'status_table': {
        'new_fail_pending': 39,
        'pending_cycle_start': 100,
        'pending_passed': 36,
        'confirmed_fail': 175,
        'confirmed_cycle_start': 236,
        'confirmed_passed': 172,
    },
    'lifecycle': [
        {
            'step': 'c0_fail_A',
            'tuple': ['27', 1, 0, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c1_boot_pending',
            'tuple': ['64', 1, 0, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c1_fail_B_promote',
            'tuple': ['AF', 2, 0, 80, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c2_pass',
            'tuple': ['AC', 2, 0, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c3_boot_aging1',
            'tuple': ['EC', 2, 1, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c4_boot_aging2',
            'tuple': ['EC', 2, 2, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c5_boot_aging3',
            'tuple': ['EC', 2, 3, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c5_fail_C_reset',
            'tuple': ['AF', 3, 0, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c6_boot_after_fail',
            'tuple': ['EC', 3, 0, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c6_fail_D',
            'tuple': ['AF', 4, 0, 80, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c7_boot',
            'tuple': ['EC', 4, 0, 80, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c8_boot',
            'tuple': ['EC', 4, 1, 40, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c9_boot',
            'tuple': ['EC', 4, 2, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c10_boot',
            'tuple': ['EC', 4, 3, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c11_boot',
            'tuple': ['EC', 4, 4, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c12_boot',
            'tuple': ['EC', 4, 5, 0, '00 2E E0 3E 58 37 78'],
        },
        {
            'step': 'c13_boot',
            'tuple': ['00', 0, 0, 0, ''],
        },
    ],
    'aging_boundary': {
        'threshold': 6,
        'aging_5_kept': {
            'status': 'EC',
            'aging': 5,
            'occurrence': 4,
        },
        'aging_6_deleted': True,
    },
    'response_table': [
        {
            'step': 'number_confirmed',
            'request': '19 01 08',
            'response': '59 01 FF 00 01',
        },
        {
            'step': 'number_pending',
            'request': '19 01 04',
            'response': '59 01 FF 00 01',
        },
        {
            'step': 'number_all',
            'request': '19 01 FF',
            'response': '59 01 FF 00 01',
        },
        {
            'step': 'by_mask_confirmed',
            'request': '19 02 08',
            'response': '59 02 FF 01 01 00 AF',
        },
        {
            'step': 'by_mask_pending',
            'request': '19 02 04',
            'response': '59 02 FF 01 01 00 AF',
        },
        {
            'step': 'by_mask_all',
            'request': '19 02 FF',
            'response': '59 02 FF 01 01 00 AF',
        },
        {
            'step': 'snapshot_p0101',
            'request': '19 04 01 01 00 01',
            'response': '59 04 01 01 00 AF 01 00 2E E0 3E 58 37 78',
        },
        {
            'step': 'snapshot_all_records',
            'request': '19 04 01 01 00 FF',
            'response': '59 04 01 01 00 AF 01 00 2E E0 3E 58 37 78',
        },
        {
            'step': 'snapshot_record_2',
            'request': '19 04 01 01 00 02',
            'response': '7F 19 31',
        },
        {
            'step': 'snapshot_unknown_dtc',
            'request': '19 04 03 00 00 01',
            'response': '7F 19 31',
        },
        {
            'step': 'extdata_p0101',
            'request': '19 06 01 01 00 01',
            'response': '59 06 01 01 00 AF 01 02 00 50 01',
        },
        {
            'step': 'extdata_unknown_dtc',
            'request': '19 06 03 00 00 01',
            'response': '7F 19 31',
        },
        {
            'step': 'bad_subfunction',
            'request': '19 07',
            'response': '7F 19 12',
        },
        {
            'step': 'short_read',
            'request': '19 04 01 01 00',
            'response': '7F 19 13',
        },
        {
            'step': 'short_number',
            'request': '19 01',
            'response': '7F 19 13',
        },
        {
            'step': 'unsupported_service',
            'request': '22 F1 90',
            'response': '7F 22 11',
        },
        {
            'step': 'clear_wrong_group',
            'request': '14 12 34 56',
            'response': '7F 14 31',
        },
        {
            'step': 'clear_short',
            'request': '14 FF FF',
            'response': '7F 14 13',
        },
        {
            'step': 'clear_all',
            'request': '14 FF FF FF',
            'response': '54',
        },
        {
            'step': 'after_clear_by_mask',
            'request': '19 02 FF',
            'response': '59 02 FF',
        },
        {
            'step': 'after_clear_snapshot',
            'request': '19 04 01 01 00 01',
            'response': '7F 19 31',
        },
    ],
    'nrc': {
        'service_not_supported': 17,
        'subfunction_not_supported': 18,
        'incorrect_length': 19,
        'request_out_of_range': 49,
        'labels': {
            '11': '서비스 미지원',
            '12': '서브펑션 미지원',
            '13': '길이·형식 오류',
            '31': '요청 범위 밖(레코드 없음)',
        },
    },
    'fault_codes': {
        'pending_not_promoted_to_confirmed': 'E611',
        'status_bitmask_error': 'E612',
        'status_byte_mismatch': 'E613',
        'snapshot_overwrite': 'E621',
        'snapshot_missing': 'E622',
        'snapshot_wrong_record': 'E623',
        'occurrence_counter_mismatch': 'E631',
        'extdata_aging_mismatch': 'E632',
        'aging_counter_not_incremented': 'E641',
        'aging_early_delete': 'E642',
        'aging_reset_missing': 'E643',
        'clear_residual_data': 'E651',
        'power_cycle_nvm_loss': 'E661',
    },
    'nvm_wear': {
        'normal_commits': 24,
        'normal_erases': 24,
        'wear_commits': 24,
        'wear_erases': 96,
        'endurance': 60,
        'multiplier': 4,
        'wear_exceeded': True,
        'detected': False,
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
    'cycle_ms': 1000,
    'cycle_count': 21,
    'sim_end_ms': 21000,
    'aging_threshold': 6,
    'early_delete_threshold': 2,
    'anomaly_latch_ms': 300,
    'fdc_step': 40,
    'fdc_max': 127,
    'nvm_endurance': 60,
    'wear_multiplier': 4,
    'occurrence_max': 255,
    'snapshot_len': 7,
    'ext_data_len': 4,
    'availability_mask': 255,
    'domain_count': 6,
    'scenario_count': 14,
    'dtc_count': 2,
    'dtcs': ['010100', '030000'],
    'nrc_codes': [17, 18, 19, 49],
}
NORMAL_CONTRACT: dict[str, Any] = {
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'exchanges_total': 40000,
    'positives_total': 33400,
    'boots_total': 7400,
    'clears_total': 1200,
    'promotions_total': 1000,
    'ageouts_total': 200,
    'snapshot_captures_total': 1200,
    'failures_total': 2600,
    'passes_total': 2400,
    'nvm_erases_total': 8600,
    'reasons': [],
}
FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    'normal_full_dtc_lifecycle': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 22000,
        'exchanges_per_trial': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives_total': 20000,
        'nrc_hist_total': {
            '31': 2000,
        },
        'boots_total': 4200,
        'clears_total': 600,
        'promotions_total': 600,
        'ageouts_total': 200,
        'snapshot_captures_total': 600,
        'failures_total': 1600,
        'passes_total': 1800,
        'nvm_commits_total': 4800,
        'nvm_erases_total': 4800,
        'final_states': [[]],
    },
    'normal_clear_and_rearm_cycle': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 11000,
        'exchanges_per_trial': {
            'median': 55.0,
            'min': 55.0,
            'max': 55.0,
        },
        'positives_total': 10200,
        'nrc_hist_total': {
            '31': 800,
        },
        'boots_total': 2000,
        'clears_total': 400,
        'promotions_total': 400,
        'ageouts_total': 0,
        'snapshot_captures_total': 600,
        'failures_total': 1000,
        'passes_total': 600,
        'nvm_commits_total': 2400,
        'nvm_erases_total': 2400,
        'final_states': [[[196608, 36, 1, 0]]],
    },
    'normal_read_only_nrc_edges': {
        'trials': 200,
        'false_alarms': 0,
        'exchanges_total': 7000,
        'exchanges_per_trial': {
            'median': 35.0,
            'min': 35.0,
            'max': 35.0,
        },
        'positives_total': 3200,
        'nrc_hist_total': {
            '11': 200,
            '12': 200,
            '13': 600,
            '31': 2800,
        },
        'boots_total': 1200,
        'clears_total': 200,
        'promotions_total': 0,
        'ageouts_total': 0,
        'snapshot_captures_total': 0,
        'failures_total': 0,
        'passes_total': 0,
        'nvm_commits_total': 1400,
        'nvm_erases_total': 1400,
        'final_states': [[]],
    },
}
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'pending_to_confirmed_promotion_missing': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['STATUS'],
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
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 6300.0,
            'min': 6300.0,
            'max': 6300.0,
        },
        'last_event_time_ms': {
            'median': 6000.0,
            'min': 6000.0,
            'max': 6000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'pending_not_promoted_to_confirmed': 200,
        },
        'event_count': {
            'median': 32.0,
            'min': 32.0,
            'max': 32.0,
        },
        'fault_counts_total': {
            'pending_not_promoted_to_confirmed': 6400,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'status_bitmask_filter_error': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['STATUS'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1310.0,
            'min': 1310.0,
            'max': 1310.0,
        },
        'detection_latency_ms': {
            'median': 1310.0,
            'min': 1310.0,
            'max': 1310.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 2610.0,
            'min': 2610.0,
            'max': 2610.0,
        },
        'last_event_time_ms': {
            'median': 2310.0,
            'min': 2310.0,
            'max': 2310.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'status_bitmask_error': 200,
        },
        'event_count': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'fault_counts_total': {
            'status_bitmask_error': 600,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'status_byte_reported_wrong': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['STATUS'],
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
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 2610.0,
            'min': 2610.0,
            'max': 2610.0,
        },
        'last_event_time_ms': {
            'median': 2310.0,
            'min': 2310.0,
            'max': 2310.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'status_byte_mismatch': 200,
        },
        'event_count': {
            'median': 4.0,
            'min': 4.0,
            'max': 4.0,
        },
        'fault_counts_total': {
            'status_byte_mismatch': 800,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'snapshot_overwrite': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['SNAPSHOT'],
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
            'median': 670.0,
            'min': 670.0,
            'max': 670.0,
        },
        'recovery_time_ms': {
            'median': 13000.0,
            'min': 13000.0,
            'max': 13000.0,
        },
        'last_event_time_ms': {
            'median': 12330.0,
            'min': 12330.0,
            'max': 12330.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'snapshot_overwrite': 200,
        },
        'event_count': {
            'median': 73.0,
            'min': 73.0,
            'max': 73.0,
        },
        'fault_counts_total': {
            'snapshot_overwrite': 14600,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 4.0,
            'min': 4.0,
            'max': 4.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'snapshot_missing': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['SNAPSHOT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'detection_latency_ms': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'recovery_latency_ms': {
            'median': 670.0,
            'min': 670.0,
            'max': 670.0,
        },
        'recovery_time_ms': {
            'median': 13000.0,
            'min': 13000.0,
            'max': 13000.0,
        },
        'last_event_time_ms': {
            'median': 12330.0,
            'min': 12330.0,
            'max': 12330.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'snapshot_missing': 200,
        },
        'event_count': {
            'median': 79.0,
            'min': 79.0,
            'max': 79.0,
        },
        'fault_counts_total': {
            'snapshot_missing': 15800,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 87.0,
            'min': 87.0,
            'max': 87.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'snapshot_record_number_error': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['SNAPSHOT'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 320.0,
            'min': 320.0,
            'max': 320.0,
        },
        'detection_latency_ms': {
            'median': 320.0,
            'min': 320.0,
            'max': 320.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 2620.0,
            'min': 2620.0,
            'max': 2620.0,
        },
        'last_event_time_ms': {
            'median': 2320.0,
            'min': 2320.0,
            'max': 2320.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'snapshot_wrong_record': 200,
        },
        'event_count': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'fault_counts_total': {
            'snapshot_wrong_record': 600,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'extdata_occurrence_counter_mismatch': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['EXTDATA'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 1330.0,
            'min': 1330.0,
            'max': 1330.0,
        },
        'detection_latency_ms': {
            'median': 1330.0,
            'min': 1330.0,
            'max': 1330.0,
        },
        'recovery_latency_ms': {
            'median': 670.0,
            'min': 670.0,
            'max': 670.0,
        },
        'recovery_time_ms': {
            'median': 3000.0,
            'min': 3000.0,
            'max': 3000.0,
        },
        'last_event_time_ms': {
            'median': 2330.0,
            'min': 2330.0,
            'max': 2330.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'occurrence_counter_mismatch': 200,
        },
        'event_count': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'fault_counts_total': {
            'occurrence_counter_mismatch': 400,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'extdata_aging_counter_stale': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['EXTDATA'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 3330.0,
            'min': 3330.0,
            'max': 3330.0,
        },
        'detection_latency_ms': {
            'median': 3330.0,
            'min': 3330.0,
            'max': 3330.0,
        },
        'recovery_latency_ms': {
            'median': 670.0,
            'min': 670.0,
            'max': 670.0,
        },
        'recovery_time_ms': {
            'median': 4000.0,
            'min': 4000.0,
            'max': 4000.0,
        },
        'last_event_time_ms': {
            'median': 3330.0,
            'min': 3330.0,
            'max': 3330.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'extdata_aging_mismatch': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'extdata_aging_mismatch': 200,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'aging_counter_not_incremented': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AGING'],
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
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 5300.0,
            'min': 5300.0,
            'max': 5300.0,
        },
        'last_event_time_ms': {
            'median': 5000.0,
            'min': 5000.0,
            'max': 5000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'aging_counter_not_incremented': 200,
        },
        'event_count': {
            'median': 13.0,
            'min': 13.0,
            'max': 13.0,
        },
        'fault_counts_total': {
            'aging_counter_not_incremented': 2600,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'aging_counter_early_delete': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AGING'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 4000.0,
            'min': 4000.0,
            'max': 4000.0,
        },
        'detection_latency_ms': {
            'median': 4000.0,
            'min': 4000.0,
            'max': 4000.0,
        },
        'recovery_latency_ms': {
            'median': 670.0,
            'min': 670.0,
            'max': 670.0,
        },
        'recovery_time_ms': {
            'median': 13000.0,
            'min': 13000.0,
            'max': 13000.0,
        },
        'last_event_time_ms': {
            'median': 12330.0,
            'min': 12330.0,
            'max': 12330.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'aging_early_delete': 200,
        },
        'event_count': {
            'median': 31.0,
            'min': 31.0,
            'max': 31.0,
        },
        'fault_counts_total': {
            'aging_early_delete': 6200,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 90.0,
            'min': 90.0,
            'max': 90.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 4.0,
            'min': 4.0,
            'max': 4.0,
        },
        'ageouts': {
            'median': 2.0,
            'min': 2.0,
            'max': 2.0,
        },
        'snapshot_captures': {
            'median': 4.0,
            'min': 4.0,
            'max': 4.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'aging_reset_missing_on_refailure': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['AGING'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 6300.0,
            'min': 6300.0,
            'max': 6300.0,
        },
        'last_event_time_ms': {
            'median': 6000.0,
            'min': 6000.0,
            'max': 6000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'aging_reset_missing': 200,
        },
        'event_count': {
            'median': 7.0,
            'min': 7.0,
            'max': 7.0,
        },
        'fault_counts_total': {
            'aging_reset_missing': 1400,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'clear_residual_data': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['CLEAR'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'recovery_latency_ms': {
            'median': 300.0,
            'min': 300.0,
            'max': 300.0,
        },
        'recovery_time_ms': {
            'median': 20640.0,
            'min': 20640.0,
            'max': 20640.0,
        },
        'last_event_time_ms': {
            'median': 20340.0,
            'min': 20340.0,
            'max': 20340.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'clear_residual_data': 200,
        },
        'event_count': {
            'median': 12.0,
            'min': 12.0,
            'max': 12.0,
        },
        'fault_counts_total': {
            'clear_residual_data': 2400,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 104.0,
            'min': 104.0,
            'max': 104.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'power_cycle_nvm_loss': {
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_false_alarms': 0,
        'control_trials': 200,
        'affected_domains': ['NVM'],
        'blast_radius': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'first_detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'detection_latency_ms': {
            'median': 50.0,
            'min': 50.0,
            'max': 50.0,
        },
        'recovery_latency_ms': {
            'median': 1000.0,
            'min': 1000.0,
            'max': 1000.0,
        },
        'recovery_time_ms': {
            'median': 20000.0,
            'min': 20000.0,
            'max': 20000.0,
        },
        'last_event_time_ms': {
            'median': 19000.0,
            'min': 19000.0,
            'max': 19000.0,
        },
        'extra_reasons': [],
        'reason_hist': {
            'power_cycle_nvm_loss': 200,
        },
        'event_count': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'fault_counts_total': {
            'power_cycle_nvm_loss': 200,
        },
        'exchanges': {
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 98.0,
            'min': 98.0,
            'max': 98.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 24.0,
            'min': 24.0,
            'max': 24.0,
        },
        'final_states': [],
    },
    'nvm_erase_wear_unobservable': {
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
            'median': 110.0,
            'min': 110.0,
            'max': 110.0,
        },
        'positives': {
            'median': 100.0,
            'min': 100.0,
            'max': 100.0,
        },
        'boots': {
            'median': 21.0,
            'min': 21.0,
            'max': 21.0,
        },
        'clears': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'promotions': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'ageouts': {
            'median': 1.0,
            'min': 1.0,
            'max': 1.0,
        },
        'snapshot_captures': {
            'median': 3.0,
            'min': 3.0,
            'max': 3.0,
        },
        'nvm_erases': {
            'median': 96.0,
            'min': 96.0,
            'max': 96.0,
        },
        'final_states': [],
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
    'exchanges': 308000,
    'promotions': 8600,
    'ageouts': 3000,
    'snapshot_captures': 8600,
    'clears': 8400,
    'boots': 58800,
    'nvm_erases': 81600,
    'fault_events': 52200,
    'limit_nvm_erases': 19200,
}
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #16: UDS DTC 스냅샷·에이징 카운터',
    'experiment': 'vehicle_sw/uds_dtc_aging',
    'schema_version': 1,
    'base_seed': 20261239,
    'scenario_order': [
        'pending_to_confirmed_promotion_missing',
        'status_bitmask_filter_error',
        'status_byte_reported_wrong',
        'snapshot_overwrite',
        'snapshot_missing',
        'snapshot_record_number_error',
        'extdata_occurrence_counter_mismatch',
        'extdata_aging_counter_stale',
        'aging_counter_not_incremented',
        'aging_counter_early_delete',
        'aging_reset_missing_on_refailure',
        'clear_residual_data',
        'power_cycle_nvm_loss',
        'nvm_erase_wear_unobservable',
    ],
    'scenario_meta': {
        'pending_to_confirmed_promotion_missing': {
            'family': 'status_promotion',
            'fault_start_ms': 0,
            'fault_end_ms': 1200,
            'expected_reasons': ['pending_not_promoted_to_confirmed'],
            'expected_affected': ['STATUS'],
            'detect_expected': True,
            'limitation': False,
        },
        'status_bitmask_filter_error': {
            'family': 'status_reply',
            'fault_start_ms': 0,
            'fault_end_ms': 2400,
            'expected_reasons': ['status_bitmask_error'],
            'expected_affected': ['STATUS'],
            'detect_expected': True,
            'limitation': False,
        },
        'status_byte_reported_wrong': {
            'family': 'status_reply',
            'fault_start_ms': 0,
            'fault_end_ms': 2400,
            'expected_reasons': ['status_byte_mismatch'],
            'expected_affected': ['STATUS'],
            'detect_expected': True,
            'limitation': False,
        },
        'snapshot_overwrite': {
            'family': 'snapshot',
            'fault_start_ms': 0,
            'fault_end_ms': 1200,
            'expected_reasons': ['snapshot_overwrite'],
            'expected_affected': ['SNAPSHOT'],
            'detect_expected': True,
            'limitation': False,
        },
        'snapshot_missing': {
            'family': 'snapshot',
            'fault_start_ms': 0,
            'fault_end_ms': 6200,
            'expected_reasons': ['snapshot_missing'],
            'expected_affected': ['SNAPSHOT'],
            'detect_expected': True,
            'limitation': False,
        },
        'snapshot_record_number_error': {
            'family': 'snapshot',
            'fault_start_ms': 0,
            'fault_end_ms': 2400,
            'expected_reasons': ['snapshot_wrong_record'],
            'expected_affected': ['SNAPSHOT'],
            'detect_expected': True,
            'limitation': False,
        },
        'extdata_occurrence_counter_mismatch': {
            'family': 'extdata',
            'fault_start_ms': 0,
            'fault_end_ms': 2400,
            'expected_reasons': ['occurrence_counter_mismatch'],
            'expected_affected': ['EXTDATA'],
            'detect_expected': True,
            'limitation': False,
        },
        'extdata_aging_counter_stale': {
            'family': 'extdata',
            'fault_start_ms': 0,
            'fault_end_ms': 3400,
            'expected_reasons': ['extdata_aging_mismatch'],
            'expected_affected': ['EXTDATA'],
            'detect_expected': True,
            'limitation': False,
        },
        'aging_counter_not_incremented': {
            'family': 'aging',
            'fault_start_ms': 2500,
            'fault_end_ms': 4500,
            'expected_reasons': ['aging_counter_not_incremented'],
            'expected_affected': ['AGING'],
            'detect_expected': True,
            'limitation': False,
        },
        'aging_counter_early_delete': {
            'family': 'aging',
            'fault_start_ms': 0,
            'fault_end_ms': 10000,
            'expected_reasons': ['aging_early_delete'],
            'expected_affected': ['AGING'],
            'detect_expected': True,
            'limitation': False,
        },
        'aging_reset_missing_on_refailure': {
            'family': 'aging',
            'fault_start_ms': 5050,
            'fault_end_ms': 5150,
            'expected_reasons': ['aging_reset_missing'],
            'expected_affected': ['AGING'],
            'detect_expected': True,
            'limitation': False,
        },
        'clear_residual_data': {
            'family': 'clear',
            'fault_start_ms': 19550,
            'fault_end_ms': 19700,
            'expected_reasons': ['clear_residual_data'],
            'expected_affected': ['CLEAR'],
            'detect_expected': True,
            'limitation': False,
        },
        'power_cycle_nvm_loss': {
            'family': 'nvm',
            'fault_start_ms': 18950,
            'fault_end_ms': 19100,
            'expected_reasons': ['power_cycle_nvm_loss'],
            'expected_affected': ['NVM'],
            'detect_expected': True,
            'limitation': False,
        },
        'nvm_erase_wear_unobservable': {
            'family': 'limitation',
            'fault_start_ms': 0,
            'fault_end_ms': 21000,
            'expected_reasons': ['nvm_wear_budget_exceeded'],
            'expected_affected': [],
            'detect_expected': False,
            'limitation': True,
        },
    },
}
TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'pending_to_confirmed_promotion_missing',
    'seed': 20261299824220,
    'first_fault': {
        't': 1100,
        'kind': 'fault',
        'detail': 'pending_not_promoted_to_confirmed',
    },
    'first_boot': {
        't': 0,
        'kind': 'boot',
        'detail': 'cycle_0',
    },
    'event_count': 184,
    'kinds': ['boot', 'exchange', 'fault', 'test', 'transition'],
    'exchange_count': 110,
    'faults': [
        [1100, 'pending_not_promoted_to_confirmed'],
        [1300, 'pending_not_promoted_to_confirmed'],
        [1310, 'pending_not_promoted_to_confirmed'],
        [1320, 'pending_not_promoted_to_confirmed'],
        [1330, 'pending_not_promoted_to_confirmed'],
        [1340, 'pending_not_promoted_to_confirmed'],
        [2000, 'pending_not_promoted_to_confirmed'],
        [2100, 'pending_not_promoted_to_confirmed'],
        [2300, 'pending_not_promoted_to_confirmed'],
        [2310, 'pending_not_promoted_to_confirmed'],
        [2320, 'pending_not_promoted_to_confirmed'],
        [2330, 'pending_not_promoted_to_confirmed'],
        [3000, 'pending_not_promoted_to_confirmed'],
        [3100, 'pending_not_promoted_to_confirmed'],
        [3300, 'pending_not_promoted_to_confirmed'],
        [3310, 'pending_not_promoted_to_confirmed'],
        [3320, 'pending_not_promoted_to_confirmed'],
        [3330, 'pending_not_promoted_to_confirmed'],
        [4000, 'pending_not_promoted_to_confirmed'],
        [4100, 'pending_not_promoted_to_confirmed'],
        [4300, 'pending_not_promoted_to_confirmed'],
        [4310, 'pending_not_promoted_to_confirmed'],
        [4320, 'pending_not_promoted_to_confirmed'],
        [4330, 'pending_not_promoted_to_confirmed'],
        [5000, 'pending_not_promoted_to_confirmed'],
        [5100, 'pending_not_promoted_to_confirmed'],
        [5300, 'pending_not_promoted_to_confirmed'],
        [5310, 'pending_not_promoted_to_confirmed'],
        [5320, 'pending_not_promoted_to_confirmed'],
        [5330, 'pending_not_promoted_to_confirmed'],
        [5340, 'pending_not_promoted_to_confirmed'],
        [6000, 'pending_not_promoted_to_confirmed'],
    ],
    'transitions': [
        [13000, 'ageout:P0101'],
        [16600, 'clear_all'],
        [19600, 'clear_all'],
        [20600, 'clear_all'],
    ],
    'first_exchange': '19 02 FF -> 59 02 FF 01 01 00 27',
    'last_exchange': '19 01 08 -> 59 01 FF 00 00',
    'first_test': 'fail P0101',
}
REPLAY_CONTRACT: dict[str, Any] = {
    'digest': 'd79992a025a41546141bf87e9f8c71c7aa04aa90a3570a50f1b0b0f9871eb0a0',
    'scenario': 'pending_to_confirmed_promotion_missing',
    'seed': 20261299824220,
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
    for section in (
        "snapshot_codec",
        "status_table",
        "aging_boundary",
        "nrc",
        "fault_codes",
        "nvm_wear",
        "wilson",
    ):
        _leaf_checks(
            checks, "model", section, VECTOR_CONTRACT[section], vec[section]
        )

    trace_expected = VECTOR_CONTRACT["lifecycle"]
    trace_actual = vec["lifecycle"]
    _add(
        checks,
        "model",
        "lifecycle.steps",
        "수명주기 단계 수",
        len(trace_expected),
        len(trace_actual),
    )
    for expected in trace_expected:
        step_name = expected["step"]
        found = next(
            (s for s in trace_actual if s["step"] == step_name), None
        )
        actual_tuple = found["tuple"] if found is not None else None
        _add(
            checks,
            "model",
            f"lifecycle.{step_name}",
            f"수명주기 단계 {step_name} (상태·발생·에이징·FDC·스냅샷)",
            expected["tuple"],
            actual_tuple,
        )

    rows_expected = VECTOR_CONTRACT["response_table"]
    rows_actual = vec["response_table"]
    _add(
        checks,
        "model",
        "response_table.rows",
        "요청-응답 표 행 수",
        len(rows_expected),
        len(rows_actual),
    )
    for expected in rows_expected:
        step_name = expected["step"]
        found = next(
            (r for r in rows_actual if r["step"] == step_name), None
        )
        _add(
            checks,
            "model",
            f"response_table.{step_name}.request",
            f"{step_name} 요청 바이트",
            expected["request"],
            found["request"] if found is not None else None,
        )
        _add(
            checks,
            "model",
            f"response_table.{step_name}.response",
            f"{step_name} 응답 바이트",
            expected["response"],
            found["response"] if found is not None else None,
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
            f"family.{family}.no_reasons",
            f"{family} 감독 사유 0",
            [],
            fam.get("reasons", []),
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
        "normal.promotions_sum_matches",
        "갈래별 확정 승격 합 = 전체",
        normal["promotions_total"],
        sum(families[f]["promotions_total"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.ageouts_sum_matches",
        "갈래별 에이징 아웃 합 = 전체",
        normal["ageouts_total"],
        sum(families[f]["ageouts_total"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.snapshot_captures_sum_matches",
        "갈래별 스냅샷 포착 합 = 전체",
        normal["snapshot_captures_total"],
        sum(families[f]["snapshot_captures_total"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.nvm_erases_sum_matches",
        "갈래별 NVM 소거 합 = 전체",
        normal["nvm_erases_total"],
        sum(families[f]["nvm_erases_total"] for f in families),
    )
    _add(
        checks,
        "normal",
        "normal.all_zero_false_alarms",
        "정상 시행 전체 오탐 0",
        0,
        normal["false_alarms"],
    )


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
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
        _add(
            checks,
            "scenario",
            f"scenario.{key}.trials_200",
            f"{key} 시행 200",
            200,
            s["trials"],
        )
        _add(
            checks,
            "scenario",
            f"scenario.{key}.control_zero",
            f"{key} 같은 시드 대조 오탐 0/200",
            0,
            s["control_false_alarms"],
        )


def _contract_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    _add(
        checks, "contract", "meta.title", "제목", META_CONTRACT["title"],
        run["title"],
    )
    _add(
        checks, "contract", "meta.experiment", "실험 경로",
        META_CONTRACT["experiment"], run["experiment"],
    )
    _add(
        checks, "contract", "meta.schema_version", "스키마 버전",
        META_CONTRACT["schema_version"], run["schema_version"],
    )
    _add(
        checks, "contract", "meta.base_seed", "고정 시드 20261239",
        META_CONTRACT["base_seed"], run["base_seed"],
    )
    _add(
        checks, "contract", "meta.scenario_order", "시나리오 순서 14종",
        META_CONTRACT["scenario_order"], run["scenario_order"],
    )
    _add(
        checks, "contract", "meta.thresholds_equal", "임계 블록이 계약과 같음",
        THRESHOLD_CONTRACT, run["thresholds"],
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
        checks, "contract", "trace.first_boot", "대표 시행 첫 점화 이벤트",
        TRACE_CONTRACT["first_boot"], trace["first_boot"],
    )
    _add(
        checks, "contract", "trace.event_count", "대표 시행 추적 이벤트 수",
        TRACE_CONTRACT["event_count"], len(trace["events"]),
    )
    kinds = sorted({ev["kind"] for ev in trace["events"]})
    _add(
        checks, "contract", "trace.kinds", "추적 이벤트 종류",
        TRACE_CONTRACT["kinds"], kinds,
    )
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
        "대표 시행 전이 [시각, 종류]",
        TRACE_CONTRACT["transitions"],
        [
            [ev["t"], ev["detail"]]
            for ev in trace["events"]
            if ev["kind"] == "transition"
        ],
    )
    _add(
        checks,
        "contract",
        "trace.first_exchange",
        "대표 시행 첫 교환(빈 저장소 조회)",
        TRACE_CONTRACT["first_exchange"],
        next(
            ev["detail"]
            for ev in trace["events"]
            if ev["kind"] == "exchange"
        ),
    )
    _add(
        checks,
        "contract",
        "trace.last_exchange",
        "대표 시행 마지막 교환(소거 뒤 확장 조회 0x31)",
        TRACE_CONTRACT["last_exchange"],
        [ev["detail"] for ev in trace["events"] if ev["kind"] == "exchange"][-1],
    )
    _add(
        checks,
        "contract",
        "trace.first_test",
        "대표 시행 첫 시험(첫 P0101 고장)",
        TRACE_CONTRACT["first_test"],
        next(
            ev["detail"] for ev in trace["events"] if ev["kind"] == "test"
        ),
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
        checks, "replay", "replay.digest_matches",
        "재현 다이제스트가 골든과 같음", REPLAY_CONTRACT["digest"],
        rp["digest_a"],
    )
    _add(
        checks, "replay", "replay.digest_b_matches",
        "두 번째 실행 다이제스트도 같음", REPLAY_CONTRACT["digest"],
        rp["digest_b"],
    )
    _add(
        checks, "replay", "replay.scenario", "재현 대상 시나리오",
        REPLAY_CONTRACT["scenario"], rp["scenario"],
    )
    _add(
        checks, "replay", "replay.seed", "재현 시드",
        REPLAY_CONTRACT["seed"], rp["seed"],
    )

    scenarios = run["scenarios"]
    order = run["scenario_order"]
    target_keys = [k for k in order if scenarios[k]["detect_expected"]]
    limit_keys = [k for k in order if scenarios[k]["limitation"]]
    totals = run["totals"]
    _add(
        checks, "replay", "replay.recompute_target_trials",
        "탐지 대상 시행 합 재계산 = 골든", REPLAY_CONTRACT["target_trials"],
        sum(scenarios[k]["trials"] for k in target_keys),
    )
    _add(
        checks, "replay", "replay.recompute_detected",
        "탐지 합 재계산 = 골든", REPLAY_CONTRACT["detected"],
        sum(scenarios[k]["detected"] for k in target_keys),
    )
    _add(
        checks, "replay", "replay.recompute_limitation",
        "한계 탐지 합 재계산 = 0", REPLAY_CONTRACT["limitation_detected"],
        sum(scenarios[k]["detected"] for k in limit_keys),
    )
    _add(
        checks, "replay", "replay.recompute_control_trials",
        "대조 시행 합 재계산 = 합계와 일치", totals["control_trials"],
        sum(scenarios[k]["control_trials"] for k in order),
    )
    _add(
        checks, "replay", "replay.recompute_control_fa",
        "대조 오탐 합 재계산 = 0", totals["control_false_alarms"],
        sum(scenarios[k]["control_false_alarms"] for k in order),
    )
    _add(
        checks, "replay", "replay.recompute_isolated",
        "격리 합 재계산 = 골든", REPLAY_CONTRACT["isolated"],
        sum(scenarios[k]["isolated"] for k in target_keys),
    )
    _add(
        checks, "replay", "replay.recompute_recovered",
        "복구 합 재계산 = 골든", REPLAY_CONTRACT["recovered"],
        sum(scenarios[k]["recovered"] for k in target_keys),
    )
    _add(
        checks, "replay", "replay.recompute_detection_rate",
        "탐지율 재계산 = 골든", REPLAY_CONTRACT["detection_rate_pct"],
        round(
            100.0
            * sum(scenarios[k]["detected"] for k in target_keys)
            / sum(scenarios[k]["trials"] for k in target_keys),
            4,
        ),
    )
    _add(
        checks, "replay", "replay.expected_reason_count",
        "탐지 대상 기대 사유 총수", REPLAY_CONTRACT["target_reason_count"],
        sum(len(scenarios[k]["expected_reasons"]) for k in target_keys),
    )
    _add(
        checks, "replay", "replay.normal_false_alarms_from_families",
        "정상 오탐 합 재계산 = 0", 0,
        sum(f["false_alarms"] for f in run["normal"]["families"].values()),
    )
    for key in (
        "exchanges",
        "promotions",
        "ageouts",
        "snapshot_captures",
        "clears",
        "boots",
        "nvm_erases",
    ):
        _add(
            checks, "replay", f"replay.{key}_sum",
            f"{key} 합 재계산 = 합계와 일치", totals[key],
            sum(
                int(scenarios[k][key]["median"]) * scenarios[k]["trials"]
                for k in order
            ),
        )
    _add(
        checks, "replay", "replay.fault_events_sum",
        "결함 이벤트 합 재계산 = 합계와 일치", totals["fault_events"],
        sum(
            int(scenarios[k]["event_count"]["median"]) * scenarios[k]["trials"]
            for k in order
        ),
    )
    _add(
        checks, "replay", "replay.first_fault_is_c1_promotion_test",
        "첫 결함이 c1 시험 직후(1100 ms) 승격 판정", 1100,
        vec["trace"]["first_fault"]["t"],
    )
    domains_seen = sorted(
        {d for k in target_keys for d in scenarios[k]["affected_domains"]}
    )
    _add(
        checks, "replay", "replay.domains_covered",
        "탐지 대상 13종이 6개 도메인을 모두 덮음", sorted(DOMAIN_ORDER),
        domains_seen,
    )
    _add(
        checks, "replay", "replay.no_extra_reasons_any",
        "기대 밖 사유를 낸 시나리오 0", [],
        [k for k in target_keys if scenarios[k]["extra_reasons"]],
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
        "### 차량 SW QA #16 — UDS DTC 스냅샷·확장 데이터·에이징 카운터 무결성",
        (
            f"DTC 무결성 결함 주입 게이트 — {summary['verdict']} "
            f"({summary['passed']}/{summary['total']})"
        ),
        "",
        (
            "| 시나리오 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms | 복구 ms "
            "| 대조 |"
        ),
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
        f"확정 승격 {n['promotions_total']:,} · 에이징 아웃 "
        f"{n['ageouts_total']:,} · 스냅샷 {n['snapshot_captures_total']:,}"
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
        description="차량 SW QA #16 UDS DTC 무결성 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument(
        "--from-json", type=Path, help="저장된 run.json 으로 재채점"
    )
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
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
        "experiment": "vehicle_sw/uds_dtc_aging",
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
