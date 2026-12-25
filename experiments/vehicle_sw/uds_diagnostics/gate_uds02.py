"""차량 SW QA #2 게이트 — 가상 UDS 진단·DTC·NRC 결함 주입의 수치 계약.

`uds_sim.run_experiment()` 결과(run.json)를 입력으로 ISO-TP 코덱·프로토콜
계약·정상 대조·결함 시나리오 17종·정상 대조 오탐·재현·설정 계약을 채점하고
`gate.json` 과 텍스트 요약을 남긴다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/uds_diagnostics/gate_uds02.py \\
        --json reports/vehicle-sw-uds02/run.json \\
        --gate-json reports/vehicle-sw-uds02/gate.json \\
        --txt reports/vehicle-sw-uds02/gate-run.txt
    python3 experiments/vehicle_sw/uds_diagnostics/gate_uds02.py \\
        --from-json reports/vehicle-sw-uds02/run.json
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

from experiments.vehicle_sw.uds_diagnostics import isotp
from experiments.vehicle_sw.uds_diagnostics import uds_server as S
from experiments.vehicle_sw.uds_diagnostics import uds_sim as M
from experiments.vehicle_sw.uds_diagnostics.isotp import (
    IsotpLengthError,
    IsoTpReassembler,
    IsotpSequenceError,
)
from experiments.vehicle_sw.uds_diagnostics.uds_server import UdsServer

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-uds02" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-uds02" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-uds02" / "gate-run.txt"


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


# ── ISO-TP 코덱 계약 ─────────────────────────────────────────────────────────
def _isotp_checks(checks: list[dict[str, Any]]) -> None:
    sf = isotp.encode_isotp(bytes([0x22, 0xF1, 0x90]))
    sf_ok = len(sf) == 1 and _hex(sf[0]) == "0322F190CCCCCCCC"
    _add(
        checks,
        "sf_pci_vector",
        "isotp",
        "SF PCI 벡터 — 03 22 F1 90 + 0xCC 패딩 4바이트",
        "03 22 F1 90 CC CC CC CC",
        _hex(sf[0]) if sf else "-",
        sf_ok,
    )

    sf_pass = 0
    for length in range(1, isotp.SF_MAX_PAYLOAD + 1):
        payload = bytes(range(0x10, 0x10 + length))
        frames = isotp.encode_isotp(payload)
        reasm = IsoTpReassembler()
        got = reasm.feed(frames[0])
        if len(frames) == 1 and got == payload:
            sf_pass += 1
    _add(
        checks,
        "sf_roundtrip",
        "isotp",
        "단일 프레임 1~7바이트 왕복",
        "7/7",
        f"{sf_pass}/7",
        sf_pass == 7,
    )

    mf_payload = bytes(range(20))
    mf_frames = isotp.encode_isotp(mf_payload)
    mf_headers = (
        f"{_hex(mf_frames[0][:2])} · {mf_frames[1][0]:02X} · {mf_frames[2][0]:02X}"
    )
    _add(
        checks,
        "mf_pci_vector",
        "isotp",
        "멀티 프레임 PCI 벡터 — 20바이트 FF(0x1014) · CF 0x21 · 0x22",
        "1014 · 21 · 22",
        mf_headers,
        mf_headers == "1014 · 21 · 22" and len(mf_frames) == 3,
    )

    lengths = (8, 12, 20, 64, 120, 300)
    mf_pass = 0
    for length in lengths:
        payload = bytes((i * 7 + 3) & 0xFF for i in range(length))
        frames = isotp.encode_isotp(payload)
        reasm = IsoTpReassembler()
        got = None
        for frame in frames:
            got = reasm.feed(frame)
        if got == payload:
            mf_pass += 1
    _add(
        checks,
        "mf_roundtrip",
        "isotp",
        "멀티 프레임 6종(8·12·20·64·120·300바이트) 왕복",
        "6/6",
        f"{mf_pass}/6",
        mf_pass == 6,
    )

    long_frames = isotp.encode_isotp(bytes(120))
    seqs = [frame[0] & 0x0F for frame in long_frames[1:]]
    wrap_ok = seqs[:17] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 0, 1]
    _add(
        checks,
        "mf_seq_wrap",
        "isotp",
        "CF 시퀀스 1..15→0 랩 — 120바이트(CF 17장)",
        "1..15→0→1",
        f"CF {len(seqs)}장 · [{seqs[13]}..{seqs[16]}]",
        wrap_ok and len(seqs) == 17,
    )

    pad_frames = isotp.encode_isotp(bytes(range(120)))
    pad_ok = all(len(frame) == isotp.CAN_FRAME_BYTES for frame in pad_frames)
    pad_tail = _hex(pad_frames[-1][-2:])
    _add(
        checks,
        "frame_padding",
        "isotp",
        "모든 프레임 8바이트 · 남는 바이트 0xCC(120바이트 마지막 CF)",
        "8 bytes · CC 패딩",
        f"8 bytes={'ok' if pad_ok else 'x'} · 마지막 2바이트 {pad_tail}",
        pad_ok and pad_tail == "CCCC",
    )

    reasm = IsoTpReassembler()
    reasm.feed(mf_frames[0])
    seq_error_ok = False
    try:
        bad = bytes([0x22]) + mf_frames[1][1:]
        reasm.feed(bad)
    except IsotpSequenceError as exc:
        seq_error_ok = exc.expected == 1 and exc.got == 2
    _add(
        checks,
        "sequence_error_detected",
        "isotp",
        "CF 시퀀스 불일치(기대 1 · 수신 2) → IsotpSequenceError",
        "IsotpSequenceError(1, 2)",
        "검출" if seq_error_ok else "미검출",
        seq_error_ok,
    )

    max_ok = len(isotp.encode_isotp(bytes(4095))) == 1 + 584 + 1
    too_long_rejected = False
    empty_rejected = False
    try:
        isotp.encode_isotp(bytes(4096))
    except IsotpLengthError:
        too_long_rejected = True
    try:
        isotp.encode_isotp(b"")
    except IsotpLengthError:
        empty_rejected = True
    _add(
        checks,
        "length_guard",
        "isotp",
        "FF_DL 12비트 경계 — 4,095 허용 · 4,096 거부 · 빈 페이로드 거부",
        "허용 / 거부 / 거부",
        f"{'허용' if max_ok else '거부'} / "
        f"{'거부' if too_long_rejected else '허용'} / "
        f"{'거부' if empty_rejected else '허용'}",
        max_ok and too_long_rejected and empty_rejected,
    )

    fc = isotp.flow_control(isotp.FLOW_STATUS_CTS, 0, int(M.ST_MIN_MS))
    _add(
        checks,
        "flow_control_vector",
        "isotp",
        "흐름 제어 CTS · BS 0 · STmin 5 → 30 00 05 + 0xCC 패딩",
        "300005CCCCCCCCCC",
        _hex(fc),
        _hex(fc) == "300005CCCCCCCCCC",
    )


# ── 프로토콜 계약(정상 서버 직접 호출) ───────────────────────────────────────
def _nrc_of(plan: S.ReplyPlan) -> int | None:
    if plan.final is None or len(plan.final) < 3:
        return None
    if plan.final[0] != S.SID_NEGATIVE_RESPONSE:
        return None
    return plan.final[2]


def _protocol_checks(checks: list[dict[str, Any]]) -> None:
    server = UdsServer(20261226)
    cases: tuple[tuple[str, bytes, int], ...] = (
        ("nrc_service_not_supported", bytes([0x2E, 0xF1, 0x90, 0x00]), 0x11),
        ("nrc_subfunction_not_supported", bytes([0x10, 0x05]), 0x12),
        ("nrc_incorrect_length", bytes([0x10]), 0x13),
        ("nrc_security_denied", bytes([0x22, 0xF1, 0xA0]), 0x33),
        ("nrc_service_not_in_session", bytes([0x14, 0xFF, 0xFF, 0xFF]), 0x7F),
        ("nrc_subfunction_not_in_session", bytes([0x27, 0x01]), 0x7E),
        ("nrc_request_out_of_range", bytes([0x22, 0xFF, 0xFF]), 0x31),
    )
    for cid, payload, expected in cases:
        plan = server.handle(payload, 0.0)
        got = _nrc_of(plan)
        _add(
            checks,
            cid,
            "protocol",
            f"{S.NRC_NAMES[expected]} — {payload.hex().upper()}",
            f"0x{expected:02X}",
            f"0x{got:02X}" if got is not None else "positive",
            got == expected,
        )

    speed_server = UdsServer(20261227)
    speed_server.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    speed_server.vehicle_speed_kph = 30.0
    plan = speed_server.handle(M.req_clear_dtc(), 1.0)
    got = _nrc_of(plan)
    _add(
        checks,
        "nrc_conditions_not_correct",
        "protocol",
        "차속 30 km/h 에서 ClearDTC → conditionsNotCorrect",
        "0x22",
        f"0x{got:02X}" if got is not None else "positive",
        got == 0x22,
    )

    srv = UdsServer(20261228)
    plan = srv.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    expected_resp = bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    _add(
        checks,
        "session_control_positive",
        "protocol",
        "Extended 진입 응답 — P2 50 ms(0x0032) · P2* 500 ms 단위(0x01F4)",
        "50 03 00 32 01 F4",
        " ".join(f"{b:02X}" for b in (plan.final or b"")),
        plan.final == expected_resp,
    )

    srv = UdsServer(20261229)
    srv.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    r_did = _nrc_of(srv.handle(M.req_read_did(0xF1A0), 5000.1))
    r_seed = _nrc_of(srv.handle(M.req_security_seed(), 5001.0))
    srv2 = UdsServer(20261230)
    srv2.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    srv2.handle(M.req_tester_present(), 4000.0)
    r_clear = srv2.handle(M.req_clear_dtc(), 6000.0).final
    actual = (
        f"0x{r_did:02X}" if r_did is not None else "positive"
    ) + " / " + (
        f"0x{r_seed:02X}" if r_seed is not None else "positive"
    ) + " / " + ("0x54" if r_clear == bytes([0x54]) else "other")
    _add(
        checks,
        "session_timeout_downgrade",
        "protocol",
        "S3 5,000 ms 초과 → Default 복귀(0x33·0x7E) · TesterPresent 가 S3 연장(0x54)",
        "0x33 / 0x7E / 0x54",
        actual,
        r_did == 0x33 and r_seed == 0x7E and r_clear == bytes([0x54]),
    )

    srv = UdsServer(20261231)
    suppress_plan = srv.handle(bytes([0x3E, 0x80]), 0.0)
    _add(
        checks,
        "tester_present_suppress",
        "protocol",
        "TesterPresent 0x3E 0x80(긍정 응답 억제 비트) → 응답 없음",
        "no response",
        "no response" if suppress_plan.final is None else _hex(suppress_plan.final),
        suppress_plan.final is None,
    )

    vector_key = S.mock_key_from_seed(0x12345678)
    _add(
        checks,
        "seed_key_vector",
        "protocol",
        "모의 Seed→Key 벡터 — seed 0x12345678 → key 0x1CD09558"
        "(좌회전 5 · XOR 0x5A5A5A5A)",
        "0x1CD09558",
        f"0x{vector_key:08X}",
        vector_key == 0x1CD09558,
    )

    srv = UdsServer(20261232)
    srv.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    now = 1.0
    unlock_ok = False
    for _ in range(S.SECURITY_FAIL_ATTEMPTS):
        seed_plan = srv.handle(M.req_security_seed(), now)
        if seed_plan.final is None or seed_plan.final[:2] != bytes([0x67, 0x01]):
            break
        seed_value = int.from_bytes(seed_plan.final[2:6], "big")
        wrong_key = S.mock_key_from_seed(seed_value) ^ 1
        srv.handle(M.req_security_key(wrong_key), now + 1.0)
        now += 2.0
    locked_nrc = _nrc_of(srv.handle(M.req_security_seed(), now))
    lock_until = srv.security_lock_until_ms
    lock_t = now - 1.0
    srv.handle(M.req_tester_present(), lock_t + 4000.0)
    srv.handle(M.req_tester_present(), lock_t + 8000.0)
    released_plan = srv.handle(M.req_security_seed(), lock_until + 1.0)
    released_ok = (
        released_plan.final is not None
        and released_plan.final[:2] == bytes([0x67, 0x01])
        and _hex(released_plan.final[2:6]) != "00000000"
    )
    if released_ok and locked_nrc == 0x37:
        unlock_ok = True
    _add(
        checks,
        "security_lockout_contract",
        "protocol",
        "틀린 키 3회 → Seed 요청 0x37 → 10,000 ms 경과"
        "(TesterPresent 유지) → Seed 재발급",
        "0x37 → 67 01",
        f"{'0x37' if locked_nrc == 0x37 else locked_nrc} → "
        f"{'67 01' if released_ok else 'failed'}",
        unlock_ok,
    )

    deb = UdsServer(20261233)
    deb.handle(M.req_session(S.SESSION_EXTENDED), 0.0)
    t = 1.0
    for _ in range(S.CONFIRM_THRESHOLD):
        deb.sample_dtc(0, True, t)
        t += 10.0
    status_confirm = deb.dtcs[0].status
    for _ in range(S.HEAL_THRESHOLD):
        deb.sample_dtc(0, False, t)
        t += 10.0
    status_heal = deb.dtcs[0].status
    failed_at = deb.dtcs[0].failed_at_sample
    confirmed_at = deb.dtcs[0].confirmed_at_sample
    deb.handle(M.req_clear_dtc(), t)
    status_clear = deb.dtcs[0].status
    deb_ok = (
        status_confirm == 0xAF
        and status_heal == 0x28
        and status_clear == 0x00
        and failed_at == S.FAIL_THRESHOLD
        and confirmed_at == S.CONFIRM_THRESHOLD
    )
    _add(
        checks,
        "dtc_debounce_contract",
        "protocol",
        "DTC 디바운스 — 3표본 Failed · 6표본 Confirmed(0xAF) · "
        "정상 3표본 Healed(0x28) · Clear 0x00",
        "3/6 · 0xAF → 0x28 → 0x00",
        f"{S.FAIL_THRESHOLD}/{S.CONFIRM_THRESHOLD} · "
        f"0x{status_confirm:02X} → 0x{status_heal:02X} → 0x{status_clear:02X}",
        deb_ok,
    )


# ── 정상 대조 · DTC 수명주기 계약 ────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    normal = run["normal"]
    anomalies = int(normal["anomalies"])
    _add(
        checks,
        "normal_anomalies_zero",
        "normal",
        "정상 진단 시퀀스 12요청 × 200회 이상 0회",
        "0",
        str(anomalies),
        anomalies == 0,
    )
    upper = float(normal["wilson95_upper_pct"])
    _add(
        checks,
        "normal_wilson_upper",
        "normal",
        "정상 시퀀스 이상률 Wilson 95 % 상한 ≤ 2.0 %",
        "<= 2.0 %",
        f"{upper} %",
        upper <= 2.0,
    )
    trials = int(normal["trials"])
    requests_total = int(normal["requests_total"])
    _add(
        checks,
        "normal_requests_total",
        "normal",
        "정상 요청 수 — 시행 × 12요청",
        f"{trials * 12:,}",
        f"{requests_total:,}",
        requests_total == trials * 12 and int(normal["requests_per_trial"]) == 12,
    )
    _add(
        checks,
        "normal_timeouts_zero",
        "normal",
        "정상 요청 타임아웃 0회",
        "0",
        str(normal["timeouts"]),
        int(normal["timeouts"]) == 0,
    )
    pending = int(normal["pending_seen"])
    _add(
        checks,
        "normal_pending_contract",
        "normal",
        "느린 서비스 2종(Seed·ReadDTC) × 시행 = 0x78 ResponsePending 관측",
        str(trials * 2),
        str(pending),
        pending == trials * 2,
    )
    multiframe = int(normal["multiframe_responses"])
    _add(
        checks,
        "normal_multiframe_contract",
        "normal",
        "멀티 프레임 응답 3종(VIN·부품 번호·보호 DID) × 시행 = FF+CF 관측",
        str(trials * 3),
        str(multiframe),
        multiframe == trials * 3,
    )
    fast_max = float(normal["fast_max_ms"])
    _add(
        checks,
        "normal_fast_within_p2",
        "normal",
        "빠른 응답 최대 지연 < P2 50 ms",
        "< 50.0 ms",
        f"{fast_max} ms",
        fast_max < S.P2_MS,
    )
    slow_max = float(normal["slow_max_ms"])
    _add(
        checks,
        "normal_slow_within_p2star",
        "normal",
        "느린 응답(0x78 뒤 최종) 최대 지연 — P2 50 ms 초과 · P2* 5,000 ms 이하",
        "50 < x < 5000 ms",
        f"{slow_max} ms",
        S.P2_MS < slow_max < S.P2_STAR_MS,
    )

    normal_dtc = run["normal_dtc"]
    dtc_anomalies = int(normal_dtc["anomalies"])
    _add(
        checks,
        "normal_dtc_anomalies_zero",
        "normal",
        "정상 DTC 수명주기(실패 6 → 정상 3 → 소거) × 200회 이상 0회",
        "0",
        str(dtc_anomalies),
        dtc_anomalies == 0 and float(normal_dtc["wilson95_upper_pct"]) <= 2.0,
    )
    detail = normal_dtc["detail"]
    dtc_actual = (
        f"{detail['failed_at_sample']}/{detail['confirmed_at_sample']}/"
        f"{detail['healed_at_sample']} · {detail['status_after_confirm']} → "
        f"{detail['status_after_heal']} · records {detail['cleared_records']}"
    )
    dtc_ok = (
        detail["failed_at_sample"] == S.FAIL_THRESHOLD
        and detail["confirmed_at_sample"] == S.CONFIRM_THRESHOLD
        and detail["healed_at_sample"] == S.CONFIRM_THRESHOLD + S.HEAL_THRESHOLD
        and detail["status_after_confirm"] == "0xAF"
        and detail["status_after_heal"] == "0x28"
        and detail["cleared_records"] == 0
        and bool(detail["clear_ok"])
    )
    _add(
        checks,
        "normal_dtc_status_contract",
        "normal",
        "정상 DTC 상태 바이트 — Confirmed 0xAF → Healed 0x28 → Clear 뒤 기록 0건",
        "3/6/9 · 0xAF → 0x28 · records 0",
        dtc_actual,
        dtc_ok,
    )


# ── 결함 시나리오 계약 ───────────────────────────────────────────────────────
def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    for key in run["scenario_order"]:
        scn = run["scenarios"][key]
        trials = int(scn["trials"])
        detected = int(scn["detected"])
        expected_reason = str(scn["expected_reason"])
        reasons = scn["reason_counts"]
        det_ok = (
            detected == trials
            and int(scn["missed"]) == 0
            and reasons == {expected_reason: trials}
            and float(scn["detection_rate_pct"]) == 100.0
        )
        _add(
            checks,
            f"{key}_detection",
            "scenario",
            f"{key}: 탐지율 100 % · 사유 {expected_reason}",
            f"{trials}/{trials} {expected_reason}",
            f"{detected}/{trials} {reasons}",
            det_ok,
        )
        latency = scn["latency_ms"]
        window = scn["latency_window_ms"]
        low, high = float(window[0]), float(window[1])
        if latency is None:
            _add(
                checks,
                f"{key}_latency",
                "scenario",
                f"{key}: 탐지 지연 창 {low}~{high} ms",
                f"{low}~{high} ms",
                "검출 없음",
                False,
            )
        else:
            lat_min = float(latency["min"])
            lat_med = float(latency["median"])
            lat_max = float(latency["max"])
            lat_ok = low <= lat_min and lat_max <= high and low <= lat_med <= high
            _add(
                checks,
                f"{key}_latency",
                "scenario",
                f"{key}: 탐지 지연 창 {low}~{high} ms",
                f"{low}~{high} ms",
                f"중앙 {lat_med} · {lat_min}~{lat_max} ms",
                lat_ok,
            )


def _control_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    for key in run["scenario_order"]:
        scn = run["scenarios"][key]
        trials = int(scn["control_trials"])
        false_alarms = int(scn["control_false_alarms"])
        ok = (
            trials == int(scn["trials"])
            and false_alarms == 0
            and scn["control_reason_counts"] == {}
            and float(scn["control_wilson95_upper_pct"]) <= 2.0
        )
        _add(
            checks,
            f"{key}_control",
            "control",
            f"{key}: 같은 시드 정상 대조 오탐 0회",
            "0",
            f"{false_alarms}/{trials} {scn['control_reason_counts']}",
            ok,
        )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    cfg = run["config"]
    debounce = cfg["debounce"]
    channel = cfg["channel"]
    config_ok = (
        float(cfg["p2_ms"]) == 50.0
        and float(cfg["p2_star_ms"]) == 5000.0
        and float(cfg["s3_ms"]) == 5000.0
        and float(cfg["n_cr_ms"]) == 1000.0
        and float(cfg["security_lockout_ms"]) == 10000.0
        and int(cfg["security_fail_attempts"]) == 3
        and int(debounce["fail_threshold"]) == 3
        and int(debounce["confirm_threshold"]) == 6
        and int(debounce["heal_threshold"]) == 3
    )
    actual_config = (
        f"P2 {cfg['p2_ms']:g} · P2* {cfg['p2_star_ms']:g} · S3 {cfg['s3_ms']:g} · "
        f"N_Cr {cfg['n_cr_ms']:g} · lock {cfg['security_lockout_ms']:g}/"
        f"{cfg['security_fail_attempts']} · "
        f"F{debounce['fail_threshold']} C{debounce['confirm_threshold']} "
        f"H{debounce['heal_threshold']}"
    )
    _add(
        checks,
        "config_contract",
        "contract",
        "타이머·보안·디바운스 문턱 — P2 50 · P2* 5000 · S3 5000 · "
        "N_Cr 1000 · 잠금 10000/3 · F3 C6 H3",
        "50/5000/5000/1000/10000/3/3/6/3",
        actual_config,
        config_ok,
    )
    channel_ok = (
        channel["frame_bytes"] == 8
        and channel["sf_max_payload"] == 7
        and channel["ff_max_payload"] == 4095
        and channel["padding"] == "0xCC"
        and channel["request_id"] == "0x7E0"
        and channel["response_id"] == "0x7E8"
    )
    _add(
        checks,
        "channel_contract",
        "contract",
        "채널 계약 — 8바이트 · SF 7 · FF 4,095 · 0xCC · 0x7E0/0x7E8",
        "8/7/4095/0xCC/0x7E0/0x7E8",
        f"{channel['frame_bytes']}/{channel['sf_max_payload']}/"
        f"{channel['ff_max_payload']}/{channel['padding']}/"
        f"{channel['request_id']}/{channel['response_id']}",
        channel_ok,
    )
    scenario_count = len(run["scenario_order"])
    _add(
        checks,
        "scenario_count_ge_6",
        "contract",
        "결함 주입 시나리오 6종 이상",
        ">= 6",
        str(scenario_count),
        scenario_count >= 6,
    )
    fault_kinds = int(run["fault_kind_count"])
    _add(
        checks,
        "fault_kinds_ge_6",
        "contract",
        "서로 다른 결함 종류 6종 이상",
        ">= 6",
        str(fault_kinds),
        fault_kinds >= 6 and fault_kinds == len(run["fault_kinds"]),
    )
    totals = run["totals"]
    fault_trials = int(cfg["fault_trials"])
    totals_ok = (
        int(totals["fault_scenarios"]) == scenario_count
        and int(totals["fault_trials"]) == scenario_count * fault_trials
        and int(totals["detected"]) == scenario_count * fault_trials
        and int(totals["control_trials"]) == scenario_count * fault_trials
        and int(totals["control_false_alarms"]) == 0
        and int(totals["normal_anomalies"]) == 0
        and int(totals["normal_dtc_anomalies"]) == 0
    )
    _add(
        checks,
        "totals_contract",
        "contract",
        "합계 — 결함 시나리오 전부 탐지 · 정상 대조 오탐 0 · 정상 대조 이상 0",
        f"{scenario_count * fault_trials}/{scenario_count * fault_trials} · 오탐 0",
        f"{totals['detected']}/{totals['fault_trials']} · "
        f"대조 오탐 {totals['control_false_alarms']}",
        totals_ok,
    )


def _replay_check(checks: list[dict[str, Any]], base_seed: int) -> None:
    """같은 시드 두 번 → 같은 탐지·사유·지연(결정론)."""
    seed = base_seed + 9_000_000
    first = M.run_trial("dtc_debounce_chatter", seed, faults_on=True)
    second = M.run_trial("dtc_debounce_chatter", seed, faults_on=True)
    signature = (first.detected, first.reason, first.latency_ms)
    other = (second.detected, second.reason, second.latency_ms)
    _add(
        checks,
        "deterministic_replay",
        "replay",
        "같은 시드 재실행 → 같은 탐지·사유·지연",
        "동일",
        "동일" if signature == other else f"{signature} != {other}",
        signature == other,
    )


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run.json payload → 검사 목록."""
    checks: list[dict[str, Any]] = []
    _isotp_checks(checks)
    _protocol_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _control_checks(checks, run)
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
        "### 차량 SW QA #2 — 가상 UDS 진단·DTC 디바운싱·NRC 결함 주입 게이트 — "
        f"{summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 결함 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |",
        "|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음"
        )
        lines.append(
            f"| {key} | {scn['fault_kind']} | {scn['detected']}/{scn['trials']} "
            f"| {lat_text} | {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 시퀀스: 이상 {normal['anomalies']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 요청 {normal['requests_total']:,} · "
        f"pending {normal['pending_seen']} · "
        f"멀티프레임 {normal['multiframe_responses']} · "
        f"빠른 최대 {normal['fast_max_ms']} ms · "
        f"느린 최대 {normal['slow_max_ms']} ms"
    )
    normal_dtc = gate["normal_dtc"]
    lines.append(
        f"- 정상 DTC 수명주기: 이상 {normal_dtc['anomalies']}/{normal_dtc['trials']} "
        f"({normal_dtc['false_positive_rate_pct']} %)"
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
    parser = argparse.ArgumentParser(description="차량 SW QA #2 UDS 진단 게이트")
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
        "experiment": "vehicle_sw/uds_diagnostics",
        "title": "차량 SW QA #2: 가상 UDS 진단 세션·DTC 디바운싱·NRC 결함 주입",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "normal_dtc": run["normal_dtc"],
        "scenarios": run["scenarios"],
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
