"""차량 SW QA #3 게이트 — 가상 AUTOSAR E2E Profile 1·2·5 보호 검증의 수치 계약.

`e2e_sim.run_experiment()` 결과(run.json)를 입력으로 CRC 코덱·프레임 벡터·수신
상태기(OK · REPEATED · WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST)·정상
대조·결함 시나리오 14종·정상 대조 오탐·재현·설정 계약을 채점하고 `gate.json` 과
텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/e2e_protection/gate_e2e03.py \\
        --json reports/vehicle-sw-e2e03/run.json \\
        --gate-json reports/vehicle-sw-e2e03/gate.json \\
        --txt reports/vehicle-sw-e2e03/gate-run.txt
    python3 experiments/vehicle_sw/e2e_protection/gate_e2e03.py \\
        --from-json reports/vehicle-sw-e2e03/run.json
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

from experiments.vehicle_sw.e2e_protection import e2e_profiles as P
from experiments.vehicle_sw.e2e_protection import e2e_sim as M
from experiments.vehicle_sw.e2e_protection.e2e_profiles import (
    PROFILE_P01,
    PROFILE_P02,
    PROFILE_P05,
    E2eProfile,
    E2eReceiver,
    E2eStatus,
    ReceiverFaults,
    SplitMix64,
    protect,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-e2e03" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-e2e03" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-e2e03" / "gate-run.txt"

ALL_STATUSES: tuple[str, ...] = (
    E2eStatus.INITIAL.value,
    E2eStatus.OK.value,
    E2eStatus.REPEATED.value,
    E2eStatus.WRONG_SEQUENCE.value,
    E2eStatus.ERROR.value,
    E2eStatus.OK_SOME_LOST.value,
)


def _add(
    checks: list[dict[str, Any]],
    cid: str,
    group: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool,
) -> None:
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


def _hex(data: bytes) -> str:
    return data.hex().upper()


def _seq_data(profile: E2eProfile) -> bytes:
    return bytes(range(profile.data_length))


def _feed(profile: E2eProfile, counters: Sequence[int]) -> list[str]:
    """프레임을 순서대로 넣고 상태 이름 목록을 돌려준다(데이터는 카운터별로 고정)."""
    receiver = E2eReceiver(profile)
    statuses: list[str] = []
    for index, counter in enumerate(counters):
        data = bytes(((index * 7 + j) & 0xFF) for j in range(profile.data_length))
        frame = protect(profile, counter, data)
        statuses.append(receiver.check(frame).status.value)
    return statuses


# ── CRC 코덱·프레임 벡터 ─────────────────────────────────────────────────────
def _codec_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    vectors = run.get("vectors", {})
    crc8 = f"{P.crc8_sae_j1850(b'123456789'):02X}"
    _add(
        checks,
        "crc8_vector",
        "codec",
        "CRC-8/SAE-J1850('123456789') = 0x4B",
        "4B",
        crc8,
        crc8 == "4B" and crc8 == vectors.get("crc8_123456789"),
    )

    crc16 = f"{P.crc16_ccitt_false(b'123456789'):04X}"
    _add(
        checks,
        "crc16_vector",
        "codec",
        "CRC-16/CCITT-FALSE('123456789') = 0x29B1",
        "29B1",
        crc16,
        crc16 == "29B1" and crc16 == vectors.get("crc16_123456789"),
    )

    base = bytes(range(8))
    base_crc8 = P.crc8_sae_j1850(base)
    ok8 = 0
    for bit in range(len(base) * 8):
        buf = bytearray(base)
        buf[bit // 8] ^= 1 << (bit % 8)
        if P.crc8_sae_j1850(bytes(buf)) != base_crc8:
            ok8 += 1
    _add(
        checks,
        "crc8_single_bit",
        "codec",
        "CRC-8 단일 비트 반전 64/64 검출",
        "64/64",
        f"{ok8}/64",
        ok8 == 64,
    )

    base16 = bytes(range(16))
    base_crc16 = P.crc16_ccitt_false(base16)
    ok16 = 0
    for bit in range(len(base16) * 8):
        buf = bytearray(base16)
        buf[bit // 8] ^= 1 << (bit % 8)
        if P.crc16_ccitt_false(bytes(buf)) != base_crc16:
            ok16 += 1
    _add(
        checks,
        "crc16_single_bit",
        "codec",
        "CRC-16 단일 비트 반전 128/128 검출",
        "128/128",
        f"{ok16}/128",
        ok16 == 128,
    )

    f01 = protect(PROFILE_P01, 5, _seq_data(PROFILE_P01))
    _add(
        checks,
        "p01_frame_vector",
        "codec",
        "P01 프레임 벡터 — 카운터 5 · 데이터 00..07 · CRC 0xBB",
        "050001020304050607BB",
        _hex(f01),
        _hex(f01) == "050001020304050607BB"
        and vectors.get("p01_frame_hex") == _hex(f01)
        and vectors.get("p01_crc") == "BB",
    )

    f02 = protect(PROFILE_P02, 7, _seq_data(PROFILE_P02))
    _add(
        checks,
        "p02_frame_vector",
        "codec",
        "P02 프레임 벡터 — 카운터 7 · 데이터 12바이트 · CRC 0x0F",
        "07000102030405060708090A0B0F",
        _hex(f02),
        _hex(f02) == "07000102030405060708090A0B0F"
        and vectors.get("p02_frame_hex") == _hex(f02),
    )

    f05 = protect(PROFILE_P05, 9, _seq_data(PROFILE_P05))
    _add(
        checks,
        "p05_frame_vector",
        "codec",
        "P05 프레임 벡터 — 카운터 9 · 데이터 16바이트 · CRC-16 0x499E",
        "09000102030405060708090A0B0C0D0E0F499E",
        _hex(f05),
        _hex(f05) == "09000102030405060708090A0B0C0D0E0F499E"
        and vectors.get("p05_frame_hex") == _hex(f05),
    )

    collision = protect(PROFILE_P01, 5, _seq_data(PROFILE_P01), data_id=0x0042)
    _add(
        checks,
        "p01_low_nibble_collision",
        "codec",
        "P01 DataID 0x0012→0x0042(하위 니블 동일) → 같은 프레임(구분 불가)",
        "같음",
        "같음" if collision == f01 else "다름",
        collision == f01 and vectors.get("p01_low_nibble_collision_same") is True,
    )

    mismatch = protect(PROFILE_P01, 5, _seq_data(PROFILE_P01), data_id=0x0013)
    _add(
        checks,
        "p01_mismatch_differs",
        "codec",
        "P01 DataID 0x0012→0x0013(하위 니블 다름) → 다른 프레임",
        "다름",
        "다름" if mismatch != f01 else "같음",
        mismatch != f01 and vectors.get("p01_mismatch_differs") is True,
    )

    roundtrip_ok = 0
    for profile, counter in ((PROFILE_P01, 5), (PROFILE_P02, 7), (PROFILE_P05, 9)):
        parsed = P.parse(profile, protect(profile, counter, _seq_data(profile)))
        if parsed.crc_ok and parsed.counter == counter:
            roundtrip_ok += 1
    _add(
        checks,
        "frame_roundtrip",
        "codec",
        "3프로파일 protect → parse 왕복 CRC·카운터 일치",
        "3/3",
        f"{roundtrip_ok}/3",
        roundtrip_ok == 3,
    )

    lengths = (
        PROFILE_P01.frame_length,
        PROFILE_P02.frame_length,
        PROFILE_P05.frame_length,
    )
    _add(
        checks,
        "frame_lengths",
        "codec",
        "프레임 길이 — P01 10 · P02 14 · P05 19바이트",
        "10/14/19",
        "/".join(str(x) for x in lengths),
        lengths == (10, 14, 19),
    )

    a = bytearray(_seq_data(PROFILE_P05))
    a[0] ^= 0xFF
    a[1] ^= 0xFF
    crc_a = P.compute_crc(PROFILE_P05, 9, bytes(a))
    crc_b = P.compute_crc(PROFILE_P05, 9, _seq_data(PROFILE_P05))
    _add(
        checks,
        "p05_offset_skips_prefix",
        "codec",
        "P05 Offset 2 — 앞 2바이트가 달라도 CRC-16 같음",
        "같음",
        "같음" if crc_a == crc_b else "다름",
        crc_a == crc_b,
    )


# ── 수신 상태기 계약 ─────────────────────────────────────────────────────────
def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    receiver = E2eReceiver(PROFILE_P01)
    status_initial = receiver.last_status.value
    _add(
        checks,
        "initial_status",
        "protocol",
        "시작 상태 INITIAL",
        "INITIAL",
        status_initial,
        status_initial == "INITIAL" and receiver.checks == 0,
    )

    seq = _feed(PROFILE_P01, [0, 1, 2, 3])
    _add(
        checks,
        "sync_counter_init",
        "protocol",
        "첫 프레임 카운터 0 = SyncCounterInit → OK",
        "OK",
        seq[0],
        seq[0] == "OK",
    )
    _add(
        checks,
        "ok_delta_one",
        "protocol",
        "카운터 delta 1 연속 → OK 3/3",
        "OK/OK/OK",
        "/".join(seq[1:]),
        seq[1:] == ["OK", "OK", "OK"],
    )

    rep = _feed(PROFILE_P01, [0, 1, 1])
    _add(
        checks,
        "repeated_status",
        "protocol",
        "같은 카운터 반복 → REPEATED",
        "REPEATED",
        rep[-1],
        rep[-1] == "REPEATED",
    )

    skip = _feed(PROFILE_P01, [0, 1, 3])
    _add(
        checks,
        "wrong_sequence_delta",
        "protocol",
        "P01 delta 2 > MaxDeltaCounter 1 → WRONG_SEQUENCE",
        "WRONG_SEQUENCE",
        skip[-1],
        skip[-1] == "WRONG_SEQUENCE",
    )

    resync = _feed(PROFILE_P01, [0, 1, 3, 4])
    _add(
        checks,
        "resync_after_wrong",
        "protocol",
        "WRONG_SEQUENCE 뒤 받은 카운터로 재동기 → 다음 delta 1 은 OK",
        "WRONG_SEQUENCE/OK",
        "/".join(resync[-2:]),
        resync[-2:] == ["WRONG_SEQUENCE", "OK"],
    )

    partial = _feed(PROFILE_P02, [0, 3])
    _add(
        checks,
        "ok_some_lost_p02",
        "protocol",
        "P02 delta 3 ≤ MaxDeltaCounter 3 → OK_SOME_LOST",
        "OK_SOME_LOST",
        partial[-1],
        partial[-1] == "OK_SOME_LOST",
    )

    beyond = _feed(PROFILE_P02, [0, 14])
    _add(
        checks,
        "p02_beyond_window",
        "protocol",
        "P02 delta 14 > WindowSize 10 → WRONG_SEQUENCE",
        "WRONG_SEQUENCE",
        beyond[-1],
        beyond[-1] == "WRONG_SEQUENCE",
    )

    p02_receiver = E2eReceiver(PROFILE_P02)
    p02_receiver.check(protect(PROFILE_P02, 0, _seq_data(PROFILE_P02)))
    result = p02_receiver.check(protect(PROFILE_P02, 0, _seq_data(PROFILE_P02)))
    for _ in range(PROFILE_P02.max_no_new_or_repeated_data - 1):
        result = p02_receiver.check(
            protect(PROFILE_P02, 0, _seq_data(PROFILE_P02))
        )
    exceeded = p02_receiver.check(protect(PROFILE_P02, 0, _seq_data(PROFILE_P02)))
    _add(
        checks,
        "p02_max_no_new_timeout",
        "protocol",
        "P02 반복 16회 → MaxNoNewOrRepeatedData 15 초과 ERROR",
        "ERROR/max_no_new_or_repeated_exceeded",
        f"{exceeded.status.value}/{exceeded.reason}",
        result.status == E2eStatus.REPEATED
        and exceeded.status == E2eStatus.ERROR
        and exceeded.reason == "max_no_new_or_repeated_exceeded",
    )

    p01_receiver = E2eReceiver(PROFILE_P01)
    p01_frame = protect(PROFILE_P01, 0, _seq_data(PROFILE_P01))
    p01_receiver.check(p01_frame)
    p01_results = [p01_receiver.check(p01_frame) for _ in range(20)]
    _add(
        checks,
        "p01_no_max_no_new",
        "protocol",
        "P01 은 MaxNoNewOrRepeatedData 없음 — 반복 20회 모두 REPEATED",
        "20/20 REPEATED",
        f"{sum(1 for r in p01_results if r.status == E2eStatus.REPEATED)}/20",
        all(r.status == E2eStatus.REPEATED for r in p01_results),
    )

    bad = bytearray(protect(PROFILE_P05, 0, _seq_data(PROFILE_P05)))
    bad[3] ^= 0x01
    err = E2eReceiver(PROFILE_P05).check(bytes(bad))
    _add(
        checks,
        "crc_error_status",
        "protocol",
        "1비트 반전 프레임 → ERROR/crc_mismatch",
        "ERROR/crc_mismatch",
        f"{err.status.value}/{err.reason}",
        err.status == E2eStatus.ERROR and err.reason == "crc_mismatch",
    )

    short = E2eReceiver(PROFILE_P01).check(
        protect(PROFILE_P01, 5, _seq_data(PROFILE_P01))[:-1]
    )
    _add(
        checks,
        "length_error_status",
        "protocol",
        "길이 1바이트 짧은 프레임 → ERROR/length",
        "ERROR/length",
        f"{short.status.value}/{short.reason}",
        short.status == E2eStatus.ERROR and short.reason == "length",
    )

    wraps_ok = 0
    for profile in (PROFILE_P01, PROFILE_P02, PROFILE_P05):
        seq_wrap = _feed(profile, [*range(profile.counter_mod), 0, 1])
        if all(status == "OK" for status in seq_wrap):
            wraps_ok += 1
    _add(
        checks,
        "counter_wrap",
        "protocol",
        "카운터 랩(15→0 · 63→0 · 255→0) → 한 바퀴 전부 OK 3/3",
        "3/3",
        f"{wraps_ok}/3",
        wraps_ok == 3,
    )

    within = _feed(PROFILE_P01, [1])
    _add(
        checks,
        "sync_within_delta",
        "protocol",
        "첫 프레임 카운터 1(0+MaxDelta 1) → OK(sync_within_delta)",
        "OK",
        within[0],
        within[0] == "OK",
    )

    mismatch_sync = _feed(PROFILE_P01, [5])
    _add(
        checks,
        "sync_counter_mismatch",
        "protocol",
        "첫 프레임 카운터 5(SyncCounterInit 0 과 delta 5) → WRONG_SEQUENCE",
        "WRONG_SEQUENCE",
        mismatch_sync[0],
        mismatch_sync[0] == "WRONG_SEQUENCE",
    )

    reset_rx = E2eReceiver(PROFILE_P02)
    for counter in range(6):
        reset_rx.check(protect(PROFILE_P02, counter, _seq_data(PROFILE_P02)))
    reset_rx.reset()
    after_reset = reset_rx.check(protect(PROFILE_P02, 0, _seq_data(PROFILE_P02)))
    _add(
        checks,
        "resync_after_reset",
        "protocol",
        "재시작 뒤 카운터 0(SyncCounterInit) → OK",
        "OK/sync_counter_init",
        f"{after_reset.status.value}/{after_reset.reason}",
        after_reset.status == E2eStatus.OK
        and after_reset.reason == "sync_counter_init",
    )

    faulty_rx = E2eReceiver(PROFILE_P02, ReceiverFaults(skip_resync=True))
    for counter in range(10):
        faulty_rx.check(protect(PROFILE_P02, counter, _seq_data(PROFILE_P02)))
    faulty_rx.reset()
    after_fault_reset = faulty_rx.check(
        protect(PROFILE_P02, 0, _seq_data(PROFILE_P02))
    )
    _add(
        checks,
        "skip_resync_fault",
        "protocol",
        "재시작 재동기 결함(skip_resync) → 카운터 0 을 WRONG_SEQUENCE 로 거부",
        "WRONG_SEQUENCE",
        after_fault_reset.status.value,
        after_fault_reset.status == E2eStatus.WRONG_SEQUENCE,
    )

    skip_crc_rx = E2eReceiver(PROFILE_P05, ReceiverFaults(skip_crc_check=True))
    skipped = skip_crc_rx.check(bytes(bad))
    _add(
        checks,
        "skip_crc_fault",
        "protocol",
        "CRC 검사 누락 결함(skip_crc_check) → 반전 프레임을 OK 로 통과",
        "OK",
        skipped.status.value,
        skipped.status == E2eStatus.OK,
    )

    observed: set[str] = set(ALL_STATUSES[:2])
    observed.update([rep[-1], skip[-1], err.status.value, partial[-1]])
    _add(
        checks,
        "six_statuses",
        "protocol",
        "6개 상태(INITIAL · OK · REPEATED · WRONG_SEQUENCE · ERROR · "
        "OK_SOME_LOST) 모두 도달",
        "6/6",
        f"{len(observed & set(ALL_STATUSES))}/6",
        observed >= set(ALL_STATUSES),
    )


# ── 정상 대조 ────────────────────────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run["normal"]
    cfg = run["config"]
    normal_trials = int(cfg["normal_trials"])
    _add(
        checks,
        "normal_anomalies_zero",
        "normal",
        "정상 시퀀스 오탐 0회",
        "0/600",
        f"{normal['anomalies']}/{normal['trials']}",
        int(normal["anomalies"]) == 0 and int(normal["trials"]) == normal_trials * 3,
    )
    _add(
        checks,
        "normal_false_positive_rate",
        "normal",
        "정상 시퀀스 오탐률 0.0 %",
        "0.0 %",
        f"{normal['false_positive_rate_pct']} %",
        float(normal["false_positive_rate_pct"]) == 0.0,
    )
    wilson = float(normal["wilson95_upper_pct"])
    _add(
        checks,
        "normal_wilson_upper",
        "normal",
        "정상 오탐 Wilson 95 % 상한 ≤ 1 %",
        "≤ 1.0 %",
        f"{wilson} %",
        wilson <= 1.0,
    )
    frames_total = int(normal["frames_total"])
    _add(
        checks,
        "normal_frames_total",
        "normal",
        "정상 프레임 240,000 (600회 × 400프레임)",
        "240,000",
        f"{frames_total:,}",
        frames_total == normal_trials * 3 * int(cfg["normal_frames"]) == 240_000,
    )
    per_ok = 0
    per_text = []
    for name in ("P01", "P02", "P05"):
        prof = normal["profiles"][name]
        per_text.append(f"{name} {prof['anomalies']}/{prof['trials']}")
        if (
            int(prof["trials"]) == normal_trials
            and int(prof["anomalies"]) == 0
            and int(prof["frames"]) == normal_trials * int(cfg["normal_frames"])
        ):
            per_ok += 1
    _add(
        checks,
        "normal_per_profile",
        "normal",
        "프로파일별 정상 대조 — P01 · P02 · P05 각 200회 0 이상",
        "3/3",
        f"{per_ok}/3 (" + " · ".join(per_text) + ")",
        per_ok == 3,
    )
    status_counts = normal["status_counts"]
    ok_count = int(status_counts.get("OK", 0))
    _add(
        checks,
        "normal_all_ok",
        "normal",
        "정상 프레임 240,000 전부 상태 OK",
        "240,000 OK",
        f"{ok_count:,} OK · 상태 {len(status_counts)}종",
        ok_count == 240_000 and set(status_counts) == {"OK"},
    )
    wraps = normal["profiles"]
    wrap_text = (
        f"P01 {wraps['P01']['counter_wraps']} · P02 {wraps['P02']['counter_wraps']} · "
        f"P05 {wraps['P05']['counter_wraps']}"
    )
    _add(
        checks,
        "normal_counter_wraps",
        "normal",
        "카운터 랩 6,200회(4,800 · 1,200 · 200) — 랩 구간에서도 OK",
        "6200 (4800/1200/200)",
        wrap_text,
        int(normal["counter_wraps"]) == 6200
        and wraps["P01"]["counter_wraps"] == 4800
        and wraps["P02"]["counter_wraps"] == 1200
        and wraps["P05"]["counter_wraps"] == 200,
    )
    deltas = [int(wraps[name]["max_ok_delta"]) for name in ("P01", "P02", "P05")]
    _add(
        checks,
        "normal_max_delta_one",
        "normal",
        "정상 OK 상태의 최대 delta = 1",
        "1/1/1",
        "/".join(str(d) for d in deltas),
        deltas == [1, 1, 1],
    )
    _add(
        checks,
        "normal_crc_pass",
        "normal",
        "정상 프레임 CRC 통과율 100 %",
        "100.0 %",
        f"{normal['crc_pass_pct']} %",
        normal["crc_pass_pct"] == 100.0,
    )


# ── 결함 시나리오 ────────────────────────────────────────────────────────────
def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    scenarios = run["scenarios"]
    order = run["scenario_order"]
    for key in order:
        scn = scenarios[key]
        detection = scn["detection"]
        trials = int(scn["trials"])
        detected = int(scn["detected"])
        if detection == "detected":
            _add(
                checks,
                f"scn_{key}_detected",
                "scenario",
                f"{key} 탐지 {trials}/{trials}",
                f"{trials}/{trials}",
                f"{detected}/{trials}",
                detected == trials and float(scn["detection_rate_pct"]) == 100.0,
            )
            statuses = scn["first_status_counts"]
            ok_status = (
                statuses == {scn["expected_status"]: trials}
                and scn["expected_status"] in ALL_STATUSES
            )
            _add(
                checks,
                f"scn_{key}_first_status",
                "scenario",
                f"{key} 첫 이상 상태 = {scn['expected_status']}",
                scn["expected_status"],
                " · ".join(f"{k} {v}" for k, v in statuses.items()) or "-",
                ok_status,
            )
            reasons = scn["first_reason_counts"]
            ok_reason = reasons == {scn["expected_reason"]: trials}
            _add(
                checks,
                f"scn_{key}_first_reason",
                "scenario",
                f"{key} 첫 이상 사유 = {scn['expected_reason']}",
                scn["expected_reason"],
                " · ".join(f"{k} {v}" for k, v in reasons.items()) or "-",
                ok_reason,
            )
            lat = scn["latency_ms"]
            window = next(
                (
                    spec.latency_window_ms
                    for spec in P.SCENARIOS
                    if spec.key == key
                ),
                None,
            )
            in_window = (
                lat is not None
                and window is not None
                and float(window[0]) <= float(lat["median"]) <= float(window[1])
            )
            _add(
                checks,
                f"scn_{key}_latency",
                "scenario",
                f"{key} 지연 중앙 ms 가 창 안",
                f"{window[0]}~{window[1]} ms" if window else "-",
                f"{lat['median']} ms ({lat['min']}~{lat['max']})"
                if lat is not None
                else "검출 없음",
                in_window,
            )
            _add(
                checks,
                f"scn_{key}_control",
                "scenario",
                f"{key} 같은 시드 정상 대조 오탐 0/{trials}",
                f"0/{trials}",
                f"{scn['control_false_alarms']}/{scn['control_trials']}",
                int(scn["control_false_alarms"]) == 0
                and int(scn["control_trials"]) == trials,
            )
        else:
            _add(
                checks,
                f"scn_{key}_limitation_undetected",
                "scenario",
                f"{key} 한계 시나리오 — 상태만 보는 검증기로 미탐 0/{trials}",
                f"0/{trials}",
                f"{detected}/{trials}",
                detected == 0 and scn["latency_ms"] is None,
            )
            _add(
                checks,
                f"scn_{key}_limitation_status",
                "scenario",
                f"{key} 한계 시나리오 — 수신 상태는 OK",
                "OK",
                " · ".join(
                    f"{k} {v}" for k, v in scn["first_status_counts"].items()
                )
                or "이상 없음(OK)",
                scn["expected_status"] == "OK" and not scn["first_status_counts"],
            )
            _add(
                checks,
                f"scn_{key}_limitation_control",
                "scenario",
                f"{key} 대조 오탐 0/{trials}",
                f"0/{trials}",
                f"{scn['control_false_alarms']}/{scn['control_trials']}",
                int(scn["control_false_alarms"]) == 0,
            )


# ── 설정·합계 계약 ───────────────────────────────────────────────────────────
def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    cfg = run["config"]
    totals = run["totals"]
    scenario_count = len(run["scenario_order"])
    _add(
        checks,
        "scenario_count_ge_10",
        "contract",
        "결함 주입 시나리오 10종 이상",
        ">= 10",
        str(scenario_count),
        scenario_count >= 10 and scenario_count == len(P.SCENARIOS),
    )
    _add(
        checks,
        "fault_kinds_count",
        "contract",
        "서로 다른 결함 종류 14종",
        "14",
        str(int(run["fault_kind_count"])),
        int(run["fault_kind_count"]) == len(set(run["fault_kinds"])) == 14,
    )
    _add(
        checks,
        "seed_contract",
        "contract",
        "고정 시드 20261227",
        "20261227",
        str(cfg["base_seed"]),
        int(cfg["base_seed"]) == M.BASE_SEED == 20261227,
    )
    timing_ok = (
        float(cfg["frame_period_ms"]) == 10.0
        and int(cfg["normal_frames"]) == 400
        and int(cfg["fault_frames"]) == 60
        and int(cfg["onset_frame"]) == 10
        and float(cfg["arrival_jitter_ms"]) == 0.5
        and float(cfg["delayed_arrival_ms"]) == 95.0
        and float(cfg["reset_at_ms"]) == 95.0
    )
    _add(
        checks,
        "timing_contract",
        "contract",
        "시간 계약 — 주기 10 ms · 정상 400 · 결함 60프레임 · 지터 0.5 ms",
        "10/400/60/10/0.5/95/95",
        f"{cfg['frame_period_ms']}/{cfg['normal_frames']}/"
        f"{cfg['fault_frames']}/{cfg['onset_frame']}/"
        f"{cfg['arrival_jitter_ms']}/{cfg['delayed_arrival_ms']}/"
        f"{cfg['reset_at_ms']}",
        timing_ok,
    )

    profiles = cfg["profiles"]
    expected = {
        "P01": ("0x0012", 8, 1, 0, 10, 0, 0, 16, "CRC-8/SAE-J1850", 8, 10),
        "P02": ("0x1234", 12, 3, 0, 10, 15, 0, 64, "CRC-8/SAE-J1850", 8, 14),
        "P05": ("0x2234", 16, 1, 0, 10, 0, 2, 256, "CRC-16/CCITT-FALSE", 16, 19),
    }
    matched = 0
    for name, exp in expected.items():
        p = profiles.get(name, {})
        got = (
            p.get("data_id"),
            p.get("data_length"),
            p.get("max_delta_counter"),
            p.get("sync_counter_init"),
            p.get("window_size"),
            p.get("max_no_new_or_repeated_data"),
            p.get("offset"),
            p.get("counter_mod"),
            p.get("crc"),
            p.get("crc_bits"),
            p.get("frame_length"),
        )
        if got == exp:
            matched += 1
    _add(
        checks,
        "profile_contract",
        "contract",
        "프로파일 파라미터 — P01(0x0012·MaxDelta 1) · "
        "P02(0x1234·3·Window 10·MaxNoNew 15) · P05(0x2234·Offset 2·CRC-16)",
        "3/3",
        f"{matched}/3",
        matched == 3,
    )

    catalog = [row["status"] for row in run["status_catalog"]]
    _add(
        checks,
        "status_catalog",
        "contract",
        "상태 카탈로그 6종",
        "/".join(ALL_STATUSES),
        "/".join(catalog),
        sorted(catalog) == sorted(ALL_STATUSES),
    )

    fault_trials = int(cfg["fault_trials"])
    totals_ok = (
        int(totals["fault_scenarios"]) == scenario_count
        and int(totals["fault_trials"]) == scenario_count * fault_trials == 2800
        and int(totals["detected"]) == 2400
        and int(totals["detected_only_trials"]) == 2400
        and int(totals["detected_only_hits"]) == 2400
        and float(totals["detected_only_rate_pct"]) == 100.0
        and int(totals["limitation_scenarios"]) == 2
        and sorted(totals["limitation_keys"])
        == ["crc_check_skipped", "dataid_low_nibble_collision"]
        and int(totals["control_trials"]) == 2800
        and int(totals["control_false_alarms"]) == 0
        and int(totals["normal_trials"]) == 600
        and int(totals["normal_anomalies"]) == 0
    )
    _add(
        checks,
        "totals_contract",
        "contract",
        "합계 — 검출 대상 2,400/2,400(100 %) · 한계 2종 · 대조 오탐 0/2,800 · "
        "정상 0/600",
        "2400/2400 · 0/2800 · 0/600",
        f"{totals['detected_only_hits']}/{totals['detected_only_trials']} · "
        f"{totals['control_false_alarms']}/{totals['control_trials']} · "
        f"{totals['normal_anomalies']}/{totals['normal_trials']}",
        totals_ok,
    )

    no_new = run["scenarios"].get("no_new_data_timeout", {})
    late = no_new.get("late_ms")
    _add(
        checks,
        "no_new_data_exceeded_at",
        "contract",
        "MaxNoNewOrRepeatedData 초과 시점 — onset 뒤 150 ms (frame 25)",
        "150.0~151.0 ms",
        f"{late['median']} ms ({late['min']}~{late['max']})"
        if late is not None
        else "-",
        late is not None
        and 150.0 <= float(late["median"]) <= 151.5
        and int(no_new.get("detected", 0)) == 200,
    )


def _replay_check(checks: list[dict[str, Any]], base_seed: int) -> None:
    """같은 시드 두 번 → 같은 프레임·같은 탐지·같은 지연(결정론)."""
    spec = P.SCENARIO_BY_KEY["delayed_out_of_order"]
    profile = P.PROFILES[spec.profile_name]
    seed = M._trial_seed(base_seed, 777, 0)
    rng_a = SplitMix64(seed)
    events_a, resets_a = M._build_fault_stream(profile, spec, rng_a)
    trace_a = M._run_trace(profile, events_a, resets_a, ReceiverFaults())
    rng_b = SplitMix64(seed)
    events_b, resets_b = M._build_fault_stream(profile, spec, rng_b)
    trace_b = M._run_trace(profile, events_b, resets_b, ReceiverFaults())
    same = (
        [f for _, f in events_a] == [f for _, f in events_b]
        and trace_a.first_anomaly_ms == trace_b.first_anomaly_ms
        and trace_a.first_anomaly_status == trace_b.first_anomaly_status
        and trace_a.first_anomaly_reason == trace_b.first_anomaly_reason
    )
    _add(
        checks,
        "deterministic_replay",
        "replay",
        "같은 시드 재실행 → 같은 프레임·탐지 상태·지연",
        "동일",
        "동일" if same else "다름",
        same and trace_a.first_anomaly_ms is not None,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _codec_checks(checks, run)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    base_seed = int(run.get("config", {}).get("base_seed", M.BASE_SEED))
    _replay_check(checks, base_seed)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #3 — 가상 AUTOSAR E2E Profile 1·2·5 종단간 보호 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 프로파일 | 결함 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |",
        "|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        lines.append(
            f"| {key} | {scn['profile']} | {scn['fault_kind']} "
            f"| {scn['detected']}/{scn['trials']} | {lat_text} "
            f"| {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 시퀀스: 이상 {normal['anomalies']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 프레임 {normal['frames_total']:,} · "
        f"카운터 랩 {normal['counter_wraps']}회"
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
    parser = argparse.ArgumentParser(description="차량 SW QA #3 E2E 보호 게이트")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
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
        "experiment": "vehicle_sw/e2e_protection",
        "title": "차량 SW QA #3: 가상 AUTOSAR E2E Profile 1·2·5 종단간 보호 검증과 "
        "결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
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
