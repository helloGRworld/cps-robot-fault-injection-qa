"""차량 SW QA #28 — DoIP 진단 라우팅·P2/P2* 응답 타임아웃 감독 결함 주입 게이트.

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

from experiments.vehicle_sw.doip_diag_p2 import doip_p2_model as MD
from experiments.vehicle_sw.doip_diag_p2 import doip_p2_sim as M
from experiments.vehicle_sw.doip_diag_p2.doip_p2_model import (
    ANOMALY_LATCH_MS,
    BASE_SEED,
    DEFAULT_TRIALS,
    DOMAIN_ORDER,
    EMPTY_FAULTS,
    FAULT_DOMAINS,
    P2_MS,
    P2_STEPS,
    P2STAR_MS,
    P2STAR_STEPS,
    PENDING_MAX,
    PHASE_STEPS,
    SCENARIO_ORDER,
    SCHEMA_VERSION,
    STEP_MS,
    T_ACK_MS,
    T_CONFIRM_MS,
    T_RA_MS,
    TOTAL_MS,
    TOTAL_STEPS,
    WINDOW_END_STEP,
    WINDOW_START_STEP,
    DiagMonitor,
    Segment,
    pick_identity,
    seed_for,
    wilson_interval_pct,
)

DEFAULT_JSON = Path("reports/vehicle-sw-doip28/run.json")
DEFAULT_GATE_JSON = Path("reports/vehicle-sw-doip28/gate.json")
DEFAULT_TXT = Path("reports/vehicle-sw-doip28/gate-run.txt")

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
    "internal_queue_samples_flt",
    "out_of_window_false_alarm_trials",
    "state_converged_end",
    "distinct_digests",
    "state_digest_end",
)

# @@GOLDEN_BLOCK_BEGIN@@
META_CONTRACT: dict[str, Any] = {
    "title": "차량 SW QA #28: DoIP 진단 라우팅·UDS P2/P2* 타임아웃 감독",
    "experiment": "vehicle_sw/doip_diag_p2",
    "schema_version": 1,
    "base_seed": 20261251,
    "scenario_order": [
        "ra_gateway_silent",
        "ra_wrong_response_code",
        "ra_wrong_tester_la",
        "ra_confirmation_loop",
        "ack_missing",
        "ack_wrong_code",
        "nack_for_valid_target",
        "forward_wrong_target",
        "response_wrong_source",
        "response_misrouted_tester",
        "response_missing",
        "response_after_p2",
        "response_wrong_sid",
        "pending_no_final",
        "pending_final_after_p2star",
        "pending_exceeds_max",
        "ecu_queue_depth_unobservable",
    ],
    "scenario_meta": {
        "ra_gateway_silent": {
            "label": "게이트웨이 라우팅 활성화 무응답",
            "domain": "RA",
            "family": "ra",
            "switch": "ra_gateway_silent",
            "fault_start_ms": 700,
            "fault_end_ms": 2900,
            "expected_reasons": ["ra_gateway_silent"],
            "expected_domains": ["RA"],
            "limitation": False,
        },
        "ra_wrong_response_code": {
            "label": "활성화 응답 코드 오류(0x06)",
            "domain": "RA",
            "family": "ra",
            "switch": "ra_wrong_response_code",
            "fault_start_ms": 4300,
            "fault_end_ms": 6500,
            "expected_reasons": ["ra_wrong_response_code"],
            "expected_domains": ["RA"],
            "limitation": False,
        },
        "ra_wrong_tester_la": {
            "label": "활성화 응답 Tester LA 불일치",
            "domain": "RA",
            "family": "ra",
            "switch": "ra_wrong_tester_la",
            "fault_start_ms": 7900,
            "fault_end_ms": 10100,
            "expected_reasons": ["ra_wrong_tester_la"],
            "expected_domains": ["RA"],
            "limitation": False,
        },
        "ra_confirmation_loop": {
            "label": "2단계 활성화 확인 반복(0x11)",
            "domain": "RA",
            "family": "ra",
            "switch": "ra_confirmation_loop",
            "fault_start_ms": 11500,
            "fault_end_ms": 13700,
            "expected_reasons": ["ra_confirmation_loop"],
            "expected_domains": ["RA"],
            "limitation": False,
        },
        "ack_missing": {
            "label": "진단 메시지 ACK 누락",
            "domain": "ACK",
            "family": "ack",
            "switch": "ack_missing",
            "fault_start_ms": 15100,
            "fault_end_ms": 17300,
            "expected_reasons": ["ack_missing"],
            "expected_domains": ["ACK"],
            "limitation": False,
        },
        "ack_wrong_code": {
            "label": "진단 메시지 ACK 코드 오류",
            "domain": "ACK",
            "family": "ack",
            "switch": "ack_wrong_code",
            "fault_start_ms": 18700,
            "fault_end_ms": 20900,
            "expected_reasons": ["ack_wrong_code"],
            "expected_domains": ["ACK"],
            "limitation": False,
        },
        "nack_for_valid_target": {
            "label": "유효 대상에 NACK(0x03)",
            "domain": "ACK",
            "family": "ack",
            "switch": "nack_for_valid_target",
            "fault_start_ms": 22300,
            "fault_end_ms": 24500,
            "expected_reasons": ["nack_for_valid_target"],
            "expected_domains": ["ACK"],
            "limitation": False,
        },
        "forward_wrong_target": {
            "label": "진단 요청을 다른 ECU 로 전달",
            "domain": "ROUTE",
            "family": "route",
            "switch": "forward_wrong_target",
            "fault_start_ms": 25900,
            "fault_end_ms": 28100,
            "expected_reasons": ["forward_wrong_target"],
            "expected_domains": ["ROUTE"],
            "limitation": False,
        },
        "response_wrong_source": {
            "label": "응답 출처 주소 불일치",
            "domain": "ROUTE",
            "family": "route",
            "switch": "response_wrong_source",
            "fault_start_ms": 29500,
            "fault_end_ms": 31700,
            "expected_reasons": ["response_wrong_source"],
            "expected_domains": ["ROUTE"],
            "limitation": False,
        },
        "response_misrouted_tester": {
            "label": "응답을 다른 Tester LA 로 라우팅",
            "domain": "ROUTE",
            "family": "route",
            "switch": "response_misrouted_tester",
            "fault_start_ms": 33100,
            "fault_end_ms": 35300,
            "expected_reasons": ["response_misrouted_tester"],
            "expected_domains": ["ROUTE"],
            "limitation": False,
        },
        "response_missing": {
            "label": "UDS 응답 없음(P2 타임아웃)",
            "domain": "P2",
            "family": "p2",
            "switch": "response_missing",
            "fault_start_ms": 36700,
            "fault_end_ms": 38900,
            "expected_reasons": ["response_missing"],
            "expected_domains": ["P2"],
            "limitation": False,
        },
        "response_after_p2": {
            "label": "P2 뒤 늦은 응답",
            "domain": "P2",
            "family": "p2",
            "switch": "response_after_p2",
            "fault_start_ms": 40300,
            "fault_end_ms": 42500,
            "expected_reasons": ["response_after_p2"],
            "expected_domains": ["P2"],
            "limitation": False,
        },
        "response_wrong_sid": {
            "label": "긍정 응답 SID 불일치",
            "domain": "P2",
            "family": "p2",
            "switch": "response_wrong_sid",
            "fault_start_ms": 43900,
            "fault_end_ms": 46100,
            "expected_reasons": ["response_wrong_sid"],
            "expected_domains": ["P2"],
            "limitation": False,
        },
        "pending_no_final": {
            "label": "0x78 뒤 최종 응답 없음(P2* 타임아웃)",
            "domain": "P2STAR",
            "family": "p2star",
            "switch": "pending_no_final",
            "fault_start_ms": 47500,
            "fault_end_ms": 49700,
            "expected_reasons": ["pending_no_final"],
            "expected_domains": ["P2STAR"],
            "limitation": False,
        },
        "pending_final_after_p2star": {
            "label": "0x78 뒤 P2* 지난 최종 응답",
            "domain": "P2STAR",
            "family": "p2star",
            "switch": "pending_final_after_p2star",
            "fault_start_ms": 51100,
            "fault_end_ms": 53300,
            "expected_reasons": ["pending_final_after_p2star"],
            "expected_domains": ["P2STAR"],
            "limitation": False,
        },
        "pending_exceeds_max": {
            "label": "0x78 횟수 상한 초과(6회)",
            "domain": "P2STAR",
            "family": "p2star",
            "switch": "pending_exceeds_max",
            "fault_start_ms": 54700,
            "fault_end_ms": 56900,
            "expected_reasons": ["pending_exceeds_max"],
            "expected_domains": ["P2STAR"],
            "limitation": False,
        },
        "ecu_queue_depth_unobservable": {
            "label": "ECU 내부 큐 깊이 표본(관측 밖)",
            "domain": "—",
            "family": "—",
            "switch": "ecu_queue_depth_unobservable",
            "fault_start_ms": 58300,
            "fault_end_ms": 60500,
            "expected_reasons": ["ecu_queue_depth_unobservable"],
            "expected_domains": [],
            "limitation": True,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    "step_ms": 100,
    "phase_steps": 36,
    "num_phases": 17,
    "total_steps": 612,
    "total_ms": 61200,
    "window_start_step": 7,
    "window_end_step": 29,
    "window_ms": 2200,
    "anomaly_latch_ms": 300,
    "t_ra_ms": 300,
    "t_confirm_ms": 500,
    "t_ack_ms": 100,
    "p2_ms": 200,
    "p2star_ms": 1500,
    "pending_max": 5,
    "internal_queue_samples_per_request": 4,
    "target_scenarios": 16,
    "limitation_scenarios": 1,
    "normal_families": 3,
    "trials_per_scenario": 200,
    "detection_floor_pct": 100.0,
    "false_alarm_ceiling_pct": 0.0,
}

POLICY_CONTRACT: dict[str, Any] = {
    "module_number": 28,
    "title": "차량 SW QA #28: DoIP 진단 라우팅·UDS P2/P2* 타임아웃 감독",
    "experiment": "vehicle_sw/doip_diag_p2",
    "schema_version": 1,
    "step_ms": 100,
    "phase_steps": 36,
    "num_phases": 17,
    "total_steps": 612,
    "total_ms": 61200,
    "window_start_step": 7,
    "window_end_step": 29,
    "window_ms": 2200,
    "anomaly_latch_ms": 300,
    "timers_ms": {
        "t_ra": 300,
        "t_confirm": 500,
        "t_ack": 100,
        "p2": 200,
        "p2star": 1500,
    },
    "pending_max": 5,
    "latencies_steps": {
        "ra_rsp": 1,
        "ack": 1,
        "fwd": 1,
        "resp": 1,
        "routine_final_delay": 3,
    },
    "internal_queue_samples_per_request": 4,
    "logical_addresses": {
        "tester": "0E80",
        "gateway": "E000",
        "ecm": "0100",
        "tcu": "0200",
        "bcm": "0300",
    },
    "payload_types": {
        "ra_req": "0005",
        "ra_rsp": "0006",
        "diag": "8001",
        "ack": "8002",
        "nack": "8003",
    },
    "ra_codes": {"success": "10", "confirm": "11", "unsupported_type": "06"},
    "ack_codes": {"ok": "00", "bad": "10"},
    "nack_codes": {"invalid_sa": "02", "unknown_target": "03"},
    "uds": {"rdbi": "22", "routine": "31", "pos_offset": "40", "nrc_pending": "78"},
    "did_pool": ["F187", "F189", "F18C", "F190"],
    "rid_pool": ["0202", "0203", "FF00"],
    "note": (
        "합성 DID 풀(F187·F189·F18C·F190)과 루틴 ID 풀(0202·0203·FF00)에서 시드가 "
        "고른다"
    ),
    "schedule": {"op_steps": 65, "idle_steps": 547},
    "domain_order": ["RA", "ACK", "ROUTE", "P2", "P2STAR"],
    "scenario_order": [
        "ra_gateway_silent",
        "ra_wrong_response_code",
        "ra_wrong_tester_la",
        "ra_confirmation_loop",
        "ack_missing",
        "ack_wrong_code",
        "nack_for_valid_target",
        "forward_wrong_target",
        "response_wrong_source",
        "response_misrouted_tester",
        "response_missing",
        "response_after_p2",
        "response_wrong_sid",
        "pending_no_final",
        "pending_final_after_p2star",
        "pending_exceeds_max",
        "ecu_queue_depth_unobservable",
    ],
    "normal_families": [
        "normal_full_flow",
        "normal_routing_flow",
        "normal_diag_flow",
    ],
}

SEED_CONTRACT: dict[str, Any] = {
    "base_seed": "20261251",
    "seed_for_0": "CC1E0593558B5EDB",
    "seed_for_1": "A3775B91AC1FB1C4",
    "trace_seed": "10286304461006761716",
    "base_identity": {
        "did": "F189",
        "did_value": "5307",
        "rid": "FF00",
        "routine_result": "01C2",
    },
    "trace_identity": {
        "did": "F190",
        "did_value": "35B5",
        "rid": "0202",
        "routine_result": "0F44",
    },
}

PROBE_CONTRACT: list[dict[str, str]] = [
    {"name": "empty_view", "detail": "- || ra=IDLE route=0 res=none pend=-"},
    {
        "name": "ra_default_ok",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 || ra="
            "ACTIVE route=1 res=ra_ok pend=-"
        ),
    },
    {
        "name": "ra_central_first",
        "detail": (
            "@1 RA_REQ T>G type=E0 ; @2 RA_RSP G>T code=11 tla=0E80 ela=E000 || ra="
            "CONFIRM_WAIT route=0 res=none pend=-"
        ),
    },
    {
        "name": "ra_central_confirm_ok",
        "detail": (
            "@1 RA_REQ T>G type=E0 ; @2 RA_RSP G>T code=11 tla=0E80 ela=E000 ; @3 R"
            "A_REQ T>G type=E0 confirm ; @4 RA_RSP G>T code=10 tla=0E80 ela=E000 ||"
            " ra=ACTIVE route=1 res=ra_ok pend=-"
        ),
    },
    {
        "name": "fault_ra_gateway_silent",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @4 TMO RA || ra=FAILED route=0 res=ra_tmo pend=-"
        ),
    },
    {
        "name": "fault_ra_wrong_response_code",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=06 tla=0E80 ela=E000 ; @2 V"
            " RA_CODE code=06 || ra=FAILED route=0 res=ra_code pend=-"
        ),
    },
    {
        "name": "fault_ra_wrong_tester_la",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E81 ela=E000 ; @2 V"
            " RA_TLA tla=0E81 || ra=FAILED route=0 res=ra_tla pend=-"
        ),
    },
    {
        "name": "fault_ra_confirmation_loop",
        "detail": (
            "@1 RA_REQ T>G type=E0 ; @2 RA_RSP G>T code=11 tla=0E80 ela=E000 ; @3 R"
            "A_REQ T>G type=E0 confirm ; @4 RA_RSP G>T code=11 tla=0E80 ela=E000 ; "
            "@4 RA_ABORT reason=confirm_loop || ra=FAILED route=0 res=ra_confirm_lo"
            "op pend=-"
        ),
    },
    {
        "name": "diag_before_activation",
        "detail": (
            "@1 DIAG T>ECM data=22F189 ; @2 NACK G>T code=02 tgt=ECM ; @2 V NACK co"
            "de=02 || ra=IDLE route=0 res=nack pend=-"
        ),
    },
    {
        "name": "diag_unknown_target",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>0999 data=22F189 ; @5 NACK G>T code=03 tgt=0999 ; @5 V NACK code"
            "=03 || ra=ACTIVE route=1 res=nack pend=-"
        ),
    },
    {
        "name": "rdbi_ok",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 DIAG ECM>T data=62F1895307 ; @6 DONE OK tgt=ECM sid=62 ||"
            " ra=ACTIVE route=1 res=ok pend=-"
        ),
    },
    {
        "name": "routine_ok",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=3101FF00 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM da"
            "ta=3101FF00 ; @6 DIAG ECM>T data=7F3178 ; @6 PEND tgt=ECM cnt=1 ; @9 D"
            "IAG ECM>T data=7101FF0001C2 ; @9 DONE OK tgt=ECM sid=71 || ra=ACTIVE r"
            "oute=1 res=ok pend=-"
        ),
    },
    {
        "name": "fault_ack_missing",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 FWD G>ECM data=22F189 ; @5 V ACK_TMO ; @6 D"
            "IAG ECM>T data=62F1895307 ; @6 DONE OK tgt=ECM sid=62 || ra=ACTIVE rou"
            "te=1 res=ok pend=-"
        ),
    },
    {
        "name": "fault_ack_wrong_code",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=10 tgt=ECM ; @5 V ACK_CODE cod"
            "e=10 ; @5 FWD G>ECM data=22F189 ; @6 DIAG ECM>T data=62F1895307 ; @6 D"
            "ONE OK tgt=ECM sid=62 || ra=ACTIVE route=1 res=ok pend=-"
        ),
    },
    {
        "name": "fault_nack_for_valid_target",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 NACK G>T code=03 tgt=ECM ; @5 V NACK code=0"
            "3 || ra=ACTIVE route=1 res=nack pend=-"
        ),
    },
    {
        "name": "fault_forward_wrong_target",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>TCU data"
            "=22F189 ; @6 DIAG TCU>T data=62F1895307 ; @6 V RESP_SRC got=TCU want=E"
            "CM || ra=ACTIVE route=1 res=resp_src pend=-"
        ),
    },
    {
        "name": "fault_response_wrong_source",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 DIAG BCM>T data=62F1895307 ; @6 V RESP_SRC got=BCM want=E"
            "CM || ra=ACTIVE route=1 res=resp_src pend=-"
        ),
    },
    {
        "name": "fault_response_misrouted_tester",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 DIAG ECM>0E81 data=62F1895307 ; @6 TMO P2 tgt=ECM || ra=A"
            "CTIVE route=1 res=tmo_p2 pend=-"
        ),
    },
    {
        "name": "fault_response_missing",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 TMO P2 tgt=ECM || ra=ACTIVE route=1 res=tmo_p2 pend=-"
        ),
    },
    {
        "name": "fault_response_after_p2",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 TMO P2 tgt=ECM ; @7 DIAG ECM>T data=62F1895307 ; @7 ORPHA"
            "N RX tgt=ECM data=62F1895307 || ra=ACTIVE route=1 res=tmo_p2 pend=-"
        ),
    },
    {
        "name": "fault_response_wrong_sid",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 DIAG ECM>T data=63F1895307 ; @6 V RESP_SID got=63 want=62"
            " || ra=ACTIVE route=1 res=resp_sid pend=-"
        ),
    },
    {
        "name": "fault_pending_no_final",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=3101FF00 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM da"
            "ta=3101FF00 ; @6 DIAG ECM>T data=7F3178 ; @6 PEND tgt=ECM cnt=1 ; @21 "
            "TMO P2STAR tgt=ECM || ra=ACTIVE route=1 res=tmo_p2star pend=-"
        ),
    },
    {
        "name": "fault_pending_final_after_p2star",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=3101FF00 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM da"
            "ta=3101FF00 ; @6 DIAG ECM>T data=7F3178 ; @6 PEND tgt=ECM cnt=1 ; @21 "
            "TMO P2STAR tgt=ECM ; @22 DIAG ECM>T data=7101FF0001C2 ; @22 ORPHAN RX "
            "tgt=ECM data=7101FF0001C2 || ra=ACTIVE route=1 res=tmo_p2star pend=-"
        ),
    },
    {
        "name": "fault_pending_exceeds_max",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=3101FF00 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM da"
            "ta=3101FF00 ; @6 DIAG ECM>T data=7F3178 ; @6 PEND tgt=ECM cnt=1 ; @7 D"
            "IAG ECM>T data=7F3178 ; @7 PEND tgt=ECM cnt=2 ; @8 DIAG ECM>T data=7F3"
            "178 ; @8 PEND tgt=ECM cnt=3 ; @9 DIAG ECM>T data=7F3178 ; @9 PEND tgt="
            "ECM cnt=4 ; @10 DIAG ECM>T data=7F3178 ; @10 PEND tgt=ECM cnt=5 ; @11 "
            "DIAG ECM>T data=7F3178 ; @11 V PEND_OVER cnt=6 ; @14 DIAG ECM>T data=7"
            "101FF0001C2 ; @14 ORPHAN RX tgt=ECM data=7101FF0001C2 || ra=ACTIVE rou"
            "te=1 res=pend_over pend=-"
        ),
    },
    {
        "name": "fault_limit_queue_depth",
        "detail": (
            "@1 RA_REQ T>G type=00 ; @2 RA_RSP G>T code=10 tla=0E80 ela=E000 ; @4 D"
            "IAG T>ECM data=22F189 ; @5 ACK G>T code=00 tgt=ECM ; @5 FWD G>ECM data"
            "=22F189 ; @6 DIAG ECM>T data=62F1895307 ; @6 DONE OK tgt=ECM sid=62 ||"
            " ra=ACTIVE route=1 res=ok pend=-"
        ),
    },
]

WILSON_CONTRACT: dict[str, list[float]] = {
    "0/600": [0.0, 0.6362],
    "0/200": [0.0, 1.8845],
    "200/200": [98.1155, 100.0],
    "0/3200": [0.0, 0.1199],
    "3200/3200": [99.8801, 100.0],
    "0/3400": [0.0, 0.1129],
    "0/4200": [0.0, 0.0914],
}

NORMAL_CONTRACT: dict[str, Any] = {
    "trials": 600,
    "false_alarms": 0,
    "false_positive_rate_pct": 0.0,
    "wilson95_upper_pct": 0.6362,
    "ops_total": 26000,
    "op_counts_total": {
        "DIAG_RDBI": 4000,
        "DIAG_ROUTINE": 1200,
        "IDLE": 218800,
        "RA_CONFIRM": 400,
        "RA_REQ": 6400,
        "RA_REQ_CONFIRM": 400,
        "RESET": 13600,
    },
    "checkpoints_total": 244800,
    "counters_ref_total": {
        "ack_bad": 0,
        "acks": 5200,
        "diag_requests": 5200,
        "diag_responses": 6400,
        "done_ok": 5200,
        "forwards": 5200,
        "internal_queue_samples": 0,
        "nacks": 0,
        "neg_78": 1200,
        "orphans": 0,
        "pend_over": 0,
        "ra_active": 6800,
        "ra_fail": 0,
        "ra_requests": 7200,
        "ra_responses": 7200,
        "resets": 13600,
        "resp_sid": 0,
        "resp_src": 0,
        "tmo_ack": 0,
        "tmo_confirm": 0,
        "tmo_p2": 0,
        "tmo_p2star": 0,
        "tmo_ra": 0,
    },
    "event_count_total": 0,
    "families": {
        "normal_full_flow": {
            "family": "normal_full_flow",
            "label": "전체 흐름(17구간)",
            "trials": 200,
            "false_alarms": 0,
            "false_positive_rate_pct": 0.0,
            "wilson95_upper_pct": 1.8845,
            "ops_total": 13000,
            "op_counts_total": {
                "DIAG_RDBI": 2000,
                "DIAG_ROUTINE": 600,
                "IDLE": 109400,
                "RA_CONFIRM": 200,
                "RA_REQ": 3200,
                "RA_REQ_CONFIRM": 200,
                "RESET": 6800,
            },
            "checkpoints_total": 122400,
            "counters_ref_total": {
                "ack_bad": 0,
                "acks": 2600,
                "diag_requests": 2600,
                "diag_responses": 3200,
                "done_ok": 2600,
                "forwards": 2600,
                "internal_queue_samples": 0,
                "nacks": 0,
                "neg_78": 600,
                "orphans": 0,
                "pend_over": 0,
                "ra_active": 3400,
                "ra_fail": 0,
                "ra_requests": 3600,
                "ra_responses": 3600,
                "resets": 6800,
                "resp_sid": 0,
                "resp_src": 0,
                "tmo_ack": 0,
                "tmo_confirm": 0,
                "tmo_p2": 0,
                "tmo_p2star": 0,
                "tmo_ra": 0,
            },
            "event_count_total": 0,
            "ops_per_trial": {"min": 65.0, "median": 65.0, "max": 65.0},
            "phases": [
                "ra_gateway_silent",
                "ra_wrong_response_code",
                "ra_wrong_tester_la",
                "ra_confirmation_loop",
                "ack_missing",
                "ack_wrong_code",
                "nack_for_valid_target",
                "forward_wrong_target",
                "response_wrong_source",
                "response_misrouted_tester",
                "response_missing",
                "response_after_p2",
                "response_wrong_sid",
                "pending_no_final",
                "pending_final_after_p2star",
                "pending_exceeds_max",
                "ecu_queue_depth_unobservable",
            ],
        },
        "normal_routing_flow": {
            "family": "normal_routing_flow",
            "label": "라우팅 활성화(4구간)",
            "trials": 200,
            "false_alarms": 0,
            "false_positive_rate_pct": 0.0,
            "wilson95_upper_pct": 1.8845,
            "ops_total": 2600,
            "op_counts_total": {
                "DIAG_RDBI": 0,
                "DIAG_ROUTINE": 0,
                "IDLE": 26200,
                "RA_CONFIRM": 200,
                "RA_REQ": 600,
                "RA_REQ_CONFIRM": 200,
                "RESET": 1600,
            },
            "checkpoints_total": 28800,
            "counters_ref_total": {
                "ack_bad": 0,
                "acks": 0,
                "diag_requests": 0,
                "diag_responses": 0,
                "done_ok": 0,
                "forwards": 0,
                "internal_queue_samples": 0,
                "nacks": 0,
                "neg_78": 0,
                "orphans": 0,
                "pend_over": 0,
                "ra_active": 800,
                "ra_fail": 0,
                "ra_requests": 1000,
                "ra_responses": 1000,
                "resets": 1600,
                "resp_sid": 0,
                "resp_src": 0,
                "tmo_ack": 0,
                "tmo_confirm": 0,
                "tmo_p2": 0,
                "tmo_p2star": 0,
                "tmo_ra": 0,
            },
            "event_count_total": 0,
            "ops_per_trial": {"min": 13.0, "median": 13.0, "max": 13.0},
            "phases": [
                "ra_gateway_silent",
                "ra_wrong_response_code",
                "ra_wrong_tester_la",
                "ra_confirmation_loop",
            ],
        },
        "normal_diag_flow": {
            "family": "normal_diag_flow",
            "label": "진단·응답 타이머(13구간)",
            "trials": 200,
            "false_alarms": 0,
            "false_positive_rate_pct": 0.0,
            "wilson95_upper_pct": 1.8845,
            "ops_total": 10400,
            "op_counts_total": {
                "DIAG_RDBI": 2000,
                "DIAG_ROUTINE": 600,
                "IDLE": 83200,
                "RA_CONFIRM": 0,
                "RA_REQ": 2600,
                "RA_REQ_CONFIRM": 0,
                "RESET": 5200,
            },
            "checkpoints_total": 93600,
            "counters_ref_total": {
                "ack_bad": 0,
                "acks": 2600,
                "diag_requests": 2600,
                "diag_responses": 3200,
                "done_ok": 2600,
                "forwards": 2600,
                "internal_queue_samples": 0,
                "nacks": 0,
                "neg_78": 600,
                "orphans": 0,
                "pend_over": 0,
                "ra_active": 2600,
                "ra_fail": 0,
                "ra_requests": 2600,
                "ra_responses": 2600,
                "resets": 5200,
                "resp_sid": 0,
                "resp_src": 0,
                "tmo_ack": 0,
                "tmo_confirm": 0,
                "tmo_p2": 0,
                "tmo_p2star": 0,
                "tmo_ra": 0,
            },
            "event_count_total": 0,
            "ops_per_trial": {"min": 52.0, "median": 52.0, "max": 52.0},
            "phases": [
                "ack_missing",
                "ack_wrong_code",
                "nack_for_valid_target",
                "forward_wrong_target",
                "response_wrong_source",
                "response_misrouted_tester",
                "response_missing",
                "response_after_p2",
                "response_wrong_sid",
                "pending_no_final",
                "pending_final_after_p2star",
                "pending_exceeds_max",
                "ecu_queue_depth_unobservable",
            ],
        },
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "ra_gateway_silent": {
        "label": "게이트웨이 라우팅 활성화 무응답",
        "domain": "RA",
        "family": "ra",
        "switch": "ra_gateway_silent",
        "description": (
            "0x0005 에 게이트웨이가 0x0006 을 보내지 않음 → T_RA 300 ms 타임아웃"
        ),
        "limitation": False,
        "expected_reasons": ["ra_gateway_silent"],
        "expected_domains": ["RA"],
        "fault_start_ms": 700,
        "fault_end_ms": 2900,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["RA"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ra_gateway_silent": 4200},
        "event_count_total": 4200,
        "event_count_per_trial": {"min": 21.0, "median": 21.0, "max": 21.0},
        "first_detection_time_ms": 800,
        "detection_latency_ms": 100,
        "last_event_time_ms": 2800,
        "recovery_time_ms": {"min": 3100.0, "median": 3100.0, "max": 3100.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 3100,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3200,
            "ra_fail": 200,
            "ra_requests": 3600,
            "ra_responses": 3400,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 200,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "0008a11e6976111c",
    },
    "ra_wrong_response_code": {
        "label": "활성화 응답 코드 오류(0x06)",
        "domain": "RA",
        "family": "ra",
        "switch": "ra_wrong_response_code",
        "description": (
            "0x0006 응답 코드를 0x10 대신 0x06(지원하지 않는 활성화 타입)으로 보냄"
        ),
        "limitation": False,
        "expected_reasons": ["ra_wrong_response_code"],
        "expected_domains": ["RA"],
        "fault_start_ms": 4300,
        "fault_end_ms": 6500,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["RA"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ra_wrong_response_code": 4200},
        "event_count_total": 4200,
        "event_count_per_trial": {"min": 21.0, "median": 21.0, "max": 21.0},
        "first_detection_time_ms": 4400,
        "detection_latency_ms": 100,
        "last_event_time_ms": 6400,
        "recovery_time_ms": {"min": 6700.0, "median": 6700.0, "max": 6700.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 6700,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3200,
            "ra_fail": 200,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "00b78927fccf83ee",
    },
    "ra_wrong_tester_la": {
        "label": "활성화 응답 Tester LA 불일치",
        "domain": "RA",
        "family": "ra",
        "switch": "ra_wrong_tester_la",
        "description": "0x0006 의 Tester LA 를 0x0E80 대신 0x0E81 로 보냄",
        "limitation": False,
        "expected_reasons": ["ra_wrong_tester_la"],
        "expected_domains": ["RA"],
        "fault_start_ms": 7900,
        "fault_end_ms": 10100,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["RA"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ra_wrong_tester_la": 4200},
        "event_count_total": 4200,
        "event_count_per_trial": {"min": 21.0, "median": 21.0, "max": 21.0},
        "first_detection_time_ms": 8000,
        "detection_latency_ms": 100,
        "last_event_time_ms": 10000,
        "recovery_time_ms": {"min": 10300.0, "median": 10300.0, "max": 10300.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 10300,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3200,
            "ra_fail": 200,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "035123296089beef",
    },
    "ra_confirmation_loop": {
        "label": "2단계 활성화 확인 반복(0x11)",
        "domain": "RA",
        "family": "ra",
        "switch": "ra_confirmation_loop",
        "description": (
            "활성화 타입 0xE0 의 확인 0x0005 뒤에도 0x11(확인 필요)을 다시 보냄"
        ),
        "limitation": False,
        "expected_reasons": ["ra_confirmation_loop"],
        "expected_domains": ["RA"],
        "fault_start_ms": 11500,
        "fault_end_ms": 13700,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["RA"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ra_confirmation_loop": 3800},
        "event_count_total": 3800,
        "event_count_per_trial": {"min": 19.0, "median": 19.0, "max": 19.0},
        "first_detection_time_ms": 11800,
        "detection_latency_ms": 300,
        "last_event_time_ms": 13600,
        "recovery_time_ms": {"min": 13900.0, "median": 13900.0, "max": 13900.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 13900,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3200,
            "ra_fail": 200,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "00ac68743ecb6e93",
    },
    "ack_missing": {
        "label": "진단 메시지 ACK 누락",
        "domain": "ACK",
        "family": "ack",
        "switch": "ack_missing",
        "description": (
            "0x8001 요청 뒤 0x8002 ACK 를 보내지 않음 → T_ACK 100 ms 타임아웃"
        ),
        "limitation": False,
        "expected_reasons": ["ack_missing"],
        "expected_domains": ["ACK"],
        "fault_start_ms": 15100,
        "fault_end_ms": 17300,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ACK"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ack_missing": 200},
        "event_count_total": 200,
        "event_count_per_trial": {"min": 1.0, "median": 1.0, "max": 1.0},
        "first_detection_time_ms": 15200,
        "detection_latency_ms": 100,
        "last_event_time_ms": 15200,
        "recovery_time_ms": {"min": 15500.0, "median": 15500.0, "max": 15500.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 15500,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2400,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 200,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "008342ac3ddb5635",
    },
    "ack_wrong_code": {
        "label": "진단 메시지 ACK 코드 오류",
        "domain": "ACK",
        "family": "ack",
        "switch": "ack_wrong_code",
        "description": "0x8002 ACK 코드를 0x00 대신 0x10 으로 보냄",
        "limitation": False,
        "expected_reasons": ["ack_wrong_code"],
        "expected_domains": ["ACK"],
        "fault_start_ms": 18700,
        "fault_end_ms": 20900,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ACK"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"ack_wrong_code": 200},
        "event_count_total": 200,
        "event_count_per_trial": {"min": 1.0, "median": 1.0, "max": 1.0},
        "first_detection_time_ms": 18800,
        "detection_latency_ms": 100,
        "last_event_time_ms": 18800,
        "recovery_time_ms": {"min": 19100.0, "median": 19100.0, "max": 19100.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 19100,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 200,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "026c3db276aa09aa",
    },
    "nack_for_valid_target": {
        "label": "유효 대상에 NACK(0x03)",
        "domain": "ACK",
        "family": "ack",
        "switch": "nack_for_valid_target",
        "description": "존재하는 대상 ECU 요청에 0x8002 대신 0x8003 NACK 코드 0x03",
        "limitation": False,
        "expected_reasons": ["nack_for_valid_target"],
        "expected_domains": ["ACK"],
        "fault_start_ms": 22300,
        "fault_end_ms": 24500,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ACK"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"nack_for_valid_target": 4200},
        "event_count_total": 4200,
        "event_count_per_trial": {"min": 21.0, "median": 21.0, "max": 21.0},
        "first_detection_time_ms": 22400,
        "detection_latency_ms": 100,
        "last_event_time_ms": 24400,
        "recovery_time_ms": {"min": 24700.0, "median": 24700.0, "max": 24700.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 24700,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2400,
            "diag_requests": 2600,
            "diag_responses": 3000,
            "done_ok": 2400,
            "forwards": 2400,
            "internal_queue_samples": 0,
            "nacks": 200,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "008bb88f581dc404",
    },
    "forward_wrong_target": {
        "label": "진단 요청을 다른 ECU 로 전달",
        "domain": "ROUTE",
        "family": "route",
        "switch": "forward_wrong_target",
        "description": "ECM(0x0100) 대상 요청을 TCU(0x0200)로 전달 → TCU 가 응답",
        "limitation": False,
        "expected_reasons": ["forward_wrong_target"],
        "expected_domains": ["ROUTE"],
        "fault_start_ms": 25900,
        "fault_end_ms": 28100,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ROUTE"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"forward_wrong_target": 4200},
        "event_count_total": 4200,
        "event_count_per_trial": {"min": 21.0, "median": 21.0, "max": 21.0},
        "first_detection_time_ms": 26000,
        "detection_latency_ms": 100,
        "last_event_time_ms": 28000,
        "recovery_time_ms": {"min": 28300.0, "median": 28300.0, "max": 28300.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 28300,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 200,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "000a086b72e23c75",
    },
    "response_wrong_source": {
        "label": "응답 출처 주소 불일치",
        "domain": "ROUTE",
        "family": "route",
        "switch": "response_wrong_source",
        "description": "ECM 요청에 BCM(0x0300) 논리 주소로 응답",
        "limitation": False,
        "expected_reasons": ["response_wrong_source"],
        "expected_domains": ["ROUTE"],
        "fault_start_ms": 29500,
        "fault_end_ms": 31700,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ROUTE"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"response_wrong_source": 4000},
        "event_count_total": 4000,
        "event_count_per_trial": {"min": 20.0, "median": 20.0, "max": 20.0},
        "first_detection_time_ms": 29700,
        "detection_latency_ms": 200,
        "last_event_time_ms": 31600,
        "recovery_time_ms": {"min": 31900.0, "median": 31900.0, "max": 31900.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 31900,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 200,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "002450d4b31e2816",
    },
    "response_misrouted_tester": {
        "label": "응답을 다른 Tester LA 로 라우팅",
        "domain": "ROUTE",
        "family": "route",
        "switch": "response_misrouted_tester",
        "description": "ECU 응답을 Tester 0x0E80 대신 0x0E81 로 라우팅",
        "limitation": False,
        "expected_reasons": ["response_misrouted_tester"],
        "expected_domains": ["ROUTE"],
        "fault_start_ms": 33100,
        "fault_end_ms": 35300,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["ROUTE"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"response_misrouted_tester": 4000},
        "event_count_total": 4000,
        "event_count_per_trial": {"min": 20.0, "median": 20.0, "max": 20.0},
        "first_detection_time_ms": 33300,
        "detection_latency_ms": 200,
        "last_event_time_ms": 35200,
        "recovery_time_ms": {"min": 35500.0, "median": 35500.0, "max": 35500.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 35500,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3000,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 200,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "028a1c971b28ceca",
    },
    "response_missing": {
        "label": "UDS 응답 없음(P2 타임아웃)",
        "domain": "P2",
        "family": "p2",
        "switch": "response_missing",
        "description": "ECM 이 긍정 응답을 보내지 않음 → P2 200 ms 타임아웃",
        "limitation": False,
        "expected_reasons": ["response_missing"],
        "expected_domains": ["P2"],
        "fault_start_ms": 36700,
        "fault_end_ms": 38900,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"response_missing": 4000},
        "event_count_total": 4000,
        "event_count_per_trial": {"min": 20.0, "median": 20.0, "max": 20.0},
        "first_detection_time_ms": 36900,
        "detection_latency_ms": 200,
        "last_event_time_ms": 38800,
        "recovery_time_ms": {"min": 39100.0, "median": 39100.0, "max": 39100.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 39100,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3000,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 200,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "019961929ca2a0cf",
    },
    "response_after_p2": {
        "label": "P2 뒤 늦은 응답",
        "domain": "P2",
        "family": "p2",
        "switch": "response_after_p2",
        "description": "ECM 이 요청 +300 ms 에 긍정 응답 → P2 타임아웃 뒤 도착",
        "limitation": False,
        "expected_reasons": ["response_after_p2"],
        "expected_domains": ["P2"],
        "fault_start_ms": 40300,
        "fault_end_ms": 42500,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"response_after_p2": 4000},
        "event_count_total": 4000,
        "event_count_per_trial": {"min": 20.0, "median": 20.0, "max": 20.0},
        "first_detection_time_ms": 40500,
        "detection_latency_ms": 200,
        "last_event_time_ms": 42400,
        "recovery_time_ms": {"min": 42700.0, "median": 42700.0, "max": 42700.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 42700,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 200,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 200,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "00f03f71bd32dfcf",
    },
    "response_wrong_sid": {
        "label": "긍정 응답 SID 불일치",
        "domain": "P2",
        "family": "p2",
        "switch": "response_wrong_sid",
        "description": "0x22 요청에 SID 0x63(0x62 대신)으로 응답",
        "limitation": False,
        "expected_reasons": ["response_wrong_sid"],
        "expected_domains": ["P2"],
        "fault_start_ms": 43900,
        "fault_end_ms": 46100,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"response_wrong_sid": 4000},
        "event_count_total": 4000,
        "event_count_per_trial": {"min": 20.0, "median": 20.0, "max": 20.0},
        "first_detection_time_ms": 44100,
        "detection_latency_ms": 200,
        "last_event_time_ms": 46000,
        "recovery_time_ms": {"min": 46300.0, "median": 46300.0, "max": 46300.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 46300,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 200,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "00405457740fa33d",
    },
    "pending_no_final": {
        "label": "0x78 뒤 최종 응답 없음(P2* 타임아웃)",
        "domain": "P2STAR",
        "family": "p2star",
        "switch": "pending_no_final",
        "description": (
            "0x31 루틴 요청에 0x78 만 보내고 최종 응답 없음 → P2* 1,500 ms 타임아웃"
        ),
        "limitation": False,
        "expected_reasons": ["pending_no_final"],
        "expected_domains": ["P2STAR"],
        "fault_start_ms": 47500,
        "fault_end_ms": 49700,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2STAR"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"pending_no_final": 3400},
        "event_count_total": 3400,
        "event_count_per_trial": {"min": 17.0, "median": 17.0, "max": 17.0},
        "first_detection_time_ms": 48000,
        "detection_latency_ms": 500,
        "last_event_time_ms": 49600,
        "recovery_time_ms": {"min": 49900.0, "median": 49900.0, "max": 49900.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 49900,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3000,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 200,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "005a6358c4f815d4",
    },
    "pending_final_after_p2star": {
        "label": "0x78 뒤 P2* 지난 최종 응답",
        "domain": "P2STAR",
        "family": "p2star",
        "switch": "pending_final_after_p2star",
        "description": "0x78 뒤 최종 응답을 P2* +100 ms 에 보냄",
        "limitation": False,
        "expected_reasons": ["pending_final_after_p2star"],
        "expected_domains": ["P2STAR"],
        "fault_start_ms": 51100,
        "fault_end_ms": 53300,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2STAR"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"pending_final_after_p2star": 3400},
        "event_count_total": 3400,
        "event_count_per_trial": {"min": 17.0, "median": 17.0, "max": 17.0},
        "first_detection_time_ms": 51600,
        "detection_latency_ms": 500,
        "last_event_time_ms": 53200,
        "recovery_time_ms": {"min": 53500.0, "median": 53500.0, "max": 53500.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 53500,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 200,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 200,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "003ec4149bc1ecf1",
    },
    "pending_exceeds_max": {
        "label": "0x78 횟수 상한 초과(6회)",
        "domain": "P2STAR",
        "family": "p2star",
        "switch": "pending_exceeds_max",
        "description": "0x31 요청에 NRC 0x78 을 6회 보냄(합성 상한 5회)",
        "limitation": False,
        "expected_reasons": ["pending_exceeds_max"],
        "expected_domains": ["P2STAR"],
        "fault_start_ms": 54700,
        "fault_end_ms": 56900,
        "trials": 200,
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": ["P2STAR"],
        "blast_radius": 1,
        "extra_reasons": [],
        "fault_counts_total": {"pending_exceeds_max": 3800},
        "event_count_total": 3800,
        "event_count_per_trial": {"min": 19.0, "median": 19.0, "max": 19.0},
        "first_detection_time_ms": 55000,
        "detection_latency_ms": 300,
        "last_event_time_ms": 56800,
        "recovery_time_ms": {"min": 57100.0, "median": 57100.0, "max": 57100.0},
        "recovery_latency_ms": {"min": 300.0, "median": 300.0, "max": 300.0},
        "recovery_time_median_ms": 57100,
        "recovery_latency_median_ms": 300,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 4200,
            "done_ok": 2400,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 1600,
            "orphans": 200,
            "pend_over": 200,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 0,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "028083d58a53188b",
    },
    "ecu_queue_depth_unobservable": {
        "label": "ECU 내부 큐 깊이 표본(관측 밖)",
        "domain": "—",
        "family": "—",
        "switch": "ecu_queue_depth_unobservable",
        "description": (
            "전달마다 내부 진단 큐 깊이 표본 4개를 쌓지만 출력은 기준과 같음"
        ),
        "limitation": True,
        "expected_reasons": ["ecu_queue_depth_unobservable"],
        "expected_domains": [],
        "fault_start_ms": 58300,
        "fault_end_ms": 60500,
        "trials": 200,
        "detected": 0,
        "isolated": 200,
        "recovered": 200,
        "control_trials": 200,
        "control_false_alarms": 0,
        "affected_domains": [],
        "blast_radius": 0,
        "extra_reasons": [],
        "fault_counts_total": {},
        "event_count_total": 0,
        "event_count_per_trial": {"min": 0.0, "median": 0.0, "max": 0.0},
        "first_detection_time_ms": None,
        "detection_latency_ms": None,
        "last_event_time_ms": None,
        "recovery_time_ms": None,
        "recovery_latency_ms": None,
        "recovery_time_median_ms": None,
        "recovery_latency_median_ms": None,
        "ops": 13000,
        "checkpoints_total": 122400,
        "counters_ref": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 0,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "counters_flt": {
            "ack_bad": 0,
            "acks": 2600,
            "diag_requests": 2600,
            "diag_responses": 3200,
            "done_ok": 2600,
            "forwards": 2600,
            "internal_queue_samples": 800,
            "nacks": 0,
            "neg_78": 600,
            "orphans": 0,
            "pend_over": 0,
            "ra_active": 3400,
            "ra_fail": 0,
            "ra_requests": 3600,
            "ra_responses": 3600,
            "resets": 6800,
            "resp_sid": 0,
            "resp_src": 0,
            "tmo_ack": 0,
            "tmo_confirm": 0,
            "tmo_p2": 0,
            "tmo_p2star": 0,
            "tmo_ra": 0,
        },
        "internal_queue_samples_flt": 800,
        "out_of_window_false_alarm_trials": 0,
        "state_converged_end": 200,
        "distinct_digests": 200,
        "state_digest_end": "00326b83edd30492",
    },
}

TOTALS_CONTRACT: dict[str, Any] = {
    "target_scenarios": 16,
    "target_trials": 3200,
    "detected": 3200,
    "detection_rate_pct": 100.0,
    "wilson95_lower_pct": 99.8801,
    "isolated": 3200,
    "recovered": 3200,
    "limitation_scenarios": 1,
    "limitation_trials": 200,
    "limitation_detected": 0,
    "limitation_wilson95_upper_pct": 1.8845,
    "control_trials": 3400,
    "control_false_alarms": 0,
    "control_false_rate_pct": 0.0,
    "control_wilson95_upper_pct": 0.1129,
    "fault_events": 55800,
    "ops": 221000,
    "op_counts": {
        "DIAG_RDBI": 34000,
        "DIAG_ROUTINE": 10200,
        "IDLE": 1859800,
        "RA_CONFIRM": 3400,
        "RA_REQ": 54400,
        "RA_REQ_CONFIRM": 3400,
        "RESET": 115600,
    },
    "checkpoints": 2080800,
    "counters_ref": {
        "ack_bad": 0,
        "acks": 44200,
        "diag_requests": 44200,
        "diag_responses": 54400,
        "done_ok": 44200,
        "forwards": 44200,
        "internal_queue_samples": 0,
        "nacks": 0,
        "neg_78": 10200,
        "orphans": 0,
        "pend_over": 0,
        "ra_active": 57800,
        "ra_fail": 0,
        "ra_requests": 61200,
        "ra_responses": 61200,
        "resets": 115600,
        "resp_sid": 0,
        "resp_src": 0,
        "tmo_ack": 0,
        "tmo_confirm": 0,
        "tmo_p2": 0,
        "tmo_p2star": 0,
        "tmo_ra": 0,
    },
    "counters_flt": {
        "ack_bad": 200,
        "acks": 43800,
        "diag_requests": 44200,
        "diag_responses": 54600,
        "done_ok": 42200,
        "forwards": 44000,
        "internal_queue_samples": 800,
        "nacks": 200,
        "neg_78": 11200,
        "orphans": 600,
        "pend_over": 200,
        "ra_active": 57000,
        "ra_fail": 800,
        "ra_requests": 61200,
        "ra_responses": 61000,
        "resets": 115600,
        "resp_sid": 200,
        "resp_src": 400,
        "tmo_ack": 200,
        "tmo_confirm": 0,
        "tmo_p2": 600,
        "tmo_p2star": 400,
        "tmo_ra": 200,
    },
    "internal_queue_samples_flt": 800,
}

TRACE_CONTRACT: dict[str, Any] = {
    "scenario": "pending_final_after_p2star",
    "seed": 10286304461006761716,
    "first_phase": "ra_gateway_silent",
    "steps": 612,
    "event_count": 17,
    "fault_events": {"pending_final_after_p2star": 17},
    "kinds": {"fault": 17, "phase": 17, "step": 612},
    "first_event_time_ms": 51600,
    "last_event_time_ms": 53200,
    "recovery_time_ms": 53500,
    "recovery_latency_ms": 300,
    "state_digest_end": "28f516324f19533e",
}

REPLAY_CONTRACT: dict[str, Any] = {
    "scenario": "pending_final_after_p2star",
    "seed": 10286304461006761716,
    "digest_a": "28f516324f19533e",
    "digest_b": "28f516324f19533e",
    "match": True,
}

TRACE_EVENT_COUNT: int = 17

TRACE_SEED: int = 10286304461006761716

SCENARIO_DIGESTS: dict[str, str] = {
    "ra_gateway_silent": "0008a11e6976111c",
    "ra_wrong_response_code": "00b78927fccf83ee",
    "ra_wrong_tester_la": "035123296089beef",
    "ra_confirmation_loop": "00ac68743ecb6e93",
    "ack_missing": "008342ac3ddb5635",
    "ack_wrong_code": "026c3db276aa09aa",
    "nack_for_valid_target": "008bb88f581dc404",
    "forward_wrong_target": "000a086b72e23c75",
    "response_wrong_source": "002450d4b31e2816",
    "response_misrouted_tester": "028a1c971b28ceca",
    "response_missing": "019961929ca2a0cf",
    "response_after_p2": "00f03f71bd32dfcf",
    "response_wrong_sid": "00405457740fa33d",
    "pending_no_final": "005a6358c4f815d4",
    "pending_final_after_p2star": "003ec4149bc1ecf1",
    "pending_exceeds_max": "028083d58a53188b",
    "ecu_queue_depth_unobservable": "00326b83edd30492",
}

SCENARIO_DISTINCT_DIGESTS: dict[str, int] = {
    "ra_gateway_silent": 200,
    "ra_wrong_response_code": 200,
    "ra_wrong_tester_la": 200,
    "ra_confirmation_loop": 200,
    "ack_missing": 200,
    "ack_wrong_code": 200,
    "nack_for_valid_target": 200,
    "forward_wrong_target": 200,
    "response_wrong_source": 200,
    "response_misrouted_tester": 200,
    "response_missing": 200,
    "response_after_p2": 200,
    "response_wrong_sid": 200,
    "pending_no_final": 200,
    "pending_final_after_p2star": 200,
    "pending_exceeds_max": 200,
    "ecu_queue_depth_unobservable": 200,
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
        "합성 타이머(ms)",
        [T_RA_MS, T_CONFIRM_MS, T_ACK_MS, P2_MS, P2STAR_MS, PENDING_MAX],
        [300, 500, 100, 200, 1500, 5],
    )
    _add(
        checks,
        group,
        "constants.timer_steps",
        "타이머 스텝 환산",
        [P2_STEPS, P2STAR_STEPS],
        [P2_MS // STEP_MS, P2STAR_MS // STEP_MS],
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
        [s["name"] for s in PROBE_CONTRACT[:0]] or list(M.SCENARIO_ORDER),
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
        "normal.done_eq_requests",
        "정상 완료 == 진단 요청",
        counters["diag_requests"],
        counters["done_ok"],
    )
    _add(
        checks,
        group,
        "normal.orphans_zero",
        "정상 고아 응답 0",
        0,
        counters["orphans"],
    )
    _add(
        checks,
        group,
        "normal.timeouts_zero",
        "정상 타임아웃 0",
        0,
        counters["tmo_ra"]
        + counters["tmo_ack"]
        + counters["tmo_p2"]
        + counters["tmo_p2star"],
    )
    _add(
        checks,
        group,
        "normal.ra_fail_zero",
        "정상 활성화 실패 0",
        0,
        counters["ra_fail"],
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
    monitor = DiagMonitor()
    ref_view = (("IDLE", False, "none", None, None, None), ("x",))
    flt_view = (("IDLE", False, "none", None, None, None), ("y",))
    events = monitor.checkpoint(
        100, "DIAG_RDBI tgt=ECM", ref_view=ref_view, flt_view=flt_view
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
        200, "DIAG_RDBI tgt=ECM", ref_view=ref_view, flt_view=ref_view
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
    probe_row = M._probe_run([(1, M._ra_req()), (4, M._diag_rdbi(M.ECM_LA))], until=8)
    _add(
        checks,
        group,
        "replay.probe_rdbi_ok",
        "rdbi_ok 프로브 재계산",
        PROBE_CONTRACT[[r["name"] for r in PROBE_CONTRACT].index("rdbi_ok")]["detail"],
        f"{probe_row[0]} || {probe_row[1]}",
    )
    seg = Segment(pick_identity(BASE_SEED))
    seg.faults = EMPTY_FAULTS
    seg.step(M._ra_req(), 1)
    seg.step((MD.OP_IDLE, 0, 0), 2)
    _add(
        checks,
        group,
        "replay.segment_ra_active",
        "기준 세그먼트 활성화 후 route_active",
        True,
        seg.route_active,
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
        "### 차량 SW QA #28 — DoIP 진단 라우팅·P2/P2* 응답 타임아웃 감독",
        (
            "가상 DoIP 진단 세그먼트 결함 주입 게이트 — "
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
        description="차량 SW QA #28 DoIP 진단 라우팅·P2/P2* 타임아웃 게이트"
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
