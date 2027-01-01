"""차량 SW QA #32 — CAN FD 오류 속박(TEC/REC · BUS_OFF · ESI · 확장 ID 중재) 시뮬레이션.

노드 A(표준 0x210 8바이트 BRS=0 · CRC-17)를 시험 대상으로 두고, 환경 노드 B·C·D 가
표준 0x232(24바이트 · CRC-21)와 확장 29비트 0x08400001(16바이트 · CRC-17) ·
0x08400002(24바이트 · CRC-21)를 주기적으로 보내는 합성 버스를 0~2,000 ms 동안 돌린다.
감독기는 같은 자극을 받은 참조 오류 속박 모델(표준 규칙)과 노드 A·프레임의 관측값
(ESI 비트 · 오류 플래그 극성 · BUS_OFF 진입/복구 시각 · CRC 폭 · IDE/중재 결과)을
대조해 위반을 기록한다. 결함 16종 + 의도된 한계 1종 · 정상 3갈래 · 같은 시드 대조.

    python3 experiments/vehicle_sw/canfd_error_state/canfd_error_sim.py \\
        --json reports/vehicle-sw-canfd32/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import platform
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.canfd_error_state import canfd_error_model as MD

BASE_SEED = 20270102
DEFAULT_TRIALS = 200
T_END_MS = 2000.0
JITTER_US = 900
FAULT_WINDOW_MS = (0.0, 100.0)
CONTENTION_MS = (20.0, 40.0, 60.0, 80.0)
QUIET_MS = 700.0

# 중재 경합 4쌍 — (키, 앞 프레임, 뒤 프레임)
CONTENTION_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("std_ext_same_base", "A210", "C_EXT16"),
    ("ext_ext_last_bit", "C_EXT16", "D_EXT24"),
    ("std_std_last_base", "S211", "A210"),
    ("ext_base_diff", "C_EXT16", "E_EXT8"),
)
PAIR_BY_KEY: dict[str, tuple[str, str, str]] = {k: (k, a, b) for k, a,
    b in CONTENTION_PAIRS}

# 프레임별 시간 — 모델에서 계산(정상 1회 인코딩).
DUR: dict[str, float] = {
    name: MD.encode_frame(spec).duration_us for name, spec in MD.SPECS.items()
}
A_DUR = DUR["A210"]


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 1종 — 자극 · 결함 · 기대 1차 사유 · 대상 · 설명."""

    key: str
    stimulus: str
    fault: str
    expect_primary: str
    target: str
    description: str
    window_ms: tuple[float, float] = (0.0, 0.0)


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "ack_error_uncounted", "ack_burst20", "ack_error_uncounted", "ESI_MISMATCH",
        "A210", "ACK 오류 20회를 TEC 에 세지 않음 — passive 미진입",
    ),
    ScenarioSpec(
        "tec_step_1", "tx_burst20", "tec_step_1", "ESI_MISMATCH",
        "A210", "송신 오류마다 TEC +1 (표준 +8)",
    ),
    ScenarioSpec(
        "tec_no_decay", "tx_burst20", "tec_no_decay", "ESI_MISMATCH",
        "A210", "성공 송신 뒤 TEC 감소 없음 — passive 복귀 실패",
    ),
    ScenarioSpec(
        "passive_entry_at_127", "tx_burst20", "passive_entry_at_127", "ESI_MISMATCH",
        "A210", "TEC ≥127 에서 passive 진입/유지 (표준 >127)",
    ),
    ScenarioSpec(
        "rec_step_8", "rx_burst", "rec_step_8", "ESI_MISMATCH",
        "A210", "수신 오류마다 REC +8 (표준 +1)",
    ),
    ScenarioSpec(
        "passive_exit_ignores_rec", "rx_burst", "passive_exit_ignores_rec",
            "ESI_MISMATCH",
        "A210", "상태 판정이 REC 를 무시 — REC 128~150 에서 active",
    ),
    ScenarioSpec(
        "error_flag_passive_active", "tx_burst20", "error_flag_passive_active",
            "ERROR_FLAG_POLARITY",
        "A210", "error passive 인데 dominant 오류 플래그(6비트)",
    ),
    ScenarioSpec(
        "busoff_at_255", "mixed255", "busoff_at_255", "BUSOFF_ENTRY_EARLY",
        "A210", "TEC 255 에서 BUS_OFF (표준 >255)",
    ),
    ScenarioSpec(
        "busoff_no_recovery", "busoff_recovery", "busoff_no_recovery",
            "BUSOFF_RECOVERY_LATE",
        "A210", "BUS_OFF 뒤 128×11 recessive 를 세도 복구 안 됨",
    ),
    ScenarioSpec(
        "busoff_recovery_127", "busoff_recovery", "busoff_recovery_127",
            "BUSOFF_RECOVERY_EARLY",
        "A210", "복구 시퀀스 127×11 — 11비트 부족",
    ),
    ScenarioSpec(
        "busoff_recovery_no_restart", "busoff_recovery", "busoff_recovery_no_restart",
            "BUSOFF_RECOVERY_EARLY",
        "A210", "dominant 비트가 끼어도 recessive 누적을 리셋 안 함",
    ),
    ScenarioSpec(
        "busoff_no_reset", "busoff_recovery", "busoff_no_reset", "ESI_MISMATCH",
        "A210", "복구 뒤 TEC·REC 를 0 으로 안 되돌림",
    ),
    ScenarioSpec(
        "ide_ignored", "clean_full", "ide_ignored", "ARB_ID_MISMATCH",
        "C_EXT16", "확장 프레임을 IDE=0 표준 형식으로 송신",
        FAULT_WINDOW_MS,
    ),
    ScenarioSpec(
        "ext_id_truncated", "clean_full", "ext_id_truncated", "ARB_ORDER_MISMATCH",
        "D_EXT24", "확장 18비트를 보지 않고 경합에서 이겼다고 판단",
        FAULT_WINDOW_MS,
    ),
    ScenarioSpec(
        "crc_fixed17_long", "clean_full", "crc_fixed17_long", "CRC_WIDTH_MISMATCH",
        "B232", "24바이트(>16)에 CRC-17 사용 (표준 CRC-21)",
        FAULT_WINDOW_MS,
    ),
    ScenarioSpec(
        "crc_fixed21_short", "clean_full", "crc_fixed21_short", "CRC_WIDTH_MISMATCH",
        "A210", "8바이트(≤16)에 CRC-21 사용 (표준 CRC-17)",
        FAULT_WINDOW_MS,
    ),
)
SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}

