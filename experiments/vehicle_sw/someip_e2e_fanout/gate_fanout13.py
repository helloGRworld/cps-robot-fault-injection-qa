"""차량 SW QA #13 게이트 — SOME/IP E2E 보호·다중 컨슈머 팬아웃 결함 주입의 수치 계약.

`fanout_sim.run_experiment()` 결과(run.json)를 입력으로 프로토콜 벡터(CRC-32/ISO-HDLC ·
동역학 12바이트 · E2E 페이로드 20바이트 · SOME/IP 통지 36바이트 · 수신기 경계 16단계 ·
Wilson 구간), 팬아웃 경계(델타 2 허용·2연속 SAFE·3연속 재동기·3연속 해제·60 ms 타임아웃·
큐 8칸·감독관 30 ms 마감·100 ms 유실 창), 정상 흐름 3갈래, 시나리오 13종(12 탐지·복구 +
한계 1종)의 탐지·격리·복구·지연·값 이탈·대조 오탐, 정확한 골든 계약, 같은 시드 재현을
채점하고 `gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/someip_e2e_fanout/gate_fanout13.py \\
        --json reports/vehicle-sw-fanout13/run.json \\
        --gate-json reports/vehicle-sw-fanout13/gate.json \\
        --txt reports/vehicle-sw-fanout13/gate-run.txt
    python3 experiments/vehicle_sw/someip_e2e_fanout/gate_fanout13.py \\
        --from-json reports/vehicle-sw-fanout13/run.json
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

from experiments.vehicle_sw.someip_e2e_fanout import fanout_sim as M
from experiments.vehicle_sw.someip_e2e_fanout.e2e_fanout import (
    DEFAULT_TRIALS,
    PORT_NAMES,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-fanout13" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-fanout13" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-fanout13" / "gate-run.txt"

VECTOR_CONTRACT: dict[str, Any] = {
    "crc": {
        "crc32_iso_hdlc_123456789": "CBF43926",
        "crc32_empty": "00000000",
        "crc32_a": "E8B7BE43",
    },
    "dynamics": {
        "hex": "1770FB5000FA0C030003E800",
        "len": 12,
        "roundtrip_equal": True,
        "speed_kmh": 60.0,
        "yaw_rate_dps": -12.0,
        "accel_g": 0.25,
        "in_range": True,
        "out_of_range_400": False,
        "out_of_range_gear_9": False,
    },
    "e2e": {
        "hex": "1A130005CECEF1DB1770FB5000FA0C030003E800",
        "header_hex": "1A130005CECEF1DB",
        "data_id": 6675,
        "counter": 5,
        "crc": 3469668827,
        "crc_ok": True,
        "len": 20,
        "flipped_crc_ok": False,
        "flipped_speed_raw": 4976,
    },
    "someip": {
        "hex": (
            "123480010000001C0021000701010200"
            "1A130005CECEF1DB1770FB5000FA0C030003E800"
        ),
        "header_hex": "123480010000001C0021000701010200",
        "payload_hex": "1A130005CECEF1DB1770FB5000FA0C030003E800",
        "total_len": 36,
        "length_field": 28,
        "message_id": "12348001",
        "session_id": 7,
        "client_id": 33,
        "roundtrip_equal": True,
        "flipped_crc_ok": False,
        "truncated_len": 32,
        "truncated_payload_len": 16,
    },
    "fault_codes": {
        "e2e_crc_error": "E102",
        "e2e_sequence_error": "E103",
        "fanout_value_divergence": "E202",
    },
    "wilson": {
        "zero_n600": [0.0, 0.6362],
        "zero_n200": [0.0, 1.8845],
        "full_n200": [98.1155, 100.0],
        "n180_n200": [85.0594, 93.433],
    },
    "receiver": {
        "script": [
            {
                "step": "good_5",
                "tuple": [True, None, "NOMINAL", 5],
            },
            {
                "step": "good_6",
                "tuple": [True, None, "NOMINAL", 6],
            },
            {
                "step": "delta2_8",
                "tuple": [True, None, "NOMINAL", 8],
            },
            {
                "step": "repeat_8",
                "tuple": [False, "e2e_repeated_counter", "WARN", 8],
            },
            {
                "step": "good_9",
                "tuple": [True, None, "NOMINAL", 9],
            },
            {
                "step": "jump_20",
                "tuple": [False, "e2e_sequence_error", "WARN", 9],
            },
            {
                "step": "jump_21",
                "tuple": [False, "e2e_sequence_error", "SAFE", 9],
            },
            {
                "step": "jump_22_resync",
                "tuple": [False, "e2e_sequence_error", "SAFE", 22],
            },
            {
                "step": "heal_23",
                "tuple": [True, None, "SAFE", 23],
            },
            {
                "step": "heal_24",
                "tuple": [True, None, "SAFE", 24],
            },
            {
                "step": "heal_25",
                "tuple": [True, None, "NOMINAL", 25],
            },
            {
                "step": "data_id_other",
                "tuple": [False, "e2e_data_id_mismatch", "WARN", 25],
            },
            {
                "step": "crc_flip",
                "tuple": [False, "e2e_crc_error", "SAFE", 25],
            },
            {
                "step": "truncated",
                "tuple": [False, "e2e_length_error", "SAFE", 25],
            },
            {
                "step": "range_400",
                "tuple": [False, "plausibility_range_error", "SAFE", 26],
            },
            {
                "step": "good_27",
                "tuple": [True, None, "SAFE", 27],
            },
        ],
        "wrap": [True, True],
        "e2e_disabled": {
            "off_accepted": True,
            "off_speed_raw": 4976,
        },
        "ignored": {
            "ignored": True,
            "ignored_count": 1,
        },
        "timeout": {
            "state_69": "NOMINAL",
            "state_70": "SAFE",
            "timeout_count": 1,
        },
    },
}

THRESHOLD_CONTRACT: dict[str, Any] = {
    "event_period_ms": 10,
    "event_timeout_ms": 60,
    "max_delta_counter": 2,
    "safe_error_threshold": 2,
    "heal_valid_frames": 3,
    "resync_after_errors": 3,
    "supervisor_session_settle_ms": 30,
    "port_loss_window_ms": 100,
    "port_loss_expected": 10,
    "port_loss_min_ratio_pct": 50.0,
    "port_loss_min_count": 5,
    "router_port_capacity": 8,
    "router_base_delay_ms": 1,
    "router_drain_per_tick": 1,
    "speed_min_kmh": 0.0,
    "speed_max_kmh": 300.0,
    "yaw_rate_min_dps": -300.0,
    "yaw_rate_max_dps": 300.0,
    "accel_min_g": -6.0,
    "accel_max_g": 6.0,
    "brake_min_pct": 0,
    "brake_max_pct": 100,
    "gear_min": 0,
    "gear_max": 4,
    "bias_pct": 2.5,
    "fault_start_ms": 300,
    "fault_end_ms": 600,
    "slow_consumer_end_ms": 430,
    "stale_restore_at_ms": 400,
    "restart_at_ms": 400,
    "sim_end_ms": 1200,
    "data_len": 12,
    "e2e_payload_len": 20,
    "notification_len": 36,
    "counter_mod": 65536,
}

NORMAL_CONTRACT: dict[str, Any] = {
    "trials": 600,
    "false_alarms": 0,
    "false_positive_rate_pct": 0.0,
    "wilson95_upper_pct": 0.6362,
    "frames_published": 72000,
    "accepted_total": 201037,
    "rejected_total": 0,
    "ignored_total": 0,
    "tolerated_drops": 600,
    "resyncs": 0,
    "counter_wraps": 201,
    "drops_injected": 600,
    "other_event_published": 12000,
    "loss_events": 0,
    "max_queue_depth": 1,
    "max_latency_ms": 6,
    "reasons": [],
}

FAMILY_CONTRACT: dict[str, dict[str, Any]] = {
    "normal_nominal_fanout": {
        "trials": 200,
        "false_alarms": 0,
        "frames_published_total": 24000,
        "accepted_total": 71914,
        "accepted_by_port": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "frames_per_trial": {
            "median": 120.0,
            "min": 120.0,
            "max": 120.0,
        },
        "rejected_total": 0,
        "ignored_total": 0,
        "tolerated_gaps_total": 0,
        "resyncs_total": 0,
        "counter_wraps_total": 1,
        "drops_injected_total": 0,
        "other_event_published_total": 0,
        "loss_events_total": 0,
        "late_verdicts_total": 0,
        "split_sessions_total": 0,
        "divergence_sessions_total": 0,
        "divergent_applied_total": 0,
        "max_queue_depth": 1,
        "max_latency_ms": 2,
    },
    "normal_jitter_single_drop_and_wrap": {
        "trials": 200,
        "false_alarms": 0,
        "frames_published_total": 24000,
        "accepted_total": 71226,
        "accepted_by_port": {
            "A": {
                "median": 119.0,
                "min": 118.0,
                "max": 119.0,
            },
            "B": {
                "median": 119.0,
                "min": 118.0,
                "max": 119.0,
            },
            "C": {
                "median": 119.0,
                "min": 118.0,
                "max": 119.0,
            },
        },
        "frames_per_trial": {
            "median": 120.0,
            "min": 120.0,
            "max": 120.0,
        },
        "rejected_total": 0,
        "ignored_total": 0,
        "tolerated_gaps_total": 600,
        "resyncs_total": 0,
        "counter_wraps_total": 200,
        "drops_injected_total": 600,
        "other_event_published_total": 0,
        "loss_events_total": 0,
        "late_verdicts_total": 0,
        "split_sessions_total": 0,
        "divergence_sessions_total": 0,
        "divergent_applied_total": 0,
        "max_queue_depth": 1,
        "max_latency_ms": 6,
    },
    "normal_late_join_and_leave": {
        "trials": 200,
        "false_alarms": 0,
        "frames_published_total": 24000,
        "accepted_total": 57897,
        "accepted_by_port": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 50.0,
                "min": 49.0,
                "max": 50.0,
            },
        },
        "frames_per_trial": {
            "median": 120.0,
            "min": 120.0,
            "max": 120.0,
        },
        "rejected_total": 0,
        "ignored_total": 0,
        "tolerated_gaps_total": 0,
        "resyncs_total": 0,
        "counter_wraps_total": 0,
        "drops_injected_total": 0,
        "other_event_published_total": 12000,
        "loss_events_total": 0,
        "late_verdicts_total": 0,
        "split_sessions_total": 0,
        "divergence_sessions_total": 0,
        "divergent_applied_total": 0,
        "max_queue_depth": 1,
        "max_latency_ms": 2,
    },
}

SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "port_a_payload_bitflip_crc": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "consumer_first_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "recovery_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "extra_reasons": ["A:e2e_sequence_error", "supervisor:fanout_split_verdict"],
        "reason_hist": {
            "A:e2e_crc_error": 200,
            "A:e2e_sequence_error": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 31.0,
            "min": 31.0,
            "max": 31.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "all_ports_payload_bitflip_crc": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A", "B", "C"],
        "blast_radius": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "first_detection_latency_ms": {
            "median": 5.0,
            "min": 1.0,
            "max": 10.0,
        },
        "consumer_first_latency_ms": {
            "median": 5.0,
            "min": 1.0,
            "max": 10.0,
        },
        "detection_latency_ms": {
            "median": 5.0,
            "min": 1.0,
            "max": 10.0,
        },
        "recovery_latency_ms": {
            "median": 35.0,
            "min": 31.0,
            "max": 40.0,
        },
        "extra_reasons": [
            "A:e2e_sequence_error",
            "B:e2e_sequence_error",
            "C:e2e_sequence_error",
        ],
        "reason_hist": {
            "A:e2e_crc_error": 200,
            "A:e2e_sequence_error": 200,
            "B:e2e_crc_error": 200,
            "B:e2e_sequence_error": 200,
            "C:e2e_crc_error": 200,
            "C:e2e_sequence_error": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
            "B": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
            "C": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "port_b_router_loss_sequence": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["B"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "consumer_first_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "detection_latency_ms": {
            "median": 87.0,
            "min": 82.0,
            "max": 91.0,
        },
        "recovery_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "extra_reasons": ["supervisor:fanout_split_verdict"],
        "reason_hist": {
            "B:e2e_sequence_error": 200,
            "supervisor:fanout_port_loss": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 10.0,
            "min": 10.0,
            "max": 10.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 600,
            "C": 0,
        },
        "resyncs": {
            "median": 8.0,
            "min": 8.0,
            "max": 8.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 90.0,
                "min": 89.0,
                "max": 90.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "ports_a_c_reorder_sequence": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A", "C"],
        "blast_radius": {
            "median": 2.0,
            "min": 2.0,
            "max": 2.0,
        },
        "first_detection_latency_ms": {
            "median": 16.0,
            "min": 12.0,
            "max": 21.0,
        },
        "consumer_first_latency_ms": {
            "median": 16.0,
            "min": 12.0,
            "max": 21.0,
        },
        "detection_latency_ms": {
            "median": 16.0,
            "min": 12.0,
            "max": 21.0,
        },
        "recovery_latency_ms": {
            "median": 5.0,
            "min": 1.0,
            "max": 10.0,
        },
        "extra_reasons": ["supervisor:fanout_split_verdict"],
        "reason_hist": {
            "A:e2e_sequence_error": 200,
            "C:e2e_sequence_error": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 15.0,
            "min": 15.0,
            "max": 15.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "tolerated_gaps": {
            "median": 30.0,
            "min": 30.0,
            "max": 30.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 105.0,
                "min": 104.0,
                "max": 105.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 105.0,
                "min": 104.0,
                "max": 105.0,
            },
        },
        "max_queue_depth": {
            "median": 2.0,
            "min": 2.0,
            "max": 2.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "port_a_duplicate_repeated_counter": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 6.0,
            "min": 2.0,
            "max": 11.0,
        },
        "consumer_first_latency_ms": {
            "median": 6.0,
            "min": 2.0,
            "max": 11.0,
        },
        "detection_latency_ms": {
            "median": 6.0,
            "min": 2.0,
            "max": 11.0,
        },
        "recovery_latency_ms": {
            "median": 5.0,
            "min": 1.0,
            "max": 10.0,
        },
        "extra_reasons": ["supervisor:fanout_split_verdict"],
        "reason_hist": {
            "A:e2e_repeated_counter": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 30.0,
            "min": 30.0,
            "max": 30.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 2.0,
            "min": 2.0,
            "max": 2.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "port_c_cross_event_data_id_mismatch": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["C"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "consumer_first_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "recovery_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "extra_reasons": ["C:e2e_sequence_error", "supervisor:fanout_split_verdict"],
        "reason_hist": {
            "C:e2e_data_id_mismatch": 200,
            "C:e2e_sequence_error": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 31.0,
            "min": 31.0,
            "max": 31.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "consumer_b_stale_counter_restore": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["B"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 105.0,
            "min": 100.0,
            "max": 109.0,
        },
        "consumer_first_latency_ms": {
            "median": 105.0,
            "min": 100.0,
            "max": 109.0,
        },
        "detection_latency_ms": {
            "median": 105.0,
            "min": 100.0,
            "max": 109.0,
        },
        "recovery_latency_ms": {
            "median": 55.0,
            "min": 50.0,
            "max": 59.0,
        },
        "extra_reasons": ["supervisor:fanout_split_verdict"],
        "reason_hist": {
            "B:e2e_sequence_error": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 117.0,
                "min": 116.0,
                "max": 117.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "provider_restart_counter_reset": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A", "B", "C"],
        "blast_radius": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "first_detection_latency_ms": {
            "median": 106.0,
            "min": 101.0,
            "max": 110.0,
        },
        "consumer_first_latency_ms": {
            "median": 106.0,
            "min": 101.0,
            "max": 110.0,
        },
        "detection_latency_ms": {
            "median": 106.0,
            "min": 101.0,
            "max": 110.0,
        },
        "recovery_latency_ms": {
            "median": 56.0,
            "min": 51.0,
            "max": 60.0,
        },
        "extra_reasons": [],
        "reason_hist": {
            "A:e2e_sequence_error": 200,
            "B:e2e_sequence_error": 200,
            "C:e2e_sequence_error": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 117.0,
                "min": 116.0,
                "max": 117.0,
            },
            "B": {
                "median": 117.0,
                "min": 116.0,
                "max": 117.0,
            },
            "C": {
                "median": 117.0,
                "min": 116.0,
                "max": 117.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "provider_truncated_payload_length": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A", "B", "C"],
        "blast_radius": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "first_detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "consumer_first_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "recovery_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "extra_reasons": [
            "A:e2e_sequence_error",
            "B:e2e_sequence_error",
            "C:e2e_sequence_error",
        ],
        "reason_hist": {
            "A:e2e_length_error": 200,
            "A:e2e_sequence_error": 200,
            "B:e2e_length_error": 200,
            "B:e2e_sequence_error": 200,
            "C:e2e_length_error": 200,
            "C:e2e_sequence_error": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
            "B": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
            "C": {
                "median": 89.0,
                "min": 88.0,
                "max": 89.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "port_c_slow_consumer_queue_overflow": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["C"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 55.0,
            "min": 50.0,
            "max": 59.0,
        },
        "consumer_first_latency_ms": {
            "median": 55.0,
            "min": 50.0,
            "max": 59.0,
        },
        "detection_latency_ms": {
            "median": 138.0,
            "min": 138.0,
            "max": 141.0,
        },
        "recovery_latency_ms": {
            "median": 57.0,
            "min": 52.0,
            "max": 61.0,
        },
        "extra_reasons": [
            "C:e2e_timeout",
            "supervisor:fanout_port_loss",
            "supervisor:fanout_split_verdict",
        ],
        "reason_hist": {
            "C:e2e_sequence_error": 200,
            "C:e2e_timeout": 200,
            "supervisor:fanout_port_loss": 200,
            "supervisor:fanout_port_queue_overflow": 200,
            "supervisor:fanout_split_verdict": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 1038,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 200,
        },
        "resyncs": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 112.0,
                "min": 110.0,
                "max": 112.0,
            },
        },
        "max_queue_depth": {
            "median": 8.0,
            "min": 8.0,
            "max": 8.0,
        },
        "late_verdicts": {
            "median": 8.0,
            "min": 8.0,
            "max": 8.0,
        },
    },
    "port_c_e2e_disabled_bitflip_divergence": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["C"],
        "blast_radius": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "first_detection_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "consumer_first_latency_ms": None,
        "detection_latency_ms": {
            "median": 36.0,
            "min": 31.0,
            "max": 40.0,
        },
        "recovery_latency_ms": None,
        "extra_reasons": [],
        "reason_hist": {
            "supervisor:fanout_value_divergence": 200,
        },
        "unsafe_value_applied": 6000,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 6000,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 30.0,
            "min": 30.0,
            "max": 30.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 18.6182,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "all_ports_e2e_valid_range_violation": {
        "detected": 200,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": ["A", "B", "C"],
        "blast_radius": {
            "median": 3.0,
            "min": 3.0,
            "max": 3.0,
        },
        "first_detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "consumer_first_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "detection_latency_ms": {
            "median": 6.0,
            "min": 1.0,
            "max": 10.0,
        },
        "recovery_latency_ms": {
            "median": 26.0,
            "min": 21.0,
            "max": 30.0,
        },
        "extra_reasons": [],
        "reason_hist": {
            "A:plausibility_range_error": 200,
            "B:plausibility_range_error": 200,
            "C:plausibility_range_error": 200,
        },
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 0.0,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 90.0,
                "min": 89.0,
                "max": 90.0,
            },
            "B": {
                "median": 90.0,
                "min": 89.0,
                "max": 90.0,
            },
            "C": {
                "median": 90.0,
                "min": 89.0,
                "max": 90.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
    "provider_scale_bias_valid_e2e": {
        "detected": 0,
        "isolated": 200,
        "recovered": 200,
        "control_false_alarms": 0,
        "control_trials": 200,
        "affected_consumers": [],
        "blast_radius": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "first_detection_latency_ms": None,
        "consumer_first_latency_ms": None,
        "detection_latency_ms": None,
        "recovery_latency_ms": None,
        "extra_reasons": [],
        "reason_hist": {},
        "unsafe_value_applied": 0,
        "divergent_applied": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "split_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "divergence_sessions": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "queue_overflows": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "loss_events": {
            "A": 0,
            "B": 0,
            "C": 0,
        },
        "resyncs": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "tolerated_gaps": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
        "max_value_deviation_pct": 2.5091,
        "final_states": {
            "A": ["NOMINAL"],
            "B": ["NOMINAL"],
            "C": ["NOMINAL"],
        },
        "accepted_counts": {
            "A": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "B": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
            "C": {
                "median": 120.0,
                "min": 119.0,
                "max": 120.0,
            },
        },
        "max_queue_depth": {
            "median": 1.0,
            "min": 1.0,
            "max": 1.0,
        },
        "late_verdicts": {
            "median": 0.0,
            "min": 0.0,
            "max": 0.0,
        },
    },
}

TOTALS_CONTRACT: dict[str, Any] = {
    "target_scenarios": 12,
    "limitation_scenarios": 1,
    "target_trials": 2400,
    "detected": 2400,
    "detection_rate_pct": 100.0,
    "wilson95_lower_pct": 99.8402,
    "isolated": 2400,
    "recovered": 2400,
    "limitation_trials": 200,
    "limitation_detected": 0,
    "limitation_wilson95_upper_pct": 1.8845,
    "control_trials": 2600,
    "control_false_alarms": 0,
    "normal_trials": 600,
    "normal_false_alarms": 0,
    "normal_wilson95_upper_pct": 0.6362,
    "divergent_applied": 6000,
    "resyncs": 4200,
    "tolerated_gaps": 6000,
    "queue_overflows": 1038,
}

META_CONTRACT: dict[str, Any] = {
    "title": "차량 SW QA #13: SOME/IP E2E 보호·다중 컨슈머 팬아웃 결함 주입",
    "experiment": "vehicle_sw/someip_e2e_fanout",
    "schema_version": 1,
    "base_seed": 20261236,
    "scenario_order": [
        "port_a_payload_bitflip_crc",
        "all_ports_payload_bitflip_crc",
        "port_b_router_loss_sequence",
        "ports_a_c_reorder_sequence",
        "port_a_duplicate_repeated_counter",
        "port_c_cross_event_data_id_mismatch",
        "consumer_b_stale_counter_restore",
        "provider_restart_counter_reset",
        "provider_truncated_payload_length",
        "port_c_slow_consumer_queue_overflow",
        "port_c_e2e_disabled_bitflip_divergence",
        "all_ports_e2e_valid_range_violation",
        "provider_scale_bias_valid_e2e",
    ],
    "scenario_meta": {
        "port_a_payload_bitflip_crc": {
            "family": "crc",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["A:e2e_crc_error"],
            "expected_affected": ["A"],
            "detect_expected": True,
            "limitation": False,
        },
        "all_ports_payload_bitflip_crc": {
            "family": "crc",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": [
                "A:e2e_crc_error",
                "B:e2e_crc_error",
                "C:e2e_crc_error",
            ],
            "expected_affected": ["A", "B", "C"],
            "detect_expected": True,
            "limitation": False,
        },
        "port_b_router_loss_sequence": {
            "family": "fanout",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["B:e2e_sequence_error", "supervisor:fanout_port_loss"],
            "expected_affected": ["B"],
            "detect_expected": True,
            "limitation": False,
        },
        "ports_a_c_reorder_sequence": {
            "family": "fanout",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["A:e2e_sequence_error", "C:e2e_sequence_error"],
            "expected_affected": ["A", "C"],
            "detect_expected": True,
            "limitation": False,
        },
        "port_a_duplicate_repeated_counter": {
            "family": "fanout",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["A:e2e_repeated_counter"],
            "expected_affected": ["A"],
            "detect_expected": True,
            "limitation": False,
        },
        "port_c_cross_event_data_id_mismatch": {
            "family": "fanout",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["C:e2e_data_id_mismatch"],
            "expected_affected": ["C"],
            "detect_expected": True,
            "limitation": False,
        },
        "consumer_b_stale_counter_restore": {
            "family": "consumer",
            "fault_start_ms": 300,
            "fault_end_ms": 400,
            "expected_reasons": ["B:e2e_sequence_error"],
            "expected_affected": ["B"],
            "detect_expected": True,
            "limitation": False,
        },
        "provider_restart_counter_reset": {
            "family": "provider",
            "fault_start_ms": 300,
            "fault_end_ms": 400,
            "expected_reasons": [
                "A:e2e_sequence_error",
                "B:e2e_sequence_error",
                "C:e2e_sequence_error",
            ],
            "expected_affected": ["A", "B", "C"],
            "detect_expected": True,
            "limitation": False,
        },
        "provider_truncated_payload_length": {
            "family": "provider",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": [
                "A:e2e_length_error",
                "B:e2e_length_error",
                "C:e2e_length_error",
            ],
            "expected_affected": ["A", "B", "C"],
            "detect_expected": True,
            "limitation": False,
        },
        "port_c_slow_consumer_queue_overflow": {
            "family": "fanout",
            "fault_start_ms": 300,
            "fault_end_ms": 430,
            "expected_reasons": [
                "C:e2e_sequence_error",
                "supervisor:fanout_port_queue_overflow",
            ],
            "expected_affected": ["C"],
            "detect_expected": True,
            "limitation": False,
        },
        "port_c_e2e_disabled_bitflip_divergence": {
            "family": "config",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": ["supervisor:fanout_value_divergence"],
            "expected_affected": ["C"],
            "detect_expected": True,
            "limitation": False,
        },
        "all_ports_e2e_valid_range_violation": {
            "family": "plausibility",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": [
                "A:plausibility_range_error",
                "B:plausibility_range_error",
                "C:plausibility_range_error",
            ],
            "expected_affected": ["A", "B", "C"],
            "detect_expected": True,
            "limitation": False,
        },
        "provider_scale_bias_valid_e2e": {
            "family": "limitation",
            "fault_start_ms": 300,
            "fault_end_ms": 600,
            "expected_reasons": [
                "A:plausibility_range_error",
                "B:plausibility_range_error",
                "C:plausibility_range_error",
                "supervisor:fanout_value_divergence",
            ],
            "expected_affected": [],
            "detect_expected": False,
            "limitation": True,
        },
    },
}

TRACE_CONTRACT: dict[str, Any] = {
    "first_fault": {
        "t": 301,
        "kind": "fault",
        "port": "A",
        "detail": "e2e_crc_error",
    },
    "first_sup_fault": {
        "t": 331,
        "kind": "sup_fault",
        "port": "-",
        "detail": "fanout_split_verdict",
    },
    "event_count": 66,
    "kinds": ["fault", "resync", "state", "sup_fault"],
    "port_a_states": [[301, "WARN"], [311, "SAFE"], [631, "NOMINAL"]],
}

REPLAY_CONTRACT: dict[str, Any] = {
    "digest": "33a6ad150fd19aca8c74d4d9c2802fa3e032cfcb59111dd9ebff3afbc126f9d9",
    "scenario": "port_a_payload_bitflip_crc",
    "seed": 20261296824211,
    "target_trials": 2400,
    "detected": 2400,
    "limitation_detected": 0,
    "target_reason_count": 23,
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
    for section in ("crc", "dynamics", "e2e", "someip", "fault_codes", "wilson"):
        _leaf_checks(
            checks, "model", section, VECTOR_CONTRACT[section], vec[section]
        )

    steps = vec["receiver"]["script"]["trace"]
    for expected in VECTOR_CONTRACT["receiver"]["script"]:
        step = expected["step"]
        found = next((s for s in steps if s["step"] == step), None)
        actual_tuple = None
        if found is not None:
            actual_tuple = [
                found["accepted"],
                found["reason"],
                found["state"],
                found["last_counter"],
            ]
        _add(
            checks,
            "model",
            f"receiver.script.{step}",
            f"수신기 스크립트 {step} (수용·사유·상태·카운터)",
            expected["tuple"],
            actual_tuple,
        )
    _add(
        checks,
        "model",
        "receiver.wrap",
        "카운터 랩 65535 → 0 두 프레임 모두 수용",
        VECTOR_CONTRACT["receiver"]["wrap"],
        vec["receiver"]["script"]["wrap"],
    )
    _add(
        checks,
        "model",
        "receiver.e2e_disabled.accepted",
        "E2E 검사 꺼짐 컨슈머는 비트 반전 프레임을 수용",
        VECTOR_CONTRACT["receiver"]["e2e_disabled"]["off_accepted"],
        vec["receiver"]["e2e_disabled"]["off_accepted"],
    )
    _add(
        checks,
        "model",
        "receiver.e2e_disabled.speed_raw",
        "E2E 검사 꺼짐 컨슈머가 적용한 속도 raw",
        VECTOR_CONTRACT["receiver"]["e2e_disabled"]["off_speed_raw"],
        vec["receiver"]["e2e_disabled"]["off_speed_raw"],
    )
    _add(
        checks,
        "model",
        "receiver.ignored.ignored",
        "구독하지 않은 메시지 ID 는 무시(수용도 거부도 아님)",
        VECTOR_CONTRACT["receiver"]["ignored"]["ignored"],
        vec["receiver"]["ignored"]["ignored"],
    )
    _add(
        checks,
        "model",
        "receiver.ignored.ignored_count",
        "무시한 프레임 수",
        VECTOR_CONTRACT["receiver"]["ignored"]["ignored_count"],
        vec["receiver"]["ignored"]["ignored_count"],
    )
    _add(
        checks,
        "model",
        "receiver.timeout.state_69",
        "타임아웃 59 ms 시점 상태",
        VECTOR_CONTRACT["receiver"]["timeout"]["state_69"],
        vec["receiver"]["timeout"]["state_69"],
    )
    _add(
        checks,
        "model",
        "receiver.timeout.state_70",
        "타임아웃 60 ms 시점 상태",
        VECTOR_CONTRACT["receiver"]["timeout"]["state_70"],
        vec["receiver"]["timeout"]["state_70"],
    )
    _add(
        checks,
        "model",
        "receiver.timeout.timeout_count",
        "타임아웃 결함 기록 횟수",
        VECTOR_CONTRACT["receiver"]["timeout"]["timeout_count"],
        vec["receiver"]["timeout"]["timeout_count"],
    )
    _add(
        checks,
        "model",
        "receiver.script_steps",
        "수신기 스크립트 단계 수",
        len(VECTOR_CONTRACT["receiver"]["script"]),
        len(steps),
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
        states = fam.get("final_states") if isinstance(fam, dict) else None
        _add(
            checks,
            "normal",
            f"family.{family}.final_nominal",
            f"{family} 종료 상태 전부 NOMINAL",
            {p: ["NOMINAL"] for p in PORT_NAMES},
            states,
        )
        _add(
            checks,
            "normal",
            f"family.{family}.zero_false_alarms",
            f"{family} 오탐 0",
            0,
            fam.get("false_alarms") if isinstance(fam, dict) else None,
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


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scenarios = run["scenarios"]
    for key, golden in SCENARIO_CONTRACT.items():
        s = scenarios.get(key)
        if not isinstance(s, dict):
            _add(
                checks, "scenario", f"scenario.{key}.present", f"{key} 존재",
                True, False,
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
                hist.get(reason) == s["trials"] for reason in spec.expected_reasons
            )
            _add(
                checks,
                "scenario",
                f"scenario.{key}.expected_reasons_all_trials",
                f"{key} 기대 사유 전부 200/200 시행에서 관측",
                True,
                all_seen,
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
                f"scenario.{key}.limitation_max_bias",
                f"{key} 최대 값 이탈 2.5 %대",
                2.5,
                round(s["max_value_deviation_pct"], 1),
            )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    _add(checks, "contract", "meta.title", "제목", META_CONTRACT["title"], run["title"])
    _add(
        checks,
        "contract",
        "meta.experiment",
        "실험 경로",
        META_CONTRACT["experiment"],
        run["experiment"],
    )
    _add(
        checks,
        "contract",
        "meta.schema_version",
        "스키마 버전",
        META_CONTRACT["schema_version"],
        run["schema_version"],
    )
    _add(
        checks,
        "contract",
        "meta.base_seed",
        "고정 시드 20261236",
        META_CONTRACT["base_seed"],
        run["base_seed"],
    )
    _add(
        checks,
        "contract",
        "meta.scenario_order",
        "시나리오 순서 13종",
        META_CONTRACT["scenario_order"],
        run["scenario_order"],
    )
    _add(
        checks,
        "contract",
        "meta.thresholds_equal",
        "임계 블록이 계약과 같음",
        THRESHOLD_CONTRACT,
        run["thresholds"],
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
        checks,
        "contract",
        "trace.first_fault",
        "대표 시행 첫 결함(포트 A CRC 오류, 301 ms)",
        TRACE_CONTRACT["first_fault"],
        trace["first_fault"],
    )
    _add(
        checks,
        "contract",
        "trace.first_sup_fault",
        "대표 시행 첫 감독관 결함(분열 판정, 331 ms)",
        TRACE_CONTRACT["first_sup_fault"],
        trace["first_sup_fault"],
    )
    _add(
        checks,
        "contract",
        "trace.event_count",
        "대표 시행 추적 이벤트 수",
        TRACE_CONTRACT["event_count"],
        len(trace["events"]),
    )
    kinds = sorted({ev["kind"] for ev in trace["events"]})
    _add(
        checks,
        "contract",
        "trace.kinds",
        "추적 이벤트 종류",
        TRACE_CONTRACT["kinds"],
        kinds,
    )
    state_events = [
        ev for ev in trace["events"] if ev["kind"] == "state" and ev["port"] == "A"
    ]
    _add(
        checks,
        "contract",
        "trace.port_a_states",
        "포트 A 상태 전이 열(301 WARN → 311 SAFE → 631 NOMINAL)",
        TRACE_CONTRACT["port_a_states"],
        [[ev["t"], ev["detail"]] for ev in state_events],
    )


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vec = run["vectors"]
    rp = vec["replay"]
    _add(
        checks,
        "replay",
        "replay.equal",
        "같은 시드 두 번 실행 결과 동일",
        True,
        rp["equal"],
    )
    _add(
        checks,
        "replay",
        "replay.digest_matches",
        "재현 다이제스트가 골든과 같음",
        REPLAY_CONTRACT["digest"],
        rp["digest_a"],
    )
    _add(
        checks,
        "replay",
        "replay.digest_b_matches",
        "두 번째 실행 다이제스트도 같음",
        REPLAY_CONTRACT["digest"],
        rp["digest_b"],
    )
    _add(
        checks,
        "replay",
        "replay.scenario",
        "재현 대상 시나리오",
        REPLAY_CONTRACT["scenario"],
        rp["scenario"],
    )
    _add(
        checks,
        "replay",
        "replay.seed",
        "재현 시드",
        REPLAY_CONTRACT["seed"],
        rp["seed"],
    )

    scenarios = run["scenarios"]
    order = run["scenario_order"]
    target_keys = [k for k in order if scenarios[k]["detect_expected"]]
    limit_keys = [k for k in order if scenarios[k]["limitation"]]
    totals = run["totals"]
    _add(
        checks,
        "replay",
        "replay.recompute_target_trials",
        "탐지 대상 시행 합 재계산 = 골든",
        REPLAY_CONTRACT["target_trials"],
        sum(scenarios[k]["trials"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_detected",
        "탐지 합 재계산 = 골든",
        REPLAY_CONTRACT["detected"],
        sum(scenarios[k]["detected"] for k in target_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_limitation",
        "한계 탐지 합 재계산 = 0",
        REPLAY_CONTRACT["limitation_detected"],
        sum(scenarios[k]["detected"] for k in limit_keys),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_control",
        "대조 시행 합 재계산 = 합계와 일치",
        totals["control_trials"],
        sum(scenarios[k]["control_trials"] for k in order),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_control_fa",
        "대조 오탐 합 재계산 = 0",
        totals["control_false_alarms"],
        sum(scenarios[k]["control_false_alarms"] for k in order),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_divergent",
        "값 불일치 적용 합 재계산 = 6000",
        totals["divergent_applied"],
        sum(scenarios[k]["unsafe_value_applied"] for k in order),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_queue_overflows",
        "큐 오버플로 합 재계산 = 1038",
        totals["queue_overflows"],
        sum(
            sum(scenarios[k]["queue_overflows"].values()) for k in order
        ),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_resyncs",
        "재동기 합 재계산 = 4200",
        totals["resyncs"],
        sum(
            int(scenarios[k]["resyncs"]["median"]) * scenarios[k]["trials"]
            for k in order
        ),
    )
    _add(
        checks,
        "replay",
        "replay.recompute_tolerated",
        "허용 갭 합 재계산 = 6000",
        totals["tolerated_gaps"],
        sum(
            int(scenarios[k]["tolerated_gaps"]["median"])
            * scenarios[k]["trials"]
            for k in order
        ),
    )
    n_reasons = sum(
        len(scenarios[k]["expected_reasons"]) for k in target_keys
    )
    _add(
        checks,
        "replay",
        "replay.expected_reason_count",
        "탐지 대상 기대 사유 총수",
        REPLAY_CONTRACT["target_reason_count"],
        n_reasons,
    )
    _add(
        checks,
        "replay",
        "replay.normal_false_alarms_from_families",
        "정상 오탐 합 재계산 = 0",
        0,
        sum(f["false_alarms"] for f in run["normal"]["families"].values()),
    )
    _add(
        checks,
        "replay",
        "replay.trace_order",
        "첫 결함이 첫 감독관 결함보다 먼저",
        True,
        vec["trace"]["first_fault"]["t"] < vec["trace"]["first_sup_fault"]["t"],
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
        "### 차량 SW QA #13 — SOME/IP 페이로드 E2E 보호·다중 컨슈머 팬아웃",
        f"팬아웃 결함 주입 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms | 완료 ms | 복구 ms "
        "| 대조 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        s = gate["scenarios"][key]
        fd = s["first_detection_latency_ms"]
        dl = s["detection_latency_ms"]
        rl = s["recovery_latency_ms"]
        fd_text = "—" if fd is None else f"{fd['min']}~{fd['median']}~{fd['max']}"
        dl_text = "—" if dl is None else f"{dl['median']}"
        rl_text = "—" if rl is None else f"{rl['median']}"
        blast = s["blast_radius"]
        blast_text = "—" if blast is None else f"{int(blast['median'])}"
        lines.append(
            f"| {key} | {s['detected']}/{s['trials']} | "
            f"{s['isolated']}·{s['recovered']} | {blast_text} | {fd_text} | "
            f"{dl_text} | {rl_text} | "
            f"{s['control_false_alarms']}/{s['control_trials']} |"
        )
    n = gate["normal"]
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 정상 3갈래 × 200회: 오탐 {n['false_alarms']}/{n['trials']} "
        f"({n['false_positive_rate_pct']} %, Wilson 상한 "
        f"{n['wilson95_upper_pct']} %) · 프레임 {n['frames_published']:,} · "
        f"수용 {n['accepted_total']:,} · 허용 갭 {n['tolerated_drops']:,}"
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
        description="차량 SW QA #13 SOME/IP E2E·팬아웃 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=DEFAULT_TRIALS)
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
        "experiment": "vehicle_sw/someip_e2e_fanout",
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
