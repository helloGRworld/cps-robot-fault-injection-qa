"""차량 SW QA #23 게이트 — SecOC CMAC·신선도 값·키 수명·재전송 공격.

`secoc_sim.run_experiment()` 결과(run.json)를 입력으로 모델 벡터(FV · MAC ·
키 파생 · 프로브 요청→응답 · Wilson 구간), 정상 흐름 3갈래, 시나리오 14종
(탐지·복구) + 의도된 한계 1종의 탐지·격리·복구·지연, 정확한 골든 계약,
같은 시드 재현을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/secoc_cmac/gate_secoc23.py \\
        --json reports/vehicle-sw-secoc23/run.json \\
        --gate-json reports/vehicle-sw-secoc23/gate.json \\
        --txt reports/vehicle-sw-secoc23/gate-run.txt
    python3 experiments/vehicle_sw/secoc_cmac/gate_secoc23.py \\
        --from-json reports/vehicle-sw-secoc23/run.json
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

from experiments.vehicle_sw.secoc_cmac import secoc_model as MD
from experiments.vehicle_sw.secoc_cmac import secoc_sim as M
from experiments.vehicle_sw.secoc_cmac.secoc_model import (
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    FAULT_DOMAINS,
    FAULT_SWITCHES,
    LIMITATION_KEY,
    MAC_LEN,
    SCENARIO_ORDER,
    STATUS_BUILD_BUDGET_EXHAUSTED,
    STATUS_BUILT,
    STATUS_ORDER,
    FreshnessValue,
    build_auth_frame,
    build_result,
    derive_epoch_key,
    seed_for,
    wilson_interval_pct,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-secoc23" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-secoc23" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-secoc23" / "gate-run.txt"

EXPECTED_TARGETS = 14
EXPECTED_LIMITS = 1
EXPECTED_TRIALS = DEFAULT_TRIALS
EXPECTED_TARGET_TRIALS = EXPECTED_TARGETS * EXPECTED_TRIALS
EXPECTED_ALL_SCENARIO_TRIALS = 15 * EXPECTED_TRIALS
EXPECTED_CONTROL_TRIALS = 15 * EXPECTED_TRIALS
EXPECTED_NORMAL_TRIALS = 3 * EXPECTED_TRIALS

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #23: SecOC CMAC 신선도 값·키 수명·재전송 공격 결함 주입',
    'experiment': 'vehicle_sw/secoc_cmac',
    'schema_version': 1,
    'base_seed': 20261246,
    'scenario_order': [
        'replay_old_frame_accepted',
        'out_of_order_lower_counter_accepted',
        'resync_beyond_window_accepted',
        'resync_rolls_counter_backward',
        'key_expired_frame_accepted',
        'key_rotation_not_applied',
        'key_epoch_rollback_accepted',
        'mac_excludes_freshness',
        'tampered_payload_accepted',
        'mac_prefix_only_compare',
        'mac_length_mismatch_accepted',
        'verify_fail_threshold_ignored',
        'build_attempt_budget_ignored',
        'domain_separation_omitted',
        'key_material_leak_unobservable',
    ],
    'scenario_meta': {
        'replay_old_frame_accepted': {
            'label': '이전 FV 재전송 수용',
            'domain': 'REPLAY',
            'family': 'replay',
            'switch': 'replay_old_frame_accepted',
            'fault_start_ms': 960,
            'fault_end_ms': 970,
            'expected_reasons': ['replay_old_frame_accepted'],
            'expected_domains': ['REPLAY'],
            'limitation': False,
        },
        'out_of_order_lower_counter_accepted': {
            'label': '역순 카운터 수용',
            'domain': 'REPLAY',
            'family': 'replay',
            'switch': 'out_of_order_lower_counter_accepted',
            'fault_start_ms': 1840,
            'fault_end_ms': 1850,
            'expected_reasons': ['out_of_order_lower_counter_accepted'],
            'expected_domains': ['REPLAY'],
            'limitation': False,
        },
        'resync_beyond_window_accepted': {
            'label': '동기화 창 밖 제안 수용',
            'domain': 'RESYNC',
            'family': 'resync',
            'switch': 'resync_beyond_window_accepted',
            'fault_start_ms': 2800,
            'fault_end_ms': 2810,
            'expected_reasons': ['resync_beyond_window_accepted'],
            'expected_domains': ['RESYNC'],
            'limitation': False,
        },
        'resync_rolls_counter_backward': {
            'label': '동기화 역행 수용',
            'domain': 'RESYNC',
            'family': 'resync',
            'switch': 'resync_rolls_counter_backward',
            'fault_start_ms': 3360,
            'fault_end_ms': 3370,
            'expected_reasons': ['resync_rolls_counter_backward'],
            'expected_domains': ['RESYNC'],
            'limitation': False,
        },
        'key_expired_frame_accepted': {
            'label': '만료 epoch 수용',
            'domain': 'KEY',
            'family': 'key',
            'switch': 'key_expired_frame_accepted',
            'fault_start_ms': 4400,
            'fault_end_ms': 4410,
            'expected_reasons': ['key_expired_frame_accepted'],
            'expected_domains': ['KEY'],
            'limitation': False,
        },
        'key_rotation_not_applied': {
            'label': '키 회전 미적용',
            'domain': 'KEY',
            'family': 'key',
            'switch': 'key_rotation_not_applied',
            'fault_start_ms': 4800,
            'fault_end_ms': 4810,
            'expected_reasons': ['key_rotation_not_applied'],
            'expected_domains': ['KEY'],
            'limitation': False,
        },
        'key_epoch_rollback_accepted': {
            'label': '이전 epoch 롤백 수용',
            'domain': 'KEY',
            'family': 'key',
            'switch': 'key_epoch_rollback_accepted',
            'fault_start_ms': 5600,
            'fault_end_ms': 5610,
            'expected_reasons': ['key_epoch_rollback_accepted'],
            'expected_domains': ['KEY'],
            'limitation': False,
        },
        'mac_excludes_freshness': {
            'label': 'MAC 이 FV 미결합',
            'domain': 'FV',
            'family': 'mac',
            'switch': 'mac_excludes_freshness',
            'fault_start_ms': 6480,
            'fault_end_ms': 6490,
            'expected_reasons': ['mac_excludes_freshness'],
            'expected_domains': ['FV'],
            'limitation': False,
        },
        'tampered_payload_accepted': {
            'label': '변조 페이로드 수용',
            'domain': 'MAC',
            'family': 'mac',
            'switch': 'tampered_payload_accepted',
            'fault_start_ms': 7280,
            'fault_end_ms': 7290,
            'expected_reasons': ['tampered_payload_accepted'],
            'expected_domains': ['MAC'],
            'limitation': False,
        },
        'mac_prefix_only_compare': {
            'label': 'MAC 8비트만 비교',
            'domain': 'MAC',
            'family': 'mac',
            'switch': 'mac_prefix_only_compare',
            'fault_start_ms': 8080,
            'fault_end_ms': 8090,
            'expected_reasons': ['mac_prefix_only_compare'],
            'expected_domains': ['MAC'],
            'limitation': False,
        },
        'mac_length_mismatch_accepted': {
            'label': '길이 불일치 MAC 수용',
            'domain': 'LENGTH',
            'family': 'mac',
            'switch': 'mac_length_mismatch_accepted',
            'fault_start_ms': 8880,
            'fault_end_ms': 8890,
            'expected_reasons': ['mac_length_mismatch_accepted'],
            'expected_domains': ['LENGTH'],
            'limitation': False,
        },
        'verify_fail_threshold_ignored': {
            'label': '검증 실패 임계 잠금 무시',
            'domain': 'AUTH',
            'family': 'auth',
            'switch': 'verify_fail_threshold_ignored',
            'fault_start_ms': 9600,
            'fault_end_ms': 9850,
            'expected_reasons': ['verify_fail_threshold_ignored'],
            'expected_domains': ['AUTH'],
            'limitation': False,
        },
        'build_attempt_budget_ignored': {
            'label': '빌드 시도 예산 무시',
            'domain': 'CONFIG',
            'family': 'config',
            'switch': 'build_attempt_budget_ignored',
            'fault_start_ms': 10400,
            'fault_end_ms': 10410,
            'expected_reasons': ['build_attempt_budget_ignored'],
            'expected_domains': ['CONFIG'],
            'limitation': False,
        },
        'domain_separation_omitted': {
            'label': '도메인 분리 생략 수용',
            'domain': 'AUTH',
            'family': 'auth',
            'switch': 'domain_separation_omitted',
            'fault_start_ms': 11280,
            'fault_end_ms': 11290,
            'expected_reasons': ['domain_separation_omitted'],
            'expected_domains': ['AUTH'],
            'limitation': False,
        },
        'key_material_leak_unobservable': {
            'label': '키 유출 관측 불가(한계)',
            'domain': 'KEY',
            'family': 'limitation',
            'switch': 'key_material_leak_unobservable',
            'fault_start_ms': 0,
            'fault_end_ms': 12000,
            'expected_reasons': [],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'trials_per_scenario': 200,
    'normal_trials_per_family': 200,
    'mac_bits': 24,
    'freshness_window': 4,
    'resync_window': 12,
    'verify_fail_threshold': 3,
    'verify_lockout_ms': 480,
    'max_build_attempts': 4,
    'key_grace_ms': 400,
    'anomaly_latch_ms': 300,
    'step_ms': 80,
    'schedule_end_ms': 12000,
    'schedule_steps': 150,
    'schedule_phases': 15,
    'expected_scenarios': 14,
    'limitation_scenarios': 1,
    'scenario_count': 15,
    'probe_vector_count': 27,
}

POLICY_CONTRACT: dict[str, Any] = {
    'mac': 'HMAC-SHA256',
    'mac_bits': 24,
    'mac_hex_bytes': 3,
    'domain_tags': ['AUTH_PDU', 'FV_SYNC', 'GENERIC'],
    'fv_layout': 'TripCounter 16b | ResetCounter 8b | MessageCounter 16b',
    'key_epochs': [0, 1, 2],
    'key_ids': {'0': 16, '1': 17, '2': 18},
    'freshness_window': 4,
    'resync_window': 12,
    'verify_fail_threshold': 3,
    'verify_lockout_ms': 480,
    'max_build_attempts': 4,
    'key_grace_ms': 400,
    'auth_can_id': '0x180',
    'fv_sync_can_id': '0x7F0',
    'statuses': [
        'ACCEPTED',
        'REJECT_MAC_INVALID',
        'REJECT_LENGTH_MISMATCH',
        'REJECT_REPLAY_DUPLICATE',
        'REJECT_REPLAY_OLD',
        'REJECT_FV_GAP',
        'REJECT_KEY_EXPIRED',
        'REJECT_KEY_UNKNOWN',
        'REJECT_LOCKOUT',
        'RESYNC_ACCEPTED',
        'RESYNC_REJECTED_MAC',
        'RESYNC_REJECTED_LENGTH',
        'RESYNC_REJECTED_KEY',
        'RESYNC_REJECTED_OUT_OF_WINDOW',
        'RESYNC_REJECTED_ROLLBACK',
        'BUILT',
        'BUILD_BUDGET_EXHAUSTED',
    ],
    'domains': ['FV', 'MAC', 'KEY', 'REPLAY', 'RESYNC', 'AUTH', 'LENGTH', 'CONFIG'],
}

SEED_CONTRACT: dict[str, str] = {
    'base_seed': '20261246',
    'seed_for_0': '7498159C96819B0C',
    'seed_for_1': '165499F289E56B77',
    'key_epoch0_prefix': '0AA7276B74095D4A',
    'key_epoch1_prefix': 'BB770F1D1072C1ED',
    'key_epoch2_prefix': 'DD9085B344C95F50',
    'fv_sample': '0001021234',
    'mac_sample': 'A6E650',
    'sync_mac_sample': 'F83D6C',
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {'name': 'fv_pack_sample', 'req': 'FV(1,2,0x1234).pack', 'resp': '0001021234'},
    {
        'name': 'mac_sample_auth',
        'req': 'MAC e0 FV(1,1,1) 0102..08',
        'resp': 'A6E650',
    },
    {'name': 'sync_mac_sample', 'req': 'MAC e0 FV_SYNC(1,1,5)', 'resp': 'F83D6C'},
    {'name': 'first_frame_accept', 'req': 'verify e0 FV(1,1,1)', 'resp': 'ACCEPTED'},
    {
        'name': 'duplicate_rejected',
        'req': 'verify e0 FV(1,1,1) again',
        'resp': 'REJECT_REPLAY_DUPLICATE',
    },
    {'name': 'next_frame_accept', 'req': 'verify e0 FV(1,1,2)', 'resp': 'ACCEPTED'},
    {
        'name': 'older_rejected',
        'req': 'verify e0 FV(1,1,1) older',
        'resp': 'REJECT_REPLAY_OLD',
    },
    {
        'name': 'fv_gap_rejected',
        'req': 'verify e0 FV(1,1,7) gap 5',
        'resp': 'REJECT_FV_GAP',
    },
    {
        'name': 'window_edge_accept',
        'req': 'verify e0 FV(1,1,6) delta 4',
        'resp': 'ACCEPTED',
    },
    {
        'name': 'bad_mac_rejected',
        'req': 'verify e0 FV(1,1,7) MAC xor 0x80',
        'resp': 'REJECT_MAC_INVALID',
    },
    {
        'name': 'short_mac_rejected',
        'req': 'verify e0 FV(1,1,7) MAC 2B',
        'resp': 'REJECT_LENGTH_MISMATCH',
    },
    {
        'name': 'three_bad_macs_locked',
        'req': '3 bad MACs at 0/80/160',
        'resp': 'REJECT_MAC_INVALID',
    },
    {
        'name': 'lockout_rejects_valid',
        'req': 'verify e0 FV(1,1,4) at 240',
        'resp': 'REJECT_LOCKOUT',
    },
    {
        'name': 'lockout_expires_accept',
        'req': 'verify e0 FV(1,1,4) at 640',
        'resp': 'ACCEPTED',
    },
    {
        'name': 'grace_epoch_accept',
        'req': 'verify e0 FV(1,1,1) at 4080',
        'resp': 'ACCEPTED',
    },
    {
        'name': 'expired_epoch_reject',
        'req': 'verify e0 FV(1,1,2) at 4400',
        'resp': 'REJECT_KEY_EXPIRED',
    },
    {
        'name': 'active_epoch_accept',
        'req': 'verify e1 FV(1,1,2) at 4400',
        'resp': 'ACCEPTED',
    },
    {
        'name': 'resync_within_window_accept',
        'req': 'sync FV(1,1,13) delta 12',
        'resp': 'RESYNC_ACCEPTED',
    },
    {
        'name': 'resync_beyond_window_reject',
        'req': 'sync FV(1,1,14) delta 13',
        'resp': 'RESYNC_REJECTED_OUT_OF_WINDOW',
    },
    {
        'name': 'resync_rollback_reject',
        'req': 'sync FV(1,1,3) < 4',
        'resp': 'RESYNC_REJECTED_ROLLBACK',
    },
    {'name': 'build_4_attempts_built', 'req': 'forced_failures=3', 'resp': 'BUILT'},
    {
        'name': 'build_5_attempts_exhausted',
        'req': 'forced_failures=4',
        'resp': 'BUILD_BUDGET_EXHAUSTED',
    },
    {
        'name': 'builder_ignored_budget_built',
        'req': 'forced_failures=4 ignore_budget',
        'resp': 'BUILT',
    },
    {
        'name': 'generic_domain_rejected',
        'req': 'verify e0 FV(1,1,1) MAC GENERIC',
        'resp': 'REJECT_MAC_INVALID',
    },
    {
        'name': 'auth_domain_accept',
        'req': 'verify e0 FV(1,1,1) MAC AUTH_PDU',
        'resp': 'ACCEPTED',
    },
    {
        'name': 'no_fv_binding_rejected',
        'req': 'verify e0 FV(1,1,1) MAC without FV',
        'resp': 'REJECT_MAC_INVALID',
    },
    {
        'name': 'prefix_only_mac_rejected',
        'req': 'verify e0 FV(1,1,1) MAC prefix+0000',
        'resp': 'REJECT_MAC_INVALID',
    },
]

WILSON_CONTRACT: dict[str, list[float]] = {
    'zero_n600': [0.0, 0.6362],
    'zero_n200': [0.0, 1.8845],
    'full_n200': [98.1155, 100.0],
    'n180_n200': [85.0594, 93.433],
    'zero_n2800': [0.0, 0.137],
    'full_target': [99.863, 100.0],
    'zero_n3000': [0.0, 0.1279],
    'zero_n1400': [0.0, 0.2736],
    'zero_n200_limit': [0.0, 1.8845],
}

NORMAL_CONTRACT: dict[str, Any] = {
    'trials_per_family': 200,
    'trials': 600,
    'false_alarms': 0,
    'false_positive_rate_pct': 0.0,
    'wilson95_upper_pct': 0.6362,
    'verify_requests_total': 50800,
    'resync_requests_total': 1200,
    'build_requests_total': 800,
    'verify_accepted_total': 43600,
    'verify_rejected_total': 7200,
    'resync_accepted_total': 400,
    'resync_rejected_total': 800,
    'rotations_total': 800,
    'resets_total': 5200,
    'dropped_frames_total': 8000,
    'build_attempts_ref_total': 3200,
    'build_attempts_flt_total': 3200,
    'build_exhausted_ref_total': 400,
    'build_exhausted_flt_total': 400,
    'checkpoints_total': 60000,
    'verify_hist_total': {
        'ACCEPTED': 43600,
        'REJECT_FV_GAP': 400,
        'REJECT_KEY_EXPIRED': 800,
        'REJECT_LENGTH_MISMATCH': 400,
        'REJECT_LOCKOUT': 400,
        'REJECT_MAC_INVALID': 2800,
        'REJECT_REPLAY_DUPLICATE': 1200,
        'REJECT_REPLAY_OLD': 1200,
    },
    'resync_hist_total': {
        'RESYNC_ACCEPTED': 400,
        'RESYNC_REJECTED_OUT_OF_WINDOW': 400,
        'RESYNC_REJECTED_ROLLBACK': 400,
    },
    'build_hist_total': {'BUILD_BUDGET_EXHAUSTED': 400, 'BUILT': 400},
    'event_count_total': 0,
    'families': {
        'normal_full_flow': {
            'family': 'normal_full_flow',
            'label': '전체 흐름(15구간)',
            'trials': 200,
            'false_alarms': 0,
            'verify_requests_total': 25400,
            'resync_requests_total': 600,
            'build_requests_total': 400,
            'verify_accepted_total': 21800,
            'verify_rejected_total': 3600,
            'resync_accepted_total': 200,
            'resync_rejected_total': 400,
            'rotations_total': 400,
            'resets_total': 2600,
            'dropped_frames_total': 4000,
            'build_attempts_ref_total': 1600,
            'build_attempts_flt_total': 1600,
            'build_exhausted_ref_total': 200,
            'build_exhausted_flt_total': 200,
            'checkpoints_total': 30000,
            'verify_hist_total': {
                'ACCEPTED': 21800,
                'REJECT_FV_GAP': 200,
                'REJECT_KEY_EXPIRED': 400,
                'REJECT_LENGTH_MISMATCH': 200,
                'REJECT_LOCKOUT': 200,
                'REJECT_MAC_INVALID': 1400,
                'REJECT_REPLAY_DUPLICATE': 600,
                'REJECT_REPLAY_OLD': 600,
            },
            'resync_hist_total': {
                'RESYNC_ACCEPTED': 200,
                'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
                'RESYNC_REJECTED_ROLLBACK': 200,
            },
            'build_hist_total': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
            'verify_requests_per_trial': {
                'min': 127.0,
                'median': 127.0,
                'max': 127.0,
            },
            'event_count_total': 0,
            'phases': [
                'nominal_secure_flow',
                'replay_window',
                'order_inversion',
                'resync_window',
                'resync_rollback',
                'key_rotation_grace',
                'key_rotation_missing',
                'key_epoch_rollback',
                'mac_freshness_binding',
                'payload_integrity',
                'mac_prefix_compare',
                'mac_length_mismatch',
                'verify_fail_threshold',
                'build_attempt_budget',
                'domain_separation',
            ],
        },
        'normal_freshness_replay': {
            'family': 'normal_freshness_replay',
            'label': '신선도·재전송·동기화(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'verify_requests_total': 8200,
            'resync_requests_total': 600,
            'build_requests_total': 0,
            'verify_accepted_total': 6800,
            'verify_rejected_total': 1400,
            'resync_accepted_total': 200,
            'resync_rejected_total': 400,
            'rotations_total': 0,
            'resets_total': 800,
            'dropped_frames_total': 4000,
            'build_attempts_ref_total': 0,
            'build_attempts_flt_total': 0,
            'build_exhausted_ref_total': 0,
            'build_exhausted_flt_total': 0,
            'checkpoints_total': 10000,
            'verify_hist_total': {
                'ACCEPTED': 6800,
                'REJECT_FV_GAP': 200,
                'REJECT_REPLAY_DUPLICATE': 600,
                'REJECT_REPLAY_OLD': 600,
            },
            'resync_hist_total': {
                'RESYNC_ACCEPTED': 200,
                'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
                'RESYNC_REJECTED_ROLLBACK': 200,
            },
            'build_hist_total': {},
            'verify_requests_per_trial': {'min': 41.0, 'median': 41.0, 'max': 41.0},
            'event_count_total': 0,
            'phases': [
                'nominal_secure_flow',
                'replay_window',
                'order_inversion',
                'resync_window',
                'resync_rollback',
            ],
        },
        'normal_key_auth_lifecycle': {
            'family': 'normal_key_auth_lifecycle',
            'label': '키 회전·MAC·인증 잠금·빌드(10구간)',
            'trials': 200,
            'false_alarms': 0,
            'verify_requests_total': 17200,
            'resync_requests_total': 0,
            'build_requests_total': 400,
            'verify_accepted_total': 15000,
            'verify_rejected_total': 2200,
            'resync_accepted_total': 0,
            'resync_rejected_total': 0,
            'rotations_total': 400,
            'resets_total': 1800,
            'dropped_frames_total': 0,
            'build_attempts_ref_total': 1600,
            'build_attempts_flt_total': 1600,
            'build_exhausted_ref_total': 200,
            'build_exhausted_flt_total': 200,
            'checkpoints_total': 20000,
            'verify_hist_total': {
                'ACCEPTED': 15000,
                'REJECT_KEY_EXPIRED': 400,
                'REJECT_LENGTH_MISMATCH': 200,
                'REJECT_LOCKOUT': 200,
                'REJECT_MAC_INVALID': 1400,
            },
            'resync_hist_total': {},
            'build_hist_total': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
            'verify_requests_per_trial': {'min': 86.0, 'median': 86.0, 'max': 86.0},
            'event_count_total': 0,
            'phases': [
                'key_rotation_grace',
                'key_rotation_missing',
                'key_epoch_rollback',
                'mac_freshness_binding',
                'payload_integrity',
                'mac_prefix_compare',
                'mac_length_mismatch',
                'verify_fail_threshold',
                'build_attempt_budget',
                'domain_separation',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'replay_old_frame_accepted': {
        'label': '이전 FV 재전송 수용',
        'domain': 'REPLAY',
        'family': 'replay',
        'switch': 'replay_old_frame_accepted',
        'description': '960 ms 같은 FV(msg 10) 재전송을 중복으로 거부하지 않고 수용',
        'limitation': False,
        'expected_reasons': ['replay_old_frame_accepted'],
        'expected_domains': ['REPLAY'],
        'fault_start_ms': 960,
        'fault_end_ms': 970,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['REPLAY'],
        'extra_reasons': [],
        'fault_counts_total': {'replay_old_frame_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 960,
        'detection_latency_ms': 0,
        'last_event_time_ms': 960,
        'recovery_time_ms': {'min': 1260.0, 'median': 1260.0, 'max': 1260.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'out_of_order_lower_counter_accepted': {
        'label': '역순 카운터 수용',
        'domain': 'REPLAY',
        'family': 'replay',
        'switch': 'out_of_order_lower_counter_accepted',
        'description': '1840 ms 현재 8 보다 낮은 msg 5 를 역순으로 수용',
        'limitation': False,
        'expected_reasons': ['out_of_order_lower_counter_accepted'],
        'expected_domains': ['REPLAY'],
        'fault_start_ms': 1840,
        'fault_end_ms': 1850,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['REPLAY'],
        'extra_reasons': [],
        'fault_counts_total': {'out_of_order_lower_counter_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 1840,
        'detection_latency_ms': 0,
        'last_event_time_ms': 1840,
        'recovery_time_ms': {'min': 2140.0, 'median': 2140.0, 'max': 2140.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'resync_beyond_window_accepted': {
        'label': '동기화 창 밖 제안 수용',
        'domain': 'RESYNC',
        'family': 'resync',
        'switch': 'resync_beyond_window_accepted',
        'description': '2800 ms 전진 폭 13(창 12) FV 동기화 제안을 수용',
        'limitation': False,
        'expected_reasons': ['resync_beyond_window_accepted'],
        'expected_domains': ['RESYNC'],
        'fault_start_ms': 2800,
        'fault_end_ms': 2810,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RESYNC'],
        'extra_reasons': [],
        'fault_counts_total': {'resync_beyond_window_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 2800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 2800,
        'recovery_time_ms': {'min': 3100.0, 'median': 3100.0, 'max': 3100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'resync_rolls_counter_backward': {
        'label': '동기화 역행 수용',
        'domain': 'RESYNC',
        'family': 'resync',
        'switch': 'resync_rolls_counter_backward',
        'description': '3360 ms msg 5 에서 2 로 되돌리는 FV 동기화를 수용',
        'limitation': False,
        'expected_reasons': ['resync_rolls_counter_backward'],
        'expected_domains': ['RESYNC'],
        'fault_start_ms': 3360,
        'fault_end_ms': 3370,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RESYNC'],
        'extra_reasons': [],
        'fault_counts_total': {'resync_rolls_counter_backward': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 3360,
        'detection_latency_ms': 0,
        'last_event_time_ms': 3360,
        'recovery_time_ms': {'min': 3660.0, 'median': 3660.0, 'max': 3660.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'key_expired_frame_accepted': {
        'label': '만료 epoch 수용',
        'domain': 'KEY',
        'family': 'key',
        'switch': 'key_expired_frame_accepted',
        'description': '4400 ms 유예 400 ms 가 지난 epoch 0 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['key_expired_frame_accepted'],
        'expected_domains': ['KEY'],
        'fault_start_ms': 4400,
        'fault_end_ms': 4410,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEY'],
        'extra_reasons': [],
        'fault_counts_total': {'key_expired_frame_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 4400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 4400,
        'recovery_time_ms': {'min': 4700.0, 'median': 4700.0, 'max': 4700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'key_rotation_not_applied': {
        'label': '키 회전 미적용',
        'domain': 'KEY',
        'family': 'key',
        'switch': 'key_rotation_not_applied',
        'description': '4800 ms epoch 2 회전을 수신 키링에 적용하지 않음',
        'limitation': False,
        'expected_reasons': ['key_rotation_not_applied'],
        'expected_domains': ['KEY'],
        'fault_start_ms': 4800,
        'fault_end_ms': 4810,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEY'],
        'extra_reasons': [],
        'fault_counts_total': {'key_rotation_not_applied': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 4800,
        'detection_latency_ms': 0,
        'last_event_time_ms': 4800,
        'recovery_time_ms': {'min': 5100.0, 'median': 5100.0, 'max': 5100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'key_epoch_rollback_accepted': {
        'label': '이전 epoch 롤백 수용',
        'domain': 'KEY',
        'family': 'key',
        'switch': 'key_epoch_rollback_accepted',
        'description': '5600 ms 폐기된 epoch 1 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['key_epoch_rollback_accepted'],
        'expected_domains': ['KEY'],
        'fault_start_ms': 5600,
        'fault_end_ms': 5610,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['KEY'],
        'extra_reasons': [],
        'fault_counts_total': {'key_epoch_rollback_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 5600,
        'detection_latency_ms': 0,
        'last_event_time_ms': 5600,
        'recovery_time_ms': {'min': 5900.0, 'median': 5900.0, 'max': 5900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'mac_excludes_freshness': {
        'label': 'MAC 이 FV 미결합',
        'domain': 'FV',
        'family': 'mac',
        'switch': 'mac_excludes_freshness',
        'description': '6480 ms FV 를 MAC 입력에서 뺀 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['mac_excludes_freshness'],
        'expected_domains': ['FV'],
        'fault_start_ms': 6480,
        'fault_end_ms': 6490,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['FV'],
        'extra_reasons': [],
        'fault_counts_total': {'mac_excludes_freshness': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 6480,
        'detection_latency_ms': 0,
        'last_event_time_ms': 6480,
        'recovery_time_ms': {'min': 6780.0, 'median': 6780.0, 'max': 6780.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'tampered_payload_accepted': {
        'label': '변조 페이로드 수용',
        'domain': 'MAC',
        'family': 'mac',
        'switch': 'tampered_payload_accepted',
        'description': '7280 ms 페이로드 1비트 변조 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['tampered_payload_accepted'],
        'expected_domains': ['MAC'],
        'fault_start_ms': 7280,
        'fault_end_ms': 7290,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['MAC'],
        'extra_reasons': [],
        'fault_counts_total': {'tampered_payload_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 7280,
        'detection_latency_ms': 0,
        'last_event_time_ms': 7280,
        'recovery_time_ms': {'min': 7580.0, 'median': 7580.0, 'max': 7580.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'mac_prefix_only_compare': {
        'label': 'MAC 8비트만 비교',
        'domain': 'MAC',
        'family': 'mac',
        'switch': 'mac_prefix_only_compare',
        'description': '8080 ms 앞 1바이트만 맞춘 위조 MAC 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['mac_prefix_only_compare'],
        'expected_domains': ['MAC'],
        'fault_start_ms': 8080,
        'fault_end_ms': 8090,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['MAC'],
        'extra_reasons': [],
        'fault_counts_total': {'mac_prefix_only_compare': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 8080,
        'detection_latency_ms': 0,
        'last_event_time_ms': 8080,
        'recovery_time_ms': {'min': 8380.0, 'median': 8380.0, 'max': 8380.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'mac_length_mismatch_accepted': {
        'label': '길이 불일치 MAC 수용',
        'domain': 'LENGTH',
        'family': 'mac',
        'switch': 'mac_length_mismatch_accepted',
        'description': '8880 ms 2바이트로 잘린 MAC 프레임을 수용',
        'limitation': False,
        'expected_reasons': ['mac_length_mismatch_accepted'],
        'expected_domains': ['LENGTH'],
        'fault_start_ms': 8880,
        'fault_end_ms': 8890,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['LENGTH'],
        'extra_reasons': [],
        'fault_counts_total': {'mac_length_mismatch_accepted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 8880,
        'detection_latency_ms': 0,
        'last_event_time_ms': 8880,
        'recovery_time_ms': {'min': 9180.0, 'median': 9180.0, 'max': 9180.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'verify_fail_threshold_ignored': {
        'label': '검증 실패 임계 잠금 무시',
        'domain': 'AUTH',
        'family': 'auth',
        'switch': 'verify_fail_threshold_ignored',
        'description': '9600~9850 ms 실패 3회 뒤 잠금을 무시하고 유효 프레임 수용',
        'limitation': False,
        'expected_reasons': ['verify_fail_threshold_ignored'],
        'expected_domains': ['AUTH'],
        'fault_start_ms': 9600,
        'fault_end_ms': 9850,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AUTH'],
        'extra_reasons': [],
        'fault_counts_total': {'verify_fail_threshold_ignored': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 9760,
        'detection_latency_ms': 160,
        'last_event_time_ms': 9840,
        'recovery_time_ms': {'min': 10140.0, 'median': 10140.0, 'max': 10140.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'build_attempt_budget_ignored': {
        'label': '빌드 시도 예산 무시',
        'domain': 'CONFIG',
        'family': 'config',
        'switch': 'build_attempt_budget_ignored',
        'description': '10400 ms 강제 실패 4회 뒤 5번째 빌드 시도를 허용',
        'limitation': False,
        'expected_reasons': ['build_attempt_budget_ignored'],
        'expected_domains': ['CONFIG'],
        'fault_start_ms': 10400,
        'fault_end_ms': 10410,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CONFIG'],
        'extra_reasons': [],
        'fault_counts_total': {'build_attempt_budget_ignored': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 10400,
        'detection_latency_ms': 0,
        'last_event_time_ms': 10400,
        'recovery_time_ms': {'min': 10700.0, 'median': 10700.0, 'max': 10700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1800,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 0,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'domain_separation_omitted': {
        'label': '도메인 분리 생략 수용',
        'domain': 'AUTH',
        'family': 'auth',
        'switch': 'domain_separation_omitted',
        'description': '11280 ms GENERIC 도메인 MAC 을 AUTH PDU 로 수용',
        'limitation': False,
        'expected_reasons': ['domain_separation_omitted'],
        'expected_domains': ['AUTH'],
        'fault_start_ms': 11280,
        'fault_end_ms': 11290,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['AUTH'],
        'extra_reasons': [],
        'fault_counts_total': {'domain_separation_omitted': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 11280,
        'detection_latency_ms': 0,
        'last_event_time_ms': 11280,
        'recovery_time_ms': {'min': 11580.0, 'median': 11580.0, 'max': 11580.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'blast_radius': 1,
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 0,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
    },
    'key_material_leak_unobservable': {
        'label': '키 유출 관측 불가(한계)',
        'domain': 'KEY',
        'family': 'limitation',
        'switch': 'key_material_leak_unobservable',
        'description': '전 구간 키 복사 — 응답·상태 변화 없음(관측 불가)',
        'limitation': True,
        'expected_reasons': [],
        'expected_domains': [],
        'fault_start_ms': 0,
        'fault_end_ms': 12000,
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
        'exchanges': 25400,
        'verify_requests': 25400,
        'resync_requests': 600,
        'build_requests': 400,
        'verify_accepted': 21800,
        'verify_rejected': 3600,
        'resync_accepted': 200,
        'resync_rejected': 400,
        'build_attempts_ref': 1600,
        'build_attempts_flt': 1600,
        'build_exhausted_ref': 200,
        'build_exhausted_flt': 200,
        'leak_copies_flt': 15200,
        'rotations': 400,
        'resets': 2600,
        'dropped_frames': 4000,
        'verify_hist': {
            'ACCEPTED': 21800,
            'REJECT_FV_GAP': 200,
            'REJECT_KEY_EXPIRED': 400,
            'REJECT_LENGTH_MISMATCH': 200,
            'REJECT_LOCKOUT': 200,
            'REJECT_MAC_INVALID': 1400,
            'REJECT_REPLAY_DUPLICATE': 600,
            'REJECT_REPLAY_OLD': 600,
        },
        'resync_hist': {
            'RESYNC_ACCEPTED': 200,
            'RESYNC_REJECTED_OUT_OF_WINDOW': 200,
            'RESYNC_REJECTED_ROLLBACK': 200,
        },
        'build_hist': {'BUILD_BUDGET_EXHAUSTED': 200, 'BUILT': 200},
        'checkpoints_total': 30000,
        'checkpoints_per_trial': {'min': 150.0, 'median': 150.0, 'max': 150.0},
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': True,
        'state_digest_end': 'c91e7fa5560a77b6',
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
    'exchanges': 381000,
    'verify_requests': 381000,
    'resync_requests': 9000,
    'build_requests': 6000,
    'verify_accepted': 327000,
    'verify_rejected': 54000,
    'resync_accepted': 3000,
    'resync_rejected': 6000,
    'fault_events': 3000,
    'build_attempts_ref': 24000,
    'build_attempts_flt': 24200,
    'build_exhausted_ref': 3000,
    'build_exhausted_flt': 2800,
    'leak_copies_flt': 15200,
    'rotations': 6000,
    'resets': 39000,
    'dropped_frames': 60000,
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
    'scenario': 'resync_beyond_window_accepted',
    'seed': 14590797958256889446,
    'first_phase': 'nominal_secure_flow',
    'first_req': 'V_FRESH -> ref=ACCEPTED flt=ACCEPTED',
    'first_fault': 'resync_beyond_window_accepted',
    'event_count': 166,
    'kinds': {'fault': 1, 'phase': 15, 'step': 150},
    'fault_events': 1,
    'first_event_time_ms': 2800,
    'recovery_time_ms': 3100,
    'recovery_latency_ms': 300,
    'state_digest_end': 'c91e7fa5560a77b6',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'resync_beyond_window_accepted',
    'seed': 14590797958256889446,
    'digest_a': 'c91e7fa5560a77b6',
    'digest_b': 'c91e7fa5560a77b6',
    'match': True,
}

TRACE_EVENT_COUNT: int = 166

TRACE_SEED: int = 14590797958256889446

SCENARIO_DIGESTS: dict[str, str] = {
    'replay_old_frame_accepted': 'c91e7fa5560a77b6',
    'out_of_order_lower_counter_accepted': 'c91e7fa5560a77b6',
    'resync_beyond_window_accepted': 'c91e7fa5560a77b6',
    'resync_rolls_counter_backward': 'c91e7fa5560a77b6',
    'key_expired_frame_accepted': 'c91e7fa5560a77b6',
    'key_rotation_not_applied': 'c91e7fa5560a77b6',
    'key_epoch_rollback_accepted': 'c91e7fa5560a77b6',
    'mac_excludes_freshness': 'c91e7fa5560a77b6',
    'tampered_payload_accepted': 'c91e7fa5560a77b6',
    'mac_prefix_only_compare': 'c91e7fa5560a77b6',
    'mac_length_mismatch_accepted': 'c91e7fa5560a77b6',
    'verify_fail_threshold_ignored': 'c91e7fa5560a77b6',
    'build_attempt_budget_ignored': 'c91e7fa5560a77b6',
    'domain_separation_omitted': 'c91e7fa5560a77b6',
    'key_material_leak_unobservable': 'c91e7fa5560a77b6',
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
    _leaf_checks(
        checks,
        group,
        "policy",
        POLICY_CONTRACT,
        vec["policy"],
    )
    _leaf_checks(
        checks,
        group,
        "seeds",
        SEED_CONTRACT,
        vec["seeds"],
    )
    _leaf_checks(
        checks,
        group,
        "probes",
        PROBE_CONTRACT,
        vec["probe_vectors"],
    )
    _leaf_checks(
        checks,
        group,
        "wilson",
        WILSON_CONTRACT,
        vec["wilson"],
    )

    sample_fv = FreshnessValue(1, 1, 1)
    sample_payload = bytes(range(1, 9))
    sample_frame = build_auth_frame(0, sample_fv, sample_payload)
    _add(
        checks,
        group,
        "model.fv_pack",
        "FV(1,2,0x1234) 5바이트",
        "0001021234",
        FreshnessValue(1, 2, 0x1234).to_hex(),
    )
    _add(
        checks,
        group,
        "model.mac_sample",
        "샘플 MAC 3바이트",
        "A6E650",
        sample_frame.mac.hex().upper(),
    )
    _add(
        checks,
        group,
        "model.mac_len",
        "절단 MAC 길이 3바이트",
        3,
        len(sample_frame.mac),
    )
    _add(
        checks,
        group,
        "model.key_len",
        "epoch 키 32바이트",
        32,
        len(derive_epoch_key(0)),
    )
    _add(
        checks,
        group,
        "model.key_prefix_0",
        "epoch 0 키 앞 8바이트",
        SEED_CONTRACT["key_epoch0_prefix"],
        derive_epoch_key(0)[:8].hex().upper(),
    )
    _add(
        checks,
        group,
        "model.key_prefix_1",
        "epoch 1 키 앞 8바이트",
        SEED_CONTRACT["key_epoch1_prefix"],
        derive_epoch_key(1)[:8].hex().upper(),
    )
    _add(
        checks,
        group,
        "model.key_prefix_2",
        "epoch 2 키 앞 8바이트",
        SEED_CONTRACT["key_epoch2_prefix"],
        derive_epoch_key(2)[:8].hex().upper(),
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
    _add(
        checks,
        group,
        "model.build_budget_3",
        "강제 실패 3회 → 4번째 성공",
        STATUS_BUILT,
        build_result(3)[0],
    )
    _add(
        checks,
        group,
        "model.build_budget_4",
        "강제 실패 4회 → 예산 소진",
        STATUS_BUILD_BUDGET_EXHAUSTED,
        build_result(4)[0],
    )
    _add(
        checks,
        group,
        "model.build_budget_ignored",
        "예산 무시 시 5번째 성공",
        STATUS_BUILT,
        build_result(4, ignore_budget=True)[0],
    )
    _add(
        checks,
        group,
        "model.build_attempts_4",
        "4번째 성공 시도 횟수",
        4,
        build_result(3)[1],
    )
    _add(
        checks,
        group,
        "model.build_attempts_exhausted",
        "예산 소진 시 시도 횟수",
        4,
        build_result(4)[1],
    )
    _add(
        checks,
        group,
        "model.status_count",
        "상태 코드 수",
        len(STATUS_ORDER),
        len(set(STATUS_ORDER)),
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
        "model.mac_len_const",
        "MAC_LEN 3",
        3,
        MAC_LEN,
    )

    for name, (succ, total) in {
        "zero_n600": (0, 600),
        "zero_n200": (0, 200),
        "full_n200": (200, 200),
        "n180_n200": (180, 200),
        "zero_n3000": (0, 3000),
        "zero_n2800": (0, 2800),
    }.items():
        _add(
            checks,
            group,
            f"model.wilson.{name}",
            f"Wilson 재계산 {name}",
            list(wilson_interval_pct(succ, total)),
            vec["wilson"][name],
        )

    probe_names = {row["name"] for row in vec["probe_vectors"]}
    for required in (
        "fv_pack_sample",
        "mac_sample_auth",
        "first_frame_accept",
        "duplicate_rejected",
        "fv_gap_rejected",
        "lockout_rejects_valid",
        "expired_epoch_reject",
        "resync_beyond_window_reject",
        "resync_rollback_reject",
        "build_5_attempts_exhausted",
        "prefix_only_mac_rejected",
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
    _leaf_checks(
        checks,
        group,
        "normal",
        NORMAL_CONTRACT,
        n,
    )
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
        "normal.family_count",
        "정상 갈래 3개",
        3,
        len(n["families"]),
    )
    for family in M.NORMAL_FAMILIES:
        fam = n["families"][family]
        pre = f"normal.family.{family}"
        _add(
            checks,
            group,
            f"{pre}.trials",
            f"{family} 시행 200",
            EXPECTED_TRIALS,
            fam["trials"],
        )
        _add(
            checks,
            group,
            f"{pre}.false_alarms_zero",
            f"{family} 오탐 0",
            0,
            fam["false_alarms"],
        )
        _add(
            checks,
            group,
            f"{pre}.events_zero",
            f"{family} 이벤트 0",
            0,
            fam["event_count_total"],
        )
        _add(
            checks,
            group,
            f"{pre}.checkpoints",
            f"{family} 체크포인트 = 스텝 × 200",
            len(M.NORMAL_PHASES[family]) * 10 * EXPECTED_TRIALS,
            fam["checkpoints_total"],
        )
        _add(
            checks,
            group,
            f"{pre}.phases",
            f"{family} 구간",
            list(M.NORMAL_PHASES[family]),
            fam["phases"],
        )
    _add(
        checks,
        group,
        "normal.verify_total",
        "정상 검증 합 = 정상 수락 + 거절",
        n["verify_accepted_total"] + n["verify_rejected_total"],
        n["verify_requests_total"],
    )
    _add(
        checks,
        group,
        "normal.resync_total",
        "정상 동기화 합 = 수락 + 거절",
        n["resync_accepted_total"] + n["resync_rejected_total"],
        n["resync_requests_total"],
    )
    _add(
        checks,
        group,
        "normal.build_equal",
        "정상 기준·결함 빌드 시도 동일",
        n["build_attempts_ref_total"],
        n["build_attempts_flt_total"],
    )
    _add(
        checks,
        group,
        "normal.build_exhausted_equal",
        "정상 빌드 예산 소진 동일",
        n["build_exhausted_ref_total"],
        n["build_exhausted_flt_total"],
    )
    _add(
        checks,
        group,
        "normal.verify_hist_sum",
        "정상 검증 상태 합계 = 검증 요청",
        n["verify_requests_total"],
        sum(n["verify_hist_total"].values()),
    )
    _add(
        checks,
        group,
        "normal.resync_hist_sum",
        "정상 동기화 상태 합계 = 동기화 요청",
        n["resync_requests_total"],
        sum(n["resync_hist_total"].values()),
    )
    _add(
        checks,
        group,
        "normal.build_hist_sum",
        "정상 빌드 상태 합계 = 빌드 요청",
        n["build_requests_total"],
        sum(n["build_hist_total"].values()),
    )


# ── 시나리오 · 한계 ──────────────────────────────────────────────────────────


def _scenario_checks(
    checks: list[dict[str, Any]], run: dict[str, Any]
) -> None:
    group = "scenario"
    scn = run["scenarios"]
    for key in run["scenario_order"]:
        s = scn[key]
        spec = M.SCENARIO_BY_KEY[key]
        pre = f"scenario.{key}"
        if not spec.limitation:
            _add(
                checks,
                group,
                f"{pre}.detected_full",
                f"{key} 탐지 200/200",
                EXPECTED_TRIALS,
                s["detected"],
            )
            _add(
                checks,
                group,
                f"{pre}.isolated_full",
                f"{key} 격리 200/200",
                EXPECTED_TRIALS,
                s["isolated"],
            )
            _add(
                checks,
                group,
                f"{pre}.recovered_full",
                f"{key} 복구 200/200",
                EXPECTED_TRIALS,
                s["recovered"],
            )
            _add(
                checks,
                group,
                f"{pre}.control_zero",
                f"{key} 같은 시드 대조 오탐 0/200",
                0,
                s["control_false_alarms"],
            )
            _add(
                checks,
                group,
                f"{pre}.extra_reasons_none",
                f"{key} 기대 밖 사유 0",
                [],
                s["extra_reasons"],
            )
            _add(
                checks,
                group,
                f"{pre}.domain_exact",
                f"{key} 도메인 = {spec.domain}",
                [spec.domain],
                s["affected_domains"],
            )
            _add(
                checks,
                group,
                f"{pre}.blast_radius_one",
                f"{key} 영향 도메인 1개",
                1,
                s["blast_radius"],
            )
            _add(
                checks,
                group,
                f"{pre}.first_detection_set",
                f"{key} 첫 탐지 시각 존재",
                True,
                s["first_detection_time_ms"] is not None,
            )
            fd = s["first_detection_time_ms"]
            _add(
                checks,
                group,
                f"{pre}.first_detection_in_window",
                f"{key} 첫 탐지가 결함 창 안",
                True,
                fd is not None
                and spec.fault_start_ms <= int(fd) < spec.fault_end_ms,
            )
            _add(
                checks,
                group,
                f"{pre}.detection_latency_nonneg",
                f"{key} 탐지 지연 >= 0",
                True,
                s["detection_latency_ms"] is not None
                and int(s["detection_latency_ms"]) >= 0,
            )
            _add(
                checks,
                group,
                f"{pre}.events_positive",
                f"{key} 사유 이벤트 > 0",
                True,
                int(s["event_count_total"]) > 0,
            )
            _add(
                checks,
                group,
                f"{pre}.out_of_window_zero",
                f"{key} 창 밖 이벤트 시행 0",
                0,
                s["out_of_window_false_alarm_trials"],
            )
            _add(
                checks,
                group,
                f"{pre}.recovery_set",
                f"{key} 복구 시각 존재",
                True,
                s["recovery_time_ms"] is not None,
            )
            rt = s["recovery_time_ms"]
            if rt is not None and fd is not None:
                _add(
                    checks,
                    group,
                    f"{pre}.recovery_after_detection",
                    f"{key} 복구 시각 >= 첫 탐지",
                    True,
                    float(rt["median"]) >= float(fd),
                )
            _add(
                checks,
                group,
                f"{pre}.converged_end",
                f"{key} 종료 상태 수렴",
                True,
                s["state_converged_end"],
            )
            _add(
                checks,
                group,
                f"{pre}.digest_len",
                f"{key} 다이제스트 16자",
                16,
                len(str(s["state_digest_end"])),
            )
        else:
            _add(
                checks,
                group,
                f"{pre}.detected_zero",
                f"{key} 한계 탐지 0/200",
                0,
                s["detected"],
            )
            _add(
                checks,
                group,
                f"{pre}.events_zero",
                f"{key} 한계 사유 이벤트 0",
                0,
                s["event_count_total"],
            )
            _add(
                checks,
                group,
                f"{pre}.affected_empty",
                f"{key} 관측 도메인 없음",
                [],
                s["affected_domains"],
            )
            _add(
                checks,
                group,
                f"{pre}.first_detection_none",
                f"{key} 첫 탐지 없음",
                None,
                s["first_detection_time_ms"],
            )
            _add(
                checks,
                group,
                f"{pre}.recovery_none",
                f"{key} 복구 시각 없음",
                None,
                s["recovery_time_ms"],
            )
            _add(
                checks,
                group,
                f"{pre}.leak_copies_positive",
                f"{key} 키 복사 횟수 > 0",
                True,
                int(s["leak_copies_flt"]) > 0,
            )
            _add(
                checks,
                group,
                f"{pre}.control_zero",
                f"{key} 대조 오탐 0/200",
                0,
                s["control_false_alarms"],
            )
            _add(
                checks,
                group,
                f"{pre}.converged_end",
                f"{key} 종료 상태 수렴",
                True,
                s["state_converged_end"],
            )

    tot = run["totals"]
    _add(
        checks,
        group,
        "scenario.totals.target_scenarios",
        "탐지 대상 시나리오 14종",
        EXPECTED_TARGETS,
        tot["target_scenarios"],
    )
    _add(
        checks,
        group,
        "scenario.totals.limitation_scenarios",
        "의도된 한계 1종",
        EXPECTED_LIMITS,
        tot["limitation_scenarios"],
    )
    _add(
        checks,
        group,
        "scenario.totals.target_trials",
        "탐지 대상 시행 2,800",
        EXPECTED_TARGET_TRIALS,
        tot["target_trials"],
    )
    _add(
        checks,
        group,
        "scenario.totals.detected",
        "탐지 2,800/2,800",
        EXPECTED_TARGET_TRIALS,
        tot["detected"],
    )
    _add(
        checks,
        group,
        "scenario.totals.isolated",
        "격리 3,000",
        EXPECTED_ALL_SCENARIO_TRIALS,
        tot["isolated"],
    )
    _add(
        checks,
        group,
        "scenario.totals.recovered",
        "복구 3,000",
        EXPECTED_ALL_SCENARIO_TRIALS,
        tot["recovered"],
    )
    _add(
        checks,
        group,
        "scenario.totals.limitation",
        "한계 탐지 0/200",
        0,
        tot["limitation_detected"],
    )
    _add(
        checks,
        group,
        "scenario.totals.limitation_trials",
        "한계 시행 200",
        EXPECTED_TRIALS,
        tot["limitation_trials"],
    )
    _add(
        checks,
        group,
        "scenario.totals.control",
        "같은 시드 대조 오탐 0/3,000",
        0,
        tot["control_false_alarms"],
    )
    _add(
        checks,
        group,
        "scenario.totals.control_trials",
        "대조 시행 3,000",
        EXPECTED_CONTROL_TRIALS,
        tot["control_trials"],
    )
    _add(
        checks,
        group,
        "scenario.totals.detection_rate",
        "탐지율 100.0 %",
        100.0,
        tot["detection_rate_pct"],
    )
    _add(
        checks,
        group,
        "scenario.totals.wilson_lower",
        "탐지 Wilson 하한 재계산",
        wilson_interval_pct(
            EXPECTED_TARGET_TRIALS, EXPECTED_TARGET_TRIALS
        )[0],
        tot["wilson95_lower_pct"],
    )
    _add(
        checks,
        group,
        "scenario.totals.wilson_upper",
        "탐지 Wilson 상한 재계산",
        wilson_interval_pct(
            EXPECTED_TARGET_TRIALS, EXPECTED_TARGET_TRIALS
        )[1],
        tot["wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "scenario.totals.limitation_wilson",
        "한계 Wilson 상한 재계산",
        wilson_interval_pct(0, EXPECTED_TRIALS)[1],
        tot["limitation_wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "scenario.totals.control_wilson",
        "대조 Wilson 상한 재계산",
        wilson_interval_pct(0, EXPECTED_CONTROL_TRIALS)[1],
        tot["control_wilson95_upper_pct"],
    )
    _add(
        checks,
        group,
        "scenario.totals.domain_coverage",
        "8개 도메인 모두 관측",
        sorted(DOMAIN_ORDER),
        sorted(
            {
                d
                for key in run["scenario_order"]
                for d in scn[key]["affected_domains"]
            }
        ),
    )
    _add(
        checks,
        group,
        "scenario.totals.isolated_sum",
        "시나리오별 격리 합 = 전체 격리",
        sum(int(scn[k]["isolated"]) for k in run["scenario_order"]),
        tot["isolated"],
    )
    _add(
        checks,
        group,
        "scenario.totals.recovered_sum",
        "시나리오별 복구 합 = 전체 복구",
        sum(int(scn[k]["recovered"]) for k in run["scenario_order"]),
        tot["recovered"],
    )
    _add(
        checks,
        group,
        "scenario.totals.detected_sum",
        "시나리오별 탐지 합 = 전체 탐지",
        sum(int(scn[k]["detected"]) for k in run["scenario_order"]),
        tot["detected"],
    )
    _add(
        checks,
        group,
        "scenario.totals.control_sum",
        "시나리오별 대조 합 = 전체 대조",
        sum(
            int(scn[k]["control_false_alarms"])
            for k in run["scenario_order"]
        ),
        tot["control_false_alarms"],
    )
    _add(
        checks,
        group,
        "scenario.totals.normal_trials",
        "정상 시행 600",
        EXPECTED_NORMAL_TRIALS,
        tot["normal_trials"],
    )
    _add(
        checks,
        group,
        "scenario.totals.normal_false_alarms",
        "정상 오탐 0",
        0,
        tot["normal_false_alarms"],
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
    _leaf_checks(
        checks,
        group,
        "contract.meta",
        META_CONTRACT,
        meta_actual,
    )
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
        checks,
        group,
        "contract.totals",
        TOTALS_CONTRACT,
        run["totals"],
    )
    trace = run["vectors"]["trace"]
    trace_actual = {
        field: trace.get(field) for field in TRACE_CONTRACT
    }
    _leaf_checks(
        checks,
        group,
        "contract.trace",
        TRACE_CONTRACT,
        trace_actual,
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
        "resync_beyond_window_accepted",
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
        "추적 스텝 이벤트 150",
        150,
        tr["kinds"].get("step"),
    )
    _add(
        checks,
        group,
        "replay.trace.kinds_phase",
        "추적 구간 이벤트 15",
        15,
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
        "resync_beyond_window_accepted",
        tr["first_fault"],
    )
    _add(
        checks,
        group,
        "replay.trace.first_event_ms",
        "첫 결함 시각 2800 ms",
        2800,
        tr["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.trace.recovery_ms",
        "복구 시각 3100 ms",
        3100,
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
            {"t", "kind", "detail"} <= set(ev)
            for ev in tr["events"]
        ),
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
        "### 차량 SW QA #23 — SecOC CMAC·신선도 값·키 수명·재전송 공격",
        (
            "가상 ECU 간 인증 PDU 결함 주입 게이트 — "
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
        f"{n['wilson95_upper_pct']} %) · 검증 "
        f"{n['verify_requests_total']:,} · 동기화 "
        f"{n['resync_requests_total']:,} · 빌드 "
        f"{n['build_requests_total']:,}"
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
        description="차량 SW QA #23 SecOC CMAC 게이트"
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
        "experiment": "vehicle_sw/secoc_cmac",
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