LIMIT_SPEC = ScenarioSpec(
    "rec_step_2_hidden", "rx_burst60", "rec_step_2", "ESI_MISMATCH",
    "A210", "수신 오류마다 REC +2 — 60회로는 127 미만이라 버스에서 관찰되지 않음",
)

# 정상 3갈래 — (갈래 이름, 자극)
NORMAL_BRANCHES: tuple[tuple[str, str], ...] = (
    ("clean_full", "clean_full"),
    ("passive_roundtrip", "tx_burst20"),
    ("busoff_recovery", "busoff_recovery"),
)


def _in_window(t_ms: float, window_ms: tuple[float, float]) -> bool:
    return window_ms[0] <= t_ms < window_ms[1]


def _frame_reasons(
    fault: str | None,
    t_ms: float,
    spec_name: str,
    esi_obs: int,
    ref_esi: int,
    window_ms: tuple[float, float],
    check_esi: bool,
) -> list[str]:
    spec = MD.SPECS[spec_name]
    reasons: list[str] = []
    exp_w = MD.crc_width_for_dlc(spec.dlc)
    obs_w = exp_w
    if fault == "crc_fixed17_long" and spec_name == "B232" and _in_window(t_ms,
        window_ms):
        obs_w = 17
    elif fault == "crc_fixed21_short" and spec_name == "A210" and _in_window(t_ms,
        window_ms):
        obs_w = 21
    if obs_w != exp_w:
        reasons.append("CRC_WIDTH_MISMATCH")
    exp_ide = 1 if spec.ext else 0
    obs_ide = exp_ide
    if fault == "ide_ignored" and spec.ext and _in_window(t_ms, window_ms):
        obs_ide = 0
    if obs_ide != exp_ide:
        reasons.append("ARB_ID_MISMATCH")
    if check_esi and esi_obs != ref_esi:
        reasons.append("ESI_MISMATCH")
    reasons.sort(key=MD.reason_rank)
    return reasons


@dataclass(frozen=True)
class Event:
    t_us: float
    kind: str
    spec: str = ""
    err: str = ""
    pair: str = ""


def _jit(rng: MD.SplitMix64) -> float:
    return float(rng.next_u64() % JITTER_US)


