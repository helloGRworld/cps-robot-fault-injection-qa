"""차량 SW QA #11 게이트 — 크로스 도메인 결함 전파·복구의 수치 계약.

`cross_sim.run_experiment()` 결과(run.json)를 입력으로 모델·코덱 벡터
(CRC-16/CCITT-FALSE · CRC-8/SAE-J1850 · CAN 8바이트 프레임 · SOME/IP 32바이트
이벤트 · UDS 응답 7종 · DTC 13종), 파이프라인 경계(카운터 델타·타임아웃·상관
나이·범위·큐 오버플로·DTC 수명), 정상 흐름 3갈래, 시나리오 13종(12 탐지·복구 +
한계 1종)의 탐지·격리·복구·지연·대조 오탐, 정확한 골든 계약, 같은 시드 재현을
채점하고 `gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/cross_domain_e2e/gate_cross11.py \\
        --json reports/vehicle-sw-cross11/run.json \\
        --gate-json reports/vehicle-sw-cross11/gate.json \\
        --txt reports/vehicle-sw-cross11/gate-run.txt
    python3 experiments/vehicle_sw/cross_domain_e2e/gate_cross11.py \\
        --from-json reports/vehicle-sw-cross11/run.json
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

from experiments.vehicle_sw.cross_domain_e2e import cross_sim as M
from experiments.vehicle_sw.cross_domain_e2e import pipeline as P

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-cross11" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-cross11" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-cross11" / "gate-run.txt"

#: 벡터 골든 계약(고정 시드 20261235).
VECTOR_CONTRACT: dict[str, Any] = {
    "can_frame_hex": "3412701715EF2513",
    "someip_hex": "1234800100000018001100070101020000001234000003E81770000500002345",
    "someip_header_hex": "12348001000000180011000701010200",
    "someip_payload_hex": "00001234000003E81770000500002345",
    "dtc_keys": {
        "C10001": "can_signal_timeout",
        "C10002": "can_crc_error",
        "C10003": "e2e_protection_error",
        "C10004": "gw_queue_overflow",
        "C10005": "gw_mapping_out_of_range",
        "C10006": "can_latency_spike",
        "C10007": "stale_quality_latch",
        "C20001": "someip_event_timeout",
        "C20002": "someip_correlation_error",
        "C20003": "someip_signal_range_error",
        "C20004": "someip_quality_degraded",
        "C20005": "someip_drop_rate_high",
        "C20006": "someip_stale_quality",
    },
    "crc": {
        "crc16_ccitt_false_123456789": "29B1",
        "crc8_sae_j1850_123456789": "4B",
        "crc16_empty": "FFFF",
        "crc8_empty": "00",
        "data_id": "0042",
    },
    "can_frame": {
        "seq": 4660,
        "raw_speed": 6000,
        "counter": 5,
        "hex": "3412701715EF2513",
        "decoded_seq": 4660,
        "decoded_raw": 6000,
        "decoded_counter": 5,
        "decoded_can_crc_ok": True,
        "decoded_e2e_crc_ok": True,
        "corrupt_can_crc_ok": False,
        "corrupt_e2e_crc_ok": False,
    },
    "someip_event": {
        "hex": "1234800100000018001100070101020000001234000003E81770000500002345",
        "header_hex": "12348001000000180011000701010200",
        "payload_hex": "00001234000003E81770000500002345",
        "total_len": 32,
        "roundtrip_equal": True,
        "speed_kmh": 60.0,
    },
    "uds": {
        "read_active_hex": "5902FFC100012F",
        "read_confirmed_hex": "5902FFC1000208",
        "read_empty_hex": "5902FF",
        "clear_rejected_hex": "7F1422",
        "clear_ok_hex": "54",
        "request_read_hex": "1902FF",
        "request_clear_hex": "14FFFFFF",
    },
    "dtc": {
        "C10001": {
            "key": "can_signal_timeout",
            "source": "gateway",
            "label": "CAN 신호 타임아웃(E2E 35 ms)",
        },
        "C10002": {
            "key": "can_crc_error",
            "source": "gateway",
            "label": "CAN 프레임 CRC-16 오류 3연속",
        },
        "C10003": {
            "key": "e2e_protection_error",
            "source": "gateway",
            "label": "E2E 카운터/보호 실패 2연속",
        },
        "C10004": {
            "key": "gw_queue_overflow",
            "source": "gateway",
            "label": "게이트웨이 송신 큐 오버플로",
        },
        "C10005": {
            "key": "gw_mapping_out_of_range",
            "source": "gateway",
            "label": "매핑 차속 범위 이탈(0~250 km/h)",
        },
        "C10006": {
            "key": "can_latency_spike",
            "source": "gateway",
            "label": "CAN 도착 간격 예산 20 ms 초과",
        },
        "C10007": {
            "key": "stale_quality_latch",
            "source": "gateway",
            "label": "부분 복구 후 STALE 품질 플래그 고착",
        },
        "C20001": {
            "key": "someip_event_timeout",
            "source": "consumer",
            "label": "SOME/IP 이벤트 60 ms 무수신",
        },
        "C20002": {
            "key": "someip_correlation_error",
            "source": "consumer",
            "label": "SOME/IP 상관 시각 범위 이탈",
        },
        "C20003": {
            "key": "someip_signal_range_error",
            "source": "consumer",
            "label": "SOME/IP 차속 범위 이탈",
        },
        "C20004": {
            "key": "someip_quality_degraded",
            "source": "consumer",
            "label": "SOME/IP DEGRADED 품질 통지",
        },
        "C20005": {
            "key": "someip_drop_rate_high",
            "source": "consumer",
            "label": "SOME/IP 이벤트 유실률 10 % 초과",
        },
        "C20006": {
            "key": "someip_stale_quality",
            "source": "consumer",
            "label": "SOME/IP STALE 품질 통지",
        },
    },
    "wilson": {
        "zero_n600": [0.0, 0.6362],
        "zero_n200": [0.0, 1.8845],
        "full_n200": [98.1155, 100.0],
        "k180_n200": [85.0594, 93.433],
    },
    "replay_digest": "b1a37f15a45e40156eb0f3aea3a6bbbf3c4111d2401f21c5c64e93f3aebad84f",
    "replay_seed": 20261295824208,
    "sample_reasons": ["consumer:someip_stale_quality", "gateway:can_signal_timeout"],
}

#: 정상 흐름 3갈래 골든 계약.
NORMAL_CONTRACT: dict[str, Any] = {
    "trials": 600,
    "false_alarms": 0,
    "false_positive_rate_pct": 0.0,
    "wilson95_upper_pct": 0.6362,
    "frames_emitted": 71239,
    "events_delivered": 70800,
    "uds_reads": 7200,
    "max_gap_ms": 20,
    "max_latency_ms": 40,
    "min_gap_margin_ms": 0,
    "min_latency_margin_ms": 10,
    "max_queue_depth": 5,
    "max_age_ms": 40,
    "counter_wraps": 4200,
    "tolerated_drops": 800,
    "families": {
        "normal_steady_cruise": {
            "trials": 200,
            "false_alarms": 0,
            "frames_emitted_total": 24019,
            "events_delivered_total": 23993,
            "uds_reads_total": 2400,
            "max_gap_ms": 10,
            "max_latency_ms": 2,
            "min_gap_margin_ms": 10,
            "min_latency_margin_ms": 48,
            "counter_wraps_total": 1400,
            "tolerated_drops_total": 0,
        },
        "normal_speed_ramp_with_benign_jitter": {
            "trials": 200,
            "false_alarms": 0,
            "frames_emitted_total": 24004,
            "events_delivered_total": 23616,
            "uds_reads_total": 2400,
            "max_gap_ms": 12,
            "max_latency_ms": 40,
            "min_gap_margin_ms": 8,
            "min_latency_margin_ms": 10,
            "counter_wraps_total": 1400,
            "tolerated_drops_total": 0,
        },
        "normal_counter_wrap_and_single_drop": {
            "trials": 200,
            "false_alarms": 0,
            "frames_emitted_total": 23216,
            "events_delivered_total": 23191,
            "uds_reads_total": 2400,
            "max_gap_ms": 20,
            "max_latency_ms": 2,
            "min_gap_margin_ms": 0,
            "min_latency_margin_ms": 48,
            "counter_wraps_total": 1400,
            "tolerated_drops_total": 800,
        },
    },
}

#: 시나리오별 골든 계약(고정 시드 20261235 · 200회).
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "can_drop_propagates_to_dtc": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [],
        "first_detection_latency_ms": [26.0, 30.0, 35.0],
        "detection_latency_ms": [27.0, 32.0, 37.0],
        "propagation_latency_ms": [27.0, 32.0, 37.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_signal_timeout": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "can_crc_error_blocked_at_gw": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_stale_quality",
            "gateway:can_signal_timeout",
        ],
        "first_detection_latency_ms": [20.0, 25.0, 29.0],
        "detection_latency_ms": [20.0, 25.0, 29.0],
        "propagation_latency_ms": [21.0, 26.0, 31.0],
        "recovery_latency_ms": [21.0, 26.0, 31.0],
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_crc_error": 200,
            "gateway:can_signal_timeout": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "e2e_counter_stuck_to_someip_degrade": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [],
        "first_detection_latency_ms": [10.0, 14.0, 19.0],
        "detection_latency_ms": [11.0, 16.0, 21.0],
        "propagation_latency_ms": [11.0, 16.0, 21.0],
        "recovery_latency_ms": [21.0, 26.0, 31.0],
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_quality_degraded": 200,
            "gateway:e2e_protection_error": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "gw_queue_overflow_latency_spike": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_drop_rate_high",
            "consumer:someip_event_timeout",
        ],
        "first_detection_latency_ms": [78.0, 83.0, 88.0],
        "detection_latency_ms": [78.0, 83.0, 88.0],
        "propagation_latency_ms": [51.0, 56.0, 60.0],
        "recovery_latency_ms": [112.0, 117.0, 122.0],
        "max_latency_ms": {"median": 117.0, "min": 112.0, "max": 122.0},
        "overflow_events": {"median": 4.0, "min": 4.0, "max": 5.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_drop_rate_high": 200,
            "consumer:someip_event_timeout": 200,
            "gateway:gw_queue_overflow": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "gw_mapping_scale_bug": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [],
        "first_detection_latency_ms": [0.0, 4.0, 9.0],
        "detection_latency_ms": [1.0, 6.0, 11.0],
        "propagation_latency_ms": [1.0, 6.0, 11.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 30.0, "min": 30.0, "max": 30.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_signal_range_error": 200,
            "gateway:gw_mapping_out_of_range": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "someip_timeout_triggers_safe_state": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [],
        "first_detection_latency_ms": [51.0, 56.0, 60.0],
        "detection_latency_ms": [51.0, 56.0, 60.0],
        "propagation_latency_ms": [51.0, 56.0, 60.0],
        "recovery_latency_ms": [0.0, 5.0, 9.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {"consumer:someip_event_timeout": 200},
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "uds_read_dtc_during_active_fault": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_stale_quality",
            "gateway:can_signal_timeout",
        ],
        "first_detection_latency_ms": [100.0, 100.0, 100.0],
        "detection_latency_ms": [100.0, 100.0, 100.0],
        "propagation_latency_ms": [27.0, 32.0, 37.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_signal_timeout": 200,
            "uds:active_dtc_reported": 200,
        },
        "uds": {"400": "5902FFC100012F"},
        "max_bias_pct": 0.0,
    },
    "uds_clear_rejected_until_healed": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_stale_quality",
            "gateway:can_signal_timeout",
            "uds:clear_accepted_after_heal",
        ],
        "first_detection_latency_ms": [150.0, 150.0, 150.0],
        "detection_latency_ms": [150.0, 150.0, 150.0],
        "propagation_latency_ms": [27.0, 32.0, 37.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_signal_timeout": 200,
            "uds:clear_accepted_after_heal": 200,
            "uds:clear_rejected_while_active": 200,
        },
        "uds": {"450": "7F1422", "750": "54", "800": "5902FF"},
        "max_bias_pct": 0.0,
    },
    "compound_can_jitter_plus_someip_drop": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [],
        "first_detection_latency_ms": [28.0, 33.0, 37.0],
        "detection_latency_ms": [94.0, 117.0, 121.0],
        "propagation_latency_ms": [94.0, 117.0, 121.0],
        "recovery_latency_ms": [89.0, 94.0, 129.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_drop_rate_high": 200,
            "gateway:can_latency_spike": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "clock_skew_breaks_correlation_id": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": ["consumer:someip_event_timeout"],
        "first_detection_latency_ms": [1.0, 6.0, 11.0],
        "detection_latency_ms": [1.0, 6.0, 11.0],
        "propagation_latency_ms": [1.0, 6.0, 11.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 30.0, "min": 30.0, "max": 30.0},
        "reason_hist": {
            "consumer:someip_correlation_error": 200,
            "consumer:someip_event_timeout": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "partial_recovery_stale_flag": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_stale_quality",
            "gateway:can_signal_timeout",
        ],
        "first_detection_latency_ms": [100.0, 105.0, 109.0],
        "detection_latency_ms": [100.0, 105.0, 109.0],
        "propagation_latency_ms": [27.0, 32.0, 37.0],
        "recovery_latency_ms": [11.0, 16.0, 21.0],
        "max_latency_ms": {"median": 1.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_signal_timeout": 200,
            "gateway:stale_quality_after_partial_recovery": 200,
        },
        "uds": {},
        "max_bias_pct": 0.0,
    },
    "reboot_clears_transient_keeps_confirmed_dtc": {
        "detected": 200,
        "detection_rate_pct": 100.0,
        "wilson_lower": 98.1155,
        "wilson_upper": 100.0,
        "extra_reasons": [
            "consumer:someip_stale_quality",
            "gateway:can_crc_error",
            "gateway:can_signal_timeout",
        ],
        "first_detection_latency_ms": [110.0, 110.0, 110.0],
        "detection_latency_ms": [450.0, 450.0, 450.0],
        "propagation_latency_ms": [21.0, 26.0, 31.0],
        "recovery_latency_ms": [21.0, 26.0, 31.0],
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {
            "consumer:someip_stale_quality": 200,
            "gateway:can_crc_error": 200,
            "gateway:can_signal_timeout": 200,
            "uds:clear_accepted_after_heal": 200,
            "uds:reboot_cleared_transient": 200,
            "uds:reboot_kept_confirmed": 200,
        },
        "uds": {"410": "5902FF", "710": "5902FFC1000208", "750": "54", "800": "5902FF"},
        "max_bias_pct": 0.0,
    },
    "mapping_bias_within_tolerance_unseen": {
        "detected": 0,
        "detection_rate_pct": 0.0,
        "wilson_lower": 0.0,
        "wilson_upper": 1.8845,
        "extra_reasons": [],
        "first_detection_latency_ms": None,
        "detection_latency_ms": None,
        "propagation_latency_ms": None,
        "recovery_latency_ms": None,
        "max_latency_ms": {"median": 2.0, "min": 1.0, "max": 2.0},
        "overflow_events": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_range": {"median": 0.0, "min": 0.0, "max": 0.0},
        "rejected_corr": {"median": 0.0, "min": 0.0, "max": 0.0},
        "reason_hist": {},
        "uds": {},
        "max_bias_pct": 1.0,
    },
}

#: 합계 골든 계약.
TOTALS_CONTRACT: dict[str, Any] = {
    "target_scenarios": 12,
    "limitation_scenarios": 1,
    "limitation_keys": ["mapping_bias_within_tolerance_unseen"],
    "fault_trials": 200,
    "target_trials": 2400,
    "detected": 2400,
    "detection_rate_pct": 100.0,
    "isolated": 2400,
    "recovered": 2400,
    "limitation_trials": 200,
    "limitation_detected": 0,
    "control_trials": 2600,
    "control_false_alarms": 0,
    "normal_trials": 600,
    "normal_false_alarms": 0,
    "normal_frames": 71239,
    "normal_events": 70800,
    "normal_uds_reads": 7200,
    "first_detection_median_of_medians": 44.5,
    "first_detection_min": 0.0,
    "first_detection_max": 150.0,
    "propagation_median_of_medians": 32.0,
    "recovery_median_of_medians": 16.0,
    "unsafe_value_applied": 0,
}

#: 임계 설정 골든 계약.
THRESHOLD_CONTRACT: dict[str, Any] = {
    "can_period_ms": 10,
    "can_latency_budget_ms": 20,
    "e2e_timeout_ms": 35,
    "e2e_max_delta_counter": 2,
    "e2e_error_threshold": 2,
    "can_crc_error_threshold": 3,
    "heal_valid_frames": 2,
    "someip_latency_budget_ms": 50,
    "someip_timeout_ms": 60,
    "someip_age_max_ms": 250,
    "someip_heartbeat_period_ms": 10,
    "someip_drop_window_ms": 100,
    "someip_drop_ratio_pct": 10.0,
    "someip_drop_min_advances": 2,
    "gw_queue_capacity": 8,
    "gw_tx_delay_ms": 1,
    "dtc_confirm_hold_ms": 50,
    "dtc_pending_aging_ms": 500,
    "stale_flag_watchdog_ms": 100,
    "stale_latch_valid_frames": 5,
    "speed_raw_lsb_kmh": 0.01,
    "speed_min_kmh": 0.0,
    "speed_max_kmh": 250.0,
    "mapping_scale_bug": 0.1,
    "mapping_bias_unseen": 0.0101,
    "clock_skew_ms": 150,
    "queue_stall_ms": 120,
    "slow_can_period_ms": 28,
}

#: 시나리오별 기대 DTC(게이트웨이/컨슈머) — 코드 → 이유 키.
EXPECTED_DTC_BY_SCENARIO: dict[str, dict[str, list[str]]] = {
    "can_drop_propagates_to_dtc": {"gateway": ["C10001"], "consumer": ["C20006"]},
    "can_crc_error_blocked_at_gw": {
        "gateway": ["C10001", "C10002"],
        "consumer": ["C20006"],
    },
    "e2e_counter_stuck_to_someip_degrade": {
        "gateway": ["C10003"],
        "consumer": ["C20004"],
    },
    "gw_queue_overflow_latency_spike": {
        "gateway": ["C10004"],
        "consumer": ["C20001", "C20005"],
    },
    "gw_mapping_scale_bug": {"gateway": ["C10005"], "consumer": ["C20003"]},
    "someip_timeout_triggers_safe_state": {"gateway": [], "consumer": ["C20001"]},
    "uds_read_dtc_during_active_fault": {"gateway": ["C10001"], "consumer": ["C20006"]},
    "uds_clear_rejected_until_healed": {"gateway": ["C10001"], "consumer": ["C20006"]},
    "compound_can_jitter_plus_someip_drop": {
        "gateway": ["C10006"],
        "consumer": ["C20005"],
    },
    "clock_skew_breaks_correlation_id": {
        "gateway": [],
        "consumer": ["C20001", "C20002"],
    },
    "partial_recovery_stale_flag": {
        "gateway": ["C10001", "C10007"],
        "consumer": ["C20006"],
    },
    "reboot_clears_transient_keeps_confirmed_dtc": {
        "gateway": ["C10001", "C10002"],
        "consumer": ["C20006"],
    },
    "mapping_bias_within_tolerance_unseen": {"gateway": [], "consumer": []},
}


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


def _raises(fn: Any, *args: Any) -> bool:
    try:
        fn(*args)
    except ValueError:
        return True
    return False


def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]

    # ── CRC · 프레임 · SOME/IP · UDS 벡터 ──
    _add(
        checks,
        "model",
        "crc16_vector",
        "CRC-16/CCITT-FALSE('123456789') = 0x29B1",
        "29B1",
        vec["crc"]["crc16_ccitt_false_123456789"],
    )
    _add(
        checks,
        "model",
        "crc8_vector",
        "CRC-8/SAE-J1850('123456789') = 0x4B",
        "4B",
        vec["crc"]["crc8_sae_j1850_123456789"],
    )
    _add(
        checks,
        "model",
        "crc16_empty",
        "CRC-16 빈 입력 = 0xFFFF",
        "FFFF",
        vec["crc"]["crc16_empty"],
    )
    _add(
        checks,
        "model",
        "crc8_empty",
        "CRC-8 빈 입력 = 0x00",
        "00",
        vec["crc"]["crc8_empty"],
    )
    _add(
        checks,
        "model",
        "e2e_data_id",
        "E2E DataID = 0x0042",
        "0042",
        vec["crc"]["data_id"],
    )

    cf = vec["can_frame"]
    _add(
        checks,
        "model",
        "can_frame_hex",
        "CAN 프레임(seq 0x1234·raw 6000·counter 5) 고정 hex",
        VECTOR_CONTRACT.get("can_frame_hex"),
        cf["hex"],
    )
    _add(
        checks,
        "model",
        "can_frame_decode_seq",
        "CAN 프레임 디코드 seq",
        0x1234,
        cf["decoded_seq"],
    )
    _add(
        checks,
        "model",
        "can_frame_decode_raw",
        "CAN 프레임 디코드 raw",
        6000,
        cf["decoded_raw"],
    )
    _add(
        checks,
        "model",
        "can_frame_decode_counter",
        "CAN 프레임 디코드 E2E 카운터",
        5,
        cf["decoded_counter"],
    )
    _add(
        checks,
        "model",
        "can_frame_crc_ok",
        "정상 CAN 프레임 CRC-16 통과",
        True,
        cf["decoded_can_crc_ok"],
    )
    _add(
        checks,
        "model",
        "can_frame_e2e_ok",
        "정상 CAN 프레임 E2E CRC-8 통과",
        True,
        cf["decoded_e2e_crc_ok"],
    )
    _add(
        checks,
        "model",
        "can_frame_corrupt_crc",
        "CRC-16 1비트 반전 → CAN CRC 실패",
        False,
        cf["corrupt_can_crc_ok"],
    )
    _add(
        checks,
        "model",
        "can_frame_corrupt_e2e",
        "E2E CRC-8 1비트 반전 → E2E CRC 실패",
        False,
        cf["corrupt_e2e_crc_ok"],
    )
    _add(
        checks,
        "model",
        "can_frame_len8",
        "CAN 프레임 길이 8바이트",
        8,
        len(bytes.fromhex(cf["hex"])),
    )

    se = vec["someip_event"]
    _add(
        checks,
        "model",
        "someip_hex",
        "SOME/IP 이벤트 32바이트 고정 hex",
        VECTOR_CONTRACT.get("someip_hex"),
        se["hex"],
    )
    _add(
        checks,
        "model",
        "someip_header_hex",
        "SOME/IP 헤더 16바이트 hex",
        VECTOR_CONTRACT.get("someip_header_hex"),
        se["header_hex"],
    )
    _add(
        checks,
        "model",
        "someip_payload_hex",
        "SOME/IP 페이로드 16바이트 hex",
        VECTOR_CONTRACT.get("someip_payload_hex"),
        se["payload_hex"],
    )
    _add(
        checks,
        "model",
        "someip_len",
        "SOME/IP 이벤트 총길이 32바이트",
        32,
        se["total_len"],
    )
    _add(
        checks,
        "model",
        "someip_roundtrip",
        "SOME/IP 인코드→디코드 왕복 동일",
        True,
        se["roundtrip_equal"],
    )
    _add(
        checks,
        "model",
        "someip_speed",
        "SOME/IP 이벤트 차속 60.0 km/h",
        60.0,
        se["speed_kmh"],
    )

    ud = vec["uds"]
    _add(
        checks,
        "model",
        "uds_read_active_hex",
        "활성 DTC 19 02 응답 = 5902FFC100012F",
        "5902FFC100012F",
        ud["read_active_hex"],
    )
    _add(
        checks,
        "model",
        "uds_read_confirmed_hex",
        "확정 DTC 19 02 응답 = 5902FFC1000208",
        "5902FFC1000208",
        ud["read_confirmed_hex"],
    )
    _add(
        checks,
        "model",
        "uds_read_empty_hex",
        "DTC 없는 19 02 응답 = 5902FF",
        "5902FF",
        ud["read_empty_hex"],
    )
    _add(
        checks,
        "model",
        "uds_clear_rejected_hex",
        "활성 중 14 부정 응답 = 7F1422",
        "7F1422",
        ud["clear_rejected_hex"],
    )
    _add(
        checks,
        "model",
        "uds_clear_ok_hex",
        "14 양성 응답 = 54",
        "54",
        ud["clear_ok_hex"],
    )
    _add(
        checks,
        "model",
        "uds_read_request_hex",
        "19 02 요청 = 1902FF",
        "1902FF",
        ud["request_read_hex"],
    )
    _add(
        checks,
        "model",
        "uds_clear_request_hex",
        "14 요청 = 14FFFFFF",
        "14FFFFFF",
        ud["request_clear_hex"],
    )

    # ── DTC 정의 ──
    dtc = vec["dtc"]
    _add(checks, "model", "dtc_count", "DTC 정의 13종", 13, len(dtc))
    gw_codes = sorted(c for c, d in dtc.items() if d["source"] == "gateway")
    co_codes = sorted(c for c, d in dtc.items() if d["source"] == "consumer")
    _add(
        checks,
        "model",
        "dtc_gateway_codes",
        "게이트웨이 DTC 7종",
        ["C10001", "C10002", "C10003", "C10004", "C10005", "C10006", "C10007"],
        gw_codes,
    )
    _add(
        checks,
        "model",
        "dtc_consumer_codes",
        "컨슈머 DTC 6종",
        ["C20001", "C20002", "C20003", "C20004", "C20005", "C20006"],
        co_codes,
    )
    _add(
        checks,
        "model",
        "dtc_key_map",
        "DTC 코드↔키 매핑 13종",
        VECTOR_CONTRACT.get("dtc_keys"),
        {c: d["key"] for c, d in dtc.items()},
    )

    # ── Wilson ──
    w = vec["wilson"]
    _add(
        checks,
        "model",
        "wilson_zero_n600",
        "Wilson 0/600 = 0.0~0.6362 %",
        [0.0, 0.6362],
        w["zero_n600"],
    )
    _add(
        checks,
        "model",
        "wilson_zero_n200",
        "Wilson 0/200 상한 1.8845 %",
        [0.0, 1.8845],
        w["zero_n200"],
    )
    _add(
        checks,
        "model",
        "wilson_full_n200",
        "Wilson 200/200 하한 98.1155 %",
        [98.1155, 100.0],
        w["full_n200"],
    )
    _add(
        checks,
        "model",
        "wilson_k180_n200",
        "Wilson 180/200 = 85.0594~93.433 %",
        [85.0594, 93.433],
        w["k180_n200"],
    )

    # ── 파이프라인 경계(직접 호출) ──
    f_can = P.decode_speed_frame(P.encode_speed_frame(4660, 6000, 5))
    f_bad_can = P.decode_speed_frame(
        P.encode_speed_frame(4660, 6000, 5, corrupt_can_crc=True)
    )
    f_bad_e2e = P.decode_speed_frame(
        P.encode_speed_frame(4660, 6000, 5, corrupt_e2e_crc=True)
    )
    _add(
        checks,
        "model",
        "edge_corrupt_can_crc_only",
        "CAN CRC만 반전 → E2E CRC는 아직 통과",
        [False, True],
        [f_bad_can.can_crc_ok, f_bad_can.e2e_crc_ok],
    )
    _add(
        checks,
        "model",
        "edge_corrupt_e2e_only",
        "E2E CRC만 반전 → CAN CRC는 통과",
        [True, False],
        [f_bad_e2e.can_crc_ok, f_bad_e2e.e2e_crc_ok],
    )
    _add(
        checks,
        "model",
        "edge_clean_frame",
        "정상 프레임은 두 CRC 모두 통과",
        [True, True],
        [f_can.can_crc_ok, f_can.e2e_crc_ok],
    )
    _add(
        checks,
        "model",
        "edge_frame_speed",
        "raw 6000 → 60.0 km/h",
        60.0,
        f_can.speed_kmh,
    )
    _add(
        checks,
        "model",
        "edge_frame_short_raises",
        "7바이트 CAN 프레임은 ValueError",
        True,
        _raises(P.decode_speed_frame, b"\x00" * 7),
    )

    ev = P.SomeIpEvent(
        client_id=0x0011,
        session_id=7,
        can_seq=0x1234,
        gateway_rx_time_ms=1000,
        speed_x100=6000,
        quality=int(P.Quality.NORMAL),
        e2e_counter=5,
        flags=0,
        correlation_id=P.make_correlation_id(0x1234, 5),
    )
    _add(
        checks,
        "model",
        "edge_corr_ok",
        "correlation_id = (seq & 0xFFF)<<4 | counter",
        True,
        P.correlation_id_ok(ev),
    )
    ev_wrong = P.SomeIpEvent(
        client_id=0x0011,
        session_id=7,
        can_seq=0x1234,
        gateway_rx_time_ms=1000,
        speed_x100=6000,
        quality=int(P.Quality.NORMAL),
        e2e_counter=6,
        flags=0,
        correlation_id=P.make_correlation_id(0x1234, 5),
    )
    _add(
        checks,
        "model",
        "edge_corr_bad",
        "카운터가 어긋난 correlation_id 는 거부",
        False,
        P.correlation_id_ok(ev_wrong),
    )
    _add(
        checks,
        "model",
        "edge_someip_bad_len",
        "31바이트 SOME/IP 는 ValueError",
        True,
        _raises(P.decode_someip_event, b"\x00" * 31),
    )
    _add(
        checks,
        "model",
        "edge_someip_bad_id",
        "message id 가 다르면 ValueError",
        True,
        _raises(
            P.decode_someip_event,
            (0x99998001).to_bytes(4, "big")
            + bytes.fromhex("000000180011000701010200")
            + bytes.fromhex("00001234000003E81770000500002345"),
        ),
    )

    _add(
        checks,
        "model",
        "edge_uds_parse_active",
        "parse_uds_read_response(활성 응답)",
        [(0xC10001, 0x2F)],
        P.parse_uds_read_response(bytes.fromhex("5902FFC100012F")),
    )
    _add(
        checks,
        "model",
        "edge_uds_parse_empty",
        "parse_uds_read_response(빈 응답)",
        [],
        P.parse_uds_read_response(bytes.fromhex("5902FF")),
    )
    _add(
        checks,
        "model",
        "edge_uds_parse_negative",
        "parse_uds_negative(7F1422) = (0x14, 0x22)",
        (0x14, 0x22),
        P.parse_uds_negative(bytes.fromhex("7F1422")),
    )
    _add(
        checks,
        "model",
        "edge_uds_parse_positive_none",
        "양성 응답은 parse_uds_negative = None",
        None,
        P.parse_uds_negative(bytes.fromhex("54")),
    )
    _add(
        checks,
        "model",
        "edge_uds_bad_read_raises",
        "59 01 응답은 ValueError",
        True,
        _raises(P.parse_uds_read_response, bytes.fromhex("5901FF")),
    )
    _add(
        checks,
        "model",
        "edge_status_label_2f",
        "상태 0x2F 플래그 라벨",
        "testFailed|thisCycle|pending|confirmed|failedSinceClear",
        P.dtc_status_label(0x2F),
    )
    _add(
        checks,
        "model",
        "edge_status_label_08",
        "상태 0x08 플래그 라벨 = confirmed",
        "confirmed",
        P.dtc_status_label(0x08),
    )

    # DTC 저장소 수명
    store = P.DtcStore("gateway")
    store.raise_fault(0xC10001, 100)
    _add(
        checks,
        "model",
        "edge_dtc_raised",
        "고장 활성화 직후 상태 = 0x27(testFailed|thisCycle|pending|failedSinceClear)",
        0x27,
        store.entries[0xC10001].status,
    )
    store.tick(149)
    _add(
        checks,
        "model",
        "edge_dtc_not_confirmed_49ms",
        "49 ms 에서는 아직 미확정(0x27)",
        0x27,
        store.entries[0xC10001].status,
    )
    store.tick(150)
    _add(
        checks,
        "model",
        "edge_dtc_confirmed_50ms",
        "50 ms 유지에서 확정(0x2F)",
        0x2F,
        store.entries[0xC10001].status,
    )
    store.heal_fault(0xC10001, 200)
    _add(
        checks,
        "model",
        "edge_dtc_healed_confirmed",
        "확정 DTC 치유 뒤 상태 = 0x28(confirmed|failedSinceClear)",
        0x28,
        store.entries[0xC10001].status,
    )
    _add(
        checks,
        "model",
        "edge_dtc_clear_after_heal",
        "치유된 확정 DTC 는 14 삭제 수용",
        True,
        store.clear_all(300),
    )
    _add(
        checks,
        "model",
        "edge_dtc_cleared_empty",
        "삭제 뒤 목록 빈 상태",
        [],
        store.read(0xFF),
    )

    store2 = P.DtcStore("gateway")
    store2.raise_fault(0xC10002, 100)
    store2.tick(120)
    store2.heal_fault(0xC10002, 120)
    _add(
        checks,
        "model",
        "edge_dtc_pending_status",
        "30 ms 만 고장 → 미확정 pending(0x24)",
        0x24,
        store2.entries[0xC10002].status,
    )
    kept = store2.reboot(400)
    _add(
        checks,
        "model",
        "edge_reboot_drops_transient",
        "재부팅이 미확정 DTC 삭제",
        [],
        kept,
    )
    store3 = P.DtcStore("gateway")
    store3.raise_fault(0xC10002, 100)
    store3.tick(150)
    store3.heal_fault(0xC10002, 200)
    kept3 = store3.reboot(400)
    _add(
        checks,
        "model",
        "edge_reboot_keeps_confirmed",
        "재부팅이 확정 DTC 유지",
        [0xC10002],
        kept3,
    )
    _add(
        checks,
        "model",
        "edge_reboot_confirmed_status",
        "재부팅 뒤 확정 DTC 상태 = 0x08",
        0x08,
        store3.entries[0xC10002].status,
    )

    store4 = P.DtcStore("gateway")
    store4.raise_fault(0xC10001, 100)
    _add(
        checks,
        "model",
        "edge_clear_rejected_active",
        "활성 고장 중 14 삭제 거부",
        False,
        store4.clear_all(120),
    )
    _add(
        checks,
        "model",
        "edge_clear_rejected_keeps",
        "거부돼도 DTC 유지",
        [(0xC10001, 0x27)],
        store4.read(0xFF),
    )

    # 게이트웨이 경계 — 타임아웃 35/36 ms · 카운터 델타 2/3 · 랩 15→0 · CRC 3연속
    gw = P.GatewayEcu(tx_delay_ms=1)
    gw.receive_can(0, P.encode_speed_frame(0, 6000, 0))
    gw.step(35)
    _add(
        checks,
        "model",
        "edge_timeout_35ms_not_yet",
        "마지막 프레임 35 ms 뒤에는 아직 타임아웃 아님",
        "can_signal_timeout" in gw.active,
        False,
    )
    gw.step(36)
    _add(
        checks,
        "model",
        "edge_timeout_36ms",
        "36 ms 에서 CAN 타임아웃 활성",
        True,
        "can_signal_timeout" in gw.active,
    )
    _add(
        checks,
        "model",
        "edge_timeout_dtc",
        "타임아웃 DTC = 0xC10001",
        0xC10001,
        gw.dtc.read(0xFF)[0][0],
    )

    gw2 = P.GatewayEcu(tx_delay_ms=1)
    gw2.receive_can(0, P.encode_speed_frame(0, 6000, 0))
    gw2.receive_can(10, P.encode_speed_frame(1, 6000, 2))
    _add(
        checks,
        "model",
        "edge_counter_delta2_ok",
        "카운터 델타 2(프레임 1장 유실)는 수용",
        "e2e_protection_error" in gw2.active,
        False,
    )
    gw2.receive_can(20, P.encode_speed_frame(2, 6000, 2))
    gw2.receive_can(30, P.encode_speed_frame(3, 6000, 2))
    _add(
        checks,
        "model",
        "edge_counter_stuck_2",
        "카운터 고착(델타 0) 2연속 → E2E DTC",
        True,
        "e2e_protection_error" in gw2.active,
    )
    _add(
        checks,
        "model",
        "edge_counter_stuck_dtc",
        "E2E DTC = 0xC10003",
        0xC10003,
        gw2.dtc.read(0xFF)[0][0],
    )

    gw3 = P.GatewayEcu(tx_delay_ms=1)
    gw3.receive_can(0, P.encode_speed_frame(0, 6000, 14))
    gw3.receive_can(10, P.encode_speed_frame(1, 6000, 15))
    gw3.receive_can(20, P.encode_speed_frame(2, 6000, 0))
    _add(
        checks,
        "model",
        "edge_counter_wrap_ok",
        "카운터 랩 14→15→0 은 정상(활성 고장 없음)",
        [],
        sorted(gw3.active),
    )
    gw3.receive_can(30, P.encode_speed_frame(3, 6000, 4))
    _add(
        checks,
        "model",
        "edge_counter_jump4_fail",
        "카운터 델타 4(>2)는 E2E 실패 1회 — 아직 2연속 전",
        "e2e_protection_error" in gw3.active,
        False,
    )
    gw3.receive_can(40, P.encode_speed_frame(4, 6000, 1))
    _add(
        checks,
        "model",
        "edge_counter_recover_after_1_valid",
        "실패 뒤 정상 델타 1프레임이면 다시 수용",
        "e2e_protection_error" in gw3.active,
        False,
    )
    gw3.receive_can(50, P.encode_speed_frame(5, 6000, 1))
    gw3.receive_can(60, P.encode_speed_frame(6, 6000, 1))
    _add(
        checks,
        "model",
        "edge_counter_stuck_2_raises",
        "고착 2연속(델타 0) → e2e_protection_error 활성",
        True,
        "e2e_protection_error" in gw3.active,
    )

    gw4 = P.GatewayEcu(tx_delay_ms=1)
    for i in range(3):
        gw4.receive_can(i * 10, P.encode_speed_frame(i, 6000, i, corrupt_can_crc=True))
    _add(
        checks,
        "model",
        "edge_crc_3_raises",
        "CAN CRC 오류 3연속 → can_crc_error",
        True,
        "can_crc_error" in gw4.active,
    )
    _add(
        checks,
        "model",
        "edge_crc_dtc",
        "CAN CRC DTC = 0xC10002",
        0xC10002,
        gw4.dtc.read(0xFF)[0][0],
    )
    _add(
        checks,
        "model",
        "edge_crc_not_forwarded",
        "CRC 오류 프레임은 발행 0건",
        0,
        gw4.valid_frames,
    )
    _add(
        checks,
        "model",
        "edge_crc_forwarded_dirty",
        "오염 프레임 전달 0건",
        0,
        gw4.forwarded_from_corrupt,
    )

    gw5 = P.GatewayEcu(tx_delay_ms=1, queue_capacity=8)
    gw5.tx_stall = True
    for i in range(8):
        gw5.receive_can(i * 10, P.encode_speed_frame(i, 6000, i))
    _add(
        checks,
        "model",
        "edge_queue_8_full",
        "큐 8칸 포화 — 오버플로는 아직 없음",
        "gw_queue_overflow" in gw5.active,
        False,
    )
    gw5.receive_can(80, P.encode_speed_frame(8, 6000, 8))
    _add(
        checks,
        "model",
        "edge_queue_9th_overflow",
        "9번째 프레임에서 큐 오버플로",
        True,
        "gw_queue_overflow" in gw5.active,
    )
    _add(
        checks,
        "model",
        "edge_queue_overflow_count",
        "오버플로 1장",
        1,
        gw5.overflow_events,
    )

    gw6 = P.GatewayEcu(tx_delay_ms=1, mapping_scale=0.1)
    gw6.receive_can(0, P.encode_speed_frame(0, 6000, 0))
    _add(
        checks,
        "model",
        "edge_mapping_range_raise",
        "매핑 배율 ×10 → 600 km/h → 범위 DTC",
        "gw_mapping_out_of_range" in gw6.active,
        True,
    )
    ev6 = list(gw6.queue)[0].event
    _add(
        checks,
        "model",
        "edge_mapping_clamped_safe",
        "범위 밖 값은 SAFE·0 km/h 로 클램프해 발행",
        [int(P.Quality.SAFE), 0],
        [int(ev6.quality), ev6.speed_x100],
    )

    # 컨슈머 경계 — 상관 나이 · 범위 · STALE · 타임아웃
    con = P.ConsumerEcu()
    ev_neg = P.SomeIpEvent(
        client_id=0x0011,
        session_id=1,
        can_seq=1,
        gateway_rx_time_ms=1150,
        speed_x100=6000,
        quality=int(P.Quality.NORMAL),
        e2e_counter=1,
        flags=0,
        correlation_id=P.make_correlation_id(1, 1),
    )
    con.receive(1000, ev_neg, 1000)
    _add(
        checks,
        "model",
        "edge_consumer_age_negative",
        "게이트웨이 시계 +150 ms → 상관 나이 음수 → 오류",
        "someip_correlation_error" in con.active,
        True,
    )
    con2 = P.ConsumerEcu()
    con2.receive(1001, ev, 1000)
    _add(
        checks,
        "model",
        "edge_consumer_age_normal",
        "나이 1 ms 정상 이벤트 수용",
        "NOMINAL",
        con2.state,
    )
    con3 = P.ConsumerEcu()
    ev_far = P.SomeIpEvent(
        client_id=0x0011,
        session_id=1,
        can_seq=1,
        gateway_rx_time_ms=1000,
        speed_x100=6000,
        quality=int(P.Quality.NORMAL),
        e2e_counter=1,
        flags=0,
        correlation_id=P.make_correlation_id(1, 1),
    )
    con3.receive(1300, ev_far, 1300)
    _add(
        checks,
        "model",
        "edge_consumer_age_too_old",
        "상관 나이 300 ms (>250) → 오류",
        "someip_correlation_error" in con3.active,
        True,
    )
    con4 = P.ConsumerEcu()
    ev_range = P.SomeIpEvent(
        client_id=0x0011,
        session_id=1,
        can_seq=1,
        gateway_rx_time_ms=1000,
        speed_x100=25001,
        quality=int(P.Quality.NORMAL),
        e2e_counter=1,
        flags=0,
        correlation_id=P.make_correlation_id(1, 1),
    )
    con4.receive(1001, ev_range, 1000)
    _add(
        checks,
        "model",
        "edge_consumer_range_25001",
        "차속 250.01 km/h → 범위 오류 + SAFE",
        [True, "SAFE"],
        ["someip_signal_range_error" in con4.active, con4.state],
    )
    _add(
        checks,
        "model",
        "edge_consumer_range_not_applied",
        "범위 밖 값은 제어에 적용 0회",
        0,
        con4.unsafe_value_applied,
    )
    con5 = P.ConsumerEcu()
    con5.receive(1001, ev, 1000)
    con5.step(1050)
    _add(
        checks,
        "model",
        "edge_consumer_timeout_49ms",
        "마지막 이벤트 49 ms 뒤에는 타임아웃 아님",
        "someip_event_timeout" in con5.active,
        False,
    )
    con5.step(1062)
    _add(
        checks,
        "model",
        "edge_consumer_timeout_61ms",
        "61 ms 무수신 → 타임아웃 + SAFE",
        [True, "SAFE"],
        ["someip_event_timeout" in con5.active, con5.state],
    )
    con6 = P.ConsumerEcu()
    ev_stale = P.SomeIpEvent(
        client_id=0x0011,
        session_id=1,
        can_seq=1,
        gateway_rx_time_ms=1000,
        speed_x100=6000,
        quality=int(P.Quality.STALE),
        e2e_counter=1,
        flags=0,
        correlation_id=P.make_correlation_id(1, 1),
    )
    con6.receive(1001, ev_stale, 1000)
    _add(
        checks,
        "model",
        "edge_consumer_stale",
        "STALE 통지 → SAFE + 0xC20006",
        [True, "SAFE"],
        ["someip_stale_quality" in con6.active, con6.state],
    )

    # ── 임계 설정 계약 ──
    thr = run["config"]["thresholds"]
    for key, expected in THRESHOLD_CONTRACT.items():
        _add(
            checks,
            "model",
            f"thr_{key}",
            f"임계 {key} = {expected}",
            expected,
            thr.get(key),
        )


def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    n = run["normal"]
    exp = NORMAL_CONTRACT
    for key in (
        "trials",
        "false_alarms",
        "false_positive_rate_pct",
        "wilson95_upper_pct",
        "frames_emitted",
        "events_delivered",
        "uds_reads",
        "max_gap_ms",
        "max_latency_ms",
        "min_gap_margin_ms",
        "min_latency_margin_ms",
        "max_queue_depth",
        "max_age_ms",
        "counter_wraps",
        "tolerated_drops",
    ):
        _add(checks, "normal", f"normal_{key}", f"정상 합계 {key}", exp[key], n[key])
    _add(
        checks,
        "normal",
        "normal_reasons_empty",
        "정상 흐름에서 울린 감독 이유 0건",
        [],
        n["reasons"],
    )
    _add(
        checks,
        "normal",
        "normal_families",
        "정상 흐름 3갈래",
        list(P.NORMAL_FAMILIES),
        list(n["families"]),
    )
    for fam, fexp in exp["families"].items():
        f = n["families"][fam]
        _add(
            checks,
            "normal",
            f"normal_{fam}_trials",
            f"{fam} 시행",
            fexp["trials"],
            f["trials"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_false",
            f"{fam} 오탐 0",
            0,
            f["false_alarms"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_frames",
            f"{fam} 프레임 합",
            fexp["frames_emitted_total"],
            f["frames_emitted_total"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_events",
            f"{fam} 이벤트 합",
            fexp["events_delivered_total"],
            f["events_delivered_total"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_uds",
            f"{fam} UDS 읽기 합",
            fexp["uds_reads_total"],
            f["uds_reads_total"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_uds_ok",
            f"{fam} UDS 빈 응답 200/200",
            200,
            f["uds_all_ok"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_gap",
            f"{fam} 최대 CAN 간격",
            fexp["max_gap_ms"],
            f["max_gap_ms"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_lat",
            f"{fam} 최대 SOME/IP 지연",
            fexp["max_latency_ms"],
            f["max_latency_ms"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_gap_margin",
            f"{fam} 간격 예산 여유",
            fexp["min_gap_margin_ms"],
            f["min_gap_margin_ms"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_lat_margin",
            f"{fam} 지연 예산 여유",
            fexp["min_latency_margin_ms"],
            f["min_latency_margin_ms"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_wrap",
            f"{fam} 카운터 랩 합",
            fexp["counter_wraps_total"],
            f["counter_wraps_total"],
        )
        _add(
            checks,
            "normal",
            f"normal_{fam}_drops",
            f"{fam} 허용 단일 드롭 합",
            fexp["tolerated_drops_total"],
            f["tolerated_drops_total"],
        )


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scen = run["scenarios"]
    for key in run["scenario_order"]:
        s = scen[key]
        exp = SCENARIO_CONTRACT[key]
        target = bool(s["detect_expected"])
        expected_detected = exp["detected"]
        _add(
            checks,
            "scenario",
            f"sc_{key}_trials",
            f"{key} 시행 200회",
            200,
            s["trials"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_detected",
            f"{key} 탐지 횟수",
            expected_detected,
            s["detected"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_isolated",
            f"{key} 격리 200/200",
            200,
            s["isolated"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_recovered",
            f"{key} 복구 200/200",
            200,
            s["recovered"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_control",
            f"{key} 같은 시드 정상 대조 오탐 0/200",
            0,
            s["control_false_alarms"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_control_trials",
            f"{key} 대조 시행 200",
            200,
            s["control_trials"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_final_state",
            f"{key} 최종 상태 NOMINAL",
            ["NOMINAL"],
            s["final_states"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_unsafe",
            f"{key} 범위 밖 값 제어 적용 0회",
            0,
            s["unsafe_value_applied"],
        )
        for reason in s["expected_reasons"]:
            _add(
                checks,
                "scenario",
                f"sc_{key}_reason_{reason}",
                f"{key} 기대 이유 {reason} 200/200",
                expected_detected,
                s["reason_hist"].get(reason, 0),
            )
        _add(
            checks,
            "scenario",
            f"sc_{key}_extra",
            f"{key} 부가 감독 이유 집합",
            exp["extra_reasons"],
            s["extra_reasons"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_uds_ok",
            f"{key} UDS 응답 계약 200/200",
            200,
            s["uds_checks_ok"],
        )
        _add(
            checks,
            "scenario",
            f"sc_{key}_uds",
            f"{key} UDS 응답 벡터",
            exp["uds"],
            s["uds_responses"],
        )

        if target:
            _add(
                checks,
                "scenario",
                f"sc_{key}_wilson",
                f"{key} Wilson 95 % 구간",
                [exp["wilson_lower"], exp["wilson_upper"]],
                [s["wilson95_lower_pct"], s["wilson95_upper_pct"]],
            )
            for fld in ("first_detection_latency_ms", "detection_latency_ms"):
                st = s[fld]
                est = exp[fld]
                _add(
                    checks,
                    "scenario",
                    f"sc_{key}_{fld}",
                    f"{key} {fld}",
                    est,
                    None if st is None else [st["min"], st["median"], st["max"]],
                )
            if exp["propagation_latency_ms"] is not None:
                st = s["propagation_latency_ms"]
                _add(
                    checks,
                    "scenario",
                    f"sc_{key}_prop",
                    f"{key} 전파 지연(컨슈머 첫 DTC)",
                    exp["propagation_latency_ms"],
                    None if st is None else [st["min"], st["median"], st["max"]],
                )
            if exp["recovery_latency_ms"] is not None:
                st = s["recovery_latency_ms"]
                _add(
                    checks,
                    "scenario",
                    f"sc_{key}_recov",
                    f"{key} 복구 지연",
                    exp["recovery_latency_ms"],
                    None if st is None else [st["min"], st["median"], st["max"]],
                )
        else:
            _add(
                checks,
                "scenario",
                f"sc_{key}_first_none",
                f"{key} 한계 — 첫 탐지 지연 없음",
                None,
                s["first_detection_latency_ms"],
            )
            _add(
                checks,
                "scenario",
                f"sc_{key}_full_none",
                f"{key} 한계 — 진단 완료 지연 없음",
                None,
                s["detection_latency_ms"],
            )
            _add(
                checks,
                "scenario",
                f"sc_{key}_prop_none",
                f"{key} 한계 — 전파 지연 없음",
                None,
                s["propagation_latency_ms"],
            )
            _add(
                checks,
                "scenario",
                f"sc_{key}_bias",
                f"{key} 한계 — 최대 편향 1.0 %",
                exp["max_bias_pct"],
                s["max_bias_pct"],
            )
            _add(
                checks,
                "scenario",
                f"sc_{key}_wilson_upper",
                f"{key} 한계 — Wilson 상한",
                exp["wilson_upper"],
                s["wilson95_upper_pct"],
            )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scen = run["scenarios"]
    for key in run["scenario_order"]:
        s = scen[key]
        exp = SCENARIO_CONTRACT[key]
        _add(
            checks,
            "contract",
            f"ct_{key}_max_latency",
            f"{key} 최대 종단 지연",
            exp["max_latency_ms"],
            s["max_latency_ms"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_overflow",
            f"{key} 큐 오버플로 수",
            exp["overflow_events"],
            s["overflow_events"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_rejected_range",
            f"{key} 범위 밖 거부 수",
            exp["rejected_range"],
            s["rejected_range"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_rejected_corr",
            f"{key} 상관 거부 수",
            exp["rejected_corr"],
            s["rejected_corr"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_reason_hist",
            f"{key} 감독 이유 발생 횟수",
            exp["reason_hist"],
            s["reason_hist"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_rate",
            f"{key} 탐지율 %",
            exp["detection_rate_pct"],
            s["detection_rate_pct"],
        )
        _add(
            checks,
            "contract",
            f"ct_{key}_dtc",
            f"{key} 발생 DTC 코드(게이트웨이·컨슈머)",
            EXPECTED_DTC_BY_SCENARIO[key],
            _dtc_codes_from_reasons(s["reason_hist"]),
        )

    tot = run["totals"]
    for key, expected in TOTALS_CONTRACT.items():
        _add(checks, "contract", f"tot_{key}", f"합계 {key}", expected, tot.get(key))

    vec = run["vectors"]
    _add(checks, "contract", "vec_crc", "벡터 CRC", VECTOR_CONTRACT["crc"], vec["crc"])
    _add(
        checks,
        "contract",
        "vec_can_frame",
        "벡터 CAN 프레임",
        VECTOR_CONTRACT["can_frame"],
        vec["can_frame"],
    )
    _add(
        checks,
        "contract",
        "vec_someip",
        "벡터 SOME/IP",
        VECTOR_CONTRACT["someip_event"],
        vec["someip_event"],
    )
    _add(checks, "contract", "vec_uds", "벡터 UDS", VECTOR_CONTRACT["uds"], vec["uds"])
    _add(
        checks,
        "contract",
        "vec_dtc",
        "벡터 DTC 13종",
        VECTOR_CONTRACT["dtc"],
        vec["dtc"],
    )
    _add(
        checks,
        "contract",
        "vec_wilson",
        "벡터 Wilson",
        VECTOR_CONTRACT["wilson"],
        vec["wilson"],
    )
    _add(
        checks,
        "contract",
        "vec_replay_digest",
        "재현 digest 일치",
        VECTOR_CONTRACT["replay_digest"],
        vec["replay"]["digest_a"],
    )
    _add(
        checks,
        "contract",
        "vec_replay_seed",
        "재현 시드",
        VECTOR_CONTRACT["replay_seed"],
        vec["replay"]["seed"],
    )
    _add(
        checks,
        "contract",
        "vec_sample_reasons",
        "샘플 시행 감독 이유",
        VECTOR_CONTRACT["sample_reasons"],
        vec["sample_reasons"],
    )
    _add(
        checks,
        "contract",
        "cfg_seed",
        "고정 시드 20261235",
        20261235,
        run["config"]["base_seed"],
    )
    _add(
        checks,
        "contract",
        "cfg_scenarios",
        "탐지 시나리오 12종",
        12,
        run["config"]["scenario_count"],
    )
    _add(
        checks,
        "contract",
        "cfg_limitation",
        "한계 1종",
        1,
        run["config"]["limitation_count"],
    )


def _dtc_codes_from_reasons(reason_hist: dict[str, int]) -> dict[str, list[str]]:
    """감독 이유 → DTC 코드(시나리오 표기용) — 소스별 정렬."""
    code_by_reason: dict[str, str] = {
        "gateway:can_signal_timeout": "C10001",
        "gateway:can_crc_error": "C10002",
        "gateway:e2e_protection_error": "C10003",
        "gateway:gw_queue_overflow": "C10004",
        "gateway:gw_mapping_out_of_range": "C10005",
        "gateway:can_latency_spike": "C10006",
        "gateway:stale_quality_after_partial_recovery": "C10007",
        "consumer:someip_event_timeout": "C20001",
        "consumer:someip_correlation_error": "C20002",
        "consumer:someip_signal_range_error": "C20003",
        "consumer:someip_quality_degraded": "C20004",
        "consumer:someip_drop_rate_high": "C20005",
        "consumer:someip_stale_quality": "C20006",
    }
    gw = sorted(
        {
            v
            for k, v in code_by_reason.items()
            if k.startswith("gateway:") and reason_hist.get(k, 0) > 0
        }
    )
    co = sorted(
        {
            v
            for k, v in code_by_reason.items()
            if k.startswith("consumer:") and reason_hist.get(k, 0) > 0
        }
    )
    return {"gateway": gw, "consumer": co}


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]
    rp = vec["replay"]
    _add(
        checks,
        "replay",
        "replay_equal",
        "같은 시드 재실행 digest 동일",
        True,
        rp["equal"],
    )
    _add(
        checks,
        "replay",
        "replay_same",
        "digest_a == digest_b",
        rp["digest_a"],
        rp["digest_b"],
    )
    trace = vec["trace"]
    _add(
        checks,
        "replay",
        "replay_trace_len",
        "샘플 궤적 길이 60 이상",
        True,
        len(trace) >= 60,
    )
    _add(
        checks,
        "replay",
        "replay_trace_kinds",
        "궤적에 frame·publish·someip·raise·clear 포함",
        True,
        {"frame", "publish", "someip", "raise", "clear"} <= {e["kind"] for e in trace},
    )
    _add(
        checks,
        "replay",
        "replay_trace_sorted",
        "궤적 시각 단조",
        True,
        all(
            int(trace[i]["t"]) <= int(trace[i + 1]["t"]) for i in range(len(trace) - 1)
        ),
    )
    first_raise = next(e for e in trace if e["kind"] == "raise")
    _add(
        checks,
        "replay",
        "replay_trace_first_raise",
        "첫 raise 는 게이트웨이 can_signal_timeout",
        "gateway:can_signal_timeout",
        first_raise["reason"],
    )
    _add(
        checks,
        "replay",
        "replay_trace_first_raise_t",
        "첫 raise 시각",
        327,
        first_raise["t"],
    )

    # 작은 실험 재실행 — 같은 시드·같은 결과
    spec = M.SCENARIO_BY_KEY["can_drop_propagates_to_dtc"]
    seed = M._trial_seed(M.BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True)
    _add(
        checks,
        "replay",
        "replay_small_digest",
        "작은 재실행 digest 일치",
        rp["digest_a"],
        M._digest_of(raw),
    )
    _add(
        checks,
        "replay",
        "replay_small_detected",
        "작은 재실행 탐지 True",
        True,
        raw["detected"],
    )
    _add(
        checks,
        "replay",
        "replay_small_reasons",
        "작은 재실행 이유 목록",
        ["consumer:someip_stale_quality", "gateway:can_signal_timeout"],
        list(raw["seen_reasons"]),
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
        "### 차량 SW QA #11 — 가상 CAN→게이트웨이(E2E)→SOME/IP→UDS/DTC",
        f"크로스 도메인 결함 전파·복구 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 격리·복구 | 첫 탐지 ms | 전파·복구 ms | 대조 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_latency_ms"]
        pr = s["propagation_latency_ms"]
        rc = s["recovery_latency_ms"]
        fd_text = "—" if fd is None else f"{fd['min']}~{fd['median']}~{fd['max']}"
        pr_text = "—" if pr is None else f"{pr['median']}"
        rc_text = "—" if rc is None else f"{rc['median']}"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {fd_text} | {pr_text}·{rc_text} | "
            f"{s['control_false_alarms']}/{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, "
        f"Wilson 상한 {n['wilson95_upper_pct']} %) · "
        f"프레임 {n['frames_emitted']:,} · 이벤트 {n['events_delivered']:,} · "
        f"UDS {n['uds_reads']:,}"
    )
    lines.append(
        f"- 탐지 {tot['detected']}/{tot['target_trials']} "
        f"({tot['detection_rate_pct']} %) · 격리 {tot['isolated']} · "
        f"복구 {tot['recovered']} · "
        f"한계 {tot['limitation_detected']}/{tot['limitation_trials']} · "
        f"대조 오탐 {tot['control_false_alarms']}/{tot['control_trials']}"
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
        description="차량 SW QA #11 크로스 도메인 파이프라인 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials, fault_trials=args.fault_trials
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/cross_domain_e2e",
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
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
