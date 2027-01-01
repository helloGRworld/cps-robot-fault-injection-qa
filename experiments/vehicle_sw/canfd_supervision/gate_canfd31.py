"""차량 SW QA #31 — CAN FD 프레임 감독 결함 주입 수치 계약 게이트.

reports/vehicle-sw-canfd31/run.json 을 읽어 설정·고정 벡터·정상 3갈래·결함 15종·
의도된 한계 1종·같은 시드 대조·총계가 고정 수치와 같은지 검사한다. 하나라도 어긋나면
종료 코드 1.

    python3 experiments/vehicle_sw/canfd_supervision/gate_canfd31.py \\
        --from-json reports/vehicle-sw-canfd31/run.json \\
        --gate-json reports/vehicle-sw-canfd31/gate.json \\
        --txt reports/vehicle-sw-canfd31/gate-run.txt
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.canfd_supervision import canfd_frame_model as MD

EPISODE = "vehicle-sw-canfd31"
SEED = 20270102
TRIALS = 200

CFG_GOLDEN: dict[str, dict[str, Any]] = {
    "M210": {
        "can_id": "0x210", "node": "A", "period_ms": 50, "payload_len": 8,
        "dlc": 8, "data_len": 8, "pad_len": 0, "brs": 0, "crc_width": 17,
        "max_frame_us": 400.0, "offsets_ms": [0, 50],
    },
    "M221": {
        "can_id": "0x221", "node": "A", "period_ms": 100, "payload_len": 13,
        "dlc": 10, "data_len": 16, "pad_len": 3, "brs": 1, "crc_width": 17,
        "max_frame_us": 220.0, "offsets_ms": [10],
    },
    "M232": {
        "can_id": "0x232", "node": "B", "period_ms": 100, "payload_len": 24,
        "dlc": 12, "data_len": 24, "pad_len": 0, "brs": 1, "crc_width": 21,
        "max_frame_us": 260.0, "offsets_ms": [30],
    },
    "M243": {
        "can_id": "0x243", "node": "B", "period_ms": 100, "payload_len": 30,
        "dlc": 13, "data_len": 32, "pad_len": 2, "brs": 1, "crc_width": 21,
        "max_frame_us": 300.0, "offsets_ms": [70],
    },
}

VECTOR_GOLDEN: dict[str, dict[str, Any]] = {
    "M210": {
        "crc_hex": "0x1034C", "stuff_count": 4, "stuff_count_mod8": 4,
        "stuff_count_bits": "1100", "stuff_count_field": 4, "bit_count": 130,
        "duration_us": 260.0, "bits_sha256_16": "c5c8cce7cf907596",
    },
    "M221": {
        "crc_hex": "0x06BEF", "stuff_count": 2, "stuff_count_mod8": 2,
        "stuff_count_bits": "0110", "stuff_count_field": 2, "bit_count": 192,
        "duration_us": 141.0, "bits_sha256_16": "70038d18c3c8b722",
    },
    "M232": {
        "crc_hex": "0x138EC9", "stuff_count": 7, "stuff_count_mod8": 7,
        "stuff_count_bits": "1001", "stuff_count_field": 7, "bit_count": 266,
        "duration_us": 178.0, "bits_sha256_16": "4bb1bf29197b1f18",
    },
    "M243": {
        "crc_hex": "0x1ED111", "stuff_count": 9, "stuff_count_mod8": 1,
        "stuff_count_bits": "0011", "stuff_count_field": 1, "bit_count": 332,
        "duration_us": 211.0, "bits_sha256_16": "e1620a1d5678eb34",
    },
}

NORMAL_GOLDEN: dict[str, dict[str, Any]] = {
    "full_cycle": {"frames": 24000, "wilson_pct": [0.0, 1.8845]},
    "crc17_boundary": {"frames": 14400, "wilson_pct": [0.0, 1.8845]},
    "crc21_padding": {"frames": 9600, "wilson_pct": [0.0, 1.8845]},
    "total": {"runs": 600, "frames": 48000, "false_alarm_runs": 0,
              "wilson_pct": [0.0, 0.6362]},
}

SCENARIO_GOLDEN: dict[str, dict[str, Any]] = {
    "crc17_corrupt": {
        "group": "crc", "target": "0x221", "primary": "CRC_MISMATCH",
        "first_med": 610.577, "exp_med": 610.577, "rec_med": 1920.608,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"CRC_MISMATCH": 2200}, "max_tec": 68,
    },
    "crc21_corrupt": {
        "group": "crc", "target": "0x232", "primary": "CRC_MISMATCH",
        "first_med": 630.638, "exp_med": 630.638, "rec_med": 1931.032,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"CRC_MISMATCH": 2200}, "max_tec": 78,
    },
    "crc_poly_wrong": {
        "group": "crc", "target": "0x232", "primary": "CRC_MISMATCH",
        "first_med": 630.635, "exp_med": 630.635, "rec_med": 1950.356,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"CRC_MISMATCH": 2200}, "max_tec": 78,
    },
    "crc_width_short": {
        "group": "crc", "target": "0x232", "primary": "FORM_ERROR",
        "first_med": 630.58, "exp_med": 630.58, "rec_med": 1931.049,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"CRC_MISMATCH": 2200, "FIXED_STUFF_ERROR": 2200,
                    "FORM_ERROR": 2200},
        "max_tec": 78,
    },
    "stuff_count_off": {
        "group": "stuffing", "target": "0x221",
        "primary": "STUFF_COUNT_MISMATCH",
        "first_med": 610.666, "exp_med": 610.666, "rec_med": 1911.026,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"STUFF_COUNT_MISMATCH": 2200}, "max_tec": 68,
    },
    "stuff_count_parity": {
        "group": "stuffing", "target": "0x232",
        "primary": "STUFF_PARITY_ERROR",
        "first_med": 630.6, "exp_med": 630.6, "rec_med": 1950.349,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"STUFF_COUNT_MISMATCH": 2200, "STUFF_PARITY_ERROR": 2200},
        "max_tec": 78,
    },
    "stuff_bit_wrong": {
        "group": "stuffing", "target": "0x243", "primary": "STUFF_ERROR",
        "first_med": 671.13, "exp_med": 671.13, "rec_med": 2000.718,
        "violations": 2227, "prim_expected": 2200,
        "reasons": {"COUNTER_ERROR": 316, "CRC_MISMATCH": 2200,
                    "FORM_ERROR": 2200, "FRAME_TOO_LONG": 2200,
                    "PADDING_ERROR": 2200, "STUFF_COUNT_MISMATCH": 2200,
                    "STUFF_ERROR": 2200},
        "max_tec": 78,
    },
    "fixed_stuff_flip": {
        "group": "stuffing", "target": "0x221", "primary": "FIXED_STUFF_ERROR",
        "first_med": 610.548, "exp_med": 610.548, "rec_med": 1911.006,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"FIXED_STUFF_ERROR": 2200}, "max_tec": 68,
    },
    "brs_lost": {
        "group": "control", "target": "0x243", "primary": "BRS_MISMATCH",
        "first_med": 671.083, "exp_med": 671.083, "rec_med": 2000.623,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"BRS_MISMATCH": 2200, "FRAME_TOO_LONG": 2200}, "max_tec": 0,
    },
    "brs_unexpected": {
        "group": "control", "target": "0x210", "primary": "BRS_MISMATCH",
        "first_med": 600.624, "exp_med": 600.624, "rec_med": 1951.077,
        "violations": 4400, "prim_expected": 4400,
        "reasons": {"BRS_MISMATCH": 4400}, "max_tec": 0,
    },
    "esi_missed_passive": {
        "group": "control", "target": "0x232", "primary": "ESI_MISMATCH",
        "first_med": 630.668, "exp_med": 1430.659, "rec_med": 1971.086,
        "violations": 4400, "prim_expected": 600,
        "reasons": {"CRC_MISMATCH": 3800, "ESI_MISMATCH": 600}, "max_tec": 149,
    },
    "esi_false_passive": {
        "group": "control", "target": "0x210", "primary": "ESI_MISMATCH",
        "first_med": 600.748, "exp_med": 600.748, "rec_med": 1951.133,
        "violations": 4400, "prim_expected": 4400,
        "reasons": {"ESI_MISMATCH": 4400}, "max_tec": 0,
    },
    "dlc_understate": {
        "group": "length", "target": "0x243", "primary": "DLC_MISMATCH",
        "first_med": 670.656, "exp_med": 670.656, "rec_med": 1971.075,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"DLC_MISMATCH": 2200}, "max_tec": 0,
    },
    "padding_byte_wrong": {
        "group": "length", "target": "0x221", "primary": "PADDING_ERROR",
        "first_med": 610.5, "exp_med": 610.5, "rec_med": 1930.292,
        "violations": 2200, "prim_expected": 2200,
        "reasons": {"PADDING_ERROR": 2200}, "max_tec": 0,
    },
    "counter_stuck": {
        "group": "length", "target": "0x232", "primary": "COUNTER_ERROR",
        "first_med": 630.567, "exp_med": 630.567, "rec_med": 2050.318,
        "violations": 2400, "prim_expected": 2400,
        "reasons": {"COUNTER_ERROR": 2400}, "max_tec": 0,
    },
}

LIMIT_GOLDEN: dict[str, Any] = {
    "payload_out_of_range": {
        "target": "0x243", "violations": 0, "wilson_pct": [0.0, 1.8845],
        "reasons": {},
    },
}

TOTALS_GOLDEN: dict[str, Any] = {
    "fault_scenarios": 15, "limit_scenarios": 1, "fault_attempts": 3000,
    "fault_detected": 3000, "fault_detection_pct": 100.0,
    "fault_wilson_pct": [99.8721, 100.0], "limit_attempts": 200,
    "limit_detected": 0, "limit_wilson_pct": [0.0, 1.8845],
    "normal_runs": 600, "normal_frames": 48000, "normal_false_alarms": 0,
    "normal_wilson_pct": [0.0, 0.6362], "control_attempts": 3200,
    "control_violations": 0, "control_wilson_pct": [0.0, 0.1199],
    "scenario_runs": 3200,
}

DLC_GOLDEN = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]
PRIORITY_GOLDEN = [
    "STUFF_ERROR", "FORM_ERROR", "FIXED_STUFF_ERROR", "STUFF_PARITY_ERROR",
    "STUFF_COUNT_MISMATCH", "CRC_MISMATCH", "ESI_MISMATCH", "BRS_MISMATCH",
    "DLC_MISMATCH", "PADDING_ERROR", "COUNTER_ERROR", "FRAME_TOO_LONG",
    "UNKNOWN_ID",
]


@dataclass(frozen=True)
class Check:
    """게이트 검사 1건."""

    section: str
    name: str
    ok: bool
    expected: Any
    actual: Any


class Checker:
    """검사 결과를 모으는 수집기."""

    def __init__(self) -> None:
        self.checks: list[Check] = []

    def eq(self, section: str, name: str, actual: Any, expected: Any) -> None:
        self.checks.append(Check(section, name, actual == expected, expected, actual))

    def near(
        self, section: str, name: str, actual: Any, expected: float, tol: float
    ) -> None:
        ok = isinstance(actual, (int, float)) and abs(float(actual) - expected) <= tol
        self.checks.append(Check(section, name, ok, expected, actual))

    def true(self, section: str, name: str, cond: bool, detail: Any = "") -> None:
        self.checks.append(Check(section, name, bool(cond), True, detail))


def _external_vector() -> dict[str, Any]:
    """공개 참조 벡터 — ID 0x5AA · 8바이트 0xFF · BRS=1 · CRC-17 (0x6BD)."""
    cfg = MD.MessageConfig("EXT", 0x5AA, "A", 10, (0,), 8, 8, 1, 17, 400.0)
    bits = MD.encode_frame(cfg, [0xFF] * 8, esi=0)
    parsed = MD.parse_frame(bits)
    sc = MD.stuff_count_bits(parsed.stuff_count_actual)
    header = MD.logical_header(0x5AA, 1, 0, 8)
    logical = header + MD.bytes_to_bits([0xFF] * 8)
    stuffed, _ = MD.stuff_bits(logical)
    return {
        "crc_hex": f"0x{parsed.crc_received:03X}",
        "stuff_count": parsed.stuff_count_actual,
        "stuff_count_bits": "".join(str(b) for b in sc),
        "stuffed_bits": len(stuffed),
        "bit_count": parsed.bit_count,
        "crc_width": parsed.crc_width,
        "ok": parsed.stuff_ok
        and parsed.form_ok
        and parsed.fsb_ok
        and parsed.parity_ok
        and parsed.stuff_count_ok
        and parsed.crc_ok,
    }


def _check_setup(c: Checker, run: dict[str, Any]) -> None:
    meta = run.get("meta", {})
    c.eq("setup", "episode", meta.get("episode"), EPISODE)
    c.eq("setup", "seed", meta.get("seed"), SEED)
    c.eq("setup", "trials", meta.get("trials"), TRIALS)
    c.eq("setup", "normal_trials", meta.get("normal_trials"), TRIALS)
    c.eq("setup", "tick_ms", meta.get("tick_ms"), 100)
    c.eq("setup", "n_ticks", meta.get("n_ticks"), 24)
    c.eq("setup", "fault_start_tick", meta.get("fault_start_tick"), 6)
    c.eq("setup", "fault_end_tick", meta.get("fault_end_tick"), 17)
    c.eq("setup", "reset_tick", meta.get("reset_tick"), 18)
    c.eq("setup", "latch_ms", meta.get("latch_ms"), 300.0)
    c.eq("setup", "fault_start_ms", meta.get("fault_start_ms"), 600)
    c.true("setup", "elapsed_s>0", (meta.get("elapsed_s") or 0) > 0,
           meta.get("elapsed_s"))
    c.true("setup", "machine_x86_64", meta.get("machine") == "x86_64",
           meta.get("machine"))
    c.true("setup", "python_3_12", str(meta.get("python", "")).startswith("3.12"),
           meta.get("python"))
    const = run.get("constants", {})
    c.eq("setup", "dlc_to_len", const.get("dlc_to_len"), DLC_GOLDEN)
    c.eq("setup", "crc_poly_17", const.get("crc_poly", {}).get("17"), 0x1685B)
    c.eq("setup", "crc_poly_21", const.get("crc_poly", {}).get("21"), 0x102899)
    c.eq("setup", "crc_init_17", const.get("crc_init", {}).get("17"), 0x10000)
    c.eq("setup", "crc_init_21", const.get("crc_init", {}).get("21"), 0x100000)
    c.eq("setup", "pad_byte", const.get("pad_byte"), 0xAA)
    c.eq("setup", "nominal_bit_us", const.get("nominal_bit_us"), 2.0)
    c.eq("setup", "data_bit_us", const.get("data_bit_us"), 0.5)
    c.eq("setup", "tail_bits", const.get("tail_bits"), "1011111111111")
    c.eq("setup", "error_passive_tec", const.get("error_passive_tec"), 127)
    c.eq("setup", "tec_step_up", const.get("tec_step_up"), 8)
    c.eq("setup", "reason_priority", const.get("reason_priority"),
         PRIORITY_GOLDEN)
    configs = {cfg["name"]: cfg for cfg in run.get("configs", [])}
    c.eq("setup", "config_count", len(configs), 4)
    for name, gold in CFG_GOLDEN.items():
        got = configs.get(name, {})
        for field, expected in gold.items():
            c.eq("setup", f"cfg.{name}.{field}", got.get(field), expected)
    normal_gold = NORMAL_GOLDEN
    for branch in ("full_cycle", "crc17_boundary", "crc21_padding"):
        agg = run.get("normal", {}).get(branch, {})
        c.eq("setup", f"normal.{branch}.attempts", agg.get("attempts"), TRIALS)
        c.eq("setup", f"normal.{branch}.frames", agg.get("frames"),
             normal_gold[branch]["frames"])
        c.eq("setup", f"normal.{branch}.false_alarm_runs",
             agg.get("false_alarm_runs"), 0)
        c.eq("setup", f"normal.{branch}.wilson",
             agg.get("wilson_pct"), normal_gold[branch]["wilson_pct"])


def _check_vectors(c: Checker, run: dict[str, Any]) -> None:
    vectors = run.get("fixed_vectors", {})
    for name, gold in VECTOR_GOLDEN.items():
        got = vectors.get(name, {})
        for field, expected in gold.items():
            c.eq("vectors", f"{name}.{field}", got.get(field), expected)
        c.eq("vectors", f"{name}.crc_self_check", got.get("crc_hex"),
             got.get("crc_calc_hex"))
        c.eq("vectors", f"{name}.ok", got.get("ok"), True)
    ext = _external_vector()
    c.eq("vectors", "ext_crc_17", ext["crc_hex"], "0x6BD")
    c.eq("vectors", "ext_stuff_count", ext["stuff_count"], 12)
    c.eq("vectors", "ext_stuff_count_bits", ext["stuff_count_bits"], "1100")
    c.eq("vectors", "ext_stuffed_bits", ext["stuffed_bits"], 98)
    c.eq("vectors", "ext_bit_count", ext["bit_count"], 138)
    c.eq("vectors", "ext_crc_width", ext["crc_width"], 17)
    c.eq("vectors", "ext_ok", ext["ok"], True)
    # DLC 표 경계 — 9~15 가 12·16·20·24·32·48·64 로 뛴다.
    c.eq("vectors", "dlc_len_9", MD.DLC_TO_LEN[9], 12)
    c.eq("vectors", "dlc_len_10", MD.DLC_TO_LEN[10], 16)
    c.eq("vectors", "dlc_len_11", MD.DLC_TO_LEN[11], 20)
    c.eq("vectors", "dlc_len_12", MD.DLC_TO_LEN[12], 24)
    c.eq("vectors", "dlc_len_13", MD.DLC_TO_LEN[13], 32)
    c.eq("vectors", "dlc_len_14", MD.DLC_TO_LEN[14], 48)
    c.eq("vectors", "dlc_len_15", MD.DLC_TO_LEN[15], 64)
    c.eq("vectors", "crc17_boundary_16", MD.DLC_TO_LEN[10], 16)
    # 그레이 코드 왕복.
    for value in range(8):
        code = MD.gray_encode3(value)
        c.eq("vectors", f"gray_{value}", MD.gray_decode3(code), value)
    # CRC-17/21 스터프 카운트 비트 — 짝수 패리티.
    for count in range(8):
        bits = MD.stuff_count_bits(count)
        c.eq("vectors", f"sc_parity_{count}", sum(bits) % 2, 0)
    flipped = MD.stuff_count_bits(1, parity_flip=True)
    c.eq("vectors", "sc_parity_flip_0", sum(flipped) % 2, 1)


def _check_normal(c: Checker, run: dict[str, Any]) -> None:
    total = run.get("normal", {}).get("total", {})
    for field, expected in NORMAL_GOLDEN["total"].items():
        c.eq("normal", f"total.{field}", total.get(field), expected)
    for branch in ("full_cycle", "crc17_boundary", "crc21_padding"):
        agg = run.get("normal", {}).get(branch, {})
        c.eq("normal", f"{branch}.violations", agg.get("violations"), 0)
        c.eq("normal", f"{branch}.detection_pct", agg.get("detection_pct"), 0.0)
        c.eq("normal", f"{branch}.reason_counts", agg.get("reason_counts"), {})
    full = run.get("normal", {}).get("full_cycle", {})
    c.eq("normal", "full_cycle.msg_frames", full.get("message_frames"),
         {"0x210": 9600, "0x221": 4800, "0x232": 4800, "0x243": 4800})
    c.eq("normal", "crc17_boundary.msg_frames",
         run.get("normal", {}).get("crc17_boundary", {}).get("message_frames"),
         {"0x210": 9600, "0x221": 4800})
    c.eq("normal", "crc21_padding.msg_frames",
         run.get("normal", {}).get("crc21_padding", {}).get("message_frames"),
         {"0x232": 4800, "0x243": 4800})
    for branch in ("full_cycle", "crc17_boundary", "crc21_padding"):
        agg = run.get("normal", {}).get(branch, {})
        c.eq("normal", f"{branch}.max_tec", agg.get("max_tec"), 0)


def _check_scenarios(c: Checker, run: dict[str, Any]) -> None:
    scenarios = run.get("scenarios", {})
    c.eq("scenarios", "count", len(scenarios), 16)
    for key, gold in SCENARIO_GOLDEN.items():
        agg = scenarios.get(key, {})
        c.eq("scenarios", f"{key}.group", agg.get("group"), gold["group"])
        c.eq("scenarios", f"{key}.target", agg.get("target_id"), gold["target"])
        c.eq("scenarios", f"{key}.expected_primary", agg.get("expected_primary"),
             gold["primary"])
        c.eq("scenarios", f"{key}.attempts", agg.get("attempts"), TRIALS)
        c.eq("scenarios", f"{key}.detected", agg.get("detected"), TRIALS)
        c.eq("scenarios", f"{key}.detection_pct", agg.get("detection_pct"), 100.0)
        c.eq("scenarios", f"{key}.wilson", agg.get("wilson_pct"),
             [98.1155, 100.0])
        c.eq("scenarios", f"{key}.is_limit", agg.get("is_limit"), False)
        c.eq("scenarios", f"{key}.violations", agg.get("violations"),
             gold["violations"])
        c.eq("scenarios", f"{key}.reasons", agg.get("reason_counts"),
             gold["reasons"])
        c.eq("scenarios", f"{key}.primary_expected_count",
             agg.get("primary_counts", {}).get(gold["primary"]),
             gold["prim_expected"])
        c.eq("scenarios", f"{key}.max_tec", agg.get("max_tec"), gold["max_tec"])
        c.near("scenarios", f"{key}.first_med",
               (agg.get("first_ms") or {}).get("median"), gold["first_med"], 0.002)
        c.near("scenarios", f"{key}.exp_med",
               (agg.get("expected_ms") or {}).get("median"), gold["exp_med"], 0.002)
        c.near("scenarios", f"{key}.rec_med",
               (agg.get("recovery_ms") or {}).get("median"), gold["rec_med"], 0.002)
        target_viol = agg.get("message_violations", {}).get(gold["target"], 0)
        c.eq("scenarios", f"{key}.target_viol_ge_primary",
             target_viol >= gold["prim_expected"], True)
        first = agg.get("first_ms") or {}
        c.eq("scenarios", f"{key}.first_min_ge_fault_start",
             (first.get("min") or 0) >= 600.0, True)
        rec = agg.get("recovery_ms") or {}
        last = (agg.get("last_ms") or {}).get("max")
        c.true("scenarios", f"{key}.recovery_after_latch",
               last is not None and (rec.get("min") or 0) >= last - 0.001,
               {"last_max": last, "rec_min": rec.get("min")})
        c.eq("scenarios", f"{key}.frames", agg.get("frames"), 24000)


def _check_limit_control_totals(c: Checker, run: dict[str, Any]) -> None:
    scenarios = run.get("scenarios", {})
    for key, gold in LIMIT_GOLDEN.items():
        agg = scenarios.get(key, {})
        c.eq("limit", f"{key}.is_limit", agg.get("is_limit"), True)
        c.eq("limit", f"{key}.attempts", agg.get("attempts"), TRIALS)
        c.eq("limit", f"{key}.detected", agg.get("detected"), 0)
        c.eq("limit", f"{key}.detection_pct", agg.get("detection_pct"), 0.0)
        c.eq("limit", f"{key}.wilson", agg.get("wilson_pct"), gold["wilson_pct"])
        c.eq("limit", f"{key}.violations", agg.get("violations"),
             gold["violations"])
        c.eq("limit", f"{key}.reasons", agg.get("reason_counts"),
             gold["reasons"])
        c.eq("limit", f"{key}.target", agg.get("target_id"), gold["target"])
        c.eq("limit", f"{key}.frames", agg.get("frames"), 24000)
    control = run.get("control", {})
    c.eq("control", "attempts", control.get("attempts"), 3200)
    c.eq("control", "runs_with_violation", control.get("runs_with_violation"), 0)
    c.eq("control", "pct", control.get("pct"), 0.0)
    c.eq("control", "wilson", control.get("wilson_pct"), [0.0, 0.1199])
    c.eq("control", "reasons", control.get("reason_counts"), {})
    totals = run.get("totals", {})
    for field, expected in TOTALS_GOLDEN.items():
        c.eq("totals", field, totals.get(field), expected)
    c.true("totals", "fault_detected_le_attempts",
           totals.get("fault_detected", 1) <= totals.get("fault_attempts", 0),
           totals.get("fault_detected"))
    c.eq("totals", "normal_frames_per_run", totals.get("normal_frames"), 48000)


def build_checks(run: dict[str, Any]) -> list[Check]:
    """run.json 전체에 대한 검사 목록."""
    c = Checker()
    _check_setup(c, run)
    _check_vectors(c, run)
    _check_normal(c, run)
    _check_scenarios(c, run)
    _check_limit_control_totals(c, run)
    return c.checks


def evaluate(run: dict[str, Any]) -> dict[str, Any]:
    """게이트 판정 — 섹션별 통과 수와 종료 코드."""
    checks = build_checks(run)
    sections: dict[str, dict[str, int]] = {}
    for check in checks:
        sec = sections.setdefault(check.section, {"passed": 0, "failed": 0})
        sec["passed" if check.ok else "failed"] += 1
    failed = [check for check in checks if not check.ok]
    passed = len(checks) - len(failed)
    return {
        "episode": EPISODE,
        "passed": passed,
        "total": len(checks),
        "failed": len(failed),
        "green": not failed,
        "sections": dict(sorted(sections.items())),
        "failures": [asdict(check) for check in failed[:50]],
        "checks": [asdict(check) for check in checks],
    }


def render_text(result: dict[str, Any]) -> str:
    lines = [
        f"CAN FD supervision gate ({EPISODE})",
        f"TOTAL {result['passed']}/{result['total']} "
        f"{'PASS' if result['green'] else 'FAIL'}",
    ]
    for sec, counts in result["sections"].items():
        total_sec = counts["passed"] + counts["failed"]
        lines.append(
            f"  {sec:10s} {counts['passed']:3d}/{total_sec:3d}"
            f" {'OK' if counts['failed'] == 0 else 'FAIL'}"
        )
    for failure in result["failures"]:
        lines.append(
            f"  FAIL {failure['section']}.{failure['name']} "
            f"expected={failure['expected']!r} actual={failure['actual']!r}"
        )
    lines.append(
        f"{result['passed']}/{result['total']} "
        f"{'GREEN' if result['green'] else 'RED'}"
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CAN FD 프레임 감독 게이트")
    parser.add_argument("--from-json", required=True)
    parser.add_argument("--gate-json")
    parser.add_argument("--txt")
    args = parser.parse_args(argv)
    run = json.loads(Path(args.from_json).read_text())
    result = evaluate(run)
    text = render_text(result)
    if args.gate_json:
        out = Path(args.gate_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        summary = {k: v for k, v in result.items() if k != "checks"}
        summary["checks"] = result["checks"]
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    if args.txt:
        out = Path(args.txt)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
    sys.stdout.write(text)
    return 0 if result["green"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
