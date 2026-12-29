"""차량 SW QA #30 — 다중 노드 CAN NM 경합·페이로드 비트 검증 결함 주입 게이트.

run.json(또는 --from-json)을 다섯 그룹(모델·벡터, 정상 3갈래, 시나리오 17종,
골든 계약, 재현)으로 채점한다. 하나라도 어긋나면 종료 코드 1이다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.nm_contention import nm_contention_model as MD
from experiments.vehicle_sw.nm_contention import nm_contention_sim as M
from experiments.vehicle_sw.nm_contention.nm_contention_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    CBV_AWB,
    CBV_PNI,
    CBV_RMR,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    ERR_COUNTER_STEP,
    NUM_NODES,
    NUM_PHASES,
    PDU_LEN,
    PHASE_STEPS,
    REC_PASSIVE_TH,
    RX_ERR_BURST_COUNT,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    TEC_PASSIVE_TH,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-nm30/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-nm30/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-nm30/gate-run.txt")

# @@CONTRACT_BEGIN@@
CONTRACT: dict[str, Any] = {
    'meta': {
        'schema_version': 1,
        'module_number': 30,
        'title': '차량 SW QA #30: 다중 노드 NM 경합과 NM PDU 페이로드 비트 검증',
        'experiment': 'vehicle_sw/nm_contention',
        'base_seed': 20261253,
        'trials': 200,
        'normal_trials': 200,
        'scenario_order': [
            'arb_lost_not_retried',
            'arb_winner_highest_id',
            'arb_lost_counts_tec',
            'arb_collision_allowed',
            'awb_missing',
            'awb_sticky',
            'passive_wake_sets_awb',
            'rmr_bit_missing',
            'rmr_bit_stuck_rs',
            'src_id_wrong',
            'reserved_bits_nonzero',
            'payload_len_short',
            'rx_error_not_counted',
            'rx_error_counts_tec',
            'rec_passive_not_entered',
            'rec_not_decrementing',
            'bus_load_sample_unobservable',
        ],
    },
    'thresholds': {
        'step_ms': 100,
        'phase_steps': 36,
        'num_phases': 17,
        'total_steps': 612,
        'total_ms': 61200,
        'window_start_step': 7,
        'window_end_step': 29,
        'window_ms': 2200,
        'anomaly_latch_ms': 300,
        'num_nodes': 4,
        'nm_msg_cycle_ms': 500,
        'nm_repeat_ms': 600,
        'nm_timeout_ms': 1500,
        'nm_wait_bus_sleep_ms': 500,
        'err_counter_step': 8,
        'rx_err_burst_count': 4,
        'tec_passive_th': 127,
        'rec_passive_th': 127,
        'pdu_len': 8,
        'target_scenarios': 16,
        'limitation_scenarios': 1,
        'normal_families': 3,
        'trials_per_scenario': 200,
        'detection_floor_pct': 100.0,
        'false_alarm_ceiling_pct': 0.0,
    },
    'policy': {
        'module_number': 30,
        'title': '차량 SW QA #30: 다중 노드 NM 경합과 NM PDU 페이로드 비트 검증',
        'experiment': 'vehicle_sw/nm_contention',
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
        'num_nodes': 4,
        'timers_ms': {
            'nm_msg_cycle': 500,
            'nm_repeat': 600,
            'nm_timeout': 1500,
            'nm_wait_bus_sleep': 500,
        },
        'counters': {
            'err_counter_step': 8,
            'rx_err_burst_count': 4,
            'tec_passive_th': 127,
            'rec_passive_th': 127,
        },
        'pdu': {'len': 8, 'cbv_rmr': 1, 'cbv_awb': 2, 'cbv_pni': 4},
        'nm_states': ['BS', 'PBS', 'RM', 'NO', 'RS'],
        'nm_awake': ['RM', 'NO', 'RS'],
        'err_states': ['ACTIVE', 'PASSIVE'],
        'addr_pools': {
            'node': ['21', '24', '2A', '31'],
            'peer': ['22', '23', '25', '26'],
        },
        'schedule': {'op_steps': 72, 'idle_steps': 540},
        'domain_order': ['CONTEND', 'WAKE', 'PAYLOAD', 'RXERR'],
        'scenario_order': [
            'arb_lost_not_retried',
            'arb_winner_highest_id',
            'arb_lost_counts_tec',
            'arb_collision_allowed',
            'awb_missing',
            'awb_sticky',
            'passive_wake_sets_awb',
            'rmr_bit_missing',
            'rmr_bit_stuck_rs',
            'src_id_wrong',
            'reserved_bits_nonzero',
            'payload_len_short',
            'rx_error_not_counted',
            'rx_error_counts_tec',
            'rec_passive_not_entered',
            'rec_not_decrementing',
            'bus_load_sample_unobservable',
        ],
        'normal_families': [
            'normal_full_flow',
            'normal_contend_wake',
            'normal_payload_rxerr',
        ],
    },
    'seeds': {
        'base_seed': '20261253',
        'seed_for_0': 'A44884835889FA95',
        'seed_for_1': 'BF895707D089E4C1',
        'trace_seed': '4132809988524511788',
        'base_identity': {
            'node_addr': '2A',
            'peer_addrs': '22,25,23',
            'vin_tag': 'B391',
        },
        'trace_identity': {
            'node_addr': '24',
            'peer_addrs': '25,26,22',
            'vin_tag': 'C85E',
        },
    },
    'wilson': {
        '0/600': [0.0, 0.6362],
        '0/200': [0.0, 1.8845],
        '200/200': [98.1155, 100.0],
        '0/3200': [0.0, 0.1199],
        '3200/3200': [99.8801, 100.0],
        '0/3400': [0.0, 0.1129],
        '0/4200': [0.0, 0.0914],
    },
    'probes': [
        {
            'name': 'empty_view',
            'detail': (
                '- || A:BS/ACTIVE/tec=0/rec=0/req=0 B:BS/ACTIVE/tec=0/rec=0/req=0 C'
                ':BS/ACTIVE/tec=0/rec=0/req=0 D:BS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'wake_local_first_tx',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive || A:RM/ACTIVE/tec=0/rec=0/r'
                'eq=1 B:RM/ACTIVE/tec=0/rec=0/req=0 C:RM/ACTIVE/tec=0/rec=0/req=0 D'
                ':RM/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'wake_local_contention',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 || A:RM/ACTIVE/tec=0/rec=0/req=1 B:RM'
                '/ACTIVE/tec=0/rec=0/req=0 C:RM/ACTIVE/tec=0/rec=0/req=0 D:RM/ACTIV'
                'E/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'all_wake_4way_contention',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 ARB_LOST 25 '
                '; @1 ARB_LOST 23 ; @2 TX 22 cbv=03 len=8 ; @2 ARB_LOST 25 ; @2 ARB'
                '_LOST 23 ; @3 TX 25 cbv=03 len=8 ; @3 ARB_LOST 23 ; @4 TX 23 cbv=0'
                '3 len=8 || A:RM/ACTIVE/tec=0/rec=0/req=1 B:RM/ACTIVE/tec=0/rec=0/r'
                'eq=1 C:RM/ACTIVE/tec=0/rec=0/req=1 D:RM/ACTIVE/tec=0/rec=0/req=1'
            ),
        },
        {
            'name': 'wake_release_to_ready_sleep',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=RS ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 || A:RS/ACTIVE/te'
                'c=0/rec=0/req=0 B:RS/ACTIVE/tec=0/rec=0/req=0 C:RS/ACTIVE/tec=0/re'
                'c=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'timeout_to_bus_sleep',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=RS ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00'
                ' len=8 ; @9 TX 23 cbv=00 len=8 ; @11 TX 2A cbv=00 len=8 ; @12 TX 2'
                '2 cbv=00 len=8 ; @13 TX 25 cbv=00 len=8 ; @14 TX 23 cbv=00 len=8 ;'
                ' @16 TX 2A cbv=00 len=8 ; @17 TX 22 cbv=00 len=8 ; @18 TX 25 cbv=0'
                '0 len=8 ; @19 TX 23 cbv=00 len=8 ; @21 TX 2A cbv=00 len=8 ; @22 TX'
                ' 22 cbv=00 len=8 ; @23 TX 25 cbv=00 len=8 ; @24 TX 23 cbv=00 len=8'
                ' || A:RS/ACTIVE/tec=0/rec=0/req=0 B:RS/ACTIVE/tec=0/rec=0/req=0 C:'
                'RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'rx_err_to_passive',
            'detail': (
                '@0 ERR rx 2A rec=32 tec=0 ; @1 ERR rx 2A rec=64 tec=0 ; @2 ERR rx '
                '2A rec=96 tec=0 ; @3 ERR rx 2A rec=128 tec=0 ; @3 ERR_PASSIVE 2A t'
                'ec=0 rec=128 ; @4 ERR rx 2A rec=160 tec=0 || A:BS/PASSIVE/tec=0/re'
                'c=160/req=0 B:BS/ACTIVE/tec=0/rec=0/req=0 C:BS/ACTIVE/tec=0/rec=0/'
                'req=0 D:BS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'rx_err_decay_after_rx',
            'detail': (
                '@0 ERR rx 2A rec=32 tec=0 ; @1 ERR rx 2A rec=64 tec=0 ; @2 ERR rx '
                '2A rec=96 tec=0 ; @3 ERR rx 2A rec=128 tec=0 ; @3 ERR_PASSIVE 2A t'
                'ec=0 rec=128 ; @4 ERR rx 2A rec=160 tec=0 ; @5 WAKE 2A local ; @5 '
                'TX 2A cbv=03 len=8 ; @5 WAKE 22 passive ; @5 WAKE 25 passive ; @5 '
                'WAKE 23 passive ; @6 TX 22 cbv=01 len=8 ; @6 ARB_LOST 25 ; @6 ARB_'
                'LOST 23 ; @7 TX 25 cbv=01 len=8 ; @7 ARB_LOST 23 ; @8 TX 23 cbv=01'
                ' len=8 ; @10 TX 2A cbv=01 len=8 || A:RM/PASSIVE/tec=0/rec=157/req='
                '1 B:RM/ACTIVE/tec=0/rec=0/req=0 C:RM/ACTIVE/tec=0/rec=0/req=0 D:RM'
                '/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_arb_lost_not_retried',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 ARB_LOST 25 '
                '; @1 ARB_LOST 23 ; @6 TX 2A cbv=01 len=8 ; @6 ARB_LOST 22 ; @6 ARB'
                '_LOST 25 ; @6 ARB_LOST 23 ; @7 REPEAT_EXIT 2A to=NO ; @7 REPEAT_EX'
                'IT 22 to=NO ; @7 REPEAT_EXIT 25 to=NO ; @7 REPEAT_EXIT 23 to=NO ||'
                ' A:NO/ACTIVE/tec=0/rec=0/req=1 B:NO/ACTIVE/tec=0/rec=0/req=1 C:NO/'
                'ACTIVE/tec=0/rec=0/req=1 D:NO/ACTIVE/tec=0/rec=0/req=1'
            ),
        },
        {
            'name': 'fault_arb_winner_highest_id',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 23 cbv=03 len=8 ; @1 ARB_LOST 2A ; @1 ARB_LOST 22 '
                '; @1 ARB_LOST 25 ; @2 TX 25 cbv=03 len=8 ; @2 ARB_LOST 2A ; @2 ARB'
                '_LOST 22 ; @3 TX 22 cbv=03 len=8 ; @3 ARB_LOST 2A ; @4 TX 2A cbv=0'
                '3 len=8 ; @6 TX 23 cbv=01 len=8 ; @7 REPEAT_EXIT 2A to=NO ; @7 REP'
                'EAT_EXIT 22 to=NO ; @7 REPEAT_EXIT 25 to=NO ; @7 REPEAT_EXIT 23 to'
                '=NO ; @7 TX 25 cbv=00 len=8 ; @8 TX 22 cbv=00 len=8 ; @9 TX 2A cbv'
                '=00 len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:NO/ACTIVE/tec=0/rec=0'
                '/req=1 C:NO/ACTIVE/tec=0/rec=0/req=1 D:NO/ACTIVE/tec=0/rec=0/req=1'
            ),
        },
        {
            'name': 'fault_arb_lost_counts_tec',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 ARB_LOST 25 '
                '; @1 ARB_LOST 23 ; @2 TX 22 cbv=03 len=8 ; @2 ARB_LOST 25 ; @2 ARB'
                '_LOST 23 ; @3 TX 25 cbv=03 len=8 ; @3 ARB_LOST 23 ; @4 TX 23 cbv=0'
                '3 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_EXIT 2A to=NO ; @7 REP'
                'EAT_EXIT 22 to=NO ; @7 REPEAT_EXIT 25 to=NO ; @7 REPEAT_EXIT 23 to'
                '=NO ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00 len=8 ; @9 TX 23 cbv'
                '=00 len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:NO/ACTIVE/tec=6/rec=0'
                '/req=1 C:NO/ACTIVE/tec=14/rec=0/req=1 D:NO/ACTIVE/tec=22/rec=0/req'
                '=1'
            ),
        },
        {
            'name': 'fault_arb_collision_allowed',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 TX 22 cbv=03'
                ' len=8 COLLISION ; @1 ARB_LOST 25 ; @1 TX 25 cbv=03 len=8 COLLISIO'
                'N ; @1 ARB_LOST 23 ; @1 TX 23 cbv=03 len=8 COLLISION ; @6 TX 2A cb'
                'v=01 len=8 ; @6 ARB_LOST 22 ; @6 TX 22 cbv=01 len=8 COLLISION ; @6'
                ' ARB_LOST 25 ; @6 TX 25 cbv=01 len=8 COLLISION ; @6 ARB_LOST 23 ; '
                '@6 TX 23 cbv=01 len=8 COLLISION ; @7 REPEAT_EXIT 2A to=NO ; @7 REP'
                'EAT_EXIT 22 to=NO ; @7 REPEAT_EXIT 25 to=NO ; @7 REPEAT_EXIT 23 to'
                '=NO || A:NO/ACTIVE/tec=0/rec=0/req=1 B:NO/ACTIVE/tec=0/rec=0/req=1'
                ' C:NO/ACTIVE/tec=0/rec=0/req=1 D:NO/ACTIVE/tec=0/rec=0/req=1'
            ),
        },
        {
            'name': 'fault_awb_missing',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=01 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00'
                ' len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/rec=0/re'
                'q=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_awb_sticky',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 ; @6 TX 2A cbv=03 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00'
                ' len=8 ; @9 TX 23 cbv=00 len=8 ; @11 TX 2A cbv=02 len=8 ; @12 TX 2'
                '2 cbv=00 len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/'
                'rec=0/req=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/'
                'req=0'
            ),
        },
        {
            'name': 'fault_passive_wake_sets_awb',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=03 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=03 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=03 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00'
                ' len=8 ; @9 TX 23 cbv=00 len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:'
                'RS/ACTIVE/tec=0/rec=0/req=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACT'
                'IVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rmr_bit_missing',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=02 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=00 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=00 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=00 len=8 ; @6 TX 2A cbv=00 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00'
                ' len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/rec=0/re'
                'q=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rmr_bit_stuck_rs',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=RS ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=01 len=8 ; @7 RM_REENTER 2'
                'A ; @7 RM_REENTER 25 ; @7 RM_REENTER 23 ; @8 TX 2A cbv=01 len=8 ; '
                '@8 ARB_LOST 25 ; @8 ARB_LOST 23 ; @8 RM_REENTER 22 ; @9 TX 22 cbv='
                '01 len=8 ; @9 ARB_LOST 25 ; @9 ARB_LOST 23 ; @10 TX 25 cbv=01 len='
                '8 ; @10 ARB_LOST 23 ; @11 TX 23 cbv=01 len=8 ; @13 REPEAT_EXIT 2A '
                'to=RS ; @13 REPEAT_EXIT 25 to=RS ; @13 REPEAT_EXIT 23 to=RS ; @13 '
                'TX 2A cbv=01 len=8 ; @13 RM_REENTER 25 ; @13 RM_REENTER 23 ; @14 R'
                'EPEAT_EXIT 22 to=RS ; @14 TX 22 cbv=01 len=8 ; @14 ARB_LOST 25 ; @'
                '14 ARB_LOST 23 ; @14 RM_REENTER 2A || A:RM/ACTIVE/tec=0/rec=0/req='
                '0 B:RS/ACTIVE/tec=0/rec=0/req=0 C:RM/ACTIVE/tec=0/rec=0/req=0 D:RM'
                '/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_src_id_wrong',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 6A cbv=03 len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 62 cbv=01 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 65 cbv=01 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 63 cbv=01 len=8 ; @6 TX 6A cbv=01 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 62 cbv=00 len=8 ; @8 TX 65 cbv=00'
                ' len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/rec=0/re'
                'q=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_reserved_bits_nonzero',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=0B len=8 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=09 len=8 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=09 len=8 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=09 len=8 ; @6 TX 2A cbv=09 len=8 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=08 len=8 ; @8 TX 25 cbv=08'
                ' len=8 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/rec=0/re'
                'q=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_payload_len_short',
            'detail': (
                '@1 WAKE 2A local ; @1 TX 2A cbv=03 len=6 ; @1 WAKE 22 passive ; @1'
                ' WAKE 25 passive ; @1 WAKE 23 passive ; @2 TX 22 cbv=01 len=6 ; @2'
                ' ARB_LOST 25 ; @2 ARB_LOST 23 ; @3 TX 25 cbv=01 len=6 ; @3 ARB_LOS'
                'T 23 ; @4 TX 23 cbv=01 len=6 ; @6 TX 2A cbv=01 len=6 ; @7 REPEAT_E'
                'XIT 2A to=NO ; @7 REPEAT_EXIT 22 to=RS ; @7 REPEAT_EXIT 25 to=RS ;'
                ' @7 REPEAT_EXIT 23 to=RS ; @7 TX 22 cbv=00 len=6 ; @8 TX 25 cbv=00'
                ' len=6 || A:NO/ACTIVE/tec=0/rec=0/req=1 B:RS/ACTIVE/tec=0/rec=0/re'
                'q=0 C:RS/ACTIVE/tec=0/rec=0/req=0 D:RS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rx_error_not_counted',
            'detail': (
                '@0 ERR rx 2A rec=0 tec=0 ; @1 ERR rx 2A rec=0 tec=0 ; @2 ERR rx 2A'
                ' rec=0 tec=0 ; @3 ERR rx 2A rec=0 tec=0 ; @4 ERR rx 2A rec=0 tec=0'
                ' || A:BS/ACTIVE/tec=0/rec=0/req=0 B:BS/ACTIVE/tec=0/rec=0/req=0 C:'
                'BS/ACTIVE/tec=0/rec=0/req=0 D:BS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rx_error_counts_tec',
            'detail': (
                '@0 ERR rx 2A rec=0 tec=32 ; @1 ERR rx 2A rec=0 tec=64 ; @2 ERR rx '
                '2A rec=0 tec=96 ; @3 ERR rx 2A rec=0 tec=128 ; @3 ERR_PASSIVE 2A t'
                'ec=128 rec=0 ; @4 ERR rx 2A rec=0 tec=160 || A:BS/PASSIVE/tec=160/'
                'rec=0/req=0 B:BS/ACTIVE/tec=0/rec=0/req=0 C:BS/ACTIVE/tec=0/rec=0/'
                'req=0 D:BS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rec_passive_not_entered',
            'detail': (
                '@0 ERR rx 2A rec=32 tec=0 ; @1 ERR rx 2A rec=64 tec=0 ; @2 ERR rx '
                '2A rec=96 tec=0 ; @3 ERR rx 2A rec=128 tec=0 ; @4 ERR rx 2A rec=16'
                '0 tec=0 || A:BS/ACTIVE/tec=0/rec=160/req=0 B:BS/ACTIVE/tec=0/rec=0'
                '/req=0 C:BS/ACTIVE/tec=0/rec=0/req=0 D:BS/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_rec_not_decrementing',
            'detail': (
                '@0 ERR rx 2A rec=32 tec=0 ; @1 ERR rx 2A rec=64 tec=0 ; @2 ERR rx '
                '2A rec=96 tec=0 ; @3 ERR rx 2A rec=128 tec=0 ; @3 ERR_PASSIVE 2A t'
                'ec=0 rec=128 ; @4 ERR rx 2A rec=160 tec=0 ; @5 WAKE 2A local ; @5 '
                'TX 2A cbv=03 len=8 ; @5 WAKE 22 passive ; @5 WAKE 25 passive ; @5 '
                'WAKE 23 passive ; @6 TX 22 cbv=01 len=8 ; @6 ARB_LOST 25 ; @6 ARB_'
                'LOST 23 ; @7 TX 25 cbv=01 len=8 ; @7 ARB_LOST 23 ; @8 TX 23 cbv=01'
                ' len=8 ; @10 TX 2A cbv=01 len=8 || A:RM/PASSIVE/tec=0/rec=160/req='
                '1 B:RM/ACTIVE/tec=0/rec=0/req=0 C:RM/ACTIVE/tec=0/rec=0/req=0 D:RM'
                '/ACTIVE/tec=0/rec=0/req=0'
            ),
        },
        {
            'name': 'fault_limit_bus_load_sample',
            'detail': (
                '@1 WAKE 2A local ; @1 WAKE 22 local ; @1 WAKE 25 local ; @1 WAKE 2'
                '3 local ; @1 TX 2A cbv=03 len=8 ; @1 ARB_LOST 22 ; @1 ARB_LOST 25 '
                '; @1 ARB_LOST 23 ; @2 TX 22 cbv=03 len=8 ; @2 ARB_LOST 25 ; @2 ARB'
                '_LOST 23 ; @3 TX 25 cbv=03 len=8 ; @3 ARB_LOST 23 ; @4 TX 23 cbv=0'
                '3 len=8 ; @6 TX 2A cbv=01 len=8 ; @7 REPEAT_EXIT 2A to=NO ; @7 REP'
                'EAT_EXIT 22 to=NO ; @7 REPEAT_EXIT 25 to=NO ; @7 REPEAT_EXIT 23 to'
                '=NO ; @7 TX 22 cbv=00 len=8 ; @8 TX 25 cbv=00 len=8 || A:NO/ACTIVE'
                '/tec=0/rec=0/req=1 B:NO/ACTIVE/tec=0/rec=0/req=1 C:NO/ACTIVE/tec=0'
                '/rec=0/req=1 D:NO/ACTIVE/tec=0/rec=0/req=1'
            ),
        },
    ],
    'normal': {
        'trials': 600,
        'false_alarms': 0,
        'false_positive_rate_pct': 0.0,
        'wilson95_upper_pct': 0.6362,
        'ops_total': 28800,
        'op_counts_total': {
            'IDLE': 216000,
            'NET_REQ_OFF': 400,
            'NET_REQ_ON': 6800,
            'RESET': 13600,
            'RX_ERR': 8000,
        },
        'checkpoints_total': 244800,
        'counters_ref_total': {
            'arb_lost': 26400,
            'bus_load_samples': 0,
            'err_passive_enters': 1600,
            'err_rx_bursts': 8000,
            'local_wakes': 12800,
            'nm_rx': 348000,
            'nm_tx': 116000,
            'nm_tx_awb': 12800,
            'nm_tx_rmr': 34000,
            'passive_wakes': 14400,
            'releases': 0,
            'repeat_exits': 27200,
            'resets': 13600,
            'resumes': 0,
            'rm_reenters': 0,
            'rx_errors': 32000,
            'sleep_enters': 0,
            'timeouts': 0,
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
                'ops_total': 14400,
                'op_counts_total': {
                    'IDLE': 108000,
                    'NET_REQ_OFF': 200,
                    'NET_REQ_ON': 3400,
                    'RESET': 6800,
                    'RX_ERR': 4000,
                },
                'checkpoints_total': 122400,
                'counters_ref_total': {
                    'arb_lost': 13200,
                    'bus_load_samples': 0,
                    'err_passive_enters': 800,
                    'err_rx_bursts': 4000,
                    'local_wakes': 6400,
                    'nm_rx': 174000,
                    'nm_tx': 58000,
                    'nm_tx_awb': 6400,
                    'nm_tx_rmr': 17000,
                    'passive_wakes': 7200,
                    'releases': 0,
                    'repeat_exits': 13600,
                    'resets': 6800,
                    'resumes': 0,
                    'rm_reenters': 0,
                    'rx_errors': 16000,
                    'sleep_enters': 0,
                    'timeouts': 0,
                },
                'event_count_total': 0,
                'ops_per_trial': {'min': 72.0, 'median': 72.0, 'max': 72.0},
                'phases': [
                    'arb_lost_not_retried',
                    'arb_winner_highest_id',
                    'arb_lost_counts_tec',
                    'arb_collision_allowed',
                    'awb_missing',
                    'awb_sticky',
                    'passive_wake_sets_awb',
                    'rmr_bit_missing',
                    'rmr_bit_stuck_rs',
                    'src_id_wrong',
                    'reserved_bits_nonzero',
                    'payload_len_short',
                    'rx_error_not_counted',
                    'rx_error_counts_tec',
                    'rec_passive_not_entered',
                    'rec_not_decrementing',
                    'bus_load_sample_unobservable',
                ],
            },
            'normal_contend_wake': {
                'family': 'normal_contend_wake',
                'label': '경합·기동(구간 0~6)',
                'trials': 200,
                'false_alarms': 0,
                'false_positive_rate_pct': 0.0,
                'wilson95_upper_pct': 1.8845,
                'ops_total': 4200,
                'op_counts_total': {
                    'IDLE': 46200,
                    'NET_REQ_OFF': 0,
                    'NET_REQ_ON': 1400,
                    'RESET': 2800,
                    'RX_ERR': 0,
                },
                'checkpoints_total': 50400,
                'counters_ref_total': {
                    'arb_lost': 6600,
                    'bus_load_samples': 0,
                    'err_passive_enters': 0,
                    'err_rx_bursts': 0,
                    'local_wakes': 3800,
                    'nm_rx': 75600,
                    'nm_tx': 25200,
                    'nm_tx_awb': 3800,
                    'nm_tx_rmr': 7000,
                    'passive_wakes': 1800,
                    'releases': 0,
                    'repeat_exits': 5600,
                    'resets': 2800,
                    'resumes': 0,
                    'rm_reenters': 0,
                    'rx_errors': 0,
                    'sleep_enters': 0,
                    'timeouts': 0,
                },
                'event_count_total': 0,
                'ops_per_trial': {'min': 21.0, 'median': 21.0, 'max': 21.0},
                'phases': [
                    'arb_lost_not_retried',
                    'arb_winner_highest_id',
                    'arb_lost_counts_tec',
                    'arb_collision_allowed',
                    'awb_missing',
                    'awb_sticky',
                    'passive_wake_sets_awb',
                ],
            },
            'normal_payload_rxerr': {
                'family': 'normal_payload_rxerr',
                'label': '페이로드·수신 오류(구간 7~16)',
                'trials': 200,
                'false_alarms': 0,
                'false_positive_rate_pct': 0.0,
                'wilson95_upper_pct': 1.8845,
                'ops_total': 10200,
                'op_counts_total': {
                    'IDLE': 61800,
                    'NET_REQ_OFF': 200,
                    'NET_REQ_ON': 2000,
                    'RESET': 4000,
                    'RX_ERR': 4000,
                },
                'checkpoints_total': 72000,
                'counters_ref_total': {
                    'arb_lost': 6600,
                    'bus_load_samples': 0,
                    'err_passive_enters': 800,
                    'err_rx_bursts': 4000,
                    'local_wakes': 2600,
                    'nm_rx': 98400,
                    'nm_tx': 32800,
                    'nm_tx_awb': 2600,
                    'nm_tx_rmr': 10000,
                    'passive_wakes': 5400,
                    'releases': 0,
                    'repeat_exits': 8000,
                    'resets': 4000,
                    'resumes': 0,
                    'rm_reenters': 0,
                    'rx_errors': 16000,
                    'sleep_enters': 0,
                    'timeouts': 0,
                },
                'event_count_total': 0,
                'ops_per_trial': {'min': 51.0, 'median': 51.0, 'max': 51.0},
                'phases': [
                    'rmr_bit_missing',
                    'rmr_bit_stuck_rs',
                    'src_id_wrong',
                    'reserved_bits_nonzero',
                    'payload_len_short',
                    'rx_error_not_counted',
                    'rx_error_counts_tec',
                    'rec_passive_not_entered',
                    'rec_not_decrementing',
                    'bus_load_sample_unobservable',
                ],
            },
        },
    },
    'scenarios': {
        'arb_lost_not_retried': {
            'label': '중재 패배 노드 재시도 안 함',
            'domain': 'CONTEND',
            'family': 'contend',
            'switch': 'arb_lost_not_retried',
            'description': '중재 패배 노드가 다음 스텝에 재시도 없이 주기를 넘긴다',
            'limitation': False,
            'expected_reasons': ['arb_lost_not_retried'],
            'expected_domains': ['CONTEND'],
            'fault_start_ms': 700,
            'fault_end_ms': 2900,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['CONTEND'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'arb_lost_not_retried': 3600},
            'event_count_total': 3600,
            'event_count_per_trial': {'min': 18.0, 'median': 18.0, 'max': 18.0},
            'epoch_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
            'first_detection_time_ms': 800,
            'detection_latency_ms': 100,
            'last_event_time_ms': 2800,
            'recovery_time_ms': {'min': 3100.0, 'median': 3100.0, 'max': 3100.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 3100,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 14600,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 167400,
                'nm_tx': 55800,
                'nm_tx_awb': 6000,
                'nm_tx_rmr': 16800,
                'passive_wakes': 7400,
                'releases': 0,
                'repeat_exits': 13800,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 600,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 200,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '001b3e16e9055bfc',
        },
        'arb_winner_highest_id': {
            'label': '중재가 높은 슬롯 승리(역순)',
            'domain': 'CONTEND',
            'family': 'contend',
            'switch': 'arb_winner_highest_id',
            'description': '중재가 가장 높은 슬롯을 이긴 노드로 고른다',
            'limitation': False,
            'expected_reasons': ['arb_winner_highest_id'],
            'expected_domains': ['CONTEND'],
            'fault_start_ms': 4300,
            'fault_end_ms': 6500,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['CONTEND'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'arb_winner_highest_id': 3600},
            'event_count_total': 3600,
            'event_count_per_trial': {'min': 18.0, 'median': 18.0, 'max': 18.0},
            'epoch_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
            'first_detection_time_ms': 4300,
            'detection_latency_ms': 0,
            'last_event_time_ms': 6400,
            'recovery_time_ms': {'min': 6700.0, 'median': 6700.0, 'max': 6700.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 6700,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '00272debda52bac0',
        },
        'arb_lost_counts_tec': {
            'label': '중재 패배를 송신 오류로 세어 TEC 증가',
            'domain': 'CONTEND',
            'family': 'contend',
            'switch': 'arb_lost_counts_tec',
            'description': '중재 패배마다 TEC 를 +8 올린다(송신 오류로 오인)',
            'limitation': False,
            'expected_reasons': ['arb_lost_counts_tec'],
            'expected_domains': ['CONTEND'],
            'fault_start_ms': 7900,
            'fault_end_ms': 10100,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['CONTEND'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'arb_lost_counts_tec': 4400},
            'event_count_total': 4400,
            'event_count_per_trial': {'min': 22.0, 'median': 22.0, 'max': 22.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 7900,
            'detection_latency_ms': 0,
            'last_event_time_ms': 10000,
            'recovery_time_ms': {'min': 10300.0, 'median': 10300.0, 'max': 10300.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 10300,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '006b7bb734486aa1',
        },
        'arb_collision_allowed': {
            'label': '중재 패배 노드도 같은 스텝에 송신',
            'domain': 'CONTEND',
            'family': 'contend',
            'switch': 'arb_collision_allowed',
            'description': '중재에서 진 노드도 같은 스텝에 자기 프레임을 보낸다',
            'limitation': False,
            'expected_reasons': ['arb_collision_allowed'],
            'expected_domains': ['CONTEND'],
            'fault_start_ms': 11500,
            'fault_end_ms': 13700,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['CONTEND'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'arb_collision_allowed': 3800},
            'event_count_total': 3800,
            'event_count_per_trial': {'min': 19.0, 'median': 19.0, 'max': 19.0},
            'epoch_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
            'first_detection_time_ms': 11500,
            'detection_latency_ms': 0,
            'last_event_time_ms': 13600,
            'recovery_time_ms': {'min': 13900.0, 'median': 13900.0, 'max': 13900.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 13900,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 14600,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 167400,
                'nm_tx': 55800,
                'nm_tx_awb': 5800,
                'nm_tx_rmr': 16800,
                'passive_wakes': 7400,
                'releases': 0,
                'repeat_exits': 13800,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 600,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 200,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '00697069502c5723',
        },
        'awb_missing': {
            'label': '능동 기동 첫 PDU AWB=0',
            'domain': 'WAKE',
            'family': 'wake',
            'switch': 'awb_missing',
            'description': '로컬 기동 뒤 첫 NM PDU 의 AWB 비트를 0 으로 보낸다',
            'limitation': False,
            'expected_reasons': ['awb_missing'],
            'expected_domains': ['WAKE'],
            'fault_start_ms': 15100,
            'fault_end_ms': 17300,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['WAKE'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'awb_missing': 200},
            'event_count_total': 200,
            'event_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 15100,
            'detection_latency_ms': 0,
            'last_event_time_ms': 15100,
            'recovery_time_ms': {'min': 15400.0, 'median': 15400.0, 'max': 15400.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 15400,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6200,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '0128232d1975824e',
        },
        'awb_sticky': {
            'label': '능동 기동 비트가 다음 PDU 에도 남음',
            'domain': 'WAKE',
            'family': 'wake',
            'switch': 'awb_sticky',
            'description': '능동 기동 AWB 비트를 첫 PDU 뒤에도 지우지 않는다',
            'limitation': False,
            'expected_reasons': ['awb_sticky'],
            'expected_domains': ['WAKE'],
            'fault_start_ms': 18700,
            'fault_end_ms': 20900,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['WAKE'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'awb_sticky': 800},
            'event_count_total': 800,
            'event_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
            'epoch_count_per_trial': {'min': 4.0, 'median': 4.0, 'max': 4.0},
            'first_detection_time_ms': 19200,
            'detection_latency_ms': 500,
            'last_event_time_ms': 20700,
            'recovery_time_ms': {'min': 21000.0, 'median': 21000.0, 'max': 21000.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 21000,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 7200,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '005e5328927e3b5e',
        },
        'passive_wake_sets_awb': {
            'label': '수동 기동인데 AWB=1',
            'domain': 'WAKE',
            'family': 'wake',
            'switch': 'passive_wake_sets_awb',
            'description': '수동 기동으로 깨어난 노드가 첫 PDU 에 AWB=1 을 세운다',
            'limitation': False,
            'expected_reasons': ['passive_wake_sets_awb'],
            'expected_domains': ['WAKE'],
            'fault_start_ms': 22300,
            'fault_end_ms': 24500,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['WAKE'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'passive_wake_sets_awb': 600},
            'event_count_total': 600,
            'event_count_per_trial': {'min': 3.0, 'median': 3.0, 'max': 3.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 22400,
            'detection_latency_ms': 100,
            'last_event_time_ms': 22600,
            'recovery_time_ms': {'min': 22900.0, 'median': 22900.0, 'max': 22900.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 22900,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 7000,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '00c69684469643f1',
        },
        'rmr_bit_missing': {
            'label': 'RM 인데 RMR=0',
            'domain': 'PAYLOAD',
            'family': 'payload',
            'switch': 'rmr_bit_missing',
            'description': 'REPEAT_MESSAGE 상태에서 RMR 비트를 0 으로 보낸다',
            'limitation': False,
            'expected_reasons': ['rmr_bit_missing'],
            'expected_domains': ['PAYLOAD'],
            'fault_start_ms': 25900,
            'fault_end_ms': 28100,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['PAYLOAD'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rmr_bit_missing': 1000},
            'event_count_total': 1000,
            'event_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
            'epoch_count_per_trial': {'min': 2.0, 'median': 2.0, 'max': 2.0},
            'first_detection_time_ms': 25900,
            'detection_latency_ms': 0,
            'last_event_time_ms': 26400,
            'recovery_time_ms': {'min': 26700.0, 'median': 26700.0, 'max': 26700.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 26700,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 16000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '04061c300998ebc0',
        },
        'rmr_bit_stuck_rs': {
            'label': 'RS 인데 RMR=1(버스 전체 RM 재진입)',
            'domain': 'PAYLOAD',
            'family': 'payload',
            'switch': 'rmr_bit_stuck_rs',
            'description': 'READY_SLEEP 상태에서 RMR 비트를 1 로 보낸다',
            'limitation': False,
            'expected_reasons': ['rmr_bit_stuck_rs'],
            'expected_domains': ['PAYLOAD'],
            'fault_start_ms': 29500,
            'fault_end_ms': 31700,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['PAYLOAD'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rmr_bit_stuck_rs': 3200},
            'event_count_total': 3200,
            'event_count_per_trial': {'min': 16.0, 'median': 16.0, 'max': 16.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 30100,
            'detection_latency_ms': 600,
            'last_event_time_ms': 31600,
            'recovery_time_ms': {'min': 31900.0, 'median': 31900.0, 'max': 31900.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 31900,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 16400,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174600,
                'nm_tx': 58200,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 19800,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 15200,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 2400,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '00827298e68cf730',
        },
        'src_id_wrong': {
            'label': '소스 ID 바이트 오류(+0x40)',
            'domain': 'PAYLOAD',
            'family': 'payload',
            'switch': 'src_id_wrong',
            'description': '소스 ID 바이트에 주소 +0x40 을 쓴다',
            'limitation': False,
            'expected_reasons': ['src_id_wrong'],
            'expected_domains': ['PAYLOAD'],
            'fault_start_ms': 33100,
            'fault_end_ms': 35300,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['PAYLOAD'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'src_id_wrong': 3600},
            'event_count_total': 3600,
            'event_count_per_trial': {'min': 18.0, 'median': 18.0, 'max': 18.0},
            'epoch_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
            'first_detection_time_ms': 33100,
            'detection_latency_ms': 0,
            'last_event_time_ms': 35200,
            'recovery_time_ms': {'min': 35500.0, 'median': 35500.0, 'max': 35500.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 35500,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '010be641ebd32aca',
        },
        'reserved_bits_nonzero': {
            'label': '예약 비트(bit3) 1',
            'domain': 'PAYLOAD',
            'family': 'payload',
            'switch': 'reserved_bits_nonzero',
            'description': '제어 비트 벡터 예약 비트 bit3 을 1 로 보낸다',
            'limitation': False,
            'expected_reasons': ['reserved_bits_nonzero'],
            'expected_domains': ['PAYLOAD'],
            'fault_start_ms': 36700,
            'fault_end_ms': 38900,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['PAYLOAD'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'reserved_bits_nonzero': 3600},
            'event_count_total': 3600,
            'event_count_per_trial': {'min': 18.0, 'median': 18.0, 'max': 18.0},
            'epoch_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
            'first_detection_time_ms': 36700,
            'detection_latency_ms': 0,
            'last_event_time_ms': 38800,
            'recovery_time_ms': {'min': 39100.0, 'median': 39100.0, 'max': 39100.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 39100,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '02013494291924c0',
        },
        'payload_len_short': {
            'label': 'PDU 길이 8→6',
            'domain': 'PAYLOAD',
            'family': 'payload',
            'switch': 'payload_len_short',
            'description': 'NM PDU 길이를 8 대신 6 으로 보낸다',
            'limitation': False,
            'expected_reasons': ['payload_len_short'],
            'expected_domains': ['PAYLOAD'],
            'fault_start_ms': 40300,
            'fault_end_ms': 42500,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['PAYLOAD'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'payload_len_short': 3600},
            'event_count_total': 3600,
            'event_count_per_trial': {'min': 18.0, 'median': 18.0, 'max': 18.0},
            'epoch_count_per_trial': {'min': 5.0, 'median': 5.0, 'max': 5.0},
            'first_detection_time_ms': 40300,
            'detection_latency_ms': 0,
            'last_event_time_ms': 42400,
            'recovery_time_ms': {'min': 42700.0, 'median': 42700.0, 'max': 42700.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 42700,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '0012d959a3c1ae87',
        },
        'rx_error_not_counted': {
            'label': '수신 오류를 REC 에 안 셈',
            'domain': 'RXERR',
            'family': 'rxerr',
            'switch': 'rx_error_not_counted',
            'description': 'RX_ERR 버스트를 받아도 REC 를 올리지 않는다',
            'limitation': False,
            'expected_reasons': ['rx_error_not_counted'],
            'expected_domains': ['RXERR'],
            'fault_start_ms': 43900,
            'fault_end_ms': 46100,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['RXERR'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rx_error_not_counted': 4400},
            'event_count_total': 4400,
            'event_count_per_trial': {'min': 22.0, 'median': 22.0, 'max': 22.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 43900,
            'detection_latency_ms': 0,
            'last_event_time_ms': 46000,
            'recovery_time_ms': {'min': 46300.0, 'median': 46300.0, 'max': 46300.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 46300,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 600,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '00be675fa1ecb8e9',
        },
        'rx_error_counts_tec': {
            'label': '수신 오류를 TEC 에 셈',
            'domain': 'RXERR',
            'family': 'rxerr',
            'switch': 'rx_error_counts_tec',
            'description': 'RX_ERR 버스트를 REC 대신 TEC 에 올린다',
            'limitation': False,
            'expected_reasons': ['rx_error_counts_tec'],
            'expected_domains': ['RXERR'],
            'fault_start_ms': 47500,
            'fault_end_ms': 49700,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['RXERR'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rx_error_counts_tec': 4400},
            'event_count_total': 4400,
            'event_count_per_trial': {'min': 22.0, 'median': 22.0, 'max': 22.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 47500,
            'detection_latency_ms': 0,
            'last_event_time_ms': 49600,
            'recovery_time_ms': {'min': 49900.0, 'median': 49900.0, 'max': 49900.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 49900,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '02a0e4fae23ca063',
        },
        'rec_passive_not_entered': {
            'label': 'REC > 127 인데 ERROR_PASSIVE 미진입',
            'domain': 'RXERR',
            'family': 'rxerr',
            'switch': 'rec_passive_not_entered',
            'description': 'REC > 127 이어도 ERROR_PASSIVE 로 안 간다',
            'limitation': False,
            'expected_reasons': ['rec_passive_not_entered'],
            'expected_domains': ['RXERR'],
            'fault_start_ms': 51100,
            'fault_end_ms': 53300,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['RXERR'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rec_passive_not_entered': 3800},
            'event_count_total': 3800,
            'event_count_per_trial': {'min': 19.0, 'median': 19.0, 'max': 19.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 51400,
            'detection_latency_ms': 300,
            'last_event_time_ms': 53200,
            'recovery_time_ms': {'min': 53500.0, 'median': 53500.0, 'max': 53500.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 53500,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 600,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '0012a71e069e3669',
        },
        'rec_not_decrementing': {
            'label': '성공 수신이 REC 를 안 깎음',
            'domain': 'RXERR',
            'family': 'rxerr',
            'switch': 'rec_not_decrementing',
            'description': '성공 수신이 REC 를 1 깎지 않는다',
            'limitation': False,
            'expected_reasons': ['rec_not_decrementing'],
            'expected_domains': ['RXERR'],
            'fault_start_ms': 54700,
            'fault_end_ms': 56900,
            'trials': 200,
            'detected': 200,
            'isolated': 200,
            'recovered': 200,
            'control_trials': 200,
            'control_false_alarms': 0,
            'affected_domains': ['RXERR'],
            'blast_radius': 1,
            'extra_reasons': [],
            'fault_counts_total': {'rec_not_decrementing': 3200},
            'event_count_total': 3200,
            'event_count_per_trial': {'min': 16.0, 'median': 16.0, 'max': 16.0},
            'epoch_count_per_trial': {'min': 1.0, 'median': 1.0, 'max': 1.0},
            'first_detection_time_ms': 55300,
            'detection_latency_ms': 600,
            'last_event_time_ms': 56800,
            'recovery_time_ms': {'min': 57100.0, 'median': 57100.0, 'max': 57100.0},
            'recovery_latency_ms': {'min': 300.0, 'median': 300.0, 'max': 300.0},
            'recovery_time_median_ms': 57100,
            'recovery_latency_median_ms': 300,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 0,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '004263a0fa646790',
        },
        'bus_load_sample_unobservable': {
            'label': '버스 부하 표본(관측 밖)',
            'domain': '—',
            'family': '—',
            'switch': 'bus_load_sample_unobservable',
            'description': (
                '프레임이 나간 스텝마다 1+중재 패배 수를 표본으로 쌓는다(관측 밖)'
            ),
            'limitation': True,
            'expected_reasons': ['bus_load_sample_unobservable'],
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
            'epoch_count_per_trial': {'min': 0.0, 'median': 0.0, 'max': 0.0},
            'first_detection_time_ms': None,
            'detection_latency_ms': None,
            'last_event_time_ms': None,
            'recovery_time_ms': None,
            'recovery_latency_ms': None,
            'recovery_time_median_ms': None,
            'recovery_latency_median_ms': None,
            'ops': 14400,
            'op_counts': {
                'IDLE': 108000,
                'NET_REQ_OFF': 200,
                'NET_REQ_ON': 3400,
                'RESET': 6800,
                'RX_ERR': 4000,
            },
            'checkpoints_total': 122400,
            'checkpoints_per_trial': {'min': 612.0, 'median': 612.0, 'max': 612.0},
            'counters_ref': {
                'arb_lost': 13200,
                'bus_load_samples': 0,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'counters_flt': {
                'arb_lost': 13200,
                'bus_load_samples': 4800,
                'err_passive_enters': 800,
                'err_rx_bursts': 4000,
                'local_wakes': 6400,
                'nm_rx': 174000,
                'nm_tx': 58000,
                'nm_tx_awb': 6400,
                'nm_tx_rmr': 17000,
                'passive_wakes': 7200,
                'releases': 0,
                'repeat_exits': 13600,
                'resets': 6800,
                'resumes': 0,
                'rm_reenters': 0,
                'rx_errors': 16000,
                'sleep_enters': 0,
                'timeouts': 0,
            },
            'bus_load_samples_flt': 4800,
            'out_of_window_false_alarm_trials': 0,
            'state_converged_end': 200,
            'distinct_digests': 200,
            'state_digest_end': '0279e79d5a2f5448',
        },
    },
    'totals': {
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
        'fault_events': 47800,
        'ops': 244800,
        'op_counts': {
            'IDLE': 1836000,
            'NET_REQ_OFF': 3400,
            'NET_REQ_ON': 57800,
            'RESET': 115600,
            'RX_ERR': 68000,
        },
        'checkpoints': 2080800,
        'counters_ref': {
            'arb_lost': 224400,
            'bus_load_samples': 0,
            'err_passive_enters': 13600,
            'err_rx_bursts': 68000,
            'local_wakes': 108800,
            'nm_rx': 2958000,
            'nm_tx': 986000,
            'nm_tx_awb': 108800,
            'nm_tx_rmr': 289000,
            'passive_wakes': 122400,
            'releases': 0,
            'repeat_exits': 231200,
            'resets': 115600,
            'resumes': 0,
            'rm_reenters': 0,
            'rx_errors': 272000,
            'sleep_enters': 0,
            'timeouts': 0,
        },
        'counters_flt': {
            'arb_lost': 230400,
            'bus_load_samples': 4800,
            'err_passive_enters': 13200,
            'err_rx_bursts': 68000,
            'local_wakes': 108800,
            'nm_rx': 2945400,
            'nm_tx': 981800,
            'nm_tx_awb': 109000,
            'nm_tx_rmr': 290400,
            'passive_wakes': 122800,
            'releases': 0,
            'repeat_exits': 233200,
            'resets': 115600,
            'resumes': 0,
            'rm_reenters': 3600,
            'rx_errors': 272000,
            'sleep_enters': 0,
            'timeouts': 400,
        },
        'bus_load_samples_flt': 4800,
    },
    'trace': {
        'scenario': 'rmr_bit_stuck_rs',
        'seed': 4132809988524511788,
        'first_phase': 'arb_lost_not_retried',
        'steps': 612,
        'event_count': 16,
        'fault_events': {'rmr_bit_stuck_rs': 16},
        'kinds': {'fault': 16, 'phase': 17, 'step': 612},
        'first_event_time_ms': 30100,
        'last_event_time_ms': 31600,
        'recovery_time_ms': 31900,
        'recovery_latency_ms': 300,
        'state_digest_end': '350a0bb7940c409e',
    },
    'trace_digest': 'de9cfd9035a69069',
    'trace_faults': [
        [30100, 'rmr_bit_stuck_rs'],
        [30200, 'rmr_bit_stuck_rs'],
        [30300, 'rmr_bit_stuck_rs'],
        [30400, 'rmr_bit_stuck_rs'],
        [30500, 'rmr_bit_stuck_rs'],
        [30600, 'rmr_bit_stuck_rs'],
        [30700, 'rmr_bit_stuck_rs'],
        [30800, 'rmr_bit_stuck_rs'],
        [30900, 'rmr_bit_stuck_rs'],
        [31000, 'rmr_bit_stuck_rs'],
        [31100, 'rmr_bit_stuck_rs'],
        [31200, 'rmr_bit_stuck_rs'],
        [31300, 'rmr_bit_stuck_rs'],
        [31400, 'rmr_bit_stuck_rs'],
        [31500, 'rmr_bit_stuck_rs'],
        [31600, 'rmr_bit_stuck_rs'],
    ],
    'replay': {
        'scenario': 'rmr_bit_stuck_rs',
        'seed': 4132809988524511788,
        'digest_a': '350a0bb7940c409e',
        'digest_b': '350a0bb7940c409e',
        'match': True,
    },
}
# @@CONTRACT_END@@

TRACE_SEED = int(CONTRACT.get("seeds", {}).get("trace_seed", "0"))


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


def _trace_digest(trace: list[dict[str, Any]]) -> str:
    payload = json.dumps(trace, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# ── 모델 벡터 ────────────────────────────────────────────────────────────────


def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "model"
    vec = run["vectors"]
    _leaf_checks(checks, group, "thresholds", CONTRACT["thresholds"], run["thresholds"])
    _leaf_checks(checks, group, "policy", CONTRACT["policy"], vec["policy"])
    _leaf_checks(checks, group, "seeds", CONTRACT["seeds"], vec["seeds"])
    _leaf_checks(checks, group, "wilson", CONTRACT["wilson"], vec["wilson"])

    base = int(CONTRACT["seeds"]["base_seed"])
    _add(
        checks,
        group,
        "seed.seed_for_0",
        "seed_for(기준 시드, 0) 재계산",
        CONTRACT["seeds"]["seed_for_0"],
        f"{seed_for(base, 0):016X}",
    )
    _add(
        checks,
        group,
        "seed.seed_for_1",
        "seed_for(기준 시드, 1) 재계산",
        CONTRACT["seeds"]["seed_for_1"],
        f"{seed_for(base, 1):016X}",
    )
    _add(
        checks,
        group,
        "seed.base_identity",
        "기준 시드 합성 식별자 재계산",
        CONTRACT["seeds"]["base_identity"],
        pick_identity(base).as_dict(),
    )
    trace_seed = int(CONTRACT["seeds"]["trace_seed"])
    _add(
        checks,
        group,
        "seed.trace_identity",
        "대표 추적 시드 합성 식별자 재계산",
        CONTRACT["seeds"]["trace_identity"],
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
        CONTRACT["wilson"]["0/600"],
        list(wilson_interval_pct(0, 600)),
    )
    _add(
        checks,
        group,
        "wilson.recompute_200_200",
        "Wilson 200/200 재계산",
        CONTRACT["wilson"]["200/200"],
        list(wilson_interval_pct(200, 200)),
    )
    _add(
        checks,
        group,
        "wilson.recompute_3200_3200",
        "Wilson 3200/3200 재계산",
        CONTRACT["wilson"]["3200/3200"],
        list(wilson_interval_pct(3200, 3200)),
    )
    probes_actual = M.build_probe_vectors()
    _leaf_checks(checks, group, "probe", CONTRACT["probes"], probes_actual)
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
        len(CONTRACT["probes"]),
        len(probes_actual),
    )
    _add(checks, group, "constants.step_ms", "스텝 100 ms", STEP_MS, 100)
    _add(checks, group, "constants.phase_steps", "구간 36스텝", PHASE_STEPS, 36)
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
    _add(checks, group, "constants.num_nodes", "노드 4개", NUM_NODES, 4)
    _add(
        checks,
        group,
        "constants.num_phases",
        "구간 17개",
        NUM_PHASES,
        len(SCENARIO_ORDER),
    )
    _add(
        checks,
        group,
        "constants.timers",
        "합성 NM 타이머(ms)",
        MD.NM_MSG_CYCLE_MS,
        500,
    )
    _add(checks, group, "constants.repeat", "반복 메시지 600 ms", MD.NM_REPEAT_MS, 600)
    _add(
        checks,
        group,
        "constants.timeout",
        "NM 타임아웃 1,500 ms",
        MD.NM_TIMEOUT_MS,
        1500,
    )
    _add(
        checks,
        group,
        "constants.wait_sleep",
        "대기 슬립 500 ms",
        MD.NM_WAIT_BUS_SLEEP_MS,
        500,
    )
    _add(
        checks,
        group,
        "constants.counters",
        "오류 카운터 합성 값",
        [
            ERR_COUNTER_STEP,
            RX_ERR_BURST_COUNT,
            TEC_PASSIVE_TH,
            REC_PASSIVE_TH,
        ],
        [8, 4, 127, 127],
    )
    _add(
        checks,
        group,
        "constants.pdu",
        "NM PDU 길이 8 · CBV 비트 RMR/AWB/PNI",
        [PDU_LEN, CBV_RMR, CBV_AWB, CBV_PNI],
        [8, 1, 2, 4],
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
        "constants.domain_order",
        "도메인 순서",
        list(DOMAIN_ORDER),
        ["CONTEND", "WAKE", "PAYLOAD", "RXERR"],
    )
    _add(
        checks,
        group,
        "constants.scenario_order",
        "시나리오 순서 계약",
        list(SCENARIO_ORDER),
        list(M.SCENARIO_ORDER),
    )
    _add(checks, group, "constants.base_seed", "기준 시드", BASE_SEED, 20261253)
    _add(
        checks,
        group,
        "constants.trials",
        "시나리오당 시행",
        DEFAULT_TRIALS,
        200,
    )


# ── 정상 3갈래 ───────────────────────────────────────────────────────────────


def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "normal"
    normal = run["normal"]
    _leaf_checks(checks, group, "normal", CONTRACT["normal"], normal)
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
        "정상 3갈래 시행 합계",
        600,
        normal["trials"],
    )
    _add(
        checks,
        group,
        "normal.families",
        "정상 갈래 3개",
        sorted(M.NORMAL_FAMILIES),
        sorted(normal["families"].keys()),
    )
    family_trials = sum(int(f["trials"]) for f in normal["families"].values())
    _add(
        checks,
        group,
        "normal.family_trials_sum",
        "갈래별 시행 합 == 전체",
        normal["trials"],
        family_trials,
    )


# ── 시나리오 17종 ────────────────────────────────────────────────────────────


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "scenario"
    for key in SCENARIO_ORDER:
        _leaf_checks(
            checks,
            group,
            f"scenario.{key}",
            CONTRACT["scenarios"][key],
            run["scenarios"].get(key),
        )
    for key in SCENARIO_ORDER:
        row = run["scenarios"][key]
        is_limit = key == MD.LIMITATION_KEY
        prefix = f"scenario.{key}"
        _add(
            checks,
            group,
            f"{prefix}.trials",
            f"{key} 시행 200",
            200,
            row["trials"],
        )
        if is_limit:
            _add(
                checks,
                group,
                f"{prefix}.limitation_zero",
                f"{key} 탐지 0",
                0,
                row["detected"],
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_events",
                f"{key} 이벤트 0",
                0,
                row["event_count_total"],
            )
            _add(
                checks,
                group,
                f"{prefix}.limitation_samples",
                f"{key} 부하 표본 200회 합",
                4800,
                row["bus_load_samples_flt"],
            )
            continue
        _add(
            checks,
            group,
            f"{prefix}.detected_all",
            f"{key} 탐지 200/200",
            200,
            row["detected"],
        )
        _add(
            checks,
            group,
            f"{prefix}.isolated_all",
            f"{key} 격리 200/200",
            200,
            row["isolated"],
        )
        _add(
            checks,
            group,
            f"{prefix}.recovered_all",
            f"{key} 복구 200/200",
            200,
            row["recovered"],
        )
        _add(
            checks,
            group,
            f"{prefix}.no_extra",
            f"{key} 추가 사유 없음",
            [],
            row["extra_reasons"],
        )
        _add(
            checks,
            group,
            f"{prefix}.control_clean",
            f"{key} 같은 시드 대조 오탐 0",
            0,
            row["control_false_alarms"],
        )
        _add(
            checks,
            group,
            f"{prefix}.out_of_window",
            f"{key} 창 밖 어긋남 0",
            0,
            row["out_of_window_false_alarm_trials"],
        )
        _add(
            checks,
            group,
            f"{prefix}.converged_end",
            f"{key} 종료 수렴 200/200",
            200,
            row["state_converged_end"],
        )
        _add(
            checks,
            group,
            f"{prefix}.distinct_digests",
            f"{key} 시행 다이제스트 200개",
            200,
            row["distinct_digests"],
        )
        _add(
            checks,
            group,
            f"{prefix}.expected_domains",
            f"{key} 도메인 == 계약",
            CONTRACT["scenarios"][key]["expected_domains"],
            row["affected_domains"],
        )
        _add(
            checks,
            group,
            f"{prefix}.reason_only_switch",
            f"{key} 사유 집합 == {{자신}}",
            [row["switch"]],
            sorted(row["fault_counts_total"].keys()),
        )


# ── 골든 계약 ────────────────────────────────────────────────────────────────


def _meta_actual(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": run["schema_version"],
        "module_number": run["module_number"],
        "title": run["title"],
        "experiment": run["experiment"],
        "base_seed": run["base_seed"],
        "trials": run["trials"],
        "normal_trials": run["normal_trials"],
        "scenario_order": run["scenario_order"],
    }


def _trace_actual(run: dict[str, Any]) -> dict[str, Any]:
    summary = dict(run["vectors"]["trace"])
    summary.pop("trace", None)
    return summary


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "contract"
    _leaf_checks(checks, group, "meta", CONTRACT["meta"], _meta_actual(run))
    _leaf_checks(checks, group, "totals", CONTRACT["totals"], run["totals"])
    _leaf_checks(checks, group, "trace", CONTRACT["trace"], _trace_actual(run))
    _leaf_checks(checks, group, "replay", CONTRACT["replay"], run["vectors"]["replay"])
    trace = run["vectors"]["trace"]["trace"]
    _add(
        checks,
        group,
        "trace.digest",
        "대표 추적 전체 이벤트 다이제스트",
        CONTRACT["trace_digest"],
        _trace_digest(trace),
    )
    faults = [[e["t"], e["detail"]] for e in trace if e["kind"] == "fault"]
    _add(
        checks,
        group,
        "trace.fault_rows",
        "대표 추적 결함 이벤트 행",
        CONTRACT["trace_faults"],
        faults,
    )
    _add(
        checks,
        group,
        "trace.step_rows",
        "대표 추적 스텝 행 수",
        612,
        sum(1 for e in trace if e["kind"] == "step"),
    )
    _add(
        checks,
        group,
        "trace.phase_rows",
        "대표 추적 구간 행 수",
        17,
        sum(1 for e in trace if e["kind"] == "phase"),
    )


# ── 재현 ─────────────────────────────────────────────────────────────────────


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    group = "replay"
    vec = run["vectors"]
    replay = vec["replay"]
    _add(
        checks,
        group,
        "replay.match",
        "같은 시드 두 번 실행 일치",
        True,
        replay["match"],
    )
    _add(
        checks,
        group,
        "replay.digest_eq",
        "재실행 다이제스트 A == B",
        replay["digest_a"],
        replay["digest_b"],
    )
    _add(
        checks,
        group,
        "replay.scenario",
        "재실행 시나리오 == 대표 추적",
        M.TRACE_SCENARIO,
        replay["scenario"],
    )
    _add(
        checks,
        group,
        "replay.seed",
        "재실행 시드 == 대표 추적 시드",
        TRACE_SEED,
        replay["seed"],
    )
    spec = M.SCENARIO_BY_KEY[M.TRACE_SCENARIO]
    raw_a = M._run_timeline(
        replay["seed"],
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=M.ALL_PHASES,
    )
    raw_b = M._run_timeline(
        replay["seed"],
        faults=frozenset({spec.switch}),
        f_start=spec.fault_start_ms,
        f_end=spec.fault_end_ms,
        phases=M.ALL_PHASES,
    )
    _add(
        checks,
        group,
        "replay.fresh_a_eq_contract",
        "지금 재실행 A == 계약 다이제스트",
        replay["digest_a"],
        raw_a["state_digest_end"],
    )
    _add(
        checks,
        group,
        "replay.fresh_b_eq_contract",
        "지금 재실행 B == 계약 다이제스트",
        replay["digest_b"],
        raw_b["state_digest_end"],
    )
    _add(
        checks,
        group,
        "replay.fresh_first_event",
        "지금 재실행 첫 어긋남 == 계약",
        CONTRACT["trace"]["first_event_time_ms"],
        raw_a["first_event_time_ms"],
    )
    _add(
        checks,
        group,
        "replay.fresh_reasons",
        "지금 재실행 사유 == 계약",
        list(CONTRACT["trace"]["fault_events"].keys()),
        raw_a["seen_reasons"],
    )
    _add(
        checks,
        group,
        "replay.fresh_converged",
        "지금 재실행 종료 수렴",
        True,
        raw_a["state_converged_end"],
    )
    # 무결함 타임라인은 어떤 스텝도 어긋나지 않는다
    clean = M._run_timeline(M._trial_seed(BASE_SEED, 1, 0), faults=MD.EMPTY_FAULTS)
    _add(
        checks,
        group,
        "replay.clean_no_events",
        "무결함 타임라인 이벤트 0",
        0,
        clean["event_count"],
    )
    _add(
        checks,
        group,
        "replay.clean_checkpoints",
        "무결함 타임라인 체크포인트 612",
        612,
        clean["checkpoints"],
    )
    # 한계 시나리오는 관측이 같고 카운터만 움직인다
    limit_spec = M.SCENARIO_BY_KEY[MD.LIMITATION_KEY]
    idx = SCENARIO_ORDER.index(MD.LIMITATION_KEY) + 1
    limit_raw = M._run_timeline(
        M._trial_seed(BASE_SEED, idx, 0),
        faults=frozenset({MD.LIMITATION_KEY}),
        f_start=limit_spec.fault_start_ms,
        f_end=limit_spec.fault_end_ms,
    )
    _add(
        checks,
        group,
        "replay.limit_no_events",
        "한계 시나리오 이벤트 0",
        0,
        limit_raw["event_count"],
    )
    _add(
        checks,
        group,
        "replay.limit_samples",
        "한계 시나리오 부하 표본 24",
        24,
        limit_raw["counters_flt"]["bus_load_samples"],
    )
    _add(
        checks,
        group,
        "replay.limit_ref_samples",
        "한계 시나리오 기준 편 표본 0",
        0,
        limit_raw["counters_ref"]["bus_load_samples"],
    )
    # 핵심 불변식
    tot = run["totals"]
    _add(
        checks,
        group,
        "totals.detected",
        "탐지 대상 합계 3,200/3,200",
        3200,
        tot["detected"],
    )
    _add(
        checks,
        group,
        "totals.isolated",
        "격리 합계 3,200",
        3200,
        tot["isolated"],
    )
    _add(
        checks,
        group,
        "totals.recovered",
        "복구 합계 3,200",
        3200,
        tot["recovered"],
    )
    _add(
        checks,
        group,
        "totals.control_false",
        "같은 시드 대조 오탐 0/3,400",
        0,
        tot["control_false_alarms"],
    )
    _add(
        checks,
        group,
        "totals.control_trials",
        "같은 시드 대조 3,400",
        3400,
        tot["control_trials"],
    )
    _add(
        checks,
        group,
        "totals.limit_zero",
        "한계 탐지 0/200",
        0,
        tot["limitation_detected"],
    )
    _add(
        checks,
        group,
        "totals.detection_rate",
        "탐지율 100.0 %",
        100.0,
        tot["detection_rate_pct"],
    )
    _add(
        checks,
        group,
        "totals.ops",
        "전체 조작 244,800",
        244800,
        tot["ops"],
    )
    _add(
        checks,
        group,
        "totals.checkpoints",
        "전체 체크포인트 2,080,800",
        2080800,
        tot["checkpoints"],
    )
    _add(
        checks,
        group,
        "totals.fault_events",
        "결함 이벤트 47,800",
        47800,
        tot["fault_events"],
    )
    _add(
        checks,
        group,
        "normal.total_false",
        "정상 3갈래 오탐 0/600",
        0,
        run["normal"]["false_alarms"],
    )
    names = [row["name"] for row in vec["probe_vectors"]]
    _add(
        checks,
        group,
        "probe.names_unique",
        "프로브 이름 중복 없음",
        len(names),
        len(set(names)),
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
    run = gate
    tot = run["totals"]
    lines = [
        f"차량 SW QA #30 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        f"- 탐지 {tot['detected']}/{tot['target_trials']} · "
        f"격리 {tot['isolated']} · 복구 {tot['recovered']} · "
        f"대조 오탐 {tot['control_false_alarms']}/{tot['control_trials']} · "
        f"한계 {tot['limitation_detected']}/{tot['limitation_trials']}",
        f"- 정상 오탐 {run['normal']['false_alarms']}/{run['normal']['trials']}",
        "- 그룹:",
    ]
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
        description="차량 SW QA #30 다중 노드 CAN NM 경합·페이로드 비트 검증 게이트"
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
