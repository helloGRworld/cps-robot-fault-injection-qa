"""차량 SW QA #24 게이트 — UDS S3 세션 타임아웃 · TesterPresent 상태 복귀.

`s3_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(정책 · 시드 ·
프로브 요청→응답 · Wilson 구간), 정상 흐름 3갈래, 시나리오 14종
(탐지·복구) + 의도된 한계 1종의 탐지·격리·복구·지연, 정확한 골든 계약,
같은 시드 재현을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/s3_testerpresent/gate_s3_24.py \\
        --json reports/vehicle-sw-s3-24/run.json \\
        --gate-json reports/vehicle-sw-s3-24/gate.json \\
        --txt reports/vehicle-sw-s3-24/gate-run.txt
    python3 experiments/vehicle_sw/s3_testerpresent/gate_s3_24.py \\
        --from-json reports/vehicle-sw-s3-24/run.json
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

from experiments.vehicle_sw.s3_testerpresent import s3_model as MD
from experiments.vehicle_sw.s3_testerpresent import s3_sim as M
from experiments.vehicle_sw.s3_testerpresent.s3_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    COMM_DISABLE_RX_TX,
    DEFAULT_TRIALS,
    DID_ACTIVE_SESSION,
    DID_SESSION_SETTING,
    DOMAIN_ORDER,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    LIMITATION_KEY,
    RESPONSE_KINDS,
    S3_TIMEOUT_MS,
    S3_TIMEOUT_SHORT_MS,
    SCENARIO_ORDER,
    SESSION_EXTENDED,
    SESSION_PROGRAMMING,
    STEP_MS,
    TP_SUB_POSITIVE,
    TP_SUB_SUPPRESS,
    Request,
    ServerState,
    access_seed,
    did_value_for,
    expected_key,
    negative,
    response_kind,
    seed_for,
    wilson_interval_pct,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-s3-24" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-s3-24" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-s3-24" / "gate-run.txt"

EXPECTED_TARGETS = 14
EXPECTED_LIMITS = 1
EXPECTED_TRIALS = DEFAULT_TRIALS
EXPECTED_TARGET_TRIALS = EXPECTED_TARGETS * EXPECTED_TRIALS
EXPECTED_ALL_SCENARIO_TRIALS = 15 * EXPECTED_TRIALS
EXPECTED_CONTROL_TRIALS = 15 * EXPECTED_TRIALS
EXPECTED_NORMAL_TRIALS = 3 * EXPECTED_TRIALS
EXPECTED_SCHEDULE_STEPS = 82
EXPECTED_SCHEDULE_PHASES = 16
EXPECTED_JITTER_PER_TRIAL = 52

# 시나리오별 시행당 감독 이벤트 수 — 연속 두 체크포인트에서 갈리는 5종은 2건.
EVENTS_PER_TRIAL: dict[str, int] = {
    "timeout_does_not_revert_session": 2,
    "tester_present_not_refreshing": 1,
    "suppress_bit_sends_response": 1,
    "suppress_bit_not_refreshing": 1,
    "invalid_tp_subfunction_accepted": 1,
    "foreign_address_tp_refreshes": 1,
    "unknown_service_refreshes_s3": 1,
    "nrc_does_not_refresh_s3": 1,
    "session_change_not_restarting_s3": 1,
    "programming_without_security_allowed": 2,
    "security_not_locked_on_timeout": 2,
    "comm_control_not_restored_on_timeout": 2,
    "session_did_not_restored_on_timeout": 2,
    "s3_timeout_short_config": 1,
    LIMITATION_KEY: 0,
}

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #24: UDS S3 세션 타임아웃·TesterPresent 상태 복귀',
    'experiment': 'vehicle_sw/s3_testerpresent',
    'schema_version': 1,
    'base_seed': 20261247,
    'scenario_order': [
        'timeout_does_not_revert_session',
        'tester_present_not_refreshing',
        'suppress_bit_sends_response',
        'suppress_bit_not_refreshing',
        'invalid_tp_subfunction_accepted',
        'foreign_address_tp_refreshes',
        'unknown_service_refreshes_s3',
        'nrc_does_not_refresh_s3',
        'session_change_not_restarting_s3',
        'programming_without_security_allowed',
        'security_not_locked_on_timeout',
        'comm_control_not_restored_on_timeout',
        'session_did_not_restored_on_timeout',
        's3_timeout_short_config',
        'timer_jitter_unobservable',
    ],
    'scenario_meta': {
        'timeout_does_not_revert_session': {
            'label': 'S3 만료 복귀 누락',
            'domain': 'S3',
            'family': 's3',
            'switch': 'timeout_does_not_revert_session',
            'fault_start_ms': 6000,
            'fault_end_ms': 6200,
            'expected_reasons': ['timeout_does_not_revert_session'],
            'expected_domains': ['S3'],
            'limitation': False,
        },
        'tester_present_not_refreshing': {
            'label': 'TesterPresent 타이머 재시작 누락',
            'domain': 'TP',
            'family': 'tp',
            'switch': 'tester_present_not_refreshing',
            'fault_start_ms': 6400,
            'fault_end_ms': 11400,
            'expected_reasons': ['tester_present_not_refreshing'],
            'expected_domains': ['TP'],
            'limitation': False,
        },
        'suppress_bit_sends_response': {
            'label': '억제 비트 응답 송출',
            'domain': 'SUPP',
            'family': 'tp',
            'switch': 'suppress_bit_sends_response',
            'fault_start_ms': 11600,
            'fault_end_ms': 11700,
            'expected_reasons': ['suppress_bit_sends_response'],
            'expected_domains': ['SUPP'],
            'limitation': False,
        },
        'suppress_bit_not_refreshing': {
            'label': '억제 비트 타이머 재시작 누락',
            'domain': 'SUPP',
            'family': 'tp',
            'switch': 'suppress_bit_not_refreshing',
            'fault_start_ms': 12000,
            'fault_end_ms': 17000,
            'expected_reasons': ['suppress_bit_not_refreshing'],
            'expected_domains': ['SUPP'],
            'limitation': False,
        },
        'invalid_tp_subfunction_accepted': {
            'label': '잘못된 TesterPresent 하위 기능 수용',
            'domain': 'TP',
            'family': 'tp',
            'switch': 'invalid_tp_subfunction_accepted',
            'fault_start_ms': 17200,
            'fault_end_ms': 17300,
            'expected_reasons': ['invalid_tp_subfunction_accepted'],
            'expected_domains': ['TP'],
            'limitation': False,
        },
        'foreign_address_tp_refreshes': {
            'label': '외부 주소 TesterPresent 로 연장',
            'domain': 'ADDR',
            'family': 'addr',
            'switch': 'foreign_address_tp_refreshes',
            'fault_start_ms': 17600,
            'fault_end_ms': 22600,
            'expected_reasons': ['foreign_address_tp_refreshes'],
            'expected_domains': ['ADDR'],
            'limitation': False,
        },
        'unknown_service_refreshes_s3': {
            'label': '미지 서비스 ID 가 타이머 연장',
            'domain': 'S3',
            'family': 's3',
            'switch': 'unknown_service_refreshes_s3',
            'fault_start_ms': 22900,
            'fault_end_ms': 27900,
            'expected_reasons': ['unknown_service_refreshes_s3'],
            'expected_domains': ['S3'],
            'limitation': False,
        },
        'nrc_does_not_refresh_s3': {
            'label': '부정 응답이 타이머 재시작 누락',
            'domain': 'S3',
            'family': 's3',
            'switch': 'nrc_does_not_refresh_s3',
            'fault_start_ms': 28200,
            'fault_end_ms': 33200,
            'expected_reasons': ['nrc_does_not_refresh_s3'],
            'expected_domains': ['S3'],
            'limitation': False,
        },
        'session_change_not_restarting_s3': {
            'label': '세션 전환이 타이머 재시작 누락',
            'domain': 'SESSION',
            'family': 'session',
            'switch': 'session_change_not_restarting_s3',
            'fault_start_ms': 33800,
            'fault_end_ms': 38800,
            'expected_reasons': ['session_change_not_restarting_s3'],
            'expected_domains': ['SESSION'],
            'limitation': False,
        },
        'programming_without_security_allowed': {
            'label': '보안 해제 없이 프로그래밍 진입',
            'domain': 'SESSION',
            'family': 'session',
            'switch': 'programming_without_security_allowed',
            'fault_start_ms': 39100,
            'fault_end_ms': 39300,
            'expected_reasons': ['programming_without_security_allowed'],
            'expected_domains': ['SESSION'],
            'limitation': False,
        },
        'security_not_locked_on_timeout': {
            'label': 'S3 만료 후 보안 잠금 누락',
            'domain': 'SEC',
            'family': 'restore',
            'switch': 'security_not_locked_on_timeout',
            'fault_start_ms': 44600,
            'fault_end_ms': 44800,
            'expected_reasons': ['security_not_locked_on_timeout'],
            'expected_domains': ['SEC'],
            'limitation': False,
        },
        'comm_control_not_restored_on_timeout': {
            'label': 'S3 만료 후 통신 제어 복원 누락',
            'domain': 'STATE',
            'family': 'restore',
            'switch': 'comm_control_not_restored_on_timeout',
            'fault_start_ms': 50000,
            'fault_end_ms': 50200,
            'expected_reasons': ['comm_control_not_restored_on_timeout'],
            'expected_domains': ['STATE'],
            'limitation': False,
        },
        'session_did_not_restored_on_timeout': {
            'label': 'S3 만료 후 세션 DID 복원 누락',
            'domain': 'STATE',
            'family': 'restore',
            'switch': 'session_did_not_restored_on_timeout',
            'fault_start_ms': 55400,
            'fault_end_ms': 55600,
            'expected_reasons': ['session_did_not_restored_on_timeout'],
            'expected_domains': ['STATE'],
            'limitation': False,
        },
        's3_timeout_short_config': {
            'label': 'S3 타임아웃 4,000 ms 단축 설정',
            'domain': 'CFG',
            'family': 'config',
            'switch': 's3_timeout_short_config',
            'fault_start_ms': 55700,
            'fault_end_ms': 59800,
            'expected_reasons': ['s3_timeout_short_config'],
            'expected_domains': ['CFG'],
            'limitation': False,
        },
        'timer_jitter_unobservable': {
            'label': '타이머 지터 보정 관측 불가(한계)',
            'domain': 'S3',
            'family': 'limitation',
            'switch': 'timer_jitter_unobservable',
            'fault_start_ms': 0,
            'fault_end_ms': 62000,
            'expected_reasons': [],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'trials_per_scenario': 200,
    'normal_trials_per_family': 200,
    's3_timeout_ms': 5000,
    's3_timeout_short_ms': 4000,
    'step_ms': 100,
    'anomaly_latch_ms': 300,
    'schedule_end_ms': 62000,
    'schedule_steps': 82,
    'schedule_phases': 16,
    'expected_scenarios': 14,
    'limitation_scenarios': 1,
    'scenario_count': 15,
    'probe_vector_count': 35,
}

POLICY_CONTRACT: dict[str, Any] = {
    's3_timeout_ms': 5000,
    's3_timeout_short_ms': 4000,
    'step_ms': 100,
    'anomaly_latch_ms': 300,
    'sessions': [1, 2, 3],
    'recognized_sids': ['0x10', '0x11', '0x22', '0x27', '0x28', '0x2E', '0x3E'],
    'comm_states': [0, 3],
    'tp_positive_sub': '0x00',
    'tp_suppress_sub': '0x80',
    'did_active_session': '0xF186',
    'did_session_setting': '0xF199',
    'dids': ['0xF186', '0xF199'],
    'rx_address': '0x7E0',
    'foreign_address': '0x7E8',
    'nrcs': {
        'service_not_supported': '0x11',
        'subfunction_not_supported': '0x12',
        'request_out_of_range': '0x31',
        'security_access_denied': '0x33',
        'invalid_key': '0x35',
        'service_not_supported_in_session': '0x7F',
    },
    'response_kinds': ['IDLE', 'SUPPRESSED', 'IGNORED', 'POSITIVE', 'NEGATIVE'],
    'domains': ['S3', 'TP', 'SUPP', 'ADDR', 'SESSION', 'SEC', 'STATE', 'CFG'],
}

SEED_CONTRACT: dict[str, str] = {
    'base_seed': '20261247',
    'seed_for_0': 'A1F58D30BDE687A9',
    'seed_for_1': '4A95BDD9A1C8F42C',
    'trial_seed_0_0': 'A1F58D30BDE687A9',
    'access_seed_sample': '70FB',
    'expected_key_sample': '2A5E',
    'did_sample_0': '01BA',
    'did_sample_1': '3FF8',
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {
        'name': 'default_read_session',
        'req': '0x22 F186 @default',
        'resp': '62 F1 86 01',
    },
    {'name': 'enter_extended', 'req': '0x10 0x03', 'resp': '50 03'},
    {
        'name': 'extended_read_session',
        'req': '0x22 F186 @extended',
        'resp': '62 F1 86 03',
    },
    {'name': 'tp_positive', 'req': '0x3E 0x00', 'resp': '7E 00'},
    {'name': 'tp_suppressed', 'req': '0x3E 0x80', 'resp': 'SUPPRESSED'},
    {'name': 'tp_invalid_sub', 'req': '0x3E 0x01', 'resp': '7F 3E 12'},
    {'name': 'tp_foreign_ignored', 'req': '0x3E 0x00 @0x7E8', 'resp': 'IGNORED'},
    {'name': 'unknown_sid_rejected', 'req': '0x99', 'resp': '7F 99 11'},
    {'name': 'session_invalid_sub', 'req': '0x10 0x04', 'resp': '7F 10 12'},
    {
        'name': 'programming_without_security',
        'req': '0x10 0x02 @locked',
        'resp': '7F 10 33',
    },
    {'name': 'sec_seed_sample', 'req': '0x27 0x01', 'resp': '67 01 70 FB'},
    {'name': 'sec_key_wrong', 'req': '0x27 0x02 key^1', 'resp': '7F 27 35'},
    {'name': 'sec_key_ok', 'req': '0x27 0x02 key', 'resp': '67 02'},
    {'name': 'programming_with_key', 'req': '0x10 0x02 @unlocked', 'resp': '50 02'},
    {
        'name': 'write_did_in_programming',
        'req': '0x2E F199 0x1234',
        'resp': '7F 2E 7F',
    },
    {'name': 'back_to_extended', 'req': '0x10 0x03', 'resp': '50 03'},
    {'name': 'comm_disable', 'req': '0x28 0x03', 'resp': '68 03'},
    {'name': 'comm_invalid_sub', 'req': '0x28 0x09', 'resp': '7F 28 12'},
    {'name': 'write_did_extended', 'req': '0x2E F199 0x1234', 'resp': '6E F1 99'},
    {'name': 'read_did_setting', 'req': '0x22 F199', 'resp': '62 F1 99 12 34'},
    {'name': 'read_unknown_did', 'req': '0x22 0x1234', 'resp': '7F 22 31'},
    {'name': 'ecu_reset', 'req': '0x11 0x01', 'resp': '51 01'},
    {
        'name': 'after_reset_read_session',
        'req': '0x22 F186 @after reset',
        'resp': '62 F1 86 01',
    },
    {'name': 'sec_seed_in_default', 'req': '0x27 0x01 @default', 'resp': '7F 27 7F'},
    {'name': 'comm_in_default', 'req': '0x28 0x00 @default', 'resp': '7F 28 7F'},
    {
        'name': 'write_did_in_default',
        'req': '0x2E F199 @default',
        'resp': '7F 2E 7F',
    },
    {'name': 'sec_seed_sample_hex', 'req': '0x27 0x01 seed bytes', 'resp': '70 FB'},
    {
        'name': 'timeout_not_yet_4900',
        'req': '0x22 F186 @4900',
        'resp': '62 F1 86 03',
    },
    {
        'name': 'timeout_at_5000_reverts',
        'req': '0x22 F186 @5000',
        'resp': '62 F1 86 01',
    },
    {
        'name': 'keepalive_tp_alive_9800',
        'req': '0x22 F186 @9800',
        'resp': '62 F1 86 03',
    },
    {
        'name': 'keepalive_tp_timeout_14800',
        'req': '0x22 F186 @14800',
        'resp': '62 F1 86 01',
    },
    {
        'name': 'suppressed_tp_alive_9800',
        'req': '0x22 F186 @9800',
        'resp': '62 F1 86 03',
    },
    {
        'name': 'timeout_clears_security',
        'req': '0x10 0x02 @5100',
        'resp': '7F 10 33',
    },
    {
        'name': 'timeout_clears_did',
        'req': '0x22 F199 @5100',
        'resp': '62 F1 99 00 00',
    },
    {
        'name': 'session_change_restarts_s3',
        'req': '0x22 F186 @5200',
        'resp': '62 F1 86 02',
    },
]

WILSON_CONTRACT: dict[str, list[float]] = {
    'zero_n600': [0.0, 0.6362],
    'zero_n200': [0.0, 1.8845],
    'full_n200': [98.1155, 100.0],
    'n180_n200': [85.0594, 93.433],
    'zero_n3800': [0.0, 0.101],
    'full_target': [99.863, 100.0],
    'zero_n3000': [0.0, 0.1279],
    'zero_n2800': [0.0, 0.137],
    'zero_n200_limit': [0.0, 1.8845],
}

NORMAL_CONTRACT: dict[str, Any] = {
    'trials_per_family': 200,
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'requests_total': 19800,
    'positive_total': 17600,
    'negative_total': 1200,
    'suppressed_total': 800,
    'ignored_total': 200,
    'timeouts_ref_total': 3400,
    'timeouts_flt_total': 3400,
    'resets_total': 3800,
    'session_changes_total': 4600,
    'tester_present_total': 2800,
    'jitter_samples_flt_total': 0,
    'checkpoints_total': 25000,
    'response_hist_total': {
        '50 02': 200,
        '50 03': 4400,
        '51 01': 3800,
        '62 F1 86 01': 800,
        '62 F1 86 03': 1800,
        '62 F1 99': 1200,
        '67 01': 1000,
        '67 02': 1000,
        '68 03': 800,
        '6E F1 99': 800,
        '7E 00': 1800,
        '7F 10 33': 600,
        '7F 27 35': 200,
        '7F 3E 12': 200,
        '7F 99 11': 200,
        'IGNORED': 200,
        'SUPPRESSED': 800,
    },
    'event_count_total': 0,
    'families': {
        'normal_full_flow': {
            'family': 'normal_full_flow',
            'label': '전체 흐름(16구간)',
            'trials': 200,
            'false_alarms': 0,
            'requests_total': 12800,
            'positive_total': 11000,
            'negative_total': 1000,
            'suppressed_total': 600,
            'ignored_total': 200,
            'timeouts_ref_total': 2200,
            'timeouts_flt_total': 2200,
            'resets_total': 2600,
            'session_changes_total': 3200,
            'tester_present_total': 1800,
            'jitter_samples_flt_total': 0,
            'checkpoints_total': 16400,
            'response_hist_total': {
                '50 02': 200,
                '50 03': 3000,
                '51 01': 2600,
                '62 F1 86 01': 400,
                '62 F1 86 03': 1200,
                '62 F1 99': 600,
                '67 01': 600,
                '67 02': 600,
                '68 03': 400,
                '6E F1 99': 400,
                '7E 00': 1000,
                '7F 10 33': 400,
                '7F 27 35': 200,
                '7F 3E 12': 200,
                '7F 99 11': 200,
                'IGNORED': 200,
                'SUPPRESSED': 600,
            },
            'requests_per_trial': {'min': 64.0, 'median': 64.0, 'max': 64.0},
            'event_count_total': 0,
            'phases': [
                'enter_extended',
                'timeout_revert',
                'tp_refresh_cycle',
                'suppress_response',
                'suppress_refresh_cycle',
                'invalid_tp_subfunction',
                'foreign_address_tp',
                'unknown_service_id',
                'nrc_then_idle',
                'session_change_reset_s3',
                'programming_without_security',
                'security_on_revert',
                'comm_control_on_revert',
                'did_on_revert',
                'short_timeout_config',
                'timer_jitter_tail',
            ],
        },
        'normal_session_lifecycle': {
            'family': 'normal_session_lifecycle',
            'label': '세션 진입·유지·만료 복귀(3구간)',
            'trials': 200,
            'false_alarms': 0,
            'requests_total': 3000,
            'positive_total': 2800,
            'negative_total': 0,
            'suppressed_total': 200,
            'ignored_total': 0,
            'timeouts_ref_total': 400,
            'timeouts_flt_total': 400,
            'resets_total': 200,
            'session_changes_total': 400,
            'tester_present_total': 800,
            'jitter_samples_flt_total': 0,
            'checkpoints_total': 3600,
            'response_hist_total': {
                '50 03': 400,
                '51 01': 200,
                '62 F1 86 01': 200,
                '62 F1 86 03': 400,
                '62 F1 99': 200,
                '67 01': 200,
                '67 02': 200,
                '68 03': 200,
                '6E F1 99': 200,
                '7E 00': 600,
                'SUPPRESSED': 200,
            },
            'requests_per_trial': {'min': 15.0, 'median': 15.0, 'max': 15.0},
            'event_count_total': 0,
            'phases': ['enter_extended', 'timeout_revert', 'tp_refresh_cycle'],
        },
        'normal_state_restore': {
            'family': 'normal_state_restore',
            'label': '보안·통신 제어·DID 상태 복귀(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'requests_total': 4000,
            'positive_total': 3800,
            'negative_total': 200,
            'suppressed_total': 0,
            'ignored_total': 0,
            'timeouts_ref_total': 800,
            'timeouts_flt_total': 800,
            'resets_total': 1000,
            'session_changes_total': 1000,
            'tester_present_total': 200,
            'jitter_samples_flt_total': 0,
            'checkpoints_total': 5000,
            'response_hist_total': {
                '50 03': 1000,
                '51 01': 1000,
                '62 F1 86 01': 200,
                '62 F1 86 03': 200,
                '62 F1 99': 400,
                '67 01': 200,
                '67 02': 200,
                '68 03': 200,
                '6E F1 99': 200,
                '7E 00': 200,
                '7F 10 33': 200,
            },
            'requests_per_trial': {'min': 20.0, 'median': 20.0, 'max': 20.0},
            'event_count_total': 0,
            'phases': [
                'security_on_revert',
                'comm_control_on_revert',
                'did_on_revert',
                'short_timeout_config',
                'timer_jitter_tail',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'timeout_does_not_revert_session': {
        'label': 'S3 만료 복귀 누락',
        'domain': 'S3',
        'family': 's3',
        'switch': 'timeout_does_not_revert_session',
        'description': (
            '6000 ms S3 만료 시 타이머만 정리하고 세션을 기본으로 되돌리지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['timeout_does_not_revert_session'],
        'expected_domains': ['S3'],
        'fault_start_ms': 6000,
        'fault_end_ms': 6200,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['S3'],
        'extra_reasons': [],
        'fault_counts_total': {'timeout_does_not_revert_session': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 6000,
        'detection_latency_ms': 0,
        'last_event_time_ms': 6100,
        'recovery_time_ms': {'min': 6400.0, 'median': 6400.0, 'max': 6400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '114eb0a7ff68932c',
    },
    'tester_present_not_refreshing': {
        'label': 'TesterPresent 타이머 재시작 누락',
        'domain': 'TP',
        'family': 'tp',
        'switch': 'tester_present_not_refreshing',
        'description': (
            '6400 ms TesterPresent(0x3E 0x00) 가 S3 타이머를 재시작하지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['tester_present_not_refreshing'],
        'expected_domains': ['TP'],
        'fault_start_ms': 6400,
        'fault_end_ms': 11400,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TP'],
        'extra_reasons': [],
        'fault_counts_total': {'tester_present_not_refreshing': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 11300,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 11300,
        'recovery_time_ms': {'min': 11600.0, 'median': 11600.0, 'max': 11600.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'suppress_bit_sends_response': {
        'label': '억제 비트 응답 송출',
        'domain': 'SUPP',
        'family': 'tp',
        'switch': 'suppress_bit_sends_response',
        'description': (
            '11600 ms TesterPresent(0x3E 0x80) 억제 비트에도 정상 응답 송출'
        ),
        'limitation': False,
        'expected_reasons': ['suppress_bit_sends_response'],
        'expected_domains': ['SUPP'],
        'fault_start_ms': 11600,
        'fault_end_ms': 11700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SUPP'],
        'extra_reasons': [],
        'fault_counts_total': {'suppress_bit_sends_response': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 11600,
        'detection_latency_ms': 0,
        'last_event_time_ms': 11600,
        'recovery_time_ms': {'min': 11900.0, 'median': 11900.0, 'max': 11900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'suppress_bit_not_refreshing': {
        'label': '억제 비트 타이머 재시작 누락',
        'domain': 'SUPP',
        'family': 'tp',
        'switch': 'suppress_bit_not_refreshing',
        'description': (
            '12000 ms TesterPresent(0x3E 0x80) 가 S3 타이머를 재시작하지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['suppress_bit_not_refreshing'],
        'expected_domains': ['SUPP'],
        'fault_start_ms': 12000,
        'fault_end_ms': 17000,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SUPP'],
        'extra_reasons': [],
        'fault_counts_total': {'suppress_bit_not_refreshing': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 16900,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 16900,
        'recovery_time_ms': {'min': 17200.0, 'median': 17200.0, 'max': 17200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'invalid_tp_subfunction_accepted': {
        'label': '잘못된 TesterPresent 하위 기능 수용',
        'domain': 'TP',
        'family': 'tp',
        'switch': 'invalid_tp_subfunction_accepted',
        'description': '17200 ms TesterPresent(0x3E 0x01) 를 NRC 0x12 대신 수용',
        'limitation': False,
        'expected_reasons': ['invalid_tp_subfunction_accepted'],
        'expected_domains': ['TP'],
        'fault_start_ms': 17200,
        'fault_end_ms': 17300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['TP'],
        'extra_reasons': [],
        'fault_counts_total': {'invalid_tp_subfunction_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 17200,
        'detection_latency_ms': 0,
        'last_event_time_ms': 17200,
        'recovery_time_ms': {'min': 17500.0, 'median': 17500.0, 'max': 17500.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'foreign_address_tp_refreshes': {
        'label': '외부 주소 TesterPresent 로 연장',
        'domain': 'ADDR',
        'family': 'addr',
        'switch': 'foreign_address_tp_refreshes',
        'description': '17600 ms 다른 주소(0x7E8) 의 TesterPresent 가 S3 를 재시작',
        'limitation': False,
        'expected_reasons': ['foreign_address_tp_refreshes'],
        'expected_domains': ['ADDR'],
        'fault_start_ms': 17600,
        'fault_end_ms': 22600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['ADDR'],
        'extra_reasons': [],
        'fault_counts_total': {'foreign_address_tp_refreshes': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 22500,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 22500,
        'recovery_time_ms': {'min': 22800.0, 'median': 22800.0, 'max': 22800.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'unknown_service_refreshes_s3': {
        'label': '미지 서비스 ID 가 타이머 연장',
        'domain': 'S3',
        'family': 's3',
        'switch': 'unknown_service_refreshes_s3',
        'description': '22900 ms 미지 서비스 0x99(NRC 0x11) 가 S3 타이머를 재시작',
        'limitation': False,
        'expected_reasons': ['unknown_service_refreshes_s3'],
        'expected_domains': ['S3'],
        'fault_start_ms': 22900,
        'fault_end_ms': 27900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['S3'],
        'extra_reasons': [],
        'fault_counts_total': {'unknown_service_refreshes_s3': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 27800,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 27800,
        'recovery_time_ms': {'min': 28100.0, 'median': 28100.0, 'max': 28100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'nrc_does_not_refresh_s3': {
        'label': '부정 응답이 타이머 재시작 누락',
        'domain': 'S3',
        'family': 's3',
        'switch': 'nrc_does_not_refresh_s3',
        'description': (
            '28200 ms NRC 0x35 응답을 받은 요청이 S3 타이머를 재시작하지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['nrc_does_not_refresh_s3'],
        'expected_domains': ['S3'],
        'fault_start_ms': 28200,
        'fault_end_ms': 33200,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['S3'],
        'extra_reasons': [],
        'fault_counts_total': {'nrc_does_not_refresh_s3': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 33100,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 33100,
        'recovery_time_ms': {'min': 33400.0, 'median': 33400.0, 'max': 33400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'session_change_not_restarting_s3': {
        'label': '세션 전환이 타이머 재시작 누락',
        'domain': 'SESSION',
        'family': 'session',
        'switch': 'session_change_not_restarting_s3',
        'description': (
            '33800 ms 확장에서 프로그래밍 세션 전환이 S3 를 재시작하지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['session_change_not_restarting_s3'],
        'expected_domains': ['SESSION'],
        'fault_start_ms': 33800,
        'fault_end_ms': 38800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SESSION'],
        'extra_reasons': [],
        'fault_counts_total': {'session_change_not_restarting_s3': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 38700,
        'detection_latency_ms': 4900,
        'last_event_time_ms': 38700,
        'recovery_time_ms': {'min': 39000.0, 'median': 39000.0, 'max': 39000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'programming_without_security_allowed': {
        'label': '보안 해제 없이 프로그래밍 진입',
        'domain': 'SESSION',
        'family': 'session',
        'switch': 'programming_without_security_allowed',
        'description': '39100 ms 보안 잠금 상태에서 0x10 0x02 를 NRC 0x33 대신 수용',
        'limitation': False,
        'expected_reasons': ['programming_without_security_allowed'],
        'expected_domains': ['SESSION'],
        'fault_start_ms': 39100,
        'fault_end_ms': 39300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SESSION'],
        'extra_reasons': [],
        'fault_counts_total': {'programming_without_security_allowed': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 39100,
        'detection_latency_ms': 0,
        'last_event_time_ms': 39200,
        'recovery_time_ms': {'min': 39500.0, 'median': 39500.0, 'max': 39500.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '114eb0a7ff68932c',
    },
    'security_not_locked_on_timeout': {
        'label': 'S3 만료 후 보안 잠금 누락',
        'domain': 'SEC',
        'family': 'restore',
        'switch': 'security_not_locked_on_timeout',
        'description': (
            '44600 ms S3 만료 시 세션만 기본으로 되돌리고 보안 레벨을 유지'
        ),
        'limitation': False,
        'expected_reasons': ['security_not_locked_on_timeout'],
        'expected_domains': ['SEC'],
        'fault_start_ms': 44600,
        'fault_end_ms': 44800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SEC'],
        'extra_reasons': [],
        'fault_counts_total': {'security_not_locked_on_timeout': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 44600,
        'detection_latency_ms': 0,
        'last_event_time_ms': 44700,
        'recovery_time_ms': {'min': 45000.0, 'median': 45000.0, 'max': 45000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '114eb0a7ff68932c',
    },
    'comm_control_not_restored_on_timeout': {
        'label': 'S3 만료 후 통신 제어 복원 누락',
        'domain': 'STATE',
        'family': 'restore',
        'switch': 'comm_control_not_restored_on_timeout',
        'description': '50000 ms S3 만료 시 통신 제어를 NORMAL 로 복원하지 않음',
        'limitation': False,
        'expected_reasons': ['comm_control_not_restored_on_timeout'],
        'expected_domains': ['STATE'],
        'fault_start_ms': 50000,
        'fault_end_ms': 50200,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'fault_counts_total': {'comm_control_not_restored_on_timeout': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 50000,
        'detection_latency_ms': 0,
        'last_event_time_ms': 50100,
        'recovery_time_ms': {'min': 50400.0, 'median': 50400.0, 'max': 50400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '114eb0a7ff68932c',
    },
    'session_did_not_restored_on_timeout': {
        'label': 'S3 만료 후 세션 DID 복원 누락',
        'domain': 'STATE',
        'family': 'restore',
        'switch': 'session_did_not_restored_on_timeout',
        'description': (
            '55400 ms S3 만료 시 세션 DID(F199) 를 기본값 0000 으로 되돌리지 않음'
        ),
        'limitation': False,
        'expected_reasons': ['session_did_not_restored_on_timeout'],
        'expected_domains': ['STATE'],
        'fault_start_ms': 55400,
        'fault_end_ms': 55600,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['STATE'],
        'extra_reasons': [],
        'fault_counts_total': {'session_did_not_restored_on_timeout': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 55400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 55500,
        'recovery_time_ms': {'min': 55800.0, 'median': 55800.0, 'max': 55800.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '114eb0a7ff68932c',
    },
    's3_timeout_short_config': {
        'label': 'S3 타임아웃 4,000 ms 단축 설정',
        'domain': 'CFG',
        'family': 'config',
        'switch': 's3_timeout_short_config',
        'description': '55700 ms 에 시작한 S3 타이머가 4,000 ms 로 단축돼 먼저 만료',
        'limitation': False,
        'expected_reasons': ['s3_timeout_short_config'],
        'expected_domains': ['CFG'],
        'fault_start_ms': 55700,
        'fault_end_ms': 59800,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CFG'],
        'extra_reasons': [],
        'fault_counts_total': {'s3_timeout_short_config': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 59700,
        'detection_latency_ms': 4000,
        'last_event_time_ms': 59700,
        'recovery_time_ms': {'min': 60700.0, 'median': 60700.0, 'max': 60700.0},
        'recovery_latency_ms': {'min': 1000.0, 'median': 1000.0, 'max': 1000.0},
        'blast_radius': 1,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 0,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '5ce825a1299ebee7',
    },
    'timer_jitter_unobservable': {
        'label': '타이머 지터 보정 관측 불가(한계)',
        'domain': 'S3',
        'family': 'limitation',
        'switch': 'timer_jitter_unobservable',
        'description': (
            '전 구간 타이머 지터 보정 샘플 적재 — 관측 상태·응답 변화 없음'
        ),
        'limitation': True,
        'expected_reasons': [],
        'expected_domains': [],
        'fault_start_ms': 0,
        'fault_end_ms': 62000,
        'trials': 200,
        'detected': 0,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': [],
        'extra_reasons': [],
        'fault_counts_total': {},
        'event_count_total': 0,
        'event_count_per_trial': {'min': 0.0, 'median': 0.0, 'max': 0.0},
        'first_detection_time_ms': None,
        'detection_latency_ms': None,
        'last_event_time_ms': None,
        'recovery_time_ms': None,
        'recovery_latency_ms': None,
        'blast_radius': 0,
        'requests': 12800,
        'positive': 11000,
        'negative': 1000,
        'suppressed': 600,
        'ignored': 200,
        'response_hist': {
            '50 02': 200,
            '50 03': 3000,
            '51 01': 2600,
            '62 F1 86 01': 400,
            '62 F1 86 03': 1200,
            '62 F1 99': 600,
            '67 01': 600,
            '67 02': 600,
            '68 03': 400,
            '6E F1 99': 400,
            '7E 00': 1000,
            '7F 10 33': 400,
            '7F 27 35': 200,
            '7F 3E 12': 200,
            '7F 99 11': 200,
            'IGNORED': 200,
            'SUPPRESSED': 600,
        },
        'timeouts_ref': 2200,
        'timeouts_flt': 2200,
        'resets': 2600,
        'session_changes': 3200,
        'tester_present': 1800,
        'jitter_samples_flt': 10400,
        'checkpoints_total': 16400,
        'checkpoints_per_trial': {'min': 82.0, 'median': 82.0, 'max': 82.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': '587c7f3ee6d5e122',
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
    'requests': 192000,
    'positive': 165000,
    'negative': 15000,
    'suppressed': 9000,
    'ignored': 3000,
    'fault_events': 3800,
    'timeouts_ref': 33000,
    'timeouts_flt': 33000,
    'resets': 39000,
    'session_changes': 48000,
    'tester_present': 27000,
    'jitter_samples_flt': 10400,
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
    'scenario': 'tester_present_not_refreshing',
    'seed': 13292015409244912228,
    'first_phase': 'enter_extended',
    'first_req': 'SES -> ref=50 03 flt=50 03',
    'first_fault': 'tester_present_not_refreshing',
    'event_count': 99,
    'kinds': {'fault': 1, 'phase': 16, 'step': 82},
    'fault_events': 1,
    'first_event_time_ms': 11300,
    'recovery_time_ms': 11600,
    'recovery_latency_ms': 300,
    'state_digest_end': '5ce825a1299ebee7',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'tester_present_not_refreshing',
    'seed': 13292015409244912228,
    'digest_a': '5ce825a1299ebee7',
    'digest_b': '5ce825a1299ebee7',
    'match': True,
}

TRACE_EVENT_COUNT: int = 99

TRACE_SEED: int = 13292015409244912228

SCENARIO_DIGESTS: dict[str, str] = {
    'timeout_does_not_revert_session': '114eb0a7ff68932c',
    'tester_present_not_refreshing': '5ce825a1299ebee7',
    'suppress_bit_sends_response': '5ce825a1299ebee7',
    'suppress_bit_not_refreshing': '5ce825a1299ebee7',
    'invalid_tp_subfunction_accepted': '5ce825a1299ebee7',
    'foreign_address_tp_refreshes': '5ce825a1299ebee7',
    'unknown_service_refreshes_s3': '5ce825a1299ebee7',
    'nrc_does_not_refresh_s3': '5ce825a1299ebee7',
    'session_change_not_restarting_s3': '5ce825a1299ebee7',
    'programming_without_security_allowed': '114eb0a7ff68932c',
    'security_not_locked_on_timeout': '114eb0a7ff68932c',
    'comm_control_not_restored_on_timeout': '114eb0a7ff68932c',
    'session_did_not_restored_on_timeout': '114eb0a7ff68932c',
    's3_timeout_short_config': '5ce825a1299ebee7',
    'timer_jitter_unobservable': '587c7f3ee6d5e122',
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
    _add(
        checks,
        group,
        prefix,
        f"{prefix} 계약",
        expected,
        actual,
    )


# ── 모델 벡터 ────────────────────────────────────────────────────────────────


def _model_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "model"
    vec = run["vectors"]
    _leaf_checks(checks, group, "policy", POLICY_CONTRACT, vec["policy"])
    _leaf_checks(checks, group, "seeds", SEED_CONTRACT, vec["seeds"])
    _leaf_checks(checks, group, "probes", PROBE_CONTRACT, vec["probe_vectors"])
    _leaf_checks(checks, group, "wilson", WILSON_CONTRACT, vec["wilson"])

    sv = access_seed(seed_for(BASE_SEED, 0))
    _add(
        checks,
        group,
        "model.access_seed_deterministic",
        "access_seed 결정론",
        access_seed(seed_for(BASE_SEED, 0)),
        sv,
    )
    _add(
        checks,
        group,
        "model.access_seed_nonzero",
        "access_seed 0 회피",
        True,
        sv != 0,
    )
    _add(
        checks,
        group,
        "model.expected_key_xor",
        "expected_key = seed XOR 0x5AA5",
        (sv ^ 0x5AA5) & 0xFFFF,
        expected_key(sv),
    )
    _add(
        checks,
        group,
        "model.did_value_deterministic",
        "did_value_for 결정론 · 0 회피",
        True,
        did_value_for(seed_for(BASE_SEED, 0), 0) != 0,
    )
    _add(
        checks,
        group,
        "model.did_slot_distinct",
        "DID 슬롯 0/1 값 다름",
        True,
        did_value_for(seed_for(BASE_SEED, 0), 0)
        != did_value_for(seed_for(BASE_SEED, 0), 1),
    )
    _add(
        checks,
        group,
        "model.s3_timeout",
        "S3 타임아웃 5,000 ms",
        5000,
        S3_TIMEOUT_MS,
    )
    _add(
        checks,
        group,
        "model.s3_timeout_short",
        "S3 단축 설정 4,000 ms",
        4000,
        S3_TIMEOUT_SHORT_MS,
    )
    _add(checks, group, "model.step_ms", "스텝 100 ms", 100, STEP_MS)
    _add(
        checks,
        group,
        "model.latch_ms",
        "이상 래치 300 ms",
        300,
        ANOMALY_LATCH_MS,
    )
    _add(
        checks,
        group,
        "model.response_kinds",
        "응답 대분류 5종",
        RESPONSE_KINDS,
        tuple(
            response_kind(resp)
            for resp in (
                MD.RESP_IDLE,
                MD.RESP_SUPPRESSED,
                MD.RESP_IGNORED,
                "50 03",
                "7F 10 33",
            )
        ),
    )
    _add(
        checks,
        group,
        "model.negative_format",
        "부정 응답 형식 7F SID NRC",
        "7F 10 33",
        negative(0x10, 0x33),
    )
    _add(
        checks,
        group,
        "model.domains",
        "도메인 8종",
        8,
        len(DOMAIN_ORDER),
    )
    _add(
        checks,
        group,
        "model.fault_switches",
        "결함 스위치 15종",
        len(FAULT_SWITCHES),
        len(set(FAULT_SWITCHES)),
    )
    _add(
        checks,
        group,
        "model.fault_domains",
        "탐지 대상 시나리오 14종에 도메인 매핑",
        EXPECTED_TARGETS,
        len(FAULT_DOMAINS),
    )
    _add(
        checks,
        group,
        "model.scenario_order",
        "시나리오 순서 15종",
        len(SCENARIO_ORDER),
        len(set(SCENARIO_ORDER)),
    )
    _add(
        checks,
        group,
        "model.limitation_last",
        "의도된 한계가 마지막 시나리오",
        LIMITATION_KEY,
        SCENARIO_ORDER[-1],
    )
    _add(
        checks,
        group,
        "model.seed_for_0",
        "seed_for(BASE,0)",
        SEED_CONTRACT["seed_for_0"],
        f"{seed_for(BASE_SEED, 0):016X}",
    )
    _add(
        checks,
        group,
        "model.seed_for_1",
        "seed_for(BASE,1)",
        SEED_CONTRACT["seed_for_1"],
        f"{seed_for(BASE_SEED, 1):016X}",
    )

    # 모델 직접 실행 — 기본 세션 읽기 · 확장 진입 · TesterPresent · 만료
    srv = ServerState()
    r_default = srv.process(
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 0, sv
    )
    _add(
        checks,
        group,
        "model.probe_default_session",
        "기본 세션 읽기 62 F1 86 01",
        "62 F1 86 01",
        r_default,
    )
    r_enter = srv.process(
        Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 100, sv
    )
    _add(
        checks,
        group,
        "model.probe_enter_extended",
        "확장 세션 진입 50 03",
        "50 03",
        r_enter,
    )
    r_tp = srv.process(Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 200, sv)
    _add(
        checks,
        group,
        "model.probe_tp_positive",
        "TesterPresent 0x3E 0x00 → 7E 00",
        "7E 00",
        r_tp,
    )
    r_supp = srv.process(Request(MD.REQ_TP, sub=TP_SUB_SUPPRESS), 300, sv)
    _add(
        checks,
        group,
        "model.probe_tp_suppressed",
        "TesterPresent 0x3E 0x80 → 응답 억제",
        MD.RESP_SUPPRESSED,
        r_supp,
    )
    r_bad_tp = srv.process(Request(MD.REQ_TP, sub=0x01), 400, sv)
    _add(
        checks,
        group,
        "model.probe_tp_invalid_sub",
        "잘못된 TesterPresent 하위 기능 → NRC 0x12",
        "7F 3E 12",
        r_bad_tp,
    )
    r_foreign = srv.process(
        Request(MD.REQ_TP_FOREIGN, address=MD.FOREIGN_ADDRESS), 500, sv
    )
    _add(
        checks,
        group,
        "model.probe_foreign_ignored",
        "외부 주소 TesterPresent → IGNORED",
        MD.RESP_IGNORED,
        r_foreign,
    )
    r_prog_locked = srv.process(
        Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 600, sv
    )
    _add(
        checks,
        group,
        "model.probe_programming_locked",
        "보안 잠금 상태 0x10 0x02 → NRC 0x33",
        "7F 10 33",
        r_prog_locked,
    )
    r_seed = srv.process(Request(MD.REQ_SEC_SEED), 700, sv)
    seed_hi = (sv >> 8) & 0xFF
    seed_lo = sv & 0xFF
    _add(
        checks,
        group,
        "model.probe_sec_seed",
        "SecurityAccess 시드 응답 67 01 시드",
        f"67 01 {seed_hi:02X} {seed_lo:02X}",
        r_seed,
    )
    r_key_ok = srv.process(
        Request(MD.REQ_SEC_KEY, data=expected_key(sv)), 800, sv
    )
    _add(
        checks,
        group,
        "model.probe_sec_key_ok",
        "올바른 키 → 67 02",
        "67 02",
        r_key_ok,
    )
    r_prog = srv.process(
        Request(MD.REQ_SESSION, sub=SESSION_PROGRAMMING), 900, sv
    )
    _add(
        checks,
        group,
        "model.probe_programming_unlocked",
        "보안 해제 후 0x10 0x02 → 50 02",
        "50 02",
        r_prog,
    )
    r_comm = srv.process(
        Request(MD.REQ_COMM, sub=COMM_DISABLE_RX_TX), 1000, sv
    )
    _add(
        checks,
        group,
        "model.probe_comm_disable",
        "CommunicationControl 0x28 0x03 → 68 03",
        "68 03",
        r_comm,
    )
    r_reset = srv.process(Request(MD.REQ_ECU_RESET), 1100, sv)
    _add(
        checks,
        group,
        "model.probe_ecu_reset",
        "ECUReset 0x11 0x01 → 51 01",
        "51 01",
        r_reset,
    )
    _add(
        checks,
        group,
        "model.reset_state",
        "ECUReset 뒤 상태 = 기본",
        (1, 0, 0, 0, False),
        srv.view(),
    )

    t_rx = ServerState()
    t_rx.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    r_4900 = t_rx.process(
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 4900, sv
    )
    _add(
        checks,
        group,
        "model.timeout_not_yet_4900",
        "4,900 ms 에는 확장 세션 유지",
        "62 F1 86 03",
        r_4900,
    )
    t_exp = ServerState()
    t_exp.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    r_5000 = t_exp.process(
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 5000, sv
    )
    _add(
        checks,
        group,
        "model.timeout_at_5000",
        "5,000 ms 만료 시 기본 세션 복귀",
        "62 F1 86 01",
        r_5000,
    )
    _add(
        checks,
        group,
        "model.timeout_revert_count",
        "만료 복귀 1회",
        1,
        t_exp.revert_count,
    )
    t_keep = ServerState()
    t_keep.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    t_keep.process(Request(MD.REQ_TP, sub=TP_SUB_POSITIVE), 4900, sv)
    r_keep = t_keep.process(
        Request(MD.REQ_READ, data=DID_ACTIVE_SESSION), 9800, sv
    )
    _add(
        checks,
        group,
        "model.tp_keeps_alive",
        "4,900 ms TesterPresent 뒤 9,800 ms 세션 유지",
        "62 F1 86 03",
        r_keep,
    )
    t_did = ServerState()
    t_did.process(Request(MD.REQ_SESSION, sub=SESSION_EXTENDED), 0, sv)
    t_did.process(Request(MD.REQ_WRITE_DID, data=0x1234), 100, sv)
    r_did = t_did.process(
        Request(MD.REQ_READ, data=DID_SESSION_SETTING), 5100, sv
    )
    _add(
        checks,
        group,
        "model.timeout_resets_did",
        "만료 뒤 세션 DID 0000 복원",
        "62 F1 99 00 00",
        r_did,
    )

    for name, (succ, total) in {
        "zero_n600": (0, 600),
        "zero_n200": (0, 200),
        "full_n200": (200, 200),
        "n180_n200": (180, 200),
        "zero_n3000": (0, 3000),
        "zero_n2800": (0, 2800),
        "zero_n3800": (0, 3800),
    }.items():
        _add(
            checks,
            group,
            f"model.wilson.{name}",
            f"Wilson 재계산 {name}",
            list(wilson_interval_pct(succ, total)),
            vec["wilson"][name],
        )
    _add(
        checks,
        group,
        "model.wilson.full_target",
        "Wilson 재계산 full_target",
        list(
            wilson_interval_pct(
                int(run["totals"]["detected"]),
                int(run["totals"]["target_trials"]),
            )
        ),
        vec["wilson"]["full_target"],
    )

    probe_names = {row["name"] for row in vec["probe_vectors"]}
    for required in (
        "default_read_session",
        "enter_extended",
        "tp_positive",
        "tp_suppressed",
        "tp_invalid_sub",
        "tp_foreign_ignored",
        "unknown_sid_rejected",
        "programming_without_security",
        "sec_seed_sample",
        "sec_key_ok",
        "comm_disable",
        "timeout_at_5000_reverts",
        "timeout_not_yet_4900",
        "keepalive_tp_alive_9800",
        "suppressed_tp_alive_9800",
        "timeout_clears_security",
        "timeout_clears_did",
        "session_change_restarts_s3",
    ):
        _add(
            checks,
            group,
            f"model.probe.{required}",
            f"프로브 {required} 존재",
            True,
            required in probe_names,
        )


# ── 정상 흐름 ────────────────────────────────────────────────────────────────


def _normal_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "normal"
    n = run["normal"]
    _leaf_checks(checks, group, "normal", NORMAL_CONTRACT, n)
    _add(
        checks,
        group,
        "normal.trials_total_600",
        "정상 3갈래 × 200회 = 600",
        EXPECTED_NORMAL_TRIALS,
        n["trials"],
    )
    _add(
        checks,
        group,
        "normal.false_alarms_zero",
        "정상 오탐 0/600",
        0,
        n["false_alarms"],
    )
    _add(
        checks,
        group,
        "normal.fpr_zero",
        "정상 오탐률 0.0 %",
        0.0,
        n["false_positive_rate_pct"],
    )
    _add(
        checks,
        group,
        "normal.wilson_recomputed",
        "정상 오탐 Wilson 상한 재계산",
        wilson_interval_pct(0, EXPECTED_NORMAL_TRIALS)[1],
        n["wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "normal.events_zero",
        "정상 감독 이벤트 0",
        0,
        n["event_count_total"],
    )
    _add(
        checks,
        group,
        "normal.jitter_zero",
        "정상 지터 샘플 0",
        0,
        n["jitter_samples_flt_total"],
    )
    _add(
        checks,
        group,
        "normal.family_count",
        "정상 갈래 3개",
        3,
        len(n["families"]),
    )
    for family in M.NORMAL_FAMILIES:
        fam = n["families"][family]
        _add(
            checks,
            group,
            f"normal.{family}.trials",
            f"{family} 시행 200",
            EXPECTED_TRIALS,
            fam["trials"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.false_alarms",
            f"{family} 오탐 0",
            0,
            fam["false_alarms"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.events",
            f"{family} 이벤트 0",
            0,
            fam["event_count_total"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.phases",
            f"{family} 구간 목록",
            list(M.NORMAL_PHASES[family]),
            fam["phases"],
        )
        per = fam["requests_per_trial"]
        _add(
            checks,
            group,
            f"normal.{family}.requests_uniform",
            f"{family} 시행당 요청 수 일정",
            True,
            per["min"] == per["median"] == per["max"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.timeouts_equal",
            f"{family} 기준·결함 만료 수 동일",
            fam["timeouts_ref_total"],
            fam["timeouts_flt_total"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.response_kinds_sum",
            f"{family} 응답 대분류 합 = 요청 수",
            fam["requests_total"],
            fam["positive_total"]
            + fam["negative_total"]
            + fam["suppressed_total"]
            + fam["ignored_total"],
        )


# ── 시나리오 ─────────────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    step_times = {step.t_ms for step in M._BASE_SCHEDULE.steps}
    for key in SCENARIO_ORDER:
        s = run["scenarios"][key]
        trials = int(s["trials"])
        _add(
            checks,
            group,
            f"scenario.{key}.trials",
            f"{key} 시행 200",
            EXPECTED_TRIALS,
            trials,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.control_trials",
            f"{key} 대조 시행 200",
            EXPECTED_TRIALS,
            s["control_trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.control_false_alarms",
            f"{key} 같은 시드 대조 오탐 0",
            0,
            s["control_false_alarms"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.extra_reasons",
            f"{key} 예상 밖 사유 없음",
            [],
            s["extra_reasons"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovered",
            f"{key} 복구 전 시행",
            trials,
            s["recovered"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.converged_end",
            f"{key} 종료 상태 수렴",
            True,
            s["state_converged_end"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.out_of_window",
            f"{key} 결함 창 밖 이벤트 0",
            0,
            s["out_of_window_false_alarm_trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.checkpoints",
            f"{key} 체크포인트 = 82 × 200",
            EXPECTED_SCHEDULE_STEPS * EXPECTED_TRIALS,
            s["checkpoints_total"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.start_is_step",
            f"{key} 결함 시작 시각이 스텝 시각",
            True,
            int(s["fault_start_ms"]) in step_times,
        )
        expected_events = EVENTS_PER_TRIAL[key]
        _add(
            checks,
            group,
            f"scenario.{key}.events_per_trial",
            f"{key} 시행당 이벤트 {expected_events}",
            expected_events * trials,
            s["event_count_total"],
        )
        per = s["event_count_per_trial"]
        if expected_events > 0:
            _add(
                checks,
                group,
                f"scenario.{key}.events_uniform",
                f"{key} 시행당 이벤트 일정",
                True,
                per["min"] == per["median"] == per["max"],
            )
        if key == LIMITATION_KEY:
            _add(
                checks,
                group,
                f"scenario.{key}.detected_zero",
                "한계 시나리오 탐지 0/200",
                0,
                s["detected"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.expected_reasons_empty",
                "한계 시나리오 기대 사유 없음",
                [],
                s["expected_reasons"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.domains_empty",
                "한계 시나리오 영향 도메인 없음",
                [],
                s["affected_domains"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.fault_counts_empty",
                "한계 시나리오 사유 집계 없음",
                {},
                s["fault_counts_total"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.jitter_samples",
                "한계 지터 샘플 52 × 200",
                EXPECTED_JITTER_PER_TRIAL * EXPECTED_TRIALS,
                s["jitter_samples_flt"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.first_detection_none",
                "한계 첫 탐지 없음",
                None,
                s["first_detection_time_ms"],
            )
            continue
        _add(
            checks,
            group,
            f"scenario.{key}.detected",
            f"{key} 탐지 200/200",
            trials,
            s["detected"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.isolated",
            f"{key} 격리 200/200",
            trials,
            s["isolated"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.expected_reasons",
            f"{key} 기대 사유 = 자기 자신",
            [key],
            s["expected_reasons"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.affected_domains",
            f"{key} 영향 도메인 = 단일",
            s["expected_domains"],
            s["affected_domains"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.blast_radius",
            f"{key} 폭발 반경 1",
            1,
            s["blast_radius"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.fault_counts_keys",
            f"{key} 사유 집계 키 = 자기 자신",
            [key],
            sorted(s["fault_counts_total"].keys()),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.fault_counts_value",
            f"{key} 사유 집계 = 이벤트 수",
            s["event_count_total"],
            s["fault_counts_total"][key],
        )
        first = s["first_detection_time_ms"]
        last = s["last_event_time_ms"]
        _add(
            checks,
            group,
            f"scenario.{key}.first_detection_step",
            f"{key} 첫 탐지 시각이 스텝 시각",
            True,
            first in step_times,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.first_after_start",
            f"{key} 첫 탐지 ≥ 결함 시작",
            True,
            int(first) >= int(s["fault_start_ms"]),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.detection_latency",
            f"{key} 탐지 지연 = 첫 탐지 − 시작",
            int(first) - int(s["fault_start_ms"]),
            s["detection_latency_ms"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.last_ge_first",
            f"{key} 마지막 이벤트 ≥ 첫 탐지",
            True,
            int(last) >= int(first),
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovery_ge_latch",
            f"{key} 복구 시각 ≥ 마지막 이벤트 + 300 ms",
            True,
            int(s["recovery_time_ms"]["median"])
            >= int(last) + ANOMALY_LATCH_MS,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovery_latency",
            f"{key} 복구 지연 = 복구 시각 − 마지막 이벤트",
            int(s["recovery_time_ms"]["median"])
            - int(s["last_event_time_ms"]),
            s["recovery_latency_ms"]["median"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.recovery_before_end",
            f"{key} 복구 시각 < 62,000 ms",
            True,
            int(s["recovery_time_ms"]["median"]) < M.END_MS,
        )
        _add(
            checks,
            group,
            f"scenario.{key}.response_kinds_sum",
            f"{key} 응답 대분류 합 = 요청 수",
            s["requests"],
            s["positive"]
            + s["negative"]
            + s["suppressed"]
            + s["ignored"],
        )

    t = run["totals"]
    _add(
        checks,
        group,
        "totals.target_scenarios",
        "탐지 대상 14종",
        EXPECTED_TARGETS,
        t["target_scenarios"],
    )
    _add(
        checks,
        group,
        "totals.limitation_scenarios",
        "의도된 한계 1종",
        EXPECTED_LIMITS,
        t["limitation_scenarios"],
    )
    _add(
        checks,
        group,
        "totals.target_trials",
        "탐지 대상 시행 2,800",
        EXPECTED_TARGET_TRIALS,
        t["target_trials"],
    )
    _add(
        checks,
        group,
        "totals.detected_full",
        "탐지 2,800/2,800",
        EXPECTED_TARGET_TRIALS,
        t["detected"],
    )
    _add(
        checks,
        group,
        "totals.detection_rate",
        "탐지율 100.0 %",
        100.0,
        t["detection_rate_pct"],
    )
    _add(
        checks,
        group,
        "totals.wilson_lower",
        "탐지 Wilson 하한 재계산",
        wilson_interval_pct(
            int(t["detected"]), int(t["target_trials"])
        )[0],
        t["wilson95_lower_pct"],
    )
    _add(
        checks,
        group,
        "totals.isolated_all",
        "격리·복구 3,000/3,000",
        EXPECTED_ALL_SCENARIO_TRIALS,
        t["isolated"],
    )
    _add(
        checks,
        group,
        "totals.recovered_all",
        "복구 3,000/3,000",
        EXPECTED_ALL_SCENARIO_TRIALS,
        t["recovered"],
    )
    _add(
        checks,
        group,
        "totals.limitation_zero",
        "한계 0/200",
        0,
        t["limitation_detected"],
    )
    _add(
        checks,
        group,
        "totals.limitation_wilson",
        "한계 Wilson 상한 재계산",
        wilson_interval_pct(0, EXPECTED_TRIALS)[1],
        t["limitation_wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "totals.control_zero",
        "같은 시드 대조 오탐 0/3,000",
        0,
        t["control_false_alarms"],
    )
    _add(
        checks,
        group,
        "totals.control_wilson",
        "대조 Wilson 상한 재계산",
        wilson_upper_pct_of(0, EXPECTED_CONTROL_TRIALS),
        t["control_wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "totals.normal_zero",
        "정상 오탐 0/600",
        0,
        t["normal_false_alarms"],
    )
    _add(
        checks,
        group,
        "totals.normal_trials",
        "정상 시행 600",
        EXPECTED_NORMAL_TRIALS,
        t["normal_trials"],
    )
    _add(
        checks,
        group,
        "totals.normal_wilson",
        "정상 Wilson 상한 재계산",
        wilson_interval_pct(0, EXPECTED_NORMAL_TRIALS)[1],
        t["normal_wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "totals.fault_events",
        "결함 이벤트 3,800",
        3800,
        t["fault_events"],
    )
    _add(
        checks,
        group,
        "totals.requests",
        "요청 192,000",
        192000,
        t["requests"],
    )
    _add(
        checks,
        group,
        "totals.response_kinds_sum",
        "응답 대분류 합 = 요청 수",
        t["requests"],
        t["positive"] + t["negative"] + t["suppressed"] + t["ignored"],
    )
    _add(
        checks,
        group,
        "totals.timeouts_equal",
        "기준·결함 만료 수 동일(33,000)",
        t["timeouts_ref"],
        t["timeouts_flt"],
    )
    _add(
        checks,
        group,
        "totals.timeouts",
        "만료 33,000",
        33000,
        t["timeouts_ref"],
    )
    _add(
        checks,
        group,
        "totals.resets",
        "ECUReset 39,000",
        39000,
        t["resets"],
    )
    _add(
        checks,
        group,
        "totals.session_changes",
        "세션 전환 48,000",
        48000,
        t["session_changes"],
    )
    _add(
        checks,
        group,
        "totals.tester_present",
        "TesterPresent 27,000",
        27000,
        t["tester_present"],
    )
    _add(
        checks,
        group,
        "totals.jitter_samples",
        "한계 지터 샘플 10,400",
        10400,
        t["jitter_samples_flt"],
    )


def wilson_upper_pct_of(successes: int, total: int) -> float:
    return wilson_interval_pct(successes, total)[1]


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
        "tester_present_not_refreshing",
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
        "replay.trace.events_len",
        "추적 events 길이 = event_count",
        tr["event_count"],
        len(tr["events"]),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_sum",
        "추적 kinds 합 = event_count",
        tr["event_count"],
        sum(int(v) for v in tr["kinds"].values()),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_step",
        "추적 스텝 이벤트 82",
        EXPECTED_SCHEDULE_STEPS,
        tr["kinds"].get("step"),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_phase",
        "추적 구간 이벤트 16",
        EXPECTED_SCHEDULE_PHASES,
        tr["kinds"].get("phase"),
    )
    _add(
        checks,
        group,
        "replay.trace.fault_events",
        "추적 결함 이벤트 = 1",
        1,
        tr["fault_events"],
    )
    _add(
        checks,
        group,
        "replay.trace.first_fault",
        "첫 결함 사유 = 시나리오 키",
        "tester_present_not_refreshing",
        tr["first_fault"],
    )
    _add(
        checks,
        group,
        "replay.trace.first_event_ms",
        "첫 결함 시각 11,300 ms",
        11300,
        tr["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.trace.recovery_ms",
        "복구 시각 11,600 ms",
        11600,
        tr["recovery_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.trace.recovery_latency_ms",
        "복구 지연 300 ms",
        300,
        tr["recovery_latency_ms"],
    )
    _add(
        checks,
        group,
        "replay.trace.events_have_fields",
        "모든 추적 이벤트 t·kind·detail 보유",
        True,
        all(
            {"t", "kind", "detail"} <= set(ev) for ev in tr["events"]
        ),
    )
    fault_ev_times = [
        ev["t"] for ev in tr["events"] if ev["kind"] == "fault"
    ]
    _add(
        checks,
        group,
        "replay.trace.fault_time",
        "결함 이벤트 시각 = 첫 탐지 시각",
        [tr["first_event_time_ms"]],
        fault_ev_times,
    )
    tp_step = [
        ev
        for ev in tr["events"]
        if ev["kind"] == "step" and ev["t"] == 6400
    ]
    _add(
        checks,
        group,
        "replay.trace.tp_step_6400",
        "6,400 ms 스텝 = TesterPresent 양쪽 응답 동일",
        "TP -> ref=7E 00 flt=7E 00",
        tp_step[0]["detail"] if tp_step else None,
    )
    for key in run["scenario_order"]:
        s = run["scenarios"][key]
        _add(
            checks,
            group,
            f"replay.scenario.{key}.digest",
            f"{key} 종료 다이제스트 고정",
            SCENARIO_DIGESTS[key],
            s["state_digest_end"],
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
        "### 차량 SW QA #24 — UDS S3 세션 타임아웃 · TesterPresent 상태 복귀",
        (
            "가상 UDS 서버 결함 주입 게이트 — "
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
        f"{n['wilson95_upper_pct']} %) · 요청 "
        f"{n['requests_total']:,} · 만료 {n['timeouts_ref_total']:,} · "
        f"리셋 {n['resets_total']:,}"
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
        description="차량 SW QA #24 UDS S3 세션 타임아웃 게이트"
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
        "experiment": "vehicle_sw/s3_testerpresent",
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