def build_events(stimulus: str, seed: int) -> list[Event]:
    """자극 프로그램 1개의 이벤트 목록(시각 µs 오름차순)."""
    rng = MD.splitmix(seed, 7)
    ev: list[Event] = []

    def env_clean(k: int) -> None:
        ev.append(Event((2 + 20 * k) * 1000.0 + _jit(rng), "env_clean", spec="B232"))
        ev.append(Event((8 + 20 * k) * 1000.0 + _jit(rng), "env_clean", spec="C_EXT16"))
        ev.append(Event((12 + 20 * k) * 1000.0 + _jit(rng), "env_clean",
            spec="D_EXT24"))

    if stimulus == "clean_full":
        for index, (key, _sa, _sb) in enumerate(CONTENTION_PAIRS):
            ev.append(Event(CONTENTION_MS[index] * 1000.0 + _jit(rng), "contention",
                pair=key))
        for k in range(40):
            ev.append(Event((5 + 10 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(20):
            env_clean(k)
    elif stimulus in ("tx_burst20", "ack_burst20"):
        err_kind = "ack" if stimulus == "ack_burst20" else "bit"
        for k in range(10):
            ev.append(Event((5 + 10 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(20):
            ev.append(Event((100 + 5 * k) * 1000.0 + _jit(rng), "a_tx_err",
                spec="A210", err=err_kind))
        for k in range(226):
            ev.append(Event((200 + 8 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(100):
            env_clean(k)
    elif stimulus in ("rx_burst", "rx_burst60"):
        n_err = 150 if stimulus == "rx_burst" else 60
        burst_end_ms = 100.0 + 2.0 * n_err
        for k in range(200):
            ev.append(Event((5 + 10 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(n_err):
            ev.append(Event((100 + 2 * k) * 1000.0 + _jit(rng), "env_corrupt",
                spec="B232"))
        for k in range(100):
            for offset in (2, 8, 12):
                t_ms = offset + 20 * k
                if 100.0 <= t_ms < burst_end_ms:
                    continue
                spec_name = {2: "B232", 8: "C_EXT16", 12: "D_EXT24"}[offset]
                ev.append(Event(t_ms * 1000.0 + _jit(rng), "env_clean", spec=spec_name))
    elif stimulus == "mixed255":
        for k in range(10):
            ev.append(Event((5 + 10 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(31):
            ev.append(Event((100 + 5 * k) * 1000.0 + _jit(rng), "a_tx_err",
                spec="A210", err="bit"))
        ev.append(Event(255.0 * 1000.0 + _jit(rng), "a_tx"))
        ev.append(Event(260.0 * 1000.0 + _jit(rng), "a_tx_err", spec="A210", err="bit"))
        for k in range(348):
            ev.append(Event((265 + 5 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(100):
            env_clean(k)
    elif stimulus == "busoff_recovery":
        for k in range(10):
            ev.append(Event((5 + 10 * k) * 1000.0 + _jit(rng), "a_tx"))
        for k in range(32):
            ev.append(Event((100 + 5 * k) * 1000.0 + _jit(rng), "a_tx_err",
                spec="A210", err="bit"))
        for k in range(13):
            env_clean(k)
        for k in range(223):
            ev.append(Event((256 + 2 * k) * 1000.0 + _jit(rng), "env_clean",
                spec="B232"))
        for k in range(349):
            ev.append(Event((260 + 5 * k) * 1000.0 + _jit(rng), "a_tx"))
    else:  # pragma: no cover - 알 수 없는 자극
        raise ValueError(f"unknown stimulus: {stimulus}")
    return sorted(ev, key=lambda e: e.t_us)


def _run_timeline(
    seed: int,
    stimulus: str,
    *,
    fault: str | None = None,
    spec: ScenarioSpec | None = None,
    fault_enabled: bool = True,
) -> dict[str, Any]:
    """타임라인 1회 — DUT·참조 모델을 돌리고 감독 위반·전이 시각을 기록한다."""
    fault_v = fault if fault_enabled else None
    window = (0.0, 0.0) if spec is None else spec.window_ms
    dut = MD.Confinement(fault=fault_v)
    ref = MD.Confinement(fault=None)
    events = build_events(stimulus, seed)
    n = len(events)
    index = 0
    now = 0.0
    dom = 0.0
    rec_acc = 0.0
    a_tx_count = 0
    frames_total = 0
    violations: list[dict[str, Any]] = []
    reason_counts: Counter[str] = Counter()
    primary_counts: Counter[str] = Counter()
    dut_prev = dut.mode()
    ref_prev = ref.mode()
    trans: dict[str, Any] = {
        "dut_passive_enter_ms": None,
        "dut_passive_exit_ms": None,
        "dut_busoff_entry_ms": None,
        "dut_recovery_ms": None,
        "dut_recovery_delay_us": None,
        "ref_passive_enter_ms": None,
        "ref_passive_exit_ms": None,
        "ref_busoff_entry_ms": None,
        "ref_recovery_ms": None,
    }
    max_tec = 0
    max_rec = 0

    def add_violation(t_us: float, reasons: list[str], detail: str) -> None:
        if not reasons:
            return
        ordered = sorted(set(reasons), key=MD.reason_rank)
        violations.append({
            "t_ms": round(t_us / 1000.0, 3),
            "reasons": ordered,
            "primary": ordered[0],
            "detail": detail,
        })
        reason_counts.update(ordered)
        primary_counts.update([ordered[0]])

    def note(node: MD.Confinement, prev: str, t_ms: float, tag: str) -> str:
        cur = node.mode()
        if cur != prev:
            if cur == MD.MODE_PASSIVE and prev == MD.MODE_ACTIVE:
                trans[f"{tag}_passive_enter_ms"] = round(t_ms, 3)
            elif prev == MD.MODE_PASSIVE and cur == MD.MODE_ACTIVE:
                trans[f"{tag}_passive_exit_ms"] = round(t_ms, 3)
            elif cur == MD.MODE_BUSOFF:
                trans[f"{tag}_busoff_entry_ms"] = round(t_ms, 3)
            elif prev == MD.MODE_BUSOFF and cur != MD.MODE_BUSOFF:
                trans[f"{tag}_recovery_ms"] = round(t_ms, 3)
        return cur

    def next_recovery(node: MD.Confinement, t_now: float,
        t_limit: float) -> float | None:
        if not node.bus_off:
            return None
        thr = node.recovery_threshold_bits()
        if thr is None:
            return None
        if node.fault == "busoff_recovery_no_restart":
            need = max(0.0, MD.BUSOFF_RECOVERY_US - rec_acc)
            rec_t = max(t_now, dom) + need
            return rec_t if rec_t <= t_limit else None
        rec_t = dom + thr * MD.NOMINAL_BIT_US
        if rec_t <= t_now:
            return t_now
        return rec_t if rec_t <= t_limit else None

    while index < n:
        next_t = events[index].t_us
        while True:
            rec_d = next_recovery(dut, now, next_t)
            rec_r = next_recovery(ref, now, next_t) if ref.bus_off else None
            cands: list[tuple[float, str]] = []
            if rec_d is not None:
                cands.append((rec_d, "dut"))
            if rec_r is not None:
                cands.append((rec_r, "ref"))
            if not cands:
                break
            t_rec, who = min(cands, key=lambda item: item[0])
            rec_acc += max(0.0, t_rec - max(now, dom))
            now = t_rec
            t_ms = t_rec / 1000.0
            if who == "ref":
                ref.recover()
                ref_prev = note(ref, ref_prev, t_ms, "ref")
                continue
            run_bits = max(0.0, t_rec - dom) / MD.NOMINAL_BIT_US
            dut_fault = dut.fault
            dut.recover()
            trans["dut_recovery_delay_us"] = round(max(0.0, t_rec - dom), 3)
            dut_prev = note(dut, dut_prev, t_ms, "dut")
            reasons = _frame_reasons(dut_fault, t_ms, "A210", dut.esi(), ref.esi(),
                window, True)
            if run_bits + 1e-9 < MD.BUSOFF_RECOVERY_TOTAL_BITS:
                reasons.append("BUSOFF_RECOVERY_EARLY")
            add_violation(t_rec, reasons, "recovery_frame")
            a_tx_count += 1
            frames_total += 1
            dom = max(dom, t_rec + A_DUR)
            continue
        rec_acc += max(0.0, next_t - max(now, dom))
        now = next_t
        ev = events[index]
        index += 1
        t_ms = next_t / 1000.0
        if ev.kind in ("env_clean", "env_corrupt"):
            dom = max(dom, next_t + DUR[ev.spec])
            frames_total += 1
            add_violation(next_t, _frame_reasons(fault_v, t_ms, ev.spec, 0, 0, window,
                False), f"env:{ev.spec}")
            if ev.kind == "env_clean":
                dut.on_rx_ok()
                ref.on_rx_ok()
            else:
                dut.on_rx_error()
                ref.on_rx_error()
            dut_prev = note(dut, dut_prev, t_ms, "dut")
            ref_prev = note(ref, ref_prev, t_ms, "ref")
            if dut.bus_off and not ref.bus_off:
                add_violation(next_t, ["BUSOFF_ENTRY_EARLY"], "busoff_entry")
                if dut.fault == "busoff_recovery_no_restart":
                    rec_acc = 0.0
            max_tec = max(max_tec, dut.tec, ref.tec)
            max_rec = max(max_rec, dut.rec, ref.rec)
            continue
        if ev.kind == "contention":
            _key, sa_name, sb_name = PAIR_BY_KEY[ev.pair]
            sa, sb = MD.SPECS[sa_name], MD.SPECS[sb_name]
            expected = MD.arbitrate(sa.can_id, sa.ext, sb.can_id, sb.ext)
            claimed = MD.arbitrate_faulty(fault_v, sa.can_id, sa.ext, sb.can_id, sb.ext)
            c_reasons: list[str] = []
            if claimed.winner != expected.winner:
                c_reasons.append("ARB_ORDER_MISMATCH")
            for frame_spec in (sa, sb):
                c_reasons.extend(_frame_reasons(fault_v, t_ms, frame_spec.name, 0, 0,
                    window, False))
            add_violation(next_t, c_reasons, f"contention:{ev.pair}")
            win_spec = sa if expected.winner == "A" else sb
            dom = max(dom, next_t + DUR[win_spec.name])
            frames_total += 1
            if win_spec.name == "A210":
                a_tx_count += 1
                rs = _frame_reasons(fault_v, t_ms, "A210", dut.esi(), ref.esi(),
                    window, True)
                add_violation(next_t, rs, "contention_tx:A210")
                dut.on_tx_ok()
                ref.on_tx_ok()
                dut_prev = note(dut, dut_prev, t_ms, "dut")
                ref_prev = note(ref, ref_prev, t_ms, "ref")
            continue
        if ev.kind == "a_tx":
            if dut.bus_off:
                if ref.ever_bus_off and not ref.bus_off:
                    add_violation(next_t, ["BUSOFF_RECOVERY_LATE"], "slot_while_busoff")
                continue
            reasons = _frame_reasons(fault_v, t_ms, "A210", dut.esi(), ref.esi(),
                window, True)
            add_violation(next_t, reasons, "a_tx")
            a_tx_count += 1
            frames_total += 1
            dut.on_tx_ok()
            ref.on_tx_ok()
            dut_prev = note(dut, dut_prev, t_ms, "dut")
            ref_prev = note(ref, ref_prev, t_ms, "ref")
            dom = max(dom, next_t + A_DUR)
            continue
        # a_tx_err — 프레임 송신 뒤 오류(비트 오류 · ACK 오류)
        reasons = _frame_reasons(fault_v, t_ms, "A210", dut.esi(), ref.esi(), window,
            True)
        add_violation(next_t, reasons, "a_tx_err")
        a_tx_count += 1
        frames_total += 1
        t_err = next_t + A_DUR
        dom = max(dom, t_err + MD.ERROR_FLAG_BITS * MD.NOMINAL_BIT_US)
        if dut.error_flag() != ref.error_flag():
            add_violation(t_err, ["ERROR_FLAG_POLARITY"], "tx_error_flag")
        was_off = dut.bus_off
        dut.on_tx_error(ev.err or "bit")
        ref.on_tx_error(ev.err or "bit")
        if dut.bus_off and not was_off and dut.fault == "busoff_recovery_no_restart":
            rec_acc = 0.0
        dut_prev = note(dut, dut_prev, t_err / 1000.0, "dut")
        ref_prev = note(ref, ref_prev, t_err / 1000.0, "ref")
        if dut.bus_off and not ref.bus_off:
            add_violation(t_err, ["BUSOFF_ENTRY_EARLY"], "busoff_entry")
        max_tec = max(max_tec, dut.tec, ref.tec)
        max_rec = max(max_rec, dut.rec, ref.rec)

    expect = "" if spec is None else spec.expect_primary
    expected_times = [
        v["t_ms"] for v in violations if expect and expect in v["reasons"]
    ]
    first_times = [v["t_ms"] for v in violations]
    return {
        "events": n,
        "frames": frames_total,
        "a_tx_frames": a_tx_count,
        "violations": len(violations),
        "detected": bool(expected_times),
        "first_ms": min(first_times) if first_times else None,
        "expected_ms": min(expected_times) if expected_times else None,
        "reason_counts": dict(sorted(reason_counts.items())),
        "primary_counts": dict(sorted(primary_counts.items())),
        "transitions": trans,
        "max_tec": max_tec,
        "max_rec": max_rec,
        "dut_final": {
            "tec": dut.tec, "rec": dut.rec, "mode": dut.mode(),
                "ever_bus_off": dut.ever_bus_off,
        },
        "ref_final": {
            "tec": ref.tec, "rec": ref.rec, "mode": ref.mode(),
                "ever_bus_off": ref.ever_bus_off,
        },
    }


def _stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {
        "min": round(min(values), 3),
        "median": round(statistics.median(values), 3),
        "max": round(max(values), 3),
        "mean": round(statistics.fmean(values), 3),
    }


def _aggregate(runs: Sequence[dict[str, Any]], spec: ScenarioSpec | None) -> dict[str,
    Any]:
    total = len(runs)
    detected = sum(1 for r in runs if r["detected"])
    with_violation = sum(1 for r in runs if r["violations"] > 0)
    first = [float(r["first_ms"]) for r in runs if r["first_ms"] is not None]
    expected = [float(r["expected_ms"]) for r in runs if r["expected_ms"] is not None]
    reasons: Counter[str] = Counter()
    primaries: Counter[str] = Counter()
    trans_samples: dict[str, list[float]] = {}
    max_tec = 0
    max_rec = 0
    for run in runs:
        reasons.update(run["reason_counts"])
        primaries.update(run["primary_counts"])
        max_tec = max(max_tec, int(run["max_tec"]))
        max_rec = max(max_rec, int(run["max_rec"]))
        for key, val in run["transitions"].items():
            if val is not None:
                trans_samples.setdefault(key, []).append(float(val))
    lo, hi = MD.wilson(detected, total)
    return {
        "key": "" if spec is None else spec.key,
        "stimulus": "",
        "fault": "" if spec is None else spec.fault,
        "expect_primary": "" if spec is None else spec.expect_primary,
        "target": "" if spec is None else spec.target,
        "description": "" if spec is None else spec.description,
        "attempts": total,
        "detected": detected,
        "detection_pct": round(100.0 * detected / total, 4) if total else 0.0,
        "wilson_pct": [lo, hi],
        "with_violation": with_violation,
        "events_total": sum(int(r["events"]) for r in runs),
        "frames_total": sum(int(r["frames"]) for r in runs),
        "a_tx_frames_total": sum(int(r["a_tx_frames"]) for r in runs),
        "violations_total": sum(int(r["violations"]) for r in runs),
        "first_ms": _stats(first),
        "expected_ms": _stats(expected),
        "reason_counts": dict(sorted(reasons.items())),
        "primary_counts": dict(sorted(primaries.items())),
        "transition_stats": {k: _stats(v) for k, v in sorted(trans_samples.items())},
        "max_tec": max_tec,
        "max_rec": max_rec,
    }


def _constants() -> dict[str, Any]:
    return {
        "TEC_PASSIVE": MD.TEC_PASSIVE,
        "REC_PASSIVE": MD.REC_PASSIVE,
        "TEC_BUSOFF": MD.TEC_BUSOFF,
        "TEC_STEP_UP": MD.TEC_STEP_UP,
        "REC_STEP_UP": MD.REC_STEP_UP,
        "REC_STEP_UP_AFTER_FLAG": MD.REC_STEP_UP_AFTER_FLAG,
        "REC_CLAMP": MD.REC_CLAMP,
        "BUSOFF_RECOVERY_SEQ": MD.BUSOFF_RECOVERY_SEQ,
        "BUSOFF_RECOVERY_SEQ_BITS": MD.BUSOFF_RECOVERY_SEQ_BITS,
        "BUSOFF_RECOVERY_TOTAL_BITS": MD.BUSOFF_RECOVERY_TOTAL_BITS,
        "BUSOFF_RECOVERY_US": MD.BUSOFF_RECOVERY_US,
        "BUSOFF_RECOVERY_127_US": MD.BUSOFF_RECOVERY_127_US,
        "ERROR_FLAG_BITS": MD.ERROR_FLAG_BITS,
        "NOMINAL_BIT_US": MD.NOMINAL_BIT_US,
        "DATA_BIT_US": MD.DATA_BIT_US,
        "CRC_POLY": {str(k): f"0x{v:X}" for k, v in MD.CRC_POLY.items()},
        "REASON_PRIORITY": list(MD.REASON_PRIORITY),
    }


def _configs() -> dict[str, Any]:
    frames = []
    for name, spec in MD.SPECS.items():
        enc = MD.encode_frame(spec, esi=0)
        frames.append({
            "name": name,
            "can_id": f"0x{spec.can_id:08X}" if spec.ext else f"0x{spec.can_id:03X}",
            "ext": spec.ext,
            "ide": enc.ide,
            "base_id": f"0x{enc.base_id:03X}",
            "ext_id": f"0x{enc.ext_id:05X}",
            "dlc": spec.dlc,
            "data_len": spec.data_len,
            "brs": spec.brs,
            "crc_width": MD.crc_width_for_dlc(spec.dlc),
            "duration_us": DUR[name],
        })
    return {
        "t_end_ms": T_END_MS,
        "jitter_us": JITTER_US,
        "fault_window_ms": list(FAULT_WINDOW_MS),
        "contention_ms": list(CONTENTION_MS),
        "contention_pairs": [list(p) for p in CONTENTION_PAIRS],
        "quiet_ms": QUIET_MS,
        "frames": frames,
        "normal_branches": [list(b) for b in NORMAL_BRANCHES],
        "scenarios": [
            {
                "key": s.key, "stimulus": s.stimulus, "fault": s.fault,
                "expect_primary": s.expect_primary, "target": s.target,
                "description": s.description, "window_ms": list(s.window_ms),
            }
            for s in SCENARIOS
        ],
        "limit": {
            "key": LIMIT_SPEC.key, "stimulus": LIMIT_SPEC.stimulus,
                "fault": LIMIT_SPEC.fault,
            "expect_primary": LIMIT_SPEC.expect_primary, "target": LIMIT_SPEC.target,
            "description": LIMIT_SPEC.description,
        },
    }


def _fixed_vectors() -> dict[str, Any]:
    out: dict[str, Any] = {}
    arb: dict[str, Any] = {}
    for key, sa_name, sb_name in CONTENTION_PAIRS:
        sa, sb = MD.SPECS[sa_name], MD.SPECS[sb_name]
        res = MD.arbitrate(sa.can_id, sa.ext, sb.can_id, sb.ext)
        arb[key] = {
            "a": sa_name, "b": sb_name, "winner": res.winner,
            "winner_spec": sa_name if res.winner == "A" else sb_name,
            "winner_id": res.winner_id, "loser_id": res.loser_id,
            "diff_bit": res.diff_bit, "field": res.field,
        }
    out["arbitration"] = arb
    out["crc_width_by_dlc"] = [
        {"dlc": dlc, "len": MD.DLC_TO_LEN[dlc], "width": MD.crc_width_for_dlc(dlc)}
        for dlc in range(16)
    ]
    frames: dict[str, Any] = {}
    for name in ("A210", "B232", "C_EXT16", "D_EXT24", "E_EXT8"):
        spec = MD.SPECS[name]
        enc = MD.encode_frame(spec, esi=0)
        frames[name] = {
            "can_id": f"0x{spec.can_id:08X}" if spec.ext else f"0x{spec.can_id:03X}",
            "ext": spec.ext, "ide": enc.ide, "dlc": spec.dlc, "data_len": enc.data_len,
            "brs": enc.brs, "crc_width": enc.crc_width,
            "crc_hex": f"0x{enc.crc:06X}", "stuff_count": enc.stuff_count,
            "stuff_count_field": MD.gray_decode3(enc.stuff_count_field),
            "stuff_count_bits": "".join(str(b) for b in enc.stuff_count_bits),
            "bit_count": enc.bit_count, "duration_us": enc.duration_us,
            "payload_hex": bytes(MD.default_payload(spec)).hex().upper(),
            "bits_sha256_16": hashlib.sha256(bytes(enc.bits)).hexdigest()[:16],
        }
    out["frames"] = frames
    ext16 = MD.SPECS["C_EXT16"]
    enc16 = MD.encode_frame(ext16, [0xFF] * 16, esi=1)
    out["ext16_all_ff_esi1"] = {
        "crc_hex": f"0x{enc16.crc:06X}", "stuff_count": enc16.stuff_count,
        "stuff_count_field": MD.gray_decode3(enc16.stuff_count_field),
            "bit_count": enc16.bit_count,
        "duration_us": enc16.duration_us,
    }
    ext24 = MD.SPECS["D_EXT24"]
    enc24 = MD.encode_frame(ext24, [0x00] * 24, esi=0)
    out["ext24_all_00"] = {
        "crc_hex": f"0x{enc24.crc:06X}", "crc_width": enc24.crc_width,
        "stuff_count": enc24.stuff_count, "bit_count": enc24.bit_count,
        "duration_us": enc24.duration_us,
    }

    trans: dict[str, Any] = {}
    c = MD.Confinement()
    for _ in range(16):
        c.on_tx_error("bit")
    trans["tx_err_16"] = {
        "tec": c.tec, "rec": c.rec, "mode": c.mode(), "esi": c.esi(),
            "flag": c.error_flag(),
    }
    c.on_tx_error("bit")
    trans["tx_err_17"] = {"tec": c.tec, "mode": c.mode(), "esi": c.esi()}
    for _ in range(15):
        c.on_tx_error("bit")
    trans["tx_err_32"] = {"tec": c.tec, "bus_off": c.bus_off, "mode": c.mode()}

    d = MD.Confinement(tec=128)
    d.on_tx_ok()
    trans["decay_128_to_127"] = {"tec": d.tec, "mode": d.mode(), "esi": d.esi()}

    e = MD.Confinement(tec=160)
    for _ in range(33):
        e.on_tx_ok()
    trans["decay_160_minus_33"] = {"tec": e.tec, "mode": e.mode()}

    r = MD.Confinement()
    for _ in range(127):
        r.on_rx_error()
    trans["rx_err_127"] = {"rec": r.rec, "mode": r.mode()}
    r.on_rx_error()
    trans["rx_err_128"] = {"rec": r.rec, "mode": r.mode(), "esi": r.esi()}
    r.on_rx_ok()
    trans["rx_ok_clamp_from_128"] = {"rec": r.rec, "mode": r.mode()}
    r2 = MD.Confinement()
    for _ in range(150):
        r2.on_rx_error()
    trans["rx_err_150"] = {"rec": r2.rec, "mode": r2.mode()}
    r2.on_rx_ok()
    trans["rx_ok_clamp_from_150"] = {"rec": r2.rec, "mode": r2.mode()}
    r3 = MD.Confinement()
    r3.on_rx_error(after_flag=True)
    trans["rx_err_after_flag"] = {"rec": r3.rec, "flag_after_flag": r3.error_flag()}
    out["transitions"] = trans
    out["recovery"] = {
        "total_bits": MD.BUSOFF_RECOVERY_TOTAL_BITS,
        "total_us": MD.BUSOFF_RECOVERY_US,
        "short_127_bits": MD.BUSOFF_RECOVERY_SEQ - 1,
        "short_127_us": MD.BUSOFF_RECOVERY_127_US,
    }
    return out


def _run_branch(branch: str, stimulus: str, trials: int) -> dict[str, Any]:
    runs = []
    for trial in range(trials):
        seed = BASE_SEED + trial
        runs.append(_run_timeline(seed, stimulus, fault=None, spec=None))
    agg = _aggregate(runs, None)
    agg["branch"] = branch
    agg["stimulus"] = stimulus
    return agg


def _run_scenario(spec: ScenarioSpec, trials: int, *, fault_enabled: bool = True,
                  seed_offset: int = 0) -> dict[str, Any]:
    runs = []
    for trial in range(trials):
        seed = BASE_SEED + seed_offset + trial
        runs.append(_run_timeline(
            seed, spec.stimulus, fault=spec.fault, spec=spec,
                fault_enabled=fault_enabled,
        ))
    agg = _aggregate(runs, spec)
    agg["stimulus"] = spec.stimulus
    agg["seed_offset"] = seed_offset
    return agg


def run_experiment(trials: int = DEFAULT_TRIALS) -> dict[str, Any]:
    started = time.time()
    normal: dict[str, Any] = {}
    for branch, stimulus in NORMAL_BRANCHES:
        normal[branch] = _run_branch(branch, stimulus, trials)
    scenarios: dict[str, Any] = {}
    for spec in SCENARIOS:
        scenarios[spec.key] = _run_scenario(spec, trials)
    limit = _run_scenario(LIMIT_SPEC, trials)
    limit["key"] = LIMIT_SPEC.key
    control_runs = 0
    control_violations = 0
    control_detected = 0
    for spec in (*SCENARIOS, LIMIT_SPEC):
        agg = _run_scenario(spec, trials, fault_enabled=False)
        control_runs += agg["attempts"]
        control_violations += agg["violations_total"]
        control_detected += agg["detected"]
    control = {
        "runs": control_runs,
        "violations": control_violations,
        "detected": control_detected,
        "scenarios": len(SCENARIOS) + 1,
        "trials_per_scenario": trials,
    }
    normal_frames = sum(v["frames_total"] for v in normal.values())
    normal_viol = sum(v["violations_total"] for v in normal.values())
    scen_detected = sum(v["detected"] for v in scenarios.values())
    scen_runs = sum(v["attempts"] for v in scenarios.values())
    scen_viol = sum(v["violations_total"] for v in scenarios.values())
    scen_frames = sum(v["frames_total"] for v in scenarios.values())
    totals = {
        "normal_branches": len(normal),
        "normal_attempts": sum(v["attempts"] for v in normal.values()),
        "normal_frames": normal_frames,
        "normal_violations": normal_viol,
        "scenario_count": len(scenarios),
        "scenario_attempts": scen_runs,
        "scenario_detected": scen_detected,
        "scenario_violations": scen_viol,
        "scenario_frames": scen_frames,
        "limit_attempts": limit["attempts"],
        "limit_detected": limit["detected"],
        "limit_violations": limit["violations_total"],
        "control_runs": control["runs"],
        "control_violations": control["violations"],
        "total_runs": (
            sum(v["attempts"] for v in normal.values())
            + scen_runs + limit["attempts"] + control["runs"]
        ),
        "total_violations": (
            normal_viol + scen_viol + limit["violations_total"] + control["violations"]
        ),
    }
    return {
        "meta": {
            "episode": "vehicle-sw-canfd32",
            "base_seed": BASE_SEED,
            "trials": trials,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "machine": platform.machine(),
            "elapsed_s": round(time.time() - started, 3),
            "note": (
                "합성 CAN FD 오류 속박 시뮬레이션 — 실차·ECU·CANoe·ISO 26262 인증 아님"
            ),
        },
        "constants": _constants(),
        "configs": _configs(),
        "fixed_vectors": _fixed_vectors(),
        "normal": normal,
        "scenarios": scenarios,
        "limit": limit,
        "control": control,
        "totals": totals,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #32 — CAN FD 오류 속박 결함 주입 시뮬레이션"
    )
    parser.add_argument(
        "--json", dest="json_path", default="", help="run.json 출력 경로"
    )
    parser.add_argument(
        "--trials", type=int, default=DEFAULT_TRIALS, help="시나리오별 시행 수"
    )
    parser.add_argument("--only", default="", help="쉼표 목록의 시나리오만(디버그)")
    args = parser.parse_args(argv)
    run = run_experiment(args.trials)
    text = json.dumps(run, ensure_ascii=False, indent=2) + "\n"
    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(f"meta: {run['meta']['elapsed_s']} s · totals: {run['totals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
