"""차량 SW QA #29 — CAN NM 상태 전이·버스오프 복구 감독 결함 주입 게이트.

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

from experiments.vehicle_sw.nm_busoff import nm_busoff_model as MD
from experiments.vehicle_sw.nm_busoff import nm_busoff_sim as M
from experiments.vehicle_sw.nm_busoff.nm_busoff_model import (
    ANOMALY_LATCH_MS,
    ARB_LOST_SAMPLES_PER_TX,
    BASE_SEED,
    BOFF_EARLY_PER_STEP,
    BOFF_PER_STEP,
    BOFF_RECOVER_SEQ,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    ERR_BURST_COUNT,
    FAULT_DOMAINS,
    NM_MSG_CYCLE_MS,
    NM_REPEAT_EARLY_MS,
    NM_REPEAT_MS,
    NM_TIMEOUT_MS,
    NM_WAIT_BUS_SLEEP_MS,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    SLOW_RECOVERY_DELAY_MS,
    STEP_MS,
    TEC_BUSOFF_TH,
    TEC_PASSIVE_TH,
    TEC_TX_ERR,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    NmMonitor,
    Segment,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-nm29/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-nm29/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-nm29/gate-run.txt")

SCENARIO_FIELDS: tuple[str, ...] = (
    "label",
    "domain",
    "family",
    "switch",
    "description",
    "limitation",
    "expected_reasons",
    "expected_domains",
    "fault_start_ms",
    "fault_end_ms",
    "trials",
    "detected",
    "isolated",
    "recovered",
    "control_trials",
    "control_false_alarms",
    "affected_domains",
    "blast_radius",
    "extra_reasons",
    "fault_counts_total",
    "event_count_total",
    "event_count_per_trial",
    "first_detection_time_ms",
    "detection_latency_ms",
    "last_event_time_ms",
    "recovery_time_ms",
    "recovery_latency_ms",
    "recovery_time_median_ms",
    "recovery_latency_median_ms",
    "ops",
    "checkpoints_total",
    "counters_ref",
    "counters_flt",
    "arb_lost_samples_flt",
    "out_of_window_false_alarm_trials",
    "state_converged_end",
    "distinct_digests",
    "state_digest_end",
)

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    'title': '차량 SW QA #29: CAN NM 상태 전이·버스오프 복구 감독',
    'experiment': 'vehicle_sw/nm_busoff',
    'schema_version': 1,
    'base_seed': 20261252,
    'scenario_order': [
        'wake_ignored',
        'wake_skips_repeat_message',
        'repeat_message_not_exited',
        'repeat_message_exits_early',
        'repeat_bit_tx_missing',
        'ready_sleep_request_ignored',
        'nm_timeout_not_entered',
        'bus_sleep_still_transmits',
        'passive_wakeup_ignored',
        'repeat_bit_ignored_in_ready_sleep',
        'nm_rx_not_resetting_timeout',
        'error_passive_not_entered',
        'bus_off_not_entered',
        'bus_off_tx_allowed',
        'recovery_early',
        'slow_recovery_delay_skipped',
        'arbitration_lost_unobservable',
    ],
    'scenario_meta': {
        'wake_ignored': {
            'label': '로컬 기동 무시(버스 슬립 유지)',
            'domain': 'WAKE',
            'family': 'wake',
            'switch': 'wake_ignored',
            'fault_start_ms': 700,
            'fault_end_ms': 2900,
            'expected_reasons': ['wake_ignored'],
            'expected_domains': ['WAKE'],
            'limitation': False,
        },
        'wake_skips_repeat_message': {
            'label': '기동이 반복 메시지 건너뜀',
            'domain': 'WAKE',
            'family': 'wake',
            'switch': 'wake_skips_repeat_message',
            'fault_start_ms': 4300,
            'fault_end_ms': 6500,
            'expected_reasons': ['wake_skips_repeat_message'],
            'expected_domains': ['WAKE'],
            'limitation': False,
        },
        'repeat_message_not_exited': {
            'label': '반복 메시지에 갇힘',
            'domain': 'REPEAT',
            'family': 'repeat',
            'switch': 'repeat_message_not_exited',
            'fault_start_ms': 7900,
            'fault_end_ms': 10100,
            'expected_reasons': ['repeat_message_not_exited'],
            'expected_domains': ['REPEAT'],
            'limitation': False,
        },
        'repeat_message_exits_early': {
            'label': '반복 메시지 조기 종료(200 ms)',
            'domain': 'REPEAT',
            'family': 'repeat',
            'switch': 'repeat_message_exits_early',
            'fault_start_ms': 11500,
            'fault_end_ms': 13700,
            'expected_reasons': ['repeat_message_exits_early'],
            'expected_domains': ['REPEAT'],
            'limitation': False,
        },
        'repeat_bit_tx_missing': {
            'label': '반복 메시지 송신 rm 비트 0',
            'domain': 'REPEAT',
            'family': 'repeat',
            'switch': 'repeat_bit_tx_missing',
            'fault_start_ms': 15100,
            'fault_end_ms': 17300,
            'expected_reasons': ['repeat_bit_tx_missing'],
            'expected_domains': ['REPEAT'],
            'limitation': False,
        },
        'ready_sleep_request_ignored': {
            'label': '요청 해제 무시(정상 동작 유지)',
            'domain': 'SLEEP',
            'family': 'sleep',
            'switch': 'ready_sleep_request_ignored',
            'fault_start_ms': 18700,
            'fault_end_ms': 20900,
            'expected_reasons': ['ready_sleep_request_ignored'],
            'expected_domains': ['SLEEP'],
            'limitation': False,
        },
        'nm_timeout_not_entered': {
            'label': 'NM 타임아웃 미진입',
            'domain': 'SLEEP',
            'family': 'sleep',
            'switch': 'nm_timeout_not_entered',
            'fault_start_ms': 22300,
            'fault_end_ms': 24500,
            'expected_reasons': ['nm_timeout_not_entered'],
            'expected_domains': ['SLEEP'],
            'limitation': False,
        },
        'bus_sleep_still_transmits': {
            'label': '버스 슬립 중 NM PDU 송신',
            'domain': 'SLEEP',
            'family': 'sleep',
            'switch': 'bus_sleep_still_transmits',
            'fault_start_ms': 25900,
            'fault_end_ms': 28100,
            'expected_reasons': ['bus_sleep_still_transmits'],
            'expected_domains': ['SLEEP'],
            'limitation': False,
        },
        'passive_wakeup_ignored': {
            'label': '수동 기동 무시',
            'domain': 'RX',
            'family': 'rx',
            'switch': 'passive_wakeup_ignored',
            'fault_start_ms': 29500,
            'fault_end_ms': 31700,
            'expected_reasons': ['passive_wakeup_ignored'],
            'expected_domains': ['RX'],
            'limitation': False,
        },
        'repeat_bit_ignored_in_ready_sleep': {
            'label': '슬립 준비에서 rm 비트 무시',
            'domain': 'RX',
            'family': 'rx',
            'switch': 'repeat_bit_ignored_in_ready_sleep',
            'fault_start_ms': 33100,
            'fault_end_ms': 35300,
            'expected_reasons': ['repeat_bit_ignored_in_ready_sleep'],
            'expected_domains': ['RX'],
            'limitation': False,
        },
        'nm_rx_not_resetting_timeout': {
            'label': 'NM 수신이 타임아웃 미갱신',
            'domain': 'RX',
            'family': 'rx',
            'switch': 'nm_rx_not_resetting_timeout',
            'fault_start_ms': 36700,
            'fault_end_ms': 38900,
            'expected_reasons': ['nm_rx_not_resetting_timeout'],
            'expected_domains': ['RX'],
            'limitation': False,
        },
        'error_passive_not_entered': {
            'label': '오류 수동 상태 미진입',
            'domain': 'CONFINE',
            'family': 'confine',
            'switch': 'error_passive_not_entered',
            'fault_start_ms': 40300,
            'fault_end_ms': 42500,
            'expected_reasons': ['error_passive_not_entered'],
            'expected_domains': ['CONFINE'],
            'limitation': False,
        },
        'bus_off_not_entered': {
            'label': '버스오프 미진입',
            'domain': 'CONFINE',
            'family': 'confine',
            'switch': 'bus_off_not_entered',
            'fault_start_ms': 43900,
            'fault_end_ms': 46100,
            'expected_reasons': ['bus_off_not_entered'],
            'expected_domains': ['CONFINE'],
            'limitation': False,
        },
        'bus_off_tx_allowed': {
            'label': '버스오프 중 NM PDU 송신',
            'domain': 'CONFINE',
            'family': 'confine',
            'switch': 'bus_off_tx_allowed',
            'fault_start_ms': 47500,
            'fault_end_ms': 49700,
            'expected_reasons': ['bus_off_tx_allowed'],
            'expected_domains': ['CONFINE'],
            'limitation': False,
        },
        'recovery_early': {
            'label': '버스오프 복구 조기 완료',
            'domain': 'RECOVER',
            'family': 'recover',
            'switch': 'recovery_early',
            'fault_start_ms': 51100,
            'fault_end_ms': 53300,
            'expected_reasons': ['recovery_early'],
            'expected_domains': ['RECOVER'],
            'limitation': False,
        },
        'slow_recovery_delay_skipped': {
            'label': '느린 복구 지연 건너뜀',
            'domain': 'RECOVER',
            'family': 'recover',
            'switch': 'slow_recovery_delay_skipped',
            'fault_start_ms': 54700,
            'fault_end_ms': 56900,
            'expected_reasons': ['slow_recovery_delay_skipped'],
            'expected_domains': ['RECOVER'],
            'limitation': False,
        },
        'arbitration_lost_unobservable': {
            'label': '중재 패배 표본(관측 밖)',
            'domain': '—',
            'family': '—',
            'switch': 'arbitration_lost_unobservable',
            'fault_start_ms': 58300,
            'fault_end_ms': 60500,
            'expected_reasons': ['arbitration_lost_unobservable'],
            'expected_domains': [],
            'limitation': True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    'step_ms': 100,
    'phase_steps': 36,
    'num_phases': 17,
    'total_steps': 612,
    'total_ms': 61200,
    'window_start_step': 7,
    'window_end_step': 29,
    'window_ms': 2200,
    'anomaly_latch_ms': 300,
    'nm_msg_cycle_ms': 500,
    'nm_repeat_ms': 600,
    'nm_repeat_early_ms': 200,
    'nm_timeout_ms': 1500,
    'nm_wait_bus_sleep_ms': 500,
    'slow_recovery_delay_ms': 400,
    'boff_recover_seq': 128,
    'boff_per_step': 16,
    'boff_early_per_step': 32,
    'err_burst_count': 4,
    'tec_tx_err': 8,
    'tec_passive_th': 127,
    'tec_busoff_th': 255,
    'rec_passive_th': 127,
    'arb_lost_samples_per_tx': 4,
    'target_scenarios': 16,
    'limitation_scenarios': 1,
    'normal_families': 3,
    'trials_per_scenario': 200,
    'detection_floor_pct': 100.0,
    'false_alarm_ceiling_pct': 0.0,
}

POLICY_CONTRACT: dict[str, Any] = {
    'module_number': 29,
    'title': '차량 SW QA #29: CAN NM 상태 전이·버스오프 복구 감독',
    'experiment': 'vehicle_sw/nm_busoff',
    'schema_version': 1,
    'step_ms': 100,
    'phase_steps': 36,
    'num_phases': 17,
    'total_steps': 612,
    'total_ms': 61200,
    'window_start_step': 7,
    'window_end_step': 29,
    'window_ms': 2200,
    'anomaly_latch_ms': 300,
    'timers_ms': {
        'nm_msg_cycle': 500,
        'nm_repeat': 600,
        'nm_repeat_early': 200,
        'nm_timeout': 1500,
        'nm_wait_bus_sleep': 500,
        'slow_recovery_delay': 400,
    },
    'boff': {'recover_seq': 128, 'per_step': 16, 'early_per_step': 32},
    'error_confinement': {
        'burst_count': 4,
        'tec_tx_err': 8,
        'tec_passive_th': 127,
        'tec_busoff_th': 255,
        'rec_passive_th': 127,
    },
    'arb_lost_samples_per_tx': 4,
    'nm_states': ['BS', 'PBS', 'RM', 'NO', 'RS'],
    'err_states': ['ACTIVE', 'PASSIVE', 'BUS_OFF'],
    'addr_pools': {
        'node': ['21', '24', '2A', '31'],
        'peer': ['22', '23', '25', '26'],
        'nm_id_base': '400',
    },
    'schedule': {'op_steps': 142, 'idle_steps': 470},
    'domain_order': ['WAKE', 'REPEAT', 'SLEEP', 'RX', 'CONFINE', 'RECOVER'],
    'scenario_order': [
        'wake_ignored',
        'wake_skips_repeat_message',
        'repeat_message_not_exited',
        'repeat_message_exits_early',
        'repeat_bit_tx_missing',
        'ready_sleep_request_ignored',
        'nm_timeout_not_entered',
        'bus_sleep_still_transmits',
        'passive_wakeup_ignored',
        'repeat_bit_ignored_in_ready_sleep',
        'nm_rx_not_resetting_timeout',
        'error_passive_not_entered',
        'bus_off_not_entered',
        'bus_off_tx_allowed',
        'recovery_early',
        'slow_recovery_delay_skipped',
        'arbitration_lost_unobservable',
    ],
    'normal_families': [
        'normal_full_flow',
        'normal_wake_repeat',
        'normal_sleep_confine',
    ],
}

SEED_CONTRACT: dict[str, Any] = {
    'base_seed': '20261252',
    'seed_for_0': '14D78DE3710FB322',
    'seed_for_1': '83B79EFAFEF629C3',
    'trace_seed': '2117290152325032031',
    'base_identity': {
        'node_addr': '31',
        'peer_addr': '25',
        'nm_id': '460',
        'vin_tag': '5510',
    },
    'trace_identity': {
        'node_addr': '21',
        'peer_addr': '22',
        'nm_id': '423',
        'vin_tag': '82A2',
    },
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {
        'name': 'empty_view',
        'detail': '- || nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0',
    },
    {
        'name': 'wake_local_rm',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM || nm=RM err=ACTIVE te'
            'c=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'wake_local_cycle',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=NO || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'wake_local_release',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS || nm=RS err=ACTIVE tec=0 rec=0 req=0 boff=0'
        ),
    },
    {
        'name': 'passive_wake',
        'detail': (
            '@1 NM_RX rm=1 ; @1 WAKE passive state=RM ; @1 NM_TX rm=1 state=RM ; @6'
            ' NM_TX rm=1 state=RM ; @7 REPEAT_EXIT to=RS || nm=RS err=ACTIVE tec=0 '
            'rec=0 req=0 boff=0'
        ),
    },
    {
        'name': 'rm_reenter_in_ready_sleep',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS ; @8 NM_RX rm=1 ; @8 RM_REENTER state=RM ; @'
            '8 NM_TX rm=1 state=RM || nm=RM err=ACTIVE tec=0 rec=0 req=0 boff=0'
        ),
    },
    {
        'name': 'resume_from_ready_sleep',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS ; @8 RESUME state=NO || nm=NO err=ACTIVE tec'
            '=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'timeout_to_sleep',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS ; @11 NM_TX rm=0 state=RS ; @16 NM_TMO state'
            '=PBS ; @21 SLEEP_ENTER state=BS || nm=BS err=ACTIVE tec=0 rec=0 req=0 '
            'boff=0'
        ),
    },
    {
        'name': 'peer_resets_timeout',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @2 NM_RX rm=0 ; @6 N'
            'M_TX rm=1 state=RM ; @7 REPEAT_EXIT to=NO ; @11 NM_TX rm=0 state=NO ; '
            '@16 NM_TX rm=0 state=NO ; @17 NM_TMO state=PBS || nm=PBS err=ACTIVE te'
            'c=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'bus_off_recover',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @10 ERR_PASSIVE tec=128 ; @11 ERR '
            'tx tec=160 ; @11 NM_TX rm=0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx'
            ' tec=224 ; @14 ERR tx tec=256 ; @14 BUSOFF tec=256 ; @25 BOFF_RECOVER '
            'seq=128 ; @27 NM_TMO state=PBS || nm=PBS err=ACTIVE tec=0 rec=0 req=1 '
            'boff=0'
        ),
    },
    {
        'name': 'fault_wake_ignored',
        'detail': '- || nm=BS err=ACTIVE tec=0 rec=0 req=1 boff=0',
    },
    {
        'name': 'fault_wake_skips_repeat_message',
        'detail': (
            '@7 WAKE local state=NO ; @7 NM_TX rm=0 state=NO || nm=NO err=ACTIVE te'
            'c=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_repeat_message_not_exited',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @11 NM_TX rm=1 state=RM || nm=RM err=ACTIVE tec=0 rec=0 req=1 bof'
            'f=0'
        ),
    },
    {
        'name': 'fault_repeat_message_exits_early',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @3 REPEAT_EXIT to=NO'
            ' ; @6 NM_TX rm=0 state=NO || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_repeat_bit_tx_missing',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=0 state=RM ; @6 NM_TX rm=0 state='
            'RM ; @7 REPEAT_EXIT to=NO || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_ready_sleep_request_ignored',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=NO || nm=NO err=ACTIVE tec=0 rec=0 req=0 boff=0'
        ),
    },
    {
        'name': 'fault_nm_timeout_not_entered',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=NO ; @11 NM_TX rm=0 state=NO ; @16 NM_TX rm=0 s'
            'tate=NO || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_bus_sleep_still_transmits',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS ; @11 NM_TX rm=0 state=RS ; @16 NM_TMO state'
            '=PBS ; @21 SLEEP_ENTER state=BS ; @26 NM_TX rm=0 state=BS || nm=BS err'
            '=ACTIVE tec=0 rec=0 req=0 boff=0'
        ),
    },
    {
        'name': 'fault_passive_wakeup_ignored',
        'detail': '@1 NM_RX rm=1 || nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0',
    },
    {
        'name': 'fault_repeat_bit_ignored_in_ready_sleep',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=RS ; @8 NM_RX rm=1 || nm=RS err=ACTIVE tec=0 re'
            'c=0 req=0 boff=0'
        ),
    },
    {
        'name': 'fault_nm_rx_not_resetting_timeout',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @2 NM_RX rm=0 ; @6 N'
            'M_TX rm=1 state=RM ; @7 REPEAT_EXIT to=NO ; @11 NM_TX rm=0 state=NO ; '
            '@16 NM_TMO state=PBS || nm=PBS err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_error_passive_not_entered',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @11 ERR tx tec=160 ; @11 NM_TX rm='
            '0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx tec=224 ; @14 ERR tx tec='
            '256 ; @14 BUSOFF tec=256 || nm=NO err=BUS_OFF tec=256 rec=0 req=1 boff'
            '=0'
        ),
    },
    {
        'name': 'fault_bus_off_not_entered',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @10 ERR_PASSIVE tec=128 ; @11 ERR '
            'tx tec=160 ; @11 NM_TX rm=0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx'
            ' tec=224 ; @14 ERR tx tec=256 ; @16 NM_TMO state=PBS || nm=PBS err=PAS'
            'SIVE tec=256 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_bus_off_tx_allowed',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @10 ERR_PASSIVE tec=128 ; @11 ERR '
            'tx tec=160 ; @11 NM_TX rm=0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx'
            ' tec=224 ; @14 ERR tx tec=256 ; @14 BUSOFF tec=256 ; @16 NM_TX rm=0 st'
            'ate=NO ; @21 NM_TX rm=0 state=NO || nm=NO err=BUS_OFF tec=256 rec=0 re'
            'q=1 boff=80'
        ),
    },
    {
        'name': 'fault_recovery_early',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @10 ERR_PASSIVE tec=128 ; @11 ERR '
            'tx tec=160 ; @11 NM_TX rm=0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx'
            ' tec=224 ; @14 ERR tx tec=256 ; @14 BUSOFF tec=256 ; @21 BOFF_RECOVER '
            'seq=128 ; @23 NM_TMO state=PBS || nm=PBS err=ACTIVE tec=0 rec=0 req=1 '
            'boff=0'
        ),
    },
    {
        'name': 'fault_slow_recovery_delay_skipped',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 ERR tx tec=32 ; @7 REPEAT_EXIT to=NO ; @8 ERR tx tec=64 ; @9 E'
            'RR tx tec=96 ; @10 ERR tx tec=128 ; @10 ERR_PASSIVE tec=128 ; @11 ERR '
            'tx tec=160 ; @11 NM_TX rm=0 state=NO ; @12 ERR tx tec=192 ; @13 ERR tx'
            ' tec=224 ; @14 ERR tx tec=256 ; @14 BUSOFF tec=256 ; @21 BOFF_RECOVER '
            'seq=128 || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
        ),
    },
    {
        'name': 'fault_limit_arbitration_lost',
        'detail': (
            '@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX rm=1 state='
            'RM ; @7 REPEAT_EXIT to=NO || nm=NO err=ACTIVE tec=0 rec=0 req=1 boff=0'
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
    'ops_total': 56800,
    'op_counts_total': {
        'ERR_BURST': 16000,
        'IDLE': 188000,
        'NET_REQ_OFF': 2000,
        'NET_REQ_ON': 6400,
        'PEER_NM': 18800,
        'RESET': 13600,
    },
    'checkpoints_total': 244800,
    'counters_ref_total': {
        'arb_lost_samples': 0,
        'busoff_enters': 2000,
        'busoff_recovers': 2000,
        'err_passive_enters': 2000,
        'local_wakes': 6400,
        'nm_rx': 18800,
        'nm_tx': 30400,
        'nm_tx_rm1': 15200,
        'passive_wakes': 400,
        'releases': 1600,
        'repeat_exits': 7600,
        'resets': 13600,
        'resumes': 0,
        'rm_reenters': 800,
        'sleep_enters': 1200,
        'timeouts': 3200,
        'tx_error_bursts': 16000,
        'tx_errors': 64000,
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
            'ops_total': 28400,
            'op_counts_total': {
                'ERR_BURST': 8000,
                'IDLE': 94000,
                'NET_REQ_OFF': 1000,
                'NET_REQ_ON': 3200,
                'PEER_NM': 9400,
                'RESET': 6800,
            },
            'checkpoints_total': 122400,
            'counters_ref_total': {
                'arb_lost_samples': 0,
                'busoff_enters': 1000,
                'busoff_recovers': 1000,
                'err_passive_enters': 1000,
                'local_wakes': 3200,
                'nm_rx': 9400,
                'nm_tx': 15200,
                'nm_tx_rm1': 7600,
                'passive_wakes': 200,
                'releases': 800,
                'repeat_exits': 3800,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 400,
                'sleep_enters': 600,
                'timeouts': 1600,
                'tx_error_bursts': 8000,
                'tx_errors': 32000,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 142.0, 'median': 142.0, 'max': 142.0},
            'phases': [
                'wake_ignored',
                'wake_skips_repeat_message',
                'repeat_message_not_exited',
                'repeat_message_exits_early',
                'repeat_bit_tx_missing',
                'ready_sleep_request_ignored',
                'nm_timeout_not_entered',
                'bus_sleep_still_transmits',
                'passive_wakeup_ignored',
                'repeat_bit_ignored_in_ready_sleep',
                'nm_rx_not_resetting_timeout',
                'error_passive_not_entered',
                'bus_off_not_entered',
                'bus_off_tx_allowed',
                'recovery_early',
                'slow_recovery_delay_skipped',
                'arbitration_lost_unobservable',
            ],
        },
        'normal_wake_repeat': {
            'family': 'normal_wake_repeat',
            'label': '기동·반복 메시지(5구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 7000,
            'op_counts_total': {
                'ERR_BURST': 0,
                'IDLE': 29000,
                'NET_REQ_OFF': 0,
                'NET_REQ_ON': 1000,
                'PEER_NM': 4000,
                'RESET': 2000,
            },
            'checkpoints_total': 36000,
            'counters_ref_total': {
                'arb_lost_samples': 0,
                'busoff_enters': 0,
                'busoff_recovers': 0,
                'err_passive_enters': 0,
                'local_wakes': 1000,
                'nm_rx': 4000,
                'nm_tx': 4600,
                'nm_tx_rm1': 2000,
                'passive_wakes': 0,
                'releases': 0,
                'repeat_exits': 1000,
                'resets': 2000,
                'resumes': 0,
                'rm_reenters': 0,
                'sleep_enters': 200,
                'timeouts': 200,
                'tx_error_bursts': 0,
                'tx_errors': 0,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 35.0, 'median': 35.0, 'max': 35.0},
            'phases': [
                'wake_ignored',
                'wake_skips_repeat_message',
                'repeat_message_not_exited',
                'repeat_message_exits_early',
                'repeat_bit_tx_missing',
            ],
        },
        'normal_sleep_confine': {
            'family': 'normal_sleep_confine',
            'label': '슬립·오류 구속(12구간)',
            'trials': 200,
            'false_alarms': 0,
            'false_positive_rate_pct': 0.0,
            'wilson95_upper_pct': 1.8845,
            'ops_total': 21400,
            'op_counts_total': {
                'ERR_BURST': 8000,
                'IDLE': 65000,
                'NET_REQ_OFF': 1000,
                'NET_REQ_ON': 2200,
                'PEER_NM': 5400,
                'RESET': 4800,
            },
            'checkpoints_total': 86400,
            'counters_ref_total': {
                'arb_lost_samples': 0,
                'busoff_enters': 1000,
                'busoff_recovers': 1000,
                'err_passive_enters': 1000,
                'local_wakes': 2200,
                'nm_rx': 5400,
                'nm_tx': 10600,
                'nm_tx_rm1': 5600,
                'passive_wakes': 200,
                'releases': 800,
                'repeat_exits': 2800,
                'resets': 4800,
                'resumes': 0,
                'rm_reenters': 400,
                'sleep_enters': 400,
                'timeouts': 1400,
                'tx_error_bursts': 8000,
                'tx_errors': 32000,
            },
            'event_count_total': 0,
            'ops_per_trial': {'min': 107.0, 'median': 107.0, 'max': 107.0},
            'phases': [
                'ready_sleep_request_ignored',
                'nm_timeout_not_entered',
                'bus_sleep_still_transmits',
                'passive_wakeup_ignored',
                'repeat_bit_ignored_in_ready_sleep',
                'nm_rx_not_resetting_timeout',
                'error_passive_not_entered',
                'bus_off_not_entered',
                'bus_off_tx_allowed',
                'recovery_early',
                'slow_recovery_delay_skipped',
                'arbitration_lost_unobservable',
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    'wake_ignored': {
        'label': '로컬 기동 무시(버스 슬립 유지)',
        'domain': 'WAKE',
        'family': 'wake',
        'switch': 'wake_ignored',
        'description': 'BUS_SLEEP 에서 NET_REQ_ON 을 무시하고 버스 슬립에 머문다',
        'limitation': False,
        'expected_reasons': ['wake_ignored'],
        'expected_domains': ['WAKE'],
        'fault_start_ms': 700,
        'fault_end_ms': 2900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['WAKE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'wake_ignored': 4200},
        'event_count_total': 4200,
        'event_count_per_trial': {'min': 21.0, 'median': 21.0, 'max': 21.0},
        'first_detection_time_ms': 700,
        'detection_latency_ms': 0,
        'last_event_time_ms': 2700,
        'recovery_time_ms': {'min': 3000.0, 'median': 3000.0, 'max': 3000.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 3000,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3000,
            'nm_rx': 9400,
            'nm_tx': 14600,
            'nm_tx_rm1': 7200,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3600,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 400,
            'timeouts': 1400,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00236415e1da172f',
    },
    'wake_skips_repeat_message': {
        'label': '기동이 반복 메시지 건너뜀',
        'domain': 'WAKE',
        'family': 'wake',
        'switch': 'wake_skips_repeat_message',
        'description': 'NET_REQ_ON 에 RM 없이 NO 로 바로 들어가 rm=0 송신',
        'limitation': False,
        'expected_reasons': ['wake_skips_repeat_message'],
        'expected_domains': ['WAKE'],
        'fault_start_ms': 4300,
        'fault_end_ms': 6500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['WAKE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'wake_skips_repeat_message': 1400},
        'event_count_total': 1400,
        'event_count_per_trial': {'min': 7.0, 'median': 7.0, 'max': 7.0},
        'first_detection_time_ms': 4300,
        'detection_latency_ms': 0,
        'last_event_time_ms': 4900,
        'recovery_time_ms': {'min': 5200.0, 'median': 5200.0, 'max': 5200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 5200,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7200,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3600,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '020d30542f55129d',
    },
    'repeat_message_not_exited': {
        'label': '반복 메시지에 갇힘',
        'domain': 'REPEAT',
        'family': 'repeat',
        'switch': 'repeat_message_not_exited',
        'description': '반복 타이머 600 ms 가 끝나도 RM 을 벗어나지 않는다',
        'limitation': False,
        'expected_reasons': ['repeat_message_not_exited'],
        'expected_domains': ['REPEAT'],
        'fault_start_ms': 7900,
        'fault_end_ms': 10100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['REPEAT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'repeat_message_not_exited': 3200},
        'event_count_total': 3200,
        'event_count_per_trial': {'min': 16.0, 'median': 16.0, 'max': 16.0},
        'first_detection_time_ms': 8500,
        'detection_latency_ms': 600,
        'last_event_time_ms': 10000,
        'recovery_time_ms': {'min': 10300.0, 'median': 10300.0, 'max': 10300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 10300,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 8200,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3600,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00757686517fb6de',
    },
    'repeat_message_exits_early': {
        'label': '반복 메시지 조기 종료(200 ms)',
        'domain': 'REPEAT',
        'family': 'repeat',
        'switch': 'repeat_message_exits_early',
        'description': '반복 타이머 600 ms 대신 200 ms 로 조기 종료',
        'limitation': False,
        'expected_reasons': ['repeat_message_exits_early'],
        'expected_domains': ['REPEAT'],
        'fault_start_ms': 11500,
        'fault_end_ms': 13700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['REPEAT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'repeat_message_exits_early': 1000},
        'event_count_total': 1000,
        'event_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
        'first_detection_time_ms': 11700,
        'detection_latency_ms': 200,
        'last_event_time_ms': 12100,
        'recovery_time_ms': {'min': 12400.0, 'median': 12400.0, 'max': 12400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 12400,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7400,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '02c88354786bc36e',
    },
    'repeat_bit_tx_missing': {
        'label': '반복 메시지 송신 rm 비트 0',
        'domain': 'REPEAT',
        'family': 'repeat',
        'switch': 'repeat_bit_tx_missing',
        'description': 'RM 에서 보내는 NM PDU 의 rm 비트를 0 으로 보낸다',
        'limitation': False,
        'expected_reasons': ['repeat_bit_tx_missing'],
        'expected_domains': ['REPEAT'],
        'fault_start_ms': 15100,
        'fault_end_ms': 17300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['REPEAT'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'repeat_bit_tx_missing': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 15100,
        'detection_latency_ms': 0,
        'last_event_time_ms': 15600,
        'recovery_time_ms': {'min': 15900.0, 'median': 15900.0, 'max': 15900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 15900,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7200,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '001564991b46bda0',
    },
    'ready_sleep_request_ignored': {
        'label': '요청 해제 무시(정상 동작 유지)',
        'domain': 'SLEEP',
        'family': 'sleep',
        'switch': 'ready_sleep_request_ignored',
        'description': 'NO 에서 NET_REQ_OFF 를 무시하고 NO 에 머문다',
        'limitation': False,
        'expected_reasons': ['ready_sleep_request_ignored'],
        'expected_domains': ['SLEEP'],
        'fault_start_ms': 18700,
        'fault_end_ms': 20900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SLEEP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'ready_sleep_request_ignored': 4200},
        'event_count_total': 4200,
        'event_count_per_trial': {'min': 21.0, 'median': 21.0, 'max': 21.0},
        'first_detection_time_ms': 18800,
        'detection_latency_ms': 100,
        'last_event_time_ms': 20800,
        'recovery_time_ms': {'min': 21100.0, 'median': 21100.0, 'max': 21100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 21100,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 600,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01594111116bc68a',
    },
    'nm_timeout_not_entered': {
        'label': 'NM 타임아웃 미진입',
        'domain': 'SLEEP',
        'family': 'sleep',
        'switch': 'nm_timeout_not_entered',
        'description': 'RS 에서 NM 타임아웃 1,500 ms 가 지나도 PBS 로 안 간다',
        'limitation': False,
        'expected_reasons': ['nm_timeout_not_entered'],
        'expected_domains': ['SLEEP'],
        'fault_start_ms': 22300,
        'fault_end_ms': 24500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SLEEP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'nm_timeout_not_entered': 2400},
        'event_count_total': 2400,
        'event_count_per_trial': {'min': 12.0, 'median': 12.0, 'max': 12.0},
        'first_detection_time_ms': 23300,
        'detection_latency_ms': 1000,
        'last_event_time_ms': 24400,
        'recovery_time_ms': {'min': 24700.0, 'median': 24700.0, 'max': 24700.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 24700,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15600,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 400,
            'timeouts': 1400,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '03839a2cc9b5f54d',
    },
    'bus_sleep_still_transmits': {
        'label': '버스 슬립 중 NM PDU 송신',
        'domain': 'SLEEP',
        'family': 'sleep',
        'switch': 'bus_sleep_still_transmits',
        'description': 'BS 에서 메시지 주기마다 NM PDU 를 계속 송신',
        'limitation': False,
        'expected_reasons': ['bus_sleep_still_transmits'],
        'expected_domains': ['SLEEP'],
        'fault_start_ms': 25900,
        'fault_end_ms': 28100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['SLEEP'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'bus_sleep_still_transmits': 200},
        'event_count_total': 200,
        'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
        'first_detection_time_ms': 27900,
        'detection_latency_ms': 2000,
        'last_event_time_ms': 27900,
        'recovery_time_ms': {'min': 28200.0, 'median': 28200.0, 'max': 28200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 28200,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15400,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '004e0e709dde58eb',
    },
    'passive_wakeup_ignored': {
        'label': '수동 기동 무시',
        'domain': 'RX',
        'family': 'rx',
        'switch': 'passive_wakeup_ignored',
        'description': 'BS 에서 피어 NM PDU(rm=1)를 받아도 기동하지 않는다',
        'limitation': False,
        'expected_reasons': ['passive_wakeup_ignored'],
        'expected_domains': ['RX'],
        'fault_start_ms': 29500,
        'fault_end_ms': 31700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RX'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'passive_wakeup_ignored': 4400},
        'event_count_total': 4400,
        'event_count_per_trial': {'min': 22.0, 'median': 22.0, 'max': 22.0},
        'first_detection_time_ms': 29500,
        'detection_latency_ms': 0,
        'last_event_time_ms': 31600,
        'recovery_time_ms': {'min': 31900.0, 'median': 31900.0, 'max': 31900.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 31900,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 14200,
            'nm_tx_rm1': 7200,
            'passive_wakes': 0,
            'releases': 800,
            'repeat_exits': 3600,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0031b9f9f6e7a48b',
    },
    'repeat_bit_ignored_in_ready_sleep': {
        'label': '슬립 준비에서 rm 비트 무시',
        'domain': 'RX',
        'family': 'rx',
        'switch': 'repeat_bit_ignored_in_ready_sleep',
        'description': 'RS 에서 rm=1 수신을 무시하고 RS 에 머문다',
        'limitation': False,
        'expected_reasons': ['repeat_bit_ignored_in_ready_sleep'],
        'expected_domains': ['RX'],
        'fault_start_ms': 33100,
        'fault_end_ms': 35300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RX'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'repeat_bit_ignored_in_ready_sleep': 1800},
        'event_count_total': 1800,
        'event_count_per_trial': {'min': 9.0, 'median': 9.0, 'max': 9.0},
        'first_detection_time_ms': 34100,
        'detection_latency_ms': 1000,
        'last_event_time_ms': 35100,
        'recovery_time_ms': {'min': 35400.0, 'median': 35400.0, 'max': 35400.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 35400,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15000,
            'nm_tx_rm1': 7200,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3600,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 200,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '004fa675b1695253',
    },
    'nm_rx_not_resetting_timeout': {
        'label': 'NM 수신이 타임아웃 미갱신',
        'domain': 'RX',
        'family': 'rx',
        'switch': 'nm_rx_not_resetting_timeout',
        'description': '피어 NM PDU 수신이 NM 타임아웃을 갱신하지 않는다',
        'limitation': False,
        'expected_reasons': ['nm_rx_not_resetting_timeout'],
        'expected_domains': ['RX'],
        'fault_start_ms': 36700,
        'fault_end_ms': 38900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RX'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'nm_rx_not_resetting_timeout': 2400},
        'event_count_total': 2400,
        'event_count_per_trial': {'min': 12.0, 'median': 12.0, 'max': 12.0},
        'first_detection_time_ms': 37700,
        'detection_latency_ms': 1000,
        'last_event_time_ms': 38800,
        'recovery_time_ms': {'min': 39100.0, 'median': 39100.0, 'max': 39100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 39100,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15000,
            'nm_tx_rm1': 7600,
            'passive_wakes': 400,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1800,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '01d881c68a9d3e24',
    },
    'error_passive_not_entered': {
        'label': '오류 수동 상태 미진입',
        'domain': 'CONFINE',
        'family': 'confine',
        'switch': 'error_passive_not_entered',
        'description': 'TEC > 127 에도 ERROR_PASSIVE 로 안 가고 ACTIVE 유지',
        'limitation': False,
        'expected_reasons': ['error_passive_not_entered'],
        'expected_domains': ['CONFINE'],
        'fault_start_ms': 40300,
        'fault_end_ms': 42500,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CONFINE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'error_passive_not_entered': 800},
        'event_count_total': 800,
        'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
        'first_detection_time_ms': 40600,
        'detection_latency_ms': 300,
        'last_event_time_ms': 40900,
        'recovery_time_ms': {'min': 41200.0, 'median': 41200.0, 'max': 41200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 41200,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 800,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00237aa5f1e2b3f2',
    },
    'bus_off_not_entered': {
        'label': '버스오프 미진입',
        'domain': 'CONFINE',
        'family': 'confine',
        'switch': 'bus_off_not_entered',
        'description': 'TEC > 255 에도 BUS_OFF 로 안 가고 PASSIVE 에 머문다',
        'limitation': False,
        'expected_reasons': ['bus_off_not_entered'],
        'expected_domains': ['CONFINE'],
        'fault_start_ms': 43900,
        'fault_end_ms': 46100,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CONFINE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'bus_off_not_entered': 3000},
        'event_count_total': 3000,
        'event_count_per_trial': {'min': 15.0, 'median': 15.0, 'max': 15.0},
        'first_detection_time_ms': 44600,
        'detection_latency_ms': 700,
        'last_event_time_ms': 46000,
        'recovery_time_ms': {'min': 46300.0, 'median': 46300.0, 'max': 46300.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 46300,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 800,
            'busoff_recovers': 800,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 800,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '0040648a97c7d5b7',
    },
    'bus_off_tx_allowed': {
        'label': '버스오프 중 NM PDU 송신',
        'domain': 'CONFINE',
        'family': 'confine',
        'switch': 'bus_off_tx_allowed',
        'description': 'BUS_OFF 동안에도 주기가 되면 NM PDU 를 송신한다',
        'limitation': False,
        'expected_reasons': ['bus_off_tx_allowed'],
        'expected_domains': ['CONFINE'],
        'fault_start_ms': 47500,
        'fault_end_ms': 49700,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['CONFINE'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'bus_off_tx_allowed': 400},
        'event_count_total': 400,
        'event_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
        'first_detection_time_ms': 48400,
        'detection_latency_ms': 900,
        'last_event_time_ms': 48900,
        'recovery_time_ms': {'min': 49200.0, 'median': 49200.0, 'max': 49200.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 49200,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15600,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '005a0ee0d791b671',
    },
    'recovery_early': {
        'label': '버스오프 복구 조기 완료',
        'domain': 'RECOVER',
        'family': 'recover',
        'switch': 'recovery_early',
        'description': '버스오프 복구를 스텝당 32개씩 세어 4스텝 일찍 끝낸다',
        'limitation': False,
        'expected_reasons': ['recovery_early'],
        'expected_domains': ['RECOVER'],
        'fault_start_ms': 51100,
        'fault_end_ms': 53300,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RECOVER'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'recovery_early': 2200},
        'event_count_total': 2200,
        'event_count_per_trial': {'min': 11.0, 'median': 11.0, 'max': 11.0},
        'first_detection_time_ms': 52200,
        'detection_latency_ms': 1100,
        'last_event_time_ms': 53200,
        'recovery_time_ms': {'min': 53500.0, 'median': 53500.0, 'max': 53500.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 53500,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 800,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '02ab3f4d223b8bd3',
    },
    'slow_recovery_delay_skipped': {
        'label': '느린 복구 지연 건너뜀',
        'domain': 'RECOVER',
        'family': 'recover',
        'switch': 'slow_recovery_delay_skipped',
        'description': '느린 복구 지연 400 ms 를 건너뛰고 바로 센다',
        'limitation': False,
        'expected_reasons': ['slow_recovery_delay_skipped'],
        'expected_domains': ['RECOVER'],
        'fault_start_ms': 54700,
        'fault_end_ms': 56900,
        'trials': 200,
        'detected': 200,
        'isolated': 200,
        'recovered': 200,
        'control_trials': 200,
        'control_false_alarms': 0,
        'affected_domains': ['RECOVER'],
        'blast_radius': 1,
        'extra_reasons': [],
        'fault_counts_total': {'slow_recovery_delay_skipped': 3000},
        'event_count_total': 3000,
        'event_count_per_trial': {'min': 15.0, 'median': 15.0, 'max': 15.0},
        'first_detection_time_ms': 55400,
        'detection_latency_ms': 700,
        'last_event_time_ms': 56800,
        'recovery_time_ms': {'min': 57100.0, 'median': 57100.0, 'max': 57100.0},
        'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
        'recovery_time_median_ms': 57100,
        'recovery_latency_median_ms': 300,
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 800,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 0,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '00c539e48512d730',
    },
    'arbitration_lost_unobservable': {
        'label': '중재 패배 표본(관측 밖)',
        'domain': '—',
        'family': '—',
        'switch': 'arbitration_lost_unobservable',
        'description': (
            'NM_TX 마다 중재 패배 표본 4개를 쌓지만 출력·상태는 기준과 같다'
        ),
        'limitation': True,
        'expected_reasons': ['arbitration_lost_unobservable'],
        'expected_domains': [],
        'fault_start_ms': 58300,
        'fault_end_ms': 60500,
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
        'ops': 28400,
        'checkpoints_total': 122400,
        'counters_ref': {
            'arb_lost_samples': 0,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'counters_flt': {
            'arb_lost_samples': 4000,
            'busoff_enters': 1000,
            'busoff_recovers': 1000,
            'err_passive_enters': 1000,
            'local_wakes': 3200,
            'nm_rx': 9400,
            'nm_tx': 15200,
            'nm_tx_rm1': 7600,
            'passive_wakes': 200,
            'releases': 800,
            'repeat_exits': 3800,
            'resets': 6800,
            'resumes': 0,
            'rm_reenters': 400,
            'sleep_enters': 600,
            'timeouts': 1600,
            'tx_error_bursts': 8000,
            'tx_errors': 32000,
        },
        'arb_lost_samples_flt': 4000,
        'out_of_window_false_alarm_trials': 0,
        'state_converged_end': 200,
        'distinct_digests': 200,
        'state_digest_end': '02bbb178b71ce151',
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
    'fault_events': 35000,
    'ops': 482800,
    'op_counts': {
        'ERR_BURST': 136000,
        'IDLE': 1598000,
        'NET_REQ_OFF': 17000,
        'NET_REQ_ON': 54400,
        'PEER_NM': 159800,
        'RESET': 115600,
    },
    'checkpoints': 2080800,
    'counters_ref': {
        'arb_lost_samples': 0,
        'busoff_enters': 17000,
        'busoff_recovers': 17000,
        'err_passive_enters': 17000,
        'local_wakes': 54400,
        'nm_rx': 159800,
        'nm_tx': 258400,
        'nm_tx_rm1': 129200,
        'passive_wakes': 3400,
        'releases': 13600,
        'repeat_exits': 64600,
        'resets': 115600,
        'resumes': 0,
        'rm_reenters': 6800,
        'sleep_enters': 10200,
        'timeouts': 27200,
        'tx_error_bursts': 136000,
        'tx_errors': 544000,
    },
    'counters_flt': {
        'arb_lost_samples': 4000,
        'busoff_enters': 16800,
        'busoff_recovers': 16800,
        'err_passive_enters': 16800,
        'local_wakes': 54200,
        'nm_rx': 159800,
        'nm_tx': 257400,
        'nm_tx_rm1': 127600,
        'passive_wakes': 3400,
        'releases': 13400,
        'repeat_exits': 63600,
        'resets': 115600,
        'resumes': 0,
        'rm_reenters': 6600,
        'sleep_enters': 10400,
        'timeouts': 27000,
        'tx_error_bursts': 136000,
        'tx_errors': 544000,
    },
    'arb_lost_samples_flt': 4000,
}

TRACE_CONTRACT: dict[str, Any] = {
    'scenario': 'recovery_early',
    'seed': 2117290152325032031,
    'first_phase': 'wake_ignored',
    'steps': 612,
    'event_count': 11,
    'fault_events': {'recovery_early': 11},
    'kinds': {'fault': 11, 'phase': 17, 'step': 612},
    'first_event_time_ms': 52200,
    'last_event_time_ms': 53200,
    'recovery_time_ms': 53500,
    'recovery_latency_ms': 300,
    'state_digest_end': '96af8e67a24a670c',
}

REPLAY_CONTRACT: dict[str, Any] = {
    'scenario': 'recovery_early',
    'seed': 2117290152325032031,
    'digest_a': '96af8e67a24a670c',
    'digest_b': '96af8e67a24a670c',
    'match': True,
}

TRACE_EVENT_COUNT: int = 11

TRACE_SEED: int = 2117290152325032031

SCENARIO_DIGESTS: dict[str, str] = {
    'wake_ignored': '00236415e1da172f',
    'wake_skips_repeat_message': '020d30542f55129d',
    'repeat_message_not_exited': '00757686517fb6de',
    'repeat_message_exits_early': '02c88354786bc36e',
    'repeat_bit_tx_missing': '001564991b46bda0',
    'ready_sleep_request_ignored': '01594111116bc68a',
    'nm_timeout_not_entered': '03839a2cc9b5f54d',
    'bus_sleep_still_transmits': '004e0e709dde58eb',
    'passive_wakeup_ignored': '0031b9f9f6e7a48b',
    'repeat_bit_ignored_in_ready_sleep': '004fa675b1695253',
    'nm_rx_not_resetting_timeout': '01d881c68a9d3e24',
    'error_passive_not_entered': '00237aa5f1e2b3f2',
    'bus_off_not_entered': '0040648a97c7d5b7',
    'bus_off_tx_allowed': '005a0ee0d791b671',
    'recovery_early': '02ab3f4d223b8bd3',
    'slow_recovery_delay_skipped': '00c539e48512d730',
    'arbitration_lost_unobservable': '02bbb178b71ce151',
}

SCENARIO_DISTINCT_DIGESTS: dict[str, int] = {
    'wake_ignored': 200,
    'wake_skips_repeat_message': 200,
    'repeat_message_not_exited': 200,
    'repeat_message_exits_early': 200,
    'repeat_bit_tx_missing': 200,
    'ready_sleep_request_ignored': 200,
    'nm_timeout_not_entered': 200,
    'bus_sleep_still_transmits': 200,
    'passive_wakeup_ignored': 200,
    'repeat_bit_ignored_in_ready_sleep': 200,
    'nm_rx_not_resetting_timeout': 200,
    'error_passive_not_entered': 200,
    'bus_off_not_entered': 200,
    'bus_off_tx_allowed': 200,
    'recovery_early': 200,
    'slow_recovery_delay_skipped': 200,
    'arbitration_lost_unobservable': 200,
}
# @@GOLDEN_BLOCK_END@@

# ── 채점 도우미 ──────────────────────────────────────────────────────────────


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
        actual_dict: dict[str, Any] = actual if isinstance(actual, dict) else {}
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
        actual_list: list[Any] = actual if isinstance(actual, list) else []
        _add(
            checks,
            group,
            f"{prefix}.__len__",
            f"{prefix} 행 수",
            len(expected),
            len(actual_list),
        )
        for idx, row in enumerate(expected):
            actual_row = actual_list[idx] if idx < len(actual_list) else None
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


def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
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
    _add(
        checks,
        group,
        "seed.base_identity",
        "기준 시드 합성 식별자 재계산",
        SEED_CONTRACT["base_identity"],
        pick_identity(base).as_dict(),
    )
    trace_seed = int(SEED_CONTRACT["trace_seed"])
    _add(
        checks,
        group,
        "seed.trace_identity",
        "대표 추적 시드 합성 식별자 재계산",
        SEED_CONTRACT["trace_identity"],
        pick_identity(trace_seed).as_dict(),
    )
    _add(
        checks,
        group,
        "seed.trace_seed_eq_contract",
        "대표 추적 시드 == 계약",
        TRACE_SEED,
        trace_seed,
    )
    _add(
        checks,
        group,
        "wilson.recompute_0_600",
        "Wilson 0/600 재계산",
        WILSON_CONTRACT["0/600"],
        list(wilson_interval_pct(0, 600)),
    )
    _add(
        checks,
        group,
        "wilson.recompute_200_200",
        "Wilson 200/200 재계산",
        WILSON_CONTRACT["200/200"],
        list(wilson_interval_pct(200, 200)),
    )
    _add(
        checks,
        group,
        "wilson.recompute_3200_3200",
        "Wilson 3200/3200 재계산",
        WILSON_CONTRACT["3200/3200"],
        list(wilson_interval_pct(3200, 3200)),
    )
    probes_actual = M.build_probe_vectors()
    _leaf_checks(checks, group, "probe", PROBE_CONTRACT, probes_actual)
    _add(
        checks,
        group,
        "probe.run_eq_computed",
        "run.json 프로브 == 지금 재계산",
        probes_actual,
        vec["probe_vectors"],
    )
    _add(
        checks,
        group,
        "probe.count",
        "프로브 행 수",
        len(PROBE_CONTRACT),
        len(probes_actual),
    )
    _add(
        checks,
        group,
        "constants.step_ms",
        "스텝 100 ms",
        STEP_MS,
        100,
    )
    _add(
        checks,
        group,
        "constants.phase_steps",
        "구간 36스텝",
        PHASE_STEPS,
        36,
    )
    _add(
        checks,
        group,
        "constants.total_steps",
        "전체 612스텝",
        TOTAL_STEPS,
        PHASE_STEPS * len(SCENARIO_ORDER),
    )
    _add(
        checks,
        group,
        "constants.total_ms",
        "전체 61,200 ms",
        TOTAL_MS,
        TOTAL_STEPS * STEP_MS,
    )
    _add(
        checks,
        group,
        "constants.window",
        "결함 창 [7, 29) 스텝",
        [WINDOW_START_STEP, WINDOW_END_STEP],
        [7, 29],
    )
    _add(
        checks,
        group,
        "constants.timers",
        "합성 NM 타이머(ms)",
        [
            NM_MSG_CYCLE_MS,
            NM_REPEAT_MS,
            NM_REPEAT_EARLY_MS,
            NM_TIMEOUT_MS,
            NM_WAIT_BUS_SLEEP_MS,
            SLOW_RECOVERY_DELAY_MS,
        ],
        [500, 600, 200, 1500, 500, 400],
    )
    _add(
        checks,
        group,
        "constants.boff",
        "버스오프 복구 합성 단위",
        [BOFF_RECOVER_SEQ, BOFF_PER_STEP, BOFF_EARLY_PER_STEP],
        [128, 16, 32],
    )
    _add(
        checks,
        group,
        "constants.error_confinement",
        "오류 구속 합성 값",
        [ERR_BURST_COUNT, TEC_TX_ERR, TEC_PASSIVE_TH, TEC_BUSOFF_TH, REC_PASSIVE_TH],
        [4, 8, 127, 255, 127],
    )
    _add(
        checks,
        group,
        "constants.arb_lost",
        "NM_TX 당 중재 패배 표본",
        ARB_LOST_SAMPLES_PER_TX,
        4,
    )
    _add(
        checks,
        group,
        "constants.latch",
        "래치 300 ms",
        ANOMALY_LATCH_MS,
        300,
    )
    _add(
        checks,
        group,
        "constants.scenario_order",
        "시나리오 순서 계약",
        list(SCENARIO_ORDER),
        list(M.SCENARIO_ORDER),
    )


# ── 정상 3갈래 ───────────────────────────────────────────────────────────────


def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "normal"
    normal = run["normal"]
    _leaf_checks(checks, group, "normal", NORMAL_CONTRACT, normal)
    _add(
        checks,
        group,
        "normal.false_alarms_zero",
        "정상 3갈래 오탐 0",
        0,
        normal["false_alarms"],
    )
    _add(
        checks,
        group,
        "normal.trials",
        "정상 시행 600",
        600,
        normal["trials"],
    )
    _add(
        checks,
        group,
        "normal.families",
        "정상 갈래 3종",
        sorted(M.NORMAL_FAMILIES),
        sorted(normal["families"].keys()),
    )
    for family in M.NORMAL_FAMILIES:
        fam = normal["families"][family]
        _add(
            checks,
            group,
            f"normal.{family}.fa",
            f"{family} 오탐 0",
            0,
            fam["false_alarms"],
        )
        _add(
            checks,
            group,
            f"normal.{family}.trials",
            f"{family} 시행 200",
            200,
            fam["trials"],
        )
    counters = normal["counters_ref_total"]
    _add(
        checks,
        group,
        "normal.event_count_zero",
        "정상 결함 이벤트 0",
        0,
        normal["event_count_total"],
    )
    _add(
        checks,
        group,
        "normal.tx_errors_eq",
        "정상 송신 오류 == 버스트 × 4",
        counters["tx_error_bursts"] * ERR_BURST_COUNT,
        counters["tx_errors"],
    )
    _add(
        checks,
        group,
        "normal.busoff_balance",
        "정상 버스오프 진입 == 복구",
        counters["busoff_enters"],
        counters["busoff_recovers"],
    )
    _add(
        checks,
        group,
        "normal.err_passive_eq_busoff",
        "정상 오류 수동 진입 == 버스오프 진입",
        counters["busoff_enters"],
        counters["err_passive_enters"],
    )
    _add(
        checks,
        group,
        "normal.arb_lost_zero",
        "정상 중재 패배 표본 0",
        0,
        counters["arb_lost_samples"],
    )


# ── 시나리오 17종 ────────────────────────────────────────────────────────────


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "scenario"
    scn = run["scenarios"]
    for key in run["scenario_order"]:
        s = scn[key]
        expected = SCENARIO_CONTRACT[key]
        actual = {field: s.get(field) for field in expected}
        _leaf_checks(checks, group, f"scenario.{key}", expected, actual)
        limit = bool(s["limitation"])
        _add(
            checks,
            group,
            f"scenario.{key}.expected_reason",
            f"{key} 기대 사유 == 스위치 이름",
            [s["switch"]],
            s["expected_reasons"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.domain_map",
            f"{key} 기대 도메인",
            [] if limit else [FAULT_DOMAINS[key]],
            s["expected_domains"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.control_false",
            f"{key} 같은 시드 대조 오탐 0",
            0,
            s["control_false_alarms"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.out_of_window",
            f"{key} 창 밖 오탐 0",
            0,
            s["out_of_window_false_alarm_trials"],
        )
        _add(
            checks,
            group,
            f"scenario.{key}.converged",
            f"{key} 종료 상태 수렴 200/200",
            s["trials"],
            s["state_converged_end"],
        )
        if limit:
            _add(
                checks,
                group,
                f"scenario.{key}.not_detected",
                f"{key} 의도된 한계 탐지 0",
                0,
                s["detected"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.no_events",
                f"{key} 결함 이벤트 0",
                0,
                s["event_count_total"],
            )
        else:
            _add(
                checks,
                group,
                f"scenario.{key}.detected_all",
                f"{key} 탐지 200/200",
                s["trials"],
                s["detected"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.isolated_all",
                f"{key} 격리 200/200",
                s["trials"],
                s["isolated"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.recovered_all",
                f"{key} 복구 200/200",
                s["trials"],
                s["recovered"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.reason_only",
                f"{key} 사유 <= 기대 사유",
                s["expected_reasons"],
                sorted(s["fault_counts_total"].keys()),
            )
            _add(
                checks,
                group,
                f"scenario.{key}.domain_only",
                f"{key} 영향 도메인 == 기대",
                s["expected_domains"],
                s["affected_domains"],
            )
            _add(
                checks,
                group,
                f"scenario.{key}.latency_ge_zero",
                f"{key} 탐지 지연 >= 0",
                True,
                int(s["detection_latency_ms"]) >= 0,
            )
            _add(
                checks,
                group,
                f"scenario.{key}.recovery_ge_latch",
                f"{key} 복구 - 마지막 이벤트 >= 래치",
                True,
                int(s["recovery_latency_median_ms"]) >= ANOMALY_LATCH_MS,
            )
        _add(
            checks,
            group,
            f"scenario.{key}.digest_distinct",
            f"{key} 시행 다이제스트 200개 모두 다름",
            s["trials"],
            s["distinct_digests"],
        )
    totals = run["totals"]
    _leaf_checks(checks, group, "totals", TOTALS_CONTRACT, totals)
    _add(
        checks,
        group,
        "totals.detected_all",
        "탐지 3,200/3,200",
        3200,
        totals["detected"],
    )
    _add(
        checks,
        group,
        "totals.rate_100",
        "탐지율 100.0 %",
        100.0,
        totals["detection_rate_pct"],
    )
    _add(
        checks,
        group,
        "totals.limitation_zero",
        "한계 탐지 0/200",
        0,
        totals["limitation_detected"],
    )
    _add(
        checks,
        group,
        "totals.control_zero",
        "대조 오탐 0/3,400",
        0,
        totals["control_false_alarms"],
    )


# ── 골든 계약 ────────────────────────────────────────────────────────────────


def _scenario_meta_actual(run: dict[str, Any], key: str) -> dict[str, Any]:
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


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "contract"
    meta_actual = {
        "title": run["title"],
        "experiment": run["experiment"],
        "schema_version": run["schema_version"],
        "base_seed": run["base_seed"],
        "scenario_order": run["scenario_order"],
        "scenario_meta": {
            key: _scenario_meta_actual(run, key) for key in run["scenario_order"]
        },
    }
    _leaf_checks(checks, group, "contract.meta", META_CONTRACT, meta_actual)
    for key in run["scenario_order"]:
        expected = SCENARIO_CONTRACT[key]
        actual = {field: run["scenarios"][key].get(field) for field in expected}
        _leaf_checks(
            checks,
            group,
            f"contract.scenario.{key}",
            expected,
            actual,
        )
    _leaf_checks(checks, group, "contract.totals", TOTALS_CONTRACT, run["totals"])
    trace = run["vectors"]["trace"]
    trace_actual = {field: trace.get(field) for field in TRACE_CONTRACT}
    _leaf_checks(checks, group, "contract.trace", TRACE_CONTRACT, trace_actual)
    _leaf_checks(
        checks,
        group,
        "contract.replay",
        REPLAY_CONTRACT,
        run["vectors"]["replay"],
    )
    digests_actual = {
        k: run["scenarios"][k]["state_digest_end"] for k in run["scenario_order"]
    }
    _leaf_checks(checks, group, "contract.digests", SCENARIO_DIGESTS, digests_actual)
    distinct_actual = {
        k: run["scenarios"][k]["distinct_digests"] for k in run["scenario_order"]
    }
    _leaf_checks(
        checks,
        group,
        "contract.distinct_digests",
        SCENARIO_DISTINCT_DIGESTS,
        distinct_actual,
    )
    _add(
        checks,
        group,
        "contract.trace_event_count",
        "대표 추적 이벤트 수 계약",
        TRACE_EVENT_COUNT,
        trace["event_count"],
    )
    _add(
        checks,
        group,
        "contract.trace_seed",
        "대표 추적 시드 계약",
        TRACE_SEED,
        trace["seed"],
    )
    _add(
        checks,
        group,
        "contract.domain_order",
        "도메인 순서 계약",
        list(DOMAIN_ORDER),
        list(MD.DOMAIN_ORDER),
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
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
    trace_spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    replayed = M._run_timeline(
        int(rep["seed"]),
        faults=frozenset({trace_spec.switch}),
        f_start=trace_spec.fault_start_ms,
        f_end=trace_spec.fault_end_ms,
        phases=M.ALL_PHASES,
    )
    _add(
        checks,
        group,
        "replay.digest",
        "지금 다시 돌린 종료 다이제스트 일치",
        trace["state_digest_end"],
        replayed["state_digest_end"],
    )
    _add(
        checks,
        group,
        "replay.first_event",
        "지금 다시 돌린 첫 어긋남 시각 일치",
        trace["first_event_time_ms"],
        replayed["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.last_event",
        "지금 다시 돌린 마지막 어긋남 시각 일치",
        trace["last_event_time_ms"],
        replayed["last_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.recovery",
        "지금 다시 돌린 복구 시각 일치",
        trace["recovery_time_ms"],
        replayed["recovery_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_reasons",
        "지금 다시 돌린 사유 일치",
        sorted(trace["fault_events"].keys()),
        replayed["seen_reasons"],
    )
    _add(
        checks,
        group,
        "replay.recomputed_ops",
        "지금 다시 돌린 조작 수 일치",
        scn[M.TRACE_SCENARIO]["ops"] // DEFAULT_TRIALS,
        replayed["ops"],
    )
    base = int(SEED_CONTRACT["base_seed"])
    control_seed = M._trial_seed(base, 1, 0)
    control = M.run_control(M.SCENARIOS[0], control_seed, 0)
    _add(
        checks,
        group,
        "replay.control_zero_events",
        "첫 시나리오 같은 시드 대조 오탐 0",
        0,
        control["event_count"],
    )
    _add(
        checks,
        group,
        "replay.control_converged",
        "첫 시나리오 같은 시드 대조 종료 수렴",
        True,
        control["state_converged_end"],
    )
    monitor = NmMonitor()
    ref_view = (("BS", "ACTIVE", 0, 0, 0, 0), ("x",))
    flt_view = (("BS", "ACTIVE", 0, 0, 0, 0), ("y",))
    events = monitor.checkpoint(
        100, "NET_REQ_ON", ref_view=ref_view, flt_view=flt_view
    )
    _add(
        checks,
        group,
        "replay.monitor_open_silent",
        "어긋남 시작 스텝은 epoch 닫힘 전까지 이벤트 없음",
        [],
        events,
    )
    closed = monitor.checkpoint(
        200, "NET_REQ_ON", ref_view=ref_view, flt_view=ref_view
    )
    _add(
        checks,
        group,
        "replay.monitor_close_emits",
        "수렴 스텝에서 epoch 1건 닫힘",
        1,
        len(closed),
    )
    _add(
        checks,
        group,
        "replay.monitor_epoch_count",
        "epoch 수 1",
        1,
        monitor.epoch_count,
    )
    probe_row = M._probe_run([(1, M._net_on())], until=8)
    _add(
        checks,
        group,
        "replay.probe_wake_local_cycle",
        "wake_local_cycle 프로브 재계산",
        PROBE_CONTRACT[
            [r["name"] for r in PROBE_CONTRACT].index("wake_local_cycle")
        ]["detail"],
        f"{probe_row[0]} || {probe_row[1]}",
    )
    seg = Segment(pick_identity(BASE_SEED))
    seg.faults = EMPTY_FAULTS
    seg.step(M._net_on(), 1)
    seg.step((MD.OP_IDLE, 0, 0), 2)
    _add(
        checks,
        group,
        "replay.segment_wake_rm",
        "기준 노드 로컬 기동 뒤 REPEAT_MESSAGE",
        "RM",
        seg.state_key()[0],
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
        row = groups.setdefault(check["group"], {"total": 0, "passed": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #29 — CAN NM 상태 전이·버스오프 복구 감독",
        (
            "가상 CAN NM·버스오프 결함 주입 게이트 — "
            f"{summary['verdict']} ({summary['passed']}/{summary['total']})"
        ),
        "",
        ("| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 |"),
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
        description="차량 SW QA #29 CAN NM 상태 전이·버스오프 복구 감독 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(trials=args.trials, normal_trials=args.normal_trials)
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
