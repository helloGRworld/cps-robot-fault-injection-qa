"""차량 SW QA #32 — CAN FD 오류 속박(TEC/REC · BUS_OFF · ESI · 중재) 계약 게이트.

reports/vehicle-sw-canfd32/run.json 을 읽어 상수·프레임 설정·고정 벡터·정상 3갈래·
결함 16종·의도된 한계 1종·같은 시드 대조·총계가 고정 수치와 같은지 검사한다.
하나라도 어긋나면 종료 코드 1.

    python3 experiments/vehicle_sw/canfd_error_state/gate_canfd32.py \\
        --from-json reports/vehicle-sw-canfd32/run.json \\
        --gate-json reports/vehicle-sw-canfd32/gate.json \\
        --txt reports/vehicle-sw-canfd32/gate-run.txt
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

EPISODE = "vehicle-sw-canfd32"
SEED = 20270102
TRIALS = 200

CONST_GOLDEN: dict[str, Any] = {
    "TEC_PASSIVE": 127,
    "REC_PASSIVE": 127,
    "TEC_BUSOFF": 255,
    "TEC_STEP_UP": 8,
    "REC_STEP_UP": 1,
    "REC_STEP_UP_AFTER_FLAG": 8,
    "REC_CLAMP": 127,
    "BUSOFF_RECOVERY_SEQ": 128,
    "BUSOFF_RECOVERY_SEQ_BITS": 11,
    "BUSOFF_RECOVERY_TOTAL_BITS": 1408,
    "BUSOFF_RECOVERY_US": 2816.0,
    "BUSOFF_RECOVERY_127_US": 2794.0,
    "ERROR_FLAG_BITS": 6,
    "NOMINAL_BIT_US": 2.0,
    "DATA_BIT_US": 0.5,
    "CRC_POLY": {"17": "0x1685B", "21": "0x102899"},
    "REASON_PRIORITY": [
        "ERROR_FLAG_POLARITY",
        "BUSOFF_RECOVERY_EARLY",
        "BUSOFF_RECOVERY_LATE",
        "BUSOFF_ENTRY_EARLY",
        "ESI_MISMATCH",
        "CRC_WIDTH_MISMATCH",
        "ARB_ID_MISMATCH",
        "ARB_ORDER_MISMATCH",
    ],
}

FRAME_CFG_GOLDEN: dict[str, dict[str, Any]] = {
    "A210": {"can_id": "0x210", "ext": False, "ide": 0, "base_id": "0x210",
        "ext_id": "0x00000",
             "dlc": 8, "data_len": 8, "brs": 0, "crc_width": 17, "duration_us": 258.0},
    "B232": {"can_id": "0x232", "ext": False, "ide": 0, "base_id": "0x232",
        "ext_id": "0x00000",
             "dlc": 12, "data_len": 24, "brs": 1, "crc_width": 21,
                 "duration_us": 176.5},
    "C_EXT16": {"can_id": "0x08400001", "ext": True, "ide": 1, "base_id": "0x210",
        "ext_id": "0x00001",
                "dlc": 10, "data_len": 16, "brs": 1, "crc_width": 17,
                    "duration_us": 181.5},
    "D_EXT24": {"can_id": "0x08400002", "ext": True, "ide": 1, "base_id": "0x210",
        "ext_id": "0x00002",
                "dlc": 12, "data_len": 24, "brs": 1, "crc_width": 21,
                    "duration_us": 217.5},
    "E_EXT8": {"can_id": "0x08440000", "ext": True, "ide": 1, "base_id": "0x211",
        "ext_id": "0x00000",
               "dlc": 8, "data_len": 8, "brs": 1, "crc_width": 17,
                   "duration_us": 149.0},
    "S211": {"can_id": "0x211", "ext": False, "ide": 0, "base_id": "0x211",
        "ext_id": "0x00000",
             "dlc": 8, "data_len": 8, "brs": 0, "crc_width": 17, "duration_us": 252.0},
}

ARB_GOLDEN: dict[str, dict[str, Any]] = {
    "std_ext_same_base": {"winner": "A", "winner_spec": "A210", "winner_id": "0x210",
                          "loser_id": "0x8400001", "diff_bit": 12, "field": "rrs_ide"},
    "ext_ext_last_bit": {"winner": "A", "winner_spec": "C_EXT16",
        "winner_id": "0x8400001",
                         "loser_id": "0x8400002", "diff_bit": 30, "field": "ext_id"},
    "std_std_last_base": {"winner": "B", "winner_spec": "A210", "winner_id": "0x210",
                          "loser_id": "0x211", "diff_bit": 11, "field": "base_id"},
    "ext_base_diff": {"winner": "A", "winner_spec": "C_EXT16", "winner_id": "0x8400001",
                      "loser_id": "0x8440000", "diff_bit": 11, "field": "base_id"},
}

CRC_WIDTH_GOLDEN: dict[int, tuple[int, int]] = {
    0: (0, 17), 1: (1, 17), 2: (2, 17), 3: (3, 17), 4: (4, 17), 5: (5, 17),
    6: (6, 17), 7: (7, 17), 8: (8, 17), 9: (12, 17), 10: (16, 17),
    11: (20, 21), 12: (24, 21), 13: (32, 21), 14: (48, 21), 15: (64, 21),
}

FRAME_VEC_GOLDEN: dict[str, dict[str, Any]] = {
    "A210": {"crc_hex": "0x019285", "stuff_count": 3, "stuff_count_field": 7,
             "stuff_count_bits": "0101", "bit_count": 129, "duration_us": 258.0,
             "bits_sha256_16": "e5acf8359ad6db63"},
    "B232": {"crc_hex": "0x191C55", "stuff_count": 4, "stuff_count_field": 7,
             "stuff_count_bits": "1100", "bit_count": 263, "duration_us": 176.5,
             "bits_sha256_16": "5097c01fe8fcc17a"},
    "C_EXT16": {"crc_hex": "0x00568E", "stuff_count": 7, "stuff_count_field": 0,
                "stuff_count_bits": "1001", "bit_count": 216, "duration_us": 181.5,
                "bits_sha256_16": "f9d85db77a9a0326"},
    "D_EXT24": {"crc_hex": "0x1FDB42", "stuff_count": 10, "stuff_count_field": 4,
                "stuff_count_bits": "0110", "bit_count": 288, "duration_us": 217.5,
                "bits_sha256_16": "6d8d4447bf21601e"},
    "E_EXT8": {"crc_hex": "0x017F60", "stuff_count": 6, "stuff_count_field": 3,
               "stuff_count_bits": "1010", "bit_count": 151, "duration_us": 149.0,
               "bits_sha256_16": "1c8fcc67dfc49c09"},
}

EXT_VEC_GOLDEN: dict[str, dict[str, Any]] = {
    "ext16_all_ff_esi1": {"crc_hex": "0x005587", "stuff_count": 28,
        "stuff_count_field": 7,
                          "bit_count": 237, "duration_us": 192.0},
    "ext24_all_00": {"crc_hex": "0x15F2AD", "crc_width": 21, "stuff_count": 41,
                     "bit_count": 319, "duration_us": 233.0},
}

TRANS_GOLDEN: dict[str, dict[str, Any]] = {
    "tx_err_16": {"tec": 128, "rec": 0, "mode": "error_passive", "esi": 1,
        "flag": "passive"},
    "tx_err_17": {"tec": 136, "mode": "error_passive", "esi": 1},
    "tx_err_32": {"tec": 256, "bus_off": True, "mode": "bus_off"},
    "decay_128_to_127": {"tec": 127, "mode": "error_active", "esi": 0},
    "decay_160_minus_33": {"tec": 127, "mode": "error_active"},
    "rx_err_127": {"rec": 127, "mode": "error_active"},
    "rx_err_128": {"rec": 128, "mode": "error_passive", "esi": 1},
    "rx_ok_clamp_from_128": {"rec": 127, "mode": "error_active"},
    "rx_err_150": {"rec": 150, "mode": "error_passive"},
    "rx_ok_clamp_from_150": {"rec": 127, "mode": "error_active"},
    "rx_err_after_flag": {"rec": 8, "flag_after_flag": "active"},
}

RECOVERY_GOLDEN: dict[str, Any] = {
    "total_bits": 1408, "total_us": 2816.0, "short_127_bits": 127,
        "short_127_us": 2794.0,
}

NORMAL_GOLDEN: dict[str, dict[str, Any]] = {
    "clean_full": {"frames_total": 20800, "violations_total": 0,
                   "wilson_pct": [0.0, 1.8845]},
    "passive_roundtrip": {
        "frames_total": 111200, "violations_total": 0, "wilson_pct": [0.0, 1.8845],
        "dut_passive_enter_ms": 175.695, "dut_passive_exit_ms": 456.437,
        "ref_passive_enter_ms": 175.695, "ref_passive_exit_ms": 456.437,
    },
    "busoff_recovery": {
        "frames_total": 113000, "violations_total": 0, "wilson_pct": [0.0, 1.8845],
        "dut_busoff_entry_ms": 255.752, "dut_recovery_delay_us": 2816.0,
        "dut_recovery_ms": 703.391, "dut_passive_enter_ms": 175.695,
    },
}

SCENARIO_GOLDEN: dict[str, dict[str, Any]] = {
    "ack_error_uncounted": {
        "stimulus": "ack_burst20", "fault": "ack_error_uncounted", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 111200,
            "violations_total": 8200,
        "primary_counts": {"ERROR_FLAG_POLARITY": 800, "ESI_MISMATCH": 7400},
        "reason_counts": {"ERROR_FLAG_POLARITY": 800, "ESI_MISMATCH": 7400},
        "first_median": 180.469, "expected_median": 180.469, "max_tec": 160,
            "max_rec": 0,
    },
    "tec_step_1": {
        "stimulus": "tx_burst20", "fault": "tec_step_1", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 111200,
            "violations_total": 8200,
        "primary_counts": {"ERROR_FLAG_POLARITY": 800, "ESI_MISMATCH": 7400},
        "reason_counts": {"ERROR_FLAG_POLARITY": 800, "ESI_MISMATCH": 7400},
        "first_median": 180.469, "expected_median": 180.469, "max_tec": 160,
            "max_rec": 0,
    },
    "tec_no_decay": {
        "stimulus": "tx_burst20", "fault": "tec_no_decay", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 111200,
            "violations_total": 38600,
        "primary_counts": {"ESI_MISMATCH": 38600},
            "reason_counts": {"ESI_MISMATCH": 38600},
        "first_median": 464.423, "expected_median": 464.423, "max_tec": 160,
            "max_rec": 0,
    },
    "passive_entry_at_127": {
        "stimulus": "tx_burst20", "fault": "passive_entry_at_127", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 111200,
            "violations_total": 200,
        "primary_counts": {"ESI_MISMATCH": 200}, "reason_counts": {"ESI_MISMATCH": 200},
        "first_median": 464.423, "expected_median": 464.423, "max_tec": 160,
            "max_rec": 0,
    },
    "rec_step_8": {
        "stimulus": "rx_burst", "fault": "rec_step_8", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 121000,
            "violations_total": 4400,
        "primary_counts": {"ESI_MISMATCH": 4400},
            "reason_counts": {"ESI_MISMATCH": 4400},
        "first_median": 135.418, "expected_median": 135.418, "max_tec": 0,
            "max_rec": 1200,
    },
    "passive_exit_ignores_rec": {
        "stimulus": "rx_burst", "fault": "passive_exit_ignores_rec", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 121000,
            "violations_total": 1000,
        "primary_counts": {"ESI_MISMATCH": 1000},
            "reason_counts": {"ESI_MISMATCH": 1000},
        "first_median": 355.452, "expected_median": 355.452, "max_tec": 0,
            "max_rec": 150,
    },
    "error_flag_passive_active": {
        "stimulus": "tx_burst20", "fault": "error_flag_passive_active",
            "target": "A210",
        "expect_primary": "ERROR_FLAG_POLARITY", "frames_total": 111200,
        "violations_total": 800, "primary_counts": {"ERROR_FLAG_POLARITY": 800},
        "reason_counts": {"ERROR_FLAG_POLARITY": 800},
        "first_median": 180.727, "expected_median": 180.727, "max_tec": 160,
            "max_rec": 0,
    },
    "busoff_at_255": {
        "stimulus": "mixed255", "fault": "busoff_at_255", "target": "A210",
        "expect_primary": "BUSOFF_ENTRY_EARLY", "frames_total": 138300,
        "violations_total": 26200,
        "primary_counts": {"BUSOFF_ENTRY_EARLY": 400, "ESI_MISMATCH": 25800},
        "reason_counts": {"BUSOFF_ENTRY_EARLY": 400, "ESI_MISMATCH": 25800},
        "first_median": 260.683, "expected_median": 260.683, "max_tec": 255,
            "max_rec": 0,
    },
    "busoff_no_recovery": {
        "stimulus": "busoff_recovery", "fault": "busoff_no_recovery", "target": "A210",
        "expect_primary": "BUSOFF_RECOVERY_LATE", "frames_total": 60800,
        "violations_total": 52000, "primary_counts": {"BUSOFF_RECOVERY_LATE": 52000},
        "reason_counts": {"BUSOFF_RECOVERY_LATE": 52000},
        "first_median": 705.514, "expected_median": 705.514, "max_tec": 256,
            "max_rec": 0,
    },
    "busoff_recovery_127": {
        "stimulus": "busoff_recovery", "fault": "busoff_recovery_127", "target": "A210",
        "expect_primary": "BUSOFF_RECOVERY_EARLY", "frames_total": 113000,
        "violations_total": 200, "primary_counts": {"BUSOFF_RECOVERY_EARLY": 200},
        "reason_counts": {"BUSOFF_RECOVERY_EARLY": 200},
        "first_median": 703.369, "expected_median": 703.369, "max_tec": 256,
            "max_rec": 0,
    },
    "busoff_recovery_no_restart": {
        "stimulus": "busoff_recovery", "fault": "busoff_recovery_no_restart",
            "target": "A210",
        "expect_primary": "BUSOFF_RECOVERY_EARLY", "frames_total": 130800,
        "violations_total": 200, "primary_counts": {"BUSOFF_RECOVERY_EARLY": 200},
        "reason_counts": {"BUSOFF_RECOVERY_EARLY": 200},
        "first_median": 258.913, "expected_median": 258.913, "max_tec": 256,
            "max_rec": 0,
    },
    "busoff_no_reset": {
        "stimulus": "busoff_recovery", "fault": "busoff_no_reset", "target": "A210",
        "expect_primary": "ESI_MISMATCH", "frames_total": 113000,
            "violations_total": 26000,
        "primary_counts": {"ESI_MISMATCH": 26000},
            "reason_counts": {"ESI_MISMATCH": 26000},
        "first_median": 703.391, "expected_median": 703.391, "max_tec": 256,
            "max_rec": 0,
    },
    "ide_ignored": {
        "stimulus": "clean_full", "fault": "ide_ignored", "target": "C_EXT16",
        "expect_primary": "ARB_ID_MISMATCH", "frames_total": 20800,
            "violations_total": 2600,
        "primary_counts": {"ARB_ID_MISMATCH": 2600},
            "reason_counts": {"ARB_ID_MISMATCH": 2600},
        "first_median": 8.454, "expected_median": 8.454, "max_tec": 0, "max_rec": 0,
    },
    "ext_id_truncated": {
        "stimulus": "clean_full", "fault": "ext_id_truncated", "target": "D_EXT24",
        "expect_primary": "ARB_ORDER_MISMATCH", "frames_total": 20800,
        "violations_total": 200, "primary_counts": {"ARB_ORDER_MISMATCH": 200},
        "reason_counts": {"ARB_ORDER_MISMATCH": 200},
        "first_median": 40.478, "expected_median": 40.478, "max_tec": 0, "max_rec": 0,
    },
    "crc_fixed17_long": {
        "stimulus": "clean_full", "fault": "crc_fixed17_long", "target": "B232",
        "expect_primary": "CRC_WIDTH_MISMATCH", "frames_total": 20800,
        "violations_total": 1000, "primary_counts": {"CRC_WIDTH_MISMATCH": 1000},
        "reason_counts": {"CRC_WIDTH_MISMATCH": 1000},
        "first_median": 2.436, "expected_median": 2.436, "max_tec": 0, "max_rec": 0,
    },
    "crc_fixed21_short": {
        "stimulus": "clean_full", "fault": "crc_fixed21_short", "target": "A210",
        "expect_primary": "CRC_WIDTH_MISMATCH", "frames_total": 20800,
        "violations_total": 2800, "primary_counts": {"CRC_WIDTH_MISMATCH": 2800},
        "reason_counts": {"CRC_WIDTH_MISMATCH": 2800},
        "first_median": 5.429, "expected_median": 5.429, "max_tec": 0, "max_rec": 0,
    },
}

LIMIT_GOLDEN: dict[str, Any] = {
    "key": "rec_step_2_hidden", "stimulus": "rx_burst60", "fault": "rec_step_2",
    "attempts": 200, "detected": 0, "detection_pct": 0.0, "wilson_pct": [0.0, 1.8845],
    "frames_total": 108400, "violations_total": 0, "max_tec": 0, "max_rec": 120,
    "primary_counts": {}, "reason_counts": {},
}

CONTROL_GOLDEN: dict[str, Any] = {
    "runs": 3400, "violations": 0, "detected": 0, "scenarios": 17,
        "trials_per_scenario": 200,
}

TOTALS_GOLDEN: dict[str, Any] = {
    "normal_branches": 3,
    "normal_attempts": 600,
    "normal_frames": 245000,
    "normal_violations": 0,
    "scenario_count": 16,
    "scenario_attempts": 3200,
    "scenario_detected": 3200,
    "scenario_violations": 172600,
    "scenario_frames": 1437100,
    "limit_attempts": 200,
    "limit_detected": 0,
    "limit_violations": 0,
    "control_runs": 3400,
    "control_violations": 0,
    "total_runs": 7400,
    "total_violations": 172600,
}


@dataclass
class Check:
    group: str
    name: str
    ok: bool
    detail: str = ""


class Checker:
    """그룹별 계약 검사 수집기."""

    def __init__(self) -> None:
        self.checks: list[Check] = []

    def eq(self, group: str, name: str, actual: Any, expected: Any) -> bool:
        ok = bool(actual == expected)
        detail = "" if ok else f"actual={actual!r} expected={expected!r}"
        self.checks.append(Check(group, name, ok, detail))
        return ok

    def truth(self, group: str, name: str, cond: bool, detail: str = "") -> bool:
        self.checks.append(Check(group, name, bool(cond), "" if cond else detail))
        return bool(cond)

    def group_summary(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for c in self.checks:
            slot = out.setdefault(c.group, [0, 0])
            slot[0] += 1
            if c.ok:
                slot[1] += 1
        return out


def _median(stats: dict[str, Any] | None) -> float | None:
    return None if not stats else stats.get("median")


def run_gate(run: dict[str, Any]) -> Checker:
    chk = Checker()
    meta = run.get("meta", {})
    chk.eq("setup", "episode", meta.get("episode"), EPISODE)
    chk.eq("setup", "base_seed", meta.get("base_seed"), SEED)
    chk.eq("setup", "trials", meta.get("trials"), TRIALS)

    constants = run.get("constants", {})
    for key, expected in CONST_GOLDEN.items():
        chk.eq("setup", f"const:{key}", constants.get(key), expected)

    configs = run.get("configs", {})
    chk.eq("setup", "config:t_end_ms", configs.get("t_end_ms"), 2000.0)
    chk.eq("setup", "config:jitter_us", configs.get("jitter_us"), 900)
    chk.eq("setup", "config:fault_window_ms", configs.get("fault_window_ms"), [0.0,
        100.0])
    chk.eq("setup", "config:quiet_ms", configs.get("quiet_ms"), 700.0)
    chk.eq("setup", "config:contention_ms", configs.get("contention_ms"), [20.0, 40.0,
        60.0, 80.0])
    chk.eq("setup", "config:contention_pairs_count",
        len(configs.get("contention_pairs", [])), 4)
    chk.eq("setup", "config:frames_count", len(configs.get("frames", [])), 6)
    chk.eq("setup", "config:normal_branches_count", len(configs.get("normal_branches",
        [])), 3)
    chk.eq("setup", "config:scenarios_count", len(configs.get("scenarios", [])), 16)
    frames_cfg = {f["name"]: f for f in configs.get("frames", [])}
    chk.eq("setup", "config:frame_names", sorted(frames_cfg), sorted(FRAME_CFG_GOLDEN))
    for name, golden in FRAME_CFG_GOLDEN.items():
        got = frames_cfg.get(name, {})
        for field, expected in golden.items():
            chk.eq("setup", f"frame:{name}:{field}", got.get(field), expected)

    # --- 고정 벡터 ---------------------------------------------------------
    vectors = run.get("fixed_vectors", {})
    arb = vectors.get("arbitration", {})
    chk.eq("vectors", "arb:pairs", sorted(arb), sorted(ARB_GOLDEN))
    for key, golden in ARB_GOLDEN.items():
        got = arb.get(key, {})
        for field, expected in golden.items():
            chk.eq("vectors", f"arb:{key}:{field}", got.get(field), expected)

    widths = vectors.get("crc_width_by_dlc", [])
    chk.eq("vectors", "crc_width:count", len(widths), 16)
    for row in widths:
        dlc = row.get("dlc")
        expected = CRC_WIDTH_GOLDEN.get(dlc)
        chk.eq("vectors", f"crc_width:{dlc}:len", row.get("len"),
            expected[0] if expected else None)
        chk.eq("vectors", f"crc_width:{dlc}:width", row.get("width"),
            expected[1] if expected else None)

    frames = vectors.get("frames", {})
    chk.eq("vectors", "frames:names", sorted(frames), sorted(FRAME_VEC_GOLDEN))
    for name, golden in FRAME_VEC_GOLDEN.items():
        got = frames.get(name, {})
        for field, expected in golden.items():
            chk.eq("vectors", f"frame:{name}:{field}", got.get(field), expected)
    chk.eq("vectors", "frame:A210:ide", frames.get("A210", {}).get("ide"), 0)
    chk.eq("vectors", "frame:C_EXT16:ide", frames.get("C_EXT16", {}).get("ide"), 1)
    chk.eq("vectors", "frame:D_EXT24:ide", frames.get("D_EXT24", {}).get("ide"), 1)
    chk.eq("vectors", "frame:E_EXT8:ide", frames.get("E_EXT8", {}).get("ide"), 1)

    ext_vecs = {k: vectors.get(k, {}) for k in EXT_VEC_GOLDEN}
    for key, golden in EXT_VEC_GOLDEN.items():
        for field, expected in golden.items():
            chk.eq("vectors", f"vec:{key}:{field}", ext_vecs[key].get(field), expected)

    trans = vectors.get("transitions", {})
    chk.eq("vectors", "trans:keys", sorted(trans), sorted(TRANS_GOLDEN))
    for key, golden in TRANS_GOLDEN.items():
        got = trans.get(key, {})
        for field, expected in golden.items():
            chk.eq("vectors", f"trans:{key}:{field}", got.get(field), expected)

    recovery = vectors.get("recovery", {})
    for field, expected in RECOVERY_GOLDEN.items():
        chk.eq("vectors", f"recovery:{field}", recovery.get(field), expected)

    # --- 정상 3갈래 --------------------------------------------------------
    normal = run.get("normal", {})
    chk.eq("normal", "branches", sorted(normal), sorted(NORMAL_GOLDEN))
    for branch, golden in NORMAL_GOLDEN.items():
        got = normal.get(branch, {})
        chk.eq("normal", f"{branch}:attempts", got.get("attempts"), TRIALS)
        chk.eq("normal", f"{branch}:detected", got.get("detected"), 0)
        chk.eq("normal", f"{branch}:with_violation", got.get("with_violation"), 0)
        for field, expected in golden.items():
            if field in ("dut_passive_enter_ms", "dut_passive_exit_ms",
                         "ref_passive_enter_ms", "ref_passive_exit_ms",
                         "dut_busoff_entry_ms", "dut_recovery_delay_us",
                             "dut_recovery_ms"):
                chk.eq("normal", f"{branch}:{field}",
                    _median(got.get("transition_stats", {}).get(field)), expected)
            else:
                chk.eq("normal", f"{branch}:{field}", got.get(field), expected)
    chk.truth(
        "normal", "normal:zero_violations",
        run.get("totals", {}).get("normal_violations") == 0,
        f"normal_violations={run.get('totals', {}).get('normal_violations')}",
    )

    # --- 결함 16종 ---------------------------------------------------------
    scenarios = run.get("scenarios", {})
    chk.eq("scenarios", "keys", sorted(scenarios), sorted(SCENARIO_GOLDEN))
    for key, golden in SCENARIO_GOLDEN.items():
        got = scenarios.get(key, {})
        for field in ("stimulus", "fault", "target", "expect_primary"):
            chk.eq("scenarios", f"{key}:{field}", got.get(field), golden[field])
        chk.eq("scenarios", f"{key}:attempts", got.get("attempts"), TRIALS)
        chk.eq("scenarios", f"{key}:detected", got.get("detected"), TRIALS)
        chk.eq("scenarios", f"{key}:detection_pct", got.get("detection_pct"), 100.0)
        chk.eq("scenarios", f"{key}:wilson_pct", got.get("wilson_pct"), [98.1155,
            100.0])
        chk.eq("scenarios", f"{key}:with_violation", got.get("with_violation"), TRIALS)
        chk.eq("scenarios", f"{key}:frames_total", got.get("frames_total"),
            golden["frames_total"])
        chk.eq("scenarios", f"{key}:violations_total", got.get("violations_total"),
            golden["violations_total"])
        chk.eq("scenarios", f"{key}:primary_counts", got.get("primary_counts"),
            golden["primary_counts"])
        chk.eq("scenarios", f"{key}:reason_counts", got.get("reason_counts"),
            golden["reason_counts"])
        chk.eq("scenarios", f"{key}:first_median", _median(got.get("first_ms")),
            golden["first_median"])
        chk.eq("scenarios", f"{key}:expected_median", _median(got.get("expected_ms")),
            golden["expected_median"])
        chk.eq("scenarios", f"{key}:max_tec", got.get("max_tec"), golden["max_tec"])
        chk.eq("scenarios", f"{key}:max_rec", got.get("max_rec"), golden["max_rec"])

    # --- 의도된 한계 1종 ----------------------------------------------------
    limit = run.get("limit", {})
    for field, expected in LIMIT_GOLDEN.items():
        chk.eq("limit", f"limit:{field}", limit.get(field), expected)
    chk.eq("limit", "limit:first_ms", limit.get("first_ms"), None)
    chk.eq("limit", "limit:expected_ms", limit.get("expected_ms"), None)

    # --- 같은 시드 대조 -----------------------------------------------------
    control = run.get("control", {})
    for field, expected in CONTROL_GOLDEN.items():
        chk.eq("control", f"control:{field}", control.get(field), expected)

    # --- 총계 --------------------------------------------------------------
    totals = run.get("totals", {})
    for field, expected in TOTALS_GOLDEN.items():
        chk.eq("totals", f"totals:{field}", totals.get(field), expected)
    chk.eq(
        "totals", "totals:scenario_sum",
        sum(v.get("violations_total", 0) for v in scenarios.values()),
        TOTALS_GOLDEN["scenario_violations"],
    )
    chk.eq(
        "totals", "totals:detected_sum",
        sum(v.get("detected", 0) for v in scenarios.values()),
        TOTALS_GOLDEN["scenario_detected"],
    )
    return chk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="차량 SW QA #32 수치 계약 게이트")
    parser.add_argument("--from-json", dest="run_json", required=True,
        help="run.json 경로")
    parser.add_argument("--gate-json", dest="gate_json", default="",
        help="gate.json 출력 경로")
    parser.add_argument(
        "--txt", dest="txt_path", default="", help="요약 텍스트 출력 경로"
    )
    args = parser.parse_args(argv)

    run = json.loads(Path(args.run_json).read_text(encoding="utf-8"))
    chk = run_gate(run)
    summary = chk.group_summary()
    total = len(chk.checks)
    passed = sum(1 for c in chk.checks if c.ok)
    failed = [c for c in chk.checks if not c.ok]

    lines: list[str] = []
    verdict = "GREEN" if not failed else "RED"
    lines.append(f"### 차량 SW QA #32 수치 계약 게이트 — {verdict}")
    lines.append("")
    lines.append("| 그룹 | 검사 | 통과 |")
    lines.append("|---|---|---|")
    for group, (count, ok_count) in summary.items():
        lines.append(f"| {group} | {count} | {ok_count} |")
    lines.append("")
    lines.append(f"- 합계 **{passed}/{total}** {'PASS' if not failed else 'FAIL'}")
    for c in failed[:20]:
        lines.append(f"- FAIL [{c.group}] {c.name} — {c.detail}")
    text = "\n".join(lines) + "\n"
    print(text)

    gate = {
        "episode": EPISODE,
        "total": total,
        "passed": passed,
        "failed": len(failed),
        "green": not failed,
        "groups": {g: {"total": c, "passed": o} for g, (c, o) in summary.items()},
        "failures": [{"group": c.group, "name": c.name,
            "detail": c.detail} for c in failed],
    }
    if args.gate_json:
        out = Path(args.gate_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    if args.txt_path:
        out = Path(args.txt_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
